/*
 * a6_cert_arith.h — Certified arithmetic primitives for elbowroom (A.6) and weigh-in (A.8).
 *
 * Step 1 foundation header (off-by-default; not yet wired into enum_q.c rejecting paths).
 * Every helper uses explicit IEEE-754 binary64 / x87 80-bit long double rounding bounds,
 * scoped contraction-off pragmas (no global compiler flag changes), and fail-open /
 * undecided outcomes on any domain, overflow, subnormal-guard, or NaN failure.
 */
#ifndef A6_CERT_ARITH_H
#define A6_CERT_ARITH_H

#include <fenv.h>
#include <float.h>
#include <math.h>
#include <stdint.h>
#include <string.h>

/*
 * Failure conventions (NEVER reject on !(x >= 0) — NaN fails >= and must mean keep/undecided):
 * - double helpers (up_k, dn_k, out_up, out_dn, add/sub/mul/div_{hi,lo}, sqrt_lo, sqrt_hi,
 *   bank_u_hi, dot_err_hi, neg_log1m_lo, neg_log1m_full_lo): return NAN on invalid
 *   domain/arguments; verify isfinite() before comparing.
 * - fmin_checked / fmax_checked: sticky-failure min/max, setting *ok = 0 and returning NAN
 *   if either operand is non-finite.
 * - pen_div_lo: returns NAN on bad domain (negative nl_lo, nonpositive/nonfinite den_hi),
 *   and 0.0 (safe lower bound) when underflow/guard prevents a nonzero lower bound.
 * - a6_iv_* cold-path x87 outward intervals: return a6_iv_bad() (NAN endpoints) on invalid
 *   domain/overflow; verify a6_iv_ok() before consuming.
 * - log_init, init_consts, log_bounds, exp_lo, newton_hi, a8_g1, a8_horner,
 *   a8_exact_child, a8_iv_child: return 1 on success, 0 on failure/overflow.
 * - lat_rem_hi, a8_psd_bounds, a8_c_window: return a6_cert_outcome_t (A6_CERT_UND on any
 *   guard/NaN failure).
 *
 * Scoped pragma note: #pragma GCC optimize("fp-contract=off") prevents FMA fusion by blocking
 * inlining under GCC 15.2.0. Never mark the helpers that do arithmetic always_inline; only the
 * arithmetic-free one-step rounding functions and wrappers (outside that region) are.
 */
/* Guarded certificate outcome (mirrors backbone A.14 pattern). */
typedef enum {
  A6_CERT_UND = 0,
  A6_CERT_ALIVE = 1,
  A6_CERT_DEAD = 2
} a6_cert_outcome_t;

/* Compile-time platform & IEEE-754 contract (x86-64, binary64, 80-bit x87 long double). */
#if defined(__x86_64__) && defined(__GNUC__) && (__GNUC__ >= 13) \
    && (FLT_RADIX == 2) \
    && (defined(FLT_EVAL_METHOD) && (FLT_EVAL_METHOD == 0 || FLT_EVAL_METHOD == 16)) \
    && (DBL_MANT_DIG == 53) && (DBL_MIN_EXP == -1021) && (DBL_MAX_EXP == 1024) \
    && (LDBL_MANT_DIG == 64) && (LDBL_MIN_EXP == -16381) && (LDBL_MAX_EXP == 16384) \
    && !defined(__FAST_MATH__) \
    && !(defined(__FINITE_MATH_ONLY__) && __FINITE_MATH_ONLY__) \
    && !defined(__ASSOCIATIVE_MATH__) \
    && !defined(__RECIPROCAL_MATH__)
#define A6_CERT_FP_OK 1
#else
#define A6_CERT_FP_OK 0
#endif

/* Unit roundoffs and guard floors. */
#define A6_CERT_U53 0x1p-53
#define A6_CERT_U64 0x1p-64L
#define A6_CERT_PHI 0x1p-900
#define A6_CERT_ETA 0x1p-1074
#define A6_CERT_MAX_ARG 0x1p900

/*
 * Independently derived split of ln(2) = LN2_HI + LN2_LO + eps, where LN2_HI has
 * 32 significant bits (so k * LN2_HI is exact for |k| <= 900) and eps ~ +2^-86.3.
 * Proof of the split accuracy rests on the offline high-precision expansion of ln(2);
 * the 2^-62 check in a6_cert_log_init() is a runtime sanity check, not a formal enclosure.
 */
#define A6_CERT_LN2_HI 0x1.62e42fee00000p-1
#define A6_CERT_LN2_LO 0x1.a39ef35793c76p-33
#define A6_CERT_LN2_HI_LD 0x1.62e42fee00000p-1L

/* Runtime FP control word check (MXCSR RC=00, FTZ=0, DAZ=0; x87 RC=00, PC=11). */
static inline int a6_cert_fpenv_ok(void) {
#if defined(__x86_64__) && defined(__GNUC__)
  if (fegetround() != FE_TONEAREST) return 0;
  unsigned int mx = 0;
  unsigned short cw = 0;
  __asm__ __volatile__("stmxcsr %0" : "=m"(mx));
  __asm__ __volatile__("fnstcw %0" : "=m"(cw));
  /* MXCSR: bits 14:13 = RC (00 nearest), bit 15 = FTZ (0), bit 6 = DAZ (0). */
  if ((mx & 0xE040u) != 0u) return 0;
  /* x87 CW: bits 11:10 = RC (00 nearest), bits 9:8 = PC (11 64-bit extended). */
  if ((cw & 0x0F00u) != 0x0300u) return 0;
  return 1;
#else
  return 0;
#endif
}

/*
 * Inline one-step outward rounding. Same result, bit for bit, as nextafter / nextafterl toward
 * +-inf: a normal value whose neighbour is also normal is stepped by incrementing or decrementing
 * its encoding (IEEE binary64; x87 80-bit with explicit integer bit); every other input is passed
 * to libm. These functions and their wrappers do no floating-point arithmetic, so they sit outside
 * the fp-contract=off region below, which is what lets them be inlined.
 * A6C_PROF: a6c_calls_dir / a6c_calls_dirl count every step (a6c_dd_calls / a6c_nextafterl_calls
 * then count only the steps that fell back to libm).
 */
#define A6_STEP_INLINE static inline __attribute__((always_inline))
#ifdef A6C_PROF
static long long a6c_calls_dir, a6c_calls_dirl; /* diagnostic only */
#define A6_COUNT_DIR(c) ((c)++)
#else
#define A6_COUNT_DIR(c) ((void)0)
#endif

typedef union {
  long double v;
  struct { uint64_t m; uint16_t se; } p;
} a6_ld_bits_t;

A6_STEP_INLINE double a6_step_up(double x) {
  uint64_t b;
  memcpy(&b, &x, sizeof b);
  A6_COUNT_DIR(a6c_calls_dir);
  uint64_t mag = b & 0x7fffffffffffffffULL;
  uint64_t e = mag >> 52;
  if (e == 0 || e == 0x7ff) return nextafter(x, INFINITY); /* zero, subnormal, inf, NaN */
  if ((b >> 63) == 0) { /* away from zero */
    if (mag == 0x7fefffffffffffffULL) return nextafter(x, INFINITY); /* DBL_MAX */
    b++;
  } else {
    if (mag == 0x0010000000000000ULL) return nextafter(x, INFINITY); /* result subnormal */
    b--;
  }
  double r;
  memcpy(&r, &b, sizeof r);
  return r;
}

A6_STEP_INLINE long double a6_stepl_up(long double x) {
  a6_ld_bits_t u;
  u.v = x;
  A6_COUNT_DIR(a6c_calls_dirl);
  unsigned int e = u.p.se & 0x7fffu;
  /* zero, subnormal, inf, NaN, and unnormal encodings (integer bit clear) */
  if (e == 0 || e == 0x7fffu || (u.p.m >> 63) == 0) return nextafterl(x, HUGE_VALL);
  if ((u.p.se & 0x8000u) == 0) { /* away from zero */
    if (u.p.m != UINT64_MAX) {
      u.p.m++;
    } else {
      if (e == 0x7ffeu) return nextafterl(x, HUGE_VALL); /* LDBL_MAX */
      u.p.m = 0x8000000000000000ULL;
      u.p.se++;
    }
  } else {
    if (u.p.m != 0x8000000000000000ULL) {
      u.p.m--;
    } else {
      if (e == 1) return nextafterl(x, HUGE_VALL); /* result subnormal */
      u.p.m = UINT64_MAX;
      u.p.se--;
    }
  }
  return u.v;
}

A6_STEP_INLINE double a6_step_dn(double x) {
  uint64_t b;
  memcpy(&b, &x, sizeof b);
  A6_COUNT_DIR(a6c_calls_dir);
  uint64_t mag = b & 0x7fffffffffffffffULL;
  uint64_t e = mag >> 52;
  if (e == 0 || e == 0x7ff) return nextafter(x, -INFINITY); /* zero, subnormal, inf, NaN */
  if ((b >> 63) != 0) { /* away from zero */
    if (mag == 0x7fefffffffffffffULL) return nextafter(x, -INFINITY); /* DBL_MAX */
    b++;
  } else {
    if (mag == 0x0010000000000000ULL) return nextafter(x, -INFINITY); /* result subnormal */
    b--;
  }
  double r;
  memcpy(&r, &b, sizeof r);
  return r;
}

A6_STEP_INLINE long double a6_stepl_dn(long double x) {
  a6_ld_bits_t u;
  u.v = x;
  A6_COUNT_DIR(a6c_calls_dirl);
  unsigned int e = u.p.se & 0x7fffu;
  /* zero, subnormal, inf, NaN, and unnormal encodings (integer bit clear) */
  if (e == 0 || e == 0x7fffu || (u.p.m >> 63) == 0) return nextafterl(x, -HUGE_VALL);
  if ((u.p.se & 0x8000u) != 0) { /* away from zero */
    if (u.p.m != UINT64_MAX) {
      u.p.m++;
    } else {
      if (e == 0x7ffeu) return nextafterl(x, -HUGE_VALL); /* LDBL_MAX */
      u.p.m = 0x8000000000000000ULL;
      u.p.se++;
    }
  } else {
    if (u.p.m != 0x8000000000000000ULL) {
      u.p.m--;
    } else {
      if (e == 1) return nextafterl(x, -HUGE_VALL); /* result subnormal */
      u.p.m = UINT64_MAX;
      u.p.se--;
    }
  }
  return u.v;
}

