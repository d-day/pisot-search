"""The dashboard plays each node's actions back at their real spacing.

Run: python3 analysis/test_dashboard_ticks.py

Node pulses arrive every 1 s and carry each event's exact time (`ts`). The page shows an
event TICK_BEHIND_MS after it happened, on the node's clock, so events that arrived together
still tick one by one, and nodes working in parallel tick in parallel. This runs the page's own
playback functions against a fake clock.
"""
import json
import os
import re
import shutil
import subprocess
import sys

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8').read().replace('\r\n', '\n')

JS = r'''
let NOW = 1800000000000, n = 0;
const timers = [];
const Date_ = Date;
class FakeDate extends Date_ { static now() { return NOW; } }
const chips = {}, document = { querySelectorAll: () => [] };
const run = new Function('Date', 'document', 'setTimeout', 'HEAT_NODE_ORDER', 'ACTION_EMOJI', 'testRunOf', 'feedMs',
  'actionTip', 'played', SRC + `
  const real = playHeatAction;
  playHeatAction = (key, mode, ev) => { played.push([ev.id, Date.now(), key]); real(key, mode, ev); };
  return { ingestHeatActions, heatActionActive, actionTicks };`);
const played = [];
const page = run(FakeDate, document, (fn, ms) => timers.push({ at: NOW + ms, fn, n: n++ }), ['N1', 'N2'],
  { split: 's', steal: 'x' }, () => null, d => d.updated_ms, () => '', played);
function advance(to) {
  for (;;) {
    const due = timers.filter(t => t.at <= to).sort((a, b) => a.at - b.at || a.n - b.n)[0];
    if (!due) break;
    timers.splice(timers.indexOf(due), 1); NOW = due.at; due.fn();
  }
  NOW = to;
}
const t0 = NOW, out = {};
// A node whose clock is SKEW ms off: events at real times `at`, sent together at `sent`, arriving 80 ms later.
const pulse = (tag, skew, sent, evs) => { advance(t0 + sent + 80);
  page.ingestHeatActions([{ tag, data: { updated_ms: t0 + sent + skew, action_feed: { recent: evs.map(([id, at, action]) =>
    ({ id, action: action || 'split', t: 12, ts: new Date_(t0 + at + skew).toISOString() })) } } }]); };
const rel = () => played.splice(0).map(([id, at, key]) => [id, at - t0, key]);
const evs = [['a', 10], ['b', 130], ['c', 137], ['d', 420]];
pulse('N1', -7000, 500, evs); pulse('N2', 7000, 500, [['p', 135, 'steal']]);
pulse('N1', -7000, 1000, [...evs, ['e', 700]]);     // the same events again, and one new
advance(t0 + 3000); out.spaced = rel();
out.active = [...page.heatActionActive.keys()].sort();
advance(t0 + 9000); out.cleared = page.heatActionActive.size;
pulse('N1', -7000, 9500, [['late', 5000]]); out.late = rel();   // old news shows at once
pulse('N1', -7000, 10000, [['ahead', 90000]]); advance(t0 + 12000); out.ahead = rel();   // a wrong clock cannot park an event
console.log(JSON.stringify(out));
'''


def _source():
    """The page's own playback code, from its first constant to the end of ingestHeatActions."""
    play = open(os.path.join(REPO, 'docs', 'dashboard', 'playback.js'), encoding='utf-8').read()  # playback moved out; the page loads both
    state = '\n'.join(re.findall(r'^const heatAction\w+ = new \w+\(\);$', play, re.M))
    slot = play[play.index('function updateHeatActionSlot(key) {'):play.index('// Node unit tests')]
    assert 'heatActionSeen' in state and 'heatActionActive' in state, state
    return state + '\n' + slot


def test_ticks():
    node = shutil.which('node')
    if not node:
        if os.environ.get('CI'):
            sys.exit('node is required in CI')
        print('[skip] node is not installed')
        return
    js = 'const SRC = ' + json.dumps(_source()) + ';\n' + JS
    r = subprocess.run([node, '-'], input=js, capture_output=True, text=True, encoding='utf-8', timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    out = json.loads(r.stdout)
    behind = int(re.search(r'TICK_BEHIND_MS = (\d+)', _source()).group(1)) + 80   # plus the 80 ms the pulse took
    n1, n2 = 'proof|12|0', 'proof|12|1'
    assert out['spaced'] == [['a', 10 + behind, n1], ['b', 130 + behind, n1], ['p', 135 + behind, n2],
                             ['c', 137 + behind, n1], ['d', 420 + behind, n1], ['e', 700 + behind, n1]], out['spaced']
    print('[ok] events play once each, at their real spacing, across two nodes whose clocks are 14 s apart')
    assert out['active'] == [n1, n2] and out['cleared'] == 0, out
    print('[ok] each node has its own slot, and a slot empties after its last event')
    assert out['late'] == [['late', 9580, n1]] and out['ahead'] == [['ahead', 10080 + behind - 80, n1]], out
    print('[ok] old news shows at once, and no event waits longer than TICK_BEHIND_MS')


def test_marks_and_pace():
    shipped = PAGE + open(os.path.join(REPO, 'docs', 'dashboard', 'certactions.js'), encoding='utf-8').read()  # the event key moved out; the page loads both
    shipped += open(os.path.join(REPO, 'docs', 'dashboard', 'bootloop.js'), encoding='utf-8').read()  # so did the render gap; the page loads both
    assert 'data-tick="${mode}|${name}"' in shipped and '`test:${run.id}`)}</div>' in shipped
    assert re.search(r'RENDER_GAP_MS = 900;', shipped)
    run_sh = open(os.path.join(REPO, 'cluster', 'node', 'run.sh'), encoding='utf-8').read()
    assert '-i "${PISOT_STATUS_INTERVAL:-1}"' in run_sh
    print('[ok] nodes send every 1 s and the page redraws fast enough to show it')


if __name__ == '__main__':
    test_ticks()
    test_marks_and_pace()
    print('ALL DASHBOARD TICK TESTS PASSED')
