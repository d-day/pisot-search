// Runs the real docs/dashboard.html script in node with a stand-in page, so
// tests can render feeds and read back the grid. No network, no timers.
//   node -e "$(cat dashboard_page.js)" < {"html": <the page>,
//     "steps": [{"now": ms, "gcp": feed, "aws": {tag: feed}, "local": feed,
//     "hover": run id, "notes": test_notes.json, "pulse": feed,
//     "ora": {tag: feed}, "orch": status_orchestrator.json, "orchNode": the orchestrator machine's own feed,
//     "disable": [provider keys the user switches off before this render],
//     "enable": [provider keys the user switches on before this render],
//     "disksFile": docs/disks.json (or part of it), read before this render, as the page does every few minutes,
//     "saved": [provider keys off as if saved on an earlier visit, not switched by hand],
//     "spark": "cpu" or "nps" to pick what the sparkline shows (default cpu),
//     "orchClick": "expand" to press the orchestrator bar's Nodes button after this render,
//     "sparkEvent": "pointerenter" or "pointerleave" (optional "pointerType") on the CPU line after this render,
//     "beats": true to read back the heartbeat ring and the provider dots (the "beat" field, else null),
//     "counts": true to read back how many times the two big blocks were written or left alone (the "htmlWrites" field, else null),
//     "proposed": true to press the Proposed exclusions toggle before this render,
//     "oraSwitchFeed": status_fleet.json, used for the start position of the ORA switch alone (applyConfiguredOracle),
//     "fleetFeed": status_fleet.json as the watchdog writes it (nodes, flex fields), read before this render; the page adds
//       the nodes it names to its feed lists, and words each flex node's row of the Nodes list ("orch".nodes) from it,
//     "flexClick": a flex node's name, to press that name in the Nodes list after this render,
//     "ddbHeard": a size change as the relay sends it, {table, actual, at},
//     "ddbAim": "up" or "down" to point the mouse at that half of the first capacity pill after this render,
//     "hold": [ops] instead of a render: drive the page's own poll and redraw timing (see the loop below), print {hold: [...]}}, ...]}
// hover: the mouse goes onto that run's about button after the render
// pulse: laid over the gcp feed, as from the relay
// prints one JSON line per step: rows of the grid with each cell's classes.
// One action of the event key: its name from data-action (not the label, which is worded for the eye), then its count.
const EVENT_RE = /data-action="(\w+)"[^>]*><span class="emo">[^<]*<\/span>[^<]*<b>(\d+)<\/b>/g;
const { html, steps } = JSON.parse(require('fs').readFileSync(0, 'utf8'));
// The page loads docs/dashboard/*.js before its main block; run the same files here, in the
// same order, so the harness never drifts from the page. A new module needs one line in
// PAGE_MODULES and one <script src> on the page. Both paths are tried because the working
// directory is the repository root under make and CI, but analysis/ for a direct run.
const PAGE_MODULES = ['docs/dashboard/eta.js', 'docs/dashboard/jobs_timeline.js', 'docs/dashboard/spark.js', 'docs/dashboard/billing.js', 'docs/dashboard/ddb_cap.js', 'docs/dashboard/heartbeat.js', 'docs/dashboard/format.js', 'docs/dashboard/found.js', 'docs/dashboard/checkpoint.js', 'docs/dashboard/flex.js', 'docs/dashboard/pills.js', 'docs/dashboard/testruns.js', 'docs/dashboard/certactions.js', 'docs/dashboard/playback.js', 'docs/dashboard/feeds.js', 'docs/dashboard/heatmap.js', 'docs/dashboard/orchbar.js', 'docs/dashboard/renderall.js', 'docs/dashboard/heatprefix.js', 'docs/dashboard/testabout.js', 'docs/dashboard/capmath.js', 'docs/dashboard/tour.js', 'docs/dashboard/bootloop.js'];
const moduleSrc = PAGE_MODULES.map(name => {
  for (const p of [name, '../' + name]) {
    try { return require('fs').readFileSync(p, 'utf8'); } catch (e) {}
  }
  throw new Error('dashboard harness: ' + name + ' not found');
});
const script = moduleSrc.join('\n') + '\n' + /<script>([\s\S]*?)<\/script>/.exec(html)[1];

