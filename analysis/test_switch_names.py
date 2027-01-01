"""Codename switch names (docs/CODENAMES.md): each renamed enum_q switch works under its new and old name.

  python3 -m unittest analysis.test_switch_names -v        (needs gcc; a few seconds)

- enum_q.c: a non-default value under the new name gives the same output as under the old name, the new
  name wins when both are set, and neither name set gives the default tree.
- pipeline: q_search's research record and worker's proof-work refusal see a switch set under its new name.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'muse-resume', 'pipeline', 'enum_q.c')
CC = shutil.which('gcc')
sys.path.insert(0, os.path.join(ROOT, 'muse-resume', 'pipeline'))
sys.path.insert(0, os.path.join(ROOT, 'cluster', 'ops'))

# (old, new, non-default value, mode, args): each value changes the tree on that cell.
CASES = (
    ('ENUM_Q_VB', 'ENUM_Q_ELBOWROOM', '0', 'A0', '7 3 23 2'),
    ('ENUM_Q_LAT', 'ENUM_Q_ELBOWROOM_LAT', '0', 'B1', '7 2 26 2'),
    ('ENUM_Q_TP_MIN_W', 'ENUM_Q_ELBOWROOM_TAIL_MIN_W', '1000', 'B1', '7 2 26 2'),
    ('ENUM_Q_LEAF_FACTORED', 'ENUM_Q_LASTLOOK_FACTORED', '0', 'B1', '7 2 26 2'),
    ('ENUM_Q_LF_EXACT', 'ENUM_Q_LASTLOOK_EXACT', '0', 'B1', '7 2 26 2'),   # default on since v8: "0" rolls back
    ('ENUM_Q_ASTRA', 'ENUM_Q_WEIGHIN', '1', 'A0', '7 3 23 2'),
    ('ENUM_Q_EP_CUT', 'ENUM_Q_BOOKENDS_EP_CUT', '0', 'B1', '7 2 26 2'),
    ('ENUM_Q_ENDPOINT_DUAL', 'ENUM_Q_BOOKENDS_DUAL', '0', 'B1', '7 2 26 2'),
    ('ENUM_Q_A1B0_ALIVE', 'ENUM_Q_TWINPAIR_ALIVE', '0', 'A1B0', '8 3 27 2'),
    ('ENUM_Q_TZ_EXACT', 'ENUM_Q_ELBOWROOM_TZ_EXACT', '1', 'A0', '7 3 23 2'),
)


@unittest.skipUnless(CC, 'gcc not found')
class EnumQNames(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.exe = os.path.join(cls.tmp.name, 'enum_q')
        r = subprocess.run([CC, '-O1', '-o', cls.exe, SRC, '-lm'], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[-2000:]

    def run_q(self, mode, args, **env):
        full = {k: v for k, v in os.environ.items() if not k.startswith('ENUM_Q_')}
        full.update(env, ENUM_Q_MODE=mode)
        r = subprocess.run([self.exe, *args.split()], capture_output=True, text=True, env=full, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr[-300:])
        return r.stdout, re.sub(r' elapsed=\d+', '', r.stderr)

    def test_new_and_old_names_agree(self):
        for old, new, val, mode, args in CASES:
            ref = self.run_q(mode, args)
            by_old = self.run_q(mode, args, **{old: val})
            self.assertNotEqual(by_old[1], ref[1], (old, 'the value must change the tree on this cell'))
            self.assertEqual(self.run_q(mode, args, **{new: val}), by_old, new)
            # the new name wins over the old one
            other = '1' if val == '0' else '0'
            self.assertEqual(self.run_q(mode, args, **{new: val, old: other}), by_old, new)

class PipelineNames(unittest.TestCase):
    def test_job_py_knows_every_new_name(self):
        import job
        with open(SRC) as fh:
            src = fh.read()
        pairs = set(re.findall(r'eq_getenv\("(ENUM_Q_\w+)", "(ENUM_Q_\w+)"\)', src))
        self.assertEqual(len(pairs), 20)
        self.assertEqual({(n, o) for o, n in job.ENUM_Q_OLD_NAMES.items()}, pairs)

    def test_research_record_and_refusal_see_new_names(self):
        try:
            import q_search
            import worker
        except ImportError as e:                # q_search needs mpmath and sympy; CI has them
            self.skipTest(str(e))
        self.assertEqual({(n, o) for n, o in q_search.ENUM_Q_RENAMED.items()},
                         {(n, o) for o, n in __import__('job').ENUM_Q_OLD_NAMES.items()})
        for old, new, val in (('ENUM_Q_TZ_EXACT', 'ENUM_Q_ELBOWROOM_TZ_EXACT', '1'),
                              ('ENUM_Q_LF_EXACT', 'ENUM_Q_LASTLOOK_EXACT', '0'),
                              ('ENUM_Q_A1B0_ALIVE', 'ENUM_Q_TWINPAIR_ALIVE', '0'),
                              ('ENUM_Q_TP_FAST', 'ENUM_Q_ELBOWROOM_TAIL_FAST', '0'),
                              ('ENUM_Q_LAT_U', 'ENUM_Q_ELBOWROOM_LAT_U', '3')):
            self.assertEqual(q_search.research_settings({new: val}), f'{old}={val}')
            self.assertEqual(q_search.research_settings({new: val}), q_search.research_settings({old: val}))
            self.assertIsNotNone(worker.check_research_env(False, {new: val}), new)
            self.assertIsNone(worker.check_research_env(True, {new: val}))
        self.assertEqual(q_search.research_settings({'ENUM_Q_TZ_EXACT': '1', 'ENUM_Q_ELBOWROOM_TZ_EXACT': '0'}), '')


if __name__ == '__main__':
    unittest.main()
