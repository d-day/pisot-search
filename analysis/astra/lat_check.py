#!/usr/bin/env python3
"""Review tools for the integer-lattice tail (docs/INTEGER_LATTICE_TAIL.md, lat_prune in enum_q.c).

  python3 analysis/astra/lat_check.py prunes    # rejected nodes decided again in exact arithmetic
  python3 analysis/astra/lat_check.py broken    # the same test run on deliberately broken versions
  python3 analysis/astra/lat_check.py planted   # real Pisot polynomials must come out of the search

At a node with A_1..A_n fixed, the search already holds the condition

    sum over k > n of w_k (c_k + o_k)^2  <=  T ,        T = bnd_no_tp - req ,

which every valid completion A_(n+1)..A_t meets (c_k are the power sums of the
roots of A, and w_k = -kappa_k >= 0 and o_k are the kernel weights and charge
offsets; this condition is review-list item 6 and is taken as given here).
lat_prune rejects the node when it finds no integer completion that meets it.

  prunes   builds enum_q.c with one change: lat_prune also prints nodes it
           rejects, with T and its weights. Here each printed node is decided
           again from the integers alone. All quantities are rational, so the
           arithmetic is exact: every integer point whose rows k = n+1..2n-1
           (linear in the unknowns) stay within T + 1/2 is listed, and for each
           the full sum to k = 2t-1 is compared with T.
           Nodes come from two places: small cells with the first coefficient
           fixed near its ceiling, and the neighbourhoods of real survivors of
           the production search (analysis/survivor_budgets).
  broken   repeats that on four copies with a deliberate error in the lattice
           step. The test is only worth something if it catches them.
  planted  runs the search on the path of real Pisot unit polynomials (any
           trace) and checks that each one is printed; nodes rejected next to
           them are decided exactly as above.

Needs gcc. Works on a patched copy in a temporary folder; the repository's
enum_q is not touched.
"""
import argparse, collections, json, math, os, subprocess, sys, tempfile, time
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction as Fr
from math import comb

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
ENUM_Q = os.path.join(ROOT, 'muse-resume', 'pipeline', 'enum_q.c')
SURVIVORS = os.path.join(ROOT, 'analysis', 'survivor_budgets', 'recert_results_2026-12-22.jsonl')

# ---------------------------------------------------------------- the patch

