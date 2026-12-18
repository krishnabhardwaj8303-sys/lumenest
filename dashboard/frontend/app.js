'use strict';
/* Lumenest dashboard. Display only: every status, alert, dose and validity decision comes from the backend
   (which runs the tested Phase-3 engine). Nothing in this file re-implements measurement or alert logic. */
const $ = (id) => document.getElementById(id);
const POLL_MS = 1000;
const MAX_POINTS = 7200;
const STATE_MSG = {
  INITIALIZING: 'Starting up\u2026',
  NORMAL: 'Measurement valid.',
  LOW_IRRADIANCE: 'Response stayed below the threshold for the configured time.',
  REPOSITION: 'Sensor head tilted beyond the limit \u2013 reposition it.',
  INVALID: 'Reading not usable (ambient light, implausible counts or head moving).',
  SATURATED: 'Sensor saturated \u2013 add the ND window or reduce the light.',
  SENSOR_FAULT: 'A sensor is not responding \u2013 check the connections.'
};
const BAND_COLORS = {2: '255,184,77', 3: '255,138,61', 4: '180,140,255', 5: '255,107,214', 6: '255,93,108'};
let points = [], lastSeq = 0, fails = 0, lastState = null, settingsDirty = false, profilesLoaded = false;
let simBuilt = false, resetArmed = null, pollCount = 0, lastProfilesKey = '';

async function api(method, path, body) {
  const r = await fetch(path, { method, cache: 'no-store',
    headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined });
  let data = null;
  try { data = await r.json(); } catch (e) { /* not JSON */ }
  if (!r.ok) {
    const err = new Error(data && data.error ? data.error.message : r.status + ' ' + r.statusText);
    err.details = data && data.error ? data.error.details : null;
    throw err;
  }
  return data;
}

