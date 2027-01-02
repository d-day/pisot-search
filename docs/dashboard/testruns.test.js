// Unit tests for the test-run merging helpers in docs/dashboard/testruns.js.
// Run: node docs/dashboard/testruns.test.js
// (analysis/test_dashboard_testruns_unit.py runs this file in CI). No DOM needed:
// TEST_WORD_RE, TEST_QUESTIONS, TEST_RUN_ID_RE and the feed helpers are stubbed on
// globalThis exactly as the page provides them at call time.
const assert = require('assert');
Object.assign(globalThis, {
  TEST_WORD_RE: /^[A-Za-z0-9._-]{1,24}$/,
  TEST_QUESTIONS: [['what', 'What is going on'], ['learn', 'What we will learn'], ['series', 'Part of something larger?']],
  TEST_RUN_ID_RE: /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/,
  TEST_COLORS: ['#22d3ee', '#f472b6', '#a3e635', '#e2e8f0'],
  TEST_CLEAR_MS: 30 * 1000,
  RUN_MARKS: { survivors: 1, program: 1 },
  HEAT_CLUSTER: { LOCAL: { color: '#e2e8f0' } },
  testNotes: { runs: {}, self_tests: {} },
  testSlots: new Map(),
  testFinishedAt: new Map(),
  heatFeedMode: data => {
    const mode = String((data && data.run_mode) || 'proof').toLowerCase();
    return mode === 'proof' || mode === 'production' ? 'proof' : 'test';
  },
  isLive: d => !!(d && d.live),
  stageNum: v => Math.max(0, Math.floor(Number(v)) || 0),
});
const tr = require('./testruns.js');

let t = 0;
function eq(actual, want, label) {
  t++;
  assert.strictEqual(actual, want, label);
}
function deep(actual, want, label) {
  t++;
  assert.deepStrictEqual(actual, want, label);
}

eq(tr.testWord('smoke'), 'smoke', 'a plain word passes');
eq(tr.testWord('a-b.c_d9'), 'a-b.c_d9', 'dots, dashes and digits pass');
eq(tr.testWord('a'.repeat(24)), 'a'.repeat(24), 'a 24-letter word passes');
eq(tr.testWord('a'.repeat(25)), '', 'a 25-letter word fails');
eq(tr.testWord('has space'), '', 'a space fails');
eq(tr.testWord('<x>'), '', 'markup fails');
eq(tr.testWord(''), '', 'empty fails');
eq(tr.testWord(null), '', 'missing fails');
eq(tr.testWord(undefined), '', 'undefined fails');

globalThis.testNotes = { runs: {}, self_tests: {} };
tr.setTestNotes({ runs: { r1: { what: 'w' } }, self_tests: { smoke: { what: 's' } } });
deep(globalThis.testNotes, { runs: { r1: { what: 'w' } }, self_tests: { smoke: { what: 's' } } }, 'notes are stored');
tr.setTestNotes(null);
deep(globalThis.testNotes.runs, { r1: { what: 'w' } }, 'a missing doc keeps the old notes');
tr.setTestNotes({});
deep(globalThis.testNotes, { runs: {}, self_tests: {} }, 'an empty doc means no notes');

eq(tr.escHtml('a&b<c>d"e\'f'), 'a&#38;b&#60;c&#62;d&#34;e&#39;f', 'every escapable mark is escaped');
eq(tr.escHtml('plain words 123'), 'plain words 123', 'plain text passes through');

const good = { what: 'going on', learn: 'we learn', series: 'part of more' };
eq(tr.testAnswers(good), good, 'a full answer is kept as is');
eq(tr.testAnswers({ what: 'a', learn: 'b' }), null, 'a missing question fails');
eq(tr.testAnswers({ ...good, learn: '' }), null, 'an empty answer fails');
eq(tr.testAnswers({ ...good, what: 7 }), null, 'a non-string answer fails');
eq(tr.testAnswers({ ...good, series: 'x'.repeat(601) }), null, 'a 601-letter answer fails');
deep(tr.testAnswers({ ...good, series: 'x'.repeat(600) }), { ...good, series: 'x'.repeat(600) }, 'a 600-letter answer passes');
eq(tr.testAnswers(null), null, 'no about is no answer');

