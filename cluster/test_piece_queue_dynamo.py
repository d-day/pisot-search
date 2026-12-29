"""Tests for cluster/piece_queue_dynamo.py against an in-memory DynamoDB.

The fake understands exactly the expressions the queue writes (conditional put, the lease
claim / renew / seal updates, begins_with queries) and reports the units each call used, so the
tests can check the read and write budget as well as the answers.  No network, no botocore.

Run:  python3 -m unittest cluster.test_piece_queue_dynamo -v
"""
import hashlib, json, math, os, re, sys, threading, time, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import piece_store as ps  # noqa: E402
import piece_queue_dynamo as pq_mod  # noqa: E402
from piece_queue_dynamo import (AssemblyError, BudgetedClient, CountMismatch,  # noqa: E402
                                DynamoPieceQueue, PieceTooBig)
from piece_store import S3Transient, pid_of  # noqa: E402
from piece_store_dynamo import DynamoPieceStore  # noqa: E402
from test_piece_store import (CELL, KID_A1, KID_A2, ROOT_A, ROOT_B, FakeClientError,  # noqa: E402
                              ident)

CELL_B = 'A_13_d0_L8'


class FakeTable:
    """The low-level DynamoDB client, for one table, in memory."""

    def __init__(self, page=1000):
        self.items = {}                   # (pk, sk) -> {attr: value}
        self.page = page
        self.lock = threading.Lock()
        self.script = {}                  # op -> [step or None, ...]
        self.calls = []                   # (op, pk, sk or prefix, consistent)
        self.units = {'r': 0.0, 'w': 0.0}
        self.fail_when = None             # callable(op, pk, sk) -> True: the call times out

    # ---- plumbing -------------------------------------------------------
    def _step(self, op):
        with self.lock:
            s = self.script.get(op)
            return s.pop(0) if s else None

    @staticmethod
    def _raise(step):
        if step in (None, 'lost'):
            return
        if step == 'timeout':
            raise TimeoutError('timed out')
        codes = {'throttle': 'ProvisionedThroughputExceededException', '5xx': 'InternalServerError',
                 'denied': 'AccessDeniedException'}
        raise FakeClientError(codes[step], 500 if step == '5xx' else 400)

    def _maybe_fail(self, op, pk, sk):
        if self.fail_when is not None and self.fail_when(op, pk, sk):
            raise TimeoutError('timed out')

    def count(self, op):
        return sum(1 for c in self.calls if c[0] == op)

    @staticmethod
    def _size(pk, sk, item):
        n = len(pk) + len(sk)
        for k, v in item.items():
            n += len(k) + (len(v['B']) if 'B' in v else len(str(next(iter(v.values())))))
        return n

    def _cap(self, kind, size, consistent=True):
        if kind == 'w':
            u = float(max(1, math.ceil(size / 1024)))
        else:
            u = max(1, math.ceil(size / 4096)) * (1.0 if consistent else 0.5)
        self.units[kind] += u
        return {'ConsumedCapacity': {'CapacityUnits': u}}

    # ---- expressions ------------------------------------------------------
    @staticmethod
    def _cond(expr, names, vals, item):
        toks = re.findall(r'\(|\)|attribute_not_exists|attribute_exists|[#:]\w+|<|>|=|AND|OR', expr)
        pos = [0]

        def peek():
            return toks[pos[0]] if pos[0] < len(toks) else None

        def eat(t=None):
            x = toks[pos[0]]
            pos[0] += 1
            assert t is None or x == t, (t, x, expr)
            return x

        def val(x):
            return vals[x]

        def atom():
            t = peek()
            if t == '(':
                eat()
                r = or_()
                eat(')')
                return r
            if t in ('attribute_not_exists', 'attribute_exists'):
                eat()
                eat('(')
                n = names[eat()]
                eat(')')
                return (n not in item) if t == 'attribute_not_exists' else (n in item)
            n = names[eat()]
            op = eat()
            v = val(eat())
            if n not in item:
                return False
            a = item[n]
            if 'N' in v:
                a, v = int(a['N']), int(v['N'])
            else:
                a, v = a['S'], v['S']
            if op == '=':
                return a == v
            if op == '<':
                return a < v
            return a > v

        def and_():
            r = atom()
            while peek() == 'AND':
                eat()
                r = atom() and r
            return r

        def or_():
            r = and_()
            while peek() == 'OR':
                eat()
                r = and_() or r
            return r

        return or_()

    @staticmethod
    def _apply(expr, names, vals, item):
        assert expr.startswith('SET '), expr
        for m in re.finditer(r'(#\w+)\s*=\s*(?:if_not_exists\((#\w+),\s*(:\w+)\)\s*\+\s*(:\w+)|(:\w+))',
                             expr[4:]):
            n = names[m.group(1)]
            if m.group(5):
                item[n] = vals[m.group(5)]
            else:
                cur = int(item[n]['N']) if n in item else int(vals[m.group(3)]['N'])
                item[n] = {'N': str(cur + int(vals[m.group(4)]['N']))}

    # ---- the client calls --------------------------------------------------
    def put_item(self, TableName, Item, ConditionExpression=None, **kw):
        assert ConditionExpression == 'attribute_not_exists(pk)', ConditionExpression
        key = (Item['pk']['S'], Item['sk']['S'])
        self.calls.append(('put_item', key[0], key[1], True))
        self._maybe_fail('put_item', *key)
        step = self._step('put_item')
        self._raise(step)
        with self.lock:
            if key in self.items:
                raise FakeClientError('ConditionalCheckFailedException', 400)
            self.items[key] = dict(Item)
            cap = self._cap('w', self._size(*key, Item))
        if step == 'lost':
            raise TimeoutError('reply lost after the write landed')
        return cap

    def get_item(self, TableName, Key, ConsistentRead=None, **kw):
        key = (Key['pk']['S'], Key['sk']['S'])
        self.calls.append(('get_item', key[0], key[1], bool(ConsistentRead)))
        self._maybe_fail('get_item', *key)
        self._raise(self._step('get_item'))
        with self.lock:
            it = self.items.get(key)
            cap = self._cap('r', self._size(*key, it) if it else 1, bool(ConsistentRead))
        r = dict(cap)
        if it:
            r['Item'] = {k: dict(v) for k, v in it.items()}
        return r

    def query(self, TableName, KeyConditionExpression, ExpressionAttributeValues,
              ConsistentRead=None, ExclusiveStartKey=None, **kw):
        pk = ExpressionAttributeValues[':p']['S']
        pre = ExpressionAttributeValues.get(':s', {}).get('S', '')
        self.calls.append(('query', pk, pre, bool(ConsistentRead)))
        self._maybe_fail('query', pk, pre)
        self._raise(self._step('query'))
        with self.lock:
            keys = sorted(k for k in self.items if k[0] == pk and k[1].startswith(pre))
            if ExclusiveStartKey:
                after = (ExclusiveStartKey['pk']['S'], ExclusiveStartKey['sk']['S'])
                keys = [k for k in keys if k > after]
            chunk = keys[:self.page]
            size = sum(self._size(*k, self.items[k]) for k in chunk)
            r = dict(self._cap('r', size, bool(ConsistentRead)))
            r['Items'] = [{a: dict(b) for a, b in self.items[k].items()} for k in chunk]
            if len(keys) > self.page:
                r['LastEvaluatedKey'] = {'pk': {'S': chunk[-1][0]}, 'sk': {'S': chunk[-1][1]}}
        return r

    def update_item(self, TableName, Key, UpdateExpression, ExpressionAttributeValues=None,
                    ExpressionAttributeNames=None, ConditionExpression=None, ReturnValues=None, **kw):
        key = (Key['pk']['S'], Key['sk']['S'])
        self.calls.append(('update_item', key[0], key[1], True))
        self._maybe_fail('update_item', *key)
        step = self._step('update_item')
        self._raise(step)
        names, vals = ExpressionAttributeNames or {}, ExpressionAttributeValues or {}
        with self.lock:
            item = self.items.get(key)
            if ConditionExpression and not self._cond(ConditionExpression, names, vals, item or {}):
                self._cap('w', 100)           # a refused conditional write still costs a unit
                raise FakeClientError('ConditionalCheckFailedException', 400)
            new = dict(item) if item else {'pk': {'S': key[0]}, 'sk': {'S': key[1]}}
            self._apply(UpdateExpression, names, vals, new)
            self.items[key] = new
            cap = self._cap('w', self._size(*key, new))
        if step == 'lost':
            raise TimeoutError('reply lost after the write landed')
        r = dict(cap)
        if ReturnValues == 'ALL_NEW':
            r['Attributes'] = {k: dict(v) for k, v in new.items()}
        return r


