#!/usr/bin/env python3
"""Why a cell took as long as it did, from shadow ledgers. Measurement only.

  python3 analysis/piece_chain.py phases <run folder> [CASE,T,DELTA,L]
  python3 analysis/piece_chain.py replay <node folder> CASE,T,DELTA,L [cores]

A run folder holds `<node>/shadow_ledger.jsonl` for each node (the layout
`job.py wait` copies to `~/pisot-test-runs/<job>/`). A cell is written
`B,12,1,4` for B12.1.4.

`phases` prints, for the pieces of the run: wall time, core-seconds by phase
(search, survivor check, waiting for the dispatch thread, commit), mean busy
processes per 30 s, the pieces that ended the run, the slowest checks, and how
long stopped pieces held their leftover range after their search had ended.

`replay` takes a plain worker's pieces as measured and re-runs the scheduling:
the longest chain of dependent pieces, and what the cell would take if
children were published when the search stops, and if one piece's survivor
check were cut into jobs for any core. It is a model: the pieces and their
seconds do not change, only when work becomes available. It needs the
`split_at_cursor` events of the plain worker, so it does not read piece-queue
ledgers. What the numbers mean and their limits: docs/QUEUE_REVIEW_FABLE.md.
"""
import collections
import datetime
import glob
import gzip
import heapq
import json
import os
import sys

BUCKET_SEC = 30.0


def ts(text):
    return datetime.datetime.strptime(text, '%Y-%m-%dT%H:%M:%S.%fZ').replace(
        tzinfo=datetime.timezone.utc).timestamp()


def read_events(path):
    """Events of one ledger file, torn or unreadable lines skipped."""
    out = []
    with (gzip.open if path.endswith('.gz') else open)(path, 'rt', encoding='utf-8') as f:
        for line in f:
            try:
                ev = json.loads(line)
                ev['T'] = ts(ev['ts_wall'])
            except (ValueError, KeyError, TypeError):
                continue
            out.append(ev)
    return out


def ledger_paths(run_dir):
    paths = sorted(glob.glob(os.path.join(run_dir, '*', 'shadow_ledger.jsonl*')))
    return [p for p in paths if not p.endswith(('.actions.json', '.egress.json'))]


def cell_of(ev):
    return (ev.get('case'), str(ev.get('t')), str(ev.get('delta')), str(ev.get('L')))


def pieces_of(run_dir, cell=None):
    """(starts, ends, pieces) for the run. A piece is one `subtask_attempt`."""
    starts, ends, pieces = {}, {}, []
    for path in ledger_paths(run_dir):
        node = os.path.basename(os.path.dirname(path))
        for ev in read_events(path):
            kind = ev.get('event')
            if kind == 'run_start':
                starts[node] = ev
            elif kind == 'run_end':
                ends[node] = ev
            elif kind == 'subtask_attempt' and (cell is None or cell_of(ev) == cell):
                ph = ev.get('phases') or {}
                wall = ev.get('attempt_wall_sec') or 0.0
                begin = ev['T'] - wall
                enum_s = ph.get('enum_sec', 0.0)
                filt_s = ph.get('filter_sec', 0.0)
                pieces.append({
                    'node': node, 'start': begin, 'emit': ev['T'],
                    'enum': enum_s, 'filt': filt_s, 'walk_lll': ph.get('lll_sec', 0.0),
                    'prefilter': ph.get('prefilter_sec', 0.0), 'amgm': ph.get('amgm_sec', 0.0),
                    'e_end': begin + enum_s,
                    'f_end': begin + enum_s + ph.get('qparts_sec', 0.0) + filt_s,
                    'wait': ev.get('collect_wait_sec') or 0.0, 'commit': ev.get('commit_sec') or 0.0,
                    'status': ev.get('outcome') or ev.get('status'),
                    'q': ev.get('Q_count', 0), 'surv': ev.get('survivors') or 0,
                    'nodes': ev.get('nodes') or 0, 'prefix': ev.get('prefix'),
                })
    return starts, ends, pieces


