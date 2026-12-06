"""Aggregation helpers for clan and per-player statistics."""
import json
import os
import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import database

try:
    BERLIN = ZoneInfo("Europe/Berlin")
except ZoneInfoNotFoundError:
    BERLIN = timezone(timedelta(hours=1))
CLAN_GAMES_RE = re.compile(r"(?:Automatisch erfasst:\s*)?(\d+)\s*Punkte")

PERIOD_LABELS = {
    "this_week": "Diese Woche",
    "last_7_days": "Letzte 7 Tage",
    "this_month": "Dieser Monat",
    "last_30_days": "Letzte 30 Tage",
    "ytd": "Seit Anfang des Jahres",
    "last_365_days": "Letzte 12 Monate",
    "all_time": "Allzeit",
    "custom": "Benutzerdefiniert",
}


def clean_tag(tag: str | None) -> str:
    return (tag or "").replace("#", "").upper()


def parse_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    text = str(value).strip()
    for fmt in ("%Y%m%dT%H%M%S.%fZ", "%Y%m%dT%H%M%SZ", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except ValueError:
        return None


def resolve_period(
    period: str,
    start_date: date | None = None,
    end_date: date | None = None,
    now_utc: datetime | None = None,
) -> tuple[datetime | None, datetime | None, str]:
    """Convert a period key into inclusive UTC bounds and a German display label."""
    now = now_utc or datetime.now(timezone.utc)
    now_local = now.astimezone(BERLIN)
    today_local = now_local.date()

    if period == "this_week":
        monday = today_local - timedelta(days=today_local.weekday())
        start = datetime.combine(monday, time.min, tzinfo=BERLIN).astimezone(timezone.utc)
        return start, now, PERIOD_LABELS[period]
    if period == "last_7_days":
        return now - timedelta(days=7), now, PERIOD_LABELS[period]
    if period == "this_month":
        first = today_local.replace(day=1)
        start = datetime.combine(first, time.min, tzinfo=BERLIN).astimezone(timezone.utc)
        return start, now, PERIOD_LABELS[period]
    if period == "last_30_days":
        return now - timedelta(days=30), now, PERIOD_LABELS[period]
    if period == "ytd":
        jan_first = date(today_local.year, 1, 1)
        start = datetime.combine(jan_first, time.min, tzinfo=BERLIN).astimezone(timezone.utc)
        return start, now, PERIOD_LABELS[period]
    if period == "last_365_days":
        return now - timedelta(days=365), now, PERIOD_LABELS[period]
    if period == "custom":
        start = datetime.combine(start_date, time.min, tzinfo=BERLIN).astimezone(timezone.utc) if start_date else None
        end = datetime.combine(end_date, time.max, tzinfo=BERLIN).astimezone(timezone.utc) if end_date else now
        if start_date and end_date:
            label = f"{start_date.strftime('%d.%m.%Y')} – {end_date.strftime('%d.%m.%Y')}"
        elif start_date:
            label = f"Ab {start_date.strftime('%d.%m.%Y')}"
        elif end_date:
            label = f"Bis {end_date.strftime('%d.%m.%Y')}"
        else:
            label = PERIOD_LABELS["all_time"]
        return start, end, label
    return None, None, PERIOD_LABELS["all_time"]


def _in_range(dt: datetime | None, start_utc: datetime | None, end_utc: datetime | None) -> bool:
    if start_utc is None and end_utc is None:
        return True
    if dt is None:
        return False
    if start_utc and dt < start_utc:
        return False
    if end_utc and dt > end_utc:
        return False
    return True


def _select_snapshot_pair(
    snaps: list[tuple[str, dict]],
    start_day: str | None,
    end_day: str | None,
) -> tuple[dict, dict] | None:
    if not snaps:
        return None
    if end_day:
        eligible_end = [s for s in snaps if s[0] <= end_day]
        if not eligible_end:
            return None
        end_date_str, end_metrics = eligible_end[-1]
    else:
        end_date_str, end_metrics = snaps[-1]

    if start_day is None:
        return snaps[0][1], end_metrics

    before_or_on = [s for s in snaps if s[0] <= start_day]
    if before_or_on:
        return before_or_on[-1][1], end_metrics

    in_window = [s for s in snaps if start_day < s[0] <= end_day] if end_day else [s for s in snaps if s[0] > start_day]
    if in_window:
        return in_window[0][1], end_metrics
    return None


def _pos_delta(start_m: dict, end_m: dict, key: str) -> int:
    return max(0, int(end_m.get(key, 0) or 0) - int(start_m.get(key, 0) or 0))


def _signed_delta(start_m: dict, end_m: dict, key: str) -> int:
    return int(end_m.get(key, 0) or 0) - int(start_m.get(key, 0) or 0)


def _compute_player_progress(snaps: list[tuple[str, dict]], start_day: str | None, end_day: str | None) -> dict:
    pair = _select_snapshot_pair(snaps, start_day, end_day)
    if not pair:
        return {
            "has_snapshots": False,
            "th_upgrades": 0,
            "bh_upgrades": 0,
            "hero_upgrades": 0,
            "troop_upgrades": 0,
            "spell_upgrades": 0,
            "equipment_upgrades": 0,
            "total_upgrades": 0,
            "exp_gained": 0,
            "trophies_delta": 0,
            "donations_career": 0,
            "capital_contrib": 0,
            "gold_grabbed": 0,
            "elixir_grabbed": 0,
            "dark_elixir_grabbed": 0,
            "current_th": 0,
            "current_exp": 0,
            "current_trophies": 0,
        }
    start_m, end_m = pair
    th_up = _pos_delta(start_m, end_m, "th")
    bh_up = _pos_delta(start_m, end_m, "bh")
    hero_up = _pos_delta(start_m, end_m, "heroLevels")
    troop_up = _pos_delta(start_m, end_m, "troopLevels")
    spell_up = _pos_delta(start_m, end_m, "spellLevels")
    equip_up = _pos_delta(start_m, end_m, "equipmentLevels")
    donations_career = _pos_delta(start_m, end_m, "friendInNeed") + _pos_delta(start_m, end_m, "sharingIsCaring")
    capital_contrib = max(
        _pos_delta(start_m, end_m, "capitalContributions"),
        _pos_delta(start_m, end_m, "mostValuableClanmate"),
    )
    return {
        "has_snapshots": True,
        "th_upgrades": th_up,
        "bh_upgrades": bh_up,
        "hero_upgrades": hero_up,
        "troop_upgrades": troop_up,
        "spell_upgrades": spell_up,
        "equipment_upgrades": equip_up,
        "total_upgrades": th_up + bh_up + hero_up + troop_up + spell_up + equip_up,
        "exp_gained": _pos_delta(start_m, end_m, "exp"),
        "trophies_delta": _signed_delta(start_m, end_m, "trophies"),
        "donations_career": donations_career,
        "capital_contrib": capital_contrib,
        "gold_grabbed": _pos_delta(start_m, end_m, "goldGrab"),
        "elixir_grabbed": _pos_delta(start_m, end_m, "elixirEscapade"),
        "dark_elixir_grabbed": _pos_delta(start_m, end_m, "heroicHeist"),
        "current_th": int(end_m.get("th", 0) or 0),
        "current_exp": int(end_m.get("exp", 0) or 0),
        "current_trophies": int(end_m.get("trophies", 0) or 0),
    }


def _empty_player(member_row: dict) -> dict:
    return {
        "player_tag": member_row["player_tag"],
        "name": member_row["name"],
        "role": member_row.get("role"),
        "town_hall_level": member_row.get("town_hall_level"),
        "is_current_clan": int(member_row.get("is_current_clan", 0) or 0),
        "war_participations": 0,
        "war_attacks": 0,
        "war_possible_attacks": 0,
        "war_stars": 0,
        "war_three_stars": 0,
        "_war_destruction_sum": 0.0,
        "cwl_rounds": 0,
        "cwl_attacks": 0,
        "cwl_possible_attacks": 0,
        "cwl_stars": 0,
        "cwl_three_stars": 0,
        "_cwl_destruction_sum": 0.0,
        "raid_weekends": 0,
        "raid_attacks": 0,
        "raid_possible_attacks": 0,
        "raid_loot": 0,
        "clan_games_participations": 0,
        "clan_games_score": 0,
        "donation_milestones": 0,
        "points_total": 0,
        "points_positive": 0,
        "points_negative": 0,
        "points_by_category": {},
    }


def _find_own_clan(war_payload: dict, own_clan_tag: str, known_tags: set[str]) -> tuple[dict | None, dict | None]:
    clan = war_payload.get("clan")
    opponent = war_payload.get("opponent")
    if own_clan_tag:
        if clan and clean_tag(clan.get("tag")) == own_clan_tag:
            return clan, opponent
        if opponent and clean_tag(opponent.get("tag")) == own_clan_tag:
            return opponent, clan
        # CWL league groups include wars between other clans; ignore those completely.
        return None, None
    if clan and not opponent:
        return clan, None
    # Fallback when CLAN_TAG is not configured in local dev: match known member tags.
    clan_hits = sum(1 for m in (clan or {}).get("members", []) if m.get("tag") in known_tags)
    opp_hits = sum(1 for m in (opponent or {}).get("members", []) if m.get("tag") in known_tags)
    if opp_hits > clan_hits and opp_hits > 0:
        return opponent, clan
    if clan_hits > 0:
        return clan, opponent
    return None, None


def _process_war_event(
    payload: dict,
    state: str,
    is_cwl: bool,
    own_clan_tag: str,
    known_tags: set[str],
    players: dict[str, dict],
    summary: dict,
) -> None:
    if state in {"preparation", "notinwar", "not_in_war", "clannotfound", "clan_not_found"}:
        return
    clan, opponent = _find_own_clan(payload, own_clan_tag, known_tags)
    if not clan:
        return

    members = clan.get("members") or []
    attacks_per_member = int(payload.get("attacksPerMember") or (1 if is_cwl else 2))
    ended = state in {"warended", "ended"}

    summary["count"] += 1
    clan_stars = int(clan.get("stars") or 0)
    opp_stars = int((opponent or {}).get("stars") or 0)
    clan_destr = float(clan.get("destructionPercentage") or 0.0)
    opp_destr = float((opponent or {}).get("destructionPercentage") or 0.0)
    summary["clan_stars"] += clan_stars
    summary["possible_stars"] += len(members) * 3
    summary["_destruction_sum"] += clan_destr

    if ended and opponent:
        if clan_stars > opp_stars or (clan_stars == opp_stars and clan_destr > opp_destr):
            summary["wins"] += 1
        elif clan_stars < opp_stars or (clan_stars == opp_stars and clan_destr < opp_destr):
            summary["losses"] += 1
        else:
            summary["draws"] += 1

    prefix = "cwl" if is_cwl else "war"
    part_key = "cwl_rounds" if is_cwl else "war_participations"

    for member in members:
        tag = member.get("tag")
        if not tag:
            continue
        p = players.setdefault(tag, _empty_player({"player_tag": tag, "name": member.get("name", tag)}))
        p[part_key] += 1
        p[f"{prefix}_possible_attacks"] += attacks_per_member
        summary["attacks_possible"] += attacks_per_member

        attacks = member.get("attacks") or []
        p[f"{prefix}_attacks"] += len(attacks)
        summary["attacks_used"] += len(attacks)

        for attack in attacks:
            stars = int(attack.get("stars") or 0)
            destr = float(attack.get("destructionPercentage") or 0.0)
            p[f"{prefix}_stars"] += stars
            p[f"_{prefix}_destruction_sum"] += destr
            if stars == 3:
                p[f"{prefix}_three_stars"] += 1
                summary["three_stars"] += 1
            elif stars == 2:
                summary["two_stars"] += 1
            elif stars == 1:
                summary["one_star"] += 1
            else:
                summary["zero_stars"] += 1


def build_stats(
    period: str = "all_time",
    player_tag: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> dict:
    """Aggregate clan and per-player statistics for the requested timeframe."""
    start_utc, end_utc, period_label = resolve_period(period, start_date, end_date)
    own_clan_tag = clean_tag(os.getenv("CLAN_TAG"))

    with database.connect() as db:
        member_rows = [dict(r) for r in db.execute(
            "SELECT player_tag, name, role, town_hall_level, is_current_clan FROM members ORDER BY is_current_clan DESC, name COLLATE NOCASE"
        ).fetchall()]
        point_rows = [dict(r) for r in db.execute(
            "SELECT player_tag, event_key, category, description, points, created_at FROM point_entries"
        ).fetchall()]
        event_rows = [dict(r) for r in db.execute(
            "SELECT event_key, category, state, payload, updated_at FROM events"
        ).fetchall()]
        player_snap_rows = [dict(r) for r in db.execute(
            "SELECT player_tag, captured_date, metrics FROM player_snapshots ORDER BY captured_date ASC"
        ).fetchall()]
        clan_snap_rows = [dict(r) for r in db.execute(
            "SELECT captured_date, metrics FROM clan_snapshots ORDER BY captured_date ASC"
        ).fetchall()]

    players: dict[str, dict] = {row["player_tag"]: _empty_player(row) for row in member_rows}
    known_tags = set(players.keys())

    war_summary = {
        "count": 0, "wins": 0, "losses": 0, "draws": 0,
        "clan_stars": 0, "possible_stars": 0, "_destruction_sum": 0.0,
        "attacks_used": 0, "attacks_possible": 0,
        "three_stars": 0, "two_stars": 0, "one_star": 0, "zero_stars": 0,
    }
    cwl_summary = {
        "count": 0, "wins": 0, "losses": 0, "draws": 0,
        "clan_stars": 0, "possible_stars": 0, "_destruction_sum": 0.0,
        "attacks_used": 0, "attacks_possible": 0,
        "three_stars": 0, "two_stars": 0, "one_star": 0, "zero_stars": 0,
    }
    raid_summary = {
        "weekends": 0, "total_loot": 0, "total_attacks": 0,
        "raids_completed": 0, "districts_destroyed": 0,
    }
    clan_games_summary = {"seasons": set(), "total_score": 0, "participants": 0}
    points_summary = {"net_points": 0, "positive_points": 0, "negative_points": 0, "entries_count": 0, "by_category": {}}
    donation_milestones_total = 0

    for row in event_rows:
        try:
            payload = json.loads(row["payload"])
        except Exception:
            continue
        category = row["category"]
        state = (row["state"] or payload.get("state") or "").lower()
        event_dt = parse_timestamp(payload.get("endTime")) or parse_timestamp(payload.get("startTime")) or parse_timestamp(row["updated_at"])
        if not _in_range(event_dt, start_utc, end_utc):
            continue

        if category == "Krieg":
            _process_war_event(payload, state, False, own_clan_tag, known_tags, players, war_summary)
        elif category == "CWL":
            _process_war_event(payload, state, True, own_clan_tag, known_tags, players, cwl_summary)
        elif category == "Überfall-Wochenende":
            raid_summary["weekends"] += 1
            raid_summary["total_loot"] += int(payload.get("capitalTotalLoot") or 0)
            raid_summary["total_attacks"] += int(payload.get("totalAttacks") or 0)
            raid_summary["raids_completed"] += int(payload.get("raidsCompleted") or 0)
            raid_summary["districts_destroyed"] += int(payload.get("enemyDistrictsDestroyed") or 0)
            for member in payload.get("members") or []:
                tag = member.get("tag")
                if not tag:
                    continue
                p = players.setdefault(tag, _empty_player({"player_tag": tag, "name": member.get("name", tag)}))
                attacks = int(member.get("attacks") or 0)
                limit = int(member.get("attackLimit") or 0) + int(member.get("bonusAttackLimit") or 0)
                loot = int(member.get("capitalResourcesLooted") or 0)
                if attacks > 0 or loot > 0:
                    p["raid_weekends"] += 1
                p["raid_attacks"] += attacks
                p["raid_possible_attacks"] += limit
                p["raid_loot"] += loot

    for entry in point_rows:
        entry_dt = parse_timestamp(entry.get("created_at"))
        if not _in_range(entry_dt, start_utc, end_utc):
            continue
        tag = entry["player_tag"]
        pts = int(entry["points"] or 0)
        cat = entry["category"]
        desc = entry.get("description") or ""
        ekey = entry.get("event_key") or ""

        p = players.setdefault(tag, _empty_player({"player_tag": tag, "name": tag}))
        p["points_total"] += pts
        if pts >= 0:
            p["points_positive"] += pts
        else:
            p["points_negative"] += pts
        p["points_by_category"][cat] = p["points_by_category"].get(cat, 0) + pts

        points_summary["net_points"] += pts
        points_summary["entries_count"] += 1
        if pts >= 0:
            points_summary["positive_points"] += pts
        else:
            points_summary["negative_points"] += pts
        points_summary["by_category"][cat] = points_summary["by_category"].get(cat, 0) + pts

        if cat == "Clan-Spiele" and ekey.startswith("clangames:"):
            match = CLAN_GAMES_RE.search(desc)
            if match:
                score = int(match.group(1))
                p["clan_games_participations"] += 1
                p["clan_games_score"] += score
                clan_games_summary["total_score"] += score
                clan_games_summary["participants"] += 1
                parts = ekey.split(":")
                if len(parts) >= 2:
                    clan_games_summary["seasons"].add(parts[1])
        elif cat == "Spenden" and ekey.startswith("donations:"):
            p["donation_milestones"] += 1
            donation_milestones_total += 1

    # Snapshot progress (player + clan)
    start_day = start_utc.astimezone(BERLIN).date().isoformat() if start_utc else None
    end_day = end_utc.astimezone(BERLIN).date().isoformat() if end_utc else None

    snaps_by_player: dict[str, list[tuple[str, dict]]] = {}
    for row in player_snap_rows:
        try:
            snaps_by_player.setdefault(row["player_tag"], []).append((row["captured_date"], json.loads(row["metrics"])))
        except Exception:
            pass

    clan_snaps: list[tuple[str, dict]] = []
    for row in clan_snap_rows:
        try:
            clan_snaps.append((row["captured_date"], json.loads(row["metrics"])))
        except Exception:
            pass

    clan_progress_totals = {
        "has_player_snapshots": False,
        "total_upgrades": 0,
        "th_upgrades": 0,
        "bh_upgrades": 0,
        "hero_upgrades": 0,
        "troop_upgrades": 0,
        "spell_upgrades": 0,
        "equipment_upgrades": 0,
        "exp_gained": 0,
        "donations_career": 0,
        "capital_contrib": 0,
        "gold_grabbed": 0,
        "elixir_grabbed": 0,
        "dark_elixir_grabbed": 0,
    }

    # Finalize averages and clean internal accumulator fields
    player_list = []
    for p in players.values():
        war_att = p["war_attacks"]
        cwl_att = p["cwl_attacks"]
        p["war_avg_destruction"] = round(p.pop("_war_destruction_sum") / war_att, 1) if war_att else 0.0
        p["cwl_avg_destruction"] = round(p.pop("_cwl_destruction_sum") / cwl_att, 1) if cwl_att else 0.0
        p["total_stars"] = p["war_stars"] + p["cwl_stars"]
        p["total_three_stars"] = p["war_three_stars"] + p["cwl_three_stars"]
        p["donated_min"] = p["donation_milestones"] * 1000
        prog = _compute_player_progress(snaps_by_player.get(p["player_tag"], []), start_day, end_day)
        p["progress"] = prog
        p["total_upgrades"] = prog["total_upgrades"]
        p["donations_career"] = prog["donations_career"]
        if prog["has_snapshots"]:
            clan_progress_totals["has_player_snapshots"] = True
            for k in (
                "total_upgrades", "th_upgrades", "bh_upgrades",
                "hero_upgrades", "troop_upgrades", "spell_upgrades", "equipment_upgrades",
                "exp_gained", "donations_career", "capital_contrib",
                "gold_grabbed", "elixir_grabbed", "dark_elixir_grabbed",
            ):
                clan_progress_totals[k] += prog[k]
        has_period_activity = any((
            p["war_participations"], p["cwl_rounds"], p["raid_weekends"],
            p["clan_games_participations"], p["donation_milestones"],
            p["points_total"], p["points_positive"], p["points_negative"],
            p["total_upgrades"], p["donations_career"],
        ))
        if p["is_current_clan"] == 1 or has_period_activity:
            player_list.append(p)

    clan_pair = _select_snapshot_pair(clan_snaps, start_day, end_day)
    if clan_pair:
        c_start, c_end = clan_pair
        clan_meta_progress = {
            "has_clan_snapshots": True,
            "clan_level": int(c_end.get("clanLevel", 0) or 0),
            "clan_level_delta": _pos_delta(c_start, c_end, "clanLevel"),
            "clan_points": int(c_end.get("clanPoints", 0) or 0),
            "clan_points_delta": _signed_delta(c_start, c_end, "clanPoints"),
            "clan_capital_points": int(c_end.get("clanCapitalPoints", 0) or 0),
            "clan_capital_points_delta": _signed_delta(c_start, c_end, "clanCapitalPoints"),
            "war_wins": int(c_end.get("warWins", 0) or 0),
            "war_wins_delta": _pos_delta(c_start, c_end, "warWins"),
        }
    else:
        clan_meta_progress = {
            "has_clan_snapshots": False,
            "clan_level": 0,
            "clan_level_delta": 0,
            "clan_points": 0,
            "clan_points_delta": 0,
            "clan_capital_points": 0,
            "clan_capital_points_delta": 0,
            "war_wins": 0,
            "war_wins_delta": 0,
        }

    player_list.sort(key=lambda x: (-x["is_current_clan"], -x["total_stars"], -x["points_total"], x["name"].casefold()))

    def _finalize_war_summary(s: dict) -> dict:
        c = s["count"]
        return {
            "count": c,
            "wins": s["wins"],
            "losses": s["losses"],
            "draws": s["draws"],
            "clan_stars": s["clan_stars"],
            "possible_stars": s["possible_stars"],
            "avg_destruction": round(s["_destruction_sum"] / c, 1) if c else 0.0,
            "attacks_used": s["attacks_used"],
            "attacks_possible": s["attacks_possible"],
            "three_stars": s["three_stars"],
            "two_stars": s["two_stars"],
            "one_star": s["one_star"],
            "zero_stars": s["zero_stars"],
        }

    clan_summary = {
        "wars": _finalize_war_summary(war_summary),
        "cwl": _finalize_war_summary(cwl_summary),
        "raids": {
            **raid_summary,
            "avg_loot_per_weekend": round(raid_summary["total_loot"] / raid_summary["weekends"]) if raid_summary["weekends"] else 0,
        },
        "clan_games": {
            "seasons": len(clan_games_summary["seasons"]),
            "total_score": clan_games_summary["total_score"],
            "participants": clan_games_summary["participants"],
            "avg_score": round(clan_games_summary["total_score"] / clan_games_summary["participants"]) if clan_games_summary["participants"] else 0,
        },
        "donations": {
            "milestones": donation_milestones_total,
            "donated_min": donation_milestones_total * 1000,
        },
        "points": points_summary,
        "progress": {**clan_progress_totals, **clan_meta_progress},
        "active_members": sum(1 for p in player_list if p["is_current_clan"] == 1),
    }

    selected_player = None
    if player_tag and player_tag != "__CLAN__":
        selected_player = next((p for p in player_list if p["player_tag"] == player_tag), None)

    return {
        "period": period,
        "period_label": period_label,
        "start_utc": start_utc.isoformat() if start_utc else None,
        "end_utc": end_utc.isoformat() if end_utc else None,
        "selected_player": selected_player,
        "clan": clan_summary,
        "players": player_list,
    }
