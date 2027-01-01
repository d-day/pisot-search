// nu_sample: rough size of the trace -2 NON-UNIT half-form tree (docs: analysis/nonunit/README.md).
//
// Tree: integer Q(y) = k*y^m + q_{m-1} y^{m-1} + ... + q_0 whose m roots are real, distinct,
// in (Y, 4), with at most one root below 0. This is the half-form of D = P* - sign(c0) P for
// |c0| = k + 1 (k = 1..10), the pair x, 1/x with x < -1 mapping to y0 = x + 1/x + 2 in (Y, 0).
// It is a RAW tree: real-rootedness and root location only, no energy prune of any kind.
//
// Coefficients are fixed top down. The node at depth j fixes q_{m-1..m-j}; g_j = Q^{(m-j)}/(m-j)!
// is then fixed, of degree j, and g_j' = (m-j+1) g_{j-1}. Given the roots r_1 < .. < r_{j-1} of
// g_{j-1}, g_j has j roots in (Y, 4) iff it alternates in sign at Y, r_1, .., r_{j-1}, 4 (Rolle,
// interlacing); its constant term q_{m-j} enters every one of those values with coefficient 1,
// so the children of a node are the integers of one open interval. "At most one root below 0"
// adds the sign at 0 when r_1 < 0. A leaf (depth m) is exactly one such Q.
//
// Usage: nu_sample m k Y paths seed          Knuth sampler: one JSON line on stdout
//        nu_sample m k Y 0 0                 exact enumeration (small cells only): same JSON line
// Measurement only. Floating point (long double); nothing here is a proof of anything.
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

#define MAXM 40
typedef long double R;

static int m, k;
static R Y, C[MAXM + 1][MAXM + 1], q[MAXM + 1], roots[MAXM + 1][MAXM + 1];
static uint64_t rng;

static uint64_t next_u64(void) {  // splitmix64
  uint64_t z = (rng += 0x9e3779b97f4a7c15ULL);
  z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ULL;
  z = (z ^ (z >> 27)) * 0x94d049bb133111ebULL;
  return z ^ (z >> 31);
}

// g_j(y) without its constant term when skip_const, else whole.
static R g_eval(int j, R y, int skip_const) {
  R s = 0;
  for (int i = m; i >= m - j; i--) s = s * y + ((skip_const && i == m - j) ? 0 : q[i] * C[i][m - j]);
  return s;
}

// Rounding slack for a bound -h(p): relative to the size of the terms summed. Every bound is strict,
// and an exact integer bound (a double root, or a root at Y, 0 or 4) must stay excluded.
static R slack(int j, R y) {
  R s = 0, ay = fabsl(y);
  for (int i = m; i > m - j; i--) s = s * ay + fabsl(q[i] * C[i][m - j]);
  return 1e-12L * (s * ay + 1);
}

// The open integer interval (lo, hi) of q_{m-j} given q_{m-1..m-j+1}; returns the count, sets *amin.
static R child_range(int j, R *amin) {
  R lo = -INFINITY, hi = INFINITY;
  for (int i = 0; i <= j; i++) {
    R p = (i == 0) ? Y : (i == j) ? (R)4 : roots[j - 1][i - 1];
    R v = -g_eval(j, p, 1), e = slack(j, p);
    if (((j - i) & 1) == 0) { if (v + e > lo) lo = v + e; }  // g_j(p) > 0
    else if (v - e < hi) hi = v - e;                          // g_j(p) < 0
  }
  if (j >= 2 && roots[j - 1][0] < 0) {  // at most one root below 0: g_j(0) has the sign on (s_1, s_2)
    R v = -g_eval(j, 0, 1), e = slack(j, 0);
    if (((j - 1) & 1) == 0) { if (v + e > lo) lo = v + e; } else if (v - e < hi) hi = v - e;
  }
  R a = floorl(lo) + 1, b = ceill(hi) - 1;
  *amin = a;
  return b >= a ? b - a + 1 : 0;
}

