"""Width of Astra's walk per level, and what the leftover candidates look like, for a few case A delta=1 tier-3 survivors.
Run under WSL: python3 walk_profile.py <repo_root> <hard_survivors.jsonl> [n]   (measurement only)"""
import io, json, os, sys, contextlib, re
repo = sys.argv[1]
sys.path.insert(0, os.path.join(repo, 'analysis', 'astra'))
import verify
rows = [json.loads(l) for l in open(sys.argv[2])]
n = int(sys.argv[3]) if len(sys.argv) > 3 else 6
pick = [r for r in rows if r['tier'] == 3 and r.get('cand_prefixes') and 60 <= r["cand_prefixes"] <= 700]
pick.sort(key=lambda r: (r['L'], -r['cand_prefixes']))
seen = {}
for r in pick: seen.setdefault((r['t'], r['L']), []).append(r)
for k, rs in sorted(seen.items()):
    for r in rs[:n]:
        Q = [int(x) for x in r['Q'].split()] if isinstance(r['Q'], str) else r['Q']
        buf = io.StringIO(); info = {}
        with contextlib.redirect_stdout(buf):
            unres, nodes, lvl = verify.check(r['case'], r['delta'], Q, verbose=True, info=info)
        widths = [int(x) for x in re.findall(r'level \d+ remaining (\d+)', buf.getvalue())]
        m = re.search(r"mass (\S+) fixed (.*?) remaining (\S+) N (\d+) LB (\S+)", buf.getvalue())
        cands = info.get('candidates', [])
        outs = {}
        for P in cands:
            try: o = verify.outside(verify.mul(list(P), [2, 1]))
            except ArithmeticError: o = 'tie'
            outs[o] = outs.get(o, 0) + 1
        pm1 = sorted({sum(c * (-1) ** i for i, c in enumerate(P)) for P in cands})
        p1 = sorted({sum(P) for P in cands})
        print('t%d L%d q1=%d Q0=%d F0=%.3f mass_left=%s N=%s rootLB=%s' % (r['t'], r['L'], r['q1'], r['q_last'], r['F0'], m.group(3), m.group(4), m.group(5)[:6]))
        print('   prefixes %d  widths/level %s' % (nodes, widths))
        print('   candidates %d  roots outside -> count %s  P(-1) values %s  P(1) values %s' % (len(cands), outs, pm1[:8], p1[:8]))
