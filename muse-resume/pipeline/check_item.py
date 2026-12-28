#!/usr/bin/env python3
"""One batch of survivors for a work-list job: many nodes check one survivor file together.

Two uses, both started by cluster/node/program_job.py (docs/WORK_LIST_JOBS.md, "Survivors on many nodes"):

  check_item.py make-items FILE [--per-item N] [--t-min T] [--t-max T] [--per-cell N]
      prints the job's items as JSON lines, one batch of survivors each.  FILE is a survivor file of
      this repository, as for check_run.py.  Every node runs this on the same commit, so every node
      gets the same list; the list is the same however often it is made.

  check_item.py ITEM_FILE ITEM_OUT WORKERS
      checks the survivors of one item with the verifier, exactly as check_run.py does (the same
      functions: load_survivors, the stage timing, certify_Q_simplex and its settings from
      PISOT_TEST_BB, _BB_THREADS, _WALK, _WALK_TRACE, _FIRST_HIT, _MAX_NODES, _LATE_CAP, _WALK_CAP_A and _WALK_CAP_B).
      It writes ITEM_OUT/survivors.jsonl, one line per survivor with its answer and the seconds of
      each stage, and ITEM_OUT/result.json.

An item is {"file", "t_min", "t_max", "per_cell", "first", "count", "n"}, and "tier" and "part" when the
job set PISOT_TEST_SURVIVORS_TIER or _PART: the survivors first ..
first+count of the sorted list that load_survivors makes from FILE, whose length must be n.  If the
file gives another length, nothing is checked and the item fails: two nodes must never cut one file in
different places.

result.json says "complete": true only when every survivor of the batch got an answer from the verifier.
A survivor whose check raised an error has no answer: the item is not complete and is run again.
EMPTY and FOUND are answers.  Anything else (the budget ran out) is an answer too, but it is NOT a proof
that the survivor is empty: it is counted in "open" and must be read as undecided.
Nothing here counts toward the proof.  Exit codes: 0 the item ran (read "complete"), 1 refused or the
pool broke.
"""
import argparse
import collections
import concurrent.futures
import hashlib
import json
import multiprocessing
import os
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(BASE))
if BASE not in sys.path:
    sys.path.insert(0, BASE)
import check_run  # noqa: E402

DEFAULT_PER_ITEM = 25
MAX_PER_ITEM = 500          # a result.json that lists the open and found survivors must fit one table record
MAX_LISTED = 20             # survivors named in result.json; survivors.jsonl in the output has them all
SETTLED = check_run.SETTLED


def inside_repo(path, repo=None):
    """True when `path` is a file under the repository (links followed): a survivor file must come from the
    commit, or two nodes could be handed different files."""
    root = os.path.realpath(repo or REPO)
    return os.path.commonpath([root, os.path.realpath(path)]) == root


def survivors_digest(survivors):
    """SHA-256 of the survivors an item list was cut from (their cells and Q), in the order load_survivors gives.
    The count alone would let two nodes with different files of the same length cut them in different places."""
    rows = [[it['case'], it['t'], it['delta'], it['L'], list(it['Q'])] + ([it['k']] if 'k' in it else [])
            for it in survivors]
    return hashlib.sha256(json.dumps(rows, separators=(',', ':')).encode()).hexdigest()


def make_items(path, per_item=DEFAULT_PER_ITEM, t_min=1, t_max=99, per_cell=0, rel=None, tier='all', part=None):
    """[(item id, payload)] for the survivors of PATH.  `rel` is the path the payload names (as the
    nodes find it from the repository root); default PATH itself."""
    if not 1 <= per_item <= MAX_PER_ITEM:
        raise SystemExit(f'ERROR: --per-item must be 1 to {MAX_PER_ITEM}, not {per_item}')
    survivors = check_run.load_survivors(path, t_min, t_max, per_cell, tier, part)
    n = len(survivors)
    if not n:
        raise SystemExit(f'ERROR: no survivors for t={t_min}..{t_max} in {path}')
    out, digest = [], survivors_digest(survivors)
    choice = {**({'tier': tier} if tier != 'all' else {}), **({'part': list(part)} if part else {})}
    for k, first in enumerate(range(0, n, per_item)):
        out.append((f's{k:05d}', {'file': rel or path, 't_min': t_min, 't_max': t_max, 'per_cell': per_cell,
                                  'first': first, 'count': min(per_item, n - first), 'n': n, 'digest': digest, **choice}))
    return out


