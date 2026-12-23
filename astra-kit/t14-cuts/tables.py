"""Tables from the checker's own reading of the certificate file (nothing is taken from the
generator's summaries).   python tables.py certs.jsonl [proposal_candidates.jsonl]"""
import sys, json
from collections import defaultdict
import certify

def load(path):
    cover = defaultdict(certify.Cover); n = 0; worst = -1e9
    for line in open(path):
        if not line.strip(): continue
        c = json.loads(line)
        ok, where, ub = certify.check(c)
        assert ok, ('certificate failed', c['case'], c['L'], c['mask'], c.get('prefix'), c['range'])
        n += 1; worst = max(worst, ub)
        if not c.get('prefix'):
            cover[(c['t'], c['case'], c['L'], c['mask'])].add(*c['range'])
    return cover, n, worst


if __name__ == '__main__':
    cover, n, worst = load(sys.argv[1])
    prop = {}
    if len(sys.argv) > 2:
        for line in open(sys.argv[2]):
            r = json.loads(line)
            prop[(r['case'], r['L'], r['mask'])] = r
    print('Certificates checked: %d, all pass; least negative proved bound %.6f.' % (n, worst))
    out = {}
    for t in sorted({k[0] for k in cover}):
        print('\n## t = %d\n' % t)
        print('`A_1` is the second coefficient of `H0`; `E1 = %dL - A_1`. A mask is listed with its own window when it is still alive.\n' % (2*t))
        print('| case | L | admissible A_1 | masks alive: window | A_1 window (union) | E1 window | values kept |' + (' handoff window |' if prop else ''))
        print('|---|---|---|---|---|---|---|' + ('---|' if prop else ''))
        tot_range = tot_keep = 0
        for L in sorted({k[2] for k in cover if k[0] == t}, reverse=True):
            for case in ('A0', 'A1', 'B0', 'B1'):
                have = [m for m in range(8) if (t, case, L, m) in cover]
                if not have: continue
                cell = certify.Cell(t, case, L, 0)
                alive = {}
                for mask in have:
                    g = cover[(t, case, L, mask)].gaps(cell.lo, cell.hi)
                    if g: alive[mask] = g
                missing = sorted(set(range(8)) - set(have))
                union = sorted(set(a for g in alive.values() for a in g))
                pw = ''
                if prop and t == 14:
                    ks = [prop[(case, L, m)]['A1_keep'] for m in range(8) if (case, L, m) in prop and prop[(case, L, m)].get('A1_keep')]
                    if ks: pw = ' %d..%d (%d) |' % (min(k[0] for k in ks), max(k[1] for k in ks), max(k[1] for k in ks)-min(k[0] for k in ks)+1)
                    else: pw = ' |'
                elif prop: pw = ' |'
                tot_range += cell.hi-cell.lo+1; tot_keep += len(union)
                out['t=%d %s L=%d' % (t, case, L)] = dict(lo=cell.lo, hi=cell.hi, missing_masks=missing,
                        alive={m: g for m, g in alive.items()}, union=union)
                if missing:
                    print('| %s | %d | %d..%d | INCOMPLETE: no certificates for masks %s | | | |%s' % (case, L, cell.lo, cell.hi, missing, pw)); continue
                if not union:
                    print('| %s | %d | %d..%d | none | **excluded** | – | 0 |%s' % (case, L, cell.lo, cell.hi, pw))
                else:
                    masks = ', '.join('%d: %d..%d' % (m, g[0], g[-1]) + ('' if len(g) == g[-1]-g[0]+1 else ' (%d values)' % len(g)) for m, g in sorted(alive.items()))
                    print('| %s | %d | %d..%d | %s | %d..%d | %d..%d | %d |%s' % (case, L, cell.lo, cell.hi, masks, union[0], union[-1],
                          2*t*L-union[-1], 2*t*L-union[0], len(union), pw))
        print('\nAdmissible A_1 values over these cells: %d; kept: %d (%.1f%%).' % (tot_range, tot_keep, 100.0*tot_keep/max(tot_range, 1)))
    json.dump(out, open(sys.argv[1].replace('.jsonl', '_windows.json'), 'w'), indent=1)
