// Unit tests for the pure certificate/action helpers in docs/dashboard/certactions.js.
// Run: node docs/dashboard/certactions.test.js
// (analysis/test_dashboard_certactions_unit.py runs this file in CI). No DOM needed:
// fmtDur comes from format.js, the stage/checkpoint helpers from checkpoint.js, and the
// page-provided tables (ACTION_DEFS, TEST_KINDS, escHtml, ...) are stubbed as the page provides them.
const assert = require('assert');
const fmt = require('./format.js');
Object.assign(globalThis, { fmtDur: fmt.fmtDur, fmtCheckpointPct: fmt.fmtCheckpointPct, fmtNodes: fmt.fmtNodes });
globalThis.inkOf = () => ({ cls: '', attr: '' });
globalThis.testWord = s => s;
const ck = require('./checkpoint.js');
Object.assign(globalThis, { stageNum: ck.stageNum, isSampledRun: ck.isSampledRun, marksFor: ck.marksFor,
  checkpointMeta: ck.checkpointMeta, stagesHtml: ck.stagesHtml, checkpointRows: ck.checkpointRows });
globalThis.heatFeedMode = data => {
  const mode = String((data && data.run_mode) || 'proof').toLowerCase();
  return mode === 'proof' || mode === 'production' ? 'proof' : 'test';
};
globalThis.ACTION_DEFS = [
  ['claim', '📌', 'claim'], ['steal', '🔄', 'steal'],
  ['split', '✂️', 'split'], ['timeout', '⏱️', 'timeout'],
  ['qcache', '♻️', 'cache'], ['waiting', '⏳', 'wait'],
  ['release', '↩️', 'drop'], ['complete', '✅', 'finish'],
  ['recertify', '🔍', 'recheck'], ['fault', '⚠️', 'fault'],
];
globalThis.ACTION_TIPS = { claim: 'Task claimed', steal: 'Stale lease taken over',
  split: 'Task split', timeout: 'Subtask timed out, will retry/split',
  qcache: 'Q-cache hit', waiting: 'Waiting on twin',
  release: 'Task released', complete: 'Task finished',
  recertify: 'Rechecking undecided survivors', fault: 'Error/quarantine' };
globalThis.TEST_KINDS = { smoke: 'Smoke', benchmark: 'Benchmark', verification: 'Verification', eta: 'ETA sample' };
globalThis.TEST_QUESTIONS = [['what', 'What is going on'], ['learn', 'What we will learn'],
  ['series', 'Part of something larger?']];
globalThis.testNotes = { runs: {}, self_tests: {} };
globalThis.noteOf = (part, key) => Object.hasOwn(part, key) ? part[key] : null;
globalThis.escHtml = s => s.replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
globalThis.checkpointTasks = [];
const ca = require('./certactions.js');

let t = 0;
function eq(actual, want, label) {
  t++;
  assert.strictEqual(actual, want, label);
}
function has(hay, needle, label) {
  t++;
  assert(hay.includes(needle), `${label}: missing ${needle} in ${hay}`);
}

function certFeed(records, extra) {
  return { tag: 'AWS-E2', data: { run_mode: 'proof', certificate_by_t: [
    Object.assign({ t: 12, total: 2, done: 2, records,
      duplicate_rows: 0, outside_rows: 0 }, extra || {}) ] } };
}
const clean = {
  A_12_d0_L2: { undecided: 0, valid: 0, rows: 1, fingerprint: 'a' },
  B_12_d1_L2: { undecided: 0, valid: 0, rows: 1, fingerprint: 'b' },
};
let cert = ca.mergeCertificateByT([certFeed(clean)]).get(12);
eq(cert.total, 2, 'a proof feed sets the total');
eq(cert.record_count, 2, 'both records land');
eq(cert.undecided, 0, 'clean records hold nothing undecided');
eq(ca.mergeCertificateByT(null).size, 0, 'no feeds is an empty map');
eq(ca.mergeCertificateByT([{ tag: 'X', data: { run_mode: 'test', certificate_by_t: [{ t: 12 }] } }]).size, 0,
  'a test feed never contributes proof evidence');
