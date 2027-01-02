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
 * - double helpers (up_k, dn_k, out_up, out_dn, sqrt_lo, sqrt_hi, bank_u_hi, dot_err_hi,
 *   neg_log1m_lo): return NAN on invalid domain/arguments; verify isfinite() before comparing.
 * - pen_div_lo: returns NAN on bad domain (negative nl_lo, nonpositive/nonfinite den_hi),
 *   and 0.0 (safe lower bound) when underflow/guard prevents a nonzero lower bound.
 * - log_init, log_bounds, exp_lo, a8_g1, a8_horner: return 1 on success, 0 on failure/overflow.
 * - lat_rem_hi: returns a6_cert_outcome_t (A6_CERT_UND on any guard failure).
 *
 * Scoped pragma note: #pragma GCC optimize("fp-contract=off") prevents FMA fusion by blocking
 * inlining under GCC 15.2.0. Never mark these helpers always_inline.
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

/* Explicit outward rounding for a single correctly rounded binary64 result. */
static inline double a6_cert_out_up(double x) {
  if (!isfinite(x)) return NAN;
  double r = nextafter(x, INFINITY);
  return isfinite(r) ? r : NAN;
}

static inline double a6_cert_out_dn(double x) {
  if (!isfinite(x)) return NAN;
  double r = nextafter(x, -INFINITY);
  return isfinite(r) ? r : NAN;
}

/* Outward binary64 square roots (non-strict at 0.0). */
static inline double a6_cert_sqrt_lo(double x) {
  if (!isfinite(x) || x < 0.0) return NAN;
  if (x == 0.0) return 0.0;
  double r = sqrt(x);
  if (!isfinite(r) || r <= 0.0) return 0.0;
  double lo = nextafter(r, -INFINITY);
  return lo > 0.0 ? lo : 0.0;
}

static inline double a6_cert_sqrt_hi(double x) {
  if (!isfinite(x) || x < 0.0) return NAN;
  if (x == 0.0) return 0.0;
  double r = sqrt(x);
  if (!isfinite(r)) return NAN;
  double hi = nextafter(r, INFINITY);
  return isfinite(hi) ? hi : NAN;
}

/* Sticky-failure max: rejects NaN in either operand (fmax(1, NaN) == 1 trap). */
static inline double a6_cert_fmax_checked(double a, double b, int *ok) {
  if (!isfinite(a) || !isfinite(b)) {
    *ok = 0;
    return NAN;
  }
  return a >= b ? a : b;
}

/*
 * Lemma F1a (standalone nonnegative sum & bank upper bound).
 * Given C_hi >= C, T_hat = fl(sum_{j=1..n} w_j * x_j) with nonnegative exact factors
 * and 1 <= n <= 64, returns an upper bound on C - T valid even for tiny C (ASTRA V100:
 * C = 2^-955, T = 0). Uses S = |C_hi| + T_hat and even k >= n + 6.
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
 * Lemma F2: 128-anchor table for binary64 log_lo / log_up.
 * Correctness of ln2_d and loga_d[j] = ln(1 + j/128) (within 0.489u) rests on offline
 * high-precision evaluation; the runtime checks in a6_cert_log_init() are sanity checks
 * against gross constant or environment errors, not independent formal enclosures.
 */
typedef struct {
  int ok;
  double ln2_d;
  double loga_d[128];
} a6_cert_logtab_t;

static inline long double a6_cert_atanh_ld(long double z) {
  long double z2 = z * z, term = z, sum = z;
  for (int k = 1; k < 24; k++) {
    term *= z2;
    sum += term / (long double)(2 * k + 1);
  }
  return sum;
}

static inline int a6_cert_log_init(a6_cert_logtab_t *tab) {
  if (!tab) return 0;
  memset(tab, 0, sizeof(*tab));
  if (!a6_cert_fe64_ok()) return 0;

  /* 23-term x87 atanh(1/3) approximation (worst-case rounding ~2^-60.5; series tail < 2^-79).
   * Runtime comparisons below are sanity checks, NOT formal enclosures of ln(2) or anchors:
   * exact split residual is ~+2^-86.3 and exact anchor error is <= 0.489u (offline proof). */
  long double ln2_ld = 2.0L * a6_cert_atanh_ld(1.0L / 3.0L);
  long double ln2_lo = ln2_ld - 0x1p-60L;
  long double ln2_hi = ln2_ld + 0x1p-60L;

  long double split_ld = (long double)A6_CERT_LN2_HI + (long double)A6_CERT_LN2_LO;
  if (!(fabsl(split_ld - ln2_ld) < 0x1p-60L)) return 0;

  double ln2_d = (double)ln2_ld;
  if (!(fabsl((long double)ln2_d - ln2_lo) <= 2.0L * (long double)A6_CERT_U53
        && fabsl(ln2_hi - (long double)ln2_d) <= 2.0L * (long double)A6_CERT_U53))
    return 0;
  tab->ln2_d = ln2_d;

  for (int j = 0; j < 128; j++) {
    long double a = 1.0L + (long double)j / 128.0L;
    long double z = (a - 1.0L) / (a + 1.0L);
    long double lj = 2.0L * a6_cert_atanh_ld(z);
    double ld = (double)lj;
    if (!isfinite(ld)) return 0;
    if (fabsl((long double)ld - lj) > 2.0L * (long double)A6_CERT_U53) return 0;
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

#pragma GCC pop_options

#endif /* A6_CERT_ARITH_H */
