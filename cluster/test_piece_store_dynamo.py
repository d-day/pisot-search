"""Tests for cluster/piece_store_dynamo.py against an in-memory fake of the
low-level DynamoDB client (put_item, get_item, query).  No network, no botocore.

The fake insists on what the real table needs: put_item carries
ConditionExpression='attribute_not_exists(pk)', every read asks for
ConsistentRead=True, and query pages with LastEvaluatedKey.  It can answer
throttling, 5xx, access denied, a missing table, time out, and lose the reply
of a write that landed.

The scenarios of test_piece_store.py are bound to its S3 fake (they poke at
bucket keys), so they are mirrored here on the DynamoDB fake, reusing that
file's helpers (ident, gz, done_rec, split_rec, partial_rec, CELL, ROOT_*).

Run:  python3 -m unittest cluster.test_piece_store_dynamo -v
"""
import gzip, json, os, sys, threading, time, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import piece_store as ps  # noqa: E402
import piece_store_dynamo as pd  # noqa: E402
from piece_store import S3Transient, pid_of  # noqa: E402
from piece_store_dynamo import DynamoPermanent, DynamoPieceStore  # noqa: E402
from test_piece_store import (CELL, ROOT_A, ROOT_B, KID_A1, KID_A2, FakeClientError,  # noqa: E402
                              done_rec, done_rec2, gz, ident, partial_rec, split_rec)

THROTTLE = ('ProvisionedThroughputExceededException', 400)


class FakeDynamo:
    """Just enough of botocore's dynamodb client.  latency: seconds every
    call takes (a network round trip), 0 by default."""
    def __init__(self, page=2, latency=0.0):
        self.items = {}               # (pk, sk) -> bytes
        self.page = page
        self.latency = latency
        self.put_script = []          # per put_item: step or None
        self.get_script = []          # per get_item
        self.query_script = []        # per query
        self.get_fail_all = False
        self.puts = []                # (pk, sk) of every put_item call
        self.gets = []
        self.queries = []
        self.lock = threading.Lock()

    def _next(self, script):
        """The next scripted step, or None; safe when several threads call."""
        with self.lock:
            return script.pop(0) if script else None

    def _wait(self):
        if self.latency:
            time.sleep(self.latency)

    @staticmethod
    def _raise(step):
        if step == 'timeout':
            raise TimeoutError('timed out')
        if step == 'throttle':
            raise FakeClientError('ProvisionedThroughputExceededException', 400)
        if step == 'throttle2':
            raise FakeClientError('ThrottlingException', 400)
        if step == '5xx':
            raise FakeClientError('InternalServerError', 500)
        if step == 'denied':
            raise FakeClientError('AccessDeniedException', 400)
        if step == 'notable':
            raise FakeClientError('ResourceNotFoundException', 400)
        if step == 'validation':
            raise FakeClientError('ValidationException', 400)

    def put_item(self, TableName, Item, ConditionExpression=None, **kw):
        assert ConditionExpression == 'attribute_not_exists(pk)', ConditionExpression
        assert TableName == 'pisot-pieces'
        self._wait()
        key = (Item['pk']['S'], Item['sk']['S'])
        self.puts.append(key)
        step = self._next(self.put_script)
        if step != 'lost':
            self._raise(step)
        with self.lock:
            if key in self.items:
                raise FakeClientError('ConditionalCheckFailedException', 400)
            self.items[key] = bytes(Item['b']['B'])
        if step == 'lost':
            raise TimeoutError('reply lost after the write landed')
        return {}

    def get_item(self, TableName, Key, ConsistentRead=None, **kw):
        assert ConsistentRead is True, 'reads must be strongly consistent'
        self._wait()
        key = (Key['pk']['S'], Key['sk']['S'])
        self.gets.append(key)
        if self.get_fail_all:
            raise TimeoutError('read timed out')
        step = self._next(self.get_script)
        self._raise(step)
        if key not in self.items:
            return {}                 # DynamoDB: no 'Item' key at all
        return {'Item': {'pk': {'S': key[0]}, 'sk': {'S': key[1]},
                         'b': {'B': self.items[key]}}}

    def query(self, TableName, KeyConditionExpression, ExpressionAttributeValues,
              ConsistentRead=None, ExclusiveStartKey=None, **kw):
        assert ConsistentRead is True
        self._wait()
        self.queries.append(KeyConditionExpression)
        step = self._next(self.query_script)
        self._raise(step)
        pk = ExpressionAttributeValues[':p']['S']
        pre = ExpressionAttributeValues.get(':s', {}).get('S', '')
        if ':s' in ExpressionAttributeValues:
            assert 'begins_with' in KeyConditionExpression
        keys = sorted(k for k in self.items if k[0] == pk and k[1].startswith(pre))
        if ExclusiveStartKey:
            after = (ExclusiveStartKey['pk']['S'], ExclusiveStartKey['sk']['S'])
            keys = [k for k in keys if k > after]
        chunk = keys[:self.page]
        r = {'Items': [{'pk': {'S': a}, 'sk': {'S': b}} for a, b in chunk]}
        if len(keys) > self.page:
            r['LastEvaluatedKey'] = {'pk': {'S': chunk[-1][0]}, 'sk': {'S': chunk[-1][1]}}
        return r


def store(fake=None, **kw):
    f = fake or FakeDynamo()
    kw.setdefault('backoff', 0)
    return DynamoPieceStore(client=f, host='h1', **kw), f


def okey(pid, cell=CELL):
    return (f'pieces/{cell}', f'out/{pid}.json')


