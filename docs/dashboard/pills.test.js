// Unit tests for the provider-pills helpers in docs/dashboard/pills.js.
// Run: node docs/dashboard/pills.test.js
// (analysis/test_dashboard_pills_unit.py runs this file in CI). The page's switch sets,
// feed constants and DOM are stubbed on globalThis, as the page provides them at call time.
const assert = require('assert');
const fmt = require('./format.js');
const stored = {};
globalThis.localStorage = { getItem: k => stored[k] ?? null, setItem: (k, v) => { stored[k] = String(v); } };
const els = new Map();
function mkEl() {
  const classes = new Set();
  return { innerHTML: '', textContent: '', title: '', className: '', checked: false,
    style: { setProperty(k, v) { this[k] = v; } }, dataset: {},
    parentElement: { classList: { toggle: (c, on) => (on ? classes.add('p:' + c) : classes.delete('p:' + c)) } },
    classList: { add: c => classes.add(c), remove: c => classes.delete(c),
      toggle: (c, on) => (on ?? !classes.has(c) ? classes.add(c) : classes.delete(c)),
      contains: c => classes.has(c) },
    offsetWidth: 1, __classes: classes };
}
globalThis.document = { getElementById: id => els.get(id) || null };
Object.assign(globalThis, {
  fmtDur: fmt.fmtDur,
  PROVIDERS: [{ key: 'gcp', prefix: 'Gcp' }, { key: 'aws', prefix: 'Aws' },
    { key: 'ora', prefix: 'Ora' }, { key: 'local', prefix: 'Local' }],
  PROVIDER_ALIASES: { oracle: 'ora', oci: 'ora', orb: 'ora', google: 'gcp', amazon: 'aws', pc: 'local' },
  disabledProviders: new Set(), configOff: new Set(), userHid: new Set(), hiddenWarnings: new Map(),
  params: new URLSearchParams(''),
  NO_MACHINE: ['none', 'terminated'],
  POLL_MS: 1000, FROZEN_MS: 10 * 60000, frozenTrack: {}, frozenSavedAt: 0,
  LIVE_SEC_FIXED: null, MISSED_PUBLISHES: 5, TEST_CLEAR_MS: 30 * 1000,
  RELAY_PARAM: null, RELAY_RE: /^wss?:\/\/[A-Za-z0-9.-]+(:\d+)?(\/[A-Za-z0-9._-]+)*\/ws$/,
  IDLE_BELOW_CPU_PCT: 2, POWERING_OFF_TRUST_SEC: 900, GRACE_TRUST_SEC: 120, HIST_MAX: 60,
  N_INSTANCES: { gcp: 1, aws: 3, ora: 4, local: 1 },
  DEFAULT_AWS_LIST: [{}, {}, {}], DEFAULT_ORA_LIST: [{}, {}, {}, {}],
  dotBeats: {}, beatPhase: () => null,
});
const pills = require('./pills.js');

let t = 0;
function eq(actual, want, label) {
  t++;
  assert.strictEqual(actual, want, label);
}
function has(hay, needle, label) {
  t++;
  assert(hay.includes(needle), `${label}: missing ${needle} in ${hay}`);
}
const NOW = Date.now();
const feed = (ageSec, extra) => Object.assign(
  { updated_ms: NOW - ageSec * 1000, updated_ts: Math.floor((NOW - ageSec * 1000) / 1000) }, extra || {});

els.set('thing', mkEl());
eq(pills.$('thing'), els.get('thing'), 'a known id finds its element');
eq(pills.$('missing'), null, 'an unknown id finds nothing');

const htmlEl = mkEl();
pills.patchHtml(htmlEl, '<b>x</b>');
eq(htmlEl.innerHTML, '<b>x</b>', 'html is written');
htmlEl.innerHTML = 'tampered';
pills.patchHtml(htmlEl, '<b>x</b>');
eq(htmlEl.innerHTML, 'tampered', 'the same html is not written twice');
pills.patchHtml(null, 'x');
t++;
const textEl = mkEl();
pills.setText(textEl, 'hi');
eq(textEl.textContent, 'hi', 'text is written');
pills.setText(null, 'x');
t++;

