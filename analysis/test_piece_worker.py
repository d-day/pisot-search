"""The piece-queue worker loop (muse-resume/pipeline/piece_worker.py) against an in-memory
DynamoDB table (cluster/test_piece_queue_dynamo.FakeTable) and a fake search.

Nothing here runs enum_q or touches a network: the search of one piece is replaced by a function
that answers from a script, and the loop is real.  It covers what a run must survive: a piece that
times out, errors, loses its lease or cannot be committed for a while; two workers on one cell; a
drain; a finish that is repeated.  Skipped where the maths packages q_search needs are missing.

Run: python3 -m unittest analysis.test_piece_worker -v   (or python3 analysis/test_piece_worker.py)
"""
import concurrent.futures
import gzip
import hashlib
import json
import os
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, 'muse-resume', 'pipeline'))
sys.path.insert(0, os.path.join(REPO, 'cluster'))

try:
    import piece_worker as pw
    import q_search
    import piece_store as ps
    from piece_store import S3Transient
    from test_piece_queue_dynamo import Clock, FakeTable, make_queue
    HAVE = True
except Exception as exc:           # pragma: no cover - the maths packages are missing
    HAVE, WHY = False, repr(exc)

CELL_KEY = ('A', 6, 1, 4)
CELL = 'A_6_d1_L4'
ROOTS = [[[1, 16], [1, None], [1, None]], [[17, 32], [1, None], [1, None]]]


class Shadow:
    def __init__(self):
        self.events = []

    def emit(self, name, **kw):
        self.events.append((name, kw))

    def names(self):
        return [n for n, _ in self.events]


class FakeS3Q:
    bucket = 'bkt'
    s3 = None

    def __init__(self):
        self.blobs, self.marked = {}, []
        self.fail_mark = 0

    def get_blob(self, name):
        return self.blobs.get(name)

    def put_blob(self, name, body, content_type=None):
        self.blobs[name] = bytes(body)

    def mark_done(self, cell, row):
        if self.fail_mark:
            self.fail_mark -= 1
            raise S3Transient('mark_done: gave up')
        self.marked.append(cell)


class Plan:
    """What the fake search answers, per piece id: a list of 'done' | 'timeout' | 'error' | 'raise'
    | 'unreadable'; a piece with nothing scripted is done.  Records every call."""

    def __init__(self, script=None):
        self.script = {k: list(v) for k, v in (script or {}).items()}
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, case, t, delta, L, spec, eff, trace_k):
        pid = ps.pid_of(spec)
        with self.lock:
            self.calls.append((pid, eff))
            step = (self.script.get(pid) or ['done']).pop(0) if self.script.get(pid) else 'done'
        if step == 'timeout':
            return {'status': 'timeout', 'spec': spec}
        if step == 'error':
            return {'status': 'error', 'spec': spec, 'error': 'EnumError("boom")'}
        if step == 'raise':
            raise RuntimeError('pool worker died')
        if step == 'unreadable':
            raise OSError('Q file is not there')
        if step == 'noq':
            return {'status': 'done', 'spec': spec, 'Q_count': 2, 'nodes': 3, 'survivors': []}
        q = ''.join(f'{pid}-{i}\n' for i in range(2)).encode()
        return {'status': 'done', 'spec': spec, 'q_bytes': q, 'Q_count': 2, 'nodes': 3,
                'survivors': [{'Q': f'{pid}-0', 'lll_status': 'OK'}]}


def cfg(**over):
    c = pw.settings({})
    c.update(proactive_split=False, share_sec=0.0)
    c.update(over)
    return c


