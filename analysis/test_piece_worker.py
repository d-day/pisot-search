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
import time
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
    from test_piece_queue_dynamo import Clock, Crash, FakeTable, Mortal, make_queue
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
        return True                     # the real S3Queue.put_blob answers True iff it wrote

    def mark_done(self, cell, row):
        if self.fail_mark:
            self.fail_mark -= 1
            raise RuntimeError('mark_done: S3 said no')       # the real queue raises RuntimeError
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
        shadow=None, done=None, config=None, lease_s=300, client=None, results_name=None,
        share=None, **kw):
    from test_piece_queue_dynamo import FakeBlobs
    cfg_use = config or cfg()
    pq, _ = make_queue(client or table, owner=f'{name}/aaaa', clock=clock, spill_bytes=3000,
                       lease_s=lease_s, blob_store=FakeBlobs(),
                       io_workers=cfg_use.get('io_workers', 1),
                       table_units=cfg_use.get('table_units', 25))
    results = os.path.join(tmp, results_name or f'results-{name}.jsonl')
    done = set() if done is None else done
    with mock.patch.object(pw, '_run_piece_isolated', plan), \
            mock.patch.object(pw, '_first_queue_for', lambda k, tk: [list(r) for r in ROOTS]), \
            mock.patch.object(pw, 'cleanup_piece', lambda *a: None):
        res = pw.run_piece_queue(
            pq=pq, cfg=config or cfg(), pending=list(pending or [CELL_KEY]), done=done, s3q=s3q,
            results_path=results, caps={'mode': 'x', 'version': 1}, trace_k=2, workers=workers,
            sub_timeout=60, max_subtasks=0, shadow=shadow or Shadow(),
            live_caps=types.SimpleNamespace(keys=set()), stop_state={} if stop_state is None else stop_state,
            pool_init=None, pause_enum_q=lambda: None, share_long_pieces=share or (lambda *a: 0),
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

    def test_the_row_carries_the_origin_it_was_given_and_the_digests_do_not_change(self):
        import row_origin
        plain = self.run_one()
        self.assertEqual(plain['exit_code'], 0, plain['error'])
        self.assertNotIn('origin', rows(plain['results'])[0])
        self.t, self.clock, self.s3q = FakeTable(), Clock(), FakeS3Q()
        o = row_origin.build('', 'abc123', table='tab', region='reg', namespace='proof/x')
        res = self.run_one(origin=o, results_name='with-origin.jsonl')
        self.assertEqual(res['exit_code'], 0, res['error'])
        got = rows(res['results'])[0]
        self.assertEqual(got['origin'], o)
        self.assertEqual(row_origin.problems(got), [])
        self.assertEqual(got['coverage'], rows(plain['results'])[0]['coverage'])

    def test_a_worker_origin_carries_every_search_switch(self):
        """What the worker hands the loop (worker._search_switches) has a value for every name in
        row_origin.SEARCH_SWITCHES, and the finished row carries all of them (#942)."""
        import row_origin
        import worker
        got = worker._search_switches('0123abcdef45', {})
        self.assertEqual(list(got), list(row_origin.SEARCH_SWITCHES))
        self.assertEqual(got, {'enum_q_version': q_search.ENUM_Q_VERSION, 'caps_version': '0123abcdef45',
                               'qcache_reuse': True, 'enum_env': q_search.ENUM_ENV_NONE})
        o = row_origin.build('', 'abc123', table='tab', region='reg', namespace='proof/x', **got)
        res = self.run_one(origin=o)
        self.assertEqual(res['exit_code'], 0, res['error'])
        row = rows(res['results'])[0]
        self.assertEqual(row_origin.problems(row), [])
        self.assertEqual(row_origin.switch_values(row['origin']),
                         (q_search.ENUM_Q_VERSION, '0123abcdef45', True, q_search.ENUM_ENV_NONE))

    def test_cache_reuse_is_written_explicitly_on_and_off(self):
        import worker
        for env, want in (({}, True), ({'PISOT_QCACHE_REUSE': '1'}, True), ({'PISOT_QCACHE_REUSE': ''}, True),
                          ({'PISOT_QCACHE_REUSE': '0'}, False), ({'PISOT_QCACHE_REUSE': 'off'}, False)):
            self.assertIs(worker._search_switches('abc', env)['qcache_reuse'], want, env)

    def test_a_switch_the_worker_cannot_supply_stops_it_before_any_row(self):
        import row_origin
        import worker
        wider = dict(row_origin.SEARCH_SWITCHES, walk_mode=lambda v: True)
        with mock.patch.object(row_origin, 'SEARCH_SWITCHES', wider):
            with self.assertRaises(RuntimeError) as cm:
                worker._search_switches('abc', {})
        self.assertIn('walk_mode', str(cm.exception))

    # ---- FANOUT: the children of a piece that stopped early are halved at once ----

    CURSOR = [3, 2, 1]

    def stopped_early(self):
        """A plan whose first root piece stops once at CURSOR (status 'resumed'); the rest is done."""
        pid0 = ps.pid_of(ROOTS[0])
        outer = self

        class Stops(Plan):
            def __call__(self, case, t, delta, L, spec, eff, trace_k):
                res = super().__call__(case, t, delta, L, spec, eff, trace_k)
                if ps.pid_of(spec) == pid0 and res['status'] == 'done':
                    res['status'], res['resume_cursor'] = 'resumed', list(outer.CURSOR)
                return res
        kids = q_search._continue_specs(ROOTS[0], self.CURSOR, 6, 4,
                                        q_search.ceiling('A', 6, 1, 4, trace_k=2),
                                        depth=q_search._split_depth(6))
        return Stops(), kids

    def test_fanout_is_off_by_default_and_a_stopped_piece_commits_its_children_whole(self):
        plan, kids = self.stopped_early()
        res = self.run_one(plan)
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertEqual(res['pq'].counters['pieces_committed_split'], 0)
        self.assertNotIn('fanout_splits', res['counters'])
        searched = {pid for pid, _ in plan.calls}
        for kid in kids:
            self.assertIn(ps.pid_of(kid), searched)

    def test_fanout_halves_the_last_child_then_its_halves_and_the_cell_still_completes(self):
        plan, kids = self.stopped_early()
        shadow = Shadow()
        res = self.run_one(plan, shadow=shadow, config=cfg(fanout=2))
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertEqual(len(rows(res['results'])), 1)
        c = res['counters']
        self.assertEqual((c['fanout_splits'], c['fanout_partials']), (2, 1))
        self.assertEqual(res['pq'].counters['pieces_committed_split'], 2)
        ceil = q_search.ceiling('A', 6, 1, 4, trace_k=2)
        queue = [k for k in kids if not q_search._spec_resume(k)][-1:]
        split, made = [], 0
        while queue and made < 2:
            spec = queue.pop(0)
            halves = q_search._split_spec(q_search._spec_ranges(spec), 6, 4, ceil,
                                          depth=q_search._split_depth(6))
            if halves:
                split.append(ps.pid_of(spec))
                made += 1
                queue.extend(halves)
        searched = {pid for pid, _ in plan.calls}
        self.assertEqual(len(split), 2)
        self.assertEqual(split[0], ps.pid_of(kids[-1]))        # the last child goes first
        for pid in split:                       # halved pieces are never searched whole
            self.assertNotIn(pid, searched)
        for kid in kids[:-1]:                   # the resume child and the nearer siblings run whole
            self.assertIn(ps.pid_of(kid), searched)
        self.assertIn(ps.pid_of([k for k in kids if q_search._spec_resume(k)][0]), searched)
        fanned = [kw for name, kw in shadow.events if name == 'pieces_fanned']
        self.assertEqual([kw['splits'] for kw in fanned], [2])

    def test_a_fanned_out_cell_keeps_solutions_and_holds(self):
        """From the piece that stopped early, and saved on this node for a survivor that a fanned-out
        piece then found EMPTY."""
        found = {'lll_status': 'FOUND', 'pisot_solutions': [{'P_desc': [1, -1, -1]}]}
        held = {'lll_status': 'BUDGET_EXCEEDED', 'lll_method': 'astra_unresolved'}
        for strong in (found, held):
            for io_workers in (1, 4):
                with self.subTest(strong['lll_status'], io_workers=io_workers), tempfile.TemporaryDirectory() as ckpt, \
                        mock.patch.object(q_search, 'CKPT_DIR', ckpt):
                    stops, _kids = self.stopped_early()
                    qs = {}

                    def plan(case, t, delta, L, spec, eff, trace_k):
                        res = stops(case, t, delta, L, spec, eff, trace_k)
                        q = qs.setdefault(ps.pid_of(spec), [4, len(qs)])
                        own = strong if res['status'] == 'resumed' else {'lll_status': 'EMPTY'}
                        if res['status'] != 'resumed' and len(qs) == len(ROOTS) + 3:
                            q_search.keep_evidence(*CELL_KEY, [dict(strong, Q=q)])      # known here, not to the piece
                            saved.append(q)
                        res['survivors'] = [dict(own, Q=q)]
                        return res
                    saved = []
                    self.t, self.clock, self.s3q = FakeTable(), Clock(), FakeS3Q()
                    res = self.run_one(plan, config=cfg(fanout=3, io_workers=io_workers), workers=1,
                                       results_name=f'{strong["lll_status"]}{io_workers}.jsonl')
                    self.assertEqual(res['exit_code'], 0, res['error'])
                    self.assertGreater(res['counters']['fanout_splits'], 0)
                    self.assertEqual(len(saved), 1)
                    row, = rows(res['results'])
                    self.assertEqual(len(row['survivors']), len(qs))
                    kept = [s['Q'] for s in row['survivors'] if s['lll_status'] != 'EMPTY']
                    self.assertEqual(sorted(kept), sorted([qs[ps.pid_of(ROOTS[0])], saved[0]]))

    def test_the_audit_accepts_a_cell_whose_stopped_piece_was_fanned_out(self):
        import audit_cell
        plan, _kids = self.stopped_early()
        res = self.run_one(plan, config=cfg(fanout=3))
        self.assertEqual(res['exit_code'], 0, res['error'])
        rep = audit_cell.audit(res['pq'].store, CELL_KEY, rows(res['results'])[0], None)
        # This harness seeds two made-up first pieces, so the audit's "roots.json is what
        # load_or_init_split makes" check cannot pass here; every other check must.
        others = [m for m in rep.failed if not m.startswith('roots.json has')]
        self.assertEqual(others, [], rep.text(CELL))
        self.assertTrue(any('lists exactly the children' in m for m in rep.passed), rep.text(CELL))

    def test_fanout_stops_at_its_budget_and_never_splits_the_resume_child(self):
        plan, kids = self.stopped_early()
        res = self.run_one(plan, config=cfg(fanout=1))
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertEqual(res['counters']['fanout_splits'], 1)
        resume_pid = ps.pid_of([k for k in kids if q_search._spec_resume(k)][0])
        self.assertIn(resume_pid, {pid for pid, _ in plan.calls})

    def test_the_fanout_setting_is_a_whole_number_from_0_to_16(self):
        self.assertEqual(pw.settings({})['fanout'], 0)
        self.assertEqual(pw.settings({pw.FANOUT_ENV: '16'})['fanout'], 16)
        for bad in ('17', '-1', 'x', '1.5'):
            with self.assertRaises(ValueError):
                pw.settings({pw.FANOUT_ENV: bad})

    def test_each_piece_note_says_where_its_time_went_and_how_long_it_waited(self):
        class Timed(Plan):
            def __call__(self, *a):
                res = super().__call__(*a)
                res['phases'] = {'enum_sec': 1.25, 'qparts_sec': 0.5, 'filter_sec': 2.0,
                                 't_end': time.time() - 3.0}
                return res

        shadow = Shadow()
        res = self.run_one(Timed(), shadow=shadow)
        self.assertEqual(res['exit_code'], 0, res['error'])
        notes = [kw for name, kw in shadow.events if name == 'subtask_attempt']
        self.assertEqual(len(notes), 2)
        for n in notes:
            self.assertEqual(n['phases'], {'enum_sec': 1.25, 'qparts_sec': 0.5, 'filter_sec': 2.0})
            self.assertGreaterEqual(n['collect_wait_sec'], 3.0)      # t_end was 3 s ago
            self.assertGreaterEqual(n['commit_sec'], 0.0)
            self.assertEqual((n['n_children'], n['children']), (0, []))

    def test_a_piece_with_no_timings_still_gets_a_note_without_them(self):
        shadow = Shadow()
        self.run_one(shadow=shadow)
        notes = [kw for name, kw in shadow.events if name == 'subtask_attempt']
        self.assertEqual(len(notes), 2)
        for n in notes:
            self.assertEqual(n['phases'], {})
            self.assertNotIn('collect_wait_sec', n)
            self.assertIn('commit_sec', n)

    def test_the_summary_counts_the_dispatch_thread_time_and_each_cell_notes_its_assembly(self):
        shadow = Shadow()
        res = self.run_one(shadow=shadow)
        c = res['counters']
        for name in ('claim', 'commit', 'assemble', 'assembly_try', 'assembly_data',
                     'assembly_finish', 'refresh', 'wait'):
            self.assertIn(f'dispatch_{name}_sec', c, name)
            self.assertIn(f'dispatch_{name}_n', c, name)
        self.assertEqual(c['dispatch_commit_n'], 2)             # one commit per piece
        self.assertEqual(c['dispatch_assembly_data_n'], 1)
        self.assertEqual(c['dispatch_assembly_finish_n'], 1)
        asm = [kw for name, kw in shadow.events if name == 'cell_assembled']
        self.assertEqual(len(asm), 1)
        self.assertEqual(asm[0]['cell'], CELL)
        for f in ('try_sec', 'data_sec', 'finish_sec', 'leaves', 'splits'):
            self.assertIn(f, asm[0])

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
        self.s3q.fail_mark = 6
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
        keeper = pw.LeaseKeeper(pq, 2, every=0.01, mono=clock)
        keeper.add(a)
        keeper.add(b)
        b.lost = True
        clock.t += pq.lease_ms / 1000 / 2
        lease_writes = lambda: sum(1 for c in t.calls if c[0] == 'update_item' and c[2].startswith('lease/'))
        before = lease_writes()
        keeper.start()
        deadline = __import__('time').time() + 5
        while keeper.renewed < 1 and __import__('time').time() < deadline:
            __import__('time').sleep(0.01)
        keeper.stop()
        keeper.join(5)
        self.assertGreaterEqual(keeper.renewed, 1)
        renewed_rows = lease_writes() - before
        self.assertEqual(renewed_rows, keeper.renewed)               # nothing was written for b
        self.assertFalse(a.lost)

    def test_settings_have_ranges_and_the_defaults_fit_the_free_table(self):
        s = pw.settings({})
        self.assertLessEqual(s['spill_bytes'], 4000)
        with self.assertRaises(ValueError):
            pw.settings({'PISOT_TEST_PIECE_QUEUE_LEASE_SEC': '5'})


@unittest.skipUnless(HAVE, 'needs the maths packages q_search imports')
class Survival(unittest.TestCase):
    """Bad moments and dead processes at every step of a cell's life."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def clean_run(self):
        t, clock, s3q = FakeTable(), Clock(), FakeS3Q()
        res = run(t, clock, Plan(), self.tmp, s3q=s3q, results_name='clean.jsonl', workers=1)
        self.assertEqual(res['exit_code'], 0, res['error'])
        return len(t.calls)

    def test_a_burst_of_failed_calls_at_any_point_never_loses_or_doubles_the_cell(self):
        n = self.clean_run()
        for start in range(0, n, max(1, n // 24)):
            with self.subTest(burst_from_call=start):
                t, clock, s3q = FakeTable(), Clock(), FakeS3Q()
                t.fail_when = lambda op, pk, sk, a=start: a <= len(t.calls) - 1 < a + 7
                name = f'burst{start}.jsonl'
                res = run(t, clock, Plan(), self.tmp, s3q=s3q, results_name=name, workers=1)
                self.assertEqual(res['exit_code'], 0, res['error'])
                r = rows(res['results'])
                self.assertEqual((len(r), r[0]['Q_count']), (1, 4))
                self.assertEqual(res['pq'].get_cell_done(CELL)['Q_count'], 4)

    def test_a_process_that_dies_at_any_step_leaves_a_cell_the_next_run_finishes_once(self):
        n = self.clean_run()
        crashes = 0
        for die_at in range(1, n + 4, max(1, n // 24)):
            with self.subTest(dies_at_call=die_at):
                t, clock, s3q = FakeTable(), Clock(), FakeS3Q()
                name = f'die{die_at}.jsonl'
                crashed = False
                try:
                    with mock.patch.object(threading, 'excepthook', lambda args: None):
                        run(t, clock, Plan(), self.tmp, s3q=s3q, client=Mortal(t, die_at),
                            results_name=name, workers=1)
                except Crash:
                    crashed = True
                    crashes += 1
                clock.t += 1000                                  # every lease the dead node held ran out
                path = os.path.join(self.tmp, name)
                done = {(r['case'], r['t'], r['delta'], r['L']) for r in rows(path)}
                res = run(t, clock, Plan(), self.tmp, s3q=s3q, name='n2', results_name=name,
                          workers=1, done=done, pending=[] if done else [CELL_KEY])
                self.assertEqual(res['exit_code'], 0, (crashed, res['error']))
                self.assertEqual(len(rows(path)), 1)             # one row, however it was cut short
                summary = res['pq'].get_cell_done(CELL)
                self.assertEqual(summary['Q_count'], 4)          # and the cell is finished for everyone
                self.assertIn(CELL, s3q.marked)
        self.assertGreaterEqual(crashes, 15)          # most of the points really were mid-run

    def test_a_failed_seal_does_not_hang_a_lone_node(self):
        t, clock, s3q = FakeTable(), Clock(), FakeS3Q()
        seals = {'n': 0}

        def fail_first_seals(op, pk, sk):
            if op == 'update_item' and sk.startswith('lease/') and 'lease/__' not in sk:
                seals['n'] += 1
                return 7 <= seals['n'] <= 14
            return False
        t.fail_when = fail_first_seals
        res = run(t, clock, Plan(), self.tmp, s3q=s3q, results_name='seal.jsonl', workers=1)
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertEqual(len(rows(res['results'])), 1)

    def test_a_cell_whose_last_run_stopped_before_its_summary_is_finished_on_the_next_start(self):
        t, clock, s3q = FakeTable(), Clock(), FakeS3Q()
        first = run(t, clock, Plan(), self.tmp, s3q=s3q, results_name='r.jsonl', workers=1)
        self.assertEqual(first['exit_code'], 0)
        # Take the summary away, as if the node had died between its row and done/cell.json.
        pk = first['pq']._pk_cell(CELL)
        del t.items[(pk, 'done/cell.json')]
        t.items[(pk, 'lease/__assemble__')].pop('f', None)      # the dead node never sealed it
        run_pk = first['pq']._pk_run()
        t.items[(run_pk, f'cell/{CELL}')] = {'pk': {'S': run_pk}, 'sk': {'S': f'cell/{CELL}'},
                                             's': {'S': 'open'}}
        clock.t += 1000
        done = {CELL_KEY}
        again = run(t, clock, Plan(), self.tmp, s3q=s3q, name='n1', results_name='r.jsonl',
                    workers=1, done=done, pending=[])
        self.assertEqual(again['exit_code'], 0, again['error'])
        self.assertEqual(len(rows(first['results'])), 1)
        self.assertEqual(again['pq'].get_cell_done(CELL)['Q_count'], 4)

    def test_a_busy_node_splits_for_idle_cores_on_another_node(self):
        t, clock, s3q = FakeTable(), Clock(), FakeS3Q()
        other, _ = make_queue(t, owner='n2/bbbb', clock=clock)
        other.heartbeat(8, 8)                                # another node with 8 idle cores
        asks, release = [], threading.Event()

        class Slow(Plan):
            def __call__(self, *a):
                release.wait(20)
                return super().__call__(*a)

        def share(n, sec, asked):
            asks.append(n)
            release.set()
            return n
        res = run(t, clock, Slow(), self.tmp, s3q=s3q, results_name='share.jsonl', workers=2,
                  config=cfg(share_sec=1.0), share=share)
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertTrue(asks and asks[0] == 2, asks)         # both busy cores asked to split at once
        self.assertGreaterEqual(res['pieces_shared'], 2)

    def test_leases_won_but_never_started_are_given_back_when_seeding_hits_a_bad_moment(self):
        t, clock, s3q = FakeTable(), Clock(), FakeS3Q()
        second = ('A', 6, 1, 5)
        n = {'k': 0}

        def fail_second_roots(op, pk, sk):
            if op == 'put_item' and sk == 'roots.json' and 'A_6_d1_L5' in pk:
                n['k'] += 1
                return n['k'] <= 12                  # outlasts the store's own retries once
            return False
        t.fail_when = fail_second_roots
        out = {}
        th = threading.Thread(target=lambda: out.update(res=run(
            t, clock, Plan(), self.tmp, s3q=s3q, results_name='orph.jsonl', workers=3,
            pending=[CELL_KEY, second])))
        th.start()
        th.join(60)
        self.assertFalse(th.is_alive(), 'the worker holds leases it never started')
        self.assertEqual(out['res']['exit_code'], 0, out['res']['error'])
        self.assertEqual(len(rows(out['res']['results'])), 2)

    def test_a_cell_whose_pieces_fail_the_assembly_check_is_blocked_and_the_run_ends_with_exit_1(self):
        t, clock, s3q = FakeTable(), Clock(), FakeS3Q()
        state = {'done': False}

        def tamper(op, pk, sk):
            if op == 'query' and sk == 'out/' and not state['done']:
                state['done'] = True
                for key, item in t.items.items():
                    if key[1].startswith('out/'):
                        rec = json.loads(bytes(item['b']['B']))
                        if rec['kind'] == 'done':
                            rec['Q_count'] = 9                 # the record claims lines the file lacks
                            item['b'] = {'B': json.dumps(rec).encode()}
                            break
            return False
        t.fail_when = tamper
        res = run(t, clock, Plan(), self.tmp, s3q=s3q, results_name='block.jsonl', workers=1)
        self.assertEqual(res['exit_code'], 1)
        self.assertIn('cannot be assembled', res['error'])
        self.assertIn('Q_count=9', res['error'])
        self.assertEqual(rows(res['results']), [])
        self.assertEqual(s3q.marked, [])
        self.assertEqual(res['counters']['blocked_cells'], 1)


@unittest.skipUnless(HAVE, 'needs the maths packages q_search imports')
class FromTheQcache(unittest.TestCase):
    """B0 is filtered from A1's saved Q lines only when they are the ones A1 recorded."""

    B0 = ('B', 6, 0, 4)

    def run_both(self, tamper=False):
        t, clock, s3q = FakeTable(), Clock(), FakeS3Q()
        tmp = tempfile.mkdtemp()
        orig = pw.cleanup_piece
        filtered = []

        def fake_filter(case, t_, delta, L, lines, trace_k):
            filtered.append(len(lines))
            return [], {'prefilter_rejected': 0, 'mod2_rejected': 0, 'exact_checked': 0}

        class Tamper(FakeS3Q):
            def get_blob(self, name):
                blob = super().get_blob(name)
                if tamper and blob is not None:
                    return gzip.compress(gzip.decompress(blob).replace(b'-0', b'-9'), mtime=0)
                return blob
        s3q = Tamper()
        with mock.patch.object(pw, '_filter_chunk', fake_filter):
            res = run(t, clock, Plan(), tmp, s3q=s3q, pending=[CELL_KEY, self.B0], workers=2)
        return res, filtered

    def test_b0_is_filtered_from_the_qcache_a1_recorded(self):
        res, filtered = self.run_both()
        self.assertEqual(res['exit_code'], 0, res['error'])
        got = {(r['case'], r['delta']): r for r in rows(res['results'])}
        self.assertTrue(got[('B', 0)]['qcache_hit'])
        self.assertEqual(filtered and sum(filtered), 4)         # all of A1's four lines

    def test_b0_is_searched_the_usual_way_when_the_blob_is_not_the_one_a1_recorded(self):
        res, filtered = self.run_both(tamper=True)
        self.assertEqual(res['exit_code'], 0, res['error'])
        got = {(r['case'], r['delta']): r for r in rows(res['results'])}
        self.assertFalse(got[('B', 0)]['qcache_hit'])
        self.assertEqual(filtered, [])


@unittest.skipUnless(HAVE, 'needs the maths packages q_search imports')
class Keeper(unittest.TestCase):
    def test_the_heartbeat_comes_from_the_keeper_at_the_right_pace_and_offers_no_cores_on_a_drain(self):
        t, clock = FakeTable(), Clock()
        pq, _ = make_queue(t, clock=clock)
        keeper = pw.LeaseKeeper(pq, 4, every=1.0, mono=clock)
        keeper.idle = 4
        for _ in range(25):                  # 25 s of fake time
            keeper.tick()
            clock.t += 1.0
        self.assertEqual(keeper.beats, 3)                       # every 10 s, not every second
        keeper.idle = 0
        keeper.tick()
        self.assertEqual(keeper.beats, 4)                       # a busy/idle flip is sent soon
        clock.t += 3
        keeper.idle = 4
        keeper.tick()
        self.assertEqual(keeper.beats, 5)
        clock.t += 3
        keeper.stopping = True
        keeper.tick()
        self.assertEqual(keeper.beats, 6)
        hb = [v for k, v in t.items.items() if k[1].startswith('heartbeat/')][0]
        self.assertEqual(int(hb['i']['N']), 0)                  # nothing offered while draining


class StubQueue:
    """Just what LeaseKeeper.tick calls, so the table re-read interval can be watched on a fake clock."""

    def __init__(self):
        self.waited = 0.0
        self.refreshes = 0

    def due(self, lease):
        return False

    def heartbeat(self, workers, idle):
        pass

    def fleet_demand(self):
        return {'nodes': 1, 'total_cores': 4, 'idle_cores': 4, 'other_idle_cores': 0, 'busy_nodes': 0}

    def set_fleet_nodes(self, *a, **kw):
        pass

    def waited_total(self):
        return self.waited

    def refresh_table_units(self, **kw):
        self.refreshes += 1


@unittest.skipUnless(HAVE, 'needs the maths packages q_search imports')
class TableRereadWhilePaced(unittest.TestCase):
    def run_keeper(self, paced_sec, seconds, waits_until=0):
        pq, clock = StubQueue(), Clock()
        keeper = pw.LeaseKeeper(pq, 4, every=1.0, mono=clock, paced_refresh_sec=paced_sec)
        for sec in range(seconds):
            if sec < waits_until:
                pq.waited += 0.5                # the node waited for the budget this second
            keeper.tick()
            clock.t += 1.0
        return pq, keeper

    def test_off_by_default_the_table_is_read_every_30_s_even_when_paced(self):
        pq, keeper = self.run_keeper(0.0, 61, waits_until=61)
        self.assertEqual(pq.refreshes, 3)                       # at 0, 30 and 60 s
        self.assertEqual(keeper.fast_checks, 0)

    def test_when_paced_it_reads_every_few_seconds(self):
        pq, keeper = self.run_keeper(5.0, 30, waits_until=30)
        self.assertGreaterEqual(pq.refreshes, 5)                # 0, 5, 10, 15, 20, 25
        self.assertGreaterEqual(keeper.fast_checks, 4)

    def test_a_node_that_never_waits_keeps_the_30_s_pace(self):
        pq, keeper = self.run_keeper(5.0, 61, waits_until=0)
        self.assertEqual(pq.refreshes, 3)
        self.assertEqual(keeper.fast_checks, 0)

    def test_it_goes_back_to_30_s_after_the_waiting_stops(self):
        pq, keeper = self.run_keeper(5.0, 60, waits_until=8)    # waits for 8 s, then not at all
        # fast reads while paced and for 10 s after (to about 18 s), then the 30 s pace
        self.assertLessEqual(pq.refreshes, 8)
        self.assertGreaterEqual(pq.refreshes, 4)

    def test_the_setting_has_a_range_and_is_5_s_by_default(self):
        self.assertEqual(pw.settings({})['table_refresh_paced_sec'], 5.0)
        self.assertEqual(pw.settings({'PISOT_TEST_PIECE_QUEUE_TABLE_REFRESH_PACED_SEC': '0'})['table_refresh_paced_sec'], 0.0)
        self.assertEqual(pw.settings({'PISOT_TEST_PIECE_QUEUE_TABLE_REFRESH_PACED_SEC': '5'})['table_refresh_paced_sec'], 5.0)
        for bad in ('31', '-1', 'x'):
            with self.assertRaises(ValueError):
                pw.settings({'PISOT_TEST_PIECE_QUEUE_TABLE_REFRESH_PACED_SEC': bad})

    def test_waited_total_is_the_budgets_cumulative_waiting(self):
        from piece_queue_dynamo import DynamoPieceQueue
        none = types.SimpleNamespace(budget=None)
        self.assertEqual(DynamoPieceQueue.waited_total(none), 0.0)
        budget = types.SimpleNamespace(snapshot_delta=lambda: {'waited_s': 12.5})
        self.assertEqual(DynamoPieceQueue.waited_total(types.SimpleNamespace(budget=budget)), 12.5)
        broken = types.SimpleNamespace(snapshot_delta=lambda: 1 / 0)
        self.assertEqual(DynamoPieceQueue.waited_total(types.SimpleNamespace(budget=broken)), 0.0)


def run_bounded(*a, seconds=60, **kw):
    """run(), but a hang is a failed test, not a stuck suite."""
    out = {}

    def go():
        try:
            out['res'] = run(*a, **kw)
        except BaseException as exc:          # noqa: BLE001 - reported below
            out['exc'] = exc
    th = threading.Thread(target=go, daemon=True)
    th.start()
    th.join(seconds)
    if th.is_alive():
        raise AssertionError('the worker did not finish: it hangs')
    if 'exc' in out:
        raise out['exc']
    return out['res']


class MarkerOutage(FakeS3Q):
    """The S3 marker cannot be written while the fake clock is inside [start, start + seconds)."""

    def __init__(self, clock, seconds):
        super().__init__()
        self.clock, self.start, self.seconds = clock, clock.t, seconds

    def mark_done(self, cell, row):
        if self.start <= self.clock.t < self.start + self.seconds:
            raise RuntimeError('mark_done: S3 said no')
        super().mark_done(cell, row)


@unittest.skipUnless(HAVE, 'needs the maths packages q_search imports')
class ReviewedAgain(unittest.TestCase):
    """What the second fresh review found: hangs, a restart that gave up early, a torn last line."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def clean_calls(self, **kw):
        t, clock = FakeTable(), Clock()
        res = run(t, clock, Plan(), self.tmp, s3q=FakeS3Q(), results_name='clean.jsonl', **kw)
        self.assertEqual(res['exit_code'], 0, res['error'])
        return len(t.calls)

    def test_a_burst_of_failures_during_the_first_splits_does_not_hang_a_lone_node(self):
        n = self.clean_calls(workers=2, config=cfg(proactive_split=True))
        for start in range(0, n, max(1, n // 16)):
            with self.subTest(burst_from_call=start):
                t, clock = FakeTable(), Clock()
                t.fail_when = lambda op, pk, sk, a=start: a <= len(t.calls) - 1 < a + 9
                res = run_bounded(t, clock, Plan(), self.tmp, s3q=FakeS3Q(), workers=2,
                                  config=cfg(proactive_split=True), results_name=f'p{start}.jsonl')
                self.assertEqual(res['exit_code'], 0, res['error'])
                self.assertEqual(len(rows(res['results'])), 1)

    def test_an_upload_that_never_works_ends_the_run_with_exit_1_after_fifteen_minutes(self):
        t, clock = FakeTable(), Clock()
        t.fail_when = lambda op, pk, sk: op == 'put_item' and sk.startswith('out/')
        res = run_bounded(t, clock, Plan(), self.tmp, s3q=FakeS3Q(), workers=1,
                          results_name='nope.jsonl')
        self.assertEqual(res['exit_code'], 1)
        self.assertIn('could not be committed', res['error'])
        self.assertEqual(rows(res['results']), [])

    def test_a_b0_filter_that_always_fails_ends_with_the_cell_searched_the_usual_way(self):
        b0 = ('B', 6, 0, 4)

        def broken(*a, **k):
            raise RuntimeError('the filter is broken')
        t, clock = FakeTable(), Clock()
        with mock.patch.object(pw, '_filter_chunk', broken):
            res = run_bounded(t, clock, Plan(), self.tmp, s3q=FakeS3Q(), workers=2,
                              pending=[CELL_KEY, b0], results_name='b0.jsonl')
        self.assertEqual(res['exit_code'], 0, res['error'])
        got = {(r['case'], r['delta']): r for r in rows(res['results'])}
        self.assertEqual(set(got), {('A', 1), ('B', 0)})
        self.assertFalse(got[('B', 0)]['qcache_hit'])

    def test_a_restart_before_the_dead_runs_assembly_lease_runs_out_still_finishes_the_cell(self):
        t, clock, s3q = FakeTable(), Clock(), FakeS3Q()
        first = run(t, clock, Plan(), self.tmp, s3q=s3q, results_name='r.jsonl', workers=1)
        self.assertEqual(first['exit_code'], 0)
        pk = first['pq']._pk_cell(CELL)
        del t.items[(pk, 'done/cell.json')]
        lease = t.items[(pk, 'lease/__assemble__')]
        lease.pop('f', None)                                    # never sealed
        lease['o'] = {'S': 'dead/zzzz'}
        lease['x'] = {'N': str(int(clock.t * 1000) + 120_000)}  # still held for two more minutes
        run_pk = first['pq']._pk_run()
        t.items[(run_pk, f'cell/{CELL}')] = {'pk': {'S': run_pk}, 'sk': {'S': f'cell/{CELL}'},
                                             's': {'S': 'open'}}
        again = run_bounded(t, clock, Plan(), self.tmp, s3q=s3q, name='n1', results_name='r.jsonl',
                            workers=1, done={CELL_KEY}, pending=[])
        self.assertEqual(again['exit_code'], 0, again['error'])
        self.assertEqual(again['pq'].get_cell_done(CELL)['Q_count'], 4)
        self.assertEqual(len(rows(first['results'])), 1)

    def test_a_marker_outage_of_a_few_minutes_is_waited_out_and_a_long_one_ends_the_run(self):
        t, clock = FakeTable(), Clock()
        res = run_bounded(t, clock, Plan(), self.tmp, s3q=MarkerOutage(clock, 240), workers=1,
                          results_name='short.jsonl')
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertEqual(len(rows(res['results'])), 1)
        t, clock = FakeTable(), Clock()
        res = run_bounded(t, clock, Plan(), self.tmp, s3q=MarkerOutage(clock, 5000), workers=1,
                          results_name='long.jsonl')
        self.assertEqual(res['exit_code'], 1)
        self.assertIn('could not be finished', res['error'])

    def test_a_half_written_last_line_is_cut_off_and_a_whole_one_only_gets_its_line_break(self):
        row5 = {'case': 'A', 't': 5, 'delta': 1, 'L': 3}
        path = os.path.join(self.tmp, 'torn.jsonl')
        with open(path, 'w') as f:
            f.write(json.dumps(row5) + '\n{"case": "A", "t"')
        self.assertTrue(pw._append_row_once(path, {'case': 'A', 't': 6, 'delta': 1, 'L': 4}))
        with open(path) as f:
            lines = f.read().splitlines()
        self.assertEqual([json.loads(ln)['t'] for ln in lines], [5, 6])   # every line reads; no half row
        whole = os.path.join(self.tmp, 'whole.jsonl')
        with open(whole, 'w') as f:
            f.write(json.dumps(row5))                                     # a full row, no line break
        self.assertTrue(pw._append_row_once(whole, {'case': 'A', 't': 6, 'delta': 1, 'L': 4}))
        self.assertEqual([r['t'] for r in rows(whole)], [5, 6])

    def test_an_error_nobody_planned_for_ends_the_run_with_exit_1_and_a_summary(self):
        t, clock = FakeTable(), Clock()
        from piece_queue_dynamo import DynamoPieceQueue
        with mock.patch.object(DynamoPieceQueue, 'seed_cell', side_effect=ValueError('odd roots')):
            res = run_bounded(t, clock, Plan(), self.tmp, s3q=FakeS3Q(), workers=1,
                              results_name='odd.jsonl')
        self.assertEqual(res['exit_code'], 1)
        self.assertIn('odd roots', res['error'])
        self.assertIn('counters', res)


@unittest.skipUnless(HAVE, 'needs the maths packages q_search imports')
class ReviewedThrice(unittest.TestCase):
    """What the third fresh review found: outages whose clock a slow attempt could keep resetting,
    a restart that waited for ever, a B0 searched again for a marker outage, a second row."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_a_marker_that_never_works_ends_the_run_even_when_every_attempt_is_slow(self):
        t, clock = FakeTable(), Clock()

        class Slow(FakeS3Q):
            def mark_done(self, cell, row):
                clock.t += 130
                raise RuntimeError('S3 said no')
        res = run_bounded(t, clock, Plan(), self.tmp, s3q=Slow(), workers=1, results_name='f1.jsonl')
        self.assertEqual(res['exit_code'], 1)
        self.assertIn('could not be finished', res['error'])

    def test_a_listing_of_the_pieces_that_never_works_ends_the_run(self):
        t, clock = FakeTable(), Clock()
        t.fail_when = lambda op, pk, sk: op == 'query' and sk == 'out/'
        res = run_bounded(t, clock, Plan(), self.tmp, s3q=FakeS3Q(), workers=1, results_name='f2.jsonl')
        self.assertEqual(res['exit_code'], 1)
        self.assertIn('could not be finished', res['error'])

    def test_a_table_that_is_down_for_ever_ends_the_run_even_when_each_failed_call_is_slow(self):
        t, clock = FakeTable(), Clock()

        def down(op, pk, sk):
            if len(t.calls) > 12:
                if threading.current_thread().name != 'piece-lease-keeper':
                    clock.t += 10                         # a call that times out costs ten seconds
                return True
            return False
        t.fail_when = down
        res = run_bounded(t, clock, Plan(), self.tmp, s3q=FakeS3Q(), workers=1, results_name='f3.jsonl')
        self.assertEqual(res['exit_code'], 1)

    def test_a_cell_marked_done_here_whose_pieces_were_never_searched_ends_the_run(self):
        t, clock = FakeTable(), Clock()
        pq, _ = make_queue(t, owner='o/1', clock=clock)
        pq.seed_cell(CELL, __import__('test_piece_store').ident(), [list(r) for r in ROOTS])
        res = run_bounded(t, clock, Plan(), self.tmp, s3q=FakeS3Q(), workers=1, results_name='f4.jsonl',
                          done={CELL_KEY}, pending=[])
        self.assertEqual(res['exit_code'], 1)
        self.assertIn('could not be finished in the table', res['error'])

    def test_a_marker_outage_while_b0_finishes_does_not_start_b0_over(self):
        t, clock = FakeTable(), Clock()
        marker_rows = []

        class Outage(FakeS3Q):
            first = None

            def mark_done(self, cell, row):
                if cell.startswith('B'):
                    self.first = self.first or clock.t
                    if clock.t - self.first < 150:
                        raise RuntimeError('S3 said no')
                    marker_rows.append(row)
                self.marked.append(cell)
        plan = Plan()

        def fake_filter(case, t_, delta, L, lines, trace_k):
            return [], {'prefilter_rejected': 0, 'mod2_rejected': 0, 'exact_checked': 0}
        with mock.patch.object(pw, '_filter_chunk', fake_filter):
            res = run_bounded(t, clock, plan, self.tmp, s3q=Outage(), workers=2,
                              pending=[CELL_KEY, ('B', 6, 0, 4)], results_name='f5.jsonl')
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertEqual(len(plan.calls), 2)                         # A1's two pieces; B0 not searched
        got = {r['case']: r for r in rows(res['results'])}
        self.assertTrue(got['B']['qcache_hit'])
        self.assertTrue(all(r['qcache_hit'] for r in marker_rows))

    def test_a_stop_with_results_waiting_does_not_try_them_all_past_the_drain_deadline(self):
        t, clock = FakeTable(), Clock()
        stop, at = {}, {}
        roots = [[[i, i], [1, None], [1, None]] for i in range(1, 17)]

        def failing(op, pk, sk):
            if op == 'put_item' and sk.startswith('out/'):
                clock.t += 3
                n = len({c[2] for c in t.calls if c[0] == 'put_item' and c[2].startswith('out/')})
                if n >= 2 and not stop:
                    stop.update(sig=15, deadline=0)
                    at['t'] = clock.t
                return True
            return False
        t.fail_when = failing
        with mock.patch.object(sys.modules[__name__], 'ROOTS', roots):
            res = run_bounded(t, clock, Plan(), self.tmp, s3q=FakeS3Q(), stop_state=stop, workers=16,
                              results_name='f7.jsonl')
        self.assertEqual(res['exit_code'], 75, res['error'])
        self.assertLess(clock.t - at['t'], 120)

    def test_no_commit_starts_after_the_drain_deadline_whichever_try_it_passes_in(self):
        """The test above meets the bug only when all 16 searches end before the loop looks at them.
        Here they always do.  The deadline passes during commit number `last`: 2 is among the first
        tries (the other 14 are kept untried), 20 is among the repeats of 16 failed ones."""
        from piece_queue_dynamo import DynamoPieceQueue
        roots = [[[i, i], [1, None], [1, None]] for i in range(1, 17)]
        real_wait = concurrent.futures.wait

        def wait_for_all(fs, timeout=None, return_when=None):
            return real_wait(fs, timeout=30)

        for last in (2, 20):
            with self.subTest(last=last), mock.patch.object(sys.modules[__name__], 'ROOTS', roots):
                t, clock, s3q = FakeTable(), Clock(), FakeS3Q()
                stop, starts = {}, []

                def down(pq, lease, **kw):
                    starts.append(lease.pid)
                    clock.t += 15                       # a commit that fails costs 15 seconds
                    if len(starts) == last:
                        stop.update(sig=15, deadline=0)
                    raise S3Transient('the table is down')
                with mock.patch.object(DynamoPieceQueue, 'commit_piece', down), \
                        mock.patch.object(concurrent.futures, 'wait', wait_for_all):
                    res = run_bounded(t, clock, Plan(), self.tmp, s3q=s3q, stop_state=stop, workers=16,
                                      lease_s=3600, results_name=f'late{last}.jsonl')
                self.assertEqual(res['exit_code'], 75, res['error'])
                self.assertEqual(len(starts), last)     # not one more after the deadline
                self.assertEqual(res['counters']['commits_left_at_drain'], 16)
                self.assertEqual(rows(res['results']), [])
                # Nothing is lost: the leases were given back, so the next start does all 16.
                plan = Plan()
                again = run_bounded(t, clock, plan, self.tmp, s3q=s3q, workers=16, lease_s=3600,
                                    results_name=f'late{last}.jsonl')
                self.assertEqual(again['exit_code'], 0, again['error'])
                self.assertEqual(len(plan.calls), 16)
                self.assertEqual(len(rows(again['results'])), 1)
                self.assertEqual(again['counters']['commits_left_at_drain'], 0)

    def test_a_first_failed_marker_does_not_let_a_second_node_write_a_second_row(self):
        t, clock = FakeTable(), Clock()
        second = {}
        plan = Plan()

        class OnceDown(FakeS3Q):
            def mark_done(self, cell, row):
                if not second:
                    second['th'] = threading.Thread(target=lambda: second.update(res=run(
                        t, clock, plan, self.tmp_dir, name='n2', s3q=self, workers=1, lease_s=3600,
                        results_name='n2.jsonl')), daemon=True)
                    second['th'].start()
                    time.sleep(0.2)
                    raise RuntimeError('S3 said no')
                super().mark_done(cell, row)
        s3q = OnceDown()
        s3q.tmp_dir = self.tmp
        res = run_bounded(t, clock, plan, self.tmp, name='n1', s3q=s3q, workers=1, lease_s=3600,
                          results_name='n1.jsonl')
        second['th'].join(60)
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertEqual(second['res']['exit_code'], 0)
        self.assertEqual(len(rows(res['results'])) + len(rows(second['res']['results'])), 1)


@unittest.skipUnless(HAVE, 'needs the maths packages q_search imports')
class PiecesFile(unittest.TestCase):
    """pieces.json: the piece counts the status feed shows."""

    def test_a_run_writes_its_piece_counts_when_asked_and_nothing_otherwise(self):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, 'pieces.json')
        t, clock = FakeTable(), Clock()
        from piece_queue_dynamo import DynamoPieceQueue
        seen = []
        real = DynamoPieceQueue.cell_counts

        def spy(self_, cell, fresh=False, cached=False):
            seen.append(cached)
            return real(self_, cell, fresh=fresh, cached=cached)
        with mock.patch.object(DynamoPieceQueue, 'cell_counts', spy), \
                mock.patch.object(pw, 'PIECES_PROGRESS_SEC', 0.0):
            res = run(t, clock, Plan(), tmp, s3q=FakeS3Q(), workers=2, progress_path=path)
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertTrue(seen and all(seen), 'pieces.json must count from the cached view, not read the table')
        with open(path) as f:
            doc = json.load(f)
        self.assertEqual(set(doc), {'ts', 'node', 'cells', 'cells_done', 'fleet', 'in_flight',
                                    'to_commit', 'counters', 'ddb'})
        self.assertEqual(set(doc['ddb']), {'actual', 'max', 'wanted_s', 'paced_s', 'sdk_retried'})
        self.assertEqual(doc['ddb']['max'], 700)
        self.assertGreaterEqual(doc['ddb']['actual'], 1)
        self.assertEqual(doc['fleet']['cores'] >= 1, True)
        for cell in doc['cells'].values():
            self.assertEqual(set(cell), {'total', 'open', 'leased', 'expired', 'done',
                                         'nodes', 'Q', 'surv'})
        tel_path = os.path.join(tmp, 'ddb_telemetry.jsonl')
        self.assertTrue(os.path.exists(tel_path))
        with open(tel_path) as f:
            tel_rows = [json.loads(ln) for ln in f if ln.strip()]
        self.assertGreaterEqual(len(tel_rows), 1)
        self.assertEqual(set(tel_rows[0]), {'ts', 'node', 'actual', 'max', 'wanted_s',
                                            'paced_s', 'sdk_retried'})
        self.assertEqual(tel_rows[0]['node'], doc['node'])
        self.assertEqual(tel_rows[0]['max'], 700)
        other = tempfile.mkdtemp()
        run(FakeTable(), Clock(), Plan(), other, s3q=FakeS3Q(), workers=2, results_name='x.jsonl')
        self.assertEqual(os.listdir(other), ['x.jsonl'])               # no path, no file


