"""Exact test of the (Q~, W~) structure on real Pisot units (any trace).
usage: python qw_check.py LIB seconds [seed]
Checks, for each unit: H(0) = -L; deg W~ = deg Q~ = t+e+delta, lc W~ = 2; Q~ = y W~ mod 2;
strict interlacing y~_1 < v_1 < ... < y~_m < v_m; sum v = 2t - k + 3e + delta - L/2 (exact);
residues of W~/Q~ positive with sum F (float); |n| = |Res_y(Q,W)| / 2^(t-[B0]) (exact integers)."""
import sys, random, time, json
sys.path.insert(0, sys.argv[1])
import numpy as np
from fractions import Fraction as Fr
from math import isqrt
import qw_tools as T


def is_pisot(c):
    r = np.roots(c); a = np.abs(r)
    if np.sum(a > 1 + 1e-9) != 1 or np.sum(np.abs(a - 1) <= 1e-7) != 0:
        return False
    b = r[np.argmax(a)]
    return abs(b.imag) < 1e-9 and b.real > 1


def family(S):
    def br(p): return [1]*p
    prod = [1]
    for p in S: prod = T.pmul(prod, br(p))
    Tt = T.pmul([1, -1, 0], prod)
    sm = T.pmul(T.pmul([2, 0, -2], [1, -1]), prod)
    for p in S:
        rest = [1]
        for q in S:
            if q != p: rest = T.pmul(rest, br(q))
        term = T.pmul(T.pmul([1]+[0]*(p-1)+[1], [1, 0]), rest)
        sm = T.padd(sm, [-x for x in term])
    sm = T.padd(sm, T.pmul(T.pmul([1, 1], [1, 0]), prod))
    num = T.padd(sm, [-x for x in Tt])
    P = T.strip([x//2 for x in num])
    if P[0] < 0: P = [-x for x in P]
    return P


def check(P, verbose=False):
    o = T.decompose(P)
    e, dl, L, t, k, s = o['e'], o['dl'], o['L'], o['t'], o['k'], o['s']
    Q, W, Wt, Qt = o['Q'], o['W'], o['Wt'], o['Qt']
    assert t >= 1, 't < 1'
    m = t + e + dl
    res = {}
    res['H(0)=-L'] = (o['sigma']*(-1)**e == -1)
    res['degrees'] = (len(Wt)-1 == m and len(Qt)-1 == m and Wt[0] == 2 and Qt[0] == L)
    yW = T.pmul(Wt, [1, 0])
    diff = T.padd(yW, [-x for x in [0]+Qt])
    res['Qt=yWt mod 2'] = all(x % 2 == 0 for x in diff)
    res['sum v'] = (Fr(-Wt[1], 2) == Fr(2*t - k + 3*e + dl) - Fr(L, 2))
    yr = np.roots(Qt); vr = np.roots(Wt)
    ok_real = np.max(np.abs(yr.imag)) < 1e-6 and np.max(np.abs(vr.imag)) < 1e-6
    yr = np.sort(yr.real); vr = np.sort(vr.real)
    res['real roots'] = bool(ok_real)
    res['interlace'] = bool(ok_real and all(yr[i] < vr[i] for i in range(m)) and all(vr[i] < yr[i+1] for i in range(m-1)))
    res['roots in [0,4]'] = bool(yr[0] > -1e-9 and yr[-1] < 4+1e-9)
    A1 = o['H0'][1]
    F = 2.0*(A1 - L*(k+e-dl))/(L*L) - 1.0
    dQ = np.polyder(np.array(Qt, float))
    rho = [-np.polyval(Wt, y)/np.polyval(dQ, y) for y in yr]
    res['masses>0'] = bool(min(rho) > 0)
    res['sum masses=F'] = bool(abs(sum(rho)-F) < 1e-6*max(1, abs(F)))
    # n
    Pst = P[::-1]
    R = abs(T.resultant(o['H0'], Pst))
    p1, pm1 = abs(T.peval(P, 1)), abs(T.peval(P, -1))
    den = (p1 if not e else 1)*(pm1 if not dl else 1)
    assert R % den == 0
    n2 = R//den; n = isqrt(n2)
    res['n^2 square'] = (n*n == n2)
    rQW = abs(T.resultant(Q, W))
    tp = t - (1 if (e == 0 and dl == 0) else 0)
    res['n=Res/2^t'] = (rQW == n*2**tp)
    o.update(n=n, F=F, vmax=float(vr[-1]), ymax=float(yr[-1]), res=res,
             W0=T.peval(Wt, 0), W1=T.peval(Wt, 1), W2=T.peval(Wt, 2), W3=T.peval(Wt, 3), W4=T.peval(Wt, 4),
             Q0=T.peval(Q, 0), Q1=T.peval(Q, 1), Q2=T.peval(Q, 2), Q3=T.peval(Q, 3), Q4=T.peval(Q, 4))
    return o


if __name__ == '__main__':
    budget = float(sys.argv[2]); seed = int(sys.argv[3]) if len(sys.argv) > 3 else 7
    random.seed(seed)
    units = [[1, -1, -1, 0, 0, 0, 1, 0, -1], family([2, 3, 5, 7]), family([2, 3, 5, 7, 11, 13])]
    seen = set(tuple(u) for u in units)
    t0 = time.time()
    while time.time()-t0 < budget:
        d = random.randint(4, 14)
        r = random.choice((1, 2, 3))
        c = [1]+[random.randint(-r, r) for _ in range(d-1)]+[random.choice((1, -1))]
        if tuple(c) in seen: continue
        if is_pisot(c):
            seen.add(tuple(c)); units.append(c)
    fails = {}; cnt = 0; bycase = {}; out = []; skipped = 0
    for P in units:
        try:
            o = check(P)
        except AssertionError as ex:
            skipped += 1; continue
        if o['t'] < 1: skipped += 1; continue
        cnt += 1
        bycase[o['case']] = bycase.get(o['case'], 0)+1
        for kk, v in o['res'].items():
            if not v:
                fails.setdefault(kk, []).append(P)
        out.append({k: o[k] for k in ('P', 'case', 'L', 't', 'k', 'n', 'F', 'vmax', 'ymax', 'Q', 'Wt',
                                      'W0', 'W1', 'W2', 'W3', 'W4', 'Q0', 'Q1', 'Q2', 'Q3', 'Q4')})
    print('units checked', cnt, 'skipped (structure/t<1)', skipped, 'by case', bycase)
    for kk in ['H(0)=-L', 'degrees', 'Qt=yWt mod 2', 'sum v', 'real roots', 'interlace', 'roots in [0,4]',
               'masses>0', 'sum masses=F', 'n^2 square', 'n=Res/2^t']:
        print('  %-16s failures: %d' % (kk, len(fails.get(kk, []))), fails.get(kk, [])[:2])
    if len(sys.argv) > 4:
        json.dump(out, open(sys.argv[4], 'w'))
