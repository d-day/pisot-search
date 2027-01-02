// Unit tests for the boot, polling and render loop in docs/dashboard/bootloop.js.
// Run: node docs/dashboard/bootloop.test.js
// (analysis/test_dashboard_bootloop_unit.py runs this file in CI). The page's shared
// state (lastFull, the relay lets, drawn, resuming, ...) is stubbed on globalThis, as the
// page provides it when the loop runs; this file's own lets are driven with __bootState.
const assert = require('assert');
let NOW = 1_800_000_000_000;
const RealDate = Date;
globalThis.Date = class extends RealDate {
  constructor(...a) { super(...(a.length ? a : [NOW])); }
  static now() { return NOW; }
  static parse(s) { return RealDate.parse(s); }
};
const cls = () => { const s = new Set(); return { add: c => s.add(c), remove: c => s.delete(c),
  toggle: (c, on) => ((on ?? !s.has(c)) ? s.add(c) : s.delete(c)), contains: c => s.has(c) }; };
const mkEl = () => ({ innerHTML: '', textContent: '', title: '', classList: cls(), attrs: {},
  setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k] ?? null; } });
const els = { simHost: mkEl(), viewLive: mkEl(), viewBench: mkEl(), btnLive: mkEl(), btnBench: mkEl() };
globalThis.document = { title: 'Pisot dashboard', hidden: false,
  lastModified: 'Mon, 01 Jan 2026 00:00:00 GMT', getElementById: id => els[id] || null };
globalThis.$ = id => globalThis.document.getElementById(id);
const store = {};
globalThis.localStorage = { getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = String(v); } };
const session = {};
globalThis.sessionStorage = { getItem: k => session[k] ?? null, setItem: (k, v) => { session[k] = String(v); } };
const timers = [];
globalThis.setTimeout = (fn, ms) => { timers.push({ fn, ms }); return timers.length; };
globalThis.WebSocket = class {
  constructor(url) { this.url = url; this.readyState = 1; this.closed = false; globalThis.WebSocket.last = this; }
  close() { this.closed = true; }
};
const calls = { renderAll: [], pace: [], ddbHeard: [], tourButton: 0, syncNodes: 0 };
Object.assign(globalThis, { relayWs: null, relayUrl: null, relayRetryMs: 2000, relayTimer: null,
  drawn: true, resuming: false, pollStartedAt: 0, jobsAt: 0, certRowsAt: 0, tourRows: null,
  lastFull: { gcp: null, local: null, orch: null, orchNode: null, aws: [], ora: [] },
  JOBS_POLL_MS: 60000, JOBS_STATUS: 'jobs', FLEET_FEED: 'fleet', FLEET_FETCH_MS: 1500,
  SRC_GCP: 'gcp', DEFAULT_LOCAL: 'local', DEFAULT_ORCH: 'orch', DEFAULT_ORCH_NODE: 'orchnode',
  DDB_STATUS: 'ddb', COST_SUMMARY: 'cost', BILLED_SUMMARY: 'billed',
  DDB_POOL: [{ url: 'ddb1' }, { url: 'ddb2', table: 't2' }],
  DEFAULT_AWS_LIST: [{ tag: 'AWS-E1', url: 'a1' }], DEFAULT_ORA_LIST: [{ tag: 'ORA-E5', url: 'o5' }],
  syncNodesSlot: () => { calls.syncNodes++; }, askRelay: () => {}, fetchOpt: async () => null,
  feedIdOf: u => 'id:' + u, feedMs: d => (d && d.updated_ms) || 0,
  withPulse: (d, p) => (p ? { ...d, pulsed: true } : d),
  mergeAwsFeeds: a => a, mergeOraFeeds: o => o, renderAll: (...a) => { calls.renderAll.push(a); },
  setDdbStatus: () => {}, applyConfiguredOracle: () => {}, setFleetFeed: () => {},
  setJobsStatus: () => {}, setTestNotes: () => {}, setBilledData: () => {},
  applyFrozenDisks: () => {}, certifiedRowsMap: () => new Map([['r', 1]]),
  undecidedRowsMap: () => new Map(), tourButton: () => { calls.tourButton++; },
  relayUrlFrom: () => null, paceBeat: pl => { calls.pace.push(pl); },
  ddbHeard: m => { calls.ddbHeard.push(m); }, fullPollMs: () => 60000 });
const bl = require('./bootloop.js');

