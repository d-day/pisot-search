// Unit tests for the pure checkpoint helpers in docs/dashboard/checkpoint.js.
// Run: node docs/dashboard/checkpoint.test.js
// (analysis/test_dashboard_checkpoint_unit.py runs this file in CI). No DOM needed:
// the fmt* helpers come from format.js and inkOf/testWord are stubbed as the page provides them.
const assert = require('assert');
const fmt = require('./format.js');
Object.assign(globalThis, { fmtDur: fmt.fmtDur, fmtCheckpointPct: fmt.fmtCheckpointPct, fmtNodes: fmt.fmtNodes });
globalThis.inkOf = () => ({ cls: '', attr: '' });
globalThis.testWord = s => s;
const ck = require('./checkpoint.js');

const n = v => ck.stageNum(v).toLocaleString('en-US');
const box = (name, big, small, cls) => `[${name}|${big}|${small}|${cls || ''}]`;
let t = 0;
function eq(actual, want, label) {
  t++;
  assert.strictEqual(actual, want, label);
}
function has(hay, needle, label) {
  t++;
  assert(hay.includes(needle), `${label}: missing ${needle} in ${hay}`);
}

eq(ck.stageNum('5'), 5, 'a numeric string counts');
eq(ck.stageNum(4.9), 4, 'a fraction rounds down');
eq(ck.stageNum(-3), 0, 'a negative is zero');
eq(ck.stageNum('abc'), 0, 'a word is zero');
eq(ck.stageNum(null), 0, 'a missing count is zero');

eq(ck.nodeTagOf({ svc: 'gcp' }), 'GCP', 'gcp tags GCP');
eq(ck.nodeTagOf({ svc: 'aws', svcTag: 'AWS-E1' }), 'AWS-E1', 'a tagged node keeps its tag');
eq(ck.nodeTagOf({ svc: 'x' }), 'AWS', 'an untagged node is AWS');

eq(ck.checkpointMeta([{ state: 'run' }, { state: 'waiting_twin' }]), '1 active (AWS 1) · 1 waiting', 'waiting twins count apart');
eq(ck.checkpointMeta([{ state: 'run', frozenMins: 5, svc: 'gcp' }]), '1 active (GCP 1) · 🧊 1 frozen', 'a frozen task shows its ice');

eq(ck.stageNowHtml({ walk: 3, lll: 2 }), '<span class="how">short walk 3 · LLL 2</span>', 'survivors now, in words');
eq(ck.stageNowHtml({}), '', 'no survivors now is empty');
eq(ck.stagesHtml(null), '', 'no stages is empty');
has(ck.stagesHtml({ total: 5, cells: 2 }), 'Survivors<b>5</b><em>2 cells</em>', 'a search shows survivors');
has(ck.stagesHtml({ work: 'program', result: 'passed', done: 4, total: 4, failed: 0 }), 'passed', 'a program shows its verdict');
has(ck.stagesHtml({ work: 'foreign', result: 'never' }), 'never started', 'a foreign watch routes to its box');
has(ck.stagesHtml({ work: 'recheck', result: 'passed' }), 'Groups', 'a recheck shows groups');
has(ck.stagesHtml({ work: 'certs', result: 'FAILED' }), 'Bound', 'a certificate check shows its bound');
has(ck.programStagesHtml({ result: 'FAILED' }, n, box), '[Verdict|FAILED|see the report|bad]', 'a failed program says to see the report');
has(ck.foreignStagesHtml({ result: 'never' }, n, box), '[Program|never started|nothing matched|hot]', 'an unmatched watch says never started');
has(ck.recheckStagesHtml({ result: 'passed', certificates: 9 }, n, box), '[Certificates|9|checked|]', 'a recheck counts certificates');
has(ck.certStagesHtml({ result: 'running', mode: 'fast' }, n, box), 'checker mode fast', 'a running check names its mode');

const shared = new Set(['A|1|0|1']);
const merged = ck.collapseShared([{ case: 'A', t: 1, delta: 0, L: 1, label: 'x' }, { case: 'A', t: 1, delta: 0, L: 1, label: 'y' }], shared);
eq(merged.length, 1, 'shared cells collapse to one row');
eq(merged[0].label, '2 cells, one progress: x, y', 'the merged row names its cells');
const solo = [{ case: 'A', t: 1, delta: 0, L: 1, label: 'x' }];
eq(ck.collapseShared(solo, shared), solo, 'one shared cell stays alone');

eq(ck.isSampledRun({ stages: { sampled: true } }), true, 'a sampled flag is sampled');
eq(ck.isSampledRun({}), false, 'no stages is not sampled');
eq(ck.isSampledRun(null), false, 'no run is not sampled');

eq(ck.marksFor({ work: 'program' }).countsSteps, true, 'a program counts steps');
eq(ck.marksFor({ work: 'survivors' }).frozenMark, true, 'a checker run keeps the frozen mark');
eq(ck.marksFor({ work: 'survivors', stages: { shows: { event_key: false } } }).eventKey, false, 'a run can hide its event counts');
eq(ck.marksFor({ work: 'survivors', stages: { shows: { bogus: false } } }), ck.marksFor({ work: 'survivors' }), 'an unknown key changes nothing');

has(ck.checkpointRows([]), 'No active checkpoints', 'no tasks say so');
const row = ck.checkpointRows([{ state: 'run', svc: 'gcp', svcTag: 'GCP', label: 'A1', pct: 50, done: 1, total: 2, nodes: 3, surv: 7, dead_pisots: 1, valid_pisots: 0, frozenMins: 0 }]);
has(row, 'task-row gcp', 'a task row names its provider');
has(row, 'A1', 'a task row names its cell');
has(row, '🟢6', 'a task row shows living survivors');

console.log(`all ${t} checkpoint unit checks passed`);