/* Explicit outward rounding for a single correctly rounded binary64 result. */
A6_STEP_INLINE double a6_cert_out_up(double x) {
  if (!isfinite(x)) return NAN;
  double r = a6_step_up(x);
  return isfinite(r) ? r : NAN;
}

A6_STEP_INLINE double a6_cert_out_dn(double x) {
  if (!isfinite(x)) return NAN;
  double r = a6_step_dn(x);
  return isfinite(r) ? r : NAN;
}

A6_STEP_INLINE long double a6_ld_dn(long double x) {
  if (!isfinite(x)) return NAN;
  long double r = a6_stepl_dn(x);
  return isfinite(r) ? r : NAN;
}

A6_STEP_INLINE long double a6_ld_up(long double x) {
  if (!isfinite(x)) return NAN;
  long double r = a6_stepl_up(x);
  return isfinite(r) ? r : NAN;
}

#pragma GCC push_options
#pragma GCC optimize("fp-contract=off")

/* Runtime volatile probes: ties-to-even and gradual underflow (no FTZ/DAZ).
 * Double-rounding prevention is enforced by the compile-time FLT_EVAL_METHOD check. */
static inline int a6_cert_fe64_ok(void) {
#if !A6_CERT_FP_OK
  return 0;
#else
  if (!a6_cert_fpenv_ok()) return 0;
  volatile double one = 1.0, u = 0x1p-53, h2 = 0x1.8p-53, u1 = 0x1p-52;
  if (!((one + u == one) && (one + h2 > one)
        && ((one + u1) + u == one + 2.0 * u1)
        && (one - 0x1p-54 == one)))
    return 0;

  volatile double s = 0x1p-1022, half = s * 0.5, tiny = 0x1p-1074;
  if (!((half == 0x1p-1023) && (half > 0.0) && (tiny > 0.0)
        && (tiny + tiny == 0x1p-1073) && ((s + tiny) > s)))
    return 0;

  volatile long double lone = 1.0L, lu = 0x1p-64L, ls = 0x1p-16382L, lt = 0x1p-16445L;
  if (!((lone + lu == lone) && (lone + (lu + 0x1p-80L) > lone)
        && (ls * 0.5L > 0.0L) && (lt > 0.0L) && (lt + lt > lt)))
    return 0;

  return 1;
#endif
}

/* Round integer up to an even integer in [4, 256], or return -1 if out of range. */
static inline int a6_cert_even_k(int k) {
  if (k > 256) return -1;
  if (k < 4) k = 4;
  if (k & 1) k++;
  return k;
}

/*
 * Lemma F0 (repaired): upward scaling for even k in [4, 256] and 0 <= A <= 2^900.
 * Even k makes (1 + k*u) exact in binary64, avoiding tie-to-even loss.
 * Guarantees result >= (1 + (k - 3)*u)*A + 2^-901.
 * Returns NAN on invalid input or non-finite intermediate.
 */
static inline double a6_cert_up_k(double A, int k) {
  if (!isfinite(A) || A < 0.0 || A > A6_CERT_MAX_ARG) return NAN;
  if ((k & 1) != 0 || k < 4 || k > 256) return NAN;
  double mult = 1.0 + (double)k * A6_CERT_U53;
  double r = A * mult;
  r = r + A6_CERT_PHI;
  return isfinite(r) ? r : NAN;
}

/*
 * Lemma F0 (repaired): downward scaling for even k in [4, 256] and 0 <= A <= 2^900.
 * Avoids the subnormal trap where fl(2^-1074 * (1 - k*u)) == 2^-1074.
 * Guarantees 0 <= result <= (1 - (k - 1)*u)*A.
 * Returns NAN on invalid input.
 */
static inline double a6_cert_dn_k(double A, int k) {
  if (!isfinite(A) || A < 0.0 || A > A6_CERT_MAX_ARG) return NAN;
  if ((k & 1) != 0 || k < 4 || k > 256) return NAN;
  if (A <= A6_CERT_PHI) return 0.0;
  double mult = 1.0 - (double)k * A6_CERT_U53;
  double r = A * mult;
  return (isfinite(r) && r >= 0.0) ? r : 0.0;
}

/* Outward binary64 square roots (non-strict at 0.0). */
static inline double a6_cert_sqrt_lo(double x) {
  if (!isfinite(x) || x < 0.0) return NAN;
  if (x == 0.0) return 0.0;
  double r = sqrt(x);
  if (!isfinite(r) || r <= 0.0) return 0.0;
  double lo = a6_step_dn(r);
  return lo > 0.0 ? lo : 0.0;
}

static inline double a6_cert_sqrt_hi(double x) {
  if (!isfinite(x) || x < 0.0) return NAN;
  if (x == 0.0) return 0.0;
  double r = sqrt(x);
  if (!isfinite(r)) return NAN;
  double hi = a6_step_up(r);
  return isfinite(hi) ? hi : NAN;
}

/* Sticky-failure min/max: rejects NaN in either operand (fmin/fmax(1, NaN) == 1 trap). */
static inline double a6_cert_fmin_checked(double a, double b, int *ok) {
  if (!isfinite(a) || !isfinite(b)) {
    *ok = 0;
    return NAN;
  }
  return a <= b ? a : b;
}

static inline double a6_cert_fmax_checked(double a, double b, int *ok) {
  if (!isfinite(a) || !isfinite(b)) {
    *ok = 0;
    return NAN;
  }
  return a >= b ? a : b;
}

/* Directed binary64 basic arithmetic (return NAN on invalid domain / b == 0 / overflow). */
static inline double a6_cert_add_hi(double a, double b) {
  if (!isfinite(a) || !isfinite(b)) return NAN;
  return a6_cert_out_up(a + b);
}

static inline double a6_cert_add_lo(double a, double b) {
  if (!isfinite(a) || !isfinite(b)) return NAN;
  return a6_cert_out_dn(a + b);
}

static inline double a6_cert_sub_hi(double a, double b) {
  if (!isfinite(a) || !isfinite(b)) return NAN;
  return a6_cert_out_up(a - b);
}

static inline double a6_cert_sub_lo(double a, double b) {
  if (!isfinite(a) || !isfinite(b)) return NAN;
  return a6_cert_out_dn(a - b);
}

static inline double a6_cert_mul_hi(double a, double b) {
  if (!isfinite(a) || !isfinite(b)) return NAN;
  return a6_cert_out_up(a * b);
}

static inline double a6_cert_mul_lo(double a, double b) {
  if (!isfinite(a) || !isfinite(b)) return NAN;
  return a6_cert_out_dn(a * b);
}

static inline double a6_cert_div_hi(double a, double b) {
  if (!isfinite(a) || !isfinite(b) || b == 0.0) return NAN;
  return a6_cert_out_up(a / b);
}

static inline double a6_cert_div_lo(double a, double b) {
  if (!isfinite(a) || !isfinite(b) || b == 0.0) return NAN;
  return a6_cert_out_dn(a / b);
}

/*
 * Lemma F1a (standalone nonnegative sum & bank upper bound).
 * Given C_hi >= C, T_hat = fl(sum_{j=1..n} w_j * x_j) with nonnegative exact factors
 * and 1 <= n <= 64, returns an upper bound on C - T valid even for tiny C (ASTRA V100:
 * C = 2^-955, T = 0; corrected charge 2.02u S + u e + 2 eta).
 * Uses S = |C_hi| + T_hat and even k >= n + 6.
 */
static inline double a6_cert_bank_u_hi(double C_hi, double T_hat, int n) {
  if (!isfinite(C_hi) || !isfinite(T_hat) || T_hat < 0.0 || n < 1 || n > 64)
    return NAN;
  int k = a6_cert_even_k(n + 6);
  if (k < 0) return NAN;
  double S = fabs(C_hi) + T_hat;
  if (!isfinite(S) || S > A6_CERT_MAX_ARG) return NAN;
  double diff = C_hi - T_hat;
  double pad = a6_cert_up_k((double)k * A6_CERT_U53 * S, 8);
  if (!isfinite(diff) || !isfinite(pad)) return NAN;
  double out = diff + pad;
  return a6_cert_out_up(out);
}

/*
 * Lemma F1b (repaired signed dot product error bound).
 * Computes an upper bound on |sum_i a_hat[i]*b_hat[i] - sum_i a[i]*b[i]| for m <= 64,
 * given |a_hat[i] - a[i]| <= da[i] and |b_hat[i] - b[i]| <= eps_b*|b_hat[i]| + eta0.
 * Fixes both v1 failures (per-sum length inflation, full eta0*(|a_hat|+da) term, and
 * explicit arithmetic rounding term (m+1)*u*M_hi even when all input errors are zero).
 */
static inline double a6_cert_dot_err_hi(
    int m, const double *a_hat, const double *da, const double *b_hat,
    double eps_b, double eta0) {
  if (m < 1 || m > 64 || !isfinite(eps_b) || eps_b < 0.0 || !isfinite(eta0) || eta0 < 0.0)
    return NAN;
  double M_hat = 0.0, P_hat = 0.0, A_hat = 0.0;
  for (int i = 0; i < m; i++) {
    double ai = fabs(a_hat[i]), dai = da[i], bi = fabs(b_hat[i]);
    if (!isfinite(ai) || !isfinite(dai) || dai < 0.0 || !isfinite(bi)) return NAN;
    M_hat += ai * bi;
    P_hat += dai * bi;
    A_hat += ai + dai;
  }
  int km = a6_cert_even_k(m + 4);
  if (km < 0) return NAN;
  double M_hi = a6_cert_up_k(M_hat, km);
  double P_hi = a6_cert_up_k(P_hat, km);
  double A_hi = a6_cert_up_k(A_hat, km);
  if (!isfinite(M_hi) || !isfinite(P_hi) || !isfinite(A_hi)) return NAN;
  double t_p = a6_cert_out_up(a6_cert_out_up(1.0 + eps_b) * P_hi);
  double coef_m = a6_cert_out_up(a6_cert_out_up((double)(m + 2) * A6_CERT_U53) + eps_b);
  double t_m = a6_cert_out_up(coef_m * M_hi);
  double t_e = a6_cert_out_up(eta0 * A_hi);
  double s1 = a6_cert_out_up(t_p + t_m);
  double s2 = a6_cert_out_up(s1 + t_e);
  return isfinite(s2) ? s2 : NAN;
}

