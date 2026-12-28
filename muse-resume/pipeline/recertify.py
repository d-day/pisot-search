#!/usr/bin/env python3
"""Re-certify Stage-1 survivors that the inline check left undecided.

The worker certifies each AM-GM survivor inline with a bounded LLL budget
(q_search.INLINE_LLL_NODES, default 1M) so a hard simplex cannot stall a
time-sliced subtask. Survivors that run past it are stored with
lll_status 'BUDGET_EXCEEDED' (or 'ERROR') and are undecided: not ruled out.

This script reruns those survivors (default: one pass at 20M nodes) and appends one line per
attempt to recert_results.jsonl beside the results file. It never rewrites
q_search_results.jsonl. A survivor counts as resolved once any attempt returns
EMPTY or FOUND; FOUND is a valid Pisot and is reported loudly.

  python3 recertify.py                 # everything undecided, default budgets
  python3 recertify.py --task B,13,1,4 # one task
  python3 recertify.py --summary       # counts only, no work
  python3 recertify.py --budgets 2000000,20000000 --procs 8

Runs at low priority (nice 19) so it can share a host with the search.
"""
import argparse, concurrent.futures, datetime, json, os, socket, sys, time

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)
import evidence  # noqa: E402
import walk_selection  # noqa: E402

UNDECIDED = ('BUDGET_EXCEEDED', 'ERROR')
# One pass: a budget is only a ceiling, so survivors that settle stop early,
# and a 2M step only added a wasted attempt for the hard ones (2026-12-22
# data, docs/SURVIVOR_BUDGETS.md). Beyond 20M, more budget rarely helps.
DEFAULT_BUDGETS = (20_000_000,)
# Astra walk caps for a recheck (prefixes). Measured 2026-12-22,
# docs/SURVIVOR_BUDGETS.md section 5:
# - Case A walks are short (at most 9,589 prefixes) and settle what LLL cannot,
#   so they get 20,000 before LLL.
# - Case B walks are long (minutes) where LLL takes seconds, so they keep the
#   search's 2,000 before LLL.
# - If LLL still runs out, the walk is repeated up to 200,000.
ASTRA_CAP_A = 20_000
ASTRA_CAP_B = 2_000
ASTRA_LATE_CAP = 200_000
# Bump when the solver gains a method that can settle survivors an older run
# gave up on. Attempts recorded under an older version do not count as tried.
# 2: astra_candidates (2026-12-22).
SOLVER_VERSION = 2


def surv_key(case, t, delta, L, Q):
    return f'{case}|{t}|{delta}|{L}|' + ','.join(str(int(c)) for c in Q)


def _add(e, rec):
    """Count one more record of a survivor in its entry of load_recert."""
    d = evidence.combine([evidence.decision(rec, recheck=True), e['resolved'] or evidence.OPEN,
                          evidence.UNRESOLVED if e.get('unresolved') else evidence.OPEN])
    if d == evidence.UNRESOLVED:
        e['unresolved'] = True
    e['resolved'] = d if d in (evidence.EMPTY, evidence.FOUND) else None


def load_recert(path):
    """key -> {'resolved': status or None, 'max_budget': int}, whatever order the records are in
    (evidence.py: FOUND, then an unresolved direct test, then EMPTY)."""
    out = {}
    if not os.path.exists(path):
        return out
    for ln in open(path):
        if not ln.strip():
            continue
        try:
            r = json.loads(ln)
        except ValueError:
            continue  # torn last line
        e = out.setdefault(r['key'], {'resolved': None, 'max_budget': 0})
        _add(e, r)
        if int(r.get('solver', 1)) >= SOLVER_VERSION:
            e['max_budget'] = max(e['max_budget'], int(r.get('max_nodes', 0)))
    return out


