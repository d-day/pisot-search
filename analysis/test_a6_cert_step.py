"""Inline one-step rounding in a6_cert_arith.h against libm nextafter / nextafterl, bit for bit.

a6_step_up/dn and a6_stepl_up/dn are compared with libm (called through a volatile pointer, so the
compiler cannot fold or replace it) on edge values and on many random encodings, with a fixed seed.
"""
import re
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEADER = ROOT / "muse-resume" / "pipeline" / "a6_cert_arith.h"

HARNESS_C = r"""
#include <stdio.h>
#include "a6_cert_arith.h"

static double (*volatile ref_d)(double, double) = nextafter;
static long double (*volatile ref_l)(long double, long double) = nextafterl;
static long long checked_d = 0, checked_l = 0, bad = 0;

static uint64_t state = 0x1083ULL;
static uint64_t rnd(void) { /* splitmix64 */
  uint64_t z = (state += 0x9e3779b97f4a7c15ULL);
  z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ULL;
  z = (z ^ (z >> 27)) * 0x94d049bb133111ebULL;
  return z ^ (z >> 31);
}

static void one_d(double x) {
  double a = a6_step_up(x), b = ref_d(x, INFINITY);
  double c = a6_step_dn(x), d = ref_d(x, -INFINITY);
  checked_d += 2;
  if (memcmp(&a, &b, sizeof a) || memcmp(&c, &d, sizeof c)) {
    if (bad++ < 10) printf("BAD double %a: up %a/%a dn %a/%a\n", x, a, b, c, d);
  }
}

/* Only the 10 value bytes of an x87 long double are meaningful. */
static void one_l(long double x) {
  long double a = a6_stepl_up(x), b = ref_l(x, HUGE_VALL);
  long double c = a6_stepl_dn(x), d = ref_l(x, -HUGE_VALL);
  checked_l += 2;
  if (memcmp(&a, &b, 10) || memcmp(&c, &d, 10)) {
    if (bad++ < 10) printf("BAD long double %La: up %La/%La dn %La/%La\n", x, a, b, c, d);
  }
}

static double from_bits(uint64_t u) { double x; memcpy(&x, &u, sizeof x); return x; }

static long double from_parts(uint64_t m, unsigned int se) {
  a6_ld_bits_t u;
  memset(&u, 0, sizeof u);
  u.p.m = m;
  u.p.se = (uint16_t)se;
  return u.v;
}

int main(void) {
  /* Edges: +-k around every boundary of the encoding, both signs. */
  const uint64_t ed[] = {0, 0x000fffffffffffffULL, 0x0010000000000000ULL, 0x0020000000000000ULL,
                         0x3ff0000000000000ULL, 0x7fefffffffffffffULL, 0x7ff0000000000000ULL,
                         0x7ff8000000000000ULL};
  for (unsigned i = 0; i < sizeof ed / sizeof ed[0]; i++)
    for (int k = -3; k <= 3; k++) {
      uint64_t u = ed[i] + (uint64_t)(int64_t)k;
      one_d(from_bits(u & 0x7fffffffffffffffULL));
      one_d(from_bits((u & 0x7fffffffffffffffULL) | 0x8000000000000000ULL));
    }
  const unsigned int ex[] = {0, 1, 2, 0x3ffe, 0x3fff, 0x7ffd, 0x7ffe, 0x7fff};
  const uint64_t mt[] = {0, 1, 2, 0x7ffffffffffffffeULL, 0x7fffffffffffffffULL,
                         0x8000000000000000ULL, 0x8000000000000001ULL, 0xc000000000000000ULL,
                         0xfffffffffffffffeULL, UINT64_MAX};
  for (unsigned i = 0; i < sizeof ex / sizeof ex[0]; i++)
    for (unsigned j = 0; j < sizeof mt / sizeof mt[0]; j++) {
      /* Valid encodings only: exponent 0 has the integer bit clear, all others have it set. */
      if ((ex[i] == 0) != ((mt[j] >> 63) == 0)) continue;
      one_l(from_parts(mt[j], ex[i]));
      one_l(from_parts(mt[j], ex[i] | 0x8000u));
    }
  one_d(DBL_MAX); one_d(-DBL_MAX); one_d(INFINITY); one_d(-INFINITY); one_d(NAN);
  one_l(LDBL_MAX); one_l(-LDBL_MAX); one_l(LDBL_MIN); one_l(-LDBL_MIN);
  one_l(HUGE_VALL); one_l(-HUGE_VALL); one_l((long double)NAN);
  one_l(from_parts(1, 0)); one_l(from_parts(1, 0x8000u));

  for (int i = 0; i < 400000; i++) {
    one_d(from_bits(rnd()));                                   /* any encoding */
    one_d((double)(int64_t)rnd() * 0x1p-40);                   /* everyday magnitudes */
    one_d(from_bits(rnd() & 0x801fffffffffffffULL));           /* around the subnormal edge */
    uint64_t r = rnd();
    one_l(from_parts(rnd() | 0x8000000000000000ULL, (unsigned)(r % 0x7fff) + ((r >> 63) ? 0x8000u : 0) + 0u));
    one_l(from_parts(0x8000000000000000ULL | (rnd() & 3), (unsigned)(r % 0x7fff) | 1u));
    one_l(from_parts(UINT64_MAX - (rnd() & 3), (unsigned)(r % 0x7fff) | 1u));
    one_l((long double)(int64_t)rnd() * 0x1p-40L);
  }
  printf("checked_d=%lld checked_l=%lld bad=%lld\n", checked_d, checked_l, bad);
#ifdef A6C_PROF
  printf("dir=%lld dirl=%lld\n", a6c_calls_dir, a6c_calls_dirl);
#endif
  return bad != 0;
}
"""


class TestA6CertStep(unittest.TestCase):
  def test_inline_steps_match_libm(self):
    builds = [["-O2"], ["-O0"], ["-O3", "-march=native", "-fno-math-errno"], ["-O2", "-DA6C_PROF"]]
    with tempfile.TemporaryDirectory() as tmp:
      src = Path(tmp) / "harness.c"
      src.write_text(HARNESS_C, encoding="utf-8")

      def run(i):
        exe = Path(tmp) / f"h{i}"
        cc = subprocess.run(
            ["gcc", "-Wall", "-Wextra", *builds[i], "-I", str(HEADER.parent), str(src),
             "-o", str(exe), "-lm"], capture_output=True, text=True, check=False)
        if cc.returncode != 0 or cc.stderr.strip():
          return cc.returncode or 1, cc.stderr
        res = subprocess.run([str(exe)], capture_output=True, text=True, check=False)
        return res.returncode, res.stdout

      with ThreadPoolExecutor(len(builds)) as pool:
        results = list(pool.map(run, range(len(builds))))
    for flags, (code, out) in zip(builds, results):
      with self.subTest(flags=flags):
        self.assertEqual(code, 0, out)
        m = re.search(r"checked_d=(\d+) checked_l=(\d+) bad=(\d+)", out)
        self.assertIsNotNone(m, out)
        self.assertGreater(int(m.group(1)), 2_000_000)
        self.assertGreater(int(m.group(2)), 3_000_000)
        self.assertEqual(int(m.group(3)), 0)
        if "-DA6C_PROF" in flags:
          # Each comparison takes exactly one step.
          self.assertIn(f"dir={m.group(1)} dirl={m.group(2)}", out)


if __name__ == "__main__":
  unittest.main()
