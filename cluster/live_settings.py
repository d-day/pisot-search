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

Most settings are read while the node runs. A few (AT_JOB_START: workers, window, sharing, the S3 library) are read
when the job loop starts a job: it hands them to run.sh as if the node's own node.env held them, so
a job already running keeps what it started with and the next job gets the new value. A job's own setting wins.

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


BUDGET = 'PISOT_BUDGET_USD'
# name -> (kind, low, high, what it is). `int` and `flag` take a whole number in the range; a flag is 0 or 1. Code and what
# the search excludes are not here, on purpose, and the only money setting is the per-node cap BUDGET
# (docs/LIVE_SETTINGS.md, "What is not here").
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
    # A money cap, whole dollars. The top is gcp_budget_guard.HARD_ACCOUNT_CEILING_USD (test_live_settings). It changes no
    # search exclusion. Read by the budget guard on the node, by auto-wake (ops/wake.py) and by the orchestrator.
    BUDGET: ('int', 1, 250, 'dollars one node may spend (the budget guard stops it at 95%)'),
    # Phase 2, the performance knobs. They take effect when the next job starts (AT_JOB_START below). None of them
    # changes which cells are searched or what is excluded; they change how fast and how the work is shared.
    # run.sh bounds: the window is 1 to 128 (as for a test run's PISOT_TEST_WINDOW), sharing is 0 to 600 s.
    'PISOT_WORKERS': ('int', 1, 128, 'search workers per job (the cores it uses); a job that names its own count wins'),
    'PISOT_WINDOW': ('int', 1, 128, 'cells a node claims ahead; without it, workers plus 2'),
    # Two sharing timers, because there are two ways a job shares its long pieces: worker.py's own (PISOT_SHARE_LONG_SEC)
    # and the piece queue's (PISOT_PIECE_QUEUE_SHARE_SEC), which a shared proof job uses by default.
    'PISOT_SHARE_LONG_SEC': ('int', 0, 600, 'seconds before a long piece is split for idle cores (0 = never)'),
    'PISOT_PIECE_QUEUE_SHARE_SEC': ('int', 0, 600, 'the same timer for a job that uses the piece queue'),
    'PISOT_AWS_LIB': ('flag', 0, 1, '1: S3 calls run inside the worker with the pinned library; 0: one aws command per call'),
}
# Not here: PISOT_ASTRA_WALK. Switching the walk engine needs the queue drained and clean local progress on every node
# (docs/ASTRA_WALK_FAST.md, "One walk per queue"); a live value would switch each node at its own next job.
# The settings read when a job starts, not while it runs: the job loop passes them to run.sh with the job.
AT_JOB_START = frozenset(('PISOT_WORKERS', 'PISOT_WINDOW', 'PISOT_SHARE_LONG_SEC', 'PISOT_PIECE_QUEUE_SHARE_SEC', 'PISOT_AWS_LIB'))
# Only in a node's own file: nodes have 2 to 32 cores, so one fleet-wide worker count would be wrong for most of them.
NODE_ONLY = frozenset(('PISOT_WORKERS',))
# What a test job can set that replaces the live value inside run.sh (a test run's own choice wins).
TEST_OVERRIDES = {
    'PISOT_WINDOW': ('PISOT_TEST_WINDOW',),
    'PISOT_SHARE_LONG_SEC': ('PISOT_TEST_SHARE_LONG_SEC', 'PISOT_TEST_FLOWLINE_ENABLED'),
    'PISOT_PIECE_QUEUE_SHARE_SEC': ('PISOT_TEST_PIECE_QUEUE_SHARE_SEC', 'PISOT_TEST_FLOWLINE_ENABLED'),
    'PISOT_AWS_LIB': ('PISOT_TEST_AWS_LIB',),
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


def describe(name):
    """The allowed values of a setting, for the list in an error: '45-480' or '0-1'."""
    _, lo, hi, _ = SCHEMA[name]
    return f'{lo}-{hi}'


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
        for name in sorted(NODE_ONLY & set(got) if label == 'fleet' else ()):     # one count for every node is wrong for most
            del values[name], source[name]
            errors[f'fleet:{name}'] = 'only for one node (set it with --node)'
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


def live_budgets(store, nodes, env=None):
    """For readers that are not the node (auto-wake, the orchestrator), which ask the bucket itself.
    ({node: dollars}, {node: why}): the live PISOT_BUDGET_USD of the nodes that have one, and for the nodes whose
    objects could not be read, why. For a node in neither, and for an unread one, the caller keeps its cluster
    file's value. `store` is a jobs.JobStore (live_read)."""
    got, unread = {}, {}
    if not usable(env) or not nodes:
        return got, unread
    try:
        fleet, _ = store.live_read(FLEET)
    except Exception as e:      # any failure to read means "cannot tell", never "nothing set"
        return got, {node: f'{type(e).__name__}: {str(e)[:120]}' for node in nodes}
    for node in nodes:
        try:
            mine, _ = store.live_read(node_object(node))
        except Exception as e:      # its own file may override the fleet's, so the fleet's is not used either
            unread[node] = f'{type(e).__name__}: {str(e)[:120]}'
            continue
        value = merge(fleet, mine)[0].get(BUDGET)
        if value is not None:
            got[node] = float(value)
    return got, unread


def start_env(env=None, path=None, now=None):
    """{name: text} of the live values a job starting now should get, for the job loop to merge into its environment.
    Only AT_JOB_START settings."""
    got = {}
    for name in sorted(AT_JOB_START):
        value = get(name, env=env, path=path, now=now)
        if value is not None:
            got[name] = value
    return got


def overridden(name, env):
    """Does the job's own environment hold a setting that replaces the live `name` inside run.sh (a test run's choice)?"""
    return any(str(env.get(other, '')).strip() != '' for other in TEST_OVERRIDES.get(name, ()))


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
