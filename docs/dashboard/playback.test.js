// Unit tests for the heat action playback in docs/dashboard/playback.js.
// Run: node docs/dashboard/playback.test.js
// (analysis/test_dashboard_playback_unit.py runs this file in CI). The page's
// globals (heatLiveTags, HEAT_NODE_ORDER, ACTION_EMOJI, the provider/action/feed
// helpers) are stubbed on globalThis as the page provides them, with a fake
// clock and a stub document.
const assert = require('assert');

let NOW = 1800000000000;
const RealDate = Date;
class FakeDate extends RealDate { static now() { return NOW; } }
globalThis.Date = FakeDate;
const timers = [];
globalThis.setTimeout = (fn, ms) => { timers.push({ at: NOW + ms, fn }); return timers.length; };

function fakeSpan() {
  const classes = new Set();
  return { textContent: '', offsetWidth: 5, style: {},
    classList: { add: c => classes.add(c), remove: (...cs) => cs.forEach(c => classes.delete(c)),
      contains: c => classes.has(c) },
    _classes: classes };
}
function fakeSlot() {
  const span = fakeSpan();
  const classes = new Set();
  return { title: '', _span: span, _classes: classes, querySelector: () => span,
    classList: { add: c => classes.add(c), remove: (...cs) => cs.forEach(c => classes.delete(c)),
      contains: c => classes.has(c) },
    style: { _props: {}, setProperty(k, v) { this._props[k] = v; } } };
}
let bySelector = {};
globalThis.document = { querySelectorAll: sel => bySelector[sel] || [] };

globalThis.heatLiveTags = new Set();
globalThis.HEAT_NODE_ORDER = ['GCP', 'AWS-E1'];
globalThis.HEAT_SLOT_COLORS = ['#38bdf8', '#fbbf24'];
globalThis.ACTION_EMOJI = { split: 's', steal: 'x' };
globalThis.providerOn = () => true;
globalThis.actionTip = ev => (ev ? ev.action : 'Normal — no unusual action');
globalThis.feedMs = d => d.updated_ms;
globalThis.testRunOf = () => null;
const pb = require('./playback.js');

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
  assert(hay.includes(needle), `${label}: missing ${needle} in ${hay}`);
}
function reset() {
  pb.heatActionSeen.clear();
  pb.heatActionActive.clear();
  pb.actionTicks.clear();
  pb.nodeLags.clear();
  timers.length = 0;
  bySelector = {};
  globalThis.heatLiveTags = new Set();
  globalThis.providerOn = () => true;
  globalThis.testRunOf = () => null;
}

// Layout: four or fewer at full size, five narrower, more on rows of at most four.
deq(pb.heatSlotLayout(1), { cls: '', cols: 4 }, 'one slot is full size');
deq(pb.heatSlotLayout(4), { cls: '', cols: 4 }, 'four slots are full size');
deq(pb.heatSlotLayout(5), { cls: ' five', cols: 5 }, 'five slots go narrower');
deq(pb.heatSlotLayout(6), { cls: ' many', cols: 3 }, 'six slots wrap on rows of three');
deq(pb.heatSlotLayout(9), { cls: ' many', cols: 4 }, 'nine slots wrap on rows of four');

// Providers sort to their switches.
eq(pb.heatProviderOf('GCP'), 'gcp', 'GCP is gcp');
eq(pb.heatProviderOf('LOCAL'), 'local', 'LOCAL is local');
eq(pb.heatProviderOf('ORA-E5'), 'ora', 'an Oracle node is ora');
eq(pb.heatProviderOf('AWS-E1'), 'aws', 'an AWS node is aws');

// The tick timing the ticks test replays against.
eq(pb.TICK_BEHIND_MS, 1200, 'events play 1200 ms after they happened');
eq(pb.TICK_MS, 260, 'a chip ticks for 260 ms');
eq(pb.SLOT_FADE_MS, 2600, 'a slot fades after 2600 ms');
eq(pb.SLOT_CLEAR_MS, 3800, 'a slot clears after 3800 ms');

// Play delay: an event shows TICK_BEHIND_MS after it happened, on its node's clock.
eq(pb.playDelayMs(NaN, 80, NOW), 0, 'an undated event shows at once');
eq(pb.playDelayMs(NOW - 5000, 80, NOW), 0, 'old news shows at once');
eq(pb.playDelayMs(NOW - 500, 80, NOW), 780, 'a recent event waits out its delay');
eq(pb.playDelayMs(NOW + 5000, 0, NOW), 1200, 'a wrong clock cannot park an event');

