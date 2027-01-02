"""Adversarial oracle tests for muse-resume/pipeline/a6_cert_arith.h (Step 1 foundation).

Compiles a tiny C harness against the header under both default flags and -ffp-contract=fast,
verifying:
- runtime FP environment and gradual-underflow/ties-to-even probes (a6_cert_fe64_ok);
- all four ASTRA v1 binary64 counterexamples (F0 N57, F1 N64 + eta0*da, E6 N123, E7 N132);
- ASTRA v2 findings (V100 C=2^-955 T=0, V183 z=1/4 gap, fmax(1, NaN) sticky check);
- F2 log_bounds / exp_lo / neg_log1m_lo accuracy and outward enclosure vs mpmath/math/Fraction;
- M1 exact scaled-integer G1 and Horner H_m = sum G_i D_{m+2-i} L^{m-i} vs exact Fraction.
"""
import math
import os
import random
import subprocess
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEADER = ROOT / "muse-resume" / "pipeline" / "a6_cert_arith.h"

HARNESS_C = r"""
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <math.h>
#include "a6_cert_arith.h"

static void dump_i128(__int128 x) {
  if (x == 0) { putchar('0'); return; }
  char buf[64];
  int n = 0;
  unsigned __int128 u;
  if (x < 0) { putchar('-'); u = (unsigned __int128)(-(x + 1)) + 1; }
  else u = (unsigned __int128)x;
  while (u > 0) { buf[n++] = (char)('0' + (u % 10)); u /= 10; }
  while (n > 0) putchar(buf[--n]);
}

int main(int argc, char **argv) {
  if (argc < 2) return 2;
  const char *cmd = argv[1];

  if (strcmp(cmd, "fp") == 0) {
    a6_cert_logtab_t tab;
    printf("%d %d %d\n", A6_CERT_FP_OK, a6_cert_fe64_ok(), a6_cert_log_init(&tab));
    return 0;
  }
  if (strcmp(cmd, "up_dn") == 0) {
    double a = strtod(argv[2], NULL);
    int k = atoi(argv[3]);
    printf("%.17a %.17a\n", a6_cert_up_k(a, k), a6_cert_dn_k(a, k));
    return 0;
  }
  if (strcmp(cmd, "bank") == 0) {
    double c = strtod(argv[2], NULL);
    double t = strtod(argv[3], NULL);
    int n = atoi(argv[4]);
    printf("%.17a\n", a6_cert_bank_u_hi(c, t, n));
    return 0;
  }
  if (strcmp(cmd, "dot_err") == 0) {
    int mode = atoi(argv[2]);
    if (mode == 1) {
      /* ASTRA v1 N64 counterexample: m=64, b_i=1, a_hat=0, da=(1, u, ..., u), eps_b=eta0=0 */
      double a[64], da[64], b[64];
      for (int i = 0; i < 64; i++) { a[i] = 0.0; b[i] = 1.0; da[i] = (i == 0) ? 1.0 : A6_CERT_U53; }
      printf("%.17a\n", a6_cert_dot_err_hi(64, a, da, b, 0.0, 0.0));
    } else if (mode == 2) {
      /* ASTRA v1 N64 eta0*da counterexample: m=1, a_hat=0, da=1, b_hat=0, eta0=2^-100 */
      double a[1] = {0.0}, da[1] = {1.0}, b[1] = {0.0};
      printf("%.17a\n", a6_cert_dot_err_hi(1, a, da, b, 0.0, 0x1p-100));
    } else if (mode == 3) {
      /* Zero input error dot (1, u) . (1, 1) -> must still emit >= u arithmetic bound */
      double a[2] = {1.0, A6_CERT_U53}, da[2] = {0.0, 0.0}, b[2] = {1.0, 1.0};
      printf("%.17a\n", a6_cert_dot_err_hi(2, a, da, b, 0.0, 0.0));
    }
    return 0;
  }
  if (strcmp(cmd, "log") == 0) {
    a6_cert_logtab_t tab;
    if (!a6_cert_log_init(&tab)) return 3;
    double x = strtod(argv[2], NULL);
    double lo = 0.0, hi = 0.0;
    int ok = a6_cert_log_bounds(&tab, x, &lo, &hi);
    printf("%d %.17a %.17a\n", ok, lo, hi);
    return 0;
  }
  if (strcmp(cmd, "exp") == 0) {
    a6_cert_logtab_t tab;
    if (!a6_cert_log_init(&tab)) return 3;
    double x = strtod(argv[2], NULL);
    double out = 0.0;
    int ok = a6_cert_exp_lo(&tab, x, &out);
    printf("%d %.17a\n", ok, out);
    return 0;
  }
  if (strcmp(cmd, "nlog1m") == 0) {
    double z = strtod(argv[2], NULL);
    printf("%.17a\n", a6_cert_neg_log1m_lo(z));
    return 0;
  }
  if (strcmp(cmd, "pen_div") == 0) {
    double nl = strtod(argv[2], NULL);
    double den = strtod(argv[3], NULL);
    printf("%.17a\n", a6_cert_pen_div_lo(nl, den));
    return 0;
  }
  if (strcmp(cmd, "lat_rem") == 0) {
    double lam = strtod(argv[2], NULL);
    double m = strtod(argv[3], NULL);
    double p = strtod(argv[4], NULL);
    double rem = -1.0;
    a6_cert_outcome_t st = a6_cert_lat_rem_hi(lam, m, p, &rem);
    printf("%d %.17a\n", (int)st, rem);
    return 0;
  }
  if (strcmp(cmd, "fmax_chk") == 0) {
    int ok = 1;
    double r = a6_cert_fmax_checked(1.0, NAN, &ok);
    printf("%d %d\n", ok, isnan(r));
    return 0;
  }
  if (strcmp(cmd, "a8_horner") == 0) {
    int64_t a1 = strtoll(argv[2], NULL, 10);
    int64_t trace_k = strtoll(argv[3], NULL, 10);
    int is_A = atoi(argv[4]);
    int64_t L = strtoll(argv[5], NULL, 10);
    int m = atoi(argv[6]);
    __int128 g1 = 0;
    if (!a6_cert_a8_g1(a1, trace_k, is_A, L, &g1)) { printf("OVF\n"); return 0; }
    __int128 G[16] = {0}, D[20] = {0};
    G[0] = -1;
    G[1] = g1;
    for (int i = 2; i <= m; i++) G[i] = (__int128)(i * 3 - 5);
    for (int j = 0; j <= m + 2; j++) D[j] = (__int128)(j * j + 1);
    __int128 H = 0;
    int ok = a6_cert_a8_horner(m, G, D, (__int128)L, &H);
    if (!ok) { printf("OVF\n"); return 0; }
    printf("OK ");
    dump_i128(g1);
    putchar(' ');
    dump_i128(H);
    putchar('\n');
    return 0;
  }
  return 2;
}
"""


