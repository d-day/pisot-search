#!/usr/bin/env python3
"""Exact check of the tail penalty in enum_q.c, both paths (default and ENUM_Q_TP_FAST=1).

usage: python3 check_tp_fast.py [--enum-q PATH] [--instances N] [--seed S] [--workdir DIR]

The tail penalty bounds sum_k w_k r_k^2 from below, where the r_k are the tail
rows of the energy bound: r = b + X g + G x, with X = A_n - x0 the integer being
enumerated and x the unknown later coefficients, |x_i| <= B_i. For a vector rho,
Cauchy-Schwarz with lambda = sw * rho (sw = sqrt(w)) gives, for every such x,

    sum_k (sw_k r_k)^2 >= ( |lambda.(b + X g)| - sum_i |lambda.G_i| B_i )_+^2 / |rho|^2.

enum_q builds rho = rb + X rg by a floating projection and evaluates this bound
with floating sums, so the question is only whether its rounding pads keep the
value it returns at or below the exact right-hand side for its own rho.

This script:
  1. cuts the coefficient block of tp_node_prepare (from `const long double gam`
     to `tp_cf_[n][q][v]=c;`) out of enum_q.c unchanged, wraps it in a harness
     that #includes enum_q.c, so the real tp_pen and the real projection run;
  2. feeds it random tail rows whose entries are exact rationals cst / L^k (as
     tp_build makes them), including near-dependent columns and rows whose
     residual nearly vanishes at an integer X;
  3. dumps rho (rb, rg) and the returned penalties, and checks every penalty
     against the bound above in exact Fraction arithmetic from the exact rows.

Needs gcc. Writes only inside --workdir (default: a new temp directory).
Prints one JSON summary line; exits 1 on any violation.
"""
import argparse, json, os, re, subprocess, sys, tempfile
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ENUM_Q = os.path.join(HERE, '..', '..', 'muse-resume', 'pipeline', 'enum_q.c')
XS = list(range(-40, 41)) + [-1000, 1000, -99999, 99999]