eq([...pills.parseDisabledProviders('ora')].join(','), 'ora', 'ora parses');
eq([...pills.parseDisabledProviders('oracle,aws')].sort().join(','), 'aws,ora', 'old names mean their provider');
eq([...pills.parseDisabledProviders('OCI, google, pc')].sort().join(','), 'gcp,local,ora', 'cases and aliases fold');
eq([...pills.parseDisabledProviders('')].join(','), '', 'empty parses to nothing');
eq([...pills.parseDisabledProviders(null)].join(','), '', 'missing parses to nothing');
eq([...pills.parseDisabledProviders('bogus')].join(','), '', 'an unknown word parses to nothing');

globalThis.configOff = new Set(['ora']);
const fleet = states => ({ nodes: states.map((s, i) => ({ name: 'oci-x' + i, provider: 'oci', state: s })) });
eq(pills.applyConfiguredOracle(fleet(['stopped'])), true, 'a stopped Oracle machine switches ORA on');
eq(globalThis.configOff.has('ora'), false, 'ORA is no longer off');
globalThis.configOff = new Set(['ora']);
eq(pills.applyConfiguredOracle(fleet(['terminated', 'none'])), false, 'deleted machines leave ORA off');
eq(pills.applyConfiguredOracle({ nodes: [{ provider: 'oci', state: 'running', takes_jobs: false }] }), false, 'a node that takes no jobs does not count');
eq(pills.applyConfiguredOracle({ nodes: [] }), false, 'no nodes leave ORA off');
eq(pills.applyConfiguredOracle(null), false, 'no file leaves ORA off');

globalThis.disabledProviders = new Set(['aws']);
globalThis.configOff = new Set(['aws']);
globalThis.userHid = new Set(['aws']);
pills.setUserSwitch('aws', true);
eq(globalThis.disabledProviders.has('aws'), false, 'switching on clears the off set');
eq(globalThis.userHid.has('aws'), false, 'switching on clears the hand-hidden mark');
pills.setUserSwitch('gcp', false);
eq(globalThis.disabledProviders.has('gcp'), true, 'switching off adds to the off set');
eq(globalThis.userHid.has('gcp'), true, 'switching off marks it hand-hidden');

globalThis.disabledProviders = new Set(['aws']);
globalThis.configOff = new Set(['ora']);
eq(pills.providerOn('gcp'), true, 'a provider on by default is on');
eq(pills.providerOn('aws'), false, 'a disabled provider is off');
eq(pills.providerOn('ora'), false, 'a configured-off provider is off');

for (const p of ['Gcp', 'Aws', 'Ora', 'Local']) { els.set('pill' + p, mkEl()); els.set('sw' + p, mkEl()); }
pills.applyProviderSwitches();
eq(els.get('pillAws').__classes.has('hidden'), true, 'an off provider hides its pill');
eq(els.get('pillGcp').__classes.has('hidden'), false, 'an on provider shows its pill');
eq(els.get('swAws').checked, false, 'an off switch reads off');
eq(els.get('swGcp').checked, true, 'an on switch reads on');

eq(pills.providerName('gcp'), 'GCP', 'a provider name is upper case');

const orch = nodes => ({ updated_ts: Date.now() / 1000 - 30, check_interval_sec: 120, nodes });
eq([...pills.orchRunning(orch([{ state: 'running', provider: 'oci' }]))].join(','), 'ora', 'a running Oracle node is ORA');
eq(pills.orchRunning(orch([{ state: 'stopped', provider: 'oci' }])).size, 0, 'a stopped node counts for nothing');
eq(pills.orchRunning({ updated_ts: Date.now() / 1000 - 10000, check_interval_sec: 120,
  nodes: [{ state: 'running', provider: 'oci' }] }).size, 0, 'a stale orchestrator counts for nothing');
eq(pills.orchRunning(null).size, 0, 'no orchestrator counts for nothing');

els.set('hiddenWarn', mkEl());
globalThis.hiddenWarnings = new Map();
pills.renderHiddenWarning();
eq(els.get('hiddenWarn').className, 'found-banner alarm hidden', 'no warnings hide the banner');
globalThis.hiddenWarnings = new Map([['aws', '1/3 up (32 vCPUs)']]);
pills.renderHiddenWarning();
has(els.get('hiddenWarn').innerHTML, 'AWS was hidden while running', 'the banner names its provider');
has(els.get('hiddenWarn').innerHTML, 'data-dismiss-warn', 'the banner can be dismissed');

