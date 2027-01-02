// Unit tests for the flex helpers in docs/dashboard/flex.js.
// Run: node docs/dashboard/flex.test.js
// (analysis/test_dashboard_flex_unit.py runs this file in CI). No DOM needed:
// fmtDur comes from format.js; orchEsc and the page's shared state are stubbed as
// the page provides them.
const assert = require('assert');
const fmt = require('./format.js');
Object.assign(globalThis, { fmtDur: fmt.fmtDur });
globalThis.orchEsc = s => s;
globalThis.flexOpen = new Set();
globalThis.flexNodeNames = new Set();
globalThis.flexTagOf = new Map();
globalThis.adoptedNodes = new Set();
globalThis.FEED_NODE_NAME = {};
globalThis.DEFAULT_ORCH = 'https://x/status_orchestrator.json';
globalThis.HEAT_CLUSTER = {};
globalThis.HEAT_NODE_ORDER = [];
globalThis.HEAT_SLOT_COLORS = [];
globalThis.DEFAULT_ORA_LIST = [];
globalThis.DEFAULT_AWS_LIST = [];
globalThis.lastFull = { ora: [], aws: [] };
globalThis.ORA_MARK = { 'ORA-E5-12': { cls: 'active-ora12', color: '#fecdd3' },
  'ORA-E5': { cls: 'active-ora', color: '#fb7185' } };
let refreshCalls = 0;
globalThis.refreshInstanceCounts = () => { refreshCalls++; };
globalThis.fleetFeed = null;
const NOWMS = 1800000000000, NOW_S = NOWMS / 1000;
Date.now = () => NOWMS;
const fx = require('./flex.js');

let t = 0;
function eq(actual, want, label) {
  t++;
  assert.strictEqual(actual, want, label);
}
function has(hay, needle, label) {
  t++;
  assert(hay.includes(needle), `${label}: missing ${needle} in ${hay}`);
}
function missing(hay, needle, label) {
  t++;
  assert(!hay.includes(needle), `${label}: found ${needle} in ${hay}`);
}

eq(fx.FLEX_OLD_SEC, 900, 'a silent search is old after fifteen minutes');
eq(fx.FLEX_TRIES_SHOWN, 5, 'a row shows five tries');
eq(fx.FLEX_PALETTE.length, 7, 'seven flex colours');
eq(fx.FLEET_NAME_RE.test('oci-flex-1'), true, 'a plain node name passes');
eq(fx.FLEET_NAME_RE.test('ab'), true, 'two letters pass');
eq(fx.FLEET_NAME_RE.test('a'), false, 'one letter is too short');
eq(fx.FLEET_NAME_RE.test('OCI-FLEX-1'), false, 'capitals fail');
eq(fx.FLEET_NAME_RE.test('oci_flex_1'), false, 'underscores fail');
eq(fx.FLEET_NAME_RE.test('<script>'), false, 'markup fails');
eq(fx.FLEET_NAME_RE.test(''), false, 'an empty name fails');
eq(fx.FLEET_NAME_RE.test('a'.repeat(42)), false, 'a long name fails');

eq(fx.nameHash('oci-flex-1'), fx.nameHash('oci-flex-1'), 'a hash is stable');
eq(Number.isInteger(fx.nameHash('oci-flex-1')) && fx.nameHash('oci-flex-1') >= 0, true, 'a hash is an unsigned int');
eq(fx.nameHash('oci-flex-1') === fx.nameHash('oci-flex-2'), false, 'names hash apart');

const slots = fx.flexSlots(['oci-flex-1', 'oci-flex-2', 'oci-flex-3', 'oci-flex-4', 'oci-flex-5', 'oci-flex-6']);
eq(Object.keys(slots).length, 6, 'six names get six slots');
eq(new Set(Object.values(slots)).size, 6, 'six slots are distinct');
t++;
assert.deepStrictEqual(fx.flexSlots(['oci-flex-2', 'oci-flex-1']), fx.flexSlots(['oci-flex-1', 'oci-flex-2']), 'slots ignore file order');
eq(Object.values(slots).every(i => i >= 0 && i < fx.FLEX_PALETTE.length), true, 'slots stay on the palette');
eq(Object.keys(fx.flexSlots(['a', 'a'])).length, 1, 'a repeated name gets one slot');
eq(Object.keys(fx.flexSlots([])).length, 0, 'no names, no slots');
eq(Object.keys(fx.flexSlots(['n1', 'n2', 'n3', 'n4', 'n5', 'n6', 'n7', 'n8'])).length, 8, 'an eighth name still gets a slot');

