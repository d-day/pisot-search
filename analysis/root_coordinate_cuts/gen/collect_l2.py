"""python collect_l2.py OUTDIR t CLAIMS2.jsonl
Reads the l2_*.res.json of drive_l2.py together with the root results.  A (case, L, mask, A_1, A_2) is excluded
when it is excluded in every parity class that survived level 1 (the other classes are covered by their level-1
certificates).  A (mask, A_1) with a surviving class whose level-2 job has not finished gets no claim and is
counted as completely alive.  Writes claim2 records (maximal runs of A_2) and prints the level-2 table for the
L that have level-2 results.  Proves nothing: recheck.py does."""
import sys, json, os, glob
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import certify2 as C
outdir, T = sys.argv[1], int(sys.argv[2])
need = {}                                   # (case, L, mask, A1) -> classes that survive level 1
for f in glob.glob(os.path.join(outdir, 'root_t%d_*.res.json' % T)):
    r = json.load(open(f))
    for a in r['survivors']: need.setdefault((r['case'], r['L'], r['mask'], int(a)), set()).add(tuple(r['cls']))
fbs = [json.load(open(f)) for f in glob.glob(os.path.join(outdir, 'fb_t%d_*.res.json' % T))]
won = {(r['case'], r['L'], r['mask'], r['A1'], tuple(r['cls'])) for r in fbs if r.get('won') is not None}
for r in fbs:                               # several retry files can exist for one class; one success is enough
    k = (r['case'], r['L'], r['mask'], r['A1'])
    if k + (tuple(r['cls']),) in won:
        need.get(k, set()).discard(tuple(r['cls']))
    else:
        need.setdefault(k, set()).add(tuple(r['cls']))      # also the A_1 of a stopped or crashed root job
need = {k: v for k, v in need.items() if v}
have = {}
for f in glob.glob(os.path.join(outdir, 'l2_t%d_*.res.json' % T)):
    r = json.load(open(f))
    have.setdefault((r['case'], r['L'], r['mask'], r['A1']), {})[tuple(r['cls'])] = r
Ls = sorted({k[1] for k in have})
claims = []; rows = []
for key in sorted(k for k in need if k[1] in Ls):
    case, L, mask, A1 = key
    bmin, bmax = C.a2_range(T, L, A1)
    full = set(range(bmin, bmax + 1))
    rs = have.get(key, {})
    missing = sorted(need[key] - set(rs))
    if missing:
        rows.append((L, case, mask, A1, len(full), sorted(full), ['NOT FINISHED, counted as alive: classes %s' % missing])); continue
    dead = set(full)
    for c in need[key]:
        assert (rs[c]['bmin'], rs[c]['bmax']) == (bmin, bmax)
        dead &= set(rs[c]['excluded'])
    left = sorted(full - dead)
    run = []
    for b in sorted(dead) + [None]:
        if run and (b is None or b != run[-1] + 1):
            claims.append(dict(type='claim2', t=T, case=case, L=L, mask=mask, A1=A1, range=[run[0], run[-1]])); run = []
        if b is not None: run.append(b)
    rows.append((L, case, mask, A1, len(full), left, [rs[c]['err'] for c in need[key] if rs[c]['err']]))
with open(sys.argv[3], 'w') as fh:
    for c in claims: fh.write(json.dumps(c, separators=(',', ':')) + '\n')
def rng(l):
    out = []
    for x in l:
        if out and x == out[-1][1] + 1: out[-1][1] = x
        else: out.append([x, x])
    return ','.join('%d' % a if a == b else '%d..%d' % (a, b) for a, b in out) or '-'
tot = [0, 0, 0]
for L, case, mask, A1, n, left, errs in sorted(rows, reverse=True):
    tot[0] += 1; tot[1] += n; tot[2] += len(left)
    print('L=%d %s mask=%d A1=%d: admissible A_2 %d, surviving %d: %s %s' % (L, case, mask, A1, n, len(left), rng(left), errs or ''))
print('level 2 run for L = %s' % Ls)
print('TOTAL (cell, mask, A_1) %d; closed completely %d; (A_1, A_2) pairs admissible %d, surviving %d' % (
    tot[0], sum(1 for r in rows if not r[5]), tot[1], tot[2]))
json.dump([dict(L=r[0], case=r[1], mask=r[2], A1=r[3], admissible=r[4], surviving=r[5], note=r[6]) for r in rows], open(os.path.join(outdir, 'table_l2_t%d.json' % T), 'w'))
