"""enum_q.c vb_prepare (the unchecked path): no signed overflow before the size tests, fail open after.

  python3 -m unittest analysis.test_enum_q_vb_prepare -v        (needs gcc; about 5 s)

A.6 review (docs/reviews/elbowroom_A6_astra_review.md, finding 5): vb_prepare used to multiply in __int128
before its magnitude estimates (azm, sm) could reject. Signed overflow is undefined behaviour even
when the function then returns 0. Now the estimates run first, and every integer step is overflow-
checked; an overflow that the estimates did not foresee returns 0 (no moment bounds, nothing pruned).

The harness includes the real enum_q.c (main renamed), sets the globals vb_prepare reads, and calls the
real vb_prepare. Each case is compared with an exact Python model:
  azb = sum_{i<n} (-1)^i C(2(t-i), n-i) E_i
  sb  = -( n azb L^(n-1) + sum_{i=1}^{n-1} AZ_i L^(i-1) SZ_(n-i) )
The build uses -fsanitize=signed-integer-overflow -fno-sanitize-recover=all when gcc has it, so the
old order (overflow before the test) aborts the process instead of passing by luck.
"""
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from math import comb

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(REPO, 'muse-resume', 'pipeline', 'enum_q.c')
GCC = shutil.which('gcc') or shutil.which('cc')
INT128_MAX = (1 << 127) - 1

HARNESS = r'''
#define main enum_q_search_main_unused
#include "@ENUM_Q@"
#undef main
#include <stdlib.h>
static __int128 parse(const char *s){
  int neg = (*s == '-'); if(neg || *s == '+') s++;
  __int128 v = 0; for(; *s; s++) v = v*10 + (*s - '0');
  return neg ? -v : v;
}
static void put(__int128 v){
  char d[48]; int j = 47; d[j] = 0;
  unsigned __int128 a = v < 0 ? -(unsigned __int128)v : (unsigned __int128)v;
  if(a == 0) d[--j] = '0';
  while(a){ d[--j] = '0' + (int)(a % 10); a /= 10; }
  if(v < 0) d[--j] = '-';
  fputs(d + j, stdout);
}
int main(void){
  for(int i=0;i<64;i++){
    binom_[i][0]=binom_[i][i]=1; ibinom_[i][0]=ibinom_[i][i]=1;
    for(int j=1;j<i;j++){ binom_[i][j]=binom_[i-1][j-1]+binom_[i-1][j]; ibinom_[i][j]=ibinom_[i-1][j-1]+ibinom_[i-1][j]; }
  }
  char tok[8][64], v[64];
  while(scanf("%63s %63s %63s %63s", tok[0], tok[1], tok[2], tok[3]) == 4){
    t = atoi(tok[0]); L = atoi(tok[1]); int n = atoi(tok[2]); long long Ecap = atoll(tok[3]);
    ipowL_[0]=1;
    for(int i=1;i<64;i++){
      long double nx = (long double)ipowL_[i-1]*(long double)L;
      ipowL_[i] = (ipowL_[i-1] != 0 && nx < 1e34L) ? ipowL_[i-1]*(__int128)L : 0;
    }
    for(int i=0;i<64;i++) ipowL_ld_[i] = ipowL_[i] ? i128_ld(ipowL_[i]) : 0.0L;
    for(int i=0;i<n;i++){ scanf("%63s", v); E_[i] = atoll(v); }
    for(int i=1;i<n;i++){ scanf("%63s", v); AZ_[i] = parse(v); az_ld_[i] = i128_ld(AZ_[i]); }
    for(int i=1;i<n;i++){ scanf("%63s", v); SZ_[i] = parse(v); sz_ld_[i] = i128_ld(SZ_[i]); }
    vb_chk = 0; vb_ok_[n-1] = 1;
    __int128 azb = 12345, sb = 54321;                    // untouched unless the call returns 1
    int r = vb_prepare(n, Ecap, &azb, &sb);
    printf("%d ", r); put(azb); fputs(" ", stdout); put(sb); puts("");
  }
  return 0;
}
'''


def model(t, L, n, ecap, E, AZ, SZ):
    """Exact (az, sb) of vb_prepare when it succeeds."""
    az = sum((-1) ** i * comb(2 * (t - i), n - i) * E[i] for i in range(n))
    s = n * az * L ** (n - 1) + sum(AZ[i] * L ** (i - 1) * SZ[n - i] for i in range(1, n))
    return az, -s


def line(t, L, n, ecap, E, AZ, SZ):
    """One case: header, E_0..E_{n-1}, AZ_1..AZ_{n-1}, SZ_1..SZ_{n-1} (index 0 of AZ, SZ unused)."""
    return ' '.join(map(str, [t, L, n, ecap, *E[:n], *AZ[1:n], *SZ[1:n]]))


