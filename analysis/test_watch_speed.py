"""Checks for the 1s status pipeline (docs/DASHBOARD_SPEED_PLAN.md).

Run: python3 analysis/test_watch_speed.py

- incremental ledger parsing equals a full reparse (growth, torn final
  line, truncation, replacement, in-place rewrite);
- collect_state on the incremental index equals collect_state from scratch;
- checkpoint cache invalidates on mtime/size change;
- the publish loop's period is the interval, not interval + tick;
- the publisher never blocks the tick and always ends on the newest payload;
- action events are counted once across watcher restarts at a 1s cadence;
- dashboard poll default/floor, per-feed stale window and heartbeat beat
  (JS, skipped if node is unavailable).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
os.environ.pop('PISOT_S3_QUEUE', None)

import watch_status as ws  # noqa: E402
from reconcile import Exclusions  # noqa: E402


def _row(case, t, delta, L, statuses, nodes=1000):
    return {
        'case': case, 't': t, 'delta': delta, 'L': L,
        'Q_count': 10 * len(statuses) + L,
        'split': {'nodes_total': nodes, 'subtasks': 3},
        'survivors': [{'Q': [i + 1, L, -i], 'A': [1, 2, 3],
                       'lll_status': st} for i, st in enumerate(statuses)],
    }


ROWS = [
    _row('A', 8, 0, 2, ['EMPTY', 'EMPTY']),
    _row('B', 8, 1, 3, ['EMPTY', 'BUDGET_EXCEEDED', 'FOUND']),
    _row('A', 9, 1, 2, []),
    _row('B', 9, 0, 4, ['ERROR', None]),
    _row('A', 13, 1, 2, ['EMPTY', 'BUDGET_EXCEEDED', 'BUDGET_EXCEEDED']),
    _row('A', 13, 1, 2, ['EMPTY']),  # duplicate row for one cell
    _row('A', 30, 0, 9, ['BUDGET_EXCEEDED']),  # outside the universe
]


def _full_parse(path):
    """The pre-index watcher: reparse every line, skip torn/blank lines."""
    out = []
    if not os.path.exists(path):
        return out
    with open(path) as f:
        for line in f:
            if not line.strip():
                continue
            try:
                out.append(ws._compact_row(json.loads(line)))
            except ValueError:
                continue
    return out


def _same(index, path):
    got = index.refresh()
    want = _full_parse(path)
    assert got == want, (len(got), len(want))
    return got


def test_incremental_equals_full():
    tmp = tempfile.mkdtemp()
    try:
        path = os.path.join(tmp, 'results.jsonl')
        idx = ws.LedgerIndex(path)
        assert idx.refresh() == []  # missing file
        lines = [json.dumps(r) for r in ROWS]
        with open(path, 'w') as f:
            f.write('\n'.join(lines[:3]) + '\n')
        assert len(_same(idx, path)) == 3
        assert idx.reparses == 1
        # Growth: only appended lines are parsed.
        with open(path, 'a') as f:
            f.write(lines[3] + '\n\n')
        assert len(_same(idx, path)) == 4
        # Torn final line (worker mid-write): skipped, as a full parse does.
        half = len(lines[4]) // 2
        with open(path, 'a') as f:
            f.write(lines[4][:half])
        assert len(_same(idx, path)) == 4
        # Completed without its newline yet: valid JSON, provisionally
        # included (a full parse reads it too), but not committed.
        with open(path, 'a') as f:
            f.write(lines[4][half:])
        assert len(_same(idx, path)) == 5
        with open(path, 'a') as f:
            f.write('\n' + lines[5] + '\n' + lines[6] + '\n')
        assert len(_same(idx, path)) == 7
        assert idx.reparses == 1, idx.reparses  # never reparsed while growing
        # Truncation (file shorter than the parsed offset).
        with open(path, 'w') as f:
            f.write('\n'.join(lines[:2]) + '\n')
        assert len(_same(idx, path)) == 2
        assert idx.reparses == 2
        # Replacement by rename (new inode), same length, other content.
        alt = os.path.join(tmp, 'alt.jsonl')
        swapped = [lines[1], lines[0]]
        with open(alt, 'w') as f:
            f.write('\n'.join(swapped) + '\n')
        os.replace(alt, path)
        got = _same(idx, path)
        assert [r['case'] for r in got] == ['B', 'A']
        # In-place rewrite keeping the size: head bytes changed.
        with open(path, 'r+') as f:
            f.write(lines[1].replace('"B"', '"A"', 1))
        got = _same(idx, path)
        assert [r['case'] for r in got] == ['A', 'A']
        # In-place rewrite of the last committed line only (head unchanged).
        with open(path, 'w') as f:
            f.write('\n'.join(lines[:4]) + '\n')
        _same(idx, path)
        with open(path, 'r+') as f:
            f.seek(len('\n'.join(lines[:3])) + 1)
            f.write(lines[3].replace('"ERROR"', '"EMPTY"', 1)[:len(lines[3])])
        got = _same(idx, path)
        assert got[3]['n_empty'] == 1, got[3]
        print('[ok] incremental ledger == full reparse (growth, torn, '
              'truncate, replace, rewrite)')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_compact_certificate_matches_full_rows():
    resolved = {ws._surv_key(('A', 13, 1, 2), [2, 2, -1]): 'EMPTY'}
    capped = lambda case, t, delta, L: L > 12
    done = {('A', 8, 0, 2), ('B', 8, 1, 3)}
    full = ws.certificate_by_t(ROWS, done, capped, resolved)
    crows = [ws._compact_row(r) for r in ROWS]
    fast = ws._certificate_from_compact(crows, done, capped, resolved)
    assert full == fast
    # Cached fingerprints follow newly arriving recheck evidence.
    resolved[ws._surv_key(('A', 13, 1, 2), [3, 2, -2])] = 'EMPTY'
    again = ws._certificate_from_compact(crows, done, capped, resolved)
    assert again == ws.certificate_by_t(ROWS, done, capped, resolved)
    rec13 = {r['t']: r for r in again}[13]['records']['A_13_d1_L2']
    assert rec13['undecided'] == 0 and rec13['rows'] == 2, rec13
    assert again != fast
    # Settled rows drop their status list; unsettled rows keep it.
    assert crows[0]['raw'] is None and crows[1]['raw'] is not None
    print('[ok] compact certificate == full-row certificate, cache follows evidence')


def _fresh_collect():
    ws._ledgers.clear()
    ws._ckpt_cache.clear()
    ws._expected_cache.clear()
    st = ws.collect_state()
    st.pop('rows')
    return st


def test_collect_state_incremental_equals_fresh():
    tmp = tempfile.mkdtemp()
    old = (ws.RESULTS, ws.CKPT_DIR, ws.live_caps, ws.RECERT_PATHS)
    try:
        ws.RESULTS = os.path.join(tmp, 'results.jsonl')
        ws.CKPT_DIR = os.path.join(tmp, 'ckpt')
        os.makedirs(ws.CKPT_DIR)
        ws.live_caps = Exclusions(None)
        ws.RECERT_PATHS = [os.path.join(tmp, 'recert.jsonl')]
        with open(ws.CKPT_DIR + '/split_A_13_d1_L5.json', 'w') as f:
            json.dump({'case': 'A', 't': 13, 'delta': 1, 'L': 5,
                       'nodes_total': 77, 'subtasks_done': 999,
                       'queue': [1], 'surv_count': 4, 'dead_pisots': 1,
                       'valid_pisots': 0, 'Q_count': 5}, f)
        ws._ledgers.clear()
        for i, r in enumerate(ROWS):
            with open(ws.RESULTS, 'a') as f:
                f.write(json.dumps(r) + '\n')
            inc = ws.collect_state()
            inc.pop('rows')
            fresh = _fresh_collect()
            for st in (inc, fresh):
                for a in st['active_tasks']:
                    a.pop('ckpt_age_sec')
            assert inc == fresh, i
        # Recheck evidence arriving later changes the certificate the same way.
        with open(ws.RECERT_PATHS[0], 'w') as f:
            f.write(json.dumps({'key': ws._surv_key(('B', 8, 1, 3), [2, 3, -1]),
                                'status': 'EMPTY'}) + '\n')
        inc = ws.collect_state()
        inc.pop('rows')
        fresh = _fresh_collect()
        for st in (inc, fresh):
            for a in st['active_tasks']:
                a.pop('ckpt_age_sec')
        assert inc == fresh
        a = inc['active_tasks'][0]
        # 999/1000 subtasks: never rounds to 100%.
        assert a['pct'] == 99.9 and a['pending_lll'] == 3, a
        print('[ok] collect_state incremental == from scratch at every step')
    finally:
        ws.RESULTS, ws.CKPT_DIR, ws.live_caps, ws.RECERT_PATHS = old
        ws._ledgers.clear()
        ws._ckpt_cache.clear()
        ws._expected_cache.clear()
        shutil.rmtree(tmp, ignore_errors=True)


def test_checkpoint_cache_invalidation():
    tmp = tempfile.mkdtemp()
    try:
        p = os.path.join(tmp, 'split_A_13_d1_L5.json')
        with open(p, 'w') as f:
            json.dump({'nodes_total': 10}, f)
        os.utime(p, ns=(1_000_000_000_000, 1_000_000_000_000))
        d1, _ = ws._read_checkpoint(p)
        d2, _ = ws._read_checkpoint(p)
        assert d1 is d2 and d1['nodes_total'] == 10  # unchanged: cached
        # Same size, new mtime: reparsed.
        with open(p, 'w') as f:
            json.dump({'nodes_total': 20}, f)
        os.utime(p, ns=(2_000_000_000_000, 2_000_000_000_000))
        d3, _ = ws._read_checkpoint(p)
        assert d3['nodes_total'] == 20
        # Same mtime, new size: reparsed.
        with open(p, 'w') as f:
            json.dump({'nodes_total': 300}, f)
        os.utime(p, ns=(2_000_000_000_000, 2_000_000_000_000))
        d4, _ = ws._read_checkpoint(p)
        assert d4['nodes_total'] == 300
        print('[ok] checkpoint cache invalidates on mtime or size change')
    finally:
        ws._ckpt_cache.clear()
        shutil.rmtree(tmp, ignore_errors=True)


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        assert s >= 0
        self.t += s


def test_schedule_period_is_interval():
    clk = FakeClock()
    starts = []
    cost = [0.3, 0.3, 2.5, 0.2, 0.3, 0.3]

    def tick():
        starts.append(clk.t)
        clk.t += cost[len(starts) - 1]
        if len(starts) == 4:
            raise RuntimeError('one bad tick')

    errors = []
    n = ws.schedule_loop(tick, 1.0, clock=clk, sleep=clk.sleep,
                         max_ticks=len(cost), on_error=errors.append)
    assert n == len(cost) and len(errors) == 1
    gaps = [round(b - a, 6) for a, b in zip(starts, starts[1:])]
    # 1s period from tick start, not 1.3s; the 2.5s overrun skips the
    # missed slots (no burst) and the loop survives the failing tick.
    assert gaps == [1.0, 1.0, 3.0, 1.0, 1.0], gaps
    assert all(abs(s - round(s)) < 1e-9 for s in starts), starts

    # Real clock: a 0.15s tick at a 0.4s interval keeps a 0.4s period.
    real = []
    ws.schedule_loop(lambda: (real.append(time.monotonic()), time.sleep(0.15)),
                     0.4, max_ticks=5)
    period = (real[-1] - real[0]) / (len(real) - 1)
    assert 0.38 <= period <= 0.48, period
    print(f'[ok] publish period = interval (fake gaps {gaps}, real {period:.3f}s)')


def test_publisher_latest_wins_off_thread():
    got = []
    gate = threading.Event()

    def slow_sink(text):
        gate.wait(5)
        got.append(text)
        return True

    pub = ws.Publisher([('slow', slow_sink)])
    t0 = time.perf_counter()
    for i in range(50):
        pub.submit(f'payload-{i}')
    submit_ms = (time.perf_counter() - t0) * 1000
    assert submit_ms < 50, submit_ms  # the tick never waits on the network
    gate.set()
    assert pub.wait_idle(5)
    assert got[-1] == 'payload-49', got
    assert len(got) <= 3, got  # intermediate payloads dropped, no backlog
    pub.submit('payload-50')
    assert pub.wait_idle(5) and got[-1] == 'payload-50'
    assert pub.published == len(got) and pub.period_sec is not None

    def failing(text):
        raise OSError('network down')
    bad = ws.Publisher([('bad', failing)])
    bad.submit('x')
    assert bad.wait_idle(5) and bad.failures == 1 and bad.published == 0
    print('[ok] publisher: non-blocking submit, newest payload wins')


def test_rate_limit():
    clk = FakeClock()
    gate = ws.RateLimit(30, clock=clk)
    fired = []
    for _ in range(120):  # two minutes of 1s ticks
        fired.append(gate.ready())
        clk.sleep(1.0)
    assert sum(fired) == 4 and fired[0], sum(fired)
    assert gate.ready(force=True)
    print('[ok] periodic history/notify gates fire once per period at 1s ticks')


def test_action_feed_once_across_restarts_at_1s():
    tmp = tempfile.mkdtemp()
    try:
        ledger = os.path.join(tmp, 'shadow_ledger.jsonl')
        state = os.path.join(tmp, 'actions.json')
        open(ledger, 'w').close()
        expected = {name: 0 for name in ws.ACTION_NAMES}
        feed = ws.ActionFeed(ledger, state)
        n = 0
        events = [('task_claim', {'claim_kind': 'claim'}, 'claim'),
                  ('subtask_attempt', {'kind': 'qcache'}, 'qcache'),
                  ('task_finish', {}, 'complete'),
                  ('subtask_attempt', {'kind': 'spec', 'status': 'subtask_done',
                                       'outcome': 'done'}, None)]
        for sec in range(40):  # 40 one-second ticks, two watcher restarts
            if sec in (13, 27):
                feed = ws.ActionFeed(ledger, state)
            if sec % 3 == 0:
                ev, fields, action = events[(sec // 3) % len(events)]
                n += 1
                line = json.dumps(dict(fields, event=ev, event_id=str(n),
                                       case='A', t=13, delta=1, L=5,
                                       ts_wall='2026-12-21T00:00:%02d.000Z' % sec))
                with open(ledger, 'a') as f:
                    if sec % 2:  # torn write completes on the next tick
                        f.write(line[:10])
                        f.flush()
                        feed.snapshot()
                        f.write(line[10:] + '\n')
                    else:
                        f.write(line + '\n')
                if action:
                    expected[action] += 1
            snap = feed.snapshot()
        assert snap['counts'] == expected, (snap['counts'], expected)
        ids = [e['id'] for e in snap['recent']]
        assert len(ids) == len(set(ids)), ids
        # An idle ledger does not rewrite the state file every tick.
        before = os.stat(state).st_mtime_ns
        time.sleep(0.05)
        for _ in range(5):
            feed.snapshot()
        assert os.stat(state).st_mtime_ns == before
        print('[ok] action events counted once across restarts at 1s ticks')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


JS_TEST = r"""
const assert = require('assert');
function mk(search) {
  const params = new URLSearchParams(search);
  __CONSTS__
  return { POLL_MS, LIVE_SEC_FIXED, MISSED_PUBLISHES };
}
let { POLL_MS, LIVE_SEC_FIXED, MISSED_PUBLISHES } = mk('');
assert.strictEqual(POLL_MS, 1000);                       // 1s default
assert.strictEqual(mk('?ms=200').POLL_MS, 1000);         // floor 1000ms
assert.strictEqual(mk('?ms=5000').POLL_MS, 5000);        // override
assert.strictEqual(LIVE_SEC_FIXED, null);
assert.strictEqual(mk('?liveSec=40').LIVE_SEC_FIXED, 40);
__FUNCS__
const NOW = 1766300000000;
Date.now = () => NOW;
const feed = (ageSec, extra) => Object.assign(
  { updated_ms: NOW - ageSec * 1000, updated_ts: Math.floor((NOW - ageSec * 1000) / 1000) }, extra || {});
