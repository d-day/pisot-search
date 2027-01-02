"""Guards for ENUM_Q_LASTLOOK_EXACT (old name ENUM_Q_LF_EXACT) default ON at ENUM_Q_VERSION 8.

  python3 -m unittest analysis.test_lastlook_exact_default -v        (needs gcc for the C test; a few seconds)

Mirrors test_cube_pair_a_default.py: the version, the recorded name and default, what proof work accepts and
refuses, and that enum_q.c agrees (unset, empty and "1" are on under either name; "0" rolls back).
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(ROOT, 'muse-resume', 'pipeline')
if PIPE not in sys.path:
    sys.path.insert(0, PIPE)

import q_search  # noqa: E402
import worker    # noqa: E402

CC = shutil.which('gcc') or shutil.which('cc')
OLD, NEW = 'ENUM_Q_LF_EXACT', 'ENUM_Q_LASTLOOK_EXACT'


class LastLookExactDefaultGuards(unittest.TestCase):
    def test_version_and_recorded_name(self):
        self.assertEqual(q_search.ENUM_Q_VERSION, 9)
        self.assertEqual(q_search.ENUM_Q_RENAMED[NEW], OLD)
        # the pipeline records and checks the old name (docs/CODENAMES.md, "Records"); the new name folds into it
        self.assertIn(OLD, q_search.RESEARCH_ENV)
        self.assertNotIn(NEW, q_search.RESEARCH_ENV)
        self.assertEqual(q_search.RESEARCH_DEFAULTS[OLD], '1')
        self.assertIn(OLD, q_search.RESEARCH_STRICT_DEFAULT)
        self.assertNotIn(OLD, q_search.RESEARCH_EXACT_ACTIVE)

    def test_proof_work_accepts_on_and_refuses_the_rest(self):
        for name in (OLD, NEW):
            for ok_val in (None, '', '1'):
                env = {} if ok_val is None else {name: ok_val}
                self.assertEqual(q_search.research_settings(env), '', (name, ok_val))
                self.assertIsNone(worker.check_research_env(False, env), (name, ok_val))
            for bad_val in ('0', '2', ' 1', '1 ', '01', '1\n', 'yes'):
                env = {name: bad_val}
                self.assertEqual(q_search.research_settings(env), f'{OLD}={bad_val}', (name, bad_val))
                msg = worker.check_research_env(False, env)
                self.assertIsNotNone(msg, (name, bad_val))
                self.assertIn(OLD, msg)
                self.assertIsNone(worker.check_research_env(True, env), (name, bad_val))   # test runs may roll back
        # the new name wins over the old one, as in enum_q.c
        self.assertEqual(q_search.research_settings({NEW: '1', OLD: '0'}), '')
        self.assertEqual(q_search.research_settings({NEW: '0', OLD: '1'}), f'{OLD}=0')

    @unittest.skipUnless(CC, 'needs gcc')
    def test_c_default_on_and_explicit_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, 'enum_q')
            subprocess.run([CC, '-O1', '-o', exe, os.path.join(PIPE, 'enum_q.c'), '-lm'], check=True)

            def run(**extra):
                env = {k: v for k, v in os.environ.items() if not k.startswith('ENUM_Q_')}
                env.update(ENUM_Q_MODE='B1', ENUM_Q_TRACE='2', **extra)
                p = subprocess.run([exe, '7', '2', '26', '2'], env=env, capture_output=True, text=True, timeout=30)
                self.assertEqual(p.returncode, 0, p.stderr[-300:])
                return p.stdout, re.sub(r' elapsed=\d+', '', p.stderr)

            default = run()
            self.assertIn(' lf_exact=1 ', default[1])
            for extra in ({OLD: '1'}, {NEW: '1'}, {OLD: ''}, {NEW: ''}):
                self.assertEqual(run(**extra), default, extra)
            off = run(**{NEW: '0'})
            self.assertNotIn('lf_exact', off[1])
            self.assertEqual(run(**{OLD: '0'}), off)
            self.assertEqual(run(**{NEW: '0', OLD: '1'}), off)     # the new name wins
            self.assertEqual(off[0], default[0])                    # same leaves printed


if __name__ == '__main__':
    unittest.main()
