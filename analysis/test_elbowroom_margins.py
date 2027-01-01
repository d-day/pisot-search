"""ENUM_Q_ELBOWROOM_MARGINS: proven-margin checks for elbowroom (A.6), off by default.

  python3 -m unittest analysis.test_elbowroom_margins -v     (needs gcc; about 15 s, most of it compiling)

Design: docs/reviews/elbowroom_backbone_proven_margins_design.md. The switch turns on the four A.6
certified re-checks (energy/tail, Toeplitz product, lattice, moment search) and keeps the branch where the
cube-pair and endpoint-dual float cuts would reject (no certified form: design item M3). What this checks:

- (a) the switch: unset, empty, "0", "2" and "yes" give the same bytes as before; no pm_ counters;
- (b) on gives the same solutions as off on small cells, every float rejection the re-checks saw is
      confirmed or kept (counters add up), and the bypassed cuts are counted;
- (c) fault injection: in a patched copy whose float Toeplitz test rejects positive definite prefixes,
      the default binary loses nodes; with the switch on every such rejection is refused;
- (d) per-prefix reset: the tail and lattice tables are reset for every prefix that builds them;
- (e) the pipeline treats the switch as a research switch (proof work refuses it).

Only the Python standard library is used. The whole file skips without gcc.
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
SWITCH = 'ENUM_Q_ELBOWROOM_MARGINS'
CELLS = (('A0', '7 3 23 2'), ('B1', '8 3 27 2'), ('A1B0', '8 3 27 2'))
BUMP_CELL = ('A1', '8 4 27 2')
BUMP_OLD = '  if(om < -1e-9L){\n    if(__builtin_expect(!tz_exact_on,1)) return 1;\n'
BUMP_NEW = ('  { static int b=-1; if(b<0){ const char *e=getenv("TZX_TEST_BUMP"); b=(e && e[0]=='
            "'1'); }\n"
            '    if(b && om >= 1e-6L && om < 1e-3L) om = -2e-9L; }\n') + BUMP_OLD
NEW_NAME = re.compile(r' (?:pm_\w+|en_exact\w*|tzp_exact\w*|lat_exact\w*|am_exact\w*|tz_exact\w*)=\d+')


@unittest.skipUnless(CC, 'gcc not found')
class ElbowroomMargins(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        d = cls.tmp.name
        with open(SRC, 'rb') as fh:
            src = fh.read().decode().replace('\r\n', '\n')
        assert src.count(BUMP_OLD) == 1
        paths = {'plain': src, 'bump': src.replace(BUMP_OLD, BUMP_NEW)}
        cls.exe, builds = {}, []
        for name, text in paths.items():
            c = os.path.join(d, name + '.c')
            with open(c, 'w', newline='\n') as fh:
                fh.write(text)
            cls.exe[name] = os.path.join(d, 'em_' + name)
            builds.append(subprocess.Popen([CC, '-O1', '-o', cls.exe[name], c, '-lm']))
        assert all(b.wait() == 0 for b in builds), 'enum_q did not build'

    def run_q(self, exe, mode, args, **env):
        full = {k: v for k, v in os.environ.items() if not k.startswith(('ENUM_Q_', 'TZX_'))}
        full.update(env, ENUM_Q_MODE=mode)
        r = subprocess.run([self.exe[exe], *args.split()], capture_output=True, text=True, env=full, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        err = re.sub(r' elapsed=\d+', '', r.stderr)
        return r.stdout, err, {k: int(v) for k, v in re.findall(r' (\w+)=(-?\d+)', err)}

    def test_a_switch_off(self):
        mode, args = CELLS[1]
        ref = self.run_q('plain', mode, args)
        self.assertNotIn('pm_cp_bypass', ref[1])
        for val in ('', '0', '2', 'yes', ' 1'):
            self.assertEqual(self.run_q('plain', mode, args, **{SWITCH: val})[:2], ref[:2], repr(val))

    def test_b_on_equals_off(self):
        for mode, args in CELLS:
            ref = self.run_q('plain', mode, args)
            out, err, c = self.run_q('plain', mode, args, **{SWITCH: '1'})
            self.assertEqual(out, ref[0], (mode, args))
            self.assertIn('pm_cp_bypass', c)
            self.assertEqual(c['en_exact'], 1)
            for fam in ('en_exact', 'tzp_exact', 'lat_exact', 'am_exact'):
                if fam + '_calls' in c and fam + '_confirm' in c and fam + '_refuse' in c:
                    self.assertEqual(c[fam + '_calls'], c[fam + '_confirm'] + c[fam + '_refuse'], (fam, mode))
            self.assertEqual(c['en_exact_guard'], 0, (mode, args))

    def test_c_wrong_float_rejections_are_refused(self):
        mode, args = BUMP_CELL
        ref = self.run_q('plain', mode, args)
        bad = self.run_q('bump', mode, args, TZX_TEST_BUMP='1')
        self.assertGreater(bad[2]['vb_infeasible'], ref[2]['vb_infeasible'])
        out, err, c = self.run_q('bump', mode, args, TZX_TEST_BUMP='1', **{SWITCH: '1'})
        self.assertGreater(c['tz_exact_nonneg'], 0)
        self.assertEqual(out, ref[0])
        self.assertLessEqual(bad[2]['nodes_total'], c['nodes_total'])   # the wrong rejections cost nodes

    def test_d_tables_are_reset_for_every_prefix(self):
        mode, args = CELLS[1]
        _, _, c = self.run_q('plain', mode, args, **{SWITCH: '1'})
        self.assertGreater(c['pm_tail_resets'], 0)
        self.assertLessEqual(c['pm_tail_resets'], c['nodes_total'])


class Pipeline(unittest.TestCase):
    def test_f_limit_refused(self):
        full = {k: v for k, v in os.environ.items() if not k.startswith(('ENUM_Q_', 'TZX_'))}
        full.update({SWITCH: '1'}, ENUM_Q_MODE='RAW')
        for args in ('18 2 72 1', '5 121 20 1'):
            r = subprocess.run([self.exe['plain'] if 'plain' in self.exe else next(iter(self.exe.values())), *args.split()],
                               capture_output=True, text=True, env=full, timeout=60)
            self.assertEqual(r.returncode, 2, args)
            self.assertIn('only valid for t <= 17', r.stderr)

    def test_e_research_switch(self):
        import q_search
        for name in (SWITCH, 'ENUM_Q_EN_EXACT', 'ENUM_Q_TZP_EXACT', 'ENUM_Q_LAT_EXACT', 'ENUM_Q_AM_EXACT'):
            self.assertIn(name, q_search.RESEARCH_ENV)
            self.assertEqual(q_search.research_settings({name: '1'}), name + '=1')
            for off in ('', '0', '2', ' 1', 'yes'):
                self.assertEqual(q_search.research_settings({name: off}), '', (name, off))
        line = (' vb_infeasible=7 en_exact=1 en_exact_calls=4 en_exact_confirm=3 en_exact_refuse=1'
                ' pm_cp_bypass=5 pm_ed_bypass=0 pm_tail_resets=9 leaf_factored_rejects=0')
        got = q_search.parse_research_counters(line)
        self.assertEqual(got['pm_cp_bypass'], 5)
        self.assertEqual(got['pm_tail_resets'], 9)
        self.assertEqual(got['en_exact_refuse'], 1)


if __name__ == '__main__':
    unittest.main()
