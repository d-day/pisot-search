#!/usr/bin/env python3
"""The shared job list: what a job is, and where jobs are kept in S3.

A job says what to search and whether it counts toward the proof, or names other work
that is never proof work: a program from a commit (cluster/node/program_job.py), a folder
of certificates to check or recheck, or a running program to watch. Nodes with
PISOT_JOBS set take jobs from the list (cluster/node/job_loop.py); people add and
stop them with cluster/ops/job.py. See docs/JOBS.md.

Layout under PISOT_JOBS, e.g. s3://<bucket>/queue/jobs:
  spec/<job id>.json      the job and its state: on, stopped or done
  claims/<job id>.json    the one node that owns a job with "shared": false
  nodes/<node>.json       what each node was doing when it last wrote
A test job's cells are in <parent of PISOT_JOBS>/test-runs/<job id>, never in a
proof queue. The run folders nodes copy there are in results/<node>/ below it. A proof job names its proof queue itself.
"""
import datetime
import json
import math
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'node'))
import run_about  # noqa: E402
import s3_queue  # noqa: E402
import table_pool  # noqa: E402
from s3_queue import S3Transient, S3WorkQueue  # noqa: E402

STATES = ('on', 'stopped', 'done')
CAPS = ('none', 'claimed', 'certified', 'weaker', 'large')
ID_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}')
LABEL_RE = re.compile(r'[A-Za-z0-9._-]{1,24}')
TABLE_RE = re.compile(r'[A-Za-z0-9._-]{3,255}')     # a DynamoDB table name
COMMIT_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,99}')
PIN_RE = re.compile(r'[0-9a-f]{40}')       # a pinned job names its code by the full commit id, never a branch
QUEUE_RE = re.compile(r's3://[A-Za-z0-9.-]+(/[A-Za-z0-9._-]+)+')
PATH_RE = re.compile(r'[A-Za-z0-9_][A-Za-z0-9._-]*(/[A-Za-z0-9_][A-Za-z0-9._-]*)*')
ENUM_Q_RE = re.compile(r'ENUM_Q_[A-Z0-9_]{1,40}')
CELL_RE = re.compile(r'([AB])([1-9][0-9]?)\.([01])\.([1-9][0-9]?)')
MAX_CELLS = 400
T_LIMIT = 20
# A program job's private input: a gzip tar named by the SHA-256 of its bytes (docs/JOBS.md, "Bundles").
BUNDLE_RE = re.compile(r'[0-9a-f]{64}')
MAX_BUNDLE_BYTES = 500 * 1024 * 1024
PIP_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,60}==[A-Za-z0-9][A-Za-z0-9.+!_-]{0,30}')
MAX_ARGS = 64
CERTS_RE = re.compile(r'(/|~/)[A-Za-z0-9._/-]{1,300}')      # a folder on the node
RECHECK_RE = re.compile(r'[A-Za-z0-9._-][A-Za-z0-9._/-]{0,300}')     # under $DATA/recheck_inputs
MAX_WORKERS = 4096
MAX_BUDGET = 30         # dollars, as for test.sh --budget
MAX_SNAPSHOT_MIN = 1440   # a snapshot of the run folder at least once a day
# Work that is no search: the job names a program instead of lines.
NO_SEARCH = ('program',)
# Legacy v:1 one-machine job kinds (certs, recheck) were retired (#818) in favour of program presets.
ON_ONE_MACHINE = ()
# Test settings a job may carry (test.sh's --set), with the values allowed and the kind of
# work that reads them. A list, not a pattern: a job must not be able to set the names that
# keep test work apart, such as PISOT_TEST_QUEUE.
_WHOLE, _WHOLE_1 = r'[0-9]{1,15}', r'[1-9][0-9]{0,14}'
SETTINGS = {
    'PISOT_TEST_CERTCHECK_MODE': ('fast|exact|both', 'program'),
    'PISOT_TEST_RECHECK_SHA256': ('[0-9a-f]{64}', 'program'),
    'PISOT_TEST_LEASE_TTL': ('[1-9][0-9]{0,5}', 'search'),
    # Faults for a test run (muse-resume/pipeline/fault_hooks.py): kill the worker once, and make one cell fail.
    'PISOT_TEST_CRASH_AFTER_SEC': ('([1-9][0-9]{0,2}|[12][0-9]{3}|3[0-5][0-9]{2}|3600)', 'search'),
    'PISOT_TEST_FAIL_CELL': ('[AB][1-9][0-9]?\\.[01]\\.[1-9][0-9]?', 'search'),
    # The node updates its own code once, this many seconds into a pinned job (cluster/node/job_loop.py).
    'PISOT_TEST_UPDATE_UNDER_JOB_SEC': ('([1-9][0-9]{0,2}|[12][0-9]{3}|3[0-5][0-9]{2}|3600)', 'search'),
    'PISOT_TEST_AWS_LIB': ('[01]', 'search'),
    'PISOT_TEST_WINDOW': ('([1-9]|[1-9][0-9]|1[01][0-9]|12[0-8])', 'search'),
    'PISOT_TEST_STARTUP_BENCH': ('[01]', 'search'),
    # Pieces running this many seconds are split for idle cores of the same node; 0 is off (worker.py share_long_sec).
    'PISOT_TEST_SHARE_LONG_SEC': ('(([0-9]|[1-9][0-9]|[1-5][0-9]{2})(\\.[0-9]{1,3})?|600)', 'search'),
    # Flowline 1/4: in-memory fan-out of a stopped piece's last child (0..16) and low-water look-ahead split (0..128).
    'PISOT_TEST_SHARE_FANOUT': ('[0-9]|1[0-6]', 'search'),
    'PISOT_TEST_SHARE_LOW_WATER': ('([0-9]|[1-9][0-9]|1[01][0-9]|12[0-8])', 'search'),
    # Flowline 2/4: decouple enum_q from filter_lines and check Q lines in parallel chunks.
    'PISOT_TEST_DECOUPLE_CHECK': ('[01]', 'search'),
    'PISOT_TEST_CHECK_CHUNK_LINES': ('([1-9][0-9]{0,4}|100000)', 'search'),
    # Flowline 3/4: biased _split_spec cut point (10..90%, default 50) and geometric initial E2 chunks (0|1).
    'PISOT_TEST_SPLIT_BIAS_PCT': ('([1-8][0-9]|90)', 'search'),
    'PISOT_TEST_INIT_E2_GEO': ('[01]', 'search'),
    # Umbrella flag: enables the binary / non-sweep Flowline defaults (cluster/node/run.sh); 0 is off.
    'PISOT_TEST_FLOWLINE_ENABLED': ('[01]', 'search'),
    # Scheduling and splitting test settings (worker.py / q_search.py / claim_order.py).
    'PISOT_TEST_CLAIM_ORDER': ('list|longest|balanced|random', 'search'),
    'PISOT_TEST_SPLIT_DEPTH': ('[0-9]{1,2}', 'search'),
    'PISOT_TEST_LAZY_CLAIM': ('[01]', 'search'),
    # 0: neither A1 nor B0 uses the shared A1B0 Q-cache in place of enumerating (muse-resume/pipeline/qcache_reuse.py).
    'PISOT_TEST_QCACHE_REUSE': ('[01]', 'search'),
    # The piece queue (muse-resume/pipeline/piece_worker.py, cluster/piece_queue_dynamo.py). The worker
    # refuses it outside a shared test run and checks the ranges before anything starts.
    'PISOT_TEST_PIECE_QUEUE': ('dynamo|0', 'search'),
    # The ranges piece_worker.settings() accepts: a worker refuses anything else, an hour into a job.
    'PISOT_TEST_PIECE_QUEUE_LEASE_SEC': ('(6[0-9]|[7-9][0-9]|[1-9][0-9]{2}|[12][0-9]{3}|3[0-5][0-9]{2}|3600)', 'search'),
    'PISOT_TEST_PIECE_QUEUE_SPILL_BYTES': ('([0-9]{1,5}|[12][0-9]{5}|3[0-4][0-9]{4}|350000)', 'search'),
    'PISOT_TEST_PIECE_QUEUE_SHARE_SEC': ('(([0-9]|[1-9][0-9]|[1-5][0-9]{2})(\\.[0-9]{1,3})?|600)', 'search'),
    'PISOT_TEST_PIECE_QUEUE_SPLIT_DEPTH': ('[0-9]{1,2}', 'search'),
    'PISOT_TEST_PIECE_QUEUE_BURST_SEC': ('([1-9][0-9]?|[12][0-9]{2}|300)', 'search'),
    'PISOT_TEST_PIECE_QUEUE_PROACTIVE_SPLIT': ('[01]', 'search'),
    'PISOT_TEST_PIECE_QUEUE_FANOUT': ('[0-9]|1[0-6]', 'search'),
    'PISOT_TEST_PIECE_QUEUE_TABLE_UNITS': ('([1-9][0-9]?|[1-6][0-9]{2}|700)', 'search'),
    'PISOT_TEST_PIECE_QUEUE_IO_WORKERS': ('([1-9]|1[0-6])', 'search'),
    'PISOT_TEST_PIECE_QUEUE_TABLE_REFRESH_PACED_SEC': ('(([0-9]|[12][0-9])(\\.[0-9]{1,3})?|30)', 'search'),
    # Which rows of the survivor file to check: easy or hard ones of a .csv.gz file, and part i of n (check_run.py).
    'PISOT_TEST_SURVIVORS_TIER': ('all|easy|hard', 'program'),
    'PISOT_TEST_SURVIVORS_PART': ('[1-9][0-9]?/[1-9][0-9]?', 'program'),
    'PISOT_TEST_BB': ('python|c', 'program'),
    'PISOT_TEST_BB_THREADS': ('[1-9][0-9]{0,3}', 'program'),
    # Astra's walk in analysis/astra/verify_fast.py (integers, the same answers) instead of verify.py; check_run.py.
    'PISOT_TEST_WALK': ('python|fast', 'program'),
    # One record per walk call in each survivor's line (analysis/astra/walk_trace.py), to compare two walk engines.
    'PISOT_TEST_WALK_TRACE': ('[01]', 'program'),
    'PISOT_TEST_FIRST_HIT': ('[01]', 'program'),
    'PISOT_TEST_PROFILE': ('[01]', 'program'),
    'PISOT_TEST_MAX_NODES': (_WHOLE_1, 'program'),
    'PISOT_TEST_LATE_CAP': (_WHOLE_1, 'program'),
    'PISOT_TEST_WALK_CAP_A': (_WHOLE, 'program'),
    'PISOT_TEST_WALK_CAP_B': (_WHOLE, 'program'),
}
DISK_MAX_GB = 100000
MEMORY_MAX_GB = 4096
DISK_HEADROOM = 1.2     # a node should have this times the job's estimate free (docs/JOBS.md, "Disk size")

