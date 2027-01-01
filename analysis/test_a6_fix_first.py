"""A.6 "fix first": the certified re-checks of enum_q's float rejections (issue #940, step 3).

  python3 -m unittest analysis.test_a6_fix_first -v        (needs gcc; under 10 s, half of it compiling)

Design and proofs: docs/reviews/A6_fix_first_design.md. Every test here is synthetic: it calls the
certified functions of enum_q.c directly on hand-made inputs and compares with exact Python numbers
(fractions, and decimal at 60 digits). No test runs enum_q over a grid cell; on/off comparisons on
cells go through the test harness (docs/TEST_RUNS.md).

- (a) interval layer: pi, log 2, log and cos enclosures contain the 60-digit values and are narrow;
- (b) bank constants: the upper bounds khi_k and chi contain the exact kappa_k and const; the review's
      input N = M = 34 with zero moments gives 34 log 34;
- (c) energy: exact A_i and S_j, and the upper bound of the bank value, on random prefixes and on the
      review's large input t = 17, n = 15, L = 15, E_j = 15 * 2^j * C(17, j); the half-integer offset
      is exact (c = -1/2 + 2^-70 with offset 1/2 gives 2^-70, not 0);
- (d) decisions: "case dead" is never claimed unless the exact inequality holds, with and without the
      endpoint maxima; half-line and whole-range claims hold for every E in the range (brute force);
- (e) tail: the exact affine rows equal Newton's identities at random integer points; the certified
      penalty never exceeds the exact weighted tail energy and reaches the exact least-squares minimum;
- (f) lattice: the review's counterexample (boxed penalty plus projected coordinates) keeps its point;
      on real rows a rejection is never confirmed when an integer completion fits under the slack;
- (g) Toeplitz product: the certified bound is above the exact log determinant of a real lift, and
      the split and joint forms are above the exact log D;
- (h) range conversions: saturation, the NaN side, and exit code 3 for a NaN range top and for a top at
      2^62 unless the prefix cap brings it below (then Emax is the cap, as on main);
- (i) the four switches refuse S-mode at start-up, and the pipeline treats them as research switches;
- (j) after ASTRA's review (#972): any one switch turns on all four and the direct guard; endpoint-first
      and the Phi_3 forcing test do not run; a lost A1/B0 mask bit, a plain-mode case and a moment-search
      branch come back unless a certified bound proves that very case dead; a float direct test that the
      exact guard keeps is followed by the moment search, which is then kept too;
- (k) the start-up check refuses a build outside the supported floating-point case (CPC_FP_OK).

Only the Python standard library is used. Everything but (i)'s pipeline part skips without gcc.
"""
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal, getcontext
from fractions import Fraction
from math import comb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'muse-resume', 'pipeline', 'enum_q.c')
CC = shutil.which('gcc')
sys.path.insert(0, os.path.join(ROOT, 'muse-resume', 'pipeline'))
sys.path.insert(0, os.path.join(ROOT, 'cluster'))
SWITCHES = ('ENUM_Q_EN_EXACT', 'ENUM_Q_TZP_EXACT', 'ENUM_Q_LAT_EXACT', 'ENUM_Q_AM_EXACT')
getcontext().prec = 60

