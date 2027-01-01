#!/usr/bin/env python3
"""Self-update for checks/shard_weights.json from one finished `tests` run.

    python3 checks/update_shard_weights.py --repo OWNER/NAME --run-id ID
    python3 checks/update_shard_weights.py --log-file RUN.log [--weights PATH] [--dry-run]

Reads the run's log with `gh` (the pattern checks/ci_run_time.py uses), takes the median
seconds per suite from checks/run_parallel.py's timed lines, and rewrites the weights file
only where a suite actually moved. Run by .github/workflows/shard-weights.yml after a
successful run on `main`, which opens a pull request when this file changes; nothing here
opens or pushes anything itself.

Guard rails, so one bad run cannot unbalance the shards:
- a weight may move at most CAP (2x) per refresh, up or down;
- suites the log does not mention keep their old weight (a partial log drops nothing);
- checks/shard_weights_pinned.json stays hand-owned and wins over every measurement.

Standard library only; `gh` does the GitHub call.
"""
import argparse
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_parallel  # noqa: E402

CAP = 2.0


def merge_weights(old, measured, pinned, cap=CAP):
    """Old weights updated by one run's medians. Pinned weights win last, exactly."""
    out = dict(old)
    for label, secs in measured.items():
        if label in old:
            lo, hi = old[label] / cap, old[label] * cap
            out[label] = round(min(max(secs, lo), hi), 1)
        else:
            out[label] = round(secs, 1)
    out.update(pinned)
    return dict(sorted(out.items()))


def gh(args):
    p = subprocess.run(['gh'] + args, capture_output=True, text=True, encoding='utf-8',
                       errors='replace')
    if p.returncode != 0:
        raise RuntimeError('gh %s failed: %s' % (' '.join(args[:3]), p.stderr.strip()[:300]))
    return p.stdout


def fetch_log(repo, run_id, runner=gh):
    return runner(['run', 'view', str(run_id), '--repo', repo, '--log'])


def main(argv=None, runner=gh):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument('--run-id', help='finished `tests` run to read (needs --repo)')
    src.add_argument('--log-file', help='read timings from this log file instead of GitHub')
    ap.add_argument('--repo', help='owner/name (required with --run-id)')
    ap.add_argument('--weights', default=os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                      'shard_weights.json'),
                    help='weights file to refresh (default: checks/shard_weights.json)')
    ap.add_argument('--cap', type=float, default=CAP,
                    help='most one weight may move per refresh, as a multiple (default: %(default)s)')
    ap.add_argument('--dry-run', action='store_true', help='print the changes; write nothing')
    args = ap.parse_args(argv)
    if args.run_id and not args.repo:
        ap.error('--run-id needs --repo')
    try:
        if args.log_file:
            with open(args.log_file, encoding='utf-8', errors='replace') as f:
                log_text = f.read()
        else:
            log_text = fetch_log(args.repo, args.run_id, runner)
    except (OSError, RuntimeError) as e:      # a missing log must not fail CI or touch the file
        print('::notice::could not read the run log, weights unchanged: %s' % e)
        return 0
    measured = run_parallel.weights_from_logs([log_text])
    if not measured:
        print('[shard-weights] no timed suites in the log; %s unchanged' % args.weights)
        return 0
    old = run_parallel.load_weights(args.weights) or {}
    new = merge_weights(old, measured, run_parallel.load_pinned(args.weights), args.cap)
    changed = sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))
    if not changed:
        print('[shard-weights] weights already match the log; %s unchanged' % args.weights)
        return 0
    for k in changed:
        print('[shard-weights] %s: %s -> %s' % (k, old.get(k, 'new'), new[k]))
    if args.dry_run:
        print('[shard-weights] dry run: %d weight(s) would change' % len(changed))
        return 0
    with open(args.weights, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(new, f, indent=1)
        f.write('\n')
    print('[shard-weights] wrote %d weights (%d changed) to %s' % (len(new), len(changed), args.weights))
    return 0


if __name__ == '__main__':
    sys.exit(main())
