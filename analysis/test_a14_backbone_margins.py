"""ENUM_Q_BACKBONE_MARGINS: the exact re-check of enum_q's derivative-chain guards (issue 940, step 4b).

  python3 -m unittest analysis.test_a14_backbone_margins -v        (needs gcc; under 10 s, most of it compiling)

Design and proofs: docs/reviews/elbowroom_backbone_proven_margins_design.md. Nothing here runs over a search cell: every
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
- (t) the trial-point inequality: a hand-worked quadratic, valid values never excluded at any x, the
      forward error bounds against exact rationals, and the same survivors as the exact routine alone.

Only the Python standard library is used. Tests that need gcc skip without it.
"""
import os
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

SWITCH = 'ENUM_Q_BACKBONE_MARGINS'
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
int main(int argc, char **argv){
  if(argc > 1) return enum_q_main(argc, argv);       // the unpatched enum_q itself
  char op[8];
  while(scanf("%%7s", op) == 1){
    if(op[0]=='T'){                                  // T t L
      int tt; long long LL;
      if(scanf("%%d %%lld", &tt, &LL) != 2) return 3;
      t = tt; L = (int)LL; E_[0] = LL;
      for(int i=0;i<64;i++){ ibinom_[i][0]=ibinom_[i][i]=1; for(int j=1;j<i;j++) ibinom_[i][j]=ibinom_[i-1][j-1]+ibinom_[i-1][j]; }
      memset(a14x_lv, 0, sizeof a14x_lv);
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
    } else if(op[0]=='P'){                           // P n upper x e0: the trial-point inequality (level n's table is rebuilt first)
      int n, up; double x; long long e0;
      if(scanf("%%d %%d %%lf %%lld", &n, &up, &x, &e0) != 4) return 3;
      a14x_level_reset(n, NULL);
      printf("%%d\n", a14x_tpoint(n, up, x, e0));
    } else if(op[0]=='V'){                           // V n x: G_k(x), G_k'(x), H(x) and their error bounds, for an exactness check
      int n; double x, g, eg, d, ed, h, eh;
      if(scanf("%%d %%lf", &n, &x) != 2) return 3;
      a14x_level_reset(n, NULL);
      if(!a14x_tcoefs(n)){ printf("none\n"); continue; }
      a14x_teval(&a14x_lv[n], n, x, &g, &eg, &d, &ed, &h, &eh);
      printf("%%.17g %%.17g %%.17g %%.17g %%.17g %%.17g\n", g, eg, d, ed, h, eh);
    } else if(op[0]=='W'){                           // W n upper lane valid fm fp hv x e0: the three comparisons on a tuple given by hand
      int n, up, lane, ok; double fm, fp, hv, x; long long e0;
      if(scanf("%%d %%d %%d %%d %%lf %%lf %%lf %%lf %%lld", &n, &up, &lane, &ok, &fm, &fp, &hv, &x, &e0) != 9) return 3;
      a14x_level_reset(n, NULL);
      memset(a14x_tvd, 0, sizeof a14x_tvd);
      a14x_tf[n-1][0] = fm; a14x_td[n-1][0] = fp; a14x_tvd[n-1][0] = ok ? 1.0 : 0.0;   // stored for lane 0, read for `lane`
      printf("%%d\n", a14x_tp3(n, up, lane, hv, x, e0));
    } else if(op[0]=='G'){                           // G n E x: a14x_edge_bad, then which proof it used
      int n; long long E; double x;
      if(scanf("%%d %%lld %%lf", &n, &E, &x) != 3) return 3;
      a14x_level_reset(n, NULL);
      long long r1 = a14x_eg_rat[0], r2 = a14x_eg_rat[1], pr = a14x_eg_prime, od = a14x_eg_old;
      int bad = a14x_edge_bad(n, E, x);
      printf("%%d %%lld %%lld %%lld\n", bad, (a14x_eg_rat[0]-r1) + (a14x_eg_rat[1]-r2), a14x_eg_prime-pr, a14x_eg_old-od);
    } else if(op[0]=='M'){                           // M n: a14x_m61 (discriminant bound below 2^61)
      int n; if(scanf("%%d", &n) != 1) return 3;
      printf("%%d\n", a14x_m61(n));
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
    ('  if(v->guard || !a14x_m1(v) || !(r > 0.0 && r < 4.0) || t > 17 || L > 120 || !a14x_kcoefs(n)){',
     '  if(a14x_fault & 32){ a14x_kern_why[1]++; return 0; }\n', None),                  # 32: the kernel finds no bracket
    ('    *lower = low; *bound = (long long)bd;\n',
     '    if(a14x_fault & 64) bd += low ? -50 : 50;\n', None),                              # 64: the kernel is too timid by 50
    ('    const char *a14e=getenv("ENUM_Q_BACKBONE_MARGINS");',
     '    { const char *fl=getenv("A14X_TEST_FAULT"); if(fl) a14x_fault = atoi(fl); }\n', None),
)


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
        fault = src
        for old, before, after in FAULT:
            assert fault.count(old) == 1, old
            fault = fault.replace(old, (before or '') + old + (after or ''))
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

    def run_q(self, exe, t, L, E, **env):
        """One pinned polynomial, RAW mode. Returns (stdout, stderr without elapsed, counters)."""
        full = {'PATH': os.environ.get('PATH', ''), 'ENUM_Q_MODE': 'RAW'}
        if L > 120:
            full[SWITCH + '_LIMIT_OFF'] = '1'     # the integer-boundary cubics lie outside the design's limit
        full.update(env)
        args = [str(t), str(L), str(4 * t), '1'] + [str(e) for e in E for _ in (0, 1)]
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
        lo, hi = map(int, out[0].split()[1:3])
        self.assertTrue(lo == 1 and hi >= 6, out[0])                            # uncertified: the range is widened, never cut
        self.assertEqual(out[1].split()[0], str(UNCERT))
        self.assertEqual(out[2], '1')                                           # only a certified BAD rejects: keep
        c = self.counters(out[3])
        self.assertEqual((c['a14x_lo_unc'], c['a14x_hi_unc'], c['a14x_brk_unc']), (1, 1, 1), c)
        self.assertGreater(c['a14x_guard'], 0)

    # ---- (h) the two repairs from the review of #956 ----
    @staticmethod
    def t30_example():
        """ASTRA's synthetic t = 30 case: the prefix E_1..E_10 of 100000 (x-3)^15 (x-4)^15 and its E_11."""
        E = [100000 * sum(comb(15, i) * comb(15, j - i) * 3 ** i * 4 ** (j - i) for i in range(j + 1))
             for j in range(1, 12)]
        return E[:-1], E[-1]

    def test_h_clipped_upper_bound_is_not_a_proof(self):
        """High 1: the Newton maximum and the true E_11 are above 2^62. The proposal [1, 2^62 + 1023] used to
        be confirmed from a bound clipped to 2^62; now nothing proves the top, so it is counted as unc and the
        range is widened to every integer below 2^62 (proposal-confirm-keep)."""
        pre, e11 = self.t30_example()
        sat = 1 << 62
        self.assertGreater(rp.newton_bound(30, 100000, pre, 11), sat)
        self.assertTrue(e11 > sat and rp.valid(30, 100000, pre, 11, e11))
        self.assertGreater(100000 * comb(30, 11) * 4 ** 11, sat)              # the box gives nothing here
        roots = chain_roots(30, 100000, pre, 10)[10]
        out = self.drive(['T 30 100000', 'E 10 ' + ' '.join(map(str, pre)),
                          f'R 11 1 {sat + 1023} ' + ' '.join(repr(x) for x in roots), 'C'])
        self.assertEqual(out[0].split()[:3], ['0', '1', str(sat - 1)])        # nothing proves the top: keep every integer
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

    # ---- (i) small cells: off is the default search; on gives the same answers ----
    def run_cell(self, args, exe='plain', **env):
        full = {'PATH': os.environ.get('PATH', ''), 'ENUM_Q_MODE': 'RAW'}
        full.update(env)
        r = subprocess.run([os.path.join(self.dir, exe)] + [str(a) for a in args], capture_output=True, text=True,
                           env=full, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        return r.stdout, ELAPSED.sub('', r.stderr)

    def test_i_small_cells_on_equals_off(self):
        """Whole cells, many candidates: the switch changes no answer, and prints its counters only when on.
        (A byte-for-byte comparison of the off run with a build of main is in the pull request.)"""
        for args in ((5, 2, 20, 1), (5, 3, 24, 1), (6, 2, 20, 1)):
            off = self.run_cell(args)
            self.assertGreater(len(off[0].splitlines()), 50, args)
            self.assertNotIn('a14x', off[1])
            for v in ('', '0'):
                self.assertEqual(self.run_cell(args, **{SWITCH: v}), off, (args, v))
            on = self.run_cell(args, **{SWITCH: '1'})
            self.assertEqual(on[0], off[0], args)                               # the same survivors
            c = self.counters(on[1])
            self.assertEqual(c['a14x'], 1)
            self.assertGreater(c['a14x_hi_prop'], 0, args)
            self.assertEqual(sum(v for k, v in c.items() if k.endswith('_kept')), 0, (args, c))   # nothing kept unconfirmed
            self.assertEqual(sum(c['a14x_%s_conf' % s] for s in ('lo', 'hi', 'leaf', 'brk', 'near4', 'gap')),
                             sum(c['a14x_%s_prop' % s] for s in ('lo', 'hi', 'leaf', 'brk', 'near4', 'gap')), c)

    # ---- (k) the interval kernel: proposes, confirms, falls back to the exact routine ----
    def test_k_kernel_on_equals_exact_only(self):
        for args in ((5, 2, 20, 1), (5, 3, 24, 1), (6, 2, 20, 1), (7, 2, 28, 1)):
            ex = self.run_cell(args, **{SWITCH: '1', SWITCH + '_KERNEL': '0'})
            ker = self.run_cell(args, **{SWITCH: '1', SWITCH + '_TP': '0'})       # the trial point has its own tests
            self.assertEqual(ker[0], ex[0], args)                               # the same survivors
            ce, ck = self.counters(ex[1]), self.counters(ker[1])
            self.assertEqual(ce.get('a14x_kern_calls', 0), 0, ce)
            self.assertGreater(ck['a14x_kern_calls'], 0, (args, ck))            # the kernel ran
            self.assertGreater(ck['a14x_kern_lo'] + ck['a14x_kern_hi'], 0, (args, ck))
            self.assertLessEqual(ck.get('a14x_full', 0), ce.get('a14x_full', 0), (args, ck, ce))   # it saves exact work
            self.assertEqual(sum(v for k, v in ck.items() if k.endswith('_kept')), 0, (args, ck))

    def test_k_kernel_faults_fall_back(self):
        args = (6, 2, 20, 1)
        ref = self.run_cell(args, **{SWITCH: '1', SWITCH + '_KERNEL': '0'})
        for bit in (32, 64):                                                    # blind kernel; too-timid kernel
            got = self.run_cell(args, 'fault', A14X_TEST_FAULT=str(bit), **{SWITCH: '1', SWITCH + '_TP': '0'})
            self.assertEqual(got[0], ref[0], bit)
            c = self.counters(got[1])
            self.assertGreater(c['a14x_exact_fallback'], 0, (bit, c))           # it fell through to the exact routine
            self.assertGreater(c['a14x_full'], 0, (bit, c))

    def test_k_limit_refused(self):
        full = {'PATH': os.environ.get('PATH', ''), 'ENUM_Q_MODE': 'RAW', SWITCH: '1'}
        for args in ((18, 2, 72, 1), (5, 121, 20, 1)):
            r = subprocess.run([os.path.join(self.dir, 'plain')] + [str(a) for a in args], capture_output=True,
                               text=True, env=full, timeout=60)
            self.assertEqual(r.returncode, 2, args)
            self.assertIn('only valid for t <= 17', r.stderr)

    # ---- (t) the trial-point inequality (ASTRA's review of PR 1012) ----
    # D = (n-1) P'^2 - n P P'' > 0 at every real x when G_n has n distinct real roots; it is affine in E_n, so one
    # evaluation at x excludes a whole side. The driver op P asks a14x_tpoint; V prints the three values and bounds.
    def tp(self, t, L, E, cases):
        lines = ['T %d %d' % (t, L), 'E %d %s' % (len(E), ' '.join(map(str, E)))]
        lines += ['P %d %d %r %d' % c for c in cases]
        return [int(v) for v in self.drive(lines)]

    def test_t_quadratic_by_hand(self):
        """t = 4, L = 2, E_1 = 4: G_1 = 8x - 4, G_2 = 12x^2 - 12x + E_2 = 12 (x - 1/2)^2 + E_2 - 3, so E_2 = 1, 2 are valid
        and E_2 >= 3 is not. At x = 1/2, D/(t-k) = -2 (E_2 - 3) 8. Every value here is exact in binary64."""
        E = (4,)
        up, lo = 1, 0
        self.assertEqual(self.tp(4, 2, E, [(2, up, 0.5, 10), (2, lo, 0.5, 10)]), [1, 0])      # side: only "E_2 >= 10" holds
        self.assertEqual(self.tp(4, 2, E, [(2, up, 0.5, 4), (2, lo, 0.5, 4)]), [1, 0])
        # the double root E_2 = 3: D = 0 exactly, so only a margin beyond the rounding error could certify it
        self.assertEqual(self.tp(4, 2, E, [(2, up, 0.5, 3)]), [0])
        for e0 in (1, 2):                                                       # valid values are never excluded
            for i in range(1, 256):
                x = i / 64.0
                self.assertEqual(self.tp(4, 2, E, [(2, up, x, e0), (2, lo, x, e0)]), [0, 0], (x, e0))

    def test_t_valid_values_are_never_excluded_and_far_ones_are(self):
        for t in (14, 15):
            E = self.fix[t]
            for n in (3, 5, 7):
                pre, e = E[:n - 1], E[n - 1]
                lo_e, hi_e = exact_range(t, 2, pre, n, e)
                xs = [i / 16.0 for i in range(1, 64)] + [r for r in chain_roots(t, 2, E, n - 1)[n - 1]]
                cases = [(n, side, x, v) for x in xs for side in (0, 1) for v in (lo_e, e, hi_e)]
                self.assertEqual(sum(self.tp(t, 2, E, cases)), 0, (t, n))       # a valid E_n: nothing on either side
                roots = chain_roots(t, 2, E, n - 1)[n - 1]
                up = self.tp(t, 2, E, [(n, 1, x, hi_e + 2) for x in roots])
                self.assertGreater(sum(up), 0, (t, n, 'upper', up))             # excluded, and some critical point proves it
                if lo_e > 2:
                    low = self.tp(t, 2, E, [(n, 0, x, lo_e - 2) for x in roots])
                    self.assertGreater(sum(low), 0, (t, n, 'lower', low))

    def test_t_error_bounds_contain_the_exact_values(self):
        import random
        rnd = random.Random(7)
        for t in (14, 17):
            E = self.fix[t]
            for n in (2, 4, 6, 9):
                lines = ['T %d 2' % t, 'E %d %s' % (len(E), ' '.join(map(str, E)))]
                xs = [rnd.uniform(0.0, 4.0) for _ in range(60)] + [4 - 2.0 ** -40, 2.0 ** -40]
                lines += ['V %d %r' % (n, x) for x in xs]
                for x, line in zip(xs, self.drive(lines)[0:]):
                    g, eg, d, ed, h, eh = map(float, line.split())
                    fx = Fraction(x)
                    k = n - 1
                    cg = rp.coefs(t, 2, E, k)
                    ch = rp.coefs(t, 2, E, n, 0)
                    ex_g = sum(c * fx ** (k - i) for i, c in enumerate(cg))
                    ex_d = sum((k - i) * c * fx ** (k - i - 1) for i, c in enumerate(cg[:-1]))
                    ex_h = sum(c * fx ** (n - i) for i, c in enumerate(ch))
                    self.assertLessEqual(abs(Fraction(g) - ex_g), Fraction(eg), (t, n, x, 'G'))
                    self.assertLessEqual(abs(Fraction(d) - ex_d), Fraction(ed), (t, n, x, 'G prime'))
                    self.assertLessEqual(abs(Fraction(h) - ex_h), Fraction(eh), (t, n, x, 'H'))
                    self.assertGreater(eg, 0.0)

    def test_t_trial_point_equals_exact_only(self):
        for args in ((5, 2, 20, 1), (6, 2, 20, 1), (7, 2, 28, 1)):
            ex = self.run_cell(args, **{SWITCH: '1', SWITCH + '_KERNEL': '0'})
            tp = self.run_cell(args, **{SWITCH: '1', SWITCH + '_TUP': '0', SWITCH + '_EDGE': '0'})   # the Horner trial point alone (tuples have test_u_*)
            self.assertEqual(tp[0], ex[0], args)                                # the same survivors
            c = self.counters(tp[1])
            self.assertEqual(c['a14x_trialpoint'], 1)
            self.assertGreater(c['a14x_tp_lo'] + c['a14x_tp_hi'], 0, (args, c))
            self.assertGreaterEqual(10 * (c['a14x_tp_lo'] + c['a14x_tp_hi']), 9 * c['a14x_tp_calls'], (args, c))   # it settles most ends
            self.assertLessEqual(c['a14x_kern_calls'], c['a14x_tp_calls'] // 5, (args, c))
            self.assertEqual(c['a14x_exact_fallback'], 0, (args, c))
            self.assertEqual(sum(v for k, v in c.items() if k.endswith('_kept')), 0, (args, c))
            off = self.counters(self.run_cell(args, **{SWITCH: '1', SWITCH + '_TP': '0'})[1])
            self.assertEqual((off['a14x_trialpoint'], off['a14x_tp_calls']), (0, 0), off)

    def test_t_off_without_the_switch(self):
        args = (6, 2, 20, 1)
        off = self.run_cell(args)
        self.assertEqual(self.run_cell(args, **{SWITCH + '_TP': '1'}), off)

    # ---- (u) round 2: root-search exit, three-comparison certificate, edge proofs, integer cap ----
    ROUND2 = ('_RS', '_TUP', '_EDGE', '_CAP')
    U_CELLS = ((6, 2, 20, 1), (5, 3, 24, 1), (7, 2, 28, 1))

    def test_u_round2_on_equals_exact_only(self):
        """Every round-2 piece on gives the survivors of the old code, and each piece ran (its counter moved)."""
        seen = {}
        for args in self.U_CELLS:
            base = self.run_cell(args, **{SWITCH: '1', **{SWITCH + s: '0' for s in self.ROUND2}})
            on = self.run_cell(args, **{SWITCH: '1'})
            self.assertEqual(on[0], base[0], args)
            c = self.counters(on[1])
            self.assertEqual(sum(v for k, v in c.items() if k.endswith('_kept')), 0, (args, c))
            for k, v in c.items():
                seen[k] = seen.get(k, 0) + v
        self.assertGreater(seen['a14x_rs_early'], 0, seen)                      # the root search stopped early
        self.assertGreater(seen['a14x_tp3_lo'] + seen['a14x_tp3_hi'], 0, seen)  # three comparisons certified a side
        self.assertGreater(seen['a14x_eg_rat1'] + seen['a14x_eg_rat2'] + seen['a14x_eg_prime'], 0, seen)
        self.assertGreater(seen['a14x_cap_used'], 0, seen)

    def test_u_each_piece_alone_equals_exact_only(self):
        args = (6, 2, 20, 1)
        base = self.run_cell(args, **{SWITCH: '1', **{SWITCH + s: '0' for s in self.ROUND2}})
        for keep in self.ROUND2:
            env = {SWITCH: '1', **{SWITCH + s: '0' for s in self.ROUND2 if s != keep}}
            got = self.run_cell(args, **env)
            self.assertEqual(got[0], base[0], keep)

    def test_u_pieces_off_leave_no_trace(self):
        args = (6, 2, 20, 1)
        c = self.counters(self.run_cell(args, **{SWITCH: '1', **{SWITCH + s: '0' for s in self.ROUND2}})[1])
        for k in ('a14x_rs_early', 'a14x_tp3_try', 'a14x_eg_try', 'a14x_cap_used'):
            self.assertEqual(c[k], 0, (k, c))

    def test_u_off_without_the_switch(self):
        args = (6, 2, 20, 1)
        off = self.run_cell(args)
        env = {SWITCH + s: '1' for s in self.ROUND2}
        self.assertEqual(self.run_cell(args, **env), off)

    def tp3(self, t, L, rows):
        lines = ['T %d %d' % (t, L), 'E 2 4 5'] + ['W %d %d %d %d %r %r %r %r %d' % r for r in rows]
        return [int(v) for v in self.drive(lines)]

    def test_u_three_comparisons_by_hand(self):
        """t = 4, L = 2, n = 2: B_1 = 64, B_2 = 768, so T = 2^-21 and U = 2^-8; s = 1, so z = +1 above and -1 below.
        Rows: n upper lane valid fm fp hv x e0. Accept needs |L fm| <= T, z L fp >= U, z (L hv + s e0) >= T."""
        h = 2.0 ** -9                                                           # L h = U exactly
        rows = [(2, 1, 0, 1, 0.0, 1.0, 1.0, 0.5, 0),            # 0 accepted above
                (2, 1, 0, 1, 0.0, h, 1.0, 0.5, 0),              # 1 the slope is exactly U: accepted (and needs the factor L)
                (2, 1, 0, 1, 0.0, h / 2, 1.0, 0.5, 0),          # 2 the slope is below U: refused
                (2, 1, 0, 1, 0.0, 1.0, 0.0, 0.5, 0),            # 3 H + s e0 = 0 is below T: refused
                (2, 1, 0, 1, 0.0, 1.0, -1.0, 0.5, 0),           # 4 H + s e0 < 0: refused
                (2, 1, 0, 1, 1.0, 1.0, 1.0, 0.5, 0),            # 5 G_k is not small: refused
                (2, 1, 0, 1, 0.0, -1.0, 1.0, 0.5, 0),           # 6 the slope has the other sign: refused
                (2, 0, 0, 1, 0.0, -1.0, -2.0, 0.5, 2),          # 7 accepted below (z = -1; w = -4 + 2)
                (2, 0, 0, 1, 0.0, 1.0, 1.0, 0.5, 2),            # 8 below, slopes of the upper side: refused
                (2, 1, 1, 1, 0.0, 1.0, 1.0, 0.5, 0),            # 9 a tuple stored for lane 0 is not read for lane 1
                (2, 1, 0, 0, 0.0, 1.0, 1.0, 0.5, 0),            # 10 no tuple stored (valid = 0): refused
                (2, 1, 0, 1, 0.0, 1.0, 1.0, 4.5, 0),            # 11 the point is outside (0, 4): refused
                (2, 1, 0, 1, 0.0, 1.0, float('nan'), 0.5, 0),   # 12 not finite: refused
                ]
        got = self.tp3(4, 2, rows)
        self.assertEqual(got[:12], [1, 1, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0])
        self.assertEqual(got[12], 0)
        # the same row with t = 18 or L = 121 is outside the design's limit
        self.assertEqual(self.tp3(18, 2, rows[:1]), [0])
        self.assertEqual(self.tp3(4, 121, rows[:1]), [0])
        # odd n: s = -1, so w = L hv - e0 and z = -1 above
        self.assertEqual(self.tp3(4, 2, [(3, 1, 0, 1, 0.0, -1.0, -1.0, 0.5, 0), (3, 1, 0, 1, 0.0, -1.0, 1.0, 0.5, 0),
                                         (3, 1, 0, 1, 0.0, -1.0, -1.0, 0.5, -2)]), [1, 0, 0])

    def edge(self, t, L, pre, n, e, x):
        lines = ['T %d %d' % (t, L), 'E %d %s' % (len(pre), ' '.join(map(str, pre))), 'G %d %d %r' % (n, e, x)]
        return [int(v) for v in self.drive(lines)[0].split()]

    def test_u_edge_proofs(self):
        # t = 3, L = 1, (x-1)^2 (x-2): a rational double root; the prime loop is not needed
        bad, rat, prime, old = self.edge(3, 1, [4, 5], 3, 2, 1.0)
        self.assertEqual((bad, rat), (1, 1), (bad, rat, prime, old))
        # the same polynomial with a wrong trial point: the proof by one prime (M is small here) still finds it
        bad, rat, prime, old = self.edge(3, 1, [4, 5], 3, 2, 3.0)
        self.assertEqual((bad, rat, prime, old), (1, 0, 1, 0))
        # x = 2 is a simple root of G_n but not of G_k: the rational proof must not fire (the prime proof does)
        self.assertEqual(self.edge(3, 1, [4, 5], 3, 2, 2.0), [1, 0, 1, 0])
        # a polynomial with three distinct real roots is never excluded by a proof of a multiple root
        self.assertEqual(self.edge(3, 1, [4, 5], 3, 1, 1.0)[:2], [0, 0])
        # t = 4, L = 2, E_1 = 4: 12 x^2 - 12 x + E_2; E_2 = 3 is the double root 1/2; E_2 = 1, 2 are valid and their
        # discriminants 144 - 48 E_2 share small prime factors with 3 (so a small prime proves nothing)
        self.assertEqual(self.edge(4, 2, [4], 2, 3, 0.5)[0], 1)                  # (Newton already excludes it)
        for e in (1, 2):
            self.assertEqual(self.edge(4, 2, [4], 2, e, 0.5)[:2], [0, 0], e)

    def test_u_m61_threshold(self):
        for t, L in ((4, 2), (14, 2), (20, 1), (30, 100000), (6, 6), (6, 12), (9, 2), (9, 120), (11, 60), (14, 24)):
            ns = list(range(2, min(t, 33) + 1))
            out = [int(v) for v in self.drive(['T %d %d' % (t, L)] + ['M %d' % n for n in ns])]
            from math import comb
            for n, got in zip(ns, out):
                a = L * comb(t, n)
                want = int(a ** (2 * n - 2) * n ** n * 4 ** (n - 1) < 2 ** 61)
                self.assertEqual(got, want, (t, L, n))

    # ---- (j) every certificate belongs to its prefix ----
    def sibling_case(self):
        """t = 14 prefix A (E_1..E_4) and a sibling B that accepts an E_5 that A excludes."""
        t, E = 14, self.fix[14]
        pre_a, e = E[:4], E[4]
        lo, hi = exact_range(t, 2, pre_a, 5, e)
        x = hi + 1                                                              # out of range for A
        for d3 in range(-4, 5):
            for d4 in range(-4, 5):
                pre_b = list(pre_a)
                pre_b[2] += d3
                pre_b[3] += d4
                if (d3, d4) != (0, 0) and rp.valid(t, 2, pre_b, 5, x) and not rp.valid(t, 2, pre_a, 5, x):
                    return t, pre_a, pre_b, e, x
        self.fail('no sibling found')

    def test_j_sibling_never_reads_the_previous_prefix(self):
        """ASTRA's review of the design: a sibling's verdict (here a bracket BAD) must not reject a valid child.
        The second prefix has no root hints at all (NaN), so every bracket has to be found again or not used."""
        t, pre_a, pre_b, e, x = self.sibling_case()
        E = self.fix[t]
        roots = chain_roots(t, 2, E, 4)[4]
        nan = ' '.join(['nan'] * 4)
        head = [f'T {t} 2', 'E 4 ' + ' '.join(map(str, pre_a)),
                'R 5 %d %d %s' % (e + 1, e - 1, ' '.join(repr(r) for r in roots)), f'S 5 {e}', f'S 5 {x}']
        out = self.drive(head + ['E 4 ' + ' '.join(map(str, pre_b)), f'R 5 {e + 1} {e - 1} {nan}', f'S 5 {x}', 'C'])
        self.assertEqual(out[1].split()[0], str(GOOD))                          # A: the true coefficient is fine
        st, kind, _ = out[2].split()
        self.assertEqual(st, str(BAD), out[2])                                  # A: x is excluded by a bracket
        self.assertEqual(kind, 'C')
        self.assertTrue(rp.valid(t, 2, pre_b, 5, x))                            # B: x is a valid child
        st_b = out[4].split()[0]
        self.assertNotEqual(st_b, str(BAD), out[4])                             # B: so it is never rejected
        c = self.counters(out[5])
        # two R lines, two resets of level 5 (the ancestors were never entered in this driver, so their tables are
        # reset on demand and counted as stale)
        self.assertEqual(c['a14x_resets'] - c['a14x_stale'], 2, c)

    def test_j_table_of_another_prefix_is_refused(self):
        """No node entry in between: the prefix changed under the table. The status call notices, counts it
        (a14x_stale) and starts again with no brackets, so it neither rejects x nor claims GOOD."""
        t, pre_a, pre_b, e, x = self.sibling_case()
        roots = chain_roots(t, 2, self.fix[t], 4)[4]
        out = self.drive([f'T {t} 2', 'E 4 ' + ' '.join(map(str, pre_a)),
                          'R 5 %d %d %s' % (e + 1, e - 1, ' '.join(repr(r) for r in roots)), f'S 5 {x}',
                          'E 4 ' + ' '.join(map(str, pre_b)), f'S 5 {x}', f'S 5 {e}', 'C'])
        self.assertEqual(out[1].split()[0], str(BAD))                           # A: a bracket excludes x
        for line in out[2:4]:                                                   # B: x (valid) and e are not rejected
            self.assertIn(line.split()[0], (str(GOOD), str(UND), str(UNCERT)), line)
        self.assertGreater(self.counters(out[4])['a14x_stale'], 0, out[4])     # the table was found stale and reset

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


if __name__ == '__main__':
    unittest.main()