# ---------------------------------------------------------------------------
class Construction(unittest.TestCase):
    def test_imports_and_builds_without_botocore(self):
        s, _ = store()
        self.assertEqual((s.table, s.region), ('pisot-pieces', 'us-east-1'))

    def test_env_and_args(self):
        with mock.patch.dict(os.environ, {'PISOT_PIECES_TABLE': 't-env',
                                          'PISOT_PIECES_REGION': 'eu-west-1'}):
            s, _ = store()
            self.assertEqual((s.table, s.region), ('t-env', 'eu-west-1'))
            s = DynamoPieceStore(table='t-arg', region='us-west-2', client=FakeDynamo())
            self.assertEqual((s.table, s.region), ('t-arg', 'us-west-2'))

    def test_total_sends_is_a_setting_and_the_default_is_unchanged(self):
        """Standard retry mode.  Default: botocore's legacy `max_attempts: 3` (3 retries, up to 4 sends,
        as before).  total_sends=1 asks for `total_max_attempts: 1`, which is one send."""
        import types
        seen = {}

        class FakeConfig:
            def __init__(self, **kw):
                seen.update(kw)
        fake_session = types.SimpleNamespace(create_client=lambda *a, **kw: FakeDynamo())
        mods = {'botocore': types.ModuleType('botocore'),
                'botocore.session': types.SimpleNamespace(get_session=lambda: fake_session),
                'botocore.config': types.SimpleNamespace(Config=FakeConfig)}
        mods['botocore'].session = mods['botocore.session']
        mods['botocore'].config = mods['botocore.config']
        with mock.patch.dict(sys.modules, mods):
            DynamoPieceStore()
            self.assertEqual(seen['retries'], {'mode': 'standard', 'max_attempts': 3})
            DynamoPieceStore(total_sends=1)
            self.assertEqual(seen['retries'], {'mode': 'standard', 'total_max_attempts': 1})

    def test_with_real_botocore_total_sends_decides_how_many_sends_a_call_makes(self):
        """Counts real sends against a local server that always answers 500 (a retryable error):
        1 for total_sends=1 and 2 for 2; the default is unchanged (4).  Skipped without botocore."""
        try:
            import botocore.session
        except ImportError:
            self.skipTest('botocore is not installed')
        import http.server
        hits = [0]

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                hits[0] += 1
                self.rfile.read(int(self.headers.get('Content-Length', 0)))
                body = b'{"__type":"com.amazonaws.dynamodb.v20120810#InternalServerError","message":"x"}'
                self.send_response(500)
                self.send_header('Content-Type', 'application/x-amz-json-1.0')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        env = {'AWS_ACCESS_KEY_ID': 'x', 'AWS_SECRET_ACCESS_KEY': 'x', 'AWS_EC2_METADATA_DISABLED': 'true',
               'AWS_CONFIG_FILE': os.devnull, 'AWS_SHARED_CREDENTIALS_FILE': os.devnull}
        sends = {}
        for want, kw in ((4, {}), (1, {'total_sends': 1}), (2, {'total_sends': 2})):
            with mock.patch.dict(os.environ, env):
                for k in ('AWS_MAX_ATTEMPTS', 'AWS_RETRY_MODE', 'AWS_PROFILE'):
                    os.environ.pop(k, None)
                s = DynamoPieceStore(table='t', region='us-east-1', backoff=0, **kw)
                # the store's own client config (retries included), pointed at the local server
                c = botocore.session.get_session().create_client(
                    'dynamodb', region_name='us-east-1', config=s.ddb.meta.config,
                    endpoint_url=f'http://127.0.0.1:{srv.server_port}')
                hits[0] = 0
                with self.assertRaises(Exception):
                    c.put_item(TableName='t', Item={'pk': {'S': 'a'}})
                sends[want] = hits[0]
        self.assertEqual(sends, {4: 4, 1: 1, 2: 2})

    def test_key_mapping(self):
        self.assertEqual(pd.split_name(f'pieces/{CELL}/out/ab.json'), (f'pieces/{CELL}', 'out/ab.json'))
        self.assertEqual(pd.split_name(f'pieces/{CELL}/roots.json'), (f'pieces/{CELL}', 'roots.json'))
        self.assertEqual(pd.split_name(f'pieces/{CELL}/data/p/a/q.txt.gz'),
                         (f'pieces/{CELL}', 'data/p/a/q.txt.gz'))
        self.assertEqual(pd.split_name('x.json'), ('_', 'x.json'))
        for bad in ('', 'a/', 'a//b'):
            with self.assertRaises(ValueError):
                pd.split_name(bad)

    def test_one_partition_per_cell(self):
        s, f = store()
        s.put_roots(CELL, ident(), [ROOT_A])
        s.publish_open(CELL, ROOT_A)
        s.put_roots('B_13_d0_L7', ident(), [ROOT_A])
        self.assertEqual({k[0] for k in f.items if CELL in k[0]}, {f'pieces/{CELL}'})
        self.assertIn(('pieces/B_13_d0_L7', 'roots.json'), f.items)


