#!/usr/bin/env python3
"""Is a finished (or running) test run accurate? Three questions:

1. Coverage: did the run do exactly the cells it set out to do? Every cell in
   the workers' run.json has a result, none is outside it, and nodes that share
   the run agree on the list.
2. Answers: do its results match a reference (the committed ledger, or another
   test run's results.jsonl)? No survivor may be EMPTY in one and FOUND in the
   other, and one that is not proven EMPTY may not be missing from either. A
   survivor listed on one side only and EMPTY there is a note, not a failure:
   newer enumerators cut dead candidates earlier than the ledger's did. Use
   --strict to fail on those too, to compare two runs of the same enumerator.
   Q_count is not compared, for the same reason. The ledger's rows are never
   rewritten, so a survivor it left undecided counts as the later recheck in
   certificates/recert_results.jsonl settled it.
3. Display: does each status feed's test row say the same as the results?

Usage (one --run-dir per node that took part):
  python3 analysis/check_test_run.py --run-dir $DATA/speculative/<run id> \\
      [--run-dir ...] [--feed status.json ...] [--ledger reference.jsonl] [--strict]

A run of every cell (--caps-mode none, the long self-test) also covers cells the
search excludes. The ledger has no row for most of them. The exclusions say they
hold no Pisot polynomial, so a FOUND there is a problem and an undecided one a note.

Exit status 0 = all agree, 1 = a difference was found. Read-only.
"""
import argparse
import gzip
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, 'muse-resume', 'pipeline'))
import watch_status as ws  # noqa: E402  (the search's limits)
LEDGER = os.path.join(REPO, 'muse-resume', 'pipeline', 'q_search_results.jsonl')
RECHECKS = os.path.join(REPO, 'certificates', 'recert_results.jsonl')


def name(key):
    return '%s%d d%d L%d' % key


def read_rows(path, only=None):
    """{cell: [row, ...]} from a results file; a torn last line is skipped."""
    out = {}
    if not os.path.exists(path):
        return out
    with open(path) as f:
        for line in f:
            try:
                r = json.loads(line)
                key = (r['case'], int(r['t']), int(r['delta']), int(r['L']))
            except (ValueError, KeyError, TypeError):
                continue
            if only is None or key in only:
                out.setdefault(key, []).append(r)
    return out


def _read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def survivors(row):
    """{Q coefficients: lll_status}"""
    return {tuple(int(c) for c in s['Q']): s.get('lll_status')
            for s in row.get('survivors') or []}


def with_rechecks(key, row, resolved):
    """The row, with each survivor it left undecided settled by a recheck, if any."""
    return dict(row, survivors=[
        s if s.get('lll_status') in ('EMPTY', 'FOUND')
        else dict(s, lll_status=resolved.get(ws._surv_key(key, s['Q']), s.get('lll_status')))
        for s in row.get('survivors') or []])


def excluded(key):
    """Is this a cell the search leaves out?"""
    case, t, delta, L = key
    return L > ws._l_cap(case, t, delta, ws._degree_d(case, t, delta))


# The A1B0 cube-pair cut's fault counters (q_search.CUBE_PAIR_CUT_FAULTS, kept here so that this
# script needs no q_search import). A row with any of them above zero has correct answers, but the
# cut switched itself off somewhere, so its node counts are not comparable: never a clean run.
CUBE_PAIR_CUT_FAULTS = ('cpc_cert_fail', 'cpc_ovf', 'cpc_ovf_nodes',   # cpc_ovf_nodes alone is a fault too
                        'cpc_fp_unsupported')   # the build's floating-point setup is not supported


def cube_pair_cut_faults(row):
    """{name: count} of the cube-pair cut faults a result row records ({} when none)."""
    rc = (row or {}).get('research_counters')
    if not isinstance(rc, dict):
        return {}
    return {k: rc[k] for k in CUBE_PAIR_CUT_FAULTS if isinstance(rc.get(k), int) and rc[k] > 0}


