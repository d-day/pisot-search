"""The A1B0 cube-pair cut's fault counters survive the default (proof) configuration.

  python3 -m unittest analysis.test_cube_pair_faults -v

Since ENUM_Q_VERSION = 5 the cut is on by default, so no research switch is active in proof work,
and research_counter_fields used to drop every counter there. A fault (cpc_cert_fail or cpc_ovf
above zero) means the cut switched itself off in some slice: the answers are correct and are kept,
but the run is not a clean comparison. These tests feed enum_q stderr with faults through both
worker paths, fresh and cached (a piece stopped during its survivor check reuses its saved search),
done and resumed, with the switch unset, empty and "1":

- the outcome's research_counters keep the fault counters, and a CUBE_PAIR_FAULT line is logged;
- the classic worker's split state and cell row keep them, and the row's stderr says CUBE_PAIR_FAULT;
- the piece queue's records accept them and add them up, and its row builder adds the same note;
- analysis/check_test_run.compare_answers (the answer check of test runs and evaluate.py) reports
  a problem for a row with a fault, so it never passes as a clean parity run.
No enum_q build is needed: _run_enum_q is replaced by a stub.
"""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (os.path.join(ROOT, 'muse-resume', 'pipeline'), os.path.join(ROOT, 'cluster'),
          os.path.join(ROOT, 'analysis')):
    if p not in sys.path:
        sys.path.insert(0, p)

import check_test_run  # noqa: E402
import piece_store  # noqa: E402
import q_search  # noqa: E402

CUT = 'ENUM_Q_CUBE_PAIR_A'
FAULTY = ('nodes=12 Q=0 cpc_mode=1 cpc_cuts=5 cpc_cert_fail=2 cpc_ovf=1 cpc_ovf_nodes=7 '
          'cpc_cuts_3=5 a1b0_alive_mode=1')
CLEAN = 'nodes=12 Q=0 cpc_mode=1 cpc_cuts=5 cpc_cert_fail=0 cpc_ovf=0 cpc_ovf_nodes=0 cpc_cuts_3=5'
WANT = {'cpc_cert_fail': 2, 'cpc_ovf': 1, 'cpc_ovf_nodes': 7}
DEFAULT_ENVS = ({}, {CUT: ''}, {CUT: '1'})


def quiet(fn, *a, **kw):
    """(result, stderr text) of fn(*a, **kw)."""
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf):
        out = fn(*a, **kw)
    return out, buf.getvalue()


class Fields(unittest.TestCase):
    def test_default_config_keeps_faults(self):
        for env in DEFAULT_ENVS:
            with self.subTest(env=env):
                self.assertEqual(q_search.research_settings(env), '')
                got, log = quiet(q_search.research_counter_fields, FAULTY, env)
                self.assertEqual(got.get('research_counters'), WANT)
                self.assertIn('CUBE_PAIR_FAULT cpc_cert_fail=2 cpc_ovf=1 cpc_ovf_nodes=7', log)
                got, log = quiet(q_search.research_counter_fields, CLEAN, env)
                self.assertNotIn('research_counters', got)     # a clean ordinary run is unchanged
                self.assertEqual(log, '')
        got, _ = quiet(q_search.research_counter_fields, FAULTY, {CUT: '0'})   # research run: all
        self.assertEqual(got['research_counters']['cpc_cuts'], 5)
        self.assertEqual(got['research_counters']['cpc_cert_fail'], 2)

    def test_fault_text(self):
        self.assertEqual(q_search.cube_pair_fault_text(WANT), ' cpc_cert_fail=2 cpc_ovf=1 cpc_ovf_nodes=7')
        self.assertEqual(q_search.cube_pair_fault_text({'cpc_ovf_nodes': 3}), '')   # not a fault alone
        self.assertEqual(q_search.cube_pair_fault_text(None), '')


