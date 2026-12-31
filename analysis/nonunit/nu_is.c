// nu_is: weighted sampler for the size of the non-unit tree (analysis/nonunit/README.md, "Weighted sampler").
// Design by math-fable (2026-12-30). Same tree as nu_sample.c: child_range, slack and find_roots are copied
// unchanged, so both programs count the same nodes.
//
//   nu_is m k Y N reps seed J table|-
//
// One run estimates N_J, the number of nodes at depth J, with a population of N particles, repeated reps times.
// At each depth every live particle is cloned evenly ("clone the survivors"); each clone draws its own child
// from a slice table on the child's relative position in its interval, mixed with a uniform floor, and
// carries weight u / ((N/S) P(child)). With "-" the draw is uniform (a plain population).
// The estimate is unbiased for any table as long as (P1) every child has P > 0, (P2) every particle with
// children is cloned with positive mean, (P3) the mean clone count is N/S, and (P4) the table is fixed before
// the run. The floor gives P1; integer systematic resampling gives P2 and P3 exactly (Hermite's identity).
//
// Environment: NU_FLOOR (default 0.05, must be > 0 unless NU_ALLOW_ZERO_FLOOR=1, a test-only switch),
// NU_SMOOTH (Gaussian smoothing of the table in slices, default 1.5).
//
// Output: one JSON line: m, k, Y, J, N, reps, floor, smooth, table_sha (FNV-1a 64 of the file), sec,
// reps_W (each replicate's estimate of N_J), mean, se (sample SD / sqrt(reps)), top_share (largest/sum),
// width (mean over replicates of each depth's estimate W_j, j = 1..J), alive (share of particles with
// children at each depth).
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#define MAXM 40
#define MAXB 256
typedef long double R;
static int m, k, B = 1, TJ = 0;
static R Y, C[MAXM + 1][MAXM + 1], q[MAXM + 1], roots[MAXM + 1][MAXM + 1];
static double pi_[MAXM + 1][MAXB], cum_[MAXM + 1][MAXB];
static uint64_t rng;
static uint64_t next_u64(void) {
  uint64_t z = (rng += 0x9e3779b97f4a7c15ULL);
  z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ULL;
  z = (z ^ (z >> 27)) * 0x94d049bb133111ebULL;
  return z ^ (z >> 31);
}
static R unif(void) { return (R)(next_u64() >> 11) / (R)9007199254740992.0L; }
static R g_eval(int j, R y, int skip_const) {
  R s = 0;
  for (int i = m; i >= m - j; i--) s = s * y + ((skip_const && i == m - j) ? 0 : q[i] * C[i][m - j]);
  return s;
}
static R slack(int j, R y) {
  R s = 0, ay = fabsl(y);
  for (int i = m; i > m - j; i--) s = s * ay + fabsl(q[i] * C[i][m - j]);
  return 1e-12L * (s * ay + 1);
}
static R child_range(int j, R *amin) {
  R lo = -INFINITY, hi = INFINITY;
  for (int i = 0; i <= j; i++) {
    R p = (i == 0) ? Y : (i == j) ? (R)4 : roots[j - 1][i - 1];
    R v = -g_eval(j, p, 1), e = slack(j, p);
    if (((j - i) & 1) == 0) { if (v + e > lo) lo = v + e; }
    else if (v - e < hi) hi = v - e;
  }
  if (j >= 2 && roots[j - 1][0] < 0) {
    R v = -g_eval(j, 0, 1), e = slack(j, 0);
    if (((j - 1) & 1) == 0) { if (v + e > lo) lo = v + e; } else if (v - e < hi) hi = v - e;
  }
  R a = floorl(lo) + 1, b = ceill(hi) - 1;
  *amin = a;
  return b >= a ? b - a + 1 : 0;
}
static void find_roots(int j) {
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
// Slice edge b of an interval of n children; one expression for every edge, so slices never overlap.
static R edge(int b, R n) {
  if (b <= 0) return 0;
  if (b >= B) return n;
  if (n < 2 * B) {  // exact integer form of ceil(b n / B - 1/2) for small intervals
    long x = 2L * b * (long)n - B;
    long e = x <= 0 ? 0 : (x + 2L * B - 1) / (2L * B);
    return e > (long)n ? n : (R)e;
  }
  R x = ceill(b * n / B - 0.5L);
  return x < 0 ? 0 : x > n ? n : x;
}
// Draw child index i in [0, n) at depth j; sets *invp = 1 / P(i).
static R draw_child(int j, R n, R *invp) {
  if (j > TJ || B <= 1) { R i = floorl(unif() * n); if (i >= n) i = n - 1; *invp = n; return i; }
  int pick;
  R Z;
  if (n >= 2 * B) {  // every slice holds a child: Z = 1, binary search in the cumulative table
    double u = (double)unif();
    int lo = 0, hi = B - 1;
    while (lo < hi) { int mid = (lo + hi) / 2; if (u < cum_[j][mid]) hi = mid; else lo = mid + 1; }
    pick = lo; Z = 1;
  } else {  // fewer children than 2B: renormalize over the slices that hold a child
    static double ze[MAXB + 1];
    double zz = 0;
    for (int b = 0; b <= B; b++) ze[b] = (double)edge(b, n);
    for (int b = 0; b < B; b++) if (ze[b + 1] > ze[b]) zz += pi_[j][b];
    double u = (double)unif() * zz, acc = 0;
    pick = -1;
    for (int b = 0; b < B; b++)
      if (ze[b + 1] > ze[b]) { pick = b; acc += pi_[j][b]; if (u < acc) break; }
    Z = zz;
  }
  R e0 = edge(pick, n), e1 = edge(pick + 1, n), c = e1 - e0, i = e0 + floorl(unif() * c);
  if (i >= e1) i = e1 - 1;
  *invp = Z * c / pi_[j][pick];
  return i;
}
static uint64_t fnv(const char *path) {
  FILE *f = fopen(path, "rb");
  uint64_t h = 1469598103934665603ULL;
  int ch;
  if (!f) return 0;
  while ((ch = fgetc(f)) != EOF) h = (h ^ (uint64_t)(unsigned char)ch) * 1099511628211ULL;
  fclose(f);
  return h;
}
typedef struct { R q[MAXM + 1], r[MAXM], u, n, amin; } P;
int main(int argc, char **argv) {
  if (argc < 9) { fprintf(stderr, "usage: nu_is m k Y N reps seed J table|-\n"); return 2; }
  m = atoi(argv[1]); k = atoi(argv[2]); Y = strtold(argv[3], NULL);
  int N = atoi(argv[4]), reps = atoi(argv[5]), J = atoi(argv[7]);
  uint64_t seed = strtoull(argv[6], NULL, 10);
  rng = seed * 0x2545F4914F6CDD1DULL + 1;
  double FLOOR = getenv("NU_FLOOR") ? atof(getenv("NU_FLOOR")) : 0.05;
  double SMOOTH = getenv("NU_SMOOTH") ? atof(getenv("NU_SMOOTH")) : 1.5;
  int allow0 = getenv("NU_ALLOW_ZERO_FLOOR") && atoi(getenv("NU_ALLOW_ZERO_FLOOR"));
  if (m < 1 || m > MAXM || k < 1 || Y > 0 || N < 1 || reps < 1 || J < 1 || J > m || FLOOR > 1 ||
      FLOOR < 0 || (FLOOR == 0 && !allow0)) {
    fprintf(stderr, "bad arguments (floor must be in (0, 1])\n");
    return 2;
  }
  uint64_t tsha = 0;
  if (strcmp(argv[8], "-")) {
    FILE *f = fopen(argv[8], "r");
    int tj;
    if (!f || fscanf(f, "%d %d", &tj, &B) != 2 || tj != J || B < 2 || B > MAXB) {
      fprintf(stderr, "bad table (needs first line \"%d B\")\n", J);
      return 2;
    }
    TJ = J;
    for (int j = 1; j <= J; j++) {
      double h[MAXB], s[MAXB], tot = 0, cc = 0;
      for (int b = 0; b < B; b++)
        if (fscanf(f, "%lf", &h[b]) != 1 || !(h[b] >= 0)) { fprintf(stderr, "bad table row %d\n", j); return 2; }
      for (int b = 0; b < B; b++) {  // Gaussian smoothing, then mix with the uniform floor
        s[b] = 0;
        for (int c = 0; c < B; c++)
          s[b] += SMOOTH > 0 ? h[c] * exp(-0.5 * (b - c) * (b - c) / (SMOOTH * SMOOTH)) : (b == c ? h[c] : 0);
        tot += s[b];
      }
      for (int b = 0; b < B; b++) {
        pi_[j][b] = (tot > 0 ? (1 - FLOOR) * s[b] / tot : (1 - FLOOR) / B) + FLOOR / B;
        cc += pi_[j][b];
        cum_[j][b] = cc;
      }
      for (int b = 0; b < B; b++) { pi_[j][b] /= cc; cum_[j][b] /= cc; }
      cum_[j][B - 1] = 2;  // the search always ends inside the table
    }
    fclose(f);
    tsha = fnv(argv[8]);
  }
  for (int i = 0; i <= MAXM; i++) {
    C[i][0] = 1;
    for (int j = 1; j <= i; j++) C[i][j] = C[i - 1][j - 1] + (j <= i - 1 ? C[i - 1][j] : 0);
  }
  P *cur = malloc(sizeof(P) * N), *nxt = malloc(sizeof(P) * N);
  R *Wrep = malloc(sizeof(R) * reps);
  if (!cur || !nxt || !Wrep) { fprintf(stderr, "out of memory\n"); return 1; }
  clock_t t0 = clock();
  R width[MAXM + 1] = {0}, alive[MAXM + 1] = {0};
  for (int rep = 0; rep < reps; rep++) {
    for (int i = 0; i < N; i++) { memset(&cur[i], 0, sizeof(P)); cur[i].q[m] = k; cur[i].u = (R)1 / N; }
    int live = N;  // particles 0..live-1 carry weight
    Wrep[rep] = 0;
    for (int j = 1; j <= J; j++) {
      R W = 0;
      long S = 0;
      for (int i = 0; i < live; i++) {
        memcpy(q, cur[i].q, sizeof(q));
        if (j >= 2) memcpy(roots[j - 1], cur[i].r, sizeof(R) * (j - 1));
        cur[i].n = child_range(j, &cur[i].amin);
        W += cur[i].u * cur[i].n;
        if (cur[i].n > 0) S++;
      }
      width[j] += W;
      alive[j] += (R)S / N;
      if (j == J) { Wrep[rep] = W; break; }
      if (S == 0) break;
      // Integer systematic resampling: survivor number r (0..S-1) gets floor(((r+1)N+V)/S) - floor((rN+V)/S)
      // clones, V uniform in 0..S-1. The counts sum to N and each has mean exactly N/S.
      long V = (long)(unif() * S);
      if (V >= S) V = S - 1;
      long r = 0, l = 0;
      for (int i = 0; i < live; i++) {
        if (cur[i].n <= 0) continue;
        long hi = (long)(((__int128)(r + 1) * N + V) / S), lo = (long)(((__int128)r * N + V) / S);
        r++;
        if (hi == lo) continue;
        memcpy(q, cur[i].q, sizeof(q));
        if (j >= 2) memcpy(roots[j - 1], cur[i].r, sizeof(R) * (j - 1));
        for (long c = lo; c < hi; c++) {
          R invp, idx = draw_child(j, cur[i].n, &invp);
          q[m - j] = cur[i].amin + idx;
          find_roots(j);
          memcpy(nxt[l].q, q, sizeof(q));
          memcpy(nxt[l].r, roots[j], sizeof(R) * j);
          nxt[l].u = cur[i].u * invp * (R)S / (R)N;  // u / ((N/S) P(a))
          l++;
        }
      }
      if (l != N) { fprintf(stderr, "resampling made %ld of %d particles\n", l, N); return 1; }
      live = N;
      P *t = cur; cur = nxt; nxt = t;
    }
  }
  R sum = 0, sum2 = 0, top = 0;
  for (int i = 0; i < reps; i++) { sum += Wrep[i]; sum2 += Wrep[i] * Wrep[i]; if (Wrep[i] > top) top = Wrep[i]; }
  R mean = sum / reps, var = reps > 1 ? fmaxl(sum2 - reps * mean * mean, 0) / (reps - 1) : 0;
  printf("{\"m\": %d, \"k\": %d, \"Y\": %.6Lg, \"J\": %d, \"N\": %d, \"reps\": %d, \"seed\": %llu, "
         "\"floor\": %g, \"smooth\": %g, \"table\": %s, \"table_fnv\": \"%016llx\", \"sec\": %.3f, "
         "\"mean\": %.6Le, \"se\": %.6Le, \"top_share\": %.4Lf, \"reps_W\": [",
         m, k, Y, J, N, reps, (unsigned long long)seed, FLOOR, SMOOTH, TJ ? "true" : "false",
         (unsigned long long)tsha, (double)(clock() - t0) / CLOCKS_PER_SEC, mean, sqrtl(var / reps),
         sum > 0 ? top / sum : 0);
  for (int i = 0; i < reps; i++) printf("%s%.6Le", i ? ", " : "", Wrep[i]);
  printf("], \"width\": [");
  for (int j = 1; j <= J; j++) printf("%s%.6Le", j > 1 ? ", " : "", width[j] / reps);
  printf("], \"alive\": [");
  for (int j = 1; j <= J; j++) printf("%s%.4Lf", j > 1 ? ", " : "", alive[j] / reps);
  printf("]}\n");
  return 0;
}
