if (window.location.protocol === 'file:') {
  window.location.replace('http://127.0.0.1:8001/admin');
} else {
let authorization = '';
let adminMembers = [];
let latestStatsData = null;

const $ = (id) => document.getElementById(id);
const escapeHtml = (value) => String(value ?? '').replace(/[&<>"']/g, (character) => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
})[character]);

function basicHeader(username, password) {
  const bytes = new TextEncoder().encode(`${username}:${password}`);
  let binary = '';
  bytes.forEach((byte) => { binary += String.fromCharCode(byte); });
  return `Basic ${btoa(binary)}`;
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { ...(options.headers || {}), Authorization: authorization, ...(options.body ? { 'Content-Type': 'application/json' } : {}) }
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.detail || `Anfrage fehlgeschlagen (${response.status})`);
  return payload;
}

function showMessage(element, text, isError = false) {
  element.textContent = text;
  element.classList.toggle('error', isError);
}

function switchPanel(panelId) {
  document.querySelectorAll('.admin-tab').forEach((tab) => tab.classList.toggle('active', tab.dataset.panel === panelId));
  document.querySelectorAll('.admin-panel').forEach((panel) => {
    const active = panel.id === panelId;
    panel.classList.toggle('active', active);
    panel.hidden = !active;
  });
}

async function loadMembers() {
  const selectedManagementTag = $('member-management-select').value;
  const result = await api('/api/admin/members');
  adminMembers = result.members || [];
  const currentMembers = adminMembers.filter((member) => Number(member.is_current_clan) === 1);
  const bulkOption = currentMembers.length ? `<option value="__ALL__">Alle aktuellen Mitglieder (${currentMembers.length})</option>` : '';
  const options = currentMembers.map((member) => `<option value="${escapeHtml(member.player_tag)}">${escapeHtml(member.name)} · ${escapeHtml(member.player_tag)}</option>`).join('');
  document.querySelectorAll('.member-select').forEach((select) => {
    const previous = select.value;
    select.innerHTML = options ? `${bulkOption}${options}` : '<option value="">Keine Mitglieder vorhanden</option>';
    if (previous === '__ALL__' && currentMembers.length) select.value = '__ALL__';
    else if (currentMembers.some((member) => member.player_tag === previous)) select.value = previous;
  });
  $('member-management-select').innerHTML = options || '<option value="">Keine Mitglieder vorhanden</option>';
  if (currentMembers.some((member) => member.player_tag === selectedManagementTag)) {
    $('member-management-select').value = selectedManagementTag;
  }
  const statsPlayerSelect = $('stats-player');
  if (statsPlayerSelect) {
    const prevStatsTag = statsPlayerSelect.value || '__CLAN__';
    const allStatsOptions = adminMembers.map((member) => {
      const suffix = Number(member.is_current_clan) === 1 ? '' : ' (ehem.)';
      return `<option value="${escapeHtml(member.player_tag)}">${escapeHtml(member.name)}${suffix} · ${escapeHtml(member.player_tag)}</option>`;
    }).join('');
    statsPlayerSelect.innerHTML = `<option value="__CLAN__">Gesamter Clan</option>${allStatsOptions}`;
    if (prevStatsTag === '__CLAN__' || adminMembers.some((m) => m.player_tag === prevStatsTag)) {
      statsPlayerSelect.value = prevStatsTag;
    }
  }
  fillMemberStatus();
  renderMemberStatusList();
}

function parseMemberDate(str) {
  if (!str) return null;
  let clean = String(str).trim();
  if (clean.endsWith('Z') || /[+-]\d{2}:?\d{2}$/.test(clean)) {
    const d = new Date(clean);
    if (!Number.isNaN(d.getTime())) return d;
  }
  clean = clean.replace(' ', 'T');
  if (!clean.endsWith('Z') && !/[+-]\d{2}:?\d{2}$/.test(clean)) {
    clean += 'Z';
  }
  const d = new Date(clean);
  return Number.isNaN(d.getTime()) ? null : d;
}

