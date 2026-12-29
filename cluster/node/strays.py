#!/usr/bin/env python3
"""Find searches that were started outside the node's own run.sh ("strays").

A stray is a worker.py (or enum_q, or one of the checker runs) that somebody started by
hand, or an agent did, on a node. Nothing in the harness knows it exists. Two things go
wrong when it does:

  * run.sh starts a second worker on the same test run, and the two write the same folder;
  * update.sh swaps the code or rebuilds enum_q under it.

run.sh and update.sh call this program to check (cluster/node/README.md, "Stray guard").

  strays.py --run-id ID    another search on the test run ID is running
  strays.py --any-search   any search is running outside this process tree

Exit status: 0 none found, 1 found (one line per stray on stdout), 2 bad usage.
Anything else is a failure of this program, and callers go on as if none were found.

It reads /proc only. It sends no signal, stops nothing and changes nothing except one line
appended to the --log file when it finds a stray. What it prints and logs is the script
name, the test-run id, the process id and the user id; never the whole command line, which
can hold keys or tokens.

Standard library only.
"""
import argparse
import json
import os
import sys
import time

SEARCH_SCRIPTS = {'worker.py', 'check_run.py', 'certcheck_run.py', 'recheck_run.py',
                  'program_job.py'}
SEARCH_EXES = {'enum_q'}


def _read(path):
    try:
        with open(path, 'rb') as f:
            return f.read()
    except OSError:
        return None


def processes(proc='/proc'):
    """Every readable process as {pid, ppid, uid, argv}. A process that vanishes while
    being read is left out."""
    out = []
    try:
        names = os.listdir(proc)
    except OSError:
        return out
    for name in names:
        if not name.isdigit():
            continue
        status = _read(os.path.join(proc, name, 'status'))
        cmdline = _read(os.path.join(proc, name, 'cmdline'))
        if status is None or cmdline is None:
            continue
        ppid = uid = None
        for line in status.decode('utf-8', 'replace').splitlines():
            if line.startswith('PPid:'):
                ppid = int(line.split()[1])
            elif line.startswith('Uid:'):
                uid = int(line.split()[1])
        argv = [a.decode('utf-8', 'replace') for a in cmdline.split(b'\0') if a]
        if ppid is None or not argv:
            continue
        out.append({'pid': int(name), 'ppid': ppid, 'uid': uid, 'argv': argv})
    return out


def ancestry(procs, pid):
    """pid and every ancestor of it."""
    parent = {p['pid']: p['ppid'] for p in procs}
    seen = set()
    while pid and pid not in seen:
        seen.add(pid)
        pid = parent.get(pid)
    return seen


def script_of(argv):
    """The name of the search this command line runs, or None.

    `python3 -u worker.py ...` is worker.py; `enum_q ...` is enum_q. A shell, an editor or
    a grep that merely mentions worker.py is not a search."""
    exe = os.path.basename(argv[0])
    if exe in SEARCH_EXES:
        return exe
    if exe.startswith('python'):
        for arg in argv[1:]:
            if arg.startswith('-'):
                continue
            name = os.path.basename(arg)
            return name if name in SEARCH_SCRIPTS else None
    return None


def test_run_of(argv):
    """The id after --test-run (or --test-run=ID), or the basename of --run-dir (program_job.py), or None."""
    run_dir = None
    for i, arg in enumerate(argv):
        if arg == '--test-run' and i + 1 < len(argv):
            return argv[i + 1]
        if arg.startswith('--test-run='):
            return arg.split('=', 1)[1]
        if arg == '--run-dir' and i + 1 < len(argv):
            run_dir = argv[i + 1]
        elif arg.startswith('--run-dir='):
            run_dir = arg.split('=', 1)[1]
    if run_dir:
        return os.path.basename(run_dir.rstrip('/\\')) or None
    return None


def find(procs, me, run_id=None):
    """Searches outside the tree of process `me`. With run_id, only those on that test run."""
    mine = ancestry(procs, me)
    found = []
    for p in procs:
        if p['pid'] in mine:
            continue
        script = script_of(p['argv'])
        if script is None:
            continue
        rid = test_run_of(p['argv'])
        if run_id is not None and rid != run_id:
            continue
        found.append({'pid': p['pid'], 'uid': p['uid'], 'script': script, 'run_id': rid})
    return sorted(found, key=lambda s: s['pid'])


def describe(s):
    what = s['script'] + (f' --test-run {s["run_id"]}' if s['run_id'] else '')
    return f'pid={s["pid"]} uid={s["uid"]} {what}'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument('--run-id', help='look for another search on this test run')
    what.add_argument('--any-search', action='store_true', help='look for any search')
    ap.add_argument('--proc', default=os.environ.get('PISOT_PROC_ROOT', '/proc'),
                    help='where the process table is (PISOT_PROC_ROOT; only tests change it)')
    ap.add_argument('--log', help='append one JSON line here when a stray is found')
    ap.add_argument('--where', default='', help='who is asking, for the log line')
    ap.add_argument('--me', type=int, default=os.getpid(), help='process whose tree is left out')
    args = ap.parse_args(argv)

    found = find(processes(args.proc), args.me, args.run_id)
    for s in found:
        print(describe(s))
    if found and args.log:
        line = {'ts': int(time.time()), 'where': args.where, 'run_id': args.run_id,
                'strays': found}
        try:
            with open(args.log, 'a') as f:
                f.write(json.dumps(line, sort_keys=True) + '\n')
        except OSError as e:
            print(f'could not write {args.log}: {e}', file=sys.stderr)
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main())
