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
import functools
import json
import math
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, 'cluster'))
sys.path.insert(0, os.path.join(REPO, 'analysis'))
sys.path.insert(0, HERE)

REFERENCE = os.path.join(REPO, 'analysis', 'reference_cells.json')
FLEET = os.path.join(REPO, 'docs', 'fleet.json')
SOUNDNESS_NOTE = 'Matching answers show nothing known was lost. They do not show the cut is sound.'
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


@functools.lru_cache(maxsize=None)
def ledger_rows(root=REPO):
    """{cell key: row} from the committed ledger and its archived cells.

    Cached per root for the life of the process: one call reads the main ledger and every
    archived cell (gzip), and report/run paths ask several times in one run. Callers treat
    the result as read-only (`pick`, `judge`, `quote_cost` and job.py only read it)."""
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
    the sum), fault_left_out (cells left out because of a fault), per_cell, ratio, shrink_factor,
    shrink_se, shrink_ci95, and cells_affected."""
    import check_test_run as ctr
    problems, notes, searched, baseline, counted, left_out = [], [], 0, 0, 0, []
    faults, fault_left_out, compared, uncompared = [], [], 0, []
    per_cell = []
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
            per_cell.append({
                'cell': cell_of(key),
                'searched': a,
                'baseline': b,
                'ratio': a / b,
                'shrink_factor': b / a,
            })
        else:
            left_out.append(cell_of(key))
    ratio = (searched / baseline) if baseline > 0 else None
    shrink_factor = (baseline / searched) if searched > 0 else None
    shrink_se = None
    shrink_ci95 = None
    if len(per_cell) >= 2:
        logs = [math.log(r['shrink_factor']) for r in per_cell]
        mean_log = sum(logs) / len(logs)
        var_log = sum((x - mean_log) ** 2 for x in logs) / (len(logs) - 1)
        shrink_se = math.sqrt(var_log / len(logs))
        shrink_ci95 = [math.exp(mean_log - 1.96 * shrink_se), math.exp(mean_log + 1.96 * shrink_se)]
    cells_affected = [r['cell'] for r in per_cell if r['searched'] != r['baseline']]
    missing = [cell_of(k) for k in reference if k not in got]
    return {'problems': problems, 'faults': faults, 'notes': notes, 'missing': missing,
            'compared': compared, 'uncompared': uncompared, 'fault_left_out': fault_left_out,
            'searched': searched, 'baseline': baseline, 'counted': counted, 'left_out': left_out,
            'per_cell': per_cell, 'ratio': ratio, 'shrink_factor': shrink_factor,
            'shrink_se': shrink_se, 'shrink_ci95': shrink_ci95, 'cells_affected': cells_affected}


def verdict_label(verdict):
    """Human-readable verdict code matching exit_status() priority."""
    if verdict['problems']:
        return 'FAIL_ANSWERS'
    if verdict.get('faults'):
        return 'FAIL_FAULTS'
    if verdict['missing']:
        return 'INCOMPLETE'
    if verdict.get('uncompared'):
        return 'UNCOMPARED'
    return 'PASS'


def build_verdict(job_id, ref_cells, found, verdict, cost_by_kind, state=None):
    """Clean JSON-serializable verdict artifact for an evaluation job."""
    actual_cost = round(sum(cost_by_kind.values()), 4) if cost_by_kind else None
    ratio = verdict.get('ratio')
    if ratio is None and verdict.get('baseline'):
        ratio = verdict['searched'] / verdict['baseline']
    shrink = verdict.get('shrink_factor')
    if shrink is None and verdict.get('searched'):
        shrink = verdict['baseline'] / verdict['searched']
    return {
        'job_id': job_id,
        'state': state,
        'verdict': verdict_label(verdict),
        'finished_cells': len(found),
        'total_cells': len(ref_cells),
        'cells_affected': list(verdict.get('cells_affected') or []),
        'shrink_factor': shrink,
        'shrink_ci95': list(verdict['shrink_ci95']) if verdict.get('shrink_ci95') else None,
        'ratio': ratio,
        'baseline_comparison': {
            'searched': verdict.get('searched', 0),
            'baseline': verdict.get('baseline', 0),
            'compared': verdict.get('compared', len(found)),
            'uncompared': list(verdict.get('uncompared') or []),
            'problems': list(verdict.get('problems') or []),
            'faults': list(verdict.get('faults') or []),
        },
        'per_cell': list(verdict.get('per_cell') or []),
        'actual_cost_usd': actual_cost,
        'cost_by_kind': dict(cost_by_kind) if cost_by_kind is not None else None,
        'soundness_note': SOUNDNESS_NOTE,
    }


def quote_cost(cells, reference_path=REFERENCE, fleet_path=FLEET, rows=None):
    """Estimate core-seconds, wall time, and dollar cost for a list of cells.

    Reads timings from reference_cells.json first, then ledger rows. Uses the cheapest wakeable
    node in docs/fleet.json (state=exists, takes_jobs!=false, non-local, hourly_usd>0, vcpus).
    """
    ref_sec = {}
    if reference_path and os.path.isfile(reference_path):
        for c in load_reference(reference_path):
            if c.get('ledger_seconds') is not None:
                ref_sec[c['cell']] = float(c['ledger_seconds'])
    if rows is None:
        try:
            rows = ledger_rows()
        except OSError:
            rows = {}
    known, unknown = [], []
    core_seconds = 0.0
    for cell in cells:
        if cell in ref_sec:
            core_seconds += ref_sec[cell]
            known.append(cell)
            continue
        try:
            key = key_of(cell)
        except ValueError:
            unknown.append(cell)
            continue
        r = rows.get(key)
        if r is not None and r.get('elapsed') is not None:
            core_seconds += float(r['elapsed'])
            known.append(cell)
        else:
            unknown.append(cell)
    node = None
    try:
        with open(fleet_path) as f:
            fleet = json.load(f).get('nodes') or []
        wakeable = [
            n for n in fleet
            if n.get('state') == 'exists'
            and n.get('takes_jobs', True) is not False
            and n.get('provider') != 'local'
            and (n.get('hourly_usd') or 0) > 0
            and (n.get('vcpus') or 0) > 0
        ]
        if wakeable:
            node = min(wakeable, key=lambda n: (n['hourly_usd'], -n['vcpus']))
    except OSError:
        node = None
    est_wall_sec = None
    est_cost_usd = None
    if node is not None and known:
        est_wall_sec = core_seconds / node['vcpus']
        est_cost_usd = (est_wall_sec / 3600.0) * node['hourly_usd']
    notes = []
    if unknown:
        notes.append(f'{len(unknown)} cell(s) have no prior ledger timing: {", ".join(unknown[:5])}'
                     + ('...' if len(unknown) > 5 else ''))
    if node is None:
        notes.append('no wakeable priced node found in fleet.json')
    return {
        'cells': list(cells),
        'known_cells': known,
        'unknown_cells': unknown,
        'core_seconds': round(core_seconds, 1),
        'node': node['name'] if node else None,
        'vcpus': node['vcpus'] if node else None,
        'hourly_usd': node['hourly_usd'] if node else None,
        'est_wall_sec': round(est_wall_sec, 1) if est_wall_sec is not None else None,
        'est_cost_usd': round(est_cost_usd, 4) if est_cost_usd is not None else None,
        'note': '; '.join(notes) if notes else None,
    }


def format_quote(q):
    """One-to-two line pre-launch cost quote."""
    if not q['known_cells']:
        return f'cost quote: no prior ledger timing for {len(q["cells"])} cell(s)' + (f' ({q["note"]})' if q.get('note') else '')
    head = (f'cost quote: ~{q["core_seconds"]:,.0f} ledger core-s across '
            f'{len(q["known_cells"])}/{len(q["cells"])} cell(s)')
    if q['node'] and q['est_wall_sec'] is not None and q['est_cost_usd'] is not None:
        head += (f' (~{q["est_wall_sec"]:,.0f} s, ~${q["est_cost_usd"]:.2f} on '
                 f'{q["node"]} [{q["vcpus"]} vCPU, ${q["hourly_usd"]:g}/hr])')
    if q.get('note'):
        head += f'; note: {q["note"]}'
    return head


_REPORT_COST_RE = re.compile(r'About \$([0-9]+(?:\.[0-9]+)?) of node time', re.IGNORECASE)


def default_ledger_uri(jobs_uri):
    """Derive s3://<bucket>/cost from an s3://<bucket>/... job queue URI, else ''."""
    if not jobs_uri or not jobs_uri.startswith('s3://'):
        return ''
    bucket = jobs_uri[5:].split('/', 1)[0].strip()
    return f's3://{bucket}/cost' if bucket else ''


