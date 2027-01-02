// Unit tests for the pure heat prefix helpers in docs/dashboard/heatprefix.js.
// Run: node docs/dashboard/heatprefix.test.js
// (analysis/test_dashboard_heatprefix_unit.py runs this file in CI). No DOM needed:
// the page's tables are stubbed as the page provides them.
const assert = require('assert');
globalThis.ROOT_COORD_SET = new Set(['16|A0|2']);
globalThis.HEAT_ASTRA_EXCL = { '16|A0': 3, '16|A1': 3, '16|B0': 3, '16|B1': 3 };
globalThis.HEAT_ROOT_COORD = { '16|A0': [2] };
globalThis.T13_NODES_BY_DEPTH = { A0: [8, 0, 0, 0, 0], A1: [8, 0, 0, 0, 0],
  B0: [8, 0, 0, 0, 0], B1: [8, 0, 0, 0, 0] };
const hp = require('./heatprefix.js');

let t = 0;
function eq(actual, want, label) {
  t++;
  assert.strictEqual(actual, want, label);
}

eq(hp.rootCoordClosed(16, 2, 'A0'), true, 'a listed coordinate is closed');
eq(hp.rootCoordClosed(16, 3, 'A0'), false, 'an unlisted depth is open');
eq(hp.rootCoordClosed(15, 2, 'A0'), false, 'another half-degree is open');

eq(hp.proposedKeep(16).keep, 0.75, 'one closed quadrant in four keeps three quarters');
eq(hp.proposedKeep(16).closed, 1, 'one closed coordinate is counted');
eq(hp.proposedKeep(15).keep, 1, 'no caps keeps everything');
eq(hp.proposedKeep(15).closed, 0, 'no caps closes nothing');

t++;
assert.deepStrictEqual(hp.proposedRange(16, [100, 200]), [75, 150], 'a range keeps its three quarters');

eq(hp.actionTip(null), 'Normal — no unusual action', 'no event is normal');
eq(hp.actionTip(undefined), 'Normal — no unusual action', 'a missing event is normal');
eq(hp.actionTip({ action: 'steal' }), 'steal', 'a bare action names itself');
eq(hp.actionTip({ action: 'split', case: 'A', t: 12, delta: 1, L: 3, ts: '2026-01-01T12:34:56.789Z' }),
  'split · A12 d1 L3 · at 12:34:56.789 UTC', 'a full event names its cell and time');
eq(hp.actionTip({ action: 'claim', ts: 'not a date' }), 'claim', 'a bad timestamp adds no age');

eq(hp.heatFeedMode(null), 'proof', 'no feed is proof');
eq(hp.heatFeedMode({}), 'proof', 'no mode is proof');
eq(hp.heatFeedMode({ run_mode: 'production' }), 'proof', 'production is proof');
eq(hp.heatFeedMode({ run_mode: 'PROOF' }), 'proof', 'the mode reads case-blind');
eq(hp.heatFeedMode({ run_mode: 'test' }), 'test', 'test is test');
eq(hp.heatFeedMode({ run_mode: 'speculative' }), 'test', 'anything else is test');

const row = { cells: { A0: 'xdp', B1: 'f' } };
eq(hp.testCellState(row, 2, 'A0'), 'excluded', 'an unknown mark is excluded');
eq(hp.testCellState(row, 3, 'A0'), 'done', 'd is done');
eq(hp.testCellState(row, 4, 'A0'), 'pending', 'p is pending');
eq(hp.testCellState(row, 2, 'B1'), 'failed', 'f is failed');
eq(hp.testCellState(null, 2, 'A0'), 'excluded', 'no row is excluded');
eq(hp.testCellState(row, 2, 'A1'), 'excluded', 'a missing quadrant is excluded');

console.log(`all ${t} heatprefix unit checks passed`);
