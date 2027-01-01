"""ENUM_Q_LF_EXACT: the exact re-decision of enum_q's leaf factored rejection (A.15, ASTRA's conditions).

  python3 -m unittest analysis.test_lf_exact -v        (needs gcc; a few seconds)

Design and proof: docs/reviews/last-look_A15_lf_exact_design.md. What this file checks:

- (a) the table: the eleven fixed integer polynomials h_m in enum_q.c are the ones this file derives
      from Phi_m (z^deg h_m(z + 1/z + 2) = Phi_m(z)), with Phi_m from exact division of z^m - 1;
- (b) exact arithmetic: the integer floor of a root (lfx_floor_root) for any starting value, NaN and
      infinity included, the block resultant (lfx_block_norm) and the discriminant (lfx_disc) agree with
      Python integers, the last two with Sylvester determinants;
- (c) the decision: on polynomials with all roots in (0, 4) and on random ones, lfx_decide gives the
      class (confirmed, refused, tie) that Python integers and Fractions give, and a second evaluation
      on the grid 2^-200 agrees: confirmed means the bound really is above F0, refused that it is not;
- (d) fail open: an exact tie, a repeated root, a wrong Q(4) or Q(0), F0 <= 0, no live case and a
      discriminant too large for the prime table all keep the leaf and count why;
- (e) the switch (default ON since ENUM_Q_VERSION 8; these tests run the baseline with an explicit "0"):
      "0", "2", " 1" and "yes" give the same bytes as the rollback; unset, empty and "1" give the same
      bytes as each other, with the same solutions and node counts as the rollback on small cells and every
      proposal confirmed (measured, not proven);
- (f) disagreement: in a patched copy whose floating-point test proposes to reject every leaf it is
      asked about, the default binary loses every leaf it should print; with the switch on each wrong
      proposal is refused and the run equals the unpatched one;
- (g) the pipeline accepts unset, empty and "1" in proof work and refuses any other value; research runs keep its counters;
- (h) fixed-factor mode (ENUM_Q_F, with ENUM_Q_S empty and not): both floating-point leaf exits of step
      4s go through the exact check. Switch off: no lf_exact text, and the bytes of a copy whose step 4s
      is restored to what it was before. In a patched copy
      that proposes "not coprime to F", or "bound above F0", for every leaf, the default binary loses
      every leaf; with the switch on the leaves left are the ones Python integers say to keep;
- (i) fixed-factor mode, direct: the decision for h_S Q_rem is the one Python gives for that product,
      and an m outside the table, a wrong full degree, a squared factor and "mode off" keep the leaf.

Only the Python standard library is used. Classes (a) to (f), (h) and (i) skip without gcc.
"""
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'muse-resume', 'pipeline', 'enum_q.c')
CC = shutil.which('gcc')
sys.path.insert(0, os.path.join(ROOT, 'muse-resume', 'pipeline'))
SWITCH = 'ENUM_Q_LF_EXACT'
LF_NAME = re.compile(r' lf_exact[a-z_]*=\d+')
S_GRID, CAP = 48, 2 ** 62
TABLE_M = (3, 4, 5, 6, 7, 8, 9, 10, 12, 14, 18)
CASES = {'A0': [(1, 0)], 'A1': [(1, 1)], 'B0': [(0, 0)], 'B1': [(0, 1)]}      # (a, delta)

