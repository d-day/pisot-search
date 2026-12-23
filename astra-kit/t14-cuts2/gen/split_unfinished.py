"""python split_unfinished.py LIB WINDOWS.json OUTDIR t L [L ...]
For root jobs of drive2.py that were stopped before they finished (no .res.json): removes the cut-off
certificate file and writes a result file that records the stop as an error, with nothing excluded.
fallback.py then retries every A_1 of such a job on its own, in parallel; collect.py counts an A_1 as
excluded only where a retry wrote a certificate tree.  Run only after drive2.py has been stopped."""
import sys, json, os
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
T = int(sys.argv[4]); os.environ['T14CUTS_T'] = str(T)
import certify2 as C
from drive2 import runs
win = json.load(open(sys.argv[2])); outdir = sys.argv[3]; Ls = [int(x) for x in sys.argv[5:]]
n = 0
for key, w in sorted(win.items()):
    tt, case, Ltxt = key.split(); L = int(Ltxt[2:])
    if tt != 't=%d' % T or L not in Ls: continue
    for mask, alive in sorted(w['alive'].items()):
        for lo, hi in runs(alive):
            for cls in C.classes(case, int(mask)):
                if C.rules(case, int(mask), {}, cls) is None: continue
                name = 'root_t%d_%s_L%d_m%d_c%d%d_%d_%d' % (T, case, L, int(mask), cls[0], cls[1], lo, hi)
                res = os.path.join(outdir, name + '.res.json')
                if os.path.exists(res): continue
                part = os.path.join(outdir, name + '.jsonl')
                if os.path.exists(part): os.remove(part)
                json.dump(dict(case=case, L=L, mask=int(mask), cls=list(cls), lo=lo, hi=hi, groups=[], excluded=[], survivors={},
                               err='stopped at the time budget before it finished; every A_1 is retried by fallback.py',
                               leaves=0, solves=0, sec=0.0, file=None), open(res + '.tmp', 'w'))
                os.replace(res + '.tmp', res)
                n += 1; print('stopped job -> per-A_1 retries:', name, flush=True)
print('jobs converted', n)