HARNESS = r'''
#define main enum_q_search_main_unused
#include "@ENUM_Q@"
#undef main

static void dump_ld(long double x){ printf(" %La", x); }
static void dump_i128(__int128 v){
  char b[64]; int i = 63, neg = v < 0; unsigned __int128 a = neg ? -(unsigned __int128)v : (unsigned __int128)v;
  b[i] = 0; do { b[--i] = '0' + (int)(a % 10); a /= 10; } while(a);
  if(neg) b[--i] = '-';
  printf(" %s", b + i);
}
static void harness_dump(int nr, const int *rows, const long double *sw, const long double *rb,
                         const long double *rg, int v){
  printf("RHO %d %d", v, nr);
  for(int a=0;a<nr;a++){ printf(" %d", rows[a]); dump_ld(sw[a]); dump_ld(rb[a]); dump_ld(rg[a]); }
  printf("\n");
}

static void harness_prepare(int n, int R, long double *gb, long double *gx, long double G[][TPU],
                            int nv, const int *vars){
  int u = t - n;
#undef TP_PROJECT
@BLOCK@
      harness_dump(nr, rows, sw, rb, rg, v);
    }
  }
}

static unsigned long long rs = 88172645463325252ULL;
static unsigned long long rnd(void){ rs ^= rs << 13; rs ^= rs >> 7; rs ^= rs << 17; return rs; }
static double unif(void){ return (rnd() >> 11) * (1.0 / 9007199254740992.0); }
static double sunif(void){ return 2.0 * unif() - 1.0; }
static __int128 to_i128(long double x){ return (__int128)(x < 0 ? x - 0.5L : x + 0.5L); }

int main(int argc, char **argv){
  int ninst = atoi(argv[1]);
  rs ^= strtoull(argv[2], 0, 10) * 0x9E3779B97F4A7C15ULL;
  int nx = argc - 3;
  for(int inst=0; inst<ninst; inst++){
    L = 4 + (int)(rnd() % 4);
    double scale = pow(10.0, -3.0 + 9.0 * unif());
    // keep every integer below 1e36 in magnitude, as tp_build's guards do
    __int128 pw[64]; pw[0] = 1; int kmax = 0;
    for(int k=1;k<64;k++){ pw[k] = pw[k-1] * L; if((long double)pw[k] * scale * 100.0L > 1e36L) break; kmax = k; }
    int u = 1 + (int)(rnd() % TPU);
    int n = 1 + (int)(rnd() % 20);
    if(n + 1 + u + 1 > kmax) n = kmax - u - 2;
    if(n < 1) continue;
    int Rmax = kmax - n - 1; if(Rmax > 40) Rmax = 40;
    if(Rmax <= u) continue;
    int R = u + 1 + (int)(rnd() % (Rmax - u));
    t = n + u;
    for(int k=0;k<64;k++){ ipowL_[k] = (k <= kmax) ? pw[k] : 0; }
    for(int i=0;i<64;i++){ ipowL_ld_[i] = ipowL_[i] ? i128_ld(ipowL_[i]) : 0.0L;
                           inv_ipowL_[i] = ipowL_[i] ? (1.0L / ipowL_ld_[i]) : 0.0L; }
    tp_nm = 1;
    for(int k=0;k<64;k++){
      double w = (unif() < 0.1) ? 0.0 : (1e-3 + unif()) / (1.0 + k);
      tp_sw_[0][k] = (w > 1e-300) ? sqrtl((long double)w) : 0.0L;
      ck_offt_[0][k] = sunif(); ck_offt_[1][k] = 0.5 * sunif();
      tp_B_[k] = (long double)L * (1.0L + 1e6L * unif());
    }
    int nv = 1 + (int)(rnd() % 2), vars[2] = {0, 1};
    int dep = unif() < 0.3, hole = unif() < 0.4;
    long double y0[TPU]; long long X0 = (long long)(rnd() % 41) - 20;
    for(int i=0;i<u;i++) y0[i] = 3.0L * sunif();
    long double hole_eps = powl(10.0L, -12.0L + 10.0L * unif());   // how nearly it vanishes
    __int128 CST[64], GG[64][TPU+1];
    long double gb[64], gx[64], G[64][TPU];
    for(int r=0;r<R;r++){
      int k = n + 1 + r;
      long double pk = ipowL_ld_[k], col0 = 0;
      for(int i=0;i<=u;i++){
        long double val = scale * sunif();
        if(i == 0) col0 = val;
        if(dep && i >= 2) val = 0.7L * col0 + 1e-9L * scale * sunif();   // near-dependent columns
        GG[r][i] = to_i128(val * pk);
      }
      long double target = scale * sunif();
      if(hole){   // b + X0 g + G y0 ~ 0: the residual nearly vanishes at X = X0
        target = -(long double)X0 * i128_ld(GG[r][0]) / pk;
        for(int i=0;i<u;i++) target -= y0[i] * i128_ld(GG[r][i+1]) / pk;
        target -= ck_offt_[0][k];
        target += hole_eps * scale * sunif();
      }
      CST[r] = to_i128(target * pk);
      long double inv_pk = inv_ipowL_[k];        // as tp_build
      gb[r] = i128_ld(CST[r]) * inv_pk;
      gx[r] = i128_ld(GG[r][0]) * inv_pk;
      for(int i=0;i<u;i++) G[r][i] = i128_ld(GG[r][i+1]) * inv_pk;
    }
    printf("INST %d %d %d %d %d %d %d\n", inst, L, n, u, R, nv, hole ? (int)X0 : 9999);
    for(int r=0;r<R;r++){
      int k = n + 1 + r;
      printf("ROW %d", k); dump_i128(pw[k]); dump_i128(CST[r]);
      for(int i=0;i<=u;i++) dump_i128(GG[r][i]);
      printf(" %a %a", ck_offt_[0][k], ck_offt_[1][k]);
      printf("\n");
    }
    printf("BND"); for(int i=0;i<u;i++) dump_ld(tp_B_[n+1+i]); printf("\n");
    for(int fast=0; fast<2; fast++){
      tp_fast = fast;
      printf("MODE %d\n", fast);
      harness_prepare(n, R, gb, gx, G, nv, vars);
      for(int v=0; v<nv; v++){
        printf("PEN %d", v);
        for(int j=0;j<nx;j++) printf(" %a", tp_pen(n, 0, v, (long double)atoll(argv[3+j])));
        printf("\n");
      }
    }
  }
  return 0;
}
'''


def extract_block(src):
    lines = src.splitlines()
    start = next(i for i, l in enumerate(lines) if 'const long double gam = tp_fast' in l)
    end = next(i for i in range(start, len(lines)) if 'tp_cf_[n][q][v]=c;' in lines[i])
    return '\n'.join(lines[start:end + 1])


_HEX = re.compile(r'([+-]?)0x([0-9a-fA-F]*)\.?([0-9a-fA-F]*)p([+-]?\d+)')


def hexfrac(s):
    """Exact value of a C %a / %La hex float."""
    if s in ('0x0p+0', '-0x0p+0'):
        return Fraction(0)
    m = _HEX.fullmatch(s)
    if not m:
        if s in ('inf', '-inf', 'nan', '-nan'):
            raise ValueError(s)
        raise ValueError(f'bad hex float {s!r}')
    sign, ip, fp, e = m.groups()
    v = Fraction(int((ip or '0') + fp, 16)) * Fraction(2) ** (int(e) - 4 * len(fp))
    return -v if sign == '-' else v


