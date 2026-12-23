"""python run1.py LIB case L mask alo ahi [cls]  ->  one (cell, mask) over a window; writes certs to OUT dir"""
import sys, time, json, os
sys.path.insert(0, sys.argv[1])
import rootgen as R
import certify2 as C
def run(case, L, mask, alo, ahi, outdir, t=14, only=None, maxnodes=200000):
    res = {}
    for cls in C.classes(case, mask):
        if only and tuple(only) != cls: continue
        fn = os.path.join(outdir, 'root_t%d_%s_L%d_m%d_c%d%d.jsonl' % (t, case, L, mask, cls[0], cls[1]))
        t0 = time.time()
        with open(fn, 'w') as fh:
            s = R.Search(t, case, L, mask, cls, out=fh, maxnodes=maxnodes)
            try:
                exc, surv = s.decide(alo, ahi)
                err = None
            except RuntimeError as ex:
                exc, surv, err = [], {}, str(ex)
        nl = sum(1 for r in s.records if r['type'] == 'leaf')
        res[cls] = dict(excluded=exc, survivors=sorted(surv), err=err, leaves=nl, solves=s.nsolve, sec=round(time.time()-t0, 1),
                        wit={a: w for a, w in surv.items()})
        print('%s L=%d mask=%d cls=%s: excluded %s survivors %s leaves %d solves %d %.1fs %s' % (
            case, L, mask, cls, rng(exc), sorted(surv), nl, s.nsolve, time.time()-t0, err or ''), flush=True)
    return res
def rng(l):
    if not l: return '[]'
    out = []; a = b = l[0]
    for x in l[1:]:
        if x == b+1: b = x
        else: out.append((a, b)); a = b = x
    out.append((a, b))
    return ','.join('%d..%d' % p if p[0] != p[1] else '%d' % p[0] for p in out)
if __name__ == '__main__':
    case, L, mask, alo, ahi = sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5]), int(sys.argv[6])
    only = [int(c) for c in sys.argv[7]] if len(sys.argv) > 7 else None
    outdir = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'certs_parts')
    os.makedirs(outdir, exist_ok=True)
    run(case, L, mask, alo, ahi, outdir, only=only)
