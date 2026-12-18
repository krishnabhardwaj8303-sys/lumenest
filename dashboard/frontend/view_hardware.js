'use strict';
/* Hardware view: status of the ESP32 bridge (or a clear "not active" message), connection control, configuration,
   rejected-frame log and (emulator only) fault injection. Pure display + REST calls; no measurement logic. */
(function () {
  const V = { name: 'hardware' };
  let root, timer = null, cfgLoaded = false;
  const t = (id) => root.querySelector('[data-testid="' + id + '"]');
  const STATE_CLASS = { STREAMING: 'good', HANDSHAKE: 'warn', DISCONNECTED: 'warn', STALLED: 'bad', REFUSED: 'bad', STOPPED: 'neutral' };

  V.init = function (r) {
    root = r;
    const inp = (name, label, type, attrs) => el('label', {}, [label, el('input', Object.assign({ name, type: type || 'text', 'data-testid': 'hw-cfg-' + name }, attrs || {}))]);
    root.append(
      el('section', { class: 'card full' }, [
        el('div', { class: 'card-head' }, [el('h2', { text: 'Hardware bridge (ESP32 / MYOSA)' }), el('span', { class: 'badge', 'data-testid': 'hw-source', text: '--' })]),
        el('div', { class: 'scope', 'data-testid': 'hw-note' }),
        el('div', {}, [el('span', { class: 'verdict neutral', 'data-testid': 'hw-state', text: '--' }), ' ', el('span', { class: 'sub', 'data-testid': 'hw-link' })]),
        el('div', { class: 'stat-row', 'data-testid': 'hw-stats' }),
        el('div', { class: 'btn-row' }, [el('button', { class: 'btn', 'data-testid': 'hw-connect', text: 'Connect / retry', onclick: () => act('connect') }),
          el('button', { class: 'btn', 'data-testid': 'hw-disconnect', text: 'Disconnect', onclick: () => act('disconnect') }), el('span', { class: 'sub', 'data-testid': 'hw-msg' })])]),
      el('section', { class: 'card', 'data-testid': 'hw-config-card' }, [
        el('h2', { text: 'Connection settings' }),
        el('div', { class: 'form-grid' }, [
          el('label', {}, ['Transport', el('select', { name: 'transport', 'data-testid': 'hw-cfg-transport' }, ['none', 'serial', 'tcp', 'http', 'emulator'].map((x) => el('option', { value: x, text: x })))]),
          inp('serial_port', 'Serial port (COM5, /dev/ttyUSB0)'), inp('baud', 'Baud', 'number'), inp('tcp_host', 'TCP host'), inp('tcp_port', 'TCP port', 'number'), inp('http_url', 'HTTP URL (http://192.168.4.1)'),
          inp('stall_timeout_s', 'Stall timeout (s)', 'number', { step: 'any' }), inp('reconnect_initial_s', 'Reconnect first delay (s)', 'number', { step: 'any' }),
          inp('reconnect_max_s', 'Reconnect max delay (s)', 'number', { step: 'any' }), el('button', { class: 'btn btn-go', 'data-testid': 'hw-save', text: 'Save', onclick: save })]),
        el('div', { class: 'sub', text: 'The data source is fixed by how the backend was started (--source); the bridge refuses a device that announces the other source.' }),
        el('div', { class: 'sub', 'data-testid': 'hw-cfg-msg', role: 'status' })]),
      el('section', { class: 'card', 'data-testid': 'hw-emu-card', hidden: '' }, [
        el('h2', { text: 'Emulated device (SIMULATED) - inject faults' }),
        el('div', { class: 'btn-row' }, [['stalled', 1, 'Stop sending'], ['stalled', 0, 'Resume sending'], ['corrupt_pct', 30, 'Corrupt 30 % of frames'], ['garbage_pct', 30, 'Garbage 30 %'], ['duplicate_pct', 30, 'Duplicate 30 %'], ['reboot', 1, 'Reboot device'],
          ['corrupt_pct', 0, 'Clear corruption']].map((f) => el('button', { class: 'btn', 'data-testid': 'hw-fault-' + f[0] + '-' + f[1], text: f[2], onclick: () => fault(f[0], f[1]) }))
          .concat([el('button', { class: 'btn', 'data-testid': 'hw-unplug-light', text: 'Unplug light sensor', onclick: () => ctl({ disconnect_light: true }) }), el('button', { class: 'btn', text: 'Replug light sensor', onclick: () => ctl({ disconnect_light: false }) })]))]),
      el('section', { class: 'card full' }, [el('h2', { text: 'Rejected frames (invalid data is dropped, never shown as a reading)' }),
        el('div', { class: 'stat-row', 'data-testid': 'hw-reasons' }),
        el('div', { class: 'table-wrap' }, [el('table', { class: 'grid-table', 'data-testid': 'hw-rejects' }, [el('thead', {}, [el('tr', {}, ['Time (UTC)', 'Reason', 'Start of the line'].map((h) => el('th', { text: h })))]), el('tbody')])])]),
      el('section', { class: 'card full' }, [el('h2', { text: 'Bridge events' }),
        el('div', { class: 'table-wrap' }, [el('table', { class: 'grid-table', 'data-testid': 'hw-events' }, [el('thead', {}, [el('tr', {}, ['Time (UTC)', 'Level', 'Message'].map((h) => el('th', { text: h })))]), el('tbody')])])]));
  };

  async function act(a) { try { await window.api('POST', '/api/hardware/' + a, {}); t('hw-msg').textContent = a + ' requested'; await refresh(); } catch (e) { t('hw-msg').textContent = e.message; } }
  async function fault(f, v) { try { await window.api('POST', '/api/hardware/emulator/fault', { fault: f, value: v }); t('hw-msg').textContent = 'fault ' + f + '=' + v; } catch (e) { t('hw-msg').textContent = e.message; } }
  async function ctl(d) { try { await window.api('POST', '/api/hardware/emulator/controls', d); t('hw-msg').textContent = JSON.stringify(d); } catch (e) { t('hw-msg').textContent = e.message; } }
  async function save() {
    const body = {}; root.querySelectorAll('[data-testid^="hw-cfg-"]').forEach((i) => { if (!i.name) return; const v = i.value; if (v !== '') body[i.name] = i.type === 'number' ? Number(v) : v; });
    try { await window.api('POST', '/api/hardware/config', body); t('hw-cfg-msg').textContent = 'Saved. Applies at the next (re)connect.'; t('hw-cfg-msg').className = 'sub msg-ok'; }
    catch (e) { t('hw-cfg-msg').textContent = e.message; t('hw-cfg-msg').className = 'sub msg-err'; }
  }
  function stat(label, val, id) { return el('div', { class: 'stat' }, [el('span', { class: 'sub', text: label }), el('b', Object.assign({ text: String(val) }, id ? { 'data-testid': id } : {}))]); }

  async function refresh() {
    let s; try { s = await jget('/api/hardware/status'); } catch (e) { t('hw-msg').textContent = e.message; return; }
    const src = s.data_source; const b = t('hw-source'); b.textContent = src + ' DATA'; b.className = 'badge ' + (src === 'SIMULATED' ? 'badge-sim' : 'badge-real');
    const note = t('hw-note');
    if (!s.bridge) {
      note.textContent = s.message; note.className = 'scope'; t('hw-state').textContent = 'NOT ACTIVE'; t('hw-state').className = 'verdict neutral';
      t('hw-stats').replaceChildren(); t('hw-config-card').hidden = true; t('hw-emu-card').hidden = true;
      t('hw-connect').disabled = t('hw-disconnect').disabled = true; return;
    }
    t('hw-connect').disabled = t('hw-disconnect').disabled = false; t('hw-config-card').hidden = false;
    note.textContent = s.emulated ? 'EMULATED DEVICE: every frame is generated by the software emulator (SIMULATED). No physical hardware is involved.'
      : 'Physical device link. Frames must announce src=REAL; anything else is refused. Untested on hardware until the checklist in docs/HARDWARE_INTEGRATION_CHECKLIST.md is completed.';
    note.className = 'scope ' + (s.emulated ? '' : 'real');
    const st = t('hw-state'); st.textContent = s.state; st.className = 'verdict ' + (STATE_CLASS[s.state] || 'neutral');
    t('hw-link').textContent = (s.link || s.transport) + (s.device && s.device.fw ? ' \u00b7 ' + s.device.fw + ' (' + s.device.board + ', src=' + s.device.src + ')' : '') + (s.last_error ? ' \u00b7 last error: ' + s.last_error : '');
    const c = s.counters;
    t('hw-stats').replaceChildren(stat('Frames OK', c.frames_ok, 'hw-frames-ok'), stat('Rate (Hz)', s.frame_rate_hz), stat('Last frame age (s)', s.last_frame_age_s === null ? '--' : s.last_frame_age_s),
      stat('Rejected', c.rejected_total, 'hw-rejected'), stat('Lost (seq gaps)', c.frames_lost), stat('Connects', c.connects), stat('Stalls', c.stalls), stat('Next retry (s)', s.next_retry_in_s === null ? '--' : s.next_retry_in_s));
    t('hw-reasons').replaceChildren(...Object.entries(s.rejected_by_reason).map(([k, v]) => stat(k, v)));
    t('hw-rejects').tBodies[0].replaceChildren(...(s.recent_rejects.length ? s.recent_rejects.slice().reverse().map((r) => el('tr', {}, [r.t_utc, r.reason, el('code', { text: r.sample })].map((x) => (x && x.nodeType) ? el('td', {}, [x]) : el('td', { text: x }))))
      : [el('tr', {}, [el('td', { colspan: 3, class: 'sub', text: 'none' })])]));
    t('hw-events').tBodies[0].replaceChildren(...s.recent_events.slice().reverse().map((e) => el('tr', {}, [e.t_utc, e.level, e.msg].map((x) => el('td', { text: x })))));
    t('hw-emu-card').hidden = !s.emulated;
    if (!cfgLoaded) { cfgLoaded = true; for (const k in s.config) { const i = root.querySelector('[name="' + k + '"]'); if (i) i.value = s.config[k]; } }
  }

  V.show = function () { refresh(); clearInterval(timer); timer = setInterval(refresh, 1000); };
  V.hide = function () { clearInterval(timer); timer = null; };
  window.LumenestViews.hardware = V;
})();
