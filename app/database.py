import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(os.getenv("DATABASE_PATH", "data/tracker.sqlite3"))


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    return db


def initialize():
    with connect() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS members (
                player_tag TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                role TEXT,
                town_hall_level INTEGER,
                last_seen TEXT DEFAULT CURRENT_TIMESTAMP,
                joined_clan_at TEXT,
                weekly_activity TEXT DEFAULT 'inaktiv',
                absence_start TEXT,
                absence_end TEXT,
                admin_comment TEXT DEFAULT '',
                is_current_clan INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS point_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                player_tag TEXT NOT NULL,
                event_key TEXT NOT NULL,
                category TEXT NOT NULL,
                description TEXT NOT NULL,
                points INTEGER NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(player_tag, event_key, category, description)
            );
            CREATE TABLE IF NOT EXISTS sync_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS events (
                event_key TEXT PRIMARY KEY,
                category TEXT NOT NULL,
                state TEXT NOT NULL,
                payload TEXT NOT NULL,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS clan_games_baselines (
                season TEXT NOT NULL,
                player_tag TEXT NOT NULL,
                score INTEGER NOT NULL,
                eligible INTEGER NOT NULL DEFAULT 1,
                captured_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(season, player_tag)
            );
            CREATE TABLE IF NOT EXISTS player_snapshots (
                player_tag TEXT NOT NULL,
                captured_date TEXT NOT NULL,
                metrics TEXT NOT NULL,
                captured_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(player_tag, captured_date)
            );
            CREATE TABLE IF NOT EXISTS clan_snapshots (
                captured_date TEXT PRIMARY KEY,
                metrics TEXT NOT NULL,
                captured_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_point_entries_created_at ON point_entries(created_at);
            CREATE INDEX IF NOT EXISTS idx_point_entries_player_tag ON point_entries(player_tag);
            CREATE INDEX IF NOT EXISTS idx_events_category ON events(category);
            CREATE INDEX IF NOT EXISTS idx_player_snapshots_date ON player_snapshots(player_tag, captured_date);
        """)
        columns = {row["name"] for row in db.execute("PRAGMA table_info(members)")}
        for name, sql_type in (
            ("joined_clan_at", "TEXT"),
            ("weekly_activity", "TEXT DEFAULT 'inaktiv'"),
            ("absence_start", "TEXT"),
            ("absence_end", "TEXT"),
            ("admin_comment", "TEXT DEFAULT ''"),
            ("is_current_clan", "INTEGER NOT NULL DEFAULT 1"),
            ("last_active_at", "TEXT"),
            ("activity_snapshot", "TEXT"),
        ):
            if name not in columns:
                db.execute(f"ALTER TABLE members ADD COLUMN {name} {sql_type}")

        # Bereinige doppelte Inaktivitätsabzüge desselben Tages
        db.execute("""
            DELETE FROM point_entries
            WHERE event_key LIKE 'inactivity:%'
              AND id NOT IN (
                  SELECT MAX(id)
                  FROM point_entries
                  WHERE event_key LIKE 'inactivity:%'
                  GROUP BY player_tag, event_key
              )
        """)


def remove_demo():
    with connect() as db:
        db.execute("DELETE FROM point_entries WHERE event_key='demo:legacy'")
        db.execute("DELETE FROM members WHERE player_tag IN ('#2L0P9Q8','#8VQ2Y0L','#9GJ8C2P','#2Y8P0RR','#Q8C0V2U') AND NOT EXISTS (SELECT 1 FROM point_entries p WHERE p.player_tag=members.player_tag)")


def dashboard_data():
    with connect() as db:
        members = db.execute("""
            SELECT m.player_tag, m.name, m.role, m.town_hall_level,
                   COALESCE(SUM(p.points), 0) AS points
            FROM members m LEFT JOIN point_entries p ON p.player_tag=m.player_tag
            WHERE m.is_current_clan=1
            GROUP BY m.player_tag ORDER BY points DESC, m.name COLLATE NOCASE
        """).fetchall()
        recent = db.execute("""
            SELECT p.player_tag, m.name, p.category, p.description, p.points, p.created_at
            FROM point_entries p JOIN members m ON m.player_tag=p.player_tag
            ORDER BY p.id DESC LIMIT 8
        """).fetchall()
    return {"members": [dict(x) for x in members], "recent": [dict(x) for x in recent]}


def upsert_member(tag, name, role=None, town_hall_level=None, is_current_clan=False):
    with connect() as db:
        previous = db.execute("SELECT is_current_clan, last_active_at FROM members WHERE player_tag=?", (tag,)).fetchone()
        joined_at = datetime.now(timezone.utc).isoformat() if is_current_clan and (previous is None or not previous["is_current_clan"]) else None
        now_iso = datetime.now(timezone.utc).isoformat()
        initial_active = joined_at or (now_iso if previous is None else None)
        db.execute("""INSERT INTO members(player_tag,name,role,town_hall_level,last_seen,is_current_clan,joined_clan_at,last_active_at)
            VALUES(?,?,?,?,CURRENT_TIMESTAMP,?,?,?) ON CONFLICT(player_tag) DO UPDATE SET
            name=CASE
                WHEN excluded.is_current_clan=1 THEN excluded.name
                WHEN members.name='' OR members.name=members.player_tag THEN excluded.name
                ELSE members.name
            END,
            role=COALESCE(excluded.role,members.role),
            town_hall_level=CASE
                WHEN excluded.is_current_clan=1 THEN COALESCE(excluded.town_hall_level,members.town_hall_level)
                ELSE COALESCE(members.town_hall_level,excluded.town_hall_level)
            END,
            is_current_clan=CASE WHEN excluded.is_current_clan=1 THEN 1 ELSE members.is_current_clan END,
            joined_clan_at=COALESCE(excluded.joined_clan_at,members.joined_clan_at),
            last_seen=CURRENT_TIMESTAMP,
            last_active_at=COALESCE(members.last_active_at, excluded.last_active_at)""",
            (tag, name, role, town_hall_level, int(is_current_clan), joined_at, initial_active))
        if joined_at is not None and (previous is None):
            db.execute("""INSERT OR IGNORE INTO point_entries(player_tag,event_key,category,description,points)
                VALUES(?,?,?,?,?)""", (tag, "tracker:starting-points", "Bonus", "Startguthaben", 10))


def mark_member_active(tag, when=None):
    when_iso = (when or datetime.now(timezone.utc)).isoformat()
    with connect() as db:
        db.execute("""UPDATE members SET last_active_at=?
            WHERE player_tag=? AND (last_active_at IS NULL OR last_active_at < ?)""", (when_iso, tag, when_iso))


def get_member_activity_data(tag):
    with connect() as db:
        row = db.execute("SELECT last_active_at, activity_snapshot FROM members WHERE player_tag=?", (tag,)).fetchone()
        return dict(row) if row else None


def update_member_activity_snapshot(tag, snapshot_json, last_active_iso=None):
    with connect() as db:
        if last_active_iso:
            db.execute("""UPDATE members SET activity_snapshot=?, last_active_at=?
                WHERE player_tag=?""", (snapshot_json, last_active_iso, tag))
        else:
            db.execute("""UPDATE members SET activity_snapshot=?
                WHERE player_tag=?""", (snapshot_json, tag))


def save_player_snapshot(tag, captured_date, metrics_dict):
    """Store a daily player snapshot only when metrics changed compared to the latest stored snapshot."""
    import json
    payload = json.dumps(metrics_dict, sort_keys=True, separators=(",", ":"))
    with connect() as db:
        latest = db.execute("""SELECT captured_date, metrics FROM player_snapshots
            WHERE player_tag=? ORDER BY captured_date DESC LIMIT 1""", (tag,)).fetchone()
        if latest and latest["metrics"] == payload:
            return False
        db.execute("""INSERT INTO player_snapshots(player_tag, captured_date, metrics, captured_at)
            VALUES(?,?,?,CURRENT_TIMESTAMP)
            ON CONFLICT(player_tag, captured_date) DO UPDATE SET
                metrics=excluded.metrics,
                captured_at=CURRENT_TIMESTAMP""", (tag, captured_date, payload))
        return True


def save_clan_snapshot(captured_date, metrics_dict):
    """Store a daily clan snapshot only when metrics changed compared to the latest stored snapshot."""
    import json
    payload = json.dumps(metrics_dict, sort_keys=True, separators=(",", ":"))
    with connect() as db:
        latest = db.execute("""SELECT captured_date, metrics FROM clan_snapshots
            ORDER BY captured_date DESC LIMIT 1""").fetchone()
        if latest and latest["metrics"] == payload:
            return False
        db.execute("""INSERT INTO clan_snapshots(captured_date, metrics, captured_at)
            VALUES(?,?,CURRENT_TIMESTAMP)
            ON CONFLICT(captured_date) DO UPDATE SET
                metrics=excluded.metrics,
                captured_at=CURRENT_TIMESTAMP""", (captured_date, payload))
        return True


def set_current_clan_members(tags):
    tags = list(dict.fromkeys(tags))
    with connect() as db:
        db.execute("UPDATE members SET is_current_clan=0")
        if tags:
            placeholders = ",".join("?" for _ in tags)
            db.execute(f"UPDATE members SET is_current_clan=1 WHERE player_tag IN ({placeholders})", tags)


def get_state(key):
    with connect() as db:
        row = db.execute("SELECT value FROM sync_state WHERE key=?", (key,)).fetchone()
        return row[0] if row else None


def set_state(key, value):
    with connect() as db:
        db.execute("INSERT INTO sync_state(key,value,updated_at) VALUES(?,?,CURRENT_TIMESTAMP) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=CURRENT_TIMESTAMP", (key, str(value)))


def save_event(event_key, category, state, payload):
    import json
    with connect() as db:
        db.execute("INSERT INTO events(event_key,category,state,payload,updated_at) VALUES(?,?,?,?,CURRENT_TIMESTAMP) ON CONFLICT(event_key) DO UPDATE SET state=excluded.state,payload=excluded.payload,updated_at=CURRENT_TIMESTAMP", (event_key, category, state, json.dumps(payload)))


def latest_event(category, states=None):
    import json
    with connect() as db:
        rows = db.execute("SELECT event_key,state,payload FROM events WHERE category=? ORDER BY updated_at DESC LIMIT 20", (category,)).fetchall()
    for row in rows:
        if states is None or row["state"] in states:
            return {"event_key": row["event_key"], "state": row["state"], "payload": json.loads(row["payload"])}
    return None


def current_member_tags():
    with connect() as db:
        return [row[0] for row in db.execute("SELECT player_tag FROM members WHERE is_current_clan=1")]


def member_joined_at(player_tag):
    with connect() as db:
        row = db.execute("SELECT joined_clan_at FROM members WHERE player_tag=?", (player_tag,)).fetchone()
        return row[0] if row else None


def member_absent_during(player_tag, period_start, period_end):
    """Return whether an explicit absence overlaps an event's inclusive date range."""
    if not period_start or not period_end:
        return False
    with connect() as db:
        row = db.execute("""SELECT 1 FROM members
            WHERE player_tag=? AND weekly_activity='abgemeldet'
              AND (absence_start IS NULL OR absence_start<=?)
              AND (absence_end IS NULL OR absence_end>=?)
            LIMIT 1""", (player_tag, period_end, period_start)).fetchone()
    return row is not None


def clan_games_baseline(season, player_tag):
    with connect() as db:
        row = db.execute("SELECT score,eligible FROM clan_games_baselines WHERE season=? AND player_tag=?", (season, player_tag)).fetchone()
    return dict(row) if row else None


def save_clan_games_baseline(season, player_tag, score, eligible):
    with connect() as db:
        db.execute("""INSERT OR IGNORE INTO clan_games_baselines(season,player_tag,score,eligible)
            VALUES(?,?,?,?)""", (season, player_tag, score, int(eligible)))


def remove_points(player_tag, event_key, category, description):
    with connect() as db:
        db.execute("DELETE FROM point_entries WHERE player_tag=? AND event_key=? AND category=? AND description=?",
                   (player_tag, event_key, category, description))


def replace_event_points(event_key, category, entries, created_at=None):
    """Reconcile event scores while preserving or explicitly setting their timestamps."""
    with connect() as db:
        active_tags = {row[0] for row in db.execute("SELECT player_tag FROM members WHERE is_current_clan=1")}
        incoming = {
            (player_tag, description): points
            for player_tag, description, points in entries
            if player_tag in active_tags
        }
        existing = db.execute("""SELECT id,player_tag,description FROM point_entries
            WHERE event_key=? AND category=?
              AND player_tag IN (SELECT player_tag FROM members WHERE is_current_clan=1)""",
            (event_key, category)).fetchall()

        for row in existing:
            if (row["player_tag"], row["description"]) not in incoming:
                db.execute("DELETE FROM point_entries WHERE id=?", (row["id"],))

        for (player_tag, description), points in incoming.items():
            db.execute("""INSERT INTO point_entries(player_tag,event_key,category,description,points)
                VALUES(?,?,?,?,COALESCE(?,CURRENT_TIMESTAMP))
                ON CONFLICT(player_tag,event_key,category,description)
                DO UPDATE SET points=excluded.points,
                    created_at=CASE WHEN ? IS NULL THEN point_entries.created_at ELSE ? END""",
                (player_tag, event_key, category, description, points, created_at, created_at))


def book_points(player_tag, event_key, category, description, points):
    with connect() as db:
        member = db.execute("SELECT is_current_clan FROM members WHERE player_tag=?", (player_tag,)).fetchone()
        if not member or not member[0]:
            return False
        result = db.execute("INSERT OR IGNORE INTO point_entries(player_tag,event_key,category,description,points) VALUES(?,?,?,?,?)", (player_tag, event_key, category, description, points))
        return result.rowcount > 0


def has_point_entry(player_tag, event_key):
    with connect() as db:
        row = db.execute("SELECT 1 FROM point_entries WHERE player_tag=? AND event_key=?", (player_tag, event_key)).fetchone()
        return bool(row)


def replace_points(player_tag, event_key, category, description, points):
    with connect() as db:
        member = db.execute("SELECT is_current_clan FROM members WHERE player_tag=?", (player_tag,)).fetchone()
        if not member or not member[0]:
            return False
        db.execute("DELETE FROM point_entries WHERE player_tag=? AND event_key=? AND category=?", (player_tag, event_key, category))
        db.execute("INSERT INTO point_entries(player_tag,event_key,category,description,points) VALUES(?,?,?,?,?)", (player_tag, event_key, category, description, points))
        return True
