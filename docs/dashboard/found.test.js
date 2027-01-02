// Unit tests for the pure checks in docs/dashboard/found.js. Run: node docs/dashboard/found.test.js
// (analysis/test_dashboard_found_unit.py runs this file in CI). No DOM needed.
const assert = require('assert');
const { isExpectedWitness, foundState } = require('./found.js');

const EXP = { case: 'A', t: 17, delta: 1, L: 1, degree: 38, beta: 3.001386942833 };
let n = 0;
function eq(actual, want, label) {
  n++;
  assert.strictEqual(actual, want, label);
}

eq(isExpectedWitness(EXP), true, 'the degree-38 witness matches');
eq(isExpectedWitness(null), false, 'no cell matches nothing');
eq(isExpectedWitness({ case: 'B', t: 17, delta: 1, L: 1 }), false, 'the wrong case fails');
eq(isExpectedWitness({ ...EXP, t: 16 }), false, 'the wrong t fails');
eq(isExpectedWitness({ ...EXP, beta: 3.5 }), false, 'a far beta fails');
eq(isExpectedWitness({ ...EXP, beta: 3.001387 }), true, 'a beta within 1e-6 passes');
eq(isExpectedWitness({ case: 'A', t: 17, delta: 1, L: 1 }), true, 'missing degree and beta pass');

eq(foundState([{ valid_cells: [EXP] }], 1), 'expected', 'one valid expected cell');
eq(foundState([{ valid_cells: [EXP] }], 0), 'none', 'zero valid is none');
eq(foundState([{}], 1), 'unexpected', 'an unshaped cell is unexpected');
eq(foundState([{ valid_cells: [{ case: 'B', t: 13, delta: 1, L: 3, degree: 29 }] }], 1), 'unexpected', 'a B cell is unexpected');
eq(foundState([{ valid_cells: [{ ...EXP, beta: 3.5 }] }], 1), 'unexpected', 'a far beta is unexpected');
eq(foundState([{ valid_cells: [EXP, { case: 'B', t: 17, delta: 1, L: 2, degree: 38 }] }], 2), 'unexpected', 'two cells are unexpected');

console.log(`all ${n} found unit checks passed`);