// Node lag: the fastest recent arrival minus feed time, per node.
reset();
eq(pb.nodeLag('GCP', { updated_ms: NOW - 100 }, NOW), 100, 'the first arrival sets the lag');
eq(pb.nodeLag('GCP', { updated_ms: NOW - 100 }, NOW + 50), 100, 'a repeat publish adds nothing');
eq(pb.nodeLag('GCP', { updated_ms: NOW - 200 }, NOW + 50), 100, 'an older publish adds nothing');
eq(pb.nodeLag('GCP', { updated_ms: NOW + 900 }, NOW + 950), 50, 'a faster arrival lowers the lag');
eq(pb.nodeLag('NEW', {}, NOW), 0, 'a node with no feed time has no lag');
for (let i = 1; i <= 35; i++) pb.nodeLag('CAP', { updated_ms: NOW + i }, NOW + i + 7);
eq(pb.nodeLags.get('CAP').lags.length, 30, 'only the last thirty arrivals are kept');

// Slot html: live nodes only, emoji while an action plays.
reset();
eq(pb.heatActionSlotHtml('proof', 12, new Set()), '', 'no live node means no slots');
globalThis.heatLiveTags = new Set(['GCP', 'AWS-E1']);
const both = pb.heatActionSlotHtml('proof', 12, new Set(['GCP', 'AWS-E1']));
has(both, 'data-slots="2"', 'two live nodes draw two slots');
has(both, 'data-node="GCP"', 'a slot names its node');
has(both, 'title="GCP: Normal — no unusual action"', 'an idle slot says so');
globalThis.providerOn = () => false;
eq(pb.heatActionSlotHtml('proof', 12, new Set()), '', 'a hidden provider draws nothing');
pb.heatActionActive.set('proof|12|0', { ev: { action: 'split' }, at: NOW });
const kept = pb.heatActionSlotHtml('proof', 12, new Set());
has(kept, 'data-action-slot="proof|12|0"', 'a playing slot survives its hidden provider');
has(kept, 'class="pop">s<', 'a playing slot pops its emoji');
pb.heatActionActive.set('proof|12|1', { ev: { action: 'unknown' }, at: NOW });
has(pb.heatActionSlotHtml('proof', 12, new Set()), 'class="pop"><', 'an unmapped action pops empty');

// Slot updates rewrite the slot in place.
reset();
const slot = fakeSlot();
bySelector['[data-action-slot="proof|12|0"]'] = [slot];
pb.heatActionActive.set('proof|12|0', { ev: { action: 'steal' }, at: NOW });
pb.updateHeatActionSlot('proof|12|0');
eq(slot.title, 'steal', 'the slot title names the action');
eq(slot._span.textContent, 'x', 'the slot shows the action emoji');
eq(slot._span._classes.has('pop'), true, 'the emoji pops in');
pb.heatActionActive.delete('proof|12|0');
pb.updateHeatActionSlot('proof|12|0');
eq(slot.title, 'Normal — no unusual action', 'a cleared slot goes back to normal');
eq(slot._span.textContent, '', 'a cleared slot shows no emoji');
eq(slot._span._classes.has('pop'), false, 'a cleared slot does not pop');
const bare = { title: '', querySelector: () => null };
bySelector['[data-action-slot="proof|12|0"]'] = [bare];
pb.updateHeatActionSlot('proof|12|0');
eq(bare.title, 'Normal — no unusual action', 'a slot without a span still retitles');

// Ticks flash the event key, then expire.
reset();
const chip = fakeSlot();
bySelector['[data-tick="proof|split"]'] = [chip];
pb.actionTicks.set('proof|split', NOW);
pb.showTicks();
eq(chip._classes.has('tick'), true, 'a fresh tick flashes its chip');
eq(chip.style._props['--tick-delay'], '-0ms', 'a fresh tick starts at its beginning');
NOW += 100;
pb.showTicks();
eq(chip.style._props['--tick-delay'], '-100ms', 'a redrawn tick resumes mid-flash');
NOW += 200;
pb.showTicks();
eq(pb.actionTicks.size, 0, 'a tick older than TICK_MS expires');
reset();
const chipA = fakeSlot(), chipB = fakeSlot();
bySelector['[data-tick="proof|split"]'] = [chipA];
bySelector['[data-tick="proof|steal"]'] = [chipB];
pb.actionTicks.set('proof|split', NOW);
pb.actionTicks.set('proof|steal', NOW);
pb.showTicks('proof|split');
eq(chipA._classes.has('tick'), true, 'the named chip flashes');
eq(chipB._classes.has('tick'), false, 'the other chip stays dark');

// Settling replays each slot's animation where it was.
reset();
const live = fakeSpan(), old = fakeSpan();
bySelector['[data-action-slot="proof|12|0"] span'] = [live];
bySelector['[data-action-slot="proof|12|1"] span'] = [old];
pb.heatActionActive.set('proof|12|0', { ev: {}, at: NOW - 100 });
pb.heatActionActive.set('proof|12|1', { ev: {}, at: NOW - 3000 });
pb.settleSlots();
eq(live.style.animationDelay, '-100ms', 'a fresh slot resumes mid-pop');
eq(live._classes.has('fade'), false, 'a fresh slot does not fade');
eq(old._classes.has('fade'), true, 'a slot past SLOT_FADE_MS fades');

