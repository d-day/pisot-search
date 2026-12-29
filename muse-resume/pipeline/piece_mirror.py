"""Piece mirror (Part B, PR-2): test runs only, measurement only.

With PISOT_TEST_PIECE_MIRROR=dynamo a test-run worker (worker.py --test-run with
the run's shared S3 test queue) copies what its unchanged local path did with
each piece into the DynamoDB table of cluster/piece_store_dynamo.py
(DynamoPieceStore: table PISOT_PIECES_TABLE, default pisot-pieces, region
PISOT_PIECES_REGION, default us-east-1), in the piece layout of
cluster/piece_store.py, under the run's own namespace test-runs/<run id>:

  pieces/<cell>/roots.json                     the cell's first queue, once
  pieces/<cell>/out/<pid>.json                 the one commit record
  pieces/<cell>/data/<pid>/<attempt>/q.txt.gz  the attempt's Q lines      } only for
  pieces/<cell>/data/<pid>/<attempt>/surv.jsonl.gz  its survivors        } version 1

A finished (done or partial) piece is ONE write: a version 2 out record with
both gzipped data files inside it, as base64 (piece_store.inline_entry), so
the table's 25 writes/s carry about 25 pieces/s instead of about 8.  Only
when that record would not fit in one DynamoDB item (the store's own size
check, ItemTooLarge, raised before any write, so nothing was written;
commit_out may first have read the cell's roots.json, once per cell) does
the piece go the version 1 way, exactly as before: each data file its own
item, then the record (counter `inline_too_big`).  A split record has no
data and stays one version 1 write.  Records already in the table are never
rewritten; the audit reads both versions.

Every record and data file is one DynamoDB item, written in-process through
botocore over a kept-open connection.  The aws command line (a new process
per call, about 9.7 s per piece measured) is never used for records.  The old
value 1 (the S3 store) is refused with a message that names dynamo.

cluster/audit_cell.py then checks that copy against the local result.

On the version 1 way, a data file whose item would be over DynamoDB's 400 KB
limit is not stored:
the record still commits (with the file's sha256, size and line count) and
says so in `data_skipped` (the list of names) and in the entry ('skipped').
The `data_skipped` counter goes up and one line is printed for the piece;
the audit reports that piece's data as not checked (exit 2), never as
passed.  A roots.json or out record over the limit stops the cell being
mirrored (one printed line); the audit then fails the cell.

Throttling (the table is provisioned at 25 writes/s) is retried in the
writer threads with the store's bounded, jittered backoff, so it never slows
the search; the store's `throttled` counter is in the summary.  If the
writers fall behind and the queue fills, the existing rule applies (below):
the mirror switches off, counts it, prints it, and the audit fails the cell
for the records that are missing.

Nothing here feeds split state, checkpoints, the results file or the queue.
The hooks worker.py calls (cell_loaded, before, after, qcache_finished) run
on its dispatch thread and only READ the worker's state, through JSON or
byte copies: they copy the spec and its children and read the attempt's Q
part file bytes and survivors (before cleanup_split can remove the parts
folder), put one job on a bounded queue and return.

Writers.  A small pool of background writer threads (WRITERS = 4 by default;
PISOT_TEST_PIECE_MIRROR_WRITERS, whole numbers 1..16) takes the jobs from
that one queue, first in, first out.  Each DynamoDB call costs one network
round trip (about 0.18 s from a laptop far from the region), and a finished
piece needed three before version 2 (one now, unless it falls back), so one
writer managed about 2 pieces/s; jobs are for
different pieces and independent, so several run at once.  What stays fixed:
  * per cell, roots.json is created (or checked) exactly once, before any
    piece of the cell commits: the job that carries the cell's first queue
    does it, under a per-cell lock, and the cell's other jobs wait for it
    (before taking a writer slot, so the wait cannot deadlock); each job
    waits on the carrier that was pending when the job was queued, never on
    a later one, and for at most roots_wait seconds (counted as
    roots_wait_timeout and printed when it runs out);
  * a writer that waited for a slot re-checks that the mirror is still on
    before it starts the job (else the job is dropped);
  * per piece, a version 2 record is its only write; on the version 1 way
    its data files are written first, one after the other, and its commit
    record only after both succeeded (or were skipped for size);
  * the one-winner commit, read-backs, identity checks and every error rule
    are the store's, unchanged; a job of a cell that stopped being mirrored
    never starts, and never commits once the cell is skipped;
  * every counter changes under one lock, so the sums below stay exact.
Pieces of a cell may now commit in any order (the audit reads the finished
table, so order never mattered to it).

Back-off.  The table allows about 25 writes/s for the whole fleet, so more
writers only help until it pushes back.  The number of jobs running at once
starts at the writer count, halves (never below 1) when the store reports
throttling or botocore's own retries (DynamoPieceStore.pushback), at most
once per HALVE_GAP seconds, and grows back by one after that many jobs in a
row finish with no push-back, but not until GROW_WAIT x HALVE_GAP seconds
after the last cut (so writers near the table, whose jobs are fast, do not
climb straight back into throttling).  A throttled call itself waits in the store's
jittered backoff; nothing here retries in a loop.

The writers never touch stdout or stderr: their messages wait in a list
that the dispatch thread prints at its next hook, and close() prints before
it returns.  A message a writer makes after close() stopped waiting is
dropped, so a writer still running at interpreter exit cannot make Python
abort.  Besides its jobs, the store and the counters, a writer changes only
the mirror's own `cell_off`, `first_queue` and `roots_ok` (single operations
under the lock), never anything of the worker's.

Any unexpected error, in a hook or in the thread, prints once and switches
the mirror off for the rest of the run (the jobs still queued are dropped and
counted; jobs other writers had already started finish, each committed or
counted once).  If the queue is full (MAX_QUEUE jobs) a hook never waits: the
mirror switches off with "mirror fell behind".  A cell it cannot copy
faithfully (resumed from a checkpoint before its first queue was seen,
finished from the A1 qcache) is skipped with one printed line, never guessed.

A stop with no progress (a resumed piece that stops again at its own cursor,
so its only child is itself) commits nothing: the piece is retried, as after
an atomic timeout, and only the `no_progress` counter goes up.  Such a stop
that did produce Q lines or survivors is an anomaly: it is printed and the
cell is no longer mirrored.

Cost: the dispatch thread pays only for the copies (counter hook_sec).  The
DynamoDB latency, 1 write per piece (3 on the version 1 way; more with read-backs and
throttling retries), lands in the writer threads (counter mirror_sec: the
time of every job added up, so with several writers it can exceed the wall
time).  At the end of the run the
worker waits for the queue to drain, for at most PISOT_TEST_PIECE_MIRROR_DRAIN_SEC
seconds (default DRAIN_SEC = 120, allowed 1..7200), then reports the jobs it
could not write.  When the worker stops because of a signal (worker._STOP)
it waits only STOP_DRAIN_SEC = 10 s, so it still exits before systemd's
TimeoutStopSec (75 s); a further stop signal during either wait ends it at
once.  The threads are daemons, so a stuck DynamoDB call cannot keep the
process alive.  Name few cells (test.sh --cells) all the same: a cell has
hundreds of pieces, and writers far behind the search end the run with
dropped jobs.

After a cut-off wait, a request the writer already sent can still land after
the wait ended.  That cannot corrupt anything (data keys are per attempt, out
records and roots.json are write-once), but the counters freeze when the wait
ends, so they can under-report such late commits; the audit reads the table
and sees them.

Counters: queued = committed + already_committed + dropped + skipped +
in flight + still waiting.  `skipped` counts jobs whose cell stopped being
mirrored; `dropped` counts jobs not written because the mirror was off, a
write failed, or the end-of-run wait ran out; `fell_behind` counts the one
job turned away by a full queue (it was never queued); `data_skipped` counts
data files left out for size (their pieces are committed); `inline_too_big`
counts finished pieces whose version 2 record did not fit, so they went the
version 1 way; `roots_wait_timeout` counts jobs that stopped waiting for
their cell's roots.json after roots_wait seconds; `after_while_off` counts
outcomes turned away while the mirror was off: every outcome the worker
reports after the switch-off (paused and pending_atomic ones too, not only
finished pieces), none of them queued.  It is a diagnostic only: nothing
reads it and it does not feed the audit (a piece the mirror never wrote is
a missing piece there), and queued + fell_behind + after_while_off can be
more than the run's finished pieces.
"""
import atexit, collections, gzip, hashlib, json, os, queue, sys, threading, time, uuid

