"""python aux_screen.py LIB OUTDIR nproc t NMAX L [L ...]   -   FLOAT SCREEN, proves nothing.

Which further auxiliary polynomials q_N (minimal polynomial of 2 + 2cos(2 pi/N), degree g = phi(N)/2) could
exclude a cell that survives the root search?  For each surviving (case, L, mask, class, A_1):

  1. run the search again and take the surviving pattern and its max-min point x0 (all constraints hold
     there with common slack s*);
  2. for every N <= NMAX that the pattern does not already use, evaluate the two constraints q_N would add
     in state n:
          Q side:  g ln L + sum ln|q_N(y_i)| >= 0      (|Res(U, q_N)| >= 1 and |Res(Q, q_N)| >= 1: the smaller)
          W side:  g ln 2 + sum ln|q_N(v_k)| >= 0      (|Res(W~, q_N)| >= 1)
  3. where a margin is negative at x0, look for another feasible point of the same pattern at which it is
     positive (ray shooting inside the convex feasible set).

If some feasible point satisfies both new constraints, that point is still feasible after q_N is added
(in the refined pattern that contains it), so q_N CANNOT exclude the cell.  Only the (cell, N) pairs for which
no such point is found are candidates, to be decided by a real search with q_N in the table.
Output: OUTDIR/aux_screen_t<T>.json and one line per cell."""
import sys, json, os, glob, time, math
sys.path.insert(0, sys.argv[1])
from multiprocessing import Pool


