// Enumerate totally positive Q(y)=L*prod(y-y_j), roots in (0,4), integer coeffs,
// root sum e1 < ceiling.  Derivative chain on monic f=Q/L; e_k in (1/L)Z.
// Usage: enum_q t L ceiling_num ceiling_den [max_nodes]
//        enum_q t L ceiling_num ceiling_den e1lo e1hi e2lo e2hi e3lo e3hi
// Prefix ranges on E_k=L*e_k (k=1,2,3); hi=0 means unbounded.
// Subtasks with disjoint prefix ranges partition the full Q set exactly.
//
// Optional env ENUM_Q_MODE:
//   (unset)/RAW : case-independent exact prunes (y + w=4-y + u=2-y bounds)
//   A0, A1, B0, B1 : add exact in-tree whole_lb (Schur-Hermite + Schur [0,4] disc
//                    + exact n=t disc + F0-coupled Q0/Q4 floors + Q0_max/Q4_max)
//                    plus exact mod-2 Q0/Q4>=2 and even E_t for standalone B0
//   A1B0        : shared A1/B0 qcache mode (prunes only when min(lb_A1, lb_B0) > F0)
// Optional env ENUM_Q_TRACE: negative trace k (default 2; use 1 for trace -1)
//
// v0.4 / v0.5 additions (active in every non-RAW mode; see docs/FABLE_OPTIMIZATION_RESULTS.md):
//   * Toeplitz (Caratheodory) feasibility of the unit-circle power sums c_1..c_n and the
//     Verblunsky product bound on D = disc(f)^2 f(0)^a |f(4)|^b;
//   * energy-LP bound (Cohn-Kumar majorants, bank M = N..3N+2, fractional charges at -1/+1)
//     on log D from c_1..c_n, used both as a per-candidate prune and as an exact interval
//     for E_n before the candidate loop;
//   * leaf-level factored AM-GM with the cyclotomic factors of Q (deg <= 3) split off exactly;
//   * (v0.5) tail penalty: for levels (t+1)/2 < n <= t-2 the power sums c_{n+1..2n-1} are
//     affine in the unknown coefficients, and a certified least-squares bound on their energy
//     tightens the energy-LP bound before any per-candidate work.
//   ENUM_Q_VB=0            disables the Toeplitz + energy-LP prunes (v0.3 tree)
//   ENUM_Q_TAIL=0          disables the v0.5 tail penalty (v0.4 tree)
//   ENUM_Q_LEAF_FACTORED=0 disables the leaf factored test (v0.3 leaf set)
//   ENUM_Q_TZ_EXACT=1      (off by default) a Toeplitz rejection must be confirmed by an exact integer
//                          certificate (tz_exact_infeasible; docs/reviews/elbowroom_A6_tz_exact_design.md); an
//                          unconfirmed one keeps the node. Stderr adds tz_exact_* counters.
// v0.9: certified leaf discriminant (docs/reviews/last-look_A12_leaf_exact_discriminant.md). The leaf test takes
//   log|disc Q| from hv[i]+c in double precision, which loses real polynomials from t = 15. A leaf the double
//   test would reject is now decided again with ld_x >= log|disc Q| from exact integer arithmetic
//   (leaf_ld_certified); no bound means no rejection from the leaf value. Stderr adds leaf_cert_calls,
//   leaf_cert_none, leaf_cert_overturned. Build with -DLEAF_DISC_SELFTEST for a stdin driver of that function.
// Experimental fixed-factor mode (driver: factor_branch2.py), modes A0/A1/B0/B1 only:
//   ENUM_Q_F=3,4,5,7  cyclotomic indices m: Q_rem coprime to every h_m
//   ENUM_Q_S=3,5      subset of F: Q = h_S * Q_rem; argv t, ceiling refer to Q_rem
//   ENUM_Q_QF=0.5     test charge used for the coprimality prunes
//
// Output: one line per Q: integer coefficients L, -L e1, L e2, ... (descending)
// Stderr: nodes by level, solutions, elapsed, prune counters.
// With ENUM_Q_CUBE_PAIR_PROBE=1 (off by default; B1, trace -2, t = 13..17, L >= 4) also cp_probe_* counters:
//   what wider cube-pair tests would cut, counted only (see cpp_prepare).
// With ENUM_Q_CUBE_PAIR_PROBE_A=1 (off by default; A1B0 and A0, trace -2, t = 13..17) also cpa_* counters:
//   what a cube-pair cut in those trees would skip, counted only (see cpa_prepare).
// With ENUM_Q_CUBE_PAIR_A=1 (default ON at ENUM_Q_VERSION = 7 and later; A1B0 only, trace -2, see cpc_allow:
//   t=13 L=4..8, t=14 L=4..7, t=15 L=4..7, t=16 L=4..8) the probe's test is a real cut in the
//   A1B0 tree, and stderr adds cpc_* counters. Explicit ENUM_Q_CUBE_PAIR_A=0 rolls back.
// With ENUM_Q_HEARTBEAT_SEC=N (off by default) also a "HEARTBEAT ..." line about every N seconds while it runs.
// Sampler (off by default; docs/SAMPLER.md): ENUM_Q_SAMPLE_PATHS=N ENUM_Q_SAMPLE_SEED=S
//   ENUM_Q_SHADOW=cube-pair,endpoint-dual. Needs a fixed E1 slice (e1lo==e1hi).
//   Emits one PATH line per Knuth root-to-leaf path instead of solutions.
// Build: gcc -O3 -march=native -o enum_q enum_q.c -lm   (needs __int128 and long double)
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <float.h>
#include <signal.h>
#include <string.h>
#include <time.h>
#include <fenv.h>
#ifdef __AVX2__
#include <immintrin.h>
#endif
/* === A6C_PROF: diagnostic timers for the certified (a6c) path. Build with -DA6C_PROF. ===
 * Without the flag every macro below expands to nothing (A6C_TIME to a no-op statement).
 * a6c_ns_<region> is EXCLUSIVE: time spent in a timed region nested inside it is subtracted, so the
 * regions never double count. Nesting today: lat_leaf inside lat, a8_dfs inside a8_setup, and m3
 * inside m3 (a6c_m3_prepare_slice calls a6c_m3_step); every other region is a leaf.
 * a6c_calls_<region> counts scope entries. Each timer costs two clock reads; part of that cost lands
 * in the parent region, so very small regions (newton, ck_point) are overstated: compare, do not
 * read as absolute. This block and the call counters never change a search decision. */
#ifdef A6C_PROF
#define A6C_PROF_REGIONS(X) X(ck_range) X(tp_prep) X(tp_early) X(ep_cut) X(newton) X(ck_point) \
  X(tp_post) X(lat) X(lat_leaf) X(toep) X(e1) X(a8_setup) X(a8_dfs) X(m3)
#define A6C_PROF_COUNTS(X) X(cands) X(ep_b0_iters) X(tz_pref_builds) X(a8_dfs_nodes) \
  X(dd_calls) X(nextafterl_calls) X(calls_dir) X(calls_dirl)
#define A6C_PROF_DECL_R(r) static long long a6c_ns_##r = 0, a6c_calls_##r = 0;
#define A6C_PROF_DECL_C(c) static long long a6c_##c = 0;
A6C_PROF_REGIONS(A6C_PROF_DECL_R)
A6C_PROF_COUNTS(A6C_PROF_DECL_C)
static long long a6c_prof_child_ns = 0;   /* time of finished timers nested in the open one */
typedef struct { long long t0, outer_child_ns, *ns; } a6c_prof_scope_t;
static inline long long a6c_prof_now(void){
  struct timespec ts;
  clock_gettime(CLOCK_MONOTONIC_RAW, &ts);
  return (long long)ts.tv_sec * 1000000000LL + ts.tv_nsec;
}
static inline a6c_prof_scope_t a6c_prof_begin(long long *ns, long long *calls){
  a6c_prof_scope_t sc = {0, a6c_prof_child_ns, ns};
  (*calls)++;
  a6c_prof_child_ns = 0;
  sc.t0 = a6c_prof_now();
  return sc;
}
static inline void a6c_prof_end(a6c_prof_scope_t *sc){
  long long el = a6c_prof_now() - sc->t0;
  *sc->ns += el - a6c_prof_child_ns;
  a6c_prof_child_ns = sc->outer_child_ns + el;
}
#define A6C_TIME(r) a6c_prof_scope_t a6c_prof_sc_ __attribute__((cleanup(a6c_prof_end), unused)) = \
  a6c_prof_begin(&a6c_ns_##r, &a6c_calls_##r)
#define A6C_COUNT(c) (a6c_##c++)
/* Count libm calls. The directed-rounding steps are inline and counted in a6c_calls_dir (double:
 * out_up/out_dn/sqrt_lo/hi) and a6c_calls_dirl (long double: a6_ld_dn/up); only their fallback
 * cases still reach these. */
#define nextafter(x, y) (a6c_dd_calls++, (nextafter)(x, y))
#define nextafterl(x, y) (a6c_nextafterl_calls++, (nextafterl)(x, y))
static void a6c_prof_print(void){
#define A6C_PROF_PRINT_R(r) fprintf(stderr, " a6c_ns_" #r "=%lld a6c_calls_" #r "=%lld", a6c_ns_##r, a6c_calls_##r);
#define A6C_PROF_PRINT_C(c) fprintf(stderr, " a6c_" #c "=%lld", a6c_##c);
  A6C_PROF_REGIONS(A6C_PROF_PRINT_R)
  A6C_PROF_COUNTS(A6C_PROF_PRINT_C)
  fprintf(stderr, " a6c_lat_leaf_calls=%lld", a6c_calls_lat_leaf);
}
#define A6C_PROF_PRINT() a6c_prof_print()
#else
#define A6C_TIME(r) ((void)0)
#define A6C_COUNT(c) ((void)0)
#define A6C_PROF_PRINT() ((void)0)
#endif
/* Inlined verbatim from a6_cert_arith.h so enum_q.c remains single-file self-contained. */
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


// Build guards (analysis/cube-pair/ERROR_BUDGET_A.md). The bounds here assume IEEE binary64 with
// round-to-nearest and no value-changing optimisation, so a fast-math build is refused outright.
// GCC defines __FAST_MATH__ and __FINITE_MATH_ONLY__ for -ffast-math and -Ofast; newer GCC also
// __ASSOCIATIVE_MATH__ and __RECIPROCAL_MATH__ for -funsafe-math-optimizations (seen on GCC 15.2).
// A compiler that lacks the last two lets that flag through here: the build scripts
// (cluster/enum_q_flags.sh) are then the barrier, and CPC_FP_OK below keeps the A1B0 cut off on any
// compiler older than GCC 13 (the nodes' Ubuntu 24.04 compiler) or not GCC.
#if defined(__FAST_MATH__) || (defined(__FINITE_MATH_ONLY__) && __FINITE_MATH_ONLY__) || \
    defined(__ASSOCIATIVE_MATH__) || defined(__RECIPROCAL_MATH__)
#error "enum_q must not be built with -ffast-math, -Ofast, -funsafe-math-optimizations or similar"
#endif
// The tail penalty (tp_node_prepare: slow gam = 256*2^-63; tp_pen: denominator pad 2.7755575615628914e-17)
// and the long double bound estimates use constants sized for a 64-bit mantissa (x87 80-bit). With
// a binary64 long double (-mlong-double-64, MSVC) the slow penalty can overstate and prune a
// feasible prefix (docs/reviews/elbowroom_A6_astra_review.md, finding 4). No such platform is supported.
#if LDBL_MANT_DIG < 64
#error "enum_q needs a long double with a 64-bit mantissa (x87 80-bit); its tail-penalty constants are not valid for LDBL_MANT_DIG < 64"
#endif
// The cube-pair test macros change what the A1B0 cut prunes or perturb its constants. They are
// for the unit tests only, which also define ENUM_Q_TEST_BUILD; any other build that sets one fails.
#if !defined(ENUM_Q_TEST_BUILD) && (defined(CPA_TEST_CUT) || defined(CPA_KILL_BELOW) || \
    defined(CPC_TEST_ALLOW_T) || defined(CPC_TEST_ALLOW_LMIN) || defined(CPC_TEST_ALLOW_LMAX) || \
    defined(CPC_TEST_STOP_AT) || defined(CPC_TEST_HOOKS) || defined(CK_DUMP_A) || defined(CK_DUMP_A_BUMP) || \
    defined(A6C_TEST_FORCE_M1_IV))
#error "a cube-pair test macro is set: test builds must also define ENUM_Q_TEST_BUILD"
#endif

enum { MODE_RAW=0, MODE_A0=1, MODE_A1=2, MODE_B0=3, MODE_B1=4, MODE_A1B0=5 };
enum { ALIVE_A1=1, ALIVE_B0=2, ALIVE_BOTH=3 };
// Switch names follow the codenames in docs/CODENAMES.md (ENUM_Q_ELBOWROOM_*, ENUM_Q_WEIGHIN_*,
// ENUM_Q_BOOKENDS_*, ENUM_Q_TWINPAIR_ALIVE, ENUM_Q_LASTLOOK_*). Each renamed switch is read under its new
// name, and under its old name only when the new one is unset, so old settings keep working. This file
// prints nothing about old names, so its output stays the same; cluster/ops/job.py warns on them.
static const char *eq_getenv(const char *new_name, const char *old_name){
  const char *v = getenv(new_name);
  return v ? v : getenv(old_name);
}

int t, L, mode=MODE_RAW, trace_k=2;
/* Step 2a (off by default, ENUM_Q_ELBOWROOM_CERT=1): startup gate + observability counters. */
static int a6c_on = 0;
static a6_cert_logtab_t a6c_logtab;
static long long a6c_vb_prep = 0, a6c_tp_prep = 0, a6c_lat_calls = 0;
static long long a6c_a8_calls = 0, a6c_a8_g1_ok = 0, a6c_a8_g1_ovf = 0;
static long long a6c_a8_horner_ok = 0, a6c_a8_horner_ovf = 0, a6c_a8_horner_mismatch = 0;
static long long a6c_lat_rem_alive = 0, a6c_lat_rem_dead = 0, a6c_lat_rem_preneg = 0, a6c_lat_rem_und = 0;
/* Shared Step 3a certified state (populated only when a6c_on == 1). */
static a6_iv_t a6c_ln2, a6c_pi, a6c_logL;
static double a6c_logL_lo_d = 0.0, a6c_logL_hi_d = 0.0;
static a6_iv_t a6c_ipL[64];
static uint64_t a6c_slice_gen = 0, a6c_cand_gen = 0;
static a6_cert_slice_t a6c_slice;
static a6_cert_cand_t a6c_cand;
/* === a6c E10/E4/E5 state === */
typedef struct {
  int ok;
  int M;
  a6_iv_t kap0_iv, v0_iv;
  a6_iv_t kap_iv[64];         /* k=0 unused, k>=M zeroed */
  a6_iv_t const_iv[2][2];     /* [dl][ia] */
  double khi[64];             /* upper bound on -kap_k^{(M)} >= 0, k=0 & k>=M zeroed */
  double chi_dl_ia[2][2];     /* upper bound on const_{dl,ia} */
} a6c_mem_t;
static double a6c_w0_lo_d[64], a6c_w0_hi_d[64];
static int a6c_mem0_is_2t = 0;
static int a6c_T_valid_mask[64];
static int a6c_EW_ok[64];
static uint64_t a6c_prefix_gen[64];
static uint64_t a6c_tp_gen[64];
/* Forward declarations for Step 3b Wave 2 workstream hooks (no-op stubs in WS-0). */
static void a6c_t_invalidate(void);
static void a6c_t_print_stats(void);
static void a6c_l_invalidate(void);
static void a6c_l_print_stats(void);
static void a6c_b_invalidate(void);
static void a6c_b_print_stats(void);
static long long a6c_e4_prunes = 0, a6c_e4_extra_dead = 0, a6c_e4_guard = 0;
static long long a6c_e5_cuts = 0, a6c_e5_guard = 0;
static long long a6c_slice_guard = 0;
int a1b0_alive_on=0;
double cur_qfA=1.0, cur_q_lb_A1=0.0, cur_q_lb_B0=0.0;
long long a1b0_drop_a1=0, a1b0_drop_b0=0, a1b0_par_b0_cuts=0;
long long a1b0_nodes_both=0, a1b0_nodes_a1=0, a1b0_nodes_b0=0;
double ceiling, logL=0.0, herm_const=0.0, schur04_log=1e100, t_log_t=0.0;
int m_pairs=0;
long long nodes[64]={0}, nodes_own[64]={0}, solutions=0, max_nodes=0;
static long long max_sec=0, time_chk=0;
static time_t t_start_run=0;
static int timed_out=0, resuming=0, resume_in_len=0, resume_out_len=0;
static long long resume_in[64], resume_out[64];
// "Save your place and stop now" (SIGUSR2): the same exit as ENUM_Q_MAX_SEC, early.
// Handled only when ENUM_Q_MAX_SEC is set, i.e. when the caller reads RESUME_CURSOR;
// any other caller would take the partial output for a complete one.
static volatile sig_atomic_t stop_asked=0;
static void on_stop_asked(int sig){ (void)sig; stop_asked=1; }
// Progress line (ENUM_Q_HEARTBEAT_SEC > 0). Reads the search's counters, changes nothing in it.
static int hb_on=0;
static double hb_sec=0.0, hb_start=0.0, hb_last=0.0;
static long long hb_chk=0, hb_last_nodes=0;
double binom_[64][64], pow2_[64];
__int128 ibinom_[64][64];
__int128 ipow4_[64], ipow2_[64];
long long E_[64]; // E_k = L*e_k integer, E_[0] = L
__int128 EW_[64]; // EW_k = L*e_k(4-y) exact positive integer, EW_[0] = L
__int128 AU_[64]; // AU_k = L*a_k(u) exact signed integer for u = 2 - y
// Prefix ranges on E_1..E_npre (hi=0 = inf).  argv carries npre (lo,hi) pairs;
// the classic form has npre=3.  E_k >= 1 always, so lo<=1 means "unrestricted below".
long long elo[64], ehi[64];
int npre = 3;
// own_lvl[k] = 1 iff every prefix range below level k (E_{k+1}..E_npre) starts at
// its minimum (lo<=1).  When disjoint specs partition the prefix box, exactly one
// spec containing a level-k node has this property, so summing nodes_own[] over
// the specs reproduces the unsplit run's per-level node counts exactly.
static int own_lvl[64];
double cur_F0=0.0, cur_log_disc_max=0.0;
double cur_q0_floor=1.0, cur_q4_floor=1.0;
double u_mag_[64], u_tail_[64]; // precomputed at n=2
time_t start_time;

// ---- v0.4 conditional bounds on D = disc(f)^2 f(0)^(1+delta) |f(4)|^(1+is_A) ----
// sigma = root-counting measure of A0(z) = z^t Q((z+1)^2/z) on the unit circle
// (N = 2t unit atoms, conjugation-symmetric).  c_k = sum_j z_j^k = S_k / L^k with
// S_k an exact integer (Newton identities on the integer palindromic A0), and
// c_1..c_n are functions of E_1..E_n only.  With Delta_z = prod_{i<j}|z_i-z_j|^2:
//   Delta_z = disc(f)^2 f(0) |f(4)|,  f(0) = prod_j |1+z_j|,  |f(4)| = prod_j |1-z_j|,
//   D = Delta_z f(0)^delta |f(4)|^is_A.
//
// (I) Toeplitz / Verblunsky (positive-measure relaxation).  Real Verblunsky
//   coefficients alpha_0..alpha_{n-1} are determined by c_1..c_n, |alpha_j| < 1, and
//   Delta_z = N^N prod_{j<=N-2} (1-alpha_j^2)^{N-1-j},
//   |f(4)| = prod_{j<=N-1} (1-alpha_j),  f(0) = prod_{j<=N-1} (1+(-1)^j alpha_j),  alpha_{N-1} = -1.
//   alpha_j^2 >= 1 for some j < n  =>  no positive measure has these moments (Caratheodory-
//   Toeplitz), i.e. the Hausdorff moment conditions on [0,4] fail: prefix is dead.
//
// (II) Energy LP bound (Cohn-Kumar / Delsarte-Yudin with moment side information).
//   Let K_M(phi) = kappa_0 + sum_{k=1}^{M-1} kappa_k cos(k phi) be the Hermite interpolant of
//   Lg(phi) = log|2 sin(phi/2)| at the nonzero M-th roots of unity (double contact).  Then
//   K_M >= Lg on (0, 2pi) (Hermite remainder: all derivatives of -1/2 log(2-2x) are positive)
//   and kappa_k <= 0 for k >= 1 (verified numerically at start-up).  For point charges
//   q_- at z=-1 and q_+ at z=+1 (q = delta/2, is_A/2) and any n:
//   log D <= kappa_0 (N+q_-+q_+)^2 - (N+q_-^2+q_+^2) K_M(0) - 2 q_- q_+ K_M(pi)
//            + sum_{k=1}^{n} kappa_k (c_k + q_-(-1)^k + q_+)^2 .
//   (unknown k > n terms are <= 0 and dropped).  Every M gives a valid bound; we take the
//   minimum over a bank M = N..3N+2.  M = N, n = 0, q = 0 is Schur's N^N for roots of unity.
int vb_on=1;
#define CKB 128
static a6c_mem_t a6c_mem[CKB];
static double a6c_w_lo_d[64][CKB];
static double a6c_const_hi_dl_ia[2][2][CKB];
static double a6c_T_hat[2][64][CKB];
__int128 AZ_[64], SZ_[64], ipowL_[64];
long double vb_c_[64], vb_phi_[64][64], vb_beta_[64];
long double vb_sD_[64], vb_s0_[64], vb_s4_[64];
// exact-or-correctly-rounded __int128 -> long double without the libgcc call on the fast path
static inline long double i128_ld(__int128 v){
  if(v == (__int128)(long long)v) return (long double)(long long)v;
  int neg = v < 0; unsigned __int128 a = neg ? -(unsigned __int128)v : (unsigned __int128)v;
  long double r = (long double)(unsigned long long)(a>>64)*18446744073709551616.0L + (long double)(unsigned long long)a;
  return neg ? -r : r;
}
static inline double i128_absd(__int128 v){ return (double)fabsl(i128_ld(v)); }
long double az_ld_[64], sz_ld_[64], ipowL_ld_[64];
int vb_ok_[64];   // exact moments c_1..c_n available
int tz_ok_[64];   // Levinson recursion numerically healthy up to level n
double vb_tail_[2][2][64]; // [delta][is_A][n] : sum_{j>=n} max_alpha g_j  (incl. j=2t-1 endpoint term)
double vb_base_=0.0;       // 2t log 2t
long long vb_prunes=0, vb_infeasible=0, ck_prunes=0, ck_range_cut=0;
int astra_on=-1, astra_budget=32, astra_min_n=2;
double astra_min_ratio=0.85;
double cur_q0_lb_term=1.0, cur_q4_lb_term=1.0;
long long astra_calls=0, astra_prunes=0, astra_budget_hits=0;
#define ASTRA_NS 5
static const double astra_s_vals[ASTRA_NS] = {1.08, 1.32, 1.90, 3.30, 7.50};
double astra_base_[ASTRA_NS][64];   // log(R) - E_K(rho)
double astra_coeff_[ASTRA_NS][64];  // (-1)^(r-1) * rho^r / (r * t)
/* === a6c M1 state === */
static int a6c_astra_tab_ok = 0;
static double a6c_astra_base_lo[ASTRA_NS][64];
static double a6c_astra_coeff_lo[ASTRA_NS][64];
static double a6c_astra_coeff_hi[ASTRA_NS][64];
static long long a6c_m1_prunes = 0;
static long long a6c_m1_guard = 0;
static long long a6c_m1_budget_hits = 0;
static long long a6c_m1_iv_fallback = 0;
static long long a6c_m1_psd_calls = 0;
static long long a6c_m1_psd_cuts = 0;
static long long a6c_m1_exact_steps = 0;
int ck_nb=0;                      // bank size
int ck_M_[512];                   // M value per bank member (B5)
int tp_fast=1;                    // ENUM_Q_TP_FAST=0 to disable: double-only tail projection/penalty (default on in v2)
double cur_logQ0=0.0, cur_logQ4=0.0; // per-candidate log(Q0_max)/log(Q4_max), set in rec (S5)
double cur_reqA_[2][2];             // [is_A][delta] logD threshold for 2t*exp(...) > cur_F0*(1+1e-6)
double ck_kap_T_[64][CKB] __attribute__((aligned(64))); // transposed kappa_k^{(M)} for stride-1 SIMD
double ck_kap0_[CKB], ck_v0_[CKB];  // kappa_0^{(M)} and K_M(0) per bank member (read by the cube-pair probe only)
// A "variant" is a vector of fixed point charges q_w >= 0 on the unit circle (closed under
// conjugation).  For N unit atoms z_j and any variant,
//   log Delta_z + sum_w 2 q_w sum_j log|z_j - w|
//     <= kappa_0 (N + sum q)^2 - (N + sum q^2) K_M(0) - sum_{w != w'} q_w q_w' K_M(th_w - th_w')
//        + sum_{k<=n} kappa_k (c_k + sum_w q_w w^k)^2 .
#define VMAX 12
typedef struct { long double th; int mult; double q; } ck_site_t;   // mult 2 = conjugate pair at +-th
ck_site_t ck_sites_[VMAX][40]; int ck_nsites_[VMAX];
int ck_nvar=0;
double ck_offt_[VMAX][64];        // sum_w q_w w^k
double ck_const_[VMAX][CKB] __attribute__((aligned(64)));
double ck_s_[VMAX][64][CKB] __attribute__((aligned(64)));      // running sums per level

// Astra PR #6: Endpoint dual for ordinary trace -2 B1 (M=N bank index 0).
// Default ON (ed_mode=2); set ENUM_Q_ENDPOINT_DUAL=0 to disable or =1 for counters only.
static int ed_mode, ed_ready;
static long long ed_hits[64];
static const double ed_lam[]={0.125,0.25,0.5,1,1.5,2,3,4,6,8,12};
#define ED_COUNT (sizeof(ed_lam)/sizeof(ed_lam[0]))
static double ed_bias[64][ED_COUNT], ed_z[64];

static void ed_init(int N){
  if(N>=64 || trace_k!=2 || mode!=MODE_B1) return;
  const char *flag=eq_getenv("ENUM_Q_BOOKENDS_DUAL", "ENUM_Q_ENDPOINT_DUAL");
  ed_mode = flag ? atoi(flag) : 2;
  if(ed_mode!=1 && ed_mode!=2){ ed_mode=0; return; }
  // Bank index zero has M=N. Z is a quarter of the unused weight.
  ed_z[N-1]=0;
  for(int j=N-1;j>0;j--) ed_z[j-1]=ed_z[j]-0.25*ck_kap_T_[j][0];
}
// MUSE #1: depth-1 Phi_3 (y0=1) multi-site charged CK test for B1 (trace_k==2).
// If |Q(1)| >= 1 is impossible for all tested (lam, mu > 0), then Q(1) = 0 is FORCED
// throughout this E_1 subtree, fixing E_t uniquely at n == t!
// The charges are (1+lam)/2 at -1 and mu/4 at each primitive cube root of unity w.
// prod_j |z_j - w| = |Q(1)|/L, so the two cube-root charges put mu log|Q(1)| - mu log L on
// the left of the energy bound and the test needs + mu log L (it had mu/2 before 2026-12-22).
// Derivation: docs/reviews/bookends_A7_phi3_forced_q1.md.
static int force_q1_zero = 0;
static long long phi3_forced_e1 = 0;
static double ed_p0 = 0.0, ed_v0 = 0.0;
static int phi3_forces_q1_zero(double c1, double f){
  if(!ed_ready || mode!=MODE_B1 || trace_k!=2) return 0;
  const double N=2.0*t, F=f*(1.0+1e-6), w1 = -ck_kap_T_[1][0];
  if(!(F>0) || !isfinite(F) || w1<=0.0) return 0;
  const double base=(2*N+3)*log((double)L)+N*log(F/N);
  static const double mus[]={0.25,0.5,1.0,2.0,4.0,6.0,8.0};
  for(size_t li=0;li<=ED_COUNT;li++){
    const double lam = (li==0) ? 0.0 : ed_lam[li-1];
    const double J = (lam>0.0) ? (lam*log(L*F*lam/(N+lam)) - N*log1p(lam/N)) : 0.0;
    const double a = 1.0 + lam;
    for(size_t mi=0;mi<sizeof(mus)/sizeof(mus[0]);mi++){
      const double b = mus[mi];
      const double T = N + 0.5*a + 0.5*b;
      const double S = 0.25*a*a + 0.125*b*b;
      const double q1 = -0.5*a - 0.25*b;
      const double U1 = ed_p0*T*T - (N+S)*ed_v0 - w1*(c1+q1)*(c1+q1);
      const double val = U1 + base + J + b*log((double)L);
      if(isfinite(val) && val < -1e-5) return 1;
    }
  }
  return 0;
}
static void ed_prepare(double f){
  const double N=2.0*t, F=f*(1.0+1e-6);
  ed_ready=0;
  if(!(F>0) || !isfinite(F)) return;
  const double base=(2*N+3)*log((double)L)+N*log(F/N);
  for(size_t i=0;i<ED_COUNT;i++){
    const double l=ed_lam[i];
    const double cost=base+l*log(L*F*l/(N+l))-N*log1p(l/N);
    for(int n=1;n<t;n++) ed_bias[n][i]=cost+l*(1+l)*ed_z[n];
  }
  ed_ready=1;
}
// Optional trace -2 B1 two-case prefix bound. No central-root assumption.
// ENUM_Q_CUBE_PAIR=2 prunes (default in v2), 1 counts first hits, 0 disables.
static int cp_mode, cp_used, cp_mask[64];
static long long cp_hits[64];
static double cp_cross[64], cp_bias[2][4][64];
static const int cp_grid[2][4][2] = {
  {{10,28},{20,0},{16,16},{4,32}},
  {{12,20},{16,10},{6,24},{24,4}}
};
static const double cp_cos[6]={1,.5,-.5,-1,-.5,.5};
// ENUM_Q_CUBE_PAIR_TRACE=<file> (only read while ENUM_Q_CUBE_PAIR is on): one line per cp_cut
// call for analysis/cube-pair/replay_c.py, which re-decides each call in exact arithmetic.
// Writes to that file only; the search, its output and its decisions are unchanged.
static FILE *cp_trace_f;
static int cp_trace_init;
static void cp_trace_i128(__int128 v){
  char b[48]; int i=47, neg=v<0; unsigned __int128 a=neg?-(unsigned __int128)v:(unsigned __int128)v;
  b[i]=0; do{ b[--i]=(char)('0'+(int)(a%10)); a/=10; }while(a);
  if(neg) b[--i]='-';
  fprintf(cp_trace_f," %s",b+i);
}
static void __attribute__((noinline,cold)) cp_trace(int n, int mask_in, int mask_out,
                                                    double b0, double diff, double cross){
  fprintf(cp_trace_f,"CP %d %d %d %d %d %d %a E",cp_mode,t,L,n,mask_in,mask_out,cur_F0);
  for(int i=0;i<=n;i++) fprintf(cp_trace_f," %lld",E_[i]);
  fprintf(cp_trace_f," A");
  for(int i=0;i<=n;i++) cp_trace_i128(AZ_[i]);
  fprintf(cp_trace_f," V");
  for(int f=0;f<2;f++) for(int i=0;i<4;i++)
    fprintf(cp_trace_f," %a",b0+(1+cp_grid[f][i][0])*diff-(cp_grid[f][i][1]-2*f)*cross+cp_bias[f][i][n]);
  fprintf(cp_trace_f,"\n");
}

static void cp_prepare(double F){
  cp_mode=0;
  if(!ed_ready || !(F>0) || !isfinite(F) || t<13 || t>17 ||
     L<4 || L>7 || mode!=MODE_B1 || trace_k!=2) return;
  const char *opt=getenv("ENUM_Q_CUBE_PAIR");
  int m = (!opt || !opt[0]) ? 2 : atoi(opt);
  if(m!=1 && m!=2) return;
  cp_mode=m;
  cp_used=cp_mode;
  if(!cp_trace_init){
    cp_trace_init=1;
    const char *tr=getenv("ENUM_Q_CUBE_PAIR_TRACE");
    if(tr && *tr && !(cp_trace_f=fopen(tr,"w"))){ perror("ENUM_Q_CUBE_PAIR_TRACE"); exit(2); }
  }
  cp_mask[0]=3;
  cp_cross[0]=0;
  double base=ck_const_[0][0], diff=ck_const_[1][0]-base;
  for(int f=0;f<2;f++)for(int i=0;i<4;i++){
    double l=cp_grid[f][i][0],u=cp_grid[f][i][1],a=(1+l)/2;
    double b=f+u/2, B=b-2*f, N=2*t-2*f, J=N+l+f*u;
    double T=N+a+b, S=a*a+b*b/2;
    double v=ed_p0*T*T-(N+S)*ed_v0-b*b*log(3.)/4+
      (N+2*t+3)*log((double)L)+J*log(F*(1+1e-6)/J)+l*log(L*l);
    if(f && u>0) v+=u*log(L*u*sqrt(3.)/2);
    if(!f) v+=u*log((double)L);
    v-=base+2*a*diff;
    for(int k=1;k<t;k++){
      double w=-ck_kap_T_[k][0], q=a+B*cp_cos[k%6];
      v+=w*(a/2-q*q);
      cp_bias[f][i][k]=v;
    }
  }
}

static inline int cp_cut(int n){
  if(!cp_mode || n>=t) return 0;
  int mask=cp_mask[n-1];
  double m=(n&1)?-(double)vb_c_[n]:(double)vb_c_[n];
  double cross=cp_cross[n]=cp_cross[n-1]-ck_kap_T_[n][0]*m*cp_cos[n%6];
  double b0=ck_const_[0][0]+ck_s_[0][n][0];
  double diff=ck_const_[1][0]+ck_s_[1][n][0]-b0;
  for(int f=0;f<2;f++)if(mask & (1<<f)){
    for(int i=0;i<4;i++){
      double value=b0+(1+cp_grid[f][i][0])*diff-
        (cp_grid[f][i][1]-2*f)*cross+cp_bias[f][i][n];
      if(isfinite(value) && value < -1e-5){mask&=~(1<<f); break;}
    }
  }
  cp_mask[n]=mask;
  if(cp_trace_f) cp_trace(n,cp_mask[n-1],mask,b0,diff,cross);
  if(mask==0 && cp_mask[n-1]!=0) cp_hits[n]++;
  return !mask && cp_mode==2;
}
// ENUM_Q_CUBE_PAIR_PROBE=1 (research switch, off by default): count what wider cube-pair tests
// would cut. It never prunes: the search, its output and every other counter stay the same.
// Scope: B1, trace -2, t = 13..17 like the cut, but every L >= 4. Three nested tiers:
//   0: the shipped 2x4 picks (cp_grid) at bank member 0 (M = 2t), the cut's own test;
//   1: tier 0 plus the 10x10 charge grid cpp_g x cpp_g at M = 2t;
//   2: tier 1 plus all of those picks at the bank member with M nearest 4t (cp_probe_m2).
// Any charges (lambda, mu) >= 0 and any bank member give a valid bound, as in cp_prepare.
// Per tier T, stderr gets the first hits (cp_probe_hits<T>, by depth cp_probe_hits<T>_<n>) and the
// nodes entered below a prefix that tier had killed (cp_probe_shadow<T>, by depth ..._<n>): the
// nodes a cut with that tier, placed where cp_cut is, would not have visited. Where the cut
// itself prunes (L = 4..7) tier 0 repeats it: cp_probe_hits0 = cube_pair_cuts, cp_probe_shadow0 = 0.
#define CPP_NP 104
static int cpp_on, cpp_used, cpp_mem[2], cpp_mask[3][64], cpp_pick[2][CPP_NP][2];
static long long cpp_hits[3][64], cpp_shadow[3][64];
static double cpp_cross[2][64], cpp_bias[2][2][CPP_NP][64];
static const int cpp_g[10]={0,4,8,12,16,20,24,28,32,40};

static void cpp_prepare(double F){
  static int env=-1;
  cpp_on=0;
  if(env<0){
    const char *opt=getenv("ENUM_Q_CUBE_PAIR_PROBE");
    env=(opt && atoi(opt)==1);
    for(int f=0;f<2;f++){
      for(int i=0;i<4;i++){ cpp_pick[f][i][0]=cp_grid[f][i][0]; cpp_pick[f][i][1]=cp_grid[f][i][1]; }
      for(int i=0;i<100;i++){ cpp_pick[f][4+i][0]=cpp_g[i/10]; cpp_pick[f][4+i][1]=cpp_g[i%10]; }
    }
  }
  if(!env || !ed_ready || !(F>0) || !isfinite(F) || t<13 || t>17 ||
     L<4 || mode!=MODE_B1 || trace_k!=2 || ck_nb<1) return;
  cpp_mem[0]=0; cpp_mem[1]=0;
  for(int i=1;i<ck_nb;i++) if(abs(ck_M_[i]-4*t) < abs(ck_M_[cpp_mem[1]]-4*t)) cpp_mem[1]=i;
  for(int j=0;j<2;j++){
    int mm=cpp_mem[j];
    double p0=ck_kap0_[mm], v0=ck_v0_[mm];
    double base=ck_const_[0][mm], diff=ck_const_[1][mm]-base;
    cpp_cross[j][0]=0;
    for(int f=0;f<2;f++)for(int i=0;i<CPP_NP;i++){
      double l=cpp_pick[f][i][0],u=cpp_pick[f][i][1],a=(1+l)/2;
      double b=f+u/2, B=b-2*f, N=2*t-2*f, J=N+l+f*u;
      double T=N+a+b, S=a*a+b*b/2;
      double v=p0*T*T-(N+S)*v0-b*b*log(3.)/4+
        (N+2*t+3)*log((double)L)+J*log(F*(1+1e-6)/J)+(l>0 ? l*log(L*l) : 0.0);   // lambda log lambda -> 0
      if(f && u>0) v+=u*log(L*u*sqrt(3.)/2);
      if(!f) v+=u*log((double)L);
      v-=base+2*a*diff;
      for(int k=1;k<t;k++){
        double w=-ck_kap_T_[k][mm], q=a+B*cp_cos[k%6];
        v+=w*(a/2-q*q);
        cpp_bias[j][f][i][k]=v;
      }
    }
  }
  for(int T=0;T<3;T++) cpp_mask[T][0]=3;
  cpp_on=1; cpp_used=1;
}
// 1 when one of picks lo..hi-1 of member slot j rules factor case f out at depth n (cp_cut's rule).
static inline int cpp_kill(int f, int lo, int hi, int j, int n, double b0, double diff, double cross){
  for(int i=lo;i<hi;i++){
    double value=b0+(1+cpp_pick[f][i][0])*diff-(cpp_pick[f][i][1]-2*f)*cross+cpp_bias[j][f][i][n];
    if(isfinite(value) && value < -1e-5) return 1;
  }
  return 0;
}
// Called where cp_cut is, before it, for the same candidates. Only counts.
static void cpp_step(int n){
  if(n>=t) return;
  double m=(n&1)?-(double)vb_c_[n]:(double)vb_c_[n];
  double b0[2], diff[2], cross[2];
  for(int j=0;j<2;j++){
    int mm=cpp_mem[j];
    cross[j]=cpp_cross[j][n]=cpp_cross[j][n-1]-ck_kap_T_[n][mm]*m*cp_cos[n%6];
    b0[j]=ck_const_[0][mm]+ck_s_[0][n][mm];
    diff[j]=ck_const_[1][mm]+ck_s_[1][n][mm]-b0[j];
  }
  int mk[3]={cpp_mask[0][n-1],cpp_mask[1][n-1],cpp_mask[2][n-1]};   // nested: mk[2] within mk[1] within mk[0]
  for(int f=0;f<2;f++){
    int bit=1<<f;
    if(!(mk[0]&bit)) continue;
    int k0=cpp_kill(f,0,4,0,n,b0[0],diff[0],cross[0]);
    int k1=k0 || ((mk[1]&bit) && cpp_kill(f,4,CPP_NP,0,n,b0[0],diff[0],cross[0]));
    int k2=k1 || ((mk[2]&bit) && cpp_kill(f,0,CPP_NP,1,n,b0[1],diff[1],cross[1]));
    if(k0) mk[0]&=~bit;
    if(k1) mk[1]&=~bit;
    if(k2) mk[2]&=~bit;
  }
  for(int T=0;T<3;T++){
    if(mk[T]==0 && cpp_mask[T][n-1]!=0) cpp_hits[T][n]++;
    cpp_mask[T][n]=mk[T];
  }
}
// A node at depth k was entered: count it for every tier that had killed its prefix.
static inline void cpp_node(int k){
  int i=(k<t)?k:t-1;
  for(int T=0;T<3;T++) if(cpp_mask[T][i]==0) cpp_shadow[T][k]++;
}
// Depth n had no exact moments, so no test: the masks pass down unchanged.
static inline void cpp_carry(int n){
  if(n>=t) return;
  for(int T=0;T<3;T++) cpp_mask[T][n]=cpp_mask[T][n-1];
}
// ENUM_Q_CUBE_PAIR_PROBE_A=1 (research switch, off by default; only the exact value "1"): count
// what a cube-pair cut in the A1B0 and A0 trees would skip. It never prunes: the search, its
// output and every other counter stay the same. Scope: MODE_A1B0 and MODE_A0, ordinary Q (no
// S-mode), trace -2, t = 13..17. Bound: analysis/cube-pair/astra_a/kernel_a.md section 2 (the
// "keep +1" test, no charge at +1), its six bits and the four section-5 charge pairs per bit at
// bank member 0 (M = 2t), as a direct sum of squares:
//   B_j = p T^2 - v (N+S) - I + U log L + J log(L W (1+1e-6) / J) + E - sum_{k<=j} w_k y_k^2,
//   y_k = (-1)^k c_k + eps (-1)^k + a/2 + (mu/2 - f) cos(k pi/3),  w_k = -kappa_k,
// with c_k the Newton sums of G = z^t Q(2+z+1/z) (vb_c_) and W = cur_F0. A bit is cleared when
// one of its pairs scores below -1e-5 (cp_cut's rule); bits pass down the tree; a prefix is
// "killed" when every bit of its tree is clear (A1B0: a1f0 a1f1 b0f0 b0f1; A0: a0f0 a0f1). The
// probe starts with all bits set even when ENUM_Q_A1B0_ALIVE=1 and never reads or changes
// that mask. Stderr (only when the switch applied): cpa_mode, cpa_hits_<bit> (prefixes where the
// bit is first cleared), cpa_kill (prefixes first killed), cpa_shadow (nodes entered below a
// killed prefix: the nodes a cut placed where cpa_step is would not visit), cpa_dead_a1 and
// cpa_dead_b0 (A1B0: prefixes where both bits of one polynomial are first clear while the other
// keeps a bit), each also by depth (_<n>, nonzero only). Test builds only: -DCPA_TEST_CUT=1 makes
// the kill a real prune, -DCPA_KILL_BELOW=1e300 clears every bit at depth 1 (to check the node
// counting). ENUM_Q_CUBE_PAIR_PROBE_A_TRACE=<file> (read only while the switch applies) writes
// one line per cpa_step call on a live prefix, for analysis/cube-pair/replay_a.py.
//
// ENUM_Q_CUBE_PAIR_A (default ON since ENUM_Q_VERSION = 5; unset, empty or exactly "1"): the REAL cut.
// It runs the probe's own test (cpa_prepare, cpa_step) and prunes a prefix where the mask becomes
// empty, i.e. where all four A1B0 bits are clear. Gate (cpc_gate; every row must hold):
//   switch    ENUM_Q_CUBE_PAIR_A unset, "" or "1" (0, 01, " 1", "1 ", yes: off)
//   trace     -2                                  (trace_k == 2)
//   tree      MODE_A1B0                           (never MODE_A0 or any other mode)
//   search    ordinary Q                          (never S-mode: the caller skips cpa_prepare)
//   tier      0: the four kernel_a.md section 5 picks at bank member 0, M = 2t (ck_M_[0] == 2*t)
//   (t, L)    an entry of cpc_allow               (t = 13, 16: L = 4..8; t = 14, 15: L = 4..7)
//   build     x86-64, binary64 doubles evaluated in double, 64-bit long double, GCC >= 13 (CPC_FP_OK)
//   fp env    round to nearest in fegetround, MXCSR and x87; no FTZ/DAZ; x87 64-bit precision
//   check     the start-up certification of this E_1 slice passed (cpc_cert)
// The probe's wider gate (t = 13..17, every L, both trees) never widens the cut. Like the probe,
// the cut starts with all bits set and never reads or writes the ALIVE_* masks.
// Fail closed: where the gate holds, cpc_cert re-derives the weights, kappa_0, K_M(0), the exact
// mass and the 16 padded constants by an independent route (no trig, long double, exact integers)
// and compares; any difference beyond CPC_CERT_TOL_W / CPC_CERT_TOL_C, a floating-point
// environment other than the one above (cpc_fpenv_ok) or an offset that is not exact switches the
// cut off for the slice (cpc_cert_fail). Where the build itself is the reason (CPC_FP_OK is 0) the
// slice also counts in cpc_fp_unsupported. The constants and offsets repeat the production formula, so
// that part catches slips, not formula errors (analysis/test_cube_pair_consts_a.py checks the formula).
// On a slice where the cut was switched on, vb_prepare runs its integer moment arithmetic
// overflow-checked (vb_prepare_checked, vb_chk) for the rest of the slice; any overflow switches the
// cut off for the rest of the slice and drops the moments there (cpc_ovf, cpc_ovf_nodes). The level-1
// call vb_prepare(1, ...) runs before cpa_prepare and so may be unchecked, but its values are below
// 2^20 (2tL and E_1). In all cases the search goes on uncut, so the answers are the cut-off answers.
// A proof or parity run must still treat cpc_cert_fail > 0 or cpc_ovf > 0 as a failure to investigate:
// node counts then differ, and a resumed attempt checks again and can switch the cut back on. Error budget and assumptions: analysis/cube-pair/ERROR_BUDGET_A.md.
// With ENUM_Q_CUBE_PAIR_PROBE_A=1 also set, the probe keeps counting as before: its cpa_kill_<n>
// then equals cpc_cuts_<n> inside the cut's gate, and its cpa_shadow counts only nodes below kills
// the cut did not prune (outside the cut's gate, e.g. A0 or t = 14 with L = 8); inside the gate it
// is 0 on every slice where the cut was on.
// Stderr (only when the gate held for some E_1 slice): cpc_mode=1, cpc_cuts (prefixes pruned,
// which is also the nodes skipped at the prefix's own depth), cpc_cert_fail (slices where the
// certification failed, so the cut stayed off), cpc_ovf (slices where vb_prepare_checked found an
// overflow and switched the cut off), cpc_ovf_nodes (nodes where it found one, also after the cut
// was off), cpc_fp_unsupported (the cpc_cert_fail slices where CPC_FP_OK is 0: this build's
// floating-point setup is not the assumed one), each per attempt, and cpc_cuts_<n> (by depth, nonzero
// only). The first cpc_fp_unsupported slice of a process also prints one CPC_FP_UNSUPPORTED line
// (cpc_fp_note) naming the compiler and formats. A cut run cannot count the nodes below a pruned prefix; a run with only the probe on
// counts them (cpa_shadow). Test builds only (each also needs -DENUM_Q_TEST_BUILD):
// -DCPC_TEST_ALLOW_T=t -DCPC_TEST_ALLOW_LMIN=a -DCPC_TEST_ALLOW_LMAX=b add one (t, L) entry to
// cpc_allow; -DCPC_TEST_HOOKS=1 reads CPC_TEST_BUMP (w, w_small, k0, c, o, f: perturb a weight,
// kappa_0, a padded constant, an offset or the mass after cpa_prepare, so cpc_cert must notice or,
// for w_small, must not), CPC_TEST_FPENV (see cpc_fpenv_ok), CPC_TEST_OVF_DEPTH=n and
// CPC_TEST_OVF_EST=n (vb_prepare_checked reports an overflow at depth n, see there).
#ifndef CPA_TEST_CUT
#define CPA_TEST_CUT 0
#endif
#ifndef CPA_KILL_BELOW
#define CPA_KILL_BELOW (-1e-5)
#endif
#define CPA_NB 6
#define CPA_NP 4
static const char *const cpa_name[CPA_NB]={"a1f0","a1f1","b0f0","b0f1","a0f0","a0f1"};
static const int cpa_pick[CPA_NB][CPA_NP][2]={      // (lambda, mu): kernel_a.md section 5
  {{6,0},{10,28},{20,0},{16,16}}, {{12,20},{16,10},{6,24},{24,4}},     // A1 f0, f1
  {{4,2},{10,28},{20,0},{16,16}}, {{4,4},{12,20},{16,10},{6,24}},      // B0 f0, f1
  {{4,2},{10,28},{20,0},{16,16}}, {{4,4},{12,20},{16,10},{6,24}}};     // A0 f0, f1
static int cpa_on, cpa_used, cpa_all, cpa_mask[64];
static long long cpa_hits[CPA_NB][64], cpa_kill[64], cpa_shadow[64], cpa_dead[2][64];
static double cpa_acc[64][CPA_NB][CPA_NP], cpa_off[CPA_NB][CPA_NP][64];
static FILE *cpa_trace_f;
static int cpa_count;                              // the probe applies here: count cpa_*, write the trace
static int cpc_on, cpc_used;                       // the real cut applies here / the gate held somewhere
static long long cpc_cuts[64], cpc_cert_fail, cpc_ovf, cpc_ovf_nodes, cpc_fp_unsupported;
static int vb_chk;                                 // vb_prepare runs checked for this slice (the cut was on)
static double cpa_w[64];                           // w_k = -kappa_k of bank member 0, as the test reads them
// Where the real cut may act: {t, L_min, L_max}. One line per entry; add one only after review.
static const int cpc_allow[][3]={
  {13, 4, 8},
  {14, 4, 7},
  {15, 4, 7},
  {16, 4, 8},
#ifdef CPC_TEST_ALLOW_T
  {CPC_TEST_ALLOW_T, CPC_TEST_ALLOW_LMIN, CPC_TEST_ALLOW_LMAX},     // test builds only
#endif
};
// The cut's gate (table above, minus the switch and S-mode, which cpa_prepare and its caller check).
static int cpc_gate(void){
  if(trace_k!=2 || mode!=MODE_A1B0 || ck_nb<1 || ck_M_[0]!=2*t) return 0;
  for(size_t i=0;i<sizeof cpc_allow/sizeof cpc_allow[0];i++)
    if(t==cpc_allow[i][0] && L>=cpc_allow[i][1] && L<=cpc_allow[i][2]) return 1;
  return 0;
}

// ---- start-up certification of the cut's constants (cpc_cert) ----
// The cut is only as sound as its constants. cpc_cert re-derives them by a route that shares no
// code with the bank (no trig sums, no log(2 sin)), in 64-bit long double, and compares:
//   weights   w_k = 1/k - 2/M + 2 (M-k)/M^2 (S(M,k) - S(M,1)), k = 1..t-1 (check_a.weights),
//             S(M,j) = sum_{i>=1} j^2 / (i (M^2 i^2 - j^2)): CPC_CERT_R terms, smallest first, each
//             an exact integer ratio, plus the midpoint-rule tail -(1/2) log(1 - x^2/s^2),
//             x = j/M, s = R + 1/2, by its power series (no libm). Truncation error under 2e-16,
//             rounding under 1e-15 (ERROR_BUDGET_A.md);
//   kappa_0   (1 + S(M,1)) / M and K_M(0) = 1 + S(M,1) - log M (kernel_a.md section 8);
//   mass      W = (2 A_1 - 4 L - L^2) / L^2 with A_1 = 2tL - E_1, from exact integers (check_a.mass);
//   constants the 16 padded cpa_acc[0][b][i] of A1B0 from the reference kappa_0, K_M(0) and W;
//   offsets   4 cpa_off[b][i][k] must equal the integer 4 (+-eps) + 2a + (mu - 2f) c_k, c_k = 2 cos(k pi/3).
// Tolerances: weights, kappa_0, K_M(0) 1e-11; mass 1e-12 relative; constants 1e-9; offsets exact.
// All are far inside the cut's guard (1e-5 + J log(1 + 1e-6) >= 3.4e-5). Comparisons are written so
// that NaN fails. A failure switches the cut off for this slice; the search goes on uncut.
// CPC_FP_OK: binary64 doubles (radix 2, 53-bit mantissa, max exponent 1024) evaluated as doubles,
// the 80-bit x87 long double, x86-64, GCC 13 or newer. Anything else fails cpc_cert (cut off).
// GCC's TS 18661-3 method 16 (AVX512-FP16 targets) uses _Float16 as the minimum evaluation
// format. Like method 0, it evaluates double and long double at their own precision on the
// supported x86-64 SSE build. Mixed x87/SSE (-mfpmath=both can report 16 too) and unsafe math
// flags remain forbidden (cluster/enum_q_flags.sh). See analysis/cube-pair/ERROR_BUDGET_A.md.
#if defined(__x86_64__) && FLT_RADIX == 2 && \
    DBL_MANT_DIG == 53 && DBL_MAX_EXP == 1024 && \
    LDBL_MANT_DIG == 64 && defined(__FLT_EVAL_METHOD__) && \
    (__FLT_EVAL_METHOD__ == 0 || __FLT_EVAL_METHOD__ == 16) && \
    defined(__GNUC__) && !defined(__clang__) && __GNUC__ >= 13
#define CPC_FP_OK 1
#else
#define CPC_FP_OK 0                                 // the error budget is only worked out for this setting
#endif
#define CPC_CERT_R 4096
#define CPC_CERT_TOL_W 1e-11L
#define CPC_CERT_TOL_C 1e-9L
static int cpc_ref_M;                              // M of the cached reference values (0: none yet)
static long double cpc_ref_w[64], cpc_ref_k0, cpc_ref_v0;
static long double cpc_dw, cpc_dk, cpc_dm, cpc_dc;  // largest differences seen by the last cpc_cert (diagnostic)
#ifdef CPC_TEST_HOOKS
static const char *cpc_test_bump(void){
  static int done; static const char *b;
  if(!done){ b=getenv("CPC_TEST_BUMP"); done=1; }
  return b ? b : "";
}
static int cpc_test_ovf_depth(void){
  static int d=-1;
  if(d<0){ const char *e=getenv("CPC_TEST_OVF_DEPTH"); d=e?atoi(e):0; }
  return d;
}
static int cpc_test_ovf_est(void){
  static int d=-1;
  if(d<0){ const char *e=getenv("CPC_TEST_OVF_EST"); d=e?atoi(e):0; }
  return d;
}
#endif
// S(M, j) for 1 <= j < M/2, M <= 62.
static long double cpc_series(int M, int j){
  long double q=(long double)(j*j)/((long double)M*M)/((CPC_CERT_R+0.5L)*(CPC_CERT_R+0.5L));
  long double sum=0.5L*(q+q*q/2+q*q*q/3+q*q*q*q/4);
  for(long long i=CPC_CERT_R;i>=1;i--)
    sum += (long double)(j*j)/(long double)(i*((long long)M*M*i*i-(long long)j*j));
  return sum;
}
static void cpc_reference(int M){
  long double s1=cpc_series(M,1);
  for(int k=0;k<64;k++) cpc_ref_w[k]=0.0L;
  for(int k=1;2*k<M && k<64;k++)
    cpc_ref_w[k]=1.0L/k-2.0L/M+(k>1 ? 2.0L*(M-k)/((long double)M*M)*(cpc_series(M,k)-s1) : 0.0L);
  cpc_ref_k0=(1.0L+s1)/M;
  cpc_ref_v0=1.0L+s1-logl((long double)M);
  cpc_ref_M=M;
}
static inline int cpc_close_d(long double a, long double b, long double tol, long double *d){
  long double e=fabsl(a-b); if(e>*d) *d=e;
  return e<=tol;
}
// 1 when the floating-point environment is the one the error budget assumes: fegetround() says
// to-nearest, and on x86-64 the SSE control (MXCSR) rounds to nearest with flush-to-zero and
// denormals-are-zero off, and the x87 control word rounds to nearest at 64-bit (extended)
// precision, which long double needs. Test builds: CPC_TEST_FPENV=mxcsr_rc|mxcsr_ftz|mxcsr_daz|
// x87_rc|x87_pc changes that real register just around the reading and restores it at once.
static int cpc_fpenv_ok(void){
  if(fegetround()!=FE_TONEAREST) return 0;
#if defined(__x86_64__)
  unsigned int mx; unsigned short cw;
#ifdef CPC_TEST_HOOKS
  const char *fe=getenv("CPC_TEST_FPENV");
  unsigned int mx0; unsigned short cw0;
  __asm__ volatile("stmxcsr %0" : "=m"(mx0));
  __asm__ volatile("fnstcw %0" : "=m"(cw0));
  if(fe && *fe){
    unsigned int m=mx0; unsigned short c=cw0;
    if(!strcmp(fe,"mxcsr_rc")) m|=0x4000u;               // RC 10: round up (from the usual RC 00)
    if(!strcmp(fe,"mxcsr_ftz")) m|=0x8000u;
    if(!strcmp(fe,"mxcsr_daz")) m|=0x0040u;
    if(!strcmp(fe,"x87_rc")) c=(unsigned short)(c|0x0800u);   // RC 10: round up (from the usual RC 00)
    if(!strcmp(fe,"x87_pc")) c=(unsigned short)((c&~0x0300u)|0x0200u);   // 53-bit precision
    __asm__ volatile("ldmxcsr %0" : : "m"(m));
    __asm__ volatile("fldcw %0" : : "m"(c));
  }
#endif
  __asm__ volatile("stmxcsr %0" : "=m"(mx));
  __asm__ volatile("fnstcw %0" : "=m"(cw));
#ifdef CPC_TEST_HOOKS
  if(fe && *fe){ __asm__ volatile("ldmxcsr %0" : : "m"(mx0)); __asm__ volatile("fldcw %0" : : "m"(cw0)); }
#endif
  if(mx & 0x6000u) return 0;                         // MXCSR RC (bits 13-14) must be 00: nearest
  if(mx & 0x8040u) return 0;                         // FTZ (bit 15) and DAZ (bit 6) must be off
  if(cw & 0x0C00u) return 0;                         // x87 RC (bits 10-11) must be 00: nearest
  if((cw & 0x0300u)!=0x0300u) return 0;              // x87 PC (bits 8-9) must be 11: 64-bit mantissa
  return 1;
#else
  return 0;
#endif
}
// 1 when every constant the A1B0 cut reads in this slice is certified (A1B0, ordinary Q, M = 2t).
static int cpc_cert(double F){
  if(!CPC_FP_OK || !cpc_fpenv_ok()) return 0;
  int M=2*t;
  if(mode!=MODE_A1B0 || M>62 || ck_nb<1 || ck_M_[0]!=M) return 0;
  if(cpc_ref_M!=M) cpc_reference(M);
  cpc_dw=cpc_dk=cpc_dm=cpc_dc=0.0L;
  for(int k=1;k<t;k++) if(!cpc_close_d(cpa_w[k],cpc_ref_w[k],CPC_CERT_TOL_W,&cpc_dw)) return 0;
  if(!cpc_close_d(ck_kap0_[0],cpc_ref_k0,CPC_CERT_TOL_W,&cpc_dk) ||
     !cpc_close_d(ck_v0_[0],cpc_ref_v0,CPC_CERT_TOL_W,&cpc_dk)) return 0;
  long long A1=2LL*t*L-E_[1], num=2*A1-4LL*L-(long long)L*L, den=(long long)L*L;
  if(num<=0) return 0;
  long double W=(long double)num/(long double)den;
  if(!cpc_close_d(F,W,1e-12L*(W>1 ? W : 1.0L),&cpc_dm)) return 0;
  long double lL=logl((long double)L);
  static const int c6[6]={2,1,-1,-2,-1,1};
  for(int b=0;b<4;b++){
    int c=b>>1, f=b&1, eps=(c!=1), delta=(c==0);
    int N=M+eps-2*f, D=M+eps+delta+2;
    for(int i=0;i<CPA_NP;i++){
      int l=cpa_pick[b][i][0], u=cpa_pick[b][i][1], a=delta+l, bb=2*f+u;
      long double T=N+(a+bb)/2.0L, S=a*a/4.0L+bb*bb/8.0L, I=bb*bb*logl(3.0L)/16;
      int J=N+delta*l+f*u, U=D+N+l+u-J;
      long double Em = delta ? (l>0 ? l*logl((long double)l) : 0.0L) : -l*logl(2.0L);
      long double E3 = f ? (u>0 ? u*logl(u*sqrtl(3.0L)/2) : 0.0L) : (eps ? -(u/2.0L)*logl(3.0L) : 0.0L);
      long double ref=cpc_ref_k0*T*T-cpc_ref_v0*(N+S)-I+U*lL+J*logl(L*W*(1+1e-6L)/J)+Em+E3;
      if(!cpc_close_d(cpa_acc[0][b][i],ref,CPC_CERT_TOL_C,&cpc_dc)) return 0;
      for(int k=1;k<t;k++){
        int q4=4*((k&1) ? -eps : eps)+2*a+(u-2*f)*c6[k%6];
        if(!(4.0*cpa_off[b][i][k]==(double)q4)) return 0;
      }
    }
  }
  return 1;
}

// Once per process, at the first slice the cut skips because CPC_FP_OK is 0: every value that
// predicate reads, on one line. The names are upper case so that no counter parser takes them.
static void __attribute__((noinline,cold)) cpc_fp_note(void){
  static int done;
  if(done) return;
  done=1;
#ifdef __x86_64__
  const int x86_64=1;
#else
  const int x86_64=0;
#endif
#ifdef __clang__
  const int is_clang=1;
#else
  const int is_clang=0;
#endif
#ifdef __GNUC__
  const int gnuc=__GNUC__;
#else
  const int gnuc=0;
#endif
#ifdef __FLT_EVAL_METHOD__
  const int eval_method=__FLT_EVAL_METHOD__;
#else
  const int eval_method=-1;                          // not defined by this compiler (C's "indeterminable")
#endif
#ifdef __VERSION__
  const char *version=__VERSION__;
#else
  const char *version="unknown";
#endif
  fprintf(stderr,"CPC_FP_UNSUPPORTED A1B0 cube-pair cut off, this build's floating-point setup is not supported:"
          " FLT_EVAL_METHOD=%d FLT_RADIX=%d DBL_MANT_DIG=%d DBL_MAX_EXP=%d LDBL_MANT_DIG=%d"
          " X86_64=%d GNUC=%d CLANG=%d VERSION=\"%s\"\n",
          eval_method,FLT_RADIX,DBL_MANT_DIG,DBL_MAX_EXP,LDBL_MANT_DIG,x86_64,gnuc,is_clang,version);
}

// Per E_1 slice, after the level-1 prune (W = F = cur_F0). The caller keeps S-mode out.
static void cpa_prepare(double F){
  static int env=-1, cenv=-1;
  cpa_on=0; cpa_count=0; cpc_on=0;
  if(env<0){
    const char *opt=getenv("ENUM_Q_CUBE_PAIR_PROBE_A");
    env=(opt && strcmp(opt,"1")==0);
    if(env){
      const char *tr=getenv("ENUM_Q_CUBE_PAIR_PROBE_A_TRACE");
      if(tr && *tr && !(cpa_trace_f=fopen(tr,"w"))){ perror("ENUM_Q_CUBE_PAIR_PROBE_A_TRACE"); exit(2); }
    }
    const char *copt=getenv("ENUM_Q_CUBE_PAIR_A");
    cenv=(!copt || !*copt || strcmp(copt,"1")==0);
  }
  if(!(F>0) || !isfinite(F)) return;
  int probe = env && t>=13 && t<=17 && trace_k==2 && (mode==MODE_A1B0 || mode==MODE_A0) &&
              ck_nb>=1 && ck_M_[0]==2*t;
  int cut = cenv && cpc_gate();
  if(!probe && !cut) return;
#ifdef CPC_TEST_HOOKS
  if(cut){
    static int k0_done;
    if(!strcmp(cpc_test_bump(),"k0") && !k0_done){ ck_kap0_[0]+=1e-9; k0_done=1; }
    if(!strcmp(cpc_test_bump(),"f")) F*=1+1e-9;
  }
#endif
  cpa_all = (mode==MODE_A1B0) ? 0x0F : 0x30;
  for(int k=0;k<64;k++) cpa_w[k] = (k>=1 && k<t) ? -ck_kap_T_[k][0] : 0.0;
  const double M=2.0*t, p=ck_kap0_[0], v=ck_v0_[0], lL=log((double)L);
  for(int b=0;b<CPA_NB;b++){
    if(!(cpa_all & (1<<b))) continue;
    int c=b>>1, f=b&1, eps=(c!=1), delta=(c==0);   // c: 0 = A1 (1,1), 1 = B0 (0,0), 2 = A0 (1,0)
    double N=M+eps-2*f, D=M+eps+delta+2;
    for(int i=0;i<CPA_NP;i++){
      double l=cpa_pick[b][i][0], u=cpa_pick[b][i][1];
      double a=delta+l, bb=2*f+u;
      double T=N+(a+bb)/2, S=a*a/4+bb*bb/8, I=bb*bb*log(3.)/16;
      double J=N+delta*l+f*u, U=D+N+l+u-J;
      double Em = delta ? (l>0 ? l*log(l) : 0.0) : -l*log(2.);                    // 0 log 0 = 0
      double E3 = f ? (u>0 ? u*log(u*sqrt(3.)/2) : 0.0) : (eps ? -(u/2)*log(3.) : 0.0);
      cpa_acc[0][b][i]=p*T*T-v*(N+S)-I+U*lL+J*log(L*F*(1+1e-6)/J)+Em+E3;
      for(int k=1;k<t;k++)
        cpa_off[b][i][k]=((k&1) ? -eps : eps)+a/2+(u/2-f)*cp_cos[k%6];
    }
  }
  cpa_mask[0]=cpa_all;
#ifdef CPC_TEST_HOOKS
  if(cut){
    const char *bump=cpc_test_bump();
    if(!strcmp(bump,"w")) cpa_w[3]+=1e-9;
    else if(!strcmp(bump,"w_small")) cpa_w[3]+=1e-14;
    else if(!strcmp(bump,"c")) cpa_acc[0][0][0]-=1e-7;
    else if(!strcmp(bump,"o")) cpa_off[0][0][2]+=0.25;
  }
#endif
  if(probe){ cpa_count=1; cpa_used=1; }
  if(cut){ cpc_used=1; if(cpc_cert(F)) cpc_on=1; else cpc_cert_fail++; }
  if(cut && !CPC_FP_OK){ cpc_fp_unsupported++; cpc_fp_note(); }   // counted in cpc_cert_fail too
  vb_chk = cpc_on;          // stays set for the whole slice, even after an overflow clears cpc_on
  cpa_on = cpa_count || cpc_on;
}
static void __attribute__((noinline,cold)) cpa_trace(int n, int in, int out){
  fprintf(cpa_trace_f,"CPA %d %d %d %d %d %d %a E",t,L,mode,n,in,out,cur_F0);
  for(int i=0;i<=n;i++) fprintf(cpa_trace_f," %lld",E_[i]);
  fprintf(cpa_trace_f," A");
  for(int i=0;i<=n;i++){
    char d[48]; int j=47, neg=AZ_[i]<0;
    unsigned __int128 a=neg?-(unsigned __int128)AZ_[i]:(unsigned __int128)AZ_[i];
    d[j]=0; do{ d[--j]=(char)('0'+(int)(a%10)); a/=10; }while(a);
    if(neg) d[--j]='-';
    fprintf(cpa_trace_f," %s",d+j);
  }
  fprintf(cpa_trace_f," V");
  for(int b=0;b<CPA_NB;b++) for(int i=0;i<CPA_NP;i++){
    if(in & (1<<b)) fprintf(cpa_trace_f," %a",cpa_acc[n][b][i]); else fprintf(cpa_trace_f," -");
  }
  fprintf(cpa_trace_f,"\n");
}
// Depth n (1 <= n < t) has exact moments c_1..c_n: update the scores of the live bits, clear a
// bit when one of its pairs is below -1e-5, count (only where the probe applies). Returns 1 when
// the prefix is killed (all of its tree's bits clear); cpa_cut decides whether to prune.
static int cpa_step(int n){
  if(n>=t) return 0;
  int in=cpa_mask[n-1], out=in;
  double x=(n&1)?-(double)vb_c_[n]:(double)vb_c_[n], w=cpa_w[n];
  for(int b=0;b<CPA_NB;b++) if(in & (1<<b)){
    int dead=0;
    for(int i=0;i<CPA_NP;i++){
      double y=x+cpa_off[b][i][n], s=cpa_acc[n-1][b][i]-w*y*y;
      cpa_acc[n][b][i]=s;
      if(isfinite(s) && s < CPA_KILL_BELOW) dead=1;
    }
    if(dead){ out&=~(1<<b); if(cpa_count && !resuming) cpa_hits[b][n]++; }
  }
  cpa_mask[n]=out;
  if(cpa_count && !resuming && in){
    if(!out) cpa_kill[n]++;
    else if(mode==MODE_A1B0){
      if((in & 0x3) && !(out & 0x3)) cpa_dead[0][n]++;      // A1 now clear, B0 keeps a bit
      if((in & 0xC) && !(out & 0xC)) cpa_dead[1][n]++;      // B0 now clear, A1 keeps a bit
    }
  }
  if(cpa_count && cpa_trace_f && in) cpa_trace(n,in,out);
  return !out;
}
// Prune the prefix at depth n? Yes when cpa_step kills it and the real cut applies (counted in
// cpc_cuts) or, in a -DCPA_TEST_CUT=1 test build, wherever the probe applies.
static inline int cpa_cut(int n){
  if(!cpa_step(n)) return 0;
  if(cpc_on){ if(!resuming) cpc_cuts[n]++; return 1; }
  return CPA_TEST_CUT;
}
#if CK_DUMP_A
// Test builds only (-DCK_DUMP_A=1, for analysis/test_cube_pair_consts_a.py): at the first E_1
// slice where cpa_prepare applies, print every constant the cube-pair test reads, as hex floats,
// and exit without searching. -DCK_DUMP_A_BUMP=k (also test only) first adds 1e-9 to kappa_0
// (k = 0) or to kappa_k (k >= 1) of bank member 0 and prepares again, to show the test notices.
static void ck_dump_a(void){
#ifdef CK_DUMP_A_BUMP
  if(CK_DUMP_A_BUMP==0) ck_kap0_[0]+=1e-9; else ck_kap_T_[CK_DUMP_A_BUMP][0]+=1e-9;
  cpa_prepare(cur_F0);
#endif
  printf("CKDUMP t=%d L=%d mode=%d trace_k=%d E1=%lld M0=%d nb=%d F0=%a\n",
         t,L,mode,trace_k,E_[1],ck_M_[0],ck_nb,cur_F0);
  printf("KAP0 %a\nV0 %a\n",ck_kap0_[0],ck_v0_[0]);
  for(int k=0;k<64;k++) printf("KAP %d %a\n",k,ck_kap_T_[k][0]);
  for(int b=0;b<CPA_NB;b++) if(cpa_all & (1<<b)) for(int i=0;i<CPA_NP;i++){
    printf("ACC %d %d %a\n",b,i,cpa_acc[0][b][i]);
    for(int k=1;k<t;k++) printf("OFF %d %d %d %a\n",b,i,k,cpa_off[b][i][k]);
  }
  if(mode==MODE_A1B0){
    // cpc_cert: its verdict on these constants, its reference values and its one-time costs
    struct timespec a, z;
    clock_gettime(CLOCK_MONOTONIC,&a); cpc_reference(2*t); clock_gettime(CLOCK_MONOTONIC,&z);
    long long ref_ns=(z.tv_sec-a.tv_sec)*1000000000LL+(z.tv_nsec-a.tv_nsec);
    int pass=0, reps=1000;
    clock_gettime(CLOCK_MONOTONIC,&a);
    for(int r=0;r<reps;r++) pass+=cpc_cert(cur_F0);
    clock_gettime(CLOCK_MONOTONIC,&z);
    long long slice_ns=((z.tv_sec-a.tv_sec)*1000000000LL+(z.tv_nsec-a.tv_nsec))/reps;
    printf("CERT pass=%d reps=%d ref_ns=%lld slice_ns=%lld dw=%.3Le dk=%.3Le dm=%.3Le dc=%.3Le\n",
           pass,reps,ref_ns,slice_ns,cpc_dw,cpc_dk,cpc_dm,cpc_dc);
    printf("REFK0 %.30Le\nREFV0 %.30Le\n",cpc_ref_k0,cpc_ref_v0);
    for(int k=1;k<t;k++) printf("REFW %d %.30Le\n",k,cpc_ref_w[k]);
  }
  printf("END\n");
  fflush(stdout);
  exit(0);
}
#endif
// A node at depth k was entered: count it when its prefix was killed.
static inline void cpa_node(int k){
  if(cpa_count && cpa_mask[(k<t)?k:t-1]==0) cpa_shadow[k]++;
}
// Depth n had no exact moments, so no test: the mask passes down unchanged.
static inline void cpa_carry(int n){
  if(n<t) cpa_mask[n]=cpa_mask[n-1];
}
static inline int ed_cut(int n){
  if(!ed_ready || n>=t) return 0;
  double b0=ck_const_[0][0]+ck_s_[0][n][0];
  double b1=ck_const_[1][0]+ck_s_[1][n][0];
  for(size_t i=0;i<ED_COUNT;i++){
    double val=b1+ed_lam[i]*(b1-b0)+ed_bias[n][i];
    if(isfinite(val) && val < -1e-6){ ed_hits[n]++; return ed_mode==2; }
  }
  return 0;
}

/* === WS-B BEGIN === */
typedef struct {
  int ed_ready, cp_ready;
  uint64_t slice_gen;
  double K_ed_hi[64][ED_COUNT];            /* upward binary64 enclosure of K_ed[n][i] */
  double K_cp_hi[2][4][64];                /* upward binary64 enclosure of K_cp[f][i][n] */
} a6c_m3_slice_t;

/* Per-depth incremental certified M3 state (isolated from heuristic cp_mask[64]!) */
static a6c_m3_slice_t a6c_m3;
static int    a6c_m3_valid[64];
static int    a6c_cp_cert_mask[64];        /* NEVER reads/writes heuristic cp_mask[64] */
static double a6c_L1_lo[64], a6c_L1_hi[64];
static double a6c_cross_lo[64], a6c_cross_hi[64];
static long long a6c_phi3_forced = 0;
static long long a6c_ed_prunes = 0, a6c_ed_guard = 0;
static long long a6c_cp_prunes = 0, a6c_cp_guard = 0;

static void a6c_b_invalidate(void){
  a6c_m3.ed_ready = 0;
  a6c_m3.cp_ready = 0;
  a6c_m3.slice_gen = 0;
  for(int k=0;k<64;k++){
    a6c_m3_valid[k] = 0;
    a6c_cp_cert_mask[k] = 3;
    a6c_L1_lo[k] = 0.0;
    a6c_L1_hi[k] = 0.0;
    a6c_cross_lo[k] = 0.0;
    a6c_cross_hi[k] = 0.0;
  }
}

static void a6c_b_print_stats(void){
  fprintf(stderr," a6c_phi3_forced=%lld a6c_ed_prunes=%lld a6c_ed_guard=%lld a6c_cp_prunes=%lld a6c_cp_guard=%lld",
          a6c_phi3_forced, a6c_ed_prunes, a6c_ed_guard, a6c_cp_prunes, a6c_cp_guard);
}

/* Signed incremental update for m_n = (-1)^n S_n / L^n (INT128_MIN-safe). */
static void a6c_m3_step(int n){
  A6C_TIME(m3);
  if(n < 1 || n >= 64) return;
  a6c_m3_valid[n] = 0;
  if(!a6c_m3.ed_ready || a6c_m3.slice_gen != a6c_slice_gen) return;
  if(!a6c_m3_valid[n - 1]) return;
  if(!vb_ok_[n] || ipowL_[n] <= 0 || !a6_iv_ok(a6c_ipL[n])) return;

  double w_lo = a6c_w0_lo_d[n];
  double w_hi = a6c_w0_hi_d[n];
  if(!isfinite(w_lo) || !isfinite(w_hi) || w_lo < 0.0 || w_hi < w_lo){
    a6c_ed_guard++;
    return;
  }

  a6_iv_t s_iv = a6_iv_i128(SZ_[n]);
  if(n & 1) s_iv = a6_iv_neg(s_iv);
  a6_iv_t m_iv = a6_iv_div_pos(s_iv, a6c_ipL[n]);
  if(!a6_iv_ok(m_iv)){
    a6c_ed_guard++;
    return;
  }
  double m_lo = a6_iv_to_d_lo(m_iv);
  double m_hi = a6_iv_to_d_hi(m_iv);
  if(!isfinite(m_lo) || !isfinite(m_hi) || m_lo > m_hi){
    a6c_ed_guard++;
    return;
  }

  double wm_lo = (m_lo >= 0.0) ? a6_cert_mul_lo(w_lo, m_lo) : a6_cert_mul_lo(w_hi, m_lo);
  double wm_hi = (m_hi >= 0.0) ? a6_cert_mul_hi(w_hi, m_hi) : a6_cert_mul_hi(w_lo, m_hi);
  double l1_lo = a6_cert_add_lo(a6c_L1_lo[n - 1], wm_lo);
  double l1_hi = a6_cert_add_hi(a6c_L1_hi[n - 1], wm_hi);

  /* cp_cos[n % 6] in {1, 0.5, -0.5, -1, -0.5, 0.5} are exact binary64 dyadic rationals. */
  double cs = cp_cos[n % 6];
  double cr_lo = (cs >= 0.0) ? a6_cert_mul_lo(wm_lo, cs) : a6_cert_mul_lo(wm_hi, cs);
  double cr_hi = (cs >= 0.0) ? a6_cert_mul_hi(wm_hi, cs) : a6_cert_mul_hi(wm_lo, cs);
  double cross_lo = a6_cert_add_lo(a6c_cross_lo[n - 1], cr_lo);
  double cross_hi = a6_cert_add_hi(a6c_cross_hi[n - 1], cr_hi);

  if(!isfinite(l1_lo) || !isfinite(l1_hi) || l1_lo > l1_hi ||
     !isfinite(cross_lo) || !isfinite(cross_hi) || cross_lo > cross_hi){
    a6c_ed_guard++;
    return;
  }
  a6c_L1_lo[n] = l1_lo;
  a6c_L1_hi[n] = l1_hi;
  a6c_cross_lo[n] = cross_lo;
  a6c_cross_hi[n] = cross_hi;
  a6c_m3_valid[n] = 1;
}

static void a6c_m3_carry(int n){
  if(n >= 1 && n < 64){
    a6c_cp_cert_mask[n] = a6c_cp_cert_mask[n - 1];
    a6c_m3_valid[n] = 0;
  }
}

/* Certified M3 slice preparation in pure x87 a6_iv_t (never reads ed_bias, ed_z, or cp_mask). */
static void a6c_m3_prepare_slice(void){
  A6C_TIME(m3);
  a6c_m3.ed_ready = 0;
  a6c_m3.cp_ready = 0;
  a6c_m3.slice_gen = a6c_slice_gen;
  for(int k=0;k<64;k++) a6c_m3_valid[k] = 0;
  a6c_L1_lo[0] = 0.0; a6c_L1_hi[0] = 0.0;
  a6c_cross_lo[0] = 0.0; a6c_cross_hi[0] = 0.0;
  a6c_m3_valid[0] = 1;
  a6c_cp_cert_mask[0] = 3;

  if(mode != MODE_B1 || trace_k != 2 || !a6c_mem0_is_2t ||
     !a6c_slice.valid || a6c_slice.gen != a6c_slice_gen) return;

  int N = 2 * t;
  if(N < 2 || N >= 64) return;
  a6_iv_t w_iv[64];
  for(int j=0;j<64;j++){
    if(j >= 1 && j < N){
      w_iv[j] = a6_iv_neg(a6c_mem[0].kap_iv[j]);
      if(!a6_iv_ok(w_iv[j]) || w_iv[j].hi < 0.0L){ a6c_ed_guard++; return; }
      if(w_iv[j].lo < 0.0L) w_iv[j].lo = 0.0L;
    } else {
      w_iv[j] = a6_iv_pt(0.0L);
    }
  }
  a6_iv_t z_iv[64];
  z_iv[N - 1] = a6_iv_pt(0.0L);
  for(int j=N-1; j>0; j--){
    z_iv[j - 1] = a6_iv_add(z_iv[j], a6_iv_mul(a6_iv_pt(0.25L), w_iv[j]));
    if(!a6_iv_ok(z_iv[j - 1])){ a6c_ed_guard++; return; }
  }
  a6_iv_t W_iv[64];
  W_iv[0] = a6_iv_pt(0.0L);
  for(int n=1; n<t; n++){
    W_iv[n] = a6_iv_add(W_iv[n - 1], w_iv[n]);
    if(!a6_iv_ok(W_iv[n])){ a6c_ed_guard++; return; }
  }

  a6_iv_t N_iv = a6_iv_pt((long double)N);
  a6_iv_t L_iv = a6_iv_pt((long double)L);
  a6_iv_t F0_iv = a6c_slice.F0_iv;
  a6_iv_t C0_iv = a6c_mem[0].const_iv[0][0];
  a6_iv_t C1_iv = a6c_mem[0].const_iv[1][0];
  a6_iv_t diff_iv = a6_iv_sub(C1_iv, C0_iv);
  a6_iv_t base_iv = a6_iv_add(
      a6_iv_mul(a6_iv_pt((long double)(2 * N + 3)), a6c_logL),
      a6_iv_mul(N_iv, a6_iv_log(a6c_ln2, a6_iv_div_pos(F0_iv, N_iv))));
  if(!a6_iv_ok(C0_iv) || !a6_iv_ok(C1_iv) || !a6_iv_ok(diff_iv) || !a6_iv_ok(base_iv)){
    a6c_ed_guard++;
    return;
  }

  for(size_t i=0; i<ED_COUNT; i++){
    a6_iv_t l_iv = a6_iv_pt((long double)ed_lam[i]);
    a6_iv_t Npl = a6_iv_add(N_iv, l_iv);
    a6_iv_t cost_iv = a6_iv_sub(
        a6_iv_add(base_iv,
                  a6_iv_mul(l_iv, a6_iv_log(a6c_ln2, a6_iv_div_pos(a6_iv_mul(a6_iv_mul(L_iv, F0_iv), l_iv), Npl)))),
        a6_iv_mul(N_iv, a6_iv_log(a6c_ln2, a6_iv_div_pos(Npl, N_iv))));
    a6_iv_t K0_iv = a6_iv_add(a6_iv_add(C1_iv, a6_iv_mul(l_iv, diff_iv)), cost_iv);
    a6_iv_t ll1_iv = a6_iv_mul(l_iv, a6_iv_add(a6_iv_pt(1.0L), l_iv));
    a6_iv_t lq_iv = a6_iv_mul(a6_iv_pt(0.25L), l_iv);
    if(!a6_iv_ok(K0_iv) || !a6_iv_ok(ll1_iv) || !a6_iv_ok(lq_iv)){
      a6c_ed_guard++;
      return;
    }
    for(int n=1; n<t; n++){
      a6_iv_t K_iv = a6_iv_sub(a6_iv_add(K0_iv, a6_iv_mul(ll1_iv, z_iv[n])),
                               a6_iv_mul(lq_iv, W_iv[n]));
      double khi = a6_iv_to_d_hi(K_iv);
      if(!a6_iv_ok(K_iv) || !isfinite(khi)){
        a6c_ed_guard++;
        return;
      }
      a6c_m3.K_ed_hi[n][i] = khi;
    }
  }
  a6c_m3.ed_ready = 1;

  if(ed_mode && a6c_m3.ed_ready && t >= 13 && t <= 17 && L >= 4 && L <= 7 && cp_mode != 0){
    a6_iv_t ln3_iv = a6_iv_log(a6c_ln2, a6_iv_pt(3.0L));
    a6_iv_t half_sqrt3_iv = a6_iv_mul(a6_iv_pt(0.5L), a6_iv_sqrt(a6_iv_pt(3.0L)));
    a6_iv_t p0_iv = a6c_mem[0].kap0_iv;
    a6_iv_t v0_iv = a6c_mem[0].v0_iv;
    int cp_ok = a6_iv_ok(ln3_iv) && a6_iv_ok(half_sqrt3_iv) && a6_iv_ok(p0_iv) && a6_iv_ok(v0_iv);
    for(int f=0; f<2 && cp_ok; f++){
      for(int i=0; i<4 && cp_ok; i++){
        int li = cp_grid[f][i][0];
        int ui = cp_grid[f][i][1];
        a6_iv_t l_iv = a6_iv_pt((long double)li);
        a6_iv_t u_iv = a6_iv_pt((long double)ui);
        a6_iv_t a_iv = a6_iv_pt(0.5L * (long double)(1 + li));
        a6_iv_t b_iv = a6_iv_pt((long double)f + 0.5L * (long double)ui);
        a6_iv_t B_iv = a6_iv_pt(0.5L * (long double)(ui - 2 * f));
        a6_iv_t Nf_iv = a6_iv_pt((long double)(2 * t - 2 * f));
        a6_iv_t J_iv = a6_iv_pt((long double)(2 * t - 2 * f + li + f * ui));
        a6_iv_t T_iv = a6_iv_add(Nf_iv, a6_iv_add(a_iv, b_iv));
        a6_iv_t S_iv = a6_iv_add(a6_iv_sqr(a_iv), a6_iv_mul(a6_iv_pt(0.5L), a6_iv_sqr(b_iv)));
        a6_iv_t V_iv = a6_iv_sub(
            a6_iv_sub(a6_iv_mul(p0_iv, a6_iv_sqr(T_iv)),
                      a6_iv_mul(a6_iv_add(Nf_iv, S_iv), v0_iv)),
            a6_iv_mul(a6_iv_mul(a6_iv_pt(0.25L), a6_iv_sqr(b_iv)), ln3_iv));
        V_iv = a6_iv_add(V_iv, a6_iv_mul(a6_iv_add(Nf_iv, a6_iv_pt((long double)(2 * t + 3))), a6c_logL));
        V_iv = a6_iv_add(V_iv, a6_iv_mul(J_iv, a6_iv_log(a6c_ln2, a6_iv_div_pos(F0_iv, J_iv))));
        V_iv = a6_iv_add(V_iv, a6_iv_mul(l_iv, a6_iv_log(a6c_ln2, a6_iv_mul(L_iv, l_iv))));
        if(f && ui > 0){
          V_iv = a6_iv_add(V_iv, a6_iv_mul(u_iv, a6_iv_log(a6c_ln2, a6_iv_mul(a6_iv_mul(L_iv, u_iv), half_sqrt3_iv))));
        }
        if(!f){
          V_iv = a6_iv_add(V_iv, a6_iv_mul(u_iv, a6c_logL));
        }
        for(int k=1; k<t; k++){
          a6_iv_t q_iv = a6_iv_add(a_iv, a6_iv_mul(B_iv, a6_iv_pt((long double)cp_cos[k % 6])));
          a6_iv_t term = a6_iv_mul(w_iv[k], a6_iv_sub(a6_iv_sqr(q_iv), a6_iv_pt(0.25L)));
          V_iv = a6_iv_sub(V_iv, term);
          double khi = a6_iv_to_d_hi(V_iv);
          if(!a6_iv_ok(V_iv) || !isfinite(khi)){
            a6c_cp_guard++;
            cp_ok = 0;
            break;
          }
          a6c_m3.K_cp_hi[f][i][k] = khi;
        }
      }
    }
    if(cp_ok) a6c_m3.cp_ready = 1;
  }

  a6c_m3_step(1);
}

/* Certified ed_cut using a6_cert_m3_score_hi (preserves ed_mode==1 count-only vs ==2 prune). */
static inline int a6c_ed_cut(int n){
  A6C_TIME(m3);
  if(!ed_mode || n < 1 || n >= t) return 0;
  if(!a6c_m3.ed_ready || a6c_m3.slice_gen != a6c_slice_gen ||
     !a6c_m3_valid[n] || !(a6c_T_valid_mask[n] & 2)) return 0;
  double T1_lo = a6_cert_dn_k(a6c_T_hat[1][n][0], a6_cert_even_k(n + 3));
  if(!isfinite(T1_lo) || T1_lo < 0.0){
    a6c_ed_guard++;
    return 0;
  }
  for(size_t i=0; i<ED_COUNT; i++){
    double sc_hi = a6_cert_m3_score_hi(a6c_m3.K_ed_hi[n][i], T1_lo, ed_lam[i], a6c_L1_lo[n], 0, 0.0, 0.0);
    if(!isfinite(sc_hi)){
      a6c_ed_guard++;
      continue;
    }
    if(sc_hi < 0.0){
      a6c_ed_prunes++;
      ed_hits[n]++;
      return ed_mode == 2;
    }
  }
  return 0;
}

/* Certified cp_cut using isolated a6c_cp_cert_mask[64] (preserves cp_mode==1 count-only vs ==2 prune). */
static inline int a6c_cp_cut(int n){
  A6C_TIME(m3);
  if(!cp_mode || n < 1 || n >= t) return 0;
  int mask_in = a6c_cp_cert_mask[n - 1];
  int mask = mask_in;
  if(!a6c_m3.cp_ready || a6c_m3.slice_gen != a6c_slice_gen ||
     !a6c_m3_valid[n] || !(a6c_T_valid_mask[n] & 2)){
    a6c_cp_cert_mask[n] = mask;
    return 0;
  }
  double T1_lo = a6_cert_dn_k(a6c_T_hat[1][n][0], a6_cert_even_k(n + 3));
  if(!isfinite(T1_lo) || T1_lo < 0.0){
    a6c_cp_guard++;
    a6c_cp_cert_mask[n] = mask;
    return 0;
  }
  for(int f=0; f<2; f++) if(mask & (1 << f)){
    for(int i=0; i<4; i++){
      int l_i = cp_grid[f][i][0];
      int u_i = cp_grid[f][i][1];
      double sc_hi = a6_cert_m3_score_hi(
          a6c_m3.K_cp_hi[f][i][n], T1_lo, (double)l_i, a6c_L1_lo[n],
          u_i - 2 * f, a6c_cross_lo[n], a6c_cross_hi[n]);
      if(!isfinite(sc_hi)){
        a6c_cp_guard++;
        continue;
      }
      if(sc_hi < 0.0){
        mask &= ~(1 << f);
        break;
      }
    }
  }
  a6c_cp_cert_mask[n] = mask;
  if(mask == 0 && mask_in != 0){
    a6c_cp_prunes++;
    cp_hits[n]++;
  }
  return (!mask && cp_mode == 2);
}

/* M2: Certified depth-1 Phi_3 (y0=1) forcing test in pure x87 a6_iv_t (+b*logL, lam=0, analytic K>=0). */
static int a6c_phi3_forces_q1_zero(void){
  if(mode != MODE_B1 || trace_k != 2 || !a6c_mem0_is_2t ||
     !a6c_slice.valid || a6c_slice.gen != a6c_slice_gen) return 0;
  if(!vb_ok_[1] || ipowL_[1] <= 0 || !a6_iv_ok(a6c_ipL[1])) return 0;
  a6_iv_t w1_iv = a6_iv_neg(a6c_mem[0].kap_iv[1]);
  if(!a6_iv_ok(w1_iv) || w1_iv.lo <= 0.0L) return 0;
  a6_iv_t c1_iv = a6_iv_div_pos(a6_iv_i128(SZ_[1]), a6c_ipL[1]);
  if(!a6_iv_ok(c1_iv)) return 0;

  a6_iv_t N_iv = a6_iv_pt((long double)(2 * t));
  a6_iv_t L_iv = a6_iv_pt((long double)L);
  a6_iv_t F0_iv = a6c_slice.F0_iv;
  a6_iv_t p0_iv = a6c_mem[0].kap0_iv;
  a6_iv_t v0_iv = a6c_mem[0].v0_iv;
  a6_iv_t base_iv = a6_iv_add(
      a6_iv_mul(a6_iv_pt((long double)(4 * t + 3)), a6c_logL),
      a6_iv_mul(N_iv, a6_iv_log(a6c_ln2, a6_iv_div_pos(F0_iv, N_iv))));
  if(!a6_iv_ok(p0_iv) || !a6_iv_ok(v0_iv) || !a6_iv_ok(base_iv)) return 0;

  static const long double mus[] = {0.25L, 0.5L, 1.0L, 2.0L, 4.0L, 6.0L, 8.0L};
  for(size_t li=0; li<=ED_COUNT; li++){
    long double lam = (li == 0) ? 0.0L : (long double)ed_lam[li - 1];
    a6_iv_t J_iv = a6_iv_pt(0.0L);
    if(li > 0){
      a6_iv_t l_iv = a6_iv_pt(lam);
      a6_iv_t Npl = a6_iv_add(N_iv, l_iv);
      J_iv = a6_iv_sub(
          a6_iv_mul(l_iv, a6_iv_log(a6c_ln2, a6_iv_div_pos(a6_iv_mul(a6_iv_mul(L_iv, F0_iv), l_iv), Npl))),
          a6_iv_mul(N_iv, a6_iv_log(a6c_ln2, a6_iv_div_pos(Npl, N_iv))));
      if(!a6_iv_ok(J_iv)) continue;
    }
    long double a = 1.0L + lam;
    for(size_t mi=0; mi<sizeof(mus)/sizeof(mus[0]); mi++){
      long double b = mus[mi];
      a6_iv_t T_iv = a6_iv_pt((long double)(2 * t) + 0.5L * a + 0.5L * b);
      a6_iv_t S_iv = a6_iv_pt(0.25L * a * a + 0.125L * b * b);
      a6_iv_t q1_iv = a6_iv_pt(-0.5L * a - 0.25L * b);
      a6_iv_t d1_iv = a6_iv_add(c1_iv, q1_iv);
      a6_iv_t U1_iv = a6_iv_sub(
          a6_iv_sub(a6_iv_mul(p0_iv, a6_iv_sqr(T_iv)),
                    a6_iv_mul(a6_iv_add(N_iv, S_iv), v0_iv)),
          a6_iv_mul(w1_iv, a6_iv_sqr(d1_iv)));
      a6_iv_t val_iv = a6_iv_add(
          a6_iv_add(a6_iv_add(U1_iv, base_iv), J_iv),
          a6_iv_mul(a6_iv_pt(b), a6c_logL));
      if(a6_iv_ok(val_iv) && val_iv.hi < 0.0L) return 1;
    }
  }
  return 0;
}
/* === WS-B END === */
// necessary-interval constraints: alternatives (OR) of conjunctions (AND) of  bound_v >= req
int ci_nalt=0, ci_n_[2], ci_v_[2][VMAX];
double ci_req_[2][VMAX];

static inline double ck_off(int v, int n){ return ck_offt_[v][n]; }

// ---- v0.5 fixed-factor ("S") mode -------------------------------------------------------
// Q = h_S * Q_rem with h_S = prod_{m in S} h_m (y-polynomial of the cyclotomic Phi_m, m >= 3)
// and Q_rem coprime to every h_m, m in F (S subset F).  enum_q enumerates Q_rem (degree t,
// leading coefficient L); the roots of h_S are FIXED points w on the unit circle.  Exactly as
// for the fixed roots -1 (delta) and +1 (case A), the residues at the fixed roots get their
// own (factored) AM-GM terms and only the N_r = 2t roots of A_rem share the whole AM-GM:
//   F0 >= sum_{g in S} e_g ( 1 / (C_g L^{e_g} R_g) )^{1/e_g}  +  extra(+-1)
//         + N_r ( L^{-d} L^{-N_r} / ( Delta_rem f0^delta f4^is_A prod_{g in S} R_g ) )^{1/N_r},
// R_g = prod_{w | g} prod_j |z_j - w| = ( |Res(Q_rem, h_m)| / L^{deg h_m} )^2,  e_g = phi(m),
// C_g = prod_{w|g} |w-1|^is_A |w+1|^delta prod_{w' in W_S, w' != w} |w - w'|.
// Coprimality gives R_g >= L^{-phi(m)} for every m in F (nonzero integer resultant).
int smode=0, sm_nS=0, sm_S_[8], sm_nF=0, sm_F_[8], sm_FinS_[8];
int sm_isA=0, sm_delta=0, sm_tfull=0, sm_dfull=0, sm_vns=-1, sm_vF_[8], sm_e_[8], sm_ny_[8];
long long sm_e1S=0;
double sm_hS0=1.0, sm_hS4=1.0, sm_remc=0.0, sm_qF=0.5, sm_sreq0=0.0;
double sm_rhomin_[8], sm_a_[8], sm_yw_[8][16], sm_mult_[8], sm_cm1=1.0, sm_cp1=1.0;
long long sm_prunes=0, sm_leaf_rej=0;
int par_B0=0;   // mod-2 theorem filters active (standalone B0 on the full Q)

// vb_prepare with every __int128 operation overflow-checked. It runs for the whole of a slice where
// the A1B0 cut was switched on (vb_chk), also after an overflow has switched the cut off, so no
// later sibling falls back to unchecked signed arithmetic. Same results as vb_prepare whenever
// nothing overflows: the magnitude estimates reject exactly as there. Any overflow seen, also one
// met before a magnitude estimate rejects, switches the cut off for the rest of the slice (cpc_ovf,
// once per slice), counts cpc_ovf_nodes (every node) and drops the moments at this node (returns 0),
// so neither the cut nor the moment bounds read a wrapped value. It also checks vb_set_moment's later
// steps for every 0 <= |E| <= |Ecap|. Test builds: CPC_TEST_OVF_DEPTH=n reports an overflow at depth n
// after both estimates passed; CPC_TEST_OVF_EST=n reports one at depth n together with an az
// estimate over its threshold (the early-return path).
static inline int vb_overflow(void){
  if(cpc_on){ cpc_on=0; cpc_ovf++; }
  cpc_ovf_nodes++;
  return 0;
}
static int __attribute__((noinline)) vb_prepare_checked(int n, long long Ecap, __int128 *azb, __int128 *sb){
  if(!vb_ok_[n-1] || ipowL_[n] == 0) return 0;
  int ovf=0;
  __int128 az=0, term, x, s;
  long double azm=(long double)Ecap;
  for(int i=0;i<n;i++){
    ovf |= __builtin_mul_overflow(ibinom_[2*(t-i)][n-i], (__int128)E_[i], &term);
    azm += (long double)binom_[2*(t-i)][n-i] * (long double)E_[i];
    if(i&1) ovf |= __builtin_sub_overflow(az, term, &az); else ovf |= __builtin_add_overflow(az, term, &az);
  }
#ifdef CPC_TEST_HOOKS
  if(n==cpc_test_ovf_est()){ ovf=1; azm=1e31L; }
#endif
  if(ovf) return vb_overflow();                     // before the estimate's return, so it is never missed
  if(azm > 1e30L) return 0;
  long double sm = (long double)n * azm * ipowL_ld_[n-1];
  ovf |= __builtin_mul_overflow((__int128)n, az, &x);
  ovf |= __builtin_mul_overflow(x, ipowL_[n-1], &s);
  for(int i=1;i<n;i++){
    long double mg = fabsl(az_ld_[i]) * ipowL_ld_[i-1] * fabsl(sz_ld_[n-i]);
    sm += mg;
    ovf |= __builtin_mul_overflow(AZ_[i], ipowL_[i-1], &x);
    ovf |= __builtin_mul_overflow(x, SZ_[n-i], &x);
    ovf |= __builtin_add_overflow(s, x, &s);
  }
  if(ovf) return vb_overflow();
  if(sm > 1e36L) return 0;
  __int128 nsb, e=(Ecap<0) ? -(__int128)Ecap : (__int128)Ecap, se, y;
  ovf |= __builtin_sub_overflow((__int128)0, s, &nsb);
  ovf |= __builtin_mul_overflow((__int128)n, ipowL_[n-1], &se);
  ovf |= __builtin_mul_overflow(se, e, &se);
  ovf |= __builtin_add_overflow(az, e, &y) | __builtin_sub_overflow(az, e, &y);
  ovf |= __builtin_add_overflow(nsb, se, &y) | __builtin_sub_overflow(nsb, se, &y);
#ifdef CPC_TEST_HOOKS
  if(n==cpc_test_ovf_depth()) ovf=1;
#endif
  if(ovf) return vb_overflow();
  *azb = az; *sb = nsb;
  return 1;
}

// Exact per-node base values with E_n = 0:  A_n = azb + (-1)^n E,  S_n = sb - (-1)^n n L^{n-1} E.
// Returns 1 if usable (no overflow risk for the E range up to Ecap), else 0.
// Order (A.6 review, finding 5): both long double magnitude estimates run first and reject exactly as
// before, because they read no integer product. Only then does the integer arithmetic run, every
// __int128 step overflow-checked; an overflow that the estimates did not foresee (a negative E_[i]
// lowers azm) fails open: return 0, as for a rejecting estimate, so no wrapped value is read and nothing
// is pruned. The AZ_*SZ_ product comes before the ipowL_ factor, so a zero SZ_ cannot overflow it.
// Results are the same whenever nothing overflows. (The vb_chk path above counts an overflow and
// switches the A1B0 cut off instead.)
static inline int vb_prepare(int n, long long Ecap, __int128 *azb, __int128 *sb){
  if(__builtin_expect(a6c_on,0)) a6c_vb_prep++;
  if(__builtin_expect(vb_chk,0)) return vb_prepare_checked(n, Ecap, azb, sb);
  if(!vb_ok_[n-1] || ipowL_[n] == 0) return 0;
  long double azm=(long double)Ecap;
  for(int i=0;i<n;i++) azm += (long double)binom_[2*(t-i)][n-i] * (long double)E_[i];
  if(azm > 1e30L) return 0;
  long double sm = (long double)n * azm * ipowL_ld_[n-1];
  for(int i=1;i<n;i++) sm += fabsl(az_ld_[i]) * ipowL_ld_[i-1] * fabsl(sz_ld_[n-i]);
  if(sm > 1e36L) return 0;
  int ovf=0;
  __int128 az=0, term, x, s, nsb, se, e=(Ecap<0) ? -(__int128)Ecap : (__int128)Ecap, y;
  for(int i=0;i<n;i++){
    ovf |= __builtin_mul_overflow(ibinom_[2*(t-i)][n-i], (__int128)E_[i], &term);
    if(i&1) ovf |= __builtin_sub_overflow(az, term, &az); else ovf |= __builtin_add_overflow(az, term, &az);
  }
  ovf |= __builtin_mul_overflow((__int128)n, az, &x);
  ovf |= __builtin_mul_overflow(x, ipowL_[n-1], &s);
  for(int i=1;i<n;i++){
    ovf |= __builtin_mul_overflow(AZ_[i], SZ_[n-i], &x);     // |x| <= the estimate's term unless a factor is 0
    ovf |= __builtin_mul_overflow(x, ipowL_[i-1], &x);
    ovf |= __builtin_add_overflow(s, x, &s);
  }
  // What vb_set_moment will do for any |E| <= |Ecap| (the checks of vb_prepare_checked).
  ovf |= __builtin_sub_overflow((__int128)0, s, &nsb);
  ovf |= __builtin_mul_overflow((__int128)n, ipowL_[n-1], &se);
  ovf |= __builtin_mul_overflow(se, e, &se);
  ovf |= __builtin_add_overflow(az, e, &y) | __builtin_sub_overflow(az, e, &y);
  ovf |= __builtin_add_overflow(nsb, se, &y) | __builtin_sub_overflow(nsb, se, &y);
  if(ovf) return 0;
  *azb = az; *sb = nsb;
  return 1;
}

// Set level-n exact moment data for candidate E (cheap: 3 integer ops + 1 div).
static inline void vb_set_moment(int n, long long E, __int128 azb, __int128 sb){
  __int128 sE = (__int128)n * ipowL_[n-1] * (__int128)E;
  if(n&1){ AZ_[n] = azb - (__int128)E; SZ_[n] = sb + sE; }
  else   { AZ_[n] = azb + (__int128)E; SZ_[n] = sb - sE; }
  az_ld_[n] = i128_ld(AZ_[n]);
  sz_ld_[n] = i128_ld(SZ_[n]);
  vb_c_[n] = sz_ld_[n] / ipowL_ld_[n];
  vb_ok_[n]=1; tz_ok_[n]=0;
}

// ---- ENUM_Q_TZ_EXACT=1 (off by default): exact re-decision of the Toeplitz rejection ----
// docs/reviews/elbowroom_A6_tz_exact_design.md. vb_levinson's rejection "1 - alpha^2 < -1e-9" rests on an error
// bound that was never derived (docs/reviews/elbowroom_A6_astra_review.md, "Toeplitz feasibility and product").
// With the switch on, that rejection is only a proposal. It prunes when tz_exact_infeasible finds an
// integer vector v with v^T (L^n T_n) v < 0 in exact integer arithmetic, T_n = (c_|i-j|)_{0<=i,j<=n}:
// then T_n is not positive semidefinite, so c_0..c_n are not the moments of any positive measure, and
// no lift has this prefix. v is the rounded floating-point Phi_n; ANY integer v proves the claim, so no
// floating-point value enters the proof. Everything else keeps the node (fail open).
// The power sums are computed again here from E_0..E_n with every __int128 step overflow-checked, and
// compared with the stored AZ_/SZ_, so the certificate does not rest on vb_prepare's unchecked sums.
int tz_exact_on=0;
long long tz_exact_calls=0, tz_exact_confirm=0, tz_exact_keep=0;
long long tz_exact_nonneg=0;    // kept: the exact form was >= 0 (the proposal was not proven)
long long tz_exact_guard=0;     // kept: out of range, overflow, or not finite (nothing was decided)
long long tz_exact_mismatch=0;  // kept: the checked power sums differ from the stored AZ_/SZ_
#define TZX_MAXN 31             // n <= t <= 30
#define TZX_W 7                 // 448-bit accumulators: 32 terms, each below 2^381
// r[0..TZX_W) += a*b*c for three unsigned 128-bit values (schoolbook, 64-bit limbs).
static void tzx_addmul3(unsigned long long *r, unsigned __int128 a, unsigned __int128 b, unsigned __int128 c){
  unsigned long long x[2]={(unsigned long long)a,(unsigned long long)(a>>64)};
  unsigned long long y[2]={(unsigned long long)b,(unsigned long long)(b>>64)};
  unsigned long long z[2]={(unsigned long long)c,(unsigned long long)(c>>64)};
  unsigned long long p[4]={0,0,0,0}, q[6]={0,0,0,0,0,0};
  for(int i=0;i<2;i++){
    unsigned long long carry=0;
    for(int j=0;j<2;j++){
      unsigned __int128 m=(unsigned __int128)x[i]*y[j]+p[i+j]+carry;   // <= 2^128-1
      p[i+j]=(unsigned long long)m; carry=(unsigned long long)(m>>64);
    }
    p[i+2]=carry;
  }
  for(int i=0;i<2;i++){
    unsigned long long carry=0;
    for(int j=0;j<4;j++){
      unsigned __int128 m=(unsigned __int128)z[i]*p[j]+q[i+j]+carry;
      q[i+j]=(unsigned long long)m; carry=(unsigned long long)(m>>64);
    }
    q[i+4]=carry;
  }
  unsigned long long carry=0;
  for(int i=0;i<TZX_W;i++){
    unsigned __int128 m=(unsigned __int128)r[i]+(i<6?q[i]:0)+carry;
    r[i]=(unsigned long long)m; carry=(unsigned long long)(m>>64);
  }
}
static inline unsigned __int128 tzx_abs(__int128 v){ return v<0 ? -(unsigned __int128)v : (unsigned __int128)v; }
// Sign of v^T (L^n T_n) v = sum_{d=0..n} q_d S_d L^{n-d}, with q_0 = sum v_i^2 and
// q_d = 2 sum_i v_i v_{i+d}, for integers |v_i| < 2^60 and exact S_0..S_n. Returns 1 when the form is
// negative (proven: no positive measure has these moments), 0 when it is >= 0, -1 when undecided.
static int tzx_form_negative(int n, const long long *v, const __int128 *S){
  unsigned long long pos[TZX_W]={0}, neg[TZX_W]={0};
  int nz=0;
  for(int i=0;i<=n;i++){
    if(v[i] <= -(1LL<<60) || v[i] >= (1LL<<60)) return -1;
    nz |= (v[i]!=0);
  }
  if(!nz) return -1;
  for(int d=0;d<=n;d++){
    __int128 q=0;                                    // |q| < 32 * 2^120 * 2 = 2^126
    for(int i=0;i+d<=n;i++) q += (__int128)v[i]*(__int128)v[i+d];
    if(d) q *= 2;
    __int128 lp=ipowL_[n-d];
    if(lp <= 0) return -1;
    if(q==0 || S[d]==0) continue;
    tzx_addmul3(((q<0)!=(S[d]<0)) ? neg : pos, tzx_abs(q), tzx_abs(S[d]), (unsigned __int128)lp);
  }
  for(int i=TZX_W-1;i>=0;i--) if(pos[i]!=neg[i]) return pos[i] < neg[i];
  return 0;
}
// Exact power sums S_0..S_n of the level-n prefix from E_0..E_n (elbowroom_A6_astra_review.md, "Proven - moments
// and Toeplitz bounds"):  A_i = sum_{h<=i} (-1)^h E_h C(2(t-h), i-h),
//   S_0 = 2t,  S_m = -m A_m L^{m-1} - sum_{i=1}^{m-1} A_i L^{i-1} S_{m-i}.   Returns 0 on any overflow.
static int tzx_power_sums(int n, __int128 *A, __int128 *S){
  int ovf=0;
  A[0]=(__int128)E_[0]; S[0]=(__int128)2*t;
  for(int m=1;m<=n;m++){
    __int128 a=0, x, s;
    for(int h=0;h<=m;h++){
      ovf |= __builtin_mul_overflow(ibinom_[2*(t-h)][m-h], (__int128)E_[h], &x);
      if(h&1) ovf |= __builtin_sub_overflow(a, x, &a); else ovf |= __builtin_add_overflow(a, x, &a);
    }
    A[m]=a;
    ovf |= __builtin_mul_overflow((__int128)m, a, &x);
    ovf |= __builtin_mul_overflow(x, ipowL_[m-1], &s);
    for(int i=1;i<m;i++){
      ovf |= __builtin_mul_overflow(A[i], ipowL_[i-1], &x);
      ovf |= __builtin_mul_overflow(x, S[m-i], &x);
      ovf |= __builtin_add_overflow(s, x, &s);
    }
    ovf |= __builtin_sub_overflow((__int128)0, s, &S[m]);
    if(ovf) return 0;
  }
  return 1;
}
// Level-n proposal with trial vector w[0..n] (floating-point Phi_n). Returns 1 only when infeasibility
// is proven; every other outcome returns 0 and counts why.
static int __attribute__((noinline)) tz_exact_infeasible(int n, const long double *w){
  __int128 A[TZX_MAXN+1], S[TZX_MAXN+1];
  long long v[TZX_MAXN+1];
  tz_exact_calls++;
  // n > t: tzx_power_sums reads ibinom_[2*(t-h)] for h <= n, which is row -2 or lower once h > t.
  // The recursion stops at level t, so this never happens in the search; fail open if it ever does.
  if(n < 1 || n > TZX_MAXN || n > t || n >= 2*t || t > 30 || L < 1 || E_[0] != (long long)L || ipowL_[n] <= 0){
    tz_exact_guard++; tz_exact_keep++; return 0; }
  if(!tzx_power_sums(n, A, S)){ tz_exact_guard++; tz_exact_keep++; return 0; }
  for(int i=1;i<=n;i++) if(A[i]!=AZ_[i] || S[i]!=SZ_[i]){ tz_exact_mismatch++; tz_exact_keep++; return 0; }
  long double mx=0.0L;
  for(int i=0;i<=n;i++){
    if(!(fabsl(w[i]) <= LDBL_MAX)){ tz_exact_guard++; tz_exact_keep++; return 0; }   // NaN or infinity
    if(fabsl(w[i]) > mx) mx=fabsl(w[i]);
  }
  if(!(mx > 0.0L)){ tz_exact_guard++; tz_exact_keep++; return 0; }
  int sh = 58 - ilogbl(mx);                           // mx * 2^sh < 2^59
  if(sh > 58) sh = 58;
  for(int i=0;i<=n;i++){
    long double y = rintl(ldexpl(w[i], sh));
    if(!(fabsl(y) < 0x1p60L)){ tz_exact_guard++; tz_exact_keep++; return 0; }
    v[i] = (long long)y;
  }
  int r = tzx_form_negative(n, v, S);
  if(r == 1){ tz_exact_confirm++; return 1; }
  if(r == 0) tz_exact_nonneg++; else tz_exact_guard++;
  tz_exact_keep++;
  return 0;
}

// Run level-n Levinson step (only called if Energy-LP did not already prune E).
// Returns 0 ok, 1 Toeplitz-infeasible.
static int a6c_tz_e1_infeasible(int n, const long double *w);
static inline int vb_levinson(int n){
  int k=n-1;
  if(!tz_ok_[k]) return 0;
  long double num=0.0L;
  for(int i=0;i<=k;i++) num += vb_phi_[k][i]*vb_c_[i+1];
  long double al = num / vb_beta_[k];
  long double om = 1.0L - al*al;
  // Numerical policy (long double, |phi_{k,i}| <= C(k,i), |c_i| <= 2t, beta_k >= 1e-3*2t):
  // |alpha error| < 1e-10.  alpha^2 > 1 + 1e-9 is a rigorous infeasibility certificate;
  // 1 - alpha^2 < 1e-3 (near-singular Toeplitz) switches the Levinson-based bounds off
  // for the subtree instead of trusting ill-conditioned logs.
  // (docs/reviews/elbowroom_A6_astra_review.md: that error bound is not derived. ENUM_Q_TZ_EXACT=1 prunes
  // here only on an exact certificate and otherwise keeps the node with the Levinson bounds off.)
  if(om < -1e-9L){
    if(__builtin_expect(a6c_on,0)){
      long double w[64];
      w[0] = 0.0L;
      for(int i=0;i<=k;i++) w[i+1] = vb_phi_[k][i];
      for(int i=0;i<=k;i++) w[i] -= al * vb_phi_[k][k-i];
      w[n] = 1.0L;                                      // guaranteed monic; never read unpopulated vb_phi_[n]
      return a6c_tz_e1_infeasible(n, w);                // 0: undecided, tz_ok_[n] stays 0
    }
    if(__builtin_expect(!tz_exact_on,1)) return 1;
    long double w[64];
    w[0] = 0.0L;
    for(int i=0;i<=k;i++) w[i+1] = vb_phi_[k][i];
    for(int i=0;i<=k;i++) w[i] -= al * vb_phi_[k][k-i];
    return tz_exact_infeasible(n, w);                 // 0: undecided, tz_ok_[n] stays 0
  }
  if(om < 1e-3L) return 0;
  long double opl = (k&1) ? (1.0L - al) : (1.0L + al);  // 1 + (-1)^k alpha
  long double omn = 1.0L - al;
  vb_phi_[n][0] = 0.0L;
  for(int i=0;i<=k;i++) vb_phi_[n][i+1] = vb_phi_[k][i];
  for(int i=0;i<=k;i++) vb_phi_[n][i] -= al * vb_phi_[k][k-i];
  vb_beta_[n] = vb_beta_[k]*om;
  vb_sD_[n] = vb_sD_[k] + (long double)(2*t-1-k)*logl(om);
  vb_s0_[n] = vb_s0_[k] + logl(opl);
  vb_s4_[n] = vb_s4_[k] + logl(omn);
  tz_ok_[n] = (vb_beta_[n] >= 1e-3L*(2.0L*t));
  return 0;
}

/* === WS-T BEGIN === */
/* Step 3b Wave 2A: Certified Toeplitz E1-E3 + cold 448-bit fallback + lazy M1 tightening. */
static inline int a6c_exact_oo(int dl, int ia, int k);
static inline a6_cert_outcome_t a6c_req_with_extras(
    int ia, int dl, double Q0_hi, int hq0, double Q4_hi, int hq4, double *req_lo_out);

typedef struct {
  int valid;
  uint64_t slice_gen, prefix_gen;
  int n, J_pref, Ns;
  double acc_pref;          /* outward sum log_up(Ns) + sum_{j=1..J_pref} log_up(beta_hi_j) */
  double last_lg_pref;      /* log_up(beta_hi_{J_pref}) */
  long double phi[20];      /* heuristic monic trial poly of degree J_pref */
  long double beta;         /* heuristic Levinson beta_{J_pref} */
  __int128 S_pref[20];      /* exact shifted/unshifted moments S'_0..S'_{n-1} */
  long double c_pref[20];   /* S_pref[d] / ipowL_ld[d] */
} a6c_tz_pref_t;

typedef struct {
  int valid;
  uint64_t slice_gen, prefix_gen, cand_gen;
  int n, ok;
  double ld0_hi;            /* cached unshifted log det T_{N-1} upper bound */
} a6c_tz_cand0_t;

static a6c_tz_pref_t a6c_tz_pref[32][4];
static a6c_tz_cand0_t a6c_tz_cand0;

static long long a6c_e1_tfast_kills = 0;
static long long a6c_e1_448_calls = 0;
static long long a6c_e1_448_kills = 0;
static long long a6c_e23_prunes = 0;
static long long a6c_e23_448_calls = 0;
static long long a6c_e23_guard = 0;
static long long a6c_m1_toep_tight_calls = 0;
static long long a6c_m1_toep_tight_prunes = 0;

static void a6c_t_invalidate(void){
  for(int i=0;i<32;i++)
    for(int k=0;k<4;k++)
      a6c_tz_pref[i][k].valid = 0;
  a6c_tz_cand0.valid = 0;
}

static void a6c_t_print_stats(void){
  fprintf(stderr,
    " a6c_e1_tfast_kills=%lld a6c_e1_448_calls=%lld a6c_e1_448_kills=%lld"
    " a6c_e23_prunes=%lld a6c_e23_448_calls=%lld a6c_e23_guard=%lld"
    " a6c_m1_toep_tight_calls=%lld a6c_m1_toep_tight_prunes=%lld",
    a6c_e1_tfast_kills, a6c_e1_448_calls, a6c_e1_448_kills,
    a6c_e23_prunes, a6c_e23_448_calls, a6c_e23_guard,
    a6c_m1_toep_tight_calls, a6c_m1_toep_tight_prunes);
}

/* Exact shifted/unshifted moment S'_d = SZ_[d] + oo*L^d (d>=1) or 2t+dl+ia (d==0). */
static inline int a6c_tz_fill_moment(int d, int kind, __int128 *s_out, long double *c_out){
  if(d < 0 || d >= 64 || kind < 0 || kind > 3 || !s_out || !c_out) return 0;
  int ia = (kind >> 1) & 1;
  int dl = kind & 1;
  if(d == 0){
    __int128 s0 = (__int128)(2 * t + dl + ia);
    *s_out = s0;
    *c_out = (long double)(2 * t + dl + ia);
    return 1;
  }
  if(ipowL_[d] <= 0 || !(ipowL_ld_[d] > 0.0L) || !isfinite(ipowL_ld_[d])) return 0;
  __int128 sd = SZ_[d];
  if(kind != 0){
    int oo = a6c_exact_oo(dl, ia, d);
    __int128 off_t = 0;
    if(__builtin_mul_overflow((__int128)oo, ipowL_[d], &off_t)) return 0;
    if(__builtin_add_overflow(sd, off_t, &sd)) return 0;
  }
  long double cd = i128_ld(sd) / ipowL_ld_[d];
  if(!isfinite(cd)) return 0;
  *s_out = sd;
  *c_out = cd;
  return 1;
}

/* E1: Lemma T-fast on local monic w[0..n], then cold 448-bit tz_exact_infeasible fallback. */
static int a6c_tz_e1_infeasible(int n, const long double *w){
  A6C_TIME(e1);
  if(!w || n < 1 || n > 17 || n > t || n >= 2 * t || L < 1 || E_[0] != (long long)L) return 0;
  if(vb_ok_[n] && ipowL_[n] > 0 && ipowL_ld_[n] > 0.0L){
    long double c_hat[20];
    int okc = 1;
    c_hat[0] = (long double)(2 * t);
    for(int d=1; d<=n; d++){
      if(ipowL_[d] <= 0 || !(ipowL_ld_[d] > 0.0L) || !isfinite(ipowL_ld_[d])){ okc = 0; break; }
      c_hat[d] = i128_ld(SZ_[d]) / ipowL_ld_[d];
      if(!isfinite(c_hat[d])){ okc = 0; break; }
    }
    if(okc && w[n] == 1.0L){
      long double q_hi_ld = 0.0L;
      double dummy = 0.0;
      a6_cert_outcome_t o = a6_cert_tfast_eval(n, w, c_hat, &q_hi_ld, &dummy);
      if(o == A6_CERT_DEAD){
        a6c_e1_tfast_kills++;
        return 1;
      }
    }
  }
  a6c_e1_448_calls++;
  int kill = tz_exact_infeasible(n, w);
  if(kill) a6c_e1_448_kills++;
  return kill;
}

/* Convert unsigned 448-bit integer (little-endian 64-bit limbs) into outward x87 interval. */
static inline a6_iv_t a6c_tzx_u448_iv(const unsigned long long *mag){
  const a6_iv_t s64 = a6_iv_pt(0x1p64L);
  a6_iv_t acc = a6_iv_pt(0.0L);
  for(int i=TZX_W-1; i>=0; i--){
    acc = a6_iv_add(a6_iv_mul(acc, s64), a6_iv_pt((long double)mag[i]));
  }
  return acc;
}

/* Exact 448-bit upper bound on normalized monic Toeplitz form (v/v[j])^T T_j (v/v[j]). */
static int a6c_tzx_form_hi(int j, const long long *v, const __int128 *S, long double *hi){
  if(!v || !S || !hi || j < 1 || j > TZX_MAXN || j >= 64) return 0;
  if(v[j] == 0) return 0;
  for(int i=0; i<=j; i++){
    if(v[i] <= -(1LL<<60) || v[i] >= (1LL<<60)) return 0;
  }
  if(ipowL_[j] <= 0) return 0;
  unsigned long long pos[TZX_W] = {0}, neg[TZX_W] = {0};
  for(int d=0; d<=j; d++){
    __int128 q = 0;
    for(int i=0; i+d<=j; i++) q += (__int128)v[i] * (__int128)v[i+d];
    if(d) q *= 2;
    __int128 lp = ipowL_[j-d];
    if(lp <= 0) return 0;
    if(q == 0 || S[d] == 0) continue;
    tzx_addmul3(((q < 0) != (S[d] < 0)) ? neg : pos,
                tzx_abs(q), tzx_abs(S[d]), (unsigned __int128)lp);
  }
  int cmp = 0;
  for(int i=TZX_W-1; i>=0; i--){
    if(pos[i] != neg[i]){ cmp = (pos[i] > neg[i]) ? 1 : -1; break; }
  }
  if(cmp == 0){ *hi = 0.0L; return 1; }
  unsigned long long mag[TZX_W] = {0};
  const unsigned long long *big = (cmp > 0) ? pos : neg;
  const unsigned long long *sml = (cmp > 0) ? neg : pos;
  unsigned long long borrow = 0;
  for(int i=0; i<TZX_W; i++){
    unsigned __int128 sub = (unsigned __int128)sml[i] + borrow;
    if((unsigned __int128)big[i] >= sub){
      mag[i] = (unsigned long long)((unsigned __int128)big[i] - sub);
      borrow = 0;
    } else {
      mag[i] = (unsigned long long)((((unsigned __int128)1) << 64) + (unsigned __int128)big[i] - sub);
      borrow = 1;
    }
  }
  a6_iv_t mag_iv = a6c_tzx_u448_iv(mag);
  a6_iv_t num_iv = (cmp < 0) ? a6_iv_neg(mag_iv) : mag_iv;
  a6_iv_t vj_iv = a6_iv_i128((__int128)v[j]);
  a6_iv_t den_iv = a6_iv_mul(a6_iv_sqr(vj_iv), a6_iv_i128(ipowL_[j]));
  a6_iv_t q_iv = a6_iv_div_pos(num_iv, den_iv);
  if(!a6_iv_ok(q_iv)) return 0;
  *hi = q_iv.hi;
  return 1;
}

/* Quantize monic long double vector w[0..j] to integers v[0..j] with |v[i]| < 2^59, v[j] != 0. */
static inline int a6c_tz_quantize_monic(int j, const long double *w, long long *v){
  if(!w || !v || j < 1 || j > TZX_MAXN) return 0;
  long double mx = 0.0L;
  for(int i=0; i<=j; i++){
    if(!(fabsl(w[i]) <= LDBL_MAX)) return 0;
    if(fabsl(w[i]) > mx) mx = fabsl(w[i]);
  }
  if(!(mx > 0.0L)) return 0;
  int sh = 58 - ilogbl(mx);
  if(sh > 58) sh = 58;
  for(int i=0; i<=j; i++){
    long double y = rintl(ldexpl(w[i], sh));
    if(!(fabsl(y) < 0x1p60L)) return 0;
    v[i] = (long long)y;
  }
  return (v[j] != 0);
}

/* Cold 448-bit upper bound on log det T_{Ns-1}(S) using degrees 1..min(n, Ns-1). */
static int a6c_tz_logdet_448(int n, const __int128 *S, int Ns, double *out_hi){
  if(!S || !out_hi || n < 1 || n > 17 || Ns < 2 || Ns > 64 || !a6c_logtab.ok) return 0;
  if(S[0] != (__int128)Ns || ipowL_[n] <= 0) return 0;
  long double c[20];
  c[0] = (long double)Ns;
  for(int d=1; d<=n; d++){
    if(ipowL_[d] <= 0 || !(ipowL_ld_[d] > 0.0L) || !isfinite(ipowL_ld_[d])) return 0;
    c[d] = i128_ld(S[d]) / ipowL_ld_[d];
    if(!isfinite(c[d])) return 0;
  }
  double lg_lo = 0.0, lg_hi = 0.0;
  if(!a6_cert_log_bounds(&a6c_logtab, (double)Ns, &lg_lo, &lg_hi)) return 0;
  double acc = lg_hi, last_lg = lg_hi;
  long double phi[20];
  phi[0] = 1.0L;
  long double beta = (long double)Ns;
  int J = (n < Ns - 1) ? n : (Ns - 1);
  int J_ok = 0;
  for(int j=1; j<=J; j++){
    if(!isfinite(beta) || !(beta > 0.0L)) break;
    long double num = 0.0L;
    for(int i=0; i<j; i++) num += phi[i] * c[i+1];
    long double al = num / beta;
    if(!isfinite(al) || fabsl(al) > 1.0L - 1e-15L) break;
    long double w[20];
    w[0] = 0.0L;
    for(int i=0; i<j; i++) w[i+1] = phi[i];
    for(int i=0; i<j; i++) w[i] -= al * phi[j-1-i];
    w[j] = 1.0L;
    long long v[20];
    if(!a6c_tz_quantize_monic(j, w, v)) break;
    long double q_hi = 0.0L;
    if(!a6c_tzx_form_hi(j, v, S, &q_hi) || !isfinite(q_hi) || !(q_hi > 0.0L)) break;
    double bd = (double)q_hi;
    if(!isfinite(bd)) break;
    double beta_hi_d = a6_cert_out_up(bd);
    if(!isfinite(beta_hi_d) || beta_hi_d <= 0.0 || beta_hi_d > A6_CERT_MAX_ARG) break;
    if(!a6_cert_log_bounds(&a6c_logtab, beta_hi_d, &lg_lo, &lg_hi)) break;
    double next_acc = a6_cert_add_hi(acc, lg_hi);
    if(!isfinite(next_acc)) break;
    acc = next_acc;
    last_lg = lg_hi;
    J_ok = j;
    for(int i=0; i<=j; i++) phi[i] = w[i];
    beta = beta * (1.0L - al * al);
  }
  if(J_ok < 1) return 0;
  double rem = (double)(Ns - 1 - J_ok);
  double out = (rem > 0.0) ? a6_cert_add_hi(acc, a6_cert_mul_hi(rem, last_lg)) : acc;
  if(!isfinite(out)) return 0;
  *out_hi = out;
  return 1;
}

/* Build/reuse prefix cache for degrees 1..n-1 of (n, kind) under current (slice_gen, prefix_gen[n]). */
static int a6c_tz_ensure_pref(int n, int kind){
  if(n < 1 || n > 17 || n > t || kind < 0 || kind > 3 || !a6c_logtab.ok) return 0;
  a6c_tz_pref_t *p = &a6c_tz_pref[n][kind];
  if(p->valid && p->slice_gen == a6c_slice_gen && p->prefix_gen == a6c_prefix_gen[n]
     && p->n == n){
    return (p->J_pref >= 0);
  }
  A6C_COUNT(tz_pref_builds);
  p->valid = 0;
  p->slice_gen = a6c_slice_gen;
  p->prefix_gen = a6c_prefix_gen[n];
  p->n = n;
  p->J_pref = -1;
  int ia = (kind >> 1) & 1;
  int dl = kind & 1;
  int Ns = 2 * t + dl + ia;
  p->Ns = Ns;
  if(Ns < 2 || Ns > 64) return 0;
  for(int d=0; d<n; d++){
    if(!a6c_tz_fill_moment(d, kind, &p->S_pref[d], &p->c_pref[d])) return 0;
  }
  double lg_lo = 0.0, lg_hi = 0.0;
  if(!a6_cert_log_bounds(&a6c_logtab, (double)Ns, &lg_lo, &lg_hi)) return 0;
  double acc = lg_hi, last_lg = lg_hi;
  long double phi[20];
  phi[0] = 1.0L;
  long double beta = (long double)Ns;
  int J_ok = 0;
  for(int j=1; j<n && j<Ns; j++){
    if(!isfinite(beta) || !(beta > 0.0L)) break;
    long double num = 0.0L;
    for(int i=0; i<j; i++) num += phi[i] * p->c_pref[i+1];
    long double al = num / beta;
    if(!isfinite(al) || fabsl(al) > 1.0L - 1e-12L) break;
    long double w[20];
    w[0] = 0.0L;
    for(int i=0; i<j; i++) w[i+1] = phi[i];
    for(int i=0; i<j; i++) w[i] -= al * phi[j-1-i];
    w[j] = 1.0L;
    long double q_hi_ld = 0.0L;
    double beta_hi_d = 0.0;
    a6_cert_outcome_t o = a6_cert_tfast_eval(j, w, p->c_pref, &q_hi_ld, &beta_hi_d);
    if(o != A6_CERT_ALIVE) break;
    if(!a6_cert_log_bounds(&a6c_logtab, beta_hi_d, &lg_lo, &lg_hi)) break;
    double next_acc = a6_cert_add_hi(acc, lg_hi);
    if(!isfinite(next_acc)) break;
    acc = next_acc;
    last_lg = lg_hi;
    J_ok = j;
    for(int i=0; i<=j; i++) phi[i] = w[i];
    beta = beta * (1.0L - al * al);
  }
  p->J_pref = J_ok;
  p->acc_pref = acc;
  p->last_lg_pref = last_lg;
  for(int i=0; i<=J_ok; i++) p->phi[i] = phi[i];
  p->beta = beta;
  p->valid = 1;
  return 1;
}

/* Certified upper bound on log det T_{Ns-1} using prefix cache + 1 Lemma T-fast step at degree n. */
static int a6c_tz_logdet_hi(int n, int kind, double *out_hi){
  if(!out_hi || n < 1 || n > 17 || n > t || kind < 0 || kind > 3 || !a6c_logtab.ok) return 0;
  if(!vb_ok_[n] || E_[0] != (long long)L) return 0;
  if(!a6c_tz_ensure_pref(n, kind)) return 0;
  a6c_tz_pref_t *p = &a6c_tz_pref[n][kind];
  int Ns = p->Ns;
  if(p->J_pref == n - 1 && n < Ns){
    __int128 s_n = 0;
    long double c_n = 0.0L;
    if(a6c_tz_fill_moment(n, kind, &s_n, &c_n)){
      long double c_full[20];
      for(int d=0; d<n; d++) c_full[d] = p->c_pref[d];
      c_full[n] = c_n;
      if(isfinite(p->beta) && p->beta > 0.0L){
        long double num = 0.0L;
        for(int i=0; i<n; i++) num += p->phi[i] * c_full[i+1];
        long double al = num / p->beta;
        if(isfinite(al) && fabsl(al) <= 1.0L - 1e-12L){
          long double w[20];
          w[0] = 0.0L;
          for(int i=0; i<n; i++) w[i+1] = p->phi[i];
          for(int i=0; i<n; i++) w[i] -= al * p->phi[n-1-i];
          w[n] = 1.0L;
          long double q_hi_ld = 0.0L;
          double beta_hi_d = 0.0;
          a6_cert_outcome_t o = a6_cert_tfast_eval(n, w, c_full, &q_hi_ld, &beta_hi_d);
          double lg_lo = 0.0, lg_hi = 0.0;
          if(o == A6_CERT_ALIVE && a6_cert_log_bounds(&a6c_logtab, beta_hi_d, &lg_lo, &lg_hi)){
            double acc = a6_cert_add_hi(p->acc_pref, lg_hi);
            double rem = (double)(Ns - 1 - n);
            double out = (rem > 0.0) ? a6_cert_add_hi(acc, a6_cert_mul_hi(rem, lg_hi)) : acc;
            if(isfinite(out)){
              *out_hi = out;
              return 1;
            }
          }
        }
      }
      /* Cold 448-bit fallback when Lemma T-fast step at degree n returned UND/DEAD or guard. */
      __int128 S_full[20];
      for(int d=0; d<n; d++) S_full[d] = p->S_pref[d];
      S_full[n] = s_n;
      a6c_e23_448_calls++;
      if(a6c_tz_logdet_448(n, S_full, Ns, out_hi)) return 1;
    }
  }
  /* Sound monotonic tail fallback from cached prefix if J_pref >= 1. */
  if(p->J_pref >= 1){
    double rem = (double)(Ns - 1 - p->J_pref);
    double out = (rem > 0.0) ? a6_cert_add_hi(p->acc_pref, a6_cert_mul_hi(rem, p->last_lg_pref)) : p->acc_pref;
    if(isfinite(out)){
      *out_hi = out;
      return 1;
    }
  }
  /* Last-resort cold 448-bit fallback from exact moments 0..n. */
  __int128 S_full[20];
  long double c_tmp = 0.0L;
  for(int d=0; d<=n; d++){
    if(!a6c_tz_fill_moment(d, kind, &S_full[d], &c_tmp)) return 0;
  }
  a6c_e23_448_calls++;
  return a6c_tz_logdet_448(n, S_full, Ns, out_hi);
}

/* E2 Split + E3 Added-Atom Joint Identity upper bound on log D_{ia,dl}. */
static int a6c_toep_logD_hi(int n, int ia, int dl, double *logD_hi_out){
  if(!logD_hi_out || n < 1 || n > 17 || ia < 0 || ia > 1 || dl < 0 || dl > 1) return 0;
  if(!a6c_slice.valid || a6c_slice.gen != a6c_slice_gen || a6c_cand.cand_gen != a6c_cand_gen) return 0;
  if(!vb_ok_[n] || E_[0] != (long long)L || ipowL_[n] <= 0) return 0;
  double ld0_hi = 0.0;
  int have_ld0 = 0;
  if(a6c_tz_cand0.valid && a6c_tz_cand0.slice_gen == a6c_slice_gen
     && a6c_tz_cand0.prefix_gen == a6c_prefix_gen[n]
     && a6c_tz_cand0.cand_gen == a6c_cand_gen
     && a6c_tz_cand0.n == n){
    have_ld0 = a6c_tz_cand0.ok;
    ld0_hi = a6c_tz_cand0.ld0_hi;
  } else {
    have_ld0 = a6c_tz_logdet_hi(n, 0, &ld0_hi) && isfinite(ld0_hi);
    a6c_tz_cand0.valid = 1;
    a6c_tz_cand0.slice_gen = a6c_slice_gen;
    a6c_tz_cand0.prefix_gen = a6c_prefix_gen[n];
    a6c_tz_cand0.cand_gen = a6c_cand_gen;
    a6c_tz_cand0.n = n;
    a6c_tz_cand0.ok = have_ld0;
    a6c_tz_cand0.ld0_hi = have_ld0 ? ld0_hi : 0.0;
  }
  if(!have_ld0 || !isfinite(ld0_hi)) return 0;

  double best = 0.0;
  int have_best = 0;
  /* E2 Split bound (requires hq0 when dl, hq4 when ia). */
  {
    int ok_s = 1;
    double s = ld0_hi;
    if(dl){
      double lo = 0.0, hi = 0.0;
      if(!a6c_cand.hq0 || !isfinite(a6c_cand.Q0_hi) || a6c_cand.Q0_hi <= 0.0
         || !a6_cert_log_bounds(&a6c_logtab, a6c_cand.Q0_hi, &lo, &hi)) ok_s = 0;
      else s = a6_cert_add_hi(s, a6_cert_sub_hi(hi, a6c_logL_lo_d));
    }
    if(ok_s && ia){
      double lo = 0.0, hi = 0.0;
      if(!a6c_cand.hq4 || !isfinite(a6c_cand.Q4_hi) || a6c_cand.Q4_hi <= 0.0
         || !a6_cert_log_bounds(&a6c_logtab, a6c_cand.Q4_hi, &lo, &hi)) ok_s = 0;
      else s = a6_cert_add_hi(s, a6_cert_sub_hi(hi, a6c_logL_lo_d));
    }
    if(ok_s && isfinite(s)){
      best = s;
      have_best = 1;
    }
  }
  /* E3 Added-Atom Joint Identity (with -ln(2) when ia && dl). */
  int kind = (ia << 1) | dl;
  if(kind != 0){
    double ld1_hi = 0.0;
    if(a6c_tz_logdet_hi(n, kind, &ld1_hi) && isfinite(ld1_hi)){
      double jt = a6_cert_mul_hi(0.5, a6_cert_add_hi(ld0_hi, ld1_hi));
      if(dl && ia){
        double ln2_lo = a6_iv_to_d_lo(a6c_ln2);
        jt = isfinite(ln2_lo) ? a6_cert_sub_hi(jt, ln2_lo) : NAN;
      }
      if(isfinite(jt)){
        if(!have_best || jt < best){
          best = jt;
          have_best = 1;
        }
      }
    }
  }
  if(!have_best || !isfinite(best)) return 0;
  *logD_hi_out = best;
  return 1;
}

static int a6c_toep_mode_prune(int n){
  A6C_TIME(toep);
  if(!a6c_slice.valid || a6c_slice.gen != a6c_slice_gen || a6c_cand.cand_gen != a6c_cand_gen){
    a6c_e23_guard++;
    return 0;
  }
  if(mode == MODE_B0 || mode == MODE_A0 || mode == MODE_A1 || mode == MODE_B1){
    int ia = (mode == MODE_A0 || mode == MODE_A1);
    int dl = (mode == MODE_A1 || mode == MODE_B1);
    uint8_t bit = (uint8_t)(1u << ((ia << 1) | dl));
    a6c_cand.toep_tried_mask |= bit;
    double lD = 0.0;
    if(!a6c_toep_logD_hi(n, ia, dl, &lD)) return 0;
    if(!a6c_cand.have_logD || lD < a6c_cand.logD_hi){
      a6c_cand.logD_hi = lD;
      a6c_cand.have_logD = 1;
    }
    double req_lo = 0.0;
    a6_cert_outcome_t ro = a6c_req_with_extras(ia, dl, a6c_cand.Q0_hi, a6c_cand.hq0,
                                               a6c_cand.Q4_hi, a6c_cand.hq4, &req_lo);
    if(ro == A6_CERT_DEAD || (ro == A6_CERT_ALIVE && a6c_cand.logD_hi < req_lo)){
      a6c_e23_prunes++;
      return 1;
    }
    if(ro == A6_CERT_UND) a6c_e23_guard++;
    return 0;
  }
  /* MODE_A1B0 (unmasked) */
  a6c_cand.toep_tried_mask |= (uint8_t)((1u << 3) | (1u << 0));
  double lDA = 0.0, lDB = 0.0;
  int okA = a6c_toep_logD_hi(n, 1, 1, &lDA);
  int okB = a6c_toep_logD_hi(n, 0, 0, &lDB);
  if(okA && (!a6c_cand.have_logD_A1 || lDA < a6c_cand.logD_hi_A1)){
    a6c_cand.logD_hi_A1 = lDA;
    a6c_cand.have_logD_A1 = 1;
  }
  if(okB && (!a6c_cand.have_logD_B0 || lDB < a6c_cand.logD_hi_B0)){
    a6c_cand.logD_hi_B0 = lDB;
    a6c_cand.have_logD_B0 = 1;
  }
  double reqA = 0.0, reqB = 0.0;
  a6_cert_outcome_t roA = a6c_req_with_extras(1, 1, a6c_cand.Q0_hi, a6c_cand.hq0,
                                              a6c_cand.Q4_hi, a6c_cand.hq4, &reqA);
  a6_cert_outcome_t roB = a6c_req_with_extras(0, 0, a6c_cand.Q0_hi, a6c_cand.hq0,
                                              a6c_cand.Q4_hi, a6c_cand.hq4, &reqB);
  int deadA = (roA == A6_CERT_DEAD || (roA == A6_CERT_ALIVE && a6c_cand.have_logD_A1 && a6c_cand.logD_hi_A1 < reqA));
  int deadB = (roB == A6_CERT_DEAD || (roB == A6_CERT_ALIVE && a6c_cand.have_logD_B0 && a6c_cand.logD_hi_B0 < reqB));
  if(roA == A6_CERT_UND || roB == A6_CERT_UND) a6c_e23_guard++;
  if(deadA && deadB){
    a6c_e23_prunes++;
    return 1;
  }
  return 0;
}

static int a6c_toep_a1b0_alive(int n, int *mask_io, int do_a1, int do_b0){
  A6C_TIME(toep);
  if(!mask_io || !a6c_slice.valid || a6c_slice.gen != a6c_slice_gen || a6c_cand.cand_gen != a6c_cand_gen){
    a6c_e23_guard++;
    return 0;
  }
  int cm = *mask_io;
  if((cm & ALIVE_A1) && do_a1){
    a6c_cand.toep_tried_mask |= (uint8_t)(1u << 3);
    double lDA = 0.0;
    if(a6c_toep_logD_hi(n, 1, 1, &lDA)){
      if(!a6c_cand.have_logD_A1 || lDA < a6c_cand.logD_hi_A1){
        a6c_cand.logD_hi_A1 = lDA;
        a6c_cand.have_logD_A1 = 1;
      }
      double reqA = 0.0;
      a6_cert_outcome_t roA = a6c_req_with_extras(1, 1, a6c_cand.Q0_hi, a6c_cand.hq0,
                                                  a6c_cand.Q4_hi, a6c_cand.hq4, &reqA);
      if(roA == A6_CERT_DEAD || (roA == A6_CERT_ALIVE && a6c_cand.logD_hi_A1 < reqA))
        cm &= ~ALIVE_A1;
      else if(roA == A6_CERT_UND)
        a6c_e23_guard++;
    }
  }
  if((cm & ALIVE_B0) && do_b0){
    a6c_cand.toep_tried_mask |= (uint8_t)(1u << 0);
    double lDB = 0.0;
    if(a6c_toep_logD_hi(n, 0, 0, &lDB)){
      if(!a6c_cand.have_logD_B0 || lDB < a6c_cand.logD_hi_B0){
        a6c_cand.logD_hi_B0 = lDB;
        a6c_cand.have_logD_B0 = 1;
      }
      double reqB = 0.0;
      a6_cert_outcome_t roB = a6c_req_with_extras(0, 0, a6c_cand.Q0_hi, a6c_cand.hq0,
                                                  a6c_cand.Q4_hi, a6c_cand.hq4, &reqB);
      if(roB == A6_CERT_DEAD || (roB == A6_CERT_ALIVE && a6c_cand.logD_hi_B0 < reqB))
        cm &= ~ALIVE_B0;
      else if(roB == A6_CERT_UND)
        a6c_e23_guard++;
    }
  }
  *mask_io = cm;
  if(cm == 0){
    a6c_e23_prunes++;
    return 1;
  }
  return 0;
}

/* Lazy M1 tightening: runs Toeplitz only if M1 survived on energy-only logD and Toeplitz was skipped. */
static int a6c_toep_tighten_cand(int n, int ia, int dl, double *logD_io){
  A6C_TIME(toep);
  if(!logD_io || !isfinite(*logD_io)) return 0;
  uint8_t bit = (uint8_t)(1u << ((ia << 1) | dl));
  if((a6c_cand.toep_tried_mask & bit) || !tz_ok_[n]) return 0;
  a6c_cand.toep_tried_mask |= bit;
  a6c_m1_toep_tight_calls++;
  double lD = 0.0;
  if(!a6c_toep_logD_hi(n, ia, dl, &lD) || !isfinite(lD)) return 0;
  if(lD < *logD_io){
    *logD_io = lD;
    return 1;
  }
  return 0;
}
/* === WS-T END === */

/* === a6c E10/E4/E5 certified bank, slice, point prunes & range cuts === */
/* Exact half-integer offset 2 * off_{dl,ia}(k) for non-S modes (never cosl, V258). */
static inline int a6c_exact_oo(int dl, int ia, int k){
  return (ia ? 1 : 0) + (dl ? ((k & 1) ? -1 : 1) : 0);
}
static inline double a6c_exact_off(int dl, int ia, int k){
  return 0.5 * (double)a6c_exact_oo(dl, ia, k);
}
static inline uint64_t a6c_bump_gen(uint64_t *g){
  uint64_t next = *g + 1;
  if(next == 0){
    next = 1;
    a6c_slice.valid = 0;
    for(int i=0;i<64;i++) a6c_T_valid_mask[i] = 0;
    a6c_t_invalidate();
    a6c_l_invalidate();
    a6c_b_invalidate();
  }
  *g = next;
  return next;
}
/* Slice-keyed req0 accessor (ASTRA V209): never read without valid & matching gen. */
static inline int a6c_get_req0_lo(int ia, int dl, double *out){
  if(ia < 0 || ia > 1 || dl < 0 || dl > 1 || !out) return 0;
  if(!a6c_slice.valid || a6c_slice.gen != a6c_slice_gen){
    a6c_slice_guard++;
    return 0;
  }
  double r = a6c_slice.req0_lo_ia_dl[ia][dl];
  if(!isfinite(r)){
    a6c_slice_guard++;
    return 0;
  }
  *out = r;
  return 1;
}
static inline int a6c_get_const_hi(int b, int ia, int dl, double *out){
  if(b < 0 || b >= ck_nb || b >= CKB || ia < 0 || ia > 1 || dl < 0 || dl > 1 || !out) return 0;
  if(!a6c_mem[b].ok) return 0;
  double c = a6c_const_hi_dl_ia[dl][ia][b];
  if(!isfinite(c)) return 0;
  *out = c;
  return 1;
}
/* x87 outward-interval certification of the Cohn-Kumar bank (never touches a6c_slice.req0). */
static int a6c_bank_init(void){
  a6c_mem0_is_2t = 0;
  memset(a6c_mem, 0, sizeof(a6c_mem));
  memset(a6c_w_lo_d, 0, sizeof(a6c_w_lo_d));
  memset(a6c_const_hi_dl_ia, 0, sizeof(a6c_const_hi_dl_ia));
  memset(a6c_w0_lo_d, 0, sizeof(a6c_w0_lo_d));
  memset(a6c_w0_hi_d, 0, sizeof(a6c_w0_hi_d));
  if(!a6_cert_init_consts(&a6c_ln2, &a6c_pi)) return 0;
  a6c_logL = a6_iv_log(a6c_ln2, a6_iv_pt((long double)L));
  a6c_logL_lo_d = a6_iv_to_d_lo(a6c_logL);
  a6c_logL_hi_d = a6_iv_to_d_hi(a6c_logL);
  if(!a6_iv_ok(a6c_logL) || !isfinite(a6c_logL_lo_d) || !isfinite(a6c_logL_hi_d)) return 0;
  for(int i=0;i<64;i++){
    a6c_ipL[i] = (ipowL_[i] > 0) ? a6_iv_i128(ipowL_[i]) : a6_iv_bad();
  }
  int valid_members = 0;
  int N = 2 * t;
  for(int b=0; b<ck_nb && b<CKB; b++){
    int M = ck_M_[b];
    if(M < 3 || M > 500) continue;
    a6_iv_t lg_iv[512];
    int okb = 1;
    for(int m=1; m<M; m++){
      /* 2 sin(pi m / M) = 2 cos(pi (M - 2m) / (2M)) */
      a6_iv_t s = a6_iv_cospi(a6c_pi, (long long)M - 2LL * m, 2LL * M);
      a6_iv_t ts = a6_iv_mul(a6_iv_pt(2.0L), s);
      if(!a6_iv_ok(ts) || ts.lo <= 0.0L){ okb = 0; break; }
      lg_iv[m] = a6_iv_log(a6c_ln2, ts);
      if(!a6_iv_ok(lg_iv[m])){ okb = 0; break; }
    }
    if(!okb) continue;
    a6_iv_t G1 = a6_iv_pt(0.0L);
    for(int m=1; m<M; m++){
      a6_iv_t c = a6_iv_cospi(a6c_pi, 2LL * m, (long long)M);
      G1 = a6_iv_add(G1, a6_iv_mul(c, lg_iv[m]));
    }
    a6_iv_t halfM = a6_iv_pt(0.5L * (long double)M);
    a6_iv_t v0_iv = a6_iv_sub(a6_iv_sub(a6_iv_pt(1.0L), halfM), G1);
    a6_iv_t logM_iv = a6_iv_log(a6c_ln2, a6_iv_pt((long double)M));
    a6_iv_t kap0_iv = a6_iv_div_pos(a6_iv_add(v0_iv, logM_iv), a6_iv_pt((long double)M));
    if(!a6_iv_ok(v0_iv) || !a6_iv_ok(kap0_iv)) continue;
    a6_iv_t M2_inv_2 = a6_iv_div_pos(a6_iv_pt(2.0L), a6_iv_sqr(a6_iv_pt((long double)M)));
    a6_iv_t kap_all[512];
    for(int k=1; k<M; k++){
      a6_iv_t Gk = a6_iv_pt(0.0L);
      for(int m=1; m<M; m++){
        long long km = ((long long)k * m) % M;
        a6_iv_t c = a6_iv_cospi(a6c_pi, 2LL * km, (long long)M);
        Gk = a6_iv_add(Gk, a6_iv_mul(c, lg_iv[m]));
      }
      a6_iv_t term = a6_iv_add(a6_iv_mul(a6_iv_pt((long double)(M - k)), a6_iv_add(Gk, v0_iv)),
                               a6_iv_sub(a6_iv_pt((long double)k), halfM));
      kap_all[k] = a6_iv_mul(M2_inv_2, term);
      if(!a6_iv_ok(kap_all[k]) || kap_all[k].hi > 1e-12L){ okb = 0; break; }
    }
    if(!okb) continue;
    a6c_mem_t *mm = &a6c_mem[b];
    mm->M = M;
    mm->kap0_iv = kap0_iv;
    mm->v0_iv = v0_iv;
    for(int k=0; k<64; k++){
      if(k >= 1 && k < M){
        mm->kap_iv[k] = kap_all[k];
        a6_iv_t w_iv = a6_iv_neg(kap_all[k]); /* true w_k = -kap_k >= 0 */
        double whi = a6_iv_to_d_hi(w_iv);
        double wlo = a6_iv_to_d_lo(w_iv);
        if(!isfinite(whi) || !isfinite(wlo)){ okb = 0; break; }
        if(whi < 0.0) whi = 0.0;
        if(wlo < 0.0) wlo = 0.0;
        mm->khi[k] = whi;
        a6c_w_lo_d[k][b] = wlo;
      } else {
        mm->kap_iv[k] = a6_iv_pt(0.0L);
        mm->khi[k] = 0.0;
        a6c_w_lo_d[k][b] = 0.0;
      }
    }
    if(!okb) continue;
    /* Cross term for (dl=1, ia=1): 2 * (0.5 * 0.5) * (kap0 + sum_{k=1}^{M-1} (-1)^k kap_k). */
    a6_iv_t Kv_pi = kap0_iv;
    for(int k=1; k<M; k++){
      Kv_pi = (k & 1) ? a6_iv_sub(Kv_pi, kap_all[k]) : a6_iv_add(Kv_pi, kap_all[k]);
    }
    for(int dl=0; dl<2; dl++){
      for(int ia=0; ia<2; ia++){
        int nq = dl + ia;
        a6_iv_t Nq = a6_iv_pt((long double)N + 0.5L * (long double)nq);
        a6_iv_t Nsq2 = a6_iv_pt((long double)N + 0.25L * (long double)nq);
        a6_iv_t cross = (nq == 2) ? a6_iv_mul(a6_iv_pt(0.5L), Kv_pi) : a6_iv_pt(0.0L);
        a6_iv_t civ = a6_iv_sub(a6_iv_sub(a6_iv_mul(kap0_iv, a6_iv_sqr(Nq)),
                                          a6_iv_mul(Nsq2, v0_iv)),
                                cross);
        double chi = a6_iv_to_d_hi(civ);
        if(!a6_iv_ok(civ) || !isfinite(chi)){ okb = 0; break; }
        mm->const_iv[dl][ia] = civ;
        mm->chi_dl_ia[dl][ia] = chi;
        a6c_const_hi_dl_ia[dl][ia][b] = chi;
      }
      if(!okb) break;
    }
    if(!okb) continue;
    mm->ok = 1;
    valid_members++;
    if(b == 0){
      for(int k=0; k<64; k++){
        a6c_w0_lo_d[k] = a6c_w_lo_d[k][0];
        a6c_w0_hi_d[k] = mm->khi[k];
      }
    }
  }
  a6c_mem0_is_2t = (ck_nb > 0 && a6c_mem[0].ok && ck_M_[0] == 2 * t);
  return valid_members > 0;
}
static inline int a6c_q_lb_lo(__int128 qf, double *out){
  if(qf <= 0 || L <= 0 || t <= 0 || !out) return 0;
  a6_iv_t ratio = a6_iv_div_pos(a6_iv_i128(qf), a6_iv_pt((long double)L));
  a6_iv_t lr = a6_iv_log(a6c_ln2, ratio);
  a6_iv_t ex = a6_iv_div_pos(lr, a6_iv_pt((long double)t));
  double ex_lo = a6_iv_to_d_lo(ex);
  if(!isfinite(ex_lo)) return 0;
  double val = 0.0;
  if(!a6_cert_exp_lo(&a6c_logtab, ex_lo, &val)) return 0;
  if(!isfinite(val) || val < 0.0) return 0;
  *out = val;
  return 1;
}
/* Per-E1-slice certified state (ASTRA V209: req0_lo_ia_dl lives ONLY here, keyed by a6c_slice_gen). */
static int a6c_slice_init(long long E1){
  a6c_slice.valid = 0;
  a6c_bump_gen(&a6c_slice_gen);
  a6c_slice.gen = a6c_slice_gen;
  for(int i=0;i<64;i++){
    a6c_T_valid_mask[i] = 0;
    a6c_EW_ok[i] = 0;
  }
  for(int v=0;v<2;v++) for(int b=0;b<ck_nb && b<CKB;b++) a6c_T_hat[v][0][b] = 0.0;
  a6c_T_valid_mask[0] = 3;
  int is_A = (mode==MODE_A0 || mode==MODE_A1 || mode==MODE_A1B0);
  int dl_s = (mode==MODE_A1 || mode==MODE_B1 || mode==MODE_A1B0) ? 1 : 0;
  __int128 a1 = (__int128)2 * t * L - (__int128)E1 + (__int128)(dl_s ? L : 0);
  __int128 L2 = (__int128)L * (__int128)L;
  __int128 f0num = 2 * a1 - (__int128)2 * (trace_k + (is_A ? 1 : 0)) * L - L2;
  a6c_slice.f0num = f0num;
  if(f0num <= 0) return 0;
  a6_iv_t L2_iv = a6_iv_sqr(a6_iv_pt((long double)L));
  a6_iv_t F0_iv = a6_iv_div_pos(a6_iv_i128(f0num), L2_iv);
  double f0_lo = a6_iv_to_d_lo(F0_iv);
  double f0_hi = a6_iv_to_d_hi(F0_iv);
  if(!a6_iv_ok(F0_iv) || !isfinite(f0_lo) || !isfinite(f0_hi) || f0_lo <= 0.0 || f0_hi <= 0.0)
    return 0;
  a6c_slice.F0_iv = F0_iv;
  a6c_slice.F0_lo_d = f0_lo;
  a6c_slice.F0_hi_d = f0_hi;
  a6_iv_t N_iv = a6_iv_pt((long double)(2 * t));
  for(int ia=0; ia<2; ia++) for(int dl=0; dl<2; dl++){
    int d = 2 * t + dl + (ia ? 3 : 2);
    a6_iv_t r_iv = a6_iv_sub(
        a6_iv_mul(a6_iv_pt((long double)(-(d + 2 * t))), a6c_logL),
        a6_iv_mul(N_iv, a6_iv_log(a6c_ln2, a6_iv_div_pos(F0_iv, N_iv))));
    double rlo = a6_iv_to_d_lo(r_iv);
    a6c_slice.req0_lo_ia_dl[ia][dl] = (a6_iv_ok(r_iv) && isfinite(rlo)) ? rlo : NAN;
  }
  __int128 base_qf = par_B0 ? 2 : 1;
  __int128 q0f = base_qf, q4f = base_qf, qfA = base_qf;
  if(mode==MODE_B1){
    __int128 q = L2 / f0num + 1;
    if(q > q0f) q0f = q;
  } else if(mode==MODE_A0){
    __int128 q = L2 / f0num + 1;
    if(q > q4f) q4f = q;
  } else if(mode==MODE_A1){
    __int128 q = L2 / (2 * f0num) + 1;
    if(q > q0f) q0f = q;
    if(q > q4f) q4f = q;
  } else if(mode==MODE_A1B0){
    __int128 q = L2 / (2 * f0num) + 1;
    qfA = (q > base_qf) ? q : base_qf;
    __int128 qmin = (qfA < 2) ? qfA : 2;
    if(qmin > q0f) q0f = qmin;
    if(qmin > q4f) q4f = qmin;
  }
  a6c_slice.q0_floor = q0f;
  a6c_slice.q4_floor = q4f;
  a6c_slice.qfA = qfA;
  a6c_slice.q_lb_ok[0][0] = a6c_q_lb_lo(q0f, &a6c_slice.q0_lb_lo);
  a6c_slice.q_lb_ok[0][1] = a6c_q_lb_lo(q4f, &a6c_slice.q4_lb_lo);
  if(mode == MODE_A1B0){
    a6c_slice.q_lb_ok[1][0] = a6c_q_lb_lo(qfA, &a6c_slice.q_lb_A1_lo);
    a6c_slice.q_lb_ok[1][1] = a6c_q_lb_lo(2, &a6c_slice.q_lb_B0_lo);
  } else {
    a6c_slice.q_lb_ok[1][0] = 0; a6c_slice.q_lb_A1_lo = 0.0;
    a6c_slice.q_lb_ok[1][1] = 0; a6c_slice.q_lb_B0_lo = 0.0;
  }
  a6c_slice.valid = 1;
  return 1;
}
/* Exact cancellation-free lower bound on (c_n + off_{dl,ia}(n))^2. */
static inline double a6c_x2_lo(int n, int dl, int ia){
  if(n < 1 || n >= 64 || !vb_ok_[n] || ipowL_[n] <= 0 || !a6_iv_ok(a6c_ipL[n])) return 0.0;
  int oo = a6c_exact_oo(dl, ia, n);
  __int128 t1 = 0, t2 = 0, num = 0;
  if(__builtin_mul_overflow((__int128)2, SZ_[n], &t1)) return 0.0;
  if(__builtin_mul_overflow((__int128)oo, ipowL_[n], &t2)) return 0.0;
  if(__builtin_add_overflow(t1, t2, &num)) return 0.0;
  if(num == 0) return 0.0;
  a6_iv_t den = a6_iv_mul(a6_iv_pt(2.0L), a6c_ipL[n]);
  a6_iv_t abs_x = a6_iv_div_pos(a6_iv_i128(num < 0 ? -num : num), den);
  double x_lo = a6_iv_to_d_lo(abs_x);
  if(!isfinite(x_lo) || x_lo <= 0x1p-450) return 0.0;
  double x2 = a6_cert_mul_lo(x_lo, x_lo);
  return (isfinite(x2) && x2 > 0.0) ? a6_cert_dn_k(x2, 8) : 0.0;
}
/* Certified bank level update: populates a6c_T_hat[v][n] and sets bit (1<<v) in a6c_T_valid_mask[n]. */
static inline int a6c_ck_level(int v, int n, int dl, int ia, double *U_hi_out){
  if(v < 0 || v > 1 || n < 1 || n >= 64 || !U_hi_out) return 0;
  if(!(a6c_T_valid_mask[n-1] & (1 << v))) return 0;
  double x2 = a6c_x2_lo(n, dl, ia);
  double best = 1e300;
  int have = 0, ok_min = 1;
  for(int b=0; b<ck_nb && b<CKB; b++){
    if(!a6c_mem[b].ok) continue;
    double c_hi = a6c_const_hi_dl_ia[dl][ia][b];
    double add = a6_cert_mul_lo(a6c_w_lo_d[n][b], x2);
    double t_cur = a6_cert_add_lo(a6c_T_hat[v][n-1][b], add);
    if(!isfinite(t_cur) || t_cur < 0.0){
      a6c_T_hat[v][n][b] = 0.0;
      continue;
    }
    a6c_T_hat[v][n][b] = t_cur;
    double u = a6_cert_bank_u_hi(c_hi, t_cur, n);
    if(!isfinite(u)) continue;
    if(!have){ best = u; have = 1; }
    else best = a6_cert_fmin_checked(best, u, &ok_min);
  }
  if(!have || !ok_min || !isfinite(best)) return 0;
  a6c_T_valid_mask[n] |= (1 << v);
  *U_hi_out = best;
  return 1;
}
/* Checked EW_[n] computation (base_ok is recursion-local from the caller's ew_base loop). */
static inline int a6c_ew_checked(int n, __int128 ew_base_in, int base_ok, long long E, __int128 *out){
  if(n < 1 || n >= 64 || !out) return 0;
  if(n == 1){
    __int128 p = 0, res = 0;
    if(__builtin_mul_overflow((__int128)4 * t, (__int128)L, &p)) return 0;
    if(__builtin_sub_overflow(p, (__int128)E, &res)) return 0;
    *out = res;
    a6c_EW_ok[1] = 1;
    return 1;
  }
  if(!base_ok){ a6c_EW_ok[n] = 0; return 0; }
  __int128 res = 0;
  int ovf = (n & 1) ? __builtin_sub_overflow(ew_base_in, (__int128)E, &res)
                    : __builtin_add_overflow(ew_base_in, (__int128)E, &res);
  if(ovf){ a6c_EW_ok[n] = 0; return 0; }
  *out = res;
  a6c_EW_ok[n] = 1;
  return 1;
}
/* F2.3 extras-adjusted downward req_lo (ASTRA V183). */
static inline a6_cert_outcome_t a6c_req_with_extras(
    int ia, int dl, double Q0_hi, int hq0, double Q4_hi, int hq4, double *req_lo_out){
  double req0_lo = 0.0;
  if(!a6c_get_req0_lo(ia, dl, &req0_lo)) return A6_CERT_UND;
  if(!a6c_slice.valid || a6c_slice.gen != a6c_slice_gen) return A6_CERT_UND;
  double F0_hi = a6c_slice.F0_hi_d;
  if(!isfinite(F0_hi) || F0_hi <= 0.0) return A6_CERT_UND;
  double extra_lo = 0.0;
  if(dl){
    if(!hq0 || !isfinite(Q0_hi) || Q0_hi <= 0.0) return A6_CERT_UND;
    double e0 = a6_cert_div_lo(ia ? 0.5 : 1.0, Q0_hi);
    if(!isfinite(e0) || e0 < 0.0) return A6_CERT_UND;
    extra_lo = a6_cert_add_lo(extra_lo, e0);
  }
  if(ia){
    if(!hq4 || !isfinite(Q4_hi) || Q4_hi <= 0.0) return A6_CERT_UND;
    double e4 = a6_cert_div_lo(dl ? 0.5 : 1.0, Q4_hi);
    if(!isfinite(e4) || e4 < 0.0) return A6_CERT_UND;
    extra_lo = a6_cert_add_lo(extra_lo, e4);
  }
  if(!isfinite(extra_lo) || extra_lo < 0.0) return A6_CERT_UND;
  if(extra_lo == 0.0){
    *req_lo_out = req0_lo;
    return A6_CERT_ALIVE;
  }
  if(extra_lo >= F0_hi){
    a6c_e4_extra_dead++;
    return A6_CERT_DEAD;
  }
  double z_lo = a6_cert_div_lo(extra_lo, F0_hi);
  if(!isfinite(z_lo) || z_lo < 0.0) return A6_CERT_UND;
  if(z_lo >= 1.0){
    a6c_e4_extra_dead++;
    return A6_CERT_DEAD;
  }
  double neg_log = a6_cert_neg_log1m_full_lo(&a6c_logtab, z_lo);
  if(!isfinite(neg_log) || neg_log < 0.0) return A6_CERT_UND;
  double inc_lo = a6_cert_mul_lo((double)(2 * t), neg_log);
  double req_lo = a6_cert_add_lo(req0_lo, inc_lo);
  if(!isfinite(req_lo)) return A6_CERT_UND;
  *req_lo_out = req_lo;
  return A6_CERT_ALIVE;
}
static inline double a6c_logD_with_ext(
    int ia, int dl, double u_v_hi, double u_0_hi, int have_u0,
    double Q0_hi, int hq0, double Q4_hi, int hq4){
  double best = u_v_hi;
  if((ia || dl) && have_u0 && isfinite(u_0_hi)){
    double ext = 0.0;
    int ok = 1;
    if(dl){
      double lo = 0.0, hi = 0.0;
      if(!hq0 || !isfinite(Q0_hi) || Q0_hi <= 0.0 || !a6_cert_log_bounds(&a6c_logtab, Q0_hi, &lo, &hi)) ok = 0;
      else ext = a6_cert_add_hi(ext, a6_cert_sub_hi(hi, a6c_logL_lo_d));
    }
    if(ok && ia){
      double lo = 0.0, hi = 0.0;
      if(!hq4 || !isfinite(Q4_hi) || Q4_hi <= 0.0 || !a6_cert_log_bounds(&a6c_logtab, Q4_hi, &lo, &hi)) ok = 0;
      else ext = a6_cert_add_hi(ext, a6_cert_sub_hi(hi, a6c_logL_lo_d));
    }
    if(ok && isfinite(ext)){
      double cand = a6_cert_add_hi(u_0_hi, ext);
      if(isfinite(cand) && cand < best) best = cand;
    }
  }
  return best;
}
/* Certified E4 point prune (non-masked modes); populates a6c_cand for WS3 M1. */
static inline int a6c_ck_mode_prune(int n, double Q0_hi, int hq0, double Q4_hi, int hq4){
  A6C_TIME(ck_point);
  a6c_cand.cand_gen = a6c_cand_gen;
  a6c_cand.have_logD = a6c_cand.have_logD_A1 = a6c_cand.have_logD_B0 = 0;
  a6c_cand.toep_tried_mask = 0;
  a6c_cand.hq0 = hq0; a6c_cand.Q0_hi = Q0_hi;
  a6c_cand.hq4 = hq4; a6c_cand.Q4_hi = Q4_hi;
  if(mode == MODE_B0){
    double u0 = 0.0, req_lo = 0.0;
    if(!a6c_ck_level(0, n, 0, 0, &u0)){ a6c_e4_guard++; return 0; }
    a6c_cand.have_logD = 1; a6c_cand.logD_hi = u0;
    a6_cert_outcome_t ro = a6c_req_with_extras(0, 0, Q0_hi, hq0, Q4_hi, hq4, &req_lo);
    if(ro == A6_CERT_DEAD || (ro == A6_CERT_ALIVE && u0 < req_lo)){ a6c_e4_prunes++; return 1; }
    if(ro == A6_CERT_UND) a6c_e4_guard++;
    return 0;
  }
  if(mode == MODE_A0 || mode == MODE_A1 || mode == MODE_B1){
    int ia = (mode == MODE_A0 || mode == MODE_A1);
    int dl = (mode == MODE_A1 || mode == MODE_B1);
    double u1 = 0.0, u0 = 0.0, req_lo = 0.0;
    if(!a6c_ck_level(1, n, dl, ia, &u1)){ a6c_e4_guard++; return 0; }
    a6_cert_outcome_t ro = a6c_req_with_extras(ia, dl, Q0_hi, hq0, Q4_hi, hq4, &req_lo);
    if(ro == A6_CERT_DEAD){ a6c_e4_prunes++; return 1; }
    if(ro == A6_CERT_UND){ a6c_e4_guard++; return 0; }
    if(u1 < req_lo){ a6c_e4_prunes++; return 1; }
    /* Complete T_valid_mask[n] invariant (V221-226): populate v=0 whenever v=1 survives. */
    int ok0 = a6c_ck_level(0, n, 0, 0, &u0);
    double lD = a6c_logD_with_ext(ia, dl, u1, u0, ok0, Q0_hi, hq0, Q4_hi, hq4);
    a6c_cand.have_logD = 1; a6c_cand.logD_hi = lD;
    if(lD < req_lo){ a6c_e4_prunes++; return 1; }
    return 0;
  }
  /* MODE_A1B0 (unmasked) */
  double u0 = 0.0, u1 = 0.0, reqA = 0.0, reqB = 0.0;
  int ok0 = a6c_ck_level(0, n, 0, 0, &u0);
  int ok1 = a6c_ck_level(1, n, 1, 1, &u1);
  if(!ok0 || !ok1){ a6c_e4_guard++; return 0; }
  a6_cert_outcome_t roA = a6c_req_with_extras(1, 1, Q0_hi, hq0, Q4_hi, hq4, &reqA);
  a6_cert_outcome_t roB = a6c_req_with_extras(0, 0, Q0_hi, hq0, Q4_hi, hq4, &reqB);
  double lDA = a6c_logD_with_ext(1, 1, u1, u0, ok0, Q0_hi, hq0, Q4_hi, hq4);
  a6c_cand.have_logD_A1 = 1; a6c_cand.logD_hi_A1 = lDA;
  a6c_cand.have_logD_B0 = 1; a6c_cand.logD_hi_B0 = u0;
  int deadA = (roA == A6_CERT_DEAD || (roA == A6_CERT_ALIVE && lDA < reqA));
  int deadB = (roB == A6_CERT_DEAD || (roB == A6_CERT_ALIVE && u0 < reqB));
  if(roA == A6_CERT_UND || roB == A6_CERT_UND) a6c_e4_guard++;
  if(deadA && deadB){ a6c_e4_prunes++; return 1; }
  return 0;
}
/* Certified E4 masked A1B0 point prune; populates a6c_cand and keeps T_valid_mask complete. */
static inline int a6c_ck_a1b0_alive(
    int n, double Q0_hi, int hq0, double Q4_hi, int hq4, int *mask_io){
  A6C_TIME(ck_point);
  a6c_cand.cand_gen = a6c_cand_gen;
  a6c_cand.have_logD = a6c_cand.have_logD_A1 = a6c_cand.have_logD_B0 = 0;
  a6c_cand.toep_tried_mask = 0;
  a6c_cand.hq0 = hq0; a6c_cand.Q0_hi = Q0_hi;
  a6c_cand.hq4 = hq4; a6c_cand.Q4_hi = Q4_hi;
  int cm = *mask_io;
  double u0 = 0.0, u1 = 0.0;
  int ok0 = 0;
  if(cm & ALIVE_B0){
    ok0 = a6c_ck_level(0, n, 0, 0, &u0);
    if(!ok0){ a6c_e4_guard++; }
    else {
      a6c_cand.have_logD_B0 = 1; a6c_cand.logD_hi_B0 = u0;
      double reqB = 0.0;
      a6_cert_outcome_t roB = a6c_req_with_extras(0, 0, Q0_hi, hq0, Q4_hi, hq4, &reqB);
      if(roB == A6_CERT_DEAD || (roB == A6_CERT_ALIVE && u0 < reqB)) cm &= ~ALIVE_B0;
      else if(roB == A6_CERT_UND) a6c_e4_guard++;
    }
  }
  if(cm & ALIVE_A1){
    int ok1 = a6c_ck_level(1, n, 1, 1, &u1);
    if(!ok1){ a6c_e4_guard++; }
    else {
      double reqA = 0.0;
      a6_cert_outcome_t roA = a6c_req_with_extras(1, 1, Q0_hi, hq0, Q4_hi, hq4, &reqA);
      if(roA == A6_CERT_DEAD || (roA == A6_CERT_ALIVE && u1 < reqA)) cm &= ~ALIVE_A1;
      else if(roA == A6_CERT_UND) a6c_e4_guard++;
      else {
        /* Complete T_valid_mask[n] invariant (V221-226): populate v=0 whenever A1 survives. */
        if(!ok0) ok0 = a6c_ck_level(0, n, 0, 0, &u0);
        double lDA = a6c_logD_with_ext(1, 1, u1, u0, ok0, Q0_hi, hq0, Q4_hi, hq4);
        a6c_cand.have_logD_A1 = 1; a6c_cand.logD_hi_A1 = lDA;
        if(roA == A6_CERT_ALIVE && lDA < reqA) cm &= ~ALIVE_A1;
      }
    }
  }
  *mask_io = cm;
  if(cm == 0){ a6c_e4_prunes++; return 1; }
  return 0;
}
/* Certified E5 single-variant directed range cut using x87 affine inversion clipped to [Emin, Emax]. */
static inline a6_cert_outcome_t a6c_ck_var_range(
    int v, int n, int dl, int ia, __int128 sb,
    long long Emin, long long Emax, long long *e_lo_out, long long *e_hi_out){
  if(v < 0 || v > 1 || n < 2 || n >= 64) return A6_CERT_UND;
  if(!(a6c_T_valid_mask[n-1] & (1 << v)) || ipowL_[n] <= 0 || !a6_iv_ok(a6c_ipL[n])){
    a6c_e5_guard++;
    return A6_CERT_UND;
  }
  double req_lo = 0.0;
  if(!a6c_get_req0_lo(ia, dl, &req_lo)){
    a6c_e5_guard++;
    return A6_CERT_UND;
  }
  double R2_hi = 1e300;
  int have_r = 0;
  for(int b=0; b<ck_nb && b<CKB; b++){
    if(!a6c_mem[b].ok) continue;
    double c_hi = a6c_const_hi_dl_ia[dl][ia][b];
    double t_lo = a6c_T_hat[v][n-1][b];
    double u_hi = a6_cert_bank_u_hi(c_hi, t_lo, n);
    if(!isfinite(u_hi)) continue;
    double bud_hi = a6_cert_sub_hi(u_hi, req_lo);
    if(!isfinite(bud_hi)) continue;
    if(bud_hi < 0.0) return A6_CERT_DEAD;
    double w_lo = a6c_w_lo_d[n][b];
    if(w_lo > 0.0){
      double r2 = a6_cert_div_hi(bud_hi, w_lo);
      if(isfinite(r2) && r2 >= 0.0 && r2 < R2_hi){ R2_hi = r2; have_r = 1; }
    }
  }
  if(!have_r || R2_hi >= 1e290) return A6_CERT_UND;
  double R_hi = a6_cert_sqrt_hi(R2_hi);
  if(!isfinite(R_hi) || R_hi < 0.0){ a6c_e5_guard++; return A6_CERT_UND; }
  long double off_ld = 0.5L * (long double)a6c_exact_oo(dl, ia, n);
  a6_iv_t c_iv = a6_iv_mk(a6_ld_dn(-off_ld - (long double)R_hi),
                          a6_ld_up(-off_ld + (long double)R_hi));
  a6_iv_t cb_iv = a6_iv_div_pos(a6_iv_i128(sb), a6c_ipL[n]);
  a6_iv_t sl_iv = a6_iv_div_pos(a6_iv_pt((long double)n), a6_iv_pt((long double)L));
  a6_iv_t e_iv = (n & 1)
      ? a6_iv_div_pos(a6_iv_sub(c_iv, cb_iv), sl_iv)
      : a6_iv_div_pos(a6_iv_sub(cb_iv, c_iv), sl_iv);
  if(!a6_iv_ok(e_iv)){ a6c_e5_guard++; return A6_CERT_UND; }
  long double lo_ld = e_iv.lo, hi_ld = e_iv.hi;
  if(lo_ld > (long double)Emax || hi_ld < (long double)Emin) return A6_CERT_DEAD;
  long long lo_out = (lo_ld <= (long double)Emin) ? Emin : (long long)ceill(lo_ld);
  long long hi_out = (hi_ld >= (long double)Emax) ? Emax : (long long)floorl(hi_ld);
  if(lo_out > hi_out) return A6_CERT_DEAD;
  *e_lo_out = lo_out;
  *e_hi_out = hi_out;
  return A6_CERT_ALIVE;
}
static inline a6_cert_outcome_t a6c_ck_c_interval(
    int n, __int128 sb, long long Emin, long long Emax, long long *e_lo_out, long long *e_hi_out){
  A6C_TIME(ck_range);
  if(mode == MODE_B0){
    return a6c_ck_var_range(0, n, 0, 0, sb, Emin, Emax, e_lo_out, e_hi_out);
  }
  if(mode == MODE_A0 || mode == MODE_A1 || mode == MODE_B1){
    int ia = (mode == MODE_A0 || mode == MODE_A1);
    int dl = (mode == MODE_A1 || mode == MODE_B1);
    return a6c_ck_var_range(1, n, dl, ia, sb, Emin, Emax, e_lo_out, e_hi_out);
  }
  /* MODE_A1B0 (unmasked): union of A1 and B0. */
  long long loA = Emin, hiA = Emax, loB = Emin, hiB = Emax;
  a6_cert_outcome_t oA = a6c_ck_var_range(1, n, 1, 1, sb, Emin, Emax, &loA, &hiA);
  a6_cert_outcome_t oB = a6c_ck_var_range(0, n, 0, 0, sb, Emin, Emax, &loB, &hiB);
  if(oA == A6_CERT_UND || oB == A6_CERT_UND) return A6_CERT_UND;
  if(oA == A6_CERT_DEAD && oB == A6_CERT_DEAD) return A6_CERT_DEAD;
  if(oA == A6_CERT_DEAD){ *e_lo_out = loB; *e_hi_out = hiB; return A6_CERT_ALIVE; }
  if(oB == A6_CERT_DEAD){ *e_lo_out = loA; *e_hi_out = hiA; return A6_CERT_ALIVE; }
  *e_lo_out = (loA < loB) ? loA : loB;
  *e_hi_out = (hiA > hiB) ? hiA : hiB;
  return A6_CERT_ALIVE;
}
static inline a6_cert_outcome_t a6c_ck_c_interval_a1b0(
    int n, __int128 sb, long long Emin, long long Emax,
    int *mask_io, long long alt_lo[2], long long alt_hi[2],
    long long *e_lo_out, long long *e_hi_out){
  A6C_TIME(ck_range);
  int cm = *mask_io;
  long long e_lo = Emax + 1, e_hi = Emin - 1;
  int have_und = 0;
  if(cm & ALIVE_A1){
    long long loA = Emin, hiA = Emax;
    a6_cert_outcome_t oA = a6c_ck_var_range(1, n, 1, 1, sb, Emin, Emax, &loA, &hiA);
    if(oA == A6_CERT_DEAD){ cm &= ~ALIVE_A1; }
    else if(oA == A6_CERT_ALIVE){
      alt_lo[0] = loA; alt_hi[0] = hiA;
      if(loA < e_lo) e_lo = loA;
      if(hiA > e_hi) e_hi = hiA;
    } else {
      alt_lo[0] = Emin; alt_hi[0] = Emax;
      e_lo = Emin; e_hi = Emax;
      have_und = 1;
    }
  }
  if(cm & ALIVE_B0){
    long long loB = Emin, hiB = Emax;
    a6_cert_outcome_t oB = a6c_ck_var_range(0, n, 0, 0, sb, Emin, Emax, &loB, &hiB);
    if(oB == A6_CERT_DEAD){ cm &= ~ALIVE_B0; }
    else if(oB == A6_CERT_ALIVE){
      alt_lo[1] = loB; alt_hi[1] = hiB;
      if(loB < e_lo) e_lo = loB;
      if(hiB > e_hi) e_hi = hiB;
    } else {
      alt_lo[1] = Emin; alt_hi[1] = Emax;
      e_lo = Emin; e_hi = Emax;
      have_und = 1;
    }
  }
  *mask_io = cm;
  if(cm == 0) return A6_CERT_DEAD;
  if(have_und) return A6_CERT_UND;
  *e_lo_out = e_lo;
  *e_hi_out = e_hi;
  return A6_CERT_ALIVE;
}

// Energy-LP running sums at level n for variant v (contiguous stride-1 SIMD loop).
static inline double ck_level(int v, int n){
  double x = (double)vb_c_[n] + ck_off(v, n);
  double x2 = x*x, best = 1e300;
  const double * restrict sp = ck_s_[v][n-1];
  double * restrict sn = ck_s_[v][n];
  const double * restrict kp = ck_kap_T_[n];
  const double * restrict cc = ck_const_[v];
  int nb = ck_nb;
  for(int m=0;m<nb;m++){
    double s = sp[m] + kp[m]*x2;
    sn[m] = s;
    double b = cc[m] + s;
    if(b < best) best = b;
  }
  return best;
}

static inline double vb_whole_lb(int is_A, int delta, double logD, double Q0_max, double Q4_max){
  int d = 2*t + delta + (is_A ? 3 : 2);
  double extra_min = 0.0;
  if(delta) extra_min += is_A ? (0.5 / Q0_max) : (1.0 / Q0_max);
  if(is_A)  extra_min += delta ? (0.5 / Q4_max) : (1.0 / Q4_max);
  return (2.0*t) * exp((-(double)(d + 2*t) * logL - logD) / (2.0*t)) + extra_min;
}

// Energy-LP-only upper bound on log D (skips Levinson if this already prunes).
static inline double vb_ck_logD(int is_A, int delta, double ckv, double ck0, double Q0_max, double Q4_max){
  (void)Q0_max; (void)Q4_max;  // logs precomputed per candidate (S5)
  double ext = (delta ? (cur_logQ0 - logL) : 0.0) + (is_A ? (cur_logQ4 - logL) : 0.0);
  return fmin(ckv, ck0 + ext);
}

// Toeplitz/Verblunsky upper bound on log D (called only when tz_ok_[n] is true).
static inline double vb_toep_logD(int n, int is_A, int delta, double Q0_max, double Q4_max){
  (void)Q0_max; (void)Q4_max;
  double ext = (delta ? (cur_logQ0 - logL) : 0.0) + (is_A ? (cur_logQ4 - logL) : 0.0);
  double toep_joint = vb_base_ + (double)vb_sD_[n] + (delta ? (double)vb_s0_[n] : 0.0)
                    + (is_A ? (double)vb_s4_[n] : 0.0) + vb_tail_[delta][is_A][n];
  double toep_split = vb_base_ + (double)vb_sD_[n] + vb_tail_[0][0][n] + ext;
  return fmin(toep_joint, toep_split);
}

// Level-n whole-polynomial AM-GM lower bound: Energy-LP only (pre-Levinson).
// For A0/A1/B1, fast-reject on ck1 < cur_reqA_[ia][dl] - 1e-11 before calling ck_level(0, n)
// or exp(): since fmin(ck1, ck0+ext) <= ck1 and extra_min >= 0, this is exact without adding
// a second exp() call on surviving candidates.
static inline double vb_ck_mode_lb(int n, double Q0_max, double Q4_max, double *ck0_out, double *ck1_out){
  double thresh = cur_F0 * (1.0 + 1e-6);
  if(mode==MODE_B0){
    double ck0 = ck_level(0, n);
    *ck0_out = ck0; *ck1_out = ck0;
    if(ck0 < cur_reqA_[0][0] - 1e-11) return thresh + 1.0;
    return vb_whole_lb(0,0, ck0, Q0_max,Q4_max);
  }
  if(mode==MODE_A0 || mode==MODE_A1 || mode==MODE_B1){
    int ia = (mode==MODE_A0 || mode==MODE_A1);
    int dl = (mode==MODE_A1 || mode==MODE_B1);
    double ck1 = (ck_nvar > 1) ? ck_level(1, n) : ck_level(0, n);
    *ck1_out = ck1;
    if(ck1 < cur_reqA_[ia][dl] - 1e-11){ *ck0_out = ck1; return thresh + 1.0; }
    double ck0 = ck_level(0, n);
    *ck0_out = ck0;
    double lD = vb_ck_logD(ia, dl, ck1, ck0, Q0_max, Q4_max);
    if(lD < cur_reqA_[ia][dl] - 1e-11) return thresh + 1.0;
    return vb_whole_lb(ia, dl, lD, Q0_max, Q4_max);
  }
  double ck0 = ck_level(0, n);
  double ck1 = (ck_nvar > 1) ? ck_level(1, n) : ck0;
  *ck0_out = ck0; *ck1_out = ck1;
  double lDA = vb_ck_logD(1,1,ck1,ck0,Q0_max,Q4_max);
  double lDB = vb_ck_logD(0,0,ck0,ck0,Q0_max,Q4_max);
  if(lDA < cur_reqA_[1][1] - 1e-11 && lDB < cur_reqA_[0][0] - 1e-11) return thresh + 1.0;
  double lbA = (lDA < cur_reqA_[1][1] - 1e-11) ? (thresh + 1.0) : vb_whole_lb(1,1, lDA, Q0_max,Q4_max);
  double lbB = (lDB < cur_reqA_[0][0] - 1e-11) ? (thresh + 1.0) : vb_whole_lb(0,0, lDB, Q0_max,Q4_max);
  return fmin(lbA, lbB);
}

// Level-n whole-polynomial AM-GM lower bound: Toeplitz/Verblunsky + Energy-LP combined (exact v0.4 parity).
static inline double vb_toep_mode_lb(int n, double Q0_max, double Q4_max, double ck0, double ck1){
  double thresh = cur_F0 * (1.0 + 1e-6);
  if(mode==MODE_B0){
    double lD = fmin(vb_ck_logD(0,0,ck0,ck0,Q0_max,Q4_max), vb_toep_logD(n,0,0,Q0_max,Q4_max));
    if(lD < cur_reqA_[0][0] - 1e-11) return thresh + 1.0;
    return vb_whole_lb(0,0, lD, Q0_max,Q4_max);
  }
  if(mode==MODE_A0 || mode==MODE_A1 || mode==MODE_B1){
    int ia = (mode==MODE_A0 || mode==MODE_A1);
    int dl = (mode==MODE_A1 || mode==MODE_B1);
    double lD = fmin(vb_ck_logD(ia,dl,ck1,ck0,Q0_max,Q4_max), vb_toep_logD(n,ia,dl,Q0_max,Q4_max));
    if(lD < cur_reqA_[ia][dl] - 1e-11) return thresh + 1.0;
    return vb_whole_lb(ia,dl, lD, Q0_max,Q4_max);
  }
  double lDA = fmin(vb_ck_logD(1,1,ck1,ck0,Q0_max,Q4_max), vb_toep_logD(n,1,1,Q0_max,Q4_max));
  double lDB = fmin(vb_ck_logD(0,0,ck0,ck0,Q0_max,Q4_max), vb_toep_logD(n,0,0,Q0_max,Q4_max));
  if(lDA < cur_reqA_[1][1] - 1e-11 && lDB < cur_reqA_[0][0] - 1e-11) return thresh + 1.0;
  double lbA = (lDA < cur_reqA_[1][1] - 1e-11) ? (thresh + 1.0) : vb_whole_lb(1,1, lDA, Q0_max,Q4_max);
  double lbB = (lDB < cur_reqA_[0][0] - 1e-11) ? (thresh + 1.0) : vb_whole_lb(0,0, lDB, Q0_max,Q4_max);
  return fmin(lbA, lbB);
}

// Mode-A1B0 masked Energy-LP bound (active only when mode == MODE_A1B0 && a1b0_alive_on).
// Updates *mask_io in place; skips ck_level(1, n) when A1 is already dead; keeps ck_level(0, n)
// populated for surviving A1-only candidates (since A1 descendants need ck0 + ext).
// Returns 1 if *mask_io becomes 0 (pruned), 0 otherwise.
static inline int vb_ck_a1b0_alive(int n, double Q0_max, double Q4_max, int *mask_io,
                                   double *ck0_out, double *ck1_out,
                                   double *lbA_out, double *lbB_out){
  double thresh = cur_F0 * (1.0 + 1e-6);
  int cm = *mask_io;
  if(cm == ALIVE_B0){
    double ck0 = ck_level(0, n);
    *ck0_out = ck0; *ck1_out = ck0;
    *lbA_out = thresh + 1.0;
    if(ck0 < cur_reqA_[0][0] - 1e-11){ *lbB_out = thresh + 1.0; *mask_io = 0; return 1; }
    double lbB = vb_whole_lb(0, 0, ck0, Q0_max, Q4_max);
    *lbB_out = lbB;
    if(lbB > thresh){ *mask_io = 0; return 1; }
    return 0;
  }
  if(cm == ALIVE_A1){
    double ck1 = (ck_nvar > 1) ? ck_level(1, n) : ck_level(0, n);
    *ck1_out = ck1; *lbB_out = thresh + 1.0;
    if(ck1 < cur_reqA_[1][1] - 1e-11){ *ck0_out = ck1; *lbA_out = thresh + 1.0; *mask_io = 0; return 1; }
    double ck0 = ck_level(0, n);
    *ck0_out = ck0;
    double lDA = vb_ck_logD(1, 1, ck1, ck0, Q0_max, Q4_max);
    if(lDA < cur_reqA_[1][1] - 1e-11){ *lbA_out = thresh + 1.0; *mask_io = 0; return 1; }
    double lbA = vb_whole_lb(1, 1, lDA, Q0_max, Q4_max);
    *lbA_out = lbA;
    if(lbA > thresh){ *mask_io = 0; return 1; }
    return 0;
  }
  double ck0 = ck_level(0, n);
  double ck1 = (ck_nvar > 1) ? ck_level(1, n) : ck0;
  *ck0_out = ck0; *ck1_out = ck1;
  double lDA = vb_ck_logD(1, 1, ck1, ck0, Q0_max, Q4_max);
  double lDB = ck0;
  double lbA = (lDA < cur_reqA_[1][1] - 1e-11) ? (thresh + 1.0) : vb_whole_lb(1, 1, lDA, Q0_max, Q4_max);
  double lbB = (lDB < cur_reqA_[0][0] - 1e-11) ? (thresh + 1.0) : vb_whole_lb(0, 0, lDB, Q0_max, Q4_max);
  if(lbA > thresh) cm &= ~ALIVE_A1;
  if(lbB > thresh) cm &= ~ALIVE_B0;
  *lbA_out = lbA; *lbB_out = lbB; *mask_io = cm;
  return (cm == 0);
}

// Mode-A1B0 masked Toeplitz + Energy-LP bound (gates A1 and B0 independently on gate = toep_gate * cur_F0).
static inline int vb_toep_a1b0_alive(int n, double Q0_max, double Q4_max, double ck0, double ck1,
                                     double lbA_ck, double lbB_ck, double gate, int *mask_io){
  double thresh = cur_F0 * (1.0 + 1e-6);
  int cm = *mask_io;
  if((cm & ALIVE_A1) && lbA_ck >= gate){
    double lDA = fmin(vb_ck_logD(1, 1, ck1, ck0, Q0_max, Q4_max), vb_toep_logD(n, 1, 1, Q0_max, Q4_max));
    if(lDA < cur_reqA_[1][1] - 1e-11 || vb_whole_lb(1, 1, lDA, Q0_max, Q4_max) > thresh) cm &= ~ALIVE_A1;
  }
  if((cm & ALIVE_B0) && lbB_ck >= gate){
    double lDB = fmin(ck0, vb_toep_logD(n, 0, 0, Q0_max, Q4_max));
    if(lDB < cur_reqA_[0][0] - 1e-11 || vb_whole_lb(0, 0, lDB, Q0_max, Q4_max) > thresh) cm &= ~ALIVE_B0;
  }
  *mask_io = cm;
  return (cm == 0);
}

// Lazy per-m Fourier-minorant bound computation (only evaluated when DFS actually reaches level m!)
typedef struct {
  int max_m, n_cur;
  double D[64];       // D[1..max_m+2]
  double g[64];       // g[0..max_m+1]
  double mut[64];     // shifted moments mu_tilde[0..max_m]
  double mlo[64], mhi[64];
  int m_ready[64];
  double c_d[64];
  double w_m1, w_p1, M_tilde, M_hi, half_A, A_lo, pad, eps, eps_psd;
  double q0_lb_term, q4_lb_term;
  double phi[64][64], beta[64];
  int psd_ok[64];
  int budget;
  int a6c_horner_ok;
  __int128 G_i128[64];
  __int128 D_i128[64];
  __int128 Lpow_i128[64];
} astra_ctx_t;

static inline int astra_compute_m_bounds(astra_ctx_t *ctx, int m){
  if(ctx->m_ready[m]) return (ctx->mlo[m] <= ctx->mhi[m]);
  ctx->m_ready[m] = 1;
  double M_hi = ctx->M_hi, half_A = ctx->half_A;
  double lo_t = -M_hi, hi_t = M_hi;
  int K = ctx->n_cur / m;
  // Choose only useful s indices for this K (skip tiny s when K=1 where tail E_1(rho) is huge!)
  int si_start = (K == 1) ? 3 : ((K == 2) ? 1 : 0);
  for(int si = si_start; si < ASTRA_NS; si++){
    double se = 0.0, so = 0.0;
    for(int r = 1; r <= K; r++){
      double term = astra_coeff_[si][r] * ctx->c_d[r * m];
      if(r & 1) so += term; else se += term;
    }
    double base_s = astra_base_[si][K];
    double sM = astra_s_vals[si] * M_hi;
    double lb_p = half_A * exp(base_s + se + so) - sM;
    double lb_m = half_A * exp(base_s + se - so) - sM;
    if(lb_p > lo_t) lo_t = lb_p;
    if(-lb_m < hi_t) hi_t = -lb_m;
  }
  if(m == 1){
    double lb_p = half_A * ctx->q0_lb_term - M_hi;
    double lb_m = half_A * ctx->q4_lb_term - M_hi;
    if(lb_p > lo_t) lo_t = lb_p;
    if(-lb_m < hi_t) hi_t = -lb_m;
  }
  if(ctx->eps < 0.03){
    double u = ctx->c_d[m] / (2.0 * t);
    if(u < -1.0) u = -1.0; else if(u > 1.0) u = 1.0;
    double s_opt = 1.0 + sqrt(fmax(1e-12, (1.0 - ctx->eps) * (1.0 - u*u) / (2.0 * ctx->eps)));
    if(s_opt > 7.5){
      double lp = 0.5*(1.0 + u)*log(s_opt + 1.0) + 0.5*(1.0 - u)*log(s_opt - 1.0);
      double lm = 0.5*(1.0 - u)*log(s_opt + 1.0) + 0.5*(1.0 + u)*log(s_opt - 1.0);
      double lb_p = ctx->A_lo * exp(lp) - s_opt * M_hi;
      double lb_m = ctx->A_lo * exp(lm) - s_opt * M_hi;
      if(lb_p > lo_t) lo_t = lb_p;
      if(-lb_m < hi_t) hi_t = -lb_m;
    }
  }
  double w_off = ((m & 1) ? -ctx->w_m1 : ctx->w_m1) + ctx->w_p1;
  ctx->mlo[m] = lo_t - ctx->pad + w_off;
  ctx->mhi[m] = hi_t + ctx->pad + w_off;
  return (ctx->mlo[m] <= ctx->mhi[m]);
}

// Returns 1 if feasible (found valid path or hit budget), 0 if proven 0 valid paths exist.
static int astra_dfs(astra_ctx_t *ctx, int m){
  if(m > ctx->max_m) return 1;
  if(ctx->budget <= 0){ astra_budget_hits++; return 1; }
  ctx->budget--;

  if(!astra_compute_m_bounds(ctx, m)) return 0;
  double lo = ctx->mlo[m], hi = ctx->mhi[m];
  double w_off = ((m & 1) ? -ctx->w_m1 : ctx->w_m1) + ctx->w_p1;
  double pred = 0.0;
  int k = m - 1;
  if(ctx->psd_ok[k]){
    for(int i=0; i<k; i++) pred += ctx->phi[k][i] * ctx->mut[i+1];
    double rad = ctx->beta[k] + ctx->eps_psd;
    double psd_lo = (-pred - rad) + w_off;
    double psd_hi = (-pred + rad) + w_off;
    if(psd_lo > lo) lo = psd_lo;
    if(psd_hi < hi) hi = psd_hi;
    if(lo > hi) return 0;
  }

  double base = 0.0;
  for(int i=0; i<=m; i++) base += ctx->g[i] * ctx->D[m + 2 - i];
  int a6c_h_ok = 0;
  __int128 a6c_H = 0;
  if(__builtin_expect(a6c_on,0) && ctx->a6c_horner_ok){
    if(m >= 1 && m <= 60 && m + 2 <= ctx->n_cur + 1
       && a6_cert_a8_horner(m, ctx->G_i128, ctx->D_i128, (__int128)L, &a6c_H)
       && ctx->Lpow_i128[m + 1] > 0){
      a6c_h_ok = 1;
      a6c_a8_horner_ok++;
      double base_exact = (double)a6c_H / (double)ctx->Lpow_i128[m + 1];
      if(fabs(base) <= 1e10 && fabs(base_exact - base) > 1e-5 * (1.0 + fabs(base)))
        a6c_a8_horner_mismatch++;
    } else {
      a6c_a8_horner_ovf++;
    }
  }
  if(fabs(base) > 1e10) return 1;
  double shift = (m == 1) ? (1.0 / (double)L) : 0.0;
  double cf_lo = base - (double)L * (hi + shift);
  double cf_hi = base - (double)L * (lo + shift);
  long long c_lo = (long long)ceil(cf_lo - 1e-5);
  long long c_hi = (long long)floor(cf_hi + 1e-5);
  if(c_lo > c_hi) return 0;

  long long c_mid = (c_lo + c_hi) / 2;
  long long span = c_hi - c_lo;
  for(long long step = 0; step <= span; step++){
    long long c;
    if(step == 0) c = c_mid;
    else {
      long long dlt = (step + 1) / 2;
      c = (step & 1) ? (c_mid + dlt) : (c_mid - dlt);
      if(c < c_lo || c > c_hi){
        c = (step & 1) ? (c_mid - dlt) : (c_mid + dlt);
        if(c < c_lo || c > c_hi) continue;
      }
    }
    double gm1 = (base - (double)c) / (double)L;
    double mu_m = gm1 - shift;
    double mut_m = mu_m - w_off;
    ctx->g[m + 1] = gm1;
    ctx->mut[m] = mut_m;
    int a6c_saved_ok = ctx->a6c_horner_ok;
    if(__builtin_expect(a6c_on,0)){
      if(a6c_h_ok){
        __int128 cL = 0, nextG = 0;
        if(!__builtin_mul_overflow((__int128)c, ctx->Lpow_i128[m + 1], &cL)
           && !__builtin_sub_overflow(a6c_H, cL, &nextG)){
          ctx->G_i128[m + 1] = nextG;
          ctx->a6c_horner_ok = 1;
        } else {
          ctx->a6c_horner_ok = 0;
        }
      } else {
        ctx->a6c_horner_ok = 0;
      }
    }

    if(ctx->psd_ok[k]){
      double num = pred + mut_m;
      double al = num / ctx->beta[k];
      double om = 1.0 - al * al;
      if(om < -1e-5) continue;
      if(om > 1e-5 && ctx->beta[k] * om > ctx->eps_psd){
        ctx->phi[m][0] = 0.0;
        for(int i=0; i<=k; i++) ctx->phi[m][i+1] = ctx->phi[k][i];
        for(int i=0; i<=k; i++) ctx->phi[m][i] -= al * ctx->phi[k][k-i];
        ctx->beta[m] = ctx->beta[k] * om;
        ctx->psd_ok[m] = 1;
      } else {
        ctx->psd_ok[m] = 0;
      }
    } else {
      ctx->psd_ok[m] = 0;
    }

    int a6c_found = astra_dfs(ctx, m + 1);
    ctx->a6c_horner_ok = a6c_saved_ok;
    if(a6c_found) return 1;
    if(ctx->budget <= 0) return 1;
  }
  return 0;
}

static int astra_branch_feasible(int n, int is_A, int delta, double logD, double Q0_max, double Q4_max){
  int max_m = n - 1;
  if(max_m < 1) return 1;
  double a1 = (double)(2LL*t*L - E_[1] + (delta ? L : 0));
  double F0 = 2.0 * a1 / ((double)L * (double)L) - 2.0 * (double)(trace_k + is_A) / (double)L - 1.0;
  if(F0 <= 0.0) return 0;

  double w_m1 = delta ? (1.0 / ((is_A ? 2.0 : 1.0) * Q0_max)) : 0.0;
  double w_p1 = is_A  ? (1.0 / ((delta ? 2.0 : 1.0) * Q4_max)) : 0.0;
  double M_tilde = F0 - w_m1 - w_p1;
  if(M_tilde <= 0.0) return 0;

  int d = 2*t + delta + (is_A ? 3 : 2);
  double A_pair = (2.0 * t) * exp((-(double)(d + 2*t) * logL - logD) / (2.0 * t));
  double M_hi = M_tilde * (1.0 + 1e-6);
  double A_lo = A_pair  * (1.0 - 1e-6);
  if(A_lo > M_hi) return 0;
  if(A_lo < astra_min_ratio * M_hi) return 1;

  astra_ctx_t ctx;
  ctx.max_m = max_m; ctx.n_cur = n;
  ctx.w_m1 = w_m1; ctx.w_p1 = w_p1;
  ctx.M_tilde = M_tilde; ctx.M_hi = M_hi;
  ctx.A_lo = A_lo; ctx.half_A = 0.5 * A_lo;
  ctx.pad = 1e-5 * (1.0 + F0);
  ctx.eps = (M_hi - A_lo) / M_hi;
  ctx.eps_psd = 1e-5 * (1.0 + M_tilde);
  ctx.q0_lb_term = (mode==MODE_A1B0 && a1b0_alive_on) ? (is_A ? cur_q_lb_A1 : cur_q_lb_B0) : cur_q0_lb_term;
  ctx.q4_lb_term = (mode==MODE_A1B0 && a1b0_alive_on) ? (is_A ? cur_q_lb_A1 : cur_q_lb_B0) : cur_q4_lb_term;
  ctx.budget = astra_budget;

  for(int j=1; j<=n; j++){ ctx.c_d[j] = (double)vb_c_[j]; ctx.m_ready[j] = 0; }

  double Ap[64];
  for(int j=0; j<=n; j++){
    Ap[j] = (double)AZ_[j] + ((delta && j >= 1) ? (double)AZ_[j-1] : 0.0);
  }
  for(int j=0; j<=n; j++){
    double Hj = is_A ? (((j >= 1) ? Ap[j-1] : 0.0) - Ap[j]) : (-Ap[j]);
    ctx.D[j + 1] = Hj;
  }

  ctx.g[0] = -1.0 / (double)L;
  ctx.g[1] = 0.5 * (F0 + 1.0);
  ctx.mut[0] = M_tilde;
  ctx.phi[0][0] = 1.0;
  ctx.beta[0] = M_tilde;
  ctx.psd_ok[0] = (M_tilde > ctx.eps_psd);
  ctx.a6c_horner_ok = 0;
  if(__builtin_expect(a6c_on,0)){
    int hok = (n >= 1 && n <= 62 && max_m >= 1 && max_m <= n - 1 && max_m <= 61);
    if(hok){
      memset(ctx.Lpow_i128, 0, sizeof(ctx.Lpow_i128));
      memset(ctx.D_i128, 0, sizeof(ctx.D_i128));
      memset(ctx.G_i128, 0, sizeof(ctx.G_i128));
      ctx.Lpow_i128[0] = 1;
      for(int j=1; j<=max_m+2; j++){
        __int128 p = 0;
        if(__builtin_mul_overflow(ctx.Lpow_i128[j-1], (__int128)L, &p)){ hok = 0; break; }
        ctx.Lpow_i128[j] = p;
      }
    }
    __int128 Ap_i[64];
    for(int j=0; j<=n && hok; j++){
      __int128 v = AZ_[j];
      if(delta && j >= 1 && __builtin_add_overflow(v, AZ_[j-1], &v)) hok = 0;
      Ap_i[j] = v;
    }
    for(int j=0; j<=n && hok; j++){
      __int128 Hj = 0;
      if(is_A){
        __int128 prev = (j >= 1) ? Ap_i[j-1] : 0;
        if(__builtin_sub_overflow(prev, Ap_i[j], &Hj)) hok = 0;
      } else {
        if(__builtin_sub_overflow((__int128)0, Ap_i[j], &Hj)) hok = 0;
      }
      ctx.D_i128[j + 1] = Hj;
    }
    __int128 a1_i128 = 0, tmp1 = 0, tmp2 = 0, g1 = 0;
    if(hok
       && !__builtin_mul_overflow((__int128)2 * (__int128)t, (__int128)L, &tmp1)
       && !__builtin_sub_overflow(tmp1, (__int128)E_[1], &tmp2)
       && !__builtin_add_overflow(tmp2, delta ? (__int128)L : (__int128)0, &a1_i128)
       && a1_i128 >= INT64_MIN && a1_i128 <= INT64_MAX
       && a6_cert_a8_g1((int64_t)a1_i128, (int64_t)trace_k, is_A, (int64_t)L, &g1)){
      ctx.G_i128[0] = -1;
      ctx.G_i128[1] = g1;
      ctx.a6c_horner_ok = 1;
    }
  }

  return astra_dfs(&ctx, 1);
}

static inline void a6c_a8_shadow_g1(int is_A, int delta){
  __int128 tmp1 = 0, tmp2 = 0, a1_i128 = 0, g1 = 0;
  if(!__builtin_mul_overflow((__int128)2 * (__int128)t, (__int128)L, &tmp1)
     && !__builtin_sub_overflow(tmp1, (__int128)E_[1], &tmp2)
     && !__builtin_add_overflow(tmp2, delta ? (__int128)L : (__int128)0, &a1_i128)
     && a1_i128 >= INT64_MIN && a1_i128 <= INT64_MAX
     && a6_cert_a8_g1((int64_t)a1_i128, (int64_t)trace_k, is_A, (int64_t)L, &g1))
    a6c_a8_g1_ok++;
  else
    a6c_a8_g1_ovf++;
}

/* === a6c M1 (weigh-in A.8) certified implementation === */
static inline int a6c_astra_ipL_iv(int k, a6_iv_t *out){
  if(!out || k < 0 || k >= 64 || L <= 0) return 0;
  if(a6_iv_ok(a6c_ipL[k]) && a6c_ipL[k].lo > 0.0L){
    *out = a6c_ipL[k];
    return 1;
  }
  a6_iv_t p = a6_iv_pt(1.0L);
  a6_iv_t Liv = a6_iv_pt((long double)L);
  for(int i=0; i<k; i++){
    p = a6_iv_mul(p, Liv);
    if(!a6_iv_ok(p) || p.lo <= 0.0L) return 0;
  }
  *out = p;
  return 1;
}

static inline int a6c_astra_logL_hi(double *out){
  if(!out || L <= 0) return 0;
  if(a6_iv_ok(a6c_logL) && isfinite(a6c_logL_hi_d)){
    *out = a6c_logL_hi_d;
    return 1;
  }
  a6_iv_t ln2_iv, pi_iv;
  if(!a6_cert_init_consts(&ln2_iv, &pi_iv)) return 0;
  a6_iv_t ll = a6_iv_log_pt(ln2_iv, (long double)L);
  double hi = a6_iv_to_d_hi(ll);
  if(!isfinite(hi)) return 0;
  *out = hi;
  return 1;
}

static int a6c_astra_table_init(void){
  a6c_astra_tab_ok = 0;
  if(t < 1) return 0;
  a6_iv_t ln2_iv = a6c_ln2;
  if(!a6_iv_ok(ln2_iv) || !(ln2_iv.lo > 0.0L)){
    a6_iv_t pi_iv;
    if(!a6_cert_init_consts(&ln2_iv, &pi_iv)) return 0;
  }
  for(int si=0; si<ASTRA_NS; si++){
    a6_iv_t s_iv = a6_iv_pt((long double)astra_s_vals[si]);
    if(!a6_iv_ok(s_iv) || s_iv.lo <= 1.0L) return 0;
    a6_iv_t disc = a6_iv_sub(a6_iv_sqr(s_iv), a6_iv_pt(1.0L));
    a6_iv_t denom = a6_iv_add(s_iv, a6_iv_sqrt(disc));
    a6_iv_t rho_iv = a6_iv_div_pos(a6_iv_pt(1.0L), denom);
    if(!a6_iv_ok(rho_iv) || rho_iv.lo <= 0.0L || rho_iv.hi >= 1.0L) return 0;
    a6_iv_t logR_iv = a6_iv_neg(a6_iv_log(ln2_iv, rho_iv));
    a6_iv_t one_m_rho = a6_iv_sub(a6_iv_pt(1.0L), rho_iv);
    if(!a6_iv_ok(logR_iv) || !a6_iv_ok(one_m_rho) || one_m_rho.lo <= 0.0L) return 0;

    a6c_astra_coeff_lo[si][0] = 0.0;
    a6c_astra_coeff_hi[si][0] = 0.0;
    a6_iv_t rp_iv = a6_iv_pt(1.0L);
    a6_iv_t rho_hi_iv = a6_iv_pt(rho_iv.hi);
    a6_iv_t rhp_pow = rho_hi_iv;
    for(int r=0; r<64; r++){
      /* Geometric upper tail alone: E_r(rho) <= rho_hi^(r+1) / ((r+1) * (1 - rho)) */
      a6_iv_t tail_iv = a6_iv_div_pos(rhp_pow, a6_iv_mul(a6_iv_pt((long double)(r + 1)), one_m_rho));
      if(!a6_iv_ok(tail_iv)) return 0;
      double base_lo = a6_iv_to_d_lo(a6_iv_sub(logR_iv, a6_iv_mul(a6_iv_pt(2.0L), a6_iv_pt(tail_iv.hi))));
      if(!isfinite(base_lo)) return 0;
      a6c_astra_base_lo[si][r] = base_lo;
      rhp_pow = a6_iv_mul(rhp_pow, rho_hi_iv);
      if(!a6_iv_ok(rhp_pow)) return 0;
      if(r >= 1){
        rp_iv = a6_iv_mul(rp_iv, rho_iv);
        a6_iv_t c_iv = a6_iv_div_pos(rp_iv, a6_iv_pt((long double)r * (long double)t));
        if((r & 1) == 0) c_iv = a6_iv_neg(c_iv);
        double clo = a6_iv_to_d_lo(c_iv);
        double chi = a6_iv_to_d_hi(c_iv);
        if(!isfinite(clo) || !isfinite(chi) || clo > chi) return 0;
        a6c_astra_coeff_lo[si][r] = clo;
        a6c_astra_coeff_hi[si][r] = chi;
      }
    }
  }
  a6c_astra_tab_ok = 1;
  return 1;
}

typedef struct {
  int max_m, n_cur, is_A, delta, budget, Lpow_max_ok;
  double w_m1, w_p1, M_hi, A_lo, half_A_lo, eps_heur, eps_psd;
  long double w_m1_ld, w_p1_ld;
  double q0_lb_lo, q4_lb_lo;
  int has_q0_lb, has_q4_lb;
  double c_lo[64], c_hi[64];
  double nu_mlo[64], nu_mhi[64];
  int m_ready[64];
  double nu_lo[64], nu_hi[64];
  __int128 G_i128[64], D_i128[64], Lpow_i128[64];
  a6_iv_t g_iv[64];
  a6_iv_t D_iv[64];
  double phi[64][64], beta[64];
  int psd_ok[64];
} a6c_astra_ctx_t;

static inline int a6c_astra_compute_nu_bounds(a6c_astra_ctx_t *ctx, int m){
  if(ctx->m_ready[m]) return (ctx->nu_mlo[m] <= ctx->nu_mhi[m]);
  ctx->m_ready[m] = 1;
  double M_hi = ctx->M_hi, half_A_lo = ctx->half_A_lo;
  double lo_t = -M_hi, hi_t = M_hi;
  int K = ctx->n_cur / m;
  int si_start = (K == 1) ? 3 : ((K == 2) ? 1 : 0);
  for(int si = si_start; si < ASTRA_NS; si++){
    double se_lo = 0.0, se_hi = 0.0, so_lo = 0.0, so_hi = 0.0;
    int ok = 1;
    for(int r = 1; r <= K; r++){
      int idx = r * m;
      if(idx >= 64 || r >= 64){ ok = 0; break; }
      double cl = a6c_astra_coeff_lo[si][r], ch = a6c_astra_coeff_hi[si][r];
      double ml = ctx->c_lo[idx], mh = ctx->c_hi[idx];
      double p0 = a6_cert_mul_lo(cl, ml), p1 = a6_cert_mul_lo(cl, mh);
      double p2 = a6_cert_mul_lo(ch, ml), p3 = a6_cert_mul_lo(ch, mh);
      double tlo = a6_cert_fmin_checked(a6_cert_fmin_checked(p0, p1, &ok),
                                        a6_cert_fmin_checked(p2, p3, &ok), &ok);
      double q0 = a6_cert_mul_hi(cl, ml), q1 = a6_cert_mul_hi(cl, mh);
      double q2 = a6_cert_mul_hi(ch, ml), q3 = a6_cert_mul_hi(ch, mh);
      double thi = a6_cert_fmax_checked(a6_cert_fmax_checked(q0, q1, &ok),
                                        a6_cert_fmax_checked(q2, q3, &ok), &ok);
      if(!ok || !isfinite(tlo) || !isfinite(thi)){ ok = 0; break; }
      if(r & 1){
        so_lo = a6_cert_add_lo(so_lo, tlo);
        so_hi = a6_cert_add_hi(so_hi, thi);
      } else {
        se_lo = a6_cert_add_lo(se_lo, tlo);
        se_hi = a6_cert_add_hi(se_hi, thi);
      }
    }
    if(!ok || !isfinite(se_lo) || !isfinite(se_hi) || !isfinite(so_lo) || !isfinite(so_hi)) continue;
    double base_lo = a6c_astra_base_lo[si][K];
    double sM_hi = a6_cert_mul_hi(astra_s_vals[si], M_hi);
    if(!isfinite(base_lo) || !isfinite(sM_hi)) continue;
    double arg_p = a6_cert_add_lo(a6_cert_add_lo(base_lo, se_lo), so_lo);
    double arg_m = a6_cert_sub_lo(a6_cert_add_lo(base_lo, se_lo), so_hi);
    double ep_lo = 0.0, em_lo = 0.0;
    if(a6_cert_exp_lo(&a6c_logtab, arg_p, &ep_lo)){
      double lb_p = a6_cert_sub_lo(a6_cert_mul_lo(half_A_lo, ep_lo), sM_hi);
      if(isfinite(lb_p) && lb_p > lo_t) lo_t = lb_p;
    }
    if(a6_cert_exp_lo(&a6c_logtab, arg_m, &em_lo)){
      double lb_m = a6_cert_sub_lo(a6_cert_mul_lo(half_A_lo, em_lo), sM_hi);
      if(isfinite(lb_m) && -lb_m < hi_t) hi_t = -lb_m;
    }
  }
  if(m == 1){
    if(ctx->has_q0_lb && isfinite(ctx->q0_lb_lo)){
      double lb_p = a6_cert_sub_lo(a6_cert_mul_lo(half_A_lo, ctx->q0_lb_lo), M_hi);
      if(isfinite(lb_p) && lb_p > lo_t) lo_t = lb_p;
    }
    if(ctx->has_q4_lb && isfinite(ctx->q4_lb_lo)){
      double lb_m = a6_cert_sub_lo(a6_cert_mul_lo(half_A_lo, ctx->q4_lb_lo), M_hi);
      if(isfinite(lb_m) && -lb_m < hi_t) hi_t = -lb_m;
    }
  }
  if(ctx->eps_heur < 0.03){
    double two_t = (double)(2 * t);
    double u_lo = a6_cert_div_lo(ctx->c_lo[m], two_t);
    double u_hi = a6_cert_div_hi(ctx->c_hi[m], two_t);
    if(isfinite(u_lo) && isfinite(u_hi)){
      if(u_lo < -1.0) u_lo = -1.0;
      if(u_hi >  1.0) u_hi =  1.0;
      if(u_lo <= u_hi){
        double u_mid = 0.5 * (u_lo + u_hi);
        double s_opt = 1.0 + sqrt(fmax(1e-12, (1.0 - ctx->eps_heur) * (1.0 - u_mid * u_mid) / (2.0 * ctx->eps_heur)));
        if(isfinite(s_opt) && s_opt > 7.5 && s_opt < 1e12){
          double sp1_lo = a6_cert_add_lo(s_opt, 1.0);
          double sm1_lo = a6_cert_sub_lo(s_opt, 1.0);
          double lsp1_lo = 0.0, lsp1_hi = 0.0, lsm1_lo = 0.0, lsm1_hi = 0.0;
          if(sp1_lo > 0.0 && sm1_lo > 0.0
             && a6_cert_log_bounds(&a6c_logtab, sp1_lo, &lsp1_lo, &lsp1_hi)
             && a6_cert_log_bounds(&a6c_logtab, sm1_lo, &lsm1_lo, &lsm1_hi)){
            /* ln(s+1) > ln(s-1), so min for lp is at u_lo and min for lm is at u_hi. */
            double lp_lo = a6_cert_add_lo(
                a6_cert_mul_lo(a6_cert_mul_lo(0.5, a6_cert_add_lo(1.0, u_lo)), lsp1_lo),
                a6_cert_mul_lo(a6_cert_mul_lo(0.5, a6_cert_sub_lo(1.0, u_lo)), lsm1_lo));
            double lm_lo = a6_cert_add_lo(
                a6_cert_mul_lo(a6_cert_mul_lo(0.5, a6_cert_sub_lo(1.0, u_hi)), lsp1_lo),
                a6_cert_mul_lo(a6_cert_mul_lo(0.5, a6_cert_add_lo(1.0, u_hi)), lsm1_lo));
            double sM_hi = a6_cert_mul_hi(s_opt, M_hi);
            double ep_lo = 0.0, em_lo = 0.0;
            if(isfinite(sM_hi) && a6_cert_exp_lo(&a6c_logtab, lp_lo, &ep_lo)){
              double lb_p = a6_cert_sub_lo(a6_cert_mul_lo(ctx->A_lo, ep_lo), sM_hi);
              if(isfinite(lb_p) && lb_p > lo_t) lo_t = lb_p;
            }
            if(isfinite(sM_hi) && a6_cert_exp_lo(&a6c_logtab, lm_lo, &em_lo)){
              double lb_m = a6_cert_sub_lo(a6_cert_mul_lo(ctx->A_lo, em_lo), sM_hi);
              if(isfinite(lb_m) && -lb_m < hi_t) hi_t = -lb_m;
            }
          }
        }
      }
    }
  }
  ctx->nu_mlo[m] = lo_t;
  ctx->nu_mhi[m] = hi_t;
  return (lo_t <= hi_t);
}

static inline int a6c_astra_seed_g_iv(a6c_astra_ctx_t *ctx, int m){
  for(int i=0; i<=m; i++){
    a6_iv_t g = a6_iv_i128(ctx->G_i128[i]);
    a6_iv_t ip;
    if(a6c_astra_ipL_iv(i + 1, &ip)){
      g = a6_iv_div_pos(g, ip);
    } else {
      a6_iv_t Liv = a6_iv_pt((long double)L);
      for(int j=0; j<i+1; j++){
        g = a6_iv_div_pos(g, Liv);
        if(!a6_iv_ok(g)) return 0;
      }
    }
    if(!a6_iv_ok(g)) return 0;
    ctx->g_iv[i] = g;
  }
  return 1;
}

static inline int a6c_astra_nu_to_mu(a6_iv_t w_off_iv, double nu_lo, double nu_hi,
                                     double *mu_lo_out, double *mu_hi_out){
  if(!isfinite(nu_lo) || !isfinite(nu_hi) || nu_lo > nu_hi) return 0;
  a6_iv_t mu_iv = a6_iv_add(a6_iv_mk((long double)nu_lo, (long double)nu_hi), w_off_iv);
  double mlo = a6_iv_to_d_lo(mu_iv);
  double mhi = a6_iv_to_d_hi(mu_iv);
  if(!isfinite(mlo) || !isfinite(mhi) || mlo > mhi) return 0;
  *mu_lo_out = mlo;
  *mu_hi_out = mhi;
  return 1;
}

static int a6c_astra_dfs(a6c_astra_ctx_t *ctx, int m, int iv_mode){
  A6C_COUNT(a8_dfs_nodes);
  if(m > ctx->max_m) return 1;
  if(ctx->budget <= 0){ astra_budget_hits++; a6c_m1_budget_hits++; return 1; }
  ctx->budget--;

  if(!a6c_astra_compute_nu_bounds(ctx, m)) return 0;
  double nu_lo = ctx->nu_mlo[m], nu_hi = ctx->nu_mhi[m];
  a6_iv_t w_off_iv = (m & 1)
      ? a6_iv_sub(a6_iv_pt(ctx->w_p1_ld), a6_iv_pt(ctx->w_m1_ld))
      : a6_iv_add(a6_iv_pt(ctx->w_m1_ld), a6_iv_pt(ctx->w_p1_ld));
  if(!a6_iv_ok(w_off_iv)){ a6c_m1_guard++; return 1; }

  double mu_lo = 0.0, mu_hi = 0.0;
  if(!a6c_astra_nu_to_mu(w_off_iv, nu_lo, nu_hi, &mu_lo, &mu_hi)){
    a6c_m1_guard++;
    return 1;
  }

  __int128 H = 0;
  a6_iv_t ipL_mp1 = a6_iv_bad(), ipL_mp2 = a6_iv_bad();
  a6_iv_t B_iv = a6_iv_bad();
  if(!iv_mode){
    if(m >= 1 && m <= 32 && m + 2 <= ctx->n_cur + 1
       && ctx->Lpow_max_ok && ctx->Lpow_i128[m + 1] > 0
       && a6c_astra_ipL_iv(m + 1, &ipL_mp1)
       && a6c_astra_ipL_iv(m + 2, &ipL_mp2)
       && a6_cert_a8_horner(m, ctx->G_i128, ctx->D_i128, (__int128)L, &H)){
      B_iv = a6_iv_div_pos(a6_iv_i128(H), ipL_mp1);
      if(!a6_iv_ok(B_iv)){
        iv_mode = 1;
        if(!a6c_astra_seed_g_iv(ctx, m)){ a6c_m1_guard++; return 1; }
      } else {
        a6c_a8_horner_ok++;
      }
    } else {
      a6c_a8_horner_ovf++;
      iv_mode = 1;
      if(!a6c_astra_seed_g_iv(ctx, m)){ a6c_m1_guard++; return 1; }
    }
  }
  if(iv_mode){
    a6c_m1_iv_fallback++;
    B_iv = a6_iv_pt(0.0L);
    for(int i=0; i<=m; i++){
      B_iv = a6_iv_add(B_iv, a6_iv_mul(ctx->g_iv[i], ctx->D_iv[m + 2 - i]));
      if(!a6_iv_ok(B_iv)){ a6c_m1_guard++; return 1; }
    }
  }

  long long c_lo = 0, c_hi = 0;
  a6_cert_outcome_t wst = a6_cert_a8_c_window(B_iv, L, m, mu_lo, mu_hi, &c_lo, &c_hi);
  if(wst == A6_CERT_DEAD) return 0;
  if(wst == A6_CERT_UND){ a6c_m1_guard++; return 1; }

  int k = m - 1;
  if(c_hi - c_lo > 2 && ctx->psd_ok[k]){
    a6c_m1_psd_calls++;
    double psd_nlo = 0.0, psd_nhi = 0.0;
    a6_cert_outcome_t pst = a6_cert_a8_psd_bounds(
        k, ctx->phi[k], ctx->nu_lo, ctx->nu_hi, &psd_nlo, &psd_nhi);
    if(pst == A6_CERT_DEAD){ a6c_m1_psd_cuts++; return 0; }
    if(pst == A6_CERT_ALIVE){
      if(psd_nlo > nu_lo) nu_lo = psd_nlo;
      if(psd_nhi < nu_hi) nu_hi = psd_nhi;
      if(nu_lo > nu_hi){ a6c_m1_psd_cuts++; return 0; }
      if(a6c_astra_nu_to_mu(w_off_iv, nu_lo, nu_hi, &mu_lo, &mu_hi)){
        long long c_lo2 = 0, c_hi2 = 0;
        a6_cert_outcome_t wst2 = a6_cert_a8_c_window(B_iv, L, m, mu_lo, mu_hi, &c_lo2, &c_hi2);
        if(wst2 == A6_CERT_DEAD){ a6c_m1_psd_cuts++; return 0; }
        if(wst2 == A6_CERT_ALIVE){
          if(c_lo2 > c_lo) c_lo = c_lo2;
          if(c_hi2 < c_hi) c_hi = c_hi2;
          if(c_lo > c_hi){ a6c_m1_psd_cuts++; return 0; }
        }
      }
    }
  }

  long long c_mid = (c_lo + c_hi) / 2;
  long long span = c_hi - c_lo;
  for(long long step = 0; step <= span; step++){
    long long c;
    if(step == 0) c = c_mid;
    else {
      long long dlt = (step + 1) / 2;
      c = (step & 1) ? (c_mid + dlt) : (c_mid - dlt);
      if(c < c_lo || c > c_hi){
        c = (step & 1) ? (c_mid - dlt) : (c_mid + dlt);
        if(c < c_lo || c > c_hi) continue;
      }
    }

    int child_iv_mode = iv_mode;
    double nlo = 0.0, nhi = 0.0;
    if(!iv_mode){
      __int128 G_next = 0;
      if(a6_cert_a8_exact_child(H, c, ctx->Lpow_i128[m + 1], ipL_mp2,
                                ctx->Lpow_i128[2], m, w_off_iv,
                                &G_next, &nlo, &nhi)){
        ctx->G_i128[m + 1] = G_next;
        child_iv_mode = 0;
        a6c_m1_exact_steps++;
      } else {
        if(!a6c_astra_seed_g_iv(ctx, m)){ a6c_m1_guard++; return 1; }
        if(!a6_cert_a8_iv_child(B_iv, c, L, m, w_off_iv,
                                &ctx->g_iv[m + 1], &nlo, &nhi)){
          a6c_m1_guard++;
          return 1;
        }
        child_iv_mode = 1;
        a6c_m1_iv_fallback++;
      }
    } else {
      if(!a6_cert_a8_iv_child(B_iv, c, L, m, w_off_iv,
                              &ctx->g_iv[m + 1], &nlo, &nhi)){
        a6c_m1_guard++;
        return 1;
      }
      child_iv_mode = 1;
    }

    ctx->nu_lo[m] = nlo;
    ctx->nu_hi[m] = nhi;

    /* Heuristic Levinson update ONLY — never rejects candidates on om < -1e-5. */
    if(ctx->psd_ok[k] && ctx->beta[k] > 0.0){
      double pred = 0.0;
      for(int i=0; i<k; i++) pred += ctx->phi[k][i] * (0.5 * (ctx->nu_lo[i+1] + ctx->nu_hi[i+1]));
      double mut_m = 0.5 * (nlo + nhi);
      double num = pred + mut_m;
      double al = num / ctx->beta[k];
      double om = 1.0 - al * al;
      if(isfinite(om) && om > 1e-5 && ctx->beta[k] * om > ctx->eps_psd){
        ctx->phi[m][0] = 0.0;
        for(int i=0; i<=k; i++) ctx->phi[m][i+1] = ctx->phi[k][i];
        for(int i=0; i<=k; i++) ctx->phi[m][i] -= al * ctx->phi[k][k-i];
        ctx->beta[m] = ctx->beta[k] * om;
        ctx->psd_ok[m] = 1;
      } else {
        ctx->psd_ok[m] = 0;
      }
    } else {
      ctx->psd_ok[m] = 0;
    }

    if(a6c_astra_dfs(ctx, m + 1, child_iv_mode)) return 1;
    if(ctx->budget <= 0) return 1;
  }
  return 0;
}

static int a6c_astra_branch_feasible(
    int n, int is_A, int delta, double logD_hi,
    double Q0_hi, int hq0, double Q4_hi, int hq4){
  A6C_TIME(a8_setup);
  int max_m = n - 1;
  if(max_m < 1) return 1;
  if(!a6c_astra_tab_ok || !a6c_logtab.ok || !isfinite(logD_hi)
     || !a6c_slice.valid || a6c_slice.gen != a6c_slice_gen){
    a6c_m1_guard++;
    return 1;
  }
  if((delta && (!hq0 || !isfinite(Q0_hi) || Q0_hi <= 0.0))
     || (is_A && (!hq4 || !isfinite(Q4_hi) || Q4_hi <= 0.0))){
    a6c_m1_guard++;
    return 1;
  }
  double logL_hi = 0.0;
  if(!a6c_astra_logL_hi(&logL_hi)){
    a6c_m1_guard++;
    return 1;
  }

  __int128 tmp1 = 0, tmp2 = 0, a1_i = 0, tk_i = 0, two_a1 = 0, tk_2L = 0, L2_i = 0, f0_num = 0;
  if(__builtin_mul_overflow((__int128)2 * (__int128)t, (__int128)L, &tmp1)
     || __builtin_sub_overflow(tmp1, (__int128)E_[1], &tmp2)
     || __builtin_add_overflow(tmp2, delta ? (__int128)L : (__int128)0, &a1_i)
     || __builtin_add_overflow((__int128)trace_k, is_A ? (__int128)1 : (__int128)0, &tk_i)
     || __builtin_mul_overflow((__int128)2, a1_i, &two_a1)
     || __builtin_mul_overflow(tk_i, (__int128)2 * (__int128)L, &tk_2L)
     || __builtin_mul_overflow((__int128)L, (__int128)L, &L2_i)
     || __builtin_sub_overflow(two_a1, tk_2L, &tmp1)
     || __builtin_sub_overflow(tmp1, L2_i, &f0_num)){
    a6c_m1_guard++;
    return 1;
  }
  a6_iv_t F0_iv = a6_iv_div_pos(a6_iv_i128(f0_num), a6_iv_i128(L2_i));
  if(!a6_iv_ok(F0_iv)){ a6c_m1_guard++; return 1; }
  if(F0_iv.hi <= 0.0L) return 0;

  long double w_m1_ld = 0.0L, w_p1_ld = 0.0L;
  if(delta){
    a6_iv_t d0 = a6_iv_mul(a6_iv_pt(is_A ? 2.0L : 1.0L), a6_iv_pt((long double)Q0_hi));
    a6_iv_t w0 = a6_iv_div_pos(a6_iv_pt(1.0L), d0);
    if(!a6_iv_ok(w0) || w0.lo < 0.0L){ a6c_m1_guard++; return 1; }
    w_m1_ld = w0.lo;
  }
  if(is_A){
    a6_iv_t d4 = a6_iv_mul(a6_iv_pt(delta ? 2.0L : 1.0L), a6_iv_pt((long double)Q4_hi));
    a6_iv_t w4 = a6_iv_div_pos(a6_iv_pt(1.0L), d4);
    if(!a6_iv_ok(w4) || w4.lo < 0.0L){ a6c_m1_guard++; return 1; }
    w_p1_ld = w4.lo;
  }
  a6_iv_t M_iv = a6_iv_sub(a6_iv_sub(F0_iv, a6_iv_pt(w_m1_ld)), a6_iv_pt(w_p1_ld));
  if(!a6_iv_ok(M_iv)){ a6c_m1_guard++; return 1; }
  if(M_iv.hi <= 0.0L) return 0;
  double M_hi = a6_iv_to_d_hi(M_iv);
  if(!isfinite(M_hi) || M_hi <= 0.0){ a6c_m1_guard++; return 1; }

  int d_deg = 2 * t + delta + (is_A ? 3 : 2);
  double num_hi = a6_cert_add_hi(a6_cert_mul_hi((double)(d_deg + 2 * t), logL_hi), logD_hi);
  double arg_lo = a6_cert_div_lo(-num_hi, (double)(2 * t));
  double e_lo = 0.0;
  if(!isfinite(arg_lo) || !a6_cert_exp_lo(&a6c_logtab, arg_lo, &e_lo)){
    a6c_m1_guard++;
    return 1;
  }
  double A_lo = a6_cert_mul_lo((double)(2 * t), e_lo);
  if(!isfinite(A_lo) || A_lo < 0.0){ a6c_m1_guard++; return 1; }
  if(A_lo > M_hi) return 0;
  if(A_lo < astra_min_ratio * M_hi) return 1;

  a6c_astra_ctx_t ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.max_m = max_m;
  ctx.n_cur = n;
  ctx.is_A = is_A;
  ctx.delta = delta;
  ctx.budget = astra_budget;
  ctx.w_m1 = (double)w_m1_ld;
  ctx.w_p1 = (double)w_p1_ld;
  ctx.w_m1_ld = w_m1_ld;
  ctx.w_p1_ld = w_p1_ld;
  ctx.M_hi = M_hi;
  ctx.A_lo = A_lo;
  ctx.half_A_lo = a6_cert_mul_lo(0.5, A_lo);
  if(!isfinite(ctx.half_A_lo)){ a6c_m1_guard++; return 1; }
  ctx.eps_heur = (M_hi - A_lo) / M_hi;
  ctx.eps_psd = 1e-5 * (1.0 + M_hi);

  if(mode == MODE_A1B0 && a1b0_alive_on){
    if(is_A){
      ctx.has_q0_lb = a6c_slice.q_lb_ok[1][0];
      ctx.has_q4_lb = a6c_slice.q_lb_ok[1][0];
      ctx.q0_lb_lo = a6c_slice.q_lb_A1_lo;
      ctx.q4_lb_lo = a6c_slice.q_lb_A1_lo;
    } else {
      ctx.has_q0_lb = a6c_slice.q_lb_ok[1][1];
      ctx.has_q4_lb = a6c_slice.q_lb_ok[1][1];
      ctx.q0_lb_lo = a6c_slice.q_lb_B0_lo;
      ctx.q4_lb_lo = a6c_slice.q_lb_B0_lo;
    }
  } else {
    ctx.has_q0_lb = a6c_slice.q_lb_ok[0][0];
    ctx.has_q4_lb = a6c_slice.q_lb_ok[0][1];
    ctx.q0_lb_lo = a6c_slice.q0_lb_lo;
    ctx.q4_lb_lo = a6c_slice.q4_lb_lo;
  }

  for(int j=1; j<=n; j++){
    a6_iv_t ip;
    if(!a6c_astra_ipL_iv(j, &ip)){ a6c_m1_guard++; return 1; }
    a6_iv_t cj = a6_iv_div_pos(a6_iv_i128(SZ_[j]), ip);
    double clo = a6_iv_to_d_lo(cj);
    double chi = a6_iv_to_d_hi(cj);
    if(!isfinite(clo) || !isfinite(chi) || clo > chi){ a6c_m1_guard++; return 1; }
    ctx.c_lo[j] = clo;
    ctx.c_hi[j] = chi;
    ctx.m_ready[j] = 0;
  }

  int hok = (n >= 1 && n <= 62 && max_m >= 1 && max_m <= n - 1 && max_m <= 32);
  ctx.Lpow_max_ok = 0;
  if(hok){
    ctx.Lpow_i128[0] = 1;
    int lok = 1;
    for(int j=1; j<=max_m+2; j++){
      __int128 p = 0;
      if(__builtin_mul_overflow(ctx.Lpow_i128[j-1], (__int128)L, &p)){ lok = 0; break; }
      ctx.Lpow_i128[j] = p;
    }
    ctx.Lpow_max_ok = lok;
  }

  __int128 Ap_i[64];
  a6_iv_t Ap_iv[64];
  for(int j=0; j<=n; j++){
    a6_iv_t v_iv = a6_iv_i128(AZ_[j]);
    if(delta && j >= 1) v_iv = a6_iv_add(v_iv, a6_iv_i128(AZ_[j-1]));
    if(!a6_iv_ok(v_iv)){ a6c_m1_guard++; return 1; }
    Ap_iv[j] = v_iv;
    if(hok){
      __int128 v = AZ_[j];
      if(delta && j >= 1 && __builtin_add_overflow(v, AZ_[j-1], &v)) hok = 0;
      Ap_i[j] = v;
    }
  }
  for(int j=0; j<=n; j++){
    a6_iv_t Hj_iv = is_A
        ? a6_iv_sub((j >= 1) ? Ap_iv[j-1] : a6_iv_pt(0.0L), Ap_iv[j])
        : a6_iv_neg(Ap_iv[j]);
    if(!a6_iv_ok(Hj_iv)){ a6c_m1_guard++; return 1; }
    ctx.D_iv[j + 1] = Hj_iv;
    if(hok){
      __int128 Hj = 0;
      if(is_A){
        __int128 prev = (j >= 1) ? Ap_i[j-1] : 0;
        if(__builtin_sub_overflow(prev, Ap_i[j], &Hj)) hok = 0;
      } else {
        if(__builtin_sub_overflow((__int128)0, Ap_i[j], &Hj)) hok = 0;
      }
      ctx.D_i128[j + 1] = Hj;
    }
  }

  __int128 g1 = 0;
  int iv_mode = 1;
  if(hok && ctx.Lpow_max_ok
     && a1_i >= INT64_MIN && a1_i <= INT64_MAX
     && a6_cert_a8_g1((int64_t)a1_i, (int64_t)trace_k, is_A, (int64_t)L, &g1)){
    ctx.G_i128[0] = -1;
    ctx.G_i128[1] = g1;
    iv_mode = 0;
  } else {
    a6_iv_t ip1, ip2;
    if(!a6c_astra_ipL_iv(1, &ip1) || !a6c_astra_ipL_iv(2, &ip2)){
      a6c_m1_guard++;
      return 1;
    }
    ctx.g_iv[0] = a6_iv_div_pos(a6_iv_pt(-1.0L), ip1);
    if(!a6_cert_a8_g1((int64_t)(a1_i >= INT64_MIN && a1_i <= INT64_MAX ? a1_i : 0),
                      (int64_t)trace_k, is_A, (int64_t)L, &g1)){
      a6_iv_t g1_num = a6_iv_sub(a6_iv_i128(a1_i),
                                 a6_iv_mul(a6_iv_i128(tk_i), a6_iv_pt((long double)L)));
      ctx.g_iv[1] = a6_iv_div_pos(g1_num, ip2);
    } else {
      ctx.g_iv[1] = a6_iv_div_pos(a6_iv_i128(g1), ip2);
    }
    if(!a6_iv_ok(ctx.g_iv[0]) || !a6_iv_ok(ctx.g_iv[1])){
      a6c_m1_guard++;
      return 1;
    }
  }

#ifdef A6C_TEST_FORCE_M1_IV
  if(!iv_mode){
    if(!a6c_astra_seed_g_iv(&ctx, 1)){ a6c_m1_guard++; return 1; }
    iv_mode = 1;
  }
#endif

  ctx.nu_lo[0] = A_lo;
  ctx.nu_hi[0] = M_hi;
  ctx.phi[0][0] = 1.0;
  ctx.beta[0] = M_hi;
  ctx.psd_ok[0] = (M_hi > ctx.eps_psd);

  {
    A6C_TIME(a8_dfs);
    return a6c_astra_dfs(&ctx, 1, iv_mode);
  }
}

static inline int a6c_astra_try_branch(int n, int ia, int dl, double *logD_io){
  if(a6c_astra_branch_feasible(n, ia, dl, *logD_io,
                               a6c_cand.Q0_hi, a6c_cand.hq0,
                               a6c_cand.Q4_hi, a6c_cand.hq4)){
    if(a6c_toep_tighten_cand(n, ia, dl, logD_io)){
      if(!a6c_astra_branch_feasible(n, ia, dl, *logD_io,
                                    a6c_cand.Q0_hi, a6c_cand.hq0,
                                    a6c_cand.Q4_hi, a6c_cand.hq4)){
        a6c_m1_toep_tight_prunes++;
        return 0;
      }
    }
    return 1;
  }
  return 0;
}

static inline int a6c_astra_mode_prune(int n, int *mask_io){
  if(!a6c_astra_tab_ok || a6c_cand.cand_gen != a6c_cand_gen
     || !a6c_slice.valid || a6c_slice.gen != a6c_slice_gen){
    a6c_m1_guard++;
    return 0;
  }
  if(mode == MODE_A0){
    if(!a6c_cand.have_logD){ a6c_m1_guard++; return 0; }
    int pr = !a6c_astra_try_branch(n, 1, 0, &a6c_cand.logD_hi);
    if(pr) a6c_m1_prunes++;
    return pr;
  }
  if(mode == MODE_A1){
    if(!a6c_cand.have_logD){ a6c_m1_guard++; return 0; }
    int pr = !a6c_astra_try_branch(n, 1, 1, &a6c_cand.logD_hi);
    if(pr) a6c_m1_prunes++;
    return pr;
  }
  if(mode == MODE_B0){
    if(!a6c_cand.have_logD){ a6c_m1_guard++; return 0; }
    int pr = !a6c_astra_try_branch(n, 0, 0, &a6c_cand.logD_hi);
    if(pr) a6c_m1_prunes++;
    return pr;
  }
  if(mode == MODE_B1){
    if(!a6c_cand.have_logD){ a6c_m1_guard++; return 0; }
    int pr = !a6c_astra_try_branch(n, 0, 1, &a6c_cand.logD_hi);
    if(pr) a6c_m1_prunes++;
    return pr;
  }
  if(mask_io){
    int cm = *mask_io;
    if(cm & ALIVE_A1){
      if(!a6c_cand.have_logD_A1){ a6c_m1_guard++; return 0; }
      if(a6c_astra_try_branch(n, 1, 1, &a6c_cand.logD_hi_A1)) return 0;
      cm &= ~ALIVE_A1;
    }
    if(cm & ALIVE_B0){
      if(!a6c_cand.have_logD_B0){ a6c_m1_guard++; return 0; }
      if(a6c_astra_try_branch(n, 0, 0, &a6c_cand.logD_hi_B0)){
        *mask_io = cm;
        return 0;
      }
      cm &= ~ALIVE_B0;
    }
    *mask_io = cm;
    a6c_m1_prunes++;
    return 1;
  }
  if(!a6c_cand.have_logD_A1 || !a6c_cand.have_logD_B0){ a6c_m1_guard++; return 0; }
  if(a6c_astra_try_branch(n, 1, 1, &a6c_cand.logD_hi_A1)) return 0;
  int pr = !a6c_astra_try_branch(n, 0, 0, &a6c_cand.logD_hi_B0);
  if(pr) a6c_m1_prunes++;
  return pr;
}

static inline int astra_mode_prune(int n, double Q0_max, double Q4_max, double ck0, double ck1, int *mask_io){
  astra_calls++;
  if(__builtin_expect(a6c_on,0)){
    a6c_a8_calls++;
    if(mode==MODE_A0) a6c_a8_shadow_g1(1, 0);
    else if(mode==MODE_A1) a6c_a8_shadow_g1(1, 1);
    else if(mode==MODE_B0) a6c_a8_shadow_g1(0, 0);
    else if(mode==MODE_B1) a6c_a8_shadow_g1(0, 1);
    else if(mode==MODE_A1B0){ a6c_a8_shadow_g1(1, 1); a6c_a8_shadow_g1(0, 0); }
    return a6c_astra_mode_prune(n, mask_io);
  }
  if(mode==MODE_A0){
    double lD = vb_ck_logD(1,0,ck1,ck0,Q0_max,Q4_max);
    if(tz_ok_[n]) lD = fmin(lD, vb_toep_logD(n,1,0,Q0_max,Q4_max));
    return !astra_branch_feasible(n, 1, 0, lD, Q0_max, Q4_max);
  }
  if(mode==MODE_A1){
    double lD = vb_ck_logD(1,1,ck1,ck0,Q0_max,Q4_max);
    if(tz_ok_[n]) lD = fmin(lD, vb_toep_logD(n,1,1,Q0_max,Q4_max));
    return !astra_branch_feasible(n, 1, 1, lD, Q0_max, Q4_max);
  }
  if(mode==MODE_B0){
    double lD = vb_ck_logD(0,0,ck0,ck0,Q0_max,Q4_max);
    if(tz_ok_[n]) lD = fmin(lD, vb_toep_logD(n,0,0,Q0_max,Q4_max));
    return !astra_branch_feasible(n, 0, 0, lD, Q0_max, Q4_max);
  }
  if(mode==MODE_B1){
    double lD = vb_ck_logD(0,1,ck1,ck0,Q0_max,Q4_max);
    if(tz_ok_[n]) lD = fmin(lD, vb_toep_logD(n,0,1,Q0_max,Q4_max));
    return !astra_branch_feasible(n, 0, 1, lD, Q0_max, Q4_max);
  }
  if(mask_io){
    int cm = *mask_io;
    if(cm & ALIVE_A1){
      double lDA = vb_ck_logD(1,1,ck1,ck0,Q0_max,Q4_max);
      if(tz_ok_[n]) lDA = fmin(lDA, vb_toep_logD(n,1,1,Q0_max,Q4_max));
      if(astra_branch_feasible(n, 1, 1, lDA, Q0_max, Q4_max)) return 0;
      cm &= ~ALIVE_A1;
    }
    if(cm & ALIVE_B0){
      double lDB = vb_ck_logD(0,0,ck0,ck0,Q0_max,Q4_max);
      if(tz_ok_[n]) lDB = fmin(lDB, vb_toep_logD(n,0,0,Q0_max,Q4_max));
      if(astra_branch_feasible(n, 0, 0, lDB, Q0_max, Q4_max)){ *mask_io = cm; return 0; }
      cm &= ~ALIVE_B0;
    }
    *mask_io = cm;
    return 1;
  }
  // MODE_A1B0: prune only if BOTH A1 and B0 are infeasible
  double lDA = vb_ck_logD(1,1,ck1,ck0,Q0_max,Q4_max);
  if(tz_ok_[n]) lDA = fmin(lDA, vb_toep_logD(n,1,1,Q0_max,Q4_max));
  if(astra_branch_feasible(n, 1, 1, lDA, Q0_max, Q4_max)) return 0;
  double lDB = vb_ck_logD(0,0,ck0,ck0,Q0_max,Q4_max);
  if(tz_ok_[n]) lDB = fmin(lDB, vb_toep_logD(n,0,0,Q0_max,Q4_max));
  return !astra_branch_feasible(n, 0, 0, lDB, Q0_max, Q4_max);
}

// Necessary interval for c_n from the energy-LP bank.  A constraint (v, req) reads
//   for every bank member m:  const_v + s_{n-1} + kappa_n (c_n + off_v)^2 >= req   =>   |c_n + off_v| <= R.
// Alternatives are OR-ed (hull), constraints inside an alternative are AND-ed.  Returns 0 if empty.
static inline int ck_c_interval(int n, double *clo, double *chi){
  double lo = 1e300, hi = -1e300;
  for(int a=0; a<ci_nalt; a++){
    double alo = -1e300, ahi = 1e300; int dead = 0;
    for(int q=0; q<ci_n_[a] && !dead; q++){
      int v = ci_v_[a][q]; double req = ci_req_[a][q];
      double R2 = 1e300;
      const double *sp = ck_s_[v][n-1];
      const double *kp_row = ck_kap_T_[n];
      for(int m=0;m<ck_nb;m++){
        double bud = ck_const_[v][m] + sp[m] - req;
        if(bud < 0.0){ dead = 1; break; }
        double kp = -kp_row[m];
        if(kp > 1e-300){ double r2 = bud / kp; if(r2 < R2) R2 = r2; }
      }
      if(dead) break;
      double R = (R2 < 1e290) ? sqrt(R2) : 1e150, off = ck_off(v, n);
      if(-off - R > alo) alo = -off - R;
      if(-off + R < ahi) ahi = -off + R;
    }
    if(dead || alo > ahi + 1e-9) continue;
    if(alo < lo) lo = alo;
    if(ahi > hi) hi = ahi;
  }
  if(lo > hi + 1e-9) return 0;
  *clo = lo; *chi = hi;
  return 1;
}

// Per-alternative variant of ck_c_interval for MODE_A1B0 with alive_mask.
// Alternative 0 = A1 (bit ALIVE_A1), alternative 1 = B0 (bit ALIVE_B0).
// Clears any dead alternative from *mask_io and outputs its [alt_lo[a], alt_hi[a]].
static inline int ck_c_interval_a1b0(int n, int *mask_io, double alt_lo[2], double alt_hi[2]){
  int cm = *mask_io;
  for(int a=0; a<2; a++){
    if(!(cm & (1 << a))) continue;
    int v = ci_v_[a][0]; double req = ci_req_[a][0];
    double R2 = 1e300; int dead = 0;
    const double *sp = ck_s_[v][n-1];
    const double *kp_row = ck_kap_T_[n];
    for(int m=0;m<ck_nb;m++){
      double bud = ck_const_[v][m] + sp[m] - req;
      if(bud < 0.0){ dead = 1; break; }
      double kp = -kp_row[m];
      if(kp > 1e-300){ double r2 = bud / kp; if(r2 < R2) R2 = r2; }
    }
    if(dead){ cm &= ~(1 << a); continue; }
    double R = (R2 < 1e290) ? sqrt(R2) : 1e150, off = ck_off(v, n);
    alt_lo[a] = -off - R;
    alt_hi[a] = -off + R;
  }
  *mask_io = cm;
  return (cm != 0);
}

// S-mode level test.  Returns 1 if every completion of the prefix violates the factored
// AM-GM bound (or coprimality to F).  s := log( Delta_rem f0^delta f4^is_A prod_{g in S} R_g ).
static inline int smode_prune(int n, double Q0_max, double Q4_max){
  double Bv[VMAX];
  for(int v=0; v<ck_nvar; v++) Bv[v] = ck_level(v, n);
  double smax = Bv[0];
  if(sm_vns >= 0){
    double ext = (sm_delta ? (cur_logQ0 - logL) : 0.0) + (sm_isA ? (cur_logQ4 - logL) : 0.0);
    if(Bv[sm_vns] + ext < smax) smax = Bv[sm_vns] + ext;
  }
  for(int i=0;i<sm_nF;i++){
    double u = Bv[sm_vF_[i]] - sm_mult_[i]*sm_rhomin_[i];
    if(u < smax) smax = u;
  }
  double Nr = 2.0*t, F = cur_F0*(1.0+1e-6);
  double c0 = (sm_delta ? 1.0/(sm_cm1*Q0_max) : 0.0) + (sm_isA ? 1.0/(sm_cp1*Q4_max) : 0.0);
  double rem = Nr*exp((sm_remc - smax)/Nr);
  if(c0 + rem > F) return 1;
  if(sm_nS == 0) return 0;
  // fixed-factor terms:  rho_g <= Bv[g] - s   (variant g bounds s + rho_g)
  double fx = 0.0, dfx = 0.0;
  for(int i=0;i<sm_nF;i++) if(sm_FinS_[i]){
    double tg = sm_a_[i]*exp((smax - Bv[sm_vF_[i]])/sm_e_[i]);
    fx += tg; dfx += tg/sm_e_[i];
  }
  if(c0 + rem + fx <= F) return 0;
  // phi(s) = c0 + rem(s) + fx(s) is convex; minimise over s <= smax
  if(dfx - rem/Nr <= 0.0) return 1;                 // phi decreasing at smax: min at smax, > F
  double a = smax - 400.0, b = smax;
  { // phi'(a) >= 0  =>  phi >= rem(a) everywhere on s <= smax
    double rema = Nr*exp((sm_remc - a)/Nr), da = 0.0;
    for(int i=0;i<sm_nF;i++) if(sm_FinS_[i]) da += sm_a_[i]*exp((a - Bv[sm_vF_[i]])/sm_e_[i])/sm_e_[i];
    if(da - rema/Nr >= 0.0) return (c0 + rema > F);
  }
  for(int it=0; it<48; it++){
    double mid = 0.5*(a+b), remm = Nr*exp((sm_remc - mid)/Nr), dm = 0.0;
    for(int i=0;i<sm_nF;i++) if(sm_FinS_[i]) dm += sm_a_[i]*exp((mid - Bv[sm_vF_[i]])/sm_e_[i])/sm_e_[i];
    if(dm - remm/Nr < 0.0) a = mid; else b = mid;
  }
  // minimiser s* in [a,b]:  phi(s*) >= c0 + rem(b) + fx(a)
  double lbmin = c0 + Nr*exp((sm_remc - b)/Nr);
  for(int i=0;i<sm_nF;i++) if(sm_FinS_[i]) lbmin += sm_a_[i]*exp((a - Bv[sm_vF_[i]])/sm_e_[i]);
  return (lbmin > F);
}

// ---- v0.5 tail penalty: the unknown middle coefficients cannot zero the next power sums ----
// Write Ahat(x) = sum_i a_i x^i (a_i = A_i/L, palindromic, a_0 = 1).  With a_0..a_p known and
// U(x) = sum_{j>p} a_j x^j,   -sum_k c_k x^k / k = log Ahat = log Ahat_p + U/Ahat_p + O(x^{2p+2}),
// so for p < k <= 2p+1 the power sum c_k is an AFFINE function of the unknown a_{p+1..t}:
//     c_k = c^{(p)}_k - k sum_{j=p+1}^{k} a_j h_{k-j},     1/Ahat_p = sum_m h_m x^m,
// (c^{(p)}_k = power sums of the truncated Ahat_p; a_j = a_{2t-j} for j > t).
// At a level-n node (p = n-1 known, A_n the candidate) the rows k = n+1..2n-1 are affine in
// A_n and in the u = t-n later unknowns.  With more rows than unknowns the tail energy
//     sum_{k=n+1}^{2n-1} |kappa_k| (c_k + off_k)^2
// has a positive minimum over the later unknowns, a quadratic in A_n, and the energy-LP bound
// (valid for every truncation order) improves by it.
// Rigor: rows are built exactly in __int128 (scaled by L^k; a row that could overflow ends the
// list, which only weakens the bound).  The minimum is bounded below by a dual certificate:
// for ANY lambda,  sum_k w_k r_k^2 >= (lambda.b + (G^T lambda).x)^2 / sum_k lambda_k^2/w_k,
// with |x_j| = |A_j| <= L*C(2t,j).  lambda comes from a Gram-Schmidt projection done once per
// node (double, refined in long double); its inexactness only enters through explicitly
// bounded terms, so it affects the strength of the bound but not its validity.
// The penalty is evaluated per candidate in O(1), before any other per-candidate work.
// ENUM_Q_TAIL=0 switches it off (v0.4 tree).
#define TPU 8
int tp_on=1, tp_nm=0, tp_mem_[4], tp_min_w=1;
double toep_gate=0.80;
int lat_on=1, lat_max_u=4, lat_quad=1, lat_budget=64;
double lat_slack=15.0;
long long lat_prunes=0, lat_quad_prunes=0;
typedef struct {
  int ok, u, m, vv;
  double R[TPU][TPU], y0[TPU], y1[TPU], err[TPU];
} lat_coef_t;
lat_coef_t lat_cf_[64][2];
int lat_ready_[64];
long double lat_a_[64][64];   // precomputed A_j / L for j=1..n-1 at level n
long double lat_x0_[64];      // x0 as long double at level n
__int128 HZ_[64], AZL_[64];   // H_m = L^m h_m (fixed by A_1..A_m);  AZL_i = A_i L^{i-1}
double hzm_[64], azlm_[64], azm_[64], szm_[64], lpd_[64];   // magnitudes (double)
long double inv_ipowL_[64];   // precomputed 1/L^k to avoid long-double division in tp_build
int hz_ok_[64];
long double tp_B_[64];        // |A_j| <= L*C(2t,j)
long double tp_sw_[4][64];    // sqrt(|kappa_k|) per member
long long tp_prunes=0, tp_nodes=0, ep_prunes=0, ep_fast_accept=0, ep_fast_fallback=0;
int ep_on=1;
typedef struct { int ok; double r, d0, d1, err; } ep_coef_t;
ep_coef_t ep_cf_[64][4];
int ep_ready_[64];
__int128 ep_href0_[64];
typedef struct { long double n0,n1,n2,d0,d1,d2,d1a,e0,e1,e2; } tp_coef_t;
tp_coef_t tp_cf_[64][4][2];   // [level][member][variant]
int tp_ready_[64];

/* === WS-L BEGIN === */
#define A6C_TP_MAXR 16   /* nr <= 14 under n <= 15, t <= 17 */

typedef struct {
  int ok, m, vv, nr;
  uint64_t slice_gen, prefix_gen, tp_gen;
  double n0, n1, n2, e0, e1, e2;
  double d0_hi, d1, d1_err, d2_hi;
  double lb[A6C_TP_MAXR], lg[A6C_TP_MAXR]; /* exact stored dual vectors for E7/E9 Gram */
} a6c_tp_cf_t;

typedef struct {
  int ok, u, m, vv, ia, dl;
  uint64_t slice_gen, prefix_gen, tp_gen;
  long long B_int[4];                      /* exact L * C(2t, n+1+i) < 2^40 */
  double R[4][4];                          /* upper triangular, R[z][z] > 0 */
  double err_box[4];                       /* includes sub-, diag (i==z), and super-diag */
  double y0[4], eps_y0[4], y1[4], eps_y1[4];
  double row_Q[4], p0_hi[4], p1_hi[4];     /* outward Gram row sums & dual cross bounds */
} a6c_lat_cf_t;

typedef struct {
  int ok, m;
  uint64_t slice_gen, prefix_gen, tp_gen;
  long long B_ep;                          /* B_{u-1} + 2 sum_{i<u-1} B_i < 2^42 */
  double r_d, err_ep;                      /* positive slope + separate U_i residual + slope_err*B_ep */
  double d0, eps_d0, d1, eps_d1;
  double gq_ep, p0_ep, p1_ep;              /* 2-vector Gram terms */
} a6c_ep_cf_t;

typedef struct {
  const a6c_lat_cf_t *lc;
  int n, budget;
  double M_hi;
  double y[4], y_err[4];
  long long x[4];
} a6c_lat_ctx_t;

static long long a6c_tp_early_prunes = 0, a6c_tp_post_prunes = 0, a6c_tp_guard = 0;
static long long a6c_lat_prunes = 0, a6c_lat_leaf_kills = 0, a6c_lat_budget_keeps = 0, a6c_lat_guard = 0;
static long long a6c_ep_prunes = 0, a6c_ep_pole_skips = 0, a6c_ep_guard = 0;

static a6c_tp_cf_t  a6c_tp_cf[64][4][2];
static a6c_lat_cf_t a6c_lat_cf[64][2];
static a6c_ep_cf_t  a6c_ep_cf[64][4];
static int          a6c_tp_ready[64];
static int          a6c_lat_ready[64];
static int          a6c_ep_ready[64];
static int          a6c_ep_href_ok[64];
static __int128     a6c_ep_href0[64];
static long long    a6c_tp_E0[64];

static void a6c_l_invalidate(void){
  for(int n=0; n<64; n++){
    a6c_tp_ready[n] = 0;
    a6c_lat_ready[n] = 0;
    a6c_ep_ready[n] = 0;
    a6c_ep_href_ok[n] = 0;
    hz_ok_[n] = 0;
    for(int q=0; q<4; q++){
      a6c_ep_cf[n][q].ok = 0;
      for(int v=0; v<2; v++) a6c_tp_cf[n][q][v].ok = 0;
    }
    for(int v=0; v<2; v++) a6c_lat_cf[n][v].ok = 0;
  }
}

static void a6c_l_print_stats(void){
  if(!a6c_on) return;
  fprintf(stderr,
          " a6c_tp_early_prunes=%lld a6c_tp_post_prunes=%lld a6c_tp_guard=%lld"
          " a6c_lat_prunes=%lld a6c_lat_leaf_kills=%lld a6c_lat_budget_keeps=%lld a6c_lat_guard=%lld"
          " a6c_ep_prunes=%lld a6c_ep_pole_skips=%lld a6c_ep_guard=%lld",
          a6c_tp_early_prunes, a6c_tp_post_prunes, a6c_tp_guard,
          a6c_lat_prunes, a6c_lat_leaf_kills, a6c_lat_budget_keeps, a6c_lat_guard,
          a6c_ep_prunes, a6c_ep_pole_skips, a6c_ep_guard);
}

static inline int a6c_l_exact_B(int idx, long long *out){
  if(idx < 0 || idx > 2 * t || !out || L <= 0) return 0;
  __int128 prod = 0;
  if(__builtin_mul_overflow((__int128)L, ibinom_[2 * t][idx], &prod)) return 0;
  if(prod <= 0 || prod >= ((__int128)1 << 40)) return 0;
  *out = (long long)prod;
  return 1;
}

static inline int a6c_l_x2_lo_from_sz(int n, __int128 sz_val, int dl, int ia, double *x2_out){
  if(!x2_out || n < 1 || n >= 64 || ipowL_[n] <= 0 || !a6_iv_ok(a6c_ipL[n])) return 0;
  int oo = a6c_exact_oo(dl, ia, n);
  __int128 t1 = 0, t2 = 0, num = 0;
  if(__builtin_mul_overflow((__int128)2, sz_val, &t1)) return 0;
  if(__builtin_mul_overflow((__int128)oo, ipowL_[n], &t2)) return 0;
  if(__builtin_add_overflow(t1, t2, &num)) return 0;
  if(num == 0){ *x2_out = 0.0; return 1; }
  if(num == ((__int128)1 << 127)) return 0;
  __int128 anum = (num < 0) ? (0 - num) : num;
  a6_iv_t den = a6_iv_mul(a6_iv_pt(2.0L), a6c_ipL[n]);
  a6_iv_t abs_x = a6_iv_div_pos(a6_iv_i128(anum), den);
  double x_lo = a6_iv_to_d_lo(abs_x);
  if(!isfinite(x_lo) || x_lo < 0.0) return 0;
  if(x_lo <= 0x1p-450){ *x2_out = 0.0; return 1; }
  double x2 = a6_cert_mul_lo(x_lo, x_lo);
  if(!isfinite(x2) || x2 < 0.0) return 0;
  double x2d = a6_cert_dn_k(x2, 8);
  if(!isfinite(x2d) || x2d < 0.0) return 0;
  *x2_out = x2d;
  return 1;
}

static inline int a6c_l_sz_cand(int n, __int128 vb_sb, long long E, __int128 *out){
  if(!out || n < 1 || n >= 64 || ipowL_[n-1] <= 0) return 0;
  __int128 tmp = 0, sE = 0, res = 0;
  if(__builtin_mul_overflow((__int128)n, ipowL_[n-1], &tmp)) return 0;
  if(__builtin_mul_overflow(tmp, (__int128)E, &sE)) return 0;
  int ovf = (n & 1) ? __builtin_add_overflow(vb_sb, sE, &res)
                    : __builtin_sub_overflow(vb_sb, sE, &res);
  if(ovf) return 0;
  *out = res;
  return 1;
}

static void a6c_hz_extend(int n){
  if(n < 1 || n >= 64) return;
  hz_ok_[n] = 0;
  if(!hz_ok_[n-1] || !vb_ok_[n] || ipowL_[n] <= 0 || ipowL_[n-1] <= 0 || !(ipowL_ld_[n] > 0.0L))
    return;
  __int128 azl = 0;
  if(__builtin_mul_overflow(AZ_[n], ipowL_[n-1], &azl)) return;
  __int128 s = 0;
  for(int i=1; i<=n; i++){
    __int128 term = 0;
    __int128 ai = (i == n) ? azl : AZL_[i];
    if(__builtin_mul_overflow(ai, HZ_[n-i], &term)) return;
    if(__builtin_add_overflow(s, term, &s)) return;
  }
  __int128 neg_s = 0;
  if(__builtin_sub_overflow((__int128)0, s, &neg_s)) return;
  AZL_[n] = azl;
  HZ_[n] = neg_s;
  azm_[n] = (double)fabsl(az_ld_[n]);
  azlm_[n] = i128_absd(AZL_[n]);
  szm_[n] = (double)fabsl(sz_ld_[n]);
  hzm_[n] = i128_absd(HZ_[n]);
  hz_ok_[n] = 1;
}

static int a6c_tp_build(int n, __int128 x0, __int128 *cst_out, __int128 *g0_out, __int128 G_out[][TPU]){
  int p = n - 1, u = t - n;
  if(p < 1 || u < 1 || u > TPU || !hz_ok_[p]) return 0;
  int K = 2 * p + 1;
  if(K >= 64) K = 63;
  __int128 CN[64];
  for(int k=1; k<=p; k++) CN[k] = SZ_[k];
  int R = 0;
  for(int k=p+1; k<=K; k++){
    if(ipowL_[k] <= 0 || !(ipowL_ld_[k] > 0.0L)) break;
    __int128 s = 0;
    int ovf = 0;
    for(int i=1; i<=p; i++){
      __int128 term = 0;
      if(__builtin_mul_overflow(AZL_[i], CN[k-i], &term)){ ovf = 1; break; }
      if(__builtin_add_overflow(s, term, &s)){ ovf = 1; break; }
    }
    if(ovf) break;
    if(__builtin_sub_overflow((__int128)0, s, &CN[k])) break;
    if(k == n) continue;
    __int128 cst = CN[k], g[TPU+1];
    for(int i=0; i<=u; i++) g[i] = 0;
    int bad = 0;
    for(int j=p+1; j<=k; j++){
      int jp = (j <= t) ? j : (2 * t - j);
      if(ipowL_[j-1] <= 0){ bad = 1; break; }
      __int128 tmp = 0, f = 0;
      if(__builtin_mul_overflow((__int128)k, ipowL_[j-1], &tmp)){ bad = 1; break; }
      if(__builtin_mul_overflow(tmp, HZ_[k-j], &f)){ bad = 1; break; }
      if(jp <= p){
        __int128 prod = 0;
        if(__builtin_mul_overflow(f, AZ_[jp], &prod)){ bad = 1; break; }
        if(__builtin_sub_overflow(cst, prod, &cst)){ bad = 1; break; }
      } else {
        int idx = jp - n;
        if(idx < 0 || idx > u){ bad = 1; break; }
        if(__builtin_sub_overflow(g[idx], f, &g[idx])){ bad = 1; break; }
      }
    }
    if(bad) break;
    __int128 gx0 = 0;
    if(__builtin_mul_overflow(g[0], x0, &gx0)) break;
    if(__builtin_add_overflow(cst, gx0, &cst)) break;
    if(R >= 64) break;
    cst_out[R] = cst;
    g0_out[R] = g[0];
    for(int i=0; i<u; i++) G_out[R][i] = g[i+1];
    R++;
  }
  return R;
}

static int a6c_ep_certify_vec(
    int n, int q, int m, int u, int nr,
    const long long *B_int,
    const long double *w_a, const long double *sw,
    const long double *bb, const long double *gx_loc,
    const long double G_loc[TPU][A6C_TP_MAXR],
    const double *lb, const double *lg,
    const long double *qend){
  double lam_ep[A6C_TP_MAXR];
  for(int a=0; a<nr; a++){
    long double lv = sw[a] * qend[a];
    if(!isfinite(lv)) return 0;
    double ld = (double)lv;
    if(!isfinite(ld) || fabs(ld) > 0x1p300) return 0;
    lam_ep[a] = ld;
  }

  long double r_ld = 0.0L, ra_ld = 0.0L;
  for(int a=0; a<nr; a++){
    long double t0 = (long double)lam_ep[a] * G_loc[u-1][a];
    r_ld += t0;
    ra_ld += fabsl(t0);
  }
  long double eps_r_ld = a6_ld_up(a6_ld_up((long double)(nr + 16) * A6_CERT_U64 * ra_ld) + 0x1p-1000L);
  if(!isfinite(r_ld) || !isfinite(eps_r_ld)) return 0;
  if(r_ld < 0.0L){
    for(int a=0; a<nr; a++) lam_ep[a] = -lam_ep[a];
    r_ld = 0.0L; ra_ld = 0.0L;
    for(int a=0; a<nr; a++){
      long double t0 = (long double)lam_ep[a] * G_loc[u-1][a];
      r_ld += t0;
      ra_ld += fabsl(t0);
    }
    eps_r_ld = a6_ld_up(a6_ld_up((long double)(nr + 16) * A6_CERT_U64 * ra_ld) + 0x1p-1000L);
  }
  double r_d = (double)r_ld;
  if(!isfinite(r_d) || !(r_d > 0.0) || !isfinite(eps_r_ld)) return 0;

  __int128 Bep_128 = B_int[u-1];
  for(int i=0; i<u-1; i++){
    __int128 tw = 0;
    if(__builtin_mul_overflow((__int128)2, (__int128)B_int[i], &tw)) return 0;
    if(__builtin_add_overflow(Bep_128, tw, &Bep_128)) return 0;
  }
  if(Bep_128 <= 0 || Bep_128 >= ((__int128)1 << 42)) return 0;
  long long B_ep = (long long)Bep_128;

  /* ASTRA §8: separate transformed-column dot with 44v on uncombined magnitudes */
  long double err_ep_ld = 0.0L;
  for(int i=0; i<u-1; i++){
    long double s_i = ((u - 1 - i) & 1) ? 2.0L : -2.0L;
    long double t1 = 0.0L, t2 = 0.0L, sa = 0.0L;
    for(int a=0; a<nr; a++){
      long double la = (long double)lam_ep[a];
      long double p1 = la * G_loc[i][a];
      long double p2 = (s_i * la) * G_loc[u-1][a];
      t1 += p1;
      t2 += p2;
      sa += fabsl(p1) + fabsl(p2);
    }
    long double ei = a6_ld_up(a6_ld_up(fabsl(t1 + t2) + a6_ld_up(44.0L * A6_CERT_U64 * sa)) + 0x1p-1000L);
    err_ep_ld = a6_ld_up(err_ep_ld + a6_ld_up(ei * (long double)B_int[i]));
  }
  long double slope_err = a6_ld_up(eps_r_ld + fabsl(r_ld - (long double)r_d));
  err_ep_ld = a6_ld_up(err_ep_ld + a6_ld_up(slope_err * (long double)B_ep));
  double err_ep = a6_cert_out_up((double)err_ep_ld);
  if(!isfinite(err_ep) || err_ep < 0.0) return 0;

  long double d0_ld = 0.0L, d0a_ld = 0.0L, d1_ld = 0.0L, d1a_ld = 0.0L;
  long double gq_ld = 0.0L, p0_ld = 0.0L, p1_ld = 0.0L;
  for(int a=0; a<nr; a++){
    long double la = (long double)lam_ep[a];
    long double t0 = la * bb[a], t1 = la * gx_loc[a];
    d0_ld += t0; d0a_ld += fabsl(t0);
    d1_ld += t1; d1a_ld += fabsl(t1);
    long double lw = la / w_a[a];
    gq_ld += la * lw;
    p0_ld += fabsl(lw * (long double)lb[a]);
    p1_ld += fabsl(lw * (long double)lg[a]);
  }
  double d0 = (double)d0_ld, d1 = (double)d1_ld;
  long double ed0_ld = a6_ld_up(a6_ld_up((long double)(nr + 16) * A6_CERT_U64 * d0a_ld) + fabsl(d0_ld - (long double)d0));
  long double ed1_ld = a6_ld_up(a6_ld_up((long double)(nr + 16) * A6_CERT_U64 * d1a_ld) + fabsl(d1_ld - (long double)d1));
  double eps_d0 = a6_cert_out_up((double)a6_ld_up(ed0_ld + 0x1p-1000L));
  double eps_d1 = a6_cert_out_up((double)a6_ld_up(ed1_ld + 0x1p-1000L));
  double gq_ep = a6_cert_out_up((double)a6_ld_up(gq_ld + a6_ld_up((long double)(nr + 16) * A6_CERT_U64 * gq_ld) + 0x1p-1000L));
  double p0_ep = a6_cert_out_up((double)a6_ld_up(p0_ld + a6_ld_up((long double)(nr + 16) * A6_CERT_U64 * p0_ld) + 0x1p-1000L));
  double p1_ep = a6_cert_out_up((double)a6_ld_up(p1_ld + a6_ld_up((long double)(nr + 16) * A6_CERT_U64 * p1_ld) + 0x1p-1000L));
  if(!isfinite(d0) || !isfinite(d1) || !isfinite(eps_d0) || !isfinite(eps_d1)
     || !isfinite(gq_ep) || gq_ep <= 0.0 || !isfinite(p0_ep) || !isfinite(p1_ep))
    return 0;

  a6c_ep_cf_t *ep = &a6c_ep_cf[n][q];
  ep->ok = 1;
  ep->m = m;
  ep->slice_gen = a6c_slice_gen;
  ep->prefix_gen = a6c_prefix_gen[n];
  ep->tp_gen = a6c_tp_gen[n];
  ep->B_ep = B_ep;
  ep->r_d = r_d;
  ep->err_ep = err_ep;
  ep->d0 = d0;
  ep->eps_d0 = eps_d0;
  ep->d1 = d1;
  ep->eps_d1 = eps_d1;
  ep->gq_ep = gq_ep;
  ep->p0_ep = p0_ep;
  ep->p1_ep = p1_ep;
  a6c_ep_ready[n] = 1;
  return 1;
}

static void a6c_tp_node_prepare(int n, __int128 x0, int nv, const int *vars, const int *vA, const int *vD){
  A6C_TIME(tp_prep);
  a6c_tp_prep++;
  a6c_bump_gen(&a6c_tp_gen[n]);
  a6c_tp_ready[n] = 0;
  a6c_lat_ready[n] = 0;
  a6c_ep_ready[n] = 0;
  a6c_ep_href_ok[n] = 0;
  for(int q=0; q<4; q++){
    a6c_ep_cf[n][q].ok = 0;
    for(int v=0; v<2; v++) a6c_tp_cf[n][q][v].ok = 0;
  }
  for(int v=0; v<2; v++) a6c_lat_cf[n][v].ok = 0;
  if(!a6c_slice.valid || a6c_slice.gen != a6c_slice_gen) return;

  __int128 cst_row[64], g0_row[64], G_row[64][TPU];
  int u = t - n;
  int R = a6c_tp_build(n, x0, cst_row, g0_row, G_row);
  if(R <= u) return;

  long long B_int[TPU];
  for(int i=0; i<u; i++){
    if(!a6c_l_exact_B(n + 1 + i, &B_int[i])) return;
  }

  if(ep_on && !smode && mode == MODE_B1 && u >= 2 && u <= 4){
    __int128 href = 0;
    int ovf = 0;
    for(int j=0; j<n; j++){
      __int128 tw = 0;
      if(__builtin_mul_overflow((__int128)((j & 1) ? -2 : 2), AZ_[j], &tw)){ ovf = 1; break; }
      if(__builtin_add_overflow(href, tw, &href)){ ovf = 1; break; }
    }
    if(!ovf){
      __int128 tw = 0;
      if(__builtin_mul_overflow((__int128)((n & 1) ? -2 : 2), x0, &tw)) ovf = 1;
      else if(__builtin_add_overflow(href, tw, &href)) ovf = 1;
    }
    if(!ovf){ a6c_ep_href0[n] = href; a6c_ep_href_ok[n] = 1; }
  }

  for(int q=0; q<tp_nm && q<4; q++){
    int m = tp_mem_[q];
    if(m < 0 || m >= ck_nb || m >= CKB || !a6c_mem[m].ok) continue;
    int rows[A6C_TP_MAXR], nr = 0;
    long double w_a[A6C_TP_MAXR], sw[A6C_TP_MAXR];
    for(int r=0; r<R; r++){
      int k = n + 1 + r;
      /* Critical sign rule: select by a6c_w_lo_d[k][m] > 0.0; NEVER negate khi[k]. */
      if(k < 64 && a6c_w_lo_d[k][m] > 0.0){
        if(nr >= A6C_TP_MAXR){ nr = -1; break; }
        rows[nr] = r;
        w_a[nr] = (long double)a6c_w_lo_d[k][m];
        sw[nr] = sqrtl(w_a[nr]);
        nr++;
      }
    }
    if(nr <= u || nr > A6C_TP_MAXR) continue;

    long double gx_loc[A6C_TP_MAXR], sw_gx[A6C_TP_MAXR], G_loc[TPU][A6C_TP_MAXR], C[TPU][A6C_TP_MAXR];
    int conv_ok = 1;
    for(int a=0; a<nr; a++){
      int rr = rows[a], k = n + 1 + rr;
      if(k >= 64 || !(ipowL_ld_[k] > 0.0L)){ conv_ok = 0; break; }
      gx_loc[a] = i128_ld(g0_row[rr]) / ipowL_ld_[k];
      sw_gx[a] = sw[a] * gx_loc[a];
      for(int i=0; i<u; i++){
        G_loc[i][a] = i128_ld(G_row[rr][i]) / ipowL_ld_[k];
        C[i][a] = sw[a] * G_loc[i][a];
      }
      if(!isfinite(gx_loc[a]) || !isfinite(sw_gx[a])){ conv_ok = 0; break; }
    }
    if(!conv_ok) continue;

    double Qd[TPU][A6C_TP_MAXR], Rd[TPU][TPU];
    int qi[TPU], nq = 0;
    for(int i=0; i<u; i++){
      double col[A6C_TP_MAXR], nrm0 = 0.0;
      for(int a=0; a<nr; a++){ col[a] = (double)C[i][a]; nrm0 += col[a] * col[a]; }
      if(!isfinite(nrm0) || nrm0 <= 0.0) continue;
      double rr[TPU];
      for(int z=0; z<nq; z++) rr[z] = 0.0;
      for(int z=0; z<nq; z++){
        double d = 0.0;
        for(int a=0; a<nr; a++) d += Qd[z][a] * col[a];
        for(int a=0; a<nr; a++) col[a] -= d * Qd[z][a];
        rr[z] = d;
      }
      double nrm = 0.0;
      for(int a=0; a<nr; a++) nrm += col[a] * col[a];
      if(nrm < 0.25 * nrm0 && nrm > 1e-24 * nrm0){
        for(int z=0; z<nq; z++){
          double d = 0.0;
          for(int a=0; a<nr; a++) d += Qd[z][a] * col[a];
          for(int a=0; a<nr; a++) col[a] -= d * Qd[z][a];
          rr[z] += d;
        }
        nrm = 0.0;
        for(int a=0; a<nr; a++) nrm += col[a] * col[a];
      }
      if(!isfinite(nrm) || nrm <= 1e-20 * nrm0) continue;
      nrm = sqrt(nrm);
      double inv_nrm = 1.0 / nrm;
      for(int a=0; a<nr; a++) Qd[nq][a] = col[a] * inv_nrm;
      for(int z=0; z<nq; z++) Rd[z][nq] = rr[z];
      Rd[nq][nq] = nrm;
      qi[nq] = i;
      nq++;
    }

    long double rg[A6C_TP_MAXR];
    #define A6C_TP_PROJECT(SRC, DST) do{ \
      double w_[A6C_TP_MAXR], wn0_ = 0.0; \
      for(int a=0; a<nr; a++){ w_[a] = (double)(SRC)[a]; wn0_ += w_[a] * w_[a]; } \
      for(int z=0; z<nq; z++){ \
        double d_ = 0.0; for(int a=0; a<nr; a++) d_ += Qd[z][a] * w_[a]; \
        for(int a=0; a<nr; a++) w_[a] -= d_ * Qd[z][a]; } \
      double wn1_ = 0.0; for(int a=0; a<nr; a++) wn1_ += w_[a] * w_[a]; \
      if(wn1_ < 0.25 * wn0_ && wn1_ > 0.0){ \
        for(int z=0; z<nq; z++){ \
          double d_ = 0.0; for(int a=0; a<nr; a++) d_ += Qd[z][a] * w_[a]; \
          for(int a=0; a<nr; a++) w_[a] -= d_ * Qd[z][a]; } } \
      for(int a=0; a<nr; a++) (DST)[a] = (long double)w_[a]; \
      if(!tp_fast){ \
        double g_[TPU], y_[TPU]; \
        for(int z=0; z<nq; z++){ long double s_ = 0.0L; for(int a=0; a<nr; a++) s_ += C[qi[z]][a] * (DST)[a]; g_[z] = (double)s_; } \
        for(int z=0; z<nq; z++){ double s_ = g_[z]; for(int y=0; y<z; y++) s_ -= Rd[y][z] * y_[y]; y_[z] = s_ / Rd[z][z]; } \
        for(int z=nq-1; z>=0; z--){ double s_ = y_[z]; for(int y=z+1; y<nq; y++) s_ -= Rd[z][y] * y_[y]; y_[z] = s_ / Rd[z][z]; } \
        for(int z=0; z<nq; z++){ long double yz_ = (long double)y_[z]; for(int a=0; a<nr; a++) (DST)[a] -= yz_ * C[qi[z]][a]; } \
      } \
    } while(0)

    A6C_TP_PROJECT(sw_gx, rg);

    double lg_d[A6C_TP_MAXR];
    int lg_ok = 1;
    for(int a=0; a<nr; a++){
      long double lv = sw[a] * rg[a];
      double ld = (double)lv;
      if(!isfinite(ld) || fabs(ld) > 0x1p300){ lg_ok = 0; break; }
      lg_d[a] = ld;
    }

    long double gam_ld = (long double)(nr + 16) * A6_CERT_U64;
    long double d2_ld = 0.0L, n2_ld = 0.0L, a2_ld = 0.0L, e1_tail_ld = 0.0L;
    if(lg_ok){
      for(int a=0; a<nr; a++){
        long double lga = (long double)lg_d[a];
        n2_ld += lga * gx_loc[a];
        a2_ld += fabsl(lga * gx_loc[a]);
        d2_ld += (lga * lga) / w_a[a];
      }
      for(int i=0; i<u; i++){
        long double eg = 0.0L, sg = 0.0L;
        for(int a=0; a<nr; a++){
          long double pg = (long double)lg_d[a] * G_loc[i][a];
          eg += pg; sg += fabsl(pg);
        }
        long double e1i = a6_ld_up(a6_ld_up(fabsl(eg) + a6_ld_up(gam_ld * sg)) + 0x1p-1000L) * (long double)B_int[i];
        e1_tail_ld = a6_ld_up(e1_tail_ld + e1i);
      }
    }

    long double bb_v0[A6C_TP_MAXR];
    double lb_v0[A6C_TP_MAXR];
    int have_v0 = 0;

    for(int v=0; v<nv && v<2; v++){
      int vv = vars[v], ia = vA[v], dl = vD[v];
      long double bb[A6C_TP_MAXR], sw_bb[A6C_TP_MAXR], rb[A6C_TP_MAXR];
      int row_ok = 1;
      for(int a=0; a<nr; a++){
        int rr = rows[a], k = n + 1 + rr;
        int oo = a6c_exact_oo(dl, ia, k);
        __int128 t1 = 0, t2 = 0, num_b = 0;
        if(__builtin_mul_overflow((__int128)2, cst_row[rr], &t1)
           || __builtin_mul_overflow((__int128)oo, ipowL_[k], &t2)
           || __builtin_add_overflow(t1, t2, &num_b)){ row_ok = 0; break; }
        /* Exact offset merge BEFORE long double conversion, direct division by 2 * ipowL_ld_[k] */
        bb[a] = i128_ld(num_b) / (2.0L * ipowL_ld_[k]);
        sw_bb[a] = sw[a] * bb[a];
        if(!isfinite(bb[a]) || !isfinite(sw_bb[a])){ row_ok = 0; break; }
      }
      if(!row_ok) continue;

      A6C_TP_PROJECT(sw_bb, rb);

      double lb_d[A6C_TP_MAXR];
      int lb_ok = lg_ok;
      if(lb_ok){
        for(int a=0; a<nr; a++){
          long double lv = sw[a] * rb[a];
          double ld = (double)lv;
          if(!isfinite(ld) || fabs(ld) > 0x1p300){ lb_ok = 0; break; }
          lb_d[a] = ld;
        }
      }
      if(v == 0 && lb_ok){
        for(int a=0; a<nr; a++){ bb_v0[a] = bb[a]; lb_v0[a] = lb_d[a]; }
        have_v0 = 1;
      }

      if(lb_ok){
        long double n0_ld = 0.0L, n1_ld = 0.0L, a0_ld = 0.0L, a1_ld = 0.0L;
        long double d0_ld = 0.0L, d1_ld = 0.0L, d1a_ld = 0.0L;
        for(int a=0; a<nr; a++){
          long double lba = (long double)lb_d[a], lga = (long double)lg_d[a];
          long double t0 = lba * bb[a];
          long double t1a = lba * gx_loc[a], t1b = lga * bb[a];
          n0_ld += t0; a0_ld += fabsl(t0);
          n1_ld += t1a + t1b; a1_ld += fabsl(t1a) + fabsl(t1b);
          long double w_inv_b = lba / w_a[a];
          d0_ld += lba * w_inv_b;
          d1_ld += lga * w_inv_b;
          d1a_ld += fabsl(lga * w_inv_b);
        }
        long double e0_ld = a6_ld_up(a6_ld_up(gam_ld * a0_ld) + 0x1p-1000L);
        long double e1_ld = a6_ld_up(a6_ld_up(gam_ld * a1_ld) + e1_tail_ld + 0x1p-1000L);
        long double e2_ld = a6_ld_up(a6_ld_up(gam_ld * a2_ld) + 0x1p-1000L);
        for(int i=0; i<u; i++){
          long double eb = 0.0L, sb = 0.0L;
          for(int a=0; a<nr; a++){
            long double pb = (long double)lb_d[a] * G_loc[i][a];
            eb += pb; sb += fabsl(pb);
          }
          long double e0i = a6_ld_up(a6_ld_up(fabsl(eb) + a6_ld_up(gam_ld * sb)) + 0x1p-1000L) * (long double)B_int[i];
          e0_ld = a6_ld_up(e0_ld + e0i);
        }
        /* Explicit long double -> double cast residuals folded outward (ASTRA §5) */
        double n0_d = (double)n0_ld, n1_d = (double)n1_ld, n2_d = (double)n2_ld;
        double e0_d = a6_cert_out_up((double)a6_ld_up(e0_ld + fabsl(n0_ld - (long double)n0_d)));
        double e1_d = a6_cert_out_up((double)a6_ld_up(e1_ld + fabsl(n1_ld - (long double)n1_d)));
        double e2_d = a6_cert_out_up((double)a6_ld_up(e2_ld + fabsl(n2_ld - (long double)n2_d)));
        long double d_gam = (long double)(nr + 16) * A6_CERT_U64;
        double d0_hi = a6_cert_out_up((double)a6_ld_up(d0_ld + a6_ld_up(d_gam * d0_ld) + 0x1p-1000L));
        double d2_hi = a6_cert_out_up((double)a6_ld_up(d2_ld + a6_ld_up(d_gam * d2_ld) + 0x1p-1000L));
        double d1_d = (double)d1_ld;
        double d1_err = a6_cert_out_up((double)a6_ld_up(a6_ld_up(d_gam * d1a_ld) + fabsl(d1_ld - (long double)d1_d) + 0x1p-1000L));
        if(isfinite(n0_d) && isfinite(n1_d) && isfinite(n2_d)
           && isfinite(e0_d) && isfinite(e1_d) && isfinite(e2_d)
           && isfinite(d0_hi) && d0_hi >= 0.0
           && isfinite(d1_d) && isfinite(d1_err) && d1_err >= 0.0
           && isfinite(d2_hi) && d2_hi >= 0.0){
          a6c_tp_cf_t *tc = &a6c_tp_cf[n][q][v];
          tc->ok = 1; tc->m = m; tc->vv = vv; tc->nr = nr;
          tc->slice_gen = a6c_slice_gen;
          tc->prefix_gen = a6c_prefix_gen[n];
          tc->tp_gen = a6c_tp_gen[n];
          tc->n0 = n0_d; tc->n1 = n1_d; tc->n2 = n2_d;
          tc->e0 = e0_d; tc->e1 = e1_d; tc->e2 = e2_d;
          tc->d0_hi = d0_hi; tc->d1 = d1_d; tc->d1_err = d1_err; tc->d2_hi = d2_hi;
          for(int a=0; a<nr; a++){ tc->lb[a] = lb_d[a]; tc->lg[a] = lg_d[a]; }
          a6c_tp_ready[n] = 1;
        }
      }

      /* E7/E8 certified lattice QR factor (hard gate: u >= 2 && u <= 4 && u <= lat_max_u) */
      if(q == 0 && lat_on && u >= 2 && u <= 4 && u <= lat_max_u && nq == u){
        a6c_lat_cf_t *lc = &a6c_lat_cf[n][v];
        lc->ok = 1; lc->u = u; lc->m = m; lc->vv = vv; lc->ia = ia; lc->dl = dl;
        lc->slice_gen = a6c_slice_gen;
        lc->prefix_gen = a6c_prefix_gen[n];
        lc->tp_gen = a6c_tp_gen[n];
        for(int i=0; i<u; i++) lc->B_int[i] = B_int[i];
        double lam[4][A6C_TP_MAXR];
        for(int z=0; z<u && lc->ok; z++){
          for(int a=0; a<nr; a++){
            long double lv = sw[a] * (long double)Qd[z][a];
            double ld = (double)lv;
            if(!isfinite(ld) || fabs(ld) > 0x1p300){ lc->ok = 0; break; }
            lam[z][a] = ld;
          }
          if(!lc->ok) break;
          long double Ghat[4], eps_G[4];
          for(int i=0; i<u; i++){
            long double g = 0.0L, ga = 0.0L;
            for(int a=0; a<nr; a++){
              long double pr = (long double)lam[z][a] * G_loc[i][a];
              g += pr; ga += fabsl(pr);
            }
            Ghat[i] = g;
            eps_G[i] = a6_ld_up(a6_ld_up((long double)(nr + 16) * A6_CERT_U64 * ga) + 0x1p-1000L);
          }
          double rzz = (double)Ghat[z];
          if(!isfinite(rzz) || rzz == 0.0){ lc->ok = 0; break; }
          if(rzz < 0.0){
            for(int a=0; a<nr; a++) lam[z][a] = -lam[z][a];
            for(int i=0; i<u; i++){
              long double g = 0.0L, ga = 0.0L;
              for(int a=0; a<nr; a++){
                long double pr = (long double)lam[z][a] * G_loc[i][a];
                g += pr; ga += fabsl(pr);
              }
              Ghat[i] = g;
              eps_G[i] = a6_ld_up(a6_ld_up((long double)(nr + 16) * A6_CERT_U64 * ga) + 0x1p-1000L);
            }
            rzz = (double)Ghat[z];
          }
          if(!isfinite(rzz) || !(rzz > 0.0)){ lc->ok = 0; break; }

          long double ez_ld = 0.0L;
          for(int i=0; i<u; i++){
            double rzi = (i >= z) ? (double)Ghat[i] : 0.0;
            lc->R[z][i] = rzi;
            /* Includes sub-, diag (i == z), and super-diag cast + dot residuals */
            long double ri_err = a6_ld_up(fabsl(Ghat[i] - (long double)rzi) + eps_G[i]);
            ez_ld = a6_ld_up(ez_ld + a6_ld_up(ri_err * (long double)B_int[i]));
          }
          lc->err_box[z] = a6_cert_out_up((double)ez_ld);

          long double y0_ld = 0.0L, y0a_ld = 0.0L, y1_ld = 0.0L, y1a_ld = 0.0L;
          for(int a=0; a<nr; a++){
            long double la = (long double)lam[z][a];
            long double t0 = la * bb[a], t1 = la * gx_loc[a];
            y0_ld += t0; y0a_ld += fabsl(t0);
            y1_ld += t1; y1a_ld += fabsl(t1);
          }
          double y0d = (double)y0_ld, y1d = (double)y1_ld;
          lc->y0[z] = y0d;
          lc->y1[z] = y1d;
          lc->eps_y0[z] = a6_cert_out_up((double)a6_ld_up(a6_ld_up((long double)(nr + 16) * A6_CERT_U64 * y0a_ld) + fabsl(y0_ld - (long double)y0d) + 0x1p-1000L));
          lc->eps_y1[z] = a6_cert_out_up((double)a6_ld_up(a6_ld_up((long double)(nr + 16) * A6_CERT_U64 * y1a_ld) + fabsl(y1_ld - (long double)y1d) + 0x1p-1000L));
          if(!isfinite(lc->err_box[z]) || !isfinite(y0d) || !isfinite(y1d)
             || !isfinite(lc->eps_y0[z]) || !isfinite(lc->eps_y1[z])){ lc->ok = 0; break; }
        }
        /* Outward Gram row sums & dual cross bounds */
        if(lc->ok){
          for(int z=0; z<u && lc->ok; z++){
            long double rq_ld = 0.0L, p0_ld = 0.0L, p1_ld = 0.0L;
            for(int i=0; i<u; i++){
              long double gzi = 0.0L, ga = 0.0L;
              for(int a=0; a<nr; a++){
                long double pr = ((long double)lam[z][a] * (long double)lam[i][a]) / w_a[a];
                gzi += pr; ga += fabsl(pr);
              }
              rq_ld = a6_ld_up(rq_ld + a6_ld_up(fabsl(gzi) + a6_ld_up((long double)(nr + 16) * A6_CERT_U64 * ga)));
            }
            if(a6c_tp_cf[n][0][v].ok){
              const a6c_tp_cf_t *tc = &a6c_tp_cf[n][0][v];
              long double c0 = 0.0L, c0a = 0.0L, c1 = 0.0L, c1a = 0.0L;
              for(int a=0; a<nr; a++){
                long double lw = (long double)lam[z][a] / w_a[a];
                long double q0 = lw * (long double)tc->lb[a];
                long double q1 = lw * (long double)tc->lg[a];
                c0 += q0; c0a += fabsl(q0);
                c1 += q1; c1a += fabsl(q1);
              }
              p0_ld = a6_ld_up(fabsl(c0) + a6_ld_up((long double)(nr + 16) * A6_CERT_U64 * c0a) + 0x1p-1000L);
              p1_ld = a6_ld_up(fabsl(c1) + a6_ld_up((long double)(nr + 16) * A6_CERT_U64 * c1a) + 0x1p-1000L);
            }
            lc->row_Q[z] = a6_cert_out_up((double)a6_ld_up(rq_ld + 0x1p-1000L));
            lc->p0_hi[z] = a6_cert_out_up((double)p0_ld);
            lc->p1_hi[z] = a6_cert_out_up((double)p1_ld);
            if(!isfinite(lc->row_Q[z]) || !(lc->row_Q[z] > 0.0)
               || !isfinite(lc->p0_hi[z]) || !isfinite(lc->p1_hi[z])){ lc->ok = 0; break; }
          }
        }
        if(lc->ok) a6c_lat_ready[n] = 1;
      }
    }

    /* E9 certified endpoint-first 1D cut (both QR branches unified via a6c_ep_certify_vec) */
    if(ep_on && !smode && mode == MODE_B1 && u >= 2 && u <= 4 && have_v0 && lg_ok){
      int ep_fast_ok = 0;
      if(t <= 12 && nq == u){
        double w[4]; int diag_ok = 1;
        for(int z=0; z<u; z++){
          if(fabs(Rd[z][z]) < 1e-12){ diag_ok = 0; break; }
          double sv = (z == u - 1) ? 1.0 : (((u - 1 - z) & 1) ? -2.0 : 2.0);
          for(int y=0; y<z; y++) sv -= Rd[y][z] * w[y];
          w[z] = sv / Rd[z][z];
        }
        if(diag_ok){
          long double qend[A6C_TP_MAXR], qn2 = 0.0L;
          for(int a=0; a<nr; a++){
            long double qv = 0.0L;
            for(int z=0; z<u; z++) qv += (long double)w[z] * (long double)Qd[z][a];
            qend[a] = qv; qn2 += qv * qv;
          }
          if(isfinite(qn2) && qn2 > 0.0L){
            long double inv_qn = 1.0L / sqrtl(qn2);
            for(int a=0; a<nr; a++) qend[a] *= inv_qn;
            if(a6c_ep_certify_vec(n, q, m, u, nr, B_int, w_a, sw, bb_v0, gx_loc, G_loc, lb_v0, lg_d, qend)){
              ep_fast_ok = 1;
              ep_fast_accept++;
            }
          }
        }
      }
      if(!ep_fast_ok){
        if(t <= 12) ep_fast_fallback++;
        long double U[4][A6C_TP_MAXR], Qm[4][A6C_TP_MAXR];
        for(int i=0; i<u-1; i++){
          long double sgn = ((u - 1 - i) & 1) ? 2.0L : -2.0L;
          for(int a=0; a<nr; a++) U[i][a] = C[i][a] + sgn * C[u-1][a];
        }
        int nm = 0;
        for(int i=0; i<u-1; i++){
          long double col[A6C_TP_MAXR], n0 = 0.0L;
          for(int a=0; a<nr; a++){ col[a] = U[i][a]; n0 += col[a] * col[a]; }
          if(n0 <= 0.0L) continue;
          for(int z=0; z<nm; z++){
            long double d = 0.0L;
            for(int a=0; a<nr; a++) d += Qm[z][a] * col[a];
            for(int a=0; a<nr; a++) col[a] -= d * Qm[z][a];
          }
          long double n1 = 0.0L;
          for(int a=0; a<nr; a++) n1 += col[a] * col[a];
          if(n1 < 0.25L * n0 && n1 > 1e-28L * n0){
            for(int z=0; z<nm; z++){
              long double d = 0.0L;
              for(int a=0; a<nr; a++) d += Qm[z][a] * col[a];
              for(int a=0; a<nr; a++) col[a] -= d * Qm[z][a];
            }
            n1 = 0.0L;
            for(int a=0; a<nr; a++) n1 += col[a] * col[a];
          }
          if(n1 <= 1e-24L * n0) continue;
          long double inv_n1 = 1.0L / sqrtl(n1);
          for(int a=0; a<nr; a++) Qm[nm][a] = col[a] * inv_n1;
          nm++;
        }
        long double vend[A6C_TP_MAXR], c0 = 0.0L;
        for(int a=0; a<nr; a++){ vend[a] = C[u-1][a]; c0 += vend[a] * vend[a]; }
        for(int z=0; z<nm; z++){
          long double d = 0.0L;
          for(int a=0; a<nr; a++) d += Qm[z][a] * vend[a];
          for(int a=0; a<nr; a++) vend[a] -= d * Qm[z][a];
        }
        long double r2 = 0.0L;
        for(int a=0; a<nr; a++) r2 += vend[a] * vend[a];
        if(r2 < 0.25L * c0 && r2 > 1e-28L * c0){
          for(int z=0; z<nm; z++){
            long double d = 0.0L;
            for(int a=0; a<nr; a++) d += Qm[z][a] * vend[a];
            for(int a=0; a<nr; a++) vend[a] -= d * Qm[z][a];
          }
          r2 = 0.0L;
          for(int a=0; a<nr; a++) r2 += vend[a] * vend[a];
        }
        if(c0 > 0.0L && r2 > 1e-20L * c0){
          long double rv = sqrtl(r2), qend[A6C_TP_MAXR];
          for(int a=0; a<nr; a++) qend[a] = vend[a] / rv;
          (void)a6c_ep_certify_vec(n, q, m, u, nr, B_int, w_a, sw, bb_v0, gx_loc, G_loc, lb_v0, lg_d, qend);
        }
      }
    }
    #undef A6C_TP_PROJECT
  }
}

static inline double a6c_tp_pen_cert(int n, int q, int v, long long X, double *den_hi_out){
  if(den_hi_out) *den_hi_out = 0.0;
  if(n < 0 || n >= 64 || q < 0 || q >= 4 || v < 0 || v >= 2) return 0.0;
  const a6c_tp_cf_t *c = &a6c_tp_cf[n][q][v];
  if(!c->ok || c->slice_gen != a6c_slice_gen
     || c->prefix_gen != a6c_prefix_gen[n]
     || c->tp_gen != a6c_tp_gen[n]) return 0.0;
  double pen_lo = 0.0, den_hi = 0.0;
  if(a6_cert_tp_eval(c->n0, c->n1, c->n2, c->e0, c->e1, c->e2,
                     c->d0_hi, c->d1, c->d1_err, c->d2_hi,
                     X, &pen_lo, &den_hi)){
    if(den_hi_out) *den_hi_out = den_hi;
    return pen_lo;
  }
  return 0.0;
}

static int a6c_tp_early_prune(
    int n, long long E, long long tp_E0, __int128 vb_sb, long long Emax_orig,
    int tp_nv, const int *tp_vars, const int *tp_vA, const int *tp_vD,
    const int *tp_bit, int *cm_io, double tp_p[4][2], double tp_den[4][2]){
  A6C_TIME(tp_early);
  for(int q=0; q<4; q++) for(int v=0; v<2; v++){ tp_p[q][v] = 0.0; tp_den[q][v] = 0.0; }
  if(!a6c_tp_ready[n]) return 0;
  if(!a6c_slice.valid || a6c_slice.gen != a6c_slice_gen){ a6c_tp_guard++; return 0; }
  if(llabs(E) > Emax_orig) return 0;
  __int128 diff = (n & 1) ? ((__int128)tp_E0 - (__int128)E) : ((__int128)E - (__int128)tp_E0);
  if(diff < -((__int128)1 << 52) || diff > ((__int128)1 << 52)){ a6c_tp_guard++; return 0; }
  long long X = (long long)diff;
  __int128 sz_cand = 0;
  if(!a6c_l_sz_cand(n, vb_sb, E, &sz_cand)){ a6c_tp_guard++; return 0; }

  int dead = 1;
  for(int v=0; v<tp_nv; v++){
    if(a1b0_alive_on && !(*cm_io & tp_bit[v])) continue;
    int vv = tp_vars[v], ia = tp_vA[v], dl = tp_vD[v];
    double req0_lo = 0.0;
    if(!a6c_get_req0_lo(ia, dl, &req0_lo)){ a6c_tp_guard++; dead = 0; continue; }
    double x2_lo = 0.0;
    int have_x2 = ((a6c_T_valid_mask[n-1] & (1 << vv)) != 0)
                  && a6c_l_x2_lo_from_sz(n, sz_cand, dl, ia, &x2_lo);
    int vdead = 0;
    for(int q=0; q<tp_nm && q<4; q++){
      double den_hi = 0.0;
      double pen_lo = a6c_tp_pen_cert(n, q, v, X, &den_hi);
      tp_p[q][v] = pen_lo;
      tp_den[q][v] = den_hi;
      if(!vdead && pen_lo > 0.0 && have_x2){
        int m = tp_mem_[q];
        if(m >= 0 && m < ck_nb && m < CKB && a6c_mem[m].ok){
          double t_cur = a6_cert_add_lo(a6c_T_hat[vv][n-1][m],
                                        a6_cert_mul_lo(a6c_w_lo_d[n][m], x2_lo));
          if(isfinite(t_cur) && t_cur >= 0.0){
            double u_hi = a6_cert_bank_u_hi(a6c_const_hi_dl_ia[dl][ia][m], t_cur, n);
            double bnd = a6_cert_sub_hi(u_hi, pen_lo);
            if(isfinite(bnd) && bnd < req0_lo) vdead = 1;
          }
        }
      }
    }
    if(vdead){ if(a1b0_alive_on) *cm_io &= ~tp_bit[v]; }
    else dead = 0;
  }
  if(dead){ a6c_tp_early_prunes++; return 1; }
  return 0;
}

static int a6c_tp_post_prune(
    int n, int tp_nv, const int *tp_vars, const int *tp_vA, const int *tp_vD,
    const int *tp_bit, int *cm_io, int tp_has_p, const double tp_p[4][2]){
  A6C_TIME(tp_post);
  if(!a6c_tp_ready[n]) return 0;
  if(!a6c_slice.valid || a6c_slice.gen != a6c_slice_gen || a6c_cand.cand_gen != a6c_cand_gen){
    a6c_tp_guard++;
    return 0;
  }
  int dead = 1;
  for(int v=0; v<tp_nv; v++){
    if(cm_io && !(*cm_io & tp_bit[v])) continue;
    int vv = tp_vars[v], ia = tp_vA[v], dl = tp_vD[v];
    if(!(a6c_T_valid_mask[n] & (1 << vv))){ dead = 0; continue; }
    double req_lo = 0.0;
    a6_cert_outcome_t ro = a6c_req_with_extras(ia, dl, a6c_cand.Q0_hi, a6c_cand.hq0,
                                               a6c_cand.Q4_hi, a6c_cand.hq4, &req_lo);
    if(ro == A6_CERT_DEAD){
      if(cm_io) *cm_io &= ~tp_bit[v];
      continue;
    }
    if(ro != A6_CERT_ALIVE){ dead = 0; continue; }
    int vdead = 0;
    for(int q=0; q<tp_nm && q<4 && !vdead; q++){
      double pen_lo = tp_has_p ? tp_p[q][v] : 0.0;
      if(pen_lo <= 0.0) continue;
      int m = tp_mem_[q];
      if(m < 0 || m >= ck_nb || m >= CKB || !a6c_mem[m].ok) continue;
      double u_hi = a6_cert_bank_u_hi(a6c_const_hi_dl_ia[dl][ia][m], a6c_T_hat[vv][n][m], n);
      double M_hi = a6_cert_sub_hi(u_hi, req_lo);
      if(!isfinite(M_hi)) continue;
      if(M_hi < 0.0 || pen_lo > M_hi) vdead = 1;
    }
    if(vdead){ if(cm_io) *cm_io &= ~tp_bit[v]; }
    else dead = 0;
  }
  if(dead){ a6c_tp_post_prunes++; return 1; }
  return 0;
}

static int a6c_ep_cut_cert(
    int n, long long E, long long tp_E0, __int128 vb_sb, long long Emax_orig,
    const double tp_p[4][2], const double tp_den[4][2]){
  A6C_TIME(ep_cut);
  if(!a6c_ep_ready[n] || !a6c_ep_href_ok[n]) return 0;
  if(!a6c_slice.valid || a6c_slice.gen != a6c_slice_gen){ a6c_ep_guard++; return 0; }
  if(llabs(E) > Emax_orig) return 0;
  if(!(a6c_T_valid_mask[n-1] & 2)) return 0;
  __int128 diff = (n & 1) ? ((__int128)tp_E0 - (__int128)E) : ((__int128)E - (__int128)tp_E0);
  if(diff < -((__int128)1 << 52) || diff > ((__int128)1 << 52)){ a6c_ep_guard++; return 0; }
  long long X = (long long)diff;
  double xd = (double)X, ax = fabs(xd);
  __int128 sz_cand = 0;
  double x2_lo = 0.0;
  if(!a6c_l_sz_cand(n, vb_sb, E, &sz_cand) || !a6c_l_x2_lo_from_sz(n, sz_cand, 1, 0, &x2_lo)){
    a6c_ep_guard++;
    return 0;
  }
  double req0_lo = 0.0;
  if(!a6c_get_req0_lo(0, 1, &req0_lo)){ a6c_ep_guard++; return 0; }

  int act_q[4], used_dual[4], nact = 0;
  double M0_hi[4], Lam_ep[4], pen_arr[4], y_hat[4], y_err[4];
  long long blo = -9000000000000000000LL, bhi = 9000000000000000000LL;
  for(int q=0; q<tp_nm && q<4; q++){
    const a6c_ep_cf_t *ep = &a6c_ep_cf[n][q];
    if(!ep->ok || ep->slice_gen != a6c_slice_gen
       || ep->prefix_gen != a6c_prefix_gen[n]
       || ep->tp_gen != a6c_tp_gen[n]) continue;
    int m = ep->m;
    if(m < 0 || m >= ck_nb || m >= CKB || !a6c_mem[m].ok) continue;
    double t_cur = a6_cert_add_lo(a6c_T_hat[1][n-1][m],
                                  a6_cert_mul_lo(a6c_w_lo_d[n][m], x2_lo));
    if(!isfinite(t_cur) || t_cur < 0.0){ a6c_ep_guard++; continue; }
    double u_hi = a6_cert_bank_u_hi(a6c_const_hi_dl_ia[1][0][m], t_cur, n);
    double m0 = a6_cert_sub_hi(u_hi, req0_lo);
    if(!isfinite(m0)){ a6c_ep_guard++; continue; }
    if(m0 < 0.0){ a6c_ep_prunes++; return 1; }

    double pen_lo = tp_p[q][0], den_hi = tp_den[q][0];
    int have_dual = (pen_lo > 0.0 && den_hi > 0.0);
    int ud = 0;
    double lam = 0.0;
    if(!a6_cert_gram_lam_bar(1, &ep->gq_ep, &ep->p0_ep, &ep->p1_ep, ax,
                             have_dual, pen_lo, den_hi, &ud, &lam)){
      a6c_ep_guard++;
      continue;
    }
    double rem_s = 0.0;
    a6_cert_outcome_t rs = a6_cert_lat_rem_hi(lam, m0, ud ? pen_lo : 0.0, &rem_s);
    if(rs == A6_CERT_DEAD){ a6c_ep_prunes++; return 1; }
    if(rs != A6_CERT_ALIVE){ a6c_ep_guard++; continue; }

    double yh = ep->d0 + ep->d1 * xd;
    double ym = a6_cert_add_hi(fabs(ep->d0), a6_cert_mul_hi(fabs(ep->d1), ax));
    double ye = a6_cert_add_hi(
        a6_cert_add_hi(ep->eps_d0, a6_cert_mul_hi(ep->eps_d1, ax)),
        a6_cert_up_k(4.0 * A6_CERT_U53 * ym, 8));
    double mag_tot = a6_cert_add_hi(ym, a6_cert_mul_hi(ep->r_d, (double)ep->B_ep));
    double ez = a6_cert_add_hi(a6_cert_add_hi(ye, ep->err_ep),
                               a6_cert_up_k(4.0 * A6_CERT_U53 * mag_tot, 8));
    double h = a6_cert_add_hi(a6_cert_sqrt_hi(rem_s), ez);
    double lq_d = ceil(a6_cert_div_lo(a6_cert_sub_lo(-h, yh), ep->r_d));
    double hq_d = floor(a6_cert_div_hi(a6_cert_sub_hi(h, yh), ep->r_d));
    if(!isfinite(yh) || !isfinite(ez) || !isfinite(h) || !isfinite(lq_d) || !isfinite(hq_d)){
      a6c_ep_guard++;
      continue;
    }
    /* Clip outward window to [-B_ep, +B_ep] BEFORE cast to long long */
    double Blim = (double)ep->B_ep;
    if(lq_d < -Blim) lq_d = -Blim;
    if(hq_d >  Blim) hq_d =  Blim;
    long long lq = (long long)lq_d, hq = (long long)hq_d;
    if(lq > blo) blo = lq;
    if(hq < bhi) bhi = hq;
    act_q[nact] = q;
    used_dual[nact] = ud;
    M0_hi[nact] = m0;
    Lam_ep[nact] = lam;
    pen_arr[nact] = ud ? pen_lo : 0.0;
    y_hat[nact] = yh;
    y_err[nact] = a6_cert_add_hi(ye, ep->err_ep);
    nact++;
  }
  if(nact == 0) return 0;
  if(blo > bhi){ a6c_ep_prunes++; return 1; }
  if(bhi - blo > 512) return 0;

  __int128 ed2 = 0, href = 0;
  if(__builtin_mul_overflow((__int128)2, (__int128)E - (__int128)tp_E0, &ed2)
     || __builtin_add_overflow(a6c_ep_href0[n], ed2, &href)){
    a6c_ep_guard++;
    return 0;
  }

  for(long long b0 = blo; b0 <= bhi; b0++){
    A6C_COUNT(ep_b0_iters);
    __int128 m128 = 0;
    int ovf = (t & 1) ? __builtin_sub_overflow(href, (__int128)b0, &m128)
                      : __builtin_add_overflow(href, (__int128)b0, &m128);
    if(ovf){ return 0; }
    if(m128 < 1){ a6c_ep_pole_skips++; continue; }
    int p = (m128 & 1) ? 1 : 2;
    double epen_lo = 0.0;
    a6_cert_outcome_t po = a6_cert_ep_pole_epen_lo(
        &a6c_logtab, m128, a6c_slice.f0num, p, L, 2 * t, &epen_lo);
    if(po == A6_CERT_DEAD){ a6c_ep_pole_skips++; continue; }
    if(po == A6_CERT_UND) epen_lo = 0.0;

    int alive_b0 = 1;
    for(int j=0; j<nact; j++){
      double rem_M = a6_cert_sub_hi(M0_hi[j], epen_lo);
      if(isfinite(rem_M) && rem_M < 0.0){ alive_b0 = 0; break; }
      double rhs_hi = a6_cert_mul_hi(Lam_ep[j], rem_M);
      const a6c_ep_cf_t *ep = &a6c_ep_cf[n][act_q[j]];
      double term = ep->r_d * (double)b0;
      double row = y_hat[j] + term;
      double ez = a6_cert_add_hi(y_err[j],
                                 a6_cert_up_k(4.0 * A6_CERT_U53 * (fabs(y_hat[j]) + fabs(term)), 8));
      double dv_raw = a6_cert_sub_lo(fabs(row), ez);
      double dv = (isfinite(dv_raw) && dv_raw > 0.0) ? dv_raw : 0.0;
      double cost_lo = (dv > 0.0) ? a6_cert_dn_k(dv * dv, 4) : 0.0;
      double lhs_lo = a6_cert_add_lo(cost_lo, used_dual[j] ? pen_arr[j] : 0.0);
      if(isfinite(lhs_lo) && isfinite(rhs_hi) && lhs_lo > rhs_hi){
        alive_b0 = 0;
        break;
      }
    }
    if(alive_b0) return 0;
  }
  a6c_ep_prunes++;
  return 1;
}

static int a6c_lat_leaf_alive(const a6c_lat_cf_t *lc, int n, const long long *x, double M_hi){
  A6C_TIME(lat_leaf);
  if(!lc || !lc->ok || !vb_ok_[n] || E_[0] != L || !x) return 1;
  int m = lc->m, u = lc->u;
  if(m < 0 || m >= ck_nb || m >= CKB || !a6c_mem[m].ok) return 1;
  if(!isfinite(M_hi)) return 1;
  for(int i=0; i<u; i++){
    if(x[i] < -lc->B_int[i] || x[i] > lc->B_int[i]) return 0;
  }
  __int128 A_loc[64], S_loc[64];
  A_loc[0] = L;
  for(int j=1; j<=n; j++){
    A_loc[j] = AZ_[j];
    if(2 * t - j < 64) A_loc[2 * t - j] = AZ_[j];
    S_loc[j] = SZ_[j];
  }
  for(int i=0; i<u; i++){
    int idx = n + 1 + i;
    if(idx >= 64) return 1;
    A_loc[idx] = (__int128)x[i];
    if(2 * t - idx >= 0 && 2 * t - idx < 64) A_loc[2 * t - idx] = (__int128)x[i];
  }
  int klim = (2 * t - 1 > 63) ? 63 : (2 * t - 1);
  long double tl = 0.0L;
  for(int k=n+1; k<=klim; k++){
    if(ipowL_[k] <= 0 || ipowL_[k-1] <= 0 || !a6_iv_ok(a6c_ipL[k])) return 1;
    __int128 tmp = 0, s = 0;
    if(__builtin_mul_overflow((__int128)k, A_loc[k], &tmp)) return 1;
    if(__builtin_mul_overflow(tmp, ipowL_[k-1], &s)) return 1;
    for(int j=1; j<k; j++){
      __int128 p1 = 0, p2 = 0;
      if(__builtin_mul_overflow(A_loc[j], S_loc[k-j], &p1)) return 1;
      if(__builtin_mul_overflow(p1, ipowL_[j-1], &p2)) return 1;
      if(__builtin_add_overflow(s, p2, &s)) return 1;
    }
    if(__builtin_sub_overflow((__int128)0, s, &S_loc[k])) return 1;
    /* Critical sign rule: select by a6c_w_lo_d[k][m] > 0.0; NEVER negate khi[k]. */
    if(a6c_w_lo_d[k][m] > 0.0){
      int oo = a6c_exact_oo(lc->dl, lc->ia, k);
      __int128 t1 = 0, t2 = 0, num = 0;
      if(__builtin_mul_overflow((__int128)2, S_loc[k], &t1)) return 1;
      if(__builtin_mul_overflow((__int128)oo, ipowL_[k], &t2)) return 1;
      if(__builtin_add_overflow(t1, t2, &num)) return 1;
      if(num != 0){
        if(num == ((__int128)1 << 127)) return 1;
        __int128 anum = (num < 0) ? (0 - num) : num;
        a6_iv_t den = a6_iv_mul(a6_iv_pt(2.0L), a6c_ipL[k]);
        a6_iv_t abs_x = a6_iv_div_pos(a6_iv_i128(anum), den);
        a6_iv_t x2 = a6_iv_sqr(abs_x);
        if(!a6_iv_ok(x2)) return 1;
        long double w_lo = (long double)a6c_w_lo_d[k][m];
        tl = a6_ld_dn(tl + a6_ld_dn(w_lo * x2.lo));
        if(!isfinite(tl)) return 1;
        if(tl > (long double)M_hi){ a6c_lat_leaf_kills++; return 0; }
      }
    }
  }
  return 1;
}

static int a6c_lat_dfs(a6c_lat_ctx_t *ctx, int z, double S_rem){
  /* Charge budget on function entry AND every attempted xv (ASTRA §6) */
  if(--ctx->budget <= 0){ a6c_lat_budget_keeps++; return 1; }
  const a6c_lat_cf_t *lc = ctx->lc;
  double s = ctx->y[z];
  double mag_s = fabs(ctx->y[z]);
  for(int i=z+1; i<lc->u; i++){
    double prod = lc->R[z][i] * (double)ctx->x[i];
    s += prod;
    mag_s += fabs(prod);
  }
  double rzz = lc->R[z][z];
  if(!isfinite(s) || !isfinite(mag_s) || !isfinite(S_rem) || !isfinite(rzz) || !(rzz > 0.0)){
    a6c_lat_guard++;
    return 1;
  }
  double Blim = (double)lc->B_int[z];
  double mag_tot = a6_cert_add_hi(mag_s, a6_cert_mul_hi(rzz, Blim));
  double ez = a6_cert_add_hi(
      a6_cert_add_hi(ctx->y_err[z], lc->err_box[z]),
      a6_cert_up_k((double)(lc->u + 4) * A6_CERT_U53 * mag_tot, 8));
  double rad = a6_cert_add_hi(a6_cert_sqrt_hi(S_rem > 0.0 ? S_rem : 0.0), ez);
  double lo_d = ceil(a6_cert_div_lo(a6_cert_sub_lo(-rad, s), rzz));
  double hi_d = floor(a6_cert_div_hi(a6_cert_sub_hi(rad, s), rzz));
  if(!isfinite(ez) || !isfinite(rad) || !isfinite(lo_d) || !isfinite(hi_d)){
    a6c_lat_guard++;
    return 1;
  }
  /* Clip outward window to [-B_int[z], +B_int[z]] BEFORE cast to long long */
  if(lo_d < -Blim) lo_d = -Blim;
  if(hi_d >  Blim) hi_d =  Blim;
  if(lo_d > hi_d) return 0;
  long long lo = (long long)lo_d, hi = (long long)hi_d;
  double x0_d = round(-s / rzz);
  if(!isfinite(x0_d)){ a6c_lat_guard++; return 1; }
  if(x0_d < lo_d) x0_d = lo_d;
  if(x0_d > hi_d) x0_d = hi_d;
  long long x0 = (long long)x0_d;

  for(long long step = 0; ; step++){
    long long cands[2]; int nc = 0;
    if(step == 0) cands[nc++] = x0;
    else {
      if(x0 + step <= hi) cands[nc++] = x0 + step;
      if(x0 - step >= lo) cands[nc++] = x0 - step;
    }
    if(nc == 0) break;
    for(int ci=0; ci<nc; ci++){
      if(--ctx->budget <= 0){ a6c_lat_budget_keeps++; return 1; }
      long long xv = cands[ci];
      double row = s + rzz * (double)xv;
      double dv_raw = a6_cert_sub_lo(fabs(row), ez);
      /* Zero-clamp dv before dn_4(dv * dv) */
      double dv = (isfinite(dv_raw) && dv_raw > 0.0) ? dv_raw : 0.0;
      double cost = (dv > 0.0) ? a6_cert_dn_k(dv * dv, 4) : 0.0;
      if(!isfinite(cost)){ a6c_lat_guard++; return 1; }
      if(cost > S_rem) continue;
      ctx->x[z] = xv;
      if(z == 0){
        if(a6c_lat_leaf_alive(lc, ctx->n, ctx->x, ctx->M_hi)) return 1;
      } else {
        double next_S = a6_cert_sub_hi(S_rem, cost);
        if(!isfinite(next_S)){ a6c_lat_guard++; return 1; }
        if(a6c_lat_dfs(ctx, z - 1, next_S)) return 1;
      }
      if(ctx->budget <= 0) return 1;
    }
  }
  return 0;
}

static int a6c_lat_prune(
    int n, long long E, long long tp_E0, int tp_nv, const int *tp_vars,
    const int *tp_vA, const int *tp_vD, const int *tp_bit,
    int *cm_io, int tp_has_p, const double tp_p[4][2], const double tp_den[4][2]){
  A6C_TIME(lat);
  a6c_lat_calls++;
  if(!a6c_lat_ready[n] || tp_nv <= 0) return 0;
  if(!a6c_slice.valid || a6c_slice.gen != a6c_slice_gen || a6c_cand.cand_gen != a6c_cand_gen){
    a6c_lat_guard++;
    return 0;
  }
  /* Require checked integer X even without a dual (ASTRA §6) */
  __int128 diff = (n & 1) ? ((__int128)tp_E0 - (__int128)E) : ((__int128)E - (__int128)tp_E0);
  if(diff < -((__int128)1 << 52) || diff > ((__int128)1 << 52)){ a6c_lat_guard++; return 0; }
  long long X = (long long)diff;
  double xd = (double)X, ax = fabs(xd);

  int dead = 1, checked = 0;
  int cm = cm_io ? *cm_io : 0;
  for(int v=0; v<tp_nv; v++){
    if(cm_io && !(cm & tp_bit[v])) continue;
    checked = 1;
    const a6c_lat_cf_t *lc = &a6c_lat_cf[n][v];
    if(!lc->ok || lc->u < 2 || lc->u > 4 || lc->u > lat_max_u
       || lc->slice_gen != a6c_slice_gen
       || lc->prefix_gen != a6c_prefix_gen[n]
       || lc->tp_gen != a6c_tp_gen[n]){ dead = 0; break; }
    int vv = tp_vars[v], ia = tp_vA[v], dl = tp_vD[v], m = lc->m;
    if(!(a6c_T_valid_mask[n] & (1 << vv)) || m < 0 || m >= ck_nb || m >= CKB || !a6c_mem[m].ok){
      a6c_lat_guard++; dead = 0; break;
    }
    double req_lo = 0.0;
    a6_cert_outcome_t ro = a6c_req_with_extras(ia, dl, a6c_cand.Q0_hi, a6c_cand.hq0,
                                               a6c_cand.Q4_hi, a6c_cand.hq4, &req_lo);
    if(ro == A6_CERT_DEAD){ if(cm_io) cm &= ~tp_bit[v]; continue; }
    if(ro != A6_CERT_ALIVE){ a6c_lat_guard++; dead = 0; break; }
    double u_hi = a6_cert_bank_u_hi(a6c_const_hi_dl_ia[dl][ia][m], a6c_T_hat[vv][n][m], n);
    double M_hi = a6_cert_sub_hi(u_hi, req_lo);
    double pen_lo = tp_has_p ? tp_p[0][v] : 0.0;
    double den_hi = tp_has_p ? tp_den[0][v] : 0.0;
    if(!isfinite(M_hi) || !isfinite(pen_lo) || pen_lo < 0.0){
      a6c_lat_rem_und++; a6c_lat_guard++; dead = 0; break;
    }
    if(M_hi < 0.0){
      a6c_lat_rem_preneg++;
      if(cm_io) cm &= ~tp_bit[v];
      continue;
    }
    int have_dual = (pen_lo > 0.0 && den_hi > 0.0);
    int used_dual = 0;
    double lam_bar = 0.0;
    if(!a6_cert_gram_lam_bar(lc->u, lc->row_Q, lc->p0_hi, lc->p1_hi, ax,
                             have_dual, pen_lo, den_hi, &used_dual, &lam_bar)){
      a6c_lat_rem_und++; a6c_lat_guard++; dead = 0; break;
    }
    double S_hi = 0.0;
    a6_cert_outcome_t st = a6_cert_lat_rem_hi(lam_bar, M_hi, used_dual ? pen_lo : 0.0, &S_hi);
    if(st == A6_CERT_ALIVE) a6c_lat_rem_alive++;
    else if(st == A6_CERT_DEAD){ a6c_lat_rem_dead++; if(cm_io) cm &= ~tp_bit[v]; continue; }
    else { a6c_lat_rem_und++; a6c_lat_guard++; dead = 0; break; }

    if(S_hi >= lat_slack){ dead = 0; break; }
    a6c_lat_ctx_t ctx;
    ctx.lc = lc; ctx.n = n; ctx.budget = lat_budget; ctx.M_hi = M_hi;
    for(int z=0; z<lc->u; z++){
      double yh = lc->y0[z] + lc->y1[z] * xd;
      double ym = a6_cert_add_hi(fabs(lc->y0[z]), a6_cert_mul_hi(fabs(lc->y1[z]), ax));
      double ye = a6_cert_add_hi(
          a6_cert_add_hi(lc->eps_y0[z], a6_cert_mul_hi(lc->eps_y1[z], ax)),
          a6_cert_up_k(4.0 * A6_CERT_U53 * ym, 8));
      if(!isfinite(yh) || !isfinite(ye)){ a6c_lat_guard++; dead = 0; goto out_keep; }
      ctx.y[z] = yh;
      ctx.y_err[z] = ye;
    }
    if(a6c_lat_dfs(&ctx, lc->u - 1, S_hi)){ dead = 0; break; }
    if(cm_io) cm &= ~tp_bit[v];
  }
out_keep:
  if(!checked) return 0;
  if(cm_io) *cm_io = cm;
  if(dead){ a6c_lat_prunes++; return 1; }
  return 0;
}
/* === WS-L END === */

static inline void hz_extend(int n){
  hz_ok_[n]=0;
  if(!hz_ok_[n-1] || ipowL_[n]==0) return;
  azm_[n] = (double)fabsl(az_ld_[n]); azlm_[n] = azm_[n]*lpd_[n-1]; szm_[n] = (double)fabsl(sz_ld_[n]);
  if(azlm_[n] > 1e36) return;
  AZL_[n] = AZ_[n]*ipowL_[n-1];
  double mg=0.0;
  for(int i=1;i<=n;i++) mg += azlm_[i]*hzm_[n-i];
  if(mg > 1e36) return;
  __int128 s=0;
  for(int i=1;i<=n;i++) s += AZL_[i]*HZ_[n-i];
  HZ_[n] = -s; hzm_[n] = i128_absd(HZ_[n]); hz_ok_[n]=1;
}

// Exact affine tail rows for the known prefix A_0..A_p (p = n-1) at a level-n node.
// For r = 0..R-1, k = n+1+r:
//   c_k = gb[r] + gx[r]*(A_n - x0) + sum_{i<u} G[r][i]*A_{n+1+i},   u = t-n.
// Returns R (0 if unusable).
static int tp_build(int n, __int128 x0, long double *gb, long double *gx, long double G[][TPU]){
  int p = n-1, u = t-n;
  if(p < 1 || u < 1 || u > TPU || !hz_ok_[p]) return 0;
  int K = 2*p + 1;
  __int128 CN[64]; double cnm[64];
  for(int k=1;k<=p;k++){ CN[k]=SZ_[k]; cnm[k]=szm_[k]; }
  double x0m = i128_absd(x0);
  int R = 0;
  for(int k=p+1;k<=K;k++){
    if(ipowL_[k]==0) break;
    double mg=0.0;
    for(int i=1;i<=p;i++) mg += azlm_[i]*cnm[k-i];
    if(mg > 1e36) break;
    __int128 s=0;
    for(int i=1;i<=p;i++) s += AZL_[i]*CN[k-i];
    CN[k] = -s; cnm[k] = i128_absd(CN[k]);
    if(k == n) continue;                       // row k = n is the level-n term itself
    __int128 cst = CN[k], g[TPU+1];
    double cm = cnm[k]; int bad=0;
    for(int i=0;i<=u;i++) g[i]=0;
    for(int j=p+1;j<=k;j++){
      int jp = (j<=t) ? j : 2*t-j;
      double fm = (double)k*lpd_[j-1]*hzm_[k-j];
      if(ipowL_[j-1]==0 || fm > 1e28){ bad=1; break; }
      __int128 f = (__int128)k*ipowL_[j-1]*HZ_[k-j];
      if(jp<=p){
        double m2 = fm*azm_[jp];
        if(m2 > 1e35){ bad=1; break; }
        cm += m2; cst -= f*AZ_[jp];
      } else g[jp-n] -= f;                     // index 0 <-> A_n, i+1 <-> A_{n+1+i}
    }
    if(bad) break;
    { double gm = i128_absd(g[0])*x0m; if(gm > 1e35 || cm + gm > 1e36) break; cst += g[0]*x0; }
    long double inv_pk = inv_ipowL_[k];
    gb[R] = i128_ld(cst) * inv_pk;
    gx[R] = i128_ld(g[0]) * inv_pk;
    for(int i=0;i<u;i++) G[R][i] = i128_ld(g[i+1]) * inv_pk;
    R++;
  }
  return R;
}

// Per-node preparation: for each tail member and variant, the certified penalty as a function of
// X = A_n - x0:  P(X) >= ( |n0 + n1 X + n2 X^2| - (e0 + e1|X| + e2 X^2) )_+^2 / ((d0 + 2 d1 X + d2 X^2)(1+gam)).
static void tp_node_prepare(int n, __int128 x0, int nv, const int *vars){
  if(__builtin_expect(a6c_on,0)) a6c_tp_prep++;
  tp_ready_[n]=0;
  ep_ready_[n]=0;
  lat_ready_[n]=0;
  for(int v=0;v<2;v++) lat_cf_[n][v].ok=0;
  for(int q=0;q<4;q++) ep_cf_[n][q].ok=0;
  long double gb[64], gx[64], G[64][TPU];
  int u = t-n, R = tp_build(n, x0, gb, gx, G);
  if(R <= u) return;
  if(ep_on && mode==MODE_B1 && u>=2 && u<=4){
    __int128 href = 0;
    for(int j=0;j<n;j++) href += (j&1) ? -2*AZ_[j] : 2*AZ_[j];
    href += (n&1) ? -2*x0 : 2*x0;
    ep_href0_[n] = href;
  }
  // S1 (ENUM_Q_TP_FAST): double-only projection.  Certificate validity:
  // ANY lambda is admissible in the dual bound; skipping the long-double
  // refinement only changes lambda's quality, and the e0/e1/e2 error terms
  // (which already absorb projection inexactness, incl. the exact
  // fabsl(eb)/fabsl(eg) column-residual terms below) are widened via gam
  // from long-double to double rounding scale.  Default off until A/B'd.
  const long double gam = tp_fast ? 256.0L*2.220446049250313e-16L
                                  : 256.0L*1.0842021724855044e-19L;
  for(int q=0;q<tp_nm;q++){
    int rows[64], nr=0;
    long double sw[64];
    for(int r=0;r<R;r++){ int k=n+1+r; if(k<64 && tp_sw_[q][k] > 0.0L){ rows[nr]=r; sw[nr]=tp_sw_[q][k]; nr++; } }
    if(nr <= u){ for(int v=0;v<nv;v++){ tp_coef_t z={0,0,0,1,0,0,0,1e300L,0,0}; tp_cf_[n][q][v]=z; } continue; }
    // Projection residuals of sw*gx and sw*bb against the weighted columns C_i = sw*G_i:
    // Gram-Schmidt in double (fast), then one refinement step in long double against the
    // actual columns (normal equations solved with the double R factor), which restores
    // long-double-level orthogonality.  Any vector is admissible in the certificate, so the
    // quality of this step affects only the strength of the bound.
    long double gx_loc[64], gb_loc[64], sw_gx[64], G_loc[TPU][64], C[TPU][64];
    for(int a=0;a<nr;a++){
      int rr = rows[a];
      gx_loc[a] = gx[rr]; gb_loc[a] = gb[rr]; sw_gx[a] = sw[a] * gx_loc[a];
    }
    for(int i=0;i<u;i++){
      for(int a=0;a<nr;a++) G_loc[i][a] = G[rows[a]][i];
    }
    double Qd[TPU][64], Rd[TPU][TPU]; int qi[TPU], nq=0;
    for(int i=0;i<u;i++){
      double col[64], nrm0=0.0;
      for(int a=0;a<nr;a++){ C[i][a]=sw[a]*G_loc[i][a]; col[a]=(double)C[i][a]; nrm0+=col[a]*col[a]; }
      if(nrm0 <= 0.0) continue;
      double rr[TPU];
      for(int z=0;z<nq;z++) rr[z]=0.0;
      for(int z=0;z<nq;z++){
        double d=0.0; for(int a=0;a<nr;a++) d+=Qd[z][a]*col[a];
        for(int a=0;a<nr;a++) col[a]-=d*Qd[z][a];
        rr[z]=d;
      }
      double nrm=0.0; for(int a=0;a<nr;a++) nrm+=col[a]*col[a];
      if(nrm < 0.25*nrm0 && nrm > 1e-24*nrm0){
        for(int z=0;z<nq;z++){
          double d=0.0; for(int a=0;a<nr;a++) d+=Qd[z][a]*col[a];
          for(int a=0;a<nr;a++) col[a]-=d*Qd[z][a];
          rr[z]+=d;
        }
        nrm=0.0; for(int a=0;a<nr;a++) nrm+=col[a]*col[a];
      }
      if(nrm <= 1e-20*nrm0) continue;            // numerically dependent column: leave it out
      nrm=sqrt(nrm);
      double inv_nrm = 1.0 / nrm;
      for(int a=0;a<nr;a++) Qd[nq][a]=col[a]*inv_nrm;
      for(int z=0;z<nq;z++) Rd[z][nq]=rr[z];
      Rd[nq][nq]=nrm; qi[nq]=i; nq++;
    }
    long double rg[64];
    #define TP_PROJECT(SRC, DST) do{ \
      double w_[64], wn0_=0.0; \
      for(int a=0;a<nr;a++){ w_[a]=(double)(SRC)[a]; wn0_+=w_[a]*w_[a]; } \
      for(int z=0;z<nq;z++){ \
        double d=0.0; for(int a=0;a<nr;a++) d+=Qd[z][a]*w_[a]; \
        for(int a=0;a<nr;a++) w_[a]-=d*Qd[z][a]; } \
      double wn1_=0.0; for(int a=0;a<nr;a++) wn1_+=w_[a]*w_[a]; \
      if(wn1_ < 0.25*wn0_ && wn1_ > 0.0){ \
        for(int z=0;z<nq;z++){ \
          double d=0.0; for(int a=0;a<nr;a++) d+=Qd[z][a]*w_[a]; \
          for(int a=0;a<nr;a++) w_[a]-=d*Qd[z][a]; } } \
      for(int a=0;a<nr;a++) (DST)[a]=(long double)w_[a]; \
      if(tp_fast){} else { /* refinement: DST -= C y,  R^T R y = C^T DST */ \
      double g_[TPU], y_[TPU]; \
      for(int z=0;z<nq;z++){ long double s_=0.0L; for(int a=0;a<nr;a++) s_+=C[qi[z]][a]*(DST)[a]; g_[z]=(double)s_; } \
      for(int z=0;z<nq;z++){ double s_=g_[z]; for(int y=0;y<z;y++) s_-=Rd[y][z]*y_[y]; y_[z]=s_/Rd[z][z]; } \
      for(int z=nq-1;z>=0;z--){ double s_=y_[z]; for(int y=z+1;y<nq;y++) s_-=Rd[z][y]*y_[y]; y_[z]=s_/Rd[z][z]; } \
      for(int z=0;z<nq;z++){ long double yz=(long double)y_[z]; for(int a=0;a<nr;a++) (DST)[a]-=yz*C[qi[z]][a]; } \
      } \
    }while(0)
    TP_PROJECT(sw_gx, rg);
    // Compute v-invariant lg_a, n2, d2, a2, and e1 tail inline on v == 0 (single pass for nv == 1),
    // then reuse them on v > 0 (avoids redundant work in MODE_A1B0 without adding overhead for nv == 1).
    long double lg_a[64], g_n2=0.0L, g_a2=0.0L, g_d2=0.0L, g_e1_tail=0.0L;
    for(int v=0;v<nv;v++){
      int vv = vars[v];
      long double bb[64], sw_bb[64], rb[64], lb_a[64];
      for(int a=0;a<nr;a++){ bb[a]=gb_loc[a]+(long double)ck_offt_[vv][n+1+rows[a]]; sw_bb[a]=sw[a]*bb[a]; }
      TP_PROJECT(sw_bb, rb);
      // lambda(X) = sw*(rb + X rg);  residual row value = bb + X gx + G.x
      tp_coef_t c; long double a0=0,a1=0;
      c.n0=c.n1=c.d0=c.d1=c.d1a=0.0L;
      if(v == 0){
        long double a2=0.0L;
        c.n2=c.d2=0.0L;
        for(int a=0;a<nr;a++){
          long double lb_=sw[a]*rb[a], lg_=sw[a]*rg[a], gxa=gx_loc[a];
          lb_a[a]=lb_; lg_a[a]=lg_;
          c.n0 += lb_*bb[a]; c.n1 += lb_*gxa + lg_*bb[a]; c.n2 += lg_*gxa;
          a0 += fabsl(lb_*bb[a]); a1 += fabsl(lb_*gxa) + fabsl(lg_*bb[a]); a2 += fabsl(lg_*gxa);
          c.d0 += rb[a]*rb[a]; c.d1 += rb[a]*rg[a]; c.d1a += fabsl(rb[a]*rg[a]); c.d2 += rg[a]*rg[a];
        }
        g_n2=c.n2; g_a2=a2; g_d2=c.d2;
        c.e0 = gam*a0; c.e1 = gam*a1; c.e2 = gam*a2;
        for(int i=0;i<u;i++){
          long double eb=0,eg=0,sb=0,sg=0;
          for(int a=0;a<nr;a++){
            long double gi=G_loc[i][a], pb=lb_a[a]*gi, pg=lg_a[a]*gi;
            eb+=pb; eg+=pg; sb+=fabsl(pb); sg+=fabsl(pg);
          }
          long double e1i = (fabsl(eg) + gam*sg)*tp_B_[n+1+i];
          g_e1_tail += e1i;
          c.e0 += (fabsl(eb) + gam*sb)*tp_B_[n+1+i];
          c.e1 += e1i;
        }
      } else {
        c.n2=g_n2; c.d2=g_d2;
        for(int a=0;a<nr;a++){
          long double lb_=sw[a]*rb[a], lg_=lg_a[a], gxa=gx_loc[a];
          lb_a[a]=lb_;
          c.n0 += lb_*bb[a]; c.n1 += lb_*gxa + lg_*bb[a];
          a0 += fabsl(lb_*bb[a]); a1 += fabsl(lb_*gxa) + fabsl(lg_*bb[a]);
          c.d0 += rb[a]*rb[a]; c.d1 += rb[a]*rg[a]; c.d1a += fabsl(rb[a]*rg[a]);
        }
        c.e0 = gam*a0; c.e1 = gam*a1 + g_e1_tail; c.e2 = gam*g_a2;
        for(int i=0;i<u;i++){
          long double eb=0,sb=0;
          for(int a=0;a<nr;a++){
            long double pb=lb_a[a]*G_loc[i][a];
            eb+=pb; sb+=fabsl(pb);
          }
          c.e0 += (fabsl(eb) + gam*sb)*tp_B_[n+1+i];
        }
      }
      tp_cf_[n][q][v]=c;
      // PR #20 §1+§2: capture QR factor for integer-lattice sphere decoding (u <= lat_max_u)
      if(q == 0 && lat_on && u >= 2 && u <= lat_max_u && nq == u){
        lat_coef_t *lc = &lat_cf_[n][v];
        lc->ok = 1; lc->u = u; lc->m = tp_mem_[0]; lc->vv = vv;
        if(v > 0){
          const lat_coef_t *l0 = &lat_cf_[n][0];
          memcpy(lc->R, l0->R, sizeof(lc->R));
          memcpy(lc->y1, l0->y1, sizeof(lc->y1));
          memcpy(lc->err, l0->err, sizeof(lc->err));
        }
        for(int z=0;z<u;z++){
          long double s0=0.0L;
          for(int a=0;a<nr;a++){
            s0 += (long double)Qd[z][a] * sw_bb[a];
          }
          lc->y0[z] = (double)s0;
          if(v == 0){
            for(int i=0;i<u;i++) lc->R[z][i] = (i >= z) ? Rd[z][i] : 0.0;
            long double s1=0.0L, ez=0.0L;
            for(int a=0;a<nr;a++) s1 += (long double)Qd[z][a] * sw_gx[a];
            lc->y1[z] = (double)s1;
            for(int i=0;i<u;i++){
              long double dot=0.0L;
              for(int a=0;a<nr;a++) dot += (long double)Qd[z][a] * C[i][a];
              double rzi = (i >= z) ? Rd[z][i] : 0.0;
              ez += fabsl(dot - (long double)rzi) * tp_B_[n+1+i];
            }
            lc->err[z] = (double)ez + 1e-7;
          }
          if(!isfinite(lc->y0[z]) || !isfinite(lc->y1[z]) || !isfinite(lc->err[z])) lc->ok = 0;
        }
        if(lc->ok) lat_ready_[n] = 1;
      }
    }
    if(q == 0 && lat_ready_[n]){
      long double invL = 1.0L / (long double)L;
      for(int j=1;j<n;j++) lat_a_[n][j] = az_ld_[j] * invL;
      lat_x0_[n] = i128_ld(x0);
    }
    // Astra Round-2.5 endpoint-first 1D QR projection for Odd Case B (B1), u = t-n in {2,3,4}.
    // Fast path when nq == u: solve R^T w = alpha (alpha_i = -sgn_i for i<u-1, alpha_{u-1} = 1)
    // in <= 4 steps using the existing Qd*Rd factorization of C, normalize qend in long double,
    // and check exact long double r and e_orth against the original U[i]; fall back to full QR
    // when nq < u, ill-conditioned, or residual exceeds threshold.
    if(ep_on && mode==MODE_B1 && u>=2 && u<=4){
      int ep_fast_ok = 0;
      if(t <= 12 && nq == u){
        double w[4]; int diag_ok = 1;
        for(int z=0;z<u;z++){
          if(fabs(Rd[z][z]) < 1e-12){ diag_ok = 0; break; }
          double sv = (z == u - 1) ? 1.0 : (((u - 1 - z) & 1) ? -2.0 : 2.0);
          for(int y=0;y<z;y++) sv -= Rd[y][z] * w[y];
          w[z] = sv / Rd[z][z];
        }
        if(diag_ok){
          long double qend[64], qn2 = 0.0L;
          for(int a=0;a<nr;a++){
            long double qv = 0.0L;
            for(int z=0;z<u;z++) qv += (long double)w[z] * (long double)Qd[z][a];
            qend[a] = qv; qn2 += qv * qv;
          }
          if(qn2 > 0.0L){
            long double inv_qn = 1.0L / sqrtl(qn2);
            for(int a=0;a<nr;a++) qend[a] *= inv_qn;
            long double r_ex = 0.0L, c0_ex = 0.0L;
            for(int a=0;a<nr;a++){ r_ex += qend[a] * C[u-1][a]; c0_ex += C[u-1][a] * C[u-1][a]; }
            if(c0_ex > 0.0L && r_ex > 1e-10L * sqrtl(c0_ex)){
              long double e_orth = 0.0L;
              for(int i=0;i<u-1;i++){
                long double sgn = ((u - 1 - i) & 1) ? 2.0L : -2.0L, d = 0.0L;
                for(int a=0;a<nr;a++) d += qend[a] * (C[i][a] + sgn * C[u-1][a]);
                e_orth += fabsl(d) * tp_B_[n+1+i];
              }
              if(e_orth <= 1e-9L && e_orth <= 1e-6L * r_ex){
                long double d0 = 0.0L, d1 = 0.0L;
                int vv = vars[0];
                for(int a=0;a<nr;a++){
                  d0 += qend[a] * sw[a] * (gb_loc[a] + (long double)ck_offt_[vv][n+1+rows[a]]);
                  d1 += qend[a] * sw_gx[a];
                }
                ep_cf_[n][q].ok = 1;
                ep_cf_[n][q].r = (double)r_ex;
                ep_cf_[n][q].d0 = (double)d0;
                ep_cf_[n][q].d1 = (double)d1;
                ep_cf_[n][q].err = (double)e_orth + 1e-9;
                ep_ready_[n] = 1;
                ep_fast_ok = 1;
                ep_fast_accept++;
              }
            }
          }
        }
      }
      if(!ep_fast_ok){
      if(t <= 12) ep_fast_fallback++;
      long double U[4][64], Qm[4][64];
      for(int i=0;i<u-1;i++){
        long double sgn = ((u - 1 - i) & 1) ? 2.0L : -2.0L;
        for(int a=0;a<nr;a++) U[i][a] = C[i][a] + sgn * C[u-1][a];
      }
      int nm = 0;
      for(int i=0;i<u-1;i++){
        long double col[64], n0 = 0.0L;
        for(int a=0;a<nr;a++){ col[a] = U[i][a]; n0 += col[a]*col[a]; }
        if(n0 <= 0.0L) continue;
        for(int z=0;z<nm;z++){
          long double d = 0.0L;
          for(int a=0;a<nr;a++) d += Qm[z][a]*col[a];
          for(int a=0;a<nr;a++) col[a] -= d*Qm[z][a];
        }
        long double n1 = 0.0L;
        for(int a=0;a<nr;a++) n1 += col[a]*col[a];
        if(n1 < 0.25L * n0 && n1 > 1e-28L * n0){
          for(int z=0;z<nm;z++){
            long double d = 0.0L;
            for(int a=0;a<nr;a++) d += Qm[z][a]*col[a];
            for(int a=0;a<nr;a++) col[a] -= d*Qm[z][a];
          }
          n1 = 0.0L;
          for(int a=0;a<nr;a++) n1 += col[a]*col[a];
        }
        if(n1 <= 1e-24L * n0) continue;
        long double inv_n1 = 1.0L / sqrtl(n1);
        for(int a=0;a<nr;a++) Qm[nm][a] = col[a] * inv_n1;
        nm++;
      }
      long double vend[64], c0 = 0.0L;
      for(int a=0;a<nr;a++){ vend[a] = C[u-1][a]; c0 += vend[a]*vend[a]; }
      for(int z=0;z<nm;z++){
        long double d = 0.0L;
        for(int a=0;a<nr;a++) d += Qm[z][a]*vend[a];
        for(int a=0;a<nr;a++) vend[a] -= d*Qm[z][a];
      }
      long double r2 = 0.0L;
      for(int a=0;a<nr;a++) r2 += vend[a]*vend[a];
      if(r2 < 0.25L * c0 && r2 > 1e-28L * c0){
        for(int z=0;z<nm;z++){
          long double d = 0.0L;
          for(int a=0;a<nr;a++) d += Qm[z][a]*vend[a];
          for(int a=0;a<nr;a++) vend[a] -= d*Qm[z][a];
        }
        r2 = 0.0L;
        for(int a=0;a<nr;a++) r2 += vend[a]*vend[a];
      }
      if(c0 > 0.0L && r2 > 1e-20L * c0){
        long double r = sqrtl(r2), qend[64], e_orth = 0.0L, d0 = 0.0L, d1 = 0.0L;
        for(int a=0;a<nr;a++) qend[a] = vend[a] / r;
        for(int i=0;i<u-1;i++){
          long double d = 0.0L;
          for(int a=0;a<nr;a++) d += qend[a]*U[i][a];
          e_orth += fabsl(d) * tp_B_[n+1+i];
        }
        int vv = vars[0];
        for(int a=0;a<nr;a++){
          d0 += qend[a] * sw[a] * (gb_loc[a] + (long double)ck_offt_[vv][n+1+rows[a]]);
          d1 += qend[a] * sw_gx[a];
        }
        ep_cf_[n][q].ok = 1;
        ep_cf_[n][q].r = (double)r;
        ep_cf_[n][q].d0 = (double)d0;
        ep_cf_[n][q].d1 = (double)d1;
        ep_cf_[n][q].err = (double)e_orth + 1e-9;
        ep_ready_[n] = 1;
      }
      }
    }
  }
  tp_ready_[n]=1; tp_nodes++;
}

// Certified tail penalty for candidate offset X = A_n - x0 (small exact integer).
static inline double tp_pen(int n, int q, int v, long double X){
  const tp_coef_t *c = &tp_cf_[n][q][v];
  if(tp_fast){
    // S4: double evaluation; coefficients rounded to double and error
    // terms padded by double-eps relative magnitude so the returned
    // penalty never exceeds the long-double value by more than the
    // existing (1-1e-12) shrink absorbs... padded explicitly below.
    double xd = (double)X, ax = fabs(xd), x2 = xd*xd;
    double n0=(double)c->n0, n1=(double)c->n1, n2=(double)c->n2;
    double pad = 1e-12*(fabs(n0)+fabs(n1)*ax+fabs(n2)*x2+1.0);
    double num = fabs(n0 + n1*xd + n2*x2)
               - ((double)c->e0 + (double)c->e1*ax + (double)c->e2*x2 + pad);
    double den = (double)c->d0 + 2.0*(double)c->d1*xd + (double)c->d2*x2
               + 2.7755575615628914e-17*((double)c->d0 + 2.0*(double)c->d1a*ax + (double)c->d2*x2)
               + 1e-12*(fabs((double)c->d0)+fabs((double)c->d2)*x2+1.0);
    if(num <= 0.0 || den <= 0.0) return 0.0;
    return num*num/den*(1.0-1e-9);
  }
  long double ax = fabsl(X), X2 = X*X;
  long double num = fabsl(c->n0 + c->n1*X + c->n2*X2) - (c->e0 + c->e1*ax + c->e2*X2);
  // upper bound on den = sum_k (rb_k + X rg_k)^2, including the rounding of its three sums
  long double den = c->d0 + 2.0L*c->d1*X + c->d2*X2
                  + 2.7755575615628914e-17L*(c->d0 + 2.0L*c->d1a*ax + c->d2*X2);
  if(num <= 0.0L || den <= 0.0L) return 0.0;
  return (double)(num*num/den*(1.0L-1e-12L));
}

// PR #20 §1+§2: Rigorous Fincke-Pohst sphere decoding over integer A_{n+1..t}
// + exact quadratic tail rows k = n+1..2t-1 at each surviving lattice point.
// Returns 1 if an integer completion survives (or budget hit), 0 if PROVED dead.
typedef struct {
  const lat_coef_t *lc;
  int n, u, m, vv, klim, budget, arrays_ready;
  double y[TPU], bnd_no_tp, req, max_pen, cn, invL;
  double a[64], abs_a[64], c[64], mag[64], B_lim[TPU];
  long double an_ld, cn_ld;
  long long x[TPU];
  int quad_killed;
} lat_ctx_t;

static int lat_check_leaf(lat_ctx_t *ctx){
  int n = ctx->n, u = ctx->u, m = ctx->m, vv = ctx->vv;
  for(int i=0;i<u;i++){
    if(fabs((double)ctx->x[i]) > ctx->B_lim[i]) return 0;
  }
  if(!lat_quad) return 1;
  // Lazy one-time population of invariant a[1..n], abs_a[1..n], c[1..n], mag[1..n]
  // on the first surviving leaf (avoids setup work when lat_dfs visits 0 leaves).
  double *a = ctx->a, *abs_a = ctx->abs_a, *c = ctx->c, *mag = ctx->mag;
  double invL = ctx->invL;
  if(!ctx->arrays_ready){
    for(int j=1;j<n;j++){
      double aj = (double)lat_a_[n][j], abj = fabs(aj);
      a[j] = aj; abs_a[j] = abj;
      if(2*t - j < 64){ a[2*t - j] = aj; abs_a[2*t - j] = abj; }
    }
    double an = (double)ctx->an_ld, abn = fabs(an);
    a[n] = an; abs_a[n] = abn;
    if(2*t - n < 64){ a[2*t - n] = an; abs_a[2*t - n] = abn; }
    for(int k=1;k<n;k++){
      double ck = (double)vb_c_[k];
      c[k] = ck; mag[k] = fabs(ck);
    }
    c[n] = ctx->cn; mag[n] = fabs(ctx->cn);
    ctx->arrays_ready = 1;
  }
  for(int i=0;i<u;i++){
    int idx = n + 1 + i;
    double ai = (double)ctx->x[i] * invL;
    double abi = fabs(ai);
    a[idx] = ai; abs_a[idx] = abi;
    if(idx < t){ a[2*t - idx] = ai; abs_a[2*t - idx] = abi; }
  }
  double pen = 0.0;
  double max_pen = ctx->max_pen;
  int klim = ctx->klim;
  for(int k=n+1;k<=klim;k++){
    double sk = -(double)k * a[k];
    double mk = (double)k * abs_a[k];
    for(int j=1;j<k;j++){
      sk -= a[j] * c[k-j];
      mk += abs_a[j] * mag[k-j];
    }
    c[k] = sk;
    mag[k] = mk;
    double w = -ck_kap_T_[k][m];
    if(w > 0.0){
      double eps = 1e-11 * (mk + 1.0);
      double dv = fabs(sk + ck_offt_[vv][k]) - eps;
      if(dv > 0.0){
        pen += w * dv * dv;
        if(pen > max_pen){
          ctx->quad_killed = 1;
          return 0;
        }
      }
    }
  }
  return 1;
}

static int lat_dfs(lat_ctx_t *ctx, int z, double S_rem){
  if(--ctx->budget <= 0) return 1;  // budget exceeded -> conservative abort (alive)
  const lat_coef_t *lc = ctx->lc;
  double s = ctx->y[z];
  for(int i=z+1;i<ctx->u;i++) s += lc->R[z][i] * (double)ctx->x[i];
  double ez = lc->err[z] + 1e-7 * (fabs(ctx->y[z]) + 1.0);
  double rzz = lc->R[z][z];
  if(!isfinite(s) || !isfinite(ez) || !isfinite(S_rem) || !isfinite(rzz) || rzz <= 0.0) return 1;
  double rad = sqrt(S_rem > 0.0 ? S_rem : 0.0) + ez;
  double blim = ctx->B_lim[z];
  double lo_d = ceil((-rad - s) / rzz);
  double hi_d = floor((rad - s) / rzz);
  if(!isfinite(rad) || !isfinite(blim) || !isfinite(lo_d) || !isfinite(hi_d)) return 1;
  if(lo_d < -blim) lo_d = -ceil(blim);
  if(hi_d >  blim) hi_d =  ceil(blim);
  if(lo_d > hi_d) return 0;
  if(fabs(lo_d) > 4.0e15 || fabs(hi_d) > 4.0e15) return 1;
  long long lo = (long long)lo_d;
  long long hi = (long long)hi_d;
  // Schnorr-Euchner outward ordering from nearest integer x0
  double x0_d = round(-s / rzz);
  if(!isfinite(x0_d)) return 1;
  if(x0_d < lo_d) x0_d = lo_d;
  if(x0_d > hi_d) x0_d = hi_d;
  long long x0 = (long long)x0_d;
  for(long long step = 0; ; step++){
    long long cands[2]; int nc = 0;
    if(step == 0){ cands[nc++] = x0; }
    else {
      if(x0 + step <= hi) cands[nc++] = x0 + step;
      if(x0 - step >= lo) cands[nc++] = x0 - step;
    }
    if(nc == 0) break;
    for(int ci=0;ci<nc;ci++){
      long long xv = cands[ci];
      double dv = fabs(s + rzz * (double)xv) - ez;
      double cost = (dv > 0.0) ? (dv * dv) : 0.0;
      if(cost > S_rem) continue;
      ctx->x[z] = xv;
      if(z == 0){
        if(lat_check_leaf(ctx)) return 1;
      } else {
        if(lat_dfs(ctx, z - 1, S_rem - cost)) return 1;
      }
      if(ctx->budget <= 0) return 1;
    }
  }
  return 0;
}

static inline int lat_prune(int n, int tp_nv, const int *tp_vars, const double *tp_req,
                            double tp_p[4][2], long double X, double cn, long double cn_ld,
                            int *mask_io, const int *tp_bit){
  if(__builtin_expect(a6c_on,0)) a6c_lat_calls++;
  if(tp_nv <= 0) return 0;
  int dead = 1, any_quad = 0, checked = 0;
  int cm = mask_io ? *mask_io : 0;
  long double an_ld = (lat_x0_[n] + X) / (long double)L;
  int ctx_inited = 0;
  lat_ctx_t ctx;
  for(int v=0; v<tp_nv; v++){
    if(mask_io && !(cm & tp_bit[v])) continue;
    checked = 1;
    const lat_coef_t *lc = &lat_cf_[n][v];
    if(!lc->ok){ dead = 0; break; }
    int vv = tp_vars[v], m = lc->m;
    double x = cn + ck_offt_[vv][n];
    double bnd_no_tp = ck_const_[vv][m] + ck_s_[vv][n-1][m] + ck_kap_T_[n][m]*x*x;
    double bnd = bnd_no_tp - tp_p[0][v];
    double S = bnd - tp_req[v] + 1e-5*(1.0 + fabs(bnd)) + 1e-4;
    if(!isfinite(bnd_no_tp) || !isfinite(bnd) || !isfinite(S)){ dead = 0; break; }
    if(S >= lat_slack){ dead = 0; break; }
    if(S < 0.0){ if(mask_io) cm &= ~tp_bit[v]; continue; }  // already dead
    if(!ctx_inited){
      ctx.invL = 1.0 / (double)L;
      ctx.klim = (2*t - 1 > 63) ? 63 : (2*t - 1);
      ctx.arrays_ready = 0;
      for(int i=0;i<lc->u;i++) ctx.B_lim[i] = (double)tp_B_[n+1+i] + 1.0;
      ctx_inited = 1;
    }
    ctx.lc = lc; ctx.n = n; ctx.u = lc->u; ctx.m = m; ctx.vv = vv;
    ctx.budget = lat_budget;
    ctx.bnd_no_tp = bnd_no_tp; ctx.req = tp_req[v];
    ctx.max_pen = bnd_no_tp - tp_req[v] + 1e-5 * (1.0 + fabs(bnd_no_tp));
    ctx.cn = cn; ctx.an_ld = an_ld; ctx.cn_ld = cn_ld;
    ctx.quad_killed = 0;
    for(int z=0;z<lc->u;z++) ctx.y[z] = lc->y0[z] + lc->y1[z] * (double)X;
    if(lat_dfs(&ctx, lc->u - 1, S)){ dead = 0; break; }
    if(mask_io) cm &= ~tp_bit[v];
    if(ctx.quad_killed) any_quad = 1;
  }
  if(!checked) return 0;
  if(mask_io) *mask_io = cm;
  if(dead){
    lat_prunes++;
    if(any_quad) lat_quad_prunes++;
    return 1;
  }
  return 0;
}

static inline double eval_poly(double *g,int deg,double x){
  double v=0; for(int i=0;i<=deg;i++) v=v*x+g[i]; return v;
}

static inline double pow_int(double x, int p){
  double r=1.0;
  while(p>0){ if(p&1) r*=x; x*=x; p>>=1; }
  return r;
}

static inline double calc_whole_lb(int is_A, int delta, double log_disc_max,
                                   double Q0_max, double Q4_max){
  int d = 2*t + delta + (is_A ? 3 : 2);
  int a_exp = delta ? 2 : 1;
  int b_exp = 1 + (is_A ? 1 : 0);
  int c_exp = (2*t - 2) + delta + (is_A ? 1 : 0);
  (void)Q0_max; (void)Q4_max;
  double logP_max = 2.0*log_disc_max + a_exp*cur_logQ0 + b_exp*cur_logQ4 - c_exp*logL;
  double extra_min = 0.0;
  if(delta) extra_min += is_A ? (0.5 / Q0_max) : (1.0 / Q0_max);
  if(is_A)  extra_min += delta ? (0.5 / Q4_max) : (1.0 / Q4_max);
  return (2.0*t) * exp((-(double)d * logL - logP_max) / (2.0*t)) + extra_min;
}

static inline double mode_whole_lb(double log_disc_val, double Q0_val, double Q4_val){
  if(mode==MODE_A0)       return calc_whole_lb(1, 0, log_disc_val, Q0_val, Q4_val);
  else if(mode==MODE_A1)  return calc_whole_lb(1, 1, log_disc_val, Q0_val, Q4_val);
  else if(mode==MODE_B0)  return calc_whole_lb(0, 0, log_disc_val, Q0_val, Q4_val);
  else if(mode==MODE_B1)  return calc_whole_lb(0, 1, log_disc_val, Q0_val, Q4_val);
  double lbA = calc_whole_lb(1, 1, log_disc_val, Q0_val, Q4_val);
  double lbB = calc_whole_lb(0, 0, log_disc_val, Q0_val, Q4_val);
  return fmin(lbA, lbB);
}

// ---- v0.9 certified upper bound on log|disc Q| for the leaf test (docs/reviews/last-look_A12_leaf_exact_discriminant.md) ----
// The leaf test takes log|disc Q| from the values of Q at the roots of Q' in double precision; the error grows
// about sixfold per step in t and passes the margin at t = 14. A rejection is sound if the number used for
// log|disc Q| is at least the true value. So when the double test would reject a leaf, step 4 of rec and
// lf_reject decide again with ld_x >= log|disc Q|, computed here from integers only:
//   D = Res(Q, Q')/L, an integer with |D| = |disc Q|; |Res| <= S^(2t-1) t^t, S = sum |Q_i| (Hadamard).
//   D mod p by Euclid over F_p for the first k primes p < 2^62 (each > 2^61, 61k >= B+8 bits), then
//   Garner mixed radix, the sign from the top digit, and a logarithm from the top three digits.
// leaf_ld_certified returns 0 (no bound) when D = 0, when k would exceed 64, or when the sign is unclear.
// Inputs: t, L, E_[1..t] as in enum_q; needs L >= 1, t*L < 2^61, |E_i| < 2^62.
typedef unsigned long long ld_u64;
typedef unsigned __int128 ld_u128;
static ld_u64 ld_pr_[64], ld_inv_[64][64];     // primes (descending from 2^62); ld_inv_[j][i] = p_j^-1 mod p_i
static long double ld_lsum_[65];              // ld_lsum_[j] = sum_{i<j} log p_i
static int ld_ready_ = 0;
long long leaf_cert_calls=0, leaf_cert_none=0, leaf_cert_overturned=0;

static inline ld_u64 ld_mul(ld_u64 a, ld_u64 b, ld_u64 p){ return (ld_u64)((ld_u128)a * b % p); }
static inline ld_u64 ld_sub(ld_u64 a, ld_u64 b, ld_u64 p){ return a >= b ? a - b : a + p - b; }
static ld_u64 ld_pow(ld_u64 a, ld_u64 e, ld_u64 p){
  ld_u64 r = 1; a %= p;
  while(e){ if(e & 1) r = ld_mul(r, a, p); a = ld_mul(a, a, p); e >>= 1; }
  return r;
}
// inverse of a mod p, 0 < a < p, p prime (extended Euclid; the coefficients stay below p < 2^62)
static ld_u64 ld_inverse(ld_u64 a, ld_u64 p){
  long long t0 = 0, t1 = 1; ld_u64 r0 = p, r1 = a;
  while(r1){
    ld_u64 q = r0 / r1, r2 = r0 - q * r1;
    long long t2 = t0 - (long long)q * t1;
    r0 = r1; r1 = r2; t0 = t1; t1 = t2;
  }
  return t0 < 0 ? (ld_u64)(t0 + (long long)p) : (ld_u64)t0;
}
// deterministic Miller-Rabin: bases 2..37 are exact below 3.3e24
static int ld_is_prime(ld_u64 n){
  static const ld_u64 bs[12] = {2,3,5,7,11,13,17,19,23,29,31,37};
  if(n < 2) return 0;
  for(int i=0;i<12;i++) if(n % bs[i] == 0) return n == bs[i];
  ld_u64 d = n - 1; int s = 0;
  while(!(d & 1)){ d >>= 1; s++; }
  for(int i=0;i<12;i++){
    ld_u64 x = ld_pow(bs[i], d, n);
    if(x == 1 || x == n - 1) continue;
    int comp = 1;
    for(int r=1;r<s;r++){ x = ld_mul(x, x, n); if(x == n - 1){ comp = 0; break; } }
    if(comp) return 0;
  }
  return 1;
}
static void leaf_disc_init(void){
  if(ld_ready_) return;
  ld_u64 n = (1ULL << 62) - 1; int np = 0;
  while(np < 64){ if(ld_is_prime(n)) ld_pr_[np++] = n; n -= 2; }
  ld_lsum_[0] = 0.0L;
  for(int i=0;i<64;i++) ld_lsum_[i+1] = ld_lsum_[i] + logl((long double)ld_pr_[i]);
  for(int i=1;i<64;i++) for(int j=0;j<i;j++){
    ld_inv_[j][i] = ld_inverse(ld_pr_[j] % ld_pr_[i], ld_pr_[i]);
    if(ld_mul(ld_pr_[j] % ld_pr_[i], ld_inv_[j][i], ld_pr_[i]) != 1){ fprintf(stderr,"enum_q: leaf_disc_init failed\n"); exit(3); }
  }
  ld_ready_ = 1;
}
static inline ld_u64 ld_red(__int128 v, ld_u64 p){
  __int128 r = v % (__int128)p; if(r < 0) r += (__int128)p; return (ld_u64)r;
}
// Res(Q, Q') mod p, Q = Q[0] x^tt + ... + Q[tt], by Euclid's algorithm over F_p:
// res(A,B) = (-1)^(mn) lc(B)^(m - deg R) res(B,R), A = qB + R; R = 0 with n > 0 gives 0; n = 0 gives B^m.
static ld_u64 ld_res_mod(const __int128 *Q, int tt, ld_u64 p){
  if(tt < 1) return 0;                     // callers pass tt >= 1; keeps B[0] defined for the compiler
  ld_u64 A[64], B[64], R[64];
  int m = tt, n = tt - 1;
  for(int i=0;i<=m;i++) A[i] = ld_red(Q[i], p);
  for(int i=0;i<=n;i++) B[i] = ld_red((__int128)(tt - i) * Q[i], p);
  ld_u64 res = 1;
  for(;;){
    if(n == 0){ res = ld_mul(res, ld_pow(B[0], (ld_u64)m, p), p); break; }
    ld_u64 ib = ld_inverse(B[0], p);
    for(int i=0;i<=m;i++) R[i] = A[i];
    for(int i=0;i+n<=m;i++){
      ld_u64 f = ld_mul(R[i], ib, p);
      if(f) for(int j=0;j<=n;j++) R[i+j] = ld_sub(R[i+j], ld_mul(f, B[j], p), p);
    }
    int s = m - n + 1;                       // the remainder is R[s..m]
    while(s <= m && R[s] == 0) s++;
    if(s > m){ res = 0; break; }
    int r = m - s;                           // its degree
    res = ld_mul(res, ld_pow(B[0], (ld_u64)(m - r), p), p);
    if((m & n & 1) && res) res = p - res;
    for(int i=0;i<=n;i++) A[i] = B[i];
    for(int i=0;i<=r;i++) B[i] = R[s+i];
    m = n; n = r;
  }
  return res;
}
// returns 1 and *out >= log|disc Q| (and <= it + 2e-12), or 0 for "no bound"
static int leaf_ld_certified(double *out){
  if(!ld_ready_) leaf_disc_init();
  if(t < 1 || t > 62) return 0;
  if(LDBL_MANT_DIG < 64) return 0;           // the 1e-12 pad is derived for a 64-bit mantissa; otherwise no bound
  __int128 Q[64];
  Q[0] = L;
  for(int i=1;i<=t;i++) Q[i] = (i & 1) ? -(__int128)E_[i] : (__int128)E_[i];
  long double S = 0.0L;
  for(int i=0;i<=t;i++) S += fabsl(i128_ld(Q[i]));
  long double B = (2.0L*t - 1.0L) * log2l(S) + (long double)t * log2l((long double)t);
  int k = 1;
  while(k <= 64 && 61.0L * k < B + 8.0L) k++;
  if(k > 64) return 0;
  ld_u64 v[64]; int allzero = 1;
  ld_u64 res[64];
  for(int i=0;i<k;i++){
    ld_u64 p = ld_pr_[i];
    ld_u64 r = ld_res_mod(Q, t, p);
    r = ld_mul(r, ld_inverse((ld_u64)L % p, p), p);
    res[i] = r;
    if(r) allzero = 0;
  }
  if(allzero) return 0;                      // D = 0
  for(int i=0;i<k;i++){                      // Garner mixed radix
    ld_u64 p = ld_pr_[i], u = res[i];
    for(int j=0;j<i;j++) u = ld_mul(ld_sub(u, v[j] % p, p), ld_inv_[j][i], p);
    v[i] = u;
  }
  ld_u64 ptop = ld_pr_[k-1], top = v[k-1];
  int neg = (2 * top >= ptop);
  if(4 * top >= ptop && 4 * top < 3 * ptop - 4) return 0;   // top digit in [p/4, 3p/4 - 1): cannot occur
  if(neg) for(int i=0;i<k;i++) v[i] = ld_pr_[i] - 1 - v[i];  // digits of |D| - 1
  int j = k - 1;
  while(j >= 0 && v[j] == 0) j--;
  long double lg;
  if(j <= 1){
    ld_u128 val = 0;
    if(j >= 0) val = v[0];
    if(j >= 1) val += (ld_u128)v[1] * ld_pr_[0];
    if(neg) val += 1;
    lg = logl((long double)val);
  } else {
    long double a = (long double)v[j-2] + 1.0L;
    long double b = ((long double)v[j-1] + a / (long double)ld_pr_[j-2]) / (long double)ld_pr_[j-1];
    lg = ld_lsum_[j] + logl((long double)v[j] + b);
  }
  *out = (double)(lg + 1e-12L);
  return 1;
}
// one certified bound per leaf: *st = 0 not asked yet, 1 bound in *ldx, -1 no bound
static inline int leaf_cert_get(int *st, double *ldx){
  if(*st == 0){
    leaf_cert_calls++;
    if(leaf_ld_certified(ldx)) *st = 1; else { *st = -1; leaf_cert_none++; }
  }
  return *st > 0;
}

// ---- v0.4 leaf-level factored AM-GM (cyclotomic factors of Q split off exactly) ----------
// If h_m | Q (h_m = y-polynomial of Phi_m, m >= 3), the phi(m) roots w of Phi_m carry their
// own AM-GM term  phi(m) * ( prod_w |D'(w)| )^{-1/phi(m)}  (|Res(P, Phi_m)| >= 1), with
//   |D'(w)| = (4-y_w)^{(1+is_A)/2} y_w^{(1+delta)/2} |Q'(y_w)|,
// and the remaining N_r = 2t - sum phi(m) pair roots share one AM-GM block with
//   prod_rem |D'| = P_rest / prod_fixed |D'| .
// This is the stage2.amgm_filter bound for a coarser factorisation, hence never larger than
// the exact factored bound: every Q rejected here is rejected by stage2 as well.
// Divisibility is decided exactly (__int128 remainders); Q'(y_w) is evaluated from the exact
// remainder Q' mod h_m (degree < 3) in long double.
int lf_on=1, lf_n=0, lf_m_[16], lf_deg_[16];
long long lf_h_[16][8];
long double lf_yw_[16][4];
long long lf_rejects=0;

static void lf_rem(const __int128 *q, int dq, const long long *h, int dh, __int128 *r){
  __int128 w[64];
  for(int i=0;i<=dq;i++) w[i]=q[i];
  for(int i=0;i+dh<=dq;i++){
    __int128 f=w[i];
    if(f!=0) for(int j=0;j<=dh;j++) w[i+j] -= f*(__int128)h[j];
  }
  // remainder = last dh coefficients (degree dh-1 .. 0); if dq < dh the polynomial itself
  for(int j=0;j<dh;j++){ int idx = dq - dh + 1 + j; r[j] = (idx>=0) ? w[idx] : 0; }
}

// ld_Q = log disc(Q) (a double-precision value for the filter call, the certified upper bound with
// certified=1, which adds the 1e-10 of the decision test); returns 1 if the factored bound exceeds F0.
static int lf_reject(double ld_Q, long long E, __int128 ew, int certified, int alive_mask){
  __int128 qc[64], qd[64], r[8];
  qc[0]=L; for(int i=1;i<=t;i++) qc[i] = (i&1) ? -(__int128)E_[i] : (__int128)E_[i];
  for(int i=0;i<t;i++) qd[i] = (__int128)(t-i)*qc[i];
  double term[2][2]={{0,0},{0,0}}, lfix[2][2]={{0,0},{0,0}}; int efix=0;
  for(int f=0;f<lf_n;f++){
    int dh=lf_deg_[f];
    if(dh>t) continue;
    lf_rem(qc,t,lf_h_[f],dh,r);
    int z=1; for(int j=0;j<dh;j++) if(r[j]!=0){ z=0; break; }
    if(!z) continue;
    lf_rem(qd,t-1,lf_h_[f],dh,r);
    long double lq=0.0L, ly=0.0L, l4=0.0L;
    for(int j=0;j<dh;j++){
      long double yv=lf_yw_[f][j], pv=0.0L;
      for(int i=0;i<dh;i++) pv = pv*yv + (long double)r[i];
      pv = fabsl(pv);
      if(pv < 1e-9L) return 0;                 // repeated root: leave to the exact filter
      lq += logl(pv); ly += logl(yv); l4 += logl(4.0L-yv);
    }
    int e = 2*dh;
    for(int ia=0;ia<2;ia++) for(int dl=0;dl<2;dl++){
      double lPi = (double)((1+ia)*l4 + (1+dl)*ly + 2.0L*lq);
      term[ia][dl] += e*exp(-lPi/e); lfix[ia][dl] += lPi;
    }
    efix += e;
  }
  if(efix==0) return 0;
  double lbs[2]; int nm=0, mia[2], mdl[2];
  if(mode==MODE_A0){ mia[0]=1; mdl[0]=0; nm=1; }
  else if(mode==MODE_A1){ mia[0]=1; mdl[0]=1; nm=1; }
  else if(mode==MODE_B0){ mia[0]=0; mdl[0]=0; nm=1; }
  else if(mode==MODE_B1){ mia[0]=0; mdl[0]=1; nm=1; }
  else if(mode==MODE_A1B0 && a1b0_alive_on){
    if(alive_mask & ALIVE_A1){ mia[nm]=1; mdl[nm]=1; nm++; }
    if(alive_mask & ALIVE_B0){ mia[nm]=0; mdl[nm]=0; nm++; }
    if(nm==0) return 1;
  }
  else { mia[0]=1; mdl[0]=1; mia[1]=0; mdl[1]=0; nm=2; }
  for(int q=0;q<nm;q++){
    int ia=mia[q], dl=mdl[q];
    int d = 2*t + dl + (ia ? 3 : 2);
    int a_exp = dl ? 2 : 1, b_exp = 1 + ia, c_exp = (2*t - 2) + dl + ia;
    double logP = 2.0*ld_Q + a_exp*log((double)E) + b_exp*log((double)ew) - c_exp*logL;
    double extra = 0.0;
    if(dl) extra += ia ? (0.5/(double)E) : ((((E & 1) == 0) ? 2.0 : 1.0)/(double)E);
    if(ia) extra += dl ? (0.5/(double)ew) : (1.0/(double)ew);
    int Nr = 2*t - efix;
    double lb = term[ia][dl] + extra;
    if(Nr > 0) lb += Nr*exp((-(double)d*logL - (logP - lfix[ia][dl]))/Nr);
    lbs[q] = lb;
  }
  double lb = (nm==2) ? fmin(lbs[0], lbs[1]) : lbs[0];
  return (lb > cur_F0*(1.0 + 1e-7) + (certified ? 1e-10 : 0.0));
}

// ---- ENUM_Q_LASTLOOK_EXACT (old name ENUM_Q_LF_EXACT; default ON at ENUM_Q_VERSION = 8): exact re-decision of the leaf factored rejection ----
// Unset, empty or "1" means on; any other value (for example "0") rolls back to the floating-point rejection alone.
// docs/reviews/last-look_A15_lf_exact_design.md. ASTRA approved the real-arithmetic bound behind lf_reject but not
// its floating-point decision (docs/reviews/A15_17_astra_review.md, "15 - Approve with conditions"): the
// h_m table is rounded from cosines, Q'(y_w) is evaluated in long double, and exp/log are not enclosed.
// With the switch on, a rejection by lf_reject is only a proposal. The leaf is rejected when
// lf_exact_confirm proves, in integers alone, for every case (a, delta) still alive:
//     sum_m tau_m / 2^s  +  b_end  +  tau_pool / 2^s   >   F0,                           s = LFX_S,
// where  tau_m^e_m * P_m <= (e_m 2^s)^e_m             (so tau_m / 2^s <= e_m P_m^(-1/e_m)),
//        tau_pool^R * Den <= (R 2^s)^R * prod_m P_m   (so tau_pool / 2^s <= R (prod P_m / Den)^(1/R)),
//        P_m = Res(h_m, Q' mod h_m)^2 |h_m(0)|^(1+delta) |h_m(4)|^(1+a)       (the block's derivative product),
//        Den = L^4 disc(Q)^2 |Q(0)|^(1+delta) Q(4)^(1+a)   (= L^d times the pair product),  R = 2t - sum e_m,
//        b_end and F0 = (2L(2t + delta - k - a) - 2E_1 - L^2) / L^2 exact rationals.
// The h_m are the eleven fixed integer polynomials below, disc(Q) is the exact integer (CRT over A.12's
// modular resultant, with an integer-only bound), and every tau is the exact integer floor, found by
// search on integer power tests. Floating point only says where that search starts. Everything else keeps
// the leaf (fail open): a tie within the 2^-s grid, a zero discriminant or block resultant, an overflow.
// "Refused" means the exact bound was proven NOT to exceed F0, so the floating-point proposal was wrong.
int lf_exact_on=1;
long long lfx_proposed=0, lfx_confirmed=0, lfx_refused=0, lfx_undecided=0;
long long lfx_guard=0;             // part of lfx_undecided: nothing could be decided (overflow, zero, range)
long long lfx_div=0;               // part of lfx_proposed, fixed-factor mode: "Q_rem is not coprime to F"
#define LFX_W 256                  // limbs per number: 16384 bits
#define LFX_S 48                   // the terms are bounded below on the grid 2^-48
#define LFX_CAP (1ULL<<62)         // a floor above this is reported as this (still a lower bound)
typedef struct { int n; ld_u64 d[LFX_W]; } lfx_big;   // sum d[i] 2^(64 i); d[n-1] != 0; n = 0 is zero
static int lfx_ovf_ = 0;           // sticky: a number did not fit, or a subtraction went below zero
static const int LFX_NH = 11;
static const int LFX_M_[11]   = {3,4,5,6,7,8,9,10,12,14,18};
static const int LFX_DEG_[11] = {1,1,2,1,3,2,3,2,2,3,3};
// h_m(y), highest coefficient first, monic: z^deg h_m(z + 1/z + 2) = Phi_m(z)
static const long long LFX_H_[11][4] = {
  {1,-1,0,0}, {1,-2,0,0}, {1,-3,1,0}, {1,-3,0,0}, {1,-5,6,-1}, {1,-4,2,0},
  {1,-6,9,-1}, {1,-5,5,0}, {1,-4,1,0}, {1,-7,14,-7}, {1,-6,9,-3} };

static inline ld_u128 lfx_abs128(__int128 v){ return v<0 ? -(ld_u128)v : (ld_u128)v; }
static void lfx_set(lfx_big *a, ld_u128 v){
  a->n = 0;
  if(v){ a->d[0] = (ld_u64)v; a->n = 1; if(v>>64){ a->d[1] = (ld_u64)(v>>64); a->n = 2; } }
}
static int lfx_cmp(const lfx_big *a, const lfx_big *b){
  if(a->n != b->n) return a->n < b->n ? -1 : 1;
  for(int i=a->n-1;i>=0;i--) if(a->d[i] != b->d[i]) return a->d[i] < b->d[i] ? -1 : 1;
  return 0;
}
static void lfx_mul64(lfx_big *a, ld_u64 m){
  ld_u64 carry = 0;
  for(int i=0;i<a->n;i++){ ld_u128 p = (ld_u128)a->d[i]*m + carry; a->d[i] = (ld_u64)p; carry = (ld_u64)(p>>64); }
  if(carry){ if(a->n >= LFX_W){ lfx_ovf_ = 1; return; } a->d[a->n++] = carry; }
  while(a->n > 0 && a->d[a->n-1] == 0) a->n--;
}
// r = a*b; r must not be a or b
static void lfx_mul(lfx_big *r, const lfx_big *a, const lfx_big *b){
  r->n = 0;
  if(a->n == 0 || b->n == 0) return;
  if(a->n + b->n > LFX_W){ lfx_ovf_ = 1; return; }
  int n = a->n + b->n;
  for(int i=0;i<n;i++) r->d[i] = 0;
  for(int i=0;i<a->n;i++){
    ld_u64 carry = 0, x = a->d[i];
    for(int j=0;j<b->n;j++){
      ld_u128 p = (ld_u128)x*b->d[j] + r->d[i+j] + carry;      // <= 2^128 - 1
      r->d[i+j] = (ld_u64)p; carry = (ld_u64)(p>>64);
    }
    r->d[i+b->n] = carry;
  }
  while(n > 0 && r->d[n-1] == 0) n--;
  r->n = n;
}
static void lfx_mul128(lfx_big *a, ld_u128 m){ lfx_big x, y = *a; lfx_set(&x, m); lfx_mul(a, &y, &x); }
static void lfx_add(lfx_big *a, const lfx_big *b){
  int n = a->n > b->n ? a->n : b->n; ld_u64 carry = 0;
  for(int i=0;i<n;i++){
    ld_u128 s = (ld_u128)(i<a->n ? a->d[i] : 0) + (i<b->n ? b->d[i] : 0) + carry;
    a->d[i] = (ld_u64)s; carry = (ld_u64)(s>>64);
  }
  if(carry){ if(n >= LFX_W){ lfx_ovf_ = 1; a->n = n; return; } a->d[n++] = carry; }
  a->n = n;
}
// a -= b; needs a >= b (otherwise the sticky flag is set)
static void lfx_sub(lfx_big *a, const lfx_big *b){
  ld_u64 borrow = 0;
  if(b->n > a->n){ lfx_ovf_ = 1; return; }
  for(int i=0;i<a->n;i++){
    ld_u128 s = (ld_u128)a->d[i] - (i<b->n ? b->d[i] : 0) - borrow;
    a->d[i] = (ld_u64)s; borrow = (s>>64) ? 1 : 0;
  }
  if(borrow) lfx_ovf_ = 1;
  while(a->n > 0 && a->d[a->n-1] == 0) a->n--;
}
// log2 of a > 0 from its top two limbs: a speed hint only, never part of a decision
static long double lfx_log2(const lfx_big *a){
  if(a->n == 0) return 0.0L;
  long double v = (long double)a->d[a->n-1];
  if(a->n >= 2) v = v*0x1p64L + (long double)a->d[a->n-2];
  return log2l(v) + 64.0L*(a->n >= 2 ? a->n-2 : 0);
}
// tau^e * den <= rhs ?  (e <= 60, den >= 1)
static int lfx_pred(ld_u64 tau, int e, const lfx_big *den, const lfx_big *rhs){
  lfx_big p, q;
  lfx_set(&p, 1);
  for(int i=0;i<e;i++) lfx_mul64(&p, tau);                 // below 2^(63*60): always fits
  if(p.n == 0) return 1;                                   // tau = 0
  if(p.n + den->n - 2 >= rhs->n) return 0;                 // tau^e*den >= 2^(64(p.n+den.n-2)) >= 2^(64 rhs.n) > rhs
  lfx_mul(&q, &p, den);
  return lfx_cmp(&q, rhs) <= 0;
}
// The largest tau in [0, LFX_CAP] with tau^e * den <= rhs. The test is true at 0 and falls only once as tau
// grows, so the answer does not depend on seed: seed (any value, NaN included) only sets where the search starts.
static ld_u64 lfx_floor_root(int e, const lfx_big *den, const lfx_big *rhs, long double seed){
  ld_u64 g = 0, lo, hi, step = 1;
  if(seed >= 1.0L) g = (seed < 0x1p62L) ? (ld_u64)seed : LFX_CAP;
  if(lfx_pred(g, e, den, rhs)){                            // walk up: true at lo
    lo = g;
    for(;;){
      if(lo >= LFX_CAP) return LFX_CAP;
      ld_u64 c = (LFX_CAP - lo < step) ? LFX_CAP : lo + step;
      if(!lfx_pred(c, e, den, rhs)){ hi = c; break; }
      lo = c; step <<= 1;
    }
  } else {                                                 // walk down: false at hi, true at 0
    hi = g;
    for(;;){
      ld_u64 c = (hi > step) ? hi - step : 0;
      if(c == 0 || lfx_pred(c, e, den, rhs)){ lo = c; break; }
      hi = c; step <<= 1;
    }
  }
  while(hi - lo > 1){                                      // true at lo, false at hi
    ld_u64 mid = lo + (hi - lo)/2;
    if(lfx_pred(mid, e, den, rhs)) lo = mid; else hi = mid;
  }
  return lo;
}
// Remainder of q (degree dq, highest first) by the monic h (degree dh), as lf_rem, every step checked.
// Returns 0 on overflow.
static int lfx_rem(const __int128 *q, int dq, const long long *h, int dh, __int128 *r){
  __int128 w[64], x;
  for(int i=0;i<=dq;i++) w[i] = q[i];
  for(int i=0;i+dh<=dq;i++){
    __int128 f = w[i];
    if(f != 0) for(int j=0;j<=dh;j++){
      if(__builtin_mul_overflow(f, (__int128)h[j], &x)) return 0;
      if(__builtin_sub_overflow(w[i+j], x, &w[i+j])) return 0;
    }
  }
  for(int j=0;j<dh;j++){ int idx = dq - dh + 1 + j; r[j] = (idx>=0) ? w[idx] : 0; }
  return 1;
}
// N = |Res(h, r)| = |prod over h(y)=0 of r(y)| for the monic h of degree dh in 1..3 and r of degree < dh
// (dh coefficients, highest first): the determinant of "multiply by r" on Z[y]/(h) in the basis 1, y, y^2.
// Row j holds r*y^j mod h. Returns 0 on overflow of a matrix entry.
static int lfx_block_norm(const long long *h, int dh, const __int128 *r, lfx_big *N){
  static const signed char perm[3][6][4] = {
    {{0,0,0,1}},
    {{0,1,0,1},{1,0,0,-1}},
    {{0,1,2,1},{1,2,0,1},{2,0,1,1},{0,2,1,-1},{1,0,2,-1},{2,1,0,-1}} };
  static const int nperm[3] = {1,2,6};
  __int128 M[3][3];
  for(int i=0;i<dh;i++) M[0][i] = r[dh-1-i];               // lowest coefficient first
  for(int j=1;j<dh;j++){                                   // times y: y^dh = -(h_0 + h_1 y + ...), h_i = h[dh-i]
    __int128 top = M[j-1][dh-1], x;
    for(int i=0;i<dh;i++){
      if(__builtin_mul_overflow(top, (__int128)h[dh-i], &x)) return 0;
      if(__builtin_sub_overflow(i ? M[j-1][i-1] : (__int128)0, x, &M[j][i])) return 0;
    }
  }
  lfx_big pos, neg, a;
  lfx_set(&pos, 0); lfx_set(&neg, 0);
  for(int q=0;q<nperm[dh-1];q++){
    int sg = perm[dh-1][q][3];
    lfx_set(&a, 1);
    for(int j=0;j<dh;j++){
      __int128 v = M[j][perm[dh-1][q][j]];
      if(v < 0) sg = -sg;
      lfx_mul128(&a, lfx_abs128(v));
    }
    lfx_add(sg > 0 ? &pos : &neg, &a);
  }
  if(lfx_cmp(&pos, &neg) >= 0){ *N = pos; lfx_sub(N, &neg); } else { *N = neg; lfx_sub(N, &pos); }
  return 1;
}
// |disc Q| = |Res(Q, Q')| / L as an exact integer, Q = Q[0] y^t + ... + Q[t], Q[0] = L, with t = tt here
// (the leaf's own degree, or the degree of h_S Q_rem in fixed-factor mode). Returns 0 for "no value" (out
// of range, or the discriminant is 0).
//   |D| <= t^t S^(2t-1) < 2^B, S = sum |Q_i|, B = t*bits(t) + (2t-1)*bits(S)   (Hadamard; integers only).
//   D mod p for the first k primes of ld_pr_ (each checked to be above 2^61) with 61k >= B+1, by A.12's
//   ld_res_mod; then V in [0, M), M = prod p > 2^(B+1) > 2|D|, V = D mod M, so |D| = V or M - V,
//   whichever is below M/2.
static int lfx_disc(const __int128 *Q, int tt, lfx_big *D){
  if(!ld_ready_) leaf_disc_init();
  if(tt < 1 || tt > 62 || L < 1) return 0;
  ld_u128 S = 0;
  for(int i=0;i<=tt;i++){ ld_u128 a = lfx_abs128(Q[i]); if(S + a < S) return 0; S += a; }
  int bS = 0, bt = 0;
  for(ld_u128 x=S; x; x>>=1) bS++;
  for(int x=tt; x; x>>=1) bt++;
  long B = (long)tt*bt + (long)(2*tt-1)*bS;
  long k = (B + 1 + 60) / 61;
  if(k < 1) k = 1;
  if(k > 64) return 0;
  ld_u64 res[64], v[64]; int allzero = 1;
  for(int i=0;i<k;i++){
    ld_u64 p = ld_pr_[i];
    if(p <= (1ULL<<61)) return 0;
    ld_u64 r = ld_res_mod(Q, tt, p);
    r = ld_mul(r, ld_inverse((ld_u64)L % p, p), p);
    res[i] = r;
    if(r) allzero = 0;
  }
  if(allzero) return 0;                                    // D = 0
  for(int i=0;i<k;i++){                                    // Garner mixed radix: V = v_0 + v_1 p_0 + v_2 p_0 p_1 + ...
    ld_u64 p = ld_pr_[i], u = res[i];
    for(int j=0;j<i;j++) u = ld_mul(ld_sub(u, v[j] % p, p), ld_inv_[j][i], p);
    v[i] = u;
  }
  lfx_big V, M, x;
  lfx_set(&V, v[k-1]); lfx_set(&M, 1);
  for(int i=(int)k-2;i>=0;i--){ lfx_mul64(&V, ld_pr_[i]); lfx_set(&x, v[i]); lfx_add(&V, &x); }
  for(int i=0;i<k;i++) lfx_mul64(&M, ld_pr_[i]);
  x = V; lfx_add(&x, &V);                                  // 2V
  if(lfx_cmp(&x, &M) > 0){ *D = M; lfx_sub(D, &V); } else *D = V;
  return D->n > 0;
}
// The decision for the polynomial Q = qc[0] y^tt + ... + qc[tt], qc[0] = L, and the nm cases (mia[q], mdl[q]):
// the leaf itself, or h_S Q_rem in fixed-factor mode. x = |Q(0)|, w = Q(4) and E_1 = -qc[1] come from qc.
// 1: every case is proven to have its bound above F0 (reject the leaf). 0: some case is proven to have its
// bound at or below F0 (the proposal was wrong). -1: a tie on the 2^-s grid. -2: nothing decided.
static int lfx_decide_q(const __int128 *qc, int tt, int nm, const int *mia, const int *mdl){
  __int128 qd[64], r[8], ew = 0, E, e1;
  lfx_ovf_ = 0;
  if(tt < 1 || tt > 30 || L < 1 || qc[0] != (__int128)L || nm < 1) return -2;
  for(int i=0;i<tt;i++) if(__builtin_mul_overflow((__int128)(tt-i), qc[i], &qd[i])) return -2;
  for(int i=0;i<=tt;i++){                                  // w = Q(4)
    if(__builtin_mul_overflow(ew, (__int128)4, &ew)) return -2;
    if(__builtin_add_overflow(ew, qc[i], &ew)) return -2;
  }
  if(lfx_abs128(qc[tt]) >> 126) return -2;
  E = qc[tt] < 0 ? -qc[tt] : qc[tt];                       // x = |Q(0)|
  if(E < 1 || ew < 1) return -2;
  if(__builtin_sub_overflow((__int128)0, qc[1], &e1)) return -2;
  static lfx_big N2[11], D, D2, P, num, den, rhs, lhs, tmp;   // static: about 40 kB kept off the stack
  int nb = 0, be[11], efix = 0; ld_u64 h0[11], h4[11];
  for(int f=0;f<LFX_NH;f++){
    int dh = LFX_DEG_[f]; const long long *h = LFX_H_[f];
    if(dh > tt) continue;
    if(!lfx_rem(qc, tt, h, dh, r)) return -2;
    int z = 1; for(int j=0;j<dh;j++) if(r[j] != 0){ z = 0; break; }
    if(!z) continue;                                       // h_m does not divide Q
    if(!lfx_rem(qd, tt-1, h, dh, r)) return -2;
    if(!lfx_block_norm(h, dh, r, &tmp)) return -2;
    if(tmp.n == 0) return -2;                              // Q' vanishes at a root of h_m: a repeated root
    lfx_mul(&N2[nb], &tmp, &tmp);
    long long v0 = h[dh], v4 = 0;
    for(int j=0;j<=dh;j++) v4 = 4*v4 + h[j];
    h0[nb] = (ld_u64)(v0 < 0 ? -v0 : v0); h4[nb] = (ld_u64)(v4 < 0 ? -v4 : v4);
    if(h0[nb] == 0 || h4[nb] == 0) return -2;
    be[nb] = 2*dh; efix += 2*dh; nb++;
  }
  int R = 2*tt - efix;
  if(R < 0) return -2;
  if(R > 0){
    if(!lfx_disc(qc, tt, &D)) return -2;
    lfx_mul(&D2, &D, &D);
  }
  int all_confirmed = 1, refused = 0;
  for(int q=0;q<nm;q++){
    int ia = mia[q], dl = mdl[q];
    __int128 f0n = (__int128)2*L*(2*tt + dl - trace_k - ia) - (__int128)L*L, e1x2;
    if(__builtin_mul_overflow(e1, (__int128)2, &e1x2) || __builtin_sub_overflow(f0n, e1x2, &f0n)) return -2;
    if(f0n <= 0) return -2;                                // the search skips such a slice
    ld_u128 T = 0; int nrad = 0, capped = 0;
    lfx_set(&num, 1);
    for(int b=0;b<nb;b++){
      P = N2[b];
      for(int i=0;i<1+dl;i++) lfx_mul64(&P, h0[b]);
      for(int i=0;i<1+ia;i++) lfx_mul64(&P, h4[b]);
      int e = be[b];
      lfx_set(&rhs, 1);
      for(int i=0;i<e;i++) lfx_mul64(&rhs, (ld_u64)e << LFX_S);
      T += lfx_floor_root(e, &P, &rhs, ldexpl((long double)e, LFX_S) * exp2l(-lfx_log2(&P)/e));
      nrad++;
      tmp = num; lfx_mul(&num, &tmp, &P);
    }
    if(R > 0){
      den = D2;
      for(int i=0;i<4;i++) lfx_mul64(&den, (ld_u64)L);
      for(int i=0;i<1+dl;i++) lfx_mul128(&den, (ld_u128)E);
      for(int i=0;i<1+ia;i++) lfx_mul128(&den, (ld_u128)ew);
      rhs = num;
      for(int i=0;i<R;i++) lfx_mul64(&rhs, (ld_u64)R << LFX_S);
      if(lfx_ovf_ || den.n == 0) return -2;
      ld_u64 tau = lfx_floor_root(R, &den, &rhs,
                                  ldexpl((long double)R, LFX_S) * exp2l((lfx_log2(&num) - lfx_log2(&den))/R));
      if(tau >= LFX_CAP) capped = 1;
      T += tau; nrad++;
    }
    // b_end = u / (2xw), x = E, w = ew:  A1: (w + x),  A0: 2x,  B0: 0,  B1: 2w, or 4w when x is even
    lfx_big u, A;
    if(ia && dl){ lfx_set(&u, (ld_u128)ew); lfx_set(&tmp, (ld_u128)E); lfx_add(&u, &tmp); }
    else if(ia) lfx_set(&u, (ld_u128)2*(ld_u128)E);
    else if(dl){ lfx_set(&u, (ld_u128)ew); lfx_mul64(&u, (E & 1) ? 2 : 4); }
    else lfx_set(&u, 0);
    lfx_set(&A, (ld_u128)ew); lfx_mul128(&A, (ld_u128)E); lfx_mul64(&A, 2);        // 2xw
    lfx_mul64(&u, 1ULL << LFX_S);
    lfx_set(&rhs, (ld_u128)f0n); lfx_mul64(&rhs, 1ULL << LFX_S);
    tmp = rhs; lfx_mul(&rhs, &tmp, &A);                    // F0n 2^s 2xw
    // lower: (T A + u 2^s) L^2 > F0n 2^s A   <=>   T/2^s + b_end > F0
    lfx_set(&tmp, T); lfx_mul(&lhs, &tmp, &A); lfx_add(&lhs, &u);
    lfx_mul64(&lhs, (ld_u64)L); lfx_mul64(&lhs, (ld_u64)L);
    if(lfx_ovf_) return -2;
    if(lfx_cmp(&lhs, &rhs) > 0) continue;                  // this case is excluded
    all_confirmed = 0;
    if(capped) continue;
    // upper: every term is below (tau + 1)/2^s, so the bound is below (T + nrad)/2^s + b_end
    lfx_set(&tmp, T + (ld_u128)nrad); lfx_mul(&lhs, &tmp, &A); lfx_add(&lhs, &u);
    lfx_mul64(&lhs, (ld_u64)L); lfx_mul64(&lhs, (ld_u64)L);
    if(lfx_ovf_) return -2;
    if(lfx_cmp(&lhs, &rhs) <= 0) refused = 1;
  }
  if(lfx_ovf_) return -2;
  if(all_confirmed) return 1;
  return refused ? 0 : -1;
}
// The leaf in E_[0..t] as Q, highest coefficient first. Returns 0 unless E = |Q(0)| and ew = Q(4) are the
// values of this very polynomial and the sizes are in range.
static int lfx_leaf_poly(long long E, __int128 ew, __int128 *qc){
  __int128 q4 = 0;
  if(t < 1 || t > 30 || L < 1 || E_[0] != (long long)L || E < 1 || E != E_[t] || ew < 1) return 0;
  qc[0] = L; for(int i=1;i<=t;i++) qc[i] = (i&1) ? -(__int128)E_[i] : (__int128)E_[i];
  for(int i=0;i<=t;i++){                                   // Q(4) from the coefficients must be the ew passed in
    if(__builtin_mul_overflow(q4, (__int128)4, &q4)) return 0;
    if(__builtin_add_overflow(q4, qc[i], &q4)) return 0;
  }
  return q4 == ew;
}
// The ordinary leaf: the cases to decide are those of lf_reject.
static int lfx_decide(long long E, __int128 ew, int alive_mask){
  __int128 qc[64];
  if(!lfx_leaf_poly(E, ew, qc)) return -2;
  int nm = 0, mia[2], mdl[2];
  if(mode==MODE_A0){ mia[0]=1; mdl[0]=0; nm=1; }
  else if(mode==MODE_A1){ mia[0]=1; mdl[0]=1; nm=1; }
  else if(mode==MODE_B0){ mia[0]=0; mdl[0]=0; nm=1; }
  else if(mode==MODE_B1){ mia[0]=0; mdl[0]=1; nm=1; }
  else if(mode==MODE_A1B0 && a1b0_alive_on){
    if(alive_mask & ALIVE_A1){ mia[nm]=1; mdl[nm]=1; nm++; }
    if(alive_mask & ALIVE_B0){ mia[nm]=0; mdl[nm]=0; nm++; }
  }
  else if(mode==MODE_A1B0){ mia[0]=1; mdl[0]=1; mia[1]=0; mdl[1]=0; nm=2; }
  if(nm == 0) return -2;
  return lfx_decide_q(qc, t, nm, mia, mdl);
}
// Fixed-factor mode (ENUM_Q_F / ENUM_Q_S, step 4s): the leaf is Q_rem and the polynomial is Q = h_S Q_rem.
// kind 0, "Q_rem is not coprime to F":  1 when some h_m, m in F, divides Q_rem exactly (Q then has a squared
//   factor, m in S, or belongs to the branch S + {m}); 0 when none does; -2 when none of the table members
//   does and an m of F is not in the table.
// kind 1, "the factored bound exceeds F0":  the decision of lfx_decide_q for Q = h_S Q_rem in the one case of
//   the mode. Its blocks are all table h_m that divide Q, the members of S among them, so its bound is a
//   valid one for Q, and in real arithmetic at least the one step 4s uses. -2 when an m of S is not in the table.
static int lfx_sm_find(int m){ for(int f=0;f<LFX_NH;f++) if(LFX_M_[f] == m) return f; return -1; }
static int lfx_sm_decide(int kind, long long E, __int128 ew){
  __int128 qc[64], pr[64], r[8], x;
  lfx_ovf_ = 0;
  if(!smode || !lfx_leaf_poly(E, ew, qc)) return -2;
  if(kind == 0){
    int unknown = 0;
    for(int i=0;i<sm_nF;i++){
      int f = lfx_sm_find(sm_F_[i]);
      if(f < 0){ unknown = 1; continue; }
      int dh = LFX_DEG_[f];
      if(dh > t) continue;
      if(!lfx_rem(qc, t, LFX_H_[f], dh, r)) return -2;
      int z = 1; for(int j=0;j<dh;j++) if(r[j] != 0){ z = 0; break; }
      if(z) return 1;
    }
    return unknown ? -2 : 0;
  }
  int tt = t;
  for(int i=0;i<sm_nF;i++) if(sm_FinS_[i]){                // Q = h_S Q_rem, as step 4s and cur_F0 count S
    int f = lfx_sm_find(sm_F_[i]);
    if(f < 0) return -2;
    int dh = LFX_DEG_[f];
    if(tt + dh > 30) return -2;
    for(int j=0;j<=tt+dh;j++) pr[j] = 0;
    for(int a=0;a<=tt;a++) for(int b=0;b<=dh;b++){
      if(__builtin_mul_overflow(qc[a], (__int128)LFX_H_[f][b], &x)) return -2;
      if(__builtin_add_overflow(pr[a+b], x, &pr[a+b])) return -2;
    }
    tt += dh;
    for(int j=0;j<=tt;j++) qc[j] = pr[j];
  }
  if(tt != sm_tfull) return -2;
  int ia = sm_isA, dl = sm_delta;
  return lfx_decide_q(qc, tt, 1, &ia, &dl);
}
static inline int lfx_count(int r){
  if(r == 1){ lfx_confirmed++; return 1; }
  if(r == 0) lfx_refused++;
  else { lfx_undecided++; if(r == -2) lfx_guard++; }
  return 0;
}
// A proposal from lf_reject. Returns 1 only when the rejection is proven; every other outcome keeps the leaf.
static int __attribute__((noinline)) lf_exact_confirm(long long E, __int128 ew, int alive_mask){
  lfx_proposed++;
  return lfx_count(lfx_decide(E, ew, alive_mask));
}
// A proposal from step 4s of fixed-factor mode (kind as in lfx_sm_decide), with the same rule.
static int __attribute__((noinline)) lf_exact_sm_confirm(int kind, long long E, __int128 ew){
  lfx_proposed++;
  if(kind == 0) lfx_div++;
  return lfx_count(lfx_sm_decide(kind, E, ew));
}
// 1 when lf_reject's table (rounded from cosines at start-up) is not the fixed integer table above
static int lfx_table_diff(void){
  if(lf_n != LFX_NH) return 1;
  for(int f=0;f<LFX_NH;f++){
    if(lf_m_[f] != LFX_M_[f] || lf_deg_[f] != LFX_DEG_[f]) return 1;
    for(int j=0;j<=LFX_DEG_[f];j++) if(lf_h_[f][j] != LFX_H_[f][j]) return 1;
  }
  return 0;
}

static inline void emit_solution(void){
  solutions++;
  for(int i=0;i<=t;i++){
    long long c = (i==0)? L : ((i%2)? -E_[i] : E_[i]);
    printf("%s%lld", i?" ":"", c);
  }
  printf("\n");
}

static double mono_now(void){
  struct timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return (double)ts.tv_sec + 1e-9*(double)ts.tv_nsec;
}

// One line, one write: elapsed seconds, nodes so far, nodes per second since the last line, and the search
// position: the level n being walked and the first (up to 6) coefficients E_1,E_2,... of the prefix there.
// The name `nodes=` is on purpose not `nodes_total=`, which callers read from the final line.
static __attribute__((noinline, cold)) void heartbeat(int n, long long E){
  double now = mono_now();
  if(now - hb_last < hb_sec) return;
  long long tot = 0;
  for(int k=1;k<=t;k++) tot += nodes[k];
  char b[320];
  int len = snprintf(b, sizeof b, "HEARTBEAT t=%d L=%d elapsed=%.1f nodes=%lld nps=%.0f level=%d E=",
                     t, L, now - hb_start, tot, (double)(tot - hb_last_nodes)/(now - hb_last), n);
  for(int i=1;i<=n && i<=6;i++)
    len += snprintf(b + len, sizeof b - (size_t)len, "%s%lld", i>1 ? "," : "", i<n ? E_[i] : E);
  b[len++] = '\n';
  fwrite(b, 1, (size_t)len, stderr);
  hb_last = now; hb_last_nodes = tot;
}

// ---- Knuth tree sampler (ENUM_Q_SAMPLE_PATHS; docs/SAMPLER.md) ----
// A path records the surviving-child count b_n at each level. The product
// b_1*...*b_d estimates the node count at depth d; analysis/sampler.py
// aggregates paths into estimates with ranges. Shadow cuts are evaluated
// count-only (mode 1) on surviving candidates and never prune the path,
// so the sampled tree is the trusted tree WITHOUT the shadowed cut.
enum { SH_CUBE=0, SH_ED=1, SH_N=2 };
static int samp_on=0, samp_paths=0, samp_shadow_mask=0, samp_done=0;
static unsigned long long samp_seed=1, samp_rng=1;
static long long samp_b[64];
static int samp_hit[SH_N];            // first would-prune depth, 0 = none
static int samp_root_hits=0;          // shadow hits at depth 1 (main E1 slice)
static long long samp_eval_ns[SH_N], samp_eval_calls[SH_N];
static int samp_leaf=0;
static unsigned long long samp_rand(void){ // splitmix64, deterministic per seed
  unsigned long long z = (samp_rng += 0x9E3779B97F4A7C15ULL);
  z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
  z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
  return z ^ (z >> 31);
}
static double samp_uniform(void){ return (samp_rand() >> 11) * (1.0/9007199254740992.0); }

void rec(int k,double *g,double *roots,int alive_mask){
  if(timed_out) return;
  // While still `resuming`, this node is on the cursor path: the interrupted run
  // already entered (and counted) it, so do not count it twice.
  if(!resuming){
    nodes[k]++; if(own_lvl[k]) nodes_own[k]++; if(cpp_on) cpp_node(k); if(cpa_on) cpa_node(k);
    if(a1b0_alive_on){
      if(alive_mask == ALIVE_BOTH) a1b0_nodes_both++;
      else if(alive_mask == ALIVE_A1) a1b0_nodes_a1++;
      else if(alive_mask == ALIVE_B0) a1b0_nodes_b0++;
    }
  }
  if(max_nodes && nodes[k]>max_nodes) return;
  if(k==t){
    if(roots[t-1]>=4.0-1e-10) return;
    if(par_B0 && (E_[t]&1)) return;
    if(a1b0_alive_on && alive_mask==ALIVE_B0 && ((E_[t]&1) || (EW_[t]&1))){ a1b0_par_b0_cuts++; return; }
    emit_solution();
    return;
  }
  int n=k+1;
  int node_mask = alive_mask;
  double node_q0_floor = cur_q0_floor, node_q4_floor = cur_q4_floor;
  int node_par_B0 = par_B0;
  if(a1b0_alive_on){
    double qf = (node_mask == ALIVE_B0) ? 2.0 : ((node_mask == ALIVE_A1) ? cur_qfA : fmin(cur_qfA, 2.0));
    node_q0_floor = qf; node_q4_floor = qf;
    node_par_B0 = (node_mask == ALIVE_B0);
  }
  double h[64]={0};
  for(int i=0;i<=k;i++) h[i]=(t-k)*g[i]/(k-i+1);
  double hv[64];
  double low=-1e100, high=1e100;
  if(n%2==0) low=fmax(low,0.0); else high=fmin(high,0.0);
  for(int i=1;i<=k;i++){
    double v=eval_poly(h,n,roots[i-1]);
    hv[i-1]=v;
    if((n-i)%2==0) low=fmax(low,-v); else high=fmin(high,-v);
  }
  // Newton + Maclaurin upper bounds on e_n (E_n = L e_n)
  if(n>=2 && E_[n-1]>0){
    double En1=(double)E_[n-1]/L/binom_[t][n-1];
    double En2=(n-2==0)?1.0:(double)E_[n-2]/L/binom_[t][n-2];
    double emax=binom_[t][n]*En1*En1/En2;
    emax=fmin(emax, binom_[t][n]*pow(En1,(double)n/(n-1)));
    if(n%2==0) high=fmin(high,emax); else low=fmax(low,-emax);
  }
  long long Emin=1;
  long long Emax;
  if(n%2==0){ // c=e_n in (low,high)
    Emax=(long long)ceil(high*L-1e-7)-1;
    Emin=fmax(Emin,(long long)floor(low*L+1e-7)+1);
  } else {    // c=-e_n in (low,high) => e_n in (-high,-low)
    Emax=(long long)ceil(-low*L-1e-7)-1;
    Emin=fmax(Emin,(long long)floor(-high*L+1e-7)+1);
  }
  if(n<=npre){ if(Emin<elo[n])Emin=elo[n]; if(ehi[n]&&Emax>ehi[n])Emax=ehi[n]; }
  if(n==t && Emin < (long long)node_q0_floor) Emin = (long long)node_q0_floor;
  // MUSE #1: if Phi_3 charged CK forced Q(1)=0 on this E_1 subtree, E_t is uniquely fixed!
  if(n==t && force_q1_zero && Emax >= Emin){
    if(__builtin_expect(a6c_on,0)){
      __int128 s = (__int128)L;
      int ok = 1;
      for(int j=1;j<t;j++){
        __int128 term = (j&1) ? -(__int128)E_[j] : (__int128)E_[j];
        if(__builtin_add_overflow(s, term, &s)){ ok = 0; break; }
      }
      if(ok){
        __int128 et_req128 = 0;
        int ovf = (t&1) ? 0 : __builtin_sub_overflow((__int128)0, s, &et_req128);
        if(t&1) et_req128 = s;
        if(!ovf && et_req128 >= -(__int128)__LONG_LONG_MAX__ - 1 && et_req128 <= (__int128)__LONG_LONG_MAX__){
          long long et_req = (long long)et_req128;
          if(et_req < Emin || et_req > Emax) return;
          Emin = Emax = et_req;
        }
      }
    } else {
      long long s = L;
      for(int j=1;j<t;j++) s += (j&1) ? -E_[j] : E_[j];
      long long et_req = (t&1) ? s : -s;
      if(et_req < Emin || et_req > Emax) return;
      Emin = Emax = et_req;
    }
  }

  double req0 = node_q0_floor / L - 1e-9;
  double req4 = node_q4_floor / L - 1e-9;
  double req_A1 = a1b0_alive_on ? (cur_qfA / L - 1e-9) : req0;
  double req_B0 = a1b0_alive_on ? (2.0 / L - 1e-9) : req0;

  // v0.4: exact moment base values for this node and necessary E-interval from the energy LP
  long long Emax_orig = Emax;
  if(__builtin_expect(a6c_on,0)) a6c_bump_gen(&a6c_prefix_gen[n]);
  int vb_use = 0; __int128 vb_azb = 0, vb_sb = 0; long double nd_cb = 0.0L, nd_sl = 0.0L;
  int ck_have_alt = 0; long long ck_elo[2] = {1, 1}, ck_ehi[2] = {0, 0};
  if(vb_on && mode!=MODE_RAW && n>=2 && Emax>=Emin){
    vb_use = vb_prepare(n, Emax, &vb_azb, &vb_sb);
    if(vb_use && __builtin_expect(a6c_on,0)){
      nd_cb = i128_ld(vb_sb) / ipowL_ld_[n];
      nd_sl = (long double)n / (long double)L;
      if(a1b0_alive_on){
        long long e_lo = Emin, e_hi = Emax;
        int prev_mask = node_mask;
        a6_cert_outcome_t eo = a6c_ck_c_interval_a1b0(n, vb_sb, Emin, Emax, &node_mask, ck_elo, ck_ehi, &e_lo, &e_hi);
        if(eo == A6_CERT_DEAD){ a6c_e5_cuts += (Emax - Emin + 1); ck_range_cut += (Emax - Emin + 1); return; }
        if(prev_mask == ALIVE_BOTH && node_mask != ALIVE_BOTH){
          if(!resuming){
            if(node_mask == ALIVE_B0) a1b0_drop_a1++;
            else if(node_mask == ALIVE_A1) a1b0_drop_b0++;
          }
          double qf = (node_mask == ALIVE_B0) ? 2.0 : cur_qfA;
          node_q0_floor = qf; node_q4_floor = qf;
          node_par_B0 = (node_mask == ALIVE_B0);
          req0 = qf / L - 1e-9; req4 = req0;
        }
        ck_have_alt = (node_mask == ALIVE_BOTH);
        if(eo == A6_CERT_ALIVE){
          long long cut = 0;
          if(e_lo > Emin){ cut += e_lo - Emin; Emin = e_lo; }
          if(e_hi < Emax){ cut += Emax - e_hi; Emax = e_hi; }
          if(Emax < Emin) cut -= (Emin - Emax - 1);
          if(cut > 0){ a6c_e5_cuts += cut; ck_range_cut += cut; }
          if(n==t && Emin < (long long)node_q0_floor) Emin = (long long)node_q0_floor;
        }
      } else {
        long long e_lo = Emin, e_hi = Emax;
        a6_cert_outcome_t eo = a6c_ck_c_interval(n, vb_sb, Emin, Emax, &e_lo, &e_hi);
        if(eo == A6_CERT_DEAD){ a6c_e5_cuts += (Emax - Emin + 1); ck_range_cut += (Emax - Emin + 1); return; }
        if(eo == A6_CERT_ALIVE){
          long long cut = 0;
          if(e_lo > Emin){ cut += e_lo - Emin; Emin = e_lo; }
          if(e_hi < Emax){ cut += Emax - e_hi; Emax = e_hi; }
          if(Emax < Emin) cut -= (Emin - Emax - 1);
          if(cut > 0){ a6c_e5_cuts += cut; ck_range_cut += cut; }
        }
      }
    } else if(vb_use){
      if(a1b0_alive_on){
        double alt_lo[2], alt_hi[2];
        int prev_mask = node_mask;
        if(!ck_c_interval_a1b0(n, &node_mask, alt_lo, alt_hi)){ ck_range_cut += (Emax - Emin + 1); return; }
        nd_cb = i128_ld(vb_sb) / ipowL_ld_[n];
        nd_sl = (long double)n / (long double)L;
        double cb = (double)nd_cb;
        double sl = (double)n / L;
        long long e_lo = Emax + 1, e_hi = Emin - 1;
        for(int a=0; a<2; a++){
          if(!(node_mask & (1 << a))) continue;
          double ea, eb;
          if(n&1){ ea = (alt_lo[a] - cb)/sl; eb = (alt_hi[a] - cb)/sl; }
          else   { ea = (cb - alt_hi[a])/sl; eb = (cb - alt_lo[a])/sl; }
          double tol = 1e-6 * (1.0 + fabs(ea) + fabs(eb));
          long long lo_a = (long long)ceil(ea - tol), hi_a = (long long)floor(eb + tol);
          if(lo_a > Emax || hi_a < Emin || lo_a > hi_a){ node_mask &= ~(1 << a); continue; }
          ck_elo[a] = lo_a; ck_ehi[a] = hi_a;
          if(lo_a < e_lo) e_lo = lo_a;
          if(hi_a > e_hi) e_hi = hi_a;
        }
        if(node_mask == 0){ ck_range_cut += (Emax - Emin + 1); return; }
        if(prev_mask == ALIVE_BOTH && node_mask != ALIVE_BOTH){
          if(!resuming){
            if(node_mask == ALIVE_B0) a1b0_drop_a1++;
            else if(node_mask == ALIVE_A1) a1b0_drop_b0++;
          }
          double qf = (node_mask == ALIVE_B0) ? 2.0 : cur_qfA;
          node_q0_floor = qf; node_q4_floor = qf;
          node_par_B0 = (node_mask == ALIVE_B0);
          req0 = qf / L - 1e-9; req4 = req0;
        }
        ck_have_alt = (node_mask == ALIVE_BOTH);
        long long cut = 0;
        if(e_lo > Emin){ cut += e_lo - Emin; Emin = e_lo; }
        if(e_hi < Emax){ cut += Emax - e_hi; Emax = e_hi; }
        if(Emax < Emin) cut -= (Emin - Emax - 1);
        if(cut > 0) ck_range_cut += cut;
        if(n==t && Emin < (long long)node_q0_floor) Emin = (long long)node_q0_floor;
      } else {
        double clo, chi;
        if(!ck_c_interval(n, &clo, &chi)){ ck_range_cut += (Emax - Emin + 1); return; }
        // c_n(E) = cb - sgn (n/L) E,  sgn = (-1)^n
        nd_cb = i128_ld(vb_sb) / ipowL_ld_[n];
        nd_sl = (long double)n / (long double)L;
        double cb = (double)nd_cb;
        double sl = (double)n / L;
        double ea, eb;
        if(n&1){ ea = (clo - cb)/sl; eb = (chi - cb)/sl; }   // c = cb + sl E
        else   { ea = (cb - chi)/sl; eb = (cb - clo)/sl; }   // c = cb - sl E
        double tol = 1e-6 * (1.0 + fabs(ea) + fabs(eb));
        long long e_lo = (long long)ceil(ea - tol), e_hi = (long long)floor(eb + tol);
        long long cut = 0;
        if(e_lo > Emin){ cut += e_lo - Emin; Emin = e_lo; }
        if(e_hi < Emax){ cut += Emax - e_hi; Emax = e_hi; }
        if(Emax < Emin) cut -= (Emin - Emax - 1);
        if(cut > 0) ck_range_cut += cut;
      }
    }
  }
  // v0.6.2 (#2): lift O(n) EW_n / AU_n / ph2 / ph4 base sums out of E-loop and tighten [Emin, Emax]
  __int128 ew_base = 0, au_base = 0;
  int ew_base_ok = 0;
  double En1_nd = 0.0, Ewn1_nd = 0.0, Ewn2_nd = 1.0, ph2_base = 0.0, ph4_base = 0.0;
  double inv_L_binom = 0.0, inv_En1 = 0.0, inv_Ewn1 = 0.0, ewn_cap = 0.0;
  if(n >= 2 && Emax >= Emin){
    inv_L_binom = 1.0 / ((double)L * binom_[t][n]);
    En1_nd = (double)E_[n-1] / L / binom_[t][n-1];
    Ewn1_nd = (double)EW_[n-1] / L / binom_[t][n-1];
    Ewn2_nd = (n==2) ? 1.0 : ((double)EW_[n-2] / L / binom_[t][n-2]);
    inv_En1 = 1.0 / En1_nd;
    inv_Ewn1 = 1.0 / Ewn1_nd;
    ewn_cap = Ewn1_nd * Ewn1_nd / Ewn2_nd + 1e-12;
    ew_base_ok = 1;
    for(int i=0;i<n;i++){
      if(__builtin_expect(a6c_on,0)){
        __int128 tw = 0, ttmp = 0;
        int ovf = __builtin_mul_overflow(ibinom_[t-i][n-i], ipow4_[n-i], &ttmp);
        ovf |= __builtin_mul_overflow(ttmp, (__int128)E_[i], &tw);
        if(i&1) ovf |= __builtin_sub_overflow(ew_base, tw, &ew_base);
        else    ovf |= __builtin_add_overflow(ew_base, tw, &ew_base);
        if(ovf) ew_base_ok = 0;
      } else {
        __int128 tw = ibinom_[t-i][n-i] * ipow4_[n-i] * (__int128)E_[i];
        if(i&1) ew_base -= tw; else ew_base += tw;
      }
      __int128 tu = ibinom_[t-i][n-i] * ipow2_[n-i] * (__int128)E_[i];
      if(i&1) au_base -= tu; else au_base += tu;
    }
    if(n & 1) au_base = -au_base; // so AU_[n] = au_base + E for both parities!
    // Pre-loop interval tightening: ew_int >= 1 and Ewn <= Ewn1^2/Ewn2 + 1e-12
    long double ew_max_ld = (long double)L * (long double)binom_[t][n] * ((long double)(Ewn1_nd * Ewn1_nd / Ewn2_nd) + 1e-9L);
    if(!a6c_on || ew_base_ok){
      long double ewb_ld = i128_ld(ew_base);
      if(n & 1){ // ew_int = ew_base - E in [1, ew_max] => E in [ew_base - ew_max, ew_base - 1]
        long double lo_d = ewb_ld - ew_max_ld, hi_d = ewb_ld - 1.0L;
        if(lo_d > (long double)Emin) Emin = (long long)ceill(lo_d - 1.0L);
        if(hi_d < (long double)Emax) Emax = (long long)floorl(hi_d + 1.0L);
      } else {   // ew_int = ew_base + E in [1, ew_max] => E in [1 - ew_base, ew_max - ew_base]
        long double lo_d = 1.0L - ewb_ld, hi_d = ew_max_ld - ewb_ld;
        if(lo_d > (long double)Emin) Emin = (long long)ceill(lo_d - 1.0L);
        if(hi_d < (long double)Emax) Emax = (long long)floorl(hi_d + 1.0L);
      }
    }
    if(n >= 3 && Emax >= Emin){
      long double aub_ld = i128_ld(au_base);
      long double umag_ld = (long double)L * ((long double)u_mag_[n] + 1e-5L);
      long double lo_u = -umag_ld - aub_ld, hi_u = umag_ld - aub_ld;
      if(lo_u > (long double)Emin) Emin = (long long)ceill(lo_u - 1.0L);
      if(hi_u < (long double)Emax) Emax = (long long)floorl(hi_u + 1.0L);
    }
    if(n < t && Emax >= Emin){
      for(int j=0;j<n;j++){
        double aj = (double)AU_[j] / L;
        double w2 = pow2_[t - j];
        ph2_base += aj * w2;
        ph4_base += ((j&1) ? -aj : aj) * w2;
      }
      if(n >= 3){
        long double aub_ld = i128_ld(au_base);
        long double scale = (long double)L / (long double)pow2_[t - n];
        // ph2_base + (au_base + E)/scale + u_tail_[n] >= req0
        long double lo_p2 = ((long double)(req0 - ph2_base - u_tail_[n]) - 1e-7L) * scale - aub_ld;
        if(lo_p2 > (long double)Emin) Emin = (long long)ceill(lo_p2 - 1.0L);
        // ph4_base + sgn*(au_base + E)/scale + u_tail_[n] >= req4
        long double rhs4 = ((long double)(req4 - ph4_base - u_tail_[n]) - 1e-7L) * scale;
        if(n & 1){
          long double hi_p4 = -rhs4 - aub_ld;
          if(hi_p4 < (long double)Emax) Emax = (long long)floorl(hi_p4 + 1.0L);
        } else {
          long double lo_p4 = rhs4 - aub_ld;
          if(lo_p4 > (long double)Emin) Emin = (long long)ceill(lo_p4 - 1.0L);
        }
      }
    }
    if(Emax < Emin) return;
  }

  // v0.5: per-node tail-penalty preparation (A_n = azb + (-1)^n E, centred at E = Emin)
  long long tp_E0 = Emin; int tp_nv = 0, tp_vars[2], tp_vA[2], tp_vD[2], tp_bit[2] = {0, 0};
  double tp_req[2] = {-1e300, -1e300};
  tp_ready_[n] = 0;
  ep_ready_[n] = 0;
  lat_ready_[n] = 0;
  a6c_tp_ready[n] = 0;
  a6c_lat_ready[n] = 0;
  a6c_ep_ready[n] = 0;
  if(tp_on && vb_use && !smode && n <= t - 2 && (Emax - Emin + 1) >= tp_min_w && 2*n - 1 > t){
    if(mode==MODE_A0){ tp_vars[0]=1; tp_vA[0]=1; tp_vD[0]=0; tp_nv=1; }
    else if(mode==MODE_A1){ tp_vars[0]=1; tp_vA[0]=1; tp_vD[0]=1; tp_nv=1; }
    else if(mode==MODE_B0){ tp_vars[0]=0; tp_vA[0]=0; tp_vD[0]=0; tp_nv=1; }
    else if(mode==MODE_B1){ tp_vars[0]=1; tp_vA[0]=0; tp_vD[0]=1; tp_nv=1; }
    else if(a1b0_alive_on){
      if(node_mask & ALIVE_A1){ tp_vars[tp_nv]=1; tp_vA[tp_nv]=1; tp_vD[tp_nv]=1; tp_bit[tp_nv]=ALIVE_A1; tp_nv++; }
      if(node_mask & ALIVE_B0){ tp_vars[tp_nv]=0; tp_vA[tp_nv]=0; tp_vD[tp_nv]=0; tp_bit[tp_nv]=ALIVE_B0; tp_nv++; }
    }
    else { tp_vars[0]=1; tp_vA[0]=1; tp_vD[0]=1; tp_vars[1]=0; tp_vA[1]=0; tp_vD[1]=0; tp_nv=2; }
    __int128 x0 = (n&1) ? (vb_azb - (__int128)Emin) : (vb_azb + (__int128)Emin);
    if(__builtin_expect(a6c_on,0)){
      a6c_tp_E0[n] = Emin;
      a6c_tp_node_prepare(n, x0, tp_nv, tp_vars, tp_vA, tp_vD);
    } else {
      tp_node_prepare(n, x0, tp_nv, tp_vars);
      for(int v=0;v<tp_nv;v++){
        tp_req[v] = -1e300;
        for(int a=0;a<ci_nalt;a++) if(ci_v_[a][0]==tp_vars[v]) tp_req[v] = ci_req_[a][0];
      }
    }
  }

  long long E_start = Emin;
  if(resuming && n <= resume_in_len && resume_in[n] > E_start) E_start = resume_in[n];
  // Sampler: pass 0 counts surviving children and reservoir-picks one;
  // pass 1 re-runs only the picked candidate so all per-candidate state
  // (moments, masks, tails) is exactly as in normal enumeration.
  int samp_passes = samp_on ? 2 : 1;
  long long samp_count = 0, samp_chosen = 0;
  int samp_chosen_hits = 0;
  for(int samp_pass=0; samp_pass<samp_passes; samp_pass++){
   if(samp_on && samp_pass==1){
     samp_b[n] = samp_count;
     if(!samp_count) return;
     for(int i=0;i<SH_N;i++)
       if((samp_chosen_hits>>i & 1) && !samp_hit[i]) samp_hit[i] = n;
   }
  for(long long E=E_start;E<=Emax;E++){
    if(samp_on && samp_pass==1 && E != samp_chosen) continue;
    int cand_hits = 0;
    if(timed_out) return;
    if(resuming && n <= resume_in_len){
      if(E > resume_in[n]) resuming = 0;
      else if(n == resume_in_len && E == resume_in[n]) resuming = 0;
    }
    // Never stop while still walking down the old cursor path (resuming): that would
    // write a shorter cursor and redo, i.e. duplicate, work finished before it.
    if(!resuming && (stop_asked ||
       (max_sec > 0 && (++time_chk & 4095) == 0 && (time(NULL) - t_start_run) >= max_sec))){
      timed_out = 1;
      resume_out_len = n;
      for(int ri=1;ri<n;ri++) resume_out[ri] = E_[ri];
      resume_out[n] = E;
      return;
    }
    if(hb_on && (++hb_chk & 4095) == 0) heartbeat(n, E);
    int cm = node_mask;
    if(a1b0_alive_on){
      if(ck_have_alt){
        if((cm & ALIVE_A1) && (E < ck_elo[0] || E > ck_ehi[0])) cm &= ~ALIVE_A1;
        if((cm & ALIVE_B0) && (E < ck_elo[1] || E > ck_ehi[1])) cm &= ~ALIVE_B0;
        if(cm == 0) continue;
      }
      if(n == t && (cm & ALIVE_B0) && (E & 1)){
        cm &= ~ALIVE_B0;
        if(cm == 0){ a1b0_par_b0_cuts++; continue; }
      }
    } else if(n==t && node_par_B0 && (E&1)) continue;
    E_[n]=E;
    if(__builtin_expect(a6c_on,0)){
      A6C_COUNT(cands);
      a6c_bump_gen(&a6c_cand_gen);
      vb_ok_[n] = 0; tz_ok_[n] = 0; a6c_T_valid_mask[n] = 0; a6c_EW_ok[n] = 0;
    }
    double c=((n%2==0)?1.0:-1.0)*((double)E/L);
    double Ewn=0.0;

    // v0.5 early tail test (before any per-candidate work): necessary condition
    //   const + s_{n-1} + kappa_n (c_n + off)^2 - tail_penalty(X) >= req0   for some variant.
    double tp_p[4][2] = {{0}}, tp_den[4][2] = {{0}}; int tp_has_p = 0;
    long double tp_X = 0.0L, tp_cn_ld = 0.0L; double tp_cn = 0.0;
    if(__builtin_expect(a6c_on,0)){
      if(a6c_tp_ready[n]){
        if(a6c_tp_early_prune(n, E, tp_E0, vb_sb, Emax_orig, tp_nv, tp_vars, tp_vA, tp_vD,
                              tp_bit, &cm, tp_p, tp_den)){ tp_prunes++; continue; }
        tp_has_p = 1;
        if(a6c_ep_ready[n] && a6c_ep_cut_cert(n, E, tp_E0, vb_sb, Emax_orig, tp_p, tp_den)){
          ep_prunes++; continue;
        }
      }
    } else if(tp_ready_[n]){
      tp_cn_ld = (n&1) ? (nd_cb + nd_sl*(long double)E) : (nd_cb - nd_sl*(long double)E);
      tp_cn = (double)tp_cn_ld;
      double cn = tp_cn;
      long double X = (n&1) ? -(long double)(E - tp_E0) : (long double)(E - tp_E0);
      tp_X = X;
      int dead = 1;
      for(int v=0; v<tp_nv; v++){
        if(a1b0_alive_on && !(cm & tp_bit[v])) continue;
        int vv = tp_vars[v], vdead = 0;
        double x = cn + ck_offt_[vv][n], x2 = x*x;
        for(int q=0;q<tp_nm;q++){
          double pen = tp_pen(n, q, v, X);
          tp_p[q][v] = pen;
          if(!vdead && pen > 0.0){
            int m = tp_mem_[q];
            double bnd = ck_const_[vv][m] + ck_s_[vv][n-1][m] + ck_kap_T_[n][m]*x2 - pen;
            if(bnd < tp_req[v] - 1e-6*(1.0 + fabs(bnd))) vdead = 1;
          }
        }
        if(vdead){ if(a1b0_alive_on) cm &= ~tp_bit[v]; }
        else dead = 0;
      }
      tp_has_p = 1;
      if(dead){ tp_prunes++; continue; }
      // Astra Round-2.5 endpoint-first 1D integer + B1 parity-penalty cut (u = t-n in {2,3,4})
      if(ep_ready_[n]){
        double x = cn + ck_offt_[1][n], x2 = x*x;
        double F = cur_F0 * (1.0 + 1e-6), N = 2.0 * (double)t;
        double Sq[4], yq[4]; int act_q[4], nact = 0;
        long long blo = -9000000000000000000LL, bhi = 9000000000000000000LL;
        int ep_dead = 0;
        for(int q=0;q<tp_nm;q++){
          if(!ep_cf_[n][q].ok) continue;
          double pen = tp_p[q][0];
          int m = tp_mem_[q];
          double bnd = ck_const_[1][m] + ck_s_[1][n-1][m] + ck_kap_T_[n][m]*x2 - pen;
          double S = bnd - tp_req[0] + 1e-5*(1.0 + fabs(bnd));
          if(S < 0.0){ ep_dead = 1; break; }
          double y = ep_cf_[n][q].d0 + ep_cf_[n][q].d1 * (double)X;
          double h = sqrt(S) + ep_cf_[n][q].err;
          double r = ep_cf_[n][q].r;
          long long lq = (long long)ceil((-h - y) / r);
          long long hq = (long long)floor((h - y) / r);
          if(lq > blo) blo = lq;
          if(hq < bhi) bhi = hq;
          Sq[nact] = S; yq[nact] = y; act_q[nact] = q; nact++;
        }
        if(ep_dead || (nact > 0 && blo > bhi)){ ep_prunes++; continue; }
        if(nact > 0 && (bhi - blo) <= 512){
          __int128 href = ep_href0_[n] + 2*(__int128)(E - tp_E0);
          int alive = 0;
          for(long long b0 = blo; b0 <= bhi; b0++){
            __int128 m128 = href + ((t&1) ? -(__int128)b0 : (__int128)b0);
            if(m128 < 1) continue;
            double mv = (double)m128;
            double pv = ((m128 & 1) ? 1.0 : 2.0);
            if(mv * F <= pv) continue;
            double epen = -N * log1p(-pv / (mv * F));
            int ok = 1;
            for(int j=0;j<nact;j++){
              int q = act_q[j];
              double dv = fabs(yq[j] + ep_cf_[n][q].r * (double)b0) - ep_cf_[n][q].err;
              double cost = (dv > 0.0) ? (dv * dv) : 0.0;
              if(cost + epen > Sq[j]){ ok = 0; break; }
            }
            if(ok){ alive = 1; break; }
          }
          if(!alive){ ep_prunes++; continue; }
        }
      }
    }

    // --- Pre-root-finding exact in-tree prunes (n >= 2) ---
    if(n>=2){
      // 1. y future-product bound on |Q(0)| = L*e_t(y) >= cur_q0_floor
      double En = (double)E * inv_L_binom;
      double Q0_max = (n<t) ? (L * En * pow_int(En * inv_En1, t - n)) : (double)E;
      if(a1b0_alive_on){
        if((cm & ALIVE_A1) && Q0_max < cur_qfA - 1e-12) cm &= ~ALIVE_A1;
        if((cm & ALIVE_B0) && Q0_max < 2.0 - 1e-12)     cm &= ~ALIVE_B0;
        if(cm == 0) continue;
      } else {
        if(Q0_max < cur_q0_floor - 1e-12) continue;
      }

      // 2. Exact __int128 w = 4 - y symmetric polynomial EW_n = L * e_n(w) (O(1) via lifted ew_base!)
      __int128 ew_int = 0;
      int ew_ok_cand = 1;
      if(__builtin_expect(a6c_on,0)){
        ew_ok_cand = a6c_ew_checked(n, ew_base, ew_base_ok, E, &ew_int);
        if(!ew_ok_cand){ a6c_EW_ok[n] = 0; a6c_e4_guard++; }
      } else {
        ew_int = ew_base + ((n&1) ? -(__int128)E : (__int128)E);
      }
      double Q4_max = 0.0;
      if(ew_ok_cand && ew_int < 1) continue;
      if(ew_ok_cand){
        if(a1b0_alive_on){
          if(n == t && (cm & ALIVE_B0) && (ew_int & 1)){
            cm &= ~ALIVE_B0;
            if(cm == 0){ a1b0_par_b0_cuts++; continue; }
          }
        } else if(n==t && par_B0 && (ew_int & 1)) continue;
        EW_[n] = ew_int;
        Ewn = (double)ew_int * inv_L_binom;
        if(Ewn > ewn_cap) continue;
        Q4_max = (n<t) ? (L * Ewn * pow_int(Ewn * inv_Ewn1, t - n)) : ((double)ew_int);
        if(a1b0_alive_on){
          if((cm & ALIVE_A1) && Q4_max < cur_qfA - 1e-12) cm &= ~ALIVE_A1;
          if((cm & ALIVE_B0) && Q4_max < 2.0 - 1e-12)     cm &= ~ALIVE_B0;
          if(cm == 0) continue;
        } else {
          if(Q4_max < cur_q4_floor - 1e-12) continue;
        }
      }

      // 3. Variance V, Schur [0,4] disc cap, and shifted u = 2 - y magnitude + tail bounds (O(1) via au_base!)
      AU_[n] = au_base + (__int128)E; // exact L * a_n(u)
      if(n==2){
        double e1 = (double)E_[1] / L;
        double e2 = (double)E / L;
        double V = ((double)(t - 1) / t) * e1 * e1 - 2.0 * e2;
        double Qsum = 4.0*t - 4.0*e1 + e1*e1 - 2.0*e2;
        if(V <= 1e-12 || Qsum <= 1e-12) continue;
        double log_disc_unit = fmin(m_pairs*log(V) + herm_const, schur04_log);
        cur_log_disc_max = (2*t - 2)*logL + log_disc_unit;
        double qm = sqrt(Qsum / t);
        double qp = 1.0;
        for(int j=0;j<=t;j++){ u_mag_[j] = binom_[t][j] * qp; qp *= qm; }
        double acc = 0.0;
        for(int j=t;j>=0;j--){ u_tail_[j] = acc; acc += u_mag_[j] * pow2_[t - j]; }
      } else {
        double abs_au = fabs((double)AU_[n]) / L;
        if(abs_au > u_mag_[n] + 1e-6) continue;
      }
      // Symmetric u-space tail prunes (O(1) via lifted ph2_base/ph4_base!)
      if(n < t){
        double an_w2 = ((double)AU_[n] / L) * pow2_[t - n];
        double ph2 = ph2_base + an_w2;
        double ph4 = ph4_base + ((n&1) ? -an_w2 : an_w2);
        if(a1b0_alive_on){
          if((cm & ALIVE_A1) && (ph2 + u_tail_[n] < req_A1 || ph4 + u_tail_[n] < req_A1)) cm &= ~ALIVE_A1;
          if((cm & ALIVE_B0) && (ph2 + u_tail_[n] < req_B0 || ph4 + u_tail_[n] < req_B0)) cm &= ~ALIVE_B0;
          if(cm == 0) continue;
        } else {
          if(ph2 + u_tail_[n] < req0 || ph4 + u_tail_[n] < req4) continue;
        }
      }

      // 3b. v0.4.1 conditional bounds: Energy-LP BEFORE Levinson (skips Levinson + 3x logl on pruned candidates!)
      int have_logQ0 = 0, have_logQ4 = 0;
      if(vb_use && (!a6c_on || llabs(E) <= Emax_orig)){
        vb_set_moment(n, E, vb_azb, vb_sb);
        if(smode){
          if(sm_vns >= 0){
            if(sm_delta){ cur_logQ0 = log(Q0_max); have_logQ0 = 1; }
            if(sm_isA)  { cur_logQ4 = log(Q4_max); have_logQ4 = 1; }
          }
          if(smode_prune(n, Q0_max, Q4_max)){ sm_prunes++; continue; }
          if(vb_levinson(n)){ vb_infeasible++; continue; }
        } else if(a1b0_alive_on){
          if(cm & ALIVE_A1){ cur_logQ0 = log(Q0_max); have_logQ0 = 1; cur_logQ4 = log(Q4_max); have_logQ4 = 1; }
          double ck0, ck1, lbA_ck, lbB_ck;
          if(__builtin_expect(a6c_on,0)){
            double a6c_Q0_hi = 0.0, a6c_Q4_hi = 0.0;
            int a6c_hq0 = 0, a6c_hq4 = 0;
            if(n < t){
              A6C_TIME(newton);
              a6c_hq0 = a6_cert_newton_hi(n, t, (__int128)E, (__int128)E_[n-1], ibinom_[t], &a6c_Q0_hi);
              if(a6c_EW_ok[n] && a6c_EW_ok[n-1])
                a6c_hq4 = a6_cert_newton_hi(n, t, ew_int, EW_[n-1], ibinom_[t], &a6c_Q4_hi);
            } else {
              a6c_Q0_hi = a6_iv_to_d_hi(a6_iv_i128((__int128)E));
              a6c_hq0 = isfinite(a6c_Q0_hi) && a6c_Q0_hi > 0.0;
              if(a6c_EW_ok[n]){
                a6c_Q4_hi = a6_iv_to_d_hi(a6_iv_i128(ew_int));
                a6c_hq4 = isfinite(a6c_Q4_hi) && a6c_Q4_hi > 0.0;
              }
            }
            if(a6c_ck_a1b0_alive(n, a6c_Q0_hi, a6c_hq0, a6c_Q4_hi, a6c_hq4, &cm)){ vb_prunes++; continue; }
            /* Keep legacy ck_s_ populated for Step 3b cuts. */
            ck0 = ck_level(0, n);
            ck1 = (ck_nvar > 1) ? ck_level(1, n) : ck0;
            lbA_ck = (cm & ALIVE_A1) ? vb_whole_lb(1, 1, vb_ck_logD(1, 1, ck1, ck0, Q0_max, Q4_max), Q0_max, Q4_max) : (cur_F0 * (1.0 + 1e-6) + 1.0);
            lbB_ck = (cm & ALIVE_B0) ? vb_whole_lb(0, 0, ck0, Q0_max, Q4_max) : (cur_F0 * (1.0 + 1e-6) + 1.0);
          } else {
            if(vb_ck_a1b0_alive(n, Q0_max, Q4_max, &cm, &ck0, &ck1, &lbA_ck, &lbB_ck)){ vb_prunes++; continue; }
          }
          if(cpa_on && cpa_cut(n)) continue;
          if(__builtin_expect(a6c_on,0)){
            if(a6c_tp_ready[n] && a6c_tp_post_prune(n, tp_nv, tp_vars, tp_vA, tp_vD, tp_bit, &cm, tp_has_p, tp_p)){ tp_prunes++; continue; }
            if(a6c_tp_ready[n] && a6c_lat_ready[n] && a6c_lat_prune(n, E, tp_E0, tp_nv, tp_vars, tp_vA, tp_vD, tp_bit, &cm, tp_has_p, tp_p, tp_den)) continue;
          } else {
            if(tp_ready_[n]){
              int dead = 1;
              for(int v=0; v<tp_nv; v++){
                if(!(cm & tp_bit[v])) continue;
                int vv = tp_vars[v], ia = tp_vA[v], dl = tp_vD[v], vdead = 0;
                for(int q=0;q<tp_nm && !vdead;q++){
                  double pen = tp_has_p ? tp_p[q][v] : 0.0;
                  if(pen <= 0.0) continue;
                  int m = tp_mem_[q];
                  double lD_pen = ck_const_[vv][m] + ck_s_[vv][n][m] - pen;
                  if(lD_pen < cur_reqA_[ia][dl] - 1e-11 ||
                     vb_whole_lb(ia, dl, lD_pen, Q0_max, Q4_max) > cur_F0*(1.0+1e-6)) vdead = 1;
                }
                if(vdead) cm &= ~tp_bit[v];
                else dead = 0;
              }
              if(dead){ tp_prunes++; continue; }
            }
            if(tp_ready_[n] && lat_ready_[n] && lat_prune(n, tp_nv, tp_vars, tp_req, tp_p, tp_X, (double)vb_c_[n], tp_cn_ld, &cm, tp_bit)) continue;
          }
          if(vb_levinson(n)){ vb_infeasible++; continue; }
          if(tz_ok_[n]){
            if(__builtin_expect(a6c_on,0)){
              double gate = toep_gate * cur_F0;
              int doA = (lbA_ck >= gate), doB = (lbB_ck >= gate);
              if((doA || doB) && a6c_toep_a1b0_alive(n, &cm, doA, doB)){ vb_prunes++; continue; }
            } else {
              if(vb_toep_a1b0_alive(n, Q0_max, Q4_max, ck0, ck1, lbA_ck, lbB_ck, toep_gate * cur_F0, &cm)){ vb_prunes++; continue; }
            }
          }
          if(astra_on && n >= astra_min_n && n < t){
            if(astra_mode_prune(n, Q0_max, Q4_max, ck0, ck1, &cm)){ astra_prunes++; continue; }
          }
          if(n <= t - 3){ if(__builtin_expect(a6c_on,0)) a6c_hz_extend(n); else hz_extend(n); } else hz_ok_[n] = 0;
        } else {
          if(mode==MODE_A1 || mode==MODE_B1 || mode==MODE_A1B0){ cur_logQ0 = log(Q0_max); have_logQ0 = 1; }
          if(mode==MODE_A0 || mode==MODE_A1 || mode==MODE_A1B0){ cur_logQ4 = log(Q4_max); have_logQ4 = 1; }
          double ck0, ck1;
          double lb_ck = 0.0;
          if(__builtin_expect(a6c_on,0)){
            double a6c_Q0_hi = 0.0, a6c_Q4_hi = 0.0;
            int a6c_hq0 = 0, a6c_hq4 = 0;
            if(n < t){
              A6C_TIME(newton);
              a6c_hq0 = a6_cert_newton_hi(n, t, (__int128)E, (__int128)E_[n-1], ibinom_[t], &a6c_Q0_hi);
              if(a6c_EW_ok[n] && a6c_EW_ok[n-1])
                a6c_hq4 = a6_cert_newton_hi(n, t, ew_int, EW_[n-1], ibinom_[t], &a6c_Q4_hi);
            } else {
              a6c_Q0_hi = a6_iv_to_d_hi(a6_iv_i128((__int128)E));
              a6c_hq0 = isfinite(a6c_Q0_hi) && a6c_Q0_hi > 0.0;
              if(a6c_EW_ok[n]){
                a6c_Q4_hi = a6_iv_to_d_hi(a6_iv_i128(ew_int));
                a6c_hq4 = isfinite(a6c_Q4_hi) && a6c_Q4_hi > 0.0;
              }
            }
            if(a6c_ck_mode_prune(n, a6c_Q0_hi, a6c_hq0, a6c_Q4_hi, a6c_hq4)){ vb_prunes++; continue; }
            /* Keep legacy ck_s_ populated for Step 3b cuts. */
            ck0 = ck_level(0, n);
            ck1 = (ck_nvar > 1) ? ck_level(1, n) : ck0;
            if(mode == MODE_B0) lb_ck = vb_whole_lb(0, 0, ck0, Q0_max, Q4_max);
            else if(mode == MODE_A0 || mode == MODE_A1 || mode == MODE_B1){
              int ia_ = (mode == MODE_A0 || mode == MODE_A1), dl_ = (mode == MODE_A1 || mode == MODE_B1);
              lb_ck = vb_whole_lb(ia_, dl_, vb_ck_logD(ia_, dl_, ck1, ck0, Q0_max, Q4_max), Q0_max, Q4_max);
            } else {
              lb_ck = fmin(vb_whole_lb(1, 1, vb_ck_logD(1, 1, ck1, ck0, Q0_max, Q4_max), Q0_max, Q4_max),
                           vb_whole_lb(0, 0, ck0, Q0_max, Q4_max));
            }
          } else {
            lb_ck = vb_ck_mode_lb(n, Q0_max, Q4_max, &ck0, &ck1);
            if(lb_ck > cur_F0 * (1.0 + 1e-6)){ vb_prunes++; continue; }
          }
          if(cpp_on) cpp_step(n);
          if(cpa_on && cpa_cut(n)) continue;
          if(__builtin_expect(a6c_on,0) && (cp_mode || ed_mode)) a6c_m3_step(n);
          if(cp_mode){
            double sh_t0 = (samp_on && samp_pass==0 && (samp_shadow_mask>>SH_CUBE & 1)) ? mono_now() : 0.0;
            int cp_dead = __builtin_expect(a6c_on,0) ? a6c_cp_cut(n) : cp_cut(n);
            if(sh_t0){
              samp_eval_ns[SH_CUBE] += (long long)((mono_now()-sh_t0)*1e9);
              samp_eval_calls[SH_CUBE]++;
              if(n<t && (__builtin_expect(a6c_on,0) ? a6c_cp_cert_mask[n] : cp_mask[n])==0) cand_hits |= 1<<SH_CUBE;
            }
            if(cp_dead) continue;
          }
          if(ed_mode){
            double sh_t0 = (samp_on && samp_pass==0 && (samp_shadow_mask>>SH_ED & 1)) ? mono_now() : 0.0;
            long long ed_before = ed_hits[n];
            int ed_dead = __builtin_expect(a6c_on,0) ? a6c_ed_cut(n) : ed_cut(n);
            if(sh_t0){
              samp_eval_ns[SH_ED] += (long long)((mono_now()-sh_t0)*1e9);
              samp_eval_calls[SH_ED]++;
              if(ed_hits[n] > ed_before) cand_hits |= 1<<SH_ED;
            }
            if(ed_dead) continue;
          }
          if(__builtin_expect(a6c_on,0)){
            if(a6c_tp_ready[n] && a6c_tp_post_prune(n, tp_nv, tp_vars, tp_vA, tp_vD, NULL, NULL, tp_has_p, tp_p)){ tp_prunes++; continue; }
            if(a6c_tp_ready[n] && a6c_lat_ready[n] && a6c_lat_prune(n, E, tp_E0, tp_nv, tp_vars, tp_vA, tp_vD, NULL, NULL, tp_has_p, tp_p, tp_den)) continue;
          } else {
            if(tp_ready_[n]){
              int dead = 1;
              for(int v=0; v<tp_nv && dead; v++){
                int vv = tp_vars[v], ia = tp_vA[v], dl = tp_vD[v], vdead = 0;
                for(int q=0;q<tp_nm && !vdead;q++){
                  double pen = tp_has_p ? tp_p[q][v] : 0.0;
                  if(pen <= 0.0) continue;
                  int m = tp_mem_[q];
                  double lD_pen = ck_const_[vv][m] + ck_s_[vv][n][m] - pen;
                  if(lD_pen < cur_reqA_[ia][dl] - 1e-11 ||
                     vb_whole_lb(ia, dl, lD_pen, Q0_max, Q4_max) > cur_F0*(1.0+1e-6)) vdead = 1;
                }
                if(!vdead) dead = 0;
              }
              if(dead){ tp_prunes++; continue; }
            }
            // PR #20 §1+§2: run sphere decoding + quadratic tail ONLY on candidates
            // that survived all cheap O(1) prunes (Q0/Q4, u-space, CK, ED, tail-whole)!
            if(tp_ready_[n] && lat_ready_[n] && lat_prune(n, tp_nv, tp_vars, tp_req, tp_p, tp_X, (double)vb_c_[n], tp_cn_ld, NULL, NULL)) continue;
          }
          if(vb_levinson(n)){ vb_infeasible++; continue; }
          if(tz_ok_[n] && lb_ck >= toep_gate * cur_F0){
            if(__builtin_expect(a6c_on,0)){
              if(a6c_toep_mode_prune(n)){ vb_prunes++; continue; }
            } else {
              double lb_tp = vb_toep_mode_lb(n, Q0_max, Q4_max, ck0, ck1);
              if(lb_tp > cur_F0 * (1.0 + 1e-6)){ vb_prunes++; continue; }
            }
          }
          if(astra_on && n >= astra_min_n && n < t){
            if(astra_mode_prune(n, Q0_max, Q4_max, ck0, ck1, NULL)){ astra_prunes++; continue; }
          }
          if(n <= t - 3){ if(__builtin_expect(a6c_on,0)) a6c_hz_extend(n); else hz_extend(n); } else hz_ok_[n] = 0;
        }
      } else { vb_ok_[n] = 0; tz_ok_[n] = 0; hz_ok_[n] = 0; if(__builtin_expect(a6c_on,0)) a6c_m3_carry(n); if(cpp_on) cpp_carry(n); if(cpa_on) cpa_carry(n); }

      // 4s. S-mode exact leaf test: factored AM-GM with exact disc(f_rem), f0, f4 and R_g
      if(smode && n == t){
        double ld = t_log_t; int degen = 0;
        for(int i=0;i<k;i++){
          double fv = fabs(hv[i] + c);
          if(fv < 1e-13){ degen = 1; break; }
          ld += log(fv);
        }
        if(!degen){
          double f0 = (double)E / L, f4 = (double)ew_int / L;
          double s_ex = 2.0*ld + log(f0) + log(f4) + (sm_delta ? log(f0) : 0.0) + (sm_isA ? log(f4) : 0.0);
          double lbx = (sm_delta ? 1.0/(sm_cm1*(double)E) : 0.0) + (sm_isA ? 1.0/(sm_cp1*(double)ew_int) : 0.0);
          int bad = 0;
          for(int i=0;i<sm_nF && !bad;i++){
            double lr = 0.0;   // sum_w log|f_rem(y_w)|
            for(int j=0;j<sm_ny_[i];j++){
              double yv = sm_yw_[i][j], pv = 1.0;
              for(int ii=1;ii<=t;ii++) pv = pv*yv + ((ii&1) ? -(double)E_[ii] : (double)E_[ii]) / L;
              pv = fabs(pv);
              if(pv < 1e-300){ bad = 1; break; }
              lr += log(pv);
            }
            if(bad) break;
            // |Res(Q_rem, h_m)| = L^{deg h} prod |f_rem(y_w)| must be a positive integer
            if(lr + sm_ny_[i]*logL < log(0.5)){ bad = 1; break; }
            if(sm_FinS_[i]){ s_ex += 2.0*lr; lbx += sm_a_[i]*exp(-2.0*lr/sm_e_[i]); }
          }
          // ENUM_Q_LASTLOOK_EXACT (default on): either floating-point rejection is a proposal; an unconfirmed one keeps the leaf
          if(bad){
            if(__builtin_expect(!lf_exact_on,0) || lf_exact_sm_confirm(0, E, ew_int)){ sm_leaf_rej++; continue; }
          } else {
            lbx += (2.0*t)*exp((sm_remc - s_ex)/(2.0*t));
            if(lbx > cur_F0*(1.0 + 1e-7) &&
               (__builtin_expect(!lf_exact_on,0) || lf_exact_sm_confirm(1, E, ew_int))){ sm_leaf_rej++; continue; }
          }
        }
      }

      // 4. In-tree whole_lb AM-GM prune (Schur-Hermite + Schur [0,4]). At n==t the log discriminant of Q
      //    comes from hv[i]+c in double precision: a filter, not an exact value. A leaf the double test
      //    would reject is decided again with the certified upper bound leaf_ld_certified (v0.9, A12).
      double leaf_ld = 0.0; int leaf_ld_ok = 0;
      double leaf_ldx = 0.0; int leaf_cert = 0;   // certified bound of this leaf: 0 not asked, 1 in leaf_ldx, -1 none
      if(mode!=MODE_RAW && !smode){
        if(!have_logQ0) cur_logQ0 = log(Q0_max);
        if(!have_logQ4) cur_logQ4 = log(Q4_max);
        double log_disc_use = cur_log_disc_max;
        if(n == t){
          // Algebraic identity: disc(f) = t^t * prod_{i=0}^{t-2} |f(r_i)|, where f(r_i) = hv[i] + c (in double precision here)
          double ld = (2*t - 2)*logL + t_log_t;
          int degen = 0;
          for(int i=0;i<k;i++){
            double fv = fabs(hv[i] + c);
            if(fv < 1e-13){ degen = 1; break; }
            ld += log(fv);
          }
          if(!degen){ leaf_ld = ld; leaf_ld_ok = 1; }
          if(!degen && ld < log_disc_use) log_disc_use = ld;
        }
        if(a1b0_alive_on){
          if(n < t){
            double thresh4 = cur_F0 * (1.0 + 1e-9);
            if((cm & ALIVE_A1) && calc_whole_lb(1, 1, log_disc_use, Q0_max, Q4_max) > thresh4) cm &= ~ALIVE_A1;
            if((cm & ALIVE_B0) && calc_whole_lb(0, 0, log_disc_use, Q0_max, Q4_max) > thresh4) cm &= ~ALIVE_B0;
            if(cm == 0) continue;
          } else {
            double thresh_leaf = cur_F0 * (1.0 + 1e-7);
            int cm_dbl = cm;
            if((cm & ALIVE_A1) && calc_whole_lb(1, 1, log_disc_use, Q0_max, Q4_max) > thresh_leaf) cm_dbl &= ~ALIVE_A1;
            if((cm & ALIVE_B0) && calc_whole_lb(0, 0, log_disc_use, Q0_max, Q4_max) > thresh_leaf) cm_dbl &= ~ALIVE_B0;
            if(cm_dbl == 0){
              double lu = cur_log_disc_max;
              if(leaf_cert_get(&leaf_cert, &leaf_ldx) && leaf_ldx < lu) lu = leaf_ldx;
              double thresh_cert = cur_F0 * (1.0 + 1e-7) + 1e-10;
              int cm_cert = cm;
              if((cm & ALIVE_A1) && calc_whole_lb(1, 1, lu, Q0_max, Q4_max) > thresh_cert) cm_cert &= ~ALIVE_A1;
              if((cm & ALIVE_B0) && calc_whole_lb(0, 0, lu, Q0_max, Q4_max) > thresh_cert) cm_cert &= ~ALIVE_B0;
              if(cm_cert == 0) continue;
              if(leaf_cert > 0) leaf_cert_overturned++;
              cm = cm_cert;
            }
            // Note: when cm_dbl != 0, keep pre-double cm intact for lf_reject so no bit
            // is ever dropped on an uncertified double-precision discriminant.
          }
        } else {
          double lb = mode_whole_lb(log_disc_use, Q0_max, Q4_max);
          // Astra Round-2 Odd Case B (B1) endpoint parity rule: P(-1) == P(1) == Q(0) (mod 2)
          // and P(-1) != 0 => r_{-1} >= 2/|Q(0)| when Q(0) is even (+1/|Q(0)| over base 1/|Q(0)|).
          if(mode == MODE_B1 && n == t && (E & 1) == 0) lb += 1.0 / (double)E;
          // Conservative relative margin 1e-7 at n==t (float hv[i]+c) vs 1e-9 at n<t
          double margin = (n == t) ? (1.0 + 1e-7) : (1.0 + 1e-9);
          if(lb > cur_F0 * margin){
            if(n < t) continue;
            // leaf: decide again with the certified bound; without one, cur_log_disc_max alone
            double lu = cur_log_disc_max;
            if(leaf_cert_get(&leaf_cert, &leaf_ldx) && leaf_ldx < lu) lu = leaf_ldx;
            double lb2 = mode_whole_lb(lu, Q0_max, Q4_max);
            if(mode == MODE_B1 && (E & 1) == 0) lb2 += 1.0 / (double)E;
            if(lb2 > cur_F0 * (1.0 + 1e-7) + 1e-10) continue;
            if(leaf_cert > 0) leaf_cert_overturned++;
          }
        }
      }

      // At n == t, c in (low, high) and E >= 1 and EW_[t] >= 1 ALREADY guarantee
      // strict sign alternation at 0, roots[0..t-2], 4 => t distinct roots in (0,4)!
      // Skip all t Newton root-finding loops at the leaf level!
      if(n == t){
        // Verify strict sign alternation against cached hv[i] + c (guard against float margin edge)
        int ok_leaf = 1;
        for(int i=0;i<k;i++){
          double fv = hv[i] + c;
          if((t - (i+1)) % 2 == 0){ if(fv <= 1e-13){ ok_leaf=0; break; } }
          else                    { if(fv >= -1e-13){ ok_leaf=0; break; } }
        }
        if(ok_leaf && lf_on && leaf_ld_ok && lf_reject(leaf_ld, E, ew_int, 0, cm)){
          if(leaf_cert_get(&leaf_cert, &leaf_ldx) && lf_reject(leaf_ldx, E, ew_int, 1, cm)){
            // ENUM_Q_LASTLOOK_EXACT (default on): the floating-point rejection is a proposal; an unconfirmed one keeps the leaf
            if(__builtin_expect(!lf_exact_on,0) || lf_exact_confirm(E, ew_int, cm)){ lf_rejects++; ok_leaf = 0; }
          }
          else if(leaf_cert > 0) leaf_cert_overturned++;
        }
        if(ok_leaf){
          if(samp_on && samp_pass==0){
            samp_count++;
            if(samp_uniform() < 1.0/(double)samp_count){ samp_chosen = E; samp_chosen_hits = cand_hits; }
          } else if(samp_on){
            samp_leaf = 1;
          } else {
            nodes[t]++; nodes_own[t]++; if(cpp_on) cpp_node(t); if(cpa_on) cpa_node(t);
            if(a1b0_alive_on){
              if(node_mask == ALIVE_BOTH && cm != ALIVE_BOTH && !resuming){
                if(cm == ALIVE_B0) a1b0_drop_a1++;
                else if(cm == ALIVE_A1) a1b0_drop_b0++;
              }
              if(cm == ALIVE_BOTH) a1b0_nodes_both++;
              else if(cm == ALIVE_A1) a1b0_nodes_a1++;
              else if(cm == ALIVE_B0) a1b0_nodes_b0++;
            }
            emit_solution();
          }
        }
        continue;
      }
    }

    double gnew[64]; memcpy(gnew,h,sizeof(double)*(n+1)); gnew[n]=c;
    double rr[64]; int ok=1;
#ifdef __AVX2__
    double lo_a[64], hi_a[64], flo_a[64];
    for(int i=0;i<n;i++){
      double lo=(i==0?0.0:roots[i-1]);
      double hi=(i<k?roots[i]:4.0);
      double flo=(i==0) ? c : (hv[i-1] + c);
      double fhi=(i<k)  ? (hv[i] + c) : ((n>=2) ? Ewn : eval_poly(gnew,n,4.0));
      if(flo==0||fhi==0||(flo>0)==(fhi>0)){ ok=0; break; }
      lo_a[i]=lo; hi_a[i]=hi; flo_a[i]=flo;
    }
    if(ok){
      const __m256d vzero = _mm256_setzero_pd();
      const __m256d vhalf = _mm256_set1_pd(0.5);
      const __m256d vtol  = _mm256_set1_pd(1e-12);
      int i=0;
      for(;i+4<=n;i+=4){
        __m256d vlo  = _mm256_loadu_pd(lo_a + i);
        __m256d vhi  = _mm256_loadu_pd(hi_a + i);
        __m256d vflo = _mm256_loadu_pd(flo_a + i);
        __m256d vx   = _mm256_mul_pd(_mm256_add_pd(vlo, vhi), vhalf);
        __m256d vact = _mm256_cmp_pd(_mm256_sub_pd(vhi, vlo), vtol, _CMP_GT_OQ);
        for(int it=0;it<40;it++){
          if(!_mm256_movemask_pd(vact)) break;
          __m256d vfm = vzero, vfp = vzero;
          for(int ii=0;ii<=n;ii++){
            __m256d vci = _mm256_set1_pd(gnew[ii]);
#ifdef __FMA__
            vfp = _mm256_fmadd_pd(vfp, vx, vfm);
            vfm = _mm256_fmadd_pd(vfm, vx, vci);
#else
            vfp = _mm256_add_pd(_mm256_mul_pd(vfp, vx), vfm);
            vfm = _mm256_add_pd(_mm256_mul_pd(vfm, vx), vci);
#endif
          }
          __m256d vm_z = _mm256_and_pd(vact, _mm256_cmp_pd(vfm, vzero, _CMP_EQ_OQ));
          __m256d vupd = _mm256_andnot_pd(vm_z, vact);
          __m256d vfm_pos  = _mm256_cmp_pd(vfm,  vzero, _CMP_GT_OQ);
          __m256d vflo_pos = _mm256_cmp_pd(vflo, vzero, _CMP_GT_OQ);
          __m256d vdiff    = _mm256_xor_pd(vfm_pos, vflo_pos);
          __m256d vm_lo    = _mm256_andnot_pd(vdiff, vupd);
          __m256d vm_hi    = _mm256_and_pd(vdiff, vupd);
          vlo  = _mm256_blendv_pd(vlo,  vx,  _mm256_or_pd(vm_z, vm_lo));
          vhi  = _mm256_blendv_pd(vhi,  vx,  _mm256_or_pd(vm_z, vm_hi));
          vflo = _mm256_blendv_pd(vflo, vfm, vm_lo);
          __m256d vmid = _mm256_mul_pd(_mm256_add_pd(vlo, vhi), vhalf);
          __m256d vxn  = _mm256_sub_pd(vx, _mm256_div_pd(vfm, vfp));
          __m256d vgood = _mm256_and_pd(
            _mm256_cmp_pd(vfp, vzero, _CMP_NEQ_OQ),
            _mm256_and_pd(_mm256_cmp_pd(vxn, vlo, _CMP_GT_OQ),
                          _mm256_cmp_pd(vxn, vhi, _CMP_LT_OQ)));
          vx = _mm256_blendv_pd(vmid, vxn, vgood);
          vact = _mm256_and_pd(vupd, _mm256_cmp_pd(_mm256_sub_pd(vhi, vlo), vtol, _CMP_GT_OQ));
        }
        _mm256_storeu_pd(rr + i, _mm256_mul_pd(_mm256_add_pd(vlo, vhi), vhalf));
      }
      for(;i<n;i++){
        double lo=lo_a[i], hi=hi_a[i], flo=flo_a[i];
        double x=(lo+hi)/2;
        for(int it=0;it<40 && hi-lo>1e-12;it++){
          double fm=0,fp=0;
          for(int ii=0;ii<=n;ii++){ fp=fp*x+fm; fm=fm*x+gnew[ii]; }
          if(fm==0.0){ lo=hi=x; break; }
          if((fm>0)==(flo>0)){ lo=x; flo=fm; } else hi=x;
          double xn=(fp!=0)?x-fm/fp:(lo+hi)/2;
          if(xn<=lo||xn>=hi) xn=(lo+hi)/2;
          x=xn;
        }
        rr[i]=(lo+hi)/2;
      }
    }
#else
    for(int i=0;i<n;i++){
      double lo=(i==0?0.0:roots[i-1]);
      double hi=(i<k?roots[i]:4.0);
      double flo=(i==0) ? c : (hv[i-1] + c);
      double fhi=(i<k)  ? (hv[i] + c) : ((n>=2) ? Ewn : eval_poly(gnew,n,4.0));
      if(flo==0||fhi==0||(flo>0)==(fhi>0)){ ok=0; break; }
      double x=(lo+hi)/2;
      for(int it=0;it<40 && hi-lo>1e-12;it++){
        double fm=0,fp=0;
        for(int ii=0;ii<=n;ii++){ fp=fp*x+fm; fm=fm*x+gnew[ii]; }
        if(fm==0.0){ lo=hi=x; break; }
        if((fm>0)==(flo>0)){ lo=x; flo=fm; } else hi=x;
        double xn=(fp!=0)?x-fm/fp:(lo+hi)/2;
        if(xn<=lo||xn>=hi) xn=(lo+hi)/2;
        x=xn;
      }
      rr[i]=(lo+hi)/2;
    }
#endif
    if(ok){
      if(rr[n-1]>=4.0-1e-10) ok=0;
      for(int i=1;i<n;i++) if(rr[i]-rr[i-1]<1e-8) ok=0;
    }
    if(ok){
      if(samp_on && samp_pass==0){
        samp_count++;
        if(samp_uniform() < 1.0/(double)samp_count){ samp_chosen = E; samp_chosen_hits = cand_hits; }
      } else {
        if(a1b0_alive_on && node_mask == ALIVE_BOTH && cm != ALIVE_BOTH && !resuming){
          if(cm == ALIVE_B0) a1b0_drop_a1++;
          else if(cm == ALIVE_A1) a1b0_drop_b0++;
        }
        rec(n,gnew,rr,cm);
      }
    }
  }
  } // samp_pass
}

#ifdef LEAF_DISC_SELFTEST
#define main enum_q_search_main      // the search driver stays compiled but unused; see the end of the file
#endif
int main(int argc,char**argv){
  setvbuf(stdout, NULL, _IOFBF, 1 << 20);
  leaf_disc_init();
  // B7: validate argv before dereferencing / indexing fixed [64] arrays.
  // argc 5: no ranges; 6: max_nodes; 5+2K (K>=1): K prefix ranges E_1..E_K.
  if(argc < 5 || (argc > 6 && ((argc - 5) & 1))){
    fprintf(stderr, "usage: enum_q t L ceiling_num ceiling_den [max_nodes | "
                    "e1lo e1hi [e2lo e2hi [... eKlo eKhi]]]\n");
    return 2;
  }
  for(int k=0;k<64;k++){ elo[k] = k ? 1 : 0; ehi[k] = 0; }
  {
    char *endp = NULL;
    long long tv = strtoll(argv[1], &endp, 10);
    if(!endp || *endp || tv < 1 || tv > 30){
      fprintf(stderr, "enum_q: t must be in [1,30]\n"); return 2; }
    long long Lv = strtoll(argv[2], &endp, 10);
    if(!endp || *endp || Lv < 1 || Lv > 100000){
      fprintf(stderr, "enum_q: L must be >= 1\n"); return 2; }
    long long cnum = strtoll(argv[3], &endp, 10);
    if(!endp || *endp){ fprintf(stderr, "enum_q: bad ceiling_num\n"); return 2; }
    long long cden = strtoll(argv[4], &endp, 10);
    if(!endp || *endp || cden <= 0){
      fprintf(stderr, "enum_q: ceiling_den must be > 0\n"); return 2; }
    t = (int)tv; L = (int)Lv;
    ceiling = (double)cnum / (double)cden;
  }
  if(argc==6) max_nodes=atoll(argv[5]);
  if(argc>=7){
    int K = (argc - 5) / 2;
    // Levels beyond t never occur and are ignored, as with the classic 3 ranges at t=2.
    if(K > 63){ fprintf(stderr, "enum_q: at most 63 prefix ranges\n"); return 2; }
    npre = K;
    for(int k=1;k<=K;k++){ elo[k]=atoll(argv[3+2*k]); ehi[k]=atoll(argv[4+2*k]);
      if(elo[k] < 0 || ehi[k] < 0 || (ehi[k] && ehi[k] < elo[k])){
        fprintf(stderr, "enum_q: bad E%d range [%lld,%lld]\n", k, elo[k], ehi[k]);
        return 2; } }
  }
  for(int k=0;k<64;k++){
    own_lvl[k] = 1;
    for(int j=k+1;j<=npre && j<=t;j++) if(elo[j] > 1) own_lvl[k] = 0;
  }
  { const char *mv=getenv("ENUM_Q_MODE");
    if(mv && mv[0]){
      if(strcmp(mv,"A0")==0) mode=MODE_A0;
      else if(strcmp(mv,"A1")==0) mode=MODE_A1;
      else if(strcmp(mv,"B0")==0) mode=MODE_B0;
      else if(strcmp(mv,"B1")==0) mode=MODE_B1;
      else if(strcmp(mv,"A1B0")==0) mode=MODE_A1B0;
      else mode=MODE_RAW;
    }
    const char *tk=getenv("ENUM_Q_TRACE");
    if(tk && tk[0]) trace_k = atoi(tk);
    const char *vb=eq_getenv("ENUM_Q_ELBOWROOM", "ENUM_Q_VB");
    if(vb && vb[0]=='0') vb_on = 0;
    const char *tpe=eq_getenv("ENUM_Q_ELBOWROOM_TAIL", "ENUM_Q_TAIL");
    if(tpe && tpe[0]=='0') tp_on = 0;
    const char *tpw=eq_getenv("ENUM_Q_ELBOWROOM_TAIL_MIN_W", "ENUM_Q_TP_MIN_W");
    if(tpw && tpw[0]) tp_min_w = atoi(tpw);
    const char *tg=eq_getenv("ENUM_Q_ELBOWROOM_TOEP_GATE", "ENUM_Q_TOEP_GATE");
    if(tg && tg[0]) toep_gate = atof(tg);
    const char *lat_e=eq_getenv("ENUM_Q_ELBOWROOM_LAT", "ENUM_Q_LAT");
    if(lat_e && lat_e[0]=='0') lat_on = 0;
    const char *lat_u=eq_getenv("ENUM_Q_ELBOWROOM_LAT_U", "ENUM_Q_LAT_U");
    if(lat_u && lat_u[0]) lat_max_u = atoi(lat_u);
    const char *lat_q=eq_getenv("ENUM_Q_ELBOWROOM_LAT_QUAD", "ENUM_Q_LAT_QUAD");
    if(lat_q && lat_q[0]=='0') lat_quad = 0;
    const char *lat_s=eq_getenv("ENUM_Q_ELBOWROOM_LAT_SLACK", "ENUM_Q_LAT_SLACK");
    if(lat_s && lat_s[0]) lat_slack = atof(lat_s);
    const char *lat_b=eq_getenv("ENUM_Q_ELBOWROOM_LAT_BUDGET", "ENUM_Q_LAT_BUDGET");
    if(lat_b && lat_b[0]) lat_budget = atoi(lat_b);
    const char *tpf=eq_getenv("ENUM_Q_ELBOWROOM_TAIL_FAST", "ENUM_Q_TP_FAST");
    if(tpf && tpf[0]=='0') tp_fast = 0;
    else if(tpf && tpf[0]=='1') tp_fast = 1;
    const char *tzx=eq_getenv("ENUM_Q_ELBOWROOM_TZ_EXACT", "ENUM_Q_TZ_EXACT");
    if(tzx && strcmp(tzx,"1")==0) tz_exact_on = 1;
    const char *a6ce=getenv("ENUM_Q_ELBOWROOM_CERT");
    if(a6ce && strcmp(a6ce,"1")==0) a6c_on = 1;
    const char *epe=eq_getenv("ENUM_Q_BOOKENDS_EP_CUT", "ENUM_Q_EP_CUT");
    if(epe && epe[0]=='0') ep_on = 0;
    const char *mse=getenv("ENUM_Q_MAX_SEC");
    if(mse) max_sec = atoll(mse);
#ifdef SIGUSR2
    if(max_sec > 0) signal(SIGUSR2, on_stop_asked);
#endif
    const char *rse=getenv("ENUM_Q_RESUME");
    if(rse && rse[0]){
      const char *p = rse;
      while(*p && resume_in_len < 60){
        char *endp = NULL;
        long long v = strtoll(p, &endp, 10);
        if(endp == p) break;
        resume_in[++resume_in_len] = v;
        p = (*endp == ',') ? endp + 1 : endp;
      }
      if(resume_in_len > 0) resuming = 1;
    }
    t_start_run = time(NULL);
    { const char *sp=getenv("ENUM_Q_SAMPLE_PATHS");
      if(sp && sp[0]){ samp_paths = atoi(sp); samp_on = samp_paths > 0; }
      const char *ssd=getenv("ENUM_Q_SAMPLE_SEED");
      if(ssd && ssd[0]) samp_seed = strtoull(ssd, NULL, 10);
      samp_rng = samp_seed ? samp_seed : 1;
      const char *sh=getenv("ENUM_Q_SHADOW");
      if(sh && sh[0]){
        if(strstr(sh,"cube-pair")) samp_shadow_mask |= 1<<SH_CUBE;
        if(strstr(sh,"endpoint-dual")) samp_shadow_mask |= 1<<SH_ED;
        // Shadow cuts run count-only: they must not prune the sampled tree.
        if(samp_shadow_mask>>SH_CUBE & 1) setenv("ENUM_Q_CUBE_PAIR","1",1);
        if(samp_shadow_mask>>SH_ED & 1) { setenv("ENUM_Q_BOOKENDS_DUAL","1",1); setenv("ENUM_Q_ENDPOINT_DUAL","1",1); }
      }
    }
    const char *hbe=getenv("ENUM_Q_HEARTBEAT_SEC");
    if(hbe && hbe[0]) hb_sec = atof(hbe);
    if(hb_sec > 0){ hb_on = 1; hb_start = hb_last = mono_now(); }
    const char *lfe=eq_getenv("ENUM_Q_LASTLOOK_FACTORED", "ENUM_Q_LEAF_FACTORED");
    if(lfe && lfe[0]=='0') lf_on = 0;
    const char *lfx=eq_getenv("ENUM_Q_LASTLOOK_EXACT", "ENUM_Q_LF_EXACT");
    lf_exact_on = (!lfx || !*lfx || strcmp(lfx,"1")==0);   // default on since v8; anything else rolls back
    const char *ae=eq_getenv("ENUM_Q_WEIGHIN", "ENUM_Q_ASTRA");
    if(ae && ae[0]) astra_on = atoi(ae);
    if(astra_on < 0) astra_on = (L >= 7) ? 1 : 0;
    const char *ab=eq_getenv("ENUM_Q_WEIGHIN_BUDGET", "ENUM_Q_ASTRA_BUDGET");
    if(ab && ab[0]) astra_budget = atoi(ab);
    const char *am=eq_getenv("ENUM_Q_WEIGHIN_MIN_N", "ENUM_Q_ASTRA_MIN_N");
    if(am && am[0]) astra_min_n = atoi(am);
    const char *ar=eq_getenv("ENUM_Q_WEIGHIN_RATIO", "ENUM_Q_ASTRA_RATIO");
    if(ar && ar[0]) astra_min_ratio = atof(ar);
    // S-mode: ENUM_Q_F = coprime set (cyclotomic indices m >= 3, comma separated),
    //         ENUM_Q_S = fixed factors (subset of F; may be empty).  Requires A0/A1/B0/B1.
    const char *fs=getenv("ENUM_Q_F"), *ss=getenv("ENUM_Q_S");
    if(fs && fs[0] && vb_on && mode>=MODE_A0 && mode<=MODE_B1){
      smode = 1;
      char buf[256]; strncpy(buf, fs, 255); buf[255]=0;
      for(char *p=strtok(buf,","); p && sm_nF<8; p=strtok(NULL,",")){ int m=atoi(p); if(m>=3) sm_F_[sm_nF++]=m; }
      if(ss && ss[0]){
        strncpy(buf, ss, 255); buf[255]=0;
        for(char *p=strtok(buf,","); p && sm_nS<8; p=strtok(NULL,",")){ int m=atoi(p); if(m>=3) sm_S_[sm_nS++]=m; }
      }
      for(int i=0;i<sm_nS;i++){ int f=0; for(int j=0;j<sm_nF;j++) if(sm_F_[j]==sm_S_[i]) f=1;
        if(!f){ fprintf(stderr,"ENUM_Q_S must be a subset of ENUM_Q_F\n"); return 2; } }
      const char *qf=getenv("ENUM_Q_QF"); if(qf && qf[0]) sm_qF = atof(qf);
      sm_isA = (mode==MODE_A0 || mode==MODE_A1); sm_delta = (mode==MODE_A1 || mode==MODE_B1);
    }
    par_B0 = (mode==MODE_B0 && !(smode && sm_nS>0));
    if(a6c_on){
      if(t > 17 || L > 120 || smode || mode == MODE_RAW){
        fprintf(stderr,"ENUM_Q_ELBOWROOM_CERT=1 requires t<=17, L<=120, non-RAW, non-S mode\n");
        return 2;
      }
      if(!a6_cert_fe64_ok() || !a6_cert_log_init(&a6c_logtab)){
        fprintf(stderr,"ENUM_Q_ELBOWROOM_CERT=1 failed a6_cert_fe64_ok / a6_cert_log_init\n");
        return 2;
      }
    }
    if(mode==MODE_A1B0){
      const char *aae=eq_getenv("ENUM_Q_TWINPAIR_ALIVE", "ENUM_Q_A1B0_ALIVE");
      a1b0_alive_on = (aae && strcmp(aae, "0")==0) ? 0 : 1;
    }
  }
  if(samp_on){
    if(smode || max_nodes || max_sec > 0 || resume_in_len > 0){
      fprintf(stderr,"enum_q: sampler does not combine with S-mode, max_nodes, "
                     "ENUM_Q_MAX_SEC or ENUM_Q_RESUME\n"); return 2; }
    if(!(elo[1] > 0 && elo[1] == ehi[1])){
      fprintf(stderr,"enum_q: sampler needs a fixed E1 slice (e1lo == e1hi); "
                     "sum slices with analysis/sampler.py\n"); return 2; }
    printf("SAMPLE t=%d L=%d mode=%d e1=%lld paths=%d seed=%llu shadow_mask=%d\n",
           t, L, mode, elo[1], samp_paths, samp_seed, samp_shadow_mask);
    fflush(stdout);
  }
  start_time=time(NULL);
  logL = log((double)L);
  m_pairs = t * (t - 1) / 2;
  t_log_t = (t >= 1) ? ((double)t * log((double)t)) : 0.0;
  if(t >= 2){
    double s=0.0;
    for(int j=1;j<=t;j++) s += (double)j * log((double)j);
    herm_const = s - (double)m_pairs * log((double)t * (t - 1));
    // Exact Schur (1918) max of log prod_{i<j}(y_i - y_j)^2 on [0, 4]
    double ls = (double)t * (t - 1) * log(2.0);
    for(int k=2;k<=t;k++){
      ls += (double)k * log((double)k)
          + (k > 2 ? (double)(k - 2) * log((double)(k - 2)) : 0.0)
          - (double)(2*k - 3) * log((double)(2*k - 3));
    }
    schur04_log = ls;
  }
  for(int i=0;i<64;i++){
    binom_[i][0]=binom_[i][i]=1;
    ibinom_[i][0]=ibinom_[i][i]=1;
    pow2_[i] = pow(2.0, i);
    for(int j=1;j<i;j++){
      binom_[i][j]=binom_[i-1][j-1]+binom_[i-1][j];
      ibinom_[i][j]=ibinom_[i-1][j-1]+ibinom_[i-1][j];
    }
  }
  ipow4_[0]=1; ipow2_[0]=1;
  for(int i=1;i<60;i++){ ipow4_[i]=ipow4_[i-1]*4; ipow2_[i]=ipow2_[i-1]*2; }
  E_[0]=L; EW_[0]=L; AU_[0]=L;
  // leaf-factored table: cyclotomic y-polynomials h_m of degree <= 3
  { const int ms[11]={3,4,5,6,7,8,9,10,12,14,18};
    const long double PI_L = 3.14159265358979323846264338327950288L;
    lf_n=0;
    for(int q=0;q<11;q++){
      int m=ms[q], dh=0; long double ys[4];
      for(int j=1; 2*j<m; j++){ int a=j,b=m; while(b){ int r=a%b; a=b; b=r; } if(a==1 && dh<4) ys[dh++] = 2.0L + 2.0L*cosl(2.0L*PI_L*j/m); }
      if(dh<1 || dh>3) continue;
      long double p[5]={1.0L,0,0,0,0};
      for(int j=0;j<dh;j++){ for(int i=j+1;i>=1;i--) p[i] -= ys[j]*p[i-1]; }
      int okh=1;
      for(int i=0;i<=dh;i++){ long double rr=roundl(p[i]); if(fabsl(rr-p[i])>1e-9L) okh=0; lf_h_[lf_n][i]=(long long)rr; }
      if(!okh) continue;
      lf_m_[lf_n]=m; lf_deg_[lf_n]=dh; for(int j=0;j<dh;j++) lf_yw_[lf_n][j]=ys[j];
      lf_n++;
    }
  }
  // Precompute Astra Fourier-minorant table for log(2s + 2b cos(m*theta))
  for(int si=0; si<ASTRA_NS; si++){
    long double s = astra_s_vals[si];
    long double rho = s - sqrtl(s*s - 1.0L);
    long double logR = -logl(rho);
    long double full_neglog = -logl(1.0L - rho);
    long double part = 0.0L, rp = 1.0L;
    astra_base_[si][0] = (double)(logR - 2.0L * full_neglog);
    for(int r=1; r<64; r++){
      rp *= rho;
      part += rp / (long double)r;
      long double tail = full_neglog - part;
      if(tail < 0.0L) tail = 0.0L;
      astra_base_[si][r] = (double)(logR - 2.0L * tail);
      astra_coeff_[si][r] = (double)(((r & 1) ? 1.0L : -1.0L) * rp / ((long double)r * (long double)t));
    }
  }
  // v0.4 tables: Verblunsky tails + Cohn-Kumar energy-LP bank
  if(2*t >= 62) vb_on = 0;
  // L^i exactly while it stays below 1e34 (0 = unavailable -> moment bounds switch off there)
  ipowL_[0]=1;
  for(int i=1;i<64;i++){
    long double nx = (long double)ipowL_[i-1]*(long double)L;
    ipowL_[i] = (ipowL_[i-1] != 0 && nx < 1e34L) ? ipowL_[i-1]*(__int128)L : 0;
  }
  vb_base_ = 2.0*t*log(2.0*t);
  for(int dl=0;dl<2;dl++) for(int ia=0;ia<2;ia++){
    double acc = (dl + ia) * log(2.0);           // j = 2t-1 : alpha = -1
    for(int j=2*t-2;j>=0;j--){
      double w = (double)(2*t-1-j);
      double p = w + ia + ((dl && (j&1)) ? 1.0 : 0.0);   // exponent of (1-alpha)
      double q = w + ((dl && !(j&1)) ? 1.0 : 0.0);       // exponent of (1+alpha)
      acc += p*log(2.0*p/(p+q)) + q*log(2.0*q/(p+q));
      if(j < 64) vb_tail_[dl][ia][j] = acc;
    }
  }
  if(vb_on && mode!=MODE_RAW){
    int N = 2*t;
    const long double PI_L = 3.14159265358979323846264338327950288L;
    int isA = (mode==MODE_A0 || mode==MODE_A1 || mode==MODE_A1B0);
    int dl  = (mode==MODE_A1 || mode==MODE_B1 || mode==MODE_A1B0);
    // ---- variants ----
    ck_nvar = 0;
    #define ADD_SITE(v,TH,MU,QQ) do{ ck_sites_[v][ck_nsites_[v]].th=(TH); ck_sites_[v][ck_nsites_[v]].mult=(MU); \
                                     ck_sites_[v][ck_nsites_[v]].q=(QQ); ck_nsites_[v]++; }while(0)
    if(!smode){
      ck_nsites_[0] = 0; ck_nvar = 1;                       // variant 0: plain Delta_z
      if(mode!=MODE_B0){                                    // variant 1: charges 1/2 at -1 (delta), +1 (is_A)
        ck_nsites_[1] = 0;
        if(dl)  ADD_SITE(1, PI_L, 1, 0.5);
        if(isA) ADD_SITE(1, 0.0L, 1, 0.5);
        ck_nvar = 2;
      }
    } else {
      // S-mode: cyclotomic data
      sm_tfull = t; sm_e1S = 0; sm_hS0 = 1.0; sm_hS4 = 1.0;
      long double thF[8][16]; int nthF[8];
      for(int i=0;i<sm_nF;i++){
        int m = sm_F_[i]; nthF[i] = 0; sm_FinS_[i] = 0;
        for(int j=0;j<sm_nS;j++) if(sm_S_[j]==m) sm_FinS_[i] = 1;
        for(int j=1; 2*j<m; j++){
          int a=j, b=m; while(b){ int r=a%b; a=b; b=r; }
          if(a==1 && nthF[i]<16) thF[i][nthF[i]++] = 2.0L*PI_L*j/m;
        }
        sm_ny_[i] = nthF[i]; sm_e_[i] = 2*nthF[i];
        long double ys = 0.0L, p0 = 1.0L, p4 = 1.0L;
        for(int j=0;j<nthF[i];j++){
          long double yv = 2.0L + 2.0L*cosl(thF[i][j]);
          sm_yw_[i][j] = (double)yv; ys += yv; p0 *= yv; p4 *= (4.0L - yv);
        }
        sm_rhomin_[i] = -(double)sm_e_[i]*logL;
        if(sm_FinS_[i]){
          sm_tfull += nthF[i]; sm_e1S += (long long)llroundl(ys);
          sm_hS0 *= (double)roundl(p0); sm_hS4 *= (double)roundl(p4);
        }
      }
      sm_dfull = 2*sm_tfull + sm_delta + (sm_isA ? 3 : 2);
      sm_remc = -(double)(sm_dfull + N)*logL;
      sm_cm1 = (sm_isA ? 2.0 : 1.0)*sm_hS0;     // |D'(-1)| = cm1 * |Q_rem(0)|
      sm_cp1 = (sm_delta ? 2.0 : 1.0)*sm_hS4;   // |D'(+1)| = cp1 * |Q_rem(4)|
      // C_g and a_g for g in S
      for(int i=0;i<sm_nF;i++) if(sm_FinS_[i]){
        long double lc = 0.0L;
        for(int j=0;j<nthF[i];j++){
          long double th = thF[i][j];
          // one conjugate pair w = e^{+-i th}: |w-1| = 2 sin(th/2), |w+1| = 2 cos(th/2), |w - wbar| = 2 sin th
          long double lw = (sm_isA ? logl(2.0L*sinl(th/2)) : 0.0L) + (sm_delta ? logl(2.0L*cosl(th/2)) : 0.0L)
                         + logl(2.0L*sinl(th));
          for(int i2=0;i2<sm_nF;i2++) if(sm_FinS_[i2]) for(int j2=0;j2<nthF[i2];j2++){
            if(i2==i && j2==j) continue;
            long double t2 = thF[i2][j2];
            // |w - w'| |w - w'bar| = |2 cos th - 2 cos t2|
            lw += logl(fabsl(2.0L*cosl(th) - 2.0L*cosl(t2)));
          }
          lc += 2.0L*lw;   // both conjugates
        }
        sm_a_[i] = (double)((long double)sm_e_[i] * expl(-lc/sm_e_[i]) / (long double)L);
      }
      // variant 0: base (1/2 at +-1 as per mode, 1/2 on W_S)
      ck_nsites_[0] = 0;
      if(sm_delta) ADD_SITE(0, PI_L, 1, 0.5);
      if(sm_isA)   ADD_SITE(0, 0.0L, 1, 0.5);
      for(int i=0;i<sm_nF;i++) if(sm_FinS_[i]) for(int j=0;j<nthF[i];j++) ADD_SITE(0, thF[i][j], 2, 0.5);
      ck_nvar = 1;
      sm_vns = -1;
      if(sm_delta || sm_isA){                               // variant: charges on W_S only
        sm_vns = ck_nvar; ck_nsites_[sm_vns] = 0;
        for(int i=0;i<sm_nF;i++) if(sm_FinS_[i]) for(int j=0;j<nthF[i];j++) ADD_SITE(sm_vns, thF[i][j], 2, 0.5);
        ck_nvar++;
      }
      for(int i=0;i<sm_nF && ck_nvar<VMAX;i++){             // per F member: extra charge on W_g
        int v = ck_nvar++; sm_vF_[i] = v; ck_nsites_[v] = 0;
        if(sm_delta) ADD_SITE(v, PI_L, 1, 0.5);
        if(sm_isA)   ADD_SITE(v, 0.0L, 1, 0.5);
        for(int i2=0;i2<sm_nF;i2++){
          double q = (sm_FinS_[i2] ? 0.5 : 0.0) + ((i2==i) ? (sm_FinS_[i] ? 0.5 : sm_qF) : 0.0);
          if(q > 0.0) for(int j=0;j<nthF[i2];j++) ADD_SITE(v, thF[i2][j], 2, q);
        }
        sm_mult_[i] = sm_FinS_[i] ? 1.0 : 2.0*sm_qF;        // variant bounds s + mult * rho_g
      }
    }
    for(int v=0; v<ck_nvar; v++) for(int k=0;k<64;k++){
      long double o = 0.0L;
      for(int s=0;s<ck_nsites_[v];s++) o += (long double)ck_sites_[v][s].q * ck_sites_[v][s].mult * cosl(k*ck_sites_[v][s].th);
      ck_offt_[v][k] = (double)o;
    }
    // ---- bank ----
    int maxpts = 0;
    for(int v=0; v<ck_nvar; v++){ int p=0; for(int s=0;s<ck_nsites_[v];s++) p += ck_sites_[v][s].mult; if(p>maxpts) maxpts=p; }
    ck_nb = 0;
    int Mlo = (N < 3) ? 3 : N, Mhi = 3*(N + maxpts) + 2;
    if(Mhi > Mlo + CKB - 1) Mhi = Mlo + CKB - 1;
    for(int M=Mlo; M<=Mhi && ck_nb<CKB; M += (M < Mlo+8 ? 1 : (M < 2*Mlo ? 2 : 4))){
      // G_k = sum_{m=1}^{M-1} cos(2 pi k m / M) log(2 sin(pi m / M)),  k = 1..M-1
      long double lg[512], G1 = 0.0L, kap[512], kap0, v0;
      if(M > 500) break;
      for(int m=1;m<M;m++) lg[m] = logl(2.0L*sinl(PI_L*m/M));
      for(int m=1;m<M;m++) G1 += cosl(2.0L*PI_L*m/M)*lg[m];
      v0 = 1.0L - 0.5L*M - G1;                      // K_M(0)
      kap0 = (v0 + logl((long double)M)) / M;
      int okb = 1;
      for(int k=1;k<M;k++){
        long double Gk = 0.0L;
        for(int m=1;m<M;m++) Gk += cosl(2.0L*PI_L*((long long)k*m % M)/M)*lg[m];
        kap[k] = 2.0L/((long double)M*M) * ((M-k)*(Gk + v0) + k - 0.5L*M);
        if(kap[k] > 1e-13L) okb = 0;                // must be <= 0 (Cohn-Kumar positive-definiteness)
        if(kap[k] > 0.0L) kap[k] = 0.0L;
      }
      if(!okb) continue;
      for(int k=0;k<64;k++) ck_kap_T_[k][ck_nb] = (k>=1 && k<M) ? (double)kap[k] : 0.0;
      ck_kap0_[ck_nb] = (double)kap0; ck_v0_[ck_nb] = (double)v0;
      for(int vv=0; vv<ck_nvar; vv++){
        // expand sites into points
        long double pth[80]; double pq[80]; int np = 0;
        for(int s=0;s<ck_nsites_[vv];s++){
          pth[np] = ck_sites_[vv][s].th; pq[np++] = ck_sites_[vv][s].q;
          if(ck_sites_[vv][s].mult == 2){ pth[np] = -ck_sites_[vv][s].th; pq[np++] = ck_sites_[vv][s].q; }
        }
        long double sq = 0.0L, sq2 = 0.0L, cross = 0.0L;
        for(int a=0;a<np;a++){ sq += pq[a]; sq2 += (long double)pq[a]*pq[a]; }
        for(int a=0;a<np;a++) for(int b=0;b<np;b++) if(a!=b){
          long double ph = pth[a] - pth[b], Kv = kap0;
          for(int k=1;k<M;k++) Kv += kap[k]*cosl(k*ph);
          cross += (long double)pq[a]*pq[b]*Kv;
        }
        long double Nq = N + sq;
        ck_const_[vv][ck_nb] = (double)(kap0*Nq*Nq - (N + sq2)*v0 - cross);
        ck_s_[vv][0][ck_nb] = 0.0;
      }
      if(!smode && M==N && ck_nb==0 && ck_nvar==2){ ed_p0=(double)kap0; ed_v0=(double)v0; ed_init(N); }
      ck_M_[ck_nb] = M;
      ck_nb++;
    }
    if(ck_nb == 0){ vb_on = 0; if(smode){ fprintf(stderr,"S-mode needs the energy bank\n"); return 2; } }
    // tail-penalty member: M ~ 2N (any bank member gives a valid bound; one is enough in practice)
    tp_nm = 0;
    { // B5: bank is sparse (M step 1/2/4); select by actual M closest to 2N.
      int idx = 0;
      for(int i=1;i<ck_nb;i++)
        if(abs(ck_M_[i] - 2*N) < abs(ck_M_[idx] - 2*N)) idx = i;
      if(ck_nb > 0) tp_mem_[tp_nm++] = idx;
      for(int q=0;q<tp_nm;q++) for(int k=0;k<64;k++){ double w=-ck_kap_T_[k][tp_mem_[q]]; tp_sw_[q][k] = (w > 1e-300) ? sqrtl((long double)w) : 0.0L; }
    }
    lpd_[0]=1.0; for(int i=1;i<64;i++) lpd_[i]=lpd_[i-1]*(double)L;
    for(int i=0;i<64;i++){ ipowL_ld_[i] = ipowL_[i] ? i128_ld(ipowL_[i]) : 0.0L; inv_ipowL_[i] = ipowL_[i] ? (1.0L / ipowL_ld_[i]) : 0.0L; }
    for(int j=0;j<64;j++) tp_B_[j] = (j <= 2*t) ? (long double)L*(long double)binom_[2*t][j] : 0.0L;
  }
  if(a6c_on && !a6c_bank_init()){
    fprintf(stderr,"ENUM_Q_ELBOWROOM_CERT=1 failed a6c_bank_init\n");
    return 2;
  }
  if(a6c_on && !a6c_astra_table_init()){
    fprintf(stderr,"ENUM_Q_ELBOWROOM_CERT=1 failed a6c_astra_table_init\n");
    return 2;
  }

  // Elementary AM-GM lower bound on E1: sum y_j >= t * (q_floor / L)^(1/t)
  double base_q_floor = par_B0 ? 2.0 : 1.0;
  long long e1_amgm_base = (long long)ceil((double)t * L * pow(base_q_floor / L, 1.0 / t) - 1e-9);
  if(e1_amgm_base < 1) e1_amgm_base = 1;
  long long e1_start = (elo[1] > e1_amgm_base) ? elo[1] : e1_amgm_base;

  for(long long E1=e1_start; (double)E1/L < ceiling-1e-12 && (!ehi[1]||E1<=ehi[1]); E1++){
    if(timed_out) break;
    if(resuming && E1 < resume_in[1]) continue;
    if(resuming && (E1 > resume_in[1] || resume_in_len == 1)) resuming = 0;
    double S=(double)E1/L;
    if(S>=4.0*t) break;
    E_[1]=E1;
    force_q1_zero = 0;   // per E_1 slice; set again below only if the Phi_3 test fires
    EW_[1]=(__int128)4*t*L - (__int128)E1;
    AU_[1]=(__int128)E1 - (__int128)2*t*L; // a_1(u) = -T = e_1(y) - 2t
    if(__builtin_expect(a6c_on,0)){
      __int128 ew1_chk = 0;
      a6c_slice_init(E1);
      if(a6c_ew_checked(1, 0, 1, E1, &ew1_chk)) EW_[1] = ew1_chk;
    }

    cur_q0_floor = base_q_floor;
    cur_q4_floor = base_q_floor;
    int root_mask = ALIVE_BOTH;
    if(mode!=MODE_RAW){
      int is_A = (mode==MODE_A0 || mode==MODE_A1 || mode==MODE_A1B0);
      int delta = (mode==MODE_A1 || mode==MODE_B1 || mode==MODE_A1B0) ? 1 : 0;
      // a_1 of the FULL polynomial (S-mode: Q = h_S Q_rem, t_full = t + deg h_S, E1_full = E1 + L e1(h_S))
      long long a1 = smode ? (2LL*sm_tfull*L - (E1 + (long long)L*sm_e1S) + (delta ? L : 0))
                           : (2LL*t*L - E1 + (delta ? L : 0));
      cur_F0 = 2.0*(double)a1/((double)L*L) - (is_A ? 2.0*(trace_k+1) : 2.0*trace_k)/L - 1.0;
      if(cur_F0 <= 0.0) continue;
      // Exact F0-coupled integer floors on |Q(0)| and |Q(4)| from extra_min < F0:
      if(smode){
        // residue at -1 is 1/(cm1 |Q_rem(0)|) < F0, residue at +1 is 1/(cp1 |Q_rem(4)|) < F0
        if(sm_delta){ double q0f = floor(1.0/(sm_cm1*cur_F0*(1.0+1e-9))) + 1.0; if(q0f > cur_q0_floor) cur_q0_floor = q0f; }
        if(sm_isA){   double q4f = floor(1.0/(sm_cp1*cur_F0*(1.0+1e-9))) + 1.0; if(q4f > cur_q4_floor) cur_q4_floor = q4f; }
      } else if(mode==MODE_B1){
        double q0f = floor(1.0 / (cur_F0 * (1.0 + 1e-9))) + 1.0;
        if(q0f > cur_q0_floor) cur_q0_floor = q0f;
      } else if(mode==MODE_A0){
        double q4f = floor(1.0 / (cur_F0 * (1.0 + 1e-9))) + 1.0;
        if(q4f > cur_q4_floor) cur_q4_floor = q4f;
      } else if(mode==MODE_A1){
        double qf = floor(0.5 / (cur_F0 * (1.0 + 1e-9))) + 1.0;
        if(qf > cur_q0_floor) cur_q0_floor = qf;
        if(qf > cur_q4_floor) cur_q4_floor = qf;
      } else if(mode==MODE_A1B0){
        // Safe for BOTH A1 (0.5/Q < F0) and B0 (Q >= 2): take min(A1_floor, 2)
        double qfA = floor(0.5 / (cur_F0 * (1.0 + 1e-9))) + 1.0;
        cur_qfA = qfA;
        double qf = fmin(qfA, 2.0);
        if(qf > cur_q0_floor) cur_q0_floor = qf;
        if(qf > cur_q4_floor) cur_q4_floor = qf;
      }
      // Re-check AM-GM E1 and EW1 with tightened cur_q0_floor / cur_q4_floor
      if(a1b0_alive_on){
        long long e1_min_A1 = (long long)ceil((double)t * L * pow(cur_qfA / L, 1.0 / t) - 1e-9);
        long long e1_min_B0 = (long long)ceil((double)t * L * pow(2.0 / L, 1.0 / t) - 1e-9);
        if(E1 < e1_min_A1 || EW_[1] < e1_min_A1) root_mask &= ~ALIVE_A1;
        if(E1 < e1_min_B0 || EW_[1] < e1_min_B0) root_mask &= ~ALIVE_B0;
        if(root_mask == 0) continue;
        cur_q_lb_A1 = exp((log(cur_qfA) - logL) / (double)t);
        cur_q_lb_B0 = exp((log(2.0) - logL) / (double)t);
      } else {
        long long e1_min_f0 = (long long)ceil((double)t * L * pow(cur_q0_floor / L, 1.0 / t) - 1e-9);
        long long ew1_min_f0 = (long long)ceil((double)t * L * pow(cur_q4_floor / L, 1.0 / t) - 1e-9);
        if(E1 < e1_min_f0 || EW_[1] < ew1_min_f0) continue;
      }
      cur_q0_lb_term = exp((log(cur_q0_floor) - logL) / (double)t);
      cur_q4_lb_term = exp((log(cur_q4_floor) - logL) / (double)t);
    } else {
      if(EW_[1] < e1_amgm_base) continue;
    }

    if(vb_on && mode!=MODE_RAW){
      // level-0 / level-1 moment state: c_0 = 2t, Phi_0 = 1
      AZ_[0]=L; az_ld_[0]=(long double)L; SZ_[0]=(__int128)2*t; sz_ld_[0]=(long double)(2*t); vb_c_[0]=2.0L*t; vb_phi_[0][0]=1.0L; vb_beta_[0]=2.0L*t;
      vb_sD_[0]=vb_s0_[0]=vb_s4_[0]=0.0L; vb_ok_[0]=1; tz_ok_[0]=1;
      HZ_[0]=1; hzm_[0]=1.0; hz_ok_[0]=1; hz_ok_[1]=0;
      __int128 azb, sb;
      if(vb_prepare(1, E1, &azb, &sb)){
        vb_set_moment(1, E1, azb, sb);
        if(vb_levinson(1)){ vb_infeasible++; continue; }
        // minimal log D needed (extra >= 0 relaxation):  lb_pairs <= F0 (1+1e-6)
        int dead;
        if(smode){
          sm_sreq0 = sm_remc - 2.0*t*log(cur_F0*(1.0+1e-6)/(2.0*t));
          ci_nalt = 1; ci_n_[0] = 0;
          ci_v_[0][ci_n_[0]] = 0; ci_req_[0][ci_n_[0]++] = sm_sreq0;
          for(int i=0;i<sm_nF;i++){ ci_v_[0][ci_n_[0]] = sm_vF_[i]; ci_req_[0][ci_n_[0]++] = sm_sreq0 + sm_mult_[i]*sm_rhomin_[i]; }
          dead = 0;
          for(int v=0; v<ck_nvar; v++){
            double bv = ck_level(v, 1);
            for(int q=0;q<ci_n_[0];q++) if(ci_v_[0][q]==v && bv < ci_req_[0][q]) dead = 1;
          }
        } else {
          double reqA[2][2];   // [is_A][delta]
          for(int ia=0; ia<2; ia++) for(int dl=0; dl<2; dl++){
            int d = 2*t + dl + (ia ? 3 : 2);
            reqA[ia][dl] = -(double)(d + 2*t)*logL - 2.0*t*log(cur_F0*(1.0+1e-6)/(2.0*t));
            cur_reqA_[ia][dl] = reqA[ia][dl];
          }
          // level-1 energy prune: Q0_max, Q4_max unknown -> use variant bounds without extra
          double ck0 = ck_level(0, 1);
          double ck1 = (ck_nvar > 1) ? ck_level(1, 1) : ck0;
          ci_nalt = 1; ci_n_[0] = 1; ci_n_[1] = 1;
          if(__builtin_expect(a6c_on,0)){
            double u0_c = 0.0, u1_c = 0.0, r0_c = 0.0, r1_c = 0.0;
            if(mode==MODE_B0){
              ci_v_[0][0] = 0; ci_req_[0][0] = reqA[0][0];
              int ok0 = a6c_ck_level(0, 1, 0, 0, &u0_c);
              int gr0 = a6c_get_req0_lo(0, 0, &r0_c);
              if(ok0 && gr0 && u0_c < r0_c){ dead = 1; a6c_e4_prunes++; }
              else { dead = 0; if(!ok0 || !gr0) a6c_e4_guard++; }
            } else if(mode==MODE_A1B0){
              ci_nalt = 2;
              ci_v_[0][0] = 1; ci_req_[0][0] = reqA[1][1];
              ci_v_[1][0] = 0; ci_req_[1][0] = reqA[0][0];
              int ok0 = a6c_ck_level(0, 1, 0, 0, &u0_c);
              int ok1 = a6c_ck_level(1, 1, 1, 1, &u1_c);
              int gr0 = a6c_get_req0_lo(0, 0, &r0_c);
              int gr1 = a6c_get_req0_lo(1, 1, &r1_c);
              int deadA = (ok1 && gr1 && u1_c < r1_c);
              int deadB = (ok0 && gr0 && u0_c < r0_c);
              if(!ok0 || !ok1 || !gr0 || !gr1) a6c_e4_guard++;
              if(a1b0_alive_on){
                if(deadA) root_mask &= ~ALIVE_A1;
                if(deadB) root_mask &= ~ALIVE_B0;
                dead = (root_mask == 0);
              } else {
                dead = deadA && deadB;
              }
              if(dead) a6c_e4_prunes++;
            } else {
              int ia = (mode==MODE_A0 || mode==MODE_A1), dl = (mode==MODE_A1 || mode==MODE_B1);
              ci_v_[0][0] = 1; ci_req_[0][0] = reqA[ia][dl];
              int ok1 = a6c_ck_level(1, 1, dl, ia, &u1_c);
              int ok0 = a6c_ck_level(0, 1, 0, 0, &u0_c);
              int gr1 = a6c_get_req0_lo(ia, dl, &r1_c);
              if(ok1 && gr1 && u1_c < r1_c){ dead = 1; a6c_e4_prunes++; }
              else { dead = 0; if(!ok1 || !ok0 || !gr1) a6c_e4_guard++; }
            }
          } else if(mode==MODE_B0){ ci_v_[0][0] = 0; ci_req_[0][0] = reqA[0][0]; dead = (ck0 < reqA[0][0]); }
          else if(mode==MODE_A1B0){
            ci_nalt = 2;
            ci_v_[0][0] = 1; ci_req_[0][0] = reqA[1][1];
            ci_v_[1][0] = 0; ci_req_[1][0] = reqA[0][0];
            if(a1b0_alive_on){
              if(ck1 < reqA[1][1]) root_mask &= ~ALIVE_A1;
              if(ck0 < reqA[0][0]) root_mask &= ~ALIVE_B0;
              dead = (root_mask == 0);
            } else {
              dead = (ck1 < reqA[1][1]) && (ck0 < reqA[0][0]);
            }
          } else {
            int ia = (mode==MODE_A0 || mode==MODE_A1), dl = (mode==MODE_A1 || mode==MODE_B1);
            ci_v_[0][0] = 1; ci_req_[0][0] = reqA[ia][dl]; dead = (ck1 < reqA[ia][dl]);
          }
        }
        if(dead){ vb_prunes++; continue; }
        force_q1_zero = 0;
        if(smode) cpa_on=0; else cpa_prepare(cur_F0);
#if CK_DUMP_A
        if(cpa_on) ck_dump_a();
#endif
        if(cpa_on && cpa_cut(1)) continue;
        if(ed_mode){
          ed_prepare(cur_F0);
          if(smode){ cp_mode=0; cpp_on=0; } else { cp_prepare(cur_F0); cpp_prepare(cur_F0); }
          if(__builtin_expect(a6c_on,0)) a6c_m3_prepare_slice();
          if(cpp_on) cpp_step(1);
          { long long ed_before = ed_hits[1];
            if(__builtin_expect(a6c_on,0)){
              if(cp_mode && a6c_cp_cut(1)) continue;
              if(samp_on && cp_mode && a6c_cp_cert_mask[1]==0) samp_root_hits |= 1<<SH_CUBE;
              if(a6c_ed_cut(1)) continue;
              if(samp_on && ed_hits[1] > ed_before) samp_root_hits |= 1<<SH_ED;
            } else {
              if(cp_mode && cp_cut(1)) continue;
              if(samp_on && cp_mode && cp_mask[1]==0) samp_root_hits |= 1<<SH_CUBE;
              if(ed_cut(1)) continue;
              if(samp_on && ed_hits[1] > ed_before) samp_root_hits |= 1<<SH_ED;
            }
          }
          if(__builtin_expect(a6c_on,0)){
            if(a6c_phi3_forces_q1_zero()){ force_q1_zero = 1; a6c_phi3_forced++; phi3_forced_e1++; }
          } else if(phi3_forces_q1_zero((double)vb_c_[1], cur_F0)){ force_q1_zero = 1; phi3_forced_e1++; }
        }
        if(t >= 4){ if(__builtin_expect(a6c_on,0)) a6c_hz_extend(1); else hz_extend(1); }
      } else { vb_ok_[1] = 0; tz_ok_[1] = 0; cpp_on = 0; cpa_on = 0; }
    }
    double g[2]={(double)t,-S}; double roots[1]={S/t};
    if(roots[0]>=4.0) continue;
    if(samp_on){
      samp_done = 1;
      for(int path=0; path<samp_paths; path++){
        for(int i=0;i<64;i++) samp_b[i]=0;
        samp_b[1]=1; samp_leaf=0;
        for(int i=0;i<SH_N;i++){ samp_hit[i] = (samp_root_hits>>i & 1) ? 1 : 0;
                                 samp_eval_ns[i]=0; samp_eval_calls[i]=0; }
        if(t==1){ samp_b[1]=1; samp_leaf=1; }
        else rec(1,g,roots,root_mask);
        printf("PATH");
        for(int i=1;i<=t;i++) printf(" %lld", samp_b[i]);
        printf(" leaf=%d hit_cube=%d hit_ed=%d eval_ns_cube=%lld eval_ns_ed=%lld "
               "eval_calls_cube=%lld eval_calls_ed=%lld\n",
               samp_leaf, samp_hit[SH_CUBE], samp_hit[SH_ED],
               samp_eval_ns[SH_CUBE], samp_eval_ns[SH_ED],
               samp_eval_calls[SH_CUBE], samp_eval_calls[SH_ED]);
      }
      fflush(stdout);
    } else {
      if(a1b0_alive_on && root_mask != ALIVE_BOTH && !resuming){
        if(root_mask == ALIVE_B0) a1b0_drop_a1++;
        else if(root_mask == ALIVE_A1) a1b0_drop_b0++;
      }
      rec(1,g,roots,root_mask);
    }
  }
  if(samp_on && !samp_done){
    // The E1 slice was pruned before level 1: every path is empty.
    for(int path=0; path<samp_paths; path++){
      printf("PATH");
      for(int i=1;i<=t;i++) printf(" 0");
      printf(" leaf=0 hit_cube=%d hit_ed=%d eval_ns_cube=0 eval_ns_ed=0 "
             "eval_calls_cube=0 eval_calls_ed=0\n",
             (samp_root_hits>>SH_CUBE & 1) ? 1 : 0,
             (samp_root_hits>>SH_ED & 1) ? 1 : 0);
    }
    fflush(stdout);
  }
  long long tot=0; for(int k=1;k<=t;k++) tot+=nodes[k];
  fprintf(stderr,"t=%d L=%d ceiling=%.6f mode=%d solutions=%lld nodes_total=%lld elapsed=%lld nodes:",t,L,ceiling,mode,solutions,tot,(long long)(time(NULL)-start_time));
  for(int k=1;k<=t;k++) fprintf(stderr," %lld",nodes[k]);
  fprintf(stderr," npre=%d",npre);
  if(vb_on && mode!=MODE_RAW) fprintf(stderr," vb_prunes=%lld vb_infeasible=%lld ck_range_cut=%lld bank=%d",vb_prunes,vb_infeasible,ck_range_cut,ck_nb);
  if(tz_exact_on && vb_on && mode!=MODE_RAW) fprintf(stderr," tz_exact=1 tz_exact_calls=%lld tz_exact_confirm=%lld tz_exact_keep=%lld tz_exact_nonneg=%lld tz_exact_guard=%lld tz_exact_mismatch=%lld",tz_exact_calls,tz_exact_confirm,tz_exact_keep,tz_exact_nonneg,tz_exact_guard,tz_exact_mismatch);
  if(a6c_on) fprintf(stderr," a6c_mode=1 a6c_vb_prep=%lld a6c_tp_prep=%lld a6c_lat_calls=%lld a6c_lat_rem_alive=%lld a6c_lat_rem_dead=%lld a6c_lat_rem_preneg=%lld a6c_lat_rem_und=%lld a6c_a8_calls=%lld a6c_a8_g1_ok=%lld a6c_a8_g1_ovf=%lld a6c_a8_horner_ok=%lld a6c_a8_horner_ovf=%lld a6c_a8_horner_mismatch=%lld a6c_e4_prunes=%lld a6c_e4_extra_dead=%lld a6c_e4_guard=%lld a6c_e5_cuts=%lld a6c_e5_guard=%lld a6c_slice_guard=%lld a6c_m1_prunes=%lld a6c_m1_guard=%lld a6c_m1_budget_hits=%lld a6c_m1_iv_fallback=%lld a6c_m1_psd_calls=%lld a6c_m1_psd_cuts=%lld a6c_m1_exact_steps=%lld",a6c_vb_prep,a6c_tp_prep,a6c_lat_calls,a6c_lat_rem_alive,a6c_lat_rem_dead,a6c_lat_rem_preneg,a6c_lat_rem_und,a6c_a8_calls,a6c_a8_g1_ok,a6c_a8_g1_ovf,a6c_a8_horner_ok,a6c_a8_horner_ovf,a6c_a8_horner_mismatch,a6c_e4_prunes,a6c_e4_extra_dead,a6c_e4_guard,a6c_e5_cuts,a6c_e5_guard,a6c_slice_guard,a6c_m1_prunes,a6c_m1_guard,a6c_m1_budget_hits,a6c_m1_iv_fallback,a6c_m1_psd_calls,a6c_m1_psd_cuts,a6c_m1_exact_steps);
#ifdef A6C_PROF
  if(a6c_on) fprintf(stderr," a6c_calls_i128=%lld",a6c_calls_i128);
#endif
  if(a6c_on){ a6c_t_print_stats(); a6c_l_print_stats(); a6c_b_print_stats(); }
  if(lf_on && mode!=MODE_RAW && !smode) fprintf(stderr," leaf_factored_rejects=%lld",lf_rejects);
  if(astra_on && mode!=MODE_RAW && !smode) fprintf(stderr," astra_calls=%lld astra_prunes=%lld astra_bhits=%lld",astra_calls,astra_prunes,astra_budget_hits);
  if(lf_exact_on && mode!=MODE_RAW && (smode || lf_on)) fprintf(stderr," lf_exact=1 lf_exact_proposed=%lld lf_exact_confirmed=%lld lf_exact_refused=%lld lf_exact_undecided=%lld lf_exact_guard=%lld lf_exact_table_diff=%d",lfx_proposed,lfx_confirmed,lfx_refused,lfx_undecided,lfx_guard,lfx_table_diff());
  if(lf_exact_on && smode) fprintf(stderr," lf_exact_div=%lld",lfx_div);
  if(cp_used){ long long cp_tot=0; for(int n=1;n<t;n++) cp_tot+=cp_hits[n];
    fprintf(stderr," cube_pair_mode=%d cube_pair_cuts=%lld",cp_used,cp_tot); }
  for(int n=1;n<t;n++) if(cp_hits[n]) fprintf(stderr," cube_pair_%d=%lld",n,cp_hits[n]);
  if(cpp_used){
    fprintf(stderr," cp_probe_mode=1 cp_probe_m2=%d",ck_M_[cpp_mem[1]]);
    for(int T=0;T<3;T++){
      long long h=0, s=0;
      for(int n=1;n<=t;n++){ h+=cpp_hits[T][n]; s+=cpp_shadow[T][n]; }
      fprintf(stderr," cp_probe_hits%d=%lld cp_probe_shadow%d=%lld",T,h,T,s);
    }
    for(int T=0;T<3;T++) for(int n=1;n<=t;n++){
      if(cpp_hits[T][n]) fprintf(stderr," cp_probe_hits%d_%d=%lld",T,n,cpp_hits[T][n]);
      if(cpp_shadow[T][n]) fprintf(stderr," cp_probe_shadow%d_%d=%lld",T,n,cpp_shadow[T][n]);
    }
  }
  if(cpa_used){
    long long h[CPA_NB]={0}, kl=0, sh=0, d0=0, d1=0;
    for(int n=1;n<=t;n++){
      for(int b=0;b<CPA_NB;b++) h[b]+=cpa_hits[b][n];
      kl+=cpa_kill[n]; sh+=cpa_shadow[n]; d0+=cpa_dead[0][n]; d1+=cpa_dead[1][n];
    }
    fprintf(stderr," cpa_mode=1");
    for(int b=0;b<CPA_NB;b++) if(cpa_all & (1<<b)) fprintf(stderr," cpa_hits_%s=%lld",cpa_name[b],h[b]);
    fprintf(stderr," cpa_kill=%lld cpa_shadow=%lld",kl,sh);
    if(mode==MODE_A1B0) fprintf(stderr," cpa_dead_a1=%lld cpa_dead_b0=%lld",d0,d1);
    for(int n=1;n<=t;n++){
      for(int b=0;b<CPA_NB;b++) if(cpa_hits[b][n]) fprintf(stderr," cpa_hits_%s_%d=%lld",cpa_name[b],n,cpa_hits[b][n]);
      if(cpa_kill[n]) fprintf(stderr," cpa_kill_%d=%lld",n,cpa_kill[n]);
      if(cpa_shadow[n]) fprintf(stderr," cpa_shadow_%d=%lld",n,cpa_shadow[n]);
      if(cpa_dead[0][n]) fprintf(stderr," cpa_dead_a1_%d=%lld",n,cpa_dead[0][n]);
      if(cpa_dead[1][n]) fprintf(stderr," cpa_dead_b0_%d=%lld",n,cpa_dead[1][n]);
    }
  }
  if(cpc_used){
    long long ct=0; for(int n=1;n<t;n++) ct+=cpc_cuts[n];
    fprintf(stderr," cpc_mode=1 cpc_cuts=%lld cpc_cert_fail=%lld cpc_ovf=%lld cpc_ovf_nodes=%lld cpc_fp_unsupported=%lld",
            ct,cpc_cert_fail,cpc_ovf,cpc_ovf_nodes,cpc_fp_unsupported);
    for(int n=1;n<t;n++) if(cpc_cuts[n]) fprintf(stderr," cpc_cuts_%d=%lld",n,cpc_cuts[n]);
  }
  if(a1b0_alive_on) fprintf(stderr," a1b0_alive_mode=1 a1b0_drop_a1=%lld a1b0_drop_b0=%lld a1b0_nodes_both=%lld a1b0_nodes_a1=%lld a1b0_nodes_b0=%lld a1b0_par_b0_cuts=%lld",a1b0_drop_a1,a1b0_drop_b0,a1b0_nodes_both,a1b0_nodes_a1,a1b0_nodes_b0,a1b0_par_b0_cuts);
  if(ed_mode){ long long ed_tot=0; for(int n=1;n<t;n++) ed_tot+=ed_hits[n]; fprintf(stderr," ed_prunes=%lld phi3_forced_e1=%lld",ed_tot,phi3_forced_e1); }
  if(tp_on && vb_on && mode!=MODE_RAW && !smode) fprintf(stderr," tail_nodes=%lld tail_prunes=%lld ep_prunes=%lld lat_prunes=%lld lat_quad=%lld",tp_nodes,tp_prunes,ep_prunes,lat_prunes,lat_quad_prunes);
  if(ep_fast_accept || ep_fast_fallback) fprintf(stderr," ep_fast_accept=%lld ep_fast_fallback=%lld",ep_fast_accept,ep_fast_fallback);
  if(smode) fprintf(stderr," smode nS=%d nF=%d t_full=%d sm_prunes=%lld sm_leaf_rej=%lld",sm_nS,sm_nF,sm_tfull,sm_prunes,sm_leaf_rej);
  if(mode!=MODE_RAW && !smode) fprintf(stderr," leaf_cert_calls=%lld leaf_cert_none=%lld leaf_cert_overturned=%lld",leaf_cert_calls,leaf_cert_none,leaf_cert_overturned);
  fprintf(stderr," nodes_owned:");
  for(int k=1;k<=t;k++) fprintf(stderr," %lld",nodes_own[k]);
  A6C_PROF_PRINT();
  fprintf(stderr,"\n");
  if(timed_out && resume_out_len > 0){
    fprintf(stderr,"RESUME_CURSOR");
    for(int i=1;i<=resume_out_len;i++) fprintf(stderr," %lld",resume_out[i]);
    fprintf(stderr,"\n");
  }
  return 0;
}

#ifdef LEAF_DISC_SELFTEST
// Test driver for leaf_ld_certified: each stdin line "c_0 c_1 ... c_d" (integers, leading coefficient
// first, 1 <= c_0 < 2^31, |c_i| < 2^62) is read as Q with t = d, L = c_0, E_i = (-1)^i c_i. Prints the
// certified bound with %.17g, or NONE. The search driver above is compiled but not used.
#undef main
int main(void){
  static char buf[1 << 16];
  leaf_disc_init();
  while(fgets(buf, sizeof buf, stdin)){
    long long c[70]; int nc = 0; char *p = buf, *e;
    for(;;){
      long long v = strtoll(p, &e, 10);
      if(e == p) break;
      if(nc < 70) c[nc] = v;
      nc++; p = e;
    }
    if(nc == 0) continue;
    if(nc < 2 || nc > 64 || c[0] < 1 || c[0] > 2147483647LL){ printf("ERROR\n"); continue; }
    t = nc - 1; L = (int)c[0]; E_[0] = L;
    for(int i=1;i<=t;i++) E_[i] = (i & 1) ? -c[i] : c[i];
    double x;
    if(leaf_ld_certified(&x)) printf("%.17g\n", x); else printf("NONE\n");
  }
  return 0;
}
#endif