let t = 0;
function eq(actual, want, label) {
  t++;
  assert.strictEqual(actual, want, label);
}
function resetLoop() {
  bl.__bootState({ fullAt: 0, lastRender: 0, renderQueued: false, polling: false, touching: false,
    lastScrollAt: -Infinity, scrollHeldSince: 0, simCtl: null, realFull: null });
  bl.pulses.clear();
  bl.scrollStats.deferred = 0; bl.scrollStats.longestMs = 0;
  timers.length = 0;
  Object.assign(globalThis, { relayWs: null, relayUrl: null, relayRetryMs: 2000, relayTimer: null,
    drawn: true, resuming: false, pollStartedAt: 0, jobsAt: 0, certRowsAt: 0, tourRows: null,
    lastFull: { gcp: null, local: null, orch: null, orchNode: null, aws: [], ora: [] } });
  delete globalThis.costLedger; delete globalThis.certifiedRows; delete globalThis.undecidedRows;
  calls.renderAll.length = 0; calls.pace.length = 0; calls.ddbHeard.length = 0;
  calls.tourButton = 0; calls.syncNodes = 0;
  globalThis.document.hidden = false;
}

resetLoop();
eq(bl.scrollBusy(), false, 'a quiet page is not busy');
bl.noteScroll();
eq(bl.scrollBusy(), true, 'a scroll holds the next redraw');
eq(bl.scrollStats.deferred, 1, 'the hold is counted');
NOW += 400;
eq(bl.scrollBusy(), false, '350 ms after the last scroll the page has settled');
eq(bl.__bootState().scrollHeldSince, 0, 'settling clears the hold clock');
bl.__bootState({ touching: true });
eq(bl.scrollBusy(), true, 'a finger on the page holds redraws');
NOW += 9500;
eq(bl.scrollBusy(), true, '9.5 s under a finger is still held');
eq(bl.scrollStats.longestMs >= 9500, true, 'the longest hold is measured');
NOW += 1500;
eq(bl.scrollBusy(), false, 'after 10 s the hold frees the page');

resetLoop();
eq(bl.holdRender(), false, 'quiet and idle: nothing holds the redraw');
bl.__bootState({ touching: true });
eq(bl.holdRender(), true, 'a finger holds through the gate');
resetLoop();
Object.assign(globalThis, { drawn: false, pollStartedAt: NOW });
bl.__bootState({ polling: true });
eq(bl.holdRender(), true, 'a first poll in flight holds the first draw');
NOW += 9000;
eq(bl.holdRender(), false, 'a hung poll frees the page after 8 s');
resetLoop();
bl.__bootState({ polling: true });
eq(bl.holdRender(), false, 'mid-visit a poll in flight holds nothing');

resetLoop();
bl.scheduleRender();
eq(timers.length, 1, 'a redraw is asked once');
bl.scheduleRender();
eq(timers.length, 1, 'a second ask while one is queued is dropped');
eq(bl.__bootState().renderQueued, true, 'the queue flag is set');
timers.splice(0).forEach(x => x.fn());
eq(calls.renderAll.length, 1, 'the queued redraw draws');
eq(bl.__bootState().renderQueued, false, 'the queue clears when the redraw runs');
globalThis.document.hidden = true;
bl.scheduleRender();
eq(timers.length, 0, 'a hidden tab queues nothing');
globalThis.document.hidden = false;
bl.__bootState({ touching: true });
bl.scheduleRender();
eq(timers.length, 0, 'a held page queues nothing');

resetLoop();
bl.retryRelay();
eq(timers.length, 1, 'a retry is queued');
eq(timers[0].ms, 2000, 'the first retry waits 2 s');
eq(globalThis.relayRetryMs, 4000, 'and the next wait doubles');
timers.splice(0).forEach(x => x.fn());
eq(globalThis.relayTimer, null, 'the timer clears when it fires');
bl.retryRelay();
eq(timers[0].ms, 4000, 'the wait doubles again');
globalThis.relayRetryMs = 60000;
globalThis.relayTimer = null;
bl.retryRelay();
eq(globalThis.relayRetryMs, 60000, 'the wait caps at a minute');
globalThis.relayTimer = 99;
const queued = timers.length;
bl.retryRelay();
eq(timers.length, queued, 'a queued retry is not queued again');