# Everything a job may contain, with the value used when it is left out.
DEFAULTS = {
    'v': 1, 'id': None, 'state': 'on', 'proof': False, 't_min': None, 't_max': None,
    'caps_mode': 'certified', 'sub_timeout': 120, 'priority': 0, 'nodes': [],
    'shared': True, 'queue': '', 'kind': '', 'by': '', 'searcher': '', 'verifier': '',
    'survivors': '', 'per_cell': 0,
    'cells': [],     # only these cells of t_min..t_max, as "B13.1.7"; empty for all of them
    'enum_q': {}, 'created_ts': 0, 'started_ts': 0, 'note': '',
    'about': {},     # what, learn, series: run_about.py
    # A program job: the program (a path in the commit) and its arguments, the commit
    # or branch it comes from, the folder to run it in and pinned packages.
    'program': [], 'code': '', 'workdir': '', 'pip': [], 's3_read': False,
    # The commit the job's own code (run.sh, the worker, enum_q) comes from: a node makes a checkout of it
    # (cluster/node/job_code.sh) and runs the job there, so a later update of the node's own code cannot
    # reach a job that stops and starts again. Empty: the node's own code, as before. Test jobs only.
    'pin': '',
    # A program job's private input: the SHA-256 of a tar.gz kept in S3 under the job's own test-runs folder.
    # The node's runner fetches it with the node's own access, checks the hash and hands the program the
    # unpacked folder as {bundle}. For code that must not be in this public repository.
    'bundle': '',
    # A work-list job: a program job that many nodes do together, one item at a time
    # (docs/WORK_LIST_JOBS.md). `items` is a JSON-lines file in the work folder of the commit,
    # `lease_s` how long a node may hold an item without renewing it, `item_concurrency` how many
    # items one node runs at once (default 1). The job is then shared.
    # `split_depth` how many times an item may be split into child items by its program (0, the default,
    # means never); `list_results` 's3' sends a result over 50 KB to S3 (otherwise it must fit a table record).
    'items': '', 'lease_s': 900, 'item_concurrency': 1, 'split_depth': 0, 'list_results': '',
    # `items_gen` is `items` made on every node by a script of the commit (its path and arguments), for a list
    # that is too big or too changeable to commit: the nodes run it on the same commit and get the same list.
    'items_gen': [],
    # Rough GB of disk the job adds on a node (its output, checkpoints and scratch files),
    # not counting the system and the code. 0 means nobody said.
    'disk_gb': 0,
    # The least memory (GB) a node must have to take the job; 0 means no requirement. A node that does not
    # report its memory does not take a job that states one (docs/JOBS.md, "Memory").
    'memory_gb': 0,
    # Run on the node that ran this earlier job, so large local data stays on that machine.
    'same_node_as': '',
    # Work on one machine's own files (docs/JOBS.md, "Certificates and rechecks").
    'certs': '',        # a folder of certificates for the Rust checker
    'recheck': '',      # a folder under $DATA/recheck_inputs for the exact checker
    'watch': '',        # systemd unit pattern of a program to show, never to touch
    'watch_log': '',    # that program's log, for a [done/total] count
    'workers': 0,       # 0: the node's own number
    'settings': {},     # test settings, from SETTINGS
    'budget_usd': 0,    # what one node may spend on it per start; 0: only the node's own cap
    'copy': False,      # copy each node's run folder to S3 when it ends or stops
    # The piece-queue table pool (cluster/table_pool.py, docs/PIECE_QUEUE.md). `expedite`: may heat the second
    # table instead of waiting for the hot one (it also means --prefer fastest). `table`: '' (the node's own
    # setting, as before), 'auto' (the pool picks one) or a table name. Both are written only when given.
    'expedite': False, 'table': '',
    'snapshot_min': 0,  # with copy: also copy it every this many minutes while it runs (0: only at the end)
}


