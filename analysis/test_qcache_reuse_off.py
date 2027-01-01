"""PISOT_QCACHE_REUSE=0: no reader uses the shared A1B0 Q-cache in place of enumerating.

python3 -m unittest analysis.test_qcache_reuse_off      (needs sympy and mpmath: run it in WSL)

Review item 17 (docs/reviews/A17_clean_run_astra.md): B0 may skip its own tree by filtering the shared A1B0
Q-cache, and that cache can be incomplete. With the switch off (any value but unset, empty or 1) every
reader below must enumerate instead. Nothing here runs enum_q: the search steps are mocked and the cache
files are tiny made-up ones. One test per reader, plus saved state, result rows and the unset default:

  q_search._get_Q_lines        process_one_subtask (A1 and B0)       load_or_init_split (saved hits)
  worker.py: dispatch, _b0_cache_ready, _b0_waits                    piece_worker.py: fast path, _b0_waits_pq
  cluster/audit_cell.read_local_q                                    result rows carry qcache_reuse: false

A mixed fleet (review gap G2): the setting is in a piece-queue cell's identity and in a shared test run's record,
a done A1/B0 summary must say qcache_reuse=false for an off node to count it, and a worker with reuse off says
so at start (`qcache_reuse=off` on stdout, `qcache_reuse: false` in run_start).
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
for _p in (os.path.join(REPO, 'muse-resume', 'pipeline'), os.path.join(REPO, 'cluster'), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import qcache_reuse  # noqa: E402  (no maths packages needed)

try:
    import q_search
    import audit_cell
    import piece_worker as pw
    import test_piece_worker as tpw
    HAVE, WHY = True, ''
except Exception as exc:               # pragma: no cover - the maths packages are missing
    HAVE, WHY = False, repr(exc)
try:
    import test_reconcile as trc
    HAVE_WORKER = True
except Exception:                      # pragma: no cover
    HAVE_WORKER = False

OFF = {qcache_reuse.ENV: '0'}
STATS = {'prefilter_rejected': 0, 'mod2_rejected': 0, 'exact_checked': 0}
B0, A1 = ('B', 11, 0, 3), ('A', 11, 1, 3)


def env(value=None):
    """The process environment with the switch set to `value`, or removed when None."""
    base = {k: v for k, v in os.environ.items() if k != qcache_reuse.ENV}
    if value is not None:
        base[qcache_reuse.ENV] = value
    return mock.patch.dict(os.environ, base, clear=True)


def said(fn):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        res = fn()
    return res, out.getvalue()


class SwitchTest(unittest.TestCase):
    def setUp(self):
        qcache_reuse._LOGGED.clear()

    def test_only_unset_empty_or_one_means_reuse(self):
        for v in (None, '', '1', ' 1 '):
            with self.subTest(v=v), env(v):
                self.assertTrue(qcache_reuse.enabled())
                self.assertFalse(qcache_reuse.blocked('c', exists=True))
                self.assertEqual(qcache_reuse.row_fields(), {})
        for v in ('0', 'off', 'false', '2', 'x'):          # anything else, a typo included, is off
            with self.subTest(v=v), env(v):
                self.assertFalse(qcache_reuse.enabled())
                self.assertTrue(qcache_reuse.blocked('c', exists=False))
                self.assertEqual(qcache_reuse.row_fields(), {'qcache_reuse': False})

    def test_one_log_line_per_cell_and_only_when_a_cache_file_exists(self):
        with env('0'):
            _, out = said(lambda: qcache_reuse.blocked('B11.0.3', exists=False))
            self.assertEqual(out, '')
            _, out = said(lambda: [qcache_reuse.blocked('B11.0.3', exists=True) for _ in range(3)])
            self.assertEqual(out, 'qcache_reuse_off B11.0.3\n')
            _, out = said(lambda: qcache_reuse.blocked('A11.1.3', exists=True))
            self.assertEqual(out, 'qcache_reuse_off A11.1.3\n')
        with env(None):
            _, out = said(lambda: qcache_reuse.blocked('Z1.1.1', exists=True))
            self.assertEqual(out, '')


@unittest.skipUnless(HAVE, f'needs the maths packages q_search imports: {WHY if not HAVE else ""}')
class SearchSide(unittest.TestCase):
    """q_search.py: the Q lines of a cell, the saved split state, the result rows."""

    def setUp(self):
        qcache_reuse._LOGGED.clear()
        self.tmp = tempfile.mkdtemp(prefix='qcache_reuse_off_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        p = mock.patch.object(q_search, 'CKPT_DIR', self.tmp)
        p.start()
        self.addCleanup(p.stop)

    def cache(self, cell, lines=('1 2 3', '4 5 6')):
        case, t, delta, L = cell
        path = q_search._qcache_path(t, L, q_search.ceiling(case, t, delta, L), mode='A1B0')
        q_search._atomic_write(path, '\n'.join(lines) + '\n')
        return path

    def fresh_state(self, cell):
        st = q_search.load_or_init_split(*cell)
        self.assertTrue(st['queue'])
        return st

    # -- _get_Q_lines
    def get_lines(self, mode):
        calls = []

        def child(args, e, timeout, name=None):
            calls.append(args)
            return types.SimpleNamespace(returncode=0, stdout='7 7 7\n', stderr='')
        ceil = q_search.ceiling(*A1)
        with mock.patch.object(q_search, '_run_child', child):
            got, out = said(lambda: q_search._get_Q_lines(11, 3, ceil, 5, True, mode=mode))
        return got, calls, out

    def test_get_Q_lines_does_not_read_the_shared_cache_with_reuse_off(self):
        path = self.cache(A1)
        with env('0'):
            got, calls, out = self.get_lines('A1B0')
        self.assertEqual((got[0], got[2], len(calls)), (['7 7 7'], False, 1))
        self.assertIn('qcache_reuse_off t11.L3.A1B0', out)
        with open(path) as f:                                   # the writer is left alone
            self.assertEqual(f.read(), '7 7 7\n')

    def test_get_Q_lines_reads_it_when_reuse_is_unset(self):
        self.cache(A1)
        for v in (None, '1'):
            with env(v):
                got, calls, out = self.get_lines('A1B0')
            self.assertEqual((got[0], got[1], got[2], calls, out), (['1 2 3', '4 5 6'], 'qcache_hit', True, [], ''))

    def own_cache(self, mode):
        path = q_search._qcache_path(11, 3, q_search.ceiling(*A1), mode=mode)
        q_search._atomic_write(path, '8 8 8\n')
        return path

    def test_get_Q_lines_does_not_read_b0_own_cache_with_reuse_off(self):
        # G5: _assemble_qcache also writes B0's own `_B0_` file; the one-shot run_case must not finish B0 from it.
        path = self.own_cache('B0')
        with env('0'):
            got, calls, out = self.get_lines('B0')
        self.assertEqual((got[0], got[2], len(calls)), (['7 7 7'], False, 1))
        self.assertIn('qcache_reuse_off t11.L3.B0', out)

    def test_get_Q_lines_reads_b0_own_cache_when_reuse_is_unset(self):
        self.own_cache('B0')
        for v in (None, '1'):
            with env(v):
                got, calls, out = self.get_lines('B0')
            self.assertEqual((got[0], got[2], calls, out), (['8 8 8'], True, [], ''))

    def test_get_Q_lines_keeps_the_own_cache_of_other_cells_with_reuse_off(self):
        self.own_cache('A0')                # not an A1 or B0 cell: the switch is about those two
        with env('0'):
            got, calls, _ = self.get_lines('A0')
        self.assertEqual((got[0], got[2], calls), (['8 8 8'], True, []))

    # -- process_one_subtask, A1 and B0
    def one_subtask(self, cell, value):
        enum, filt = mock.Mock(return_value=(['9 9 9'], '', 5, 0)), mock.Mock(return_value=([], dict(STATS), True, None))
        with env(value), mock.patch.object(q_search, '_run_enum_q', enum), \
                mock.patch.object(q_search, 'filter_lines', mock.Mock(return_value=([], dict(STATS)))), \
                mock.patch.object(q_search, 'filter_lines_resumable', filt):
            (status, st), out = said(lambda: q_search.process_one_subtask(*cell))
        return status, st, enum, filt, out

    def test_b0_enumerates_instead_of_filtering_the_cache_with_reuse_off(self):
        self.cache(B0)
        status, st, enum, filt, out = self.one_subtask(B0, '0')
        self.assertNotEqual(status, 'cache_complete')
        self.assertEqual((enum.call_count, filt.call_count), (1, 0))
        self.assertFalse(st.get('qcache_hit'))
        self.assertIn('qcache_reuse_off B11.0.3', out)

    def test_a1_never_takes_the_cache_branch_with_reuse_off(self):
        self.cache(A1)
        status, st, enum, filt, out = self.one_subtask(A1, '0')
        self.assertNotEqual(status, 'cache_complete')
        self.assertEqual((enum.call_count, filt.call_count), (1, 0))
        self.assertIn('qcache_reuse_off A11.1.3', out)

    def test_b0_still_filters_the_cache_when_reuse_is_unset(self):
        self.cache(B0)
        status, st, enum, filt, out = self.one_subtask(B0, None)
        self.assertEqual((status, enum.call_count, filt.call_count), ('cache_complete', 0, 1))
        self.assertTrue(st['qcache_hit'])
        self.assertEqual(out, '')

    # -- saved state
    def saved(self, cell, **flags):
        st = self.fresh_state(cell)
        st.update(complete=True, queue=[], Q_count=2, **flags)
        q_search._save_split(st)

    def test_a_saved_cache_hit_is_not_trusted_with_reuse_off(self):
        for flags in ({'qcache_hit': True, 'cache_checked': True}, {'cache_checked': True}, {'qcache_hit': True}):
            with self.subTest(flags=flags):
                shutil.rmtree(self.tmp)
                os.makedirs(self.tmp)
                self.saved(B0, **flags)
                with env('0'):
                    st, out = said(lambda: q_search.load_or_init_split(*B0))
                self.assertFalse(st['complete'])
                self.assertTrue(st['queue'])
                self.assertFalse(st.get('qcache_hit') or st.get('cache_checked'))
                self.assertIn('qcache_reuse_off B11.0.3', out)
                arch = os.listdir(os.path.join(self.tmp, 'archived'))      # set aside, not deleted
                self.assertEqual(len(arch), 1, arch)
                self.assertIn('_qcache_reuse_off_', arch[0])

    def test_a_saved_cache_hit_is_kept_when_reuse_is_unset(self):
        self.saved(B0, qcache_hit=True, cache_checked=True)
        with env(None):
            st, out = said(lambda: q_search.load_or_init_split(*B0))
        self.assertTrue(st['complete'] and st['qcache_hit'])
        self.assertEqual(out, '')

    def test_a_saved_state_that_enumerated_is_kept_with_reuse_off(self):
        self.saved(B0)
        with env('0'):
            st, out = said(lambda: q_search.load_or_init_split(*B0))
        self.assertTrue(st['complete'])
        self.assertEqual(out, '')

    # -- result rows
    def test_the_rows_say_qcache_reuse_false_only_when_it_is_off(self):
        state = dict(Q_count=2, subtasks_done=1, splits=0, timeouts=0, nodes_total=3, elapsed=1.0, stats=dict(STATS))
        for v, want in (('0', {'qcache_reuse': False}), (None, {})):
            with self.subTest(v=v), env(v):
                split = q_search._split_row(state, *B0, [], 2)
                with mock.patch.object(q_search, '_get_Q_lines', return_value=([], '', False)):
                    one = q_search.run_case(*B0, checkpoint=False)
                for row in (split, one):
                    self.assertEqual({k: row[k] for k in row if k == 'qcache_reuse'}, want)


@unittest.skipUnless(HAVE and HAVE_WORKER, 'needs the maths packages and the scheduler test harness')
class WorkerSide(unittest.TestCase):
    """worker.py, through the fake queue of analysis/test_reconcile.py (a MagicMock q_search)."""

    def setUp(self):
        r = trc.ReconcileTest('run_twins')
        r.setUp()
        self.addCleanup(r.doCleanups)
        self.r = r

    def test_b0_pulls_its_own_checkpoint_not_the_cache_with_reuse_off(self):
        A, Bz = self.r.A1, self.r.B0
        # The cache file is there before the run starts, so B0 could take the body-less pull; with reuse off it must not.
        for value, pulled in ((None, [A]), ('0', [A, Bz])):
            with self.subTest(value=value), env(value):
                self.r.path.unlink(missing_ok=True)
                (self.r.base / 'qcache').write_text('')
                sync = mock.MagicMock()
                sync.local_state.return_value = None
                sync.pull_if_further.return_value = 'no_remote'
                sync.snapshot.return_value = None
                _, code, _ = self.r.run_twins(a1_free_at=1, qcache=False, sync=sync)
                self.assertEqual(code, 0)
                self.assertEqual([c.args[0] for c in sync.pull_if_further.call_args_list], pulled)

    def test_b0_does_not_wait_for_a_remote_a1_with_reuse_off(self):
        for value, claims_b0 in ((None, False), ('0', True)):
            with self.subTest(value=value), env(value):
                self.r.path.unlink(missing_ok=True)
                events, code, q = self.r.run_twins(a1_free_at=10 ** 6)       # A1 stays with another node
                self.assertEqual(('claim', 'B_13_d0_L2') in events, claims_b0)
                self.assertEqual(('mark_done', 'B_13_d0_L2') in events, claims_b0)

    def test_dispatch_does_not_filter_the_cache_with_reuse_off(self):
        # G6: A1 as well as B0. Narrowing the gate at worker.py's dispatch to B0 must fail this.
        for cell_name in ('B0', 'A1'):
            with self.subTest(cell=cell_name):
                self.dispatch(cell_name)

    def dispatch(self, cell_name):
        import importlib.util
        import concurrent.futures as cf
        r = self.r
        cell = getattr(r, cell_name)
        case, t, delta, L = cell
        for value in (None, '0'):
            with self.subTest(value=value), env(value):
                r.path.unlink(missing_ok=True)
                r.caps(1, [])
                cache = r.base / 'qcache'
                cache.write_text('')
                state = lambda complete: dict(case=case, t=t, delta=delta, L=L, queue=[] if complete else [[1], [2], [3]],
                                              complete=complete, subtasks_done=0, splits=0, Q_count=0, survivors=[])
                q = mock.MagicMock()
                q.ENUM_Q, q.ENUM_Q_VERSION = str(r.base / 'missing'), 1
                q.enum_env_hash.return_value, q.enum_env_items.return_value = '0123456789ab', []
                q.degree_d.return_value = 29
                q.ceiling.side_effect = lambda *a, **kw: int(a[:4] == cell)
                q._qcache_path.return_value = str(cache)
                q.load_or_init_split.side_effect = lambda *a, **kw: state(False)
                q.split_result.side_effect = lambda st, **kw: dict(
                    case=case, t=t, delta=delta, L=L, survivors=[], Q_count=0, stderr='',
                    **qcache_reuse.row_fields())      # as q_search's rows do
                spec = importlib.util.spec_from_file_location('test_worker_reuse_off', trc.PIPE / 'worker.py')
                worker = importlib.util.module_from_spec(spec)
                with mock.patch.dict(sys.modules, q_search=q, stage1=mock.MagicMock()):
                    spec.loader.exec_module(worker)
                filtered, plain = [], []

                def filt(*a):
                    filtered.append(a)
                    return 'cache_complete', state(True)
                worker.process_one_subtask = filt
                worker.run_spec_isolated = lambda *a: plain.append(a) or {'discard': True}
                q.apply_spec_outcome.side_effect = lambda st, res, **kw: ('complete', dict(st, queue=[], complete=True))
                args = ['worker', '--workers', '1', '--t-min', '13', '--t-max', '13',
                        '--caps-mode', 'certified', '--results-file', str(r.path)]
                ledger = str(r.base / f'shadow_{cell_name}_{value}.jsonl')
                with mock.patch.object(sys, 'argv', args), mock.patch.dict(
                        os.environ, PISOT_EXCLUSIONS=str(r.cfg), PISOT_SHADOW_LEDGER='1',
                        PISOT_SHADOW_LEDGER_PATH=ledger), \
                        mock.patch.object(cf, 'ProcessPoolExecutor', cf.ThreadPoolExecutor):
                    _, out = said(worker.main)
                self.assertEqual((len(filtered), len(plain) > 0), (1, False) if value is None else (0, True))
                # Startup log: one line when off, none otherwise; run_start carries the setting only when off.
                self.assertEqual(out.count('qcache_reuse=off'), 0 if value is None else 1)
                with open(ledger) as f:
                    start = [json.loads(ln) for ln in f if '"run_start"' in ln][0]
                self.assertEqual(start.get('qcache_reuse'), None if value is None else False)


@unittest.skipUnless(HAVE, f'needs the maths packages q_search imports: {WHY if not HAVE else ""}')
class PieceQueueSide(unittest.TestCase):
    """piece_worker.py: the fast B0 path and the wait for A1, through the fake table of test_piece_worker."""

    B0 = ('B', 6, 0, 4)

    def setUp(self):
        qcache_reuse._LOGGED.clear()
        self.filtered = []

    def go(self, value, t, clock, s3q, pending, done=None, shadow=None, name='n1'):
        def fake_filter(case, t_, delta, L, lines, trace_k):
            self.filtered.append(len(lines))
            return [], dict(STATS)
        with env(value), mock.patch.object(pw, '_filter_chunk', fake_filter):
            return tpw.run(t, clock, tpw.Plan(), tempfile.mkdtemp(), s3q=s3q, pending=pending, done=done,
                           shadow=shadow, name=name, workers=2)

    def by_case(self, res):
        return {(r['case'], r['delta']): r for r in tpw.rows(res['results'])}

    def test_b0_is_searched_not_filtered_with_reuse_off_and_a1_done_first(self):
        for value, hit in ((None, True), ('0', False)):
            with self.subTest(value=value):
                self.filtered.clear()
                t, clock, s3q = tpw.FakeTable(), tpw.Clock(), tpw.FakeS3Q()
                first = self.go(None, t, clock, s3q, [tpw.CELL_KEY])            # A1 done; its blob is in S3
                self.assertEqual(first['exit_code'], 0, first['error'])
                res = self.go(value, t, clock, s3q, [self.B0], done={tpw.CELL_KEY}, name='n2')
                self.assertEqual(res['exit_code'], 0, res['error'])
                row = self.by_case(res)[('B', 0)]
                self.assertEqual(row['qcache_hit'], hit)
                self.assertEqual(sum(self.filtered), 4 if hit else 0)
                self.assertEqual(row.get('qcache_reuse'), None if hit else False)

    def test_b0_does_not_wait_for_a1_in_the_same_run_with_reuse_off(self):
        for value, waits in ((None, True), ('0', False)):
            with self.subTest(value=value):
                shadow = tpw.Shadow()
                res = self.go(value, tpw.FakeTable(), tpw.Clock(), tpw.FakeS3Q(), [self.B0, tpw.CELL_KEY], shadow=shadow)
                self.assertEqual(res['exit_code'], 0, res['error'])
                self.assertEqual('task_waiting' in shadow.names(), waits)
                rows = self.by_case(res)
                self.assertEqual(rows[('B', 0)].get('qcache_reuse'), None if waits else False)
                self.assertEqual(rows[('A', 1)].get('qcache_reuse'), None if waits else False)
                self.assertFalse(rows[('B', 0)]['qcache_hit'] and not waits)


@unittest.skipUnless(HAVE, f'needs the maths packages q_search imports: {WHY if not HAVE else ""}')
class MixedFleet(unittest.TestCase):
    """G2: a node with reuse on (or on older code) must not finish A1 or B0 from the cache for nodes with it off."""

    B0 = PieceQueueSide.B0

    def ident(self, value, key=None):
        with env(value):
            return pw._cell_identity(key or tpw.CELL_KEY, {'mode': 'x', 'version': 1}, 2, 4)

    def test_the_identity_changes_only_with_reuse_off(self):
        default = self.ident(None)
        self.assertNotIn('qcache_reuse', default)
        self.assertEqual(self.ident('1'), default)
        self.assertEqual(self.ident(''), default)
        off = self.ident('0')
        self.assertIs(off['qcache_reuse'], False)
        self.assertEqual({k: v for k, v in off.items() if k != 'qcache_reuse'}, default)
        self.assertEqual(self.ident('off'), off)

    def test_nodes_that_disagree_cannot_share_a_cell(self):
        from test_piece_queue_dynamo import FakeBlobs
        t, clock = tpw.FakeTable(), tpw.Clock()
        pq, _ = tpw.make_queue(t, owner='n1/aaaa', clock=clock, spill_bytes=3000, blob_store=FakeBlobs())
        roots = [list(r) for r in tpw.ROOTS]
        for first, second in ((None, '0'), ('0', None)):
            cell = f'A_6_d1_L4_{first}'
            self.assertEqual(pq.seed_cell(cell, self.ident(first), roots), 'created')
            self.assertEqual(pq.seed_cell(cell, self.ident(first), roots), 'exists_same')
            with self.assertRaises(ValueError):
                pq.seed_cell(cell, self.ident(second), roots)

    def finish(self, value, t, clock, s3q, pending, name, done=None):
        def fake_filter(case, t_, delta, L, lines, trace_k):
            return [], dict(STATS)
        with env(value), mock.patch.object(pw, '_filter_chunk', fake_filter):
            return tpw.run(t, clock, tpw.Plan(), tempfile.mkdtemp(), s3q=s3q, pending=pending, done=done,
                           name=name, workers=2)

    def test_an_off_node_refuses_an_a1_a_reuse_on_node_finished(self):
        t, clock, s3q = tpw.FakeTable(), tpw.Clock(), tpw.FakeS3Q()
        first = self.finish(None, t, clock, s3q, [tpw.CELL_KEY], 'n1')
        self.assertEqual(first['exit_code'], 0, first['error'])
        self.assertNotIn('qcache_reuse', first['pq'].get_cell_done(tpw.CELL))
        res = self.finish('0', t, clock, s3q, [tpw.CELL_KEY], 'n2')
        self.assertNotEqual(res['exit_code'], 0)
        self.assertIn('PISOT_QCACHE_REUSE is off here', res['error'])
        self.assertIn('qcache_reuse=false', res['error'])
        self.assertEqual(tpw.rows(res['results']), [])      # nothing was counted from it

    def test_an_off_node_refuses_a_b0_a_reuse_on_node_filtered_from_the_cache(self):
        t, clock, s3q = tpw.FakeTable(), tpw.Clock(), tpw.FakeS3Q()
        self.assertEqual(self.finish(None, t, clock, s3q, [tpw.CELL_KEY], 'n1')['exit_code'], 0)
        hit = self.finish(None, t, clock, s3q, [self.B0], 'n2', done={tpw.CELL_KEY})
        self.assertEqual(hit['exit_code'], 0, hit['error'])
        self.assertTrue(hit['pq'].get_cell_done('B_6_d0_L4')['qcache_hit'])
        res = self.finish('0', t, clock, s3q, [self.B0], 'n3', done={tpw.CELL_KEY})
        self.assertNotEqual(res['exit_code'], 0)
        self.assertIn('qcache_hit', res['error'])

    def test_off_nodes_share_a_run_and_say_so_in_the_done_summary(self):
        t, clock, s3q = tpw.FakeTable(), tpw.Clock(), tpw.FakeS3Q()
        first = self.finish('0', t, clock, s3q, [tpw.CELL_KEY], 'n1')
        self.assertEqual(first['exit_code'], 0, first['error'])
        summary = first['pq'].get_cell_done(tpw.CELL)
        self.assertIs(summary['qcache_reuse'], False)
        self.assertFalse(summary['qcache_hit'])
        again = self.finish('0', t, clock, s3q, [tpw.CELL_KEY], 'n2')
        self.assertEqual(again['exit_code'], 0, again['error'])

    def test_a_reuse_on_node_still_accepts_whatever_is_done(self):
        t, clock, s3q = tpw.FakeTable(), tpw.Clock(), tpw.FakeS3Q()
        self.assertEqual(self.finish('0', t, clock, s3q, [tpw.CELL_KEY], 'n1')['exit_code'], 0)
        self.assertEqual(self.finish(None, t, clock, s3q, [tpw.CELL_KEY], 'n2')['exit_code'], 0)

    def test_the_done_summary_rule(self):
        ok = {'qcache_hit': False, 'qcache_reuse': False}
        with env('0'):
            self.assertIsNone(qcache_reuse.reused_done_problem(ok))
            self.assertIn('qcache_hit', qcache_reuse.reused_done_problem(dict(ok, qcache_hit=True)))
            self.assertIn('older than the switch', qcache_reuse.reused_done_problem({'qcache_hit': False}))
            self.assertIsNotNone(qcache_reuse.reused_done_problem(None))
        with env(None):
            self.assertIsNone(qcache_reuse.reused_done_problem({'qcache_hit': True}))


@unittest.skipUnless(HAVE, f'needs the maths packages q_search imports: {WHY if not HAVE else ""}')
class SharedRunRecord(unittest.TestCase):
    """G2, classic worker: check_shared_run_env refuses a node whose reuse setting differs from the run's."""

    class Q:
        def __init__(self):
            self.blobs = {}

        def put_blob_once(self, name, body):
            return self.blobs.setdefault(name, body) is body

        def get_blob(self, name):
            return self.blobs.get(name)

    def check(self, q, value):
        import worker
        e = {} if value is None else {qcache_reuse.ENV: value}
        return worker.check_shared_run_env(q, 'r1', env=e, tries=1, wait=0)

    def test_nodes_that_disagree_refuse_each_other_in_both_orders(self):
        for first, second in (('0', None), (None, '0'), ('0', '1')):
            with self.subTest(first=first, second=second):
                q = self.Q()
                self.assertIsNone(self.check(q, first))
                self.assertIsNone(self.check(q, first))
                err = self.check(q, second)
                self.assertIn('PISOT_QCACHE_REUSE', err)

    def test_nodes_that_agree_share_a_run(self):
        for a, b in ((None, '1'), ('0', 'off')):
            q = self.Q()
            self.assertIsNone(self.check(q, a))
            self.assertIsNone(self.check(q, b))

    def test_a_default_run_is_recorded_as_before_and_an_off_run_says_so(self):
        import worker
        q = self.Q()
        self.check(q, None)
        self.assertNotIn('qcache_reuse', json.loads(q.blobs[worker.RUN_SETTINGS]))
        q = self.Q()
        self.check(q, '0')
        self.assertIs(json.loads(q.blobs[worker.RUN_SETTINGS])['qcache_reuse'], False)

    def test_a_run_started_by_code_older_than_the_switch_counts_as_reuse_on(self):
        import worker
        q = self.Q()
        self.check(q, None)                                   # same bytes an old node writes
        self.assertIn('PISOT_QCACHE_REUSE=on', self.check(q, '0'))