class Crash(BaseException):
    """The process died here (a BaseException, so no `except Exception` in the code can save it)."""


class Mortal:
    """A client that dies at its n-th call and stays dead: everything after raises Crash too."""

    def __init__(self, table, die_at):
        self._t, self.die_at, self.n, self.dead = table, die_at, 0, False

    def __getattr__(self, name):
        fn = getattr(self._t, name)
        if name not in ('put_item', 'get_item', 'query', 'update_item'):
            return fn

        def call(**kw):
            self.n += 1
            if self.dead or self.n >= self.die_at:
                self.dead = True
                raise Crash(f'died at call {self.n}')
            return fn(**kw)
        return call


class Clock:
    """One fake clock for wall time and monotonic time; sleeping moves it."""

    def __init__(self, t=1_700_000.0):
        self.t = t

    def __call__(self):
        return self.t

    def sleep(self, s):
        # Real time passes too, a little, so threads sharing one clock do not spin through hours
        # of fake time while another thread is still working.
        time.sleep(0.001)
        self.t += s


class FakeBlobs:
    """Stands in for work_list_s3.S3Results: upload returns the pointer, fetch gives the bytes."""

    def __init__(self):
        self.bodies, self.uploads = {}, []

    def upload(self, list_id, item_id, attempt, owner, source, content_type='application/octet-stream'):
        raw = bytes(source)
        sha = hashlib.sha256(raw).hexdigest()
        uri = f's3://bkt/pfx/wl.{list_id}/{item_id}/a{attempt}-{sha[:16]}'
        self.bodies[uri] = raw
        self.uploads.append(uri)
        return {'s3_uri': uri, 'sha256': sha, 'size': len(raw), 'attempt': attempt, 'owner': owner,
                'content_type': content_type}

    def fetch(self, ptr):
        return self.bodies[ptr['s3_uri']]


def make_queue(table, owner='n1/aaaa', clock=None, namespace='test-runs/r1', **kw):
    clock = clock or Clock()
    store = DynamoPieceStore(client=table, host=owner, namespace=namespace, backoff=0,
                             blob_store=kw.get('blob_store'))
    kw.setdefault('skew_limit_s', None)
    kw.setdefault('lease_s', 300)
    kw.setdefault('skew_s', 0)
    q = DynamoPieceQueue(store, owner, clock=clock, mono=clock, sleep=clock.sleep, **kw)
    return q, clock


def seeded(table, cell=CELL, roots=(ROOT_A, ROOT_B), **kw):
    q, clock = make_queue(table, **kw)
    q.seed_cell(cell, ident(), list(roots))
    return q, clock


def lines(n, tag='Q'):
    return ''.join(f'{tag}{i}\n' for i in range(n)).encode()


def surv_lines(n):
    return ''.join(json.dumps({'Q': f'Q{i}'}) + '\n' for i in range(n)).encode()


def finish(q, lease, nq=2, ns=1, **over):
    kw = dict(kind='done', identity=ident(), split_depth=6, q_bytes=lines(nq),
              surv_jsonl_bytes=surv_lines(ns), Q_count=nq, survivors=ns, nodes=10)
    kw.update(over)
    return q.commit_piece(lease, **kw)


def claim_all(q, cell=CELL):
    out = []
    while True:
        got, st = q.claim_next([cell], max_claims=8)
        out += got
        if not got:
            return out, st
        q.scan(cell, force=True)


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.t = FakeTable()
        self.q, self.clock = seeded(self.t)

    def test_seed_claim_commit_assemble_round_trip(self):
        leases, _ = self.q.claim_next([CELL], max_claims=5)
        self.assertEqual(sorted(l.pid for l in leases), sorted([pid_of(ROOT_A), pid_of(ROOT_B)]))
        for l in leases:
            self.assertEqual(finish(self.q, l, nq=3, ns=1, q_bytes=lines(3, l.pid[:6]))[0], 'committed')
        status, info = self.q.try_assemble(CELL)
        self.assertEqual(status, 'ready')
        data = self.q.assemble_data(CELL, info['cov'], info['outs'])
        self.assertEqual((len(data['q_lines']), len(data['survivors']), data['leaves']), (6, 2, 2))

    def test_distinct_q_lines_per_piece_assemble_exactly(self):
        a, b = self.q.claim_next([CELL], max_claims=2)[0]
        finish(self.q, a, nq=2, ns=0, q_bytes=lines(2, 'a'))
        finish(self.q, b, nq=3, ns=2, q_bytes=lines(3, 'b'))
        status, info = self.q.try_assemble(CELL)
        self.assertEqual(status, 'ready')
        data = self.q.assemble_data(CELL, info['cov'], info['outs'])
        self.assertEqual((len(data['q_lines']), len(data['survivors'])), (5, 2))
        self.q.finish_assemble(CELL, info['lease'], {'cell': CELL})
        self.assertEqual(self.q.list_cells(), {CELL: 'done'})
        self.assertEqual(self.q.try_assemble(CELL)[0], 'already_done')

    def test_two_nodes_cannot_both_claim_a_piece(self):
        other, _ = make_queue(self.t, owner='n2/bbbb', clock=self.clock)
        mine = self.q.claim_next([CELL], max_claims=8)[0]
        theirs = other.claim_next([CELL], max_claims=8)[0]
        self.assertEqual(len(mine), 2)
        self.assertEqual(theirs, [])

    def test_a_split_publishes_children_and_seals_the_parent(self):
        l = self.q.claim_next([CELL], max_claims=1)[0][0]
        self.q.commit_piece(l, kind='split', identity=ident(), split_depth=6,
                            children=[KID_A1, KID_A2], nodes=3)
        pids = {pid_of(KID_A1), pid_of(KID_A2)}
        self.assertTrue(pids <= set(self.q.scan(CELL)['specs']))
        self.assertEqual(self.q.counters['children_published'], 2)
        self.assertTrue(self.q.scan(CELL)['leases'][l.pid]['sealed'])


