"""Tests for the cell audit (cluster/audit_cell.py).

A small real cell (A5.0.2: six first pieces, split depth 4) is run through the
real q_search functions (load_or_init_split, apply_spec_outcome, and through
them _split_spec and _continue_specs) with made-up attempt results in place of
enum_q. No enum_q and no AWS: the store is the real DynamoPieceStore
(cluster/piece_store_dynamo.py) on the in-memory DynamoDB client fake of
cluster/test_piece_store_dynamo.py, under the run's namespace test-runs/<run>.

Run:  python3 -m unittest cluster.test_audit_cell -v
Needs sympy and mpmath (q_search imports them); skipped with a message if not.
"""
import base64, contextlib, gzip, hashlib, io, json, os, shutil, sys, tempfile, types, unittest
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
    import piece_store
    import piece_store_dynamo
    from piece_store import pid_of
    from piece_store_dynamo import DynamoPieceStore
    from test_piece_store_dynamo import FakeDynamo

KEY = ('A', 5, 0, 2)
CELL = 'A_5_d0_L2'
RUN = 'r1'
NS = f'test-runs/{RUN}'                # the run's namespace in the DynamoDB table
PK = f'{NS}/pieces/{CELL}'             # the partition of the cell's items
CURSOR = [11, 3, 5, 2]

_UNDER_TEST = {'inline': False}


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


def make_identity(key, trace_k=2, split_depth=None):
    case, t, delta, L = key
    if split_depth is None:
        split_depth = q_search._split_depth(t)
    mode = q_search._enum_q_mode(case, delta)
    research = sorted(x for x in q_search.research_settings().split(',') if x)
    return piece_store.make_identity(
        enum_q_version=q_search.ENUM_Q_VERSION,
        code_id=json.dumps([q_search.ENUM_Q_VERSION, trace_k, mode, ','.join(research)],
                           separators=(',', ':')),
        mode=mode, trace_k=trace_k, split_depth=split_depth,
        research=research, caps={'mode': 'certified', 'version': 'abc123'},
    )


def _gz(text):
    return gzip.compress(text.encode('utf-8'), mtime=0)


def _read_q_text(key, spec):
    case, t, delta, L = key
    path = os.path.join(q_search._parts_dir(case, t, delta, L),
                        q_search._spec_tag(spec) + '.txt')
    if not os.path.exists(path):
        return ''
    with open(path, 'r', encoding='utf-8') as f:
        return f.read()


def _surv_text(res):
    surv = res.get('survivors') or []
    return ''.join(json.dumps(s, sort_keys=True) + '\n' for s in surv)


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


def big_q_script(big_pid_box, n_lines=8000):
    """clean_script, but one finished piece (attempt 3) writes random Q lines
    whose q.txt.gz is over DynamoDB's 400 KB item limit."""
    def script(spec, n, st):
        res = clean_script(spec, n, st)
        if n != 3:
            return res
        import random
        rng = random.Random(42)
        lines = [rng.randbytes(48).hex() for _ in range(n_lines)]
        case, t, delta, L = KEY
        pdir = q_search._parts_dir(case, t, delta, L)
        os.makedirs(pdir, exist_ok=True)
        q_search._atomic_write(os.path.join(pdir, q_search._spec_tag(spec) + '.txt'),
                               '\n'.join(lines) + '\n')
        big_pid_box.append(pid_of(spec))
        res['Q_count'] = n_lines
        return res
    return script


def _data_ref_skipped(name, raw, line_count, cell, pid, att):
    return {
        'name': name,
        'key': f'pieces/{cell}/data/{pid}/{att}/{name}',
        'sha256': hashlib.sha256(raw).hexdigest(),
        'bytes': len(raw),
        'lines': line_count,
        'skipped': True,
    }