class StartLine(unittest.TestCase):
    def test_one_line_only_when_reuse_is_off(self):
        for v, want in ((None, ''), ('1', ''), ('0', 'qcache_reuse=off')):
            with self.subTest(v=v), env(v):
                got, out = said(qcache_reuse.announce)
                self.assertEqual(got, bool(want))
                self.assertEqual(out.count('qcache_reuse=off'), 1 if want else 0)
                self.assertLessEqual(out.count('\n'), 1)


@unittest.skipUnless(HAVE, f'needs the maths packages q_search imports: {WHY if not HAVE else ""}')
class AuditSide(unittest.TestCase):
    def test_the_audit_does_not_take_a1_qcache_as_the_cells_q_lines_with_reuse_off(self):
        qcache_reuse._LOGGED.clear()
        tmp = tempfile.mkdtemp(prefix='qcache_reuse_off_audit_')
        self.addCleanup(shutil.rmtree, tmp, True)
        key = ('A', 14, 1, 4)
        with mock.patch.object(q_search, 'CKPT_DIR', tmp):
            qp = q_search._qcache_path(14, 4, q_search.ceiling(*key), mode='A1B0')
        os.makedirs(os.path.dirname(qp), exist_ok=True)
        with open(qp, 'w') as f:
            f.write('1 2 3\n')
        with env(None):
            lines, source = audit_cell.read_local_q(key, ckpt_dir=tmp)
        self.assertEqual(lines, ['1 2 3'])
        self.assertIn('the A1 qcache', source)
        with env('0'):
            (lines, source), out = said(lambda: audit_cell.read_local_q(key, ckpt_dir=tmp))
        self.assertEqual((lines, source), (None, None))
        self.assertIn('qcache_reuse_off A14.1.4', out)


