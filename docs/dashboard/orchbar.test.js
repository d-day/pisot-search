// Unit tests for the orchestrator bar in docs/dashboard/orchbar.js.
// Run: node docs/dashboard/orchbar.test.js
// (analysis/test_dashboard_orchbar_unit.py runs this file in CI). The fmt*
// helpers come from format.js; everything else the bar reads from the page
// (PROVIDERS, the pill helpers, costLedger, $, document, the four lets that
// stayed in the main block) is stubbed on globalThis as the page provides it.
const assert = require('assert');
const fmt = require('./format.js');
Object.assign(globalThis, { fmtDur: fmt.fmtDur });
globalThis.PROVIDER_ALIASES = { ec2: 'aws' };
globalThis.PROVIDERS = [{ key: 'gcp' }, { key: 'aws' }, { key: 'oci' }, { key: 'local' }];
globalThis.providerName = k => 'P:' + k;
globalThis.providerOn = () => true;
globalThis.poweringOffOf = () => false;
globalThis.graceOf = () => null;
globalThis.graceSpan = () => '';
globalThis.isLive = d => !!(d && d.live);
globalThis.feedMs = d => (d && (d.updated_ms || (d.updated_ts || 0) * 1000)) || 0;
globalThis.feedHourlyUsd = () => 0.14;
globalThis.unmanagedOf = () => null;
globalThis.cpuBusyOf = () => null;
globalThis.coresText = () => '';
globalThis.feedAgeSec = () => 0;
globalThis.flexNodeOf = () => null;
globalThis.flexTagOf = new Map();
globalThis.inkOf = () => ({ cls: '', attr: '' });
globalThis.orchRowDotAttrs = () => 'class="dot live"';
globalThis.dotAttrs = () => 'class="dot live"';
globalThis.costLedger = null;
globalThis.BILLED_MAX_AGE_H = 48;
globalThis.orchExpanded = false;
globalThis.lastOrch = null;
globalThis.orchSparkHeld = false;
globalThis.nodesSlotH = 0;
const ob = require('./orchbar.js');

let t = 0;
function eq(actual, want, label) {
  t++;
  assert.strictEqual(actual, want, label);
}
function has(hay, needle, label) {
  t++;
  assert(hay.includes(needle), `${label}: missing ${needle} in ${hay}`);
}

eq(ob.orchEsc('<b>&"q"</b>'), '&lt;b&gt;&amp;&quot;q&quot;&lt;/b&gt;', 'angle brackets, ampersands and quotes escape');
eq(ob.orchEsc(null), '', 'a missing value escapes to nothing');
eq(ob.orchEsc(42), '42', 'a number stringifies');

eq(ob.orchProviderKey({ provider: 'GCP' }), 'gcp', 'a provider lowercases');
eq(ob.orchProviderKey({ provider: 'EC2' }), 'aws', 'an alias maps through');
eq(ob.orchProviderKey({}), '', 'a missing provider is empty');

eq(ob.orchHoldShort('stopped by stop.sh'), 'stop.sh', 'a stop marker shortens to its tool');
eq(ob.orchHoldShort('powered itself off: budget cap'), 'self: budget cap', 'a self-stop keeps its cause');
eq(ob.orchHoldShort('created held'), 'created held', 'an unknown reason shows as written');
eq(ob.orchHoldShort(''), '', 'no hold is empty');

eq(ob.fzSize(5), '5', 'a whole size stays whole');
eq(ob.fzSize(2.5), '2.5', 'a fractional size keeps one decimal');
eq(ob.fzHeld(26.5), '26.50', 'held data under 100 GB keeps two decimals');
eq(ob.fzHeld(150.25), '150.3', 'held data over 100 GB keeps one');
eq(ob.fzCost(0.001), '<$0.01', 'a fraction of a cent says so');
eq(ob.fzCost(1.066), '$1.07', 'a cost rounds to cents');

