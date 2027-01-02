// Unit tests for the conductor in docs/dashboard/renderall.js.
// Run: node docs/dashboard/renderall.test.js
// (analysis/test_dashboard_renderall_unit.py runs this file in CI). The
// page's globals ($, every renderer, the fmt* helpers, the feed lists and
// the ETA/cost state) are stubbed on globalThis as the page provides them;
// renderAll itself is the real shipped function.
const assert = require('assert');

function fakeEl(id) {
  const classes = new Set();
  const self = { id, innerHTML: '', textContent: '', title: '',
    style: {}, dataset: {},
    classList: { add: (...cs) => cs.forEach(c => classes.add(c)), remove: (...cs) => cs.forEach(c => classes.delete(c)),
      toggle: (c, on) => { (on ?? !classes.has(c) ? classes.add(c) : classes.delete(c)); },
      contains: c => classes.has(c) },
    _classes: classes };
  return self;
}
const els = {};
globalThis.$ = id => (els[id] ??= fakeEl(id));

const calls = { orch: [], pill: [], ddb: [], beat: [], spark: [], heat: [], eta: 0,
  meta: [], rows: [], classify: [], frozen: [], foundBanner: [], billedPill: [], cost: [], billed: [] };
const __live = new Set(), __off = new Set(), __unmanaged = new Map();
let __foundState = 'none', __costIdle = false;
Object.assign(globalThis, {
  checkpointTasks: null, etaCovMap: null, etaSpeed: null, etaBurn: null,
  costLedger: { ledger: true }, billedData: null,
  FEED_NODE_NAME: { GCP: 'gcs-cent1', LOCAL: 'pc' },
  DEFAULT_AWS_LIST: [{ tag: 'AWS-E1' }], DEFAULT_ORA_LIST: [{ tag: 'ORA-E5' }],
  ROOT_CAP_KEEP: {}, COORD_CAP_KEEP: { 15: [0.5, 0.5] },
  runningLocal: d => d,
  unhideRunningProviders: (...a) => { calls.unhide = a; },
  providerOn: key => !__off.has(key),
  applyProviderSwitches: () => { calls.switches = (calls.switches || 0) + 1; },
  renderOrch: (...a) => { calls.orch.push(a); },
  renderServicePill: (...a) => { calls.pill.push(a); },
  renderDdbCap: (...a) => { calls.ddb.push(a); },
  beatHeartbeat: (...a) => { calls.beat.push(a); },
  isLive: d => __live.has(d),
  unmanagedOf: d => __unmanaged.get(d) || null,
  cpuBusyOf: () => null,
  fmtNodes: n => `N${n}`, fmtShort: n => `S${n}`, exact: n => `E${n}`,
  fmtDur: s => `${s}s`,
  renderFoundBanner: (...a) => { calls.foundBanner.push(a); },
  foundState: () => __foundState,
  costSummary: (...a) => { calls.cost.push(a); return { total: 1.5, sub: '', title: 'COST', idle: __costIdle }; },
  billedSummary: d => { calls.billed.push(d); return d; },
  renderBilledPill: (...a) => { calls.billedPill.push(a); },
  drawSpark: (...a) => { calls.spark.push(a); },
  classifyCheckpoint: (...a) => { calls.classify.push(a); },
  feedCellMap: arr => new Map(arr),
  frozenMinsFor: a => { calls.frozen.push(a); return 7; },
  renderHeatmap: (...a) => { calls.heat.push(a); },
  checkpointMeta: t => { calls.meta.push(t); return 'META'; },
  checkpointRows: t => { calls.rows.push(t); return '<rows>'; },
  setText: (el, t) => { el.textContent = t; },
  patchHtml: (el, h) => { el.innerHTML = h; },
  renderEta: () => { calls.eta++; },
  searchDone: row => !!row && row.done >= row.total,
  remainingFrac: (done, total) => (total ? 1 - done / total : 0.85),
});
const ra = require('./renderall.js');

let t = 0;
function eq(actual, want, label) {
  t++;
  assert.strictEqual(actual, want, label);
}
function deq(actual, want, label) {
  t++;
  assert.deepStrictEqual(actual, want, label);
}
function has(hay, needle, label) {
  t++;
  assert(String(hay).includes(needle), `${label}: missing ${needle} in ${String(hay).slice(0, 300)}`);
}

eq(typeof ra.renderAll, 'function', 'the module exports renderAll');