class BadJob(ValueError):
    pass


def cell_key(text):
    """("B", 13, 1, 7) for "B13.1.7": case, t, delta, L. BadJob if it is not a cell."""
    m = CELL_RE.fullmatch(text) if isinstance(text, str) else None
    if not m or not 2 <= int(m.group(4)) <= 60:
        raise BadJob(f'{text!r} is not a cell: write CASE T.DELTA.L, like B13.1.7 '
                     '(case B, t=13, delta 1, L=7; L is 2 to 60)')
    return m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))


def _int(job, name, lo, hi):
    v = job[name]
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise BadJob(f'{name} must be a whole number from {lo} to {hi}, not {v!r}')


def work_of(job):
    """What kind of work the job is: 'program' or 'search'."""
    return 'program' if job['program'] else 'search'


def report_for_attempt(job, report, attempt=None):
    """Use the reported attempt when available, with a time check for older nodes."""
    started = job.get('started_ts', 0)
    if attempt is not None:
        return attempt == started
    return report.get('ts', started) >= started


def reported_running(job, report):
    return report.get('job') == job['id'] and report_for_attempt(job, report, report.get('job_started_ts'))


def reported_refusal(job, report):
    """The reason this node won't run this attempt, if one is recorded."""
    jid = job['id']
    why = (report.get('given_up') or {}).get(jid)
    attempt = (report.get('given_up_attempts') or {}).get(jid)
    if why and report_for_attempt(job, report, attempt):
        return why
    if report_for_attempt(job, report):
        return (report.get('refused') or {}).get(jid)
    return None


def job_scope(store, job, reports):
    """Read the owner and same-node restriction for a placement decision."""
    owner_of = getattr(store, 'owner', None)
    nodes_of = getattr(store, 'job_nodes', None)
    owner = owner_of(job['id']) if job.get('shared') is False and owner_of else None
    ref = job.get('same_node_as')
    affinity = nodes_of(ref, reports=reports) if ref and nodes_of else ([] if ref else None)
    return owner, affinity


def node_scope_reason(job, node, owner, affinity):
    if job.get('nodes') and node not in job['nodes']:
        return 'the job is limited to other nodes'
    if owner and node != owner:
        return f'owned by {owner} (its local files are there)'
    if affinity is not None and node not in affinity:
        ref = job['same_node_as']
        return (f'needs the node that ran {ref} ({", ".join(affinity)})' if affinity
                else f'waiting for {ref} to run on a node first')
    return None


def refusal_status(reason):
    """Public category for a refusal. Never put raw node errors in public feeds or alerts."""
    if reason.startswith('its budget of '):
        return 'budget exhausted'
    if reason.startswith(('its settings were refused', 'unknown field')):
        return 'settings refused'
    return 'failed'


def check(raw):
    """The job with defaults filled in, or BadJob. Both the command that writes a
    job and the node that reads it call this, so a hand-edited or damaged object
    cannot start anything the command would have refused."""
    if not isinstance(raw, dict):
        raise BadJob('a job must be a JSON object')
    extra = sorted(set(raw) - set(DEFAULTS))
    if extra:
        raise BadJob(f'unknown field(s): {", ".join(extra)}')
    job = dict(DEFAULTS, **raw)
    if job['v'] != 1:
        raise BadJob(f'job format {job["v"]!r} is not known here')
    if not isinstance(job['id'], str) or not ID_RE.fullmatch(job['id']):
        raise BadJob(f'id {job["id"]!r}: use 1-64 letters, digits, . _ or -, '
                     'starting with a letter or digit')
    if job['state'] not in STATES:
        raise BadJob(f'state must be one of {", ".join(STATES)}')
    for name in ('proof', 'shared'):
        if not isinstance(job[name], bool):
            raise BadJob(f'{name} must be true or false')
    for name in ('certs', 'recheck', 'watch', 'watch_log'):
        if not isinstance(job[name], str):
            raise BadJob(f'{name} must be text')
    if job['watch'] or job['watch_log']:
        raise BadJob("watch (--watch-unit / --watch-log) was removed (#818): "
                     "start all work inside the harness with 'job.py start <id> --program ... --code ...'")
    legacy = any(job[k] for k in ('certs', 'recheck', 'survivors'))
    if legacy and job['state'] == 'on':
        raise BadJob("legacy certs/recheck/survivors job specs were removed (#818): "
                     "submit via 'job.py start <id> --certs|--recheck|--survivors ...' (runs as a program preset)")
    historical_legacy = legacy and job['state'] in ('stopped', 'done')
    work = work_of(job)
    if not isinstance(job['items'], str):
        raise BadJob('items must be text')
    if not isinstance(job['items_gen'], list):
        raise BadJob('items_gen must be a list of words')
    if (job['items'] or job['items_gen']
            or job['lease_s'] != DEFAULTS['lease_s']
            or job['item_concurrency'] != DEFAULTS['item_concurrency']
            or job['split_depth'] != DEFAULTS['split_depth']
            or job['list_results'] != DEFAULTS['list_results']):
        raise BadJob('work-list jobs were removed (#818): use a standard program job (--program --code)')
    if not isinstance(job['s3_read'], bool):
        raise BadJob('s3_read must be true or false')
    if work != 'program':
        for name in ('code', 'workdir', 'pip', 'bundle'):
            if job[name]:
                raise BadJob(f'{name} belongs to a program job: give the program too')
        if job['s3_read']:
            raise BadJob('s3_read belongs to a program job: give the program too')
    if not isinstance(job['pin'], str) or (job['pin'] and not PIN_RE.fullmatch(job['pin'])):
        raise BadJob(f'pin must be a full 40-digit commit id, not {job["pin"]!r}')
    if work == 'program':
        _check_program(job)
    elif historical_legacy and job['t_min'] is None and job['t_max'] is None:
        pass                    # historical S3 legacy spec: keep readable
    else:
        _int(job, 't_min', 1, T_LIMIT)
        _int(job, 't_max', job['t_min'], T_LIMIT)
    _int(job, 'sub_timeout', 1, 86400)
    _int(job, 'priority', -100, 100)
    _int(job, 'per_cell', 0, 10 ** 6)
    _int(job, 'disk_gb', 0, DISK_MAX_GB)
    _int(job, 'memory_gb', 0, MEMORY_MAX_GB)
    _int(job, 'workers', 0, MAX_WORKERS)
    b = job['budget_usd']
    if isinstance(b, bool) or not isinstance(b, (int, float)) or not 0 <= b <= MAX_BUDGET:
        raise BadJob(f'budget_usd must be dollars from 0 (none) to {MAX_BUDGET}, not {b!r}')
    if not isinstance(job['copy'], bool):
        raise BadJob('copy must be true or false')
    if not isinstance(job['expedite'], bool):
        raise BadJob('expedite must be true or false')
    t = job['table']
    if not isinstance(t, str) or (t not in ('', 'auto') and not TABLE_RE.fullmatch(t)):
        raise BadJob(f'table must be empty, "auto" or a table name, not {t!r}')
    _int(job, 'snapshot_min', 0, MAX_SNAPSHOT_MIN)
    if job['snapshot_min'] and not copies_results(job):
        raise BadJob('snapshot_min needs the run folder to be copied: add copy')
    _check_settings(job, work)
    _int(job, 'created_ts', 0, 2 ** 40)
    _int(job, 'started_ts', 0, 2 ** 40)
    if job['caps_mode'] not in CAPS:
        raise BadJob(f'caps_mode must be one of {", ".join(CAPS)}')
    if not isinstance(job['nodes'], list) or \
            not all(isinstance(n, str) and ID_RE.fullmatch(n) for n in job['nodes']):
        raise BadJob('nodes must be a list of node names')
    if not isinstance(job['same_node_as'], str) or (
            job['same_node_as'] and not ID_RE.fullmatch(job['same_node_as'])):
        raise BadJob(f'bad same_node_as: {job["same_node_as"]!r}')
    if job['same_node_as'] == job['id']:
        raise BadJob('same_node_as cannot name the job itself')
    for name, rx in (('kind', LABEL_RE), ('by', LABEL_RE),
                     ('searcher', COMMIT_RE), ('verifier', COMMIT_RE),
                     ('survivors', PATH_RE)):
        if not isinstance(job[name], str) or (job[name] and not rx.fullmatch(job[name])):
            raise BadJob(f'bad {name}: {job[name]!r}')
    if not isinstance(job['note'], str) or len(job['note']) > 200:
        raise BadJob('note must be text of at most 200 characters')
    if job['about']:
        bad = run_about.problems(job['about'])
        if bad:
            raise BadJob('about: ' + '; '.join(bad))
    if not isinstance(job['enum_q'], dict) or not all(
            ENUM_Q_RE.fullmatch(str(k)) and isinstance(v, str)
            and re.fullmatch(r'[A-Za-z0-9._-]{0,40}', v) for k, v in job['enum_q'].items()):
        raise BadJob('enum_q must map ENUM_Q_... names to short plain values')

    cells = job['cells']
    if not isinstance(cells, list) or len(cells) > MAX_CELLS:
        raise BadJob(f'cells must be a list of at most {MAX_CELLS} cells')
    keys = [cell_key(c) for c in cells]
    if len(set(keys)) != len(keys):
        raise BadJob('cells names a cell twice')
    if cells and job['survivors']:
        raise BadJob('a checker run takes its cells from the survivors file, not from cells')
    outside = [c for c, k in zip(cells, keys)
               if job['t_min'] is not None and not job['t_min'] <= k[1] <= job['t_max']]
    if outside:
        raise BadJob(f'cells outside t {job["t_min"]}-{job["t_max"]}: {", ".join(outside)}')
    if cells and job['caps_mode'] not in ('certified', 'claimed'):
        raise BadJob('a job with cells needs caps_mode certified or claimed: the other '
                     'modes ignore the list and would search every cell')

    # What keeps test work out of the proof, whatever the rest of the job says.
    if job['proof']:
        if not isinstance(job['queue'], str) or not QUEUE_RE.fullmatch(job['queue']):
            raise BadJob('a proof job needs its proof queue: s3://<bucket>/queue/<name>')
        if 'test-runs' in job['queue'].split('/'):
            raise BadJob('a proof job cannot use a test queue: its done marks would '
                         'make the proof skip cells')
        for name, want in (('caps_mode', 'certified'), ('searcher', ''), ('verifier', ''),
                           ('enum_q', {}), ('survivors', ''), ('shared', True), ('workers', 0),
                           ('settings', {}), ('budget_usd', 0), ('copy', False), ('snapshot_min', 0)):
            if job[name] != want:
                raise BadJob(f'a proof job cannot change {name}; use a test job')
    elif job['queue']:
        raise BadJob('a test job has its own queue; only a proof job names one')
    if not historical_legacy and job['survivors'] and job['shared']:
        raise BadJob('a checker run is done by one node: it needs "shared": false')
    return job