/*
 * Cold-path 80-bit x87 outward intervals (one-step outward rounding: see a6_stepl_up/dn above).
 */
typedef struct {
  long double lo, hi;
} a6_iv_t;

static inline a6_iv_t a6_iv_bad(void) {
  a6_iv_t r = {NAN, NAN};
  return r;
}

static inline int a6_iv_ok(a6_iv_t a) {
  return isfinite(a.lo) && isfinite(a.hi) && a.lo <= a.hi;
}

static inline a6_iv_t a6_iv_mk(long double lo, long double hi) {
  if (!isfinite(lo) || !isfinite(hi) || lo > hi) return a6_iv_bad();
  a6_iv_t r = {lo, hi};
  return r;
}

static inline a6_iv_t a6_iv_pt(long double x) {
  if (!isfinite(x)) return a6_iv_bad();
  a6_iv_t r = {x, x};
  return r;
}

static inline a6_iv_t a6_iv_neg(a6_iv_t a) {
  if (!a6_iv_ok(a)) return a6_iv_bad();
  a6_iv_t r = {-a.hi, -a.lo};
  return r;
}

static inline a6_iv_t a6_iv_add(a6_iv_t a, a6_iv_t b) {
  if (!a6_iv_ok(a) || !a6_iv_ok(b)) return a6_iv_bad();
  return a6_iv_mk(a6_ld_dn(a.lo + b.lo), a6_ld_up(a.hi + b.hi));
}

static inline a6_iv_t a6_iv_sub(a6_iv_t a, a6_iv_t b) {
  if (!a6_iv_ok(a) || !a6_iv_ok(b)) return a6_iv_bad();
  return a6_iv_mk(a6_ld_dn(a.lo - b.hi), a6_ld_up(a.hi - b.lo));
}

static inline a6_iv_t a6_iv_mul(a6_iv_t a, a6_iv_t b) {
  if (!a6_iv_ok(a) || !a6_iv_ok(b)) return a6_iv_bad();
  long double p0 = a.lo * b.lo;
  long double p1 = a.lo * b.hi;
  long double p2 = a.hi * b.lo;
  long double p3 = a.hi * b.hi;
  if (!isfinite(p0) || !isfinite(p1) || !isfinite(p2) || !isfinite(p3))
    return a6_iv_bad();
  long double mn = p0;
  if (p1 < mn) mn = p1;
  if (p2 < mn) mn = p2;
  if (p3 < mn) mn = p3;
  long double mx = p0;
  if (p1 > mx) mx = p1;
  if (p2 > mx) mx = p2;
  if (p3 > mx) mx = p3;
  return a6_iv_mk(a6_ld_dn(mn), a6_ld_up(mx));
}

static inline a6_iv_t a6_iv_sqr(a6_iv_t a) {
  if (!a6_iv_ok(a)) return a6_iv_bad();
  long double p0 = a.lo * a.lo;
  long double p1 = a.hi * a.hi;
  if (!isfinite(p0) || !isfinite(p1)) return a6_iv_bad();
  long double mn = (a.lo <= 0.0L && a.hi >= 0.0L) ? 0.0L : (p0 <= p1 ? p0 : p1);
  long double mx = p0 >= p1 ? p0 : p1;
  return a6_iv_mk(mn == 0.0L ? 0.0L : a6_ld_dn(mn), a6_ld_up(mx));
}

static inline a6_iv_t a6_iv_div_pos(a6_iv_t a, a6_iv_t b) {
  if (!a6_iv_ok(a) || !a6_iv_ok(b) || b.lo <= 0.0L) return a6_iv_bad();
  long double q0 = a.lo / b.lo;
  long double q1 = a.lo / b.hi;
  long double q2 = a.hi / b.lo;
  long double q3 = a.hi / b.hi;
  if (!isfinite(q0) || !isfinite(q1) || !isfinite(q2) || !isfinite(q3))
    return a6_iv_bad();
  long double mn = q0;
  if (q1 < mn) mn = q1;
  if (q2 < mn) mn = q2;
  if (q3 < mn) mn = q3;
  long double mx = q0;
  if (q1 > mx) mx = q1;
  if (q2 > mx) mx = q2;
  if (q3 > mx) mx = q3;
  return a6_iv_mk(a6_ld_dn(mn), a6_ld_up(mx));
}

static inline a6_iv_t a6_iv_sqrt(a6_iv_t a) {
  if (!a6_iv_ok(a) || a.lo < 0.0L) return a6_iv_bad();
  long double lo = (a.lo == 0.0L) ? 0.0L : a6_ld_dn(sqrtl(a.lo));
  long double hi = (a.hi == 0.0L) ? 0.0L : a6_ld_up(sqrtl(a.hi));
  if (isfinite(lo) && lo < 0.0L) lo = 0.0L;
  return a6_iv_mk(lo, hi);
}

/*
 * Enclosure of a signed __int128 (INT128_MIN-safe). x87 long double has a 64-bit significand
 * (checked at compile time by A6_CERT_FP_OK), and the x87 precision control that keeps all 64
 * bits in use is checked at run time at start-up (a6_cert_fe64_ok -> a6_cert_fpenv_ok, PC=11).
 * Under both checks a magnitude below 2^64 is an exact point: it is built as hi32 * 2^32 + lo32,
 * where both terms and their sum are exact, with no unsigned-to-long-double conversion of 64 bits.
 * Larger magnitudes are hi * 2^64 + lo: both terms are exact and the sum is widened once.
 * No intermediate interval is multiplied, so an exact zero is never widened to a subnormal.
 */
#ifdef A6C_PROF
static long long a6c_calls_i128 = 0; /* diagnostic only */
#endif
static inline a6_iv_t a6_iv_i128(__int128 v) {
#ifdef A6C_PROF
  a6c_calls_i128++;
#endif
#if !A6_CERT_FP_OK
  (void)v;
  return a6_iv_bad();
#else
  int neg = 0;
  unsigned __int128 u;
  if (v < 0) {
    neg = 1;
    u = (unsigned __int128)(-(v + 1)) + (unsigned __int128)1;
  } else {
    u = (unsigned __int128)v;
  }
  uint64_t hi = (uint64_t)(u >> 64);
  uint64_t lo = (uint64_t)u;
  long double lo_hi32 = (long double)(int64_t)(lo >> 32);
  long double lo_lo32 = (long double)(int64_t)(lo & 0xffffffffu);
  a6_iv_t acc = a6_iv_pt(lo_hi32 * 0x1p32L + lo_lo32);
  if (hi != 0)
    acc = a6_iv_add(a6_iv_pt((long double)hi * 0x1p64L), acc);
  return neg ? a6_iv_neg(acc) : acc;
#endif
}

static inline double a6_iv_to_d_lo(a6_iv_t a) {
  if (!a6_iv_ok(a)) return NAN;
  double d = (double)a.lo;
  if (!isfinite(d)) return NAN;
  return a6_cert_out_dn(d);
}

static inline double a6_iv_to_d_hi(a6_iv_t a) {
  if (!a6_iv_ok(a)) return NAN;
  double d = (double)a.hi;
  if (!isfinite(d)) return NAN;
  return a6_cert_out_up(d);
}

/* Outward atanh(z) for z^2 <= 0.12: 24 terms (summed small-to-large) + geometric tail. */
static inline a6_iv_t a6_iv_atanh_small(a6_iv_t z) {
  if (!a6_iv_ok(z)) return a6_iv_bad();
  a6_iv_t z2 = a6_iv_sqr(z);
  if (!a6_iv_ok(z2) || z2.hi > 0.12L) return a6_iv_bad();
  a6_iv_t terms[24];
  a6_iv_t term = z;
  terms[0] = z;
  for (int k = 1; k < 24; k++) {
    term = a6_iv_mul(term, z2);
    terms[k] = a6_iv_div_pos(term, a6_iv_pt((long double)(2 * k + 1)));
    if (!a6_iv_ok(terms[k])) return a6_iv_bad();
  }
  a6_iv_t sum = terms[23];
  for (int k = 22; k >= 0; k--) {
    sum = a6_iv_add(sum, terms[k]);
    if (!a6_iv_ok(sum)) return a6_iv_bad();
  }
  /* Remainder bound: |sum_{k>=24} z^{2k+1}/(2k+1)| <= |z|^{49} / (49 * (1 - z^2)). */
  long double az_lo = fabsl(z.lo), az_hi = fabsl(z.hi);
  a6_iv_t p_rem = a6_iv_pt(az_lo >= az_hi ? az_lo : az_hi);
  a6_iv_t p_rem2 = a6_iv_sqr(p_rem);
  a6_iv_t p49 = p_rem;
  for (int k = 0; k < 24; k++) p49 = a6_iv_mul(p49, p_rem2);
  a6_iv_t den = a6_iv_mul(a6_iv_pt(49.0L), a6_iv_sub(a6_iv_pt(1.0L), z2));
  a6_iv_t rem = a6_iv_div_pos(p49, den);
  if (!a6_iv_ok(rem)) return a6_iv_bad();
  return a6_iv_add(sum, a6_iv_mk(-rem.hi, rem.hi));
}

static inline a6_iv_t a6_iv_log_pt(a6_iv_t ln2, long double p) {
  if (!a6_iv_ok(ln2) || !isfinite(p) || p <= 0.0L) return a6_iv_bad();
  int e = 0;
  long double m = frexpl(p, &e);
  m *= 2.0L;
  e -= 1;
  if (m > 1.4142135623730950488L) {
    m *= 0.5L;
    e += 1;
  }
  a6_iv_t num = a6_iv_sub(a6_iv_pt(m), a6_iv_pt(1.0L));
  a6_iv_t den = a6_iv_add(a6_iv_pt(m), a6_iv_pt(1.0L));
  a6_iv_t z = a6_iv_div_pos(num, den);
  a6_iv_t log_m = a6_iv_mul(a6_iv_pt(2.0L), a6_iv_atanh_small(z));
  return a6_iv_add(a6_iv_mul(a6_iv_pt((long double)e), ln2), log_m);
}

