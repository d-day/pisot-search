"""A node busy with something the harness did not start is working, not idle.

The dashboard used to call a node idle whenever the harness had no task on it, so a node
flat out on a program somebody ran by hand read as idle. The feed's `unmanaged`
(watch_status.py, unmanaged_activity.py) says how many cores are used outside the node's own
service, and the page now says that instead.

Run: python3 analysis/test_dashboard_unmanaged.py
"""
import os
import re
import shutil
import subprocess
import tempfile

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
HTML = open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8').read()


def test_static_wiring():
    # the cost KPI, the sparkline legend, the Bench vCPUs and the merged feeds all use it
    cond = open(os.path.join(REPO, 'docs', 'dashboard', 'renderall.js'), encoding='utf-8').read()  # the conductor moved out; the page loads both
    assert 'liveSvcs.filter(d => !(d.active_nodes > 0) && (unmanagedOf(d) || cpuBusyOf(d))).length' in HTML + cond
    feeds = open(os.path.join(REPO, 'docs', 'dashboard', 'feeds.js'), encoding='utf-8').read()  # the merger moved out; the page loads both
    assert 'unmanaged: mergeUnmanaged(live.map(x => x.data))' in HTML + feeds
    # the activity chart's legend never says "unmanaged" (it shows the CPU or throughput figure only)
    shipped = HTML + open(os.path.join(REPO, 'docs', 'dashboard', 'spark.js'), encoding='utf-8').read()
    leg = re.search(r'function sparkLegendText\(n, pts\) \{.*?\n\}', shipped, re.S).group(0)
    assert not re.search(r"[`'\"][^`'\"\n]*unmanaged", leg), 'the chart legend names no node as unmanaged'
    assert 'unmanaged' in HTML
    print('[ok] the page reads the feed\'s unmanaged field in every place that said idle')


JS_TEST = r"""
const assert = require('assert');
__FUNCS__
const busy = (cores, since = 100) => ({ unmanaged: { state: 'busy', cores, since_ts: since, flips: 1 } });

// unmanagedOf: only a measured, busy node counts. Anything else is "no news".
assert.strictEqual(unmanagedOf(busy(15.2)).cores, 15.2);
for (const d of [null, undefined, {}, { unmanaged: { state: 'none', cores: 0.1 } },
                 { unmanaged: { state: 'unknown', cores: null } },
                 { unmanaged: { state: 'busy', cores: null } },
                 { unmanaged: { state: 'busy', cores: 'lots' } }]) {
  assert.strictEqual(unmanagedOf(d), null, JSON.stringify(d));
}

// Idle needs a nearly still CPU: cpuBusyOf is the estimate behind the legend.
assert.strictEqual(cpuBusyOf({ cpu_pct: 71.5, vcpus: 24 }).estimated, true);
assert.ok(Math.abs(cpuBusyOf({ cpu_pct: 71.5, vcpus: 24 }).cores - 17.16) < 0.01);
assert.strictEqual(coresText(cpuBusyOf({ cpu_pct: 71.5, vcpus: 24 })), '~17 cores');
assert.strictEqual(cpuBusyOf({ cpu_pct: 1.9, vcpus: 24 }), null);
assert.strictEqual(cpuBusyOf({ cpu_pct: null, vcpus: 24 }), null);
console.log('[ok] cpu-busy estimate only at 2% CPU or more');

// Several nodes of one provider.
let m = mergeUnmanaged([busy(10, 300), busy(5.5, 200), { unmanaged: { state: 'none', cores: 0 } }]);
assert.deepStrictEqual(m, { state: 'busy', cores: 15.5, since_ts: 200 });
m = mergeUnmanaged([{ unmanaged: { state: 'none', cores: 0.2 } }, {}]);
assert.strictEqual(m.state, 'none');
m = mergeUnmanaged([{}, { unmanaged: { state: 'unknown' } }]);
assert.strictEqual(m.state, 'unknown');
assert.strictEqual(m.cores, null);
assert.strictEqual(unmanagedOf({ unmanaged: mergeUnmanaged([busy(2)]) }).cores, 2);    // a merged feed reads like a single one
console.log('[ok] merged feeds add the cores up');

assert.strictEqual(coresText({ cores: 15.2 }), '15 cores');
assert.strictEqual(coresText({ cores: 1.44 }), '1.4 cores');
assert.strictEqual(coresText({ cores: 9.96 }), '10 cores');
console.log('[ok] cores read plainly');
"""


def test_unmanaged_js():
    if not shutil.which('node'):
        print('[skip] node missing; unmanaged JS not run')
        return
    shipped = HTML + open(os.path.join(REPO, 'docs', 'dashboard', 'pills.js'), encoding='utf-8').read()
    m = re.search(r'function unmanagedOf\(d\) \{.*?const coresText = [^\n]*\n', shipped, re.S)
    assert m, 'unmanaged functions not found in the dashboard'
    idle = re.search(r'^const IDLE_BELOW_CPU_PCT = .*?;$', HTML, re.M)
    assert idle, 'IDLE_BELOW_CPU_PCT not found in dashboard.html'
    js = JS_TEST.replace('__FUNCS__', idle.group(0) + '\n' + m.group(0))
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
    test_static_wiring()
    test_unmanaged_js()
    print('test_dashboard_unmanaged: all passed')
