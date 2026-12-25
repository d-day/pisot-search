#!/usr/bin/env python3
"""Start, stop and list jobs for the nodes (docs/JOBS.md).

  job.py list                              jobs and nodes
  job.py start bench-1 --t 9 --what TEXT --learn TEXT --series TEXT
                                           a test job on any node
  job.py start t14 --t 14 --proof --queue s3://<bucket>/queue/t14
  job.py start roots-1 --code runs/roots-1 --program "drive.py {out} {workers}" \
      --pip numpy==2.5.5 --what TEXT --learn TEXT --series TEXT
                                           a program job: a program from a commit, on one node
  job.py start bench-1                     start a stopped job again, where it was
  job.py start bench-1 --priority 5        change its priority
  job.py start big-1 --t 14 --disk-gb 400  say roughly how much disk it needs (warns if a node is short)
  job.py stop bench-1                      nodes save their place and move on
  job.py show bench-1

A job is a test unless you say --proof. A new test job needs --what, --learn and
--series in plain English: the dashboard shows them (cluster/run_about.py). The list's address comes from --jobs,
$PISOT_JOBS or the file ~/.config/pisot/jobs_uri. This starts no machine: use
cluster/ops/start.sh for that.
"""
import argparse
import json
import os
import shlex
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import jobs as J  # noqa: E402
import wake  # noqa: E402
import run_about  # noqa: E402

URI_FILE = '~/.config/pisot/jobs_uri'
FRESH_SEC = 900     # nodes report every 5 minutes
# Settings of a job. Changing them halfway would mix two kinds of work in one run.
FIXED = ('t_min', 't_max', 'proof', 'queue', 'caps_mode', 'sub_timeout', 'shared',
         'kind', 'by', 'searcher', 'verifier', 'survivors', 'per_cell', 'enum_q', 'cells',
         'program', 'code', 'workdir', 'pip')


def jobs_uri(arg):
    uri = arg or os.environ.get('PISOT_JOBS', '')
    if not uri:
        try:
            with open(os.path.expanduser(URI_FILE)) as f:
                uri = f.read().strip()
        except OSError:
            pass
    if not uri:
        sys.exit(f'error: where is the job list? Pass --jobs, set PISOT_JOBS, or put it in {URI_FILE}')
    return uri


def ago(ts, now):
    s = max(0, int(now - (ts or 0)))
    return f'{s} s' if s < 120 else f'{s // 60} min' if s < 7200 else f'{s // 3600} h'


def t_range(text):
    lo, _, hi = text.partition('-')
    try:
        return int(lo), int(hi or lo)
    except ValueError:
        raise argparse.ArgumentTypeError('use one line (9) or a range (12-13)')


def enum_q(text):
    name, eq, value = text.partition('=')
    if not eq:
        raise argparse.ArgumentTypeError('use ENUM_Q_NAME=value')
    return name, value


def wanted(a):
    """The settings given on the command line."""
    out = {}
    cells = sorted({c for group in a.cells or [] for part in group for c in part.split(',') if c},
                   key=J.cell_key)
    if cells:
        out['cells'] = cells
        ts = [J.cell_key(c)[1] for c in cells]     # without --t the cells say which lines
        out['t_min'], out['t_max'] = min(ts), max(ts)
    if a.t:
        out['t_min'], out['t_max'] = a.t
    for name in ('queue', 'caps_mode', 'sub_timeout', 'priority', 'kind', 'by',
                 'searcher', 'verifier', 'survivors', 'per_cell', 'note', 'code', 'workdir', 'disk_gb'):
        if getattr(a, name) is not None:
            out[name] = getattr(a, name)
    if a.program is not None:
        try:
            out['program'] = shlex.split(a.program)
        except ValueError as e:
            raise J.BadJob(f'--program: {e}')
        out['shared'] = False
    if a.pip:
        out['pip'] = sorted(set(a.pip))
    if a.proof:
        out['proof'] = True
    if a.alone or a.survivors:
        out['shared'] = False
    if a.node:
        out['nodes'] = sorted(set(a.node))
    about = {k: getattr(a, k) for k in run_about.LIMITS if getattr(a, k) is not None}
    if about:
        out['about'] = about
    if a.enum_q:
        out['enum_q'] = dict(a.enum_q)
    return out