class WorkerPaths(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for name, val in (('CKPT_DIR', self.tmp.name),):
            patcher = mock.patch.object(q_search, name, val)
            patcher.start()
            self.addCleanup(patcher.stop)
        env = mock.patch.dict(os.environ, {k: v for k, v in os.environ.items() if not k.startswith('ENUM_Q_')},
                              clear=True)
        env.start()
        self.addCleanup(env.stop)

    def stub(self, cursor=None):
        calls = []

        def fake(t, L, ceil, timeout, spec=None, mode=None, trace_k=2, name=None):
            calls.append(spec)
            return [], FAULTY, 12, cursor
        return fake, calls

    def check_outcome(self, out, status):
        self.assertEqual(out['status'], status)
        self.assertEqual(out.get('research_counters'), WANT)

    def test_enum_only_fresh_cached_resumed(self):
        spec = [[20, 20], [1, 5], [1, None]]
        for env_val in (None, '', '1'):
            with self.subTest(switch=env_val):
                if env_val is not None:
                    os.environ[CUT] = env_val
                fake, calls = self.stub()
                with mock.patch.object(q_search, '_run_enum_q', fake):
                    out, log = quiet(q_search.run_enum_only, 'A', 6, 1, 4, spec, 60)
                    self.check_outcome(out, 'done')
                    self.assertIn('CUBE_PAIR_FAULT', log)
                    out, log = quiet(q_search.run_enum_only, 'A', 6, 1, 4, spec, 60)   # cached
                    self.check_outcome(out, 'done')
                    self.assertTrue(out.get('enum_reused'))
                    self.assertIn('CUBE_PAIR_FAULT', log)
                self.assertEqual(len(calls), 1)
                spec = [[spec[0][0] + 1] * 2, [1, 5], [1, None]]          # a new piece each round
        fake, _ = self.stub(cursor=[20, 3, 4])
        with mock.patch.object(q_search, '_run_enum_q', fake):
            out, _ = quiet(q_search.run_enum_only, 'A', 6, 1, 4, [[30, 30], [1, 5], [1, None]], 60)
        self.check_outcome(out, 'resumed')

    def test_spec_isolated_and_classic_row(self):
        state = q_search.load_or_init_split('A', 6, 1, 4)
        self.assertGreaterEqual(len(state['queue']), 2)
        spec = state['queue'][0]
        fake, calls = self.stub()
        with mock.patch.object(q_search, '_run_enum_q', fake):
            out, log = quiet(q_search.run_spec_isolated, 'A', 6, 1, 4, spec, 60)
            self.check_outcome(out, 'done')
            self.assertIn('CUBE_PAIR_FAULT', log)
            again, _ = quiet(q_search.run_spec_isolated, 'A', 6, 1, 4, spec, 60)   # cached search
            self.check_outcome(again, 'done')
        self.assertEqual(len(calls), 1)
        kind, state = q_search.apply_spec_outcome(state, out)
        self.assertEqual(kind, 'subtask_done')
        self.assertEqual(state['research_counters'], WANT)
        row = q_search.split_result(state)
        self.assertEqual({k: row['research_counters'][k] for k in WANT}, WANT)
        self.assertIn('CUBE_PAIR_FAULT cpc_cert_fail=2 cpc_ovf=1 cpc_ovf_nodes=7', row['stderr'])
        problems, _ = check_test_run.compare_answers(row, {'survivors': []})
        self.assertTrue(any('cube-pair cut fault in the test' in p for p in problems), problems)

    def test_enum_outcome_merges_into_state(self):
        state = q_search.load_or_init_split('A', 6, 1, 4)
        spec = state['queue'][0]
        fake, _ = self.stub()
        with mock.patch.object(q_search, '_run_enum_q', fake):
            out, _ = quiet(q_search.run_enum_only, 'A', 6, 1, 4, spec, 60)
        q_search.apply_enum_outcome(state, out)
        self.assertEqual(state['research_counters'], WANT)


class PieceQueueAndAnswerCheck(unittest.TestCase):
    def test_records_and_sums(self):
        self.assertTrue(all(piece_store._COUNTER_NAME.fullmatch(k) for k in WANT))
        self.assertEqual(piece_store.sum_counters([WANT, WANT]), {k: 2 * v for k, v in WANT.items()})

    def test_piece_row_builder_adds_the_note(self):
        with open(os.path.join(ROOT, 'muse-resume', 'pipeline', 'piece_worker.py'), encoding='utf-8') as fh:
            src = fh.read()
        block = src[src.index("counters = data.get('research_counters')"):]
        block = block[:block.index("row['coverage'].update(")]
        self.assertIn("q_search.cube_pair_fault_text(counters)", block)
        self.assertIn("' CUBE_PAIR_FAULT'", block)

    def test_answer_check_refuses_a_faulty_row(self):
        clean = {'survivors': [], 'research_counters': {'cpc_cuts': 5, 'pieces_counted': 2}}
        piece_row = {'survivors': [], 'research_counters': {**WANT, 'pieces_counted': 2}}
        self.assertEqual(check_test_run.compare_answers(clean, clean)[0], [])
        bad = check_test_run.compare_answers(piece_row, clean)[0]
        self.assertEqual(len(bad), 1)
        self.assertIn('cpc_cert_fail=2 cpc_ovf=1', bad[0])
        bad = check_test_run.compare_answers(clean, {'survivors': [], 'research_counters': {'cpc_ovf': 1}})[0]
        self.assertIn('cube-pair cut fault in the ledger', bad[0])
        self.assertEqual(check_test_run.cube_pair_cut_faults({'research_counters': {'cpc_ovf_nodes': 4}}), {})
        self.assertEqual(check_test_run.CUBE_PAIR_CUT_FAULTS, q_search.CUBE_PAIR_CUT_FAULTS)


if __name__ == '__main__':
    unittest.main()