static inline a6_iv_t a6_iv_log(a6_iv_t ln2, a6_iv_t x) {
  if (!a6_iv_ok(ln2) || !a6_iv_ok(x) || x.lo <= 0.0L) return a6_iv_bad();
  a6_iv_t lo = a6_iv_log_pt(ln2, x.lo);
  a6_iv_t hi = a6_iv_log_pt(ln2, x.hi);
  if (!a6_iv_ok(lo) || !a6_iv_ok(hi)) return a6_iv_bad();
  return a6_iv_mk(lo.lo, hi.hi);
}

/* Alternating series atan(1/q) for integer q >= 1: 30 terms + positive k=30 remainder. */
static inline a6_iv_t a6_iv_atan_inv(int q) {
  if (q < 1) return a6_iv_bad();
  a6_iv_t inv_q = a6_iv_div_pos(a6_iv_pt(1.0L), a6_iv_pt((long double)q));
  a6_iv_t inv_q2 = a6_iv_sqr(inv_q);
  a6_iv_t term = inv_q;
  a6_iv_t sum = a6_iv_pt(0.0L);
  for (int k = 0; k < 30; k++) {
    a6_iv_t tk = a6_iv_div_pos(term, a6_iv_pt((long double)(2 * k + 1)));
    sum = (k & 1) ? a6_iv_sub(sum, tk) : a6_iv_add(sum, tk);
    term = a6_iv_mul(term, inv_q2);
    if (!a6_iv_ok(sum) || !a6_iv_ok(term)) return a6_iv_bad();
  }
  a6_iv_t rem = a6_iv_div_pos(term, a6_iv_pt(61.0L));
  if (!a6_iv_ok(rem)) return a6_iv_bad();
  return a6_iv_add(sum, a6_iv_mk(0.0L, rem.hi));
}

static inline a6_iv_t a6_iv_cos_small_pt(long double t) {
  a6_iv_t t2 = a6_iv_sqr(a6_iv_pt(t));
  a6_iv_t term = a6_iv_pt(1.0L);
  a6_iv_t sum = a6_iv_pt(1.0L);
  for (int k = 1; k < 14; k++) {
    long double den = (long double)(2 * k - 1) * (long double)(2 * k);
    term = a6_iv_div_pos(a6_iv_mul(term, t2), a6_iv_pt(den));
    sum = (k & 1) ? a6_iv_sub(sum, term) : a6_iv_add(sum, term);
    if (!a6_iv_ok(sum)) return a6_iv_bad();
  }
  /* Next term is k=14 (+t^28 / 28!). */
  a6_iv_t rem = a6_iv_div_pos(a6_iv_mul(term, t2), a6_iv_pt(27.0L * 28.0L));
  if (!a6_iv_ok(rem)) return a6_iv_bad();
  return a6_iv_add(sum, a6_iv_mk(0.0L, rem.hi));
}

static inline a6_iv_t a6_iv_sin_small_pt(long double t) {
  a6_iv_t tv = a6_iv_pt(t);
  a6_iv_t t2 = a6_iv_sqr(tv);
  a6_iv_t term = tv;
  a6_iv_t sum = tv;
  for (int k = 1; k < 14; k++) {
    long double den = (long double)(2 * k) * (long double)(2 * k + 1);
    term = a6_iv_div_pos(a6_iv_mul(term, t2), a6_iv_pt(den));
    sum = (k & 1) ? a6_iv_sub(sum, term) : a6_iv_add(sum, term);
    if (!a6_iv_ok(sum)) return a6_iv_bad();
  }
  /* Next term is k=14 (+t^29 / 29!). */
  a6_iv_t rem = a6_iv_div_pos(a6_iv_mul(term, t2), a6_iv_pt(28.0L * 29.0L));
  if (!a6_iv_ok(rem)) return a6_iv_bad();
  return a6_iv_add(sum, a6_iv_mk(0.0L, rem.hi));
}

/* Outward cos(x) for 0 <= x <= 0.8 (monotonically decreasing). */
static inline a6_iv_t a6_iv_cos_small(a6_iv_t x) {
  if (!a6_iv_ok(x) || x.lo < 0.0L || x.hi > 0.8L) return a6_iv_bad();
  a6_iv_t lo = a6_iv_cos_small_pt(x.hi);
  a6_iv_t hi = a6_iv_cos_small_pt(x.lo);
  if (!a6_iv_ok(lo) || !a6_iv_ok(hi)) return a6_iv_bad();
  return a6_iv_mk(lo.lo, hi.hi);
}

/* Outward sin(x) for 0 <= x <= 0.8 (monotonically increasing). */
static inline a6_iv_t a6_iv_sin_small(a6_iv_t x) {
  if (!a6_iv_ok(x) || x.lo < 0.0L || x.hi > 0.8L) return a6_iv_bad();
  a6_iv_t lo = a6_iv_sin_small_pt(x.lo);
  a6_iv_t hi = a6_iv_sin_small_pt(x.hi);
  if (!a6_iv_ok(lo) || !a6_iv_ok(hi)) return a6_iv_bad();
  return a6_iv_mk(lo.lo, hi.hi);
}

/* Outward cos(pi * p / q) for integer p and q > 0. */
static inline a6_iv_t a6_iv_cospi(a6_iv_t pi, long long p, long long q) {
  if (!a6_iv_ok(pi) || q <= 0) return a6_iv_bad();
  __int128 two_q = (__int128)2 * (__int128)q;
  __int128 r = (__int128)p % two_q;
  if (r < 0) r += two_q;
  if (r > (__int128)q) r = two_q - r;
  int neg = 0;
  if (2 * r > (__int128)q) {
    r = (__int128)q - r;
    neg = 1;
  }
  if (r == 0) return neg ? a6_iv_pt(-1.0L) : a6_iv_pt(1.0L);
  if (2 * r == (__int128)q) return a6_iv_pt(0.0L);
  a6_iv_t val;
  if (4 * r <= (__int128)q) {
    a6_iv_t th = a6_iv_div_pos(a6_iv_mul(pi, a6_iv_i128(r)), a6_iv_i128((__int128)q));
    val = a6_iv_cos_small(th);
  } else {
    a6_iv_t ph = a6_iv_div_pos(a6_iv_mul(pi, a6_iv_i128((__int128)q - 2 * r)),
                               a6_iv_i128(two_q));
    val = a6_iv_sin_small(ph);
  }
  if (!a6_iv_ok(val)) return a6_iv_bad();
  return neg ? a6_iv_neg(val) : val;
}

/* Computes x87 outward enclosures of ln(2) and pi; verifies widths < 1e-17L / 1e-16L. */
static inline int a6_cert_init_consts(a6_iv_t *ln2_out, a6_iv_t *pi_out) {
  if (!ln2_out || !pi_out) return 0;
  a6_iv_t third = a6_iv_div_pos(a6_iv_pt(1.0L), a6_iv_pt(3.0L));
  a6_iv_t ln2 = a6_iv_mul(a6_iv_pt(2.0L), a6_iv_atanh_small(third));
  a6_iv_t a5 = a6_iv_atan_inv(5);
  a6_iv_t a239 = a6_iv_atan_inv(239);
  a6_iv_t pi = a6_iv_sub(a6_iv_mul(a6_iv_pt(16.0L), a5),
                         a6_iv_mul(a6_iv_pt(4.0L), a239));
  if (!a6_iv_ok(ln2) || !(ln2.hi - ln2.lo < 1e-17L)) return 0;
  if (!a6_iv_ok(pi) || !(pi.hi - pi.lo < 1e-16L)) return 0;
  *ln2_out = ln2;
  *pi_out = pi;
  return 1;
}

/*
 * Lemma F2: 128-anchor table for binary64 log_lo / log_up.
 * a6_cert_log_init() checks ln2_d, LN2_HI + LN2_LO, and all 128 anchors against true
 * runtime x87 a6_iv_t outward enclosures (closing Fable finding 3).
 */
typedef struct {
  int ok;
  double ln2_d;
  double loga_d[128];
} a6_cert_logtab_t;

static inline int a6_cert_log_init(a6_cert_logtab_t *tab) {
  if (!tab) return 0;
  memset(tab, 0, sizeof(*tab));
  if (!a6_cert_fe64_ok()) return 0;

  a6_iv_t ln2_iv, pi_iv;
  if (!a6_cert_init_consts(&ln2_iv, &pi_iv)) return 0;

  a6_iv_t split_iv = a6_iv_add(a6_iv_pt((long double)A6_CERT_LN2_HI),
                               a6_iv_pt((long double)A6_CERT_LN2_LO));
  if (!a6_iv_ok(split_iv)) return 0;
  if (!(split_iv.hi - ln2_iv.lo < 0x1p-60L && ln2_iv.hi - split_iv.lo < 0x1p-60L))
    return 0;

  double ln2_d = (double)(0.5L * (ln2_iv.lo + ln2_iv.hi));
  if (!isfinite(ln2_d)) return 0;
  if (!(ln2_iv.hi - (long double)ln2_d <= 2.0L * (long double)A6_CERT_U53
        && (long double)ln2_d - ln2_iv.lo <= 2.0L * (long double)A6_CERT_U53))
    return 0;
  tab->ln2_d = ln2_d;

  for (int j = 0; j < 128; j++) {
    long double a = 1.0L + (long double)j / 128.0L;
    a6_iv_t lj_iv = a6_iv_log_pt(ln2_iv, a);
    if (!a6_iv_ok(lj_iv)) return 0;
    double ld = (double)(0.5L * (lj_iv.lo + lj_iv.hi));
    if (!isfinite(ld)) return 0;
    if (lj_iv.hi - (long double)ld > 2.0L * (long double)A6_CERT_U53
        || (long double)ld - lj_iv.lo > 2.0L * (long double)A6_CERT_U53)
      return 0;
    tab->loga_d[j] = ld;
  }
  tab->ok = 1;
  return 1;
}

