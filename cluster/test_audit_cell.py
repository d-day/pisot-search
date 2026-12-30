"""Tests for the piece mirror (muse-resume/pipeline/piece_mirror.py) and the
audit that checks it (cluster/audit_cell.py), Part B PR-2.

A small real cell (A5.0.2: six first pieces, split depth 4) is run through the
real q_search functions (load_or_init_split, apply_spec_outcome, and through
them _split_spec and _continue_specs) with made-up attempt results in place of
enum_q, exactly in the order worker.py calls them. No enum_q and no AWS: the
store is the real DynamoPieceStore (cluster/piece_store_dynamo.py) on the
in-memory DynamoDB client fake of cluster/test_piece_store_dynamo.py, under the
run's namespace test-runs/<run>, as the mirror uses it.

Run:  python3 -m unittest cluster.test_audit_cell -v
Needs sympy and mpmath (q_search imports them); skipped with a message if not.
"""
import base64, functools, gzip, json, os, shutil, subprocess, sys, tempfile, threading, time
import types, unittest
from unittest import mock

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
    import piece_store_dynamo
    from piece_store import pid_of
    from piece_store_dynamo import DynamoPieceStore
    from s3_queue import S3WorkQueue
    from test_piece_store import FakeClientError, PieceBucket
    from test_piece_store_dynamo import FakeDynamo
    REAL_BOTOCORE_PROBLEM = piece_mirror.botocore_problem

KEY = ('A', 5, 0, 2)
CELL = 'A_5_d0_L2'
RUN = 'r1'
PREFIX = f'q/test-runs/{RUN}'          # the run's S3 work queue (tasks, not records)
NS = f'test-runs/{RUN}'                # the run's namespace in the DynamoDB table
PK = f'{NS}/pieces/{CELL}'             # the partition of the cell's items
ON = {'PISOT_TEST_PIECE_MIRROR': 'dynamo'}


class Log:
    def __init__(self):
        self.lines = []

    def __call__(self, msg, **kw):
        self.lines.append(msg)

    def has(self, text):
        return any(text in ln for ln in self.lines)


class TableFake(FakeDynamo if _SKIP is None else object):
    """The DynamoDB client fake of test_piece_store_dynamo.py (items: (pk, sk)
    -> bytes; puts: every put_item key in order; put_script: per put_item
    step such as 'throttle'), plus get_fail: (pk, sk) -> how many reads of
    that item time out.  latency: seconds every call takes (default 0)."""

    def __init__(self, latency=0.0):
        super().__init__(page=1000, latency=latency)
        self.get_fail = {}

    def get_item(self, TableName, Key, ConsistentRead=None, **kw):
        key = (Key['pk']['S'], Key['sk']['S'])
        if self.get_fail.get(key, 0) > 0:
            self.get_fail[key] -= 1
            raise TimeoutError('read timed out')
        return super().get_item(TableName, Key, ConsistentRead=ConsistentRead, **kw)


def make_store(table=None):
    """(DynamoPieceStore of the run's namespace, its table fake, the same fake)."""
    t = table or TableFake()
    return DynamoPieceStore(client=t, host='h1', backoff=0, namespace=NS), t, t


def fake_botocore(client):
    """sys.modules entries for a botocore whose session makes `client`, so
    DynamoPieceStore's own in-process client path runs; .made records each
    create_client call."""
    made = []
    session = types.ModuleType('botocore.session')

    class Session:
        def create_client(self, service, region_name=None, config=None):
            made.append((service, region_name, config))
            return client
    session.get_session = Session
    config = types.ModuleType('botocore.config')
    config.Config = lambda **kw: kw
    root = types.ModuleType('botocore')
    root.session, root.config = session, config
    mods = {'botocore': root, 'botocore.session': session, 'botocore.config': config}
    return mods, made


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


#: Writer threads of the mirrors make_mirror builds.  The tests written for
#: the one-writer mirror run with 1 (a valid setting, and the one whose
#: strict first-in-first-out commit order they check); the *Writers4 classes
#: near the end run the same tests again with 4 (the default of build()).
#: inline: the tests written before version 2 records check the version 1
#: layout (data items, then the record), which the mirror still writes when
#: a version 2 record does not fit; they run with inline=False, unchanged.
#: The *Inline classes near the end run them again with inline=True (the
#: default of build() and PieceMirror), each layout-bound check replaced by
#: its version 2 rule.
_UNDER_TEST = {'writers': 1, 'inline': False}


def make_mirror(store, log=None, **kw):
    kw.setdefault('writers', _UNDER_TEST['writers'])
    kw.setdefault('inline', _UNDER_TEST['inline'])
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
        # These machines have no botocore; the mirror's start check is
        # patched to pass here and tested on its own (BotocoreCheck).
        p = mock.patch.object(piece_mirror, 'botocore_problem', return_value=None)
        p.start()
        self.addCleanup(p.stop)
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
        store, table, _ = make_store()
        self.log = log or Log()
        mirror = make_mirror(store, self.log)
        ckpt = self.tmp()
        st, row = simulate(ckpt, script, mirror, max_attempts)
        local_q, self.source = audit_cell.read_local_q(KEY, ckpt_dir=ckpt)
        return store, table, mirror, row, local_q

    def okey(self, pid):
        return (PK, f'out/{pid}.json')

    def outs(self, table):
        return {sk[len('out/'):-5]: json.loads(v) for (pk, sk), v in table.items.items()
                if pk == PK and sk.startswith('out/')}

    def put_json(self, table, key, rec):
        table.items[key] = json.dumps(rec, sort_keys=True).encode()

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
        msg = piece_mirror.check_args('', 's3://b/q', ON)
        self.assertIn('test runs only', msg)

    def test_refused_without_queue(self):
        msg = piece_mirror.check_args(RUN, '', ON)
        self.assertIn('S3 queue', msg)

    def test_refused_odd_value(self):
        self.assertIn('use dynamo', piece_mirror.check_args(RUN, f's3://b/{PREFIX}',
                                                       {'PISOT_TEST_PIECE_MIRROR': 'yes'}))

    def test_allowed_in_shared_test_run(self):
        self.assertIsNone(piece_mirror.check_args(RUN, f's3://b/{PREFIX}', ON))

    def test_build_refuses_a_queue_that_is_not_this_runs(self):
        log = Log()
        q = S3WorkQueue('s3://b/q', client=PieceBucket(), host='h1')
        self.assertIsNone(piece_mirror.build(q, RUN, {}, log=log, client=TableFake()))
        self.assertTrue(log.has('not started'))
        q2 = S3WorkQueue('s3://b/q/test-runs/other', client=PieceBucket(), host='h1')
        self.assertIsNone(piece_mirror.build(q2, RUN, {}, log=log, client=TableFake()))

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

    def build_with(self, env, client='fake'):
        import atexit
        q = S3WorkQueue(f's3://b/{PREFIX}', client=PieceBucket(), host='h1')
        log, registered = Log(), []
        real = atexit.register
        atexit.register = lambda fn, *a: registered.append((fn, a))
        try:
            m = piece_mirror.build(q, RUN, {}, log=log, env=env,
                                   client=TableFake() if client == 'fake' else client)
        finally:
            atexit.register = real
        _MIRRORS.append(m)
        return m, log, registered

    def test_drain_default_is_120(self):
        on = dict(ON)
        self.assertIsNone(piece_mirror.check_args(RUN, f's3://b/{PREFIX}', on))
        m, log, reg = self.build_with(on)
        self.assertEqual(reg, [(m.close_at_exit, ())])
        self.assertEqual(m.drain, 120)
        self.assertTrue(log.has('drain up to 120s at the end (10s on a stop signal)'))

    def test_drain_value_reaches_close(self):
        env = dict(ON, PISOT_TEST_PIECE_MIRROR_DRAIN_SEC='900')
        self.assertIsNone(piece_mirror.check_args(RUN, f's3://b/{PREFIX}', env))
        m, log, reg = self.build_with(env)
        self.assertEqual(reg, [(m.close_at_exit, ())])
        self.assertEqual(m.drain, 900)
        self.assertTrue(log.has('drain up to 900s at the end'))
        for ok in ('1', '7200'):
            self.assertEqual(piece_mirror.drain_sec({piece_mirror.DRAIN_ENV: ok}), int(ok))

    def test_drain_invalid_is_refused_at_startup(self):
        for bad in ('0', '7201', '-5', '1.5', 'abc', '2m'):
            env = dict(ON, PISOT_TEST_PIECE_MIRROR_DRAIN_SEC=bad)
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
        store, table, _ = make_store()
        st_b, row_b = simulate(b, clean_script, make_mirror(store))
        self.assertEqual(tree(a), tree(b))
        self.assertEqual(json.dumps(row_a, sort_keys=True), json.dumps(row_b, sort_keys=True))
        self.assertTrue(self.outs(table))       # and the mirror did write

    def test_failure_disables_once_and_changes_nothing(self):
        a, b = self.tmp(), self.tmp()
        simulate(a, clean_script, None)
        store, table, _ = make_store()
        calls = []

        def boom(*args):
            calls.append(args)
            raise RuntimeError('DynamoDB is down')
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
        store, table, m, _, _ = self.run_cell()
        rkey = (PK, 'roots.json')
        first_out = next(i for i, k in enumerate(table.puts) if k[1].startswith('out/'))
        self.assertLess(table.puts.index(rkey), first_out)
        self.assertTrue(m.on)
        self.assertEqual(m.n['roots_created'], 1)
        fresh, _, _ = make_store()
        with self.assertRaises(ValueError):
            fresh.commit_out(CELL, next(iter(self.outs(table).values())))

    def test_identity_change_mid_cell_disables_and_changes_nothing(self):
        # The identity of a cell's records changes after its roots were written
        # (as a changed PISOT_SPLIT_DEPTH would do): commit_out refuses the
        # record, the mirror switches off once, local files stay identical.
        a, b = self.tmp(), self.tmp()
        simulate(a, clean_script, None)
        store, table, _ = make_store()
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
        store, table, _ = make_store()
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
        self.assertFalse(any(sk.startswith('out/') for _, sk in table.items))

    def test_outcomes_after_the_switch_off_are_counted(self):
        # Every finished piece lands in one counter: once the mirror is off
        # the hooks queue nothing, and each turned-away outcome is counted.
        store, table, _ = make_store()
        log = Log()
        m = make_mirror(store, log)
        m._disable('switched off for the test')
        simulate(self.tmp(), clean_script, m)
        self.assertEqual((m.n['queued'], m.n['after_while_off']), (0, 12), m.n)
        self.assertTrue(log.has('"after_while_off": 12'))
        self.assertEqual(table.puts, [])

    def test_qcache_cell_is_skipped(self):
        store, _, _ = make_store()
        log = Log()
        m = make_mirror(store, log)
        m.qcache_finished(KEY)
        self.assertIn('A1 qcache', m.cell_off[KEY])


class AuditPasses(Base):
    def test_clean_cell_passes(self):
        store, table, m, row, local_q = self.run_cell()
        kinds = sorted(r['kind'] for r in self.outs(table).values())
        self.assertIn('split', kinds)
        self.assertIn('partial', kinds)
        rep = audit_cell.audit(store, KEY, row, local_q, local_source=self.source)
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))
        self.assertTrue(rep.text(CELL).startswith('PASS'))
        self.assertIn("the local one from the cell's parts folder", rep.text(CELL))

    def test_research_counters_do_not_change_the_verdict(self):
        store, table, m, row, local_q = self.run_cell()
        before = audit_cell.audit(store, KEY, row, local_q, local_source=self.source).text(CELL)
        for pid, rec in self.outs(table).items():
            if rec['kind'] != 'split':
                rec['research_counters'] = {'cube_pair_mode': 2, 'cube_pair_cuts': 9, 'tail_nodes': 5}
                self.put_json(table, self.okey(pid), rec)
        row['research_counters'] = {'cube_pair_mode': 2, 'cube_pair_cuts': 1, 'pieces_counted': 1}
        row['stderr'] += ' research: cube_pair_mode=2'
        rep = audit_cell.audit(store, KEY, row, local_q, local_source=self.source)
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))
        self.assertEqual(rep.text(CELL), before)

    def test_no_progress_stop_commits_nothing_and_the_retry_passes(self):
        store, table, m, row, local_q = self.run_cell(no_progress_script())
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
        store, table, q = make_store()
        simulate(self.tmp(), clean_script, make_mirror(store))
        m2 = make_mirror(make_store(q)[0])
        q_search.CKPT_DIR = self.tmp()
        st = q_search.load_or_init_split(*KEY)
        st['elapsed'] = 9.0
        m2.cell_loaded(KEY, st)
        self.assertTrue(m2._ensure_roots(KEY, m2.identity(KEY)))
        self.assertEqual(m2.n['roots_existed'], 1)


class AuditCatches(Base):
    def test_wrong_child_list(self):
        store, table, _, row, local_q = self.run_cell()
        outs = self.outs(table)
        pid, rec = next((p, r) for p, r in outs.items() if r['kind'] == 'partial')
        rec['children'] = rec['children'][:-1]     # one child dropped
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: its {len(rec["children"])} recorded children are not')

    def test_wrong_split_children(self):
        store, table, _, row, local_q = self.run_cell()
        outs = self.outs(table)
        pid, rec = next((p, r) for p, r in outs.items() if r['kind'] == 'split')
        a, b = [c['spec'] for c in rec['children']]
        a[1][1] -= 1
        b[1][0] -= 1                              # still a partition, split elsewhere
        rec['children'] = [{'pid': pid_of(a), 'spec': a}, {'pid': pid_of(b), 'spec': b}]
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: its 2 recorded children are not',
                         'reachable but never committed', 'committed but outside the tree')

    def test_corrupted_data_file(self):
        store, table, _, row, local_q = self.run_cell()
        k = next(k for k in sorted(table.items) if k[1].endswith('q.txt.gz'))
        body = table.items[k]
        table.items[k] = body[:-1] + bytes([body[-1] ^ 1])
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'q.txt.gz is corrupted', 'sha256')

    def test_missing_piece(self):
        store, table, _, row, local_q = self.run_cell()
        pid = next(p for p, r in sorted(self.outs(table).items()) if r['kind'] == 'done')
        del table.items[self.okey(pid)]
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'reachable but never committed', pid)

    def test_duplicate_piece(self):
        store, table, _, row, local_q = self.run_cell()
        rkey = (PK, 'roots.json')
        roots = json.loads(table.items[rkey])
        roots['roots'].append(roots['roots'][-1])
        roots['roots_sha256'] = piece_store.roots_sha256([r['pid'] for r in roots['roots']])
        self.put_json(table, rkey, roots)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'reached twice', 'differ from the')

    def test_duplicate_q_line(self):
        store, table, _, row, local_q = self.run_cell()
        outs = self.outs(table)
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
        self.put_json(table, self.okey(p1), r1)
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
        store, table, m, row, local_q = self.run_cell(no_progress_script(n_q=1))
        self.assertTrue(m.on)
        self.assertIn(KEY, m.cell_off)
        self.assertTrue(self.log.has('not a plain stop with no progress'))
        pid = pid_of({'ranges': [[11, 11], [3, 3], [5, 5], [2, 2]], 'resume': CURSOR})
        self.assertNotIn(pid, self.outs(table))

    def test_no_progress_piece_never_finished_is_missing(self):
        # attempts: 0 split, 1 partial, 2 the no-progress stop; then the run ends.
        store, table, m, row, _ = self.run_cell(no_progress_script(), max_attempts=3)
        self.assertEqual(m.n['no_progress'], 1)
        pid = pid_of({'ranges': [[11, 11], [3, 3], [5, 5], [2, 2]], 'resume': CURSOR})
        rep = audit_cell.audit(store, KEY, None, None)
        self.assertFails(rep, 'reachable but never committed', pid)

    def test_record_listing_itself_as_child_fails(self):
        store, table, _, row, local_q = self.run_cell()
        pid, rec = next((p, r) for p, r in self.outs(table).items() if r['kind'] == 'partial')
        rec['children'] = [{'pid': pid, 'spec': rec['spec']}]
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'lists itself as a child')

    def test_identity_differs(self):
        store, table, _, row, local_q = self.run_cell()
        pid, rec = next(iter(sorted(self.outs(table).items())))
        rec['identity'] = dict(rec['identity'], split_depth=5)
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'identity differs from roots.json')

    def test_no_roots(self):
        store, _, _ = make_store()
        rep = audit_cell.audit(store, KEY, {'Q_count': 0, 'survivors': []}, [])
        self.assertFails(rep, 'roots.json is missing')

    def test_unreadable_record_is_a_failure_not_absence(self):
        store, table, _, row, local_q = self.run_cell()
        pid = next(iter(sorted(self.outs(table))))
        table.get_fail[self.okey(pid)] = 99
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'could not all be read')