class Outcomes(unittest.TestCase):
    def setUp(self):
        self.s, self.f = store()

    def test_outcomes(self):
        s, f = self.s, self.f
        self.assertEqual(s.put_if_absent('x.json', b'1'), 'written')
        self.assertEqual(s.put_if_absent('x.json', b'2'), 'exists')
        self.assertEqual(f.items[('_', 'x.json')], b'1')            # never overwritten
        f.put_script = ['throttle']
        self.assertEqual(s.put_if_absent('y.json', b'1'), 'conflict')
        f.put_script = ['timeout']
        self.assertEqual(s.put_if_absent('y.json', b'1'), 'unknown')
        f.put_script = ['5xx']
        self.assertEqual(s.put_if_absent('y.json', b'1'), 'unknown')
        f.put_script = ['lost']
        self.assertEqual(s.put_if_absent('y.json', b'1'), 'unknown')
        self.assertIn(('_', 'y.json'), f.items)

    def test_permanent_errors_raise_at_once(self):
        for step in ('denied', 'notable', 'validation'):
            s, f = store()
            f.put_script = [step]
            with self.assertRaises(DynamoPermanent):
                s.put_if_absent('z.json', b'1')
            s, f = store()
            f.put_script = [step]
            with self.assertRaises(S3Transient):            # still an S3Transient
                s.put_roots(CELL, ident(), [ROOT_A])
            self.assertEqual(len(f.puts), 1)                # not retried
            self.assertEqual(f.items, {})

    def test_classify(self):
        c = pd.classify_dynamo_error
        self.assertEqual(c(FakeClientError('ConditionalCheckFailedException', 400)), 'exists')
        for code in ('ProvisionedThroughputExceededException', 'ThrottlingException',
                     'RequestLimitExceeded'):
            self.assertEqual(c(FakeClientError(code, 400)), 'throttled')
        self.assertEqual(c(FakeClientError('InternalServerError', 500)), 'transient')
        self.assertEqual(c(FakeClientError('Whatever', 503)), 'transient')
        for code in ('AccessDeniedException', 'ResourceNotFoundException',
                     'ValidationException', 'UnrecognizedClientException'):
            self.assertEqual(c(FakeClientError(code, 400)), 'permanent')
        self.assertEqual(c(TimeoutError()), 'transient')
        self.assertEqual(c(ConnectionError()), 'transient')

        class ParamValidationError(Exception):
            pass
        self.assertEqual(c(ParamValidationError()), 'permanent')
        for name in ('NoCredentialsError', 'PartialCredentialsError', 'NoRegionError'):
            self.assertEqual(c(type(name, (Exception,), {})()), 'permanent', name)

    def test_race_one_winner(self):
        results, barrier = [], threading.Barrier(8)

        def run(n):
            s, _ = store(self.f)
            barrier.wait()
            results.append(s.put_if_absent('race.json', f'v{n}'.encode()))
        ts = [threading.Thread(target=run, args=(n,)) for n in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sorted(results), ['exists'] * 7 + ['written'])
        winner = self.f.items[('_', 'race.json')]
        self.assertTrue(winner.startswith(b'v'))


class Reads(unittest.TestCase):
    def setUp(self):
        self.s, self.f = store()

    def test_absent_is_none(self):
        self.assertIsNone(self.s.get_roots(CELL))
        self.assertFalse(self.s.cell_has_roots(CELL))
        self.assertIsNone(self.s.get_out(CELL, '0' * 16))
        self.assertTrue(self.f.gets)                       # asserted ConsistentRead inside

    def test_unreadable_raises_never_absent(self):
        self.f.get_fail_all = True
        with self.assertRaises(S3Transient):
            self.s.get_roots(CELL)
        with self.assertRaises(S3Transient):
            self.s.cell_has_roots(CELL)
        with self.assertRaises(S3Transient):
            self.s.get_out(CELL, '0' * 16)
        self.assertEqual(len(self.f.gets), 3 * self.s.retries)   # bounded retries

    def test_access_denied_and_missing_table_are_not_absent(self):
        for step in ('denied', 'notable', 'validation'):
            s, f = store()
            f.get_script = [step]
            with self.assertRaises(DynamoPermanent):
                s.get_roots(CELL)
            self.assertEqual(len(f.gets), 1)                 # no pointless retries

    def test_5xx_and_throttle_are_retried(self):
        self.s.put_roots(CELL, ident(), [ROOT_A])
        self.f.get_script = ['throttle', '5xx', 'timeout']
        self.assertIsNotNone(self.s.get_roots(CELL))
        self.assertEqual(self.s.counters['read_transient'], 3)

    def test_retry_exhaustion(self):
        self.s.put_roots(CELL, ident(), [ROOT_A])
        s2, _ = store(self.f, retries=3)
        self.f.get_script = ['throttle'] * 3
        with self.assertRaises(S3Transient):
            s2.get_roots(CELL)
        self.f.get_script = ['throttle'] * 2             # one try short of exhaustion
        self.assertIsNotNone(s2.get_roots(CELL))

    def test_item_without_payload_raises(self):
        self.f.items[(f'pieces/{CELL}', 'roots.json')] = b'x'
        orig = self.f.get_item

        def odd(**kw):
            r = orig(**kw)
            r['Item'].pop('b')
            return r
        self.f.get_item = odd
        with self.assertRaises(S3Transient):
            self.s.get_roots(CELL)

    def test_not_json_is_valueerror(self):
        self.f.items[(f'pieces/{CELL}', 'roots.json')] = b'not json'
        with self.assertRaises(ValueError):
            self.s.get_roots(CELL)