globalThis.disabledProviders = new Set(['aws']);
globalThis.configOff = new Set();
globalThis.userHid = new Set();
globalThis.hiddenWarnings = new Map();
pills.unhideRunningProviders({ aws: feed(1, { publish_interval_sec: 1 }) }, null);
eq(globalThis.disabledProviders.has('aws'), false, 'a live feed switches its provider back on');
eq(globalThis.hiddenWarnings.size, 0, 'nothing hidden by hand means no banner');
eq(stored.pisotDisabledProviders, '[]', 'the switch-back is saved');
globalThis.disabledProviders = new Set(['ora']);
globalThis.userHid = new Set(['ora']);
globalThis.hiddenWarnings = new Map();
pills.unhideRunningProviders({ ora: null }, orch([{ state: 'running', provider: 'oci' }]));
eq(globalThis.disabledProviders.has('ora'), false, 'the orchestrator switches a running provider back on');
eq(globalThis.hiddenWarnings.get('ora'), 'the orchestrator lists it as running', 'a hand-hidden provider gets its reason');
globalThis.disabledProviders = new Set(['gcp']);
pills.unhideRunningProviders({ gcp: feed(400, { publish_interval_sec: 30 }) }, null);
eq(globalThis.disabledProviders.has('gcp'), true, 'a stale feed stays off');

const row = { svc: 'aws', svcTag: 'AWS-E2', label: 'B13 d1 L6', nodes: 100, done: 10, total: 20 };
let ft = 1000000000000;
globalThis.POLL_MS = 10000;   // 10 s polls, as in test_dashboard_labels.py
eq(pills.frozenMinsFor(row, ft), 0, 'a first sighting is not frozen');
for (let i = 0; i < 66; i++) { ft += 10000; pills.frozenMinsFor(row, ft); }
t++;
eq(pills.frozenMinsFor(row, ft) >= 10, true, 'eleven still minutes freeze the row');
ft += 617 * 60000;
eq(pills.frozenMinsFor(row, ft) < 20, true, 'an offline gap adds nothing');
row.nodes = 200;
eq(pills.frozenMinsFor(row, ft + 10000), 0, 'a changed signature resets the timer');
globalThis.POLL_MS = 1000;

eq(pills.liveSecFor(feed(0, { publish_interval_sec: 1, publish_period_sec: 1.1 })), 10, 'a 1 s feed stays live 10 s');
eq(pills.liveSecFor(feed(0, { publish_interval_sec: 1, publish_period_sec: 3 })), 15, 'a slow uploader is judged by its period');
eq(pills.liveSecFor({ updated_ts: NOW / 1000 }), 150, 'an old feed keeps the 150 s window');
eq(pills.liveSecFor({ updated_ts: NOW / 1000, check_interval_sec: 120 }), 600, 'the orchestrator gets five checks');
eq(pills.liveSecFor(null), 150, 'no feed keeps the default window');
globalThis.LIVE_SEC_FIXED = 40;
eq(pills.liveSecFor(feed(0)), 40, 'the URL override wins');
globalThis.LIVE_SEC_FIXED = null;

eq(pills.feedMs({ updated_ms: 7 }), 7, 'a millisecond stamp reads as-is');
eq(pills.feedMs({ updated_ts: 7 }), 7000, 'a second stamp reads in milliseconds');
eq(pills.feedMs(null), 0, 'no feed has no stamp');
eq(pills.feedAgeSec(feed(5)) >= 5 && pills.feedAgeSec(feed(5)) < 60, true, 'a feed age reads in seconds');
eq(pills.feedAgeSec(null), null, 'no feed has no age');
eq(pills.liveUntilMs(null), 0, 'no feed has no window');
eq(pills.liveUntilMs({ _liveUntilMs: 123 }), 123, 'a merged window reads back');
eq(pills.isLive(feed(9, { publish_interval_sec: 1 })), true, 'a fresh feed is live');
eq(pills.isLive(feed(400, { publish_interval_sec: 30 })), false, 'an old feed is stale');
eq(pills.isLive(null), false, 'no feed is not live');

eq(pills.runningLocal(feed(400, { publish_interval_sec: 30 })), null, 'a stale run is not running');
const running = feed(1, { publish_interval_sec: 1 });
eq(pills.runningLocal(running), running, 'a live feed with no run is running');
eq(pills.runningLocal(feed(1, { publish_interval_sec: 1, test_run: { ended: true } })), null, 'an ended run is not running');
eq(pills.runningLocal(feed(1, { publish_interval_sec: 1,
  test_run: { finished_ts: Date.now() / 1000 - 3600 } })), null, 'a run finished an hour ago is not running');

