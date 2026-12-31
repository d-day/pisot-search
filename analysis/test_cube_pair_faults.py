"""The A1B0 cube-pair cut's fault counters survive the default (proof) configuration.

  python3 -m unittest analysis.test_cube_pair_faults -v

Since ENUM_Q_VERSION = 5 the cut is on by default, so no research switch is active in proof work,
and research_counter_fields used to drop every counter there. A fault (cpc_cert_fail, cpc_ovf,
cpc_ovf_nodes or cpc_fp_unsupported above zero) means the cut switched itself off in some slice: the answers are correct and are kept,
but the run is not a clean comparison. These tests feed enum_q stderr with faults through both
worker paths, fresh and cached (a piece stopped during its survivor check reuses its saved search),
done and resumed, with the switch unset, empty and "1":

- the outcome's research_counters keep the fault counters, and a CUBE_PAIR_FAULT line is logged;
- the classic worker's split state and cell row keep them, and the row's stderr says CUBE_PAIR_FAULT;
- the piece queue's records accept them and add them up, and its row builder adds the same note;
- the answer check of test runs (check_test_run.check) reports every faulty result as a CUT FAULT
  problem, with or without a ledger row, so it never passes as a clean parity run;
  cluster/ops/evaluate.py lists faults apart from answers, leaves those cells out of the search
  size and says "not compared" where there is no ledger row; equal answers are still reported as
  equal (an unsupported platform's fallback is not a wrong answer);
- the classic worker counts every searched attempt once counting has begun (a faulty resumed
  attempt, then a clean continuation: 2 searched, 1 counted).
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
sys.path.insert(0, os.path.join(ROOT, 'cluster', 'ops'))
import evaluate  # noqa: E402
import piece_store  # noqa: E402
import q_search  # noqa: E402

CUT = 'ENUM_Q_CUBE_PAIR_A'
FAULTY = ('nodes=12 Q=0 cpc_mode=1 cpc_cuts=5 cpc_cert_fail=2 cpc_ovf=1 cpc_ovf_nodes=7 '
          'cpc_cuts_3=5 a1b0_alive_mode=1')
CLEAN = 'nodes=12 Q=0 cpc_mode=1 cpc_cuts=5 cpc_cert_fail=0 cpc_ovf=0 cpc_ovf_nodes=0 cpc_cuts_3=5'
WANT = {'cpc_cert_fail': 2, 'cpc_ovf': 1, 'cpc_ovf_nodes': 7}
NOTE = 'CPC_FP_UNSUPPORTED A1B0 cube-pair cut off, test: FLT_EVAL_METHOD=16 VERSION="13.3.0"'
UNSUPPORTED = NOTE + '\n' + ('nodes=12 Q=0 cpc_mode=1 cpc_cuts=0 cpc_cert_fail=3 cpc_ovf=0 cpc_ovf_nodes=0 '
                             'cpc_fp_unsupported=3')
WANT_UNSUPPORTED = {'cpc_cert_fail': 3, 'cpc_fp_unsupported': 3}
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
        # cpc_ovf_nodes alone is a fault too (spec change, spot-check item 7; it was not before)
        self.assertEqual(q_search.cube_pair_fault_text({'cpc_ovf_nodes': 3}), ' cpc_ovf_nodes=3')
        self.assertEqual(q_search.cube_pair_cut_faults({'cpc_ovf_nodes': 3}), {'cpc_ovf_nodes': 3})
        row = {'research_counters': {'cpc_ovf_nodes': 3}}
        self.assertIn('CUT FAULT', check_test_run.fault_problem(row))
        self.assertIsNone(check_test_run.fault_problem({'research_counters': {'cpc_ovf_nodes': 0}}))
        self.assertEqual(q_search.cube_pair_fault_text(None), '')


class FpUnsupported(unittest.TestCase):
    """cpc_fp_unsupported (the build's floating-point setup was refused) travels like the others."""

    def test_kept_and_logged_in_default_config(self):
        for env in DEFAULT_ENVS:
            with self.subTest(env=env):
                got, log = quiet(q_search.research_counter_fields, UNSUPPORTED, env)
                self.assertEqual(got.get('research_counters'), WANT_UNSUPPORTED)
                self.assertIn('CUBE_PAIR_FAULT cpc_cert_fail=3 cpc_fp_unsupported=3', log)
                self.assertEqual(log.splitlines().count(NOTE), 1)      # enum_q's line reaches the log
        # the diagnostic line itself adds no counter
        self.assertEqual(q_search.parse_research_counters(NOTE), {})
        # a certification failure for another reason has no such line and no such counter
        got, log = quiet(q_search.research_counter_fields, FAULTY, {})
        self.assertNotIn('cpc_fp_unsupported', got['research_counters'])
        self.assertNotIn('CPC_FP_UNSUPPORTED', log)

    def test_names(self):
        self.assertEqual(q_search.parse_research_counters(
            'cpc_fp_unsupported=4 xcpc_fp_unsupported=1 cpc_fp_unsupported_2=1 cpc_fp_unsupported=x'),
            {'cpc_fp_unsupported': 4})
        self.assertTrue(piece_store._COUNTER_NAME.fullmatch('cpc_fp_unsupported'))
        self.assertEqual(piece_store.sum_counters([WANT_UNSUPPORTED] * 2),
                         {'cpc_cert_fail': 6, 'cpc_fp_unsupported': 6})

    def test_row_with_the_counter_alone_is_faulty(self):
        row = {'survivors': [], 'research_counters': {'cpc_fp_unsupported': 3}}
        self.assertIn('cpc_fp_unsupported=3', check_test_run.fault_problem(row))
        self.assertEqual(q_search.cube_pair_fault_text(row['research_counters']), ' cpc_fp_unsupported=3')
        v = evaluate.judge({KEY: dict(result_row(False), research_counters={'cpc_fp_unsupported': 3})}, {})
        self.assertEqual(len(v['faults']), 1)
        self.assertIn('cpc_fp_unsupported=3', v['faults'][0])

    def test_old_output_and_rows_without_the_field(self):
        self.assertNotIn('cpc_fp_unsupported', CLEAN)
        self.assertEqual(quiet(q_search.research_counter_fields, CLEAN, {}), ({}, ''))
        self.assertIsNone(check_test_run.fault_problem({'research_counters': {'cpc_cert_fail': 0}}))
        self.assertIsNone(check_test_run.fault_problem({'survivors': []}))
        self.assertEqual(check_test_run.cube_pair_cut_faults({'research_counters': WANT}), WANT)

    def test_merge(self):
        state = {'nodes_total': 5}
        for counters in ({'cpc_cert_fail': 2}, WANT_UNSUPPORTED, None, WANT_UNSUPPORTED):
            # an old attempt, a refused one, a clean one after counting has begun, a refused one
            q_search.merge_research_counters(state, counters, {})
        self.assertEqual(state['research_counters'], {'cpc_cert_fail': 8, 'cpc_fp_unsupported': 6})
        self.assertEqual((state['research_pieces_searched'], state['research_pieces_counted']), (4, 3))
        row = q_search.research_row_fields(state)
        self.assertIn('cpc_cert_fail=8 cpc_fp_unsupported=6', check_test_run.fault_problem(row))
        self.assertEqual(row['research_uncounted_nodes'], 5)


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

    def stub(self, cursor=None, stderr=FAULTY):
        calls = []

        def fake(t, L, ceil, timeout, spec=None, mode=None, trace_k=2, name=None):
            calls.append(spec)
            return [], stderr, 12, cursor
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
        self.assertIn('CUT FAULT', check_test_run.fault_problem(row))
        self.assertEqual(check_test_run.compare_answers(row, dict(row))[0], [])   # answers are equal

    def test_resumed_fault_then_clean_continuation(self):
        state = q_search.load_or_init_split('A', 6, 1, 4)
        spec = state['queue'][0]
        start = spec[0][0]
        fake, _ = self.stub(cursor=[start, 3, 4])
        with mock.patch.object(q_search, '_run_enum_q', fake):
            out, _ = quiet(q_search.run_spec_isolated, 'A', 6, 1, 4, spec, 60)
        self.assertEqual(out['status'], 'resumed')
        kind, state = q_search.apply_spec_outcome(state, out)
        self.assertEqual(kind, 'resumed')
        nxt = state['queue'][0]
        self.assertNotEqual(nxt, spec)
        fake, _ = self.stub(stderr=CLEAN)
        with mock.patch.object(q_search, '_run_enum_q', fake):
            out2, log = quiet(q_search.run_spec_isolated, 'A', 6, 1, 4, nxt, 60)
        self.assertNotIn('research_counters', out2)
        self.assertEqual(log, '')
        q_search.apply_spec_outcome(state, out2)
        self.assertEqual((state['research_pieces_searched'], state['research_pieces_counted']), (2, 1))
        self.assertEqual(state['research_counters'], WANT)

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

    def test_answers_and_faults_are_reported_apart(self):
        clean = {'survivors': [], 'research_counters': {'cpc_cuts': 5, 'pieces_counted': 2}}
        piece_row = {'survivors': [], 'research_counters': {**WANT, 'pieces_counted': 2}}
        self.assertIsNone(check_test_run.fault_problem(clean))
        self.assertIn('cpc_cert_fail=2 cpc_ovf=1', check_test_run.fault_problem(piece_row))
        # Since round 3 of the review compare_answers compares answers only: equal survivors stay equal.
        self.assertEqual(check_test_run.compare_answers(piece_row, clean)[0], [])
        # Spec change (spot-check of PR 791, item 7): cpc_ovf_nodes alone is a fault too; it was {} before.
        self.assertEqual(check_test_run.cube_pair_cut_faults({'research_counters': {'cpc_ovf_nodes': 4}}),
                         {'cpc_ovf_nodes': 4})
        self.assertEqual(check_test_run.CUBE_PAIR_CUT_FAULTS, q_search.CUBE_PAIR_CUT_FAULTS)


KEY = ('A', 16, 1, 8)


def result_row(faulty, nodes=100):
    r = {'case': 'A', 't': 16, 'delta': 1, 'L': 8, 'survivors': [], 'Q_count': 0,
         'split': {'nodes_total': nodes}, 'elapsed': 1.0}
    if faulty:
        r['research_counters'] = {'cpc_cert_fail': 1, 'pieces_counted': 1}
    return r


class CheckTestRun(unittest.TestCase):
    """check_test_run.check: a single faulty result fails, also with no ledger row and with strict."""

    def run_dir(self, tmp, rows):
        import json
        d = os.path.join(tmp, 'n1')
        os.makedirs(d)
        with open(os.path.join(d, 'run.json'), 'w') as fh:
            json.dump({'run_id': 'r1', 'cells': [list(KEY)]}, fh)
        with open(os.path.join(d, 'results.jsonl'), 'w') as fh:
            for r in rows:
                fh.write(json.dumps(r) + '\n')
        return d

    def test_single_faulty_result_fails(self):
        for strict in (False, True):
            with self.subTest(strict=strict), tempfile.TemporaryDirectory() as tmp:
                d = self.run_dir(tmp, [result_row(True)])
                ledger = os.path.join(tmp, 'none.jsonl')
                problems, _ = check_test_run.check([d], (), ledger, strict=strict, rechecks=None)
                self.assertEqual(len(problems), 1, problems)
                self.assertIn('A16 d1 L8: CUT FAULT in the result (cpc_cert_fail=1)', problems[0])
                self.assertNotIn('differ', problems[0])

    def test_clean_result_passes_and_ledger_row_compares_answers(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            d = self.run_dir(tmp, [result_row(False)])
            ledger = os.path.join(tmp, 'ledger.jsonl')
            with open(ledger, 'w') as fh:
                fh.write(json.dumps(result_row(False)) + '\n')
            self.assertEqual(check_test_run.check([d], (), ledger, rechecks=None)[0], [])
        with tempfile.TemporaryDirectory() as tmp:            # faulty, equal answers in the ledger
            d = self.run_dir(tmp, [result_row(True)])
            ledger = os.path.join(tmp, 'ledger.jsonl')
            with open(ledger, 'w') as fh:
                fh.write(json.dumps(result_row(False)) + '\n')
            problems = check_test_run.check([d], (), ledger, rechecks=None)[0]
            self.assertEqual(len(problems), 1, problems)
            self.assertIn('CUT FAULT', problems[0])


class Evaluate(unittest.TestCase):
    def test_fault_without_a_ledger_row(self):
        v = evaluate.judge({KEY: result_row(True)}, {})
        self.assertEqual(v['problems'], [])
        self.assertEqual(len(v['faults']), 1)
        self.assertEqual((v['compared'], v['uncompared']), (0, ['A16.1.8']))
        text = evaluate.format_report('e1', [{}], {KEY: result_row(True)}, v, None)
        self.assertNotIn('ANSWERS DIFFER', text)
        self.assertNotIn('the same as the ledger', text)
        self.assertIn('answers not compared, no ledger row: A16.1.8', text)
        self.assertIn('CUT FAULTS, not a clean run (1)', text)

    def test_fault_with_equal_answers(self):
        v = evaluate.judge({KEY: result_row(True, nodes=40)}, {KEY: result_row(False, nodes=100)})
        self.assertEqual(v['problems'], [])
        self.assertEqual((len(v['faults']), v['compared'], v['counted']), (1, 1, 0))
        self.assertEqual((v['searched'], v['baseline'], v['fault_left_out']), (0, 0, ['A16.1.8']))
        text = evaluate.format_report('e1', [{}], {KEY: result_row(True)}, v, None)
        self.assertIn('answers: the same as the ledger on the 1 compared cell(s)', text)
        self.assertIn('CUT FAULTS', text)
        self.assertIn('search size: nothing to compare yet', text)

    def test_clean_cell_still_counts(self):
        v = evaluate.judge({KEY: result_row(False, nodes=40)}, {KEY: result_row(False, nodes=100)})
        self.assertEqual((v['faults'], v['counted'], v['searched'], v['baseline']), ([], 1, 40, 100))


if __name__ == '__main__':
    unittest.main()