function fmt(x) {                       // same width rules as the instrument display
  if (x === null || x === undefined || Number.isNaN(x)) return '--';
  if (x < 0) x = 0;
  if (x >= 999999.5) return '>1e6';
  if (x < 10) return x.toFixed(3);
  if (x < 100) return x.toFixed(2);
  if (x < 999.5) return x.toFixed(1);
  return x.toFixed(0);
}
const mmss = (ms) => { const s = Math.floor(ms / 1000); return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0'); };
const hms = (s) => { s = Math.floor(s); return [Math.floor(s / 3600), Math.floor(s % 3600 / 60), s % 60].map((v) => String(v).padStart(2, '0')).join(':'); };
const pillClass = (name) => ({ OK: 'ok', VALID: 'ok', NORMAL: 'ok', UNKNOWN: 'warn', DEGRADED: 'warn', AMBIENT_CONTAMINATED: 'warn', IMPLAUSIBLE: 'warn' }[name] || 'bad');
function setPill(el, text, cls) { el.textContent = text; el.className = 'pill ' + (cls || ''); }

// ------------------------------------------------------------------ rendering
function renderState(st) {
  lastState = st;
  const sim = st.simulated;
  $('source-badge').textContent = st.source + ' DATA';
  $('source-badge').className = 'badge ' + (sim ? 'badge-sim' : 'badge-real');
  $('sim-banner').hidden = !sim;
  $('sim-card').hidden = st.mode !== 'internal-simulator';
  const warns = (st.warnings || []).concat(st.last_error ? ['backend error: ' + st.last_error] : []);
  $('warn-banner').hidden = warns.length === 0; $('warn-banner').textContent = warns.join(' | ');
  $('clock').textContent = 'sim ' + mmss(st.sim_time_ms) + ' \u00b7 ' + st.wall_utc.slice(11, 19) + ' UTC';
  if (!st.ready) { $('alert-state').textContent = 'WAITING'; $('alert-msg').textContent = 'No sample yet.'; return; }

  const a = st.alert;
  $('status-card').dataset.state = a.state_name;
  $('alert-state').textContent = a.state_name;
  $('alert-msg').textContent = STATE_MSG[a.state_name] + (a.acknowledged && a.state_name !== 'NORMAL' ? ' (acknowledged)' : '');
  $('btn-ack').disabled = !a.needs_ack;
  const showLow = a.low_elapsed_ms > 0 && a.state_name !== 'LOW_IRRADIANCE';
  $('low-progress').hidden = !showLow;
  if (showLow) {
    $('low-bar').style.width = Math.min(100, 100 * a.low_elapsed_ms / a.low_duration_ms) + '%';
    $('low-text').textContent = 'below threshold ' + Math.floor(a.low_elapsed_ms / 1000) + ' / ' + Math.floor(a.low_duration_ms / 1000) + ' s';
  }
  const on = st.display.buzzer_on;
  $('buzzer-dot').className = 'dot' + (on ? ' on' : '');
  $('buzzer-text').textContent = a.alarm_active ? 'buzzer: ' + a.pattern_name.toLowerCase().replace('_', ' ') + (on ? ' (sounding)' : '') : 'buzzer off';

  const r = st.reading;
  $('kpi-value').textContent = r.value_valid ? fmt(r.value) : '\u2014';
  $('kpi-unit').textContent = r.unit_label;
  setPill($('kpi-valid'), r.value_valid ? 'VALID' : 'NOT COUNTED', r.value_valid ? 'ok' : 'warn');
  let why = '';
  if (!r.value_valid) why = r.reason_names.length ? r.reason_names.join(', ') : (st.tilt.state_name !== 'OK' ? 'tilt: ' + st.tilt.state_name : r.validity_name);
  $('kpi-sub').textContent = r.value_valid ? 'raw relative response ' + fmt(r.relative_response) : 'sample not counted: ' + why;

  const d = st.dose;
  $('dose-label').textContent = d.label;
  $('kpi-dose').textContent = fmt(d.value);
  $('kpi-dose-unit').textContent = d.unit_label;
  $('kpi-dose-sub').textContent = 'valid ' + d.valid_s.toFixed(0) + ' s \u00b7 paused ' + d.paused_s.toFixed(0) + ' s \u00b7 gaps ' + d.gap_s.toFixed(0) + ' s';

  const s = st.session;
  $('kpi-duration').textContent = hms(s.duration_s);
  $('kpi-session-sub').textContent = s.state_name + (s.record_id ? ' \u00b7 record #' + s.record_id : '');
  const t = st.tilt;
  $('kpi-tilt').textContent = t.tilt_deg === null ? '--' : t.tilt_deg.toFixed(1);
  $('kpi-tilt-sub').textContent = t.state_name + ' \u00b7 limit ' + t.limit_deg + '\u00b0';
  $('kpi-temp').textContent = st.temperature.valid ? st.temperature.temp_c.toFixed(1) : '--';
  $('kpi-temp-sub').textContent = st.temperature.valid ? 'SI7021 valid' : 'no valid temperature';
  const p = st.profile;
  $('kpi-profile').textContent = p.id + ' v' + p.version;
  $('kpi-profile-sub').textContent = (p.physical_allowed ? 'physical units (reference calibrated)' : 'relative response only') + ' \u00b7 fit data: ' + p.data_source;
  $('thr-unit').textContent = '(' + (p.physical_allowed ? 'uW/cm2/nm' : 'a.u.') + ')';

  const sn = st.sensors;
  setPill($('s-light'), sn.light.state_name + ' / ' + sn.light.status_name, pillClass(sn.light.state_name));
  setPill($('s-imu'), sn.imu.state_name + ' / ' + sn.imu.status_name, pillClass(sn.imu.state_name));
  setPill($('s-temp'), sn.temp.state_name + ' / ' + sn.temp.status_name, pillClass(sn.temp.state_name));
  setPill($('s-validity'), r.validity_name, pillClass(r.validity_name));
  $('s-reasons').textContent = r.reason_names.join(', ');
  const c = r.counts;
  $('s-counts').textContent = [c.clear, c.red, c.green, c.blue].map((v) => v === null ? 'n/a' : Math.round(v)).join(' / ');
  const cp = st.compensation;
  $('c-tilt').textContent = (cp.tilt.enabled ? 'ON' : 'OFF') + ' \u00b7 ' + cp.tilt.name;
  $('c-temp').textContent = (cp.temp.enabled ? 'ON' : 'OFF') + ' \u00b7 ' + cp.temp.name;
  $('oled').textContent = st.display.lines.map((l) => l.padEnd(21)).join('\n');
  syncSettings(st.settings);
  const hasSession = !!s.record_id;
  $('btn-start').disabled = s.state_name === 'RUNNING';
  $('btn-stop').disabled = s.state_name !== 'RUNNING';
  $('btn-reset').disabled = s.state_name === 'IDLE';
  $('session-msg').textContent = s.state_name === 'IDLE' ? 'Start a session to integrate dose and log data.'
    : 'Session #' + s.record_id + ' ' + s.state_name.toLowerCase() + ' \u2014 logging to ' + s.file;
  $('btn-export').classList.toggle('disabled', !hasSession);
}

function renderAlerts(data) {
  const body = $('alert-rows');
  if (!data.events.length) { body.innerHTML = '<tr><td colspan="5" class="sub">no alert events yet</td></tr>'; return; }
  body.textContent = '';
  data.events.forEach((e) => {
    const tr = document.createElement('tr');
    [mmss(e.t_ms), e.wall_utc.replace('T', ' ').replace('Z', ''), e.kind === 'ack' ? 'ACKNOWLEDGED' : 'STATE CHANGE',
     e.kind === 'ack' ? '' : e.from_state, e.to_state].forEach((v) => { const td = document.createElement('td'); td.textContent = v; tr.appendChild(td); });
    body.appendChild(tr);
  });
}

function renderSessions(data) {
  const body = $('session-rows');
  if (!data.sessions.length) { body.innerHTML = '<tr><td colspan="7" class="sub">no sessions yet</td></tr>'; return; }
  body.textContent = '';
  data.sessions.forEach((s) => {
    const tr = document.createElement('tr');
    const cells = ['#' + s.record_id, s.started_wall.replace('T', ' ').replace('Z', ''), hms(s.duration_s), s.samples,
                   fmt(s.dose) + ' ' + (s.dose_unit || ''), s.status];
    cells.forEach((v) => { const td = document.createElement('td'); td.textContent = v; tr.appendChild(td); });
    const td = document.createElement('td'); const a = document.createElement('a');
    a.href = '/api/sessions/' + s.record_id + '/export.csv'; a.textContent = 'CSV'; a.download = s.file; a.dataset.testid = 'dl-' + s.record_id;
    td.appendChild(a); tr.appendChild(td); body.appendChild(tr);
  });
}

// ------------------------------------------------------------------ chart
function drawChart() {
  const cv = $('chart'), dpr = window.devicePixelRatio || 1;
  const w = cv.clientWidth, h = cv.clientHeight;
  if (!w || !h) return;
  cv.width = w * dpr; cv.height = h * dpr;
  const g = cv.getContext('2d'); g.scale(dpr, dpr);
  const pad = { l: 56, r: 12, t: 12, b: 26 }, pw = w - pad.l - pad.r, ph = h - pad.t - pad.b;
  const win = parseInt($('chart-window').value, 10);
  let pts = points;
  const tNow = pts.length ? pts[pts.length - 1].t_ms : 0;
  if (win > 0 && pts.length) pts = pts.filter((p) => p.t_ms >= tNow - win * 1000);
  g.clearRect(0, 0, w, h);
  const thr = pts.length ? pts[pts.length - 1].threshold : null;
  const vals = pts.filter((p) => p.value_valid && p.value !== null).map((p) => p.value);
  let hi = Math.max(1e-6, ...(vals.length ? vals : [1]), thr || 0) * 1.15;
  const t0 = pts.length ? pts[0].t_ms : 0, t1 = pts.length ? pts[pts.length - 1].t_ms : 1, span = Math.max(1, t1 - t0);
  const X = (t) => pad.l + (t - t0) / span * pw, Y = (v) => pad.t + ph - Math.min(v, hi) / hi * ph;
  g.font = '11px Consolas, monospace'; g.fillStyle = '#8fa3c0'; g.strokeStyle = '#1d2c47'; g.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const v = hi * i / 4, y = Y(v);
    g.beginPath(); g.moveTo(pad.l, y); g.lineTo(w - pad.r, y); g.stroke();
    g.textAlign = 'right'; g.fillText(fmt(v), pad.l - 6, y + 4);
  }
  g.textAlign = 'center';
  for (let i = 0; i <= 4; i++) { const t = t0 + span * i / 4; g.textAlign = i === 0 ? 'left' : (i === 4 ? 'right' : 'center'); g.fillText(mmss(t), pad.l + pw * i / 4, h - 8); }
  if (!pts.length) { g.fillStyle = '#8fa3c0'; g.textAlign = 'center'; g.fillText('waiting for data\u2026', w / 2, h / 2); $('chart-info').textContent = ''; return; }
  // alert bands
  let i = 0;
  while (i < pts.length) {
    const st = pts[i].alert_state;
    let j = i; while (j + 1 < pts.length && pts[j + 1].alert_state === st) j++;
    if (BAND_COLORS[st]) { g.fillStyle = 'rgba(' + BAND_COLORS[st] + ',0.18)'; g.fillRect(X(pts[i].t_ms), pad.t, Math.max(2, X(pts[j].t_ms) - X(pts[i].t_ms)), ph); }
    i = j + 1;
  }
  if (thr !== null) {                                    // threshold
    g.strokeStyle = '#ffb84d'; g.setLineDash([6, 4]); g.beginPath(); g.moveTo(pad.l, Y(thr)); g.lineTo(w - pad.r, Y(thr)); g.stroke(); g.setLineDash([]);
  }
  g.strokeStyle = '#4fb3ff'; g.lineWidth = 2; g.beginPath(); let pen = false;
  pts.forEach((p) => {
    if (p.value_valid && p.value !== null) { const x = X(p.t_ms), y = Y(p.value); if (pen) g.lineTo(x, y); else g.moveTo(x, y); pen = true; }
    else pen = false;
  });
  g.stroke();
  g.strokeStyle = '#ff5d6c'; g.lineWidth = 2;
  pts.forEach((p) => { if (!p.value_valid) { const x = X(p.t_ms); g.beginPath(); g.moveTo(x, pad.t + ph - 7); g.lineTo(x, pad.t + ph); g.stroke(); } });
  const bad = pts.filter((p) => !p.value_valid).length;
  $('chart-info').textContent = pts.length + ' samples \u00b7 ' + bad + ' not counted';
  cv.setAttribute('aria-label', 'Response versus time, ' + pts.length + ' samples, latest ' + (vals.length ? fmt(vals[vals.length - 1]) : 'none'));
}

