#!/usr/bin/env python3
"""Try a candidate cut on a fixed set of known cells and say what it cost and whether it lost anything.

  evaluate.py run cut-7 --searcher <commit> [--enum-q ENUM_Q_NAME=value ...] --what TEXT --learn TEXT --series TEXT
  evaluate.py report cut-7             answers against the ledger, search size, and what it cost
  evaluate.py pick                     rebuild the reference set from the ledger (prints it)

`run` adds a test job (cluster/ops/job.py) for the reference cells (analysis/reference_cells.json).
It starts no machine. `report` reads the finished cells from the job's S3 queue, so nothing is
copied from a node. The baseline is the committed ledger, so only the candidate runs.

Matching answers on finished cells shows that the cut lost nothing known. It does not show the cut
is sound: that stays with a mathematical review (docs/FABLE_REVIEW.md).
Exit status of `report` (and `wait`), the first that applies:
  1  an answer differs from the ledger
  3  a cube-pair cut fault (cpc_cert_fail, cpc_ovf, cpc_ovf_nodes or cpc_fp_unsupported above zero):
     not a clean run
  2  cells unfinished
  4  every cell finished, but some had no ledger row: their answers were not compared
  0  every cell finished, was compared with a ledger row and has the same answers, and no fault
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, 'cluster'))
sys.path.insert(0, os.path.join(REPO, 'analysis'))
sys.path.insert(0, HERE)

REFERENCE = os.path.join(REPO, 'analysis', 'reference_cells.json')
SECONDS_MAX = 2500      # ledger seconds of a single reference cell
PAIR_MAX = 15000        # ledger seconds of the first cell of a pair (see pick)
T_RANGE, L_RANGE = (11, 13), (5, 8)     # fixed, so a later row in the ledger does not change the set
# Named cell presets for targeted cuts (B1 cuts do not touch the default t=11 A0/A1/B0 reference set).
PROFILES = {
    'default': None,  # load analysis/reference_cells.json
    'b1': ('B10.1.4', 'B10.1.5', 'B10.1.6', 'B10.1.7'),
    'b1-heavy': ('B11.1.4', 'B11.1.5', 'B12.1.4'),
}


def key_of(cell):
    """('B', 13, 1, 7) from 'B13.1.7'."""
    case, rest = cell[0], cell[1:]
    t, delta, L = rest.split('.')
    return case, int(t), int(delta), int(L)


def cell_of(key):
    return '%s%d.%d.%d' % key


def task_key(key):
    return '%s_%d_d%d_L%d' % key


def ledger_rows(root=REPO):
    """{cell key: row} from the committed ledger and its archived cells."""
    import glob
    import gzip
    rows = {}
    with open(os.path.join(root, 'muse-resume', 'pipeline', 'q_search_results.jsonl')) as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                rows[(r['case'], int(r['t']), int(r['delta']), int(r['L']))] = r
    for path in glob.glob(os.path.join(root, 'muse-resume', 'pipeline', 'ledger', '*', '*.json.gz')):
        with gzip.open(path, 'rt') as f:
            r = json.loads(f.readline())
        rows[(r['case'], int(r['t']), int(r['delta']), int(r['L']))] = r
    return rows


def twin(key):
    """A case-A delta-1 cell and the case-B delta-0 cell of the same t and L share one search: B reads
    the cache A leaves, and without A in the run it searches everything itself."""
    case, t, delta, L = key
    return ('B', t, 0, L) if (case, delta) == ('A', 1) else ('A', t, 1, L) if (case, delta) == ('B', 0) else None


def pick(rows):
    """The reference cells, from the ledger.
    * Singles: ridge cells (t 11..13, L 5..8) that took at most SECONDS_MAX, that nothing else shares
      a search with, and that have a counted search to compare.
    * Pairs: a case-A delta-1 cell of at most PAIR_MAX together with its case-B delta-0 twin, when the
      twin has survivors to compare. They are in the set together or not at all."""
    import check_test_run as ctr

    def ridge(k):
        return T_RANGE[0] <= k[1] <= T_RANGE[1] and L_RANGE[0] <= k[3] <= L_RANGE[1] and not ctr.excluded(k)

    def nodes(r):
        return (r.get('split') or {}).get('nodes_total') or 0
    chosen = set()
    for k, r in rows.items():
        if not ridge(k):
            continue
        if twin(k) is None and r.get('elapsed', 0) <= SECONDS_MAX and nodes(r) and not r.get('qcache_hit'):
            chosen.add(k)
        elif k[0] == 'A' and k[2] == 1 and r.get('elapsed', 0) <= PAIR_MAX and not r.get('qcache_hit'):
            b = rows.get(twin(k))
            if b is not None and b.get('survivors') and nodes(r):
                chosen |= {k, twin(k)}
    out = []
    for k in sorted(chosen):
        r = rows[k]
        out.append({'cell': cell_of(k), 'ledger_seconds': round(r['elapsed'], 1), 'nodes_total': nodes(r),
                    'survivors': len(r.get('survivors') or []), 'cached': bool(r.get('qcache_hit'))})
    return out


def load_reference(path=REFERENCE):
    with open(path) as f:
        return json.load(f)['cells']


def read_done(queue, cells):
    """{cell key: result row} for the cells the queue has finished."""
    out = {}
    done = queue.list_done()
    for key in cells:
        name = task_key(key)
        if name in done:
            raw = queue.get_blob(f'done/{name}.json')
            try:
                out[key] = json.loads(raw) if raw else None
            except ValueError:
                out[key] = None
    return {k: v for k, v in out.items() if v}


def judge(got, base, resolved=None, reference=()):
    """The findings from comparing the candidate's rows with the ledger's.
    Search size is summed only over cells that neither side took from the cache and that have no
    cube-pair cut fault. Returns a dict: problems (answers that differ), faults (rows whose cut
    switched itself off: not a clean run, whatever the answers), notes, missing, compared (cells
    whose answers were compared with a ledger row), uncompared (finished cells with no ledger row),
    searched (candidate nodes), baseline (ledger nodes), counted and left_out (cells in and out of
    the sum), fault_left_out (cells left out because of a fault)."""
    import check_test_run as ctr
    problems, notes, searched, baseline, counted, left_out = [], [], 0, 0, 0, []
    faults, fault_left_out, compared, uncompared = [], [], 0, []
    for key in sorted(got):
        f_got = ctr.fault_problem(got[key], 'the candidate')     # checked first, with or without a reference
        if f_got:
            faults.append(f'{ctr.name(key)}: {f_got}')
        ref = base.get(key)
        if ref is None:
            notes.append(f'{ctr.name(key)}: the ledger has no row to compare with')
            uncompared.append(cell_of(key))
            continue
        ref = ctr.with_rechecks(key, ref, resolved or {})
        f_ref = ctr.fault_problem(ref, 'the ledger')
        if f_ref:
            faults.append(f'{ctr.name(key)}: {f_ref}')
        compared += 1
        bad, minor = ctr.compare_answers(got[key], ref, 'the candidate', 'the ledger')
        problems += [f'{ctr.name(key)}: {p}' for p in bad]
        notes += [f'{ctr.name(key)}: {m}' for m in minor]
        a = (got[key].get('split') or {}).get('nodes_total') or 0
        b = (ref.get('split') or {}).get('nodes_total') or 0
        if f_got or f_ref:
            fault_left_out.append(cell_of(key))
        elif a and b and not got[key].get('qcache_hit') and not ref.get('qcache_hit'):
            searched += a
            baseline += b
            counted += 1
        else:
            left_out.append(cell_of(key))
    missing = [cell_of(k) for k in reference if k not in got]
    return {'problems': problems, 'faults': faults, 'notes': notes, 'missing': missing,
            'compared': compared, 'uncompared': uncompared, 'fault_left_out': fault_left_out,
            'searched': searched, 'baseline': baseline, 'counted': counted, 'left_out': left_out}


def job_cost(store, job_id, since_ts, now=None):
    """Dollars the ledger has for the job, by what the machines were doing, or None without a ledger."""
    import cost
    now = now or time.time()
    recs, _ = cost.read_minutes(store, cost.day_of(since_ts), cost.day_of(now))
    out = {}
    for r in recs:
        if r.get('id') == job_id:
            out[r['kind']] = out.get(r['kind'], 0.0) + r['usd']
    return {k: round(v, 4) for k, v in out.items()}


def format_report(job_id, ref_cells, found, verdict, cost_by_kind, state=None):
    n = len(ref_cells)
    lines = [f'Evaluation {job_id}' + (f' (job {state})' if state else '') + f': {len(found)} of {n} reference cells finished']
    if verdict['missing']:
        lines.append('  not finished: ' + ', '.join(verdict['missing']))
    if verdict['problems']:
        lines.append(f'  ANSWERS DIFFER from the ledger ({len(verdict["problems"])}):')
        lines += [f'    {p}' for p in verdict['problems']]
    else:
        compared = verdict.get('compared', len(found))
        uncompared = verdict.get('uncompared', [])
        if compared:
            lines.append(f'  answers: the same as the ledger on the {compared} compared cell(s)'
                         + (' (not all of them: see above)' if verdict['missing'] else ''))
        if uncompared:
            lines.append(f'  answers not compared, no ledger row: {", ".join(uncompared)}')
    if verdict.get('faults'):
        lines.append(f'  CUT FAULTS, not a clean run ({len(verdict["faults"])}); left out of the search size:')
        lines += [f'    {f}' for f in verdict['faults']]
    if verdict['baseline']:
        ratio = verdict['searched'] / verdict['baseline']
        lines.append(f'  search size: {verdict["searched"]:,} against the ledger\'s {verdict["baseline"]:,} '
                     f'({ratio:.2f}x, smaller is better), over {verdict["counted"]} cell(s)'
                     + (f'; left out, because a cache supplied a side: {", ".join(verdict["left_out"])}'
                        if verdict['left_out'] else ''))
    else:
        lines.append('  search size: nothing to compare yet')
    if cost_by_kind is None:
        lines.append('  cost: no cost ledger given (--ledger or PISOT_COST_LEDGER)')
    elif not cost_by_kind:
        lines.append('  cost: the ledger has no time for this job yet')
    else:
        lines.append(f'  cost: ${sum(cost_by_kind.values()):.2f} (modelled, time labelled with this job only), ' +
                     ', '.join(f'{k} ${v:.2f}' for k, v in sorted(cost_by_kind.items())))
    if verdict['notes']:
        lines.append(f'  notes ({len(verdict["notes"])}): ' + '; '.join(verdict['notes'][:5]))
    lines.append('  Matching answers show nothing known was lost. They do not show the cut is sound.')
    return '\n'.join(lines)


def resolve_cells(profile, cells_arg, reference_path):
    """Cell list for `run`: explicit --cells, else named --profile, else reference_cells.json."""
    if cells_arg:
        out = [c.strip() for group in cells_arg for part in group for c in part.split(',') if c.strip()]
        for c in out:
            key_of(c)
        return out
    preset = PROFILES.get(profile or 'default')
    if preset is not None:
        return list(preset)
    return [c['cell'] for c in load_reference(reference_path)]


def cmd_run(a):
    import job as jobcmd
    cells = resolve_cells(a.profile, a.cells, a.reference)
    argv = ['start', a.id, '--cells', ','.join(cells), '--kind', 'verification', '--by', a.by or 'evaluate',
            '--priority', str(a.priority), '--what', a.what, '--learn', a.learn, '--series', a.series]
    argv += ['--searcher', a.searcher]
    if a.verifier:
        argv += ['--verifier', a.verifier]
    if a.alone:
        argv += ['--alone']
    if a.budget is not None:
        argv += ['--budget', str(a.budget)]
    for kv in a.enum_q or []:
        argv += ['--enum-q', kv]
    if a.wake:
        argv += ['--wake', str(a.wake)] + (['--yes'] if a.yes else []) + (['--dry-run'] if a.dry_run else [])
        if a.prefer != 'cheapest':
            argv += ['--prefer', a.prefer]
    if a.jobs:
        argv = ['--jobs', a.jobs] + argv
    return jobcmd.main(argv)


def cmd_wait(a):
    import job as jobcmd
    argv = (['--jobs', a.jobs] if a.jobs else []) + ['wait', a.id, '--poll', f'{a.poll:g}']
    rc = jobcmd.main(argv)
    rep_rc = cmd_report(a)
    return rep_rc if rep_rc != 0 else rc


def cmd_report(a):
    import check_test_run as ctr
    import cost
    import jobs as J
    from s3_queue import S3WorkQueue
    store = J.JobStore(jobcmd_uri(a.jobs))
    job = store.get(a.id)
    if job is None:
        sys.exit(f'error: no job {a.id}, or it cannot be read')
    if job['proof']:
        sys.exit(f'error: {a.id} is a proof job; evaluations are test jobs')
    job_cells = job.get('cells') or []
    ref_cells = [{'cell': c} for c in job_cells] if job_cells else load_reference(a.reference)
    keys = [key_of(c['cell']) for c in ref_cells]
    queue_uri = J.queue_of(store.uri, job)
    if not queue_uri:
        sys.exit(f'error: {a.id} is not a shared job, so its cells are on one node, not in S3')
    found = read_done(S3WorkQueue(queue_uri), keys)
    verdict = judge(found, ledger_rows(), ctr.ws.recert_resolved([ctr.RECHECKS]), keys)
    spent = None
    uri = a.ledger or os.environ.get('PISOT_COST_LEDGER', '')
    if uri:
        spent = job_cost(cost.CostStore(uri), a.id, job['created_ts'])
    print(format_report(a.id, ref_cells, found, verdict, spent, job['state']))
    return exit_status(verdict)


def exit_status(verdict):
    """The exit status of `report` for a judge() verdict (see the module docstring)."""
    if verdict['problems']:
        return 1
    if verdict.get('faults'):
        return 3
    if verdict['missing']:
        return 2
    if verdict.get('uncompared'):
        return 4
    return 0


def jobcmd_uri(arg):
    import job as jobcmd
    return jobcmd.jobs_uri(arg)


def wake_count(text):
    """--wake: a number of nodes, or auto (the system picks the node). The rule lives in wake.py."""
    import wake
    return wake.count_arg(text)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--jobs', help='address of the job list, s3://<bucket>/queue/jobs')
    ap.add_argument('--reference', default=REFERENCE)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('run', help='add a test job for the reference cells (or a named profile / --cells)')
    p.add_argument('id')
    p.add_argument('--searcher', required=True, help='enum_q.c of this commit (every node must run the same code)')
    p.add_argument('--verifier', help='pisot_solver.py of this commit')
    p.add_argument('--profile', choices=sorted(PROFILES), default='default',
                   help='named cell set: default (reference_cells.json), b1 (B10.1.4..7), or b1-heavy (B11.1.4..5, B12.1.4)')
    p.add_argument('--cells', nargs='+', action='append', metavar='CELL',
                   help='explicit cells instead of --profile, e.g. B11.1.5,B12.1.4')
    p.add_argument('--alone', action='store_true', help='run all cells on one node for same-machine timing')
    p.add_argument('--budget', type=float, metavar='USD', help='per-node spending cap for this evaluation')
    p.add_argument('--enum-q', action='append', metavar='ENUM_Q_NAME=VALUE')
    p.add_argument('--what', required=True)
    p.add_argument('--learn', required=True)
    p.add_argument('--series', required=True)
    p.add_argument('--by')
    p.add_argument('--priority', type=int, default=0)
    p.add_argument('--wake', type=wake_count, metavar='N|auto',
                   help='then start nodes: N of them, or auto to let the system pick (docs/JOBS.md)')
    p.add_argument('--prefer', choices=('cheapest', 'fastest'), default='cheapest',
                   help='with --wake: cheapest (default) or fastest (most cores), for a clearly one-off test')
    p.add_argument('--yes', action='store_true')
    p.add_argument('--dry-run', action='store_true')
    p = sub.add_parser('wait', help='wait for an evaluation job to finish, then print its report')
    p.add_argument('id')
    p.add_argument('--poll', type=float, default=5, metavar='SEC', help='how often to look (default 5; nodes read the job list every 5 s)')
    p.add_argument('--ledger', help='address of the cost ledger, s3://<bucket>/cost')
    p = sub.add_parser('report', help='answers, search size and cost of a finished evaluation')
    p.add_argument('id')
    p.add_argument('--ledger', help='address of the cost ledger, s3://<bucket>/cost')
    sub.add_parser('pick', help='print the reference set the ledger gives')
    a = ap.parse_args(argv)
    if a.cmd == 'pick':
        cells = pick(ledger_rows())
        print(json.dumps({'about': 'Reference cells for evaluate.py: ridge cells of t>=11, L 5..8, '
                                   f'each at most {SECONDS_MAX} s in the ledger.', 'cells': cells}, indent=1))
        return 0
    if a.cmd == 'wait':
        return cmd_wait(a)
    return cmd_run(a) if a.cmd == 'run' else cmd_report(a)


if __name__ == '__main__':
    sys.exit(main())
