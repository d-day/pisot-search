"""The heartbeat age must not stick at 0.0s when this computer's clock runs behind the nodes'.

The age is the browser's clock minus a feed's publish time. A browser about 4 s slow saw every publish
"from the future", so `Math.max(0, negative)` printed 0.0s for good while the ring still beat.
The page now measures the skew from the beats themselves. With a correct clock nothing changes
(analysis/test_watch_speed.py pins that).

Run: python3 analysis/test_dashboard_heartbeat.py
"""
import os
import re
import shutil
import subprocess
import tempfile

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
    HTML = f.read()

JS_TEST = r"""
const assert = require('assert');
let NOW = 1_800_000_000_000;
const realDate = Date;
Date = class extends realDate { static now() { return NOW; } };
let feedMs = d => d.updated_ms;
let isLive = () => true;
let lastBeatTs = 0;
const age = { textContent: '—' };
const ring = { classList: { remove() {}, add() {} }, offsetWidth: 1 };
const document = { getElementById: id => id === 'heartbeat-age' ? age : id === 'heartbeat' ? ring : null };
__BEAT__
// Nodes publish once a second. The browser's clock is 4.2 s slow: it sees each publish 4.0 s "early"
// (4.2 s of skew less 0.2 s for the trip).
const SKEW = -4200, TRIP = 200;
const publish = t => ({ updated_ms: t });
let t = NOW + 4200;                       // the node's clock
const arrive = () => { NOW += 1000; t += 1000; return beatHeartbeat([publish(t - TRIP)]); };
// the first publish seen is up to a second old by the time it is drawn, then they come every second
for (let i = 0; i < 5; i++) assert.strictEqual(arrive(), true);
assert.strictEqual(age.textContent, '0.0s', 'a beat that has just arrived is 0.0s old, not stuck: ' + age.textContent);
NOW += 300; tickHeartbeatAge();
assert.strictEqual(age.textContent, '0.3s', 'it counts up between beats: ' + age.textContent);
NOW += 1700; tickHeartbeatAge();
assert.strictEqual(age.textContent, '2.0s', 'a stall keeps counting: ' + age.textContent);
console.log('[ok] a slow browser clock still shows a counting age');

// A correct clock: no skew, the plain difference (the same numbers test_watch_speed.py pins).
beatHeartbeat.lags = []; lastBeatTs = 0;
NOW = 1_800_000_100_000;
assert.strictEqual(beatHeartbeat([publish(NOW - 1000)]), true);
assert.strictEqual(age.textContent, '1.0s');
assert.strictEqual(beatHeartbeat([publish(NOW - 600)]), true);
assert.strictEqual(age.textContent, '0.6s');
NOW += 5000; tickHeartbeatAge();
assert.strictEqual(age.textContent, '5.6s');
console.log('[ok] a correct clock reads the plain difference');

// The skew is the newest 30 beats only: after the clock is fixed it goes away.
beatHeartbeat.lags = []; lastBeatTs = 0;
NOW = 1_800_000_200_000;
let tt = NOW + 4200;
for (let i = 0; i < 5; i++) { NOW += 1000; tt += 1000; beatHeartbeat([publish(tt - 200)]); }
assert.strictEqual(age.textContent, '0.0s');
NOW += 4200;                               // the PC's clock is corrected (the nodes' clocks do not move)
for (let i = 0; i < 31; i++) { NOW += 1000; tt += 1000; beatHeartbeat([publish(tt - 200)]); }
NOW += 100; tickHeartbeatAge();
assert.strictEqual(age.textContent, '0.3s', age.textContent);
console.log('[ok] the skew is forgotten once the clock is right');

// The orchestrator's file beats the heartbeat and its dot too (main's code: liveSecFor gives it 5 checks).
// With every node stopped it is the only publisher. The relay pulse (every second, millisecond stamp) is laid
// over the file like a node's, so the ring and the dot beat every second instead of once per round.
const real = (() => {
  const LIVE_SEC_FIXED = null, MISSED_PUBLISHES = 5, BEAT_MS = 900, dotBeats = {};
  __LIVE__;
  return { feedMs, isLive, withPulse, beatPhase, dotAttrs };
})();
isLive = real.isLive;   // the page's own liveness rules, from here on
feedMs = real.feedMs;
const { withPulse, beatPhase, dotAttrs } = real;

beatHeartbeat.lags = []; lastBeatTs = 0;
NOW = 1_800_000_300_000;
const sec = () => Math.floor(NOW / 1000);
const file = ago => ({ updated_ts: sec() - ago, check_interval_sec: 120, nodes: [{ name: 'aws-east2' }],
                       watchdog: { state: 'running', last_check_ts: sec() - ago, started_ts: 1 } });
assert.strictEqual(beatHeartbeat([file(10)]), true, 'a fresh orchestrator publish beats');
assert.strictEqual(beatHeartbeat([file(10)]), false, 'the same publish does not beat twice');
NOW += 120_000;
assert.strictEqual(beatHeartbeat([file(0)]), true, 'the next check beats again');
NOW += 1_000_000;
assert.strictEqual(beatHeartbeat([file(700)]), false, 'a watchdog silent for 5 checks is stale: no beat');
console.log('[ok] the orchestrator beats the heartbeat when no node publishes');

// A newer node publish still sets the age; the orchestrator's older stamp does not pull it back.
beatHeartbeat.lags = []; lastBeatTs = 0;
NOW = 1_800_000_400_000;
assert.strictEqual(beatHeartbeat([publish(NOW - 500), file(30)]), true);
assert.strictEqual(age.textContent, '0.5s', age.textContent);
console.log('[ok] a newer node publish still sets the age');

// The relay pulse, merged over the file: the file keeps the node list, the pulse moves the stamp.
beatHeartbeat.lags = []; lastBeatTs = 0;
NOW = 1_800_000_500_000;
const base = file(90);
const pulseAt = t => ({ kind: 'pulse', updated_ts: Math.floor(t / 1000), updated_ms: t, publish_interval_sec: 1,
                        watchdog: base.watchdog });
let beats = 0, rings = 0;
for (let i = 0; i < 5; i++) {
  NOW += 1000;
  const merged = withPulse(base, pulseAt(NOW - 100));
  assert.deepStrictEqual(merged.nodes, base.nodes, 'the pulse keeps the file\'s node list');
  assert.strictEqual(merged.check_interval_sec, 120);
  if (beatHeartbeat([merged])) beats++;
  const ph = beatPhase('orch', merged);                 // what the dot's markup is built from
  if (ph != null && /beat/.test(dotAttrs('live', 'orch', merged))) rings++;
}
assert.strictEqual(beats, 5, 'the heartbeat beats on every pulse, not once per check: ' + beats);
assert.strictEqual(rings, 5, 'the orchestrator dot pulses on every pulse: ' + rings);
assert.strictEqual(age.textContent, '0.1s', age.textContent);
// A relay pulse that stops: the file alone is back; its older stamp is not a new beat.
NOW += 3000;
assert.strictEqual(beatHeartbeat([withPulse(base, pulseAt(NOW - 3100))]), false);
console.log('[ok] the relay pulse makes the ring and the orchestrator dot beat every second');
"""


