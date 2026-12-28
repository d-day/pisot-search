"""Checks for the resumable survivor check (q_search.filter_lines_resumable).

A survivor check stopped between two lines and continued later must give
exactly the survivors and counts of one that ran without a break, and must
never reuse progress saved by a different search, settings or code.

Run:  python3 -m unittest analysis.test_resumable_check -v
Needs sympy and mpmath (cluster/requirements.txt). No enum_q needed: the search
step is replaced by real Q lines from the repo ledger.
"""
import json, os, shutil, sys, tempfile, unittest
from unittest import mock

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)

import q_search  # noqa: E402
import worker    # noqa: E402


def _ledger_lines(key):
    for ln in open(os.path.join(PIPE, 'q_search_results.jsonl')):
        r = json.loads(ln)
        if (r['case'], r['t'], r['delta'], r['L']) == key and r['survivors']:
            return [' '.join(str(x) for x in s['Q']) for s in r['survivors']]
    raise AssertionError(f'no survivors for {key} in the repo ledger')


SPEC_CELL = ('B', 9, 1, 3)     # 11 real survivor lines
QCACHE_CELL = ('B', 11, 0, 3)  # 8 real survivor lines of the shared A1/B0 qcache


def _strip(surv):
    """Survivor records without wall-clock fields, for comparing two runs."""
    return json.dumps([{k: v for k, v in r.items() if k != 'lll_sec'} for r in surv],
                      sort_keys=True)


class StopAfter:
    """Stands in for the worker's multiprocessing.Event: set after n checks."""
    def __init__(self, n):
        self.n = n

    def is_set(self):
        self.n -= 1
        return self.n < 0


class ResumableCheckTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lines = _ledger_lines(SPEC_CELL)
        cls.full = q_search.filter_lines(*SPEC_CELL, cls.lines)

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = (q_search.CKPT_DIR, q_search.FILTER_STOP, q_search.FILTER_SAVE_SEC)
        q_search.CKPT_DIR = self.tmp
        q_search.FILTER_SAVE_SEC = 0.0   # save after every line

    def tearDown(self):
        q_search.CKPT_DIR, q_search.FILTER_STOP, q_search.FILTER_SAVE_SEC = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _resumable(self, path, ident, stop_every=None):
        """Run to the end, stopping every `stop_every` lines; returns the result
        and how many runs it took."""
        runs = 0
        while True:
            runs += 1
            q_search.FILTER_STOP = StopAfter(stop_every) if stop_every else None
            surv, stats, done, _ = q_search.filter_lines_resumable(
                *SPEC_CELL, self.lines, path, ident)
            if done:
                return (surv, stats), runs
            self.assertLess(runs, 100)

    def assertSameResult(self, got, want):
        self.assertEqual(_strip(got[0]), _strip(want[0]))
        self.assertEqual(got[1], want[1])

    def test_unbroken_matches_filter_lines(self):
        got, runs = self._resumable(os.path.join(self.tmp, 'p.jsonl'), {'x': 1})
        self.assertEqual(runs, 1)
        self.assertSameResult(got, self.full)
        self.assertTrue(self.full[0], 'test lines should include survivors')

    def test_stopped_and_resumed_matches_unbroken(self):
        for every in (1, 2, 5):
            path = os.path.join(self.tmp, f'p{every}.jsonl')
            got, runs = self._resumable(path, {'x': 1}, stop_every=every)
            self.assertGreater(runs, 1)
            self.assertSameResult(got, self.full)

    def test_stop_before_first_line_checks_nothing(self):
        path = os.path.join(self.tmp, 'p.jsonl')
        q_search.FILTER_STOP = StopAfter(0)
        surv, stats, done, start = q_search.filter_lines_resumable(
            *SPEC_CELL, self.lines, path, {'x': 1})
        self.assertFalse(done)
        self.assertEqual((surv, start, sum(stats.values())), ([], 0, 0))

    def test_torn_last_line_is_ignored(self):
        path = os.path.join(self.tmp, 'p.jsonl')
        q_search.FILTER_STOP = StopAfter(4)
        q_search.filter_lines_resumable(*SPEC_CELL, self.lines, path, {'x': 1})
        with open(path, 'a') as f:
            f.write('{"i": 9, "stats": {"exact_che')   # crash mid-write
        got, _ = self._resumable(path, {'x': 1})
        self.assertSameResult(got, self.full)

    def test_progress_from_other_settings_or_lines_is_not_reused(self):
        path = os.path.join(self.tmp, 'p.jsonl')
        q_search.FILTER_STOP = StopAfter(5)
        q_search.filter_lines_resumable(*SPEC_CELL, self.lines, path, {'x': 1})
        # Plant a fake survivor in the saved progress.
        with open(path) as f:
            raw = f.read().splitlines()
        rec = json.loads(raw[-1])
        rec['surv'].append({'Q': [0], 'fake': True})
        raw[-1] = json.dumps(rec)
        with open(path, 'w') as f:
            f.write('\n'.join(raw) + '\n')
        # Other settings: starts over, so the fake survivor is gone.
        q_search.FILTER_STOP = None
        surv, stats, done, start = q_search.filter_lines_resumable(
            *SPEC_CELL, self.lines, path, {'x': 2})
        self.assertEqual(start, 0)
        self.assertSameResult((surv, stats), self.full)
        # Same settings but different Q lines: starts over too.
        q_search.FILTER_STOP = StopAfter(3)
        q_search.filter_lines_resumable(*SPEC_CELL, self.lines, path, {'x': 1})
        _, _, _, start = q_search.filter_lines_resumable(
            *SPEC_CELL, self.lines[:-1], path, {'x': 1})
        self.assertEqual(start, 0)

    def _run_piece(self, calls, stop_every=None):
        """One piece through run_spec_isolated + apply_spec_outcome until it is
        merged, with the search step replaced by the ledger lines."""
        def fake_enum(t, L, ceil, timeout, spec=None, mode=None, trace_k=2):
            calls.append(spec)
            return list(self.lines), 'nodes_total=1234', 1234, None
        real = q_search._run_enum_q
        q_search._run_enum_q = fake_enum
        try:
            st = q_search.load_or_init_split(*SPEC_CELL)
            spec = st['queue'][0]
            n_queue = len(st['queue'])
            statuses = []
            while True:
                q_search.FILTER_STOP = StopAfter(stop_every) if stop_every else None
                out = q_search.run_spec_isolated(*SPEC_CELL, spec, 120)
                status, st = q_search.apply_spec_outcome(st, out)
                statuses.append(status)
                if status != 'paused':
                    break
                self.assertIn(spec, st['queue'])
                self.assertEqual(len(st['queue']), n_queue)
            self.assertNotIn(spec, st['queue'])
            return st, statuses, spec
        finally:
            q_search._run_enum_q = real

    def test_piece_stopped_mid_check_resumes_without_searching_again(self):
        calls = []
        st_a, statuses_a, spec = self._run_piece(calls, stop_every=3)
        self.assertEqual(len(calls), 1, 'the search ran again after a stop')
        self.assertIn('paused', statuses_a)
        pdir = q_search._parts_dir(*SPEC_CELL)
        tag = q_search._spec_tag(spec)
        self.assertEqual(sorted(os.listdir(pdir)), [tag + '.txt'],
                         'saved search/progress left behind after the merge')
        surv_a = q_search._load_all_survivors(st_a)
        # The same piece without a break, in a fresh checkpoint dir.
        q_search.CKPT_DIR = os.path.join(self.tmp, 'fresh')
        st_b, statuses_b, _ = self._run_piece([], stop_every=None)
        self.assertNotIn('paused', statuses_b)
        self.assertEqual(_strip(surv_a), _strip(q_search._load_all_survivors(st_b)))
        for k in ('Q_count', 'nodes_total', 'subtasks_done', 'surv_count', 'stats',
                  'dead_pisots', 'valid_pisots', 'pending_lll'):
            self.assertEqual(st_a.get(k), st_b.get(k), k)

    def test_research_counters_survive_a_stop_and_need_a_switch(self):
        """Read from the saved search after a stop, and present only with a research switch on."""
        text = 'nodes_total=9 cube_pair_mode=2 cube_pair_cuts=5 cube_pair_4=5 tail_nodes=7 leaf_cert_calls=1'
        real = q_search._run_enum_q
        want = {'cube_pair_mode': 2, 'cube_pair_cuts': 5, 'cube_pair_4': 5, 'tail_nodes': 7, 'leaf_cert_calls': 1}
        try:
            for switch in ('2', ''):
                q_search.CKPT_DIR = os.path.join(self.tmp, 'on' + switch)
                calls = []
                q_search._run_enum_q = lambda *a, **k: (calls.append(1), (list(self.lines), text, 9, None))[1]
                with mock.patch.dict(os.environ, {'ENUM_Q_CUBE_PAIR': switch, 'ENUM_Q_TP_FAST': ''}):
                    spec = q_search.load_or_init_split(*SPEC_CELL)['queue'][0]
                    q_search.FILTER_STOP = StopAfter(3)
                    self.assertEqual(q_search.run_spec_isolated(*SPEC_CELL, spec, 120)['status'], 'paused')
                    q_search.FILTER_STOP = None
                    out = q_search.run_spec_isolated(*SPEC_CELL, spec, 120)
                    only = q_search.run_enum_only(*SPEC_CELL, spec, 120)
                self.assertEqual(len(calls), 1)
                for res in (out, only):
                    self.assertEqual((res['status'], res['enum_reused']), ('done', True))
                    self.assertEqual(res['cube_pair'], {'mode': 2, 'cuts': 5})
                    self.assertEqual(res.get('research_counters'), want if switch else None)
        finally:
            q_search._run_enum_q = real

    def test_saved_search_from_other_settings_is_not_reused(self):
        calls = []
        real_settings = q_search._check_settings
        q_search._check_settings = lambda trace_k: dict(real_settings(trace_k), code='old')
        try:
            # Stopped before its first line: search saved, nothing checked.
            q_search.FILTER_STOP = StopAfter(0)
            real = q_search._run_enum_q
            q_search._run_enum_q = lambda *a, **k: (calls.append(1), (list(self.lines), '', 1, None))[1]
            try:
                st = q_search.load_or_init_split(*SPEC_CELL)
                out = q_search.run_spec_isolated(*SPEC_CELL, st['queue'][0], 120)
            finally:
                q_search._run_enum_q = real
            self.assertEqual(out['status'], 'paused')
        finally:
            q_search._check_settings = real_settings
        # New code: the saved search must not be used.
        self.assertEqual(len(calls), 1)
        self._run_piece(calls)
        self.assertEqual(len(calls), 2)


