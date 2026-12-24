#!/usr/bin/env python3
"""Report on a readiness run: one test run shared by several nodes, with the
stops, preemptions and crashes a real run meets (cluster/ops/readiness.py, a test job).

It answers, from the nodes' own files:
  1. Answers: every cell done, answers as in the committed ledger, no cell with
     two different answers (analysis/check_test_run.py).
  2. Verdicts: does every survivor have a final answer, or is it left for a recheck?
  3. Nodes: how each node spent its time (claims, takeovers, idle cores).
  4. Disturbances: for each stop, preemption and crash in plan.json, what it
     cost and how long until the work went on.
  5. Duplicate work: cells finished by more than one node.
  6. Steps: a step of the plan that failed (plan.json failed_steps) fails the report.

Usage:
  python3 analysis/readiness_report.py --runs-dir ~/pisot-test-runs/<run id> \\
      [--ledger FILE] [--lease-ttl 1800] [--out report.md]
The runs dir holds plan.json and one folder per node (<node>/<run id>/, as
readiness.py copies it). Exit status 0 = every check passed, 1 = one failed. Read-only
apart from --out.
"""
import argparse
import datetime
import glob
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, 'analysis'))
import check_test_run as ctr  # noqa: E402

LEASE_TTL = 1800      # worker.py --lease-ttl default: a crashed node's cells wait this long
DECIDED = ('EMPTY', 'FOUND')


def ts(s):
    return datetime.datetime.fromisoformat(s.replace('Z', '+00:00')).timestamp()


def node_dirs(runs_dir):
    """{node: run folder}: each <node>/<run id>/ with a run.json."""
    out = {}
    for p in sorted(glob.glob(os.path.join(runs_dir, '*', '*', 'run.json'))):
        d = os.path.dirname(p)
        out[os.path.basename(os.path.dirname(d))] = d
    return out


def read_events(d):
    evs = []
    try:
        with open(os.path.join(d, 'shadow_ledger.jsonl')) as f:
            for line in f:
                try:
                    e = json.loads(line)
                    e['_t'] = ts(e['ts_wall'])
                    evs.append(e)
                except (ValueError, KeyError):
                    continue
    except OSError:
        pass
    return sorted(evs, key=lambda e: e['_t'])


def cell(e):
    return (e.get('case'), e.get('t'), e.get('delta'), e.get('L'))


def segments(evs):
    """[(start, end, workers, drain or None)] per run of the worker: a run_start up
    to its run_end, or up to the last event before the next start (a crash)."""
    segs, cur = [], None
    for e in evs:
        if e['event'] == 'run_start':
            if cur:
                segs.append((cur[0], cur[2], cur[1], None))
            cur = [e['_t'], int(e.get('workers') or 1), e['_t']]
        elif cur:
            cur[2] = e['_t']
            if e['event'] == 'run_end':
                segs.append((cur[0], e['_t'], cur[1], e.get('drain')))
                cur = None
    if cur:
        segs.append((cur[0], cur[2], cur[1], None))
    return segs


def node_summary(evs):
    segs = segments(evs)
    span = sum(b - a for a, b, _, _ in segs)
    capacity = sum((b - a) * w for a, b, w, _ in segs)
    busy = sum(e.get('attempt_wall_sec') or 0 for e in evs if e['event'] == 'subtask_attempt')
    kinds = {}
    for e in evs:
        if e['event'] == 'task_claim':
            k = e.get('claim_kind', 'claim')
            kinds[k] = kinds.get(k, 0) + 1
    return {
        'segments': len(segs), 'span_sec': span,
        'busy_pct': 100.0 * busy / capacity if capacity else 0.0,
        'claims': kinds, 'finished': sum(e['event'] == 'task_finish' for e in evs),
        'abandoned': sum(e['event'] == 'task_abandoned' for e in evs),
        'pushes': sum(e['event'] == 'checkpoint_push' for e in evs),
        'pulls': sum(e['event'] == 'checkpoint_pull' for e in evs),
        'drains': [d for _, _, _, d in segs if d],
    }