@unittest.skipUnless(HAVE, 'needs the maths packages q_search imports')
class ReviewedFourth(unittest.TestCase):
    """What the fourth review found: nodes resetting each other's outage clock, a restart that could
    not read the list of cells and so ended with the cell unfinished, a second B0 row."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_two_nodes_that_cannot_list_the_pieces_both_end_the_run(self):
        t, clock = FakeTable(), Clock()
        def listing_fails(op, pk, sk):
            if op == 'query' and sk == 'out/':
                clock.sleep(10)                 # a timed-out read costs ten seconds
                return True
            return False
        t.fail_when = listing_fails
        out = {}

        def go(name):
            out[name] = run(t, clock, Plan(), self.tmp, name=name, s3q=FakeS3Q(), workers=1,
                            results_name=f'{name}.jsonl')
        threads = [threading.Thread(target=go, args=(n,), daemon=True) for n in ('n1', 'n2')]
        for th in threads:
            th.start()
        for th in threads:
            th.join(90)
        self.assertFalse(any(th.is_alive() for th in threads), 'two nodes keep each other waiting')
        self.assertEqual({r['exit_code'] for r in out.values()}, {1})

    def test_a_restart_that_cannot_read_the_list_of_cells_at_first_still_finishes_the_cell(self):
        t, clock, s3q = FakeTable(), Clock(), FakeS3Q()
        first = run(t, clock, Plan(), self.tmp, s3q=s3q, results_name='r.jsonl', workers=1)
        self.assertEqual(first['exit_code'], 0)
        pk = first['pq']._pk_cell(CELL)
        del t.items[(pk, 'done/cell.json')]
        t.items[(pk, 'lease/__assemble__')].pop('f', None)
        clock.t += 1000
        run_pk = first['pq']._pk_run()
        t.items[(run_pk, f'cell/{CELL}')] = {'pk': {'S': run_pk}, 'sk': {'S': f'cell/{CELL}'},
                                             's': {'S': 'open'}}
        n = {'k': 0}

        def list_fails_at_first(op, pk_, sk):
            if op == 'query' and sk == 'cell/':
                n['k'] += 1
                return n['k'] <= 12
            return False
        t.fail_when = list_fails_at_first
        again = run_bounded(t, clock, Plan(), self.tmp, s3q=s3q, name='n1', results_name='r.jsonl',
                            workers=1, done={CELL_KEY}, pending=[])
        self.assertEqual(again['exit_code'], 0, again['error'])
        self.assertIsNotNone(again['pq'].get_cell_done(CELL))

    def test_a_failed_marker_while_b0_finishes_does_not_give_the_cell_a_second_row(self):
        t, clock = FakeTable(), Clock()
        second = {}
        plan = Plan()

        class OnceDown(FakeS3Q):
            failed = False

            def mark_done(self, cell, row):
                if cell.startswith('B') and not self.failed:
                    self.failed = True
                    second['th'] = threading.Thread(target=lambda: second.update(res=run(
                        t, clock, plan, self.tmp_dir, name='n2', s3q=self, workers=1, lease_s=3600,
                        pending=[CELL_KEY, ('B', 6, 0, 4)], results_name='n2.jsonl')), daemon=True)
                    second['th'].start()
                    time.sleep(0.3)
                    raise RuntimeError('S3 said no')
                super().mark_done(cell, row)
        s3q = OnceDown()
        s3q.tmp_dir = self.tmp

        def fake_filter(case, t_, delta, L, lines, trace_k):
            return [], {'prefilter_rejected': 0, 'mod2_rejected': 0, 'exact_checked': 0}
        with mock.patch.object(pw, '_filter_chunk', fake_filter):
            res = run_bounded(t, clock, plan, self.tmp, name='n1', s3q=s3q, workers=2, lease_s=3600,
                              pending=[CELL_KEY, ('B', 6, 0, 4)], results_name='n1.jsonl')
            second['th'].join(60)
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertEqual(second['res']['exit_code'], 0, second['res']['error'])
        b_rows = [r for r in rows(res['results']) + rows(second['res']['results']) if r['case'] == 'B']
        self.assertEqual(len(b_rows), 1)


@unittest.skipUnless(HAVE, 'needs the maths packages q_search imports')
class PipelinedDispatch(unittest.TestCase):
    """Flowline 4/4: concurrent I/O workers for commits, claims and fan-out."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_pipelined_io_workers_matches_serial_and_emits_diagnostics(self):
        roots = [[[i, i], [1, 8], [1, None]] for i in range(1, 9)]

        class TimedPlan(Plan):
            def __call__(self, case, t, delta, L, spec, eff, trace_k):
                res = super().__call__(case, t, delta, L, spec, eff, trace_k)
                res['phases'] = {'enum_sec': 0.25, 'filter_sec': 0.05}
                return res

        sh2 = Shadow()
        with mock.patch.object(sys.modules[__name__], 'ROOTS', roots):
            t1, c1 = FakeTable(), Clock()
            r1 = run(t1, c1, TimedPlan(), self.tmp, s3q=FakeS3Q(), workers=4,
                     config=cfg(io_workers=1), results_name='serial.jsonl')
            t2, c2 = FakeTable(), Clock()
            r2 = run(t2, c2, TimedPlan(), self.tmp, s3q=FakeS3Q(), workers=4,
                     shadow=sh2, config=cfg(io_workers=4), results_name='pipe.jsonl')
        self.assertEqual(r1['exit_code'], 0, r1['error'])
        self.assertEqual(r2['exit_code'], 0, r2['error'])
        self.assertEqual(rows(r1['results'])[0]['Q_count'], rows(r2['results'])[0]['Q_count'])
        self.assertNotIn('io_workers', r1['counters'])
        self.assertEqual(r2['counters']['io_workers'], 4)
        self.assertEqual(r2['counters']['commits_pipelined'], 8)
        att = [kw for n, kw in sh2.events if n == 'subtask_attempt']
        self.assertEqual(len(att), 8)
        self.assertTrue(all(a.get('compute_sec') == 0.3 for a in att))

    def test_pipelined_commit_survives_transient_error_and_fanout(self):
        roots = [[[1, 16], [1, None], [1, None]]]
        pid0 = ps.pid_of(roots[0])
        first_out = {'n': 0}

        def flake_once(op, pk, sk):
            if op == 'put_item' and sk.startswith('out/'):
                first_out['n'] += 1
                return first_out['n'] == 1
            return False

        class StopOnce(Plan):
            stopped = False

            def __call__(self, case, t, delta, L, spec, eff, trace_k):
                res = super().__call__(case, t, delta, L, spec, eff, trace_k)
                if ps.pid_of(spec) == pid0 and not self.stopped:
                    self.stopped = True
                    res['status'] = 'resumed'
                    res['resume_cursor'] = [3, 2, 1]
                return res

        with mock.patch.object(sys.modules[__name__], 'ROOTS', roots):
            t, clock = FakeTable(), Clock()
            t.fail_when = flake_once
            res = run_bounded(t, clock, StopOnce(), self.tmp, s3q=FakeS3Q(), workers=4,
                              config=cfg(io_workers=4, fanout=2), results_name='fan.jsonl')
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertEqual(len(rows(res['results'])), 1)
        self.assertGreater(res['counters']['commits_pipelined'], 0)
        self.assertGreater(res['counters'].get('fanout_splits', 0), 0)

    def test_slow_assembly_does_not_block_claiming_other_cells(self):
        from piece_queue_dynamo import DynamoPieceQueue
        k1, k2 = ('B', 12, 1, 2), ('B', 12, 1, 3)
        c1 = pw.label(k1)
        asm_started = threading.Event()
        second_cell_ran = threading.Event()
        real_try = DynamoPieceQueue.try_assemble

        def slow_try(self_, cell_str, on_claim=None):
            if cell_str == c1 and not asm_started.is_set():
                asm_started.set()
                # If assembly ran on the dispatch thread, k2 could never run to set this event.
                second_cell_ran.wait(timeout=10.0)
            return real_try(self_, cell_str, on_claim=on_claim)

        class TwoCellPlan(Plan):
            def __call__(self, case, t, delta, L, spec, eff, trace_k):
                if (case, t, delta, L) == k2:
                    second_cell_ran.set()
                return super().__call__(case, t, delta, L, spec, eff, trace_k)

        t, clock = FakeTable(), Clock()
        with mock.patch.object(DynamoPieceQueue, 'try_assemble', slow_try):
            res = run_bounded(t, clock, TwoCellPlan(), self.tmp, s3q=FakeS3Q(), workers=1,
                              pending=[k1, k2], results_name='bg_asm.jsonl')
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertTrue(asm_started.is_set(), 'expected try_assemble to start for k1')
        self.assertTrue(second_cell_ran.is_set(),
                        'k2 should have been claimed and run while k1 assembly was blocked')
        got = {(r['case'], r['t'], r['delta'], r['L']) for r in rows(res['results'])}
        self.assertEqual(got, {k1, k2})