class Listing(unittest.TestCase):
    def setUp(self):
        self.s, self.f = store()                          # page size 2
        for i in range(5):
            self.f.items[(f'pieces/{CELL}', f'out/{i:016x}.json')] = b'{}'
        self.f.items[(f'pieces/{CELL}', f'open/{9:016x}.json')] = b'{}'
        self.f.items[(f'pieces/{CELL}', 'roots.json')] = b'{}'
        self.f.items[(f'pieces/{CELL}2', f'out/{7:016x}.json')] = b'{}'     # other cell
        self.f.items[('_', 'out/x.json')] = b'{}'
        self.f.items[(f'pieces/{CELL}', f'outx/{3:016x}.json')] = b'{}'   # sibling prefix
        self.f.items[(f'pieces/{CELL}', 'out.json')] = b'{}'               # sibling name

    def test_paginates_and_stays_in_its_prefix(self):
        names = self.s.list_names(f'pieces/{CELL}/out')
        self.assertEqual(names, [f'pieces/{CELL}/out/{i:016x}.json' for i in range(5)])
        self.assertEqual(len(self.f.queries), 3)          # 5 items, 2 per page
        self.assertTrue(all('begins_with' in q for q in self.f.queries))
        self.assertEqual(self.s.list_names(f'pieces/{CELL}/out/'), names)
        self.assertEqual(len(self.s.list_names(f'pieces/{CELL}')), 9)    # whole cell
        self.assertEqual(self.s.list_names(f'pieces/{CELL}/open'), [f'pieces/{CELL}/open/{9:016x}.json'])
        self.assertEqual(self.s.list_names(f'pieces/{CELL}/nothing'), [])

    def test_other_names(self):
        self.assertEqual(self.s.list_names('out'), ['out/x.json'])
        with self.assertRaises(ValueError):
            self.s.list_names('pieces')

    def test_page_retried_and_failure_never_partial(self):
        self.f.query_script = [None, 'throttle', '5xx']       # page 1 ok, page 2 flaky
        self.assertEqual(len(self.s.list_names(f'pieces/{CELL}/out')), 5)
        s, f = store(self.f, retries=2)
        f.query_script = [None, 'throttle', 'throttle']       # page 2 never works
        with self.assertRaises(S3Transient):
            s.list_names(f'pieces/{CELL}/out')
        f.query_script = ['denied']
        with self.assertRaises(DynamoPermanent):
            s.list_names(f'pieces/{CELL}/out')

    def test_list_out_reads_every_record_strictly(self):
        s, f = store()
        specs = [[[i, i], [1, None], [1, None]] for i in range(1, 6)]
        s.put_roots(CELL, ident(), specs)
        for sp in specs:
            self.assertEqual(s.commit_out(CELL, done_rec(s, sp))[0], 'committed')
        outs = s.list_out(CELL)
        self.assertEqual(sorted(outs), sorted(pid_of(sp) for sp in specs))
        bad = okey(pid_of(specs[3]))
        orig = f.get_item

        def deny(**kw):
            if (kw['Key']['pk']['S'], kw['Key']['sk']['S']) == bad:
                raise TimeoutError('x')
            return orig(**kw)
        f.get_item = deny
        with self.assertRaises(S3Transient):
            s.list_out(CELL)

    def test_listed_but_absent_raises(self):
        s, f = store()
        orig = f.query

        def ghost(**kw):
            r = orig(**kw)
            r['Items'].append({'pk': {'S': f'pieces/{CELL}'}, 'sk': {'S': f'out/{0xdead:016x}.json'}})
            return r
        f.query = ghost
        with self.assertRaisesRegex(S3Transient, 'listed but reads as absent'):
            s.list_out(CELL)


class Roots(unittest.TestCase):
    def setUp(self):
        self.s, self.f = store()

    def test_created_then_same_then_different(self):
        self.assertEqual(self.s.put_roots(CELL, ident(), [ROOT_A, ROOT_B]), 'created')
        self.assertEqual(self.s.put_roots(CELL, ident(), [ROOT_A, ROOT_B]), 'exists_same')
        self.assertEqual(self.s.put_roots(CELL, ident(split_depth=3), [ROOT_A, ROOT_B]),
                         'exists_different')
        self.assertEqual(self.s.put_roots(CELL, ident(), [ROOT_B, ROOT_A]), 'exists_different')
        rec = self.s.get_roots(CELL)
        self.assertEqual([r['spec'] for r in rec['roots']], [ROOT_A, ROOT_B])
        self.assertTrue(self.s.cell_has_roots(CELL))

    def test_lost_reply_reads_back(self):
        self.f.put_script = ['lost']
        self.assertEqual(self.s.put_roots(CELL, ident(), [ROOT_A]), 'exists_same')
        self.f.put_script = ['timeout']
        self.assertEqual(self.s.put_roots('B_13_d0_L7', ident(), [ROOT_A]), 'created')

    def test_unreadable_after_unknown_raises(self):
        self.f.put_script = ['timeout']
        self.f.get_fail_all = True
        with self.assertRaises(S3Transient):
            self.s.put_roots(CELL, ident(), [ROOT_A])

    def test_throttled_then_success(self):
        self.f.put_script = ['throttle', 'throttle2']
        self.assertEqual(self.s.put_roots(CELL, ident(), [ROOT_A]), 'created')
        self.assertEqual(len(self.f.puts), 3)
        self.assertEqual(self.s.counters['throttled'], 2)

    def test_throttle_exhaustion_raises_and_writes_nothing(self):
        self.f.put_script = ['throttle'] * 50
        with self.assertRaises(S3Transient):
            self.s.put_roots(CELL, ident(), [ROOT_A])
        self.assertEqual(len(self.f.puts), self.s.retries)   # bounded
        self.assertEqual(self.f.items, {})

    def test_5xx_then_success(self):
        self.f.put_script = ['5xx', '5xx']
        self.assertEqual(self.s.put_roots(CELL, ident(), [ROOT_A]), 'created')


