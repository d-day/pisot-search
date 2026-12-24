"""Piece mirror (Part B, PR-2): test runs only, measurement only.

With PISOT_TEST_PIECE_MIRROR=1 a test-run worker (worker.py --test-run with the
run's S3 test queue) copies what its unchanged local path did with each piece
into S3, in the piece layout of cluster/piece_store.py:

  pieces/<cell>/roots.json                     the cell's first queue, once
  pieces/<cell>/data/<pid>/<attempt>/q.txt.gz  the attempt's Q lines
  pieces/<cell>/data/<pid>/<attempt>/surv.jsonl.gz  its survivors
  pieces/<cell>/out/<pid>.json                 the one commit record

cluster/audit_cell.py then checks that copy against the local result.

Nothing here feeds split state, checkpoints, the results file or the queue.
The hooks worker.py calls (cell_loaded, before, after, qcache_finished) run
on its dispatch thread and only READ the worker's state, through JSON or
byte copies: they copy the spec and its children and read the attempt's Q
part file bytes and survivors (before cleanup_split can remove the parts
folder), put one job on a bounded queue and return.  ONE background writer
thread per mirror takes the jobs in order (first in, first out), so for each
cell roots.json comes first, and every piece's data files come before its
commit record, and pieces commit in the order they finished.  Compression,
hashing and every S3 call happen in that thread.

Any unexpected error, in a hook or in the thread, prints once and switches
the mirror off for the rest of the run (the jobs still queued are dropped and
counted).  If the queue is full (MAX_QUEUE jobs) a hook never waits: the
mirror switches off with "mirror fell behind".  A cell it cannot copy
faithfully (resumed from a checkpoint before its first queue was seen,
finished from the A1 qcache) is skipped with one printed line, never guessed.

A stop with no progress (a resumed piece that stops again at its own cursor,
so its only child is itself) commits nothing: the piece is retried, as after
an atomic timeout, and only the `no_progress` counter goes up.  Such a stop
that did produce Q lines or survivors is an anomaly: it is printed and the
cell is no longer mirrored.

Cost: the dispatch thread pays only for the copies (counter hook_sec).  The
S3 latency, about 3 calls per piece at about 1 s each on the aws CLI path,
lands in the writer thread (counter mirror_sec).  At the end of the run the
worker waits for the queue to drain, for at most PISOT_TEST_PIECE_MIRROR_DRAIN_SEC
seconds (default DRAIN_SEC = 120, allowed 1..7200), then reports the
jobs it could not write; the thread is a daemon, so a stuck S3 call cannot
keep the process alive.  Name few cells (test.sh --cells) all the same: a
cell has hundreds of pieces, and a writer far behind the search ends the run
with dropped jobs.
"""
import atexit, gzip, json, os, queue, sys, threading, time, uuid

import q_search

ENV = 'PISOT_TEST_PIECE_MIRROR'
SUMMARY_EVERY = 100          # print the counters every this many commits
MAX_QUEUE = 2000             # jobs waiting for the writer thread before it is 'behind'
DRAIN_SEC = 120              # how long the run's end waits for the writer, by default
DRAIN_ENV = ENV + '_DRAIN_SEC'   # whole seconds, 1..DRAIN_MAX
DRAIN_MAX = 7200
_STOP = object()             # put by close(): the writer exits when it reaches it


def requested(env=None):
    env = os.environ if env is None else env
    return env.get(ENV, '').strip() not in ('', '0')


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


def check_args(test_run, s3_queue, env=None):
    """Refusal message for PISOT_TEST_PIECE_MIRROR outside a shared test run, or None."""
    env = os.environ if env is None else env
    v = env.get(ENV, '').strip()
    if v in ('', '0'):
        return None
    if v != '1':
        return f'{ENV}={v!r}: use 1 (on) or 0 (off).'
    if not test_run:
        return (f'{ENV}=1 is for test runs only: it must never write into a proof '
                'queue. Pass --test-run, or unset it for proof work.')
    if not s3_queue:
        return (f'{ENV}=1 needs the test run\'s S3 queue (--s3-queue; test.sh '
                '--shared). Unset it for a run that works alone.')
    try:
        drain_sec(env)
    except ValueError as e:
        return str(e)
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