// Nothing live: every block still redraws, with the modelled cost.
ra.renderAll(null, null);
deq(calls.unhide[0], { gcp: null, aws: null, ora: null, local: null }, 'the conductor names every feed to the switch check');
eq(calls.unhide[1], null, 'no orchestrator file yet');
eq(els.heatLegLocal._classes.has('off'), true, 'with no local run its legend dims');
eq(calls.switches, 1, 'the switches apply');
eq(calls.orch.length, 1, 'the orchestrator bar renders');
deq(calls.orch[0][1], {}, 'with no feeds the bar gets an empty node map');
deq(calls.pill.map(c => c[0]), ['Gcp', 'Aws', 'Ora', 'Local'], 'every provider pill renders');
deq(calls.ddb[0][0], [], 'no feed reaches the capacity pill');
deq(calls.beat[0][0], [], 'no feed beats the heartbeat');
eq(els.kpiNps.textContent, '0.00M/s', 'no live node means no speed');
eq(els.kpiNodes.textContent, 'N0 active (0 live)', 'no live node means no nodes');
eq(els.kpiDone.textContent, '—', 'no feed means no done count');
eq(calls.foundBanner.length, 1, 'the found banner renders');
eq(els.kpiCostLabel.textContent, 'Modelled Run Cost', 'with no bill the cost is modelled');
eq(els.kpiCost.textContent, '$1.50', 'the modelled total shows');
eq(els.kpiElapsed.textContent, 'modelled, not billed', 'with no wall time it says so');
deq(calls.spark[0][0].map(n => n.svc), ['gcp', 'aws', 'ora', 'local'], 'the sparkline gets every switched-on provider');
deq(globalThis.checkpointTasks, [], 'with no live feed no checkpoint is active');
eq(calls.heat.length, 1, 'the heat grid renders');
deq(calls.heat[0][2], [], 'with no coverage the grid gets an empty union');
deq(calls.meta[0], [], 'the checkpoint line counts no production task');
eq(els.actMeta.textContent, 'META', 'the checkpoint line shows');
eq(els.actList.innerHTML, '<rows>', 'the checkpoint rows show');
eq(calls.eta, 1, 'the ETA renders');
eq(globalThis.etaCovMap instanceof Map, true, 'the conductor hands the union to the ETA');
eq(els.bT12Sub.textContent, '15% done', 'with no t=12 row 15% is done');
has(els.bEtaBody.innerHTML, 't=12 (d26–28)', 'the bench table lists t=12');

// Live feeds: the conductor tags, merges, totals and paces every block.
const awsInner = { current_nps: 9e5 };
const gcp = { current_nps: 1e6, active_nodes: 2, vcpus: 32, completed_tasks: 100,
  session_completed: 5, surv_done: 10, surv_active: 3, dead_pisots: 4, valid_pisots: 0,
  cum_elapsed_sec: 60,
  active_tasks: [{ label: 'A12 d0 L6' }, { label: 'T1', test_run: true },
    { label: 'B13 d0 L5', state: 'waiting_twin' }],
  coverage_by_t: [{ t: 12, deg: 26, done: 1, total: 10 }],
  coverage_cells: [[(12 << 8) | 1, 'done'], [(12 << 8) | 2, 'done']] };
const aws = { _feeds: [{ tag: 'AWS-E1', data: awsInner }], current_nps: 1e6,
  active_nodes: 0, vcpus: 32, completed_tasks: 50, session_completed: 2,
  surv_done: 20, surv_active: 1, dead_pisots: 6, valid_pisots: 0, cum_elapsed_sec: 30,
  active_tasks: [{ label: 'A12 d1 L6' }],
  coverage_by_t: [{ t: 12, deg: 26, done: 1, total: 10 }],
  coverage_cells: [[(12 << 8) | 3, 'done'], [(12 << 8) | 4, 'stale']] };
const ora = { current_nps: 5e5, active_nodes: 1, vcpus: 16, completed_tasks: 200,
  cum_elapsed_sec: 3600, active_tasks: [{ label: 'O1' }] };
const localFeed = { current_nps: 0.5e6, active_nodes: 1, vcpus: 8, completed_tasks: 10,
  session_completed: 1, surv_done: 2, surv_active: 2, dead_pisots: 1, valid_pisots: 0,
  cum_elapsed_sec: 10, active_tasks: [{ label: 'L1' }] };
