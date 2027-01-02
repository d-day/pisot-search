#!/usr/bin/env python3
"""A one-page report of a test run, in Markdown.

  python3 analysis/test_run_report.py --run-dir $DATA/speculative/<run id> [--cost-now $DATA/cost_state.json]

cluster/node/run.sh writes it to <run folder>/report.md when a test run ends, and
cluster/ops/test.sh prints it. It says what ran, whether the answers are right,
how fast it went and what it cost. It compares with the latest run of the same
work in benchmarks/history.jsonl.

Answers: a search run is compared with the committed ledger (check_test_run.py); a
checker run with the answers known before (check_run.py); a certificate-check run
(certcheck_run.py) passes when every certificate passed, every claim is covered and,
with PISOT_TEST_CERTCHECK_MODE=both, the fast and exact checkers never disagreed. Cost is the node's spend
from the start of the run to now, from cost_state.json; run.sh saves the starting
value as cost_start.json. Hostnames are left out: the repository is public.
"""
import argparse
import datetime
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bench_history as bh  # noqa: E402
import shadow_aggregate as sa  # noqa: E402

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


def _e1_section(run_dir):
    """Nodes per first coefficient E_1 (shadow_aggregate.by_first_coefficient), for a run of
    one cell whose ledger records the piece prefix. A run of several cells gets a pointer to
    the tool instead, so the report stays one page."""
    prof = sa.by_first_coefficient(bh._lines(os.path.join(run_dir, 'shadow_ledger.jsonl')))
    prof = {c: p for c, p in prof.items() if any(r['e1'] is not None for r in p['rows'])}
    if not prof:
        return []
    if len(prof) > 1:
        return ['', '## Nodes by first coefficient', '',
                f'* {len(prof)} cells ran. For the table of each, run '
                '`python3 analysis/shadow_aggregate.py --by-e1 --local-dir <folder with the ledger>` '
                'or read `shadow_ledger.jsonl` (`subtask_attempt.prefix`).']
    (case, t, delta, L), = prof
    p = prof[(case, t, delta, L)]
    return ['', f'## Nodes by first coefficient, cell {case}{t} d{delta} L{L}', '',
            'E_1 is the first coefficient of Q; A_1 = 2tL - E_1. Each row is the search effort of '
            'the pieces with that E_1 (a piece resumed after a stop counts only its own new nodes).', '',
            *sa.e1_table_lines(prof, (case, t, delta, L)), '',
            f"{p['nodes']:,} nodes in all."]


def _answers_search(run_dir, partial):
    import check_test_run as ctr
    problems, s = ctr.check([run_dir], partial=partial)
    faults = s.get('faults') or []
    others = [p for p in problems if p not in faults]
    lines = [f"* Cells finished: {s.get('finished', '?')} of {s.get('cells', '?')}."]
    if others:
        lines.append(f'* **{len(others)} difference(s)** from the committed ledger:')
        lines += [f'  * {p}' for p in others[:10]]
        if len(others) > 10:
            lines.append(f'  * and {len(others) - 10} more (check_test_run.py lists them all)')
    else:
        compared = s.get('compared_with_ledger', 0)
        if compared:
            lines.append(f'* Answers match the committed ledger on the {compared} compared cell(s).')
    if s.get('not_compared'):
        lines.append('* Answers not compared (no ledger row): ' + ', '.join(s['not_compared'][:10])
                     + (f' and {len(s["not_compared"]) - 10} more' if len(s['not_compared']) > 10 else '') + '.')
    if faults:
        lines.append(f'* **{len(faults)} cut fault(s): not a clean run** (the answers are judged apart):')
        lines += [f'  * {p}' for p in faults[:10]]
        if len(faults) > 10:
            lines.append(f'  * and {len(faults) - 10} more (check_test_run.py lists them all)')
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