static void find_roots(int j) {  // roots of g_j, one in each (p_{i-1}, p_i)
  for (int i = 1; i <= j; i++) {
    R a = (i == 1) ? Y : roots[j - 1][i - 2], b = (i == j) ? (R)4 : roots[j - 1][i - 1];
    R fa = g_eval(j, a, 0);
    for (int it = 0; it < 80 && b - a > 1e-15L * (1 + fabsl(a)); it++) {
      R c = 0.5L * (a + b), fc = g_eval(j, c, 0);
      if ((fc > 0) == (fa > 0)) { a = c; fa = fc; } else b = c;
    }
    roots[j][i - 1] = 0.5L * (a + b);
  }
}

static R exact_nodes[MAXM + 1];
static void dfs(int j) {  // node at depth j-1 is set; expand depth j
  if (j > m) return;
  R amin, n = child_range(j, &amin);
  for (R a = amin; a < amin + n; a += 1) {
    q[m - j] = a;
    exact_nodes[j] += 1;
    find_roots(j);
    dfs(j + 1);
  }
}

int main(int argc, char **argv) {
  if (argc != 6) {
    fprintf(stderr, "usage: nu_sample m k Y paths seed   (paths 0: exact)\n");
    return 2;
  }
  m = atoi(argv[1]); k = atoi(argv[2]); Y = strtold(argv[3], NULL);
  long long paths = atoll(argv[4]);
  rng = strtoull(argv[5], NULL, 10) * 0x2545F4914F6CDD1DULL + 1;
  if (m < 1 || m > MAXM || k < 1 || !(Y <= 0)) { fprintf(stderr, "bad m, k or Y\n"); return 2; }
  for (int i = 0; i <= MAXM; i++) { C[i][0] = 1; for (int j = 1; j <= i; j++) C[i][j] = C[i-1][j-1] + (j <= i-1 ? C[i-1][j] : 0); }
  q[m] = k;
  clock_t t0 = clock();
  R sum[MAXM + 1] = {0}, tot = 0, tot2 = 0, leaf = 0, leaf2 = 0;
  long long reached = 0;
  if (paths == 0) {
    dfs(1);
    for (int j = 1; j <= m; j++) { sum[j] = exact_nodes[j]; tot += exact_nodes[j]; }
    leaf = exact_nodes[m]; paths = 1; reached = 1; tot2 = tot * tot; leaf2 = leaf * leaf;
  } else {
    for (long long p = 0; p < paths; p++) {
      R w = 1, path_tot = 0;
      int j;
      for (j = 1; j <= m; j++) {
        R amin, n = child_range(j, &amin);
        if (n <= 0) break;
        w *= n;
        sum[j] += w; path_tot += w;
        R u = (R)(next_u64() >> 11) / (R)9007199254740992.0L;
        R a = amin + floorl(u * n);
        if (a >= amin + n) a = amin + n - 1;
        q[m - j] = a;
        find_roots(j);
      }
      tot += path_tot; tot2 += path_tot * path_tot;
      if (j > m) { reached++; leaf += w; leaf2 += w * w; }
    }
  }
  R N = (R)paths, mt = tot / N, ml = leaf / N;
  R set = sqrtl(fmaxl(tot2 / N - mt * mt, 0) / N), sel = sqrtl(fmaxl(leaf2 / N - ml * ml, 0) / N);
  printf("{\"m\": %d, \"k\": %d, \"Y\": %.6Lg, \"paths\": %lld, \"exact\": %s, \"nodes\": %.6Le, "
         "\"nodes_se\": %.6Le, \"leaves\": %.6Le, \"leaves_se\": %.6Le, \"reached_leaf\": %lld, "
         "\"sec\": %.3f, \"width\": [", m, k, Y, paths, argc && atoll(argv[4]) == 0 ? "true" : "false",
         mt, set, ml, sel, reached, (double)(clock() - t0) / CLOCKS_PER_SEC);
  for (int j = 1; j <= m; j++) printf("%s%.4Le", j > 1 ? ", " : "", sum[j] / N);
  printf("]}\n");
  return 0;
}