const els = new Map();
function el(id) {
  if (!els.has(id)) {
    const classes = new Set();
    const attrs = {}, listeners = {};
    els.set(id, new Proxy({ id, innerHTML: '', textContent: '', title: '', className: '',
      style: { setProperty(k, v) { this[k] = v; } }, dataset: {}, classList: { add: c => classes.add(c), remove: c => classes.delete(c),
        toggle: (c, on) => (on ?? !classes.has(c) ? classes.add(c) : classes.delete(c)),
        contains: c => classes.has(c) },
      querySelector: () => null, querySelectorAll: () => [],
      addEventListener(type, fn) { (listeners[type] ??= []).push(fn); },
      __listeners: listeners,
      setAttribute(k, v) { attrs[k] = v; }, getAttribute: k => attrs[k] ?? null,
      getBoundingClientRect: () => ({ width: 900 }),
      offsetWidth: id === 'heatTooltip' ? 262 : 900, offsetHeight: 300, clientWidth: 900, clientHeight: 100 },
      { get: (t, k) => (k in t ? t[k] : undefined) }));
  }
  return els.get(id);
}
let NOW = 0;
class FakeDate extends Date {
  constructor(...a) { if (a.length) super(...a); else super(NOW); }
  static now() { return NOW; }
}
const stored = {};  // what the page wrote to localStorage
const docOn = {};  // what the page listens to on the document
const document = { hidden: true, body: Object.assign(el('body'), { getBoundingClientRect: () => ({ left: 290 }) }), lastModified: '2026-01-01', getElementById: el,
  querySelector: () => el('q'), querySelectorAll: () => [], addEventListener(type, fn) { docOn[type] = fn; },
  createElement: () => el('new') };
const fetchLog = [];  // every URL the page fetched, per step
const gate = { hold: false, waiting: [] };  // while hold is on, a fetch waits until a "release" op lets it answer
const winOn = {};  // what the page listens to on the window (scroll, touchstart, ...), by type
const timeouts = [];  // callbacks the page gave setTimeout; a "pulse" op runs them
const page = new Function('document', 'location', 'history', 'localStorage', 'Date', 'fetch',
  'setInterval', 'setTimeout', 'addEventListener', 'WebSocket', 'innerWidth', 'innerHeight', 'navigator',
  script + '\nreturn { renderAll, mergeAwsFeeds, mergeOraFeeds, DEFAULT_AWS_LIST, DEFAULT_ORA_LIST, HEAT_NODE_ORDER, setTestNotes, setBilledData, setCostLedger, withPulse, fmtShort, uiTick, scheduleRender, lastRenderAt: () => lastRender, disabledProviders, setUserSwitch, setSparkMode, setProposedExclusions, applyConfiguredOracle, applyFrozenDisks, setDdbStatus, ddbHeard, setJobsStatus, setFleetFeed, FEED_NODE_NAME, N_INSTANCES, setWidth: w => { innerWidth = w; }, HEAT_CLUSTER, HEAT_SLOT_COLORS, FLEX_PALETTE };')(
  document, { search: '', href: 'https://x.test/' }, { replaceState() {} },
  { getItem: () => null, setItem: (k, v) => { stored[k] = v; } }, FakeDate,
  async url => { fetchLog.push(String(url)); if (gate.hold) await new Promise(r => gate.waiting.push(r)); return { ok: false }; },
  () => 0, fn => { timeouts.push(fn); return 0; }, (type, fn) => { (winOn[type] ??= []).push(fn); }, class {}, 1400, 900, {});

// A "hold" step plays ops against the page's own uiTick / scheduleRender, with the network held or let go, and says after
// each op whether the page redrew (lastRender is the fake clock's time of the last redraw, so each op gets its own time).
//   {op: "visible", now, v}  the tab goes to the background (v false) or comes back (v true: the page's own handler runs)
//   {op: "net", v}           hold every fetch (true) or answer at once (false)
//   {op: "tick", now}        one uiTick, as the interval fires it (not waited for)
//   {op: "pulse", now}       a relay pulse asks for a redraw; its timer runs
//   {op: "release", now}     let held fetches answer and wait for the ticks that were polling
//   {op: "scroll"|"touchstart"|"touchend", now}  the window gets that event, as a swipe and its coasting would send
async function playHold(ops) {
  const out = [], pending = [];
  for (const o of ops) {
    if (o.now != null) NOW = o.now;
    if (o.op === 'visible') { document.hidden = !o.v; if (o.v && docOn.visibilitychange) docOn.visibilitychange(); }
    else if (o.op === 'net') { gate.hold = o.v; if (!o.v) for (const r of gate.waiting.splice(0)) r(); }
    else if (['scroll', 'touchstart', 'touchend', 'touchcancel'].includes(o.op)) { for (const fn of winOn[o.op] || []) fn({}); }
    else if (o.op === 'tick') pending.push(page.uiTick());
    else if (o.op === 'pulse') { page.scheduleRender(); for (const fn of timeouts.splice(0)) fn(); }
    else if (o.op === 'release') {
      gate.hold = false;
      for (let i = 0; i < 200; i++) {  // the poll fetches one file after another: answer each as it is asked
        for (const r of gate.waiting.splice(0)) r();
        await new Promise(r => setImmediate(r));
      }
      await Promise.all(pending.splice(0));
    }
    out.push({ op: o.op, now: NOW, redrew: page.lastRenderAt() === NOW, asked: [...fetchLog], scrollHold: globalThis.pisotScrollHold ? { ...globalThis.pisotScrollHold } : null });
  }
  return out;
}