import q_search

ENV = 'PISOT_TEST_PIECE_MIRROR'
SUMMARY_EVERY = 100          # print the counters every this many commits
MAX_QUEUE = 2000             # jobs waiting for the writer thread before it is 'behind'
DRAIN_SEC = 120              # how long the run's end waits for the writer, by default
DRAIN_ENV = ENV + '_DRAIN_SEC'   # whole seconds, 1..DRAIN_MAX
DRAIN_MAX = 7200
STOP_DRAIN_SEC = 10          # the wait when the worker stops because of a signal
WRITERS = 4                  # writer threads, by default
WRITERS_ENV = ENV + '_WRITERS'   # whole number, 1..WRITERS_MAX
WRITERS_MAX = 16
HALVE_GAP = 1.0              # seconds: one burst of push-back halves the writers once
GROW_WAIT = 5                # no growing back for this many HALVE_GAPs after a cut
ROOTS_WAIT_MIN = 60          # seconds: the least a job waits for its cell's roots.json
_STOP = object()             # put by close(): each writer exits when it reaches it


ON = 'dynamo'                # the one value that turns the mirror on


def requested(env=None):
    env = os.environ if env is None else env
    return env.get(ENV, '').strip() not in ('', '0')


def value_problem(env=None):
    """Refusal message for a PISOT_TEST_PIECE_MIRROR value other than unset,
    0 or dynamo, or None."""
    env = os.environ if env is None else env
    v = env.get(ENV, '').strip()
    if v in ('', '0', ON):
        return None
    if v == '1':
        return (f'{ENV}=1 was the S3 piece store, which is gone: piece records now go to '
                f'DynamoDB only (never through the aws command line). Use {ENV}={ON}, '
                'or 0 for off.')
    return f'{ENV}={v!r}: use {ON} (on) or 0 (off).'


def _pin_aws_lib():
    """Put the node's pinned boto3/botocore folder (PISOT_AWS_LIB_DIR, cluster/node/aws_lib.py)
    first on the path, as cluster/s3_queue.py does.  It must happen before the first botocore
    import: a botocore already loaded from the system (an older one) stays in sys.modules, and
    the pinned boto3 then fails to load on top of it (2026-12-26: "No module named
    'botocore.vendored'", every shared piece-queue test)."""
    d = os.environ.get('PISOT_AWS_LIB_DIR', '')
    if d and d not in sys.path:
        sys.path.insert(0, d)


def botocore_problem():
    """None if botocore (the in-process DynamoDB client) can be imported,
    else the reason in plain words."""
    _pin_aws_lib()
    try:
        import botocore.session      # noqa: F401
        import botocore.config       # noqa: F401
    except Exception as exc:
        return repr(exc)
    return None