def undecided_survivors(results_path, task=None, unresolved=None):
    """[(case, t, delta, L, Q, inline_status)] from the results ledger, deduped.
    The ledger is the results file plus the per-cell files in the ledger/ folder beside it.
    unresolved: a set that gets the keys whose direct test is on record as unresolved."""
    seen, out = set(), []
    if not os.path.exists(results_path):
        return out
    for ln in open(results_path):
        if not ln.strip():
            continue
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        key = (r.get('case'), r.get('t'), r.get('delta'), r.get('L'))
        if task is not None and key != task:
            continue
        for s in r.get('survivors') or []:
            st = s.get('lll_status')
            if st not in UNDECIDED and evidence.decision(s) != evidence.UNRESOLVED:
                continue
            k = surv_key(*key, s['Q'])
            if unresolved is not None and evidence.decision(s) == evidence.UNRESOLVED:
                unresolved.add(k)
            if k in seen:
                continue
            seen.add(k)
            out.append((*key, list(s['Q']), st))
    # Cells kept as their own files under ledger/ beside the results file (cluster/ledger_archive.py).
    # Their summary files list every undecided candidate, so no cell file is opened.
    import committed_ledger
    archive = committed_ledger.archive_dir_of(results_path)
    for cr in committed_ledger.compact_rows(archive):
        key = (cr['case'], cr['t'], cr['delta'], cr['L'])
        if task is not None and key != task:
            continue
        for i, skey in cr['und']:
            st = cr['raw'][i]
            if (st not in UNDECIDED and i not in cr['held']) or skey is None:
                continue
            k = surv_key(*key, [int(x) for x in skey.split('|')[-1].split(',')])
            if unresolved is not None and i in cr['held']:
                unresolved.add(k)
            if k in seen:
                continue
            seen.add(k)
            out.append((*key, [int(x) for x in skey.split('|')[-1].split(',')], st))
    return out


def _work(args):
    case, t, delta, L, Q, max_nodes, trace_k, late_cap = args
    import pisot_solver
    walk = walk_selection.current()    # outside the try: never an ERROR record
    record = walk_selection.new_record(walk)
    t0 = time.time()
    try:
        res = pisot_solver.certify_Q_simplex(
            case, delta, Q, trace_k=trace_k, max_nodes=max_nodes,
            astra_cap=ASTRA_CAP_A if case == 'A' else ASTRA_CAP_B, astra_late_cap=late_cap,
            **walk_selection.solver_kwargs(pisot_solver.certify_Q_simplex, walk, record))
        out = {'status': res['status'], 'method': res.get('method'),
               'astra_prefixes': res.get('astra_prefixes'),
               'lll_nodes_spent': res.get('lll_nodes_spent'),
               'bb_nodes': res.get('bb_nodes'), 'lll_box': res.get('lll_box'),
               'leaves_checked': res.get('leaves_checked'),
               'search_complete': res.get('search_complete'),
               'pisot_solutions': res.get('pisot_solutions') or [],
               'elapsed': round(time.time() - t0, 3)}
    except Exception as e:  # keep going; the survivor stays undecided
        out = {'status': 'ERROR', 'error': repr(e)[:300],
               'elapsed': round(time.time() - t0, 3)}
    walk_selection.store(out, record, method='method')       # nothing in python mode
    return out


def summarize(survs, recert):
    by_task, unresolved, found = {}, 0, 0
    for case, t, delta, L, Q, _ in survs:
        e = recert.get(surv_key(case, t, delta, L, Q))
        st = e['resolved'] if e else None
        if st == 'FOUND':
            found += 1
        if st is None:
            unresolved += 1
            k = f'{case}{t} d{delta} L{L}'
            by_task[k] = by_task.get(k, 0) + 1
    return unresolved, found, by_task