// --------------------------------------------------------------- settings
const SET_FIELDS = ['sampling_interval_ms', 'low_threshold', 'low_duration_s', 'tilt_limit_deg', 'tilt_hysteresis_deg'];
const SET_BOOLS = ['temp_comp', 'tilt_comp', 'imu_required'];
function fillSettings(s) {
  const f = $('settings-form');
  SET_FIELDS.forEach((k) => { f.elements[k].value = s[k]; });
  SET_BOOLS.forEach((k) => { f.elements[k].checked = !!s[k]; });
  if (f.elements.profile_id.options.length) f.elements.profile_id.value = s.profile_id;
}
function syncSettings(s) { if (!settingsDirty && !$('settings-form').contains(document.activeElement)) fillSettings(s); }

async function loadProfiles(force) {
  const data = await api('GET', '/api/profiles');
  const key = JSON.stringify(data.profiles.map((p) => p.id + p.version));
  const sel = $('profile-select');
  if (key !== lastProfilesKey || force) {
    sel.textContent = '';
    data.profiles.forEach((p) => { const o = document.createElement('option'); o.value = p.id; o.textContent = p.id + ' v' + p.version + ' (' + p.unit + ')'; sel.appendChild(o); });
    lastProfilesKey = key;
  }
  if (lastState) sel.value = lastState.settings.profile_id;
}

