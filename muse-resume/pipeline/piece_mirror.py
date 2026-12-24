"""Piece mirror (Part B, PR-2): test runs only, measurement only.

With PISOT_TEST_PIECE_MIRROR=1 a test-run worker (worker.py --test-run with the
run's S3 test queue) copies what its unchanged local path did with each piece
into S3, in the piece layout of cluster/piece_store.py:

  pieces/<cell>/roots.json                     the cell's first queue, once
  pieces/<cell>/data/<pid>/<attempt>/q.txt.gz  the attempt's Q lines
  pieces/<cell>/data/<pid>/<attempt>/surv.jsonl.gz  its survivors
  pieces/<cell>/out/<pid>.json                 the one commit record

cluster/audit_cell.py then checks that copy against the local result.

Nothing here feeds split state, checkpoints, the results file or the queue:
every entry point only reads the worker's state, runs inside a try/except,
and on any unexpected error prints once and switches the mirror off for the
rest of the run.  A cell it cannot copy faithfully (resumed from a checkpoint
before its first queue was seen, finished from the A1 qcache) is skipped with
one printed line, never guessed.

A stop with no progress (a resumed piece that stops again at its own cursor,
so its only child is itself) commits nothing: the piece is retried, as after
an atomic timeout, and only the `no_progress` counter goes up.  Such a stop
that did produce Q lines or survivors is an anomaly: it is printed and the
cell is no longer mirrored.

The writes are synchronous, in the worker's dispatch loop: about 3 S3 calls
per piece (two data files and the commit record, plus roots.json once per
cell), about 1 s each on the aws CLI path, and a cell has hundreds of pieces.
So a mirrored run should name few cells (test.sh --cells), and its timings
are slower and not representative.  A stuck S3 call blocks the loop for up to
piece_store's retry limit (3 tries, with aws CLI timeouts of 120-300 s each,
so several minutes) before it fails and the mirror switches itself off.
"""
import atexit, gzip, json, os, sys, time, uuid

import q_search

ENV = 'PISOT_TEST_PIECE_MIRROR'
SUMMARY_EVERY = 100          # print the counters every this many commits