def roots_N(N):
    return [2 + 2 * math.cos(2 * math.pi * j / N) for j in range(1, N // 2 + 1) if math.gcd(j, N) == 1]


def job(a):
    T, case, L, mask, cls, A1, groups, NMAX = a
    import numpy as np
    from scipy.linalg import null_space
    import rootgen as R, certify2 as C
    t0 = time.time()
    base = dict(case=case, L=L, mask=mask, cls=list(cls), A1=A1)
    try:
        s = R.Search(T, case, L, mask, cls, groups=groups, maxnodes=60000)
        exc, surv = s.decide(A1, A1)
        if exc:
            return dict(base, err='excluded')
        key = surv[A1]['key']
        pat = C.make_pat(T, case, L, mask, key)
        fm = R.FModel(pat, cls, A1, A1, groups)
        st, sol = fm.solve(want_opt=True)
        u = sol['u']; n, tf = pat.n, pat.tf
        x0 = u[:n].copy(); sstar = float(u[-1])
        d0 = fm.M @ np.append(x0, 0.0) - fm.K; sgn = np.sign(d0)
        ch = fm.chains()

        def ok(x):
            d = fm.M @ np.append(x, 0.0) - fm.K
            if np.any(d * sgn <= 0): return False
            for lo, hi in ch:
                a_ = x[lo[1]] if lo[0] == 'x' else lo[1]
                b_ = x[hi[1]] if hi[0] == 'x' else hi[1]
                if not a_ < b_: return False
            return float((fm.const + fm.O @ np.log(np.abs(d))).min()) >= 0.0
        if not ok(x0):
            return dict(base, err='the max-min point is not feasible (s* = %.4g)' % sstar)
        gst = dict(key[0])
        yfix = [float(j) for j in (1, 2, 3) if mask >> (j - 1) & 1] + [float(C.PT[p][0]) for g, stt in gst.items() if stt == 'q' for p in C.GPTS[g]]
        vidx = [(k, val) for k, val in pat.vent]
        vfix = np.array([float(C.PT[val][0]) for k, val in vidx if k != 'x'])
        vvar = [val for k, val in vidx if k == 'x']
        assert tf + len(yfix) == T and len(vvar) + len(vfix) == pat.m, 'root count'
        yfix = np.array(yfix)
        used = set(int(g[1:]) for g in gst)
        Ns = [N for N in range(5, NMAX + 1) if N != 6 and N not in used]
        G = {N: np.array(roots_N(N)) for N in Ns}
        lnL, ln2 = math.log(L), math.log(2.0)

        def margins(P, Nlist):
            """P: points (k x n).  returns dict N -> (k x 2) array of (Q-side, W-side) margins"""
            Y = P[:, :tf]; V = P[:, vvar]
            out = {}
            for N in Nlist:
                r = G[N]; g = len(r)
                qf = np.log(np.abs(Y[:, :, None] - r[None, None, :])).sum(axis=(1, 2))
                qx = float(np.log(np.abs(yfix[:, None] - r[None, :])).sum()) if len(yfix) else 0.0
                wv = np.log(np.abs(V[:, :, None] - r[None, None, :])).sum(axis=(1, 2))
                wx = float(np.log(np.abs(vfix[:, None] - r[None, :])).sum()) if len(vfix) else 0.0
                out[N] = np.stack([g * lnL + qf + min(qx, 0.0), g * ln2 + wv + wx], axis=1)
            return out
        Z = null_space(fm.A[:, :n])
        rng = np.random.default_rng(7)

        def shoot(c, dirs, fracs):
            pts = []
            for dv in dirs:
                nv = np.linalg.norm(dv)
                if nv < 1e-12: continue
                dv = dv / nv; lo_, hi_ = 0.0, 1e-4
                while ok(c + hi_ * dv) and hi_ < 50: lo_, hi_ = hi_, 2 * hi_
                for _ in range(30):
                    mid = (lo_ + hi_) / 2
                    if ok(c + mid * dv): lo_ = mid
                    else: hi_ = mid
                for f in fracs:
                    pts.append(c + f * lo_ * dv)
            return np.array(pts)
        m0 = margins(x0[None, :], Ns)
        at0 = {N: (float(m0[N][0, 0]), float(m0[N][0, 1])) for N in Ns}
        neg = [N for N in Ns if min(at0[N]) < 0]
        best = {N: (min(at0[N]), x0) for N in neg}
        if neg:
            P = shoot(x0, [Z @ rng.standard_normal(Z.shape[1]) for _ in range(300)], (0.3, 0.6, 0.9))
            mm = margins(P, neg)
            for N in neg:
                w = mm[N].min(axis=1); i = int(np.argmax(w))
                if w[i] > best[N][0]: best[N] = (float(w[i]), P[i])
            for rnd in range(5):
                todo = [N for N in neg if best[N][0] < 0]
                for N in todo:
                    c = best[N][1]
                    P = shoot(c, [Z @ rng.standard_normal(Z.shape[1]) for _ in range(120)], (0.15, 0.35, 0.6, 0.85, 0.97))
                    w = margins(P, [N])[N].min(axis=1); i = int(np.argmax(w))
                    if w[i] > best[N][0]: best[N] = (float(w[i]), P[i])
        cand = sorted(N for N in neg if best[N][0] < 0)
        return dict(base, sstar=round(sstar, 5), gst=gst, ncuts=len(key[1]), sec=round(time.time() - t0, 1),
                    at0={str(N): [round(at0[N][0], 3), round(at0[N][1], 3)] for N in Ns},
                    neg={str(N): round(best[N][0], 3) for N in neg}, cand=cand,
                    y=[round(float(z), 6) for z in x0[:tf]], v=[round(float(z), 6) for z in x0[tf:]])
    except Exception as ex:
        return dict(base, err=repr(ex)[:200])


if __name__ == '__main__':
    outdir, nproc, T, NMAX = sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
    Ls = [int(x) for x in sys.argv[6:]]
    surv = {}
    for f in glob.glob(os.path.join(outdir, 'root_t%d_*.res.json' % T)):
        r = json.load(open(f))
        if r['L'] not in Ls: continue
        for a in r['survivors']: surv[(r['case'], r['L'], r['mask'], tuple(r['cls']), int(a))] = tuple(r['groups'])
    for f in glob.glob(os.path.join(outdir, 'fb_t%d_*.res.json' % T)):
        r = json.load(open(f))
        if r.get('won') is not None: surv.pop((r['case'], r['L'], r['mask'], tuple(r['cls']), r['A1']), None)
    jobs = [(T,) + k + (g, NMAX) for k, g in sorted(surv.items(), key=lambda kv: (-kv[0][1], kv[0]))]
    print('cells', len(jobs), 'N up to', NMAX, flush=True)
    res = []
    with Pool(nproc) as p:
        for r in p.imap_unordered(job, jobs):
            res.append(r)
            if 'err' in r:
                print(r, flush=True)
            else:
                show = {N: r['at0'].get(str(N)) for N in (14, 18, 19, 43, 67, 163)}
                print(r['case'], 'L=%d' % r['L'], 'mask=%d' % r['mask'], r['cls'], 'A1=%d' % r['A1'], 's*=%.4f' % r['sstar'],
                      '| negative at x0:', len(r['neg']), '| candidates:', r['cand'], '| (Q,W) margins at x0:', show, '%ss' % r['sec'], flush=True)
            json.dump(res, open(os.path.join(outdir, 'aux_screen_t%d.json' % T), 'w'))
    good = [r for r in res if 'cand' in r]
    cnt = {}
    for r in good:
        for N in r['cand']: cnt[N] = cnt.get(N, 0) + 1
    print('DONE: %d cells screened, %d errors' % (len(good), len(res) - len(good)))
    print('candidates per N (cells where no feasible point satisfying q_N was found), degree in brackets:')
    print('  ' + ', '.join('%d[%d]: %d' % (N, len(roots_N(N)), c) for N, c in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))))
    print('N with no candidate cell at all:', [N for N in range(5, NMAX + 1) if N != 6 and N not in cnt])