def wait_until(cond, what, timeout=30.0):
    """Poll `cond()` until it is true; fail with `what` after `timeout` s.  An event, not a clock, decides
    the test: the timeout only bounds a hang."""
    end = time.monotonic() + timeout
    while not cond():
        if time.monotonic() > end:
            raise AssertionError('timed out waiting for ' + what)
        time.sleep(0.005)


class SlowStore:
    """A piece store whose writes take `delay` seconds each (a slow or
    throttled table), optionally held at a gate, and that logs every write
    in order.  With `free` > 0 the first `free` writes pass and the gate holds
    the rest."""

    def __init__(self, store, delay=0.0, gate=None, free=0):
        self.s, self.delay, self.gate, self.free, self.calls = store, delay, gate, free, []

    def _slow(self, op, *ids):
        if self.gate is not None and len(self.calls) >= self.free:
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
    """The DynamoDB work runs in one background writer thread, off the dispatch loop."""

    DELAY = 0.1

    def slow_run(self, delay=DELAY, script=clean_script, **kw):
        store, table, _ = make_store()
        slow = SlowStore(store, delay)
        log = Log()
        m = make_mirror(slow, log, **kw)
        hooks = []
        ckpt = self.tmp()
        st, row = simulate(ckpt, script, m, after_hook=hooks.append)
        local_q, src = audit_cell.read_local_q(KEY, ckpt_dir=ckpt)
        return store, table, slow, m, log, hooks, row, local_q

    @hang_limit(60)
    def test_hooks_do_not_wait_for_s3(self):
        store, table, slow, m, log, hooks, row, local_q = self.slow_run()
        writes = len(slow.calls)
        self.assertEqual(writes, 1 + 3 * 11 + 1)           # roots; 10 done + 1 partial x 3; 1 split
        self.assertGreaterEqual(m.n['mirror_sec'], writes * self.DELAY * 0.9)
        # "No hook waited on a write" is proved without a clock by test_hooks_return_while_every_write_is_blocked;
        # the wall-clock ceilings that stood here failed on loaded runners.
        self.assertGreater(m.n['hook_sec'], 0)
        self.assertEqual(m.n['committed'], 12)
        self.assertEqual((m.n['queued'], m.n['dropped'], m.n['skipped']), (12, 0, 0))
        self.assertGreater(m.n['max_queue_depth'], 1)      # the search ran ahead of the store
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
        store, table, _ = make_store()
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
        store, table, _ = make_store()
        slow = SlowStore(store, 0.01)
        calls = []

        def commit_once_broken(cell, rec):
            calls.append(rec['pid'])
            if len(calls) == 1:
                raise RuntimeError('DynamoDB said no')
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
        # Every one of the 12 finished pieces is accounted for exactly once:
        # queued (all dropped, as above), or reported by the worker after the
        # switch-off, when the hooks queue nothing.  (This replaced
        # `dropped > 1`, which assumed the search had queued a second piece
        # before the first commit failed: true only when it outran the writer.)
        n = m.n
        self.assertEqual(n['queued'] + n['fell_behind'] + n['after_while_off'], 12, n)
        self.assertGreaterEqual(n['dropped'], 1, n)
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
    def test_hooks_return_while_every_write_is_blocked(self):
        # The dispatch loop must never wait on a write.  Hold every write: if any hook waited for one,
        # the simulated run could not finish.  No clock: it finishes, or the join below times out.
        store, _, _ = make_store()
        gate = threading.Event()
        slow = SlowStore(store, 0, gate)
        m = make_mirror(slow, Log())
        ckpt = self.tmp()
        box = {}

        def run():
            box['res'] = simulate(ckpt, clean_script, m, close=False)
        t = threading.Thread(target=run, daemon=True)
        t.start()
        try:
            t.join(30)
            self.assertFalse(t.is_alive(), 'a hook waited on a write that was blocked')
            self.assertEqual(slow.calls, [])                   # not one write had finished
            self.assertEqual(m.n['queued'], 12)
            self.assertGreater(m.n['max_queue_depth'], 1)      # the search ran ahead of the store
            self.assertGreater(m.n['hook_sec'], 0)
            time.sleep(0.5)                                    # the writes stay blocked this long ...
            self.assertLess(m.n['hook_sec'], 0.5)              # ... and none of it counted as hook time
        finally:
            gate.set()
        t.join(30)
        m.close()
        self.assertEqual(m.n['committed'], 12)
        local_q, _ = audit_cell.read_local_q(KEY, ckpt_dir=ckpt)
        rep = audit_cell.audit(store, KEY, box['res'][1], local_q)
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))

    @hang_limit(60)
    def test_close_returns_by_its_deadline_with_a_stuck_store(self):
        store, _, _ = make_store()
        gate = threading.Event()                           # never opened: the store hangs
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
        # Six writes pass, then the store holds the rest: the writers have finished at least one job when
        # close() runs, and cannot finish the rest, so the wait is cut off with a rate to report.  (Before,
        # the first job had to beat a 0.4 s timer, which a loaded runner lost.)
        store, _, _ = make_store()
        log = Log()
        gate = threading.Event()
        m = make_mirror(SlowStore(store, 0.01, gate, free=6), log)
        try:
            simulate(self.tmp(), clean_script, m, close=False)
            wait_until(lambda: m.n['jobs_done'] >= 1, 'a first job to be written')
            m.close(timeout=0.4)
        finally:
            gate.set()
        self.assertTrue(log.has('per job so far they need about'))
        self.assertTrue(log.has('Raise PISOT_TEST_PIECE_MIRROR_DRAIN_SEC'))

    @hang_limit(60)
    def test_counters_add_up_on_a_normal_run(self):
        store, table, slow, m, log, hooks, row, local_q = self.slow_run(delay=0.0)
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
            self.assertIsNone(piece_mirror.maybe_build(q, RUN, {}, log=Log(), env=env,
                                                       client=TableFake()))
        self.assertIsNone(piece_mirror.maybe_build(None, RUN, {}, log=Log(), env=ON,
                                                   client=TableFake()))
        self.assertEqual(set(threading.enumerate()), before)
        m = piece_mirror.maybe_build(q, RUN, {}, log=Log(), env=ON, client=TableFake())
        _MIRRORS.append(m)
        self.assertIsInstance(m, piece_mirror.PieceMirror)
        self.assertTrue(m._thread.is_alive())

    def test_unset_imports_no_piece_store_in_a_fresh_process(self):
        code = ("import sys, threading; sys.path.insert(0, %r); import piece_mirror; "
                "assert piece_mirror.maybe_build(object(), 'r1', {}, env={}) is None; "
                "assert piece_mirror.maybe_build(object(), 'r1', {}, "
                "env={'PISOT_TEST_PIECE_MIRROR': '0'}) is None; "
                "assert piece_mirror.maybe_build(None, 'r1', {}, "
                "env={'PISOT_TEST_PIECE_MIRROR': 'dynamo'}) is None; "
                "assert 'piece_store' not in sys.modules, 'piece_store imported'; "
                "assert 'piece_store_dynamo' not in sys.modules, 'piece_store_dynamo imported'; "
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
from test_piece_store_dynamo import FakeDynamo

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
m = piece_mirror.build(q, 'r1', {}, log=log, env={'PISOT_TEST_PIECE_MIRROR': 'dynamo',
                                                  piece_mirror.DRAIN_ENV: '1'},
                       client=FakeDynamo())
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
        self.gate = threading.Event()                     # never opened: the store hangs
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

    def first_done(self, table):
        return next((p, r) for p, r in sorted(self.outs(table).items()) if r['kind'] == 'done')

    def test_entry_lines_wrong(self):
        store, table, _, row, local_q = self.run_cell()
        pid, rec = self.first_done(table)
        self.ref_of(rec, 'q.txt.gz')['lines'] += 1
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: q.txt.gz has 2 lines, its entry says 3.')

    def test_entry_bytes_wrong(self):
        store, table, _, row, local_q = self.run_cell()
        pid, rec = self.first_done(table)
        self.ref_of(rec, 'surv.jsonl.gz')['bytes'] += 1
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: surv.jsonl.gz is corrupted', 'bytes, record says')

    def test_record_q_count_disagrees_with_its_file(self):
        store, table, _, row, local_q = self.run_cell()
        pid, rec = self.first_done(table)
        rec['Q_count'] += 1
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: 2 Q lines, record says 3.')

    def test_record_survivors_disagree_with_its_file(self):
        store, table, _, row, local_q = self.run_cell()
        pid, rec = self.first_done(table)
        rec['survivors'] += 1
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: 1 survivors, record says 2.')

    def test_records_sum_disagrees_with_files_when_a_file_is_missing(self):
        # The per-cell sum only differs from the per-piece counts when a Q
        # file could not be read: its record still counts its Q_count.
        store, table, _, row, local_q = self.run_cell()
        pid, rec = self.first_done(table)
        del table.items[store._key(self.ref_of(rec, 'q.txt.gz')['key'])]
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'records add up to 22 Q lines, their files hold 20.')


class SplitDepths(Base):
    """Mirror and audit at PISOT_SPLIT_DEPTH=0 (split uses 3, continue uses 0)
    and at 3 (below the cell's default 4)."""

    def run_at(self, depth, script=clean_script):
        os.environ['PISOT_SPLIT_DEPTH'] = depth
        try:
            store, table, m, row, local_q = self.run_cell(script)
            return store, table, m, audit_cell.audit(store, KEY, row, local_q)
        finally:
            os.environ.pop('PISOT_SPLIT_DEPTH', None)

    def test_depth_0(self):
        store, table, m, rep = self.run_at('0')
        recs = list(self.outs(table).values())
        self.assertEqual({r['split_depth'] for r in recs if r['kind'] == 'split'}, {3})
        self.assertEqual({r['split_depth'] for r in recs if r['kind'] == 'partial'}, {0})
        self.assertEqual(recs[0]['identity']['split_depth'], 0)
        part = next(r for r in recs if r['kind'] == 'partial')
        self.assertEqual(len(part['children']), 1)          # depth 0: one resume spec
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))

    def test_depth_3(self):
        store, table, m, rep = self.run_at('3')
        recs = list(self.outs(table).values())
        self.assertEqual({r['split_depth'] for r in recs}, {3})
        self.assertEqual(recs[0]['identity']['split_depth'], 3)
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))

    def test_audit_catches_wrong_depth_on_a_split_record(self):
        os.environ['PISOT_SPLIT_DEPTH'] = '0'
        try:
            store, table, _, row, local_q = self.run_cell()
            pid, rec = next((p, r) for p, r in self.outs(table).items() if r['kind'] == 'split')
            rec['split_depth'] = 0                     # a mirror without "or 3"
            self.put_json(table, self.okey(pid), rec)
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
        store, table, m, row, local_q = self.run_cell(script)
        splits = [r for r in self.outs(table).values() if r['kind'] == 'split']
        self.assertEqual(len(splits), 1)
        self.assertEqual(len(splits[0]['children']), 2)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))