eq(ob.orchFrozenCell('n1'), '<span class="orch-frozen"></span>', 'no disk file yet is an empty cell');
eq(ob.applyFrozenDisks(null), false, 'no document changes nothing');
eq(ob.applyFrozenDisks({}), false, 'a document without disks changes nothing');
const fleet = { disks: { frozen: [
  { alias: 'a-snap', provider: 'aws', place: 'us-east-1', size_gb: 100, stored_gb: 26.5,
    source_node: 'aws-east1', keep_until: 'done', stored_on: '2026-12-20' },
  { alias: 'g-snap', provider: 'gcp', place: 'eu', size_gb: 50, stored_gb: 10,
    source_node: 'gcs-cent1', keep_until: 'undecided, keep' },
], rates: { aws: { usd_per_gb_month: 0.04, upper_bound: true }, gcp: { usd_per_gb_month: 0.02 } } } };
eq(ob.applyFrozenDisks(fleet), true, 'a disk file applies');
has(ob.orchFrozenCell('aws-east1'), '<b class="fz-n">🧊 1</b>', 'one frozen disk shows its ice');
has(ob.orchFrozenCell('aws-east1'), '<span class="fz-cost">≤$1.06/mo</span>', 'an upper-bound rate says so');
has(ob.orchFrozenCell('gcs-cent1'), '$0.20/mo', 'an exact rate has no ≤');
has(ob.orchFrozenCell('gcs-cent1'), 'keep-until undecided', 'an undecided keep shows');
has(ob.orchFrozenCell('nowhere'), 'no frozen disks', 'a node with none says so');

const nowS = Math.floor(Date.now() / 1000);
globalThis.costLedger = { generated_ts: nowS - 3600 };
eq(ob.costSummaryAgeH(nowS * 1000), 1, 'an hour-old summary is one hour old');
globalThis.costLedger = {};
eq(ob.costSummaryAgeH(Date.now()), null, 'no timestamp is an unknown age');
globalThis.costLedger = null;

eq(ob.orchSpentSpan({ free: true }), '<span title="Oracle Always Free: no charge, so nothing is counted">$0.00 spent</span>', 'a free node spends nothing');
eq(ob.orchSpentSpan({ name: 'n1' }), '', 'no figures is an empty cell');
globalThis.costLedger = { generated_ts: nowS - 3600, since: '2026-12-01',
  billed_by_node: { since: '2026-12-01', through: { aws: '2026-12-25' },
    nodes: { n1: { usd: 5.5, billed_usd: 5.5, cloud: 'aws', days: 3, basis: 'billed' } } } };
has(ob.orchSpentSpan({ name: 'n1' }), '$5.50<', 'a billed figure shows without (est.)');
globalThis.costLedger.generated_ts = nowS - 100 * 3600;
has(ob.orchSpentSpan({ name: 'n1' }), '⚠ 100h old', 'a stale summary says its age on the figure');
has(ob.orchSpentSpan({ name: 'n1' }), 'orch-spent-stale', 'a stale figure carries its class');
globalThis.costLedger = null;
has(ob.orchSpentSpan({ name: 'n1', spend_usd: 1.25 }), '$1.25 (est.)', 'without a ledger the model estimate shows');
has(ob.orchSpentSpan({ name: 'n1', spend_usd: 1.25 }), 'Estimated, not billed', 'the estimate says what it is');

eq(ob.orchDiskSpan(null), '', 'no feed is no disk figure');
eq(ob.orchDiskSpan({ live: false, disk: { used_gb: 8, total_gb: 100 } }), '', 'a silent feed shows nothing, never a made-up number');
has(ob.orchDiskSpan({ live: true, disk: { used_gb: 8, total_gb: 100 } }), 'disk 8/100 GB', 'a live feed shows its disk');
has(ob.orchDiskSpan({ live: true, disk: { used_gb: 90, total_gb: 100 } }), 'orch-disk low', 'a nearly full disk warns');

