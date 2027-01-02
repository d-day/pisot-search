// Unit tests for the heat grid renderer in docs/dashboard/heatmap.js.
// Run: node docs/dashboard/heatmap.test.js
// (analysis/test_dashboard_heatmap_unit.py runs this file in CI). The page's
// globals ($, patchHtml, the feed/certificate/legend helpers, QUAD_IDX,
// EXCL_INT, RC_INT, heatLiveTags, heatSelected, htmlWrites) are stubbed on
// globalThis as the page provides them; isSampledRun, marksFor, fmtCount and
// heatActionActive come from the real checkpoint, format and playback modules.
const assert = require('assert');

function fakeEl(id) {
  const classes = new Set();
  const self = { id, innerHTML: '', __html: undefined, textContent: '', title: '',
    style: {}, dataset: {}, _toggles: [],
    classList: { add: c => classes.add(c), remove: (...cs) => cs.forEach(c => classes.delete(c)),
      toggle: (c, on) => { self._toggles.push([c, on]); (on ?? !classes.has(c) ? classes.add(c) : classes.delete(c)); },
      contains: c => classes.has(c) },
    _classes: classes, _listeners: {},
    addEventListener(type, fn) { (this._listeners[type] ??= []).push(fn); },
    querySelector: () => null, querySelectorAll: () => [] };
  return self;
}
const els = {};
globalThis.$ = id => (els[id] ??= fakeEl(id));
const winListeners = {};
globalThis.addEventListener = (t, fn) => { winListeners[t] = fn; };
const hm = require('./heatmap.js');

let t = 0;
function eq(actual, want, label) {
  t++;
  assert.strictEqual(actual, want, label);
}
function deq(actual, want, label) {
  t++;
  assert.deepStrictEqual(actual, want, label);
}
function has(hay, needle, label) {
  t++;
  assert(hay.includes(needle), `${label}: missing ${needle} in ${String(hay).slice(0, 400)}`);
}

// The load-time listener block registers on the grid, the test boxes, the
// detail line and the window scroll, exactly as on the page.
deq(Object.keys(els.heatGrid._listeners).sort(), ['click', 'focusin', 'mousemove', 'mouseout'], 'the grid listens for click, focus, hover and leave');
deq(Object.keys(els.testBoxes._listeners).sort(), ['click', 'focusin', 'mousemove', 'mouseout'], 'the test boxes listen too');
deq(Object.keys(els.heatDetail._listeners), ['click'], 'the detail line listens for copy clicks');
eq(typeof winListeners.scroll, 'function', 'the window scroll hides the tooltip');

// Before the first render heatCtx is null, so grid gestures do nothing.
const fire = (id, type, e) => els[id]._listeners[type].forEach(fn => fn(e));
const cellTarget = (mode, tRow, L) => ({ closest: sel => sel === '.hcell'
  ? { dataset: { mode, t: String(tRow), l: String(L) } } : null });
fire('heatGrid', 'click', { target: cellTarget('proof', 10, 5) });
eq(globalThis.heatSelected, undefined, 'a click before the first render selects nothing');

// Pure labels and headers.
eq(hm.qLabel('A0'), 'Aδ0', 'quadrants read Aδ0');
eq(hm.qLabel('B1'), 'Bδ1', 'quadrants read Bδ1');
deq(hm.ALL_LS, [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15], 'the grid spans L=2..15');
deq(hm.HEAT_QUADS, ['A0', 'A1', 'B0', 'B1'], 'each cell is four quadrants');
has(hm.HEAT_HEAD_HTML, 't \\ L', 'the header names its axes');
has(hm.HEAT_HEAD_HTML, 'peak-cost band', 'the header marks the peak-cost band');
has(hm.HEAT_HEAD_HTML, 'Tasks done / total', 'the header counts tasks');
has(hm.HEAT_PROGRAM_HEAD, 'Cells done / total', 'a program box counts cells instead');
eq(hm.HEAT_PROGRAM_HEAD.includes('peak'), false, 'a program box drops the peak band');
deq(hm.ST_DONE, { st: 'done' }, 'the done state is shared');
deq(hm.ST_EXCL, { st: 'excluded' }, 'the excluded state is shared');
deq(hm.ST_PEND, { st: 'pending' }, 'the pending state is shared');
deq(hm.ST_FAIL, { st: 'failed' }, 'the failed state is shared');
deq(hm.ST_FAINT, { st: 'faint' }, 'the faint state is shared');
deq(hm.ZERO_UND, { und: 0, budget: 0 }, 'no undecided is shared');

// Writes are counted and skipped when nothing changed.
globalThis.htmlWrites = { written: 0, skipped: 0 };
const w0 = { ...globalThis.htmlWrites };
const wbox = fakeEl('wbox');
eq(hm.setHtmlIfChanged(wbox, '<b>x</b>'), true, 'a changed block is rewritten');
eq(wbox.innerHTML, '<b>x</b>', 'the rewrite lands');
eq(hm.setHtmlIfChanged(wbox, '<b>x</b>'), false, 'an unchanged block is left alone');
eq(globalThis.htmlWrites.written - w0.written, 1, 'one write is counted');
eq(globalThis.htmlWrites.skipped - w0.skipped, 1, 'one skip is counted');

