"""ENUM_Q_ELBOWROOM_MARGINS: proven-margin checks for elbowroom (A.6), off by default.

  python3 -m unittest analysis.test_elbowroom_margins -v     (needs gcc; ~20 s, most of it compiling)

Design: ASTRA #1013 design review (shared parent proofs) + certified B1 cube-pair and bookends
(endpoint-dual, Phi_3 forcing with full mu log L, certified B1 endpoint-first via m = E_t = A(-1),
and certified mass-moment replay). What this checks:

- (a) switch off: unset, empty, "0", "2", "yes" and " 1" give byte-identical output; no pm_ counters;
- (b) switch on: identical stdout across all 5 modes (trace -2 and trace -1 with real solutions),
      zero prep failures (pm_b1_ed_prep_fail=0, pm_b1_cp_prep_fail=0),
      B1 bookends & cube-pair & moment search active and certified, B1 tree not blown up, exact
      proposal accounting;
- (c) fault injection: wrong float Toeplitz rejections on positive definite prefixes are refused;
- (d) per-prefix reset/invalidation: pm_parent > 0, pm_stale == 0, 0 < pm_tail_resets <= nodes;
- (e) pipeline treats the switch as research-only and parses all pm_* diagnostic counters;
- (f) limits and guards: refuses t=18, L=121, unknown mode, S-mode, and last-look without exact guard;
- (g) interval primitives (long double & binary64 step/log) + independent Fraction/Decimal exact
      oracles + mutant kill suite covering Toeplitz, augmentation, tail dual/completed squares/rank,
      B1 forcing (full mu log L), B1 cube-pair (f=0,1), B1 endpoint-first parity, and moment replay.

Only the Python standard library is used. Compiled tests skip without gcc.
"""
import decimal
from fractions import Fraction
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
CELLS = (
    ('A0', '7 3 23 2'),
    ('B0', '8 3 23 2'),
    ('B1', '7 3 27 2'),
    ('B1', '8 3 27 2'),
    ('A1B0', '8 3 27 2'),
    ('A1', '8 4 27 2'),
)
BUMP_CELL = ('A1', '8 4 27 2')
BUMP_OLD = '  if(om < -1e-9L){\n    if(__builtin_expect(!tz_exact_on,1)) return 1;\n'
BUMP_NEW = ('  { static int b=-1; if(b<0){ const char *e=getenv("TZX_TEST_BUMP"); b=(e && e[0] ? atoi(e) : 0); }\n'
            '    if(b==1 && om >= 1e-6L && om < 1e-3L) om = -2e-9L;\n'
            '    if(b==2 && om >= 0.05L && om < 0.2L) om = -2e-9L; }\n') + BUMP_OLD


