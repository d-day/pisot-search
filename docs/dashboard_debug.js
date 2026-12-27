// Dashboard layout-jump log. Loaded by docs/dashboard.html on every visit.
//
// Why it exists: on an iPad in Safari the page was seen to scroll by about a screen with no touch. No desktop run
// reproduced it (analysis notes in the pull request that added this file), so this records what the iPad itself sees.
// It is a temporary diagnostic: on by default so that nobody has to type an address, to be removed or switched off
// once the cause is found.
//
// What it does: a small pill sits at the bottom right. Tap it for the log. It records
//   SCROLL    one line per run of scrolling (events less than a quarter of a second apart): from and to, how many
//             events, the biggest step in one frame, whether a finger was down (touching), had just lifted (after
//             touch: momentum) or nothing had touched the page for 3 s (UNPROMPTED), and what the page did inside it:
//             redraws (how many, how long), slow frames, jerks;
//   JERK      inside a run, a frame whose movement suddenly changed (reversed, or three times the one before) while
//             nothing touched the page: the last steps in pixels per frame, and how long ago the page last redrew;
//   JANK      a frame during a scroll that took over 60 ms, and whether a redraw ran in it;
//   RENDER    a redraw of the page that took 30 ms or more;
//   BLOCK     every section whose height changes, how much, and whether it lies above, across or below the
//             top of the screen (a block above the screen that changes height moves everything under it);
//   DOC       the whole page's height changes;
//   PAGE      hidden, shown, frozen, resumed, and restored from the back/forward cache;
//   VIEWPORT  window and visual viewport size changes (the iPad's toolbar, rotation, zoom);
//   STALL     the page's timers stopping for more than 2 s (Safari suspending the tab);
//   ERROR     script errors;
//   LOAD      each time the page starts, with its number and how it was reached (a reload shows as reload),
//             so a Safari reload or a tab restored after memory pressure shows up in the log.
// The log is kept on the device (localStorage) so a reload does not lose it. Nothing is sent anywhere.
//
// Always on, until it is removed from the page: there is no Off button and no address that switches it off.
// (An earlier version had both; a stale Off remembered by a device is cleared when the page opens.)
//
//   PisotDebug.mount(opts) -> {log, stop, jumps} or null when the page has no DOM to watch
//   opts (all optional; the page passes getLastRender, hookRender and getHold): win, doc, storage, now, getLastRender,
//   getHold(): the page's scroll hold counters {deferred}; each SCROLL line says how many redraws it held back (held N)
//   and each LOAD line says whether the page has the hold at all (scroll hold on / missing),
//   hookRender(wrap): called once with a function that wraps the page's render(), so redraws can be timed
//   PisotDebug.wanted(search, storage), makeLog(now, entries), format(entry): exported for the test.
//
// It never throws into the page, writes nothing into the page's own layout (the panel is position: fixed) and
// reads no layout of its own except inside ResizeObserver callbacks, which run after layout.
(function (root) {
'use strict';

const KEY_OFF = 'pisotDebugOff', KEY_LOG = 'pisotDebugLog', KEY_LOADS = 'pisotDebugLoads';
const MAX_ENTRIES = 300;
const MERGE_MS = 300;       // viewport events closer together than this make one line
const RUN_QUIET_MS = 250;   // scroll events closer together than this are one run of scrolling
const JANK_MS = 60;         // a frame this slow, during a scroll, is a JANK line
const RENDER_LOG_MS = 30;   // a redraw this slow is a RENDER line
const STEPS_KEPT = 8;       // pixels per frame shown in a JERK line
const QUIET_MS = 3000;      // no input for this long: a scroll was not asked for (iOS momentum is shorter)
const STALL_MS = 2000;      // timers late by more than this: the page was suspended or throttled
const SHOW_LINES = 80;
const BLOCKS = 'header, section, footer, #heatGrid, #testBoxes, #actList';

const pad = (n, w = 2) => String(n).padStart(w, '0');
function clock(t) {
  const d = new Date(t);
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}.${pad(d.getMilliseconds(), 3)}`;
}
const signed = n => (n > 0 ? '+' : n < 0 ? '−' : '±') + Math.abs(n);
const secs = ms => (ms / 1000).toFixed(1) + 's';

// Is the log wanted? Always. It forgets an Off that an earlier version saved on this device, and ignores ?debug=0.
function wanted(search, storage) {
  try { storage.removeItem(KEY_OFF); } catch (e) { /* no storage */ }
  return true;
}

// One line of the log.
function format(e) {
  const at = clock(e.t) + ' ';
  const more = e.n > 1 ? ` ×${e.n}` : '';
  switch (e.kind) {
    case 'scroll': {
      const how = e.touching ? 'touching'
        : e.unprompted ? 'UNPROMPTED'
        : `after touch ${secs(e.ago)}`;
      const dy = e.to - e.from;
      return `${at}SCROLL y ${e.from}→${e.to} (${signed(dy)}) · ${e.events} events in ${e.dur} ms · peak ${e.peak} px/frame · ${how}` +
        ` · redraws ${e.renders}${e.renders ? ` (${e.renderMs} ms)` : ''}${e.held == null ? '' : ` · held ${e.held}`} · jank ${e.jank} · jerks ${e.jerks} · h=${e.h} vh=${e.vh}`;
    }
    case 'jerk':
      return `${at}JERK y=${e.y} steps [${e.steps.map(signed).join(' ')}] px/frame · ${e.dt} ms since the last frame` +
        ` · redraw ${e.redraw == null ? '?' : e.redraw + ' ms ago'}`;
    case 'jank': return `${at}JANK frame took ${e.gap} ms during a scroll · ${e.redraw ? 'a redraw ran in it' : 'no redraw in it'}`;
    case 'render': return `${at}RENDER took ${e.ms} ms${e.scrolling ? ' (during a scroll)' : ''}`;
    case 'block':
      return `${at}BLOCK ${e.label} ${e.from}→${e.to}px (${signed(e.to - e.from)}) · ${e.where} the top of the screen`;
    case 'doc': return `${at}DOC height ${e.from}→${e.to} (${signed(e.to - e.from)})`;
    case 'page': return `${at}PAGE ${e.what}`;
    case 'viewport': return `${at}VIEWPORT ${e.what}${more}`;
    case 'touch': return `${at}TOUCH ${e.what} y=${e.y}`;
    case 'stall': return `${at}STALL timers paused ${secs(e.gap)} (page suspended or throttled)`;
    case 'error': return `${at}ERROR ${e.msg}`;
    case 'load':
      return `${at}LOAD #${e.n} nav=${e.nav || '?'} ${e.vis} ${e.w}x${e.h}@${e.dpr} · scroll hold ${e.hold || 'missing'}` +
        (e.gap == null ? '' : ` · ${secs(e.gap)} after the last line of the previous load`) + (e.ua ? `\n    ${e.ua}` : '');
    default: return `${at}${e.kind}`;
  }
}