class RootsContent(Base):
    def test_roots_with_different_content(self):
        store, table, _, row, local_q = self.run_cell()
        rkey = (PK, 'roots.json')
        roots = json.loads(table.items[rkey])
        spec = roots['roots'][-1]['spec']
        spec[1][1] += 1                                # one range widened
        roots['roots'][-1] = {'pid': pid_of(spec), 'spec': spec}
        roots['roots_sha256'] = piece_store.roots_sha256([r['pid'] for r in roots['roots']])
        self.put_json(table, rkey, roots)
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
            rc = audit_cell.main(['--test-run', RUN, *argv],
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
        store, table, _, row, _ = self.run_cell()
        k = next(k for k, v in table.items.items()
                 if k[0] == PK and k[1].startswith('out/') and json.loads(v)['kind'] == 'partial')
        rec = json.loads(table.items[k])
        rec['cursor'] = ['x', None]
        table.items[k] = json.dumps(rec).encode()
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



def big_q_script(big_pid_box, n_lines=8000):
    """clean_script, but one finished piece (attempt 3) writes random Q lines
    whose q.txt.gz is over DynamoDB's 400 KB item limit."""
    def script(spec, n, st):
        res = clean_script(spec, n, st)
        if n != 3:
            return res
        lines = [os.urandom(64).hex() for _ in range(n_lines)]
        pdir = q_search._parts_dir(*KEY)
        q_search._atomic_write(os.path.join(pdir, q_search._spec_tag(spec) + '.txt'),
                               '\n'.join(lines) + '\n')
        big_pid_box.append(pid_of(spec))
        return dict(res, Q_count=len(lines),
                    survivors=[{'Q': lines[0], 'lll_status': 'EMPTY', 'n': n}])
    return script


class SlowDynamo(TableFake if _SKIP is None else object):
    """A table whose every put_item takes `delay` seconds (slow or throttled),
    and waits for `gate` first when one is given."""

    def __init__(self, delay, gate=None):
        super().__init__()
        self.delay, self.gate = delay, gate

    def put_item(self, *a, **kw):
        if self.gate is not None:
            self.gate.wait()
        time.sleep(self.delay)
        return super().put_item(*a, **kw)


class BotocoreCheck(Base):
    """PISOT_TEST_PIECE_MIRROR=dynamo needs botocore; worker.py refuses at start."""

    def test_missing_botocore_is_refused_at_start(self):
        with mock.patch.object(piece_mirror, 'botocore_problem',
                               return_value="ModuleNotFoundError('botocore')"):
            msg = piece_mirror.check_args(RUN, f's3://b/{PREFIX}', ON)
        self.assertIn('needs botocore', msg)
        self.assertIn('aws command line', msg)
        self.assertIn("ModuleNotFoundError('botocore')", msg)

    def test_the_real_check(self):
        with mock.patch.dict(sys.modules, {'botocore': None, 'botocore.session': None,
                                           'botocore.config': None}):
            self.assertIsNotNone(REAL_BOTOCORE_PROBLEM())
        mods, _ = fake_botocore(TableFake())
        with mock.patch.dict(sys.modules, mods):
            self.assertIsNone(REAL_BOTOCORE_PROBLEM())

    def test_off_never_checks_botocore(self):
        with mock.patch.object(piece_mirror, 'botocore_problem',
                               side_effect=AssertionError('checked')):
            for env in ({}, {'PISOT_TEST_PIECE_MIRROR': '0'}):
                self.assertIsNone(piece_mirror.check_args(RUN, f's3://b/{PREFIX}', env))


class DynamoSelected(Base):
    """dynamo is the one store; the old S3 value 1 is refused, never mapped."""

    def test_dynamo_builds_a_dynamo_store_in_the_runs_namespace(self):
        table = TableFake()
        mods, made = fake_botocore(table)
        with mock.patch.dict(sys.modules, mods):
            m, log, reg = self.build_with(ON, client=None)   # its own in-process client
        self.assertIsInstance(m.store, DynamoPieceStore)
        self.assertEqual((m.store.table, m.store.region, m.store.namespace),
                         ('pisot-pieces', 'us-east-1', NS))
        self.assertEqual([(s, r) for s, r, _ in made], [('dynamodb', 'us-east-1')])
        self.assertIs(m.store.ddb, table)
        self.assertTrue(log.has('copying piece outcomes to DynamoDB table pisot-pieces '
                                f'(us-east-1) under {NS}/pieces/'))
        simulate(self.tmp(), clean_script, m)
        self.assertEqual(m.n['committed'], 12)
        self.assertTrue(table.items)
        self.assertTrue(all(pk == PK for pk, _ in table.items))

    build_with = MirrorGate.build_with

    def test_old_value_1_is_refused_with_a_pointer_to_dynamo(self):
        msg = piece_mirror.check_args(RUN, f's3://b/{PREFIX}', {'PISOT_TEST_PIECE_MIRROR': '1'})
        self.assertIn('PISOT_TEST_PIECE_MIRROR=dynamo', msg)
        self.assertIn('S3 piece store, which is gone', msg)
        before = set(threading.enumerate())
        q = S3WorkQueue(f's3://b/{PREFIX}', client=PieceBucket(), host='h1')
        log = Log()
        self.assertIsNone(piece_mirror.maybe_build(q, RUN, {}, log=log,
                                                   env={'PISOT_TEST_PIECE_MIRROR': '1'},
                                                   client=TableFake()))
        self.assertTrue(log.has('not started'))
        self.assertTrue(log.has('Use PISOT_TEST_PIECE_MIRROR=dynamo'))
        self.assertEqual(set(threading.enumerate()), before)

    def test_value_passes_test_sh_set(self):
        import re
        src = open(os.path.join(HERE, 'ops', 'test.sh'), encoding='utf-8').read()
        val = re.search(r'\[\[ "\$v" =~ (\^[^ ]+\$) \]\]', src)
        self.assertIsNotNone(val, 'the --set value check in test.sh moved')
        self.assertTrue(re.fullmatch(val.group(1), piece_mirror.ON), val.group(1))

    def test_no_aws_cli_anywhere_in_the_mirror_or_audit(self):
        for path in (os.path.join(PIPELINE, 'piece_mirror.py'),
                     os.path.join(HERE, 'audit_cell.py')):
            src = open(path, encoding='utf-8').read()
            self.assertNotIn('subprocess', src, path)
            self.assertNotIn('S3WorkQueue(', src, path)
            self.assertNotIn('PieceStore(s3q', src, path)


class Oversize(Base):
    """A data file over the 400 KB item limit is skipped, never stalls the cell,
    and the audit reports it as not checked (exit 2), never as passed."""

    def test_big_data_skipped_committed_and_audited_as_not_checked(self):
        box = []
        store, table, m, row, local_q = self.run_cell(big_q_script(box))
        big = box[0]
        self.assertTrue(m.on)
        self.assertEqual(m.n['data_skipped'], 1)
        self.assertEqual(m.n['committed'], 12)          # every piece still committed
        self.assertEqual(sum('not stored (over the DynamoDB item limit)' in ln
                             for ln in self.log.lines), 1)
        self.assertTrue(self.log.has('"data_skipped": 1'))
        rec = self.outs(table)[big]
        self.assertEqual(rec['data_skipped'], ['q.txt.gz'])
        ref = next(d for d in rec['data'] if d['name'] == 'q.txt.gz')
        self.assertEqual(ref['lines'], 8000)
        self.assertGreater(ref['bytes'], piece_store_dynamo.MAX_ITEM_BYTES)
        self.assertNotIn(store._key(ref['key']), table.items)     # never written
        surv = next(d for d in rec['data'] if d['name'] == 'surv.jsonl.gz')
        self.assertIn(store._key(surv['key']), table.items)       # the small one was
        rep = audit_cell.audit(store, KEY, row, local_q, local_source=self.source)
        self.assertEqual(rep.status, audit_cell.UNCHECKED, rep.text(CELL))
        self.assertEqual(rep.failed, [])
        text = rep.text(CELL)
        self.assertTrue(text.startswith('INCOMPLETE'), text)
        self.assertIn(f'piece {big}: q.txt.gz', text)
        self.assertIn('was not stored', text)
        self.assertIn('the Q set was not compared', text)
        self.assertIn('local Q_count', text)
        rc, out = AuditCli.cli(self, '--cell', 'A5.0.2', '--results',
                               AuditCli.results_file(self, row), store=store)
        self.assertEqual(rc, 2, out)

    @hang_limit(60)
    def test_big_data_does_not_hold_up_the_hooks(self):
        box, hooks = [], []
        store, table, _ = make_store()
        m = make_mirror(store)
        simulate(self.tmp(), big_q_script(box), m, after_hook=hooks.append)
        self.assertLess(max(hooks), 0.05)
        self.assertTrue(m.on)

    def test_a_skipped_marker_never_passes(self):
        store, table, _, row, local_q = self.run_cell()
        pid, rec = next((p, r) for p, r in sorted(self.outs(table).items())
                        if r['kind'] == 'done')
        rec['data_skipped'] = ['surv.jsonl.gz']
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertEqual(rep.status, audit_cell.UNCHECKED, rep.text(CELL))
        self.assertIn('survivors were not compared', rep.text(CELL))

    def test_a_malformed_marker_fails(self):
        store, table, _, row, local_q = self.run_cell()
        pid, rec = next((p, r) for p, r in sorted(self.outs(table).items())
                        if r['kind'] == 'done')
        rec['data_skipped'] = 'q.txt.gz'
        self.put_json(table, self.okey(pid), rec)
        self.assertFails(audit_cell.audit(store, KEY, row, local_q), 'data_skipped')

    def test_a_record_too_big_skips_the_cell_and_the_audit_fails(self):
        store, table, _ = make_store()
        real = store.commit_out
        calls = []

        def commit(cell, rec):
            calls.append(rec['pid'])
            if len(calls) == 3:
                raise piece_store_dynamo.ItemTooLarge('out/x.json', 500000)
            return real(cell, rec)
        store.commit_out = commit
        log = Log()
        m = make_mirror(store, log)
        ckpt = self.tmp()
        st, row = simulate(ckpt, clean_script, m)
        self.assertTrue(m.on)                          # the mirror goes on for other cells
        self.assertIn(KEY, m.cell_off)
        self.assertTrue(log.has('its record does not fit in one DynamoDB item'))
        n = m.n
        self.assertEqual(n['queued'], n['committed'] + n['already_committed'] + n['dropped']
                         + n['skipped'])
        local_q, _ = audit_cell.read_local_q(KEY, ckpt_dir=ckpt)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'reachable but never committed')

    def test_other_value_errors_still_switch_the_mirror_off(self):
        store, table, _ = make_store()

        def bad(*a):
            raise ValueError('already holds different bytes')
        store.put_data = bad
        log = Log()
        m = make_mirror(store, log)
        simulate(self.tmp(), clean_script, m)
        self.assertFalse(m.on)
        self.assertEqual(m.n['data_skipped'], 0)
        self.assertTrue(log.has('writer failed'))


class Throttling(Base):
    """The table is provisioned at 25 writes/s: throttling is retried in the
    writer thread, never in the search."""

    def test_throttled_writes_are_retried_and_counted(self):
        table = TableFake()
        table.put_script = ['throttle', None, 'throttle2', 'throttle', None]
        store, _, _ = make_store(table)
        log = Log()
        m = make_mirror(store, log)
        ckpt = self.tmp()
        st, row = simulate(ckpt, clean_script, m)
        self.assertTrue(m.on)
        self.assertEqual(m.n['committed'], 12)
        self.assertEqual(store.counters['throttled'], 3)
        self.assertTrue(log.has('"throttled": 3'))
        local_q, _ = audit_cell.read_local_q(KEY, ckpt_dir=ckpt)
        self.assertEqual(audit_cell.audit(store, KEY, row, local_q).status, audit_cell.PASS)

    def test_the_store_backs_off_between_tries(self):
        table = TableFake()
        table.put_script = ['throttle', 'throttle']
        store = DynamoPieceStore(client=table, host='h1', backoff=0.01, namespace=NS)
        m = make_mirror(store)
        with mock.patch('piece_store_dynamo.time.sleep') as sl:
            simulate(self.tmp(), clean_script, m)
        self.assertEqual(sl.call_count, 2)
        self.assertEqual(m.n['committed'], 12)

    def test_endless_throttling_switches_off_and_the_audit_fails(self):
        a, b = self.tmp(), self.tmp()
        simulate(a, clean_script, None)
        table = TableFake()
        table.put_script = ['throttle'] * 1000
        store, _, _ = make_store(table)
        log = Log()
        m = make_mirror(store, log)
        st, row = simulate(b, clean_script, m)
        self.assertEqual(tree(a), tree(b))             # the search is unchanged
        self.assertFalse(m.on)
        self.assertTrue(log.has('writer failed'))
        self.assertEqual(m.n['committed'], 0)
        rep = audit_cell.audit(store, KEY, row, None)
        self.assertFails(rep, 'roots.json is missing')

    @hang_limit(60)
    def test_hook_sec_stays_tiny_with_a_slow_table(self):
        delay = 0.03
        store, table, _ = make_store(SlowDynamo(delay))
        log = Log()
        m = make_mirror(store, log)
        hooks = []
        ckpt = self.tmp()
        st, row = simulate(ckpt, clean_script, m, after_hook=hooks.append)
        self.assertEqual(len(table.puts), 1 + 3 * 11 + 1)
        self.assertGreaterEqual(m.n['mirror_sec'], len(table.puts) * delay * 0.9)
        # (the wall-clock ceilings on max(hooks) and hook_sec failed on loaded runners; the hooks never
        # waiting on the table is proved without a clock by test_hooks_return_while_the_table_is_blocked)
        self.assertGreater(m.n['max_queue_depth'], 1)
        local_q, _ = audit_cell.read_local_q(KEY, ckpt_dir=ckpt)
        self.assertEqual(audit_cell.audit(store, KEY, row, local_q).status, audit_cell.PASS)

    @hang_limit(60)
    def test_hooks_return_while_the_table_is_blocked(self):
        # As test_hooks_return_while_every_write_is_blocked, through the DynamoDB client: every put_item
        # waits on a gate, and the simulated run must still finish with not one write done.
        gate = threading.Event()
        store, table, _ = make_store(SlowDynamo(0.03, gate))
        m = make_mirror(store, Log())
        ckpt = self.tmp()
        box = {}

        def run():
            box['res'] = simulate(ckpt, clean_script, m, close=False)
        t = threading.Thread(target=run, daemon=True)
        t.start()
        try:
            t.join(30)
            self.assertFalse(t.is_alive(), 'a hook waited on a table put that was blocked')
            self.assertEqual(table.puts, [])
            self.assertGreater(m.n['max_queue_depth'], 1)
        finally:
            gate.set()
        t.join(30)
        m.close()
        local_q, _ = audit_cell.read_local_q(KEY, ckpt_dir=ckpt)
        self.assertEqual(audit_cell.audit(store, KEY, box['res'][1], local_q).status, audit_cell.PASS)

    @hang_limit(60)
    def test_queue_full_drop_is_reported_and_the_audit_does_not_pass(self):
        store, table, _ = make_store()
        gate = threading.Event()
        log = Log()
        m = make_mirror(SlowStore(store, 0, gate), log, max_queue=2)
        ckpt = self.tmp()
        try:
            st, row = simulate(ckpt, clean_script, m, close=False)
        finally:
            gate.set()
        m.close()
        self.assertEqual(m.n['fell_behind'], 1)
        self.assertTrue(log.has('mirror fell behind: '))
        self.assertTrue(log.has('jobs waiting for DynamoDB'))
        self.assertTrue(log.has('"fell_behind": 1'))
        local_q, _ = audit_cell.read_local_q(KEY, ckpt_dir=ckpt)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertEqual(rep.status, audit_cell.FAIL, rep.text(CELL))


class GuardedAndStop(Base):
    """Review nits: an off mirror still prints what the writer left; a stop
    signal waits min(drain, STOP_DRAIN_SEC)."""

    def test_off_mirror_flushes_the_writers_messages(self):
        store, _, _ = make_store()
        log = Log()
        m = make_mirror(store, log)
        m.on = False
        m._msgs.append('a line the writer left')
        self.assertIsNone(m.before({'queue': []}, {}))
        self.assertEqual(log.lines, ['a line the writer left'])

    @hang_limit(10)
    def test_stop_signal_wait_is_never_longer_than_the_drain(self):
        stop, on_signal = worker_stop_handler()
        store, _, _ = make_store()
        gate = threading.Event()
        self.addCleanup(gate.set)
        log = Log()
        m = make_mirror(SlowStore(store, 0, gate), log, drain=0.3, stop_state=stop)
        simulate(self.tmp(), clean_script, m, close=False)
        on_signal(15, None)
        t0 = time.perf_counter()
        m.close_at_exit()
        self.assertLess(time.perf_counter() - t0, 2.0)   # 0.3 s, not STOP_DRAIN_SEC = 10
        self.assertTrue(log.has('writer still busy after 0.3s (the worker is stopping on a '
                                'signal)'), log.lines)


