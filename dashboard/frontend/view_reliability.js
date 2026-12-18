'use strict';
/* Reliability view: data-quality checks, stability, fault/recovery campaign, long run. Display + REST only. */
(function () {
  const V = { name: 'reliability' };
  let root, source = 'SIMULATED', timer = null;
  const t = (id) => root.querySelector('[data-testid="' + id + '"]');
  const CL = { PASS: 'good', STABLE: 'good', WARN: 'warn', FAIL: 'bad', DRIFTING: 'bad', NOISY: 'warn', INSUFFICIENT_DATA: 'warn' };
  const pill = (v, id) => el('span', Object.assign({ class: 'verdict ' + (CL[v] || 'neutral'), text: v }, id ? { 'data-testid': id } : {}));
  const tbl = (head, rows) => el('div', { class: 'table-wrap' }, [el('table', { class: 'grid-table' }, [el('thead', {}, [el('tr', {}, head.map((h) => el('th', { text: h })))]), el('tbody', {}, rows.map((r) => el('tr', {}, r.map((c) => (c && c.nodeType) ? el('td', {}, [c]) : el('td', { text: String(c) })))))])]);
  const say = (m, ok) => { const e = t('rel-msg'); e.textContent = m; e.className = 'sub ' + (ok ? 'msg-ok' : 'msg-err'); };

  V.init = function (r) {
    root = r;
    root.append(
      el('section', { class: 'card full' }, [
        el('div', { class: 'card-head' }, [el('h2', { text: 'Data quality and stability of recorded sessions' }), el('span', { class: 'badge', 'data-testid': 'rel-source', text: '--' })]),
        el('div', { class: 'scope', 'data-testid': 'rel-note' }), el('div', { class: 'sub', 'data-testid': 'rel-msg', role: 'status' }),
        el('div', { class: 'form-grid' }, [el('label', {}, ['Session file', el('select', { 'data-testid': 'rel-file' })]),
          el('label', {}, ['Window start (s, optional)', el('input', { type: 'number', min: 0, 'data-testid': 'rel-start' })]),
          el('button', { class: 'btn btn-go', 'data-testid': 'rel-quality', text: 'Check data quality', onclick: () => analyse('quality') }),
          el('button', { class: 'btn btn-go', 'data-testid': 'rel-stability', text: 'Analyse stability', onclick: () => analyse('stability') })]),
        el('div', { 'data-testid': 'rel-result' })]),
      el('section', { class: 'card full', 'data-testid': 'rel-sim-card' }, [
        el('h2', { text: 'Fault and recovery campaign (SIMULATED)' }),
        el('div', { class: 'btn-row' }, [el('button', { class: 'btn btn-go', 'data-testid': 'rel-faults', text: 'Run fault campaign', onclick: faults })]), el('div', { 'data-testid': 'rel-faults-out' }),
        el('h2', { text: 'Long-duration run (SIMULATED, accelerated)' }),
        el('div', { class: 'form-grid' }, [el('label', {}, ['Hours of simulated time', el('input', { type: 'number', min: 0.01, max: 24, step: 'any', value: 1, 'data-testid': 'rel-hours' })]),
          el('label', {}, ['Warm-up drift', el('select', { 'data-testid': 'rel-warm' }, [el('option', { value: 'true', text: 'on' }), el('option', { value: 'false', text: 'off' })])]),
          el('label', {}, ['Scheduled faults', el('select', { 'data-testid': 'rel-inject' }, [el('option', { value: 'false', text: 'none' }), el('option', { value: 'true', text: 'light unplug, tilt, saturation' })])]),
          el('button', { class: 'btn btn-go', 'data-testid': 'rel-longrun', text: 'Start long run', onclick: longrun })]),
        el('div', { class: 'sub', 'data-testid': 'rel-run-status' })]),
      el('section', { class: 'card full' }, [el('h2', { text: 'Reliability and calibration reports' }), el('div', { 'data-testid': 'rel-reports' })]));
  };

  async function load() {
    const s = await jget('/api/reliability/sessions'); source = s.source;
    const b = t('rel-source'); b.textContent = source + ' DATA'; b.className = 'badge ' + (source === 'SIMULATED' ? 'badge-sim' : 'badge-real');
    t('rel-note').textContent = source === 'SIMULATED' ? 'SIMULATED sessions only. Results describe the software, not any sensor.' : 'REAL sessions only. Fault campaigns and long runs drive the simulator and are unavailable here.';
    t('rel-note').className = 'scope ' + (source === 'REAL' ? 'real' : '');
    t('rel-sim-card').hidden = source !== 'SIMULATED';
    const sel = t('rel-file'), keep = sel.value;
    sel.replaceChildren(...(s.files.length ? s.files.slice().reverse().map((f) => el('option', { value: f.file, text: f.file })) : [el('option', { value: '', text: '(no recorded sessions - start and stop one on the Live tab)' })])); if (keep) sel.value = keep;
    const rs = await jget('/api/analysis/reports');
    const rel = rs.reports.filter((r) => ['REL', 'CAL'].includes(r.kind));
    t('rel-reports').replaceChildren(rel.length ? tbl(['Report', 'Kind', 'Created (UTC)', 'Verdict', 'Export'], rel.map((r) => [r.report_id, r.kind, r.created_utc, r.verdict || '-',
      el('span', {}, ['json', 'csv', 'md'].map((x) => el('a', { href: '/api/analysis/reports/' + r.report_id + '/export.' + x, download: '', class: 'sub', text: x + ' ' })))])) : el('div', { class: 'sub', text: 'No reports yet.' }));
  }

  function show(rep) {
    const r = rep.result, kids = [el('div', {}, [pill(r.verdict, 'rel-verdict'), ' ', el('span', { class: 'sub', text: (r.verdict_scope || '') + ' - ' + rep.report_id })])];
    if (r.kind === 'QUALITY') kids.push(tbl(['Check', 'Status', 'Detail'], r.checks.map((c) => [c.name, pill(c.status), c.detail])));
    if (r.kind === 'STABILITY' && r.verdict !== 'INSUFFICIENT_DATA') {
      kids.push(el('div', { class: 'stat-row' }, [['Warm-up', f2(r.warmup_s, 0) + ' s'], ['Drift', f2(r.drift_pct_per_h) + ' %/h (+-' + f2(r.drift_se_pct_per_h) + ')'], ['Noise CV', f2(r.noise_cv_pct) + ' %'], ['Dropout', f2(r.dropout_pct) + ' %'], ['Duration', f2(r.duration_s, 0) + ' s']]
        .map((x) => el('div', { class: 'stat' }, [el('span', { class: 'sub', text: x[0] }), el('b', { text: x[1] })]))));
      kids.push(tbl(['Allan tau (samples)', 'ADEV %'], r.allan.map((a) => [a.tau_samples, f2(a.adev_pct, 4)])));
    }
    if (r.kind === 'STABILITY' && r.verdict === 'INSUFFICIENT_DATA') kids.push(el('div', { class: 'scope', text: 'Not enough valid samples (' + r.n_valid + ') for a stability estimate.' }));
    if (r.warnings && r.warnings.length) kids.push(el('div', { class: 'scope', text: r.warnings.join(' | ') }));
    t('rel-result').replaceChildren(...kids);
  }
  async function analyse(kind) {
    const file = t('rel-file').value; if (!file) { say('No recorded session to analyse. Start and stop a session on the Live tab first.', false); return; }
    const body = { file }; const st = t('rel-start').value; if (kind === 'stability' && st !== '') body.start_s = Number(st);
    try { const r = await window.api('POST', '/api/reliability/' + kind, body); say('saved ' + r.report_id, true); show(r.report); await load(); } catch (e) { say(e.message, false); }
  }
  async function faults() {
    try {
      say('running the campaign...', true); const r = await window.api('POST', '/api/reliability/faults', { seed: 1 }); const x = r.report.result;
      t('rel-faults-out').replaceChildren(el('div', {}, [pill(x.verdict, 'rel-faults-verdict'), ' ', el('span', { class: 'sub', text: x.n_pass + '/' + x.n_cases + ' cases passed' })]),
        tbl(['Fault', 'Expected state', 'Appeared after (s)', 'Recovered after (s)', 'Dose change during fault', 'Result'], x.cases.map((c) => [c.case, c.expected_state, c.time_to_state_s === null ? '-' : c.time_to_state_s, c.recovery_s === null ? '-' : c.recovery_s, f2(c.dose_delta_during_fault, 3), pill(c.result)])));
      say('saved ' + r.report_id, true); await load();
    } catch (e) { say(e.message, false); }
  }
  async function longrun() {
    try { await window.api('POST', '/api/reliability/longrun', { hours: Number(t('rel-hours').value), warmup: t('rel-warm').value === 'true', inject_faults: t('rel-inject').value === 'true', seed: 1 }); say('long run started', true); poll(); }
    catch (e) { say(e.message, false); }
  }
  async function poll() {
    const r = await jget('/api/reliability/longrun'); const el_ = t('rel-run-status');
    el_.textContent = r.state === 'idle' ? '' : 'Long run ' + r.state + (r.state === 'running' ? ' - ' + Math.round(r.progress * 100) + ' %' : '') + (r.report_id ? ' - report ' + r.report_id : '') + (r.error ? ' - ' + r.error : '');
    if (r.state === 'done' && r.report_id) { const rep = await jget('/api/analysis/reports/' + r.report_id); show({ result: rep.result.stability, report_id: rep.report_id }); await load(); }
  }

  V.show = async function () { try { await load(); await poll(); } catch (e) { say(e.message, false); } clearInterval(timer); timer = setInterval(() => poll().catch(() => {}), 1500); };
  V.hide = function () { clearInterval(timer); timer = null; };
  window.LumenestViews.reliability = V;
})();
