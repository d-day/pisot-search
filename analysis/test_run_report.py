#!/usr/bin/env python3
"""A one-page report of a test run, in Markdown.

  python3 analysis/test_run_report.py --run-dir $DATA/speculative/<run id> [--cost-now $DATA/cost_state.json]

cluster/node/run.sh writes it to <run folder>/report.md when a test run ends, and
cluster/ops/test.sh prints it. It says what ran, whether the answers are right,
how fast it went and what it cost. It compares with the latest run of the same
work in benchmarks/history.jsonl.

Answers: a search run is compared with the committed ledger (check_test_run.py); a
checker run with the answers known before (check_run.py). Cost is the node's spend
from the start of the run to now, from cost_state.json; run.sh saves the starting
value as cost_start.json. Hostnames are left out: the repository is public.
"""
import argparse
import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bench_history as bh  # noqa: E402

STAGES = (('walk', 'Short walk'), ('lll', 'LLL'), ('late', 'Long walk'), ('check', 'Check'))


def _json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _num(x, digits=0):
    return f'{x:,.{digits}f}' if isinstance(x, (int, float)) else '?'


def _change(then, now, more, less):
    """'2.8x fewer' or '1.5x more': how now compares with then."""
    if not then or not now:
        return 'n/a'
    return f'{then / now:,.1f}x {less}' if now <= then else f'{now / then:,.1f}x {more}'


def _dur(sec):
    sec = int(round(sec or 0))
    return f'{sec // 60} min {sec % 60} s' if sec >= 60 else f'{sec} s'


def _answers_search(run_dir, partial):
    import check_test_run as ctr
    problems, s = ctr.check([run_dir], partial=partial)
    lines = [f"* Cells finished: {s.get('finished', '?')} of {s.get('cells', '?')}."]
    if problems:
        lines.append(f'* **{len(problems)} difference(s)** from the committed ledger:')
        lines += [f'  * {p}' for p in problems[:10]]
        if len(problems) > 10:
            lines.append(f'  * and {len(problems) - 10} more (check_test_run.py lists them all)')
    else:
        lines.append('* Answers match the committed ledger.')
    return lines, not problems


def _answers_survivors(stages):
    s = stages or {}
    lines = [f"* Survivors settled: {_num(s.get('empty', 0) + s.get('found', 0))} of {_num(s.get('total'))} "
             f"({_num(s.get('empty'))} EMPTY, {_num(s.get('found'))} FOUND, {_num(s.get('open'))} undecided).",
             f"* Known answers: {_num(s.get('agree'))} agree, {_num(s.get('disagree'))} disagree."]
    if s.get('found'):
        lines.append('* **A survivor was FOUND to be a valid Pisot polynomial: look at survivors.jsonl.**')
    if s.get('disagree'):
        lines.append('* **Some answers differ from the known ones: `LOOK:` lines in worker.log.**')
    lines += ['', '| Stage | Reached | Settled | Seconds, all cores |', '|---|---|---|---|']
    for key, name in STAGES:
        st = s.get(key)
        if st:
            lines.append(f"| {name} | {_num(st.get('entered'))} | {_num(st.get('settled'))} | {_num(st.get('sec'), 1)} |")
    return lines, not (s.get('disagree') or s.get('open'))


EXPECTED = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        'analysis', 'root_coordinate_cuts', 'certs', 'recheck_expected.json')


def _answers_recheck(run_dir, expected_path=EXPECTED):
    """(lines, good) for a recheck run: the exact checker's own totals, against the counts of the earlier run
    of the same folder if one is committed. Good only if nothing failed, every claim is covered, all
    groups ran, and the counts match when there is an earlier answer to match."""
    res = _json(os.path.join(run_dir, 'recheck_result.json'))
    run = _json(os.path.join(run_dir, 'run.json')) or {}
    if not res:
        return ['* No `recheck_result.json`: the run has not ended.'], False
    t = res['totals']
    lines = [f"* Certificates checked: {_num(t['certificates'])}, failed: {_num(t['certificates_failed'])}.",
             f"* Claims checked: {_num(t['claims'])} (uncovered {_num(t['claims_uncovered'])}); "
             f"leaf claims {_num(t['leaf_claims'])} (uncovered {_num(t['leaf_claims_uncovered'])}).",
             f"* Groups: {t['groups_done']} of {t['groups_total']} done, {t['groups_failed']} failed.",
             f"* Windows closed: {res['windows_closed']}, open: {res['windows_open']} (decided from the checker's own output).",
             f"* Checker `certify2.py` sha256 `{res['checker_sha256']}`; inputs sha256 `{res['inputs_sha256']}`.",
             f"* Verdict of the checker: **{res['result']}**."]
    good = (res['complete'] and not res['orphan_claims'] and t['groups_failed'] == 0 and t['certificates_failed'] == 0
            and t['claims_uncovered'] == 0 and t['leaf_claims_uncovered'] == 0)
    exp = (_json(expected_path) or {}).get(run.get('folder') or '')
    if exp is None:
        lines.append('* No earlier exact answer is committed for this folder, so the counts are not compared; '
                     'this run is the first one. It does not say a float search output was right.')
    else:
        for key, name in (('certificates', 'certificates'), ('claims', 'claims')):
            if exp.get(key) is not None and exp[key] != t[name]:
                good = False
                lines.append(f'* **{name}: {_num(t[name])} now, {_num(exp[key])} in the earlier run.**')
        if good:
            lines.append('* The counts match the earlier run of this folder.')
    if res['bad']:
        lines.append('* First failures: ' + '; '.join(f'`{b}`' for b in res['bad'][:5]))
    return lines, good


