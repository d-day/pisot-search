"""Below the root: certified exclusion tree in the prefix (A_1, A_2, ...).

For a node `prefix` (length n-1 >= 1) every integer A_n is either covered by an exactly checked
certificate (possibly an open-ended range) or kept as a child.  Children are expanded breadth
first down to a depth limit / node budget; what is not expanded is reported as open.

  python tree.py PYLIB out_prefix root_summary.jsonl depth budget [L,...] [cases] [masks]
"""
import sys, json, math, time
PYLIB = sys.argv[1]
sys.path.insert(0, PYLIB)

M_TREE = 48
WIDTH_CAP = 300


def subtree(args):
    case, L, mask, t, a1, depth, budget, variants = args
    sys.path.insert(0, PYLIB)
    import numpy as np
    from scipy.optimize import nnls
    import pb, pbd, mkcert, certify
    t0 = time.time()
    cell = pb.Cell(case, L, mask, t=t)
    ce = certify.Cell(t, case, L, mask)
    M = M_TREE
    K = M-2

    def feasible(mom):
        """is (N, mom) a moment sequence of a positive even measure?  (grid NNLS)"""
        ang, Cm = pbd.grid(600, K)
        n = len(mom)
        b = np.array([cell.N] + list(mom), float)
        x, rn = nnls(Cm[:n+1], b, maxiter=20000)
        return rn < 1e-7*max(1.0, np.abs(b).max()), Cm[:n+1] @ x - b

    def ev(prefix, a, hints):
        """best float bound over the variants at the node prefix+[a]; hints: variant -> x0"""
        A = list(prefix)+[a]
        mom = cell.moments(A)
        ok, c = feasible(mom)
        if not ok:
            return dict(val=-1e9, infeasible=True, c=c, variant=variants[0], x=hints.get(variants[0]), xs={})
        best = None; xs = {}
        for variant in variants:
            try:
                val, x = pbd.optimise_fast(cell, variant, M, mom, A[0], x0=hints.get(variant))
            except Exception:
                continue
            xs[variant] = x
            if best is None or val < best['val']:
                best = dict(val=float(val), variant=variant, x=x, infeasible=False)
        if best is None:
            return dict(val=1e9, variant=variants[0], x=None, xs={}, infeasible=False)
        best['xs'] = xs
        return best

    def witness(prefix, a, b):
        A = list(prefix)+[a]
        mom = cell.moments(A)
        if b.get('infeasible'):
            # separating polynomial: T = c_0 + sum c_k cos(k th) >= 0 with sum c_k b_k < 0
            c = b['c']; n = len(mom)
            x = b['x'] if b['x'] is not None else np.array([math.log(8*L), 12., 8., 2., .5, .5])
            tau = math.exp(x[0]); lam = np.asarray(x[1:6], float)
            tauq, lamq, _ = mkcert.rationalise(cell, b['variant'], tau, lam, [0.0])
            tauf = float(tauq); lamf = [float(z) for z in lamq]
            obj = mkcert.PObjective(cell, b['variant'], M, tauf, lamf, mom, A[0])
            R = np.zeros(n+1); R[0] = c[0]; R[1:] = c[1:]/2
            gain = -(cell.N*R[0] + 2*float(np.dot(R[1:], mom)))
            if gain <= 0:
                return None
            best = None
            for eps in (1e-3, 1e-5, 1e-7):
                R2 = R.copy(); R2[0] += eps*abs(R[0]) + 1e-12
                for f in (mkcert.factor_roots, mkcert.factor_cepstral):
                    try:
                        P0 = f(R2)
                    except Exception:
                        P0 = None
                    if P0 is None or not np.all(np.isfinite(P0)):
                        continue
                    Pp = np.zeros(K+1); Pp[:len(P0)] = P0
                    for scale in (1e2, 1e4, 1e6, 1e8):
                        v = obj(Pp*math.sqrt(scale/gain))[0]
                        if best is None or v < best[0]:
                            best = (v, Pp*math.sqrt(scale/gain))
            if best is None:
                return None
            from scipy.optimize import minimize
            res = minimize(obj, best[1], jac=True, method='L-BFGS-B', options=dict(maxiter=200))
            P = res.x if res.fun < best[0] else best[1]
            _, _, Pq = mkcert.rationalise(cell, b['variant'], tauf, lamf, P)
            cert = dict(t=cell.t, case=cell.case, L=cell.L, mask=cell.mask, variant=b['variant'], M=M,
                        tau=str(tauq), lam=[str(z) for z in lamq], Pden=mkcert.PDEN, P=[Pq], prefix=list(prefix))
        else:
            _, _, _, cert = mkcert.make_witness(cell, b['variant'], M, prefix, a, x0=b['x'])
        return cert, certify.witness_from(cert, ce)

    def extent(W, prefix, a):
        """maximal run around a on which the exact bound is negative; None = unbounded."""
        if W.upper(list(prefix)+[a]) >= 0:
            return None
        r = a; steps = 0
        while True:
            if certify.slope(W, list(prefix)+[r]).hi <= 0: r = None; break
            if steps < 4000 and W.upper(list(prefix)+[r+1]) < 0: r += 1; steps += 1
            else: break
        l = a; steps = 0
        while True:
            if certify.slope(W, list(prefix)+[l]).lo >= 0: l = None; break
            if steps < 4000 and W.upper(list(prefix)+[l-1]) < 0: l -= 1; steps += 1
            else: break
        return l, r

    def center(prefix, b):
        n = len(prefix)+1
        mom = cell.moments(prefix)
        x = b['x']
        val, xs, mk, ang = pbd.bound_dual(cell, b['variant'], M, math.exp(x[0]), x[1:6], mom, prefix[0], want=True)
        c = cell.moments(list(prefix)+[0])[n-1]
        return int(round((mk[n]-c)*L/((-1)**(n-1)*n)))

    def expand(prefix, b):
        """returns (certs, kept {a: b}, closed?)"""
        certs = []; kept = {}
        a0 = center(prefix, b)
        hints0 = dict(b.get('xs') or {})
        done = {+1: False, -1: False}
        covered = []            # (l, r) with None = unbounded

        def is_cov(a):
            return any((l is None or l <= a) and (r is None or a <= r) for l, r in covered)

        for direction in (+1, -1):
            a = a0 if direction == 1 else a0-1
            hints = dict(hints0); steps = 0
            while True:
                if any((r is None and (l is None or l <= a)) for l, r in covered) and direction == 1: break
                if any((l is None and (r is None or a <= r)) for l, r in covered) and direction == -1: break
                if is_cov(a):
                    a += direction; continue
                steps += 1
                if steps > WIDTH_CAP:
                    return certs, kept, False
                bb = ev(prefix, a, hints)
                if bb['val'] < -1e-3:
                    try:
                        cw = witness(prefix, a, bb)
                    except Exception:
                        cw = None
                    ext = extent(cw[1], prefix, a) if cw else None
                    if ext is not None:
                        c = dict(cw[0]); c['range'] = [ext[0], ext[1]]; c['pivot'] = a
                        certs.append(c); covered.append(ext)
                        a += direction; continue
                    if bb.get('infeasible'):
                        bb = dict(bb); bb['val'] = 0.0
                kept[a] = bb
                if bb.get('xs'): hints = dict(bb['xs'])
                a += direction
        return certs, kept, True

    # the subtree under A_1 = a1
    certs_all = []; open_nodes = []; stats = {}
    root_b = ev([], a1, {})
    if root_b.get('infeasible') or root_b['x'] is None:
        return dict(case=case, L=L, mask=mask, a1=a1, error='root evaluation failed'), []
    level = [((a1,), root_b)]
    nodes = 0
    for d in range(2, depth+1):
        nxt = []
        for prefix, b in level:
            if nodes >= budget or b['x'] is None:
                open_nodes.append(list(prefix)); continue
            nodes += 1
            try:
                certs, kept, closed = expand(list(prefix), b)
            except Exception as ex:
                open_nodes.append(list(prefix)); continue
            if not closed:
                open_nodes.append(list(prefix)); continue
            certs_all.extend(certs)
            for a, bb in sorted(kept.items()):
                nxt.append((prefix+(a,), bb))
        stats[d] = dict(children=len(nxt), maxval=round(max([bb['val'] for _, bb in nxt], default=float('nan')), 3))
        level = nxt
        if not level: break
    for prefix, b in level:
        open_nodes.append(list(prefix))
    return dict(case=case, L=L, mask=mask, a1=a1, root_val=round(root_b['val'], 3), stats=stats, nodes=nodes,
                n_open=len(open_nodes), open=open_nodes[:2000], ncert=len(certs_all),
                sec=round(time.time()-t0, 1)), certs_all