def simulate(ckpt, script, store=None, max_attempts=None, inline=False):
    """Run KEY to the end (or for max_attempts attempts) the way worker.py
    does, writing roots.json and piece records directly to `store` when given.
    Returns (final state, results row)."""
    q_search.CKPT_DIR = ckpt
    st = q_search.load_or_init_split(*KEY)
    case, t, delta, L = KEY
    cell = audit_cell.cell_label(KEY)
    ident = None
    if store is not None:
        ident = make_identity(KEY)
        store.put_roots(cell, ident, [list(sp) if isinstance(sp, list) else sp
                                      for sp in st['queue']])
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
        len_before = len(st['queue'])
        res = script(spec, n, st)
        n += 1
        status, st = q_search.apply_spec_outcome(st, res)
        if store is None:
            continue
        n_kids = len(st['queue']) - (len_before - 1)
        children = list(st['queue'][:max(n_kids, 0)])
        if status == 'resumed' and children == [spec]:
            # No-progress stop: nothing committed unless it carried data (test checks).
            continue
        pid = pid_of(spec)
        base_depth = q_search._split_depth(t)
        if status == 'split':
            rec = piece_store.make_out(
                'split', spec, cell, piece_store.new_attempt(), ident,
                split_depth=(base_depth or 3),
                children=children,
            )
            store.commit_out(cell, rec)
        elif status in ('resumed', 'subtask_done', 'complete'):
            kind = 'partial' if status == 'resumed' else 'done'
            q_text = _read_q_text(KEY, spec)
            s_text = _surv_text(res)
            q_gz = _gz(q_text)
            s_gz = _gz(s_text)
            q_count = q_text.count('\n')
            s_count = len(res.get('survivors') or [])
            att = piece_store.new_attempt()
            if inline:
                entries = [piece_store.inline_entry('q.txt.gz', q_gz),
                           piece_store.inline_entry('surv.jsonl.gz', s_gz)]
                rec = piece_store.make_out(
                    kind, spec, cell, att, ident,
                    split_depth=base_depth,
                    children=children if kind == 'partial' else (),
                    cursor=res.get('resume_cursor') if kind == 'partial' else None,
                    data=entries,
                    Q_count=q_count,
                    survivors=s_count,
                    stats=res.get('stats'),
                    version=2,
                )
                try:
                    store.commit_out(cell, rec)
                    continue
                except piece_store_dynamo.ItemTooLarge:
                    pass
            entries = []
            skipped = []
            for name, raw, lines in (('q.txt.gz', q_gz, q_count),
                                     ('surv.jsonl.gz', s_gz, s_count)):
                try:
                    entries.append(store.put_data(cell, pid, att, name, raw))
                except piece_store_dynamo.ItemTooLarge:
                    entries.append(_data_ref_skipped(name, raw, lines, cell, pid, att))
                    skipped.append(name)
            rec = piece_store.make_out(
                kind, spec, cell, att, ident,
                split_depth=base_depth,
                children=children if kind == 'partial' else (),
                cursor=res.get('resume_cursor') if kind == 'partial' else None,
                data=entries,
                Q_count=q_count,
                survivors=s_count,
                stats=res.get('stats'),
            )
            if skipped:
                rec['data_skipped'] = skipped
            store.commit_out(cell, rec)
    return st, q_search.split_result(st)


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

    def tmp(self):
        d = tempfile.mkdtemp(prefix='audit_cell_')
        self.dirs.append(d)
        return d

    def run_cell(self, script=clean_script, max_attempts=None):
        store, table, _ = make_store()
        ckpt = self.tmp()
        _, row = simulate(ckpt, script, store=store, max_attempts=max_attempts,
                          inline=_UNDER_TEST['inline'])
        local_q, self.source = audit_cell.read_local_q(KEY, ckpt_dir=ckpt)
        return store, table, row, local_q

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


class AuditPasses(Base):
    def test_clean_cell_passes(self):
        store, table, row, local_q = self.run_cell()
        kinds = sorted(r['kind'] for r in self.outs(table).values())
        self.assertIn('split', kinds)
        self.assertIn('partial', kinds)
        rep = audit_cell.audit(store, KEY, row, local_q, local_source=self.source)
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))
        self.assertTrue(rep.text(CELL).startswith('PASS'))
        self.assertIn("the local one from the cell's parts folder", rep.text(CELL))

    def test_research_counters_do_not_change_the_verdict(self):
        store, table, row, local_q = self.run_cell()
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
        store, table, row, local_q = self.run_cell(no_progress_script())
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
        store, _, row, _ = self.run_cell()
        rep = audit_cell.audit(store, KEY, row, None)
        self.assertEqual(rep.status, audit_cell.UNCHECKED, rep.text(CELL))


