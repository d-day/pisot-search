#!/usr/bin/env python3
"""A node that takes jobs: run the most important one, then the next.

run.sh starts this instead of a worker when PISOT_JOBS is set (docs/JOBS.md). Each
job is one more run.sh, started with the job's settings, so a job runs exactly as
the same work set up in node.env would: same status feed, budget guard, notices,
drain and folders. While there is no job, a run.sh without a worker keeps the feed
and the guard going through the grace period and then powers the node off.

How a job's run.sh ended decides what happens to the job:
  0    every cell is done: mark the job done
  75   stopped: by this loop, to change jobs, or by the node itself (budget cap)
  76   other nodes hold the remaining cells: look again when that changes
  78   a program job's program ended without a pass (exit 3 or 4, or items skipped in a work list): leave the job alone at once
  79   cells were dropped after three errors each (the worker's quarantine): not done; leave the job alone at once
  77   a copy of this run started by hand is running here: not a crash; try again in a minute
  2    the job's settings are refused: this node leaves the job alone
  else a crash: try again, and leave the job alone after 3 crashes

A job with a budget is stopped when this node has spent it, and left alone. The run folder
of a certificate check, a recheck, a watch or a job that asks for it is copied to S3 when
the job ends or stops. A folder left behind because the node lost power or crashed first is
copied at the node's next start, if the job is no longer this node's to run (done, stopped,
or taken off its node list). While a program this node was asked to watch still runs, the node
does not power itself off for having no job.

This process never stops a job because S3 cannot be read. SIGTERM, SIGINT and
SIGUSR1 are passed on, and the loop ends when the work has drained (exit 75).
"""
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import grace_state  # noqa: E402  (the countdown file wind_down.py writes while this node waits to power off)
import gcp_budget_guard  # noqa: E402  (what an hour of this machine costs)
import jobs as J  # noqa: E402
import live_settings as LS  # noqa: E402  (settings changed from the bucket: docs/LIVE_SETTINGS.md)
import table_pool  # noqa: E402
import table_pool_io  # noqa: E402

EXIT_STOPPED = 75
EXIT_UNFINISHED = 78        # a program job's program ended with a failed or incomplete result
EXIT_QUARANTINED = 79       # the worker dropped cells after repeated errors: the job is not finished
EXIT_STRAY = 77             # run.sh found a copy of the run started by hand (stray guard)
JOB_EXIT_OUTCOMES = {0: 'finished', 2: 'settings refused', EXIT_STOPPED: 'stopped',
                     76: 'cells held elsewhere', EXIT_STRAY: 'another copy is running',
                     EXIT_UNFINISHED: 'program did not pass', EXIT_QUARANTINED: 'cells quarantined'}
MAX_CRASHES = 3
# A retry that waits longer than the idle grace period (PISOT_IDLE_GRACE_SEC, 45 s) lets the node
# power off before it tries again, so every wait below stays well under it (test_grace_commitment).
RETRY_WAIT_SEC = 20.0       # a job that gave way (exit 76 or 77), a lost claim, a failed mark_done: try again after this
STAY_MAX_MIN = 120          # the most PISOT_JOBS_STAY_FOR_HELD_MIN may ask for
REPORT_SEC = 300
PROGRESS_SEC = 60           # a report for new progress alone, at most this often
COPY_SEC = 600              # how long one copy of a run folder may take ...
COPY_STOP_SEC = 25          # ... and once the node itself was asked to stop
SNAPSHOT_COPY_SEC = 120     # a snapshot of a running job's folder (snapshot_min) gives up after this long
# Not copied with a run folder: code, builds and checkpoints are large and are not results.
# The bundle is a job's private input: never copied out again.
NOT_COPIED = ('code/*', 'bin/*', 'ckpt/*', 'pylib/*', 'bundle/*', 'bundle.tgz*', 'out/*', '*.tmp')
LOG_EXCERPT = 'worker_excerpt.log'   # what worker.log gained while this node ran the job
LOG_EXCERPT_BYTES = 4_000_000       # the end of it, when it is longer
# What a job's copy also holds about the node, so nothing has to be read from the machine by hand
# after it powers off: its journal while the job ran, and its settings.
JOURNAL_EXCERPT = 'journal_excerpt.log'
JOURNAL_BYTES = 2_000_000
JOURNAL_SEC = 30
JOURNAL_STOP_SEC = 5          # when the node itself was asked to stop
SETTINGS_FILE = 'node_settings.txt'
# Settings shown with their value. Any other PISOT_ name is listed as set, without its value, so a
# setting added later (a topic, a token, a bucket) stays private until someone decides otherwise.
SHOWN_SETTINGS = frozenset((
    'ALLOW_ARM_PROOF ASTRA_WALK AUTO_UPDATE AWS_LIB BUDGET_USD CAPS_MODE DISK_WARN_PCT DRAIN_SECONDS '
    'HARNESS_CGROUP HOLD HOURLY_USD IDLE_GRACE_SEC MACHINE_TYPE MODE NODE_NAME ONLY_CELLS '
    'PATIENT_DRAIN_SECONDS POST POST_T_MAX POWEROFF_WHEN_DONE POWEROFF_WHEN_IDLE REF SHARD SHARE_LONG_SEC '
    'SPECULATIVE_RUN_ID STARTUP_BENCH STATUS_FULL_SEC SUB_TIMEOUT T_MAX T_MIN WINDOW WORKERS').split())
# A value that names a bucket or a queue is private whatever the setting is called.
PRIVATE_VALUE = re.compile(r'(?:s3|gs)://', re.I)
# Text that identifies an account or a machine is blanked out of the journal wherever it turns up:
# AWS and Oracle error lines name them, and so do the host names of some clouds.
PRIVATE_TEXT = (
    re.compile(r'arn:aws[a-z-]*:\S+'), re.compile(r'(?:s3|gs)://\S+'), re.compile(r'ntfy\.sh/\S+', re.I),
    re.compile(r'ocid1\.[a-z0-9._-]+', re.I), re.compile(r'\bi-[0-9a-f]{8,17}\b'), re.compile(r'(?<!\d)\d{12}(?!\d)'),
    re.compile(r'\bip-\d{1,3}(?:-\d{1,3}){3}\b'), re.compile(r'(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])'),
)
# The value of a setting with one of these words in its name is blanked out of the journal text.
PRIVATE_NAME = re.compile(r'TOKEN|SECRET|TOPIC|KEY|PASSWORD|AUTH|URL|URI|BUCKET|JOBS|QUEUE|CREDENTIAL', re.I)
GB = 1 << 30
DISK_SAMPLE_SEC = 10        # how often the data disk is looked at, so a short peak is not missed
DISK_KEEP = 30              # growth is remembered for this many jobs
RAN_KEEP = 100              # recent job ids run on this node, for --same-node-as affinity


def _int_or(text, default):
    try:
        return int(text)
    except (TypeError, ValueError):
        return default


def log(msg):
    print(f'[jobs] {msg}', flush=True)


def configured_hourly_usd(env):
    try:
        return float(env.get('PISOT_HOURLY_USD') or 0)
    except ValueError:
        return 0.0


def hourly_usd(env):
    """What the guard would charge per hour. Zero for a machine with no price or type."""
    price = configured_hourly_usd(env)
    kind = env.get('PISOT_MACHINE_TYPE') or ''
    return gcp_budget_guard.conservative_rate(kind, price) if price > 0 or kind else 0.0


