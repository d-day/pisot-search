"""python summarise.py FETCHED_DIR OUT_DIR
Reads the result of each node and writes
OUT_DIR/summary.json: for every (t, case, L) that was run, the number of first coefficients A_1 and of
(mask, A_1) branches before and after, whether every job finished, and whether the exact re-check of the
directory that holds its claims passed.  Also unpacks the claims files, tables and logs under OUT_DIR/<node>/.
Proves nothing; it only reports what the checker printed.

A node's result is either a folder (what `job.py results ID` copies: the result folders `out/root*` or `root*`
with their tables and claims, and `logs/`; the certificates themselves are not read), or a bundle `NODE.json`
made by the old ops/small.sh with the same contents.  FETCHED_DIR may hold both; the node is the folder's or
the file's name."""
import sys, json, os, glob, re
src, dst = sys.argv[1], sys.argv[2]


def _table(t):
    return {k: dict(old=len(v['old']), new=v['new'], pairs_old=v.get('pairs_old'), pairs_new=v.get('pairs_new'),
                    not_finished=v.get('not_finished', []), per_mask={m: a for m, a in v.get('per_mask', {}).items() if a})
            for k, v in t.items()}


def _read(path, tail=None):
    with open(path, errors='replace') as f:
        return f.read()


def bundle_of(folder):
    """The bundle the old small.sh printed on a node, built from a folder of results: the tables and claims of each
    result folder, the level-2 tables, and the logs (all of a log if it is under 400 kB, else its last 60,000
    characters).  None if the folder holds no result folder and no logs.  Names are as on the node:
    out/<result folder>/<file> and logs/<file>."""
    out = {'tables': {}, 'l2': {}, 'logs': {}, 'claims': {}}
    base = os.path.join(folder, 'out') if os.path.isdir(os.path.join(folder, 'out')) else folder
    found = False
    for d in sorted(glob.glob(os.path.join(base, 'root*'))):
        if not os.path.isdir(d):
            continue
        found = True
        rel = 'out/' + os.path.basename(d)
        for f in sorted(glob.glob(os.path.join(d, 'table_t*.json'))):
            if os.path.basename(f).startswith('table_l2_t'):
                continue
            out['tables'][rel + '/' + os.path.basename(f)] = _table(json.load(open(f)))
        for f in sorted(glob.glob(os.path.join(d, 'table_l2_t*.json'))):
            out['l2'][rel + '/' + os.path.basename(f)] = [
                dict(L=r['L'], case=r['case'], mask=r['mask'], A1=r['A1'], admissible=r['admissible'], left=len(r['surviving']),
                     note=r['note']) for r in json.load(open(f))]
        for f in sorted(glob.glob(os.path.join(d, 'claims*.jsonl'))):
            out['claims'][rel + '/' + os.path.basename(f)] = _read(f)
    logs = os.path.join(folder, 'logs')
    for f in sorted(glob.glob(os.path.join(logs, 'table_t14_*.json'))):
        found = True
        out['tables']['logs/' + os.path.basename(f)] = _table(json.load(open(f)))
    for f in sorted(glob.glob(os.path.join(logs, '*.log'))):
        found = True
        text = _read(f)
        out['logs']['logs/' + os.path.basename(f)] = text if os.path.getsize(f) < 400000 else text[-60000:]
    return out if found else None


def sources():
    """(node, bundle) for every bundle file and every folder of results in FETCHED_DIR."""
    for f in sorted(glob.glob(os.path.join(src, '*.json'))):
        yield os.path.basename(f)[:-5], json.load(open(f))
    for sub in sorted(glob.glob(os.path.join(src, '*', ''))):
        d = bundle_of(sub)
        if d is not None:
            yield os.path.basename(os.path.normpath(sub)), d


# first L excluded by the production tables today (worker.py: min of ASTRA_EXCL_L and ROOT_EXCL_L); read-only copy
PROD = {14: dict(A0=9, A1=8, B0=9, B1=9), 15: dict(A0=10, A1=9, B0=10, B1=9),
        16: dict(A0=10, A1=10, B0=11, B1=10), 17: dict(A0=11, A1=None, B0=11, B1=10)}
squares = {}; checks = []; l2 = {}; base14 = {}
for node, d in sources():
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