def start(store, a, now):
    want = wanted(a)
    old = store.get(a.id)
    if old is None:
        if 't_min' not in want and 'program' not in want:
            sys.exit(f'error: no job {a.id} yet; to add it, say what to search: --t 9, --t 12-13 or --cells B13.1.7, '
                     'or which program to run: --program and --code')
        job = J.check(dict(want, id=a.id, created_ts=now, started_ts=now, about={}))
        if not job['proof']:
            others = [(k, j['about']) for k, j in store.jobs()[0].items() if j['about']]
            job['about'] = run_about.check(want.get('about', {}), others + run_about.noted(a.id))
        if not store.add(job):
            sys.exit(f'error: could not add {a.id}: S3 refused the write, or the id was just taken')
        print(f'{a.id}: added as a {"PROOF" if job["proof"] else "test"} job')
    else:
        clash = [k for k in FIXED if k in want and want[k] != old[k]]
        if clash:
            sys.exit(f'error: {a.id} exists with other settings ({", ".join(clash)}). '
                     'Use a new id, or leave those out to start it again as it is.')
        if old['state'] == 'done':
            sys.exit(f'error: {a.id} is done. To run the same work again, use a new id.')
        extra = {k: v for k, v in want.items() if k not in FIXED}
        if 'about' in extra:        # one answer can be corrected on its own
            extra['about'] = run_about.check(dict(old['about'], **extra['about']))

        def edit(j):
            if j['state'] == 'done':
                return None
            again = {} if j['state'] == 'on' and not a.retry else {'state': 'on', 'started_ts': now}
            return dict(j, **extra, **again)
        job = store.change(a.id, edit)
        print(f'{a.id}: {job["state"]}, priority {job["priority"]}')
    try:
        reports = store.nodes()
    except J.S3Transient:
        return
    up = [n for n, r in reports.items() if now - r.get('ts', 0) < FRESH_SEC
          and (not job['nodes'] or n in job['nodes'])]
    print(f'nodes that can take it: {", ".join(sorted(up))}' if up else
          'no node that can take it has reported in the last 15 minutes; start one with start.sh')
    for line in disk_notes(job, reports, now):
        print(line)


def disk_notes(job, reports, now):
    """Lines about whether the nodes that report have room for the job. Advice only: nothing is refused."""
    if not job['disk_gb']:
        return []
    short, unknown = J.disk_fit(job, reports, now, FRESH_SEC)
    out = [f'warning: {n} has {free:g} GB free and {job["id"]} needs about {need} GB '
           f'({job["disk_gb"]} GB estimated, plus {round((J.DISK_HEADROOM - 1) * 100)}% room). '
           'It will still take the job: make its disk bigger first (docs/JOBS.md, "Disk size").'
           for n, free, need in short]
    if unknown:
        out.append(f'note: {", ".join(unknown)} did not report free disk space (older code), so the estimate '
                   'was not checked against them')
    return out


def wake_for(store, a):
    job = store.get(a.id)
    if job is None or job['state'] != 'on':
        sys.exit(f'error: {a.id} is not a job that is on, so no node would take it')
    wake.run(job, store, a.wake, dry_run=a.dry_run, yes=a.yes)


def stop(store, a):
    if store.get(a.id) is None:
        sys.exit(f'error: no job {a.id}, or it cannot be read')
    job = store.change(a.id, lambda j: dict(j, state='stopped') if j['state'] == 'on' else None)
    print(f'{a.id}: {job["state"]}' + ('. Nodes on it save their place within a minute or so; '
                                      f'"start {a.id}" goes on from there' if job['state'] == 'stopped' else ''))