flexNodeNames.add('oci-flex-2'); flexNodeNames.add('oci-flex-1');
flexTagOf.set('oci-flex-1', 'ORA-FLEX-1'); flexTagOf.set('oci-flex-2', 'ORA-FLEX-2');
HEAT_NODE_ORDER.push('GCP', 'ORA-FLEX-1', 'ORA-FLEX-2');
HEAT_SLOT_COLORS.push('#38bdf8', '#fb7185', '#fb7185');
fx.recolourFlex();
const c1 = HEAT_CLUSTER['ORA-FLEX-1'], c2 = HEAT_CLUSTER['ORA-FLEX-2'];
eq(c1.color !== c2.color, true, 'two flex nodes recolour apart');
eq(fx.FLEX_PALETTE.includes(c1.color) && fx.FLEX_PALETTE.includes(c2.color), true, 'recoloured from the palette');
eq(c1.cls.startsWith('active-flex-'), true, 'a recoloured node keeps its class family');
eq(HEAT_SLOT_COLORS[1], c1.color, 'the heat-map slot follows the node');
eq(HEAT_SLOT_COLORS[2], c2.color, 'each slot follows its own node');

HEAT_CLUSTER['ORA-E5'] = { name: 'ORA-E5', cls: 'active-ora', color: '#fb7185' };
eq(fx.flexInk('ORA-FLEX-1'), c1.color, 'a flex tag has its own ink');
eq(fx.flexInk('ORA-E5'), null, 'a fixed tag keeps its provider colour');
eq(fx.flexInk('NOPE'), null, 'an unknown tag has no ink');
eq(fx.inkOf('ORA-FLEX-1').cls, ' node-ink', 'ink adds its class');
eq(fx.inkOf('ORA-FLEX-1').attr, ` style="--ink:${c1.color}"`, 'ink adds its property');
eq(JSON.stringify(fx.inkOf('ORA-E5')), JSON.stringify({ cls: '', attr: '' }), 'no ink is empty');
eq(fx.textOn('#ffffff'), '#0b1020', 'black on white');
eq(fx.textOn('#000000'), '#fff', 'white on black');
eq(fx.textOn('#a1e619'), '#0b1020', 'dark text on a light green');

const legend = fx.flexLegendHtml(new Set(['ORA-FLEX-1']));
has(legend, 'data-node="ORA-FLEX-1"', 'the legend names a live node');
has(legend, 'data-node="ORA-FLEX-2"', 'the legend names a quiet node');
has(legend, 'class="li off" data-node="ORA-FLEX-2"', 'a quiet node is dimmed');
missing(legend, 'class="li off" data-node="ORA-FLEX-1"', 'a live node is lit');
has(legend, `background:${c1.color}`, 'the legend paints the node colour');
has(legend, '>O-FLEX-1</span>', 'the legend shortens ORA');
has(legend, `>1</span>O-FLEX-1`, 'the legend shows the node number');
eq(flexNodeNames.size, 2, 'the legend reads the shared names');
flexNodeNames.clear(); flexTagOf.clear();
eq(fx.flexLegendHtml(new Set()), '', 'no flex nodes, no legend');
flexNodeNames.add('oci-flex-1'); flexNodeNames.add('oci-flex-2');
flexTagOf.set('oci-flex-1', 'ORA-FLEX-1'); flexTagOf.set('oci-flex-2', 'ORA-FLEX-2');

FEED_NODE_NAME.GCP = 'gcs-cent1';
adoptedNodes.add('oci-newbox');
eq(fx.knownNodeName('gcs-cent1'), true, 'a listed node is known');
eq(fx.knownNodeName('oci-newbox'), true, 'an adopted node is known');
eq(fx.knownNodeName('oci-flex-9'), false, 'a new node is not known');
eq(fx.feedUrlOfNode('oci-flex-1'), 'https://x/status_oci_flex_1.json', 'a feed file is named after its node');