resetLoop();
bl.ensureRelay(null);
eq(globalThis.WebSocket.last, undefined, 'no address: no socket');
bl.ensureRelay('wss://r.test/ws');
const ws = globalThis.WebSocket.last;
eq(ws && ws.url, 'wss://r.test/ws', 'the socket opens');
eq(store['pisot.relay'], 'wss://r.test/ws', 'the address is kept for the next visit');
eq(globalThis.relayUrl, 'wss://r.test/ws', 'and remembered');
bl.ensureRelay('wss://r.test/ws');
eq(globalThis.WebSocket.last, ws, 'the same open socket is kept');
ws.onopen();
eq(globalThis.relayRetryMs, 2000, 'an open socket resets the wait');
ws.onmessage({ data: 'not json' });
eq(calls.pace.length, 0, 'garbage is ignored');
ws.onmessage({ data: JSON.stringify({ snapshot: true }) });
eq(store['pisot.snapshot'], 'https://r.test/snapshot', 'a snapshot relay is remembered');
ws.onmessage({ data: JSON.stringify({ ddb_set: { table: 't', actual: 5 } }) });
eq(calls.ddbHeard.length, 1, 'a table size is handed over');
ws.onmessage({ data: JSON.stringify({ feed: 'id:gcp', updated_ms: NOW }) });
eq(bl.pulses.get('id:gcp').updated_ms, NOW, 'a pulse is kept by feed');
eq(calls.pace.length, 1, 'a pulse is paced');
eq(timers.length, 1, 'a pulse asks for a redraw');
ws.onmessage({ data: JSON.stringify({ feed: 'id:gcp', updated_ms: NOW - 1000 }) });
eq(bl.pulses.get('id:gcp').updated_ms, NOW, 'an older pulse does not rewind');
ws.onclose();
eq(globalThis.relayWs, null, 'a closed socket is forgotten');
eq(timers.length, 2, 'a closed socket queues a retry');

resetLoop();
eq(bl.simOn(), false, 'the switch starts off');
const frame = { gcp: { sim: 1 }, orch: { sim: 2 }, aws: { 'AWS-E1': { sim: 3 } } };
bl.__bootState({ simCtl: { state: { on: true }, current: () => frame } });
eq(bl.simOn(), true, 'the switch reads as on');
const real = globalThis.lastFull;
bl.simToggled(true);
eq(globalThis.document.title, 'SIMULATED · Pisot dashboard', 'the tab says simulated');
eq(bl.__bootState().realFull, real, 'the real feeds are parked while simulating');
eq(globalThis.lastFull.gcp, frame.gcp, 'the simulated feed replaces the real one');
assert.deepStrictEqual(globalThis.lastFull.aws, [{ tag: 'AWS-E1', data: frame.aws['AWS-E1'] }]);
t++;
bl.simToggled(false);
eq(globalThis.document.title, 'Pisot dashboard', 'switching off restores the tab title');
eq(globalThis.lastFull, real, 'switching off restores the real feeds');
eq(bl.__bootState().realFull, null, 'switching off drops the parked copy');
eq(bl.__bootState().fullAt, 0, 'a fresh poll follows');
eq(calls.renderAll.length, 2, 'each switch draws');

resetLoop();
globalThis.lastFull = { gcp: { g: 1 }, local: { l: 1 }, orch: { o: 1 }, orchNode: { n: 1 },
  aws: [{ tag: 'AWS-E1', data: { a: 1 } }], ora: [{ tag: 'ORA-E5', data: null }] };
bl.pulses.set('id:gcp', { feed: 'id:gcp', updated_ms: NOW });
bl.render();
eq(calls.renderAll.length, 1, 'render draws once');
eq(calls.renderAll[0][0].pulsed, true, 'the relay pulse is laid over the feed');
eq(bl.__bootState().lastRender, NOW, 'the draw is stamped');
bl.__bootState({ simCtl: { state: { on: true }, current: () => null } });
bl.render();
eq(calls.renderAll[1][5], null, 'simulating hides the orchestrator node feed');
eq(calls.renderAll[1][0].pulsed, undefined, 'simulating lays no real pulse over a feed');

resetLoop();
bl.setView('bench');
eq(els.viewLive.classList.contains('hidden'), true, 'bench hides the live view');
eq(els.viewBench.classList.contains('hidden'), false, 'bench shows the bench view');
eq(els.btnBench.classList.contains('active'), true, 'bench marks its tab');
eq(calls.syncNodes, 1, 'the nodes slot follows the tab');
bl.setView('live');
eq(els.viewLive.classList.contains('hidden'), false, 'live shows the live view again');

