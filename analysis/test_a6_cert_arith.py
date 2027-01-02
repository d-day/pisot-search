"""Adversarial oracle tests for muse-resume/pipeline/a6_cert_arith.h (Step 1 foundation).

Compiles a tiny C harness against the header under:
- default flags (-O2 -Wall -Wextra),
- -O2 -ffp-contract=fast, and
- -O3 -mfma -ffp-contract=fast (with objdump check verifying no unintended FMA fusion).

Verifies against exact fractions.Fraction and 60-digit decimal.Decimal oracles:
- runtime FP environment checks (including all bad MXCSR and x87 control-word modes);
- all four ASTRA v1 binary64 counterexamples (F0 N57, F1 N64 + eta0*da, E6 N123, E7 N132);
- ASTRA v2 findings (V100 C=2^-955 T=0, V183 z=1/4 gap, fmax(1, NaN) sticky check);
- Claude PR #1033 review findings (even_k(INT_MAX), a8_g1(INT64_MAX), lat_rem_hi edges,
  bank_u_hi length-64 sum, dot_err_hi eps_b/eta0/63u, M1 trace_k=+2 & overflow, and
  high-precision rounding edges for log, exp, neg_log1m, sqrt, pen_div, and up_k).
"""
import decimal
import math
import random
import re
import subprocess
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEADER = ROOT / "muse-resume" / "pipeline" / "a6_cert_arith.h"

decimal.getcontext().prec = 60


def _dec_from_float(x: float) -> decimal.Decimal:
  f = Fraction(x)
  return decimal.Decimal(f.numerator) / decimal.Decimal(f.denominator)


def _dec_ln(x: float) -> decimal.Decimal:
  return _dec_from_float(x).ln()


def _dec_exp(x: float) -> decimal.Decimal:
  return _dec_from_float(x).exp()


def _dec_sqrt(x: float) -> decimal.Decimal:
  return _dec_from_float(x).sqrt()