const doc = { nodes: [
  { name: 'oci-flex-9', provider: 'oci', node_shape: 'flex' },
  { name: 'oci-newbox2', provider: 'OCI', node_shape: 'fixed' },
  { name: 'aws-extra', provider: 'aws' },
  { name: 'oci-flex-9', provider: 'oci', node_shape: 'flex' },
  { name: 'oci-flex-1', provider: 'oci', node_shape: 'flex' },
  { name: '<b>x</b>', provider: 'oci' },
  { name: 'gcs-cent1', provider: 'gcp' },
]};
eq(fx.adoptFleetNodes(null), false, 'no file adopts nothing');
eq(fx.adoptFleetNodes({}), false, 'a file with no nodes adopts nothing');
eq(fx.adoptFleetNodes(doc), true, 'new nodes are adopted');
eq(fx.adoptFleetNodes(doc), false, 'the same file twice adds nothing twice');
eq(DEFAULT_ORA_LIST.map(x => x.tag).join(','), 'ORA-FLEX-9,ORA-NEWBOX2', 'adopted Oracle tags in file order');
eq(DEFAULT_AWS_LIST.map(x => x.tag).join(','), 'AWS-EXTRA', 'an adopted AWS tag');
eq(FEED_NODE_NAME['ORA-FLEX-9'], 'oci-flex-9', 'an adopted tag names its node');
eq(adoptedNodes.has('aws-extra'), true, 'an adopted node is known after');
eq(flexNodeNames.has('oci-flex-9'), true, 'a flex node joins the flex names');
eq(flexNodeNames.has('oci-newbox2'), false, 'a fixed node does not');
eq(fx.FLEX_PALETTE.includes(HEAT_CLUSTER['ORA-FLEX-9'].color), true, 'an adopted flex node is recoloured from the palette');
eq(HEAT_CLUSTER['ORA-FLEX-9'].cls.startsWith('active-flex-'), true, 'an adopted flex node keeps its class family');
eq(HEAT_CLUSTER['ORA-NEWBOX2'].color, '#fb7185', 'a fixed node takes the fixed colour');
eq(HEAT_CLUSTER['AWS-EXTRA'].cls, 'active-aws1', 'an AWS node takes the AWS class');
eq(DEFAULT_ORA_LIST[0].url, 'https://x/status_oci_flex_9.json', 'an adopted node gets its feed file');
eq(lastFull.ora.length, 2, 'the Oracle snapshot grows with the list');
eq(refreshCalls, 1, 'one adoption refreshes once');

eq(fx.setFleetFeed(null), false, 'a failed read keeps the last good file');
eq(fleetFeed, null, 'nothing kept yet');
eq(fx.setFleetFeed({ nodes: [] }), true, 'an empty file is still a file');
eq(fleetFeed.nodes.length, 0, 'the last good file is kept');
eq(fx.setFleetFeed({}), false, 'a file that is not a file is refused');

eq(fx.flexShapeShort('VM.Standard.E4.Flex'), 'E4.Flex', 'a shape sheds its prefix');
eq(fx.flexShapeShort('E4.Flex'), 'E4.Flex', 'a short shape stays');
eq(fx.flexShapeShort(null), '', 'a missing shape is empty');
eq(fx.flexUsd(0.248), '$0.25/h', 'a price rounds to cents');
eq(fx.flexUsd(0), '$0.00/h', 'zero is still a price');
eq(fx.flexUsd(-1), '', 'a negative price is empty');
eq(fx.flexUsd(NaN), '', 'a missing price is empty');
eq(fx.flexUsd('x'), '', 'a word is not a price');
eq(fx.flexTryText({ vcpus: 32, ad: 1, outcome: 'no_capacity' }), '32 vCPU in domain 1: no capacity', 'a try reads as a sentence');
eq(fx.flexTryText({ outcome: 'limit' }), 'a size: over a limit', 'a try with no size still reads');
eq(fx.flexTryText({ vcpus: 64, outcome: 'bogus' }), '64 vCPU: unknown', 'an unknown outcome says so');

fleetFeed = { updated_ts: NOW_S - 30, stale_after_sec: 300, nodes: [
  { name: 'oci-flex-1', node_shape: 'flex', flex_state: 'running' },
  { name: 'oci-newbox2', node_shape: 'fixed' },
]};
eq(fx.flexNodeOf('oci-flex-1').flex_state, 'running', 'a flex name finds its entry');
eq(fx.flexNodeOf('oci-newbox2'), null, 'a fixed name finds no flex entry');
eq(fx.flexNodeOf('oci-flex-2'), null, 'a missing name finds nothing');
eq(fx.flexNodeOf('<b>x</b>'), null, 'a name that is not a name finds nothing');
eq(fx.flexNodeOf(null), null, 'no name finds nothing');
fleetFeed = null;
eq(fx.flexNodeOf('oci-flex-1'), null, 'no file finds nothing');