if __name__ == '__main__':
    from multiprocessing import Pool
    out = sys.argv[2]
    rows = [json.loads(l) for l in open(sys.argv[3])]
    depth = int(sys.argv[4]); budget = int(sys.argv[5])
    Ls = [int(x) for x in sys.argv[6].split(',')] if len(sys.argv) > 6 else None
    cases = sys.argv[7].split(',') if len(sys.argv) > 7 else None
    masks = [int(x) for x in sys.argv[8].split(',')] if len(sys.argv) > 8 else None
    tasks = []
    for r in rows:
        if Ls and r['L'] not in Ls: continue
        if cases and r['case'] not in cases: continue
        if masks is not None and r['mask'] not in masks: continue
        J = r['mask'] != 0
        variants = (['disc'] if r['case'][0] == 'B' else ['old']) + (['circ'] if J else [])
        for a1 in r['kept']:
            tasks.append((r['case'], r['L'], r['mask'], r.get('t', 14), a1, depth, budget, variants))
    print(len(tasks), 'subtrees', flush=True)
    with Pool(7) as pool, open(out+'_certs.jsonl', 'a') as fc, open(out+'_summary.jsonl', 'a') as fs:
        for s, certs in pool.imap_unordered(subtree, tasks):
            for c in certs:
                fc.write(json.dumps(c)+'\n')
            fc.flush()
            fs.write(json.dumps(s)+'\n'); fs.flush()
            print(s['case'], s['L'], s['mask'], 'A1=%d' % s['a1'], s.get('root_val'), s.get('stats'), 'open', s.get('n_open'),
                  'certs', s.get('ncert'), '%.0fs' % s.get('sec', 0), s.get('error', ''), flush=True)