class AuditThroughDynamo(Base):
    """audit_cell.py reads the records through DynamoPieceStore (its own
    in-process client), in the run's namespace; never --s3-queue."""

    def results_file(self, row):
        return AuditCli.results_file(self, row)

    def test_cli_reads_through_its_own_dynamo_client(self):
        store, table, _, row, _ = self.run_cell()
        mods, made = fake_botocore(table)
        import contextlib, io as _io
        out = _io.StringIO()
        with mock.patch.dict(sys.modules, mods), contextlib.redirect_stdout(out), \
                mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('PISOT_PIECES_TABLE', None)
            os.environ.pop('PISOT_PIECES_REGION', None)
            rc = audit_cell.main(['--test-run', RUN, '--cell', 'A5.0.2', '--results',
                                  self.results_file(row), '--ckpt-dir', q_search.CKPT_DIR])
        self.assertEqual(rc, 0, out.getvalue())
        self.assertEqual([(s, r) for s, r, _ in made], [('dynamodb', 'us-east-1')])
        self.assertTrue(table.queries)                      # listed by Query
        self.assertTrue(all(g[0] == PK for g in table.gets))

    def test_another_run_id_sees_no_records(self):
        store, table, _, row, _ = self.run_cell()
        mods, _ = fake_botocore(table)
        import contextlib, io as _io
        out = _io.StringIO()
        with mock.patch.dict(sys.modules, mods), contextlib.redirect_stdout(out):
            rc = audit_cell.main(['--test-run', 'r2', '--cell', 'A5.0.2', '--results',
                                  self.results_file(row)])
        self.assertEqual(rc, 1, out.getvalue())
        self.assertIn('roots.json is missing', out.getvalue())

    def test_table_and_region_options_and_env_defaults(self):
        seen = []
        store, _, _ = make_store()

        def fake_open(run, table, region):
            seen.append((run, table, region))
            return store
        import contextlib, io as _io
        with mock.patch.object(audit_cell, 'open_store', fake_open), \
                contextlib.redirect_stdout(_io.StringIO()):
            with mock.patch.dict(os.environ, {'PISOT_PIECES_TABLE': 't-env',
                                              'PISOT_PIECES_REGION': 'eu-west-1'}):
                audit_cell.main(['--test-run', RUN, '--cell', 'A5.0.2', '--results',
                                 self.results_file({})])
            audit_cell.main(['--test-run', RUN, '--cell', 'A5.0.2', '--results',
                             self.results_file({}), '--table', 't2', '--region', 'r-2'])
        self.assertEqual(seen, [(RUN, 't-env', 'eu-west-1'), (RUN, 't2', 'r-2')])

    def test_proof_queue_namespace_is_the_one_the_worker_writes(self):
        import piece_worker

        class Q:
            def __init__(self, prefix):
                self.prefix = prefix
        for given, prefix in (('q/t14', 'q/t14'), ('s3://some-bucket/q/t14', 'q/t14'),
                              ('/q/t14/', 'q/t14'), ('s3://b/a/b-c_d.e/', 'a/b-c_d.e')):
            self.assertEqual(audit_cell.proof_namespace(given),
                             piece_worker.run_namespace(Q(prefix), ''), given)
        self.assertNotIn('some-bucket', audit_cell.proof_namespace('s3://some-bucket/q/t14'))

    def test_proof_queue_refuses_what_names_no_path(self):
        for bad in ('', '   ', '/', 's3://bucket', 's3://bucket/', '../x', 'q/../x', 'q//t14',
                    'a b', 'q/t14?x', './q'):
            with self.assertRaises(audit_cell.CouldNotCheck, msg=repr(bad)):
                audit_cell.proof_namespace(bad)

    def test_proof_queue_opens_the_store_in_the_proof_namespace(self):
        _, table, _ = make_store()
        mods, made = fake_botocore(table)
        with mock.patch.dict(sys.modules, mods):
            store = audit_cell.open_store('', 't-2', 'us-east-2', proof_queue='s3://b/q/t14')
            other = audit_cell.open_store(RUN, 't-2', 'us-east-2')
        self.assertEqual((store.namespace, store.table, store.region),
                         ('proof/q/t14', 't-2', 'us-east-2'))
        self.assertEqual(other.namespace, NS)

    def test_proof_queue_goes_through_main_and_test_run_is_unchanged(self):
        seen = []
        store, _, _ = make_store()

        def fake_open(run, table, region, **kw):
            seen.append((run, table, region, kw))
            return store
        import contextlib, io as _io
        with mock.patch.object(audit_cell, 'open_store', fake_open), \
                contextlib.redirect_stdout(_io.StringIO()):
            audit_cell.main(['--proof-queue', 'q/t14', '--cell', 'A5.0.2', '--results',
                             self.results_file({}), '--table', 't2', '--region', 'r-2'])
            audit_cell.main(['--test-run', RUN, '--cell', 'A5.0.2', '--results',
                             self.results_file({})])
        self.assertEqual(seen[0], (None, 't2', 'r-2', {'proof_queue': 'q/t14'}))
        self.assertEqual(seen[1][0], RUN)
        self.assertEqual(seen[1][3], {})

    def test_exactly_one_of_test_run_and_proof_queue(self):
        import contextlib, io as _io
        for argv in ([], ['--test-run', RUN, '--proof-queue', 'q/t14']):
            with contextlib.redirect_stderr(_io.StringIO()), self.assertRaises(SystemExit) as cm:
                audit_cell.main([*argv, '--cell', 'A5.0.2', '--results', self.results_file({})])
            self.assertEqual(cm.exception.code, 2, argv)

    def test_missing_botocore_exits_2_with_a_plain_message(self):
        import contextlib, io as _io
        out = _io.StringIO()
        with mock.patch.dict(sys.modules, {'botocore': None, 'botocore.session': None,
                                           'botocore.config': None}), \
                contextlib.redirect_stdout(out):
            rc = audit_cell.main(['--test-run', RUN, '--cell', 'A5.0.2', '--results',
                                  self.results_file({})])
        self.assertEqual(rc, 2)
        self.assertIn('could not check: botocore', out.getvalue())
        self.assertIn('never read through the aws command line', out.getvalue())

    def test_bad_run_id_exits_2(self):
        import contextlib, io as _io
        out = _io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = audit_cell.main(['--test-run', 'a/b', '--cell', 'A5.0.2', '--results',
                                  self.results_file({})])
        self.assertEqual(rc, 2)
        self.assertIn("could not check: --test-run 'a/b'", out.getvalue())

    def test_s3_queue_option_is_gone(self):
        import contextlib, io as _io
        with contextlib.redirect_stderr(_io.StringIO()), self.assertRaises(SystemExit) as cm:
            audit_cell.main(['--s3-queue', f's3://b/{PREFIX}', '--cell', 'A5.0.2',
                             '--results', 'x'])
        self.assertEqual(cm.exception.code, 2)


# ---------------------------------------------------------------------------
# Several writer threads (PISOT_TEST_PIECE_MIRROR_WRITERS; build() uses 4)
# ---------------------------------------------------------------------------
class _Writers4:
    """Mixin: every test of the class it is mixed into, again with 4 writer
    threads.  A test whose check holds only for one writer (strict commit
    order, at most one call before a failure is seen) is replaced in the
    subclass by the rule that holds for several; the original still runs,
    unchanged, with one writer."""

    def setUp(self):
        super().setUp()
        old = _UNDER_TEST['writers']
        _UNDER_TEST['writers'] = 4
        self.addCleanup(_UNDER_TEST.__setitem__, 'writers', old)


class MirrorLeavesLocalAloneWriters4(_Writers4, MirrorLeavesLocalAlone):
    def test_failure_disables_once_and_changes_nothing(self):
        # One writer: put_data is called once.  Four: the cell's other jobs
        # start as soon as roots.json is settled, so up to one call per
        # writer may already be under way when the first failure switches
        # the mirror off; none starts after that.
        a, b = self.tmp(), self.tmp()
        simulate(a, clean_script, None)
        store, table, _ = make_store()
        calls = []

        def boom(*args):
            calls.append(args)
            raise RuntimeError('DynamoDB is down')
        store.put_data = boom
        log = Log()
        m = make_mirror(store, log)
        simulate(b, clean_script, m)
        self.assertEqual(tree(a), tree(b))
        self.assertFalse(m.on)
        self.assertGreaterEqual(len(calls), 1)
        self.assertLessEqual(len(calls), 4)
        self.assertEqual(sum('disabled' in ln for ln in log.lines), 1)
        n = m.n
        self.assertEqual(n['queued'], n['committed'] + n['already_committed'] + n['dropped']
                         + n['skipped'])


class WriterThreadWriters4(_Writers4, WriterThread):
    # Already runs with build()'s default of 4 writers in WriterThread, and
    # takes a minute: not repeated.
    test_real_exit_after_a_cut_off_wait_exits_0 = None

    @hang_limit(60)
    def test_order_roots_then_data_then_commit_in_finish_order(self):
        # Several writers: roots.json first, each piece's data before its
        # commit, every finished piece committed exactly once (in any order).
        store, _, _ = make_store()
        slow = SlowStore(store, 0.02)
        m = make_mirror(slow)
        finished = []
        real = m._enqueue
        m._enqueue = lambda job: (finished.append(job['pid']), real(job))
        simulate(self.tmp(), clean_script, m)
        self.assertEqual(slow.calls[0], ('roots', CELL))
        commits = [c[2] for c in slow.calls if c[0] == 'commit']
        self.assertEqual(sorted(commits), sorted(finished))
        self.assertEqual(len(set(commits)), len(commits))
        for pid in finished:
            ops = [i for i, c in enumerate(slow.calls) if len(c) > 2 and c[2] == pid]
            kinds = [slow.calls[i][0] for i in ops]
            self.assertEqual(kinds[-1], 'commit', pid)
            self.assertTrue(all(k == 'data' for k in kinds[:-1]), kinds)

    @hang_limit(60)
    def test_writer_error_disables_once_drops_rest_and_changes_nothing(self):
        # One writer: nothing commits after the failed commit.  Four: jobs
        # other writers had already started may still commit; each is then
        # committed once, the failed piece never, and every job is counted once.
        a, b = self.tmp(), self.tmp()
        simulate(a, clean_script, None)
        store, table, _ = make_store()
        slow = SlowStore(store, 0.01)
        calls, failed = [], []

        def commit_once_broken(cell, rec):
            calls.append(rec['pid'])
            if len(calls) == 1:
                failed.append(rec['pid'])
                raise RuntimeError('DynamoDB said no')
            return store.commit_out(cell, rec)
        slow.commit_out = commit_once_broken
        log = Log()
        m = make_mirror(slow, log)
        simulate(b, clean_script, m)
        self.assertEqual(tree(a), tree(b))
        self.assertFalse(m.on)
        self.assertLessEqual(len(calls), 4)
        outs = self.outs(table)
        self.assertNotIn(failed[0], outs)
        self.assertEqual(m.n['committed'], len(outs))
        out_puts = [k for k in table.puts if k[1].startswith('out/')]
        self.assertEqual(len(out_puts), len(set(out_puts)))     # no piece written twice
        n = m.n
        self.assertEqual(n['queued'], n['committed'] + n['already_committed'] + n['dropped']
                         + n['skipped'])
        # Every one of the 12 finished pieces is accounted for exactly once:
        # queued (then in one of the counters above), or reported by the
        # worker after the switch-off, when the hooks queue nothing.  (This
        # replaced `dropped >= 12 - 3`, which assumed all 12 were queued
        # before the failure: true only when the search outran the writers.)
        self.assertEqual(n['queued'] + n['fell_behind'] + n['after_while_off'], 12, n)
        # Of the queued jobs, at most the 3 other writers' (already started)
        # may commit; every other one is dropped.
        self.assertGreaterEqual(n['dropped'], n['queued'] - 3, n)
        self.assertEqual(sum('disabled' in ln for ln in log.lines), 1)
        self.assertTrue(log.has('writer failed'))

    # test_late_close_estimate_uses_the_rate_so_far: the base test above is event-driven
    # (a gate, not a timer), so it holds for any number of writers and needs no override here.


class ExitWaitWriters4(_Writers4, ExitWait):
    pass


class ThrottlingWriters4(_Writers4, Throttling):
    pass


class AuditPassesWriters4(_Writers4, AuditPasses):
    pass


class AuditCatchesWriters4(_Writers4, AuditCatches):
    pass


class OversizeWriters4(_Writers4, Oversize):
    pass


class GuardedAndStopWriters4(_Writers4, GuardedAndStop):
    pass


class SplitDepthsWriters4(_Writers4, SplitDepths):
    pass


class ErrorOutcomeWriters4(_Writers4, ErrorOutcome):
    pass


def synthetic_jobs(m, n, key=KEY, carrier=True):
    """n finished ('done') pieces of one cell, as _after queues them; with
    carrier, the first carries the cell's first queue (it writes roots.json)."""
    ident = m.identity(key)
    specs = [{'synthetic': i} for i in range(n)]
    jobs = []
    for i, spec in enumerate(specs):
        lines = [f'syn{i} q{j}' for j in range(2)]
        jobs.append({'key': key, 'kind': 'done', 'pid': pid_of(spec), 'spec': spec,
                     'children': [], 'cursor': None, 'split_depth': 4, 'identity': ident,
                     'first_queue': [specs[0]] if carrier and i == 0 else None,
                     'q_bytes': ('\n'.join(lines) + '\n').encode(),
                     'surv_json': json.dumps([{'Q': lines[0], 'lll_status': 'EMPTY'}]),
                     'Q_count': 2, 'nodes': 3})
    return jobs


def feed(m, jobs):
    """Queue jobs the way the dispatch thread does (_after's last step)."""
    for job in jobs:
        m._queue_job(job['key'], job)


class CappedTable(TableFake if _SKIP is None else object):
    """A table that accepts at most `wcu` writes per second (a token bucket
    holding one second of writes) and answers throttling beyond that, as a
    provisioned DynamoDB table does (the real one also banks up to 300 s of
    unused capacity, which this does not).  Every call takes `latency`."""

    def __init__(self, wcu, latency):
        super().__init__(latency=latency)
        self.wcu = wcu
        self.tokens = float(wcu)
        self.t = time.monotonic()
        self.cap_lock = threading.Lock()
        self.accepted = []          # monotonic time of every accepted write

    def put_item(self, *a, **kw):
        with self.cap_lock:
            now = time.monotonic()
            self.tokens = min(self.wcu, self.tokens + (now - self.t) * self.wcu)
            self.t = now
            ok = self.tokens >= 1
            if ok:
                self.tokens -= 1
                self.accepted.append(now)
        if not ok:
            self._wait()
            raise FakeClientError('ProvisionedThroughputExceededException', 400)
        return super().put_item(*a, **kw)


class TimedStore:
    """The real store, with the start and end of every call logged in order
    (from any thread), and an optional extra wait before some calls."""

    def __init__(self, store, slow=None):
        self.s, self.slow = store, dict(slow or {})
        self.events, self.lock = [], threading.Lock()
        self.counters, self.pushback = store.counters, store.pushback

    def _call(self, op, pid, name, fn, *a):
        with self.lock:
            self.events.append(('start', op, pid, name))
        try:
            time.sleep(self.slow.get(op, 0))
            return fn(*a)
        finally:
            with self.lock:
                self.events.append(('end', op, pid, name))

    def put_roots(self, cell, ident, roots):
        return self._call('roots', None, None, self.s.put_roots, cell, ident, roots)

    def get_roots(self, cell):
        return self._call('get_roots', None, None, self.s.get_roots, cell)

    def put_data(self, cell, pid, attempt, name, blob):
        return self._call('data', pid, name, self.s.put_data, cell, pid, attempt, name, blob)

    def commit_out(self, cell, rec):
        return self._call('commit', rec['pid'], None, self.s.commit_out, cell, rec)

    def index(self, *ev):
        return self.events.index(ev)


class RacyDict(dict):
    """A counter dict that pauses between reading a value and handing it
    back, so `d[k] += v` from two threads without a lock loses updates."""

    def __getitem__(self, k):
        v = dict.__getitem__(self, k)
        time.sleep(0.0002)
        return v