def _check_settings(job, work):
    settings = job['settings']
    if not isinstance(settings, dict):
        raise BadJob('settings must map PISOT_TEST_... names to values')
    historical_legacy = (job['state'] in ('stopped', 'done')
                         and any(job[k] for k in ('certs', 'recheck', 'survivors')))
    for name, value in settings.items():
        if name == 'PISOT_TEST_PROGRAM_AWS_KEY':
            if job['state'] == 'on':
                raise BadJob('PISOT_TEST_PROGRAM_AWS_KEY was removed (#818): use s3_read (--s3-read) instead')
            continue                    # historical stopped/done spec: keep readable
        if name in ('PISOT_TEST_PIECE_MIRROR', 'PISOT_TEST_PIECE_MIRROR_DRAIN_SEC',
                    'PISOT_TEST_PIECE_MIRROR_WRITERS'):
            if job['state'] == 'on':
                raise BadJob(f'{name} was removed: use PISOT_TEST_PIECE_QUEUE=dynamo instead')
            continue                    # historical stopped/done spec: keep readable
        if name == 'PISOT_TEST_COORD_CAPS':
            if job['state'] == 'on':
                raise BadJob('PISOT_TEST_COORD_CAPS was removed: the root-coordinate closures are always on')
            continue                    # historical stopped/done spec: keep readable
        if name not in SETTINGS:
            raise BadJob(f'{name} is not a setting a job can carry; it can be one of {", ".join(sorted(SETTINGS))}')
        pattern, kind = SETTINGS[name]
        kinds = kind if isinstance(kind, tuple) else (kind,)
        if not historical_legacy and work not in kinds and not (name == 'PISOT_TEST_WALK' and work == 'search'):
            shown = ' or '.join(f'"{k}"' for k in kinds)
            raise BadJob(f'{name} has no effect here: it belongs to a job of the kind {shown}, this one is "{work}"')
        if not isinstance(value, str) or not re.fullmatch(pattern, value):
            raise BadJob(f'{name}: {value!r} is not allowed (it must match {pattern})')
    _check_survivor_choice(job, settings)
    _check_piece_queue(job, settings)
    _check_fail_cell(job, settings)
    _check_update_under_job(job, settings)


def _check_update_under_job(job, settings):
    """An update under a running job changes the node's code, so only a pinned job, which runs from its own
    checkout, may ask for one. An unpinned job would run on code that changed under it."""
    if 'PISOT_TEST_UPDATE_UNDER_JOB_SEC' in settings and not job['pin']:
        raise BadJob('PISOT_TEST_UPDATE_UNDER_JOB_SEC needs a pinned job (--pin): an update under a job that is not '
                     'pinned changes the code it runs on')


def _check_survivor_choice(job, settings):
    """What check_run.py would refuse on the node, said here when the job is made."""
    i, _, n = settings.get('PISOT_TEST_SURVIVORS_PART', '1/1').partition('/')
    if int(i) > int(n):
        raise BadJob(f'PISOT_TEST_SURVIVORS_PART: there is no part {i} of {n}')
    source = job['survivors']
    prog = job['program']
    if not source and '--survivors' in prog:
        idx = prog.index('--survivors')
        if idx + 1 < len(prog):
            source = prog[idx + 1]
    if settings.get('PISOT_TEST_SURVIVORS_TIER', 'all') != 'all' and not str(source).endswith('.csv.gz'):
        raise BadJob('PISOT_TEST_SURVIVORS_TIER needs a .csv.gz survivor file: a .jsonl file does not say which rows are easy')