def settings_from(env):
    """The verifier's settings, from the same names and checks as check_run.py."""
    import recertify
    import walk_selection
    refusal = walk_selection.test_run_refusal(True, env)
    if refusal:
        raise SystemExit('ERROR: ' + refusal)
    return {'walk_caps': check_run.walk_caps_from(env),
            'first_hit': check_run.first_hit_from(env),
            'bb': check_run.bb_engine_from(env),
            'walk': check_run.walk_engine_from(env),
            'walk_trace': check_run.walk_trace_from(env),
            'max_nodes': check_run.budget_from(env, 'MAX_NODES', recertify.DEFAULT_BUDGETS[-1]),
            'late_cap': check_run.budget_from(env, 'LATE_CAP', recertify.ASTRA_LATE_CAP)}


def solve_all(items, workers, cfg, on_result, serial=None, fn=None):
    """Check every survivor and call on_result(index, answer) as each finishes.  `serial(index, item)`
    stands in for the verifier in tests; without it a pool of `workers` processes is used, and `fn` (default
    check_run._check) is what each of them runs."""
    if serial is not None:
        for i, it in enumerate(items):
            on_result(i, serial(i, it))
        return
    ctx = multiprocessing.get_context('spawn')
    queue = ctx.SimpleQueue()
    ex = concurrent.futures.ProcessPoolExecutor(max(1, workers), mp_context=ctx,
                                                initializer=check_run._init_child, initargs=(queue,))
    live = {}
    try:
        todo = collections.deque(range(len(items)))
        while todo or live:
            while todo and len(live) < max(1, workers):
                i = todo.popleft()
                live[ex.submit(fn or check_run._check, i, items[i], cfg['max_nodes'], cfg['late_cap'],
                               cfg['walk_caps'], cfg['first_hit'], cfg['bb'], cfg.get('walk', 'python'),
                               cfg.get('walk_trace', False))] = i
            done, _ = concurrent.futures.wait(live, timeout=0.5,
                                              return_when=concurrent.futures.FIRST_COMPLETED)
            while not queue.empty():          # stage reports: nobody reads them here, but the pipe must not fill
                queue.get()
            for fut in done:
                on_result(live.pop(fut), fut.result())
    finally:
        # _init_child makes the pool's processes ignore SIGTERM.  When one of them dies (the kernel ran out of
        # memory), the executor holds its shutdown lock while it waits for the others to end after a SIGTERM
        # they ignore, and shutdown() below waits for that lock for ever.  Kill them first, so nothing waits.
        for p in multiprocessing.active_children():
            p.kill()
        ex.shutdown(wait=False, cancel_futures=True)


def summarise(items, answers, cfg, payload, wall):
    """The result.json of an item, from the survivors and their answers (index -> answer)."""
    status = collections.Counter(a['status'] for a in answers.values())
    errors = status['ERROR']
    open_status = {s: n for s, n in status.items() if s not in SETTLED and s != 'ERROR'}
    known = [(items[i], a) for i, a in answers.items() if items[i].get('known') and a['status'] in SETTLED]
    stage = collections.Counter()
    for a in answers.values():
        for k, v in (a.get('stage_sec') or {}).items():
            stage[k] += v

    def brief(i):
        it, a = items[i], answers[i]
        return {'case': it['case'], 't': it['t'], 'delta': it['delta'], 'L': it['L'], 'Q': it['Q'],
                'status': a['status'], **({'k': it['k']} if 'k' in it else {})}
    found = [i for i, a in answers.items() if a['status'] == 'FOUND']
    opened = [i for i, a in answers.items() if a['status'] not in SETTLED and a['status'] != 'ERROR']
    return {
        'complete': len(answers) == len(items) and errors == 0,
        'checked': len(answers), 'count': len(items),
        'file': payload['file'], 'first': payload['first'],
        'empty': status['EMPTY'], 'found': status['FOUND'],
        'open': sum(open_status.values()), 'open_by_status': open_status, 'errors': errors,
        'agree': sum(it['known'] == a['status'] for it, a in known),
        'disagree': sum(it['known'] != a['status'] for it, a in known),
        'found_items': [brief(i) for i in sorted(found)[:MAX_LISTED]],
        'open_items': [brief(i) for i in sorted(opened)[:MAX_LISTED]],
        'sec': round(sum(a.get('sec', 0) for a in answers.values()), 3),
        'wall_sec': round(wall, 3),
        'stage_sec': {k: round(v, 3) for k, v in sorted(stage.items())},
        'settings': {'max_nodes': cfg['max_nodes'], 'late_cap': cfg['late_cap'], 'walk_caps': cfg['walk_caps'],
                     'first_hit': cfg['first_hit'], 'bb': list(cfg['bb']),
                     'walk': cfg.get('walk', 'python'), 'walk_trace': cfg.get('walk_trace', False)},
    }


