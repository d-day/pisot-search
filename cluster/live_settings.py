#!/usr/bin/env python3
"""Live settings: a few node settings that are changed from the job list's bucket, with no node touched.

The job loop (cluster/node/job_loop.py) reads two small files from S3 every `LIVE_SEC` seconds:

    queue/jobs/live/fleet.json          for every node
    queue/jobs/live/node-<name>.json    for one node, wins over fleet.json

Each looks like {"v": 1, "settings": {"PISOT_IDLE_GRACE_SEC": 180}, "ts": 1767000000, "by": "...", "note": "..."}.
Only the names in SCHEMA are accepted, each with its range. A value that is not valid is left out and said so in
the log; the rest are kept. What applies is written to `$PISOT_DATA/live_settings.json`, and the code that uses a
setting asks `get()` or `effective()` when it needs the value. That file holds no secrets and no S3 address.

Nothing changes when there is no object, when this node's code is older, or when the file is older than
`MAX_AGE_SEC` (S3 unreadable for that long: the node's own node.env applies again). A test run (the overlay
`PISOT_TEST_OVERLAY` is set) and a node with `PISOT_LIVE_SETTINGS=0` never use it.

Used from a shell script (run.sh):  python3 cluster/live_settings.py get PISOT_IDLE_GRACE_SEC
  prints the live value, or nothing when none applies. `show` prints everything that applies.
Run `python3 cluster/live_settings.py --help` for the rest. Docs: docs/LIVE_SETTINGS.md.
"""
import json
import os
import re
import sys
import time

NAME = 'live_settings.json'
VERSION = 1
LIVE_SEC = 10               # how often the job loop reads the two files
MAX_AGE_SEC = 900           # a local file older than this is ignored: S3 has been unreadable for a quarter of an hour
FLEET = 'fleet'             # the object names under queue/jobs/live/ (JobStore.live_read)


def node_object(node):
    return f'node-{node}'


# name -> (kind, low, high, what it is). `int` and `flag` take a whole number in the range; a flag is 0 or 1.
# Money, code and what the search excludes are not here, on purpose (docs/LIVE_SETTINGS.md, "What is not here").
SCHEMA = {
    # Seconds an out-of-work node waits before it powers off. At least 45, so the job loop's own waits fit inside:
    # a crashed job is offered again after crash_wait (30 s) plus up to one poll (5 s), a gave-way job after
    # job_loop.RETRY_WAIT_SEC (20 s). At most 480, so the budget guard's idle backstop (the grace in minutes plus 10)
    # can never cut a live grace short (test_live_settings).
    'PISOT_IDLE_GRACE_SEC': ('int', 45, 480, 'seconds an out-of-work node waits before it powers off'),
    'PISOT_JOBS_STAY_FOR_HELD_MIN': ('int', 0, 120, 'minutes an idle node stays up when other nodes hold the rest of a job'),
    'PISOT_DISK_WARN_PCT': ('int', 1, 50, 'a notice when the data disk has less than this percentage free'),
    'PISOT_STATUS_FULL_SEC': ('int', 10, 60, 'seconds between full status uploads to the dashboard feed'),
    'PISOT_BARK_TTL_SEC': ('int', 0, 600, 'seconds before a non-urgent Bark notice is deleted (0 keeps all)'),
}
# Not here: PISOT_STARTUP_BENCH and PISOT_UP_PUSH. Both are read once at boot, before the job loop has read S3, and a
# machine that was off has a local file older than MAX_AGE_SEC by then, so a live value could never reach them.


def parse_value(name, raw):
    """(True, normalized int) or (False, why). `raw` is what JSON gave: a whole number, or its digits as text."""
    spec = SCHEMA.get(name)
    if spec is None:
        return False, 'not a live setting'
    kind, lo, hi, _ = spec
    if isinstance(raw, bool):
        return False, 'must be a whole number'
    if isinstance(raw, str) and re.fullmatch(r'[0-9]{1,9}', raw.strip(), re.ASCII):    # ASCII digits only: '²'.isdigit() is true
        raw = int(raw.strip())
    if isinstance(raw, float) and raw.is_integer():
        raw = int(raw)
    if not isinstance(raw, int):
        return False, 'must be a whole number'
    if not lo <= raw <= hi:
        return False, f'must be {lo} to {hi}' if kind == 'int' else 'must be 0 or 1'
    return True, raw