def _check_fail_cell(job, settings):
    """The cell to fail must be one this job searches, or the fault never happens and the run looks like a pass."""
    text = settings.get('PISOT_TEST_FAIL_CELL')
    if text is None:
        return
    key = cell_key(text)
    if job['t_min'] is None or not job['t_min'] <= key[1] <= job['t_max']:
        raise BadJob(f'PISOT_TEST_FAIL_CELL {text}: t {key[1]} is outside the job\'s t range')
    if job['cells'] and text not in job['cells']:
        raise BadJob(f'PISOT_TEST_FAIL_CELL {text} is not one of the job\'s cells')
    if settings.get('PISOT_TEST_PIECE_QUEUE') == 'dynamo':
        raise BadJob('PISOT_TEST_FAIL_CELL does nothing with the piece queue; use it on a plain search job')


def _check_piece_queue(job, settings):
    """The piece queue (docs/PIECE_QUEUE.md) is for a shared test search, and its tuning settings mean
    nothing without it.  Said here, when the job is made, not by a worker that refuses an hour later."""
    on = settings.get('PISOT_TEST_PIECE_QUEUE') == 'dynamo'
    tuning = sorted(n for n in settings if n.startswith('PISOT_TEST_PIECE_QUEUE_'))
    if tuning and not on:
        raise BadJob(f'{", ".join(tuning)} only has an effect with PISOT_TEST_PIECE_QUEUE=dynamo')
    if not on:
        return
    if job['proof']:
        raise BadJob('PISOT_TEST_PIECE_QUEUE=dynamo is for test runs only: a proof job never reads it')
    if not job['shared']:
        raise BadJob('PISOT_TEST_PIECE_QUEUE=dynamo hands pieces from node to node: the job needs "shared": true')


def _check_program(job):
    """A program job runs code from a commit of the repository, so only people who can
    push to it can make nodes run code. It is always a test, done by one node."""
    prog = job['program']
    if not isinstance(prog, list) or not 1 <= len(prog) <= MAX_ARGS or not all(
            isinstance(x, str) and 0 < len(x) <= 300 and not any(ord(c) < 32 or ord(c) == 127 for c in x)
            for x in prog):
        raise BadJob(f'program must be a list of 1 to {MAX_ARGS} short plain-text words: '
                     'the program, then its arguments')
    if not PATH_RE.fullmatch(prog[0]) or not prog[0].endswith(('.py', '.sh')):
        raise BadJob(f'program {prog[0]!r}: a .py or .sh file, as a path in the commit '
                     '(from the work folder, no leading / and no ..)')
    if not isinstance(job['code'], str) or not COMMIT_RE.fullmatch(job['code']):
        raise BadJob('a program job needs --code: the commit or branch its program comes from')
    if not isinstance(job['workdir'], str) or (job['workdir'] and not PATH_RE.fullmatch(job['workdir'])):
        raise BadJob(f'bad workdir: {job["workdir"]!r}')
    pip = job['pip']
    if not isinstance(pip, list) or len(pip) > 40 or not all(isinstance(p, str) and PIP_RE.fullmatch(p) for p in pip):
        raise BadJob('pip must list at most 40 packages, each pinned as name==version')
    if not isinstance(job['bundle'], str) or (job['bundle'] and not BUNDLE_RE.fullmatch(job['bundle'])):
        raise BadJob('bundle must be the SHA-256 of the tar.gz: 64 lowercase hex digits')
    if not job['bundle'] and any('{bundle}' in x for x in prog):
        raise BadJob('the program uses {bundle}, but the job has no --bundle')
    if job['t_min'] is not None or job['t_max'] is not None:
        raise BadJob('a program job searches no lines: leave out --t')
    if job['proof']:
        raise BadJob('a program job is never proof work')
    if job['shared']:
        raise BadJob('a program job is done by one node: it needs "shared": false')
    for name, empty in (('cells', []), ('survivors', ''), ('searcher', ''), ('verifier', ''),
                        ('enum_q', {}), ('queue', '')):
        if job[name] != empty:
            raise BadJob(f'a program job cannot have {name}')


# Fields newer than some nodes' code. Left out of a job that does not use them, so a
# node that has not updated yet still reads every other job, and then updates.
NEWER_FIELDS = ('program', 'code', 'workdir', 'pip', 'bundle', 's3_read', 'items', 'items_gen', 'lease_s', 'item_concurrency', 'split_depth', 'list_results', 'disk_gb', 'memory_gb', 'same_node_as', 'certs', 'recheck',
                'watch', 'watch_log', 'workers', 'settings', 'budget_usd', 'copy', 'snapshot_min',
                'expedite', 'table', 'pin')


def stored(job):
    """The job as written to S3: newer fields only when they are used."""
    return {k: v for k, v in job.items() if not (k in NEWER_FIELDS and v == DEFAULTS[k])}


def require_description(job):
    """The job, or BadJob when a node could run it with nothing on the dashboard to say what it is.

    `job.py start` already asks for --what, --learn and --series, but a job file written some
    other way (straight into the list, or by older code) would skip that. So the node asks again,
    where it reads the list (JobStore.jobs): a test job that is on needs all three answers, or the
    node leaves it alone and `job.py list` says why. Only a job that is on can be started, so a
    stopped or finished one is not asked: it stays readable, and `job.py stop` and `show` still
    work on it. Starting it again changes it to on, and it is asked then. Proof jobs are the
    search itself and have their own rows. cluster/run_about.py judges the wording; this only
    asks that it is there."""
    if job['proof'] or job['state'] != 'on':
        return job
    gone = run_about.missing(job['about'])
    if gone:
        raise BadJob('no plain-English description for the dashboard (missing: ' + ', '.join(gone)
                     + '). Give --what, --learn and --series (docs/TEST_RUNS.md, "Say what the test is for")')
    return job


def disk_ok(job, free_gb, grown_gb=0):
    """(fits, need_gb) for a node with `free_gb` free and `grown_gb` already written by this job."""
    if not job.get('disk_gb'):
        return True, 0
    need = job['disk_gb'] * DISK_HEADROOM
    return free_gb + (grown_gb or 0) >= need, math.ceil(need)


def memory_ok(job, node_gb):
    """(fits, need_gb): does a node that reports `node_gb` of memory have what the job states? A job that states
    nothing fits anywhere. A node that does not report its memory (None, or not a number) never takes a job that
    states a need: unknown is not enough."""
    need = job.get('memory_gb') or 0
    if not need:
        return True, 0
    if isinstance(node_gb, bool) or not isinstance(node_gb, (int, float)):
        return False, need
    return node_gb >= need, need


def memory_fit(job, nodes, now, fresh=900):
    """Which nodes that could take `job` do not have the memory it states, like disk_fit.
    Returns (short, unknown): short lists (node, GB it has, GB needed); unknown the nodes that reported lately but
    did not say how much memory they have (older code: they never take such a job). Both are empty when the job states none."""
    short, unknown = [], []
    if not job.get('memory_gb'):
        return short, unknown
    for name, r in sorted(nodes.items()):
        if now - r.get('ts', 0) >= fresh or (job['nodes'] and name not in job['nodes']):
            continue
        fits, need = memory_ok(job, r.get('memory_gb'))
        if fits:
            continue
        if isinstance(r.get('memory_gb'), (int, float)) and not isinstance(r.get('memory_gb'), bool):
            short.append((name, r['memory_gb'], need))
        else:
            unknown.append(name)
    return short, unknown