// The entries, newest last. Viewport lines that follow each other closely are one line with a count.
function makeLog(now, entries) {
  const log = { entries: entries || [], onChange: null };
  log.add = (kind, f) => {
    const t = now(), list = log.entries, last = list[list.length - 1];
    let entry;
    if (kind === 'viewport' && last && last.kind === kind && t - last.t2 < MERGE_MS) {
      Object.assign(last, f, { t2: t, n: last.n + 1 });
      entry = last;
    } else {
      entry = Object.assign({ t, t2: t, kind, n: 1 }, f);
      list.push(entry);
      while (list.length > MAX_ENTRIES) list.shift();
    }
    if (log.onChange) log.onChange(entry);
    return entry;
  };
  log.text = () => log.entries.map(format).join('\n');
  log.jumps = () => log.entries.filter(e => e.kind === 'scroll' && e.unprompted).length;
  log.jerks = () => log.entries.filter(e => e.kind === 'jerk').length;
  return log;
}

function mount(opts) {
  opts = opts || {};
  try {
    const win = opts.win || root, doc = opts.doc || (win && win.document);
    if (!win || !doc || !doc.body || !doc.documentElement || typeof win.addEventListener !== 'function' ||
        typeof doc.createElement !== 'function') return null;
    const now = opts.now || Date.now;
    let storage = opts.storage;
    if (storage === undefined) { try { storage = win.localStorage; } catch (e) { storage = null; } }
    const st = storage || { getItem: () => null, setItem() {}, removeItem() {} };
    if (!wanted(win.location ? win.location.search : '', st)) return null;
    return start(win, doc, now, st, opts.getLastRender, opts.hookRender, opts.getHold);
  } catch (e) {
    return null;   // a diagnostic must never take the page down
  }
}

