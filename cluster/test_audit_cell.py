"""Tests for the piece mirror (muse-resume/pipeline/piece_mirror.py) and the
audit that checks it (cluster/audit_cell.py), Part B PR-2.

A small real cell (A5.0.2: six first pieces, split depth 4) is run through the
real q_search functions (load_or_init_split, apply_spec_outcome, and through
them _split_spec and _continue_specs) with made-up attempt results in place of
enum_q, exactly in the order worker.py calls them. No enum_q and no S3: the
store is the in-memory bucket of cluster/test_piece_store.py.

Run:  python3 -m unittest cluster.test_audit_cell -v
Needs sympy and mpmath (q_search imports them); skipped with a message if not.
"""
import functools, gzip, json, os, shutil, subprocess, sys, tempfile, threading, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.join(os.path.dirname(HERE), 'muse-resume', 'pipeline')
for _p in (HERE, PIPELINE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    import q_search
except ImportError as e:  # pragma: no cover
    q_search = None
    _SKIP = f'q_search needs {e} (pip install -r cluster/requirements.txt)'
else:
    _SKIP = None
    import audit_cell
    import piece_mirror
    import piece_store
    from piece_store import PieceStore, pid_of
    from s3_queue import S3WorkQueue
    from test_piece_store import PieceBucket

KEY = ('A', 5, 0, 2)
CELL = 'A_5_d0_L2'
RUN = 'r1'
PREFIX = f'q/test-runs/{RUN}'


class Log:
    def __init__(self):
        self.lines = []

    def __call__(self, msg, **kw):
        self.lines.append(msg)

    def has(self, text):
        return any(text in ln for ln in self.lines)


def make_store():
    b = PieceBucket(page=1000)
    q = S3WorkQueue(f's3://b/{PREFIX}', client=b, host='h1')
    return PieceStore(q, backoff=0), b, q


_MIRRORS = []      # every mirror a test made; tearDown closes them (stops threads)


def hang_limit(sec):
    """Run the test body in a daemon thread and FAIL it if it is still running
    after `sec` seconds, so a hang (a close() that never returns, a writer
    that never drains) is a failure, not a stuck suite."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(self):
            box = []

            def body():
                try:
                    fn(self)
                except BaseException as e:      # handed back to the test thread
                    box.append(e)
            t = threading.Thread(target=body, name='test-body', daemon=True)
            t.start()
            t.join(sec)
            if t.is_alive():
                self.fail(f'{fn.__name__} hung: still running after {sec}s')
            if box:
                raise box[0]
        return wrapper
    return deco


def make_mirror(store, log=None, **kw):
    m = piece_mirror.PieceMirror(store, piece_store, RUN,
                                 {'mode': 'certified', 'version': 'abc123'},
                                 trace_k=2, host='h1', log=log or Log(), **kw)
    _MIRRORS.append(m)
    return m


def attempt_result(spec, n, cursor=None, n_q=2, n_surv=1):
    """What run_spec_isolated returns for a finished attempt, with its Q part
    file written where run_spec_isolated writes it."""
    case, t, delta, L = KEY
    pid = pid_of(spec)
    lines = [f'{pid} attempt{n} q{i}' for i in range(n_q)]
    pdir = q_search._parts_dir(case, t, delta, L)
    os.makedirs(pdir, exist_ok=True)
    q_search._atomic_write(os.path.join(pdir, q_search._spec_tag(spec) + '.txt'),
                           '\n'.join(lines) + ('\n' if lines else ''))
    surv = [{'Q': lines[i], 'lll_status': 'EMPTY', 'n': n} for i in range(min(n_surv, n_q))]
    return {'status': 'resumed' if cursor else 'done', 'resume_cursor': cursor,
            'spec': spec, 'Q_count': n_q, 'nodes': 5 + n, 'survivors': surv,
            'stats': {'prefilter_rejected': 1, 'mod2_rejected': 0, 'exact_checked': n_q},
            'elapsed': 1.0}


CURSOR = [11, 3, 5, 2]


def clean_script(spec, n, st):
    """First root times out (split at E2); its first half stops at CURSOR
    (fanned out at depth 4); everything else finishes."""
    if n == 0:
        return {'status': 'timeout', 'spec': spec, 'elapsed': 1.0}
    if n == 1:
        return attempt_result(spec, n, cursor=CURSOR)
    return attempt_result(spec, n)


def no_progress_script(n_q=0):
    """As clean_script, but the resumed piece stops again at the same cursor
    with no progress: its one child equals itself.  Its next attempt
    finishes.  n_q > 0 makes that stop report Q lines (an anomaly)."""
    seen = []

    def script(spec, n, st):
        if isinstance(spec, dict) and spec.get('resume') == CURSOR and not seen:
            seen.append(n)
            return attempt_result(spec, n, cursor=CURSOR, n_q=n_q, n_surv=n_q)
        return clean_script(spec, n, st)
    return script


def simulate(ckpt, script, mirror=None, max_attempts=None, close=True, after_hook=None):
    """Run KEY to the end (or for max_attempts attempts) the way worker.py
    does, with `mirror` hooked in at the same three places. Returns (final
    state, results row)."""
    q_search.CKPT_DIR = ckpt
    st = q_search.load_or_init_split(*KEY)
    if mirror is not None:
        mirror.cell_loaded(KEY, st)
    n = 0
    while True:
        if not st['queue']:
            if st['pending_atomic']:
                st['atomic_round'] = st.get('atomic_round', 0) + 1
                st['queue'], st['pending_atomic'] = st['pending_atomic'], []
                q_search._save_split(st)
                continue
            break
        if max_attempts is not None and n >= max_attempts:
            break
        spec = st['queue'][0]
        res = script(spec, n, st)
        n += 1
        pre = mirror.before(st, res) if mirror is not None else None
        status, st = q_search.apply_spec_outcome(st, res)
        if mirror is not None:
            t0 = time.perf_counter()
            mirror.after(KEY, st, res, status, pre)
            if after_hook:
                after_hook(time.perf_counter() - t0)
    if mirror is not None and close:
        mirror.close()      # as at the worker's end (atexit): drain the writer
    return st, q_search.split_result(st)


def tree(folder):
    out = {}
    for root, _, files in os.walk(folder):
        for fn in files:
            p = os.path.join(root, fn)
            with open(p, 'rb') as f:
                out[os.path.relpath(p, folder)] = f.read()
    return out


@unittest.skipIf(_SKIP, _SKIP or '')
class Base(unittest.TestCase):
    def setUp(self):
        self._old_ckpt = q_search.CKPT_DIR
        self._old_depth = os.environ.pop('PISOT_SPLIT_DEPTH', None)
        self.dirs = []

    def tearDown(self):
        q_search.CKPT_DIR = self._old_ckpt
        if self._old_depth is not None:
            os.environ['PISOT_SPLIT_DEPTH'] = self._old_depth
        for d in self.dirs:
            shutil.rmtree(d, ignore_errors=True)
        while _MIRRORS:
            _MIRRORS.pop().close(timeout=2)

    def tmp(self):
        d = tempfile.mkdtemp(prefix='audit_cell_')
        self.dirs.append(d)
        return d

    def run_cell(self, script=clean_script, log=None, max_attempts=None):
        store, bucket, _ = make_store()
        self.log = log or Log()
        mirror = make_mirror(store, self.log)
        ckpt = self.tmp()
        st, row = simulate(ckpt, script, mirror, max_attempts)
        local_q, self.source = audit_cell.read_local_q(KEY, ckpt_dir=ckpt)
        return store, bucket, mirror, row, local_q

    def okey(self, pid):
        return f'{PREFIX}/pieces/{CELL}/out/{pid}.json'

    def outs(self, bucket):
        pfx = f'{PREFIX}/pieces/{CELL}/out/'
        return {k[len(pfx):-5]: json.loads(v[0]) for k, v in bucket.objs.items()
                if k.startswith(pfx)}

    def put_json(self, bucket, key, rec):
        bucket.objs[key] = (json.dumps(rec, sort_keys=True).encode(), '"t"')

    def assertFails(self, rep, *texts):
        self.assertEqual(rep.status, audit_cell.FAIL, rep.text(CELL))
        joined = '\n'.join(rep.failed)
        for t in texts:
            self.assertIn(t, joined, rep.text(CELL))


class MirrorGate(Base):
    def test_off_unless_set(self):
        for env in ({}, {'PISOT_TEST_PIECE_MIRROR': ''}, {'PISOT_TEST_PIECE_MIRROR': '0'}):
            self.assertFalse(piece_mirror.requested(env))
            self.assertIsNone(piece_mirror.check_args('', '', env))

    def test_refused_without_test_run(self):
        msg = piece_mirror.check_args('', 's3://b/q', {'PISOT_TEST_PIECE_MIRROR': '1'})
        self.assertIn('test runs only', msg)

    def test_refused_without_queue(self):
        msg = piece_mirror.check_args(RUN, '', {'PISOT_TEST_PIECE_MIRROR': '1'})
        self.assertIn('S3 queue', msg)

    def test_refused_odd_value(self):
        self.assertIn('use 1', piece_mirror.check_args(RUN, f's3://b/{PREFIX}',
                                                       {'PISOT_TEST_PIECE_MIRROR': 'yes'}))

    def test_allowed_in_shared_test_run(self):
        self.assertIsNone(piece_mirror.check_args(RUN, f's3://b/{PREFIX}',
                                                  {'PISOT_TEST_PIECE_MIRROR': '1'}))

    def test_build_refuses_a_queue_that_is_not_this_runs(self):
        log = Log()
        q = S3WorkQueue('s3://b/q', client=PieceBucket(), host='h1')
        self.assertIsNone(piece_mirror.build(q, RUN, {}, log=log))
        self.assertTrue(log.has('not started'))
        q2 = S3WorkQueue('s3://b/q/test-runs/other', client=PieceBucket(), host='h1')
        self.assertIsNone(piece_mirror.build(q2, RUN, {}, log=log))

    def test_name_passes_test_sh_set(self):
        # test.sh --set accepts only names matching SET_OK; the mirror's must.
        import re
        src = open(os.path.join(HERE, 'ops', 'test.sh'), encoding='utf-8').read()
        pat = re.search(r"^SET_OK='([^']+)'", src, re.M).group(1)
        self.assertTrue(re.search(pat, piece_mirror.ENV), (pat, piece_mirror.ENV))
        self.assertEqual(piece_mirror.ENV, 'PISOT_TEST_PIECE_MIRROR')

    def test_drain_setting_passes_test_sh_set(self):
        import re
        src = open(os.path.join(HERE, 'ops', 'test.sh'), encoding='utf-8').read()
        pat = re.search(r"^SET_OK='([^']+)'", src, re.M).group(1)
        self.assertEqual(piece_mirror.DRAIN_ENV, 'PISOT_TEST_PIECE_MIRROR_DRAIN_SEC')
        self.assertTrue(re.search(pat, piece_mirror.DRAIN_ENV), (pat, piece_mirror.DRAIN_ENV))

    def build_with(self, env):
        import atexit
        q = S3WorkQueue(f's3://b/{PREFIX}', client=PieceBucket(), host='h1')
        log, registered = Log(), []
        real = atexit.register
        atexit.register = lambda fn, *a: registered.append((fn, a))
        try:
            m = piece_mirror.build(q, RUN, {}, log=log, env=env)
        finally:
            atexit.register = real
        _MIRRORS.append(m)
        return m, log, registered

    def test_drain_default_is_120(self):
        on = {'PISOT_TEST_PIECE_MIRROR': '1'}
        self.assertIsNone(piece_mirror.check_args(RUN, f's3://b/{PREFIX}', on))
        m, log, reg = self.build_with(on)
        self.assertEqual(reg, [(m.close_at_exit, ())])
        self.assertEqual(m.drain, 120)
        self.assertTrue(log.has('drain up to 120s at the end (10s on a stop signal)'))

    def test_drain_value_reaches_close(self):
        env = {'PISOT_TEST_PIECE_MIRROR': '1', 'PISOT_TEST_PIECE_MIRROR_DRAIN_SEC': '900'}
        self.assertIsNone(piece_mirror.check_args(RUN, f's3://b/{PREFIX}', env))
        m, log, reg = self.build_with(env)
        self.assertEqual(reg, [(m.close_at_exit, ())])
        self.assertEqual(m.drain, 900)
        self.assertTrue(log.has('drain up to 900s at the end'))
        for ok in ('1', '7200'):
            self.assertEqual(piece_mirror.drain_sec({piece_mirror.DRAIN_ENV: ok}), int(ok))

    def test_drain_invalid_is_refused_at_startup(self):
        for bad in ('0', '7201', '-5', '1.5', 'abc', '2m'):
            env = {'PISOT_TEST_PIECE_MIRROR': '1', 'PISOT_TEST_PIECE_MIRROR_DRAIN_SEC': bad}
            msg = piece_mirror.check_args(RUN, f's3://b/{PREFIX}', env)
            self.assertIsNotNone(msg, bad)
            self.assertIn('use whole seconds from 1 to 7200', msg)
            self.assertIn(repr(bad), msg)

    def test_identity_code_id_is_a_string(self):
        store, _, _ = make_store()
        ident = make_mirror(store).identity(KEY)
        self.assertIsInstance(ident['code_id'], str)
        self.assertEqual(json.loads(ident['code_id'])[:2], [q_search.ENUM_Q_VERSION, 2])

    def test_worker_checks_the_gate_before_anything_runs(self):
        # The refusal sits in worker.main's first refusal chain, next to the
        # research-switch refusal (worker.py is not run by unit tests).
        src = open(os.path.join(PIPELINE, 'worker.py'), encoding='utf-8').read()
        self.assertIn('or piece_mirror.check_args(args.test_run, args.s3_queue)', src)
        self.assertLess(src.index('piece_mirror.check_args'), src.index('A = A_poly'))


class MirrorLeavesLocalAlone(Base):
    def test_local_files_byte_identical_with_and_without(self):
        a, b = self.tmp(), self.tmp()
        st_a, row_a = simulate(a, clean_script, None)
        store, bucket, _ = make_store()
        st_b, row_b = simulate(b, clean_script, make_mirror(store))
        self.assertEqual(tree(a), tree(b))
        self.assertEqual(json.dumps(row_a, sort_keys=True), json.dumps(row_b, sort_keys=True))
        self.assertTrue(self.outs(bucket))       # and the mirror did write

    def test_failure_disables_once_and_changes_nothing(self):
        a, b = self.tmp(), self.tmp()
        simulate(a, clean_script, None)
        store, bucket, _ = make_store()
        calls = []

        def boom(*args):
            calls.append(args)
            raise RuntimeError('S3 is down')
        store.put_data = boom
        log = Log()
        m = make_mirror(store, log)
        simulate(b, clean_script, m)
        self.assertEqual(tree(a), tree(b))
        self.assertFalse(m.on)
        self.assertEqual(len(calls), 1)            # never called again
        self.assertEqual(sum('disabled' in ln for ln in log.lines), 1)

    def test_roots_written_before_the_first_commit(self):
        # piece_store.commit_out refuses a cell with no roots.json.
        store, bucket, m, _, _ = self.run_cell()
        rkey = f'{PREFIX}/pieces/{CELL}/roots.json'
        first_out = next(i for i, k in enumerate(bucket.puts) if '/out/' in k)
        self.assertLess(bucket.puts.index(rkey), first_out)
        self.assertTrue(m.on)
        self.assertEqual(m.n['roots_created'], 1)
        fresh, _, _ = make_store()
        with self.assertRaises(ValueError):
            fresh.commit_out(CELL, next(iter(self.outs(bucket).values())))

    def test_identity_change_mid_cell_disables_and_changes_nothing(self):
        # The identity of a cell's records changes after its roots were written
        # (as a changed PISOT_SPLIT_DEPTH would do): commit_out refuses the
        # record, the mirror switches off once, local files stay identical.
        a, b = self.tmp(), self.tmp()
        simulate(a, clean_script, None)
        store, bucket, _ = make_store()
        log = Log()
        m = make_mirror(store, log)
        real_identity = m.identity
        calls = []

        def identity(key):          # one call per queued piece; the 3rd differs
            calls.append(key)
            ident = real_identity(key)
            return ident if len(calls) <= 2 else dict(ident, caps={'mode': 'other'})
        m.identity = identity
        simulate(b, clean_script, m)
        self.assertEqual(tree(a), tree(b))
        self.assertFalse(m.on)
        self.assertEqual(sum('disabled' in ln for ln in log.lines), 1)
        self.assertTrue(log.has('identity differs from roots.json'))

    def test_mirror_never_mutates_state_or_result(self):
        store, _, _ = make_store()
        m = make_mirror(store)
        q_search.CKPT_DIR = self.tmp()
        st = q_search.load_or_init_split(*KEY)
        m.cell_loaded(KEY, st)
        spec = st['queue'][0]
        res = attempt_result(spec, 7)
        pre = m.before(st, res)
        status, st = q_search.apply_spec_outcome(st, res)
        snap = json.dumps([st, res], sort_keys=True)
        m.after(KEY, st, res, status, pre)
        self.assertEqual(json.dumps([st, res], sort_keys=True), snap)
        m.close()
        self.assertEqual(json.dumps([st, res], sort_keys=True), snap)
        self.assertEqual(m.n['committed'], 1)

    def test_resumed_cell_without_roots_is_skipped(self):
        store, bucket, _ = make_store()
        log = Log()
        m = make_mirror(store, log)
        q_search.CKPT_DIR = self.tmp()
        st = q_search.load_or_init_split(*KEY)
        st['elapsed'] = 3.0                         # as loaded from a checkpoint
        m.cell_loaded(KEY, st)
        res = attempt_result(st['queue'][0], 1)
        pre = m.before(st, res)
        status, st = q_search.apply_spec_outcome(st, res)
        m.after(KEY, st, res, status, pre)
        m.close()
        self.assertTrue(m.on)
        self.assertIn(KEY, m.cell_off)
        self.assertTrue(log.has('not mirrored'))
        self.assertFalse(any('/out/' in k for k in bucket.objs))

    def test_qcache_cell_is_skipped(self):
        store, _, _ = make_store()
        log = Log()
        m = make_mirror(store, log)
        m.qcache_finished(KEY)
        self.assertIn('A1 qcache', m.cell_off[KEY])


class AuditPasses(Base):
    def test_clean_cell_passes(self):
        store, bucket, m, row, local_q = self.run_cell()
        kinds = sorted(r['kind'] for r in self.outs(bucket).values())
        self.assertIn('split', kinds)
        self.assertIn('partial', kinds)
        rep = audit_cell.audit(store, KEY, row, local_q, local_source=self.source)
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))
        self.assertTrue(rep.text(CELL).startswith('PASS'))
        self.assertIn("the local one from the cell's parts folder", rep.text(CELL))

    def test_no_progress_stop_commits_nothing_and_the_retry_passes(self):
        store, bucket, m, row, local_q = self.run_cell(no_progress_script())
        self.assertEqual(m.n['no_progress'], 1)
        self.assertEqual(m.n['already_committed'], 0)
        self.assertEqual(sum('no progress' in ln for ln in self.log.lines), 1)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))

    def test_a1_qcache_is_the_local_source_of_a_finished_a1_cell(self):
        key = ('A', 5, 1, 2)
        ckpt = self.tmp()
        q_search.CKPT_DIR = ckpt
        ceil = q_search.ceiling(*key)
        path = q_search._qcache_path(5, 2, ceil, mode='A1B0')
        with open(path, 'w') as f:
            f.write('q1\nq2\n')
        lines, source = audit_cell.read_local_q(key, ckpt_dir=ckpt)
        self.assertEqual(lines, ['q1', 'q2'])
        self.assertIn('the A1 qcache', source)
        self.assertEqual(audit_cell.read_local_q(KEY, ckpt_dir=ckpt), (None, None))

    def test_without_local_q_is_incomplete_not_pass(self):
        store, _, _, row, _ = self.run_cell()
        rep = audit_cell.audit(store, KEY, row, None)
        self.assertEqual(rep.status, audit_cell.UNCHECKED, rep.text(CELL))

    def test_second_node_finds_roots_and_continues(self):
        # A cell resumed on another node of the same run: roots.json exists.
        store, bucket, q = make_store()
        simulate(self.tmp(), clean_script, make_mirror(store))
        m2 = make_mirror(PieceStore(q, backoff=0))
        q_search.CKPT_DIR = self.tmp()
        st = q_search.load_or_init_split(*KEY)
        st['elapsed'] = 9.0
        m2.cell_loaded(KEY, st)
        self.assertTrue(m2._ensure_roots(KEY, m2.identity(KEY)))
        self.assertEqual(m2.n['roots_existed'], 1)


class AuditCatches(Base):
    def test_wrong_child_list(self):
        store, bucket, _, row, local_q = self.run_cell()
        outs = self.outs(bucket)
        pid, rec = next((p, r) for p, r in outs.items() if r['kind'] == 'partial')
        rec['children'] = rec['children'][:-1]     # one child dropped
        self.put_json(bucket, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: its {len(rec["children"])} recorded children are not')

    def test_wrong_split_children(self):
        store, bucket, _, row, local_q = self.run_cell()
        outs = self.outs(bucket)
        pid, rec = next((p, r) for p, r in outs.items() if r['kind'] == 'split')
        a, b = [c['spec'] for c in rec['children']]
        a[1][1] -= 1
        b[1][0] -= 1                              # still a partition, split elsewhere
        rec['children'] = [{'pid': pid_of(a), 'spec': a}, {'pid': pid_of(b), 'spec': b}]
        self.put_json(bucket, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: its 2 recorded children are not',
                         'reachable but never committed', 'committed but outside the tree')

    def test_corrupted_data_file(self):
        store, bucket, _, row, local_q = self.run_cell()
        k = next(k for k in sorted(bucket.objs) if k.endswith('q.txt.gz'))
        body, etag = bucket.objs[k]
        bucket.objs[k] = (body[:-1] + bytes([body[-1] ^ 1]), etag)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'q.txt.gz is corrupted', 'sha256')

    def test_missing_piece(self):
        store, bucket, _, row, local_q = self.run_cell()
        pid = next(p for p, r in sorted(self.outs(bucket).items()) if r['kind'] == 'done')
        del bucket.objs[self.okey(pid)]
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'reachable but never committed', pid)

    def test_duplicate_piece(self):
        store, bucket, _, row, local_q = self.run_cell()
        rkey = f'{PREFIX}/pieces/{CELL}/roots.json'
        roots = json.loads(bucket.objs[rkey][0])
        roots['roots'].append(roots['roots'][-1])
        roots['roots_sha256'] = piece_store.roots_sha256([r['pid'] for r in roots['roots']])
        self.put_json(bucket, rkey, roots)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'reached twice', 'differ from the')

    def test_duplicate_q_line(self):
        store, bucket, _, row, local_q = self.run_cell()
        outs = self.outs(bucket)
        done = [(p, r) for p, r in sorted(outs.items()) if r['kind'] == 'done']
        (p1, r1), (p2, r2) = done[0], done[1]
        get = lambda rec: gzip.decompress(store.get_data(CELL, next(
            d for d in rec['data'] if d['name'] == 'q.txt.gz'))).decode()
        text = get(r1) + get(r2).splitlines()[0] + '\n'   # a line of another piece
        att = piece_store.new_attempt()
        r1['attempt'] = att
        surv = store.get_data(CELL, next(d for d in r1['data'] if d['name'] == 'surv.jsonl.gz'))
        r1['data'] = [store.put_data(CELL, p1, att, 'q.txt.gz', gzip.compress(text.encode())),
                      store.put_data(CELL, p1, att, 'surv.jsonl.gz', surv)]
        r1['Q_count'] += 1
        self.put_json(bucket, self.okey(p1), r1)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'appear in more than one piece', 'local Q_count')

    def test_wrong_q_set_hash(self):
        store, _, _, row, local_q = self.run_cell()
        other = list(local_q)
        other[0] = other[0] + ' changed'
        rep = audit_cell.audit(store, KEY, row, other)
        self.assertFails(rep, 'the Q set of the pieces')

    def test_survivors_differ(self):
        store, _, _, row, local_q = self.run_cell()
        row = dict(row, survivors=row['survivors'][1:])
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'survivors that are not the')

    def test_no_progress_stop_with_data_is_an_anomaly(self):
        store, bucket, m, row, local_q = self.run_cell(no_progress_script(n_q=1))
        self.assertTrue(m.on)
        self.assertIn(KEY, m.cell_off)
        self.assertTrue(self.log.has('not a plain stop with no progress'))
        pid = pid_of({'ranges': [[11, 11], [3, 3], [5, 5], [2, 2]], 'resume': CURSOR})
        self.assertNotIn(pid, self.outs(bucket))

    def test_no_progress_piece_never_finished_is_missing(self):
        # attempts: 0 split, 1 partial, 2 the no-progress stop; then the run ends.
        store, bucket, m, row, _ = self.run_cell(no_progress_script(), max_attempts=3)
        self.assertEqual(m.n['no_progress'], 1)
        pid = pid_of({'ranges': [[11, 11], [3, 3], [5, 5], [2, 2]], 'resume': CURSOR})
        rep = audit_cell.audit(store, KEY, None, None)
        self.assertFails(rep, 'reachable but never committed', pid)

    def test_record_listing_itself_as_child_fails(self):
        store, bucket, _, row, local_q = self.run_cell()
        pid, rec = next((p, r) for p, r in self.outs(bucket).items() if r['kind'] == 'partial')
        rec['children'] = [{'pid': pid, 'spec': rec['spec']}]
        self.put_json(bucket, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'lists itself as a child')

    def test_identity_differs(self):
        store, bucket, _, row, local_q = self.run_cell()
        pid, rec = next(iter(sorted(self.outs(bucket).items())))
        rec['identity'] = dict(rec['identity'], split_depth=5)
        self.put_json(bucket, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'identity differs from roots.json')

    def test_no_roots(self):
        store, _, _ = make_store()
        rep = audit_cell.audit(store, KEY, {'Q_count': 0, 'survivors': []}, [])
        self.assertFails(rep, 'roots.json is missing')

    def test_unreadable_record_is_a_failure_not_absence(self):
        store, bucket, _, row, local_q = self.run_cell()
        pid = next(iter(sorted(self.outs(bucket))))
        bucket.get_fail[self.okey(pid)] = 99
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'could not all be read')


class SlowStore:
    """A PieceStore whose writes take `delay` seconds each (as on the aws CLI
    path), optionally held at a gate, and that logs every write in order."""

    def __init__(self, store, delay=0.0, gate=None):
        self.s, self.delay, self.gate, self.calls = store, delay, gate, []

    def _slow(self, op, *ids):
        if self.gate is not None:
            self.gate.wait()
        time.sleep(self.delay)
        self.calls.append((op,) + ids)

    def put_roots(self, cell, ident, roots):
        self._slow('roots', cell)
        return self.s.put_roots(cell, ident, roots)

    def put_data(self, cell, pid, attempt, name, blob):
        self._slow('data', cell, pid)
        return self.s.put_data(cell, pid, attempt, name, blob)

    def commit_out(self, cell, rec):
        self._slow('commit', cell, rec['pid'])
        return self.s.commit_out(cell, rec)

    def get_roots(self, cell):
        return self.s.get_roots(cell)


class WriterThread(Base):
    """The S3 work runs in one background writer thread, off the dispatch loop."""

    DELAY = 0.1

    def slow_run(self, delay=DELAY, script=clean_script, **kw):
        store, bucket, _ = make_store()
        slow = SlowStore(store, delay)
        log = Log()
        m = make_mirror(slow, log, **kw)
        hooks = []
        ckpt = self.tmp()
        st, row = simulate(ckpt, script, m, after_hook=hooks.append)
        local_q, src = audit_cell.read_local_q(KEY, ckpt_dir=ckpt)
        return store, bucket, slow, m, log, hooks, row, local_q

    @hang_limit(60)
    def test_hooks_do_not_wait_for_s3(self):
        store, bucket, slow, m, log, hooks, row, local_q = self.slow_run()
        writes = len(slow.calls)
        self.assertEqual(writes, 1 + 3 * 11 + 1)           # roots; 10 done + 1 partial x 3; 1 split
        self.assertGreaterEqual(m.n['mirror_sec'], writes * self.DELAY * 0.9)
        self.assertLess(max(hooks), self.DELAY / 2)        # no hook waited on one write
        self.assertLess(m.n['hook_sec'], m.n['mirror_sec'] / 20)
        self.assertGreater(m.n['hook_sec'], 0)
        self.assertEqual(m.n['committed'], 12)
        self.assertEqual((m.n['queued'], m.n['dropped'], m.n['skipped']), (12, 0, 0))
        self.assertGreater(m.n['max_queue_depth'], 1)      # the search ran ahead of S3
        self.assertTrue(log.has('hook_sec='))
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))

    @hang_limit(60)
    def test_order_roots_then_data_then_commit_in_finish_order(self):
        store, _, _ = make_store()
        slow = SlowStore(store, 0.02)
        m = make_mirror(slow)
        finished = []
        real = m._enqueue
        m._enqueue = lambda job: (finished.append(job['pid']), real(job))
        simulate(self.tmp(), clean_script, m)
        self.assertEqual(slow.calls[0], ('roots', CELL))
        commits = [c[2] for c in slow.calls if c[0] == 'commit']
        self.assertEqual(commits, finished)                # finish order
        for pid in finished:
            ops = [i for i, c in enumerate(slow.calls) if len(c) > 2 and c[2] == pid]
            kinds = [slow.calls[i][0] for i in ops]
            self.assertEqual(kinds[-1], 'commit', pid)
            self.assertTrue(all(k == 'data' for k in kinds[:-1]), kinds)

    @hang_limit(60)
    def test_parts_removed_before_the_writer_runs(self):
        # The worker removes a finished cell's parts folder right after the
        # last hook; the hook must already hold the Q bytes.
        store, bucket, _ = make_store()
        gate = threading.Event()
        m = make_mirror(SlowStore(store, 0, gate))
        ckpt = self.tmp()
        st, row = simulate(ckpt, clean_script, m, close=False)
        local_q, _ = audit_cell.read_local_q(KEY, ckpt_dir=ckpt)
        shutil.rmtree(q_search._parts_dir(*KEY))
        gate.set()
        m.close()
        self.assertEqual(m.n['committed'], 12)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))

    @hang_limit(60)
    def test_writer_error_disables_once_drops_rest_and_changes_nothing(self):
        a, b = self.tmp(), self.tmp()
        simulate(a, clean_script, None)
        store, bucket, _ = make_store()
        slow = SlowStore(store, 0.01)
        calls = []

        def commit_once_broken(cell, rec):
            calls.append(rec['pid'])
            if len(calls) == 1:
                raise RuntimeError('S3 said no')
            return store.commit_out(cell, rec)
        slow.commit_out = commit_once_broken
        log = Log()
        m = make_mirror(slow, log)
        simulate(b, clean_script, m)                       # nothing raised here
        self.assertEqual(tree(a), tree(b))
        self.assertFalse(m.on)
        self.assertEqual(len(calls), 1)                    # later jobs were dropped
        self.assertEqual(m.n['committed'], 0)
        # The failed job and every later one: none was written.
        self.assertEqual(m.n['dropped'], m.n['queued'])
        self.assertGreater(m.n['dropped'], 1)
        self.assertEqual(sum('disabled' in ln for ln in log.lines), 1)
        self.assertTrue(log.has('writer failed'))

    @hang_limit(60)
    def test_queue_full_disables_and_never_blocks(self):
        store, _, _ = make_store()
        gate = threading.Event()
        log = Log()
        m = make_mirror(SlowStore(store, 0, gate), log, max_queue=2)
        a, b = self.tmp(), self.tmp()
        simulate(a, clean_script, None)
        t0 = time.perf_counter()
        try:
            simulate(b, clean_script, m, close=False)
            took = time.perf_counter() - t0
        finally:
            gate.set()
        m.close()
        self.assertLess(took, 2.0)
        self.assertEqual(tree(a), tree(b))
        self.assertFalse(m.on)
        self.assertEqual(m.n['fell_behind'], 1)
        self.assertGreaterEqual(m.n['dropped'], 1)
        self.assertTrue(log.has('mirror fell behind'))
        self.assertTrue(log.has('PISOT_TEST_PIECE_MIRROR_DRAIN_SEC'))
        self.assertTrue(log.has('no write has finished yet, so there is no estimate'))
        n = m.n          # every queued job is accounted for once the writer is done
        self.assertEqual(n['queued'], n['committed'] + n['already_committed'] + n['dropped']
                         + n['skipped'])

    @hang_limit(60)
    def test_close_returns_by_its_deadline_with_a_stuck_store(self):
        store, _, _ = make_store()
        gate = threading.Event()                           # never opened: S3 hangs
        log = Log()
        m = make_mirror(SlowStore(store, 0, gate), log)
        self.assertTrue(m._thread.daemon)                  # cannot keep the process alive
        try:
            simulate(self.tmp(), clean_script, m, close=False)
            t0 = time.perf_counter()
            m.close(timeout=0.5)
            took = time.perf_counter() - t0
        finally:
            gate.set()
        self.assertLess(took, 1.5)
        self.assertTrue(log.has('writer still busy after 0.5s (end of run); 12 job(s) not '
                                'written (dropped)'))
        self.assertTrue(log.has('no write has finished yet, so there is no estimate'))
        self.assertTrue(log.has('Raise PISOT_TEST_PIECE_MIRROR_DRAIN_SEC (1..7200 s)'))
        self.assertEqual(m.n['dropped'], 12)
        self.assertTrue(log.has('"dropped": 12'))

    @hang_limit(60)
    def test_late_close_estimate_uses_the_rate_so_far(self):
        store, _, _ = make_store()
        log = Log()
        m = make_mirror(SlowStore(store, 0.05), log)
        simulate(self.tmp(), clean_script, m, close=False)
        m.close(timeout=0.4)
        self.assertTrue(log.has('per job so far they need about'))
        self.assertTrue(log.has('Raise PISOT_TEST_PIECE_MIRROR_DRAIN_SEC'))

    @hang_limit(60)
    def test_counters_add_up_on_a_normal_run(self):
        store, bucket, slow, m, log, hooks, row, local_q = self.slow_run(delay=0.0)
        n = m.n
        self.assertEqual(n['queued'], 12)
        self.assertEqual(n['queued'], n['committed'] + n['already_committed'] + n['dropped']
                         + n['skipped'])
        self.assertEqual(n['jobs_done'], 12)

    @hang_limit(60)
    def test_jobs_of_a_skipped_cell_are_counted_as_skipped(self):
        store, _, _ = make_store()
        gate = threading.Event()        # hold the writer until every job is queued
        slow = SlowStore(store, 0, gate)
        slow.put_roots = lambda cell, ident, roots: (gate.wait(), 'exists_different')[1]
        log = Log()
        m = make_mirror(slow, log)
        simulate(self.tmp(), clean_script, m, close=False)
        gate.set()
        m.close()
        n = m.n
        self.assertEqual((n['queued'], n['skipped'], n['committed'], n['dropped']),
                         (12, 12, 0, 0))
        self.assertEqual(n['cells_skipped'], 1)
        self.assertTrue(log.has('differs from this node'))

    @hang_limit(60)
    def test_a_second_run_of_the_same_cell_is_already_committed(self):
        store, _, _ = make_store()
        first = make_mirror(store)
        simulate(self.tmp(), clean_script, first)
        self.assertEqual((first.n['committed'], first.n['already_committed']), (12, 0))
        log = Log()
        again = make_mirror(store, log)
        simulate(self.tmp(), clean_script, again)
        n = again.n
        self.assertEqual((n['committed'], n['already_committed'], n['roots_existed']),
                         (0, 12, 1))
        self.assertEqual(n['queued'], n['committed'] + n['already_committed'] + n['dropped']
                         + n['skipped'])
        self.assertTrue(log.has('was already committed'))

    @hang_limit(30)
    def test_a_second_close_does_nothing(self):
        store, _, _ = make_store()
        log = Log()
        m = make_mirror(store, log)
        simulate(self.tmp(), clean_script, m)      # closes once
        before = list(log.lines)
        self.assertEqual(sum('hook_sec=' in ln for ln in before), 1)
        t0 = time.perf_counter()
        m.close(timeout=5)
        self.assertLess(time.perf_counter() - t0, 0.5)
        self.assertEqual(log.lines, before)

    @hang_limit(180)
    def test_real_exit_after_a_cut_off_wait_exits_0(self):
        # A real interpreter exit through atexit after close() gave up, with
        # the in-flight write ending just after it and the writer then having
        # a long line to say.  stdout is a pipe read slowly (as a busy
        # journald), so a writer that printed would sit in that write holding
        # stdout's lock when Python shuts down, and Python aborts ('could not
        # acquire lock for <stdout> at interpreter shutdown', exit 134).
        # 40 runs, 8 at a time.
        d = self.tmp()
        script = os.path.join(d, 'exit_run.py')
        with open(script, 'w', encoding='utf-8') as f:
            f.write(EXIT_SCRIPT)

        def slow_read(stream, into):
            while True:
                chunk = stream.read(4096)
                if not chunk:
                    return
                into.append(chunk)
                time.sleep(0.005)

        runs, bad = 40, []
        for start in range(0, runs, 8):
            procs = []
            for _ in range(8):
                p = subprocess.Popen([sys.executable, '-W', 'ignore', script, PIPELINE, HERE,
                                      '50'], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                out = []
                t = threading.Thread(target=slow_read, args=(p.stdout, out), daemon=True)
                t.start()
                procs.append((p, out, t))
            for p, out, t in procs:
                try:
                    rc = p.wait(timeout=60)
                except subprocess.TimeoutExpired:
                    p.kill()
                    rc = 'timeout'
                t.join(60)
                err = p.stderr.read().decode(errors='replace')
                p.stdout.close()
                p.stderr.close()
                text = b''.join(out).decode(errors='replace')
                if rc != 0:
                    bad.append((rc, err.strip().splitlines()[:1]))
                elif 'writer still busy after 1s (end of run)' not in text:
                    bad.append(('the wait was not cut off', text[-300:]))
        self.assertEqual(bad, [], f'{len(bad)}/{runs} runs did not exit cleanly')

    def test_maybe_build_is_none_and_starts_nothing_when_unset(self):
        before = set(threading.enumerate())
        q = S3WorkQueue(f's3://b/{PREFIX}', client=PieceBucket(), host='h1')
        for env in ({}, {'PISOT_TEST_PIECE_MIRROR': ''}, {'PISOT_TEST_PIECE_MIRROR': '0'}):
            self.assertIsNone(piece_mirror.maybe_build(q, RUN, {}, log=Log(), env=env))
        self.assertIsNone(piece_mirror.maybe_build(None, RUN, {}, log=Log(),
                                                   env={'PISOT_TEST_PIECE_MIRROR': '1'}))
        self.assertEqual(set(threading.enumerate()), before)
        m = piece_mirror.maybe_build(q, RUN, {}, log=Log(), env={'PISOT_TEST_PIECE_MIRROR': '1'})
        _MIRRORS.append(m)
        self.assertIsInstance(m, piece_mirror.PieceMirror)
        self.assertTrue(m._thread.is_alive())

    def test_unset_imports_no_piece_store_in_a_fresh_process(self):
        code = ("import sys, threading; sys.path.insert(0, %r); import piece_mirror; "
                "assert piece_mirror.maybe_build(object(), 'r1', {}, env={}) is None; "
                "assert piece_mirror.maybe_build(object(), 'r1', {}, "
                "env={'PISOT_TEST_PIECE_MIRROR': '0'}) is None; "
                "assert piece_mirror.maybe_build(None, 'r1', {}, "
                "env={'PISOT_TEST_PIECE_MIRROR': '1'}) is None; "
                "assert 'piece_store' not in sys.modules, 'piece_store imported'; "
                "assert [t.name for t in threading.enumerate()] == ['MainThread']; "
                "print('ok')") % PIPELINE
        r = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(r.stdout.strip(), 'ok', r.stderr)

    def test_worker_builds_through_maybe_build_only(self):
        # worker.py is not run by unit tests: check that its one way to a
        # mirror is the gate tested above, with its stop state.
        src = open(os.path.join(PIPELINE, 'worker.py'), encoding='utf-8').read()
        self.assertEqual(src.count('piece_mirror.maybe_build('), 1)
        self.assertNotIn('piece_mirror.build(', src)
        self.assertNotIn('PieceMirror(', src)
        call = src[src.index('piece_mirror.maybe_build('):]
        self.assertIn('stop_state=_STOP)', call[:call.index('\n\n')])


EXIT_SCRIPT = r'''
import sys, threading, time
pipeline, here, n_jobs = sys.argv[1], sys.argv[2], int(sys.argv[3])
sys.path[:0] = [pipeline, here]
import piece_mirror
from s3_queue import S3WorkQueue
from test_piece_store import PieceBucket

summary_done = threading.Event()


def log(msg, **kw):
    print(msg, **kw)
    if 'hook_sec=' in msg:          # close() printed the counters: its last line
        summary_done.set()
        time.sleep(0.05)            # a late writer now reaches stdout before Python shuts down


class Chatty:
    # The first commit is still in flight when close() gives up, and ends just
    # after it: it 'lost the race', so the writer has a long line to say.
    def put_roots(self, cell, ident, roots):
        return 'created'

    def commit_out(self, cell, rec):
        summary_done.wait(30)
        return 'exists', {'attempt': 'x' * 4000000}


q = S3WorkQueue('s3://b/q/test-runs/r1', client=PieceBucket(), host='h1')
m = piece_mirror.build(q, 'r1', {}, log=log, env={'PISOT_TEST_PIECE_MIRROR': '1',
                                                  piece_mirror.DRAIN_ENV: '1'})
m.store = Chatty()
for i in range(n_jobs):
    m._enqueue({'key': ('A', 5, 0, 2), 'kind': 'split', 'pid': '%016x' % i, 'spec': [i],
                'children': [], 'cursor': None, 'split_depth': 3, 'identity': {'i': 1},
                'first_queue': [[0]], 'q_bytes': None, 'surv_json': None,
                'Q_count': 0, 'nodes': 0})
print('main returns', flush=True)
'''


def worker_stop_handler():
    """worker.py's own _STOP dict and _on_stop_signal, taken from its source
    (worker.py cannot be imported by unit tests)."""
    import ast, signal
    path = os.path.join(PIPELINE, 'worker.py')
    tree_ = ast.parse(open(path, encoding='utf-8').read())
    keep = [n for n in tree_.body
            if (isinstance(n, ast.Assign) and any(getattr(t, 'id', '') == '_STOP'
                                                  for t in n.targets))
            or (isinstance(n, ast.FunctionDef) and n.name == '_on_stop_signal')]
    assert len(keep) == 2, keep
    ns = {'time': time, 'signal': signal}
    exec(compile(ast.Module(body=keep, type_ignores=[]), path, 'exec'), ns)
    return ns['_STOP'], ns['_on_stop_signal']


class ExitWait(Base):
    """How long the end of the run waits for the writer (close_at_exit)."""

    def stuck_mirror(self, **kw):
        store, _, _ = make_store()
        self.gate = threading.Event()                     # never opened: S3 hangs
        log = Log()
        m = make_mirror(SlowStore(store, 0, self.gate), log, **kw)
        simulate(self.tmp(), clean_script, m, close=False)
        return m, log

    def short_stop_drain(self, sec):
        old = piece_mirror.STOP_DRAIN_SEC
        piece_mirror.STOP_DRAIN_SEC = sec
        self.addCleanup(setattr, piece_mirror, 'STOP_DRAIN_SEC', old)

    def tearDown(self):
        if getattr(self, 'gate', None) is not None:
            self.gate.set()
        super().tearDown()

    def test_stop_drain_is_10s(self):
        self.assertEqual(piece_mirror.STOP_DRAIN_SEC, 10)

    @hang_limit(10)
    def test_a_stop_signal_waits_only_the_stop_drain(self):
        stop, on_signal = worker_stop_handler()
        m, log = self.stuck_mirror(drain=600, stop_state=stop)
        self.short_stop_drain(0.3)
        on_signal(15, None)                               # SIGTERM, as systemd sends it
        t0 = time.perf_counter()
        m.close_at_exit()
        self.assertLess(time.perf_counter() - t0, 2.0)
        self.assertTrue(log.has('writer still busy after 0.3s (the worker is stopping on a '
                                'signal); 12 job(s) not written (dropped)'), log.lines)
        self.assertEqual(m.n['dropped'], 12)
        self.assertTrue(log.has('"dropped": 12'))

    @hang_limit(10)
    def test_a_normal_end_keeps_the_configured_drain(self):
        stop, _ = worker_stop_handler()
        m, log = self.stuck_mirror(drain=0.6, stop_state=stop)
        self.short_stop_drain(0.1)
        t0 = time.perf_counter()
        m.close_at_exit()
        self.assertGreaterEqual(time.perf_counter() - t0, 0.55)
        self.assertTrue(log.has('writer still busy after 0.6s (end of run); 12 job(s)'),
                        log.lines)

    @hang_limit(10)
    def test_a_further_stop_signal_ends_the_wait(self):
        stop, on_signal = worker_stop_handler()
        m, log = self.stuck_mirror(drain=600, stop_state=stop)
        on_signal(15, None)
        threading.Timer(0.3, on_signal, (15, None)).start()
        t0 = time.perf_counter()
        m.close(timeout=30)
        took = time.perf_counter() - t0
        self.assertLess(took, 2.0)
        self.assertGreaterEqual(took, 0.25)
        self.assertTrue(log.has('writer still busy on a further stop signal; 12 job(s) not '
                                'written (dropped)'), log.lines)
        self.assertEqual(m.n['dropped'], 12)

    @hang_limit(10)
    def test_counters_freeze_when_the_wait_is_cut(self):
        m, log = self.stuck_mirror(drain=0.3)
        m.close_at_exit()
        frozen = dict(m.n)
        self.gate.set()                                   # the stuck writes now finish
        m._thread.join(5)
        self.assertEqual(m.n, frozen)
        self.assertEqual(sum('hook_sec=' in ln for ln in log.lines), 1)

class AuditCatchesCounts(Base):
    """Each line-count check in audit() on its own (review: mutation gaps)."""

    def ref_of(self, rec, name):
        return next(d for d in rec['data'] if d['name'] == name)

    def first_done(self, bucket):
        return next((p, r) for p, r in sorted(self.outs(bucket).items()) if r['kind'] == 'done')

    def test_entry_lines_wrong(self):
        store, bucket, _, row, local_q = self.run_cell()
        pid, rec = self.first_done(bucket)
        self.ref_of(rec, 'q.txt.gz')['lines'] += 1
        self.put_json(bucket, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: q.txt.gz has 2 lines, its entry says 3.')

    def test_entry_bytes_wrong(self):
        store, bucket, _, row, local_q = self.run_cell()
        pid, rec = self.first_done(bucket)
        self.ref_of(rec, 'surv.jsonl.gz')['bytes'] += 1
        self.put_json(bucket, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: surv.jsonl.gz is corrupted', 'bytes, record says')

    def test_record_q_count_disagrees_with_its_file(self):
        store, bucket, _, row, local_q = self.run_cell()
        pid, rec = self.first_done(bucket)
        rec['Q_count'] += 1
        self.put_json(bucket, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: 2 Q lines, record says 3.')

    def test_record_survivors_disagree_with_its_file(self):
        store, bucket, _, row, local_q = self.run_cell()
        pid, rec = self.first_done(bucket)
        rec['survivors'] += 1
        self.put_json(bucket, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: 1 survivors, record says 2.')

    def test_records_sum_disagrees_with_files_when_a_file_is_missing(self):
        # The per-cell sum only differs from the per-piece counts when a Q
        # file could not be read: its record still counts its Q_count.
        store, bucket, _, row, local_q = self.run_cell()
        pid, rec = self.first_done(bucket)
        del bucket.objs[f"{PREFIX}/{self.ref_of(rec, 'q.txt.gz')['key']}"]
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'records add up to 22 Q lines, their files hold 20.')


class SplitDepths(Base):
    """Mirror and audit at PISOT_SPLIT_DEPTH=0 (split uses 3, continue uses 0)
    and at 3 (below the cell's default 4)."""

    def run_at(self, depth, script=clean_script):
        os.environ['PISOT_SPLIT_DEPTH'] = depth
        try:
            store, bucket, m, row, local_q = self.run_cell(script)
            return store, bucket, m, audit_cell.audit(store, KEY, row, local_q)
        finally:
            os.environ.pop('PISOT_SPLIT_DEPTH', None)

    def test_depth_0(self):
        store, bucket, m, rep = self.run_at('0')
        recs = list(self.outs(bucket).values())
        self.assertEqual({r['split_depth'] for r in recs if r['kind'] == 'split'}, {3})
        self.assertEqual({r['split_depth'] for r in recs if r['kind'] == 'partial'}, {0})
        self.assertEqual(recs[0]['identity']['split_depth'], 0)
        part = next(r for r in recs if r['kind'] == 'partial')
        self.assertEqual(len(part['children']), 1)          # depth 0: one resume spec
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))

    def test_depth_3(self):
        store, bucket, m, rep = self.run_at('3')
        recs = list(self.outs(bucket).values())
        self.assertEqual({r['split_depth'] for r in recs}, {3})
        self.assertEqual(recs[0]['identity']['split_depth'], 3)
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))

    def test_audit_catches_wrong_depth_on_a_split_record(self):
        os.environ['PISOT_SPLIT_DEPTH'] = '0'
        try:
            store, bucket, _, row, local_q = self.run_cell()
            pid, rec = next((p, r) for p, r in self.outs(bucket).items() if r['kind'] == 'split')
            rec['split_depth'] = 0                     # a mirror without "or 3"
            self.put_json(bucket, self.okey(pid), rec)
            rep = audit_cell.audit(store, KEY, row, local_q)
        finally:
            os.environ.pop('PISOT_SPLIT_DEPTH', None)
        self.assertFails(rep, f'piece {pid}: split with depth 0, but the local path splits with 3.')


