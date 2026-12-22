#!/usr/bin/env python3
"""Run the 'astra_candidates' method on survivors and compare with what LLL found.

  python3 analysis/survivor_budgets/candidates_crosscheck.py IN.jsonl OUT.jsonl [--cap 20000] [--cap-b 2000] [--procs 4]

IN has one survivor or one recheck attempt per line: {"case", "t", "delta", "L",
"Q", optional "status"}. Lines for the same survivor are merged; its LLL answer
is EMPTY or FOUND if any line says so, else none.

OUT gets one line per survivor: the new status (EMPTY, FOUND, or null when the
walk hit the cap or a candidate could not be decided), prefixes, candidates and
seconds. LLL is never run here. Exit code 1 if any new answer disagrees with LLL.
Runs at nice 19.
"""
import argparse, json, os, sys, time, multiprocessing as mp

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, 'muse-resume', 'pipeline'))
sys.path.insert(0, os.path.join(REPO, 'analysis', 'astra'))
CAP = 20000


def one(item):
    import verify, pisot_solver
    t0 = time.time()
    info, out = {}, {k: item[k] for k in ('case', 't', 'delta', 'L', 'Q', 'lll')}
    try:
        unres, prefixes, _ = verify.check(item['case'], item['delta'], item['Q'], k=2,
                                          max_prefixes=item["cap"], info=info)
        status, sols, n_cand = None, [], None
        if unres == 0:
            status, n_cand = 'EMPTY', 0
        elif info.get('complete'):
            n_cand = len(info['candidates'])
            status, sols = pisot_solver.decide_astra_candidates(info['candidates'])
        out.update(status=status, cap=item["cap"], prefixes=prefixes, candidates=n_cand, pisot_solutions=sols)
    except Exception as e:  # record and move on
        out.update(status=None, error=repr(e)[:200])
    out['sec'] = round(time.time() - t0, 3)
    return out


def main():
    global CAP
    ap = argparse.ArgumentParser()
    ap.add_argument('inp'); ap.add_argument('out')
    ap.add_argument('--cap', type=int, default=CAP)
    ap.add_argument("--cap-b", type=int, default=None, help="cap for case B (default: --cap)")
    ap.add_argument('--procs', type=int, default=4)
    a = ap.parse_args()
    CAP = a.cap
    os.nice(19)
    items = {}
    for ln in open(a.inp):
        if not ln.strip():
            continue
        r = json.loads(ln)
        key = (r['case'], r['t'], r['delta'], r['L'], tuple(r['Q']))
        it = items.setdefault(key, dict(case=r['case'], t=r['t'], delta=r['delta'], L=r['L'],
                                        Q=r['Q'], lll=None))
        if r.get('status') in ('EMPTY', 'FOUND'):
            it['lll'] = r['status']
    n = settled = agree = disagree = 0
    cap_b = CAP if a.cap_b is None else a.cap_b
    work = [dict(it, cap=CAP if it["case"] == "A" else cap_b) for it in items.values()]
    with mp.Pool(a.procs) as pool, open(a.out, "w") as f:
        for r in pool.imap_unordered(one, work):
            f.write(json.dumps(r) + '\n'); f.flush()
            n += 1
            if r['status']:
                settled += 1
                if r['lll']:
                    if r['lll'] == r['status']:
                        agree += 1
                    else:
                        disagree += 1
                        print('DISAGREE', json.dumps(r), flush=True)
    print(f'survivors {n}  settled by astra {settled}  not settled {n - settled}  '
          f'agree with LLL {agree}  disagree {disagree}')
    return 1 if disagree else 0


if __name__ == '__main__':
    sys.exit(main())
