"""Run the production solver pieces on a list of survivors and record cost features.
Run under WSL (needs mpmath + sympy):  python3 probe_worker.py <repo_root> <in.jsonl> <out.jsonl> [lll_budget] [astra_cap] [procs]
Each input line: {"case","delta","Q":[...], ...}. Output adds:
  lll_status, lll_nodes, lat_vol, lll_box, lll_leaves, lll_sec   (LLL only, no Astra, node budget lll_budget)
  walk_unres, walk_prefixes, walk_level, walk_complete, walk_sec (Astra walk, cap astra_cap)
Measurement only; nothing here is ledger evidence."""
import json, os, sys, time
from multiprocessing import Pool
repo = sys.argv[1]
sys.path.insert(0, os.path.join(repo, 'muse-resume', 'pipeline'))
import pisot_solver as ps, q_search
LLL_BUDGET = int(sys.argv[4]) if len(sys.argv) > 4 else 60000
ASTRA_CAP = int(sys.argv[5]) if len(sys.argv) > 5 else 2000
PROCS = int(sys.argv[6]) if len(sys.argv) > 6 else 7

def one(r):
    Qc = list(r['Q']); case = r['case']; delta = r['delta']
    t = len(Qc) - 1; L = Qc[0]; d = q_search.degree_d(case, t, delta)
    A_asc = q_search.reconstruct_A_coeffs(Qc, delta)
    out = dict(r)
    if LLL_BUDGET > 0:
        t0 = time.time()
        res = ps._lll_certify(case, delta, Qc, 2, 60, LLL_BUDGET, t0, t, L, d, A_asc)
        out.update(lll_status=res['status'], lll_nodes=res['bb_nodes'], lat_vol=res['lat_vol'],
                   lll_box=float(res['lll_box']), lll_leaves=res['leaves_checked'], lll_sec=round(time.time() - t0, 2))
    if ASTRA_CAP > 0:
        t0 = time.time(); info = {}
        unres, nodes, lvl = ps._astra_verify.check(case, delta, Qc, k=2, info=info, max_prefixes=ASTRA_CAP)
        out.update(walk_unres=unres, walk_prefixes=nodes, walk_level=lvl,
                   walk_complete=bool(info.get('complete')) or unres == 0, walk_sec=round(time.time() - t0, 2))
    return out

if __name__ == '__main__':
    rows = [json.loads(l) for l in open(sys.argv[2])]
    with Pool(PROCS) as p, open(sys.argv[3], 'w') as f:
        for o in p.imap_unordered(one, rows, chunksize=1):
            f.write(json.dumps(o) + '\n'); f.flush()