HARNESS_C = r"""
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <limits.h>
#include <string.h>
#include <math.h>
#include "a6_cert_arith.h"

/* Force-emitted non-inline control that SHOULD fuse under -O3 -mfma -ffp-contract=fast. */
__attribute__((noinline)) double control_fma_probe(double a, double b, double c) {
  return a * b + c;
}

/* Keep helper symbols visible in objdump when compiled with -O3 -mfma -ffp-contract=fast. */
__attribute__((noinline)) double call_bank_probe(double c, double t, int n) {
  return a6_cert_bank_u_hi(c, t, n);
}

__attribute__((noinline)) a6_cert_outcome_t call_lat_rem_probe(
    double lam, double m, double p, double *rem) {
  return a6_cert_lat_rem_hi(lam, m, p, rem);
}

__attribute__((noinline)) int call_exp_probe(
    const a6_cert_logtab_t *tab, double x, double *out) {
  return a6_cert_exp_lo(tab, x, out);
}

__attribute__((noinline)) int call_log_probe(
    const a6_cert_logtab_t *tab, double x, double *lo, double *hi) {
  return a6_cert_log_bounds(tab, x, lo, hi);
}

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

static int test_bad_fpenv_modes(void) {
  unsigned int orig_mx = 0;
  unsigned short orig_cw = 0;
  __asm__ __volatile__("stmxcsr %0" : "=m"(orig_mx));
  __asm__ __volatile__("fnstcw %0" : "=m"(orig_cw));

  /* MXCSR bad bits: RC=01/10/11 (bits 14:13), FTZ (bit 15), DAZ (bit 6). */
  unsigned int bad_mx[] = {
      0x2000u, 0x4000u, 0x6000u, 0x8000u, 0x0040u
  };
  for (size_t i = 0; i < sizeof(bad_mx) / sizeof(bad_mx[0]); i++) {
    unsigned int m = (orig_mx & ~0xE040u) | bad_mx[i];
    __asm__ __volatile__("ldmxcsr %0" : : "m"(m));
    int ok1 = a6_cert_fpenv_ok();
    int ok2 = a6_cert_fe64_ok();
    __asm__ __volatile__("ldmxcsr %0" : : "m"(orig_mx));
    if (ok1 != 0 || ok2 != 0) {
      printf("BAD_MX %zu %d %d\n", i, ok1, ok2);
      return 1;
    }
  }

  /* x87 CW bad bits: RC=01/10/11 (bits 11:10), PC=00/10 (bits 9:8 != 11). */
  unsigned short bad_cw[] = {
      0x0700u, 0x0B00u, 0x0F00u, 0x0000u, 0x0200u
  };
  for (size_t i = 0; i < sizeof(bad_cw) / sizeof(bad_cw[0]); i++) {
    unsigned short c = (unsigned short)((orig_cw & ~0x0F00u) | bad_cw[i]);
    __asm__ __volatile__("fldcw %0" : : "m"(c));
    int ok1 = a6_cert_fpenv_ok();
    int ok2 = a6_cert_fe64_ok();
    __asm__ __volatile__("fldcw %0" : : "m"(orig_cw));
    if (ok1 != 0 || ok2 != 0) {
      printf("BAD_CW %zu %d %d\n", i, ok1, ok2);
      return 1;
    }
  }
  printf("OK\n");
  return 0;
}

int main(int argc, char **argv) {
  if (argc < 2) return 2;
  const char *cmd = argv[1];

  if (strcmp(cmd, "fp") == 0) {
    a6_cert_logtab_t tab;
    printf("%d %d %d\n", A6_CERT_FP_OK, a6_cert_fe64_ok(), a6_cert_log_init(&tab));
    return 0;
  }
  if (strcmp(cmd, "bad_fp") == 0) {
    return test_bad_fpenv_modes();
  }
  if (strcmp(cmd, "even_k") == 0) {
    printf("%d %d %d %d %d\n",
           a6_cert_even_k(-5),
           a6_cert_even_k(4),
           a6_cert_even_k(5),
           a6_cert_even_k(257),
           a6_cert_even_k(INT_MAX));
    return 0;
  }
  if (strcmp(cmd, "up_dn") == 0) {
    double a = strtod(argv[2], NULL);
    int k = atoi(argv[3]);
    printf("%.17a %.17a\n", a6_cert_up_k(a, k), a6_cert_dn_k(a, k));
    return 0;
  }
  if (strcmp(cmd, "sqrt_lohi") == 0) {
    double x = strtod(argv[2], NULL);
    printf("%.17a %.17a\n", a6_cert_sqrt_lo(x), a6_cert_sqrt_hi(x));
    return 0;
  }
  if (strcmp(cmd, "bank") == 0) {
    double c = strtod(argv[2], NULL);
    double t = strtod(argv[3], NULL);
    int n = atoi(argv[4]);
    printf("%.17a\n", call_bank_probe(c, t, n));
    return 0;
  }
  if (strcmp(cmd, "bank64") == 0) {
    /* n=64, x=1, w=(1, 63 copies of u*(1+2^-30)) -> T_hat rounds to 1.0, loss is 63u. */
    double u = A6_CERT_U53;
    double step = u * (1.0 + 0x1p-30);
    double t_hat = 1.0;
    for (int j = 1; j < 64; j++) t_hat += step;
    double u_hi = call_bank_probe(t_hat, t_hat, 64);
    printf("%.17a %.17a\n", t_hat, u_hi);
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
    } else if (mode == 4) {
      /* eps_b > 0: m=1, a_hat=2.0, da=0.25, b_hat=4.0, eps_b=0.5, eta0=0.0 */
      double a[1] = {2.0}, da[1] = {0.25}, b[1] = {4.0};
      printf("%.17a\n", a6_cert_dot_err_hi(1, a, da, b, 0.5, 0.0));
    } else if (mode == 5) {
      /* eta0 > 0 with nonzero a_hat: m=1, a_hat=-3.0, da=0.5, b_hat=0.0, eta0=0.25 */
      double a[1] = {-3.0}, da[1] = {0.5}, b[1] = {0.0};
      printf("%.17a\n", a6_cert_dot_err_hi(1, a, da, b, 0.0, 0.25));
    } else if (mode == 6) {
      /* m=64 zero-input-error sum with 63u rounding loss */
      double a[64], da[64], b[64];
      a[0] = 1.0; b[0] = 1.0; da[0] = 0.0;
      for (int i = 1; i < 64; i++) {
        a[i] = A6_CERT_U53 * (1.0 + 0x1p-30);
        b[i] = 1.0;
        da[i] = 0.0;
      }
      printf("%.17a\n", a6_cert_dot_err_hi(64, a, da, b, 0.0, 0.0));
    }
    return 0;
  }
  if (strcmp(cmd, "log") == 0) {
    a6_cert_logtab_t tab;
    if (!a6_cert_log_init(&tab)) return 3;
    double x = strtod(argv[2], NULL);
    double lo = 0.0, hi = 0.0;
    int ok = call_log_probe(&tab, x, &lo, &hi);
    printf("%d %.17a %.17a\n", ok, lo, hi);
    return 0;
  }
  if (strcmp(cmd, "exp") == 0) {
    a6_cert_logtab_t tab;
    if (!a6_cert_log_init(&tab)) return 3;
    double x = strtod(argv[2], NULL);
    double out = 0.0;
    int ok = call_exp_probe(&tab, x, &out);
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
    a6_cert_outcome_t st = call_lat_rem_probe(lam, m, p, &rem);
    printf("%d %.17a\n", (int)st, rem);
    return 0;
  }
  if (strcmp(cmd, "fmax_chk") == 0) {
    int ok = 1;
    double r = a6_cert_fmax_checked(1.0, NAN, &ok);
    printf("%d %d\n", ok, isnan(r));
    return 0;
  }
  if (strcmp(cmd, "a8_g1_max") == 0) {
    __int128 g1 = 0;
    int ok = a6_cert_a8_g1(0, INT64_MAX, 1, 5, &g1);
    printf("%d ", ok);
    dump_i128(g1);
    putchar('\n');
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
  if (strcmp(cmd, "a8_horner_ovf") == 0) {
    __int128 big = ((__int128)1 << 100);
    __int128 G[3] = {big, big, big};
    __int128 D[5] = {big, big, big, big, big};
    __int128 H = 0;
    printf("%d\n", a6_cert_a8_horner(2, G, D, 120, &H));
    return 0;
  }
  if (strcmp(cmd, "ctrl") == 0) {
    printf("%.17a\n", control_fma_probe(strtod(argv[2], NULL), strtod(argv[3], NULL), strtod(argv[4], NULL)));
    return 0;
  }
  return 2;
}
"""


