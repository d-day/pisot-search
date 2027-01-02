// Unit tests for the pure helpers in docs/dashboard/jobs_timeline.js. Run: node docs/dashboard/jobs_timeline.test.js
// (analysis/test_dashboard_jobs_unit.py runs this file in CI). No DOM needed.
const assert = require('assert');
const { jobWhen, jobAge, jobList, jobScope } = require('./jobs_timeline.js');

const NOW = 1_800_000_000_000;
let n = 0;
function eq(actual, want, label) {
  n++;
  assert.strictEqual(actual, want, label);
}
function deep(actual, want, label) {
  n++;
  assert.deepStrictEqual(actual, want, label);
}

eq(jobWhen(0), '', 'zero timestamp renders nothing');
eq(jobWhen(null), '', 'missing timestamp renders nothing');
eq(jobWhen(1800000000), 'Jan 15 08:00 UTC', 'known UTC date');
eq(jobWhen(1798450584), 'Dec 28 09:36 UTC', 'known UTC date');
eq(jobWhen(100), 'Jan 1 00:01 UTC', 'day of month is not padded');

eq(jobAge(0, NOW), '', 'zero timestamp has no age');
eq(jobAge(null, NOW), '', 'missing timestamp has no age');
eq(jobAge(NOW / 1000, NOW), '0s', 'now is 0s');
eq(jobAge(NOW / 1000 - 45, NOW), '45s', 'seconds under 90');
eq(jobAge(NOW / 1000 - 89, NOW), '89s', '89 seconds stays seconds');
eq(jobAge(NOW / 1000 - 90, NOW), '2m', '90 seconds rounds to 2m');
eq(jobAge(NOW / 1000 - 3600, NOW), '1h', 'an hour');
eq(jobAge(NOW / 1000 - 86399, NOW), '24h', 'just under a day stays hours');
eq(jobAge(NOW / 1000 - 86400, NOW), '1d', 'a day');
eq(jobAge(NOW / 1000 + 100, NOW), '0s', 'future timestamps clamp to 0s');

deep(jobList(['a', '', null, 2, 'b']), ['a', 'b'], 'keeps non-empty strings only');
deep(jobList('x'), [], 'a bare string is not a list');
deep(jobList(null), [], 'missing list is empty');
deep(jobList(undefined), [], 'undefined list is empty');

eq(jobScope({}), '', 'no scope renders nothing');
eq(jobScope({ t_min: 14, t_max: 14 }), 't=14', 'single t');
eq(jobScope({ t_min: 14, t_max: 17 }), 't=14–17', 't range');
eq(jobScope({ cells_count: 1 }), '1 cell', 'singular cell');
eq(jobScope({ cells_count: 41 }), '41 cells', 'plural cells');
eq(jobScope({ t_min: 14, t_max: 14, cells_count: 41 }), 't=14 · 41 cells', 't and cells join');

console.log(`all ${n} jobs unit checks passed`);
