// Flex rows and fleet adoption of docs/dashboard.html. The page loads this file before its
// main script block, and analysis/dashboard_page.js runs the same file the same way, so
// the two never drift. Definitions only: the shared state (fleetFeed, adoptedNodes and the
// rest) resolves when the renderers run, after every script has loaded.
// ---- DRAWBRIDGE step 4: nodes from status_fleet.json, and the flex rows of the Nodes list --------------------
// status_fleet.json (written by the watchdog) lists every node it watches. A node the page does not know is added to the
// feed lists at run time, with a feed file named after it (status_<name with _>.json, next to the other feeds). The
// hard-coded lists above stay as the start and the fallback: with no status_fleet.json the page is what it was.
// Everything read from the file is data: names are matched against a strict pattern, numbers are checked, and every
// string that reaches the page goes through orchEsc.
const FLEET_NAME_RE = /^[a-z0-9][a-z0-9-]{1,40}$/;
const FLEX_OLD_SEC = 15 * 60;                   // a flex file older than this is shown as old
const FLEX_TRIES_SHOWN = 5;                      // the newest tries, in a row's details
const FLEX_STATE_WORD = { running: 'running', searching: 'searching', no_capacity: 'no capacity',
  account_limit: 'account limit', reclaimed: 'reclaimed', off: 'off' };
const FLEX_OUTCOME_WORD = { created: 'created', no_capacity: 'no capacity', limit: 'over a limit', error: 'error',
  account_limit: 'account limit' };