def _recheck_ran_to_the_end(run_dir):
    """True if the recheck went through every group, passed or not. A stopped run also writes its verdict file,
    with complete false, so the file's existence is not enough."""
    res = _json(os.path.join(run_dir, 'recheck_result.json'))
    return bool(res and res.get('complete'))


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
             (f"* Windows closed: {res['windows_closed']}, open: {res['windows_open']} (decided from the checker's own output)."
              if res.get('passed') else '* Window report not valid: the recheck did not pass.'),
             f"* Checker `certify2.py` sha256 `{res['checker_sha256']}`; `recheck.py` sha256 `{res.get('recheck_sha256')}`; "
             f"inputs sha256 `{res['inputs_sha256']}`.",
             f"* Verdict of the checker: **{res['result']}**."]
    good = (bool(res.get('passed')) and res['complete'] and not res['orphan_claims'] and t['groups_failed'] == 0
            and t['certificates_failed'] == 0 and t['claims_uncovered'] == 0 and t['leaf_claims_uncovered'] == 0)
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


def _answers_certs(stages):
    s = stages or {}
    uncovered = (s.get('claims_uncovered') or 0) + (s.get('leaf_claims_uncovered') or 0)
    lines = [f"* Groups checked: {_num(s.get('done'))} of {_num(s.get('total'))} "
             f"({_num(s.get('cells_done'))} of {_num(s.get('cells'))} cells).",
             f"* Certificates: {_num(s.get('certs'))} checked, {_num(s.get('certs_failed'))} failed.",
             f"* Claims: {_num(s.get('claims'))} root claims ({_num(s.get('claims2'))} of them level 2) and "
             f"{_num(s.get('leaf_claims'))} leaf claims; {_num(uncovered)} uncovered.",
             f"* Least negative proved bound: {s.get('worst') or 'none'}.",
             f"* Checker's verdict: **{s.get('result') or 'not finished'}**."]
    if s.get('fast_path'):
        fast = s['fast_path']
        if s.get('mode') != 'both':     # the checker prints a count it only makes in both mode
            fast = re.sub(r';\s*disagreements \(CERTCHECK_MODE=both\)[^;]*', '', fast)
        lines.append(f"* {fast}")
    if s.get('certs_failed') or uncovered or s.get('failed_groups'):
        lines.append(f"* **Failed groups: {', '.join(s.get('failed_groups') or []) or '?'}. "
                     'See `certcheck.out` and the `LOOK:` lines in worker.log.**')
    if s.get('orphans'):
        lines.append(f"* **Claims whose certificate files are not in the folder:** {s['orphans']}")
    if s.get('disagree'):
        lines.append('* **The fast and exact checkers disagreed: `FASTBUG` lines in worker.log.**')
    good = (s.get('result') == 'passed' and not s.get('disagree') and not s.get('certs_failed')
            and not uncovered and s.get('done') == s.get('total'))
    return lines, good


def _baseline(row, history):
    """The latest earlier run in the history with the same work and lines."""
    same = [r for r in bh._lines(history) if r['run'] != row['run'] and r.get('t') == row['t']
            and r.get('work') == row.get('work') and r.get('caps') == row.get('caps')]
    return same[-1] if same else None


def _cell_times(row, base):
    """Show time to finish for completed cells, using the paired run when available."""
    current = row.get('cell_finish_sec') or {}
    earlier = (base or {}).get('cell_finish_sec') or {}
    cells = sorted(set(row['per_cell']) & base['per_cell'].keys()) if base else sorted(current)
    if not cells:
        return []
    lines = ['', '### Completed cell timings', '',
             'Wall time since each run first started, including pauses. The cells can run concurrently.', '']
    if base:
        lines += ['| Cell | Baseline | Candidate |', '|---|---:|---:|']
        for cell in cells[:12]:
            old = _dur(earlier[cell]) + ' wall' if cell in earlier else 'wall unavailable'
            new = _dur(current[cell]) + ' wall' if cell in current else 'wall unavailable'
            lines.append(f"| {cell} | {old}, {_num(base['per_cell'][cell][1], 1)} core-s "
                         f"| {new}, {_num(row['per_cell'][cell][1], 1)} core-s |")
    else:
        lines += ['| Cell | Wall time | Core-s |', '|---|---:|---:|']
        for cell in cells[:12]:
            lines.append(f"| {cell} | {_dur(current[cell])} | {_num(row['per_cell'][cell][1], 1)} |")
    if len(cells) > 12:
        lines += ['', f'{len(cells) - 12} more cells in the saved run data.']
    return lines


