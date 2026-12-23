"""python depth_estimate.py LIB OUTDIR nproc t L  -  FLOAT ESTIMATE, proves nothing.
For every (case, L, mask, class, A_1) that survives the root search: take the first surviving pattern,
move to its max-min point (s* = largest common slack of all constraints, in log units), and measure by
ray shooting how far sum y_i^2 varies inside the feasible set of that one pattern.  The set is convex,
so every integer A_2 whose sum of squares falls strictly inside the measured range has a feasible point:
the count is a LOWER bound for the level-2 children that a certificate of this family cannot exclude
when it is given A_2 through the second moment of the roots of Q only."""
import sys, json, os, glob, time
sys.path.insert(0, sys.argv[1])
from multiprocessing import Pool
def job(a):
    T, case, L, mask, cls, A1, groups = a
    import numpy as np
    from scipy.linalg import null_space
    import rootgen as R, certify2 as C
    t0 = time.time()
    s = R.Search(T, case, L, mask, cls, groups=groups, maxnodes=60000)
    try:
        exc, surv = s.decide(A1, A1)
    except Exception as ex:
        return dict(case=case, L=L, mask=mask, cls=cls, A1=A1, err=repr(ex))
    if exc:
        return dict(case=case, L=L, mask=mask, cls=cls, A1=A1, err='excluded')
    key = surv[A1]['key']
    pat = C.make_pat(T, case, L, mask, key)
    fm = R.FModel(pat, cls, A1, A1, groups)
    st, sol = fm.solve(want_opt=True)
    u = sol['u']; n, tf = pat.n, pat.tf
    x0 = u[:n].copy(); sstar = float(u[-1])
    d0 = fm.M @ np.append(x0, 0.0) - fm.K; sgn = np.sign(d0)
    def ok(x):
        d = fm.M @ np.append(x, 0.0) - fm.K
        if np.any(d * sgn <= 0): return False
        return float((fm.const + fm.O @ np.log(np.abs(d))).min()) >= 0.0
    Z = null_space(fm.A[:, :n])
    rng = np.random.default_rng(1)
    p2 = lambda x: float(np.sum(x[:tf] ** 2))
    lo = hi = p2(x0); best_lo = best_hi = x0
    cen = [x0]
    for rnd in range(4):
        for c in list(cen):
            gy = np.zeros(n); gy[:tf] = 2 * c[:tf]
            dirs = [Z @ (Z.T @ gy), -(Z @ (Z.T @ gy))] + [Z @ rng.standard_normal(Z.shape[1]) for _ in range(400)]
            for dv in dirs:
                nv = np.linalg.norm(dv)
                if nv < 1e-12: continue
                dv = dv / nv; a, b = 0.0, 1e-3
                while ok(c + b * dv) and b < 50: a, b = b, 2 * b
                for _ in range(40):
                    mid = (a + b) / 2
                    if ok(c + mid * dv): a = mid
                    else: b = mid
                x = c + a * dv; v = p2(x)
                if v < lo: lo, best_lo = v, x
                if v > hi: hi, best_hi = v, x
        cen = [(x0 + best_lo) / 2, (x0 + best_hi) / 2, 0.9 * best_lo + 0.1 * x0, 0.9 * best_hi + 0.1 * x0]
    return dict(case=case, L=L, mask=mask, cls=list(cls), A1=A1, sstar=round(sstar, 4), p2lo=round(lo, 4), p2hi=round(hi, 4),
                kids=int(np.floor(L * (hi - lo) / 2)), gst=dict(key[0]), cuts=len(key[1]), sec=round(time.time() - t0, 1),
                y=[round(float(z), 5) for z in x0[:tf]], v=[round(float(z), 5) for z in x0[tf:]])
if __name__ == '__main__':
    outdir, nproc, T, Lw = sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
    surv = {}
    for f in glob.glob(os.path.join(outdir, 'root_t%d_*.res.json' % T)):
        r = json.load(open(f))
        if r['L'] != Lw: continue
        for a in r['survivors']: surv[(r['case'], r['L'], r['mask'], tuple(r['cls']), int(a))] = tuple(r['groups'])
    for f in glob.glob(os.path.join(outdir, 'fb_t%d_*.res.json' % T)):
        r = json.load(open(f))
        if r['won'] is not None: surv.pop((r['case'], r['L'], r['mask'], tuple(r['cls']), r['A1']), None)
    jobs = [(T,) + k + (g,) for k, g in sorted(surv.items())]
    print('cells', len(jobs), flush=True)
    res = []
    with Pool(nproc) as p:
        for r in p.imap_unordered(job, jobs):
            res.append(r)
            print({k: v for k, v in r.items() if k not in ('y', 'v')}, flush=True)
    json.dump(res, open(os.path.join(outdir, 'depth_estimate_t%d_L%d.json' % (T, Lw)), 'w'))
    good = [r for r in res if 'kids' in r]
    if good:
        print('DONE: %d cells; s* min %.3f median %.3f max %.3f; level-2 children (lower bound, one pattern each): total %d, median %d' % (
            len(good), min(r['sstar'] for r in good), sorted(r['sstar'] for r in good)[len(good) // 2], max(r['sstar'] for r in good),
            sum(r['kids'] for r in good), sorted(r['kids'] for r in good)[len(good) // 2]), flush=True)
