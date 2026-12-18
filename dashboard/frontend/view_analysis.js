'use strict';
/* Analysis view: run the E1 / E2 / E3 pipelines on study files of THIS backend's data source and show the reports. */
(function () {
  const V = { name: 'analysis' };
  let root, studies = [], source = 'SIMULATED', lastReport = null;
  const t = (id) => root.querySelector('[data-testid="' + id + '"]');
  const VERDICT_CLASS = { TARGET_MET: 'good', AGREEMENT_TARGET_MET: 'good', COMPLETE: 'good', PHYSICAL_ALLOWED_TARGET_NOT_MET: 'warn', AGREEMENT_TARGET_NOT_MET: 'bad',
    RELATIVE_ONLY: 'bad', NO_REFERENCE: 'warn', INSUFFICIENT_DATA: 'warn', INSUFFICIENT_LEVELS: 'warn', INSUFFICIENT_CLASS_BALANCE: 'warn', NOT_BLINDED: 'bad', PARTIAL: 'warn' };

  V.init = function (r) {
    root = r;
    root.append(
      el('section', { class: 'card full' }, [
        el('div', { class: 'card-head' }, [el('h2', { text: 'E1 / E2 / E3 evidence pipelines' }), el('span', { class: 'badge', 'data-testid': 'an-source', text: '--' })]),
        el('div', { class: 'scope', 'data-testid': 'an-note', text: '' }),
        el('div', { class: 'btn-row' }, [
          el('button', { class: 'btn', 'data-testid': 'an-demo', text: 'Generate SIMULATED demo studies', onclick: demo }),
          el('button', { class: 'btn', 'data-testid': 'an-refresh', text: 'Refresh', onclick: V.show }),
          el('span', { class: 'sub', 'data-testid': 'an-msg' })]),
        el('div', { class: 'table-wrap' }, [el('table', { class: 'grid-table', 'data-testid': 'an-studies' }, [
          el('thead', {}, [el('tr', {}, ['Study file', 'Type', 'Size', 'Blinding commit'].map((h) => el('th', { text: h })))]), el('tbody')])])]),
      el('section', { class: 'card full' }, [
        el('h2', { text: 'Run an analysis' }),
        el('div', { class: 'form-grid' }, [
          el('label', {}, ['Analysis', el('select', { 'data-testid': 'an-kind', onchange: kindChanged }, [['e1', 'E1 accuracy + repeatability'], ['e2', 'E2 compensation ON/OFF'], ['e3', 'E3 pass/fail agreement']].map((o) => el('option', { value: o[0], text: o[1] })))]),
          el('label', {}, ['Study file', el('select', { 'data-testid': 'an-dataset' })]),
          el('label', { 'data-for': 'e3' }, ['Reference file', el('select', { 'data-testid': 'an-reference' })]),
          el('label', { 'data-for': 'e1' }, ['Fit degree', el('input', { type: 'number', min: 1, max: 3, value: 1, 'data-testid': 'an-degree' })]),
          el('label', { 'data-for': 'e2' }, ['Repeatability factor k', el('input', { type: 'number', min: 0, step: 'any', value: 1, 'data-testid': 'an-krep' })]),
          el('label', { 'data-for': 'e3' }, ['Threshold (reference unit)', el('input', { type: 'number', min: 0, step: 'any', value: 60, 'data-testid': 'an-threshold' })]),
          el('label', { 'data-for': 'e3' }, ['Guard band (%)', el('input', { type: 'number', min: 0, max: 50, step: 'any', value: 10, 'data-testid': 'an-guard' })]),
          el('button', { class: 'btn btn-go', 'data-testid': 'an-run', text: 'Run analysis', onclick: run })]),
        el('div', { class: 'sub', 'data-testid': 'an-run-msg', role: 'status' })]),
      el('section', { class: 'card full', 'data-testid': 'an-result-card', hidden: '' }, [el('div', { 'data-testid': 'an-result' })]),
      el('section', { class: 'card full' }, [
        el('h2', { text: 'Saved reports' }),
        el('div', { class: 'table-wrap' }, [el('table', { class: 'grid-table', 'data-testid': 'an-reports' }, [
          el('thead', {}, [el('tr', {}, ['Report', 'Kind', 'Created (UTC)', 'Verdict', 'Export'].map((h) => el('th', { text: h })))]), el('tbody')])])]));
    kindChanged();
  };

  function kindChanged() {
    const k = t('an-kind').value;
    root.querySelectorAll('[data-for]').forEach((l) => { l.hidden = l.dataset.for !== k; });
    const want = { e1: 'e1', e2: 'e2', e3: 'e3_device' }[k];
    const fill = (sel, kind) => { sel.replaceChildren(...studies.filter((s) => s.kind === kind).map((s) => el('option', { value: s.file, text: s.file }))); };
    fill(t('an-dataset'), want); fill(t('an-reference'), 'e3_reference');
  }

  async function load() {
    const d = await jget('/api/analysis/datasets'); studies = d.studies; source = d.source;
    const b = t('an-source'); b.textContent = source + ' DATA'; b.className = 'badge ' + (source === 'SIMULATED' ? 'badge-sim' : 'badge-real');
    const note = t('an-note');
    note.textContent = source === 'SIMULATED'
      ? 'SIMULATED studies only (folder ' + d.folder + '). Results demonstrate that the pipelines work; they are not measurements and never allow a physical-unit claim.'
      : 'REAL studies only (folder ' + d.folder + '). Real data needs a reference radiometer; without complete reference metadata the claim falls back to relative response.';
    note.className = 'scope ' + (source === 'REAL' ? 'real' : '');
    t('an-demo').hidden = source !== 'SIMULATED';
    const tb = t('an-studies').tBodies[0];
    tb.replaceChildren(...(studies.length ? studies.map((s) => el('tr', {}, [el('td', { class: 'mono', text: s.file }), el('td', { text: s.kind }), el('td', { text: s.bytes + ' B' }),
      el('td', {}, [s.kind === 'e3_device' ? (s.committed ? 'committed' : el('button', { class: 'btn', text: 'Commit (freeze)', onclick: () => commit(s.file) })) : '-'])]))
      : [el('tr', {}, [el('td', { colspan: 4, class: 'sub', text: 'No study files for ' + source + ' data yet.' })])]));
    kindChanged();
  }

  async function reports() {
    const d = await jget('/api/analysis/reports');
    const tb = t('an-reports').tBodies[0];
    tb.replaceChildren(...(d.reports.length ? d.reports.map((r) => el('tr', {}, [
      el('td', { class: 'mono' }, [el('a', { href: '#analysis', text: r.report_id, onclick: (e) => { e.preventDefault(); openReport(r.report_id); } })]),
      el('td', { text: r.kind }), el('td', { text: r.created_utc }), el('td', { text: (r.verdict || '-') + (r.verdict_scope === 'SIMULATED_ONLY' ? ' (simulated, no claim)' : '') }),
      el('td', {}, ['json', 'csv', 'md'].map((x) => el('a', { href: '/api/analysis/reports/' + r.report_id + '/export.' + x, download: '', text: x + ' ', class: 'sub' })))]))
      : [el('tr', {}, [el('td', { colspan: 5, class: 'sub', text: 'No reports yet.' })])]));
  }

  async function demo() {
    try { const r = await window.api('POST', '/api/analysis/demo', { seed: 1 }); t('an-msg').textContent = 'Created ' + r.created.join(', '); t('an-msg').className = 'sub msg-ok'; await V.show(); }
    catch (e) { t('an-msg').textContent = e.message; t('an-msg').className = 'sub msg-err'; }
  }
  async function commit(file) {
    try { await window.api('POST', '/api/analysis/commit', { dataset: file }); await load(); t('an-msg').textContent = 'Device results frozen: ' + file; }
    catch (e) { t('an-msg').textContent = e.message; }
  }
  async function run() {
    const k = t('an-kind').value, msg = t('an-run-msg');
    const body = { kind: k, dataset: t('an-dataset').value, params: {} };
    if (!body.dataset) { msg.textContent = 'No study file of this type. Generate demo studies or add a file.'; msg.className = 'sub msg-err'; return; }
    if (k === 'e1') body.params.degree = Number(t('an-degree').value);
    if (k === 'e2') body.params.k_rep = Number(t('an-krep').value);
    if (k === 'e3') { body.reference = t('an-reference').value; body.params.threshold = Number(t('an-threshold').value); body.params.guard_pct = Number(t('an-guard').value); }
    msg.textContent = 'running\u2026'; msg.className = 'sub';
    try { const r = await window.api('POST', '/api/analysis/run', body); msg.textContent = 'saved ' + r.report_id; msg.className = 'sub msg-ok'; show(r.report); await reports(); }
    catch (e) { msg.textContent = e.message; msg.className = 'sub msg-err'; }
  }
  async function openReport(id) { try { show(await jget('/api/analysis/reports/' + id)); } catch (e) { t('an-run-msg').textContent = e.message; } }

  function stat(label, val) { return el('div', { class: 'stat' }, [el('span', { class: 'sub', text: label }), el('b', { text: val })]); }
  function table(head, rows, cls) { return el('div', { class: 'table-wrap' }, [el('table', { class: 'grid-table ' + (cls || '') }, [el('thead', {}, [el('tr', {}, head.map((h) => el('th', { text: h })))]), el('tbody', {}, rows.map((r) => el('tr', {}, r.map((c) => (c && c.nodeType) ? c : el('td', { text: c })))))])]); }

  function show(rep) {
    lastReport = rep; const r = rep.result, card = t('an-result-card'), box = t('an-result'); card.hidden = false;
    const kids = [];
    kids.push(el('div', { class: 'card-head' }, [el('h2', { text: rep.kind + ' result' }), el('span', { class: 'badge ' + (rep.source === 'SIMULATED' ? 'badge-sim' : 'badge-real'), text: rep.source + ' DATA' })]));
    kids.push(el('div', {}, [el('span', { class: 'verdict ' + (VERDICT_CLASS[r.verdict] || 'neutral'), 'data-testid': 'an-verdict', text: r.verdict || '-' }), ' ', el('span', { class: 'sub', 'data-testid': 'an-scope', text: r.verdict_scope || '' })]));
    if (r.claim) kids.push(el('div', { class: 'scope ' + (rep.source === 'REAL' ? 'real' : ''), 'data-testid': 'an-claim', text: 'Claim scope: ' + r.claim.scope }));
    if (rep.kind === 'E1') {
      const rp = r.repeatability;
      kids.push(el('div', { class: 'stat-row' }, [stat('Repeatability (pooled CV)', rp.pooled_cv_pct === null ? 'n/a' : f2(rp.pooled_cv_pct) + ' %'), stat('Levels', r.n_levels), stat('Rejected samples', r.n_invalid_rejected),
        r.heldout ? stat('Held-out mean error', f2(r.heldout.mean_abs_pct_error) + ' %') : stat('Held-out mean error', 'n/a'),
        r.heldout ? stat('Held-out worst error', f2(r.heldout.worst_abs_pct_error) + ' %') : stat('Held-out worst error', 'n/a'),
        r.loo ? stat('Leave-one-out mean', f2(r.loo.mean_abs_pct_error) + ' %') : null]));
      kids.push(el('div', { class: 'sub', text: 'Targets: mean \u2264 ' + r.targets.mean_pct + ' %, worst \u2264 ' + r.targets.worst_pct + ' %; above ' + r.targets.claim_limit_pct + ' % only relative claims.' }));
      kids.push(table(['Level', 'n valid', 'rejected', 'mean response', 'CV %', 'reference'], r.levels.map((l) => [l.level_id, l.n_valid, l.n_rejected, f2(l.mean_rel, 3), f2(l.cv_pct), l.reference === null ? '-' : f2(l.reference, 2)])));
    } else if (rep.kind === 'E2') {
      for (const fac of ['tilt', 'temp']) {
        const f = r.factors[fac];
        kids.push(el('h2', { text: fac === 'tilt' ? 'Tilt compensation' : 'Temperature compensation' }));
        kids.push(el('div', {}, [el('span', { class: 'verdict ' + (f.decision === 'RETAIN_CORRECTION' ? 'good' : 'warn'), 'data-testid': 'an-e2-' + fac, text: f.decision }), ' ', el('span', { class: 'sub', text: f.reason || '' })]));
        if (f.heldout) {
          kids.push(el('div', { class: 'stat-row' }, [stat('Held-out error OFF', f2(f.heldout.error_off_pct) + ' %'), stat('Held-out error ON', f2(f.heldout.error_on_pct) + ' %'), stat('Repeatability', f2(f.repeatability_cv_pct) + ' %')]));
          kids.push(table(['Condition', 'x', 'role', 'factor applied', 'error OFF %', 'error ON %'], f.conditions.map((c) => [c.condition_id, f2(c.x, 1), c.role, f2(c.factor_applied, 4), f2(c.error_off_pct), f2(c.error_on_pct)])));
          kids.push(el('div', { class: 'sub', text: 'Profile recommendation: ' + (f.profile_recommendation.validated ? 'mark model validated' : 'do NOT mark validated (' + f.profile_recommendation.reason + ')') }));
        }
      }
    } else if (rep.kind === 'E3') {
      const cm = r.confusion_matrix;
      kids.push(el('div', { class: 'stat-row' }, [stat('Levels', r.n_levels), stat('Guard band (excluded)', r.n_guard_band), stat('Scored', r.n_scored),
        stat('Agreement', r.agreement_pct === null ? 'n/a' : f2(r.agreement_pct, 1) + ' %'), stat('95 % CI', f2(r.agreement_ci95_pct[0], 1) + ' \u2013 ' + f2(r.agreement_ci95_pct[1], 1) + ' %')]));
      const cell = (v, hit) => el('td', { class: hit ? 'hit' : (v ? 'miss' : ''), text: v });
      kids.push(el('div', { class: 'table-wrap' }, [el('table', { class: 'grid-table cm', 'data-testid': 'an-cm' }, [
        el('thead', {}, [el('tr', {}, ['truth \\ device', 'PASS', 'FAIL', 'NO_DECISION'].map((h) => el('th', { text: h })))]),
        el('tbody', {}, [el('tr', {}, [el('th', { text: 'PASS' }), cell(cm.PASS[0], 1), cell(cm.PASS[1]), cell(cm.PASS[2])]), el('tr', {}, [el('th', { text: 'FAIL' }), cell(cm.FAIL[0]), cell(cm.FAIL[1], 1), cell(cm.FAIL[2])])])])]));
      if (r.blinding) kids.push(el('div', { class: 'sub', text: 'Blinding: ' + r.blinding.reason }));
    }
    if (r.warnings && r.warnings.length) kids.push(el('div', { class: 'scope', text: 'Warnings: ' + r.warnings.join(' | ') }));
    kids.push(el('div', { class: 'btn-row' }, ['json', 'csv', 'md'].map((x) => el('a', { class: 'btn', href: '/api/analysis/reports/' + rep.report_id + '/export.' + x, download: '', 'data-testid': 'an-export-' + x, text: 'Export ' + x.toUpperCase() }))));
    box.replaceChildren(...kids);
  }

  V.show = async function () { try { await load(); await reports(); } catch (e) { t('an-msg').textContent = e.message; } };
  V.hide = function () {};
  window.LumenestViews.analysis = V;
})();
