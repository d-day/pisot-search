"""Whole-polynomial AM-GM at complete candidates Q (the stored leaf survivors of t <= 13), with the
resultant lower bound 1 (as used so far) and with the exact resultant identity.  Float arithmetic,
no searcher or verifier involved: this only evaluates an inequality on stored data.
slack >= 0 is necessary for Q to come from a Pisot unit."""
import sys, json, math, collections
sys.path.insert(0, sys.argv[1])
import numpy as np
import pb

def H0_from_Q(Q):                      # Q leading coefficient first; z^t Q((z+1)^2/z)
    t = len(Q)-1
    out = np.zeros(2*t+1)
    sq = np.array([1.0])
    for k, c in enumerate(Q[::-1]):    # c = coefficient of y^k
        # c * z^(t-k) * (z+1)^(2k): ascending coefficients, shifted by t-k
        out[t-k:t-k+len(sq)] += c*sq
        sq = np.convolve(sq, [1.0, 2.0, 1.0])
    return out[::-1]                   # leading first

def evalQ(Q, y):
    v = 0
    for c in Q: v = v*y + c
    return v

def leaf(case, delta, t, L, Q):
    name = case+str(delta)
    e = int(case == 'A')
    J = [j for j in (1, 2, 3) if evalQ(Q, j) == 0]
    mask = sum(1 << (j-1) for j in J)
    cell = pb.Cell(name, L, mask, t=t)
    H0 = H0_from_Q(Q)
    A1 = int(round(H0[1])); F = cell.F(A1)
    U = np.array(Q, float)
    for j in J: U = np.polydiv(U, [1.0, -j])[0]
    ys = np.roots(U)
    if np.max(np.abs(ys.imag)) > 1e-6 or ys.real.min() <= 0 or ys.real.max() >= 4:
        return None
    th = np.arccos(np.clip((2-ys.real)/2, -1, 1))            # w = -z
    pts = np.concatenate([np.exp(1j*th), np.exp(-1j*th)])
    N = len(pts)
    diff = np.abs(pts[:, None]-pts[None, :]); np.fill_diagonal(diff, 1.0)
    logDelta = float(np.sum(np.log(diff)))
    Uint = Q[:]
    for j in J:                                              # exact synthetic division
        o = [Uint[0]]
        for c in Uint[1:-1]: o.append(c + j*o[-1])
        Uint = o
    X = [abs(evalQ(Uint, j)) for j in range(5)]
    q0, q4 = abs(evalQ(Q, 0)), abs(evalQ(Q, 4))
    d = 2*t+2+e+delta
    base = (d+N)*math.log(L) + logDelta + sum(cell.r[j]*math.log(X[j]/L) for j in range(5))
    # pole masses with nu = 1; parity bonus at the endpoint pole
    pi = [1.0]*5
    if q0 % 2 == 0:
        if name == 'B1': pi[0] = 2.0
        if name == 'A0': pi[4] = 2.0
    endp = sum(cell.alpha[j]*pi[j]/X[j] for j in (0, 4) if cell.take[j])
    strip = [(cell.alpha[j]/X[j]) for j in J]
    rem = F - endp - sum(strip)
    old = -math.inf if rem <= 0 else N*math.log(rem/N) + base
    # identity: log num = (1-e) log(|Q(4)|/2^b) + (1-delta) log(|Q(0)|/2^b), minus 2 sum log nu, nu >= 1 free
    b = cell.B0
    lognum = (1-e)*(math.log(q4) - b*math.log(2)) + (1-delta)*(math.log(q0) - b*math.log(2))
    best = -math.inf
    grids = [np.exp(np.linspace(0, 6, 400))]*len(J)
    if not J:
        new = old - lognum
    else:
        # maximise N log((F - endp - sum a_j nu_j)/N) + 2 sum log nu_j over nu_j >= 1 (coordinate ascent, concave)
        nu = np.ones(len(J))
        for it in range(60):
            for i in range(len(J)):
                others = sum(strip[k]*nu[k] for k in range(len(J)) if k != i)
                cap = (F - endp - others)/strip[i]
                if cap <= 1: nu[i] = 1.0; continue
                # d/dnu: -N a/(rem) + 2/nu = 0 -> nu = 2 cap/(N+2)
                nu[i] = max(1.0, 2*cap/(N+2))
        rem2 = F - endp - sum(s*v for s, v in zip(strip, nu))
        new = -math.inf if rem2 <= 0 else N*math.log(rem2/N) + 2*float(np.sum(np.log(nu))) + base - lognum
    return dict(mask=mask, F=F, old=old, new=new, lognum=lognum, q0=q0, q4=q4, X=X, N=N)

if __name__ == '__main__':
    stats = collections.defaultdict(lambda: [0, 0, 0, 0, 0.0, 1e9, 0])
    hist = collections.Counter(); ex = []
    for line in open(sys.argv[2]):
        try: r = json.loads(line)
        except Exception: continue
        if not r['survivors']: continue
        key = (r['t'], r['case']+str(r['delta']), r['L'])
        for s in r['survivors']:
            o = leaf(r['case'], r['delta'], r['t'], r['L'], s['Q'])
            st = stats[key]
            st[0] += 1
            if o is None: st[6] += 1; continue
            if abs(o['F']-s['F0']) > 1e-9: st[3] += 1
            if o['old'] >= -1e-9: st[1] += 1
            if o['new'] >= -1e-9:
                st[2] += 1
                if len(ex) < 12: ex.append((key, s['Q'], round(o['old'], 3), round(o['new'], 3), o['q0'], o['q4'], o['mask']))
            st[4] += o['lognum']; st[5] = min(st[5], o['lognum'])
            hist[(key[1], o['mask'])] += 1
    tot = [0, 0, 0]
    print('| t | case | L | survivors stored | pass with resultant >= 1 | pass with the identity | mean log(numerator) | min | F mismatch | not totally real |')
    print('|---|---|---|---|---|---|---|---|---|---|')
    for key in sorted(stats):
        st = stats[key]
        print('| %d | %s | %d | %d | %d | %d | %.2f | %.2f | %d | %d |' % (key + (st[0], st[1], st[2], st[4]/max(st[0]-st[6], 1), st[5], st[3], st[6])))
        tot[0] += st[0]; tot[1] += st[1]; tot[2] += st[2]
    print('total: stored %d, pass old %d, pass identity %d' % tuple(tot))
    print('masks among survivors:', sorted(hist.items()))
    for e in ex: print('still passing:', e)