const live = { live: true, cpu_pct: 50, vcpus: 8, active_tasks: [{ label: 'A12 d0 L4' }] };
const row = ob.orchNodeRow({ name: 'n1', provider: 'gcp', state: 'running' }, live);
has(row, 'orch-node-row', 'a row carries its class');
has(row, '50% of 8c', 'a live row shows CPU and cores');
has(row, '$0.14/h', 'a live row shows its hourly cost');
has(row, 'A12 d0 L4', 'a live row names its task');
has(row, 'V8', 'a live row tags its vCPUs');
const parked = ob.orchNodeRow({ name: 'n2', provider: 'aws', state: 'stopped', hold: 'stopped by stop.sh' }, null);
has(parked, 'parked: stop.sh', 'a parked row says why, short');
has(parked, 'title="stopped by stop.sh"', 'the full reason stays in the tooltip');
has(parked, 'no frozen disks', 'a parked row keeps its frozen cell');
const idle = ob.orchNodeRow({ name: 'n3', provider: 'oci', state: 'running' }, { live: true });
has(idle, '>idle<', 'a live node with no task is idle');

ob.orchCpuPts.length = 0;
const T0 = 1_800_000_000_000;
ob.noteOrchCpu({ updated_ts: T0 / 1000, cpu_hist: [1, 2, 3], cpu_hist_ms: T0, cpu_step_sec: 1, cpu_pct: 3 });
eq(ob.orchCpuPts.length, 3, 'a file seeds one point per reading');
ob.noteOrchCpu({ updated_ms: T0 + 1000, cpu_pct: 9 });
eq(ob.orchCpuPts.length, 4, 'a pulse extends the line');
ob.noteOrchCpu({ updated_ms: T0 + 500, cpu_pct: 7 });
eq(ob.orchCpuPts.length, 4, 'an older pulse adds nothing');
eq(ob.ORCH_CPU_KEEP_MS, 120000, 'two minutes are kept');

eq(ob.orchBarColour(1), '#f87171', 'ratio 1 is red');
eq(ob.orchBarColour(3), '#fbbf24', 'ratio 3 is amber');
eq(ob.orchBarColour(8), '#34d399', 'ratio 8 is green');
eq(ob.orchBarColour(2), '#fa984b', 'halfway red to amber');
eq(ob.orchBarColour(undefined), '#34d399', 'no ratio is plain green');

eq(ob.orchSparkSvg([]), '', 'no points is no line');
eq(ob.orchSparkSvg([[T0, 5]]), '', 'one point is no line');
const svg = ob.orchSparkSvg([[T0 - 1000, 0], [T0, 100]], '1 parked: n2');
has(svg, '<polyline', 'two points draw a line');
has(svg, '1 parked: n2', 'the note rides in the tooltip');
has(ob.orchSparkSvg([[T0 - 1000, 0], [T0, 100]], '<script>'), '<title>', 'a hostile note still draws');
t++;
assert(!/<script/i.test(ob.orchSparkSvg([[T0 - 1000, 0], [T0, 100]], '<script>alert(1)</script>')), 'a hostile note escapes');
has(ob.orchSparkSvg([[T0 - 1000, 0], [T0, 100]], '', [{ pct: 30, ratio: 1 }]), '<rect', 'a day draws a bar');

eq(ob.orchSelfRow(null, null), '', 'no orchestrator file is no self row');
eq(ob.orchSelfRow({}, null), '', 'no host is no self row');
const self = ob.orchSelfRow({ host: 'micro', vcpus: 2, updated_ts: nowS - 10, check_interval_sec: 120,
  watchdog: { state: 'running', last_check_ts: nowS - 10 } }, { live: true });
has(self, 'micro', 'the self row names its host');
has(self, 'watchdog', 'the self row names its task');
has(self, '$0.00 spent', 'the self row is free');

