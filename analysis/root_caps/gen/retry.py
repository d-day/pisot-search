"""Second pass on kept root points: multi-start search for a witness (other M, other starts,
starts taken from certificates of the same cell).  python retry.py PYLIB summary certs out [mode]
mode 'isolated' (default): only kept points with no kept neighbour;  'all': every kept point."""
import sys, json, math
PYLIB = sys.argv[1]
sys.path.insert(0, PYLIB)

def attempt(args):
    case, L, mask, t, a, starts = args
    sys.path.insert(0, PYLIB)
    import numpy as np
    import pb, pbd, mkcert, certify
    cell = pb.Cell(case, L, mask, t=t); ce = certify.Cell(t, case, L, mask)
    variants = ['old', 'disc'] + (['circ'] if cell.J else [])
    mom = cell.moments([a])
    rng = np.random.default_rng(a*131 + L*7 + mask)
    best = None; tried = []
    x0s = [None] + [np.array(s) for s in starts]
    for k in range(4):
        x0s.append(np.array([math.log(L)+rng.uniform(0, 6), rng.uniform(0, 60), rng.uniform(0, 40), rng.uniform(0, 20), rng.uniform(0, 20), rng.uniform(0, 20)]))
    for variant in variants:
        for M in (48, 36, 60):
            for x0 in x0s:
                try:
                    val, x = pbd.optimise_fast(cell, variant, M, mom, a, x0=x0)
                except Exception:
                    continue
                tried.append((float(val), variant, M, x))
    tried.sort(key=lambda z: z[0])
    out = dict(case=case, L=L, mask=mask, a=a, best=(round(tried[0][0], 4) if tried else None))
    for val, variant, M, x in tried[:4]:
        if val >= -1e-3: break
        try:
            _, _, pval, cert = mkcert.make_witness(cell, variant, M, [], a, x0=x)
            W = certify.witness_from(cert, ce)
        except Exception:
            continue
        if W.upper([a]) < 0:
            cert['range'] = [a, a]; cert['pivot'] = a
            out['cert'] = cert
            break
    return out

if __name__ == '__main__':
    from multiprocessing import Pool
    rows = [json.loads(l) for l in open(sys.argv[2])]
    certs = [json.loads(l) for l in open(sys.argv[3])]
    mode = sys.argv[5] if len(sys.argv) > 5 else 'isolated'
    tasks = []
    for r in rows:
        ks = set(r['kept'])
        mine = [c for c in certs if (c['case'], c['L'], c['mask']) == (r['case'], r['L'], r['mask'])]
        for a in r['kept']:
            if mode == 'isolated' and ((a-1) in ks or (a+1) in ks): continue
            starts = []
            for c in sorted(mine, key=lambda c: abs(c['pivot']-a))[:3]:
                from fractions import Fraction as Fr
                starts.append([math.log(float(Fr(c['tau'])))] + [float(Fr(z)) for z in c['lam']])
            tasks.append((r['case'], r['L'], r['mask'], r.get('t', 14), a, starts))
    print(len(tasks), 'points to retry', flush=True)
    with Pool(int(sys.argv[6]) if len(sys.argv) > 6 else 6) as pool, open(sys.argv[4], 'a') as f:
        for o in pool.imap_unordered(attempt, tasks):
            print(o['case'], o['L'], o['mask'], 'A1=%d' % o['a'], 'best', o['best'], 'CERTIFIED' if 'cert' in o else 'kept', flush=True)
            if 'cert' in o:
                f.write(json.dumps(o['cert'])+'\n'); f.flush()