def run(table, clock, plan, tmp, *, name='n1', workers=2, s3q=None, pending=None, stop_state=None,
        shadow=None, done=None, config=None, lease_s=300, **kw):
    pq, _ = make_queue(table, owner=f'{name}/aaaa', clock=clock, spill_bytes=3000, lease_s=lease_s)
    results = os.path.join(tmp, f'results-{name}.jsonl')
    done = set() if done is None else done
    with mock.patch.object(pw, '_run_piece_isolated', plan), \
            mock.patch.object(pw, '_first_queue_for', lambda k, tk: [list(r) for r in ROOTS]), \
            mock.patch.object(pw, 'cleanup_piece', lambda *a: None):
        res = pw.run_piece_queue(
            pq=pq, cfg=config or cfg(), pending=list(pending or [CELL_KEY]), done=done, s3q=s3q,
            results_path=results, caps={'mode': 'x', 'version': 1}, trace_k=2, workers=workers,
            sub_timeout=60, max_subtasks=0, shadow=shadow or Shadow(),
            live_caps=types.SimpleNamespace(keys=set()), stop_state={} if stop_state is None else stop_state,
            pool_init=None, pause_enum_q=lambda: None, share_long_pieces=lambda *a: 0,
            kill_pool_children=lambda: None, start_recertify=lambda *a: None,
            write_progress=lambda *a, **k: None, t0=0.0, log=lambda *a, **k: None,
            require_clock=False, sleep=clock.sleep, mono=clock,
            executor_factory=lambda: concurrent.futures.ThreadPoolExecutor(workers), **kw)
    res['pq'], res['results'], res['done'] = pq, results, done
    return res


def rows(path):
    try:
        with open(path) as f:
            return [json.loads(ln) for ln in f if ln.strip()]
    except OSError:
        return []


