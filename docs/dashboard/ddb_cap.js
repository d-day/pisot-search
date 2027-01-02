// DynamoDB capacity pills of docs/dashboard.html. The page loads this file before its
// main script block, and analysis/dashboard_page.js runs the same file the same way, so
// the two never drift. Definitions only: nothing here runs at load. DDB_STATUS and
// DDB_POOL stay in the main script because their initializers read DEFAULT_ORCH there;
// the main-script poller reads them, and everything here reads them, at call time,
// after every script has loaded. The pill wiring stays on the page with them.
const DDB_DB_SVG = '<svg class="ddb-ico" viewBox="0 0 16 16" aria-hidden="true"><ellipse cx="8" cy="3.5" rx="5.5" ry="2.2"/><path d="M2.5 3.5v9c0 1.2 2.5 2.2 5.5 2.2s5.5-1 5.5-2.2v-9"/><path d="M2.5 8c0 1.2 2.5 2.2 5.5 2.2s5.5-1 5.5-2.2"/></svg>';
const DDB_DEFAULT_TABLE = 'pisot-pieces';
const ddbLast = {};       // table -> the state its pill was last drawn from
const ddbStatuses = {};   // table -> its status document from the idle watchdog
const ddbPending = {};    // table -> { target, until } of a change asked for from its pill
const ddbAim = {};        // table -> 'up' or 'down': the half of its pill the mouse or the focus is on
const ddbSet = {};        // table -> { actual, at } of the last change made here or heard from the relay; stands in until the status file is newer
function ddbPoolEntry(table) { return DDB_POOL.find(p => p.table === table) || DDB_POOL[0]; }
function ddbTableOf(d) {
  const t = d && d.ddb && typeof d.ddb.table === 'string' ? d.ddb.table : '';
  return t || DDB_DEFAULT_TABLE;
}
function setDdbStatus(doc, table = DDB_DEFAULT_TABLE) {
  ddbStatuses[table] = (doc && typeof doc === 'object' && !Array.isArray(doc)) ? doc : null;
}
function sumDdbFeeds(feeds, table = DDB_DEFAULT_TABLE) {
  const byHost = new Map();
  let anon = 0;
  let maxMs = -1;
  for (const d of (feeds || [])) {
    if (!d || typeof d.ddb !== 'object' || d.ddb === null || Array.isArray(d.ddb)) continue;
    if (ddbTableOf(d) !== table) continue;
    const ms = feedMs(d);
    if (ms > maxMs) maxMs = ms;
    const key = d.host || d.feed || `__anon_${anon++}`;
    const prev = byHost.get(key);
    if (!prev || ms >= prev.ms) byHost.set(key, { ddb: d.ddb, ms });
  }
  const seen = Array.from(byHost.values());
  if (!seen.length) return null;
  let cap = 0, maxCap = 0, wanted = 0, paced = 0, retried = 0, nodes = 0;
  for (const { ddb, ms } of seen) {
    if (maxMs > 0 && ms > 0 && maxMs - ms > 60000) continue;
    const a = Number.isFinite(ddb.actual) && ddb.actual > 0 ? Math.round(ddb.actual) : 25;
    const m = Number.isFinite(ddb.max) && ddb.max > 0 ? Math.round(ddb.max) : 700;
    if (a > cap) cap = a;
    if (m > maxCap) maxCap = m;
    if (Number.isFinite(ddb.wanted_s) && ddb.wanted_s >= 0) wanted += ddb.wanted_s;
    if (Number.isFinite(ddb.paced_s) && ddb.paced_s >= 0) paced += ddb.paced_s;
    if (Number.isFinite(ddb.sdk_retried) && ddb.sdk_retried >= 0) retried += Math.round(ddb.sdk_retried);
    nodes += 1;
  }
  if (!nodes) return null;
  return { cap: cap || 25, maxCap: maxCap || 700, wanted, paced, retried, nodes };
}
// 0 at the free 25 units, 1 at the table's maximum: how hot the pill looks.
function ddbHeat(cap, maxCap) { return Math.min(1, Math.max(0, (cap - 25) / Math.max(1, maxCap - 25))); }
function ddbTier(cap, maxCap) {
  if (cap >= 500) return 'ddb-max ddb-peak';   // on fire; the flames grow with --heat up to the maximum
  return cap >= maxCap || cap >= 400 ? 'ddb-max' : (cap <= 25 ? 'ddb-free' : 'ddb-mid');
}
// Where the arrows lead: up one step of 100; down to 100, or to the free 25 when nothing is asking. null: nowhere to go.
function ddbSteps(cap, maxCap, wanted) {
  const low = wanted > 0 ? 100 : 25;
  return { nextTarget: cap < maxCap ? Math.min(maxCap, Math.floor(cap / 100) * 100 + 100) : null,
           lowerTarget: cap > low ? low : null };
}
function ddbCapState(feeds, table = DDB_DEFAULT_TABLE) {
  const entry = ddbPoolEntry(table);
  const status = ddbStatuses[table];
  const pend = ddbPending[table] || { target: 0, until: 0 };
  const label = `${entry.tag} · `;
  const who = `DynamoDB capacity of ${table}`;
  const raw = sumDdbFeeds(feeds, table);
  if (!raw) {
    const made = ddbSet[table];
    const mine = made && !(status && status.ts * 1000 > made.at) ? made.actual : 0;
    const a = mine || (status && Number.isFinite(status.actual) && status.actual > 0 ? Math.round(status.actual) : 0);
    if (a > 0) {
      const maxCap = status && Number.isFinite(status.max) && status.max > 0 ? Math.round(status.max) : 700;
      const tier = ddbTier(a, maxCap);
      const ageSec = !mine && Number.isFinite(status.ts) && status.ts > 0 ? Math.max(0, Math.round(Date.now() / 1000 - status.ts)) : null;
      const ageTxt = ageSec === null ? '' : (ageSec < 120 ? ` · checked ${ageSec}s ago` : ` · checked ${Math.round(ageSec / 60)}m ago`);
      const why = mine ? ', just changed' : status.reason ? ` (${status.reason})` : '';
      return {
        table, id: entry.id,
        cap: a, maxCap, demand: 0, wanted: 0, paced: 0, retried: 0, nodes: 0,
        pending: false, tier, throttled: false, ...ddbSteps(a, maxCap, 0),
        text: `${label}0/${a}`, cls: 'ddb-cap ' + tier,
        title: `${who}: idle at ${a} (symmetric, watchdog${why}${ageTxt})`,
      };
    }
    return {
      table, id: entry.id,
      cap: 0, maxCap: 700, demand: 0, wanted: 0, paced: 0, retried: 0, nodes: 0,
      pending: false, tier: 'ddb-free', throttled: false, nextTarget: null, lowerTarget: null,
      // every pill reads the same when its table reports nothing
      text: `${label}no data`, cls: 'ddb-cap ddb-unk',
      title: `${who}: unknown (no active worker feed or its status file)`,
    };
  }
  const { cap, maxCap, wanted, paced, retried, nodes } = raw;
  const pending = pend.target > 0 && (pend.down ? pend.target < cap : pend.target > cap) && Date.now() < pend.until;
  if (!pending && pend.target) delete ddbPending[table];
  const demand = Math.round(wanted);
  const tier = ddbTier(cap, maxCap);
  const throttled = !pending && cap < maxCap && (wanted > cap || paced >= 5 * nodes || retried > 0);
  const { nextTarget, lowerTarget } = pending ? { nextTarget: null, lowerTarget: null } : ddbSteps(cap, maxCap, wanted);
  const text = pending ? `${label}${demand}/${cap}→${pend.target}…` : `${label}${demand}/${cap}`;
  const parts = [`${who}: ${demand} of ${cap} (symmetric, max ${maxCap}, ${nodes} node${nodes === 1 ? '' : 's'})`];
  if (paced > 0) parts.push(`paced ${paced.toFixed(1)}s`);
  if (retried > 0) parts.push(`sdk_retried ${retried}`);
  if (pending) parts.push(`updating to ${pend.target}`);
  else if (throttled) parts.push(`short of capacity: ↑ steps up ${cap} → ${nextTarget}`);
  return {
    table, id: entry.id,
    cap, maxCap, demand, wanted, paced, retried, nodes, pending, tier, throttled, nextTarget, lowerTarget, text,
    cls: 'ddb-cap ' + tier + (throttled ? ' throttled' : ''),
    title: parts.join(' · '),
  };
}
function ddbRelayUrl(path) {
  if (!relayUrl) return null;
  try {
    const u = new URL(relayUrl);
    u.protocol = u.protocol === 'wss:' ? 'https:' : 'http:';
    u.pathname = u.pathname.replace(/\/ws$/, path);
    u.search = '';
    return u.toString();
  } catch (e) { return null; }
}
// A short message at the foot of the page, with optional buttons: [[label, what it does], ...].
function ddbNote(text, buttons = []) {
  const box = $('ddbNote');
  box.textContent = text;
  box.classList.toggle('hidden', !text);
  if (!text) return;
  for (const [label, act] of [...buttons, ['Close', () => ddbNote('')]]) {
    const b = document.createElement('button');
    b.type = 'button'; b.textContent = label;
    b.onclick = act;
    box.appendChild(b);
  }
}
async function ddbPost(url, body) {
  const res = await fetch(url, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || data.state || String(res.status));
  return data;
}
// The relay reports a size changed from any page or phone.
function ddbHeard(m) {
  if (!DDB_POOL.some(e => e.table === m.table) || !(m.actual > 0) || !(m.at > 0)) return;
  if (ddbSet[m.table] && ddbSet[m.table].at >= m.at) return;
  ddbSet[m.table] = { actual: m.actual, at: m.at };
  scheduleRender();
}
function ddbChanged(table, target, down) {
  ddbSet[table] = { actual: target, at: Date.now() };
  ddbPending[table] = { target, down, until: Date.now() + 60000 };
}
// One click on an arrow. Up asks here and is sent at once; down is confirmed on Drew's phone.
async function requestDdbStep(st, down) {
  const target = st && (down ? st.lowerTarget : st.nextTarget);
  if (!target) return;
  if (!relayUrl) { ddbNote('The relay is not connected yet, so the table size cannot be changed.'); return; }
  if (down) { await requestDdbLower(st, target); return; }
  if (typeof confirm === 'function' && !confirm(`Raise ${st.table} from ${st.cap} to ${target} units?`)) return;
  // The default table is named by the updater itself; another one is named in the request.
  const body = { current: st.cap, target };
  if (st.table !== DDB_DEFAULT_TABLE) body.table = st.table;
  ddbPending[st.table] = { target, down, until: Date.now() + 60000 };
  try {
    await ddbPost(ddbRelayUrl('/ddb/escalate'), body);
    ddbChanged(st.table, target, down);
  } catch (e) {
    delete ddbPending[st.table];
    ddbNote(`${st.table} was not raised: ${e.message}`);
  }
}
const ddbLowerStatus = async id => (await fetch(`${ddbRelayUrl('/ddb-lower/status')}?id=${id}`)).json();
const ddbSleep = ms => new Promise(r => setTimeout(r, ms));
let ddbWatch = 0;   // the newest request this page follows; an older one stops
async function requestDdbLower(st, target) {
  const mine = ++ddbWatch;
  // 70%: where the relay's automatic raise steps in
  const back = st.wanted >= 0.7 * target ? ` Demand is ${st.demand} a second, so the relay will soon raise it again.` : '';
  ddbNote('Asking your phone…');
  try {
    const { id } = await ddbPost(ddbRelayUrl('/ddb-lower/request'), { table: st.table, target, current: st.cap });
    for (let i = 0; i < 210 && mine === ddbWatch; i++) {   // a little over the ten minutes the notice is good for
      await ddbSleep(3000);
      const s = await ddbLowerStatus(id).catch(() => null);
      if (!s || mine !== ddbWatch) continue;
      if (s.state === 'new' && i === 9) ddbNote('No notice has been sent yet: the orchestrator is not answering. Nothing has changed.');
      if (s.state === 'notified' && !s.error) ddbNote(`Check your phone: tap the 🔥 notice to lower ${st.table} from ${st.cap} to ${target}.${back}`);
      if (s.error) { ddbNote(`${st.table} was not lowered: ${s.error}`); return; }
      if (s.state === 'applied') { ddbChanged(st.table, target, true); ddbNote(`${st.table} is being lowered to ${target}.`); return; }
      if (['expired', 'refused', 'none'].includes(s.state)) { ddbNote(`${st.table} was not lowered: the request ${s.state === 'none' ? 'was replaced by a newer one' : s.state === 'expired' ? 'ran out of time' : 'was refused'}.`); return; }
    }
  } catch (e) { ddbNote(`${st.table} was not lowered: ${e.message}`); }
}
// Opened from the phone's notice: PAGE#ddb-lower=<id>.<token>
async function ddbConfirmFromLink() {
  const m = /^#ddb-lower=([0-9a-f]{16})\.([A-Za-z0-9_-]{16,64})$/.exec(location.hash);
  if (!m) return;
  history.replaceState(null, '', location.pathname + location.search);   // the secret leaves the address bar at once
  const [, id, token] = m;
  ddbNote('Loading the request…');
  for (let i = 0; i < 40 && !relayUrl; i++) await ddbSleep(500);         // the relay's address comes with the first feeds
  if (!relayUrl) { ddbNote('Could not find the relay. Nothing has changed; tap the notice again.'); return; }
  try {
    const s = await ddbLowerStatus(id);
    if (s.state !== 'notified') { ddbNote(`This request is no longer valid (${s.state === 'none' ? 'unknown' : s.state}). Nothing has changed.`); return; }
    ddbNote(`Lower ${s.table} from ${s.current} to ${s.target}?`, [['Confirm', async () => {
      ddbNote('Confirming…');
      try {
        await ddbPost(ddbRelayUrl('/ddb-lower/confirm'), { id, token });
        for (let i = 0; i < 20; i++) {
          await ddbSleep(1500);
          const n = await ddbLowerStatus(id);
          if (n.state === 'applied') { ddbChanged(n.table, n.target, true); ddbNote(`Done. ${n.table} is being lowered to ${n.target}.`); return; }
          if (n.state !== 'confirming') { ddbNote(`Not lowered: ${n.error || n.state}. Nothing has changed.`); return; }
        }
        ddbNote('No answer yet. The pill shows the size once it changes.');
      } catch (e) { ddbNote(`Not lowered: ${e.message}`); }
    }]]);
  } catch (e) { ddbNote('Could not reach the relay. Nothing has changed.'); }
}
function renderDdbPill(entry, feeds) {
  const el = $(entry.id);
  if (!el) return;
  paintDdbPill(entry, el, ddbLast[entry.table] = ddbCapState(feeds, entry.table));
}
function paintDdbPill(entry, el, st) {
  const aim = ddbAim[entry.table];
  const aimed = aim === 'up' ? st.nextTarget : aim === 'down' ? st.lowerTarget : null;
  if (aimed) el.dataset.aim = aim; else delete el.dataset.aim;
  el.className = st.cls + (st.nextTarget || st.lowerTarget ? ' ddb-can' : '');
  el.title = st.title;
  el.setAttribute('aria-label', st.text + (st.throttled ? ', short of capacity' : ''));
  el.style.setProperty('--heat', ddbHeat(st.cap, st.maxCap).toFixed(3));
  const flame = st.tier.startsWith('ddb-max') ? '<span class="ddb-flame" aria-hidden="true">🔥</span>' : '';
  const alert = st.throttled ? '<span class="ddb-alert" aria-hidden="true">!</span>' : '';
  // Only the text is redrawn each second: the arrows stay the same elements, so a click or the focus is never lost.
  patchHtml($(entry.id + 'Text'), `${DDB_DB_SVG}<span>${aimed ? `${aim === 'up' ? 'Raise' : 'Lower'} to ${aimed}` : orchEsc(st.text)}</span>${flame}${alert}`);
  for (const [end, target, verb, none] of [['Down', st.lowerTarget, 'Lower', 'Nothing to lower'], ['Up', st.nextTarget, 'Raise', st.cap ? 'At the maximum' : 'Size unknown']]) {
    const b = $(entry.id + end);
    b.disabled = !target;
    b.title = target ? `${verb} ${st.cap} → ${target}` : (st.pending ? 'A change is under way' : none);
    b.setAttribute('aria-label', target ? `${verb} ${entry.table} from ${st.cap} to ${target}` : b.title);
  }
}
function renderDdbCap(feeds) {
  for (const entry of DDB_POOL) renderDdbPill(entry, feeds);
}
// Node unit tests (ddb.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { ddbHeat, ddbTier, ddbSteps, ddbTableOf };
}