def run_progress(folder):
    """[done, total] of the test run in this folder, or None: its own totals if it keeps
    them, else its finished cells."""
    try:
        with open(os.path.join(folder, 'stages.json')) as f:
            s = json.load(f)
        return [int(s['done']), int(s['total'])]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        with open(os.path.join(folder, 'run.json')) as f:
            cells = {tuple(c) for c in json.load(f)['cells']}
    except (OSError, ValueError, KeyError, TypeError):
        return None
    done = set()
    try:
        with open(os.path.join(folder, 'results.jsonl')) as f:
            for line in f:
                try:
                    r = json.loads(line)
                    done.add((r['case'], r['t'], r['delta'], r['L']))
                except (ValueError, KeyError, TypeError):
                    pass
    except OSError:
        pass
    return [len(done & cells), len(cells)] if cells else None


DEFAULT_POLL_SEC = 5.0
OWNER_CHECK_SEC = 30.0


TABLE_WAIT_SEC = 20.0      # a job waiting for a piece table is looked at again after this long


class Loop:
    def __init__(self, store, node, env, data, src, poll=DEFAULT_POLL_SEC, tick=1.0, crash_wait=30.0,
                 update_sec=600.0, copy_stop_sec=COPY_STOP_SEC, clock=time.monotonic, snapshot_unit_sec=60.0,
                 pool_factory=None):
        self.store, self.node, self.env, self.data, self.src = store, node, env, data, src
        self.poll, self.tick, self.crash_wait = poll, min(tick, poll), crash_wait
        self.update_sec, self.copy_stop_sec, self.clock = update_sec, copy_stop_sec, clock
        self.snapshot_unit_sec = snapshot_unit_sec     # a snapshot_min of 1 is this many seconds (tests shorten it)
        self.child = None           # the running run.sh
        self.child_since = 0.0      # clock time when it was started
        self.restart_when_idle = False   # the code changed under a job: start again with it between jobs
        self.job = None             # its job; None while idle
        self.asked = False          # did this loop tell the child to stop?
        self.leave_reason = None
        self.stop = None            # signal that asked the whole node to stop
        self.passed_on = False      # has the child been sent it?
        self.jobs, self.bad = {}, {}
        self.readable = None
        self.held = {}              # job id -> queue state when its cells were all held
        self.crashes = {}           # job id -> crashes in a row
        self.not_before = {}        # job id -> clock time of the next try
        self.pool_factory = pool_factory    # () -> table_pool_io.Pool; None builds the real one when first needed
        self.pool = None
        self.table_wait = {}        # job id -> why it waits for a piece table (said when it changes)
        self.updated_at = clock()   # run.sh's service updated the code at this start
        self._owner_checked_at = 0.0
        self.reported = (None, 0.0)
        self.meminfo_path = '/proc/meminfo'
        self.disk_total = self.disk_used = None     # GB of the data disk, last looked at
        self.disk_seen = None                       # clock time of that look
        self.disk_base = None                       # (job id, GB used when it started)
        self.disk_path = os.path.join(data, 'jobs_disk_growth.json')
        try:
            with open(self.disk_path) as f:
                self.disk_growth = {str(k): float(v) for k, v in json.load(f).items()}
        except (OSError, ValueError, AttributeError, TypeError):
            self.disk_growth = {}                   # job id -> most GB the disk grew while it ran here
        self.ran_path = os.path.join(data, 'jobs_ran.json')
        try:
            with open(self.ran_path) as f:
                raw_ran = json.load(f)
            self.ran_jobs = [str(k) for k in raw_ran] if isinstance(raw_ran, list) else []
        except (OSError, ValueError, AttributeError, TypeError):
            self.ran_jobs = []                      # job ids this node has started (newest last)
        self.data_note_failed = set()               # job ids whose data note could not be written (said once)
        self.skipped_disk = {}
        self.skipped_post = set()                      # active job id -> why it did not fit on this disk
        self.rate = hourly_usd(env)
        self.spent_at = None                        # clock time up to which the job is paid for
        self.spent_path = os.path.join(data, 'jobs_spent.json')
        try:
            with open(self.spent_path) as f:
                self.spent = {str(k): dict(v, started_ts=v['started_ts'], usd=float(v['usd']))
                              for k, v in json.load(f).items()}
        except (OSError, ValueError, AttributeError, TypeError, KeyError):
            self.spent = {}         # job id -> {"started_ts", "usd"}, jobs with a budget only
        self.not_copied = set()     # jobs whose run folder could not be copied to S3
        self.snapshot_at = {}       # job id -> clock time of its last snapshot (or of its start)
        self.snapshots = {}         # job id -> [copies made, copies that failed] while it ran (for the report)
        self.code = None            # short commit of the code this process runs, read once
        self.uncopied_path = os.path.join(data, 'jobs_uncopied.json')
        try:
            with open(self.uncopied_path) as f:
                raw_uncopied = json.load(f)
            self.uncopied = [str(k) for k in raw_uncopied] if isinstance(raw_uncopied, list) else []
        except (OSError, ValueError, AttributeError, TypeError):
            self.uncopied = []      # ids of jobs this node started whose run folder is not in S3 yet (kept on disk)
        self.late_tried = set()     # ids of those that this process has already tried to copy late
        self.log_from = {}          # job id -> size of worker.log when this process first started it
        self.log_mark = {}          # the same, but 0 when there was no worker.log yet: for last_refusal
        self.started_path = os.path.join(data, 'jobs_started.json')
        try:
            with open(self.started_path) as f:
                self.started_at = {str(k): float(v) for k, v in json.load(f).items()}
        except (OSError, ValueError, AttributeError, TypeError):
            self.started_at = {}    # job id -> when this node first started it (kept on disk across restarts)
        self.idle_stay = False      # idle run.sh is staying on because held cells of a job it ran may soon be free (stay_reason)
        self.stay_until = {}        # job id -> clock time until which its held cells keep this node up
        self.first_refresh = True
        self.live_path = os.path.join(data, LS.NAME)
        self.live_at = None         # clock time of the last read of the live settings
        self.live_seen = {}         # the values that applied at that read, to say what changed
        self.live_readable = None
        self.live_errors = {}
        self.job_live = {}          # the live values the last job was started with (job.py config show)
        self.given_up_path = os.path.join(data, 'jobs_given_up.json')
        try:
            with open(self.given_up_path) as f:
                self.given_up = {str(k): v for k, v in json.load(f).items()}
        except (OSError, ValueError, AttributeError):
            self.given_up = {}      # job id -> {"started_ts", "why"}

    # ---- signals ---------------------------------------------------------
    def on_signal(self, signum, frame=None):
        self.stop = signum
        self.passed_on = False
        self.pass_on()

    def pass_on(self):
        if self.stop is not None and not self.passed_on and self.child is not None:
            self.send(self.stop)
            self.passed_on = True

    def send(self, signum):
        try:
            self.child.send_signal(signum)
        except OSError:
            pass

    # ---- live settings ---------------------------------------------------
    def refresh_live(self):
        """Read the fleet's and this node's live settings from S3 (every LIVE_SEC) and write what applies to the data
        folder, where run.sh and the sidecars read it. An S3 failure keeps the file as it is: it is ignored once it is
        older than LS.MAX_AGE_SEC. Said in the log whenever a value changes."""
        if not LS.usable(self.env):
            return
        read = getattr(self.store, 'live_read', None)
        if read is None or (self.live_at is not None and self.clock() - self.live_at < LS.LIVE_SEC):
            return
        self.live_at = self.clock()
        try:
            fleet, fleet_tag = read(LS.FLEET)
            mine, mine_tag = read(LS.node_object(self.node))
        except J.S3Transient as e:
            if self.live_readable is not False:
                log(f'the live settings cannot be read; the last ones stay until they are {LS.MAX_AGE_SEC // 60} minutes old ({e})')
            self.live_readable = False
            return
        if self.live_readable is False:
            log('the live settings can be read again')
        self.live_readable = True
        values, source, errors = LS.merge(fleet, mine)
        LS.write_local(self.live_path, LS.state(values, source, errors, {'fleet': fleet_tag, 'node': mine_tag}))
        for name in sorted(set(values) | set(self.live_seen)):
            if values.get(name) != self.live_seen.get(name):
                log(f'live setting {name}: ' + (f'{values[name]} (from the {source[name]} file)' if name in values
                                               else 'removed, the node\'s own value applies'))
        for name, why in sorted(errors.items()):
            if name not in self.live_errors:
                log(f'live setting {name} refused: {why}')
        self.live_errors = errors
        self.live_seen = values

    # ---- choosing --------------------------------------------------------
    def refresh(self):
        t0 = time.monotonic()
        try:
            self.jobs, bad = self.store.jobs()
        except J.S3Transient as e:
            if self.readable is not False:
                log(f'the job list cannot be read; keeping on with what is known ({e})')
            self.readable = False
            return
        if self.first_refresh:
            self.first_refresh = False
            print(f'[startup] phase=jobs_refresh sec={time.monotonic() - t0:.3f} '
                  f'note=spec={len(self.jobs)},bad={len(bad)}', flush=True)
        if self.readable is False:
            log('the job list can be read again')
        self.readable = True
        for name in sorted(set(bad) - set(self.bad)):
            log(f'job {name} refused: {bad[name]}')
        self.bad = bad
        for jid in list(self.skipped_disk):
            if self.jobs.get(jid, {}).get('state') != 'on':
                del self.skipped_disk[jid]

    def memory_gb(self):
        """This machine's memory in GB, rounded UP to a multiple of 4 (the kernel keeps a few percent of a "64 GB"
        machine, so MemTotal reads about 62), or None when it cannot be read. For `job.py start --memory-gb`."""
        try:
            with open(self.meminfo_path) as f:
                for line in f:
                    if line.startswith('MemTotal:'):
                        return int(math.ceil(int(line.split()[1]) / (1 << 20) / 4.0) * 4)
        except (OSError, ValueError, IndexError):
            pass
        return None

    def memory_short_reason(self, job):
        """Plain-English reason this node has too little memory for `job` (or cannot say), or None."""
        if not job.get('memory_gb'):
            return None
        have = self.memory_gb()
        fits, need = J.memory_ok(job, have)
        if fits:
            return None
        return (f'memory is {have} GB, the job needs {need} GB' if have is not None
                else f'memory cannot be read here, the job needs {need} GB')

    def disk_short_reason(self, job):
        """Plain-English reason this node does not have enough free disk (or memory) for `job`, or None.
        Memory is judged here too so a short node skips and reports the job exactly as for disk (`skipped_disk`)."""
        mem = self.memory_short_reason(job)
        if mem:
            return mem
        if not job.get('disk_gb'):
            return None
        self.look_at_disk()
        if self.disk_total is None:
            return None
        free = max(0.0, self.disk_total - self.disk_used)
        grown = self.disk_growth.get(job['id'], 0.0)
        fits, need = J.disk_ok(job, free, grown)
        if fits:
            return None
        return f'{int(free)} GB free, needs {need} GB ({job["disk_gb"]} GB + room)'

    def proof_selftest_ok(self):
        """True if this node already passed a self-test (post_passed marker) or a done
        post-* self-test job in the job list covers this node."""
        if os.path.isfile(os.path.join(self.data, 'post_passed')):
            return True
        for j in self.jobs.values():
            if j.get('state') != 'done' or j.get('proof'):
                continue
            kind = str(j.get('kind') or '')
            jid = str(j.get('id') or '')
            if (kind.startswith('post-') or jid.startswith('post-')) and (
                not j.get('nodes') or self.node in j['nodes']
            ):
                return True
        return False

    def stay_sec(self):
        """How long a node that found the rest of a job's cells held by others stays up, in seconds. Off (0) unless
        PISOT_JOBS_STAY_FOR_HELD_MIN is set; a crashed node's cells are held for up to 30 minutes, so 35 is the
        value to set (docs/JOBS.md, "Held cells"). Never more than STAY_MAX_MIN."""
        held = LS.effective('PISOT_JOBS_STAY_FOR_HELD_MIN', 0, env=self.env, path=self.live_path)
        return 60.0 * max(0, min(_int_or(held, 0), STAY_MAX_MIN))

    def stay_reason(self):
        """The job whose held cells keep this idle node up, or None. A node that ended a job with 76 would
        otherwise power off after its grace period, while the cells of a node that crashed stay held until
        their lease runs out, and then nobody is awake to take them. Ends at the deadline, when the job is no
        longer on, or when the node takes the job again."""
        now = self.clock()
        for jid, until in list(self.stay_until.items()):
            job = self.jobs.get(jid)
            if now >= until or job is None or job['state'] != 'on' or jid not in self.held:
                del self.stay_until[jid]
                continue
            return jid
        return None

    def open_to_me(self, job):
        """May this node take the job now? Reads S3 only for owned, affine or held jobs."""
        jid = job['id']
        if job['state'] != 'on' or (job['nodes'] and self.node not in job['nodes']):
            return False
        if job.get('proof') and not self.proof_selftest_ok():
            if jid not in self.skipped_post:
                log(f'{jid}: skipping proof job until a self-test job (kind post-fast/post-long) is done for this node')
                self.skipped_post.add(jid)
            return False
        self.skipped_post.discard(jid)
        if self.given_up.get(jid, {}).get('started_ts') == job['started_ts']:
            return False
        if self.clock() < self.not_before.get(jid, 0.0):
            return False
        ref = job.get('same_node_as')
        if ref:
            owner = self.store.owner(ref)
            if owner is not None:
                if owner != self.node:
                    return False
            elif ref not in self.ran_jobs and ref not in self.disk_growth and not self.noted_data_of(ref):
                return False
        short = self.disk_short_reason(job)
        if short:
            if self.skipped_disk.get(jid) != short:
                log(f'{jid}: skipping; {short}')
                self.skipped_disk[jid] = short
            return False
        self.skipped_disk.pop(jid, None)
        if not job['shared']:
            return self.store.owner(jid) in (None, self.node)
        if jid in self.held:
            try:
                done, free = J.queue_state(J.queue_of(self.store.uri, job), **J.lease_args(job))
            except Exception as e:
                log(f'queue of {jid} cannot be read: {e!r}'[:200])
                return False
            if not free and done == self.held[jid]:
                self.not_before[jid] = self.clock() + max(self.poll, RETRY_WAIT_SEC)
                return False
        return True

    def take_table(self, job):
        """The job with its piece table taken (cluster/table_pool_io.py), or None when it must wait.
        Only for a job whose `table` is set; the others never come here."""
        jid = job['id']
        try:
            if self.pool is None:
                self.pool = (self.pool_factory or self.real_pool)()
            name, why = self.pool.take(job, self.node, self.jobs, self.store.nodes())
        except (table_pool_io.PoolUnavailable, J.S3Transient, ValueError) as e:
            name, why = None, str(e)
        if name is None:
            if self.table_wait.get(jid) != why:
                log(f'{jid}: waits for a piece table: {why}')
                self.table_wait[jid] = why
            # Shorter than a node's power-off grace (45 s), so an idle node sees the table free in time.
            self.not_before[jid] = self.clock() + max(self.poll, TABLE_WAIT_SEC)
            return None
        if self.table_wait.pop(jid, None) is not None or job['table'] == 'auto':
            log(f'{jid}: takes piece table {name} ({why})')
        return dict(job, table=name)

    def real_pool(self):
        import boto3
        clients = {}
        def client_for(region):
            if region not in clients:
                clients[region] = boto3.client('dynamodb', region_name=region)
            return clients[region]
        tables = table_pool.known_tables(self.env)
        return table_pool_io.Pool(self.store, tables, lambda: table_pool_io.describe_state(tables, client_for))

    def best(self, above=None):
        """The job to run now; with `above`, only one of higher priority than that."""
        for job in sorted(self.jobs.values(), key=J.order):
            if above is not None and job['priority'] <= above:
                return None
            if (self.job is None or job['id'] != self.job['id']) and self.open_to_me(job):
                return job
        return None

    def reason_to_leave(self):
        now = self.jobs.get(self.job['id'])
        if now is None:
            if self.readable and self.job['id'] not in self.bad:
                return 'its spec is gone'
        else:
            if now['state'] != 'on':
                return f'it is {now["state"]}'
            if now['nodes'] and self.node not in now['nodes']:
                return 'it is no longer for this node'
            if not now['shared'] and self.readable:
                now_t = self.clock()
                if self.child is None or now_t - self._owner_checked_at >= OWNER_CHECK_SEC:
                    self._owner_checked_at = now_t
                    owner = self.store.owner(now['id'])
                    if owner is not None and owner != self.node:
                        return f'owned by {owner}'
            if J.copies_results(now) and not J.copies_results(self.job):
                self.mark_uncopied(now['id'], True)
            self.job = now          # a new priority, budget or restart counts at once
        if self.over_budget(self.job):
            why = f'its budget of ${self.job["budget_usd"]:g} is spent on this node'
            self.give_up(self.job, why)
            return why
        short = self.disk_short_reason(self.job)
        if short:
            self.skipped_disk[self.job['id']] = short
            return f'too little disk ({short})'
        other = self.best(above=self.job['priority'])
        return f'{other["id"]} is more important' if other else None

    # ---- money -----------------------------------------------------------
    def count_cost(self):
        """Add the time since the last look to what this node spent on the job. The amount is
        kept on disk, so a restart of the node does not give the job a new budget; starting
        the job again does (a new started_ts)."""
        now, last = self.clock(), self.spent_at
        self.spent_at = now
        job = self.job
        if job is None or not job['budget_usd'] or last is None or not self.rate:
            return
        old = self.spent.get(job['id'])
        if old is None or old['started_ts'] != job['started_ts']:
            old = {'started_ts': job['started_ts'], 'usd': 0.0, 'estimated_usd': 0.0}
        hours = (now - last) / 3600.0
        price = configured_hourly_usd(self.env)
        estimate = old.get('estimated_usd')
        if estimate is not None and price > 0:
            estimate += hours * price
        else:
            estimate = None     # the ordinary spend of this whole attempt cannot be inferred
        self.spent.pop(job['id'], None)     # so the newest are last, and kept
        self.spent[job['id']] = dict(old, usd=old['usd'] + hours * self.rate, estimated_usd=estimate)
        for k in list(self.spent)[:-DISK_KEEP]:
            del self.spent[k]
        self.save(self.spent_path, self.spent)

    def over_budget(self, job):
        s = self.spent.get(job['id'])
        return bool(job['budget_usd'] and s and s['started_ts'] == job['started_ts']
                    and s['usd'] >= job['budget_usd'])

    # ---- results ---------------------------------------------------------
    def run_dir(self, job):
        return os.path.join(self.data, 'speculative', job['id'])

    def note_data(self, job, state, outcome=None):
        """Write where this job's data lives on this node (S3 `where/<job>@<node>`), so that `job.py where` and
        `--same-node-as` still find it after this node's own short lists have moved on. A proof job keeps its
        work in the proof queue, not in a folder of its own, so it has none. Never holds up the job."""
        record = getattr(self.store, 'record_data', None)
        if job['proof'] or record is None:
            return
        jid, now = job['id'], int(time.time())
        info = {'dir': f'speculative/{jid}', 'gb': math.ceil(self.disk_growth.get(jid, 0.0)),
                'first_ts': int(self.started_at.get(jid, now)), 'last_ts': now, 'state': state,
                'exists': os.path.isdir(self.run_dir(job))}
        if outcome is not None:
            info['outcome'] = outcome
        try:
            record(jid, self.node, info)
        except Exception as e:      # S3 down, a store without the folder: the job goes on
            if jid not in self.data_note_failed:
                self.data_note_failed.add(jid)
                log(f'{jid}: could not note where its data is: {e!r}'[:200])

    def noted_data_of(self, jid):
        """Does S3 say this node holds data of job `jid`? Asked only when its own short lists do not know it."""
        finder = getattr(self.store, 'data_of', None)
        try:
            return finder is not None and self.node in finder(jid)
        except Exception:
            return False

    def note_log_start(self, jid):
        """Remember how long worker.log is, so the copy can include only this job's part of it."""
        if jid not in self.started_at:
            self.started_at[jid] = time.time()
            for old in sorted(self.started_at, key=self.started_at.get)[:-RAN_KEEP]:
                del self.started_at[old]
            self.save(self.started_path, self.started_at)
        try:
            size = os.path.getsize(os.path.join(self.data, 'worker.log'))
        except OSError:
            size = None
        self.log_mark.setdefault(jid, size or 0)        # no worker.log yet (a new node): all of it will be this job's
        if size is not None:
            self.log_from.setdefault(jid, size)

    def last_refusal(self, jid):
        """The reason the program gave when it refused the job (its last `refused:` line in worker.log since
        this process started the job), cleaned of private values and cut short; '' if there is none.
        `job.py list` shows it, so a refusal can be read without a login to the node."""
        start = self.log_mark.get(jid)
        if start is None:
            return ''
        try:
            with open(os.path.join(self.data, 'worker.log'), 'rb') as f:
                size = f.seek(0, os.SEEK_END)
                begin = max(start if start <= size else 0, size - 20000)
                f.seek(begin)
                text = f.read().decode('utf-8', errors='replace')
        except OSError:
            return ''
        found = re.findall(r'^\[(?:program|foreign|pin)\] refused: (.*)$', text, re.M)
        return self.scrub(found[-1].strip())[:240] if found else ''

    def write_log_excerpt(self, job, src):
        """Put what worker.log gained since this process started the job into the run folder, so
        the copy has the worker's own lines (such as the S3 call counts printed when it ends).
        worker.log is shared by every job on the node, so only the part since the start is
        taken, and only its last LOG_EXCERPT_BYTES. A failure here only leaves the excerpt out."""
        start = self.log_from.get(job['id'])
        if start is None:
            return
        path, final = os.path.join(self.data, 'worker.log'), os.path.join(src, LOG_EXCERPT)
        try:
            size = os.path.getsize(path)
            start = 0 if size < start else start        # the log was cut or replaced
            begin = max(start, size - LOG_EXCERPT_BYTES)
            with open(path, 'rb') as f, open(final + '.tmp', 'wb') as out:
                out.write(f'# {self.node} worker.log, bytes {begin} to {size}; '
                          f'{"the start of it was cut" if begin > start else "all of it since this node started the job"}\n'.encode())
                f.seek(begin)
                out.write(self.scrub(f.read().decode('utf-8', errors='replace')).encode('utf-8'))
            os.replace(final + '.tmp', final)
        except OSError as e:
            log(f'{job["id"]}: could not write {LOG_EXCERPT}: {e}')

    def private_values(self):
        """Values of this node's settings that must never be written into a copy."""
        vals = {v for k, v in self.env.items() if PRIVATE_NAME.search(k) and len(v) >= 6}
        for v in list(vals):            # a bucket name is private too, wherever it turns up
            m = re.match(r'(?:s3|gs)://([^/]+)', v)
            if m and len(m.group(1)) >= 6:
                vals.add(m.group(1))
        return sorted(vals, key=len, reverse=True)

    def scrub(self, text):
        for v in self.private_values():
            text = text.replace(v, '***')
        for pattern in PRIVATE_TEXT:
            text = pattern.sub('***', text)
        return text

    def write_settings(self, src):
        """node_settings.txt: the settings that matter for reading a run, with their values; any
        other PISOT_ setting only by name. A failure here only leaves the file out."""
        lines = ['# settings of this node when the job ended (values of private settings are not shown)']
        env = dict(self.env, **self.job_live)      # what the job really got: a live value stands in for the node's own
        if self.job_live:
            lines.append('# from the bucket (docs/LIVE_SETTINGS.md): ' + ', '.join(sorted(self.job_live)))
        for k in sorted(env):
            if not k.startswith('PISOT_'):
                continue
            shown = (k[len('PISOT_'):] in SHOWN_SETTINGS and not PRIVATE_NAME.search(k)
                     and not PRIVATE_VALUE.search(env[k]))
            lines.append(f'{k}={env[k]}' if shown else f'{k}=(set, not shown)')
        self.write_text(os.path.join(src, SETTINGS_FILE), self.scrub('\n'.join(lines) + '\n'))

    def write_journal(self, job, src):
        """journal_excerpt.log: this service's journal since this process started the job. It holds
        what worker.log lacks: the service stopped and started, updates, and the exit statuses.
        Private values are blanked out. The node's user needs the systemd-journal group to read it;
        without that the file says so, and a failure never holds up the job."""
        final = os.path.join(src, JOURNAL_EXCERPT)
        began = self.started_at.get(job['id'])
        if began is None:
            return
        since = (datetime.fromtimestamp(began, timezone.utc) - timedelta(minutes=1)).strftime('%Y-%m-%d %H:%M:%S UTC')
        head = f'# {self.node} journal of pisot-node since {since}'
        try:
            p = subprocess.run(['journalctl', '-u', 'pisot-node', '--since', since, '--no-pager', '-o', 'short-iso'],
                               stdin=subprocess.DEVNULL, capture_output=True, text=True, errors='replace',
                               timeout=JOURNAL_STOP_SEC if self.stop is not None else JOURNAL_SEC, check=False)
            out, err = p.stdout, p.stderr
            # A node that was asked to stop has little time left: the copy has 25 s, the unit 75.
            readable = p.returncode == 0 and out.strip() and 'insufficient permissions' not in err \
                and 'not seeing messages' not in err + out
            if readable:
                out = self.scrub(out)
                if len(out) > JOURNAL_BYTES:
                    out = '[the start of it was cut]\n' + out[-JOURNAL_BYTES:]
                text = f'{head}\n{out}'
            else:
                text = (f'{head}\n# not available: this node\'s user could not read the journal '
                        f'(exit {p.returncode}). The service needs SupplementaryGroups=systemd-journal, '
                        f'or journalctl --user on the PC\'s own node; '
                        f'see docs/JOBS.md, "Follow a job and read its results".\n')
        except (OSError, subprocess.SubprocessError) as e:
            text = f'{head}\n# not available: {type(e).__name__}\n'
        self.write_text(final, text)

    def write_text(self, final, text):
        try:
            with open(final + '.tmp', 'w', encoding='utf-8') as f:
                f.write(text)
            os.replace(final + '.tmp', final)
        except OSError as e:
            log(f'could not write {os.path.basename(final)}: {e}')

    def copy_results(self, job, snapshot=False):
        """Copy the job's run folder to S3, so its report can be read with this machine off.
        A copy that fails is reported (`job.py list`) and never holds up the job.
        snapshot: a copy while the job still runs (its snapshot_min). It gives up sooner, and a failure or a
        success leaves the end-of-job bookkeeping (not_copied, uncopied) alone."""
        src = self.run_dir(job)
        if job['proof'] or not J.copies_results(job):
            return
        if not os.path.isdir(src):
            if not snapshot:
                self.mark_uncopied(job['id'], False)     # nothing here to copy
            return
        self.write_log_excerpt(job, src)
        self.write_settings(src)
        self.write_journal(job, src)
        jid, dest = job['id'], f'{J.results_of(self.store.uri, job["id"])}/{self.node}'
        cmd = ['aws', 's3', 'sync', src, dest, '--only-show-errors', '--no-progress']
        for pattern in NOT_COPIED:
            cmd += ['--exclude', pattern]
        why, begun, asked_at = '', time.monotonic(), None
        limit = min(COPY_SEC, SNAPSHOT_COPY_SEC) if snapshot else COPY_SEC
        try:
            with open(os.path.join(self.data, 'jobs_copy.log'), 'a') as err:
                p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=err, stderr=err)
            while p.poll() is None:
                now = time.monotonic()
                if self.stop is not None and asked_at is None:
                    asked_at = now
                if now - begun > limit or (asked_at is not None and now - asked_at > self.copy_stop_sec):
                    p.kill()
                    p.wait()
                    why = 'it took too long'
                    break
                time.sleep(min(self.tick, 0.2))
            if not why and p.returncode != 0:
                why = f'aws ended with status {p.returncode} (see jobs_copy.log)'
        except OSError as e:
            why = str(e)
        if snapshot:
            made = self.snapshots.setdefault(jid, [0, 0])
            made[1 if why else 0] += 1
            log(f'{jid}: snapshot {sum(made)} of the run folder ' + (
                f'not copied to S3: {why}' if why else f'copied to {dest} in {time.monotonic() - begun:.0f} s'))
        elif why:
            self.not_copied.add(jid)
            log(f'{jid}: the run folder was not copied to S3: {why}; it is in {src} on this node')
        else:
            self.not_copied.discard(jid)
            self.mark_uncopied(jid, False)
            log(f'{jid}: run folder copied to {dest}')

    def mark_uncopied(self, jid, yes):
        """Keep on disk which jobs have started here and not yet had their folder copied, so a node that
        lost power before the job ended can copy it when it starts again (see copy_left_behind)."""
        if yes == (jid in self.uncopied):
            return
        if yes:
            self.uncopied.append(jid)
            del self.uncopied[:-RAN_KEEP]
        else:
            self.uncopied.remove(jid)
        self.save(self.uncopied_path, self.uncopied)

    def copy_left_behind(self):
        """Copy the run folder of a job this node started and never copied, because it lost power or
        crashed before the job ended here, and that this node will not run again: the job is done or
        stopped, or the node was taken off its list. A job that is still on for this node is left:
        it runs again and copies when it ends. Tried once for each job in each run of this process."""
        if not self.uncopied or self.readable is not True:
            return
        for jid in list(self.uncopied):
            job = self.jobs.get(jid)
            if job is None or jid in self.late_tried:
                continue
            if job['state'] == 'on' and (not job['nodes'] or self.node in job['nodes']):
                continue
            self.late_tried.add(jid)
            log(f'{jid}: its run folder was left on this node; copying it now')
            self.copy_results(job)

    def snapshot(self):
        """While a job with snapshot_min runs, copy its run folder to S3 that often, so `job.py results` shows
        partial output of a long test. The first copy comes one interval after the job starts. Not while the
        node is draining or leaving the job."""
        job = self.job
        if job is None or self.child is None or self.asked or self.stop is not None:
            return
        every = job.get('snapshot_min', 0) * self.snapshot_unit_sec
        if not every or job['proof'] or not J.copies_results(job):
            return
        now, last = self.clock(), self.snapshot_at.setdefault(job['id'], self.clock())
        if now - last < every:
            return
        self.snapshot_at[job['id']] = now
        self.copy_results(job, snapshot=True)

    # ---- children --------------------------------------------------------
    def start(self, job):
        """Start run.sh for the job, or without work when job is None."""
        if job is None:
            env = J.child_env(self.env, self.node, 'idle')
            stay = self.stay_reason()
            self.idle_stay = stay is not None
            if self.env.get('PISOT_POWEROFF_WHEN_IDLE', '1') == '1' and not stay:
                env['PISOT_JOB_IDLE'] = '1'
                env['PISOT_JOB_IDLE_WHY'] = ('no job for this node' if self.readable
                                             else 'the job list cannot be read')
            else:
                env['PISOT_HOLD'] = '1'
            log('no job to run'
                + (f'; staying on for at most {(self.stay_until[stay] - self.clock()) / 60:.0f} more min, because '
                   f'other nodes hold cells of {stay} that may be free by then' if stay else ''))
        else:
            # The live job-start settings go in as if node.env held them, so a job's own setting (its worker count) wins.
            # What the job itself sets (its worker count, a test run's PISOT_TEST_WINDOW and the like) is not counted.
            live = LS.start_env(env=self.env, path=self.live_path)
            env = J.job_env(dict(self.env, **live), self.node, self.store.uri, job)
            self.job_live = {k: v for k, v in live.items() if env.get(k) == v and not LS.overridden(k, env)}
            if self.job_live:
                log(f'{job["id"]}: live settings ' + ', '.join(f'{k}={v}' for k, v in sorted(self.job_live.items())))
            kind = J.work_of(job)
            what = (f'program {job["program"][0]} from {job["code"]}' if job['program']
                    else f'{kind} {job[kind]}' if kind != 'search'
                    else f't={job["t_min"]}..{job["t_max"]}')
            log(f'starting {job["id"]}: {what}, '
                f'{"proof" if job["proof"] else "test"}, priority {job["priority"]}'
                + (f', pinned to code {job["pin"][:7]}' if job['pin'] else ''))
            if job['budget_usd']:
                log(f'{job["id"]}: at most ${job["budget_usd"]:g} on this node, at ${self.rate:.2f} an hour'
                    if self.rate else f'{job["id"]}: this machine has no price in its settings, so '
                    f'the budget of ${job["budget_usd"]:g} cannot be kept here')
        self.job, self.asked, self.passed_on = job, False, False
        self.leave_reason = None
        if job is not None:
            jid = job['id']
            self.stay_until.pop(jid, None)
            self.note_log_start(jid)
            if jid in self.ran_jobs:
                self.ran_jobs.remove(jid)
            self.ran_jobs.append(jid)
            del self.ran_jobs[:-RAN_KEEP]
            self.save(self.ran_path, self.ran_jobs)
            self.note_data(job, 'running')
            if not job['proof'] and J.copies_results(job):
                self.mark_uncopied(jid, True)
        self.spent_at = self.clock()
        self._owner_checked_at = self.spent_at
        self.disk_base = None
        self.look_at_disk(force=True)           # the disk as the job finds it
        # A pinned job runs from its own checkout of its commit (job_code.sh makes it, then starts that run.sh);
        # any other job, and the idle run.sh, from this node's own code.
        argv = ['bash', os.path.join(HERE, 'run.sh')]
        if job is not None and job['pin']:
            argv = ['bash', os.path.join(HERE, 'job_code.sh'), self.src, self.data, job['pin']]
        self.child = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL)
        self.child_since = self.clock()
        self.pass_on()              # a stop may have arrived while it was starting
        self.report()

    def look_at_disk(self, force=False):
        """Note how full the data disk is, and how much it has grown since this job started.
        Looks at most every DISK_SAMPLE_SEC. Free space, and the growth per job (the node's
        own record of what a job needed), are for the report and for `job.py list`."""
        now = self.clock()
        if not force and self.disk_seen is not None and now - self.disk_seen < DISK_SAMPLE_SEC:
            return
        self.disk_seen = now
        try:
            u = shutil.disk_usage(self.data)
        except OSError:
            return
        self.disk_total, self.disk_used = u.total / GB, u.used / GB
        if self.job is None:
            self.disk_base = None
            return
        jid = self.job['id']
        if self.disk_base is None or self.disk_base[0] != jid:
            self.disk_base = (jid, self.disk_used)
        grew = max(0.0, self.disk_used - self.disk_base[1])
        if grew > self.disk_growth.get(jid, 0.0):
            self.disk_growth[jid] = grew
            for old in list(self.disk_growth)[:-DISK_KEEP]:
                del self.disk_growth[old]
            self.save(self.disk_path, self.disk_growth)

    def disk_fields(self):
        """The disk part of the report, in whole GB, so it changes only when it matters."""
        if self.disk_total is None:
            return {}
        return {'disk_total_gb': round(self.disk_total),
                'disk_free_gb': int((self.disk_total - self.disk_used) // 5 * 5),
                'disk_job_growth_gb': {k: math.ceil(v) for k, v in self.disk_growth.items()}}

    def memory_fields(self):
        """This machine's memory in GB (rounded up to a multiple of 4) for the report; empty when it cannot be read."""
        mem = self.memory_gb()
        return {} if mem is None else {'memory_gb': mem}

    def wait(self, seconds):
        """The child's exit status, or None if it is still running after `seconds`."""
        end = self.clock() + seconds
        while True:
            self.look_at_disk()
            rc = self.child.poll()
            if rc is not None:
                self.child = None
                return rc
            if self.stop is not None:
                self.pass_on()
            elif self.clock() >= end:
                return None
            time.sleep(self.tick)

    def give_up(self, job, why):
        log(f'{job["id"]}: {why}; this node will not try it again unless it is started again')
        self.given_up[job['id']] = {'started_ts': job['started_ts'], 'why': why}
        self.save(self.given_up_path, self.given_up)

    @staticmethod
    def save(path, obj):
        try:
            with open(path + '.tmp', 'w') as f:
                json.dump(obj, f)
            os.replace(path + '.tmp', path)
        except OSError as e:
            log(f'could not save {os.path.basename(path)}: {e}')

    def attempt_outcome(self, job, rc):
        """Record the reason and the budget calculation before copying results."""
        folder = self.run_dir(job)
        state = JOB_EXIT_OUTCOMES.get(rc)
        reason = self.leave_reason
        if self.over_budget(job) and self.asked and rc != 0:
            state = 'budget exhausted'
        elif self.stop is not None and rc != 0:
            state, reason = 'stopped', f'node received {signal.Signals(self.stop).name}'
        elif self.asked and rc < 0:
            state = 'stopped'
        elif state is None:
            state = 'failed' if self.crashes.get(job['id'], 0) + 1 >= MAX_CRASHES else 'retrying after error'
        elif rc == 2:
            reason = self.last_refusal(job['id']) or state
        elif rc == EXIT_STOPPED and not self.asked:
            reason = 'the node stopped itself'
        outcome = {'started_ts': job['started_ts'], 'ended_ts': int(self.clock()),
                   'status': state, 'reason': self.scrub(reason or state), 'exit_code': rc,
                   'progress': run_progress(folder), 'budget_usd': job['budget_usd']}
        spent = self.spent.get(job['id'], {})
        if spent.get('started_ts') == job['started_ts']:
            outcome.update(guarded_rate_usd=self.rate, guarded_usd=spent['usd'])
            if spent.get('estimated_usd') is not None:
                outcome['estimated_usd'] = spent['estimated_usd']
        if os.path.isdir(os.path.join(folder, 'ckpt')):
            outcome['checkpoint_dir'] = 'ckpt'
        if os.path.isdir(folder):
            attempts = os.path.join(folder, 'attempts')
            try:
                os.makedirs(attempts, exist_ok=True)
                self.save(os.path.join(attempts, f'{job["started_ts"]}.json'), outcome)
            except OSError as e:
                log(f'{job["id"]}: could not save attempt outcome: {e}')
        return outcome

    def ended(self, rc):
        """The child is gone. Returns the loop's own exit status, or None to go on."""
        job, asked = self.job, self.asked
        self.look_at_disk(force=True)           # last look while the job still counts as running
        self.count_cost()
        if job is not None:
            outcome = None if job['proof'] else self.attempt_outcome(job, rc)
            if rc == 0 and not asked:
                self.update_never_ran(job)      # before the copy, so the line is in the result copy
            self.note_data(job, 'ended', outcome)
            self.copy_results(job)              # before the job is marked done: then its results are there
        self.job = None
        if self.stop is not None:
            if job is not None and rc == 0:     # it was finished before the stop: say so now
                self.mark_done(job)
            self.report()
            log('stopped on request')
            return EXIT_STOPPED
        if job is None:
            if asked:
                return None
            if rc == 0:             # the grace period is over and the node is powering off
                return 0
            log(f'the idle run.sh ended with status {rc}')
            time.sleep(self.crash_wait)
            return None
        jid = job['id']
        log(f'{jid} ended with status {rc}')
        if asked and rc < 0:
            # Killed by our own preemption signal before run.sh installed/kept its trap: not a crash.
            return None
        if rc not in JOB_EXIT_OUTCOMES:
            n = self.crashes[jid] = self.crashes.get(jid, 0) + 1
            if n >= MAX_CRASHES:
                self.crashes.pop(jid)
                self.give_up(job, f'{n} crashes, the last with status {rc}')
            else:
                self.not_before[jid] = self.clock() + self.crash_wait
            return None
        self.crashes.pop(jid, None)
        if rc == 2:
            why = self.last_refusal(jid)
            self.give_up(job, f'its settings were refused: {why}' if why
                         else 'its settings were refused (see the lines above)')
        elif rc == EXIT_UNFINISHED:
            self.give_up(job, 'its program ended without a pass (exit 3 or 4, or items skipped in a work list; '
                              'see program.log); '
                              'start it again with --retry when there is more to try '
                              '(items that failed 3 times stay skipped: they need a new job id)')
        elif rc == EXIT_QUARANTINED:
            self.give_up(job, 'cells were dropped after three errors each (see worker.log); the job is not finished; '
                              'start it again with --retry once the cause is fixed')
        elif rc == 75 and not asked:
            self.report()
            log('stopped by the node itself, as at the budget cap')
            return EXIT_STOPPED
        elif rc == EXIT_STRAY:
            log(f'{jid}: another copy of this run is already running on this machine, '
                f'started outside the harness; not starting a second one, trying again later')
            self.not_before[jid] = self.clock() + max(self.poll, RETRY_WAIT_SEC)
        elif rc == 76:
            log(f'{jid}: other nodes hold the remaining cells')
            if self.stay_sec() and jid not in self.stay_until:
                self.stay_until[jid] = self.clock() + self.stay_sec()
            try:
                self.held[jid] = J.queue_state(J.queue_of(self.store.uri, job), **J.lease_args(job))[0]
            except Exception:
                self.held[jid] = -1
            self.not_before[jid] = self.clock() + max(self.poll, RETRY_WAIT_SEC)
        elif rc == 0:
            self.held.pop(jid, None)
            self.stay_until.pop(jid, None)
            self.mark_done(job)
        return None

    def mark_done(self, job):
        jid = job['id']
        try:
            self.store.finish(jid, job['started_ts'])
            log(f'{jid} is done')
        except (J.S3Transient, J.BadJob) as e:   # tried again: the next run ends at once
            log(f'could not mark {jid} done: {e}')
            self.not_before[jid] = self.clock() + max(self.poll, RETRY_WAIT_SEC)

    # ---- housekeeping ----------------------------------------------------
    def head(self):
        p = subprocess.run(['git', '-C', self.src, 'rev-parse', 'HEAD'], capture_output=True,
                           text=True, check=False)
        return p.stdout.strip()

    def update(self):
        """A node may stay up for days, so it looks for new code between jobs as well
        as at each start, by the same rules (update.sh). True: the code changed."""
        if self.clock() - self.updated_at < self.update_sec:
            return False
        self.updated_at = self.clock()
        old = self.head()
        subprocess.run(['bash', os.path.join(HERE, 'update.sh')], env=self.env,
                       stdin=subprocess.DEVNULL, check=False)
        return self.head() != old

    def update_under_job(self):
        """A test fault (docs/JOBS.md, "Fault settings"): once, PISOT_TEST_UPDATE_UNDER_JOB_SEC seconds into a
        pinned job, move this node's code to the newest, while the job keeps running. Only the stray guard is
        switched off, because it would hold the update for the job's own search; every other hold stays, so a
        changed ENUM_Q_VERSION with tasks in flight still keeps the node on its code (never --force). The
        pinned job runs from its own checkout, so nothing under it changes. This loop starts again with the
        new code between jobs. A marker file keeps a stopped and resumed job from doing it twice."""
        job = self.job
        after = job['settings'].get('PISOT_TEST_UPDATE_UNDER_JOB_SEC') if job else None
        if not after or not job['pin']:
            return
        mark = os.path.join(self.data, f'update_under_job_done.{job["id"]}')
        if os.path.exists(mark) or self.clock() - self.child_since < float(after):
            return
        try:
            with open(mark, 'w') as f:
                f.write(str(int(time.time())) + '\n')
        except OSError as e:
            log(f'update under {job["id"]}: cannot write {mark}, so it is not done: {e}')
            return
        old = self.head()
        subprocess.run(['bash', os.path.join(HERE, 'update.sh')], env=dict(self.env, PISOT_STRAY_GUARD='0'),
                       stdin=subprocess.DEVNULL, check=False)
        new = self.head()
        self.updated_at = self.clock()
        if new != old:
            self.restart_when_idle = True
        self.fault_note(f'update under {job["id"]}: update.sh, {after} s after the job started; '
                        f'code {old[:7]} -> {new[:7]}' + ('' if new != old else ' (no newer code, or it was held)'))

    def fault_note(self, text):
        """A line for the journal and for worker.log, which the result copy collects."""
        log('fault hook: ' + text)
        try:
            with open(os.path.join(self.data, 'worker.log'), 'a') as f:
                f.write('fault hook: ' + text + '\n')
        except OSError:
            pass

    def update_never_ran(self, job):
        """A job that asked for an update under it and finished without one says so, so it cannot pass as a test."""
        after = job['settings'].get('PISOT_TEST_UPDATE_UNDER_JOB_SEC')
        if after and job['pin'] and not os.path.exists(os.path.join(self.data, f'update_under_job_done.{job["id"]}')):
            self.fault_note(f'update under {job["id"]} never ran: the job ended less than {after} s after it started')

    def report(self):
        """For `job.py list`. Written on every change and every few minutes."""
        given_up = {k: v for k, v in self.given_up.items()
                    if self.jobs.get(k, {}).get('started_ts') == v.get('started_ts')}
        what = {'state': 'running' if self.job else 'idle',
                # for `job.py wake`: will this node power itself off when it has no job?
                'idle_poweroff': self.env.get('PISOT_POWEROFF_WHEN_IDLE', '1') == '1'
                                 and self.env.get('PISOT_HOLD', '0') != '1'
                                 and not (self.job is None and self.idle_stay),
                'grace_sec': _int_or(LS.effective('PISOT_IDLE_GRACE_SEC', 45, env=self.env, path=self.live_path), 45),
                'job': self.job['id'] if self.job else None,
                'given_up': {k: v['why'] for k, v in given_up.items()},
                'given_up_attempts': {k: v['started_ts'] for k, v in given_up.items()}}
        if self.job:
            what['job_started_ts'] = self.job['started_ts']
        until, stay = grace_state.read(os.path.join(self.data, grace_state.NAME)) if self.job is None else (None, False)
        if until is not None:
            what['grace_until'] = until      # in its grace period: `job.py status`, the picker and the dashboard read this
        elif stay:
            what['grace_stay'] = True        # ... paused by a stay_up file
        if self.bad:
            what['refused'] = {k: str(v)[:200] for k, v in sorted(self.bad.items())[:20]}
        if self.not_copied:
            what['not_copied'] = sorted(self.not_copied)
        waits = {k: v for k, v in self.table_wait.items() if self.jobs.get(k, {}).get('state') == 'on'}
        if waits:
            what['table_wait'] = waits       # job id -> why it waits for a piece table
        if self.skipped_disk:
            what['skipped_disk'] = {k: v for k, v in sorted(self.skipped_disk.items())
                                    if self.jobs.get(k, {}).get('state') == 'on'}
            if not what['skipped_disk']:
                del what['skipped_disk']
        if self.ran_jobs:
            what['ran_jobs'] = list(self.ran_jobs)
        if self.job and not self.job['proof']:
            what['progress'] = run_progress(self.run_dir(self.job))
            if self.job.get('snapshot_min'):
                what['snapshots'] = list(self.snapshots.get(self.job['id'], [0, 0]))   # [copied, failed]
        if self.code is None:
            self.code = self.head()[:12] or '?'
        what['code'] = self.code        # for `job.py list`: which commit this node runs
        live = LS.read_local(self.live_path, env=self.env)
        what['live'] = dict(live['values']) if live else {}     # for `job.py config show`: what this node applies from the bucket
        what['live_job'] = dict(self.job_live)                  # ... and which of those its last job was started with
        what.update(self.disk_fields())
        what.update(self.memory_fields())
        # A change in the disk numbers alone waits for the next regular report, new progress for a
        # minute; anything else goes at once.
        last, at = self.reported
        core = lambda d: {k: v for k, v in d.items() if not k.startswith('disk_') and k != 'progress'}
        if last is not None and core(what) == core(last):
            wait = REPORT_SEC if what.get('progress') == last.get('progress') else PROGRESS_SEC
            if self.clock() - at < wait:
                return
        try:
            if self.store.report(self.node, what):
                self.reported = (what, self.clock())
        except Exception as e:
            log(f'could not report: {e!r}'[:200])

    # ---- the loop --------------------------------------------------------
    def step(self):
        """One round. Returns an exit status, 'restart' for new code, or None."""
        if self.stop is None:
            self.refresh()
            self.refresh_live()
        self.count_cost()
        if self.child is None:
            if self.stop is not None:
                return EXIT_STOPPED
            if self.restart_when_idle:
                return 'restart'     # the code changed under the last job (update_under_job)
            self.copy_left_behind()
            job = self.best()
            if job is not None and self.update():
                return 'restart'
            if self.stop is not None:       # it arrived during the update
                return EXIT_STOPPED
            if job is not None and not job['shared'] and not self.store.claim(job['id'], self.node):
                self.not_before[job['id']] = self.clock() + max(self.poll, RETRY_WAIT_SEC)
                job = None
            if job is not None and job['table']:
                job = self.take_table(job)
            self.start(job)
        elif self.stop is None and not self.asked:
            if self.job is None:
                job = self.best()
                if job is not None:
                    log(f'{job["id"]} is waiting')
                    self.asked = True
                    self.send(signal.SIGTERM)
                elif (self.stay_reason() is not None) != self.idle_stay:
                    log('the wait for held cells is over: idling as usual')
                    self.asked = True       # started again at the next round, now with the usual power-off
                    self.send(signal.SIGTERM)
            else:
                self.update_under_job()
                why = self.reason_to_leave()
                if why:
                    log(f'leaving {self.job["id"]}: {why}')
                    self.leave_reason = why
                    self.asked = True
                    self.send(signal.SIGUSR1)    # patient: running searches save their place
        self.report()
        self.snapshot()
        rc = self.wait(self.poll)
        return None if rc is None else self.ended(rc)

    def run(self):
        for s in (signal.SIGTERM, signal.SIGINT, signal.SIGUSR1):
            signal.signal(s, self.on_signal)
        while True:
            try:
                out = self.step()
            except Exception as e:      # ending here would kill the job without a drain
                log(f'error, going on: {e!r}')
                time.sleep(min(self.poll, 30.0))
                continue
            if out is not None:
                return out


def main():
    env = dict(os.environ)
    data = env.get('PISOT_DATA') or '/var/lib/pisot/data'
    src = env.get('PISOT_SRC') or os.path.abspath(os.path.join(HERE, '..', '..'))
    node = env.get('PISOT_NODE_NAME') or 'node'
    try:
        store = J.JobStore(env.get('PISOT_JOBS', ''))
    except (J.BadJob, RuntimeError) as e:
        log(f'cannot use the job list: {e}')
        return 2
    log(f'{node} takes jobs from the shared list')
    loop = Loop(store, node, env, data, src, poll=float(env.get('PISOT_JOBS_POLL_SEC') or DEFAULT_POLL_SEC),
                crash_wait=float(env.get('PISOT_JOBS_CRASH_WAIT_SEC') or 30),
                update_sec=float(env.get('PISOT_JOBS_UPDATE_SEC') or 600),
                copy_stop_sec=float(env.get('PISOT_JOBS_COPY_STOP_SEC') or COPY_STOP_SEC),
                snapshot_unit_sec=float(env.get('PISOT_JOBS_SNAPSHOT_UNIT_SEC') or 60))
    out = loop.run()
    if out == 'restart':
        log('new code: starting again')
        os.execve('/bin/bash', ['bash', os.path.join(HERE, 'run.sh')], env)
    return out


if __name__ == '__main__':
    sys.exit(main())