DRIVER = r'''
#define main enum_q_main
#include "%(src)s"
#undef main
static void p128(__int128 v){
  char b[48]; int i=47; b[i]=0; unsigned __int128 a = v<0 ? -(unsigned __int128)v : (unsigned __int128)v;
  do { b[--i] = (char)('0' + (int)(a %% 10)); a /= 10; } while(a);
  if(v<0) b[--i]='-';
  putchar(' '); fputs(b+i, stdout);
}
static __int128 r128(void){
  char b[64]; if(scanf("%%63s", b) != 1) exit(4);
  int neg = (b[0]=='-'); __int128 v = 0;
  for(char *p=b+neg; *p; p++) v = v*10 + (*p - '0');
  return neg ? -v : v;
}
static long long rll(void){ long long v; if(scanf("%%lld", &v) != 1) exit(4); return v; }
static long double rld(void){ long long m = rll(); int e = (int)rll(); return ldexpl((long double)m, e); }   // m * 2^e, exact
static void pld(long double x){                              // " m e" with x = m * 2^e exactly
  if(!(x==x)){ printf(" nan 0"); return; }
  if(x > LDBL_MAX){ printf(" inf 0"); return; }
  if(x < -LDBL_MAX){ printf(" -inf 0"); return; }
  if(x == 0.0L){ printf(" 0 0"); return; }
  int e; long double f = frexpl(fabsl(x), &e);
  printf(" %%s%%llu %%d", x<0 ? "-" : "", (unsigned long long)ldexpl(f, 64), e-64);
}
static void piv(iv_t a){ pld(a.lo); pld(a.hi); }
static void setup(int tt, long long LL){
  t = tt; L = (int)LL;
  for(int i=0;i<64;i++){ ibinom_[i][0]=ibinom_[i][i]=1; binom_[i][0]=binom_[i][i]=1.0;
    for(int j=1;j<i;j++){ ibinom_[i][j]=ibinom_[i-1][j-1]+ibinom_[i-1][j]; binom_[i][j]=binom_[i-1][j-1]+binom_[i-1][j]; } }
  ipowL_[0]=1; ipow4_[0]=1;
  for(int i=1;i<60;i++) ipow4_[i]=ipow4_[i-1]*4;
  for(int i=1;i<64;i++){
    long double nx=(long double)ipowL_[i-1]*(long double)LL;
    ipowL_[i]=(ipowL_[i-1]!=0 && nx<1e34L) ? ipowL_[i-1]*(__int128)LL : 0;
  }
  for(int i=0;i<64;i++) ipowL_ld_[i] = ipowL_[i] ? i128_ld(ipowL_[i]) : 0.0L;
  E_[0]=LL;
}
int main(int argc, char **argv){
  if(argc > 1) return enum_q_main(argc, argv);
  char op[16];
  while(scanf("%%15s", op) == 1){
    if(!strcmp(op,"init")){
      int tt=(int)rll(); long long LL=rll();
      setup(tt, LL); smode=0; ck_nb=0; ck_nvar=0; tp_nm=0;
      printf("%%d", a6x_init());
    } else if(!strcmp(op,"E")){
      int n=(int)rll(); for(int i=1;i<=n;i++) E_[i]=rll();
      printf("ok");
    } else if(!strcmp(op,"consts")){
      piv(a6_ln2_); piv(a6_pi_);
    } else if(!strcmp(op,"log")){
      __int128 p=r128(), q=r128(); piv(iv_log(iv_div_pos(iv_i128(p), iv_i128(q))));
    } else if(!strcmp(op,"cospi")){
      long long p=rll(), q=rll(); piv(iv_cospi(p, q));
    } else if(!strcmp(op,"bank")){
      int M=(int)rll();
      ck_nb=1; ck_M_[0]=M; tp_nm=1; tp_mem_[0]=0; a6_mem_[0].ready=0;
      a6_member_init(0);
      a6_mem_t *mm=&a6_mem_[0];
      printf("%%d", mm->ok);
      if(mm->ok){ for(int dl=0;dl<2;dl++) for(int ia=0;ia<2;ia++) pld(mm->chi[dl][ia]); for(int k=1;k<64;k++) pld(mm->khi[k]); }
    } else if(!strcmp(op,"sums")){
      int n=(int)rll(), ok=a6x_sums(n);
      printf("%%d", ok);
      if(ok){ for(int i=1;i<=n;i++) p128(a6_A_[i]); for(int i=1;i<=n;i++) p128(a6_S_[i]); }
    } else if(!strcmp(op,"xiv")){
      int j=(int)rll(), dl=(int)rll(), ia=(int)rll(); long long a=rll(); int sh=(int)rll(); long long b=rll();
      __int128 num;
      a6_S_[j] = (__int128)a * ((__int128)1 << sh) + b;
      int ok = a6x_xnum(j, dl, ia, &num);
      printf("%%d", ok);
      if(ok) piv(iv_div_pos(iv_i128(num), iv_mul(iv_pt(2.0L), a6_ipL_[j])));
    } else if(!strcmp(op,"ehi")){
      int n=(int)rll(), dl=(int)rll(), ia=(int)rll(); long double out=0.0L;
      int ok = a6x_sums(n) && a6x_energy_hi(n, 0, dl, ia, &out);
      printf("%%d", ok); pld(out);
    } else if(!strcmp(op,"slice")){
      long long f=rll(); a6x_slice(f);
      printf("%%d", a6_F0_ok_);
      if(a6_F0_ok_) for(int ia=0;ia<2;ia++) for(int dl=0;dl<2;dl++) pld(a6_req0_[ia][dl]);
    } else if(!strcmp(op,"dead")){
      int n=(int)rll(), ia=(int)rll(), dl=(int)rll(), fl=(int)rll(), why=0;
      int r = a6x_case_dead(n, ia, dl, fl, -1, 0.0L, &why);
      printf("%%d %%d", r, why);
    } else if(!strcmp(op,"rng")){
      int n=(int)rll(), ia=(int)rll(), dl=(int)rll(); long long Eb=rll(); int side=(int)rll(), why=0;
      int r = a6x_range_dead(n, ia, dl, Eb, side, &why);
      printf("%%d %%d", r, why);
    } else if(!strcmp(op,"rall")){
      int n=(int)rll(), ia=(int)rll(), dl=(int)rll(); long long lo=rll(), hi=rll(); int guard=0;
      int r = a6x_range_all_dead(n, ia, dl, lo, hi, &guard);
      printf("%%d %%d", r, guard);
    } else if(!strcmp(op,"slack")){
      int n=(int)rll(), ia=(int)rll(), dl=(int)rll(); long double s=0.0L;
      int r = a6x_slack(n, ia, dl, 0, &s);
      printf("%%d", r); pld(s);
    } else if(!strcmp(op,"rows")){
      int n=(int)rll(), kmax=(int)rll(); static a6r_t R;
      a6r_rows(n, kmax, &R);
      printf("%%d", R.kok);
      for(int k=n+1;k<=R.kok;k++){ p128(R.base[k]); for(int i=0;i<=t-n;i++) p128(R.g[k][i]); }
    } else if(!strcmp(op,"tail") || !strcmp(op,"lat")){
      int is_lat = !strcmp(op,"lat");
      int n=(int)rll(), ia=(int)rll(), dl=(int)rll(); long long x0=rll();
      long double slack = is_lat ? rld() : 0.0L;
      int nr=(int)rll(), u = is_lat ? (int)rll() : 0, rows[64];
      long double lb[64], lg[64], sw[64];
      static double Qd[TPU][64];
      for(int a=0;a<nr;a++){ rows[a]=(int)rll()-n-1; lb[a]=rld(); lg[a]=rld(); sw[a]=1.0L; }
      for(int z=0;z<u;z++) for(int a=0;a<nr;a++) Qd[z][a]=(double)rld();
      a6t_reset(n); a6t_store(n, 0, 0, (__int128)x0, nr, rows, lb, lg);
      if(is_lat){
        a6l_store(n, u, nr, rows, sw, Qd);
        lat_exact_gram_max = 0.0;
        int rc = a6l_decide(n, 0, ia, dl, slack);
        printf("%%d %%.12g", rc, lat_exact_gram_max);
      } else {
        long double pen=0.0L; int ok=a6t_pen_lo(n, 0, 0, ia, dl, &pen);
        printf("%%d", ok); pld(pen);
      }
    } else if(!strcmp(op,"latraw")){
      int u=(int)rll(); long double slack=rld(); int have_dual=(int)rll(); long double nl=rld(), dhi=rld();
      a6l_rec_t *r=&a6l_[2]; memset(r, 0, sizeof *r); r->u=u; r->have=1;
      for(int i=0;i<u;i++) r->Bhi[i]=rld();
      for(int z=0;z<u;z++) r->a0[0][z]=iv_pt(rld());
      for(int z=0;z<u;z++) for(int i=0;i<u;i++) r->gam[z][i]=iv_pt(rld());
      for(int z=0;z<u;z++) for(int y=0;y<u;y++) r->gq[z][y]=iv_pt(rld());
      for(int z=0;z<u;z++) r->p0[0][z]=iv_pt(rld());
      int left=0, rc=a6l_solve(r, 0, 2, 0, 0, iv_pt(0.0L), slack, have_dual, nl, dhi, 0, &left);
      printf("%%d %%d", rc, left);
    } else if(!strcmp(op,"ld")){
      int n=(int)rll(), Ns=(int)rll(); __int128 S[64]; long double out=0.0L;
      for(int d=0;d<=n;d++) S[d]=r128();
      int ok = a6x_logdet_hi(n, S, Ns, &out);
      printf("%%d", ok); pld(out);
    } else if(!strcmp(op,"toep")){
      int n=(int)rll(), ia=(int)rll(), dl=(int)rll(); long double q0=rld(), q4=rld(), sp=0.0L, jt=0.0L;
      int got = a6x_sums(n) ? a6x_toep_hi(n, ia, dl, 1, q0, q4, &sp, &jt) : 0;
      printf("%%d", got); pld(sp); pld(jt);
    } else if(!strcmp(op,"recll")){
      int isnan_=(int)rll(); long double x=rld(); int side=(int)rll();
      long long v = rec_ll(isnan_ ? (long double)NAN : x, side);
      printf("%%lld %%lld", v, rec_sat_hits);
    } else if(!strcmp(op,"rectop")){
      long double x=rld();
      printf("%%lld", rec_top(3, (double)x));
    } else if(!strcmp(op,"rectopc")){                          // level n with the prefix cap E_n <= cap
      int n=(int)rll(); long long cap=rll(); long double x=rld();
      npre=n; ehi[n]=cap;
      printf("%%lld", rec_top(n, (double)x));
    } else if(!strcmp(op,"rectopn")){                          // a NaN top at level n with the prefix cap
      int n=(int)rll(); long long cap=rll();
      npre=n; ehi[n]=cap;
      printf("%%lld", rec_top(n, (double)NAN));
    } else if(!strcmp(op,"noslice")){                          // no slice: every certified check is left open
      a6_F0_ok_=0; printf("ok");
    } else if(!strcmp(op,"mix")){                              // give back the mask bits that are not proven dead
      int which=(int)rll(), n=(int)rll(), before=(int)rll(), cm=(int)rll(), dead; double ck0=0.0, ck1=0.0;
      if(which==0) dead = en_mask_fix(n, before, &cm, &ck0, &ck1);
      else { tzp_exact_on = (which==1); dead = a6_toep_mask_fix(n, before, &cm, 0.0, 0.0); }
      printf("%%d %%d", cm, dead);
    } else if(!strcmp(op,"mode1")){                            // the plain-mode forms: A0, A1, B0, B1 = 1..4
      static const int MD[5]={0, MODE_A0, MODE_A1, MODE_B0, MODE_B1};
      int which=(int)rll(), md=(int)rll(), n=(int)rll(), ok; double ck0=0.0, ck1=0.0;
      mode=MD[md];
      if(which==0) ok = en_mode_ok(n, &ck0, &ck1);
      else { tzp_exact_on = (which==1); ok = a6_toep_mode_ok(n, 0.0, 0.0); }
      mode=MODE_RAW;
      printf("%%d", ok);
    } else if(!strcmp(op,"amb")){                              // a moment-search branch the float search calls dead
      am_exact_on=(int)rll(); int n=(int)rll(), ia=(int)rll(), dl=(int)rll();
      long long before = am_exact_guard + am_exact_refuse;
      int f = am_branch_feasible(n, ia, dl, 0.0, 1.0, 1.0);
      printf("%%d %%lld", f, am_exact_guard + am_exact_refuse - before);
    } else if(!strcmp(op,"dirmom")){                           // the float direct test proposes; then a moment-search branch
      int n=(int)rll(), s=(int)rll(), ia=(int)rll(), dl=(int)rll(), k=n-1;
      __int128 A[TZX_MAXN+1], S[TZX_MAXN+1];
      if(!tzx_power_sums(n, A, S)) return 6;
      for(int i=1;i<=n;i++){ AZ_[i]=A[i]; SZ_[i]=S[i]; }
      for(int i=0;i<=k;i++) vb_phi_[k][i] = (i==k) ? 1.0L : 0.0L;   // float state: Phi_k = z^k, beta_k = 1 and
      vb_beta_[k]=1.0L; vb_c_[n]=2.0L*s; tz_ok_[k]=1; tz_ok_[n]=0;  // alpha = 2s, so 1 - alpha^2 = -3: "infeasible"
      long long keep0=tz_exact_keep, conf0=tz_exact_confirm, ref0=am_exact_guard+am_exact_refuse;
      tz_exact_on=0; int d_float = vb_levinson(n);
      tz_exact_on=1; int d = vb_levinson(n);
      am_exact_on=0; int f_float = am_branch_feasible(n, ia, dl, 0.0, 1.0, 1.0);
      am_exact_on=1; int f = am_branch_feasible(n, ia, dl, 0.0, 1.0, 1.0);
      tz_exact_on=0; am_exact_on=0;
      printf("%%d %%d %%lld %%lld %%d %%d %%d %%lld", d_float, d, tz_exact_keep-keep0, tz_exact_confirm-conf0, tz_ok_[n],
             f_float, f, am_exact_guard+am_exact_refuse-ref0);
    } else return 5;
    putchar('\n');
  }
  return 0;
}
'''