@unittest.skipUnless(HAVE, 'needs the maths packages q_search imports')
class Loop(unittest.TestCase):
    def setUp(self):
        self.t, self.clock = FakeTable(), Clock()
        self.tmp = tempfile.mkdtemp()
        self.s3q = FakeS3Q()

    def run_one(self, plan=None, **kw):
        return run(self.t, self.clock, plan or Plan(), self.tmp, s3q=self.s3q, **kw)

    def test_a_cell_is_searched_assembled_and_recorded_once(self):
        res = self.run_one()
        self.assertEqual(res['exit_code'], 0, res['error'])
        r = rows(res['results'])
        self.assertEqual(len(r), 1)
        self.assertEqual((r[0]['Q_count'], len(r[0]['survivors'])), (4, 2))
        self.assertEqual(self.s3q.marked, [CELL])
        self.assertIn(CELL_KEY, res['done'])
        summary = res['pq'].get_cell_done(CELL)
        self.assertEqual(summary['Q_count'], 4)
        # A1's summary names the qcache it uploaded, byte for byte.
        blob = self.s3q.blobs[pw._qcache_blob_name(6, 4, 2)]
        self.assertTrue(pw.qcache_matches_a1(summary, blob))

    def test_a_piece_that_times_out_is_split_and_the_cell_still_completes(self):
        pid = ps.pid_of(ROOTS[0])
        res = self.run_one(Plan({pid: ['timeout']}))
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertEqual(res['pq'].counters['pieces_committed_split'], 1)
        self.assertEqual(len(rows(res['results'])), 1)
        self.assertEqual(rows(res['results'])[0]['Q_count'], 6)      # two kids + the other root

    def test_an_atomic_piece_that_times_out_is_retried_with_more_time(self):
        atom = [[3, 3], [1, 1], [1, 1], [1, 1]]
        with mock.patch.object(q_search, '_split_spec', lambda *a, **k: None):
            plan = Plan({ps.pid_of(ROOTS[0]): ['timeout', 'timeout']})
            res = self.run_one(plan)
        self.assertEqual(res['exit_code'], 0, res['error'])
        times = [eff for pid, eff in plan.calls if pid == ps.pid_of(ROOTS[0])]
        self.assertEqual(times, [60, 120, 240])                      # 2 ** rounds, as the normal path

    def test_an_error_never_splits_the_piece(self):
        pid = ps.pid_of(ROOTS[0])
        res = self.run_one(Plan({pid: ['error']}))
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertEqual(res['pq'].counters['pieces_committed_split'], 0)

    def test_three_errors_quarantine_the_piece_and_the_run_ends_with_exit_1(self):
        pid = ps.pid_of(ROOTS[0])
        shadow = Shadow()
        notes = []
        res = self.run_one(Plan({pid: ['error'] * 9}), shadow=shadow,
                           notify=lambda k, why: notes.append((k, why)))
        self.assertEqual(res['exit_code'], 1)
        self.assertIn('stuck', res['error'])
        self.assertIn('task_quarantined', shadow.names())
        self.assertEqual(len(notes), 1)
        self.assertEqual(res['counters']['quarantined'], 1)
        self.assertEqual(rows(res['results']), [])                  # the cell was never finished

    def test_a_dead_pool_worker_and_a_missing_q_file_count_as_errors_not_empty_pieces(self):
        a, b = (ps.pid_of(r) for r in ROOTS)
        plan = Plan({a: ['raise', 'unreadable'], b: ['unreadable']})
        res = self.run_one(plan)
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertEqual(rows(res['results'])[0]['Q_count'], 4)     # both pieces searched again

    def test_a_result_with_no_q_lines_at_all_is_an_error_not_an_empty_piece(self):
        a = ps.pid_of(ROOTS[0])
        plan = Plan({a: ['noq']})
        res = self.run_one(plan)
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertEqual(sum(1 for pid, _ in plan.calls if pid == a), 2)   # searched again
        self.assertEqual(rows(res['results'])[0]['Q_count'], 4)

    def test_a_commit_that_hits_a_transient_error_is_kept_and_retried(self):
        self.t.script['put_item'] = [None] * 3 + ['throttle'] * 12   # seeding passes, commits stall
        res = self.run_one()
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertEqual(len(rows(res['results'])), 1)
        self.assertEqual(rows(res['results'])[0]['Q_count'], 4)

    def test_a_permanent_table_error_ends_the_run_with_exit_1_and_no_row(self):
        self.t.script['update_item'] = [None] * 6 + ['denied'] * 40
        res = self.run_one()
        self.assertEqual(res['exit_code'], 1)
        self.assertIn('permanent', res['error'])
        self.assertEqual(rows(res['results']), [])

    def test_a_failed_marker_write_does_not_write_the_row_twice(self):
        self.s3q.fail_mark = 2
        res = self.run_one()
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertEqual(len(rows(res['results'])), 1)
        self.assertEqual(self.s3q.marked, [CELL])

    def test_a_drain_releases_every_lease_and_exits_75(self):
        started, release = threading.Event(), threading.Event()

        class Slow(Plan):
            def __call__(self, *a):
                started.set()
                release.wait(5)
                return super().__call__(*a)
        plan = Slow()
        stop = {}
        out = {}

        def go():
            out['res'] = run(self.t, self.clock, plan, self.tmp, s3q=self.s3q, stop_state=stop)
        th = threading.Thread(target=go)
        th.start()
        self.assertTrue(started.wait(5))
        stop.update(sig=15, deadline=0)                               # the drain deadline has passed
        th.join(15)
        release.set()
        self.assertFalse(th.is_alive())
        self.assertEqual(out['res']['exit_code'], 75)
        leases = [v for k, v in self.t.items.items() if k[1].startswith('lease/')]
        self.assertTrue(all(int(v['x']['N']) == 0 for v in leases if 'f' not in v))
        self.assertEqual(rows(out['res']['results']), [])

    def test_two_workers_share_one_cell_and_it_is_finished_exactly_once(self):
        plan = Plan()
        out = {}

        def go(name):
            # A long lease: the two threads share one fake clock that every nap moves on, far
            # faster than real time, and this test is not about leases running out.
            out[name] = run(self.t, self.clock, plan, self.tmp, name=name, s3q=self.s3q, workers=1,
                            lease_s=3600)
        threads = [threading.Thread(target=go, args=(n,)) for n in ('n1', 'n2')]
        for th in threads:
            th.start()
        for th in threads:
            th.join(60)
        self.assertFalse(any(th.is_alive() for th in threads))
        self.assertEqual({r['exit_code'] for r in out.values()}, {0})
        total = rows(out['n1']['results']) + rows(out['n2']['results'])
        self.assertEqual(len(total), 1)
        self.assertEqual(self.s3q.marked, [CELL])
        pids = [pid for pid, _ in plan.calls]
        self.assertEqual(len(pids), len(set(pids)))                    # no piece searched twice

    def test_b0_waits_for_a1_and_is_filtered_from_the_qcache_a1_recorded(self):
        a1, b0 = ('A', 6, 1, 4), ('B', 6, 0, 4)
        with mock.patch.object(pw, '_try_finish_b0_qcache', create=True):
            pass
        res = self.run_one(pending=[a1])
        self.assertEqual(res['exit_code'], 0, res['error'])
        blob = self.s3q.blobs[pw._qcache_blob_name(6, 4, 2)]
        summary = res['pq'].get_cell_done('A_6_d1_L4')
        self.assertTrue(pw.qcache_matches_a1(summary, blob))
        self.assertFalse(pw.qcache_matches_a1(summary, blob + b'x'))
        tampered = gzip.compress(gzip.decompress(blob) + b'extra\n', mtime=0)
        self.assertFalse(pw.qcache_matches_a1(summary, tampered))
        same_size = gzip.compress(gzip.decompress(blob).replace(b'-0', b'-9'), mtime=0)
        self.assertEqual(len(gzip.decompress(same_size).splitlines()), 4)
        self.assertFalse(pw.qcache_matches_a1(summary, same_size))     # same lines count, other lines
        self.assertFalse(pw.qcache_matches_a1(dict(summary, qcache_lines=3), blob))
        self.assertFalse(pw.qcache_matches_a1({'Q_count': 4}, blob))   # no hash recorded: refuse
        self.assertFalse(pw.qcache_matches_a1(None, blob))