// Feed cells pack to integer keys and cache per array.
const cells = [{ t: 12, L: 5, case: 'A', delta: 0, state: 'done' },
  { t: 12, L: 5, case: 'B', delta: 1, state: 'excluded' }];
const m = hm.feedCellMap(cells);
eq(m.get((12 << 8) | (5 << 2) | 0), 'done', 'case A delta 0 is quadrant 0');
eq(m.get((12 << 8) | (5 << 2) | 3), 'excluded', 'case B delta 1 is quadrant 3');
eq(hm.feedCellMap(cells), m, 'the same array maps once');
eq(hm.feedCellMap([...cells]) === m, false, 'another array maps again');

// An empty render draws the idle proof grid and picks the frontier default.
const fmt = require('./format.js');
const ck = require('./checkpoint.js');
const pb = require('./playback.js');
const patchCalls = [];
const calls = { settle: 0, ticks: 0, refreshAbout: 0, hideAbout: 0, ingest: 0 };
let eventKeyArgs = null;
Object.assign(globalThis, {
  htmlWrites: { written: 0, skipped: 0 },
  heatLiveTags: new Set(['STALE']), heatSelected: null, testAbout: new Map([['x', 1]]),
  ORA_LEGEND: [['legOra', 'GCP']], HEAT_CLUSTER: {}, HEAT_ASTRA_EXCL: {},
  QUAD_IDX: { A0: 0, A1: 1, B0: 2, B1: 3 }, EXCL_INT: new Map(), RC_INT: new Set(),
  certifiedRows: new Map(), undecidedRows: new Map(), proposedExclusions: false,
  fmtCount: fmt.fmtCount, isSampledRun: ck.isSampledRun, marksFor: ck.marksFor,
  heatActionActive: pb.heatActionActive,
  patchHtml: (el, html) => { el.innerHTML = html; patchCalls.push([el.id, html]); },
  isLive: () => true, flexLegendHtml: () => '', heatFeedMode: () => 'proof',
  mergeTestRuns: () => new Map(), testRunOf: () => null,
  ingestHeatActions: () => { calls.ingest++; },
  mergeCertificateByT: () => new Map(), eventKeyHtml: (...a) => { eventKeyArgs = a; return ''; },
  certificateState: () => 'uncertified', certTitle: () => '',
  testBoxHtml: () => '', testAboutHtml: () => '',
  refreshTestAbout: () => { calls.refreshAbout++; }, hideTestAbout: () => { calls.hideAbout++; },
  settleSlots: () => { calls.settle++; }, showTicks: () => { calls.ticks++; },
  isExpectedWitness: () => false, rootCoordClosed: () => false,
  testCellState: () => 'pending', heatActionSlotHtml: () => '',
  location: { href: 'https://x.test/' }, history: { replaceState() {} },
  innerWidth: 1280, innerHeight: 800,  // navigator stays real: no clipboard, like a bare page

});
hm.renderHeatmap(null, null, [], null);
deq([...globalThis.heatLiveTags], [], 'no feed means no live node');
eq(globalThis.heatSelected, 'proof|13|3', 'with nothing active the frontier default is t=13 L=3');
eq(globalThis.htmlWrites.written, 2, 'the grid and the test boxes are written once');
eq(globalThis.htmlWrites.skipped, 0, 'nothing is skipped the first time');
eq(calls.settle, 1, 'a redrawn grid settles its slots');
eq(calls.ticks, 1, 'a redrawn grid replays its ticks');
eq(calls.refreshAbout, 1, 'a redrawn grid refreshes the run notes');
eq(calls.ingest, 1, 'every render ingests the action feed');
eq(globalThis.testAbout.size, 0, 'with no test runs the notes are empty');
deq(els.legOra._toggles, [['off', true]], 'a quiet node dims its legend entry');
has(els.heatGrid.innerHTML, 'heat-row', 'the grid draws rows');
has(els.heatGrid.innerHTML, 'hcell', 'the grid draws cells');
has(els.heatGrid.innerHTML, 'hquad pending', 'an empty grid pends');
has(els.heatGrid.innerHTML, 'hquad expected', 't=17 L=2 Aδ1 waits for its witness');
has(els.heatGrid.innerHTML, 'expected β here', 't=17 says so');
has(els.heatDetail.innerHTML, 't=13 (d=29) · L=3', 'the detail names the selected cell');
has(els.heatDetail.innerHTML, 'Aδ0', 'the detail names the quadrants');
has(els.heatDetail.innerHTML, '⧉ A_13_d1_L3', 'the detail offers the cell id');
eq(eventKeyArgs[1], 'since start', 'with no watcher the counts run since start');

// The same feeds twice leave the blocks alone.
hm.renderHeatmap(null, null, [], null);
eq(globalThis.htmlWrites.written, 2, 'a steady grid writes nothing more');
eq(globalThis.htmlWrites.skipped, 2, 'a steady grid skips both blocks');

