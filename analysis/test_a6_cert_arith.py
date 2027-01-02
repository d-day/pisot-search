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
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEADER = ROOT / "muse-resume" / "pipeline" / "a6_cert_arith.h"

decimal.getcontext().prec = 60


def _dec_from_float(x: float) -> decimal.Decimal:
  f = Fraction(x)
  return decimal.Decimal(f.numerator) / decimal.Decimal(f.denominator)


def _frac_from_hex_ld(s: str) -> Fraction:
  """Parse a C %.21La hex float losslessly into an exact Fraction (preserves 80-bit x87)."""
  s = s.strip()
  neg = False
  if s.startswith("-"):
    neg = True
    s = s[1:]
  elif s.startswith("+"):
    s = s[1:]
  if not s.lower().startswith("0x"):
    raise ValueError(f"not a hex float: {s!r}")
  mant, exp_s = s[2:].lower().split("p")
  exp = int(exp_s)
  if "." in mant:
    ip, fp = mant.split(".")
    frac_bits = 4 * len(fp)
    num = int(ip + fp, 16)
  else:
    frac_bits = 0
    num = int(mant, 16)
  if neg:
    num = -num
  shift = exp - frac_bits
  if shift >= 0:
    return Fraction(num << shift, 1)
  return Fraction(num, 1 << (-shift))


def _dec_from_hex_ld(s: str) -> decimal.Decimal:
  f = _frac_from_hex_ld(s)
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

__attribute__((noinline)) double call_neg_log1m_full_probe(
    const a6_cert_logtab_t *tab, double z) {
  return a6_cert_neg_log1m_full_lo(tab, z);
}

__attribute__((noinline)) int call_newton_probe(
    int n, int t, __int128 en, __int128 en1, const __int128 *ib, double *out) {
  return a6_cert_newton_hi(n, t, en, en1, ib, out);
}

__attribute__((noinline)) a6_cert_outcome_t call_psd_probe(
    int k, const double *w, const double *lo, const double *hi,
    double *olo, double *ohi) {
  return a6_cert_a8_psd_bounds(k, w, lo, hi, olo, ohi);
}

__attribute__((noinline)) a6_cert_outcome_t call_c_win_probe(
    a6_iv_t B_iv, int L, int m, double mlo, double mhi,
    long long *clo, long long *chi) {
  return a6_cert_a8_c_window(B_iv, L, m, mlo, mhi, clo, chi);
}

__attribute__((noinline)) int call_iv_child_probe(
    a6_iv_t B_iv, long long c, int L, int m, a6_iv_t w_off,
    a6_iv_t *gn, double *nlo, double *nhi) {
  return a6_cert_a8_iv_child(B_iv, c, L, m, w_off, gn, nlo, nhi);
}

__attribute__((noinline)) int call_exact_child_probe(
    __int128 H, long long c, __int128 Lp1, a6_iv_t ipL2, __int128 L2,
    int m, a6_iv_t w_off, __int128 *Gn, double *nlo, double *nhi) {
  return a6_cert_a8_exact_child(H, c, Lp1, ipL2, L2, m, w_off, Gn, nlo, nhi);
}

__attribute__((noinline)) int call_consts_probe(a6_iv_t *ln2, a6_iv_t *pi) {
  return a6_cert_init_consts(ln2, pi);
}

__attribute__((noinline)) a6_iv_t call_cospi_probe(a6_iv_t pi, long long p, long long q) {
  return a6_iv_cospi(pi, p, q);
}

__attribute__((noinline)) a6_cert_outcome_t call_tfast_probe(
    int j, const long double *w, const long double *c_hat,
    long double *q_hi_ld_out, double *beta_hi_d_out) {
  return a6_cert_tfast_eval(j, w, c_hat, q_hi_ld_out, beta_hi_d_out);
}

__attribute__((noinline)) int call_tp_probe(
    double n0, double n1, double n2,
    double e0, double e1, double e2,
    double d0_hi, double d1, double d1_err, double d2_hi,
    long long X, double *pen_lo_out, double *den_hi_out) {
  return a6_cert_tp_eval(n0, n1, n2, e0, e1, e2, d0_hi, d1, d1_err, d2_hi,
                         X, pen_lo_out, den_hi_out);
}

__attribute__((noinline)) int call_gram_probe(
    int u, const double *row_Q, const double *p0_hi, const double *p1_hi,
    double ax, int have_dual, double pen_lo, double den_hi,
    int *used_dual_out, double *lam_bar_out) {
  return a6_cert_gram_lam_bar(u, row_Q, p0_hi, p1_hi, ax, have_dual,
                              pen_lo, den_hi, used_dual_out, lam_bar_out);
}

__attribute__((noinline)) a6_cert_outcome_t call_ep_pole_probe(
    const a6_cert_logtab_t *tab, __int128 m128, __int128 f0num,
    int p, int L_val, int N_atoms, double *epen_lo_out) {
  return a6_cert_ep_pole_epen_lo(tab, m128, f0num, p, L_val, N_atoms, epen_lo_out);
}