def hexfrac(s):
    neg = s.startswith('-')
    s = s.lstrip('-')
    assert s.startswith('0x'), s
    mant, exp = s[2:].split('p')
    ip, _, fp = mant.partition('.')
    v = Fraction(int(ip or '0', 16)) + (Fraction(int(fp, 16), 16 ** len(fp)) if fp else 0)
    v *= Fraction(2) ** int(exp)
    return -v if neg else v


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

    def run_q(self, exe, mode, args, expect_rc=0, **env):
        full = {k: v for k, v in os.environ.items() if not k.startswith(('ENUM_Q_', 'TZX_'))}
        full.update(env, ENUM_Q_MODE=mode)
        r = subprocess.run([self.exe[exe], *args.split()], capture_output=True, text=True, env=full, timeout=60)
        self.assertEqual(r.returncode, expect_rc, r.stderr)
        err = re.sub(r' elapsed=\d+', '', r.stderr)
        return r.stdout, err, {k: int(v) for k, v in re.findall(r' (\w+)=(-?\d+)', err)}

    def test_a_switch_off(self):
        mode, args = 'B1', '8 3 27 2'
        ref = self.run_q('plain', mode, args)
        self.assertNotIn('pm_ed_calls=', ref[1])
        self.assertNotIn('pm_cp_calls=', ref[1])
        self.assertNotIn('pm_parent=', ref[1])
        for val in ('', '0', '2', 'yes', ' 1'):
            self.assertEqual(self.run_q('plain', mode, args, **{SWITCH: val})[:2], ref[:2], repr(val))

    def test_b_on_equals_off_all_modes_and_real_solutions(self):
        for mode, args in CELLS:
            ref = self.run_q('plain', mode, args)
            out, err, c = self.run_q('plain', mode, args, **{SWITCH: '1'})
            self.assertEqual(out, ref[0], (mode, args))
            self.assertEqual(c['en_exact'], 1)
            self.assertEqual(c['pm_b1_ed_prep_fail'], 0, (mode, args))
            self.assertEqual(c['pm_b1_cp_prep_fail'], 0, (mode, args))
            self.assertEqual(c['pm_stale'], 0, (mode, args))
            self.assertEqual(c['pm_ovf'], 0, (mode, args))
            self.assertEqual(c['pm_fp_bad'], 0, (mode, args))
            self.assertEqual(c['pm_proposed'], c['pm_fast_dead'] + c['pm_exact_called'], (mode, args))
            self.assertEqual(c['pm_exact_called'], c['pm_exact_dead'] + c['pm_keep'], (mode, args))
            for fam in ('en_exact', 'tzp_exact', 'lat_exact', 'am_exact'):
                if fam + '_calls' in c and fam + '_confirm' in c and fam + '_refuse' in c:
                    self.assertEqual(c[fam + '_calls'], c[fam + '_confirm'] + c[fam + '_refuse'], (fam, mode))
            self.assertEqual(c['en_exact_guard'], 0, (mode, args))
            if mode == 'B1':
                self.assertGreater(c['pm_ed_calls'], 0, args)
                self.assertGreater(c['pm_ed_dead'], 0, args)
                self.assertGreater(c['pm_force_hit'], 0, args)
                self.assertGreater(c['pm_ep_dead'], 0, args)
                self.assertEqual(c['en_exact_phi3_off'], 0, args)
                self.assertEqual(c['lat_exact_ep_refuse'], 0, args)
                # B1 tree must NOT blow up (was ~4.4x when bookends were bypassed)
                self.assertLessEqual(c['nodes_total'], int(ref[2]['nodes_total'] * 1.05), args)
        # Real trace -1 solutions (both odd/even t parities for B1 endpoint-first)
        for mode, args in (('B1', '6 2 24 2'), ('B1', '7 2 28 2'), ('A1B0', '7 2 28 2')):
            ref = self.run_q('plain', mode, args, ENUM_Q_TRACE='1')
            out, _, c = self.run_q('plain', mode, args, ENUM_Q_TRACE='1', **{SWITCH: '1'})
            self.assertGreater(c['solutions'], 0, (mode, args))
            self.assertEqual(out, ref[0], (mode, args))
            if mode == 'B1':
                self.assertGreater(c['pm_ep_dead'], 0, (mode, args))

    def test_b2_b1_cube_pair_and_moment_search_certified(self):
        # B1 t=13 L=4 E1=72 exercises certified B1 cube-pair (both f=0,1 bits), forcing, ed, ep
        ref = self.run_q('plain', 'B1', '13 4 46 2 72 72')
        out, _, c = self.run_q('plain', 'B1', '13 4 46 2 72 72', **{SWITCH: '1'})
        self.assertEqual(out, ref[0])
        self.assertEqual(c['pm_b1_ed_prep_fail'], 0)
        self.assertEqual(c['pm_b1_cp_prep_fail'], 0)
        self.assertGreater(c['pm_ed_calls'], 0)
        self.assertGreater(c['pm_cp_calls'], 0)
        self.assertGreater(c['pm_cp_dead'], 0)
        self.assertGreater(c['pm_cp_bit0_dead'], 0)
        self.assertGreater(c['pm_cp_bit1_dead'], 0)
        self.assertGreater(c['pm_ed_dead'], 0)
        self.assertGreater(c['pm_ep_dead'], 0)
        self.assertLessEqual(c['nodes_total'], int(ref[2]['nodes_total'] * 1.05))
        # Count-only cube-pair mode must not prune (single E2=556 sub-slice: 1 node pruned vs 969 count-only)
        sub_args = '13 4 46 2 72 72 556 556'
        ref_sub = self.run_q('plain', 'B1', sub_args)
        out_sub, _, c_sub = self.run_q('plain', 'B1', sub_args, **{SWITCH: '1'})
        out_co, _, c_co = self.run_q('plain', 'B1', sub_args, ENUM_Q_CUBE_PAIR='1', **{SWITCH: '1'})
        self.assertEqual(out_sub, ref_sub[0])
        self.assertEqual(out_co, ref_sub[0])
        self.assertGreater(c_sub['pm_cp_dead'], 0)
        self.assertGreater(c_co['nodes_total'], c_sub['nodes_total'])
        # Item 9: replay enum_q's cube-pair decisions in exact rational arithmetic (replay_c.py)
        import json
        replay_py = os.path.join(ROOT, 'analysis', 'cube-pair', 'replay_c.py')
        with tempfile.NamedTemporaryFile(dir=self.tmp.name, prefix='cp_trace_', delete=False) as tf:
            trace_path = tf.name
        try:
            self.run_q('plain', 'B1', sub_args, ENUM_Q_CUBE_PAIR='2',
                       ENUM_Q_CUBE_PAIR_TRACE=trace_path, **{SWITCH: '1'})
            rr = subprocess.run([sys.executable, replay_py, trace_path],
                                capture_output=True, text=True, timeout=60)
            self.assertEqual(rr.returncode, 0, rr.stdout + rr.stderr)
            summary = json.loads(rr.stdout.strip().splitlines()[-1])
            self.assertGreater(summary['lines'], 0, summary)
            self.assertGreater(summary['bit_kills'], 0, summary)
            self.assertEqual(summary['wrong_prunes'], 0, summary)
            self.assertEqual(summary['a_mismatch'], 0, summary)
        finally:
            if os.path.exists(trace_path):
                os.unlink(trace_path)
        # Moment search replay (L=7 or forced weigh-in on B1 8 3)
        ref_am = self.run_q('plain', 'B1', '8 3 27 2', ENUM_Q_WEIGHIN='1')
        out_am, _, c_am = self.run_q('plain', 'B1', '8 3 27 2', ENUM_Q_WEIGHIN='1', **{SWITCH: '1'})
        self.assertEqual(out_am, ref_am[0])
        self.assertGreater(c_am['pm_am_visit'], 0)
        self.assertGreater(c_am['pm_am_dead'], 0)

    def test_c_wrong_float_rejections_are_refused(self):
        mode, args = BUMP_CELL
        ref = self.run_q('plain', mode, args)
        # Near-singular bump (b=1): default loses nodes; with switch on, parent det window / exact guard protects output
        bad1 = self.run_q('bump', mode, args, TZX_TEST_BUMP='1')
        self.assertGreater(bad1[2]['vb_infeasible'], ref[2]['vb_infeasible'])
        out1, _, _ = self.run_q('bump', mode, args, TZX_TEST_BUMP='1', **{SWITCH: '1'})
        self.assertEqual(out1, ref[0])
        # Surviving positive-definite bump (b=2): reaches vb_levinson under parent windows; every wrong rejection refused
        bad2 = self.run_q('bump', mode, args, TZX_TEST_BUMP='2')
        self.assertGreater(bad2[2]['vb_infeasible'], ref[2]['vb_infeasible'])
        out2, _, c2 = self.run_q('bump', mode, args, TZX_TEST_BUMP='2', **{SWITCH: '1'})
        self.assertGreater(c2['tz_exact_nonneg'], 0)
        self.assertGreater(c2['pm_keep'], 0)
        self.assertEqual(out2, ref[0])
        # Also verify on trace -1 B1 with real solutions: zero real solutions lost
        ref_r = self.run_q('plain', 'B1', '7 2 28 2', ENUM_Q_TRACE='1')
        out_r, _, c_r = self.run_q('bump', 'B1', '7 2 28 2', ENUM_Q_TRACE='1', TZX_TEST_BUMP='2', **{SWITCH: '1'})
        self.assertEqual(out_r, ref_r[0])
        self.assertGreater(c_r['tz_exact_nonneg'], 0)

    def test_d_tables_are_reset_for_every_prefix(self):
        mode, args = 'B1', '8 3 27 2'
        _, _, c = self.run_q('plain', mode, args, **{SWITCH: '1'})
        self.assertGreater(c['pm_parent'], 0)
        self.assertGreater(c['pm_tail_resets'], 0)
        self.assertLessEqual(c['pm_tail_resets'], c['nodes_total'])
        self.assertEqual(c['pm_stale'], 0)

    def test_f_limits_and_unsupported_modes_refused(self):
        for args in ('18 2 72 1', '5 121 20 1'):
            _, err, _ = self.run_q('plain', 'RAW', args, expect_rc=2, **{SWITCH: '1'})
            self.assertIn('only valid for t <= 17', err)
        # Unknown mode refused
        _, err, _ = self.run_q('plain', 'BOGUS', '7 3 23 2', expect_rc=2, **{SWITCH: '1'})
        self.assertIn('unknown ENUM_Q_MODE', err)
        # Invalid or out-of-range ENUM_Q_TRACE refused (L5)
        for bad_tk in ('9999999999', '-2000000', 'abc'):
            _, err, _ = self.run_q('plain', 'B1', '7 3 27 2', expect_rc=2, ENUM_Q_TRACE=bad_tk, **{SWITCH: '1'})
            self.assertIn('ENUM_Q_TRACE', err, bad_tk)
        # S-mode refused
        _, err, _ = self.run_q('plain', 'B1', '7 3 27 2', expect_rc=2, ENUM_Q_F='3', **{SWITCH: '1'})
        self.assertIn('S-mode', err)
        # Last-look without exact guard refused
        _, err, _ = self.run_q('plain', 'B1', '7 3 27 2', expect_rc=2, ENUM_Q_LASTLOOK_EXACT='0', **{SWITCH: '1'})
        self.assertIn('last-look', err)
        # t = 1 boundary works cleanly
        ref1 = self.run_q('plain', 'B1', '1 2 4 1')
        out1, _, _ = self.run_q('plain', 'B1', '1 2 4 1', **{SWITCH: '1'})
        self.assertEqual(out1, ref1[0])

    def test_g_tp_fast_count_only_and_resume(self):
        ref = self.run_q('plain', 'B1', '7 3 27 2')
        for tpf in ('0', '1'):
            out, _, c = self.run_q('plain', 'B1', '7 3 27 2', ENUM_Q_TP_FAST=tpf, **{SWITCH: '1'})
            self.assertEqual(out, ref[0], tpf)
            self.assertEqual(c['pm_stale'], 0)
        # Endpoint-dual count-only must not reject (strictly more nodes than pruning mode)
        out_ed1, _, c_ed1 = self.run_q('plain', 'B1', '7 3 27 2', ENUM_Q_BOOKENDS_DUAL='1', **{SWITCH: '1'})
        out_ed2, _, c_ed2 = self.run_q('plain', 'B1', '7 3 27 2', **{SWITCH: '1'})
        self.assertEqual(out_ed1, ref[0])
        self.assertGreater(c_ed1['nodes_total'], c_ed2['nodes_total'])
        # Resume from mid-tree cursor matches suffix of solutions without stale frames
        out_res, _, c_res = self.run_q('plain', 'B1', '7 2 28 2', ENUM_Q_TRACE='1',
                                       ENUM_Q_RESUME='20,140', **{SWITCH: '1'})
        ref_res = self.run_q('plain', 'B1', '7 2 28 2', ENUM_Q_TRACE='1', ENUM_Q_RESUME='20,140')
        self.assertEqual(out_res, ref_res[0])
        self.assertEqual(c_res['pm_stale'], 0)


