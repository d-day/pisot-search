// Heat action playback of docs/dashboard.html: the heatActionSeen and
// heatActionActive state, heatSlotLayout, heatProviderOf, heatActionSlotHtml,
// updateHeatActionSlot, the TICK_BEHIND_MS, TICK_MS, SLOT_FADE_MS and
// SLOT_CLEAR_MS timing constants, nodeLags, actionTicks, nodeLag, playDelayMs,
// showTicks, settleSlots, playHeatAction and ingestHeatActions. The page loads
// this file before its main script block, and analysis/dashboard_page.js runs
// the same file the same way, so the two never drift. Definitions only:
// heatLiveTags, HEAT_NODE_ORDER, HEAT_SLOT_COLORS and ACTION_EMOJI stay on the
// page, with the providerOn, actionTip, feedMs and testRunOf helpers, and
// resolve when the playback runs, after every script has loaded.
const heatActionSeen = new Set();
const heatActionActive = new Map();
function heatSlotLayout(n) {
  return n <= 4 ? { cls: '', cols: 4 } : n === 5 ? { cls: ' five', cols: 5 } : { cls: ' many', cols: Math.min(4, Math.ceil(n / 2)) };
}
const heatProviderOf = tag => tag === 'GCP' ? 'gcp' : tag === 'LOCAL' ? 'local'
  : tag.startsWith('ORA') ? 'ora' : 'aws';
function heatActionSlotHtml(mode, t, active) {
  const nodes = HEAT_NODE_ORDER.map((tag, node) => ({ tag, node, color: HEAT_SLOT_COLORS[node] }))
    .filter(x => heatLiveTags.has(x.tag)).filter(x => providerOn(heatProviderOf(x.tag)) || active.has(x.tag) || heatActionActive.has(`${mode}|${t}|${x.node}`));
  if (!nodes.length) return '';
  const lay = heatSlotLayout(nodes.length);
  return `<span class="action-slots${lay.cls}" style="--cols:${lay.cols}" data-slots="${nodes.length}" aria-label="in-flight node actions">` +
    nodes.map(({ node, color, tag }) => {
      const { ev } = heatActionActive.get(`${mode}|${t}|${node}`) || {};
      const emoji = ev ? (ACTION_EMOJI[ev.action] || '') : '';
      return `<span class="action-slot${active.has(tag) ? '' : ' off'}" style="--slot:${color}" ` +
        `data-action-slot="${mode}|${t}|${node}" data-node="${tag}" ` +
        `title="${tag}: ${actionTip(ev)}"><span class="${ev ? 'pop' : ''}">${emoji}</span></span>`;
    }).join('') + '</span>';
}
function updateHeatActionSlot(key) {
  const { ev } = heatActionActive.get(key) || {};
  document.querySelectorAll(`[data-action-slot="${key}"]`).forEach(el => {
    el.title = actionTip(ev);
    const span = el.querySelector('span');
    if (span) {
      span.textContent = ev ? (ACTION_EMOJI[ev.action] || '') : '';
      span.classList.remove('fade', 'pop');
      span.style.animationDelay = '';
      if (ev) { void span.offsetWidth; span.classList.add('pop'); }
    }
  });
}
const TICK_BEHIND_MS = 1200, TICK_MS = 260, SLOT_FADE_MS = 2600, SLOT_CLEAR_MS = 3800;
const nodeLags = new Map();      // tag -> {ms: newest feed time, lags: recent (arrival - feed time)}
const actionTicks = new Map();   // "mode|action" -> when its chip last ticked
function nodeLag(tag, data, now) {
  const s = nodeLags.get(tag) || { ms: 0, lags: [] };
  nodeLags.set(tag, s);
  const ms = feedMs(data);
  if (ms > s.ms) { s.ms = ms; s.lags.push(now - ms); if (s.lags.length > 30) s.lags.shift(); }
  return s.lags.length ? Math.min(...s.lags) : 0;
}
function playDelayMs(ts, lag, now) {
  if (!Number.isFinite(ts)) return 0;
  return Math.max(0, Math.min(TICK_BEHIND_MS, ts + lag + TICK_BEHIND_MS - now));
}
function showTicks(only = null) {
  const now = Date.now();
  for (const [k, at] of actionTicks) {
    if (now - at >= TICK_MS) { actionTicks.delete(k); continue; }
    if (only && k !== only) continue;
    document.querySelectorAll(`[data-tick="${k}"]`).forEach(el => {
      el.classList.remove('tick'); void el.offsetWidth;
      el.style.setProperty('--tick-delay', `-${now - at}ms`);
      el.classList.add('tick');
    });
  }
}
function settleSlots() {
  const now = Date.now();
  for (const [key, { at }] of heatActionActive)
    document.querySelectorAll(`[data-action-slot="${key}"] span`).forEach(span => {
      span.style.animationDelay = `-${now - at}ms`;
      if (now - at >= SLOT_FADE_MS) span.classList.add('fade');
    });
}
function playHeatAction(key, mode, ev) {
  const shown = { ev, at: Date.now() };
  heatActionActive.set(key, shown);
  actionTicks.set(`${mode}|${ev.action}`, shown.at);
  updateHeatActionSlot(key);
  showTicks(`${mode}|${ev.action}`);
  setTimeout(() => {
    if (heatActionActive.get(key) !== shown) return;
    document.querySelectorAll(`[data-action-slot="${key}"] span`)
      .forEach(span => span.classList.add('fade'));
  }, SLOT_FADE_MS);
  setTimeout(() => {
    if (heatActionActive.get(key) !== shown) return;
    heatActionActive.delete(key);
    updateHeatActionSlot(key);
  }, SLOT_CLEAR_MS);
}
function ingestHeatActions(feeds) {
  const now = Date.now();
  for (const feed of feeds) {
    const node = HEAT_NODE_ORDER.indexOf(feed.tag);
    if (node < 0) continue;
    const run = testRunOf(feed.data);
    const mode = run ? `test:${run.id}` : 'proof';
    const lag = nodeLag(feed.tag, feed.data, now);
    for (const ev of ((feed.data.action_feed || {}).recent || [])) {
      const seenKey = `${feed.tag}|${ev.id || `${ev.ts}|${ev.action}|${ev.t}`}`;
      if (heatActionSeen.has(seenKey)) continue;
      heatActionSeen.add(seenKey);
      if (heatActionSeen.size > 2500) {
        const it = heatActionSeen.values();
        for (let k = 0; k < 500; k++) heatActionSeen.delete(it.next().value);
      }
      if (!ACTION_EMOJI[ev.action] || !(ev.t >= 8 && ev.t <= 17)) continue;
      const ts = Date.parse(ev.ts || '');
      if (Number.isFinite(ts) && now - ts > 15 * 60 * 1000) continue;
      if (ev.mode && (ev.mode !== 'proof') !== (mode !== 'proof')) continue;
      const key = `${mode}|${ev.t}|${node}`;
      const wait = playDelayMs(ts, lag, now);
      if (wait > 0) setTimeout(() => playHeatAction(key, mode, ev), wait);
      else playHeatAction(key, mode, ev);
    }
  }
}
// Node unit tests (playback.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { heatActionSeen, heatActionActive, heatSlotLayout, heatProviderOf, heatActionSlotHtml,
    updateHeatActionSlot, TICK_BEHIND_MS, TICK_MS, SLOT_FADE_MS, SLOT_CLEAR_MS, nodeLags, actionTicks,
    nodeLag, playDelayMs, showTicks, settleSlots, playHeatAction, ingestHeatActions };
}