(async () => {
  resetLoop();
  globalThis.jobsAt = NOW;
  let fetched = 0;
  globalThis.fetchOpt = async () => { fetched++; return null; };
  await bl.pollJobs();
  eq(fetched, 0, 'a fresh job list is not asked again');
  globalThis.jobsAt = 0;
  let jobsSeen = null;
  globalThis.setJobsStatus = jd => { jobsSeen = jd; };
  globalThis.fetchOpt = async u => (u === 'jobs' ? { jobs: 1 } : null);
  await bl.pollJobs();
  eq(jobsSeen && jobsSeen.jobs, 1, 'a due job list is fetched and kept');

  resetLoop();
  globalThis.certRowsAt = NOW;
  fetched = 0;
  globalThis.fetchOpt = async () => { fetched++; return null; };
  await bl.pollRecords();
  eq(fetched, 0, 'fresh records are not asked again');
  globalThis.certRowsAt = 0;
  globalThis.fetchOpt = async u => (u === 'certified_rows.json' ? { rows: 1 } : u === 'test_notes.json' ? { n: 1 }
    : u === 'cost' ? { c: 1 } : u === 'billed' ? { b: 1 } : u === 'disks.json' ? { d: 1 } : null);
  let notesSeen = null, billedSeen = null, disksSeen = null;
  globalThis.setTestNotes = d => { notesSeen = d; };
  globalThis.setBilledData = d => { billedSeen = d; };
  globalThis.applyFrozenDisks = d => { disksSeen = d; };
  await bl.pollRecords();
  eq(notesSeen && notesSeen.n, 1, 'test notes are kept');
  eq(billedSeen && billedSeen.b, 1, 'the billed summary is kept');
  eq(disksSeen && disksSeen.d, 1, 'frozen disks are read');
  eq(globalThis.costLedger && globalThis.costLedger.c, 1, 'the cost summary is kept');
  eq(globalThis.certifiedRows.get('r'), 1, 'certified rows are mapped');
  eq(globalThis.tourRows, 1, 'the tutorial counts the rows');
  eq(calls.tourButton, 1, 'the tutorial button is refreshed');

  resetLoop();
  globalThis.fetchOpt = async () => null;
  globalThis.lastFull = { gcp: 'old', local: null, orch: null, orchNode: null, aws: [], ora: [] };
  await bl.pollFull();
  eq(globalThis.lastFull.gcp, null, 'a poll with no answers clears the feeds');
  eq(bl.__bootState().fullAt, NOW, 'a poll stamps its time');
  bl.__bootState({ simCtl: { state: { on: true }, current: () => null } });
  const simmed = globalThis.lastFull;
  await bl.pollFull();
  eq(globalThis.lastFull, simmed, 'a poll landing while simulating leaves the simulated feeds alone');
  eq(bl.__bootState().realFull !== null, true, 'a poll landing while simulating parks the real answer');

  resetLoop();
  globalThis.document.hidden = true;
  await bl.uiTick();
  eq(calls.renderAll.length, 0, 'a hidden tab does nothing');
  globalThis.document.hidden = false;
  bl.__bootState({ simCtl: { state: { on: true }, current: () => ({ gcp: { s: 1 }, orch: null, aws: {} }) } });
  await bl.uiTick();
  eq(globalThis.lastFull.gcp && globalThis.lastFull.gcp.s, 1, 'simulating ticks the simulator');
  resetLoop();
  globalThis.fetchOpt = async () => null;
  await bl.uiTick();
  eq(bl.__bootState().polling, false, 'the poll flag clears when the poll lands');
  eq(globalThis.drawn, true, 'a landed poll marks the first draw');
  eq(calls.renderAll.length, 1, 'fresh feeds draw');
  resetLoop();
  bl.__bootState({ fullAt: NOW, lastRender: NOW });
  await bl.uiTick();
  eq(calls.renderAll.length, 0, 'a fresh page with nothing due draws nothing');

  resetLoop();
  let checked = [];
  globalThis.fetch = async u => { checked.push(u); return { headers: { get: () => null } }; };
  globalThis.location = { protocol: 'file:', pathname: '/docs/dashboard.html', href: 'file:///docs/dashboard.html',
    replace: () => { throw new Error('must not reload'); } };
  await bl.checkPageFresh();
  eq(checked.length, 0, 'outside http the page never checks');
  globalThis.location = { protocol: 'https:', pathname: '/docs/dashboard.html',
    href: 'https://x.test/docs/dashboard.html', replace: u => { globalThis.location.replaced = String(u); } };
  globalThis.fetch = async () => ({ headers: { get: () => 'Mon, 01 Jan 2026 00:00:00 GMT' } });
  await bl.checkPageFresh();
  eq(globalThis.location.replaced, undefined, 'the same publish does not reload');
  globalThis.fetch = async () => ({ headers: { get: () => 'Tue, 02 Jan 2026 00:00:00 GMT' } });
  await bl.checkPageFresh();
  eq(String(globalThis.location.replaced).includes('v='), true, 'a newer publish reloads once');
  eq(session['pisot.pageFresh.' + Date.parse('Tue, 02 Jan 2026 00:00:00 GMT')], '1', 'the reload is guarded');
  globalThis.location.replaced = undefined;
  await bl.checkPageFresh();
  eq(globalThis.location.replaced, undefined, 'the same publish reloads only once');

  console.log(`all ${t} bootloop unit checks passed`);
})().catch(e => { console.error(e); process.exit(1); });
// ci timing probe