def disk_text(job, nodes):
    """' disk: about 400 GB, measured 310 GB on aws-east1' for the list, or ''."""
    grew = J.disk_growth(job['id'], nodes)
    if not job['disk_gb'] and not grew:
        return ''
    return ' disk: ' + (f'about {job["disk_gb"]} GB' if job['disk_gb'] else 'no estimate') \
        + (f', grew {grew[0]:g} GB on {grew[1]}' if grew else '')


def listing(jobs, bad, nodes, now, everything=False):
    out = []
    rows = [j for j in sorted(jobs.values(), key=J.order) if everything or j['state'] != 'done']
    for state in ('on', 'stopped', 'done'):
        for j in (j for j in rows if j['state'] == state):
            t = 'program' if j['program'] else \
                f't={j["t_min"]}' + (f'-{j["t_max"]}' if j['t_max'] != j['t_min'] else '')
            on = sorted(n for n, r in nodes.items()
                        if r.get('job') == j['id'] and now - r.get('ts', 0) < FRESH_SEC)
            gave_up = sorted(n for n, r in nodes.items() if j['id'] in (r.get('given_up') or {}))
            out.append(f'{state:<8} {"PROOF" if j["proof"] else "test":<6} {j["id"]:<28} {t:<9} '
                       f'priority {j["priority"]:<4}'
                       + (f' {len(j["cells"])} cell(s) only' if j['cells'] else '')
                       + (f' on {", ".join(on)}' if on else ' waiting' if state == 'on' else '')
                       + (f' only for {", ".join(j["nodes"])}' if j['nodes'] else '')
                       + (f' GIVEN UP by {", ".join(gave_up)}' if gave_up else '')
                       + disk_text(j, nodes))
    out += [f'refused  {name}: {why}' for name, why in sorted(bad.items())]
    hidden = sum(j['state'] == 'done' for j in jobs.values())
    if not out:
        out.append('no jobs')
    if hidden and not everything:
        out.append(f'({hidden} done; --all shows them)')
    out += ['', 'nodes']
    for name, r in sorted(nodes.items()):
        age = now - r.get('ts', 0)
        doing = r.get('job') or r.get('state', '?')
        out.append(f'  {name:<16} ' + (doing if age < FRESH_SEC else f'silent (last: {doing})')
                   + f', {ago(r.get("ts"), now)} ago'
                   + (f', disk {r["disk_free_gb"]:g} of {r["disk_total_gb"]:g} GB free'
                      if r.get('disk_free_gb') is not None and r.get('disk_total_gb') is not None else ''))
        out += [f'    gave up {j}: {why}' for j, why in sorted((r.get('given_up') or {}).items())]
    if not nodes:
        out.append('  none has reported yet')
    return '\n'.join(out)


def parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--jobs', help='address of the job list, s3://<bucket>/queue/jobs')
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('list', help='jobs and nodes')
    p.add_argument('--all', action='store_true', help='finished jobs too')
    p = sub.add_parser('start', help='add a job, start it again, or change its priority')
    p.add_argument('id')
    p.add_argument('--t', type=t_range, help='what to search: 9 or 12-13')
    p.add_argument('--cells', nargs='+', action='append', metavar='CELL',
                   help='only these cells: B13.1.7 is case B, t=13, delta 1, L=7. '
                        'Without --t the lines come from the cells')
    p.add_argument('--proof', action='store_true', help='counts toward the proof (needs --queue)')
    p.add_argument('--queue', help='the proof queue of a proof job')
    p.add_argument('--priority', type=int, help='higher goes first and interrupts lower (default 0)')
    p.add_argument('--node', action='append', help='only this node may take it (repeat for more)')
    p.add_argument('--alone', action='store_true', help='one node does all of it, for benchmarks')
    p.add_argument('--caps-mode', choices=J.CAPS, help='default certified; none adds the excluded cells')
    p.add_argument('--sub-timeout', type=int, help='seconds before a piece is split (default 120)')
    p.add_argument('--kind', help='dashboard label: smoke, benchmark, verification, eta')
    p.add_argument('--by', help='who started it, for the dashboard')
    p.add_argument('--what', help='a new test: what is going on and why, in plain English')
    p.add_argument('--learn', help='a new test: what we will know afterwards')
    p.add_argument('--series', help='a new test: the larger set of tests it belongs to, or that it stands alone')
    p.add_argument('--searcher', help='enum_q.c of this commit')
    p.add_argument('--verifier', help='pisot_solver.py of this commit')
    p.add_argument('--survivors', help='checker run: give the survivors in this file (path in the repository) '
                   'to the verifier, no search; implies --alone')
    p.add_argument('--per-cell', type=int, help='checker run: at most this many survivors per cell')
    p.add_argument('--enum-q', type=enum_q, action='append', metavar='ENUM_Q_NAME=VALUE',
                   help='searcher switch, test jobs only')
    p.add_argument('--program', help='a program job: the program (a .py or .sh path in the commit, from '
                   '--workdir) and its arguments, in one quoted string. {out}, {workers}, {pylib} and '
                   '{code} are filled in on the node')
    p.add_argument('--code', help='a program job: the commit or branch the program comes from')
    p.add_argument('--workdir', help='a program job: the folder in the commit to run it from')
    p.add_argument('--pip', nargs='+', metavar='NAME==VERSION',
                   help='a program job: packages to install for it, every one pinned (no others are pulled in)')
    p.add_argument('--disk-gb', type=int, metavar='GB',
                   help='roughly how many GB of disk the job adds on a node (output, checkpoints, scratch). '
                        'Warns when a reporting node has less free; can be corrected later')
    p.add_argument('--note', help='free text, 200 characters')
    p.add_argument('--wake', type=int, metavar='N', help='then start up to N nodes for it (docs/JOBS.md)')
    p.add_argument('--yes', action='store_true', help='with --wake: do not ask before starting')
    p.add_argument('--dry-run', action='store_true', help='with --wake: only say what would start')
    p.add_argument('--retry', action='store_true', help='let nodes that gave up on it try again')
    p = sub.add_parser('wake', help='start nodes for a job that is queued')
    p.add_argument('id')
    p.add_argument('--wake', type=int, default=1, metavar='N', help='how many nodes (default 1)')
    p.add_argument('--yes', action='store_true')
    p.add_argument('--dry-run', action='store_true')
    p = sub.add_parser('stop', help='nodes save their place and move on')
    p.add_argument('id')
    p = sub.add_parser('show', help='everything about one job')
    p.add_argument('id')
    p = sub.add_parser('release', help='let another node take an --alone job (its progress stays behind)')
    p.add_argument('id')
    return ap


def main(argv=None):
    a = parser().parse_args(argv)
    now = int(time.time())
    try:
        store = J.JobStore(jobs_uri(a.jobs))
        if a.cmd == 'list':
            good, bad = store.jobs()
            print(listing(good, bad, store.nodes(), now, a.all))
        elif a.cmd == 'start':
            start(store, a, now)
            if a.wake:
                wake_for(store, a)
        elif a.cmd == 'wake':
            wake_for(store, a)
        elif a.cmd == 'stop':
            stop(store, a)
        elif a.cmd == 'show':
            job = store.get(a.id)
            if job is None:
                sys.exit(f'error: no job {a.id}, or it cannot be read')
            extra = {'output': J.program_output(store.uri, a.id)} if job['program'] else \
                {'cells_kept': J.queue_of(store.uri, job) or 'on its node'}
            print(json.dumps(dict(job, owner=None if job['shared'] else store.owner(a.id), **extra), indent=2))
        elif a.cmd == 'release':
            job = store.get(a.id)
            if job is None or job['shared'] or job['state'] == 'on':
                sys.exit(f'error: {a.id} must be an --alone job that is stopped first')
            store.release(a.id)
            print(f'{a.id}: any node may take it now, starting from zero')
    except (J.BadJob, run_about.BadAbout, J.S3Transient, RuntimeError) as e:
        sys.exit(f'error: {e}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