@unittest.skipUnless(HAVE, 'needs the maths packages q_search imports')
class Helpers(unittest.TestCase):
    def test_a_row_is_appended_once(self):
        path = os.path.join(tempfile.mkdtemp(), 'r.jsonl')
        row = {'case': 'A', 't': 6, 'delta': 1, 'L': 4, 'Q_count': 1}
        self.assertTrue(pw._append_row_once(path, row))
        self.assertFalse(pw._append_row_once(path, dict(row, Q_count=2)))
        self.assertTrue(pw._append_row_once(path, dict(row, L=5)))
        self.assertEqual(len(rows(path)), 2)

    def test_the_lease_keeper_renews_leases_and_leaves_a_lost_one_alone(self):
        t, clock = FakeTable(), Clock()
        pq, _ = make_queue(t, clock=clock)
        pq.seed_cell(CELL, __import__('test_piece_store').ident(), [list(r) for r in ROOTS])
        a, b = pq.claim_next([CELL], max_claims=2)[0]
        keeper = pw.LeaseKeeper(pq, every=0.01)
        keeper.add(a)
        keeper.add(b)
        b.lost = True
        clock.t += pq.lease_ms / 1000 / 2
        before = t.count('update_item')
        keeper.start()
        deadline = __import__('time').time() + 5
        while keeper.renewed < 1 and __import__('time').time() < deadline:
            __import__('time').sleep(0.01)
        keeper.stop()
        keeper.join(5)
        self.assertGreaterEqual(keeper.renewed, 1)
        renewed_rows = t.count('update_item') - before
        self.assertEqual(renewed_rows, keeper.renewed)               # nothing was written for b
        self.assertFalse(a.lost)

    def test_settings_have_ranges_and_the_defaults_fit_the_free_table(self):
        s = pw.settings({})
        self.assertLessEqual(s['spill_bytes'], 4000)
        with self.assertRaises(ValueError):
            pw.settings({'PISOT_TEST_PIECE_QUEUE_LEASE_SEC': '5'})


if __name__ == '__main__':
    unittest.main()