@unittest.skipUnless(CC, 'gcc not found')
class IntervalPrimitives(unittest.TestCase):
    """Outward steps (x87 long double + binary64) and 128-anchor logs (selftest build, -DEQ_SELFTEST)."""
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
        'binary64 step flipped': ('if(neg == !up) u++; else u--;', 'if(neg == up) u++; else u--;'),
        'binary64 log drops exponent': ('piv_mul(piv_pt((double)e), pm_ln2_), pm_loga_[j]',
                                        'piv_pt(0.0), pm_loga_[j]'),
    }

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        with open(SRC, 'rb') as fh:
            cls.src = fh.read().decode().replace('\r\n', '\n')
        for name, patch in cls.MUTANTS.items():
            assert cls.src.count(patch[0]) == 1, name
        cls.exe = {}
        jobs = []
        for name, patch in [('plain', None)] + list(cls.MUTANTS.items()):
            text = cls.src.replace(*patch) if patch else cls.src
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

    def check_logs(self, out, tag='LOG', tol='1e-17'):
        decimal.getcontext().prec = 80
        bad = n = 0
        dtol = decimal.Decimal(tol)
        for line in out.splitlines():
            if not line.startswith(tag + ' '):
                continue
            _, p, lo, hi = line.split()
            try:
                p, lo, hi = (hexfrac(x) for x in (p, lo, hi))
            except (AssertionError, ValueError):
                n += 1
                bad += 1
                continue
            ln = decimal.Decimal(p.numerator).ln() - decimal.Decimal(p.denominator).ln()
            dlo = decimal.Decimal(lo.numerator) / decimal.Decimal(lo.denominator)
            dhi = decimal.Decimal(hi.numerator) / decimal.Decimal(hi.denominator)
            n += 1
            if not (dlo <= ln <= dhi) or dhi - dlo > dtol * (1 + abs(ln)):
                bad += 1
        self.assertGreater(n, 350)
        return bad

    def test_step_equals_nextafter_and_logs_enclose(self):
        rc, out = self.selftest('plain')
        self.assertEqual(rc, 0, out[-300:])
        self.assertIn('STEP_BAD=0', out)
        self.assertIn('PM_STEP_BAD=0', out)
        self.assertEqual(self.check_logs(out, 'LOG', '1e-17'), 0)
        self.assertEqual(self.check_logs(out, 'PLOG', '1e-14'), 0)

    def test_mutants_die(self):
        for name in self.MUTANTS:
            rc, out = self.selftest(name)
            killed = (rc != 0 or 'STEP_BAD=0' not in out or 'PM_STEP_BAD=0' not in out or
                      'INIT_FAILED' in out or
                      self.check_logs(out, 'LOG', '1e-17') > 0 or
                      self.check_logs(out, 'PLOG', '1e-14') > 0)
            self.assertTrue(killed, 'mutant survived: ' + name)


