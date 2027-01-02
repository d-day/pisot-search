// Beat timing of docs/dashboard.html: pill-dot beats, the heartbeat ring, and the
// steady-beat relay-pulse scheduler. The page loads this file before its main script
// block, and analysis/dashboard_page.js runs the same file the same way, so the two
// never drift. The setInterval below registers a tick earlier than before; the ticker
// is self-correcting so the shift is unobservable, and the harness shadows timers
// anyway. Everything this file reads from the main script (isLive, feedMs, feedIdOf,
// SRC_GCP, DEFAULT_AWS_LIST, DEFAULT_ORA_LIST, DEFAULT_LOCAL, DEFAULT_ORCH,
// TICK_BEHIND_MS) resolves when the functions run, after every script has loaded.
// No module.exports: nothing here is requireable (timers and DOM at load and at call),
// so the heartbeat, watch-speed, ticks, and steady-beats suites cover it through renders.
const BEAT_MS = 900;
const dotBeats = {};
function beatPhase(key, d) {
  if (!isLive(d)) return null;
  const ms = feedMs(d);
  if (!ms) return null;
  // While relay pulses arrive, playBeat() starts the beats (rows follow the orchestrator's) and a redraw only carries them on.
  const lead = dotBeats[key.startsWith('orch-row-') ? 'orch' : key];
  const paced = lead && Date.now() - lead.pacedAt < 6 * BEAT_MS;
  const s = paced ? lead : dotBeats[key] || (dotBeats[key] = { ms: 0, at: 0 });
  if (ms > s.ms && !paced) { s.ms = ms; s.at = Date.now(); }
  const ago = Date.now() - s.at;
  return ago < BEAT_MS ? ago : null;
}
function dotAttrs(cls, key, d) {
  const ph = cls === 'live' ? beatPhase(key, d) : null;
  return ph == null ? `class="dot ${cls}"` : `class="dot ${cls} beat" style="--beat-delay:-${ph}ms"`;
}
function orchRowDotAttrs(cls, key, pulseMs) {
  const ph = pulseMs ? beatPhase(key, { updated_ms: pulseMs }) : null;
  return ph == null ? `class="dot ${cls}"` : `class="dot ${cls} beat" style="--beat-delay:-${ph}ms"`;
}
let lastBeatTs = 0;
function tickHeartbeatAge() {
  if (document.hidden) return;
  const el = document.getElementById('heartbeat-age');
  if (!el) return;
  const skew = Math.min(0, ...(beatHeartbeat.lags || []));
  const txt = beatHeartbeat.playedAt ? `${((Date.now() - beatHeartbeat.playedAt) / 1000).toFixed(1)}s` : lastBeatTs
    ? `${Math.max(0, (Date.now() - lastBeatTs - skew) / 1000).toFixed(1)}s`
    : '—';
  if (el.textContent !== txt) el.textContent = txt;
}
function beatHeartbeat(svcs) {
  if (beatHeartbeat.pacedAt && Date.now() - beatHeartbeat.pacedAt < 6 * BEAT_MS) return false;   // relay pulses arrive: playBeat() beats the ring
  const newest = Math.max(0, ...svcs.filter(isLive).map(feedMs));
  if (!newest || newest <= lastBeatTs) return false;
  lastBeatTs = newest;
  beatHeartbeat.playedAt = 0;
  const lags = beatHeartbeat.lags = beatHeartbeat.lags || [];
  lags.push(Date.now() - newest);
  if (lags.length > 30) lags.shift();
  tickHeartbeatAge();
  const el = document.getElementById('heartbeat');
  if (!el) return true;
  el.classList.remove('beat'); void el.offsetWidth; el.classList.add('beat');
  return true;
}
setInterval(tickHeartbeatAge, 100);
// Steady beats: a relay pulse's beat plays TICK_BEHIND_MS after the pulse was sent, not when it lands, so beats that a slow
// link delivers in bunches still play one second apart. The figures are not held back. A pulse later than that beats on arrival.
const beatFeeds = new Map();     // feed -> {ms: newest publish, lags: recent (arrival - publish)}
const beatStats = globalThis.pisotBeats = { played: 0, late: 0, skipped: 0 };
function beatKeyOf(feed) {
  const has = list => list.some(x => feedIdOf(x.url) === feed);
  return feed === feedIdOf(SRC_GCP) ? 'gcp' : has(DEFAULT_AWS_LIST) ? 'aws' : has(DEFAULT_ORA_LIST) ? 'ora' :
    feed === feedIdOf(DEFAULT_LOCAL) ? 'local' : feed === feedIdOf(DEFAULT_ORCH) ? 'orch' : null;
}
function paceBeat(pulse) {
  const key = beatKeyOf(pulse.feed), ms = feedMs(pulse), now = Date.now();
  const f = beatFeeds.get(pulse.feed) || { ms: 0, lags: [] };
  if (!key || ms <= f.ms) return;
  beatFeeds.set(pulse.feed, f);
  f.ms = ms;
  f.lags.push(now - ms);
  if (f.lags.length > 30) f.lags.shift();
  const s = dotBeats[key] || (dotBeats[key] = { ms: 0, at: 0 });
  s.pacedAt = beatHeartbeat.pacedAt = now;
  const wait = ms + Math.min(...f.lags) + TICK_BEHIND_MS - now;
  if (wait < 0) beatStats.late++;
  setTimeout(() => playBeat(key, ms), Math.max(0, wait));
}
function playBeat(key, ms) {
  if (document.hidden) return;
  const now = Date.now(), s = dotBeats[key];
  s.ms = Math.max(s.ms, ms);
  lastBeatTs = Math.max(lastBeatTs, ms);
  const restart = el => {
    el.classList.remove('beat'); void el.offsetWidth;
    el.style.setProperty('--beat-delay', '0s');
    el.classList.add('beat');
  };
  if (now - s.at >= BEAT_MS) {      // never two beats inside one
    s.at = now;
    beatStats.played++;
    document.querySelectorAll(key === 'orch' ? '#orchState .dot.live, [data-beat-row] .dot' : `[data-beat="${key}"].live`)
      .forEach(el => { restart(el); el.__beatMs = s.ms; });
  } else beatStats.skipped++;
  if (now - (beatHeartbeat.playedAt || 0) >= BEAT_MS) {
    beatHeartbeat.playedAt = now;
    tickHeartbeatAge();
    const ring = document.getElementById('heartbeat');
    if (ring) restart(ring);
  }
}