fleetFeed = { updated_ts: NOW_S - 30, stale_after_sec: 300 };
const running = { name: 'oci-flex-1', flex_state: 'running', flex_ts: NOW_S - 20, shape: 'VM.Standard.E4.Flex',
  vcpus: 32, memory_gb: 64, hourly_usd: 0.248, market: 'preemptible',
  flex_attempts: [{ ts: NOW_S - 100, shape: 'VM.Standard.E4.Flex', vcpus: 32, memory_gb: 64, ad: 2, hourly_usd: 0.248, outcome: 'created' }] };
const rp = fx.flexRowParts(running, null);
eq(rp.state, 'running', 'a running row is running');
has(rp.word, '<span class="flex-word flex-running">running</span>', 'a running row says so');
has(rp.more, 'Machine:</b> E4.Flex · 32 vCPU · 64 GB · $0.25/h · preemptible', 'a running row describes its machine');
eq(rp.open, false, 'details start shut');
eq(rp.oldHtml, '', 'fresh data is not old');
has(rp.more, '32 vCPU in domain 2: created', 'a running row lists its tries');
flexOpen.add('oci-flex-1');
eq(fx.flexRowParts(running, null).open, true, 'a click opens its row');
flexOpen.delete('oci-flex-1');

const searching = { name: 'oci-flex-2', flex_state: 'searching', flex_ts: NOW_S - 5,
  flex_attempts: [{ vcpus: 64, ad: 1, outcome: 'no_capacity' }, { vcpus: 32, ad: 1, outcome: 'no_capacity' }] };
const sp = fx.flexRowParts(searching, null);
has(sp.why, '2 tries refused', 'two refusals say so');
const mo = sp.more;
t++;
assert(mo.indexOf('32 vCPU in domain 1') < mo.indexOf('64 vCPU in domain 1'), 'newest try first');
const staleSearch = fx.flexRowParts({ ...searching, flex_ts: NOW_S - 3600 }, null);
has(staleSearch.oldHtml, 'old data', 'a silent search is old by its own file');
const freshRun = fx.flexRowParts(running, null);
fleetFeed = { updated_ts: NOW_S - 7200, stale_after_sec: 300 };
has(fx.flexRowParts(running, null).oldHtml, 'old data', 'a stale fleet file makes a running row old');
fleetFeed = { updated_ts: NOW_S - 30, stale_after_sec: 300 };
missing(freshRun.oldHtml, 'old data', 'a fresh running row is not old');
const off = fx.flexRowParts({ name: 'oci-flex-5', flex_state: 'off', flex_ts: NOW_S - 7200, flex_attempts: [] }, null);
eq(off.oldHtml, '', 'an off node is not old by its own file');
has(off.why, 'no machine', 'an off node has no machine');
has(off.more, 'no tries reported', 'no tries say so');
const unknown = fx.flexRowParts({ name: 'oci-flex-7' }, null);
eq(unknown.state, 'unknown', 'a missing state is unknown');
has(unknown.word, 'state unknown', 'an unknown row says so');
has(unknown.why, 'could not tell whether a machine exists', 'an unknown row does not say no machine');
missing(unknown.why, 'no machine', 'an unknown row never says no machine');
has(unknown.more, 'no status file read', 'a missing file says so');
const bogus = fx.flexRowParts({ name: 'x', flex_state: 'bogus', flex_attempts: 'no' }, null);
eq(bogus.state, 'unknown', 'a bogus state is unknown');
const held = fx.flexRowParts({ name: 'x', flex_state: 'off' }, 'stopped by me');
has(held.why, 'title="stopped by me"', 'a parked node keeps its reason');
const one = fx.flexRowParts({ name: 'x', flex_state: 'no_capacity', flex_attempts: [{ outcome: 'limit' }] }, null);
has(one.why, '1 try refused', 'one refusal reads as one try');
const reclaimed = fx.flexRowParts({ name: 'x', flex_state: 'reclaimed', shape: 'VM.Standard.E5.Flex', vcpus: 64,
  memory_gb: 64, hourly_usd: 0.51, market: 'preemptible' }, null);
has(reclaimed.more, 'Oracle took back:</b> E5.Flex · 64 vCPU · 64 GB · $0.51/h · preemptible', 'a reclaimed row names its lost machine');
const junk = fx.flexRowParts({ name: 'x', flex_state: 'running', flex_attempts: [{ outcome: 'no_capacity' }, 'junk', null, 7] }, null);
has(junk.why, '1 try refused', 'junk tries are skipped');
has(fx.flexRowParts({ name: 'x', flex_state: 'running', vcpus: 'many', hourly_usd: null }, null).more,
  'Machine:</b> details not reported', 'a machine with no fields says so');

console.log(`all ${t} flex unit checks passed`);
