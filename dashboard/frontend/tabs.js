'use strict';
/* Tab framework (Phase 5+). Each view registers {name, init(root), show(), hide()}; views never contain measurement logic -
   they only display what the backend (Phase-3 engine + analysis pipelines) returns. */
window.LumenestViews = window.LumenestViews || {};
(function () {
  const views = window.LumenestViews;
  function el(tag, attrs, kids) {
    const e = document.createElement(tag);
    for (const k in (attrs || {})) {
      if (k === 'text') e.textContent = attrs[k]; else if (k === 'class') e.className = attrs[k];
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), attrs[k]); else e.setAttribute(k, attrs[k]);
    }
    for (const c of [].concat(kids || [])) if (c !== null && c !== undefined) e.append(c.nodeType ? c : document.createTextNode(String(c)));
    return e;
  }
  window.el = el;
  const f2 = (x, d) => (x === null || x === undefined || Number.isNaN(x)) ? '--' : Number(x).toFixed(d === undefined ? 2 : d);
  window.f2 = f2;
  async function jget(path) { return window.api('GET', path); }
  window.jget = jget;
  function select(name) {
    if (!views[name] && name !== 'live') name = 'live';
    document.querySelectorAll('.tab').forEach((t) => { const on = t.dataset.view === name; t.classList.toggle('active', on); t.setAttribute('aria-selected', on); });
    document.querySelectorAll('main.view').forEach((m) => { m.hidden = m.id !== 'view-' + name; });
    for (const k in views) { if (k === name) { if (!views[k]._init) { views[k].init(document.getElementById('view-' + k)); views[k]._init = true; } views[k].show && views[k].show(); } else views[k].hide && views[k].hide(); }
    if (location.hash.slice(1) !== name) history.replaceState(null, '', '#' + name);
    window.dispatchEvent(new CustomEvent('lumenest-view', { detail: name }));
  }
  window.selectView = select;
  document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('.tab').forEach((t) => t.addEventListener('click', () => select(t.dataset.view)));
    select(location.hash.slice(1) || 'live');
  });
  window.addEventListener('hashchange', () => select(location.hash.slice(1) || 'live'));
})();
