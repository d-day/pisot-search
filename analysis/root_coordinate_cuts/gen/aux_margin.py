"""python aux_margin.py DEPTH_ESTIMATE.json t [N ...]  -  FLOAT EVALUATION, proves nothing.

Question: would the auxiliary polynomial G_N (minimal polynomial of 2 + 2cos(2 pi/N), degree g = phi(N)/2)
exclude a cell that survives the root search?  For g > t + 2 the polynomial G_N can divide neither Q nor W~,
so the only constraints it adds are
      g ln L + sum_i ln|G_N(y_i)| >= 0        (|Res(Q, G_N)| >= 1)
      g ln 2 + sum_k ln|G_N(v_k)| >= 0        (|Res(W~, G_N)| >= 1).
The depth-estimate file holds one feasible point (y, v) of the relaxation per surviving cell.  If both
left sides are positive at that point, the point is still feasible after G_N is added, so G_N cannot
exclude the cell.  Printed per cell and N: the two margins, and the threshold g ln L for comparison."""
import sys, json, math


def roots_N(N):
    return [2 + 2 * math.cos(2 * math.pi * j / N) for j in range(1, N // 2 + 1) if math.gcd(j, N) == 1]


SMALL = {'c5': 5, 'c7': 7, 'c8': 8, 'c9': 9, 'c10': 10, 'c12': 12, 'c11': 11, 'c13': 13, 'c15': 15, 'c16': 16,
         'c20': 20, 'c24': 24, 'c30': 30}


def lnabs(G, x):
    return sum(math.log(abs(x - r)) for r in G)


if __name__ == '__main__':
    res = json.load(open(sys.argv[1])); t = int(sys.argv[2])
    Ns = [int(a) for a in sys.argv[3:]] or [11, 13, 17, 19, 23, 43, 67, 163]
    cells = [r for r in res if 'y' in r]
    print('cells with a feasible point:', len(cells), ' (of %d rows)' % len(res))
    worst = {N: (9e9, None) for N in Ns}
    for r in cells:
        case, L, mask = r['case'], r['L'], r['mask']
        e, d = (1 if case[0] == 'B' else 0), int(case[1])
        m = t + e + d
        y = list(r['y']) + [j for j in (1, 2, 3) if mask >> (j - 1) & 1]
        v = list(r['v'])
        for g, st in r['gst'].items():
            if g in SMALL and st == 'q': y += roots_N(SMALL[g])
            if g in SMALL and st == 'w': v += roots_N(SMALL[g])
        note = '' if (len(y) == t and len(v) == m) else ' [root count %d/%d, %d/%d: incomplete point, skipped]' % (len(y), t, len(v), m)
        if note:
            print(case, L, mask, r['cls'], r['A1'], note); continue
        out = []
        for N in Ns:
            G = roots_N(N); g = len(G)
            mq = g * math.log(L) + sum(lnabs(G, x) for x in y)
            mw = g * math.log(2) + sum(lnabs(G, x) for x in v)
            out.append('N=%d g=%d: Q %+.2f W %+.2f (thr %.1f)' % (N, g, mq, mw, g * math.log(L)))
            if min(mq, mw) < worst[N][0]: worst[N] = (min(mq, mw), (case, L, mask, r['cls'], r['A1']))
        print(case, 'L=%d' % L, 'mask=%d' % mask, r['cls'], 'A1=%d' % r['A1'], 's*=%.4f' % r['sstar'], '|', '; '.join(out))
    print('smallest margin per N over all cells (positive = the feasible point stays feasible):')
    for N in Ns:
        print('  N=%d degree %d: %+.3f at %s' % (N, len(roots_N(N)), worst[N][0], worst[N][1]))
