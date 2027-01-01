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

    def test_f_limit_refused(self):
        full = {k: v for k, v in os.environ.items() if not k.startswith(('ENUM_Q_', 'TZX_'))}
        full.update({SWITCH: '1'}, ENUM_Q_MODE='RAW')
        for args in ('18 2 72 1', '5 121 20 1'):
            r = subprocess.run([self.exe['plain'] if 'plain' in self.exe else next(iter(self.exe.values())), *args.split()],
                               capture_output=True, text=True, env=full, timeout=60)
            self.assertEqual(r.returncode, 2, args)
            self.assertIn('only valid for t <= 17', r.stderr)

    def test_d_tables_are_reset_for_every_prefix(self):
        mode, args = CELLS[1]
        _, _, c = self.run_q('plain', mode, args, **{SWITCH: '1'})
        self.assertGreater(c['pm_tail_resets'], 0)
        self.assertLessEqual(c['pm_tail_resets'], c['nodes_total'])


@unittest.skipUnless(CC, 'gcc not found')
class IntervalPrimitives(unittest.TestCase):
    """The outward step and the 128-anchor log that the A.6 re-checks use (selftest build, -DEQ_SELFTEST).

    Mutants are source patches: each must fail at least one check below.
    """
    MUTANTS = {
        'step direction flipped': ('if(neg == !up){                                                // away from zero',
                                   'if(neg == up){                                                // away from zero'),
        'step skips the carry into the next binade': ('if(u.b.m == ~0ULL){ u.b.m = 0x8000000000000000ULL; ex++; }',
                                                      'if(u.b.m == ~0ULL){ u.b.m = 0; ex++; }'),
        'log anchor index off by one scale': ('int j = (int)((m - 1.0L) * 128.0L);', 'int j = (int)((m - 1.0L) * 127.0L);'),
        'log drops the exponent term': ('iv_mul(iv_pt((long double)e), a6_ln2_), a6_loga_[j]',
                                        'iv_pt(0.0L), a6_loga_[j]'),
        'log series term wrong': ('P = iv_add(iv_mul(i7, z2), i5);', 'P = iv_add(iv_mul(i5, z2), i5);'),
        'table of 1/(2k+1) shifted': ('inv_odd[k] = iv_div_pos(iv_pt(1.0L), iv_pt(2*k+1));',
                                      'inv_odd[k] = iv_div_pos(iv_pt(1.0L), iv_pt(2*k+3));'),
    }

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        with open(SRC, 'rb') as fh:
            cls.src = fh.read().decode().replace('\r\n', '\n')
        cls.exe = {}
        jobs = []
        for name, patch in [('plain', None)] + list(cls.MUTANTS.items()):
            text = cls.src
            if patch:
                assert text.count(patch[0]) == 1, name
                text = text.replace(*patch)
            c = os.path.join(cls.tmp.name, 'st%d.c' % len(jobs))
            with open(c, 'w', newline='\n') as fh:
                fh.write(text)
            exe = c[:-2]
            cls.exe[name] = exe
            jobs.append(subprocess.Popen([CC, '-O1', '-DEQ_SELFTEST', '-o', exe, c, '-lm']))
        assert all(j.wait() == 0 for j in jobs), 'selftest build failed'

    def selftest(self, name):
        r = subprocess.run([self.exe[name], 'selftest'], capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout

    @staticmethod
    def hexfrac(s):
        from fractions import Fraction
        neg = s.startswith('-')
        s = s.lstrip('-')
        assert s.startswith('0x')
        mant, exp = s[2:].split('p')
        ip, _, fp = mant.partition('.')
        v = Fraction(int(ip or '0', 16)) + (Fraction(int(fp, 16), 16 ** len(fp)) if fp else 0)
        v *= Fraction(2) ** int(exp)
        return -v if neg else v

    def check_logs(self, out):
        """Every printed enclosure holds ln(p) (60 digits) and is narrow. Returns the number of failures."""
        import decimal
        decimal.getcontext().prec = 80
        bad = n = 0
        for line in out.splitlines():
            if not line.startswith('LOG '):
                continue
            _, p, lo, hi = line.split()
            try:
                p, lo, hi = (self.hexfrac(x) for x in (p, lo, hi))
            except (AssertionError, ValueError):             # nan or inf where an enclosure belongs
                n += 1
                bad += 1
                continue
            ln = decimal.Decimal(p.numerator).ln() - decimal.Decimal(p.denominator).ln()
            dlo, dhi = decimal.Decimal(lo.numerator) / decimal.Decimal(lo.denominator), decimal.Decimal(hi.numerator) / decimal.Decimal(hi.denominator)
            n += 1
            if not (dlo <= ln <= dhi) or dhi - dlo > decimal.Decimal('1e-17') * (1 + abs(ln)):
                bad += 1
        self.assertGreater(n, 400)
        return bad

    def test_step_equals_nextafterl_and_logs_enclose(self):
        rc, out = self.selftest('plain')
        self.assertEqual(rc, 0, out[-300:])
        self.assertIn('STEP_BAD=0', out)
        self.assertEqual(self.check_logs(out), 0)

    def test_mutants_die(self):
        for name in self.MUTANTS:
            rc, out = self.selftest(name)
            killed = rc != 0 or 'STEP_BAD=0' not in out or 'INIT_FAILED' in out or self.check_logs(out) > 0
            self.assertTrue(killed, 'mutant survived: ' + name)


class Pipeline(unittest.TestCase):
    def test_e_research_switch(self):
        import q_search
        for name in (SWITCH, 'ENUM_Q_EN_EXACT', 'ENUM_Q_TZP_EXACT', 'ENUM_Q_LAT_EXACT', 'ENUM_Q_AM_EXACT'):
            self.assertIn(name, q_search.RESEARCH_ENV)
            self.assertEqual(q_search.research_settings({name: '1'}), name + '=1')
            for off in ('', '0', '2', ' 1', 'yes'):
                self.assertEqual(q_search.research_settings({name: off}), '', (name, off))
        line = (' vb_infeasible=7 en_exact=1 en_exact_calls=4 en_exact_confirm=3 en_exact_refuse=1'
                ' pm_cp_bypass=5 pm_ed_bypass=0 pm_tail_resets=9 pm_tail_builds=3 pm_tail_parts=8 pm_tail_parts_ok=6'
                ' leaf_factored_rejects=0')
        got = q_search.parse_research_counters(line)
        self.assertEqual(got['pm_cp_bypass'], 5)
        self.assertEqual(got['pm_tail_resets'], 9)
        self.assertEqual((got['pm_tail_builds'], got['pm_tail_parts'], got['pm_tail_parts_ok']), (3, 8, 6))
        self.assertEqual(got['en_exact_refuse'], 1)


if __name__ == '__main__':
    unittest.main()