function mkEl() {
  return { innerHTML: '', textContent: '', title: '', className: '', style: {}, dataset: {},
    disabled: false, offsetHeight: 30, offsetWidth: 800,
    classList: { _s: new Set(), add(c) { this._s.add(c); }, remove(c) { this._s.delete(c); },
      toggle(c, on) { (on ?? !this._s.has(c)) ? this._s.add(c) : this._s.delete(c); },
      contains(c) { return this._s.has(c); } },
    setAttribute(k, v) { this[k] = v; }, getAttribute(k) { return this[k] ?? null; },
    querySelectorAll() { return []; } };
}
const els = {};
globalThis.$ = id => els[id] || null;
globalThis.document = { activeElement: null };
els.viewBench = { classList: { contains: () => true } };
els.nodesSlot = mkEl(); els.orchNodes = mkEl(); els.sparkCard = mkEl();
els.orchNodes.innerHTML = 'rows';
els.orchNodes.className = 'hidden';
els.orchNodes.classList._s.add('hidden');
globalThis.orchExpanded = true;
globalThis.lastOrch = {};
els.orchNodes.style = {};
Object.defineProperty(els.orchNodes, 'offsetHeight', { get() {
  return els.orchNodes.style.height !== 'auto' && els.nodesSlot.style.height
    ? parseInt(els.nodesSlot.style.height) : globalThis.__rows * 30;
} });
globalThis.__rows = 1;
const seen = [];
const look = () => { ob.syncNodesSlot(); seen.push([els.nodesSlot.style.height, els.orchNodes.offsetHeight]); };
look(); globalThis.__rows = 9; look(); globalThis.__rows = 4; look();
globalThis.orchExpanded = false; look();
globalThis.__rows = 12; globalThis.orchExpanded = true; look();
eq(JSON.stringify(seen), JSON.stringify([['', 30], ['', 270], ['', 120], ['120px', 120], ['', 360]]),
  'the open list is as tall as its rows, and the chart keeps that height when it closes');

els.orchBar = mkEl(); els.orchState = mkEl(); els.orchExpand = mkEl();
els.orchSpark = mkEl(); els.orchNodes = mkEl();
globalThis.orchExpanded = false;
ob.renderOrch(null);
has(els.orchState.innerHTML, 'watchdog not set up', 'no file says so');
eq(els.orchExpand.disabled, true, 'no file disables Nodes');
eq(els.orchSpark.classList.contains('hidden'), true, 'no file hides the line');
eq(globalThis.lastOrch, null, 'no file clears the last feed');
ob.orchCpuPts.length = 0;
const feed = { updated_ts: nowS - 30, host: 'micro', check_interval_sec: 120,
  cpu_hist: [1, 2, 3], cpu_hist_ms: Date.now(), cpu_step_sec: 1, cpu_pct: 3,
  watchdog: { state: 'running', last_check_ts: nowS - 30 },
  nodes: [{ name: 'n1', provider: 'gcp', state: 'running' },
          { name: 'n2', provider: 'aws', state: 'stopped', hold: 'stopped by stop.sh' }],
  alerts: [] };
globalThis.orchExpanded = true;
ob.renderOrch(feed, { n1: live });
has(els.orchBar.title, 'Orchestrator micro', 'the bar tooltips its host');
has(els.orchState.innerHTML, '1/2 up', 'the bar counts nodes up');
has(els.orchState.innerHTML, '1 parked', 'the bar counts parked nodes');
has(els.orchNodes.innerHTML, 'n1', 'the open list shows the running node');
has(els.orchNodes.innerHTML, 'parked: stop.sh', 'the open list shows the parked reason');
has(els.orchNodes.innerHTML, 'micro', 'the open list leads with the orchestrator itself');
eq(els.orchExpand.textContent, 'Nodes ▴', 'the open button points up');
has(els.orchSpark.innerHTML, '<svg', 'CPU history draws the line');
eq(globalThis.lastOrch, feed, 'the feed is kept for the next redraw');

console.log(`all ${t} orchbar unit checks passed`);