def disk_fit(job, nodes, now, fresh=900):
    """Which nodes that could take `job` have less free disk than its estimate needs.

    nodes is the store's node reports. Returns (short, unknown): short lists
    (node, free GB, needed GB); unknown the nodes that reported lately but did not say how big their
    disk is (they run older code). Both are empty when the job gives no estimate."""
    short, unknown = [], []
    if not job.get('disk_gb'):
        return short, unknown
    for name, r in sorted(nodes.items()):
        if now - r.get('ts', 0) >= fresh or (job['nodes'] and name not in job['nodes']):
            continue
        total, free = r.get('disk_total_gb'), r.get('disk_free_gb')
        if total is None or free is None:
            unknown.append(name)
        else:
            grew = (r.get('disk_job_growth_gb') or {}).get(job['id'], 0)
            fits, need = disk_ok(job, free, grew)
            if not fits:
                short.append((name, free, need))
    return short, unknown


def disk_growth(job_id, nodes):
    """The most the disk grew while this job ran, as the nodes' reports say: (GB, node) or None."""
    best = None
    for name, r in sorted(nodes.items()):
        gb = (r.get('disk_job_growth_gb') or {}).get(job_id)
        if isinstance(gb, (int, float)) and (best is None or gb > best[0]):
            best = (gb, name)
    return best


def test_queue(jobs_uri, job_id):
    return f'{jobs_uri.rstrip("/").rsplit("/", 1)[0]}/test-runs/{job_id}'


def program_bundle(jobs_uri, job_id, sha):
    """Where a program job's private input is kept: next to its output, never inside it."""
    return f'{test_queue(jobs_uri, job_id)}/in/{sha}.tgz'


def program_output(jobs_uri, job_id):
    """Where a program job's output folder is copied."""
    return f'{test_queue(jobs_uri, job_id)}/out'


def results_of(jobs_uri, job_id):
    """Where the nodes copy their run folders, one folder per node."""
    return f'{test_queue(jobs_uri, job_id)}/results'


def copies_results(job):
    """Does a node copy its run folder to S3? Always for historical one-machine jobs whose
    only result is on one machine's disk; for a search or a program job, when the job asks for it."""
    return job['copy'] or bool(job.get('certs') or job.get('recheck'))


def copy_by_default(want):
    """Does a new test job copy its run folder to S3 unless told not to (job.py start --no-copy-results)?

    Yes for a search or a checker run, so `wait` and `results` can read what it did after the node is off. No for a
    proof job (its results are in the proof queue), a program job (it copies its own output), a job that says it has
    large output (--disk-gb, --big-results) and presets that always copy anyway. `want` is the job's settings
    as the command line gave them.
    """
    return not (want.get('proof') or want.get('program') or want.get('disk_gb')
                or want.get('certs') or want.get('recheck'))


def lease_args(job):
    """For queue_state: how long a claim in the job's queue lasts, when the job says so."""
    ttl = job['settings'].get('PISOT_TEST_LEASE_TTL')
    return {'lease_ttl': int(ttl)} if ttl else {}


def queue_of(jobs_uri, job):
    """The queue holding the job's cells, or '' for a job one node does alone."""
    if job['proof']:
        return job['queue']
    return test_queue(jobs_uri, job['id']) if job['shared'] else ''


# node.env settings that a job replaces. Dropped first, so nothing left over from
# an earlier use of the node reaches the job.
REPLACED = ('PISOT_MODE', 'PISOT_RUN_MODE', 'PISOT_SPECULATIVE_RUN_ID', 'PISOT_T_MIN', 'PISOT_T_MAX',
            'PISOT_CAPS_MODE', 'PISOT_SUB_TIMEOUT', 'PISOT_SHARD', 'PISOT_HOLD', 'PISOT_JOBS',
            'PISOT_ONLY_CELLS', 'PISOT_WALK_ENGINE')


def child_env(env, node, job_id):
    out = {k: v for k, v in env.items() if k not in REPLACED and not k.startswith('PISOT_TEST_')}
    # The node name is always set: without it run.sh would read node.env again and
    # undo everything below.
    out.update(PISOT_NODE_NAME=node, PISOT_JOBS='', PISOT_POST='off', PISOT_JOB_ID=job_id,
               PISOT_POWEROFF_WHEN_DONE='0', PISOT_POWEROFF_WHEN_IDLE='0')
    return out


def job_env(env, node, jobs_uri, job):
    """The environment in which run.sh does this job and then exits."""
    out = child_env(env, node, job['id'])
    for k in [k for k in out if k.startswith('ENUM_Q_')]:
        del out[k]              # every node must search a job the same way
    if job['workers']:
        out['PISOT_WORKERS'] = str(job['workers'])
    if job['table'] not in ('', 'auto'):         # the piece table this job was given (cluster/table_pool_io.py)
        out['PISOT_PIECES_TABLE'] = job['table']
        region = table_pool.region_of(job['table'], env)
        if region:
            out['PISOT_PIECES_REGION'] = region
    if job['program']:
        out.update(PISOT_MODE='speculative', PISOT_SPECULATIVE_RUN_ID=job['id'], PISOT_TEST_SHARED='0',
                   PISOT_TEST_QUEUE='', PISOT_TEST_KIND=job['kind'] or 'program', PISOT_TEST_BY=job['by'],
                   PISOT_TEST_PROGRAM=json.dumps(job['program']), PISOT_TEST_CODE=job['code'],
                   PISOT_TEST_WORKDIR=job['workdir'], PISOT_TEST_PIP=' '.join(job['pip']),
                   PISOT_TEST_UPLOAD=program_output(jobs_uri, job['id']),
                   PISOT_T_MIN='1', PISOT_T_MAX='0', PISOT_STARTUP_BENCH='0', **job['settings'])
        if job['s3_read']:
            out['PISOT_JOB_S3_READ'] = '1'
        if job['bundle']:
            out.update(PISOT_TEST_BUNDLE=program_bundle(jobs_uri, job['id'], job['bundle']),
                       PISOT_TEST_BUNDLE_SHA=job['bundle'])
        if job['about']:
            out[run_about.ENV] = run_about.encode(job['about'])
        return out
    # A checker run without lines takes every line of its file, which run.sh writes as 1 to 0.
    lo, hi = (1, 0) if job['t_min'] is None else (job['t_min'], job['t_max'])
    out.update(PISOT_T_MIN=str(lo), PISOT_T_MAX=str(hi),
               PISOT_CAPS_MODE=job['caps_mode'], PISOT_SUB_TIMEOUT=str(job['sub_timeout']),
               PISOT_STARTUP_BENCH='0',
               # Other jobs may be waiting: do not sit an hour on cells other nodes hold.
               PISOT_HELD_WAIT_SEC='60')
    if job['nodes']:            # for PISOT_CLAIM_ORDER (claim_order.py)
        out['PISOT_CLAIM_NODES'] = ','.join(job['nodes'])
    if job['proof']:
        out.update(PISOT_MODE='proof', PISOT_S3_QUEUE=job['queue'])
        if job['shared'] and job['queue']:
            out.setdefault('PISOT_FLOWLINE_ENABLED', '1')
            out.setdefault('PISOT_PIECE_QUEUE', 'dynamo')
        if job['cells']:
            # A filter on what this node claims; the queue's other cells are not touched.
            # (A test job instead gives its worker a list that excludes them.)
            out['PISOT_ONLY_CELLS'] = ','.join(job['cells'])
        return out
    out.update(PISOT_MODE='speculative', PISOT_SPECULATIVE_RUN_ID=job['id'],
               PISOT_TEST_SHARED='1' if job['shared'] else '0',
               PISOT_TEST_QUEUE=queue_of(jobs_uri, job),
               PISOT_TEST_KIND=job['kind'], PISOT_TEST_BY=job['by'],
               PISOT_TEST_SEARCHER=job['searcher'], PISOT_TEST_VERIFIER=job['verifier'],
               PISOT_TEST_CELLS=','.join(job['cells']))
    if job['same_node_as']:
        out['PISOT_JOB_SAME_NODE_AS'] = job['same_node_as']
    if job['about']:
        out[run_about.ENV] = run_about.encode(job['about'])
    out.update(job['enum_q'])
    out.update(job['settings'])
    return out