# ---------------------------------------------------------------- exact reference arithmetic
def D(x):
    x = Fraction(x)
    return Decimal(x.numerator) / Decimal(x.denominator)


def d_atan_inv(q):                       # atan(1/q)
    x, s, k, q2 = Decimal(1) / q, Decimal(0), 0, q * q
    while abs(x) > Decimal(10) ** -70:
        s += x / (2 * k + 1) * (-1) ** k
        x /= q2
        k += 1
    return s


PI = 16 * d_atan_inv(5) - 4 * d_atan_inv(239)


def d_cos(x):
    term, s, k, x2 = Decimal(1), Decimal(0), 0, x * x
    while abs(term) > Decimal(10) ** -70:
        s += term
        k += 2
        term = -term * x2 / (k * (k - 1))
    return s


def d_cospi(p, q):                       # cos(pi p / q)
    return d_cos(PI * (Fraction(p, q) % 2).numerator / (Fraction(p, q) % 2).denominator)


def bank(M, N):
    """Exact (60-digit) bank constants: kappa_0..kappa_{M-1}, const(dl, ia)."""
    lg = [None] + [(2 * d_cospi(M - 2 * m, 2 * M)).ln() for m in range(1, M)]
    cs = [d_cospi(2 * j, M) for j in range(M)]
    G = [sum(cs[k * m % M] * lg[m] for m in range(1, M)) for k in range(M)]
    v0 = 1 - Decimal(M) / 2 - G[1]
    kap = [(v0 + Decimal(M).ln()) / M]
    kap += [2 * ((M - k) * (G[k] + v0) + k - Decimal(M) / 2) / (M * M) for k in range(1, M)]
    kpi = kap[0] + sum((-1) ** k * kap[k] for k in range(1, M))
    const = {}
    for dl in (0, 1):
        for ia in (0, 1):
            q, q2 = Decimal(dl + ia) / 2, Decimal(dl + ia) / 4
            const[dl, ia] = kap[0] * (N + q) ** 2 - (N + q2) * v0 - (kpi / 2 if dl and ia else 0)
    return kap, const


def a_low(t, E):
    """A_0..A_m from E_0..E_m:  A_i = sum_{h<=i} (-1)^h E_h C(2(t-h), i-h)."""
    return [sum((-1) ** h * E[h] * comb(2 * (t - h), i - h) for h in range(i + 1)) for i in range(len(E))]


def a_full(t, A):                        # A_0..A_t -> A_0..A_2t (A_j = A_{2t-j})
    return list(A) + [A[2 * t - j] for j in range(t + 1, 2 * t + 1)]


def s_of(t, L, A, kmax):
    """L^k c_k for k <= kmax by Newton's identities (A_i = 0 past the end of A)."""
    S = [2 * t]
    for m in range(1, kmax + 1):
        acc = m * A[m] * L ** (m - 1) if m < len(A) else 0
        acc += sum(A[i] * L ** (i - 1) * S[m - i] for i in range(1, m) if i < len(A))
        S.append(-acc)
    return S


def xk(L, S, k, dl, ia):                 # c_k + o_k
    return Fraction(2 * S[k] + ((-1) ** k * dl + ia) * L ** k, 2 * L ** k)


def req(t, L, F0, dl, ia, extra=0):      # the log D a case needs (60 digits)
    N = 2 * t
    d = N + dl + (3 if ia else 2)
    return -(d + N) * Decimal(L).ln() - N * D(Fraction(F0 - extra, N)).ln()


def fl(x):                               # a float as "m e" with x = m * 2^e
    num, den = float(x).as_integer_ratio()
    return f'{num} {-(den.bit_length() - 1)}'


def solve(Mx, rhs):                      # exact Gauss-Jordan, Fractions
    n = len(Mx)
    a = [list(map(Fraction, row)) + [Fraction(r)] for row, r in zip(Mx, rhs)]
    for c in range(n):
        p = next(r for r in range(c, n) if a[r][c] != 0)
        a[c], a[p] = a[p], a[c]
        a[c] = [v / a[c][c] for v in a[c]]
        for r in range(n):
            if r != c and a[r][c] != 0:
                a[r] = [v - a[r][c] * w for v, w in zip(a[r], a[c])]
    return [a[r][n] for r in range(n)]


def det(Mx):
    a, n, d = [list(map(Fraction, r)) for r in Mx], len(Mx), Fraction(1)
    for c in range(n):
        p = next((r for r in range(c, n) if a[r][c] != 0), None)
        if p is None:
            return Fraction(0)
        if p != c:
            a[c], a[p] = a[p], a[c]
            d = -d
        d *= a[c][c]
        for r in range(c + 1, n):
            f = a[r][c] / a[c][c]
            a[r] = [v - f * w for v, w in zip(a[r], a[c])]
    return d


# Q(x) = 2 (x-1)(x-3)(x^2-4x+2)(x^2-5x+5): six different roots in (0, 4), so a real lift with t = 6, L = 2.
def _q6():
    p = [1]
    for f in ([1, -1], [1, -3], [1, -4, 2], [1, -5, 5]):
        p = [sum(p[i] * f[j - i] for i in range(len(p)) if 0 <= j - i < len(f)) for j in range(len(p) + len(f) - 1)]
    return [2 * abs(c) for c in p]       # E_h = (-1)^h * coefficient: all positive here


T6, L6, E6 = 6, 2, _q6()