class DoneCellRecords(unittest.TestCase):
    """qcache_reuse.verify_done_cells: every record a "done" cell can come from is judged by the one rule
    (review A17 N1/G4). No maths packages needed."""

    A1K, B0K = ('A', 14, 1, 5), ('B', 14, 0, 5)
    OK = {'qcache_hit': False, 'qcache_reuse': False}

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='qcache_reuse_off_done_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.results = os.path.join(self.tmp, 'results.jsonl')

    def write_rows(self, *rows):
        with open(self.results, 'w') as f:
            for key, flags in rows:
                f.write(json.dumps(dict(zip(('case', 't', 'delta', 'L'), key), survivors=[], **flags)) + '\n')

    def verify(self, keys, value='0', **kw):
        with env(value):
            return qcache_reuse.verify_done_cells(keys, self.results, **kw)

    def test_rows_in_the_results_file_are_judged(self):
        self.write_rows((self.A1K, self.OK), (self.B0K, {'qcache_hit': True, 'qcache_reuse': False}),
                        (('A', 14, 1, 6), {'qcache_hit': False}))             # an older worker: no flag at all
        got = self.verify([self.A1K, self.B0K, ('A', 14, 1, 6)])
        self.assertIsNone(got[self.A1K])
        self.assertEqual(got[self.B0K][0], 'bad')
        self.assertIn('qcache_hit', got[self.B0K][1])
        self.assertIn('results file', got[self.B0K][1])
        self.assertEqual(got[('A', 14, 1, 6)][0], 'bad')
        self.assertIn('qcache_reuse=false', got[('A', 14, 1, 6)][1])

    def test_one_failing_row_of_two_fails_the_cell(self):
        self.write_rows((self.A1K, self.OK), (self.A1K, {'qcache_hit': True, 'qcache_reuse': False}))
        self.assertEqual(self.verify([self.A1K])[self.A1K][0], 'bad')

    def test_a_cell_with_no_record_is_not_counted(self):
        self.write_rows((self.B0K, self.OK))
        got = self.verify([self.A1K])
        self.assertEqual(got[self.A1K][0], 'bad')
        self.assertIn('no record', got[self.A1K][1])

    def test_only_a1_and_b0_cells_are_looked_at(self):
        self.write_rows()
        self.assertEqual(self.verify([('A', 14, 0, 5), ('B', 14, 1, 5)]), {})

    def test_an_archived_cell_is_judged_from_the_end_of_its_file(self):
        import gzip
        arch = os.path.join(self.tmp, 'ledger')
        os.makedirs(os.path.join(arch, 't14'))
        def put(key, tail):
            body = '{"case": "A", "survivors": [' + '"x", ' * 200000 + '"y"], ' + tail + '}\n'
            with gzip.open(os.path.join(arch, 't14', qcache_reuse.cell_label(key) + '.json.gz'), 'wt') as f:
                f.write(body)
        put(self.A1K, '"qcache_hit": false, "qcache_reuse": false, "split": {}')
        put(self.B0K, '"qcache_hit": true, "qcache_reuse": false')
        put(('A', 14, 1, 6), '"qcache_hit": false')
        self.write_rows()
        with env('0'):
            got = qcache_reuse.verify_done_cells([self.A1K, self.B0K, ('A', 14, 1, 6)], self.results,
                                                 archive_dir=arch, require_record=True)
        self.assertIsNone(got[self.A1K])
        self.assertIn('committed ledger file', got[self.B0K][1])
        self.assertEqual(got[('A', 14, 1, 6)][0], 'bad')
        with open(os.path.join(arch, 't14', 'A_14_d1_L5.json.gz'), 'wb') as f:
            f.write(b'not gzip')
        with env('0'):
            got = qcache_reuse.verify_done_cells([self.A1K], self.results, archive_dir=arch)
        self.assertEqual(got[self.A1K][0], 'bad')

    def test_the_archive_reader_keeps_only_the_tail(self):
        import gzip
        path = os.path.join(self.tmp, 'c.json.gz')
        with gzip.open(path, 'wt') as f:
            f.write('{"qcache_hit": true, ' + '"x" ' * 5000 + ', "qcache_hit": false, "qcache_reuse": false}')
        self.assertEqual(qcache_reuse.archive_fields(path, tail_bytes=200),
                         {'qcache_hit': False, 'qcache_reuse': False})

    class Marker:
        def __init__(self, recs):
            self.recs = recs

        def get_done(self, name):
            rec = self.recs.get(name)
            if isinstance(rec, Exception):
                raise rec
            return rec

    def test_an_s3_done_marker_is_judged_and_an_unreadable_one_waits(self):
        self.write_rows()
        marks = self.Marker({'A_14_d1_L5': dict(self.OK, survivors=[]),
                             'B_14_d0_L5': {'qcache_hit': True, 'qcache_reuse': False}})
        got = self.verify([self.A1K, self.B0K], s3q=marks)
        self.assertIsNone(got[self.A1K])
        self.assertIn('S3 done marker', got[self.B0K][1])
        got = self.verify([self.A1K], s3q=self.Marker({'A_14_d1_L5': OSError('S3 down')}))
        self.assertEqual(got[self.A1K][0], 'wait')
        self.assertIn('S3 down', got[self.A1K][1])

    def test_a_piece_summary_is_judged_and_an_unreadable_one_waits(self):
        self.write_rows((self.A1K, self.OK))
        got = self.verify([self.A1K], summary_of=lambda c: {'qcache_hit': True, 'qcache_reuse': False})
        self.assertIn('piece-queue done summary', got[self.A1K][1])
        self.assertIsNone(self.verify([self.A1K], summary_of=lambda c: dict(self.OK))[self.A1K])
        self.assertIsNone(self.verify([self.A1K], summary_of=lambda c: None)[self.A1K])    # the row alone is enough

        def boom(c):
            raise OSError('table down')
        self.assertEqual(self.verify([self.A1K], summary_of=boom)[self.A1K][0], 'wait')

    def test_with_reuse_on_nothing_is_read_and_every_cell_passes(self):
        def boom(*a):
            raise AssertionError('read with reuse on')
        marks = mock.Mock(get_done=boom)
        for value in (None, '1'):
            got = self.verify([self.A1K, self.B0K], value=value, s3q=marks, summary_of=boom)
            self.assertEqual(got, {self.A1K: None, self.B0K: None})