eq(tr.noteOf({ k: good }, 'k'), good, 'a stored answer is read');
eq(tr.noteOf({}, 'k'), null, 'a missing key is null');
eq(tr.noteOf({ k: { bogus: 1 } }, 'k'), null, 'a stored non-answer is null');
eq(tr.noteOf({}, 'toString'), null, 'an inherited name is not a stored note');

const runOf = id => ({ id, kind: 'smoke' });
const one = runOf('r1');
eq(tr.testRunOf({ run_mode: 'test', test_run: one }), one, 'a test feed yields its run');
deep(tr.testRunOf({ run_mode: 'test', test_run: runOf('r1') }), { id: 'r1', kind: 'smoke' }, 'the yielded run keeps its fields');
eq(tr.testRunOf({ run_mode: 'proof', test_run: runOf('r1') }), null, 'a proof feed yields nothing');
eq(tr.testRunOf({ run_mode: 'test', test_run: runOf('../x') }), null, 'a bad id yields nothing');
eq(tr.testRunOf({ run_mode: 'test', test_run: runOf('x'.repeat(65)) }), null, 'a 65-letter id yields nothing');
eq(tr.testRunOf({ run_mode: 'test' }), null, 'no run yields nothing');
eq(tr.testRunOf(null), null, 'no feed yields nothing');

function fresh() {
  globalThis.testSlots = new Map();
  globalThis.testFinishedAt = new Map();
}
const feed = (tag, run, live) => ({ tag, data: { run_mode: 'test', live: live !== false, test_run: run } });

fresh();
let merged = tr.mergeTestRuns([
  feed('GCP', { id: 'r1', kind: 'smoke', by: 'drew', started_ts: 1000, valid: 1,
    rows: [{ t: 12, total: 4, done: 1, cells: { A0: 'pxxx' } }] }),
  feed('AWS-E1', { id: 'r1', valid: 3, cells_sha: 'abc', git_sha: 'abcdef123', shared: true,
    work: 'program', started_ts: 1001, rows: [{ t: 12, total: 4, done: 2, cells: { A0: 'xdxx' } }] }),
]);
eq(merged.size, 1, 'two feeds of one run merge to one run');
const m = merged.get('r1');
eq(m.feeds.length, 2, 'both feeds are kept');
eq(m.working, true, 'a live unended run is working');
eq(m.kind, 'smoke', 'the kind word is kept');
eq(m.by, 'drew', 'the author word is kept');
eq(m.valid, 3, 'valid takes the larger count');
eq(m.shared, true, 'shared sticks once set');
eq(m.work, 'program', 'a known work kind is kept');
deep([...m.shas], ['abc'], 'the cells hash is kept');
deep([...m.code], ['abcdef1'], 'the git hash is shortened');
eq(m.startedMs, 1000000, 'started takes the earlier time');
const row = m.rows.get(12);
eq(row.cells.A0, 'pdxx', 'cells merge with done beating pending');
eq(row.done, 2, 'done takes the larger report');
eq(m.name, 'TEST 1', 'the first run is TEST 1');
eq(m.color, '#22d3ee', 'the first run takes the first colour');

fresh();
merged = tr.mergeTestRuns([feed('GCP', { id: 'late', started_ts: 2000 }), feed('GCP', { id: 'early', started_ts: 1000 })]);
deep([...merged.keys()], ['early', 'late'], 'runs come out in started order');
eq(merged.get('early').name, 'TEST 1', 'the earlier run is TEST 1');
eq(merged.get('late').name, 'TEST 2', 'the later run is TEST 2');
eq(merged.get('late').color, '#f472b6', 'the second run takes the second colour');