// One heat-map colour per flex node: a slot of this palette picked from the node's name (stable across reloads), then
// moved on to the next free slot in name order, so it does not depend on the order of the file. Kept in step with the
// .active-flex-N rules in the style above, and away from the colours of the known nodes.
const FLEX_PALETTE = ["#f2bd88", "#a1e619", "#88f2f2", "#6969d3", "#e619e5", "#2563eb", "#7800ff"];
function nameHash(str) { let h = 2166136261; for (const c of str) { h ^= c.charCodeAt(0); h = Math.imul(h, 16777619); } return h >>> 0; }
function flexSlots(names) {
  const out = {}, taken = new Set();
  for (const name of [...new Set(names)].sort()) {
    let i = nameHash(name) % FLEX_PALETTE.length;
    for (let k = 0; k < FLEX_PALETTE.length && taken.has(i); k++) i = (i + 1) % FLEX_PALETTE.length;
    taken.add(i); out[name] = i;
  }
  return out;
}
function recolourFlex() {
  const slots = flexSlots([...flexNodeNames]);
  for (const name of Object.keys(slots)) {
    const tag = flexTagOf.get(name), i = slots[name];
    HEAT_CLUSTER[tag] = { name: tag, cls: 'active-flex-' + i, color: FLEX_PALETTE[i] };
    const at = HEAT_NODE_ORDER.indexOf(tag);
    if (at >= 0) HEAT_SLOT_COLORS[at] = FLEX_PALETTE[i];
  }
}
// A flex node's own colour by its tag (ORA-FLEX-1), or null for any other node, which keeps its provider's colour.
function flexInk(tag) {
  const c = HEAT_CLUSTER[tag];
  return c && c.cls.startsWith('active-flex-') ? c.color : null;
}
// What to add to an element's class and attributes so the .node-ink rules paint it in that colour.
function inkOf(tag) {
  const ink = flexInk(tag);
  return ink ? { cls: ' node-ink', attr: ` style="--ink:${ink}"` } : { cls: '', attr: '' };
}
// Black or white, whichever reads better on a #rrggbb colour.
function textOn(hex) {
  const [r, g, b] = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
  return 0.299 * r + 0.587 * g + 0.114 * b > 140 ? '#0b1020' : '#fff';
}
// The heat map's legend entries for the flex nodes: a square in the node's colour with its number, dimmed while not live.
function flexLegendHtml(live) {
  return [...flexNodeNames].sort((a, b) => a.localeCompare(b, 'en', { numeric: true })).map(name => {
    const tag = flexTagOf.get(name), ink = flexInk(tag), num = (/(\d{1,2})$/.exec(name) || [])[1] || 'F';
    return `<span class="li${live.has(tag) ? '' : ' off'}" data-node="${tag}" title="Active: running on the Oracle flex node ${name} now (dimmed while it is not)">` +
      `<span class="sw node" style="background:${ink};color:${textOn(ink)}">${num}</span>${tag.replace(/^ORA-/, 'O-')}</span>`;
  }).join('');
}
function knownNodeName(name) { return Object.values(FEED_NODE_NAME).includes(name) || adoptedNodes.has(name); }
function feedUrlOfNode(name) {
  return DEFAULT_ORCH.replace(/status_orchestrator\.json$/, 'status_' + name.replace(/-/g, '_') + '.json');
}
function adoptFleetNodes(doc) {
  let added = false;
  for (const n of (doc && Array.isArray(doc.nodes) ? doc.nodes : [])) {
    const name = n && typeof n.name === 'string' ? n.name : '';
    if (!FLEET_NAME_RE.test(name) || knownNodeName(name)) continue;
    const provider = String(n.provider || '').toLowerCase();
    if (provider !== 'oci' && provider !== 'aws') continue;
    const ora = provider === 'oci';
    const tag = (ora ? 'ORA-' : 'AWS-') + name.replace(/^(oci|aws)-/, '').toUpperCase();
    if (HEAT_CLUSTER[tag] || DEFAULT_ORA_LIST.concat(DEFAULT_AWS_LIST).some(x => x.tag === tag)) continue;
    const big = ora && n.node_shape === 'flex';           // flex nodes are the big preemptible ones: they get the 12-OCPU E5 node's colour
    const item = { tag, url: feedUrlOfNode(name) };
    (ora ? DEFAULT_ORA_LIST : DEFAULT_AWS_LIST).push(item);
    (ora ? lastFull.ora : lastFull.aws).push({ tag, data: null });
    FEED_NODE_NAME[tag] = name;
    adoptedNodes.add(name);
    const mark = ora ? (big ? ORA_MARK['ORA-E5-12'] : ORA_MARK['ORA-E5']) : { cls: 'active-aws1', color: '#fbbf24' };
    HEAT_CLUSTER[tag] = { name: tag, ...mark };
    HEAT_NODE_ORDER.push(tag);
    HEAT_SLOT_COLORS.push(mark.color);
    if (big) { flexNodeNames.add(name); flexTagOf.set(name, tag); }
    added = true;
  }
  if (added) { refreshInstanceCounts(); recolourFlex(); }
  return added;
}
function setFleetFeed(doc) {
  if (!doc || !Array.isArray(doc.nodes)) return false;   // a failed read keeps the last good file; its age shows
  fleetFeed = doc;
  adoptFleetNodes(doc);
  return true;
}
function flexShapeShort(shape) { return typeof shape === 'string' ? shape.replace(/^VM\.Standard\./, '') : ''; }
function flexUsd(v) { return Number.isFinite(v) && v >= 0 ? '$' + v.toFixed(2) + '/h' : ''; }
function flexTryText(a) {
  const v = Number.isFinite(a.vcpus) ? `${a.vcpus} vCPU` : 'a size';
  return `${v}${Number.isFinite(a.ad) ? ` in domain ${a.ad}` : ''}: ${FLEX_OUTCOME_WORD[a.outcome] || 'unknown'}`;
}
// The flex entry of status_fleet.json behind a row of the Nodes list, or null for any other node.
function flexNodeOf(name) {
  if (!FLEET_NAME_RE.test(String(name || ''))) return null;
  return (fleetFeed && Array.isArray(fleetFeed.nodes) ? fleetFeed.nodes : []).find(n => n && n.node_shape === 'flex' && n.name === name) || null;
}
// What a flex node's row says: the state's word, a few words on why there is no machine, and the folded details.
function flexRowParts(fx, hold) {
  const nowS = Date.now() / 1000;
  const state = Object.hasOwn(FLEX_STATE_WORD, fx.flex_state) ? fx.flex_state : 'unknown';
  const ageS = Number.isFinite(fx.flex_ts) ? Math.max(0, nowS - fx.flex_ts) : null;
  const upd = Number.isFinite(fleetFeed.updated_ts) ? fleetFeed.updated_ts : null;
  const staleAfter = Number.isFinite(fleetFeed.stale_after_sec) && fleetFeed.stale_after_sec > 0 ? fleetFeed.stale_after_sec : 300;
  // Only a search that stopped reporting is "old" by the age of its own file. For the other states that time is when the
  // file was last written, so it is shown in the details, not judged. An old fleet file makes every state old.
  const old = upd == null || nowS - upd > 3 * staleAfter || (state === 'searching' && ageS != null && ageS > FLEX_OLD_SEC);
  const tries = (Array.isArray(fx.flex_attempts) ? fx.flex_attempts : []).filter(a => a && typeof a === 'object').slice(-FLEX_TRIES_SHOWN).reverse();
  const refused = tries.filter(a => a.outcome !== 'created').length;
  const why = state === 'unknown' ? 'could not tell whether a machine exists'
    : state === 'reclaimed' ? 'Oracle took it back'
    : refused ? `${refused} ${refused === 1 ? 'try' : 'tries'} refused` : 'no machine';
  const word = `<span class="flex-word flex-${state}">${FLEX_STATE_WORD[state] || 'state unknown'}</span>`;
  const machine = state === 'running' || state === 'reclaimed'
    ? [flexShapeShort(fx.shape), Number.isFinite(fx.vcpus) ? `${fx.vcpus} vCPU` : '', Number.isFinite(fx.memory_gb) ? `${fx.memory_gb} GB` : '',
      flexUsd(fx.hourly_usd), fx.market === 'preemptible' ? 'preemptible' : ''].filter(Boolean).join(' · ') || 'details not reported' : '';
  const lines = [
    machine ? `<b>${state === 'reclaimed' ? 'Oracle took back' : 'Machine'}:</b> ${orchEsc(machine)}` : '',
    ...tries.map(a => orchEsc([flexTryText(a), flexShapeShort(a.shape), Number.isFinite(a.memory_gb) ? `${a.memory_gb} GB` : '', flexUsd(a.hourly_usd),
      Number.isFinite(a.ts) ? fmtDur(Math.max(0, nowS - a.ts)) + ' ago' : ''].filter(Boolean).join(' · '))),
    tries.length ? '' : 'no tries reported',
    orchEsc(ageS != null ? `status written ${fmtDur(ageS)} ago` : 'no status file read'),
  ].filter(Boolean);
  return { state, word, open: flexOpen.has(fx.name),
    oldHtml: old ? '<span class="flex-old" title="The status of this node has not been updated for a while">old data</span>' : '',
    why: `<span${hold ? ` title="${orchEsc(hold)}"` : ''}>${why}</span>`,
    more: `<div class="flex-more">${lines.map(l => `<div>${l}</div>`).join('')}</div>` };
}
// Node unit tests (flex.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { FLEET_NAME_RE, FLEX_OLD_SEC, FLEX_TRIES_SHOWN, FLEX_STATE_WORD, FLEX_OUTCOME_WORD,
    FLEX_PALETTE, nameHash, flexSlots, recolourFlex, flexInk, inkOf, textOn, flexLegendHtml, knownNodeName,
    feedUrlOfNode, adoptFleetNodes, setFleetFeed, flexShapeShort, flexUsd, flexTryText, flexNodeOf, flexRowParts };
}