@unittest.skipUnless(HAVE, f'needs the maths packages q_search imports: {WHY if not HAVE else ""}')
class DoneAtStartPieceQueue(unittest.TestCase):
    """N1, piece queue: a node that starts after the cells were finished, with `start_done` as worker.py
    passes it, checks their done summaries; and N2: every point that counts a cell as done checks first."""

    B0 = PieceQueueSide.B0

    def setUp(self):
        self.t, self.clock, self.s3q = tpw.FakeTable(), tpw.Clock(), tpw.FakeS3Q()

    def finish(self, value, pending, name, done=None, plan=None, bounded=False, **kw):
        def fake_filter(case, t_, delta, L, lines, trace_k):
            return [], dict(STATS)
        runner = tpw.run_bounded if bounded else tpw.run
        with env(value), mock.patch.object(pw, '_filter_chunk', fake_filter):
            return runner(self.t, self.clock, plan or tpw.Plan(), tempfile.mkdtemp(), s3q=self.s3q,
                          pending=pending, done=done, name=name, workers=2, **kw)

    def test_a_cell_done_by_a_reuse_on_node_before_this_one_started_stops_it(self):
        first = self.finish(None, [tpw.CELL_KEY], 'n1')
        self.assertEqual(first['exit_code'], 0, first['error'])
        res = self.finish('0', [], 'n2', done={tpw.CELL_KEY}, start_done=[tpw.CELL_KEY])
        self.assertNotEqual(res['exit_code'], 0)
        self.assertIn(tpw.CELL, res['error'])
        self.assertIn('qcache_reuse=false', res['error'])

    def test_a_b0_filtered_from_the_cache_before_this_node_started_stops_it(self):
        self.assertEqual(self.finish(None, [tpw.CELL_KEY], 'n1')['exit_code'], 0)
        hit = self.finish(None, [self.B0], 'n2', done={tpw.CELL_KEY})
        self.assertTrue(hit['pq'].get_cell_done('B_6_d0_L4')['qcache_hit'])
        res = self.finish('0', [], 'n3', done={self.B0}, start_done=[self.B0])
        self.assertNotEqual(res['exit_code'], 0)
        self.assertIn('qcache_hit', res['error'])

    def test_an_all_off_run_is_not_stopped_by_the_start_check(self):
        first = self.finish('0', [tpw.CELL_KEY], 'n1')
        self.assertEqual(first['exit_code'], 0, first['error'])
        res = self.finish('0', [], 'n2', done={tpw.CELL_KEY}, start_done=[tpw.CELL_KEY])
        self.assertEqual(res['exit_code'], 0, res['error'])

    def test_a_done_cell_with_no_summary_in_the_table_is_left_to_its_row_check(self):
        res = self.finish('0', [], 'n2', done={tpw.CELL_KEY}, start_done=[tpw.CELL_KEY])
        self.assertEqual(res['exit_code'], 0, res['error'])

    def test_with_reuse_on_the_start_cells_are_not_looked_at(self):
        self.assertEqual(self.finish(None, [tpw.CELL_KEY], 'n1')['exit_code'], 0)
        res = self.finish(None, [], 'n2', done={tpw.CELL_KEY}, start_done=[tpw.CELL_KEY])
        self.assertEqual(res['exit_code'], 0, res['error'])

    def test_an_unreadable_summary_at_start_stops_the_run_rather_than_counting_the_cell(self):
        from piece_store import S3Transient
        from piece_queue_dynamo import DynamoPieceQueue as Q
        self.assertEqual(self.finish('0', [tpw.CELL_KEY], 'n1')['exit_code'], 0)

        def down(self, cell):
            raise S3Transient('table down')
        with mock.patch.object(Q, 'get_cell_done', down):
            res = self.finish('0', [], 'n2', done={tpw.CELL_KEY}, start_done=[tpw.CELL_KEY])
        self.assertNotEqual(res['exit_code'], 0)
        self.assertIn('cannot be read', res['error'])

    # ---- N2: the four acceptance points -------------------------------------------------------------------

    def reused_summary(self):
        """The done summary of A1 as a reuse-on node leaves it."""
        first = self.finish(None, [tpw.CELL_KEY], 'n1')
        self.assertEqual(first['exit_code'], 0, first['error'])
        return first['pq'].get_cell_done(tpw.CELL)

    def test_n2_refresh_does_not_count_a_cell_whose_summary_is_unreadable_and_then_stops_on_it(self):
        from piece_store import S3Transient
        from piece_queue_dynamo import DynamoPieceQueue as Q
        self.reused_summary()
        real, calls = Q.get_cell_done, []

        def flaky(self, cell):
            calls.append(cell)
            if len(calls) <= 3:
                raise S3Transient('bad moment')
            return real(self, cell)
        with mock.patch.object(Q, 'get_cell_done', flaky):
            res = self.finish('0', [tpw.CELL_KEY], 'n2', bounded=True)
        self.assertNotEqual(res['exit_code'], 0, 'the cell was counted while its summary could not be read')
        self.assertIn('qcache_reuse=false', res['error'])
        self.assertEqual(tpw.rows(res['results']), [])

    def other_node_finishes_during_the_search(self, patch_assemble=False):
        """n2 (reuse off) searches A1; while it does, a reuse-on node 'finishes' it: from then on the table
        answers with the reused summary (the table itself is not changed, so n2 assembles as usual)."""
        from piece_queue_dynamo import DynamoPieceQueue as Q
        summary = self.reused_summary()
        flag = {'on': False}
        real_get, real_asm = Q.get_cell_done, Q.try_assemble

        def get(self, cell):
            # Only the readers that count a cell see the other node's summary: the table's own assembly
            # (try_assemble) keeps its real answer, so this reaches _record_finished_cell's check.
            caller = sys._getframe(1).f_code.co_name
            if flag['on'] and caller in ('_record_finished_cell', '_accept'):
                return summary
            return real_get(self, cell)

        def asm(self, cell, on_claim=None):
            return ('already_done', None) if flag['on'] else real_asm(self, cell, on_claim=on_claim)

        class SignalPlan(tpw.Plan):
            def __call__(me, *a):
                flag['on'] = True
                return tpw.Plan.__call__(me, *a)
        self.t, self.s3q = tpw.FakeTable(), tpw.FakeS3Q()          # a fresh table for n2: A1 is not done in it
        patches = [mock.patch.object(Q, 'get_cell_done', get)]
        if patch_assemble:
            patches.append(mock.patch.object(Q, 'try_assemble', asm))
        with contextlib.ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            return self.finish('0', [tpw.CELL_KEY], 'n2', plan=SignalPlan(), bounded=True)

    def test_n2_a_cell_another_node_finished_while_this_one_assembled_is_checked_first(self):
        res = self.other_node_finishes_during_the_search()
        self.assertNotEqual(res['exit_code'], 0)
        self.assertIn('qcache_reuse=false', res['error'])
        self.assertNotIn(tpw.CELL_KEY, res['done'])

    def test_n2_already_done_at_assembly_is_checked_before_it_is_counted(self):
        res = self.other_node_finishes_during_the_search(patch_assemble=True)
        self.assertNotEqual(res['exit_code'], 0)
        self.assertIn('qcache_reuse=false', res['error'])
        self.assertNotIn(tpw.CELL_KEY, res['done'])

    def test_n2_already_done_at_seeding_is_checked_at_once(self):
        from piece_queue_dynamo import DynamoPieceQueue as Q
        self.reused_summary()
        with mock.patch.object(Q, 'list_cells', lambda self: {}):       # the refresh cannot be what stops it
            res = self.finish('0', [tpw.CELL_KEY], 'n2', bounded=True)
        self.assertNotEqual(res['exit_code'], 0)
        self.assertIn('qcache_reuse=false', res['error'])
        self.assertNotIn(tpw.CELL_KEY, res['done'])       # refused at seeding, not counted and caught later

    def test_n2_the_end_of_the_run_checks_what_the_run_counted(self):
        """A cell in the run's list that reached `done` without a check is caught before the run can end 0."""
        self.reused_summary()
        done = set()
        real_run = pw.run_piece_queue

        from piece_queue_dynamo import DynamoPieceQueue as Q

        def sneaky(**kw):                    # the cell is counted done by a path that skips the check
            kw['done'].add(tpw.CELL_KEY)
            return real_run(**kw)
        with mock.patch.object(pw, 'run_piece_queue', sneaky), \
                mock.patch.object(Q, 'list_cells', lambda self: {}):      # the refresh cannot be what stops it
            res = self.finish('0', [tpw.CELL_KEY], 'n2', done=done, start_done=[])
        self.assertNotEqual(res['exit_code'], 0)
        self.assertIn('qcache_reuse=false', res['error'])

    def test_a_row_this_node_built_without_the_flag_is_not_written(self):
        start = self.clock()
        with mock.patch.object(qcache_reuse, 'row_fields', lambda env=None: {}):
            with env('0'):
                res = self.finish('0', [tpw.CELL_KEY], 'n1')
        self.assertNotEqual(res['exit_code'], 0)
        self.assertIn('assembled here', res['error'])
        self.assertEqual(tpw.rows(res['results']), [])
        self.assertLess(self.clock() - start, 60, 'the refusal was retried as a bad moment instead of stopping at once')


    # ---- the final round: N4 and N5 in the piece queue -----------------------------------------------------

    def test_n4_a_fatal_error_in_the_pending_finish_retry_stops_the_run_at_once(self):
        """The row is written, a later step has a bad moment, and the retry meets the own-row refusal: the
        run must stop on it, not count it as a bad moment and retry for 15 minutes."""
        from piece_queue_dynamo import DynamoPieceQueue as Q
        from piece_store import S3Transient
        armed, real_finish, real_problem = [False], Q.finish_assemble, qcache_reuse.reused_done_problem

        def finish(self, *a, **kw):
            if not armed[0]:
                armed[0] = True
                raise S3Transient('bad moment after the row was written')
            return real_finish(self, *a, **kw)

        def problem(fields, what='the done summary'):
            if armed[0] and what == 'the row this node built':
                return 'did not say it enumerated'          # the retry meets a refusal
            return real_problem(fields, what)
        start = self.clock()
        with mock.patch.object(Q, 'finish_assemble', finish), \
                mock.patch.object(qcache_reuse, 'reused_done_problem', problem):
            res = self.finish('0', [tpw.CELL_KEY], 'n1', bounded=True)
        self.assertTrue(armed[0], 'the retry path was not reached')
        self.assertNotEqual(res['exit_code'], 0)
        self.assertIn('was assembled here', res['error'])
        self.assertNotIn('could not be finished', res['error'])
        self.assertLess(self.clock() - start, 120, 'the refusal was retried as a bad moment instead of stopping')

    def test_n5_a_summary_that_stays_unreadable_stops_the_run_naming_the_cell(self):
        from piece_store import S3Transient
        from piece_queue_dynamo import DynamoPieceQueue as Q
        self.reused_summary()

        def down(self, cell):
            raise S3Transient('table down')
        with mock.patch.object(Q, 'get_cell_done', down), mock.patch.object(qcache_reuse, 'HOLD_GIVE_UP_SEC', 60.0):
            res = self.finish('0', [tpw.CELL_KEY], 'n2', bounded=True)
        self.assertNotEqual(res['exit_code'], 0)
        self.assertIn(f'{tpw.CELL} is already done and its record could not be read for', res['error'])
        self.assertNotIn(tpw.CELL_KEY, res['done'])

    def test_n5_a_summary_that_is_back_in_time_is_counted_and_the_run_is_not_stopped(self):
        """Unreadable for a while (well inside the limit), then readable: an all-off run is not stopped."""
        from piece_store import S3Transient
        from piece_queue_dynamo import DynamoPieceQueue as Q
        self.assertEqual(self.finish('0', [tpw.CELL_KEY], 'n1')['exit_code'], 0)
        real, calls = Q.get_cell_done, []

        def flaky(self, cell):
            calls.append(cell)
            if len(calls) <= 3:
                raise S3Transient('bad moment')
            return real(self, cell)
        with mock.patch.object(Q, 'get_cell_done', flaky):
            res = self.finish('0', [tpw.CELL_KEY], 'n2', bounded=True, done=set())
        self.assertEqual(res['exit_code'], 0, res['error'])
        self.assertIn(tpw.CELL_KEY, res['done'])
        self.assertGreater(len(calls), 3)