OLD_PRUNE = '''static inline int lat_prune(int n, int tp_nv, const int *tp_vars, const double *tp_req,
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
}'''
# The same function, which also records what it did. Sampling is set by the environment:
# LATD_EVERY (print every this many rejected nodes), LATD_MAX (at most this many), LATD_EXIT=1
# (stop the run once LATD_MAX are printed).
NEW_PRUNE = '''static long long latd_calls=0, latd_count=0, latd_partial=0, latd_printed=0, latd_every_=0, latd_max_=0;
static int latd_hdr=0, latd_exit_=0;
static void latd_p128(__int128 v){
  char b[48]; int i=0;
  if(v<0){ fputc('-',stderr); v=-v; }
  if(v==0) b[i++]='0';
  while(v>0){ b[i++]=(char)('0'+(int)(v%10)); v/=10; }
  while(i>0) fputc(b[--i],stderr);
}
static void latd_summary(void){
  fprintf(stderr,"LATR %.3e %.3e %lld %lld %.3e %lld\\n",latd_ry,latd_rs,latd_calls,latd_count,latd_oq,latd_partial);
}
static inline int lat_prune(int n, int tp_nv, const int *tp_vars, const double *tp_req,
                            double tp_p[4][2], long double X, double cn, long double cn_ld,
                            int *mask_io, const int *tp_bit){
  if(tp_nv <= 0) return 0;
  int dead = 1, any_quad = 0, checked = 0;
  int cm = mask_io ? *mask_io : 0;
  int cm_in = cm;
  long double an_ld = (lat_x0_[n] + X) / (long double)L;
  int ctx_inited = 0;
  lat_ctx_t ctx;
  double d_bn[2]={0,0}, d_S[2]={0,0}, d_p[2]={0,0}; int d_st[2]={-1,-1}, d_m=0;
  latd_calls++;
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
    d_bn[v]=bnd_no_tp; d_S[v]=S; d_p[v]=tp_p[0][v]; d_m=m;
    if(S >= lat_slack){ dead = 0; break; }
    if(S < 0.0){ d_st[v]=0; if(mask_io) cm &= ~tp_bit[v]; continue; }  // already dead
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
    for(int z=0;z<lc->u;z++){
      ctx.y[z] = lc->y0[z] + lc->y1[z] * (double)X;
      double mg = fabs(lc->y0[z]) + fabs(lc->y1[z] * (double)X);
      double ab = lc->a0[z] + lc->a1[z] * fabs((double)X) + lc->a2[z];
      double rr = (4.5e-16*mg + 3.5e-18*ab) / (lc->err[z] + 1e-7*(fabs(ctx.y[z]) + 1.0));
      if(rr > latd_ry) latd_ry = rr;
    }
    if(lat_dfs(&ctx, lc->u - 1, S)){ dead = 0; break; }
    if(mask_io) cm &= ~tp_bit[v];
    d_st[v] = ctx.quad_killed ? 2 : 1;
    if(ctx.quad_killed) any_quad = 1;
  }
  if(!checked) return 0;
  if(mask_io) *mask_io = cm;
  int lost_mask = mask_io ? (cm_in & ~cm) : 0;
  int d_nrec = 0;
  for(int v=0; v<tp_nv; v++) if(d_st[v] >= 0) d_nrec++;
  if(dead){ lat_prunes++; if(any_quad) lat_quad_prunes++; latd_count++; }
  else if(mask_io && lost_mask && d_nrec > 0){ latd_partial++; }
  if(d_nrec > 0 && (dead || (mask_io && lost_mask))){
    if(!latd_every_){
      const char *e_=getenv("LATD_EVERY"); latd_every_ = (e_ && e_[0]) ? atoll(e_) : 1;
      if(latd_every_ < 1) latd_every_ = 1;
      e_=getenv("LATD_MAX"); latd_max_ = (e_ && e_[0]) ? atoll(e_) : 0;
      e_=getenv("LATD_EXIT"); latd_exit_ = (e_ && e_[0]=='1');
    }
    long long seq = dead ? latd_count : latd_partial;
    if(latd_printed < latd_max_ && seq % latd_every_ == 0){
      if(!latd_hdr){
        latd_hdr=1;
        fprintf(stderr,"LATW %d %d\\n",d_m,ck_M_[d_m]);
        for(int k=1;k<64;k++) fprintf(stderr,"LATK %d %.17g %.17g %.17g\\n",k,ck_kap_T_[k][d_m],ck_offt_[0][k],ck_offt_[1][k]);
      }
      fprintf(stderr,"LAT %d %d |",n,d_nrec);
      for(int k=1;k<=n;k++){ fputc(' ',stderr); latd_p128(AZ_[k]); }
      for(int v=0;v<tp_nv;v++) if(d_st[v] >= 0)
        fprintf(stderr," | %d %d %.17g %.17g %.17g %.17g",tp_vars[v],d_st[v],d_bn[v],tp_req[v],d_p[v],d_S[v]);
      fprintf(stderr,"\\n");
      if(++latd_printed >= latd_max_ && latd_exit_){ latd_summary(); fflush(stdout); exit(0); }
    }
  }
  return dead ? 1 : 0;
}'''

OLD_TPU = '#define TPU 8\n'
NEW_TPU = OLD_TPU + 'static double latd_rs=0.0, latd_ry=0.0, latd_oq=0.0;\n'
# how far the stored basis is from orthonormal, and the size of the terms each coordinate sums
OLD_CAP = '''            lc->err[z] = (double)ez + 1e-7;
          }
          if(!isfinite(lc->y0[z]) || !isfinite(lc->y1[z]) || !isfinite(lc->err[z])) lc->ok = 0;
        }
        if(lc->ok) lat_ready_[n] = 1;'''