const conflict = JSON.parse(JSON.stringify(clean));
conflict.A_12_d0_L2.fingerprint = 'different';
cert = ca.mergeCertificateByT([certFeed(clean), certFeed(conflict)]).get(12);
eq(cert.conflicts, 1, 'a changed fingerprint is one conflict');
const grown = JSON.parse(JSON.stringify(clean));
grown.A_12_d0_L2.rows = 3;
cert = ca.mergeCertificateByT([certFeed(clean), certFeed(grown)]).get(12);
eq(cert.records.get('A_12_d0_L2').rows, 3, 'the fuller record wins when both agree');
eq(cert.duplicate_records, 1, 'a multi-row record counts as duplicate');
const und = JSON.parse(JSON.stringify(clean));
und.A_12_d0_L2.undecided = 22;
cert = ca.mergeCertificateByT([certFeed(und)]).get(12);
eq(cert.undecided, 22, 'undecided survivors add up');

eq(ca.certificateState(cert, { t: 12 }), 'certified', 'a certified row locks the state');
eq(ca.certificateState(cert), 'undecided', 'complete with undecided survivors is undecided');
eq(ca.certificateState(null, null, { cells_with_records: 5, cells: 5 }), 'undecided',
  'a complete committed row is undecided');
eq(ca.certificateState(null, null, { cells_with_records: 1, cells: 5 }), 'unknown',
  'an incomplete committed row stays unknown');
eq(ca.certificateState({ total: 2, done: 1, undecided: 0 }), 'open', 'a partial check is open');
eq(ca.certificateState(null), 'unknown', 'no evidence is unknown');

const goodRow = { t: 12, cells: 26, cells_with_records: 26, survivors: 3,
  undecided: 0, found: 0, cells_sha256: 'ab'.repeat(32) };
eq(ca.certifiedRowsMap({ certified: [goodRow] }).get(12), goodRow, 'a clean row is kept');
for (const bad of [{ ...goodRow, undecided: 1 }, { ...goodRow, found: 1 },
    { ...goodRow, cells_with_records: 25 }, { ...goodRow, cells_sha256: undefined },
    { ...goodRow, cells: 0 }, { ...goodRow, t: '12' }]) {
  eq(ca.certifiedRowsMap({ certified: [bad] }).size, 0, `a bad row is dropped: ${JSON.stringify(bad)}`);
}
eq(ca.certifiedRowsMap(null).size, 0, 'no document is an empty map');
eq(ca.undecidedRowsMap({ not_certified: [
  { t: 12, cells: 26, cells_with_records: 26, undecided: 22, found: 0, conflicting_cells: [],
    undecided_cells: [{ case: 'B', delta: 1, L: 5, undecided: 3 }] },
  { t: 13, found: 1, cells: 1, undecided: 1, conflicting_cells: [] },
] }).size, 1, 'a found row never lands in the undecided map');
const undRows = ca.undecidedRowsMap({ not_certified: [
  { t: 12, cells: 26, cells_with_records: 26, undecided: 22, found: 0, conflicting_cells: [],
    undecided_cells: [{ case: 'B', delta: 1, L: 5, undecided: 3 }] } ] });
eq(undRows.get(12)._cellMap.get('B1|5').undecided, 3, 'undecided cells are keyed by case, delta and L');
eq(ca.certTitle(goodRow), 't=12: 26/26 cells · 3 survivors EMPTY · abababababab', 'a certified row titles itself');

const counts = ca.mergeActionCounts([
  { data: { action_feed: { counts: { claim: 2, steal: 1 } } } },
  { data: { action_feed: { counts: { claim: 3, fault: 4 } } } },
  { data: {} },
]);
eq(counts.claim, 5, 'claims add up across feeds');
eq(counts.steal, 1, 'one steal stays one');
eq(counts.fault, 4, 'faults add up across feeds');
eq(counts.complete, 0, 'an absent action is zero');
eq(ca.mergeActionCounts(null).claim, 0, 'no feeds is all zeros');

