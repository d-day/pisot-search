// Unit tests for docs/dashboard/format.js. Run: node docs/dashboard/format.test.js
// (analysis/test_dashboard_format_unit.py runs this file in CI). No DOM needed.
const assert = require('assert');
const { fmtCheckpointPct, classifyCheckpoint, fmtNodes, fmtCount, fmtShort, exact, fmtDur } = require('./format.js');

let n = 0;
function eq(actual, want, label) {
  n++;
  assert.strictEqual(actual, want, label);
}

eq(fmtNodes(0), '0', 'zero nodes');
eq(fmtNodes(999), '999', 'under a thousand');
eq(fmtNodes(1000), '1K', 'a thousand');
eq(fmtNodes(1400), '1K', 'rounds down to K');
eq(fmtNodes(1e6), '1.0M', 'a million keeps one decimal');
eq(fmtNodes(2.5e6), '2.5M', 'millions');
eq(fmtNodes(1e9), '1.00B', 'a billion keeps two decimals');
eq(fmtNodes(1e12), '1.00T', 'a trillion');
eq(fmtNodes(null), '0', 'missing reads zero');

eq(fmtCount(22), '22', 'tens pass through');
eq(fmtCount(999), '999', 'just under a thousand');
eq(fmtCount(1000), '1K', 'a thousand');
eq(fmtCount(1099), '1.1K', 'one decimal under ten thousand');
eq(fmtCount(100000), '100K', 'hundreds of K');
eq(fmtCount(612408), '612K', 'rounds to K');
eq(fmtCount(999999), '1M', 'rounds up across units');
eq(fmtCount(1000000), '1M', 'a million');
eq(fmtCount(4208119), '4.2M', 'one decimal in millions');

eq(fmtShort(0), '0', 'zero');
eq(fmtShort(1000), '1k', 'a thousand');
eq(fmtShort(1234), '1.23k', 'two decimals, rounded down');
eq(fmtShort(12345), '12.3k', 'one decimal');
eq(fmtShort(99999), '99.9k', 'rounds down, never up');
eq(fmtShort(200956), '200k', 'no decimals past a hundred k');
eq(fmtShort(1000000), '1M', 'a million');
eq(fmtShort(44770100), '44.7M', 'tens of millions');
eq(fmtShort(2500000000), '2.5B', 'billions');
eq(fmtShort(-15300), '-15.3k', 'negatives keep their sign');

eq(exact(1234567), '1,234,567', 'thousands separators');
eq(exact(0), '0', 'zero');
eq(exact(null), '0', 'missing reads zero');

eq(fmtDur(45), '45s', 'seconds');
eq(fmtDur(90), '1.5m', 'minutes keep one decimal');
eq(fmtDur(3600), '1.00h', 'hours keep two decimals');
eq(fmtDur(7200), '2.00h', 'hours');

eq(fmtCheckpointPct({ done: 5, total: 10 }), '50%<span class="task-subtasks"> · 5/10</span>', 'half done');
eq(fmtCheckpointPct({ done: 10, total: 10 }), '100%<span class="task-subtasks"> · 10/10</span>', 'finished');
eq(fmtCheckpointPct({ pct: 100 }), '99.9%', 'a bare percent caps below a hundred');
eq(fmtCheckpointPct({ pct: 25 }), '25%', 'a bare percent');

eq(classifyCheckpoint({ state: 'x' }, []).state, 'x', 'a set state wins');
const twin = classifyCheckpoint({ label: 'B14 d0 L7', svc: 'gcp' }, [{ label: 'A14 d1 L7', svc: 'gcp' }]);
eq(twin.state, 'waiting_twin', 'a B0 with its A1 twin waits');
eq(twin.waiting_on, 'A14 d1 L7', 'waiting names the twin');
eq(classifyCheckpoint({ label: 'B14 d0 L7', svc: 'gcp' }, []).state, 'unknown', 'no twin is unknown');

console.log(`all ${n} format unit checks passed`);