def check(out, xs):
    stats = {'instances': 0, 'evaluations': 0, 'positive': {'0': 0, '1': 0}, 'violations': [],
             'min_slack': {'0': None, '1': None}, 'fast_gt_default': 0, 'fast_le_default': 0,
             'max_fast_over_default': 0.0, 'hole_instances': 0}
    inst = None
    for line in out.splitlines():
        f = line.split()
        if not f:
            continue
        if f[0] == 'INST':
            inst = dict(id=int(f[1]), L=int(f[2]), n=int(f[3]), u=int(f[4]), R=int(f[5]),
                        nv=int(f[6]), hole=int(f[7]) != 9999, rows=[], pens={})
            stats['instances'] += 1
            stats['hole_instances'] += inst['hole']
        elif f[0] == 'ROW':
            k, pk, cst = int(f[1]), int(f[2]), int(f[3])
            u = inst['u']
            g = [int(x) for x in f[4:5 + u]]
            off = [hexfrac(f[5 + u]), hexfrac(f[6 + u])]
            inst['rows'].append(dict(k=k, b=[Fraction(cst, pk) + o for o in off],
                                     g=Fraction(g[0], pk), G=[Fraction(x, pk) for x in g[1:]]))
        elif f[0] == 'BND':
            inst['B'] = [hexfrac(x) for x in f[1:]]
        elif f[0] == 'MODE':
            mode = f[1]
            inst['rho'] = {}
        elif f[0] == 'RHO':
            v, nr = int(f[1]), int(f[2])
            items = f[3:]
            inst['rho'][v] = [(int(items[4 * a]), hexfrac(items[4 * a + 1]), hexfrac(items[4 * a + 2]),
                               hexfrac(items[4 * a + 3])) for a in range(nr)]
        elif f[0] == 'PEN':
            v = int(f[1])
            pens = [hexfrac(x) for x in f[2:]]
            inst['pens'][(mode, v)] = pens
            if v in inst['rho']:
                _check_one(inst, mode, v, pens, xs, stats)
            elif any(p > 0 for p in pens):          # no rho dumped: tp_pen must return 0
                stats['violations'].append(dict(inst=inst['id'], mode=mode, v=v, why='penalty without rho'))
            if mode == '1' and ('0', v) in inst['pens']:
                for pf, pd in zip(pens, inst['pens'][('0', v)]):
                    if pf > 0 or pd > 0:
                        if pf > pd:
                            stats['fast_gt_default'] += 1
                            stats['max_fast_over_default'] = max(stats['max_fast_over_default'],
                                                                 float(pf / pd) if pd > 0 else float('inf'))
                        else:
                            stats['fast_le_default'] += 1
    return stats


def _check_one(inst, mode, v, pens, xs, stats):
    u, rows, B = inst['u'], inst['rows'], inst['B']
    N0 = N1 = N2 = D0 = D1 = D2 = Fraction(0)
    E0 = [Fraction(0)] * u
    E1 = [Fraction(0)] * u
    for r, sw, rb, rg in inst['rho'][v]:
        row = rows[r]
        b, g = row['b'][v], row['g']        # variant v uses ck_offt_[vars[v]] and vars = {0, 1}
        l0, l1 = sw * rb, sw * rg           # lambda = l0 + X l1 (exact)
        N0 += l0 * b; N1 += l0 * g + l1 * b; N2 += l1 * g
        D0 += rb * rb; D1 += rb * rg; D2 += rg * rg
        for i in range(u):
            E0[i] += l0 * row['G'][i]; E1[i] += l1 * row['G'][i]
    for X, pen in zip(xs, pens):
        stats['evaluations'] += 1
        num = abs(N0 + N1 * X + N2 * X * X) - sum(abs(E0[i] + E1[i] * X) * B[i] for i in range(u))
        den = D0 + 2 * D1 * X + D2 * X * X
        exact = num * num / den if num > 0 and den > 0 else Fraction(0)
        if pen > 0:
            stats['positive'][mode] += 1
            slack = float((exact - pen) / exact) if exact > 0 else -1.0
            cur = stats['min_slack'][mode]
            stats['min_slack'][mode] = slack if cur is None else min(cur, slack)
        if pen > exact:
            stats['violations'].append(dict(inst=inst['id'], mode=mode, v=v, X=X,
                                            pen=float(pen), exact=float(exact)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--enum-q', default=DEFAULT_ENUM_Q)
    ap.add_argument('--instances', type=int, default=300)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--workdir')
    ap.add_argument('--cc', default='gcc')
    ap.add_argument('--cflags', default='-O2 -march=native')
    a = ap.parse_args()
    src_path = os.path.abspath(a.enum_q)
    block = extract_block(open(src_path).read())
    wd = a.workdir or tempfile.mkdtemp(prefix='tpfast-')
    os.makedirs(wd, exist_ok=True)
    hsrc = os.path.join(wd, 'tp_harness.c')
    with open(hsrc, 'w') as fh:
        fh.write(HARNESS.replace('@ENUM_Q@', src_path).replace('@BLOCK@', block))
    exe = os.path.join(wd, 'tp_harness')
    subprocess.run([a.cc, *a.cflags.split(), '-w', '-o', exe, hsrc, '-lm'], check=True)
    out = subprocess.run([exe, str(a.instances), str(a.seed), *map(str, XS)], check=True,
                         capture_output=True, text=True).stdout
    with open(os.path.join(wd, 'tp_harness.out'), 'w') as fh:
        fh.write(out)
    st = check(out, XS)
    st['violation_count'] = len(st['violations'])
    st['violations'] = st['violations'][:10]
    st.update(seed=a.seed, cflags=a.cflags, workdir=wd)
    print(json.dumps(st))
    sys.exit(1 if st['violation_count'] else 0)


if __name__ == '__main__':
    main()