static inline int a6_cert_log_bounds(
    const a6_cert_logtab_t *tab, double x, double *lo_out, double *hi_out) {
  if (!tab || !tab->ok || !isfinite(x) || x <= 0.0) return 0;
  int e = 0;
  double m = frexp(x, &e); /* m in [0.5, 1.0) */
  m *= 2.0;                /* normalize to [1.0, 2.0) */
  e -= 1;
  int j = (int)((m - 1.0) * 128.0);
  if (j < 0) j = 0;
  if (j > 127) j = 127;
  double a = 1.0 + (double)j / 128.0; /* exact */
  double z = (m - a) / (m + a);       /* m - a exact; z in [0, 1/256) */
  double z2 = z * z;
  /* 3-term Horner for 1 + z^2/3 + z^4/5 + z^6/7; remainder < 2^-67. */
  double p = 1.0 + z2 * ((1.0 / 3.0) + z2 * ((1.0 / 5.0) + z2 * (1.0 / 7.0)));
  double small = 2.0 * z * p;
  double val = (double)e * tab->ln2_d + tab->loga_d[j] + small;
  double pad = a6_cert_up_k(16.0 * A6_CERT_U53 * (fabs(val) + 1.0), 8);
  if (!isfinite(val) || !isfinite(pad)) return 0;
  double lo = a6_cert_out_dn(val - pad);
  double hi = a6_cert_out_up(val + pad);
  if (!isfinite(lo) || !isfinite(hi) || lo > hi) return 0;
  *lo_out = lo;
  *hi_out = hi;
  return 1;
}

/*
 * Lemma F2: certified lower bound on exp(x_lo) for finite x_lo.
 * Uses pre-cast k guard (|k| <= 900), 32-bit LN2_HI split (sign-sensitive remainder),
 * degree-13 Taylor polynomial, dn_32 shrink, and exact ldexp scaling.
 * Returns 1 on success, 0 on domain/non-finite guard (caller keeps/undecided).
 */
static inline int a6_cert_exp_lo(const a6_cert_logtab_t *tab, double x_lo, double *out) {
  if (!tab || !tab->ok || !isfinite(x_lo)) return 0;
  if (x_lo > 623.0) return 0;
  if (x_lo < -623.0) {
    /* Certified finite lower bound (positive zero). */
    *out = 0.0;
    return 1;
  }
  double kf = floor(x_lo / tab->ln2_d + 0.5);
  if (!isfinite(kf) || fabs(kf) > 900.0) return 0;
  int k = (int)kf;
  /* k * LN2_HI is exact (32-bit LN2_HI, |k| <= 900). */
  double r0 = x_lo - (double)k * A6_CERT_LN2_HI;
  double r_corr = (double)k * A6_CERT_LN2_LO;
  double r_eps = fabs((double)k) * 0x1p-62;
  double r_lo = a6_cert_out_dn(a6_cert_out_dn(r0 - r_corr) - r_eps);
  if (!isfinite(r_lo) || fabs(r_lo) > 0.4) return 0;

  /* Degree-13 Taylor polynomial P_13(r_lo) via Horner. */
  double p = 1.0 / 6227020800.0;
  p = p * r_lo + 1.0 / 479001600.0;
  p = p * r_lo + 1.0 / 39916800.0;
  p = p * r_lo + 1.0 / 3628800.0;
  p = p * r_lo + 1.0 / 362880.0;
  p = p * r_lo + 1.0 / 40320.0;
  p = p * r_lo + 1.0 / 5040.0;
  p = p * r_lo + 1.0 / 720.0;
  p = p * r_lo + 1.0 / 120.0;
  p = p * r_lo + 1.0 / 24.0;
  p = p * r_lo + 1.0 / 6.0;
  p = p * r_lo + 1.0 / 2.0;
  p = p * r_lo + 1.0;
  p = p * r_lo + 1.0;
  if (!isfinite(p) || p <= 0.0) return 0;
  double p_lo = a6_cert_dn_k(p, 32);
  if (!isfinite(p_lo) || p_lo < 0.0) return 0;
  double res = ldexp(p_lo, k);
  if (!isfinite(res) || res < 0.0) return 0;
  *out = res;
  return 1;
}

/*
 * Lemma F2: 4-term convex lower bound on -ln(1 - z_lo) for certified 0 <= z_lo < 1.
 * Gap against -ln(1 - z_lo) at z_lo = 0.25 is ~0.0002471766 < 0.000248 (ASTRA V183).
 */
static inline double a6_cert_neg_log1m_lo(double z_lo) {
  if (!isfinite(z_lo) || z_lo < 0.0 || z_lo >= 1.0) return NAN;
  if (z_lo == 0.0) return 0.0;
  double p = z_lo * (1.0 + z_lo * (0.5 + z_lo * ((1.0 / 3.0) + z_lo * 0.25)));
  return a6_cert_dn_k(p, 16);
}

/*
 * F2.3: convex -ln(1 - z_lo) for 0 <= z_lo < 1.
 * z_lo <= 0.25 -> a6_cert_neg_log1m_lo(z_lo) (V183 gap < 0.000248 at 0.25).
 * 0.25 < z_lo < 1 -> y_hi = sub_hi(1, z_lo), log_bounds(tab, y_hi, &lo, &hi),
 * return (hi < 0) ? -hi : 0. Returns NAN on invalid domain, !tab->ok, or failure.
 */
static inline double a6_cert_neg_log1m_full_lo(const a6_cert_logtab_t *tab, double z_lo) {
  if (!tab || !tab->ok || !isfinite(z_lo) || z_lo < 0.0 || z_lo >= 1.0) return NAN;
  if (z_lo <= 0.25) return a6_cert_neg_log1m_lo(z_lo);
  double y_hi = a6_cert_sub_hi(1.0, z_lo);
  if (!isfinite(y_hi) || y_hi <= 0.0) return NAN;
  double lo = 0.0, hi = 0.0;
  if (!a6_cert_log_bounds(tab, y_hi, &lo, &hi)) return NAN;
  return (hi < 0.0) ? -hi : 0.0;
}

/*
 * E6 (repaired): subnormal-safe lower bound on nl_lo^2 / den_hi.
 * Divides by sqrt_hi(den_hi) BEFORE squaring, fixing the 1.280x overestimate
 * at nl_lo = 1.25 * 2^-537, den_hi = 2^-800 (ASTRA counterexample #3).
 */
static inline double a6_cert_pen_div_lo(double nl_lo, double den_hi) {
  if (!isfinite(nl_lo) || !isfinite(den_hi) || nl_lo < 0.0 || den_hi <= 0.0)
    return NAN;
  if (nl_lo == 0.0) return 0.0;
  double d_sqrt_hi = a6_cert_sqrt_hi(den_hi);
  if (!isfinite(d_sqrt_hi) || d_sqrt_hi <= 0.0) return 0.0;
  double q = nl_lo / d_sqrt_hi;
  if (!isfinite(q) || q <= 0.0 || q > 0x1p450) return 0.0;
  double q_lo = a6_cert_dn_k(q, 4);
  if (!isfinite(q_lo) || q_lo <= 0.0 || q_lo > 0x1p450) return 0.0;
  double sq = q_lo * q_lo;
  return a6_cert_dn_k(sq, 4);
}

/*
 * E7 (repaired): certified upper bound on max(0, lam_bar * M_hi - pen_lo).
 * Uses explicit correctly rounded fma() + outward widening, fixing ASTRA counterexample #4
 * (lam_bar = 1 + 2u, M_hi = pen_lo = 1.25 giving 2u instead of 2.5u).
 * Returns A6_CERT_DEAD if slack is provably negative (lam_bar * M_hi < pen_lo),
 * A6_CERT_ALIVE with *rem_hi >= 0 if nonnegative, or A6_CERT_UND on guard failure.
 */
static inline a6_cert_outcome_t a6_cert_lat_rem_hi(
    double lam_bar, double m_hi, double pen_lo, double *rem_hi) {
  if (!isfinite(lam_bar) || !isfinite(m_hi) || !isfinite(pen_lo)
      || lam_bar < 0.0 || m_hi < 0.0 || pen_lo < 0.0)
    return A6_CERT_UND;
  double diff = fma(lam_bar, m_hi, -pen_lo);
  if (!isfinite(diff)) return A6_CERT_UND;
  if (diff < 0.0) {
    *rem_hi = 0.0;
    return A6_CERT_DEAD;
  }
  double hi = a6_cert_out_up(diff);
  if (!isfinite(hi)) return A6_CERT_UND;
  *rem_hi = hi;
  return A6_CERT_ALIVE;
}

/*
 * M1 (weigh-in A.8, exact scaled-integer twist):
 * G_1 = L^2 * g_1 = a_1 - (trace_k + is_A) * L (exact integer, no factor of 2).
 * Callers must compute a1 without silent int64_t truncation (e.g. in __int128 first).
 * Returns 1 on success, 0 on overflow.
 */
static inline int a6_cert_a8_g1(
    int64_t a1, int64_t trace_k, int is_A, int64_t L, __int128 *g1_out) {
  __int128 tk = (__int128)trace_k + (__int128)(is_A ? 1 : 0);
  __int128 prod = 0, out = 0;
  if (__builtin_mul_overflow(tk, (__int128)L, &prod))
    return 0;
  if (__builtin_sub_overflow((__int128)a1, prod, &out))
    return 0;
  *g1_out = out;
  return 1;
}

/*
 * M1 (weigh-in A.8, exact scaled-integer Horner):
 * H_m = sum_{i=0..m} G_i * D_{m+2-i} * L^{m-i}, so G_{m+1} = H_m - c * L^{m+1}.
 * Uses checked __int128 arithmetic; returns 1 on success, 0 on overflow (caller
 * falls back to the outward-rounded interval recurrence).
 */