$('settings-form').addEventListener('input', () => { settingsDirty = true; });
$('settings-form').addEventListener('submit', async (ev) => {
  ev.preventDefault();
  const f = $('settings-form'), body = {}, msg = $('settings-msg');
  SET_FIELDS.forEach((k) => { body[k] = Number(f.elements[k].value); });
  SET_BOOLS.forEach((k) => { body[k] = f.elements[k].checked; });
  body.profile_id = f.elements.profile_id.value;
  try {
    const saved = await api('POST', '/api/settings', body);
    settingsDirty = false; fillSettings(saved);
    msg.className = 'form-msg ok'; msg.textContent = 'Saved. Settings are kept after restart.';
    pollNow();
  } catch (e) {
    msg.className = 'form-msg err'; msg.textContent = (e.details && e.details.length ? e.details.join(' \u2022 ') : e.message);
  }
});
$('btn-revert').addEventListener('click', () => { settingsDirty = false; if (lastState) fillSettings(lastState.settings); $('settings-msg').textContent = ''; });

// ---------------------------------------------------------------- session / ack
async function act(path, label) {
  try { await api('POST', path); $('session-msg').dataset.err = ''; } catch (e) { $('session-msg').textContent = label + ': ' + e.message; }
  await refreshSessions(); pollNow();
}
$('btn-start').addEventListener('click', () => act('/api/session/start', 'Start'));
$('btn-stop').addEventListener('click', () => act('/api/session/stop', 'Stop'));
$('btn-reset').addEventListener('click', () => {
  const b = $('btn-reset');
  if (resetArmed) { clearTimeout(resetArmed); resetArmed = null; b.textContent = 'Reset'; act('/api/session/reset', 'Reset'); return; }
  b.textContent = 'Confirm reset';
  resetArmed = setTimeout(() => { resetArmed = null; b.textContent = 'Reset'; }, 3500);
});
$('btn-export').addEventListener('click', (ev) => {
  if (!lastState || !lastState.session.record_id) { ev.preventDefault(); $('session-msg').textContent = 'No active session to export. Start a session, or download a past one from the table.'; }
});
$('btn-ack').addEventListener('click', async () => { try { await api('POST', '/api/alerts/ack'); } catch (e) { /* already acknowledged */ } pollNow(); });
$('chart-window').addEventListener('change', drawChart);
window.addEventListener('resize', drawChart);