DRIVER = r'''
#define main enum_q_main
#include "%(src)s"
#undef main
static void phex(const lfx_big *a){
  if(a->n == 0){ fputs("0", stdout); return; }
  printf("%%llx", a->d[a->n-1]);
  for(int i=a->n-2;i>=0;i--) printf("%%016llx", a->d[i]);
}
static int rhex(lfx_big *a){
  static char buf[5000];
  if(scanf("%%4999s", buf) != 1) return 0;
  int len = (int)strlen(buf);
  for(int i=0;i<LFX_W;i++) a->d[i] = 0;
  for(int pos=0;pos<len;pos++){
    char c = buf[len-1-pos]; int v = (c>='0' && c<='9') ? c-'0' : c-'a'+10;
    if(pos/16 >= LFX_W) return 0;
    a->d[pos/16] |= (ld_u64)v << (4*(pos%%16));
  }
  a->n = (len+15)/16;
  while(a->n > 0 && a->d[a->n-1] == 0) a->n--;
  return 1;
}
static int r128(__int128 *v){
  char buf[64];
  if(scanf("%%63s", buf) != 1) return 0;
  int neg = buf[0]=='-'; unsigned __int128 a = 0;
  for(char *p=buf+neg;*p;p++) a = a*10 + (unsigned)(*p-'0');
  *v = neg ? -(__int128)a : (__int128)a;
  return 1;
}
int main(int argc, char **argv){
  char op[8];
  if(argc > 1) return enum_q_main(argc, argv);        // with arguments: enum_q itself, from the patched copy
  while(scanf("%%7s", op) == 1){
    if(op[0]=='T'){                                   // the fixed table
      for(int f=0;f<LFX_NH;f++){
        printf("%%d %%d", LFX_M_[f], LFX_DEG_[f]);
        for(int j=0;j<=LFX_DEG_[f];j++) printf(" %%lld", LFX_H_[f][j]);
        putchar(f<LFX_NH-1 ? ';' : '\n');
      }
    } else if(op[0]=='R'){                            // integer floor of a root
      int e; long double seed; static lfx_big den, rhs;
      if(scanf("%%d %%Lf", &e, &seed) != 2 || !rhex(&den) || !rhex(&rhs)) return 3;
      lfx_ovf_ = 0;
      ld_u64 tau = lfx_floor_root(e, &den, &rhs, seed);
      printf("%%llu %%d\n", tau, lfx_ovf_);
    } else if(op[0]=='N'){                            // |Res(h, r)|
      int f; __int128 r[4]; lfx_big N;
      if(scanf("%%d", &f) != 1) return 3;
      for(int j=0;j<LFX_DEG_[f];j++) if(!r128(&r[j])) return 3;
      lfx_ovf_ = 0;
      if(!lfx_block_norm(LFX_H_[f], LFX_DEG_[f], r, &N) || lfx_ovf_){ puts("OVF"); continue; }
      phex(&N); putchar('\n');
    } else if(op[0]=='D' || op[0]=='X'){
      char ms[8] = "", ews[64] = "-", es[64] = "-"; int k = 2, alive_on = 1, mask = 3, tt, LL;
      if(op[0]=='X' && scanf("%%7s %%d %%d %%d %%63s %%63s", ms, &k, &alive_on, &mask, ews, es) != 6) return 3;
      if(scanf("%%d %%d", &tt, &LL) != 2) return 3;
      t = tt; L = LL; E_[0] = LL;
      for(int i=1;i<=tt;i++) if(scanf("%%lld", &E_[i]) != 1) return 3;
      __int128 qc[64], ew = 0;
      qc[0] = L; for(int i=1;i<=t;i++) qc[i] = (i&1) ? -(__int128)E_[i] : (__int128)E_[i];
      if(op[0]=='D'){                                 // |disc Q|
        static lfx_big D;
        lfx_ovf_ = 0;
        if(!lfx_disc(qc, t, &D) || lfx_ovf_){ puts("NONE"); continue; }
        phex(&D); putchar('\n');
        continue;
      }
      for(int i=0;i<=t;i++) ew = ew*4 + qc[i];        // Q(4); the test keeps it in range
      long long E = E_[t];
      if(strcmp(ews, "-")){ char *p = ews; int neg = *p=='-'; unsigned __int128 a = 0;
        for(p+=neg;*p;p++) a = a*10 + (unsigned)(*p-'0'); ew = neg ? -(__int128)a : (__int128)a; }
      if(strcmp(es, "-")) E = atoll(es);
      mode = !strcmp(ms,"A0") ? MODE_A0 : !strcmp(ms,"A1") ? MODE_A1 : !strcmp(ms,"B0") ? MODE_B0
           : !strcmp(ms,"B1") ? MODE_B1 : !strcmp(ms,"A1B0") ? MODE_A1B0 : MODE_RAW;
      trace_k = k; a1b0_alive_on = alive_on;
      long long c0=lfx_proposed, c1=lfx_confirmed, c2=lfx_refused, c3=lfx_undecided, c4=lfx_guard;
      int r = lf_exact_confirm(E, ew, mask);
      printf("%%d %%lld %%lld %%lld %%lld %%lld\n", r, lfx_proposed-c0, lfx_confirmed-c1, lfx_refused-c2,
             lfx_undecided-c3, lfx_guard-c4);
    } else if(op[0]=='S'){                            // fixed-factor mode: kind mode k t_full nF (m inS)* t L E_1..E_t
      char ms[8]; int kind, k, tf, nf, tt, LL;        // t_full < 0: the mode is off
      if(scanf("%%d %%7s %%d %%d %%d", &kind, ms, &k, &tf, &nf) != 5 || nf > 8) return 3;
      for(int i=0;i<nf;i++) if(scanf("%%d %%d", &sm_F_[i], &sm_FinS_[i]) != 2) return 3;
      if(scanf("%%d %%d", &tt, &LL) != 2) return 3;
      t = tt; L = LL; E_[0] = LL;
      for(int i=1;i<=tt;i++) if(scanf("%%lld", &E_[i]) != 1) return 3;
      __int128 ew = 0;
      for(int i=0;i<=t;i++) ew = ew*4 + ((i&1) ? -(__int128)E_[i] : (__int128)E_[i]);
      mode = !strcmp(ms,"A0") ? MODE_A0 : !strcmp(ms,"A1") ? MODE_A1 : !strcmp(ms,"B0") ? MODE_B0 : MODE_B1;
      trace_k = k; smode = (tf >= 0); sm_nF = nf; sm_tfull = tf;
      sm_isA = (mode==MODE_A0 || mode==MODE_A1); sm_delta = (mode==MODE_A1 || mode==MODE_B1);
      long long c0=lfx_proposed, c1=lfx_confirmed, c2=lfx_refused, c3=lfx_undecided, c4=lfx_guard, c5=lfx_div;
      int r = lf_exact_sm_confirm(kind, E_[t], ew);
      printf("%%d %%lld %%lld %%lld %%lld %%lld %%lld\n", r, lfx_proposed-c0, lfx_confirmed-c1, lfx_refused-c2,
             lfx_undecided-c3, lfx_guard-c4, lfx_div-c5);
      smode = 0;
    } else return 4;
  }
  return 0;
}
'''

# (f) a patched copy (the driver is built from it; the "plain" binary is the file as it is): with
# LFX_TEST_BUMP=1 the floating-point test lf_reject answers "reject" for every leaf it is asked about,
# with or without a cyclotomic factor. Without LFX_TEST_BUMP the copy takes the unpatched path. (A milder fault, the bound taken 100 times
# too large, changes nothing on small cells: every leaf there that has a cyclotomic factor is rejected
# anyway.) Every proposal the unpatched test makes is still made, so with the switch on the patched run
# must equal the unpatched one.
BUMP_OLD = ('  if(efix==0) return 0;\n',
            '  return (lb > cur_F0*(1.0 + 1e-7) + (certified ? 1e-10 : 0.0));\n')
BUMP_NEW = ('  static int bump=-1; if(bump<0){ const char *e=getenv("LFX_TEST_BUMP"); bump=(e && e[0]=='
            "'1'); }\n"
            '  if(efix==0 && !bump) return 0;\n',
            '  if(bump) return 1;\n' + BUMP_OLD[1])

# (h) the same copy, fixed-factor mode, step 4s. LFX_TEST_SM=bad: the test "Q_rem is not coprime to F"
# answers "not coprime" for every leaf. LFX_TEST_SM=bound: the bound test answers "above F0" for every
# leaf the first test let through. LFX_TEST_SM=none: neither test rejects (the leaves to choose from).
SM_OLD = ('          if(bad){\n'
          '            if(__builtin_expect(!lf_exact_on,0) || lf_exact_sm_confirm(0, E, ew_int)')
SM_NEW = ('          { static int sm=-1; if(sm<0){ const char *e=getenv("LFX_TEST_SM"); sm = !e ? 0 : '
          '!strcmp(e,"bad") ? 1 : !strcmp(e,"bound") ? 2 : !strcmp(e,"none") ? 3 : 0; }\n'
          '            if(sm==1) bad = 1; else if(sm==2){ if(!bad) lbx = 1e300; } '
          'else if(sm==3){ bad = 0; lbx = -1e300; } }\n' + SM_OLD)

# (h) a third copy: step 4s with its two exits as they were before the exact check was routed in (the
# three lines of main at e1713af9). With the switch off the file as it is must print what this copy prints.
OLD4S_NEW = ('          if(bad){\n'
             '            if(__builtin_expect(!lf_exact_on,0) || lf_exact_sm_confirm(0, E, ew_int)){ sm_leaf_rej++; continue; }\n'
             '          } else {\n'
             '            lbx += (2.0*t)*exp((sm_remc - s_ex)/(2.0*t));\n'
             '            if(lbx > cur_F0*(1.0 + 1e-7) &&\n'
             '               (__builtin_expect(!lf_exact_on,0) || lf_exact_sm_confirm(1, E, ew_int))){ sm_leaf_rej++; continue; }\n'
             '          }\n')
