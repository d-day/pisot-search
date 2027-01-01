"""ENUM_Q_TZ_EXACT: the exact re-decision of enum_q's Toeplitz rejection (A.6 review, finding 1).

  python3 -m unittest analysis.test_tz_exact -v        (needs gcc; about 10 s, most of it compiling)

Design and proof: docs/reviews/elbowroom_A6_tz_exact_design.md. What this file checks:

- (a) exact arithmetic: tzx_power_sums and tzx_form_negative agree with Python integers and Fractions
      on random prefixes, on full-width limbs and on vectors chosen to make the form nearly cancel;
      the power sums also agree with the roots of a real lift;
- (b) the threshold: at n = 1 with L = 2*10^9 (a synthetic L, above the command line's 100000) the
      float test keeps a prefix with alpha = 1 + 8e-12 that the exact form proves infeasible;
      alpha = 1 exactly and alpha < 1 are never proven;
- (c) fail open: a non-finite trial vector, stored moments that differ from the checked ones, an
      overflowing prefix and n > t all keep the node and count why; the infeasible prefix with E_1 = 21
      is confirmed with F = -54 and kept with a vector that gives F = 48; a node kept after a rejection
      proposal leaves no Levinson state for its children (tz_ok_ cleared, no proposal, no product use);
- (d) the switch: unset, empty, "0" and "2" give the same bytes as before; "1" gives the same
      solutions and node counts on small cells, with every rejection confirmed (measured, not proven);
- (e) disagreement: in a patched copy whose float test rejects positive definite prefixes (as an
      unbounded inherited error could), the default binary loses nodes; with the switch on every
      such rejection is refused and the run equals the unpatched one;
- (f) the pipeline treats the switch as a research switch (proof work refuses it) and keeps its counters.

Only the Python standard library is used. The whole file skips without gcc.
"""
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from math import comb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'muse-resume', 'pipeline', 'enum_q.c')
CC = shutil.which('gcc')
sys.path.insert(0, os.path.join(ROOT, 'muse-resume', 'pipeline'))
SWITCH = 'ENUM_Q_TZ_EXACT'
TZ_NAME = re.compile(r' tz_exact[a-z_]*=\d+')