static inline int a6_cert_a8_horner(
    int m, const __int128 *G, const __int128 *D, __int128 L, __int128 *H_out) {
  if (m < 0 || m > 32 || L <= 0) return 0;
  __int128 acc = 0;
  for (int i = 0; i <= m; i++) {
    __int128 scaled = 0, term = 0, next = 0;
    if (__builtin_mul_overflow(acc, L, &scaled)) return 0;
    if (__builtin_mul_overflow(G[i], D[m + 2 - i], &term)) return 0;
    if (__builtin_add_overflow(scaled, term, &next)) return 0;
    acc = next;
  }
  *H_out = acc;
  return 1;
}

/*
 * Shared cross-workstream state types (pure typedefs; no globals).
 */
typedef struct {
  int valid;
  uint64_t gen;
  __int128 f0num;
  a6_iv_t F0_iv;
  double F0_lo_d, F0_hi_d;
  double req0_lo_ia_dl[2][2];   /* indexed [ia][dl], downward binary64 */
  __int128 q0_floor, q4_floor, qfA;
  int q_lb_ok[2][2];            /* valid flags for [0][0]=q0, [0][1]=q4, [1][0]=A1, [1][1]=B0 */
  double q0_lb_lo, q4_lb_lo, q_lb_A1_lo, q_lb_B0_lo;
} a6_cert_slice_t;

typedef struct {
  uint64_t cand_gen;
  int have_logD, have_logD_A1, have_logD_B0;
  double logD_hi, logD_hi_A1, logD_hi_B0;
  int hq0, hq4;
  double Q0_hi, Q4_hi;
  uint8_t toep_tried_mask;
} a6_cert_cand_t;

/*
 * Outward upper bound on L*e_t = (en / C(t,n)) * (en*C(t,n-1) / (en1*C(t,n)))^(t-n).
 * Directed binary64 fast path for inputs < 2^52; x87 a6_iv_t fallback otherwise.
 * Returns 1 with finite positive *q_hi_out <= A6_CERT_MAX_ARG, 0 on failure.
 */
static inline int a6_cert_newton_hi(
    int n, int t, __int128 en, __int128 en1, const __int128 *ibinom_t, double *q_hi_out) {
  if (!ibinom_t || !q_hi_out || n < 1 || t <= n || t > 32) return 0;
  if (en <= 0 || en1 <= 0) return 0;
  __int128 c_n = ibinom_t[n];
  __int128 c_n1 = ibinom_t[n - 1];
  if (c_n <= 0 || c_n1 <= 0) return 0;
  const __int128 exact_lim = ((__int128)1 << 52);
  int exp = t - n;

  if (en < exact_lim && en1 < exact_lim && c_n < exact_lim && c_n1 < exact_lim) {
    double d_en = (double)en;
    double d_en1 = (double)en1;
    double d_cn = (double)c_n;
    double d_cn1 = (double)c_n1;
    double q0 = a6_cert_div_hi(d_en, d_cn);
    double num = a6_cert_mul_hi(d_en, d_cn1);
    double den = a6_cert_mul_lo(d_en1, d_cn);
    if (isfinite(q0) && isfinite(num) && isfinite(den) && den > 0.0) {
      double rho_hi = a6_cert_div_hi(num, den);
      if (isfinite(rho_hi) && rho_hi > 0.0) {
        double acc = q0;
        int ok = 1;
        for (int i = 0; i < exp; i++) {
          acc = a6_cert_mul_hi(acc, rho_hi);
          if (!isfinite(acc) || acc <= 0.0 || acc > A6_CERT_MAX_ARG) {
            ok = 0;
            break;
          }
        }
        if (ok && isfinite(acc) && acc > 0.0 && acc <= A6_CERT_MAX_ARG) {
          *q_hi_out = acc;
          return 1;
        }
      }
    }
  }

  a6_iv_t en_iv = a6_iv_i128(en);
  a6_iv_t en1_iv = a6_iv_i128(en1);
  a6_iv_t cn_iv = a6_iv_i128(c_n);
  a6_iv_t cn1_iv = a6_iv_i128(c_n1);
  a6_iv_t q_iv = a6_iv_div_pos(en_iv, cn_iv);
  a6_iv_t num_iv = a6_iv_mul(en_iv, cn1_iv);
  a6_iv_t den_iv = a6_iv_mul(en1_iv, cn_iv);
  if (!a6_iv_ok(den_iv) || den_iv.lo <= 0.0L) return 0;
  a6_iv_t rho_iv = a6_iv_div_pos(num_iv, den_iv);
  if (!a6_iv_ok(q_iv) || !a6_iv_ok(rho_iv)) return 0;
  for (int i = 0; i < exp; i++) {
    q_iv = a6_iv_mul(q_iv, rho_iv);
    if (!a6_iv_ok(q_iv)) return 0;
  }
  double q_hi = a6_iv_to_d_hi(q_iv);
  if (!isfinite(q_hi) || q_hi <= 0.0 || q_hi > A6_CERT_MAX_ARG) return 0;
  *q_hi_out = q_hi;
  return 1;
}

/*
 * Lag-grouped Lemma A8-PSD (k = m-1 in [0, 15], monic w[k] == 1.0, |w[i]| <= 2^40).
 * Uses even_k(k + 6) for alpha and even_k(nd + 5) (nd <= 30, skipping nd == 0) for beta,
 * and checks every interval corner with a6_cert_fmin_checked / a6_cert_fmax_checked (V429-431).
 * Returns A6_CERT_DEAD if q_hi < 0.0 (certified non-PSD), A6_CERT_ALIVE with
 * [*out_nu_lo, *out_nu_hi] in nu-space, or A6_CERT_UND on any guard/NaN failure.
 */
static inline a6_cert_outcome_t a6_cert_a8_psd_bounds(
    int k, const double *w, const double *nu_lo, const double *nu_hi,
    double *out_nu_lo, double *out_nu_hi) {
  if (k < 0 || k > 15 || !w || !nu_lo || !nu_hi || !out_nu_lo || !out_nu_hi)
    return A6_CERT_UND;
  if (w[k] != 1.0) return A6_CERT_UND;
  for (int i = 0; i <= k; i++) {
    if (!isfinite(w[i]) || fabs(w[i]) > 0x1p40) return A6_CERT_UND;
    if (!isfinite(nu_lo[i]) || !isfinite(nu_hi[i]) || nu_lo[i] > nu_hi[i])
      return A6_CERT_UND;
  }

  int ka = a6_cert_even_k(k + 6);
  if (ka < 0) return A6_CERT_UND;

  int ok = 1;
  double q_hi = 0.0;
  for (int d = 0; d <= k; d++) {
    double s = 0.0, sa = 0.0;
    if (d == 0) {
      for (int i = 0; i <= k; i++) {
        double prod = w[i] * w[i];
        s += prod;
        sa += fabs(prod);
      }
    } else {
      for (int i = 0; i <= k - d; i++) {
        double prod = 2.0 * (w[i] * w[i + d]);
        s += prod;
        sa += fabs(prod);
      }
    }
    double err = a6_cert_up_k((double)ka * A6_CERT_U53 * sa, 8);
    double a_lo = a6_cert_sub_lo(s, err);
    double a_hi = a6_cert_add_hi(s, err);
    if (!isfinite(a_lo) || !isfinite(a_hi)) return A6_CERT_UND;

    double c0 = a6_cert_mul_hi(a_lo, nu_lo[d]);
    double c1 = a6_cert_mul_hi(a_lo, nu_hi[d]);
    double c2 = a6_cert_mul_hi(a_hi, nu_lo[d]);
    double c3 = a6_cert_mul_hi(a_hi, nu_hi[d]);
    double term_hi = a6_cert_fmax_checked(a6_cert_fmax_checked(c0, c1, &ok),
                                          a6_cert_fmax_checked(c2, c3, &ok), &ok);
    if (!ok || !isfinite(term_hi)) return A6_CERT_UND;
    q_hi = a6_cert_add_hi(q_hi, term_hi);
    if (!isfinite(q_hi)) return A6_CERT_UND;
  }

  if (q_hi < 0.0) return A6_CERT_DEAD;

  double p_lo = 0.0, p_hi = 0.0;
  for (int d = 0; d <= k; d++) {
    int nd = 0;
    double s = 0.0, sa = 0.0;
    for (int a = 0; a <= k; a++) {
      for (int b = 0; b <= k; b++) {
        int diff = a + 1 - b;
        if (diff < 0) diff = -diff;
        if (diff != d) continue;
        double prod = w[a] * w[k - b];
        s += prod;
        sa += fabs(prod);
        nd++;
      }
    }
    if (nd == 0) continue;
    if (nd > 30) return A6_CERT_UND;
    int kb = a6_cert_even_k(nd + 5);
    if (kb < 0) return A6_CERT_UND;
    double err = a6_cert_up_k((double)kb * A6_CERT_U53 * sa, 8);
    double b_lo = a6_cert_sub_lo(s, err);
    double b_hi = a6_cert_add_hi(s, err);
    if (!isfinite(b_lo) || !isfinite(b_hi)) return A6_CERT_UND;

    double lo0 = a6_cert_mul_lo(b_lo, nu_lo[d]);
    double lo1 = a6_cert_mul_lo(b_lo, nu_hi[d]);
    double lo2 = a6_cert_mul_lo(b_hi, nu_lo[d]);
    double lo3 = a6_cert_mul_lo(b_hi, nu_hi[d]);
    double term_lo = a6_cert_fmin_checked(a6_cert_fmin_checked(lo0, lo1, &ok),
                                          a6_cert_fmin_checked(lo2, lo3, &ok), &ok);

    double hi0 = a6_cert_mul_hi(b_lo, nu_lo[d]);
    double hi1 = a6_cert_mul_hi(b_lo, nu_hi[d]);
    double hi2 = a6_cert_mul_hi(b_hi, nu_lo[d]);
    double hi3 = a6_cert_mul_hi(b_hi, nu_hi[d]);
    double term_hi = a6_cert_fmax_checked(a6_cert_fmax_checked(hi0, hi1, &ok),
                                          a6_cert_fmax_checked(hi2, hi3, &ok), &ok);
    if (!ok || !isfinite(term_lo) || !isfinite(term_hi)) return A6_CERT_UND;
    p_lo = a6_cert_add_lo(p_lo, term_lo);
    p_hi = a6_cert_add_hi(p_hi, term_hi);
    if (!isfinite(p_lo) || !isfinite(p_hi)) return A6_CERT_UND;
  }

  double out_lo = a6_cert_sub_lo(-p_hi, q_hi);
  double out_hi = a6_cert_sub_hi(q_hi, p_lo);
  if (!isfinite(out_lo) || !isfinite(out_hi) || out_lo > out_hi) return A6_CERT_UND;
  *out_nu_lo = out_lo;
  *out_nu_hi = out_hi;
  return A6_CERT_ALIVE;
}