const orch = { orch: true }, orchNode = { node: true };
__live.add(gcp); __live.add(aws); __live.add(localFeed);
__unmanaged.set(aws, { cores: 4 });
ra.renderAll(gcp, aws, localFeed, ora, orch, orchNode);

deq(calls.unhide[0], { gcp, aws, ora, local: localFeed }, 'the live feeds reach the switch check');
eq(calls.unhide[1], orch, 'the orchestrator file reaches the switch check');
deq(calls.orch.at(-1), [orch, { 'gcs-cent1': gcp, 'AWS-E1': awsInner, pc: localFeed }, orchNode],
  'the bar gets the orchestrator, the live node map and the node feed');
deq(calls.pill.at(-4), ['Gcp', gcp], 'the GCP pill gets its feed');
deq(calls.pill.at(-1), ['Local', localFeed], 'the local pill gets its feed');
deq(calls.ddb.at(-1)[0], [gcp, aws, ora, localFeed, gcp, awsInner, localFeed],
  'the capacity pill gets every feed, stale ones included');
deq(calls.beat.at(-1)[0], [gcp, aws, ora, localFeed, orch],
  'the heartbeat gets every feed plus the orchestrator');
eq(els.kpiNps.textContent, '2.50M/s', 'only live feeds pace the KPI');
eq(els.kpiNodes.textContent, 'N3 active (3 live)', 'only live feeds count nodes');
eq(els.kpiDone.textContent, 'S200', 'shared totals take the max, stale feeds included');
eq(els.kpiDone.title, 'E200 tasks finished', 'the done tooltip is exact');
eq(els.kpiDoneSub.textContent, '+5 this session', 'the session count takes the max');
eq(els.kpiSurv.textContent, 'S26 / S6', 'survivors add the live active to the max done');
eq(els.kpiSurv.title, '26 survivors / 6 dead', 'the survivor tooltip is exact');
eq(els.kpiSurvSub.textContent, 'S26 AM-GM · S6 dead · 0 valid', 'the survivor line names AM-GM, dead and valid');
deq(calls.cost.at(-1),
  [[['aws', 'AWS', aws, true], ['gcp', 'GCP', gcp, true], ['ora', 'ORA', ora, false],
    ['local', 'LOCAL', localFeed, true]], { ledger: true }, 3, 4],
  'the cost summary gets liveness, live count and active nodes plus the busy one');
eq(els.kpiCost.textContent, '$1.50', 'with no bill the modelled total shows');
eq(els.kpiElapsed.textContent, 'wall 3600s · modelled', 'the wall time is the max over every feed');
eq(els.kpiElapsed.style.color, '', 'a busy fleet is not red');
eq(globalThis.checkpointTasks.length, 5, 'tagged tasks come from live feeds only');
eq(globalThis.checkpointTasks.filter(a => a.svc === 'gcp')[0].svcTag, 'GCP', 'a GCP task is tagged GCP');
eq(globalThis.checkpointTasks.filter(a => a.svc === 'local')[0].svcTag, 'LOCAL', 'a local task is tagged LOCAL');
eq(calls.classify.length, 5, 'every tagged task is classified');
eq(calls.frozen.length, 4, 'the frozen clock skips a waiting twin');
eq(globalThis.checkpointTasks.find(a => a.state === 'waiting_twin').frozenMins, 0, 'a waiting twin is never frozen');
eq(globalThis.checkpointTasks.find(a => a.label === 'A12 d0 L6').frozenMins, 7, 'a working task keeps its frozen clock');
deq(calls.heat.at(-1).slice(0, 2).concat([calls.heat.at(-1)[3], calls.heat.at(-1)[4]]),
  [gcp, aws, localFeed, ora], 'the grid gets every feed');
deq(calls.heat.at(-1)[2], [{ t: 12, deg: 26, done: 3, total: 10 }],
  'the union takes the max done, then the done cells');