DRIVER = r'''
#define main enum_q_main
#include "%(src)s"
#undef main
static void p128(__int128 v){
  char b[48]; int i=47; b[i]=0; unsigned __int128 a = v<0 ? -(unsigned __int128)v : (unsigned __int128)v;
  do { b[--i] = (char)('0' + (int)(a %% 10)); a /= 10; } while(a);
  if(v<0) b[--i]='-';
  fputs(b+i, stdout);
}
static void setup(int tt, long long LL){
  t = tt; L = (int)LL;
  for(int i=0;i<64;i++){ ibinom_[i][0]=ibinom_[i][i]=1; binom_[i][0]=binom_[i][i]=1.0;
    for(int j=1;j<i;j++){ ibinom_[i][j]=ibinom_[i-1][j-1]+ibinom_[i-1][j]; binom_[i][j]=binom_[i-1][j-1]+binom_[i-1][j]; } }
  ipowL_[0]=1;
  for(int i=1;i<64;i++){
    long double nx=(long double)ipowL_[i-1]*(long double)LL;
    ipowL_[i]=(ipowL_[i-1]!=0 && nx<1e34L) ? ipowL_[i-1]*(__int128)LL : 0;
  }
  for(int i=0;i<64;i++) ipowL_ld_[i] = ipowL_[i] ? i128_ld(ipowL_[i]) : 0.0L;
  E_[0]=LL;
}
int main(void){
  char op[8]; int tt, n; long long LL;
  while(scanf("%%7s %%d %%lld %%d", op, &tt, &LL, &n) == 4){
    setup(tt, LL);
    for(int i=1;i<=n;i++) if(scanf("%%lld", &E_[i]) != 1) return 3;
    __int128 A[64], S[64];
    // X and M call the wrapper directly, so for n > t the driver must not run tzx_power_sums first
    // (it would read ibinom_ rows below zero); the wrapper's own guard is what is under test.
    int ok = ((op[0]=='X' || op[0]=='M') && n > tt) ? 0 : tzx_power_sums(n, A, S);
    if(op[0]=='S'){                                  // checked power sums
      if(!ok){ puts("OVF"); continue; }
      for(int i=0;i<=n;i++){ p128(S[i]); putchar(i<n?' ':'\n'); }
    } else if(op[0]=='F'){                            // sign of the integer form
      long long v[64];
      for(int i=0;i<=n;i++) if(scanf("%%lld", &v[i]) != 1) return 3;
      if(!ok){ puts("OVF"); continue; }
      printf("%%d\n", tzx_form_negative(n, v, S));
    } else if(op[0]=='X' || op[0]=='M'){              // full re-decision; M corrupts a stored moment
      long double w[64];
      for(int i=0;i<=n;i++) if(scanf("%%Lf", &w[i]) != 1) return 3;
      for(int i=0;i<=n;i++){ AZ_[i] = ok ? A[i] : 0; SZ_[i] = ok ? S[i] : 0; }
      if(op[0]=='M') SZ_[n] += 1;
      long long c0=tz_exact_confirm, k0=tz_exact_keep, z0=tz_exact_nonneg, g0=tz_exact_guard, m0=tz_exact_mismatch;
      int r = tz_exact_infeasible(n, w);
      printf("%%d %%lld %%lld %%lld %%lld %%lld\n", r, tz_exact_confirm-c0, tz_exact_keep-k0,
             tz_exact_nonneg-z0, tz_exact_guard-g0, tz_exact_mismatch-m0);
    } else if(op[0]=='V'){                            // the float decision at level 1, then the exact one
      AZ_[0]=LL; az_ld_[0]=(long double)LL; SZ_[0]=(__int128)2*tt; sz_ld_[0]=(long double)(2*tt);
      vb_c_[0]=2.0L*tt; vb_phi_[0][0]=1.0L; vb_beta_[0]=2.0L*tt; vb_ok_[0]=1; tz_ok_[0]=1;
      __int128 azb, sb;
      if(!vb_prepare(1, E_[1], &azb, &sb)){ puts("NOPREP"); continue; }
      vb_set_moment(1, E_[1], azb, sb);
      tz_exact_on = 0; int f = vb_levinson(1);
      long double al = vb_c_[1]/vb_c_[0], w[2] = { -al, 1.0L };
      int x = tz_exact_infeasible(1, w);
      tz_ok_[0]=1; tz_exact_on = 1; int both = vb_levinson(1);
      printf("%%d %%d %%d\n", f, x, both);
    } else if(op[0]=='T'){                            // Levinson state after a kept node (n = 2, E_[1], E_[2] read above)
      long long sib; long double fake;                // a valid sibling's E_1; a wrong float c_1 for the kept node
      if(scanf("%%lld %%Lf", &sib, &fake) != 2) return 3;
      long long keepE1 = E_[1], childE2 = E_[2];
      AZ_[0]=LL; az_ld_[0]=(long double)LL; SZ_[0]=(__int128)2*tt; sz_ld_[0]=(long double)(2*tt);
      vb_c_[0]=2.0L*tt; vb_phi_[0][0]=1.0L; vb_beta_[0]=2.0L*tt; vb_ok_[0]=1; tz_ok_[0]=1;
      tz_exact_on = 1;
      __int128 azb, sb;
      E_[1]=sib;                                      // sibling 1: the float test passes, Levinson state is stored
      if(!vb_prepare(1, sib, &azb, &sb)){ puts("NOPREP"); continue; }
      vb_set_moment(1, sib, azb, sb);
      int r_sib = vb_levinson(1), ok_sib = tz_ok_[1];
      E_[1]=keepE1;                                   // sibling 2: float rejects (wrong c_1), exact keeps
      if(!vb_prepare(1, keepE1, &azb, &sb)){ puts("NOPREP"); continue; }
      vb_set_moment(1, keepE1, azb, sb);
      int ok_set = tz_ok_[1];                         // vb_set_moment must have cleared the sibling's flag
      vb_c_[1] = fake;
      long long k0=tz_exact_keep, z0=tz_exact_nonneg, c0=tz_exact_calls;
      int r_keep = vb_levinson(1), ok_keep = tz_ok_[1];
      long long kd=tz_exact_keep-k0, zd=tz_exact_nonneg-z0, cd=tz_exact_calls-c0;
      E_[2]=childE2;                                  // child of the kept node
      if(!vb_prepare(2, childE2, &azb, &sb)){ puts("NOPREP"); continue; }
      vb_set_moment(2, childE2, azb, sb);
      long long c1=tz_exact_calls;
      int r_child = vb_levinson(2), ok_child = tz_ok_[2];
      printf("%%d %%d %%d %%d %%d %%lld %%lld %%lld %%d %%d %%lld\n", r_sib, ok_sib, ok_set, r_keep, ok_keep,
             cd, kd, zd, r_child, ok_child, tz_exact_calls-c1);
    } else return 4;
  }
  return 0;
}
'''