def timeline(pieces, t0, t1):
    """Mean busy processes per bucket: (searching, checking, waiting)."""
    n = int((t1 - t0) // BUCKET_SEC) + 1
    rows = {k: [0.0] * n for k in ('enum', 'filt', 'wait')}

    def add(name, a, b):
        a, b = a - t0, b - t0
        i = max(0, int(a // BUCKET_SEC))
        while b > a and i < n and i * BUCKET_SEC < b:
            lo, hi = max(a, i * BUCKET_SEC), min(b, (i + 1) * BUCKET_SEC)
            if hi > lo:
                rows[name][i] += (hi - lo) / BUCKET_SEC
            i += 1
    for p in pieces:
        add('enum', p['start'], p['e_end'])
        add('filt', p['e_end'], p['f_end'])
        add('wait', p['f_end'], p['emit'])
    return rows


def phases(run_dir, cell=None, out=print):
    starts, ends, pieces = pieces_of(run_dir, cell)
    if not starts or not pieces:
        out(f'no pieces found in {run_dir}')
        return 1
    t0 = min(s['T'] for s in starts.values())
    t1 = max(e['T'] for e in ends.values()) if ends else max(p['emit'] for p in pieces)
    out(f'== {os.path.basename(os.path.normpath(run_dir))}  wall {t1 - t0:.1f}s')
    cores = 0
    for node, s in starts.items():
        cores += s.get('workers') or 0
        end = f'+{ends[node]["T"] - t0:.1f}s' if node in ends else 'no run_end'
        out(f'   {node}: start +{s["T"] - t0:.1f}s end {end}  {s.get("workers")} workers  '
            f'timer {s.get("sub_timeout")}s  window {s.get("window")}  code {str(s.get("git_sha"))[:7]}')
    total = lambda key: sum(p[key] for p in pieces)
    out(f'pieces {len(pieces)}  by status {dict(collections.Counter(p["status"] for p in pieces))}')
    out(f'core-s: search {total("enum"):.0f}  check {total("filt"):.0f} '
        f'(prefilter {total("prefilter"):.0f}, AM-GM {total("amgm"):.0f}, walk+LLL {total("walk_lll"):.0f})  '
        f'wait {total("wait"):.0f}  commit {total("commit"):.0f}')
    if cores:
        out(f'computing / (wall x workers) = {(total("enum") + total("filt")) / ((t1 - t0) * cores):.1%} '
            f'on {cores} workers')
    rows = timeline(pieces, t0, t1)
    out(f't(s)   search  check  wait   (mean busy processes per {BUCKET_SEC:.0f} s)')
    for i in range(len(rows['enum'])):
        out(f'{int(i * BUCKET_SEC):5d}  {rows["enum"][i]:5.1f}  {rows["filt"][i]:5.1f}  {rows["wait"][i]:5.1f}')
    out('last pieces to end:')
    for p in sorted(pieces, key=lambda p: -p['emit'])[:8]:
        out(f'  {p["node"]:12s} start +{p["start"] - t0:6.1f}  search {p["enum"]:6.1f}  check {p["filt"]:6.1f}  '
            f'end +{p["emit"] - t0:6.1f}  {p["status"]}  {p["prefix"]}')
    out('slowest checks:')
    for p in sorted(pieces, key=lambda p: -p['filt'])[:8]:
        out(f'  check {p["filt"]:6.1f} (walk+LLL {p["walk_lll"]:6.1f})  search {p["enum"]:6.1f}  '
            f'Q {p["q"]:5d}  survivors {p["surv"]:5d}  {p["status"]}  start +{p["start"] - t0:6.1f}  {p["node"]}')
    stopped = [p for p in pieces if p['status'] == 'resumed']
    if stopped:
        hold = sorted(p['emit'] - p['e_end'] for p in stopped)
        out(f'stopped pieces {len(stopped)}: seconds from the end of the search to the end of the piece '
            f'(when its children are published): median {hold[len(hold) // 2]:.1f}  '
            f'p90 {hold[int(len(hold) * 0.9)]:.1f}  max {hold[-1]:.1f}')
    return 0


def replay_input(node_dir, cell):
    """(pieces, children, roots) of one plain worker's ledger for one cell."""
    pieces, children, child_ids, order = {}, {}, set(), []
    found = [p for p in sorted(glob.glob(os.path.join(node_dir, 'shadow_ledger.jsonl*')))
             if not p.endswith(('.actions.json', '.egress.json'))]
    if not found:
        raise SystemExit(f'no shadow_ledger.jsonl in {node_dir}')
    path = found[0]
    for ev in read_events(path):
        if cell_of(ev) != cell:
            continue
        if ev.get('event') == 'split_at_cursor':
            children[ev['parent']] = ev['children']
            child_ids.update(ev['children'])
        elif ev.get('event') == 'subtask_attempt' and ev.get('spec_hash'):
            ph = ev.get('phases') or {}
            pieces[ev['spec_hash']] = {
                'enum': ph.get('enum_sec', 0.0) + ph.get('qparts_sec', 0.0),
                'filt': ph.get('filter_sec', 0.0),
                'start': ev['T'] - (ev.get('attempt_wall_sec') or 0.0), 'end': ev['T']}
            order.append(ev['spec_hash'])
    roots = [h for h in order if h not in child_ids]
    return pieces, children, roots


def chains(pieces, children, roots):
    """Longest chain of dependent pieces: as run, and with children published at search stop."""
    def walk(h):
        p = pieces[h]
        as_run = early = 0.0
        for c in children.get(h, ()):
            if c in pieces:
                a, b = walk(c)
                as_run, early = max(as_run, a), max(early, b)
        whole = p['enum'] + p['filt']
        return whole + as_run, max(whole, p['enum'] + early)
    best = [walk(h) for h in roots]
    return max(a for a, _ in best), max(b for _, b in best)


def simulate(pieces, children, roots, cores, early_children, chunk=None):
    """First-come scheduling on `cores`. With `chunk`, a piece's check is cut into jobs of about
    that many seconds that any core may take (this implies early children)."""
    ready = collections.deque(('enum', h, 0.0) for h in roots)
    running, seq, now, free = [], 0, 0.0, cores

    def publish(h):
        ready.extend(('enum', c, 0.0) for c in children.get(h, ()) if c in pieces)

    while ready or running:
        while free and ready:
            kind, h, dur = ready.popleft()
            if kind == 'enum':
                dur = pieces[h]['enum'] + (0.0 if (early_children or chunk) else pieces[h]['filt'])
            heapq.heappush(running, (now + dur, seq, kind, h))
            seq, free = seq + 1, free - 1
        now, _, kind, h = heapq.heappop(running)
        free += 1
        if kind != 'enum':
            continue
        publish(h)
        check = pieces[h]['filt']
        if chunk and check > 0:
            n = max(1, -(-int(check * 1000) // int(chunk * 1000)))
            ready.extendleft(('filt', h, check / n) for _ in range(n))
        elif early_children and check > 0:
            heapq.heappush(running, (now + check, seq, 'filt', h))
            seq, free = seq + 1, free - 1
    return now


def replay(node_dir, cell, cores=32, out=print):
    pieces, children, roots = replay_input(node_dir, cell)
    if not pieces:
        out(f'no pieces of cell {",".join(cell)} in {node_dir}')
        return 1
    first = min(p['start'] for p in pieces.values())
    last = max(p['end'] for p in pieces.values())
    search = sum(p['enum'] for p in pieces.values())
    check = sum(p['filt'] for p in pieces.values())
    out(f'pieces {len(pieces)}  roots {len(roots)}  stopped {len(children)}  '
        f'children not in the ledger {sum(1 for ks in children.values() for c in ks if c not in pieces)}')
    out(f'measured span {last - first:.1f}s; search {search:.0f} core-s, check {check:.0f} core-s; '
        f'ideal on {cores} cores {(search + check) / cores:.1f}s')
    as_run, early = chains(pieces, children, roots)
    out(f'longest chain of dependent pieces: {as_run:.1f}s as run; {early:.1f}s if children were '
        f'published when the search stops')
    out(f'replay on {cores} cores:')
    out(f'  as the worker runs now                 {simulate(pieces, children, roots, cores, False):7.1f}s')
    out(f'  children published at search stop      {simulate(pieces, children, roots, cores, True):7.1f}s')
    for chunk in (30.0, 5.0):
        out(f'  ... and the check in {chunk:g}s jobs        {simulate(pieces, children, roots, cores, True, chunk):7.1f}s')
    return 0


def parse_cell(text):
    parts = text.split(',')
    if len(parts) != 4:
        raise SystemExit(f'cell {text!r}: write CASE,T,DELTA,L, for example B,12,1,4')
    return tuple(parts)


def main(argv):
    if len(argv) < 3 or argv[1] not in ('phases', 'replay'):
        print(__doc__)
        return 2
    if argv[1] == 'phases':
        return phases(argv[2], parse_cell(argv[3]) if len(argv) > 3 else None)
    if len(argv) < 4:
        print(__doc__)
        return 2
    return replay(argv[2], parse_cell(argv[3]), int(argv[4]) if len(argv) > 4 else 32)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