class ConcurrentWriters(Base):
    """The writer pool: throughput, order, roots once, back-off, drain, counters."""

    build_with = MirrorGate.build_with

    def store_on(self, table, **kw):
        kw.setdefault('backoff', 0)
        return DynamoPieceStore(client=table, host='h1', namespace=NS, **kw)

    def timed_run(self, writers, n, table, **store_kw):
        store = self.store_on(table, **store_kw)
        m = make_mirror(store, Log(), writers=writers)
        jobs = synthetic_jobs(m, n)
        t0 = time.perf_counter()
        feed(m, jobs)
        m.close(timeout=60)
        return time.perf_counter() - t0, m, store

    def assertSums(self, m):
        n = m.n
        self.assertEqual(n['queued'], n['committed'] + n['already_committed'] + n['dropped']
                         + n['skipped'], n)

    # ---- the setting -------------------------------------------------------
    def test_writers_setting(self):
        self.assertEqual(piece_mirror.WRITERS_ENV, 'PISOT_TEST_PIECE_MIRROR_WRITERS')
        self.assertEqual(piece_mirror.writers_setting({}), 4)
        for ok in ('1', '8', '16'):
            self.assertEqual(piece_mirror.writers_setting({piece_mirror.WRITERS_ENV: ok}),
                             int(ok))
            self.assertIsNone(piece_mirror.check_args(
                RUN, f's3://b/{PREFIX}', dict(ON, PISOT_TEST_PIECE_MIRROR_WRITERS=ok)))
        for bad in ('0', '17', '-1', '2.5', 'x', '4 4'):
            msg = piece_mirror.check_args(RUN, f's3://b/{PREFIX}',
                                          dict(ON, PISOT_TEST_PIECE_MIRROR_WRITERS=bad))
            self.assertIsNotNone(msg, bad)
            self.assertIn('use a whole number from 1 to 16', msg)
            self.assertIn(repr(bad), msg)
        for bad in (0, 17):
            with self.assertRaises(ValueError):
                make_mirror(make_store()[0], writers=bad)

    def test_writers_setting_passes_test_sh_set(self):
        import re
        src = open(os.path.join(HERE, 'ops', 'test.sh'), encoding='utf-8').read()
        name = re.search(r"^SET_OK='([^']+)'", src, re.M).group(1)
        self.assertTrue(re.search(name, piece_mirror.WRITERS_ENV))
        val = re.search(r'\[\[ "\$v" =~ (\^[^ ]+\$) \]\]', src).group(1)
        for v in ('1', '4', '16'):
            self.assertTrue(re.fullmatch(val, v), (val, v))

    def test_build_sizes_the_connection_pool_for_its_writers(self):
        for env, want in ((ON, 4), (dict(ON, PISOT_TEST_PIECE_MIRROR_WRITERS='8'), 8)):
            mods, made = fake_botocore(TableFake())
            with mock.patch.dict(sys.modules, mods):
                m, log, _ = self.build_with(env, client=None)
            self.assertEqual(m.writers, want)
            self.assertEqual(len(m._threads), want)
            self.assertTrue(all(t.daemon and t.is_alive() for t in m._threads))
            cfg = made[0][2]
            # Each writer has at most one call in flight; the pool is never
            # smaller than the number of threads that call at once.
            self.assertGreaterEqual(cfg['max_pool_connections'], want)
            self.assertEqual(m.store.max_pool_connections, cfg['max_pool_connections'])
            self.assertTrue(log.has(f'{want} writer thread(s)'))

    # ---- throughput ----------------------------------------------------------
    @hang_limit(120)
    def test_more_writers_more_throughput_on_a_slow_table(self):
        # Every call takes 30 ms (a far-away region); a piece needs 3 calls.
        sec = {}
        for w in (1, 2, 4):
            took, m, _ = self.timed_run(w, 24, TableFake(latency=0.03))
            self.assertEqual(m.n['committed'], 24, m.n)
            self.assertSums(m)
            sec[w] = took
        self.assertGreater(sec[1] / sec[2], 1.6, sec)       # ideal 2
        self.assertGreater(sec[1] / sec[4], 2.8, sec)       # ideal about 3.5 (roots go first)

    @hang_limit(120)
    def test_throttling_halves_the_writers_and_everything_still_commits(self):
        # 8 writers against a table that takes 40 writes/s: they would send
        # far more, so the table throttles; the writers halve, the store
        # backs off, and every piece still commits.
        table = CappedTable(wcu=40, latency=0.02)
        store = self.store_on(table, backoff=0.02, max_backoff=0.3, retries=12)
        log = Log()
        m = make_mirror(store, log, writers=8)
        feed(m, synthetic_jobs(m, 40))
        m.close(timeout=90)
        self.assertTrue(m.on, log.lines)
        self.assertEqual(m.n['committed'], 40)
        self.assertSums(m)
        self.assertGreater(store.counters['throttled'], 0)
        self.assertGreaterEqual(m._gate.cuts, 1)
        self.assertLess(m._gate.min_limit, 8)
        self.assertTrue(log.has('"writer_cuts": '))

    # ---- order ---------------------------------------------------------------
    @hang_limit(60)
    def test_commit_only_after_both_data_files_have_ended(self):
        timed = TimedStore(self.store_on(TableFake(latency=0.01)))
        m = make_mirror(timed, Log(), writers=4)
        jobs = synthetic_jobs(m, 24)
        feed(m, jobs)
        m.close(timeout=60)
        self.assertEqual(m.n['committed'], 24)
        roots_end = timed.index('end', 'roots', None, None)
        overlap = 0
        for job in jobs:
            pid = job['pid']
            c = timed.index('start', 'commit', pid, None)
            self.assertGreater(c, timed.index('end', 'data', pid, 'q.txt.gz'), pid)
            self.assertGreater(c, timed.index('end', 'data', pid, 'surv.jsonl.gz'), pid)
            self.assertGreater(timed.index('start', 'data', pid, 'q.txt.gz'), roots_end, pid)
        # and pieces really did run at the same time
        running, top = set(), 0
        for kind, op, pid, name in timed.events:
            if op in ('data', 'commit'):
                (running.add if kind == 'start' else running.discard)((op, pid, name))
                top = max(top, len({p for _, p, _ in running}))
        self.assertGreater(top, 1)

    @hang_limit(60)
    def test_simulated_cell_with_4_writers_passes_the_audit(self):
        timed = TimedStore(self.store_on(TableFake(latency=0.005)))
        m = make_mirror(timed, Log(), writers=4)
        ckpt = self.tmp()
        st, row = simulate(ckpt, clean_script, m)
        local_q, src = audit_cell.read_local_q(KEY, ckpt_dir=ckpt)
        rep = audit_cell.audit(timed.s, KEY, row, local_q, local_source=src)
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))
        self.assertEqual(m.n['committed'], 12)
        roots_end = timed.index('end', 'roots', None, None)
        commits = [i for i, e in enumerate(timed.events) if e[:2] == ('start', 'commit')]
        self.assertGreater(min(commits), roots_end)

    # ---- roots.json once -----------------------------------------------------
    @hang_limit(60)
    def test_roots_created_once_and_first_under_concurrency(self):
        table = TableFake(latency=0.005)
        timed = TimedStore(self.store_on(table), slow={'roots': 0.3})
        m = make_mirror(timed, Log(), writers=4)
        feed(m, synthetic_jobs(m, 12))
        m.close(timeout=60)
        ops = [e[1] for e in timed.events if e[0] == 'start']
        self.assertEqual(ops.count('roots'), 1)
        self.assertEqual(ops.count('get_roots'), 0)        # nobody looked before it existed
        self.assertEqual((m.n['roots_created'], m.n['roots_existed']), (1, 0))
        self.assertEqual((m.n['committed'], m.n['skipped'], m.n['cells_skipped']), (12, 0, 0))
        roots_end = timed.index('end', 'roots', None, None)
        first_data = min(i for i, e in enumerate(timed.events) if e[:2] == ('start', 'data'))
        self.assertGreater(first_data, roots_end)
        # commit_out reads the cell's roots.json once for its identity check,
        # not once per writer.
        self.assertEqual(table.gets.count((PK, 'roots.json')), 1)

    @hang_limit(60)
    def test_roots_first_even_when_the_first_job_is_late(self):
        # The writer holding the cell's first job is held up (descheduled)
        # before it starts; the cell's later jobs, on other writers, must
        # wait for its roots.json instead of finding none and skipping the cell.
        table = TableFake(latency=0.005)
        timed = TimedStore(self.store_on(table))
        m = make_mirror(timed, Log(), writers=4)
        real = m._write

        def late_first(job):
            if job['first_queue'] is not None:
                time.sleep(0.3)
            return real(job)
        m._write = late_first
        feed(m, synthetic_jobs(m, 12))
        m.close(timeout=60)
        ops = [e[1] for e in timed.events if e[0] == 'start']
        self.assertEqual((ops.count('roots'), ops.count('get_roots')), (1, 0))
        self.assertEqual((m.n['committed'], m.n['skipped'], m.n['cells_skipped']), (12, 0, 0))

    @hang_limit(60)
    def test_roots_checked_once_on_a_second_node(self):
        # The cell's roots.json exists (another node made it); no job here
        # carries the first queue, so every job would look it up.
        table = TableFake(latency=0.005)
        store = self.store_on(table)
        m = make_mirror(TimedStore(store, slow={'get_roots': 0.3}), Log(), writers=4)
        jobs = synthetic_jobs(m, 12, carrier=False)
        store.put_roots(CELL, jobs[0]['identity'], [jobs[0]['spec']])
        feed(m, jobs)
        m.close(timeout=60)
        ops = [e[1] for e in m.store.events if e[0] == 'start']
        self.assertEqual(ops.count('get_roots'), 1)
        self.assertEqual((m.n['roots_created'], m.n['roots_existed']), (0, 1))
        self.assertEqual(m.n['committed'], 12)

    @hang_limit(60)
    def test_a_cell_skipped_while_jobs_wait_commits_nothing(self):
        store = self.store_on(TableFake(latency=0.005))
        timed = TimedStore(store, slow={'roots': 0.2})
        timed.put_roots = lambda cell, ident, roots: (time.sleep(0.2), 'exists_different')[1]
        log = Log()
        m = make_mirror(timed, log, writers=4)
        feed(m, synthetic_jobs(m, 12))
        m.close(timeout=60)
        n = m.n
        self.assertEqual((n['queued'], n['skipped'], n['committed'], n['cells_skipped']),
                         (12, 12, 0, 1))
        self.assertFalse([e for e in timed.events if e[1] in ('data', 'commit')])

    @hang_limit(60)
    def test_jobs_mid_write_when_their_cell_is_skipped_never_commit(self):
        # Jobs 0-2 are writing their data (slowly) when job 3 finds a Q count
        # that does not match and stops mirroring the cell: none of the cell's
        # pieces commits after that, and every job is counted once.
        store = self.store_on(TableFake(latency=0.005))
        timed = TimedStore(store, slow={'data': 0.2})
        log = Log()
        m = make_mirror(timed, log, writers=4)
        jobs = synthetic_jobs(m, 8)
        jobs[3]['Q_count'] = 5
        feed(m, jobs)
        m.close(timeout=60)
        self.assertIn(KEY, m.cell_off)
        self.assertTrue(log.has('Q lines in its part file, 5 reported'))
        self.assertFalse([e for e in timed.events if e[1] == 'commit'])
        n = m.n
        self.assertEqual((n['committed'], n['skipped'], n['queued']), (0, 8, 8))

    # ---- back-off ------------------------------------------------------------
    def test_back_off_halves_once_per_burst_floors_at_1_and_grows_back(self):
        push, now = [0], [100.0]
        g = piece_mirror.Concurrency(8, lambda: push[0], gap=1.0, clock=lambda: now[0])
        tickets = [g.acquire() for _ in range(8)]
        push[0] += 5                       # one burst, seen by all 8 running jobs
        for t in tickets:
            g.release(t)
        self.assertEqual((g.limit, g.cuts), (4, 1))

        def one_job(throttled):
            if throttled:
                now[0] += 1.5
                push[0] += 1
            g.release(g.acquire())
        one_job(True)
        self.assertEqual(g.limit, 2)
        one_job(True)
        self.assertEqual(g.limit, 1)
        one_job(True)
        self.assertEqual((g.limit, g.cuts, g.min_limit), (1, 3, 1))   # never below 1
        # No growing back within GROW_WAIT gaps of the last cut, however
        # many jobs end cleanly (fast jobs would otherwise climb straight
        # back into the throttling).
        for _ in range(20):
            one_job(False)
        self.assertEqual(g.limit, 1)
        now[0] += piece_mirror.GROW_WAIT * 1.0
        # Then: one more slot after `limit` clean jobs in a row.
        grown = []
        for _ in range(40):
            one_job(False)
            grown.append(g.limit)
        self.assertEqual(grown[0], 2)
        self.assertEqual(grown.index(8), 1 + 2 + 3 + 4 + 5 + 6 + 7 - 1)
        self.assertEqual(max(grown), 8)                                 # never above top
        self.assertEqual(g.grows, 7)

    def test_jobs_started_before_a_cut_never_count_toward_growing_back(self):
        # Slow jobs that started at the old, too high, level and end long
        # after the cut say nothing about the new level.
        push, now = [0], [100.0]
        g = piece_mirror.Concurrency(8, lambda: push[0], gap=1.0, clock=lambda: now[0])
        tickets = [g.acquire() for _ in range(8)]
        push[0] += 1
        g.release(tickets[0])                       # the cut: 8 -> 4
        now[0] += piece_mirror.GROW_WAIT * 1.0 + 1  # long after it
        for t in tickets[1:]:
            g.release(t)
        self.assertEqual((g.limit, g.grows), (4, 0))
        for _ in range(4):                          # jobs started after the cut do count
            g.release(g.acquire())
        self.assertEqual((g.limit, g.grows), (5, 1))

    @hang_limit(10)
    def test_back_off_makes_writers_wait_without_spinning(self):
        g = piece_mirror.Concurrency(2, lambda: 0)
        first = g.acquire()
        g.acquire()
        got = threading.Event()
        t = threading.Thread(target=lambda: (g.acquire(), got.set()), daemon=True)
        t.start()
        self.assertFalse(got.wait(0.3))                 # waits while 2 are running
        g.release(first)
        self.assertTrue(got.wait(2))
        self.assertEqual(g.active, 2)

    def test_store_pushback_counts_throttles_and_botocore_retries(self):
        table = TableFake()
        store = self.store_on(table)
        table.put_script = ['throttle']
        store.put_if_absent('pieces/c/out/a.json', b'{}')
        self.assertEqual(store.pushback(), 1)
        real = table.put_item
        table.put_item = lambda **kw: (real(**kw), {'ResponseMetadata': {'RetryAttempts': 2}})[1]
        store.put_if_absent('pieces/c/out/b.json', b'{}')
        self.assertEqual((store.counters['sdk_retried'], store.pushback()), (2, 3))

    # ---- shutdown --------------------------------------------------------------
    @hang_limit(30)
    def test_drain_with_several_writers_keeps_its_limit(self):
        store = self.store_on(TableFake(latency=0.05))
        log = Log()
        m = make_mirror(store, log, writers=4)
        feed(m, synthetic_jobs(m, 80))          # about 3 s of writes
        t0 = time.perf_counter()
        m.close(timeout=0.5)
        self.assertLess(time.perf_counter() - t0, 1.2)
        self.assertTrue(log.has('writer still busy after 0.5s (end of run)'), log.lines)
        self.assertSums(m)
        self.assertGreater(m.n['dropped'], 0)
        frozen = dict(m.n)
        for t in m._threads:
            t.join(10)
        self.assertFalse(any(t.is_alive() for t in m._threads))
        self.assertEqual(m.n, frozen)
        self.assertEqual(sum('hook_sec=' in ln for ln in log.lines), 1)

    @hang_limit(30)
    def test_a_full_drain_stops_every_writer(self):
        store = self.store_on(TableFake(latency=0.01))
        log = Log()
        m = make_mirror(store, log, writers=6)
        feed(m, synthetic_jobs(m, 30))
        m.close(timeout=30)
        self.assertFalse(any(t.is_alive() for t in m._threads))
        self.assertEqual(m.n['committed'], 30)
        self.assertFalse(log.has('writer still busy'))

    @hang_limit(30)
    def test_a_stop_signal_with_several_busy_writers(self):
        stop, on_signal = worker_stop_handler()
        store = self.store_on(TableFake(latency=0.05))
        log = Log()
        m = make_mirror(store, log, writers=4, drain=600, stop_state=stop)
        ExitWait.short_stop_drain(self, 0.3)
        feed(m, synthetic_jobs(m, 80))
        on_signal(15, None)
        t0 = time.perf_counter()
        m.close_at_exit()
        self.assertLess(time.perf_counter() - t0, 1.5)
        self.assertTrue(log.has('writer still busy after 0.3s (the worker is stopping on a '
                                'signal)'), log.lines)
        self.assertSums(m)

    # ---- counters and failures ---------------------------------------------------
    @hang_limit(60)
    def test_counters_exact_with_8_writers(self):
        store = self.store_on(TableFake(latency=0.002))
        m = make_mirror(store, Log(), writers=8)
        m.n = RacyDict(m.n)                     # widen every read-then-write window
        feed(m, synthetic_jobs(m, 48))
        m.close(timeout=60)
        n = m.n
        self.assertEqual((n['queued'], n['committed'], n['jobs_done']), (48, 48, 48), n)
        self.assertSums(m)
        c = store.counters
        self.assertEqual(c['put_written'], 1 + 3 * 48, c)

    @hang_limit(60)
    def test_one_failed_commit_loses_and_doubles_nothing_else(self):
        table = TableFake(latency=0.01)
        store = self.store_on(table)
        real = store.commit_out
        jobs = None

        def commit(cell, rec):
            if rec['pid'] == jobs[5]['pid']:
                raise RuntimeError('DynamoDB said no')
            return real(cell, rec)
        store.commit_out = commit
        log = Log()
        m = make_mirror(store, log, writers=4)
        jobs = synthetic_jobs(m, 24)
        feed(m, jobs)
        m.close(timeout=60)
        self.assertFalse(m.on)
        outs = store.list_out(CELL)
        self.assertNotIn(jobs[5]['pid'], outs)
        self.assertEqual(len(outs), m.n['committed'])
        self.assertGreaterEqual(m.n['committed'], 5)        # the five before it, at least
        out_puts = [k for k in table.puts if k[1].startswith('out/')]
        self.assertEqual(len(out_puts), len(set(out_puts)))
        for pid, rec in outs.items():              # each commit's data exist and match
            piece_store.validate_out(rec)
            for ref in rec['data']:
                store.get_data(CELL, ref)
        self.assertSums(m)
        self.assertEqual(sum('disabled' in ln for ln in log.lines), 1)

    # ---- review fixes: the roots wait and the gate ---------------------------
    @hang_limit(30)
    def test_a_later_first_queue_carrier_never_strands_earlier_jobs(self):
        # Review repro: 2 writers, 6 jobs, job 4 carries the cell's first
        # queue too.  Each job must wait on the carrier pending when it was
        # queued, not on whichever carrier was queued last (job 4, which no
        # writer reaches while both wait on it).
        store = self.store_on(TableFake(latency=0.002))
        log = Log()
        m = make_mirror(store, log, writers=2)
        jobs = synthetic_jobs(m, 6)
        jobs[4]['first_queue'] = list(jobs[0]['first_queue'])
        feed(m, jobs)
        m.close(timeout=5)
        self.assertFalse(log.has('writer still busy'), log.lines)
        self.assertEqual((m.n['committed'], m.n['dropped'], m.n['roots_wait_timeout']),
                         (6, 0, 0), m.n)
        self.assertEqual((m.n['roots_created'], m.n['roots_existed']), (1, 0))
        self.assertSums(m)

    @hang_limit(30)
    def test_a_lost_roots_event_strands_no_writer(self):
        # An event nobody will ever set (a lost carrier): every job stops
        # waiting after roots_wait, is counted, one line says so, and then
        # finds the cell's roots.json (made by another node) and commits.
        store = self.store_on(TableFake(latency=0.002))
        log = Log()
        m = make_mirror(store, log, writers=2)
        m.roots_wait = 0.3
        jobs = synthetic_jobs(m, 4, carrier=False)
        store.put_roots(CELL, jobs[0]['identity'], [jobs[0]['spec']])
        m._roots_pending[KEY] = threading.Event()          # never set
        t0 = time.perf_counter()
        feed(m, jobs)
        m.close(timeout=10)
        self.assertLess(time.perf_counter() - t0, 5)
        self.assertEqual((m.n['committed'], m.n['roots_wait_timeout']), (4, 4), m.n)
        self.assertEqual(sum('goes on without it' in ln for ln in log.lines), 1, log.lines)
        self.assertTrue(log.has('"roots_wait_timeout": 4'))
        self.assertSums(m)

    def test_roots_wait_is_tied_to_the_drain(self):
        store = self.store_on(TableFake())
        self.assertEqual(make_mirror(store, drain=1).roots_wait, piece_mirror.ROOTS_WAIT_MIN)
        self.assertEqual(make_mirror(store).roots_wait, piece_mirror.DRAIN_SEC)
        self.assertEqual(make_mirror(store, drain=600).roots_wait, 600)
        self.assertEqual(make_mirror(store, drain=10 ** 6).roots_wait, piece_mirror.DRAIN_MAX)

    @hang_limit(30)
    def test_a_roots_wait_that_runs_out_skips_the_cell_saying_why(self):
        # The carrier (the job with the cell's first queue) starts late; the
        # cell's next job stops waiting after roots_wait, finds no roots.json
        # and skips the cell, saying the first-queue job had not finished
        # (not "resumed from a checkpoint").  Fail closed: the audit FAILs.
        store = self.store_on(TableFake(latency=0.002))
        log = Log()
        m = make_mirror(store, log, writers=2)
        m.roots_wait = 0.3
        real = m._write

        def late_carrier(job):
            if job['first_queue'] is not None:
                time.sleep(1.0)
            return real(job)
        m._write = late_carrier
        feed(m, synthetic_jobs(m, 2))
        m.close(timeout=10)
        why = m.cell_off.get(KEY, '')
        self.assertIn('the job carrying its first queue had not settled roots.json after '
                      '0.3s (roots_wait)', why)
        self.assertNotIn('resumed from a checkpoint', why)
        self.assertTrue(log.has('not mirrored: the job carrying its first queue'), log.lines)
        n = m.n
        self.assertEqual((n['committed'], n['skipped'], n['roots_wait_timeout']), (0, 2, 1), n)
        self.assertSums(m)
        rep = audit_cell.audit(store, KEY, None, None)
        self.assertEqual(rep.status, audit_cell.FAIL, rep.text(CELL))

    @hang_limit(30)
    def test_writers_waiting_at_the_gate_start_nothing_once_switched_off(self):
        # 4 writers, the gate held at 1: the first commit fails and switches
        # the mirror off while the other writers wait for the slot; none of
        # them may start a write after that.
        store = self.store_on(TableFake(latency=0.002))
        timed = TimedStore(store, slow={'data': 0.05, 'commit': 0.05})
        real = timed.commit_out
        failed = []

        def commit(cell, rec):
            if not failed:
                failed.append(rec['pid'])
                with timed.lock:
                    timed.events.append(('fail', 'commit', rec['pid'], None))
                time.sleep(0.2)          # the other writers are at the gate by now
                raise RuntimeError('DynamoDB said no')
            return real(cell, rec)
        timed.commit_out = commit
        log = Log()
        m = make_mirror(timed, log, writers=4)
        m._gate.limit = m._gate.min_limit = 1
        jobs = synthetic_jobs(m, 8)
        t0 = time.perf_counter()
        feed(m, jobs)
        m.close(timeout=20)
        # A writer that drops its job gives the slot back: the rest drain at
        # once instead of waiting out close()'s deadline.
        self.assertLess(time.perf_counter() - t0, 5)
        self.assertFalse(log.has('writer still busy'), log.lines)
        self.assertFalse(m.on)
        at = timed.events.index(('fail', 'commit', failed[0], None))
        late = [e for e in timed.events[at:] if e[0] == 'start' and e[1] in ('data', 'commit')]
        self.assertEqual(late, [])
        self.assertEqual(m.n['committed'], 0)
        self.assertEqual(m.n['dropped'], 8)
        self.assertSums(m)
        self.assertEqual(sum('disabled' in ln for ln in log.lines), 1)