# (e) a patched copy: with TZX_TEST_BUMP set, a float 1 - alpha^2 in [1e-6, 1e-3) is turned into a
# rejection. Those prefixes are positive definite (and the unpatched code keeps them with the Levinson
# bounds off), so the exact re-decision must refuse every one of them.
BUMP_OLD = '  if(om < -1e-9L){\n    if(__builtin_expect(!tz_exact_on,1)) return 1;\n'
# The driver build only: two zero rows sit in front of ibinom_, so that a read of ibinom_[-2] (the n > t case
# the wrapper must refuse before it reaches tzx_power_sums) returns 0 instead of whatever precedes the array.
PAD_OLD = '__int128 ibinom_[64][64];'
PAD_NEW = 'struct { __int128 pad[2][64]; __int128 m[64][64]; } ibinom_pad_s_;\n#define ibinom_ (ibinom_pad_s_.m)'
BUMP_NEW = ('  { static int b=-1; if(b<0){ const char *e=getenv("TZX_TEST_BUMP"); b=(e && e[0]=='
            "'1'); }\n"
            '    if(b && om >= 1e-6L && om < 1e-3L) om = -2e-9L; }\n') + BUMP_OLD

CELLS = (('A0', '7 3 23 2'), ('B1', '8 3 27 2'), ('A1B0', '8 3 27 2'))
BUMP_CELL = ('A1', '8 4 27 2')     # 5 float values of 1 - alpha^2 in [1e-6, 1e-3)


def h_low_coeffs(t, E, n):
    """[z^0..z^n] of H = sum_k (-1)^k E_k z^k (z+1)^(2(t-k)), by polynomial multiplication."""
    out = [0] * (n + 1)
    for k in range(min(n, len(E) - 1) + 1):
        poly = [1]
        for _ in range(2 * (t - k)):
            poly = [(poly[i] if i < len(poly) else 0) + (poly[i - 1] if i else 0)
                    for i in range(min(len(poly) + 1, n + 1))]
        for i, c in enumerate(poly):
            if i + k <= n:
                out[i + k] += (-1) ** k * E[k] * c
    return out


def power_sums(t, L, E, n):
    """S_m = L^m c_m as exact integers, by Newton's identities in Fractions on the monic H / L."""
    a = [Fraction(c, L) for c in h_low_coeffs(t, E, n)]
    p = [Fraction(2 * t)]
    for m in range(1, n + 1):
        p.append(-m * a[m] - sum(a[i] * p[m - i] for i in range(1, m)))
    S = [p[m] * L ** m for m in range(n + 1)]
    assert all(s.denominator == 1 for s in S)
    return [int(s) for s in S]


def form(L, S, v):
    n = len(S) - 1
    return sum(v[i] * v[j] * S[abs(i - j)] * L ** (n - abs(i - j)) for i in range(n + 1) for j in range(n + 1))


