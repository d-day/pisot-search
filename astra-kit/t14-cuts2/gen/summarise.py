"""python summarise.py FETCHED_DIR OUT_DIR
Reads the per-node result bundles (ops/small.sh: tables, claims, logs; no certificates) and writes
OUT_DIR/summary.json: for every (t, case, L) that was run, the number of first coefficients A_1 and of
(mask, A_1) branches before and after, whether every job finished, and whether the exact re-check of the
directory that holds its claims passed.  Also unpacks the claims files, tables and logs under OUT_DIR/<node>/.
Proves nothing; it only reports what the checker printed."""
import sys, json, os, glob, re
src, dst = sys.argv[1], sys.argv[2]
# first L excluded by the production tables today (worker.py: min of ASTRA_EXCL_L and ROOT_EXCL_L); read-only copy
PROD = {14: dict(A0=9, A1=8, B0=9, B1=9), 15: dict(A0=10, A1=9, B0=10, B1=9),
        16: dict(A0=10, A1=10, B0=11, B1=10), 17: dict(A0=11, A1=None, B0=11, B1=10)}
squares = {}; checks = []; l2 = {}; base14 = {}
for f in sorted(glob.glob(os.path.join(src, '*.json'))):
    node = os.path.basename(f)[:-5]; d = json.load(open(f))
    nd = os.path.join(dst, node); os.makedirs(nd, exist_ok=True)
    for name, text in d['logs'].items():
        open(os.path.join(nd, os.path.basename(name)), 'w', newline='\n').write(re.sub(r'(?im)^.*(ntfy|token).*$', '[line removed]', text))
    for name, text in d['claims'].items():
        open(os.path.join(nd, os.path.basename(name)), 'w', newline='\n').write(text)
    for name, tab in d['tables'].items():
        json.dump(tab, open(os.path.join(nd, os.path.basename(name)), 'w'))
    for name, tab in d['l2'].items():
        json.dump(tab, open(os.path.join(nd, os.path.basename(name)), 'w'))
        l2[(node, int(re.search(r'table_l2_t(\d+)', name).group(1)))] = tab
    def passed(T):
        """the re-check logs of this node for t = T, newest kind first; (passed?, text of the summary line, claims checked)"""
        best = None
        for ln in ('logs/recheck_t%d_l2.log' % T, 'logs/recheck_t%d.log' % T):
            txt = d['logs'].get(ln, '')
            m = re.search(r'root claims: (\d+) checked, (\d+) uncovered', txt)
            if m and best is None:
                ok = 'RESULT: all certificates passed, all claims covered' in txt
                w = re.search(r'certificates: (\d+) checked, (\d+) failed', txt); wall = re.search(r'wall (\d+) s, CPU (\d+) s on (\d+) processes', txt)
                best = dict(log=ln, ok=ok, claims=int(m.group(1)), uncovered=int(m.group(2)), certs=int(w.group(1)), failed=int(w.group(2)),
                            wall=int(wall.group(1)), cpu=int(wall.group(2)), nproc=int(wall.group(3)),
                            l2=re.search(r'level 2: .*', txt).group(0) if re.search(r'level 2: .*', txt) else None)
        return best
    for name, tab in d['tables'].items():
        if name.startswith('logs/') and 'full' not in name:                   # t = 14: the table relative to the baseline's survivors
            base14 = {k: dict(a1_before=v['old'], a1_after=len(v['new']), branches_before=v['pairs_old'], branches_after=v['pairs_new'],
                              a1_left=v['new'], not_finished=v['not_finished']) for k, v in tab.items()}
            continue
        if name == 'out/root/table_t14.json': continue                         # a copy of one of the two tables in logs/
        T = int(re.search(r'table_t(\d+)', name).group(1))
        rc = passed(T)
        nclaims = sum(v.count('\n') for k, v in d['claims'].items() if re.search(r'claims_t%d\.jsonl' % T, k))
        ok = bool(rc and rc['ok'] and rc['claims'] >= nclaims and nclaims > 0)
        checks.append(dict(node=node, t=T, table=name, claims_in_file=nclaims, recheck=rc, counted_as_checked=ok))
        for key, v in tab.items():
            L, case = key.split(); L = int(L)
            squares.setdefault(str(T), {}).setdefault(case, {})[str(L)] = dict(
                a1_before=v['old'], a1_after=len(v['new']), branches_before=v['pairs_old'], branches_after=v['pairs_new'],
                a1_left=v['new'], not_finished=v['not_finished'], checked=ok, node=node)
for key, v in base14.items():          # t = 14: what is left of the baseline's own survivors (the baseline's certificates cover the rest)
    L, case = key.split()
    e = squares.get('14', {}).get(case, {}).get(L)
    if e is not None:
        e['left_of_baseline_branches'] = v['branches_after']; e['baseline_branches'] = v['branches_before']
        e['left_of_baseline_a1'] = v['a1_after']; e['baseline_a1'] = v['a1_before']; e['baseline_not_finished'] = v['not_finished']
json.dump(dict(prod={str(t): v for t, v in PROD.items()}, squares=squares, checks=checks, t14_baseline=base14,
               level2={'%s t=%d' % k: v for k, v in l2.items()}), open(os.path.join(dst, 'summary.json'), 'w'), indent=1)
for c in checks: print(c['node'], 't=%d' % c['t'], c['table'], 'claims', c['claims_in_file'], 'checked' if c['counted_as_checked'] else 'NOT counted as checked', c['recheck'] and {k: c['recheck'][k] for k in ('log', 'ok', 'claims', 'certs', 'failed', 'wall', 'nproc')})
for T in sorted(squares):
    for case in sorted(squares[T]):
        print('t=%s %s:' % (T, case), '  '.join('L=%s %d->%d%s%s' % (L, s['branches_before'], s['branches_after'], '' if s['checked'] else '?', '!' if s['not_finished'] else '')
                                                 for L, s in sorted(squares[T][case].items(), key=lambda kv: -int(kv[0]))))