/*
 * Outward integer c-window from x87 B_iv and mu-space [mu_lo, mu_hi] (I = (m==1)?1:0).
 * Guards a6_iv_ok(c_iv) and |c_iv| < 1e14L before ceill/floorl.
 * Returns A6_CERT_DEAD if c_lo > c_hi, A6_CERT_ALIVE if non-empty, A6_CERT_UND on guard.
 */
static inline a6_cert_outcome_t a6_cert_a8_c_window(
    a6_iv_t B_iv, int L, int m, double mu_lo, double mu_hi,
    long long *c_lo_out, long long *c_hi_out) {
  if (!a6_iv_ok(B_iv) || L <= 0 || m < 1 || !c_lo_out || !c_hi_out)
    return A6_CERT_UND;
  if (!isfinite(mu_lo) || !isfinite(mu_hi) || mu_lo > mu_hi)
    return A6_CERT_UND;
  a6_iv_t mu_iv = a6_iv_mk((long double)mu_lo, (long double)mu_hi);
  a6_iv_t shift_iv = a6_iv_add(a6_iv_mul(a6_iv_pt((long double)L), mu_iv),
                               a6_iv_pt((long double)(m == 1 ? 1 : 0)));
  a6_iv_t c_iv = a6_iv_sub(B_iv, shift_iv);
  if (!a6_iv_ok(c_iv) || !(c_iv.lo > -1e14L && c_iv.hi < 1e14L))
    return A6_CERT_UND;
  long long c_lo = (long long)ceill(c_iv.lo);
  long long c_hi = (long long)floorl(c_iv.hi);
  *c_lo_out = c_lo;
  *c_hi_out = c_hi;
  return (c_lo > c_hi) ? A6_CERT_DEAD : A6_CERT_ALIVE;
}

/*
 * Exact scaled-integer M1 child update (keeps g_2 and mu_1 distinct at m == 1).
 * Returns 1 on exact success (populating *G_next_out and outward nu_lo/hi),
 * 0 on __int128 overflow or guard failure (caller switches to a6_cert_a8_iv_child).
 */
static inline int a6_cert_a8_exact_child(
    __int128 H, long long c, __int128 Lpow_mp1, a6_iv_t ipL_mp2, __int128 Lpow_2,
    int m, a6_iv_t w_off_iv, __int128 *G_next_out,
    double *nu_lo_out, double *nu_hi_out) {
  if (!G_next_out || !nu_lo_out || !nu_hi_out || m < 1) return 0;
  if (Lpow_mp1 <= 0 || !a6_iv_ok(ipL_mp2) || ipL_mp2.lo <= 0.0L || !a6_iv_ok(w_off_iv))
    return 0;
  if (m == 1 && Lpow_2 <= 0) return 0;
  __int128 cL = 0, G_next = 0;
  if (__builtin_mul_overflow((__int128)c, Lpow_mp1, &cL)) return 0;
  if (__builtin_sub_overflow(H, cL, &G_next)) return 0;
  __int128 mu_num = G_next;
  if (m == 1 && __builtin_sub_overflow(G_next, Lpow_2, &mu_num)) return 0;
  a6_iv_t mu_iv = a6_iv_div_pos(a6_iv_i128(mu_num), ipL_mp2);
  a6_iv_t nu_iv = a6_iv_sub(mu_iv, w_off_iv);
  double nlo = a6_iv_to_d_lo(nu_iv);
  double nhi = a6_iv_to_d_hi(nu_iv);
  if (!isfinite(nlo) || !isfinite(nhi) || nlo > nhi) return 0;
  *G_next_out = G_next;
  *nu_lo_out = nlo;
  *nu_hi_out = nhi;
  return 1;
}

/*
 * x87 outward-interval M1 child update: keeps B_iv - c and B_iv - (c+I) in x87 through
 * cancellation before /L and w_off subtraction (ASTRA §7 precision boundary).
 * Returns 1 on success, 0 on guard failure (caller keeps node).
 */
static inline int a6_cert_a8_iv_child(
    a6_iv_t B_iv, long long c, int L, int m, a6_iv_t w_off_iv,
    a6_iv_t *g_next_iv, double *nu_lo_out, double *nu_hi_out) {
  if (!g_next_iv || !nu_lo_out || !nu_hi_out || L <= 0 || m < 1) return 0;
  if (!a6_iv_ok(B_iv) || !a6_iv_ok(w_off_iv)) return 0;
  a6_iv_t L_iv = a6_iv_pt((long double)L);
  a6_iv_t g_next = a6_iv_div_pos(a6_iv_sub(B_iv, a6_iv_i128((__int128)c)), L_iv);
  if (!a6_iv_ok(g_next)) return 0;
  __int128 cI = (__int128)c + (__int128)(m == 1 ? 1 : 0);
  a6_iv_t mu_iv = a6_iv_div_pos(a6_iv_sub(B_iv, a6_iv_i128(cI)), L_iv);
  a6_iv_t nu_iv = a6_iv_sub(mu_iv, w_off_iv);
  double nlo = a6_iv_to_d_lo(nu_iv);
  double nhi = a6_iv_to_d_hi(nu_iv);
  if (!isfinite(nlo) || !isfinite(nhi) || nlo > nhi) return 0;
  *g_next_iv = g_next;
  *nu_lo_out = nlo;
  *nu_hi_out = nhi;
  return 1;
}

/*
 * 1. Lemma T-fast: grouped 64-bit long double monic Toeplitz form (1 <= j <= 17).
 * w[j] MUST be 1.0L, |w[i]| <= 2^40, c_hat[d] = i128_ld(S[d]) / ipowL_ld[d] (rel err <= 4v).
 * err = a6_ld_up(a6_ld_up((long double)(2*j + 14) * A6_CERT_U64 * A) + 0x1p-1000L).
 * Returns:
 *   A6_CERT_DEAD  if q_hi < 0.0L (certified infeasible, E1);
 *   A6_CERT_ALIVE if q_hi > 0.0L and upward double cast beta_hi_d is finite & <= A6_CERT_MAX_ARG;
 *   A6_CERT_UND   on any guard, non-finite, A > 2^16000, or q_hi == 0.0L (caller falls back to 448-bit).
 */
static inline a6_cert_outcome_t a6_cert_tfast_eval(
    int j, const long double *w, const long double *c_hat,
    long double *q_hi_ld_out, double *beta_hi_d_out) {
  if (j < 1 || j > 17 || !w || !c_hat || !q_hi_ld_out || !beta_hi_d_out)
    return A6_CERT_UND;
  if (w[j] != 1.0L) return A6_CERT_UND;
  for (int i = 0; i <= j; i++) {
    if (!isfinite(w[i]) || fabsl(w[i]) > 0x1p40L) return A6_CERT_UND;
    if (!isfinite(c_hat[i])) return A6_CERT_UND;
  }

  long double q_hat = 0.0L;
  long double A = 0.0L;
  for (int d = 0; d <= j; d++) {
    long double s = 0.0L;
    long double sa = 0.0L;
    if (d == 0) {
      for (int i = 0; i <= j; i++) {
        long double prod = w[i] * w[i];
        s += prod;
        sa += prod;
      }
    } else {
      for (int i = 0; i <= j - d; i++) {
        long double prod = 2.0L * (w[i] * w[i + d]);
        s += prod;
        sa += fabsl(prod);
      }
    }
    q_hat += s * c_hat[d];
    A += sa * fabsl(c_hat[d]);
  }
  if (!isfinite(q_hat) || !isfinite(A) || A < 0.0L || A > 0x1p16000L)
    return A6_CERT_UND;

  long double err_term = a6_ld_up((long double)(2 * j + 14) * A6_CERT_U64 * A);
  if (!isfinite(err_term)) return A6_CERT_UND;
  long double err = a6_ld_up(err_term + 0x1p-1000L);
  long double q_hi = a6_ld_up(q_hat + err);
  if (!isfinite(err) || !isfinite(q_hi)) return A6_CERT_UND;

  *q_hi_ld_out = q_hi;
  if (q_hi < 0.0L) {
    *beta_hi_d_out = 0.0;
    return A6_CERT_DEAD;
  }
  if (q_hi == 0.0L) {
    *beta_hi_d_out = 0.0;
    return A6_CERT_UND;
  }
  double bd = (double)q_hi;
  if (!isfinite(bd)) return A6_CERT_UND;
  double beta_hi_d = a6_cert_out_up(bd);
  if (!isfinite(beta_hi_d) || beta_hi_d <= 0.0 || beta_hi_d > A6_CERT_MAX_ARG)
    return A6_CERT_UND;
  *beta_hi_d_out = beta_hi_d;
  return A6_CERT_ALIVE;
}

/*
 * 2. E6 O(1) certified quadratic tail penalty (exact X in [-2^52, 2^52]).
 * Uses x2_hi = a6_cert_up_k(x2, 4), poly_err relative to M_num = |n0|+|n1||X|+|n2|X^2,
 * signed 2*d1*X + 2*d1_err*|X| + d2_hi*x2_hi, and subnormal-safe a6_cert_pen_div_lo(nl_lo, den_hi).
 * Returns 1 with *pen_lo_out > 0.0 and *den_hi_out > 0.0 when a positive lower bound holds,
 * else 0 with *pen_lo_out = 0.0, *den_hi_out = 0.0 (safe no-penalty fallback).
 */
