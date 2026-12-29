#!/usr/bin/env python3
"""Run independent test commands sequentially (default) or in parallel.

    python3 checks/run_parallel.py -j 4 --stdin < commands.txt
    python3 checks/run_parallel.py -j 4 --discover-dir analysis --shard 1/2 ...
    python3 checks/run_parallel.py -j 4 --shard-unittest cluster.node.test_jobs:4
    python3 checks/run_parallel.py -j 2 --discover-dir analysis --shard 1/6 --weights checks/shard_weights.json
    python3 checks/run_parallel.py --update-weights checks/shard_weights.json LOG [LOG ...]

With -j 1 (the default), commands run one by one with live output. With -j N (N > 1),
up to N commands run concurrently; each command's output is printed whole as it ends so
logs never interleave. Exits 1 if any command fails.
"""
import argparse
import concurrent.futures
import glob
import json
import os
import re
import shlex
import statistics
import subprocess
import sys
import threading
import time
import unittest


def _order(items, priority):
    rank = {name: i for i, name in enumerate(priority)}
    return sorted(items, key=lambda x: (rank.get(x, len(rank)), x))


def _iter_test_ids(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _iter_test_ids(item)
        else:
            yield item.id()


def run_unittest_shard(module_name, shard_idx, shard_total):
    """Run 1-indexed shard `shard_idx` of `shard_total` for unittest `module_name`."""
    cwd = os.getcwd()
    if cwd not in sys.path:
        sys.path.insert(0, cwd)
    loader = unittest.TestLoader()
    all_ids = sorted(_iter_test_ids(loader.loadTestsFromName(module_name)))
    mine = [tid for i, tid in enumerate(all_ids) if i % shard_total == shard_idx - 1]
    suite = loader.loadTestsFromNames(mine)
    res = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if res.wasSuccessful() else 1


def _parse_shard(text):
    k_str, n_str = text.split('/', 1)
    k, n = int(k_str), int(n_str)
    if not (1 <= k <= n):
        raise ValueError(f'invalid shard {text!r}')
    return k, n


def _slash(label):
    return label.replace('\\', '/')


def load_weights(path):
    """Seconds per command label, from a flat JSON file; None if no file was given."""
    if not path:
        return None
    with open(path, encoding='utf-8') as f:
        return {_slash(k): float(v) for k, v in json.load(f).items()}


def weighted_shard(cmds, k, n, weights, default=5.0):
    """The commands of 1-indexed shard `k` of `n`, balanced by expected seconds.

    Longest first, each command goes to the shard with the least load so far (ties: lower
    shard number). It depends only on the labels and the weights, so every shard computes the
    same split on its own and each command lands in exactly one shard. A label with no weight
    counts `default` seconds. The shard's own commands come back heaviest first.
    """
    def weight(cmd):
        return weights.get(_slash(cmd[0]), default)

    order = sorted(range(len(cmds)), key=lambda i: (-weight(cmds[i]), _slash(cmds[i][0])))
    load = [0.0] * n
    mine = []
    for i in order:
        shard = min(range(n), key=lambda j: (load[j], j))
        load[shard] += weight(cmds[i])
        if shard == k - 1:
            mine.append(cmds[i])
    return mine


# A file (`analysis/test_x.py`) or one piece of a split module (`analysis.test_x [2/3]`).
_TIMED_LINE = re.compile(r'== (\S+/\S+\.py|[\w.]+ \[\d+/\d+\]) \[OK, ([0-9.]+)s\]')


def weights_from_logs(texts):
    """Median seconds per file label over CI logs (lines like `== analysis/test_x.py [OK, 3.2s]`)."""
    seen = {}
    for text in texts:
        for label, sec in _TIMED_LINE.findall(text):
            seen.setdefault(_slash(label), []).append(float(sec))
    return {label: round(statistics.median(v), 1) for label, v in sorted(seen.items())}


PINNED_NAME = 'shard_weights_pinned.json'


def load_pinned(weights_path):
    """Hand-set seconds from `shard_weights_pinned.json` beside `weights_path`; {} if there is none."""
    path = os.path.join(os.path.dirname(weights_path) or '.', PINNED_NAME)
    if not os.path.exists(path):
        return {}
    with open(path, encoding='utf-8') as f:
        return {_slash(k): float(v) for k, v in json.load(f).items()}


def update_weights(out_path, log_paths):
    texts = []
    for path in log_paths:
        with open(path, encoding='utf-8', errors='replace') as f:
            texts.append(f.read())
    weights = weights_from_logs(texts)
    if not weights:
        print(f'[parallel] no timed suites found in {len(log_paths)} log(s); {out_path} not changed',
              file=sys.stderr)
        return 1
    # Hand-set weights (tests that start many processes, so a wall-clock median undercounts them)
    # sit in a file next to the weights file, and a refresh keeps them.
    weights.update(load_pinned(out_path))
    with open(out_path, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(weights, f, indent=1)
        f.write('\n')
    print(f'[parallel] wrote {len(weights)} weights to {out_path} from {len(log_paths)} log(s)')
    return 0


def build_commands(args):
    """Return a list of (label, argv) pairs in scheduling order."""
    cmds = []
    here = os.path.abspath(__file__)
    for spec in args.shard_unittest:
        mod, n_str = spec.rsplit(':', 1)
        n = max(1, int(n_str))
        if n == 1:
            cmds.append((f'{mod}', [args.python, '-m', 'unittest', mod, '-v']))
        else:
            for k in range(1, n + 1):
                cmds.append((f'{mod} [{k}/{n}]',
                             [args.python, here, '--run-unittest-shard', mod, str(k), str(n)]))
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
    if args.priority and len(cmds) > 1:
        # Schedule slowest suites/shards first so parallel workers finish together.
        def _key(item):
            label = item[0]
            base = os.path.basename(label)
            # Match the substring against the label without the directory we were given:
            # a directory name such as /tmp/tmps1x9 must not make every command match "s1".
            rel = label
            for d in (args.discover_dir, args.script_dir):
                if d and label.startswith(d):
                    rel = label[len(d):].lstrip('/\\')
                    break
            for i, p in enumerate(args.priority):
                if base == p or base == f'test_{p}.py' or p in rel:
                    return (i, label)
            return (len(args.priority), label)
        cmds.sort(key=_key)
    if args.shard:
        k, n = _parse_shard(args.shard)
        weights = load_weights(getattr(args, 'weights', None))
        if weights is None:
            cmds = [c for i, c in enumerate(cmds) if i % n == k - 1]
        else:
            cmds = weighted_shard(cmds, k, n, weights, getattr(args, 'default_weight', 5.0))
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


def run_all(cmds, jobs=1, warn_sec=60.0, fail_sec=0.0):
    """Run (label, argv) pairs with up to `jobs` workers. Return (rc, results)."""
    jobs = max(1, int(jobs))
    warn_sec = float(warn_sec or 0)
    fail_sec = float(fail_sec or 0)
    in_gha = os.environ.get('GITHUB_ACTIONS') == 'true'
    t0 = time.monotonic()
    results = []
    too_slow = []
    if jobs == 1:
        for label, argv in cmds:
            res = _run_one(label, argv, capture=False)
            results.append(res)
            if res[1] != 0:
                print(f'FAILED: {label} (exit {res[1]}, {res[2]:.1f}s)', flush=True)
            elif fail_sec > 0 and res[2] > fail_sec:
                msg = f'slow suite (>{fail_sec:g}s): {label} ({res[2]:.1f}s)'
                print(f'::error::{msg}' if in_gha else f'ERROR: {msg}', flush=True)
                too_slow.append((label, res[2]))
            elif warn_sec > 0 and res[2] > warn_sec:
                msg = f'slow suite (>{warn_sec:g}s): {label} ({res[2]:.1f}s)'
                print(f'::warning::{msg}' if in_gha else f'WARNING: {msg}', flush=True)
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
                    if rc == 0 and fail_sec > 0 and dt > fail_sec:
                        msg = f'slow suite (>{fail_sec:g}s): {label} ({dt:.1f}s)'
                        print(f'::error::{msg}' if in_gha else f'ERROR: {msg}', flush=True)
                        too_slow.append((label, dt))
                    elif rc == 0 and warn_sec > 0 and dt > warn_sec:
                        msg = f'slow suite (>{warn_sec:g}s): {label} ({dt:.1f}s)'
                        print(f'::warning::{msg}' if in_gha else f'WARNING: {msg}', flush=True)
    failed = [(lbl, rc, dt) for lbl, rc, dt, _ in results if rc != 0]
    wall = time.monotonic() - t0
    passed = len(results) - len(failed)
    print(f'[parallel] {passed}/{len(results)} suites passed in {wall:.1f}s (jobs={jobs})', flush=True)
    if failed:
        for lbl, rc, dt in failed:
            print(f'FAILED: {lbl} (exit {rc}, {dt:.1f}s)', flush=True)
        return 1, results
    if too_slow:
        for lbl, dt in too_slow:
            print(f'FAILED (>{fail_sec:g}s): {lbl} ({dt:.1f}s)', flush=True)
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
    ap.add_argument('--shard', help='run only 1-indexed K/N slice of commands (round-robin, or balanced '
                                    'by --weights)')
    ap.add_argument('--weights', help='JSON file of expected seconds per command label; makes --shard '
                                      'balance by time instead of by position')
    ap.add_argument('--default-weight', type=float, default=5.0,
                    help='expected seconds for a command that --weights does not list (new test files)')
    ap.add_argument('--update-weights', nargs='+', metavar=('OUT', 'LOG'),
                    help='write OUT from the timings in CI log files LOG... (median per suite), then exit')
    ap.add_argument('--shard-unittest', nargs='*', default=[], help='MODULE:N unittest shards to run')
    ap.add_argument('--run-unittest-shard', nargs=3, metavar=('MODULE', 'K', 'N'),
                    help='internal: execute shard K of N for unittest MODULE')
    ap.add_argument('--stdin', action='store_true', help='read commands (one per line) from stdin')
    ap.add_argument('--list', action='store_true', help='print the commands this would run, with their '
                                                        'expected seconds if --weights is given, and exit')
    ap.add_argument('--warn-sec', type=float, default=60.0,
                    help='warn when a passing suite takes longer than this many seconds (0 disables)')
    ap.add_argument('--fail-sec', type=float, default=0.0,
                    help='fail when a passing suite takes longer than this many seconds (0 disables; off by default,'
                         ' the 60 s warning and the job timeouts remain)')
    args = ap.parse_args(argv)
    if args.update_weights:
        if len(args.update_weights) < 2:
            ap.error('--update-weights needs OUT and at least one LOG')
        return update_weights(args.update_weights[0], args.update_weights[1:])
    if args.run_unittest_shard:
        mod, k, n = args.run_unittest_shard
        return run_unittest_shard(mod, int(k), int(n))
    cmds = build_commands(args)
    if not cmds:
        print('[parallel] no commands to run', file=sys.stderr)
        return 1
    if args.list:
        weights = load_weights(args.weights) or {}
        for label, _ in cmds:
            print(f'{weights.get(_slash(label), args.default_weight):6.1f}  {label}')
        return 0
    rc, _ = run_all(cmds, jobs=args.jobs, warn_sec=args.warn_sec, fail_sec=args.fail_sec)
    return rc


if __name__ == '__main__':
    sys.exit(main())