def _baseline(row, history):
    """The latest earlier run in the history with the same work and lines."""
    same = [r for r in bh._lines(history) if r['run'] != row['run'] and r.get('t') == row['t']
            and r.get('work') == row.get('work') and r.get('caps') == row.get('caps')]
    return same[-1] if same else None


def report(run_dir, cost_now=None, history=bh.HISTORY):
    run = _json(os.path.join(run_dir, 'run.json')) or {}
    row = bh.summarize(run_dir)
    recheck = run.get('work') == 'recheck'
    survivors = run.get('work') == 'survivors' or recheck    # no search nodes: the node-count lines are left out
    finished = os.path.exists(os.path.join(run_dir, 'finished')) or row['complete']
    ended = ''
    try:
        with open(os.path.join(run_dir, 'ended')) as f:
            ended = f.read().strip()
    except OSError:
        pass
    status = 'finished' if finished else (ended or 'not finished')
    what = 'certificate recheck' if recheck else 'checker run' if survivors else f"search, t={row['t'][0]}..{row['t'][1]}"
    started = run.get('started_ts')
    when = (datetime.datetime.fromtimestamp(started, datetime.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
            if started else row['date'])
    out = [f"# Test run {row['run']}", '',
           f"**{status.upper()}** · {what} · {run.get('kind') or 'test'}"
           + (f" · started by {run['by']}" if run.get('by') else '') + f' · {when}', '',
           '## What ran', '',
           f"* Code: {row['code'] or '?'}"
           + (f"; searcher from {row['searcher']}" if row.get('searcher') else '')
           + (f"; verifier from {row['verifier']}" if row.get('verifier') else '') + '.',
           f"* Machine: {row['cpu'] or '?'}, {row['vcpus'] or '?'} cores, {row['workers'] or '?'} workers.",
           ]
    if recheck:
        out.append(f"* Certificate files from `{run.get('folder') or run.get('dir')}`, checked with the exact checker "
                   f"(`analysis/root_coordinate_cuts/recheck.py`); counts toward nothing.")
    elif survivors:
        out.append(f"* Survivors from `{run.get('survivors')}`, LLL budget {_num(run.get('max_nodes'))} nodes, "
                   f"short walk caps {run.get('walk_caps') or 'as in recertify.py'}.")
    else:
        out.append(f"* Cells: {row['cells']}, caps {row.get('caps') or '?'}, split timer {row.get('timer_sec') or '?'} s.")
    out += ['', '## Answers', '']
    lines, good = (_answers_recheck(run_dir) if recheck
                   else _answers_survivors(_json(os.path.join(run_dir, 'stages.json'))) if survivors
                   else _answers_search(run_dir, partial=not finished))
    out += lines
    out += ['', '## Speed', '',
            f"* Wall time {_dur(row['wall_sec'])}; {_num(row['search_sec'], 1)} s of work on all cores.",
            ]
    if not survivors:
        out.append(f"* {_num(row['nodes'])} search nodes in {_num(row['pieces'])} pieces; "
                   f"{_num(row['timeouts'])} timed out ({_num(row['lost_sec'], 1)} s lost).")
        out += ['', '| t | Cells done | Nodes | Seconds |', '|---|---|---|---|']
        for t, c in row['per_t'].items():
            out.append(f"| {t} | {_num(c.get('cells_done'))}/{_num(c.get('cells'))} | {_num(c.get('nodes'))} "
                       f"| {_num(c.get('search_sec'), 1)} |")
    base = _baseline(row, history)
    if base:
        n, nodes, secs = bh.compare(base, row)
        out += ['', f"Against {base['run']} ({base['date']}, code {base.get('searcher') or base.get('code')}"
                f"{', verifier ' + base['verifier'] if base.get('verifier') else ''}), on the {n} cells both finished:"]
        if not survivors:
            out.append(f'* Nodes: {_num(nodes[0])} then, {_num(nodes[1])} now ({_change(*nodes, 'more', 'fewer')}).')
        out.append(f'* Seconds, all cores: {_num(secs[0], 1)} then, {_num(secs[1], 1)} now ({_change(*secs, 'more', 'less')}).')
        if base.get('cpu') != row.get('cpu'):
            out.append('* Different processors, so compare the seconds with care.')
    cost0 = _json(os.path.join(run_dir, 'cost_start.json')) or {}
    cost1 = _json(cost_now) if cost_now else None
    if cost1 and 'cum_usd' in cost1 and 'cum_usd' in cost0:
        out += ['', '## Cost', '', f"* About ${cost1['cum_usd'] - cost0['cum_usd']:.3f} of node time while it ran."]
    out += ['', '## Files', '', '`results.jsonl`, `shadow_ledger.jsonl`, `run.json`'
            + (', `recheck_result.json`, `groups.jsonl`, `inputs.txt`, `stages.json`' if recheck
               else ', `survivors.jsonl`, `stages.json`' if survivors else '')
            + ' in the run folder. Add it to the history: `python3 analysis/bench_history.py add --run-dir <folder>`.']
    return '\n'.join(out) + '\n', good


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--run-dir', required=True)
    ap.add_argument('--cost-now', help="the node's cost_state.json")
    ap.add_argument('--history', default=bh.HISTORY)
    a = ap.parse_args(argv)
    text, _ = report(a.run_dir, a.cost_now, a.history)
    sys.stdout.write(text)
    return 0


if __name__ == '__main__':
    sys.exit(main())
