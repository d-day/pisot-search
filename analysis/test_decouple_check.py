"""Checks for decoupled search and parallel survivor checking (Flowline 2/4).

Run: python3 -m unittest analysis.test_decouple_check -v
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
CC = shutil.which('gcc') or shutil.which('cc')

try:
    import q_search as q
    import worker
except ImportError as e:   # sympy / mpmath missing
    raise unittest.SkipTest(str(e))


class DecoupleUnitTest(unittest.TestCase):
    def test_settings_defaults_and_bounds(self):
        self.assertFalse(worker.decouple_check_enabled({}))
        self.assertFalse(worker.decouple_check_enabled({'PISOT_DECOUPLE_CHECK': '0'}))
        self.assertTrue(worker.decouple_check_enabled({'PISOT_DECOUPLE_CHECK': '1'}))
        for raw, want in (('', 256), ('1', 1), ('512', 512), ('100000', 100000),
                          ('0', 256), ('100001', 256), ('-5', 256), ('abc', 256)):
            with mock.patch('builtins.print'):
                self.assertEqual(worker.check_chunk_lines({'PISOT_CHECK_CHUNK_LINES': raw}),
                                 want, raw)

    def test_enum_and_chunk_outcomes_preserve_completion_invariant(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_ckpt = q.CKPT_DIR
            q.CKPT_DIR = tmp
            try:
                spec = [[5, 5], [1, 20], [1, None]]
                state = {
                    'case': 'B', 't': 10, 'delta': 1, 'L': 4,
                    'enum_version': q.ENUM_Q_VERSION, 'trace_k': 2, 'mode': 'B1',
                    'queue': [spec], 'subtasks_done': 0, 'splits': 0, 'timeouts': 0,
                    'Q_count': 0, 'nodes_total': 0, 'survivors': [], 'surv_count': 0,
                    'dead_pisots': 0, 'valid_pisots': 0, 'pending_lll': 0,
                    'stats': {'prefilter_rejected': 0, 'mod2_rejected': 0, 'exact_checked': 0},
                    'elapsed': 0.0, 'complete': False, 'pending_atomic': [],
                }
                # 1. Resumed search publishes children immediately AND queues 3 check chunks.
                out_res = {'status': 'resumed', 'spec': spec, 'tag': 't1', 'Q_count': 10,
                           'nodes': 100, 'elapsed': 1.5, 'resume_cursor': [5, 3, 2]}
                st_res, state = q.apply_enum_outcome(
                    state, out_res, chunk_lines=4, fanout=4)
                self.assertEqual(st_res, 'resumed')
                self.assertFalse(state['complete'])
                self.assertGreater(len(state['queue']), 0)
                self.assertGreater(out_res.get('fanout_splits', 0), 0)
                self.assertEqual(state['pending_checks'], [
                    {'tag': 't1', 'start': 0, 'end': 4},
                    {'tag': 't1', 'start': 4, 'end': 8},
                    {'tag': 't1', 'start': 8, 'end': 10},
                ])
                # Clear remaining search specs to test completion gating on pending_checks.
                state['queue'] = []
                # 2. Paused chunk stays pending and does not complete the cell.
                ch0, ch1, ch2 = list(state['pending_checks'])
                st_p, state = q.apply_check_chunk_outcome(
                    state, ch0, {'status': 'paused', 'elapsed': 0.2})
                self.assertEqual(st_p, 'paused')
                self.assertFalse(state['complete'])
                self.assertEqual(len(state['pending_checks']), 3)
                # 3. Complete chunks out of order; only the final chunk marks complete.
                for ch, n_q, last in ((ch2, 2, False), (ch0, 4, False), (ch1, 4, True)):
                    st_c, state = q.apply_check_chunk_outcome(
                        state, ch,
                        {'status': 'done', 'Q_count': n_q, 'survivors': [],
                         'stats': {'prefilter_rejected': n_q, 'mod2_rejected': 0, 'exact_checked': 0},
                         'elapsed': 0.1})
                    self.assertEqual(st_c, 'complete' if last else 'chunk_done')
                    self.assertEqual(state['complete'], last)
                self.assertEqual(state['Q_count'], 10)
                self.assertEqual(state['stats']['prefilter_rejected'], 10)
            finally:
                q.CKPT_DIR = old_ckpt


@unittest.skipUnless(CC and hasattr(signal, 'SIGUSR2') and os.path.isdir('/proc'),
                     'needs a C compiler, SIGUSR2 and /proc')
class DecoupleParityTest(unittest.TestCase):
    def test_decoupled_matches_monolithic_on_b10_d1_l4(self):
        with tempfile.TemporaryDirectory() as tmp:
            pipe = os.path.join(tmp, 'repo', 'muse-resume', 'pipeline')
            os.makedirs(pipe)
            for name in os.listdir(PIPE):
                if name.endswith(('.py', '.json', '.c')):
                    shutil.copy(os.path.join(PIPE, name), pipe)
            subprocess.run([CC, '-O2', '-o', os.path.join(pipe, 'enum_q'),
                            os.path.join(pipe, 'enum_q.c'), '-lm'], check=True)
            skip = [[c, 10, d, L] for c in 'AB' for d in (0, 1) for L in range(2, 61)
                    if (c, d, L) != ('B', 1, 4)]
            excl = os.path.join(tmp, 'exclusions.json')
            with open(excl, 'w') as f:
                json.dump({'version': 1, 'trace_k': 2, 'exclude': skip}, f)

            def _run(name, extra_env):
                d = os.path.join(tmp, name)
                os.makedirs(d)
                env = dict(os.environ, PISOT_RECERTIFY='0', PISOT_EXCLUSIONS=excl,
                           PISOT_SHADOW_LEDGER_PATH=os.path.join(d, 'shadow.jsonl'),
                           **extra_env)
                p = subprocess.run(
                    [sys.executable, 'worker.py', '--t-min', '10', '--t-max', '10',
                     '--caps-mode', 'certified', '--workers', '8',
                     '--ckpt-dir', os.path.join(d, 'ck'),
                     '--results-file', os.path.join(d, 'r.jsonl')],
                    env=env, cwd=pipe, capture_output=True, text=True, timeout=1200)
                self.assertEqual(p.returncode, 0, (p.stdout + p.stderr)[-2000:])
                with open(os.path.join(d, 'r.jsonl')) as f:
                    rows = [json.loads(x) for x in f]
                with open(os.path.join(d, 'shadow.jsonl')) as f:
                    ev = [json.loads(x) for x in f]
                res = {(r['case'], r['t'], r['delta'], r['L']):
                       (r['Q_count'], r['stats'],
                        sorted(json.dumps(s['Q']) for s in r['survivors']))
                       for r in rows}
                return res, ev

            base, _ = _run('mono', {})
            dec, ev = _run('decoupled', {
                'PISOT_DECOUPLE_CHECK': '1',
                'PISOT_CHECK_CHUNK_LINES': '4',
                'PISOT_SHARE_LONG_SEC': '0.3',
            })
            self.assertGreater(sum(v[0] for v in base.values()), 0)
            self.assertEqual(dec, base)
            end = [e for e in ev if e['event'] == 'run_end'][-1]
            self.assertTrue(end.get('decouple_check'))
            self.assertGreater(end.get('check_chunks_done', 0), 0)
            self.assertGreater(end.get('early_children_published', 0), 0)


if __name__ == '__main__':
    unittest.main()
