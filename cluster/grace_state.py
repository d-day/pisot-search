"""The grace period's countdown, as a small file other programs can read.

`cluster/node/wind_down.py` writes `$DATA/grace_until` while a node that ran out of work waits to
power itself off. The status feed (`watch_status.py`), the job loop's report (`job_loop.py`) and so the
orchestrator, `job.py status`, the placement code and the dashboard read it to show `grace`.

The file holds one JSON object:

  {"until": 1767000000, "stay": false}    counting down; the node powers off at `until` (epoch seconds)
  {"until": null,       "stay": true}     the countdown is paused by a `stay_up` file: no deadline

A file left behind by a crash or a power cut must never read as a grace period, so `read` ignores a
deadline that has passed and run.sh removes the file at every start.
"""
import json
import os
import time

NAME = 'grace_until'
MAX_AHEAD_SEC = 6 * 3600    # a deadline further away than this is not a grace period this code made
STAY_MAX_AGE_SEC = 120      # a paused countdown is rewritten every POLL_SEC (15 s); older is a leftover


def write(path, until=None, stay=False):
    """Atomically record the countdown. Never raises: the file is for display, the countdown is the truth."""
    if not path:
        return
    try:
        tmp = path + '.tmp'
        with open(tmp, 'w') as f:
            json.dump({'until': int(until) if until is not None else None, 'stay': bool(stay)}, f)
        os.replace(tmp, path)
    except OSError:
        pass


def clear(path):
    if not path:
        return
    try:
        os.remove(path)
    except OSError:
        pass


def read(path, now=None):
    """(until, stay) for a live countdown, else (None, False).
    `until` is epoch seconds and still in the future; `stay` is True while a stay_up file pauses it."""
    if not path:
        return None, False
    now = time.time() if now is None else now
    try:
        with open(path) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None, False
    if not isinstance(d, dict):
        return None, False
    if d.get('stay') is True:
        # wind_down.py rewrites the file while it waits, so an old one is a leftover, not a paused node
        try:
            fresh = now - os.path.getmtime(path) <= STAY_MAX_AGE_SEC
        except OSError:
            fresh = False
        return (None, True) if fresh else (None, False)
    until = d.get('until')
    if isinstance(until, bool) or not isinstance(until, (int, float)):
        return None, False
    if until <= now or until - now > MAX_AHEAD_SEC:
        return None, False
    return int(until), False
