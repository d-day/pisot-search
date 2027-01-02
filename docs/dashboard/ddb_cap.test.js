// Unit tests for the pure helpers in docs/dashboard/ddb_cap.js. Run: node docs/dashboard/ddb_cap.test.js
// (analysis/test_dashboard_ddb_unit.py runs this file in CI). No DOM needed.
const assert = require('assert');
const { ddbHeat, ddbTier, ddbSteps, ddbTableOf } = require('./ddb_cap.js');

let n = 0;
function eq(actual, want, label) {
  n++;
  assert.strictEqual(actual, want, label);
}
function deep(actual, want, label) {
  n++;
  assert.deepStrictEqual(actual, want, label);
}

eq(ddbHeat(25, 700), 0, 'the free 25 units read cold');
eq(ddbHeat(700, 700), 1, 'the maximum reads hot');
eq(ddbHeat(362.5, 700), 0.5, 'halfway reads half');
eq(ddbHeat(10, 700), 0, 'below free clamps to cold');
eq(ddbHeat(25, 25), 0, 'a zero-span table reads cold');

eq(ddbTier(500, 700), 'ddb-max ddb-peak', '500 units is on fire');
eq(ddbTier(700, 700), 'ddb-max ddb-peak', 'the maximum is peak when over 500');
eq(ddbTier(450, 400), 'ddb-max', 'at the maximum under 500 is max');
eq(ddbTier(400, 700), 'ddb-max', '400 units is max');
eq(ddbTier(399, 700), 'ddb-mid', '399 units is mid');
eq(ddbTier(26, 700), 'ddb-mid', 'above free is mid');
eq(ddbTier(25, 700), 'ddb-free', 'the free 25 is free');

deep(ddbSteps(100, 700, 0), { nextTarget: 200, lowerTarget: 25 }, 'up a step, down to free');
deep(ddbSteps(100, 700, 10), { nextTarget: 200, lowerTarget: null }, 'demand holds the floor at 100');
deep(ddbSteps(700, 700, 5), { nextTarget: null, lowerTarget: 100 }, 'at the maximum with demand');
deep(ddbSteps(25, 700, 0), { nextTarget: 100, lowerTarget: null }, 'at free with nothing asking');
deep(ddbSteps(150, 150, 0), { nextTarget: null, lowerTarget: 25 }, 'a capped table only lowers');

eq(ddbTableOf({ ddb: { table: 'pisot-pieces-2' } }), 'pisot-pieces-2', 'a named table wins');
eq(ddbTableOf({}), 'pisot-pieces', 'no ddb block falls back');
eq(ddbTableOf(null), 'pisot-pieces', 'no feed falls back');
eq(ddbTableOf({ ddb: { table: 5 } }), 'pisot-pieces', 'a non-string table falls back');

console.log(`all ${n} ddb unit checks passed`);
