"""python collect.py LIB OUTDIR WINDOWS.json t [CLAIMS.jsonl]
Reads the results of drive2.py and fallback.py, writes the claim records (maximal runs of A_1 excluded in
every parity class, per (case, L, mask)) and prints the before/after table.  Proves nothing by itself:
the claims are verified by  python certify2.py OUTDIR/*.jsonl CLAIMS.jsonl ."""
import sys, json, os, glob
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import certify2 as C
outdir, win, T = sys.argv[2], json.load(open(sys.argv[3])), int(sys.argv[4])
exc = {}       # (case, L, mask, cls) -> set of A_1 with a certificate tree
tried = {}
stats = dict(leaves=0, solves=0, sec=0.0, jobs=0, errors=0)
for f in glob.glob(os.path.join(outdir, 'root_t%d_*.res.json' % T)):
    r = json.load(open(f))
    k = (r['case'], r['L'], r['mask'], tuple(r['cls']))
    exc.setdefault(k, set()).update(r['excluded'])
    tried.setdefault(k, set()).update(range(r['lo'], r['hi'] + 1))
    stats['leaves'] += r['leaves']; stats['solves'] += r['solves']; stats['sec'] += r['sec']; stats['jobs'] += 1; stats['errors'] += bool(r.get('err'))
fb = [0, 0]
for f in glob.glob(os.path.join(outdir, 'fb_t%d_*.res.json' % T)):
    r = json.load(open(f))
    fb[0] += 1; stats['sec'] += r['sec']
    if r['won'] is not None:
        fb[1] += 1
        exc.setdefault((r['case'], r['L'], r['mask'], tuple(r['cls'])), set()).add(r['A1'])
claims, table, notrun = [], {}, {}
for key, w in sorted(win.items()):
    tt, case, Ltxt = key.split(); L = int(Ltxt[2:])
    if tt != 't=%d' % T: continue
    old_union, new_union, per_mask, pending = set(), set(), {}, {}
    for mask, alive in sorted(w['alive'].items()):
        mask = int(mask)
        cl = [c for c in C.classes(case, mask) if C.rules(case, mask, {}, c) is not None]
        if not all((case, L, mask, c) in tried for c in cl):
            # mask not (completely) run: everything stays alive; shown only if another mask of the cell was run
            old_union.update(alive); new_union.update(alive); pending[mask] = list(alive)
            continue
        dead = [a for a in alive if all(a in exc.get((case, L, mask, c), ()) for c in cl)]
        surv = [a for a in alive if a not in dead]
        old_union.update(alive); new_union.update(surv); per_mask[mask] = surv
        run = []
        for a in sorted(dead) + [None]:
            if run and (a is None or a != run[-1] + 1):
                claims.append(dict(type='claim', t=T, case=case, L=L, mask=mask, range=[run[0], run[-1]])); run = []
            if a is not None: run.append(a)
    if per_mask:
        notrun[(L, case)] = sorted(pending)
        per_mask.update(pending)
        table[(L, case)] = (sorted(old_union), sorted(new_union), per_mask, sum(len(a) for a in w['alive'].values()), sum(len(v) for v in per_mask.values()))
if len(sys.argv) > 5:
    with open(sys.argv[5], 'w') as fh:
        for c in claims: fh.write(json.dumps(c, separators=(',', ':')) + '\n')
def rng(l):
    if not l: return '-'
    out = []; a = b = l[0]
    for x in l[1:] + [None]:
        if x is not None and x == b + 1: b = x
        else:
            out.append('%d' % a if a == b else '%d..%d' % (a, b))
            if x is not None: a = b = x
    return ','.join(out)
print('jobs %d (errors %d), leaves %d, solves %d, CPU-s %.0f; fallback: %d retried, %d excluded' % (stats['jobs'], stats['errors'], stats['leaves'], stats['solves'], stats['sec'], fb[0], fb[1]))
print('claims', len(claims))
tot = [0, 0, 0, 0]
for (L, case), (old, new, pm, npairs_old, npairs_new) in sorted(table.items(), reverse=True):
    tot[0] += len(old); tot[1] += len(new); tot[2] += npairs_old; tot[3] += npairs_new
    print('L=%d %s: A_1 alive %3d -> %3d   (mask, A_1) pairs %4d -> %4d   surviving A_1: %s%s' % (L, case, len(old), len(new), npairs_old, npairs_new, rng(new),
          '   NOT FINISHED, counted as alive: masks %s' % notrun[(L, case)] if notrun[(L, case)] else ''))
print('TOTAL A_1 alive %d -> %d;  (mask, A_1) pairs %d -> %d' % tuple(tot))
json.dump({'%d %s' % k: dict(old=v[0], new=v[1], per_mask={str(m): a for m, a in v[2].items()}, pairs_old=v[3], pairs_new=v[4], not_finished=notrun[k]) for k, v in table.items()},
          open(os.path.join(outdir, 'table_t%d.json' % T), 'w'))