OLD4S_OLD = ('          if(bad){ sm_leaf_rej++; continue; }\n'
             '          lbx += (2.0*t)*exp((sm_remc - s_ex)/(2.0*t));\n'
             '          if(lbx > cur_F0*(1.0 + 1e-7)){ sm_leaf_rej++; continue; }\n')

# (mode, "t L ceiling 2", trace): the ceiling is the largest E_1 with F0 > 0
CELLS = (('B1', '8 3 27 2', '2'), ('B1', '7 2 26 2', '1'), ('A1B0', '7 3 23 2', '1'), ('A0', '7 3 21 2', '1'))
BUMP_CELL = ('B1', '6 3 21 2', '1')
# (mode, "t_rem L ceiling_rem 2", trace, F, S) as factor_branch2.py calls enum_q. Empty S: full degree 5,
# ceiling 17/2. S = {5}: full degree 6, ceiling 21/2; deg h_5 = 2 comes off the degree, e_1(h_5) = 3 off
# the ceiling.
SM_CELLS = (('B1', '5 3 17 2', '1', '3,4,5,7', ''), ('B1', '4 3 15 2', '1', '3,4,5,7', '5'))


# ---- exact reference arithmetic: polynomials are lists of integers, highest coefficient first ----
def pmul(a, b):
    out = [0] * (len(a) + len(b) - 1)
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            out[i + j] += x * y
    return out


def padd(a, b):
    n = max(len(a), len(b))
    a, b = [0] * (n - len(a)) + a, [0] * (n - len(b)) + b
    return [x + y for x, y in zip(a, b)]


def pdivmod(a, b):
    """Quotient and remainder of a by a monic b."""
    a, q = a[:], []
    while len(a) >= len(b):
        f = a[0]
        q.append(f)
        for j, y in enumerate(b):
            a[j] -= f * y
        a.pop(0)
    return q, a


def pder(a):
    n = len(a) - 1
    return [(n - i) * c for i, c in enumerate(a[:-1])]


def peval(a, x):
    v = 0
    for c in a:
        v = v * x + c
    return v


def det(M):
    """Determinant of an integer matrix (Bareiss: every division is exact)."""
    M = [row[:] for row in M]
    n, sign, prev = len(M), 1, 1
    if n == 0:
        return 1
    for k in range(n - 1):
        if M[k][k] == 0:
            for i in range(k + 1, n):
                if M[i][k] != 0:
                    M[k], M[i], sign = M[i], M[k], -sign
                    break
            else:
                return 0
        for i in range(k + 1, n):
            for j in range(k + 1, n):
                M[i][j] = (M[i][j] * M[k][k] - M[i][k] * M[k][j]) // prev
        prev = M[k][k]
    return sign * M[-1][-1]


def resultant(f, g):
    """Res(f, g) from the Sylvester matrix; g may have leading zeros (f keeps its degree)."""
    while g and g[0] == 0:
        g = g[1:]
    if not g:
        return 0
    m, n = len(f) - 1, len(g) - 1
    rows = [[0] * i + f + [0] * (n - 1 - i) for i in range(n)]
    rows += [[0] * i + g + [0] * (m - 1 - i) for i in range(m)]
    return det(rows)


def cyclotomic(m, _memo={}):
    if m not in _memo:
        p = [1] + [0] * (m - 1) + [-1]
        for d in range(1, m):
            if m % d == 0:
                p, rem = pdivmod(p, cyclotomic(d))
                assert not any(rem)
        _memo[m] = p
    return _memo[m]


def y_poly(m):
    """h with z^deg h(z + 1/z + 2) = Phi_m(z), m >= 3: write Phi_m/z^deg in z^j + z^-j, then in y."""
    phi = cyclotomic(m)
    d = (len(phi) - 1) // 2
    assert phi == phi[::-1]
    # z^j + z^-j = C_j(u), u = z + 1/z = y - 2: C_0 = 2, C_1 = u, C_j = u C_(j-1) - C_(j-2); u is [1, -2] in y
    C = [[2], [1, -2]]
    for j in range(2, d + 1):
        C.append(padd(pmul([1, -2], C[j - 1]), [-x for x in C[j - 2]]))
    out = [phi[d]]                              # the middle coefficient, once
    for j in range(1, d + 1):                   # the coefficient of z^(d+j) and of z^(d-j) is phi[d-j]
        out = padd(out, [phi[d - j] * x for x in C[j]])
    return out


