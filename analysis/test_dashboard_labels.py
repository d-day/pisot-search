"""Checks for dashboard checkpoint labels (honest pct, waiting_twin state,
frozen timer pauses while the feed is stale/offline).

Run: python3 analysis/test_dashboard_labels.py
JS checks extract the pure functions from docs/dashboard.html and run them
under node with a localStorage stub; skipped if node is unavailable.
"""
import os
import re
import shutil
import subprocess
import sys

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)

import watch_status as ws  # noqa: E402


def test_checkpoint_state():
    ck = {('A', 13, 1, 5), ('B', 13, 0, 5), ('B', 13, 0, 6),
          ('A', 13, 1, 6), ('B', 13, 1, 5), ('B', 13, 0, 4)}
    # B0 with live A1 twin checkpoint: waiting, not frozen.
    assert ws._checkpoint_state(('B', 13, 0, 5), ck, set()) == (
        'waiting_twin', 'A13 d1 L5')
    assert ws._checkpoint_state(('B', 13, 0, 6), ck, set()) == (
        'waiting_twin', 'A13 d1 L6')
    # Twin already done locally: no longer waiting.
    assert ws._checkpoint_state(
        ('B', 13, 0, 5), ck, {('A', 13, 1, 5)}) == ('unknown', None)
    # No twin checkpoint present: cannot claim waiting.
    assert ws._checkpoint_state(('B', 13, 0, 4), ck, set()) == (
        'unknown', None)
    # Non-B0 rows are never waiting_twin; state is honestly unknown
    # (watch_status does not know the worker's active window).
    assert ws._checkpoint_state(('A', 13, 1, 5), ck, set()) == (
        'unknown', None)
    assert ws._checkpoint_state(('B', 13, 1, 5), ck, set()) == (
        'unknown', None)
    print('[ok] _checkpoint_state waiting_twin classification')


JS_TEST = r"""
const assert = require('assert');
const POLL_MS = 10000;
const FROZEN_MS = 10 * 60000;
let frozenTrack = {};
const localStorage = { getItem: () => null, setItem: () => {} };
__FUNCS__

// Percentage honesty: 526/527 is 99.8%, never 100%.
assert(fmtCheckpointPct({done: 526, total: 527, pct: 99.8})
  .startsWith('99.8%'));
assert(fmtCheckpointPct({done: 526, total: 527, pct: 99.8})
  .includes('526/527'));
assert(fmtCheckpointPct({done: 566, total: 567, pct: 99.8})
  .startsWith('99.8%'));
assert(fmtCheckpointPct({done: 527, total: 527, pct: 100})
  .startsWith('100%'));
assert(fmtCheckpointPct({done: 144, total: 577, pct: 25.0})
  .startsWith('25%'));
// Old feed without done/total: pct is capped below 100.
assert(fmtCheckpointPct({pct: 100}).startsWith('99.9%'));

// Waiting inference for old feeds without a state field.
const tagged = [
  {svc: 'aws', svcTag: 'AWS-E2', label: 'A13 d1 L5'},
  {svc: 'aws', svcTag: 'AWS-E2', label: 'B13 d0 L5'},
  {svc: 'aws', svcTag: 'AWS-W2', label: 'B13 d0 L6'},
  {svc: 'aws', svcTag: 'AWS-E2', label: 'B13 d0 L4',
   state: 'unknown', waiting_on: null},
];
classifyCheckpoint(tagged[1], tagged);
assert.strictEqual(tagged[1].state, 'waiting_twin');
assert.strictEqual(tagged[1].waiting_on, 'A13 d1 L5');
// Twin on a different shard does not make this row waiting.
classifyCheckpoint(tagged[2], tagged);
assert.strictEqual(tagged[2].state, 'unknown');
// Feed-provided state is respected as-is.
classifyCheckpoint(tagged[3], tagged);
assert.strictEqual(tagged[3].state, 'unknown');

// Frozen timer: accumulates only continuously-live time.
const row = {svc: 'aws', svcTag: 'AWS-E2', label: 'B13 d1 L6',
             nodes: 100, done: 10, total: 20};
let t = 1000000000000;
assert.strictEqual(frozenMinsFor(row, t), 0);
// 11 minutes of live polls (10s apart), signature unchanged -> frozen.
for (let i = 0; i < 66; i++) { t += 10000; frozenMinsFor(row, t); }
assert(frozenMinsFor(row, t) >= 10);
// A 617-minute offline gap adds nothing: age pauses, does not jump.
t += 617 * 60000;
assert(frozenMinsFor(row, t) < 20);
// Signature change resets the timer.
row.nodes = 200;
assert.strictEqual(frozenMinsFor(row, t + 10000), 0);
console.log('[ok] dashboard JS pct / waiting / frozen-pause');
"""


def test_dashboard_js():
    if not shutil.which('node'):
        print('[skip] node unavailable; JS checks skipped')
        return
    html = open(os.path.join(REPO, 'docs', 'dashboard.html')).read()
    shipped = html + open(os.path.join(REPO, 'docs', 'dashboard', 'format.js'), encoding='utf-8').read()
    shipped += open(os.path.join(REPO, 'docs', 'dashboard', 'pills.js'), encoding='utf-8').read()  # frozenMinsFor moved out; the page loads both
    funcs = []
    for name in ('frozenMinsFor', 'fmtCheckpointPct', 'classifyCheckpoint'):
        m = re.search(r'function %s\(.*?\n\}\n' % name, shipped, re.S)
        assert m, f'{name} not found in the dashboard'
        funcs.append(m.group(0))
    script = JS_TEST.replace('__FUNCS__', '\n'.join(funcs))
    r = subprocess.run(['node', '-e', script], capture_output=True,
                       text=True)
    sys.stdout.write(r.stdout)
    assert r.returncode == 0, r.stderr


if __name__ == '__main__':
    test_checkpoint_state()
    test_dashboard_js()
    print('all dashboard label checks passed')