@unittest.skipUnless(CC, 'gcc not found')
class ExactOracleAndMutants(unittest.TestCase):
    """Independent Fraction/Decimal oracle tests and ASTRA section-8 mutants for pm_*."""
    MUTANTS = {
        'tz double last moment': (
            'piv_t C = piv_add(tp->C0, mn);',
            'piv_t C = piv_add(tp->C0, piv_add(mn, mn));',
        ),
        'tz reverse at wrong degree': (
            'double pr = p[n - 1 - j], apr = fabs(pr);',
            'double pr = p[j], apr = fabs(pr);',
        ),
        'tz straddle square midpoint': (
            'return piv_mk(0.0, pm_up(l > h ? l : h));',
            'return piv_mk(pm_dn(0.25*(a.lo+a.hi)*(a.lo+a.hi)), pm_up(l > h ? l : h));',
        ),
        'tz strict test replaced by equality': (
            'if(tp->B_hi < 0.0 || a > tp->B_hi){',
            'if(tp->B_hi < 0.0 || a >= tp->B_hi){',
        ),
        'tz augmented flip odd sign': (
            '  int H = 2*t + dl + ia;\n  int oo = (dl ? ((n & 1) ? -1 : 1) : 0) + ia;',
            '  int H = 2*t + dl + ia;\n  int oo = (dl ? 1 : 0) + ia;',
        ),
        'tail drop column correction': (
            'a_col = pm_dn(a_col - pm_up(ei * dp->Bhi[i]));',
            'a_col = pm_dn(a_col - 0.0 * pm_up(ei * dp->Bhi[i]));',
        ),
        'tail deduct residual twice': (
            'double T0 = pm_up(S - q_lo);',
            'double T0 = pm_up(S - 2.0 * q_lo);',
        ),
        'b1 halve mu log L': (
            'amgm = iv_add(amgm, iv_mul(iv_pt(u), a6_logL_));      // full mu * log L (bookends_A7)',
            'amgm = iv_add(amgm, iv_mul(iv_pt(0.5L * u), a6_logL_)); // MUTANT: halved mu log L',
        ),
        'b1 drop log3 cross term': (
            'if(b > 0.0L) K = iv_sub(K, iv_mul(iv_pt(0.25L * b * b), a6_ln3_));',
            'if(b > 0.0L) K = iv_sub(K, iv_pt(0.0L));',
        ),
        'b1 wrong cube f=1 factor': (
            'iv_t lg = iv_sub(iv_add(iv_add(a6_logL_, iv_log_pt(u)), iv_mul(iv_pt(0.5L), a6_ln3_)), a6_ln2_);',
            'iv_t lg = iv_add(a6_logL_, iv_log_pt(u));',
        ),
        'am drop [m==1]/L shift': (
            'piv_t shift = (m == 1) ? piv_div_pos(piv_pt(1.0), piv_pt((double)L)) : piv_pt(0.0);',
            'piv_t shift = piv_pt(0.0);',
        ),
        'am flip se-so to se+so': (
            'piv_t hm = piv_add(pm_am_base_[si][K], piv_sub(se, so));',
            'piv_t hm = piv_add(pm_am_base_[si][K], piv_add(se, so));',
        ),
        'ep flip parity p=1/2': (
            'int p = (m128 & 1) ? 1 : 2;                             // B1 parity theorem: P(-1) = Q(0) (mod 2), P(-1) != 0',
            'int p = (m128 & 1) ? 2 : 1;                             // MUTANT: flipped parity p=1/2',
        ),
        'ep flip coord sign': (
            'double sgn = ((u - 1 - i) & 1) ? 2.0 : -2.0;',
            'double sgn = ((u - 1 - i) & 1) ? -2.0 : 2.0;',
        ),
        'parent window flip parity dir': (
            'piv_t e_iv = (n & 1) ? piv_div_pos(piv_sub(piv_mk(clo, chi), cb), sl)\n                         : piv_div_pos(piv_sub(cb, piv_mk(clo, chi)), sl);',
            'piv_t e_iv = (n & 1) ? piv_div_pos(piv_sub(cb, piv_mk(clo, chi)), sl)\n                         : piv_div_pos(piv_sub(piv_mk(clo, chi), cb), sl);',
        ),
        'parent window intersect instead of hull': (
            '    if(lo_a < hull_lo) hull_lo = lo_a;\n    if(hi_a > hull_hi) hull_hi = hi_a;',
            '    if(lo_a > hull_lo) hull_lo = lo_a;\n    if(hi_a < hull_hi) hull_hi = hi_a;',
        ),
        'det aug drop factor 4': (
            'return pm_norm_lt(lhs, (ia && dl) ? pm_NN2_4_lo_ : pm_NN2_lo_);',
            'return pm_norm_lt(lhs, pm_NN2_lo_);',
        ),
    }

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        with open(SRC, 'rb') as fh:
            cls.src = fh.read().decode().replace('\r\n', '\n')
        for name, patch in cls.MUTANTS.items():
            assert cls.src.count(patch[0]) == 1, name
        cls.exe = {}
        jobs = []
        for name, patch in [('plain', None)] + list(cls.MUTANTS.items()):
            text = cls.src.replace(*patch) if patch else cls.src
            c = os.path.join(cls.tmp.name, 'pm%d.c' % len(jobs))
            with open(c, 'w', newline='\n') as fh:
                fh.write(text)
            exe = c[:-2]
            cls.exe[name] = exe
            jobs.append(subprocess.Popen([CC, '-O1', '-DEQ_SELFTEST', '-o', exe, c, '-lm']))
        assert all(j.wait() == 0 for j in jobs), 'selftest_pm build failed'

    @staticmethod
    def parse_pm(out):
        res = {}
        for line in out.splitlines():
            parts = line.split()
            if not parts:
                continue
            tag = parts[0]
            kv = dict(p.split('=', 1) for p in parts[1:] if '=' in p)
            if tag == 'TZ_AUG':
                res.setdefault('TZ_AUG', {})[int(kv['meas'])] = kv
            else:
                res[tag] = kv
        return res

    @staticmethod
    def exact_vandermonde_t3():
        # Exact Fraction Vandermonde for asymmetric Q(y) = (y-1)(y-2)(2y-7) = 2y^3 - 13y^2 + 25y - 14:
        # cos(theta_a) = (y_a - 2)/2 in {-1/2, 0, 3/4}; U/L = 7, V/L = 3.
        cs = [Fraction(-1, 2), Fraction(0), Fraction(3, 4)]
        delta = Fraction(1)
        for c in cs:
            delta *= 4 * (1 - c * c)
        for i in range(len(cs)):
            for j in range(i + 1, len(cs)):
                delta *= 16 * (cs[i] - cs[j]) ** 4
        ul, vl = Fraction(7), Fraction(3)
        return {
            0: delta,                         # plain: Delta
            1: delta * ul * ul,               # dl=1, ia=0: Delta * (U/L)^2
            2: delta * vl * vl,               # dl=0, ia=1: Delta * (V/L)^2
            3: 4 * delta * ul * ul * vl * vl, # dl=1, ia=1: 4 * Delta * (U/L)^2 * (V/L)^2
        }

    @staticmethod
    def exact_b1_const(t, L, E1, f, lam, mu):
        decimal.getcontext().prec = 80
        D = decimal.Decimal
        M = N = 2 * t
        pi = D('3.14159265358979323846264338327950288419716939937510582097494459230781640628620899')
        def dcos(x):
            x2 = x * x
            term = D(1)
            s = D(1)
            for k in range(1, 35):
                term = -term * x2 / D((2 * k - 1) * (2 * k))
                s += term
            return s
        def dsin(x):
            x2 = x * x
            term = x
            s = x
            for k in range(1, 35):
                term = -term * x2 / D((2 * k) * (2 * k + 1))
                s += term
            return s
        G1 = sum(dcos(2 * pi * m / M) * (2 * dsin(pi * m / M)).ln() for m in range(1, M))
        v0 = D(1) - D(M) / 2 - G1
        kap0 = (v0 + D(M).ln()) / D(M)
        Np = N - 2 * f
        d = N + 3
        a = (D(1) + D(lam)) / 2
        b = D(f) + D(mu) / 2
        J = D(Np) + D(lam) + (D(mu) if f else D(0))
        T = D(Np) + a + b
        S = a * a + b * b / 2
        K = kap0 * T * T - (D(Np) + S) * v0 - (b * b / 4) * D(3).ln()
        a1 = 2 * t * L - E1 + L
        F0 = D(2 * a1 - 4 * L - L * L) / D(L * L)
        amgm = D(d + Np) * D(L).ln() + J * (F0 / J).ln()
        if lam > 0:
            amgm += D(lam) * (D(L) * D(lam)).ln()
        if mu > 0:
            if f == 0:
                amgm += D(mu) * D(L).ln()
            else:
                amgm += D(mu) * (D(L).ln() + D(mu).ln() + D(3).ln() / 2 - D(2).ln())
        return K + amgm

    def verify_pm_output(self, out):
        d = self.parse_pm(out)
        # 1. TZ1 (production pm_tz_child): n=1, p=(1), m0=4, m1=+-3 -> B=4, b=7/4
        tz1 = d['TZ1']
        if int(tz1['ok']) != 1 or int(tz1['deadp']) != 0 or int(tz1['deadm']) != 0:
            return 'TZ1 not ok or falsely dead'
        if not (Fraction(4) <= hexfrac(tz1['Bhi']) <= Fraction(4) + Fraction(1, 10**12)):
            return 'TZ1 Bhi wrong'
        for k in ('bp', 'bm'):
            if not (Fraction(7, 4) <= hexfrac(tz1[k]) <= Fraction(7, 4) + Fraction(1, 10**12)):
                return 'TZ1 ' + k + ' wrong'
        # 2. TZ2: n=2, p=(2,1), m=(6,1,-2) -> B=34, C0=28, C=26
        tz2 = d['TZ2']
        if not (Fraction(34) <= hexfrac(tz2['Bhi']) <= Fraction(34) + Fraction(1, 10**11)):
            return 'TZ2 Bhi wrong'
        if not (hexfrac(tz2['C0lo']) <= Fraction(28) <= hexfrac(tz2['C0hi'])):
            return 'TZ2 C0 wrong'
        if not (hexfrac(tz2['Clo']) <= Fraction(26) <= hexfrac(tz2['Chi'])):
            return 'TZ2 C wrong'
        # 3. TZ_STRADDLE: lower square must be 0
        if hexfrac(d['TZ_STRADDLE']['a']) != 0 or hexfrac(d['TZ_STRADDLE']['sqlo']) != 0:
            return 'TZ_STRADDLE nonzero'
        # 4. TZ_STRICT: exact equality must not falsely kill; +1 ulp must kill
        if int(d['TZ_STRICT']['dn']) != 0 or int(d['TZ_STRICT']['eq']) != 0 or int(d['TZ_STRICT']['up']) != 1:
            return 'TZ_STRICT wrong'
        # 5. TZ_UNITY: Delta = 8^8 = 16777216 enclosed from above
        det_u = hexfrac(d['TZ_UNITY']['det'])
        if not (Fraction(8**8) <= det_u <= Fraction(8**8) * Fraction(1000001, 1000000)):
            return 'TZ_UNITY det wrong'
        # 6. TZ_AUG: all 4 measures must be alive, enclose exact b_1, and upper-bound exact Vandermonde det!
        exact_v = self.exact_vandermonde_t3()
        exact_b1 = {
            0: Fraction(143, 24),   # 6 - (1/2)^2 / 6
            1: Fraction(195, 28),   # 7 - (-1/2)^2 / 7
            2: Fraction(187, 28),   # 7 - (3/2)^2 / 7
            3: Fraction(255, 32),   # 8 - (1/2)^2 / 8
        }
        for meas, ex in exact_v.items():
            row = d['TZ_AUG'][meas]
            if int(row['dead']) != 0:
                return f'TZ_AUG meas={meas} falsely dead'
            b1 = hexfrac(row['b1'])
            eb1 = exact_b1[meas]
            if not (eb1 <= b1 <= eb1 + Fraction(1, 10**11)):
                return f'TZ_AUG meas={meas} b1 {float(b1)} != exact {float(eb1)}'
            got = hexfrac(row['det'])
            if not (got >= ex):
                return f'TZ_AUG meas={meas} det {float(got)} < exact {float(ex)}'
        # 7. Tail dual box & completed squares & lattice & rank fail (all via production functions)
        if int(d['TAIL_DUAL_BOX']['has']) != 0 or hexfrac(d['TAIL_DUAL_BOX']['pen']) != 0:
            return 'TAIL_DUAL_BOX nonzero pen'
        f2 = d['TAIL_FAC_MIN2']
        if int(f2['ok']) != 1 or int(f2['lat_dead']) != 0:
            return 'TAIL_FAC_MIN2 not ok or falsely dead'
        if not (hexfrac(f2['d0lo']) <= 2 <= hexfrac(f2['d0hi']) and
                hexfrac(f2['r02lo']) <= 0 <= hexfrac(f2['r02hi']) and
                hexfrac(f2['q0lo']) <= 2 <= hexfrac(f2['q0hi'])):
            return 'TAIL_FAC_MIN2 wrong'
        if int(d['TAIL_RANK_FAIL']['ok']) != 0 or int(d['TAIL_RANK_FAIL']['rf_inc']) != 1:
            return 'TAIL_RANK_FAIL accepted singular pivot'
        # 8. B1 forcing (M3: assert f72 == 1, f74 == 0) and cube-pair constants for f=0,1 vs 80-digit Decimal
        bf = d['B1_FORCE']
        if int(bf['f72']) != 1 or int(bf['f74']) != 0:
            return f"B1_FORCE forcing mismatch: f72={bf['f72']} f74={bf['f74']}"
        decimal.getcontext().prec = 80
        for f, lam, mu, lo_k, hi_k in ((0, 10, 28, 'c0lo', 'c0hi'), (1, 12, 20, 'c1lo', 'c1hi')):
            ex = self.exact_b1_const(13, 4, 74, f, lam, mu)
            lo = hexfrac(bf[lo_k])
            hi = hexfrac(bf[hi_k])
            dlo = decimal.Decimal(lo.numerator) / decimal.Decimal(lo.denominator)
            dhi = decimal.Decimal(hi.numerator) / decimal.Decimal(hi.denominator)
            if not (dlo <= ex <= dhi) or (dhi - dlo) > decimal.Decimal('1e-13') * (1 + abs(ex)):
                return f'B1_FORCE f={f} mismatch'
        # 9. H1: stale bank loss must never leak across mom_ok=0 -> mom_ok=1
        sl = d['STALE_LOSS']
        if (int(sl['l1_valid']) != 1 or int(sl['l1_bad']) != 0 or int(sl['l2_mom']) != 1 or
                int(sl['l2_loss']) != 0 or int(sl['l2_hasU']) != 0 or int(sl['l2_b1']) != 0 or
                int(sl['l2_tp_g']) != 0 or int(sl['l2_bk_g']) != 0):
            return f'STALE_LOSS leak: {sl}'
        # 10. H1/H2: real planted Pisot units must pass all production checks (zero false kills, non-vacuous calls)
        for tag, need_b1, need_cp, need_ep_in in (
            ('PLANTED_B1_F0_T13', True, True, False),
            ('PLANTED_B1_F0_T13_Z29', True, True, False),
            ('PLANTED_B1_F1_T15', True, True, True),
            ('PLANTED_B1_F0_T6', True, False, False),
            ('PLANTED_A1_T6_K1', False, False, False),
        ):
            pl = d[tag]
            if int(pl['f_ok']) != 1:
                return f'{tag} f_ok={pl["f_ok"]}'
            for k in ('prep', 'force', 'ed', 'cp', 'dir', 'ep', 'am', 'en', 'tz'):
                if int(pl[k]) != 0:
                    return f'{tag} {k}={pl[k]}'
            if int(pl['bit']) != 1:
                return f'{tag} bit lost'
            if need_b1 and (int(pl['edc']) <= 0 or int(pl['epr']) <= 0):
                return f'{tag} vacuous B1 checks: {pl}'
            if need_cp and int(pl['cpc']) <= 0:
                return f'{tag} vacuous cp checks: {pl}'
            if need_ep_in and int(pl['ep_in']) <= 0:
                return f'{tag} vacuous ep_in checks: {pl}'
            if tag == 'PLANTED_B1_F0_T13_Z29' and int(pl['f']) != 0:
                return f'{tag} expected f=0, got {pl["f"]}'
            if int(pl['amv']) <= 0:
                return f'{tag} vacuous am checks: {pl}'
        # 11. H2 & M2: production pm_am_m_bounds (asymmetric se-so) and pm_am_dfs ([m==1]/L shift & 2^50 guard)
        ab = d['AM_BOUNDS']
        if int(ab['ok']) != 1:
            return f'AM_BOUNDS failed: {ab}'
        alo, ahi = hexfrac(ab['lo']), hexfrac(ab['hi'])
        if not (alo > 0 and ahi > alo and (ahi + alo) > Fraction(1, 2)):
            return f'AM_BOUNDS wrong: lo={float(alo)} hi={float(ahi)}'
        ad = d['AM_DFS']
        if int(ad['shift']) != 1 or int(ad['out']) != 1 or int(ad['straddle']) != 1:
            return f'AM_DFS failed: {ad}'
        # 12. M3: pm_int_box edge cases (boolean pass flags from selftest_pm)
        ib = d.get('INT_BOX')
        if ib is None:
            return 'missing INT_BOX'
        if any(int(ib[k]) != 1 for k in ('interior', 'exact', 'empty', 'clamp', 'nan', 'inf', 'ovf', 'neg')):
            return f'INT_BOX case failed: {ib}'
        # 13. M3: endpoint-first parity & sign
        ep = d.get('EP_PARITY_SIGN')
        if ep is None:
            return 'missing EP_PARITY_SIGN'
        if int(ep['even_p']) != 2 or int(ep['odd_p']) != 1 or int(ep['even_dead']) != 1 or int(ep['odd_dead']) != 0:
            return f'EP_PARITY_SIGN wrong: {ep}'
        # 14. M3: parent window parity direction & residual endpoints
        wd = d.get('WINDOW_DIR')
        if wd is None:
            return 'missing WINDOW_DIR'
        if not (int(wd['odd_lo']) <= int(wd['odd_hi']) and int(wd['even_lo']) <= int(wd['even_hi'])):
            return f'WINDOW_DIR inverted: {wd}'
        if not ( -500 < int(wd['odd_lo']) <= 259 <= int(wd['odd_hi']) < 500 and
                 -500 < int(wd['even_lo']) <= 118 <= int(wd['even_hi']) < 500):
            return f'WINDOW_DIR lost planted value or did not narrow: {wd}'
        if int(wd['res_lo_dead']) != 1 or int(wd['res_hi_dead']) != 1:
            return f'WINDOW_DIR residual endpoints not killed: {wd}'
        # 15. M3: A1B0 hull covers union of A1 and B0 windows
        ah = d.get('A1B0_HULL')
        if ah is None:
            return 'missing A1B0_HULL'
        if not (int(ah['hull_lo']) <= min(int(ah['a1_lo']), int(ah['b0_lo'])) and
                int(ah['hull_hi']) >= max(int(ah['a1_hi']), int(ah['b0_hi']))):
            return f'A1B0_HULL does not cover union: {ah}'
        # 16. M3: det aug factor 4 for (ia=1, dl=1) vs (ia=0, dl=1)
        da = d.get('DET_AUG_4')
        if da is None:
            return 'missing DET_AUG_4'
        if int(da['ia1_dl1']) != 1 or int(da['ia0_dl1']) != 0:
            return f'DET_AUG_4 wrong: {da}'
        # 17. M3: N1 refuse (return 0)
        n1 = d.get('N1_REFUSE')
        if n1 is None:
            return 'missing N1_REFUSE'
        if int(n1['ret']) != 0:
            return f'N1_REFUSE wrong: {n1}'
        # 18. M3: M2 counters incremented
        m2 = d.get('M2_COUNTERS')
        if m2 is None:
            return 'missing M2_COUNTERS'
        if int(m2['unset_d']) <= 0 or int(m2['guard_d']) <= 0:
            return f'M2_COUNTERS wrong: {m2}'
        return None

    def test_exact_oracles_pass(self):
        r = subprocess.run([self.exe['plain'], 'selftest_pm'], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        err = self.verify_pm_output(r.stdout)
        self.assertIsNone(err, r.stdout)

    def test_pm_mutants_die(self):
        for name in self.MUTANTS:
            r = subprocess.run([self.exe[name], 'selftest_pm'], capture_output=True, text=True, timeout=60)
            killed = (r.returncode != 0) or (self.verify_pm_output(r.stdout) is not None)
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
                ' pm_b1_ed_prep_fail=0 pm_b1_cp_prep_fail=0'
                ' pm_ed_calls=12 pm_cp_calls=5'
                ' pm_tail_resets=9 pm_tail_builds=3 pm_tail_parts=8 pm_tail_parts_ok=6'
                ' pm_parent=12 pm_child=34 pm_fast_dead=15'
                ' pm_ed_dead=4 pm_force_hit=1 pm_cp_dead=2 pm_ep_dead=7 pm_am_dead=3'
                ' pm_window_skipped=20 pm_res_window_skipped=11 pm_neg_check=-3 leaf_factored_rejects=0')
        got = q_search.parse_research_counters(line)
        self.assertEqual((got['pm_b1_ed_prep_fail'], got['pm_b1_cp_prep_fail']), (0, 0))
        self.assertEqual((got['pm_ed_calls'], got['pm_cp_calls']), (12, 5))
        self.assertEqual(got['pm_neg_check'], -3)
        self.assertEqual(got['pm_tail_resets'], 9)
        self.assertEqual((got['pm_tail_builds'], got['pm_tail_parts'], got['pm_tail_parts_ok']), (3, 8, 6))
        self.assertEqual((got['pm_ed_dead'], got['pm_force_hit'], got['pm_cp_dead'],
                          got['pm_ep_dead'], got['pm_am_dead']), (4, 1, 2, 7, 3))
        self.assertEqual((got['pm_window_skipped'], got['pm_res_window_skipped']), (20, 11))
        self.assertEqual(got['en_exact_refuse'], 1)


if __name__ == '__main__':
    unittest.main()