def fault_problem(row, who='this result'):
    """The problem text for a row with cube-pair cut faults, or None. It is about the run, not the
    answers: the cut switched itself off (for example on a platform where it cannot certify), so
    the answers can be right while the run is not a clean comparison."""
    f = cube_pair_cut_faults(row)
    if not f:
        return None
    return ('CUT FAULT in ' + who + ' (' + ' '.join(f'{k}={v}' for k, v in f.items())
            + '): the cube-pair cut switched itself off, so this is not a clean run; its answers are '
            'judged separately (analysis/cube-pair/ERROR_BUDGET_A.md)')


def compare_answers(row, ref, one='the test', other='the ledger'):
    """(problems, notes) between the answers of two result rows for the same cell. Cut faults are
    not answers: fault_problem reports them, for every row on its own."""
    a, b = survivors(row), survivors(ref)
    problems, notes = [], []
    for q in sorted(set(a) & set(b)):
        if {a[q], b[q]} == {'EMPTY', 'FOUND'}:
            problems.append(f'survivor {q}: {a[q]} in {one}, {b[q]} in {other}')
    for only, there, where, absent in ((set(a) - set(b), a, one, other),
                                       (set(b) - set(a), b, other, one)):
        live = [q for q in sorted(only) if there[q] != 'EMPTY']
        problems += [f'survivor {q}: {there[q] or "undecided"} in {where}, missing from {absent}'
                     for q in live]
        if len(only) > len(live):
            notes.append(f'{len(only) - len(live)} EMPTY survivors in {where} '
                         f'are not listed by {absent}')
    return problems, notes


