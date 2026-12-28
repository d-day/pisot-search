"""Research counters on the classic worker path (a cell run from its own split state).

The piece queue kept enum_q's research counters per piece; the classic worker dropped them,
so a research run there (cp-probe-1, 2026-12-28) computed its counts and lost them.
These checks run a whole cell through the same merge the classic worker uses and look at
the cell's row: the counters must be there with a research switch on, and the state,
checkpoint and row must stay exactly as before with none on.

Run:  python3 -m unittest analysis.test_classic_research_counters -v
Needs sympy and mpmath (cluster/requirements.txt). No enum_q needed: the search step is
replaced by real Q lines from the repo ledger and a fixed enum_q summary line.
"""
import json, os, shutil, sys, tempfile, unittest
from unittest import mock

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
sys.path.insert(0, os.path.join(REPO, 'cluster'))

import q_search  # noqa: E402
import piece_store  # noqa: E402

CELL = ('B', 9, 1, 3)
TEXT = ('nodes_total=9 cp_probe_mode=1 cp_probe_m2=52 cp_probe_hits0=4 cp_probe_hits0_2=4 '
        'cp_probe_shadow0=6 tail_nodes=7')
OFF = {'ENUM_Q_CUBE_PAIR': '', 'ENUM_Q_CUBE_PAIR_PROBE': '', 'ENUM_Q_TP_FAST': ''}
PROBE = dict(OFF, ENUM_Q_CUBE_PAIR_PROBE='1')
RESEARCH_KEYS = ('research_counters', 'research_pieces_counted', 'research_pieces_searched',
                 'research_uncounted_nodes')


def _ledger_lines(key):
    for ln in open(os.path.join(PIPE, 'q_search_results.jsonl')):
        r = json.loads(ln)
        if (r['case'], r['t'], r['delta'], r['L']) == key and r['survivors']:
            return [' '.join(str(x) for x in s['Q']) for s in r['survivors']]
    raise AssertionError(f'no survivors for {key} in the repo ledger')


class ClassicResearchCounters(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lines = _ledger_lines(CELL)

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = (q_search.CKPT_DIR, q_search._run_enum_q)
        q_search._run_enum_q = lambda *a, **k: (list(self.lines), TEXT, 9, None)

    def tearDown(self):
        q_search.CKPT_DIR, q_search._run_enum_q = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _cell(self, name, env, enum_only=False):
        """Run every spec of the cell as the classic worker does; (final state, row, attempts)."""
        q_search.CKPT_DIR = os.path.join(self.tmp, name)
        os.makedirs(q_search.CKPT_DIR)
        with mock.patch.dict(os.environ, env):
            st = q_search.load_or_init_split(*CELL)
            n = 0
            while st['queue']:
                spec = st['queue'][0]
                if enum_only:
                    _, st = q_search.apply_enum_outcome(st, q_search.run_enum_only(*CELL, spec, 120))
                else:
                    _, st = q_search.apply_spec_outcome(st, q_search.run_spec_isolated(*CELL, spec, 120))
                n += 1
                self.assertLess(n, 1000)
            saved = q_search.load_or_init_split(*CELL)
            return st, saved, q_search.split_result(st), n

    def test_row_carries_the_sums_with_the_probe_on(self):
        for enum_only in (False, True):
            with self.subTest(enum_only=enum_only):
                st, saved, row, n = self._cell(f'on{enum_only}', PROBE, enum_only)
                if enum_only:
                    self.assertTrue(n >= 1)
                want = {'cp_probe_mode': 1, 'cp_probe_m2': 52,           # settings: the largest
                        'cp_probe_hits0': 4 * n, 'cp_probe_hits0_2': 4 * n,
                        'cp_probe_shadow0': 6 * n, 'tail_nodes': 7 * n,  # counts: the sum
                        'pieces_counted': n, 'pieces_searched': n}
                self.assertEqual(row['research_counters'], want)
                # Names in the piece queue's reading order, then its two piece counts.
                names = list(piece_store.sum_counters([{k: v for k, v in want.items()
                                                        if not k.startswith('pieces_')}]))
                self.assertEqual(list(row['research_counters']),
                                 names + ['pieces_counted', 'pieces_searched'])
                self.assertNotIn('research_uncounted_nodes', row)
                self.assertTrue(row['stderr'].endswith(' research: ' + ' '.join(
                    f'{k}={v}' for k, v in row['research_counters'].items())), row['stderr'])
                self.assertEqual(row['split']['nodes_total'], 9 * n)
                # The checkpoint holds the sums too, so a stopped run's counts can be read.
                self.assertEqual(saved['research_counters'], st['research_counters'])

    def test_nothing_changes_with_no_switch_on(self):
        st, saved, row, _ = self._cell('off', OFF)
        for k in RESEARCH_KEYS:
            self.assertNotIn(k, st)
            self.assertNotIn(k, saved)
            self.assertNotIn(k, row)
        self.assertNotIn('research', row['stderr'])

    def test_a_run_resumed_from_uncounted_progress_says_so(self):
        st = {'nodes_total': 500}
        with mock.patch.dict(os.environ, PROBE):
            q_search.merge_research_counters(st, {'cp_probe_shadow0': 3})
            q_search.merge_research_counters(st, None)       # an attempt that printed none
        self.assertEqual(q_search.research_row_fields(st), {
            'research_counters': {'cp_probe_shadow0': 3, 'pieces_counted': 1, 'pieces_searched': 2},
            'research_uncounted_nodes': 500})

    def test_the_maximum_counters_match_the_piece_queue(self):
        self.assertEqual(set(q_search.RESEARCH_MAX_COUNTERS), set(piece_store.COUNTER_MAX_KEYS))


if __name__ == '__main__':
    unittest.main()
