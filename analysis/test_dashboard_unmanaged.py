"""A node busy with something the harness did not start is working, not idle.

The dashboard used to call a node idle whenever the harness had no task on it, so a node
flat out on a program somebody ran by hand read "idle, costing $/h". The feed's `unmanaged`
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
    # the card, the cost KPI, the sparkline legend, the Bench vCPUs and the merged feeds all use it
    assert 'nodeActivity(d, tasks, hourly)' in HTML
    assert 'const idle = act.kind === ' in HTML
    assert 'liveSvcs.filter(d => !(d.active_nodes > 0) && (unmanagedOf(d) || cpuBusyOf(d))).length' in HTML
    assert 'unmanaged: mergeUnmanaged(live.map(x => x.data))' in HTML
    assert 'um: { gcp: unmanagedOf(gcp) || cpuBusyOf(gcp), aws: unmanagedOf(aws) || cpuBusyOf(aws), local: unmanagedOf(local) || cpuBusyOf(local) }' in HTML
    assert "idle-warn.unmanaged" in HTML
    assert 'unmanaged activity' in HTML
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

// A node's activity. Harness work comes first; then unmanaged work; then idle.
const task = [{ label: 'B13.1.7' }];
assert.strictEqual(nodeActivity({ active_nodes: 0 }, [], 0.4).kind, 'idle');          // as before
assert.strictEqual(nodeActivity({ active_nodes: 0 }, [], 0).kind, 'quiet');           // free node: no warning
assert.strictEqual(nodeActivity({ active_nodes: 0 }, task, 0.4).kind, 'working');
assert.strictEqual(nodeActivity({ active_nodes: 3 }, [], 0.4).kind, 'working');       // throughput reads 0 for a moment
const um = nodeActivity({ active_nodes: 0, ...busy(15.2) }, [], 0.408);
assert.strictEqual(um.kind, 'unmanaged');                                              // the oci-big-1 case
assert.strictEqual(um.um.cores, 15.2);
assert.strictEqual(nodeActivity({ active_nodes: 0, ...busy(15.2) }, [], 0).kind, 'unmanaged');   // also on a free PC
const both = nodeActivity({ active_nodes: 2, ...busy(3) }, task, 0.4);
assert.strictEqual(both.kind, 'working');                                              // harness work is named first
assert.strictEqual(both.um.cores, 3);
assert.strictEqual(nodeActivity({ active_nodes: 0, unmanaged: { state: 'none', cores: 0 } }, [], 0.4).kind, 'idle');
assert.strictEqual(nodeActivity({ active_nodes: 0, unmanaged: { state: 'unknown', cores: null } }, [], 0.4).kind, 'idle');
console.log('[ok] a node using CPU outside the harness is "unmanaged", not "idle"');

// Idle needs a nearly still CPU: 2% of the whole machine or more is never "idle", measured or not.
const cpu = (pct, extra = {}) => ({ active_nodes: 0, vcpus: 24, cpu_pct: pct, ...extra });
const seen = nodeActivity(cpu(71.5), [], 0.408);                   // the ORA-BIG card: 71.5% CPU, no task
assert.strictEqual(seen.kind, 'unmanaged');
assert.strictEqual(seen.um.estimated, true);
assert.ok(Math.abs(seen.um.cores - 17.16) < 0.01, seen.um.cores);
assert.strictEqual(coresText(seen.um), '~17 cores');
assert.strictEqual(nodeActivity(cpu(2), [], 0.4).kind, 'unmanaged');   // the line is at 2%, inclusive
assert.strictEqual(nodeActivity(cpu(1.9), [], 0.4).kind, 'idle');
assert.strictEqual(nodeActivity(cpu(0.3), [], 0.4).kind, 'idle');
assert.strictEqual(nodeActivity(cpu(1.9), [], 0).kind, 'quiet');       // a free node stays quiet
assert.strictEqual(nodeActivity({ active_nodes: 0 }, [], 0.4).kind, 'idle');     // no CPU figure: as before
assert.strictEqual(nodeActivity(cpu(null), [], 0.4).kind, 'idle');
assert.strictEqual(nodeActivity(cpu(80), task, 0.4).kind, 'working');            // harness work is still named first
assert.strictEqual(nodeActivity(cpu(80, busy(15.2)), [], 0.4).um.cores, 15.2);  // a measured number beats the estimate
assert.strictEqual(nodeActivity(cpu(80, busy(15.2)), [], 0.4).um.estimated, undefined);
assert.strictEqual(nodeActivity(cpu(50, { vcpus: 0 }), [], 0.4).kind, 'unmanaged');
assert.strictEqual(coresText(nodeActivity(cpu(50, { vcpus: 0 }), [], 0.4).um), 'busy');   // no vCPUs: no invented cores
console.log('[ok] idle only shows when the CPU is under 2%');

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
    m = re.search(r'function unmanagedOf\(d\) \{.*?const coresText = [^\n]*\n', HTML, re.S)
    assert m, 'unmanaged functions not found in dashboard.html'
    js = JS_TEST.replace('__FUNCS__', m.group(0))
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