def _report_foreign(run_dir, run):
    """A watch-only run (cluster/node/foreign_watch.py): what was watched and what the kernel counted. It has
    no cells and no answers, and it proves nothing about the program; it says only what was seen."""
    st = _json(os.path.join(run_dir, 'stages.json')) or {}
    watch = _json(os.path.join(run_dir, 'watch.json')) or {}
    result = st.get('result') or 'unknown'
    started = run.get('started_ts')
    when = (datetime.datetime.fromtimestamp(started, datetime.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
            if started else '?')
    if result == 'ended':
        verdict = ('the unit ended with result `%s`, exit status %s' % (st['unit_result'], st.get('exit_status', '?'))
                   if st.get('unit_result') else 'the program ended; systemd no longer had its result, so how it ended is unknown')
    else:
        verdict = {'running': 'still running when this was written', 'stopped': 'the watch was stopped; the program was not touched',
                   'never': 'no matching unit ever started', 'waiting': 'no matching unit had started yet',
                   'between': 'no unit was running just then'}.get(result, 'unknown')
    out = [f"# Watched program {run.get('run_id') or os.path.basename(run_dir)}", '',
           f"**{result.upper()}** · watch-only · {run.get('kind') or 'watch'}"
           + (f" · started by {run['by']}" if run.get('by') else '') + f' · {when}', '',
           '## What was watched', '',
           f"* Units matching `{watch.get('pattern') or run.get('program') or '?'}`, started outside the harness.",
           '* Nothing was started, signalled or stopped; this run only read the kernel\'s counters for the unit.',
           '* The cost of the machine before the watch began is not attributed to it.', '',
           '## What was seen', '',
           f'* Outcome: {verdict}.',
           f"* Ran for {_dur(st.get('sec') or 0)}; watched for {_dur(st.get('watching_sec') or 0)}.",
           f"* CPU: peak {_num(st.get('peak_cores') or 0, 1)} cores, {_num((st.get('cpu_sec') or 0) / 3600, 1)} core-hours in all."]
    if st.get('total'):
        out.append(f"* Progress from the program's log: {_num(st.get('done') or 0)} of {_num(st['total'])}"
                   + (f", about {_dur(st['eta_sec'])} left when it was last written" if st.get('eta_sec') else '') + '.')
    out += ['', '## What this shows', '',
            'Only what the machine counted. It does not say whether the program\'s result is right, and it counts toward nothing.', '']
    return '\n'.join(out)


def report(run_dir, cost_now=None, history=bh.HISTORY, baseline_run=None):
    run = _json(os.path.join(run_dir, 'run.json')) or {}
    if run.get('work') == 'foreign':
        return _report_foreign(run_dir, run)
    row = bh.summarize(run_dir)
    recheck = run.get('work') == 'recheck'
    survivors = run.get('work') == 'survivors'
    certs = run.get('work') == 'certs'
    finished = (os.path.exists(os.path.join(run_dir, 'finished')) or row['complete']
                or (recheck and _recheck_ran_to_the_end(run_dir)))   # failed cells stay open
    ended = ''
    try:
        with open(os.path.join(run_dir, 'ended')) as f:
            ended = f.read().strip()
    except OSError:
        pass
    status = 'finished' if finished else (ended or 'not finished')
    what = ('certificate recheck' if recheck else 'checker run' if survivors else 'certificate check' if certs
            else f"search, t={row['t'][0]}..{row['t'][1]}")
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
    elif certs:
        out.append(f"* Certificates in `{run.get('certs')}`, checker mode {run.get('certcheck_mode') or 'fast'}, "
                   f"{row['cells']} cells.")
    elif survivors:
        out.append(f"* Survivors from `{run.get('survivors')}`, LLL budget {_num(run.get('max_nodes'))} nodes, "
                   f"short walk caps {run.get('walk_caps') or 'as in recertify.py'}.")
        if run.get('profile'):
            out.append("* Profiled: the walk ran under `cProfile`, so its seconds are inflated and are not a "
                       "benchmark. The result is in `profile/report.txt`.")
    else:
        out.append(f"* Cells: {row['cells']}, caps {row.get('caps') or '?'}, split timer {row.get('timer_sec') or '?'} s.")
    out += ['', '## Answers', '']
    if recheck:
        lines, good = _answers_recheck(run_dir)
    elif certs:
        lines, good = _answers_certs(_json(os.path.join(run_dir, 'stages.json')))
    else:
        lines, good = (_answers_survivors(_json(os.path.join(run_dir, 'stages.json'))) if survivors
                       else _answers_search(run_dir, partial=not finished))
    out += lines
    out += ['', '## Speed', '',
            f"* Wall time {_dur(row['wall_sec'])}; {_num(row['search_sec'], 1)} s of work on all cores.",
            ]
    if certs:
        st = _json(os.path.join(run_dir, 'stages.json')) or {}
        if row['search_sec']:
            out.append(f"* {_num((st.get('certs') or 0) / row['search_sec'])} certificates per second "
                       f"({_num((st.get('bytes_done') or 0) / 1e6)} MB of certificate files).")
    elif not (survivors or recheck):
        out.append(f"* {_num(row['nodes'])} search nodes in {_num(row['pieces'])} pieces; "
                   f"{_num(row['timeouts'])} timed out ({_num(row['lost_sec'], 1)} s lost).")
        out += ['', '| t | Cells done | Nodes | Seconds |', '|---|---|---|---|']
        for t, c in row['per_t'].items():
            out.append(f"| {t} | {_num(c.get('cells_done'))}/{_num(c.get('cells'))} | {_num(c.get('nodes'))} "
                       f"| {_num(c.get('search_sec'), 1)} |")
        if row.get('bouncer'):
            b = row['bouncer']
            out += ['', f"Bouncer counted {b['cells']} of {row['cells_done']} completed cells.  ",
                    f"{b['proposed']:,} proposals, {b['confirmed']:,} confirmed, {b['refused']:,} refused."]
        out += _e1_section(run_dir)
    base = _baseline(row, history) if baseline_run is None else None
    if baseline_run is not None:
        try:
            paired = bh.summarize(baseline_run)
            if not paired.get('work') and not row.get('work') and paired['t'] == row['t']:
                base = paired
        except (OSError, ValueError, KeyError):
            pass
        if base is None:
            out += ['', 'Paired run timings are unavailable in the local run folder.']
    if base:
        n, nodes, secs = bh.compare(base, row)
        out += ['', f"Against {base['run']} ({base['date']}, code {base.get('searcher') or base.get('code')}"
                f"{', verifier ' + base['verifier'] if base.get('verifier') else ''}), on the {n} cells both finished:"]
        if not (survivors or certs or recheck):
            out.append(f'* Nodes: {_num(nodes[0])} then, {_num(nodes[1])} now ({_change(*nodes, 'more', 'fewer')}).')
        out.append(f'* Seconds, all cores: {_num(secs[0], 1)} then, {_num(secs[1], 1)} now ({_change(*secs, 'more', 'less')}).')
        if base.get('cpu') != row.get('cpu'):
            out.append('* Different processors, so compare the seconds with care.')
    if not (survivors or certs or recheck):
        out += _cell_times(row, base)
    cost0 = _json(os.path.join(run_dir, 'cost_start.json')) or {}
    cost1 = _json(cost_now) if cost_now else None
    if cost1 and 'cum_usd' in cost1 and 'cum_usd' in cost0:
        out += ['', '## Cost', '', f"* About ${cost1['cum_usd'] - cost0['cum_usd']:.3f} of node time while it ran."]
    out += ['', '## Files', '', '`results.jsonl`, `shadow_ledger.jsonl`, `run.json`'
            + (', `survivors.jsonl`, `stages.json`' if survivors else '')
            + (', `groups.jsonl`, `certcheck.out`, `stages.json`' if certs else '')
            + (', `recheck_result.json`, `groups.jsonl`, `inputs.txt`, `stages.json`' if recheck else '')
            + ' in the run folder. Add it to the history: `python3 analysis/bench_history.py add --run-dir <folder>`.']
    return '\n'.join(out) + '\n', good


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--run-dir', required=True)
    ap.add_argument('--cost-now', help="the node's cost_state.json")
    ap.add_argument('--history', default=bh.HISTORY)
    ap.add_argument('--baseline-run', help='directory of the paired baseline run')
    a = ap.parse_args(argv)
    baseline = a.baseline_run
    paired = os.environ.get('PISOT_JOB_SAME_NODE_AS', '')
    if baseline is None and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', paired):
        baseline = os.path.join(os.path.dirname(os.path.abspath(a.run_dir)), paired)
    text, _ = report(a.run_dir, a.cost_now, a.history, baseline)
    sys.stdout.write(text)
    return 0


if __name__ == '__main__':
    sys.exit(main())