NEW_CAP = '''            lc->err[z] = (double)ez + 1e-7;
          }
          if(!isfinite(lc->y0[z]) || !isfinite(lc->y1[z]) || !isfinite(lc->err[z])) lc->ok = 0;
        }
        { for(int z=0;z<u;z++){
            for(int y=0;y<=z;y++){
              long double d_=0.0L;
              for(int a=0;a<nr;a++) d_ += (long double)Qd[z][a]*(long double)Qd[y][a];
              double e_ = (double)fabsl(d_ - (y==z ? 1.0L : 0.0L)); if(e_ > latd_oq) latd_oq = e_;
            }
            long double ag_=0.0L;
            for(int i=0;i<u;i++){
              long double s_=0.0L;
              for(int a=0;a<nr;a++) s_ += fabsl((long double)Qd[z][a]*C[i][a]);
              ag_ += s_*tp_B_[n+1+i];
            }
            lc->a2[z] = (double)ag_;
          } }
        if(lc->ok) lat_ready_[n] = 1;'''
OLD_STRUCT = '''  double R[TPU][TPU], y0[TPU], y1[TPU], err[TPU];
} lat_coef_t;'''
NEW_STRUCT = '''  double R[TPU][TPU], y0[TPU], y1[TPU], err[TPU];
  double a0[TPU], a1[TPU], a2[TPU];
} lat_coef_t;'''
OLD_COPY = '          memcpy(lc->y1, l0->y1, sizeof(lc->y1));'
NEW_COPY = OLD_COPY + '\n          memcpy(lc->a1, l0->a1, sizeof(lc->a1));'
OLD_DOT = '''          long double s0=0.0L;
          for(int a=0;a<nr;a++){
            s0 += (long double)Qd[z][a] * sw_bb[a];
          }
          lc->y0[z] = (double)s0;
          if(v == 0){
            for(int i=0;i<u;i++) lc->R[z][i] = (i >= z) ? Rd[z][i] : 0.0;
            long double s1=0.0L, ez=0.0L;
            for(int a=0;a<nr;a++) s1 += (long double)Qd[z][a] * sw_gx[a];'''
NEW_DOT = '''          long double s0=0.0L, as0_=0.0L;
          for(int a=0;a<nr;a++){
            s0 += (long double)Qd[z][a] * sw_bb[a];
            as0_ += fabsl((long double)Qd[z][a] * sw_bb[a]);
          }
          lc->a0[z] = (double)as0_;
          lc->y0[z] = (double)s0;
          if(v == 0){
            for(int i=0;i<u;i++) lc->R[z][i] = (i >= z) ? Rd[z][i] : 0.0;
            long double s1=0.0L, ez=0.0L, as1_=0.0L;
            for(int a=0;a<nr;a++){ s1 += (long double)Qd[z][a] * sw_gx[a]; as1_ += fabsl((long double)Qd[z][a] * sw_gx[a]); }
            lc->a1[z] = (double)as1_;'''
OLD_DFS_EZ = '''  double ez = lc->err[z] + 1e-7 * (fabs(ctx->y[z]) + 1.0);
  double rzz = lc->R[z][z];'''
# rounding of the search coordinate: the sum s and the later s + rzz*x, where |rzz*x| is about |s|
NEW_DFS_EZ = OLD_DFS_EZ + '''
  { double mg = fabs(ctx->y[z]);
    for(int i=z+1;i<ctx->u;i++) mg += fabs(lc->R[z][i] * (double)ctx->x[i]);
    double rr = 1e-15*mg/ez; if(rr > latd_rs) latd_rs = rr; }'''
OLD_ARGS = '  if(argc==6) max_nodes=atoll(argv[5]);'
NEW_ARGS = OLD_ARGS + '\n  { const char *e_=getenv("LATD_MAX_NODES"); if(e_ && e_[0]) max_nodes=atoll(e_); }'
OLD_END = '  long long tot=0; for(int k=1;k<=t;k++) tot+=nodes[k];'
NEW_END = '  latd_summary();\n' + OLD_END

# deliberate errors, applied to the patched text
BROKEN = {
    'search radius a quarter of the right one': (
        'double S = bnd - tp_req[v] + 1e-5*(1.0 + fabs(bnd)) + 1e-4;',
        'double S = 0.25*(bnd - tp_req[v]);'),
    'tail penalty subtracted three times': (
        'double bnd = bnd_no_tp - tp_p[0][v];\n    double S',
        'double bnd = bnd_no_tp - 3.0*tp_p[0][v];\n    double S'),
    'only the nearest integer tried at each level': (
        '    if(nc == 0) break;\n    for(int ci=0;ci<nc;ci++){\n      long long xv = cands[ci];',
        '    if(nc == 0 || step > 0) break;\n    for(int ci=0;ci<nc;ci++){\n      long long xv = cands[ci];'),
    'quadratic rows allowed a quarter of the right total': (
        'double max_pen = ctx->max_pen;',
        'double max_pen = 0.25*(ctx->bnd_no_tp - ctx->req);'),
}


