/* What the pages can do beyond links and forms: move by keyboard, search everything, sort, select and add up rows, and
   decide findings beside the list. Every page also works without it; the address of each finding still opens its page. */
(() => {
  const $ = (s, el = document) => el.querySelector(s), $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const root = document.documentElement, {prefix, lang} = document.body.dataset, W = JSON.parse($('#words').textContent);
  const el = lang === 'el';
  // the address always names the company, also after a bookmark without one: a reload then stays in this company
  if (/\/c\/\d+$/.test(prefix) && !location.pathname.startsWith(prefix + '/')) history.replaceState(history.state, '', prefix + document.body.dataset.path + location.search + location.hash);
  const store = {get: k => { try { return localStorage[k]; } catch { return null; } }, set: (k, v) => { try { localStorage[k] = v; } catch { /* private window */ } }};
  const make = (tag, props = {}, ...kids) => { const n = Object.assign(document.createElement(tag), props); n.append(...kids); return n; };
  const fold = s => s.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().replace(/ς/g, 'σ');

  // ---- amounts, as the page prints them ----
  const cents = s => {
    if (!/\d/.test(s)) return null;
    const t = s.replace(/[^\d.,-]/g, '');
    return Math.round(parseFloat(el ? t.replace(/\./g, '').replace(',', '.') : t.replace(/,/g, '')) * 100);
  };
  const plain = c => (c / 100).toLocaleString(el ? 'el-GR' : 'en-GB', {minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: 'always'});
  const money = c => el ? plain(c) + ' €' : (c < 0 ? '-€' : '€') + plain(Math.abs(c));

  // ---- messages ----
  const toast = $('#toast');
  let toastTimer, undoItems = null;
  const say = (text, label, act, ms) => {
    clearTimeout(toastTimer);
    toast.replaceChildren(make('span', {textContent: text}));
    if (act) toast.append(make('button', {type: 'button', textContent: label, onclick: act}));
    toast.classList.add('is-on');
    toastTimer = setTimeout(hush, ms || (act ? 9000 : 2200));
  };
  const hush = () => { if (toast.matches(':hover, :focus-within')) toastTimer = setTimeout(hush, 2000); else toast.classList.remove('is-on'); };

  const copy = async text => {
    try { await navigator.clipboard.writeText(text); } catch {  // no clipboard over plain http
      const t = make('textarea', {value: text});
      ($('dialog[open]') || document.body).append(t);
      t.select();
      document.execCommand('copy');
      t.remove();
    }
    say(`${W.copied}${text.length < 40 ? ' ' + text : ''}`);
  };

  // ---- tables: header that stays, sorting, selection ----
  const picked = new Set();
  let lastPick = null;
  const rowsOf = t => [...t.tBodies[0].rows];
  const fit = wrap => { const t = wrap.firstElementChild; wrap.classList.toggle('fits', t.offsetWidth <= wrap.clientWidth + 1); };
  const sizes = new ResizeObserver(es => es.forEach(e => fit(e.target)));
  const value = cell => {
    const s = cell.textContent.trim(), d = s.match(/^(\d\d)\/(\d\d)\/(\d{4})$/);
    return !s || s === '—' ? null : d ? +(d[3] + d[2] + d[1]) : cell.classList.contains('num') ? cents(s) ?? s : s;
  };
  const words = new Intl.Collator(lang, {numeric: true, sensitivity: 'base'});
  const sort = (table, th) => {
    const dir = th.ariaSort ? (th.ariaSort === 'ascending' ? -1 : 1) : th.classList.contains('num') ? -1 : 1, i = th.cellIndex;
    $$('th[aria-sort]', table).forEach(x => x.removeAttribute('aria-sort'));
    th.ariaSort = dir > 0 ? 'ascending' : 'descending';
    const keyed = rowsOf(table).map(r => [value(r.cells[i]), r]);
    keyed.sort(([a], [b]) => a === null ? (b === null ? 0 : 1) : b === null ? -1 :
      dir * (typeof a === 'number' && typeof b === 'number' ? a - b : words.compare(a, b)));
    table.tBodies[0].append(...keyed.map(k => k[1]));
  };
  const setup = table => {
    const wrap = table.parentElement, rows = rowsOf(table);
    if (table.dataset.select) {
      const all = make('input', {type: 'checkbox', ariaLabel: W.selectall});
      const th = make('th', {className: 'pick'}, all);
      th.dataset.tip = W.selectall;
      table.tHead.rows[0].prepend(th);
      rows.forEach(r => r.prepend(make('td', {className: 'pick'}, make('input', {type: 'checkbox', ariaLabel: W.selectrow}))));
    }
    if (rows.length > 1) $$('th:not(.pick) .about', table.tHead).forEach(s => { s.role = 'button'; s.dataset.tip += `\n\n${W.sort}`; });
    wrap.classList.toggle('long', rows.length > 15);
    fit(wrap);
    sizes.observe(wrap);
  };
  const pick = (row, on) => {
    row.classList.toggle('is-picked', on);
    $('.pick input', row).checked = on;
    picked[on ? 'add' : 'delete'](row);
  };
  const selbar = $('#selbar'), selAct = $('#sel-act');
  const showPicked = () => {
    for (const t of $$('table[data-select]')) {
      const n = rowsOf(t).filter(r => picked.has(r)).length, box = $('thead .pick input', t);
      box.checked = n > 0 && n === t.tBodies[0].rows.length;
      box.indeterminate = n > 0 && !box.checked;
    }
    selbar.hidden = !picked.size;
    if (!picked.size) return;
    const rows = [...picked], table = rows[0].closest('table');
    $('#sel-n').textContent = `${rows.length} ${W.selected}`;
    selAct.hidden = table.dataset.select !== 'findings';
    $('#sel-sums').replaceChildren(...[...table.tHead.rows[0].cells].filter(h => h.classList.contains('num')).flatMap(h => {
      const vs = rows.map(r => r.cells[h.cellIndex].textContent).filter(s => s.includes('€')).map(cents);
      if (!vs.length) return [];
      const sum = vs.reduce((a, b) => a + b, 0), b = make('button', {type: 'button', onclick: () => copy(plain(sum))}, make('span', {textContent: h.textContent.trim()}), money(sum));
      b.dataset.sum = sum;
      return [b];
    }));
  };
  const clearPicked = () => { [...picked].forEach(r => pick(r, false)); showPicked(); };
  const onPick = (box, range) => {
    const table = box.closest('table');
    if ([...picked].some(r => r.closest('table') !== table)) [...picked].filter(r => r.closest('table') !== table).forEach(r => pick(r, false));
    if (box.closest('thead')) rowsOf(table).forEach(r => pick(r, box.checked));
    else {
      const rows = rowsOf(table), row = box.closest('tr'), from = rows.indexOf(lastPick), to = rows.indexOf(row);
      (range && from >= 0 ? rows.slice(Math.min(from, to), Math.max(from, to) + 1) : [row]).forEach(r => pick(r, box.checked));
      lastPick = row;
    }
    showPicked();
  };

  // ---- decisions ----
  const paint = after => {
    for (const a of after) for (const tr of $$(`tr[data-key="${a.key}"]`)) {
      tr.dataset.status = a.status;
      const st = $('.st', tr);
      st.replaceChildren(...(a.status === 'open' ? [] : [make('span', {className: `chip ${a.again ? 'again' : a.status}`, textContent: a.again ? W.again : a.label})]),
        ...(a.assignee ? [make('span', {className: 'who', textContent: a.assignee})] : []));
    }
  };
  // the parts of the page that count decisions are read again; tables of findings are left as they are, in their order
  const refresh = async () => {
    const live = $$('[data-live]');
    if (!live.length) return;
    try {
      const r = await fetch(location.href);
      if (!r.ok) return;
      const fresh = $$('[data-live]', new DOMParser().parseFromString(await r.text(), 'text/html'));
      if (fresh.length === live.length) live.forEach((x, i) => { x.replaceWith(fresh[i]); $$('table.grid', fresh[i]).forEach(setup); });
    } catch { /* the numbers catch up at the next page */ }
  };
  const decide = async (items, text) => {
    let d;
    try {
      const r = await fetch(`${prefix}/findings/decide`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({items})});
      if (r.status === 409) { say((await r.json()).why, '', null, 9000); return false; }
      if (!r.ok) throw 0;
      d = await r.json();
    } catch { say(W.failed); return false; }
    paint(d.after);
    for (const c of $$('[data-count]')) { c.textContent = d.open[c.dataset.count]; c.hidden = !d.open[c.dataset.count]; }
    if (text) { undoItems = d.before; say(text, W.undo, undo); } else undoItems = null;
    refresh();
    return true;
  };
  const undo = async () => {
    const items = undoItems;
    if (!items) return;
    undoItems = null;
    if (await decide(items, '')) { say(W.undone); if (at.key && items.some(i => i.key === at.key)) { drafts.delete(at.key); load(at.key); } }
    else undoItems = items;
  };

  selAct.addEventListener('submit', async e => {
    e.preventDefault();
    const status = e.submitter?.value, assignee = selAct.assignee.value.trim(), rows = [...picked];
    if (!status && !assignee) return selAct.assignee.focus();
    const change = {...(status && {status}), ...(assignee && {assignee})};
    const n = `${rows.length} ${W.findings}: ${[status && W[status], assignee].filter(Boolean).join(', ')}`;
    if (await decide(rows.map(r => ({key: r.dataset.key, ...change})), n)) { selAct.reset(); clearPicked(); }
  });
  selAct.assignee.addEventListener('focus', () => {
    $('#people').replaceChildren(...[...new Set($$('.st .who').map(x => x.textContent))].map(value => make('option', {value})));
  });

  // ---- the finding beside its list ----
  const drawer = $('#drawer'), pane = $('#drawer-body'), drafts = new Map(), at = {key: null, keys: [], from: null};
  const keyOf = a => a?.getAttribute('href')?.match(/\/finding\/([^/?#]+)$/)?.[1];
  const load = async key => {
    at.key = key;
    const i = at.keys.indexOf(key);
    $('#drawer-pos').textContent = at.keys.length > 1 ? `${i + 1} ${W.of} ${at.keys.length}` : '';
    $$('[data-step]', drawer).forEach(b => { b.disabled = !at.keys[i + +b.dataset.step]; });
    const tr = $(`tr[data-key="${key}"]`);
    if (tr) mark(tr);
    pane.setAttribute('aria-busy', 'true');
    let html;
    try {
      const r = await fetch(`${prefix}/finding/${key}?panel=1`);
      if (!r.ok) throw 0;
      html = await r.text();
    } catch { html = null; }
    if (at.key !== key) return;  // another was asked for meanwhile
    pane.removeAttribute('aria-busy');
    const box = make('div', {className: 'fresh'});
    if (html === null) box.append(make('p', {textContent: W.loadfail}), make('button', {type: 'button', className: 'btn', textContent: W.retry, onclick: () => load(key)}));
    else box.innerHTML = html;
    pane.replaceChildren(box);
    pane.scrollTop = 0;
    const form = $('form', pane), draft = drafts.get(key);
    if (form && draft) for (const [k, v] of Object.entries(draft)) { const box = tick(form); if (k === 'received') { if (box) box.checked = v; } else form.elements[k].value = v; }
  };
  const open = link => {
    const key = keyOf(link), list = link.closest('table, ul, main');
    at.keys = [...new Set($$('a[href*="/finding/"]', list).map(keyOf).filter(Boolean))];
    at.from = link;
    drawer.inert = false;
    drawer.classList.add('is-open');
    root.classList.add('has-drawer');
    load(key);
    drawer.focus({preventScroll: true});
  };
  const close = () => {
    if (!at.key) return;
    const back = $(`tr[data-key="${at.key}"] .row-main`) || at.from;
    at.key = null;
    drawer.classList.remove('is-open');
    drawer.inert = true;
    root.classList.remove('has-drawer');
    if (back?.isConnected) back.focus({preventScroll: true});
  };
  const step = n => { const k = at.keys[at.keys.indexOf(at.key) + n]; if (k) load(k); return !!k; };
  const tick = f => $('input[type=checkbox][name=received]', f);
  const fields = f => ({status: f.elements.status.value, assignee: f.elements.assignee.value, note: f.elements.note.value,
    ...(f.elements.partner && {partner: +f.elements.partner.value}), ...(tick(f) && {received: tick(f).checked})});
  pane.addEventListener('input', e => { if (e.target.form && at.key) drafts.set(at.key, fields(e.target.form)); });
  pane.addEventListener('submit', async e => {
    e.preventDefault();
    const key = at.key, next = e.submitter?.value === 'next', v = fields(e.target);
    if (await decide([{key, ...v}], `${W.saved}: ${v.status === 'open' ? v.assignee || key : W[v.status]}`)) {
      drafts.delete(key);
      if (next && at.key === key && !step(1)) close();
    }
  });
  $('#drawer-close').onclick = close;
  $$('[data-step]', drawer).forEach(b => { b.onclick = () => step(+b.dataset.step); });

  // ---- the row the keyboard is on ----
  const mark = row => {
    $$('tr.is-at').forEach(r => r.classList.remove('is-at'));
    row.classList.add('is-at');
    row.scrollIntoView({block: 'nearest'});
    const bar = $('.topbar').offsetHeight + 44, top = row.getBoundingClientRect().top;
    if (top < bar) scrollBy(0, top - bar);
    const under = row.getBoundingClientRect().bottom - (innerHeight - 90);
    if (under > 0 && !selbar.hidden) scrollBy(0, under);
  };
  const here = () => $('main tr.is-at');
  const move = n => {
    if (at.key) return step(n);
    const rows = $$('main table.grid tbody tr'), i = rows.indexOf(here());
    const row = rows[i < 0 ? 0 : Math.max(0, Math.min(rows.length - 1, i + n))];
    if (row) mark(row);
  };
  const act = async status => {
    const rows = at.key ? [] : [...picked].filter(r => r.dataset.key), row = here();
    const keys = at.key ? [at.key] : rows.length ? rows.map(r => r.dataset.key) : row?.dataset.key ? [row.dataset.key] : [];
    if (!keys.length) return;
    const was = at.key;
    if (!await decide(keys.map(key => ({key, status})), `${keys.length > 1 ? `${keys.length} ${W.findings}: ` : ''}${W[status]}`)) return;
    if (was) { const d = drafts.get(was); if (d) d.status = status; if (at.key === was && !step(1)) load(was); } else if (rows.length) clearPicked(); else move(1);
  };

  // ---- search over everything ----
  const palette = $('#palette'), ask = $('#palette-q'), list = $('#palette-list');
  const pages = $$('.nav a').map(a => ({group: W.pages, label: $('span', a).textContent, href: a.getAttribute('href'), go: a.dataset.go}))
    .concat($$('.foot > a').slice(1).map(a => ({group: W.pages, label: a.textContent, href: a.getAttribute('href')})));
  let asked = 0, askTimer, options = [], active = 0;
  const point = i => {
    active = Math.max(0, Math.min(options.length - 1, i));
    options.forEach((o, n) => o.setAttribute('aria-selected', n === active));
    if (options[active]) { ask.setAttribute('aria-activedescendant', options[active].id); options[active].scrollIntoView({block: 'nearest'}); } else ask.removeAttribute('aria-activedescendant');
  };
  const show = (found, q, pending) => {
    const hits = pages.filter(p => fold(p.label).includes(fold(q)));
    const items = [...(q ? found : []), ...hits, ...(q ? [{group: '', label: `${W.all} “${q}”`, href: `${prefix}/search?q=${encodeURIComponent(q)}`}] : [])];
    const nodes = [];
    let group = null;
    options = items.map((it, i) => {
      if (it.group !== group) { group = it.group; if (group) nodes.push(make('div', {className: 'palette-group', textContent: group})); }
      const a = make('a', {href: it.href, id: `opt-${i}`, role: 'option', tabIndex: -1}, make('span', {textContent: it.label}));
      if (it.go) a.append(make('span', {className: 'hint'}, make('kbd', {textContent: 'G'}), ' ', make('kbd', {textContent: it.go})));
      else if (it.hint) a.append(make('span', {className: 'hint', textContent: it.hint}));
      nodes.push(a);
      return a;
    });
    if (q && !pending && !found.length && !hits.length) nodes.unshift(make('div', {className: 'palette-group', textContent: W.none}));
    list.replaceChildren(...nodes);
    point(0);
  };
  ask.addEventListener('input', () => {
    const q = ask.value.trim(), n = ++asked;
    clearTimeout(askTimer);
    show([], q, true);  // never the results of the text before: Enter would open one of them
    if (q.length < 2) return;
    askTimer = setTimeout(async () => {
      try { const r = await fetch(`${prefix}/quick?q=${encodeURIComponent(q)}`), d = r.ok ? await r.json() : []; if (n === asked) show(d, q); } catch { if (n === asked) show([], q, true); }
    }, 130);
  });
  ask.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); point(active + (e.key === 'ArrowDown' ? 1 : -1)); }
    if (e.key === 'Enter' && options[active]) { e.preventDefault(); palette.close(); options[active].click(); }
  });
  list.addEventListener('click', () => palette.close());
  list.addEventListener('mousemove', e => { const i = options.indexOf(e.target.closest('a')); if (i >= 0 && i !== active) point(i); });
  const find = () => { ask.value = ''; asked++; clearTimeout(askTimer); show([], '', true); palette.showModal(); ask.focus(); };
  $('#find').addEventListener('click', e => { if (!e.ctrlKey && !e.metaKey) { e.preventDefault(); find(); } });
  if (/Mac|iP/.test(navigator.platform)) $('#find kbd').textContent = '⌘ K';

  // ---- shortcuts: by the place of the key, so that they work while the keyboard is Greek ----
  const keys = $('#keys'), keysOn = $('#keys-on');
  $('#go-keys').append(...$$('.nav a').map(a => make('li', {}, make('span', {textContent: $('span', a).textContent}), make('span', {}, make('kbd', {textContent: 'G'}), make('kbd', {textContent: a.dataset.go})))));
  keysOn.checked = store.get('tallyKeys') !== 'off';
  keysOn.onchange = () => store.set('tallyKeys', keysOn.checked ? 'on' : 'off');
  $('#keys-btn').onclick = () => keys.showModal();
  for (const d of [palette, keys]) d.addEventListener('click', e => { if (e.target === d) d.close(); });
  let go = 0;
  document.addEventListener('keydown', e => {
    if (e.code === 'KeyK' && (e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey) { e.preventDefault(); if (!palette.open) { keys.close(); find(); } return; }
    if (e.isComposing || $('dialog[open]')) return;
    if (e.key === 'Escape') {
      if (side.classList.contains('is-open')) return menu(false);
      if (at.key) return close();
      if (picked.size) return clearPicked();
      if (e.target.matches('main input')) e.target.blur();
      return;
    }
    const sorter = e.target.closest?.('.grid thead [role=button]');
    if (sorter && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); return sort(sorter.closest('table'), sorter.closest('th')); }
    if (e.ctrlKey || e.metaKey || e.altKey || !keysOn.checked) return;
    if (e.target.matches('textarea, select, [contenteditable], input:not([type=checkbox], [type=radio])')) return;
    if (e.key === '?') { e.preventDefault(); return keys.showModal(); }
    if (e.shiftKey) return;
    if (go && Date.now() - go < 1500) {
      go = 0;
      const a = $(`.nav a[data-go="${e.code.replace('Key', '')}"]`);
      if (a) { e.preventDefault(); a.click(); }
      return;
    }
    const does = {KeyG: () => { go = Date.now(); }, KeyJ: () => move(1), KeyK: () => move(-1), KeyA: () => act('approved'), KeyE: () => act('explained'), KeyD: () => act('fixed'), KeyW: () => act('waiting'), KeyU: undo,
      KeyX: () => { const b = here() && $('.pick input', here()); if (b) { b.checked = !b.checked; onPick(b); } },
      Slash: () => { const q = $('main .filters input[name=q]'); if (q) { q.focus(); q.select(); } else find(); }}[e.code];
    if (does) { e.preventDefault(); if (!e.repeat || /Key[JK]/.test(e.code)) does(); return; }
    if (e.key === 'Enter' && here() && !e.target.closest('a, button, input, summary, .drawer')) {
      e.preventDefault();
      ($('.row-main', here()) || $('td:not(.pick) a[href]', here()))?.click();
    }
  });

  // ---- clicks ----
  document.addEventListener('click', e => {
    const t = e.target, sorter = t.closest('.grid thead [role=button]'), link = t.closest('a[href]');
    if (t.matches('.pick input')) return onPick(t, e.shiftKey);
    if (sorter) return sort(sorter.closest('table'), sorter.closest('th'));
    const c = t.closest('[data-copy], [data-copy-from]');
    if (c) return copy(c.dataset.copy ?? document.getElementById(c.dataset.copyFrom).textContent);
    if (!link || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    if (link.closest('main') && keyOf(link)) { e.preventDefault(); return open(link); }
    if (link.origin === location.origin && !/\.csv$/.test(link.pathname) && !(link.hash && link.pathname + link.search === location.pathname + location.search)) going();
  });

  // ---- one button that copies the amount under the pointer ----
  const copyBtn = $('#copy-btn');
  let cell = null;
  document.addEventListener('mouseover', e => {
    if (copyBtn.contains(e.target)) return;
    const td = e.target.closest?.('main td.num');
    if (td === cell) return;
    cell = td && td.textContent.includes('€') ? td : null;
    copyBtn.hidden = !cell;
    if (!cell) return;
    const r = document.createRange();
    r.selectNodeContents(cell);
    const b = r.getBoundingClientRect(), row = cell.getBoundingClientRect();
    copyBtn.style.left = `${b.left + scrollX - 28}px`;
    copyBtn.style.top = `${row.top + scrollY + (row.height - 24) / 2}px`;
  });
  copyBtn.onclick = () => cell && copy(cell.textContent.replace(/[€\s]/g, ''));

  // ---- the shell ----
  const side = $('#side'), scrim = $('#scrim'), menuBtn = $('#menu');
  const menu = on => { side.classList.toggle('is-open', on); scrim.hidden = !on; menuBtn.setAttribute('aria-expanded', on); (on ? $('.nav a', side) : menuBtn).focus(); };
  menuBtn.onclick = () => menu(!side.classList.contains('is-open'));
  scrim.onclick = () => menu(false);
  const density = $('#density');
  const dense = on => { if (on) root.dataset.density = 'compact'; else delete root.dataset.density; density.setAttribute('aria-pressed', on); };
  dense(root.dataset.density === 'compact');
  density.onclick = () => { const on = root.dataset.density !== 'compact'; dense(on); store.set('tallyDensity', on ? 'compact' : ''); };
  $('#sel-clear').onclick = clearPicked;

  let goingTimer;
  const still = () => { clearTimeout(goingTimer); root.classList.remove('is-going'); $$('[aria-busy=true].btn').forEach(b => b.removeAttribute('aria-busy')); };
  const going = () => { clearTimeout(goingTimer); goingTimer = setTimeout(() => root.classList.add('is-going'), 250); };
  document.addEventListener('submit', e => { if (e.target.dataset.confirm && !confirm(e.target.dataset.confirm)) e.preventDefault(); });
  document.addEventListener('submit', e => { if (!e.defaultPrevented && e.target.method !== 'dialog') { e.submitter?.setAttribute('aria-busy', 'true'); going(); } });
  addEventListener('pageshow', e => { still(); if (e.persisted) { side.classList.remove('is-open'); scrim.hidden = true; } });

  $$('main table.grid').forEach(setup);
  const file = $('a[data-download]');  // the export just made: its file comes by itself, once
  if (file) { history.replaceState(history.state, '', location.pathname); file.click(); }
  // the browser restores ticked boxes after "back"; the selection starts empty
  $$('.pick input').forEach(b => { b.checked = false; });
})();