class ErrorOutcome(Base):
    def test_error_that_the_local_path_splits_is_a_split_record(self):
        def script(spec, n, st):
            if n == 0:
                return {'status': 'error', 'spec': spec, 'elapsed': 1.0, 'error': 'boom'}
            return attempt_result(spec, n)
        store, bucket, m, row, local_q = self.run_cell(script)
        splits = [r for r in self.outs(bucket).values() if r['kind'] == 'split']
        self.assertEqual(len(splits), 1)
        self.assertEqual(len(splits[0]['children']), 2)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))


class RootsContent(Base):
    def test_roots_with_different_content(self):
        store, bucket, _, row, local_q = self.run_cell()
        rkey = f'{PREFIX}/pieces/{CELL}/roots.json'
        roots = json.loads(bucket.objs[rkey][0])
        spec = roots['roots'][-1]['spec']
        spec[1][1] += 1                                # one range widened
        roots['roots'][-1] = {'pid': pid_of(spec), 'spec': spec}
        roots['roots_sha256'] = piece_store.roots_sha256([r['pid'] for r in roots['roots']])
        self.put_json(bucket, rkey, roots)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'roots.json has 6 first pieces that differ from the 6')


@unittest.skipIf(_SKIP, _SKIP or '')
class AuditCli(Base):
    def test_parse_cell_and_read_row(self):
        self.assertEqual(audit_cell.parse_cell('A5.0.2'), KEY)
        self.assertEqual(audit_cell.parse_cell(CELL), KEY)
        with self.assertRaises(ValueError):
            audit_cell.parse_cell('A5.2')
        p = os.path.join(self.tmp(), 'results.jsonl')
        with open(p, 'w') as f:
            f.write(json.dumps({'case': 'A', 't': 5, 'delta': 0, 'L': 2, 'Q_count': 1}) + '\n')
            f.write('not json\n')
            f.write(json.dumps({'case': 'A', 't': 5, 'delta': 0, 'L': 2, 'Q_count': 2}) + '\n')
        self.assertEqual(audit_cell.read_row(p, KEY)['Q_count'], 2)
        self.assertIsNone(audit_cell.read_row(p, ('B', 5, 0, 2)))

    def cli(self, *argv, store=None):
        import contextlib, io as _io
        out = _io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = audit_cell.main(['--s3-queue', f's3://b/{PREFIX}', *argv],
                                 store=store or make_store()[0])
        return rc, out.getvalue()

    def results_file(self, row):
        p = os.path.join(self.tmp(), 'results.jsonl')
        with open(p, 'w') as f:
            f.write(json.dumps(row) + '\n')
        return p

    def test_clean_cell_exits_0(self):
        store, _, _, row, _ = self.run_cell()
        rc, out = self.cli('--cell', 'A5.0.2', '--results', self.results_file(row),
                           '--ckpt-dir', q_search.CKPT_DIR, store=store)
        self.assertEqual(rc, 0, out)
        self.assertIn('parts folder', out)

    def test_failed_check_exits_1(self):
        store, _, _, row, _ = self.run_cell()
        rc, out = self.cli('--cell', 'A5.0.2', '--results',
                           self.results_file(dict(row, Q_count=1)), store=store)
        self.assertEqual(rc, 1, out)
        self.assertIn('FAIL', out)

    def test_missing_results_file_exits_2(self):
        rc, out = self.cli('--cell', 'A5.0.2', '--results', '/nonexistent/results.jsonl')
        self.assertEqual(rc, 2)
        self.assertTrue(out.startswith('could not check: the results file'), out)
        self.assertNotIn('Traceback', out)

    def test_bad_cell_exits_2(self):
        rc, out = self.cli('--cell', 'A5.2', '--results', '/nonexistent')
        self.assertEqual(rc, 2)
        self.assertIn('could not check:', out)
        self.assertIn('write it as B13.1.7', out)

    def test_unexpected_error_exits_2(self):
        store, _, _, row, _ = self.run_cell()
        orig = q_search._continue_specs
        q_search._continue_specs = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('kaput'))
        try:
            rc, out = self.cli('--cell', 'A5.0.2', '--results', self.results_file(row),
                               store=store)
        finally:
            q_search._continue_specs = orig
        self.assertEqual(rc, 2, out)
        self.assertIn('could not check: recomputing the children of piece', out)
        self.assertIn('kaput', out)

    def test_unexpected_store_error_exits_2(self):
        store, _, _ = make_store()

        def broken(cell):
            raise RuntimeError('store blew up')
        store.get_roots = broken
        rc, out = self.cli('--cell', 'A5.0.2', '--results', self.results_file({}), store=store)
        self.assertEqual(rc, 2, out)
        self.assertEqual(out.strip(), 'could not check: RuntimeError: store blew up')

    def test_malformed_cursor_is_a_failed_check_not_a_crash(self):
        # validate_out rejects a cursor that is not a list of ints, so this is a
        # broken record (exit 1, plain message), not an audit crash.
        store, bucket, _, row, _ = self.run_cell()
        pfx = f'{PREFIX}/pieces/{CELL}/out/'
        k = next(k for k, v in bucket.objs.items()
                 if k.startswith(pfx) and json.loads(v[0])['kind'] == 'partial')
        rec = json.loads(bucket.objs[k][0])
        rec['cursor'] = ['x', None]
        bucket.objs[k] = (json.dumps(rec).encode(), '"t"')
        rc, out = self.cli('--cell', 'A5.0.2', '--results', self.results_file(row), store=store)
        self.assertEqual(rc, 1, out)
        self.assertIn('cursor', out)
        self.assertNotIn('Traceback', out)

    def test_qcache_lookup_uses_the_runs_trace_k(self):
        key, cell = ('A', 5, 1, 2), 'A_5_d1_L2'
        ckpt = self.tmp()
        q_search.CKPT_DIR = ckpt
        for tk in (1, 2):
            ceil = q_search.ceiling(*key, trace_k=tk)
            with open(q_search._qcache_path(5, 2, ceil, mode='A1B0', trace_k=tk), 'w') as f:
                f.write(f'tr{tk}-line\n')
        lines, source = audit_cell.read_local_q(key, ckpt_dir=ckpt, trace_k=1)
        self.assertEqual(lines, ['tr1-line'])
        store, _, _ = make_store()
        ident = make_mirror(store).identity(key)
        store.put_roots(cell, dict(ident, trace_k=1), [[[1, 1], [1, 2], [1, None]]])
        self.assertEqual(audit_cell.local_trace_k(store, cell), 1)
        rc, out = self.cli('--cell', 'A5.1.2', '--results', self.results_file({}),
                           '--ckpt-dir', ckpt, store=store)
        self.assertIn('the A1 qcache', out)
        self.assertIn('_tr1_', out)


if __name__ == '__main__':
    unittest.main()
