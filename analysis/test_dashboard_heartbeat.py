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
const feedMs = d => d.updated_ms;
const isLive = () => true;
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
"""


def test_heartbeat_js():
    if not shutil.which('node'):
        print('[skip] node missing; heartbeat JS not run')
        return
    tick = re.search(r'^function tickHeartbeatAge\(.*?^\}\n', HTML, re.S | re.M)
    beat = re.search(r'^function beatHeartbeat\(.*?^\}\n', HTML, re.S | re.M)
    assert tick and beat, 'heartbeat functions not found in dashboard.html'
    js = JS_TEST.replace('__BEAT__', tick.group(0) + beat.group(0))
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