def drain_sec(env=None):
    """Seconds the run's end waits for the writer: PISOT_TEST_PIECE_MIRROR_DRAIN_SEC
    (whole seconds, 1..7200) or DRAIN_SEC.  Raises ValueError with a plain
    message for anything else."""
    env = os.environ if env is None else env
    v = env.get(DRAIN_ENV, '').strip()
    if v == '':
        return DRAIN_SEC
    if not v.isdigit() or not 1 <= int(v) <= DRAIN_MAX:
        raise ValueError(f'{DRAIN_ENV}={v!r}: use whole seconds from 1 to {DRAIN_MAX} '
                         f'(default {DRAIN_SEC}).')
    return int(v)


def writers_setting(env=None):
    """Writer threads: PISOT_TEST_PIECE_MIRROR_WRITERS (whole number, 1..16) or
    WRITERS.  Raises ValueError with a plain message for anything else."""
    env = os.environ if env is None else env
    v = env.get(WRITERS_ENV, '').strip()
    if v == '':
        return WRITERS
    if not v.isdigit() or not 1 <= int(v) <= WRITERS_MAX:
        raise ValueError(f'{WRITERS_ENV}={v!r}: use a whole number from 1 to {WRITERS_MAX} '
                         f'(default {WRITERS}).')
    return int(v)


def pool_size(writers):
    """HTTP connections the store's client keeps open.  A writer makes its
    calls one after another, so it has at most one in flight (a version 2
    piece is one call; a version 1 piece is three, in turn): twice the
    writers plus two leaves room to spare, and never fewer than 10."""
    return max(10, 2 * writers + 2)


def check_args(test_run, s3_queue, env=None):
    """Refusal message for PISOT_TEST_PIECE_MIRROR outside a shared test run,
    with a value other than dynamo or 0, a bad drain or writers setting, or without
    botocore; or None.  worker.py calls it before anything runs, so a mirror
    that cannot work stops the worker at start, never mid-run."""
    env = os.environ if env is None else env
    v = env.get(ENV, '').strip()
    if v in ('', '0'):
        return None
    msg = value_problem(env)
    if msg:
        return msg
    if not test_run:
        return (f'{ENV}={ON} is for test runs only: it must never write proof records. '
                'Pass --test-run, or unset it for proof work.')
    if not s3_queue:
        return (f'{ENV}={ON} needs the test run\'s S3 queue (--s3-queue; test.sh '
                '--shared). Unset it for a run that works alone.')
    try:
        drain_sec(env)
        writers_setting(env)
    except ValueError as e:
        return str(e)
    why = botocore_problem()
    if why:
        return (f'{ENV}={ON} needs botocore, the in-process DynamoDB client (records '
                f'never go through the aws command line), but it cannot be imported '
                f'here: {why}. Install it (python3-botocore) or unset {ENV}.')
    return None


def _copy(obj):
    """Deep copy through JSON, so nothing the mirror keeps or sends aliases the
    worker's own lists and dicts."""
    return json.loads(json.dumps(obj))


def research_list(env=None):
    """The research switches that are on, sorted, as ['NAME=value', ...]."""
    s = q_search.research_settings(env)
    return sorted(x for x in s.split(',') if x)


def front_children(queue_after, len_before, parent_was_queued):
    """Specs apply_spec_outcome put at the front of the queue (split or
    resumed): taken by position, because a child can equal its parent."""
    n = len(queue_after) - (len_before - (1 if parent_was_queued else 0))
    return list(queue_after[:max(n, 0)])


def _is_fresh(st):
    """True for a state just made by load_or_init_split: its queue is then the
    cell's first queue.  Every outcome, even a paused one, adds elapsed time,
    so elapsed == 0 with zero counters means nothing has run on it yet."""
    return (not st.get('complete') and not st.get('pending_atomic')
            and st.get('elapsed', 0.0) == 0.0
            and not any(st.get(k, 0) for k in ('subtasks_done', 'splits', 'timeouts',
                                               'Q_count', 'nodes_total'))
            and not st.get('cache_checked'))


def _gz(text):
    return gzip.compress(text.encode('utf-8'), mtime=0)


def _too_big(exc):
    """True if exc is piece_store_dynamo.ItemTooLarge (an item over 400 KB),
    not some other ValueError."""
    mod = sys.modules.get('piece_store_dynamo')
    return mod is not None and isinstance(exc, mod.ItemTooLarge)


def _pushback_of(store):
    """A function giving the store's push-back count (throttling replies and
    botocore retries; it only grows), or 0 for a store that has none."""
    fn = getattr(store, 'pushback', None)
    if callable(fn):
        return fn
    return lambda: 0