class AuditCatches(Base):
    def test_wrong_child_list(self):
        store, table, row, local_q = self.run_cell()
        outs = self.outs(table)
        pid, rec = next((p, r) for p, r in outs.items() if r['kind'] == 'partial')
        rec['children'] = rec['children'][:-1]     # one child dropped
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: its {len(rec["children"])} recorded children are not')

    def test_wrong_split_children(self):
        store, table, row, local_q = self.run_cell()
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
        store, table, row, local_q = self.run_cell()
        k = next(k for k in sorted(table.items) if k[1].endswith('q.txt.gz'))
        body = table.items[k]
        table.items[k] = body[:-1] + bytes([body[-1] ^ 1])
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'q.txt.gz is corrupted', 'sha256')

    def test_missing_piece(self):
        store, table, row, local_q = self.run_cell()
        pid = next(p for p, r in sorted(self.outs(table).items()) if r['kind'] == 'done')
        del table.items[self.okey(pid)]
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'reachable but never committed', pid)

    def test_duplicate_piece(self):
        store, table, row, local_q = self.run_cell()
        rkey = (PK, 'roots.json')
        roots = json.loads(table.items[rkey])
        roots['roots'].append(roots['roots'][-1])
        roots['roots_sha256'] = piece_store.roots_sha256([r['pid'] for r in roots['roots']])
        self.put_json(table, rkey, roots)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'reached twice', 'differ from the')

    def test_duplicate_q_line(self):
        store, table, row, local_q = self.run_cell()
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
        store, _, row, local_q = self.run_cell()
        other = list(local_q)
        other[0] = other[0] + ' changed'
        rep = audit_cell.audit(store, KEY, row, other)
        self.assertFails(rep, 'the Q set of the pieces')

    def test_survivors_differ(self):
        store, _, row, local_q = self.run_cell()
        row = dict(row, survivors=row['survivors'][1:])
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'survivors that are not the')

    def test_no_progress_piece_never_finished_is_missing(self):
        # attempts: 0 split, 1 partial, 2 the no-progress stop; then the run ends.
        store, _, _, _ = self.run_cell(no_progress_script(), max_attempts=3)
        pid = pid_of({'ranges': [[11, 11], [3, 3], [5, 5], [2, 2]], 'resume': CURSOR})
        rep = audit_cell.audit(store, KEY, None, None)
        self.assertFails(rep, 'reachable but never committed', pid)

    def test_record_listing_itself_as_child_fails(self):
        store, table, row, local_q = self.run_cell()
        pid, rec = next((p, r) for p, r in self.outs(table).items() if r['kind'] == 'partial')
        rec['children'] = [{'pid': pid, 'spec': rec['spec']}]
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'lists itself as a child')

    def test_identity_differs(self):
        store, table, row, local_q = self.run_cell()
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
        store, table, row, local_q = self.run_cell()
        pid = next(iter(sorted(self.outs(table))))
        table.get_fail[self.okey(pid)] = 99
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'could not all be read')


class AuditCatchesCounts(Base):
    """Each line-count check in audit() on its own (review: mutation gaps)."""

    def ref_of(self, rec, name):
        return next(d for d in rec['data'] if d['name'] == name)

    def first_done(self, table):
        return next((p, r) for p, r in sorted(self.outs(table).items()) if r['kind'] == 'done')

    def test_entry_lines_wrong(self):
        store, table, row, local_q = self.run_cell()
        pid, rec = self.first_done(table)
        self.ref_of(rec, 'q.txt.gz')['lines'] += 1
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: q.txt.gz has 2 lines, its entry says 3.')

    def test_entry_bytes_wrong(self):
        store, table, row, local_q = self.run_cell()
        pid, rec = self.first_done(table)
        self.ref_of(rec, 'surv.jsonl.gz')['bytes'] += 1
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: surv.jsonl.gz is corrupted', 'bytes, record says')

    def test_record_q_count_disagrees_with_its_file(self):
        store, table, row, local_q = self.run_cell()
        pid, rec = self.first_done(table)
        rec['Q_count'] += 1
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: 2 Q lines, record says 3.')

    def test_record_survivors_disagree_with_its_file(self):
        store, table, row, local_q = self.run_cell()
        pid, rec = self.first_done(table)
        rec['survivors'] += 1
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: 1 survivors, record says 2.')

    def test_records_sum_disagrees_with_files_when_a_file_is_missing(self):
        store, table, row, local_q = self.run_cell()
        pid, rec = self.first_done(table)
        del table.items[store._key(self.ref_of(rec, 'q.txt.gz')['key'])]
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'records add up to 22 Q lines, their files hold 20.')


