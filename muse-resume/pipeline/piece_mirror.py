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
hashing and every S3 call happen in that thread.  Besides its jobs, the store
and the counters, the writer changes only the mirror's own `cell_off` and
`first_queue` dicts (through _skip_cell, single dict operations), never
anything of the worker's.

The writer never touches stdout or stderr: its messages wait in a list that
the dispatch thread prints at its next hook, and close() prints before it
returns.  A message the writer makes after close() stopped waiting is
dropped, so a writer still running at interpreter exit cannot make Python
abort.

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
seconds (default DRAIN_SEC = 120, allowed 1..7200), then reports the jobs it
could not write.  When the worker stops because of a signal (worker._STOP)
it waits only STOP_DRAIN_SEC = 10 s, so it still exits before systemd's
TimeoutStopSec (75 s); a further stop signal during either wait ends it at
once.  The thread is a daemon, so a stuck S3 call cannot keep the process
alive.  Name few cells (test.sh --cells) all the same: a cell has hundreds
of pieces, and a writer far behind the search ends the run with dropped jobs.

After a cut-off wait, an aws CLI child started by the writer can still land
its write after the worker has exited.  That cannot corrupt anything (data
keys are per attempt, out records and roots.json are write-once), but the
counters freeze when the wait ends, so they can under-report such late
commits; the audit reads S3 and sees them.  A cut-off CLI write can also
leave its piece_put_* temporary file in /tmp.