@unittest.skipUnless(HAVE, 'needs the maths packages q_search imports')
class ProofBindingAndIdentity(unittest.TestCase):
    """Fable 5.2 findings #3, #4, #5: assembly tree check, row/done binding, identity env."""

    def test_cell_identity_includes_enum_q_env_walk_engine_and_inline_lll_nodes(self):
        env = {
            'ENUM_Q_Z': '1',
            'ENUM_Q_A': 'foo',
            'ENUM_Q_EMPTY': '',
            'PISOT_WALK_ENGINE': 'c',
            'PISOT_INLINE_LLL_NODES': '500',
        }
        with mock.patch.dict(os.environ, env, clear=False):
            ident = pw._cell_identity(CELL_KEY, {}, 2, 4)
        self.assertEqual(ident['enum_q_env'], {'ENUM_Q_A': 'foo', 'ENUM_Q_Z': '1'})
        self.assertEqual(ident['walk_engine'], 'c')
        self.assertEqual(ident['inline_lll_nodes'], '500')
        clean_env = {k: '' for k in env}
        with mock.patch.dict(os.environ, clean_env, clear=False):
            os.environ.pop('PISOT_WALK_ENGINE', None)
            os.environ.pop('PISOT_INLINE_LLL_NODES', None)
            os.environ.pop('ENUM_Q_A', None)
            os.environ.pop('ENUM_Q_Z', None)
            ident_def = pw._cell_identity(CELL_KEY, {}, 2, 4)
        self.assertEqual(ident_def['walk_engine'], 'default')
        self.assertEqual(ident_def['inline_lll_nodes'], 'default')
        self.assertNotIn('ENUM_Q_EMPTY', ident_def['enum_q_env'])

    def test_result_binding_is_order_independent_and_recorded_in_row_and_done(self):
        s1 = {'Q': 'a', 'lll_status': 'OK'}
        s2 = {'Q': 'b', 'lll_status': 'EMPTY'}
        r1 = {'Q_count': 2, 'survivors': [s1, s2]}
        r2 = {'Q_count': 2, 'survivors': [s2, s1]}
        b1 = pw.result_binding(r1, ident={'k': 1}, qcache_sha256='c' * 64)
        b2 = pw.result_binding(r2, ident={'k': 1}, qcache_sha256='c' * 64)
        self.assertEqual(b1, b2)
        self.assertEqual(set(b1), {'result_sha256', 'identity_sha256', 'qcache_sha256'})

        t, clock, s3q = FakeTable(), Clock(), FakeS3Q()
        tmp = tempfile.mkdtemp()
        b0 = ('B', 6, 0, 4)

        def fake_filter(case, t_, delta, L, lines, trace_k):
            return [], {'prefilter_rejected': 0, 'mod2_rejected': 0, 'exact_checked': 0}

        with mock.patch.object(pw, '_filter_chunk', fake_filter):
            res = run(t, clock, Plan(), tmp, s3q=s3q, pending=[CELL_KEY, b0], workers=2)
        self.assertEqual(res['exit_code'], 0, res['error'])
        got_rows = {r['case']: r for r in rows(res['results'])}
        a1_row, b0_row = got_rows['A'], got_rows['B']
        a1_done = res['pq'].get_cell_done('A_6_d1_L4')
        b0_done = res['pq'].get_cell_done('B_6_d0_L4')
        for r, d in ((a1_row, a1_done), (b0_row, b0_done)):
            self.assertEqual(r['coverage']['result_sha256'], d['result_sha256'])
            self.assertEqual(r['coverage']['identity_sha256'], d['identity_sha256'])
            self.assertEqual(r['coverage']['qcache_sha256'], d['qcache_sha256'])
        self.assertEqual(b0_row['qcache_sha256'], a1_done['qcache_sha256'])

    def test_verify_assembled_tree_rejects_bad_roots_and_children(self):
        key = ('A', 12, 1, 4)
        real_roots = pw._first_queue_for(key, 2)
        ident = pw._cell_identity(key, {}, 2, 4)
        roots_rec = {
            'roots': [{'pid': ps.pid_of(s), 'spec': s} for s in real_roots],
            'identity': ident,
        }
        self.assertIsNone(pw._verify_assembled_tree(key, 2, roots_rec, {}))
        # A complete legacy or rollback tree must never get a fresh proof stamp.
        for field, value in (('enum_q_version', 8), ('research', ['ENUM_Q_BOUNCER_EXACT=0'])):
            incompatible = dict(roots_rec, identity={**ident, field: value})
            self.assertIn(field, pw._verify_assembled_tree(key, 2, incompatible, {}))
        # Tampered roots -> rejected.
        bad_roots = dict(roots_rec, roots=roots_rec['roots'][:-1])
        self.assertIsNotNone(pw._verify_assembled_tree(key, 2, bad_roots, {}))
        # Tampered split child -> rejected.
        spec = [[60, 60], [1, 100], [1, None]]
        ceil = q_search.ceiling(*key, trace_k=2)
        kids = q_search._split_spec(spec, 12, 4, ceil, depth=4, bias_pct=ident['split_bias_pct'])
        pid = ps.pid_of(spec)
        good_out = {pid: {'kind': 'split', 'spec': spec, 'split_depth': 4,
                          'children': [{'pid': ps.pid_of(c), 'spec': c} for c in kids]}}
        self.assertIsNone(pw._verify_assembled_tree(key, 2, roots_rec, good_out))
        bad_out = {pid: dict(good_out[pid], children=good_out[pid]['children'][:-1])}
        self.assertIsNotNone(pw._verify_assembled_tree(key, 2, roots_rec, bad_out))

    def test_assembly_refuses_tampered_split_children_and_writes_no_done(self):
        t, clock, s3q = FakeTable(), Clock(), FakeS3Q()
        tmp = tempfile.mkdtemp()
        pid0 = ps.pid_of(ROOTS[0])
        tampered = {'done': False}

        def tamper_split(op, pk, sk):
            if op == 'query' and sk == 'out/' and not tampered['done']:
                for key, item in t.items.items():
                    if key[1].startswith('out/'):
                        rec = json.loads(bytes(item['b']['B']))
                        if rec.get('kind') == 'split' and rec.get('children'):
                            tampered['done'] = True
                            rec['children'] = rec['children'][:-1]
                            item['b'] = {'B': json.dumps(rec).encode()}
                            break
            return False

        t.fail_when = tamper_split
        res = run(t, clock, Plan({pid0: ['timeout']}), tmp, s3q=s3q, workers=1,
                  results_name='bad_split.jsonl')
        self.assertEqual(res['exit_code'], 1)
        self.assertEqual(rows(res['results']), [])
        self.assertIsNone(res['pq'].get_cell_done(CELL))