// Playing fills the slot, ticks the key, then fades and clears.
reset();
const pslot = fakeSlot(), pchip = fakeSlot();
bySelector['[data-action-slot="proof|12|0"]'] = [pslot];
bySelector['[data-action-slot="proof|12|0"] span'] = [pslot._span];
bySelector['[data-tick="proof|split"]'] = [pchip];
pb.playHeatAction('proof|12|0', 'proof', { action: 'split' });
eq(pb.heatActionActive.get('proof|12|0').ev.action, 'split', 'the slot holds the event');
eq(pb.actionTicks.get('proof|split'), NOW, 'the event key ticks');
eq(timers.length, 2, 'a fade and a clear are scheduled');
eq(timers[0].at - NOW, 2600, 'the fade waits SLOT_FADE_MS');
eq(timers[1].at - NOW, 3800, 'the clear waits SLOT_CLEAR_MS');
const [fade, clear] = timers.splice(0);
fade.fn();
eq(pslot._span._classes.has('fade'), true, 'the slot fades on time');
clear.fn();
eq(pb.heatActionActive.has('proof|12|0'), false, 'the slot clears on time');
eq(pslot._span.textContent, '', 'the cleared slot shows no emoji');
reset();
const rslot = fakeSlot();
bySelector['[data-action-slot="proof|12|0"]'] = [rslot];
bySelector['[data-action-slot="proof|12|0"] span'] = [rslot._span];
pb.playHeatAction('proof|12|0', 'proof', { action: 'split' });
const stale = timers.splice(0);
pb.playHeatAction('proof|12|0', 'proof', { action: 'steal' });
stale[0].fn();
stale[1].fn();
eq(pb.heatActionActive.get('proof|12|0').ev.action, 'steal', 'stale timers cannot clear a replay');
eq(rslot._span._classes.has('fade'), false, 'a stale fade cannot dim a replay');

// Ingest: each event plays once, at its real time, on its node's slot.
reset();
const feed = recent => [{ tag: 'GCP', data: { updated_ms: NOW, action_feed: { recent } } }];
const ts = ago => new Date(NOW - ago).toISOString();
pb.ingestHeatActions(feed([{ id: 'e1', action: 'split', t: 12, ts: ts(100) }]));
eq(pb.heatActionSeen.has('GCP|e1'), true, 'a played event is remembered');
eq(timers.length, 1, 'a recent event waits out its delay');
timers.splice(0)[0].fn();
timers.length = 0;  // the play's own fade and clear timers
eq(pb.heatActionActive.get('proof|12|0').ev.action, 'split', 'the event plays on its slot');
pb.ingestHeatActions(feed([{ id: 'e1', action: 'split', t: 12, ts: ts(100) }]));
eq(timers.length, 0, 'a repeat publish plays nothing twice');
eq(pb.heatActionSeen.size, 1, 'a repeat publish remembers nothing twice');
const seen = pb.heatActionSeen.size;
pb.ingestHeatActions(feed([{ id: 'e2', action: 'bogus', t: 12, ts: ts(100) }]));
pb.ingestHeatActions(feed([{ id: 'e3', action: 'split', t: 5, ts: ts(100) }]));
pb.ingestHeatActions(feed([{ id: 'e4', action: 'split', t: 12, ts: ts(16 * 60 * 1000) }]));
pb.ingestHeatActions(feed([{ id: 'e5', action: 'split', t: 12, ts: ts(100), mode: 'test' }]));
eq(pb.heatActionSeen.size, seen + 4, 'skipped events are still remembered');
eq(timers.length, 0, 'an unmapped action, an off-grid row, old news and a wrong mode play nothing');
pb.ingestHeatActions([{ tag: 'NOPE', data: { updated_ms: NOW, action_feed: { recent: [{ action: 'split', t: 12, ts: ts(10) }] } } }]);
eq(pb.heatActionSeen.size, seen + 4, 'an unknown node is ignored outright');
pb.ingestHeatActions(feed([{ action: 'steal', t: 13, ts: ts(10) }]));
eq(pb.heatActionSeen.has(`GCP|${ts(10)}|steal|13`), true, 'an event without an id keys on time, action and row');
reset();
globalThis.testRunOf = () => ({ id: 'abc' });
pb.ingestHeatActions(feed([{ id: 'e9', action: 'split', t: 12, ts: ts(100) }]));
timers.splice(0)[0].fn();
eq(pb.heatActionActive.has('test:abc|12|0'), true, 'a test run plays on its own row');
reset();
for (let i = 0; i < 2501; i++) pb.heatActionSeen.add(`old|${i}`);
pb.ingestHeatActions(feed([{ id: 'new', action: 'split', t: 12, ts: ts(100) }]));
eq(pb.heatActionSeen.size, 2002, 'a full memory sheds its oldest five hundred');

console.log(`all ${t} playback unit checks passed`);