class SplitDepths(Base):
    """Audit at PISOT_SPLIT_DEPTH=0 (split uses 3, continue uses 0)
    and at 3 (below the cell's default 4)."""

    def run_at(self, depth, script=clean_script):
        os.environ['PISOT_SPLIT_DEPTH'] = depth
        try:
            store, table, row, local_q = self.run_cell(script)
            return store, table, audit_cell.audit(store, KEY, row, local_q)
        finally:
            os.environ.pop('PISOT_SPLIT_DEPTH', None)

    def test_depth_0(self):
        store, table, rep = self.run_at('0')
        recs = list(self.outs(table).values())
        self.assertEqual({r['split_depth'] for r in recs if r['kind'] == 'split'}, {3})
        self.assertEqual({r['split_depth'] for r in recs if r['kind'] == 'partial'}, {0})
        self.assertEqual(recs[0]['identity']['split_depth'], 0)
        part = next(r for r in recs if r['kind'] == 'partial')
        self.assertEqual(len(part['children']), 1)          # depth 0: one resume spec
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))

    def test_depth_3(self):
        store, table, rep = self.run_at('3')
        recs = list(self.outs(table).values())
        self.assertEqual({r['split_depth'] for r in recs}, {3})
        self.assertEqual(recs[0]['identity']['split_depth'], 3)
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))

    def test_audit_catches_wrong_depth_on_a_split_record(self):
        os.environ['PISOT_SPLIT_DEPTH'] = '0'
        try:
            store, table, row, local_q = self.run_cell()
            pid, rec = next((p, r) for p, r in self.outs(table).items() if r['kind'] == 'split')
            rec['split_depth'] = 0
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
        store, table, row, local_q = self.run_cell(script)
        splits = [r for r in self.outs(table).values() if r['kind'] == 'split']
        self.assertEqual(len(splits), 1)
        self.assertEqual(len(splits[0]['children']), 2)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertEqual(rep.status, audit_cell.PASS, rep.text(CELL))


class RootsContent(Base):
    def test_roots_with_different_content(self):
        store, table, row, local_q = self.run_cell()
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
        out = io.StringIO()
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
        store, _, row, _ = self.run_cell()
        rc, out = self.cli('--cell', 'A5.0.2', '--results', self.results_file(row),
                           '--ckpt-dir', q_search.CKPT_DIR, store=store)
        self.assertEqual(rc, 0, out)
        self.assertIn('parts folder', out)

    def test_failed_check_exits_1(self):
        store, _, row, _ = self.run_cell()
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
        store, _, row, _ = self.run_cell()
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
        store, table, row, _ = self.run_cell()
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
        ident = make_identity(key, trace_k=1)
        store.put_roots(cell, ident, [[[1, 1], [1, 2], [1, None]]])
        self.assertEqual(audit_cell.local_trace_k(store, cell), 1)
        rc, out = self.cli('--cell', 'A5.1.2', '--results', self.results_file({}),
                           '--ckpt-dir', ckpt, store=store)
        self.assertIn('the A1 qcache', out)
        self.assertIn('_tr1_', out)