eq(calls.meta.at(-1).length, 4, 'a test run is no production task');
eq(calls.meta.at(-1).some(a => a.test_run), false, 'the checkpoint line skips test runs');
eq(els.kpiSurv.style.color, '', 'an expected sky is not red');
eq(els.bVcpus.textContent, '60 vCPUs', 'busy cores leave the bench count');
eq(els.bRatePerCore.textContent, '15.0M/s (0.25M/c)', 'the bench paces the fleet');
eq(els.bFleetMeta.textContent, '60 vCPUs · ~$0.93/hr', 'the bench names the burn');
eq(globalThis.etaSpeed, 2, 'the ETA learns the live speed');
eq(globalThis.etaBurn, 0.45 + 0.48, 'the ETA learns the live burn');
eq(els.eSpeed.textContent, '2.00', 'the ETA shows the live speed');
eq(els.eBurn.innerHTML, '$0.93<small>/hr</small>', 'the ETA shows the live burn');
eq(els.foGcpFill.style.width, '100%', 'the faster cloud fills its bar');
eq(els.foAwsFill.style.width, '94%', 'the slower cloud fills its share');
eq(els.foGcpVal.textContent, '8.0B/$ ✓', 'the faster cloud takes the tick');
eq(els.foAwsVal.textContent, '7.5B/$', 'the slower cloud takes none');
eq(els.foGcpVal.style.cssText, 'color:#2ee6a8;font-weight:700', 'the faster cloud glows');
eq(els.foAwsVal.style.cssText, '', 'the slower cloud does not');
eq(els.foOraFill, undefined, 'a stale cloud moves no bar');
eq(calls.eta, 2, 'the ETA renders again');
const t12sec = (35e9 * (1 - 3 / 10)) / 15e6;
eq(els.bT12Wall.textContent, `${t12sec}s`, 't=12 paces its remainder');
eq(els.bT12Sub.textContent, '30% done', 't=12 says its share');
eq(els.bT12Core.textContent, `${((t12sec / 3600) * 60).toFixed(1)}h`, 't=12 counts its core hours');
eq(els.bT12Cost.textContent, `est ~$${((t12sec / 3600) * (0.45 + 0.48)).toFixed(2)} left`, 't=12 counts its dollars');
has(els.bEtaBody.innerHTML, '~N35000000000', 'the bench table counts t=12 nodes');

// A finished t=12 says done; a bill, an idle fleet and a strange sky retint the KPIs.
gcp.coverage_by_t = [{ t: 12, deg: 26, done: 10, total: 10 }];
gcp.coverage_cells = [];
aws.coverage_by_t = [];
aws.coverage_cells = [];
globalThis.billedData = { head: 'B-H', sub: 'B-S', title: 'B-T' };
__costIdle = true;
__foundState = 'unexpected';
ra.renderAll(gcp, aws, localFeed, ora, orch, orchNode);
eq(els.bT12Wall.textContent, 'Done', 'a finished t=12 says done');
eq(els.bT12Cost.textContent, 'nothing left', 'a finished t=12 costs nothing left');
has(els.bEtaBody.innerHTML, 'Search done', 'a finished t=12 row says search done');
eq(els.kpiCostLabel.textContent, 'Total Billed Cost', 'with a bill the cost is billed');
eq(els.kpiCost.textContent, 'B-H', 'the billed head shows');
eq(els.kpiElapsed.textContent, 'B-S', 'the billed sub shows');
eq(els.kpiCostCard.title, 'B-T\n\nCOST', 'the billed card keeps the model below');
eq(els.kpiSurv.style.color, 'var(--red)', 'a strange sky is red');
deq(calls.billedPill.at(-1), [{ head: 'B-H', sub: 'B-S', title: 'B-T' }, { head: 'B-H', sub: 'B-S', title: 'B-T' }],
  'the billed pill gets the summary twice');
globalThis.billedData = null;
ra.renderAll(gcp, aws, localFeed, ora, orch, orchNode);
eq(els.kpiElapsed.style.color, 'var(--red)', 'an idle fleet with no bill is red');
__costIdle = false;
__foundState = 'none';

// Switches: a quiet provider leaves the sparkline, and hides its pill.
__off.add('ora');
ra.renderAll(gcp, aws, localFeed, ora, orch, orchNode);
deq(calls.spark.at(-1)[0].map(n => n.svc), ['gcp', 'aws', 'local'], 'a switched-off provider leaves the sparkline');
eq(els.heatLegLocal._classes.has('off'), false, 'a running local feed lights its legend');
__off.add('local');
ra.renderAll(gcp, aws, localFeed, ora, orch, orchNode);
eq(els.pillLocal._classes.has('hidden'), true, 'a switched-off local run hides its pill');
__off.delete('ora');
__off.delete('local');

console.log(`all ${t} renderall unit checks passed`);