def notify_found(case, t, delta, L, Q, solutions):
    # Topic from PISOT_NTFY_TOPIC (what nodes set) or NTFY_TOPIC; unset sends nothing.
    import pisot_ntfy
    pisot_ntfy.send_notice(pisot_ntfy.pisot_found_recheck((case, t, delta, L), Q, solutions))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--results', default=os.path.join(BASE, 'q_search_results.jsonl'))
    ap.add_argument('--out', default=None, help='default: recert_results.jsonl beside --results')
    ap.add_argument('--task', default=None, help='CASE,t,delta,L e.g. B,13,1,4')
    ap.add_argument('--budgets', default=','.join(map(str, DEFAULT_BUDGETS)))
    ap.add_argument('--astra-late-cap', type=int, default=ASTRA_LATE_CAP,
                    help='prefix cap for the Astra walk repeated after LLL runs out (0: off)')
    ap.add_argument('--procs', type=int, default=max(1, (os.cpu_count() or 2) // 4))
    ap.add_argument('--trace-k', type=int, default=2)
    ap.add_argument('--summary', action='store_true')
    ap.add_argument('--no-nice', action='store_true')
    a = ap.parse_args(argv)
    walk_selection.start()

    out_path = a.out or os.path.join(os.path.dirname(os.path.abspath(a.results)),
                                     'recert_results.jsonl')
    task = None
    if a.task:
        c, t, d, L = a.task.split(',')
        task = (c, int(t), int(d), int(L))
    budgets = [int(b) for b in a.budgets.split(',') if b]

    unresolved_keys = set()
    survs = undecided_survivors(a.results, task, unresolved_keys)
    recert = load_recert(out_path)
    for k in unresolved_keys:
        _add(recert.setdefault(k, {'resolved': None, 'max_budget': 0}), {'method': walk_selection.UNRESOLVED})
    unresolved, found, by_task = summarize(survs, recert)
    print(f'undecided inline: {len(survs)}  still unresolved: {unresolved}  '
          f'FOUND: {found}', flush=True)
    for k, n in sorted(by_task.items()):
        print(f'  {k}: {n}', flush=True)
    if a.summary or unresolved == 0:
        return 0 if found == 0 else 2

    if not a.no_nice:
        try:
            os.nice(19)
        except (AttributeError, OSError):
            pass

    host = socket.gethostname()
    with open(out_path, 'a') as out, \
            concurrent.futures.ProcessPoolExecutor(max_workers=a.procs) as ex:
        for budget in budgets:
            todo = []
            for case, t, delta, L, Q, _ in survs:
                e = recert.get(surv_key(case, t, delta, L, Q))
                if e and (e['resolved'] or e['max_budget'] >= budget):
                    continue
                todo.append((case, t, delta, L, Q, budget, a.trace_k, a.astra_late_cap))
            if not todo:
                continue
            print(f'budget {budget:,}: {len(todo)} survivors on {a.procs} procs', flush=True)
            futs = {ex.submit(_work, w): w for w in todo}
            done_n = 0
            for fut in concurrent.futures.as_completed(futs):
                case, t, delta, L, Q = futs[fut][:5]
                res = fut.result()
                k = surv_key(case, t, delta, L, Q)
                if recert.get(k, {}).get('unresolved'):
                    res = walk_selection.withhold(res)
                rec = {'key': k, 'case': case, 't': t, 'delta': delta, 'L': L, 'Q': Q,
                       'max_nodes': budget, 'solver': SOLVER_VERSION, 'host': host,
                       'ts': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                       **res}
                out.write(json.dumps(rec) + '\n'); out.flush()
                e = recert.setdefault(k, {'resolved': None, 'max_budget': 0})
                e['max_budget'] = max(e['max_budget'], budget)
                _add(e, res)
                if res['status'] == 'FOUND':
                    msg = f'VALID PISOT {case}{t} d{delta} L{L} Q={Q} {res["pisot_solutions"]}'
                    print(msg, flush=True)
                    notify_found(case, t, delta, L, Q, res['pisot_solutions'])
                done_n += 1
                if done_n % 50 == 0 or done_n == len(todo):
                    print(f'  {done_n}/{len(todo)}', flush=True)

    unresolved, found, by_task = summarize(survs, recert)
    print(f'final: still unresolved {unresolved}  FOUND {found}', flush=True)
    for k, n in sorted(by_task.items()):
        print(f'  {k}: {n}', flush=True)
    return 2 if found else (1 if unresolved else 0)


if __name__ == '__main__':
    sys.exit(main())