async function refreshSessions() { try { renderSessions(await api('GET', '/api/sessions')); } catch (e) { /* shown by connection banner */ } }

// -------------------------------------------------------------- simulator
const SIM_SLIDERS = [['led_percent', 'LED intensity', '%', 0, 100, 1], ['distance_cm', 'Distance', 'cm', 5, 100, 1],
  ['tilt_deg', 'Head tilt', '\u00b0', 0, 90, 1], ['ambient_counts', 'Ambient light', 'counts', 0, 30000, 100],
  ['noise_pct', 'Sensor noise', '%', 0, 20, 0.5], ['room_temp_c', 'Room temperature', '\u00b0C', -10, 60, 0.5],
  ['invalid_rate_pct', 'Invalid-sample rate', '%', 0, 100, 5]];
const SIM_TOGGLES = [['nd_window', 'ND window fitted'], ['warmup_enabled', 'LED warm-up drift'], ['report_ambient', 'Ambient measurement available'],
  ['disconnect_light', 'Disconnect light sensor'], ['disconnect_imu', 'Disconnect tilt sensor'], ['disconnect_temp', 'Disconnect temperature sensor']];
const INVALID_MODES = ['none', 'negative', 'nan', 'inconsistent', 'wrong_config', 'bus_error'];
const SCALES = [1, 2, 5, 10, 20];

async function simSet(patch) { try { await api('POST', '/api/sim', patch); } catch (e) { $('scn-active').textContent = e.message; } pollNow(); }