class Oversize(Base):
    """A data file over the 400 KB item limit is skipped, and the audit reports
    it as not checked (exit 2), never as passed."""

    def test_big_data_skipped_committed_and_audited_as_not_checked(self):
        box = []
        store, table, row, local_q = self.run_cell(big_q_script(box))
        big = box[0]
        rec = self.outs(table)[big]
        self.assertEqual(rec['data_skipped'], ['q.txt.gz'])
        ref = next(d for d in rec['data'] if d['name'] == 'q.txt.gz')
        self.assertEqual(ref['lines'], 8000)
        self.assertGreater(ref['bytes'], piece_store_dynamo.MAX_ITEM_BYTES)
        self.assertNotIn(store._key(ref['key']), table.items)
        surv = next(d for d in rec['data'] if d['name'] == 'surv.jsonl.gz')
        self.assertIn(store._key(surv['key']), table.items)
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

    def test_a_skipped_marker_never_passes(self):
        store, table, row, local_q = self.run_cell()
        pid, rec = next((p, r) for p, r in sorted(self.outs(table).items())
                        if r['kind'] == 'done')
        rec['data_skipped'] = ['surv.jsonl.gz']
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertEqual(rep.status, audit_cell.UNCHECKED, rep.text(CELL))
        self.assertIn('survivors were not compared', rep.text(CELL))

    def test_a_malformed_marker_fails(self):
        store, table, row, local_q = self.run_cell()
        pid, rec = next((p, r) for p, r in sorted(self.outs(table).items())
                        if r['kind'] == 'done')
        rec['data_skipped'] = 'q.txt.gz'
        self.put_json(table, self.okey(pid), rec)
        self.assertFails(audit_cell.audit(store, KEY, row, local_q), 'data_skipped')