def order(job):
    """Highest priority first, then oldest."""
    return (-job['priority'], job['created_ts'], job['id'])


# Reads of many small files (job specs, node reports) go out this many at a time.
# Each aws command costs ~0.5-2.5 s to start, so one at a time took minutes on 40+ jobs.
READERS = max(1, int(os.environ.get('PISOT_JOBS_READERS', '8') or 8))


def default_cache_dir():
    """Where cluster/ops/job.py keeps the specs it has read, by ETag, between runs.
    PISOT_JOBS_CACHE_DIR=off turns it off."""
    d = os.environ.get('PISOT_JOBS_CACHE_DIR')
    if d is not None:
        return None if d.strip().lower() in ('', '0', 'off', 'no') else d
    base = os.environ.get('XDG_CACHE_HOME') or os.path.join(os.path.expanduser('~'), '.cache')
    return os.path.join(base, 'pisot')


def read_many(fn, names):
    """{name: fn(name)}, READERS at a time. fn must not raise."""
    names = list(names)
    if len(names) <= 1 or READERS == 1:
        return {n: fn(n) for n in names}
    with ThreadPoolExecutor(max_workers=min(READERS, len(names))) as ex:
        return dict(zip(names, ex.map(fn, names)))


class JobStore:
    """The job list in S3. Changes are conditional on what was read, so two
    writers cannot undo each other.

    cache_dir: keep the spec files read, by ETag, in a file there, so the next run
    (a new process) reads only the specs that changed. An ETag names one exact
    content, so a cached copy is used only when S3 lists that same ETag. For the
    short-lived ops commands; nodes keep their store in memory."""

    def __init__(self, uri, client=None, cache_dir=None):
        if not QUEUE_RE.fullmatch(uri.rstrip('/')):
            raise BadJob(f'PISOT_JOBS must look like s3://<bucket>/queue/jobs, not {uri!r}')
        self.uri = uri.rstrip('/')
        self.q = S3WorkQueue(self.uri, client=client)
        self._cache = {}     # job id -> (etag, job or BadJob)
        self._disk_path = None
        if cache_dir:
            safe = re.sub(r'[^A-Za-z0-9._-]', '_', self.uri[len('s3://'):])
            self._disk_path = os.path.join(cache_dir, f'jobs-{safe}.json')
        self._disk = None    # job id -> (etag, raw spec), loaded on first use

    def _disk_load(self):
        if self._disk is None:
            self._disk = {}
            path = getattr(self, '_disk_path', None)
            if path:
                try:
                    with open(path) as f:
                        got = json.load(f)
                    self._disk = {n: (v[0], v[1]) for n, v in got.items()
                                  if isinstance(v, list) and len(v) == 2 and v[0]}
                except (OSError, ValueError, AttributeError, TypeError):
                    self._disk = {}
        return self._disk

    def _disk_save(self, keep):
        """Best effort: write {id: (etag, raw)} for the specs listed now."""
        path = getattr(self, '_disk_path', None)
        if not path:
            return
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = f'{path}.{os.getpid()}.new'
            with open(tmp, 'w') as f:
                json.dump({n: [t, raw] for n, (t, raw) in keep.items()}, f)
            os.replace(tmp, path)
        except OSError:
            pass

    def _list(self, sub, stem=''):
        """{name: etag}. Raises S3Transient when S3 cannot be read: an outage must
        never look like an empty list, which would stop every running job.
        stem: only the names that start with it (the names come back without it)."""
        prefix, out, token = f'{self.q.prefix}/{sub}/{stem}', {}, None
        while True:
            try:
                if self.q.s3 is not None:
                    kw = {'ContinuationToken': token} if token else {}
                    r = self.q.s3.list_objects_v2(Bucket=self.q.bucket, Prefix=prefix, **kw)
                else:
                    cmd = [self.q.aws, 's3api', 'list-objects-v2', '--bucket', self.q.bucket,
                           '--prefix', prefix, '--output', 'json']
                    p = subprocess.run(cmd + (['--continuation-token', token] if token else []),
                                       capture_output=True, text=True, timeout=30, check=False)
                    if p.returncode != 0:
                        raise S3Transient((p.stderr or '').strip()[:200] or 'list failed')
                    r = json.loads(p.stdout) if p.stdout.strip() else {}
            except S3Transient:
                raise
            except Exception as e:
                raise S3Transient(f'list {sub}: {e!r}'[:200]) from e
            for o in r.get('Contents') or []:
                name = o['Key'][len(prefix):]
                if name.endswith('.json') and '/' not in name:
                    out[name[:-5]] = o.get('ETag')
            token = r.get('NextContinuationToken') if r.get('IsTruncated') else None
            if not token:
                return out

    def newest_copy(self, job_id, node, program=False):
        """Epoch seconds of the newest object a node copied for this job (`results/<node>/`, or a program job's output
        folder), or None when S3 confirms there is none. Raises S3Transient when S3 cannot be read: an outage is not
        "nothing copied". Read-only; `job.py disks` uses it to see what is already in S3."""
        dest = program_output(self.uri, job_id) if program else f'{results_of(self.uri, job_id)}/{node}'
        prefix = dest.split('://', 1)[-1].split('/', 1)[-1].rstrip('/') + '/'
        newest, token = None, None
        while True:
            try:
                if self.q.s3 is not None:
                    kw = {'ContinuationToken': token} if token else {}
                    r = self.q.s3.list_objects_v2(Bucket=self.q.bucket, Prefix=prefix, **kw)
                else:
                    cmd = [self.q.aws, 's3api', 'list-objects-v2', '--bucket', self.q.bucket,
                           '--prefix', prefix, '--output', 'json']
                    p = subprocess.run(cmd + (['--continuation-token', token] if token else []),
                                       capture_output=True, text=True, timeout=30, check=False)
                    if p.returncode != 0:
                        raise S3Transient((p.stderr or '').strip()[:200] or 'list failed')
                    r = json.loads(p.stdout) if p.stdout.strip() else {}
            except S3Transient:
                raise
            except Exception as e:
                raise S3Transient(f'list results of {job_id}: {e!r}'[:200]) from e
            for o in r.get('Contents') or []:
                t = o.get('LastModified')
                if isinstance(t, str):
                    t = datetime.datetime.fromisoformat(t.replace('Z', '+00:00'))
                if t is not None:
                    t = t.timestamp()
                    newest = t if newest is None else max(newest, t)
            token = r.get('NextContinuationToken') if r.get('IsTruncated') else None
            if not token:
                return newest

    def _key(self, sub, name):
        return f'{self.q.prefix}/{sub}/{name}.json'

    def _read(self, sub, name):
        return self.q._get_json_with_etag(self._key(sub, name))

    def _read_json(self, sub, name):
        return self.q._get_json(self._key(sub, name))

    def _write(self, sub, name, obj, **cond):
        if sub == 'spec':
            obj = stored(obj)
        return self.q._put(self._key(sub, name), json.dumps(obj, indent=1).encode(), **cond)

    def jobs(self):
        """({id: job}, {id: why it was refused}). Reads only what changed. A job that
        cannot be read just now is reported as last seen."""
        good, bad = {}, {}
        listed = self._list('spec')
        disk = self._disk_load() if getattr(self, '_disk_path', None) else {}
        need, raws = [], {}
        for name, tag in listed.items():
            old = self._cache.get(name)
            if old is not None and tag is not None and old[0] == tag:
                continue
            hit = disk.get(name) if tag is not None else None
            if hit is not None and hit[0] == tag:
                raws[name] = hit[1]
            else:
                need.append(name)
        raws.update(read_many(lambda n: self._read_json('spec', n), need))
        for name, tag in listed.items():
            if name in raws:
                raw = raws[name]
                if raw is not None:
                    try:
                        job = require_description(check(raw))
                        if job['id'] != name:
                            raise BadJob(f'the file is named {name}, the job {job["id"]}')
                    except BadJob as e:
                        job = e
                    self._cache[name] = (tag, job)
                    if tag is not None:
                        disk[name] = (tag, raw)
            old = self._cache.get(name)
            if old is None:
                bad[name] = 'could not be read'
            elif isinstance(old[1], BadJob):
                bad[name] = str(old[1])
            else:
                good[name] = old[1]
        if getattr(self, '_disk_path', None) and (raws or set(disk) - set(listed)):
            keep = {n: v for n, v in disk.items() if n in listed}
            self._disk = keep
            self._disk_save(keep)
        return good, bad

    def get(self, job_id):
        raw = self._read_json('spec', job_id)
        return None if raw is None else check(raw)

    def add(self, job):
        """Create the job. False if the id is taken (or S3 refused the write)."""
        return self._write('spec', job['id'], check(job), if_none_match=True)

    def change(self, job_id, edit, tries=5):
        """edit(job) -> changed job, or None for no change. Returns the job as it is
        afterwards; raises S3Transient if it cannot be read or written."""
        for _ in range(tries):
            raw, etag = self._read('spec', job_id)
            if raw is not None and etag:
                new = edit(check(raw))
                if new is None:
                    return check(raw)
                if self._write('spec', job_id, check(new), if_match=etag):
                    return check(new)
            time.sleep(0.2)
        raise S3Transient(f'job {job_id} could not be read or changed')

    def finish(self, job_id, started_ts):
        """Mark done, unless someone stopped or restarted the job meanwhile."""
        return self.change(job_id, lambda j: dict(j, state='done')
                           if j['state'] == 'on' and j['started_ts'] == started_ts else None)

    # A job with "shared": false keeps its progress on one node, so the first node to
    # take it keeps it, also when it is stopped and started again.
    def owner(self, job_id):
        raw = self._read_json('claims', job_id)
        return raw.get('node') if isinstance(raw, dict) else None

    def claim(self, job_id, node):
        if self._write('claims', job_id, {'node': node, 'ts': int(time.time())}, if_none_match=True):
            return True
        return self.owner(job_id) == node

    def release(self, job_id):
        self.q._delete(self._key('claims', job_id))

    def report(self, node, info):
        return self._write('nodes', node, dict(info, node=node, ts=int(time.time())))

    def nodes(self):
        got = read_many(lambda n: self._read_json('nodes', n), self._list('nodes'))
        return {name: raw for name, raw in got.items() if isinstance(raw, dict)}

    # Live settings (cluster/live_settings.py, docs/LIVE_SETTINGS.md): `fleet` for every node and `node-<name>` for one.
    def live_read(self, name):
        """(document or None, etag or None). None only when S3 says there is no such object; raises S3Transient when it cannot be read."""
        return self._read('live', name)

    def live_write(self, name, doc, **cond):
        return self._write('live', name, doc, **cond)

    # Where a job's data lives: one small record per job and node, written by the node when it starts and
    # when it stops working on the job, and kept for good. The node reports keep only the last jobs.
    DATA_FIELDS = ('dir', 'gb', 'first_ts', 'last_ts', 'state', 'exists', 'outcome')

    def record_data(self, job_id, node, info):
        """Note that `node` holds data for `job_id`. info: the DATA_FIELDS that are known."""
        body = {k: info[k] for k in self.DATA_FIELDS if k in info}
        return self._write('where', f'{job_id}@{node}', dict(body, job=job_id, node=node))

    def data_of(self, job_id):
        """{node: record} for every node that noted data of `job_id`. Raises S3Transient when S3 cannot be read."""
        names = list(self._list('where', stem=f'{job_id}@'))      # the node names
        got = read_many(lambda n: self._read_json('where', f'{job_id}@{n}'), names)
        return {n: r for n, r in sorted(got.items()) if isinstance(r, dict)}

    def job_nodes(self, job_id, reports=None):
        """Which node(s) own or have run `job_id`, sorted. Empty if it has not run anywhere yet."""
        owner = self.owner(job_id)
        if owner:
            return [owner]
        finder = getattr(self, 'data_of', None)         # a stand-in store in a test may not have it
        noted = sorted(finder(job_id)) if finder else []
        if noted:
            return noted
        reps = self.nodes() if reports is None else reports
        found = sorted(
            name for name, r in reps.items()
            if job_id in (r.get('ran_jobs') or ())
            or job_id in (r.get('disk_job_growth_gb') or {})
            or r.get('job') == job_id
        )
        if found:
            return found
        ref = self.get(job_id)
        if ref and len(ref['nodes']) == 1:
            return list(ref['nodes'])
        return []


def queue_state(queue_uri, lease_ttl=1800, client=None, now=None):
    """(finished cells, is a claimed cell free to take?) for a job whose remaining
    cells were all held by other nodes. Freed cells have a lease that was released
    (ts 0) or has run out."""
    q = S3WorkQueue(queue_uri, lease_ttl=lease_ttl, client=client)
    now = time.time() if now is None else now
    done = q.list_done()
    for name in q._list_keys('claims'):
        if name in done:
            continue
        lease = q._get_json(q._k('claims', name))
        if lease and now - float(lease.get('ts', 0) or 0) > lease_ttl:
            return len(done), True
    return len(done), False


__all__ = ['BadJob', 'JobStore', 'S3Transient', 'cell_key', 'check', 'child_env', 'copies_results', 'disk_fit',
           'disk_growth', 'disk_ok', 'memory_ok', 'memory_fit', 'job_env', 'lease_args', 'order', 'program_output', 'queue_of', 'queue_state',
           'results_of', 's3_queue', 'test_queue', 'work_of']
