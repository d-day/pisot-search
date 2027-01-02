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
//   ENUM_Q_TZ_EXACT=1      (off by default) certifies ONE decision: the direct power-sum infeasibility
//                          test in vb_levinson (om < -1e-9). That rejection must be confirmed by an exact
//                          integer certificate (tz_exact_infeasible; docs/reviews/elbowroom_A6_tz_exact_design.md);
//                          an unconfirmed one does not reject there. Every other float rejection, the
//                          Toeplitz product bounds included, is outside this switch. Stderr adds
//                          tz_exact_* counters.
//   ENUM_Q_EN_EXACT=1, ENUM_Q_TZP_EXACT=1, ENUM_Q_LAT_EXACT=1, ENUM_Q_AM_EXACT=1  (off by default)
//                          certified re-checks of the energy/tail, Toeplitz-product, lattice and
//                          moment-search rejections (docs/reviews/A6_fix_first_design.md). Stderr adds
//                          en_exact_*, tzp_exact_*, lat_exact_* and am_exact_* counters.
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
#include <stdint.h>
#ifdef __AVX2__
#include <immintrin.h>
#endif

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
    defined(CPC_TEST_STOP_AT) || defined(CPC_TEST_HOOKS) || defined(CK_DUMP_A) || defined(CK_DUMP_A_BUMP))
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

// Certified B1 cube-pair and endpoint-dual stay ON under ENUM_Q_ELBOWROOM_MARGINS=1 (pm_cp_step / pm_ed_check);
// these float routines run only when the switch is off (zero bypasses under pm_on).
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

// ---- A.6 "fix first" (issue #940, step 3): certified re-checks of the float circle-bound rejections ----
// docs/reviews/A6_fix_first_design.md. Four research switches, all off by default:
//   ENUM_Q_EN_EXACT=1    energy-bank and tail-penalty rejections   (elbowroom_A6_astra_review.md, finding 3)
//   ENUM_Q_TZP_EXACT=1   Toeplitz product rejections               (the open half of finding 1)
//   ENUM_Q_LAT_EXACT=1   lattice rejections, with the joint factor (finding 2); endpoint-first is refused
//   ENUM_Q_AM_EXACT=1    moment-search rejections (A6_903_906_astra_recheck.md): stand only when the
//                        certified energy and Toeplitz bounds prove the same case dead
// With a switch on, the float test only PROPOSES. The rejection stands when the same inequality is
// derived again from exact integers (E_h, L, binomials) with outward-rounded long double intervals and
// enclosed constants. Anything else keeps the node or the case (fail open) and counts why.
// No float table of the search enters a certified bound: ck_const_, ck_kap_T_, ck_s_, vb_c_, vb_phi_,
// cur_reqA_ and tp_p are used only to choose which bank member or which dual vector to try.
int en_exact_on=0, tzp_exact_on=0, lat_exact_on=0, am_exact_on=0;
static int a6x_on=0;                                   // any of the four
long long am_exact_calls=0, am_exact_confirm=0, am_exact_refuse=0, am_exact_guard=0;
static int a6_pt_on=0;                                 // en_exact_on || tzp_exact_on
static int a6_tail_on=0;                               // en_exact_on || lat_exact_on: keep the tail vectors
long long en_exact_calls=0, en_exact_confirm=0, en_exact_refuse=0, en_exact_guard=0;
long long en_pt_calls=0, en_pt_confirm=0, en_rng_calls=0, en_rng_confirm=0, en_tail_calls=0, en_tail_confirm=0;
long long en_exact_phi3_off=0;                         // E_1 slices where the Phi_3 forcing test was not run
long long tzp_exact_calls=0, tzp_exact_confirm=0, tzp_exact_refuse=0, tzp_exact_guard=0;
long long tzp_by_energy=0, tzp_by_split=0, tzp_by_joint=0;
long long lat_exact_calls=0, lat_exact_confirm=0, lat_exact_refuse=0, lat_exact_guard=0;
long long lat_exact_budget=0, lat_exact_ep_refuse=0, lat_exact_tail=0;
double lat_exact_gram_max=0.0;

// Closed intervals with long double end points. Every operation steps its end points outward by one
// unit in the last place. A correctly rounded result r of an exact value x satisfies
// pred(r) < x < succ(r) in every rounding mode, so the true value stays inside. Overflow gives an
// infinite or LDBL_MAX end point on the safe side. A NaN makes the interval "bad"; every decision is
// written as a comparison that is false for NaN, so a bad interval can only keep a node.
typedef struct { long double lo, hi; } iv_t;
// One representable long double step outward. Same values as nextafterl(x, -/+HUGE_VALL) (checked by
// analysis/test_elbowroom_margins.py on the bit patterns), without the libm call; elbowroom (A.6) calls
// these several hundred times per node. Only the x87 80-bit layout is done by hand; elsewhere libm.
#if defined(__x86_64__) && LDBL_MANT_DIG == 64 && !defined(EQ_NO_FAST_STEP)
typedef union { long double x; struct { unsigned long long m; unsigned short se; } b; } a6_ldbits_t;
static inline long double a6_step(long double x, int up){        // up: toward +inf, else toward -inf
  a6_ldbits_t u; u.x = x;
  int neg = (u.b.se >> 15) & 1, ex = u.b.se & 0x7fff;
  if(ex == 0x7fff){                                              // inf or NaN
    if(u.b.m != 0x8000000000000000ULL) return x;                 // NaN
    if(neg == !up) return x;                                     // -inf stepping down, +inf stepping up
    u.b.se = (unsigned short)((neg << 15) | 0x7ffe); u.b.m = ~0ULL; return u.x;   // +-LDBL_MAX
  }
  if(u.b.m == 0 && ex == 0){ u.b.m = 1; u.b.se = (unsigned short)(up ? 0 : 0x8000); return u.x; }   // +-0
  if(neg == !up){                                                // away from zero
    if(u.b.m == ~0ULL){ u.b.m = 0x8000000000000000ULL; ex++; }   // ex+1 == 0x7fff is +-inf, as nextafterl
    else { u.b.m++; if(ex == 0 && (u.b.m >> 63)) ex = 1; }
  } else {                                                       // toward zero
    if(u.b.m == 0x8000000000000000ULL && ex > 1){ u.b.m = ~0ULL; ex--; }
    else if(u.b.m == 0x8000000000000000ULL && ex == 1){ u.b.m = 0x7fffffffffffffffULL; ex = 0; }
    else u.b.m--;
  }
  u.b.se = (unsigned short)((neg << 15) | ex);
  return u.x;
}
static inline long double a6_dn(long double x){ return a6_step(x, 0); }
static inline long double a6_up(long double x){ return a6_step(x, 1); }
#else
static inline long double a6_dn(long double x){ return nextafterl(x, -HUGE_VALL); }
static inline long double a6_up(long double x){ return nextafterl(x, HUGE_VALL); }
#endif
static inline iv_t iv_mk(long double lo, long double hi){ iv_t r; r.lo=lo; r.hi=hi; return r; }
static inline iv_t iv_pt(long double x){ return iv_mk(x, x); }              // an exactly known value
static inline iv_t iv_bad(void){ return iv_mk((long double)NAN, (long double)NAN); }
static inline int iv_ok(iv_t a){ return a.lo <= a.hi && a.lo >= -LDBL_MAX && a.hi <= LDBL_MAX; }
static inline iv_t iv_neg(iv_t a){ return iv_mk(-a.hi, -a.lo); }
static inline iv_t iv_add(iv_t a, iv_t b){ return iv_mk(a6_dn(a.lo+b.lo), a6_up(a.hi+b.hi)); }
static inline iv_t iv_sub(iv_t a, iv_t b){ return iv_mk(a6_dn(a.lo-b.hi), a6_up(a.hi-b.lo)); }
static inline iv_t iv_mul(iv_t a, iv_t b){
  long double p0=a.lo*b.lo, p1=a.lo*b.hi, p2=a.hi*b.lo, p3=a.hi*b.hi;
  if(!(p0==p0 && p1==p1 && p2==p2 && p3==p3)) return iv_bad();
  long double lo = p0, hi = p0;                              // registers, no array: this is the hottest routine
  if(p1<lo) lo=p1;
  if(p1>hi) hi=p1;
  if(p2<lo) lo=p2;
  if(p2>hi) hi=p2;
  if(p3<lo) lo=p3;
  if(p3>hi) hi=p3;
  return iv_mk(a6_dn(lo), a6_up(hi));
}
static inline iv_t iv_sqr(iv_t a){
  long double l=a.lo*a.lo, h=a.hi*a.hi, d;
  if(!(l==l && h==h)) return iv_bad();
  if(a.lo >= 0.0L){ d=a6_dn(l); return iv_mk(d<0.0L?0.0L:d, a6_up(h)); }
  if(a.hi <= 0.0L){ d=a6_dn(h); return iv_mk(d<0.0L?0.0L:d, a6_up(l)); }
  return iv_mk(0.0L, a6_up(l>h?l:h));
}
static inline iv_t iv_div_pos(iv_t a, iv_t b){             // b must be positive
  if(!(b.lo > 0.0L)) return iv_bad();
  long double lo = (a.lo >= 0.0L) ? a.lo/b.hi : a.lo/b.lo, hi = (a.hi >= 0.0L) ? a.hi/b.lo : a.hi/b.hi;
  if(!(lo==lo && hi==hi)) return iv_bad();
  return iv_mk(a6_dn(lo), a6_up(hi));
}
static inline long double iv_abs_lo(iv_t a){ return a.lo > 0.0L ? a.lo : (a.hi < 0.0L ? -a.hi : 0.0L); }
static inline long double iv_abs_hi(iv_t a){ long double x=-a.lo; return x > a.hi ? x : a.hi; }   // NaN if bad
static inline iv_t iv_sqrt_ld(iv_t a){
  if(!iv_ok(a) || !(a.lo >= 0.0L)) return iv_bad();
  long double lo = (a.lo == 0.0L) ? 0.0L : a6_dn(sqrtl(a.lo));
  if(lo < 0.0L) lo = 0.0L;
  long double hi = a6_up(sqrtl(a.hi));
  if(!(lo <= hi) || !(hi <= LDBL_MAX)) return iv_bad();
  return iv_mk(lo, hi);
}

// ---- Proven-margins binary64 outward interval arithmetic (ASTRA #1013 design, section 1) ----
// Every binary64 RN operation is widened by one representable step via checked IEEE-754 bit stepping
// (memcpy to uint64_t, handling signed zeros, subnormals, binades, infinities and NaNs).
// FP contraction is disabled across the binary64 interval routines so no hidden FMA changes rounding.
#if defined(__GNUC__) && !defined(__clang__)
#pragma GCC push_options
#pragma GCC optimize("fp-contract=off")
#endif
typedef struct { double lo, hi; } piv_t;
static inline double pm_step_d(double x, int up){
  uint64_t u;
  memcpy(&u, &x, sizeof u);
  uint64_t abs_u = u & 0x7fffffffffffffffULL;
  if(abs_u >= 0x7ff0000000000000ULL){
    if(abs_u > 0x7ff0000000000000ULL) return x;                 // NaN
    int neg = (int)(u >> 63);
    if(neg == !up) return x;                                    // -inf down, +inf up
    u = ((uint64_t)neg << 63) | 0x7fefffffffffffffULL;          // +-DBL_MAX
    memcpy(&x, &u, sizeof x);
    return x;
  }
  if(abs_u == 0){                                               // +-0.0
    u = up ? 1ULL : 0x8000000000000001ULL;
    memcpy(&x, &u, sizeof x);
    return x;
  }
  int neg = (int)(u >> 63);
  if(neg == !up) u++; else u--;
  memcpy(&x, &u, sizeof x);
  return x;
}
static inline double pm_dn(double x){ return pm_step_d(x, 0); }
static inline double pm_up(double x){ return pm_step_d(x, 1); }
static inline piv_t piv_mk(double lo, double hi){ piv_t r; r.lo = lo; r.hi = hi; return r; }
static inline piv_t piv_pt(double x){ return piv_mk(x, x); }
static inline piv_t piv_bad(void){ return piv_mk((double)NAN, (double)NAN); }
static inline int piv_ok(piv_t a){ return a.lo <= a.hi && a.lo >= -DBL_MAX && a.hi <= DBL_MAX; }
static inline piv_t piv_neg(piv_t a){ return piv_mk(-a.hi, -a.lo); }
static inline piv_t piv_add(piv_t a, piv_t b){
  if(!piv_ok(a) || !piv_ok(b)) return piv_bad();
  return piv_mk(pm_dn(a.lo + b.lo), pm_up(a.hi + b.hi));
}
static inline piv_t piv_sub(piv_t a, piv_t b){
  if(!piv_ok(a) || !piv_ok(b)) return piv_bad();
  return piv_mk(pm_dn(a.lo - b.hi), pm_up(a.hi - b.lo));
}
static inline piv_t piv_mul(piv_t a, piv_t b){
  if(!piv_ok(a) || !piv_ok(b)) return piv_bad();
  double p0 = a.lo * b.lo, p1 = a.lo * b.hi, p2 = a.hi * b.lo, p3 = a.hi * b.hi;
  if(!(p0 == p0 && p1 == p1 && p2 == p2 && p3 == p3)) return piv_bad();
  double lo = p0, hi = p0;
  if(p1 < lo) lo = p1;
  if(p1 > hi) hi = p1;
  if(p2 < lo) lo = p2;
  if(p2 > hi) hi = p2;
  if(p3 < lo) lo = p3;
  if(p3 > hi) hi = p3;
  return piv_mk(pm_dn(lo), pm_up(hi));
}
static inline piv_t piv_sqr(piv_t a){
  if(!piv_ok(a)) return piv_bad();
  double l = a.lo * a.lo, h = a.hi * a.hi;
  if(!(l == l && h == h)) return piv_bad();
  if(a.lo >= 0.0){ double d = pm_dn(l); return piv_mk(d < 0.0 ? 0.0 : d, pm_up(h)); }
  if(a.hi <= 0.0){ double d = pm_dn(h); return piv_mk(d < 0.0 ? 0.0 : d, pm_up(l)); }
  return piv_mk(0.0, pm_up(l > h ? l : h));
}
static inline piv_t piv_div_pos(piv_t a, piv_t b){
  if(!piv_ok(a) || !piv_ok(b) || !(b.lo > 0.0)) return piv_bad();
  double lo = (a.lo >= 0.0) ? a.lo / b.hi : a.lo / b.lo;
  double hi = (a.hi >= 0.0) ? a.hi / b.lo : a.hi / b.hi;
  if(!(lo == lo && hi == hi)) return piv_bad();
  return piv_mk(pm_dn(lo), pm_up(hi));
}
static inline piv_t piv_sqrt(piv_t a){
  if(!piv_ok(a) || !(a.lo >= 0.0)) return piv_bad();
  double lo = (a.lo == 0.0) ? 0.0 : pm_dn(sqrt(a.lo));
  if(lo < 0.0) lo = 0.0;
  double hi = pm_up(sqrt(a.hi));
  if(!(lo <= hi) || !(hi <= DBL_MAX)) return piv_bad();
  return piv_mk(lo, hi);
}
static inline double piv_abs_lo(piv_t a){
  if(!piv_ok(a)) return (double)NAN;
  return a.lo > 0.0 ? a.lo : (a.hi < 0.0 ? -a.hi : 0.0);
}
static inline double piv_abs_hi(piv_t a){
  if(!piv_ok(a)) return (double)NAN;
  double x = -a.lo;
  return x > a.hi ? x : a.hi;
}
static inline piv_t piv_from_iv(iv_t a){
  if(!iv_ok(a)) return piv_bad();
  double lo = (double)a.lo, hi = (double)a.hi;
  if(!(lo == lo && hi == hi)) return piv_bad();
  if((long double)lo > a.lo) lo = pm_dn(lo);
  if((long double)hi < a.hi) hi = pm_up(hi);
  if(!(lo <= hi) || !(lo >= -DBL_MAX) || !(hi <= DBL_MAX)) return piv_bad();
  return piv_mk(lo, hi);
}
static piv_t piv_i128(__int128 v){
  if(v >= -((__int128)1 << 53) && v <= ((__int128)1 << 53)) return piv_pt((double)(long long)v);
  int neg = v < 0;
  unsigned __int128 a = neg ? -(unsigned __int128)v : (unsigned __int128)v;
  piv_t s = piv_pt(0.0);
  for(int i=3; i>=0; i--){
    unsigned long piece = (unsigned long)((a >> (32*i)) & 0xffffffffu);
    if(piece) s = piv_add(s, piv_pt(ldexp((double)piece, 32*i)));
  }
  return neg ? piv_neg(s) : s;
}
// Checked integer ceil/floor intersected with a finite box [box_lo, box_hi] where |box| <= 2^52.
// Returns 1 with *lo_out <= *hi_out, 0 when the intersection is empty, -1 when invalid/unbounded.
static inline int pm_int_box(double rlo, double rhi, long long box_lo, long long box_hi,
                             long long *lo_out, long long *hi_out){
  if(!(rlo <= rhi) || !isfinite(rlo) || !isfinite(rhi) || box_lo > box_hi) return -1;
  if(box_lo < -(1LL << 52) || box_hi > (1LL << 52)) return -1;
  if(rhi < (double)box_lo || rlo > (double)box_hi) return 0;
  long long lo = box_lo, hi = box_hi;
  if(rlo > (double)box_lo){
    double c = ceil(rlo);
    if(!isfinite(c) || c > (double)box_hi) return 0;
    lo = (long long)c;
    while((double)lo < rlo && lo < box_hi) lo++;
    while(lo > box_lo && (double)(lo - 1) >= rlo) lo--;
  }
  if(rhi < (double)box_hi){
    double f = floor(rhi);
    if(!isfinite(f) || f < (double)box_lo) return 0;
    hi = (long long)f;
    while((double)hi > rhi && hi > box_lo) hi--;
    while(hi < box_hi && (double)(hi + 1) <= rhi) hi++;
  }
  if(lo > hi) return 0;
  *lo_out = lo; *hi_out = hi;
  return 1;
}
// Normalized positive mantissa*2^e for overflow-free determinant comparisons (ASTRA section 3 & 7).
typedef struct { double m; int e; int ok; } pm_norm_t;
static inline pm_norm_t pm_norm_bad(void){ pm_norm_t r = {0.0, 0, 0}; return r; }
static inline pm_norm_t pm_norm_d(double x){
  if(!(x > 0.0) || !(x <= DBL_MAX)) return pm_norm_bad();
  int e; double m = frexp(x, &e);
  pm_norm_t r = {m, e, 1};
  return r;
}
static inline pm_norm_t pm_norm_mul_up(pm_norm_t a, pm_norm_t b){
  if(!a.ok || !b.ok) return pm_norm_bad();
  double p = pm_up(a.m * b.m);
  if(!(p > 0.0) || !(p <= DBL_MAX)) return pm_norm_bad();
  int de; double m = frexp(p, &de);
  long long ne = (long long)a.e + (long long)b.e + (long long)de;
  if(ne > 1000000LL || ne < -1000000LL) return pm_norm_bad();
  pm_norm_t r = {m, (int)ne, 1};
  return r;
}
static inline pm_norm_t pm_norm_mul_dn(pm_norm_t a, pm_norm_t b){
  if(!a.ok || !b.ok) return pm_norm_bad();
  double p = pm_dn(a.m * b.m);
  if(!(p > 0.0) || !(p <= DBL_MAX)) return pm_norm_bad();
  int de; double m = frexp(p, &de);
  long long ne = (long long)a.e + (long long)b.e + (long long)de;
  if(ne > 1000000LL || ne < -1000000LL) return pm_norm_bad();
  pm_norm_t r = {m, (int)ne, 1};
  return r;
}
static inline pm_norm_t pm_norm_pow_up(pm_norm_t base, int exp){
  if(!base.ok || exp < 0) return pm_norm_bad();
  pm_norm_t r = pm_norm_d(1.0), b = base;
  while(exp > 0){
    if(exp & 1) r = pm_norm_mul_up(r, b);
    exp >>= 1;
    if(exp > 0) b = pm_norm_mul_up(b, b);
  }
  return r;
}
static inline pm_norm_t pm_norm_pow_dn(pm_norm_t base, int exp){
  if(!base.ok || exp < 0) return pm_norm_bad();
  pm_norm_t r = pm_norm_d(1.0), b = base;
  while(exp > 0){
    if(exp & 1) r = pm_norm_mul_dn(r, b);
    exp >>= 1;
    if(exp > 0) b = pm_norm_mul_dn(b, b);
  }
  return r;
}
static inline int pm_norm_lt(pm_norm_t hi_lhs, pm_norm_t lo_rhs){
  if(!hi_lhs.ok || !lo_rhs.ok) return 0;
  return hi_lhs.e < lo_rhs.e || (hi_lhs.e == lo_rhs.e && hi_lhs.m < lo_rhs.m);
}
#if defined(__GNUC__) && !defined(__clang__)
#pragma GCC pop_options
#endif
// An integer as an interval: four 32-bit pieces, each exact in any binary long double, added outward.
static iv_t iv_i128(__int128 v){
  if(v > -((__int128)1<<53) && v < ((__int128)1<<53)) return iv_pt((long double)(long long)v);
  int neg = v < 0; unsigned __int128 a = neg ? -(unsigned __int128)v : (unsigned __int128)v;
  iv_t s = iv_pt(0.0L);
  for(int i=3;i>=0;i--){
    unsigned long piece = (unsigned long)((a >> (32*i)) & 0xffffffffu);
    if(piece) s = iv_add(s, iv_pt(ldexpl((long double)piece, 32*i)));
  }
  return neg ? iv_neg(s) : s;
}

static iv_t a6_ln2_, a6_ln3_, a6_pi_, a6_logL_, a6_ipL_[64];
static piv_t pm_ln2_, pm_ln3_, pm_logL_, pm_ipL_[64], pm_loga_[128];
static int pm_loga_ok_ = 0;
// atanh(z) for z^2 <= 0.12:  z * (sum_{k<=K} z^(2k)/(2k+1) + rho),  0 <= rho <= z^(2K+2) / ((2K+3)(1 - z^2)).
static iv_t iv_atanh_small(iv_t z){
  enum { K = 24 };
  iv_t z2 = iv_sqr(z);
  if(!iv_ok(z2) || !(z2.hi <= 0.12L)) return iv_bad();
  static iv_t inv_odd[K+1]; static int inv_ok = 0;         // 1/(2k+1) as intervals, the same values every call
  if(!inv_ok){ for(int k=0;k<=K;k++) inv_odd[k] = iv_div_pos(iv_pt(1.0L), iv_pt(2*k+1)); inv_ok = 1; }
  iv_t P = inv_odd[K], pw = z2;
  for(int k=K-1;k>=0;k--) P = iv_add(iv_mul(P, z2), inv_odd[k]);
  for(int k=0;k<K;k++) pw = iv_mul(pw, z2);                 // z^(2K+2)
  iv_t T = iv_div_pos(pw, iv_mul(iv_pt(2*K+3), iv_sub(iv_pt(1.0L), z2)));
  if(!iv_ok(T) || !iv_ok(P)) return iv_bad();
  P.hi = a6_up(P.hi + T.hi);
  return iv_mul(z, P);
}
// log of an exactly known p > 0:  p = m 2^e with m in [0.707, 1.4143),  log p = e ln 2 + 2 atanh((m-1)/(m+1)).
static iv_t iv_log_pt_slow(long double p){
  if(!(p > 0.0L) || !(p <= LDBL_MAX)) return iv_bad();
  int e; long double m = frexpl(p, &e);                    // exact, m in [1/2, 1)
  if(m < 0.70710678L){ m *= 2.0L; e -= 1; }                // exact
  iv_t z = iv_div_pos(iv_sub(iv_pt(m), iv_pt(1.0L)), iv_add(iv_pt(m), iv_pt(1.0L)));
  return iv_add(iv_mul(iv_pt((long double)e), a6_ln2_), iv_mul(iv_pt(2.0L), iv_atanh_small(z)));
}
// Fast log for the hot paths (ASTRA #1013 design, section 1): p = 2^e m with m in [1,2), anchor a = 1 + j/128
// with a <= m < a + 1/128 (j from the significand, exact), z = (m-a)/(m+a) in [0, 1/256),
//   log p = e ln 2 + log a + 2 atanh(z),  atanh(z) = z (1 + z^2/3 + z^4/5 + z^6/7 + rho),
//   0 <= rho <= z^8 / (9 (1 - z^2))        (the remaining positive series summed geometrically).
// The 128 anchor logs come from the slow routine once; both are outward intervals.
static iv_t a6_loga_[128];
static int a6_loga_ok_ = 0;
static iv_t iv_atanh_tiny(iv_t z){                        // z^2 <= 1/65536; 4 terms and the tail bound
  iv_t z2 = iv_sqr(z);
  if(!iv_ok(z2) || !(z2.hi <= 1.53e-5L)) return iv_bad();
  static iv_t i3, i5, i7, i9; static int ok = 0;
  if(!ok){ i3 = iv_div_pos(iv_pt(1.0L), iv_pt(3.0L)); i5 = iv_div_pos(iv_pt(1.0L), iv_pt(5.0L));
           i7 = iv_div_pos(iv_pt(1.0L), iv_pt(7.0L)); i9 = iv_div_pos(iv_pt(1.0L), iv_pt(9.0L)); ok = 1; }
  iv_t P = iv_add(iv_mul(i7, z2), i5);                      // Horner: ((1/7 z2 + 1/5) z2 + 1/3) z2 + 1
  P = iv_add(iv_mul(P, z2), i3);
  P = iv_add(iv_mul(P, z2), iv_pt(1.0L));
  iv_t z4 = iv_sqr(z2), z8 = iv_sqr(z4);
  iv_t T = iv_mul(i9, iv_div_pos(z8, iv_sub(iv_pt(1.0L), z2)));
  if(!iv_ok(T) || !iv_ok(P)) return iv_bad();
  P.hi = a6_up(P.hi + T.hi);
  return iv_mul(z, P);
}
static iv_t iv_log_pt(long double p){
  if(!(p > 0.0L) || !(p <= LDBL_MAX)) return iv_bad();
  if(!a6_loga_ok_){
    for(int j=0;j<128;j++) a6_loga_[j] = iv_log_pt_slow(1.0L + (long double)j / 128.0L);
    a6_loga_ok_ = 1;
  }
  int e; long double m = frexpl(p, &e);                    // exact, m in [1/2, 1)
  m *= 2.0L; e -= 1;                                       // exact, m in [1, 2)
  int j = (int)((m - 1.0L) * 128.0L);                      // exact products and differences; 0 <= j <= 127
  if(j < 0) j = 0;
  if(j > 127) j = 127;
  long double a = 1.0L + (long double)j / 128.0L;
  iv_t z = iv_div_pos(iv_pt(m - a), iv_add(iv_pt(m), iv_pt(a)));
  iv_t at = iv_atanh_tiny(z);
  if(!iv_ok(at)) return iv_bad();
  return iv_add(iv_add(iv_mul(iv_pt((long double)e), a6_ln2_), a6_loga_[j]), iv_mul(iv_pt(2.0L), at));
}
static iv_t iv_log(iv_t x){                                // log is increasing
  if(!iv_ok(x) || !(x.lo > 0.0L)) return iv_bad();
  iv_t a = iv_log_pt(x.lo), b = iv_log_pt(x.hi);
  return iv_mk(a.lo, b.hi);
}
// atan(1/q) = sum_k (-1)^k / ((2k+1) q^(2k+1)): alternating with decreasing terms, so the first
// omitted term bounds the remainder.
static iv_t iv_atan_inv(int q){
  enum { K = 30 };
  iv_t x = iv_div_pos(iv_pt(1.0L), iv_pt(q)), x2 = iv_sqr(x), pw = x, s = iv_pt(0.0L);
  for(int k=0;k<=K;k++){
    iv_t term = iv_div_pos(pw, iv_pt(2*k+1));
    s = (k&1) ? iv_sub(s, term) : iv_add(s, term);
    pw = iv_mul(pw, x2);
  }
  iv_t nxt = iv_div_pos(pw, iv_pt(2*K+3));
  return iv_mk(a6_dn(s.lo - nxt.hi), a6_up(s.hi + nxt.hi));
}
// cos x and sin x for 0 <= x <= 0.8 by Taylor series (alternating, decreasing terms).
static iv_t iv_cos_small(iv_t x){
  enum { K = 14 };
  if(!iv_ok(x) || !(x.lo >= 0.0L) || !(x.hi <= 0.8L)) return iv_bad();
  iv_t x2 = iv_sqr(x), P = iv_pt(1.0L), r = iv_pt(1.0L);
  for(int k=K;k>=1;k--) P = iv_sub(iv_pt(1.0L), iv_div_pos(iv_mul(x2, P), iv_pt((2*k-1)*(2*k))));
  for(int j=1;j<=K+1;j++) r = iv_div_pos(iv_mul(r, x2), iv_pt((2*j-1)*(2*j)));
  return iv_mk(a6_dn(P.lo - r.hi), a6_up(P.hi + r.hi));
}
static iv_t iv_sin_small(iv_t x){
  enum { K = 14 };
  if(!iv_ok(x) || !(x.lo >= 0.0L) || !(x.hi <= 0.8L)) return iv_bad();
  iv_t x2 = iv_sqr(x), P = iv_pt(1.0L), r = x;
  for(int k=K;k>=1;k--) P = iv_sub(iv_pt(1.0L), iv_div_pos(iv_mul(x2, P), iv_pt((2*k)*(2*k+1))));
  for(int j=1;j<=K+1;j++) r = iv_div_pos(iv_mul(r, x2), iv_pt((2*j)*(2*j+1)));
  iv_t S = iv_mul(x, P);
  return iv_mk(a6_dn(S.lo - r.hi), a6_up(S.hi + r.hi));
}
// cos(pi p/q) for integers, q > 0: the angle is reduced to [0, pi/4] on the integers first.
static iv_t iv_cospi(long long p, long long q){
  int neg = 0; iv_t r;
  p %= 2*q; if(p < 0) p += 2*q;
  if(p > q) p = 2*q - p;                                   // cos(2 pi - x) = cos x
  if(2*p > q){ p = q - p; neg = 1; }                       // cos(pi - x) = -cos x
  if(p == 0) r = iv_pt(1.0L);
  else if(2*p == q) r = iv_pt(0.0L);
  else if(4*p > q) r = iv_sin_small(iv_div_pos(iv_mul(a6_pi_, iv_pt(q - 2*p)), iv_pt(2*q)));   // cos x = sin(pi/2 - x)
  else r = iv_cos_small(iv_div_pos(iv_mul(a6_pi_, iv_pt(p)), iv_pt(q)));
  return neg ? iv_neg(r) : r;
}

// Enclosed bank constants of member b (M = ck_M_[b]), built on first use. The formulas are the ones the
// review proves ("Proven - the energy bank"): G_k = sum_{m=1}^{M-1} cos(2 pi k m / M) log(2 sin(pi m / M)),
//   v = 1 - M/2 - G_1,   kappa_0 = (v + log M)/M,   kappa_k = (2/M^2) ((M-k)(G_k + v) + k - M/2),
//   const(dl, ia) = kappa_0 (N+q)^2 - (N+q2) v - (dl ia / 2) K(pi),  q = (dl+ia)/2,  q2 = (dl+ia)/4,
// with K(pi) = kappa_0 + sum_k (-1)^k kappa_k. The review also proves kappa_k <= 0 for k >= 1, so an
// upper end point above 0 is cut to 0. Stored: upper bounds only (khi_k <= 0 and chi).
typedef struct {
  int ready, ok;
  long double khi[64], chi[2][2];
  iv_t kap0_iv, v0_iv, Kpi_iv, w_iv[64], c_iv[2][2];
  piv_t kap0_d, v0_d, Kpi_d, w_d[64];
  double w_lo[64], w_loss[64], c_hi_d[2][2], c_lo_d[2][2];
} a6_mem_t;
static a6_mem_t a6_mem_[CKB];
static void a6_member_init(int b){
  static iv_t lg[512], cs[512];
  a6_mem_t *mm = &a6_mem_[b];
  int M = ck_M_[b], N = 2*t;
  mm->ready = 1; mm->ok = 0;
  if(M < 3 || M > 500) return;
  for(int m=1;m<M;m++) lg[m] = iv_log(iv_mul(iv_pt(2.0L), iv_cospi(M - 2*m, 2*M)));   // sin(pi m/M) = cos(pi (M-2m)/(2M))
  for(int j=0;j<M;j++) cs[j] = iv_cospi(2*j, M);
  iv_t G1 = iv_pt(0.0L);
  for(int m=1;m<M;m++) G1 = iv_add(G1, iv_mul(cs[m], lg[m]));
  iv_t v0 = iv_sub(iv_pt(1.0L - 0.5L*M), G1);
  iv_t kap0 = iv_div_pos(iv_add(v0, iv_log_pt((long double)M)), iv_pt(M));
  iv_t Kpi = kap0;
  for(int k=0;k<64;k++){
    mm->khi[k] = 0.0L; mm->w_iv[k] = iv_pt(0.0L);
    mm->w_d[k] = piv_pt(0.0); mm->w_lo[k] = 0.0; mm->w_loss[k] = 0.0;
  }
  for(int k=1;k<M;k++){
    iv_t Gk = iv_pt(0.0L);
    for(int m=1;m<M;m++) Gk = iv_add(Gk, iv_mul(cs[(int)((long long)k*m % M)], lg[m]));
    iv_t kk = iv_div_pos(iv_mul(iv_pt(2.0L), iv_add(iv_mul(iv_pt(M-k), iv_add(Gk, v0)), iv_pt((long double)k - 0.5L*M))),
                         iv_pt((long double)M*M));
    if(!iv_ok(kk) || kk.lo > 0.0L) return;                  // would contradict the proven sign: a defect here, not a bound
    if(kk.hi > 0.0L) kk.hi = 0.0L;
    if(k < 64){
      mm->khi[k] = kk.hi;
      mm->w_iv[k] = iv_mk(-kk.hi, -kk.lo);                  // w_k = -kappa_k >= 0
      piv_t wd = piv_from_iv(mm->w_iv[k]);
      if(!piv_ok(wd)) return;
      if(wd.lo < 0.0) wd.lo = 0.0;
      mm->w_d[k] = wd;
      mm->w_lo[k] = wd.lo;
      double wl = (wd.lo > 0.0) ? pm_dn(pm_dn(1.0 - 0x1p-45) * wd.lo) : 0.0;
      mm->w_loss[k] = (wl > 0.0) ? wl : 0.0;
    }
    Kpi = (k&1) ? iv_sub(Kpi, kk) : iv_add(Kpi, kk);
  }
  mm->kap0_iv = kap0; mm->v0_iv = v0; mm->Kpi_iv = Kpi;
  mm->kap0_d = piv_from_iv(kap0); mm->v0_d = piv_from_iv(v0); mm->Kpi_d = piv_from_iv(Kpi);
  if(!piv_ok(mm->kap0_d) || !piv_ok(mm->v0_d) || !piv_ok(mm->Kpi_d)) return;
  for(int dl=0;dl<2;dl++) for(int ia=0;ia<2;ia++){
    long double q = 0.5L*(dl+ia), q2 = 0.25L*(dl+ia), Nq = N + q;
    iv_t c = iv_sub(iv_mul(kap0, iv_pt(Nq*Nq)), iv_mul(iv_pt(N + q2), v0));
    if(dl && ia) c = iv_sub(c, iv_mul(iv_pt(0.5L), Kpi));
    if(!iv_ok(c)) return;
    mm->chi[dl][ia] = c.hi;
    mm->c_iv[dl][ia] = c;
    piv_t cd = piv_from_iv(c);
    if(!piv_ok(cd)) return;
    mm->c_lo_d[dl][ia] = cd.lo;
    mm->c_hi_d[dl][ia] = cd.hi;
  }
  mm->ok = 1;
}

// Exact A_i and S_j of the level-n prefix E_0..E_n, kept for the checks of one candidate.
static __int128 a6_A_[TZX_MAXN+1], a6_S_[TZX_MAXN+1];
static long long a6_keyE_[TZX_MAXN+1], a6_serial_=0;
static int a6_keyn_=-1, a6_keyok_=0;
static int a6x_sums(int n){
  if(a6_keyn_ == n){
    int same = 1;
    for(int i=0;i<=n;i++) if(a6_keyE_[i] != E_[i]){ same = 0; break; }
    if(same) return a6_keyok_;
  }
  a6_keyn_ = n; a6_serial_++;
  for(int i=0;i<=n;i++) a6_keyE_[i] = E_[i];
  a6_keyok_ = tzx_power_sums(n, a6_A_, a6_S_);
  return a6_keyok_;
}
// Twice the level-j moment with its charge offset, times L^j:  2 S_j + (dl (-1)^j + ia) L^j  (exact).
static inline int a6x_xnum(int j, int dl, int ia, __int128 *num){
  __int128 x; int oo = (dl ? ((j&1) ? -1 : 1) : 0) + ia;
  if(__builtin_mul_overflow((__int128)2, a6_S_[j], num)) return 0;
  if(__builtin_mul_overflow((__int128)oo, ipowL_[j], &x) || __builtin_add_overflow(*num, x, num)) return 0;
  return 1;
}
// Upper bound of the level-n bank value of member b with half charges dl at -1 and ia at +1:
//   chi + sum_{j=1..n} khi_j * lower((c_j + o_j)^2),   c_j + o_j = (2 S_j + (dl (-1)^j + ia) L^j) / (2 L^j).
// It needs a6x_sums(n) first.
static int a6x_energy_hi(int n, int b, int dl, int ia, long double *out){
  a6_mem_t *mm = &a6_mem_[b];
  if(b < 0 || b >= ck_nb) return 0;
  if(!mm->ready) a6_member_init(b);
  if(!mm->ok) return 0;
  long double acc = mm->chi[dl][ia];
  for(int j=1;j<=n && j<64;j++){
    if(mm->khi[j] == 0.0L) continue;
    __int128 num;
    if(!a6x_xnum(j, dl, ia, &num)) return 0;
    iv_t x2 = iv_sqr(iv_div_pos(iv_i128(num), iv_mul(iv_pt(2.0L), a6_ipL_[j])));
    if(!iv_ok(x2)) return 0;
    acc = a6_up(acc + a6_up(mm->khi[j] * x2.lo));           // kappa_j x_j^2 <= khi_j * lower(x_j^2): khi_j <= 0
  }
  if(!(acc <= LDBL_MAX)) return 0;
  *out = acc;
  return 1;
}
// The bank member the float tables like best for this candidate. Only a choice: any member gives a valid bound.
static int a6x_best_member(int n, int vv){
  double xn = (double)(i128_ld(a6_S_[n]) / ipowL_ld_[n]) + ck_offt_[vv][n], bv = 1e300;
  const double *sp = ck_s_[vv][n-1], *kp = ck_kap_T_[n], *cc = ck_const_[vv];
  int best = 0;
  for(int m=0;m<ck_nb;m++){ double bb = cc[m] + sp[m] + kp[m]*xn*xn; if(bb < bv){ bv = bb; best = m; } }
  return best;
}

// F0 of this E_1 slice (an exact rational, review "the whole-polynomial premise") and the log D that a
// case needs:  F0 >= N exp((-(d+N) log L - log D)/N) + extra,  d = N + dl + (ia ? 3 : 2),  so
//   log D >= -(d+N) log L - N log((F0 - extra)/N).
static iv_t a6_F0_;
static int a6_F0_ok_=0;
static long double a6_req0_[2][2];                         // [ia][dl], extras dropped (extra = 0)
// Lower bound of that need for extra >= extra_lo >= 0. Returns 1 with *out, 2 when extra_lo >= F0
// (then no lift exists at all, since the N masses are positive), 0 when undecided.
static int a6x_req_lo(int ia, int dl, long double extra_lo, long double *out){
  int N = 2*t, d = N + dl + (ia ? 3 : 2);
  long double yhi = a6_up(a6_F0_.hi - extra_lo);
  if(!(yhi <= LDBL_MAX)) return 0;
  if(yhi <= 0.0L) return 2;
  iv_t lg = iv_log_pt(a6_up(yhi / (long double)N));
  iv_t r = iv_sub(iv_neg(iv_mul(iv_pt(d + N), a6_logL_)), iv_mul(iv_pt(N), lg));
  if(!iv_ok(r)) return 0;
  *out = r.lo;
  return 1;
}
static void a6x_slice(long long f0num){                    // F0 = f0num / L^2
  a6_F0_ok_ = 0;
  if(f0num <= 0) return;
  a6_F0_ = iv_div_pos(iv_i128(f0num), iv_i128((__int128)L*L));
  if(!iv_ok(a6_F0_) || !(a6_F0_.lo > 0.0L)) return;
  for(int ia=0;ia<2;ia++) for(int dl=0;dl<2;dl++) if(a6x_req_lo(ia, dl, 0.0L, &a6_req0_[ia][dl]) != 1) return;
  a6_F0_ok_ = 1;
}
// Upper bound of L e_t from the last two known levels (Newton's inequalities, review 'the whole-
// polynomial premise'):  L e_t <= (E_n / C(t,n)) rho^(t-n),  rho = E_n C(t,n-1) / (E_{n-1} C(t,n)).
static int a6x_newton_hi(int n, __int128 en, __int128 en1, long double *out){
  __int128 a, b;
  if(en <= 0 || en1 <= 0 || n < 1 || n > t) return 0;
  if(__builtin_mul_overflow(en, ibinom_[t][n-1], &a) || __builtin_mul_overflow(en1, ibinom_[t][n], &b)) return 0;
  iv_t rho = iv_div_pos(iv_i128(a), iv_i128(b)), q = iv_div_pos(iv_i128(en), iv_i128(ibinom_[t][n]));
  for(int i=n;i<t;i++) q = iv_mul(q, rho);
  if(!iv_ok(q) || !(q.hi > 0.0L)) return 0;
  *out = q.hi;
  return 1;
}
// EW_n = L e_n(4 - y) = sum_{i<=n} (-1)^i C(t-i, n-i) 4^(n-i) E_i, every step overflow-checked.
static int a6x_ew(int n, __int128 *out){
  __int128 s = 0, x;
  for(int i=0;i<=n;i++){
    if(__builtin_mul_overflow(ibinom_[t-i][n-i], ipow4_[n-i], &x) || __builtin_mul_overflow(x, (__int128)E_[i], &x)) return 0;
    if((i&1) ? __builtin_sub_overflow(s, x, &s) : __builtin_add_overflow(s, x, &s)) return 0;
  }
  *out = s;
  return 1;
}
static int a6x_toep_hi(int n, int ia, int dl, int have_q, long double q0, long double q4, long double *split, long double *joint);

#define A6_Q    1     // the endpoint maxima of this candidate may be used (n >= 2)
#define A6_TOEP 2     // also try the certified Toeplitz product bounds
#define A6_BY_ENERGY 1
#define A6_BY_SPLIT  2
#define A6_BY_JOINT  3
// The log D that case (ia, dl) needs, from below: a6_req0_, raised by the endpoint extras when the
// Newton maxima of this candidate are available (flags & A6_Q, n >= 2). Returns 2 when the extras alone
// leave no room (no lift), else 1.
static int a6x_rex(int n, int ia, int dl, int flags, long double *Rex, long double *q0, long double *q4, int *hq0, int *hq4){
  *Rex = a6_req0_[ia][dl]; *q0 = *q4 = 0.0L; *hq0 = *hq4 = 0;
  if((flags & A6_Q) && n >= 2){
    __int128 ewn, ewn1;
    if(dl) *hq0 = a6x_newton_hi(n, (__int128)E_[n], (__int128)E_[n-1], q0);
    if(ia) *hq4 = a6x_ew(n, &ewn) && a6x_ew(n-1, &ewn1) && a6x_newton_hi(n, ewn, ewn1, q4);
    long double ex = 0.0L;                                  // lower bound of the endpoint extras
    if(*hq0) ex = a6_dn((ia ? 0.5L : 1.0L) / *q0);
    if(*hq4){ long double e4 = a6_dn((dl ? 0.5L : 1.0L) / *q4); ex = (ex > 0.0L) ? a6_dn(ex + e4) : e4; }
    if(ex > 0.0L){
      long double R; int rr = a6x_req_lo(ia, dl, ex, &R);
      if(rr == 2) return 2;
      if(rr == 1 && R > *Rex) *Rex = R;
    }
  }
  return 1;
}
// Room left for the terms of member m beyond level n: every lift of case (ia, dl) with this prefix has
//   sum_{k>n} |kappa_k| (c_k + o_k)^2 <= *slack.   Returns 0 undecided, 1 with *slack, 2 no lift at all.
static int a6x_slack(int n, int ia, int dl, int m, long double *slack){
  int N = 2*t, hq0, hq4;
  long double U, Rex, q0, q4;
  if(smode || !a6_F0_ok_ || n < 1 || n > TZX_MAXN || n > t || n >= N || t > 30 || L < 1 ||
     E_[0] != (long long)L || ipowL_[n] <= 0 || ck_nb < 1) return 0;
  if(!a6x_sums(n) || !a6x_energy_hi(n, m, dl, ia, &U)) return 0;
  if(a6x_rex(n, ia, dl, A6_Q, &Rex, &q0, &q4, &hq0, &hq4) == 2) return 2;
  *slack = a6_up(U - Rex);
  return (*slack <= LDBL_MAX && *slack >= -LDBL_MAX) ? 1 : 0;
}
// Is case (ia, dl) PROVEN dead for the level-n prefix E_1..E_n?  mfix >= 0 pins the bank member and
// subtracts pen_lo, a certified lower bound of that member's tail energy. *why is 0 when a guard left
// the question open, else it is set to -1 (decided: not proven) or to the bound that proved it.
static int a6x_case_dead(int n, int ia, int dl, int flags, int mfix, long double pen_lo, int *why){
  int N = 2*t;
  *why = 0;
  if(smode || !a6_F0_ok_ || n < 1 || n > TZX_MAXN || n > t || n >= N || t > 30 || L < 1 ||
     E_[0] != (long long)L || ipowL_[n] <= 0 || ck_nb < 1 || !(pen_lo >= 0.0L)) return 0;
  if(!a6x_sums(n)) return 0;
  int vv = (ck_nvar > 1 && (ia || dl)) ? 1 : 0;
  long double U, Rex = a6_req0_[ia][dl];
  if(!a6x_energy_hi(n, (mfix >= 0) ? mfix : a6x_best_member(n, vv), dl, ia, &U)) return 0;
  U = a6_up(U - pen_lo);
  *why = A6_BY_ENERGY;
  if(U < Rex) return 1;
  long double q0 = 0.0L, q4 = 0.0L; int hq0 = 0, hq4 = 0;
  if(a6x_rex(n, ia, dl, flags, &Rex, &q0, &q4, &hq0, &hq4) == 2) return 1;
  if(U < Rex) return 1;
  int have_q = (!dl || hq0) && (!ia || hq4);
  if(mfix < 0 && (ia || dl) && have_q){                     // plain energy plus the endpoint maxima
    long double U0;
    if(a6x_energy_hi(n, a6x_best_member(n, 0), 0, 0, &U0)){
      if(dl) U0 = a6_up(U0 + a6_up(iv_log_pt(q0).hi - a6_logL_.lo));
      if(ia) U0 = a6_up(U0 + a6_up(iv_log_pt(q4).hi - a6_logL_.lo));
      if(U0 < Rex) return 1;
    }
  }
  if((flags & A6_TOEP) && mfix < 0){
    long double ts, tj; int got = a6x_toep_hi(n, ia, dl, have_q, q0, q4, &ts, &tj);
    if((got & 1) && ts < Rex){ *why = A6_BY_SPLIT; return 1; }
    if((got & 2) && tj < Rex){ *why = A6_BY_JOINT; return 1; }
  }
  *why = -1;
  return 0;
}
// One float proposal "case (ia, dl) is dead at level n" of the energy family. site: 0 point test,
// 1 range cut, 2 tail penalty. The last answer per case is remembered, so the two float tests that
// a refused candidate can meet in a row count once.
static struct { long long serial; int n, flags, mfix, res; long double pen; } a6_memo_[2][2];
static int __attribute__((noinline)) en_confirm(int site, int n, int ia, int dl, int flags, int mfix, long double pen_lo){
  int why, r;
  if(a6x_sums(n) && a6_memo_[ia][dl].serial == a6_serial_ && a6_memo_[ia][dl].n == n && a6_memo_[ia][dl].flags == flags &&
     a6_memo_[ia][dl].mfix == mfix && a6_memo_[ia][dl].pen == pen_lo) return a6_memo_[ia][dl].res;
  r = a6x_case_dead(n, ia, dl, flags, mfix, pen_lo, &why);
  a6_memo_[ia][dl].serial = a6_serial_; a6_memo_[ia][dl].n = n; a6_memo_[ia][dl].flags = flags;
  a6_memo_[ia][dl].mfix = mfix; a6_memo_[ia][dl].pen = pen_lo; a6_memo_[ia][dl].res = r;
  en_exact_calls++;
  if(site == 0) en_pt_calls++; else if(site == 1) en_rng_calls++; else en_tail_calls++;
  if(r){ en_exact_confirm++; if(site == 0) en_pt_confirm++; else if(site == 1) en_rng_confirm++; else en_tail_confirm++; }
  else if(why == 0) en_exact_guard++; else en_exact_refuse++;
  return r;
}
// The Toeplitz family: the same question with the certified Toeplitz bounds added.
static int __attribute__((noinline)) tzp_confirm(int n, int ia, int dl){
  int why, r = a6x_case_dead(n, ia, dl, A6_Q|A6_TOEP, -1, 0.0L, &why);
  tzp_exact_calls++;
  if(r){ tzp_exact_confirm++; if(why == A6_BY_SPLIT) tzp_by_split++; else if(why == A6_BY_JOINT) tzp_by_joint++; else tzp_by_energy++; }
  else if(why == 0) tzp_exact_guard++; else tzp_exact_refuse++;
  return r;
}

// Range cut of the energy bank, one side. PROVEN: case (ia, dl) is dead for every E_n <= Eb (side < 0)
// or every E_n >= Eb (side > 0). For one member the bank value is base + kappa_n x(E)^2 with
// kappa_n <= 0 and x(E) = c_n(E) + o_n affine in E with slope (-1)^(n+1) n/L. So it is enough that
// (i) the case is proven dead at E_n = Eb, and (ii) |x| cannot decrease on that side of Eb, which the
// exact sign of x(Eb) decides.
static int a6x_range_dead(int n, int ia, int dl, long long Eb, int side, int *why){
  long long save = E_[n];
  int r = 0;
  *why = 0;
  E_[n] = Eb;
  if(!smode && a6_F0_ok_ && n >= 1 && n <= TZX_MAXN && n <= t && t <= 30 && ipowL_[n] > 0 && a6x_sums(n)){
    __int128 num;
    if(a6x_xnum(n, dl, ia, &num)){
      int sx = (num > 0) - (num < 0), ss = (n&1) ? 1 : -1;
      if(sx * ss * side >= 0) r = a6x_case_dead(n, ia, dl, 0, -1, 0.0L, why);
      else *why = -1;
    }
  }
  E_[n] = save;
  return r;
}
// sign of x_n(E) times its slope sign, so the result is nondecreasing in E; 2 when a guard fired.
static int a6x_xdir(int n, int ia, int dl, long long E){
  long long save = E_[n];
  __int128 num; int r = 2;
  E_[n] = E;
  if(a6x_sums(n) && a6x_xnum(n, dl, ia, &num)) r = ((num > 0) - (num < 0)) * ((n&1) ? 1 : -1);
  E_[n] = save;
  return r;
}
// PROVEN: case (ia, dl) is dead for every integer E_n in [Emin, Emax]. |x_n| has one minimum, so the
// range is covered by one half line, or by two that meet where x_n changes sign. The split point is
// only a choice: a6x_range_dead re-checks the sign it needs.
static int a6x_range_all_dead(int n, int ia, int dl, long long Emin, long long Emax, int *guard){
  int why, why2 = -1, why3 = -1, why4 = -1;
  if(a6x_range_dead(n, ia, dl, Emax, -1, &why)) return 1;
  if(a6x_range_dead(n, ia, dl, Emin, +1, &why2)) return 1;
  if(n >= 2 && a6x_case_dead(n-1, ia, dl, 0, -1, 0.0L, &why3)) return 1;   // dead for every E_n already
  if(why == -1 && why2 == -1 && Emax > Emin && a6x_xdir(n, ia, dl, Emin) <= 0 && a6x_xdir(n, ia, dl, Emax) < 2){
    long long a = Emin, b = Emax;                           // x dir <= 0 at a
    while(b - a > 1){
      long long m = a + (b - a)/2; int d = a6x_xdir(n, ia, dl, m);
      if(d == 2){ *guard = 1; return 0; }
      if(d <= 0) a = m; else b = m;
    }
    if(a6x_range_dead(n, ia, dl, a, -1, &why4) && a6x_range_dead(n, ia, dl, a + 1, +1, &why4)) return 1;
  }
  *guard = (why == 0 || why2 == 0 || why3 == 0 || why4 == 0);
  return 0;
}
// Forward declarations and counters for the shared parent-proof engine (ASTRA #1013 design, sections 1-8).
static int pm_on = 0;
static long long pm_parent_cnt = 0, pm_child_cnt = 0, pm_reset_cnt = 0, pm_stale_cnt = 0;
static long long pm_unset_cnt = 0, pm_ovf_cnt = 0, pm_fp_bad_cnt = 0, pm_power_missing_cnt = 0;
static long long pm_proposed_cnt = 0, pm_fast_dead_cnt = 0, pm_exact_called_cnt = 0, pm_exact_dead_cnt = 0;
static long long pm_keep_cnt = 0, pm_guard_cnt = 0, pm_budget_cnt = 0;
static long long pm_restored_bits_cnt = 0, pm_restored_integers_cnt = 0, pm_reference_gap_cnt = 0;
static long long pm_pair_build_plain_cnt = 0, pm_pair_build_aug_cnt = 0, pm_pair_use_cnt = 0;
static long long pm_reflect_stop_cnt = 0, pm_direct_cnt = 0, pm_split_cnt = 0, pm_aug_cnt = 0, pm_joint_cnt = 0;
static long long pm_window_skipped_cnt = 0, pm_res_window_skipped_cnt = 0;
static long long pm_row_build_cnt = 0, pm_dual_cnt = 0, pm_factor_cnt = 0, pm_rank_fail_cnt = 0;
static long long pm_lat_visit_cnt = 0, pm_leaf_cnt = 0, pm_old_walk_cnt = 0;
static long long pm_ep_width_cnt = 0, pm_ep_dead_cnt = 0, pm_am_visit_cnt = 0, pm_am_dead_cnt = 0;
static long long pm_ed_calls_cnt = 0, pm_ed_dead_cnt = 0, pm_ed_ld_cnt = 0;
static long long pm_force_calls_cnt = 0, pm_force_hit_cnt = 0;
static long long pm_cp_calls_cnt = 0, pm_cp_bit0_dead_cnt = 0, pm_cp_bit1_dead_cnt = 0;
static long long pm_cp_dead_cnt = 0, pm_cp_ld_cnt = 0;
static long long pm_b1_ed_prep_fail_cnt = 0, pm_b1_cp_prep_fail_cnt = 0;
static int pm_tz_direct_dead(int n);
static int pm_en_case_dead(int n, int ia, int dl, int use_q);
static int pm_en_range_dead(int n, int ia, int dl, long long Eb, int side);
static int pm_en_range_all_dead(int n, int ia, int dl, long long Emin, long long Emax);
static int pm_toep_case_dead(int n, int ia, int dl);
static int pm_am_confirm(int n, int ia, int dl);

// EN on: prove the float range cut [*lo, *hi] inside [Emin, Emax] for the na alternatives (cases) that
// the float hull was taken over. A side that is not proven for every alternative is given back.
static void __attribute__((noinline)) en_range_fix(int n, int na, const int *ias, const int *dls,
                                                   long long Emin, long long Emax, long long *lo, long long *hi){
  if(Emax < Emin) return;
  if(*lo > *hi){                                            // the float left nothing of the range
    if(__builtin_expect(pm_on,0)){
      pm_proposed_cnt++;
      int fast_ok = 1;
      for(int a=0; a<na && fast_ok; a++) fast_ok = pm_en_range_all_dead(n, ias[a], dls[a], Emin, Emax);
      if(fast_ok){ pm_fast_dead_cnt++; return; }
      pm_exact_called_cnt++;
    }
    int ok = 1, guard = 0;
    for(int a=0;a<na && ok;a++) ok = a6x_range_all_dead(n, ias[a], dls[a], Emin, Emax, &guard);
    en_exact_calls++; en_rng_calls++;
    if(ok){ en_exact_confirm++; en_rng_confirm++; if(__builtin_expect(pm_on,0)){ pm_exact_dead_cnt++; pm_reference_gap_cnt++; } }
    else {
      if(guard){ en_exact_guard++; if(__builtin_expect(pm_on,0)) pm_guard_cnt++; } else en_exact_refuse++;
      if(__builtin_expect(pm_on,0)){ pm_keep_cnt++; pm_restored_integers_cnt += (Emax - Emin + 1); }
      *lo = Emin; *hi = Emax;
    }
    return;
  }
  for(int side=-1; side<=1; side+=2){
    long long Eb;
    if(side < 0){ if(*lo <= Emin) continue; Eb = (*lo - 1 < Emax) ? *lo - 1 : Emax; }
    else        { if(*hi >= Emax || *lo > Emax) continue; Eb = (*hi + 1 > Emin) ? *hi + 1 : Emin; }
    if(__builtin_expect(pm_on,0)){
      pm_proposed_cnt++;
      int fast_ok = 1;
      for(int a=0; a<na && fast_ok; a++) fast_ok = pm_en_range_dead(n, ias[a], dls[a], Eb, side);
      if(fast_ok){ pm_fast_dead_cnt++; continue; }
      pm_exact_called_cnt++;
    }
    int ok = 1, guard = 0;
    for(int a=0;a<na && ok;a++){
      int why, why2 = -1;
      if(a6x_range_dead(n, ias[a], dls[a], Eb, side, &why)) continue;
      if(n >= 2 && a6x_case_dead(n-1, ias[a], dls[a], 0, -1, 0.0L, &why2)) continue;   // dead for every E_n already
      ok = 0; guard = (why == 0 || why2 == 0);
    }
    en_exact_calls++; en_rng_calls++;
    if(ok){ en_exact_confirm++; en_rng_confirm++; if(__builtin_expect(pm_on,0)){ pm_exact_dead_cnt++; pm_reference_gap_cnt++; } }
    else {
      if(guard){ en_exact_guard++; if(__builtin_expect(pm_on,0)) pm_guard_cnt++; } else en_exact_refuse++;
      if(__builtin_expect(pm_on,0)){
        pm_keep_cnt++;
        pm_restored_integers_cnt += (side < 0) ? (Eb - Emin + 1) : (Emax - Eb + 1);
      }
      if(side < 0) *lo = Emin; else *hi = Emax;
    }
  }
}

// Start-up: the constants, and a check that long double really carries 64 bits here (an x87 precision
// control of 53 bits would make every "one unit outward" step too small). Returns 0 when not usable.
static int a6x_init(void){
  // The certified arithmetic is argued only for the platform the cube-pair guard accepts: x86-64 GCC 13
  // or newer, binary64 doubles evaluated as doubles, the 64-bit x87 long double (CPC_FP_OK). On any other
  // build the switches stop the run (A6_fix_first_astra_review.md, finding 4).
  if(!CPC_FP_OK) return 0;
  volatile long double one = 1.0L, eps = LDBL_EPSILON, x;
  x = one + eps; x -= one;
  if(x != eps || LDBL_MANT_DIG < 64) return 0;
  x = one - eps/2; if(!(x < one)) return 0;
  a6_ln2_ = iv_mul(iv_pt(2.0L), iv_atanh_small(iv_div_pos(iv_pt(1.0L), iv_pt(3.0L))));
  a6_ln3_ = iv_log_pt_slow(3.0L);
  a6_pi_  = iv_sub(iv_mul(iv_pt(16.0L), iv_atan_inv(5)), iv_mul(iv_pt(4.0L), iv_atan_inv(239)));
  if(!iv_ok(a6_ln2_) || !iv_ok(a6_ln3_) || !iv_ok(a6_pi_)) return 0;
  // the libm values must sit inside narrow enclosures (a wrong series would show here)
  if(!(a6_ln2_.lo < 0.693147180559945309417L && 0.693147180559945309418L < a6_ln2_.hi) || !(a6_ln2_.hi - a6_ln2_.lo < 1e-17L)) return 0;
  if(!(a6_ln3_.lo < 1.098612288668109691395L && 1.098612288668109691396L < a6_ln3_.hi) || !(a6_ln3_.hi - a6_ln3_.lo < 1e-17L)) return 0;
  if(!(a6_pi_.lo < 3.14159265358979323846L && 3.14159265358979323847L < a6_pi_.hi) || !(a6_pi_.hi - a6_pi_.lo < 1e-16L)) return 0;
  if(L < 1) return 0;
  a6_logL_ = iv_log_pt((long double)L);
  if(!iv_ok(a6_logL_)) return 0;
  for(int j=0;j<64;j++) a6_ipL_[j] = (ipowL_[j] > 0) ? iv_i128(ipowL_[j]) : iv_bad();
  // Binary64 interval constants outward-converted from long double enclosures
  pm_ln2_ = piv_from_iv(a6_ln2_);
  pm_ln3_ = piv_from_iv(a6_ln3_);
  pm_logL_ = piv_from_iv(a6_logL_);
  if(!piv_ok(pm_ln2_) || !piv_ok(pm_ln3_) || !piv_ok(pm_logL_)) return 0;
  for(int j=0;j<128;j++){
    pm_loga_[j] = piv_from_iv(a6_loga_[j]);
    if(!piv_ok(pm_loga_[j])) return 0;
  }
  pm_loga_ok_ = 1;
  for(int j=0;j<64;j++) pm_ipL_[j] = (ipowL_[j] > 0) ? piv_from_iv(a6_ipL_[j]) : piv_bad();
  for(int b=0;b<CKB;b++) a6_mem_[b].ready = 0;
  a6_keyn_ = -1; a6_F0_ok_ = 0;
  return 1;
}

// ---- Toeplitz product, certified (ENUM_Q_TZP_EXACT) ----
// Upper bound of v^T (L^j T_j) v = sum_d q_d S_d L^(j-d) for integers |v_i| < 2^60 and exact S_0..S_j
// (the 448-bit sum of tzx_form_negative, kept as a number). Returns 0 unless the form is positive.
static int tzx_form_hi(int j, const long long *v, const __int128 *S, long double *hi){
  unsigned long long pos[TZX_W]={0}, neg[TZX_W]={0}, df[TZX_W];
  for(int i=0;i<=j;i++) if(v[i] <= -(1LL<<60) || v[i] >= (1LL<<60)) return 0;
  for(int d=0;d<=j;d++){
    __int128 q=0;
    for(int i=0;i+d<=j;i++) q += (__int128)v[i]*(__int128)v[i+d];
    if(d) q *= 2;
    __int128 lp=ipowL_[j-d];
    if(lp <= 0) return 0;
    if(q==0 || S[d]==0) continue;
    tzx_addmul3(((q<0)!=(S[d]<0)) ? neg : pos, tzx_abs(q), tzx_abs(S[d]), (unsigned __int128)lp);
  }
  unsigned long long borrow=0;
  for(int i=0;i<TZX_W;i++){
    unsigned __int128 a=(unsigned __int128)pos[i], b=(unsigned __int128)neg[i]+borrow;
    df[i]=(unsigned long long)(a-b); borrow = a < b;
  }
  if(borrow) return 0;                                      // negative: tz_exact's business, not a bound
  int top=TZX_W-1;
  while(top >= 0 && df[top]==0) top--;
  if(top < 0) return 0;
  // the two highest limbs, plus one for everything below them
  iv_t h = iv_pt(0.0L);
  for(int w=top; w>=0 && w>=top-1; w--){
    int sh = 64*(w - (top ? top-1 : 0));
    h = iv_add(h, iv_pt(ldexpl((long double)(unsigned long)(df[w]>>32), sh+32)));
    h = iv_add(h, iv_pt(ldexpl((long double)(unsigned long)(df[w]&0xffffffffu), sh)));
  }
  if(top >= 2) h = iv_add(h, iv_pt(1.0L));
  long double r = ldexpl(h.hi, top ? 64*(top-1) : 0);      // exact scaling by a power of two
  if(!(r > 0.0L) || !(r <= LDBL_MAX)) return 0;
  *hi = r;
  return 1;
}
// A positive measure of Ns unit atoms on the circle with real moments c_d = S_d / L^d (S_0 = Ns).
// beta_j = det T_j / det T_(j-1) is the least value of v^T T_j v over monic v, and beta_j does not
// increase with j. So for ANY monic trial vectors,
//   log det T_(Ns-1) = sum_{j<Ns} log beta_j <= sum_{j<=J} log U_j + (Ns-1-J) log U_J,   U_j = v_j^T T_j v_j.
// The trial vectors are the float Levinson polynomials, rounded to integers over 2^sh; each U_j is
// then evaluated exactly. A bad float step only ends the sum early (smaller J).
static int a6x_logdet_hi(int n, const __int128 *S, int Ns, long double *out){
  long double c[TZX_MAXN+1], ph[TZX_MAXN+2], nx[TZX_MAXN+2], beta;
  long long v[TZX_MAXN+1];
  if(n < 1 || n > TZX_MAXN || Ns < 2 || n >= Ns) return 0;
  for(int d=0;d<=n;d++){ if(ipowL_[d] <= 0) return 0; c[d] = i128_ld(S[d]) / ipowL_ld_[d]; }
  iv_t l0 = iv_log_pt((long double)Ns);
  if(!iv_ok(l0)) return 0;
  long double acc = l0.hi, last = l0.hi;
  int J = 0;
  ph[0] = 1.0L; beta = c[0];
  for(int k=0;k<n;k++){
    int j = k+1;
    long double num = 0.0L, mx = 0.0L, F;
    for(int i=0;i<=k;i++) num += ph[i]*c[i+1];
    long double al = num/beta, om = 1.0L - al*al;
    if(!(om > 1e-9L)) break;
    nx[0] = 0.0L;
    for(int i=0;i<=k;i++) nx[i+1] = ph[i];
    for(int i=0;i<=k;i++) nx[i] -= al*ph[k-i];
    for(int i=0;i<=j;i++){ ph[i] = nx[i]; if(fabsl(ph[i]) > mx) mx = fabsl(ph[i]); }
    beta *= om;
    if(!(mx >= 1.0L) || !(mx <= 0x1p40L)) break;            // ph[j] = 1 exactly
    int sh = 58 - ilogbl(mx);
    for(int i=0;i<=j;i++) v[i] = (long long)rintl(ldexpl(ph[i], sh));
    if(v[j] != (1LL << sh)) break;
    if(!tzx_form_hi(j, v, S, &F)) break;
    iv_t U = iv_div_pos(iv_pt(F), iv_mul(a6_ipL_[j], iv_pt(ldexpl(1.0L, 2*sh))));   // form / (L^j s^2)
    if(!iv_ok(U) || !(U.hi > 0.0L)) break;
    iv_t lg = iv_log_pt(U.hi);
    if(!iv_ok(lg)) break;
    acc = a6_up(acc + lg.hi); last = lg.hi; J = j;
  }
  if(J < 1) return 0;
  acc = a6_up(acc + a6_up((long double)(Ns-1-J) * last));
  if(!(acc <= LDBL_MAX)) return 0;
  *out = acc;
  return 1;
}
// Certified upper bounds of log D = log(Delta (U/L)^dl (V/L)^ia) from the Toeplitz product. Needs
// a6x_sums(n). Returns bit 1 when *split is set, bit 2 when *joint is set.
//   split:  log Delta + dl log(Q0_hi/L) + ia log(Q4_hi/L)
//   joint:  add one atom at -1 (dl) and one at +1 (ia) to the measure. The Vandermonde product gives
//           det T' = Delta (U/L)^(2 dl) (V/L)^(2 ia) 4^(dl ia), so  D = sqrt(Delta det T') / 2^(dl ia).
static struct { long long serial; int n, ok; long double v; } a6_ld0_ = { -1, 0, 0, 0.0L };
static int a6x_toep_hi(int n, int ia, int dl, int have_q, long double q0, long double q4, long double *split, long double *joint){
  int got = 0, N = 2*t;
  if(a6_ld0_.serial != a6_serial_ || a6_ld0_.n != n){
    a6_ld0_.serial = a6_serial_; a6_ld0_.n = n;
    a6_ld0_.ok = a6x_logdet_hi(n, a6_S_, N, &a6_ld0_.v);
  }
  if(!a6_ld0_.ok) return 0;
  long double ld0 = a6_ld0_.v;
  if(!ia && !dl){ *split = ld0; return 1; }
  if(have_q){
    long double s = ld0;
    if(dl) s = a6_up(s + a6_up(iv_log_pt(q0).hi - a6_logL_.lo));
    if(ia) s = a6_up(s + a6_up(iv_log_pt(q4).hi - a6_logL_.lo));
    if(s <= LDBL_MAX){ *split = s; got |= 1; }
  }
  __int128 Sp[TZX_MAXN+1]; int ok = 1;
  Sp[0] = (__int128)(N + dl + ia);
  for(int d=1;d<=n && ok;d++){
    __int128 x; int oo = (dl ? ((d&1) ? -1 : 1) : 0) + ia;
    if(__builtin_mul_overflow((__int128)oo, ipowL_[d], &x) || __builtin_add_overflow(a6_S_[d], x, &Sp[d])) ok = 0;
  }
  long double ld1;
  if(ok && a6x_logdet_hi(n, Sp, N + dl + ia, &ld1)){
    long double jt = 0.5L * a6_up(ld0 + ld1);
    if(dl && ia) jt = a6_up(jt - a6_ln2_.lo);
    if(jt <= LDBL_MAX){ *joint = jt; got |= 2; }
  }
  return got;
}

// Run level-n Levinson step (only called if Energy-LP did not already prune E).
// Returns 0 ok, 1 Toeplitz-infeasible.
static inline int vb_levinson(int n){
  int k=n-1;
  if(!tz_ok_[k]) return 0;
  long double num=0.0L;
  for(int i=0;i<=k;i++) num += vb_phi_[k][i]*vb_c_[i+1];
  long double al = num / vb_beta_[k];
  long double om = 1.0L - al*al;
  // Numerical policy (long double, |phi_{k,i}| <= C(k,i), |c_i| <= 2t, beta_k >= 1e-3*2t):
  // the INTENDED error is |alpha error| < 1e-10, so that alpha^2 > 1 + 1e-9 would show infeasibility.
  // That error bound is not derived (docs/reviews/elbowroom_A6_astra_review.md, finding 1), so the float test
  // below is a heuristic threshold, not a certificate. ENUM_Q_TZ_EXACT=1 rejects here only on an
  // exact integer certificate; without one this test does not reject and the Levinson bounds are
  // off for the subtree.
  // 1 - alpha^2 < 1e-3 (near-singular Toeplitz) switches the Levinson-based bounds off
  // for the subtree instead of trusting ill-conditioned logs.
  if(om < -1e-9L){
    if(__builtin_expect(!tz_exact_on,1)) return 1;
    if(__builtin_expect(pm_on,0)){
      pm_proposed_cnt++;
      if(pm_tz_direct_dead(n)){ pm_fast_dead_cnt++; return 1; }
      pm_exact_called_cnt++;
      long double w[64];
      w[0] = 0.0L;
      for(int i=0;i<=k;i++) w[i+1] = vb_phi_[k][i];
      for(int i=0;i<=k;i++) w[i] -= al * vb_phi_[k][k-i];
      int r = tz_exact_infeasible(n, w);
      if(r){ pm_exact_dead_cnt++; pm_reference_gap_cnt++; } else pm_keep_cnt++;
      return r;
    }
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

// ---- A.6 fix first: the float tests above only propose when a switch is on ----
// The cases (ia, dl) of the running mode; A1B0 has two, and the node dies only when both do.
static inline int a6_mode_cases(int *ia, int *dl){
  if(mode==MODE_B0){ ia[0]=0; dl[0]=0; return 1; }
  if(mode==MODE_A0){ ia[0]=1; dl[0]=0; return 1; }
  if(mode==MODE_A1){ ia[0]=1; dl[0]=1; return 1; }
  if(mode==MODE_B1){ ia[0]=0; dl[0]=1; return 1; }
  ia[0]=1; dl[0]=1; ia[1]=0; dl[1]=0; return 2;
}
// After a refused energy proposal the level-n running sums must be complete (the float test returns early).
static void en_refill(int n, int need1, double *ck0, double *ck1){
  *ck0 = ck_level(0, n);
  *ck1 = (need1 && ck_nvar > 1) ? ck_level(1, n) : *ck0;
}
// Energy test of a plain mode proposed "node dead": 1 when every case of the mode is proven dead.
static int __attribute__((noinline)) en_mode_ok(int n, double *ck0, double *ck1){
  int ia[2], dl[2], nc = a6_mode_cases(ia, dl);
  for(int a=0;a<nc;a++){
    if(__builtin_expect(pm_on,0)){
      pm_proposed_cnt++;
      if(pm_en_case_dead(n, ia[a], dl[a], 1)){ pm_fast_dead_cnt++; continue; }
      pm_exact_called_cnt++;
      if(en_confirm(0, n, ia[a], dl[a], A6_Q, -1, 0.0L)){ pm_exact_dead_cnt++; pm_reference_gap_cnt++; continue; }
      pm_keep_cnt++;
      en_refill(n, mode!=MODE_B0, ck0, ck1);
      return 0;
    }
    if(!en_confirm(0, n, ia[a], dl[a], A6_Q, -1, 0.0L)){ en_refill(n, mode!=MODE_B0, ck0, ck1); return 0; }
  }
  return 1;
}
// Energy test of the A1/B0 mask proposed to clear bits: give back every bit that is not proven dead.
static int __attribute__((noinline)) en_mask_fix(int n, int before, int *mask_io, double *ck0, double *ck1){
  int cm = *mask_io, gone = before & ~cm, back = 0;
  for(int b=0; b<2; b++){
    int bit = (b == 0) ? ALIVE_A1 : ALIVE_B0, ia = (b == 0) ? 1 : 0, dl = (b == 0) ? 1 : 0;
    if(!(gone & bit)) continue;
    int dead_b = 0;
    if(__builtin_expect(pm_on,0)){
      pm_proposed_cnt++;
      if(pm_en_case_dead(n, ia, dl, 1)){ pm_fast_dead_cnt++; dead_b = 1; }
      else {
        pm_exact_called_cnt++;
        dead_b = en_confirm(0, n, ia, dl, A6_Q, -1, 0.0L);
        if(dead_b){ pm_exact_dead_cnt++; pm_reference_gap_cnt++; } else { pm_keep_cnt++; pm_restored_bits_cnt++; }
      }
    } else {
      dead_b = en_confirm(0, n, ia, dl, A6_Q, -1, 0.0L);
    }
    if(!dead_b) back |= bit;
  }
  if(back){ cm |= back; en_refill(n, (cm & ALIVE_A1) != 0, ck0, ck1); *mask_io = cm; }
  return (cm == 0);
}
// The Toeplitz test proposed "case dead" from min(energy bound, Toeplitz bound).
//   ENUM_Q_TZP_EXACT=1: both parts must be certified.
//   Without it only a certified energy bound can confirm. A float Toeplitz rejection is never accepted
//   (it was, with ENUM_Q_EN_EXACT=1 alone: A6_fix_first_astra_review.md, High 3). Any switch now turns
//   on TZP_EXACT too, so the second branch is reached only by the unit tests.
static int __attribute__((noinline)) a6_toep_case_ok(int n, int ia, int dl, double Q0_max, double Q4_max){
  (void)Q0_max; (void)Q4_max;
  if(__builtin_expect(pm_on,0)){
    pm_proposed_cnt++;
    if(pm_toep_case_dead(n, ia, dl)){ pm_fast_dead_cnt++; return 1; }
    pm_exact_called_cnt++;
    if(tzp_confirm(n, ia, dl)){ pm_exact_dead_cnt++; pm_reference_gap_cnt++; return 1; }
    pm_keep_cnt++;
    return 0;
  }
  if(tzp_exact_on) return tzp_confirm(n, ia, dl);
  return en_confirm(0, n, ia, dl, A6_Q, -1, 0.0L);
}
static int __attribute__((noinline)) a6_toep_mode_ok(int n, double Q0_max, double Q4_max){
  int ia[2], dl[2], nc = a6_mode_cases(ia, dl);
  for(int a=0;a<nc;a++) if(!a6_toep_case_ok(n, ia[a], dl[a], Q0_max, Q4_max)) return 0;
  return 1;
}
static int __attribute__((noinline)) a6_toep_mask_fix(int n, int before, int *mask_io, double Q0_max, double Q4_max){
  int cm = *mask_io, gone = before & ~cm;
  if((gone & ALIVE_A1) && !a6_toep_case_ok(n, 1, 1, Q0_max, Q4_max)) cm |= ALIVE_A1;
  if((gone & ALIVE_B0) && !a6_toep_case_ok(n, 0, 0, Q0_max, Q4_max)) cm |= ALIVE_B0;
  *mask_io = cm;
  return (cm == 0);
}

// Range cut of a plain mode: every case of the mode must be proven dead on a side that is cut.
static void __attribute__((noinline)) en_range_mode(int n, long long Emin, long long Emax, long long *lo, long long *hi){
  int ia[2], dl[2], nc = a6_mode_cases(ia, dl);
  en_range_fix(n, nc, ia, dl, Emin, Emax, lo, hi);
}
// Range cut of the A1/B0 mask: each alternative has its own window [elo[a], ehi[a]]; an alternative the
// float dropped is given back with the whole range unless "nothing left" is proven for it.
static void __attribute__((noinline)) en_range_mask(int n, int before, int *mask_io, long long Emin, long long Emax,
                                                    long long *elo, long long *ehi, long long *lo, long long *hi){
  static const int IA[2] = {1, 0}, DL[2] = {1, 0};            // alternative 0 = A1, alternative 1 = B0
  int cm = *mask_io;
  *lo = Emax + 1; *hi = Emin - 1;
  for(int a=0;a<2;a++){
    if(!(before & (1 << a))) continue;
    if(!(cm & (1 << a))){ elo[a] = Emax + 1; ehi[a] = Emin - 1; }
    en_range_fix(n, 1, &IA[a], &DL[a], Emin, Emax, &elo[a], &ehi[a]);
    if(elo[a] > ehi[a] || elo[a] > Emax || ehi[a] < Emin){ cm &= ~(1 << a); continue; }
    cm |= (1 << a);
    if(elo[a] < *lo) *lo = elo[a];
    if(ehi[a] > *hi) *hi = ehi[a];
  }
  *mask_io = cm;
}
// Level-1 energy test (no endpoint maxima at this level): returns 1 when the slice is proven dead.
static int __attribute__((noinline)) en_level1_fix(int before, int *mask_io){
  if(mode==MODE_A1B0 && a1b0_alive_on){
    int cm = *mask_io, gone = before & ~cm;
    for(int b=0; b<2; b++){
      int bit = (b == 0) ? ALIVE_A1 : ALIVE_B0, ia = (b == 0) ? 1 : 0, dl = (b == 0) ? 1 : 0;
      if(!(gone & bit)) continue;
      int dead_b = 0;
      if(__builtin_expect(pm_on,0)){
        pm_proposed_cnt++;
        if(pm_en_case_dead(1, ia, dl, 0)){ pm_fast_dead_cnt++; dead_b = 1; }
        else {
          pm_exact_called_cnt++;
          dead_b = en_confirm(0, 1, ia, dl, 0, -1, 0.0L);
          if(dead_b){ pm_exact_dead_cnt++; pm_reference_gap_cnt++; } else { pm_keep_cnt++; pm_restored_bits_cnt++; }
        }
      } else {
        dead_b = en_confirm(0, 1, ia, dl, 0, -1, 0.0L);
      }
      if(!dead_b) cm |= bit;
    }
    *mask_io = cm;
    return (cm == 0);
  }
  int ia[2], dl[2], nc = a6_mode_cases(ia, dl);
  for(int a=0;a<nc;a++){
    if(__builtin_expect(pm_on,0)){
      pm_proposed_cnt++;
      if(pm_en_case_dead(1, ia[a], dl[a], 0)){ pm_fast_dead_cnt++; continue; }
      pm_exact_called_cnt++;
      if(en_confirm(0, 1, ia[a], dl[a], 0, -1, 0.0L)){ pm_exact_dead_cnt++; pm_reference_gap_cnt++; continue; }
      pm_keep_cnt++;
      return 0;
    }
    if(!en_confirm(0, 1, ia[a], dl[a], 0, -1, 0.0L)) return 0;
  }
  return 1;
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

    if(astra_dfs(ctx, m + 1)) return 1;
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

  return astra_dfs(&ctx, 1);
}

// ENUM_Q_AM_EXACT=1: the moment search (astra_dfs) works in double precision, with float thresholds
// on its positivity and interval tests (A6_903_906_astra_recheck.md, the open High item). With the
// switch on, "no feasible moment sequence" only PROPOSES that case (is_A, delta) is dead. It stands
// only when the certified energy and Toeplitz bounds prove the same case dead from exact integers
// (a6x_case_dead). No certified form of the moment search itself exists yet, so any other proposal
// keeps the case and is counted (am_exact_refuse).
static int __attribute__((noinline)) am_confirm(int n, int ia, int dl){
  int why = 0;
  am_exact_calls++;
  if(a6x_case_dead(n, ia, dl, A6_Q | A6_TOEP, -1, 0.0L, &why)){ am_exact_confirm++; return 1; }
  if(why == 0) am_exact_guard++; else am_exact_refuse++;
  return 0;
}
static inline int am_branch_feasible(int n, int is_A, int delta, double logD, double Q0_max, double Q4_max){
  int f = astra_branch_feasible(n, is_A, delta, logD, Q0_max, Q4_max);
  if(f || __builtin_expect(!am_exact_on,1)) return f;
  if(__builtin_expect(pm_on,0)) return !pm_am_confirm(n, is_A, delta);
  return !am_confirm(n, is_A, delta);
}
static inline int astra_mode_prune(int n, double Q0_max, double Q4_max, double ck0, double ck1, int *mask_io){
  astra_calls++;
  if(mode==MODE_A0){
    double lD = vb_ck_logD(1,0,ck1,ck0,Q0_max,Q4_max);
    if(tz_ok_[n]) lD = fmin(lD, vb_toep_logD(n,1,0,Q0_max,Q4_max));
    return !am_branch_feasible(n, 1, 0, lD, Q0_max, Q4_max);
  }
  if(mode==MODE_A1){
    double lD = vb_ck_logD(1,1,ck1,ck0,Q0_max,Q4_max);
    if(tz_ok_[n]) lD = fmin(lD, vb_toep_logD(n,1,1,Q0_max,Q4_max));
    return !am_branch_feasible(n, 1, 1, lD, Q0_max, Q4_max);
  }
  if(mode==MODE_B0){
    double lD = vb_ck_logD(0,0,ck0,ck0,Q0_max,Q4_max);
    if(tz_ok_[n]) lD = fmin(lD, vb_toep_logD(n,0,0,Q0_max,Q4_max));
    return !am_branch_feasible(n, 0, 0, lD, Q0_max, Q4_max);
  }
  if(mode==MODE_B1){
    double lD = vb_ck_logD(0,1,ck1,ck0,Q0_max,Q4_max);
    if(tz_ok_[n]) lD = fmin(lD, vb_toep_logD(n,0,1,Q0_max,Q4_max));
    return !am_branch_feasible(n, 0, 1, lD, Q0_max, Q4_max);
  }
  if(mask_io){
    int cm = *mask_io;
    if(cm & ALIVE_A1){
      double lDA = vb_ck_logD(1,1,ck1,ck0,Q0_max,Q4_max);
      if(tz_ok_[n]) lDA = fmin(lDA, vb_toep_logD(n,1,1,Q0_max,Q4_max));
      if(am_branch_feasible(n, 1, 1, lDA, Q0_max, Q4_max)) return 0;
      cm &= ~ALIVE_A1;
    }
    if(cm & ALIVE_B0){
      double lDB = vb_ck_logD(0,0,ck0,ck0,Q0_max,Q4_max);
      if(tz_ok_[n]) lDB = fmin(lDB, vb_toep_logD(n,0,0,Q0_max,Q4_max));
      if(am_branch_feasible(n, 0, 0, lDB, Q0_max, Q4_max)){ *mask_io = cm; return 0; }
      cm &= ~ALIVE_B0;
    }
    *mask_io = cm;
    return 1;
  }
  // MODE_A1B0: prune only if BOTH A1 and B0 are infeasible
  double lDA = vb_ck_logD(1,1,ck1,ck0,Q0_max,Q4_max);
  if(tz_ok_[n]) lDA = fmin(lDA, vb_toep_logD(n,1,1,Q0_max,Q4_max));
  if(am_branch_feasible(n, 1, 1, lDA, Q0_max, Q4_max)) return 0;
  double lDB = vb_ck_logD(0,0,ck0,ck0,Q0_max,Q4_max);
  if(tz_ok_[n]) lDB = fmin(lDB, vb_toep_logD(n,0,0,Q0_max,Q4_max));
  return !am_branch_feasible(n, 0, 0, lDB, Q0_max, Q4_max);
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

// ---- ENUM_Q_EN_EXACT, tail part: the dual bound again, on exact rows ----
// docs/reviews/A6_fix_first_design.md, "Tail penalty". Claim (elbowroom_A6_astra_review.md, "Proven - the affine
// tail in isolation"): at level n with A_n = x0 + X, for ANY real vector lam on the rows k = n+1..2n-1,
//   sum_k w_k (c_k + o_k)^2  >=  ( |lam.(b + X g)| - sum_i B_i |(G^T lam)_i| )_+^2 / sum_k lam_k^2 / w_k
// for every completion with |A_j| <= B_j = L C(2t, j). Here the rows are built again from E_0..E_{n-1}
// in checked __int128, w_k is replaced by the lower bound -khi_k of the enclosed bank (a row with
// khi_k = 0 is left out, which is lam_k = 0), lam = lb + X lg are the float code's two vectors taken as
// exact numbers, and every sum is an outward interval. The float coefficients tp_cf_ and the pads
// gam, 2.78e-17, 1e-12 play no part.
// Exact rows of a level-n node, from E_0..E_{n-1}:  L^k c_k = base[k] + sum_i g[k][i] A_{n+i}  for
// k = n+1..kok (i = 0 is A_n, i >= 1 the later unknowns), every step overflow-checked.
typedef struct { int kok; __int128 base[64], g[64][TPU+1]; } a6r_t;
static void a6r_rows(int n, int kmax, a6r_t *R){
  int p = n-1, u = t-n, K = 2*p+1, ovf = 0;
  R->kok = 0;
  if(p < 1 || u < 1 || u > TPU || n > TZX_MAXN || E_[0] != (long long)L) return;
  if(kmax > K) kmax = K;
  if(kmax > 63) kmax = 63;
  __int128 A[TZX_MAXN+1], S[TZX_MAXN+1], H[TZX_MAXN+1], CN[64], x, y;
  if(!tzx_power_sums(p, A, S)) return;
  H[0] = 1;                                                 // H_j = L^j h_j,  1/P_p = sum h_j z^j
  for(int j=1;j<=p;j++){
    __int128 acc = 0;
    for(int i=1;i<=j;i++){
      if(ipowL_[i-1] <= 0) return;
      ovf |= __builtin_mul_overflow(A[i], ipowL_[i-1], &x);
      ovf |= __builtin_mul_overflow(x, H[j-i], &x);
      ovf |= __builtin_add_overflow(acc, x, &acc);
    }
    ovf |= __builtin_sub_overflow((__int128)0, acc, &H[j]);
    if(ovf) return;
  }
  for(int k=1;k<=p;k++) CN[k] = S[k];
  for(int k=p+1;k<=kmax;k++){
    __int128 acc = 0;                                       // L^k c_k of the truncation P_p
    if(ipowL_[k] <= 0) return;
    for(int i=1;i<=p;i++){
      ovf |= __builtin_mul_overflow(A[i], ipowL_[i-1], &x);
      ovf |= __builtin_mul_overflow(x, CN[k-i], &x);
      ovf |= __builtin_add_overflow(acc, x, &acc);
    }
    ovf |= __builtin_sub_overflow((__int128)0, acc, &CN[k]);
    if(ovf) return;
    if(k == n) continue;
    __int128 base = CN[k], *g = R->g[k];
    for(int i=0;i<=u;i++) g[i] = 0;
    for(int j=n;j<=k;j++){                                  // c_k = c_k(P_p) - k sum_{j=n..k} (A_j/L) h_{k-j},  A_j = A_{2t-j}
      int jp = (j <= t) ? j : 2*t - j;
      if(jp < 1) return;
      ovf |= __builtin_mul_overflow((__int128)k, ipowL_[j-1], &x);
      ovf |= __builtin_mul_overflow(x, H[k-j], &x);
      if(jp < n){ ovf |= __builtin_mul_overflow(x, A[jp], &y); ovf |= __builtin_sub_overflow(base, y, &base); }
      else ovf |= __builtin_sub_overflow(g[jp-n], x, &g[jp-n]);
    }
    if(ovf) return;
    R->base[k] = base;
    R->kok = k;
  }
}
// Row k as intervals for A_n = x0 + X and case (ia, dl):  c_k + o_k = bb + X gx + sum_i G_i A_{n+1+i}.
static int a6r_row_iv(const a6r_t *R, int n, int k, __int128 x0, int ia, int dl, iv_t *bb, iv_t *gx, iv_t *G){
  int u = t-n, ovf = 0, oo = (dl ? ((k&1) ? -1 : 1) : 0) + ia;   // oo = twice the charge offset o_k
  __int128 x, b;
  if(k <= n || k > R->kok || ipowL_[k] <= 0) return 0;
  ovf |= __builtin_mul_overflow(R->g[k][0], x0, &x);
  ovf |= __builtin_add_overflow(R->base[k], x, &b);
  ovf |= __builtin_mul_overflow((__int128)2, b, &b);
  ovf |= __builtin_mul_overflow((__int128)oo, ipowL_[k], &x);
  ovf |= __builtin_add_overflow(b, x, &b);
  if(ovf) return 0;
  *bb = iv_div_pos(iv_i128(b), iv_mul(iv_pt(2.0L), a6_ipL_[k]));
  *gx = iv_div_pos(iv_i128(R->g[k][0]), a6_ipL_[k]);
  for(int i=0;i<u;i++) G[i] = iv_div_pos(iv_i128(R->g[k][i+1]), a6_ipL_[k]);
  return 1;
}
static int a6_bhi(int n, long double *Bhi){                  // |A_{n+1+i}| <= L C(2t, n+1+i), rounded up
  __int128 x;
  for(int i=0;i<t-n && i<TPU;i++){
    if(__builtin_mul_overflow(ibinom_[2*t][n+1+i], (__int128)L, &x)) return 0;
    Bhi[i] = iv_i128(x).hi;
    if(!(Bhi[i] <= LDBL_MAX)) return 0;
  }
  return 1;
}
typedef struct {
  int have, built, ok, nr, ia, dl;
  __int128 x0;
  unsigned char k[64];
  long double lb[64], lg[64], Bhi[TPU];
  long long key[TZX_MAXN+1];
  iv_t N0, N1, N2, D0, D1, D2, EB[TPU], EG[TPU];
} a6t_rec_t;
static a6t_rec_t a6t_[TZX_MAXN+1][4][2];
static void a6l_reset(int n);
static long long pm_tail_resets = 0;                    // per-prefix resets of the tail/lattice tables
static long long pm_tail_builds = 0, pm_tail_parts = 0, pm_tail_parts_ok = 0;   // shared tail rows: built vs used (diagnostics)
static void a6t_reset(int n){
  if(n < 0 || n > TZX_MAXN) return;
  pm_tail_resets++;
  for(int q=0;q<4;q++) for(int v=0;v<2;v++) a6t_[n][q][v].have = 0;
  a6l_reset(n);
}
static void a6t_store(int n, int q, int v, __int128 x0, int nr, const int *rows, const long double *lb, const long double *lg){
  if(n < 0 || n > TZX_MAXN || q < 0 || q >= 4 || v < 0 || v >= 2 || nr < 1 || nr > 64) return;
  a6t_rec_t *r = &a6t_[n][q][v];
  r->have = 1; r->built = 0; r->ok = 0; r->nr = nr; r->x0 = x0;
  for(int a=0;a<nr;a++){ r->k[a] = (unsigned char)(n + 1 + rows[a]); r->lb[a] = lb[a]; r->lg[a] = lg[a]; }
}
static void a6t_build(a6t_rec_t *r, int n, int q, int ia, int dl){
  int u = t-n, m = tp_mem_[q], kmax = 0;
  pm_tail_builds++;
  r->built = 1; r->ok = 0; r->ia = ia; r->dl = dl;
  for(int i=1;i<n;i++) r->key[i] = E_[i];
  if(u < 1 || u > TPU || m < 0 || m >= ck_nb) return;
  a6_mem_t *mm = &a6_mem_[m];
  if(!mm->ready) a6_member_init(m);
  if(!mm->ok || !a6_bhi(n, r->Bhi)) return;
  for(int a=0;a<r->nr;a++) if(r->k[a] > kmax) kmax = r->k[a];
  a6r_t R;
  a6r_rows(n, kmax, &R);
  iv_t z = iv_pt(0.0L);
  r->N0 = r->N1 = r->N2 = r->D0 = r->D1 = r->D2 = z;
  for(int i=0;i<u;i++) r->EB[i] = r->EG[i] = z;
  for(int a=0;a<r->nr;a++){
    int k = r->k[a];
    long double wlo = (k < 64) ? -mm->khi[k] : 0.0L, lb = r->lb[a], lg = r->lg[a];
    if(!(fabsl(lb) <= LDBL_MAX) || !(fabsl(lg) <= LDBL_MAX)) return;
    if(!(wlo > 0.0L) || (lb == 0.0L && lg == 0.0L)) continue;   // the row is left out: lam_k = 0
    iv_t bb, gx, G[TPU], LB = iv_pt(lb), LG = iv_pt(lg), W = iv_pt(wlo);
    if(!a6r_row_iv(&R, n, k, r->x0, ia, dl, &bb, &gx, G)) return;
    r->N0 = iv_add(r->N0, iv_mul(LB, bb));
    r->N1 = iv_add(r->N1, iv_add(iv_mul(LB, gx), iv_mul(LG, bb)));
    r->N2 = iv_add(r->N2, iv_mul(LG, gx));
    for(int i=0;i<u;i++){
      r->EB[i] = iv_add(r->EB[i], iv_mul(LB, G[i]));
      r->EG[i] = iv_add(r->EG[i], iv_mul(LG, G[i]));
    }
    r->D0 = iv_add(r->D0, iv_div_pos(iv_sqr(LB), W));
    r->D1 = iv_add(r->D1, iv_div_pos(iv_mul(LB, LG), W));
    r->D2 = iv_add(r->D2, iv_div_pos(iv_sqr(LG), W));
  }
  if(!iv_ok(r->N0) || !iv_ok(r->N1) || !iv_ok(r->N2) || !iv_ok(r->D0) || !iv_ok(r->D1) || !iv_ok(r->D2)) return;
  for(int i=0;i<u;i++) if(!iv_ok(r->EB[i]) || !iv_ok(r->EG[i])) return;
  r->ok = 1;
}
// The two parts of the dual bound for the candidate in E_[1..n]: *nl <= |lam.r| for every completion
// in the box, and *dhi >= sum lam_k^2 / w_k, with lam = lb + X lg. Returns 1 when both are positive.
static int a6t_parts(int n, int q, int v, int ia, int dl, __int128 *Xout, long double *nl_out, long double *dhi){
  if(n < 2 || n > TZX_MAXN || n >= t || q < 0 || q >= tp_nm || v < 0 || v >= 2) return 0;
  pm_tail_parts++;
  a6t_rec_t *r = &a6t_[n][q][v];
  if(!r->have || !a6x_sums(n)) return 0;
  int same = r->built && r->ia == ia && r->dl == dl, u = t-n;
  for(int i=1;i<n && same;i++) if(r->key[i] != E_[i]) same = 0;
  if(!same) a6t_build(r, n, q, ia, dl);
  if(!r->ok) return 0;
  __int128 X;
  if(__builtin_sub_overflow(a6_A_[n], r->x0, &X) || X > ((__int128)1<<52) || X < -((__int128)1<<52)) return 0;
  iv_t x = iv_pt((long double)(long long)X), x2 = iv_sqr(x);
  long double nl = iv_abs_lo(iv_add(iv_add(r->N0, iv_mul(r->N1, x)), iv_mul(r->N2, x2)));
  for(int i=0;i<u;i++) nl = a6_dn(nl - a6_up(iv_abs_hi(iv_add(r->EB[i], iv_mul(r->EG[i], x))) * r->Bhi[i]));
  iv_t den = iv_add(iv_add(r->D0, iv_mul(iv_mul(iv_pt(2.0L), r->D1), x)), iv_mul(r->D2, x2));
  if(!(nl > 0.0L) || !iv_ok(den) || !(den.hi > 0.0L)) return 0;
  *Xout = X; *nl_out = nl; *dhi = den.hi;
  pm_tail_parts_ok++;
  return 1;
}
// Certified lower bound of the tail energy of member tp_mem_[q] for the candidate in E_[1..n].
// Returns 1 with *pen > 0, else 0 (nothing certified; the caller then has no penalty).
static int a6t_pen_lo(int n, int q, int v, int ia, int dl, long double *pen){
  __int128 X; long double nl, dhi;
  if(!a6t_parts(n, q, v, ia, dl, &X, &nl, &dhi)) return 0;
  long double pl = a6_dn(a6_dn(nl*nl) / dhi);
  if(!(pl > 0.0L) || !(pl <= LDBL_MAX)) return 0;
  *pen = pl;
  return 1;
}

// ---- ENUM_Q_LAT_EXACT=1: the lattice rejection again, with the joint factor ----
// docs/reviews/A6_fix_first_design.md, "Lattice". The float test deducts the boxed dual penalty and then
// charges the projected coordinates as if the two were orthogonal parts of one norm; the review shows
// that needs a joint inequality (finding 2). Here: for ANY real vectors lam_0..lam_J on the tail rows and
// the functionals l_j(x) = lam_j . r(x) of the exact residual rows r,
//   sum_j l_j(x)^2  <=  Lam * sum_k w_k r_k(x)^2,   Lam >= lambda_max of the Gram matrix (lam_i^T W^-1 lam_j),
// and Lam is bounded by the largest absolute row sum of that matrix, rounded outward. The lam_j are the
// float code's dual vector (scaled) and its projection directions sw * Q_z, taken as exact numbers.
// Every lift of the case has sum_k w_k r_k^2 <= slack (a6x_slack), so every completion with
// sum_j l_j(x)^2 > Lam * slack is excluded. The integer points inside are listed with outward intervals;
// a point that is left is tested with ALL its exact power sums up to 2t-1. The rejection stands only
// when no point is left. A budget, a guard or a surviving point keeps the case.
typedef struct {
  int have, built[2], ok[2], nr, u, ia[2], dl[2];
  unsigned char k[64];
  long double lam[TPU][64], Bhi[TPU];
  long long key[2][TZX_MAXN+1];
  iv_t gam[TPU][TPU], a1[TPU], gq[TPU][TPU];
  iv_t a0[2][TPU], p0[2][TPU], p1[2][TPU];
} a6l_rec_t;
static a6l_rec_t a6l_[TZX_MAXN+1];
static void a6l_reset(int n){ if(n >= 0 && n <= TZX_MAXN) a6l_[n].have = 0; }
static void a6l_store(int n, int u, int nr, const int *rows, const long double *sw, double Qd[][64]){
  if(n < 0 || n > TZX_MAXN || u < 1 || u > TPU || nr < 1 || nr > 64) return;
  a6l_rec_t *r = &a6l_[n];
  r->have = 1; r->built[0] = r->built[1] = 0; r->nr = nr; r->u = u;
  for(int a=0;a<nr;a++){
    r->k[a] = (unsigned char)(n + 1 + rows[a]);
    for(int z=0;z<u;z++) r->lam[z][a] = sw[a] * (long double)Qd[z][a];
  }
}
static void a6l_build(a6l_rec_t *r, int n, int v, int ia, int dl, const a6t_rec_t *tr){
  int u = t-n, m = tp_mem_[0], kmax = 0;
  r->built[v] = 1; r->ok[v] = 0; r->ia[v] = ia; r->dl[v] = dl;
  for(int i=1;i<n;i++) r->key[v][i] = E_[i];
  if(u != r->u || u < 1 || u > TPU || m < 0 || m >= ck_nb || !tr->have || tr->nr != r->nr) return;
  a6_mem_t *mm = &a6_mem_[m];
  if(!mm->ready) a6_member_init(m);
  if(!mm->ok || !a6_bhi(n, r->Bhi)) return;
  for(int a=0;a<r->nr;a++){ if(r->k[a] != tr->k[a]) return; if(r->k[a] > kmax) kmax = r->k[a]; }
  a6r_t R;
  a6r_rows(n, kmax, &R);
  iv_t zr = iv_pt(0.0L);
  for(int z=0;z<u;z++){
    r->a0[v][z] = r->a1[z] = r->p0[v][z] = r->p1[v][z] = zr;
    for(int i=0;i<u;i++) r->gam[z][i] = r->gq[z][i] = zr;
  }
  for(int a=0;a<r->nr;a++){
    int k = r->k[a], any = 0;
    long double wlo = (k < 64) ? -mm->khi[k] : 0.0L;
    for(int z=0;z<u;z++){ if(!(fabsl(r->lam[z][a]) <= LDBL_MAX)) return; any |= (r->lam[z][a] != 0.0L); }
    if(!(fabsl(tr->lb[a]) <= LDBL_MAX) || !(fabsl(tr->lg[a]) <= LDBL_MAX)) return;
    if(!(wlo > 0.0L)) continue;                             // the row is left out of every vector (as in a6t_build)
    if(!any) continue;
    iv_t bb, gx, G[TPU], W = iv_pt(wlo);
    if(!a6r_row_iv(&R, n, k, tr->x0, ia, dl, &bb, &gx, G)) return;
    for(int z=0;z<u;z++){
      iv_t lz = iv_pt(r->lam[z][a]);
      if(r->lam[z][a] == 0.0L) continue;
      r->a0[v][z] = iv_add(r->a0[v][z], iv_mul(lz, bb));
      r->a1[z] = iv_add(r->a1[z], iv_mul(lz, gx));
      for(int i=0;i<u;i++) r->gam[z][i] = iv_add(r->gam[z][i], iv_mul(lz, G[i]));
      for(int y=0;y<u;y++) r->gq[z][y] = iv_add(r->gq[z][y], iv_div_pos(iv_mul(lz, iv_pt(r->lam[y][a])), W));
      r->p0[v][z] = iv_add(r->p0[v][z], iv_div_pos(iv_mul(lz, iv_pt(tr->lb[a])), W));
      r->p1[v][z] = iv_add(r->p1[v][z], iv_div_pos(iv_mul(lz, iv_pt(tr->lg[a])), W));
    }
  }
  for(int z=0;z<u;z++){
    if(!iv_ok(r->a0[v][z]) || !iv_ok(r->a1[z]) || !iv_ok(r->p0[v][z]) || !iv_ok(r->p1[v][z])) return;
    for(int i=0;i<u;i++) if(!iv_ok(r->gam[z][i]) || !iv_ok(r->gq[z][i])) return;
  }
  r->ok[v] = 1;
}
typedef struct {
  const a6l_rec_t *r;
  int n, u, ia, dl, m, budget, over, leaf_on;
  long double slack, elow[TPU];
  iv_t al[TPU];
  long long x[TPU];
} a6l_ctx_t;
// A point that the affine rows leave: all its power sums S_k, k = n+1..2t-1, exactly, and the energy of
// those rows from below. Returns 0 when that energy alone is above the room (the point is dead), else 1.
static int a6l_leaf_alive(a6l_ctx_t *c){
  int n = c->n, N = 2*t, kl = (N-1 > 63) ? 63 : N-1, ovf = 0;
  __int128 A[64], S[64], x, acc;
  a6_mem_t *mm = &a6_mem_[c->m];
  long double tl = 0.0L;
  if(N > 62) return 1;
  A[0] = (__int128)L;
  for(int j=1;j<=n;j++){ A[j] = a6_A_[j]; S[j] = a6_S_[j]; }
  for(int i=0;i<c->u;i++) A[n+1+i] = (__int128)c->x[i];
  for(int j=t+1;j<=N;j++) A[j] = A[N-j];
  for(int k=n+1;k<=kl;k++){
    if(ipowL_[k] <= 0) break;
    ovf |= __builtin_mul_overflow((__int128)k, A[k], &x);
    ovf |= __builtin_mul_overflow(x, ipowL_[k-1], &acc);
    for(int i=1;i<k;i++){
      ovf |= __builtin_mul_overflow(A[i], ipowL_[i-1], &x);
      ovf |= __builtin_mul_overflow(x, S[k-i], &x);
      ovf |= __builtin_add_overflow(acc, x, &acc);
    }
    ovf |= __builtin_sub_overflow((__int128)0, acc, &S[k]);
    if(ovf) break;                                          // later rows are left out: that only keeps
    long double wlo = -mm->khi[k];
    if(!(wlo > 0.0L)) continue;
    int oo = (c->dl ? ((k&1) ? -1 : 1) : 0) + c->ia;
    __int128 num;
    if(__builtin_mul_overflow((__int128)2, S[k], &num) || __builtin_mul_overflow((__int128)oo, ipowL_[k], &x) ||
       __builtin_add_overflow(num, x, &num)) continue;
    iv_t x2 = iv_sqr(iv_div_pos(iv_i128(num), iv_mul(iv_pt(2.0L), a6_ipL_[k])));
    if(!iv_ok(x2)) continue;
    tl = a6_dn(tl + a6_dn(wlo * x2.lo));
    if(tl > c->slack) return 0;
  }
  return 1;
}
// Returns 1 when a point may be left (or the budget ran out), 0 when it is proven that none is.
static int a6l_dfs(a6l_ctx_t *c, int z, long double S_rem){
  const a6l_rec_t *r = c->r;
  iv_t s = c->al[z], g = r->gam[z][z];
  for(int i=z+1;i<c->u;i++) s = iv_add(s, iv_mul(r->gam[z][i], iv_pt((long double)c->x[i])));
  if(!iv_ok(s) || !(g.lo > 0.0L) || !(S_rem >= 0.0L) || !(r->Bhi[z] < 4.0e18L)){ c->over = 1; return 1; }
  long double rad = a6_up(a6_up(sqrtl(S_rem)) + c->elow[z]);
  long long bl = (long long)floorl(r->Bhi[z]);
  long double xcd = rintl(-0.5L*(s.lo + s.hi) / g.lo);
  if(!(rad <= LDBL_MAX) || !(xcd == xcd)){ c->over = 1; return 1; }
  long long xc = (xcd > (long double)bl) ? bl : ((xcd < -(long double)bl) ? -bl : (long long)xcd);
  for(int dir=1; dir>=-1; dir-=2){
    // val = s + g x has end points that increase with x (g > 0), so past the first x beyond the
    // window on this side every further x is beyond it too.
    for(long long xv = (dir > 0) ? xc : xc - 1; (dir > 0) ? (xv <= bl) : (xv >= -bl); xv += dir){
      if(--c->budget <= 0){ c->over = 1; return 1; }
      iv_t val = iv_add(s, iv_mul(g, iv_pt((long double)xv)));
      if(!iv_ok(val)){ c->over = 1; return 1; }
      if(dir > 0 ? (val.lo > rad) : (val.hi < -rad)) break;
      long double dv = a6_dn(iv_abs_lo(val) - c->elow[z]), cost = (dv > 0.0L) ? a6_dn(dv*dv) : 0.0L;
      if(cost > S_rem) continue;
      c->x[z] = xv;
      if(z == 0){ if(!c->leaf_on || a6l_leaf_alive(c)) return 1; }
      else if(a6l_dfs(c, z-1, a6_up(S_rem - cost))) return 1;
    }
  }
  return 0;
}
#define A6L_BUDGET 4096
// Result codes of the two functions below: 1 dead (listing), 2 dead (dual bound alone), 0 a point may
// be left, -1 a guard left the question open, -2 the listing budget ran out. Only 1 and 2 reject.
// a6l_solve works on the interval record alone (r->gam, gq, a0, a1, p0, p1, Bhi): x encloses X,
// slack bounds the weighted tail energy of every lift, and (nl, dhi) are the two parts of the dual
// bound when have_dual is set. leaf_on = 0 skips the exact test of a point that is left.
static int a6l_solve(a6l_rec_t *r, int v, int n, int ia, int dl, iv_t x, long double slack,
                     int have_dual, long double nl, long double dhi, int leaf_on, int *left){
  a6l_ctx_t c;
  long double sig = 0.0L, Lam = 0.0L, S;
  int u = r->u;
  if(left) *left = 0;
  if(u < 1 || u > TPU || !(slack >= 0.0L) || !(slack <= LDBL_MAX)) return -1;
  if(have_dual){
    long double pl = a6_dn(a6_dn(nl*nl) / dhi);            // the dual bound alone (one vector needs no factor)
    if(pl > slack) return 2;
    sig = sqrtl(dhi);
    if(!(sig > 0.0L) || !(sig <= LDBL_MAX)) have_dual = 0;
  }
  long double star = have_dual ? a6_up(dhi / a6_dn(sig*sig)) : 0.0L;
  for(int z=0;z<u;z++){
    long double row = 0.0L, pz = 0.0L;
    c.al[z] = iv_add(r->a0[v][z], iv_mul(r->a1[z], x));
    for(int y=0;y<u;y++) row = a6_up(row + iv_abs_hi(r->gq[z][y]));
    if(have_dual){ pz = a6_up(iv_abs_hi(iv_add(r->p0[v][z], iv_mul(r->p1[v][z], x))) / sig); row = a6_up(row + pz); star = a6_up(star + pz); }
    if(!(row <= LDBL_MAX)) return -1;                       // also catches a NaN
    if(row > Lam) Lam = row;
    c.elow[z] = 0.0L;
    for(int i=0;i<z;i++) c.elow[z] = a6_up(c.elow[z] + a6_up(iv_abs_hi(r->gam[z][i]) * r->Bhi[i]));
    if(!iv_ok(c.al[z]) || !(c.elow[z] <= LDBL_MAX)) return -1;
  }
  if(!(star <= LDBL_MAX)) return -1;
  if(star > Lam) Lam = star;
  if(!(Lam > 0.0L) || !(Lam <= LDBL_MAX)) return -1;
  if((double)Lam > lat_exact_gram_max) lat_exact_gram_max = (double)Lam;
  S = a6_up(Lam * slack);
  if(have_dual){ long double pp = a6_dn(nl / sig); S = a6_up(S - a6_dn(pp*pp)); }
  if(!(S <= LDBL_MAX)) return -1;
  if(S < 0.0L) return 2;
  c.r = r; c.n = n; c.u = u; c.ia = ia; c.dl = dl; c.m = tp_mem_[0]; c.budget = A6L_BUDGET; c.over = 0; c.slack = slack;
  c.leaf_on = leaf_on;
  if(a6l_dfs(&c, u-1, S)){
    if(c.over) return -2;
    if(left) *left = 1;
    return 0;
  }
  return 1;
}
// Case (ia, dl), variant index v, candidate in E_[1..n]: is every completion in the box proven to have
// weighted tail energy above slack?  Builds the interval record from the exact rows on first use.
static int a6l_decide(int n, int v, int ia, int dl, long double slack){
  long double nl = 0.0L, dhi = 0.0L;
  __int128 X = 0;
  if(n < 2 || n > TZX_MAXN || n >= t || v < 0 || v >= 2 || tp_nm < 1 || !(slack >= 0.0L)) return -1;
  a6l_rec_t *r = &a6l_[n];
  a6t_rec_t *tr = &a6t_[n][0][v];
  if(!tr->have || !a6x_sums(n)) return -1;
  int have_dual = a6t_parts(n, 0, v, ia, dl, &X, &nl, &dhi);
  if(have_dual && a6_dn(a6_dn(nl*nl) / dhi) > slack) return 2;
  if(!r->have) return 0;
  if(!have_dual && (__builtin_sub_overflow(a6_A_[n], tr->x0, &X) || X > ((__int128)1<<52) || X < -((__int128)1<<52))) return -1;
  int same = r->built[v] && r->ia[v] == ia && r->dl[v] == dl;
  for(int i=1;i<n && same;i++) if(r->key[v][i] != E_[i]) same = 0;
  if(!same) a6l_build(r, n, v, ia, dl, tr);
  if(!r->ok[v]) return -1;
  return a6l_solve(r, v, n, ia, dl, iv_pt((long double)(long long)X), slack, have_dual, nl, dhi, 1, NULL);
}
// The float lattice test proposed "case (ia, dl) is dead for this candidate" (variant index v).
static int __attribute__((noinline)) lat_confirm(int n, int v, int ia, int dl){
  long double slack = 0.0L;
  int sl, rc;
  lat_exact_calls++;
  if(n < 2 || n > TZX_MAXN || n >= t || v < 0 || v >= 2 || tp_nm < 1){ lat_exact_guard++; return 0; }
  sl = a6x_slack(n, ia, dl, tp_mem_[0], &slack);
  if(sl == 2 || (sl == 1 && slack < 0.0L)){ lat_exact_confirm++; lat_exact_tail++; return 1; }
  if(sl != 1){ lat_exact_guard++; return 0; }
  rc = a6l_decide(n, v, ia, dl, slack);
  if(rc > 0){ lat_exact_confirm++; if(rc == 2) lat_exact_tail++; return 1; }
  if(rc == -2) lat_exact_budget++; else if(rc == -1) lat_exact_guard++; else lat_exact_refuse++;
  return 0;
}
static inline void a6_vcase(int vv, int *ia, int *dl){        // the case behind a tail variant
  if(mode==MODE_A1B0){ *ia = vv; *dl = vv; }
  else { *ia = (mode==MODE_A0 || mode==MODE_A1); *dl = (mode==MODE_A1 || mode==MODE_B1); }
}

// A float tail test proposed "case (ia, dl) is dead for this candidate" (early test or whole test).
// It stands when one tail member proves it with its certified penalty.
static int __attribute__((noinline)) en_tail_ok(int n, int v, int ia, int dl){
  int ok = 0, guard = 1, why;
  for(int q=0;q<tp_nm && !ok;q++){
    long double pen;
    if(!a6t_pen_lo(n, q, v, ia, dl, &pen)) continue;
    ok = a6x_case_dead(n, ia, dl, A6_Q, tp_mem_[q], pen, &why);
    if(why != 0) guard = 0;
  }
  en_exact_calls++; en_tail_calls++;
  if(ok){ en_exact_confirm++; en_tail_confirm++; }
  else if(guard) en_exact_guard++; else en_exact_refuse++;
  return ok;
}

// ========================================================================================================
// Shared parent-proof engine for ENUM_Q_ELBOWROOM_MARGINS=1 (ASTRA #1013 design, sections 1-8)
// ========================================================================================================
#if defined(__GNUC__) && !defined(__clang__)
#pragma GCC push_options
#pragma GCC optimize("fp-contract=off")
#endif

// ---- Section 1: hot binary64 log (128-anchor outward enclosure) ----
static piv_t piv_log_pt(double p){
  if(!(p > 0.0) || !(p <= DBL_MAX) || !pm_loga_ok_) return piv_bad();
  int e; double m = frexp(p, &e);                           // exact, m in [0.5, 1), normalizes subnormals
  m *= 2.0; e -= 1;                                         // exact, m in [1, 2)
  int j = (int)((m - 1.0) * 128.0);                         // exact, 0 <= j <= 127
  if(j < 0) j = 0;
  if(j > 127) j = 127;
  double a = 1.0 + (double)j * (1.0 / 128.0);               // exact dyadic
  double diff = m - a;                                      // exact (Sterbenz)
  if(!(diff >= 0.0) || !(diff <= 1.0 / 128.0)) return piv_bad();
  piv_t z = piv_div_pos(piv_pt(diff), piv_add(piv_pt(m), piv_pt(a)));
  piv_t z2 = piv_sqr(z);
  if(!piv_ok(z2) || !(z2.hi <= 1.53e-5)) return piv_bad();
  static piv_t i3, i5, i7, i9;
  static int iok = 0;
  if(!iok){
    i3 = piv_div_pos(piv_pt(1.0), piv_pt(3.0));
    i5 = piv_div_pos(piv_pt(1.0), piv_pt(5.0));
    i7 = piv_div_pos(piv_pt(1.0), piv_pt(7.0));
    i9 = piv_div_pos(piv_pt(1.0), piv_pt(9.0));
    iok = 1;
  }
  piv_t P = piv_add(piv_mul(i7, z2), i5);
  P = piv_add(piv_mul(P, z2), i3);
  P = piv_add(piv_mul(P, z2), piv_pt(1.0));
  piv_t z4 = piv_sqr(z2), z8 = piv_sqr(z4);
  piv_t T = piv_mul(i9, piv_div_pos(z8, piv_sub(piv_pt(1.0), z2)));
  if(!piv_ok(P) || !piv_ok(T)) return piv_bad();
  P.hi = pm_up(P.hi + T.hi);
  piv_t at = piv_mul(z, P);
  return piv_add(piv_add(piv_mul(piv_pt((double)e), pm_ln2_), pm_loga_[j]), piv_mul(piv_pt(2.0), at));
}
static inline piv_t piv_log(piv_t x){
  if(!piv_ok(x) || !(x.lo > 0.0)) return piv_bad();
  piv_t a = piv_log_pt(x.lo), b = piv_log_pt(x.hi);
  if(!piv_ok(a) || !piv_ok(b)) return piv_bad();
  return piv_mk(a.lo, b.hi);
}

// ---- Precomputed process-level tables (Section 1, 3, 5) ----
#define PM_MAXN 20
static pm_norm_t pm_NN_lo_, pm_NN2_lo_, pm_NN2_4_lo_;
static pm_norm_t pm_Ldn_hi_[2][2], pm_L2dn_hi_[2][2];
static pm_norm_t pm_lev_suf_[2][2][40];
static piv_t pm_am_base_[ASTRA_NS][64], pm_am_coeff_[ASTRA_NS][64];
static int pm_inited_ = 0;
static double pm_gamma300_hi_ = 0.0, pm_inv1mg300_hi_ = 0.0;

// ---- Slice-level state (rebuilt every E_1 slice) ----
static long long pm_slice_seq_ = 0, pm_frame_seq_ = 0;
static long long pm_f0_num_ = 0;
static piv_t pm_F0_;
static int pm_F0_ok_ = 0;
static double pm_req0_lo_[2][2];
// Certified B1 slice tables (M = N = 2t, bank member 0): endpoint-dual and cube-pair.
static int pm_b1_ed_ok_ = 0, pm_b1_cp_ok_ = 0;
static piv_t pm_ed_const_[ED_COUNT], pm_ed_qgrid_[ED_COUNT][PM_MAXN];
static piv_t pm_cp_const_[2][4], pm_cp_qgrid_[2][4][PM_MAXN];

// ---- Frame structures (Section 1: per-depth ownership, prefix-keyed invalidation) ----
typedef struct {
  int built, ok, parent_dead;
  double p[PM_MAXN];
  double B_hi;
  piv_t C0;
  pm_norm_t P_prev;
  double b_prev;
} pm_tz_p_t;

typedef struct {
  int built, ok, nr, ia, dl, m;
  unsigned char k[64];
  double Bhi[TPU], e0_sum, e1_sum;
  piv_t N0, N1, N2, D0, D1, D2, E0[TPU], E1[TPU];
} pm_dual_p_t;

typedef struct {
  int built, ok, u, m, ia, dl;
  piv_t d[TPU], R[TPU][TPU+2];
  piv_t q2, q1, q0;
} pm_fac_p_t;

typedef struct {
  int built, ok, u, m;
  piv_t d_b, r_bx, r_b1;
  piv_t q2, q1, q0;
  __int128 href0;
} pm_ep_p_t;

// Per-subsystem ancestor read invariants (anc_ok := pm_anc_valid(fr), i.e., matching active
// prefix at depth n-1 with anc->ch.valid && (n==1 || anc->ch.E == E_[n-1])):
//   - bank / tp_bank / res_window: anc_ok && anc->ch.mom_ok && done_flag (bank_done[v] / tp_bank_done[v]) && loss_ok[v][b]
//   - b1_sums:                     anc_ok && anc->ch.mom_ok && anc->ch.b1_done && anc->ch.b1_sums_ok
//   - pm_tz_parent:                anc_ok && anc->ch.mom_ok && anc->ch.tz_P_ok[meas]
//   - pm_parent_begin / pm_lev_child / pm_on_descent: anc_ok && anc->ch.mom_ok && anc->ch.lev_child_ok
//   - cp_mask inheritance:         anc_ok && anc->ch.mom_ok (else safe 3)
typedef struct {
  int valid;
  long long E, parent_frame_id;
  int mom_ok, mom_dead;
  __int128 A_n, S_n;
  piv_t c_n;
  // Energy bank positive-loss sums at level n (variant 0 = plain, 1 = mode charged).
  // Ancestor guard: anc_ok && anc->ch.mom_ok && done_flag && loss_ok[v][b].
  int x2_done[2], x2_ok[2];
  double x2_lo[2];
  int tp_bank_done[2], bank_done[2], b1_done;
  double loss[2][CKB];
  unsigned char loss_ok[2][CKB];
  double U_best[2];
  int has_U[2];
  // Two-sided running sums for B1 signed consumers (member 0, M = N).
  // Ancestor guard: anc_ok && anc->ch.mom_ok && anc->ch.b1_done && anc->ch.b1_sums_ok.
  int b1_sums_ok;
  piv_t s_mm, s_m, s_mh;
  // Endpoint maxima and thresholds
  int q_done, hq0, hq4;
  double q0_hi, q4_hi;
  double req_lo[2][2];
  int req_dead[2][2];
  double logD_hi[2][2];
  int has_logD[2][2];
  double logP_hi[2][2];
  int has_logP[2][2];
  // Certified B1 cube-pair mask (bits 0 and 1); inherited only when anc_ok && anc->ch.mom_ok.
  int cp_mask;
  // Cached child Toeplitz results (per measure 0..3).
  // Ancestor guard (pm_tz_parent): anc_ok && anc->ch.mom_ok && anc->ch.tz_P_ok[meas].
  int tz_done[4], tz_dead[4], tz_b_ok[4], tz_P_ok[4], tz_has_hint[4];
  double tz_b[4], tz_C_mid[4], tz_hint[4][PM_MAXN];
  pm_norm_t tz_P[4], tz_det[4];
  // Interval Levinson state at level n.
  // Ancestor guard (pm_parent_begin / pm_lev_child / pm_on_descent): anc_ok && anc->ch.mom_ok && anc->ch.lev_child_ok.
  int lev_done, lev_dead, lev_alpha_ok, lev_child_ok;
  piv_t lev_alpha, lev_phi[PM_MAXN], lev_beta;
  pm_norm_t lev_prod[2][2], lev_D[2][2];
  // Cached dual penalty [q][v]
  int dual_done[4][2], dual_ok[4][2];
  double dual_pen[4][2];
} pm_child_t;

typedef struct {
  int active, n;
  long long slice_id, frame_id;
  int cfg_t, cfg_L, cfg_mode, cfg_trace;
  long long keyE[PM_MAXN];
  int parent_ok, has_mom_base;
  __int128 A_par[PM_MAXN], S_par[PM_MAXN], azb, sb;
  piv_t c_par[PM_MAXN];
  // Parent interval Levinson h = sum_{i=0}^{n-2} Phi_{n-1,i} c_{i+1}
  int lev_par_ok;
  piv_t lev_h;
  // Parent shared Toeplitz pairs (meas = (ia<<1)|dl)
  pm_tz_p_t tz_p[4];
  // Parent shared tail rows, duals, completed-square factors, and B1 endpoint-first
  int rows_built, rows_ok;
  long long tail_E0;
  __int128 tail_x0;
  double tail_Bhi[TPU];
  a6r_t tail_R;
  pm_dual_p_t dual_p[4][2];
  pm_fac_p_t fac_p[4][2];
  pm_ep_p_t ep_p[4];
  // Active child at level n
  pm_child_t ch;
} pm_frame_t;

static pm_frame_t pm_fr_[PM_MAXN];

static inline int pm_mode_dl(void){ return (mode == MODE_A1 || mode == MODE_B1 || mode == MODE_A1B0); }
static inline int pm_mode_ia(void){ return (mode == MODE_A0 || mode == MODE_A1 || mode == MODE_A1B0); }

// Lower bound on R(e_*) = -(d+N) log L - N log((F - e_*)/N).
// Returns 1 with *out, 2 when F_hi <= e_* (no lift exists), 0 when invalid.
static int pm_req_lo(int ia, int dl, double extra_lo, double *out){
  if(!pm_F0_ok_ || !(extra_lo >= 0.0) || !isfinite(extra_lo)) return 0;
  int N = 2*t, d = N + dl + (ia ? 3 : 2);
  double yhi = pm_up(pm_F0_.hi - extra_lo);
  if(!(yhi <= DBL_MAX)) return 0;
  if(yhi <= 0.0) return 2;
  double qhi = pm_up(yhi / (double)N);
  piv_t lg = piv_log_pt(qhi);
  if(!piv_ok(lg)) return 0;
  piv_t r = piv_sub(piv_neg(piv_mul(piv_pt((double)(d + N)), pm_logL_)), piv_mul(piv_pt((double)N), lg));
  if(!piv_ok(r)) return 0;
  *out = r.lo;
  return 1;
}

// Startup initialization for ENUM_Q_ELBOWROOM_MARGINS=1 (Section 1).
// Refuses unsupported FP environments, S-mode, invalid limits, or bad bank constants.
static int pm_init(void){
  pm_inited_ = 0;
  if(t < 1 || t > 17 || L < 1 || L > 120) return 0;
  if(!CPC_FP_OK || !cpc_fpenv_ok()){ pm_fp_bad_cnt++; return 0; }
  if(!a6x_init()){ pm_fp_bad_cnt++; return 0; }
  // Precompute gamma_300 = 300 u / (1 - 300 u) upwards (u = 2^-53)
  double u300 = 300.0 * 0x1p-53;
  pm_gamma300_hi_ = pm_up(u300 / pm_dn(1.0 - u300));
  pm_inv1mg300_hi_ = pm_up(1.0 / pm_dn(1.0 - pm_gamma300_hi_));
  if(!isfinite(pm_gamma300_hi_) || !isfinite(pm_inv1mg300_hi_)) return 0;
  // Precompute immutable interval bank members once per process configuration
  if(vb_on && mode != MODE_RAW){
    for(int b=0; b<ck_nb; b++){
      if(!a6_mem_[b].ready) a6_member_init(b);
      if(!a6_mem_[b].ok) return 0;
    }
  }
  int N = 2*t;
  pm_NN_lo_ = pm_norm_pow_dn(pm_norm_d((double)N), N);
  pm_NN2_lo_ = pm_norm_mul_dn(pm_NN_lo_, pm_NN_lo_);
  pm_NN2_4_lo_ = pm_NN2_lo_;
  pm_NN2_4_lo_.e += 2;                                      // 4 * N^(2N)
  for(int ia=0; ia<2; ia++) for(int dl=0; dl<2; dl++){
    int d = N + dl + (ia ? 3 : 2);
    pm_Ldn_hi_[ia][dl] = pm_norm_pow_up(pm_norm_d((double)L), d + N);
    pm_L2dn_hi_[ia][dl] = pm_norm_pow_up(pm_norm_d((double)L), 2 * (d + N));
  }
  // Precompute interval Levinson unknown suffixes (Section 3)
  for(int dl=0; dl<2; dl++) for(int ia=0; ia<2; ia++){
    pm_norm_t suf = pm_norm_d((double)(1 << (dl + ia)));
    pm_lev_suf_[dl][ia][N] = suf;
    pm_lev_suf_[dl][ia][N - 1] = suf;
    for(int j=N-2; j>=0; j--){
      int w = N - 1 - j;
      int p = w + ia + ((dl && (j & 1)) ? 1 : 0);
      int q = w + ((dl && !(j & 1)) ? 1 : 0);
      piv_t f1 = piv_div_pos(piv_pt((double)(2 * p)), piv_pt((double)(p + q)));
      piv_t f2 = piv_div_pos(piv_pt((double)(2 * q)), piv_pt((double)(p + q)));
      pm_norm_t t1 = pm_norm_pow_up(pm_norm_d(f1.hi), p);
      pm_norm_t t2 = pm_norm_pow_up(pm_norm_d(f2.hi), q);
      suf = pm_norm_mul_up(suf, pm_norm_mul_up(t1, t2));
      pm_lev_suf_[dl][ia][j] = suf;
    }
  }
  // Precompute certified Fourier minorant tables for pm_am (Section 5)
  for(int si=0; si<ASTRA_NS; si++){
    iv_t sv = iv_pt((long double)astra_s_vals[si]);
    iv_t sq = iv_sqrt_ld(iv_sub(iv_sqr(sv), iv_pt(1.0L)));
    iv_t rho = iv_div_pos(iv_pt(1.0L), iv_add(sv, sq));
    if(!iv_ok(rho) || !(rho.lo > 0.0L) || !(rho.hi < 1.0L)) return 0;
    iv_t log2r = iv_log(iv_mul(iv_pt(2.0L), rho));
    iv_t nl1mr = iv_neg(iv_log(iv_sub(iv_pt(1.0L), rho)));
    iv_t part = iv_pt(0.0L), rp = iv_pt(1.0L);
    pm_am_base_[si][0] = piv_from_iv(iv_sub(iv_neg(log2r), iv_mul(iv_pt(2.0L), nl1mr)));
    pm_am_coeff_[si][0] = piv_pt(0.0);
    for(int r=1; r<64; r++){
      rp = iv_mul(rp, rho);
      part = iv_add(part, iv_div_pos(rp, iv_pt((long double)r)));
      iv_t tail = iv_sub(nl1mr, part);
      if(iv_ok(tail) && tail.lo < 0.0L) tail.lo = 0.0L;
      pm_am_base_[si][r] = piv_from_iv(iv_sub(iv_neg(log2r), iv_mul(iv_pt(2.0L), tail)));
      iv_t cf = iv_div_pos(rp, iv_pt((long double)r * (long double)t));
      pm_am_coeff_[si][r] = piv_from_iv((r & 1) ? cf : iv_neg(cf));
    }
  }
  memset(pm_fr_, 0, sizeof pm_fr_);
  pm_inited_ = 1;
  return 1;
}

// Called at the start of every E_1 slice (after a6x_slice).
static void pm_slice_begin(long long f0num){
  pm_slice_seq_++;
  pm_f0_num_ = f0num;
  pm_F0_ok_ = 0;
  pm_b1_ed_ok_ = 0;
  pm_b1_cp_ok_ = 0;
  for(int d=0; d<PM_MAXN; d++){ pm_fr_[d].active = 0; pm_fr_[d].ch.valid = 0; }
  if(!pm_inited_ || f0num <= 0) return;
  pm_F0_ = piv_from_iv(a6_F0_);
  if(!piv_ok(pm_F0_) || !(pm_F0_.lo > 0.0)) return;
  pm_F0_ok_ = 1;
  for(int ia=0; ia<2; ia++) for(int dl=0; dl<2; dl++){
    if(pm_req_lo(ia, dl, 0.0, &pm_req0_lo_[ia][dl]) != 1){ pm_F0_ok_ = 0; return; }
  }
  // Initialize level-0 ancestor frame
  pm_frame_t *f0 = &pm_fr_[0];
  f0->active = 1; f0->n = 0; f0->slice_id = pm_slice_seq_; f0->frame_id = ++pm_frame_seq_;
  f0->cfg_t = t; f0->cfg_L = L; f0->cfg_mode = mode; f0->cfg_trace = trace_k;
  f0->keyE[0] = L;
  f0->ch.valid = 1; f0->ch.E = L; f0->ch.parent_frame_id = f0->frame_id; f0->ch.mom_ok = 1;
  f0->ch.A_n = (__int128)L; f0->ch.S_n = (__int128)(2*t); f0->ch.c_n = piv_pt((double)(2*t));
  f0->ch.b1_done = 1; f0->ch.b1_sums_ok = 1;
  f0->ch.s_mm = piv_pt(0.0); f0->ch.s_m = piv_pt(0.0); f0->ch.s_mh = piv_pt(0.0);
  f0->ch.cp_mask = 3;
  for(int v=0; v<2; v++){
    f0->ch.bank_done[v] = 1; f0->ch.tp_bank_done[v] = 1;
    for(int b=0; b<ck_nb; b++){ f0->ch.loss[v][b] = 0.0; f0->ch.loss_ok[v][b] = (unsigned char)a6_mem_[b].ok; }
  }
  // Level-0 interval Levinson state: Phi_0 = 1, beta_0 = N, prod = N^N
  f0->ch.lev_child_ok = 1;
  f0->ch.lev_phi[0] = piv_pt(1.0);
  f0->ch.lev_beta = piv_pt((double)(2*t));
  pm_norm_t NN_hi = pm_norm_pow_up(pm_norm_d((double)(2*t)), 2*t);
  for(int dl=0; dl<2; dl++) for(int ia=0; ia<2; ia++) f0->ch.lev_prod[dl][ia] = NN_hi;
  // Level-0 Toeplitz products for all 4 measures
  for(int meas=0; meas<4; meas++){
    int H = 2*t + (meas & 1) + ((meas >> 1) & 1);
    f0->ch.tz_P_ok[meas] = 1;
    f0->ch.tz_P[meas] = pm_norm_d((double)H);
    f0->ch.tz_b_ok[meas] = 1;
    f0->ch.tz_b[meas] = (double)H;
    f0->ch.tz_has_hint[meas] = 1;
    f0->ch.tz_hint[meas][0] = 1.0;
  }
}

static inline int pm_prefix_matches(const pm_frame_t *fr, int n){
  if(!fr->active || fr->n != n || fr->slice_id != pm_slice_seq_) return 0;
  if(fr->cfg_t != t || fr->cfg_L != L || fr->cfg_mode != mode || fr->cfg_trace != trace_k) return 0;
  for(int i=0; i<n; i++) if(fr->keyE[i] != E_[i]) return 0;
  return 1;
}

// Section 1 & 2: Called at EVERY entry to depth n (before early returns or range work), including resume.
static void pm_parent_begin(int n){
  if(!pm_inited_ || n < 1 || n >= PM_MAXN || n > t) return;
  pm_parent_cnt++;
  pm_reset_cnt++;
  pm_frame_t *fr = &pm_fr_[n];
  fr->active = 1;
  fr->n = n;
  fr->slice_id = pm_slice_seq_;
  fr->frame_id = ++pm_frame_seq_;
  fr->cfg_t = t; fr->cfg_L = L; fr->cfg_mode = mode; fr->cfg_trace = trace_k;
  for(int i=0; i<n; i++) fr->keyE[i] = E_[i];
  // Invalidate all parent and child caches for depth n
  fr->parent_ok = 0;
  fr->has_mom_base = 0;
  fr->lev_par_ok = 0;
  for(int m=0; m<4; m++){ fr->tz_p[m].built = 0; fr->tz_p[m].ok = 0; fr->tz_p[m].parent_dead = 0; }
  fr->rows_built = 0; fr->rows_ok = 0;
  for(int q=0; q<4; q++){
    fr->ep_p[q].built = 0; fr->ep_p[q].ok = 0;
    for(int v=0; v<2; v++){
      fr->dual_p[q][v].built = 0; fr->dual_p[q][v].ok = 0;
      fr->fac_p[q][v].built = 0; fr->fac_p[q][v].ok = 0;
    }
  }
  fr->ch.valid = 0;
  if(a6_tail_on && n >= 2) a6t_reset(n);
  // Check ancestor frame n-1; reuse exact A/S/c if valid and matching prefix, else rebuild cleanly
  pm_frame_t *anc = &pm_fr_[n - 1];
  int anc_ok = (n == 1) ? (anc->active && anc->slice_id == pm_slice_seq_ && anc->ch.valid)
                        : (pm_prefix_matches(anc, n - 1) && anc->ch.valid && anc->ch.E == E_[n - 1]);
  if(anc_ok && anc->ch.mom_ok && (n == 1 || anc->parent_ok)){
    fr->A_par[0] = (__int128)L;
    fr->S_par[0] = (__int128)(2*t);
    fr->c_par[0] = piv_pt((double)(2*t));
    for(int i=1; i<n-1; i++){
      fr->A_par[i] = anc->A_par[i];
      fr->S_par[i] = anc->S_par[i];
      fr->c_par[i] = anc->c_par[i];
    }
    if(n >= 2){
      fr->A_par[n-1] = anc->ch.A_n;
      fr->S_par[n-1] = anc->ch.S_n;
      fr->c_par[n-1] = anc->ch.c_n;
    }
    fr->parent_ok = 1;
  } else {
    pm_unset_cnt++;
    if(n >= 2) pm_stale_cnt++;
    if(n == 1){
      fr->A_par[0] = (__int128)L;
      fr->S_par[0] = (__int128)(2*t);
      fr->c_par[0] = piv_pt((double)(2*t));
      fr->parent_ok = 1;
    } else if(tzx_power_sums(n - 1, fr->A_par, fr->S_par)){
      fr->c_par[0] = piv_pt((double)(2*t));
      int cok = 1;
      for(int i=1; i<n; i++){
        if(ipowL_[i] <= 0){ pm_power_missing_cnt++; cok = 0; break; }
        fr->c_par[i] = piv_div_pos(piv_i128(fr->S_par[i]), pm_ipL_[i]);
        if(!piv_ok(fr->c_par[i])){ cok = 0; break; }
      }
      fr->parent_ok = cok;
    }
  }
  // Checked parent base moments (E_n = 0): A_n = azb + (-1)^n E, S_n = sb - (-1)^n n L^{n-1} E
  if(fr->parent_ok){
    if(ipowL_[n] <= 0 || ipowL_[n - 1] <= 0){
      pm_power_missing_cnt++;
    } else {
      int ovf = 0;
      __int128 az = 0, x, s;
      for(int i=0; i<n; i++){
        ovf |= __builtin_mul_overflow(ibinom_[2*(t-i)][n-i], (__int128)E_[i], &x);
        if(i & 1) ovf |= __builtin_sub_overflow(az, x, &az);
        else      ovf |= __builtin_add_overflow(az, x, &az);
      }
      ovf |= __builtin_mul_overflow((__int128)n, az, &x);
      ovf |= __builtin_mul_overflow(x, ipowL_[n - 1], &s);
      for(int i=1; i<n; i++){
        if(ipowL_[i - 1] <= 0){ ovf = 1; break; }
        ovf |= __builtin_mul_overflow(fr->A_par[i], ipowL_[i - 1], &x);
        ovf |= __builtin_mul_overflow(x, fr->S_par[n - i], &x);
        ovf |= __builtin_add_overflow(s, x, &s);
      }
      __int128 nsb;
      ovf |= __builtin_sub_overflow((__int128)0, s, &nsb);
      if(ovf){ pm_ovf_cnt++; }
      else { fr->azb = az; fr->sb = nsb; fr->has_mom_base = 1; }
    }
  }
  // Parent interval Levinson dot h = sum_{i=0}^{n-2} Phi_{n-1,i} c_{i+1}
  if(anc_ok && anc->ch.mom_ok && fr->parent_ok && anc->ch.lev_child_ok){
    piv_t h = piv_pt(0.0);
    int hok = 1;
    for(int i=0; i<=n-2; i++){
      h = piv_add(h, piv_mul(anc->ch.lev_phi[i], fr->c_par[i + 1]));
      if(!piv_ok(h)){ pm_guard_cnt++; hok = 0; break; }
    }
    if(hok){ fr->lev_h = h; fr->lev_par_ok = 1; }
  }
}

// Section 2: Compute exact checked A_n, S_n and enclosed c_n for candidate E using parent base.
// Returns 1 ok, 2 proven impossible (|S_n| > N L^n), 0 overflow/guard.
static int pm_moment_eval(const pm_frame_t *fr, long long E, __int128 *A_out, __int128 *S_out, piv_t *c_out){
  int n = fr->n;
  if(!fr->has_mom_base || ipowL_[n] <= 0 || ipowL_[n - 1] <= 0) return 0;
  int ovf = 0;
  __int128 An, Sn, sE, e128 = (__int128)E;
  ovf |= __builtin_mul_overflow((__int128)n, ipowL_[n - 1], &sE);
  ovf |= __builtin_mul_overflow(sE, e128, &sE);
  if(n & 1){
    ovf |= __builtin_sub_overflow(fr->azb, e128, &An);
    ovf |= __builtin_add_overflow(fr->sb, sE, &Sn);
  } else {
    ovf |= __builtin_add_overflow(fr->azb, e128, &An);
    ovf |= __builtin_sub_overflow(fr->sb, sE, &Sn);
  }
  if(ovf){ pm_ovf_cnt++; return 0; }
  *A_out = An; *S_out = Sn;
  // Exact |S_n| > N L^n proves impossibility alone (ASTRA section 2; avoid negating Sn to preclude INT128_MIN UB)
  __int128 lim;
  if(!__builtin_mul_overflow((__int128)(2*t), ipowL_[n], &lim)){
    if(Sn > lim || Sn < -lim){ *c_out = piv_bad(); return 2; }
  }
  piv_t cn = piv_div_pos(piv_i128(Sn), pm_ipL_[n]);
  if(!piv_ok(cn)){ pm_guard_cnt++; return 0; }
  *c_out = cn;
  return 1;
}

// Lower bound of (c_n + o_n)^2 from exact numerator 2 S_n + (dl*(-1)^n + ia) L^n over 2 L^n.
static int pm_x2_lo(int n, __int128 Sn, int dl, int ia, double *out){
  int oo = (dl ? ((n & 1) ? -1 : 1) : 0) + ia;
  __int128 num, x;
  if(ipowL_[n] <= 0) return 0;
  if(__builtin_mul_overflow((__int128)2, Sn, &num) ||
     __builtin_mul_overflow((__int128)oo, ipowL_[n], &x) ||
     __builtin_add_overflow(num, x, &num)){ pm_ovf_cnt++; return 0; }
  piv_t xv = piv_div_pos(piv_i128(num), piv_mul(piv_pt(2.0), pm_ipL_[n]));
  piv_t x2 = piv_sqr(xv);
  if(!piv_ok(x2) || !(x2.lo >= 0.0)){ pm_guard_cnt++; return 0; }
  *out = x2.lo;
  return 1;
}

static inline int pm_anc_valid(const pm_frame_t *fr){
  int n = fr->n;
  const pm_frame_t *anc = &pm_fr_[n - 1];
  return (n == 1) ? (anc->active && anc->slice_id == pm_slice_seq_ && anc->ch.valid)
                  : (pm_prefix_matches(anc, n - 1) && anc->ch.valid && anc->ch.E == E_[n - 1]);
}

static void pm_ensure_x2(pm_frame_t *fr, int v){
  pm_child_t *ch = &fr->ch;
  if(ch->x2_done[v]) return;
  ch->x2_done[v] = 1;
  int dl = v ? pm_mode_dl() : 0, ia = v ? pm_mode_ia() : 0;
  ch->x2_ok[v] = (ch->mom_ok && pm_x2_lo(fr->n, ch->S_n, dl, ia, &ch->x2_lo[v]));
}

// Compute ONLY the tail-penalty member(s) loss[v][tp_mem_[q]] (O(1) for early tail & B1 endpoint-first).
static void pm_ensure_tp_bank(pm_frame_t *fr, int v){
  pm_child_t *ch = &fr->ch;
  if(ch->tp_bank_done[v] || ch->bank_done[v]) return;
  ch->tp_bank_done[v] = 1;
  pm_ensure_x2(fr, v);
  int anc_ok = pm_anc_valid(fr);
  const pm_frame_t *anc = &pm_fr_[fr->n - 1];
  int anc_ready = anc_ok && anc->ch.mom_ok && (anc->ch.bank_done[v] || anc->ch.tp_bank_done[v]);
  if(!anc_ready) pm_unset_cnt++;
  const double min_norm2 = 2.0 * DBL_MIN;
  int n = fr->n;
  for(int q=0; q<tp_nm; q++){
    int b = tp_mem_[q];
    if(b < 0 || b >= ck_nb) continue;
    if(!ch->x2_ok[v] || !anc_ready || !anc->ch.loss_ok[v][b] || !a6_mem_[b].ok){
      ch->loss_ok[v][b] = 0; continue;
    }
    double p = a6_mem_[b].w_loss[n] * ch->x2_lo[v];
    if(!isfinite(p)){ pm_guard_cnt++; ch->loss_ok[v][b] = 0; continue; }
    if(p < min_norm2) p = 0.0;
    double s = anc->ch.loss[v][b] + p;
    if(!isfinite(s) || !(s >= 0.0)){ pm_guard_cnt++; ch->loss_ok[v][b] = 0; continue; }
    ch->loss[v][b] = s;
    ch->loss_ok[v][b] = 1;
  }
}

// Compute full positive-loss bank sums for variant v (SIMD-safe RN recurrence, no FMA).
static void pm_ensure_bank(pm_frame_t *fr, int v){
  pm_child_t *ch = &fr->ch;
  if(ch->bank_done[v]) return;
  ch->bank_done[v] = 1;
  ch->tp_bank_done[v] = 1;
  ch->has_U[v] = 0;
  if(!vb_on || mode == MODE_RAW || ck_nb < 1 || !ch->mom_ok){
    if(vb_on && mode != MODE_RAW && ck_nb >= 1 && !ch->mom_ok) pm_unset_cnt++;
    for(int b=0; b<ck_nb; b++){ ch->loss_ok[v][b] = 0; ch->loss[v][b] = 0.0; }
    return;
  }
  pm_ensure_x2(fr, v);
  int anc_ok = pm_anc_valid(fr);
  const pm_frame_t *anc = &pm_fr_[fr->n - 1];
  int anc_ready = anc_ok && anc->ch.mom_ok && anc->ch.bank_done[v];
  if(!anc_ready) pm_unset_cnt++;
  int n = fr->n, dl = v ? pm_mode_dl() : 0, ia = v ? pm_mode_ia() : 0;
  const double min_norm2 = 2.0 * DBL_MIN;
  double best_U = DBL_MAX;
  int have_best = 0;
  for(int b=0; b<ck_nb; b++){
    if(!ch->x2_ok[v] || !anc_ready || !anc->ch.loss_ok[v][b] || !a6_mem_[b].ok){
      ch->loss_ok[v][b] = 0;
      continue;
    }
    double p = a6_mem_[b].w_loss[n] * ch->x2_lo[v];
    if(!isfinite(p)){ pm_guard_cnt++; ch->loss_ok[v][b] = 0; continue; }
    if(p < min_norm2) p = 0.0;
    double s = anc->ch.loss[v][b] + p;
    if(!isfinite(s) || !(s >= 0.0)){ pm_guard_cnt++; ch->loss_ok[v][b] = 0; continue; }
    ch->loss[v][b] = s;
    ch->loss_ok[v][b] = 1;
    double U = pm_up(a6_mem_[b].c_hi_d[dl][ia] - s);
    if(isfinite(U) && (!have_best || U < best_U)){ best_U = U; have_best = 1; }
  }
  ch->has_U[v] = have_best;
  ch->U_best[v] = best_U;
}

// Compute two-sided running sums for B1 signed consumers (member 0, M = N).
static void pm_ensure_b1_sums(pm_frame_t *fr){
  pm_child_t *ch = &fr->ch;
  if(ch->b1_done) return;
  ch->b1_done = 1;
  ch->b1_sums_ok = 0;
  if(mode != MODE_B1 || ck_nb < 1 || !a6_mem_[0].ok) return;
  if(!ch->mom_ok || !pm_anc_valid(fr)){ pm_unset_cnt++; return; }
  const pm_frame_t *anc = &pm_fr_[fr->n - 1];
  if(!anc->ch.mom_ok || !anc->ch.b1_done || !anc->ch.b1_sums_ok){ pm_unset_cnt++; return; }
  int n = fr->n;
  piv_t mj = (n & 1) ? piv_neg(ch->c_n) : ch->c_n;
  piv_t wj = a6_mem_[0].w_d[n];
  piv_t wmj = piv_mul(wj, mj);
  piv_t smm = piv_add(anc->ch.s_mm, piv_mul(wj, piv_sqr(mj)));
  piv_t sm  = piv_add(anc->ch.s_m,  wmj);
  piv_t smh = piv_add(anc->ch.s_mh, piv_mul(wmj, piv_pt(cp_cos[n % 6])));
  if(piv_ok(smm) && piv_ok(sm) && piv_ok(smh)){
    ch->s_mm = smm; ch->s_m = sm; ch->s_mh = smh; ch->b1_sums_ok = 1;
  } else {
    pm_guard_cnt++;
  }
}

// Section 1 & 2: pm_child_begin (O(1) checked moments; bank and B1 sums computed lazily on demand/descent).
static void pm_child_begin(int n, long long E){
  if(!pm_inited_ || n < 1 || n >= PM_MAXN || n > t) return;
  pm_child_cnt++;
  pm_frame_t *fr = &pm_fr_[n];
  if(!pm_prefix_matches(fr, n)){ pm_stale_cnt++; pm_parent_begin(n); }
  pm_child_t *ch = &fr->ch;
  ch->valid = 1;
  ch->E = E;
  ch->parent_frame_id = fr->frame_id;
  ch->mom_ok = 0; ch->mom_dead = 0;
  ch->x2_done[0] = ch->x2_done[1] = 0;
  ch->tp_bank_done[0] = ch->tp_bank_done[1] = 0;
  ch->bank_done[0] = ch->bank_done[1] = 0;
  ch->has_U[0] = ch->has_U[1] = 0;
  for(int v=0; v<2; v++){
    for(int b=0; b<ck_nb; b++){ ch->loss_ok[v][b] = 0; ch->loss[v][b] = 0.0; }
  }
  ch->b1_done = 0; ch->b1_sums_ok = 0;
  ch->q_done = ch->hq0 = ch->hq4 = 0;
  for(int ia=0; ia<2; ia++) for(int dl=0; dl<2; dl++){
    ch->req_lo[ia][dl] = pm_req0_lo_[ia][dl];
    ch->req_dead[ia][dl] = 0;
    ch->has_logD[ia][dl] = 0;
    ch->has_logP[ia][dl] = 0;
    ch->lev_prod[dl][ia] = pm_norm_bad();
    ch->lev_D[dl][ia] = pm_norm_bad();
  }
  for(int m=0; m<4; m++){
    ch->tz_done[m] = ch->tz_dead[m] = ch->tz_b_ok[m] = ch->tz_P_ok[m] = ch->tz_has_hint[m] = 0;
    ch->tz_b[m] = 0.0; ch->tz_C_mid[m] = 0.0;
    ch->tz_P[m] = pm_norm_bad();
    ch->tz_det[m] = pm_norm_bad();
  }
  ch->lev_done = ch->lev_dead = ch->lev_alpha_ok = ch->lev_child_ok = 0;
  ch->lev_alpha = piv_bad(); ch->lev_beta = piv_bad();
  for(int q=0; q<4; q++) for(int v=0; v<2; v++) ch->dual_done[q][v] = ch->dual_ok[q][v] = 0;
  // Inherit certified B1 cube-pair mask from parent frame only when parent moments were valid (else safe 3)
  int anc_ok = pm_anc_valid(fr);
  if(anc_ok && pm_fr_[n - 1].ch.mom_ok) ch->cp_mask = pm_fr_[n - 1].ch.cp_mask;
  else { ch->cp_mask = 3; pm_unset_cnt++; }

  // Evaluate exact checked moments
  int mr = pm_moment_eval(fr, E, &ch->A_n, &ch->S_n, &ch->c_n);
  if(mr == 2){ ch->mom_dead = 1; return; }
  if(mr != 1) return;
  ch->mom_ok = 1;
}

// Compute Newton endpoint maxima q0_hi, q4_hi and upgraded thresholds req_lo[ia][dl] lazily for child.
static void pm_ensure_q(pm_frame_t *fr){
  pm_child_t *ch = &fr->ch;
  if(ch->q_done) return;
  ch->q_done = 1;
  int n = fr->n;
  if(n < 2 || !pm_F0_ok_) return;
  long double q0l = 0.0L, q4l = 0.0L;
  int dl_need = pm_mode_dl(), ia_need = pm_mode_ia();
  if(dl_need && a6x_newton_hi(n, (__int128)ch->E, (__int128)E_[n - 1], &q0l)){
    double q0d = pm_up((double)q0l);
    if((long double)q0d < q0l) q0d = pm_up(q0d);
    if(q0d > 0.0 && isfinite(q0d)){ ch->q0_hi = q0d; ch->hq0 = 1; }
  }
  if(ia_need){
    __int128 ewn, ewn1;
    if(a6x_ew(n, &ewn) && a6x_ew(n - 1, &ewn1) && a6x_newton_hi(n, ewn, ewn1, &q4l)){
      double q4d = pm_up((double)q4l);
      if((long double)q4d < q4l) q4d = pm_up(q4d);
      if(q4d > 0.0 && isfinite(q4d)){ ch->q4_hi = q4d; ch->hq4 = 1; }
    }
  }
  for(int ia=0; ia<2; ia++) for(int dl=0; dl<2; dl++){
    double ex = 0.0;
    if(dl && ch->hq0) ex = pm_dn((ia ? 0.5 : 1.0) / ch->q0_hi);
    if(ia && ch->hq4){
      double e4 = pm_dn((dl ? 0.5 : 1.0) / ch->q4_hi);
      ex = (ex > 0.0) ? pm_dn(ex + e4) : e4;
    }
    if(ex > 0.0){
      double R = 0.0;
      int rr = pm_req_lo(ia, dl, ex, &R);
      if(rr == 2) ch->req_dead[ia][dl] = 1;
      else if(rr == 1 && R > ch->req_lo[ia][dl]) ch->req_lo[ia][dl] = R;
    }
  }
}

static inline void pm_record_logD(pm_child_t *ch, int ia, int dl, double u){
  if(!isfinite(u)) return;
  if(!ch->has_logD[ia][dl] || u < ch->logD_hi[ia][dl]){
    ch->logD_hi[ia][dl] = u;
    ch->has_logD[ia][dl] = 1;
    double lp = pm_up(u + pm_up((double)(2*t) * pm_logL_.hi));
    if(isfinite(lp)){ ch->logP_hi[ia][dl] = lp; ch->has_logP[ia][dl] = 1; }
  }
}

// Section 2: Fast certified energy bank check for case (ia, dl) at current child E.
static int pm_en_case_dead(int n, int ia, int dl, int use_q){
  if(!pm_inited_ || !pm_F0_ok_ || n < 1 || n >= PM_MAXN) return 0;
  pm_frame_t *fr = &pm_fr_[n];
  pm_child_t *ch = &fr->ch;
  if(!ch->valid || ch->E != E_[n] || !pm_prefix_matches(fr, n)) pm_child_begin(n, E_[n]);
  if(ch->mom_dead) return 1;
  if(!ch->mom_ok){ pm_unset_cnt++; return 0; }
  int v = (ck_nvar > 1 && (ia || dl)) ? 1 : 0;
  pm_ensure_bank(fr, v);
  if(ch->has_U[v]) pm_record_logD(ch, ia, dl, ch->U_best[v]);
  if(ch->has_U[v] && ch->U_best[v] < pm_req0_lo_[ia][dl]) return 1;
  if(use_q && n >= 2){
    pm_ensure_q(fr);
    if(ch->req_dead[ia][dl]) return 1;
    double R = ch->req_lo[ia][dl];
    if(ch->has_U[v] && ch->U_best[v] < R) return 1;
    if((ia || dl) && (!dl || ch->hq0) && (!ia || ch->hq4)){
      pm_ensure_bank(fr, 0);
      if(!ch->has_U[0]) return 0;
      double U0 = ch->U_best[0];
      if(dl){ piv_t lq = piv_log_pt(ch->q0_hi); if(!piv_ok(lq)){ pm_guard_cnt++; return 0; } U0 = pm_up(U0 + pm_up(lq.hi - pm_logL_.lo)); }
      if(ia){ piv_t lq = piv_log_pt(ch->q4_hi); if(!piv_ok(lq)){ pm_guard_cnt++; return 0; } U0 = pm_up(U0 + pm_up(lq.hi - pm_logL_.lo)); }
      if(isfinite(U0)){ pm_record_logD(ch, ia, dl, U0); if(U0 < R) return 1; }
      else pm_guard_cnt++;
    }
  }
  return 0;
}

// Section 2: Certified affine range probe at Eb (uses scratch only, never touches fr->ch).
static int pm_en_range_dead(int n, int ia, int dl, long long Eb, int side){
  if(!pm_inited_ || !pm_F0_ok_ || n < 1 || n >= PM_MAXN || ck_nb < 1) return 0;
  pm_frame_t *fr = &pm_fr_[n];
  if(!pm_prefix_matches(fr, n) || !fr->has_mom_base){ pm_unset_cnt++; return 0; }
  pm_frame_t *anc = &pm_fr_[n - 1];
  int anc_ok = (n == 1) ? (anc->active && anc->slice_id == pm_slice_seq_ && anc->ch.valid)
                        : (pm_prefix_matches(anc, n - 1) && anc->ch.valid && anc->ch.E == E_[n - 1]);
  if(!anc_ok){ pm_unset_cnt++; return 0; }
  __int128 An, Sn; piv_t cn;
  int mr = pm_moment_eval(fr, Eb, &An, &Sn, &cn);
  if(mr == 2){
    // Even if |S_n(Eb)| > N L^n, check monotonicity of c_n(E) on side so all further E also violate
    int oo = (dl ? ((n & 1) ? -1 : 1) : 0) + ia;
    __int128 num, x;
    if(__builtin_mul_overflow((__int128)2, Sn, &num) || __builtin_mul_overflow((__int128)oo, ipowL_[n], &x) ||
       __builtin_add_overflow(num, x, &num)){ pm_ovf_cnt++; return 0; }
    int sx = (num > 0) - (num < 0), ss = (n & 1) ? 1 : -1;
    return (sx * ss * side >= 0);
  }
  if(mr != 1) return 0;
  int oo = (dl ? ((n & 1) ? -1 : 1) : 0) + ia;
  __int128 num, x;
  if(__builtin_mul_overflow((__int128)2, Sn, &num) || __builtin_mul_overflow((__int128)oo, ipowL_[n], &x) ||
     __builtin_add_overflow(num, x, &num)){ pm_ovf_cnt++; return 0; }
  int sx = (num > 0) - (num < 0), ss = (n & 1) ? 1 : -1;
  if(sx * ss * side < 0) return 0;
  double x2lo = 0.0;
  if(!pm_x2_lo(n, Sn, dl, ia, &x2lo)) return 0;
  int v = (ck_nvar > 1 && (ia || dl)) ? 1 : 0;
  if(!anc->ch.mom_ok || !anc->ch.bank_done[v]){ pm_unset_cnt++; return 0; }
  const double min_norm2 = 2.0 * DBL_MIN;
  double R0 = pm_req0_lo_[ia][dl];
  for(int b=0; b<ck_nb; b++){
    if(!anc->ch.loss_ok[v][b] || !a6_mem_[b].ok) continue;
    double p = a6_mem_[b].w_loss[n] * x2lo;
    if(!isfinite(p)) continue;
    if(p < min_norm2) p = 0.0;
    double s = anc->ch.loss[v][b] + p;
    if(!isfinite(s) || !(s >= 0.0)) continue;
    double U = pm_up(a6_mem_[b].c_hi_d[dl][ia] - s);
    if(isfinite(U) && U < R0) return 1;
  }
  return 0;
}

static int pm_en_xdir(const pm_frame_t *fr, int ia, int dl, long long E){
  int n = fr->n;
  __int128 An = 0, Sn = 0; piv_t cn;
  if(pm_moment_eval(fr, E, &An, &Sn, &cn) == 0) return 2;
  int oo = (dl ? ((n & 1) ? -1 : 1) : 0) + ia;
  __int128 num, x;
  if(__builtin_mul_overflow((__int128)2, Sn, &num) || __builtin_mul_overflow((__int128)oo, ipowL_[n], &x) ||
     __builtin_add_overflow(num, x, &num)) return 2;
  return ((num > 0) - (num < 0)) * ((n & 1) ? 1 : -1);
}

static int pm_en_range_all_dead(int n, int ia, int dl, long long Emin, long long Emax){
  if(!pm_inited_ || !pm_F0_ok_ || n < 1 || n >= PM_MAXN) return 0;
  pm_frame_t *fr = &pm_fr_[n];
  if(!pm_prefix_matches(fr, n)){ pm_unset_cnt++; return 0; }
  if(pm_en_range_dead(n, ia, dl, Emax, -1)) return 1;
  if(pm_en_range_dead(n, ia, dl, Emin, +1)) return 1;
  // Dead parent already (zero weight or earlier loss suffices)
  pm_frame_t *anc = &pm_fr_[n - 1];
  if(n >= 2 && pm_prefix_matches(anc, n - 1) && anc->ch.valid && anc->ch.E == E_[n - 1] && anc->ch.mom_ok){
    int v = (ck_nvar > 1 && (ia || dl)) ? 1 : 0;
    if(anc->ch.bank_done[v] && anc->ch.has_U[v] && anc->ch.U_best[v] < pm_req0_lo_[ia][dl]) return 1;
  }
  if(Emax > Emin && pm_en_xdir(fr, ia, dl, Emin) <= 0 && pm_en_xdir(fr, ia, dl, Emax) < 2){
    long long a = Emin, b = Emax;
    while(b - a > 1){
      long long m = a + (b - a) / 2;
      int d = pm_en_xdir(fr, ia, dl, m);
      if(d == 2) return 0;
      if(d <= 0) a = m; else b = m;
    }
    if(pm_en_range_dead(n, ia, dl, a, -1) && pm_en_range_dead(n, ia, dl, a + 1, +1)) return 1;
  }
  return 0;
}

// ---- Section 3: Two shared Toeplitz numbers (B and C0 per parent and measure) ----
// Computes B = sum_{i,j<n} p_i p_j m_{|i-j|} and C0 = sum_{(i,j)!=(n-1,0)} p_i p_{n-1-j} m_{|i+1-j|}.
// Uses the fast guarded RN quadratic path when all nonzero inputs lie in [2^-100, 2^100], else piv_t.
static int pm_tz_pair_eval(int n, const double *p, const piv_t *m, double *B_hi_out, piv_t *C0_out){
  if(n < 1 || n >= PM_MAXN) return 0;
  int fast_ok = (n <= 17);
  double hd[PM_MAXN], rd[PM_MAXN], hr[PM_MAXN];
  for(int i=0; i<n; i++){
    if(!isfinite(p[i])){ pm_guard_cnt++; return 0; }
    double ap = fabs(p[i]);
    if(ap != 0.0 && (ap < 0x1p-100 || ap > 0x1p100)) fast_ok = 0;
  }
  for(int d=0; d<n; d++){
    if(!piv_ok(m[d])){ pm_guard_cnt++; return 0; }
    double h = 0.5 * (m[d].lo + m[d].hi);
    double r_raw = fmax(h - m[d].lo, m[d].hi - h);
    double r = (r_raw == 0.0) ? 0.0 : pm_up(r_raw);
    if(!isfinite(h) || !isfinite(r) || !(r >= 0.0)){ fast_ok = 0; break; }
    double ah = fabs(h);
    if((ah != 0.0 && (ah < 0x1p-100 || ah > 0x1p100)) || (r != 0.0 && (r < 0x1p-100 || r > 0x1p100))) fast_ok = 0;
    hd[d] = h; rd[d] = r; hr[d] = pm_up(ah + r);
    if(!isfinite(hr[d])) fast_ok = 0;
  }
  if(fast_ok){
    double sb = 0.0, ab = 0.0, rb = 0.0;
    double sc = 0.0, ac = 0.0, rc = 0.0;
    for(int i=0; i<n; i++){
      double pi = p[i], api = fabs(pi);
      for(int j=0; j<n; j++){
        double pj = p[j], apj = fabs(pj);
        double pp = pi * pj, app = api * apj;
        int d1 = (i >= j) ? (i - j) : (j - i);
        sb += pp * hd[d1];
        ab += app * hr[d1];
        rb += app * rd[d1];
        if(i != n - 1 || j != 0){
          double pr = p[n - 1 - j], apr = fabs(pr);
          double ppr = pi * pr, appr = api * apr;
          int d2 = i + 1 - j; if(d2 < 0) d2 = -d2;
          sc += ppr * hd[d2];
          ac += appr * hr[d2];
          rc += appr * rd[d2];
        }
      }
    }
    if(isfinite(sb) && isfinite(ab) && isfinite(rb) && isfinite(sc) && isfinite(ac) && isfinite(rc)){
      double Ab = pm_up(ab * pm_inv1mg300_hi_);
      double Wb = pm_up(pm_up(pm_gamma300_hi_ * Ab) + pm_up(rb * pm_inv1mg300_hi_));
      double Bhi = pm_up(sb + Wb);
      double Ac = pm_up(ac * pm_inv1mg300_hi_);
      double Wc = pm_up(pm_up(pm_gamma300_hi_ * Ac) + pm_up(rc * pm_inv1mg300_hi_));
      piv_t C0 = piv_mk(pm_dn(sc - Wc), pm_up(sc + Wc));
      if(isfinite(Bhi) && piv_ok(C0)){ *B_hi_out = Bhi; *C0_out = C0; return 1; }
    }
  }
  // Scalar interval fallback (handles extreme scales or subnormals)
  piv_t B = piv_pt(0.0), C0 = piv_pt(0.0);
  for(int i=0; i<n; i++){
    piv_t pi = piv_pt(p[i]);
    for(int j=0; j<n; j++){
      int d1 = (i >= j) ? (i - j) : (j - i);
      B = piv_add(B, piv_mul(piv_mul(pi, piv_pt(p[j])), m[d1]));
      if(i != n - 1 || j != 0){
        int d2 = i + 1 - j; if(d2 < 0) d2 = -d2;
        C0 = piv_add(C0, piv_mul(piv_mul(pi, piv_pt(p[n - 1 - j])), m[d2]));
      }
    }
  }
  if(!piv_ok(B) || !piv_ok(C0)){ pm_guard_cnt++; return 0; }
  *B_hi_out = B.hi; *C0_out = C0;
  return 1;
}

static void pm_tz_parent(int n, int meas){
  if(!pm_inited_ || n < 1 || n >= PM_MAXN || meas < 0 || meas >= 4) return;
  pm_frame_t *fr = &pm_fr_[n];
  pm_tz_p_t *tp = &fr->tz_p[meas];
  if(tp->built) return;
  tp->built = 1; tp->ok = 0; tp->parent_dead = 0;
  if(!fr->parent_ok){ pm_unset_cnt++; return; }
  if(meas == 0) pm_pair_build_plain_cnt++; else pm_pair_build_aug_cnt++;
  int dl = meas & 1, ia = (meas >> 1) & 1;
  int H = 2*t + dl + ia;
  piv_t m[PM_MAXN];
  m[0] = piv_pt((double)H);
  for(int j=1; j<n; j++){
    int oo = (dl ? ((j & 1) ? -1 : 1) : 0) + ia;
    m[j] = oo ? piv_add(fr->c_par[j], piv_pt((double)oo)) : fr->c_par[j];
    if(!piv_ok(m[j])){ pm_guard_cnt++; return; }
  }
  pm_frame_t *anc = &pm_fr_[n - 1];
  int anc_ok = (n == 1) ? (anc->active && anc->slice_id == pm_slice_seq_ && anc->ch.valid)
                        : (pm_prefix_matches(anc, n - 1) && anc->ch.valid && anc->ch.E == E_[n - 1]);
  // Inherit P_prev, b_prev, and predictor hint from ancestor if built; else materialize once!
  if(n == 1){
    tp->p[0] = 1.0;
    tp->P_prev = pm_norm_d((double)H);
    tp->b_prev = (double)H;
  } else if(anc_ok && anc->ch.mom_ok && anc->ch.tz_P_ok[meas]){
    tp->P_prev = anc->ch.tz_P[meas];
    tp->b_prev = anc->ch.tz_b[meas];
    int got_p = 0;
    if(anc->ch.tz_has_hint[meas]){
      got_p = 1;
      for(int i=0; i<n-1; i++){
        tp->p[i] = anc->ch.tz_hint[meas][i];
        if(!isfinite(tp->p[i])){ got_p = 0; break; }
      }
      tp->p[n - 1] = 1.0;
    } else if(meas == 0 && tz_ok_[n - 1]){
      got_p = 1;
      for(int i=0; i<n-1; i++){
        tp->p[i] = (double)vb_phi_[n - 1][i];
        if(!isfinite(tp->p[i])){ got_p = 0; break; }
      }
      tp->p[n - 1] = 1.0;
    }
    if(!got_p){ for(int i=0; i<n-1; i++) tp->p[i] = 0.0; tp->p[n - 1] = 1.0; }
  } else {
    if(!anc_ok || !anc->ch.mom_ok) pm_unset_cnt++;
    // Materialize ancestor chain 1..n-1 once for this lazy measure
    double q[PM_MAXN], qn[PM_MAXN];
    q[0] = 1.0;
    pm_norm_t P = pm_norm_d((double)H);
    double bp = (double)H;
    for(int j=1; j<n; j++){
      double Bhi = 0.0; piv_t C0;
      if(!pm_tz_pair_eval(j, q, m, &Bhi, &C0)){ P = pm_norm_mul_up(P, pm_norm_d(bp)); for(int i=0;i<j;i++) q[i]=0.0; q[j]=1.0; continue; }
      piv_t C = piv_add(C0, m[j]);
      if(!piv_ok(C)){ P = pm_norm_mul_up(P, pm_norm_d(bp)); for(int i=0;i<j;i++) q[i]=0.0; q[j]=1.0; continue; }
      double a = piv_abs_lo(C);
      if(Bhi < 0.0 || a > Bhi){ tp->parent_dead = 1; tp->ok = 1; return; }
      double bj = bp;
      if(Bhi > 0.0){
        double a2 = (a > 0.0) ? pm_dn(a * a) : 0.0; if(a2 < 0.0) a2 = 0.0;
        double rat = pm_dn(a2 / Bhi); if(rat < 0.0) rat = 0.0;
        double cand = pm_up(Bhi - rat);
        if(cand > 0.0 && isfinite(cand) && cand < bj) bj = cand;
      }
      P = pm_norm_mul_up(P, pm_norm_d(bj));
      bp = bj;
      // Trial next predictor: z*q - r*rev(q)
      double r = (Bhi > 0.0) ? (0.5 * (C.lo + C.hi) / Bhi) : 0.0;
      if(!isfinite(r) || fabs(r) >= 1.0){ for(int i=0;i<j;i++) q[i]=0.0; q[j]=1.0; }
      else {
        qn[0] = 0.0;
        for(int i=0; i<j; i++) qn[i + 1] = q[i];
        for(int i=0; i<j; i++) qn[i] -= r * q[j - 1 - i];
        qn[j] = 1.0;
        int okq = 1;
        for(int i=0; i<=j; i++){ q[i] = qn[i]; if(!isfinite(q[i])) okq = 0; }
        if(!okq){ for(int i=0;i<j;i++) q[i]=0.0; q[j]=1.0; }
      }
    }
    tp->P_prev = P; tp->b_prev = bp;
    for(int i=0; i<n-1; i++) tp->p[i] = q[i];
    tp->p[n - 1] = 1.0;
  }
  if(!pm_tz_pair_eval(n, tp->p, m, &tp->B_hi, &tp->C0)) return;
  tp->ok = 1;
}

// Per-sibling Toeplitz pair evaluation for measure meas = (ia<<1)|dl.
// Sets ch->tz_dead[meas] = 1 if proven PSD-infeasible (B_hi < 0 or |C|_lo > B_hi).
static void pm_tz_child(int n, int meas){
  if(!pm_inited_ || n < 1 || n >= PM_MAXN || meas < 0 || meas >= 4) return;
  pm_frame_t *fr = &pm_fr_[n];
  pm_child_t *ch = &fr->ch;
  if(!ch->valid || !ch->mom_ok){ pm_unset_cnt++; return; }
  if(ch->tz_done[meas]) return;
  ch->tz_done[meas] = 1;
  pm_tz_parent(n, meas);
  pm_tz_p_t *tp = &fr->tz_p[meas];
  if(!tp->ok) return;
  pm_pair_use_cnt++;
  if(tp->parent_dead){ ch->tz_dead[meas] = 1; return; }
  int dl = meas & 1, ia = (meas >> 1) & 1;
  int H = 2*t + dl + ia;
  int oo = (dl ? ((n & 1) ? -1 : 1) : 0) + ia;
  piv_t mn = oo ? piv_add(ch->c_n, piv_pt((double)oo)) : ch->c_n;
  piv_t C = piv_add(tp->C0, mn);
  if(!piv_ok(C)){ pm_guard_cnt++; return; }
  double a = piv_abs_lo(C);
  if(tp->B_hi < 0.0 || a > tp->B_hi){
    ch->tz_dead[meas] = 1;
    return;
  }
  ch->tz_C_mid[meas] = 0.5 * (C.lo + C.hi);
  if(!(tp->B_hi > 0.0)) return;
  double a2 = (a > 0.0) ? pm_dn(a * a) : 0.0;
  if(a2 < 0.0) a2 = 0.0;
  double rat = pm_dn(a2 / tp->B_hi);
  if(rat < 0.0) rat = 0.0;
  double bn = pm_up(tp->B_hi - rat);
  if(!(bn > 0.0) || !isfinite(bn)){ pm_guard_cnt++; return; }
  if(tp->b_prev > 0.0 && tp->b_prev < bn) bn = tp->b_prev;
  ch->tz_b[meas] = bn;
  ch->tz_b_ok[meas] = 1;
  ch->tz_P[meas] = pm_norm_mul_up(tp->P_prev, pm_norm_d(bn));
  ch->tz_P_ok[meas] = ch->tz_P[meas].ok;
  if(H > n && tp->P_prev.ok){
    ch->tz_det[meas] = pm_norm_mul_up(tp->P_prev, pm_norm_pow_up(pm_norm_d(bn), H - n));
  }
}

// Section 3: Interval Levinson step for current child (narrow parents / main's joint bound).
static void pm_lev_child(int n){
  if(!pm_inited_ || n < 1 || n >= PM_MAXN) return;
  pm_frame_t *fr = &pm_fr_[n];
  pm_child_t *ch = &fr->ch;
  if(ch->lev_done || !fr->lev_par_ok) return;
  if(!ch->valid || !ch->mom_ok){ pm_unset_cnt++; return; }
  ch->lev_done = 1;
  pm_frame_t *anc = &pm_fr_[n - 1];
  if(!pm_anc_valid(fr) || !anc->ch.mom_ok || !anc->ch.lev_child_ok){ pm_unset_cnt++; return; }
  if(!(anc->ch.lev_beta.lo > 0.0)){ pm_guard_cnt++; return; }
  piv_t al = piv_div_pos(piv_add(fr->lev_h, ch->c_n), anc->ch.lev_beta);
  if(!piv_ok(al)){ pm_reflect_stop_cnt++; return; }
  if(al.lo > 1.0 || al.hi < -1.0){ ch->lev_dead = 1; return; }
  if(al.lo < -1.0) al.lo = -1.0;
  if(al.hi >  1.0) al.hi =  1.0;
  ch->lev_alpha = al;
  ch->lev_alpha_ok = 1;
  int N = 2*t, j = n - 1, w = N - 1 - j;
  for(int dl=0; dl<2; dl++) for(int ia=0; ia<2; ia++){
    int p = w + ia + ((dl && (j & 1)) ? 1 : 0);
    int q = w + ((dl && !(j & 1)) ? 1 : 0);
    piv_t astar = piv_div_pos(piv_pt((double)(q - p)), piv_pt((double)(p + q)));
    pm_norm_t fac = pm_norm_bad();
    if(piv_ok(astar)){
      if(astar.hi <= al.lo){
        double om = pm_up(1.0 - al.lo), op = pm_up(1.0 + al.lo);
        if(om > 0.0 && op > 0.0) fac = pm_norm_mul_up(pm_norm_pow_up(pm_norm_d(om), p), pm_norm_pow_up(pm_norm_d(op), q));
      } else if(astar.lo >= al.hi){
        double om = pm_up(1.0 - al.hi), op = pm_up(1.0 + al.hi);
        if(om > 0.0 && op > 0.0) fac = pm_norm_mul_up(pm_norm_pow_up(pm_norm_d(om), p), pm_norm_pow_up(pm_norm_d(op), q));
      } else {
        piv_t f1 = piv_div_pos(piv_pt((double)(2 * p)), piv_pt((double)(p + q)));
        piv_t f2 = piv_div_pos(piv_pt((double)(2 * q)), piv_pt((double)(p + q)));
        fac = pm_norm_mul_up(pm_norm_pow_up(pm_norm_d(f1.hi), p), pm_norm_pow_up(pm_norm_d(f2.hi), q));
      }
    }
    ch->lev_prod[dl][ia] = pm_norm_mul_up(anc->ch.lev_prod[dl][ia], fac);
    ch->lev_D[dl][ia] = pm_norm_mul_up(ch->lev_prod[dl][ia], pm_lev_suf_[dl][ia][n]);
  }
}

// Form O(n) descent state (full bank, B1 sums, Levinson Phi_n/beta_n and Toeplitz trial hint) ONLY on surviving children!
static void pm_on_descent(int n){
  if(!pm_inited_ || n < 1 || n >= PM_MAXN) return;
  pm_frame_t *fr = &pm_fr_[n];
  pm_child_t *ch = &fr->ch;
  if(!ch->valid || !ch->mom_ok){ pm_unset_cnt++; return; }
  pm_ensure_bank(fr, 0);
  if(ck_nvar > 1) pm_ensure_bank(fr, 1);
  if(mode == MODE_B1) pm_ensure_b1_sums(fr);
  // Interval Levinson descent update
  if(fr->lev_par_ok){
    if(!ch->lev_done) pm_lev_child(n);
    if(!ch->lev_dead && !ch->lev_child_ok && ch->lev_done && ch->lev_alpha_ok){
      pm_frame_t *anc = &pm_fr_[n - 1];
      if(pm_anc_valid(fr) && anc->ch.mom_ok && anc->ch.lev_child_ok){
        piv_t al = ch->lev_alpha;
        piv_t om = piv_sub(piv_pt(1.0), piv_sqr(al));
        piv_t bn = piv_mul(anc->ch.lev_beta, om);
        if(piv_ok(bn) && bn.lo > 0.0){
          piv_t pn[PM_MAXN];
          pn[0] = piv_pt(0.0);
          for(int i=0; i<n; i++) pn[i + 1] = anc->ch.lev_phi[i];
          int okp = 1;
          for(int i=0; i<n; i++){
            pn[i] = piv_sub(pn[i], piv_mul(al, anc->ch.lev_phi[n - 1 - i]));
            if(!piv_ok(pn[i])){ okp = 0; break; }
          }
          pn[n] = piv_pt(1.0);                              // restore exact monic coefficient
          if(okp){
            for(int i=0; i<=n; i++) ch->lev_phi[i] = pn[i];
            ch->lev_beta = bn;
            ch->lev_child_ok = 1;
          }
        }
        if(!ch->lev_child_ok) pm_reflect_stop_cnt++;
      } else {
        pm_unset_cnt++;
      }
    }
  }
  // Toeplitz trial predictor hint update for any built measure (O(n))
  for(int meas=0; meas<4; meas++){
    if(!ch->tz_done[meas] || ch->tz_dead[meas] || !fr->tz_p[meas].ok) continue;
    pm_tz_p_t *tp = &fr->tz_p[meas];
    if(!(tp->B_hi > 0.0)) continue;
    double r = ch->tz_C_mid[meas] / tp->B_hi;
    if(!isfinite(r) || fabs(r) >= 1.0) continue;
    double *dst = ch->tz_hint[meas];
    dst[0] = 0.0;
    for(int i=0; i<n; i++) dst[i + 1] = tp->p[i];
    int okh = 1;
    for(int i=0; i<n; i++){ dst[i] -= r * tp->p[n - 1 - i]; if(!isfinite(dst[i])) okh = 0; }
    dst[n] = 1.0;
    if(okh) ch->tz_has_hint[meas] = 1;
  }
}

// Direct PSD infeasibility proof for vb_levinson proposal (Section 3).
static int pm_tz_direct_dead(int n){
  if(!pm_inited_ || n < 1 || n >= PM_MAXN) return 0;
  pm_frame_t *fr = &pm_fr_[n];
  pm_child_t *ch = &fr->ch;
  if(!ch->valid || ch->E != E_[n] || !pm_prefix_matches(fr, n)) pm_child_begin(n, E_[n]);
  if(ch->mom_dead){ pm_direct_cnt++; return 1; }
  if(!ch->mom_ok){ pm_unset_cnt++; return 0; }
  // Try cheap linear interval Levinson dot first when available
  if(fr->lev_par_ok){
    pm_lev_child(n);
    if(ch->lev_dead){ pm_direct_cnt++; return 1; }
  }
  // Build/use plain shared pair
  pm_tz_child(n, 0);
  if(ch->tz_dead[0]){ pm_direct_cnt++; return 1; }
  return 0;
}

// Check normalized upper bound D_hi against AM-GM threshold: D_hi * L^{d+N} * (F_hi - e_*)^N < N^N.
static int pm_det_kills(int ia, int dl, pm_norm_t D_hi, double extra_lo){
  if(!D_hi.ok || !pm_F0_ok_) return 0;
  double f_hi = pm_up(pm_F0_.hi - extra_lo);
  if(!(f_hi <= DBL_MAX)) return 0;
  if(f_hi <= 0.0) return 1;
  pm_norm_t fn = pm_norm_pow_up(pm_norm_d(f_hi), 2*t);
  pm_norm_t lhs = pm_norm_mul_up(pm_norm_mul_up(D_hi, pm_Ldn_hi_[ia][dl]), fn);
  return pm_norm_lt(lhs, pm_NN_lo_);
}

// Squared check for augmented measure: Delta_hi * det_aug_hi * L^{2(d+N)} * (F_hi - e_*)^{2N} < 4^{ia*dl} * N^{2N}.
static int pm_det_aug_kills(int ia, int dl, pm_norm_t Delta_hi, pm_norm_t det_aug_hi, double extra_lo){
  if(!Delta_hi.ok || !det_aug_hi.ok || !pm_F0_ok_) return 0;
  double f_hi = pm_up(pm_F0_.hi - extra_lo);
  if(!(f_hi <= DBL_MAX)) return 0;
  if(f_hi <= 0.0) return 1;
  pm_norm_t f2n = pm_norm_pow_up(pm_norm_d(f_hi), 4*t);
  pm_norm_t lhs = pm_norm_mul_up(pm_norm_mul_up(pm_norm_mul_up(Delta_hi, det_aug_hi), pm_L2dn_hi_[ia][dl]), f2n);
  return pm_norm_lt(lhs, (ia && dl) ? pm_NN2_4_lo_ : pm_NN2_lo_);
}

static inline double pm_norm_log_hi(pm_norm_t x){
  if(!x.ok) return (double)NAN;
  piv_t lm = piv_log_pt(x.m);
  if(!piv_ok(lm)) return (double)NAN;
  piv_t r = piv_add(lm, piv_mul(piv_pt((double)x.e), pm_ln2_));
  return piv_ok(r) ? r.hi : (double)NAN;
}

// Section 3: Fast certified Toeplitz + energy check for case (ia, dl).
static int pm_toep_case_dead(int n, int ia, int dl){
  if(!pm_inited_ || !pm_F0_ok_ || n < 1 || n >= PM_MAXN) return 0;
  pm_frame_t *fr = &pm_fr_[n];
  pm_child_t *ch = &fr->ch;
  if(!ch->valid || ch->E != E_[n] || !pm_prefix_matches(fr, n)) pm_child_begin(n, E_[n]);
  if(pm_en_case_dead(n, ia, dl, 1)) return 1;
  if(!ch->mom_ok){ pm_unset_cnt++; return 0; }
  pm_ensure_q(fr);
  if(ch->req_dead[ia][dl]) return 1;
  double ex = 0.0;
  if(dl && ch->hq0) ex = pm_dn((ia ? 0.5 : 1.0) / ch->q0_hi);
  if(ia && ch->hq4){ double e4 = pm_dn((dl ? 0.5 : 1.0) / ch->q4_hi); ex = (ex > 0.0) ? pm_dn(ex + e4) : e4; }
  // 1. Interval Levinson joint bound (cheap when parent Levinson is alive)
  if(fr->lev_par_ok){
    pm_lev_child(n);
    if(ch->lev_dead){ pm_direct_cnt++; return 1; }
    if(ch->lev_alpha_ok && ch->lev_D[dl][ia].ok){
      double lg = pm_norm_log_hi(ch->lev_D[dl][ia]);
      if(isfinite(lg)) pm_record_logD(ch, ia, dl, lg);
      if(pm_det_kills(ia, dl, ch->lev_D[dl][ia], ex)){ pm_joint_cnt++; return 1; }
    }
  }
  // 2. Shared plain Toeplitz pair (direct + split)
  pm_tz_child(n, 0);
  if(ch->tz_dead[0]){ pm_direct_cnt++; return 1; }
  if(ch->tz_b_ok[0] && ch->tz_det[0].ok){
    pm_norm_t Dsp = ch->tz_det[0];
    int sp_ok = 1;
    if(dl){
      if(!ch->hq0) sp_ok = 0;
      else Dsp = pm_norm_mul_up(Dsp, pm_norm_d(pm_up(ch->q0_hi / (double)L)));
    }
    if(ia){
      if(!ch->hq4) sp_ok = 0;
      else Dsp = pm_norm_mul_up(Dsp, pm_norm_d(pm_up(ch->q4_hi / (double)L)));
    }
    if(sp_ok && Dsp.ok){
      double lg = pm_norm_log_hi(Dsp);
      if(isfinite(lg)) pm_record_logD(ch, ia, dl, lg);
      if(pm_det_kills(ia, dl, Dsp, ex)){ pm_split_cnt++; return 1; }
    }
  }
  // 3. Augmented measure (only when ia || dl and cheaper tests didn't kill)
  if(ia || dl){
    int meas = (ia << 1) | dl;
    pm_tz_child(n, meas);
    if(ch->tz_dead[meas]){ pm_aug_cnt++; return 1; }
    if(ch->tz_b_ok[0] && ch->tz_det[0].ok && ch->tz_b_ok[meas] && ch->tz_det[meas].ok){
      // Record logD_hi = 0.5 * (log Delta + log det_aug) - (ia*dl)*ln2
      double l0 = pm_norm_log_hi(ch->tz_det[0]), l1 = pm_norm_log_hi(ch->tz_det[meas]);
      if(isfinite(l0) && isfinite(l1)){
        double lj = pm_up(0.5 * pm_up(l0 + l1));
        if(ia && dl) lj = pm_up(lj - pm_ln2_.lo);
        if(isfinite(lj)) pm_record_logD(ch, ia, dl, lj);
      }
      if(pm_det_aug_kills(ia, dl, ch->tz_det[0], ch->tz_det[meas], ex)){ pm_aug_cnt++; return 1; }
    }
  }
  return 0;
}

// ---- Section 7: Parent-level determinant threshold window (b_*) ----
// Moves the plain/split determinant comparison ahead of the sibling loop (never uses child maxima!).
// Narrows [Emin, Emax] and updates *mask_io in place for A1B0; returns 1 if entire parent is dead.
static int pm_parent_det_window(int n, int *mask_io, long long *pEmin, long long *pEmax){
  if(!pm_inited_ || !pm_F0_ok_ || n < 2 || n >= PM_MAXN || n >= 2*t) return 0;
  long long Emin = *pEmin, Emax = *pEmax;
  if(Emax < Emin || (Emax - Emin + 1) < 4) return 0;        // only pay setup on nontrivial sibling runs
  pm_frame_t *fr = &pm_fr_[n];
  if(!pm_prefix_matches(fr, n) || !fr->has_mom_base){ pm_unset_cnt++; return 0; }
  pm_tz_parent(n, 0);
  pm_tz_p_t *tp = &fr->tz_p[0];
  if(!tp->ok) return 0;
  if(tp->parent_dead || tp->B_hi < 0.0){
    pm_window_skipped_cnt += (Emax - Emin + 1);
    *pEmin = Emax + 1; *pEmax = Emin - 1;
    return 1;
  }
  if(!tp->P_prev.ok || !(tp->B_hi > 0.0)) return 0;
  // Parent-only box upper bounds on U = |Q(0)| and V = |Q(4)| (independent of E_n!)
  double U_par = (double)((__int128)L * ipow4_[t]), V_par = U_par;
  if(n >= 3){
    long double q0l, q4l;
    if(a6x_newton_hi(n - 1, (__int128)E_[n - 1], (__int128)E_[n - 2], &q0l)){
      double d = pm_up((double)q0l); if((long double)d < q0l) d = pm_up(d);
      if(d > 0.0 && d < U_par) U_par = d;
    }
    __int128 e1, e2;
    if(a6x_ew(n - 1, &e1) && a6x_ew(n - 2, &e2) && a6x_newton_hi(n - 1, e1, e2, &q4l)){
      double d = pm_up((double)q4l); if((long double)d < q4l) d = pm_up(d);
      if(d > 0.0 && d < V_par) V_par = d;
    }
  }
  int ia_list[2], dl_list[2], bit_list[2] = {0, 0}, nc = 0;
  if(mode == MODE_A1B0 && a1b0_alive_on && mask_io){
    if(*mask_io & ALIVE_A1){ ia_list[nc] = 1; dl_list[nc] = 1; bit_list[nc] = ALIVE_A1; nc++; }
    if(*mask_io & ALIVE_B0){ ia_list[nc] = 0; dl_list[nc] = 0; bit_list[nc] = ALIVE_B0; nc++; }
  } else {
    nc = a6_mode_cases(ia_list, dl_list);
  }
  if(nc <= 0) return 0;
  int N = 2*t, rem = N - n;
  long long hull_lo = Emax + 1, hull_hi = Emin - 1;
  int any_unbounded = 0;
  // c_n(E) = (sb - (-1)^n n L^{n-1} E) / L^n; slope in E is (-1)^{n+1} n / L
  piv_t cb = piv_div_pos(piv_i128(fr->sb), pm_ipL_[n]);
  piv_t sl = piv_div_pos(piv_pt((double)n), piv_pt((double)L));
  if(!piv_ok(cb) || !piv_ok(sl) || !(sl.lo > 0.0)){ pm_guard_cnt++; return 0; }
  for(int a=0; a<nc; a++){
    int ia = ia_list[a], dl = dl_list[a];
    double ex = 0.0;
    if(dl) ex = pm_dn((ia ? 0.5 : 1.0) / U_par);
    if(ia){ double e4 = pm_dn((dl ? 0.5 : 1.0) / V_par); ex = (ex > 0.0) ? pm_dn(ex + e4) : e4; }
    double f_hi = pm_up(pm_F0_.hi - ex);
    if(!(f_hi <= DBL_MAX)){ pm_guard_cnt++; any_unbounded = 1; break; }
    if(f_hi <= 0.0){
      if(mask_io && bit_list[a]) *mask_io &= ~bit_list[a];
      continue;
    }
    pm_norm_t K = pm_norm_d(1.0);
    if(dl) K = pm_norm_mul_up(K, pm_norm_d(pm_up(U_par / (double)L)));
    if(ia) K = pm_norm_mul_up(K, pm_norm_d(pm_up(V_par / (double)L)));
    pm_norm_t base_lhs = pm_norm_mul_up(pm_norm_mul_up(tp->P_prev, K),
                                        pm_norm_mul_up(pm_Ldn_hi_[ia][dl], pm_norm_pow_up(pm_norm_d(f_hi), N)));
    if(!base_lhs.ok){ pm_guard_cnt++; any_unbounded = 1; break; }
    // Find certified b_* >= 0 with base_lhs * b_*^{N-n} < N^N
    double bstar = 0.0;
    // Float trial root: b_trial = (N^N / base_lhs)^{1/rem}
    double log_ratio = (log(pm_NN_lo_.m) - log(base_lhs.m)) + (double)(pm_NN_lo_.e - base_lhs.e) * 0.6931471805599453;
    double b_try = exp(log_ratio / (double)rem) * (1.0 - 1e-12);
    if(b_try > 0.0 && isfinite(b_try)){
      for(int it=0; it<6; it++){
        pm_norm_t lhs = pm_norm_mul_up(base_lhs, pm_norm_pow_up(pm_norm_d(b_try), rem));
        if(pm_norm_lt(lhs, pm_NN_lo_)){ bstar = b_try; break; }
        b_try *= (1.0 - 1e-9);
        if(!(b_try > 0.0)) break;
      }
    }
    if(tp->B_hi < bstar){
      if(mask_io && bit_list[a]) *mask_io &= ~bit_list[a];
      continue;
    }
    double diff_hi = (bstar > 0.0) ? pm_up(tp->B_hi - bstar) : tp->B_hi;
    if(!(diff_hi >= 0.0) || !isfinite(diff_hi)){ pm_guard_cnt++; any_unbounded = 1; break; }
    double rad = (bstar > 0.0) ? pm_up(sqrt(pm_up(tp->B_hi * diff_hi))) : tp->B_hi;
    if(!isfinite(rad)){ pm_guard_cnt++; any_unbounded = 1; break; }
    // |C0 + c_n| <= rad => c_n in [-rad - C0.hi, rad - C0.lo]
    double clo = pm_dn(-rad - tp->C0.hi), chi = pm_up(rad - tp->C0.lo);
    piv_t e_iv = (n & 1) ? piv_div_pos(piv_sub(piv_mk(clo, chi), cb), sl)
                         : piv_div_pos(piv_sub(cb, piv_mk(clo, chi)), sl);
    long long lo_a = Emin, hi_a = Emax;
    int rbox = piv_ok(e_iv) ? pm_int_box(e_iv.lo, e_iv.hi, Emin, Emax, &lo_a, &hi_a) : -1;
    if(rbox < 0){ pm_guard_cnt++; any_unbounded = 1; break; }
    if(rbox == 0){
      if(mask_io && bit_list[a]) *mask_io &= ~bit_list[a];
      continue;
    }
    if(lo_a < hull_lo) hull_lo = lo_a;
    if(hi_a > hull_hi) hull_hi = hi_a;
  }
  if(any_unbounded) return 0;
  if(hull_lo > hull_hi){
    pm_window_skipped_cnt += (Emax - Emin + 1);
    *pEmin = Emax + 1; *pEmax = Emin - 1;
    return 1;
  }
  long long skip = (hull_lo - Emin) + (Emax - hull_hi);
  if(skip > 0) pm_window_skipped_cnt += skip;
  *pEmin = hull_lo; *pEmax = hull_hi;
  return 0;
}

// ========================================================================================================
// Section 4: One tail quadratic for all siblings (shared rows, cheap dual, completed squares,
//            convex residual window, and certified B1 endpoint-first)
// ========================================================================================================

// Build shared exact affine tail rows once per parent (k = n+1 .. 2n-1).
static int pm_rows_ensure(int n, long long E0, __int128 x0){
  if(!pm_inited_ || n < 2 || n >= PM_MAXN || n > t - 2) return 0;
  pm_frame_t *fr = &pm_fr_[n];
  if(!pm_prefix_matches(fr, n)){ pm_unset_cnt++; return 0; }
  if(fr->rows_built) return fr->rows_ok;
  fr->rows_built = 1;
  fr->rows_ok = 0;
  pm_row_build_cnt++;
  int u = t - n;
  if(u < 1 || u > TPU) return 0;
  fr->tail_E0 = E0;
  fr->tail_x0 = x0;
  for(int i=0; i<u; i++){
    __int128 bx;
    if(__builtin_mul_overflow(ibinom_[2*t][n + 1 + i], (__int128)L, &bx)){ pm_ovf_cnt++; return 0; }
    piv_t bv = piv_i128(bx);
    if(!piv_ok(bv) || !(bv.hi < 4.0e15)){ pm_guard_cnt++; return 0; }
    fr->tail_Bhi[i] = bv.hi;
  }
  a6r_rows(n, 2*n - 1, &fr->tail_R);
  if(fr->tail_R.kok <= n) return 0;
  fr->rows_ok = 1;
  return 1;
}

// Row k in binary64 intervals for A_n = x0 + X and case (ia, dl): c_k + o_k = bb + gx*X + sum_i G[i]*y_i.
static int pm_row_piv(const a6r_t *R, int n, int k, __int128 x0, int ia, int dl, piv_t *bb, piv_t *gx, piv_t *G){
  int u = t - n, ovf = 0, oo = (dl ? ((k & 1) ? -1 : 1) : 0) + ia;
  __int128 x, b;
  if(k <= n || k > R->kok || k >= 64 || ipowL_[k] <= 0) return 0;
  ovf |= __builtin_mul_overflow(R->g[k][0], x0, &x);
  ovf |= __builtin_add_overflow(R->base[k], x, &b);
  ovf |= __builtin_mul_overflow((__int128)2, b, &b);
  ovf |= __builtin_mul_overflow((__int128)oo, ipowL_[k], &x);
  ovf |= __builtin_add_overflow(b, x, &b);
  if(ovf){ pm_ovf_cnt++; return 0; }
  *bb = piv_div_pos(piv_i128(b), piv_mul(piv_pt(2.0), pm_ipL_[k]));
  *gx = piv_div_pos(piv_i128(R->g[k][0]), pm_ipL_[k]);
  if(!piv_ok(*bb) || !piv_ok(*gx)){ pm_guard_cnt++; return 0; }
  for(int i=0; i<u; i++){
    G[i] = piv_div_pos(piv_i128(R->g[k][i + 1]), pm_ipL_[k]);
    if(!piv_ok(G[i])){ pm_guard_cnt++; return 0; }
  }
  return 1;
}

// Section 4: Cheap dual parent setup from shared rows and actual finite lb, lg dyadics.
static void pm_dual_parent(int n, int q, int v, int ia, int dl){
  pm_frame_t *fr = &pm_fr_[n];
  pm_dual_p_t *dp = &fr->dual_p[q][v];
  if(dp->built && dp->ia == ia && dp->dl == dl) return;
  dp->built = 1; dp->ok = 0; dp->ia = ia; dp->dl = dl;
  if(q < 0 || q >= tp_nm || v < 0 || v >= 2) return;
  int m = tp_mem_[q], u = t - n;
  dp->m = m;
  if(m < 0 || m >= ck_nb || !a6_mem_[m].ok || u < 1 || u > TPU) return;
  a6t_rec_t *tr = &a6t_[n][q][v];
  if(!tr->have) return;
  if(!fr->rows_built || !fr->rows_ok){ pm_unset_cnt++; return; }
  dp->nr = tr->nr;
  for(int i=0; i<u; i++) dp->Bhi[i] = fr->tail_Bhi[i];
  piv_t z = piv_pt(0.0);
  dp->N0 = dp->N1 = dp->N2 = dp->D0 = dp->D1 = dp->D2 = z;
  for(int i=0; i<u; i++) dp->E0[i] = dp->E1[i] = z;
  for(int a=0; a<tr->nr; a++){
    int k = tr->k[a];
    dp->k[a] = (unsigned char)k;
    double wlo = (k < 64) ? a6_mem_[m].w_lo[k] : 0.0;
    double lb = (double)tr->lb[a], lg = (double)tr->lg[a];
    if(!isfinite(lb) || !isfinite(lg)){ pm_guard_cnt++; return; }
    if(!(wlo > 0.0) || (lb == 0.0 && lg == 0.0)) continue;
    piv_t bb, gx, G[TPU], LB = piv_pt(lb), LG = piv_pt(lg), W = piv_pt(wlo);
    if(!pm_row_piv(&fr->tail_R, n, k, tr->x0, ia, dl, &bb, &gx, G)) return;
    dp->N0 = piv_add(dp->N0, piv_mul(LB, bb));
    dp->N1 = piv_add(dp->N1, piv_add(piv_mul(LB, gx), piv_mul(LG, bb)));
    dp->N2 = piv_add(dp->N2, piv_mul(LG, gx));
    for(int i=0; i<u; i++){
      dp->E0[i] = piv_add(dp->E0[i], piv_mul(LB, G[i]));
      dp->E1[i] = piv_add(dp->E1[i], piv_mul(LG, G[i]));
    }
    dp->D0 = piv_add(dp->D0, piv_div_pos(piv_sqr(LB), W));
    dp->D1 = piv_add(dp->D1, piv_div_pos(piv_mul(LB, LG), W));
    dp->D2 = piv_add(dp->D2, piv_div_pos(piv_sqr(LG), W));
  }
  if(!piv_ok(dp->N0) || !piv_ok(dp->N1) || !piv_ok(dp->N2) ||
     !piv_ok(dp->D0) || !piv_ok(dp->D1) || !piv_ok(dp->D2)){ pm_guard_cnt++; return; }
  double e0s = 0.0, e1s = 0.0;
  for(int i=0; i<u; i++){
    if(!piv_ok(dp->E0[i]) || !piv_ok(dp->E1[i])){ pm_guard_cnt++; return; }
    e0s = pm_up(e0s + pm_up(piv_abs_hi(dp->E0[i]) * dp->Bhi[i]));
    e1s = pm_up(e1s + pm_up(piv_abs_hi(dp->E1[i]) * dp->Bhi[i]));
  }
  if(!isfinite(e0s) || !isfinite(e1s)){ pm_guard_cnt++; return; }
  dp->e0_sum = e0s; dp->e1_sum = e1s;
  dp->ok = 1;
}

// Certified dual penalty lower bound for child E (cached across all three tail/lattice exits).
static int pm_dual_pen_lo(int n, int q, int v, int ia, int dl, double *pen_out){
  if(!pm_inited_ || n < 2 || n >= PM_MAXN || q < 0 || q >= tp_nm || v < 0 || v >= 2) return 0;
  pm_frame_t *fr = &pm_fr_[n];
  pm_child_t *ch = &fr->ch;
  if(!ch->valid || ch->E != E_[n] || !ch->mom_ok){ pm_unset_cnt++; return 0; }
  if(ch->dual_done[q][v] && fr->dual_p[q][v].ia == ia && fr->dual_p[q][v].dl == dl){
    if(ch->dual_ok[q][v]){ *pen_out = ch->dual_pen[q][v]; return 1; }
    return 0;
  }
  ch->dual_done[q][v] = 1; ch->dual_ok[q][v] = 0;
  pm_dual_parent(n, q, v, ia, dl);
  pm_dual_p_t *dp = &fr->dual_p[q][v];
  if(!dp->ok) return 0;
  pm_dual_cnt++;
  a6t_rec_t *tr = &a6t_[n][q][v];
  __int128 X;
  if(__builtin_sub_overflow(ch->A_n, tr->x0, &X) || X > ((__int128)1 << 52) || X < -((__int128)1 << 52)){ pm_guard_cnt++; return 0; }
  double xd = (double)(long long)X;
  piv_t x = piv_pt(xd), x2 = piv_sqr(x);
  piv_t num_iv = piv_add(piv_add(dp->N0, piv_mul(dp->N1, x)), piv_mul(dp->N2, x2));
  piv_t den_iv = piv_add(piv_add(dp->D0, piv_mul(piv_mul(piv_pt(2.0), dp->D1), x)), piv_mul(dp->D2, x2));
  if(!piv_ok(num_iv) || !piv_ok(den_iv) || !(den_iv.hi > 0.0)){ pm_guard_cnt++; return 0; }
  double p_lo = piv_abs_lo(num_iv);
  // Compute both fast pre-summed and tighter column-by-column lower bound (all columns mandatory!)
  double a_col = p_lo;
  int u = t - n;
  for(int i=0; i<u; i++){
    double ei = piv_abs_hi(piv_add(dp->E0[i], piv_mul(dp->E1[i], x)));
    a_col = pm_dn(a_col - pm_up(ei * dp->Bhi[i]));
  }
  if(!(a_col > 0.0)) return 0;
  double pl = pm_dn(pm_dn(a_col * a_col) / den_iv.hi);
  if(!isfinite(pl)){ pm_guard_cnt++; return 0; }
  if(!(pl > 0.0)) return 0;
  ch->dual_pen[q][v] = pl;
  ch->dual_ok[q][v] = 1;
  *pen_out = pl;
  return 1;
}

// Section 4: Completed squares per parent (eliminates real y_0..y_{u-1} in intervals once per parent).
static void pm_factor_parent(int n, int q, int v, int ia, int dl){
  pm_frame_t *fr = &pm_fr_[n];
  pm_fac_p_t *fc = &fr->fac_p[q][v];
  if(fc->built && fc->ia == ia && fc->dl == dl) return;
  fc->built = 1; fc->ok = 0; fc->ia = ia; fc->dl = dl;
  if(q < 0 || q >= tp_nm || v < 0 || v >= 2) return;
  int m = tp_mem_[q], u = t - n;
  fc->u = u; fc->m = m;
  if(m < 0 || m >= ck_nb || !a6_mem_[m].ok || u < 1 || u > TPU) return;
  if(!fr->rows_ok){ pm_unset_cnt++; return; }
  int dim = u + 2;
  piv_t H[TPU+2][TPU+2];
  for(int i=0; i<dim; i++) for(int j=0; j<dim; j++) H[i][j] = piv_pt(0.0);
  int used_rows = 0;
  for(int k=n+1; k<=fr->tail_R.kok && k<64; k++){
    double wlo = a6_mem_[m].w_lo[k];
    if(!(wlo > 0.0)) continue;
    piv_t bb, gx, G[TPU], col[TPU+2];
    if(!pm_row_piv(&fr->tail_R, n, k, fr->tail_x0, ia, dl, &bb, &gx, G)) return;
    for(int i=0; i<u; i++) col[i] = G[i];
    col[u] = gx; col[u + 1] = bb;
    piv_t W = piv_pt(wlo);
    for(int i=0; i<dim; i++){
      piv_t wci = piv_mul(W, col[i]);
      H[i][i] = piv_add(H[i][i], piv_mul(W, piv_sqr(col[i])));
      for(int j=i+1; j<dim; j++) H[i][j] = piv_add(H[i][j], piv_mul(wci, col[j]));
    }
    used_rows++;
  }
  if(used_rows < u){ pm_rank_fail_cnt++; return; }
  for(int i=0; i<dim; i++){
    for(int j=i; j<dim; j++){
      if(!piv_ok(H[i][j])){ pm_guard_cnt++; return; }
      H[j][i] = H[i][j];
    }
  }
  // Eliminate integer coordinates i = 0..u-1; never require positive pivots on columns u (X) or u+1 (1).
  for(int i=0; i<u; i++){
    if(!piv_ok(H[i][i]) || !(H[i][i].lo > 0.0)){ pm_rank_fail_cnt++; return; }
    fc->d[i] = H[i][i];
    for(int j=i+1; j<dim; j++){
      fc->R[i][j] = piv_div_pos(H[i][j], fc->d[i]);
      if(!piv_ok(fc->R[i][j])){ pm_rank_fail_cnt++; return; }
    }
    for(int j=i+1; j<dim; j++){
      H[j][j] = piv_sub(H[j][j], piv_div_pos(piv_sqr(H[i][j]), fc->d[i]));
      if(!piv_ok(H[j][j])){ pm_rank_fail_cnt++; return; }
      for(int k=j+1; k<dim; k++){
        H[j][k] = piv_sub(H[j][k], piv_mul(H[i][j], fc->R[i][k]));
        if(!piv_ok(H[j][k])){ pm_rank_fail_cnt++; return; }
        H[k][j] = H[j][k];
      }
    }
  }
  fc->q2 = H[u][u];
  fc->q1 = H[u][u + 1];
  fc->q0 = H[u + 1][u + 1];
  if(!piv_ok(fc->q2) || !piv_ok(fc->q1) || !piv_ok(fc->q0)){ pm_guard_cnt++; return; }
  fc->ok = 1;
  pm_factor_cnt++;
}

// Evaluate completed-squares real residual lower bound q(X)_lo >= 0.
static inline int pm_fac_q_lo(const pm_fac_p_t *fc, double xd, double *q_lo_out){
  piv_t x = piv_pt(xd), x2 = piv_sqr(x);
  piv_t q = piv_add(piv_add(piv_mul(fc->q2, x2), piv_mul(piv_mul(piv_pt(2.0), fc->q1), x)), fc->q0);
  if(!piv_ok(q)){ pm_guard_cnt++; return 0; }
  *q_lo_out = (q.lo > 0.0) ? q.lo : 0.0;
  return 1;
}

// Section 4: Fast certified tail test for case (ia, dl) using dual and completed-square residual (max, never sum).
static int pm_tail_case_dead(int n, int v, int ia, int dl, int use_q){
  if(!pm_inited_ || !pm_F0_ok_ || n < 2 || n >= PM_MAXN) return 0;
  pm_frame_t *fr = &pm_fr_[n];
  pm_child_t *ch = &fr->ch;
  if(!ch->valid || ch->E != E_[n] || !ch->mom_ok){ pm_unset_cnt++; return 0; }
  if(use_q) pm_ensure_q(fr);
  if(ch->req_dead[ia][dl]) return 1;
  double R_lo = use_q ? ch->req_lo[ia][dl] : pm_req0_lo_[ia][dl];
  int v_bank = (ck_nvar > 1 && (ia || dl)) ? 1 : 0;
  pm_ensure_tp_bank(fr, v_bank);
  for(int q=0; q<tp_nm; q++){
    int m = tp_mem_[q];
    if(m < 0 || m >= ck_nb || !a6_mem_[m].ok || !ch->loss_ok[v_bank][m]) continue;
    double U_m = pm_up(a6_mem_[m].c_hi_d[dl][ia] - ch->loss[v_bank][m]);
    if(!isfinite(U_m)){ pm_guard_cnt++; continue; }
    double S = pm_up(U_m - R_lo);
    if(S < 0.0) return 1;
    double best_pen = 0.0;
    double pen_d = 0.0;
    if(pm_dual_pen_lo(n, q, v, ia, dl, &pen_d) && pen_d > best_pen) best_pen = pen_d;
    if(fr->fac_p[q][v].built && fr->fac_p[q][v].ok && fr->fac_p[q][v].ia == ia && fr->fac_p[q][v].dl == dl){
      __int128 X;
      if(!__builtin_sub_overflow(ch->A_n, fr->tail_x0, &X) && X <= ((__int128)1 << 52) && X >= -((__int128)1 << 52)){
        double qlo = 0.0;
        if(pm_fac_q_lo(&fr->fac_p[q][v], (double)(long long)X, &qlo) && qlo > best_pen) best_pen = qlo;
      }
    }
    if(best_pen > S) return 1;
  }
  return 0;
}

// Section 4: Checked Newton continuation at a surviving lattice leaf (tests ALL tail rows k=n+1..2t-1
// against the ORIGINAL unpenalized slack S_orig; never adds squares again). Returns 0 if dead, 1 if alive.
static int pm_lat_leaf_alive(const pm_frame_t *fr, int m, int ia, int dl, double S_orig, const long long *y){
  pm_leaf_cnt++;
  int n = fr->n, u = t - n, N = 2*t, kl = (N - 1 > 63) ? 63 : (N - 1), ovf = 0;
  if(N > 62){ pm_guard_cnt++; return 1; }
  if(!fr->parent_ok || !fr->ch.mom_ok){ pm_unset_cnt++; return 1; }
  __int128 A[64], S[64], x, acc;
  A[0] = (__int128)L; S[0] = (__int128)N;
  for(int j=1; j<n; j++){ A[j] = fr->A_par[j]; S[j] = fr->S_par[j]; }
  A[n] = fr->ch.A_n; S[n] = fr->ch.S_n;
  for(int i=0; i<u; i++) A[n + 1 + i] = (__int128)y[i];
  for(int j=t+1; j<=N; j++) A[j] = A[N - j];
  double tl = 0.0;
  for(int k=n+1; k<=kl; k++){
    if(ipowL_[k] <= 0) break;
    ovf |= __builtin_mul_overflow((__int128)k, A[k], &x);
    ovf |= __builtin_mul_overflow(x, ipowL_[k - 1], &acc);
    for(int i=1; i<k; i++){
      ovf |= __builtin_mul_overflow(A[i], ipowL_[i - 1], &x);
      ovf |= __builtin_mul_overflow(x, S[k - i], &x);
      ovf |= __builtin_add_overflow(acc, x, &acc);
    }
    ovf |= __builtin_sub_overflow((__int128)0, acc, &S[k]);
    if(ovf) break;
    double wlo = a6_mem_[m].w_lo[k];
    if(!(wlo > 0.0)) continue;
    double x2lo = 0.0;
    if(!pm_x2_lo(k, S[k], dl, ia, &x2lo)) continue;
    tl = pm_dn(tl + pm_dn(wlo * x2lo));
    if(tl > S_orig) return 0;
  }
  return 1;
}

// Section 4: Completed-squares integer lattice DFS (returns 1 if a point may survive or budget hit, 0 if PROVEN dead).
static int pm_lat_dfs(const pm_frame_t *fr, const pm_fac_p_t *fc, int ia, int dl,
                      double xd, double S_orig, int z, double T_rem, long long *y, int *budget){
  if(z < 0) return pm_lat_leaf_alive(fr, fc->m, ia, dl, S_orig, y);
  if(!(T_rem >= 0.0) || !isfinite(T_rem)){ pm_guard_cnt++; return 1; }
  int u = fc->u;
  piv_t s = piv_add(piv_mul(fc->R[z][u], piv_pt(xd)), fc->R[z][u + 1]);
  for(int j=z+1; j<u; j++) s = piv_add(s, piv_mul(fc->R[z][j], piv_pt((double)y[j])));
  if(!piv_ok(s) || !(fc->d[z].lo > 0.0)){ pm_guard_cnt++; return 1; }
  double rad = pm_up(sqrt(pm_up(T_rem / fc->d[z].lo)));
  if(!isfinite(rad)){ pm_guard_cnt++; return 1; }
  long long bl = (long long)floor(fr->tail_Bhi[z]);
  long long ylo = 0, yhi = -1;
  int rbox = pm_int_box(pm_dn(-s.hi - rad), pm_up(-s.lo + rad), -bl, bl, &ylo, &yhi);
  if(rbox < 0){ pm_guard_cnt++; return 1; }
  if(rbox == 0) return 0;
  // Trial center affects enumeration order only
  double xcd = round(-0.5 * (s.lo + s.hi));
  long long xc = (xcd < (double)ylo) ? ylo : ((xcd > (double)yhi) ? yhi : (long long)xcd);
  for(long long step = 0; ; step++){
    long long cands[2]; int nc = 0;
    if(step == 0){ cands[nc++] = xc; }
    else {
      if(xc + step <= yhi) cands[nc++] = xc + step;
      if(xc - step >= ylo) cands[nc++] = xc - step;
    }
    if(nc == 0) break;
    for(int ci=0; ci<nc; ci++){
      if(--(*budget) <= 0){ pm_budget_cnt++; return 1; }
      pm_lat_visit_cnt++;
      long long yv = cands[ci];
      piv_t diff = piv_add(piv_pt((double)yv), s);
      double da = piv_abs_lo(diff);
      double cost = (da > 0.0) ? pm_dn(fc->d[z].lo * pm_dn(da * da)) : 0.0;
      if(!(cost >= 0.0)) cost = 0.0;
      double T_next = pm_up(T_rem - cost);
      if(T_next < 0.0) continue;
      y[z] = yv;
      if(pm_lat_dfs(fr, fc, ia, dl, xd, S_orig, z - 1, T_next, y, budget)) return 1;
      if(*budget <= 0) return 1;
    }
  }
  return 0;
}

// Section 4: Fast certified lattice decision for case (ia, dl) at variant v (returns 1 ONLY if PROVEN dead).
static int pm_lat_case_dead(int n, int v, int ia, int dl){
  if(!pm_inited_ || !pm_F0_ok_ || n < 2 || n >= PM_MAXN || tp_nm < 1 || v < 0 || v >= 2) return 0;
  pm_frame_t *fr = &pm_fr_[n];
  pm_child_t *ch = &fr->ch;
  if(!ch->valid || ch->E != E_[n] || !ch->mom_ok){ pm_unset_cnt++; return 0; }
  int m = tp_mem_[0];
  int v_bank = (ck_nvar > 1 && (ia || dl)) ? 1 : 0;
  pm_ensure_tp_bank(fr, v_bank);
  if(m < 0 || m >= ck_nb || !a6_mem_[m].ok) return 0;
  if(!ch->loss_ok[v_bank][m]){ pm_unset_cnt++; return 0; }
  pm_ensure_q(fr);
  if(ch->req_dead[ia][dl]) return 1;
  double U_m = pm_up(a6_mem_[m].c_hi_d[dl][ia] - ch->loss[v_bank][m]);
  if(!isfinite(U_m)){ pm_guard_cnt++; return 0; }
  double S = pm_up(U_m - ch->req_lo[ia][dl]);
  if(S < 0.0) return 1;
  // Check standalone dual first (cached)
  double pen_d = 0.0;
  if(pm_dual_pen_lo(n, 0, v, ia, dl, &pen_d) && pen_d > S) return 1;
  // Ensure completed-square factorization for parent
  if(!fr->rows_ok){ pm_unset_cnt++; return 0; }
  pm_factor_parent(n, 0, v, ia, dl);
  pm_fac_p_t *fc = &fr->fac_p[0][v];
  if(!fc->ok) return 0;
  __int128 X;
  if(__builtin_sub_overflow(ch->A_n, fr->tail_x0, &X) || X > ((__int128)1 << 52) || X < -((__int128)1 << 52)){ pm_guard_cnt++; return 0; }
  double xd = (double)(long long)X, q_lo = 0.0;
  if(!pm_fac_q_lo(fc, xd, &q_lo)) return 0;
  if(q_lo > S) return 1;
  // Subtract ONLY q_lo from original slack S (never also deduct pen_d!)
  double T0 = pm_up(S - q_lo);
  if(T0 < 0.0) return 1;
  long long y[TPU];
  int budget = A6L_BUDGET;
  return !pm_lat_dfs(fr, fc, ia, dl, xd, S, fc->u - 1, T0, y, &budget);
}

// Section 7: Convex residual window on parent box using q(X(E)) + W_n (c_n(E) + o_n)^2 vs parent slack S_par.
// Evaluates f(E) and its E-derivative f'(E) in intervals; returns 1 if f(E)_lo > S_par and side-derivative certifies ray.
static int pm_res_ray_dead(const pm_frame_t *fr, const pm_fac_p_t *fc, int ia, int dl,
                           double S_par, long long Eb, int side){
  int n = fr->n, m = fc->m;
  if(!(fc->q2.lo >= 0.0)) return 0;                         // require certified convexity
  __int128 An, Sn; piv_t cn;
  if(pm_moment_eval(fr, Eb, &An, &Sn, &cn) != 1) return 0;
  __int128 X;
  if(__builtin_sub_overflow(An, fr->tail_x0, &X) || X > ((__int128)1 << 52) || X < -((__int128)1 << 52)){ pm_guard_cnt++; return 0; }
  double xd = (double)(long long)X;
  piv_t x = piv_pt(xd), x2 = piv_sqr(x);
  piv_t q = piv_add(piv_add(piv_mul(fc->q2, x2), piv_mul(piv_mul(piv_pt(2.0), fc->q1), x)), fc->q0);
  if(!piv_ok(q)){ pm_guard_cnt++; return 0; }
  double qlo = (q.lo > 0.0) ? q.lo : 0.0;
  // Add level-n term W_n (c_n(E) + o_n)^2
  double wn = a6_mem_[m].w_lo[n];
  double oo = 0.5 * (double)((dl ? ((n & 1) ? -1 : 1) : 0) + ia);
  piv_t z = piv_add(cn, piv_pt(oo));
  piv_t z2 = piv_sqr(z);
  if(!piv_ok(z) || !piv_ok(z2)){ pm_guard_cnt++; return 0; }
  double flo = pm_dn(qlo + pm_dn(wn * z2.lo));
  if(!(flo > S_par)) return 0;
  // Outward derivative in E: X'(E) = (-1)^n, c_n'(E) = (-1)^{n+1} n / L
  piv_t dq_dx = piv_mul(piv_pt(2.0), piv_add(piv_mul(fc->q2, x), fc->q1));
  piv_t df_q = (n & 1) ? piv_neg(dq_dx) : dq_dx;
  piv_t sl = piv_div_pos(piv_pt((double)(2 * n)), piv_pt((double)L));
  piv_t df_n = piv_mul(piv_mul(piv_pt(wn), sl), z);
  if(!(n & 1)) df_n = piv_neg(df_n);
  piv_t df = piv_add(df_q, df_n);
  if(!piv_ok(df)){ pm_guard_cnt++; return 0; }
  // side < 0 kills all E <= Eb when f'(Eb) <= 0; side > 0 kills all E >= Eb when f'(Eb) >= 0
  return (side < 0) ? (df.hi <= 0.0) : (df.lo >= 0.0);
}

static int pm_parent_res_window(int n, int tp_nv, const int *tp_vA, const int *tp_vD,
                                const int *tp_bit, int *mask_io, long long *pEmin, long long *pEmax){
  if(!pm_inited_ || !pm_F0_ok_ || n < 2 || n >= PM_MAXN || tp_nm < 1 || tp_nv < 1) return 0;
  long long Emin = *pEmin, Emax = *pEmax;
  if(Emax < Emin || (Emax - Emin + 1) < 6) return 0;
  pm_frame_t *fr = &pm_fr_[n];
  pm_frame_t *anc = &pm_fr_[n - 1];
  if(!fr->rows_ok || !pm_prefix_matches(anc, n - 1) || !anc->ch.valid || anc->ch.E != E_[n - 1] || !anc->ch.mom_ok){ pm_unset_cnt++; return 0; }
  int m = tp_mem_[0];
  if(m < 0 || m >= ck_nb || !a6_mem_[m].ok) return 0;
  long long hull_lo = Emax + 1, hull_hi = Emin - 1;
  for(int v=0; v<tp_nv; v++){
    if(mask_io && tp_bit && !(*mask_io & tp_bit[v])) continue;
    int ia = tp_vA[v], dl = tp_vD[v];
    int v_bank = (ck_nvar > 1 && (ia || dl)) ? 1 : 0;
    if(!(anc->ch.bank_done[v_bank] || anc->ch.tp_bank_done[v_bank]) || !anc->ch.loss_ok[v_bank][m]){ pm_unset_cnt++; hull_lo = Emin; hull_hi = Emax; break; }
    double U_par = pm_up(a6_mem_[m].c_hi_d[dl][ia] - anc->ch.loss[v_bank][m]);
    double S_par = pm_up(U_par - pm_req0_lo_[ia][dl]);
    if(!isfinite(S_par)){ pm_guard_cnt++; hull_lo = Emin; hull_hi = Emax; break; }
    if(S_par < 0.0){ if(mask_io && tp_bit) *mask_io &= ~tp_bit[v]; continue; }
    pm_factor_parent(n, 0, v, ia, dl);
    pm_fac_p_t *fc = &fr->fac_p[0][v];
    if(!fc->ok || !(fc->q2.lo >= 0.0)){ hull_lo = Emin; hull_hi = Emax; break; }
    long long lo_v = Emin, hi_v = Emax;
    // Trim from left edge Emin if dead with nonpositive derivative
    if(pm_res_ray_dead(fr, fc, ia, dl, S_par, lo_v, -1)){
      long long a = lo_v, b = hi_v;
      if(pm_res_ray_dead(fr, fc, ia, dl, S_par, b, -1)){
        lo_v = hi_v + 1;
      } else {
        while(b - a > 1){
          long long mid = a + (b - a) / 2;
          if(pm_res_ray_dead(fr, fc, ia, dl, S_par, mid, -1)) a = mid; else b = mid;
        }
        lo_v = a + 1;
      }
    }
    // Trim from right edge Emax if dead with nonnegative derivative
    if(lo_v <= hi_v && pm_res_ray_dead(fr, fc, ia, dl, S_par, hi_v, +1)){
      long long a = lo_v, b = hi_v;
      if(pm_res_ray_dead(fr, fc, ia, dl, S_par, a, +1)){
        hi_v = lo_v - 1;
      } else {
        while(b - a > 1){
          long long mid = a + (b - a) / 2;
          if(pm_res_ray_dead(fr, fc, ia, dl, S_par, mid, +1)) b = mid; else a = mid;
        }
        hi_v = b - 1;
      }
    }
    if(lo_v > hi_v){
      if(mask_io && tp_bit) *mask_io &= ~tp_bit[v];
      continue;
    }
    if(lo_v < hull_lo) hull_lo = lo_v;
    if(hi_v > hull_hi) hull_hi = hi_v;
  }
  if(hull_lo > hull_hi){
    pm_res_window_skipped_cnt += (Emax - Emin + 1);
    *pEmin = Emax + 1; *pEmax = Emin - 1;
    return 1;
  }
  long long skip = (hull_lo - Emin) + (Emax - hull_hi);
  if(skip > 0) pm_res_window_skipped_cnt += skip;
  *pEmin = hull_lo; *pEmax = hull_hi;
  return 0;
}

// ---- Section 4: Certified B1 Endpoint-First from the same shared rows ----
// Unimodular integer coordinate substitution:
//   m = E_t = A(-1) = 2 sum_{j<t} (-1)^j A_j + (-1)^t A_t = href + (-1)^t b0,
//   where href = 2 sum_{j<=n} (-1)^j A_j and b0 = A_t + 2 sum_{i=0}^{u-2} (-1)^{u-1-i} y_i.
// Thus A_t = b0 - 2 sum_{i=0}^{u-2} (-1)^{u-1-i} y_i, and
//   r = b + g X + sum_{i=0}^{u-2} (G_i - 2 (-1)^{u-1-i} G_{u-1}) y_i + G_{u-1} b0.
// Eliminating y_0..y_{u-2} in intervals and completing the b0 square last yields the exact inequality
//   r^T W r >= q_ep(X) + d_b (b0 + r_bx X + r_b1)^2,
// without any orthogonality assumption on QR, unsafe casts, or double charging.
static void pm_ep_parent(int n, int q){
  pm_frame_t *fr = &pm_fr_[n];
  pm_ep_p_t *ep = &fr->ep_p[q];
  if(ep->built) return;
  ep->built = 1; ep->ok = 0;
  int u = t - n;
  if(mode != MODE_B1 || !ep_on || u < 2 || u > 4 || q < 0 || q >= tp_nm) return;
  if(!fr->rows_ok || !fr->parent_ok){ pm_unset_cnt++; return; }
  int m = tp_mem_[q];
  ep->u = u; ep->m = m;
  if(m < 0 || m >= ck_nb || !a6_mem_[m].ok) return;
  // Exact checked href0 = 2 sum_{j=0}^{n-1} (-1)^j A_j + 2 (-1)^n x0
  __int128 href0 = 0, term; int ovf = 0;
  for(int j=0; j<n; j++){
    ovf |= __builtin_mul_overflow((__int128)2, fr->A_par[j], &term);
    if(j & 1) ovf |= __builtin_sub_overflow(href0, term, &href0);
    else      ovf |= __builtin_add_overflow(href0, term, &href0);
  }
  ovf |= __builtin_mul_overflow((__int128)2, fr->tail_x0, &term);
  if(n & 1) ovf |= __builtin_sub_overflow(href0, term, &href0);
  else      ovf |= __builtin_add_overflow(href0, term, &href0);
  if(ovf){ pm_ovf_cnt++; return; }
  ep->href0 = href0;

  int dim = u + 2;
  piv_t H[6][6];
  for(int i=0; i<dim; i++) for(int j=0; j<dim; j++) H[i][j] = piv_pt(0.0);
  int used_rows = 0;
  for(int k=n+1; k<=fr->tail_R.kok && k<64; k++){
    double wlo = a6_mem_[m].w_lo[k];
    if(!(wlo > 0.0)) continue;
    piv_t bb, gx, G[TPU], col[6];
    if(!pm_row_piv(&fr->tail_R, n, k, fr->tail_x0, 0, 1, &bb, &gx, G)) return;
    for(int i=0; i<u-1; i++){
      double sgn = ((u - 1 - i) & 1) ? 2.0 : -2.0;
      col[i] = piv_add(G[i], piv_mul(piv_pt(sgn), G[u - 1]));
      if(!piv_ok(col[i])){ pm_guard_cnt++; return; }
    }
    col[u - 1] = G[u - 1];                                  // b0 column (eliminated last!)
    col[u] = gx;                                            // X column
    col[u + 1] = bb;                                        // constant column
    piv_t W = piv_pt(wlo);
    for(int i=0; i<dim; i++){
      piv_t wci = piv_mul(W, col[i]);
      H[i][i] = piv_add(H[i][i], piv_mul(W, piv_sqr(col[i])));
      for(int j=i+1; j<dim; j++) H[i][j] = piv_add(H[i][j], piv_mul(wci, col[j]));
    }
    used_rows++;
  }
  if(used_rows < u){ pm_rank_fail_cnt++; return; }
  for(int i=0; i<dim; i++) for(int j=i; j<dim; j++){ if(!piv_ok(H[i][j])){ pm_guard_cnt++; return; } H[j][i] = H[i][j]; }
  // Eliminate y_0 .. y_{u-2} first, then complete b0 (index u-1) last
  for(int i=0; i<u; i++){
    if(!piv_ok(H[i][i]) || !(H[i][i].lo > 0.0)){ pm_rank_fail_cnt++; return; }
    piv_t di = H[i][i];
    piv_t row_R[6];
    for(int j=i+1; j<dim; j++){
      row_R[j] = piv_div_pos(H[i][j], di);
      if(!piv_ok(row_R[j])){ pm_rank_fail_cnt++; return; }
    }
    if(i == u - 1){
      ep->d_b = di;
      ep->r_bx = row_R[u];
      ep->r_b1 = row_R[u + 1];
    }
    for(int j=i+1; j<dim; j++){
      H[j][j] = piv_sub(H[j][j], piv_div_pos(piv_sqr(H[i][j]), di));
      if(!piv_ok(H[j][j])){ pm_rank_fail_cnt++; return; }
      for(int k=j+1; k<dim; k++){
        H[j][k] = piv_sub(H[j][k], piv_mul(H[i][j], row_R[k]));
        if(!piv_ok(H[j][k])){ pm_rank_fail_cnt++; return; }
        H[k][j] = H[j][k];
      }
    }
  }
  ep->q2 = H[u][u]; ep->q1 = H[u][u + 1]; ep->q0 = H[u + 1][u + 1];
  if(!piv_ok(ep->q2) || !piv_ok(ep->q1) || !piv_ok(ep->q0)){ pm_guard_cnt++; return; }
  ep->ok = 1;
}

// Certified B1 endpoint-first check for candidate E at depth n. Returns 1 ONLY if PROVEN dead.
static int pm_ep_check(int n, long long E){
  if(!pm_inited_ || !pm_F0_ok_ || mode != MODE_B1 || !ep_on || tp_nm < 1) return 0;
  int u = t - n;
  if(u < 2 || u > 4 || n < 2 || n >= PM_MAXN) return 0;
  pm_frame_t *fr = &pm_fr_[n];
  pm_child_t *ch = &fr->ch;
  if(!fr->rows_ok || !ch->valid || ch->E != E || !ch->mom_ok){ pm_unset_cnt++; return 0; }
  __int128 X;
  if(__builtin_sub_overflow(ch->A_n, fr->tail_x0, &X) || X > ((__int128)1 << 52) || X < -((__int128)1 << 52)){ pm_guard_cnt++; return 0; }
  double xd = (double)(long long)X;
  piv_t x = piv_pt(xd), x2 = piv_sqr(x);
  // Exact box 1 <= m <= L * 4^t for m = E_t = href + (-1)^t b0
  __int128 m_max;
  if(__builtin_mul_overflow((__int128)L, ipow4_[t], &m_max)){ pm_ovf_cnt++; pm_guard_cnt++; return 0; }
  int act_q[4], nact = 0;
  double q_lo_a[4], Um_a[4];
  piv_t sb_a[4];
  long long blo = -(1LL << 52), bhi = (1LL << 52);
  __int128 href = 0; int have_href = 0;
  if(ck_nvar < 2){ pm_unset_cnt++; return 0; }
  pm_ensure_tp_bank(fr, 1);
  for(int q=0; q<tp_nm; q++){
    pm_ep_parent(n, q);
    pm_ep_p_t *ep = &fr->ep_p[q];
    if(!ep->ok) continue;
    if(!have_href){
      __int128 d2;
      if(__builtin_mul_overflow((__int128)2, (__int128)(E - fr->tail_E0), &d2) ||
         __builtin_add_overflow(ep->href0, d2, &href)){ pm_ovf_cnt++; return 0; }
      __int128 bx_lo = (t & 1) ? (href - m_max) : ((__int128)1 - href);
      __int128 bx_hi = (t & 1) ? (href - (__int128)1) : (m_max - href);
      if(bx_lo < -((__int128)1 << 52) || bx_hi > ((__int128)1 << 52)){ pm_guard_cnt++; return 0; }
      if((long long)bx_lo > blo) blo = (long long)bx_lo;
      if((long long)bx_hi < bhi) bhi = (long long)bx_hi;
      have_href = 1;
    }
    int m = ep->m;
    if(!ch->loss_ok[1][m]){ pm_unset_cnt++; continue; }
    double U_m = pm_up(a6_mem_[m].c_hi_d[1][0] - ch->loss[1][m]);
    if(!isfinite(U_m)){ pm_guard_cnt++; continue; }
    double S0 = pm_up(U_m - pm_req0_lo_[0][1]);              // fresh unpenalized slack against R(0)
    if(S0 < 0.0){ pm_ep_dead_cnt++; return 1; }
    piv_t qiv = piv_add(piv_add(piv_mul(ep->q2, x2), piv_mul(piv_mul(piv_pt(2.0), ep->q1), x)), ep->q0);
    piv_t sb = piv_add(piv_mul(ep->r_bx, x), ep->r_b1);
    if(!piv_ok(qiv) || !piv_ok(sb)){ pm_guard_cnt++; continue; }
    double qlo = (qiv.lo > 0.0) ? qiv.lo : 0.0;
    double Tb = pm_up(S0 - qlo);
    if(Tb < 0.0){ pm_ep_dead_cnt++; return 1; }
    double rad = pm_up(sqrt(pm_up(Tb / ep->d_b.lo)));
    if(!isfinite(rad)){ pm_guard_cnt++; continue; }
    long long lq = 0, hq = -1;
    int rbox = pm_int_box(pm_dn(-sb.hi - rad), pm_up(-sb.lo + rad), blo, bhi, &lq, &hq);
    if(rbox < 0){ pm_guard_cnt++; continue; }
    if(rbox == 0){ pm_ep_dead_cnt++; return 1; }
    if(lq > blo) blo = lq;
    if(hq < bhi) bhi = hq;
    act_q[nact] = q; q_lo_a[nact] = qlo; Um_a[nact] = U_m; sb_a[nact] = sb; nact++;
  }
  if(nact == 0) return 0;
  if(blo > bhi){ pm_ep_dead_cnt++; return 1; }
  if(bhi - blo > 512){ pm_guard_cnt++; return 0; }          // wide window: skip extra test safely
  pm_ep_width_cnt += (bhi - blo + 1);
  __int128 L2 = (__int128)L * (__int128)L;
  for(long long b0 = blo; b0 <= bhi; b0++){
    __int128 m128;
    int ovf = (t & 1) ? __builtin_sub_overflow(href, (__int128)b0, &m128)
                      : __builtin_add_overflow(href, (__int128)b0, &m128);
    if(ovf){ pm_ovf_cnt++; pm_guard_cnt++; return 0; }
    if(m128 < 1) continue;
    int p = (m128 & 1) ? 1 : 2;                             // B1 parity theorem: P(-1) = Q(0) (mod 2), P(-1) != 0
    __int128 lhs_m, rhs_m;
    if(!__builtin_mul_overflow(m128, (__int128)pm_f0_num_, &lhs_m) &&
       !__builtin_mul_overflow((__int128)p, L2, &rhs_m) && lhs_m <= rhs_m) continue;
    piv_t miv = piv_i128(m128);
    if(!piv_ok(miv) || !(miv.hi > 0.0)){ pm_guard_cnt++; return 0; }
    double e_lo = pm_dn((double)p / miv.hi);
    if(!(e_lo > 0.0) || !isfinite(e_lo)){ pm_guard_cnt++; return 0; }
    double Rm = 0.0;
    int rr = pm_req_lo(0, 1, e_lo, &Rm);
    if(rr == 2) continue;                                   // F_hi <= p / m: this b0 is impossible
    if(rr != 1){ pm_guard_cnt++; return 0; }                // undecided: keep node
    int dead_b0 = 0;
    for(int j=0; j<nact; j++){
      int q = act_q[j];
      const pm_ep_p_t *ep = &fr->ep_p[q];
      double Sm = pm_up(Um_a[j] - Rm);                      // fresh slack with R(p/m), no double charging
      if(Sm < 0.0){ dead_b0 = 1; break; }
      piv_t diff = piv_add(piv_pt((double)b0), sb_a[j]);
      double da = piv_abs_lo(diff);
      double sq = (da > 0.0) ? pm_dn(ep->d_b.lo * pm_dn(da * da)) : 0.0;
      double cost = pm_dn(q_lo_a[j] + sq);
      if(cost > Sm){ dead_b0 = 1; break; }
    }
    if(!dead_b0) return 0;                                  // this integer b0 survives
  }
  pm_ep_dead_cnt++;
  return 1;
}

// ========================================================================================================
// Section 5: Certified B1 consumers (endpoint-dual, Phi_3 forcing, cube-pair) and certified moment replay
// ========================================================================================================

// Exact long-double interval constant K_const + AMGM_terms for B1 (M = N = 2t, bank member 0),
// with f in {0, 1} (f = 1 iff Q(1) = 0), charge a = (1+lam)/2 at -1, b/2 at each cube root (b = f + mu/2).
static int pm_b1_const_iv(int f, double lam, double mu, iv_t *out){
  if(!a6_F0_ok_ || ck_nb < 1 || ck_M_[0] != 2*t || !a6_mem_[0].ok) return 0;
  const a6_mem_t *mm = &a6_mem_[0];
  int N = 2*t, d = N + 3, Np = N - 2*f;
  if(Np < 1) return 0;
  long double l = (long double)lam, u = (long double)mu;
  long double a = 0.5L * (1.0L + l), b = (long double)f + 0.5L * u;
  long double J = (long double)Np + l + (f ? u : 0.0L);
  long double T = (long double)Np + a + b;
  long double S = a*a + 0.5L*b*b;
  // K_const = kap0 * T^2 - (Np + S) * v0 - (b^2 / 4) * ln(3)
  iv_t K = iv_sub(iv_mul(mm->kap0_iv, iv_pt(T*T)), iv_mul(iv_pt((long double)Np + S), mm->v0_iv));
  if(b > 0.0L) K = iv_sub(K, iv_mul(iv_pt(0.25L * b * b), a6_ln3_));
  // AM-GM: (d + Np) log L + J log(F / J) + lam log(L lam) + cube term
  iv_t amgm = iv_mul(iv_pt((long double)(d + Np)), a6_logL_);
  amgm = iv_add(amgm, iv_mul(iv_pt(J), iv_log(iv_div_pos(a6_F0_, iv_pt(J)))));
  if(l > 0.0L) amgm = iv_add(amgm, iv_mul(iv_pt(l), iv_add(a6_logL_, iv_log_pt(l))));
  if(u > 0.0L){
    if(f == 0){
      amgm = iv_add(amgm, iv_mul(iv_pt(u), a6_logL_));      // full mu * log L (bookends_A7)
    } else {
      // mu * log(L * mu * sqrt(3) / 2) = mu * (log L + log mu + 0.5 log 3 - log 2)
      iv_t lg = iv_sub(iv_add(iv_add(a6_logL_, iv_log_pt(u)), iv_mul(iv_pt(0.5L), a6_ln3_)), a6_ln2_);
      amgm = iv_add(amgm, iv_mul(iv_pt(u), lg));
    }
  }
  iv_t tot = iv_add(K, amgm);
  if(!iv_ok(tot)) return 0;
  *out = tot;
  return 1;
}

// Direct long-double interval evaluation of K_f + AMGM_terms at depth n (recomputed on ambiguity or for forcing).
// Returns 1 ONLY if the upper endpoint is strictly negative (< 0).
static int pm_b1_direct_ld(int n, int f, double lam, double mu){
  if(!pm_inited_ || n < 1 || n >= PM_MAXN || ck_nb < 1 || ck_M_[0] != 2*t || !a6_mem_[0].ok) return 0;
  pm_frame_t *fr = &pm_fr_[n];
  pm_child_t *ch = &fr->ch;
  if(!fr->parent_ok || !ch->valid || !ch->mom_ok){ pm_unset_cnt++; return 0; }
  iv_t cst;
  if(!pm_b1_const_iv(f, lam, mu, &cst)) return 0;
  const a6_mem_t *mm = &a6_mem_[0];
  long double a = 0.5L * (1.0L + (long double)lam);
  long double B = 0.5L * (long double)mu - (long double)f;
  iv_t loss = iv_pt(0.0L);
  for(int j=1; j<=n; j++){
    if(mm->w_iv[j].hi == 0.0L) continue;
    if(ipowL_[j] <= 0) return 0;
    __int128 Sj = (j < n) ? fr->S_par[j] : ch->S_n;
    iv_t cj = iv_div_pos(iv_i128(Sj), a6_ipL_[j]);
    iv_t mj = (j & 1) ? iv_neg(cj) : cj;
    long double qj = a + B * (long double)cp_cos[j % 6];
    iv_t sq = iv_sqr(iv_add(mj, iv_pt(qj)));
    loss = iv_add(loss, iv_mul(mm->w_iv[j], sq));
  }
  if(!iv_ok(loss)) return 0;
  long double lo_loss = (loss.lo > 0.0L) ? loss.lo : 0.0L;
  long double val_hi = a6_up(cst.hi - lo_loss);
  return (val_hi < 0.0L);
}

// Slice setup for certified B1 endpoint-dual and cube-pair tables (once per E_1 slice).
static void pm_b1_slice_prepare(void){
  pm_b1_ed_ok_ = 0; pm_b1_cp_ok_ = 0;
  if(mode != MODE_B1 || trace_k != 2 || !ed_ready) return;
  int want_cp = (cp_mode && t >= 13 && t <= 17 && L >= 4 && L <= 7);
  if(!pm_inited_ || !pm_F0_ok_ || ck_nb < 1 || ck_M_[0] != 2*t || !a6_mem_[0].ok){
    pm_b1_ed_prep_fail_cnt++;
    if(want_cp) pm_b1_cp_prep_fail_cnt++;
    return;
  }
  const a6_mem_t *mm = &a6_mem_[0];
  int ok_ed = 1;
  for(size_t i=0; i<ED_COUNT && ok_ed; i++){
    iv_t cst;
    if(!pm_b1_const_iv(0, ed_lam[i], 0.0, &cst)){ ok_ed = 0; break; }
    pm_ed_const_[i] = piv_from_iv(cst);
    if(!piv_ok(pm_ed_const_[i])){ ok_ed = 0; break; }
    long double a = 0.5L * (1.0L + (long double)ed_lam[i]);
    iv_t a2 = iv_pt(a * a), qacc = iv_pt(0.0L);
    for(int n=1; n<t && n<PM_MAXN; n++){
      qacc = iv_add(qacc, iv_mul(mm->w_iv[n], a2));
      pm_ed_qgrid_[i][n] = piv_from_iv(qacc);
      if(!piv_ok(pm_ed_qgrid_[i][n])){ ok_ed = 0; break; }
    }
  }
  pm_b1_ed_ok_ = ok_ed;
  if(!ok_ed) pm_b1_ed_prep_fail_cnt++;
  if(want_cp){
    int ok_cp = 1;
    for(int f=0; f<2 && ok_cp; f++){
      for(int i=0; i<4 && ok_cp; i++){
        double lam = (double)cp_grid[f][i][0], mu = (double)cp_grid[f][i][1];
        iv_t cst;
        if(!pm_b1_const_iv(f, lam, mu, &cst)){ ok_cp = 0; break; }
        pm_cp_const_[f][i] = piv_from_iv(cst);
        if(!piv_ok(pm_cp_const_[f][i])){ ok_cp = 0; break; }
        long double a = 0.5L * (1.0L + (long double)lam);
        long double B = 0.5L * (long double)mu - (long double)f;
        iv_t qacc = iv_pt(0.0L);
        for(int n=1; n<t && n<PM_MAXN; n++){
          long double qn = a + B * (long double)cp_cos[n % 6];
          qacc = iv_add(qacc, iv_mul(mm->w_iv[n], iv_pt(qn * qn)));
          pm_cp_qgrid_[f][i][n] = piv_from_iv(qacc);
          if(!piv_ok(pm_cp_qgrid_[f][i][n])){ ok_cp = 0; break; }
        }
      }
    }
    pm_b1_cp_ok_ = ok_cp;
    if(!ok_cp) pm_b1_cp_prep_fail_cnt++;
  }
}

// Section 5: Certified B1 Phi_3 forcing at n == 1 (retains FULL mu * log L).
static int pm_force_check(void){
  if(!pm_inited_ || !pm_F0_ok_ || mode != MODE_B1 || trace_k != 2 || !ed_ready ||
     ck_nb < 1 || ck_M_[0] != 2*t || !a6_mem_[0].ok) return 0;
  pm_force_calls_cnt++;
  static const double mus[] = {0.25, 0.5, 1.0, 2.0, 4.0, 6.0, 8.0};
  for(size_t li=0; li<=ED_COUNT; li++){
    double lam = (li == 0) ? 0.0 : ed_lam[li - 1];
    for(size_t mi=0; mi<sizeof(mus)/sizeof(mus[0]); mi++){
      if(pm_b1_direct_ld(1, 0, lam, mus[mi])){
        pm_force_hit_cnt++;
        return 1;
      }
    }
  }
  return 0;
}

// Section 5: Certified B1 endpoint-dual check at depth n (ed_mode == 1 count-only, 2 prunes).
static int pm_ed_check(int n){
  if(!ed_ready || !pm_b1_ed_ok_ || n < 1 || n >= t || n >= PM_MAXN) return 0;
  pm_frame_t *fr = &pm_fr_[n];
  pm_child_t *ch = &fr->ch;
  if(!ch->valid){ pm_unset_cnt++; return 0; }
  pm_ensure_b1_sums(fr);
  if(!ch->b1_sums_ok){ pm_unset_cnt++; return 0; }
  pm_ed_calls_cnt++;
  for(size_t i=0; i<ED_COUNT; i++){
    double two_a = 1.0 + ed_lam[i];
    piv_t loss = piv_add(piv_add(ch->s_mm, piv_mul(piv_pt(two_a), ch->s_m)), pm_ed_qgrid_[i][n]);
    if(!piv_ok(loss)){ pm_guard_cnt++; continue; }
    double l_lo = (loss.lo > 0.0) ? loss.lo : 0.0;
    double v_hi = pm_up(pm_ed_const_[i].hi - l_lo);
    if(v_hi < 0.0){
      ed_hits[n]++; pm_ed_dead_cnt++;
      return (ed_mode == 2);
    }
    double v_lo = pm_dn(pm_ed_const_[i].lo - loss.hi);
    if(v_lo < 0.0){                                         // ambiguous: recompute directly in long double
      pm_ed_ld_cnt++;
      if(pm_b1_direct_ld(n, 0, ed_lam[i], 0.0)){
        ed_hits[n]++; pm_ed_dead_cnt++;
        return (ed_mode == 2);
      }
    }
  }
  return 0;
}

// Replay trace output for certified B1 cube-pair (matches analysis/cube-pair/replay_c.py).
static void __attribute__((noinline,cold)) pm_cp_trace(int n, int mask_in, int mask_out,
                                                       const double v_hi[2][4]){
  const pm_frame_t *fr = &pm_fr_[n];
  const pm_child_t *ch = &fr->ch;
  int use_pm_a = (fr->parent_ok && ch->valid && ch->mom_ok);
  fprintf(cp_trace_f, "CP %d %d %d %d %d %d %a E", cp_mode, t, L, n, mask_in, mask_out, cur_F0);
  for(int i=0; i<=n; i++) fprintf(cp_trace_f, " %lld", E_[i]);
  fprintf(cp_trace_f, " A");
  for(int i=0; i<=n; i++) cp_trace_i128(use_pm_a ? ((i < n) ? fr->A_par[i] : ch->A_n) : AZ_[i]);
  fprintf(cp_trace_f, " V");
  for(int f=0; f<2; f++) for(int i=0; i<4; i++) fprintf(cp_trace_f, " %a", v_hi[f][i]);
  fprintf(cp_trace_f, "\n");
}

// Section 5: Certified B1 cube-pair step at depth n (bit-level confirmation on both f=0,1 grids;
// propagates only certified removals, keeps count-only mode nonrejecting).
static int pm_cp_step(int n){
  if(n < 1 || n >= t || n >= PM_MAXN) return 0;
  pm_frame_t *fr = &pm_fr_[n];
  pm_child_t *ch = &fr->ch;
  if(!cp_mode || !pm_b1_cp_ok_ || !ch->valid){
    if(cp_mode && pm_b1_cp_ok_ && !ch->valid) pm_unset_cnt++;
    cp_mask[n] = cp_mask[n - 1];
    if(ch->valid) ch->cp_mask = cp_mask[n];
    return 0;
  }
  pm_ensure_b1_sums(fr);
  if(!ch->b1_sums_ok){
    pm_unset_cnt++;
    cp_mask[n] = ch->cp_mask;
    return 0;
  }
  pm_cp_calls_cnt++;
  int prev = ch->cp_mask;
  int mask = prev;
  int do_trace = __builtin_expect(cp_trace_f != NULL, 0);
  double v_hi[2][4];
  if(do_trace){
    for(int f=0; f<2; f++) for(int i=0; i<4; i++) v_hi[f][i] = (double)NAN;
  }
  for(int f=0; f<2; f++){
    if(!(mask & (1 << f))) continue;
    for(int i=0; i<4; i++){
      double lam = (double)cp_grid[f][i][0], mu = (double)cp_grid[f][i][1];
      double two_a = 1.0 + lam, two_B = mu - 2.0 * (double)f;
      piv_t loss = piv_add(ch->s_mm, piv_mul(piv_pt(two_a), ch->s_m));
      if(two_B != 0.0) loss = piv_add(loss, piv_mul(piv_pt(two_B), ch->s_mh));
      loss = piv_add(loss, pm_cp_qgrid_[f][i][n]);
      if(!piv_ok(loss)){ pm_guard_cnt++; continue; }
      double l_lo = (loss.lo > 0.0) ? loss.lo : 0.0;
      double vh = pm_up(pm_cp_const_[f][i].hi - l_lo);
      if(do_trace) v_hi[f][i] = vh;
      int dead_f = (vh < 0.0);
      if(!dead_f && pm_dn(pm_cp_const_[f][i].lo - loss.hi) < 0.0){
        pm_cp_ld_cnt++;
        dead_f = pm_b1_direct_ld(n, f, lam, mu);
      }
      if(dead_f){
        mask &= ~(1 << f);
        if(f == 0) pm_cp_bit0_dead_cnt++; else pm_cp_bit1_dead_cnt++;
        break;
      }
    }
  }
  ch->cp_mask = mask;
  cp_mask[n] = mask;
  if(do_trace) pm_cp_trace(n, prev, mask, (const double (*)[4])v_hi);
  if(mask == 0 && prev != 0){ cp_hits[n]++; pm_cp_dead_cnt++; }
  return (!mask && cp_mode == 2);
}

// ---- Section 5: Certified Moment Search Replay (pm_am) ----
// Lower bound on exp(y_lo): take finite positive trial b and accept only if piv_log_pt(b).hi <= y_lo.
static double pm_exp_lo(double y_lo){
  if(!isfinite(y_lo)) return 0.0;
  if(y_lo < -700.0) return 0.0;
  if(y_lo >  700.0) y_lo = 700.0;
  double b = exp(y_lo);
  if(!(b > 0.0) || !(b <= DBL_MAX)) return 0.0;
  for(int it=0; it<8; it++){
    piv_t lg = piv_log_pt(b);
    if(piv_ok(lg) && lg.hi <= y_lo) return b;
    b = pm_dn(b * (1.0 - 0x1p-48));
    if(!(b > 0.0)) return 0.0;
  }
  return 0.0;
}

typedef struct {
  int n, max_m, ia, dl, budget;
  piv_t M, logA, g0, g1;
  double w_m1, w_p1;
  double q0_fl, q4_fl;
  piv_t c_iv[PM_MAXN];
  __int128 D_ser[PM_MAXN + 2];
  int m_ready[PM_MAXN];
  double nu_lo[PM_MAXN], nu_hi[PM_MAXN];
  piv_t g[PM_MAXN + 2];
  piv_t nu[PM_MAXN];
  double hint[PM_MAXN][PM_MAXN];
  int has_hint[PM_MAXN];
} pm_am_ctx_t;

static int pm_am_m_bounds(pm_am_ctx_t *ctx, int m){
  if(ctx->m_ready[m]) return (ctx->nu_lo[m] <= ctx->nu_hi[m]);
  ctx->m_ready[m] = 1;
  double lo = -ctx->M.hi, hi = ctx->M.hi;
  int K = ctx->n / m;
  int si_start = (K == 1) ? 3 : ((K == 2) ? 1 : 0);
  // 1. Fourier minorant over dyadic s grid
  for(int si=si_start; si<ASTRA_NS; si++){
    double s = astra_s_vals[si];
    piv_t se = piv_pt(0.0), so = piv_pt(0.0);
    int ok = piv_ok(pm_am_base_[si][K]);
    for(int r=1; r<=K && ok; r++){
      piv_t term = piv_mul(pm_am_coeff_[si][r], ctx->c_iv[r * m]);
      if(!piv_ok(term)){ ok = 0; break; }
      if(r & 1) so = piv_add(so, term); else se = piv_add(se, term);
    }
    if(!ok) continue;
    piv_t hp = piv_add(pm_am_base_[si][K], piv_add(se, so));
    piv_t hm = piv_add(pm_am_base_[si][K], piv_sub(se, so));
    double sM_hi = pm_up(s * ctx->M.hi);
    if(piv_ok(hp)){
      double b = pm_exp_lo(pm_dn(ctx->logA.lo + hp.lo));
      double lb = pm_dn(b - sM_hi);
      if(lb > lo) lo = lb;
    }
    if(piv_ok(hm)){
      double b = pm_exp_lo(pm_dn(ctx->logA.lo + hm.lo));
      double lb = pm_dn(b - sM_hi);
      if(-lb < hi) hi = -lb;
    }
  }
  // 2. Endpoint bound at m == 1, s == 1 (using strictly proved integer floors >= 1)
  if(m == 1){
    piv_t lq0 = piv_log_pt(ctx->q0_fl), lq4 = piv_log_pt(ctx->q4_fl);
    if(piv_ok(lq0)){
      piv_t hp = piv_sub(piv_div_pos(piv_sub(lq0, pm_logL_), piv_pt((double)t)), pm_ln2_);
      if(piv_ok(hp)){
        double lb = pm_dn(pm_exp_lo(pm_dn(ctx->logA.lo + hp.lo)) - ctx->M.hi);
        if(lb > lo) lo = lb;
      }
    }
    if(piv_ok(lq4)){
      piv_t hm = piv_sub(piv_div_pos(piv_sub(lq4, pm_logL_), piv_pt((double)t)), pm_ln2_);
      if(piv_ok(hm)){
        double lb = pm_dn(pm_exp_lo(pm_dn(ctx->logA.lo + hm.lo)) - ctx->M.hi);
        if(-lb < hi) hi = -lb;
      }
    }
  }
  // 3. Chord bound at trial s > 1 (float optimizer hint)
  {
    double A_lo_est = pm_exp_lo(ctx->logA.lo);
    if(A_lo_est > 0.0 && ctx->M.hi > A_lo_est){
      double eps = (ctx->M.hi - A_lo_est) / ctx->M.hi;
      if(eps > 1e-12 && eps < 0.05){
        double u = 0.5 * (ctx->c_iv[m].lo + ctx->c_iv[m].hi) / (double)(2 * t);
        if(u < -1.0) u = -1.0; else if(u > 1.0) u = 1.0;
        double s_opt = 1.0 + sqrt(fmax(1e-12, (1.0 - eps) * (1.0 - u*u) / (2.0 * eps)));
        if(s_opt > 1.01 && s_opt < 1e9 && isfinite(s_opt)){
          piv_t l_sp1 = piv_log_pt(pm_dn(s_opt + 1.0)), l_sm1 = piv_log_pt(pm_dn(s_opt - 1.0));
          piv_t v_iv = piv_div_pos(ctx->c_iv[m], piv_pt((double)(2 * t)));
          if(piv_ok(l_sp1) && piv_ok(l_sm1) && piv_ok(v_iv)){
            if(v_iv.lo < -1.0) v_iv.lo = -1.0;
            if(v_iv.hi >  1.0) v_iv.hi =  1.0;
            double sM_hi = pm_up(s_opt * ctx->M.hi);
            for(int sig=1; sig>=-1; sig-=2){
              piv_t vs = (sig > 0) ? v_iv : piv_neg(v_iv);
              piv_t op = piv_add(piv_pt(1.0), vs), om = piv_sub(piv_pt(1.0), vs);
              if(op.lo < 0.0) op.lo = 0.0;
              if(om.lo < 0.0) om.lo = 0.0;
              piv_t h = piv_mul(piv_pt(0.5), piv_add(piv_mul(op, l_sp1), piv_mul(om, l_sm1)));
              if(piv_ok(h)){
                double lb = pm_dn(pm_exp_lo(pm_dn(ctx->logA.lo + h.lo)) - sM_hi);
                if(sig > 0){ if(lb > lo) lo = lb; }
                else       { if(-lb < hi) hi = -lb; }
              }
            }
          }
        }
      }
    }
  }
  ctx->nu_lo[m] = lo;
  ctx->nu_hi[m] = hi;
  return (lo <= hi);
}

static int pm_am_dfs(pm_am_ctx_t *ctx, int m){
  if(m > ctx->max_m) return 1;                              // a full path survived!
  if(ctx->budget <= 0){ pm_budget_cnt++; return 1; }
  ctx->budget--;
  pm_am_visit_cnt++;
  if(!pm_am_m_bounds(ctx, m)) return 0;
  double lo = ctx->nu_lo[m], hi = ctx->nu_hi[m];
  // Reduced-measure PSD Gram block window (section 3 applied to M, nu_1..nu_{m-1})
  double p[PM_MAXN];
  if(m == 1){ p[0] = 1.0; }
  else if(ctx->has_hint[m - 1]){
    for(int i=0; i<m-1; i++) p[i] = ctx->hint[m - 1][i];
    p[m - 1] = 1.0;
  } else {
    for(int i=0; i<m-1; i++) p[i] = 0.0;
    p[m - 1] = 1.0;
  }
  double Bhi = 0.0; piv_t C0;
  int have_psd = pm_tz_pair_eval(m, p, ctx->nu, &Bhi, &C0);
  if(have_psd){
    if(Bhi < 0.0) return 0;
    double plo = pm_dn(-Bhi - C0.hi), phi = pm_up(Bhi - C0.lo);
    if(plo > lo) lo = plo;
    if(phi < hi) hi = phi;
    if(lo > hi) return 0;
  }
  // Map nu_m -> g_{m+1} = nu_m + w_off + [m==1]/L
  piv_t w_off = piv_add(piv_pt((m & 1) ? -ctx->w_m1 : ctx->w_m1), piv_pt(ctx->w_p1));
  piv_t shift = (m == 1) ? piv_div_pos(piv_pt(1.0), piv_pt((double)L)) : piv_pt(0.0);
  piv_t g_allow = piv_add(piv_add(piv_mk(lo, hi), w_off), shift);
  if(!piv_ok(g_allow)){ pm_guard_cnt++; return 1; }
  // b = sum_{i=0}^m g_i * D_ser[m + 2 - i]
  piv_t b = piv_pt(0.0);
  for(int i=0; i<=m; i++){
    b = piv_add(b, piv_mul(ctx->g[i], piv_i128(ctx->D_ser[m + 2 - i])));
    if(!piv_ok(b)){ pm_guard_cnt++; return 1; }
  }
  piv_t c_iv = piv_sub(b, piv_mul(piv_pt((double)L), g_allow));
  // M2: [-2^50, 2^50] is a representability guard, not a mathematical bound on c;
  // keep unless c_iv lies ENTIRELY inside [-2^50, 2^50] (never clip or reject outside).
  const double c_lim = (double)(1LL << 50);
  if(!piv_ok(c_iv) || !(c_iv.lo >= -c_lim) || !(c_iv.hi <= c_lim)){ pm_guard_cnt++; return 1; }
  long long c_lo = 0, c_hi = -1;
  int rbox = pm_int_box(c_iv.lo, c_iv.hi, -(1LL << 50), (1LL << 50), &c_lo, &c_hi);
  if(rbox < 0){ pm_guard_cnt++; return 1; }                 // unbounded/guard -> keep
  if(rbox == 0) return 0;                                   // no integer c fits -> dead
  long long c_mid = c_lo + (c_hi - c_lo) / 2;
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
    piv_t gm1 = piv_div_pos(piv_sub(b, piv_pt((double)c)), piv_pt((double)L));
    if(!piv_ok(gm1)){ pm_guard_cnt++; return 1; }
    // Intersect with allowed g_{m+1} interval
    double gl = (gm1.lo > g_allow.lo) ? gm1.lo : g_allow.lo;
    double gh = (gm1.hi < g_allow.hi) ? gm1.hi : g_allow.hi;
    if(gl > gh) continue;
    piv_t g_use = piv_mk(gl, gh);
    piv_t nu_m = piv_sub(piv_sub(g_use, shift), w_off);
    if(!piv_ok(nu_m)){ pm_guard_cnt++; return 1; }
    if(nu_m.lo < lo) nu_m.lo = lo;
    if(nu_m.hi > hi) nu_m.hi = hi;
    if(nu_m.lo > nu_m.hi) continue;
    ctx->g[m + 1] = g_use;
    ctx->nu[m] = nu_m;
    // Update trial predictor hint for level m + 1
    ctx->has_hint[m] = 0;
    if(have_psd && Bhi > 0.0){
      piv_t C = piv_add(C0, nu_m);
      if(piv_ok(C)){
        double a = piv_abs_lo(C);
        if(a > Bhi) continue;                               // PSD-infeasible child
        double r = (0.5 * (C.lo + C.hi)) / Bhi;
        if(isfinite(r) && fabs(r) < 1.0){
          double *dst = ctx->hint[m];
          dst[0] = 0.0;
          for(int i=0; i<m; i++) dst[i + 1] = p[i];
          int okh = 1;
          for(int i=0; i<m; i++){ dst[i] -= r * p[m - 1 - i]; if(!isfinite(dst[i])) okh = 0; }
          dst[m] = 1.0;
          if(okh) ctx->has_hint[m] = 1;
        }
      }
    }
    if(pm_am_dfs(ctx, m + 1)) return 1;
    if(ctx->budget <= 0) return 1;
  }
  return 0;
}

static int pm_am_replay(int n, int ia, int dl){
  if(!pm_inited_ || !pm_F0_ok_ || n < 2 || n >= PM_MAXN) return 0;
  pm_frame_t *fr = &pm_fr_[n];
  pm_child_t *ch = &fr->ch;
  if(!fr->parent_ok || !ch->valid || ch->E != E_[n] || !ch->mom_ok){ pm_unset_cnt++; return 0; }
  // Ensure best proved logD_hi (energy + Toeplitz) is populated; if that already kills, done!
  if(pm_toep_case_dead(n, ia, dl)) return 1;
  if(!fr->parent_ok || !ch->valid || ch->E != E_[n] || !ch->mom_ok || !ch->has_logD[ia][dl]){ pm_unset_cnt++; return 0; }
  pm_ensure_q(fr);
  double w_m1 = (dl && ch->hq0) ? pm_dn((ia ? 0.5 : 1.0) / ch->q0_hi) : 0.0;
  double w_p1 = (ia && ch->hq4) ? pm_dn((dl ? 0.5 : 1.0) / ch->q4_hi) : 0.0;
  if(!(w_m1 >= 0.0)) w_m1 = 0.0;
  if(!(w_p1 >= 0.0)) w_p1 = 0.0;
  piv_t M = piv_sub(pm_F0_, piv_add(piv_pt(w_m1), piv_pt(w_p1)));
  if(!piv_ok(M)){ pm_guard_cnt++; return 0; }
  if(M.hi <= 0.0) return 1;
  if(!(M.lo > 0.0)){ pm_guard_cnt++; return 0; }
  int N = 2*t, d = N + dl + (ia ? 3 : 2);
  piv_t logN = piv_log_pt((double)N);
  piv_t logA = piv_add(logN, piv_div_pos(piv_sub(piv_neg(piv_mul(piv_pt((double)(d + N)), pm_logL_)),
                                                 piv_pt(ch->logD_hi[ia][dl])), piv_pt((double)N)));
  if(!piv_ok(logA)){ pm_guard_cnt++; return 0; }
  piv_t logMhi = piv_log_pt(M.hi);
  if(piv_ok(logMhi) && logA.lo > logMhi.hi) return 1;       // direct AM-GM death

  pm_am_ctx_t ctx;
  ctx.n = n; ctx.max_m = n - 1; ctx.ia = ia; ctx.dl = dl;
  ctx.budget = (astra_budget > 64) ? astra_budget : 64;
  ctx.M = M; ctx.logA = logA;
  ctx.w_m1 = w_m1; ctx.w_p1 = w_p1;
  // Strictly proved integer floors on |Q(0)| and |Q(4)| (default 1; 2 for B0 parity; F0-coupled if proved)
  ctx.q0_fl = (!ia && !dl) ? 2.0 : 1.0;
  ctx.q4_fl = (!ia && !dl) ? 2.0 : 1.0;
  if(dl){
    double c = (ia ? 0.5 : 1.0);
    double fl = floor(c / pm_F0_.hi) + 1.0;
    if(fl > ctx.q0_fl && fl < 1e12 && pm_dn(c / (fl - 1.0)) >= pm_F0_.hi) ctx.q0_fl = fl;
  }
  if(ia){
    double c = (dl ? 0.5 : 1.0);
    double fl = floor(c / pm_F0_.hi) + 1.0;
    if(fl > ctx.q4_fl && fl < 1e12 && pm_dn(c / (fl - 1.0)) >= pm_F0_.hi) ctx.q4_fl = fl;
  }
  for(int j=1; j<n; j++) ctx.c_iv[j] = fr->c_par[j];
  ctx.c_iv[n] = ch->c_n;
  for(int j=0; j<=n; j++) ctx.m_ready[j] = 0;
  // Exact denominator series coefficients D_ser[j+1] = ia*Ap[j-1] - Ap[j], Ap[j] = A_j + dl*A_{j-1}
  __int128 Ap[PM_MAXN + 1];
  for(int j=0; j<=n; j++){
    __int128 Aj = (j < n) ? fr->A_par[j] : ch->A_n;
    __int128 Aj1 = (j >= 1) ? fr->A_par[j - 1] : 0;
    if(dl && j >= 1){ if(__builtin_add_overflow(Aj, Aj1, &Ap[j])){ pm_ovf_cnt++; return 0; } }
    else Ap[j] = Aj;
  }
  for(int j=0; j<=n; j++){
    __int128 prev = (ia && j >= 1) ? Ap[j - 1] : 0;
    if(__builtin_sub_overflow(prev, Ap[j], &ctx.D_ser[j + 1])){ pm_ovf_cnt++; return 0; }
  }
  ctx.g[0] = piv_neg(piv_div_pos(piv_pt(1.0), piv_pt((double)L)));
  ctx.g[1] = piv_mul(piv_pt(0.5), piv_add(pm_F0_, piv_pt(1.0)));
  if(!piv_ok(ctx.g[0]) || !piv_ok(ctx.g[1])){ pm_guard_cnt++; return 0; }
  ctx.nu[0] = M;
  ctx.has_hint[0] = 0;
  if(!pm_am_dfs(&ctx, 1)){
    pm_am_dead_cnt++;
    return 1;
  }
  return 0;
}

static int pm_am_confirm(int n, int ia, int dl){
  pm_proposed_cnt++;
  if(pm_am_replay(n, ia, dl)){ pm_fast_dead_cnt++; return 1; }
  pm_exact_called_cnt++;
  if(am_confirm(n, ia, dl)){ pm_exact_dead_cnt++; pm_reference_gap_cnt++; return 1; }
  pm_keep_cnt++;
  return 0;
}

static void pm_print_counters(FILE *f){
  fprintf(f,
    " pm_b1_ed_prep_fail=%lld pm_b1_cp_prep_fail=%lld"
    " pm_tail_resets=%lld pm_tail_builds=%lld pm_tail_parts=%lld pm_tail_parts_ok=%lld"
    " pm_parent=%lld pm_child=%lld pm_reset=%lld pm_stale=%lld pm_unset=%lld"
    " pm_ovf=%lld pm_fp_bad=%lld pm_power_missing=%lld"
    " pm_proposed=%lld pm_fast_dead=%lld pm_exact_called=%lld pm_exact_dead=%lld"
    " pm_keep=%lld pm_guard=%lld pm_budget=%lld pm_restored_bits=%lld pm_restored_integers=%lld"
    " pm_reference_gap=%lld"
    " pm_pair_build=%lld pm_pair_build_plain=%lld pm_pair_build_aug=%lld pm_pair_use=%lld"
    " pm_reflect_stop=%lld pm_direct=%lld pm_split=%lld pm_aug=%lld pm_joint=%lld"
    " pm_window_skipped=%lld pm_res_window_skipped=%lld"
    " pm_row_build=%lld pm_dual=%lld pm_factor=%lld pm_rank_fail=%lld"
    " pm_lat_visit=%lld pm_leaf=%lld pm_old_walk=%lld"
    " pm_ep_width=%lld pm_ep_dead=%lld pm_am_visit=%lld pm_am_dead=%lld"
    " pm_ed_calls=%lld pm_ed_dead=%lld pm_ed_ld=%lld"
    " pm_force_calls=%lld pm_force_hit=%lld"
    " pm_cp_calls=%lld pm_cp_bit0_dead=%lld pm_cp_bit1_dead=%lld pm_cp_dead=%lld pm_cp_ld=%lld",
    pm_b1_ed_prep_fail_cnt, pm_b1_cp_prep_fail_cnt,
    pm_tail_resets, pm_tail_builds, pm_tail_parts, pm_tail_parts_ok,
    pm_parent_cnt, pm_child_cnt, pm_reset_cnt, pm_stale_cnt, pm_unset_cnt,
    pm_ovf_cnt, pm_fp_bad_cnt, pm_power_missing_cnt,
    pm_proposed_cnt, pm_fast_dead_cnt, pm_exact_called_cnt, pm_exact_dead_cnt,
    pm_keep_cnt, pm_guard_cnt, pm_budget_cnt, pm_restored_bits_cnt, pm_restored_integers_cnt,
    pm_reference_gap_cnt,
    pm_pair_build_plain_cnt + pm_pair_build_aug_cnt, pm_pair_build_plain_cnt, pm_pair_build_aug_cnt, pm_pair_use_cnt,
    pm_reflect_stop_cnt, pm_direct_cnt, pm_split_cnt, pm_aug_cnt, pm_joint_cnt,
    pm_window_skipped_cnt, pm_res_window_skipped_cnt,
    pm_row_build_cnt, pm_dual_cnt, pm_factor_cnt, pm_rank_fail_cnt,
    pm_lat_visit_cnt, pm_leaf_cnt, pm_old_walk_cnt,
    pm_ep_width_cnt, pm_ep_dead_cnt, pm_am_visit_cnt, pm_am_dead_cnt,
    pm_ed_calls_cnt, pm_ed_dead_cnt, pm_ed_ld_cnt,
    pm_force_calls_cnt, pm_force_hit_cnt,
    pm_cp_calls_cnt, pm_cp_bit0_dead_cnt, pm_cp_bit1_dead_cnt, pm_cp_dead_cnt, pm_cp_ld_cnt);
}

#if defined(__GNUC__) && !defined(__clang__)
#pragma GCC pop_options
#endif

// Per-node preparation: for each tail member and variant, the certified penalty as a function of
// X = A_n - x0:  P(X) >= ( |n0 + n1 X + n2 X^2| - (e0 + e1|X| + e2 X^2) )_+^2 / ((d0 + 2 d1 X + d2 X^2)(1+gam)).
static void tp_node_prepare(int n, __int128 x0, int nv, const int *vars){
  tp_ready_[n]=0;
  ep_ready_[n]=0;
  lat_ready_[n]=0;
  for(int v=0;v<2;v++) lat_cf_[n][v].ok=0;
  for(int q=0;q<4;q++) ep_cf_[n][q].ok=0;
  if(__builtin_expect(a6_tail_on && !pm_on,0)) a6t_reset(n);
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
      if(__builtin_expect(a6_tail_on,0)) a6t_store(n, q, v, x0, nr, rows, lb_a, lg_a);
      // PR #20 §1+§2: capture QR factor for integer-lattice sphere decoding (u <= lat_max_u)
      if(q == 0 && lat_on && u >= 2 && u <= lat_max_u && nq == u){
        lat_coef_t *lc = &lat_cf_[n][v];
        lc->ok = 1; lc->u = u; lc->m = tp_mem_[0]; lc->vv = vv;
        if(__builtin_expect(lat_exact_on,0) && v == 0) a6l_store(n, u, nr, rows, sw, Qd);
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
    int xia = 0, xdl = 0;
    if(__builtin_expect(lat_exact_on || pm_on, 0)) a6_vcase(vv, &xia, &xdl);
    if(__builtin_expect(pm_on,0)){
      // Section 6 speed path: try certified completed-squares elimination & DFS before float lat_dfs.
      if(pm_lat_case_dead(n, v, xia, xdl)){
        pm_proposed_cnt++; pm_fast_dead_cnt++;
        if(mask_io) cm &= ~tp_bit[v];
        continue;
      }
      if(S < 0.0){
        pm_proposed_cnt++; pm_exact_called_cnt++;
        if(!lat_confirm(n, v, xia, xdl)){ pm_keep_cnt++; dead = 0; break; }
        pm_exact_dead_cnt++; pm_reference_gap_cnt++;
        if(mask_io) cm &= ~tp_bit[v];
        continue;
      }
      pm_old_walk_cnt++;
    } else if(S < 0.0){                                      // already dead
      if(__builtin_expect(lat_exact_on,0) && !lat_confirm(n, v, xia, xdl)){ dead = 0; break; }
      if(mask_io) cm &= ~tp_bit[v];
      continue;
    }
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
    if(__builtin_expect(pm_on,0)){
      pm_proposed_cnt++; pm_exact_called_cnt++;
      if(!lat_confirm(n, v, xia, xdl)){ pm_keep_cnt++; dead = 0; break; }
      pm_exact_dead_cnt++; pm_reference_gap_cnt++;
    } else if(__builtin_expect(lat_exact_on,0) && !lat_confirm(n, v, xia, xdl)){ dead = 0; break; }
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

// ---- ENUM_Q_BACKBONE_MARGINS=1: exact re-check of the derivative-chain guards (default off) -----------
// docs/reviews/elbowroom_backbone_proven_margins_design.md (B1-B4, integer routines of PR 956; the
// plus the outward-rounded interval kernel for the LO/HI range ends: Lemmas B and H, running-sum Horner form;
// a14x_exact_fallback counts the times the exact routine still had to run. B0, B5, B6 and Lemma C are not built.
// Limit t <= 17, L <= 120 (exit 2 outside). Research switch, not reviewed for proof use.
// rec() decides three things in double precision: the range of E_n (rounded with 1e-7), the leaf sign
// test (1e-13) and the root finder (bracket signs, 4 - 1e-10, gap 1e-8). With the switch on, each of
// those only PROPOSES an exclusion. The exclusion stands when integers prove it; otherwise the
// candidate is kept. Notation: G_d(x) = sum_j (-1)^j C(t-j,d-j) E_j x^(d-j) (E_0 = L), so that
// G_n' = (t-n+1) G_(n-1); at level n, k = n-1, H = G_n without its constant term and
// G_n = H + (-1)^n E_n.
//   Bracket: grid points a < b in [0,4] (x = A/2^61) with exact, strictly opposite signs of G_k.
//   Lemma:   if G_n has n distinct real roots and G_k(a) > 0 > G_k(b), then max_[a,b] G_n > 0;
//            if G_k(a) < 0 < G_k(b), then min_[a,b] G_n < 0.
//   Enclosure: the extreme value of H on [a,b] lies within R = (t-k) w (|G_k(a)| + w M1) of H(a),
//            on the side the sign gives; w = b - a, M1 = sum_(j<k) (k-j) |coef_j| 4^(k-j-1) >= max |G_k'|.
// So each bracket gives X_lo <= X <= X_hi with either "E_n > X" or "E_n < X" necessary, and the
// integers decide: E_n <= floor(X_lo) (or >= ceil(X_hi)) is excluded, E_n >= floor(X_hi)+1 (or
// <= ceil(X_lo)-1) meets the condition, and an integer in between is undecided at this bracket.
// Other exact certificates: strict Newton (N), strict Maclaurin (M), G_n(4) <= 0 (E), E_n < 1 (Z),
// E_n >= L C(t,n) 4^n (X, the coefficient box; only when that bound is below 2^62),
// Res(G_n, G_n') = 0 by the leaf_disc primes with the Hadamard bound (D, a multiple root), and a
// parent polynomial that is itself certified excluded (P).
// A candidate is GOOD when all k brackets are found, ordered, alternate and each condition is met:
// then G_n has n distinct real roots. Statuses: only a certified BAD excludes a candidate. GOOD, UND
// (undecided) and UNCERT (below an undecided parent, or arithmetic premises not met) all KEEP it, and a
// range that cannot be certified is widened to every integer (proposal-confirm-keep, design B3/B4).
// The tables are bound to their prefix (a14x_level_reset at every node entry, checked in a14x_status).
typedef unsigned long long a14x_u64;
typedef unsigned __int128 a14x_u128;
#define A14X_NL 36                          // limbs; a14x_nl(30) = 33
#define A14X_FB 61                          // grid bits: x = A / 2^61, 0 <= A <= 2^63
#define A14X_SAT (((long long)1) << 62)     // bounds are saturated here; candidates must be below it
enum { A14X_LO=0, A14X_HI, A14X_LEAF, A14X_BRK, A14X_NEAR4, A14X_GAP, A14X_NSITE };
enum { A14X_PROP=0, A14X_CONF, A14X_REFU, A14X_UNDE, A14X_UNC, A14X_NOUT };
enum { A14X_GOOD=1, A14X_BAD=2, A14X_UND=3, A14X_UNCERT=4 };
static const char *const a14x_site_name[A14X_NSITE] = {"lo","hi","leaf","brk","near4","gap"};
static const char *const a14x_out_name[A14X_NOUT] = {"prop","conf","refu","unde","unc"};
typedef struct { char kind; int idx; } a14x_cert;
typedef struct {
  int k, nl, guard, all, complete, rebuilt, pstat, m1st;
  a14x_cert pcert;                          // certificate of the parent status when it is BAD
  __int128 m1;
  const double *roots;                      // double roots of G_k (the frame's array)
  unsigned char st[32], lower[32];          // st: 0 not tried, 1 bracket found, 2 not found
  signed char sg[32];                       // exact sign of G_k at A (+1: maximum of G_n in the bracket)
  a14x_u64 A[32], B[32];
  long long lo[32], hi[32];                 // lower: floor(X_lo), floor(X_hi); upper: ceil(X_lo), ceil(X_hi)
  long long pfx[34];                        // the prefix E_1..E_k this table was built for (a14x_level_reset)
  long double kcG[34], kcH[34];             // kernel coefficients of G_k and of H (G_n without its constant), exact
  int kc_st;                                // 0 not built, 1 built, 2 a coefficient does not enter exactly
  int pfx_ok;
} a14x_level;
static a14x_level a14x_lv[34];
static int a14x_on=0, a14x_log_all=0;
static FILE *a14x_log=NULL;
static long long a14x_cnt[A14X_NSITE][A14X_NOUT];
static long long a14x_restored=0, a14x_newton_n=0, a14x_macl_n=0, a14x_disc_n=0, a14x_end4_n=0, a14x_parent_n=0,
                 a14x_node_prune=0, a14x_brackets=0, a14x_nobracket=0, a14x_unclean=0, a14x_full=0,
                 a14x_rebuild_n=0, a14x_rebuild_fail=0, a14x_rr_n=0, a14x_rr_fail=0, a14x_guard=0, a14x_evals=0,
                 a14x_box_n=0, a14x_resets=0, a14x_stale=0;

static inline int a14x_nl(int n){ return (63*n + 206)/64 + 1; }
// Bind the table of level n to the prefix E_1..E_(n-1) that is in E_ now (ENUM_Q_BACKBONE_MARGINS; ASTRA's
// review of docs/reviews/elbowroom_backbone_proven_margins_design.md: "bind every certificate to its prefix").
// Everything a later status call reads is cleared: bracket points and their flags, the parent verdict, the
// rebuild state and the guard. The root pointer is kept as a hint for the bracket search only; no exclusion
// reads its value. rec() calls this at every node entry, even when the first proposal comes much later.
// a14x_status refuses a table whose stored prefix differs from E_ and resets it (a14x_stale), so a
// sibling's verdict can never be read for another prefix.
static void a14x_level_reset(int n, const double *roots){
  a14x_level *v = &a14x_lv[n];
  int k = n - 1;
  v->k = k; v->nl = a14x_nl(n); v->roots = roots;
  v->all = 0; v->complete = 0; v->rebuilt = 0; v->pstat = 0; v->m1st = 0; v->pcert.kind = '-'; v->pcert.idx = 0;
  memset(v->st, 0, sizeof v->st); memset(v->lower, 0, sizeof v->lower); memset(v->sg, 0, sizeof v->sg);
  memset(v->A, 0, sizeof v->A); memset(v->B, 0, sizeof v->B); memset(v->lo, 0, sizeof v->lo); memset(v->hi, 0, sizeof v->hi);
  v->guard = (n > 30 || t > 32);                               // the sizes the limb counts were worked out for
  for(int j=1;j<=k;j++){ v->pfx[j-1] = E_[j]; if(E_[j] < 1 || E_[j] >= A14X_SAT) v->guard = 1; }
  v->pfx_ok = 1; v->kc_st = 0;
  a14x_resets++;
}
static int a14x_fresh(int n){
  const a14x_level *v = &a14x_lv[n];
  if(!v->pfx_ok || v->k != n - 1) return 0;
  for(int j=1;j<=v->k;j++) if(v->pfx[j-1] != E_[j]) return 0;
  return 1;
}
static void a14x_mul(a14x_u64 *v, int nl, a14x_u64 a){
  a14x_u64 c = 0;
  for(int i=0;i<nl;i++){ a14x_u128 p = (a14x_u128)v[i]*a + c; v[i] = (a14x_u64)p; c = (a14x_u64)(p >> 64); }
}
// v += w * 2^sh; w is a two's complement number of wn limbs
static void a14x_addshl(a14x_u64 *v, int nl, const a14x_u64 *w, int wn, int sh){
  a14x_u64 ext = (w[wn-1] >> 63) ? ~0ULL : 0ULL, carry = 0;
  int wo = sh >> 6, bo = sh & 63;
  for(int i=wo;i<nl;i++){
    int j = i - wo;
    a14x_u64 cur = (j < wn) ? w[j] : ext;
    a14x_u64 prev = (j == 0) ? 0ULL : ((j-1 < wn) ? w[j-1] : ext);
    a14x_u64 x = bo ? ((cur << bo) | (prev >> (64 - bo))) : cur;
    a14x_u128 s = (a14x_u128)v[i] + x + carry; v[i] = (a14x_u64)s; carry = (a14x_u64)(s >> 64);
  }
}
static void a14x_add128(a14x_u64 *v, int nl, __int128 c, int sh){
  a14x_u64 w[3] = { (a14x_u64)c, (a14x_u64)((a14x_u128)c >> 64), (c < 0) ? ~0ULL : 0ULL };
  a14x_addshl(v, nl, w, 3, sh);
}
static void a14x_neg(a14x_u64 *v, int nl){
  a14x_u64 carry = 1;
  for(int i=0;i<nl;i++){ a14x_u64 x = ~v[i] + carry; carry = (carry && x == 0) ? 1 : 0; v[i] = x; }
}
static int a14x_sgn(const a14x_u64 *v, int nl){
  if(v[nl-1] >> 63) return -1;
  for(int i=0;i<nl;i++) if(v[i]) return 1;
  return 0;
}
// approximate value (used only to choose the next grid point)
static long double a14x_ld(const a14x_u64 *v, int nl){
  a14x_u64 w[A14X_NL]; memcpy(w, v, sizeof(a14x_u64)*(size_t)nl);
  int neg = (int)(w[nl-1] >> 63); if(neg) a14x_neg(w, nl);
  int i = nl - 1; while(i > 0 && !w[i]) i--;
  long double r = (long double)w[i];
  if(i > 0) r = ldexpl(r*18446744073709551616.0L + (long double)w[i-1], 64*(i-1));
  return neg ? -r : r;
}
// floor(v / 2^sh), saturated to [-2^62, 2^62]
static long long a14x_floor(const a14x_u64 *v, int nl, int sh){
  int neg = (int)(v[nl-1] >> 63), wo = sh >> 6, bo = sh & 63;
  a14x_u64 ext = neg ? ~0ULL : 0ULL, q0 = 0;
  for(int j=0; j+wo<nl; j++){
    a14x_u64 cur = v[j+wo], nxt = (j+wo+1 < nl) ? v[j+wo+1] : ext;
    a14x_u64 q = bo ? ((cur >> bo) | (nxt << (64 - bo))) : cur;
    if(j == 0) q0 = q; else if(q != ext) return neg ? -A14X_SAT : A14X_SAT;
  }
  if((int)(q0 >> 63) != neg) return neg ? -A14X_SAT : A14X_SAT;
  long long r = (long long)q0;
  return r > A14X_SAT ? A14X_SAT : (r < -A14X_SAT ? -A14X_SAT : r);
}
static long long a14x_ceil(const a14x_u64 *v, int nl, int sh){
  a14x_u64 w[A14X_NL]; memcpy(w, v, sizeof(a14x_u64)*(size_t)nl); a14x_neg(w, nl);
  return -a14x_floor(w, nl, sh);
}
// coefficient of x^(d-j) in G_d
static inline __int128 a14x_coef(int d, int j){
  __int128 c = ibinom_[t-j][d-j] * (__int128)(j ? E_[j] : (long long)L);
  return (j & 1) ? -c : c;
}
// v = 2^(61 d) G_d(A / 2^61). With useE the constant term is (-1)^d E in place of E_[d].
static void a14x_gval(int d, int useE, long long E, a14x_u64 A, a14x_u64 *v, int nl){
  memset(v, 0, sizeof(a14x_u64)*(size_t)nl);
  for(int j=0;j<=d;j++){
    if(j) a14x_mul(v, nl, A);
    if(j < d) a14x_add128(v, nl, a14x_coef(d, j), A14X_FB*j);
    else if(useE == 1) a14x_add128(v, nl, (d & 1) ? -(__int128)E : (__int128)E, A14X_FB*d);
    else if(useE == 0) a14x_add128(v, nl, a14x_coef(d, d), A14X_FB*d);
  }                                          // useE == 2: no constant term (H)
  a14x_evals++;
}
// M1 >= max over [0,4] of |G_k'|; 0 when the bound does not fit
static int a14x_m1(a14x_level *v){
  if(v->m1st) return v->m1st == 1;
  int k = v->k; a14x_u128 s = 0;
  v->m1st = 2;
  for(int j=0;j<k;j++){
    __int128 c = a14x_coef(k, j); if(c < 0) c = -c;
    a14x_u128 term = (a14x_u128)c * (a14x_u128)(k - j);
    int sh = 2*(k - j - 1);
    if(sh > 100 || (term >> (120 - sh)) != 0) return 0;
    s += term << sh;
  }
  v->m1 = (__int128)s; v->m1st = 1;
  return 1;
}
// [lo,hi] on the grid with exact signs slo and -slo of G_d at the ends (approximate values flo, fhi).
// Shrinks to width <= 2*dl with the same end signs and leaves 2^(61d) G_d(lo) in ga. 0 = failed.
static int a14x_shrink(int d, int useE, long long E, int nl, a14x_u64 *plo, a14x_u64 *phi, int slo,
                       long double flo, long double fhi, a14x_u64 dl, a14x_u64 *ga){
  a14x_u64 lo = *plo, hi = *phi, w1[A14X_NL], w2[A14X_NL]; int have = 0;
  for(int it=0; it<240; it++){
    a14x_u64 w = hi - lo;
    if(w <= 2*dl){
      if(!have) a14x_gval(d, useE, E, lo, ga, nl);
      *plo = lo; *phi = hi; return 1;
    }
    long double fr = flo/(flo - fhi);
    a14x_u64 x = lo + w/2;
    if(it%3 != 2 && fr > 0.0L && fr < 1.0L) x = lo + (a14x_u64)((long double)w*fr);
    a14x_u64 p1 = (x >= lo + 1 + dl) ? x - dl : lo + 1;
    if(p1 > hi - 2) p1 = hi - 2;
    a14x_u64 p2 = (hi - 1 - p1 > 2*dl) ? p1 + 2*dl : hi - 1;
    a14x_gval(d, useE, E, p1, w1, nl);
    int s1 = a14x_sgn(w1, nl);
    a14x_u64 z = 0; int zero = 0;
    if(s1 == 0){ zero = 1; z = p1; }
    else if(s1 != slo){ hi = p1; fhi = a14x_ld(w1, nl); continue; }
    else {
      a14x_gval(d, useE, E, p2, w2, nl);
      int s2 = a14x_sgn(w2, nl);
      if(s2 == 0){ zero = 1; z = p2; }
      else if(s2 == slo){ lo = p2; flo = a14x_ld(w2, nl); memcpy(ga, w2, sizeof(a14x_u64)*(size_t)nl); have = 1; }
      else { lo = p1; hi = p2; flo = a14x_ld(w1, nl); fhi = a14x_ld(w2, nl); memcpy(ga, w1, sizeof(a14x_u64)*(size_t)nl); have = 1; }
    }
    if(zero){                                // a root exactly on the grid: one grid step either side
      a14x_gval(d, useE, E, z - 1, w1, nl); a14x_gval(d, useE, E, z + 1, w2, nl);
      if(a14x_sgn(w1, nl) != slo || a14x_sgn(w2, nl) != -slo) return 0;
      memcpy(ga, w1, sizeof(a14x_u64)*(size_t)nl); *plo = z - 1; *phi = z + 1; return 1;
    }
  }
  return 0;
}
// The condition on E_n from the bracket [A,B] of point i; sa = sign of G_k(A), ga = 2^(61k) G_k(A).
static void a14x_enclose(int n, int i, a14x_u64 A, a14x_u64 B, int sa, const a14x_u64 *ga){
  a14x_level *v = &a14x_lv[n];
  int k = v->k, nl = v->nl, sh = A14X_FB*n;
  a14x_u64 W = B - A, nh[A14X_NL], R[A14X_NL], lo_[A14X_NL], hi_[A14X_NL];
  a14x_gval(n, 2, 0, A, nh, nl);                               // 2^(61n) H(a)
  memcpy(R, ga, sizeof(a14x_u64)*(size_t)nl); if(a14x_sgn(R, nl) < 0) a14x_neg(R, nl);
  a14x_u64 mw[4] = { (a14x_u64)v->m1, (a14x_u64)((a14x_u128)v->m1 >> 64), 0, 0 };
  a14x_mul(mw, 4, W);                                          // M1 W < 2^189
  a14x_addshl(R, nl, mw, 4, A14X_FB*(k-1));
  a14x_mul(R, nl, W); a14x_mul(R, nl, (a14x_u64)(t - k));     // 2^(61n) R
  memcpy(lo_, nh, sizeof(a14x_u64)*(size_t)nl); memcpy(hi_, nh, sizeof(a14x_u64)*(size_t)nl);
  if(sa > 0) a14x_addshl(hi_, nl, R, nl, 0);                   // maximum of H in [H(a), H(a)+R]
  else { a14x_neg(R, nl); a14x_addshl(lo_, nl, R, nl, 0); }    // minimum of H in [H(a)-R, H(a)]
  if(!(n & 1)){                                                // X = -H: [-hi, -lo]
    a14x_neg(lo_, nl); a14x_neg(hi_, nl);
    memcpy(nh, lo_, sizeof(a14x_u64)*(size_t)nl); memcpy(lo_, hi_, sizeof(a14x_u64)*(size_t)nl);
    memcpy(hi_, nh, sizeof(a14x_u64)*(size_t)nl);
  }
  int lower = ((sa > 0) == !(n & 1));                          // "E_n > X", else "E_n < X"
  if(lower){ v->lo[i] = a14x_floor(lo_, nl, sh); v->hi[i] = a14x_floor(hi_, nl, sh); }
  else     { v->lo[i] = a14x_ceil(lo_, nl, sh);  v->hi[i] = a14x_ceil(hi_, nl, sh); }
  v->A[i] = A; v->B[i] = B; v->sg[i] = (signed char)sa; v->lower[i] = (unsigned char)lower;
}
static inline int a14x_pt_bad(const a14x_level *v, int i, long long E){ return v->lower[i] ? (E <= v->lo[i]) : (E >= v->hi[i]); }
static inline int a14x_pt_good(const a14x_level *v, int i, long long E){ return v->lower[i] ? (E >= v->hi[i] + 1) : (E <= v->lo[i] - 1); }
// bracket [lo,hi] (signs slo, -slo) -> tight bracket and condition for point i
static int a14x_settle(int n, int i, a14x_u64 lo, a14x_u64 hi, int slo, long double flo, long double fhi){
  a14x_level *v = &a14x_lv[n]; int k = v->k, nl = v->nl;
  a14x_u64 ga[A14X_NL];
  if(!a14x_shrink(k, 0, 0, nl, &lo, &hi, slo, flo, fhi, 64, ga)) return 0;
  a14x_enclose(n, i, lo, hi, slo, ga);
  if(v->lo[i] != v->hi[i]){                                    // an integer inside: narrow to the grid
    if(a14x_shrink(k, 0, 0, nl, &lo, &hi, slo, 0.0L, 0.0L, 1, ga)) a14x_enclose(n, i, lo, hi, slo, ga);
    if(v->lo[i] != v->hi[i]) a14x_unclean++;
  }
  v->st[i] = 1; a14x_brackets++;
  return 1;
}
// point i (1..k) from the double root: look for a sign change around it
static int a14x_point(int n, int i){
  a14x_level *v = &a14x_lv[n]; int k = v->k, nl = v->nl;
  if(v->st[i]) return v->st[i] == 1;
  v->st[i] = 2;
  if(v->guard || !a14x_m1(v)){ a14x_guard++; return 0; }
  double r = v->roots ? v->roots[i-1] : 0.0;                   // the root is a hint; no hint, no bracket
  if(!(r > 0.0 && r < 4.0)){ a14x_nobracket++; return 0; }
  const a14x_u64 top = 1ULL << 63;
  a14x_u64 c = (a14x_u64)ldexp(r, A14X_FB), wa[A14X_NL], wb[A14X_NL];
  for(int e=24; e<=60; e+=6){
    a14x_u64 W = 1ULL << e;
    a14x_u64 lo = (c > W) ? c - W : 0, hi = (c < top - W) ? c + W : top;
    a14x_gval(k, 0, 0, lo, wa, nl); a14x_gval(k, 0, 0, hi, wb, nl);
    int slo = a14x_sgn(wa, nl), shi = a14x_sgn(wb, nl);
    if(slo && shi && slo != shi){
      if(a14x_settle(n, i, lo, hi, slo, a14x_ld(wa, nl), a14x_ld(wb, nl))) return 1;
      break;
    }
  }
  a14x_nobracket++;
  return 0;
}
// ---- interval kernel (design Lemma I, H, B): a certified bracket without the big-limb arithmetic --------
// Every long double operation is widened by one ulp each way with nextafterl, so the true value of the
// expression lies in the result (round-to-nearest is within half an ulp). Hypothesis FE (64-bit mantissa,
// round to nearest) is checked at start-up; without it the kernel stays off and every decision takes the
// exact path. Horner's rule with widened operations holds a running error bound by construction, so
// Lemma H needs no separate error term. Nothing here rejects on its own: a14x_range asks for a bound and
// uses it only when it covers the proposal; otherwise the exact routine above decides (a14x_exact_fallback).
typedef struct { long double lo, hi; } a14x_iv;
static int a14x_kon = 0;                                       // kernel on (switch on, FE holds, no decision log)
static long long a14x_kern_conf[2], a14x_kern_fail[2], a14x_exact_fallback[2], a14x_kern_calls = 0;
static long long a14x_kern_cheap = 0;                            // proposals covered by the kernel bound plus bracket-free certificates
static long long a14x_kern_why[4];                              // no root hint / no certified bracket / wrong kind / short of the proposal
// Next representable value above x (x87 extended: the 64-bit mantissa is explicit). The rare cases (zero,
// subnormal, infinity, a binade boundary when moving toward zero) go through nextafterl.
static inline long double a14x_up(long double x){
  union { long double ld; struct { unsigned long long m; unsigned short se; } p; } u;
  memset(&u, 0, sizeof u); u.ld = x;
  int e = u.p.se & 0x7fff;
  if(e == 0 || e == 0x7fff) return nextafterl(x, HUGE_VALL);
  if(u.p.se & 0x8000){
    if(u.p.m == 0x8000000000000000ULL) return nextafterl(x, HUGE_VALL);
    u.p.m--; return u.ld;
  }
  u.p.m++;
  if(u.p.m == 0){ if(e == 0x7ffe) return nextafterl(x, HUGE_VALL); u.p.m = 0x8000000000000000ULL; u.p.se++; }
  return u.ld;
}
static inline long double a14x_dn(long double x){ return -a14x_up(-x); }
static int a14x_fe_ok(void){
  if(LDBL_MANT_DIG != 64) return 0;
  volatile long double one = 1.0L, h = ldexpl(1.0L, -64), h2 = ldexpl(1.0L, -63);
  return (one + h == one) && (one + h2 > one) && (one + (h + ldexpl(1.0L, -80)) > one);
}
// G_d at x as an interval (useE: with the constant term of the prefix E_[d]) or H = G_d without it
static int a14x_kcoefs(int n){                                  // the coefficients, once per prefix
  a14x_level *v = &a14x_lv[n]; int k = v->k;
  if(v->kc_st) return v->kc_st == 1;
  v->kc_st = 2;
  for(int j=0;j<=n-1;j++){
    __int128 c = a14x_coef(n, j);
    if(c >= ((__int128)1 << 63) || c <= -((__int128)1 << 63)) return 0;   // must enter exactly
    v->kcH[j] = (long double)c;
  }
  v->kcH[n] = 0.0L;                                             // H has no constant term
  for(int j=0;j<=k;j++){
    __int128 c = a14x_coef(k, j);
    if(c >= ((__int128)1 << 63) || c <= -((__int128)1 << 63)) return 0;
    v->kcG[j] = (long double)c;
  }
  v->kc_st = 1; return 1;
}
static int a14x_geval(int n, int useE, long double x, a14x_iv *out){
  // Lemma H: Horner with a running sum S of |a_j| |x|^(m-j). The computed value differs from the true
  // one by at most gamma_(2m) S with gamma_(2m) = 2m u / (1 - 2m u) (Higham, Algorithm 5.1 and its error
  // bound); the computed S is within the same relative error of the true S, so (2m+4) u S_fl bounds both
  // with room to spare (m <= 18, u = 2^-64). Two widening steps cover the last roundings.
  const a14x_level *v = &a14x_lv[n];
  int m = useE ? v->k : n;                                      // H carries a zero constant term: degree n
  const long double *cf = useE ? v->kcG : v->kcH;
  long double y = cf[0], S = fabsl(cf[0]), ax = fabsl(x);
  for(int j=1;j<=m;j++){ y = y*x + cf[j]; S = S*ax + fabsl(cf[j]); }
  long double err = a14x_up(S * (long double)(2*m + 4) * 0x1p-64L);
  a14x_iv r = { a14x_dn(y - err), a14x_up(y + err) };
  if(!isfinite(r.lo) || !isfinite(r.hi)) return 0;
  *out = r; return 1;
}
// One Lemma B bracket for point i at level n around the double root r. On success *lower = 1 when the
// condition is "E_n > X" (every E_n <= *bound is excluded), 0 when it is "E_n < X" (every E_n >= *bound).
static int a14x_kpoint(int n, double r, int *lower, long long *bound){
  a14x_level *v = &a14x_lv[n]; int k = v->k;
  a14x_kern_calls++;
  if(v->guard || !a14x_m1(v) || !(r > 0.0 && r < 4.0) || t > 17 || L > 120 || !a14x_kcoefs(n)){ a14x_kern_why[0]++; return 0; }
  const long double M1 = a14x_up((long double)v->m1);
  for(int j=0;j<8;j++){
    long double d = ldexpl(1.0L, -44 + 2*j), a = (long double)r - d, b = (long double)r + d;
    if(a < 0.0L) a = 0.0L;
    if(b > 4.0L) b = 4.0L;
    if(!(a < b)) continue;
    a14x_iv ga, gb, H;
    if(!a14x_geval(n, 1, a, &ga) || !a14x_geval(n, 1, b, &gb)) continue;
    int sa = ga.lo > 0.0L ? 1 : (ga.hi < 0.0L ? -1 : 0), sb = gb.lo > 0.0L ? 1 : (gb.hi < 0.0L ? -1 : 0);
    if(!sa || sa != -sb) continue;                              // strictly opposite certified signs
    long double W = a14x_up(b - a), absga = sa > 0 ? ga.hi : -ga.lo;
    long double R = a14x_up(a14x_up(a14x_up(absga + a14x_up(W * M1)) * W) * (long double)(t - k));
    if(!a14x_geval(n, 0, a, &H)) continue;
    long double lo_ = H.lo, hi_ = H.hi;
    if(sa > 0) hi_ = a14x_up(hi_ + R); else lo_ = a14x_dn(lo_ - R);   // maximum of H in [H, H+R] / minimum in [H-R, H]
    if(!(n & 1)){ long double nl = -hi_, nh = -lo_; lo_ = nl; hi_ = nh; }   // X = -H
    int low = ((sa > 0) == !(n & 1));
    long double bd = low ? floorl(lo_) : ceill(hi_);
    if(!isfinite(bd) || bd <= -(long double)A14X_SAT || bd >= (long double)A14X_SAT) continue;
    *lower = low; *bound = (long long)bd;
    return 1;
  }
  a14x_kern_why[1]++;
  return 0;
}
// all k brackets found, in order, disjoint, alternating, the last one a minimum of G_n
static void a14x_check_complete(a14x_level *v){
  int k = v->k, ok = 1;
  for(int i=1;i<=k;i++) if(v->st[i] != 1) ok = 0;
  if(ok && v->sg[k] != -1) ok = 0;
  if(ok) for(int i=2;i<=k;i++) if(!(v->B[i-1] < v->A[i]) || v->sg[i] == v->sg[i-1]) ok = 0;
  v->complete = ok;
}
static void a14x_all(int n){
  a14x_level *v = &a14x_lv[n];
  if(v->all) return;
  v->all = 1; a14x_full++;
  for(int i=1;i<=v->k;i++) a14x_point(n, i);
  a14x_check_complete(v);
}
// All k brackets again, from exact root isolation of G_k. Needs the parent certified GOOD: its roots
// then lie one each between 0, the parent's critical-point brackets and 4.
static int a14x_rebuild(int n){
  a14x_level *v = &a14x_lv[n]; int k = v->k, nl = v->nl;
  a14x_rebuild_n++;
  if(v->guard || !a14x_m1(v)) return 0;
  a14x_u64 q[34], w[A14X_NL]; int sq[34]; long double fq[34];
  q[0] = 0; q[k] = 1ULL << 63;
  for(int i=1;i<k;i++){
    a14x_level *pv = &a14x_lv[k];
    if(!pv->complete) return 0;
    q[i] = pv->A[i]; a14x_gval(k, 0, 0, q[i], w, nl); sq[i] = a14x_sgn(w, nl);
    if(sq[i] != pv->sg[i]){ q[i] = pv->B[i]; a14x_gval(k, 0, 0, q[i], w, nl); sq[i] = a14x_sgn(w, nl); }
    if(sq[i] != pv->sg[i]) return 0;
    fq[i] = a14x_ld(w, nl);
  }
  a14x_gval(k, 0, 0, q[0], w, nl); sq[0] = a14x_sgn(w, nl); fq[0] = a14x_ld(w, nl);
  a14x_gval(k, 0, 0, q[k], w, nl); sq[k] = a14x_sgn(w, nl); fq[k] = a14x_ld(w, nl);
  for(int i=1;i<=k;i++) if(!sq[i-1] || !sq[i] || sq[i-1] == sq[i]) return 0;
  for(int i=1;i<=k;i++){
    v->st[i] = 2;
    if(!a14x_settle(n, i, q[i-1], q[i], sq[i-1], fq[i-1], fq[i])){ v->complete = 0; return 0; }
  }
  a14x_check_complete(v);
  return v->complete;
}
// largest E_n allowed by strict Newton: E_n E_(n-2) n (t-n+2) < E_(n-1)^2 (n-1)(t-n+1); 0 = no bound
static int a14x_newton(int n, long long *out){
  if(n < 2) return 0;
  __int128 e1 = E_[n-1], e2 = (n == 2) ? (__int128)L : (__int128)E_[n-2], num;
  if(e1 < 1 || e2 < 1) return 0;
  if(__builtin_mul_overflow(e1, e1, &num)) return 0;
  if(__builtin_mul_overflow(num, (__int128)(n-1)*(t-n+1), &num)) return 0;
  __int128 q = (num - 1)/(e2*(__int128)n*(t-n+2));
  if(q >= (__int128)A14X_SAT) return 0;                        // not below 2^62: no bound, never a clipped one
  *out = (long long)q;
  return 1;
}
// Coefficient box: every root in (0, 4) gives E_n = L e_n(y) < L C(t,n) 4^n, so every E_n >= L C(t,n) 4^n is
// excluded. Returns that bound, or 0 when it is not below 2^62 (then the box gives no certificate).
static long long a14x_box(int n){
  __int128 b;
  if(n < 1 || n > t || __builtin_mul_overflow(ibinom_[t][n], (__int128)L, &b)) return 0;
  for(int i=0;i<n;i++) if(__builtin_mul_overflow(b, (__int128)4, &b) || b > (__int128)A14X_SAT) return 0;
  return (long long)b;
}
// 1 when strict Maclaurin fails: E^(n-1) L C(t,n-1)^n >= E_(n-1)^n C(t,n)^(n-1)
static int a14x_macl_bad(int n, long long E){
  if(n < 2 || a14x_lv[n].guard || E < 1 || E >= A14X_SAT) return 0;
  a14x_u64 a[48], b[48];                                       // both sides are below 2^2800 (n <= 30, t <= 32)
  memset(a, 0, sizeof a); memset(b, 0, sizeof b); a[0] = 1; b[0] = 1;
  for(int i=0;i<n-1;i++) a14x_mul(a, 48, (a14x_u64)E);
  a14x_mul(a, 48, (a14x_u64)L);
  for(int i=0;i<n;i++) a14x_mul(a, 48, (a14x_u64)ibinom_[t][n-1]);
  for(int i=0;i<n;i++) a14x_mul(b, 48, (a14x_u64)E_[n-1]);
  for(int i=0;i<n-1;i++) a14x_mul(b, 48, (a14x_u64)ibinom_[t][n]);
  for(int i=47;i>=0;i--) if(a[i] != b[i]) return a[i] > b[i];
  return 1;
}
// How many of the leaf_disc primes prove Res(Q, Q') = 0 (Q of degree n), or -1 when 64 are not enough.
// Hadamard on the Sylvester matrix: |Res| <= S^(2n-1) n^n with S the sum of |coefficients|. With b() the
// bit length, S < 2^b(S) and n < 2^b(n); every prime is above 2^61, so m primes with
// 61 m >= (2n-1) b(S) + n b(n) have a product above |Res|. Integers only (review of #956, High 2).
static int a14x_bitlen(a14x_u128 x){ int b = 0; while(x){ b++; x >>= 1; } return b; }
static int a14x_disc_primes(const __int128 *Q, int n){
  a14x_u128 S = 0;
  for(int j=0;j<=n;j++){
    a14x_u128 a = (Q[j] < 0) ? (a14x_u128)0 - (a14x_u128)Q[j] : (a14x_u128)Q[j];
    if(__builtin_add_overflow(S, a, &S)) return -1;
  }
  long need = (2L*n - 1)*a14x_bitlen(S) + (long)n*a14x_bitlen((a14x_u128)n);
  long np = (need + 60)/61;
  if(np < 1) np = 1;
  return np > 64 ? -1 : (int)np;
}
// 1: Res(G_n, G_n') = 0 proved, so G_n has a multiple root; 0: nonzero modulo a prime; -1: no result
// flatten: ld_res_mod stays inlined in both callers, as on main, so no stand-alone copy is compiled
__attribute__((flatten)) static int a14x_disc_zero(int n, long long E){
  if(n < 2 || n > 62) return -1;
  if(!ld_ready_) leaf_disc_init();
  __int128 Q[64];
  for(int j=0;j<n;j++) Q[j] = a14x_coef(n, j);
  Q[n] = (n & 1) ? -(__int128)E : (__int128)E;
  int np = a14x_disc_primes(Q, n);
  if(np < 0) return -1;
  for(int i=0;i<np;i++) if(ld_res_mod(Q, n, ld_pr_[i])) return 0;
  return 1;
}
static int a14x_end4_ok(int n, long long E){                   // exact G_n(4) > 0
  a14x_u64 w[A14X_NL]; int nl = a14x_lv[n].nl;
  a14x_gval(n, 1, E, 1ULL << 63, w, nl);
  return a14x_sgn(w, nl) > 0;
}
// H(4) as an integer (saturated): G_n(4) = H(4) + (-1)^n E_n must be positive
static long long a14x_h4(int n){
  a14x_u64 w[A14X_NL]; int nl = a14x_lv[n].nl;
  a14x_gval(n, 2, 0, 1ULL << 63, w, nl);
  return a14x_floor(w, nl, A14X_FB*n);
}
static int a14x_status(int n, long long E, a14x_cert *ct);
// Certificates that need no bracket: each is a necessary condition for n distinct real roots, so a failure
// certifies the candidate BAD whatever the brackets say (Z, strict Newton, coefficient box, strict
// Maclaurin, G_n(4) <= 0, a multiple root by the discriminant primes). Used for the integers a kernel bound
// leaves uncovered (often the exact integer boundary, where the critical value is an integer).
static int a14x_cheap_bad(int n, long long E){
  a14x_level *v = &a14x_lv[n];
  if(E < 1) return 1;
  if(v->guard || E >= A14X_SAT) return 0;
  long long nx, bx;
  if(a14x_newton(n, &nx) && E > nx) return 1;
  if((bx = a14x_box(n)) && E >= bx) return 1;
  if(a14x_macl_bad(n, E)) return 1;
  if(!a14x_end4_ok(n, E)) return 1;
  return a14x_disc_zero(n, E) == 1;
}
// status of the node whose prefix is E_1..E_k (the polynomial G_k)
static int a14x_node_status(int k){
  a14x_level *v = &a14x_lv[k+1];
  if(!v->pstat){
    if(k <= 1){ v->pstat = (E_[1] >= 1 && E_[1] < 4LL*t*L) ? A14X_GOOD : A14X_BAD; v->pcert.kind = '1'; v->pcert.idx = 0; }
    else v->pstat = a14x_status(k, E_[k], &v->pcert);
    a14x_parent_n++;
  }
  return v->pstat;
}
static int a14x_status(int n, long long E, a14x_cert *ct){
  a14x_level *v = &a14x_lv[n];
  if(!a14x_fresh(n)){ a14x_stale++; a14x_level_reset(n, NULL); }   // a table for another prefix is never read
  int k = v->k;
  ct->kind = '-'; ct->idx = 0;
  if(E < 1){ ct->kind = 'Z'; return A14X_BAD; }
  if(v->guard || E >= A14X_SAT){ a14x_guard++; return A14X_UNCERT; }
  long long nx;
  if(a14x_newton(n, &nx) && E > nx){ ct->kind = 'N'; a14x_newton_n++; return A14X_BAD; }
  long long bx = a14x_box(n);
  if(bx && E >= bx){ ct->kind = 'X'; a14x_box_n++; return A14X_BAD; }
  a14x_all(n);
  for(;;){
    for(int i=1;i<=k;i++) if(v->st[i] == 1 && a14x_pt_bad(v, i, E)){ ct->kind = 'C'; ct->idx = i; return A14X_BAD; }
    if(v->complete) break;
    if(v->rebuilt) return A14X_UND;
    int ps = a14x_node_status(k);
    if(ps == A14X_BAD){ ct->kind = 'P'; return A14X_BAD; }
    if(ps != A14X_GOOD) return A14X_UNCERT;
    v->rebuilt = 1;
    if(!a14x_rebuild(n)){ a14x_rebuild_fail++; return A14X_UND; }
  }
  if(a14x_macl_bad(n, E)){ ct->kind = 'M'; a14x_macl_n++; return A14X_BAD; }
  if(!a14x_end4_ok(n, E)){ ct->kind = 'E'; a14x_end4_n++; return A14X_BAD; }
  int clean = 1;
  for(int i=1;i<=k;i++) if(!a14x_pt_good(v, i, E)) clean = 0;
  if(clean) return A14X_GOOD;
  if(a14x_disc_zero(n, E) == 1){ ct->kind = 'D'; a14x_disc_n++; return A14X_BAD; }
  return A14X_UND;
}
// ---- decision record (ENUM_Q_BACKBONE_MARGINS_LOG; analysis/a14_exact_replay.py reads it) ----
static void a14x_log_cert(int n, long long E, a14x_cert c){
  a14x_level *v = &a14x_lv[n];
  if(c.kind == 'C') fprintf(a14x_log, "C%d:%llx:%llx:%d:%d:%lld:%lld", c.idx, v->A[c.idx], v->B[c.idx],
                            (int)v->sg[c.idx], (int)v->lower[c.idx], v->lo[c.idx], v->hi[c.idx]);
  else if(c.kind == 'N'){ long long nx = 0; a14x_newton(n, &nx); fprintf(a14x_log, "N%lld", nx); }
  else if(c.kind == 'M') fprintf(a14x_log, "M%lld", E);
  else if(c.kind == 'P'){                                      // the first ancestor with its own certificate
    int j = n - 1;
    while(j >= 2 && a14x_lv[j+1].pcert.kind == 'P') j--;
    fprintf(a14x_log, "P%d:", j);
    if(j >= 2) a14x_log_cert(j, E_[j], a14x_lv[j+1].pcert); else fputc('1', a14x_log);
  }
  else fputc(c.kind, a14x_log);
}
static void a14x_log_head(char tag, int n){
  fprintf(a14x_log, "%c %d %d %d ", tag, t, L, n);
  for(int j=1;j<n;j++) fprintf(a14x_log, "%s%lld", j > 1 ? "," : "", E_[j]);
}
static const char a14x_out_char[A14X_NOUT] = {'-','c','r','u','x'};
// S line: one candidate E at level n and what was decided about it
static void a14x_log_s(int n, int site, long long E, int out, a14x_cert c){
  a14x_log_head('S', n);
  fprintf(a14x_log, " %s %lld %c ", a14x_site_name[site], E, a14x_out_char[out]);
  a14x_log_cert(n, E, c); fputc('\n', a14x_log);
}
// Sites 2 and 3: the double code rejected candidate E at level n. 1 = keep it.
static int a14x_keep(int n, long long E, int site){
  a14x_cert c;
  int st = a14x_status(n, E, &c);
  int out = (st == A14X_BAD) ? A14X_CONF : (st == A14X_GOOD) ? A14X_REFU : (st == A14X_UND) ? A14X_UNDE : A14X_UNC;
  a14x_cnt[site][A14X_PROP]++; a14x_cnt[site][out]++;
  if(a14x_log && (a14x_log_all || out != A14X_CONF)) a14x_log_s(n, site, E, out, c);
  return out != A14X_CONF;                                     // only a certified BAD rejects: GOOD, UND and UNCERT keep
}
// Site 1: the double code proposes that only [*pEmin, *pEmax] can hold E_n. Widens the range to every
// integer that is not certified excluded. Returns 1 when the node itself is certified excluded.
static int a14x_range(int n, const double *roots, const double *hv, long long *pEmin, long long *pEmax){
  a14x_level *v = &a14x_lv[n];
  int k = n - 1;
  if(!a14x_fresh(n) || v->roots != roots) a14x_level_reset(n, roots);   // rec() did this at node entry; nothing has run since
  long long fmin = *pEmin, fmax = *pEmax, nmin = fmin, nmax = fmax;
  int out_lo = A14X_PROP, out_hi = A14X_CONF, prune = 0;       // A14X_PROP here: nothing proposed
  a14x_cert c_lo = {'-', 0}, c_hi = {'-', 0}, c = {'-', 0};
  long long e_lo = 0, e_hi = 0;                                // the integer each certificate is about
  // the points that bind in double precision: "E_n > X" at even i, "E_n < X" at odd i
  double sgn = (n & 1) ? -1.0 : 1.0, blo = -1e300, bhi = 1e300; int ilo = 0, ihi = 0;
  for(int i=1;i<=k;i++){
    double x = -sgn*hv[i-1];
    if(!(i & 1)){ if(x > blo){ blo = x; ilo = i; } } else if(x < bhi){ bhi = x; ihi = i; }
  }
  if(fmin > 1){                                                // proposed: every E_n in [1, fmin-1] is excluded
    out_lo = A14X_CONF;
    long long lb = 0; int li = 0, kcov = 0;
    if(a14x_kon && ilo && roots){                              // the kernel first: one cheap bracket at the binding point
      int kl; long long kb;
      int kok = a14x_kpoint(n, roots[ilo-1], &kl, &kb);
      if(kok && !kl) a14x_kern_why[2]++; else if(kok && kb < fmin - 1) a14x_kern_why[3]++;
      if(kok && kl && kb < fmin - 1 && fmin - 1 - kb <= 4){         // a few integers above the bound: bracket-free certificates
        long long e = kb + 1;
        while(e <= fmin - 1 && a14x_cheap_bad(n, e)) e++;
        if(e > fmin - 1){ kb = fmin - 1; a14x_kern_cheap++; }
      }
      if(kok && kl && kb >= fmin - 1){ lb = kb; kcov = 1; a14x_kern_conf[0]++; }
      else { a14x_kern_fail[0]++; a14x_exact_fallback[0]++; }
    }
    for(int pass=0; pass<2 && lb < fmin - 1; pass++){
      if(pass == 0){ if(ilo) a14x_point(n, ilo); } else if(!v->guard) a14x_all(n);
      for(int i=1;i<=k;i++) if(v->st[i] == 1 && v->lower[i] && v->lo[i] > lb){ lb = v->lo[i]; li = i; }
    }
    if(li){ c_lo.kind = 'C'; c_lo.idx = li; }
    else if(kcov){ c_lo.kind = 'I'; c_lo.idx = 0; }
    if(lb < fmin - 1 && !(n & 1) && !v->guard){                // n even: G_n(4) > 0 needs E_n > -H(4)
      long long x = -a14x_h4(n);
      if(x > lb){ lb = x; c_lo.kind = 'E'; c_lo.idx = 0; if(lb >= fmin - 1) a14x_end4_n++; }
    }
    e_lo = lb;                                                 // the certificate covers every E_n <= lb
    if(lb < fmin - 1){
      long long E = lb + 1; int st = A14X_BAD;
      for(int steps=0; E < fmin && steps < 64; E++, steps++){
        st = a14x_status(n, E, &c);
        if(st != A14X_BAD) break;
        if(c.kind == 'P'){ prune = 1; break; }
        long long nb = lb; int ni = 0;                         // the status call may have rebuilt the brackets
        for(int i=1;i<=k;i++) if(v->st[i] == 1 && v->lower[i] && v->lo[i] > nb){ nb = v->lo[i]; ni = i; }
        if(nb >= E){ lb = nb; e_lo = lb; c_lo.kind = 'C'; c_lo.idx = ni; E = lb; continue; }
        if(a14x_log) a14x_log_s(n, A14X_LO, E, A14X_CONF, c);  // a step the range certificate does not cover
      }
      if(prune || E >= fmin) out_lo = A14X_CONF;
      else { nmin = E; out_lo = (st == A14X_GOOD) ? A14X_REFU : (st == A14X_UNCERT ? A14X_UNC : A14X_UNDE); }
    }
  }
  if(!prune){                                                  // proposed: every E_n > fmax is excluded
    // start from a proved bound only: the coefficient box, else nothing (2^62 itself proves nothing)
    long long bx = a14x_box(n), hb = bx ? bx : A14X_SAT, nx; char hk = bx ? 'X' : '-'; int hi_i = 0;
    if(a14x_newton(n, &nx) && nx + 1 < hb){ hb = nx + 1; hk = 'N'; }
    if(a14x_kon && ihi && roots && hb > fmax + 1){
      int kl; long long kb;
      int kok = a14x_kpoint(n, roots[ihi-1], &kl, &kb);
      if(kok && kl) a14x_kern_why[2]++; else if(kok && kb > fmax + 1) a14x_kern_why[3]++;
      if(kok && !kl && kb > fmax + 1 && kb - fmax - 1 <= 4){
        long long e = kb - 1;
        while(e >= fmax + 1 && a14x_cheap_bad(n, e)) e--;
        if(e < fmax + 1){ kb = fmax + 1; a14x_kern_cheap++; }
      }
      if(kok && !kl && kb <= fmax + 1){ hb = kb; hk = 'I'; hi_i = 0; a14x_kern_conf[1]++; }
      else { a14x_kern_fail[1]++; a14x_exact_fallback[1]++; }
    }
    for(int pass=0; pass<3 && hb > fmax + 1; pass++){
      if(pass == 0){ if(ihi) a14x_point(n, ihi); }
      else if(pass == 1){                                      // Maclaurin: excluded from some E_n upward
        long long a = fmax + 1, b = hb - 1;
        if(a < 1) a = 1;
        if(a <= b && a14x_macl_bad(n, b)){                      // smallest excluded E_n in [a, b]
          if(!a14x_macl_bad(n, a)){ while(b - a > 1){ long long m = a + (b - a)/2; if(a14x_macl_bad(n, m)) b = m; else a = m; } a = b; }
          hb = a; hk = 'M'; hi_i = 0;
        }
        continue;
      }
      else if(!v->guard) a14x_all(n);
      for(int i=1;i<=k;i++) if(v->st[i] == 1 && !v->lower[i] && v->hi[i] < hb){ hb = v->hi[i]; hk = 'C'; hi_i = i; }
    }
    if(hb > fmax + 1 && (n & 1) && !v->guard){                 // n odd: G_n(4) > 0 needs E_n < H(4)
      long long x = a14x_h4(n);
      if(x < hb){ hb = x; hk = 'E'; hi_i = 0; if(hb <= fmax + 1) a14x_end4_n++; }
    }
    c_hi.kind = hk; c_hi.idx = hi_i; e_hi = hb;                // the certificate covers every E_n >= hb
    if(hk == '-'){ out_hi = A14X_UNC; nmax = A14X_SAT - 1; }   // nothing proves the top: keep every integer below 2^62
    else if(hb <= fmax + 1){
      if(hk == 'N') a14x_newton_n++; else if(hk == 'M') a14x_macl_n++; else if(hk == 'X') a14x_box_n++;
    } else {
      long long E = hb - 1; int st = A14X_BAD;
      for(int steps=0; E > fmax && E >= 1 && steps < 64; E--, steps++){
        st = a14x_status(n, E, &c);
        if(st != A14X_BAD) break;
        if(c.kind == 'P'){ prune = 1; break; }
        long long nb = hb; int ni = 0;
        for(int i=1;i<=k;i++) if(v->st[i] == 1 && !v->lower[i] && v->hi[i] < nb){ nb = v->hi[i]; ni = i; }
        if(nb <= E){ hb = nb; e_hi = hb; c_hi.kind = 'C'; c_hi.idx = ni; E = hb; continue; }
        if(a14x_log) a14x_log_s(n, A14X_HI, E, A14X_CONF, c);
      }
      if(prune || E <= fmax || E < 1) out_hi = A14X_CONF;
      else { nmax = E; out_hi = (st == A14X_GOOD) ? A14X_REFU : (st == A14X_UNCERT ? A14X_UNC : A14X_UNDE); }
    }
  }
  if(out_lo != A14X_PROP){ a14x_cnt[A14X_LO][A14X_PROP]++; a14x_cnt[A14X_LO][out_lo]++; }
  a14x_cnt[A14X_HI][A14X_PROP]++; a14x_cnt[A14X_HI][prune ? A14X_CONF : out_hi]++;
  if(prune) a14x_node_prune++;
  else if(nmax >= nmin) a14x_restored += (nmax - nmin + 1) - ((fmax >= fmin) ? (fmax - fmin + 1) : 0);
  if(a14x_log && prune){                                       // P line: the node itself is excluded
    a14x_log_head('P', n); fputc(' ', a14x_log); a14x_log_cert(n, 0, c); fputc('\n', a14x_log);
  } else if(a14x_log && (a14x_log_all || (out_lo != A14X_PROP && out_lo != A14X_CONF) || out_hi != A14X_CONF)){
    // R line: double range, final range, then per side the outcome, the bound and its certificate
    a14x_log_head('R', n);
    fprintf(a14x_log, " %lld %lld %lld %lld %c %lld ", fmin, fmax, nmin, nmax, a14x_out_char[out_lo], e_lo);
    a14x_log_cert(n, e_lo, c_lo);
    fprintf(a14x_log, " %c %lld ", a14x_out_char[out_hi], e_hi);
    a14x_log_cert(n, e_hi, c_hi); fputc('\n', a14x_log);
  }
  if(prune) return 1;
  *pEmin = nmin; *pEmax = nmax;
  return 0;
}
// A candidate kept after a failed double bracket test: its roots from exact isolation between the
// brackets of this level (best effort when a sign is unclear; only later proposals read rr).
static void a14x_fix_rr(int n, long long E, double *rr){
  a14x_level *v = &a14x_lv[n]; int k = v->k, nl = v->nl;
  a14x_u64 q[34], w[A14X_NL], ga[A14X_NL]; int sq[34]; long double fq[34];
  a14x_rr_n++;
  q[0] = 0; q[n] = 1ULL << 63;
  for(int i=1;i<=k;i++){
    double r = v->roots ? v->roots[i-1] : 0.0;
    q[i] = (v->st[i] == 1) ? v->A[i] : ((r > 0.0 && r < 4.0) ? (a14x_u64)ldexp(r, A14X_FB) : (a14x_u64)i << 56);
  }
  for(int i=0;i<=n;i++){
    a14x_gval(n, 1, E, q[i], w, nl); sq[i] = a14x_sgn(w, nl);
    if(i >= 1 && i <= k && v->st[i] == 1 && sq[i] != v->sg[i]){
      q[i] = v->B[i]; a14x_gval(n, 1, E, q[i], w, nl); sq[i] = a14x_sgn(w, nl);
    }
    fq[i] = a14x_ld(w, nl);
  }
  for(int i=1;i<=n;i++){
    a14x_u64 lo = q[i-1], hi = q[i];
    if(!(lo < hi && sq[i-1] && sq[i] && sq[i-1] != sq[i] &&
         a14x_shrink(n, 1, E, nl, &lo, &hi, sq[i-1], fq[i-1], fq[i], 128, ga))){
      a14x_rr_fail++; lo = q[i-1]; hi = q[i];
    }
    rr[i-1] = (double)ldexpl(((long double)lo + (long double)hi)*0.5L, -A14X_FB);
  }
}
// Per site: proposed, confirmed, refused (kept, proved to have n distinct real roots), undecided (kept)
// and unc (double decision left in place without a certificate). Then what did the work.
static void a14x_print_counters(FILE *f){
  fprintf(f," a14x=1");
  for(int s=0;s<A14X_NSITE;s++){
    for(int o=0;o<A14X_NOUT;o++) fprintf(f," a14x_%s_%s=%lld",a14x_site_name[s],a14x_out_name[o],a14x_cnt[s][o]);
    // kept without a certificate (the design's "kept-unconfirmed"): refused + undecided + unc
    fprintf(f," a14x_%s_kept=%lld",a14x_site_name[s],a14x_cnt[s][A14X_REFU]+a14x_cnt[s][A14X_UNDE]+a14x_cnt[s][A14X_UNC]);
  }
  fprintf(f," a14x_resets=%lld a14x_stale=%lld",a14x_resets,a14x_stale);
  fprintf(f," a14x_kernel=%d a14x_kern_calls=%lld a14x_kern_lo=%lld a14x_kern_hi=%lld a14x_kern_fail=%lld a14x_exact_fallback=%lld a14x_kern_cheap=%lld a14x_why_nohint=%lld a14x_why_nobracket=%lld a14x_why_kind=%lld a14x_why_short=%lld",a14x_kon,a14x_kern_calls,a14x_kern_conf[0],a14x_kern_conf[1],a14x_kern_fail[0]+a14x_kern_fail[1],a14x_exact_fallback[0]+a14x_exact_fallback[1],a14x_kern_cheap,a14x_kern_why[0],a14x_kern_why[1],a14x_kern_why[2],a14x_kern_why[3]);
  fprintf(f," a14x_restored=%lld a14x_node_prune=%lld a14x_newton=%lld a14x_macl=%lld a14x_disc=%lld a14x_end4=%lld"
            " a14x_parent=%lld a14x_brackets=%lld a14x_nobracket=%lld a14x_unclean=%lld a14x_full=%lld"
            " a14x_rebuild=%lld a14x_rebuild_fail=%lld a14x_rr=%lld a14x_rr_fail=%lld a14x_guard=%lld a14x_evals=%lld a14x_box=%lld",
          a14x_restored,a14x_node_prune,a14x_newton_n,a14x_macl_n,a14x_disc_n,a14x_end4_n,a14x_parent_n,a14x_brackets,
          a14x_nobracket,a14x_unclean,a14x_full,a14x_rebuild_n,a14x_rebuild_fail,a14x_rr_n,a14x_rr_fail,a14x_guard,a14x_evals,a14x_box_n);
}

// ---- Integer limits of the candidate range (A6_903_906_astra_recheck.md, finding 5, "outside the fix") ----
// A float-to-integer conversion outside the 64-bit range, or of a NaN, is undefined in C. The range
// code converts through these helpers, which give the same value as a plain cast for |x| < 2^62.
//   - A range-cut bound saturates at +-2^62 and a NaN takes the side that cuts nothing.
//   - The top of the candidate range itself must be below 2^62 once the prefix cap E_n <= ehi[n] is
//     applied. A top at or above 2^62 that the cap brings below it gives Emax = ehi[n], as main did
//     (main converted a top below 2^63 and then capped). With no such cap, or a NaN top, the range
//     cannot be listed in a long long: the run stops with exit code 3 and no result is recorded. This
//     is where the default path differs from main: main went on for a top in [2^62, 2^63)
//     (A6_fix_first_astra_review.md, finding 5; no grid cell is known to reach it).
// Proven bound that the rest of rec relies on: after the first assignment Emax < 2^62, and every later
// change only lowers it (or sets it to a value in [Emin, Emax]). So Emax + 1, Emax - Emin + 1, the cut
// counts and the loop increment E++ (E <= Emax) stay inside the 64-bit range, and Emin - 1 is used
// only where 1 <= Emin <= Emax.
#define REC_SAT 4611686018427387904.0L                      /* 2^62 */
long long rec_sat_hits=0;
static inline long long rec_ll(long double x, int nan_side){
  if(__builtin_expect(x > -REC_SAT && x < REC_SAT, 1)) return (long long)x;
  rec_sat_hits++;
  if(x >= REC_SAT) return (long long)1 << 62;
  if(x <= -REC_SAT) return -((long long)1 << 62);
  return (nan_side < 0) ? -((long long)1 << 62) : ((long long)1 << 62);
}
static void __attribute__((noinline, noreturn)) rec_range_fatal(int n, double top){
  fflush(stdout);
  fprintf(stderr,"\nenum_q: level %d candidate range top %.6g is not below 2^62; the range cannot be listed, no result (exit 3)\n", n, top);
  exit(3);
}
static inline long long rec_top(int n, double x){           // (long long)x for the top of the range
  if(__builtin_expect(!(x < (double)REC_SAT), 0)){
    if(x == x && n <= npre && ehi[n] > 0 && ehi[n] < ((long long)1 << 62) - 1) return ehi[n] + 1;
    rec_range_fatal(n, x);
  }
  return rec_ll((long double)x, 1);
}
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
  if(a14x_on) a14x_level_reset(n, roots);                      // a new prefix: no certificate of a sibling survives
  if(__builtin_expect(pm_on && mode != MODE_RAW && vb_on, 0)) pm_parent_begin(n);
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
    Emax=rec_top(n, ceil(high*L-1e-7))-1;
    Emin=fmax(Emin,rec_ll(floor(low*L+1e-7), -1)+1);
  } else {    // c=-e_n in (low,high) => e_n in (-high,-low)
    Emax=rec_top(n, ceil(-low*L-1e-7))-1;
    Emin=fmax(Emin,rec_ll(floor(-high*L+1e-7), -1)+1);
  }
  if(a14x_on && a14x_range(n, roots, hv, &Emin, &Emax)) return;
  if(n<=npre){ if(Emin<elo[n])Emin=elo[n]; if(ehi[n]&&Emax>ehi[n])Emax=ehi[n]; }
  if(n==t && Emin < (long long)node_q0_floor) Emin = (long long)node_q0_floor;
  // MUSE #1: if Phi_3 charged CK forced Q(1)=0 on this E_1 subtree, E_t is uniquely fixed!
  if(n==t && force_q1_zero && Emax >= Emin){
    long long s = L, et_req = 0; int s_ovf = 0;
    for(int j=1;j<t;j++) s_ovf |= (j&1) ? __builtin_sub_overflow(s, E_[j], &s) : __builtin_add_overflow(s, E_[j], &s);
    s_ovf |= (t&1) ? 0 : __builtin_sub_overflow(0LL, s, &et_req);
    if(t&1) et_req = s;
    if(__builtin_expect(!s_ovf, 1)){
      if(et_req < Emin || et_req > Emax) return;
      Emin = Emax = et_req;
    } else rec_sat_hits++;                                   // the forced value is unknown: the whole range is kept
  }

  double req0 = node_q0_floor / L - 1e-9;
  double req4 = node_q4_floor / L - 1e-9;
  double req_A1 = a1b0_alive_on ? (cur_qfA / L - 1e-9) : req0;
  double req_B0 = a1b0_alive_on ? (2.0 / L - 1e-9) : req0;

  // v0.4: exact moment base values for this node and necessary E-interval from the energy LP
  int vb_use = 0; __int128 vb_azb = 0, vb_sb = 0; long double nd_cb = 0.0L, nd_sl = 0.0L;
  int ck_have_alt = 0; long long ck_elo[2] = {1, 1}, ck_ehi[2] = {0, 0};
  if(vb_on && mode!=MODE_RAW && n>=2 && Emax>=Emin){
    vb_use = vb_prepare(n, Emax, &vb_azb, &vb_sb);
    if(vb_use){
      if(a1b0_alive_on){
        double alt_lo[2], alt_hi[2];
        int prev_mask = node_mask;
        if(!ck_c_interval_a1b0(n, &node_mask, alt_lo, alt_hi) && __builtin_expect(!en_exact_on,1)){ ck_range_cut += (Emax - Emin + 1); return; }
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
          long long lo_a = rec_ll(ceil(ea - tol), -1), hi_a = rec_ll(floor(eb + tol), 1);
          if(lo_a > Emax || hi_a < Emin || lo_a > hi_a){ node_mask &= ~(1 << a); continue; }
          ck_elo[a] = lo_a; ck_ehi[a] = hi_a;
          if(lo_a < e_lo) e_lo = lo_a;
          if(hi_a > e_hi) e_hi = hi_a;
        }
        if(__builtin_expect(en_exact_on,0)) en_range_mask(n, prev_mask, &node_mask, Emin, Emax, ck_elo, ck_ehi, &e_lo, &e_hi);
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
        double clo = 0.0, chi = 0.0;
        int ci_ok = ck_c_interval(n, &clo, &chi);
        if(!ci_ok && __builtin_expect(!en_exact_on,1)){ ck_range_cut += (Emax - Emin + 1); return; }
        // c_n(E) = cb - sgn (n/L) E,  sgn = (-1)^n
        nd_cb = i128_ld(vb_sb) / ipowL_ld_[n];
        nd_sl = (long double)n / (long double)L;
        double cb = (double)nd_cb;
        double sl = (double)n / L;
        double ea, eb;
        if(n&1){ ea = (clo - cb)/sl; eb = (chi - cb)/sl; }   // c = cb + sl E
        else   { ea = (cb - chi)/sl; eb = (cb - clo)/sl; }   // c = cb - sl E
        double tol = 1e-6 * (1.0 + fabs(ea) + fabs(eb));
        long long e_lo = rec_ll(ceil(ea - tol), -1), e_hi = rec_ll(floor(eb + tol), 1);
        if(__builtin_expect(en_exact_on,0)){
          if(!ci_ok){ e_lo = Emax + 1; e_hi = Emin - 1; }
          en_range_mode(n, Emin, Emax, &e_lo, &e_hi);
          if(!ci_ok && e_lo > e_hi){ ck_range_cut += (Emax - Emin + 1); return; }
        }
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
    for(int i=0;i<n;i++){
      __int128 tw = ibinom_[t-i][n-i] * ipow4_[n-i] * (__int128)E_[i];
      if(i&1) ew_base -= tw; else ew_base += tw;
      __int128 tu = ibinom_[t-i][n-i] * ipow2_[n-i] * (__int128)E_[i];
      if(i&1) au_base -= tu; else au_base += tu;
    }
    if(n & 1) au_base = -au_base; // so AU_[n] = au_base + E for both parities!
    // Pre-loop interval tightening: ew_int >= 1 and Ewn <= Ewn1^2/Ewn2 + 1e-12
    long double ew_max_ld = (long double)L * (long double)binom_[t][n] * ((long double)(Ewn1_nd * Ewn1_nd / Ewn2_nd) + 1e-9L);
    long double ewb_ld = i128_ld(ew_base);
    if(n & 1){ // ew_int = ew_base - E in [1, ew_max] => E in [ew_base - ew_max, ew_base - 1]
      long double lo_d = ewb_ld - ew_max_ld, hi_d = ewb_ld - 1.0L;
      if(lo_d > (long double)Emin) Emin = rec_ll(ceill(lo_d - 1.0L), -1);
      if(hi_d < (long double)Emax) Emax = rec_ll(floorl(hi_d + 1.0L), 1);
    } else {   // ew_int = ew_base + E in [1, ew_max] => E in [1 - ew_base, ew_max - ew_base]
      long double lo_d = 1.0L - ewb_ld, hi_d = ew_max_ld - ewb_ld;
      if(lo_d > (long double)Emin) Emin = rec_ll(ceill(lo_d - 1.0L), -1);
      if(hi_d < (long double)Emax) Emax = rec_ll(floorl(hi_d + 1.0L), 1);
    }
    if(n >= 3 && Emax >= Emin){
      long double aub_ld = i128_ld(au_base);
      long double umag_ld = (long double)L * ((long double)u_mag_[n] + 1e-5L);
      long double lo_u = -umag_ld - aub_ld, hi_u = umag_ld - aub_ld;
      if(lo_u > (long double)Emin) Emin = rec_ll(ceill(lo_u - 1.0L), -1);
      if(hi_u < (long double)Emax) Emax = rec_ll(floorl(hi_u + 1.0L), 1);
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
        if(lo_p2 > (long double)Emin) Emin = rec_ll(ceill(lo_p2 - 1.0L), -1);
        // ph4_base + sgn*(au_base + E)/scale + u_tail_[n] >= req4
        long double rhs4 = ((long double)(req4 - ph4_base - u_tail_[n]) - 1e-7L) * scale;
        if(n & 1){
          long double hi_p4 = -rhs4 - aub_ld;
          if(hi_p4 < (long double)Emax) Emax = rec_ll(floorl(hi_p4 + 1.0L), 1);
        } else {
          long double lo_p4 = rhs4 - aub_ld;
          if(lo_p4 > (long double)Emin) Emin = rec_ll(ceill(lo_p4 - 1.0L), -1);
        }
      }
    }
    if(Emax < Emin) return;
  }

  // Section 7: parent-level determinant threshold window (b_*) ahead of sibling loop
  if(__builtin_expect(pm_on && mode != MODE_RAW && vb_use && !smode, 0)){
    if(pm_parent_det_window(n, a1b0_alive_on ? &node_mask : NULL, &Emin, &Emax)) return;
    if(a1b0_alive_on && node_mask == 0) return;
  }

  // v0.5: per-node tail-penalty preparation (A_n = azb + (-1)^n E, centred at E = Emin)
  long long tp_E0 = Emin; int tp_nv = 0, tp_vars[2], tp_vA[2], tp_vD[2], tp_bit[2] = {0, 0};
  double tp_req[2] = {-1e300, -1e300};
  tp_ready_[n] = 0;
  ep_ready_[n] = 0;
  lat_ready_[n] = 0;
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
    tp_node_prepare(n, x0, tp_nv, tp_vars);
    for(int v=0;v<tp_nv;v++){
      tp_req[v] = -1e300;
      for(int a=0;a<ci_nalt;a++) if(ci_v_[a][0]==tp_vars[v]) tp_req[v] = ci_req_[a][0];
    }
    if(__builtin_expect(pm_on && tp_ready_[n], 0)){
      pm_rows_ensure(n, tp_E0, x0);
      if(pm_parent_res_window(n, tp_nv, tp_vA, tp_vD, a1b0_alive_on ? tp_bit : NULL,
                              a1b0_alive_on ? &node_mask : NULL, &Emin, &Emax)) return;
      if(a1b0_alive_on && node_mask == 0) return;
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
    if(__builtin_expect(pm_on && mode != MODE_RAW && vb_on, 0)){
      pm_child_begin(n, E);
      if(pm_fr_[n].ch.mom_dead) continue;
    }
    double c=((n%2==0)?1.0:-1.0)*((double)E/L);
    double Ewn=0.0;

    // v0.5 early tail test (before any per-candidate work): necessary condition
    //   const + s_{n-1} + kappa_n (c_n + off)^2 - tail_penalty(X) >= req0   for some variant.
    double tp_p[4][2]; int tp_has_p = 0;
    long double tp_X = 0.0L, tp_cn_ld = 0.0L; double tp_cn = 0.0;
    if(tp_ready_[n]){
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
        if(vdead && __builtin_expect(en_exact_on,0)){
          if(__builtin_expect(pm_on,0)){
            pm_proposed_cnt++;
            if(pm_tail_case_dead(n, v, tp_vA[v], tp_vD[v], 0)){ pm_fast_dead_cnt++; }
            else { pm_exact_called_cnt++; if(en_tail_ok(n, v, tp_vA[v], tp_vD[v])){ pm_exact_dead_cnt++; pm_reference_gap_cnt++; } else { pm_keep_cnt++; vdead = 0; } }
          } else if(!en_tail_ok(n, v, tp_vA[v], tp_vD[v])) vdead = 0;
        }
        if(vdead){ if(a1b0_alive_on) cm &= ~tp_bit[v]; }
        else dead = 0;
      }
      tp_has_p = 1;
      if(dead){ tp_prunes++; continue; }
      // Astra Round-2.5 endpoint-first 1D integer + B1 parity-penalty cut (u = t-n in {2,3,4})
      // Under ENUM_Q_ELBOWROOM_MARGINS=1 (pm_on), run the certified substitution + completed-squares check.
      // Under legacy ENUM_Q_LAT_EXACT=1 alone, skip and count lat_exact_ep_refuse.
      if(ep_ready_[n] && __builtin_expect(pm_on,0)){
        if(pm_ep_check(n, E)){ ep_prunes++; continue; }
      }
      else if(ep_ready_[n] && __builtin_expect(lat_exact_on,0)) lat_exact_ep_refuse++;
      else if(ep_ready_[n]){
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
        else if(nact > 0 && (bhi - blo) <= 512){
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
      __int128 ew_int = ew_base + ((n&1) ? -(__int128)E : (__int128)E);
      if(ew_int < 1) continue;
      if(a1b0_alive_on){
        if(n == t && (cm & ALIVE_B0) && (ew_int & 1)){
          cm &= ~ALIVE_B0;
          if(cm == 0){ a1b0_par_b0_cuts++; continue; }
        }
      } else if(n==t && par_B0 && (ew_int & 1)) continue;
      EW_[n] = ew_int;
      Ewn = (double)ew_int * inv_L_binom;
      if(Ewn > ewn_cap) continue;
      double Q4_max = (n<t) ? (L * Ewn * pow_int(Ewn * inv_Ewn1, t - n)) : ((double)ew_int);
      if(a1b0_alive_on){
        if((cm & ALIVE_A1) && Q4_max < cur_qfA - 1e-12) cm &= ~ALIVE_A1;
        if((cm & ALIVE_B0) && Q4_max < 2.0 - 1e-12)     cm &= ~ALIVE_B0;
        if(cm == 0) continue;
      } else {
        if(Q4_max < cur_q4_floor - 1e-12) continue;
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
      if(vb_use){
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
          int cm_ck = cm;
          int ck_dead = vb_ck_a1b0_alive(n, Q0_max, Q4_max, &cm, &ck0, &ck1, &lbA_ck, &lbB_ck);
          if(__builtin_expect(en_exact_on,0) && cm != cm_ck) ck_dead = en_mask_fix(n, cm_ck, &cm, &ck0, &ck1);
          if(ck_dead){ vb_prunes++; continue; }
          if(cpa_on && cpa_cut(n)) continue;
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
              if(vdead && __builtin_expect(en_exact_on,0)){
                if(__builtin_expect(pm_on,0)){
                  pm_proposed_cnt++;
                  if(pm_tail_case_dead(n, v, ia, dl, 1)){ pm_fast_dead_cnt++; }
                  else { pm_exact_called_cnt++; if(en_tail_ok(n, v, ia, dl)){ pm_exact_dead_cnt++; pm_reference_gap_cnt++; } else { pm_keep_cnt++; vdead = 0; } }
                } else if(!en_tail_ok(n, v, ia, dl)) vdead = 0;
              }
              if(vdead) cm &= ~tp_bit[v];
              else dead = 0;
            }
            if(dead){ tp_prunes++; continue; }
          }
          if(tp_ready_[n] && lat_ready_[n] && lat_prune(n, tp_nv, tp_vars, tp_req, tp_p, tp_X, (double)vb_c_[n], tp_cn_ld, &cm, tp_bit)) continue;
          if(vb_levinson(n)){ vb_infeasible++; continue; }
          if(tz_ok_[n]){
            int cm_tp = cm;
            int tp_dead = vb_toep_a1b0_alive(n, Q0_max, Q4_max, ck0, ck1, lbA_ck, lbB_ck, toep_gate * cur_F0, &cm);
            if(__builtin_expect(a6_pt_on,0) && cm != cm_tp) tp_dead = a6_toep_mask_fix(n, cm_tp, &cm, Q0_max, Q4_max);
            if(tp_dead){ vb_prunes++; continue; }
          }
          if(astra_on && n >= astra_min_n && n < t){
            if(astra_mode_prune(n, Q0_max, Q4_max, ck0, ck1, &cm)){ astra_prunes++; continue; }
          }
          if(n <= t - 3) hz_extend(n); else hz_ok_[n] = 0;
        } else {
          if(mode==MODE_A1 || mode==MODE_B1 || mode==MODE_A1B0){ cur_logQ0 = log(Q0_max); have_logQ0 = 1; }
          if(mode==MODE_A0 || mode==MODE_A1 || mode==MODE_A1B0){ cur_logQ4 = log(Q4_max); have_logQ4 = 1; }
          double ck0, ck1;
          double lb_ck = vb_ck_mode_lb(n, Q0_max, Q4_max, &ck0, &ck1);
          if(lb_ck > cur_F0 * (1.0 + 1e-6) && (__builtin_expect(!en_exact_on,1) || en_mode_ok(n, &ck0, &ck1))){ vb_prunes++; continue; }
          if(cpp_on) cpp_step(n);
          if(cpa_on && cpa_cut(n)) continue;
          if(cp_mode){
            double sh_t0 = (samp_on && samp_pass==0 && (samp_shadow_mask>>SH_CUBE & 1)) ? mono_now() : 0.0;
            int cp_dead = __builtin_expect(pm_on,0) ? pm_cp_step(n) : cp_cut(n);
            if(sh_t0){
              samp_eval_ns[SH_CUBE] += (long long)((mono_now()-sh_t0)*1e9);
              samp_eval_calls[SH_CUBE]++;
              if(n<t && cp_mask[n]==0) cand_hits |= 1<<SH_CUBE;
            }
            if(cp_dead) continue;
          }
          if(ed_mode){
            double sh_t0 = (samp_on && samp_pass==0 && (samp_shadow_mask>>SH_ED & 1)) ? mono_now() : 0.0;
            long long ed_before = ed_hits[n];
            int ed_dead = __builtin_expect(pm_on,0) ? pm_ed_check(n) : ed_cut(n);
            if(sh_t0){
              samp_eval_ns[SH_ED] += (long long)((mono_now()-sh_t0)*1e9);
              samp_eval_calls[SH_ED]++;
              if(ed_hits[n] > ed_before) cand_hits |= 1<<SH_ED;
            }
            if(ed_dead) continue;
          }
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
              if(vdead && __builtin_expect(en_exact_on,0)){
                if(__builtin_expect(pm_on,0)){
                  pm_proposed_cnt++;
                  if(pm_tail_case_dead(n, v, ia, dl, 1)){ pm_fast_dead_cnt++; }
                  else { pm_exact_called_cnt++; if(en_tail_ok(n, v, ia, dl)){ pm_exact_dead_cnt++; pm_reference_gap_cnt++; } else { pm_keep_cnt++; vdead = 0; } }
                } else if(!en_tail_ok(n, v, ia, dl)) vdead = 0;
              }
              if(!vdead) dead = 0;
            }
            if(dead){ tp_prunes++; continue; }
          }
          // PR #20 §1+§2: run sphere decoding + quadratic tail ONLY on candidates
          // that survived all cheap O(1) prunes (Q0/Q4, u-space, CK, ED, tail-whole)!
          if(tp_ready_[n] && lat_ready_[n] && lat_prune(n, tp_nv, tp_vars, tp_req, tp_p, tp_X, (double)vb_c_[n], tp_cn_ld, NULL, NULL)) continue;
          if(vb_levinson(n)){ vb_infeasible++; continue; }
          if(tz_ok_[n] && lb_ck >= toep_gate * cur_F0){
            double lb_tp = vb_toep_mode_lb(n, Q0_max, Q4_max, ck0, ck1);
            if(lb_tp > cur_F0 * (1.0 + 1e-6) && (__builtin_expect(!a6_pt_on,1) || a6_toep_mode_ok(n, Q0_max, Q4_max))){ vb_prunes++; continue; }
          }
          if(astra_on && n >= astra_min_n && n < t){
            if(astra_mode_prune(n, Q0_max, Q4_max, ck0, ck1, NULL)){ astra_prunes++; continue; }
          }
          if(n <= t - 3) hz_extend(n); else hz_ok_[n] = 0;
        }
      } else { vb_ok_[n] = 0; tz_ok_[n] = 0; hz_ok_[n] = 0; if(cpp_on) cpp_carry(n); if(cpa_on) cpa_carry(n); }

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
        if(!ok_leaf && a14x_on) ok_leaf = a14x_keep(n, E, A14X_LEAF);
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
    int a14x_brk = !ok;
    if(ok){
      if(rr[n-1]>=4.0-1e-10) ok=0;
      for(int i=1;i<n;i++) if(rr[i]-rr[i-1]<1e-8) ok=0;
    }
    if(!ok && a14x_on){
      int site = a14x_brk ? A14X_BRK : ((rr[n-1]>=4.0-1e-10) ? A14X_NEAR4 : A14X_GAP);
      if(a14x_keep(n, E, site)){ ok=1; if(a14x_brk) a14x_fix_rr(n, E, rr); }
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
        if(__builtin_expect(pm_on && mode != MODE_RAW && vb_on, 0)) pm_on_descent(n);
        rec(n,gnew,rr,cm);
      }
    }
  }
  } // samp_pass
}

#ifdef LEAF_DISC_SELFTEST
#define main enum_q_search_main      // the search driver stays compiled but unused; see the end of the file
#endif
#ifdef EQ_SELFTEST
// Test builds only (-DEQ_SELFTEST, for analysis/test_elbowroom_margins.py): `enum_q selftest` checks the outward
// step against nextafterl on edge and random bit patterns (prints STEP_BAD=<count>) and prints outward log
// enclosures of fixed and random arguments as hex floats, for an independent check with high precision.
static int eq_selftest(void){
  long long bad = 0; unsigned long long st = 88172645463325252ULL;
  unsigned short exs[] = {0,1,2,3,0x3fff,0x4000,0x7ffd,0x7ffe,0x7fff};
  unsigned long long ms[] = {0,1,2,0x7fffffffffffffffULL,0x8000000000000000ULL,0x8000000000000001ULL,0xfffffffffffffffeULL,~0ULL,0x4000000000000000ULL};
  for(long i=0;i<2000000+81*1;i++){
    a6_ldbits_t u; memset(&u, 0, sizeof u);
    if(i < 162){ int sg = (int)(i/81), e = (int)((i%81)/9), k = (int)(i%9);
      u.b.se = (unsigned short)(exs[e] | (sg<<15)); u.b.m = ms[k]; }
    else {
      st ^= st<<13; st ^= st>>7; st ^= st<<17; unsigned long long r = st;
      unsigned e = (i&1) ? (unsigned)((r>>40) % 0x7fff) : (unsigned)((r>>40) % 4);
      st ^= st<<13; st ^= st>>7; st ^= st<<17;
      u.b.se = (unsigned short)(e | (((r>>60)&1)<<15)); u.b.m = st;
      if(e) u.b.m |= 0x8000000000000000ULL; else u.b.m &= 0x7fffffffffffffffULL;
    }
    int hi = (u.b.m >> 63) & 1, ex = u.b.se & 0x7fff;
    if(ex != 0x7fff && ((ex == 0) == hi)) continue;              // not a valid encoding
    if(ex == 0x7fff && u.b.m != 0x8000000000000000ULL) continue; // NaN
    for(int up=0;up<2;up++){
      long double a = a6_step(u.x, up), b = nextafterl(u.x, up ? HUGE_VALL : -HUGE_VALL);
      if(!(a == b) || (a == 0.0L && signbit(a) != signbit(b))) bad++;
    }
  }
  printf("STEP_BAD=%lld\n", bad);
  L = 1; if(!a6x_init()){ printf("INIT_FAILED\n"); return 1; }
  long double args[] = {1.0L, 2.0L, 0.5L, 3.0L, 7.0L, 1.0L/3.0L, 1.0078125L, 1.015625L, 1.9921875L, 1.99999999L,
                        0.70710678L, 1.4142135L, 1e-300L, 1e300L, 1e-4900L, 1e4900L, 1e-4940L, LDBL_MAX, LDBL_MIN, 123456789.0L};
  for(int i=0;i<(int)(sizeof args/sizeof args[0]);i++){ iv_t r = iv_log_pt(args[i]); printf("LOG %La %La %La\n", args[i], r.lo, r.hi); }
  for(int j=0;j<128;j++){ long double p = 1.0L + (long double)j/128.0L;     // each anchor and both of its neighbours
    long double q[3] = {a6_dn(p), p, a6_up(p)};
    for(int k=0;k<3;k++){ if(!(q[k] > 0.0L)) continue; iv_t r = iv_log_pt(q[k]); printf("LOG %La %La %La\n", q[k], r.lo, r.hi); } }
  for(int i=0;i<400;i++){ st ^= st<<13; st ^= st>>7; st ^= st<<17;
    long double p = ldexpl((long double)(st | 0x8000000000000000ULL), (int)(st % 200) - 263);
    iv_t r = iv_log_pt(p); printf("LOG %La %La %La\n", p, r.lo, r.hi); }
  // Binary64 step & log selftest (pm_step_d vs nextafter, piv_log_pt enclosures)
  long long bad_d = 0;
  uint64_t dex[] = {0,1,2,3,0x3ff,0x400,0x7fd,0x7fe,0x7ff};
  uint64_t dms[] = {0,1,2,0x000ffffffffffffeULL,0x000fffffffffffffULL,0x0008000000000000ULL};
  for(long i=0; i<200000 + 108; i++){
    uint64_t bits = 0;
    if(i < 108){
      int sg = (int)(i / 54), e = (int)((i % 54) / 6), k = (int)(i % 6);
      bits = ((uint64_t)sg << 63) | (dex[e] << 52) | dms[k];
    } else {
      st ^= st<<13; st ^= st>>7; st ^= st<<17;
      uint64_t e = (i & 1) ? ((st >> 40) % 0x7ffULL) : ((st >> 40) % 4ULL);
      bits = ((st >> 63) << 63) | (e << 52) | (st & 0x000fffffffffffffULL);
    }
    if(((bits >> 52) & 0x7ffULL) == 0x7ffULL && (bits & 0x000fffffffffffffULL) != 0) continue; // NaN
    double x; memcpy(&x, &bits, sizeof x);
    for(int up=0; up<2; up++){
      double a = pm_step_d(x, up), b = nextafter(x, up ? HUGE_VAL : -HUGE_VAL);
      if(!(a == b) || (a == 0.0 && signbit(a) != signbit(b))) bad_d++;
    }
  }
  printf("PM_STEP_BAD=%lld\n", bad_d);
  double dargs[] = {1.0, 2.0, 0.5, 3.0, 7.0, 1.0/3.0, 1.0078125, 1.015625, 1.9921875, 1.99999999,
                    1e-300, 1e300, DBL_MAX, DBL_MIN, DBL_TRUE_MIN, 123456789.0};
  for(int i=0;i<(int)(sizeof dargs/sizeof dargs[0]);i++){ piv_t r = piv_log_pt(dargs[i]); printf("PLOG %a %a %a\n", dargs[i], r.lo, r.hi); }
  for(int j=0;j<128;j++){ double p = 1.0 + (double)j/128.0;
    double q[3] = {pm_dn(p), p, pm_up(p)};
    for(int k=0;k<3;k++){ if(!(q[k] > 0.0)) continue; piv_t r = piv_log_pt(q[k]); printf("PLOG %a %a %a\n", q[k], r.lo, r.hi); } }
  return (bad != 0) || (bad_d != 0);
}

static void eq_selftest_setup_pow(int Lv){
  ipowL_[0] = 1;
  for(int i=1; i<64; i++){
    long double nx = (long double)ipowL_[i-1] * (long double)Lv;
    ipowL_[i] = (ipowL_[i-1] != 0 && nx < 1e34L) ? (ipowL_[i-1] * (__int128)Lv) : 0;
  }
}

static int eq_selftest_pm(void){
  for(int i=0;i<64;i++){ ibinom_[i][0]=ibinom_[i][i]=1; for(int j=1;j<i;j++) ibinom_[i][j]=ibinom_[i-1][j-1]+ibinom_[i-1][j]; }
  ipow4_[0]=1; for(int i=1;i<60;i++) ipow4_[i] = ipow4_[i-1] * 4;

  // 1. Fixture (H3): production pm_tz_child(1, 0) on t=2, L=1 (N=4), c_1 = +-3 (E1=7, E1=1) -> B=4, b=7/4
  {
    t = 2; L = 1; mode = MODE_A0; trace_k = 0; vb_on = 1; ck_nb = 0; ck_nvar = 1;
    eq_selftest_setup_pow(L);
    if(!pm_init()){ printf("PM_INIT_FAILED\n"); return 1; }
    a6x_slice(100); pm_slice_begin(100);
    E_[0] = 1;
    pm_parent_begin(1);
    E_[1] = 7; pm_child_begin(1, 7); pm_tz_child(1, 0);     // c_1 = +3
    int ok = pm_fr_[1].tz_p[0].ok;
    double Bhi = pm_fr_[1].tz_p[0].B_hi;
    piv_t C0 = pm_fr_[1].tz_p[0].C0;
    int deadp = pm_fr_[1].ch.tz_dead[0];
    double bp = pm_fr_[1].ch.tz_b_ok[0] ? pm_fr_[1].ch.tz_b[0] : -1.0;
    E_[1] = 1; pm_child_begin(1, 1); pm_tz_child(1, 0);     // c_1 = -3
    int deadm = pm_fr_[1].ch.tz_dead[0];
    double bm = pm_fr_[1].ch.tz_b_ok[0] ? pm_fr_[1].ch.tz_b[0] : -1.0;
    printf("TZ1 ok=%d deadp=%d deadm=%d Bhi=%a C0lo=%a C0hi=%a bp=%a bm=%a\n",
           ok, deadp, deadm, Bhi, C0.lo, C0.hi, bp, bm);
  }
  // 2. Fixture: n=2, p=(2,1), m=(6,1,-2) -> B=34, C0=28, C=26
  {
    double p[2] = {2.0, 1.0}, Bhi = 0.0;
    piv_t m[2] = {piv_pt(6.0), piv_pt(1.0)}, C0;
    int ok = pm_tz_pair_eval(2, p, m, &Bhi, &C0);
    piv_t C = piv_add(C0, piv_pt(-2.0));
    printf("TZ2 ok=%d Bhi=%a C0lo=%a C0hi=%a Clo=%a Chi=%a\n", ok, Bhi, C0.lo, C0.hi, C.lo, C.hi);
  }
  // 3. Fixture: C straddling zero -> lower square 0
  {
    piv_t C = piv_mk(-1e-6, 2e-6);
    double a = piv_abs_lo(C);
    piv_t sq = piv_sqr(C);
    printf("TZ_STRADDLE a=%a sqlo=%a\n", a, sq.lo);
  }
  // 4. Fixture (H3): production pm_tz_child(1, 0) strict inequality test (a = Bhi-1ulp, Bhi, Bhi+1ulp)
  //    Note piv_add(0, mn) rounds lo down by 1 ulp, so mn = {Bhi, pm_up(Bhi), pm_up(pm_up(Bhi))}
  //    yields a = {pm_dn(Bhi), Bhi, pm_up(Bhi)} inside pm_tz_child!
  {
    t = 2; L = 1; mode = MODE_A0; trace_k = 0; vb_on = 1; ck_nb = 0; ck_nvar = 1;
    eq_selftest_setup_pow(L);
    if(!pm_init()){ printf("PM_INIT_FAILED\n"); return 1; }
    a6x_slice(100); pm_slice_begin(100);
    E_[0] = 1; pm_parent_begin(1); pm_tz_parent(1, 0);
    double Bhi = pm_fr_[1].tz_p[0].B_hi;
    double vals[3] = {Bhi, pm_up(Bhi), pm_up(pm_up(Bhi))};
    int dead[3] = {-1, -1, -1};
    for(int i=0; i<3; i++){
      E_[1] = 4; pm_child_begin(1, 4);
      pm_fr_[1].ch.c_n = piv_pt(vals[i]);
      pm_fr_[1].ch.mom_ok = 1;
      pm_fr_[1].ch.tz_done[0] = 0;
      pm_tz_child(1, 0);
      dead[i] = pm_fr_[1].ch.tz_dead[0];
    }
    printf("TZ_STRICT dn=%d eq=%d up=%d\n", dead[0], dead[1], dead[2]);
  }
  // 5. Fixture: A(z) = z^{2t} + 1 -> c_0 = N = 8, c_1..c_4 = 0 -> Delta = N^N = 8^8 = 16777216
  {
    t = 4; L = 3; mode = MODE_B1; trace_k = 2; vb_on = 1; ck_nb = 0; ck_nvar = 1;
    eq_selftest_setup_pow(L);
    if(!pm_init()){ printf("PM_INIT_FAILED\n"); return 1; }
    int N = 2*t;
    pm_norm_t P = pm_norm_d((double)N);
    double p[PM_MAXN] = {0};
    piv_t m[PM_MAXN]; m[0] = piv_pt((double)N); for(int i=1;i<PM_MAXN;i++) m[i] = piv_pt(0.0);
    double bp = (double)N;
    for(int j=1; j<=4; j++){
      for(int i=0;i<j-1;i++) p[i] = 0.0;
      p[j-1] = 1.0;
      double Bhi = 0.0; piv_t C0;
      pm_tz_pair_eval(j, p, m, &Bhi, &C0);
      double a = piv_abs_lo(piv_add(C0, m[j]));
      double bn = pm_up(Bhi - pm_dn(pm_dn(a*a) / Bhi));
      if(bn > bp) bn = bp;
      P = pm_norm_mul_up(P, pm_norm_d(bn)); bp = bn;
    }
    pm_norm_t det = pm_norm_mul_up(P, pm_norm_pow_up(pm_norm_d(bp), N - 4 - 1));
    double det_d = ldexp(det.m, det.e);
    printf("TZ_UNITY det=%a exact=%a\n", det_d, (double)(1LL << 24));
  }
  // 6. Fixture: Augmented vs plain determinant on asymmetric Q(y) = (y-1)(y-2)(2y-7) = 2y^3 - 13y^2 + 25y - 14
  //    (t=3, L=2, E1=13, E2=25, E3=14): U/L = 7, V/L = 3 (distinct -> detects odd-sign flip and factor 4!)
  {
    t = 3; L = 2; mode = MODE_A1B0; trace_k = 0; vb_on = 1; ck_nb = 0; ck_nvar = 1;
    eq_selftest_setup_pow(L);
    if(!pm_init()){ printf("PM_INIT_FAILED\n"); return 1; }
    a6x_slice(100);
    pm_slice_begin(100);
    E_[0] = 2; E_[1] = 13; E_[2] = 25; E_[3] = 14;
    double b1_save[4] = {-1.0, -1.0, -1.0, -1.0};
    for(int d=1; d<=3; d++){
      pm_parent_begin(d);
      pm_child_begin(d, E_[d]);
      for(int meas=0; meas<4; meas++) pm_tz_child(d, meas);
      if(d == 1) for(int meas=0; meas<4; meas++) b1_save[meas] = pm_fr_[1].ch.tz_b[meas];
      if(d < 3) pm_on_descent(d);
    }
    pm_child_t *ch = &pm_fr_[3].ch;
    for(int meas=0; meas<4; meas++){
      double det_d = ch->tz_det[meas].ok ? ldexp(ch->tz_det[meas].m, ch->tz_det[meas].e) : -1.0;
      printf("TZ_AUG meas=%d dead=%d b1=%a det=%a\n", meas, ch->tz_dead[meas], b1_save[meas], det_d);
    }
  }
  // 7. Fixture (H3): Production pm_dual_pen_lo, pm_factor_parent, and pm_lat_case_dead on exact tail systems.
  {
    // 7a. pm_dual_pen_lo: r_3 = 1 + y with y in [-1, 1] -> zero possible loss (column correction mandatory!)
    t = 3; L = 1; mode = MODE_A0; trace_k = 0; vb_on = 1; ck_nb = 1; ck_M_[0] = 6; ck_nvar = 1;
    tp_nm = 1; tp_mem_[0] = 0;
    eq_selftest_setup_pow(L);
    if(!pm_init()){ printf("PM_INIT_FAILED\n"); return 1; }
    a6x_slice(100); pm_slice_begin(100);
    a6_mem_[0].ok = 1;
    for(int k=0; k<64; k++) a6_mem_[0].w_lo[k] = 0.0;
    a6_mem_[0].w_lo[3] = 1.0;
    pm_frame_t *fr = &pm_fr_[2];
    memset(fr, 0, sizeof *fr);
    fr->active = 1; fr->n = 2; fr->slice_id = pm_slice_seq_; fr->frame_id = ++pm_frame_seq_;
    fr->cfg_t = t; fr->cfg_L = L; fr->cfg_mode = mode; fr->cfg_trace = trace_k;
    fr->parent_ok = 1; fr->rows_built = 1; fr->rows_ok = 1;
    fr->tail_x0 = 0; fr->tail_Bhi[0] = 1.0;
    fr->tail_R.kok = 3; fr->tail_R.base[3] = 1; fr->tail_R.g[3][0] = 0; fr->tail_R.g[3][1] = 1;
    a6t_rec_t *tr = &a6t_[2][0][0];
    memset(tr, 0, sizeof *tr);
    tr->have = 1; tr->nr = 1; tr->k[0] = 3; tr->x0 = 0; tr->lb[0] = 1.0; tr->lg[0] = 0.0;
    E_[2] = 0; fr->ch.valid = 1; fr->ch.E = 0; fr->ch.mom_ok = 1; fr->ch.A_n = 0;
    double pen = 0.0;
    int has_pen = pm_dual_pen_lo(2, 0, 0, 0, 0, &pen);
    printf("TAIL_DUAL_BOX has=%d pen=%a\n", has_pen, pen);

    // 7b. Production pm_factor_parent & pm_lat_case_dead on r = (1+y, 1-y), unit weights -> d0=2, r02=0, q0=2,
    //     and with slack S = 2.5 (between q0=2 and 2*q0=4), y=0 survives pm_lat_case_dead (lat_dead=0)!
    a6_mem_[0].w_lo[3] = 1.0; a6_mem_[0].w_lo[4] = 1.0; a6_mem_[0].w_lo[5] = 0.0;
    a6_mem_[0].c_hi_d[0][0] = 2.5;
    fr->tail_Bhi[0] = 2.0;
    fr->tail_R.kok = 4;
    fr->tail_R.base[3] = 1; fr->tail_R.g[3][0] = 0; fr->tail_R.g[3][1] = 1;
    fr->tail_R.base[4] = 1; fr->tail_R.g[4][0] = 0; fr->tail_R.g[4][1] = -1;
    fr->fac_p[0][0].built = 0;
    pm_factor_parent(2, 0, 0, 0, 0);
    pm_fac_p_t *fc = &fr->fac_p[0][0];
    tr->have = 0;                                           // disable dual so pm_lat_case_dead tests T0 = S - q_lo
    fr->A_par[0] = 1; fr->S_par[0] = 6; fr->A_par[1] = 0; fr->S_par[1] = 0;
    fr->ch.A_n = 0; fr->ch.S_n = 0;
    fr->ch.tp_bank_done[0] = 1; fr->ch.bank_done[0] = 1;
    fr->ch.loss_ok[0][0] = 1; fr->ch.loss[0][0] = 0.0;
    fr->ch.q_done = 1; fr->ch.req_dead[0][0] = 0; fr->ch.req_lo[0][0] = 0.0;
    int lat_dead = pm_lat_case_dead(2, 0, 0, 0);
    printf("TAIL_FAC_MIN2 ok=%d d0lo=%a d0hi=%a r02lo=%a r02hi=%a q0lo=%a q0hi=%a lat_dead=%d\n",
           fc->ok, fc->d[0].lo, fc->d[0].hi, fc->R[0][2].lo, fc->R[0][2].hi,
           fc->q0.lo, fc->q0.hi, lat_dead);

    // 7c. Production pm_factor_parent on duplicate columns G = [[1, 1], [2, 2]] -> rank fail (fc->ok == 0)!
    t = 4; L = 1; mode = MODE_A0; trace_k = 0; vb_on = 1; ck_nb = 1; ck_M_[0] = 8; ck_nvar = 1;
    tp_nm = 1; tp_mem_[0] = 0;
    eq_selftest_setup_pow(L);
    if(!pm_init()){ printf("PM_INIT_FAILED\n"); return 1; }
    a6_mem_[0].ok = 1;
    for(int k=0; k<64; k++) a6_mem_[0].w_lo[k] = 0.0;
    a6_mem_[0].w_lo[3] = 1.0; a6_mem_[0].w_lo[4] = 1.0;
    fr = &pm_fr_[2]; memset(fr, 0, sizeof *fr);
    fr->n = 2; fr->rows_built = 1; fr->rows_ok = 1; fr->tail_x0 = 0;
    fr->tail_R.kok = 4;
    fr->tail_R.base[3] = 1; fr->tail_R.g[3][0] = 0; fr->tail_R.g[3][1] = 1; fr->tail_R.g[3][2] = 1;
    fr->tail_R.base[4] = 1; fr->tail_R.g[4][0] = 0; fr->tail_R.g[4][1] = 2; fr->tail_R.g[4][2] = 2;
    long long rf0 = pm_rank_fail_cnt;
    pm_factor_parent(2, 0, 0, 0, 0);
    printf("TAIL_RANK_FAIL ok=%d rf_inc=%lld\n", fr->fac_p[0][0].ok, pm_rank_fail_cnt - rf0);
  }
  // 8. Fixture (M3): B1 forcing (full mu log L + -(b^2/4) log 3) and B1 cube-pair (f=0, 1) exact constants
  {
    t = 13; L = 4; mode = MODE_B1; trace_k = 2; vb_on = 1; ck_nb = 1; ck_M_[0] = 2*t; ck_nvar = 2;
    eq_selftest_setup_pow(L);
    if(!pm_init()){ printf("PM_INIT_FAILED\n"); return 1; }
    // E1 = 72 at t=13, L=4: WITH the proved -(b^2/4) log 3 cross term, E1=72 IS forced (f72=1);
    long long E1 = 72;
    long long a1 = 2LL*t*L - E1 + L;
    long long f0num = 2*a1 - 2LL*trace_k*L - (long long)L*L;
    a6x_slice(f0num);
    pm_slice_begin(f0num);
    E_[0] = L; E_[1] = E1;
    ed_ready = 1;
    pm_parent_begin(1);
    pm_child_begin(1, E1);
    int force_72 = pm_force_check();
    // E1 = 74 at t=13, L=4: smaller |c_1| -> NOT forced (f74=0)
    E1 = 74; a1 = 2LL*t*L - E1 + L; f0num = 2*a1 - 2LL*trace_k*L - (long long)L*L;
    a6x_slice(f0num); pm_slice_begin(f0num); E_[1] = E1;
    pm_parent_begin(1); pm_child_begin(1, E1);
    int force_74 = pm_force_check();
    iv_t c0, c1;
    pm_b1_const_iv(0, 10.0, 28.0, &c0);
    pm_b1_const_iv(1, 12.0, 20.0, &c1);
    printf("B1_FORCE f72=%d f74=%d c0lo=%La c0hi=%La c1lo=%La c1hi=%La\n",
           force_72, force_74, c0.lo, c0.hi, c1.lo, c1.hi);
  }
  // 9. Fixture (H1): Stale bank loss must never leak across a mom_ok=0 level to a mom_ok=1 child
  long long stale_unset_d = 0, am_guard_d = 0;
  {
    t = 4; L = 2; mode = MODE_B1; trace_k = 0; vb_on = 1; ck_nb = 1; ck_M_[0] = 8; ck_nvar = 2;
    tp_nm = 1; tp_mem_[0] = 0;
    eq_selftest_setup_pow(L);
    if(!pm_init()){ printf("PM_INIT_FAILED\n"); return 1; }
    a6x_slice(100); pm_slice_begin(100);
    E_[0] = L; E_[1] = 10;
    pm_parent_begin(1); pm_child_begin(1, 10);
    pm_ensure_bank(&pm_fr_[1], 0); pm_ensure_bank(&pm_fr_[1], 1); pm_ensure_b1_sums(&pm_fr_[1]);
    int l1_valid = pm_fr_[1].ch.loss_ok[0][0] & pm_fr_[1].ch.loss_ok[1][0];
    long long unset_0 = pm_unset_cnt;
    // Overwrite level 1 with mom_ok = 0: pm_child_begin + pm_ensure_bank must clear loss_ok!
    E_[1] = 11; pm_fr_[1].has_mom_base = 0;
    pm_child_begin(1, 11);
    pm_ensure_bank(&pm_fr_[1], 0); pm_ensure_bank(&pm_fr_[1], 1); pm_ensure_b1_sums(&pm_fr_[1]);
    int l1_bad = pm_fr_[1].ch.loss_ok[0][0] | pm_fr_[1].ch.loss_ok[1][0] | pm_fr_[1].ch.mom_ok;
    // Descend to level 2 with mom_ok = 1 while level 1 has mom_ok = 0
    E_[2] = 2;
    pm_parent_begin(2);
    pm_fr_[2].has_mom_base = 1; pm_fr_[2].A_par[0] = L; pm_fr_[2].S_par[0] = 2*t;
    pm_fr_[2].A_par[1] = 0; pm_fr_[2].S_par[1] = 0; pm_fr_[2].azb = 0; pm_fr_[2].sb = 0;
    pm_child_begin(2, 2);
    int l2_mom = pm_fr_[2].ch.mom_ok;
    pm_ensure_tp_bank(&pm_fr_[2], 0);
    pm_ensure_bank(&pm_fr_[2], 0); pm_ensure_bank(&pm_fr_[2], 1); pm_ensure_b1_sums(&pm_fr_[2]);
    int l2_loss = pm_fr_[2].ch.loss_ok[0][0] | pm_fr_[2].ch.loss_ok[1][0];
    int l2_hasU = pm_fr_[2].ch.has_U[0] | pm_fr_[2].ch.has_U[1];
    int l2_b1 = pm_fr_[2].ch.b1_sums_ok;
    // Also inject dirty anc loss_ok=1 while anc->ch.mom_ok==0 to test reader guards directly!
    pm_fr_[1].ch.loss_ok[0][0] = 1; pm_fr_[1].ch.loss[0][0] = 999.0;
    pm_fr_[2].ch.tp_bank_done[0] = 0; pm_fr_[2].ch.bank_done[0] = 0;
    pm_ensure_tp_bank(&pm_fr_[2], 0);
    int l2_tp_g = pm_fr_[2].ch.loss_ok[0][0];
    pm_ensure_bank(&pm_fr_[2], 0);
    int l2_bk_g = pm_fr_[2].ch.loss_ok[0][0];
    stale_unset_d = pm_unset_cnt - unset_0;
    printf("STALE_LOSS l1_valid=%d l1_bad=%d l2_mom=%d l2_loss=%d l2_hasU=%d l2_b1=%d l2_tp_g=%d l2_bk_g=%d\n",
           l1_valid, l1_bad, l2_mom, l2_loss, l2_hasU, l2_b1, l2_tp_g, l2_bk_g);
  }
  // 10. Fixture (H1/H2/M3): Real planted Pisot units (verified by exact Schur-Cohn)
  //     fed directly through pm_force_check, pm_ed_check, pm_cp_step, pm_b1_direct_ld, pm_ep_check, pm_am_replay.
  {
    typedef struct {
      const char *name; int t_, L_, tk_, f_, mode_; long long E[18];
    } planted_t;
    static const planted_t units[] = {
      // B1 t=13 L=4 trace_k=-3 Q(1)=-7 (f=0, odd t, odd m=107, inside cp_mode gate)
      {"B1_F0_T13", 13, 4, -3, 0, MODE_B1,
       {4, 107, 1273, 8877, 40250, 124431, 267444, 400044, 410176, 278850, 118547, 28483, 3198, 107}},
      // B1 t=13 L=4 trace_k=-4 Q(1)=-8 (f=0, odd t, even m=108, P(z)=z^29 - 4z^28 - 1, inside cp_mode gate)
      {"B1_F0_T13_Z29", 13, 4, -4, 0, MODE_B1,
       {4, 108, 1296, 9108, 41580, 129276, 279072, 418608, 429624, 291720, 123552, 29484, 3276, 108}},
      // B1 t=15 L=6 trace_k=-6 Q(1)=0 (genuine f=1 Pisot unit P(z)=z^33 - 6z^32 - 3z^3 - 1, inside cp_mode gate)
      {"B1_F1_T15", 15, 6, -6, 1, MODE_B1,
       {6, 186, 2607, 21843, 121872, 477411, 1348809, 2779263, 4174452, 4519416, 3446274, 1780818, 585936, 110649, 9897, 267}},
      // B1 t=6 L=2 trace_k=-2 Q(1)=5 (f=0, even t, even m=6)
      {"B1_F0_T6", 6, 2, -2, 0, MODE_B1,
       {2, 25, 118, 259, 260, 97, 6}},
      // A1 t=6 L=1 trace_k=1 Q(1)=0 (exact trace -1 degree-16 Pisot unit P_1; Q(1)=0 -> f=1)
      {"A1_T6_K1", 6, 1, 1, 1, MODE_A1,
       {1, 9, 30, 46, 33, 10, 1}},
    };
    for(size_t ui=0; ui<sizeof(units)/sizeof(units[0]); ui++){
      const planted_t *u = &units[ui];
      t = u->t_; L = u->L_; mode = u->mode_; vb_on = 1;
      ck_nb = 1; ck_M_[0] = 2*t; ck_nvar = 2; tp_nm = 1; tp_mem_[0] = 0;
      long long q1 = 0;
      for(int j=0; j<=t; j++) q1 += (j & 1) ? -u->E[j] : u->E[j];
      int f_derived = (q1 == 0);
      int f_ok = (f_derived == u->f_);
      eq_selftest_setup_pow(L);
      if(!pm_init()){ printf("PM_INIT_FAILED\n"); return 1; }
      int is_A = (mode == MODE_A1 || mode == MODE_A0 || mode == MODE_A1B0);
      int is_dl = (mode == MODE_B1 || mode == MODE_A1);
      long long a1 = 2LL*t*L - u->E[1] + (is_dl ? L : 0);
      long long f0num = 2*a1 - 2LL*(u->tk_ + is_A)*L - (long long)L*L;
      // Install real F0 for this unit's actual trace; set trace_k=2 only to open B1 bookends/cube-pair gates
      trace_k = (mode == MODE_B1) ? 2 : u->tk_;
      a6x_slice(f0num);
      pm_slice_begin(f0num);
      ed_ready = (mode == MODE_B1); ed_mode = 2; ep_on = 1;
      cp_mode = (mode == MODE_B1 && t >= 13 && t <= 17 && L >= 4 && L <= 7) ? 2 : 0;
      cp_mask[0] = 3;
      long long epf0 = pm_b1_ed_prep_fail_cnt, cpf0 = pm_b1_cp_prep_fail_cnt;
      long long edc0 = pm_ed_calls_cnt, cpc0 = pm_cp_calls_cnt, amv0 = pm_am_visit_cnt;
      if(mode == MODE_B1) pm_b1_slice_prepare();
      int prep_fail = (int)((pm_b1_ed_prep_fail_cnt - epf0) + (pm_b1_cp_prep_fail_cnt - cpf0));
      int force_bad = 0, ed_bad = 0, cp_bad = 0, dir_bad = 0, ep_bad = 0, am_bad = 0, en_bad = 0, tz_bad = 0;
      int bit_kept = 1, ep_ran = 0, ep_in = 0;
      E_[0] = L;
      for(int d=1; d<=t; d++){
        E_[d] = u->E[d];
        pm_parent_begin(d);
        pm_child_begin(d, u->E[d]);
        if(pm_en_case_dead(d, is_A, is_dl, 1)) en_bad++;
        if(pm_toep_case_dead(d, is_A, is_dl)) tz_bad++;
        if(mode == MODE_B1){
          if(d == 1 && f_derived == 0 && pm_force_check()) force_bad++;
          if(d < t){
            if(pm_ed_check(d)) ed_bad++;
            if(cp_mode){
              if(pm_cp_step(d)) cp_bad++;
              if(!(cp_mask[d] & (1 << f_derived))) bit_kept = 0;
              for(int gi=0; gi<4; gi++){
                if(pm_b1_direct_ld(d, f_derived, (double)cp_grid[f_derived][gi][0], (double)cp_grid[f_derived][gi][1])) dir_bad++;
              }
            } else if(f_derived == 0){
              for(size_t ei=0; ei<ED_COUNT; ei++){
                if(pm_b1_direct_ld(d, 0, ed_lam[ei], 0.0)) dir_bad++;
              }
            }
          }
          if(d >= 2 && t - d >= 2 && t - d <= 4){
            if(pm_rows_ensure(d, u->E[d], pm_fr_[d].ch.A_n)){
              ep_ran++;
              long long epw0 = pm_ep_width_cnt;
              int ep_dead = pm_ep_check(d, u->E[d]);
              if(ep_dead) ep_bad++;
              // M3: Verify pm_ep_width_cnt increased AND exact planted b0_true lies in [blo, bhi]
              // and survives exact p/m parity + pm_req_lo + cost <= Sm inequality.
              long long epw_d = pm_ep_width_cnt - epw0;
              if(!ep_dead && epw_d > 0){
                const pm_frame_t *fr = &pm_fr_[d];
                const pm_child_t *ch = &fr->ch;
                __int128 X = ch->A_n - fr->tail_x0;
                double xd = (double)(long long)X;
                piv_t x = piv_pt(xd), x2 = piv_sqr(x);
                __int128 m_max = (__int128)L * ipow4_[t];
                long long blo = -(1LL << 52), bhi = (1LL << 52);
                __int128 href = 0; int have_href = 0, nact = 0, ok_in = 1;
                int act_q[4]; double q_lo_a[4], Um_a[4]; piv_t sb_a[4];
                for(int q=0; q<tp_nm; q++){
                  const pm_ep_p_t *ep = &fr->ep_p[q];
                  if(!ep->ok) continue;
                  if(!have_href){
                    href = ep->href0 + (__int128)2 * (__int128)(u->E[d] - fr->tail_E0);
                    __int128 bx_lo = (t & 1) ? (href - m_max) : ((__int128)1 - href);
                    __int128 bx_hi = (t & 1) ? (href - (__int128)1) : (m_max - href);
                    if((long long)bx_lo > blo) blo = (long long)bx_lo;
                    if((long long)bx_hi < bhi) bhi = (long long)bx_hi;
                    have_href = 1;
                  }
                  int m = ep->m;
                  if(!ch->loss_ok[1][m]) continue;
                  double U_m = pm_up(a6_mem_[m].c_hi_d[1][0] - ch->loss[1][m]);
                  double S0 = pm_up(U_m - pm_req0_lo_[0][1]);
                  piv_t qiv = piv_add(piv_add(piv_mul(ep->q2, x2), piv_mul(piv_mul(piv_pt(2.0), ep->q1), x)), ep->q0);
                  piv_t sb = piv_add(piv_mul(ep->r_bx, x), ep->r_b1);
                  double qlo = (qiv.lo > 0.0) ? qiv.lo : 0.0;
                  double Tb = pm_up(S0 - qlo);
                  double rad = pm_up(sqrt(pm_up(Tb / ep->d_b.lo)));
                  long long lq = 0, hq = -1;
                  if(pm_int_box(pm_dn(-sb.hi - rad), pm_up(-sb.lo + rad), blo, bhi, &lq, &hq) != 1){ ok_in = 0; break; }
                  if(lq > blo) blo = lq;
                  if(hq < bhi) bhi = hq;
                  act_q[nact] = q; q_lo_a[nact] = qlo; Um_a[nact] = U_m; sb_a[nact] = sb; nact++;
                }
                if(ok_in && nact > 0 && have_href && (bhi - blo + 1) == epw_d){
                  __int128 b0_128 = (t & 1) ? (href - (__int128)u->E[t]) : ((__int128)u->E[t] - href);
                  if(b0_128 >= (__int128)blo && b0_128 <= (__int128)bhi){
                    long long b0_true = (long long)b0_128;
                    __int128 m128 = (t & 1) ? (href - b0_128) : (href + b0_128);
                    int p = (m128 & 1) ? 1 : 2;
                    __int128 L2 = (__int128)L * (__int128)L;
                    if(m128 == (__int128)u->E[t] && m128 >= 1 && m128 * (__int128)pm_f0_num_ > (__int128)p * L2){
                      piv_t miv = piv_i128(m128);
                      double e_lo = pm_dn((double)p / miv.hi);
                      double Rm = 0.0;
                      if(pm_req_lo(0, 1, e_lo, &Rm) == 1){
                        int surv = 1;
                        for(int j=0; j<nact; j++){
                          const pm_ep_p_t *ep = &fr->ep_p[act_q[j]];
                          double Sm = pm_up(Um_a[j] - Rm);
                          piv_t diff = piv_add(piv_pt((double)b0_true), sb_a[j]);
                          double da = piv_abs_lo(diff);
                          double sq = (da > 0.0) ? pm_dn(ep->d_b.lo * pm_dn(da * da)) : 0.0;
                          double cost = pm_dn(q_lo_a[j] + sq);
                          if(Sm < 0.0 || cost > Sm){ surv = 0; break; }
                        }
                        if(surv) ep_in++;
                      }
                    }
                  }
                }
              }
            }
          }
        }
        if(d >= 2){
          if(pm_am_replay(d, is_A, is_dl)) am_bad++;
        }
        if(d < t) pm_on_descent(d);
      }
      printf("PLANTED_%s f=%d f_ok=%d prep=%d force=%d ed=%d cp=%d bit=%d dir=%d ep=%d am=%d en=%d tz=%d edc=%lld cpc=%lld epr=%d ep_in=%d amv=%lld\n",
             u->name, f_derived, f_ok, prep_fail, force_bad, ed_bad, cp_bad, bit_kept, dir_bad, ep_bad, am_bad, en_bad, tz_bad,
             pm_ed_calls_cnt - edc0, pm_cp_calls_cnt - cpc0, ep_ran, ep_in, pm_am_visit_cnt - amv0);
    }
  }
  // 11. Fixture (H2 & M2): Direct production tests of pm_am_m_bounds (asymmetric se-so vs se+so),
  //     pm_am_dfs ([m==1]/L shift at L=2), and M2 representability guard (c_iv straddling 2^50 keeps!).
  {
    t = 6; L = 2; mode = MODE_B1; trace_k = 2; vb_on = 1; ck_nb = 0; ck_nvar = 1;
    eq_selftest_setup_pow(L);
    if(!pm_init()){ printf("PM_INIT_FAILED\n"); return 1; }
    // 11a. pm_am_m_bounds with asymmetric c_1 = +4.0 (so > 0): nu_lo and nu_hi must differ and match exact formula
    pm_am_ctx_t ctx;
    memset(&ctx, 0, sizeof ctx);
    ctx.n = 4; ctx.max_m = 2; ctx.ia = 0; ctx.dl = 1; ctx.budget = 256;
    ctx.M = piv_pt(2.0); ctx.logA = piv_pt(0.65);
    ctx.q0_fl = 1.0; ctx.q4_fl = 1.0;
    ctx.c_iv[1] = piv_pt(4.0); ctx.c_iv[2] = piv_pt(0.0); ctx.c_iv[3] = piv_pt(0.0); ctx.c_iv[4] = piv_pt(0.0);
    int mb_ok = pm_am_m_bounds(&ctx, 1);
    printf("AM_BOUNDS ok=%d lo=%a hi=%a\n", mb_ok, ctx.nu_lo[1], ctx.nu_hi[1]);

    // 11b. pm_am_dfs with L=2: exact shift [m==1]/L = 1/2 makes g_2 = 1/2 and b(2) = g_2*D_ser[2] = 0.5,
    //      so integer c_2=0 fits iff shift == 1/L (mutant shift=0 gives g_2=0, c_2 in [-0.52,-0.48] -> dead!)
    memset(&ctx, 0, sizeof ctx);
    ctx.n = 3; ctx.max_m = 2; ctx.ia = 0; ctx.dl = 1; ctx.budget = 256;
    ctx.M = piv_pt(10.0); ctx.logA = piv_pt(-10.0);
    ctx.nu[0] = piv_pt(10.0);
    ctx.g[0] = piv_pt(1.0); ctx.g[1] = piv_pt(0.0);
    ctx.D_ser[2] = 1; ctx.D_ser[3] = 0; ctx.D_ser[4] = 0;
    ctx.m_ready[1] = 1; ctx.nu_lo[1] = -0.01; ctx.nu_hi[1] = 0.01;
    ctx.m_ready[2] = 1; ctx.nu_lo[2] = 0.24;  ctx.nu_hi[2] = 0.26;
    int shift_alive = pm_am_dfs(&ctx, 1);

    // 11c. M2 guard: c_iv straddling/outside [-2^50, 2^50] MUST keep (return 1), never reject or clip!
    long long guard_0 = pm_guard_cnt;
    memset(&ctx, 0, sizeof ctx);
    ctx.n = 3; ctx.max_m = 1; ctx.ia = 0; ctx.dl = 1; ctx.budget = 256;
    ctx.M = piv_pt(100.0); ctx.logA = piv_pt(-10.0);
    ctx.nu[0] = piv_pt(100.0);
    ctx.g[0] = piv_pt(1.0); ctx.g[1] = piv_pt(0.0);
    ctx.D_ser[3] = ((__int128)1 << 50) + 100;               // c_iv outside +2^50
    ctx.m_ready[1] = 1; ctx.nu_lo[1] = 0.2; ctx.nu_hi[1] = 0.3;
    int out_alive = pm_am_dfs(&ctx, 1);
    ctx.D_ser[3] = ((__int128)1 << 50) - 1;                 // c_iv straddles +2^50
    ctx.m_ready[1] = 1; ctx.nu_lo[1] = -5.0; ctx.nu_hi[1] = 5.0;
    int straddle_alive = pm_am_dfs(&ctx, 1);
    am_guard_d = pm_guard_cnt - guard_0;
    printf("AM_DFS shift=%d out=%d straddle=%d\n", shift_alive, out_alive, straddle_alive);
  }
  // 12. Oracle fixture: pm_int_box across interior, exact boundary, empty, clamp, NaN, Inf, +-2^53 ovf, neg/straddling
  {
    long long lo = 0, hi = 0;
    int interior = (pm_int_box(1.25, 4.75, 0, 10, &lo, &hi) == 1 && lo == 2 && hi == 4);
    int exact = (pm_int_box(2.0, 5.0, 0, 10, &lo, &hi) == 1 && lo == 2 && hi == 5)
             && (pm_int_box(3.0, 3.0, 0, 10, &lo, &hi) == 1 && lo == 3 && hi == 3)
             && (pm_int_box(pm_dn(2.0), pm_up(5.0), 0, 10, &lo, &hi) == 1 && lo == 2 && hi == 5)
             && (pm_int_box(pm_up(2.0), pm_dn(3.0), 0, 10, &lo, &hi) == 0);
    int empty = (pm_int_box(2.1, 2.9, 0, 10, &lo, &hi) == 0)
             && (pm_int_box(11.0, 12.0, 0, 10, &lo, &hi) == 0)
             && (pm_int_box(-5.0, -0.1, 0, 10, &lo, &hi) == 0);
    int clamp = (pm_int_box(-100.5, 100.5, -5, 7, &lo, &hi) == 1 && lo == -5 && hi == 7)
             && (pm_int_box(-100.5, 3.2, -5, 7, &lo, &hi) == 1 && lo == -5 && hi == 3)
             && (pm_int_box(2.7, 100.5, -5, 7, &lo, &hi) == 1 && lo == 3 && hi == 7);
    int nan_ok = (pm_int_box((double)NAN, 1.0, -10, 10, &lo, &hi) == -1)
              && (pm_int_box(0.0, (double)NAN, -10, 10, &lo, &hi) == -1)
              && (pm_int_box(5.0, 1.0, -10, 10, &lo, &hi) == -1);
    int inf_ok = (pm_int_box(-(double)INFINITY, 1.0, -10, 10, &lo, &hi) == -1)
              && (pm_int_box(0.0, (double)INFINITY, -10, 10, &lo, &hi) == -1)
              && (pm_int_box((double)INFINITY, (double)INFINITY, -10, 10, &lo, &hi) == -1);
    int ovf_ok = (pm_int_box(0.0, 1.0, 0, (1LL << 53), &lo, &hi) == -1)
              && (pm_int_box(0.0, 1.0, -(1LL << 53), 0, &lo, &hi) == -1)
              && (pm_int_box(-(double)(1LL << 53), (double)(1LL << 53), -100, 100, &lo, &hi) == 1 && lo == -100 && hi == 100)
              && (pm_int_box(1e30, 2e30, -(1LL << 52), (1LL << 52), &lo, &hi) == 0)
              && (pm_int_box(-2e30, -1e30, -(1LL << 52), (1LL << 52), &lo, &hi) == 0);
    int neg_ok = (pm_int_box(-2.3, 1.7, -10, 10, &lo, &hi) == 1 && lo == -2 && hi == 1)
              && (pm_int_box(-4.8, -1.2, -10, 10, &lo, &hi) == 1 && lo == -4 && hi == -2)
              && (pm_int_box(-5.0, -2.0, -10, 10, &lo, &hi) == 1 && lo == -5 && hi == -2)
              && (pm_int_box(-2.9, -2.1, -10, 10, &lo, &hi) == 0)
              && (pm_int_box(-0.5, 0.5, -10, 10, &lo, &hi) == 1 && lo == 0 && hi == 0);
    printf("INT_BOX interior=%d exact=%d empty=%d clamp=%d nan=%d inf=%d ovf=%d neg=%d\n",
           interior, exact, empty, clamp, nan_ok, inf_ok, ovf_ok, neg_ok);
  }
  // 13 & 14. Oracle fixtures: EP_PARITY_SIGN (tight even-m p=2 dead vs odd-m p=1 alive + href0/d_b/q0)
  //          and N1_REFUSE (pm_ep_check with ck_nvar=1 refuses even on the tight killing case).
  {
    t = 4; L = 1; mode = MODE_B1; trace_k = 2; vb_on = 1;
    ck_nb = 1; ck_M_[0] = 8; ck_nvar = 2; tp_nm = 1; tp_mem_[0] = 0; ep_on = 1;
    eq_selftest_setup_pow(L);
    if(!pm_init()){ printf("PM_INIT_FAILED\n"); return 1; }
    a6x_slice(2); pm_slice_begin(2);                        // F0 = 2
    a6_mem_[0].ok = 1;
    for(int k=0; k<64; k++) a6_mem_[0].w_lo[k] = 0.0;
    a6_mem_[0].w_lo[3] = 1.0; a6_mem_[0].w_lo[4] = 1.0; a6_mem_[0].w_lo[5] = 1.0;
    // Set U_m = R(0) + 3.45 (cost = 2.5 => margin 0.95):
    //   even_m=6 (p=2): dR(2/6) = 1.459 > 0.95 -> DEAD (mutant p=1 gives 0.696 < 0.95 -> alive)
    //   odd_m=7  (p=1): dR(1/7) = 0.593 < 0.95 -> ALIVE (mutant p=2 gives 1.233 > 0.95 -> dead;
    //                                                    mutant href-b0 gives m=1, dR=5.545 -> dead)
    a6_mem_[0].c_hi_d[1][0] = pm_req0_lo_[0][1] + 3.45;
    pm_frame_t *fr = &pm_fr_[2];
    memset(fr, 0, sizeof *fr);
    fr->active = 1; fr->n = 2; fr->slice_id = pm_slice_seq_; fr->frame_id = ++pm_frame_seq_;
    fr->cfg_t = t; fr->cfg_L = L; fr->cfg_mode = mode; fr->cfg_trace = trace_k;
    fr->parent_ok = 1; fr->rows_built = 1; fr->rows_ok = 1;
    fr->A_par[0] = 1; fr->A_par[1] = -1;
    fr->tail_E0 = 1; fr->tail_x0 = 1;                       // href0 = 2*(1) - 2*(-1) + 2*(1) = 6
    fr->tail_R.kok = 5;
    // Row 3 (oo=-1): g=(0,1,1), base=0 -> col0=3, col1=1, col2=0, bb=-0.5
    fr->tail_R.base[3] = 0; fr->tail_R.g[3][0] = 0; fr->tail_R.g[3][1] = 1; fr->tail_R.g[3][2] = 1;
    // Row 4 (oo=+1): g=(12,-8,4), base=-12 -> col0=0, col1=4, col2=12, bb=+0.5 => d_b=16, r_bx=+3, r_b1=1/8
    fr->tail_R.base[4] = -12; fr->tail_R.g[4][0] = 12; fr->tail_R.g[4][1] = -8; fr->tail_R.g[4][2] = 4;
    // Row 5 (oo=-1): g=(0,0,0), base=2 -> bb=1.5 => q0 = 9/4 = 2.25
    fr->tail_R.base[5] = 2; fr->tail_R.g[5][0] = 0; fr->tail_R.g[5][1] = 0; fr->tail_R.g[5][2] = 0;
    // Even case: E=1, A_n=1 => X=0, href=6, unique integer b0=0 => even_m=6, even_p=2
    E_[2] = 1;
    fr->ch.valid = 1; fr->ch.E = 1; fr->ch.mom_ok = 1; fr->ch.A_n = 1;
    fr->ch.tp_bank_done[1] = 1; fr->ch.bank_done[1] = 1;
    fr->ch.loss_ok[1][0] = 1; fr->ch.loss[1][0] = 0.0;
    int even_dead = pm_ep_check(2, 1);
    long long even_m = 6; int even_p = (even_m & 1) ? 1 : 2;
    // N1_REFUSE: exact same killing state, only ck_nvar=1 -> pm_ep_check MUST refuse (return 0)
    ck_nvar = 1;
    int n1_ret = pm_ep_check(2, 1);
    ck_nvar = 2;
    // Odd case: E=0, A_n=0 => X=-1, href=4, unique integer b0=+3 => odd_m=4+3=7, odd_p=1
    E_[2] = 0;
    fr->ch.E = 0; fr->ch.A_n = 0;
    int odd_dead = pm_ep_check(2, 0);
    long long odd_m = 7; int odd_p = (odd_m & 1) ? 1 : 2;
    const pm_ep_p_t *ep = &fr->ep_p[0];
    double href0_d = (double)(long long)ep->href0;
    double db_mid = 0.5 * (ep->d_b.lo + ep->d_b.hi);
    double q0_mid = 0.5 * (ep->q0.lo + ep->q0.hi);
    printf("EP_PARITY_SIGN even_m=%lld even_p=%d even_dead=%d odd_m=%lld odd_p=%d odd_dead=%d href0=%.0f d_b=%.6g q0=%.6g\n",
           even_m, even_p, even_dead, odd_m, odd_p, odd_dead, href0_d, db_mid, q0_mid);
    printf("N1_REFUSE ret=%d\n", n1_ret);
  }
  // 15. Oracle fixture: WINDOW_DIR — pm_parent_det_window at even n=2 & odd n=3 + pm_res_ray_dead both sides
  {
    // Real planted B1_F0_T6 prefix: t=6, L=2, E={2, 25, 118, 259, 260, 97, 6}
    static const long long E6[7] = {2, 25, 118, 259, 260, 97, 6};
    t = 6; L = 2; mode = MODE_B1; trace_k = 2; vb_on = 1;
    ck_nb = 1; ck_M_[0] = 12; ck_nvar = 2; tp_nm = 1; tp_mem_[0] = 0;
    eq_selftest_setup_pow(L);
    if(!pm_init()){ printf("PM_INIT_FAILED\n"); return 1; }
    long long a1 = 2LL*t*L - E6[1] + L;
    long long f0num = 2*a1 - 2LL*(-2)*L - (long long)L*L;
    a6x_slice(f0num); pm_slice_begin(f0num);
    E_[0] = E6[0];
    // Depth 1
    E_[1] = E6[1]; pm_parent_begin(1); pm_child_begin(1, E6[1]); pm_on_descent(1);
    // Depth 2 (even n): pm_parent_det_window narrows [-500, 500] around E6[2]=118
    pm_parent_begin(2);
    long long even_lo = -500, even_hi = 500;
    pm_parent_det_window(2, NULL, &even_lo, &even_hi);
    E_[2] = E6[2]; pm_child_begin(2, E6[2]); pm_on_descent(2);
    // Depth 3 (odd n): pm_parent_det_window narrows [-500, 500] around E6[3]=259
    pm_parent_begin(3);
    long long odd_lo = -500, odd_hi = 500;
    pm_parent_det_window(3, NULL, &odd_lo, &odd_hi);
    E_[3] = E6[3]; pm_child_begin(3, E6[3]); pm_on_descent(3);
    // Depth 4 (u=2, 3 tail rows k=5,6,7): pm_res_ray_dead on both sides of E6[4]=260
    pm_parent_begin(4);
    pm_rows_ensure(4, E6[4], pm_fr_[4].azb + E6[4]);
    pm_factor_parent(4, 0, 0, 0, 1);
    pm_frame_t *fr4 = &pm_fr_[4];
    pm_fac_p_t *fc4 = &fr4->fac_p[0][0];
    double S_par = 1.0;                                     // strictly above f(260) (~0.03) and below f(255), f(265) (~9-11)
    int res_lo_dead = pm_res_ray_dead(fr4, fc4, 0, 1, S_par, E6[4] - 5, -1);
    int res_hi_dead = pm_res_ray_dead(fr4, fc4, 0, 1, S_par, E6[4] + 5, +1);
    printf("WINDOW_DIR odd_lo=%lld odd_hi=%lld even_lo=%lld even_hi=%lld res_lo_dead=%d res_hi_dead=%d\n",
           odd_lo, odd_hi, even_lo, even_hi, res_lo_dead, res_hi_dead);
  }
  // 16. Oracle fixture: A1B0_HULL — pm_parent_det_window in MODE_A1B0 where A1 and B0 windows differ
  {
    t = 4; L = 2; mode = MODE_A1B0; trace_k = 0; vb_on = 0; ck_nb = 0; ck_nvar = 1;
    a1b0_alive_on = 1;
    eq_selftest_setup_pow(L);
    if(!pm_init()){ printf("PM_INIT_FAILED\n"); return 1; }
    // Choose f0num=1 (F0=0.25) so B0 has a tight non-empty window [37,43] and A1 has a strictly wider window [33,47]
    a6x_slice(1); pm_slice_begin(1);
    E_[0] = 2; E_[1] = 16;
    pm_parent_begin(1); pm_child_begin(1, 16); pm_on_descent(1);
    pm_parent_begin(2);
    long long hull_lo = -500, hull_hi = 500;
    int m_both = ALIVE_BOTH;
    pm_parent_det_window(2, &m_both, &hull_lo, &hull_hi);
    long long a1_lo = -500, a1_hi = 500;
    int m_a1 = ALIVE_A1;
    pm_parent_det_window(2, &m_a1, &a1_lo, &a1_hi);
    long long b0_lo = -500, b0_hi = 500;
    int m_b0 = ALIVE_B0;
    pm_parent_det_window(2, &m_b0, &b0_lo, &b0_hi);
    a1b0_alive_on = 0;
    printf("A1B0_HULL hull_lo=%lld hull_hi=%lld a1_lo=%lld a1_hi=%lld b0_lo=%lld b0_hi=%lld\n",
           hull_lo, hull_hi, a1_lo, a1_hi, b0_lo, b0_hi);
  }
  // 17. Oracle fixture: DET_AUG_4 — pm_det_aug_kills(1,1) vs (0,1) with lhs strictly in [N^{2N}, 4 N^{2N})
  {
    t = 4; L = 1; mode = MODE_A1B0; trace_k = 0; vb_on = 0; ck_nb = 0; ck_nvar = 1;
    eq_selftest_setup_pow(L);
    if(!pm_init()){ printf("PM_INIT_FAILED\n"); return 1; }
    a6x_slice(1); pm_slice_begin(1);                        // F0 = 1, L = 1 => L^{2(d+N)} * F0^{2N} ~= 1
    pm_norm_t D1 = pm_NN_lo_, D2 = pm_NN_lo_;
    D2.e += 1;                                              // D1 * D2 ~= 2 * N^{2N} in (N^{2N}, 4 N^{2N})
    int ia1_dl1 = pm_det_aug_kills(1, 1, D1, D2, 0.0);
    int ia0_dl1 = pm_det_aug_kills(0, 1, D1, D2, 0.0);
    printf("DET_AUG_4 ia1_dl1=%d ia0_dl1=%d\n", ia1_dl1, ia0_dl1);
  }
  // 18. Oracle fixture: M2_COUNTERS — pm_unset_cnt delta in STALE_LOSS & pm_guard_cnt delta in AM_DFS
  printf("M2_COUNTERS unset_d=%lld guard_d=%lld\n", stale_unset_d, am_guard_d);
  return 0;
}
#endif
int main(int argc,char**argv){
  setvbuf(stdout, NULL, _IOFBF, 1 << 20);
#ifdef EQ_SELFTEST
  if(argc == 2 && strcmp(argv[1], "selftest") == 0) return eq_selftest();
  if(argc == 2 && strcmp(argv[1], "selftest_pm") == 0) return eq_selftest_pm();
#endif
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
    int mv_unknown = 0;
    if(mv && mv[0]){
      if(strcmp(mv,"A0")==0) mode=MODE_A0;
      else if(strcmp(mv,"A1")==0) mode=MODE_A1;
      else if(strcmp(mv,"B0")==0) mode=MODE_B0;
      else if(strcmp(mv,"B1")==0) mode=MODE_B1;
      else if(strcmp(mv,"A1B0")==0) mode=MODE_A1B0;
      else if(strcmp(mv,"RAW")==0) mode=MODE_RAW;
      else { mode=MODE_RAW; mv_unknown=1; }
    }
    const char *tk=getenv("ENUM_Q_TRACE");
    int tk_bad = 0;
    if(tk && tk[0]){
      char *tk_end = NULL;
      long long tkv = strtoll(tk, &tk_end, 10);
      if(!tk_end || *tk_end || tkv < -1000000LL || tkv > 1000000LL) tk_bad = 1;
      if(!tk_bad) trace_k = (int)tkv; else trace_k = atoi(tk);
    }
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
    const char *a14e=getenv("ENUM_Q_BACKBONE_MARGINS");          // research switch: on only for exact "1"
    if(a14e && a14e[0]=='1' && a14e[1]==0) a14x_on = 1;
    // the design's limit (t <= 17, L <= 120): outside it the switch refuses. ENUM_Q_BACKBONE_MARGINS_LIMIT_OFF=1 is
    // for the integer-boundary unit tests only (L = 144, 169 cubics); the interval kernel still falls back there.
    const char *a14lim=getenv("ENUM_Q_BACKBONE_MARGINS_LIMIT_OFF");
    if(a14x_on && (t > 17 || L > 120) && !(a14lim && a14lim[0]=='1' && a14lim[1]==0)){
      fprintf(stderr, "enum_q: ENUM_Q_BACKBONE_MARGINS is only valid for t <= 17 and L <= 120 (got t=%d L=%d)\n", t, L);
      return 2;
    }
    if(a14x_on){
      const char *a14l=getenv("ENUM_Q_BACKBONE_MARGINS_LOG");
      if(a14l && a14l[0]){
        a14x_log = fopen(a14l, "a");
        if(!a14x_log){ fprintf(stderr, "enum_q: cannot open ENUM_Q_BACKBONE_MARGINS_LOG\n"); return 2; }
        setvbuf(a14x_log, NULL, _IOLBF, 0);
      }
      const char *a14k=getenv("ENUM_Q_BACKBONE_MARGINS_KERNEL");   // "0": exact routine only (for comparisons)
      a14x_kon = a14x_fe_ok() && !a14x_log && !(a14k && a14k[0]=='0' && a14k[1]==0);
      const char *a14a=getenv("ENUM_Q_BACKBONE_MARGINS_LOG_ALL");
      if(a14a && a14a[0]=='1' && a14a[1]==0) a14x_log_all = 1;
    }
    // One switch for the whole elbowroom layer: shared parent-proof engine + certified cube-pair & bookends.
    const char *emg=getenv("ENUM_Q_ELBOWROOM_MARGINS");          // research switch: on only for exact "1"
    if(emg && emg[0]=='1' && emg[1]==0){
      if(t < 1 || t > 17 || L < 1 || L > 120){        // the design's limit; outside it the switch refuses
        fprintf(stderr, "enum_q: ENUM_Q_ELBOWROOM_MARGINS is only valid for t <= 17 and L <= 120 (got t=%d L=%d)\n", t, L);
        return 2;
      }
      if(mv_unknown){
        fprintf(stderr, "enum_q: ENUM_Q_ELBOWROOM_MARGINS refuses unknown ENUM_Q_MODE=%s\n", mv);
        return 2;
      }
      if(tk_bad){
        fprintf(stderr, "enum_q: ENUM_Q_ELBOWROOM_MARGINS refuses out-of-range/invalid ENUM_Q_TRACE=%s\n", tk);
        return 2;
      }
      pm_on = 1; en_exact_on = 1;
    }
    const char *enx=getenv("ENUM_Q_EN_EXACT");
    if(enx && strcmp(enx,"1")==0) en_exact_on = 1;
    const char *tzpx=getenv("ENUM_Q_TZP_EXACT");
    if(tzpx && strcmp(tzpx,"1")==0) tzp_exact_on = 1;
    const char *latx=getenv("ENUM_Q_LAT_EXACT");
    if(latx && strcmp(latx,"1")==0) lat_exact_on = 1;
    a6_pt_on = en_exact_on || tzp_exact_on;
    a6_tail_on = en_exact_on || lat_exact_on;
    const char *amx=getenv("ENUM_Q_AM_EXACT");
    if(amx && strcmp(amx,"1")==0) am_exact_on = 1;
    a6x_on = a6_pt_on || lat_exact_on || am_exact_on;
    // A partial set left float decisions in place: TZP_EXACT alone kept the float direct test and the
    // float moment search, EN_EXACT alone kept the float Toeplitz part of the product tests, and each
    // switch alone left the other consumers uncovered (A6_fix_first_astra_review.md, High 1 and High 3).
    // So any one of the four names now turns on all four and the direct guard (ENUM_Q_TZ_EXACT).
    if(a6x_on){
      en_exact_on = tzp_exact_on = lat_exact_on = am_exact_on = 1;
      tz_exact_on = 1;
      a6_pt_on = a6_tail_on = 1;
    }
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
    if(pm_on){
      if(smode){ fprintf(stderr,"enum_q: ENUM_Q_ELBOWROOM_MARGINS does not cover S-mode; unset it\n"); return 2; }
      if(mode != MODE_RAW && !lf_exact_on){
        fprintf(stderr,"enum_q: ENUM_Q_ELBOWROOM_MARGINS requires last-look exact guard (ENUM_Q_LASTLOOK_EXACT=1)\n");
        return 2;
      }
    }
    par_B0 = (mode==MODE_B0 && !(smode && sm_nS>0));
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
    if(a6x_on){
      // A switch that cannot do its job must not look like a normal run: stop instead of running without it.
      if(smode){ fprintf(stderr,"ENUM_Q_EN_EXACT / ENUM_Q_TZP_EXACT / ENUM_Q_LAT_EXACT / ENUM_Q_AM_EXACT do not cover S-mode; unset them\n"); return 2; }
      if(!a6x_init()){ fprintf(stderr,"A.6 certified arithmetic self-test failed (long double precision or constants); unset ENUM_Q_EN_EXACT / ENUM_Q_TZP_EXACT / ENUM_Q_LAT_EXACT / ENUM_Q_AM_EXACT\n"); return 2; }
    }
    for(int j=0;j<64;j++) tp_B_[j] = (j <= 2*t) ? (long double)L*(long double)binom_[2*t][j] : 0.0L;
  }
  if(pm_on){
    if(!pm_init()){
      fprintf(stderr,"enum_q: ENUM_Q_ELBOWROOM_MARGINS initialization / FP environment check failed\n");
      return 2;
    }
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
      if(__builtin_expect(a6x_on,0)){
        long long f0num = 2*a1 - 2LL*((long long)trace_k + is_A)*L - (long long)L*L;
        a6x_slice(f0num);
        if(__builtin_expect(pm_on,0)) pm_slice_begin(f0num);
      }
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
        if(__builtin_expect(pm_on,0)){
          pm_parent_begin(1);
          pm_child_begin(1, E1);
          if(pm_fr_[1].ch.mom_dead) continue;
        }
        if(vb_levinson(1)){ vb_infeasible++; continue; }
        // minimal log D needed (extra >= 0 relaxation):  lb_pairs <= F0 (1+1e-6)
        int dead, rm_l1 = root_mask;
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
          if(mode==MODE_B0){ ci_v_[0][0] = 0; ci_req_[0][0] = reqA[0][0]; dead = (ck0 < reqA[0][0]); }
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
        if(__builtin_expect(en_exact_on,0) && (dead || root_mask != rm_l1)) dead = en_level1_fix(rm_l1, &root_mask);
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
          if(__builtin_expect(pm_on,0)) pm_b1_slice_prepare();
          if(cpp_on) cpp_step(1);
          { long long ed_before = ed_hits[1];
            if(cp_mode && (__builtin_expect(pm_on,0) ? pm_cp_step(1) : cp_cut(1))) continue;
            if(samp_on && cp_mode && cp_mask[1]==0) samp_root_hits |= 1<<SH_CUBE;
            if(__builtin_expect(pm_on,0) ? pm_ed_check(1) : ed_cut(1)) continue;
            if(samp_on && ed_hits[1] > ed_before) samp_root_hits |= 1<<SH_ED;
          }
          // Under ENUM_Q_ELBOWROOM_MARGINS=1 (pm_on), Phi_3 forcing runs certified (full mu log L).
          // Under legacy ENUM_Q_EN_EXACT=1 alone, forcing stays off and counts en_exact_phi3_off.
          if(__builtin_expect(pm_on,0)){
            if(pm_force_check()){ force_q1_zero = 1; phi3_forced_e1++; }
          } else if(__builtin_expect(a6x_on,0)){ if(ed_ready && mode==MODE_B1 && trace_k==2) en_exact_phi3_off++; }
          else if(phi3_forces_q1_zero((double)vb_c_[1], cur_F0)){ force_q1_zero = 1; phi3_forced_e1++; }
        }
        if(t >= 4) hz_extend(1);
        if(__builtin_expect(pm_on,0)) pm_on_descent(1);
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
  if(en_exact_on && vb_on && mode!=MODE_RAW) fprintf(stderr," en_exact=1 en_exact_calls=%lld en_exact_confirm=%lld en_exact_refuse=%lld en_exact_guard=%lld en_exact_pt_calls=%lld en_exact_pt_confirm=%lld en_exact_rng_calls=%lld en_exact_rng_confirm=%lld en_exact_tail_calls=%lld en_exact_tail_confirm=%lld en_exact_phi3_off=%lld",en_exact_calls,en_exact_confirm,en_exact_refuse,en_exact_guard,en_pt_calls,en_pt_confirm,en_rng_calls,en_rng_confirm,en_tail_calls,en_tail_confirm,en_exact_phi3_off);
  if(tzp_exact_on && vb_on && mode!=MODE_RAW) fprintf(stderr," tzp_exact=1 tzp_exact_calls=%lld tzp_exact_confirm=%lld tzp_exact_refuse=%lld tzp_exact_guard=%lld tzp_exact_energy=%lld tzp_exact_split=%lld tzp_exact_joint=%lld",tzp_exact_calls,tzp_exact_confirm,tzp_exact_refuse,tzp_exact_guard,tzp_by_energy,tzp_by_split,tzp_by_joint);
  if(lat_exact_on && vb_on && mode!=MODE_RAW) fprintf(stderr," lat_exact=1 lat_exact_calls=%lld lat_exact_confirm=%lld lat_exact_refuse=%lld lat_exact_guard=%lld lat_exact_budget=%lld lat_exact_tail=%lld lat_exact_ep_refuse=%lld lat_exact_gram_max_ppm=%lld", lat_exact_calls, lat_exact_confirm, lat_exact_refuse, lat_exact_guard, lat_exact_budget, lat_exact_tail, lat_exact_ep_refuse, (long long)ceil(fmin(lat_exact_gram_max, 9.0e12) * 1.0e6));
  if(rec_sat_hits) fprintf(stderr," rec_sat_hits=%lld", rec_sat_hits);
  if(pm_on) pm_print_counters(stderr);
  if(am_exact_on && astra_on && vb_on && mode!=MODE_RAW) fprintf(stderr," am_exact=1 am_exact_calls=%lld am_exact_confirm=%lld am_exact_refuse=%lld am_exact_guard=%lld", am_exact_calls, am_exact_confirm, am_exact_refuse, am_exact_guard);
  if(tz_exact_on && vb_on && mode!=MODE_RAW) fprintf(stderr," tz_exact=1 tz_exact_calls=%lld tz_exact_confirm=%lld tz_exact_keep=%lld tz_exact_nonneg=%lld tz_exact_guard=%lld tz_exact_mismatch=%lld",tz_exact_calls,tz_exact_confirm,tz_exact_keep,tz_exact_nonneg,tz_exact_guard,tz_exact_mismatch);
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
  if(a14x_on) a14x_print_counters(stderr);
  fprintf(stderr," nodes_owned:");
  for(int k=1;k<=t;k++) fprintf(stderr," %lld",nodes_own[k]);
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