def build(tmp, name, extra=None):
    src = open(ENUM_Q).read()
    for old, new in ((OLD_PRUNE, NEW_PRUNE), (OLD_TPU, NEW_TPU), (OLD_CAP, NEW_CAP), (OLD_DFS_EZ, NEW_DFS_EZ),
                     (OLD_STRUCT, NEW_STRUCT), (OLD_COPY, NEW_COPY), (OLD_DOT, NEW_DOT), (OLD_ARGS, NEW_ARGS), (OLD_END, NEW_END)):
        assert src.count(old) == 1, 'enum_q.c is not the text this test was written for:\n' + old[:80]
        src = src.replace(old, new)
    if extra:
        assert src.count(extra[0]) == 1, extra[0]
        src = src.replace(extra[0], extra[1])
    c = os.path.join(tmp, name + '.c')
    with open(c, 'w') as f:
        f.write(src)
    exe = os.path.join(tmp, name)
    subprocess.run(['gcc', '-O3', '-fno-math-errno', '-march=native', '-o', exe, c, '-lm'], check=True)
    return exe


def ceiling_num(case, delta, t, L, k=2):
    """Twice the ceiling on e_1, as worker.py passes it (ceiling_frac in factor_branch.py)."""
    return 4 * t + 2 * delta - 2 * (k + (1 if case == 'A' else 0)) - L


def mode_parts(mode):
    return ('A', 1) if mode == 'A1B0' else (mode[0], int(mode[1]))


def search(exe, mode, t, L, num, pins, k=2, **env):
    full = dict(os.environ, ENUM_Q_MODE=mode, ENUM_Q_TRACE=str(k), **{a: str(b) for a, b in env.items()})
    return subprocess.run([exe, str(t), str(L), str(num), '2'] + [str(v) for v in pins],
                          env=full, capture_output=True, text=True)


def window_pins(E, t, free, half):
    """E_1..E_(t-free) fixed, the last `free` levels within `half` of E."""
    pins = []
    for i in range(1, t + 1):
        r = half if i > t - free else 0
        pins += [max(1, E[i] - r), E[i] + r]
    return pins


def printed(proc, Q):
    want = [str(v) for v in Q]
    return any(line.split() == want for line in proc.stdout.splitlines())


# ---------------------------------------------------------------- exact decision of one node

def scaled_sums(t, L, A, upto):
    """S_k = L^k c_k for k = 0..upto, c_k the power sums of the roots of
    A_0 x^2t + A_1 x^(2t-1) + ... (A_0 = L, A_j = A_(2t-j)), by Newton's identities in integers."""
    A = list(A) + [A[2 * t - j] for j in range(t + 1, 2 * t)]
    Lp = [1]
    for _ in range(upto):
        Lp.append(Lp[-1] * L)
    S = [2 * t]
    for k in range(1, upto + 1):
        S.append(-k * A[k] * Lp[k - 1] - sum(A[j] * Lp[j - 1] * S[k - j] for j in range(1, k)))
    return S


