// Unit tests for the pure helpers in docs/dashboard/spark.js. Run: node docs/dashboard/spark.test.js
// (analysis/test_dashboard_spark_unit.py runs this file in CI). No DOM needed.
const assert = require('assert');
const { sparkAge, sparkNiceMax, sparkShortName } = require('./spark.js');

let n = 0;
function eq(actual, want, label) {
  n++;
  assert.strictEqual(actual, want, label);
}

eq(sparkAge(0), '0s', 'zero seconds');
eq(sparkAge(59), '59s', 'seconds under a minute');
eq(sparkAge(60), '1m 0s', 'a minute');
eq(sparkAge(61), '1m 1s', 'a minute and a second');
eq(sparkAge(3599), '59m 59s', 'just under an hour');
eq(sparkAge(3600), '1h 0m', 'an hour');
eq(sparkAge(3661), '1h 1m', 'an hour and a minute');
eq(sparkAge(7320), '2h 2m', 'two hours and two minutes');

eq(sparkNiceMax(0.1), 0.1, 'a tenth stays a tenth');
eq(sparkNiceMax(0.3), 0.5, 'three tenths round to a half');
eq(sparkNiceMax(3), 5, 'three rounds to five');
eq(sparkNiceMax(7), 10, 'seven rounds to ten');
eq(sparkNiceMax(100), 100, 'a hundred stays a hundred');
eq(sparkNiceMax(150), 200, 'one-fifty rounds to two hundred');

eq(sparkShortName('gcp', 'gcs-cent1'), 'cent1', 'strips the provider prefix');
eq(sparkShortName('aws', 'aws-west2'), 'west2', 'strips the provider prefix');
eq(sparkShortName('ora', 'oci-flex-1'), 'flex-1', 'strips the provider prefix');
eq(sparkShortName('local', 'local-0'), '0', 'strips the provider prefix');
eq(sparkShortName('gcp', 'other'), 'other', 'no prefix passes through');
eq(sparkShortName('gcp', 'gcs-'), 'gcs-', 'a bare prefix is not stripped');
eq(sparkShortName('xx', 'abc'), 'abc', 'an unknown provider passes through');

console.log(`all ${n} spark unit checks passed`);