# ---------------------------------------------------------------------------
# Version 2 records: a finished piece's data files inside its out record
# ---------------------------------------------------------------------------
class _Inline:
    """Mixin: every test of the class it is mixed into, again with the mirror
    writing version 2 records (inline=True, the default of build()).  A test
    whose check is bound to the version 1 layout (data items, three writes
    per piece) is replaced in the subclass by the version 2 rule; the
    original still runs, unchanged, with inline=False."""

    def setUp(self):
        super().setUp()
        old = _UNDER_TEST['inline']
        _UNDER_TEST['inline'] = True
        self.addCleanup(_UNDER_TEST.__setitem__, 'inline', old)


def ref_of(rec, name):
    return next(d for d in rec['data'] if d['name'] == name)


def set_inline(ref, raw):
    ref['b64'] = base64.b64encode(raw).decode('ascii')


def flip_last(raw):
    return raw[:-1] + bytes([raw[-1] ^ 1])


class MirrorLeavesLocalAloneInline(_Inline, MirrorLeavesLocalAlone):
    def test_failure_disables_once_and_changes_nothing(self):
        # Version 2 never calls put_data: the one call of a piece is commit_out.
        a, b = self.tmp(), self.tmp()
        simulate(a, clean_script, None)
        store, table, _ = make_store()
        calls, data_calls = [], []

        def boom(*args):
            calls.append(args)
            raise RuntimeError('DynamoDB is down')
        store.commit_out = boom
        store.put_data = lambda *args: data_calls.append(args)
        log = Log()
        m = make_mirror(store, log)
        simulate(b, clean_script, m)
        self.assertEqual(tree(a), tree(b))
        self.assertFalse(m.on)
        self.assertEqual(len(calls), 1)            # never called again
        self.assertEqual(data_calls, [])
        self.assertEqual(sum('disabled' in ln for ln in log.lines), 1)


class WriterThreadInline(_Inline, WriterThread):
    # build() already writes version 2 there, and it takes a minute: not repeated.
    test_real_exit_after_a_cut_off_wait_exits_0 = None

    @hang_limit(60)
    def test_hooks_do_not_wait_for_s3(self):
        store, table, slow, m, log, hooks, row, local_q = self.slow_run()
        writes = len(slow.calls)
        self.assertEqual(writes, 1 + 11 + 1)               # roots; 10 done + 1 partial; 1 split
        self.assertEqual([c for c in slow.calls if c[0] == 'data'], [])
        self.assertGreaterEqual(m.n['mirror_sec'], writes * self.DELAY * 0.9)
        self.assertGreater(m.n['hook_sec'], 0)             # (no clock ceiling: see the blocked-writes test)
        self.assertEqual(m.n['committed'], 12)
        self.assertEqual((m.n['queued'], m.n['dropped'], m.n['skipped']), (12, 0, 0))
        self.assertGreater(m.n['max_queue_depth'], 1)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))

    @hang_limit(60)
    def test_order_roots_then_data_then_commit_in_finish_order(self):
        # Version 2: roots.json, then exactly one commit per piece, in finish order.
        store, _, _ = make_store()
        slow = SlowStore(store, 0.02)
        m = make_mirror(slow)
        finished = []
        real = m._enqueue
        m._enqueue = lambda job: (finished.append(job['pid']), real(job))
        simulate(self.tmp(), clean_script, m)
        self.assertEqual(slow.calls[0], ('roots', CELL))
        self.assertEqual([c[0] for c in slow.calls[1:]], ['commit'] * len(finished))
        self.assertEqual([c[2] for c in slow.calls[1:]], finished)


class AuditPassesInline(_Inline, AuditPasses):
    pass


class AuditCatchesInline(_Inline, AuditCatches):
    def test_corrupted_data_file(self):
        store, table, _, row, local_q = self.run_cell()
        self.assertEqual([k for k in table.items if k[1].startswith('data/')], [])
        pid, rec = next((p, r) for p, r in sorted(self.outs(table).items())
                        if r['kind'] == 'done')
        ref = ref_of(rec, 'q.txt.gz')
        set_inline(ref, flip_last(base64.b64decode(ref['b64'])))
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: record is malformed', 'q.txt.gz', 'sha256')

    def test_duplicate_q_line(self):
        store, table, _, row, local_q = self.run_cell()
        outs = self.outs(table)
        done = [(p, r) for p, r in sorted(outs.items()) if r['kind'] == 'done']
        (p1, r1), (p2, r2) = done[0], done[1]
        self.assertEqual((r1['v'], r2['v']), (2, 2))
        get = lambda rec: gzip.decompress(store.get_data(CELL, ref_of(rec, 'q.txt.gz'))).decode()
        text = get(r1) + get(r2).splitlines()[0] + '\n'   # a line of another piece
        surv = store.get_data(CELL, ref_of(r1, 'surv.jsonl.gz'))
        r1['data'] = [piece_store.inline_entry('q.txt.gz', gzip.compress(text.encode())),
                      piece_store.inline_entry('surv.jsonl.gz', surv)]
        r1['Q_count'] += 1
        self.put_json(table, self.okey(p1), r1)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'appear in more than one piece', 'local Q_count')


class AuditCatchesCountsInline(_Inline, AuditCatchesCounts):
    """Version 2: an entry whose size or line count does not match its
    inline bytes makes the record malformed (FAIL), as a wrong count fails
    a version 1 record."""

    def test_entry_lines_wrong(self):
        store, table, _, row, local_q = self.run_cell()
        pid, rec = self.first_done(table)
        self.ref_of(rec, 'q.txt.gz')['lines'] += 1
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: record is malformed: data q.txt.gz: inline '
                              f'bytes hold 2 lines, its entry says 3')

    def test_entry_bytes_wrong(self):
        store, table, _, row, local_q = self.run_cell()
        pid, rec = self.first_done(table)
        ref = self.ref_of(rec, 'surv.jsonl.gz')
        ref['bytes'] += 1
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: record is malformed: data surv.jsonl.gz: inline '
                              f'bytes are {ref["bytes"] - 1} bytes, its entry says {ref["bytes"]}')

    def test_records_sum_disagrees_with_files_when_a_file_is_missing(self):
        # Version 2: a data file missing from its record is a malformed record.
        store, table, _, row, local_q = self.run_cell()
        pid, rec = self.first_done(table)
        del self.ref_of(rec, 'q.txt.gz')['b64']
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: record is malformed: data q.txt.gz: no inline '
                              'bytes')


class ExitWaitInline(_Inline, ExitWait):
    pass


class ThrottlingInline(_Inline, Throttling):
    @hang_limit(60)
    def test_hook_sec_stays_tiny_with_a_slow_table(self):
        delay = 0.03
        store, table, _ = make_store(SlowDynamo(delay))
        log = Log()
        m = make_mirror(store, log)
        hooks = []
        ckpt = self.tmp()
        st, row = simulate(ckpt, clean_script, m, after_hook=hooks.append)
        self.assertEqual(len(table.puts), 1 + 11 + 1)      # one write per piece
        self.assertGreaterEqual(m.n['mirror_sec'], len(table.puts) * delay * 0.9)
        # (the wall-clock ceilings on max(hooks) and hook_sec failed on loaded runners; the hooks never
        # waiting on the table is proved without a clock by test_hooks_return_while_the_table_is_blocked)
        self.assertGreater(m.n['max_queue_depth'], 1)
        local_q, _ = audit_cell.read_local_q(KEY, ckpt_dir=ckpt)
        self.assertEqual(audit_cell.audit(store, KEY, row, local_q).status, audit_cell.PASS)


class SplitDepthsInline(_Inline, SplitDepths):
    pass


class ErrorOutcomeInline(_Inline, ErrorOutcome):
    pass


class GuardedAndStopInline(_Inline, GuardedAndStop):
    pass


class AuditPassesInlineWriters4(_Writers4, AuditPassesInline):
    pass


class AuditCatchesInlineWriters4(_Writers4, AuditCatchesInline):
    pass


class ThrottlingInlineWriters4(_Writers4, ThrottlingInline):
    pass


class ConcurrentWritersInline(_Inline, ConcurrentWriters):
    @hang_limit(120)
    def test_throttling_halves_the_writers_and_everything_still_commits(self):
        # One write per piece now: 120 pieces send as many writes (121) as
        # 40 did the version 1 way, against the same 40 writes/s table.
        table = CappedTable(wcu=40, latency=0.02)
        store = self.store_on(table, backoff=0.02, max_backoff=0.3, retries=12)
        log = Log()
        m = make_mirror(store, log, writers=8)
        feed(m, synthetic_jobs(m, 120))
        m.close(timeout=90)
        self.assertTrue(m.on, log.lines)
        self.assertEqual(m.n['committed'], 120)
        self.assertSums(m)
        self.assertGreater(store.counters['throttled'], 0)
        self.assertGreaterEqual(m._gate.cuts, 1)
        self.assertLess(m._gate.min_limit, 8)
        self.assertTrue(log.has('"writer_cuts": '))

    @hang_limit(60)
    def test_commit_only_after_both_data_files_have_ended(self):
        # Version 2 has no data calls: one commit per piece, after roots.json,
        # several pieces at the same time.
        timed = TimedStore(self.store_on(TableFake(latency=0.01)))
        m = make_mirror(timed, Log(), writers=4)
        jobs = synthetic_jobs(m, 24)
        feed(m, jobs)
        m.close(timeout=60)
        self.assertEqual(m.n['committed'], 24)
        self.assertEqual([e for e in timed.events if e[1] == 'data'], [])
        roots_end = timed.index('end', 'roots', None, None)
        for job in jobs:
            starts = [i for i, e in enumerate(timed.events)
                      if e == ('start', 'commit', job['pid'], None)]
            self.assertEqual(len(starts), 1, job['pid'])
            self.assertGreater(starts[0], roots_end)
        running, top = set(), 0
        for kind, op, pid, name in timed.events:
            if op == 'commit':
                (running.add if kind == 'start' else running.discard)(pid)
                top = max(top, len(running))
        self.assertGreater(top, 1)

    @hang_limit(60)
    def test_roots_created_once_and_first_under_concurrency(self):
        table = TableFake(latency=0.005)
        timed = TimedStore(self.store_on(table), slow={'roots': 0.3})
        m = make_mirror(timed, Log(), writers=4)
        feed(m, synthetic_jobs(m, 12))
        m.close(timeout=60)
        ops = [e[1] for e in timed.events if e[0] == 'start']
        self.assertEqual(ops.count('roots'), 1)
        self.assertEqual(ops.count('get_roots'), 0)
        self.assertEqual(ops.count('data'), 0)
        self.assertEqual((m.n['roots_created'], m.n['roots_existed']), (1, 0))
        self.assertEqual((m.n['committed'], m.n['skipped'], m.n['cells_skipped']), (12, 0, 0))
        roots_end = timed.index('end', 'roots', None, None)
        first_commit = min(i for i, e in enumerate(timed.events) if e[:2] == ('start', 'commit'))
        self.assertGreater(first_commit, roots_end)
        self.assertEqual(table.gets.count((PK, 'roots.json')), 1)

    @hang_limit(60)
    def test_jobs_mid_write_when_their_cell_is_skipped_never_commit(self):
        # Version 2 has no data writes to be caught in; the window is between
        # a job's start and its one commit.  A job is held there (in
        # inline_entry) while its cell stops being mirrored: it never commits.
        store = self.store_on(TableFake(latency=0.005))
        timed = TimedStore(store)
        log = Log()
        m = make_mirror(timed, log, writers=1)     # job 0 has committed before job 1 starts
        jobs = synthetic_jobs(m, 2)
        entered, release = threading.Event(), threading.Event()
        real = piece_store.inline_entry

        def entry(name, blob):
            if b'syn1 ' in gzip.decompress(blob):  # the second job
                entered.set()
                release.wait(10)
            return real(name, blob)
        with mock.patch.object(piece_store, 'inline_entry', entry):
            feed(m, jobs)
            self.assertTrue(entered.wait(10))
            m._skip_cell(KEY, 'stopped for the test')
            release.set()
            m.close(timeout=60)
        commits = [e[2] for e in timed.events if e[:2] == ('start', 'commit')]
        self.assertEqual(commits, [jobs[0]['pid']])
        n = m.n
        self.assertEqual((n['committed'], n['skipped'], n['queued']), (1, 1, 2))
        self.assertSums(m)

    @hang_limit(60)
    def test_counters_exact_with_8_writers(self):
        store = self.store_on(TableFake(latency=0.002))
        m = make_mirror(store, Log(), writers=8)
        m.n = RacyDict(m.n)
        feed(m, synthetic_jobs(m, 48))
        m.close(timeout=60)
        n = m.n
        self.assertEqual((n['queued'], n['committed'], n['jobs_done']), (48, 48, 48), n)
        self.assertSums(m)
        self.assertEqual(store.counters['put_written'], 1 + 48, store.counters)