def test_heartbeat_js():
    if not shutil.which('node'):
        print('[skip] node missing; heartbeat JS not run')
        return
    shipped = HTML + open(os.path.join(REPO, 'docs', 'dashboard', 'heartbeat.js'), encoding='utf-8').read()
    shipped += open(os.path.join(REPO, 'docs', 'dashboard', 'pills.js'), encoding='utf-8').read()  # the liveness helpers moved out; the page loads both
    shipped += open(os.path.join(REPO, 'docs', 'dashboard', 'renderall.js'), encoding='utf-8').read()  # so did the conductor; the page loads all three
    shipped += open(os.path.join(REPO, 'docs', 'dashboard', 'bootloop.js'), encoding='utf-8').read()  # so did the render loop; the page loads all four
    tick = re.search(r'^function tickHeartbeatAge\(.*?^\}\n', shipped, re.S | re.M)
    beat = re.search(r'^function beatHeartbeat\(.*?^\}\n', shipped, re.S | re.M)
    assert tick and beat, 'heartbeat functions not found in dashboard.html'
    assert 'beatHeartbeat([...svcs, orch].filter(Boolean))' in shipped, 'renderAll must pass the orchestrator to the heartbeat'
    assert "withPulse(lastFull.orch, pulseOf(feedIdOf(DEFAULT_ORCH)))" in shipped, 'render must lay the relay pulse over the orchestrator file'
    assert 'local, orch]));' in shipped, 'the relay address may come from the orchestrator file'
    live = ''.join(re.search(r'^function %s\(.*?^\}\n' % name, shipped, re.S | re.M).group(0)
                   for name in ('liveSecFor', 'feedMs', 'liveUntilMs', 'isLive', 'withPulse', 'beatPhase', 'dotAttrs'))
    js = JS_TEST.replace('__BEAT__', tick.group(0) + beat.group(0))
    js = js.replace('__LIVE__', live)
    with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False) as f:
        f.write(js)
        path = f.name
    try:
        r = subprocess.run(['node', path], capture_output=True, text=True)
    finally:
        os.unlink(path)
    print(r.stdout.strip())
    assert r.returncode == 0, r.stdout + r.stderr


if __name__ == '__main__':
    test_heartbeat_js()
    print('test_dashboard_heartbeat: all passed')
