"""At the best configuration of the 'new' family (sites only), evaluate the cyclotomic norms
N_Q(m) = |Res(Q, q_m)| and N_W(m) = |Res(W~, q_m)| (q_m = minimal polynomial of 2 + 2cos(2 pi/m)):
values below 1 are violated integrality constraints not yet in the family."""
import sys, time, math
sys.path.insert(0, sys.argv[1])
import numpy as np
import bb
from multiprocessing import Pool
t = 14
def cyc_points(m):
    return sorted({round(2 + 2*math.cos(2*math.pi*k/m), 12) for k in range(1, m) if math.gcd(k, m) == 1})
def job(spec):
    case, L, A1 = spec.split(':'); L = int(L); A1 = int(A1)
    best = None
    for parE in (1, 0):
        for parO in (1, 0):
            val, info = bb.root_value(case, L, t, 0, A1, parE, parO, 'new')
            if info is None or info['best'] is None: continue
            if best is None or val > best[0]: best = (val, parE, parO, info['best'])
    if best is None:
        return '%s: no feasible class above the floor' % spec
    val, parE, parO, b = best
    y, v = b['roots']
    rows = ['%s best class E=%d O=%d value %.3f  X=%s W=%s' % (spec, parE, parO, val, ['%.2f' % b['sv'][j]['X'] for j in range(5)],
                                                             ['%.2f' % b['sv'][j]['W'] for j in range(5)])]
    rows.append('   y = ' + ' '.join('%.3f' % a for a in y))
    rows.append('   v = ' + ' '.join('%.3f' % a for a in v))
    out = []
    for m in (5, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 18, 20, 24, 30):
        pts = cyc_points(m)
        nq = math.exp(len(pts)*math.log(L) + sum(math.log(abs(yy - p)) for yy in y for p in pts))
        nw = math.exp(len(pts)*math.log(2) + sum(math.log(abs(vv - p)) for vv in v for p in pts))
        out.append('m=%d: NQ=%.3g NW=%.3g' % (m, nq, nw))
    rows.append('   ' + ' | '.join(out))
    return '\n'.join(rows)
if __name__ == '__main__':
    with Pool(8) as p:
        for r in p.imap(job, sys.argv[2:]):
            print(r, flush=True)
