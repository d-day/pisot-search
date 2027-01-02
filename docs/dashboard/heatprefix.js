// Heat prefix helpers of docs/dashboard.html: rootCoordClosed, proposedKeep,
// proposedRange, actionTip, heatFeedMode and testCellState. The page loads this
// file before its main script block, and analysis/dashboard_page.js runs the
// same file the same way, so the two never drift. Definitions only:
// HEAT_NODE_ORDER, HEAT_SLOT_COLORS and ACTION_EMOJI stay on the page because
// their tables build from DEFAULT_ORA_LIST, HEAT_CLUSTER and ACTION_DEFS, which
// the page defines after this file loads; ROOT_COORD_SET, HEAT_ASTRA_EXCL,
// HEAT_ROOT_COORD and T13_NODES_BY_DEPTH resolve when the helpers run, after
// every script has loaded.
const rootCoordClosed = (t, L, q) => ROOT_COORD_SET.has(`${t}|${q}|${L}`);
function proposedKeep(t) {
  let all = 0, kept = 0, closed = 0;
  for (const q of ['A0', 'A1', 'B0', 'B1']) {
    const cap = HEAT_ASTRA_EXCL[`${t}|${q}`];
    closed += (HEAT_ROOT_COORD[`${t}|${q}`] || []).length;
    for (let d = 0; d < 5 && cap - 1 - d >= 2; d++) {
      const w = T13_NODES_BY_DEPTH[q][d];
      all += w;
      if (!rootCoordClosed(t, cap - 1 - d, q)) kept += w;
    }
  }
  return { keep: all ? kept / all : 1, closed };
}
function proposedRange(t, nodes) {
  const k = proposedKeep(t).keep;
  return [nodes[0] * k, nodes[1] * k];
}
function actionTip(ev) {
  if (!ev) return 'Normal — no unusual action';
  const task = ev.case != null && ev.L != null ? ` · ${ev.case}${ev.t} d${ev.delta} L${ev.L}` : '';
  const ts = Date.parse(ev.ts || '');
  const age = Number.isFinite(ts) ? ` · at ${new Date(ts).toISOString().slice(11, 23)} UTC` : '';
  return `${ev.action}${task}${age}`;
}
function heatFeedMode(data) {
  const mode = String((data && data.run_mode) || 'proof').toLowerCase();
  return mode === 'proof' || mode === 'production' ? 'proof' : 'test';
}
function testCellState(row, L, q) {
  const c = ((row && row.cells[q]) || '')[L - 2];
  return c === 'd' ? 'done' : c === 'f' ? 'failed' : c === 'p' ? 'pending' : 'excluded';
}
// Node unit tests (heatprefix.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { rootCoordClosed, proposedKeep, proposedRange, actionTip, heatFeedMode, testCellState };
}