def exact_node(t, L, n, Apre, w, off, T, tp_p, room=Fr(1, 2), cap=200000):
    """Decide a node in exact arithmetic.

    Returns (smallest full sum minus T over the integer points listed, or None if no
    point has its linear rows within T + room; number of points listed; exact least
    value of the linear rows over real points, minus tp_p)."""
    u = t - n
    klim = min(2 * t - 1, 63)
    Lp = [L ** k for k in range(klim + 1)]
    lin = [k for k in range(n + 1, min(2 * n - 1, 63) + 1) if w[k] > 0]
    full = [k for k in range(n + 1, klim + 1) if w[k] > 0]
    base = [L] + Apre
    S0 = scaled_sums(t, L, base + [0] * u, klim)
    Su = [scaled_sums(t, L, base + [int(i == j) for j in range(u)], klim) for i in range(u)]
    probe = [2, -3, 5, -7, 11, -13, 17, -19][:u]
    Sp = scaled_sums(t, L, base + probe, klim)
    for k in lin:                                    # rows n+1..2n-1 are linear in the unknowns
        assert Sp[k] == S0[k] + sum(probe[i] * (Su[i][k] - S0[k]) for i in range(u)), 'row not linear'
    beta = {k: Fr(S0[k], Lp[k]) + off[k] for k in lin}
    gam = {k: [Fr(Su[i][k] - S0[k], Lp[k]) for i in range(u)] for k in lin}
    M = [[sum(w[k] * gam[k][i] * gam[k][j] for k in lin) for j in range(u)] for i in range(u)]
    h = [sum(w[k] * beta[k] * gam[k][i] for k in lin) for i in range(u)]
    c0 = sum(w[k] * beta[k] ** 2 for k in lin)
    # sum = c_min + sum_i d_i (x_i + row_i . x_(i+1).. + const_i)^2 , eliminating x_0, x_1, ... in turn
    steps = []
    for i in range(u):
        d = M[i][i]
        if d <= 0:
            return 'degenerate', 0, None
        steps.append((d, [M[i][j] / d for j in range(u)], h[i] / d))
        c0 -= h[i] * h[i] / d
        for a in range(i + 1, u):
            h[a] -= M[i][a] * h[i] / d
        for a in range(i + 1, u):
            for b in range(a, u):
                M[a][b] -= M[i][a] * M[i][b] / d
                M[b][a] = M[a][b]
    assert c0 >= 0
    box = [L * comb(2 * t, n + 1 + i) for i in range(u)]
    x = [0] * u
    best, count = [None], [0]

    def tail_full(xs):
        S = scaled_sums(t, L, base + list(xs), klim)
        return sum(w[k] * (Fr(S[k], Lp[k]) + off[k]) ** 2 for k in full)

    def rec(i, left):
        d, row, const = steps[i]
        s = const + sum(row[j] * x[j] for j in range(i + 1, u))
        centre = round(-s)
        width = int(math.sqrt(float(left / d))) + 2
        for xi in range(centre - width, centre + width + 1):
            cost = d * (xi + s) ** 2
            if cost > left:
                continue
            x[i] = xi
            if i == 0:
                count[0] += 1
                if count[0] > cap:
                    raise OverflowError
                if all(abs(x[j]) <= box[j] for j in range(u)):
                    m = tail_full(x) - T
                    if best[0] is None or m < best[0]:
                        best[0] = m
            else:
                rec(i - 1, left - cost)

    if T + room - c0 >= 0:
        rec(u - 1, T + room - c0)
    return best[0], count[0], c0 - tp_p


UNSOUND = 'UNSOUND: a rejected node has an integer point that meets the condition'


def check_run(stderr, t, L, stat, track):
    """Decide again every node printed in one run. Returns the number of calls of the lattice step."""
    kap, off = {}, {0: {}, 1: {}}
    lines, calls = [], 0
    for line in stderr.splitlines():
        f = line.split()
        if line.startswith('LATK '):
            k = int(f[1])
            kap[k] = Fr(float(f[2]))
            off[0][k], off[1][k] = Fr(float(f[3])), Fr(float(f[4]))
        elif line.startswith('LATR '):
            track['ry'] = max(track['ry'], float(f[1]))
            track['rs'] = max(track['rs'], float(f[2]))
            calls = int(f[3])
            stat['calls of the lattice step'] += calls
            stat['nodes it rejected'] += int(f[4])
            track['oq'] = max(track['oq'], float(f[5]))
            if len(f) > 6:
                stat['partial mask losses'] += int(f[6])
        elif line.startswith('LAT '):
            lines.append(line)
    w = {k: (-v if -v > Fr(1e-300) else Fr(0)) for k, v in kap.items()}
    for line in lines:
        parts = line[4:].split('|')
        n, nv = (int(v) for v in parts[0].split())
        Apre = [int(v) for v in parts[1].split()]
        assert len(Apre) == n and len(parts) == 2 + nv
        stat['rejected nodes decided again'] += 1
        stat[f'  t = {t}'] += 1
        stat[f'  with {t - n} unknown coefficients'] += 1
        for part in parts[2:]:
            vv, st, bn, req, tp, S = part.split()
            vv, st = int(vv), int(st)
            T = Fr(float(bn)) - Fr(float(req))
            try:
                best, count, gap = exact_node(t, L, n, Apre, w, off[vv], T, Fr(float(tp)))
            except OverflowError:
                stat['NOT DECIDED: too many points'] += 1
                continue
            if best == 'degenerate':
                stat['NOT DECIDED: dependent columns'] += 1
                continue
            stat['variants decided'] += 1
            stat[{0: '  rejected by the tail penalty alone', 1: '  rejected by the lattice search',
                  2: '  rejected with the quadratic rows'}[st]] += 1
            track['points'] += count
            track['gap'] = min(track['gap'], gap)
            if gap < 0:
                stat['TAIL PENALTY ABOVE THE EXACT LEAST VALUE'] += 1
            if best is None:
                stat['  no integer point within T + 1/2'] += 1
            else:
                track['closest'] = min(track['closest'], best)
                if best <= 0:
                    stat[UNSOUND] += 1
                    track['bad'].append((t, L, n, Apre, vv, float(best)))
    return calls


