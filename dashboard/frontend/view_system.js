'use strict';
/* System view: versions, configuration, and the runtime self-check (display only). */
(function () {
  const V = { name: 'system' };
  let root;
  const t = (id) => root.querySelector('[data-testid="' + id + '"]');
  const CL = { PASS: 'good', WARN: 'warn', FAIL: 'bad' };
  V.init = function (r) {
    root = r;
    root.append(
      el('section', { class: 'card full' }, [el('h2', { text: 'About this installation' }), el('table', { class: 'grid-table', 'data-testid': 'sys-info' }, [el('tbody')])]),
      el('section', { class: 'card full' }, [el('div', { class: 'card-head' }, [el('h2', { text: 'Self-check' }), el('span', { class: 'verdict neutral', 'data-testid': 'sys-status', text: '--' })]),
        el('div', { class: 'btn-row' }, [el('button', { class: 'btn btn-go', 'data-testid': 'sys-run', text: 'Run self-check', onclick: run })]),
        el('div', { class: 'table-wrap' }, [el('table', { class: 'grid-table', 'data-testid': 'sys-checks' }, [el('thead', {}, [el('tr', {}, ['Check', 'Status', 'Detail'].map((h) => el('th', { text: h })))]), el('tbody')])])]));
  };
  async function info() {
    const i = await jget('/api/system/info');
    const rows = [['Lumenest', i.app_version + ' (API ' + i.api_version + ')'], ['Analysis / Hardware / Calibration', [i.components.analysis, i.components.hardware, i.components.calibration].join(' / ')],
      ['Data source', i.source + ' (' + i.mode + ')'], ['Data folder', i.data_folder], ['Active profile', i.active_profile], ['Profiles', i.profiles.join(', ')], ['Python / OS', i.python + ' / ' + i.platform],
      ['pyserial (USB serial)', i.pyserial || 'not installed (only needed for serial hardware)'], ['Hardware bridge', i.bridge ? 'active' : 'not active']];
    t('sys-info').tBodies[0].replaceChildren(...rows.map((r) => el('tr', {}, r.map((c) => el('td', { text: String(c) })))));
  }
  async function run() {
    const r = await jget('/api/system/selfcheck'); const s = t('sys-status'); s.textContent = r.status; s.className = 'verdict ' + (CL[r.status] || 'neutral');
    t('sys-checks').tBodies[0].replaceChildren(...r.checks.map((c) => el('tr', {}, [el('td', { text: c.name }), el('td', {}, [el('span', { class: 'verdict ' + CL[c.status], text: c.status })]), el('td', { text: c.detail })])));
  }
  V.show = function () { info().catch(() => {}); run().catch(() => {}); };
  V.hide = function () {};
  window.LumenestViews.system = V;
})();