def check(run_dirs, feeds=(), ledger=LEDGER, partial=False, strict=False, rechecks=RECHECKS):
    """(problems, summary). partial: the run may still be going, so missing
    cells are not a problem. The problems include every cube-pair cut fault; summary['faults']
    lists those again on their own, and summary['not_compared'] names the finished cells the
    ledger has no row for."""
    problems, notes, runs = [], [], []

    def compare(key, row, ref, *names):
        bad, minor = compare_answers(row, ref, *names)
        (problems if strict else notes).extend(f'{name(key)}: {m}' for m in minor)
        problems.extend(f'{name(key)}: {p}' for p in bad)

    for d in run_dirs:
        try:
            with open(os.path.join(d, 'run.json')) as f:
                runs.append(json.load(f))
        except (OSError, ValueError) as exc:
            problems.append(f'{d}: no readable run.json ({exc})')
    if not runs:
        return problems, {}
    cells = {tuple(c) for c in runs[0]['cells']}
    for d, r in zip(run_dirs[1:], runs[1:]):
        if r['run_id'] != runs[0]['run_id']:
            problems.append(f'{d}: a different run, {r["run_id"]}')
        if {tuple(c) for c in r['cells']} != cells:
            problems.append(f'{d}: this node covers different cells')

    results = {}
    for d in run_dirs:
        for key, rows in read_rows(os.path.join(d, 'results.jsonl')).items():
            results.setdefault(key, []).extend(rows)
    missing, extra = sorted(cells - set(results)), sorted(set(results) - cells)
    if missing and not partial:
        problems.append(f'{len(missing)} cells have no result: '
                        + ', '.join(name(k) for k in missing[:8]))
    if extra:
        problems.append(f'{len(extra)} results outside the run: '
                        + ', '.join(name(k) for k in extra[:8]))
    faults = []
    for key in sorted(results):   # every result on its own, with or without a reference
        for i, row in enumerate(results[key]):
            p = fault_problem(row, 'result ' + str(i + 1) if len(results[key]) > 1 else 'the result')
            if p:
                faults.append(f'{name(key)}: {p}')
    problems.extend(faults)
    repeated = sorted(k for k, rows in results.items() if len(rows) > 1)
    for key in repeated:   # done twice is allowed, two answers are not
        for row in results[key][1:]:
            compare(key, results[key][0], row, 'one result', 'another result')

    for d in run_dirs:        # a recheck run's answer is its own verdict, not the ledger
        run = _read_json(os.path.join(d, 'run.json')) or {}
        if run.get('work') == 'recheck':
            res = _read_json(os.path.join(d, 'recheck_result.json'))
            if res is None:
                if not partial:
                    problems.append(f'{d}: no recheck_result.json: the recheck has not ended')
            elif not res.get('passed'):
                problems.append(f'{d}: the recheck did not pass ({res.get("result")}); report.md says where')
    compared = 0
    # A recheck run has no survivors to compare: its answer is recheck_result.json (test_run_report).
    rechecked = any(r.get('work') == 'recheck' for r in runs)
    ref = read_rows(ledger, only=set(results)) if ledger and not rechecked else {}
    if ref is not None and ledger and not rechecked:
        # A cell kept as its own file under ledger/ beside the results file is also in the ledger.
        import committed_ledger
        la = committed_ledger.archive()
        for r in la.iter_rows('', committed_ledger.archive_dir_of(ledger), only=set(results) - set(ref)):
            ref.setdefault((r['case'], int(r['t']), int(r['delta']), int(r['L'])), []).append(r)
    resolved = ws.recert_resolved([rechecks]) if rechecks else {}
    for key in sorted(ref):
        compared += 1
        compare(key, results[key][0], with_rechecks(key, ref[key][-1], resolved))
    # Finished cells whose answers were not compared, because the ledger has no row for them.
    not_compared = [] if rechecked else [name(k) for k in sorted(set(results) - set(ref))]

    beyond = sorted(k for k in results if excluded(k))
    for key in beyond:
        for q, status in sorted(survivors(results[key][0]).items()):
            if status == 'FOUND':
                problems.append(f'{name(key)}: survivor {q} is FOUND in an excluded cell')
            elif status != 'EMPTY':
                notes.append(f'{name(key)}: survivor {q} is undecided in an excluded cell')

    for label, feed in feeds:
        run = feed.get('test_run') or {}
        if run.get('id') != runs[0]['run_id']:
            problems.append(f'{label}: shows run {run.get("id")!r}')
            continue
        shown = {}
        for row in run.get('rows') or []:
            for q, chars in row['cells'].items():
                for i, c in enumerate(chars):
                    if c != 'x':
                        shown[(q[0], row['t'], int(q[1]), i + 2)] = c
        grid = {k for k in cells if 8 <= k[1] <= 17 and 2 <= k[3] <= 15}
        if set(shown) != grid:
            problems.append(f'{label}: shows {len(shown)} cells as part of the run, '
                            f'the run has {len(grid)}')
        green = {k for k, c in shown.items() if c in 'df'}   # f: done, a certificate group failed
        if green - set(results):
            problems.append(f'{label}: shows cells as done that have no result: '
                            + ', '.join(name(k) for k in sorted(green - set(results))[:8]))
        if not missing and green != grid & set(results):
            problems.append(f'{label}: {len(grid & set(results)) - len(green)} finished '
                            'cells are not shown as done')
        if feed.get('run_mode') in ('proof', 'production', None):
            problems.append(f'{label}: a test run is labelled as proof work')
    return problems, {
        'run_id': runs[0]['run_id'], 'nodes': len(runs), 'cells': len(cells),
        'finished': len(set(results) & cells), 'done_twice': len(repeated),
        'per_node': [len(read_rows(os.path.join(d, 'results.jsonl'))) for d in run_dirs],
        'compared_with_ledger': compared, 'not_compared': not_compared, 'faults': faults,
        'excluded_cells': len(beyond),
        'survivors': sum(len(rows[0].get('survivors') or []) for rows in results.values()),
        'feeds': len(feeds), 'notes': notes}


def read_feed(path):
    with open(path, 'rb') as f:
        data = f.read()
    return json.loads(gzip.decompress(data) if data[:2] == b'\x1f\x8b' else data)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--run-dir', action='append', required=True,
                    help='$DATA/speculative/<run id>, once per node')
    ap.add_argument('--feed', action='append', default=[], help='status feed JSON')
    ap.add_argument('--ledger', default=LEDGER, help='results to compare with (default: the committed ledger)')
    ap.add_argument('--strict', action='store_true',
                    help='also fail on EMPTY survivors listed on one side only')
    ap.add_argument('--partial', action='store_true', help='the run is still going')
    a = ap.parse_args(argv)
    problems, summary = check(a.run_dir, [(p, read_feed(p)) for p in a.feed],
                              a.ledger, a.partial, a.strict)
    notes = summary.pop('notes', [])
    print(json.dumps(summary, indent=2))
    for n in notes:
        print('note:', n)
    for p in problems:
        print('DIFFERENCE:', p)
    print('FAIL' if problems else 'PASS')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