const fast = { publish_interval_sec: 1, publish_period_sec: 1.1 };
// 1s feed: stale after 5 missed publishes, floor 10s.
assert.strictEqual(liveSecFor(feed(0, fast)), 10);
assert(isLive(feed(9, fast)));
assert(!isLive(feed(11, fast)));
// A slow uploader (GCS CLI ~3s) is judged by its measured period.
const slow = { publish_interval_sec: 1, publish_period_sec: 3 };
assert.strictEqual(liveSecFor(feed(0, slow)), 15);
assert(isLive(feed(14, slow)) && !isLive(feed(16, slow)));
// Old watchers (no cadence fields, ~30s uploads) keep the 150s window.
assert.strictEqual(liveSecFor({ updated_ts: NOW / 1000 }), 150);
assert(isLive({ updated_ts: NOW / 1000 - 120 }));
assert(!isLive(null) && !isLive({}));
// Heartbeat beats only on a fresher live publish.
let lastBeatTs = 0;
const document = { getElementById: () => null };
__BEAT__
const a = feed(1, fast);
assert.strictEqual(beatHeartbeat([a]), true);
assert.strictEqual(beatHeartbeat([a]), false);            // same publish
const b = Object.assign({}, a, { updated_ms: a.updated_ms + 400 });
assert.strictEqual(b.updated_ts, a.updated_ts);           // same second
assert.strictEqual(beatHeartbeat([b]), true);             // still fresh: beat
assert.strictEqual(beatHeartbeat([feed(60, fast)]), false); // stale: no beat
assert.strictEqual(beatHeartbeat([]), false);
console.log('[ok] dashboard 1s poll/floor, per-feed stale window, heartbeat');
"""


def test_dashboard_cadence_js():
    if not shutil.which('node'):
        print('[skip] node unavailable; dashboard cadence JS skipped')
        return
    html = open(os.path.join(REPO, 'docs', 'dashboard.html')).read()
    consts = []
    for pat in (r'^const POLL_MS = .*?;$', r'^const LIVE_SEC_FIXED = [\s\S]*?;$',
                r'^const MISSED_PUBLISHES = .*?;$'):
        m = re.search(pat, html, re.M)
        assert m, pat
        consts.append(m.group(0))
    funcs = []
    for name in ('liveSecFor', 'feedMs', 'feedAgeSec', 'isLive'):
        m = re.search(r'^function %s\(.*?^\}\n' % name, html, re.S | re.M)
        assert m, name
        funcs.append(m.group(0))
    beat = re.search(r'^function beatHeartbeat\(.*?^\}\n', html, re.S | re.M)
    assert beat
    script = (JS_TEST.replace('__CONSTS__', '\n  '.join(consts))
              .replace('__FUNCS__', '\n'.join(funcs))
              .replace('__BEAT__', beat.group(0)))
    # Top-level `let` bindings from mk('') are the page constants that
    # liveSecFor reads.
    r = subprocess.run(['node', '-e', script], capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    assert r.returncode == 0, r.stderr
    assert 'setInterval(pollOnce, POLL_MS)' in html and 'if (polling) return;' in html


if __name__ == '__main__':
    test_incremental_equals_full()
    test_compact_certificate_matches_full_rows()
    test_collect_state_incremental_equals_fresh()
    test_checkpoint_cache_invalidation()
    test_schedule_period_is_interval()
    test_publisher_latest_wins_off_thread()
    test_rate_limit()
    test_action_feed_once_across_restarts_at_1s()
    test_dashboard_cadence_js()
    print('all watch speed checks passed')
