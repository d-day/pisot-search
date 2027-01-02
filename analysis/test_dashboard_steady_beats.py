"""Heartbeats stay one second apart when a slow link delivers the pulses in bunches.

Run: python3 analysis/test_dashboard_steady_beats.py

Runs the page's own paceBeat(), playBeat(), beatPhase() and beatHeartbeat() on a fake clock, with the
arrival times of a real bad minute (2027-01-01, orchestrator feed, sent every 1.000 s).
Skipped, and says so, where node is missing.
"""
import json
import os
import re
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8').read().replace('\r\n', '\n')
GAPS = [1001, 999, 1004, 998, 1000, 1000, 1171, 833, 997, 1093, 934, 974, 1006, 1000, 1001, 1224, 964, 1716, 891, 1361,
        318, 527, 1278, 1174, 1621, 78]

JS = r'''
let NOW = 1800000000000, n = 0;
const T0 = NOW, timers = [], Date_ = Date;
globalThis.Date = class extends Date_ { static now() { return NOW; } };
globalThis.setTimeout = (fn, ms) => timers.push({ at: NOW + ms, fn, n: n++ });
const rings = [], dots = [], selectors = [];
const el = log => ({ classList: { remove() {}, add() { log.push(NOW - T0); } }, style: { setProperty() {} }, offsetWidth: 1 });
const ring = el(rings), dot = el(dots), age = { textContent: '' };
const document = { hidden: false, getElementById: id => id === 'heartbeat' ? ring : age,
  querySelectorAll: sel => { selectors.push(sel); return [dot]; } };
const SRC_GCP = 'x/status_gcs_cent1.json', DEFAULT_AWS_LIST = [{ url: 'x/status_aws_east1.json' }, { url: 'x/status_aws_east2.json' }],
  DEFAULT_ORA_LIST = [], DEFAULT_LOCAL = 'x/status_local_pc.json', DEFAULT_ORCH = 'x/status_orchestrator.json';
const isLive = () => true;
let lastBeatTs = 0;
__SRC__
function advance(to) {
  for (;;) {
    const due = timers.filter(t => t.at <= to).sort((a, b) => a.at - b.at || a.n - b.n)[0];
    if (!due) break;
    timers.splice(timers.indexOf(due), 1); NOW = due.at; due.fn();
  }
  NOW = to;
}
const gaps = a => a.slice(1).map((x, i) => x - a[i]), out = {};
const take = () => { const g = gaps(rings.splice(0)), d = gaps(dots.splice(0)); return { ring: g, dot: d }; };
// 1. The recorded minute, from a clock 7 s ahead. A redraw after each arrival must not start a beat of its own.
let at = T0;
GAPS.forEach((g, i) => { at += g; advance(at);
  const d = { feed: 'status_orchestrator', updated_ms: T0 + 7000 + i * 1000 };
  paceBeat(d);
  out.redraw = (out.redraw || 0) + beatHeartbeat([d]);
  beatPhase('orch', d); beatPhase('orch-row-aws-east1', d); });
advance(at + 5000);
out.minute = take(); out.stats = { ...pisotBeats };
out.stall = age.textContent === '' ? null : (tickHeartbeatAge(), age.textContent);
// 2. Pulses over: after 6 beats a file's newer stamp beats from the redraw again.
advance(NOW + 2000);
out.fallback = [beatHeartbeat([{ updated_ms: T0 + 90000 }]), beatPhase('orch', { updated_ms: T0 + 90000 })];
take();
// 3. Three nodes at different moments of the second: the ring keeps to one steady beat; each provider dot too.
const base = NOW + 1000, sends = [];
for (let s = 0; s < 20; s++) for (const [feed, off] of [['status_gcs_cent1', 0], ['status_aws_east1', 300], ['status_aws_east2', 550]])
  sends.push([base + s * 1000 + off, feed]);
for (const [t, feed] of sends) { advance(t + 80); paceBeat({ feed, updated_ms: t }); }
advance(NOW + 4000);
out.ring3 = gaps(rings.splice(0)); out.sel = [...new Set(selectors)];
// 4. An unknown feed and a repeat do nothing.
paceBeat({ feed: 'status_other', updated_ms: NOW }); out.left = timers.length;
console.log(JSON.stringify(out));
'''


def test_steady_beats():
    if not shutil.which('node'):
        print('[skip] node missing; beats not run')
        return
    shipped = PAGE + open(os.path.join(REPO, 'docs', 'dashboard', 'heartbeat.js'), encoding='utf-8').read()
    shipped += open(os.path.join(REPO, 'docs', 'dashboard', 'pills.js'), encoding='utf-8').read()  # feedMs and feedIdOf moved out; the page loads both
    shipped += open(os.path.join(REPO, 'docs', 'dashboard', 'playback.js'), encoding='utf-8').read()  # so did playback
    src = ''.join(re.search(r'^const %s = .*?;' % c, shipped, re.M).group(0) + '\n' for c in ('BEAT_MS', 'dotBeats', 'beatFeeds', 'beatStats'))
    src += 'const TICK_BEHIND_MS = %s;\n' % re.search(r'TICK_BEHIND_MS = (\d+)', shipped).group(1)
    live = lambda n: re.search(r'^function %s\(.*?^\}\n' % n, shipped, re.S | re.M).group(0)
    src += ''.join(live(n) for n in ('feedMs', 'feedIdOf', 'beatPhase', 'tickHeartbeatAge', 'beatHeartbeat', 'beatKeyOf', 'paceBeat', 'playBeat'))
    js = ('const GAPS = %s;\n' % json.dumps(GAPS)) + JS.replace('__SRC__', src)
    r = subprocess.run(['node', '-'], input=js, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    for what in ('ring', 'dot'):
        g = out['minute'][what]
        assert len(g) == len(GAPS) - 1 and all(abs(x - 1000) <= 25 for x in g[5:]), (what, g)
    assert out['stats'] == {'played': len(GAPS), 'late': 0, 'skipped': 0}, out['stats']
    assert out['redraw'] == 0, 'a redraw starts no beat of its own'
    print('[ok] the recorded bad minute plays one beat a second; raw arrivals were 78 to 1716 ms apart')
    assert float(out['stall'][:-1]) >= 3, out['stall']
    assert out['fallback'] == [True, 0], out['fallback']
    print('[ok] a stall counts up, and without the relay the files beat as before')
    assert all(x == 1000 for x in out['ring3'][1:]), out['ring3']
    assert '#orchState .dot.live, [data-beat-row] .dot' in out['sel'] and out['left'] == 0, out
    print('[ok] three nodes at once: the ring still beats once a second')


def test_wiring():
    shipped = PAGE + open(os.path.join(REPO, 'docs', 'dashboard', 'bootloop.js'), encoding='utf-8').read()  # the relay socket moved out; the page loads both
    assert 'if (!simOn()) paceBeat(pl);' in shipped
    for k in ('Gcp', 'Aws', 'Ora', 'Local'):
        assert 'id="dot%s" data-beat="%s"' % (k, k.lower()) in PAGE, k
    print('[ok] every relay pulse is paced, and the provider dots can be found')


if __name__ == '__main__':
    test_steady_beats()
    test_wiring()
    print('test_dashboard_steady_beats: all passed')