class Refusals(unittest.TestCase):
    def setUp(self):
        self.t = FakeTable()
        self.q, self.clock = seeded(self.t)
        self.lease = self.q.claim_next([CELL])[0][0]

    def outs(self):
        return [k for k in self.t.items if k[1].startswith('out/')]

    def test_wrong_q_count_is_refused_and_nothing_is_written(self):
        before = len(self.t.items)
        with self.assertRaises(CountMismatch):
            finish(self.q, self.lease, nq=3, Q_count=4)
        with self.assertRaises(CountMismatch):
            finish(self.q, self.lease, nq=3, ns=1, survivors=2)
        self.assertEqual(len(self.t.items), before)
        self.assertEqual(self.q.counters['pieces_refused'], 2)

    def test_data_a_reader_could_not_unpack_is_refused(self):
        big = b'Q\n' * (ps.MAX_UNPACKED // 2 + 10)
        with self.assertRaises(PieceTooBig):
            finish(self.q, self.lease, q_bytes=big, Q_count=big.count(b'\n'), ns=0)
        self.assertEqual(self.outs(), [])

    def test_spill_refused_by_the_blob_store_is_a_refused_piece(self):
        class TooBig(FakeBlobs):
            def upload(self, *a, **k):
                raise pq_mod.ResultTooLarge('too big')
        t = FakeTable()
        q, _ = seeded(t, blob_store=TooBig(), spill_bytes=10)
        l = q.claim_next([CELL])[0][0]
        with self.assertRaises(PieceTooBig):
            finish(q, l, nq=400, ns=0, q_bytes=lines(400, 'x' * 40))
        self.assertEqual([k for k in t.items if k[1].startswith('out/')], [])


class Spill(unittest.TestCase):
    def test_small_stays_in_one_record_and_big_spills_with_pointers(self):
        t, blobs = FakeTable(), FakeBlobs()
        q, _ = seeded(t, blob_store=blobs, spill_bytes=3000)
        a, b = q.claim_next([CELL], max_claims=2)[0]
        finish(q, a, nq=2, ns=1, q_bytes=lines(2, 'a'))
        import random
        rnd = random.Random(7)
        noisy = ''.join(f'B{rnd.getrandbits(60):015x}\n' for _ in range(900)).encode()
        finish(q, b, nq=900, ns=1, q_bytes=noisy)
        outs = q.list_out_fast(CELL)
        self.assertEqual(outs[a.pid]['v'], ps.INLINE_VERSION)
        self.assertEqual(outs[b.pid]['v'], ps.SPILL_VERSION)
        self.assertEqual(len(blobs.uploads), 1)           # the small survivor file stayed inline
        status, info = q.try_assemble(CELL)
        self.assertEqual(status, 'ready')
        data = q.assemble_data(CELL, info['cov'], info['outs'])
        self.assertEqual(len(data['q_lines']), 902)

    def test_a_record_with_nothing_to_spill_is_not_version_3(self):
        t, blobs = FakeTable(), FakeBlobs()
        q, _ = seeded(t, blob_store=blobs, spill_bytes=0)
        a = q.claim_next([CELL])[0][0]
        finish(q, a, nq=1, ns=0, q_bytes=b'Q\n')
        self.assertEqual(q.list_out_fast(CELL)[a.pid]['v'], ps.INLINE_VERSION)
        self.assertEqual(blobs.uploads, [])


class AssemblyChecks(unittest.TestCase):
    def test_a_piece_whose_files_do_not_match_its_record_stops_the_cell(self):
        t = FakeTable()
        q, _ = seeded(t)
        a, b = q.claim_next([CELL], max_claims=2)[0]
        finish(q, a, nq=2, ns=0, q_bytes=lines(2, 'a'))
        finish(q, b, nq=3, ns=0, q_bytes=lines(3, 'b'))
        key = (q._pk_cell(CELL), f'out/{a.pid}.json')
        rec = json.loads(bytes(t.items[key]['b']['B']))
        rec['Q_count'] = 5                                   # the record claims lines the file lacks
        t.items[key]['b'] = {'B': json.dumps(rec).encode()}
        status, info = q.try_assemble(CELL)
        self.assertEqual(status, 'ready')
        with self.assertRaisesRegex(AssemblyError, 'reports Q_count=5'):
            q.assemble_data(CELL, info['cov'], info['outs'])

    def test_the_assembly_lease_is_renewed_before_each_piece_is_read(self):
        t = FakeTable()
        q, _ = seeded(t)
        for l in q.claim_next([CELL], max_claims=2)[0]:
            finish(q, l, nq=1, ns=0, q_bytes=lines(1, l.pid[:4]))
        status, info = q.try_assemble(CELL)
        seen = []
        q.assemble_data(CELL, info['cov'], info['outs'], keep=lambda: seen.append(1))
        self.assertEqual(len(seen), 2)
        with self.assertRaises(pq_mod.LeaseLost):
            q.assemble_data(CELL, info['cov'], info['outs'],
                            keep=lambda: (_ for _ in ()).throw(pq_mod.LeaseLost('gone')))

    def test_a_summary_that_cannot_be_written_leaves_the_cell_open_and_unsealed(self):
        t = FakeTable()
        q, _ = seeded(t)
        for l in q.claim_next([CELL], max_claims=2)[0]:
            finish(q, l, nq=1, ns=0, q_bytes=lines(1, l.pid[:4]))
        status, info = q.try_assemble(CELL)
        t.script['put_item'] = ['throttle'] * 50
        with self.assertRaises(S3Transient):
            q.finish_assemble(CELL, info['lease'], {'cell': CELL})
        t.script['put_item'] = []
        self.assertEqual(q.list_cells(), {CELL: 'open'})
        self.assertIsNone(q.get_cell_done(CELL))
        row = t.items[(q._pk_cell(CELL), 'lease/__assemble__')]
        self.assertNotIn('f', row)


class Leases(unittest.TestCase):
    def test_a_lost_lease_is_not_renewed_again(self):
        t = FakeTable()
        a, clock = seeded(t, roots=(ROOT_A,))
        b, _ = make_queue(t, owner='n2/bbbb', clock=clock)
        lease = a.claim_next([CELL])[0][0]
        clock.t += 400                                       # past the lease
        taken = b.claim_next([CELL])[0][0]
        self.assertEqual(taken.pid, lease.pid)
        self.assertFalse(a.renew(lease))
        n = t.count('update_item')
        self.assertFalse(a.renew(lease))
        self.assertFalse(a.renew(lease))
        self.assertEqual(t.count('update_item'), n)          # no further write for a lost lease
        self.assertTrue(lease.lost)

    def test_a_crash_after_commit_is_healed_by_the_next_claim(self):
        t = FakeTable()
        a, clock = seeded(t, roots=(ROOT_A,))
        lease = a.claim_next([CELL])[0][0]
        rec = ps.make_out('split', ROOT_A, CELL, f'{lease.attempt:012x}', ident(), split_depth=6,
                          children=[KID_A1, KID_A2], nodes=3, host='n1')
        a.store.commit_out(CELL, rec)                        # ... and the node dies here
        clock.t += 400
        b, _ = make_queue(t, owner='n2/bbbb', clock=clock)
        got, _ = b.claim_next([CELL], max_claims=5)
        self.assertEqual(b.counters['pieces_healed'], 1)
        self.assertEqual(b.counters['pieces_stolen'], 0)
        specs = b.scan(CELL, force=True)['specs']
        self.assertTrue({pid_of(KID_A1), pid_of(KID_A2)} <= set(specs))
        self.assertTrue(b.scan(CELL)['leases'][lease.pid]['sealed'])
        self.assertEqual(sorted(l.pid for l in got), sorted([pid_of(KID_A1), pid_of(KID_A2)]))

    def test_a_given_up_piece_is_never_offered_and_a_stuck_cell_says_so(self):
        t = FakeTable()
        q, _ = seeded(t)
        skip = {(CELL, pid_of(ROOT_A)), (CELL, pid_of(ROOT_B))}
        got, st = q.claim_next([CELL], skip=skip)
        self.assertEqual(got, [])
        self.assertEqual((st['open_left'], st['live_leased'], st['ready_to_assemble']), (0, 0, []))
        self.assertEqual(st['unsealed'], 2)

    def test_released_piece_can_be_claimed_again(self):
        t = FakeTable()
        q, clock = seeded(t, roots=(ROOT_A,))
        l = q.claim_next([CELL])[0][0]
        self.assertEqual(q.claim_next([CELL])[0], [])
        q.release(l)
        again = q.claim_next([CELL])[0]
        self.assertEqual([x.pid for x in again], [l.pid])


class ReadBudget(unittest.TestCase):
    def test_picking_pieces_costs_no_read_until_the_view_is_old(self):
        t = FakeTable()
        q, clock = seeded(t)
        q.claim_next([CELL], max_claims=1)
        reads = t.count('query') + t.count('get_item')
        for _ in range(20):
            q.claim_next([CELL], max_claims=1)
        self.assertEqual(t.count('query') + t.count('get_item'), reads)
        clock.t += q.scan_s * 2
        q.claim_next([CELL])
        self.assertGreater(t.count('query'), 0)
        self.assertTrue(all(not c[3] for c in t.calls if c[0] == 'query' and c[2] in ('open/', 'lease/')))

    def test_own_children_are_seen_without_a_read(self):
        t = FakeTable()
        q, _ = seeded(t, roots=(ROOT_A,))
        l = q.claim_next([CELL])[0][0]
        q.commit_piece(l, kind='split', identity=ident(), split_depth=6, children=[KID_A1, KID_A2])
        queries = t.count('query')
        got = q.claim_next([CELL], max_claims=5)[0]
        self.assertEqual(len(got), 2)
        self.assertEqual(t.count('query'), queries)

    def test_idle_nodes_polling_a_big_cell_stay_inside_the_read_budget(self):
        t = FakeTable()
        roots = [[[i, i], [1, None], [1, None]] for i in range(1, 201)]
        q, clock = seeded(t, roots=roots)
        t.units['r'] = 0
        for _ in range(100):                      # one node polls every 2 seconds for 200 s
            q.claim_next([CELL], max_claims=0 + 1)
            clock.t += 2
        per_s = t.units['r'] / 200
        self.assertLess(per_s, 25 / 8, f'one node alone read {per_s:.1f} units/s')


class Budget(unittest.TestCase):
    def test_calls_are_paced_to_the_unit_rate(self):
        t = FakeTable()
        clock = Clock()
        c = BudgetedClient(t, 5, 5, mono=clock, sleep=clock.sleep, burst_s=1.0)
        q_store = DynamoPieceStore(client=c, host='n1', namespace='test-runs/r1', backoff=0)
        q = DynamoPieceQueue(q_store, 'n1/aaaa', clock=clock, mono=clock, skew_limit_s=None)
        start = clock.t
        for _ in range(100):
            q.heartbeat(8, 8)
        elapsed = clock.t - start
        self.assertGreaterEqual(elapsed, 100 / 5 - 2)          # 100 writes at 5 a second
        self.assertLessEqual(elapsed, 100 / 5 + 2)
        self.assertAlmostEqual(c.used['w'], 100, delta=1)
        self.assertGreater(c.waited_s, 10)

    def test_a_queue_with_a_budget_divides_the_table_among_nodes(self):
        t = FakeTable()
        q, _ = make_queue(t, units_per_s=5)
        self.assertAlmostEqual(q.set_fleet_nodes(7), 25 * 0.8 / 7)
        self.assertAlmostEqual(q.budget.rate['w'], 25 * 0.8 / 7)
        self.assertAlmostEqual(q.set_fleet_nodes(4, local_cores=32, total_cores=56), 25 * 0.8 * 32 / 56)
        self.assertAlmostEqual(q.budget.rate['r'], 25 * 0.8 / 4)
        self.assertAlmostEqual(q.budget.rate['w'], 25 * 0.8 * 32 / 56)
        self.assertAlmostEqual(q.set_fleet_nodes(4, local_cores=6, total_cores=56), 25 * 0.8 * 6 / 56)
        self.assertAlmostEqual(q.budget.rate['r'], 25 * 0.8 / 4)
        self.assertEqual(q.set_fleet_nodes(100), 1.0)          # never starves a node
        q_burst, _ = make_queue(FakeTable(), units_per_s=5, burst_s=30.0)
        self.assertEqual(q_burst.budget.burst_s, 30.0)
        plain, _ = make_queue(FakeTable())
        self.assertIsNone(plain.set_fleet_nodes(7))

    def test_read_budget_is_core_weighted_above_floor_and_falls_back(self):
        t = FakeTable()
        q, _ = make_queue(t, units_per_s=5, table_units=100)
        total_r = 100 * 0.8
        rem_r = total_r - 6 * 5.0
        self.assertAlmostEqual(q.set_fleet_nodes(6, local_cores=8, total_cores=120),
                               total_r * 8 / 120)
        small_r = q.budget.rate['r']
        self.assertAlmostEqual(small_r, 5.0 + rem_r * 8 / 120)
        self.assertAlmostEqual(q.set_fleet_nodes(6, local_cores=32, total_cores=120),
                               total_r * 32 / 120)
        large_r = q.budget.rate['r']
        self.assertAlmostEqual(large_r, 5.0 + rem_r * 32 / 120)
        self.assertAlmostEqual(3 * small_r + 3 * large_r, total_r)
        self.assertGreater(large_r, small_r)
        for bad_local, bad_total in ((None, 120), (8, None), (0, 120), (8, 0), (-4, 120)):
            q.set_fleet_nodes(6, local_cores=bad_local, total_cores=bad_total)
            self.assertAlmostEqual(q.budget.rate['r'], total_r / 6)
            self.assertAlmostEqual(q.budget.rate['w'], total_r / 6)

    def test_every_call_asks_the_table_what_it_used(self):
        t = FakeTable()
        clock = Clock()
        c = BudgetedClient(t, 50, 50, mono=clock, sleep=clock.sleep)
        c.put_item(TableName='t', Item={'pk': {'S': 'p'}, 'sk': {'S': 's'}, 'b': {'B': b'x' * 3000}},
                   ConditionExpression='attribute_not_exists(pk)')
        self.assertEqual(c.used['w'], 3.0)                      # 3 KB is 3 write units

    def test_a_refused_call_still_costs_a_unit(self):
        t = FakeTable()
        clock = Clock()
        c = BudgetedClient(t, 50, 50, mono=clock, sleep=clock.sleep)
        t.script['query'] = ['throttle']
        with self.assertRaises(FakeClientError):
            c.query(TableName='t', KeyConditionExpression='#p = :p',
                    ExpressionAttributeValues={':p': {'S': 'x'}}, ConsistentRead=False)
        self.assertEqual(c.used['r'], 1.0)


class Heartbeats(unittest.TestCase):
    def test_busy_nodes_are_counted_so_the_idle_demand_can_be_shared_out(self):
        t = FakeTable()
        clock = Clock()
        qs = [make_queue(t, owner=f'n{i}/aaaa', clock=clock)[0] for i in range(4)]
        for q, idle in zip(qs, (0, 0, 8, 2)):
            q.heartbeat(8, idle)
        d = qs[0].fleet_demand()
        self.assertEqual((d['nodes'], d['total_cores'], d['idle_cores']), (4, 32, 10))
        self.assertEqual(d['busy_nodes'], 3)                     # n3 has idle cores but not all of them
        self.assertEqual(d['other_idle_cores'], 10)
        clock.t += 100
        self.assertEqual(qs[0].fleet_demand()['nodes'], 0)       # heartbeats expire


class Reviewed(unittest.TestCase):
    """What a fresh review of the first version found, kept as tests."""

    def test_two_owners_with_different_outcomes_first_commit_wins_and_only_its_children_count(self):
        t = FakeTable()
        a, clock = seeded(t, roots=(ROOT_A,))
        b, _ = make_queue(t, owner='n2/bbbb', clock=clock)
        la = a.claim_next([CELL])[0][0]
        clock.t += 400
        lb = b.claim_next([CELL])[0][0]                       # b took the expired lease over
        self.assertEqual((la.pid, lb.attempt), (lb.pid, 2))
        self.assertEqual(b.commit_piece(lb, kind='split', identity=ident(), split_depth=6,
                                        children=[KID_A1, KID_A2])[0], 'committed')
        other = [[[1, 2], [1, None], [1, None]], [[3, 5], [1, None], [1, None]]]
        outcome, winning = a.commit_piece(la, kind='split', identity=ident(), split_depth=6,
                                          children=other)
        self.assertEqual(outcome, 'exists')
        self.assertEqual({c['pid'] for c in winning['children']}, {pid_of(KID_A1), pid_of(KID_A2)})
        opened = {k[1] for k in t.items if k[1].startswith('open/')}
        self.assertEqual(opened, {f'open/{pid_of(KID_A1)}.json', f'open/{pid_of(KID_A2)}.json'})

    def test_a_seal_that_cannot_be_written_does_not_make_the_piece_live_for_ever(self):
        t = FakeTable()
        q, clock = seeded(t, roots=(ROOT_A,))
        l = q.claim_next([CELL])[0][0]
        t.fail_when = lambda op, pk, sk: op == 'update_item' and sk == f'lease/{l.pid}'
        finish(q, l, nq=1, ns=0, q_bytes=b'Q\n')              # committed; the seal times out
        t.fail_when = None
        self.assertEqual(q.counters['seals_failed'], 1)
        got, st = q.claim_next([CELL])                         # still its own unexpired lease
        self.assertEqual(got, [])
        clock.t += 400
        q.scan(CELL, force=True)
        got, st = q.claim_next([CELL])                         # now it is healed, not stuck
        self.assertEqual((got, q.counters['pieces_healed']), ([], 1))
        self.assertTrue(q.scan(CELL, force=True)['leases'][l.pid]['sealed'])
        self.assertEqual(q.claim_next([CELL])[1]['ready_to_assemble'], [CELL])

    def test_open_pieces_follows_other_nodes_once_the_view_is_old(self):
        t = FakeTable()
        a, clock = seeded(t)
        b, _ = make_queue(t, owner='n2/bbbb', clock=clock)
        self.assertEqual(a.open_pieces([CELL]), 2)
        for l in b.claim_next([CELL], max_claims=5)[0]:
            pass
        self.assertEqual(a.open_pieces([CELL]), 2)             # a's view is still young
        clock.t += a.scan_s * 2
        self.assertEqual(a.open_pieces([CELL]), 0)
        self.assertEqual(a.open_pieces([CELL], skip={(CELL, pid_of(ROOT_A))}), 0)

    def test_a_transient_error_after_a_win_returns_the_win_and_hands_it_over_at_once(self):
        t = FakeTable()
        q, clock = seeded(t)
        wins = []
        n = {'u': 0}

        def fail_second_claim(op, pk, sk):
            if op == 'update_item' and sk.startswith('lease/'):
                n['u'] += 1
                return n['u'] >= 2
            return False
        t.fail_when = fail_second_claim
        got, st = q.claim_next([CELL], max_claims=2, on_claim=wins.append)
        self.assertEqual(len(got), 1)
        self.assertEqual(wins, got)                            # the keeper had it before anything else
        self.assertEqual(q.counters['claims_cut_short'], 1)
        t.fail_when = lambda op, pk, sk: op == 'update_item'
        with self.assertRaises(S3Transient):
            q.claim_next([CELL], max_claims=2)                 # nothing won: the error is raised

    def test_without_an_s3_store_big_pieces_stay_whole_or_are_refused(self):
        t = FakeTable()
        q, _ = seeded(t, spill_bytes=10)
        a, b = q.claim_next([CELL], max_claims=2)[0]
        import random
        rnd = random.Random(3)
        noisy = ''.join(f'B{rnd.getrandbits(60):015x}\n' for _ in range(900)).encode()
        finish(q, a, nq=900, ns=0, q_bytes=noisy)
        self.assertEqual(q.list_out_fast(CELL)[a.pid]['v'], ps.INLINE_VERSION)
        huge = ''.join(f'C{rnd.getrandbits(60):015x}\n' for _ in range(40000)).encode()
        with self.assertRaises(PieceTooBig):
            finish(q, b, nq=40000, ns=0, q_bytes=huge)         # does not fit one item, nowhere to spill

    def test_an_urgent_call_never_waits_for_the_budget(self):
        t = FakeTable()
        clock = Clock()
        c = BudgetedClient(t, 1, 1, mono=clock, sleep=clock.sleep, burst_s=1.0)
        for _ in range(5):
            c.put_item(TableName='t', Item={'pk': {'S': 'p'}, 'sk': {'S': f's{_}'}, 'b': {'B': b'x' * 2000}},
                       ConditionExpression='attribute_not_exists(pk)')
        before = clock.t
        with c.urgent():
            c.put_item(TableName='t', Item={'pk': {'S': 'p'}, 'sk': {'S': 'urgent'}, 'b': {'B': b'x'}},
                       ConditionExpression='attribute_not_exists(pk)')
        self.assertEqual(clock.t, before)
        c.put_item(TableName='t', Item={'pk': {'S': 'p'}, 'sk': {'S': 'later'}, 'b': {'B': b'x'}},
                   ConditionExpression='attribute_not_exists(pk)')
        self.assertGreater(clock.t, before)                    # the debt is still paid by the next ordinary call


class ReviewedAgain(unittest.TestCase):
    """What the second fresh review found, kept as tests."""

    def test_a_lease_won_and_dropped_on_the_floor_does_not_count_as_live_for_ever(self):
        t = FakeTable()
        q, clock = seeded(t, roots=(ROOT_A,))
        lost, _ = q._try_claim_raw(CELL, pid_of(ROOT_A), ROOT_A)     # won, never handed to a keeper
        self.assertIsNotNone(lost)
        self.assertEqual(q.claim_next([CELL])[0], [])                 # held: its own, unexpired
        clock.t += q.lease_ms / 1000 * 2.5                            # nobody renewed it
        got, st = q.claim_next([CELL])
        self.assertEqual([l.pid for l in got], [pid_of(ROOT_A)])
        self.assertEqual(got[0].attempt, 2)
        self.assertEqual(st['live_leased'], 0)

    def test_a_takeover_that_fails_after_winning_forgets_the_lease_it_cannot_use(self):
        t = FakeTable()
        a, clock = seeded(t, roots=(ROOT_A,))
        b, _ = make_queue(t, owner='n2/bbbb', clock=clock)
        la = a.claim_next([CELL])[0][0]
        t.fail_when = lambda op, pk, sk: op == 'update_item' and sk == f'lease/{la.pid}'
        a.commit_piece(la, kind='split', identity=ident(), split_depth=6, children=[KID_A1, KID_A2])
        t.fail_when = None                                  # committed, but the seal never landed
        clock.t += 400
        t.fail_when = lambda op, pk, sk: op == 'get_item' and sk == f'out/{la.pid}.json'
        with self.assertRaises(S3Transient):
            b.try_claim_piece(CELL, la.pid, ROOT_A)
        t.fail_when = None
        self.assertNotIn((CELL, la.pid), b._mine)

    def test_the_assembly_lease_is_handed_on_before_the_pieces_are_listed(self):
        t = FakeTable()
        q, clock = seeded(t, roots=(ROOT_A,))
        l = q.claim_next([CELL])[0][0]
        finish(q, l, nq=1, ns=0, q_bytes=b'Q\n')
        order = []
        real = q.list_out_fast
        q.list_out_fast = lambda cell: (order.append('list'), real(cell))[1]
        status, info = q.try_assemble(CELL, on_claim=lambda lease: order.append('claimed'))
        self.assertEqual(status, 'ready')
        self.assertEqual(order[:2], ['claimed', 'list'])

    def test_the_fleet_demand_read_is_never_made_to_wait_for_the_budget(self):
        t = FakeTable()
        clock = Clock()
        q, _ = make_queue(t, clock=clock, units_per_s=1)
        q.budget._tokens = {'r': -500.0, 'w': -500.0}          # deep in debt
        before = clock.t
        q.fleet_demand()
        self.assertEqual(clock.t, before)


    def test_a_released_lease_is_marked_so_a_keeper_never_renews_it_again(self):
        t = FakeTable()
        q, clock = seeded(t, roots=(ROOT_A,))
        l = q.claim_next([CELL])[0][0]
        self.assertTrue(q.release(l))
        self.assertTrue(l.lost)
        clock.t += q.lease_ms / 1000 / 2
        writes = t.count('update_item')
        self.assertFalse(q.renew(l))
        self.assertEqual(t.count('update_item'), writes)


    def test_cached_counts_never_read_the_table(self):
        t = FakeTable()
        q, clock = seeded(t, roots=(ROOT_A, ROOT_B))
        self.assertIsNone(q.cell_counts(CELL_B, cached=True))          # a cell never seen: no read to find out
        q.scan(CELL)
        reads = t.count('query') + t.count('get_item')
        clock.t += 3600                                                # the view is long out of date
        got = q.cell_counts(CELL, cached=True)
        self.assertEqual((got['total'], got['open']), (2, 2))
        self.assertEqual(t.count('query') + t.count('get_item'), reads)

    def test_direct_fanout_writes_split_records_and_only_leaf_open_items(self):
        t = FakeTable()
        q, _ = seeded(t, roots=(ROOT_A,))
        lease = q.claim_next([CELL])[0][0]
        kid_a = {'r': [[1, 1], [1, 10], [1, None]]}
        kid_b = {'r': [[1, 1], [11, 20], [1, None]]}
        half1 = {'r': [[1, 1], [11, 15], [1, None]]}
        half2 = {'r': [[1, 1], [16, 20], [1, None]]}
        outcome, _ = q.commit_piece(
            lease, kind='partial', identity=ident(), split_depth=3,
            children=[kid_a, kid_b], cursor=[1, 1], Q_count=0, survivors=0, nodes=10,
            fanout_splits=[(kid_b, [half1, half2])],
        )
        self.assertEqual(outcome, 'committed')
        outs = q.list_out_fast(CELL)
        self.assertEqual(outs[lease.pid]['kind'], 'partial')
        self.assertEqual(outs[ps.pid_of(kid_b)]['kind'], 'split')
        open_pids = set(q.scan(CELL, force=True)['specs'])
        self.assertIn(ps.pid_of(kid_a), open_pids)
        self.assertIn(ps.pid_of(half1), open_pids)
        self.assertIn(ps.pid_of(half2), open_pids)
        self.assertNotIn(ps.pid_of(kid_b), open_pids)
        self.assertEqual(q.counters['pieces_committed_split'], 1)
        self.assertEqual(q.counters['pieces_claimed'], 1)

    def test_heal_existing_out_recurses_past_direct_fanout_splits(self):
        t = FakeTable()
        q, clock = seeded(t, roots=(ROOT_A,))
        lease = q.claim_next([CELL])[0][0]
        kid_a = {'r': [[1, 1], [1, 10], [1, None]]}
        kid_b = {'r': [[1, 1], [11, 20], [1, None]]}
        half1 = {'r': [[1, 1], [11, 15], [1, None]]}
        half2 = {'r': [[1, 1], [16, 20], [1, None]]}
        rec = ps.make_out('split', lease.spec, CELL, '000000000001', ident(),
                          split_depth=3, children=[kid_a, kid_b],
                          nodes=10, host=q.owner, version=ps.RECORD_VERSION)
        q.store.commit_out(CELL, rec)
        srec = ps.make_out('split', kid_b, CELL, '000000000000', ident(),
                           split_depth=3, children=[half1, half2], nodes=0,
                           host=q.owner, version=ps.RECORD_VERSION)
        q.store.commit_out(CELL, srec)
        clock.t += q.lease_ms / 1000 + q.skew_ms / 1000 + 5
        q2, _ = make_queue(t, clock=clock, owner='other-node')
        got, why = q2.try_claim_piece(CELL, lease.pid, lease.spec)
        self.assertIsNone(got)
        self.assertEqual(why, 'healed')
        specs = set(q2.scan(CELL, force=True)['specs'])
        self.assertIn(ps.pid_of(kid_a), specs)
        self.assertIn(ps.pid_of(half1), specs)
        self.assertIn(ps.pid_of(half2), specs)
        self.assertNotIn(ps.pid_of(kid_b), specs)

    def test_four_concurrent_heals_do_not_deadlock_io_pool(self):
        t = FakeTable()
        roots = tuple({'r': [[i, i], [1, 10], [1, None]]} for i in range(1, 5))
        q, clock = seeded(t, roots=roots)
        claimed = q.claim_next([CELL], max_claims=4)[0]
        self.assertEqual(len(claimed), 4)
        for i, lease in enumerate(claimed, start=1):
            c1 = {'r': [[i, i], [1, 5], [1, None]]}
            c2 = {'r': [[i, i], [6, 10], [1, None]]}
            rec = ps.make_out('split', lease.spec, CELL, '000000000001', ident(),
                              split_depth=3, children=[c1, c2], nodes=0,
                              host=q.owner, version=ps.RECORD_VERSION)
            q.store.commit_out(CELL, rec)
        clock.t += q.lease_ms / 1000 + q.skew_ms / 1000 + 5
        q2, _ = make_queue(t, clock=clock, owner='other-node', io_workers=4)
        try:
            # Previously deadlocked when all 4 pool threads called _publish_children on _io_pool.
            res = {}
            th = threading.Thread(target=lambda: res.setdefault('got', q2.claim_next([CELL], max_claims=4)[0]),
                                  daemon=True)
            th.start()
            th.join(timeout=5.0)
            self.assertFalse(th.is_alive(), 'claim_next deadlocked on concurrent heals with io_workers=4')
            self.assertEqual(q2.counters['pieces_healed'], 4)
            self.assertEqual(len(res.get('got') or []), 4)
        finally:
            q2.close()

    def test_exists_commit_uses_heal_and_skips_already_split_children(self):
        t = FakeTable()
        q, clock = seeded(t, roots=(ROOT_A,))
        lease1 = q.claim_next([CELL])[0][0]
        kid_a = {'r': [[1, 1], [1, 10], [1, None]]}
        kid_b = {'r': [[1, 1], [11, 20], [1, None]]}
        half1 = {'r': [[1, 1], [11, 15], [1, None]]}
        half2 = {'r': [[1, 1], [16, 20], [1, None]]}
        rec = ps.make_out('split', lease1.spec, CELL, '000000000001', ident(),
                          split_depth=3, children=[kid_a, kid_b], nodes=0,
                          host=q.owner, version=ps.RECORD_VERSION)
        q.store.commit_out(CELL, rec)
        srec = ps.make_out('split', kid_b, CELL, '000000000000', ident(),
                           split_depth=3, children=[half1, half2], nodes=0,
                           host=q.owner, version=ps.RECORD_VERSION)
        q.store.commit_out(CELL, srec)
        # Retry of commit_piece hits 'exists' and must recurse past kid_b without publishing it.
        outcome, _ = q.commit_piece(lease1, kind='split', identity=ident(),
                                    split_depth=3, children=[kid_a, kid_b])
        self.assertEqual(outcome, 'exists')
        specs = set(q.scan(CELL, force=True)['specs'])
        self.assertIn(ps.pid_of(kid_a), specs)
        self.assertIn(ps.pid_of(half1), specs)
        self.assertIn(ps.pid_of(half2), specs)
        self.assertNotIn(ps.pid_of(kid_b), specs)

    def test_try_claim_piece_refuses_unknown_pid_outside_roots_and_open(self):
        t = FakeTable()
        q, _ = seeded(t, roots=(ROOT_A,))
        bogus = {'r': [[99, 99], [1, 2], [1, None]]}
        bogus_pid = ps.pid_of(bogus)
        lease, why = q.try_claim_piece(CELL, bogus_pid, bogus)
        self.assertIsNone(lease)
        self.assertEqual(why, 'missing')
        self.assertNotIn((q._pk_cell(CELL), f'lease/{bogus_pid}'), t.items)
        self.assertEqual(q.counters['pieces_claimed'], 0)
        # Once published to open/, the same pid can be claimed legitimately.
        q.store.publish_open(CELL, bogus, parent=pid_of(ROOT_A))
        lease, why = q.try_claim_piece(CELL, bogus_pid, bogus)
        self.assertIsNotNone(lease)
        self.assertEqual(why, 'won')
        self.assertEqual(q.counters['pieces_claimed'], 1)


class LiveCapacityAndTelemetry(unittest.TestCase):
    def test_table_units_hard_max_500(self):
        q, _ = make_queue(FakeTable(), table_units=500)
        self.assertEqual(q.table_units, 500.0)
        with self.assertRaises(ValueError):
            make_queue(FakeTable(), table_units=501)
        with self.assertRaises(ValueError):
            make_queue(FakeTable(), table_units=0)

    def test_read_and_refresh_table_units_from_describe_table(self):
        t = FakeTable()
        logs = []
        sink = lambda msg, **kw: logs.append(msg)
        q, _ = make_queue(t, units_per_s=20, table_units=25)
        # Missing describe_table -> None, keeps configured 25.
        self.assertIsNone(q.read_table_units())
        self.assertIsNone(q.refresh_table_units(log=sink))
        self.assertEqual(q.table_units, 25.0)
        self.assertEqual(logs, [])

        # On-demand -> None.
        t.describe_table = lambda TableName: {
            'Table': {'BillingModeSummary': {'BillingMode': 'PAY_PER_REQUEST'}}
        }
        self.assertIsNone(q.read_table_units())

        # Asymmetric provisioned -> min(RCU, WCU), logged on startup mismatch.
        t.describe_table = lambda TableName: {
            'Table': {'ProvisionedThroughput': {'ReadCapacityUnits': 120, 'WriteCapacityUnits': 100}}
        }
        self.assertEqual(q.read_table_units(), 100.0)
        self.assertEqual(q.refresh_table_units(log=sink), 100.0)
        self.assertEqual(q.table_units, 100.0)
        self.assertAlmostEqual(q.budget.rate['w'], 80.0)
        self.assertAlmostEqual(q.budget.rate['r'], 80.0)
        self.assertEqual(len(logs), 1)
        self.assertIn('actual=100', logs[0])

        # Unchanged -> no extra log line.
        self.assertEqual(q.refresh_table_units(log=sink), 100.0)
        self.assertEqual(len(logs), 1)

        # Above 500 -> capped at 500 and logged.
        t.describe_table = lambda TableName: {
            'Table': {'ProvisionedThroughput': {'ReadCapacityUnits': 600, 'WriteCapacityUnits': 600}}
        }
        self.assertEqual(q.read_table_units(), 600.0)
        self.assertEqual(q.refresh_table_units(log=sink), 500.0)
        self.assertEqual(q.table_units, 500.0)
        self.assertAlmostEqual(q.budget.rate['w'], 400.0)
        self.assertEqual(len(logs), 2)
        self.assertIn('capped from 600 at 500', logs[1])

        # Error -> returns None, keeps last live value.
        def boom(TableName):
            raise RuntimeError('describe failed')
        t.describe_table = boom
        self.assertIsNone(q.read_table_units())
        self.assertIsNone(q.refresh_table_units(log=sink))
        self.assertEqual(q.table_units, 500.0)

    def test_sample_ddb_telemetry_includes_pacing_pressure(self):
        t = FakeTable()
        q, clock = make_queue(t, units_per_s=20, table_units=25)
        # Simulate a 10 s window: 200 WCU used, 12 s write pacing at rate 20 -> (200+240)/10 = 44.0
        q.budget.used['w'] = 200.0
        q.budget.used['r'] = 50.0
        q.budget.waited_s = 12.0
        q.budget.waited_by_kind['w'] = 12.0
        q.store.counters['sdk_retried'] = 3
        clock.sleep(10.0)
        tel = q.sample_ddb_telemetry()
        self.assertEqual(tel, {
            'actual': 25,
            'max': 500,
            'wanted_s': 44.0,
            'paced_s': 12.0,
            'sdk_retried': 3,
        })
        self.assertEqual(q.last_ddb_deltas['wcu_used'], 200.0)
        self.assertEqual(q.last_ddb_deltas['rcu_used'], 50.0)
        # Next empty 10 s window resets deltas to 0.
        clock.sleep(10.0)
        tel2 = q.sample_ddb_telemetry()
        self.assertEqual(tel2['wanted_s'], 0.0)
        self.assertEqual(tel2['paced_s'], 0.0)
        self.assertEqual(tel2['sdk_retried'], 0)


class StateMachineRegressions(unittest.TestCase):
    """Regressions for Issue 5 (SM-BUG-18, SM-BUG-20, SM-BUG-21, SM-BUG-22)."""

    def test_renew_cannot_resurrect_released_lease(self):
        import copy
        t = FakeTable()
        q, clock = make_queue(t)
        q.seed_cell(CELL, ident(), [ROOT_A])
        lease, why = q.try_claim_piece(CELL, ps.pid_of(ROOT_A), ROOT_A)
        self.assertEqual(why, 'won')
        # Simulate LeaseKeeper holding a stale snapshot of lease (lost=False) while main releases it.
        stale = copy.copy(lease)
        self.assertTrue(q.release(lease))
        self.assertFalse(q.renew(stale))
        # Expiry in DynamoDB stays 0 (never resurrected).
        item = t.items[(q._pk_cell(CELL), f'lease/{lease.pid}')]
        self.assertEqual(int(item['x']['N']), 0)

    def test_seed_cell_returns_already_done_when_done_json_exists(self):
        t = FakeTable()
        q, clock = make_queue(t)
        q.finish_assemble('B_13_d0_L7', None, {'qcache_hit': True, 'Q_count': 0})
        self.assertEqual(q.seed_cell('B_13_d0_L7', ident(), [ROOT_A]), 'already_done')
        self.assertIsNone(q.get_roots('B_13_d0_L7'))

    def test_scan_does_not_hide_sealed_lease_via_mine(self):
        t = FakeTable()
        q, clock = make_queue(t, owner='n1')
        q2, _ = make_queue(t, owner='n2', clock=clock)
        q.seed_cell(CELL, ident(), [ROOT_A])
        pid = ps.pid_of(ROOT_A)
        lease, _ = q.try_claim_piece(CELL, pid, ROOT_A)
        # Lease expires; n2 takes over, commits, and seals it.
        clock.sleep(q.lease_ms / 1000.0 + q.skew_ms / 1000.0 + 5)
        l2, _ = q2.try_claim_piece(CELL, pid, ROOT_A)
        q2.commit_piece(l2, kind='done', identity=ident(), split_depth=3, Q_count=0, survivors=0)
        # Even if (cell, pid) lingered in n1._mine, scan() must preserve sealed=True.
        v = q.scan(CELL, force=True)
        self.assertTrue(v['leases'][pid]['sealed'])

    def test_split_client_parallel_query_preserves_urgent_bypass(self):
        import piece_table_split as pts
        t0, t1 = FakeTable(), FakeTable()
        _, clock = make_queue(t0)
        b0 = BudgetedClient(t0, 1.0, 1.0, mono=clock, sleep=clock.sleep)
        b1 = BudgetedClient(t1, 1.0, 1.0, mono=clock, sleep=clock.sleep)
        # Put both budgets deeply in read debt.
        b0._tokens['r'] = -100.0
        b1._tokens['r'] = -100.0
        sc = pts.SplitClient([b0, b1], ['t0', 't1'], parallel_query=True)
        mb = pts.MultiBudget([b0, b1])
        try:
            with mb.urgent():
                sc.query(KeyConditionExpression='pk = :p',
                         ExpressionAttributeValues={':p': {'S': 'pieces/x'}})
            self.assertEqual(mb.waited_s, 0.0)
        finally:
            sc.close()


if __name__ == '__main__':
    unittest.main()