eq(ca.runActionNames({ work: 'survivors' }).join(','), 'claim,recertify,complete', 'a checker run names its actions');
eq(ca.runActionNames({ work: 'certs' }).join(','), 'claim,complete', 'a certificate check names its actions');
eq(ca.runActionNames({ work: 'recheck' }).join(','), 'claim,complete', 'a recheck names its actions');
eq(ca.runActionNames({ work: 'other' }).includes('steal'), false, 'a lone run cannot steal');
eq(ca.runActionNames({ work: 'other', shared: true }).includes('steal'), true, 'a shared run can steal');

const key = ca.eventKeyHtml([{ data: { action_feed: { counts: { claim: 7 } } } }],
  'this test only', 'tip here', ['claim', 'complete'], 'test:probe1');
has(key, 'data-action="claim"', 'the key names the action');
has(key, '<b>7</b>', 'the key shows the count');
has(key, 'data-tick="test:probe1|claim"', 'ticks carry the run');
has(key, '· this test only', 'the key ends with its note');

eq(ca.testKindName({ kind: 'smoke' }), 'Smoke', 'a known kind gets its label');
eq(ca.testKindName({ kind: 'custom' }), 'custom', 'an unknown kind keeps its name');
eq(ca.testKindName({}), 'Test', 'a missing kind is a test');
eq(ca.testLinesText({ rows: new Map([[12, {}], [13, {}], [14, {}], [16, {}]]) }), 't=12-14, 16',
  'neighbouring rows collapse to a range');
eq(ca.testLinesText({ rows: new Map([[12, {}]]) }), 't=12', 'one row stands alone');
eq(ca.testLinesText({ rows: new Map() }), '', 'no rows is empty');

const run = { id: 'probe1', name: 'TEST 1', kind: 'smoke', color: '#a78bfa', work: 'survivors',
  feeds: [{ tag: 'LOCAL', data: {} }, { tag: 'AWS-E2', data: {} }],
  rows: new Map([[12, { total: 26, done: 3 }]]),
  code: new Set(), searcher: 'node.abc1234', verifier: 'node.def5678', stages: null };
const about = ca.testAboutHtml({ ...run,
  about: { what: 'Checks <escaping> & quotes', learn: 'Whether escHtml resolves', series: 'Probe' } });
has(about, 'TEST 1 · Smoke', 'the tooltip names the run and its kind');
has(about, 'Checks &#60;escaping&#62; &#38; quotes', 'the tooltip escapes its note');
has(about, 'Runs on LOCAL, AWS-E2', 'the tooltip lists the feeds');
has(about, '26 cells on t=12', 'the tooltip counts the cells');
has(about, 'searcher from node · abc1234', 'the tooltip words the searcher');
has(about, 'does not change the proof', 'the tooltip disclaims the proof');
has(ca.testAboutHtml({ ...run, about: null }), 'Nobody wrote down what this run is for.',
  'a run without notes says so');
has(ca.testAboutHtml({ ...run, work: 'recheck', stages: {}, about: null }), 're-checked with the Python checker',
  'a recheck says what it rechecks');

const box = ca.testBoxHtml(run, '<head>', '<lines>');
has(box, 'TEST 1</span> probe1', 'the box names the run and its id');
has(box, '<span class="kind">Smoke</span>', 'the box names the kind');
has(box, '0 active · 3/26 cells', 'the box counts its cells');
has(box, 'searcher from node · abc1234', 'the box carries the searcher line');
has(box, 'data-action="claim"', 'the box ends with its event key');
has(ca.testBoxHtml({ ...run, work: 'recheck', stages: {} }, '', ''), 'every saved certificate in it passed',
  'a recheck box carries its warning');

console.log(`all ${t} certactions unit checks passed`);