def _build(tmpdir: Path, name: str, extra_flags):
  src = tmpdir / "harness.c"
  exe = tmpdir / f"harness_{name}"
  if not src.exists():
    src.write_text(HARNESS_C, encoding="utf-8")
  opt = extra_flags if any(f.startswith("-O") for f in extra_flags) else ["-O2", *extra_flags]
  cmd = ["gcc", "-Wall", "-Wextra", *opt,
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
        ("default", _build(cls.tmpdir, "def", ["-O2"])),
        ("fp-contract=fast", _build(cls.tmpdir, "fast", ["-O2", "-ffp-contract=fast"])),
        ("o3-mfma-fast", _build(cls.tmpdir, "fma", ["-O3", "-mfma", "-ffp-contract=fast"])),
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
        self.assertEqual(self._run(exe, "bad_fp"), "OK")

  def test_fma_contraction_suppressed_in_helpers(self):
    fma_exe = dict(self.exes)["o3-mfma-fast"]
    dis = subprocess.run(
        ["objdump", "-d", str(fma_exe)], capture_output=True, text=True, check=True
    ).stdout
    fn_re = re.compile(r"^[0-9a-f]+ <([^>]+)>:$", re.MULTILINE)
    fused_re = re.compile(r"\bvf(?:n)?m(?:add|sub)\d+s[sd]\b")
    matches = list(fn_re.finditer(dis))
    sections = {}
    for i, m in enumerate(matches):
      end = matches[i + 1].start() if i + 1 < len(matches) else len(dis)
      sections[m.group(1)] = dis[m.end():end]
    # Control function must actually fuse under -O3 -mfma -ffp-contract=fast.
    self.assertIn("control_fma_probe", sections)
    self.assertTrue(fused_re.search(sections["control_fma_probe"]),
                    "control_fma_probe did not emit a fused instruction")
    # Every a6_cert_* helper except lat_rem_hi (explicit fma) must have zero fused ops.
    checked = 0
    for name, body in sections.items():
      if name.startswith("a6_cert_"):
        checked += 1
        if name.startswith("a6_cert_lat_rem_hi"):
          continue
        self.assertIsNone(fused_re.search(body), f"unexpected FMA fusion in {name}")
    self.assertGreaterEqual(checked, 1)

  def test_even_k_and_f0_counterexample_n57(self):
    a = (39.0 / 32.0) * math.ldexp(1.0, -847)
    fa = Fraction(a)
    u = Fraction(1, 1 << 53)
    req_up = (1 + 3 * u) * fa + Fraction(1, 1 << 901)
    for label, exe in self.exes:
      with self.subTest(build=label):
        self.assertEqual(self._run(exe, "even_k"), "4 4 6 -1 -1")
        up_s, dn_s = self._run(exe, "up_dn", a.hex(), "6").split()
        self.assertGreaterEqual(Fraction(float.fromhex(up_s)), req_up)
        self.assertLessEqual(Fraction(float.fromhex(dn_s)), (1 - 5 * u) * fa)
        # Odd k rejected (NAN).
        odd_up, odd_dn = self._run(exe, "up_dn", a.hex(), "5").split()
        self.assertTrue(math.isnan(float.fromhex(odd_up)))
        self.assertTrue(math.isnan(float.fromhex(odd_dn)))
        # Tiny subnormal inputs: up_k >= 2^-900, dn_k == 0.
        tiny_up, tiny_dn = self._run(exe, "up_dn", math.ldexp(1.0, -1074).hex(), "4").split()
        self.assertGreaterEqual(Fraction(float.fromhex(tiny_up)), Fraction(1, 1 << 900))
        self.assertEqual(float.fromhex(tiny_dn), 0.0)

  def test_f1a_bank_v100_and_length_64(self):
    c = math.ldexp(1.0, -955)
    u = Fraction(1, 1 << 53)
    # Exact true sum for bank64: 1 + 63 * u * (1 + 2^-30).
    t_true = 1 + 63 * u * (1 + Fraction(1, 1 << 30))
    for label, exe in self.exes:
      with self.subTest(build=label):
        got = float.fromhex(self._run(exe, "bank", c.hex(), "0.0", "1"))
        self.assertGreaterEqual(Fraction(got), Fraction(c))
        # Length-64 accumulation loss test: C_hi = T_hat = 1 + 126u, T_true = 1 + 63u*(1+2^-30).
        t_hat_s, u_hi_s = self._run(exe, "bank64").split()
        t_hat = Fraction(float.fromhex(t_hat_s))
        u_hi = Fraction(float.fromhex(u_hi_s))
        self.assertGreater(t_hat - t_true, 62 * u)
        self.assertGreaterEqual(u_hi, t_hat - t_true)

  def test_f1b_dot_err_counterexamples(self):
    u = Fraction(1, 1 << 53)
    for label, exe in self.exes:
      with self.subTest(build=label):
        # Mode 1: true error is 1 + 63u (v1 gave 1 + 8u).
        self.assertGreaterEqual(Fraction(float.fromhex(self._run(exe, "dot_err", "1"))), 1 + 63 * u)
        # Mode 2: omitted eta0 * da = 2^-100.
        self.assertGreaterEqual(Fraction(float.fromhex(self._run(exe, "dot_err", "2"))), Fraction(1, 1 << 100))
        # Mode 3: exact dot (1, u).(1, 1) rounds to 1; error must be >= u.
        self.assertGreaterEqual(Fraction(float.fromhex(self._run(exe, "dot_err", "3"))), u)
        # Mode 4: eps_b=0.5, a_hat=2, da=0.25, b_hat=4 -> worst error (1.5)*(0.25*4) + 0.5*(2*4) = 5.5
        self.assertGreaterEqual(Fraction(float.fromhex(self._run(exe, "dot_err", "4"))), Fraction(11, 2))
        # Mode 5: eta0=0.25, a_hat=-3, da=0.5 -> eta0*(|a_hat|+da) = 0.875
        self.assertGreaterEqual(Fraction(float.fromhex(self._run(exe, "dot_err", "5"))), Fraction(7, 8))
        # Mode 6: m=64 zero-input-error sum with 63u accumulation loss.
        self.assertGreaterEqual(Fraction(float.fromhex(self._run(exe, "dot_err", "6"))), 63 * u)

  def test_f2_log_exp_sqrt_and_neg_log1m_high_precision(self):
    rng = random.Random(20270101)
    # Near 1, near anchors (1 + j/128), tiny/subnormal-adjacent, and large (2^900).
    xs = [1e-12, 0.5, math.nextafter(1.0, 0.0), 1.0, math.nextafter(1.0, 2.0),
          1.0 + 1.0 / 128.0, math.nextafter(1.0 + 5.0 / 128.0, 0.0),
          math.nextafter(1.0 + 5.0 / 128.0, 2.0), 2.0, math.e, math.ldexp(1.0, 900)]
    xs += [math.ldexp(rng.uniform(0.5, 2.0), rng.randint(-100, 100)) for _ in range(20)]
    ln2 = math.log(2.0)
    ex = [-620.0, -50.0, -0.5 * ln2 - 1e-12, -0.5 * ln2 + 1e-12, -0.3,
          0.0, 0.3, 0.5 * ln2 - 1e-12, 0.5 * ln2 + 1e-12, 1.0, 20.0, 620.0]
    sq = [0.0, 2.0, 3.0, 5.0, math.ldexp(1.0, -1022), 1.0 + math.ldexp(1.0, -52)]
    zs = [0.0, 1e-8, 0.01, 0.05, 0.09, 0.25]
    for label, exe in self.exes:
      with self.subTest(build=label):
        for x in xs:
          ok_s, lo_s, hi_s = self._run(exe, "log", x.hex()).split()
          self.assertEqual(ok_s, "1")
          lo, hi = _dec_from_float(float.fromhex(lo_s)), _dec_from_float(float.fromhex(hi_s))
          exact = _dec_ln(x)
          self.assertLessEqual(lo, exact)
          self.assertGreaterEqual(hi, exact)
        for x in ex:
          ok_s, lo_s = self._run(exe, "exp", x.hex()).split()
          self.assertEqual(ok_s, "1")
          self.assertLessEqual(_dec_from_float(float.fromhex(lo_s)), _dec_exp(x))
        for x in sq:
          lo_s, hi_s = self._run(exe, "sqrt_lohi", x.hex()).split()
          exact = _dec_sqrt(x)
          self.assertLessEqual(_dec_from_float(float.fromhex(lo_s)), exact)
          self.assertGreaterEqual(_dec_from_float(float.fromhex(hi_s)), exact)
        for z in zs:
          nl = float.fromhex(self._run(exe, "nlog1m", z.hex()))
          exact_nl = -_dec_ln(1.0 - z)
          self.assertLessEqual(_dec_from_float(nl), exact_nl)
          if z == 0.25:
            self.assertLess(float(exact_nl - _dec_from_float(nl)), 0.000248)

  def test_e6_subnormal_square_and_normal_edges(self):
    cases = [
        (1.25 * math.ldexp(1.0, -537), math.ldexp(1.0, -800)),  # ASTRA v1 N123
        (0.0, 1.0),
        (1.5, 3.0),
        (math.ldexp(1.0, -200), math.ldexp(1.0, -300)),
    ]
    for label, exe in self.exes:
      with self.subTest(build=label):
        for nl, den in cases:
          exact = (Fraction(nl) ** 2) / Fraction(den)
          got = float.fromhex(self._run(exe, "pen_div", nl.hex(), den.hex()))
          self.assertLessEqual(Fraction(got), exact)

  def test_e7_lat_rem_and_fmax_nan(self):
    u = math.ldexp(1.0, -53)
    for label, exe in self.exes:
      with self.subTest(build=label):
        # ASTRA v1 N132: exact diff = 2.5u (v1 gave 2u).
        lam = 1.0 + 2.0 * u
        st_s, rem_s = self._run(exe, "lat_rem", lam.hex(), (1.25).hex(), (1.25).hex()).split()
        self.assertEqual(st_s, "1")
        self.assertGreaterEqual(Fraction(float.fromhex(rem_s)), Fraction(lam) * Fraction(1.25) - Fraction(1.25))
        # Exact zero slack (1, 1, 1) must be ALIVE (1), not DEAD (2).
        st_eq, rem_eq = self._run(exe, "lat_rem", "1.0", "1.0", "1.0").split()
        self.assertEqual(st_eq, "1")
        self.assertGreaterEqual(float.fromhex(rem_eq), 0.0)
        # fma rounds down case: (1+2u, 1+2u, 0.5).
        st_rd, rem_rd = self._run(exe, "lat_rem", lam.hex(), lam.hex(), (0.5).hex()).split()
        self.assertEqual(st_rd, "1")
        self.assertGreaterEqual(Fraction(float.fromhex(rem_rd)), Fraction(lam) * Fraction(lam) - Fraction(0.5))
        # Negative slack must return A6_CERT_DEAD (2).
        st_dead, _ = self._run(exe, "lat_rem", "1.0", "1.0", "1.5").split()
        self.assertEqual(st_dead, "2")
        # NaN trap must fail sticky check.
        self.assertEqual(self._run(exe, "fmax_chk"), "0 1")

  def test_m1_exact_scaled_horner_and_overflows(self):
    cases = [
        (30, 2, 0, 7, 1),   # actual search trace_k = +2
        (30, 2, 1, 7, 4),
        (120, 2, 1, 13, 6),
        (30, -2, 0, 7, 1),
    ]
    for label, exe in self.exes:
      with self.subTest(build=label):
        # INT64_MAX + is_A=1 must not overflow int64_t.
        ok_s, g1_s = self._run(exe, "a8_g1_max").split()
        self.assertEqual(ok_s, "1")
        self.assertEqual(int(g1_s), -(1 << 63) * 5)
        # Horner overflow must return 0 (fallback signal).
        self.assertEqual(self._run(exe, "a8_horner_ovf"), "0")
        for a1, trace_k, is_A, L, m in cases:
          parts = self._run(exe, "a8_horner", str(a1), str(trace_k), str(is_A), str(L), str(m)).split()
          self.assertEqual(parts[0], "OK")
          g1_got, h_got = int(parts[1]), int(parts[2])
          f0 = Fraction(2 * a1 - 2 * (trace_k + is_A) * L - L * L, L * L)
          g1_exact = (L * L * (1 + f0)) / 2
          self.assertEqual(g1_exact.denominator, 1)
          self.assertEqual(g1_got, g1_exact.numerator)
          G = [-1, g1_exact.numerator] + [i * 3 - 5 for i in range(2, m + 1)]
          D = [j * j + 1 for j in range(m + 3)]
          self.assertEqual(h_got, sum(G[i] * D[m + 2 - i] * (L ** (m - i)) for i in range(m + 1)))


if __name__ == "__main__":
  unittest.main()
