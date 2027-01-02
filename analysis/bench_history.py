#!/usr/bin/env python3
"""Benchmark history: what each version of the search costs on the same work.

  python3 analysis/bench_history.py add --run-dir $DATA/speculative/<run id> [--machine c4-highcpu-32]
  python3 analysis/bench_history.py add --run-dir <node 1 folder> --run-dir <node 2 folder> ...
  python3 analysis/bench_history.py show [--base RUN --other RUN]

`add` appends one line to benchmarks/history.jsonl from a finished or stopped test
run. For a run that nodes shared, give the folder of every node: the line then adds up
their pieces and search nodes, takes the wall time from the first event to the last of
any node, and lists each machine under `machines`. `show` prints the table. With two runs it compares only the cells both
finished, so a run that was stopped early can still be compared.

Per line: date, versions, processor, cores, wall time, totals per t, and for each
cell [nodes, search seconds, pieces, candidates found, longest piece in seconds].
Cells the run did not finish are kept apart, in `unfinished`.
 Nodes do not depend on the machine, so they compare
the searchers. Seconds do. `search_sec` is time in the searcher and its
filters, summed over all cores. `filter_sec` is the filters' and verifier's part of it.
`lost_sec` is time in searcher calls that hit the timer and were thrown away.
Hostnames are left out: the repository is public.

A checker run (check_run.py) has no search: a piece is one survivor, `search_sec` is
the verifier's time, and `stages` has the totals of each stage.
"""
import argparse
import collections
import datetime
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HISTORY = os.path.join(REPO, 'benchmarks', 'history.jsonl')


def _lines(path):
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            try:
                yield json.loads(line)
            except ValueError:
                pass            # torn last line of a stopped run


def _ts(text):
    return datetime.datetime.fromisoformat(text.replace('Z', '+00:00')).timestamp()


def cell_name(c):
    return '%s%d d%d L%d' % (c['case'], c['t'], c['delta'], c['L'])


def summarize(run_dir, machine=''):
    """One history line from a test run's folder, or from the folders of all the nodes of one
    shared run (a list)."""
    dirs = [run_dir] if isinstance(run_dir, (str, os.PathLike)) else list(run_dir)
    runs = []
    for d in dirs:
        with open(os.path.join(d, 'run.json')) as f:
            runs.append(json.load(f))
    run = runs[0]
    done = {}
    for d in dirs:
        done.update({cell_name(r): r for r in _lines(os.path.join(d, 'results.jsonl'))})
    work = collections.defaultdict(lambda: [0, 0.0, 0, 0, 0.0])
    per_t = collections.defaultdict(lambda: collections.Counter())
    start, first, last, first_start = {}, None, None, None
    cell_finish_sec = {}
    events = [(_ts(e['ts_wall']), i, e) for i, d in enumerate(dirs)
              for e in _lines(os.path.join(d, 'shadow_ledger.jsonl'))]
    events.sort(key=lambda x: x[0])         # one node's own order is kept (the sort is stable)
    node = [{'cpu': None, 'vcpus': None, 'workers': r.get('workers'), 'pieces': 0, 'nodes': 0}
            for r in runs]
    for when, i, e in events:
        first, last = when if first is None else first, when
        if e['event'] == 'run_start':
            start = start or e
            if first_start is None:
                first_start = when
            node[i]['cpu'], node[i]['vcpus'] = e.get('cpu_model'), e.get('vcpus')
        elif e['event'] == 'subtask_attempt':
            # a piece-queue attempt reports its time as attempt_wall_sec
            sec = e.get('elapsed') or e.get('attempt_wall_sec') or 0
            w, t = work[cell_name(e)], per_t[e['t']]
            node[i]['pieces'] += 1
            node[i]['nodes'] += e.get('nodes') or 0
            w[0] += e.get('nodes') or 0
            w[1] += sec
            w[2] += 1
            w[3] += e.get('Q_count') or 0
            w[4] = max(w[4], sec)
            t['nodes'] += e.get('nodes') or 0
            t['search_sec'] += sec
            t['pieces'] += 1
            t['candidates'] += e.get('Q_count') or 0
            t['filter_sec'] += (e.get('phases') or {}).get('filter_sec') or 0
            if e.get('outcome') == 'timeout':
                t['timeouts'] += 1
                t['lost_sec'] += sec
        elif e['event'] == 'check_chunk_done':
            sec = e.get('filter_sec') or 0
            w, t = work[cell_name(e)], per_t[e['t']]
            w[1] += sec
            t['search_sec'] += sec
            t['filter_sec'] += sec
        elif e['event'] in ('survivor_check', 'cert_group'):
            sec, w, t = e.get('elapsed') or 0, work[cell_name(e)], per_t[e['t']]
            w[1] += sec
            w[2] += 1
            w[4] = max(w[4], sec)
            t['search_sec'] += sec
            t['pieces'] += 1
        elif e['event'] == 'task_finish':
            per_t[e['t']]['last_finish_sec'] = round(when - first, 1)
            if len(dirs) == 1 and first_start is not None:
                cell_finish_sec.setdefault(cell_name(e), round(when - first_start, 1))

    def tidy(w):
        return [w[0], round(w[1], 3), w[2], w[3], round(w[4], 3)]
    cells = {k: tidy(work[k]) for k in sorted(done)}
    total = sum(per_t.values(), collections.Counter())
    for t, c in per_t.items():
        c['cells'] = sum(1 for k in run['cells'] if k[1] == t)
        c['cells_done'] = sum(1 for r in done.values() if r['t'] == t)
    extra = {}
    if cell_finish_sec:
        extra['cell_finish_sec'] = {k: cell_finish_sec[k] for k in cells if k in cell_finish_sec}
    if run.get('work'):
        with open(os.path.join(dirs[0], 'stages.json')) as f:
            extra = {'work': run['work'], 'stages': json.load(f)}
    cpu, vcpus, workers = start.get('cpu_model'), start.get('vcpus'), run.get('workers')
    # Count each completed cell once, even if multiple nodes copied its result.
    names = ('proposed', 'confirmed', 'refused')
    counted = [r['stats'] for r in done.values()
               if all('bouncer_' + k in (r.get('stats') or {}) for k in names)]
    if counted:
        extra['bouncer'] = {'cells': len(counted),
                            **{k: sum(s['bouncer_' + k] for s in counted) for k in names}}
    if len(dirs) > 1:
        extra['machines'] = node
        cpu = ' + '.join(sorted({n['cpu'] for n in node if n['cpu']})) or None
        vcpus = sum(n['vcpus'] or 0 for n in node)
        workers = sum(n['workers'] or 0 for n in node)
    return {
        'run': run['run_id'], **extra,
        'date': datetime.datetime.fromtimestamp(first or run['started_ts'], datetime.timezone.utc)
                .strftime('%Y-%m-%d'),
        'code': (run.get('git_sha') or '')[:7] or None,
        'searcher': run.get('searcher'), 'verifier': run.get('verifier'),
        'machine': machine or None, 'cpu': cpu, 'vcpus': vcpus,
        'workers': workers, 'timer_sec': run.get('sub_timeout'),
        't': [run['t_min'], run['t_max']], 'caps': run.get('caps_mode'),
        'cells': len(run['cells']), 'cells_done': len(cells),
        'complete': len(cells) >= len(run['cells']),
        'wall_sec': round((last or 0) - (first or 0), 1),
        **{k: round(total[k], 1) for k in ('pieces', 'nodes', 'candidates', 'search_sec',
                                           'filter_sec', 'timeouts', 'lost_sec')},
        'survivors': sum(len(r.get('survivors') or []) for r in done.values()),
        'per_t': {str(t): {k: round(v, 1) for k, v in sorted(c.items())}
                  for t, c in sorted(per_t.items())},
        'per_cell': cells,
        'unfinished': {k: tidy(w) for k, w in sorted(work.items()) if k not in done},
    }