// A live feed lights its cells; the exclusion tables resolve at call time.
globalThis.EXCL_INT = new Map([[(12 << 2) | 0, 6]]);
globalThis.RC_INT = new Set([(12 << 8) | (4 << 2) | 1]);
globalThis.proposedExclusions = false;
globalThis.HEAT_CLUSTER = { GCP: { name: 'GCP', cls: 'active-gcp', color: '#38bdf8' },
  'AWS-E1': { name: 'AWS-E1', cls: 'active-aws1', color: '#fbbf24' } };
globalThis.HEAT_ASTRA_EXCL = { '12|A0': 6 };
const NOW = 1800000000000;
const gcp = { run_mode: 'proof', updated_ms: NOW,
  coverage_cells: [{ t: 12, L: 5, case: 'A', delta: 0, state: 'done' }],
  active_tasks: [{ t: 12, L: 6, case: 'A', delta: 0, pct: 50, nodes: 2, done: 3, total: 8,
    surv: 10, dead_pisots: 1, valid_pisots: 0, svcTag: 'GCP', label: 'A12 d0 L6' }],
  action_feed: { since_ts: NOW / 1000 - 60, recent: [] }, valid_cells: [] };
hm.renderHeatmap(gcp, null, [], null);
deq([...globalThis.heatLiveTags], ['GCP'], 'the live feed tags the grid');
has(els.heatGrid.innerHTML, 'hquad done', 'a covered cell shows done');
has(els.heatGrid.innerHTML, 'active-gcp', 'a working cell takes its node color');
has(els.heatGrid.innerHTML, 'data-rc="1"', 'a reviewed cell carries its outline');
eq(eventKeyArgs[1] === 'since start', false, 'a watcher timestamps the counting window');
has(eventKeyArgs[1], 'since ', 'the window still says since');

// Clicking a cell selects it, deep-links it and details it.
let replaced = '';
globalThis.history = { replaceState: (a, b, u) => { replaced = String(u); } };
fire('heatGrid', 'click', { target: cellTarget('proof', 12, 7) });
eq(globalThis.heatSelected, 'proof|12|7', 'the click selects its cell');
has(replaced, 't=12', 'the click deep-links t');
has(replaced, 'L=7', 'the click deep-links L');
has(els.heatDetail.innerHTML, 'excluded ✕', 'past its cap a cell is excluded');
has(els.heatDetail.innerHTML, 'cap from L=6', 'the exclusion names its cap');
eq(els.heatTooltip.style.opacity, 0, 'the click hides the tooltip');
fire('heatGrid', 'click', { target: cellTarget('proof', 12, 6) });
has(els.heatDetail.innerHTML, 'active GCP · 50%', 'a working cell details its node and share');
has(els.heatDetail.innerHTML, '3/8 subtasks', 'a working cell details its subtasks');

// With proposed exclusions on, a reviewed cell excludes instead of outlining.
globalThis.proposedExclusions = true;
hm.renderHeatmap(gcp, null, [], null);
fire('heatGrid', 'click', { target: cellTarget('proof', 12, 4) });
has(els.heatDetail.innerHTML, 'excluded ✕', 'a reviewed cell excludes under proposals');
has(els.heatDetail.innerHTML, '(branch cap)', 'without an ASTRA cap it says so');

// Hovering a cell tooltips its quadrants; leaving hides it.
fire('heatGrid', 'mousemove', { target: cellTarget('proof', 12, 6), clientX: 100, clientY: 100 });
has(els.heatTooltip.innerHTML, 't=12 (d=27) · L=6', 'the tooltip names its cell');
has(els.heatTooltip.innerHTML, 'Aδ0', 'the tooltip names the quadrants');
has(els.heatTooltip.innerHTML, 'active GCP · 50%', 'the tooltip carries the working state');
eq(els.heatTooltip.style.opacity, 1, 'the tooltip shows on hover');
eq(els.heatTooltip.style.left, '116px', 'the tooltip sits right of the cursor');
fire('heatGrid', 'mouseout', { target: cellTarget('proof', 12, 6), relatedTarget: null });
eq(els.heatTooltip.style.opacity, 0, 'leaving the cell hides the tooltip');
const selBefore = globalThis.heatSelected;
fire('heatGrid', 'focusin', { target: cellTarget('proof', 14, 9) });
has(els.heatDetail.innerHTML, 't=14 (d=31) · L=9', 'focusing a cell details it');
eq(globalThis.heatSelected, selBefore, 'focusing alone selects nothing');

// The copy button copies the cell id; scrolling hides the tooltip.
const btn = { dataset: { copy: 'A_12_d0_L6' }, textContent: '' };
fire('heatDetail', 'click', { target: { closest: sel => sel === '.copy-cell' ? btn : null } });
eq(btn.textContent, '✓ A_12_d0_L6', 'the copy button confirms the cell id');
els.heatTooltip.style.opacity = 1;
const hid = calls.hideAbout;
winListeners.scroll();
eq(els.heatTooltip.style.opacity, 0, 'scrolling hides the tooltip');
eq(calls.hideAbout, hid + 1, 'scrolling hides the run notes');

console.log(`all ${t} heatmap unit checks passed`);