class ResumableQcacheTest(unittest.TestCase):
    """The B0 step that checks a whole cell from the A1 qcache in one go."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = (q_search.CKPT_DIR, q_search.FILTER_STOP, q_search.FILTER_SAVE_SEC)
        q_search.FILTER_SAVE_SEC = 0.0
        self.lines = _ledger_lines(QCACHE_CELL)

    def tearDown(self):
        q_search.CKPT_DIR, q_search.FILTER_STOP, q_search.FILTER_SAVE_SEC = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, name, stop_every):
        q_search.CKPT_DIR = os.path.join(self.tmp, name)
        os.makedirs(q_search.CKPT_DIR)
        case, t, delta, L = QCACHE_CELL
        ceil = q_search.ceiling(case, t, delta, L)
        with open(q_search._qcache_path(t, L, ceil, mode='A1B0'), 'w') as f:
            f.write('\n'.join(self.lines) + '\n')
        statuses = []
        while True:
            q_search.FILTER_STOP = StopAfter(stop_every) if stop_every else None
            status, st = q_search.process_one_subtask(*QCACHE_CELL)
            statuses.append(status)
            if status != 'paused':
                break
            self.assertFalse(q_search.load_or_init_split(*QCACHE_CELL).get('cache_checked'))
            self.assertLess(len(statuses), 100)
        self.assertEqual(status, 'cache_complete')
        self.assertFalse(os.path.exists(os.path.join(q_search._parts_dir(*QCACHE_CELL),
                                                     'qcache.filter.jsonl')))
        return st, statuses

    def test_qcache_check_stopped_and_resumed_matches_unbroken(self):
        st_a, statuses_a = self._run('a', 2)
        st_b, statuses_b = self._run('b', None)
        self.assertIn('paused', statuses_a)
        self.assertEqual(statuses_b, ['cache_complete'])
        self.assertEqual(_strip(q_search._load_all_survivors(st_a)),
                         _strip(q_search._load_all_survivors(st_b)))
        for k in ('Q_count', 'surv_count', 'stats', 'complete', 'qcache_hit'):
            self.assertEqual(st_a.get(k), st_b.get(k), k)


class PoolInitTest(unittest.TestCase):
    def test_pool_init_hands_over_the_stop_flag(self):
        old = (q_search.CKPT_DIR, q_search.FILTER_STOP)
        try:
            flag = object()
            worker._pool_init(q_search.CKPT_DIR, flag)
            self.assertIs(q_search.FILTER_STOP, flag)
            worker._pool_init(q_search.CKPT_DIR)
            self.assertIsNone(q_search.FILTER_STOP)
        finally:
            q_search.CKPT_DIR, q_search.FILTER_STOP = old


if __name__ == '__main__':
    unittest.main()