class AuditThroughDynamo(Base):
    """audit_cell.py reads the records through DynamoPieceStore (its own
    in-process client), in the run's namespace; never --s3-queue."""

    def results_file(self, row):
        return AuditCli.results_file(self, row)

    def test_cli_reads_through_its_own_dynamo_client(self):
        store, table, row, _ = self.run_cell()
        mods, made = fake_botocore(table)
        out = io.StringIO()
        with mock.patch.dict(sys.modules, mods), contextlib.redirect_stdout(out), \
                mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('PISOT_PIECES_TABLE', None)
            os.environ.pop('PISOT_PIECES_REGION', None)
            rc = audit_cell.main(['--test-run', RUN, '--cell', 'A5.0.2', '--results',
                                  self.results_file(row), '--ckpt-dir', q_search.CKPT_DIR])
        self.assertEqual(rc, 0, out.getvalue())
        self.assertEqual([(s, r) for s, r, _ in made], [('dynamodb', 'us-east-1')])
        self.assertTrue(table.queries)
        self.assertTrue(all(g[0] == PK for g in table.gets))

    def test_another_run_id_sees_no_records(self):
        store, table, row, _ = self.run_cell()
        mods, _ = fake_botocore(table)
        out = io.StringIO()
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
        with mock.patch.object(audit_cell, 'open_store', fake_open), \
                contextlib.redirect_stdout(io.StringIO()):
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
        mods, _ = fake_botocore(table)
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
        with mock.patch.object(audit_cell, 'open_store', fake_open), \
                contextlib.redirect_stdout(io.StringIO()):
            audit_cell.main(['--proof-queue', 'q/t14', '--cell', 'A5.0.2', '--results',
                             self.results_file({}), '--table', 't2', '--region', 'r-2'])
            audit_cell.main(['--test-run', RUN, '--cell', 'A5.0.2', '--results',
                             self.results_file({})])
        self.assertEqual(seen[0], (None, 't2', 'r-2', {'proof_queue': 'q/t14'}))
        self.assertEqual(seen[1][0], RUN)
        self.assertEqual(seen[1][3], {})

    def test_exactly_one_of_test_run_and_proof_queue(self):
        for argv in ([], ['--test-run', RUN, '--proof-queue', 'q/t14']):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
                audit_cell.main([*argv, '--cell', 'A5.0.2', '--results', self.results_file({})])
            self.assertEqual(cm.exception.code, 2, argv)

    def test_missing_botocore_exits_2_with_a_plain_message(self):
        out = io.StringIO()
        with mock.patch.dict(sys.modules, {'botocore': None, 'botocore.session': None,
                                           'botocore.config': None}), \
                contextlib.redirect_stdout(out):
            rc = audit_cell.main(['--test-run', RUN, '--cell', 'A5.0.2', '--results',
                                  self.results_file({})])
        self.assertEqual(rc, 2)
        self.assertIn('could not check: botocore', out.getvalue())
        self.assertIn('never read through the aws command line', out.getvalue())

    def test_bad_run_id_exits_2(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = audit_cell.main(['--test-run', 'a/b', '--cell', 'A5.0.2', '--results',
                                  self.results_file({})])
        self.assertEqual(rc, 2)
        self.assertIn("could not check: --test-run 'a/b'", out.getvalue())

    def test_s3_queue_option_is_gone(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
            audit_cell.main(['--s3-queue', 's3://b/q/test-runs/r1', '--cell', 'A5.0.2',
                             '--results', 'x'])
        self.assertEqual(cm.exception.code, 2)


class _Inline:
    """Mixin: re-run audit_cell checks against version 2 inline records."""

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


class AuditPassesInline(_Inline, AuditPasses):
    pass


class AuditCatchesInline(_Inline, AuditCatches):
    def test_corrupted_data_file(self):
        store, table, row, local_q = self.run_cell()
        self.assertEqual([k for k in table.items if k[1].startswith('data/')], [])
        pid, rec = next((p, r) for p, r in sorted(self.outs(table).items())
                        if r['kind'] == 'done')
        ref = ref_of(rec, 'q.txt.gz')
        set_inline(ref, flip_last(base64.b64decode(ref['b64'])))
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: record is malformed', 'q.txt.gz', 'sha256')

    def test_duplicate_q_line(self):
        store, table, row, local_q = self.run_cell()
        outs = self.outs(table)
        done = [(p, r) for p, r in sorted(outs.items()) if r['kind'] == 'done']
        (p1, r1), (p2, r2) = done[0], done[1]
        self.assertEqual((r1['v'], r2['v']), (2, 2))
        get = lambda rec: gzip.decompress(store.get_data(CELL, ref_of(rec, 'q.txt.gz'))).decode()
        text = get(r1) + get(r2).splitlines()[0] + '\n'
        surv = store.get_data(CELL, ref_of(r1, 'surv.jsonl.gz'))
        r1['data'] = [piece_store.inline_entry('q.txt.gz', gzip.compress(text.encode())),
                      piece_store.inline_entry('surv.jsonl.gz', surv)]
        r1['Q_count'] += 1
        self.put_json(table, self.okey(p1), r1)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, 'appear in more than one piece', 'local Q_count')


class AuditCatchesCountsInline(_Inline, AuditCatchesCounts):
    def test_entry_lines_wrong(self):
        store, table, row, local_q = self.run_cell()
        pid, rec = self.first_done(table)
        self.ref_of(rec, 'q.txt.gz')['lines'] += 1
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: record is malformed: data q.txt.gz: inline '
                              f'bytes hold 2 lines, its entry says 3')

    def test_entry_bytes_wrong(self):
        store, table, row, local_q = self.run_cell()
        pid, rec = self.first_done(table)
        ref = self.ref_of(rec, 'surv.jsonl.gz')
        ref['bytes'] += 1
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: record is malformed: data surv.jsonl.gz: inline '
                              f'bytes are {ref["bytes"] - 1} bytes, its entry says {ref["bytes"]}')

    def test_records_sum_disagrees_with_files_when_a_file_is_missing(self):
        store, table, row, local_q = self.run_cell()
        pid, rec = self.first_done(table)
        del self.ref_of(rec, 'q.txt.gz')['b64']
        self.put_json(table, self.okey(pid), rec)
        rep = audit_cell.audit(store, KEY, row, local_q)
        self.assertFails(rep, f'piece {pid}: record is malformed: data q.txt.gz: no inline '
                              'bytes')


class SplitDepthsInline(_Inline, SplitDepths):
    pass


class ErrorOutcomeInline(_Inline, ErrorOutcome):
    pass


@unittest.skipIf(_SKIP, _SKIP)
class IdentityAndB0AuditTest(unittest.TestCase):
    def test_identity_records_init_e2_geo_and_audit_ignores_caller_env(self):
        key = ('A', 12, 1, 4)
        cell = audit_cell.cell_label(key)
        store, _, _ = make_store()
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