fresh();
merged = tr.mergeTestRuns([
  feed('LOCAL', { id: 'r1', started_ts: 1000 }),
  feed('LOCAL', { id: 'r1', started_ts: 1001 }),
]);
eq(merged.get('r1').color, '#e2e8f0', 'a local-only run takes the local colour');

fresh();
merged = tr.mergeTestRuns([feed('GCP', { id: 'r1', kind: 'smoke<script>', searcher: 's', verifier: 'v',
  caps_mode: 'fast', sub_timeout: '45', started_ts: 1000 })]);
const w = merged.get('r1');
eq(w.kind, '', 'a bad kind word is dropped');
eq(w.searcher, 's', 'the searcher word is kept');
eq(w.verifier, 'v', 'the verifier word is kept');
eq(w.caps, 'fast', 'the caps word is kept');
eq(w.timer, 45, 'the timeout is a number');

fresh();
merged = tr.mergeTestRuns([feed('GCP', { id: 'r1', started_ts: 1000, about: good })]);
eq(merged.get('r1').about, good, 'a run keeps its about');
merged = tr.mergeTestRuns([feed('GCP', { id: 'r1', started_ts: 1000, about: { what: 1 } })]);
eq(merged.get('r1').about, null, 'a bad about is dropped');

fresh();
merged = tr.mergeTestRuns([
  feed('GCP', { id: 'r1', started_ts: 1000, stages: { done: 5 } }),
  feed('GCP', { id: 'r1', started_ts: 1001, stages: { done: 3 } }),
]);
eq(merged.get('r1').stages.done, 5, 'stages keep the furthest step');
merged = tr.mergeTestRuns([feed('GCP', { id: 'r1', started_ts: 1000, work: 'bogus' })]);
eq(merged.get('r1').work, '', 'an unknown work kind is dropped');

fresh();
merged = tr.mergeTestRuns([
  feed('GCP', { id: 'r1', started_ts: 1000, rows: [{ t: 12, total: 2, cells: { A0: 'dd' } }] }),
  feed('GCP', { id: 'r1', started_ts: 1001, rows: [{ t: 12, total: 2, cells: { A0: 'fp' } }] }),
]);
eq(merged.get('r1').rows.get(12).cells.A0, 'fd', 'failed beats done and pending');
eq(merged.get('r1').rows.get(12).done, 2, 'the union of done cells counts');
eq(globalThis.testFinishedAt.has('r1'), true, 'a finished run is stamped');
eq(merged.has('r1'), true, 'a working finished run stays');

fresh();
merged = tr.mergeTestRuns([{ tag: 'GCP', data: { run_mode: 'proof', live: true } }]);
eq(merged.size, 0, 'a proof feed makes no run');
merged = tr.mergeTestRuns([feed('GCP', { id: '../x', started_ts: 1000 })]);
eq(merged.size, 0, 'a bad id makes no run');
merged = tr.mergeTestRuns([feed('GCP', { id: 'r1', started_ts: 1000, ended: 'failed' }, true)]);
eq(merged.size, 0, 'an ended run on a live feed is gone');
merged = tr.mergeTestRuns([feed('GCP', { id: 'r1', started_ts: 1000 }, false)]);
eq(merged.size, 0, 'a run on a stale feed is gone');
merged = tr.mergeTestRuns(null);
eq(merged.size, 0, 'no feeds make no runs');
merged = tr.mergeTestRuns([]);
eq(merged.size, 0, 'an empty feed list makes no runs');

fresh();
globalThis.testSlots.set('ghost', 0);
merged = tr.mergeTestRuns([feed('GCP', { id: 'r1', started_ts: 1000 })]);
eq(globalThis.testSlots.has('ghost'), false, 'a stale slot is cleared');
eq(merged.get('r1').name, 'TEST 1', 'the freed slot is reused');

console.log(`all ${t} testruns unit checks passed`);
