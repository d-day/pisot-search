#!/usr/bin/env python3
"""Minimal template for a multi-node work-list job using cluster/job_helpers.py.

Local dry test:
  python3 analysis/examples/work_list_example/run_item.py \
      <(echo '{"cell": "B14.1.7", "a1_lo": 42, "a1_hi": 45}') /tmp/item_out 2
"""
import concurrent.futures
import os
import sys

REPO = os.environ.get('PISOT_CODE') or os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(REPO, 'cluster'))
from job_helpers import ProgressReporter, StopFlag, WorkItem, append_jsonl  # noqa: E402


def check_one_a1(cell, a1):
    """Replace this placeholder with your mathematical check for one A_1 value."""
    return {'cell': cell, 'a1': a1, 'status': 'example'}


def main():
    if len(sys.argv) < 3:
        sys.exit('usage: run_item.py <item.json> <item_out_dir> [workers]')
    workers = int(sys.argv[3]) if len(sys.argv) > 3 else None
    item = WorkItem.from_args(sys.argv[1], sys.argv[2], workers=workers)
    stop = StopFlag()

    cell = item.payload['cell']
    values = list(range(int(item.payload['a1_lo']), int(item.payload['a1_hi']) + 1))
    reporter = ProgressReporter(len(values), interval_sec=60.0, label=item.item_id or cell)
    rows_path = os.path.join(item.out_dir, 'rows.jsonl')
    done = 0

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, item.workers)) as pool:
        for res in pool.map(lambda a1: check_one_a1(cell, a1), values):
            stop.exit_if_stopped()
            append_jsonl(rows_path, res)
            done += 1
            reporter.maybe_log(done)

    reporter.maybe_log(done, force=True)
    item.complete({'cell': cell, 'checked': done})


if __name__ == '__main__':
    main()
