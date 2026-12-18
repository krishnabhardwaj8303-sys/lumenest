// Real-browser UI tests for the Lumenest dashboard. Starts the real Python backend, drives the real page in headless
// Chromium, asserts on what the page displays, and saves screenshots.
//   Linux:   npm install   (bundled Chromium)         then   node run_ui_tests.mjs
//   Windows: set CHROME_PATH to chrome.exe or msedge.exe,  npm install --omit=optional,  node run_ui_tests.mjs
// Environment: LUMENEST_UI_NODE_MODULES (dir containing puppeteer-core), SCREENSHOT_DIR, RESULTS_JSON
import { createRequire } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import { spawn } from 'node:child_process';
import path from 'node:path';
import fs from 'node:fs';
import os from 'node:os';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '..');
const nm = process.env.LUMENEST_UI_NODE_MODULES || path.join(here, 'node_modules');
const req = createRequire(path.join(nm, 'noop.js'));
const puppeteer = (await import(pathToFileURL(req.resolve('puppeteer-core')).href)).default;
let executablePath = process.env.CHROME_PATH, chromeArgs = ['--no-sandbox'];
if (!executablePath) {
  const chromium = (await import(pathToFileURL(req.resolve('@sparticuz/chromium')).href)).default;
  executablePath = await chromium.executablePath(); chromeArgs = [...chromium.args, '--no-sandbox'];
}
const shotDir = process.env.SCREENSHOT_DIR || path.join(root, 'docs', 'screenshots');
fs.mkdirSync(shotDir, { recursive: true });
const python = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3');

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'lumenest-ui-'));
const port = 8800 + Math.floor(Math.random() * 150);
const base = `http://127.0.0.1:${port}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let backend = null;
function startBackend(extra = []) {
  backend = spawn(python, ['run_dashboard.py', '--no-browser', '--port', String(port), '--seed', '7',
    '--data-dir', path.join(tmp, 'data'), '--settings', path.join(tmp, 'settings.json'), ...extra], { cwd: root, stdio: 'ignore' });
}
async function waitHealth() { for (let i = 0; i < 60; i++) { try { if ((await fetch(base + '/api/health')).ok) return; } catch (e) {} await sleep(250); } throw new Error('backend did not start'); }
const get = (p) => fetch(base + p).then((r) => r.json());
const post = (p, b) => fetch(base + p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b || {}) }).then((r) => r.json());

const results = [];
async function test(name, fn) {
  const t0 = Date.now();
  try { await fn(); results.push({ name, status: 'PASS', ms: Date.now() - t0 }); console.log('PASS ', name); }
  catch (e) {
    results.push({ name, status: 'FAIL', error: String(e.message || e), ms: Date.now() - t0 }); console.log('FAIL ', name, '-', e.message || e);
    try { await page.screenshot({ path: path.join(process.env.FAIL_SHOT_DIR || os.tmpdir(), 'FAILED_' + name.split(' ')[0] + '.png'), fullPage: true }); } catch (_) {}
  }
}
const assert = (c, m) => { if (!c) throw new Error(m || 'assertion failed'); };

startBackend(); await waitHealth();
const browser = await puppeteer.launch({ args: chromeArgs, executablePath, headless: 'shell', defaultViewport: { width: 1440, height: 1500 } });
const page = await browser.newPage();
const pageErrors = [];
page.on('pageerror', (e) => pageErrors.push(e.message));
page.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) pageErrors.push('console.error: ' + m.text()); });
const txt = (id) => page.$eval(`[data-testid="${id}"]`, (e) => e.textContent.trim());
const wait = (fn, arg, ms = 12000) => page.waitForFunction(fn, { timeout: ms, polling: 200 }, arg);
const stateIs = (s) => wait((x) => document.querySelector('[data-testid="alert-state"]').textContent === x, s);
const setRange = (id, v) => page.$eval(`[data-testid="${id}"]`, (el, val) => { el.value = val; el.dispatchEvent(new Event('input', { bubbles: true })); el.dispatchEvent(new Event('change', { bubbles: true })); }, String(v));
const shot = (n, full = false) => page.screenshot({ path: path.join(shotDir, n + '.png'), fullPage: full });
const defaults = async () => { await post('/api/sim/action', { action: 'reset_defaults' }); };

await page.goto(base + '/'); await sleep(500);
await post('/api/sim', { time_scale: 10 });

await test('UI-01 page loads with Lumenest branding and no JavaScript errors', async () => {
  assert((await page.title()).includes('Lumenest'), 'title');
  assert((await page.$eval('.brand-name', (e) => e.textContent)) === 'LUMENEST', 'brand');
  await wait(() => document.querySelector('[data-testid="conn"]').textContent === 'connected');
  assert(pageErrors.length === 0, 'JS errors: ' + pageErrors.join(' | '));
});
await test('UI-02 simulated data is clearly marked (badge + banner + OLED + simulator panel)', async () => {
  assert((await txt('source-badge')) === 'SIMULATED DATA', 'badge');
  assert(await page.$eval('[data-testid="sim-banner"]', (e) => !e.hidden && /SIMULATED DATA/.test(e.textContent)), 'banner');
  await wait(() => /SIMULATED/.test(document.querySelector('[data-testid="oled"]').textContent));
  assert(await page.$eval('[data-testid="sim-card"]', (e) => !e.hidden), 'sim panel');
});
await test('UI-03 live readings update every second (sim clock + value change)', async () => {
  await wait(() => document.querySelector('[data-testid="alert-state"]').textContent === 'NORMAL');
  const clock1 = await page.$eval('#clock', (e) => e.textContent); await sleep(2300);
  const clock2 = await page.$eval('#clock', (e) => e.textContent);
  assert(clock1 !== clock2, 'clock did not advance');
  assert(/^\d+\.\d+$/.test(await txt('kpi-value')), 'value not numeric: ' + await txt('kpi-value'));
});
await test('UI-04 graph draws and keeps growing', async () => {
  const n1 = parseInt((await txt('chart-info')).split(' ')[0], 10); await sleep(2500);
  const n2 = parseInt((await txt('chart-info')).split(' ')[0], 10);
  assert(n2 > n1, `sample count did not grow (${n1} -> ${n2})`);
  const drawn = await page.$eval('[data-testid="chart"]', (c) => { const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 0; i < d.length; i += 4) if (d[i + 2] > 200 && d[i] < 120) n++; return n; });
  assert(drawn > 200, 'no blue line pixels found on the canvas (' + drawn + ')');
  await shot('01_dashboard_normal');
});
await test('UI-05 REPOSITION alert from simulated tilt; acknowledge works; history shows it', async () => {
  await setRange('sim-tilt_deg', 30); await stateIs('REPOSITION');
  assert(await page.$eval('[data-testid="btn-ack"]', (b) => !b.disabled), 'ack should be enabled');
  await shot('02_alert_reposition');
  await page.click('[data-testid="btn-ack"]');
  await wait(() => /acknowledged/.test(document.querySelector('[data-testid="alert-msg"]').textContent));
  assert(await page.$eval('[data-testid="btn-ack"]', (b) => b.disabled), 'ack should be disabled after acknowledging');
  const rows = await page.$$eval('#alert-rows tr', (r) => r.map((x) => x.textContent));
  assert(rows.some((r) => /REPOSITION/.test(r)) && rows.some((r) => /ACKNOWLEDGED/.test(r)), 'alert history missing entries');
  await setRange('sim-tilt_deg', 0); await stateIs('NORMAL');
});
await test('UI-06 SATURATED alert when the ND window is removed', async () => {
  await setRange('sim-led_percent', 100); await page.click('[data-testid="sim-nd_window"]'); await stateIs('SATURATED');
  assert((await txt('s-validity')) === 'SATURATED', 'validity pill');
  await shot('03_alert_saturated');
  await page.click('[data-testid="sim-nd_window"]'); await setRange('sim-led_percent', 60); await stateIs('NORMAL');
});
await test('UI-07 SENSOR_FAULT on disconnected light sensor and recovery', async () => {
  await page.click('[data-testid="sim-disconnect_light"]'); await stateIs('SENSOR_FAULT');
  assert(/NOT_RESPONDING|DISCONNECTED|DEGRADED/.test(await txt('s-light')), 'sensor pill: ' + await txt('s-light'));
  await shot('04_alert_sensor_fault');
  await page.click('[data-testid="sim-disconnect_light"]'); await stateIs('NORMAL');
});
await test('UI-08 INVALID alert from ambient-light contamination; dose pauses', async () => {
  await post('/api/session/start'); await sleep(1500);
  await setRange('sim-ambient_counts', 12000); await stateIs('INVALID');
  const p1 = await page.$eval('#kpi-dose-sub', (e) => e.textContent); await sleep(2500);
  const p2 = await page.$eval('#kpi-dose-sub', (e) => e.textContent);
  const paused = (s) => parseInt(/paused (\d+)/.exec(s)[1], 10);
  assert(paused(p2) > paused(p1), `paused time should grow while invalid (${p1} -> ${p2})`);
  await shot('05_alert_invalid');
  await setRange('sim-ambient_counts', 0); await stateIs('NORMAL');
});
await test('UI-09 LOW_IRRADIANCE after the configured duration (settings form + LED slider)', async () => {
  await page.$eval('[name="low_duration_s"]', (e) => { e.value = 10; e.dispatchEvent(new Event('input', { bubbles: true })); });
  await page.click('[data-testid="btn-apply"]'); await wait(() => /Saved/.test(document.querySelector('[data-testid="settings-msg"]').textContent));
  await setRange('sim-led_percent', 8); await stateIs('LOW_IRRADIANCE');
  await shot('06_alert_low_irradiance');
  await setRange('sim-led_percent', 60); await stateIs('NORMAL');
});
await test('UI-10 session start / stop / reset, export and history table', async () => {
  await post('/api/session/reset'); await wait(() => document.querySelector('[data-testid="kpi-session-state"]').textContent.startsWith('IDLE'));
  await page.click('[data-testid="btn-start"]'); await wait(() => document.querySelector('[data-testid="kpi-session-state"]').textContent.startsWith('RUNNING'));
  await sleep(2500);
  assert((await txt('kpi-duration')) !== '00:00:00', 'duration should advance');
  const csv = await page.evaluate(async () => (await fetch('/api/export.csv')).text());
  assert(csv.startsWith('# source=SIMULATED'), 'CSV header');
  assert(csv.split('\n').length > 4, 'CSV should contain rows');
  await page.click('[data-testid="btn-stop"]'); await wait(() => document.querySelector('[data-testid="kpi-session-state"]').textContent.startsWith('STOPPED'));
  await page.click('[data-testid="btn-reset"]'); await sleep(300); await page.click('[data-testid="btn-reset"]');
  await wait(() => document.querySelector('[data-testid="kpi-session-state"]').textContent.startsWith('IDLE'));
  await wait(() => document.querySelectorAll('#session-rows tr td a').length >= 1);
  assert(await page.$eval('#session-rows', (e) => /completed/.test(e.textContent)), 'history should show a completed session');
});
await test('UI-11 settings validation errors are shown and settings persist across reload', async () => {
  // 12 passes the browser's own min/max check but violates the server rule "hysteresis < tilt limit (10)"
  await page.$eval('[name="tilt_hysteresis_deg"]', (e) => { e.value = 12; e.dispatchEvent(new Event('input', { bubbles: true })); });
  await page.click('[data-testid="btn-apply"]');
  await wait(() => /smaller than tilt_limit_deg/.test(document.querySelector('[data-testid="settings-msg"]').textContent));
  assert(await page.$eval('[data-testid="settings-msg"]', (e) => e.classList.contains('err')), 'error styling');
  await page.$eval('[name="tilt_hysteresis_deg"]', (e) => { e.value = 3; e.dispatchEvent(new Event('input', { bubbles: true })); });
  await page.$eval('[name="low_threshold"]', (e) => { e.value = 42; e.dispatchEvent(new Event('input', { bubbles: true })); });
  await page.click('[data-testid="btn-apply"]'); await wait(() => /Saved/.test(document.querySelector('[data-testid="settings-msg"]').textContent));
  await page.reload(); await wait(() => document.querySelector('[data-testid="conn"]').textContent === 'connected'); await sleep(1500);
  assert((await page.$eval('[name="low_threshold"]', (e) => e.value)) === '42', 'threshold not kept after reload');
  assert((await page.$eval('[name="tilt_hysteresis_deg"]', (e) => e.value)) === '3', 'hysteresis not kept after reload');
});
await test('UI-12 compensation switches and profile selection are reflected', async () => {
  await page.select('#profile-select', 'sim_compensation_demo');
  await page.click('[name="temp_comp"]'); await page.click('[name="tilt_comp"]');
  await page.click('[data-testid="btn-apply"]'); await wait(() => /Saved/.test(document.querySelector('[data-testid="settings-msg"]').textContent));
  await wait(() => /sim_compensation_demo/.test(document.querySelector('[data-testid="kpi-profile"]').textContent));
  await setRange('sim-room_temp_c', 35);
  await wait(() => /APPLIED/.test(document.querySelector('[data-testid="c-temp"]').textContent));
  assert(/ON/.test(await txt('c-temp')), 'temp comp should be ON');
  await shot('07_compensation_profile');
  await page.select('#profile-select', 'uncalibrated_relative'); await page.click('[name="temp_comp"]'); await page.click('[name="tilt_comp"]');
  await page.click('[data-testid="btn-apply"]'); await wait(() => /uncalibrated_relative/.test(document.querySelector('[data-testid="kpi-profile"]').textContent));
  await defaults();
});
await test('UI-13 scenario buttons drive the simulator (low_light scenario ends in LOW_IRRADIANCE)', async () => {
  await post('/api/settings', { low_duration_s: 10, low_threshold: 30 });
  await page.click('[data-testid="scn-low_light"]');
  await wait(() => /running: low_light/.test(document.querySelector('[data-testid="scn-active"]').textContent), null, 6000);
  await stateIs('LOW_IRRADIANCE'); await defaults(); await stateIs('NORMAL');
});
await test('UI-14 full-page screenshot incl. simulator panel + narrow (mobile) layout renders without overflow', async () => {
  await post('/api/session/start'); await sleep(2500);
  await shot('08_full_page', true);
  await page.setViewport({ width: 420, height: 900 }); await sleep(800);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  assert(overflow <= 2, 'horizontal overflow of ' + overflow + 'px on a phone-width screen');
  await shot('09_mobile', true);
  await page.setViewport({ width: 1440, height: 1500 });
});
await test('UI-15 connection-lost banner appears when the backend stops, and clears when it returns', async () => {
  backend.kill(); await wait(() => !document.querySelector('[data-testid="error-banner"]').hidden, null, 9000);
  assert(/Cannot reach/.test(await txt('error-banner')), 'banner text');
  await shot('10_connection_lost');
  startBackend(); await waitHealth(); await wait(() => document.querySelector('[data-testid="error-banner"]').hidden, null, 9000);
});
// ------------------------------------------------------------------ Phase 5: analysis tab
const tab = async (n) => { await page.click(`[data-testid="tab-${n}"]`); await wait((x) => !document.getElementById('view-' + x).hidden, n); };
const pick = (tid, v) => page.select(`[data-testid="${tid}"]`, v);
await test('UI-17 Analysis tab: demo studies are SIMULATED-labelled, E1 runs and states its claim scope', async () => {
  await tab('analysis');
  await wait(() => /SIMULATED/.test(document.querySelector('[data-testid="an-source"]').textContent));
  assert(/SIMULATED/.test(await txt('an-source')), 'source badge');
  assert(/never allow a physical-unit claim/.test(await txt('an-note')), 'simulated note');
  await page.click('[data-testid="an-demo"]'); await wait(() => document.querySelectorAll('[data-testid="an-studies"] tbody tr').length === 4);
  await pick('an-kind', 'e1'); await page.click('[data-testid="an-run"]');
  await wait(() => document.querySelector('[data-testid="an-verdict"]'));
  assert(/SIMULATED_ONLY/.test(await txt('an-scope')), 'scope');
  assert(/SIMULATED data: pipeline check only/.test(await txt('an-claim')), 'claim text');
  assert(!/uW\/cm2/.test(await txt('an-result')), 'no physical unit shown for simulated data');
  await shot('11_analysis_e1');
});
await test('UI-18 Analysis tab: E2 decisions, E3 confusion matrix, exports download source-labelled CSV', async () => {
  await pick('an-kind', 'e2'); await page.click('[data-testid="an-run"]');
  await wait(() => document.querySelector('[data-testid="an-e2-tilt"]') && document.querySelector('[data-testid="an-e2-temp"]'));
  assert(/RETAIN_CORRECTION/.test(await txt('an-e2-tilt')), 'tilt decision');
  assert(/do NOT mark validated/.test(await txt('an-result')), 'simulated cannot validate');
  await pick('an-kind', 'e3'); await page.$eval('[data-testid="an-threshold"]', (e) => { e.value = '60'; });
  await page.click('[data-testid="an-run"]'); await wait(() => document.querySelector('[data-testid="an-cm"]'));
  assert(/AGREEMENT_TARGET_MET/.test(await txt('an-verdict')), 'E3 verdict');
  const cm = await page.$$eval('[data-testid="an-cm"] tbody tr', (rows) => rows.map((r) => [...r.cells].map((c) => c.textContent)));
  assert(cm.length === 2 && cm[0][2] === '0' && cm[1][1] === '0', 'confusion matrix off-diagonals zero: ' + JSON.stringify(cm));
  await shot('12_analysis_e3');
  const href = await page.$eval('[data-testid="an-export-csv"]', (a) => a.getAttribute('href'));
  const csv = await (await fetch(base + href)).text(); assert(csv.startsWith('# source=SIMULATED'), 'csv header');
  assert((await get('/api/analysis/reports')).reports.length >= 3, 'reports saved');
  await wait(() => document.querySelectorAll('[data-testid="an-reports"] tbody tr').length >= 1);
});
await test('UI-19 Analysis tab: bad input shows an error; mobile layout has no horizontal overflow; Live tab still works', async () => {
  await pick('an-kind', 'e3'); await page.$eval('[data-testid="an-threshold"]', (e) => { e.value = '0'; });
  await page.click('[data-testid="an-run"]'); await wait(() => /between|threshold/.test(document.querySelector('[data-testid="an-run-msg"]').textContent));
  await page.setViewport({ width: 420, height: 900 }); await sleep(600);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  assert(overflow <= 2, 'overflow ' + overflow + 'px'); await shot('13_analysis_mobile', true);
  await page.setViewport({ width: 1440, height: 1500 });
  await tab('live'); await wait(() => document.querySelector('[data-testid="alert-state"]').textContent.length > 1);
});
// ------------------------------------------------------------------ Phase 6: hardware tab (plain simulator, then emulator)
await test('UI-20 Hardware tab on the built-in simulator says the bridge is not active (no fake device)', async () => {
  await tab('hardware'); await wait(() => /NOT ACTIVE/.test(document.querySelector('[data-testid="hw-state"]').textContent));
  assert(/--sensors device/.test(await txt('hw-note')), 'help text'); assert(await page.$eval('[data-testid="hw-config-card"]', (e) => e.hidden), 'config hidden');
  await tab('live');
});
backend.kill(); await sleep(500); startBackend(['--sensors', 'device', '--device', 'emulator', '--hardware-config', path.join(tmp, 'hw.json')]); await waitHealth();
await page.goto(base + '/#hardware'); await sleep(800);
await test('UI-21 Hardware tab with the emulator: SIMULATED/EMULATED labelling, handshake, live frame counters', async () => {
  await wait(() => document.querySelector('[data-testid="hw-state"]').textContent === 'STREAMING', null, 20000);
  assert(/EMULATED DEVICE/.test(await txt('hw-note')) && /SIMULATED/.test(await txt('hw-source')), 'labels');
  assert(/EMULATOR/.test(await txt('hw-link')), 'device info');
  await wait(() => Number(document.querySelector('[data-testid="hw-frames-ok"]').textContent) >= 3, null, 15000);
  assert(await page.$eval('[data-testid="hw-emu-card"]', (e) => !e.hidden), 'emulator panel');
  await shot('14_hardware_emulator');
});
await test('UI-22 Hardware tab: corrupted frames are rejected and listed; stall -> STALLED + SENSOR_FAULT on the live tab; recovery', async () => {
  await page.click('[data-testid="hw-fault-corrupt_pct-30"]');
  await wait(() => Number(document.querySelector('[data-testid="hw-rejected"]').textContent) >= 1, null, 40000);
  assert((await page.$$eval('[data-testid="hw-rejects"] tbody tr', (r) => r.length)) >= 1, 'reject row');
  await page.click('[data-testid="hw-fault-corrupt_pct-0"]');
  await post('/api/hardware/config', { stall_timeout_s: 1.5, reconnect_initial_s: 0.3, reconnect_max_s: 1 });
  await page.click('[data-testid="hw-fault-stalled-1"]');
  await wait(() => ['STALLED', 'DISCONNECTED', 'HANDSHAKE'].includes(document.querySelector('[data-testid="hw-state"]').textContent), null, 15000);
  await shot('15_hardware_stalled');
  await tab('live'); await stateIs('SENSOR_FAULT'); await shot('16_live_sensor_fault_from_bridge');
  await tab('hardware'); await page.click('[data-testid="hw-fault-stalled-0"]');
  await wait(() => document.querySelector('[data-testid="hw-state"]').textContent === 'STREAMING', null, 30000);
  await tab('live'); await stateIs('NORMAL');
});
await test('UI-23 Hardware tab: invalid settings are refused with a message; mobile layout has no horizontal overflow', async () => {
  await tab('hardware'); await page.$eval('[data-testid="hw-cfg-baud"]', (e) => { e.value = '3'; });
  await page.click('[data-testid="hw-save"]'); await wait(() => /baud/.test(document.querySelector('[data-testid="hw-cfg-msg"]').textContent));
  await page.setViewport({ width: 420, height: 900 }); await sleep(700);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  assert(overflow <= 2, 'overflow ' + overflow + 'px'); await shot('17_hardware_mobile', true);
  await page.setViewport({ width: 1440, height: 1500 });
});
// ------------------------------------------------------------------ Phase 7: calibration + reliability tabs (back on the built-in simulator)
backend.kill(); await sleep(500); startBackend(); await waitHealth(); await page.goto(base + '/#live'); await sleep(800);
await post('/api/sim', { time_scale: 20 });
const setv = (name, v) => page.$eval(`#view-calibration [name="${name}"]`, (e, v) => { e.value = v; }, String(v));
await test('UI-24 Calibration tab: full session through the UI (capture 6 levels, fit, accept) -> new SIMULATED profile version, relative units only', async () => {
  await tab('calibration'); await wait(() => /SIMULATED/.test(document.querySelector('[data-testid="cal-source"]').textContent));
  assert(/permanently marked SIMULATED/.test(await txt('cal-note')), 'note');
  await setv('profile_id', 'ui_lamp'); await setv('lamp_type', 'sim lamp'); await page.click('[data-testid="cal-new"]');
  await wait(() => !document.querySelector('[data-testid="cal-capture-card"]').hidden, null, 8000);
  const leds = [10, 25, 40, 55, 75, 100];
  for (let i = 0; i < leds.length; i++) {
    await post('/api/sim', { led_percent: leds[i] }); await sleep(900);
    await setv('level_id', 'L' + (i + 1)); await setv('reference', (leds[i] * 0.4 + 1).toFixed(2)); await setv('n_samples', 20);
    await page.click('[data-testid="cal-capture"]');
    await wait((n) => document.querySelectorAll('[data-testid="cal-levels"] tbody .verdict').length === n && !/capturing/.test(document.querySelector('[data-testid="cal-progress"]').textContent), i + 1, 30000);
  }
  assert((await page.$$eval('[data-testid="cal-levels"] tbody .verdict.good', (e) => e.length)) === 6, 'all six levels pass the quality gates');
  await page.click('[data-testid="cal-finalize"]'); await wait(() => document.querySelector('[data-testid="cal-units"]'), null, 8000);
  assert(/RELATIVE UNITS ONLY/.test(await txt('cal-units')), 'simulated profile must be relative'); await shot('18_calibration_candidate');
  await page.click('[data-testid="cal-accept"]');
  await wait(() => [...document.querySelectorAll('[data-testid="cal-profiles"] tbody tr')].some((r) => /ui_lamp/.test(r.textContent) && /SIMULATED/.test(r.textContent)), null, 8000);
  await wait(() => /CHAIN OK/.test(document.querySelector('[data-testid="cal-chain"]').textContent));
  const api = await get('/api/profiles'); assert(api.profiles.some((p) => p.id === 'ui_lamp' && !p.physical_allowed), 'profile visible to the Phase-4 API as relative');
  await shot('19_calibration_history');
});
await test('UI-25 Reliability tab: quality + stability of a recorded session, fault campaign, long run', async () => {
  await post('/api/sim', { led_percent: 60 }); await post('/api/session/start'); await sleep(9000); await post('/api/session/stop');
  await tab('reliability'); await wait(() => document.querySelectorAll('[data-testid="rel-file"] option[value$=".csv"]').length >= 1, null, 8000);
  await page.click('[data-testid="rel-quality"]'); await wait(() => /PASS|WARN|FAIL/.test((document.querySelector('[data-testid="rel-verdict"]') || {}).textContent || ''), null, 8000);
  assert(/^PASS$/.test(await txt('rel-verdict')), 'quality verdict ' + await txt('rel-verdict'));
  await page.click('[data-testid="rel-stability"]'); await wait(() => /STABLE|NOISY|DRIFTING|INSUFFICIENT_DATA/.test((document.querySelector('[data-testid="rel-verdict"]') || {}).textContent || ''), null, 8000);
  await page.click('[data-testid="rel-faults"]'); await wait(() => document.querySelector('[data-testid="rel-faults-verdict"]'), null, 60000);
  assert(/PASS/.test(await txt('rel-faults-verdict')), 'campaign'); await shot('20_reliability_faults');
  await page.$eval('[data-testid="rel-hours"]', (e) => { e.value = '0.05'; }); await page.click('[data-testid="rel-longrun"]');
  await wait(() => /Long run done/.test(document.querySelector('[data-testid="rel-run-status"]').textContent), null, 60000);
  assert((await page.$$eval('[data-testid="rel-reports"] tbody tr', (r) => r.length)) >= 3, 'reports listed'); await shot('21_reliability_longrun');
});
await test('UI-26 Calibration and Reliability tabs: no horizontal overflow on a phone; hardware tab shows "not active"', async () => {
  await page.setViewport({ width: 420, height: 900 });
  for (const n of ['calibration', 'reliability']) {
    await tab(n); await sleep(700);
    const ov = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth); assert(ov <= 2, n + ' overflow ' + ov + 'px');
    await shot('22_' + n + '_mobile', true);
  }
  await page.setViewport({ width: 1440, height: 1500 }); await tab('live');
});
await test('UI-27 System tab: versions and a passing self-check (source isolation, frozen Phase-3 core)', async () => {
  await tab('system'); await wait(() => document.querySelector('[data-testid="sys-status"]').textContent === 'PASS', null, 10000);
  assert(/1\.0\.0/.test(await txt('sys-info')), 'version shown'); assert(/Phase-3 core unchanged/.test(await txt('sys-checks')) && /isolation/.test(await txt('sys-checks')), 'checks listed');
  await shot('23_system'); await tab('live');
});
await test('UI-16 no JavaScript errors occurred during the whole run', async () => {
  assert(pageErrors.length === 0, pageErrors.join(' | '));
});

await browser.close(); backend.kill();
const failed = results.filter((r) => r.status !== 'PASS');
fs.writeFileSync(process.env.RESULTS_JSON || path.join(tmp, 'ui_results.json'), JSON.stringify({ total: results.length, passed: results.length - failed.length, failed: failed.length, results }, null, 1));
console.log(`\nUI tests: ${results.length - failed.length}/${results.length} passed`);
process.exit(failed.length ? 1 : 0);