@unittest.skipUnless(CC, 'gcc not found')
class A6FixFirst(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        d = cls.tmp.name
        with open(SRC, 'rb') as fh:
            src = fh.read().decode().replace('\r\n', '\n')
        plain = os.path.join(d, 'enum_q.c')
        with open(plain, 'w', newline='\n') as fh:
            fh.write(src)
        with open(os.path.join(d, 'driver.c'), 'w', newline='\n') as fh:
            fh.write(DRIVER % {'src': plain.replace('\\', '/')})
        cls.exe = os.path.join(d, 'a6_driver')
        r = subprocess.run([CC, '-O0', '-o', cls.exe, os.path.join(d, 'driver.c'), '-lm'], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[-2000:]
        cls.bank12 = None

    def drive(self, lines):
        r = subprocess.run([self.exe], input='\n'.join(lines) + '\n', capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout.split('\n')[:-1]
        self.assertEqual(len(out), len(lines))
        return [o.split() for o in out]

    @staticmethod
    def lds(tok):                        # the " m e" pairs of a line as Fractions
        return [Fraction(int(tok[i])) * Fraction(2) ** int(tok[i + 1]) for i in range(0, len(tok), 2)]

    def encloses(self, lo, hi, exact, width, ref_err=0):
        self.assertLessEqual(D(lo), exact + ref_err)         # ref_err: the error of the 60-digit reference
        self.assertGreaterEqual(D(hi), exact - ref_err)
        self.assertLess(hi - lo, width)

    def node6(self, extra=()):
        """Driver preamble for the t = 6, L = 2 examples with the M = 12 bank member."""
        return ['init 6 2', 'bank 12'] + list(extra)

    def weights12(self):
        if type(self).bank12 is None:
            out = self.drive(self.node6())
            v = self.lds(out[1][1:])
            type(self).bank12 = ({(dl, ia): v[2 * dl + ia] for dl in (0, 1) for ia in (0, 1)}, [None] + v[4:])
        return type(self).bank12

    # ---- (a) interval layer ----
    def test_a_enclosures(self):
        logs = [(2, 1), (3, 1), (1, 3), (34, 1), (100000, 1), (7, 5), (10 ** 30 + 1, 10 ** 30), (1, 10 ** 12), (12345678901234567890, 7)]
        coss = [(0, 5), (1, 3), (1, 34), (5, 34), (17, 34), (33, 34), (35, 34), (-3, 7), (2, 5), (99, 100)]
        out = self.drive(['init 6 2', 'consts'] + [f'log {p} {q}' for p, q in logs] + [f'cospi {p} {q}' for p, q in coss])
        self.assertEqual(out[0], ['1'])
        c = self.lds(out[1])
        self.encloses(c[0], c[1], Decimal(2).ln(), Fraction(1, 10 ** 17))
        self.encloses(c[2], c[3], PI, Fraction(1, 10 ** 16))
        for (p, q), o in zip(logs, out[2:]):
            lo, hi = self.lds(o)
            self.encloses(lo, hi, D(Fraction(p, q)).ln(), Fraction(1, 10 ** 15))
        for (p, q), o in zip(coss, out[2 + len(logs):]):
            lo, hi = self.lds(o)
            self.encloses(lo, hi, d_cospi(p, q), Fraction(1, 10 ** 16), Decimal(10) ** -50)
        lo, hi = self.lds(out[2 + len(logs) + coss.index((17, 34))])
        self.assertTrue(lo <= 0 <= hi)                       # cos(pi/2) = 0 exactly

    # ---- (b) bank constants ----
    def test_b_bank_34_log_34(self):
        out = self.drive(['init 17 2', 'bank 34'])
        self.assertEqual(out[1][0], '1')
        v = self.lds(out[1][1:])
        kap, const = bank(34, 34)
        target = 34 * Decimal(34).ln()                      # the review's input: zero moments, plain case
        self.assertLess(abs(const[0, 0] - target), Decimal(10) ** -50)
        self.assertGreaterEqual(D(v[0]), target)
        self.assertLess(D(v[0]) - target, Decimal(10) ** -13)
        for dl in (0, 1):
            for ia in (0, 1):
                got = D(v[2 * dl + ia])
                self.assertGreaterEqual(got, const[dl, ia])
                self.assertLess(got - const[dl, ia], Decimal(10) ** -12)
        for k in range(1, 34):
            got = D(v[4 + k - 1])
            if k < 33:
                self.assertLess(kap[k], 0)                  # the proven sign: kappa_k <= 0,
            else:
                self.assertLess(abs(kap[k]), Decimal(10) ** -50)     # with kappa_{M-1} = 0 exactly
            self.assertGreaterEqual(got, kap[k])
            self.assertLessEqual(got, 0)
            self.assertLess(got - kap[k], Decimal(10) ** -16)
        self.assertTrue(all(x == 0 for x in v[4 + 33:]))    # no weight from k = M on

    # ---- (c) energy ----
    def test_c_energy_upper_bound(self):
        rng = random.Random(940)
        cases = [(17, 15, 15, [15 * 2 ** j * comb(17, j) for j in range(16)], 34)]    # the review's large input
        for _ in range(6):
            n = rng.randrange(2, 6)
            cases.append((T6, L6, n, E6[:1] + [e + rng.randrange(-3, 4) for e in E6[1:n + 1]], 12))
        for t, L, n, E, M in cases:
            kap, const = bank(M, 2 * t)
            A, S = a_low(t, E), None
            S = s_of(t, L, A, n)
            lines = [f'init {t} {L}', f'bank {M}', 'E %d %s' % (n, ' '.join(map(str, E[1:]))), f'sums {n}']
            lines += [f'ehi {n} {dl} {ia}' for dl in (0, 1) for ia in (0, 1)]
            out = self.drive(lines)
            self.assertEqual(out[3][0], '1')
            self.assertEqual([int(x) for x in out[3][1:]], A[1:] + S[1:])
            for (dl, ia), o in zip([(d, i) for d in (0, 1) for i in (0, 1)], out[4:]):
                self.assertEqual(o[0], '1')
                got = D(self.lds(o[1:])[0])
                exact = const[dl, ia] + sum(kap[j] * D(xk(L, S, j, dl, ia)) ** 2 for j in range(1, n + 1))
                self.assertGreaterEqual(got, exact)
                self.assertLess(got - exact, Decimal(10) ** -12 * (1 + abs(exact)))
        # the large input is L (1 + z^2)^17: c_k = 34 cos(k pi / 2)
        t, L, n, E, M = cases[0]
        S = s_of(t, L, a_low(t, E), n)
        self.assertEqual([Fraction(S[k], L ** k) for k in range(1, 5)], [0, -34, 0, 34])

    def test_c_half_integer_offset_is_exact(self):
        # c_7 = -1/2 + 2^-70 at L = 1024 (L^7 = 2^70), offset +1/2: the sum is 2^-70, not 0
        out = self.drive(['init 8 1024', 'xiv 7 0 1 -1 69 1'])
        self.assertEqual(out[1][0], '1')
        lo, hi = self.lds(out[1][1:])
        x = Fraction(1, 2 ** 70)
        self.assertTrue(0 < lo <= x <= hi)
        self.assertLess(hi - lo, x / 2 ** 60)

    # ---- (d) decisions ----
    def exact_parts(self, t, L, E, n, dl, ia, F0, kap, const):
        """Exactly (60 digits): U_n, the two endpoint maxima, and the need raised by the endpoint extras
        (None when the extras alone leave no room)."""
        S = s_of(t, L, a_low(t, E[:n + 1]), n)
        U = const[dl, ia] + sum(kap[j] * D(xk(L, S, j, dl, ia)) ** 2 for j in range(1, n + 1))
        q0 = q4 = None
        if n >= 2 and dl and E[n] > 0 and E[n - 1] > 0:
            rho = Fraction(E[n] * comb(t, n - 1), E[n - 1] * comb(t, n))
            q0 = Fraction(E[n], comb(t, n)) * rho ** (t - n)
        if n >= 2 and ia:
            ew = [sum((-1) ** i * comb(t - i, m - i) * 4 ** (m - i) * E[i] for i in range(m + 1)) for m in (n - 1, n)]
            if ew[0] > 0 and ew[1] > 0:
                q4 = Fraction(ew[1], comb(t, n)) * Fraction(ew[1] * comb(t, n - 1), ew[0] * comb(t, n)) ** (t - n)
        extra = Fraction(0)
        if q0:
            extra += Fraction(1, 2 if ia else 1) / q0
        if q4:
            extra += Fraction(1, 2 if dl else 1) / q4
        R = None if extra >= F0 else max(req(t, L, F0, dl, ia), req(t, L, F0, dl, ia, extra))
        return S, U, q0, q4, R

    def exact_dead(self, t, L, E, n, dl, ia, F0, kap, const, with_q):
        """True when one of the inequalities the code may use holds exactly (60 digits)."""
        S, U, q0, q4, R = self.exact_parts(t, L, E, n, dl, ia, F0, kap, const)
        if U < req(t, L, F0, dl, ia):
            return True
        if not with_q or n < 2:
            return False
        if R is None or U < R:
            return True
        if (dl or ia) and (not dl or q0) and (not ia or q4):
            U0 = const[0, 0] + sum(kap[j] * D(xk(L, S, j, 0, 0)) ** 2 for j in range(1, n + 1))
            if dl:
                U0 += D(q0 / L).ln()
            if ia:
                U0 += D(q4 / L).ln()
            return U0 < R
        return False

    def test_d_case_dead_is_never_claimed_wrongly(self):
        rng = random.Random(9403)
        kap, const = bank(12, 12)
        claimed = kept = slacks = 0
        for _ in range(8):
            n = rng.randrange(2, 6)
            # a real prefix with its last two entries moved a little: the moments stay of ordinary size
            E = E6[:n - 1] + [E6[n - 1] + rng.randrange(-1, 2), E6[n] + rng.randrange(-3, 4)]
            S = s_of(T6, L6, a_low(T6, E), n)
            U = const[0, 0] + sum(kap[j] * D(xk(L6, S, j, 0, 0)) ** 2 for j in range(1, n + 1))
            # an F0 at which the plain case is close to the border, and its integer neighbours
            f_mid = min(int(12 * (-(U + 26 * Decimal(L6).ln()) / 12).exp() * L6 * L6), 10 ** 15)
            for f0 in sorted({max(1, f_mid + k) for k in (-40, -1, 0, 1, 2, 40)}):
                F0 = Fraction(f0, L6 * L6)
                cases = [(ia, dl, flg) for ia in (0, 1) for dl in (0, 1) for flg in (0, 1)]
                lines = self.node6(['E %d %s' % (n, ' '.join(map(str, E[1:]))), f'slice {f0}'])
                pairs = [(ia, dl) for ia in (0, 1) for dl in (0, 1)]
                out = self.drive(lines + [f'dead {n} {ia} {dl} {flg}' for ia, dl, flg in cases]
                                 + [f'slack {n} {ia} {dl}' for ia, dl in pairs])
                for (ia, dl), o in zip(pairs, out[4 + len(cases):]):    # the room left for the tail terms
                    _, U, _, _, R = self.exact_parts(T6, L6, E, n, dl, ia, F0, kap, const)
                    if R is None:
                        self.assertEqual(o[0], '2')
                        continue
                    self.assertEqual(o[0], '1')
                    got = D(self.lds(o[1:])[0])
                    self.assertGreaterEqual(got, U - R)     # never below the exact room
                    self.assertLess(got - (U - R), Decimal(10) ** -9)
                    slacks += 1
                self.assertEqual(out[3][0], '1')
                r0 = self.lds(out[3][1:])
                for ia in (0, 1):
                    for dl in (0, 1):                      # the need without extras, from below and close
                        ex = req(T6, L6, F0, dl, ia)
                        self.assertLessEqual(D(r0[2 * ia + dl]), ex)
                        self.assertLess(ex - D(r0[2 * ia + dl]), Decimal(10) ** -13)
                for (ia, dl, flg), o in zip(cases, out[4:4 + len(cases)]):
                    dead, why = int(o[0]), int(o[1])
                    self.assertNotEqual(why, 0)             # no guard fires on these inputs
                    if dead:
                        claimed += 1
                        self.assertTrue(self.exact_dead(T6, L6, E, n, dl, ia, F0, kap, const, flg), (E, f0, ia, dl, flg))
                    else:
                        kept += 1
                    if not flg:                             # and it is claimed whenever there is clear room
                        S2 = s_of(T6, L6, a_low(T6, E), n)
                        Ux = const[dl, ia] + sum(kap[j] * D(xk(L6, S2, j, dl, ia)) ** 2 for j in range(1, n + 1))
                        if Ux < req(T6, L6, F0, dl, ia) - Decimal(10) ** -12:
                            self.assertEqual(dead, 1)
        self.assertGreater(claimed, 20)
        self.assertGreater(kept, 20)
        self.assertGreater(slacks, 100)
        print(f'\n(d) case dead: {claimed} claims, each exact; {kept} kept; {slacks} slack values exact')

    def test_d_range_claims_hold_for_every_member(self):
        rng = random.Random(94031)
        kap, const = bank(12, 12)

        def dead_at(E, n, dl, ia, F0, lvl):
            S = s_of(T6, L6, a_low(T6, E[:lvl + 1]), lvl)
            U = const[dl, ia] + sum(kap[j] * D(xk(L6, S, j, dl, ia)) ** 2 for j in range(1, lvl + 1))
            return U < req(T6, L6, F0, dl, ia)

        half = whole = 0
        for _ in range(5):
            n = rng.randrange(2, 5)
            E = E6[:1] + [e + rng.randrange(-1, 2) for e in E6[1:n + 1]]
            f0 = rng.choice((30, 60, 120))
            F0 = Fraction(f0, L6 * L6)
            ia, dl = rng.choice(((0, 0), (1, 1), (1, 0), (0, 1)))
            pts = [E[n] + k for k in range(-60, 61, 6)]
            wins = [(E[n] - 12, E[n] + 12), (E[n] + 30, E[n] + 50), (E[n] - 50, E[n] - 30), (E[n] - 80, E[n] + 80)]
            lines = self.node6(['E %d %s' % (n, ' '.join(map(str, E[1:]))), f'slice {f0}'])
            lines += [f'rng {n} {ia} {dl} {eb} {side}' for eb in pts for side in (-1, 1)]
            lines += [f'rall {n} {ia} {dl} {lo} {hi}' for lo, hi in wins]
            out = self.drive(lines)[4:]
            k = 0
            for eb in pts:
                for side in (-1, 1):
                    if out[k][0] == '1':
                        half += 1
                        for step in range(0, 45):           # every member on that side, exactly
                            Ex = E[:n] + [eb + side * step]
                            self.assertTrue(dead_at(Ex, n, dl, ia, F0, n), (E, eb, side, step))
                    k += 1
            for lo, hi in wins:
                if out[k][0] == '1':
                    whole += 1
                    if not dead_at(E, n, dl, ia, F0, n - 1):
                        for e in range(lo, hi + 1):
                            self.assertTrue(dead_at(E[:n] + [e], n, dl, ia, F0, n), (E, lo, hi, e))
                k += 1
        self.assertGreater(half, 5)
        print(f'\n(d) ranges: {half} half-line and {whole} whole-range claims, each member exact')

    # ---- (e) tail ----
    def tail_setup(self, rng, n, dl, ia, shift=0, mild=False):
        """A level-n node of the t = 6 example: exact rows, weights and the least-squares dual vector.

        mild: move only the last two entries of the real prefix, so that completions stay inside the
        coefficient box; otherwise every entry moves and the moments become large."""
        t, L, u = T6, L6, T6 - n
        if mild:
            E = E6[:n - 1] + [E6[n - 1] + rng.randrange(-1, 2), E6[n] + rng.randrange(-2, 3)]
        else:
            E = E6[:1] + [e + rng.randrange(-2, 3) for e in E6[1:n + 1]]
        A = a_low(t, E)
        out = self.drive(self.node6(['E %d %s' % (n, ' '.join(map(str, E[1:]))), f'rows {n} {2 * n - 1}']))
        tok = out[3]
        ks = list(range(n + 1, 2 * n))
        self.assertEqual(int(tok[0]), 2 * n - 1)
        vals = [int(x) for x in tok[1:]]
        rows = {k: (vals[i * (u + 2)], vals[i * (u + 2) + 1: (i + 1) * (u + 2)]) for i, k in enumerate(ks)}
        _, khi = self.weights12()
        w = {k: -khi[k] for k in range(1, 12)}

        def r_aff(k, an, x):             # c_k + o_k from the affine row
            base, g = rows[k]
            num = base + g[0] * an + sum(gi * xi for gi, xi in zip(g[1:], x))
            return Fraction(2 * num + ((-1) ** k * dl + ia) * L ** k, 2 * L ** k)

        def lam_at(an):                  # W (b + G x*) for the real least-squares x*
            b = [r_aff(k, an, [0] * u) for k in ks]
            G = [[Fraction(rows[k][1][1 + i], L ** k) for i in range(u)] for k in ks]
            H = [[sum(w[k] * G[a][i] * G[a][j] for a, k in enumerate(ks)) for j in range(u)] for i in range(u)]
            xs = solve(H, [-sum(w[k] * G[a][i] * b[a] for a, k in enumerate(ks)) for i in range(u)])
            rho = [b[a] + sum(G[a][i] * xs[i] for i in range(u)) for a in range(len(ks))]
            return [w[k] * rho[a] for a, k in enumerate(ks)], sum(w[k] * rho[a] ** 2 for a, k in enumerate(ks)), xs, G

        x0 = A[n] - shift
        if len(ks) < u:                  # fewer rows than unknowns: no least-squares vector, rows only
            return dict(E=E, A=A, ks=ks, rows=rows, w=w, r_aff=r_aff, x0=x0, u=u, n=n)
        lam0, _, _, _ = lam_at(x0)
        lam1, _, _, _ = lam_at(x0 + 1)
        lam, pmin, xs, G = lam_at(A[n])
        return dict(E=E, A=A, ks=ks, rows=rows, w=w, r_aff=r_aff, x0=x0, lb=[float(v) for v in lam0],
                    lg=[float(b - a) for a, b in zip(lam0, lam1)], pmin=pmin, xs=xs, G=G, u=u, n=n)

    def full_energy(self, nd, x, dl, ia, kmax=11):
        """Exact weighted energy of rows n+1..kmax for the completion A_{n+1..t} = x."""
        A = a_full(T6, nd['A'][:nd['n'] + 1] + list(x))
        S = s_of(T6, L6, A, kmax)
        return sum(nd['w'][k] * xk(L6, S, k, dl, ia) ** 2 for k in range(nd['n'] + 1, kmax + 1))

    def test_e_rows_are_newton_identities(self):
        rng = random.Random(9404)
        for n in (3, 4, 5):
            nd = self.tail_setup(rng, n, 0, 0)
            for _ in range(6):
                x = [rng.randrange(-900, 901) for _ in range(nd['u'])]
                S = s_of(T6, L6, a_full(T6, nd['A'][:n + 1] + x), 2 * n - 1)
                for k in nd['ks']:
                    base, g = nd['rows'][k]
                    self.assertEqual(S[k], base + g[0] * nd['A'][n] + sum(gi * xi for gi, xi in zip(g[1:], x)))

    def test_e_tail_penalty_is_a_lower_bound(self):
        rng = random.Random(9405)
        reached = 0
        for n, dl, ia, shift in ((4, 0, 0, 0), (4, 1, 1, 0), (4, 0, 0, 5), (5, 1, 1, -3), (4, 1, 0, 7), (5, 0, 1, 0)):
            nd = self.tail_setup(rng, n, dl, ia, shift)
            line = 'tail %d %d %d %d %d ' % (n, ia, dl, nd['x0'], len(nd['ks']))
            line += ' '.join(f'{k} {fl(b)} {fl(g)}' for k, b, g in zip(nd['ks'], nd['lb'], nd['lg']))
            out = self.drive(self.node6(['E %d %s' % (n, ' '.join(map(str, nd['E'][1:]))), line]))
            ok, pen = int(out[3][0]), self.lds(out[3][1:])[0]
            if nd['pmin'] == 0:
                self.assertEqual(ok, 0)
                continue
            self.assertEqual(ok, 1)
            self.assertLessEqual(pen, nd['pmin'])           # never above the exact real minimum
            if all(abs(x) <= L6 * comb(12, n + 1 + i) for i, x in enumerate(nd['xs'])):
                self.assertGreater(pen, nd['pmin'] * (1 - Fraction(1, 10 ** 6)))
                reached += 1
            for _ in range(5):                              # and so below every completion in the box
                x = [rng.randrange(-L6 * comb(12, n + 1 + i), L6 * comb(12, n + 1 + i) + 1) for i in range(nd['u'])]
                self.assertLessEqual(pen, sum(nd['w'][k] * nd['r_aff'](k, nd['A'][n], x) ** 2 for k in nd['ks']))
                self.assertLessEqual(pen, self.full_energy(nd, x, dl, ia, 2 * n - 1))
        self.assertGreater(reached, 2)

    def test_e_tail_penalty_with_any_vector(self):
        # The bound must hold for ANY vector, not only the least-squares one: the box term pays for
        # the part of the vector that is not orthogonal to the unknown columns.
        rng = random.Random(94051)
        certified = 0
        for trial in range(6):
            dl, ia = ((0, 0), (1, 1), (1, 0))[trial % 3]
            nd = self.tail_setup(rng, 4, dl, ia, mild=True)
            box = [L6 * comb(12, 5 + i) for i in range(nd['u'])]
            if not all(abs(x) <= b for x, b in zip(nd['xs'], box)):
                continue
            lines = []
            for size in (1e-13, 1e-11, 1e-9, 1e-6, 1e-2, 0.5):
                lb = [v * (1 + size * rng.uniform(-1, 1)) for v in nd['lb']]
                lines.append('tail 4 %d %d %d %d ' % (ia, dl, nd['x0'], len(nd['ks']))
                             + ' '.join(f'{k} {fl(b)} 0 0' for k, b in zip(nd['ks'], lb)))
            out = self.drive(self.node6(['E 4 %s' % ' '.join(map(str, nd['E'][1:]))] + lines))
            for o in out[3:]:
                if o[0] == '1':
                    certified += 1
                    self.assertLessEqual(self.lds(o[1:])[0], nd['pmin'])     # the minimum lies in the box
        self.assertGreater(certified, 3)

    def test_e_tail_fails_open(self):
        nd = self.tail_setup(random.Random(1), 4, 0, 0)
        pre = self.node6(['E 4 %s' % ' '.join(map(str, nd['E'][1:]))])
        good = ' '.join(f'{k} {fl(b)} {fl(g)}' for k, b, g in zip(nd['ks'], nd['lb'], nd['lg']))
        zero = ' '.join(f'{k} 0 0 0 0' for k in nd['ks'])
        far = nd['x0'] - 2 ** 53                             # X outside the range the intervals are built for
        out = self.drive(pre + [f'tail 4 0 0 {nd["x0"]} 3 {zero}', f'tail 4 0 0 {far} 3 {good}',
                                f'tail 9 0 0 {nd["x0"]} 3 {good}'])
        self.assertEqual([o[0] for o in out[3:]], ['0', '0', '0'])

    # ---- (f) lattice ----
    def test_f_joint_counterexample_keeps_its_point(self):
        # Review finding 2: unit weights, columns e1 and e2 in R^3, a = (2, 0, 1), box |x_j| <= 1,
        # dual vector (1, 0, 1). The boxed penalty is 2. With budget 2.1 the float rule leaves 0.1 for
        # (2 + x_1)^2 + x_2^2 and finds no point, but (-1, 0) costs exactly 2.
        ident, one, zero = '1 0 0 0 0 0 1 0', '1 0', '0 0'
        def raw(slack, dual=1):
            return (f'latraw 2 {fl(slack)} {dual} 2 0 2 0 {one} {one} 2 0 {zero} {ident} {ident} {one} {zero}')
        out = self.drive(['init 6 2', raw(2.1), raw(2.0), raw(2.1, 0), raw(1.9), raw(0.9), raw(0.9, 0)])
        self.assertEqual(out[1], ['0', '1'])                # kept: a point is left, and it is (-1, 0)
        self.assertEqual(out[2], ['0', '1'])                # budget exactly 2: the point costs exactly 2, kept
        self.assertEqual(out[3], ['0', '1'])                # no dual vector: still kept
        self.assertEqual(out[4][0], '2')                    # budget 1.9 < 2: the dual bound alone rejects
        self.assertEqual(out[5][0], '2')                    # budget 0.9: the same
        self.assertEqual(out[6][0], '1')                    # and without it the listing does: (2 + x_1)^2 >= 1 > 0.9

    def test_f_joint_factor_counts_the_dual_vector_in_every_row(self):
        # Unit weights in R^3, columns e1 and e2, a = (64, 4, 26), box |x_j| <= 1. Vectors: e1,
        # (1, 1/8, 0) and the dual vector (1, 0, 1). The point (0, 0) has energy |a|^2 = 4788, so with
        # slack 4788 it must be kept. Its three functionals give 64^2 + 64.5^2 + 90^2/2 = 12306.25, that is
        # 2.570 * slack: a factor from the dual vector's own row alone (2.414) would reject the point.
        self.assertEqual(64 ** 2 + 4 ** 2 + 26 ** 2, 4788)
        self.assertGreater(Fraction(1230625, 100), Fraction(2415, 1000) * 4788)
        line = 'latraw 2 4788 0 1 89 0 2 0  1 0 1 0  64 0 129 -1  1 0 0 0 1 0 1 -3  1 0 1 0 1 0 65 -6  1 0 1 0'
        out = self.drive(['init 6 2', line, line.replace('4788 0 1 89', '3960 0 1 89')])
        self.assertEqual(out[1], ['0', '1'])
        self.assertEqual(out[2][0], '2')                    # slack below the dual bound 89^2 / 2 = 3960.5

    def test_f_lattice_never_confirms_a_point_that_fits(self):
        rng = random.Random(9406)
        seen = {1: 0, 2: 0, 0: 0, -1: 0, -2: 0}
        for trial in range(6):
            dl, ia = ((0, 0), (1, 1))[trial % 2]
            nd = self.tail_setup(rng, 4, dl, ia, mild=True)
            ks, u, w = nd['ks'], nd['u'], nd['w']
            # projection directions: Gram-Schmidt of the weighted columns, in floats
            cols = [[float(w[k]) ** 0.5 * float(nd['G'][a][i]) for a, k in enumerate(ks)] for i in range(u)]
            Q = []
            for c in cols:
                v = list(c)
                for q in Q:
                    d = sum(a * b for a, b in zip(v, q))
                    v = [a - d * b for a, b in zip(v, q)]
                nrm = sum(a * a for a in v) ** 0.5
                Q.append([a / nrm for a in v])
            lam = [[float(w[k]) ** 0.5 * Q[z][a] for a, k in enumerate(ks)] for z in range(u)]
            ctr = [round(x) for x in nd['xs']]
            box = [L6 * comb(12, 5 + i) for i in range(u)]
            pts = [(ctr[0] + a, ctr[1] + b) for a in range(-3, 4) for b in range(-3, 4)
                   if abs(ctr[0] + a) <= box[0] and abs(ctr[1] + b) <= box[1]]
            self.assertTrue(pts)
            en = {p: self.full_energy(nd, p, dl, ia) for p in pts}
            best = min(en.values())
            slacks = [float(nd['pmin']) * 0.9, float(best) * 1.000001, float(best) * 0.999,
                      (float(nd['pmin']) + float(best)) / 2]
            head = 'lat 4 %d %d %d ' % (ia, dl, nd['x0'])
            body = ' %d %d ' % (len(ks), u) + ' '.join(f'{k} {fl(b)} {fl(g)}' for k, b, g in zip(ks, nd['lb'], nd['lg']))
            body += ' ' + ' '.join(fl(lam[z][a]) for z in range(u) for a in range(len(ks)))
            out = self.drive(self.node6(['E 4 %s' % ' '.join(map(str, nd['E'][1:]))] + [head + fl(s) + body for s in slacks]))
            for s, o in zip(slacks, out[3:]):
                rc, gram = int(o[0]), float(o[1])
                seen[rc] += 1
                fits = [p for p in pts if en[p] <= Fraction(s)]
                if fits:
                    self.assertLessEqual(rc, 0, (trial, s, fits[0]))     # a completion fits: never "dead"
                if rc > 0:
                    self.assertTrue(all(e > Fraction(s) for e in en.values()))
                if rc != 2 and rc != -1:
                    self.assertLess(abs(gram - 1.0), 1e-6)              # the joint factor is near 1 here
            self.assertEqual(int(out[3][0]), 2)                          # slack below the real minimum
            self.assertLessEqual(int(out[4][0]), 0)                      # slack just above the best point
        self.assertGreater(seen[1], 0)                                   # the listing does confirm some
        print(f'\n(f) lattice: {seen[2]} by the dual bound, {seen[1]} by listing, {seen[0]} kept, '
              f'{seen[-1]} guards, {seen[-2]} budget stops')

    # ---- (g) Toeplitz product ----
    def test_g_product_bound_is_above_the_exact_determinant(self):
        t, L, E, N = T6, L6, E6, 12
        S = s_of(t, L, a_full(t, a_low(t, E)), N - 1)
        c = [Fraction(S[d], L ** d) for d in range(N)]
        delta = det([[c[abs(i - j)] for j in range(N)] for i in range(N)])
        self.assertGreater(delta, 0)
        U, V = E[t], abs(sum((-1) ** i * E[i] * 4 ** (t - i) for i in range(t + 1)))
        lines = ['init 6 2', 'E 6 %s' % ' '.join(map(str, E[1:]))]
        lines += ['ld %d %d %s' % (n, N, ' '.join(map(str, S[:n + 1]))) for n in range(1, N)]
        cases = [(n, ia, dl) for n in (3, 5, 6) for ia in (0, 1) for dl in (0, 1)]
        lines += [f'toep {n} {ia} {dl} {U} 0 {V} 0' for n, ia, dl in cases]
        out = self.drive(lines)
        last = None
        for n, o in zip(range(1, N), out[2:]):
            self.assertEqual(o[0], '1')
            got = D(self.lds(o[1:])[0])
            self.assertGreaterEqual(got, D(delta).ln())
            if last is not None:
                self.assertLessEqual(got, last + Decimal(10) ** -12)     # more moments never loosen it
            last = got
        self.assertLess(last - D(delta).ln(), Decimal(10) ** -9)         # with every moment it is the determinant
        for (n, ia, dl), o in zip(cases, out[2 + N - 1:]):
            got, (sp, jt) = int(o[0]), self.lds(o[1:])
            logd = D(delta * Fraction(U, L) ** dl * Fraction(V, L) ** ia).ln()
            self.assertTrue(got & 1)
            self.assertGreaterEqual(D(sp), logd)
            if ia or dl:
                self.assertTrue(got & 2)
                self.assertGreaterEqual(D(jt), logd)

    # ---- (h) range conversions ----
    def test_h_range_conversions(self):
        big = 2 ** 62
        out = self.drive(['recll 0 5 0 1', 'recll 0 -7 0 -1', f'recll 0 {big - 1} 0 1', 'recll 0 1 62 1', 'recll 0 1 100 -1',
                          'recll 0 -1 100 1', 'recll 1 0 0 -1', 'recll 1 0 0 1', 'rectop 100 0'])
        self.assertEqual([int(o[0]) for o in out[:8]], [5, -7, big - 1, big, big, -big, -big, big])
        self.assertEqual([int(o[1]) for o in out[:8]], [0, 0, 0, 1, 2, 3, 4, 5])    # saturations are counted
        self.assertEqual(out[8], ['100'])
        # no cap, a cap at the limit, and a NaN top with or without a cap
        for top in ('rectop 1 62', 'rectop 1 200', 'rectopc 1 0 1 62', f'rectopc 1 {big - 1} 1 62', 'rectopn 1 0', 'rectopn 1 100'):
            r = subprocess.run([self.exe], input=top + '\n', capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 3, top)
            self.assertIn('not below 2^62', r.stderr)
        # A top at or above 2^62 with a prefix cap below 2^62 - 1: Emax = cap, as main gave after its cap.
        out = self.drive(['rectopc 1 100 1 62', f'rectopc 2 {big - 2} 1 100', 'rectopc 3 7 1 30'])
        self.assertEqual([o[0] for o in out], ['101', str(big - 1), str(2 ** 30)])

    # ---- (i) switches ----
    def test_i_switches_refuse_s_mode(self):
        # S-mode is not covered. The run must stop at start-up (exit 2) and not search without the check.
        for sw in SWITCHES:
            env = {k: v for k, v in os.environ.items() if not k.startswith('ENUM_Q_')}
            env.update({'ENUM_Q_MODE': 'A0', 'ENUM_Q_F': '3', sw: '1'})
            r = subprocess.run([self.exe, '7', '3', '23', '2'], capture_output=True, text=True, env=env, timeout=30)
            self.assertEqual(r.returncode, 2, (sw, r.stderr[-300:]))
            self.assertIn('do not cover S-mode', r.stderr)
            self.assertEqual(r.stdout, '')


    # ---- (j) after ASTRA's review of this change (#972) ----
    def run_q(self, mode, args, **env):
        full = {k: v for k, v in os.environ.items() if not k.startswith('ENUM_Q_')}
        full.update(env, ENUM_Q_MODE=mode)
        r = subprocess.run([self.exe, *args.split()], capture_output=True, text=True, env=full, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        return r.stdout, {k: int(v) for k, v in re.findall(r' (\w+)=(-?\d+)', r.stderr)}

    def test_j_one_switch_turns_on_the_whole_set(self):
        # High 1 and 3: a partial set left float decisions (the direct test, the moment search, the float
        # Toeplitz part, the other consumers). Each switch alone now turns on all five checks.
        # B1 7 2 26 2 (trace -2): the plain run forces Q(1) = 0 on one E_1 slice and endpoint-first prunes.
        # A0 7 3 23 2 with the moment search on: the plain moment search prunes.
        cells = (('B1', '7 2 26 2', {}), ('A0', '7 3 23 2', {'ENUM_Q_ASTRA': '1'}))
        for mode, args, extra in cells:
            ref_out, ref = self.run_q(mode, args, **extra)
            for k in ('en_exact', 'tzp_exact', 'lat_exact', 'am_exact', 'tz_exact'):
                self.assertNotIn(k, ref)
            self.assertNotIn('rec_sat_hits', ref)                   # no range conversion saturated (finding 5)
            for sw in SWITCHES:
                out, c = self.run_q(mode, args, **extra, **{sw: '1'})
                self.assertEqual(out, ref_out, (mode, sw))
                self.assertEqual(c['solutions'], ref['solutions'])
                for k in ('en_exact', 'tzp_exact', 'lat_exact', 'tz_exact'):
                    self.assertEqual(c.get(k), 1, (mode, sw, k))
                self.assertEqual(c['tz_exact_calls'], c['tz_exact_confirm'] + c['tz_exact_keep'])
                self.assertNotIn('rec_sat_hits', c)
                if mode == 'B1':
                    self.assertGreater(ref['phi3_forced_e1'], 0)
                    self.assertGreater(ref['ep_prunes'], 0)
                    self.assertEqual(c['phi3_forced_e1'], 0)           # the forcing test did not run
                    self.assertGreater(c['en_exact_phi3_off'], 0)
                    self.assertEqual(c['ep_prunes'], 0)                # endpoint-first was skipped, not refused
                    self.assertGreater(c['lat_exact_ep_refuse'], 0)
                else:
                    self.assertGreater(ref['astra_prunes'], 0)
                    self.assertEqual(c['am_exact'], 1)
                    self.assertEqual(c['am_exact_calls'], c['am_exact_confirm'] + c['am_exact_refuse'] + c['am_exact_guard'])
                    self.assertLessEqual(c['astra_prunes'], c['am_exact_confirm'])

    def test_j_mask_bits_and_cases_need_their_own_proof(self):
        # High 1: every A1/B0 bit the float test dropped, and every plain-mode case, comes back unless the
        # certified bound proves that very case dead. which: 0 energy, 1 Toeplitz product (TZP on), 2 the
        # product test with TZP off, which now accepts only a certified energy bound (no float Toeplitz part).
        n = 4
        flags = {0: 1, 1: 3, 2: 1}                  # A6_Q, A6_Q | A6_TOEP
        stay = back = 0
        for f0 in (1, 3, 10, 40, 200, 2000, 10 ** 5):
            pre = self.node6([f'E {n} ' + ' '.join(map(str, E6[1:n + 1])), f'slice {f0}'])
            deads = [f'dead {n} {ia} {dl} {fl}' for fl in (1, 3) for ia, dl in ((1, 1), (0, 0), (1, 0), (0, 1))]
            out = self.drive(pre + deads)
            dead = {}
            for line, (fl, ia, dl) in zip(out[len(pre):], [(fl, ia, dl) for fl in (1, 3) for ia, dl in ((1, 1), (0, 0), (1, 0), (0, 1))]):
                self.assertNotEqual(line[1], '0')                       # no guard on these inputs
                dead[fl, ia, dl] = int(line[0])
            for which in (0, 1, 2):
                for before in (1, 2, 3):
                    for after in range(4):
                        if after & ~before or after == before:
                            continue
                        got = self.drive(pre + [f'mix {which} {n} {before} {after}'])[-1]
                        want = after
                        for bit, (ia, dl) in ((1, (1, 1)), (2, (0, 0))):
                            if before & ~after & bit and not dead[flags[which], ia, dl]:
                                want |= bit
                        self.assertEqual(got, [str(want), str(int(want == 0))], (f0, which, before, after))
                        stay += bin(want & ~after).count('1') < bin(before & ~after).count('1')
                        back += want != after
                for md, (ia, dl) in zip((1, 2, 3, 4), ((1, 0), (1, 1), (0, 0), (0, 1))):
                    got = self.drive(pre + [f'mode1 {which} {md} {n}'])[-1]
                    self.assertEqual(got, [str(dead[flags[which], ia, dl])], (f0, which, md))
        self.assertGreater(stay, 0)                  # some bits stay gone (proven) ...
        self.assertGreater(back, 0)                  # ... and some come back
        # With no proof available (no slice) every bit and every case comes back.
        pre = self.node6([f'E {n} ' + ' '.join(map(str, E6[1:n + 1])), 'noslice'])
        for which in (0, 1, 2):
            for before in (1, 2, 3):
                self.assertEqual(self.drive(pre + [f'mix {which} {n} {before} 0'])[-1], [str(before), '0'])
            for md in (1, 2, 3, 4):
                self.assertEqual(self.drive(pre + [f'mode1 {which} {md} {n}'])[-1], ['0'])

    def test_j_moment_search_needs_its_own_proof(self):
        # High 1: a branch the float moment search calls dead (here E_1 is so large that its F0 <= 0),
        # after a direct check that decided nothing (no slice, so every certified check is left open).
        # The float search alone rejects; with the check it is kept and counted.
        E = [60, 400, 2000]
        pre = self.node6(['E 3 ' + ' '.join(map(str, E)), 'noslice'])
        for ia, dl in ((1, 1), (0, 0), (1, 0), (0, 1)):
            out = self.drive(pre + [f'amb 0 3 {ia} {dl}', f'amb 1 3 {ia} {dl}'])
            self.assertEqual(out[-2], ['0', '0'], (ia, dl))
            self.assertEqual(out[-1], ['1', '1'], (ia, dl))

    def test_j_direct_check_then_moment_search(self):
        # High 1, the whole sequence on one node. The float direct test proposes "infeasible": its state is
        # set to alpha = 2s, which gives the trial vector z^n - 2s. The exact guard decides from the integers.
        # The form is 5 c_0 - 4 s c_n with c_0 = 2t, so it confirms exactly when 4 s S_n > 10 t L^n. Where it
        # keeps, the Toeplitz bounds stay off for the node and the moment search comes next. Its float "dead"
        # (F0 <= 0 for this E_1) stands alone without the check; with it the branch is kept and counted,
        # because no certified proof is available (no slice).
        E = [60, 400, 2000]
        kept = proven = 0
        for n in (2, 3):
            S = s_of(T6, L6, a_low(T6, [L6] + E[:n]), n)
            cases = [(s, ia, dl) for s in (1, -1) for ia, dl in ((1, 1), (0, 0), (1, 0), (0, 1))]
            pre = self.node6([f'E {n} ' + ' '.join(map(str, E[:n])), 'noslice'])
            out = self.drive(pre + [f'dirmom {n} {s} {ia} {dl}' for s, ia, dl in cases])
            for (s, ia, dl), line in zip(cases, out[len(pre):]):
                d_float, d, keep, conf, tz_ok, f_float, f, ref = map(int, line)
                neg = 4 * s * S[n] > 10 * T6 * L6 ** n
                self.assertEqual(d_float, 1, (n, s))                            # the float test alone rejects
                self.assertEqual((d, keep, conf), (1, 0, 1) if neg else (0, 1, 0), (n, s, S[n]))
                self.assertEqual(tz_ok, 0)                                      # Toeplitz bounds off below a kept node
                self.assertEqual((f_float, f, ref), (0, 1, 1), (n, s, ia, dl))  # float dead; kept with the check
                kept += not neg
                proven += neg
        self.assertGreater(kept, 0)
        self.assertGreater(proven, 0)

    # ---- (k) platform ----
    def test_k_start_up_refuses_an_unsupported_build(self):
        # Finding 4: the certified arithmetic is argued for one floating-point case only, so a6x_init starts
        # with the CPC_FP_OK gate. -mfpmath=387 evaluates doubles in extended precision (FLT_EVAL_METHOD 2),
        # which is outside that case. Preprocessing only: nothing is built or run with that flag.
        def gate(*flags):
            r = subprocess.run([CC, '-E', '-P', *flags, SRC], capture_output=True, text=True)
            if flags and r.returncode != 0:
                self.skipTest('this compiler has no -mfpmath=387')
            self.assertEqual(r.returncode, 0, r.stderr[-300:])
            m = re.search(r'static int a6x_init\(void\)\s*\{\s*if\s*\(\s*!\s*(\d)\s*\)\s*return 0;', r.stdout)
            self.assertIsNotNone(m, 'a6x_init does not start with the platform gate')
            return m.group(1)
        here = gate()
        self.assertEqual(self.drive(['init 6 2'])[0], [here])        # the self-test passes exactly when the gate is 1
        self.assertEqual(gate('-mfpmath=387'), '0')


class Pipeline(unittest.TestCase):
    def test_i_research_switches(self):
        import q_search
        import piece_store
        for sw in SWITCHES:
            self.assertIn(sw, q_search.RESEARCH_ENV)
            self.assertEqual(q_search.research_settings({sw: '1'}), sw + '=1')
            for off in ('', '0', '2', ' 1', 'yes'):          # enum_q.c turns each on for exact "1" only
                self.assertEqual(q_search.research_settings({sw: off}), '', (sw, off))
        line = (' bank=3 en_exact=1 en_exact_calls=5 en_exact_confirm=4 en_exact_refuse=1 en_exact_guard=0'
                ' en_exact_pt_calls=2 en_exact_pt_confirm=2 en_exact_rng_calls=1 en_exact_rng_confirm=1'
                ' en_exact_tail_calls=2 en_exact_tail_confirm=1 tzp_exact=1 tzp_exact_calls=3 tzp_exact_confirm=2'
                ' tzp_exact_refuse=1 tzp_exact_guard=0 tzp_exact_energy=0 tzp_exact_split=2 tzp_exact_joint=0'
                ' lat_exact=1 lat_exact_calls=1 lat_exact_confirm=1 lat_exact_refuse=0 lat_exact_guard=0'
                ' lat_exact_budget=0 lat_exact_tail=0 lat_exact_ep_refuse=7 lat_exact_gram_max_ppm=1000003'
                ' am_exact=1 am_exact_calls=9 am_exact_confirm=0 am_exact_refuse=9 am_exact_guard=0 rec_sat_hits=2'
                ' en_exact_phi3_off=4 leaf_factored_rejects=0')
        got = q_search.parse_research_counters(line)
        self.assertEqual(len(got), 35)
        self.assertEqual(got['en_exact_phi3_off'], 4)
        # A positive saturation count is kept on an ordinary run too (#972, finding 5); zero is not.
        self.assertEqual(q_search.research_counter_fields(' bank=3 rec_sat_hits=2', {}), {'research_counters': {'rec_sat_hits': 2}})
        self.assertEqual(q_search.research_counter_fields(' bank=3 rec_sat_hits=0', {}), {})
        self.assertEqual(q_search.research_counter_fields(' bank=3', {}), {})
        self.assertEqual(got['en_exact_tail_confirm'], 1)
        self.assertEqual(got['lat_exact_gram_max_ppm'], 1000003)
        self.assertEqual(got['am_exact_refuse'], 9)
        self.assertEqual(got['rec_sat_hits'], 2)
        for flag in ('en_exact', 'tzp_exact', 'lat_exact', 'am_exact', 'lat_exact_gram_max_ppm'):
            self.assertIn(flag, q_search.RESEARCH_MAX_COUNTERS)
        self.assertEqual(tuple(q_search.RESEARCH_MAX_COUNTERS), tuple(piece_store.COUNTER_MAX_KEYS))


if __name__ == '__main__':
    unittest.main()