def new_track():
    return {'ry': 0.0, 'rs': 0.0, 'oq': 0.0, 'gap': Fr(10 ** 9), 'closest': Fr(10 ** 9),
            'points': 0, 'bad': []}


def merge_track(dst, src):
    dst['ry'] = max(dst['ry'], src['ry'])
    dst['rs'] = max(dst['rs'], src['rs'])
    dst['oq'] = max(dst['oq'], src['oq'])
    dst['gap'] = min(dst['gap'], src['gap'])
    dst['closest'] = min(dst['closest'], src['closest'])
    dst['points'] += src['points']
    dst['bad'].extend(src['bad'])


def _worker_count(workers):
    return (os.cpu_count() or 1) if workers == 0 else max(1, workers)


def _cell_task(args):
    exe, mode, t, L, num, E1, nodes, every, max_lines, lat_u = args
    stat, track = collections.Counter(), new_track()
    t0 = time.time()
    extra_env = {'ENUM_Q_LAT_U': lat_u} if lat_u is not None else {}
    proc = search(exe, mode, t, L, num, [E1, E1], LATD_MAX_NODES=nodes, LATD_EVERY=every,
                  LATD_MAX=max_lines, LATD_EXIT=1, **extra_env)
    t1 = time.time()
    calls = check_run(proc.stderr, t, L, stat, track)
    stat['runs on small cells'] += 1
    stat['  small-cell runs that reach the lattice step'] += calls > 0
    msg = (f'{mode} t={t} L={L} E1={E1}: {calls} calls, '
           f'{stat["rejected nodes decided again"]} nodes decided, search {t1 - t0:.1f} s, '
           f'check {time.time() - t1:.1f} s')
    return stat, track, msg


def _survivor_task(args):
    exe, row, free, window, near_every, near_lines, lat_u = args
    stat, track = collections.Counter(), new_track()
    case, delta, t, L, Q = row['case'], row['delta'], row['t'], row['L'], row['Q']
    E = [(-1) ** i * Q[i] for i in range(t + 1)]
    own = f'{case}{delta}'
    mode = 'A1B0' if own in ('A1', 'B0') else own        # as worker.py runs it
    t0 = time.time()
    extra_env = {'ENUM_Q_LAT_U': lat_u} if lat_u is not None else {}
    proc = search(exe, mode, t, L, ceiling_num(case, delta, t, L), window_pins(E, t, free, window),
                  LATD_EVERY=near_every, LATD_MAX=near_lines, **extra_env)
    t1 = time.time()
    calls = check_run(proc.stderr, t, L, stat, track)
    stat['runs next to production survivors'] += 1
    stat['  survivor runs that reach the lattice step'] += calls > 0
    was_printed = printed(proc, Q)
    stat['  survivor printed again'] += was_printed
    if not was_printed:
        off_env = dict(extra_env, ENUM_Q_LAT=0)
        off_proc = search(exe, mode, t, L, ceiling_num(case, delta, t, L), window_pins(E, t, free, window),
                          LATD_EVERY=near_every, LATD_MAX=near_lines, **off_env)
        off_printed = printed(off_proc, Q)
        tag = ('MISSING_WITH_LAT_ONLY' if off_printed else 'MISSING_WITH_AND_WITHOUT_LAT')
        print(f'{tag} {mode} t={t} L={L} delta={delta} Q={Q}', flush=True)
        stat[f'  missing ({tag})'] += 1
    msg = (f'{mode} t={t} L={L} survivor: {calls} calls, '
           f'{stat["rejected nodes decided again"]} nodes decided, search {t1 - t0:.1f} s, '
           f'check {time.time() - t1:.1f} s')
    return stat, track, msg