def held_at(evs, t):
    """Cells this node had claimed and not yet finished or given up at time t."""
    held = set()
    for e in evs:
        if e['_t'] > t:
            break
        if e['event'] == 'task_claim':
            held.add(cell(e))
        elif e['event'] in ('task_finish', 'task_abandoned'):
            held.discard(cell(e))
        elif e['event'] == 'run_end':
            held.clear()    # a clean end hands every lease back
    return held


def disturbance(ev, events, lease_ttl):
    """What one planned disturbance cost, and when the work went on."""
    node, at = ev['node'], ev['at']
    mine = events.get(node, [])
    out = {'kind': ev['kind'], 'node': node, 'at': at, 'problems': []}
    if ev['kind'] in ('stop', 'preempt'):
        end = next((e for e in mine if e['event'] == 'run_end' and e['_t'] >= at - 5), None)
        if end is None:
            out['problems'].append('no clean end recorded: the node did not drain')
        else:
            d = end.get('drain') or {}
            out.update(drain_sec=d.get('drain_sec'), lost_core_sec=d.get('lost_core_sec'),
                       paused=d.get('paused'), abandoned=d.get('abandoned'))
            if d.get('abandoned'):
                out['problems'].append(f"{d['abandoned']} pieces abandoned at the drain deadline")
        back = next((e for e in mine if e['event'] == 'run_start' and e['_t'] > at), None)
        out['back_after_sec'] = back['_t'] - at if back else None
    elif ev['kind'] == 'crash':
        held = held_at(mine, at)
        out['held'] = len(held)
        if not held:
            out['problems'].append('it held no cells when it crashed: the takeover was not tested '
                                   '(the work was too small or finished too early)')
        delays = []
        for c in sorted(held, key=str):
            taken = min((e['_t'] for n, evs in events.items() for e in evs
                         if e['event'] == 'task_claim' and cell(e) == c and e['_t'] > at
                         and (n != node or e.get('claim_kind') == 'steal')), default=None)
            delays.append(None if taken is None else taken - at)
        got = [x for x in delays if x is not None]
        out['taken_over'] = len(got)
        out['max_wait_sec'] = max(got) if got else None
        if len(got) < len(held):
            out['problems'].append(f'{len(held) - len(got)} of its {len(held)} cells were never claimed again')
        spare = min(600, 2 * lease_ttl)
        if got and max(got) > lease_ttl + spare:
            out['problems'].append(f'its cells waited {max(got) / 60:.0f} min, more than the '
                                   f'{lease_ttl / 60:.1f} min lease and {spare / 60:.0f} min to spare')
    return out


def verdicts(dirs):
    rows = {}
    for d in dirs:
        for key, rs in ctr.read_rows(os.path.join(d, 'results.jsonl')).items():
            rows.setdefault(key, rs[0])
    counts = {}
    for row in rows.values():
        for s in row.get('survivors') or []:
            st = s.get('lll_status') or 'undecided'
            counts[st] = counts.get(st, 0) + 1
    return counts


def done_twice(events):
    by = {}
    for node, evs in events.items():
        for e in evs:
            if e['event'] == 'task_finish':
                by.setdefault(cell(e), set()).add(node)
    return {c: sorted(n) for c, n in by.items() if len(n) > 1}


def _m(sec):
    return '-' if sec is None else (f'{sec:.1f} s' if sec < 120 else f'{sec / 60:.1f} min')