static inline int a6_cert_tp_eval(
    double n0, double n1, double n2,
    double e0, double e1, double e2,
    double d0_hi, double d1, double d1_err, double d2_hi,
    long long X, double *pen_lo_out, double *den_hi_out) {
  if (!pen_lo_out || !den_hi_out) return 0;
  *pen_lo_out = 0.0;
  *den_hi_out = 0.0;
  const long long Xlim = (1LL << 52);
  if (X < -Xlim || X > Xlim) return 0;
  if (!isfinite(n0) || !isfinite(n1) || !isfinite(n2)
      || !isfinite(e0) || !isfinite(e1) || !isfinite(e2)
      || !isfinite(d0_hi) || !isfinite(d1) || !isfinite(d1_err) || !isfinite(d2_hi))
    return 0;
  if (e0 < 0.0 || e1 < 0.0 || e2 < 0.0 || d0_hi < 0.0 || d1_err < 0.0 || d2_hi < 0.0)
    return 0;

  double xd = (double)X;
  double ax = fabs(xd);
  double x2 = xd * xd;
  double x2_hi = a6_cert_up_k(x2, 4);
  if (!isfinite(x2) || !isfinite(x2_hi)) return 0;

  double n_hat = n0 + n1 * xd + n2 * x2;
  double m_num = a6_cert_add_hi(
      a6_cert_add_hi(fabs(n0), a6_cert_mul_hi(fabs(n1), ax)),
      a6_cert_mul_hi(fabs(n2), x2_hi));
  double e_coef = a6_cert_add_hi(
      a6_cert_add_hi(e0, a6_cert_mul_hi(e1, ax)),
      a6_cert_mul_hi(e2, x2_hi));
  double rnd_err = a6_cert_up_k(8.0 * A6_CERT_U53 * m_num, 8);
  double poly_err = a6_cert_add_hi(e_coef, rnd_err);
  double nl_lo = a6_cert_sub_lo(fabs(n_hat), poly_err);
  if (!isfinite(n_hat) || !isfinite(nl_lo) || nl_lo <= 0.0) return 0;

  double two_d1 = a6_cert_mul_hi(2.0, d1);
  double two_d1_x = a6_cert_mul_hi(two_d1, xd);
  double d1_u = a6_cert_mul_hi(a6_cert_mul_hi(2.0, d1_err), ax);
  double d2_t = a6_cert_mul_hi(d2_hi, x2_hi);
  double den_hi = a6_cert_add_hi(
      a6_cert_add_hi(d0_hi, a6_cert_add_hi(two_d1_x, d1_u)),
      d2_t);
  if (!isfinite(den_hi) || den_hi <= 0.0) return 0;

  double pen_lo = a6_cert_pen_div_lo(nl_lo, den_hi);
  if (!isfinite(pen_lo) || pen_lo <= 0.0) return 0;

  *pen_lo_out = pen_lo;
  *den_hi_out = den_hi;
  return 1;
}

/*
 * 3. E7 / E9 Gershgorin Gram factor Lam_bar (1 <= u <= 4, optional dual).
 * When have_dual && pen_lo > 0 && den_hi > 0: computes sig_lo = a6_cert_sqrt_lo(den_hi);
 * if !(sig_lo > 0.0), drops dual (*used_dual_out = 0) and uses max_z row_Q[z].
 * Otherwise computes diag_star >= den_hi / sig_lo^2 (safe across subnormal/huge sig_lo),
 * p_z = div_hi(add_hi(p0_hi[z], mul_hi(ax, p1_hi[z])), sig_lo), and reduces EVERY row/star
 * through a6_cert_fmax_checked with sticky ok (ASTRA §6: NaN can never be dropped!).
 * Returns 1 with finite 0 < *lam_bar_out <= 0x1p400, 0 on any guard/NaN failure.
 */
static inline int a6_cert_gram_lam_bar(
    int u, const double *row_Q, const double *p0_hi, const double *p1_hi,
    double ax, int have_dual, double pen_lo, double den_hi,
    int *used_dual_out, double *lam_bar_out) {
  if (!used_dual_out || !lam_bar_out) return 0;
  *used_dual_out = 0;
  *lam_bar_out = 0.0;
  if (u < 1 || u > 4 || !row_Q) return 0;

  int use_dual = 0;
  double sig_lo = 0.0;
  if (have_dual && p0_hi && p1_hi && isfinite(ax) && ax >= 0.0
      && isfinite(pen_lo) && pen_lo > 0.0 && isfinite(den_hi) && den_hi > 0.0) {
    double s = a6_cert_sqrt_lo(den_hi);
    if (isfinite(s) && s > 0.0) {
      sig_lo = s;
      use_dual = 1;
    }
  }

  int ok = 1;
  double lam_bar = 0.0;
  if (use_dual) {
    double t1 = a6_cert_div_hi(den_hi, sig_lo);
    double diag_star = a6_cert_div_hi(t1, sig_lo);
    double star_sum = diag_star;
    for (int z = 0; z < u; z++) {
      double pz = a6_cert_div_hi(
          a6_cert_add_hi(p0_hi[z], a6_cert_mul_hi(ax, p1_hi[z])), sig_lo);
      double row_z = a6_cert_add_hi(row_Q[z], pz);
      lam_bar = a6_cert_fmax_checked(lam_bar, row_z, &ok);
      star_sum = a6_cert_add_hi(star_sum, pz);
    }
    lam_bar = a6_cert_fmax_checked(lam_bar, star_sum, &ok);
  } else {
    for (int z = 0; z < u; z++) {
      lam_bar = a6_cert_fmax_checked(lam_bar, row_Q[z], &ok);
    }
  }

  if (!ok || !isfinite(lam_bar) || lam_bar <= 0.0 || lam_bar > 0x1p400) {
    *used_dual_out = 0;
    *lam_bar_out = 0.0;
    return 0;
  }
  *used_dual_out = use_dual;
  *lam_bar_out = lam_bar;
  return 1;
}

/*
 * 4. E9 exact __int128 pole test (m128 * f0num <= p * L^2 => DEAD) + certified epen_lo >= 0.
 * Computes z_lo = div_lo((double)(p * L^2), a6_iv_to_d_hi(a6_iv_i128(lhs_pole))) and
 * epen_lo = mul_lo((double)N_atoms, a6_cert_neg_log1m_full_lo(tab, z_lo)).
 * Returns A6_CERT_DEAD on exact pole violation or z_lo >= 1.0, A6_CERT_ALIVE with *epen_lo_out >= 0,
 * or A6_CERT_UND on __int128 overflow / guard (caller keeps b0 with safe epen_lo = 0.0).
 */
static inline a6_cert_outcome_t a6_cert_ep_pole_epen_lo(
    const a6_cert_logtab_t *tab, __int128 m128, __int128 f0num, int p, int L_val, int N_atoms,
    double *epen_lo_out) {
  if (!tab || !tab->ok || !epen_lo_out) return A6_CERT_UND;
  *epen_lo_out = 0.0;
  if (p < 0 || L_val <= 0 || N_atoms < 0) return A6_CERT_UND;
  if (p == 0 || N_atoms == 0) return A6_CERT_ALIVE;
  if (f0num <= 0) return A6_CERT_UND;

  __int128 L2 = 0, rhs = 0, lhs_pole = 0;
  if (__builtin_mul_overflow((__int128)L_val, (__int128)L_val, &L2)) return A6_CERT_UND;
  if (__builtin_mul_overflow((__int128)p, L2, &rhs)) return A6_CERT_UND;
  if (m128 <= 0) return A6_CERT_DEAD;
  if (__builtin_mul_overflow(m128, f0num, &lhs_pole)) return A6_CERT_UND;
  if (lhs_pole <= rhs) return A6_CERT_DEAD;

  double num_d = (rhs < ((__int128)1 << 53))
      ? (double)rhs
      : a6_iv_to_d_lo(a6_iv_i128(rhs));
  double den_d = a6_iv_to_d_hi(a6_iv_i128(lhs_pole));
  if (!isfinite(num_d) || num_d <= 0.0 || !isfinite(den_d) || den_d <= 0.0)
    return A6_CERT_UND;

  double z_lo = a6_cert_div_lo(num_d, den_d);
  if (!isfinite(z_lo) || z_lo < 0.0) return A6_CERT_UND;
  if (z_lo >= 1.0) return A6_CERT_DEAD;

  double nlp = a6_cert_neg_log1m_full_lo(tab, z_lo);
  if (!isfinite(nlp) || nlp < 0.0) return A6_CERT_UND;
  double epen_lo = a6_cert_mul_lo((double)N_atoms, nlp);
  if (!isfinite(epen_lo) || epen_lo < 0.0) return A6_CERT_UND;

  *epen_lo_out = epen_lo;
  return A6_CERT_ALIVE;
}

/*
 * 5. M3 outward upper scores for ed_cut_cert (c_cr == 0) and cp_cut_cert (signed c_cr = u - 2*f).
 * Computes K_hi - T1_lo - l * L1_lo (l >= 0) and optionally -(c_cr) * cross_{lo/hi}
 * using cross_lo when c_cr > 0 and cross_hi when c_cr < 0. Returns NAN on any non-finite input.
 */
static inline double a6_cert_m3_score_hi(
    double K_hi, double T1_lo, double l, double L1_lo,
    int c_cr, double cross_lo, double cross_hi) {
  if (!isfinite(K_hi) || !isfinite(T1_lo) || !isfinite(l) || l < 0.0
      || !isfinite(L1_lo) || !isfinite(cross_lo) || !isfinite(cross_hi))
    return NAN;
  if (c_cr != 0 && cross_lo > cross_hi) return NAN;

  double sc = a6_cert_sub_hi(K_hi, T1_lo);
  double l_term = a6_cert_mul_lo(l, L1_lo);
  sc = a6_cert_sub_hi(sc, l_term);
  if (c_cr > 0) {
    double cr_term = a6_cert_mul_lo((double)c_cr, cross_lo);
    sc = a6_cert_sub_hi(sc, cr_term);
  } else if (c_cr < 0) {
    double cr_term = a6_cert_mul_hi((double)(-c_cr), cross_hi);
    sc = a6_cert_add_hi(sc, cr_term);
  }
  return isfinite(sc) ? sc : NAN;
}

#pragma GCC pop_options

#endif /* A6_CERT_ARITH_H */