def run_cells(exe, a, stat, track):
    """Small cells at trace -2, the first coefficient fixed just below its ceiling."""
    tasks = []
    for mode in a.modes.split():
        case, delta = mode_parts(mode)
        for cell in a.cells.split():
            t, L = (int(v) for v in cell.split(','))
            num = ceiling_num(case, delta, t, L)
            top = (L * num + 1) // 2 - 1                     # the largest E_1 below the ceiling
            for below in a.below.split():
                E1 = top - int(below)
                if num <= 0 or E1 < 1:
                    continue
                tasks.append((exe, mode, t, L, num, E1, a.nodes, a.every, a.max_lines, a.lat_u))
    nw = _worker_count(a.workers)
    if nw == 1:
        results = map(_cell_task, tasks)
        for st, tr, msg in results:
            stat.update(st)
            merge_track(track, tr)
            if a.verbose:
                print(msg, flush=True)
    else:
        with ProcessPoolExecutor(max_workers=nw) as pool:
            for st, tr, msg in pool.map(_cell_task, tasks):
                stat.update(st)
                merge_track(track, tr)
                if a.verbose:
                    print(msg, flush=True)


def run_survivors(exe, a, stat, track):
    """The neighbourhood of real survivors of the production search (trace -2)."""
    rows = [json.loads(line) for line in open(a.survivors)]
    tasks = [(exe, row, a.free, a.window, a.near_every, a.near_lines, a.lat_u)
             for row in rows[::a.stride]]
    nw = _worker_count(a.workers)
    if nw == 1:
        results = map(_survivor_task, tasks)
        for st, tr, msg in results:
            stat.update(st)
            merge_track(track, tr)
            if a.verbose:
                print(msg, flush=True)
    else:
        with ProcessPoolExecutor(max_workers=nw) as pool:
            for st, tr, msg in pool.map(_survivor_task, tasks):
                stat.update(st)
                merge_track(track, tr)
                if a.verbose:
                    print(msg, flush=True)


def report(stat, track):
    for key in stat:
        print(f'{stat[key]:9d}  {key}')
    print(f'{track["points"]:9d}  integer points listed and summed exactly')
    if track['closest'] < 10 ** 9:
        print(f'smallest (full sum - T) over those points: {float(track["closest"]):.3e}')
    print(f'smallest (exact least value of the linear rows - tail penalty used): {float(track["gap"]):.3e}')
    print(f'largest rounding in the rows and in y = y0 + y1 X, as a share of the allowance: {track["ry"]:.3e}')
    print(f'largest rounding in the sum over fixed unknowns, as a share of the allowance: {track["rs"]:.3e}')
    print(f'stored basis, largest departure from orthonormal: {track["oq"]:.3e}')
    for b in track['bad'][:5]:
        print('  example:', b)


def failures(stat):
    return sum(v for k, v in stat.items()
               if k.startswith(('UNSOUND', 'NOT DECIDED', 'TAIL PENALTY', 'LOST'))
               or 'MISSING_WITH_LAT_ONLY' in k)


def cmd_prunes(a):
    exe = build(tempfile.mkdtemp(prefix='lat_check_'), 'enum_q')
    stat, track = collections.Counter(), new_track()
    run_cells(exe, a, stat, track)
    run_survivors(exe, a, stat, track)
    report(stat, track)
    return 1 if failures(stat) else 0


def cmd_broken(a):
    tmp = tempfile.mkdtemp(prefix='lat_check_')
    missed = 0
    for name, change in BROKEN.items():
        exe = build(tmp, 'broken', change)
        stat, track = collections.Counter(), new_track()
        run_cells(exe, a, stat, track)
        run_survivors(exe, a, stat, track)
        print(f'{name}: {stat["rejected nodes decided again"]} rejected nodes decided again, '
              f'{stat[UNSOUND]} found wrong', flush=True)
        missed += stat[UNSOUND] == 0
    print(f'{missed} of {len(BROKEN)} broken versions went unnoticed')
    return 1 if missed else 0


