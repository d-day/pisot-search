"""python report.py SUMMARY.json LEDGER_t13.json
Prints the before/after tables of the README from summary.json (summarise.py), as Markdown.
Weights: hours each (case, L) cost at t = 13 (ledger).  Inside a cell the weight is spread evenly over the
baseline's surviving branches; that model is crude and is stated next to every number it produces."""
import sys, json
S = json.load(open(sys.argv[1])); led = json.load(open(sys.argv[2]))
def rng(l):
    out = []
    for x in l:
        if out and x == out[-1][1] + 1: out[-1][1] = x
        else: out.append([x, x])
    return ', '.join('%d' % a if a == b else '%d..%d' % (a, b) for a, b in out) or '-'
order = lambda kv: (-int(kv[0].split()[0]), kv[0].split()[1])
b = S.get('t14_baseline') or {}
if b:
    print('### t = 14, root level, relative to the baseline (its 301 surviving A_1)\n')
    print('| L | case | A_1 before | A_1 after | branches before | branches after | A_1 left | t=13 hours | hours left, by A_1 | hours left, by branches |')
    print('|---|---|---|---|---|---|---|---|---|---|')
    tot = dict(a0=0, a1=0, p0=0, p1=0, w=0.0, wa=0.0, wp=0.0)
    for key, v in sorted(b.items(), key=order):
        L, case = key.split(); h = led.get('%s:%s' % (case, L), [None])[0]
        tot['a0'] += v['a1_before']; tot['a1'] += v['a1_after']; tot['p0'] += v['branches_before']; tot['p1'] += v['branches_after']
        ha = hp = ''
        if h is not None and v['a1_before']:
            fa = v['a1_after'] / v['a1_before']; fp = v['branches_after'] / v['branches_before']
            tot['w'] += h; tot['wa'] += h * fa; tot['wp'] += h * fp; ha = '%.1f' % (h * fa); hp = '%.1f' % (h * fp)
        print('| %s | %s | %d | %d | %d | %d | %s%s | %s | %s | %s |' % (L, case, v['a1_before'], v['a1_after'], v['branches_before'], v['branches_after'], rng(v['a1_left']),
              ' (not finished: masks %s)' % v['not_finished'] if v['not_finished'] else '', '%.1f' % h if h is not None else 'no ledger entry', ha, hp))
    print('| all | | %d | %d | %d | %d | | %.1f | %.1f | %.1f |' % (tot['a0'], tot['a1'], tot['p0'], tot['p1'], tot['w'], tot['wa'], tot['wp']))
    print('\nUnweighted: A_1 (sum over cells) %d -> %d, factor %.2f; branches %d -> %d, factor %.2f.' % (
        tot['a0'], tot['a1'], tot['a0'] / max(1, tot['a1']), tot['p0'], tot['p1'], tot['p0'] / max(1, tot['p1'])))
    print('Weighted by t = 13 hours (cells with a ledger entry, %.0f h): %.1f h left by A_1 (factor %.1f), %.1f h left by branches (factor %.1f).\n' % (
        tot['w'], tot['wa'], tot['w'] / tot['wa'] if tot['wa'] else float('inf'), tot['wp'], tot['w'] / tot['wp'] if tot['wp'] else float('inf')))
def level2(T):
    l2rows = [r for k, v in S.get('level2', {}).items() if k.endswith('t=%d' % T) for r in v]
    if not l2rows: return
    print('### t = %d, level 2: (A_1, A_2) pairs on the branches that survive the root level\n' % T)
    print('| L | case | surviving (mask, A_1) | with a finished level-2 run | closed completely | admissible A_2 (finished runs) | A_2 left | factor on finished runs |')
    print('|---|---|---|---|---|---|---|---|')
    agg = {}
    for r in l2rows:
        a = agg.setdefault((r['L'], r['case']), [0, 0, 0, 0, 0])
        fin = not any('NOT FINISHED' in str(n) for n in r['note'])
        a[0] += 1; a[1] += fin
        if fin: a[2] += r['left'] == 0; a[3] += r['admissible']; a[4] += r['left']
    for (L, case), a in sorted(agg.items(), key=lambda kv: (-kv[0][0], kv[0][1])):
        print('| %d | %s | %d | %d | %d | %d | %d | %s |' % (L, case, a[0], a[1], a[2], a[3], a[4], '%.1f' % (a[3] / a[4]) if a[4] else ('all excluded' if a[3] else '-')))
    for L in sorted({k[0] for k in agg}, reverse=True):
        t = [sum(a[i] for k, a in agg.items() if k[0] == L) for i in range(5)]
        print('| %d | all | %d | %d | %d | %d | %d | %s |' % (L, t[0], t[1], t[2], t[3], t[4], '%.1f' % (t[3] / t[4]) if t[4] else '-'))
    print()
level2(14)
for T in sorted(S['squares'], key=int):
    print('### t = %s, root level, full range of A_1 (no baseline used)\n' % T)
    print('| L | case | A_1 before | A_1 after | branches before | branches after | A_1 left | re-check |')
    print('|---|---|---|---|---|---|---|---|')
    rows = [('%s %s' % (L, case), v) for case, d in S['squares'][T].items() for L, v in d.items()]
    for key, v in sorted(rows, key=order):
        L, case = key.split()
        print('| %s | %s | %d | %d | %d | %d | %s%s | %s |' % (L, case, v['a1_before'], v['a1_after'], v['branches_before'], v['branches_after'],
              rng(v['a1_left']) if len(v['a1_left']) < 400 else '%d values' % len(v['a1_left']),
              ' (not finished, counted as alive: masks %s)' % v['not_finished'] if v['not_finished'] else '', 'passed' if v['checked'] else 'NOT passed / not run'))
    print()
    if int(T) != 14: level2(int(T))
print('### Re-checks\n')
print('| node | t | certificates checked | failed | claims checked | uncovered | wall s | processes | result |')
print('|---|---|---|---|---|---|---|---|---|')
for c in S['checks']:
    r = c['recheck']
    if r: print('| %s | %d | %d | %d | %d | %d | %d | %d | %s |' % (c['node'], c['t'], r['certs'], r['failed'], r['claims'], r['uncovered'], r['wall'], r['nproc'], 'passed' if r['ok'] else 'FAILED'))
    else: print('| %s | %d | - | - | - | - | - | - | not run |' % (c['node'], c['t']))
    if r and r.get('l2'): print('| | | %s | | | | | | |' % r['l2'])