def _write_json(path, data):
    with open(path + '.tmp', 'w') as f:
        json.dump(data, f)
    os.replace(path + '.tmp', path)


def run_item(item_file, item_out, workers, env=None, repo=REPO, serial=None):
    """Check one item.  Returns the process exit status."""
    env = os.environ if env is None else env
    with open(item_file) as f:
        payload = json.load(f)
    os.makedirs(item_out, exist_ok=True)
    result = os.path.join(item_out, 'result.json')
    try:
        cfg = settings_from(env) if serial is None else {
            'walk_caps': {'A': 0, 'B': 0}, 'first_hit': False, 'bb': ('python', 1), 'max_nodes': 1, 'late_cap': 1}
        if not inside_repo(os.path.join(repo, payload['file']), repo):
            raise ValueError(f'{payload["file"]} is not a file of the repository')
        survivors = check_run.load_survivors(os.path.join(repo, payload['file']), payload['t_min'],
                                             payload['t_max'], payload['per_cell'],
                                             payload.get('tier', 'all'), payload.get('part'))
    except (OSError, ValueError, KeyError, SystemExit) as e:
        _write_json(result, {'complete': False, 'note': f'cannot start: {e}'[:300]})
        print(f'cannot start: {e}', flush=True)
        return 1
    if len(survivors) != payload['n'] or ('digest' in payload and survivors_digest(survivors) != payload['digest']):
        note = (f'{payload["file"]} has {len(survivors)} survivors here, or other survivors, than the list was made '
                f'for ({payload["n"]}): the file differs between nodes')
        _write_json(result, {'complete': False, 'note': note})
        print(note, flush=True)
        return 1
    batch = survivors[payload['first']:payload['first'] + payload['count']]
    if len(batch) != payload['count']:
        _write_json(result, {'complete': False, 'note': 'the item is outside the file'})
        return 1
    answers = {}
    path = os.path.join(item_out, 'survivors.jsonl')
    t0 = time.time()
    with open(path, 'w') as out:
        def on_result(i, res):
            answers[i] = res
            it = batch[i]
            out.write(json.dumps({**check_run.identity(it), **res}) + '\n')
            out.flush()
            if res['status'] == 'FOUND' or (it['known'] and res['status'] in SETTLED and res['status'] != it['known']):
                print(f"LOOK: {it['case']}{it['t']} d{it['delta']} L{it['L']} Q={it['Q']} is "
                      f"{res['status']}, known {it['known']}", flush=True)
        try:
            solve_all(batch, workers, cfg, on_result, serial)
        except Exception as e:              # a pool that broke (a worker process died): nothing is recorded
            print(f'the pool broke: {e!r}'[:300], flush=True)
            return 1
    summary = summarise(batch, answers, cfg, payload, time.time() - t0)
    _write_json(result, summary)
    print(f'item {payload["first"]}+{payload["count"]}: ' + json.dumps({
        k: summary[k] for k in ('complete', 'empty', 'found', 'open', 'errors')}), flush=True)
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ['make-items']:
        ap = argparse.ArgumentParser(prog='check_item.py make-items')
        ap.add_argument('file', help='a survivor file of this repository (a relative path starts at the repository)')
        ap.add_argument('--per-item', type=int, default=DEFAULT_PER_ITEM)
        ap.add_argument('--t-min', type=int, default=1)
        ap.add_argument('--t-max', type=int, default=99)
        ap.add_argument('--per-cell', type=int, default=0)
        a = ap.parse_args(argv[1:])
        if not inside_repo(os.path.join(REPO, a.file)):
            raise SystemExit(f'ERROR: {a.file} is not a file of the repository')
        tier, part = check_run.survivor_choice_from(os.environ)
        settings_from(os.environ)           # a bad setting refuses the job here, once, not in every item of it
        for item_id, payload in make_items(os.path.join(REPO, a.file), a.per_item, a.t_min, a.t_max,
                                           a.per_cell, rel=a.file, tier=tier, part=part):
            print(json.dumps({'id': item_id, 'payload': payload}))
        return 0
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('item_file')
    ap.add_argument('item_out')
    ap.add_argument('workers', type=int, nargs='?', default=os.cpu_count() or 1)
    a = ap.parse_args(argv)
    return run_item(a.item_file, a.item_out, a.workers)


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    os._exit(rc)        # do not wait for killed children