def compare(base, other):
    """Totals over the cells both runs finished: (cells, nodes, seconds) pairs."""
    both = sorted(set(base['per_cell']) & set(other['per_cell']))
    total = [[sum(r['per_cell'][k][i] for k in both) for r in (base, other)] for i in (0, 1)]
    return len(both), total[0], total[1]


def _ratio(a, b):
    return f'{a / b:,.1f}x' if b else 'n/a'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('add')
    p.add_argument('--run-dir', required=True, action='append',
                   help='a run folder; repeat it for every node of a shared run')
    p.add_argument('--machine', default='', help='machine type, never a hostname')
    p.add_argument('--history', default=HISTORY)
    p = sub.add_parser('show')
    p.add_argument('--base')
    p.add_argument('--other')
    p.add_argument('--history', default=HISTORY)
    a = ap.parse_args(argv)
    rows = {r['run']: r for r in _lines(a.history)}
    if a.cmd == 'add':
        row = summarize(a.run_dir if len(a.run_dir) > 1 else a.run_dir[0], a.machine)
        if row['run'] in rows:
            print(f"{row['run']} is already in the history")
            return 1
        os.makedirs(os.path.dirname(os.path.abspath(a.history)), exist_ok=True)
        with open(a.history, 'a') as f:
            f.write(json.dumps(row) + '\n')
        print(f"added {row['run']}: {row['cells_done']}/{row['cells']} cells, "
              f"{row['nodes']:,} nodes, {row['search_sec']:,} s searching")
        return 0
    if a.base and a.other:
        for name in (a.base, a.other):
            if name not in rows:
                print(f'no run {name} in the history')
                return 1
        n, nodes, secs = compare(rows[a.base], rows[a.other])
        print(f'{n} cells finished by both')
        print(f'nodes   {nodes[0]:,} -> {nodes[1]:,}   {_ratio(*nodes)} fewer')
        print(f'seconds {secs[0]:,.1f} -> {secs[1]:,.1f}   {_ratio(*secs)} less')
        return 0
    print(f"{'run':42} {'date':10} {'searcher':18} {'t':6} {'cells':>9} {'wall s':>8} "
          f"{'search s':>10} {'nodes':>16}")
    for r in rows.values():
        print(f"{r['run'][:42]:42} {r['date']:10} {r['searcher'] or r['code'] or '':18} "
              f"{r['t'][0]}-{r['t'][1]:<4} {r['cells_done']:>4}/{r['cells']:<4} {r['wall_sec']:>8,} "
              f"{r['search_sec']:>10,} {r['nodes']:>16,}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
