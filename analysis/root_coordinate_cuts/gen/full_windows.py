"""python full_windows.py t OUT.json [Lmax, default 9]: the full admissible A_1 range of every cell and mask (no baseline needed)"""
import sys, json, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import certify2 as C
t = int(sys.argv[1]); out = {}
LMAX = int(sys.argv[3]) if len(sys.argv) > 3 else 9
for L in range(LMAX, 1, -1):
    for case in ('A0', 'A1', 'B0', 'B1'):
        lo, hi = C.a1_range(t, case, L)
        out['t=%d %s L=%d' % (t, case, L)] = dict(lo=lo, hi=hi, alive={str(m): list(range(lo, hi + 1)) for m in range(8)})
json.dump(out, open(sys.argv[2], 'w'))
print('cells', len(out), 'A_1 values', sum(c['hi'] - c['lo'] + 1 for c in out.values()))