# ---------------------------------------------------------------- planted polynomials

def cmd_planted(a):
    import planted_check as pc
    exe = build(tempfile.mkdtemp(prefix='lat_check_'), 'enum_q')
    stat, track = collections.Counter(), new_track()
    gen = pc.sources(argparse.Namespace(coef=0, random=0, family_n=a.family_n, seed=1))
    for src, P in gen:
        if len(P) - 1 < 14 or not pc.is_pisot(P):
            continue
        st = pc.setup(P)
        if isinstance(st, str) or st[2][0] <= 0:
            continue
        case, delta, Q, k = st
        L, t = Q[0], len(Q) - 1
        if not 6 <= t <= 30:
            continue
        E = [(-1) ** i * Q[i] for i in range(t + 1)]
        assert all(e > 0 for e in E)
        own = f'{case}{delta}'
        stat['real Pisot unit polynomials with t >= 6'] += 1
        stat[f'  case {own}'] += 1
        stat[f'  L = {L}' if L <= 3 else '  L >= 4'] += 1
        stat['  trace below zero' if k > 0 else '  trace zero or above'] += 1
        num = ceiling_num(case, delta, t, L, k)
        assert 2 * E[1] < L * num, 'e_1 is not below the ceiling'
        for mode in [own] + (['A1B0'] if own in ('A1', 'B0') else []):
            for kind in ('pinned', 'window'):
                pins = window_pins(E, t, a.free if kind == 'window' else 0, a.window)
                env = dict(LATD_EVERY=a.near_every, LATD_MAX=a.near_lines)
                if a.lat_u is not None:
                    env['ENUM_Q_LAT_U'] = a.lat_u
                proc = search(exe, mode, t, L, num, pins, k, **env)
                calls = check_run(proc.stderr, t, L, stat, track)
                stat[f'runs, {kind}'] += 1
                stat[f'  lattice step called in a {kind} run'] += calls > 0
                if printed(proc, Q):
                    stat[f'  polynomial printed, {kind}'] += 1
                    continue
                off = search(exe, mode, t, L, num, pins, k, ENUM_Q_LAT=0)
                key = ('LOST with the lattice step, printed without it' if printed(off, Q)
                       else 'LOST with and without the lattice step (another test rejects it)')
                stat[key] += 1
                print(key, mode, kind, 'trace', -k, P, flush=True)
    report(stat, track)
    return 1 if failures(stat) else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['prunes', 'broken', 'planted'])
    ap.add_argument('--modes', default='A0 A1 B0 B1 A1B0')
    ap.add_argument('--cells', default='6,2 7,2 8,3 9,3 10,4 11,3', help='"t,L t,L ..."')
    ap.add_argument('--below', default='1 2 3 5 8', help='E_1 this far below its largest allowed value')
    ap.add_argument('--nodes', type=int, default=200_000, help='node cap per level in each small-cell run')
    ap.add_argument('--every', type=int, default=7, help='small cells: print every this many rejected nodes')
    ap.add_argument('--max-lines', type=int, default=40, help='small cells: printed nodes per run')
    ap.add_argument('--survivors', default=SURVIVORS)
    ap.add_argument('--stride', type=int, default=1, help='use every this many survivors')
    ap.add_argument('--free', type=int, default=5, help='levels left free around a polynomial')
    ap.add_argument('--window', type=int, default=6, help='half-width of the free levels')
    ap.add_argument('--near-every', type=int, default=1, help='near a polynomial: print every this many')
    ap.add_argument('--near-lines', type=int, default=12, help='near a polynomial: printed nodes per run')
    ap.add_argument('--family-n', type=int, default=34)
    ap.add_argument('--lat-u', type=int, default=None, help='override ENUM_Q_LAT_U when running enum_q')
    ap.add_argument('--workers', type=int, default=1, help='parallel worker processes (0 = all CPUs)')
    ap.add_argument('--verbose', action='store_true')
    a = ap.parse_args()
    t0 = time.time()
    rc = {'prunes': cmd_prunes, 'broken': cmd_broken, 'planted': cmd_planted}[a.cmd](a)
    print(f'{time.time() - t0:.0f} s')
    return rc


if __name__ == '__main__':
    sys.exit(main())
