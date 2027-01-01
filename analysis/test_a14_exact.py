"""ENUM_Q_A14_EXACT: the exact re-check of enum_q's derivative-chain guards (issue 940, step 4b).

  python3 -m unittest analysis.test_a14_exact -v        (needs gcc; under 10 s, most of it compiling)

Design and proofs: docs/reviews/A14_exact_guards_design.md. Nothing here runs over a search cell: every
enum_q run is one polynomial with all of its coefficients pinned. What this file checks:

- (a) the four inputs of ASTRA's second review of A.14 (t = 14 to 17, L = 2): level by level,
      a proposal that drops the true coefficient is refused, the widened range equals the exact range
      found with Sturm counts, and each status agrees with the Sturm count;
- (b) the integer boundary: two cubics (L = 144) whose critical value is within 4e-8 of the coefficient.
      Both have three distinct real roots in (0, 4). The default binary drops them; with the switch on
      they are found. A level-2 case with an upper end of m + 5e-8 keeps m. Exact Newton equality, an
      exact double root and a root exactly at 4 are excluded;
- (c) certificates: bad double roots (all wrong, one missing, one repeated) are rebuilt by exact root
      isolation, a parent without k real roots prunes the node, and sizes outside the worked-out limits
      leave the double decision in place and count it as uncertified;
- (d) the switch: unset, empty, "0", "2" and "1 " give the same bytes; "1" prints the counters;
- (e) disagreement: in a patched copy the double code wrongly rejects at each of the sites (range, leaf
      sign, bracket, near 4, gap). The default loses the polynomial; with the switch on every wrong
      rejection is refused and the output equals the unpatched one. Where the processor has AVX2 and
      FMA the patched copy is built with them, so the vector root finder runs too;
- (f) the decision record: analysis/a14_exact_replay.py re-derives every certificate with Python
      integers, and rejects a record with a changed bound;
- (g) the pipeline treats the switch as a research switch (proof work refuses it) and keeps its counters.

Only the Python standard library is used. Tests that need gcc skip without it.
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
from math import ceil, comb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'muse-resume', 'pipeline', 'enum_q.c')
CC = shutil.which('gcc')
sys.path.insert(0, os.path.join(ROOT, 'muse-resume', 'pipeline'))
sys.path.insert(0, os.path.join(ROOT, 'analysis'))
import a14_exact_replay as rp  # noqa: E402

SWITCH = 'ENUM_Q_A14_EXACT'
GOOD, BAD, UND, UNCERT = 1, 2, 3, 4
COUNTER = re.compile(r' (a14x[a-z0-9_]*)=(\d+)')
ELAPSED = re.compile(r' elapsed=\d+')

# ASTRA's inputs: (2x-1)(x-1)(x^2-3x+1)(x^3-5x^2+6x-1)(x^5-9x^4+28x^3-35x^2+15x-1) times the extra factors.
BASE = ([2, -1], [1, -1], [1, -3, 1], [1, -5, 6, -1], [1, -9, 28, -35, 15, -1])
EXTRA = {14: ([1, -4, 2],), 15: ([1, -6, 9, -1],), 16: ([1, -8, 20, -16, 2],), 17: ([1, -4, 2], [1, -6, 9, -1])}
# Cubics L x^3 - E1 x^2 + E2 x - E3 found by search: (L, E1, E2, E3, side). 'lo': E3 is the smallest
# allowed value and the local minimum is above -1e-7; 'hi': the largest, local maximum below 1e-7.
CUBICS = ((144, 809, 1275, 377, 'lo'), (144, 487, 309, 55, 'hi'), (169, 1253, 2646, 1154, 'lo'), (169, 775, 734, 198, 'hi'))

DRIVER = r'''
#define main enum_q_main
#include "%(src)s"
#undef main
static double roots_[40][64];
static void drv_base(int n, __int128 *ew, __int128 *au){   // as rec() has them: EW_n = ew -/+ E_n, AU_n = au + E_n
  __int128 e = 0, a = 0;
  for(int i=0;i<n;i++){
    __int128 tw = ibinom_[t-i][n-i] * ipow4_[n-i] * (__int128)E_[i], tu = ibinom_[t-i][n-i] * ipow2_[n-i] * (__int128)E_[i];
    if(i&1){ e -= tw; a -= tu; } else { e += tw; a += tu; }
  }
  *ew = e; *au = (n & 1) ? -a : a;
}
static void drv_set(int n, long long E){             // the candidate E at level n: E_n, EW_n and AU_n
  __int128 e, a; drv_base(n, &e, &a);
  E_[n] = E; EW_[n] = e + ((n & 1) ? -(__int128)E : (__int128)E); AU_[n] = a + (__int128)E;
}
int main(int argc, char **argv){
  if(argc > 1) return enum_q_main(argc, argv);       // the unpatched enum_q itself
  char op[8];
  while(scanf("%%7s", op) == 1){
    if(op[0]=='T'){                                  // T t L
      int tt; long long LL;
      if(scanf("%%d %%lld", &tt, &LL) != 2) return 3;
      t = tt; L = (int)LL; E_[0] = LL; EW_[0] = LL; AU_[0] = LL;
      for(int i=0;i<64;i++){ ibinom_[i][0]=ibinom_[i][i]=1; for(int j=1;j<i;j++) ibinom_[i][j]=ibinom_[i-1][j-1]+ibinom_[i-1][j]; }
      ipow4_[0]=1; ipow2_[0]=1; pow2_[0]=1.0;
      for(int i=1;i<60;i++){ ipow4_[i]=ipow4_[i-1]*4; ipow2_[i]=ipow2_[i-1]*2; pow2_[i]=pow2_[i-1]*2.0; }
      memset(a14x_lv, 0, sizeof a14x_lv);
    } else if(op[0]=='m'){                           // m mode trace_k fixed_factor
      if(scanf("%%d %%d %%d", &mode, &trace_k, &smode) != 3) return 3;
    } else if(op[0]=='g'){                           // g file: the decision record, every line
      char path[512];
      if(scanf("%%511s", path) != 1) return 3;
      a14x_log = fopen(path, "a"); a14x_log_all = 1;
      if(!a14x_log) return 5;
    } else if(op[0]=='y'){                           // y n: EW_j and AU_j for j <= n from E_1..E_n
      int n; if(scanf("%%d", &n) != 1) return 3;
      for(int j=1;j<=n;j++) drv_set(j, E_[j]);
    } else if(op[0]=='a'){                           // a x q: AM-GM, x^t < q t^t L^(t-1)
      long long x, q; if(scanf("%%lld %%lld", &x, &q) != 2) return 3;
      printf("%%d\n", a14x_amgm_lt((__int128)x, q));
    } else if(op[0]=='e'){                           // e E1 q0 q4: site e1 on the slice E1
      long long e1; double q0, q4; if(scanf("%%lld %%lf %%lf", &e1, &q0, &q4) != 3) return 3;
      drv_set(1, e1); printf("%%d\n", a14x_e1_chk(e1, q0, q4));
    } else if(op[0]=='b'){                           // b g q: the start of the E_1 loop
      long long g, q; if(scanf("%%lld %%lld", &g, &q) != 2) return 3;
      printf("%%lld\n", a14x_e1_base(g, q));
    } else if(op[0]=='f'){                           // f E1 is_A delta: the proposal F0 <= 0
      long long e1; int ia, dl; if(scanf("%%lld %%d %%d", &e1, &ia, &dl) != 3) return 3;
      drv_set(1, e1); cur_F0 = -1.0;
      int r = a14x_f0_nonpos(e1, ia, dl);
      printf("%%d %%.17g\n", r, cur_F0);
    } else if(op[0]=='o'){                           // o E1 is_A delta base q0 q4 qfA: the floors from F0
      long long e1; int ia, dl; double base;
      if(scanf("%%lld %%d %%d %%lf %%lf %%lf %%lf", &e1, &ia, &dl, &base, &cur_q0_floor, &cur_q4_floor, &cur_qfA) != 7) return 3;
      drv_set(1, e1);
      int r = a14x_floors(ia, dl, e1, base);
      printf("%%d %%.0f %%.0f %%.0f\n", r, cur_q0_floor, cur_q4_floor, cur_qfA);
    } else if(op[0]=='p'){                           // p n E w4 q: site prod
      int n, w4; long long E; double q; if(scanf("%%d %%lld %%d %%lf", &n, &E, &w4, &q) != 4) return 3;
      drv_set(n, E); printf("%%d\n", a14x_prod(n, E, w4 ? EW_[n] : (__int128)E, w4, q));
    } else if(op[0]=='w'){                           // w n E: site wnew
      int n; long long E; if(scanf("%%d %%lld", &n, &E) != 2) return 3;
      drv_set(n, E); printf("%%d\n", a14x_done(A14X_WNEW, n, E, a14x_wnew_gt(n, EW_[n]), 'w', 0));
    } else if(op[0]=='v'){                           // v E: site var (level 2)
      long long E; double V = 0.0, Q = 0.0; if(scanf("%%lld", &E) != 1) return 3;
      drv_set(2, E);
      int r = a14x_var(E, &V, &Q);
      printf("%%d %%.17g %%.17g\n", r, V, Q);
    } else if(op[0]=='u'){                           // u n E: site umag
      int n; long long E; if(scanf("%%d %%lld", &n, &E) != 2) return 3;
      drv_set(n, E); printf("%%d\n", a14x_done(A14X_UMAG, n, E, a14x_umag_gt(n, AU_[n]), 'u', 0));
    } else if(op[0]=='t'){                           // t n E q0 q4: site tail
      int n; long long E; double q0, q4; if(scanf("%%d %%lld %%lf %%lf", &n, &E, &q0, &q4) != 4) return 3;
      drv_set(n, E); printf("%%d\n", a14x_tail(n, E, q0, q4));
    } else if(op[0]=='h'){                           // h n E bit: site whole at an inner level
      int n, bit; long long E; if(scanf("%%d %%lld %%d", &n, &E, &bit) != 3) return 3;
      drv_set(n, E); printf("%%d\n", a14x_whole(n, E, EW_[n], bit));
    } else if(op[0]=='l'){                           // l n Emin Emax ew_max u_mag: site lift, first part
      int n; long long lo, hi; long double ewm; double um; __int128 eb, ab;
      if(scanf("%%d %%lld %%lld %%Lf %%lf", &n, &lo, &hi, &ewm, &um) != 5) return 3;
      drv_base(n, &eb, &ab); u_mag_[n] = um;
      a14x_lift_a(n, eb, ab, ewm, &lo, &hi);
      printf("%%lld %%lld\n", lo, hi);
    } else if(op[0]=='k'){                           // k n Emin Emax req0 req4 q0 q4: site lift, the tail sums
      int n; long long lo, hi; double r0, r4, q0, q4; __int128 eb, ab;
      if(scanf("%%d %%lld %%lld %%lf %%lf %%lf %%lf", &n, &lo, &hi, &r0, &r4, &q0, &q4) != 7) return 3;
      drv_base(n, &eb, &ab); u_tail_[n] = 0.0;
      a14x_lift_b(n, ab, r0, r4, 0.0, 0.0, q0, q4, &lo, &hi);
      printf("%%lld %%lld\n", lo, hi);
    } else if(op[0]=='E'){                           // E m E_1 .. E_m
      int m; if(scanf("%%d", &m) != 1) return 3;
      for(int i=1;i<=m;i++) if(scanf("%%lld", &E_[i]) != 1) return 3;
    } else if(op[0]=='R'){                           // R n fmin fmax root_1 .. root_(n-1)
      int n; long long lo, hi; double hv[64];
      if(scanf("%%d %%lld %%lld", &n, &lo, &hi) != 3) return 3;
      for(int i=0;i<n-1;i++) if(scanf("%%lf", &roots_[n][i]) != 1) return 3;
      for(int i=0;i<n-1;i++){                        // H(root) / L, as rec() has it
        long double x = roots_[n][i], s = 0.0L;
        for(int j=0;j<n;j++) s = s*x + i128_ld(a14x_coef(n, j));
        hv[i] = (double)(s*x/(long double)L);
      }
      int r = a14x_range(n, roots_[n], hv, &lo, &hi);
      printf("%%d %%lld %%lld %%d\n", r, lo, hi, a14x_lv[n].complete);
    } else if(op[0]=='S'){                           // S n E
      int n; long long E; a14x_cert c;
      if(scanf("%%d %%lld", &n, &E) != 2) return 3;
      int st = a14x_status(n, E, &c);
      printf("%%d %%c %%d\n", st, c.kind, c.idx);
    } else if(op[0]=='K'){                           // K n E site
      int n, site; long long E;
      if(scanf("%%d %%lld %%d", &n, &E, &site) != 3) return 3;
      printf("%%d\n", a14x_keep(n, E, site));
    } else if(op[0]=='X'){                           // X n E: the roots a14x_fix_rr gives
      int n; long long E; double rr[64];
      if(scanf("%%d %%lld", &n, &E) != 2) return 3;
      a14x_fix_rr(n, E, rr);
      for(int i=0;i<n;i++) printf("%%.17g%%c", rr[i], i<n-1 ? ' ' : '\n');
    } else if(op[0]=='D'){                           // D n E: a14x_disc_zero and how many primes it used
      int n; long long E; __int128 Q[64];
      if(scanf("%%d %%lld", &n, &E) != 2) return 3;
      for(int j=0;j<n;j++) Q[j] = a14x_coef(n, j);
      Q[n] = (n & 1) ? -(__int128)E : (__int128)E;
      printf("%%d %%d\n", a14x_disc_zero(n, E), a14x_disc_primes(Q, n));
    } else if(op[0]=='C'){ a14x_print_counters(stdout); putchar('\n'); }
    else return 4;
  }
  return 0;
}
'''

# (e) the patched copy: A14X_TEST_FAULT is a bit mask of wrong rejections by the double code.
FAULT = (
    ('static int a14x_on=0, a14x_log_all=0;\n', None, 'static int a14x_fault=0;\n'),
    ('  if(a14x_on && a14x_range(n, roots, hv, &Emin, &Emax)) return;\n',
     '  if(a14x_fault & 1) Emin = Emax + 1;\n', None),                                  # 1: an empty range
    ('        if(!ok_leaf && a14x_on) ok_leaf = a14x_keep(n, E, A14X_LEAF);\n',
     '        if(a14x_fault & 2) ok_leaf = 0;\n', None),                                # 2: the leaf sign test
    ('    int a14x_brk = !ok;\n', '    if(a14x_fault & 4) ok = 0;\n',                   # 4: the bracket test
     '    if(ok && (a14x_fault & 16)) rr[n-1] = 4.0;\n'),                               # 16: a root at 4
    ('    if(!ok && a14x_on){\n', '    if(a14x_fault & 8) ok = 0;\n', None),            # 8: the gap test
    ('    const char *a14e=getenv("ENUM_Q_A14_EXACT");',
     '    { const char *fl=getenv("A14X_TEST_FAULT"); if(fl) a14x_fault = atoi(fl); }\n', None),
    # part 2 (the other double decisions of the chain)
    ('            if(cm_dbl == 0){\n', '            if(a14x_fault & 4096) cm_dbl = 0;\n', None),
    ('              if(__builtin_expect(a14x_on, 0)) cm_cert = a14x_wleaf_mask(E, ew_int, cm, cm_cert);\n',
     '              if(a14x_fault & 4096) cm_cert = 0;\n', None),                       # 4096: the leaf's whole bound
    ('    long double ewb_ld = i128_ld(ew_base);\n', '    if(a14x_fault & 8192) ew_max_ld = 0.5L;\n', None),   # 8192: lifted cap
    ('      if(n >= 3 && __builtin_expect(a14x_x, 0))\n',
     '      if(a14x_fault & 16384) ph2_base -= 1e9;\n', None),                          # 16384: lifted and inner tail sum
    ('  if(a14x_on) e1_amgm_base = a14x_e1_base(e1_amgm_base, (long long)base_q_floor);\n',
     '  if(a14x_fault & 65536) e1_amgm_base = elo[1] + 5;\n', None),                    # 65536: the start of the E_1 loop
    ('      if(a14x_on && a14x_floors(is_A, delta, E1, base_q_floor)) continue;',      # 262144: the floors from F0
     '      if(a14x_fault & 262144){ if(mode==MODE_B1 || mode==MODE_A1) cur_q0_floor += 1.0e6;'
     ' if(mode==MODE_A0 || mode==MODE_A1) cur_q4_floor += 1.0e6; if(mode==MODE_A1B0) cur_qfA += 1.0e6; }\n', None),
)
# More wrong rejections: (bit, the double test, ...). Each test gets "|| (a14x_fault & bit)".
FAULT_OR = (
    (32, 'Q0_max < cur_qfA - 1e-12', 'Q0_max < 2.0 - 1e-12', 'Q0_max < cur_q0_floor - 1e-12'),        # |Q(0)| product
    (64, 'Ewn > ewn_cap'),                                                                              # Newton for w
    (128, 'Q4_max < cur_qfA - 1e-12', 'Q4_max < 2.0 - 1e-12', 'Q4_max < cur_q4_floor - 1e-12'),       # Q(4) product
    (256, 'V <= 1e-12 || Qsum <= 1e-12'),                                                               # V and Qsum
    (512, 'abs_au > u_mag_[n] + 1e-6'),                                                                 # |AU_n|
    (1024, 'ph2 + u_tail_[n] < req_A1 || ph4 + u_tail_[n] < req_A1',
     'ph2 + u_tail_[n] < req_B0 || ph4 + u_tail_[n] < req_B0', 'ph2 + u_tail_[n] < req0 || ph4 + u_tail_[n] < req4'),
    (2048, 'calc_whole_lb(1, 1, log_disc_use, Q0_max, Q4_max) > thresh4',                               # whole, inner
     'calc_whole_lb(0, 0, log_disc_use, Q0_max, Q4_max) > thresh4'),
    ('(n < t ? 2048 : 4096)', 'lb > cur_F0 * margin'),
    (4096, 'lb2 > cur_F0 * (1.0 + 1e-7) + 1e-10'),                                                      # whole, leaf
    (32768, 'E1 < e1_min_f0 || EW_[1] < ew1_min_f0', 'EW_[1] < e1_amgm_base',                           # AM-GM on E_1
     'E1 < e1_min_A1 || EW_[1] < e1_min_A1', 'E1 < e1_min_B0 || EW_[1] < e1_min_B0'),
    (131072, 'cur_F0 <= 0.0'),                                                                          # F0 <= 0
)
# bit -> the site whose counter must show the refusal
FAULT_SITE = {32: 'prod', 64: 'wnew', 128: 'prod', 256: 'var', 512: 'umag', 1024: 'tail', 2048: 'whole', 4096: 'wleaf',
              8192: 'lift', 16384: 'lift', 32768: 'e1', 65536: 'e1', 131072: 'f0', 262144: 'f0'}


def fault_source(src):
    """The patched copy of enum_q.c for (e): every pattern must be in the source exactly once."""
    for old, before, after in FAULT:
        assert src.count(old) == 1, old
        src = src.replace(old, (before or '') + old + (after or ''))
    for bit, *tests in FAULT_OR:
        for old in tests:
            assert src.count(old) == 1, old
            src = src.replace(old, f'({old} || (a14x_fault & {bit}))')
    return src


def mul(a, b):
    r = [0] * (len(a) + len(b) - 1)
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            r[i + j] += x * y
    return r


def fixture(t):
    q = [1]
    for f in BASE + EXTRA[t]:
        q = mul(q, f)
    assert len(q) == t + 1 and q[0] == 2 and all((-1) ** i * c > 0 for i, c in enumerate(q))
    return [abs(c) for c in q[1:]]                    # E_1 .. E_t, L = 2


def chain_roots(t, L, E, kmax, bits=60):
    """Roots of G_1 .. G_kmax as floats, by bisection with exact signs. Each G_k must have k distinct
    real roots in (0, 4); the roots of G_(k-1) separate those of G_k."""
    one = 1 << bits

    def sign(p, num):                                 # sign of p(num / 2^bits)
        v = 0
        for i, c in enumerate(p):
            v = v * num + (c << (bits * i))
        return (v > 0) - (v < 0)

    out = {1: [(E[0] * one) // (t * L)]}
    for k in range(2, kmax + 1):
        p = rp.coefs(t, L, E, k)
        pts = [0] + out[k - 1] + [4 * one]
        rs = []
        for a, b in zip(pts, pts[1:]):
            sa = sign(p, a)
            assert sa and sign(p, b) == -sa, (t, k)
            while b - a > 1:
                m = (a + b) // 2
                if sign(p, m) == sa:
                    a = m
                else:
                    b = m
            rs.append(a)
        out[k] = rs
    return {k: [v / one for v in rs] for k, rs in out.items()}


def exact_range(t, L, pre, n, e):
    """The integers E_n for which G_n has n distinct real roots in (0, 4): an interval around e."""
    assert rp.valid(t, L, pre, n, e)
    ends = []
    for d in (-1, 1):
        ok, step = e, 1
        while rp.valid(t, L, pre, n, ok + d * step):
            ok += d * step
            step *= 2
        bad = ok + d * step
        while abs(bad - ok) > 1:
            m = (ok + bad) // 2
            if rp.valid(t, L, pre, n, m):
                ok = m
            else:
                bad = m
        ends.append(ok)
    return ends


def vector_flags():
    try:
        with open('/proc/cpuinfo') as fh:
            flags = fh.read().split()
    except OSError:
        return []
    return ['-mavx2', '-mfma'] if 'avx2' in flags and 'fma' in flags else []


def build(src, out, extra=()):
    return subprocess.Popen([CC, '-O0', '-fno-math-errno', *extra, '-o', out, src, '-lm'],
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


@unittest.skipUnless(CC, 'gcc not found')
class A14Exact(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        d = cls.tmp.name
        with open(SRC, 'rb') as fh:
            src = fh.read().decode().replace('\r\n', '\n')
        fault = fault_source(src)
        texts = {'src': src, 'fault': fault, 'plain': DRIVER % {'src': os.path.join(d, 'src.c').replace('\\', '/')}}
        for name, text in texts.items():
            with open(os.path.join(d, name + '.c'), 'w', newline='\n') as fh:
                fh.write(text)
        # two builds side by side: 'plain' is the unpatched source plus the driver, 'fault' the patched copy
        cls.vector = vector_flags()
        procs = {name: build(os.path.join(d, name + '.c'), os.path.join(d, name), cls.vector if name == 'fault' else ())
                 for name in ('plain', 'fault')}
        for name, p in procs.items():
            err = p.communicate()[1].decode()
            assert p.returncode == 0, err[-2000:]
        cls.dir = d
        cls.fix = {t: fixture(t) for t in EXTRA}

    # ---- helpers ----
    def drive(self, lines):
        r = subprocess.run([os.path.join(self.dir, 'plain')], input='\n'.join(lines) + '\n',
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        return r.stdout.splitlines()

    def run_q(self, exe, t, L, E, ceiling=None, **env):
        """One pinned polynomial, RAW mode. Returns (stdout, stderr without elapsed, counters)."""
        full = {'PATH': os.environ.get('PATH', ''), 'ENUM_Q_MODE': 'RAW'}
        full.update(env)
        cnum, cden = ceiling or (4 * t, 1)
        args = [str(t), str(L), str(cnum), str(cden)] + [str(e) for e in E for _ in (0, 1)]
        r = subprocess.run([os.path.join(self.dir, exe)] + args, capture_output=True, text=True, env=full, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        return r.stdout, ELAPSED.sub('', r.stderr), {k: int(v) for k, v in COUNTER.findall(r.stderr)}

    @staticmethod
    def counters(line):
        return {k: int(v) for k, v in COUNTER.findall(line)}

    # ---- (a) ASTRA's inputs, level by level ----
    def test_a_astra_inputs(self):
        for t, E in self.fix.items():
            roots = chain_roots(t, 2, E, t - 1)
            full = t in (14, 17)                      # the exact range at every level; else the last five
            lines, want = [f'T {t} 2', f'E {t} ' + ' '.join(map(str, E))], []
            for n in range(2, t + 1):
                e = E[n - 1]
                self.assertTrue(rp.valid(t, 2, E[:n - 1], n, e), (t, n))
                lines.append(f'R {n} {e + 1} {e - 1} ' + ' '.join(repr(x) for x in roots[n - 1]))
                probe = [e]
                if full or n > t - 5:
                    lo, hi = exact_range(t, 2, E[:n - 1], n, e)
                    probe += [lo - 1, lo, hi, hi + 1]
                else:
                    lo = hi = None
                    probe += [e - 1, e + 1]
                lines += [f'S {n} {x}' for x in probe]
                want.append((n, e, lo, hi, probe))
            lines.append('C')
            out = iter(self.drive(lines))
            for n, e, lo, hi, probe in want:
                ret, nmin, nmax, complete = map(int, next(out).split())
                self.assertEqual((ret, complete), (0, 1), (t, n))
                self.assertTrue(nmin <= e <= nmax, (t, n, nmin, nmax))          # the true coefficient is kept
                if lo is not None:
                    self.assertEqual((nmin, nmax), (lo, hi), (t, n))            # and the range is the exact one
                for x in probe:
                    st, kind, _ = next(out).split()
                    ok = rp.valid(t, 2, E[:n - 1], n, x)
                    self.assertEqual(int(st), GOOD if ok else BAD, (t, n, x, kind))
            c = self.counters(next(out))
            self.assertEqual(c['a14x_lo_unc'] + c['a14x_hi_unc'] + c['a14x_lo_unde'] + c['a14x_hi_unde']
                             + c['a14x_guard'] + c['a14x_nobracket'] + c['a14x_rebuild'], 0, (t, c))
            self.assertEqual(c['a14x_hi_refu'], t - 1, (t, c))                  # every dropped coefficient came back
            self.assertEqual(c['a14x_hi_prop'], c['a14x_hi_conf'] + c['a14x_hi_refu'])
            self.assertEqual(c['a14x_lo_prop'], c['a14x_lo_conf'] + c['a14x_lo_refu'])

    def test_a_astra_inputs_survive(self):
        """Each input, pinned, is found by the default binary and with the switch on (one path each)."""
        for t, E in self.fix.items():
            off = self.run_q('plain', t, 2, E)
            on = self.run_q('plain', t, 2, E, **{SWITCH: '1'})
            self.assertEqual(len(off[0].splitlines()), 1, t)
            self.assertEqual(on[0], off[0], t)
            c = on[2]
            self.assertEqual(c['a14x'], 1)
            self.assertEqual(c['a14x_hi_prop'], t - 1)
            self.assertEqual(c['a14x_hi_conf'], t - 1, (t, c))
            self.assertEqual(c['a14x_lo_prop'], c['a14x_lo_conf'], (t, c))
            self.assertEqual(sum(v for k, v in c.items() if k.endswith(('_unc', '_unde', '_refu'))), 0, (t, c))

    # ---- (b) the integer boundary ----
    def test_b_boundary_cubics(self):
        for L, e1, e2, e3, side in CUBICS:
            p = [L, -e1, e2, -e3]
            self.assertEqual(rp.distinct_roots_in(p, 0, 4), 3)                  # a valid cubic
            # the critical value is inside (-1e-7, 0) or (0, 1e-7): moving the constant by 1e-7 leaves one root
            shifted = [10 ** 7 * c for c in p]
            shifted[3] += 1 if side == 'lo' else -1
            self.assertEqual(rp.distinct_roots_in(shifted, 0, 4), 1, (L, e1, e2, e3))
            off = self.run_q('plain', 3, L, (e1, e2, e3))
            on = self.run_q('plain', 3, L, (e1, e2, e3), **{SWITCH: '1'})
            self.assertEqual(off[0], '', (L, e1))                               # the default drops it
            self.assertEqual(len(on[0].splitlines()), 1, (L, e1))               # the switch finds it
            c = on[2]
            self.assertEqual(c['a14x_restored'], 1, c)
            self.assertEqual(c['a14x_lo_refu' if side == 'lo' else 'a14x_hi_refu'], 1, c)
            self.assertEqual(sum(v for k, v in c.items() if k.endswith(('_unc', '_unde'))), 0, c)
            wrong = e3 - 1 if side == 'lo' else e3 + 1                          # one step outside: no solution
            self.assertFalse(rp.valid(3, L, (e1, e2), 3, wrong))
            self.assertEqual(self.run_q('plain', 3, L, (e1, e2, wrong), **{SWITCH: '1'})[0], '')

    def test_b_upper_end_m_plus_5e8(self):
        """t = 4, L = 7.5e6, E_1 = 8L + 1: E_2 < 24L + 6 + 3/(8L) = m + 5e-8. The double rounding gives m - 1."""
        t, L = 4, 7500000
        e1 = 8 * L + 1
        m = 24 * L + 6
        self.assertEqual(Fraction(3 * e1 * e1, 8 * L) - m, Fraction(5, 10 ** 8))
        self.assertTrue(rp.valid(t, L, (e1,), 2, m))
        self.assertFalse(rp.valid(t, L, (e1,), 2, m + 1))
        en1 = e1 / L / 4.0                                                      # rec(): Newton, then the rounding
        high = 6.0 * en1 * en1
        self.assertEqual(int(ceil(high * L - 1e-7)) - 1, m - 1)
        out = self.drive([f'T {t} {L}', f'E 1 {e1}', f'R 2 1 {m - 1} {e1 / (t * L)!r}',
                          f'S 2 {m}', f'S 2 {m + 1}', 'C'])
        self.assertEqual(out[0].split()[:3], ['0', '1', str(m)])                # m is back
        self.assertEqual(out[1].split()[0], str(GOOD))
        self.assertEqual(out[2].split()[:2], [str(BAD), 'N'])
        c = self.counters(out[3])
        self.assertEqual((c['a14x_hi_prop'], c['a14x_hi_refu'], c['a14x_restored']), (1, 1, 1))

    def test_b_equality_cases(self):
        # Newton with equality: 18x^2 - 12x + 2 = 2(3x - 1)^2 (t = 4, L = 3, E_1 = 4, E_2 = 2)
        out = self.drive(['T 4 3', 'E 1 4', f'R 2 1 1 {1 / 3!r}', 'S 2 2', 'S 2 1'])
        self.assertEqual(out[0].split()[:3], ['0', '1', '1'])
        self.assertEqual(out[1].split()[:2], [str(BAD), 'N'])
        self.assertEqual(out[2].split()[0], str(GOOD))
        # an exact double root on the grid: x^3 - 4x^2 + 5x - 2 = (x - 1)^2 (x - 2); no E_3 is allowed
        self.assertTrue(rp.has_multiple_root([1, -4, 5, -2]))
        out = self.drive(['T 3 1', 'E 2 4 5', f'R 3 2 2 1.0 {5 / 3!r}', 'S 3 1', 'S 3 2', 'S 3 3', 'K 3 2 2', 'C'])
        self.assertEqual(out[0].split()[0], '0')
        self.assertEqual([x.split()[0] for x in out[1:4]], [str(BAD)] * 3)
        self.assertEqual(out[2].split()[1], 'D')
        self.assertEqual(out[4], '0')                                           # the leaf rejection is confirmed
        c = self.counters(out[5])
        self.assertEqual((c['a14x_leaf_prop'], c['a14x_leaf_conf'], c['a14x_disc']), (1, 1, 2))
        for e in (1, 2, 3):
            self.assertFalse(rp.valid(3, 1, (4, 5), 3, e))

    def test_b_root_at_4(self):
        """G_n(4) > 0 decides: (x-1)(x-4) and (x-1)(x-2)(x-4) meet every critical-value condition."""
        # n even: x^2 - 5x + E_2 (t = 2, L = 1) is allowed for E_2 = 5, 6 only; E_2 = 4 has the root 4
        self.assertEqual(exact_range(2, 1, (5,), 2, 5), [5, 6])
        out = self.drive(['T 2 1', 'E 1 5', 'R 2 6 4 2.5', 'S 2 4', 'S 2 5', 'S 2 7', 'C'])
        self.assertEqual(out[0].split()[:3], ['0', '5', '6'])
        self.assertEqual([x.split()[:2] for x in out[1:4]], [[str(BAD), 'E'], [str(GOOD), '-'], [str(BAD), 'N']])
        self.assertGreater(self.counters(out[4])['a14x_end4'], 0)
        # n odd: x^3 - 7x^2 + 14x - E_3 (t = 3, L = 1); E_3 = 8 is (x-1)(x-2)(x-4)
        lo, hi = exact_range(3, 1, (7, 14), 3, 7)
        self.assertEqual(hi, 7)
        self.assertEqual(rp.horner([1, -7, 14, -8], 4), 0)
        self.assertFalse(rp.valid(3, 1, (7, 14), 3, 8))
        r = chain_roots(3, 1, (7, 14), 2)
        out = self.drive(['T 3 1', 'E 2 7 14', f'R 2 14 14 {r[1][0]!r}',
                          f'R 3 8 6 {r[2][0]!r} {r[2][1]!r}', 'S 3 8', 'S 3 7', f'S 3 {lo}', f'S 3 {lo - 1}'])
        self.assertEqual(out[1].split()[:3], ['0', str(lo), '7'])
        self.assertEqual(out[2].split()[:2], [str(BAD), 'E'])
        self.assertEqual([x.split()[0] for x in out[3:6]], [str(GOOD), str(GOOD), str(BAD)])

    # ---- (c) certificates when the double roots are no help ----
    def test_c_rebuild_from_bad_roots(self):
        t, E = 14, self.fix[14]
        roots = chain_roots(t, 2, E, t - 1)
        n = 9
        junk = [0.4 * (i + 1) for i in range(n - 1)]                            # not the roots of G_8
        lines = [f'T {t} 2', f'E {t} ' + ' '.join(map(str, E))]
        lines += [f'R {m} {E[m - 1]} {E[m - 1]} ' + ' '.join(repr(x) for x in roots[m - 1]) for m in range(2, n)]
        lo, hi = exact_range(t, 2, E[:n - 1], n, E[n - 1])
        lines += [f'R {n} {E[n - 1] + 1} {E[n - 1] - 1} ' + ' '.join(repr(x) for x in junk),
                  f'S {n} {E[n - 1]}', f'X {n} {E[n - 1]}', 'C']
        out = self.drive(lines)[n - 2:]
        self.assertEqual(list(map(int, out[0].split())), [0, lo, hi, 1])        # the exact range, all the same
        self.assertEqual(out[1].split()[0], str(GOOD))
        rr = [float(x) for x in out[2].split()]                                 # and usable roots of G_9
        want = chain_roots(t, 2, E, n)[n]
        self.assertTrue(all(abs(a - b) < 1e-12 for a, b in zip(rr, want)), (rr, want))
        c = self.counters(out[3])
        self.assertEqual((c['a14x_rebuild'], c['a14x_rebuild_fail'], c['a14x_rr_fail']), (1, 0, 0), c)
        self.assertGreater(c['a14x_parent'], 0)
        # nothing proposed below (fmin = 1): the upper side alone must trigger the rebuild and read it
        self.assertGreater(rp.newton_bound(t, 2, E[:n - 1], n) - hi, 64)
        out = self.drive(lines[:n] + [f'R {n} 1 {E[n - 1] - 1} ' + ' '.join(repr(x) for x in junk), 'C'])[n - 2:]
        self.assertEqual(list(map(int, out[0].split())), [0, 1, hi, 1])
        c = self.counters(out[1])
        self.assertEqual((c['a14x_rebuild'], c['a14x_hi_refu'], c['a14x_hi_unde']), (1, n - 1, 0), c)   # one per level

    def test_c_missing_or_repeated_points(self):
        """One double root is outside (0, 4), or repeats its neighbour. The level is then not complete:
        the brackets are rebuilt and the range is still the exact one."""
        t, E = 14, self.fix[14]
        roots = chain_roots(t, 2, E, t - 1)
        n = 9
        e = E[n - 1]
        lo, hi = exact_range(t, 2, E[:n - 1], n, e)
        head = [f'T {t} 2', f'E {t} ' + ' '.join(map(str, E))]
        head += [f'R {m} {E[m - 1]} {E[m - 1]} ' + ' '.join(repr(x) for x in roots[m - 1]) for m in range(2, n)]
        lines, cases = [], []
        for i in range(n - 1):
            for kind in ('gone', 'twice'):
                if kind == 'twice' and i == 0:
                    continue
                r = list(roots[n - 1])
                r[i] = -1.0 if kind == 'gone' else r[i - 1]
                lines += head + [f'R {n} {e + 1} {e - 1} ' + ' '.join(repr(x) for x in r),
                                 f'S {n} {lo - 1}', f'S {n} {lo}', f'S {n} {hi}', f'S {n} {hi + 1}']
                cases.append((kind, i))
        out = self.drive(lines)
        per = n - 2 + 5
        self.assertEqual(len(out), per * len(cases))
        for j, case in enumerate(cases):
            got = out[j * per + n - 2:(j + 1) * per]
            self.assertEqual(list(map(int, got[0].split())), [0, lo, hi, 1], case)
            self.assertEqual([x.split()[0] for x in got[1:]], [str(BAD), str(GOOD), str(GOOD), str(BAD)], case)

    def test_c_bad_parent_prunes_the_node(self):
        t, E = 14, list(self.fix[14])
        roots = chain_roots(t, 2, E, t - 1)
        n = 8
        lo, hi = exact_range(t, 2, E[:n - 2], n - 1, E[n - 2])
        bad = E[:n - 2] + [hi + 1]                                              # G_7 has no 7 real roots now
        self.assertFalse(rp.valid(t, 2, bad[:n - 2], n - 1, hi + 1))
        lines = [f'T {t} 2', f'E {n - 1} ' + ' '.join(map(str, bad))]
        lines += [f'R {m} {bad[m - 1]} {bad[m - 1]} ' + ' '.join(repr(x) for x in roots[m - 1]) for m in range(2, n)]
        lines += ['C', f'R {n} 5 4 ' + ' '.join(repr(x) for x in roots[n - 1]), f'S {n} {E[n - 1]}', 'C']
        out = self.drive(lines)[n - 2:]
        ret, nmin, nmax, _ = map(int, out[1].split())
        self.assertEqual(ret, 1, out[1])                                        # the node goes; nothing is restored
        st, kind, _ = out[2].split()
        self.assertEqual(int(st), BAD)
        self.assertIn(kind, 'PC')
        before, c = self.counters(out[0]), self.counters(out[3])
        for key in ('a14x_lo_unc', 'a14x_hi_unc', 'a14x_lo_refu', 'a14x_hi_refu', 'a14x_lo_unde', 'a14x_hi_unde',
                    'a14x_restored'):
            self.assertEqual(c[key], before[key], (key, c))
        self.assertEqual(c['a14x_node_prune'] + c['a14x_lo_conf'] + c['a14x_hi_conf'],
                         before['a14x_node_prune'] + before['a14x_lo_conf'] + before['a14x_hi_conf'] + 3, c)

    def test_c_outside_the_limits_is_uncertified(self):
        # t = 33 is above the size the limb counts were worked out for: nothing is certified, nothing moves
        out = self.drive(['T 33 2', 'E 1 100', f'R 2 5 6 {100 / 66!r}', 'S 2 5', 'K 2 5 3', 'C'])
        self.assertEqual(out[0].split()[:3], ['0', '5', '6'])
        self.assertEqual(out[1].split()[0], str(UNCERT))
        self.assertEqual(out[2], '0')                                           # the double rejection stands
        c = self.counters(out[3])
        self.assertEqual((c['a14x_lo_unc'], c['a14x_hi_unc'], c['a14x_brk_unc']), (1, 1, 1), c)
        self.assertGreater(c['a14x_guard'], 0)

    # ---- (h) the two repairs from the review of #956 (docs/reviews/A14_exact_astra_review.md) ----
    @staticmethod
    def t30_example():
        """ASTRA's synthetic t = 30 case: the prefix E_1..E_10 of 100000 (x-3)^15 (x-4)^15 and its E_11."""
        E = [100000 * sum(comb(15, i) * comb(15, j - i) * 3 ** i * 4 ** (j - i) for i in range(j + 1))
             for j in range(1, 12)]
        return E[:-1], E[-1]

    def test_h_clipped_upper_bound_is_not_a_proof(self):
        """High 1: the Newton maximum and the true E_11 are above 2^62. The proposal [1, 2^62 + 1023] used to
        be confirmed from a bound clipped to 2^62; now nothing proves the top, so it is counted as unc."""
        pre, e11 = self.t30_example()
        sat = 1 << 62
        self.assertGreater(rp.newton_bound(30, 100000, pre, 11), sat)
        self.assertTrue(e11 > sat and rp.valid(30, 100000, pre, 11, e11))
        self.assertGreater(100000 * comb(30, 11) * 4 ** 11, sat)              # the box gives nothing here
        roots = chain_roots(30, 100000, pre, 10)[10]
        out = self.drive(['T 30 100000', 'E 10 ' + ' '.join(map(str, pre)),
                          f'R 11 1 {sat + 1023} ' + ' '.join(repr(x) for x in roots), 'C'])
        self.assertEqual(out[0].split()[:3], ['0', '1', str(sat + 1023)])     # the double range stands
        c = self.counters(out[1])
        self.assertEqual((c['a14x_hi_conf'], c['a14x_hi_unc']), (0, 1), c)

    def test_h_replay_refuses_a_clipped_bound(self):
        """High 1, replay: the review's record line (a bracket bound saturated at 2^62) no longer checks."""
        pre, e11 = self.t30_example()
        sat, a = 1 << 62, 0x6295783154e3403c
        lower, lo, hi = rp.bracket(30, 100000, pre, 11, a, a + 1, 1)
        self.assertTrue(not lower and lo > e11 > sat)
        cert = f'C1:{a:x}:{a + 1:x}:1:0:{sat}:{sat}'
        line = f"R 30 100000 11 {','.join(map(str, pre))} 1 {sat - 1} 1 {sat - 1} - 0 - c {sat} {cert}"
        got = rp.replay([line])
        self.assertEqual(len(got['failures']), 1, got)
        self.assertIn('beyond 2^62', got['failures'][0][1])
        # an uncertified top (outcome x, no certificate) is counted and may not move the range
        ok = f"R 30 100000 11 {','.join(map(str, pre))} 1 {sat + 1023} 1 {sat + 1023} - 0 - x {sat} -"
        self.assertEqual(rp.replay([ok])['failures'], [])
        self.assertEqual(rp.replay([ok])['uncertified'], 1)

    def test_h_coefficient_box(self):
        """High 1: E_n >= L C(t,n) 4^n is excluded (roots in (0, 4)); used where Newton gives no bound."""
        t, L, n = 14, 120, 8
        pre = [1, 1, 1, 1, 1, 1, 3 * 10 ** 9]                          # Newton's bound is above 2^62 here
        self.assertGreater(rp.newton_bound(t, L, pre, n), 1 << 62)
        box = L * comb(t, n) * 4 ** n
        roots = ' '.join(repr(0.5 * i) for i in range(1, n))         # any roots: S needs a level set up by R
        out = self.drive([f'T {t} {L}', 'E 7 ' + ' '.join(map(str, pre)), f'S {n} {box}',
                          f'R {n} 1 {box - 2} {roots}', f'S {n} {box - 1}', 'C'])
        self.assertEqual(out[0].split()[:2], [str(BAD), 'X'])
        self.assertNotEqual(out[2].split()[1], 'X')                         # the box starts exactly at L C(t,n) 4^n
        self.assertGreaterEqual(self.counters(out[3])['a14x_box'], 1)
        self.assertEqual(rp.proves(t, L, pre, n, 'X'), ('ge', box))
        self.assertTrue(rp.covers(rp.proves(t, L, pre, n, 'X'), box))
        self.assertFalse(rp.covers(rp.proves(t, L, pre, n, 'X'), box - 1))

    def test_h_multiple_root_prime_count(self):
        """High 2: the primes that prove Res(G_n, G_n') = 0 are counted from exact bit lengths."""
        pre, e11 = self.t30_example()
        cases = ((3, 1, [4, 5], 2), (3, 1, [4, 5], 3), (14, 2, self.fix[14][:13], self.fix[14][13]),
                 (30, 100000, pre, e11))
        lines = []
        for t, L, p, e in cases:
            lines += [f'T {t} {L}', f'E {len(p)} ' + ' '.join(map(str, p)), f'D {len(p) + 1} {e}']
        out = self.drive(lines)
        for (t, L, p, e), line in zip(cases, out):
            n = len(p) + 1
            q = rp.coefs(t, L, p, n, e)
            s = sum(abs(c) for c in q)
            need = (2 * n - 1) * s.bit_length() + n * n.bit_length()
            m = max(1, -(-need // 61))
            self.assertTrue(s ** (2 * n - 1) * n ** n < 2 ** (61 * m))      # the bound the count rests on
            got, primes = map(int, line.split())
            self.assertEqual(primes, m if m <= 64 else -1, (t, n))
            if m <= 64:
                self.assertEqual(got, 1 if rp.has_multiple_root(q) else 0, (t, n))
        self.assertEqual(out[0].split()[0], '1')                             # (x-1)^2 (x-2)
        self.assertEqual(out[1].split()[0], '0')                             # x^3 - 4x^2 + 5x - 3

    # ---- (d) the switch ----
    def test_d_switch_values(self):
        for t, L, E in ((14, 2, self.fix[14]), (3, 144, (809, 1275, 377))):
            ref = self.run_q('plain', t, L, E)
            self.assertNotIn('a14x', ref[1])
            for off in ('', '0', '2', '1 ', '11', 'on'):
                got = self.run_q('plain', t, L, E, **{SWITCH: off})
                self.assertEqual(got[:2], ref[:2], repr(off))
            on = self.run_q('plain', t, L, E, **{SWITCH: '1'})
            self.assertIn(' a14x=1 ', on[1])
            if t == 14:                               # same search: only the counters are added
                self.assertEqual(COUNTER.sub('', on[1]), ref[1])

    # ---- (e) wrong rejections by the double code ----
    def test_e_wrong_rejections_are_refused(self):
        t, E = 14, self.fix[14]
        ref = self.run_q('plain', t, 2, E)
        self.assertEqual(len(ref[0].splitlines()), 1)
        same = self.run_q('fault', t, 2, E)                                     # the patch alone changes nothing
        self.assertEqual(same[:2], ref[:2])
        for bit, site in ((1, 'lo'), (2, 'leaf'), (4, 'brk'), (8, 'gap'), (16, 'near4')):
            lost = self.run_q('fault', t, 2, E, A14X_TEST_FAULT=str(bit))
            self.assertEqual(lost[0], '', bit)                                  # the default loses the polynomial
            got = self.run_q('fault', t, 2, E, A14X_TEST_FAULT=str(bit), **{SWITCH: '1'})
            c = got[2]
            self.assertEqual(got[0], ref[0], (bit, c))                          # the switch keeps it
            self.assertGreater(c[f'a14x_{site}_refu'], 0, (bit, c))
            self.assertEqual(sum(v for k, v in c.items() if k.endswith(('_unc', '_unde'))), 0, (bit, c))
            self.assertEqual(c['a14x_rebuild_fail'] + c['a14x_rr_fail'] + c['a14x_guard'], 0, (bit, c))
        got = self.run_q('fault', t, 2, E, A14X_TEST_FAULT='31', **{SWITCH: '1'})   # all at once
        self.assertEqual(got[0], ref[0], got[2])

    # ---- (f) the decision record ----
    def test_f_record_replays(self):
        t, E = 14, self.fix[14]
        log = os.path.join(self.dir, 'all.log')
        self.run_q('plain', t, 2, E, **{SWITCH: '1', SWITCH + '_LOG': log, SWITCH + '_LOG_ALL': '1'})
        self.run_q('plain', 3, 144, (809, 1275, 377), **{SWITCH: '1', SWITCH + '_LOG': log, SWITCH + '_LOG_ALL': '1'})
        self.run_q('fault', t, 2, E, A14X_TEST_FAULT='31', **{SWITCH: '1', SWITCH + '_LOG': log})
        with open(log) as fh:
            lines = fh.read().splitlines()
        got = rp.replay(lines)
        self.assertEqual(got['failures'], [])
        self.assertEqual(got['uncertified'], 0)
        self.assertGreaterEqual(got['ranges'], t - 1 + 1)
        self.assertGreater(got['sides_confirmed'], 2 * (t - 2))
        self.assertGreater(got['sides_refused'] + got['singles_refused'], 4)   # the refusals were re-proved by Sturm
        # a default record holds only what was not a plain confirmation
        quiet = os.path.join(self.dir, 'quiet.log')
        self.run_q('plain', t, 2, E, **{SWITCH: '1', SWITCH + '_LOG': quiet})
        self.assertEqual(os.path.getsize(quiet), 0)
        # a changed bound, a changed bracket and a kept candidate that is not valid are all caught
        first = next(x for x in lines if x.startswith('R 3 144 3 '))
        f = first.split()
        self.assertEqual(f[5:9], ['378', '615', '377', '615'])
        for i, new in ((7, '376'), (10, '377'), (13, '615')):
            g = list(f)
            g[i] = new
            self.assertEqual(len(rp.replay([' '.join(g)])['failures']), 1, (i, new))
        g = first.replace(':-1:1:376:376', ':1:1:376:376')
        self.assertNotEqual(g, first)
        self.assertEqual(len(rp.replay([g])['failures']), 1)
        self.assertEqual(rp.replay([first])['failures'], [])

    # ---- part 2: the other double decisions of the chain (review of #956, High 3) ----
    def drive_q(self, name, lines):
        """The driver with a decision record. Returns (output lines, the Q lines as field lists, the record)."""
        log = os.path.join(self.dir, name + '.log')
        out = self.drive([lines[0], 'g ' + log] + list(lines[1:]))
        with open(log) as fh:
            rec = fh.read().splitlines()
        return out, [x.split() for x in rec if x.startswith('Q ')], rec

    def check_record(self, rec, uncertified=0):
        """Every line replays, and a line whose outcome is turned round (c <-> r) no longer does. Not so for
        the three kinds the replay cannot evaluate: the ceiling, the floor lines and the leaf."""
        got = rp.replay(rec)
        self.assertEqual(got['failures'], [])
        self.assertEqual(got['uncertified'], uncertified)
        flipped = 0
        for line in rec:
            f = line.split()
            if f[0] != 'Q' or f[7] not in 'cr':
                continue
            site, o, what = f[5], f[7], f[8]
            if (site, what) in (('e1', 'c'), ('f0', 'q')) or site == 'wleaf':
                continue
            if o == 'c' and (site, what) in (('e1', 'b'),):
                continue                              # a refused start says nothing the replay can test
            if o == 'r' and (site, what) in (('e1', 'e'), ('tail', 't'), ('e1', 'b')):
                f[8] = {'e': '0', 't': '2', 'b': 'b'}[what]
            f[7] = 'r' if o == 'c' else 'c'
            self.assertEqual(len(rp.replay([' '.join(f)])['failures']), 1, line)
            flipped += 1
        return got, flipped

    @staticmethod
    def amgm_min(t, L, q):
        """The smallest x with x^t >= q t^t L^(t-1): below it t positive numbers of sum x/L have product < q/L."""
        lo, hi = 0, t * L * q
        while hi - lo > 1:
            m = (lo + hi) // 2
            lo, hi = (lo, m) if m ** t >= q * t ** t * L ** (t - 1) else (m, hi)
        return hi

    def test_i_first_coefficient(self):
        """Sites e1 and f0: AM-GM on E_1 and on 4tL - E_1, the start of the E_1 loop, the sign of F0 and the
        floors that come from F0. Expected values are worked out here with Python integers."""
        lines, want = [], []
        for t, L, q in ((14, 2, 1), (14, 2, 2), (3, 1, 8), (14, 120, 3), (30, 100000, 7), (2, 9, 4)):
            x = self.amgm_min(t, L, q)
            self.assertTrue((x - 1) ** t < q * t ** t * L ** (t - 1) <= x ** t)
            lines += [f'T {t} {L}', f'a {x - 1} {q}', f'a {x} {q}', f'a 0 {q}', f'a {x} 0']
            want += [1, 0, 1, -1]
        self.assertEqual([int(v) for v in self.drive(lines)], want)
        self.assertEqual((self.amgm_min(3, 1, 8), self.amgm_min(2, 9, 4), self.amgm_min(14, 2, 2)), (6, 12, 28))  # equalities

        # the site functions, RAW (floor 1) and B0 (floor 2) at t = 14, L = 2: 4tL = 112
        x1, x2 = self.amgm_min(14, 2, 1), 28
        out, q, rec = self.drive_q('e1', [
            'T 14 2', 'm 0 2 0', f'b {x1} 1', f'b {x1 + 1} 1', f'b {x1 + 6} 1', f'b {x1 + 70} 1', f'b {x1 - 2} 1',
            f'e {112 - x1 + 1} 0 1', f'e {112 - x1} 0 1',
            'm 3 2 0', 'b 28 2', 'b 30 2', 'e 27 2 2', 'e 28 2 2', 'e 85 2 2', 'e 84 2 2'])
        self.assertEqual([int(v) for v in out], [x1, x1, x1, 1, x1 - 2, 1, 0, 28, 28, 1, 0, 1, 0])
        self.assertEqual([(f[6], f[7], f[8], f[9]) for f in q], [
            (str(x1 - 1), 'c', 'b', '1'), (str(x1), 'r', 'b', '1'), (str(x1 - 1), 'c', 'b', '1'),
            (str(x1 + 5), 'r', 'b', '1'), (str(x1 - 1), 'c', 'b', '1'), (str(x1 + 69), 'u', 'b', '1'),
            (str(x1 - 3), 'c', 'b', '1'), (str(112 - x1 + 1), 'c', '4', '1'), (str(112 - x1), 'r', 'e', '0'),
            ('27', 'c', 'b', '2'), ('29', 'r', 'b', '2'), ('27', 'c', 'b', '2'),
            ('27', 'c', '0', '2'), ('28', 'r', 'e', '2'), ('85', 'c', '4', '2'), ('84', 'r', 'e', '2')])
        self.check_record(rec)
        line = next(x for x in rec if ' e1 27 c 0 2 3 ' in x)
        for old, new in ((' e1 27 c 0 2 3 ', ' e1 28 c 0 2 3 '), (' e1 27 c 0 2 3 ', ' e1 27 c 0 3 3 '),
                         (' e1 27 c 0 2 3 ', ' e1 27 c 0 2 0 ')):          # not excluded; floor 3 in B0; floor 2 in RAW
            self.assertEqual(len(rp.replay([line.replace(old, new)])['failures']), 1, new)

        # F0 and its floors. N = L^2 F0 = 2L(2t + delta - trace_k - is_A) - 2 E_1 - L^2
        lines, want, nq = [], [], 0
        for t, L, mode, tk in ((14, 2, 2, 2), (14, 120, 4, 2), (14, 7, 1, 2), (14, 120, 5, 2), (9, 6, 2, 3), (14, 120, 3, 2)):
            ia, dl = {1: (1, 0), 2: (1, 1), 3: (0, 0), 4: (0, 1), 5: (1, 1)}[mode]
            b = 1 if mode in (1, 4) else 2

            def num(e1):
                return 2 * L * (2 * t + dl - tk - ia) - 2 * e1 - L * L
            e0 = -(-(2 * L * (2 * t + dl - tk - ia) - L * L) // 2)          # the first slice with F0 <= 0
            self.assertTrue(num(e0) <= 0 < num(e0 - 1))
            lines += [f'T {t} {L}', f'm {mode} {tk} 0', f'f {e0} {ia} {dl}', f'f {e0 - 1} {ia} {dl}', f'o {e0} {ia} {dl} 1 1 1 1']
            want += [(1, -1.0), (0, num(e0 - 1) / (L * L)), (1, 1, 1, 1)]
            nq += 3
            for e1 in (e0 - 1, e0 - 2, e0 - L, e0 - 5 * L):
                N = num(e1)
                qx = L * L // (b * N) + 1                                    # the smallest Q with 1/(b Q) < N / L^2
                self.assertTrue(Fraction(1, b * qx) < Fraction(N, L * L) and (qx == 1 or Fraction(1, b * (qx - 1)) >= Fraction(N, L * L)))
                self.assertEqual(rp.floor_limit(t, L, e1, mode, tk, 0 if mode != 1 else 4), 2 if mode == 3 else max(qx, 2 if mode == 5 else 1))
                for extra in (0, 3):                  # the exact floor stands; a larger one is lowered to it
                    p = qx + extra
                    lines.append(f'o {e1} {ia} {dl} 1 {p} {p} {p}')
                    if mode == 3:
                        want.append((0, p, p, p))     # B0 takes no floor from F0: nothing is touched
                    else:
                        want.append((0, p if mode == 1 else (min(qx, 2) if mode == 5 else qx),
                                     p if mode == 4 else (min(qx, 2) if mode == 5 else qx), qx if mode == 5 else p))
                        nq += 2 if mode == 2 else 1
        out, q, rec = self.drive_q('f0', lines)
        for got, exp, line in zip(out, want, [x for x in lines if x[0] in 'fo']):
            got = [float(v) for v in got.split()]
            self.assertEqual(got[0], exp[0], line)
            self.assertEqual(got[1:], [float(v) for v in exp[1:]], line)
        self.assertEqual(len(out), len(want))
        self.assertEqual(len(q), nq)
        self.assertTrue(all(f[5] == 'f0' for f in q))
        self.assertGreater(sum(f[7] == 'r' and f[8] == 'q' for f in q), 10)
        self.check_record(rec)

    def test_j_chain_sites(self):
        """Sites prod, wnew, var, umag, tail and whole: each exact test against Python fractions, at the
        integers on both sides of every place where the answer changes, for ASTRA's t = 14 input."""
        t, L, E = 14, 2, self.fix[14]
        setup = ['E 14 ' + ' '.join(map(str, E)), 'y 14']
        _, qsum = rp.spread(t, L, E[0], E[1])

        def flips(pred, a, b):                        # the two neighbours where pred changes between a and b
            if a == b or pred(a) == pred(b):
                return []
            pa = pred(a)
            while abs(b - a) > 1:
                m = (a + b) // 2
                a, b = (m, b) if pred(m) == pa else (a, m)
            return [a, b]

        lines, want = [f'T {t} {L}', 'm 3 2 0'], []     # B0: the floor 2 holds on both sides
        for n in (2, 3, 6, 9, 13, 14):
            pre, e, box = E[:n - 1], E[n - 1], L * comb(t, n) * 4 ** n
            ew1, ew2 = rp.shifted(t, L, pre, n - 1, 4), rp.shifted(t, L, pre, n - 2, 4)

            def ew(x):
                return rp.shifted(t, L, pre + [x], n, 4)

            def au(x):
                return [(-1) ** j * rp.shifted(t, L, pre + [x], j, 2) for j in range(n + 1)]
            wrange = (1, ew(0) - 1) if n % 2 else (max(1, 1 - ew(0)), box)      # where EW_n >= 1
            sites = {
                'p0': lambda x, q=2: rp.ratio_bound(t, n, x, pre[-1]) < q,
                'p4': lambda x, q=2: rp.ratio_bound(t, n, ew(x), ew1) < q,
                'w': lambda x: ew(x) * ew2 * comb(t, n - 1) ** 2 > ew1 ** 2 * comb(t, n) * comb(t, n - 2),
            }
            if n >= 3:
                sites['u'] = lambda x: rp.umag_fails(t, L, n, au(x)[n], qsum)
            if n < t and n >= 3:
                sites['t'] = lambda x: (rp.tail_fails(t, L, n, au(x), 2, 2, qsum), rp.tail_fails(t, L, n, au(x), 4, 2, qsum))
            lines += setup
            for name, pred in sites.items():
                lo, hi = wrange if name in ('p4', 'w') else (1, box)
                self.assertTrue(lo <= e <= hi)
                for x in sorted(set([e, e + 1] + flips(pred, lo, e) + flips(pred, e, hi))):
                    if not lo <= x <= hi:
                        continue
                    got = pred(x)
                    if name == 't':
                        lines.append(f't {n} {x} 2 2')
                        want.append(('tail', x, 'c' if any(got) else 'r', '2' if got[0] else ('4' if got[1] else 't')))
                    elif name in ('p0', 'p4'):
                        lines.append(f'p {n} {x} {int(name == "p4")} 2')
                        want.append(('prod', x, 'c' if got else 'r', name[1]))
                    else:
                        lines.append(f'{name} {n} {x}')
                        want.append(({'w': 'wnew', 'u': 'umag'}[name], x, 'c' if got else 'r', name))
                self.assertFalse(any(pred(e)) if name == 't' else pred(e), (n, name))    # the true coefficient passes
        # var: V <= 0 from E_2 >= (t-1) E_1^2 / (2 t L) on
        e2 = -(-(t - 1) * E[0] ** 2 // (2 * t * L))
        lines += setup + [f'v {x}' for x in (E[1], e2 - 1, e2, e2 + 1)]
        want += [('var', x, 'c' if x >= e2 else 'r', 'v') for x in (E[1], e2 - 1, e2, e2 + 1)]
        out, q, rec = self.drive_q('chain', lines)
        self.assertEqual(len(q), len(want))
        for f, w in zip(q, want):
            self.assertEqual((f[5], int(f[6]), f[7], f[8]), w, f)
        for site in ('prod', 'wnew', 'umag', 'tail', 'var'):
            for o in 'cr':
                self.assertGreater(sum(f[5] == site and f[7] == o for f in q), 1, (site, o))
        v = [float(x) for x in out[-4].split()]         # the refused var proposal hands back the exact V and Qsum
        self.assertEqual(v[0], 0.0)
        self.assertAlmostEqual(v[1], float(rp.spread(t, L, E[0], E[1])[0]), 12)
        self.assertAlmostEqual(v[2], float(qsum), 12)
        _, flipped = self.check_record(rec)
        self.assertEqual(flipped, len(want))

        # whole, inner levels: every mode and case, over a range of traces (F0 falls as trace_k grows). The
        # true prefix is almost never excluded, so the last coefficient also takes other values: 1, half,
        # and the integers on both sides of each place where the first case's answer changes.
        lines, want = [f'T {t} {L}'], []
        case = {1: 'a', 2: 'A', 3: 'B', 4: 'b'}
        for mode in (1, 2, 3, 4, 5):
            for tk in (-40, -4, 2, 4, 5, 8):
                lines += [f'm {mode} {tk} 0'] + setup
                for n in (2, 5, 9, 13):
                    pre, e, box = E[:n - 1], E[n - 1], L * comb(t, n) * 4 ** n
                    c0 = rp.CASE_OF[rp.MODE_CASES[mode][0]]
                    xs = {e, 1, e // 2}
                    if tk == 2 and n in (5, 13):
                        def pred(x):
                            return rp.whole_inner(t, L, pre + [x], n, tk, *c0) is True
                        xs |= set(flips(pred, 1, e) + flips(pred, e, box))
                    for x in sorted(xs):
                        for bit in ((0, 1, 2) if mode == 5 else (0,)):
                            what = 'mAB'[bit] if mode == 5 else case[mode]
                            got = [rp.whole_inner(t, L, pre + [x], n, tk, *rp.CASE_OF[c]) for c in ('AB' if what == 'm' else what)]
                            o = 'u' if None in got else ('c' if all(got) else 'r')
                            lines.append(f'h {n} {x} {bit}')
                            want.append((mode, tk, x, what, o, rp.f0_num(t, L, E[0], tk, *c0)))
        out, q, rec = self.drive_q('whole', lines)
        self.assertEqual(len(q), len(want))
        seen = set()
        for f, w in zip(q, want):
            self.assertEqual((f[5], int(f[6]), f[8], f[7], int(f[9]), int(f[10]), int(f[11])),
                             ('whole', w[2], w[3], w[4], w[5], w[0], w[1]), (f, w))
            seen.add((w[3], w[4]))
        self.assertTrue(all((c, o) in seen for c in 'aAbBm' for o in 'cr'), seen)
        self.check_record(rec)

    def test_k_lifted_bounds(self):
        """Site lift: an end of [Emin, Emax] moves only when the first integer it drops fails the exact test.
        Honest proposals (the double code's own numbers) are confirmed and drop excluded integers only;
        proposals that would drop the true coefficient are refused."""
        t, L, E = 14, 2, self.fix[14]
        setup = ['E 14 ' + ' '.join(map(str, E)), 'y 14']
        _, qsum = rp.spread(t, L, E[0], E[1])
        lines, want = [f'T {t} {L}', 'm 3 2 0'] + setup, []
        for n in (2, 3, 6, 9, 12, 13):
            pre, e, box = E[:n - 1], E[n - 1], L * comb(t, n) * 4 ** n
            ew1, ew2 = rp.shifted(t, L, pre, n - 1, 4), rp.shifted(t, L, pre, n - 2, 4)
            e1n, e2n = ew1 / L / comb(t, n - 1), ew2 / L / comb(t, n - 2)
            ew_max = L * comb(t, n) * (e1n * e1n / e2n + 1e-9)              # as rec() works it out
            umag = comb(t, n) * (float(qsum) / t) ** (n / 2)
            true_ew = rp.shifted(t, L, pre + [e], n, 4)
            true_au = abs(rp.shifted(t, L, pre + [e], n, 2))
            lines += [f'l {n} 1 {box} {ew_max!r} {umag!r}',
                      f'l {n} 1 {box} {float(true_ew) - 2.5!r} {umag!r}',      # a cap below the true EW_n
                      f'l {n} 1 {box} {ew_max!r} {(true_au - 1.5) / L!r}']      # a magnitude below the true |AU_n|
            want += [(n, 'honest'), (n, 'cap'), (n, 'mag')]
            lines.append(f'l {n} 1 {box} 1e300 1e300')                          # no proposal: EW_n >= 1 alone
            want.append((n, 'ew'))
        out, q, rec = self.drive_q('lift', lines)
        self.assertEqual(len(out), len(want))
        for (n, kind), line in zip(want, out):
            pre, e, box = E[:n - 1], E[n - 1], L * comb(t, n) * 4 ** n
            ew1, ew2 = rp.shifted(t, L, pre, n - 1, 4), rp.shifted(t, L, pre, n - 2, 4)

            def excluded(x):
                w = rp.shifted(t, L, pre + [x], n, 4)
                return (w < 1 or w * ew2 * comb(t, n - 1) ** 2 > ew1 ** 2 * comb(t, n) * comb(t, n - 2)
                        or (n >= 3 and rp.umag_fails(t, L, n, rp.shifted(t, L, pre + [x], n, 2), qsum)))
            lo, hi = map(int, line.split())
            self.assertTrue(1 <= lo <= e <= hi <= box, (n, kind, lo, hi))       # the true coefficient stays
            self.assertFalse(excluded(e))
            for x in (lo - 1, lo - 2, lo - 3, (lo + 1) // 2, 1):
                if 1 <= x < lo:
                    self.assertTrue(excluded(x), (n, kind, x))
            for x in (hi + 1, hi + 2, hi + 3, (hi + box) // 2, box):
                if hi < x <= box:
                    self.assertTrue(excluded(x), (n, kind, x))
            if kind == 'honest':
                self.assertLess(hi - lo, box - 1, n)                            # and the range did narrow
            if kind == 'ew':                                                    # exactly the integers with EW_n >= 1
                w0 = rp.shifted(t, L, pre + [0], n, 4)
                self.assertEqual((lo, hi), (1, min(box, w0 - 1)) if n % 2 else (max(1, 1 - w0), box), n)
        lift = [f for f in q if f[5] == 'lift']
        self.assertEqual(len(lift), len(q))
        self.assertGreaterEqual(sum(f[7] == 'c' for f in lift), 12)
        self.assertGreaterEqual(sum(f[7] == 'r' for f in lift), 6)
        self.assertEqual(sum(f[7] in 'ux' for f in lift), 0)
        self.check_record(rec)

        # EW_n >= 1 with roots near 4: all roots y = 3, so EW_n = C(t, n) is small and the even-level end is
        # far above 1 (the fixture above never moves it). Exactly the integers with EW_n >= 1 stay.
        L1 = 1
        E3 = [L1 * comb(t, j) * 3 ** j for j in range(1, t + 1)]
        lines = [f'T {t} {L1}', 'm 3 2 0', 'E 14 ' + ' '.join(map(str, E3)), 'y 14']
        levels = (2, 3, 4, 7, 10, 13)
        for n in levels:
            lines.append(f'l {n} 1 {L1 * comb(t, n) * 4 ** n} 1e300 1e300')
        out = self.drive(lines)
        self.assertEqual(len(out), len(levels))
        for n, line in zip(levels, out):
            box = L1 * comb(t, n) * 4 ** n
            w0 = rp.shifted(t, L1, E3[:n - 1] + [0], n, 4)
            lo, hi = map(int, line.split())
            if n % 2:
                self.assertEqual((lo, hi), (1, w0 - 1), n)
                self.assertLess(hi, box, n)
                self.assertEqual(E3[n - 1], hi - (comb(t, n) - 1), n)     # the true EW_n = C(t, n)
            else:
                self.assertEqual((lo, hi), (1 - w0, box), n)
                self.assertGreater(lo, 1, n)
                self.assertEqual(E3[n - 1], lo + (comb(t, n) - 1), n)

        # the tail sums (second part): the proposal is placed half a step from the exact boundary, then 3 past it
        lines, want = [f'T {t} {L}', 'm 3 2 0'] + setup, []
        off = -1e30
        for n in (3, 5, 8, 11, 12, 13):
            pre, e, box = E[:n - 1], E[n - 1], L * comb(t, n) * 4 ** n
            aub = (-1) ** n * rp.shifted(t, L, pre + [0], n, 2)
            scale = L / 2 ** (t - n)

            def fails(x, which):
                au = [(-1) ** j * rp.shifted(t, L, pre + [x], j, 2) for j in range(n + 1)]
                return rp.tail_fails(t, L, n, au, which, 2, qsum)

            def edge(which, a, b):                    # (excluded, kept) neighbours between a (excluded) and b (kept)
                if not fails(a, which) or fails(b, which):
                    return None
                while abs(b - a) > 1:
                    m = (a + b) // 2
                    a, b = (m, b) if fails(m, which) else (a, m)
                return a, b
            got = edge(2, 1, e)                       # the |Q(0)| sum grows with E_n: small E_n fails
            if got:
                for d, kind in ((0.5, 'c'), (1.5, 'r'), (3.5, 'r')):
                    lines.append(f'k {n} 1 {box} {(got[1] + d + aub) / scale + 1e-7!r} {off!r} 2 2')
                    want.append((n, '2', kind, got[1] if kind == 'c' else 1, box, got[0] if kind == 'c' else got[1] + int(d - 1.5)))
            got = edge(4, box, e) if n % 2 else edge(4, 1, e)
            if got and n % 2:                         # the Q(4) sum falls as E_n grows: large E_n fails
                for d, kind in ((-0.5, 'c'), (-1.5, 'r'), (-3.5, 'r')):
                    lines.append(f'k {n} 1 {box} {off!r} {-(got[1] + d + aub) / scale + 1e-7!r} 2 2')
                    want.append((n, '4', kind, 1, got[1] if kind == 'c' else box, got[0] if kind == 'c' else got[1] + int(d + 1.5)))
            elif got:
                for d, kind in ((0.5, 'c'), (1.5, 'r'), (3.5, 'r')):
                    lines.append(f'k {n} 1 {box} {off!r} {(got[1] + d + aub) / scale + 1e-7!r} 2 2')
                    want.append((n, '4', kind, got[1] if kind == 'c' else 1, box, got[0] if kind == 'c' else got[1] + int(d - 1.5)))
        out, q, rec = self.drive_q('liftb', lines)
        self.assertEqual(len(q), len(want))
        self.assertGreaterEqual(len(want), 8)
        for line, f, (n, what, kind, lo, hi, e0) in zip(out, q, want):
            self.assertEqual(tuple(map(int, line.split())), (lo, hi), (n, what, kind))
            self.assertEqual((int(f[3]), f[5], int(f[6]), f[7], f[8], f[9]), (n, 'lift', e0, kind, what, '2'), f)
        self.assertEqual({w[1] for w in want}, {'2', '4'})
        self.check_record(rec)

    def test_l_wrong_rejections_part2(self):
        """As (e), for the second part: in the patched copy the double code wrongly rejects at one site. The
        default loses the polynomial; with the switch on the exact test refuses and the output is unchanged."""
        t, E = 14, self.fix[14]
        log = os.path.join(self.dir, 'fault2.log')
        plan = {'RAW': (32, 64, 128, 256, 512, 1024, 8192, 16384, 32768, 65536),
                'A1': (32, 2048, 4096, 131072, 262144), 'A1B0': (128, 1024, 2048, 4096, 32768, 131072),
                'B1': (2048, 4096, 262144), 'A0': (2048, 262144), 'B0': (4096,)}
        for mode, bits in plan.items():
            env = {'ENUM_Q_MODE': mode, 'ENUM_Q_TRACE': '0'}
            ref = self.run_q('plain', t, 2, E, **env)
            self.assertEqual(len(ref[0].splitlines()), 1, mode)
            self.assertEqual(self.run_q('fault', t, 2, E, **env)[:2], ref[:2], mode)
            for bit in bits:
                lost = self.run_q('fault', t, 2, E, A14X_TEST_FAULT=str(bit), **env)
                self.assertEqual(lost[0], '', (mode, bit))                      # the default loses the polynomial
                got = self.run_q('fault', t, 2, E, A14X_TEST_FAULT=str(bit), **{SWITCH: '1', SWITCH + '_LOG': log}, **env)
                c = got[2]
                self.assertEqual(got[0], ref[0], (mode, bit, c))                # the switch keeps it
                self.assertGreater(c[f'a14x_{FAULT_SITE[bit]}_refu'], 0, (mode, bit, c))
                self.assertEqual(sum(v for k, v in c.items() if k.endswith(('_unc', '_unde'))), 0, (mode, bit, c))
                self.assertEqual(c['a14x_x_ovf'], 0, (mode, bit))
        with open(log) as fh:
            rec = fh.read().splitlines()
        got = rp.replay(rec)                          # the record holds the refusals; each is re-evaluated
        self.assertEqual(got['failures'], [])
        self.assertGreater(got['q_refused'], 40)
        self.assertEqual(got['uncertified'] + got['q_undecided'], 0)

    def test_l_raw_ceiling(self):
        """The stop of the E_1 loop at the ceiling. E_1 / L = 45/2 is below the ceiling 45/2 + 5e-14, but the
        double test (with its 1e-12) stops before it: the default loses the polynomial, the switch keeps it.
        At a ceiling of exactly 45/2 the stop is right and is confirmed."""
        t, E = 14, self.fix[14]
        ref = self.run_q('plain', t, 2, E)
        near = (45 * 10 ** 13 + 1, 2 * 10 ** 13)
        self.assertEqual(self.run_q('plain', t, 2, E, ceiling=near)[0], '')
        got = self.run_q('plain', t, 2, E, ceiling=near, **{SWITCH: '1'})
        self.assertEqual(got[0], ref[0])
        self.assertEqual((got[2]['a14x_e1_refu'], got[2]['a14x_e1_unc'], got[2]['a14x_e1_unde']), (1, 0, 0), got[2])
        got = self.run_q('plain', t, 2, E, ceiling=(45, 2), **{SWITCH: '1'})
        self.assertEqual(got[0], '')
        self.assertEqual((got[2]['a14x_e1_refu'], got[2]['a14x_e1_unc']), (0, 0), got[2])
        self.assertGreater(got[2]['a14x_e1_conf'], 0)

    def test_m_fixed_factor_mode_is_uncertified(self):
        """Fixed-factor mode (ENUM_Q_F / ENUM_Q_S) is outside the second part: every proposal stands as the
        double code made it and is counted as uncertified."""
        t, L, E = 14, 2, self.fix[14]
        out, q, rec = self.drive_q('smode', [
            f'T {t} {L}', 'm 3 2 1', 'E 14 ' + ' '.join(map(str, E)), 'y 14', f'p 5 {E[4]} 0 2', f't 5 {E[4]} 2 2',
            f'e {E[0]} 2 2', 'b 30 2', f'o {E[0]} 0 0 2 7 7 7', 'C'])
        self.assertEqual(out[:5], ['1', '1', '1', '30', '0 7 7 7'])
        c = self.counters(out[5])
        self.assertEqual((c['a14x_prod_unc'], c['a14x_tail_unc'], c['a14x_e1_unc']), (1, 1, 2), c)
        self.assertEqual(sum(v for k, v in c.items() if k.endswith(('_conf', '_refu', '_unde'))), 0, c)
        self.assertGreaterEqual(c['a14x_mode_unc'], 5)
        self.assertEqual([f[7] for f in q], ['x'] * 4)
        got = rp.replay(rec)
        self.assertEqual((got['failures'], got['uncertified']), ([], 4))


class Oracle(unittest.TestCase):
    def test_sturm_counts(self):
        self.assertEqual(rp.distinct_roots_in([1, -6, 11, -6], 0, 4), 3)       # (x-1)(x-2)(x-3)
        self.assertEqual(rp.distinct_roots_in([1, -4, 5, -2], 0, 4), 2)        # (x-1)^2 (x-2)
        self.assertEqual(rp.distinct_roots_in([1, 0, 1], -5, 5), 0)
        self.assertEqual(rp.distinct_roots_in([2, -9, 10, -3], 0, 4), 3)       # (2x-1)(x-1)(x-3)
        self.assertEqual(rp.distinct_roots_in([1, -5, 4], 0, 3), 1)            # 1 and 4
        self.assertFalse(rp.has_multiple_root([1, -6, 11, -6]))
        self.assertTrue(rp.has_multiple_root([1, -4, 5, -2]))

    def test_fixture_values(self):
        self.assertEqual(fixture(14), [45, 448, 2603, 9809, 25217, 45339, 57566, 51548, 32187, 13692, 3809, 645, 58, 2])
        self.assertEqual(fixture(17)[-4:], [1179, 76, 2][-3:] and [9964, 1179, 76, 2])


class Pipeline(unittest.TestCase):
    # ---- (g) research switch ----
    def test_g_research_switch(self):
        import q_search
        self.assertIn(SWITCH, q_search.RESEARCH_ENV)
        self.assertEqual(q_search.research_settings({SWITCH: '1'}), SWITCH + '=1')
        for off in ('', '0', '2', ' 1', 'yes'):          # enum_q.c turns it on for exact "1" only
            self.assertEqual(q_search.research_settings({SWITCH: off}), '', repr(off))
        self.assertEqual(q_search.research_settings({}), '')
        line = (' vb_infeasible=7 bank=19 a14x=1 a14x_lo_prop=9 a14x_lo_conf=8 a14x_lo_refu=1 a14x_near4_unc=0'
                ' a14x_restored=1 a14x_evals=120 leaf_factored_rejects=0')
        got = q_search.parse_research_counters(line)
        self.assertEqual(got, {'a14x': 1, 'a14x_lo_prop': 9, 'a14x_lo_conf': 8, 'a14x_lo_refu': 1,
                               'a14x_near4_unc': 0, 'a14x_restored': 1, 'a14x_evals': 120})
        self.assertEqual(q_search.research_counter_fields(line, {SWITCH: '1'})['research_counters'], got)
        self.assertNotIn('research_counters', q_search.research_counter_fields(line, {}))
        self.assertIn('a14x', q_search.RESEARCH_MAX_COUNTERS)

    # ---- (n) the split's own bounds ----
    def test_n_split_bounds(self):
        """With the switch on, the bounds the split puts on E_1..E_K are never below the integer forms of
        the same inequalities; with it off they are the float values as before."""
        import contextlib
        import io
        from unittest import mock
        import q_search as q
        on, off = mock.patch.dict(os.environ, {SWITCH: '1'}), mock.patch.dict(os.environ, {SWITCH: ''})
        for a in list(range(0, 70)) + [10 ** 30, 10 ** 30 - 1, 2 ** 200 + 1]:
            for k in (1, 2, 3, 7, 30):
                r = q._iroot_floor(a, k)
                self.assertTrue(r ** k <= a < (r + 1) ** k, (a, k))
        # first E_1: the smallest with E_1^t >= q t^t L^(t-1); equality cases keep the boundary value
        for t in (1, 2, 5, 14, 30):
            for L in (1, 2, 3, 120, 100000):
                for qf in (1, 2):
                    e, n = q._a14x_e1min(t, L, qf), qf * t ** t * L ** (t - 1)
                    self.assertTrue(e >= 1 and e ** t >= n and (e == 1 or (e - 1) ** t < n), (t, L, qf))
            self.assertEqual(q._a14x_e1min(t, 1, 1), t)            # all roots 1
            self.assertEqual(q._a14x_e1min(t, 2, 2), 2 * t)        # all roots 1, L = 2, |Q(0)| = 2
        # equal roots y_j = 2, L = 1: E_k = C(t,k) 2^k makes Maclaurin and Newton equalities, so the exact
        # bound is E_k itself (one less would lose the polynomial (y-2)^t)
        for t in (3, 8, 14, 30):
            ek = [comb(t, k) * 2 ** k for k in range(t + 1)]
            for k in range(2, t):
                self.assertEqual(q._a14x_prefix(t, 1, k, ek[k - 1], None), ek[k])
                self.assertEqual(q._a14x_prefix(t, 1, k, ek[k - 1], ek[k - 2]), ek[k])
                self.assertLess(q._a14x_prefix(t, 1, k, ek[k - 1] - 1, ek[k - 2]), ek[k])
                # E_k < L C(t,k) (ceil/t)^k with ceil just above e_1 = 2t
                self.assertEqual(q._a14x_emax(t, 1, Fraction(2 * t), k), ek[k] - 1)
                self.assertGreaterEqual(q._a14x_emax(t, 1, Fraction(4 * t + 1, 2), k), ek[k])
        # rational roots in (0, 4): no integer at or below the true E_k is cut off (E_k need not be an integer
        # here, so the largest integer the bound allows is compared with its floor)
        rnd = random.Random(14)
        for _ in range(60):
            t = rnd.randint(3, 14)
            L = rnd.choice((1, 2, 7, 120))
            ys = [Fraction(rnd.randint(1, 399), 100) for _ in range(t)]
            e = [Fraction(1)]
            for y in ys:
                e = [a + b * y for a, b in zip(e + [Fraction(0)], [Fraction(0)] + e)]
            E = [L * x for x in e]
            for k in range(2, t + 1):
                hi1, lo2 = -((-E[k - 1].numerator) // E[k - 1].denominator), E[k - 2].numerator // E[k - 2].denominator
                self.assertGreaterEqual(q._a14x_prefix(t, L, k, hi1, lo2 if k >= 3 else None),
                                        E[k].numerator // E[k].denominator, (t, L, k))
                self.assertGreaterEqual(q._a14x_emax(t, L, sum(ys) + Fraction(1, 2), k), E[k] - 1, (t, L, k))
        # in the proof's range the float bounds are already at or above the exact ones: the switch changes nothing
        base = dict(q.A14X_SPLIT)
        out = io.StringIO()

        def grid():
            got = []
            for t in (9, 12, 14):
                for L in (1, 2, 37, 120):
                    for c2 in range(4 * t - 6, 4 * t + 2):
                        cl = Fraction(c2, 2)
                        for k in range(1, 8):
                            a = q._emax(t, L, cl, k)
                            got.append(a)
                            if k >= 2:
                                got.append(q._emax_prefix(t, L, cl, k, [[1, a]] * (k - 2) + [[3, a // 2]]))
            return got
        with contextlib.redirect_stdout(out):
            with off:
                floats = grid()
            with on:
                self.assertEqual(grid(), floats)
            self.assertEqual(len(floats), 3 * 4 * 8 * 13)
            self.assertEqual(q.A14X_SPLIT, base)
            # outside it the float bound can fall short: t = 30, L = 100000, E_12. Off keeps the old value.
            big = (30, 100000, Fraction(103, 2), 12)
            with off:
                self.assertEqual(q._emax(*big), 5665180902229907)
            self.assertEqual(q.A14X_SPLIT, base)
            with on:
                self.assertEqual(q._emax(*big), 5665180902229909)
                self.assertEqual(q._emax(*big), q._a14x_emax(*big))
                self.assertEqual(q._emax_prefix(30, 100000, Fraction(103, 2), 12, [[1, None]] * 11), 5665180902229909)
        self.assertEqual(q.A14X_SPLIT['emax_raised'], base['emax_raised'] + 3)
        self.assertEqual(out.getvalue().count('a14x_split emax_raised: t=30 L=100000 k=12'), 3)


if __name__ == '__main__':
    unittest.main()