function renderMemberStatusList() {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const todayIso = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`;
  const members = adminMembers.filter((member) => Number(member.is_current_clan) === 1).sort((a, b) => a.name.localeCompare(b.name, 'de'));
  $('member-status-list').innerHTML = members.map((member) => {
    const currentlyAbsent = member.weekly_activity === 'abgemeldet' && (!member.absence_end || member.absence_end >= todayIso);
    let statusClass = 'active';
    let status = 'Aktiv';
    let daysInactive = 0;
    let daysText = '0 Tage (heute)';
    let daysClass = 'today';

    const lastActive = parseMemberDate(member.last_active_at || member.last_seen || member.joined_clan_at);
    if (lastActive) {
      const lastActiveMidnight = new Date(lastActive.getFullYear(), lastActive.getMonth(), lastActive.getDate());
      const diffDays = Math.floor((today.getTime() - lastActiveMidnight.getTime()) / (1000 * 60 * 60 * 24));
      daysInactive = Number.isNaN(diffDays) ? 0 : Math.max(0, diffDays);
      if (daysInactive === 0) {
        daysText = '0 Tage (heute)';
        daysClass = 'today';
      } else if (daysInactive === 1) {
        daysText = '1 Tag';
        daysClass = 'normal';
      } else if (daysInactive < 7) {
        daysText = `${daysInactive} Tage`;
        daysClass = daysInactive >= 4 ? 'warning' : 'normal';
      } else {
        daysText = `${daysInactive} Tage ⚠️`;
        daysClass = 'danger';
      }
    }

    if (currentlyAbsent) {
      statusClass = 'absent';
      status = `Abgemeldet bis ${member.absence_end ? formatIsoDate(member.absence_end) : 'unbegrenzt'}`;
    } else if (daysInactive >= 7) {
      statusClass = 'inactive';
      status = 'Inaktiv';
    }

    return `<div class="member-status-row"><span>${escapeHtml(member.name)}</span><span class="member-status-badge ${statusClass}">${escapeHtml(status)}</span><span class="inactivity-tag ${daysClass}">${escapeHtml(daysText)}</span></div>`;
  }).join('') || '<p class="empty-state">Keine aktiven Mitglieder vorhanden.</p>';
}

function fillMemberStatus() {
  const member = adminMembers.find((item) => item.player_tag === $('member-management-select').value);
  $('absence-end-input').value = member?.weekly_activity === 'abgemeldet' && member.absence_end ? formatIsoDate(member.absence_end) : '';
}

function formatIsoDate(value) {
  const [year, month, day] = value.split('-');
  return `${day}/${month}/${year}`;
}

function parseDisplayDate(value) {
  const match = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(value.trim());
  if (!match) return null;
  const [, day, month, year] = match;
  const parsed = new Date(Date.UTC(Number(year), Number(month) - 1, Number(day)));
  if (parsed.getUTCFullYear() !== Number(year) || parsed.getUTCMonth() !== Number(month) - 1 || parsed.getUTCDate() !== Number(day)) return null;
  return `${year}-${month}-${day}`;
}

async function loadHistory(kind, containerId) {
  const result = await api(`/api/admin/history?limit=1000&kind=${kind}`);
  const entries = result.items || [];
  $(containerId).innerHTML = entries.map((entry) => {
    const points = Number(entry.points || 0);
    const deletable = entry.event_key.startsWith('manual:') || entry.event_key.startsWith('clangames:');
    const deleteButton = deletable ? `<button class="history-delete" type="button" data-entry-id="${Number(entry.id)}" aria-label="Buchung von ${escapeHtml(entry.name)} löschen">Löschen</button>` : '<span class="history-locked" title="Automatische Buchungen können nicht gelöscht werden">Automatisch</span>';
    return `<div class="history-row"><b>${escapeHtml(entry.name)}</b><span>${escapeHtml(entry.category)} · ${escapeHtml(entry.description)}</span><strong class="history-points ${points < 0 ? 'negative' : ''}">${points > 0 ? '+' : ''}${points}</strong><small>${new Date(`${entry.created_at}Z`).toLocaleString('de-DE')}</small>${deleteButton}</div>`;
  }).join('') || '<p class="empty-state">Noch keine Buchungen.</p>';
}

const loadManualHistory = () => loadHistory('manual', 'manual-history');

async function loadPointsHistory() {
  const result = await api('/api/history?limit=1000');
  $('points-history').innerHTML = (result.items || []).map((entry) => {
    const points = Number(entry.points || 0);
    return `<div class="history-row"><b>${escapeHtml(entry.name)}</b><span>${escapeHtml(entry.category)} · ${escapeHtml(entry.description)}</span><strong class="history-points ${points < 0 ? 'negative' : ''}">${points > 0 ? '+' : ''}${points}</strong><small>${new Date(`${entry.created_at}Z`).toLocaleString('de-DE')}</small></div>`;
  }).join('') || '<p class="empty-state">Noch keine Buchungen.</p>';
}

function formatInt(value) {
  return Number(value || 0).toLocaleString('de-DE');
}

function formatPoints(value) {
  const num = Number(value || 0);
  return `${num > 0 ? '+' : ''}${num}`;
}

function statCard(overline, value, metaHtml, accent = false) {
  return `<article class="stat-card"><p class="overline">${escapeHtml(overline)}</p><div class="stat-value ${accent ? 'accent' : ''}">${escapeHtml(value)}</div><div class="stat-meta">${metaHtml}</div></article>`;
}

function renderStatsTable() {
  const tbody = $('stats-table-body');
  if (!tbody || !latestStatsData) return;
  const sortKey = $('stats-sort').value || 'total_stars';
  const rows = [...(latestStatsData.players || [])].sort((a, b) => {
    const diff = Number(b[sortKey] || 0) - Number(a[sortKey] || 0);
    if (diff !== 0) return diff;
    return String(a.name || '').localeCompare(String(b.name || ''), 'de');
  });

  if (!rows.length) {
    tbody.innerHTML = '<tr><td colspan="9" class="muted">Keine Daten im gewählten Zeitraum.</td></tr>';
    return;
  }

  tbody.innerHTML = rows.map((p) => {
    const pts = Number(p.points_total || 0);
    const ptsClass = pts > 0 ? 'points-pos' : (pts < 0 ? 'points-neg' : '');
    const donatedDisplay = p.donations_career > 0
      ? formatInt(p.donations_career)
      : (p.donated_min > 0 ? `≥ ${formatInt(p.donated_min)}` : '0');
    return `<tr data-player-tag="${escapeHtml(p.player_tag)}" title="Klicken für Einzelstatistik">
      <td><b>${escapeHtml(p.name)}</b><span class="stats-player-tag">${escapeHtml(p.player_tag)}${Number(p.is_current_clan) === 1 ? '' : ' · ehem.'}</span></td>
      <td><b>${formatInt(p.war_stars)} ★</b> <span class="muted">(${formatInt(p.war_attacks)}/${formatInt(p.war_possible_attacks)})</span></td>
      <td><b>${formatInt(p.cwl_stars)} ★</b> <span class="muted">(${formatInt(p.cwl_attacks)}/${formatInt(p.cwl_possible_attacks)})</span></td>
      <td>${formatInt(p.raid_loot)}</td>
      <td>${formatInt(p.raid_attacks)}/${formatInt(p.raid_possible_attacks)}</td>
      <td>${formatInt(p.clan_games_score)}</td>
      <td>${p.progress?.has_snapshots ? `+${formatInt(p.total_upgrades)}` : '—'}</td>
      <td>${donatedDisplay}</td>
      <td class="${ptsClass}">${formatPoints(pts)}</td>
    </tr>`;
  }).join('');
}

function renderStats(data) {
  latestStatsData = data;
  const kpiGrid = $('stats-kpi-grid');
  const catList = $('stats-categories-list');
  const subtitle = $('stats-subtitle');
  const player = data.selected_player;
  const clan = data.clan;

  if (player) {
    subtitle.textContent = `${player.name} (${player.player_tag}) · Zeitraum: ${data.period_label}`;
    const totalStars = Number(player.war_stars || 0) + Number(player.cwl_stars || 0);
    const totalThree = Number(player.war_three_stars || 0) + Number(player.cwl_three_stars || 0);
    const prog = player.progress || {};
    const upgradeValue = prog.has_snapshots ? `+${formatInt(prog.total_upgrades)}` : 'Ab nächstem Sync';
    const upgradeMeta = prog.has_snapshots
      ? `Helden: <b>+${formatInt(prog.hero_upgrades)}</b> · Truppen: <b>+${formatInt(prog.troop_upgrades)}</b> · Zauber/Ausr.: <b>+${formatInt(prog.spell_upgrades + prog.equipment_upgrades)}</b><br>RH: <b>+${formatInt(prog.th_upgrades)}</b> (RH ${prog.current_th || '?'}) · EXP: <b>+${formatInt(prog.exp_gained)}</b> · Pokale: <b>${formatPoints(prog.trophies_delta)}</b>`
      : 'Snapshot-Historie startet automatisch beim nächsten Sync.';
    const farmValue = prog.has_snapshots ? formatInt(prog.capital_contrib) : '—';
    const farmMeta = prog.has_snapshots
      ? `Clanstadt-Beiträge · Gold: <b>${formatInt(prog.gold_grabbed)}</b><br>Elixier: <b>${formatInt(prog.elixir_grabbed)}</b> · Dunkel: <b>${formatInt(prog.dark_elixir_grabbed)}</b>`
      : 'Wird ab dem ersten Snapshot berechnet.';
    const donationValue = prog.donations_career > 0
      ? formatInt(prog.donations_career)
      : (player.donated_min > 0 ? `≥ ${formatInt(player.donated_min)}` : '0');
    kpiGrid.innerHTML = [
      statCard('CLANKRIEG (CK)', `${formatInt(player.war_stars)} ★`, `Teilnahmen: <b>${formatInt(player.war_participations)}</b> · Angriffe: <b>${formatInt(player.war_attacks)}/${formatInt(player.war_possible_attacks)}</b><br>3★-Angriffe: <b>${formatInt(player.war_three_stars)}</b> · Ø Zerstörung: <b>${player.war_avg_destruction}%</b>`, true),
      statCard('CWL', `${formatInt(player.cwl_stars)} ★`, `Runden: <b>${formatInt(player.cwl_rounds)}</b> · Angriffe: <b>${formatInt(player.cwl_attacks)}/${formatInt(player.cwl_possible_attacks)}</b><br>3★-Angriffe: <b>${formatInt(player.cwl_three_stars)}</b> · Ø Zerstörung: <b>${player.cwl_avg_destruction}%</b>`),
      statCard('ÜBERFALL-WOCHENENDE', formatInt(player.raid_loot), `Teilnahmen: <b>${formatInt(player.raid_weekends)}</b><br>Angriffe: <b>${formatInt(player.raid_attacks)}/${formatInt(player.raid_possible_attacks)}</b>`),
      statCard('CLANSPIELE', formatInt(player.clan_games_score), `Erfasste Teilnahmen: <b>${formatInt(player.clan_games_participations)}</b><br>Gesamt-Sterne (CK+CWL): <b>${formatInt(totalStars)} ★</b> (${formatInt(totalThree)}× 3★)`),
      statCard('SPENDEN', donationValue, `1.000er-Meilensteine: <b>${formatInt(player.donation_milestones)}</b>${prog.has_snapshots ? `<br>Exakt (Karriere-Delta): <b>${formatInt(prog.donations_career)}</b>` : ''}`),
      statCard('TRACKER-PUNKTE', formatPoints(player.points_total), `Pluspunkte: <b>+${formatInt(player.points_positive)}</b> · Abzüge: <b>${formatInt(player.points_negative)}</b>`, Number(player.points_total) >= 0),
      statCard('UPGRADES & FORTSCHRITT', upgradeValue, upgradeMeta),
      statCard('CLANSTADT & FARMING', farmValue, farmMeta),
    ].join('');
    const cats = Object.entries(player.points_by_category || {});
    catList.innerHTML = cats.length
      ? cats.map(([cat, val]) => `<div class="stat-cat-chip"><span>${escapeHtml(cat)}</span><strong class="${val < 0 ? 'negative' : ''}">${formatPoints(val)}</strong></div>`).join('')
      : '<p class="empty-state">Keine Punktebuchungen in diesem Zeitraum.</p>';
  } else {
    subtitle.textContent = `Gesamter Clan (${formatInt(clan.active_members)} aktive Mitglieder) · Zeitraum: ${data.period_label}`;
    const wars = clan.wars;
    const cwl = clan.cwl;
    const raids = clan.raids;
    const cg = clan.clan_games;
    const pts = clan.points;
    const prog = clan.progress || {};
    const clanDonations = prog.donations_career > 0
      ? formatInt(prog.donations_career)
      : (clan.donations.donated_min > 0 ? `≥ ${formatInt(clan.donations.donated_min)}` : '0');
    const upgradesValue = prog.has_player_snapshots ? `+${formatInt(prog.total_upgrades)}` : 'Ab nächstem Sync';
    const upgradesMeta = prog.has_player_snapshots
      ? `Helden: <b>+${formatInt(prog.hero_upgrades)}</b> · Truppen: <b>+${formatInt(prog.troop_upgrades)}</b> · Zauber/Ausr.: <b>+${formatInt(prog.spell_upgrades + prog.equipment_upgrades)}</b><br>RH: <b>+${formatInt(prog.th_upgrades)}</b> · EXP gesamt: <b>+${formatInt(prog.exp_gained)}</b>`
      : 'Snapshot-Historie startet automatisch beim nächsten Sync.';
    const clanMetaValue = prog.has_clan_snapshots ? `Level ${formatInt(prog.clan_level)}` : 'Ab nächstem Sync';
    const clanMetaSub = prog.has_clan_snapshots
      ? `Level-Zuwachs: <b>+${formatInt(prog.clan_level_delta)}</b> · Kriegssiege: <b>+${formatInt(prog.war_wins_delta)}</b><br>Clan-Punkte: <b>${formatPoints(prog.clan_points_delta)}</b> · Clanstadt: <b>${formatPoints(prog.clan_capital_points_delta)}</b>`
      : 'Wird automatisch beim nächsten Sync erfasst.';
    const farmClanValue = prog.has_player_snapshots ? formatInt(prog.capital_contrib) : '—';
    const farmClanMeta = prog.has_player_snapshots
      ? `Clanstadt-Beiträge · Gold: <b>${formatInt(prog.gold_grabbed)}</b><br>Elixier: <b>${formatInt(prog.elixir_grabbed)}</b> · Dunkel: <b>${formatInt(prog.dark_elixir_grabbed)}</b>`
      : 'Wird ab dem ersten Snapshot berechnet.';
    kpiGrid.innerHTML = [
      statCard('CLANKRIEGE (CK)', `${formatInt(wars.clan_stars)} ★`, `Kriege: <b>${formatInt(wars.count)}</b> (S: <b>${wars.wins}</b> / N: <b>${wars.losses}</b> / U: <b>${wars.draws}</b>)<br>Angriffe: <b>${formatInt(wars.attacks_used)}/${formatInt(wars.attacks_possible)}</b> · 3★: <b>${formatInt(wars.three_stars)}</b> · Ø <b>${wars.avg_destruction}%</b>`, true),
      statCard('CWL', `${formatInt(cwl.clan_stars)} ★`, `Runden: <b>${formatInt(cwl.count)}</b> (S: <b>${cwl.wins}</b> / N: <b>${cwl.losses}</b> / U: <b>${cwl.draws}</b>)<br>Angriffe: <b>${formatInt(cwl.attacks_used)}/${formatInt(cwl.attacks_possible)}</b> · 3★: <b>${formatInt(cwl.three_stars)}</b> · Ø <b>${cwl.avg_destruction}%</b>`),
      statCard('ÜBERFALL-WOCHENENDEN', formatInt(raids.total_loot), `Wochenenden: <b>${formatInt(raids.weekends)}</b> · Ø Beute: <b>${formatInt(raids.avg_loot_per_weekend)}</b><br>Angriffe: <b>${formatInt(raids.total_attacks)}</b> · Distrikte: <b>${formatInt(raids.districts_destroyed)}</b>`),
      statCard('CLANSPIELE', formatInt(cg.total_score), `Saisons: <b>${formatInt(cg.seasons)}</b> · Teilnahmen: <b>${formatInt(cg.participants)}</b><br>Ø Punkte pro Teilnahme: <b>${formatInt(cg.avg_score)}</b>`),
      statCard('SPENDEN', clanDonations, `1.000er-Meilensteine: <b>${formatInt(clan.donations.milestones)}</b>${prog.has_player_snapshots ? `<br>Exakt (Karriere-Delta): <b>${formatInt(prog.donations_career)}</b>` : ''}`),
      statCard('TRACKER-PUNKTE', formatPoints(pts.net_points), `Plus: <b>+${formatInt(pts.positive_points)}</b> · Abzüge: <b>${formatInt(pts.negative_points)}</b><br>Buchungen: <b>${formatInt(pts.entries_count)}</b>`, Number(pts.net_points) >= 0),
      statCard('UPGRADES (CLAN)', upgradesValue, upgradesMeta),
      statCard('CLAN-FORTSCHRITT', clanMetaValue, clanMetaSub),
      statCard('CLANSTADT & FARMING', farmClanValue, farmClanMeta),
    ].join('');
    const cats = Object.entries(pts.by_category || {});
    catList.innerHTML = cats.length
      ? cats.map(([cat, val]) => `<div class="stat-cat-chip"><span>${escapeHtml(cat)}</span><strong class="${val < 0 ? 'negative' : ''}">${formatPoints(val)}</strong></div>`).join('')
      : '<p class="empty-state">Keine Punktebuchungen in diesem Zeitraum.</p>';
  }

  renderStatsTable();
}

async function loadStats() {
  const period = $('stats-period').value || 'all_time';
  const playerTag = $('stats-player').value || '__CLAN__';
  const customBox = $('stats-custom-dates');
  customBox.hidden = period !== 'custom';
  const params = new URLSearchParams({ period });
  if (playerTag && playerTag !== '__CLAN__') {
    params.set('player_tag', playerTag);
  }
  if (period === 'custom') {
    const startDate = $('stats-start-date').value;
    const endDate = $('stats-end-date').value;
    if (startDate) params.set('start_date', startDate);
    if (endDate) params.set('end_date', endDate);
  }
  showMessage($('stats-message'), '');
  try {
    const data = await api(`/api/admin/stats?${params.toString()}`);
    renderStats(data);
  } catch (error) {
    showMessage($('stats-message'), error.message, true);
  }
}

async function openAdmin() {
  $('login-card').hidden = true;
  $('admin-app').hidden = false;
  await Promise.all([loadMembers(), loadManualHistory(), loadPointsHistory()]);
  await loadStats();
}

$('login-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  authorization = basicHeader(form.get('username'), form.get('password'));
  const button = event.currentTarget.querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    await api('/api/admin/session');
    await openAdmin();
  } catch (error) {
    authorization = '';
    showMessage($('login-message'), error.message, true);
  } finally {
    button.disabled = false;
  }
});

document.querySelectorAll('.admin-tab').forEach((tab) => tab.addEventListener('click', () => switchPanel(tab.dataset.panel)));
$('logout').addEventListener('click', () => { authorization = ''; window.location.reload(); });
$('reload-manual-history').addEventListener('click', loadManualHistory);
$('reload-member-status').addEventListener('click', loadMembers);
$('reload-points-history').addEventListener('click', loadPointsHistory);
$('reload-stats').addEventListener('click', loadStats);
$('stats-period').addEventListener('change', loadStats);
$('stats-player').addEventListener('change', loadStats);
$('stats-start-date').addEventListener('change', loadStats);
$('stats-end-date').addEventListener('change', loadStats);
$('stats-sort').addEventListener('change', renderStatsTable);
$('stats-table-body').addEventListener('click', (event) => {
  const row = event.target.closest('tr[data-player-tag]');
  if (!row) return;
  $('stats-player').value = row.dataset.playerTag;
  loadStats();
});
$('member-management-select').addEventListener('change', fillMemberStatus);
$('clear-absence').addEventListener('click', async () => {
  const playerTag = $('member-management-select').value;
  if (!playerTag) return;
  const button = $('clear-absence');
  button.disabled = true;
  try {
    await api('/api/admin/member-status', { method: 'PUT', body: JSON.stringify({ player_tag: playerTag, absence_end: null }) });
    showMessage($('member-status-message'), 'Abmeldung aufgehoben; Mitglied ist wieder aktiv.');
    await loadMembers();
  } catch (error) {
    showMessage($('member-status-message'), error.message, true);
  } finally {
    button.disabled = false;
  }
});
async function deleteHistoryEntry(event, messageId, reload) {
  const button = event.target.closest('[data-entry-id]');
  if (!button) return;
  if (!window.confirm('Diese Buchung wirklich löschen?')) return;
  button.disabled = true;
  try {
    await api(`/api/admin/history/${button.dataset.entryId}`, { method: 'DELETE' });
    showMessage($(messageId), 'Buchung gelöscht.');
    await reload();
  } catch (error) {
    showMessage($(messageId), error.message, true);
    button.disabled = false;
  }
}
$('manual-history').addEventListener('click', (event) => deleteHistoryEntry(event, 'manual-action-message', loadManualHistory));

$('adjustment-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const formElement = event.currentTarget;
  const form = new FormData(formElement);
  const selectedTag = form.get('player_tag');
  const isBulk = selectedTag === '__ALL__';
  if (isBulk) {
    const currentCount = adminMembers.filter((member) => Number(member.is_current_clan) === 1).length;
    if (!window.confirm(`Diese Punktebuchung für alle ${currentCount} aktuellen Mitglieder speichern?`)) return;
  }
  const button = event.currentTarget.querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    if (isBulk) {
      const result = await api('/api/admin/adjustments/bulk', {
        method: 'POST',
        body: JSON.stringify({
          category: form.get('category'),
          description: form.get('description'),
          points: Number(form.get('points'))
        })
      });
      showMessage($('adjustment-message'), `Punktebuchung für ${result.count} Mitglieder gespeichert.`);
    } else {
      const payload = {
        player_tag: selectedTag,
        event_key: `admin:${Date.now()}`,
        category: form.get('category'),
        description: form.get('description'),
        points: Number(form.get('points'))
      };
      await api('/api/admin/adjustments', { method: 'POST', body: JSON.stringify(payload) });
      showMessage($('adjustment-message'), 'Punktebuchung gespeichert.');
    }
    formElement.reset();
    formElement.elements.player_tag.value = selectedTag;
    await Promise.all([loadManualHistory(), loadPointsHistory(), loadStats()]);
  } catch (error) {
    showMessage($('adjustment-message'), error.message, true);
  } finally {
    button.disabled = false;
  }
});

$('member-status-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  const absenceEnd = parseDisplayDate(form.get('absence_end_display'));
  if (!absenceEnd) {
    showMessage($('member-status-message'), 'Bitte ein gültiges Datum im Format TT/MM/JJJJ eingeben.', true);
    return;
  }
  const payload = { player_tag: form.get('player_tag'), absence_end: absenceEnd };
  const button = event.currentTarget.querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    await api('/api/admin/member-status', { method: 'PUT', body: JSON.stringify(payload) });
    showMessage($('member-status-message'), 'Abmeldung gespeichert.');
    await loadMembers();
  } catch (error) {
    showMessage($('member-status-message'), error.message, true);
  } finally {
    button.disabled = false;
  }
});

$('sync-now').addEventListener('click', async () => {
  const button = $('sync-now');
  const resultPanel = $('sync-result');
  button.disabled = true;
  resultPanel.hidden = false;
  resultPanel.textContent = 'Synchronisierung läuft …';
  try {
    const result = await api('/api/admin/sync', { method: 'POST' });
    resultPanel.textContent = JSON.stringify(result, null, 2);
    await Promise.all([loadMembers(), loadManualHistory(), loadPointsHistory(), loadStats()]);
  } catch (error) {
    resultPanel.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

}