def _build(tmpdir: Path, extra_flags):
  src = tmpdir / "harness.c"
  exe = tmpdir / f"harness_{len(extra_flags)}"
  src.write_text(HARNESS_C, encoding="utf-8")
  cmd = ["gcc", "-O2", "-Wall", "-Wextra", *extra_flags,
         "-I", str(HEADER.parent), str(src), "-o", str(exe), "-lm"]
  res = subprocess.run(cmd, capture_output=True, text=True, check=False)
  if res.returncode != 0:
    raise AssertionError(f"gcc failed: {res.stderr}\n{res.stdout}")
  if res.stderr.strip():
    raise AssertionError(f"unexpected compiler warnings: {res.stderr}")
  return exe


class TestA6CertArith(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls._tmp = tempfile.TemporaryDirectory()
    cls.tmpdir = Path(cls._tmp.name)
    cls.exes = [
        ("default", _build(cls.tmpdir, [])),
        ("fp-contract=fast", _build(cls.tmpdir, ["-ffp-contract=fast"])),
    ]

  @classmethod
  def tearDownClass(cls):
    cls._tmp.cleanup()

  def _run(self, exe: Path, *args: str) -> str:
    res = subprocess.run([str(exe), *args], capture_output=True, text=True, check=True)
    return res.stdout.strip()

  def test_fp_env_and_log_init(self):
    for label, exe in self.exes:
      with self.subTest(build=label):
        self.assertEqual(self._run(exe, "fp"), "1 1 1")

  def test_f0_counterexample_n57_and_subnormal_guard(self):
    # ASTRA v1 N57: A = (39/32) * 2^-847, k=5 (odd) failed v1; repaired uses even k=6.
    a = (39.0 / 32.0) * math.ldexp(1.0, -847)
    fa = Fraction(a)
    u = Fraction(1, 1 << 53)
    req_up = (1 + 3 * u) * fa + Fraction(1, 1 << 901)
    for label, exe in self.exes:
      with self.subTest(build=label):
        up_s, dn_s = self._run(exe, "up_dn", a.hex(), "6").split()
        self.assertGreaterEqual(Fraction(float.fromhex(up_s)), req_up)
        self.assertLessEqual(Fraction(float.fromhex(dn_s)), (1 - 5 * u) * fa)
        # Odd k must be rejected (NAN).
        odd_up, odd_dn = self._run(exe, "up_dn", a.hex(), "5").split()
        self.assertTrue(math.isnan(float.fromhex(odd_up)))
        self.assertTrue(math.isnan(float.fromhex(odd_dn)))
        # Tiny subnormal downward clamp returns exact 0.0.
        _, tiny_dn = self._run(exe, "up_dn", math.ldexp(1.0, -1074).hex(), "4").split()
        self.assertEqual(float.fromhex(tiny_dn), 0.0)

  def test_f1a_bank_v100_tiny_c(self):
    # ASTRA v2 V100: C = 2^-955, T = 0 must strictly enclose C.
    c = math.ldexp(1.0, -955)
    for label, exe in self.exes:
      with self.subTest(build=label):
        got = float.fromhex(self._run(exe, "bank", c.hex(), "0.0", "1"))
        self.assertGreaterEqual(Fraction(got), Fraction(c))

  def test_f1b_dot_err_counterexamples(self):
    u = Fraction(1, 1 << 53)
    for label, exe in self.exes:
      with self.subTest(build=label):
        # Mode 1: true error is 1 + 63u (v1 gave 1 + 8u).
        e1 = Fraction(float.fromhex(self._run(exe, "dot_err", "1")))
        self.assertGreaterEqual(e1, 1 + 63 * u)
        # Mode 2: omitted eta0 * da = 2^-100.
        e2 = Fraction(float.fromhex(self._run(exe, "dot_err", "2")))
        self.assertGreaterEqual(e2, Fraction(1, 1 << 100))
        # Mode 3: exact dot (1, u).(1, 1) rounds to 1; error must be >= u.
        e3 = Fraction(float.fromhex(self._run(exe, "dot_err", "3")))
        self.assertGreaterEqual(e3, u)

  def test_f2_log_exp_and_neg_log1m(self):
    rng = random.Random(20270101)
    xs = [1e-12, 0.5, 1.0, 1.0001, 2.0, math.e, 123.456, math.ldexp(1.0, 900)]
    xs += [math.ldexp(rng.uniform(0.5, 2.0), rng.randint(-100, 100)) for _ in range(25)]
    ex = [-620.0, -50.0, -0.3, 0.0, 0.3, 1.0, 20.0, 620.0]
    for label, exe in self.exes:
      with self.subTest(build=label):
        for x in xs:
          ok_s, lo_s, hi_s = self._run(exe, "log", x.hex()).split()
          self.assertEqual(ok_s, "1")
          lo, hi = float.fromhex(lo_s), float.fromhex(hi_s)
          exact = math.log(x)
          self.assertLessEqual(lo, exact)
          self.assertGreaterEqual(hi, exact)
        for x in ex:
          ok_s, lo_s = self._run(exe, "exp", x.hex()).split()
          self.assertEqual(ok_s, "1")
          lo = float.fromhex(lo_s)
          self.assertLessEqual(lo, math.exp(x))
        # ASTRA V183: gap at z = 0.25 is ~0.0002471766 < 0.000248.
        nl = float.fromhex(self._run(exe, "nlog1m", (0.25).hex()))
        exact_nl = -math.log(0.75)
        self.assertLessEqual(nl, exact_nl)
        self.assertLess(exact_nl - nl, 0.000248)

  def test_e6_subnormal_square_before_div(self):
    # ASTRA v1 N123: nl_lo = 1.25 * 2^-537, den_hi = 2^-800 (v1 overshot by 1.280x).
    nl = 1.25 * math.ldexp(1.0, -537)
    den = math.ldexp(1.0, -800)
    exact = (Fraction(nl) ** 2) / Fraction(den)
    for label, exe in self.exes:
      with self.subTest(build=label):
        got = float.fromhex(self._run(exe, "pen_div", nl.hex(), den.hex()))
        self.assertLessEqual(Fraction(got), exact)

  def test_e7_lat_rem_and_fmax_nan(self):
    # ASTRA v1 N132: lam_bar = 1 + 2u, M_hi = pen_lo = 1.25 -> exact diff = 2.5u (v1 gave 2u).
    lam = 1.0 + 2.0 * math.ldexp(1.0, -53)
    m = 1.25
    p = 1.25
    exact = Fraction(lam) * Fraction(m) - Fraction(p)
    for label, exe in self.exes:
      with self.subTest(build=label):
        st_s, rem_s = self._run(exe, "lat_rem", lam.hex(), m.hex(), p.hex()).split()
        self.assertEqual(st_s, "1")  # A6_CERT_ALIVE
        self.assertGreaterEqual(Fraction(float.fromhex(rem_s)), exact)
        # Negative slack must return A6_CERT_DEAD (2).
        st_dead, _ = self._run(exe, "lat_rem", "1.0", "1.0", "1.5").split()
        self.assertEqual(st_dead, "2")
        # NaN trap must fail sticky check (ok=0, isnan=1).
        self.assertEqual(self._run(exe, "fmax_chk"), "0 1")

  def test_m1_exact_scaled_horner(self):
    # Verify G1 = a1 - (trace_k + is_A)*L and H_m = sum G_i D_{m+2-i} L^{m-i} exactly.
    cases = [
        (30, -2, 0, 7, 1),
        (30, -2, 1, 7, 4),
        (120, -2, 1, 13, 6),
    ]
    for label, exe in self.exes:
      with self.subTest(build=label):
        for a1, trace_k, is_A, L, m in cases:
          out = self._run(exe, "a8_horner", str(a1), str(trace_k), str(is_A), str(L), str(m))
          parts = out.split()
          self.assertEqual(parts[0], "OK")
          g1_got = int(parts[1])
          h_got = int(parts[2])
          # Cross-check against F0 definition: L^2*(1+F0)/2 = L^2*(1 + (2a1 - 2(trace_k+is_A)L - L^2)/L^2)/2
          f0 = Fraction(2 * a1 - 2 * (trace_k + is_A) * L - L * L, L * L)
          g1_exact = (L * L * (1 + f0)) / 2
          self.assertEqual(g1_exact.denominator, 1)
          self.assertEqual(g1_got, g1_exact.numerator)
          G = [-1, g1_exact.numerator] + [i * 3 - 5 for i in range(2, m + 1)]
          D = [j * j + 1 for j in range(m + 3)]
          h_exact = sum(G[i] * D[m + 2 - i] * (L ** (m - i)) for i in range(m + 1))
          self.assertEqual(h_got, h_exact)


if __name__ == "__main__":
  unittest.main()