def local_run_cost(job_id, runs_dir=None):
    """Sum modelled node cost from copied report.md files under TEST_RUNS_DIR/<job_id>."""
    base = os.path.join(runs_dir or os.environ.get('TEST_RUNS_DIR') or os.path.expanduser('~/pisot-test-runs'), job_id)
    if not os.path.isdir(base):
        return None
    paths = []
    for entry in sorted(os.listdir(base)):
        sub = os.path.join(base, entry, 'report.md')
        if os.path.isfile(sub):
            paths.append(sub)
    if not paths:
        single = os.path.join(base, 'report.md')
        if os.path.isfile(single):
            paths.append(single)
    total = 0.0
    found = False
    for path in paths:
        try:
            with open(path, encoding='utf-8', errors='replace') as f:
                text = f.read()
        except OSError:
            continue
        for m in _REPORT_COST_RE.finditer(text):
            total += float(m.group(1))
            found = True
    return {'test': round(total, 4)} if found else None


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
        shrink = verdict.get('shrink_factor')
        if shrink is None and verdict['searched']:
            shrink = verdict['baseline'] / verdict['searched']
        ci = verdict.get('shrink_ci95')
        shrink_txt = ''
        if shrink is not None:
            shrink_txt = f', {shrink:.2f}x shrink' + (f' (95% CI {ci[0]:.2f}x–{ci[1]:.2f}x)' if ci else '')
        lines.append(f'  search size: {verdict["searched"]:,} against the ledger\'s {verdict["baseline"]:,} '
                     f'({ratio:.2f}x, smaller is better{shrink_txt}), over {verdict["counted"]} cell(s)'
                     + (f'; left out, because a cache supplied a side: {", ".join(verdict["left_out"])}'
                        if verdict['left_out'] else ''))
        affected = verdict.get('cells_affected') or []
        lines.append('  cells affected: ' + (', '.join(affected) if affected else 'none'))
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
    lines.append('  ' + SOUNDNESS_NOTE)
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
    print(format_quote(quote_cost(cells, reference_path=a.reference)))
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
    if getattr(a, 'queue_only', False):
        argv += ['--queue-only']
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
    explicit_uri = a.ledger or os.environ.get('PISOT_COST_LEDGER', '')
    uri = explicit_uri or default_ledger_uri(store.uri)
    if uri:
        try:
            spent = job_cost(cost.CostStore(uri), a.id, job['created_ts'])
        except Exception:
            if explicit_uri:
                raise
            spent = None
    if not spent:
        fallback = local_run_cost(a.id)
        if fallback is not None:
            spent = fallback
    doc = build_verdict(a.id, ref_cells, found, verdict, spent, job['state'])
    if getattr(a, 'out', None):
        with open(a.out, 'w', encoding='utf-8') as f:
            f.write(json.dumps(doc, indent=2) + '\n')
    if getattr(a, 'json', False):
        print(json.dumps(doc, indent=2))
    else:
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
    p.add_argument('--queue-only', action='store_true',
                   help='queue it without --wake even when no node that may take it is on (docs/JOBS.md, '
                        '"A job no node can take")')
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
    p.add_argument('--json', action='store_true', help='emit verdict JSON instead of text')
    p.add_argument('--out', metavar='PATH', help='write verdict JSON to PATH')
    p = sub.add_parser('report', help='answers, search size and cost of a finished evaluation')
    p.add_argument('id')
    p.add_argument('--ledger', help='address of the cost ledger, s3://<bucket>/cost')
    p.add_argument('--json', action='store_true', help='emit verdict JSON instead of text')
    p.add_argument('--out', metavar='PATH', help='write verdict JSON to PATH')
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
