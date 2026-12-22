#!/usr/bin/env python3
"""Benchmark history: what each version of the search costs on the same work.

  python3 analysis/bench_history.py add --run-dir $DATA/speculative/<run id> [--machine c4-highcpu-32]
  python3 analysis/bench_history.py show [--base RUN --other RUN]

`add` appends one line to benchmarks/history.jsonl from a finished or stopped test
run. `show` prints the table. With two runs it compares only the cells both
finished, so a run that was stopped early can still be compared.

Per line: date, versions, processor, cores, wall time, and for each finished cell
its search nodes and seconds. Nodes do not depend on the machine, so they compare
the searchers. Seconds do. `search_sec` is time inside the searcher, summed over all
cores. `lost_sec` is time in searcher calls that ran out of time and were thrown away.
Hostnames are left out: the repository is public.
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
    """One history line from a test run's folder."""
    with open(os.path.join(run_dir, 'run.json')) as f:
        run = json.load(f)
    done = {cell_name(r): r for r in _lines(os.path.join(run_dir, 'results.jsonl'))}
    work = collections.defaultdict(lambda: [0, 0.0])
    start, first, last, pieces, lost = {}, None, None, 0, 0.0
    for e in _lines(os.path.join(run_dir, 'shadow_ledger.jsonl')):
        when = _ts(e['ts_wall'])
        first, last = when if first is None else first, when
        if e['event'] == 'run_start':
            start = start or e
        elif e['event'] == 'subtask_attempt':
            pieces += 1
            w = work[cell_name(e)]
            w[0] += e.get('nodes') or 0
            w[1] += e.get('elapsed') or 0
            if e.get('outcome') not in ('done', 'resumed'):
                lost += e.get('elapsed') or 0
    cells = {k: [work[k][0], round(work[k][1], 3)] for k in sorted(done)}
    return {
        'run': run['run_id'],
        'date': datetime.datetime.fromtimestamp(first or run['started_ts'], datetime.timezone.utc)
                .strftime('%Y-%m-%d'),
        'code': (run.get('git_sha') or '')[:7] or None,
        'searcher': run.get('searcher'), 'verifier': run.get('verifier'),
        'machine': machine or None, 'cpu': start.get('cpu_model'), 'vcpus': start.get('vcpus'),
        'workers': run.get('workers'), 'timer_sec': run.get('sub_timeout'),
        't': [run['t_min'], run['t_max']], 'caps': run.get('caps_mode'),
        'cells': len(run['cells']), 'cells_done': len(cells),
        'complete': len(cells) >= len(run['cells']),
        'wall_sec': round((last or 0) - (first or 0), 1), 'pieces': pieces,
        'nodes': sum(w[0] for w in work.values()),
        'search_sec': round(sum(w[1] for w in work.values()), 1), 'lost_sec': round(lost, 1),
        'survivors': sum(len(r.get('survivors') or []) for r in done.values()),
        'per_cell': cells,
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
    p.add_argument('--run-dir', required=True)
    p.add_argument('--machine', default='', help='machine type, never a hostname')
    p.add_argument('--history', default=HISTORY)
    p = sub.add_parser('show')
    p.add_argument('--base')
    p.add_argument('--other')
    p.add_argument('--history', default=HISTORY)
    a = ap.parse_args(argv)
    rows = {r['run']: r for r in _lines(a.history)}
    if a.cmd == 'add':
        row = summarize(a.run_dir, a.machine)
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