eq(pills.feedIdOf('https://b.s3.us-east-2.amazonaws.com/status_aws_east2.json'), 'status_aws_east2', 'a feed id is its file stem');
eq(pills.feedIdOf('https://b/x/status_gcs_cent1.json?y=1'), 'status_gcs_cent1', 'a query string is stripped');
eq(pills.relayUrlFrom([null, { pulse_url: 'wss://relay.example.dev/ws' }]), 'wss://relay.example.dev/ws', 'the relay address comes from the feeds');
eq(pills.relayUrlFrom([{ pulse_url: 'javascript:alert(1)' }]), null, 'a bad scheme is refused');
eq(pills.relayUrlFrom([{}]), null, 'no address is nothing');
globalThis.RELAY_PARAM = 'wss://param.example.dev/ws';
eq(pills.relayUrlFrom([{}]), 'wss://param.example.dev/ws', 'the URL parameter wins');
globalThis.RELAY_PARAM = null;

const full = feed(20, { publish_interval_sec: 30, coverage_cells: [1], active_tasks: ['old'] });
const pulse = feed(1, { publish_interval_sec: 1, active_tasks: ['new'] });
eq(pills.withPulse(full, null), full, 'no pulse leaves the file alone');
const merged = pills.withPulse(full, pulse);
eq(merged.active_tasks.join(','), 'new', 'the newer pulse wins');
eq(merged.coverage_cells.join(','), '1', 'the heavy part rides from the file');
eq(pills.isLive(merged), true, 'the merged feed is live');
const nodeMerge = pills.withPulse({ ...full, nodes: [{ name: 'n1', state: 'running' }] },
  { ...pulse, nodes: [{ n: 'n1', s: 'stopped', c: 12.5, j: 'job-1' }] });
eq(nodeMerge.nodes[0].state, 'stopped', 'the pulse moves a node state');
eq(nodeMerge.nodes[0].pulse_cpu_pct, 12.5, 'the pulse carries CPU');
eq(nodeMerge.nodes[0].pulse_task, 'job-1', 'the pulse names the task');
const kept = pills.withPulse({ ...full, test_run: { id: 'r', about: 'words' } },
  { ...pulse, test_run: { id: 'r' } });
eq(kept.test_run.about, 'words', 'the run keeps its about text');

eq(pills.fullPollMs([{ publish_interval_sec: 30 }]), 10000, 'a slow feed polls at the cap');
eq(pills.fullPollMs([{ publish_interval_sec: 1 }, { publish_interval_sec: 30 }]), 1000, 'a fast feed polls at the floor');
eq(pills.fullPollMs([{}]), 10000, 'an old feed polls at the cap');
eq(pills.fullPollMs([]), 10000, 'no feed polls at the cap');

const busy = cores => ({ unmanaged: { state: 'busy', cores, since_ts: 100 } });
eq(pills.unmanagedOf(busy(15.2)).cores, 15.2, 'a busy node reads its cores');
for (const d of [null, {}, { unmanaged: { state: 'none', cores: 0.1 } },
    { unmanaged: { state: 'busy', cores: null } }, { unmanaged: { state: 'busy', cores: 'lots' } }]) {
  t++;
  assert.strictEqual(pills.unmanagedOf(d), null, JSON.stringify(d));
}
eq(pills.cpuBusyOf({ cpu_pct: 71.5, vcpus: 24 }).estimated, true, 'a hot CPU is an estimated busy');
eq(Math.abs(pills.cpuBusyOf({ cpu_pct: 71.5, vcpus: 24 }).cores - 17.16) < 0.01, true, 'the estimate scales by vCPUs');
eq(pills.cpuBusyOf({ cpu_pct: 1.9, vcpus: 24 }), null, 'a still CPU is not busy');
eq(pills.cpuBusyOf({ cpu_pct: null, vcpus: 24 }), null, 'no reading is not busy');
const um = pills.mergeUnmanaged([busy(10), busy(5.5), { unmanaged: { state: 'none', cores: 0 } }]);
eq(um.cores, 15.5, 'merged feeds add their cores');
eq(pills.mergeUnmanaged([{ unmanaged: { state: 'none', cores: 0.2 } }, {}]).state, 'none', 'all quiet reads none');
eq(pills.mergeUnmanaged([{}, {}]).state, 'unknown', 'no news reads unknown');