function start(win, doc, now, st, getLastRender, hookRender, getHold) {
  let prior = [];
  try { const p = JSON.parse(st.getItem(KEY_LOG) || '[]'); if (Array.isArray(p)) prior = p.slice(-MAX_ENTRIES); } catch (e) { /* start empty */ }
  const log = makeLog(now, prior);
  let active = true, lastInput = null, touching = false;
  const scrollY = () => (win.scrollY != null ? win.scrollY : (win.pageYOffset || 0));
  const docH = () => doc.documentElement.scrollHeight;
  const renderAgo = () => {
    const r = typeof getLastRender === 'function' ? getLastRender() : 0;
    return r ? now() - r : null;
  };
  const guard = fn => function () { if (!active) return; try { return fn.apply(this, arguments); } catch (e) { /* never into the page */ } };
  const listeners = [];
  const on = (target, type, fn, o) => {
    if (!target || typeof target.addEventListener !== 'function') return;
    const h = guard(fn);
    target.addEventListener(type, h, o);
    listeners.push([target, type, h, o]);
  };
  const inPanel = e => !!(e && e.target && typeof e.target.closest === 'function' && e.target.closest('#pisotDbg'));

  // Persist, at most once a second and when the page goes away.
  let saving = null;
  const save = () => {
    saving = null;
    try { st.setItem(KEY_LOG, JSON.stringify(log.entries.slice(-MAX_ENTRIES))); } catch (e) { /* full or private mode */ }
  };
  log.onChange = () => {
    if (!saving) saving = win.setTimeout(save, 1000);
    refreshPanel();
  };

  // The start of this load.
  let loads = 1;
  try { loads = (parseInt(st.getItem(KEY_LOADS), 10) || 0) + 1; st.setItem(KEY_LOADS, String(loads)); } catch (e) { /* no storage */ }
  let nav = '';
  try { const n = win.performance.getEntriesByType('navigation')[0]; nav = n ? n.type : ''; } catch (e) { /* old Safari */ }
  const prev = prior.length ? prior[prior.length - 1].t2 : null;
  let lastY = scrollY();

  // ---- input
  const noteInput = e => { if (!inPanel(e)) lastInput = now(); };
  for (const type of ['touchstart', 'touchmove', 'touchend', 'wheel', 'keydown', 'mousedown', 'pointerdown']) {
    on(win, type, noteInput, { passive: true, capture: true });
  }
  const yOf = e => { const t = e && e.touches && e.touches[0] || e && e.changedTouches && e.changedTouches[0]; return t ? Math.round(t.clientY) : -1; };
  on(win, 'touchstart', e => { if (inPanel(e)) return; touching = true; log.add('touch', { what: 'start', y: yOf(e) }); }, { passive: true, capture: true });
  const lifted = e => { if (inPanel(e) || !touching) return; touching = false; log.add('touch', { what: 'end', y: yOf(e) }); };
  on(win, 'touchend', lifted, { passive: true, capture: true });
  on(win, 'touchcancel', lifted, { passive: true, capture: true });

  // ---- scroll: one line per run of scrolling, with what the page did inside it
  let run = null, runTimer = null, jankRaf = 0, lastFrameAt = 0, lastRunEnd = 0;
  const renders = [];   // the page's own redraws: {t, ms}, newest last
  const redrawAgo = t => {
    const r = renders[renders.length - 1];
    if (r) return t - r.t;
    const g = typeof getLastRender === 'function' ? getLastRender() : 0;
    return g ? t - g : null;
  };
  const inBounds = y => y >= 0 && y <= docH() - win.innerHeight;   // outside is the rubber band, which is not a jerk
  const raf = typeof win.requestAnimationFrame === 'function' ? win.requestAnimationFrame.bind(win) : null;
  function startJank() {
    if (!raf || jankRaf) return;
    lastFrameAt = now();
    const frame = () => {
      if (!active) { jankRaf = 0; return; }
      const t = now(), gap = t - lastFrameAt;
      if (run && gap > JANK_MS) { run.jank++; log.add('jank', { gap: Math.round(gap), redraw: renders.some(r => r.t >= lastFrameAt) }); }
      lastFrameAt = t;
      jankRaf = run || t - lastRunEnd < 300 ? raf(frame) : 0;
    };
    jankRaf = raf(frame);
  }
  // How many redraws the page's scroll hold has held back so far (null when the page has no such hold).
  function heldNow() {
    try { const h = typeof getHold === 'function' ? getHold() : null; return h && typeof h.deferred === 'number' ? h.deferred : null; } catch (e) { return null; }
  }
  function endRun() {
    runTimer = null;
    if (!run) return;
    const r = run;
    run = null;
    lastRunEnd = now();
    log.add('scroll', { t: r.last, from: r.from, to: r.to, events: r.n, dur: r.last - r.t0, peak: r.peak, h: docH(), vh: win.innerHeight,
      touching: r.touching, ago: r.ago, unprompted: r.unprompted, renders: r.renders, renderMs: Math.round(r.renderMs),
      jank: r.jank, jerks: r.jerks, held: r.held0 == null ? null : heldNow() - r.held0 });
  }
  on(win, 'scroll', () => {
    const y = scrollY(), t = now();
    if (y === lastY) return;
    const ago = lastInput == null ? null : t - lastInput;
    const prompted = touching || (ago != null && ago <= QUIET_MS);
    if (!run) {
      run = { from: lastY, to: y, t0: t, last: t, n: 0, peak: 0, touching: false, ago, unprompted: false,
        renders: 0, renderMs: 0, jank: 0, jerks: 0, steps: [], held0: heldNow() };
      startJank();
    }
    const step = y - lastY;
    // A frame whose movement suddenly changed, while nothing touched the page and not at the page's ends.
    if (run.n >= 4 && !touching && t - run.last <= 50 && inBounds(y) && inBounds(lastY)) {
      const prev = run.steps[run.steps.length - 1];
      const flip = prev * step < 0 && Math.abs(step) >= 6 && Math.abs(prev) >= 6;
      const jump = Math.abs(step) >= Math.max(12, 3 * Math.abs(prev));
      if (flip || jump) {
        run.jerks++;
        log.add('jerk', { y, steps: run.steps.slice(-(STEPS_KEPT - 1)).concat(step), dt: t - run.last, redraw: redrawAgo(t) });
      }
    }
    run.steps.push(step);
    if (run.steps.length > 64) run.steps.shift();
    run.n++; run.to = y; run.last = t; run.peak = Math.max(run.peak, Math.abs(step));
    run.touching = run.touching || touching;
    run.unprompted = run.unprompted || !prompted;
    lastY = y;
    win.clearTimeout(runTimer);
    runTimer = win.setTimeout(endRun, RUN_QUIET_MS);
  }, { passive: true });

  // The page's own redraws, timed: how often and how long, and whether one ran during a scroll.
  if (typeof hookRender === 'function') {
    hookRender(fn => function () {
      const perf = win.performance && typeof win.performance.now === 'function' ? win.performance : null;
      const t0 = perf ? perf.now() : now();
      try { return fn.apply(this, arguments); } finally {
        try {
          const ms = (perf ? perf.now() : now()) - t0;
          renders.push({ t: now(), ms });
          if (renders.length > 20) renders.shift();
          if (run) { run.renders++; run.renderMs += ms; }
          if (active && ms >= RENDER_LOG_MS) log.add('render', { ms: Math.round(ms), scrolling: !!run });
        } catch (e) { /* never into the page */ }
      }
    });
  }

  // ---- sizes
  let ro = null;
  if (typeof win.ResizeObserver === 'function') {
    const sizes = new Map();
    const label = el => el.id ? '#' + el.id : el.tagName.toLowerCase() + (el.classList && el.classList[0] ? '.' + el.classList[0] : '');
    ro = new win.ResizeObserver(list => {
      if (!active) return;
      try {
        for (const en of list) {
          const el = en.target, r = el.getBoundingClientRect(), h = Math.round(r.height);
          const had = sizes.has(el), was = sizes.get(el);
          sizes.set(el, h);
          if (!had || Math.abs(h - was) < 1) continue;   // the first report is the starting size
          if (el === doc.documentElement) { log.add('doc', { from: was, to: h }); continue; }
          log.add('block', { label: label(el), from: was, to: h,
            where: r.bottom <= 0 ? 'above' : r.top < 0 ? 'across' : 'below' });
        }
      } catch (e) { /* never into the page */ }
    });
    try { ro.observe(doc.documentElement); doc.querySelectorAll(BLOCKS).forEach(el => ro.observe(el)); } catch (e) { /* keep what is watched */ }
  }

  // ---- the page's life
  on(doc, 'visibilitychange', () => { if (doc.visibilityState === 'hidden') endRun(); log.add('page', { what: 'visibilitychange → ' + doc.visibilityState }); });
  on(doc, 'freeze', () => log.add('page', { what: 'frozen by the browser' }));
  on(doc, 'resume', () => log.add('page', { what: 'resumed' }));
  on(win, 'pageshow', e => log.add('page', { what: 'pageshow persisted=' + !!(e && e.persisted) }));
  on(win, 'pagehide', e => { endRun(); log.add('page', { what: 'pagehide persisted=' + !!(e && e.persisted) }); save(); });
  on(win, 'error', e => log.add('error', { msg: String((e && e.message) || 'script error').slice(0, 160) }));
  on(win, 'unhandledrejection', e => log.add('error', { msg: 'unhandled rejection: ' + String((e && e.reason && e.reason.message) || (e && e.reason) || '').slice(0, 140) }));

  // ---- viewport
  const vv = win.visualViewport;
  const vvText = what => `${what} inner ${win.innerWidth}x${win.innerHeight}` +
    (vv ? ` · visual ${Math.round(vv.width)}x${Math.round(vv.height)} top=${Math.round(vv.offsetTop)} scale=${(+vv.scale).toFixed(2)}` : '');
  on(win, 'resize', () => log.add('viewport', { what: vvText('resize') }));
  on(win, 'orientationchange', () => log.add('viewport', { what: vvText('orientationchange') }));
  if (vv) on(vv, 'resize', () => log.add('viewport', { what: vvText('visualViewport resize') }));

  // ---- stalls
  let tickAt = now();
  const timer = win.setInterval(guard(() => {
    const t = now(), gap = t - tickAt;
    tickAt = t;
    if (gap > STALL_MS + 500) log.add('stall', { gap });
  }), 500);

  // ---- the panel: a pill, and the log under it
  const panel = doc.createElement('div');
  panel.id = 'pisotDbg';
  panel.style.cssText = 'position:fixed;right:8px;bottom:calc(8px + env(safe-area-inset-bottom,0px));z-index:60;' +
    'font:11px ui-monospace,Menlo,Consolas,monospace;color:#c4d2ee;text-align:left;contain:layout style;' +
    'max-width:calc(100vw - 16px);';
  const pill = doc.createElement('button');
  pill.type = 'button';
  pill.style.cssText = 'display:block;margin-left:auto;background:#0d1428;color:#c4d2ee;border:1px solid #2a3a66;' +
    'border-radius:14px;padding:5px 10px;font:inherit;opacity:.85;touch-action:manipulation';
  const body = doc.createElement('div');
  body.style.cssText = 'display:none;margin-top:6px;background:#0d1428;border:1px solid #2a3a66;border-radius:10px;' +
    'padding:8px;width:min(560px,calc(100vw - 32px));box-shadow:0 12px 32px rgba(0,0,0,.55)';
  const bar = doc.createElement('div');
  bar.style.cssText = 'display:flex;gap:6px;margin-bottom:6px';
  const lines = doc.createElement('div');
  lines.style.cssText = 'max-height:40vh;overflow:auto;overscroll-behavior:contain;-webkit-overflow-scrolling:touch;' +
    'white-space:pre-wrap;word-break:break-word;line-height:1.45';
  const button = (text, fn) => {
    const b = doc.createElement('button');
    b.type = 'button';
    b.textContent = text;
    b.style.cssText = 'background:#16203a;color:#c4d2ee;border:1px solid #2a3a66;border-radius:8px;padding:6px 12px;font:inherit;touch-action:manipulation';
    b.addEventListener('click', guard(fn));
    return b;
  };
  let open = false, shown = '';
  const copyBtn = button('Copy', () => {
    const text = log.text();
    const fallback = () => {
      const ta = doc.createElement('textarea');
      ta.readOnly = true; ta.value = text; ta.rows = 12;
      ta.style.cssText = 'width:100%;background:#050914;color:#c4d2ee;font:inherit';
      lines.textContent = ''; lines.appendChild(ta); shown = '';
      if (typeof ta.select === 'function') ta.select();
    };
    const done = ok => { if (!ok) return fallback(); copyBtn.textContent = 'Copied'; win.setTimeout(() => { copyBtn.textContent = 'Copy'; }, 1500); };
    try { win.navigator.clipboard.writeText(text).then(() => done(true), () => done(false)); } catch (e) { done(false); }
  });
  const clearBtn = button('Clear', () => { log.entries.length = 0; shown = ''; save(); refreshPanel(); });
  const closeBtn = button('Close', () => setOpen(false));
  for (const b of [copyBtn, clearBtn, closeBtn]) bar.appendChild(b);
  body.appendChild(bar); body.appendChild(lines);
  panel.appendChild(pill); panel.appendChild(body);

  function setOpen(v) {
    open = v;
    body.style.display = v ? 'block' : 'none';
    refreshPanel(true);
  }
  pill.addEventListener('click', guard(() => setOpen(!open)));
  let refreshing = null;
  function refreshPanel(now_) {
    if (!active) return;
    if (now_ === true) return paint();
    if (!refreshing) refreshing = win.setTimeout(paint, 500);
  }
  function paint() {
    refreshing = null;
    if (!active) return;
    const j = log.jumps();
    const k = log.jerks();
    pill.textContent = `🐞 ${j} unprompted · ${k} jerks · ${log.entries.length} lines`;
    pill.style.borderColor = j || k ? '#fbbf24' : '#2a3a66';
    if (!open) return;
    const text = log.entries.slice(-SHOW_LINES).map(format).join('\n');
    if (text === shown) return;
    shown = text;
    const atEnd = lines.scrollTop + lines.clientHeight >= lines.scrollHeight - 24;
    lines.textContent = '';
    for (const e of log.entries.slice(-SHOW_LINES)) {
      const d = doc.createElement('div');
      d.textContent = format(e);
      if ((e.kind === 'scroll' && e.unprompted) || e.kind === 'jerk') d.style.color = '#fbbf24';
      else if (e.kind === 'error' || e.kind === 'stall' || e.kind === 'jank') d.style.color = '#fb7185';
      lines.appendChild(d);
    }
    if (atEnd) lines.scrollTop = lines.scrollHeight;
  }
  doc.body.appendChild(panel);
  log.add('load', { n: loads, nav, hold: heldNow() == null ? 'missing' : 'on', vis: doc.visibilityState, w: win.innerWidth, h: win.innerHeight, dpr: win.devicePixelRatio,
    gap: prev == null ? null : now() - prev, ua: (win.navigator && win.navigator.userAgent) || '' });
  paint();

  function stop() {
    endRun();
    active = false;
    save();
    if (ro) { try { ro.disconnect(); } catch (e) { /* gone */ } }
    win.clearInterval(timer);
    for (const [target, type, h, o] of listeners) { try { target.removeEventListener(type, h, o); } catch (e) { /* gone */ } }
    if (panel.parentNode) panel.parentNode.removeChild(panel);
  }
  return { log, stop, jumps: log.jumps, panel };
}

const api = { mount, wanted, makeLog, format, KEY_OFF, KEY_LOG, QUIET_MS, MAX_ENTRIES };
if (typeof module !== 'undefined' && module.exports) module.exports = api;
else root.PisotDebug = api;
})(typeof window !== 'undefined' ? window : globalThis);