Counters: queued = committed + already_committed + dropped + skipped +
in flight + still waiting.  `skipped` counts jobs whose cell stopped being
mirrored; `dropped` counts jobs not written because the mirror was off, a
write failed, or the end-of-run wait ran out; `fell_behind` counts the one
job turned away by a full queue (it was never queued).
"""
import atexit, collections, gzip, json, os, queue, sys, threading, time, uuid

import q_search

ENV = 'PISOT_TEST_PIECE_MIRROR'
SUMMARY_EVERY = 100          # print the counters every this many commits
MAX_QUEUE = 2000             # jobs waiting for the writer thread before it is 'behind'
DRAIN_SEC = 120              # how long the run's end waits for the writer, by default
DRAIN_ENV = ENV + '_DRAIN_SEC'   # whole seconds, 1..DRAIN_MAX
DRAIN_MAX = 7200
STOP_DRAIN_SEC = 10          # the wait when the worker stops because of a signal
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
                 max_queue=MAX_QUEUE, drain=DRAIN_SEC, stop_state=None):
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
                  'queued': 0, 'dropped': 0, 'skipped': 0, 'fell_behind': 0,
                  'max_queue_depth': 0, 'jobs_done': 0, 'hook_sec': 0.0, 'mirror_sec': 0.0}
        self.drain = drain          # the normal end-of-run wait (seconds)
        self.stop_state = stop_state  # worker._STOP: 'sig' set on a stop signal, 'count' of them
        self._lock = threading.Lock()
        self._jobs = queue.Queue(maxsize=max_queue)
        self._msgs = collections.deque()   # writer messages, printed by the dispatch thread
        self._closing = threading.Event()
        self._closed = False        # close() has begun: a second close() does nothing
        self._muted = False         # close() stopped waiting: the writer's messages are dropped
        self._frozen = False        # the wait ran out: counters no longer change
        self._thread = threading.Thread(target=self._run, name='piece-mirror-writer',
                                        daemon=True)
        self._thread.start()

    # ---- safety -----------------------------------------------------------
    def _count(self, k, v=1):
        with self._lock:
            if not self._frozen:
                self.n[k] += v

    def _say(self, msg):
        """Print on the dispatch thread; from the writer, only queue the line
        (dropped once close() stopped waiting): the writer never touches stdio."""
        if threading.current_thread() is self._thread:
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
        """Run a hook on the dispatch thread: never raises, time goes to hook_sec."""
        if not self.on or self._closed:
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
        n['hook_sec'], n['mirror_sec'] = round(n['hook_sec'], 3), round(n['mirror_sec'], 3)
        return (f'piece mirror: hook_sec={n["hook_sec"]} (dispatch thread) '
                f'mirror_sec={n["mirror_sec"]} (writer thread) ' + json.dumps(n, sort_keys=True))

    def _estimate(self, jobs):
        """Plain words: how long `jobs` more writes would take at the rate so far."""
        with self._lock:
            done, sec = self.n['jobs_done'], self.n['mirror_sec']
        if not done:
            return 'no write has finished yet, so there is no estimate'
        per = sec / done
        return f'at {per:.2f}s per job so far they need about {jobs * per:.0f}s more'

    # ---- writer thread ----------------------------------------------------
    def _enqueue(self, job):
        try:
            self._jobs.put_nowait(job)
        except queue.Full:
            self._count('fell_behind')
            waiting = self._jobs.qsize()
            self._disable(f'mirror fell behind: {waiting} jobs waiting for S3 '
                          f'({self._estimate(waiting)}). Mirror fewer cells (test.sh '
                          f'--cells); {DRAIN_ENV} only sets how long the end of the run '
                          'waits for the writer')
            return
        with self._lock:
            self.n['queued'] += 1
            self.n['max_queue_depth'] = max(self.n['max_queue_depth'], self._jobs.qsize())

    def _run(self):
        """The writer thread.  Never prints, never raises (see the docstring)."""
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
                return
            t0 = time.perf_counter()
            try:
                if not self.on:
                    self._count('dropped')
                    continue
                try:
                    self._write(job)
                except Exception as exc:  # never raise into the worker
                    self._count('dropped')
                    self._disable(f'writer failed: {exc!r}')
                finally:
                    self._count('jobs_done')
                    self._count('mirror_sec', time.perf_counter() - t0)
            except BaseException:
                return
            finally:
                self._jobs.task_done()

    def close_at_exit(self):
        """Registered with atexit by build(): the configured wait at a normal
        end, STOP_DRAIN_SEC when the worker stops because of a signal."""
        stop = self.stop_state
        by_signal = stop is not None and stop.get('sig') is not None
        self.close(STOP_DRAIN_SEC if by_signal else self.drain,
                   why='the worker is stopping on a signal' if by_signal else 'end of run')

    def close(self, timeout=DRAIN_SEC, why='end of run'):
        """Let the writer finish the queued jobs, for at most `timeout`
        seconds (less if a further stop signal arrives), then print the
        counters.  Never raises, never waits longer.  A second call does nothing."""
        if self._closed:
            return
        self._closed = True
        try:
            self._closing.set()
            try:
                self._jobs.put_nowait(_STOP)   # wakes the writer at once when done
            except queue.Full:
                pass                           # it sees _closing once the queue is empty
            stop = self.stop_state
            signals = (stop or {}).get('count', 0)
            end = time.monotonic() + timeout
            cut = ''
            while self._thread.is_alive():
                left_sec = end - time.monotonic()
                if left_sec <= 0:
                    cut = f'after {timeout:g}s ({why})'
                    break
                self._thread.join(min(0.2, left_sec))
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
        if not self._ensure_roots(key, job['identity'], job['first_queue']):
            self._count('skipped')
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
                self._say(self.summary())
        else:
            self._count('already_committed')
            self._say(f'piece mirror: {cell} piece {pid} was already committed (attempt '
                      f'{(stored or {}).get("attempt")}); attempt {attempt} is not recorded')


def maybe_build(s3q, test_run, caps, trace_k=2, host='', log=print, env=None, stop_state=None):
    """What worker.py calls: None (no thread, no piece_store import) unless
    the setting asks for a mirror and there is a queue; else build()."""
    if s3q is None or not requested(env):
        return None
    return build(s3q, test_run, caps, trace_k=trace_k, host=host, log=log, env=env,
                 stop_state=stop_state)


def build(s3q, test_run, caps, trace_k=2, host='', log=print, env=None, stop_state=None):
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
                        trace_k=trace_k, host=host, log=log, drain=drain,
                        stop_state=stop_state)
    except Exception as exc:
        log(f'piece mirror not started: {exc!r}; the search goes on unchanged', flush=True)
        return None
    log(f'piece mirror on: copying piece outcomes to {s3q.prefix}/pieces/ '
        f'(test run, measurement only), drain up to {drain}s at the end '
        f'({STOP_DRAIN_SEC}s on a stop signal)', flush=True)

    # Every way the worker ends (normal end, SystemExit after a signal or a
    # refusal, max_subtasks return) runs atexit: drain, then print counters.
    atexit.register(m.close_at_exit)
    return m
