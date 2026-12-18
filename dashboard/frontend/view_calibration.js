'use strict';
/* Calibration view: reference calibration workflow, profile versions, calibration history. Display + REST only: the fit, the quality
   gates and the physical-units rule all run in the backend (frozen Phase-3 code). */
(function () {
  const V = { name: 'calibration' };
  let root, timer = null, sid = null, source = 'SIMULATED';
  const t = (id) => root.querySelector('[data-testid="' + id + '"]');
  const inp = (name, label, attrs) => el('label', {}, [label, el('input', Object.assign({ name, 'data-testid': 'cal-' + name }, attrs || {}))]);
  const tbl = (id, head) => el('div', { class: 'table-wrap' }, [el('table', { class: 'grid-table', 'data-testid': id }, [el('thead', {}, [el('tr', {}, head.map((h) => el('th', { text: h })))]), el('tbody')])]);
  const say = (m, ok) => { const e = t('cal-msg'); e.textContent = m; e.className = 'sub ' + (ok ? 'msg-ok' : 'msg-err'); };

  V.init = function (r) {
    root = r;
    root.append(
      el('section', { class: 'card full' }, [
        el('div', { class: 'card-head' }, [el('h2', { text: 'Reference calibration' }), el('span', { class: 'badge', 'data-testid': 'cal-source', text: '--' })]),
        el('div', { class: 'scope', 'data-testid': 'cal-note' }), el('div', { class: 'sub', 'data-testid': 'cal-msg', role: 'status' }),
        el('h2', { text: '1. Start a session' }),
        el('div', { class: 'form-grid' }, [inp('profile_id', 'Profile id', { value: 'my_lamp' }), inp('lamp_type', 'Lamp type', { value: 'bench lamp' }), inp('instrument', 'Reference instrument'), inp('model', 'Model'),
          inp('serial', 'Serial number'), inp('calibration_date', 'Reference calibration date', { placeholder: 'YYYY-MM-DD' }), inp('traceability', 'Traceability'), inp('operator', 'Operator'),
          el('button', { class: 'btn btn-go', 'data-testid': 'cal-new', text: 'Start session', onclick: newSession }),
          el('label', {}, ['Resume session', el('select', { 'data-testid': 'cal-resume', onchange: (e) => { sid = e.target.value || null; refresh(); } })])]),
        el('div', { class: 'sub', 'data-testid': 'cal-sid' })]),
      el('section', { class: 'card full', 'data-testid': 'cal-capture-card', hidden: '' }, [
        el('h2', { text: '2. Capture levels (hold the lamp steady, read the reference radiometer, enter its value)' }),
        el('div', { class: 'form-grid' }, [inp('level_id', 'Level id', { value: 'L1' }), inp('reference', 'Reference reading (uW/cm2/nm)', { type: 'number', step: 'any', min: 0 }), inp('n_samples', 'Samples', { type: 'number', value: 40, min: 5, max: 600 }),
          el('button', { class: 'btn btn-go', 'data-testid': 'cal-capture', text: 'Capture level', onclick: capture }), el('button', { class: 'btn', text: 'Abort capture', onclick: () => post('abort') })]),
        el('div', { class: 'sub', 'data-testid': 'cal-progress' }),
        tbl('cal-levels', ['Level', 'Reference', 'Valid', 'Mean response', 'CV %', 'Drift %/min', 'Quality', 'Problems', '']),
        el('h2', { text: '3. Fit and review' }),
        el('div', { class: 'form-grid' }, [inp('degree', 'Polynomial degree', { type: 'number', value: 1, min: 1, max: 3 }), el('button', { class: 'btn btn-go', 'data-testid': 'cal-finalize', text: 'Fit candidate profile', onclick: finalize })]),
        el('div', { 'data-testid': 'cal-candidate' })]),
      el('section', { class: 'card full' }, [el('h2', { text: 'Profile versions' }), tbl('cal-profiles', ['Profile', 'Version', 'Data', 'Units', 'Instrument / serial', 'Held-out err %', 'Hash', 'Active', ''])]),
      el('section', { class: 'card full' }, [
        el('div', { class: 'card-head' }, [el('h2', { text: 'Calibration history (append-only, hash-chained)' }), el('span', { class: 'verdict neutral', 'data-testid': 'cal-chain', text: '--' })]),
        tbl('cal-history', ['#', 'Time (UTC)', 'Event', 'Details']),
        el('div', { class: 'btn-row' }, [el('button', { class: 'btn', 'data-testid': 'cal-ambient', text: 'Check ambient-light rule', onclick: ambientCheck }), el('span', { class: 'sub', 'data-testid': 'cal-ambient-out' })])]));
  }

  const val = (n) => { const i = root.querySelector('[name="' + n + '"]'); return i ? i.value.trim() : ''; };
  async function newSession() {
    try {
      const s = await window.api('POST', '/api/calibration/sessions', { profile_id: val('profile_id'), lamp_type: val('lamp_type'), operator: val('operator'),
        reference: { instrument: val('instrument'), model: val('model'), serial: val('serial'), calibration_date: val('calibration_date'), traceability: val('traceability') } });
      sid = s.id; say('session ' + sid + ' started', true); await refresh();
    } catch (e) { say(e.message, false); }
  }
  async function post(act, body) { try { const r = await window.api('POST', '/api/calibration/sessions/' + sid + '/' + act, body || {}); await refresh(); return r; } catch (e) { say(e.message, false); } }
  async function capture() {
    const r = await post('capture', { level_id: val('level_id'), reference: Number(val('reference')), n_samples: Number(val('n_samples')) });
    if (r) say('capturing ' + val('level_id') + ' - keep the lamp and geometry steady', true);
  }
  async function finalize() { const r = await post('finalize', { degree: Number(val('degree')) }); if (r) say('candidate profile built (not active yet)', true); }

  async function refresh() {
    try {
      const l = await jget('/api/calibration/sessions'); source = l.source;
      const b = t('cal-source'); b.textContent = source + ' DATA'; b.className = 'badge ' + (source === 'SIMULATED' ? 'badge-sim' : 'badge-real');
      const note = t('cal-note');
      note.textContent = source === 'SIMULATED' ? 'SIMULATED calibration: the fitted profile is permanently marked SIMULATED and can never show physical units. It tests the workflow only.'
        : 'REAL calibration: coefficients come only from the reference values you enter. Physical units are enabled only with complete reference-instrument details AND a held-out error of at most 15 %.';
      note.className = 'scope ' + (source === 'REAL' ? 'real' : '');
      const sel = t('cal-resume'); const keep = sid;
      sel.replaceChildren(el('option', { value: '', text: '-' }), ...l.sessions.map((s) => el('option', { value: s.id, text: s.id + ' (' + s.state + ', ' + s.levels_ok + '/' + s.levels + ' levels ok)' }))); sel.value = keep || '';
      t('cal-capture-card').hidden = !sid;
      if (sid) {
        const s = await jget('/api/calibration/sessions/' + sid); t('cal-sid').textContent = 'Session ' + s.id + ' - ' + s.state + ' - profile ' + s.profile_id + (s.reference_complete ? '' : ' - reference metadata incomplete (relative units only)');
        const cp = s.capture; t('cal-progress').textContent = cp ? 'capturing ' + cp.level_id + ': ' + cp.n_valid + '/' + cp.n_target + ' valid samples, ' + cp.n_rejected + ' rejected' : '';
        t('cal-levels').tBodies[0].replaceChildren(...(s.levels.length ? s.levels.map((x) => el('tr', {}, [x.level_id, f2(x.reference, 3), x.n_valid + '/' + (x.n_valid + x.n_rejected), f2(x.mean_rel, 3), f2(x.cv_pct), f2(x.drift_pct_per_min),
          el('span', { class: 'verdict ' + (x.quality_ok ? 'good' : 'bad'), text: x.quality_ok ? 'OK' : 'EXCLUDED' }), x.problems.join('; '), el('button', { class: 'btn', text: 'Discard', onclick: () => post('discard', { level_id: x.level_id }) })]
          .map((c) => (c && c.nodeType) ? el('td', {}, [c]) : el('td', { text: c })))) : [el('tr', {}, [el('td', { colspan: 9, class: 'sub', text: 'No levels captured yet.' })])]));
        showCandidate(s);
      } else t('cal-sid').textContent = '';
      const p = await jget('/api/calibration/profiles');
      t('cal-profiles').tBodies[0].replaceChildren(...p.versions.map((x) => el('tr', {}, [x.id, x.version, x.data_source, x.physical_allowed ? 'uW/cm2/nm' : 'relative', (x.instrument || '-') + ' / ' + (x.serial || '-'),
        x.heldout_mean_abs_pct_error === null ? '-' : f2(x.heldout_mean_abs_pct_error), x.hash.slice(0, 8), x.active ? 'active' : '', el('button', { class: 'btn', text: 'Use', onclick: () => useProfile(x.id) })]
        .map((c) => (c && c.nodeType) ? el('td', {}, [c]) : el('td', { text: c })))));
      const h = await jget('/api/calibration/history');
      const ch = t('cal-chain'); ch.textContent = h.verify.ok ? 'CHAIN OK (' + h.verify.entries + ')' : 'CHAIN BROKEN'; ch.className = 'verdict ' + (h.verify.ok ? 'good' : 'bad'); ch.title = h.verify.problems.join('\n');
      t('cal-history').tBodies[0].replaceChildren(...h.entries.slice().reverse().slice(0, 25).map((e) => el('tr', {}, [e.seq, e.utc, e.event, JSON.stringify(e.data).slice(0, 140)].map((c) => el('td', { text: String(c) })))));
    } catch (e) { say(e.message, false); }
  }
  async function useProfile(id) { try { await window.api('POST', '/api/settings', { profile_id: id }); say('active profile: ' + id, true); await refresh(); } catch (e) { say(e.message, false); } }
  async function ambientCheck() { try { const r = await jget('/api/calibration/ambient/conformance'); t('cal-ambient-out').textContent = 'Rule ' + r.verdict + ' at threshold ' + r.threshold_fraction + ' (SIMULATED check). ' + (r.warnings[0] || ''); } catch (e) { say(e.message, false); } }

  function showCandidate(s) {
    const box = t('cal-candidate'); const c = s.candidate;
    if (!c) { box.replaceChildren(); return; }
    box.replaceChildren(...[
      el('div', {}, [el('span', { class: 'verdict ' + (c.physical_allowed ? 'good' : 'warn'), 'data-testid': 'cal-units', text: c.physical_allowed ? 'PHYSICAL UNITS ALLOWED' : 'RELATIVE UNITS ONLY' }), ' ', el('span', { class: 'sub', text: c.profile_id + ' ' + c.version + ' (' + c.data_source + ' data)' })]),
      el('div', { class: 'stat-row' }, [['Levels used', c.n_levels], ['Held-out mean error', f2(c.heldout_mean_abs_pct_error) + ' %'], ['Held-out worst', f2(c.heldout_max_abs_pct_error) + ' %'], ['E1 verdict', c.e1_verdict], ['Coefficients', c.poly.map((x) => Number(x).toPrecision(5)).join(', ')]]
        .map((x) => el('div', { class: 'stat' }, [el('span', { class: 'sub', text: x[0] }), el('b', { text: String(x[1]) })]))),
      c.warnings.length ? el('div', { class: 'scope', text: c.warnings.join(' | ') }) : null,
      c.excluded_levels.length ? el('div', { class: 'sub', text: 'Excluded levels: ' + c.excluded_levels.map((x) => x.level_id).join(', ') }) : null,
      s.state === 'candidate' ? el('div', { class: 'btn-row' }, [el('button', { class: 'btn btn-go', 'data-testid': 'cal-accept', text: 'Accept (save as new version)', onclick: async () => { if (await post('accept', { note: 'accepted from dashboard' })) say('profile saved; select it with Use', true); } }),
        el('button', { class: 'btn', 'data-testid': 'cal-reject', text: 'Reject', onclick: () => post('reject', {}) })]) : el('div', { class: 'sub', text: 'Session ' + s.state })].filter((x) => x !== null));
  }

  V.show = function () { refresh(); clearInterval(timer); timer = setInterval(refresh, 1500); };
  V.hide = function () { clearInterval(timer); timer = null; };
  window.LumenestViews.calibration = V;
})();
