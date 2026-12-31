"""PISOT_QCACHE_REUSE=0: no reader uses the shared A1B0 Q-cache in place of enumerating.

python3 -m unittest analysis.test_qcache_reuse_off      (needs sympy and mpmath: run it in WSL)

Review item 17 (docs/reviews/A17_clean_run_astra.md): B0 may skip its own tree by filtering the shared A1B0
Q-cache, and that cache can be incomplete. With the switch off (any value but unset, empty or 1) every
reader below must enumerate instead. Nothing here runs enum_q: the search steps are mocked and the cache
files are tiny made-up ones. One test per reader, plus saved state, result rows and the unset default:

  q_search._get_Q_lines        process_one_subtask (A1 and B0)       load_or_init_split (saved hits)
  worker.py: dispatch, _b0_cache_ready, _b0_waits                    piece_worker.py: fast path, _b0_waits_pq
  cluster/audit_cell.read_local_q                                    result rows carry qcache_reuse: false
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

    def test_get_Q_lines_still_reads_a_cell_own_cache_with_reuse_off(self):
        path = q_search._qcache_path(11, 3, q_search.ceiling(*A1), mode='B0')
        q_search._atomic_write(path, '8 8 8\n')
        with env('0'):
            got, calls, _ = self.get_lines('B0')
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
        import importlib.util
        import concurrent.futures as cf
        r = self.r
        for value in (None, '0'):
            with self.subTest(value=value), env(value):
                r.path.unlink(missing_ok=True)
                r.caps(1, [])
                cache = r.base / 'qcache'
                cache.write_text('')
                state = lambda complete: dict(case='B', t=13, delta=0, L=2, queue=[] if complete else [[1], [2], [3]],
                                              complete=complete, subtasks_done=0, splits=0, Q_count=0, survivors=[])
                q = mock.MagicMock()
                q.ENUM_Q, q.ENUM_Q_VERSION = str(r.base / 'missing'), 1
                q.degree_d.return_value = 29
                q.ceiling.side_effect = lambda *a, **kw: int(a[:4] == r.B0)
                q._qcache_path.return_value = str(cache)
                q.load_or_init_split.side_effect = lambda *a, **kw: state(False)
                q.split_result.side_effect = lambda st, **kw: dict(
                    case='B', t=13, delta=0, L=2, survivors=[], Q_count=0, stderr='')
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
                with mock.patch.object(sys, 'argv', args), mock.patch.dict(
                        os.environ, PISOT_EXCLUSIONS=str(r.cfg), PISOT_SHADOW_LEDGER='0'), \
                        mock.patch.object(cf, 'ProcessPoolExecutor', cf.ThreadPoolExecutor):
                    worker.main()
                self.assertEqual((len(filtered), len(plain) > 0), (1, False) if value is None else (0, True))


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


if __name__ == '__main__':
    unittest.main()