def report(runs_dir, ledger=ctr.LEDGER, lease_ttl=LEASE_TTL):
    """(markdown, passed)"""
    dirs = node_dirs(runs_dir)
    try:
        with open(os.path.join(runs_dir, 'plan.json')) as f:
            plan = json.load(f)
    except (OSError, ValueError):
        plan = {'events': []}
    events = {n: read_events(d) for n, d in dirs.items()}
    fails = []
    out = [f"# Readiness run {plan.get('run_id') or os.path.basename(runs_dir.rstrip('/'))}", '']
    if not dirs:
        return '\n'.join(out + ['No node folders found.']), False

    problems, summary = ctr.check(list(dirs.values()), ledger=ledger)
    out += ['## Answers', '',
            f"* Cells: {summary.get('finished', 0)} of {summary.get('cells', 0)} done, "
            f"by {len(dirs)} nodes; {summary.get('compared_with_ledger', 0)} compared with the ledger."]
    if problems:
        fails += problems
        out += [f'* **{len(problems)} problem(s):**'] + [f'  * {p}' for p in problems[:20]]
    else:
        out.append('* Every cell is done and the answers match the committed ledger.')

    v = verdicts(dirs.values())
    undecided = sum(n for k, n in v.items() if k not in DECIDED)
    out += ['', '## Verdicts', '',
            '* ' + ', '.join(f'{k}: {n:,}' for k, n in sorted(v.items())) if v else '* No survivors.']
    if v.get('ERROR'):
        fails.append(f"{v['ERROR']} survivors ended in ERROR")
    if v.get('FOUND'):
        out.append(f"* **{v['FOUND']} FOUND:** a Pisot polynomial in these cells; check it at once.")
    if undecided:
        out.append(f'* {undecided:,} without a final answer go to the recheck (recertify.py), as in proof runs.')

    # The role says whether a node's timings are undisturbed (steady) or not.
    roles = plan.get('roles') or {}
    out += ['', '## Nodes', '',
            '| Node | Role | Runs | Busy | Claims | Taken over | Finished | Given up | Pushes / pulls |',
            '|---|---|---|---|---|---|---|---|---|']
    for n, evs in events.items():
        s = node_summary(evs)
        out.append(f"| {n} | {roles.get(n, '-')} | {s['segments']} | {s['busy_pct']:.0f}% | {s['claims'].get('claim', 0)} | "
                   f"{s['claims'].get('steal', 0)} | {s['finished']} | {s['abandoned']} | "
                   f"{s['pushes']} / {s['pulls']} |")

    out += ['', '## Disturbances', '']
    if not plan.get('events'):
        out.append('* None in plan.json.')
    for ev in plan.get('events', []):
        r = disturbance(ev, events, lease_ttl)
        when = datetime.datetime.fromtimestamp(ev['at'], datetime.timezone.utc).strftime('%H:%M:%S')
        if ev['kind'] == 'crash':
            line = (f"* **Crash**, {ev['node']} at {when} UTC: it held {r['held']} cells; "
                    f"{r['taken_over']} claimed again, the last after {_m(r['max_wait_sec'])}.")
        else:
            label = 'Clean stop' if ev['kind'] == 'stop' else 'Preemption'
            line = (f"* **{label}**, {ev['node']} at {when} UTC: drain {_m(r.get('drain_sec'))}, "
                    f"{r.get('paused')} pieces saved, {r.get('lost_core_sec')} core-s lost; "
                    f"working again after {_m(r.get('back_after_sec'))}.")
        out.append(line)
        for p in r['problems']:
            out.append(f'  * **Problem:** {p}')
            fails.append(f"{ev['kind']} on {ev['node']}: {p}")

    steps = plan.get('failed_steps') or []
    if steps:
        out += ['', '## Failed steps', '']
        for f in steps:
            out.append(f"* {f.get('step')} {f.get('node')}: {f.get('why')}")
            fails.append(f"step {f.get('step')} on {f.get('node')} failed: {f.get('why')}")

    twice = done_twice(events)
    out += ['', '## Duplicate work', '',
            f'* {len(twice)} cells finished by more than one node.' if twice
            else '* No cell was finished by more than one node.']
    out += [f'  * {ctr.name(c)}: {", ".join(n)}' for c, n in sorted(twice.items())[:10]]

    out += ['', '## Result', '']
    out += (['**FAILED:**'] + [f'* {f}' for f in fails]) if fails else \
        ['**PASSED:** every cell done with the right answers, and every disturbance recovered.']
    return '\n'.join(out) + '\n', not fails


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--runs-dir', required=True)
    ap.add_argument('--ledger', default=ctr.LEDGER)
    ap.add_argument('--lease-ttl', type=float, default=LEASE_TTL)
    ap.add_argument('--out')
    a = ap.parse_args(argv)
    text, ok = report(a.runs_dir, a.ledger, a.lease_ttl)
    if a.out:
        with open(a.out, 'w') as f:
            f.write(text)
    print(text)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