__attribute__((noinline)) double call_m3_score_probe(
    double K_hi, double T1_lo, double l, double L1_lo,
    int c_cr, double cross_lo, double cross_hi) {
  return a6_cert_m3_score_hi(K_hi, T1_lo, l, L1_lo, c_cr, cross_lo, cross_hi);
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
  if (strcmp(cmd, "fmin_chk") == 0) {
    int ok = 1;
    double r = a6_cert_fmin_checked(1.0, NAN, &ok);
    int ok2 = 1;
    double r2 = a6_cert_fmin_checked(2.5, -1.5, &ok2);
    printf("%d %d %d %.17a\n", ok, isnan(r), ok2, r2);
    return 0;
  }
  if (strcmp(cmd, "dir_ops") == 0) {
    double a = strtod(argv[2], NULL);
    double b = strtod(argv[3], NULL);
    printf("%.17a %.17a %.17a %.17a %.17a %.17a %.17a %.17a\n",
           a6_cert_add_lo(a, b), a6_cert_add_hi(a, b),
           a6_cert_sub_lo(a, b), a6_cert_sub_hi(a, b),
           a6_cert_mul_lo(a, b), a6_cert_mul_hi(a, b),
           a6_cert_div_lo(a, b), a6_cert_div_hi(a, b));
    return 0;
  }
  if (strcmp(cmd, "nlog1m_full") == 0) {
    a6_cert_logtab_t tab;
    if (!a6_cert_log_init(&tab)) return 3;
    double z = strtod(argv[2], NULL);
    printf("%.17a\n", call_neg_log1m_full_probe(&tab, z));
    return 0;
  }
  if (strcmp(cmd, "consts") == 0) {
    a6_iv_t ln2, pi;
    int ok = call_consts_probe(&ln2, &pi);
    printf("%d %.21La %.21La %.21La %.21La\n", ok, ln2.lo, ln2.hi, pi.lo, pi.hi);
    return 0;
  }
  if (strcmp(cmd, "cospi") == 0) {
    a6_iv_t ln2, pi;
    if (!call_consts_probe(&ln2, &pi)) return 3;
    long long p = strtoll(argv[2], NULL, 10);
    long long q = strtoll(argv[3], NULL, 10);
    a6_iv_t r = call_cospi_probe(pi, p, q);
    printf("%d %.17a %.17a\n", a6_iv_ok(r), a6_iv_to_d_lo(r), a6_iv_to_d_hi(r));
    return 0;
  }
  if (strcmp(cmd, "i128") == 0) {
    /* argv: pairs of hex words (hi, lo) of the two's-complement value. */
    for (int i = 2; i + 1 < argc; i += 2) {
      unsigned __int128 u = ((unsigned __int128)strtoull(argv[i], NULL, 16) << 64)
                            | (unsigned __int128)strtoull(argv[i + 1], NULL, 16);
      a6_iv_t r = a6_iv_i128((__int128)u);
      printf("%d %.21La %.21La\n", a6_iv_ok(r), r.lo, r.hi);
    }
#ifdef A6C_PROF
    printf("%lld\n", a6c_calls_i128);
#else
    printf("noprof\n");
#endif
    return 0;
  }
  if (strcmp(cmd, "iv_misc") == 0) {
    a6_iv_t ln2, pi;
    if (!call_consts_probe(&ln2, &pi)) return 3;
    /* i128: INT128_MIN and INT128_MAX */
    __int128 i_max = (__int128)(((unsigned __int128)1 << 127) - 1);
    __int128 i_min = -i_max - 1;
    a6_iv_t vmax = a6_iv_i128(i_max);
    a6_iv_t vmin = a6_iv_i128(i_min);
    /* div_pos bad domain */
    a6_iv_t bad1 = a6_iv_div_pos(a6_iv_pt(1.0L), a6_iv_mk(-1.0L, 1.0L));
    a6_iv_t bad2 = a6_iv_div_pos(a6_iv_pt(1.0L), a6_iv_pt(0.0L));
    a6_iv_t lp = a6_iv_log_pt(ln2, 3.0L);
    a6_iv_t lg = a6_iv_log(ln2, a6_iv_mk(2.0L, 4.0L));
    printf("%d %d %.21La %.21La %.21La %.21La %d %d %.17a %.17a %.17a %.17a\n",
           a6_iv_ok(vmax), a6_iv_ok(vmin),
           vmax.lo, vmax.hi, vmin.lo, vmin.hi,
           a6_iv_ok(bad1), a6_iv_ok(bad2),
           a6_iv_to_d_lo(lp), a6_iv_to_d_hi(lp),
           a6_iv_to_d_lo(lg), a6_iv_to_d_hi(lg));
    return 0;
  }
  if (strcmp(cmd, "newton") == 0) {
    int n = atoi(argv[2]);
    int t = atoi(argv[3]);
    int shift = atoi(argv[4]);
    __int128 ib[33] = {0};
    ib[0] = 1;
    for (int i = 1; i <= t; i++) {
      for (int j = i; j >= 1; j--) ib[j] += ib[j - 1];
    }
    __int128 en = (__int128)strtoll(argv[5], NULL, 10) << shift;
    __int128 en1 = (__int128)strtoll(argv[6], NULL, 10) << shift;
    double q_hi = 0.0;
    int ok = call_newton_probe(n, t, en, en1, ib, &q_hi);
    printf("%d %.17a\n", ok, q_hi);
    return 0;
  }
  if (strcmp(cmd, "psd_batch") == 0) {
    /* Read test cases from stdin: k, w[0..k], nu_lo[0..k], nu_hi[0..k]. */
    int k;
    while (scanf("%d", &k) == 1) {
      double w[16], lo[16], hi[16];
      for (int i = 0; i <= k; i++) if (scanf("%lf", &w[i]) != 1) return 4;
      for (int i = 0; i <= k; i++) if (scanf("%lf", &lo[i]) != 1) return 4;
      for (int i = 0; i <= k; i++) if (scanf("%lf", &hi[i]) != 1) return 4;
      double olo = 0.0, ohi = 0.0;
      a6_cert_outcome_t st = call_psd_probe(k, w, lo, hi, &olo, &ohi);
      printf("%d %.17a %.17a\n", (int)st, olo, ohi);
    }
    return 0;
  }
  if (strcmp(cmd, "psd_bad") == 0) {
    double w_bad_k[2] = {0.0, 2.0}, lo0[2] = {1.0, 0.0}, hi0[2] = {1.0, 0.0};
    double w_big[2] = {0x1p41, 1.0};
    double w_ok[2] = {0.0, 1.0}, lo_nan[2] = {1.0, NAN}, hi_nan[2] = {1.0, 0.0};
    double olo, ohi;
    int s1 = (int)call_psd_probe(1, w_bad_k, lo0, hi0, &olo, &ohi);
    int s2 = (int)call_psd_probe(1, w_big, lo0, hi0, &olo, &ohi);
    int s3 = (int)call_psd_probe(1, w_ok, lo_nan, hi_nan, &olo, &ohi);
    /* Non-PSD: w = [-1, 1], nu_0 = 1, nu_1 = 2 -> Q = 2*1 - 2*2 = -2 < 0 */
    double w_np[2] = {-1.0, 1.0}, lo_np[2] = {1.0, 2.0}, hi_np[2] = {1.0, 2.0};
    int s4 = (int)call_psd_probe(1, w_np, lo_np, hi_np, &olo, &ohi);
    printf("%d %d %d %d\n", s1, s2, s3, s4);
    return 0;
  }
  if (strcmp(cmd, "a8_boundary") == 0) {
    /* ASTRA precision boundary: m=9, L=64, H=2^60+1, c=1 -> exact g_10 = 2^-66 */
    __int128 H = ((__int128)1 << 60) + 1;
    __int128 L10 = ((__int128)1 << 60);
    a6_iv_t B_iv = a6_iv_div_pos(a6_iv_i128(H), a6_iv_i128(L10));
    a6_iv_t g_next;
    double nlo = 0.0, nhi = 0.0;
    int ok = call_iv_child_probe(B_iv, 1, 64, 9, a6_iv_pt(0.0L), &g_next, &nlo, &nhi);
    /* Mutant: narrow B_iv to binary64 before subtracting c. */
    a6_iv_t B_narrow = a6_iv_pt((long double)(double)B_iv.lo);
    a6_iv_t g_bad;
    double blo = 0.0, bhi = 0.0;
    int ok_bad = call_iv_child_probe(B_narrow, 1, 64, 9, a6_iv_pt(0.0L), &g_bad, &blo, &bhi);
    printf("%d %.21La %.21La %d %.21La %.21La\n",
           ok, g_next.lo, g_next.hi, ok_bad, g_bad.lo, g_bad.hi);
    return 0;
  }
  if (strcmp(cmd, "a8_shift") == 0) {
    /* ASTRA m=1, L=10, B=-80, F0=3/5, w_-=1/2, w_+=0, nu_1=0 -> c=-76, g_2 != mu_1 */
    a6_iv_t B_iv = a6_iv_pt(-80.0L);
    a6_iv_t w_off = a6_iv_pt(-0.5L);
    double mu_pt = -0.5; /* nu_1 + w_off */
    long long clo = 0, chi = 0;
    int st = (int)call_c_win_probe(B_iv, 10, 1, mu_pt, mu_pt, &clo, &chi);
    /* Mutant: drop w_off shift (pass nu_1 = 0 directly). */
    long long clo_bad = 0, chi_bad = 0;
    int st_bad = (int)call_c_win_probe(B_iv, 10, 1, 0.0, 0.0, &clo_bad, &chi_bad);
    /* Exact child update: H = B * L^2 = -8000, Lpow_2 = 100, ipL_3 = 1000 */
    __int128 Gn = 0;
    double enlo = 0.0, enhi = 0.0;
    int ok_ex = call_exact_child_probe(-8000, -76, 100, a6_iv_pt(1000.0L), 100,
                                       1, w_off, &Gn, &enlo, &enhi);
    /* Interval child update */
    a6_iv_t g2;
    double inlo = 0.0, inhi = 0.0;
    int ok_iv = call_iv_child_probe(B_iv, -76, 10, 1, w_off, &g2, &inlo, &inhi);
    printf("%d %lld %lld %d %lld %lld %d ", st, clo, chi, st_bad, clo_bad, chi_bad, ok_ex);
    dump_i128(Gn);
    printf(" %.17a %.17a %d %.21La %.21La %.17a %.17a\n",
           enlo, enhi, ok_iv, g2.lo, g2.hi, inlo, inhi);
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
  if (strcmp(cmd, "ws0_tfast") == 0) {
    int j = atoi(argv[2]);
    long double w[18] = {0}, c_hat[18] = {0};
    for (int i = 0; i <= j; i++) w[i] = strtold(argv[3 + i], NULL);
    for (int i = 0; i <= j; i++) c_hat[i] = strtold(argv[4 + j + i], NULL);
    long double q_hi = 0.0L;
    double b_hi = 0.0;
    a6_cert_outcome_t st = call_tfast_probe(j, w, c_hat, &q_hi, &b_hi);
    printf("%d %.21La %.17a\n", (int)st, q_hi, b_hi);
    return 0;
  }
  if (strcmp(cmd, "ws0_tp") == 0) {
    double n0 = strtod(argv[2], NULL), n1 = strtod(argv[3], NULL), n2 = strtod(argv[4], NULL);
    double e0 = strtod(argv[5], NULL), e1 = strtod(argv[6], NULL), e2 = strtod(argv[7], NULL);
    double d0 = strtod(argv[8], NULL), d1 = strtod(argv[9], NULL), d1e = strtod(argv[10], NULL);
    double d2 = strtod(argv[11], NULL);
    long long X = strtoll(argv[12], NULL, 10);
    double pen = -1.0, den = -1.0;
    int ok = call_tp_probe(n0, n1, n2, e0, e1, e2, d0, d1, d1e, d2, X, &pen, &den);
    printf("%d %.17a %.17a\n", ok, pen, den);
    return 0;
  }
  if (strcmp(cmd, "ws0_gram") == 0) {
    int u = atoi(argv[2]);
    int have_dual = atoi(argv[3]);
    double ax = strtod(argv[4], NULL);
    double pen_lo = strtod(argv[5], NULL);
    double den_hi = strtod(argv[6], NULL);
    double row_Q[4] = {0}, p0_hi[4] = {0}, p1_hi[4] = {0};
    for (int z = 0; z < u && z < 4 && 7 + z < argc; z++) row_Q[z] = strtod(argv[7 + z], NULL);
    for (int z = 0; z < u && z < 4 && 7 + u + z < argc; z++) p0_hi[z] = strtod(argv[7 + u + z], NULL);
    for (int z = 0; z < u && z < 4 && 7 + 2 * u + z < argc; z++) p1_hi[z] = strtod(argv[7 + 2 * u + z], NULL);
    int used = -1;
    double lam = -1.0;
    int ok = call_gram_probe(u, row_Q, p0_hi, p1_hi, ax, have_dual, pen_lo, den_hi, &used, &lam);
    printf("%d %d %.17a\n", ok, used, lam);
    return 0;
  }
  if (strcmp(cmd, "ws0_ep_pole") == 0) {
    a6_cert_logtab_t tab;
    if (!a6_cert_log_init(&tab)) return 3;
    int sh = atoi(argv[2]);
    __int128 m128 = (__int128)strtoll(argv[3], NULL, 10) << sh;
    __int128 f0num = (__int128)strtoll(argv[4], NULL, 10);
    int p = atoi(argv[5]);
    int L_val = atoi(argv[6]);
    int N_atoms = atoi(argv[7]);
    double epen = -1.0;
    a6_cert_outcome_t st = call_ep_pole_probe(&tab, m128, f0num, p, L_val, N_atoms, &epen);
    printf("%d %.17a\n", (int)st, epen);
    return 0;
  }
  if (strcmp(cmd, "ws0_m3_score") == 0) {
    double K_hi = strtod(argv[2], NULL);
    double T1_lo = strtod(argv[3], NULL);
    double l = strtod(argv[4], NULL);
    double L1_lo = strtod(argv[5], NULL);
    int c_cr = atoi(argv[6]);
    double cross_lo = strtod(argv[7], NULL);
    double cross_hi = strtod(argv[8], NULL);
    printf("%.17a\n", call_m3_score_probe(K_hi, T1_lo, l, L1_lo, c_cr, cross_lo, cross_hi));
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
    # Compile the builds side by side to keep the file under ten seconds.
    (cls.tmpdir / "harness.c").write_text(HARNESS_C, encoding="utf-8")
    builds = [
        ("default", "def", ["-O2"]),
        ("fp-contract=fast", "fast", ["-O2", "-ffp-contract=fast"]),
        ("o3-mfma-fast", "fma", ["-O3", "-mfma", "-ffp-contract=fast"]),
        ("prof", "prof", ["-O2", "-DA6C_PROF"]),
    ]
    with ThreadPoolExecutor(len(builds)) as pool:
      exes = list(pool.map(lambda b: _build(cls.tmpdir, b[1], b[2]), builds))
    cls.exes = [(label, exe) for (label, _, _), exe in zip(builds[:3], exes)]
    cls.prof_exe = exes[3]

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
    # Every a6_cert_* / a6_iv_* helper except lat_rem_hi (explicit fma) must have zero fused ops.
    checked = 0
    for name, body in sections.items():
      if name.startswith("a6_cert_") or name.startswith("a6_iv_"):
        checked += 1
        if name.startswith("a6_cert_lat_rem_hi"):
          continue
        self.assertIsNone(fused_re.search(body), f"unexpected FMA fusion in {name}")
    self.assertGreaterEqual(checked, 10)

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

  def test_ws1_fmin_directed_ops_and_neg_log1m_full(self):
    zs = [0.0, 0.25, math.nextafter(0.25, 1.0), 0.5, 0.9, 0.99, 0.9999]
    bad_zs = [-1e-15, 1.0, float("nan")]
    for label, exe in self.exes:
      with self.subTest(build=label):
        ok1, isn, ok2, r2 = self._run(exe, "fmin_chk").split()
        self.assertEqual((ok1, isn, ok2), ("0", "1", "1"))
        self.assertEqual(float.fromhex(r2), -1.5)
        # Directed arithmetic
        a, b = 1.0 + math.ldexp(1.0, -52), 3.0
        parts = [float.fromhex(x) for x in self._run(exe, "dir_ops", a.hex(), b.hex()).split()]
        fa, fb = Fraction(a), Fraction(b)
        self.assertLessEqual(Fraction(parts[0]), fa + fb)
        self.assertGreaterEqual(Fraction(parts[1]), fa + fb)
        self.assertLessEqual(Fraction(parts[2]), fa - fb)
        self.assertGreaterEqual(Fraction(parts[3]), fa - fb)
        self.assertLessEqual(Fraction(parts[4]), fa * fb)
        self.assertGreaterEqual(Fraction(parts[5]), fa * fb)
        self.assertLessEqual(Fraction(parts[6]), fa / fb)
        self.assertGreaterEqual(Fraction(parts[7]), fa / fb)
        # Division by zero returns NAN
        div_parts = [float.fromhex(x) for x in self._run(exe, "dir_ops", (1.0).hex(), (0.0).hex()).split()]
        self.assertTrue(math.isnan(div_parts[6]) and math.isnan(div_parts[7]))
        # neg_log1m_full_lo
        for z in zs:
          got = float.fromhex(self._run(exe, "nlog1m_full", z.hex()))
          exact = -_dec_ln(1.0 - z)
          self.assertLessEqual(_dec_from_float(got), exact)
          if z == 0.25:
            self.assertLess(float(exact - _dec_from_float(got)), 0.000248)
          if z in (0.5, 0.99):
            self.assertLess(float(exact - _dec_from_float(got)), 1e-13)
        for z in bad_zs:
          got = float.fromhex(self._run(exe, "nlog1m_full", repr(z)))
          self.assertTrue(math.isnan(got))

  def test_ws1_iv_consts_cospi_and_i128(self):
    ln2_exact = decimal.Decimal(2).ln()
    # High-precision pi (60 digits)
    pi_exact = decimal.Decimal("3.14159265358979323846264338327950288419716939937510582097494")
    cos_cases = [(0, 1), (1, 6), (1, 4), (1, 3), (1, 2), (2, 3), (3, 4), (1, 1), (-1, 5), (7, 13)]
    for label, exe in self.exes:
      with self.subTest(build=label):
        parts = self._run(exe, "consts").split()
        self.assertEqual(parts[0], "1")
        ln2_lo = _dec_from_hex_ld(parts[1])
        ln2_hi = _dec_from_hex_ld(parts[2])
        pi_lo = _dec_from_hex_ld(parts[3])
        pi_hi = _dec_from_hex_ld(parts[4])
        self.assertLessEqual(ln2_lo, ln2_exact)
        self.assertGreaterEqual(ln2_hi, ln2_exact)
        self.assertLess(ln2_hi - ln2_lo, decimal.Decimal("1e-17"))
        self.assertLessEqual(pi_lo, pi_exact)
        self.assertGreaterEqual(pi_hi, pi_exact)
        self.assertLess(pi_hi - pi_lo, decimal.Decimal("1e-16"))
        for p, q in cos_cases:
          ok_s, lo_s, hi_s = self._run(exe, "cospi", str(p), str(q)).split()
          self.assertEqual(ok_s, "1")
          lo, hi = float.fromhex(lo_s), float.fromhex(hi_s)
          exact = math.cos(math.pi * p / q)
          self.assertLessEqual(lo, exact + 1e-15)
          self.assertGreaterEqual(hi, exact - 1e-15)
          self.assertLess(hi - lo, 1e-14)
        misc = self._run(exe, "iv_misc").split()
        self.assertEqual((misc[0], misc[1]), ("1", "1"))
        i_max = decimal.Decimal((1 << 127) - 1)
        i_min = decimal.Decimal(-(1 << 127))
        self.assertLessEqual(_dec_from_hex_ld(misc[2]), i_max)
        self.assertGreaterEqual(_dec_from_hex_ld(misc[3]), i_max)
        self.assertLessEqual(_dec_from_hex_ld(misc[4]), i_min)
        self.assertGreaterEqual(_dec_from_hex_ld(misc[5]), i_min)
        self.assertEqual((misc[6], misc[7]), ("0", "0"))
        self.assertLessEqual(_dec_from_float(float.fromhex(misc[8])), decimal.Decimal(3).ln())
        self.assertGreaterEqual(_dec_from_float(float.fromhex(misc[9])), decimal.Decimal(3).ln())
        self.assertLessEqual(_dec_from_float(float.fromhex(misc[10])), decimal.Decimal(2).ln())
        self.assertGreaterEqual(_dec_from_float(float.fromhex(misc[11])), decimal.Decimal(4).ln())

  def test_i128_enclosure_edges(self):
    top = 1 << 127
    mags = [0, 1, (1 << 32) - 1, 1 << 32, 1 << 63, (1 << 64) - 1, 1 << 64, (1 << 64) + 1,
            (1 << 65) + 3, (1 << 100) + (1 << 20) + 1, (1 << 126) - 1,
            0x0123456789ABCDEF_FEDCBA9876543211]
    values = sorted({s * m for m in mags for s in (1, -1)} | {top - 1, -top})
    args = []
    for v in values:
      u = v % (1 << 128)
      args += [f"{u >> 64:x}", f"{u & ((1 << 64) - 1):x}"]
    for label, exe in [*self.exes, ("prof", self.prof_exe)]:
      with self.subTest(build=label):
        lines = self._run(exe, "i128", *args).split("\n")
        # The call counter exists only in the A6C_PROF build.
        self.assertEqual(lines[len(values)].strip(), str(len(values)) if label == "prof" else "noprof")
        for v, line in zip(values, lines):
          ok, lo_s, hi_s = line.split()
          self.assertEqual(ok, "1", v)
          lo, hi = _frac_from_hex_ld(lo_s), _frac_from_hex_ld(hi_s)
          self.assertLessEqual(lo, v)
          self.assertGreaterEqual(hi, v)
          if abs(v) < (1 << 64):
            self.assertEqual((lo, hi), (v, v))
          else:
            # One widening: one long double step each side of the nearest value. A step is
            # 2^(bits-64), doubled above when |v| rounds up to the next power of two.
            self.assertLessEqual(hi - lo, 3 << (abs(v).bit_length() - 64))

  def test_i128_random_bit_lengths(self):
    rng = random.Random(1083)
    values = []
    for bits in range(1, 128):
      for _ in range(4):
        m = (1 << (bits - 1)) | rng.getrandbits(bits - 1) if bits > 1 else 1
        values += [m, -m]
    args = []
    for v in values:
      u = v % (1 << 128)
      args += [f"{u >> 64:x}", f"{u & ((1 << 64) - 1):x}"]
    for label, exe in self.exes:
      with self.subTest(build=label):
        lines = self._run(exe, "i128", *args).split("\n")
        for v, line in zip(values, lines):
          ok, lo_s, hi_s = line.split()
          self.assertEqual(ok, "1", v)
          lo, hi = _frac_from_hex_ld(lo_s), _frac_from_hex_ld(hi_s)
          self.assertLessEqual(lo, v)
          self.assertGreaterEqual(hi, v)
          if abs(v) < (1 << 64):
            self.assertEqual((lo, hi), (v, v))

  def test_ws1_newton_hi(self):
    cases = [
        (2, 6, 0, 50, 20),     # small (< 2^52)
        (4, 10, 0, 1200, 400), # small
        (3, 8, 55, 7, 3),      # large (>= 2^52 -> x87 fallback)
        (5, 12, 60, 11, 5),    # large
    ]
    for label, exe in self.exes:
      with self.subTest(build=label):
        for n, t, sh, e_n, e_n1 in cases:
          ok_s, q_s = self._run(exe, "newton", str(n), str(t), str(sh), str(e_n), str(e_n1)).split()
          self.assertEqual(ok_s, "1")
          en = e_n << sh
          en1 = e_n1 << sh
          cn = math.comb(t, n)
          cn1 = math.comb(t, n - 1)
          exact = Fraction(en, cn) * (Fraction(en * cn1, en1 * cn) ** (t - n))
          self.assertGreaterEqual(Fraction(float.fromhex(q_s)), exact)

  def test_ws1_a8_psd_bounds_50_plus(self):
    rng = random.Random(20270102)
    # Build 55 exact rational PSD Toeplitz matrices via positive sums of cosines:
    # nu_d = sum_j c_j * cos(d * theta_j)
    cases = []
    for idx in range(55):
      k = 15 if idx < 5 else rng.randint(0, 15)
      n_atoms = rng.randint(2, 6)
      atoms = [(Fraction(rng.randint(1, 10), 10), rng.uniform(0.0, math.pi)) for _ in range(n_atoms)]
      nu_exact = [sum(float(a) * math.cos(d * th) for a, th in atoms) for d in range(k + 2)]
      # Exact small outward pad around float cosines
      nu_lo = [nu_exact[d] - 1e-12 for d in range(k + 1)]
      nu_hi = [nu_exact[d] + 1e-12 for d in range(k + 1)]
      w = [rng.uniform(-2.0, 2.0) for _ in range(k)] + [1.0]
      cases.append((k, w, nu_lo, nu_hi, nu_exact[k + 1]))

    lines = []
    for k, w, lo, hi, _ in cases:
      lines.append(str(k))
      lines.append(" ".join(repr(x) for x in w))
      lines.append(" ".join(repr(x) for x in lo))
      lines.append(" ".join(repr(x) for x in hi))
    stdin_data = "\n".join(lines) + "\n"

    for label, exe in self.exes:
      with self.subTest(build=label):
        # Invalid/bad inputs + non-PSD DEAD
        self.assertEqual(self._run(exe, "psd_bad"), "0 0 0 2")
        res = subprocess.run([str(exe), "psd_batch"], input=stdin_data,
                             capture_output=True, text=True, check=True)
        out_lines = [ln.strip() for ln in res.stdout.strip().splitlines() if ln.strip()]
        self.assertEqual(len(out_lines), len(cases))
        for (k, _w, _lo, _hi, nu_next), out in zip(cases, out_lines):
          st_s, olo_s, ohi_s = out.split()
          self.assertEqual(st_s, "1")
          olo, ohi = float.fromhex(olo_s), float.fromhex(ohi_s)
          self.assertLessEqual(olo, nu_next + 1e-10)
          self.assertGreaterEqual(ohi, nu_next - 1e-10)

  def test_ws1_a8_boundary_and_shift_mutants(self):
    exact_g10 = Fraction(1, 1 << 66)
    for label, exe in self.exes:
      with self.subTest(build=label):
        # ASTRA precision boundary: m=9, L=64, H=2^60+1, c=1 -> g_10 = 2^-66
        parts = self._run(exe, "a8_boundary").split()
        self.assertEqual(parts[0], "1")
        glo, ghi = _frac_from_hex_ld(parts[1]), _frac_from_hex_ld(parts[2])
        self.assertGreater(glo, 0)
        self.assertLessEqual(glo, exact_g10)
        self.assertGreaterEqual(ghi, exact_g10)
        # Mutant: narrowing B_iv to binary64 before - c collapses g_10 to 0.
        self.assertEqual(parts[3], "1")
        bad_hi = _frac_from_hex_ld(parts[5])
        self.assertLess(bad_hi, exact_g10)

        # ASTRA m=1, L=10, B=-80, w_-=1/2, w_+=0, nu_1=0 -> c=-76 inside [c_lo, c_hi]
        sh = self._run(exe, "a8_shift").split()
        self.assertEqual(sh[0], "1")
        clo, chi = int(sh[1]), int(sh[2])
        self.assertLessEqual(clo, -76)
        self.assertGreaterEqual(chi, -76)
        # Mutant: dropping w_off loses c=-76
        clo_bad, chi_bad = int(sh[4]), int(sh[5])
        self.assertFalse(clo_bad <= -76 <= chi_bad)
        # Exact child: G_2 = -400 (so g_2 = -0.4), mu_1 = -0.5, nu_1 = 0.0
        self.assertEqual(sh[6], "1")
        self.assertEqual(int(sh[7]), -400)
        self.assertLessEqual(float.fromhex(sh[8]), 0.0)
        self.assertGreaterEqual(float.fromhex(sh[9]), 0.0)
        # Interval child: g_2 encloses -0.4 (distinct from mu_1 = -0.5)
        self.assertEqual(sh[10], "1")
        g2_lo, g2_hi = _dec_from_hex_ld(sh[11]), _dec_from_hex_ld(sh[12])
        self.assertLessEqual(g2_lo, decimal.Decimal("-0.4"))
        self.assertGreaterEqual(g2_hi, decimal.Decimal("-0.4"))
        self.assertLessEqual(float.fromhex(sh[13]), 0.0)
        self.assertGreaterEqual(float.fromhex(sh[14]), 0.0)

  def test_ws0_tfast_eval(self):
    # Exact Toeplitz quadratic form helper
    def exact_q(w, c):
      j = len(w) - 1
      return sum(w[a] * w[b] * c[abs(a - b)] for a in range(j + 1) for b in range(j + 1))

    for label, exe in self.exes:
      with self.subTest(build=label):
        # Positive case: j=2, w=[0.5, -1.0, 1.0], c=[4.0, 1.0, 0.25]
        w = [0.5, -1.0, 1.0]
        c = [4.0, 1.0, 0.25]
        st_s, q_s, b_s = self._run(
            exe, "ws0_tfast", "2", *[repr(x) for x in w], *[repr(x) for x in c]).split()
        self.assertEqual(st_s, "1")  # A6_CERT_ALIVE
        ex = exact_q([Fraction(x) for x in w], [Fraction(x) for x in c])
        self.assertGreaterEqual(_frac_from_hex_ld(q_s), ex)
        self.assertGreaterEqual(Fraction(float.fromhex(b_s)), ex)

        # Clearly negative case -> A6_CERT_DEAD (2)
        st_d, q_d, b_d = self._run(
            exe, "ws0_tfast", "1", "-1.0", "1.0", "1.0", "2.0").split()
        self.assertEqual(st_d, "2")
        self.assertLess(_frac_from_hex_ld(q_d), 0)
        self.assertEqual(float.fromhex(b_d), 0.0)

        # Near-zero negative form where q_hat = -2^-63 is swamped by err > 2^-60 -> ALIVE (not DEAD)
        st_nz, q_nz, _ = self._run(
            exe, "ws0_tfast", "1", "-1.0", "1.0", "1.0", repr(1.0 + math.ldexp(1.0, -64))).split()
        self.assertEqual(st_nz, "1")
        self.assertGreater(_frac_from_hex_ld(q_nz), 0)

        # Non-monic guard -> A6_CERT_UND (0)
        st_u, _, _ = self._run(exe, "ws0_tfast", "1", "0.5", "0.9", "1.0", "0.0").split()
        self.assertEqual(st_u, "0")

        # |w[i]| > 2^40 guard -> A6_CERT_UND (0)
        st_big, _, _ = self._run(exe, "ws0_tfast", "1", repr(math.ldexp(1.0, 41)), "1.0", "1.0", "0.0").split()
        self.assertEqual(st_big, "0")

  def test_ws0_tp_eval(self):
    for label, exe in self.exes:
      with self.subTest(build=label):
        # Signed 2*d1*X < 0: d0=100, d1=-1.5, d1_err=0, d2=0.5, X=10 -> D = 100 - 30 + 50 = 120
        ok_s, pen_s, den_s = self._run(
            exe, "ws0_tp", "20.0", "1.0", "0.0", "0.0", "0.0", "0.0",
            "100.0", "-1.5", "0.0", "0.5", "10").split()
        self.assertEqual(ok_s, "1")
        pen, den = float.fromhex(pen_s), float.fromhex(den_s)
        self.assertGreaterEqual(Fraction(den), Fraction(120))
        self.assertLess(den, 179.0)  # strictly tighter than |2*d1*X| which would be 180
        self.assertLessEqual(Fraction(pen), Fraction(30 * 30, 120))
        self.assertGreater(pen, 7.49)

        # Subnormal division: nl_lo = 1.25 * 2^-537, den_hi = 2^-800
        nl = 1.25 * math.ldexp(1.0, -537)
        d0 = math.ldexp(1.0, -800)
        ok_sub, pen_sub_s, den_sub_s = self._run(
            exe, "ws0_tp", nl.hex(), "0.0", "0.0", "0.0", "0.0", "0.0",
            d0.hex(), "0.0", "0.0", "0.0", "0").split()
        self.assertEqual(ok_sub, "1")
        pen_sub = Fraction(float.fromhex(pen_sub_s))
        exact_sub = (Fraction(nl) ** 2) / Fraction(d0)
        self.assertLessEqual(pen_sub, exact_sub)
        self.assertGreater(float(pen_sub), 0.0)

        # |X| = 2^52 accepted, |X| = 2^52 + 1 rejected
        ok_lim, _, _ = self._run(
            exe, "ws0_tp", "1.0", "0.0", "0.0", "0.0", "0.0", "0.0",
            "1.0", "0.0", "0.0", "0.0", str(1 << 52)).split()
        self.assertEqual(ok_lim, "1")
        ok_ov, pen_ov, den_ov = self._run(
            exe, "ws0_tp", "1.0", "0.0", "0.0", "0.0", "0.0", "0.0",
            "1.0", "0.0", "0.0", "0.0", str((1 << 52) + 1)).split()
        self.assertEqual((ok_ov, float.fromhex(pen_ov), float.fromhex(den_ov)), ("0", 0.0, 0.0))

        # Num dominated by error -> fallback (0, 0.0, 0.0)
        ok_z, pen_z, den_z = self._run(
            exe, "ws0_tp", "1.0", "0.0", "0.0", "1.5", "0.0", "0.0",
            "1.0", "0.0", "0.0", "0.0", "0").split()
        self.assertEqual((ok_z, float.fromhex(pen_z), float.fromhex(den_z)), ("0", 0.0, 0.0))

  def test_ws0_gram_lam_bar(self):
    for label, exe in self.exes:
      with self.subTest(build=label):
        # Without dual: max row_Q
        ok_s, used_s, lam_s = self._run(
            exe, "ws0_gram", "2", "0", "0.0", "0.0", "0.0",
            "1.5", "2.25", "0.0", "0.0", "0.0", "0.0").split()
        self.assertEqual((ok_s, used_s), ("1", "0"))
        self.assertEqual(float.fromhex(lam_s), 2.25)

        # With dual and subnormal-adjacent den_hi = 2^-1000 (tests (den_hi/sig_lo)/sig_lo)
        d_tiny = math.ldexp(1.0, -1000)
        ok_d, used_d, lam_d = self._run(
            exe, "ws0_gram", "2", "1", "1.0", "1.0", d_tiny.hex(),
            "2.0", "3.0", "0.0", "0.0", "0.0", "0.0").split()
        self.assertEqual((ok_d, used_d), ("1", "1"))
        self.assertGreaterEqual(float.fromhex(lam_d), 3.0)

        # Dual dropped when den_hi == 0
        ok_drop, used_drop, lam_drop = self._run(
            exe, "ws0_gram", "2", "1", "1.0", "1.0", "0.0",
            "2.0", "3.5", "1.0", "1.0", "0.0", "0.0").split()
        self.assertEqual((ok_drop, used_drop), ("1", "0"))
        self.assertEqual(float.fromhex(lam_drop), 3.5)

        # NaN injection in row_Q MUST return 0 (never dropped by fmax)
        ok_nr, used_nr, lam_nr = self._run(
            exe, "ws0_gram", "2", "0", "0.0", "0.0", "0.0",
            "2.0", "nan", "0.0", "0.0", "0.0", "0.0").split()
        self.assertEqual((ok_nr, used_nr, float.fromhex(lam_nr)), ("0", "0", 0.0))

        # NaN injection in p0_hi with dual active MUST return 0
        ok_np, used_np, lam_np = self._run(
            exe, "ws0_gram", "2", "1", "1.0", "1.0", "4.0",
            "2.0", "3.0", "0.5", "nan", "0.0", "0.0").split()
        self.assertEqual((ok_np, used_np, float.fromhex(lam_np)), ("0", "0", 0.0))

        # Out-of-range u=5 -> return 0
        ok_u5, _, _ = self._run(
            exe, "ws0_gram", "5", "0", "0.0", "0.0", "0.0").split()
        self.assertEqual(ok_u5, "0")

  def test_ws0_ep_pole_epen_lo(self):
    for label, exe in self.exes:
      with self.subTest(build=label):
        # Exact boundary: m=5, f0num=5, p=1, L=5 -> m*f0num == 25 == p*L^2 -> DEAD (2)
        st_eq, e_eq = self._run(exe, "ws0_ep_pole", "0", "5", "5", "1", "5", "10").split()
        self.assertEqual((st_eq, float.fromhex(e_eq)), ("2", 0.0))

        # Just above boundary: m=26, f0num=1, p=1, L=5 -> 26 > 25 -> ALIVE (1)
        st_ab, e_ab = self._run(exe, "ws0_ep_pole", "0", "26", "1", "1", "5", "10").split()
        self.assertEqual(st_ab, "1")
        epen = float.fromhex(e_ab)
        exact = 10.0 * float(-_dec_ln(1.0 - 25.0 / 26.0))
        self.assertGreaterEqual(epen, 0.0)
        self.assertLessEqual(epen, exact)

        # m <= 0 with p > 0 -> DEAD (2)
        st_neg, _ = self._run(exe, "ws0_ep_pole", "0", "0", "5", "1", "5", "10").split()
        self.assertEqual(st_neg, "2")

        # p == 0 -> ALIVE with 0.0
        st_p0, e_p0 = self._run(exe, "ws0_ep_pole", "0", "1", "1", "0", "5", "10").split()
        self.assertEqual((st_p0, float.fromhex(e_p0)), ("1", 0.0))

        # __int128 overflow -> UND (0) with 0.0
        st_ov, e_ov = self._run(exe, "ws0_ep_pole", "100", "1000000", "1000000000", "1", "5", "10").split()
        self.assertEqual((st_ov, float.fromhex(e_ov)), ("0", 0.0))

  def test_ws0_m3_score_hi(self):
    for label, exe in self.exes:
      with self.subTest(build=label):
        # c_cr == 0: K - T1 - l * L1
        sc0 = float.fromhex(self._run(exe, "ws0_m3_score", "10.0", "2.0", "0.5", "4.0", "0", "-1.0", "3.0"))
        self.assertGreaterEqual(Fraction(sc0), Fraction(6))
        self.assertLess(sc0, 6.0 + 1e-14)

        # c_cr > 0: uses cross_lo (K - T1 - l*L1 - c_cr * cross_lo)
        sc_pos = float.fromhex(self._run(exe, "ws0_m3_score", "10.0", "2.0", "0.5", "4.0", "3", "-1.0", "5.0"))
        self.assertGreaterEqual(Fraction(sc_pos), Fraction(6 - 3 * (-1)))
        self.assertLess(sc_pos, 9.0 + 1e-14)

        # c_cr < 0: uses cross_hi (K - T1 - l*L1 + (-c_cr) * cross_hi)
        sc_neg = float.fromhex(self._run(exe, "ws0_m3_score", "10.0", "2.0", "0.5", "4.0", "-3", "-1.0", "5.0"))
        self.assertGreaterEqual(Fraction(sc_neg), Fraction(6 + 3 * 5))
        self.assertLess(sc_neg, 21.0 + 1e-14)

        # Invalid inputs -> NAN
        self.assertTrue(math.isnan(float.fromhex(
            self._run(exe, "ws0_m3_score", "10.0", "2.0", "-0.5", "4.0", "0", "0.0", "0.0"))))
        self.assertTrue(math.isnan(float.fromhex(
            self._run(exe, "ws0_m3_score", "10.0", "2.0", "0.5", "4.0", "1", "5.0", "2.0"))))
        self.assertTrue(math.isnan(float.fromhex(
            self._run(exe, "ws0_m3_score", "nan", "2.0", "0.5", "4.0", "0", "0.0", "0.0"))))


if __name__ == "__main__":
  unittest.main()