def validate(doc):
    """({name: value}, {name: why not}) for one object read from S3. A document that is not a settings
    document gives no values and one error under the name '*'."""
    if not isinstance(doc, dict) or doc.get('v') != VERSION or not isinstance(doc.get('settings'), dict):
        return {}, {'*': f'not a settings document (v {VERSION} with a "settings" object)'}
    values, errors = {}, {}
    for name, raw in sorted(doc['settings'].items()):
        try:
            ok, got = parse_value(str(name), raw)
        except (ValueError, TypeError, OverflowError) as e:     # never let one odd value cost the others
            ok, got = False, f'cannot be read ({type(e).__name__})'
        if ok:
            values[str(name)] = got
        else:
            errors[str(name)] = got
    return values, errors


def merge(fleet_doc, node_doc):
    """(values, source, errors): the fleet's values, then the node's over them. source: name -> 'fleet' or 'node'.
    A missing document (None) is just absent."""
    values, source, errors = {}, {}, {}
    for label, doc in (('fleet', fleet_doc), ('node', node_doc)):
        if doc is None:
            continue
        got, bad = validate(doc)
        for name, value in got.items():
            values[name], source[name] = value, label
        for name, why in bad.items():
            errors[f'{label}:{name}'] = why
    return values, source, errors


def state(values, source, errors, etags, now=None):
    return {'v': VERSION, 'fetched_ts': int(time.time() if now is None else now), 'values': values,
            'source': source, 'errors': errors, 'etags': etags}


def write_local(path, st):
    """Atomically. Best effort: a full disk leaves the old file, which then ages out."""
    tmp = f'{path}.{os.getpid()}.new'
    try:
        with open(tmp, 'w') as f:
            json.dump(st, f, sort_keys=True)
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


def default_path(env=None):
    env = os.environ if env is None else env
    return os.path.join(env.get('PISOT_DATA') or '/var/lib/pisot/data', NAME)


def usable(env=None):
    """False on a node that opted out and in a test run: neither takes live settings."""
    env = os.environ if env is None else env
    return env.get('PISOT_LIVE_SETTINGS', '1') != '0' and not env.get('PISOT_TEST_OVERLAY')


def read_local(path=None, env=None, now=None):
    """The local state if it is fresh and well formed, else None."""
    if not usable(env):
        return None
    try:
        with open(path or default_path(env)) as f:
            st = json.load(f)
        age = (time.time() if now is None else now) - float(st['fetched_ts'])
        if st.get('v') != VERSION or not isinstance(st.get('values'), dict) or not -60 <= age <= MAX_AGE_SEC:
            return None
        return st
    except (OSError, ValueError, KeyError, TypeError):
        return None


def get(name, env=None, path=None, now=None):
    """The live value of `name` as text, or None when none applies (then the caller uses node.env or its default).
    The value is checked again here, so a file edited by hand cannot give a value out of range."""
    st = read_local(path, env, now)
    if st is None or name not in st['values']:
        return None
    ok, got = parse_value(name, st['values'][name])
    return str(got) if ok else None


def effective(name, default, env=None, path=None, now=None):
    """The live value, else the node's own setting, else `default`: always text."""
    env = os.environ if env is None else env
    live = get(name, env=env, path=path, now=now)
    if live is not None:
        return live
    own = env.get(name)
    return str(default) if own is None or own == '' else str(own)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ('-h', '--help'):
        print(__doc__)
        return 0
    cmd = argv[0]
    if cmd == 'get' and len(argv) == 2:
        got = get(argv[1])
        if got is not None:
            print(got)
        return 0
    if cmd == 'show' and len(argv) == 1:
        st = read_local()
        if st is None:
            print('no live settings apply on this node')
        else:
            for name, value in sorted(st['values'].items()):
                print(f'{name}={value}  ({st["source"].get(name, "?")})')
            for name, why in sorted(st.get('errors', {}).items()):
                print(f'refused {name}: {why}')
        return 0
    print('usage: live_settings.py get NAME | show', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