@unittest.skipUnless(HAVE, 'needs the maths packages q_search imports')
class ProofGuardsAndBgAsm(unittest.TestCase):
    """PR A: Fable 5.2 findings #1, #6, #7, #8."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def _stopped_once_plan(self):
        pid0 = ps.pid_of(ROOTS[0])

        class StopOnce(Plan):
            stopped = False

            def __call__(self, case, t, delta, L, spec, eff, trace_k):
                res = super().__call__(case, t, delta, L, spec, eff, trace_k)
                if ps.pid_of(spec) == pid0 and not self.stopped:
                    self.stopped = True
                    res['status'] = 'resumed'
                    res['resume_cursor'] = [3, 2, 1]
                return res
        return StopOnce()

    def test_non_pipelined_exists_commit_does_not_fan_out(self):
        from piece_queue_dynamo import DynamoPieceQueue
        pid0 = ps.pid_of(ROOTS[0])
        real_commit = DynamoPieceQueue.commit_piece
        split_calls = []
        real_split = q_search._split_spec

        def fake_commit(self_, lease, **kw):
            outcome, winning = real_commit(self_, lease, **kw)
            if lease.pid == pid0 and kw.get('kind') == 'partial':
                return 'exists', winning
            return outcome, winning

        def spy_split(*a, **kw):
            split_calls.append(a)
            return real_split(*a, **kw)

        t, clock = FakeTable(), Clock()
        with mock.patch.object(DynamoPieceQueue, 'commit_piece', fake_commit), \
                mock.patch.object(q_search, '_split_spec', spy_split):
            res = run_bounded(t, clock, self._stopped_once_plan(), self.tmp, s3q=FakeS3Q(),
                              workers=1, config=cfg(io_workers=1, fanout=2),
                              results_name='exists_no_fanout.jsonl')
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertEqual(res['counters'].get('fanout_splits', 0), 0)
        self.assertEqual(split_calls, [], '_fan_out must not run when commit returns exists')

    def test_non_pipelined_refused_commit_does_not_fan_out(self):
        from piece_queue_dynamo import DynamoPieceQueue, PieceRefused
        pid0 = ps.pid_of(ROOTS[0])
        real_commit = DynamoPieceQueue.commit_piece
        split_calls = []
        real_split = q_search._split_spec
        refused = {'once': False}

        def fake_commit(self_, lease, **kw):
            if lease.pid == pid0 and kw.get('kind') == 'partial' and not refused['once']:
                refused['once'] = True
                raise PieceRefused('bad partial')
            return real_commit(self_, lease, **kw)

        def spy_split(*a, **kw):
            split_calls.append(a)
            return real_split(*a, **kw)

        t, clock = FakeTable(), Clock()
        with mock.patch.object(DynamoPieceQueue, 'commit_piece', fake_commit), \
                mock.patch.object(q_search, '_split_spec', spy_split):
            res = run_bounded(t, clock, self._stopped_once_plan(), self.tmp, s3q=FakeS3Q(),
                              workers=1, config=cfg(io_workers=1, fanout=2),
                              results_name='refused_no_fanout.jsonl')
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertEqual(res['counters'].get('fanout_splits', 0), 0)
        self.assertEqual(split_calls, [], '_fan_out must not run when commit is refused')

    def test_b0_with_existing_roots_skips_qcache_shortcut(self):
        b0 = ('B', 6, 0, 4)
        b0_cell = pw.label(b0)
        t, clock, s3q = FakeTable(), Clock(), FakeS3Q()
        filtered = []

        # Pre-seed A1 and complete it so its qcache exists in S3 and matches done/cell.json.
        res_a = run_bounded(t, clock, Plan(), self.tmp, s3q=s3q, pending=[CELL_KEY],
                            results_name='b0_roots.jsonl', workers=2)
        self.assertEqual(res_a['exit_code'], 0, res_a['error'])

        # Pre-seed B0's own roots.json before B0 is picked up, using the worker's identity.
        b0_ident = pw._cell_identity(b0, {'mode': 'x', 'version': 1}, 2,
                                     q_search._split_depth(b0[1]))
        pq_b, _ = make_queue(t, owner='seeder/1111', clock=clock)
        pq_b.seed_cell(b0_cell, b0_ident, [list(r) for r in ROOTS])

        def fake_filter(case, t_, delta, L, lines, trace_k):
            filtered.append(len(lines))
            return [], {'prefilter_rejected': 0, 'mod2_rejected': 0, 'exact_checked': 0}

        with mock.patch.object(pw, '_filter_chunk', fake_filter):
            res_b = run_bounded(t, clock, Plan(), self.tmp, s3q=s3q, name='n2',
                                pending=[CELL_KEY, b0], done={CELL_KEY},
                                results_name='b0_roots.jsonl', workers=2)
        self.assertEqual(res_b['exit_code'], 0, res_b['error'])
        self.assertEqual(filtered, [], 'B0 with existing roots.json must not use A1 qcache')
        b_rows = [r for r in rows(res_b['results']) if (r['case'], r['delta']) == ('B', 0)]
        self.assertEqual(len(b_rows), 1)
        self.assertFalse(b_rows[0]['qcache_hit'])

    def test_qcache_path_resolved_on_main_thread_not_bg_asm_thread(self):
        t, clock, s3q = FakeTable(), Clock(), FakeS3Q()
        real_qcache_path = q_search._qcache_path
        main_thread = []
        seen_threads = []

        def spy_qcache_path(*a, **kw):
            seen_threads.append((threading.current_thread().ident, q_search.CKPT_DIR))
            return real_qcache_path(*a, **kw)

        # Record the worker thread id from _first_queue_for (runs on the main dispatch thread).
        real_first_q = lambda k, tk: (main_thread.append(threading.current_thread().ident),
                                      [list(r) for r in ROOTS])[1]
        orig_ckpt = q_search.CKPT_DIR
        with mock.patch.object(q_search, '_qcache_path', spy_qcache_path):
            from test_piece_queue_dynamo import FakeBlobs
            pq, _ = make_queue(t, owner='n1/aaaa', clock=clock, spill_bytes=3000,
                               blob_store=FakeBlobs())
            results = os.path.join(self.tmp, 'main_qcache.jsonl')
            with mock.patch.object(pw, '_run_piece_isolated', Plan()), \
                    mock.patch.object(pw, '_first_queue_for', real_first_q), \
                    mock.patch.object(pw, 'cleanup_piece', lambda *a: None):
                res = pw.run_piece_queue(
                    pq=pq, cfg=cfg(), pending=[CELL_KEY], done=set(), s3q=s3q,
                    results_path=results, caps={'mode': 'x', 'version': 1}, trace_k=2,
                    workers=1, sub_timeout=60, max_subtasks=0, shadow=Shadow(),
                    live_caps=types.SimpleNamespace(keys=set()), stop_state={},
                    pool_init=None, pause_enum_q=lambda: None,
                    share_long_pieces=lambda *a: 0, kill_pool_children=lambda: None,
                    start_recertify=lambda *a: None, write_progress=lambda *a, **k: None,
                    t0=0.0, log=lambda *a, **k: None, require_clock=False,
                    sleep=clock.sleep, mono=clock,
                    executor_factory=lambda: concurrent.futures.ThreadPoolExecutor(1),
                )
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertTrue(seen_threads, 'expected _qcache_path to be called for A1')
        for tid, ckpt in seen_threads:
            self.assertEqual(tid, main_thread[0],
                             '_qcache_path must run on the main dispatch thread')
            self.assertEqual(ckpt, orig_ckpt,
                             'q_search.CKPT_DIR must not be swapped when _qcache_path runs')

    def test_b0_qcache_assembly_lease_is_tracked_by_keeper(self):
        b0 = ('B', 6, 0, 4)
        b0_cell = pw.label(b0)
        t, clock, s3q = FakeTable(), Clock(), FakeS3Q()
        added, dropped = [], []
        real_add = pw.LeaseKeeper.add
        real_drop = pw.LeaseKeeper.drop

        def spy_add(self_, lease):
            if lease.cell == b0_cell and lease.pid == '__assemble__':
                added.append(lease)
            return real_add(self_, lease)

        def spy_drop(self_, lease):
            if lease.cell == b0_cell and lease.pid == '__assemble__':
                dropped.append(lease)
            return real_drop(self_, lease)

        def fake_filter(case, t_, delta, L, lines, trace_k):
            return [], {'prefilter_rejected': 0, 'mod2_rejected': 0, 'exact_checked': 0}

        with mock.patch.object(pw.LeaseKeeper, 'add', spy_add), \
                mock.patch.object(pw.LeaseKeeper, 'drop', spy_drop), \
                mock.patch.object(pw, '_filter_chunk', fake_filter):
            res = run_bounded(t, clock, Plan(), self.tmp, s3q=s3q, pending=[CELL_KEY, b0],
                              workers=2, results_name='b0_keeper.jsonl')
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertEqual(len(added), 1, 'expected B0 __assemble__ lease to be added to keeper')
        self.assertGreaterEqual(len(dropped), 1,
                                'expected B0 __assemble__ lease to be dropped from keeper')

    def test_assembled_row_sums_piece_elapsed_and_stats(self):
        class StatsPlan(Plan):
            def __call__(self, case, t, delta, L, spec, eff, trace_k):
                res = super().__call__(case, t, delta, L, spec, eff, trace_k)
                res['elapsed'] = 1.25
                res['stats'] = {'prefilter_rejected': 10, 'mod2_rejected': 3, 'exact_checked': 2,
                                'bouncer_proposed': 9, 'bouncer_confirmed': 8, 'bouncer_refused': 1}
                return res

        t, clock = FakeTable(), Clock()
        res = run_bounded(t, clock, StatsPlan(), self.tmp, s3q=FakeS3Q(), workers=4,
                          results_name='elapsed_stats.jsonl')
        self.assertEqual(res['exit_code'], 0, res['error'])
        row = rows(res['results'])[0]
        n = len(ROOTS)
        self.assertAlmostEqual(row['elapsed'], 1.25 * n, places=3)
        self.assertEqual(row['stats'], {
            'prefilter_rejected': 10 * n,
            'mod2_rejected': 3 * n,
            'exact_checked': 2 * n,
            'bouncer_proposed': 9 * n,
            'bouncer_confirmed': 8 * n,
            'bouncer_refused': n,
        })
        ident = pw._cell_identity(CELL_KEY, {}, 2, 4)
        with self.assertRaises(ValueError):
            ps.make_out('split', ROOTS[0], CELL, '0123456789ab', ident,
                        split_depth=4, children=[ROOTS[0]], elapsed=-0.1)
        with self.assertRaises(ValueError):
            ps.make_out('split', ROOTS[0], CELL, '0123456789ab', ident,
                        split_depth=4, children=[ROOTS[0]],
                        stats={'prefilter_rejected': -1, 'mod2_rejected': 0, 'exact_checked': 0})


# Summary lines enum_q really printed, cut after the counters.
# t=13, L=7, prefix 140 / 1204 / 5840-5842, ENUM_Q_CUBE_PAIR=2 ENUM_Q_TP_FAST=1.
STDERR_BOTH = (
    't=13 L=7 ceiling=21.500000 mode=4 solutions=0 nodes_total=44770 elapsed=1 nodes: 1 1 3 38 342 2515 16504 '
    '25366 0 0 0 0 0 npre=3 vb_prunes=176033 vb_infeasible=0 ck_range_cut=11236072 bank=25 leaf_factored_rejects=0 '
    'astra_calls=50540 astra_prunes=5771 astra_bhits=0 cube_pair_mode=2 cube_pair_cuts=157009 cube_pair_4=90 '
    'cube_pair_5=1006 cube_pair_6=7152 cube_pair_7=38489 cube_pair_8=110272 ed_prunes=14357 phi3_forced_e1=0 '
    'tail_nodes=41870 tail_prunes=291281 ep_prunes=462998 lat_prunes=0 lat_quad=0 ep_fast_accept=0 '
    'ep_fast_fallback=25366 leaf_cert_calls=0 leaf_cert_none=0 leaf_cert_overturned=0 '
    'nodes_owned: 0 0 3 38 342 2515 16504 25366 0 0 0 0 0')
# t=8, L=3, an empty prefix range, the same switches: no cube_pair_* and no ep_fast_*.
STDERR_BARE = (
    't=8 L=3 ceiling=13.500000 mode=4 solutions=0 nodes_total=0 elapsed=0 nodes: 0 0 0 0 0 0 0 0 npre=1 vb_prunes=0 '
    'vb_infeasible=0 ck_range_cut=0 bank=18 leaf_factored_rejects=0 ed_prunes=0 phi3_forced_e1=0 tail_nodes=0 '
    'tail_prunes=0 ep_prunes=0 lat_prunes=0 lat_quad=0 leaf_cert_calls=0 leaf_cert_none=0 leaf_cert_overturned=0 '
    'nodes_owned: 0 0 0 0 0 0 0 0')
COUNTS_BOTH = {
    'cube_pair_mode': 2, 'cube_pair_cuts': 157009, 'cube_pair_4': 90, 'cube_pair_5': 1006, 'cube_pair_6': 7152,
    'cube_pair_7': 38489, 'cube_pair_8': 110272, 'tail_nodes': 41870, 'tail_prunes': 291281, 'ep_prunes': 462998,
    'lat_prunes': 0, 'lat_quad': 0, 'ep_fast_accept': 0, 'ep_fast_fallback': 25366,
    'leaf_cert_calls': 0, 'leaf_cert_none': 0, 'leaf_cert_overturned': 0}
SWITCHES = {'ENUM_Q_CUBE_PAIR': '1', 'ENUM_Q_TP_FAST': '0'}


@unittest.skipUnless(HAVE, 'needs the maths packages q_search imports')
class ResearchCounters(unittest.TestCase):
    """enum_q's research counters: parsed, carried by each piece record, summed into the cell's row,
    and no part of any identity or digest."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    class Counting(Plan):
        """Every search prints `text(done call number)`, read as run_spec_isolated reads it under `env`."""
        def __init__(self, text, env, script=None):
            super().__init__(script)
            self.text, self.env, self.done_calls = text, env, 0

        def __call__(self, case, t, delta, L, spec, eff, trace_k):
            res = super().__call__(case, t, delta, L, spec, eff, trace_k)
            if res['status'] == 'done':
                self.done_calls += 1
                res['elapsed'] = 1.0
                res.update(q_search.research_counter_fields(self.text(self.done_calls), self.env))
            return res

    def finish(self, plan, name, **kw):
        t = FakeTable()
        res = run_bounded(t, Clock(), plan, self.tmp, s3q=FakeS3Q(), workers=1,
                          results_name=name + '.jsonl', **kw)
        self.assertEqual(res['exit_code'], 0, res['error'])
        row, = rows(res['results'])
        return row, res['pq'].list_out_fast(CELL), res['pq'].get_cell_done(CELL)

    # ---- reading one stderr
    def test_every_counter_is_read_from_a_real_summary_line(self):
        self.assertEqual(q_search.parse_research_counters(STDERR_BOTH), COUNTS_BOTH)
        got = q_search.research_counter_fields(STDERR_BOTH, SWITCHES)
        self.assertEqual(got, {'cube_pair': {'mode': 2, 'cuts': 157009}, 'research_counters': COUNTS_BOTH})

    def test_counters_enum_q_left_out_are_absent_not_zero(self):
        got = q_search.research_counter_fields(STDERR_BARE, SWITCHES)
        self.assertNotIn('cube_pair', got)
        self.assertEqual(got['research_counters'], {k: 0 for k in (
            'tail_nodes', 'tail_prunes', 'ep_prunes', 'lat_prunes', 'lat_quad',
            'leaf_cert_calls', 'leaf_cert_none', 'leaf_cert_overturned')})
        no_fast = STDERR_BOTH.replace(' ep_fast_accept=0 ep_fast_fallback=25366', '')
        self.assertEqual(q_search.parse_research_counters(no_fast),
                         {k: v for k, v in COUNTS_BOTH.items() if not k.startswith('ep_fast')})

    def test_nothing_is_added_without_a_research_switch(self):
        # An ordinary run prints tail_* and leaf_cert_* too, and ep_fast_fallback at t=13.
        plain = STDERR_BOTH.replace('cube_pair_', 'x_')
        for env in ({}, {'ENUM_Q_CUBE_PAIR': '2', 'ENUM_Q_TP_FAST': ''}):
            self.assertEqual(q_search.research_counter_fields(plain, env), {})
        self.assertEqual(q_search.research_counter_fields('', SWITCHES), {})
        self.assertEqual(q_search.parse_research_counters(None), {})

    def test_only_whole_names_with_whole_numbers_are_read(self):
        text = 'xtail_nodes=5 tail_nodes=-3 lat_quad=4x astra_prunes=7 cube_pair_=1 cube_pair_12=6'
        self.assertEqual(q_search.parse_research_counters(text), {'cube_pair_12': 6})

    # ---- carried and summed
    def test_the_cell_row_sums_the_counters_of_its_pieces(self):
        # The first root times out and is split; its record of kind `split` searched nothing.
        plan = self.Counting(lambda n: STDERR_BARE if n == 2 else STDERR_BOTH, SWITCHES,
                             {ps.pid_of(ROOTS[0]): ['timeout']})
        row, outs, _ = self.finish(plan, 'sums')
        searched = [r for r in outs.values() if r['kind'] != 'split']
        self.assertGreater(len(outs), len(searched))
        full = [r for r in searched if r['research_counters'].get('cube_pair_mode')]
        n = len(full)
        self.assertGreater(n, 1)
        self.assertEqual(n, len(searched) - 1)
        self.assertTrue(all(r['research_counters'] == COUNTS_BOTH for r in full))
        want = {k: v * n for k, v in COUNTS_BOTH.items()}
        want.update(cube_pair_mode=2, pieces_counted=n + 1, pieces_searched=n + 1)
        self.assertEqual(row['research_counters'], want)
        self.assertRegex(row['stderr'], r'^piece_queue leaves=\d+ splits=\d+ nodes_total=\d+ research: ')
        for k, v in want.items():
            self.assertIn(f' {k}={v}', row['stderr'])
        self.assertNotIn('\n', row['stderr'])

    def test_a_stopped_piece_keeps_its_counters(self):
        first = ps.pid_of(ROOTS[0])

        class Stops(self.Counting):
            def __call__(self, case, t, delta, L, spec, eff, trace_k):
                res = super().__call__(case, t, delta, L, spec, eff, trace_k)
                if ps.pid_of(spec) == first:
                    res['status'], res['resume_cursor'] = 'resumed', [3, 2, 1]
                return res
        row, outs, _ = self.finish(Stops(lambda n: STDERR_BOTH, SWITCHES), 'partial')
        self.assertEqual(outs[first]['kind'], 'partial')
        self.assertEqual(outs[first]['research_counters'], COUNTS_BOTH)
        self.assertEqual(row['research_counters']['tail_nodes'], 41870 * len(outs))

    def test_a_piece_without_counters_shows_as_not_counted(self):
        row, _, _ = self.finish(self.Counting(lambda n: STDERR_BOTH if n == 1 else '', SWITCHES), 'short')
        got = row['research_counters']
        self.assertEqual((got['pieces_counted'], got['pieces_searched']), (1, len(ROOTS)))
        self.assertEqual(got['tail_nodes'], 41870)

    def test_a_record_too_big_for_the_table_keeps_its_counters_in_the_retry(self):
        from piece_store_dynamo import DynamoPieceStore, ItemTooLarge
        real, refused, tries = DynamoPieceStore.commit_out, [], []

        def commit(store, cell, rec):
            tries.append(rec['pid'])
            if not refused:
                refused.append(rec['pid'])
                raise ItemTooLarge('out/x.json', 500000)
            return real(store, cell, rec)
        with mock.patch.object(DynamoPieceStore, 'commit_out', commit):
            row, outs, _ = self.finish(self.Counting(lambda n: STDERR_BOTH, SWITCHES), 'big')
        self.assertEqual(tries.count(refused[0]), 2)
        self.assertEqual(outs[refused[0]]['research_counters'], COUNTS_BOTH)
        self.assertEqual(row['research_counters']['pieces_counted'], len(ROOTS))

    # ---- no effect on anything else
    def test_counters_change_no_id_identity_or_digest(self):
        """The same cell finished with and without counters differs in the counters alone."""
        row_a, outs_a, done_a = self.finish(self.Counting(lambda n: STDERR_BOTH, {}), 'plain')
        row_b, outs_b, done_b = self.finish(self.Counting(lambda n: STDERR_BOTH, SWITCHES), 'counted')
        self.assertNotIn('research', row_a['stderr'])
        self.assertNotIn('research_counters', row_a)
        self.assertTrue(row_b.pop('research_counters'))
        row_b['stderr'] = row_b['stderr'].split(' research: ')[0]
        self.assertEqual(json.dumps(row_a), json.dumps(row_b))      # the coverage digests included
        self.assertIn('result_sha256', row_a['coverage'])
        self.assertIn('identity_sha256', row_a['coverage'])
        self.assertEqual(set(outs_a), set(outs_b))
        for pid in outs_a:
            a, b = dict(outs_a[pid]), dict(outs_b[pid])
            self.assertNotIn('research_counters', a)
            self.assertEqual(b.pop('research_counters'), COUNTS_BOTH)
            a.pop('ts'), b.pop('ts')
            self.assertEqual(a, b)
        done_a.pop('ts'), done_b.pop('ts')
        self.assertEqual(done_a, done_b)

    def test_a_malformed_counter_is_refused_like_a_malformed_stat(self):
        ident = pw._cell_identity(CELL_KEY, {}, 2, 4)
        for bad in ({'tail_nodes': -1}, {'tail_nodes': True}, {'tail_nodes': '3'}, {'Tail nodes': 3}):
            with self.assertRaises(ValueError, msg=str(bad)):
                ps.make_out('split', ROOTS[0], CELL, '0123456789ab', ident, split_depth=4,
                            children=[ROOTS[1]], research_counters=bad)

    def test_the_committed_ledger_readers_accept_a_row_with_counters(self):
        import certify_rows
        import ledger_archive
        import merge_results
        sys.path.insert(0, os.path.join(REPO, 'checks'))
        import check_results
        row, _, _ = self.finish(self.Counting(lambda n: STDERR_BOTH, SWITCHES), 'readers')
        for i, s in enumerate(row['survivors']):        # the fake search names survivors by text
            s['Q'] = [1, i]
        plain = {k: v for k, v in row.items() if k != 'research_counters'}
        one, two = (os.path.join(self.tmp, n) for n in ('one.jsonl', 'two.jsonl'))
        for path, r in ((one, row), (two, plain)):
            with open(path, 'w') as f:
                f.write(json.dumps(r) + '\n')
        with open(one) as f:
            _, problems = check_results.parse(f.read())
        self.assertEqual(problems, [])
        merged = os.path.join(self.tmp, 'merged.jsonl')
        self.assertEqual(merge_results.merge_jsonl([one, two], merged)['overlaps'], 1)
        self.assertEqual(rows(merged), [row])
        archives = []
        for name, r in (('counted', row), ('plain', plain)):
            rec, arch = os.path.join(self.tmp, name + '.json'), os.path.join(self.tmp, name)
            with open(rec, 'w') as f:
                json.dump(r, f)
            self.assertEqual(ledger_archive.add([rec], os.path.join(self.tmp, 'none.jsonl'), arch, allow_no_origin=True), 0)
            self.assertEqual(list(ledger_archive.iter_rows(os.path.join(self.tmp, 'none.jsonl'), arch)), [r])
            archives.append(list(ledger_archive.compact_rows(arch)))
        self.assertEqual(*archives)                     # the committed summary leaves them out
        self.assertEqual(certify_rows.certify([row], {}, [6]), certify_rows.certify([plain], {}, [6]))