const runNode = { state: 'running' };
eq(pills.poweringOffOf(feed(1, { powering_off: true }), runNode), true, 'a fresh mark with a running node is powering off');
eq(pills.poweringOffOf(feed(1000, { powering_off: true }), runNode), false, 'an old mark says nothing');
eq(pills.poweringOffOf(feed(1, { powering_off: true }), { state: 'stopped' }), false, 'a stopped node is not powering off');
eq(pills.poweringOffOf(feed(1), runNode), false, 'no mark is not powering off');

eq(pills.coresText({ cores: 15.2 }), '15 cores', 'cores read plainly');
eq(pills.coresText({ cores: 1.44 }), '1.4 cores', 'few cores keep a decimal');
eq(pills.coresText({ cores: 17.16, estimated: true }), '~17 cores', 'an estimate wears its tilde');
eq(pills.coresText({ cores: null }), 'busy', 'unknown cores read busy');

const until = Math.floor(Date.now() / 1000) + 90;
eq(pills.graceOf(feed(1, { grace_until: until }), runNode).until, until, 'a countdown reads its end');
eq(pills.graceOf(feed(1, { grace_stay: true }), runNode).stay, true, 'a stay_up file pauses the countdown');
eq(pills.graceOf(feed(200, { grace_until: until }), runNode), null, 'a silent feed says nothing about grace');
eq(pills.graceOf(feed(1, { grace_until: until }), { state: 'stopped' }), null, 'a stopped node has no grace');
eq(pills.graceOf(feed(1, { grace_until: Math.floor(Date.now() / 1000) - 10 }), runNode), null, 'a passed deadline is no grace');
eq(pills.graceClock(until).length >= 4, true, 'a countdown clocks');
has(pills.graceSpan({ stay: true }), 'grace · paused', 'a paused countdown says so');
has(pills.graceSpan({ until }), `data-until="${until}"`, 'a countdown carries its end for the ticker');

globalThis.N_INSTANCES = { gcp: 1, aws: 0, ora: 0, local: 1 };
globalThis.DEFAULT_AWS_LIST = [{}, {}, {}];
globalThis.DEFAULT_ORA_LIST = [{}, {}];
pills.refreshInstanceCounts();
eq(globalThis.N_INSTANCES.aws, 3, 'AWS counts its feeds');
eq(globalThis.N_INSTANCES.ora, 2, 'ORA counts its feeds');
globalThis.N_INSTANCES = { gcp: 1, aws: 3, ora: 4, local: 1 };

eq(pills.runningText('aws', feed(1, { publish_interval_sec: 1, vcpus: 32 })), '1/3 up (32 vCPUs)', 'a live feed reads its count');
eq(pills.runningText('aws', feed(400, { publish_interval_sec: 30, vcpus: 32 })), '0/3 up (0 vCPUs)', 'a stale feed reads zero');
eq(pills.runningText('aws', null), '0/3 up (0 vCPUs)', 'no feed reads zero');

const liveHist = [{ ts: 1, nps: 5, cpu: 1 }];
eq(pills.historyToNow(feed(1, { publish_interval_sec: 1, history: liveHist })), liveHist, 'a live chart reads as-is');
eq(pills.historyToNow({}).length, 0, 'no chart is empty');
const padded = pills.historyToNow({ updated_ms: NOW - 3600000, updated_ts: NOW / 1000 - 3600,
  publish_interval_sec: 30, history: [{ ts: NOW / 1000 - 3600, nps: 2, cpu: 1 }] });
eq(padded.length > 1 && padded[padded.length - 1].nps, 0, 'a stale chart pads zeros to now');

for (const id of ['dotGcp', 'statusGcp', 'pillGcp']) els.set(id, mkEl());
pills.renderServicePill('Gcp', null);
eq(els.get('statusGcp').textContent, 'GCP: Offline', 'no feed reads offline');
eq(els.get('pillGcp').title, 'GCP: offline · 0/1 up (0 vCPUs)', 'an offline pill words its title');
pills.renderServicePill('Gcp', feed(2, { publish_interval_sec: 1, vcpus: 32, cpu_pct: 90 }));
has(els.get('statusGcp').textContent, 'GCP: LIVE', 'a live feed reads live');
has(els.get('pillGcp').title, 'CPU 90%', 'a live pill shows CPU');
eq(els.get('pillGcp').style['--cpu'], 90, 'a live pill sets its ring');
pills.renderServicePill('Gcp', feed(400, { publish_interval_sec: 30, vcpus: 32 }));
has(els.get('statusGcp').textContent, 'GCP: STALE', 'an old feed reads stale');

console.log(`all ${t} pills unit checks passed`);