def requested(env=None):
    env = os.environ if env is None else env
    return env.get(ENV, '').strip() not in ('', '0')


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

    def __init__(self, store, ps, test_run, caps, trace_k=2, host='', log=print):
        self.store = store          # cluster/piece_store.PieceStore
        self.ps = ps                # the piece_store module (pid_of, make_identity)
        self.test_run = test_run
        self.caps = dict(caps)
        self.trace_k = trace_k
        self.host = host
        self.log = log
        self.on = True
        self.first_queue = {}       # key -> first queue, kept until roots are written
        self.roots_ok = set()       # keys whose roots.json is in place and agrees
        self.cell_off = {}          # key -> why this cell is not mirrored
        self.n = {'roots_created': 0, 'roots_existed': 0, 'committed': 0,
                  'already_committed': 0, 'no_progress': 0, 'cells_skipped': 0, 'bytes': 0,
                  'mirror_sec': 0.0}

    # ---- safety -----------------------------------------------------------
    def _disable(self, where, exc):
        if self.on:
            self.on = False
            self.log(f'piece mirror disabled ({where} failed: {exc!r}); the search '
                     'goes on unchanged', flush=True)

    def _skip_cell(self, key, why):
        if key not in self.cell_off:
            self.cell_off[key] = why
            self.first_queue.pop(key, None)
            self.n['cells_skipped'] += 1
            self.log(f'piece mirror: {self._cell(key)} not mirrored: {why}', flush=True)

    def _guarded(self, where, fn, *a):
        if not self.on:
            return None
        t0 = time.perf_counter()
        try:
            return fn(*a)
        except Exception as exc:          # never let measurement break the search
            self._disable(where, exc)
            return None
        finally:
            self.n['mirror_sec'] += time.perf_counter() - t0

    def summary(self):
        n = dict(self.n, mirror_sec=round(self.n['mirror_sec'], 3), on=self.on)
        return 'piece mirror: ' + json.dumps(n, sort_keys=True)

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

    # ---- entry points (called by worker.py) -------------------------------
    def cell_loaded(self, key, st):
        """Right after load_or_init_split: remember the first queue of a fresh cell."""
        return self._guarded('cell_loaded', self._cell_loaded, key, st)

    def _cell_loaded(self, key, st):
        if key in self.cell_off or key in self.roots_ok:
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
        parts cleaned up): copy this attempt's outcome."""
        return self._guarded('after', self._after, key, st, res, status, pre)

    # ---- the work ---------------------------------------------------------
    def _ensure_roots(self, key):
        if key in self.roots_ok:
            return True
        cell = self._cell(key)
        ident = self.identity(key)
        queue = self.first_queue.get(key)
        if queue is None:
            have = self.store.get_roots(cell)
            if have is None:
                self._skip_cell(key, 'resumed from a checkpoint before the mirror saw '
                                     'its first queue, and no roots.json exists')
                return False
            if have.get('identity') != ident:
                self._skip_cell(key, 'roots.json in S3 has another identity')
                return False
            self.roots_ok.add(key)
            self.n['roots_existed'] += 1
            return True
        r = self.store.put_roots(cell, ident, queue)
        if r == 'exists_different':
            self._skip_cell(key, 'roots.json in S3 differs from this node\'s first queue')
            return False
        self.n['roots_created' if r == 'created' else 'roots_existed'] += 1
        self.first_queue.pop(key, None)
        self.roots_ok.add(key)
        return True

    def _after(self, key, st, res, status, pre):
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
            self.n['no_progress'] += 1
            if self.n['no_progress'] == 1:
                self.log(f'piece mirror: {self._cell(key)} piece {pid} stopped with no '
                         'progress; nothing committed, it is retried (counted as '
                         'no_progress from now on)', flush=True)
            return
        # Read the attempt's Q lines and survivors now: once the cell finishes,
        # cleanup_split removes its parts folder.
        q_text = surv_text = None
        if kind != 'split':
            path = os.path.join(q_search._parts_dir(case, t, delta, L),
                                q_search._spec_tag(res['spec']) + '.txt')
            try:
                with open(path) as f:
                    q_text = f.read()
            except OSError as exc:
                self._skip_cell(key, f'piece {pid}: its Q part file is unreadable ({exc!r})')
                return
            n_q = sum(1 for ln in q_text.splitlines() if ln.strip())
            if n_q != res.get('Q_count'):
                self._skip_cell(key, f'piece {pid}: {n_q} Q lines in its part file, '
                                     f'{res.get("Q_count")} reported')
                return
            surv = _copy(res.get('survivors') or [])
            surv_text = ''.join(json.dumps(s, sort_keys=True) + '\n' for s in surv)
        if not self._ensure_roots(key):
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
                self.n['bytes'] += len(blob)
                data.append(ent)
        split_depth = q_search._split_depth(t)
        rec = {'v': 1, 'kind': kind, 'pid': pid, 'spec': spec, 'cell': cell,
               'attempt': attempt, 'identity': self.identity(key),
               'cursor': _copy(res.get('resume_cursor')) if kind == 'partial' else None,
               # The depth the local call really used: apply_spec_outcome splits
               # with _split_depth(t) or 3, and continues with _split_depth(t).
               'split_depth': (split_depth or 3) if kind == 'split' else split_depth,
               'children': [{'pid': self.ps.pid_of(c), 'spec': c} for c in children],
               'data': data,
               'Q_count': res.get('Q_count', 0) if kind != 'split' else 0,
               'survivors': len(surv) if kind != 'split' else 0,
               'nodes': res.get('nodes', 0) if kind != 'split' else 0,
               'host': self.host, 'ts': int(time.time())}
        result, stored = self.store.commit_out(cell, rec)
        if result == 'committed':
            self.n['committed'] += 1
            if self.n['committed'] % SUMMARY_EVERY == 0:
                self.log(self.summary(), flush=True)
        else:
            self.n['already_committed'] += 1
            self.log(f'piece mirror: {cell} piece {pid} was already committed (attempt '
                     f'{(stored or {}).get("attempt")}); attempt {attempt} is not recorded',
                     flush=True)


def build(s3q, test_run, caps, trace_k=2, host='', log=print):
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
        m = PieceMirror(piece_store.PieceStore(s3q), piece_store, test_run, caps,
                        trace_k=trace_k, host=host, log=log)
    except Exception as exc:
        log(f'piece mirror not started: {exc!r}; the search goes on unchanged', flush=True)
        return None
    log(f'piece mirror on: copying piece outcomes to {s3q.prefix}/pieces/ '
        '(test run, measurement only)', flush=True)

    def _final():
        try:
            log(m.summary(), flush=True)
        except Exception:
            pass
    atexit.register(_final)
    return m