class Concurrency:
    """How many jobs may run at once: additive increase, multiplicative
    decrease.  Starts at `top`.  When a job ends and `pushback()` has grown
    since it was last looked at, the limit halves (never below 1), at most
    once per `gap` seconds, so one burst seen by every running job halves it
    once.  After `limit` jobs in a row end with no push-back it grows by one,
    up to `top`, but never within GROW_WAIT gaps of the last cut (near the
    table, jobs are fast and would climb straight back into throttling); a job that started before the last cut never counts toward
    that (it ran at the old, too high, level).  acquire() waits (on a
    condition, never spinning) for a slot and returns a ticket for release()."""

    def __init__(self, top, pushback, gap=HALVE_GAP, clock=time.monotonic):
        self.top = self.limit = self.min_limit = max(1, int(top))
        self.active = 0
        self.cuts = self.grows = 0
        self._pushback, self._gap, self._clock = pushback, gap, clock
        self._seen = self._safe_pushback()
        self._clean = 0
        self._last_cut = None
        self._epoch = 0             # goes up at every cut
        self._cv = threading.Condition()

    def _safe_pushback(self):
        try:
            return int(self._pushback())
        except Exception:
            return 0

    def acquire(self):
        with self._cv:
            while self.active >= self.limit:
                self._cv.wait()
            self.active += 1
            return self._epoch

    def release(self, ticket):
        cur = self._safe_pushback()
        with self._cv:
            self.active -= 1
            if cur > self._seen:
                self._seen = cur
                self._clean = 0
                now = self._clock()
                if self._last_cut is None or now - self._last_cut >= self._gap:
                    self._last_cut = now
                    if self.limit > 1:
                        self.limit = max(1, self.limit // 2)
                        self.cuts += 1
                        self._epoch += 1
                        self.min_limit = min(self.min_limit, self.limit)
            elif ticket != self._epoch:
                pass                # started before the last cut: no evidence either way
            else:
                self._clean += 1
                if (self.limit < self.top and self._clean >= self.limit
                        and (self._last_cut is None
                             or self._clock() - self._last_cut >= GROW_WAIT * self._gap)):
                    self.limit += 1
                    self.grows += 1
                    self._clean = 0
            self._cv.notify_all()


class PieceMirror:
    """Copies piece outcomes to a PieceStore.  See the module docstring."""

    def __init__(self, store, ps, test_run, caps, trace_k=2, host='', log=print,
                 max_queue=MAX_QUEUE, drain=DRAIN_SEC, stop_state=None, writers=WRITERS,
                 inline=True):
        self.store = store          # cluster/piece_store_dynamo.DynamoPieceStore
        self.ps = ps                # the piece_store module (pid_of, make_identity)
        self.inline = bool(inline)  # try a finished piece as one version 2 record first
        self.test_run = test_run
        self.caps = dict(caps)
        self.trace_k = trace_k
        self.host = host
        self.log = log
        self.on = True
        self.first_queue = {}       # dispatch thread: key -> first queue, until queued
        self.roots_ok = set()       # writers: keys whose roots.json agrees
        self.cell_off = {}          # key -> why this cell is not mirrored
        self.n = {'roots_created': 0, 'roots_existed': 0, 'committed': 0,
                  'already_committed': 0, 'no_progress': 0, 'cells_skipped': 0, 'bytes': 0,
                  'queued': 0, 'dropped': 0, 'skipped': 0, 'fell_behind': 0,
                  'max_queue_depth': 0, 'jobs_done': 0, 'data_skipped': 0,
                  'inline_too_big': 0, 'roots_wait_timeout': 0, 'after_while_off': 0,
                  'hook_sec': 0.0, 'mirror_sec': 0.0}
        self.drain = drain          # the normal end-of-run wait (seconds)
        # Longest a job waits for its cell's roots.json to be settled by an
        # earlier job: the end-of-run wait, but never under ROOTS_WAIT_MIN
        # (a throttled roots.json write can take a while) nor over DRAIN_MAX.
        self.roots_wait = min(max(float(drain), ROOTS_WAIT_MIN), DRAIN_MAX)
        self.stop_state = stop_state  # worker._STOP: 'sig' set on a stop signal, 'count' of them
        self._lock = threading.Lock()
        self._jobs = queue.Queue(maxsize=max_queue)
        self._msgs = collections.deque()   # writer messages, printed by the dispatch thread
        self._closing = threading.Event()
        self._closed = False        # close() has begun: a second close() does nothing
        self._muted = False         # close() stopped waiting: the writer's messages are dropped
        self._frozen = False        # the wait ran out: counters no longer change
        self._tls = threading.local()   # .writer is True in writer and helper threads
        self._cell_locks = {}       # key -> lock: roots.json is settled once per cell
        self._roots_pending = {}    # key -> Event, set once the cell's first job settled roots
        writers = int(writers)
        if not 1 <= writers <= WRITERS_MAX:
            raise ValueError(f'writers={writers}: use 1..{WRITERS_MAX}')
        self.writers = writers
        self._gate = Concurrency(writers, _pushback_of(store))
        self._threads = [threading.Thread(target=self._run, name=f'piece-mirror-writer-{i}',
                                          daemon=True) for i in range(writers)]
        self._thread = self._threads[0]
        for t in self._threads:
            t.start()

    # ---- safety -----------------------------------------------------------
    def _count(self, k, v=1):
        """Add to a counter under the lock; returns its new value, or None
        once the counters are frozen."""
        with self._lock:
            if not self._frozen:
                self.n[k] += v
                return self.n[k]
            return None

    def _say(self, msg):
        """Print on the dispatch thread; from a writer, only queue the line
        (dropped once close() stopped waiting): writers never touch stdio."""
        if getattr(self._tls, 'writer', False):
            if not self._muted:
                self._msgs.append(msg)
            return
        self._flush()
        self.log(msg, flush=True)

    def _flush(self):
        """Dispatch thread: print the writer's queued messages."""
        while True:
            try:
                msg = self._msgs.popleft()
            except IndexError:
                return
            self.log(msg, flush=True)

    def _disable(self, msg):
        with self._lock:
            was, self.on = self.on, False
        if was:
            self._say(f'piece mirror disabled: {msg}; the search goes on unchanged')

    def _skip_cell(self, key, why):
        with self._lock:
            if key in self.cell_off:
                return
            self.cell_off[key] = why
            if not self._frozen:
                self.n['cells_skipped'] += 1
        self.first_queue.pop(key, None)
        self._say(f'piece mirror: {self._cell(key)} not mirrored: {why}')

    def _guarded(self, where, fn, *a):
        """Run a hook on the dispatch thread: never raises, time goes to hook_sec.
        When the mirror is off it still prints what the writer left (such as
        the line saying why it switched off), then does nothing; an `after`
        hook it turns away is counted in after_while_off, outcomes turned
        away while the mirror was off (any outcome, finished or not; decided
        on the same read of `on` as the turning away, so every outcome the
        worker reports is either seen by _after or counted here, never
        neither).  A diagnostic only: it does not feed the audit."""
        if self._closed:
            return None
        if not self.on:
            if where == 'after':
                self._count('after_while_off')
            try:
                self._flush()
            except Exception:
                pass
            return None
        t0 = time.perf_counter()
        try:
            self._flush()
            return fn(*a)
        except Exception as exc:          # never let measurement break the search
            self._disable(f'{where} failed: {exc!r}')
            return None
        finally:
            self._count('hook_sec', time.perf_counter() - t0)

    def summary(self):
        with self._lock:
            n = dict(self.n, on=self.on)
        sc = getattr(self.store, 'counters', None)
        if isinstance(sc, dict) and 'throttled' in sc:
            n['throttled'] = sc['throttled']      # DynamoDB throttling replies, all retried
        if isinstance(sc, dict) and 'sdk_retried' in sc:
            n['sdk_retried'] = sc['sdk_retried']  # retries botocore made inside calls
        g = self._gate
        n['writers'], n['writers_now'], n['writers_min'], n['writer_cuts'] = \
            g.top, g.limit, g.min_limit, g.cuts
        n['hook_sec'], n['mirror_sec'] = round(n['hook_sec'], 3), round(n['mirror_sec'], 3)
        return (f'piece mirror: hook_sec={n["hook_sec"]} (dispatch thread) '
                f'mirror_sec={n["mirror_sec"]} (writer threads, added up) '
                + json.dumps(n, sort_keys=True))

    def _estimate(self, jobs):
        """Plain words: how long `jobs` more writes would take at the rate so
        far, with as many running at once as the writers do now."""
        with self._lock:
            done, sec = self.n['jobs_done'], self.n['mirror_sec']
        if not done:
            return 'no write has finished yet, so there is no estimate'
        per = sec / done / max(1, self._gate.limit)
        return f'at {per:.2f}s per job so far they need about {jobs * per:.0f}s more'

    # ---- writer thread ----------------------------------------------------
    def _enqueue(self, job):
        try:
            self._jobs.put_nowait(job)
        except queue.Full:
            self._count('fell_behind')
            waiting = self._jobs.qsize()
            self._disable(f'mirror fell behind: {waiting} jobs waiting for DynamoDB '
                          f'({self._estimate(waiting)}). Mirror fewer cells (test.sh '
                          f'--cells); {DRAIN_ENV} only sets how long the end of the run '
                          'waits for the writer')
            return False
        with self._lock:
            self.n['queued'] += 1
            self.n['max_queue_depth'] = max(self.n['max_queue_depth'], self._jobs.qsize())
        return True

    def _wait_for_roots(self, job):
        """A writer, before taking a slot: a job waits for the event that was
        pending for its cell when the job was QUEUED (job['wait_for'], set by
        _queue_job): the one of the last earlier job carrying the cell's
        first queue, which settles roots.json.  So no piece of the cell can
        commit, or look for roots.json, before it exists.  That job is
        earlier in the queue, and it waits only on jobs earlier still, so
        this cannot deadlock (a later carrier's event is never waited on by
        an earlier job).

        The wait is bounded (roots_wait seconds) so a lost event can never
        strand a writer: when it runs out, the job is counted in
        roots_wait_timeout, one line says so, and the job goes on; it then
        finds roots.json or skips the cell (commit_out refuses a cell
        without one), never guesses."""
        ev = job.get('wait_for')
        if ev is None or ev.wait(self.roots_wait):
            return
        job['roots_wait_ran_out'] = True
        if self._count('roots_wait_timeout') == 1:
            self._say(f'piece mirror: {self._cell(job["key"])} piece {job["pid"]} waited '
                      f'{self.roots_wait:g}s for its cell\'s roots.json to be settled and '
                      'goes on without it (counted as roots_wait_timeout from now on)')

    def _run(self):
        """A writer thread.  Never prints, never raises (see the docstring)."""
        self._tls.writer = True
        while True:
            try:
                job = self._jobs.get(timeout=0.2)
            except queue.Empty:
                if self._closing.is_set():
                    return
                continue
            except BaseException:
                return
            if job is _STOP:
                self._jobs.task_done()
                try:
                    self._jobs.put_nowait(_STOP)   # pass it on: every writer stops
                except BaseException:
                    pass
                return
            try:
                self._wait_for_roots(job)
                if not self.on:
                    self._count('dropped')
                    continue
                ticket = self._gate.acquire()
                if not self.on or self._frozen:
                    # Switched off (or the end-of-run wait ran out) while this
                    # writer waited for a slot: start nothing new.
                    self._gate.release(ticket)
                    self._count('dropped')
                    continue
                t0 = time.perf_counter()
                try:
                    self._write(job)
                except Exception as exc:  # never raise into the worker
                    self._count('dropped')
                    self._disable(f'writer failed: {exc!r}')
                finally:
                    self._gate.release(ticket)
                    self._count('jobs_done')
                    self._count('mirror_sec', time.perf_counter() - t0)
            except BaseException:
                return
            finally:
                ev = job.get('roots_ready')
                if ev is not None:
                    ev.set()        # however it ended, the cell's other jobs may go
                self._jobs.task_done()

    def close_at_exit(self):
        """Registered with atexit by build(): the configured wait at a normal
        end, STOP_DRAIN_SEC when the worker stops because of a signal."""
        stop = self.stop_state
        by_signal = stop is not None and stop.get('sig') is not None
        self.close(min(self.drain, STOP_DRAIN_SEC) if by_signal else self.drain,
                   why='the worker is stopping on a signal' if by_signal else 'end of run')

    def close(self, timeout=DRAIN_SEC, why='end of run'):
        """Let the writers finish the queued jobs, for at most `timeout`
        seconds (less if a further stop signal arrives), then print the
        counters.  Never raises, never waits longer.  A second call does nothing."""
        if self._closed:
            return
        self._closed = True
        try:
            self._closing.set()
            try:
                self._jobs.put_nowait(_STOP)   # wakes the writers at once when done
            except queue.Full:
                pass                           # they see _closing once the queue is empty
            stop = self.stop_state
            signals = (stop or {}).get('count', 0)
            end = time.monotonic() + timeout
            cut = ''
            while True:
                alive = [t for t in self._threads if t.is_alive()]
                if not alive:
                    break
                left_sec = end - time.monotonic()
                if left_sec <= 0:
                    cut = f'after {timeout:g}s ({why})'
                    break
                alive[0].join(min(0.2, left_sec))
                if stop is not None and stop.get('count', 0) > signals:
                    cut = 'on a further stop signal'
                    break
            self._muted = True
            if cut:
                with self._lock:
                    # Every queued job ends in exactly one of these counters,
                    # so the rest are in flight or still waiting.
                    n = self.n
                    left = max(n['queued'] - n['committed'] - n['already_committed']
                               - n['dropped'] - n['skipped'], 0)
                    n['dropped'] += left
                    self.on = False
                    self._frozen = True
                self._flush()
                self.log(f'piece mirror: writer still busy {cut}; {left} job(s) not written '
                         f'(dropped); {self._estimate(left)}. Raise {DRAIN_ENV} '
                         f'(1..{DRAIN_MAX} s) or mirror fewer cells', flush=True)
            self._flush()
            self.log(self.summary(), flush=True)
        except Exception:
            pass

    # ---- identity ---------------------------------------------------------
    @staticmethod
    def _cell(key):
        case, t, delta, L = key
        return f'{case}_{t}_d{delta}_L{L}'      # reconcile.label: the queue's key text

    def identity(self, key):
        case, t, delta, L = key
        mode = q_search._enum_q_mode(case, delta)
        research = research_list()
        return self.ps.make_identity(
            enum_q_version=q_search.ENUM_Q_VERSION,
            # ckpt_sync.CheckpointSync._expected_compat: what decides whether
            # one node's checkpoint may resume another's.
            # An opaque string (piece_store requires one).
            code_id=json.dumps([q_search.ENUM_Q_VERSION, self.trace_k, mode,
                                ','.join(research)], separators=(',', ':')),
            mode=mode, trace_k=self.trace_k, split_depth=q_search._split_depth(t),
            research=research, caps=self.caps)

    # ---- entry points (called by worker.py on its dispatch thread) ---------
    def cell_loaded(self, key, st):
        """Right after load_or_init_split: remember the first queue of a fresh cell."""
        return self._guarded('cell_loaded', self._cell_loaded, key, st)

    def _cell_loaded(self, key, st):
        if key in self.cell_off:
            return
        if _is_fresh(st):
            self.first_queue[key] = _copy(st['queue'])

    def before(self, st, res):
        """Before apply_spec_outcome: what is needed to find the children after it."""
        return self._guarded('before', lambda: (len(st['queue']), res.get('spec') in st['queue']))

    def qcache_finished(self, key):
        """The cell was finished from the A1 qcache: it has no pieces to copy."""
        return self._guarded('qcache_finished', self._skip_cell, key,
                             'finished from the A1 qcache, so it has no pieces')

    def after(self, key, st, res, status, pre):
        """After apply_spec_outcome (and before the cell can be finished and its
        parts cleaned up): copy this attempt's outcome and queue it."""
        return self._guarded('after', self._after, key, st, res, status, pre)

    def _after(self, key, st, res, status, pre):
        """Dispatch thread: copies only, then one job on the queue."""
        if key in self.cell_off or pre is None:
            return
        outcome = res.get('status')
        if outcome == 'done' and status in ('subtask_done', 'complete'):
            kind = 'done'
        elif outcome == 'resumed' and status == 'resumed':
            kind = 'partial'
        elif outcome in ('timeout', 'error') and status == 'split':
            kind = 'split'
        else:
            return       # paused, pending_atomic: nothing was committed locally
        case, t, delta, L = key
        spec = _copy(res['spec'])
        pid = self.ps.pid_of(spec)
        children = [] if kind == 'done' else _copy(front_children(st['queue'], *pre))
        if any(self.ps.pid_of(c) == pid for c in children):
            # Never committed (piece_store.validate_out refuses it): the piece
            # stays queued and is retried.
            if kind != 'partial' or children != [spec] or res.get('Q_count') \
                    or res.get('survivors'):
                self._skip_cell(key, f'piece {pid} lists itself as a child but is not a '
                                     f'plain stop with no progress ({kind}, '
                                     f'{len(children)} children, Q={res.get("Q_count")}, '
                                     f'survivors={len(res.get("survivors") or [])})')
                return
            self._count('no_progress')
            if self.n['no_progress'] == 1:
                self._say(f'piece mirror: {self._cell(key)} piece {pid} stopped with no '
                          'progress; nothing committed, it is retried (counted as '
                          'no_progress from now on)')
            return
        q_bytes = surv_json = None
        if kind != 'split':
            # Read now: once the cell finishes, cleanup_split removes its parts.
            path = os.path.join(q_search._parts_dir(case, t, delta, L),
                                q_search._spec_tag(res['spec']) + '.txt')
            try:
                with open(path, 'rb') as f:
                    q_bytes = f.read()
            except OSError as exc:
                self._skip_cell(key, f'piece {pid}: its Q part file is unreadable ({exc!r})')
                return
            surv_json = json.dumps(res.get('survivors') or [])
        split_depth = q_search._split_depth(t)
        job = {
            'key': key, 'kind': kind, 'pid': pid, 'spec': spec, 'children': children,
            'cursor': _copy(res.get('resume_cursor')) if kind == 'partial' else None,
            # The depth the local call really used: apply_spec_outcome splits
            # with _split_depth(t) or 3, and continues with _split_depth(t).
            'split_depth': (split_depth or 3) if kind == 'split' else split_depth,
            'identity': self.identity(key), 'first_queue': self.first_queue.pop(key, None),
            'q_bytes': q_bytes, 'surv_json': surv_json,
            'Q_count': res.get('Q_count', 0), 'nodes': res.get('nodes', 0)}
        self._queue_job(key, job)

    def _queue_job(self, key, job):
        """Dispatch thread: put one job on the queue; the job carrying a
        cell's first queue gets the event its cell's later jobs wait for."""
        ready = None
        # What this job waits for is fixed now, at queue time: the event of
        # the last earlier carrier of the cell's first queue (or nothing).
        job['wait_for'] = self._roots_pending.get(key)
        if job['first_queue'] is not None:
            # This job writes roots.json; the cell's later jobs wait for it
            # (registered before it is queued, so they always see it).
            ready = job['roots_ready'] = threading.Event()
            self._roots_pending[key] = ready
        if not self._enqueue(job) and ready is not None:
            ready.set()

    # ---- the work (writer thread) ------------------------------------------
    def _cell_lock(self, key):
        with self._lock:
            lk = self._cell_locks.get(key)
            if lk is None:
                lk = self._cell_locks[key] = threading.Lock()
            return lk

    def _ensure_roots(self, key, ident, queue_=None, absent_why=None):
        """roots.json of the cell is created or checked once (per-cell lock;
        a writer that waited finds the answer already there).  absent_why:
        why the cell is skipped if roots.json is absent (default: resumed
        from a checkpoint)."""
        if key in self.roots_ok:
            return True
        with self._cell_lock(key):
            if key in self.roots_ok:
                return True
            if key in self.cell_off:
                return False
            return self._settle_roots(key, ident, queue_, absent_why)

    def _settle_roots(self, key, ident, queue_, absent_why=None):
        cell = self._cell(key)
        if queue_ is None:
            have = self.store.get_roots(cell)
            if have is None:
                self._skip_cell(key, absent_why or ('resumed from a checkpoint before the '
                                                    'mirror saw its first queue, and no '
                                                    'roots.json exists'))
                return False
            if have.get('identity') != ident:
                self._skip_cell(key, 'roots.json in DynamoDB has another identity')
                return False
            self.roots_ok.add(key)
            self._count('roots_existed')
            return True
        try:
            r = self.store.put_roots(cell, ident, queue_)
        except ValueError as exc:
            if not _too_big(exc):
                raise
            self._skip_cell(key, f'its roots.json does not fit in one DynamoDB item ({exc})')
            return False
        if r == 'exists_different':
            self._skip_cell(key, 'roots.json in DynamoDB differs from this node\'s first queue')
            return False
        self._count('roots_created' if r == 'created' else 'roots_existed')
        self.roots_ok.add(key)
        return True

    def _write(self, job):
        key, kind, pid = job['key'], job['kind'], job['pid']
        if key in self.cell_off:
            self._count('skipped')
            return
        if kind != 'split':
            q_text = job['q_bytes'].decode('utf-8')
            n_q = sum(1 for ln in q_text.splitlines() if ln.strip())
            if n_q != job['Q_count']:
                self._skip_cell(key, f'piece {pid}: {n_q} Q lines in its part file, '
                                     f'{job["Q_count"]} reported')
                self._count('skipped')
                return
            surv = json.loads(job['surv_json'])
            surv_text = ''.join(json.dumps(s, sort_keys=True) + '\n' for s in surv)
        why = None
        if job.get('roots_wait_ran_out'):
            # Its carrier (the earlier job with the cell's first queue) had not
            # settled roots.json in time: fail closed, and say so.
            why = (f'the job carrying its first queue had not settled roots.json after '
                   f'{self.roots_wait:g}s (roots_wait), and no roots.json exists')
        ok = self._ensure_roots(key, job['identity'], job['first_queue'], absent_why=why)
        ready = job.get('roots_ready')
        if ready is not None:
            ready.set()             # roots settled: the cell's other jobs may go now
        if not ok:
            self._count('skipped')
            return
        cell = self._cell(key)
        attempt = uuid.uuid4().hex[:12]
        data, skipped, blobs = [], [], []
        if kind != 'split':
            blobs = [(name, _gz(text), n_lines)
                     for name, text, n_lines in (('q.txt.gz', q_text, n_q),
                                                 ('surv.jsonl.gz', surv_text, len(surv)))]
        if blobs and self.inline:
            # One write: the data files inside the record (version 2).
            inline = []
            for name, blob, n_lines in blobs:
                ent = self.ps.inline_entry(name, blob)
                if ent['lines'] != n_lines:
                    raise RuntimeError(f'{name} of {pid}: inline_entry counted '
                                       f'{ent["lines"]} lines, expected {n_lines}')
                inline.append(ent)
            rec = self._record(job, cell, attempt, self.ps.INLINE_VERSION, inline, len(surv))
            try:
                if self._commit(key, cell, pid, attempt, rec):
                    self._count('bytes', sum(len(b) for _, b, _ in blobs))
                return
            except ValueError as exc:
                if not (_too_big(exc) or 'uncompressed' in str(exc).lower() or 'unpack' in str(exc).lower()):
                    raise
            # Nothing was written (no write happens before the size check;
            # commit_out may have read roots.json, once per cell): the
            # version 1 way below, exactly as before.
            self._count('inline_too_big')
        if blobs:
            for name, blob, n_lines in blobs:
                try:
                    ent = dict(self.store.put_data(cell, pid, attempt, name, blob))
                except ValueError as exc:
                    if not _too_big(exc):
                        raise
                    # Not stored: the record still says what the file was, so
                    # the tree stays whole and the audit can say "not checked".
                    ent = {'name': name, 'key': self.ps.data_name(cell, pid, attempt, name),
                           'sha256': hashlib.sha256(blob).hexdigest(), 'bytes': len(blob),
                           'lines': n_lines, 'skipped': 'too big for one DynamoDB item'}
                    skipped.append(name)
                    self._count('data_skipped')
                else:
                    if ent.get('lines') != n_lines:
                        raise RuntimeError(f'{name} of {pid}: put_data counted '
                                           f'{ent.get("lines")} lines, expected {n_lines}')
                    self._count('bytes', len(blob))
                data.append(ent)
            if skipped:
                sizes = ', '.join(f'{d["name"]} {d["bytes"]} bytes' for d in data
                                  if d.get('skipped'))
                self._say(f'piece mirror: {cell} piece {pid}: {sizes} not stored (over the '
                          f'DynamoDB item limit); the piece is committed with data_skipped, '
                          f'and the audit reports its data as not checked')
        rec = self._record(job, cell, attempt, 1, data, len(surv) if kind != 'split' else 0)
        if skipped:
            rec['data_skipped'] = skipped
        try:
            self._commit(key, cell, pid, attempt, rec)
        except ValueError as exc:
            if not _too_big(exc):
                raise
            self._skip_cell(key, f'piece {pid}: its record does not fit in one DynamoDB '
                                 f'item ({exc})')
            self._count('skipped')

    def _record(self, job, cell, attempt, version, data, n_surv):
        """The out record of a job, version 1 (data entries name their items)
        or 2 (data entries carry their bytes)."""
        kind = job['kind']
        return {'v': version, 'kind': kind, 'pid': job['pid'], 'spec': job['spec'],
                'cell': cell, 'attempt': attempt, 'identity': job['identity'],
                'cursor': job['cursor'], 'split_depth': job['split_depth'],
                'children': [{'pid': self.ps.pid_of(c), 'spec': c} for c in job['children']],
                'data': data,
                'Q_count': job['Q_count'] if kind != 'split' else 0,
                'survivors': n_surv if kind != 'split' else 0,
                'nodes': job['nodes'] if kind != 'split' else 0,
                'host': self.host, 'ts': int(time.time())}

    def _commit(self, key, cell, pid, attempt, rec):
        """The one conditional put of the record (store.commit_out), counted.
        False if the cell stopped being mirrored first (counted as skipped).
        ItemTooLarge (nothing written) is left to the caller."""
        if key in self.cell_off:
            # Another writer stopped mirroring this cell while this job ran
            # (its data files were written, for version 1): nothing of the
            # cell commits after that.
            self._count('skipped')
            return False
        result, stored = self.store.commit_out(cell, rec)
        if result == 'committed':
            c = self._count('committed')
            if c is not None and c % SUMMARY_EVERY == 0:
                self._say(self.summary())
        else:
            self._count('already_committed')
            self._say(f'piece mirror: {cell} piece {pid} was already committed (attempt '
                      f'{(stored or {}).get("attempt")}); attempt {attempt} is not recorded')
        return True


def maybe_build(s3q, test_run, caps, trace_k=2, host='', log=print, env=None, stop_state=None,
                client=None):
    """What worker.py calls: None (no thread, no piece_store import) unless
    the setting asks for a mirror and there is a queue; else build().  A
    value other than dynamo (such as the old 1) is reported and refused here
    too, never mapped to dynamo (worker.py has already refused it at start
    through check_args)."""
    if s3q is None or not requested(env):
        return None
    msg = value_problem(env)
    if msg:
        log(f'piece mirror not started: {msg}', flush=True)
        return None
    return build(s3q, test_run, caps, trace_k=trace_k, host=host, log=log, env=env,
                 stop_state=stop_state, client=client)


def build(s3q, test_run, caps, trace_k=2, host='', log=print, env=None, stop_state=None,
          client=None):
    """A PieceMirror writing to DynamoDB (DynamoPieceStore, namespace
    test-runs/<test_run>) for this worker, or None.  `client` is a botocore
    DynamoDB client (tests pass a fake); None makes one in-process.  Never
    raises: a mirror that cannot start is reported and left off."""
    try:
        segments = s3q.prefix.rstrip('/').split('/')
        if segments[-2:] != ['test-runs', test_run]:
            raise RuntimeError(f'queue prefix {s3q.prefix!r} is not this test run\'s')
        cluster = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                               '..', '..', 'cluster'))
        if cluster not in sys.path:
            sys.path.insert(0, cluster)
        import piece_store
        import piece_store_dynamo
        drain = drain_sec(env)          # checked at startup by check_args
        writers = writers_setting(env)  # so is this
        store = piece_store_dynamo.DynamoPieceStore(namespace=f'test-runs/{test_run}',
                                                    client=client, host=host,
                                                    max_pool_connections=pool_size(writers))
        m = PieceMirror(store, piece_store, test_run, caps,
                        trace_k=trace_k, host=host, log=log, drain=drain,
                        stop_state=stop_state, writers=writers)
    except Exception as exc:
        log(f'piece mirror not started: {exc!r}; the search goes on unchanged', flush=True)
        return None
    log(f'piece mirror on: copying piece outcomes to DynamoDB table {store.table} '
        f'({store.region}) under {store.namespace}/pieces/ '
        f'(test run, measurement only), drain up to {drain}s at the end '
        f'({min(drain, STOP_DRAIN_SEC)}s on a stop signal), {writers} writer thread(s) '
        f'that halve on throttling', flush=True)

    # Every way the worker ends (normal end, SystemExit after a signal or a
    # refusal, max_subtasks return) runs atexit: drain, then print counters.
    atexit.register(m.close_at_exit)
    return m