class InlineRecords(Base):
    """Version 2 end to end: one write per finished piece, version 1 records
    still valid and never rewritten, mixed cells, tampered inline bytes
    always FAIL, the size fallback, and one verdict whatever the version."""

    def run_v(self, inline, script=clean_script, store=None):
        if store is None:
            store, table, _ = make_store()
        else:
            table = store.ddb
        self.log = Log()
        m = make_mirror(store, self.log, inline=inline)
        ckpt = self.tmp()
        st, row = simulate(ckpt, script, m)
        local_q, self.source = audit_cell.read_local_q(KEY, ckpt_dir=ckpt)
        return store, table, m, row, local_q

    def first_done(self, table):
        return next((p, r) for p, r in sorted(self.outs(table).items()) if r['kind'] == 'done')

    def test_finished_pieces_are_one_version_2_write_each(self):
        store, table, m, row, local_q = self.run_v(True)
        outs = self.outs(table)
        self.assertEqual(len(outs), 12)
        for pid, rec in outs.items():
            self.assertEqual(rec['v'], 1 if rec['kind'] == 'split' else 2, rec['kind'])
            for d in rec['data']:
                self.assertNotIn('key', d)
                self.assertEqual(store.get_data(CELL, d), base64.b64decode(d['b64']))
        self.assertEqual([sk for _, sk in table.items if sk.startswith('data/')], [])
        self.assertEqual(len(table.puts), 1 + 12)          # roots + one write per piece
        self.assertEqual((m.n['committed'], m.n['inline_too_big'], m.n['data_skipped']),
                         (12, 0, 0))
        self.assertTrue(self.log.has('"inline_too_big": 0'))
        rep = audit_cell.audit(store, KEY, row, local_q, local_source=self.source)
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))

    @hang_limit(60)
    def test_one_write_per_finished_piece_with_4_writers(self):
        table = TableFake(latency=0.002)
        store = DynamoPieceStore(client=table, host='h1', backoff=0, namespace=NS)
        m = make_mirror(store, Log(), writers=4, inline=True)
        feed(m, synthetic_jobs(m, 40))
        m.close(timeout=60)
        self.assertEqual(m.n['committed'], 40)
        sks = [sk for _, sk in table.puts]
        self.assertEqual(sks.count('roots.json'), 1)
        self.assertEqual(len([s for s in sks if s.startswith('out/')]), 40)
        self.assertEqual(len(sks), 41)                     # no data item, no second try
        self.assertEqual(store.counters['put_written'], 41)
        for pid, rec in store.list_out(CELL).items():
            piece_store.validate_out(rec)
            self.assertEqual(rec['v'], 2)
            for ref in rec['data']:
                store.get_data(CELL, ref)

    def test_version_1_records_stay_valid_and_are_never_rewritten(self):
        store, table, m, row, local_q = self.run_v(False)
        before = dict(table.items)
        self.assertEqual({r['v'] for r in self.outs(table).values()}, {1})
        self.assertTrue([sk for _, sk in table.items if sk.startswith('data/')])
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))
        # A version 2 mirror on the same cell (a second launch of the run):
        # every piece is already committed, nothing is rewritten.
        _, _, again, row2, local_q2 = self.run_v(True, store=store)
        self.assertEqual((again.n['committed'], again.n['already_committed']), (0, 12))
        for k, v in before.items():
            self.assertEqual(table.items[k], v, k)
        self.assertEqual({r['v'] for r in self.outs(table).values()}, {1})
        self.assertEqual(audit_cell.audit(store, KEY, row2, local_q2).status, audit_cell.PASS)

    def test_a_cell_mixing_both_versions_passes(self):
        store, table, _ = make_store()
        m = make_mirror(store, Log(), inline=True)
        real, n = m._write, [0]

        def alternate(job):
            m.inline = n[0] % 2 == 0
            n[0] += 1
            return real(job)
        m._write = alternate
        ckpt = self.tmp()
        st, row = simulate(ckpt, clean_script, m)
        local_q, src = audit_cell.read_local_q(KEY, ckpt_dir=ckpt)
        vs = {r['v'] for r in self.outs(table).values() if r['kind'] != 'split'}
        self.assertEqual(vs, {1, 2})
        rep = audit_cell.audit(store, KEY, row, local_q, local_source=src)
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))
        cov, _, _ = store.assemble(CELL)
        self.assertTrue(cov.complete, cov.problems())

    def test_same_verdict_for_version_1_and_2_of_the_same_content(self):
        def ref(rec, name):
            return ref_of(rec, name)

        def flip_content(store, table, rec):
            r = ref(rec, 'q.txt.gz')
            if rec['v'] == 1:
                k = store._key(r['key'])
                table.items[k] = flip_last(table.items[k])
            else:
                set_inline(r, flip_last(base64.b64decode(r['b64'])))
        cases = {
            'untouched': lambda s, t, rec: None,
            'entry lines': lambda s, t, rec: ref(rec, 'q.txt.gz').__setitem__(
                'lines', ref(rec, 'q.txt.gz')['lines'] + 1),
            'entry bytes': lambda s, t, rec: ref(rec, 'surv.jsonl.gz').__setitem__(
                'bytes', ref(rec, 'surv.jsonl.gz')['bytes'] + 1),
            'entry sha256': lambda s, t, rec: ref(rec, 'q.txt.gz').__setitem__('sha256', '0' * 64),
            'content': flip_content,
            'Q_count': lambda s, t, rec: rec.__setitem__('Q_count', rec['Q_count'] + 1),
            'survivors': lambda s, t, rec: rec.__setitem__('survivors', rec['survivors'] + 1),
        }
        for name, tamper in cases.items():
            reps = {}
            for inline in (False, True):
                store, table, m, row, local_q = self.run_v(inline)
                pid, rec = self.first_done(table)
                self.assertEqual(rec['v'], 2 if inline else 1)
                tamper(store, table, rec)
                self.put_json(table, self.okey(pid), rec)
                reps[inline] = audit_cell.audit(store, KEY, row, local_q)
                if name == 'untouched':
                    reps[str(inline)] = audit_cell.audit(store, KEY, row, None)
            self.assertEqual(reps[False].status, reps[True].status,
                             f'{name}:\n{reps[False].text(CELL)}\n{reps[True].text(CELL)}')
            want = audit_cell.PASS if name == 'untouched' else audit_cell.FAIL
            self.assertEqual(reps[True].status, want, f'{name}: {reps[True].text(CELL)}')
            if name == 'untouched':
                self.assertEqual(reps[False].text(CELL), reps[True].text(CELL))
                self.assertEqual(reps['False'].status, audit_cell.UNCHECKED)
                self.assertEqual(reps['True'].status, audit_cell.UNCHECKED)

    def test_tampered_inline_bytes_always_fail_never_unchecked(self):
        store, table, m, row, local_q = self.run_v(True)
        pid, orig = self.first_done(table)
        q = ref_of(orig, 'q.txt.gz')
        raw = base64.b64decode(q['b64'])
        other_sha = 'a' * 64 if q['sha256'] != 'a' * 64 else 'b' * 64
        cases = {
            'flip a byte': (lambda rec, r: set_inline(r, flip_last(raw)), 'sha256'),
            'wrong sha256': (lambda rec, r: r.__setitem__('sha256', other_sha), 'sha256'),
            'wrong lines': (lambda rec, r: r.__setitem__('lines', r['lines'] + 1), 'lines'),
            'wrong bytes': (lambda rec, r: r.__setitem__('bytes', r['bytes'] + 1), 'bytes'),
            'truncated base64 (3)': (lambda rec, r: r.__setitem__('b64', r['b64'][:-3]),
                                     'not valid base64'),
            'truncated base64 (4)': (lambda rec, r: r.__setitem__('b64', r['b64'][:-4]),
                                     'bytes, its entry says'),
            'not base64': (lambda rec, r: r.__setitem__('b64', '!' + r['b64'][1:]),
                           'not valid base64'),
            'empty base64': (lambda rec, r: r.__setitem__('b64', ''), 'bytes, its entry says'),
            'b64 not text': (lambda rec, r: r.__setitem__('b64', 7), 'no inline bytes'),
            'missing b64': (lambda rec, r: r.pop('b64'), 'no inline bytes'),
            'a key as well': (lambda rec, r: r.__setitem__(
                'key', piece_store.data_name(CELL, pid, rec['attempt'], 'q.txt.gz')),
                "no 'key'"),
            'a skipped marker': (lambda rec, r: r.__setitem__('skipped', 'too big'),
                                 "no 'skipped'"),
            'data_skipped': (lambda rec, r: rec.__setitem__('data_skipped', ['q.txt.gz']),
                             'no data_skipped'),
        }
        for name, (tamper, text) in cases.items():
            rec = json.loads(json.dumps(orig))
            tamper(rec, ref_of(rec, 'q.txt.gz'))
            self.put_json(table, self.okey(pid), rec)
            rep = audit_cell.audit(store, KEY, row, local_q)
            self.assertFails(rep, f'piece {pid}: record is malformed', text)
            with self.assertRaises(ValueError, msg=name):
                piece_store.validate_out(rec)
        self.put_json(table, self.okey(pid), orig)
        self.assertEqual(audit_cell.audit(store, KEY, row, local_q).status, audit_cell.PASS)

    def test_the_data_check_fails_bad_inline_bytes_even_past_validate_out(self):
        # Belt and braces: if validate_out let a bad version 2 entry through,
        # step 4 of the audit (store.get_data) must still fail it, never pass it.
        store, table, m, row, local_q = self.run_v(True)
        pid, orig = self.first_done(table)
        for change in ('content', 'lines', 'sha256'):
            rec = json.loads(json.dumps(orig))
            r = ref_of(rec, 'q.txt.gz')
            if change == 'content':
                set_inline(r, flip_last(base64.b64decode(r['b64'])))
            elif change == 'lines':
                r['lines'] += 1
            else:
                r['sha256'] = '0' * 64
            self.put_json(table, self.okey(pid), rec)
            with mock.patch.object(piece_store, 'validate_out', lambda rec: None):
                rep = audit_cell.audit(store, KEY, row, local_q)
            self.assertFails(rep, f'piece {pid}: q.txt.gz is corrupted')

    def test_a_record_too_big_for_version_2_goes_the_version_1_way(self):
        box = []
        store, table, m, row, local_q = self.run_v(True, big_q_script(box, n_lines=5000))
        big = box[0]
        rec = self.outs(table)[big]
        self.assertEqual(rec['v'], 1)
        self.assertNotIn('data_skipped', rec)
        q = ref_of(rec, 'q.txt.gz')
        # The scenario is real: the Q file fits in an item of its own, but not
        # as base64 inside a record.
        self.assertLess(q['bytes'], piece_store_dynamo.MAX_ITEM_BYTES - 1000)
        self.assertGreater(len(base64.b64encode(b'x' * q['bytes'])),
                           piece_store_dynamo.MAX_ITEM_BYTES)
        for d in rec['data']:
            self.assertIn(store._key(d['key']), table.items)          # both stored
        self.assertEqual((m.n['inline_too_big'], m.n['data_skipped'], m.n['committed']),
                         (1, 0, 12))
        others = [r for p, r in self.outs(table).items() if p != big and r['kind'] != 'split']
        self.assertEqual({r['v'] for r in others}, {2})
        # roots + split + 10 one-write pieces + the big one's 2 data items and record;
        # the version 2 try wrote nothing.
        self.assertEqual(len(table.puts), 1 + 1 + 10 + 3)
        rep = audit_cell.audit(store, KEY, row, local_q, local_source=self.source)
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))

    def test_a_data_file_too_big_is_still_skipped_and_not_checked(self):
        box = []
        store, table, m, row, local_q = self.run_v(True, big_q_script(box))
        big = box[0]
        rec = self.outs(table)[big]
        self.assertEqual((rec['v'], rec['data_skipped']), (1, ['q.txt.gz']))
        self.assertEqual((m.n['inline_too_big'], m.n['data_skipped'], m.n['committed']),
                         (1, 1, 12))
        rep = audit_cell.audit(store, KEY, row, local_q, local_source=self.source)
        self.assertEqual(rep.status, audit_cell.UNCHECKED, rep.text(CELL))
        self.assertEqual(rep.failed, [])
        self.assertIn(f'piece {big}: q.txt.gz', rep.text(CELL))
        self.assertIn('was not stored', rep.text(CELL))

    def test_a_data_file_that_unpacks_too_far_fails_in_either_version(self):
        # A small, highly packed file (100 MiB of zeros in about 100 KB) is
        # refused at piece_store.MAX_UNPACKED (8 MiB) unpacked, quickly: FAIL,
        # never PASS or "not checked".
        import zlib
        co = zlib.compressobj(9, zlib.DEFLATED, 31)
        bomb = b''.join(co.compress(b'\0' * (1 << 20)) for _ in range(100)) + co.flush()
        for inline in (True, False):
            store, table, m, row, local_q = self.run_v(inline)
            pid, rec = self.first_done(table)
            ref = ref_of(rec, 'q.txt.gz')
            ref.update(sha256=__import__('hashlib').sha256(bomb).hexdigest(), bytes=len(bomb))
            if inline:
                set_inline(ref, bomb)
            else:
                table.items[store._key(ref['key'])] = bomb
            self.put_json(table, self.okey(pid), rec)
            t0 = time.perf_counter()
            rep = audit_cell.audit(store, KEY, row, local_q)
            self.assertLess(time.perf_counter() - t0, 20)
            self.assertFails(rep, 'more than')
            self.assertFails(rep, f'piece {pid}: record is malformed' if inline else
                             f'piece {pid}: q.txt.gz is corrupted')

    def put_q(self, store, table, inline, pid, rec, packed, n):
        """Make piece pid's Q file `packed` (n lines), its entry and Q_count
        agreeing with it, in either version."""
        ref = ref_of(rec, 'q.txt.gz')
        if inline:
            ref.update(piece_store.inline_entry('q.txt.gz', packed))
        else:
            table.items[store._key(ref['key'])] = packed
            ref.update(sha256=__import__('hashlib').sha256(packed).hexdigest(),
                       bytes=len(packed), lines=n)
        rec['Q_count'] = n
        self.put_json(table, self.okey(pid), rec)

    def test_a_packed_file_under_the_cap_is_streamed_in_bounded_memory(self):
        # Review: a 63 KB gzip of repeated lines passed the old 64 MiB cap
        # and made step 4 peak at 1.45 GB.  Just under the 8 MiB cap, with
        # an entry and Q_count that agree with it, the audit streams it:
        # FAIL (its lines repeat), with a small measured peak.  16-byte lines
        # (~524K lines at 8 MiB) still blow past the 16 MiB cap if materialized.
        import tracemalloc
        line = b'0123456789abcde\n'
        n = (piece_store.MAX_UNPACKED - 1) // len(line)
        packed = gzip.compress(line * n, compresslevel=9, mtime=0)
        for inline in (True, False):
            store, table, m, row, local_q = self.run_v(inline)
            pid, rec = self.first_done(table)
            self.put_q(store, table, inline, pid, rec, packed, n)
            tracemalloc.start()
            try:
                t0 = time.perf_counter()
                rep = audit_cell.audit(store, KEY, row, local_q)
                took = time.perf_counter() - t0
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
            self.assertFails(rep, f'{n - 1} Q line(s) appear in more than one piece',
                             'local Q_count')
            self.assertLess(peak, 16 << 20, f'{peak} bytes')   # whole text + list: >40 MB
            self.assertLess(took, 120)

    def distinct_lines(self, row, local_q):
        """Distinct Q lines and survivors of a clean cell: what the audit keeps."""
        return (len({audit_cell.digest(ln) for ln in local_q})
                + len({audit_cell.canon(s) for s in row['survivors']}))

    def test_a_cell_just_within_the_kept_line_limit_passes(self):
        for inline in (True, False):
            store, table, m, row, local_q = self.run_v(inline)
            most = self.distinct_lines(row, local_q)
            self.assertGreater(most, 10)
            rep = audit_cell.audit(store, KEY, row, local_q, max_kept_lines=most)
            self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))

    def test_a_cell_over_the_kept_line_limit_is_not_checked_never_failed(self):
        for inline in (True, False):
            store, table, m, row, local_q = self.run_v(inline)
            most = self.distinct_lines(row, local_q) - 1
            with_data = sum(r['kind'] in ('done', 'partial') for r in self.outs(table).values())
            rep = audit_cell.audit(store, KEY, row, local_q, max_kept_lines=most)
            text = rep.text(CELL)
            self.assertEqual(rep.status, audit_cell.UNCHECKED, text)
            self.assertEqual(rep.failed, [], text)
            self.assertIn(f'could not check: the cell has more than {most} distinct Q lines '
                          'and survivors (the --max-kept-lines limit)', text)
            self.assertRegex(text, rf'so the lines of {with_data - 1} of {with_data} pieces were audited')
            for what in ('duplicate Q lines were not checked', 'survivors were not compared',
                         'the Q set was not compared'):
                self.assertIn(what, text)
            # The counts are still checked.
            self.assertIn('Q_count matches the local result', text)
            # A wrong record still FAILs past the limit.
            rep = audit_cell.audit(store, KEY, dict(row, Q_count=row['Q_count'] + 1),
                                   local_q, max_kept_lines=most)
            self.assertFails(rep, 'local Q_count is')
            rep = audit_cell.audit(store, KEY, row, local_q, max_kept_lines=0)
            self.assertEqual(rep.status, audit_cell.UNCHECKED, rep.text(CELL))
            self.assertIn(f'the lines of 0 of {with_data} pieces were audited', rep.text(CELL))

    def test_a_bomb_still_fails_with_a_kept_line_limit(self):
        import zlib
        co = zlib.compressobj(9, zlib.DEFLATED, 31)
        bomb = b''.join(co.compress(b'\0' * (1 << 20)) for _ in range(20)) + co.flush()
        for inline in (True, False):
            store, table, m, row, local_q = self.run_v(inline)
            pid, rec = self.first_done(table)
            ref = ref_of(rec, 'q.txt.gz')
            ref.update(sha256=__import__('hashlib').sha256(bomb).hexdigest(), bytes=len(bomb))
            if inline:
                set_inline(ref, bomb)
            else:
                table.items[store._key(ref['key'])] = bomb
            self.put_json(table, self.okey(pid), rec)
            for most in (0, 5, audit_cell.MAX_KEPT_LINES):
                rep = audit_cell.audit(store, KEY, row, local_q, max_kept_lines=most)
                self.assertFails(rep, 'more than')

    def test_the_limit_from_the_command_line_exits_2_or_0(self):
        import contextlib, io as _io
        store, table, m, row, local_q = self.run_v(True)
        most = self.distinct_lines(row, local_q)
        res = os.path.join(self.tmp(), 'results.jsonl')
        with open(res, 'w') as f:
            f.write(json.dumps(row) + '\n')
        for limit, want in ((most - 1, 2), (most, 0)):
            out = _io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = audit_cell.main(['--test-run', RUN, '--cell', 'A5.0.2', '--results', res,
                                      '--ckpt-dir', q_search.CKPT_DIR,
                                      '--max-kept-lines', str(limit)], store=store)
            self.assertEqual(rc, want, out.getvalue())
            if want == 2:
                self.assertIn('INCOMPLETE', out.getvalue())
                self.assertIn('could not check: the cell has more than', out.getvalue())

    def test_digests_tell_apart_lines_a_weak_hash_would_merge(self):
        # The Q set and survivor comparisons rest on the digest: it must be a
        # fixed cryptographic hash of the exact line, not hash() or a sum.
        import hashlib
        self.assertEqual(audit_cell.digest('Q1 2 3'), int.from_bytes(
            hashlib.blake2b(b'Q1 2 3', digest_size=16).digest(), 'big'))
        pairs = [('1 2 3', '3 2 1'), ('a', 'a '), ('ab', 'ba'), ('1 22', '12 2'),
                 ('a\tb', 'a b'), ('é', 'e\u0301')]
        for x, y in pairs:
            self.assertNotEqual(audit_cell.digest(x), audit_cell.digest(y), (x, y))
        # Same length and byte sum, other order: the pieces differ from the local set.
        for inline in (True, False):
            store, table, m, row, local_q = self.run_v(inline)
            other = list(local_q)
            other[0] = ''.join(reversed(other[0]))
            self.assertNotEqual(other[0], local_q[0])
            self.assertEqual(sorted(other[0]), sorted(local_q[0]))
            rep = audit_cell.audit(store, KEY, row, other)
            self.assertFails(rep, 'the Q set of the pieces')
            surv = [dict(s) for s in row['survivors']]
            if surv:
                k = sorted(surv[0])[0]
                surv[0][k] = str(surv[0][k])[::-1] + ' '
                rep = audit_cell.audit(store, KEY, dict(row, survivors=surv), local_q)
                self.assertFails(rep, 'survivors that are not the')

    def test_streamed_lines_equal_the_whole_text_split(self):
        import random
        rnd = random.Random(5)
        texts = ['', 'a', 'a\n', 'a\r\nb\r\n', 'a\rb\x0bc\x0cd\x1ce\x85f\u2028g\u2029h\n',
                 '\n\n  \n\tx\n', 'é' * 70000 + '\nü\n',         # a character across chunks
                 ''.join(f'{rnd.getrandbits(200):x}\n' for _ in range(20000))]
        for text in texts:
            raw = gzip.compress(text.encode('utf-8'), mtime=0)
            self.assertEqual(list(audit_cell.iter_q_lines(raw)),
                             audit_cell.q_lines(piece_store.gunzip(raw).decode('utf-8')),
                             repr(text[:20]))
        bad = gzip.compress('ok\n'.encode() + b'\xff\xfe\n', mtime=0)
        with self.assertRaises(ValueError):
            list(audit_cell.iter_q_lines(bad))

    def test_unknown_versions_are_refused(self):
        store, table, m, row, local_q = self.run_v(True)
        pid, orig = self.first_done(table)
        # Version 3 (data spilled to S3 behind a pointer) is known now; 4 is the first unknown.
        for v in (4, 0, -1, '2', 2.0, True, None):
            rec = dict(orig, v=v)
            self.put_json(table, self.okey(pid), rec)
            rep = audit_cell.audit(store, KEY, row, local_q)
            self.assertFails(rep, f'piece {pid}: record is malformed: unknown record version')
        absent = {k: v for k, v in orig.items() if k != 'v'}
        self.put_json(table, self.okey(pid), absent)
        self.assertFails(audit_cell.audit(store, KEY, row, local_q), 'unknown record version')