@unittest.skipUnless(HAVE, 'needs the maths packages q_search imports')
class SmallNodeAndDynamicCommitGate(unittest.TestCase):
    """Tests for small-node __assemble__ defer and dynamic 1 -> io_workers commit gate."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_small_node_defers_assemble_once_when_large_fleet_present(self):
        from piece_queue_dynamo import DynamoPieceQueue
        roots = [[[1, 8], [1, None], [1, None]]]

        def _measure(workers):
            t, clock = FakeTable(), Clock()
            big_q, _ = make_queue(t, owner='big/1111', clock=clock)
            big_q.heartbeat_ttl_ms = 600_000
            big_q.heartbeat(64, 32)
            t0 = clock.t
            first_try = []
            real_try = DynamoPieceQueue.try_assemble

            def spy_try(self_, cell_str, on_claim=None):
                first_try.append(clock.t - t0)
                return real_try(self_, cell_str, on_claim=on_claim)

            with mock.patch.object(sys.modules[__name__], 'ROOTS', roots):
                with mock.patch.object(DynamoPieceQueue, 'try_assemble', spy_try):
                    res = run(t, clock, Plan(), self.tmp, s3q=FakeS3Q(), workers=workers,
                              results_name=f'defer_{workers}.jsonl')
            self.assertEqual(res['exit_code'], 0, res['error'])
            self.assertTrue(first_try, f'expected try_assemble call for workers={workers}')
            return first_try[0]

        small_delay = _measure(6)
        large_delay = _measure(32)
        self.assertGreaterEqual(small_delay, 8.0)
        self.assertLess(large_delay, 8.0)

    def test_dynamic_commit_limit_gates_in_flight_commits_by_table_units(self):
        from piece_queue_dynamo import DynamoPieceQueue
        roots = [[[i, i], [1, 8], [1, None]] for i in range(1, 5)]

        def _max_parallel_commits(table_units):
            t, clock = FakeTable(), Clock()
            lock = threading.Lock()
            state = {'cur': 0, 'max': 0}
            real_commit = DynamoPieceQueue.commit_piece
            sync = threading.Barrier(4, timeout=5.0)

            class SyncPlan(Plan):
                def __call__(self, case, t_, delta, L, spec, eff, trace_k):
                    res = super().__call__(case, t_, delta, L, spec, eff, trace_k)
                    try:
                        sync.wait()
                    except threading.BrokenBarrierError:
                        pass
                    return res

            def tracked_commit(self_, *args, **kwargs):
                with lock:
                    state['cur'] += 1
                    state['max'] = max(state['max'], state['cur'])
                try:
                    time.sleep(0.15)
                    return real_commit(self_, *args, **kwargs)
                finally:
                    with lock:
                        state['cur'] -= 1

            c = cfg(io_workers=4, table_units=table_units)
            with mock.patch.object(sys.modules[__name__], 'ROOTS', roots):
                with mock.patch.object(DynamoPieceQueue, 'commit_piece', tracked_commit):
                    res = run(t, clock, SyncPlan(), self.tmp, s3q=FakeS3Q(), workers=4,
                              config=c, results_name=f'dyn_gate_{table_units}.jsonl')
            self.assertEqual(res['exit_code'], 0, res['error'])
            self.assertEqual(res['counters']['commits_pipelined'], 4)
            return state['max']

        self.assertEqual(_max_parallel_commits(25), 1)
        self.assertGreaterEqual(_max_parallel_commits(100), 2)


class QueueWithPath:
    """The parts of cluster/s3_queue.S3WorkQueue that build_queue reads: bucket and path."""

    def __init__(self, prefix, bucket='some-bucket'):
        self.prefix, self.bucket = prefix, bucket


@unittest.skipUnless(HAVE, 'needs the maths packages q_search imports')
class Namespace(unittest.TestCase):
    """Where a shared run keeps its records.  A proof job has no test run id; building its queue used
    to name the namespace `test-runs/` (empty id), which the table store refuses, so a shared proof
    job on the piece queue stopped with a ValueError before it searched anything."""

    def build(self, s3q, test_run, **kw):
        from test_piece_queue_dynamo import FakeBlobs
        return pw.build_queue(s3q, test_run, 'n1', env={}, client=FakeTable(),
                              blob_store=FakeBlobs(), **kw)

    def test_a_test_run_keeps_its_namespace(self):
        self.assertEqual(pw.run_namespace(QueueWithPath('queue/x/test-runs/r1'), 'r1'), 'test-runs/r1')
        pq, _ = self.build(QueueWithPath('queue/x/test-runs/r1'), 'r1')
        self.assertEqual(pq.store.namespace, 'test-runs/r1')

    def test_a_proof_run_is_named_by_the_path_of_its_queue(self):
        self.assertEqual(pw.run_namespace(QueueWithPath('queue/t12-13'), ''), 'proof/queue/t12-13')
        self.assertEqual(pw.run_namespace(QueueWithPath('/queue/t12-13/'), ''), 'proof/queue/t12-13')

    def test_building_a_proof_queue_no_longer_raises(self):
        pq, _ = self.build(QueueWithPath('queue/t12-13'), '')
        self.assertEqual(pq.store.namespace, 'proof/queue/t12-13')

    def test_two_proof_queues_get_two_namespaces_and_one_queue_the_same_one(self):
        a1, _ = self.build(QueueWithPath('queue/a'), '')
        a2, _ = self.build(QueueWithPath('queue/a'), '')
        b, _ = self.build(QueueWithPath('queue/b'), '')
        self.assertEqual(a1.store.namespace, a2.store.namespace)
        self.assertNotEqual(a1.store.namespace, b.store.namespace)

    def test_the_bucket_name_is_not_part_of_the_namespace(self):
        pq, _ = self.build(QueueWithPath('queue/t12-13', bucket='private-bucket-name'), '')
        self.assertNotIn('private-bucket-name', pq.store.namespace)

    def test_a_proof_run_without_a_queue_path_stops_with_a_reason(self):
        for s3q in (QueueWithPath(''), QueueWithPath('/'), None):
            with self.subTest(s3q=s3q), self.assertRaisesRegex(pw.PieceQueueFatal, 'no path'):
                self.build(s3q, '')

    def test_a_name_the_table_cannot_use_stops_with_a_reason_not_a_traceback(self):
        with self.assertRaisesRegex(pw.PieceQueueFatal, "proof/queue/bad name"):
            self.build(QueueWithPath('queue/bad name'), '')


if __name__ == '__main__':
    unittest.main()