@unittest.skipUnless(HAVE and HAVE_WORKER, 'needs the maths packages and the scheduler test harness')
class DoneAtStartClassic(unittest.TestCase):
    """N1, classic (non-piece-queue) worker: through the fake queue of analysis/test_reconcile.py."""

    A1_ROW = {'case': 'A', 't': 13, 'delta': 1, 'L': 2, 'survivors': []}

    def setUp(self):
        r = trc.ReconcileTest('run_twins')
        r.setUp()
        self.addCleanup(r.doCleanups)
        self.r = r
        r.path.unlink(missing_ok=True)

    def put_row(self, **flags):
        self.r.path.write_text(json.dumps(dict(self.A1_ROW, **flags)) + '\n')

    def run_off(self, value='0', **kw):
        with env(value):
            (events, code, q), out = said(lambda: self.r.run_twins(**kw))
        return events, code, out

    def test_a_row_a_reuse_on_node_wrote_stops_the_worker_before_any_work(self):
        self.put_row(qcache_hit=True)
        events, code, out = self.run_off(a1_free_at=1)
        self.assertEqual(code[:0] or 'ERROR' in str(code), True)
        self.assertIn('A_13_d1_L2', str(code))
        self.assertIn('qcache_reuse refused A_13_d1_L2', out)
        self.assertIn('1 done A1/B0 cell(s) checked', out)
        self.assertEqual([e for e in events if e[0] in ('claim', 'mark_done')], [])

    def test_a_row_from_before_the_switch_stops_the_worker(self):
        self.put_row()
        events, code, out = self.run_off(a1_free_at=1)
        self.assertIn('qcache_reuse=false', str(code))

    def test_a_row_that_says_reuse_was_off_is_counted_and_the_run_goes_on(self):
        self.put_row(qcache_hit=False, qcache_reuse=False)
        events, code, out = self.run_off(a1_free_at=1)
        self.assertEqual(code, 0)
        self.assertIn('1 done A1/B0 cell(s) checked', out)
        self.assertIn(', 0 refused', out)
        self.assertEqual([e[1] for e in events if e[0] == 'mark_done'], ['B_13_d0_L2'])    # only B0 was left

    def test_the_start_line_counts_nothing_when_no_cell_is_done(self):
        events, code, out = self.run_off(a1_free_at=1)
        self.assertEqual(code, 0)
        self.assertIn('0 done A1/B0 cell(s) checked', out)
        self.assertIn(', 0 refused', out)

    def test_with_reuse_on_the_rows_are_not_read_and_no_line_is_printed(self):
        self.put_row(qcache_hit=True)
        events, code, out = self.run_off(value=None, a1_free_at=1)
        self.assertEqual(code, 0)
        self.assertNotIn('qcache_reuse', out)

    def test_an_s3_marker_a_reuse_on_node_wrote_stops_the_worker_at_start(self):
        events, code, out = self.run_off(done_at=1, markers={'A_13_d1_L2': {'qcache_hit': True}})
        self.assertIn('A_13_d1_L2', str(code))
        self.assertIn('S3 done marker', out)
        self.assertEqual([e for e in events if e[0] == 'mark_done'], [])

    def test_an_unreadable_marker_stops_the_worker_at_start_instead_of_counting_the_cell(self):
        events, code, out = self.run_off(done_at=1, markers={'A_13_d1_L2': OSError('S3 down')})
        self.assertIn('cannot be read', str(code))
        self.assertEqual([e for e in events if e[0] == 'mark_done'], [])

    def test_a_marker_a_reuse_on_node_writes_during_the_run_stops_the_worker(self):
        """The poll adds cells another node finished: here A1 shows in the listing from its 3rd call."""
        events, code, out = self.run_off(done_at=3, wait='5',
                                         markers={'A_13_d1_L2': {'qcache_hit': True, 'qcache_reuse': False}})
        self.assertEqual(code, 1)
        self.assertIn('qcache_reuse refused A_13_d1_L2', out)
        self.assertEqual([e for e in events if e[0] == 'mark_done'], [])

    def test_a_marker_that_says_reuse_was_off_is_counted_during_the_run(self):
        events, code, out = self.run_off(done_at=3, markers={'A_13_d1_L2': {'qcache_hit': False,
                                                                           'qcache_reuse': False}})
        self.assertEqual(code, 76)          # not stopped: A1 counted, then the run idles out as in test_reconcile
        self.assertNotIn('qcache_reuse refused', out)

    def test_a_cell_whose_claim_answers_done_is_checked_before_it_is_counted(self):
        self.put_row()           # not in the results: A1 is not done at start
        self.r.path.unlink()
        events, code, out = self.run_off(a1_free_at=1, claim_done=('A_13_d1_L2',),
                                         markers={'A_13_d1_L2': {'qcache_hit': True, 'qcache_reuse': False}})
        self.assertEqual(code, 1)
        self.assertIn('qcache_reuse refused A_13_d1_L2', out)

    def test_a_row_this_worker_built_without_the_flag_is_not_written_or_marked_done(self):
        with mock.patch.object(qcache_reuse, 'row_fields', lambda env=None: {}):
            events, code, out = self.run_off(a1_free_at=1)
        self.assertEqual(code, 1)
        self.assertIn('the row this node built', out)
        self.assertEqual([e for e in events if e[0] == 'mark_done'], [])
        self.assertFalse(self.r.path.exists() and self.r.path.read_text().strip())


    # ---- the final round (review A17 section 10): S14, S17, N5 --------------------------------------------

    def hold_run(self, markers, wait='0.3', **kw):
        """A1 shows up as done from the 3rd listing; `markers` is what its S3 marker answers. B0 is claimable
        at once (with reuse off it does not wait for A1) and A1 never is, so the run can end with exit 0 only
        if A1 was counted as done."""
        return self.run_off(done_at=3, wait=wait, markers=markers, a1_free_at=10 ** 9, **kw)

    def test_s17_a_cell_with_an_unreadable_marker_is_not_counted_while_it_is_held(self):
        """A held cell must be out of `done`: B0 is finished, so exit 0 would mean A1 was counted."""
        events, code, out = self.hold_run({'A_13_d1_L2': OSError('S3 down')})
        self.assertEqual(code, 76, 'A1 was counted as done while its marker could not be read')
        self.assertIn('qcache_reuse waiting on A_13_d1_L2', out)
        self.assertEqual([e[1] for e in events if e[0] == 'mark_done'], ['B_13_d0_L2'])

    def test_s17_a_held_cell_stays_out_of_done_at_every_retry(self):
        """The same with the retry every 0.01 s: the vet path, not only the between-retries strip, keeps it out."""
        with mock.patch.object(qcache_reuse, 'HOLD_RETRY_SEC', 0.01):
            events, code, out = self.hold_run({'A_13_d1_L2': OSError('S3 down')}, wait='0.5')
        self.assertEqual(code, 76, 'A1 was counted as done while its marker could not be read')
        self.assertIn('qcache_reuse waiting on A_13_d1_L2', out)

    def test_n5_a_marker_that_stays_unreadable_stops_the_worker_naming_the_cell(self):
        with mock.patch.object(qcache_reuse, 'HOLD_RETRY_SEC', 0.01), \
                mock.patch.object(qcache_reuse, 'HOLD_GIVE_UP_SEC', 0.05):
            events, code, out = self.hold_run({'A_13_d1_L2': OSError('S3 down')}, wait='30')
        self.assertEqual(code, 1)
        self.assertIn('A_13_d1_L2 is already done and its record could not be read for', out)
        self.assertNotIn('A_13_d1_L2', [e[1] for e in events if e[0] == 'mark_done'])

    def test_n5_a_marker_that_becomes_readable_in_time_is_counted_and_the_run_goes_on(self):
        class Flaky(dict):
            calls = 0           # not empty: the fake queue treats an empty `markers` as none

            def get(self, name, default=None):
                if name == 'A_13_d1_L2':
                    Flaky.calls += 1
                    if Flaky.calls <= 3:
                        return OSError('S3 down')
                return {'qcache_hit': False, 'qcache_reuse': False}
        with mock.patch.object(qcache_reuse, 'HOLD_RETRY_SEC', 0.01):
            events, code, out = self.hold_run(Flaky(x=1), wait='0.5')
        self.assertEqual(code, 0)            # the default limit (900 s) is far off: A1 counted after 3 misses, run done
        self.assertGreater(Flaky.calls, 3)
        self.assertNotIn('qcache_reuse refused', out)

    def test_the_hold_limit_is_the_tables_own_outage_limit(self):
        self.assertEqual(qcache_reuse.HOLD_GIVE_UP_SEC, pw.TRANSIENT_GIVE_UP_SEC)
        self.assertEqual(qcache_reuse.HOLD_RETRY_SEC, 10.0)

    def pq_hand_off(self, value, **flags):
        """Run the classic worker with the piece queue asked for; return what run_piece_queue was given."""
        got = {}

        def fake_run(**kw):
            got.update(kw)
            return dict(exit_code=0, tasks_done=0, subtasks_run=0, pieces_shared=0, counters={}, error='')
        self.put_row(**flags)
        with mock.patch.object(pw, 'requested', lambda env=None: True), \
                mock.patch.object(pw, 'build_queue', lambda *a, **k: (mock.MagicMock(), {})), \
                mock.patch.object(pw, 'run_piece_queue', fake_run):
            self.run_off(value=value, a1_free_at=1)
        return got

    def test_s14_the_cells_checked_at_start_are_handed_to_the_piece_queue_with_reuse_off(self):
        got = self.pq_hand_off('0', qcache_hit=False, qcache_reuse=False)
        self.assertEqual(got.get('start_done'), [self.r.A1])

    def test_s14_nothing_is_handed_over_with_reuse_on(self):
        got = self.pq_hand_off(None, qcache_hit=True)
        self.assertTrue(got, 'run_piece_queue was not reached')
        self.assertNotIn('start_done', got)


if __name__ == '__main__':
    unittest.main()
