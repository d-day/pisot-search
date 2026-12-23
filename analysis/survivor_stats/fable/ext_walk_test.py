"""EXPERIMENT (not production, not reviewed): case A walk continued through the forced levels, as case B already does.
verify_ext.py = analysis/astra/verify.py with the level loop `range(1, d-2)` for both cases.
Checks: (1) verify.controls() still preserves the planted real Pisot polynomials (case A, degrees up to 72);
        (2) how many candidates are left on tier-3 survivors, original vs extended.
Run under WSL: python3 ext_walk_test.py <dir with verify_ext.py> <repo_root> <hard_survivors.jsonl> <max_prefixes> <time budget s> [skip-controls]"""
import io, json, os, re, sys, time, contextlib
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, os.path.join(sys.argv[2], 'analysis', 'astra'))
import verify
try:
    import verify_ext
except ImportError:
    import verify_ext_EXPERIMENT as verify_ext
t0 = time.time()
if len(sys.argv) <= 6:
    verify_ext.controls(); print('extended walk: controls() passed (planted Pisot polynomials kept)')
rows = [json.loads(l) for l in open(sys.argv[3])]
cap = int(sys.argv[4]); budget = float(sys.argv[5])
pick = sorted((r for r in rows if r['case'] == 'A' and r['tier'] >= 1 and r.get('cand_prefixes') and r['cand_prefixes'] <= cap), key=lambda r: r['cand_prefixes'])
tot = [0, 0, 0]; n = 0; lv = {}
for r in pick:
    if time.time() - t0 > budget: break
    Q = [int(x) for x in r['Q'].split()]
    i0 = {}; u0, n0, l0 = verify.check('A', r['delta'], Q, info=i0)
    buf = io.StringIO(); i1 = {}
    with contextlib.redirect_stdout(buf):
        u1, n1, l1 = verify_ext.check('A', r['delta'], Q, verbose=True, info=i1)
    w = [int(x) for x in re.findall(r'level \d+ remaining (\d+)', buf.getvalue())]
    half = r['d'] // 2 - 1
    died = next((i + 1 for i, x in enumerate(w) if x == 0), None)
    lv[(died - half) if died else None] = lv.get((died - half) if died else None, 0) + 1
    tot[0] += u0; tot[1] += u1; tot[2] += n1 - n0; n += 1
    if n <= 6: print('t%d L%d q1=%d: original %d candidates (%d prefixes); extended %d candidates (%d prefixes); widths %s (branching ends after level %d)' % (r['t'], r['L'], r['q1'], u0, n0, u1, n1, w, half))
print('survivors run: %d of %d (tier>=1, case A, <= %d prefixes); candidates left: original %d, extended %d; extra prefixes visited %d' % (n, len(pick), cap, tot[0], tot[1], tot[2]))
print('levels past the branching half at which the last path died (None = candidates left):', dict(sorted(lv.items(), key=lambda kv: (kv[0] is None, kv[0]))))
