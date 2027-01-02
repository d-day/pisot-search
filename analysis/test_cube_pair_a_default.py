"""Guards for ENUM_Q_CUBE_PAIR_A=1 default, ENUM_Q_VERSION=5, and proof-path hardening."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(ROOT, 'muse-resume', 'pipeline')
if PIPE not in sys.path:
    sys.path.insert(0, PIPE)

import q_search  # noqa: E402
import worker    # noqa: E402

CC = shutil.which('gcc') or shutil.which('cc')


class CubePairADefaultGuards(unittest.TestCase):
    def test_version_and_defaults(self):
        self.assertEqual(q_search.ENUM_Q_VERSION, 9)
        self.assertEqual(q_search.RESEARCH_DEFAULTS['ENUM_Q_CUBE_PAIR_A'], '1')
        self.assertIn('ENUM_Q_CUBE_PAIR_A', q_search.RESEARCH_STRICT_DEFAULT)
        self.assertNotIn('ENUM_Q_CUBE_PAIR_A', q_search.RESEARCH_EXACT_ACTIVE)

    def test_strict_raw_proof_refusal(self):
        for ok_val in (None, '', '1'):
            env = {} if ok_val is None else {'ENUM_Q_CUBE_PAIR_A': ok_val}
            self.assertEqual(q_search.research_settings(env), '', repr(ok_val))
            self.assertIsNone(worker.check_research_env(False, env), repr(ok_val))
        for bad_val in ('0', '2', ' 1', '1 ', ' 1 ', '01', '1\n', 'yes'):
            env = {'ENUM_Q_CUBE_PAIR_A': bad_val}
            self.assertEqual(q_search.research_settings(env), f'ENUM_Q_CUBE_PAIR_A={bad_val}', repr(bad_val))
            msg = worker.check_research_env(False, env)
            self.assertIsNotNone(msg, repr(bad_val))
            self.assertIn('ENUM_Q_CUBE_PAIR_A', msg)
            self.assertIsNone(worker.check_research_env(True, env), repr(bad_val))

    def test_probe_and_sampler_refused_on_proof(self):
        self.assertIsNotNone(worker.check_research_env(False, {'ENUM_Q_CUBE_PAIR_PROBE_A': '1'}))
        self.assertIsNotNone(worker.check_research_env(False, {'ENUM_Q_SAMPLE_PATHS': '100'}))
        self.assertIsNone(worker.check_research_env(False, {'ENUM_Q_SAMPLE_PATHS': ''}))
        self.assertIsNone(worker.check_research_env(True, {'ENUM_Q_SAMPLE_PATHS': '100'}))

    def test_inherited_resume_cursor_cleared(self):
        seen = {}

        def fake_child(args, env, timeout, name):
            seen['env'] = dict(env)
            return subprocess.CompletedProcess(args, 0, stdout='', stderr='nodes_total=0\n')

        with mock.patch.dict(os.environ, {'ENUM_Q_RESUME': '1,2,3'}, clear=False), \
                mock.patch.object(q_search, '_run_child', side_effect=fake_child):
            q_search._run_enum_q(13, 4, Fraction(89, 2), 30, mode='A1B0', trace_k=2)
        self.assertNotIn('ENUM_Q_RESUME', seen['env'])

    @unittest.skipUnless(CC, 'needs gcc')
    def test_c_default_matches_explicit_1_and_0_rolls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, 'enum_q')
            subprocess.run([CC, '-O3', '-fno-math-errno', '-o', exe,
                            os.path.join(PIPE, 'enum_q.c'), '-lm'], check=True)
            base_args = [exe, '13', '5', '43', '2', '102', '102', '908', '908', '4640', '4640',
                         '15073', '15073', '32590', '32590', '47790', '47790', '47625', '47625']

            def run(val):
                env = {k: v for k, v in os.environ.items() if not k.startswith('ENUM_Q_')}
                env.update(ENUM_Q_MODE='A1B0', ENUM_Q_TRACE='2')
                if val is not None:
                    env['ENUM_Q_CUBE_PAIR_A'] = val
                p = subprocess.run(base_args, env=env, capture_output=True, text=True, timeout=60)
                self.assertEqual(p.returncode, 0, p.stderr)
                return p.stdout, p.stderr

            out_def, err_def = run(None)
            out_one, err_one = run('1')
            out_zero, err_zero = run('0')
            self.assertEqual(out_def, out_one)
            self.assertEqual(out_def, out_zero)
            self.assertIn('cpc_mode=1', err_def)
            self.assertIn('cpc_mode=1', err_one)
            self.assertNotIn('cpc_mode=1', err_zero)


if __name__ == '__main__':
    unittest.main()
