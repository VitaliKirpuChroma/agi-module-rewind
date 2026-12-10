// Rewind's page: protected folders, a timeline of checkpoints per folder, a diff viewer between a checkpoint and now (or two checkpoints), restore with a preview and confirm sheet, and storage stats.
(function () {
  'use strict';
  const { h, api, toast, guard, sheet, bytes, num, actions, subtitle, empty, badge } = window.kit;
  const root = document.getElementById('app');
  const KINDS = { manual: 'Manual', auto: 'Automatic', guard: 'Before a tool', safety: 'Safety', restore: 'Restored' };
  // A link can open a comparison: #a=12&b=15&file=src/app.py (b left out compares with now).
  const LINK = new URLSearchParams(location.hash.slice(1));
  const S = { summary: null, folder: null, cps: [], a: null, b: null, diff: null, file: null, view: localStorage.getItem('rw-view') || 'split', checked: new Set(), filter: '', latest: null };

  const el = { stats: h('div', { class: 'rw-stats' }), main: h('div', { style: { display: 'grid', gap: '16px' } }) };
  root.append(el.stats, el.main);

  function hm(t) { return new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }); }
  function day(t) { return new Date(t * 1000).toLocaleDateString([], { month: 'short', day: 'numeric' }); }
  function ago(t) {
    const s = Date.now() / 1000 - t;
    if (s < 60) return 'just now';
    if (s < 3600) return Math.floor(s / 60) + ' min ago';
    if (s < 86400) return Math.floor(s / 3600) + ' h ago';
    return Math.floor(s / 86400) + ' d ago';
  }
  function baseName(p) { return String(p).split(/[\\/]/).filter(Boolean).pop() || p; }
  function cpById(id) { return S.cps.find((c) => c.id === id); }
  function counts(c) { return h('span', { class: 'rw-counts' }, h('span', { class: 'a', text: '+' + num(c.added) }), h('span', { class: 'c', text: '~' + num(c.changed) }), h('span', { class: 'd', text: '−' + num(c.deleted) })); }
  function spinner(text) { return h('div', { class: 'rw-note' }, h('span', { class: 'k-spin' }), ' ', text || 'Loading…'); }

  async function watchJob(id, label) {
    const t = h('div', { class: 'k-toast' }, h('span', { class: 'k-spin' }), ' ', label);
    document.getElementById('k-toasts').append(t);
    try {
      const job = await kit.watchJob(id, (j) => { t.lastChild.textContent = ' ' + label + (j.total ? ` ${Math.round(100 * j.done / j.total)}%` : ''); });
      if (job.state !== 'done') throw new Error(job.text || job.state);
      return job;
    } finally { t.remove(); }
  }

  async function loadSummary() {
    const s = await api('api/summary');
    S.summary = s;
    renderStats();
    if (!s.folders.length) { renderEmpty(); return; }
    if (!S.folder || !s.folders.some((f) => f.id === S.folder)) {
      const pick = s.folders.slice().sort((x, y) => ((y.latest && y.latest.created) || 0) - ((x.latest && x.latest.created) || 0))[0];
      await selectFolder(pick.id);
      return;
    }
    const f = s.folders.find((x) => x.id === S.folder);
    const latest = f.latest ? f.latest.id : null;
    if (latest !== S.latest) await loadCheckpoints(true);
    else { renderFolders(); renderStorage(); }
  }

  function renderStats() {
    const s = S.summary;
    const watched = s.folders.filter((f) => f.watched).length;
    const saved = Math.max(0, s.logical_bytes - s.stored_bytes);
    el.stats.replaceChildren(
      h('div', { class: 'k-card' }, kit.stat(num(s.folders.length), 'folders'), h('span', { class: 'rw-ratio', text: watched + ' watched live' })),
      h('div', { class: 'k-card' }, kit.stat(num(s.checkpoints), 'checkpoints'), h('span', { class: 'rw-ratio', text: num(s.blobs) + ' distinct file contents' })),
      h('div', { class: 'k-card' }, kit.stat(bytes(s.stored_bytes), 'stored on disk'), h('span', { class: 'rw-ratio', text: 'for ' + bytes(s.logical_bytes) + ' of checkpointed files' })),
      h('div', { class: 'k-card' }, kit.stat((s.ratio ? s.ratio.toFixed(1) : '0') + '×', 'smaller by dedupe'), h('span', { class: 'rw-ratio', text: bytes(saved) + ' not stored twice' })));
    subtitle(watched ? `Watching ${watched} folder${watched === 1 ? '' : 's'} · every ${s.settings.poll_seconds}s` : 'Undo for anything an agent does to your files');
  }

  function renderEmpty() {
    S.folder = null;
    el.main.replaceChildren(h('div', { class: 'k-card' }, h('div', { class: 'rw-hero' },
      h('div', { class: 'rw-glyph', text: '⟲' }),
      h('h2', { text: 'Protect your first folder' }),
      h('p', { text: 'Rewind keeps checkpoints of a folder — every file, stored once and compressed — so anything an agent edits or deletes can be compared and put back in one step. Pick a project, a documents folder or a build: git is not needed.' }),
      h('div', { class: 'k-row', style: { justifyContent: 'center' } },
        h('button', { class: 'k-btn k-btn--primary', text: 'Protect a folder…', onclick: protectFolder }),
        h('button', { class: 'k-btn', text: 'One checkpoint only…', onclick: () => checkpointNow(true) })))));
  }

  async function selectFolder(id) {
    S.folder = id; S.a = null; S.b = null; S.diff = null; S.file = null; S.checked.clear();
    await loadCheckpoints(false);
  }

  async function loadCheckpoints(keep) {
    const got = await api('api/checkpoints', { query: { folder: S.folder, limit: 200 } });
    S.cps = got.checkpoints;
    S.total = got.total;
    S.latest = S.cps.length ? S.cps[0].id : null;
    if (!keep || !cpById(S.a)) { S.a = S.latest; S.b = null; }
    if (LINK.has('a') && cpById(+LINK.get('a'))) {
      S.a = +LINK.get('a'); S.b = cpById(+LINK.get('b')) ? +LINK.get('b') : null;
      LINK.delete('a');
    }
    if (S.b != null && !cpById(S.b)) S.b = null;
    renderMain();
    if (!keep) loadDiff();
  }

  function folderInfo() { return S.summary.folders.find((f) => f.id === S.folder); }

  function renderMain() {
    el.main.replaceChildren(
      h('div', { class: 'k-card', style: { display: 'grid', gap: '12px' } }, el.folders = h('div', { class: 'rw-folders' }), el.head = h('div'), el.tl = h('div', { class: 'rw-tl' }), legend(), el.sel = h('div')),
      el.diffCard = h('div', { class: 'k-card' }),
      el.storage = h('div', { class: 'k-card' }));
    renderFolders();
    renderTimeline();
    renderSelection();
    renderDiff();
    renderStorage();
  }

  function renderFolders() {
    if (!el.folders) return;
    el.folders.replaceChildren(...S.summary.folders.map((f) => {
      const act = f.activity || {};
      const live = h('span', { class: 'rw-live' + (f.watched ? (act.settling ? ' is-warn' : ' is-on') : ''), title: f.watched ? (act.settling ? 'Changes settling…' : 'Watching') : 'Not watched' });
      return h('button', { class: 'rw-chip' + (f.id === S.folder ? ' is-on' : ''), title: f.path, onclick: () => selectFolder(f.id) },
        live, h('span', { class: 'rw-chip__name', text: baseName(f.path) }), h('span', { class: 'rw-chip__n', text: num(f.checkpoints) }), f.exists ? null : badge('gone', 'bad'));
    }));
    const f = folderInfo();
    if (!f || !el.head) return;
    const sw = h('input', { type: 'checkbox', checked: f.watched, onchange: async () => {
      await guard(() => api('api/watch', { body: { folder: f.id, on: sw.checked } }), sw.checked ? 'Watching ' + baseName(f.path) : 'Stopped watching');
      loadSummary();
    } });
    const act = f.activity || {};
    const status = f.watched ? (act.alarm ? badge('big change!', 'bad') : act.settling ? badge('changes settling', 'warn') : badge('live', 'ok')) : badge('not watched');
    el.head.replaceChildren(h('div', { class: 'rw-head' },
      h('h2', { text: baseName(f.path) }), status,
      h('span', { class: 'rw-path k-grow', text: f.path, title: f.path }),
      h('label', { class: 'rw-switch' }, sw, 'Watch'),
      h('button', { class: 'k-btn', text: '＋ Checkpoint now', onclick: () => checkpointNow(false) })));
  }

  function legend() {
    return h('div', { class: 'rw-legend' },
      ...Object.entries(KINDS).map(([k, label]) => h('span', { class: 'rw-kind-' + k }, h('i'), label)),
      h('span', null, h('b', { style: { background: 'var(--s-pass)' } }), 'added'),
      h('span', null, h('b', { style: { background: 'var(--s-run)' } }), 'changed'),
      h('span', null, h('b', { style: { background: 'var(--s-fail)' } }), 'deleted'),
      h('span', { text: 'Click a checkpoint to compare it with now; Shift+click a second one to compare the two.' }));
  }

  function renderTimeline() {
    const list = S.cps.slice().reverse();
    if (!list.length) { el.tl.replaceChildren(empty('No checkpoints of this folder yet.', 'Press Checkpoint now.')); return; }
    const max = Math.max(1, ...list.map((c) => Math.max(c.added, c.changed, c.deleted)));
    const hgt = (n) => (n ? 4 + 38 * Math.log1p(n) / Math.log1p(max) : 0) + 'px';
    const idxA = list.findIndex((c) => c.id === S.a);
    const idxB = S.b == null ? list.length : list.findIndex((c) => c.id === S.b);
    const lo = Math.min(idxA, idxB), hi = Math.max(idxA, idxB);
    const track = h('div', { class: 'rw-tl__track' });
    let lastDay = '';
    list.forEach((c, i) => {
      const d = day(c.created);
      if (d !== lastDay) { if (lastDay) track.append(h('div', { class: 'rw-day' }, h('span', { text: d }))); lastDay = d; }
      const cls = ['rw-node', 'rw-kind-' + c.kind];
      if (c.id === S.a) cls.push('is-a');
      if (c.id === S.b) cls.push('is-b');
      if (idxA >= 0 && i > lo && i <= hi) cls.push('in-range');
      track.append(h('button', {
        class: cls.join(' '),
        title: `#${c.id} · ${KINDS[c.kind] || c.kind}${c.label ? ' · ' + c.label : ''}\n${new Date(c.created * 1000).toLocaleString()}\n${num(c.files)} files, ${bytes(c.bytes)}\n+${c.added} added, ~${c.changed} changed, −${c.deleted} deleted`,
        onclick: (e) => pick(c.id, e.shiftKey),
      },
      h('div', { class: 'rw-bars' }, h('i', { class: 'a', style: { height: hgt(c.added) } }), h('i', { class: 'c', style: { height: hgt(c.changed) } }), h('i', { class: 'd', style: { height: hgt(c.deleted) } })),
      h('span', { class: 'rw-dot' }), h('span', { class: 'rw-id', text: '#' + c.id }), h('span', { class: 'rw-time', text: hm(c.created) }), h('span', { class: 'rw-label', text: c.label || KINDS[c.kind] || c.kind })));
    });
    const now = h('button', { class: 'rw-node rw-now' + (S.b == null ? ' is-b in-range' : ''), title: 'The folder as it is now', onclick: () => { S.b = null; refreshSelection(); } },
      h('div', { class: 'rw-bars' }), h('span', { class: 'rw-dot' }), h('span', { class: 'rw-id', text: 'Now' }), h('span', { class: 'rw-time', text: hm(Date.now() / 1000) }), h('span', { class: 'rw-label', text: 'live folder' }));
    if (S.b != null) now.classList.remove('in-range');
    track.append(now);
    const keepScroll = el.tl.scrollLeft, wasEnd = el.tl.scrollLeft + el.tl.clientWidth >= el.tl.scrollWidth - 4;
    el.tl.replaceChildren(track);
    requestAnimationFrame(() => { el.tl.style.scrollBehavior = 'auto'; el.tl.scrollLeft = wasEnd || !keepScroll ? el.tl.scrollWidth : keepScroll; el.tl.style.scrollBehavior = ''; });
  }

  function pick(id, second) {
    if (second && S.a != null && id !== S.a) {
      const [x, y] = [S.a, id].sort((p, q) => p - q);
      S.a = x; S.b = y;
    } else { S.a = id; S.b = null; }
    refreshSelection();
  }

  function refreshSelection() { S.checked.clear(); S.file = null; renderTimeline(); renderSelection(); loadDiff(); }

  function renderSelection() {
    const a = cpById(S.a);
    if (!a) { el.sel.replaceChildren(); return; }
    const b = S.b != null ? cpById(S.b) : null;
    const pill = (c) => h('span', { class: 'rw-pill rw-pill--k rw-kind-' + c.kind }, h('b', { text: '#' + c.id }), c.label || KINDS[c.kind], h('span', { class: 'k-muted', text: ago(c.created) }));
    el.sel.replaceChildren(h('div', { class: 'rw-sel' },
      pill(a), h('span', { class: 'rw-arrow', text: '→' }), b ? pill(b) : h('span', { class: 'rw-pill', text: 'Now' }),
      h('span', { class: 'k-muted k-small', text: `${num(a.files)} files · ${bytes(a.bytes)}` }),
      h('span', { class: 'k-grow' }),
      h('button', { class: 'k-btn k-btn--primary', text: `⟲ Restore folder to #${a.id}…`, onclick: () => restoreFlow(a, []) })));
  }

  async function loadDiff() {
    if (!S.a) { S.diff = null; renderDiff(); return; }
    S.diff = 'loading';
    renderDiff();
    const want = [S.a, S.b];
    const got = await guard(() => api('api/diff', { query: { a: S.a, b: S.b == null ? '' : S.b } }));
    if (want[0] !== S.a || want[1] !== S.b) return;
    S.diff = got || null;
    renderDiff();
    if (!got || !got.changes.length) return;
    const linked = LINK.get('file');
    LINK.delete('file');
    loadFile(got.changes.some((c) => c.path === linked) ? linked : got.changes[0].path);
  }

  function renderDiff() {
    const card = el.diffCard;
    if (!card) return;
    const d = S.diff;
    const title = h('h2', null, 'What changed', d && d !== 'loading' ? h('span', { class: 'rw-counts', style: { marginLeft: '6px' } }, h('span', { class: 'a', text: '+' + d.summary.added }), h('span', { class: 'c', text: '~' + d.summary.changed }), h('span', { class: 'd', text: '−' + d.summary.deleted })) : null,
      h('span', { class: 'k-grow' }), h('button', { class: 'k-btn k-btn--ghost', text: '↻ Refresh', onclick: loadDiff }));
    if (d === 'loading') { card.replaceChildren(title, spinner('Comparing…')); return; }
    if (!d) { card.replaceChildren(title, empty('Pick a checkpoint on the timeline.')); return; }
    if (!d.changes.length) { card.replaceChildren(title, empty(S.b == null ? 'Nothing changed since this checkpoint.' : 'These two checkpoints are the same.', 'The folder matches it file for file.')); return; }
    const q = S.filter.toLowerCase();
    const shown = d.changes.filter((c) => !q || c.path.toLowerCase().includes(q));
    const label = { added: '+', changed: '~', deleted: '−' };
    const list = h('ul', null, shown.map((c) => {
      const box = h('input', { type: 'checkbox', checked: S.checked.has(c.path), onclick: (e) => e.stopPropagation(), onchange: () => { box.checked ? S.checked.add(c.path) : S.checked.delete(c.path); updateRestoreBtn(); } });
      const size = c.status === 'changed' ? (c.old_size === c.new_size ? bytes(c.new_size) : `${bytes(c.old_size)} → ${bytes(c.new_size)}`) : bytes(c.status === 'added' ? c.new_size : c.old_size);
      return h('li', { class: c.path === S.file ? 'is-on' : null, title: c.path, onclick: () => loadFile(c.path) },
        box, h('span', { class: 'rw-st ' + c.status, text: label[c.status] }), h('span', { class: 'rw-fname', text: '‎' + c.path }), h('span', { class: 'rw-fsize', text: size }));
    }));
    const filter = h('input', { class: 'k-input k-grow', placeholder: 'Filter files…', value: S.filter, oninput: () => { S.filter = filter.value; const pos = filter.selectionStart; renderDiff(); const f2 = card.querySelector('.rw-files input.k-input'); f2.focus(); f2.setSelectionRange(pos, pos); } });
    const all = h('input', { type: 'checkbox', title: 'Select all shown', checked: shown.length && shown.every((c) => S.checked.has(c.path)), onchange: () => { shown.forEach((c) => all.checked ? S.checked.add(c.path) : S.checked.delete(c.path)); renderDiff(); } });
    el.restoreSel = h('button', { class: 'k-btn', onclick: () => restoreFlow(cpById(S.a), [...S.checked]) });
    updateRestoreBtn();
    el.view = h('div', { class: 'rw-view' });
    card.replaceChildren(title,
      h('div', { class: 'rw-diff' },
        h('div', { class: 'rw-files' }, h('div', { class: 'rw-files__head' }, all, filter), list),
        el.view),
      h('div', { class: 'k-row k-row--end', style: { marginTop: '10px' } },
        d.total > d.changes.length ? h('span', { class: 'k-muted k-small k-grow', text: `Showing the first ${num(d.changes.length)} of ${num(d.total)} files.` }) : null,
        el.restoreSel));
    renderFile();
  }

  function updateRestoreBtn() {
    if (!el.restoreSel) return;
    const n = S.checked.size;
    el.restoreSel.textContent = n ? `⟲ Restore ${n} selected file${n === 1 ? '' : 's'} to #${S.a}…` : 'Tick files to restore only those';
    el.restoreSel.disabled = !n;
    el.restoreSel.className = 'k-btn' + (n ? ' k-btn--primary' : '');
  }

  async function loadFile(path) {
    S.file = path; S.fileData = 'loading';
    for (const li of el.diffCard.querySelectorAll('.rw-files li')) li.classList.toggle('is-on', li.title === path);
    renderFile();
    const want = [S.a, S.b, path];
    const got = await guard(() => api('api/filediff', { query: { a: S.a, b: S.b == null ? '' : S.b, path } }));
    if (want[0] !== S.a || want[1] !== S.b || want[2] !== S.file) return;
    S.fileData = got || null;
    renderFile();
  }

  function renderFile() {
    if (!el.view) return;
    const d = S.fileData;
    const seg = h('div', { class: 'rw-seg' }, ['split', 'unified'].map((v) => h('button', { class: S.view === v ? 'is-on' : null, text: v === 'split' ? 'Side by side' : 'Unified', onclick: () => { S.view = v; localStorage.setItem('rw-view', v); renderFile(); } })));
    const head = h('div', { class: 'rw-view__head' }, h('b', { class: 'rw-path k-grow', style: { color: 'var(--ink)' }, text: S.file || 'Pick a file' }),
      d && d !== 'loading' && d.stats && d.stats.added != null ? h('span', { class: 'rw-counts' }, h('span', { class: 'a', text: '+' + d.stats.added }), h('span', { class: 'd', text: '−' + d.stats.removed })) : null,
      S.file ? h('button', { class: 'k-btn k-btn--ghost', text: '⟲ This file', title: 'Restore just this file', onclick: () => restoreFlow(cpById(S.a), [S.file]) }) : null, seg);
    let body;
    if (!S.file) body = h('div', { class: 'rw-note', text: 'Pick a file on the left to see its lines.' });
    else if (d === 'loading') body = spinner();
    else if (!d) body = h('div', { class: 'rw-note', text: 'Could not load this file.' });
    else if (d.binary) body = h('div', { class: 'rw-note' }, h('b', { text: 'Binary file' }), h('div', { text: `${d.old_size == null ? 'new' : bytes(d.old_size)} → ${d.new_size == null ? 'deleted' : bytes(d.new_size)}` }));
    else if (d.too_big) body = h('div', { class: 'rw-note', text: 'Too big to show here; ask the agent to diff_checkpoint it with a path.' });
    else if (!d.rows.length) body = h('div', { class: 'rw-note', text: 'No line differs (only the file\'s details changed).' });
    else body = S.view === 'split' ? split(d.rows) : unified(d.rows);
    el.view.replaceChildren(head, h('div', { class: 'rw-view__body' }, body));
  }

  function split(rows) {
    return h('table', { class: 'rw-code split' }, h('tbody', null, rows.map((r) => {
      if (r.t === 'gap') return h('tr', { class: 'gap' }, h('td', { colspan: 4, text: '⋯' }));
      const lc = r.t === 'eq' ? '' : (r.lt != null ? 'del' : 'blank');
      const rc = r.t === 'eq' ? '' : (r.rt != null ? 'add' : 'blank');
      return h('tr', null, h('td', { class: 'n ' + (r.lt != null && r.t !== 'eq' ? 'del' : ''), text: r.l || '' }), h('td', { class: lc, text: r.lt ?? '' }),
        h('td', { class: 'n ' + (r.rt != null && r.t !== 'eq' ? 'add' : ''), text: r.r || '' }), h('td', { class: rc, text: r.rt ?? '' }));
    })));
  }

  function unified(rows) {
    const out = [], adds = [];
    const flush = () => { out.push(...adds.splice(0)); };
    for (const r of rows) {
      if (r.t === 'gap') { flush(); out.push(h('tr', { class: 'gap' }, h('td', { colspan: 4, text: '⋯' }))); continue; }
      if (r.t === 'eq') { flush(); out.push(h('tr', null, h('td', { class: 'n', text: r.l }), h('td', { class: 'n', text: r.r }), h('td', { class: 's', text: ' ' }), h('td', { text: r.lt }))); continue; }
      if (r.lt != null) out.push(h('tr', { class: 'del' }, h('td', { class: 'n del', text: r.l }), h('td', { class: 'n del' }), h('td', { class: 's', text: '−' }), h('td', { text: r.lt })));
      if (r.rt != null) adds.push(h('tr', { class: 'add' }, h('td', { class: 'n add' }), h('td', { class: 'n add', text: r.r }), h('td', { class: 's', text: '+' }), h('td', { text: r.rt })));
    }
    flush();
    return h('table', { class: 'rw-code' }, h('colgroup', null, h('col', { style: { width: '48px' } }), h('col', { style: { width: '48px' } }), h('col', { style: { width: '18px' } }), h('col')), h('tbody', null, out));
  }

  function renderStorage() {
    if (!el.storage) return;
    const s = S.summary;
    const pct = s.logical_bytes ? Math.max(1, 100 * s.stored_bytes / s.logical_bytes) : 0;
    el.storage.replaceChildren(h('h2', null, 'Storage', h('span', { class: 'k-grow' }), h('button', { class: 'k-btn', text: 'Prune old checkpoints…', onclick: pruneFlow })),
      h('div', { class: 'rw-storage' },
        h('div', { class: 'k-row' }, h('span', { class: 'k-grow', text: `${bytes(s.stored_bytes)} on disk for ${bytes(s.logical_bytes)} of checkpointed files` }), h('b', { text: (s.ratio || 0).toFixed(1) + '× smaller' })),
        h('div', { class: 'rw-meter', title: 'Stored vs checkpointed' }, h('i', { style: { width: Math.min(100, pct) + '%' } })),
        kit.table(s.folders, [
          { label: 'Folder', render: (r) => h('span', { title: r.path, text: r.path }) },
          { label: 'Watched', render: (r) => r.watched ? badge('live', 'ok') : badge('off') },
          { label: 'Checkpoints', key: 'checkpoints', num: true },
          { label: 'Latest', render: (r) => r.latest ? `#${r.latest.id} · ${ago(r.latest.created)}` : '' },
          { label: 'Stored', num: true, render: (r) => bytes(r.stored_bytes) },
        ], { onclick: (r) => selectFolder(r.id) }),
        h('div', { class: 'k-muted k-small', text: `Keeps the newest ${s.settings.keep_last} and one a day for ${s.settings.keep_daily} days when pruning · files over ${s.settings.max_file_mb} MB are left out · data in ${s.data_dir}` })));
  }

  async function restoreFlow(cp, paths) {
    if (!cp) return;
    const box = h('div', { class: 'rw-plan' }, spinner('Working out what would change…'));
    const run = sheet(`Restore #${cp.id}${paths.length ? ` · ${paths.length} path${paths.length === 1 ? '' : 's'}` : ' · whole folder'}`, box, [['Cancel', false], ['Restore', true, 'primary']]);
    const btn = [...document.querySelectorAll('.k-sheet footer .k-btn--primary')].pop();
    if (btn) btn.disabled = true;
    const plan = await guard(() => api('api/restore', { body: { id: cp.id, paths, dry_run: true } }));
    if (!plan) { box.replaceChildren(empty('Could not preview the restore.')); return; }
    if (!plan.total) {
      box.replaceChildren(empty('Nothing to restore.', `The ${paths.length ? 'chosen files already match' : 'folder already matches'} checkpoint #${cp.id}.`));
    } else {
      const words = { recreate: 'bring back', overwrite: 'put old content back', delete: 'remove (new since)' };
      box.replaceChildren(
        h('div', { class: 'rw-plan__counts' }, ['recreate', 'overwrite', 'delete'].map((a) => h('span', { class: 'rw-act ' + a, text: `${num(plan.counts[a])} ${words[a]}` })), h('span', { class: 'k-muted k-small', text: `${num(plan.unchanged)} already the same` })),
        kit.table(plan.steps.slice(0, 400), [
          { label: 'Action', render: (s) => h('span', { class: 'rw-act ' + s.action, text: words[s.action] }) },
          { label: 'File', render: (s) => h('span', { class: 'mono', text: s.path }) },
          { label: 'Now', num: true, render: (s) => s.current_size == null ? '—' : bytes(s.current_size) },
          { label: 'After', num: true, render: (s) => s.action === 'delete' ? '—' : bytes(s.size) },
        ], { height: '42vh' }),
        plan.total > 400 ? h('div', { class: 'k-muted k-small', text: `…and ${num(plan.total - 400)} more.` }) : '',
        h('div', { class: 'rw-safe' }, h('b', { text: '✓' }), h('span', { text: 'A safety checkpoint of the folder as it is now is taken first, so this restore can itself be undone.' })));
      if (btn) { btn.disabled = false; btn.textContent = `Restore ${num(plan.total)} change${plan.total === 1 ? '' : 's'}`; }
    }
    if (!(await run)) return;
    const started = await guard(() => api('api/restore', { body: { id: cp.id, paths, dry_run: false } }));
    if (!started) return;
    const job = await guard(() => watchJob(started.job, `Restoring #${cp.id}…`));
    if (job) toast(job.text.split('\n').slice(0, 2).join(' '), 'ok', 9000);
    await loadSummary();
    await loadCheckpoints(false);
  }

  async function protectFolder() {
    const folder = await kit.pickPath({ title: 'Choose a folder to protect' });
    if (!folder) return;
    await startCheckpoint(folder, 'protected', true);
  }

  async function checkpointNow(chooseFolder) {
    const f = folderInfo();
    let folder = f && !chooseFolder ? f.path : null;
    if (!folder) { folder = await kit.pickPath({ title: 'Choose a folder to checkpoint' }); if (!folder) return; }
    const label = h('input', { class: 'k-input', placeholder: 'before refactor', maxlength: 120, style: { width: '100%' } });
    const ok = sheet('Checkpoint ' + baseName(folder), h('label', { class: 'k-field' }, h('span', { text: 'Why (optional)' }), label), [['Cancel', false], ['Take checkpoint', true, 'primary']]);
    setTimeout(() => label.focus(), 30);
    label.addEventListener('keydown', (e) => { if (e.key === 'Enter') document.querySelector('.k-sheet footer .k-btn--primary').click(); });
    if (!(await ok)) return;
    await startCheckpoint(folder, label.value.trim(), false);
  }

  async function startCheckpoint(folder, label, watch) {
    const started = await guard(() => api('api/checkpoint', { body: { folder, label, watch } }));
    if (!started) return;
    const job = await guard(() => watchJob(started.job, 'Checkpointing ' + baseName(folder) + '…'));
    if (job) toast(job.text.split('\n')[0], 'ok', 6000);
    const s = await api('api/summary');
    const found = s.folders.find((f) => f.path.toLowerCase() === String(folder).toLowerCase().replace(/[\\/]+$/, ''));
    S.summary = s;
    renderStats();
    if (found) await selectFolder(found.id); else await loadSummary();
  }

  async function pruneFlow() {
    const s = S.summary.settings;
    const last = h('input', { class: 'k-input', type: 'number', min: 1, value: s.keep_last });
    const daily = h('input', { class: 'k-input', type: 'number', min: 0, value: s.keep_daily });
    const only = h('input', { type: 'checkbox', checked: !!S.folder });
    const out = h('div', { class: 'k-muted k-small' });
    const preview = async () => {
      const got = await guard(() => api('api/prune', { body: { folder: only.checked ? S.folder : 0, keep_last: +last.value, keep_daily: +daily.value, dry_run: true } }));
      if (got) out.textContent = got.dropped.length ? `${got.dropped.length} checkpoint${got.dropped.length === 1 ? '' : 's'} would be dropped (${got.dropped.slice(0, 12).map((i) => '#' + i).join(', ')}${got.dropped.length > 12 ? '…' : ''}); ${got.kept} kept.` : `Nothing to drop; ${got.kept} kept.`;
    };
    for (const i of [last, daily, only]) i.addEventListener('change', preview);
    preview();
    const go = await sheet('Prune old checkpoints', h('div', { style: { display: 'grid', gap: '10px' } },
      h('p', { class: 'k-small', style: { margin: 0 }, text: 'Drops old checkpoints to free Rewind\'s storage. Only Rewind\'s own stored copies are deleted — never your files.' }),
      h('div', { class: 'k-row' }, h('label', { class: 'k-field' }, h('span', { text: 'Keep newest' }), last), h('label', { class: 'k-field' }, h('span', { text: 'One a day for (days)' }), daily)),
      h('label', { class: 'k-row k-small' }, only, 'Only this folder'), out), [['Cancel', false], ['Prune', true, 'primary']]);
    if (!go) return;
    const got = await guard(() => api('api/prune', { body: { folder: only.checked ? S.folder : 0, keep_last: +last.value, keep_daily: +daily.value, dry_run: false } }));
    if (got) toast(`Dropped ${got.dropped.length} checkpoints, freed ${bytes(got.freed_bytes)}.`, 'ok');
    await loadSummary();
    if (S.folder) await loadCheckpoints(true);
  }

  actions(h('button', { class: 'k-btn k-btn--primary', text: '＋ Protect a folder…', onclick: protectFolder }));
  el.main.append(spinner('Loading checkpoints…'));
  guard(loadSummary);
  setInterval(() => { if (!document.querySelector('.k-sheet') && !document.hidden) loadSummary().catch(() => {}); }, 5000);
})();