class Commit(unittest.TestCase):
    def setUp(self):
        self.s, self.f = store()
        self.s2, _ = store(self.f)
        self.assertEqual(self.s.put_roots(CELL, ident(), [ROOT_A, ROOT_B]), 'created')
        self.s.get_roots(CELL)
        self.s2.get_roots(CELL)
        self.okey = okey(pid_of(ROOT_A))

    def test_identity_must_match_roots(self):
        self.assertEqual(self.s.commit_out(CELL, done_rec(self.s, ROOT_B))[0], 'committed')
        for other in (ident(code_id='other-build'), ident(split_depth=3),
                      ident(research=['CUT=1']), ident(caps='large')):
            r = done_rec(self.s, ROOT_A, identity=other)
            n = len(self.f.puts)
            with self.assertRaisesRegex(ValueError, 'identity differs from roots.json'):
                self.s.commit_out(CELL, r)
            self.assertEqual(len(self.f.puts), n)
            self.assertNotIn(self.okey, self.f.items)

    def test_absent_roots_refused(self):
        s, f = store()
        r = done_rec(s, ROOT_A)
        n = len(f.puts)
        with self.assertRaisesRegex(ValueError, 'roots must be created'):
            s.commit_out(CELL, r)
        self.assertEqual(len(f.puts), n)

    def test_unreadable_roots_raises(self):
        s, _ = store(self.f)
        r = done_rec(s, ROOT_A)
        n = len(self.f.puts)
        self.f.get_fail_all = True
        with self.assertRaises(S3Transient):
            s.commit_out(CELL, r)
        self.assertEqual(len(self.f.puts), n)

    def test_exists_yet_absent_raises(self):
        class Phantom(FakeDynamo):
            def put_item(self, **kw):
                if kw['Item']['sk']['S'].startswith('out/'):
                    self.puts.append((kw['Item']['pk']['S'], kw['Item']['sk']['S']))
                    raise FakeClientError('ConditionalCheckFailedException', 400)
                return super().put_item(**kw)
        s, f = store(Phantom())
        s.put_roots(CELL, ident(), [ROOT_A])
        r = done_rec(s, ROOT_A)
        with self.assertRaisesRegex(S3Transient, 'reads as absent'):
            s.commit_out(CELL, r)
        self.assertEqual(f.puts.count(self.okey), 1)

    def test_conflicts_then_theirs_is_exists(self):
        theirs = done_rec(self.s2, ROOT_A, q='Q7\n')
        self.assertEqual(self.s2.commit_out(CELL, theirs)[0], 'committed')
        ours = done_rec(self.s, ROOT_A)
        self.f.put_script = ['throttle'] * self.s.retries
        self.assertEqual(self.s.commit_out(CELL, ours), ('exists', theirs))

    def test_invalid_existing_record_raises(self):
        ours = done_rec(self.s, ROOT_A)
        self.f.items[self.okey] = b'{"kind": "done", "junk": true}'
        with self.assertRaisesRegex(S3Transient, 'not a valid out record'):
            self.s.commit_out(CELL, ours)
        self.f.items[self.okey] = b'not json'
        with self.assertRaisesRegex(S3Transient, 'not a valid out record'):
            self.s.commit_out(CELL, ours)

    def test_race_one_wins(self):
        r1 = done_rec(self.s, ROOT_A, q='Q1\n')
        r2 = done_rec(self.s2, ROOT_A, q='Q1\nQ2\n')
        self.assertEqual(self.s.commit_out(CELL, r1), ('committed', r1))
        res, existing = self.s2.commit_out(CELL, r2)
        self.assertEqual((res, existing), ('exists', r1))
        for d in r2['data']:                                  # loser's data stays, unreferenced
            self.assertIn(pd.split_name(d['key']), self.f.items)
        self.assertEqual(self.s.get_out(CELL, pid_of(ROOT_A)), r1)

    def test_threaded_race_exactly_one_committed(self):
        recs = [done_rec(self.s, ROOT_A, q=f'Q{i}\n') for i in range(6)]
        stores = [store(self.f)[0] for _ in recs]
        for st in stores:
            st.get_roots(CELL)
        out, barrier = [], threading.Barrier(len(recs))

        def run(st, r):
            barrier.wait()
            out.append(st.commit_out(CELL, r))
        ts = [threading.Thread(target=run, args=(st, r)) for st, r in zip(stores, recs)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        won = [o for o in out if o[0] == 'committed']
        self.assertEqual(len(won), 1)
        for o in out:                                        # all agree on the winner
            self.assertEqual(o[1], won[0][1])

    def test_lost_reply_ours(self):
        r = done_rec(self.s, ROOT_A)
        self.f.put_script = ['lost']
        self.assertEqual(self.s.commit_out(CELL, r), ('committed', r))
        self.assertGreaterEqual(self.s.counters['readback'], 1)

    def test_lost_reply_theirs(self):
        theirs = done_rec(self.s2, ROOT_A, q='Q7\n')
        self.s2.commit_out(CELL, theirs)
        ours = done_rec(self.s, ROOT_A)
        self.f.put_script = ['timeout']
        self.assertEqual(self.s.commit_out(CELL, ours), ('exists', theirs))

    def test_timeout_then_retry_commits(self):
        r = done_rec(self.s, ROOT_A)
        self.f.put_script = ['timeout']
        self.assertEqual(self.s.commit_out(CELL, r), ('committed', r))

    def test_unreadable_after_unknown_raises(self):
        r = done_rec(self.s, ROOT_A)
        self.f.put_script = ['timeout']
        self.f.get_fail_all = True
        with self.assertRaises(S3Transient):
            self.s.commit_out(CELL, r)
        self.assertIn(self.okey, self.f.puts)

    def test_never_settles_raises(self):
        r = done_rec(self.s, ROOT_A)
        self.f.put_script = ['timeout'] * 20
        with self.assertRaises(S3Transient):
            self.s.commit_out(CELL, r)
        self.assertNotIn(self.okey, self.f.items)

    def test_access_denied_on_commit_raises(self):
        r = done_rec(self.s, ROOT_A)
        self.f.put_script = ['denied']
        with self.assertRaises(DynamoPermanent):
            self.s.commit_out(CELL, r)
        self.assertNotIn(self.okey, self.f.items)

    def test_validates_first(self):
        r = dict(done_rec(self.s, ROOT_A), kind='nope')
        n = len(self.f.puts)
        with self.assertRaises(ValueError):
            self.s.commit_out(CELL, r)
        self.assertEqual(len(self.f.puts), n)
        with self.assertRaisesRegex(ValueError, 'cell'):
            self.s.commit_out('B_13_d0_L7', done_rec(self.s, ROOT_B))


class Data(unittest.TestCase):
    def setUp(self):
        self.s, self.f = store()

    def test_roundtrip_and_entry(self):
        att = ps.new_attempt()
        e = self.s.put_data(CELL, pid_of(ROOT_A), att, 'q.txt.gz', gz('a\nb\nc\n'))
        self.assertEqual(e['lines'], 3)
        self.assertEqual(gzip.decompress(self.s.get_data(CELL, e)), b'a\nb\nc\n')
        self.assertEqual(self.f.items[(f'pieces/{CELL}', f'data/{pid_of(ROOT_A)}/{att}/q.txt.gz')],
                         gz('a\nb\nc\n'))

    def test_binary_bytes_survive(self):
        blob = bytes(range(256)) * 4
        self.assertEqual(self.s.put_if_absent('bin', blob, 'application/octet-stream'), 'written')
        self.assertEqual(self.s.get_bytes('bin'), blob)

    def test_sha_mismatch_missing_and_foreign(self):
        e = self.s.put_data(CELL, pid_of(ROOT_A), ps.new_attempt(), 'q.txt.gz', gz('a\n'))
        k = pd.split_name(e['key'])
        self.f.items[k] = gz('tampered\n')
        with self.assertRaisesRegex(ValueError, 'sha256'):
            self.s.get_data(CELL, e)
        del self.f.items[k]
        with self.assertRaisesRegex(ValueError, 'missing'):
            self.s.get_data(CELL, e)
        with self.assertRaisesRegex(ValueError, 'not a data file'):
            self.s.get_data('B_13_d0_L7', e)

    def test_never_overwritten(self):
        att = ps.new_attempt()
        self.s.put_data(CELL, pid_of(ROOT_A), att, 'q.txt.gz', gz('a\n'))
        self.s.put_data(CELL, pid_of(ROOT_A), att, 'q.txt.gz', gz('a\n'))
        with self.assertRaisesRegex(ValueError, 'different bytes'):
            self.s.put_data(CELL, pid_of(ROOT_A), att, 'q.txt.gz', gz('b\n'))

    def test_lost_reply_reads_back(self):
        self.f.put_script = ['lost']
        e = self.s.put_data(CELL, pid_of(ROOT_A), ps.new_attempt(), 'q.txt.gz', gz('a\n'))
        self.assertEqual(self.s.get_data(CELL, e), gz('a\n'))

    def test_size_limit(self):
        self.assertEqual(pd.MAX_ITEM_BYTES, 400 * 1024)      # DynamoDB's item limit
        pk, sk = pd.split_name(ps.roots_name(CELL))
        room = pd.MAX_ITEM_BYTES - pd.item_bytes(pk, sk, b'')
        self.assertEqual(self.s.put_if_absent(ps.roots_name(CELL), b'x' * room), 'written')
        with self.assertRaisesRegex(ValueError, 'does not fit'):
            self.s.put_if_absent('pieces/B_13_d0_L7/roots.json', b'x' * (room + 1))
        with self.assertRaisesRegex(ValueError, 'does not fit'):
            self.s.put_data(CELL, pid_of(ROOT_A), ps.new_attempt(), 'q.txt.gz',
                            gzip.compress(os.urandom(450 * 1024)))
        self.assertEqual(len(self.f.puts), 1)                # the big ones never left

    def test_size_error_is_its_own_valueerror(self):
        with self.assertRaises(pd.ItemTooLarge) as cm:
            self.s.put_data(CELL, pid_of(ROOT_A), ps.new_attempt(), 'q.txt.gz',
                            gzip.compress(os.urandom(450 * 1024)))
        self.assertIsInstance(cm.exception, ValueError)
        self.assertGreater(cm.exception.size, pd.MAX_ITEM_BYTES)
        self.assertEqual(self.f.puts, [])

    def test_bad_names_refused(self):
        with self.assertRaises(ValueError):
            self.s.put_data(CELL, pid_of(ROOT_A), ps.new_attempt(), 'other.gz', gz(''))
        with self.assertRaises(ValueError):
            self.s.put_data(CELL, pid_of(ROOT_A), 'ABC', 'q.txt.gz', gz(''))


class OpenAndAssemble(unittest.TestCase):
    def setUp(self):
        self.s, self.f = store()

    def test_publish_open_idempotent(self):
        p = self.s.publish_open(CELL, ROOT_A)
        self.assertEqual(p, pid_of(ROOT_A))
        self.assertEqual(self.s.publish_open(CELL, ROOT_A, parent=None), p)
        self.s.publish_open(CELL, KID_A1, parent=p)
        opens = self.s.list_open(CELL)
        self.assertEqual(sorted(opens), sorted([p, pid_of(KID_A1)]))
        self.assertEqual(opens[pid_of(KID_A1)]['parent'], p)

    def test_assemble(self):
        with self.assertRaisesRegex(ValueError, 'no roots'):
            self.s.assemble(CELL)
        self.s.put_roots(CELL, ident(), [ROOT_A, ROOT_B])
        self.s.commit_out(CELL, split_rec(ROOT_A, [KID_A1, KID_A2]))
        self.s.commit_out(CELL, done_rec(self.s, KID_A1))
        self.s.commit_out(CELL, done_rec(self.s, ROOT_B))
        cov, roots, outs = self.s.assemble(CELL)
        self.assertEqual(cov.missing, [pid_of(KID_A2)])
        self.s.commit_out(CELL, done_rec(self.s, KID_A2))
        cov, roots, outs = self.s.assemble(CELL)
        self.assertTrue(cov.complete, cov.problems())
        for ref in cov.data_refs:
            self.s.get_data(CELL, ref)

    def test_partial_record_roundtrip(self):
        self.s.put_roots(CELL, ident(), [ROOT_A])
        rec = partial_rec(self.s, ROOT_A, [3, 2], [KID_A1])
        self.assertEqual(self.s.commit_out(CELL, rec)[0], 'committed')
        self.assertEqual(self.s.get_out(CELL, pid_of(ROOT_A)), rec)


class InlineRecords(unittest.TestCase):
    """Version 2 out records (data files inside the record) on DynamoDB."""

    def setUp(self):
        self.s, self.f = store()
        self.s.put_roots(CELL, ident(), [ROOT_A, ROOT_B])

    def test_one_put_and_roundtrip(self):
        rec = done_rec2(ROOT_B, q='Q1\nQ2\n', surv='{"Q": "Q1"}\n')
        n = len(self.f.puts)
        self.assertEqual(self.s.commit_out(CELL, rec), ('committed', rec))
        self.assertEqual(self.f.puts[n:], [okey(pid_of(ROOT_B))])        # exactly one put
        got = self.s.get_out(CELL, pid_of(ROOT_B))
        self.assertEqual(got, rec)
        for ref in got['data']:
            self.assertEqual(self.s.get_data(CELL, ref), ps.inline_bytes(ref))
        self.assertFalse([k for k in self.f.items if k[1].startswith('data/')])

    def test_lost_reply_reads_back_and_race_has_one_winner(self):
        rec = done_rec2(ROOT_B)
        self.f.put_script = ['lost']
        self.assertEqual(self.s.commit_out(CELL, rec)[0], 'committed')
        other = done_rec2(ROOT_B, q='Q9\n')
        self.assertEqual(self.s.commit_out(CELL, other), ('exists', rec))

    def test_too_big_raises_item_too_large_and_writes_nothing(self):
        # Two files that each fit in an item of their own, but not together
        # as base64 inside one record: the mirror then goes the version 1 way.
        blob = gzip.compress(os.urandom(170 * 1024))      # incompressible
        data = [ps.inline_entry('q.txt.gz', blob), ps.inline_entry('surv.jsonl.gz', blob)]
        rec = ps.make_out('done', ROOT_B, CELL, ps.new_attempt(), ident(), data=data,
                          split_depth=6, Q_count=data[0]['lines'],
                          survivors=data[1]['lines'], host='h1', version=2)
        n = len(self.f.puts)
        with self.assertRaises(pd.ItemTooLarge):
            self.s.commit_out(CELL, rec)
        self.assertEqual(len(self.f.puts), n)
        att = ps.new_attempt()
        for name in ps.DATA_NAMES:                         # each fits on its own
            self.s.put_data(CELL, pid_of(ROOT_B), att, name, blob)

    def test_mixed_cell_assembles_complete(self):
        self.s.commit_out(CELL, split_rec(ROOT_A, [KID_A1, KID_A2]))
        self.s.commit_out(CELL, done_rec(self.s, KID_A1))
        self.s.commit_out(CELL, done_rec2(KID_A2))
        self.s.commit_out(CELL, done_rec2(ROOT_B))
        cov, roots, outs = self.s.assemble(CELL)
        self.assertTrue(cov.complete, cov.problems())
        self.assertEqual({r['v'] for r in outs.values()}, {1, 2})
        for ref in cov.data_refs:
            self.s.get_data(CELL, ref)

    def test_stored_tampered_record_is_invalid_on_read(self):
        rec = done_rec2(ROOT_B)
        self.s.commit_out(CELL, rec)
        bad = json.loads(json.dumps(rec))
        bad['data'][0]['b64'] = bad['data'][0]['b64'][:-3]
        self.f.items[okey(pid_of(ROOT_B))] = json.dumps(bad, sort_keys=True).encode()
        cov, _, _ = self.s.assemble(CELL)
        self.assertIn(pid_of(ROOT_B), [p for p, _ in cov.invalid])
        self.assertTrue(any('not valid base64' in why for _, why in cov.invalid))
        # and a writer that loses the race to it refuses to hand it back
        with self.assertRaisesRegex(S3Transient, 'not a valid out record'):
            self.s.commit_out(CELL, done_rec2(ROOT_B, q='Q8\n'))


class Namespace(unittest.TestCase):
    """namespace= puts every item of a store under '<namespace>/pieces/<cell>'."""

    def test_keys_listing_and_records_under_the_namespace(self):
        f = FakeDynamo()
        a, _ = store(f, namespace='test-runs/r1')
        b, _ = store(f, namespace='test-runs/r2')
        plain, _ = store(f)
        a.put_roots(CELL, ident(), [ROOT_A])
        rec = done_rec(a, ROOT_A)
        self.assertEqual(a.commit_out(CELL, rec)[0], 'committed')
        self.assertIn((f'test-runs/r1/pieces/{CELL}', 'roots.json'), f.items)
        self.assertIn((f'test-runs/r1/pieces/{CELL}', f'out/{pid_of(ROOT_A)}.json'), f.items)
        self.assertTrue(all(k[0].startswith('test-runs/r1/') for k in f.items))
        # Names, data keys and listings read exactly as without a namespace.
        self.assertEqual(a.list_names(f'pieces/{CELL}/out'),
                         [f'pieces/{CELL}/out/{pid_of(ROOT_A)}.json'])
        self.assertEqual(a.list_out(CELL), {pid_of(ROOT_A): rec})
        for ref in rec['data']:
            self.assertTrue(ref['key'].startswith(f'pieces/{CELL}/data/'))
            a.get_data(CELL, ref)
        cov, _, _ = a.assemble(CELL)
        self.assertTrue(cov.complete, cov.problems())
        # Another run, and the plain store, see nothing of it.
        for other in (b, plain):
            self.assertIsNone(other.get_roots(CELL))
            self.assertEqual(other.list_out(CELL), {})
        self.assertEqual(b.put_roots(CELL, ident(), [ROOT_B]), 'created')

    def test_other_names_are_namespaced_too(self):
        s, f = store(namespace='ns')
        self.assertEqual(s.put_if_absent('misc/a.json', b'{}'), 'written')
        self.assertEqual(f.puts, [('ns/_', 'misc/a.json')])
        self.assertEqual(s.list_names('misc'), ['misc/a.json'])

    def test_size_counts_the_namespace(self):
        s, f = store(namespace='test-runs/' + 'r' * 60)
        pk, sk = s._key(ps.roots_name(CELL))
        room = pd.MAX_ITEM_BYTES - pd.item_bytes(pk, sk, b'')
        with self.assertRaises(pd.ItemTooLarge):
            s.put_if_absent(ps.roots_name(CELL), b'x' * (room + 1))
        self.assertEqual(s.put_if_absent(ps.roots_name(CELL), b'x' * room), 'written')

    def test_bad_namespace_refused(self):
        for bad in ('/x', 'x/', 'a//b', 'a b', 'test-runs/r1/'):
            with self.assertRaises(ValueError, msg=bad):
                store(namespace=bad)


class Backoff(unittest.TestCase):
    def test_jittered_bounded_and_sleeps(self):
        s, _ = store(backoff=0.25, max_backoff=4.0)
        for i in range(12):
            top = min(4.0, 0.25 * 2 ** i)
            ds = {s.delay(i) for _ in range(50)}
            self.assertTrue(all(top / 2 <= d <= top for d in ds), (i, min(ds), max(ds)))
            self.assertGreater(len(ds), 1)                     # actually random
        with mock.patch('piece_store_dynamo.time.sleep') as sl:
            s._sleep(2)
            self.assertEqual(sl.call_count, 1)
        s0, _ = store(backoff=0)
        with mock.patch('piece_store_dynamo.time.sleep') as sl:
            s0._sleep(2)
            sl.assert_not_called()

    def test_retries_sleep_between_tries(self):
        s, f = store(backoff=0.01, retries=3)
        f.put_script = ['throttle', 'throttle']
        with mock.patch('piece_store_dynamo.time.sleep') as sl:
            self.assertEqual(s.put_roots(CELL, ident(), [ROOT_A]), 'created')
        self.assertEqual(sl.call_count, 2)


# ---------------------------------------------------------------------------
class RacyCounters(dict):
    """A counters dict that pauses between reading a value and handing it
    back, so an unlocked `c[k] = c.get(k) + 1` from two threads loses updates."""

    def get(self, k, default=None):
        v = dict.get(self, k, default)
        time.sleep(0.0002)
        return v

    def __getitem__(self, k):
        v = dict.__getitem__(self, k)
        time.sleep(0.0002)
        return v


class SharedAcrossThreads(unittest.TestCase):
    """One store (one client) used by several threads, as the piece mirror's
    writers do: counters stay exact, roots.json is read once per cell."""

    def test_counters_exact_from_8_threads(self):
        # retries=20, more than the 16 scripted throttles: under CPU load one
        # thread could take 5 of them in a row, give up (S3Transient, as
        # designed) and leave its 25 items unwritten.
        s, f = store(FakeDynamo(latency=0.001), retries=20)
        s.counters = RacyCounters(s.counters)
        f.put_script = ['throttle'] * 16                 # some throttling too, retried

        def run(n):
            for i in range(25):
                s._create(f'pieces/{CELL}/data/t{n}/{i}', b'x', lambda b: b == b'x')
        ts = [threading.Thread(target=run, args=(n,)) for n in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len(f.items), 200)
        self.assertEqual(s.counters['put_written'], 200)
        self.assertEqual(s.counters['put_conflict'], 16)
        self.assertEqual(s.counters['throttled'], 16)
        self.assertEqual(s.pushback(), 16)

    def test_roots_read_once_for_many_threads(self):
        f = FakeDynamo(latency=0.02)
        maker, _ = store(f)
        specs = [[[i, i], [1, None], [1, None]] for i in range(1, 9)]
        maker.put_roots(CELL, ident(), specs)
        s, _ = store(f)                                  # its roots.json cache is empty
        recs = [done_rec(maker, sp) for sp in specs]
        n_gets = len(f.gets)
        out, barrier = [], threading.Barrier(len(recs))

        def run(r):
            barrier.wait()
            out.append(s.commit_out(CELL, r)[0])
        ts = [threading.Thread(target=run, args=(r,)) for r in recs]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(out, ['committed'] * 8)
        roots_key = (f'pieces/{CELL}', 'roots.json')
        self.assertEqual(f.gets[n_gets:].count(roots_key), 1)


if __name__ == '__main__':
    unittest.main()