(async () => {
for (const step of steps) {
  NOW = step.now;
  if (step.hold) { console.log(JSON.stringify({ hold: await playHold(step.hold) })); continue; }
  fetchLog.length = 0;
  el('heartbeat').classList.remove('beat');  // the ring beats again only on a newer publish
  for (const k of ['Gcp', 'Aws', 'Ora', 'Local']) el('dot' + k).classList.remove('beat');  // a redraw clears it, as setting className does
  for (const k of Object.keys(stored)) delete stored[k];  // stored: this step's writes only
  page.setTestNotes(step.notes);
  if ('billed' in step) page.setBilledData(step.billed);
  page.setCostLedger(step.costLedger || null);   // the cost report (status_cost.json), none unless a step brings one
  page.setProposedExclusions(!!step.proposed, false);  // the toggle's state before this render, off unless asked
  for (const k of step.saved || []) page.disabledProviders.add(k);  // off from an earlier visit
  for (const k of step.disable || []) page.setUserSwitch(k, false);  // as the switch's change handler does
  for (const k of step.enable || []) page.setUserSwitch(k, true);
  if (step.disksFile) page.applyFrozenDisks(step.disksFile);
  if (step.oraSwitchFeed) page.applyConfiguredOracle(step.oraSwitchFeed);
  if (step.width) page.setWidth(step.width);   // the window's width in px (default 1400), before this step's render
  if (step.fleetFeed) page.setFleetFeed(step.fleetFeed);   // status_fleet.json: adopts unknown nodes, feeds the flex rows
  page.setDdbStatus(step.ddbStatus);   // status_ddb.json from idle watchdog, none unless a step brings it
  page.setDdbStatus(step.ddbStatus2, 'pisot-pieces-2');   // status_ddb_pisot-pieces-2.json, likewise
  page.setJobsStatus(step.jobsStatus);   // status_jobs.json (the job queue timeline), none unless a step brings it
  if (step.jobsClick) { const btn = el('jobsBtn'); for (const fn of btn.__listeners.click || []) fn({ target: btn }); }
  if (step.spark) page.setSparkMode(step.spark, false);
  if (step.pulse) step.gcp = page.withPulse(step.gcp, step.pulse);
  const aws = page.DEFAULT_AWS_LIST.map(x => ({ tag: x.tag, data: (step.aws || {})[x.tag] || null }));
  if (step.ddbHeard) page.ddbHeard(step.ddbHeard);
  const ora = page.DEFAULT_ORA_LIST.map(x => ({ tag: x.tag, data: (step.ora || {})[x.tag] || null }));
  page.renderAll(step.gcp || null, page.mergeAwsFeeds(aws), step.local || null,
                 page.mergeOraFeeds(ora), step.orch || null, step.orchNode || null);
  if (step.flexClick) {  // press a flex node's name in the Nodes list
    const btn = { closest: () => btn, dataset: { flex: step.flexClick } };
    for (const fn of el('orchNodes').__listeners.click || []) fn({ target: btn });
  }
  if (step.orchClick) {  // press an orchestrator-bar button, as a click would
    const btn = el('orchExpand');
    for (const fn of btn.__listeners.click || []) fn({ target: btn, currentTarget: btn });
  }
  if (step.sparkEvent) {  // the mouse enters or leaves the CPU line
    const sp = el('orchSpark');
    for (const fn of sp.__listeners[step.sparkEvent] || []) fn({ pointerType: step.pointerType || 'mouse', target: sp });
  }
  if (step.hover) {
    const target = { dataset: { testAbout: step.hover }, closest: () => target,
      getBoundingClientRect: () => ({ left: 50, top: 100, right: 100, bottom: 120 }) };
    docOn.mouseover({ target });
  }
  if (step.ddbAim) {  // the mouse goes onto one half of the first capacity pill (the stand-in pill is 900 px wide), then off
    const at = { target: {}, clientX: step.ddbAim === 'down' ? 100 : 800, pointerType: 'mouse' };
    const pill = el('ddbCap');
    pill.getBoundingClientRect = () => ({ left: 0, width: 900 });
    for (const fn of pill.__listeners.pointerleave || []) fn(at);
    for (const fn of pill.__listeners.pointermove || []) fn(at);
  }
  const rows = [];
  for (const part of el('heatGrid').innerHTML.split('<div class="heat-row').slice(1)) {
    const label = /<div class="rowlabel" title="([^"]*)"/.exec(part);
    if (!label) continue;
    rows.push({
      test: part.startsWith(' test-row'), tag: (/class="test-tag">([^<]*)</.exec(part) || [])[1] || null,
      green: /class="pct full"/.test(part),
      t: Number(/t=(\d+)/.exec(part)[1]),
      title: label[1],
      pct: /class="pct[^"]*">([^<]*)</.exec(part)[1],
      markers: (part.match(/class="action-slot[ "]/g) || []).length,
      lit: (part.match(/class="action-slot"/g) || []).length,
      slots: [...part.matchAll(/class="action-slot( off)?"[^>]*data-node="([^"]*)"/g)].map(m => (m[1] ? "-" : "+") + m[2]),
      und: (/class="undecided"[^>]*>.*?<\/span>([^<]*)</.exec(part) || [])[1] || null,
      // one string per L=2..15: the four quadrants' classes, A0 A1 B0 B1
      cells: [...part.matchAll(/<button[^>]*>(.*?)<\/button>/g)].map(m =>
        [...m[1].matchAll(/class="hquad ([^"]*)"/g)].map(q => q[1]).join(',')),
      // one string per L=2..15: 1 for each quadrant (A0 A1 B0 B1) drawn with the root-coordinate outline, else 0
      rc: [...part.matchAll(/<button[^>]*>(.*?)<\/button>/g)].map(m =>
        [...m[1].matchAll(/<div class="hquad [^"]*"( data-rc="1")?>/g)].map(q => q[1] ? '1' : '0').join('')),
    });
  }
  console.log(JSON.stringify({
    htmlWrites: step.counts ? { ...globalThis.pisotHtmlWrites } : null,
    rows, events: Object.fromEntries([...el('heatEventKey').innerHTML
      .matchAll(EVENT_RE)].map(m => [m[1], Number(m[2])])),
    kpi: { done: el('kpiDone').textContent, surv: el('kpiSurv').title, speed: el('kpiNps').textContent },
    eta: { rows: el('etaRows').innerHTML, table: el('bEtaBody').innerHTML,
      t12: ['bT12Wall', 'bT12Sub', 'bT12Core', 'bT12Cost'].map(i => el(i).textContent), foot: el('etaFoot').innerHTML },
    switches: Object.fromEntries(['gcp', 'aws', 'ora', 'local'].map(k => [k, {
      on: !page.disabledProviders.has(k) && !el('pill' + k[0].toUpperCase() + k.slice(1)).classList.contains('hidden'),
      pill: !el('pill' + k[0].toUpperCase() + k.slice(1)).classList.contains('hidden') }])),
    warn: { cls: el('hiddenWarn').className, html: el('hiddenWarn').innerHTML },
    stored: { ...stored },
    jobsTimeline: { button: el('jobsBtn').textContent, buttonTitle: el('jobsBtn').title,
      expanded: el('jobsBtn').getAttribute('aria-expanded'), html: el('jobsPanelBody').innerHTML,
      hidden: el('jobsPanel').classList.contains('hidden') },
    ddbCap: { html: el('ddbCapText').innerHTML, aim: el('ddbCap').dataset.aim || null, down: el('ddbCapDown').disabled ? null : el('ddbCapDown').title, up: el('ddbCapUp').disabled ? null : el('ddbCapUp').title, cls: el('ddbCap').className, hidden: el('ddbCap').classList.contains('hidden'),
      title: el('ddbCap').title, role: el('ddbCap').getAttribute('role') },
    ddbCap2: { html: el('ddbCap2Text').innerHTML, aim: el('ddbCap2').dataset.aim || null, down: el('ddbCap2Down').disabled ? null : el('ddbCap2Down').title, up: el('ddbCap2Up').disabled ? null : el('ddbCap2Up').title, cls: el('ddbCap2').className, hidden: el('ddbCap2').classList.contains('hidden'),
      title: el('ddbCap2').title, role: el('ddbCap2').getAttribute('role') },
    local: Object.fromEntries(['pillLocal', 'heatLegLocal']
      .map(i => [i, !el(i).classList.contains(i === 'heatLegLocal' ? 'off' : 'hidden')])),
    status: { local: el('statusLocal').textContent, ora: el('statusOra').textContent,
      pills: Object.fromEntries(['Gcp', 'Aws', 'Ora', 'Local'].map(k => [k, el('pill' + k).title])),
      // the arc length of each ring: the --cpu value renderServicePill sets on its pill (0 to 100)
      pillCpu: Object.fromEntries(['Gcp', 'Aws', 'Ora', 'Local'].map(k => [k, el('pill' + k).style['--cpu'] ?? null])) },
    orch: { html: el('orchState').innerHTML, title: el('orchBar').title,
      billedPill: { cls: el('pillBilled').className, dot: el('dotBilled').className,
        title: el('pillBilled').title, sr: el('statusBilled').textContent },
      spark: el('orchSpark').innerHTML, sparkHidden: el('orchSpark').classList.contains('hidden'),
      cls: ['live', 'stale', 'alert'].filter(c => el('orchBar').classList.contains(c)),
      nodes: el('orchNodes').innerHTML, nodesShown: !el('orchNodes').classList.contains('hidden'),
      expandText: el('orchExpand').textContent, expandDisabled: !!el('orchExpand').disabled,
      expandAria: el('orchExpand').getAttribute('aria-expanded'),
      fetches: [...fetchLog] },
    // the heartbeat ring, and each provider pill's corner dot (class, whether it pulses, how far into the pulse)
    beat: !step.beats ? null : { ring: el('heartbeat').classList.contains('beat'), age: el('heartbeat-age').textContent,
      dots: Object.fromEntries(['Gcp', 'Aws', 'Ora', 'Local'].map(k => [k, { cls: el('dot' + k).className,
        beat: el('dot' + k).classList.contains('beat'), delay: el('dot' + k).style['--beat-delay'] ?? null }])) },
    flex: { legend: el('heatLegFlex').innerHTML, lists: { ora: page.DEFAULT_ORA_LIST.map(x => x.tag), aws: page.DEFAULT_AWS_LIST.map(x => x.tag), order: [...page.HEAT_NODE_ORDER],
        colours: Object.fromEntries(page.HEAT_NODE_ORDER.map((t, i) => [t, [page.HEAT_CLUSTER[t] && page.HEAT_CLUSTER[t].color, page.HEAT_SLOT_COLORS[i], page.HEAT_CLUSTER[t] && page.HEAT_CLUSTER[t].cls]])), names: { ...page.FEED_NODE_NAME }, counts: { ...page.N_INSTANCES } } },
    short: (step.short || []).map(page.fmtShort),
    sparkLegHtml: el('sparkLeg').innerHTML,
    leg: [...el('sparkLeg').innerHTML.matchAll(/class="leg-txt"[^>]*>([^<]*)</g)].map(m => m[1]),
    legTags: [...el('sparkLeg').innerHTML.matchAll(/class="svc-tag [^"]*">([^<]*)</g)].map(m => m[1]),
    spark: el('spark').innerHTML, sparkQuiet: el('sparkCard').classList.contains('spark-quiet'), bench: ['bVcpus', 'bRatePerCore', 'bFleetMeta', 'eSpeed', 'eBurn']
      .map(i => el(i).textContent + el(i).innerHTML),
    tip: el('heatTooltip').style.opacity ? el('heatTooltip').innerHTML : '',
    tipBox: [el('heatTooltip').style.left, el('heatTooltip').style.maxWidth],
    banner: el('foundBanner').innerHTML, active: el('actList').innerHTML,
    detail: el('heatDetail').innerHTML,
    boxes: el('testBoxes').innerHTML.split('<section ').slice(1).map(b => ({
      html: b, name: /class="test-name">([^<]*)</.exec(b)[1],
      color: /--rc:([^"]*)"/.exec(b)[1],
      info: [...(/class="test-info">(.*?)<\/div>/.exec(b)[1]).matchAll(/<span[^>]*>([^<]*)</g)].map(m => m[1]),
      first: /class="test-info"><(\w+)/.exec(b)[1],
      about: (/data-test-about="([^"]*)"/.exec(/class="test-info">(.*?)<\/div>/.exec(b)[1]) || [])[1] || null,
      meta: /<\/span> [^<]*<\/span><span>([^<]*)</.exec(b)[1],
      ts: [...b.matchAll(/aria-label="test run [^"]*, t=(\d+)"/g)].map(m => Number(m[1])),
      tasks: [...b.matchAll(/class="task-lbl">([^<]*)</g)].map(m => m[1]),
      events: Object.fromEntries([...b.matchAll(EVENT_RE)]
        .map(m => [m[1], Number(m[2])])) })) }));
}
})();