class PieceMirror:
    """Copies piece outcomes to a PieceStore.  See the module docstring."""

    def __init__(self, store, ps, test_run, caps, trace_k=2, host='', log=print,
                 max_queue=MAX_QUEUE):
        self.store = store          # cluster/piece_store.PieceStore
        self.ps = ps                # the piece_store module (pid_of, make_identity)
        self.test_run = test_run
        self.caps = dict(caps)
        self.trace_k = trace_k
        self.host = host
        self.log = log
        self.on = True
        self.first_queue = {}       # dispatch thread: key -> first queue, until queued
        self.roots_ok = set()       # writer thread: keys whose roots.json agrees
        self.cell_off = {}          # key -> why this cell is not mirrored
        self.n = {'roots_created': 0, 'roots_existed': 0, 'committed': 0,
                  'already_committed': 0, 'no_progress': 0, 'cells_skipped': 0, 'bytes': 0,
                  'queued': 0, 'dropped': 0, 'fell_behind': 0, 'max_queue_depth': 0,
                  'hook_sec': 0.0, 'mirror_sec': 0.0}
        self._lock = threading.Lock()
        self._jobs = queue.Queue(maxsize=max_queue)
        self._closing = threading.Event()
        self._closed = False
        self._busy = False
        self._thread = threading.Thread(target=self._run, name='piece-mirror-writer',
                                        daemon=True)
        self._thread.start()

    # ---- safety -----------------------------------------------------------
    def _count(self, k, v=1):
        with self._lock:
            self.n[k] += v

    def _disable(self, msg):
        with self._lock:
            was, self.on = self.on, False
        if was:
            self.log(f'piece mirror disabled: {msg}; the search goes on unchanged', flush=True)

    def _skip_cell(self, key, why):
        with self._lock:
            if key in self.cell_off:
                return
            self.cell_off[key] = why
            self.n['cells_skipped'] += 1
        self.first_queue.pop(key, None)
        self.log(f'piece mirror: {self._cell(key)} not mirrored: {why}', flush=True)

    def _guarded(self, where, fn, *a):
        """Run a hook on the dispatch thread: never raises, time goes to hook_sec."""
        if not self.on or self._closed:
            return None
        t0 = time.perf_counter()
        try:
            return fn(*a)
        except Exception as exc:          # never let measurement break the search
            self._disable(f'{where} failed: {exc!r}')
            return None
        finally:
            self._count('hook_sec', time.perf_counter() - t0)

    def summary(self):
        with self._lock:
            n = dict(self.n, on=self.on)
        n['hook_sec'], n['mirror_sec'] = round(n['hook_sec'], 3), round(n['mirror_sec'], 3)
        return (f'piece mirror: hook_sec={n["hook_sec"]} (dispatch thread) '
                f'mirror_sec={n["mirror_sec"]} (writer thread) ' + json.dumps(n, sort_keys=True))

    # ---- writer thread ----------------------------------------------------
    def _enqueue(self, job):
        try:
            self._jobs.put_nowait(job)
        except queue.Full:
            self._count('fell_behind')
            self._count('dropped')
            self._disable(f'mirror fell behind: {self._jobs.qsize()} jobs waiting for S3')
            return
        with self._lock:
            self.n['queued'] += 1
            self.n['max_queue_depth'] = max(self.n['max_queue_depth'], self._jobs.qsize())

    def _run(self):
        """The writer thread.  Touches only its jobs, the store and counters."""
        while True:
            try:
                job = self._jobs.get(timeout=0.2)
            except queue.Empty:
                if self._closing.is_set():
                    return
                continue
            try:
                if job is _STOP:
                    return
                if not self.on:
                    self._count('dropped')
                    continue
                self._busy = True
                t0 = time.perf_counter()
                try:
                    self._write(job)
                except Exception as exc:  # never raise into the worker
                    self._disable(f'writer failed: {exc!r}')
                finally:
                    self._busy = False
                    self._count('mirror_sec', time.perf_counter() - t0)
            finally:
                self._jobs.task_done()

    def close(self, timeout=DRAIN_SEC):
        """Let the writer finish the queued jobs, for at most `timeout`
        seconds, then print the counters.  Never raises, never waits longer."""
        if self._closed:
            return
        self._closed = True
        try:
            self._closing.set()
            stop_in = False
            try:
                self._jobs.put_nowait(_STOP)   # wakes the writer at once when done
                stop_in = True
            except queue.Full:
                pass                           # it sees _closing once the queue is empty
            self._thread.join(timeout)
            if self._thread.is_alive():
                left = max(self._jobs.qsize() - stop_in, 0) + (1 if self._busy else 0)
                self._count('dropped', left)
                with self._lock:
                    self.on = False
                self.log(f'piece mirror: writer still busy after {timeout:g}s; {left} '
                         'job(s) not written (dropped)', flush=True)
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
                self.log(f'piece mirror: {self._cell(key)} piece {pid} stopped with no '
                         'progress; nothing committed, it is retried (counted as '
                         'no_progress from now on)', flush=True)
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
        self._enqueue({
            'key': key, 'kind': kind, 'pid': pid, 'spec': spec, 'children': children,
            'cursor': _copy(res.get('resume_cursor')) if kind == 'partial' else None,
            # The depth the local call really used: apply_spec_outcome splits
            # with _split_depth(t) or 3, and continues with _split_depth(t).
            'split_depth': (split_depth or 3) if kind == 'split' else split_depth,
            'identity': self.identity(key), 'first_queue': self.first_queue.pop(key, None),
            'q_bytes': q_bytes, 'surv_json': surv_json,
            'Q_count': res.get('Q_count', 0), 'nodes': res.get('nodes', 0)})

    # ---- the work (writer thread) ------------------------------------------
    def _ensure_roots(self, key, ident, queue_=None):
        if key in self.roots_ok:
            return True
        cell = self._cell(key)
        if queue_ is None:
            have = self.store.get_roots(cell)
            if have is None:
                self._skip_cell(key, 'resumed from a checkpoint before the mirror saw '
                                     'its first queue, and no roots.json exists')
                return False
            if have.get('identity') != ident:
                self._skip_cell(key, 'roots.json in S3 has another identity')
                return False
            self.roots_ok.add(key)
            self._count('roots_existed')
            return True
        r = self.store.put_roots(cell, ident, queue_)
        if r == 'exists_different':
            self._skip_cell(key, 'roots.json in S3 differs from this node\'s first queue')
            return False
        self._count('roots_created' if r == 'created' else 'roots_existed')
        self.roots_ok.add(key)
        return True

    def _write(self, job):
        key, kind, pid = job['key'], job['kind'], job['pid']
        if key in self.cell_off:
            return
        if kind != 'split':
            q_text = job['q_bytes'].decode('utf-8')
            n_q = sum(1 for ln in q_text.splitlines() if ln.strip())
            if n_q != job['Q_count']:
                self._skip_cell(key, f'piece {pid}: {n_q} Q lines in its part file, '
                                     f'{job["Q_count"]} reported')
                return
            surv = json.loads(job['surv_json'])
            surv_text = ''.join(json.dumps(s, sort_keys=True) + '\n' for s in surv)
        if not self._ensure_roots(key, job['identity'], job['first_queue']):
            return
        cell = self._cell(key)
        attempt = uuid.uuid4().hex[:12]
        data = []
        if kind != 'split':
            for name, text, n_lines in (('q.txt.gz', q_text, n_q),
                                        ('surv.jsonl.gz', surv_text, len(surv))):
                blob = _gz(text)
                ent = dict(self.store.put_data(cell, pid, attempt, name, blob))
                if ent.get('lines') != n_lines:
                    raise RuntimeError(f'{name} of {pid}: put_data counted '
                                       f'{ent.get("lines")} lines, expected {n_lines}')
                self._count('bytes', len(blob))
                data.append(ent)
        rec = {'v': 1, 'kind': kind, 'pid': pid, 'spec': job['spec'], 'cell': cell,
               'attempt': attempt, 'identity': job['identity'], 'cursor': job['cursor'],
               'split_depth': job['split_depth'],
               'children': [{'pid': self.ps.pid_of(c), 'spec': c} for c in job['children']],
               'data': data,
               'Q_count': job['Q_count'] if kind != 'split' else 0,
               'survivors': len(surv) if kind != 'split' else 0,
               'nodes': job['nodes'] if kind != 'split' else 0,
               'host': self.host, 'ts': int(time.time())}
        result, stored = self.store.commit_out(cell, rec)
        if result == 'committed':
            self._count('committed')
            if self.n['committed'] % SUMMARY_EVERY == 0:
                self.log(self.summary(), flush=True)
        else:
            self._count('already_committed')
            self.log(f'piece mirror: {cell} piece {pid} was already committed (attempt '
                     f'{(stored or {}).get("attempt")}); attempt {attempt} is not recorded',
                     flush=True)


def build(s3q, test_run, caps, trace_k=2, host='', log=print, env=None):
    """A PieceMirror for this worker, or None.  Never raises: a mirror that
    cannot start is reported and left off."""
    try:
        segments = s3q.prefix.rstrip('/').split('/')
        if segments[-2:] != ['test-runs', test_run]:
            raise RuntimeError(f'queue prefix {s3q.prefix!r} is not this test run\'s')
        cluster = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                               '..', '..', 'cluster'))
        if cluster not in sys.path:
            sys.path.insert(0, cluster)
        import piece_store
        drain = drain_sec(env)          # checked at startup by check_args
        m = PieceMirror(piece_store.PieceStore(s3q), piece_store, test_run, caps,
                        trace_k=trace_k, host=host, log=log)
    except Exception as exc:
        log(f'piece mirror not started: {exc!r}; the search goes on unchanged', flush=True)
        return None
    log(f'piece mirror on: copying piece outcomes to {s3q.prefix}/pieces/ '
        f'(test run, measurement only), drain up to {drain}s at the end', flush=True)

    # Every way the worker ends (normal end, SystemExit after a signal or a
    # refusal, max_subtasks return) runs atexit: drain, then print counters.
    atexit.register(m.close, drain)
    return m