function buildSim(sim) {
  const grid = $('sim-grid'); grid.textContent = '';
  SIM_SLIDERS.forEach(([key, label, unit, lo, hi, step]) => {
    const d = document.createElement('div'); d.className = 'ctl';
    d.innerHTML = '<div class="ctl-head"><span>' + label + '</span><b><span id="v-' + key + '"></span> ' + unit + '</b></div>' +
      '<input type="range" id="c-' + key + '" data-testid="sim-' + key + '" min="' + lo + '" max="' + hi + '" step="' + step + '">';
    grid.appendChild(d);
    const inp = d.querySelector('input');
    inp.addEventListener('input', () => { $('v-' + key).textContent = inp.value; });
    inp.addEventListener('change', () => simSet({ [key]: Number(inp.value) }));
  });
  SIM_TOGGLES.forEach(([key, label]) => {
    const d = document.createElement('label'); d.className = 'tog';
    d.innerHTML = '<input type="checkbox" id="c-' + key + '" data-testid="sim-' + key + '"> ' + label;
    grid.appendChild(d);
    d.querySelector('input').addEventListener('change', (e) => simSet({ [key]: e.target.checked }));
  });
  const m = document.createElement('div'); m.className = 'ctl';
  m.innerHTML = '<div class="ctl-head"><span>Invalid-sample type</span></div><select id="c-invalid_mode" data-testid="sim-invalid_mode">' +
    INVALID_MODES.map((x) => '<option>' + x + '</option>').join('') + '</select>';
  grid.appendChild(m); m.querySelector('select').addEventListener('change', (e) => simSet({ invalid_mode: e.target.value }));
  const t = document.createElement('div'); t.className = 'ctl';
  t.innerHTML = '<div class="ctl-head"><span>Simulation speed</span></div><select id="c-time_scale" data-testid="sim-time_scale">' +
    SCALES.map((x) => '<option value="' + x + '">' + x + '\u00d7 real time</option>').join('') + '</select>';
  grid.appendChild(t); t.querySelector('select').addEventListener('change', (e) => simSet({ time_scale: Number(e.target.value) }));
  const acts = document.createElement('div'); acts.className = 'ctl';
  acts.innerHTML = '<div class="ctl-head"><span>Actions</span></div><div class="btn-row"><button type="button" class="btn" data-testid="sim-bump">Bump head</button>' +
    '<button type="button" class="btn" data-testid="sim-warmup">Restart warm-up</button><button type="button" class="btn" data-testid="sim-defaults">Defaults</button></div>';
  grid.appendChild(acts);
  const post = (a) => async () => { try { await api('POST', '/api/sim/action', { action: a }); } catch (e) { $('scn-active').textContent = e.message; } pollNow(); };
  acts.querySelector('[data-testid=sim-bump]').addEventListener('click', post('bump'));
  acts.querySelector('[data-testid=sim-warmup]').addEventListener('click', post('restart_warmup'));
  acts.querySelector('[data-testid=sim-defaults]').addEventListener('click', post('reset_defaults'));
  const sb = $('scn-buttons'); sb.textContent = '';
  Object.entries(sim.scenarios).forEach(([name, title]) => {
    const b = document.createElement('button'); b.type = 'button'; b.className = 'btn'; b.textContent = name; b.title = title; b.dataset.testid = 'scn-' + name;
    b.addEventListener('click', async () => { try { await api('POST', '/api/sim/scenario', { name }); } catch (e) { $('scn-active').textContent = e.message; } pollNow(); });
    sb.appendChild(b);
  });
  simBuilt = true;
}
function renderSim(sim) {
  if (!simBuilt) buildSim(sim);
  const c = sim.controls, act = document.activeElement;
  SIM_SLIDERS.forEach(([key]) => { const el = $('c-' + key); if (el !== act) el.value = c[key]; $('v-' + key).textContent = c[key]; });
  SIM_TOGGLES.forEach(([key]) => { const el = $('c-' + key); if (el !== act) el.checked = !!c[key]; });
  if ($('c-invalid_mode') !== act) $('c-invalid_mode').value = c.invalid_mode;
  if ($('c-time_scale') !== act) $('c-time_scale').value = String(c.time_scale);
  $('scn-active').textContent = sim.scenario ? 'running: ' + sim.scenario.name + ' \u2013 ' + sim.scenario.title : '';
}

// ----------------------------------------------------------------- polling
let timer = null;
function pollNow() { clearTimeout(timer); poll(); }
async function poll() {
  try {
    const [st, hist] = await Promise.all([api('GET', '/api/state'), api('GET', '/api/history?since=' + lastSeq)]);
    if (hist.latest_seq < lastSeq) { points = []; lastSeq = 0; }            // backend restarted
    if (hist.points.length) { points = points.concat(hist.points); if (points.length > MAX_POINTS) points = points.slice(-MAX_POINTS); lastSeq = hist.latest_seq; }
    fails = 0; $('error-banner').hidden = true;
    $('conn').textContent = 'connected'; $('conn').className = 'conn conn-ok';
    renderState(st); drawChart();
    pollCount++;
    const extra = [api('GET', '/api/alerts?limit=50').then(renderAlerts)];
    if (!profilesLoaded) { profilesLoaded = true; extra.push(loadProfiles(true).then(() => fillSettings(st.settings))); }
    if (pollCount % 5 === 1) extra.push(refreshSessions());
    if (st.mode === 'internal-simulator') extra.push(api('GET', '/api/sim').then(renderSim));
    await Promise.all(extra);
  } catch (e) {
    fails++;
    if (fails >= 2) {
      $('conn').textContent = 'connection lost'; $('conn').className = 'conn conn-bad';
      $('error-banner').hidden = false; $('error-banner').textContent = 'Cannot reach the Lumenest backend (' + e.message + '). Retrying every second \u2013 is run_dashboard.py still running?';
    }
  } finally { timer = setTimeout(poll, POLL_MS); }
}
poll();