@unittest.skipUnless(GCC, 'needs a C compiler')
class VbPrepare(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        h = os.path.join(cls.tmp.name, 'h.c')
        with open(h, 'w', newline='\n') as fh:
            fh.write(HARNESS.replace('@ENUM_Q@', SRC.replace('\\', '/')))
        exe = os.path.join(cls.tmp.name, 'h')
        for san in (['-fsanitize=signed-integer-overflow', '-fno-sanitize-recover=all'], []):
            p = subprocess.run([GCC, '-O0', '-w', *san, '-o', exe, h, '-lm'], capture_output=True, text=True)
            if p.returncode == 0:
                break
        else:
            raise RuntimeError(p.stderr[-800:])
        cls.exe, cls.sanitized = exe, bool(san)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_cases(self, cases):
        p = subprocess.run([self.exe], input='\n'.join(line(*c) for c in cases) + '\n',
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, 'harness died (a signed overflow aborts it): ' + p.stderr[-400:])
        out = [ln.split() for ln in p.stdout.splitlines()]
        self.assertEqual(len(out), len(cases))
        return out

    def test_matches_exact_model_when_nothing_overflows(self):
        rng = random.Random(20261231)
        cases = []
        for _ in range(300):
            t = rng.randint(4, 17)
            L = rng.randint(1, 15)
            n = rng.randint(2, min(t - 1, 9))
            E = [L] + [rng.randint(0, 3 * L * comb(t, i)) for i in range(1, n)]
            AZ = [0] + [rng.randint(-10 ** 9, 10 ** 9) for _ in range(1, n)]
            SZ = [0] + [rng.randint(-10 ** 9, 10 ** 9) for _ in range(1, n)]
            cases.append((t, L, n, rng.randint(0, 10 ** 6), E, AZ, SZ))
        for c, (r, az, sb) in zip(cases, self.run_cases(cases)):
            self.assertEqual(r, '1', c)
            self.assertEqual((int(az), int(sb)), model(*c), c)

    def test_large_values_that_fit_still_work(self):
        """A state well inside the estimates' limits but with products near 1e36: same exact answer."""
        t, L, n = 12, 1000, 8
        E = [L, 5, 7, 11, 13, 17, 19, 23]
        AZ = [0] + [(-1) ** i * 10 ** 13 for i in range(1, n)]       # AZ_i L^(i-1) SZ_(n-i) ~ 1e13 * 1e18 * 1e3
        SZ = [0] + [10 ** 3 + i for i in range(1, n)]
        c = (t, L, n, 100, E, AZ, SZ)
        (r, az, sb), = self.run_cases([c])
        self.assertEqual(r, '1')
        self.assertEqual((int(az), int(sb)), model(*c))
        self.assertLess(abs(int(sb)), 10 ** 36)

    def test_zero_sz_with_big_az_is_not_an_overflow(self):
        """AZ_7 * L^6 would pass 2^127 on its own, but SZ_1 = 0, so the estimate term is 0 and the
        (AZ*SZ)*L^k order never forms the big product."""
        t, L, n = 12, 1000, 8
        E = [L] + [0] * 7
        AZ = [0] * 8
        SZ = [0] * 8
        AZ[7] = 2 * 10 ** 20
        assert AZ[7] * L ** 6 > INT128_MAX
        c = (t, L, n, 0, E, AZ, SZ)
        (r, az, sb), = self.run_cases([c])
        self.assertEqual(r, '1')
        self.assertEqual((int(az), int(sb)), model(*c))

    def test_review_stress_is_rejected_before_any_overflow(self):
        """The review's input: t=30, L=100000, n=6, E_0 = L, earlier coefficients 0. The old code formed
        6 C(60,6) L^6 > 3e38 before the estimate could return; now the estimate returns first (with the
        sanitized build the old order aborts the harness)."""
        t, L, n = 30, 100000, 6
        c = (t, L, n, 10, [L, 0, 0, 0, 0, 0], [0] * 6, [0] * 6)
        assert n * comb(2 * t, n) * L ** n > INT128_MAX
        (r, az, sb), = self.run_cases([c])
        self.assertEqual((r, az, sb), ('0', '12345', '54321'))       # rejected, outputs untouched

    def test_overflow_the_estimates_miss_fails_open(self):
        """A large negative E_1 drives the long double estimate azm negative, below its gate, while the
        exact n * az * L^(n-1) is about 1e51: the call must return 0 and leave the outputs alone."""
        t, L, n = 30, 100000, 6
        E = [L, -9 * 10 ** 18, 0, 0, 0, 0]
        az, _ = model(t, L, n, 5, E, [0] * n, [0] * n)
        assert abs(n * az * L ** (n - 1)) > INT128_MAX
        c = (t, L, n, 5, E, [0] * n, [0] * n)
        (r, az, sb), = self.run_cases([c])
        self.assertEqual((r, az, sb), ('0', '12345', '54321'))

    def test_source_checks_before_it_multiplies(self):
        """Source-level guard: in vb_prepare both estimate gates come before any __int128 arithmetic."""
        with open(SRC, encoding='utf-8') as fh:
            src = fh.read()
        body = src[src.index('static inline int vb_prepare(int n'):]
        body = body[:body.index('\n}\n')]
        gate2 = body.index('if(sm > 1e36L) return 0;')
        self.assertLess(body.index('if(azm > 1e30L) return 0;'), gate2)
        before = body[body.index('{\n'):gate2]               # after the signature, which names __int128 pointers
        self.assertNotIn('__int128', before)
        self.assertNotIn('ibinom_', before)
        self.assertIn('__builtin_mul_overflow', body[gate2:])


if __name__ == '__main__':
    unittest.main()