@unittest.skipIf(_SKIP, _SKIP)
class IdentityAndB0AuditTest(unittest.TestCase):
    def test_identity_records_init_e2_geo_and_audit_ignores_caller_env(self):
        # Build a cell with init_e2_geo=True, then audit it with caller env=0.
        key = ('A', 12, 1, 4)
        cell = audit_cell.cell_label(key)
        store, table, _ = make_store()
        with mock.patch.dict(os.environ, {'PISOT_INIT_E2_GEO': '1', 'PISOT_SPLIT_BIAS_PCT': '25'}):
            roots = audit_cell.first_queue(key, 2)
            roots_default = audit_cell.first_queue(key, 2, init_e2_geo=False)
            self.assertNotEqual(roots, roots_default)
            import piece_worker
            ident = piece_worker._cell_identity(key, {}, 2, 4)
        self.assertTrue(ident['init_e2_geo'])
        self.assertEqual(ident['split_bias_pct'], 25)
        store.put_roots(cell, ident, roots)
        with mock.patch.dict(os.environ, {'PISOT_INIT_E2_GEO': '0', 'PISOT_SPLIT_BIAS_PCT': '50'}):
            rep = audit_cell.audit(store, key, None, None)
        self.assertTrue(any('init_e2_geo=True' in m for m in rep.passed), rep.text(cell))
        self.assertFalse(any('first pieces that differ' in m for m in rep.failed), rep.text(cell))

    def test_identity_split_bias_pct_recomputes_children_ignoring_caller_env(self):
        key = ('A', 12, 1, 4)
        ceil = q_search.ceiling(*key, trace_k=2)
        spec = [[60, 60], [1, 100], [1, None]]
        kids_25 = q_search._split_spec(spec, 12, 4, ceil, depth=4, bias_pct=25)
        kids_50 = q_search._split_spec(spec, 12, 4, ceil, depth=4, bias_pct=50)
        self.assertNotEqual(kids_25, kids_50)
        rec = {'kind': 'split', 'spec': spec, 'split_depth': 4}
        with mock.patch.dict(os.environ, {'PISOT_SPLIT_BIAS_PCT': '50'}):
            got = audit_cell.expected_children(rec, key, 2, split_bias_pct=25)
        self.assertEqual(got, kids_25)

    def test_identity_rejects_bad_geo_or_bias_types(self):
        key = ('A', 5, 0, 2)
        cell = audit_cell.cell_label(key)
        store, _, _ = make_store()
        roots = audit_cell.first_queue(key, 2)
        bad_ident = piece_store.make_identity(
            enum_q_version=q_search.ENUM_Q_VERSION, code_id='test',
            mode=q_search._enum_q_mode('A', 0), trace_k=2, split_depth=4,
            research=[], caps={}, init_e2_geo='yes', split_bias_pct=99,
        )
        store.put_roots(cell, bad_ident, roots)
        rep = audit_cell.audit(store, key, None, None)
        self.assertTrue(any('init_e2_geo' in m for m in rep.failed), rep.text(cell))
        self.assertTrue(any('split_bias_pct' in m for m in rep.failed), rep.text(cell))

    def test_b0_qcache_audit_checks_twin_and_local_q(self):
        a1_key, b0_key = ('A', 12, 1, 4), ('B', 12, 0, 4)
        a1_cell, b0_cell = audit_cell.cell_label(a1_key), audit_cell.cell_label(b0_key)
        store, table, _ = make_store()
        sha = 'a' * 64
        row = {'case': 'B', 't': 12, 'delta': 0, 'L': 4, 'Q_count': 2,
               'survivors': [], 'qcache_hit': True, 'qcache_sha256': sha}
        a1_done = {'cell': a1_cell, 'Q_count': 2, 'qcache_lines': 2, 'qcache_sha256': sha}
        # Missing twin A1 roots -> FAIL.
        rep = audit_cell.audit(store, b0_key, row, None)
        self.assertEqual(rep.status, audit_cell.FAIL, rep.text(b0_cell))
        self.assertTrue(any(a1_cell in m for m in rep.failed), rep.text(b0_cell))
        # Twin A1 roots present, a1_done missing -> INCOMPLETE (even with local_q).
        ident = piece_store.make_identity(
            enum_q_version=q_search.ENUM_Q_VERSION, code_id='test',
            mode=q_search._enum_q_mode('A', 1), trace_k=2, split_depth=4,
            research=[], caps={},
        )
        store.put_roots(a1_cell, ident, audit_cell.first_queue(a1_key, 2))
        rep = audit_cell.audit(store, b0_key, row, ['1 2 3', '4 5 6'])
        self.assertEqual(rep.status, audit_cell.UNCHECKED, rep.text(b0_cell))
        # Twin A1 done present and matching, no local_q -> INCOMPLETE.
        rep = audit_cell.audit(store, b0_key, row, None, a1_done=a1_done)
        self.assertEqual(rep.status, audit_cell.UNCHECKED, rep.text(b0_cell))
        # Strict checks hold (via explicit a1_done) -> PASS with honest note.
        rep = audit_cell.audit(store, b0_key, row, ['1 2 3', '4 5 6'], a1_done=a1_done)
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(b0_cell))
        self.assertTrue(any('not re-run by audit_cell.py' in m for m in rep.passed), rep.text(b0_cell))
        # Strict checks hold (via store.get_bytes fallback) -> PASS.
        table.items[(f'{NS}/pieces/{a1_cell}', 'done/cell.json')] = json.dumps(a1_done).encode()
        rep = audit_cell.audit(store, b0_key, row, ['1 2 3', '4 5 6'])
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(b0_cell))
        # Mismatched local_q -> FAIL.
        rep = audit_cell.audit(store, b0_key, row, ['1 2 3'], a1_done=a1_done)
        self.assertEqual(rep.status, audit_cell.FAIL, rep.text(b0_cell))
        # Mismatched Q_count / qcache_lines / qcache_sha256 -> FAIL.
        rep = audit_cell.audit(store, b0_key, row, ['1 2 3', '4 5 6'],
                               a1_done=dict(a1_done, Q_count=3))
        self.assertEqual(rep.status, audit_cell.FAIL, rep.text(b0_cell))
        rep = audit_cell.audit(store, b0_key, row, ['1 2 3', '4 5 6'],
                               a1_done=dict(a1_done, qcache_lines=1))
        self.assertEqual(rep.status, audit_cell.FAIL, rep.text(b0_cell))
        rep = audit_cell.audit(store, b0_key, row, ['1 2 3', '4 5 6'],
                               a1_done=dict(a1_done, qcache_sha256='b' * 64))
        self.assertEqual(rep.status, audit_cell.FAIL, rep.text(b0_cell))
        # Missing or non-dict survivors -> FAIL.
        bad_row = {k: v for k, v in row.items() if k != 'survivors'}
        rep = audit_cell.audit(store, b0_key, bad_row, ['1 2 3', '4 5 6'], a1_done=a1_done)
        self.assertEqual(rep.status, audit_cell.FAIL, rep.text(b0_cell))
        rep = audit_cell.audit(store, b0_key, dict(row, survivors=['not-a-dict']),
                               ['1 2 3', '4 5 6'], a1_done=a1_done)
        self.assertEqual(rep.status, audit_cell.FAIL, rep.text(b0_cell))


if __name__ == '__main__':
    unittest.main()