def iroot(n, e):
    """floor(n^(1/e)) for integers n >= 0, e >= 1."""
    if n < 2:
        return n
    lo, hi = 0, 1 << (n.bit_length() // e + 1)
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if mid ** e <= n:
            lo = mid
        else:
            hi = mid
    return lo


def ref_decide(t, L, E, k, cases, s=S_GRID, cap=CAP):
    """The decision of lfx_decide from Python integers: 1 confirmed, 0 refused, -1 tie, -2 nothing."""
    q = [L] + [(-1) ** i * E[i] for i in range(1, t + 1)]
    x, w = E[t], peval(q, 4)
    if x < 1 or w < 1 or not cases:
        return -2
    blocks, efix = [], 0
    for m in TABLE_M:
        h = y_poly(m)
        dh = len(h) - 1
        if dh > t or any(pdivmod(q, h)[1]):
            continue
        n = abs(resultant(h, pder(q)))          # prod over h(y)=0 of Q'(y), up to sign
        if n == 0:
            return -2
        blocks.append((2 * dh, n, abs(h[-1]), abs(peval(h, 4))))
        efix += 2 * dh
    R = 2 * t - efix
    if R > 0:
        res = resultant(q, pder(q)) if t > 1 else L
        assert res % L == 0
        D = abs(res) // L
        if D == 0:
            return -2
    verdicts = []
    for a, dl in cases:
        f0n = 2 * L * (2 * t + dl - k - a) - 2 * E[1] - L * L
        if f0n <= 0:
            return -2
        T, nrad, capped, num = 0, 0, False, 1
        for e, n, h0, h4 in blocks:
            P = n * n * h0 ** (1 + dl) * h4 ** (1 + a)
            T += iroot((e << s) ** e // P, e)
            nrad += 1
            num *= P
        if R > 0:
            den = L ** 4 * D * D * x ** (1 + dl) * w ** (1 + a)
            tau = iroot((R << s) ** R * num // den, R)
            if tau >= cap:
                tau, capped = cap, True
            T += tau
            nrad += 1
        if a and dl:
            b_end = Fraction(1, 2 * x) + Fraction(1, 2 * w)
        elif a:
            b_end = Fraction(1, w)
        elif dl:
            b_end = Fraction(2 if x % 2 == 0 else 1, x)
        else:
            b_end = Fraction(0)
        F0 = Fraction(f0n, L * L)
        if Fraction(T, 2 ** s) + b_end > F0:
            verdicts.append(1)
        elif not capped and Fraction(T + nrad, 2 ** s) + b_end <= F0:
            verdicts.append(0)
        else:
            verdicts.append(-1)
    if all(v == 1 for v in verdicts):
        return 1
    return 0 if 0 in verdicts else -1


def float_bound(t, L, E, a, dl):
    """The factored bound in floating point (to choose a nearby F0 for the random tests only)."""
    q = [L] + [(-1) ** i * E[i] for i in range(1, t + 1)]
    x, w = E[t], peval(q, 4)
    lb, lnum, efix = 0.0, 0.0, 0
    for m in TABLE_M:
        h = y_poly(m)
        dh = len(h) - 1
        if dh > t or any(pdivmod(q, h)[1]):
            continue
        n = abs(resultant(h, pder(q)))
        if n == 0:
            return None
        lP = math.log(n * n * abs(h[-1]) ** (1 + dl) * abs(peval(h, 4)) ** (1 + a))
        lb += 2 * dh * math.exp(-lP / (2 * dh))
        lnum += lP
        efix += 2 * dh
    R = 2 * t - efix
    if R > 0:
        D = abs(resultant(q, pder(q))) // L if t > 1 else 1
        if D == 0:
            return None
        lden = math.log(L ** 4 * D * D * x ** (1 + dl) * w ** (1 + a))
        lb += R * math.exp((lnum - lden) / R)
    lb += (1 / (2 * x) + 1 / (2 * w)) if a and dl else (1 / w) if a else ((2 if x % 2 == 0 else 1) / x) if dl else 0.0
    return lb


def x_line(mode, k, t, L, E, alive_on=1, mask=3, ew='-', e='-'):
    return 'X %s %d %d %d %s %s %d %d %s' % (mode, k, alive_on, mask, ew, e, t, L, ' '.join(map(str, E[1:])))


def cases_of(mode, alive_on=1, mask=3):
    if mode == 'A1B0':
        both = [(1, 1), (0, 0)]
        return [c for c, bit in zip(both, (1, 2)) if mask & bit] if alive_on else both
    return CASES.get(mode, [])


@unittest.skipUnless(CC, 'gcc not found')
class LfExact(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        d = cls.tmp.name
        with open(SRC, 'rb') as fh:
            src = fh.read().decode().replace('\r\n', '\n')
        bump = src
        for old, new in (*zip(BUMP_OLD, BUMP_NEW), (SM_OLD, SM_NEW)):
            assert bump.count(old) == 1
            bump = bump.replace(old, new)
        assert src.count(OLD4S_NEW) == 1
        paths = {'plain': os.path.join(d, 'plain.c'), 'bump': os.path.join(d, 'bump.c'),
                 'driver': os.path.join(d, 'driver.c'), 'old4s': os.path.join(d, 'old4s.c')}
        with open(paths['plain'], 'w', newline='\n') as fh:
            fh.write(src)
        with open(paths['old4s'], 'w', newline='\n') as fh:
            fh.write(src.replace(OLD4S_NEW, OLD4S_OLD))
        with open(paths['bump'], 'w', newline='\n') as fh:
            fh.write(bump)
        with open(paths['driver'], 'w', newline='\n') as fh:
            fh.write(DRIVER % {'src': paths['bump'].replace('\\', '/')})
        cls.exe, builds = {}, []
        for name in ('plain', 'driver', 'old4s'):
            cls.exe[name] = os.path.join(d, 'lf_' + name)
            # -O0: one second to compile against ten at -O2, and the cells below are small. What the
            # exact code decides does not depend on the level; (f) compares runs of one binary.
            builds.append(subprocess.Popen([CC, '-O0', '-o', cls.exe[name], paths[name], '-lm']))
        assert all(b.wait() == 0 for b in builds), 'enum_q did not build'

    def drive(self, lines):
        r = subprocess.run([self.exe['driver']], input='\n'.join(lines) + '\n', capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout.split('\n')[:-1]
        self.assertEqual(len(out), len(lines))
        return out

    def run_q(self, exe, mode, args, trace, **env):
        full = {k: v for k, v in os.environ.items() if not k.startswith(('ENUM_Q_', 'LFX_'))}
        full[SWITCH] = '0'                      # default on since v8: the baseline is the explicit rollback
        full.update(env, ENUM_Q_MODE=mode, ENUM_Q_TRACE=trace)
        r = subprocess.run([self.exe[exe], *args.split()], capture_output=True, text=True, env=full, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        err = re.sub(r' elapsed=\d+', '', r.stderr)
        return r.stdout, err, {k: int(v) for k, v in re.findall(r' (\w+)=(-?\d+)', err)}

    # ---- (a) the table ----
    def test_a_table_is_the_cyclotomic_one(self):
        rows = self.drive(['T'])[0].split(';')
        got = {}
        for row in rows:
            v = [int(x) for x in row.split()]
            self.assertEqual(len(v), v[1] + 3)
            got[v[0]] = v[2:]
        self.assertEqual(tuple(got), TABLE_M)
        for m in TABLE_M:
            h = y_poly(m)
            self.assertEqual(got[m], h, m)
            # the lift, expanded directly: z^d h(z + 1/z + 2) = sum_i h_i (z^2 + 2z + 1)^(d-i) z^i
            d, lift = len(h) - 1, [0]
            for i, c in enumerate(h):
                term = [c]
                for _ in range(d - i):
                    term = pmul(term, [1, 2, 1])
                lift = padd(lift, term + [0] * i)
            self.assertEqual(lift, cyclotomic(m), m)
        # no other m >= 3 has a y-polynomial of degree <= 3: phi(m) <= 6 forces m <= 72 (phi(m) >= sqrt(m/2))
        small = [m for m in range(3, 73) if len(cyclotomic(m)) - 1 <= 6]
        self.assertEqual(tuple(small), TABLE_M)

    # ---- (b) exact arithmetic ----
    def test_b_floor_root(self):
        rng = random.Random(15)
        cases, lines = [], []
        for i in range(160):
            e = rng.choice([2, 4, 6, 8, 20, 34, 60])
            den = rng.getrandbits(rng.choice([3, 64, 200, 900, 3000])) + 1
            if i % 4 == 0:                       # an exact power, and one below it: the boundary itself
                tau0 = rng.getrandbits(rng.choice([1, 20, 50, 61])) + 1
                rhs = tau0 ** e * den - (i % 8 == 0)
            else:
                rhs = rng.getrandbits(rng.choice([10, 300, 2000, 6000])) + 1
            want = min(CAP, iroot(rhs // den, e))
            for seed in ('0', '1e30', 'nan', 'inf', '-5', repr(float(min(want, 2 ** 62)) * rng.choice([1, 1, 0.5, 3])),
                         str(want + rng.choice([-2, -1, 0, 1, 2]))):
                cases.append((want, e, den, rhs, seed))
                lines.append('R %d %s %x %x' % (e, seed, den, rhs))
        # above the cap, and a right side of one limb against a large divisor
        for e, den, rhs in ((2, 1, 2 ** 130), (2, 1, CAP ** 2), (2, 1, CAP ** 2 - 1), (4, 2 ** 300, 5)):
            cases.append((min(CAP, iroot(rhs // den, e)), e, den, rhs, '7'))
            lines.append('R %d 7 %x %x' % (e, den, rhs))
        for (want, e, den, rhs, seed), got in zip(cases, self.drive(lines)):
            self.assertEqual(got, '%d 0' % want, (e, seed, den.bit_length(), rhs.bit_length()))

    def test_b_block_norm(self):
        rng = random.Random(77)
        cases, lines = [], []
        for _ in range(220):
            f = rng.randrange(len(TABLE_M))
            h = y_poly(TABLE_M[f])
            bits = rng.choice([3, 30, 60, 100, 120, 126])
            r = [rng.randint(-2 ** bits, 2 ** bits) for _ in range(len(h) - 1)]
            if rng.random() < 0.15:              # r vanishing at a root of h is impossible for integers; r = 0 is not
                r = [0] * len(r)
            cases.append((h, r))
            lines.append('N %d %s' % (f, ' '.join(map(str, r))))
        ovf = 0
        for (h, r), got in zip(cases, self.drive(lines)):
            if got == 'OVF':
                ovf += 1
                self.assertGreater(max(abs(c) for c in r), 2 ** 110)   # only when an entry is really large
                continue
            self.assertEqual(int(got, 16), abs(resultant(h, r)), (h, r))
        self.assertLess(ovf, 60)
        # the stress example of ASTRA's item 15 review: h_7, Q' mod h = 28957318 y^2 - 50764404 y + 8918556
        self.assertEqual(self.drive(['N 4 28957318 -50764404 8918556'])[0], '%x' % 392)

    def test_b_discriminant(self):
        rng = random.Random(12)
        cases, lines = [], []
        for i in range(60):
            t = rng.randint(1, 13)
            L = rng.choice([1, 2, 3, 7, 60, 99991])
            big = i % 5 == 0
            E = [L] + [rng.randint(1, 2 ** 61 if big else 10 ** rng.randint(1, 9)) for _ in range(t)]
            if i % 7 == 3 and t >= 4:            # a squared factor: the discriminant is zero
                g = [1] + [rng.randint(-9, 9) for _ in range(t // 2)]
                q = pmul(pmul(g, g), [L] + [rng.randint(-9, 9) for _ in range(t - 2 * (len(g) - 1))])
                E = [(-1) ** j * c for j, c in enumerate(q)]
            cases.append((t, L, E))
            lines.append('D %d %d %s' % (t, L, ' '.join(map(str, E[1:]))))
        zero = 0
        for (t, L, E), got in zip(cases, self.drive(lines)):
            q = [L] + [(-1) ** j * E[j] for j in range(1, t + 1)]
            res = resultant(q, pder(q)) if t > 1 else L
            self.assertEqual(res % L, 0)
            want = abs(res) // L
            if want == 0:
                zero += 1
                self.assertEqual(got, 'NONE')
            else:
                self.assertEqual(int(got, 16), want, (t, L, E))
        self.assertGreater(zero, 3)

    # ---- (c) the decision ----
    def realistic(self, rng):
        """A polynomial with all roots in (0, 4): table factors, other y-polynomials, a y - b."""
        while True:
            q, L = [1], 1
            for m in rng.sample(TABLE_M, rng.randint(1, 3)):
                q = pmul(q, y_poly(m))
            for m in rng.sample((11, 13, 15, 16, 20, 24, 30), rng.randint(0, 2)):
                q = pmul(q, y_poly(m))
            for _ in range(rng.randint(0, 2)):
                a = rng.randint(1, 7)
                b = rng.randint(1, 4 * a - 1)
                if math.gcd(a, b) == 1:
                    q, L = pmul(q, [a, -b]), L * a
            t = len(q) - 1
            if t <= 13:
                E = [(-1) ** i * c for i, c in enumerate(q)]
                assert all(e > 0 for e in E)
                return t, L, E

    def test_c_decisions_match_exact_reference(self):
        rng = random.Random(940)
        cases, lines = [], []
        for i in range(150):
            if i % 5 == 4:                       # random integers times a table factor: no root structure
                h = y_poly(rng.choice(TABLE_M))
                L = rng.choice([1, 2, 5, 12])
                while True:
                    g = [L] + [rng.randint(-10 ** 4, 10 ** 4) for _ in range(rng.randint(1, 7))]
                    q = pmul(h, g)
                    E = [(-1) ** j * c for j, c in enumerate(q)]
                    if E[-1] >= 1 and peval(q, 4) >= 1:
                        break
                t = len(q) - 1
            else:
                t, L, E = self.realistic(rng)
            mode = rng.choice(['A0', 'A1', 'B0', 'B1', 'A1B0', 'A1B0'])
            alive_on, mask = rng.choice([(1, 3), (1, 3), (1, 1), (1, 2), (0, 0)])
            cs = cases_of(mode, alive_on, mask)
            # a trace k (any integer here) that puts F0 near the bound of the first case, on either side
            a, dl = cs[0]
            lb = float_bound(t, L, E, a, dl)
            if lb is None:
                k = 2
            else:
                target = lb * rng.choice([0.6, 0.9, 0.97, 1.03, 1.1, 1.6])
                k = round((2 * L * (2 * t + dl - a) - 2 * E[1] - L * L - target * L * L) / (2 * L))
            cases.append((t, L, E, k, cs))
            lines.append(x_line(mode, k, t, L, E, alive_on, mask))
        seen = {1: 0, 0: 0, -1: 0, -2: 0}
        for (t, L, E, k, cs), got in zip(cases, self.drive(lines)):
            want = ref_decide(t, L, E, k, cs)
            fine = ref_decide(t, L, E, k, cs, s=200, cap=2 ** 400)
            seen[want] += 1
            r = (1, 1, 1, 0, 0, 0) if want == 1 else (0, 1, 0, 1, 0, 0) if want == 0 else \
                (0, 1, 0, 0, 1, 0) if want == -1 else (0, 1, 0, 0, 1, 1)
            self.assertEqual(got, ' '.join(map(str, r)), (t, L, E, k, cs, want))
            # the finer grid can only turn a tie into a decision, never change a decision
            if want in (0, 1):
                self.assertEqual(fine, want, (t, L, E, k, cs))
        self.assertGreater(seen[1], 30)
        self.assertGreater(seen[0], 30)

    # ---- (d) fail open ----
    def test_d_fail_open(self):
        # Q = y - 2 = h_4, B0: one block, P = |h(0)| |h(4)| = 4, bound = 2/sqrt(4) = 1, F0 = -1 - 2k.
        # k = -1: F0 = 1 = the bound exactly: a tie. k = -2: F0 = 3: refused. k = 0: F0 < 0: nothing decided.
        tie = x_line('B0', -1, 1, 1, [1, 2])
        ref = x_line('B0', -2, 1, 1, [1, 2])
        neg = x_line('B0', 0, 1, 1, [1, 2])
        # Q = 3(y - 2), B1: bound = 2/sqrt(72) + 2/6 = 0.569, F0 = (-3 - 6k)/9: k = -1 confirmed, k = -2 refused.
        conf = x_line('B1', -1, 1, 3, [3, 6])
        ref2 = x_line('B1', -2, 1, 3, [3, 6])
        tie2 = x_line('B0', -2, 1, 3, [3, 6])            # B0: bound = 2/sqrt(36) = 1/3 = F0, not on the grid: a tie
        # (y - 2)^2 (y - 1): Q' vanishes at the root of h_4
        q = pmul(pmul([1, -2], [1, -2]), [1, -1])
        rep = x_line('B1', -3, 3, 1, [(-1) ** j * c for j, c in enumerate(q)])
        bad_w = x_line('B1', -1, 1, 3, [3, 6], ew='7')   # the true Q(4) is 6
        bad_e = x_line('B1', -1, 1, 3, [3, 6], e='5')    # the true |Q(0)| is 6
        raw = x_line('RAW', -1, 1, 3, [3, 6])
        dead = x_line('A1B0', -1, 1, 3, [3, 6], alive_on=1, mask=0)
        # t = 30, fifteen coefficients near 2^62: Q(0) > 0, Q(4) > 0 and F0 > 0, but the discriminant bound
        # needs more than the 64 primes there are, so there is no exact discriminant
        huge = x_line('B1', -5, 30, 1, [1] + [1 if j % 2 else 2 ** 62 - 1 for j in range(1, 31)])
        out = self.drive([tie, ref, neg, conf, ref2, tie2, rep, bad_w, bad_e, raw, dead, huge])
        #                 r proposed confirmed refused undecided guard
        self.assertEqual(out[0], '0 1 0 0 1 0')
        self.assertEqual(out[1], '0 1 0 1 0 0')
        self.assertEqual(out[2], '0 1 0 0 1 1')
        self.assertEqual(out[3], '1 1 1 0 0 0')
        self.assertEqual(out[4], '0 1 0 1 0 0')
        self.assertEqual(out[5], '0 1 0 0 1 0')
        for i in range(6, 12):
            self.assertEqual(out[i], '0 1 0 0 1 1', i)
        self.assertEqual(ref_decide(1, 1, [1, 2], -1, [(0, 0)]), -1)
        self.assertEqual(ref_decide(1, 3, [3, 6], -1, [(0, 1)]), 1)

    # ---- (e) the switch ----
    def test_e_switch_off_and_on(self):
        total = printed = 0
        for cell in CELLS:
            ref = self.run_q('plain', *cell)
            self.assertNotIn('lf_exact', ref[1])
            for val in (('0', '2', ' 1', 'yes') if cell == CELLS[-1] else ()):
                self.assertEqual(self.run_q('plain', *cell, **{SWITCH: val})[:2], ref[:2], (cell, val))
            dflt = self.run_q('plain', *cell, **{SWITCH: '1'})
            for val in (('', '1') if cell == CELLS[-1] else ()):        # default on: unset, empty and "1" agree
                self.assertEqual(self.run_q('plain', *cell, **{SWITCH: val})[:2], dflt[:2], (cell, val))
            out, err, c = self.run_q('plain', *cell, **{SWITCH: '1'})
            self.assertEqual(out, ref[0])
            printed += ref[2]['solutions']
            self.assertEqual(c['lf_exact'], 1)
            self.assertEqual(c['lf_exact_table_diff'], 0)
            self.assertGreater(c['lf_exact_proposed'], 0)
            self.assertEqual(c['lf_exact_proposed'],
                             c['lf_exact_confirmed'] + c['lf_exact_refused'] + c['lf_exact_undecided'])
            self.assertLessEqual(c['lf_exact_guard'], c['lf_exact_undecided'])
            self.assertEqual(c['leaf_factored_rejects'], c['lf_exact_confirmed'])
            # measured on these cells: every proposal is confirmed, so the tree is unchanged
            self.assertEqual(c['lf_exact_confirmed'], c['lf_exact_proposed'], cell)
            self.assertEqual(LF_NAME.sub('', err), ref[1])
            total += c['lf_exact_proposed']
        self.assertGreater(printed, 100)                 # the cells print leaves, so "same output" says something
        print(f'\n(e) {total} proposals on {len(CELLS)} cells, all confirmed; {printed} leaves printed either way')

    # ---- (f) float and exact disagree ----
    def test_f_wrong_float_rejections_are_refused(self):
        ref = self.run_q('driver', *BUMP_CELL)                                   # the patched copy, patch idle
        self.assertEqual(ref[0], self.run_q('plain', *BUMP_CELL)[0])             # prints what the real file prints
        kept, rejected = ref[2]['solutions'], ref[2]['leaf_factored_rejects']
        self.assertGreater(kept, 50)
        self.assertGreater(rejected, 50)
        bad = self.run_q('driver', *BUMP_CELL, LFX_TEST_BUMP='1')                # the float decision alone
        self.assertEqual(bad[0], '')                                             # every leaf is lost
        self.assertEqual(bad[2]['solutions'], 0)
        self.assertEqual(bad[2]['leaf_factored_rejects'], rejected + kept)
        out, err, c = self.run_q('driver', *BUMP_CELL, LFX_TEST_BUMP='1', **{SWITCH: '1'})
        self.assertEqual(c['lf_exact_proposed'], rejected + kept)
        self.assertEqual(c['lf_exact_refused'], kept)
        self.assertEqual(c['lf_exact_confirmed'], rejected)
        self.assertEqual(c['lf_exact_undecided'], 0)
        self.assertEqual(out, ref[0])
        # the same run otherwise; only the certified discriminant was asked for once more per wrong proposal
        self.assertEqual(c['leaf_cert_calls'], ref[2]['leaf_cert_calls'] + kept)
        calls = re.compile(r' leaf_cert_calls=\d+')
        self.assertEqual(calls.sub('', LF_NAME.sub('', err)), calls.sub('', ref[1]))
        print(f'\n(f) {" ".join(BUMP_CELL[:2])} trace -{BUMP_CELL[2]}: float alone loses all {kept} leaves; '
              f'with the switch {c["lf_exact_refused"]} proposals refused, {c["lf_exact_confirmed"]} confirmed')

    # ---- (h) fixed-factor mode: both exits of step 4s ----
    def test_h_fixed_factor_mode(self):
        for cell in SM_CELLS:
            mode, args, trace, F, S = cell
            Fm, Sm = [int(m) for m in F.split(',')], [int(m) for m in S.split(',') if m]
            k, L = int(trace), int(args.split()[1])
            jobs = {'plain': ('plain', {}), 'on': ('plain', {SWITCH: '1'}), 'idle': ('driver', {}),
                    'old': ('old4s', {}),
                    'none': ('driver', {'LFX_TEST_SM': 'none'}),
                    'bad': ('driver', {'LFX_TEST_SM': 'bad'}),
                    'bad_on': ('driver', {'LFX_TEST_SM': 'bad', SWITCH: '1'}),
                    'bound': ('driver', {'LFX_TEST_SM': 'bound'}),
                    'bound_on': ('driver', {'LFX_TEST_SM': 'bound', SWITCH: '1'})}
            with ThreadPoolExecutor(len(jobs)) as pool:
                futs = {name: pool.submit(self.run_q, exe, mode, args, trace, ENUM_Q_F=F, ENUM_Q_S=S, **env)
                        for name, (exe, env) in jobs.items()}
                r = {name: fut.result() for name, fut in futs.items()}
            # the switch off: the mode ran, and nothing of the exact check shows
            ref = r['plain']
            self.assertIn(' smode nS=%d nF=%d ' % (len(Sm), len(Fm)), ref[1])
            self.assertNotIn('lf_exact', ref[1])
            self.assertEqual(r['idle'][:2], ref[:2])     # the patched copy, patch idle, is the real file
            self.assertEqual(r['old'][:2], ref[:2])      # step 4s as it was before prints the same bytes
            rejected = ref[2]['sm_leaf_rej']
            # the switch on, no fault: the same leaves and tree; every proposal confirmed (measured)
            out, err, c = r['on']
            self.assertEqual(out, ref[0])
            self.assertEqual(LF_NAME.sub('', err), ref[1])
            self.assertEqual((c['lf_exact'], c['lf_exact_table_diff']), (1, 0))
            self.assertEqual(c['lf_exact_proposed'], rejected)
            self.assertEqual(c['lf_exact_confirmed'], rejected)
            self.assertEqual(c['sm_leaf_rej'], rejected)
            self.assertGreater(c['lf_exact_div'], 0)
            self.assertGreater(c['lf_exact_proposed'], c['lf_exact_div'])     # both exits fire in each cell
            # the leaves step 4s chooses from, and what Python integers say about each
            lines = r['none'][0].splitlines()
            self.assertEqual(len(lines), ref[2]['solutions'] + rejected)
            hS = [1]
            for m in Sm:
                hS = pmul(hS, y_poly(m))
            div, verdict = [], []
            for ln in lines:
                q = [int(x) for x in ln.split()]
                self.assertEqual(q[0], L)
                div.append(any(len(q) >= len(h) and not any(pdivmod(q, h)[1]) for h in map(y_poly, Fm)))
                full = pmul(q, hS)
                verdict.append(None if div[-1] else ref_decide(
                    len(full) - 1, L, [(-1) ** i * x for i, x in enumerate(full)], k, CASES[mode]))
            ndiv = sum(div)
            self.assertEqual(c['lf_exact_div'], ndiv)    # the floating-point "not coprime" test was exact here
            kept = set(ref[0].splitlines())
            self.assertLessEqual(kept, set(lines))
            for ln, d, v in zip(lines, div, verdict):    # every leaf the real file rejects is rightly rejected
                if ln not in kept:
                    self.assertTrue(d or v == 1, ln)
            # fault "not coprime", every leaf
            self.assertEqual(r['bad'][0], '')
            self.assertEqual(r['bad'][2]['sm_leaf_rej'], len(lines))
            out, err, c = r['bad_on']
            self.assertEqual(out.splitlines(), [ln for ln, d in zip(lines, div) if not d])
            self.assertEqual((c['lf_exact_proposed'], c['lf_exact_div']), (len(lines), len(lines)))
            self.assertEqual((c['lf_exact_confirmed'], c['lf_exact_refused'], c['lf_exact_undecided']),
                             (ndiv, len(lines) - ndiv, 0))
            self.assertEqual(c['sm_leaf_rej'], ndiv)
            self.assertGreater(len(lines) - ndiv, ref[2]['solutions'])        # it also keeps what the bound rejects
            # fault "bound above F0", every leaf the first test lets through
            self.assertEqual(r['bound'][0], '')
            self.assertEqual(r['bound'][2]['sm_leaf_rej'], len(lines))
            out, err, c = r['bound_on']
            want = [ln for ln, d, v in zip(lines, div, verdict) if not d and v != 1]
            self.assertEqual(out.splitlines(), want)
            self.assertEqual((c['lf_exact_proposed'], c['lf_exact_div']), (len(lines), ndiv))
            self.assertEqual(c['lf_exact_confirmed'], len(lines) - len(want))
            self.assertEqual(c['lf_exact_refused'], verdict.count(0))
            self.assertEqual(c['lf_exact_undecided'], verdict.count(-1) + verdict.count(-2))
            self.assertEqual(c['sm_leaf_rej'], c['lf_exact_confirmed'])
            self.assertGreater(len(want), 0)
            self.assertGreater(verdict.count(1), 0)
            # the exact bound may use finer blocks and the parity term, so it keeps no more than step 4s
            self.assertLessEqual(set(want), kept)
            print(f'\n(h) F={F} S=[{S}] {args} trace -{trace}: {len(lines)} leaves, {ndiv} not coprime, '
                  f'{rejected - ndiv} over the bound, {len(kept)} kept; fault "not coprime": {len(lines) - ndiv} '
                  f'refused; fault "bound": {verdict.count(0)} refused, {len(kept) - len(want)} more rejected '
                  f'than step 4s rejects')

    # ---- (i) fixed-factor mode: the decision itself ----
    def test_i_fixed_factor_direct(self):
        def s_line(kind, mode, k, tfull, fs, t, L, E):
            return 'S %d %s %d %d %d %s %d %d %s' % (kind, mode, k, tfull, len(fs), ' '.join(
                '%d %d' % f for f in fs), t, L, ' '.join(map(str, E[1:])))
        rng = random.Random(951)
        cases, lines = [], []
        while len(cases) < 40:
            t, L, E = self.realistic(rng)
            Sm = rng.sample((3, 4, 5, 6, 8, 10, 12), rng.randint(1, 2))
            q = [(-1) ** i * x for i, x in enumerate(E)]
            full = q
            for m in Sm:
                full = pmul(full, y_poly(m))
            tf = len(full) - 1
            if t > 7 or tf > 10:
                continue
            Ef = [(-1) ** i * x for i, x in enumerate(full)]
            mode = rng.choice(['A0', 'A1', 'B0', 'B1'])
            a, dl = CASES[mode][0]
            lb = float_bound(tf, L, Ef, a, dl)
            if lb is None:                       # h_m, m in S, divides Q_rem as well: a squared factor
                k = 2
            else:
                target = lb * rng.choice([0.6, 0.9, 0.97, 1.03, 1.1, 1.6])
                k = round((2 * L * (2 * tf + dl - a) - 2 * Ef[1] - L * L - target * L * L) / (2 * L))
            fs = [(m, 1) for m in Sm] + [(m, 0) for m in rng.sample((7, 9, 14, 18), rng.randint(0, 2))]
            rng.shuffle(fs)
            cases.append((tf, L, Ef, k, CASES[mode]))
            lines.append(s_line(1, mode, k, tf, fs, t, L, E))
        seen = {1: 0, 0: 0, -1: 0, -2: 0}
        for (tf, L, Ef, k, cs), got in zip(cases, self.drive(lines)):
            want = ref_decide(tf, L, Ef, k, cs)
            seen[want] += 1
            r = (1, 1, 1, 0, 0, 0, 0) if want == 1 else (0, 1, 0, 1, 0, 0, 0) if want == 0 else \
                (0, 1, 0, 0, 1, 0, 0) if want == -1 else (0, 1, 0, 0, 1, 1, 0)
            self.assertEqual(got, ' '.join(map(str, r)), (tf, L, Ef, k, cs, want))
        self.assertGreater(seen[1], 5)
        self.assertGreater(seen[0], 5)
        self.assertGreater(seen[-2], 0)                  # the squared-factor case occurred
        # Q_rem = 3(y - 2)(y - 3) = 3y^2 - 15y + 18: h_4 = y - 2 divides it
        q4 = [3, 15, 18]
        # Q_rem = (3y - 2)(y - 1) = 3y^2 - 5y + 2: h_3 = y - 1 divides it
        q3 = [3, 5, 2]
        # Q_rem = 3y^2 - 14y + 14: no rational root, so coprime to every h_m of degree 1; degree 2 < deg h_7
        qc = [3, 14, 14]
        out = self.drive([
            s_line(0, 'B1', 1, 2, [(3, 0), (4, 0)], 2, 3, q4),      # some h_m of F divides: confirmed
            s_line(0, 'B1', 1, 3, [(5, 1), (4, 0)], 2, 3, q4),
            s_line(0, 'B1', 1, 2, [(3, 0), (4, 0)], 2, 3, qc),      # none divides: refused
            s_line(0, 'B1', 1, 2, [(7, 0), (9, 0)], 2, 3, qc),      # none can divide (degree): refused
            s_line(0, 'B1', 1, 2, [(4, 0), (11, 0)], 2, 3, qc),     # m = 11 is not in the table: nothing decided
            s_line(0, 'B1', 1, 2, [(11, 0), (3, 0)], 2, 3, q3),     # h_3 divides: confirmed, whatever 11 does
            s_line(0, 'B1', 1, -1, [(3, 0), (4, 0)], 2, 3, q4),     # the mode is off: nothing decided
            s_line(1, 'B1', 1, 7, [(11, 1)], 2, 3, qc),             # m = 11 in S: no exact h_S
            s_line(1, 'B1', 1, 4, [(4, 1)], 2, 3, qc),              # the full degree is 3, not 4
            s_line(1, 'B1', 1, 3, [(4, 1)], 2, 3, q4),              # h_4 squared divides Q
            s_line(1, 'B1', 1, -1, [(4, 1)], 2, 3, qc),             # the mode is off
        ])
        #          r proposed confirmed refused undecided guard div
        for i, want in enumerate(('1 1 1 0 0 0 1', '1 1 1 0 0 0 1', '0 1 0 1 0 0 1', '0 1 0 1 0 0 1',
                                  '0 1 0 0 1 1 1', '1 1 1 0 0 0 1', '0 1 0 0 1 1 1', '0 1 0 0 1 1 0',
                                  '0 1 0 0 1 1 0', '0 1 0 0 1 1 0', '0 1 0 0 1 1 0')):
            self.assertEqual(out[i], want, i)


class Pipeline(unittest.TestCase):
    # ---- (g) research switch ----
    def test_g_research_switch(self):
        import q_search
        self.assertIn(SWITCH, q_search.RESEARCH_ENV)
        # default on since v8 (ENUM_Q_VERSION 8): unset, empty and "1" are the approved search; the rest is refused
        for ok in ('', '1'):
            self.assertEqual(q_search.research_settings({SWITCH: ok}), '', repr(ok))
        for bad in ('0', '2', ' 1', 'yes'):
            self.assertEqual(q_search.research_settings({SWITCH: bad}), f'{SWITCH}={bad}', repr(bad))
        self.assertEqual(q_search.research_settings({}), '')
        self.assertIn('lf_exact', q_search.RESEARCH_MAX_COUNTERS)
        line = (' leaf_factored_rejects=7 astra_calls=0 astra_prunes=0 astra_bhits=0 lf_exact=1'
                ' lf_exact_proposed=9 lf_exact_confirmed=7 lf_exact_refused=1 lf_exact_undecided=1'
                ' lf_exact_guard=1 lf_exact_table_diff=0 lf_exact_div=4 a1b0_alive_mode=1')
        got = q_search.parse_research_counters(line)
        want = {'lf_exact': 1, 'lf_exact_proposed': 9, 'lf_exact_confirmed': 7, 'lf_exact_refused': 1,
                'lf_exact_undecided': 1, 'lf_exact_guard': 1, 'lf_exact_table_diff': 0, 'lf_exact_div': 4,
                'a1b0_alive_mode': 1}
        self.assertEqual(got, want)
        self.assertEqual(q_search.research_counter_fields(line, {SWITCH: '0'})['research_counters'], got)
        self.assertNotIn('research_counters', q_search.research_counter_fields(line, {}))


if __name__ == '__main__':
    unittest.main()
