#!/usr/bin/env python3
"""Run independent test commands sequentially (default) or in parallel.

    python3 checks/run_parallel.py -j 4 --stdin < commands.txt
    python3 checks/run_parallel.py -j 4 --discover-dir analysis --skip ... --scripts ...

With -j 1 (the default), commands run one by one with live output. With -j N (N > 1),
up to N commands run concurrently; each command's output is printed whole as it ends so
logs never interleave. Exits 1 if any command fails.
"""
import argparse
import concurrent.futures
import glob
import os
import shlex
import subprocess
import sys
import threading
import time


def _order(items, priority):
    rank = {name: i for i, name in enumerate(priority)}
    return sorted(items, key=lambda x: (rank.get(x, len(rank)), x))


def build_commands(args):
    """Return a list of (label, argv) pairs in scheduling order."""
    cmds = []
    if args.discover_dir:
        skip = set(args.skip)
        found = []
        for path in sorted(glob.glob(os.path.join(args.discover_dir, 'test_*.py'))):
            name = os.path.basename(path)
            if name not in skip:
                found.append(name)
        for name in _order(found, args.priority):
            label = f'{args.discover_dir}/{name}'
            argv = [args.python, '-m', 'unittest', 'discover',
                    '-s', args.discover_dir, '-p', name, '-v']
            cmds.append((label, argv))
    if args.scripts:
        script_dir = args.script_dir or args.discover_dir or '.'
        names = _order(args.scripts, [p.removeprefix('test_').removesuffix('.py') for p in args.priority])
        for name in names:
            path = os.path.join(script_dir, f'test_{name}.py')
            cmds.append((path, [args.python, path]))
    if args.stdin:
        for raw in sys.stdin:
            line = raw.strip()
            if not line or line.startswith('#'):
                continue
            argv = shlex.split(line)
            cmds.append((line, argv))
    if args.priority and len(cmds) > 1 and args.discover_dir and args.scripts:
        # Interleave discovered and script suites by priority so slowest ones start first.
        def _key(item):
            base = os.path.basename(item[0])
            for i, p in enumerate(args.priority):
                if base == p or base == f'test_{p}.py':
                    return (i, item[0])
            return (len(args.priority), item[0])
        cmds.sort(key=_key)
    return cmds


def _run_one(label, argv, capture):
    t0 = time.monotonic()
    if capture:
        p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        out = p.stdout
    else:
        print(f'== {label}', flush=True)
        p = subprocess.run(argv)
        out = ''
    return label, p.returncode, time.monotonic() - t0, out


def run_all(cmds, jobs=1):
    """Run (label, argv) pairs with up to `jobs` workers. Return (rc, results)."""
    jobs = max(1, int(jobs))
    t0 = time.monotonic()
    results = []
    if jobs == 1:
        for label, argv in cmds:
            res = _run_one(label, argv, capture=False)
            results.append(res)
            if res[1] != 0:
                print(f'FAILED: {label} (exit {res[1]}, {res[2]:.1f}s)', flush=True)
    else:
        lock = threading.Lock()
        with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
            futs = [pool.submit(_run_one, label, argv, True) for label, argv in cmds]
            for fut in concurrent.futures.as_completed(futs):
                label, rc, dt, out = fut.result()
                results.append((label, rc, dt, out))
                with lock:
                    status = 'OK' if rc == 0 else f'FAILED (exit {rc})'
                    print(f'== {label} [{status}, {dt:.1f}s]', flush=True)
                    if out:
                        sys.stdout.write(out)
                        if not out.endswith('\n'):
                            sys.stdout.write('\n')
                        sys.stdout.flush()
    failed = [(lbl, rc, dt) for lbl, rc, dt, _ in results if rc != 0]
    wall = time.monotonic() - t0
    passed = len(results) - len(failed)
    print(f'[parallel] {passed}/{len(results)} suites passed in {wall:.1f}s (jobs={jobs})', flush=True)
    if failed:
        for lbl, rc, dt in failed:
            print(f'FAILED: {lbl} (exit {rc}, {dt:.1f}s)', flush=True)
        return 1, results
    return 0, results


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('-j', '--jobs', type=int, default=1)
    ap.add_argument('--python', default=sys.executable)
    ap.add_argument('--discover-dir', help='directory of unittest test_*.py files')
    ap.add_argument('--skip', nargs='*', default=[], help='filenames to skip in --discover-dir')
    ap.add_argument('--script-dir', help='directory for --scripts (default: --discover-dir)')
    ap.add_argument('--scripts', nargs='*', default=[], help='script test stems (without test_/.py)')
    ap.add_argument('--priority', nargs='*', default=[], help='slowest test filenames to schedule first')
    ap.add_argument('--stdin', action='store_true', help='read commands (one per line) from stdin')
    args = ap.parse_args(argv)
    cmds = build_commands(args)
    if not cmds:
        print('[parallel] no commands to run', file=sys.stderr)
        return 1
    rc, _ = run_all(cmds, jobs=args.jobs)
    return rc


if __name__ == '__main__':
    sys.exit(main())