def levinson_exact(L, S):
    """Exact monic Phi_n (Fractions) and the pivots beta_0..beta_n; stops at a zero pivot."""
    n = len(S) - 1
    c = [Fraction(S[m], L ** m) for m in range(n + 1)]
    phi, beta = [Fraction(1)], [c[0]]
    for k in range(n):
        if beta[-1] == 0:
            return None, beta
        al = sum(phi[i] * c[i + 1] for i in range(k + 1)) / beta[-1]
        new = [Fraction(0)] + phi
        for i in range(k + 1):
            new[i] -= al * phi[k - i]
        phi = new
        beta.append(beta[-1] * (1 - al * al))
    return phi, beta


@unittest.skipUnless(CC, 'gcc not found')
class TzExact(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        d = cls.tmp.name
        with open(SRC, 'rb') as fh:
            src = fh.read().decode().replace('\r\n', '\n')
        assert src.count(BUMP_OLD) == 1 and src.count(PAD_OLD) == 1
        paths = {'plain': os.path.join(d, 'plain.c'), 'bump': os.path.join(d, 'bump.c'),
                 'driver': os.path.join(d, 'driver.c')}
        padded = os.path.join(d, 'padded.c')
        with open(paths['plain'], 'w', newline='\n') as fh:
            fh.write(src)
        with open(padded, 'w', newline='\n') as fh:
            fh.write(src.replace(PAD_OLD, PAD_NEW))
        with open(paths['bump'], 'w', newline='\n') as fh:
            fh.write(src.replace(BUMP_OLD, BUMP_NEW))
        with open(paths['driver'], 'w', newline='\n') as fh:
            fh.write(DRIVER % {'src': padded.replace('\\', '/')})
        cls.exe, builds = {}, []
        for name, path in paths.items():
            cls.exe[name] = os.path.join(d, 'tz_' + name)
            # -O1 and -O0 keep the file near ten seconds: -O2 alone takes about that long to compile.
            # plain and bump share one level, so (e) compares like with like.
            builds.append(subprocess.Popen([CC, '-O0' if name == 'driver' else '-O1', '-o', cls.exe[name],
                                            path, '-lm']))
        assert all(b.wait() == 0 for b in builds), 'enum_q did not build'

    def drive(self, lines):
        r = subprocess.run([self.exe['driver']], input='\n'.join(lines) + '\n', capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout.split('\n')[:-1]
        self.assertEqual(len(out), len(lines))
        return out

    def run_q(self, exe, mode, args, **env):
        full = {k: v for k, v in os.environ.items() if not k.startswith(('ENUM_Q_', 'TZX_'))}
        full.update(env, ENUM_Q_MODE=mode)
        r = subprocess.run([self.exe[exe], *args.split()], capture_output=True, text=True, env=full, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        err = re.sub(r' elapsed=\d+', '', r.stderr)
        return r.stdout, err, {k: int(v) for k, v in re.findall(r' (\w+)=(-?\d+)', err)}

    # ---- (a) exact arithmetic ----
    def random_prefix(self, rng):
        t = rng.randint(2, 30)
        L = rng.choice([1, 2, 3, 7, 10 ** rng.randint(1, 5)])
        n = rng.randint(1, min(t, 12 if L > 100 else t))
        # near the real range (E_k about L C(t,k) 2^k for roots near 2), and sometimes far outside it
        wild = rng.random() < 0.3
        E = [L] + [max(1, int(L * comb(t, k) * 2 ** k * (rng.uniform(0.2, 3.0) if wild else rng.uniform(0.9, 1.1))))
                   for k in range(1, n + 1)]
        return t, L, n, E

    def test_a_power_sums(self):
        rng = random.Random(20261231)
        cases = [self.random_prefix(rng) for _ in range(120)]
        out = self.drive(['S %d %d %d %s' % (t, L, n, ' '.join(map(str, E[1:]))) for t, L, n, E in cases])
        ovf = 0
        for (t, L, n, E), line in zip(cases, out):
            want = power_sums(t, L, E, n)
            if line == 'OVF':
                ovf += 1
                # an overflow report is allowed only when some exact quantity is really large
                self.assertGreater(max(abs(s) * L ** (n - m) for m, s in enumerate(want)), 2 ** 100, (t, L, n))
                continue
            self.assertEqual([int(x) for x in line.split()], want, (t, L, n, E))
        self.assertLess(ovf, 60)

    def test_a_power_sums_of_a_real_lift(self):
        # Q = (y-1)(y-2)(y-3), L = 1: the six unit roots solve z + 1/z = y - 2.
        import cmath
        t, L, E = 3, 1, [1, 6, 11, 6]
        roots = []
        for y in (1, 2, 3):
            th = cmath.acos((y - 2) / 2)
            roots += [cmath.exp(1j * th), cmath.exp(-1j * th)]
        out = self.drive(['S 3 1 3 6 11 6'])[0].split()
        for m in range(4):
            self.assertAlmostEqual(sum(z ** m for z in roots).real, int(out[m]), places=9)
        self.assertEqual([int(x) for x in out], power_sums(t, L, E, 3))

    def test_a_form_sign(self):
        rng = random.Random(7)
        cases, lines = [], []
        for _ in range(150):
            t, L, n, E = self.random_prefix(rng)
            S = power_sums(t, L, E, n)
            kind = rng.randrange(4)
            if kind == 0:                                  # full-width limbs
                v = [rng.choice([-1, 1]) * (2 ** 60 - 1 - rng.randrange(3)) for _ in range(n + 1)]
            elif kind == 1:                                # random sizes
                v = [rng.randint(-2 ** rng.randint(1, 59), 2 ** rng.randint(1, 59)) for _ in range(n + 1)]
            else:                                          # the rounded exact Phi_n: the form nearly cancels
                phi, _ = levinson_exact(L, S)
                if phi is None or max(abs(x) for x in phi) >= 2 ** 40:
                    v = [rng.randint(-9, 9) for _ in range(n)] + [1]
                else:
                    sh = 2 ** rng.choice([0, 8, 19])
                    v = [round(x * sh) for x in phi]
            cases.append((L, S, v))
            lines.append('F %d %d %d %s %s' % (t, L, n, ' '.join(map(str, E[1:])), ' '.join(map(str, v))))
        out = self.drive(lines)
        seen = {'0': 0, '1': 0}
        for (L, S, v), got in zip(cases, out):
            if got == 'OVF':
                continue
            self.assertEqual(got, '1' if form(L, S, v) < 0 else '0', (L, S, v))
            seen[got] += 1
        self.assertGreater(seen['0'], 20)
        self.assertGreater(seen['1'], 20)
        # out-of-range and zero vectors are undecided, never "negative"
        self.assertEqual(self.drive(['F 5 1 1 21 %d 1' % 2 ** 60, 'F 5 1 1 21 0 0']), ['-1', '-1'])

    # ---- (b) the threshold ----
    def test_b_threshold_at_level_one(self):
        # c_1 = E_1/L - 2t, alpha_0 = c_1/(2t). L = 2*10^9, t = 30: E_1 = 4tL + j gives alpha = 1 + j/(1.2e11).
        t, L = 30, 2 * 10 ** 9
        base = 4 * t * L
        out = self.drive(['V %d %d 1 %d' % (t, L, base + j) for j in (1, 0, -1, 20000)])
        # (float decision, exact decision, float decision confirmed with the switch on)
        self.assertEqual(out[0], '0 1 0')   # 1 - alpha^2 = -1.7e-11: float keeps, exact proves infeasible
        self.assertEqual(out[1], '0 0 0')   # alpha = 1: the form is exactly 0, which proves nothing
        self.assertEqual(out[2], '0 0 0')   # alpha < 1: positive definite
        self.assertEqual(out[3], '1 1 1')   # 1 - alpha^2 = -3.3e-7: float proposes, exact confirms
        for j in (1, 0, -1):
            S = power_sums(t, L, [L, base + j], 1)
            self.assertEqual(S[1] ** 2 - (2 * t * L) ** 2 > 0, j > 0)   # det T_1 < 0 exactly when j > 0

    # ---- (c) fail open ----
    def test_c_fail_open(self):
        # E_1 = 21 > 4t = 20 makes the prefix infeasible: S = (10, 11, -13), and v = (1,-2,1) gives
        # F = q_0 S_0 L^2 + q_1 S_1 L + q_2 S_2 = 6*10 + (-8)*11 + 2*(-13) = -54 < 0, a certificate.
        t, L, E = 5, 1, [1, 21, 190]
        S = power_sums(t, L, E, 2)
        self.assertEqual(S, [10, 11, -13])
        self.assertEqual(form(L, S, [1, -2, 1]), -54)
        self.assertEqual(form(L, S, [1, 1, 1]), 48)      # a vector that is no certificate for the same prefix
        inf = '5 1 2 21 190 1 -2 1'
        notcert = '5 1 2 21 190 1 1 1'
        good = '5 1 1 21 -1 1'             # level 1, v = (-1, 1): 2*10 - 2*11 < 0
        # t = n = 3, L = 1, E = (1, 10^15, 0, 0): every power of L is available, and the third Newton sum
        # S_3 contains A_1 S_2 of about 10^45, past 2^127. The overflow check alone must stop this.
        ovf = 'X 3 1 3 1000000000000000 0 0 1 -2 1 1'
        out = self.drive(['X ' + good, 'M ' + good, 'X 5 1 1 21 nan 1', 'X 5 1 1 21 inf 1', 'X 5 1 1 21 0 0',
                          'X 5 1 1 19 -1 1', 'X 30 100000 30 ' + ' '.join(['9' * 18] * 30) + ' 1' * 31, 'X ' + inf,
                          'X ' + notcert, ovf, 'X 3 1 3 1000000000000000 0 0 0 0 0 1',
                          'X 2 1 3 1 1 1 1 1 1 1', 'M 2 1 3 1 1 1 1 1 1 1'])
        #                 r confirm keep nonneg guard mismatch
        self.assertEqual(out[0], '1 1 0 0 0 0')
        self.assertEqual(out[1], '0 0 1 0 0 1')     # stored S_n differs from the checked one
        self.assertEqual(out[2], '0 0 1 0 1 0')     # NaN
        self.assertEqual(out[3], '0 0 1 0 1 0')     # infinity
        self.assertEqual(out[4], '0 0 1 0 1 0')     # zero vector
        self.assertEqual(out[5], '0 0 1 1 0 0')     # positive definite prefix
        self.assertEqual(out[6], '0 0 1 0 1 0')     # missing power of L: L^30 is not available
        self.assertEqual(out[7], '1 1 0 0 0 0')     # infeasible prefix, certificate vector: F = -54
        self.assertEqual(out[8], '0 0 1 1 0 0')     # same prefix, vector with F = 48 >= 0: kept
        self.assertEqual(out[9], '0 0 1 0 1 0')     # arithmetic overflow in the Newton sums: one guard, no pruning
        self.assertEqual(out[10], '0 0 1 0 1 0')    # the same overflow with another vector
        self.assertEqual(out[11], '0 0 1 0 1 0')    # n > t (t = 2, n = 3): the wrapper's own guard, no mismatch
        self.assertEqual(out[12], '0 0 1 0 1 0')

    def test_c_no_stale_levinson_state_after_a_keep(self):
        # t = 5, L = 1. Sibling 1 (E_1 = 12) passes the float test and stores Levinson state. Sibling 2
        # (E_1 = 10, true c_1 = 0) gets a wrong float c_1 = 11, so the float test proposes a rejection and
        # the exact form refuses it (kept, nonneg). A child (E_2) of the kept node must not see sibling 1's state.
        # E_2 = 20: stale state would make a proposal (a call). E_2 = 35: stale state would set tz_ok_[2].
        # r_sib ok_sib ok_set r_keep ok_keep | calls keep nonneg | r_child ok_child child_calls
        out = self.drive(['T 5 1 2 10 %d 12 11.0' % e2 for e2 in (20, 35)])
        for line in out:
            self.assertEqual(line, '0 1 0 0 0 1 1 1 0 0 0', line)

    # ---- (d) the switch ----
    def test_d_switch_off_and_on(self):
        for mode, args in CELLS:
            ref = self.run_q('plain', mode, args)
            self.assertNotIn('tz_exact', ref[1])
            for val in (('', '0', '2', 'yes') if mode == CELLS[0][0] else ()):
                self.assertEqual(self.run_q('plain', mode, args, **{SWITCH: val})[:2], ref[:2], (mode, args, val))
            out, err, c = self.run_q('plain', mode, args, **{SWITCH: '1'})
            self.assertEqual(out, ref[0])
            self.assertEqual(c['tz_exact'], 1)
            self.assertGreater(c['tz_exact_calls'], 0)
            self.assertEqual(c['tz_exact_calls'], c['tz_exact_confirm'] + c['tz_exact_keep'])
            self.assertEqual(c['tz_exact_keep'], c['tz_exact_nonneg'] + c['tz_exact_guard'] + c['tz_exact_mismatch'])
            self.assertEqual(c['vb_infeasible'], c['tz_exact_confirm'])
            # measured on these cells: every float rejection is confirmed, so the tree is unchanged
            self.assertEqual(c['tz_exact_keep'], 0, (mode, args))
            self.assertEqual(TZ_NAME.sub('', err), ref[1])

    # ---- (e) float and exact disagree ----
    def test_e_wrong_float_rejections_are_refused(self):
        mode, args = BUMP_CELL
        ref = self.run_q('plain', mode, args)
        bad = self.run_q('bump', mode, args, TZX_TEST_BUMP='1')                  # float decision alone
        self.assertNotEqual(bad[1], ref[1])
        self.assertGreater(bad[2]['vb_infeasible'], ref[2]['vb_infeasible'])
        out, err, c = self.run_q('bump', mode, args, TZX_TEST_BUMP='1', **{SWITCH: '1'})
        self.assertGreater(c['tz_exact_nonneg'], 0)
        self.assertEqual(c['tz_exact_keep'], c['tz_exact_nonneg'])
        self.assertEqual(c['tz_exact_guard'] + c['tz_exact_mismatch'], 0)
        self.assertEqual(out, ref[0])
        self.assertEqual(TZ_NAME.sub('', err), ref[1])                           # the unpatched tree, exactly
        print(f'\n(e) {mode} {args}: {c["tz_exact_nonneg"]} wrong rejections refused, '
              f'{c["tz_exact_confirm"]} confirmed; float alone: nodes {bad[2]["nodes_total"]} vs {ref[2]["nodes_total"]}')


class Pipeline(unittest.TestCase):
    # ---- (f) research switch ----
    def test_f_research_switch(self):
        import q_search
        self.assertIn(SWITCH, q_search.RESEARCH_ENV)
        self.assertEqual(q_search.research_settings({SWITCH: '1'}), SWITCH + '=1')
        for off in ('', '0', '2', ' 1', 'yes'):          # enum_q.c turns it on for exact "1" only
            self.assertEqual(q_search.research_settings({SWITCH: off}), '', repr(off))
        self.assertEqual(q_search.research_settings({}), '')
        line = (' vb_infeasible=7 bank=19 tz_exact=1 tz_exact_calls=9 tz_exact_confirm=7 tz_exact_keep=2'
                ' tz_exact_nonneg=1 tz_exact_guard=1 tz_exact_mismatch=0 leaf_factored_rejects=0')
        got = q_search.parse_research_counters(line)
        self.assertEqual(got, {'tz_exact': 1, 'tz_exact_calls': 9, 'tz_exact_confirm': 7, 'tz_exact_keep': 2,
                               'tz_exact_nonneg': 1, 'tz_exact_guard': 1, 'tz_exact_mismatch': 0})
        self.assertEqual(q_search.research_counter_fields(line, {SWITCH: '1'})['research_counters'], got)
        self.assertNotIn('research_counters', q_search.research_counter_fields(line, {}))


if __name__ == '__main__':
    unittest.main()
