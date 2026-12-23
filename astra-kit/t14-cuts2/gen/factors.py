"""python factors.py TABLE_t14.json BASELINE_WINDOWS.json LEDGER_t13.json [TABLE_L2.json]
Before/after table per (case, L) at t = 14, and the weighted factors.  Weight of a cell = hours that cell
cost at t = 13 (ledger); inside a cell the weight is spread EVENLY over the baseline's surviving branches -
a crude model (the ledger has no finer split), stated with every number it produces.
 - "A_1": surviving first coefficients, union over masks (the count the baseline README reports: 301)
 - "branches": surviving (mask, A_1) pairs, the worker's root branches
"before" is the baseline (root_t14_windows.json); "after" is what the checked claims leave."""
import sys, json
tab = json.load(open(sys.argv[1])); base = json.load(open(sys.argv[2])); led = json.load(open(sys.argv[3]))
rows = []; tot = dict(a0=0, a1=0, p0=0, p1=0, w=0.0, wa=0.0, wp=0.0, nw=0)
for key, w in sorted(base.items(), key=lambda kv: (-int(kv[0].split()[2][2:]), kv[0].split()[1])):
    tt, case, Ltxt = key.split(); L = int(Ltxt[2:])
    if tt != 't=14': continue
    old_union = sorted(set(a for l in w['alive'].values() for a in l)); p0 = sum(len(l) for l in w['alive'].values())
    t = tab.get('%d %s' % (L, case))
    if t is None:
        new_union, p1, note = old_union, p0, 'not run'
    else:
        new_union, p1, note = t['new'], t['pairs_new'], ''
    hrs = led.get('%s:%d' % (case, L), [None])[0]
    rows.append((L, case, len(old_union), len(new_union), p0, p1, hrs, note))
    tot['a0'] += len(old_union); tot['a1'] += len(new_union); tot['p0'] += p0; tot['p1'] += p1
    if hrs is not None and old_union:
        tot['w'] += hrs; tot['wa'] += hrs * len(new_union) / len(old_union); tot['wp'] += hrs * (p1 / p0 if p0 else 0); tot['nw'] += 1
print('| L | case | A_1 before | A_1 after | branches before | branches after | t=13 hours | hours left (by A_1) | hours left (by branches) |')
print('|---|---|---:|---:|---:|---:|---:|---:|---:|')
for L, case, a0, a1, p0, p1, hrs, note in rows:
    f = lambda x: '-' if x is None else '%.1f' % x
    ha = None if hrs is None or not a0 else hrs * a1 / a0
    hp = None if hrs is None or not p0 else hrs * p1 / p0
    print('| %d | %s | %d | %d | %d | %d | %s | %s | %s | %s' % (L, case, a0, a1, p0, p1, f(hrs), f(ha), f(hp), note))
fx = lambda a, b: 'all excluded' if b == 0 else '%.2fx' % (a / b)
print()
print('counts:  A_1 %d -> %d (%s);  branches %d -> %d (%s)' % (tot['a0'], tot['a1'], fx(tot['a0'], tot['a1']), tot['p0'], tot['p1'], fx(tot['p0'], tot['p1'])))
print('weighted by t=13 hours over the %d cells the ledger has (%.1f h): by A_1 %.1f h left (%s); by branches %.1f h left (%s)' % (
    tot['nw'], tot['w'], tot['wa'], fx(tot['w'], tot['wa']), tot['wp'], fx(tot['w'], tot['wp'])))
if len(sys.argv) > 4:
    l2 = json.load(open(sys.argv[4]))
    cells = {}
    for r in l2:
        c = cells.setdefault((r['L'], r['case']), [0, 0, 0, 0]); c[0] += 1; c[1] += (not r['surviving']); c[2] += r['admissible']; c[3] += len(r['surviving'])
    print(); print('level 2 (per (mask, A_1) that survives the root step):')
    for (L, case), c in sorted(cells.items(), reverse=True):
        print('  L=%d %s: (mask, A_1) %d, closed completely %d; (A_1, A_2) pairs admissible %d, surviving %d' % (L, case, c[0], c[1], c[2], c[3]))
