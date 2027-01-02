// Page boot, polling and the render loop of docs/dashboard.html: setView, the pollers,
// the relay socket, render, the scroll and first-poll hold gates, the simulator switch and
// the stale-page check. The page loads this file before its main script block, and
// analysis/dashboard_page.js runs the same file the same way, so the two never drift.
// Definitions only: the shared state (lastFull, the relay lets, drawn, resuming, pollStartedAt,
// certRowsAt, the orchestrator lets) and the top-level boot calls stay on the page and resolve
// when these functions run, after every script has loaded.
function setView(v) {
  const isLiveV = (v === 'live');
  $('viewLive').classList.toggle('hidden', !isLiveV);
  $('viewBench').classList.toggle('hidden', isLiveV);
  $('btnLive').classList.toggle('active', isLiveV);
  $('btnBench').classList.toggle('active', !isLiveV);
  syncNodesSlot();
}
let fullAt = 0;
async function pollFull() {
  askRelay([SRC_GCP, DEFAULT_LOCAL, DEFAULT_ORCH, DEFAULT_ORCH_NODE, DDB_STATUS, DDB_POOL[1].url, FLEET_FEED,
    ...DEFAULT_AWS_LIST.map(x => x.url), ...DEFAULT_ORA_LIST.map(x => x.url)]);
  const side = Promise.all([pollJobs(), pollRecords()]);   // asked for together with the feeds, not before them
  // The lists are copied once: the fetches below and the slices after them use the same lists, whatever the fleet file adds
  // meanwhile. The fleet file is fetched with the others, with its own short time limit, and read after them.
  const awsList = DEFAULT_AWS_LIST.slice(), oraList = DEFAULT_ORA_LIST.slice();
  const nAws = awsList.length;
  const [gcp, local, orch, orchNode, ddbDoc, ddbDoc2, fleet, ...rest] = await Promise.all([
    fetchOpt(SRC_GCP),
    fetchOpt(DEFAULT_LOCAL),
    fetchOpt(DEFAULT_ORCH),
    fetchOpt(DEFAULT_ORCH_NODE),
    fetchOpt(DDB_STATUS),
    fetchOpt(DDB_POOL[1].url),
    Promise.race([fetchOpt(FLEET_FEED), new Promise(done => setTimeout(() => done(null), FLEET_FETCH_MS))]),
    ...awsList.map(async item => ({ tag: item.tag,
      data: await fetchOpt(item.url) })),
    ...oraList.map(async item => ({ tag: item.tag,
      data: await fetchOpt(item.url) })),
  ]);
  await side;
  setDdbStatus(ddbDoc);
  setDdbStatus(ddbDoc2, DDB_POOL[1].table);
  applyConfiguredOracle(fleet);
  const awsRes = rest.slice(0, nAws), oraRes = rest.slice(nAws);
  if (simOn()) { realFull = { gcp, local, orch, orchNode, aws: awsRes, ora: oraRes }; return; }
  lastFull = { gcp, local, orch, orchNode, aws: awsRes, ora: oraRes };
  if (fleet) setFleetFeed(fleet);               // a node it adds is fetched from the next poll on
  fullAt = Date.now();
  ensureRelay(relayUrlFrom([gcp, ...awsRes.map(x => x.data), ...oraRes.map(x => x.data), local, orch]));
}
async function pollJobs() {
  if (Date.now() - jobsAt <= JOBS_POLL_MS) return;
  jobsAt = Date.now();
  const jd = await fetchOpt(JOBS_STATUS);
  if (jd) setJobsStatus(jd);   // a failed read keeps the last list
}
async function pollRecords() {
  if (Date.now() - certRowsAt <= 5 * 60 * 1000) return;
  const [doc, notesDoc, summary, billedDoc] = await Promise.all([
    fetchOpt('certified_rows.json'), fetchOpt('test_notes.json'),
    fetchOpt(COST_SUMMARY), fetchOpt(BILLED_SUMMARY),
    (async () => applyFrozenDisks(await fetchOpt('disks.json')))(),
  ]);
  setTestNotes(notesDoc);
  if (summary) costLedger = summary;
  if (billedDoc) setBilledData(billedDoc);
  if (doc) { certifiedRows = certifiedRowsMap(doc); undecidedRows = undecidedRowsMap(doc); certRowsAt = Date.now(); tourRows = certifiedRows.size; }
  tourButton();
}
const pulses = new Map();
function ensureRelay(url) {
  if (!url || relayTimer) return;
  if (relayWs && relayUrl === url && relayWs.readyState <= 1) return;
  if (relayWs) { try { relayWs.close(); } catch (e) {} }
  relayUrl = url;
  try { localStorage.setItem('pisot.relay', url); } catch (e) {}   // tollbooth.html finds the relay here
  try { relayWs = new WebSocket(url); } catch (e) { relayWs = null; retryRelay(); return; }
  relayWs.onopen = () => { relayRetryMs = 2000; };
  relayWs.onmessage = ev => {
    let pl;
    try { pl = JSON.parse(ev.data); } catch (e) { return; }
    if (pl && pl.snapshot === true) {   // this relay sends all the status files in one reply: the next load starts there
      try { localStorage.setItem('pisot.snapshot', url.replace(/^ws/, 'http').replace(/\/ws$/, '/snapshot')); } catch (e) {}
      return;
    }
    if (pl && pl.ddb_set) { ddbHeard(pl.ddb_set); return; }
    if (!pl || typeof pl.feed !== 'string') return;
    const prev = pulses.get(pl.feed);
    if (!prev || feedMs(pl) >= feedMs(prev)) pulses.set(pl.feed, pl);
    if (!simOn()) paceBeat(pl);
    scheduleRender();
  };
  relayWs.onclose = () => { relayWs = null; retryRelay(); };
}
function retryRelay() {
  if (relayTimer) return;
  relayTimer = setTimeout(() => { relayTimer = null; ensureRelay(relayUrl); }, relayRetryMs);
  relayRetryMs = Math.min(60000, relayRetryMs * 2);
}
function render() {
  const pulseOf = id => (simOn() ? undefined : pulses.get(id));
  const gcp = withPulse(lastFull.gcp, pulseOf(feedIdOf(SRC_GCP)));
  const awsRes = DEFAULT_AWS_LIST.map((item, i) => ({
    tag: item.tag,
    data: withPulse((lastFull.aws[i] || {}).data, pulseOf(feedIdOf(item.url))),
  }));
  const oraRes = DEFAULT_ORA_LIST.map((item, i) => ({
    tag: item.tag,
    data: withPulse((lastFull.ora[i] || {}).data, pulseOf(feedIdOf(item.url))),
  }));
  const local = withPulse(lastFull.local, pulseOf(feedIdOf(DEFAULT_LOCAL)));
  const orch = lastFull.orch ? withPulse(lastFull.orch, pulseOf(feedIdOf(DEFAULT_ORCH))) : lastFull.orch;
  const orchNode = simOn() ? null : withPulse(lastFull.orchNode, pulseOf(feedIdOf(DEFAULT_ORCH_NODE)));
  renderAll(gcp,
    mergeAwsFeeds(awsRes),
    local,
    mergeOraFeeds(oraRes),
    orch,
    orchNode);
  lastRender = Date.now();
}
const RENDER_GAP_MS = 900;
let lastRender = 0, renderQueued = false, polling = false;
const HOLD_MAX_MS = 8000;
const SCROLL_SETTLE_MS = 350, SCROLL_HOLD_MAX_MS = 10000;
let touching = false, lastScrollAt = -Infinity, scrollHeldSince = 0;
const scrollStats = { deferred: 0, longestMs: 0 };
globalThis.pisotScrollHold = scrollStats;
const noteScroll = () => { lastScrollAt = Date.now(); };
function scrollBusy() {
  const now = Date.now();
  if (!touching && now - lastScrollAt >= SCROLL_SETTLE_MS) { scrollHeldSince = 0; return false; }
  if (!scrollHeldSince) scrollHeldSince = now;
  const held = now - scrollHeldSince;
  if (held >= SCROLL_HOLD_MAX_MS) return false;
  scrollStats.deferred++;
  scrollStats.longestMs = Math.max(scrollStats.longestMs, held);
  return true;
}
const holdRender = () => scrollBusy() || (polling && (!drawn || resuming) && Date.now() - pollStartedAt < HOLD_MAX_MS);
function scheduleRender() {
  if (document.hidden || renderQueued || holdRender()) return;
  renderQueued = true;
  setTimeout(() => { renderQueued = false; if (!document.hidden && !holdRender()) render(); },
             Math.max(0, RENDER_GAP_MS - (Date.now() - lastRender)));
}
const simHost = $('simHost');
const realTitle = document.title;
let simCtl = null;
let realFull = null;
const simOn = () => !!(simCtl && simCtl.state.on);
function simToggled(on) {
  document.title = on ? 'SIMULATED · ' + realTitle : realTitle;
  if (on) { realFull = lastFull; return simTick(); }
  if (realFull) lastFull = realFull;
  realFull = null;
  fullAt = 0;
  render();
}
function simTick() {
  const f = simCtl.current();
  const pick = list => list.map(item => ({ tag: item.tag, data: (f && f.aws[item.tag]) || null }));
  lastFull = { gcp: f ? f.gcp : null, local: null, orch: f ? f.orch : null,
    aws: pick(DEFAULT_AWS_LIST), ora: DEFAULT_ORA_LIST.map(item => ({ tag: item.tag, data: null })) };
  fullAt = Date.now();
  render();
}
async function uiTick() {
  if (document.hidden) return;
  if (simOn()) return simTick();
  if (!polling && Date.now() - fullAt >= fullPollMs([lastFull.gcp, ...lastFull.aws.map(x => x.data), ...lastFull.ora.map(x => x.data)])) {
    polling = true;
    pollStartedAt = Date.now();
    try { await pollFull(); } finally { polling = false; drawn = true; resuming = false; }
  }
  if (holdRender()) return;      // another tick's poll is still running: its redraw comes when it lands
  if (Date.now() - lastRender >= RENDER_GAP_MS) render();
}
async function checkPageFresh() {
  if (!/^https?:$/.test(location.protocol)) return;
  try {
    const r = await fetch(location.pathname + '?fresh=' + Date.now(), {method:'HEAD', cache:'no-store'});
    const newer = Date.parse(r.headers.get('last-modified') || '');
    const mine = Date.parse(document.lastModified);
    if (!(newer > mine + 60000)) return;
    const key = 'pisot.pageFresh.' + newer;
    if (sessionStorage.getItem(key)) return;
    sessionStorage.setItem(key, '1');
    const u = new URL(location.href); u.searchParams.set('v', String(newer)); location.replace(u);
  } catch (e) {}
}
// Node unit tests (bootloop.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  // Test seam only (node): read and write this file's own lets, which the page drives through
  // its listeners instead.
  const __bootState = patch => {
    if (patch) {
      if ('fullAt' in patch) fullAt = patch.fullAt;
      if ('lastRender' in patch) lastRender = patch.lastRender;
      if ('renderQueued' in patch) renderQueued = patch.renderQueued;
      if ('polling' in patch) polling = patch.polling;
      if ('touching' in patch) touching = patch.touching;
      if ('lastScrollAt' in patch) lastScrollAt = patch.lastScrollAt;
      if ('scrollHeldSince' in patch) scrollHeldSince = patch.scrollHeldSince;
      if ('simCtl' in patch) simCtl = patch.simCtl;
      if ('realFull' in patch) realFull = patch.realFull;
    }
    return { fullAt, lastRender, renderQueued, polling, touching, lastScrollAt, scrollHeldSince, simCtl, realFull };
  };
  module.exports = { setView, pollFull, pollJobs, pollRecords, ensureRelay, retryRelay, render,
    noteScroll, scrollBusy, holdRender, scheduleRender, simOn, simToggled, simTick, uiTick,
    checkPageFresh, RENDER_GAP_MS, HOLD_MAX_MS, SCROLL_SETTLE_MS, SCROLL_HOLD_MAX_MS, pulses,
    scrollStats, __bootState };
}
// ci timing probe
