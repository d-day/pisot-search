"""Tests for large results of the work list: cluster/work_list_s3.py and the
way work_list.py uses it (finish, fetch_result, verify_results, audit).

No network, no botocore, no third-party libraries.  FakeS3 below is a small
in-memory S3: put_object (IfNoneMatch, ChecksumSHA256), head_object and
get_object with a streaming body.  It has NO delete call.  Errors have the shape
botocore's ClientError has (code and HTTP status), as in test_piece_store.py.
The DynamoDB side is test_work_list.py's FakeTable.

Buckets here are placeholders (s3://example-bucket/...); the modules hold none.

Run:  python -m unittest cluster.test_work_list_s3 -v
"""
import hashlib, io, json, os, re, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import work_list as wl  # noqa: E402
import work_list_s3 as w3  # noqa: E402
from piece_store import S3Transient  # noqa: E402
from piece_store_dynamo import DynamoPermanent  # noqa: E402
from test_piece_store import FakeClientError  # noqa: E402
from test_work_list import LIST, PK, Recorder, make, other  # noqa: E402
from work_list_s3 import (ResultCorrupt, ResultStoreError, ResultTooLarge,  # noqa: E402
                          S3Results)

BUCKET = 'example-bucket'
URI = f's3://{BUCKET}/results/run1'
BIG = {'blob': 'x' * 60_000}                      # JSON text of 60,013 bytes


def sha_of(data):
    return hashlib.sha256(data).hexdigest()


class Stream:
    """A body that is read in pieces; remembers the largest single read."""
    def __init__(self, fake, data):
        self.fake, self.buf = fake, io.BytesIO(data)

    def read(self, n=None):
        got = self.buf.read() if n is None else self.buf.read(n)
        self.fake.largest_read = max(self.fake.largest_read, len(got))
        if n is None:
            self.fake.read_all += 1
        return got

    def close(self):
        self.fake.closed += 1


class FakeS3:
    """put_object, head_object, get_object.  Script steps (one per call, in
    order, None = behave): 'lost' (the call lands, the reply is lost: a
    timeout), 'timeout' (nothing lands, timeout), 'throttle' (503 SlowDown),
    '5xx' (500 InternalError), 'denied' (403 AccessDenied).  hooks[op] is
    called at the start of a call.  silent_truncate stores only that many
    bytes and skips the checksum (a store that is wrong without an error)."""
    def __init__(self):
        self.objects = {}                 # (bucket, key) -> {'body', 'type'}
        self.calls = []                   # (op, key)
        self.put_kwargs = []
        self.script = {'put': [], 'head': [], 'get': []}
        self.hooks = {}
        self.largest_read = 0
        self.read_all = 0
        self.closed = 0
        self.silent_truncate = None
        self.no_list_bucket = False       # a role without s3:ListBucket: a missing key is a 403

    # test-side helpers (not S3 calls)
    def keys(self):
        return sorted(k for _, k in self.objects)

    def only(self):
        (b, k), = self.objects
        return b, k

    def flip(self, key):
        o = self.objects[(BUCKET, key)]
        o['body'] = o['body'][:-1] + bytes([o['body'][-1] ^ 1])

    def shorten(self, key, n=1):
        o = self.objects[(BUCKET, key)]
        o['body'] = o['body'][:-n]

    def vanish(self, key):
        self.objects.pop((BUCKET, key))

    # the S3 calls
    def _step(self, op, key):
        self.calls.append((op, key))
        if op in self.hooks:
            self.hooks[op]()
        s = self.script[op].pop(0) if self.script[op] else None
        if s == 'timeout':
            raise TimeoutError('read timed out')
        if s == 'throttle':
            raise FakeClientError('SlowDown', 503)
        if s == '5xx':
            raise FakeClientError('InternalError', 500)
        if s in ('denied', 'forbidden'):
            raise FakeClientError('AccessDenied', 403)
        return s

    def _missing(self):
        return FakeClientError('AccessDenied', 403) if self.no_list_bucket else None

    def put_object(self, Bucket, Key, Body, ContentType='binary/octet-stream',
                   IfNoneMatch=None, ChecksumSHA256=None, **kw):
        assert not kw, kw
        step = self._step('put', Key)
        self.put_kwargs.append({'IfNoneMatch': IfNoneMatch, 'ChecksumSHA256': ChecksumSHA256})
        data = Body if isinstance(Body, bytes) else Body.read()
        if IfNoneMatch == '*' and (Bucket, Key) in self.objects:
            raise FakeClientError('PreconditionFailed', 412)
        if self.silent_truncate is not None:
            data = data[:self.silent_truncate]
        elif ChecksumSHA256 is not None:
            import base64
            if base64.b64encode(hashlib.sha256(data).digest()).decode() != ChecksumSHA256:
                raise FakeClientError('BadDigest', 400)
        self.objects[(Bucket, Key)] = {'body': data, 'type': ContentType}
        if step == 'lost':
            raise TimeoutError('reply lost after the object landed')
        return {'ETag': '"x"'}

    def head_object(self, Bucket, Key, **kw):
        self._step('head', Key)
        o = self.objects.get((Bucket, Key))
        if o is None:
            raise self._missing() or FakeClientError('404', 404)
        return {'ContentLength': len(o['body']), 'ContentType': o['type']}

    def get_object(self, Bucket, Key, **kw):
        self._step('get', Key)
        o = self.objects.get((Bucket, Key))
        if o is None:
            raise self._missing() or FakeClientError('NoSuchKey', 404)
        return {'Body': Stream(self, o['body']), 'ContentLength': len(o['body']),
                'ContentType': o['type']}


def mk(n_items=2, s3=None, store_kw=None, **kw):
    """(WorkList with a results store, fake table, clock, fake S3, store)."""
    s3 = s3 or FakeS3()
    res = S3Results(URI, client=s3, sleep=lambda s: None, backoff=0, **(store_kw or {}))
    w, f, clock = make(n_items, results=res, **kw)
    return w, f, clock, s3, res


def done_row(f, item='i000'):
    return f.rows.get((PK, f'done/{item}'))


def rec_of(w, item='i000'):
    return w.read_result(item)


class Small(unittest.TestCase):
    def test_a_small_result_stays_inline_and_S3_is_not_called(self):
        w, f, clock, s3, res = mk()
        a = w.claim('i000')
        self.assertEqual(w.finish(a, {'ok': True}, complete=True), 'written')
        self.assertEqual(s3.calls, [])
        rec = rec_of(w)
        self.assertNotIn('pointer', rec)
        self.assertEqual(rec['result'], {'ok': True})
        self.assertEqual(w.fetch_result('i000'), {'ok': True})

    def test_the_default_threshold_is_50_KB(self):
        self.assertEqual(w3.LARGE_RESULT_BYTES, 50_000)
        self.assertEqual(S3Results(URI, client=FakeS3()).threshold, 50_000)

    def test_the_threshold_is_exact(self):
        w, f, clock, s3, res = mk(store_kw={'threshold': 100})
        at = {'v': 'x' * (100 - len(wl._dumps({'v': ''})))}
        over = {'v': 'x' * (101 - len(wl._dumps({'v': ''})))}
        self.assertEqual(len(wl._dumps(at)), 100)
        self.assertEqual(len(wl._dumps(over)), 101)
        w.finish(w.claim('i000'), at, complete=True)
        self.assertEqual(s3.calls, [])
        w.finish(w.claim('i001'), over, complete=True)
        self.assertEqual(len(s3.objects), 1)

    def test_without_a_store_large_json_stays_inline_as_before(self):
        w, f, clock = make(1)
        self.assertEqual(w.finish(w.claim('i000'), BIG, complete=True), 'written')
        self.assertEqual(rec_of(w)['result'], BIG)

    def test_without_a_store_a_bytes_result_is_refused_before_anything_is_written(self):
        w, f, clock = make(1)
        a = w.claim('i000')
        with self.assertRaises(ValueError):
            w.finish(a, b'raw', complete=True)
        self.assertIsNone(done_row(f))


class Large(unittest.TestCase):
    def test_a_large_result_goes_to_S3_and_the_record_holds_a_pointer(self):
        w, f, clock, s3, res = mk()
        a = w.claim('i000')
        self.assertEqual(w.finish(a, BIG, complete=True), 'written')
        raw = wl._dumps(BIG)
        rec = rec_of(w)
        self.assertIsNone(rec['result'])
        ptr = rec['pointer']
        self.assertEqual(set(ptr), {'s3_uri', 'sha256', 'size', 'attempt', 'owner', 'content_type'})
        self.assertEqual((ptr['size'], ptr['sha256'], ptr['attempt'], ptr['owner'],
                          ptr['content_type']),
                         (len(raw), sha_of(raw), 1, 'n1/w1', 'application/json'))
        self.assertRegex(ptr['s3_uri'], rf'^s3://{BUCKET}/results/run1/wl\.{LIST}/i000/a1-[0-9a-f]{{16}}$')
        (b, k), = s3.objects
        self.assertEqual(ptr['s3_uri'], f's3://{b}/{k}')
        self.assertEqual(s3.objects[(b, k)]['body'], raw)
        self.assertEqual(w.fetch_result('i000'), BIG)
        self.assertEqual(w.counters['pointer_written'], 1)

    def test_the_upload_is_conditional_and_carries_the_checksum(self):
        w, f, clock, s3, res = mk()
        w.finish(w.claim('i000'), BIG, complete=True)
        kw, = s3.put_kwargs
        self.assertEqual(kw['IfNoneMatch'], '*')
        self.assertIsNotNone(kw['ChecksumSHA256'])

    def test_the_object_is_checked_and_complete_before_the_record_is_written(self):
        w, f, clock, s3, res = mk()
        seen = {}
        s3.hooks['put'] = lambda: seen.setdefault('put', done_row(f))
        s3.hooks['head'] = lambda: seen.setdefault('head', done_row(f))
        w.finish(w.claim('i000'), BIG, complete=True)
        self.assertEqual(seen, {'put': None, 'head': None})
        self.assertIsNotNone(done_row(f))
        self.assertEqual([c[0] for c in s3.calls], ['put', 'head'])

    def test_counts_of_one_upload(self):
        w, f, clock, s3, res = mk()
        w.finish(w.claim('i000'), BIG, complete=True)
        self.assertEqual({k: v for k, v in res.counters.items() if v},
                         {'uploads': 1, 'put_calls': 1, 'heads': 1,
                          'bytes_up': len(wl._dumps(BIG))})

    def test_bytes_and_files_are_uploaded_whatever_their_size(self):
        w, f, clock, s3, res = mk(store_kw={'chunk': 1000})
        w.finish(w.claim('i000'), b'tiny', complete=True)
        data = bytes(range(256)) * 20
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'out.bin')
            with open(p, 'wb') as fh:
                fh.write(data)
            import pathlib
            w.finish(w.claim('i001'), pathlib.Path(p), complete=True, content_type='text/plain')
        p0, p1 = rec_of(w, 'i000')['pointer'], rec_of(w, 'i001')['pointer']
        self.assertEqual((p0['size'], p0['sha256'], p0['content_type']),
                         (4, sha_of(b'tiny'), 'application/octet-stream'))
        self.assertEqual((p1['size'], p1['sha256'], p1['content_type']),
                         (len(data), sha_of(data), 'text/plain'))
        self.assertEqual(w.fetch_result('i000'), b'tiny')
        self.assertEqual(w.fetch_result('i001'), data)

    def test_a_result_over_the_single_upload_limit_is_refused_before_any_send(self):
        w, f, clock, s3, res = mk(store_kw={'max_put_bytes': 1000})
        a = w.claim('i000')
        with self.assertRaises(ResultTooLarge) as cm:
            w.finish(a, b'x' * 1001, complete=True)
        self.assertIn('multipart', str(cm.exception))
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'big')
            with open(p, 'wb') as fh:
                fh.write(b'y' * 1001)
            with self.assertRaises(ResultTooLarge):
                w.finish(a, __import__('pathlib').Path(p), complete=True)
        self.assertEqual(s3.calls, [])
        self.assertIsNone(done_row(f))
        w.finish(a, b'x' * 1000, complete=True)                  # exactly at the limit: fine
        self.assertIsNotNone(done_row(f))

    def test_an_incomplete_finish_uploads_nothing(self):
        w, f, clock, s3, res = mk()
        a = w.claim('i000')
        self.assertEqual(w.finish(a, BIG, complete=False), 'incomplete')
        self.assertEqual(s3.calls, [])


class UploadFails(unittest.TestCase):
    def test_a_refused_upload_writes_no_record_and_raises(self):
        w, f, clock, s3, res = mk()
        a = w.claim('i000')
        s3.script['put'] = ['denied']
        with self.assertRaises(ResultStoreError):
            w.finish(a, BIG, complete=True)
        self.assertIsNone(done_row(f))
        self.assertEqual(s3.objects, {})
        self.assertEqual(w.counters['finish_written'], 0)

    def test_throttling_that_does_not_stop_writes_no_record(self):
        w, f, clock, s3, res = mk(store_kw={'retries': 3})
        a = w.claim('i000')
        s3.script['put'] = ['throttle', '5xx', 'throttle']
        with self.assertRaises(S3Transient):
            w.finish(a, BIG, complete=True)
        self.assertIsNone(done_row(f))
        self.assertEqual(w.finish(a, BIG, complete=True), 'written')   # the runner calls again

    def test_a_throttled_put_is_tried_again(self):
        w, f, clock, s3, res = mk()
        s3.script['put'] = ['throttle', '5xx']
        self.assertEqual(w.finish(w.claim('i000'), BIG, complete=True), 'written')
        self.assertEqual((res.counters['put_calls'], res.counters['put_retries']), (3, 2))
        self.assertEqual(res.counters['readbacks'], 1)       # only the 5xx is read back; a 503 SlowDown is not
        self.assertEqual(len(s3.objects), 1)

    def test_a_timeout_that_landed_nothing_is_tried_again(self):
        w, f, clock, s3, res = mk()
        s3.script['put'] = ['timeout']
        self.assertEqual(w.finish(w.claim('i000'), BIG, complete=True), 'written')
        self.assertEqual((res.counters['put_calls'], res.counters['readbacks']), (2, 1))
        self.assertEqual(len(s3.objects), 1)

    def test_a_file_that_changes_during_the_upload_is_refused_by_the_checksum(self):
        w, f, clock, s3, res = mk()
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'out.bin')
            with open(p, 'wb') as fh:
                fh.write(b'a' * 5000)

            def grow():
                with open(p, 'ab') as fh:
                    fh.write(b'more')
            s3.hooks['put'] = grow
            a = w.claim('i000')
            with self.assertRaises(ResultStoreError):
                w.finish(a, __import__('pathlib').Path(p), complete=True)
        self.assertIsNone(done_row(f))
        self.assertEqual(s3.objects, {})

    def test_a_missing_file_raises_and_writes_nothing(self):
        w, f, clock, s3, res = mk()
        a = w.claim('i000')
        with self.assertRaises(OSError):
            w.finish(a, __import__('pathlib').Path('does-not-exist.bin'), complete=True)
        self.assertIsNone(done_row(f))
        self.assertEqual(s3.calls, [])

    def test_the_size_S3_reports_must_be_the_size_sent(self):
        w, f, clock, s3, res = mk()
        s3.silent_truncate = 10                        # a store that keeps too little, silently
        a = w.claim('i000')
        with self.assertRaises(ResultStoreError) as cm:
            w.finish(a, BIG, complete=True)
        self.assertIn('10', str(cm.exception))
        self.assertIsNone(done_row(f))

    def test_an_object_missing_right_after_the_upload_is_refused(self):
        w, f, clock, s3, res = mk()
        s3.hooks['head'] = lambda: s3.vanish(s3.keys()[0])
        a = w.claim('i000')
        with self.assertRaises(ResultStoreError):
            w.finish(a, BIG, complete=True)
        self.assertIsNone(done_row(f))

    def test_no_right_to_check_the_size_stops_the_upload_with_a_clear_error(self):
        w, f, clock, s3, res = mk()
        s3.script['head'] = ['forbidden']
        a = w.claim('i000')
        with self.assertRaises(ResultStoreError) as cm:
            w.finish(a, BIG, complete=True)
        self.assertIn('403', str(cm.exception))
        self.assertIsNone(done_row(f))

    def test_a_throttled_size_check_is_tried_again(self):
        w, f, clock, s3, res = mk()
        s3.script['head'] = ['throttle']
        self.assertEqual(w.finish(w.claim('i000'), BIG, complete=True), 'written')
        self.assertEqual(res.counters['heads'], 2)


class LostReply(unittest.TestCase):
    def test_an_upload_whose_reply_was_lost_is_recognised_by_a_read_back(self):
        w, f, clock, s3, res = mk()
        s3.script['put'] = ['lost']
        self.assertEqual(w.finish(w.claim('i000'), BIG, complete=True), 'written')
        self.assertEqual(len(s3.objects), 1)
        self.assertEqual(res.counters['readbacks'], 1)
        self.assertEqual(w.fetch_result('i000'), BIG)

    def test_a_read_back_that_is_forbidden_is_an_error_not_a_guess(self):
        w, f, clock, s3, res = mk()
        raw = b'z' * 4000
        key = res.key_for(LIST, 'i000', 1, sha_of(raw))
        s3.objects[(BUCKET, key)] = {'body': raw, 'type': 'x'}      # 412 on the put, then the read-back
        s3.script['head'] = ['forbidden']
        with self.assertRaises(ResultStoreError):
            w.finish(w.claim('i000'), raw, complete=True)
        self.assertIsNone(done_row(f))

    def test_the_read_back_compares_the_bytes_not_only_the_size(self):
        w, f, clock, s3, res = mk()
        raw = b'z' * 4000
        key = res.key_for(LIST, 'i000', 1, sha_of(raw))
        s3.objects[(BUCKET, key)] = {'body': b'y' * 4000, 'type': 'x'}     # same size, other bytes
        a = w.claim('i000')
        with self.assertRaises(ResultStoreError):
            w.finish(a, raw, complete=True)
        self.assertIsNone(done_row(f))

    def test_an_object_of_another_size_at_our_key_is_refused(self):
        w, f, clock, s3, res = mk()
        raw = b'z' * 4000
        key = res.key_for(LIST, 'i000', 1, sha_of(raw))
        s3.objects[(BUCKET, key)] = {'body': b'z' * 10, 'type': 'x'}
        with self.assertRaises(ResultStoreError):
            w.finish(w.claim('i000'), raw, complete=True)
        self.assertIsNone(done_row(f))

    def test_a_server_error_that_did_land_is_recognised_too(self):
        w, f, clock, s3, res = mk()
        # step 'lost' lands the object and raises a timeout; a 5xx that landed looks the same
        s3.script['put'] = ['lost', '5xx']
        self.assertEqual(w.finish(w.claim('i000'), BIG, complete=True), 'written')
        self.assertEqual(len(s3.objects), 1)


class OrphansAndRaces(unittest.TestCase):
    def test_a_record_that_cannot_be_written_leaves_an_orphan_and_raises(self):
        w, f, clock, s3, res = mk()
        a = w.claim('i000')
        f.put_script = ['denied']
        with self.assertRaises(DynamoPermanent):
            w.finish(a, BIG, complete=True)
        self.assertIsNone(done_row(f))
        self.assertEqual(len(s3.objects), 1)                  # the orphan
        f.put_script = []
        self.assertEqual(w.finish(a, BIG, complete=True), 'written')   # the repeat meets its own object
        self.assertEqual(len(s3.objects), 1)
        self.assertEqual(w.fetch_result('i000'), BIG)

    def test_the_second_finisher_gets_exists_and_its_object_is_an_orphan(self):
        w, f, clock, s3, res = mk()
        w2 = other(w, 'n2/w1')
        w2.results = res
        a = w.claim('i000')
        clock.t += 1500
        b = w2.claim('i000')
        first = {'who': 'second owner', 'pad': 'p' * 60_000}
        late = {'who': 'first owner', 'pad': 'q' * 60_000}
        self.assertEqual(w2.finish(b, first, complete=True), 'written')
        self.assertEqual(w.finish(a, late, complete=True), 'exists')
        self.assertEqual(len(s3.objects), 2)
        self.assertEqual(w.fetch_result('i000'), first)        # the first result stands
        ptr = rec_of(w)['pointer']
        self.assertEqual((ptr['attempt'], ptr['owner']), (2, 'n2/w1'))
        self.assertEqual((w.counters['pointer_orphaned'], w2.counters['pointer_written']), (1, 1))

    def test_a_repeated_finish_with_a_different_large_result_is_not_taken_for_ours(self):
        w, f, clock, s3, res = mk()
        a = w.claim('i000')
        first = {'blob': 'a' * 60_000}
        second = {'blob': 'b' * 60_000}                       # same owner, same attempt, other bytes: another pointer
        self.assertEqual(w.finish(a, first, complete=True), 'written')
        self.assertEqual(w.finish(a, second, complete=True), 'exists')
        self.assertEqual(w.counters['finish_resent'], 0)
        self.assertEqual(w.fetch_result('i000'), first)
        self.assertEqual(w.counters['pointer_orphaned'], 1)

    def test_two_attempts_never_share_a_key_even_for_the_same_bytes(self):
        w, f, clock, s3, res = mk()
        self.assertNotEqual(res.key_for(LIST, 'i000', 1, 'ab' * 32),
                            res.key_for(LIST, 'i000', 2, 'ab' * 32))
        w2 = other(w, 'n2/w1')
        w2.results = res
        a = w.claim('i000')
        clock.t += 1500
        b = w2.claim('i000')
        w2.finish(b, BIG, complete=True)
        w.finish(a, BIG, complete=True)
        self.assertEqual(len(s3.objects), 2)
        k1, k2 = s3.keys()
        self.assertRegex(k1, r'/a1-')
        self.assertRegex(k2, r'/a2-')

    def test_items_and_lists_have_their_own_keys(self):
        res = S3Results(URI, client=FakeS3())
        keys = {res.key_for('L1', 'i1', 1, 'a' * 64), res.key_for('L2', 'i1', 1, 'a' * 64),
                res.key_for('L1', 'i2', 1, 'a' * 64), res.key_for('L1', 'i1', 1, 'b' * 64)}
        self.assertEqual(len(keys), 4)
        self.assertTrue(all(k.startswith('results/run1/') for k in keys))

    def test_an_empty_prefix_is_allowed(self):
        res = S3Results(f's3://{BUCKET}', client=FakeS3())
        self.assertTrue(res.key_for('L', 'i', 1, 'a' * 64).startswith('wl.L/'))


class Fetch(unittest.TestCase):
    def setUp(self):
        self.w, self.f, self.clock, self.s3, self.res = mk()
        self.w.finish(self.w.claim('i000'), BIG, complete=True)
        self.key = self.s3.keys()[0]
        self.ptr = rec_of(self.w)['pointer']

    def test_fetch_returns_what_was_stored(self):
        self.assertEqual(self.res.fetch(self.ptr), wl._dumps(BIG))

    def test_a_flipped_byte_is_caught_by_the_hash(self):
        self.s3.flip(self.key)
        with self.assertRaises(ResultCorrupt) as cm:
            self.w.fetch_result('i000')
        self.assertIn('sha256', str(cm.exception))

    def test_a_short_object_is_caught_by_the_size(self):
        self.s3.shorten(self.key)
        with self.assertRaises(ResultCorrupt) as cm:
            self.w.fetch_result('i000')
        self.assertRegex(str(cm.exception), r'\d+ bytes found, \d+ recorded')

    def test_a_long_object_is_caught_and_not_read_to_the_end(self):
        o = self.s3.objects[(BUCKET, self.key)]
        o['body'] = o['body'] + b'extra'
        with self.assertRaises(ResultCorrupt) as cm:
            self.res.fetch(self.ptr)
        self.assertRegex(str(cm.exception), r'more than')

    def test_a_missing_object_is_reported(self):
        self.s3.vanish(self.key)
        with self.assertRaises(ResultCorrupt) as cm:
            self.w.fetch_result('i000')
        self.assertIn('missing', str(cm.exception))

    def test_an_unreadable_object_is_transient_not_corrupt(self):
        self.s3.script['get'] = ['throttle'] * 3
        with self.assertRaises(S3Transient):
            self.res.fetch(self.ptr)
        self.s3.script['get'] = ['5xx']
        self.assertEqual(self.res.fetch(self.ptr), wl._dumps(BIG))

    def test_a_pointer_to_somewhere_else_is_refused_without_a_read(self):
        before = len(self.s3.calls)
        for uri in (f's3://other-bucket/results/run1/wl.{LIST}/i000/a1-0123456789abcdef',
                    f's3://{BUCKET}/elsewhere/a',
                    f's3://{BUCKET}/results/run1x/wl.{LIST}/i000/a1-0',
                    f's3://{BUCKET}/results/run1/../secret',
                    f's3://{BUCKET}/results/run1/',
                    'https://example.com/x', None, 7):
            bad = dict(self.ptr, s3_uri=uri)
            with self.assertRaises(ResultCorrupt):
                self.res.fetch(bad)
            self.assertIn('outside', self.res.check(bad))
        self.assertEqual(len(self.s3.calls), before)

    def test_a_malformed_pointer_is_refused(self):
        for bad in (None, 'x', {}, dict(self.ptr, size=-1), dict(self.ptr, size='5'),
                    dict(self.ptr, size=True), dict(self.ptr, sha256='ABC'),
                    dict(self.ptr, sha256=None)):
            with self.assertRaises(ResultCorrupt):
                self.res.fetch(bad)
            self.assertEqual(self.res.check(bad), 'malformed pointer')

    def test_a_result_in_S3_needs_a_store_to_be_read(self):
        w2 = other(self.w, 'n9/w1')
        with self.assertRaises(ValueError):
            w2.fetch_result('i000')

    def test_the_body_is_closed_after_a_read(self):
        before = self.s3.closed
        self.res.fetch(self.ptr)
        self.assertEqual(self.s3.closed, before + 1)


class Audit(unittest.TestCase):
    def setUp(self):
        self.w, self.f, self.clock, self.s3, self.res = mk(5)
        self.w.finish(self.w.claim('i000'), BIG, complete=True)              # good pointer
        self.w.finish(self.w.claim('i001'), {'q': 1}, complete=True)         # inline
        self.w.finish(self.w.claim('i002'), b'm' * 3000, complete=True)      # will go missing
        self.w.finish(self.w.claim('i003'), b'c' * 3000, complete=True)      # will be corrupted
        self.keys = {i: rec_of(self.w, i)['pointer']['s3_uri'].split(f'{BUCKET}/', 1)[1]
                     for i in ('i000', 'i002', 'i003')}

    def test_all_good(self):
        rep = self.w.audit(verify_pointers=True)
        self.assertEqual(rep['gaps'], ['i004'])
        self.assertEqual(rep['reasons'], {'i004': 'no result'})
        self.assertEqual(self.w.verify_results(), {'checked': 3, 'problems': {}})
        rows = {r['item']: r for r in rep['rows']}
        self.assertIsNotNone(rows['i000']['pointer'])
        self.assertIsNone(rows['i001']['pointer'])

    def test_a_missing_and_a_corrupted_object_become_gaps_with_reasons(self):
        self.s3.vanish(self.keys['i002'])
        self.s3.flip(self.keys['i003'])
        rep = self.w.audit(verify_pointers=True)
        self.assertEqual(rep['gaps'], ['i002', 'i003', 'i004'])
        self.assertEqual(rep['reasons']['i002'], 'object missing')
        self.assertIn('sha256', rep['reasons']['i003'])
        self.assertEqual({r['item'] for r in rep['rows']}, {'i000', 'i001', 'i002', 'i003'})
        ver = self.w.verify_results()
        self.assertEqual(ver['checked'], 3)
        self.assertEqual(set(ver['problems']), {'i002', 'i003'})

    def test_a_shortened_object_is_a_gap_too(self):
        self.s3.shorten(self.keys['i003'], 7)
        self.assertEqual(self.w.verify_results()['problems'],
                         {'i003': '2993 bytes found, 3000 recorded'})

    def test_a_read_that_failed_is_a_gap_marked_unreadable_not_corrupt(self):
        self.s3.script['get'] = ['throttle']
        ver = self.w.verify_results()
        (item, why), = ver['problems'].items()
        self.assertEqual(item, 'i000')
        self.assertTrue(why.startswith('unreadable'), why)

    def test_audit_can_skip_the_S3_reads(self):
        self.s3.vanish(self.keys['i002'])
        before = [c for c in self.s3.calls if c[0] == 'get']
        rep = self.w.audit(verify_pointers=False)
        self.assertEqual([c for c in self.s3.calls if c[0] == 'get'], before)
        self.assertEqual(rep['gaps'], ['i004'])               # the missing object is not looked for
        self.assertEqual(self.w.audit(verify_pointers=True)['gaps'], ['i002', 'i004'])

    def test_objects_are_read_in_chunks(self):
        w, f, clock, s3, res = mk(1, store_kw={'chunk': 1000})
        w.finish(w.claim('i000'), b'k' * 5500, complete=True)
        s3.largest_read = 0
        self.assertEqual(w.verify_results()['problems'], {})
        w.audit(verify_pointers=True)
        self.assertEqual(s3.largest_read, 1000)
        self.assertEqual(s3.read_all, 0)
        res.fetch(rec_of(w)['pointer'])
        self.assertEqual((s3.largest_read, s3.read_all), (1000, 0))

    def test_a_403_on_a_missing_key_is_a_gap_whose_reason_says_it_cannot_tell(self):
        self.s3.vanish(self.keys['i002'])
        self.s3.no_list_bucket = True                      # real S3: 403, not 404, without ListBucket
        rep = self.w.audit(verify_pointers=True)
        self.assertIn('i002', rep['gaps'])
        self.assertEqual(rep['reasons']['i002'], 'missing or no permission to tell (403)')
        self.assertEqual(self.w.verify_results()['problems']['i002'], w3.FORBIDDEN)
        self.assertNotIn('i000', rep['gaps'])              # the objects that are there still pass

    def test_a_403_is_not_retried_and_is_not_read_as_a_pass(self):
        self.s3.script['get'] = ['forbidden']
        gets = len([c for c in self.s3.calls if c[0] == 'get'])
        with self.assertRaises(ResultCorrupt) as cm:
            self.res.fetch(rec_of(self.w)['pointer'])
        self.assertIn('403', str(cm.exception))
        self.assertEqual(len([c for c in self.s3.calls if c[0] == 'get']), gets + 1)

    def test_a_pointer_without_a_store_is_a_gap_not_a_pass(self):
        w2 = other(self.w, 'n9/w1')
        rep = w2.audit(verify_pointers=True)
        self.assertEqual(set(rep['gaps']), {'i000', 'i002', 'i003', 'i004'})
        self.assertIn('no results store', rep['reasons']['i000'])
        self.assertEqual(set(w2.verify_results()['problems']), {'i000', 'i002', 'i003'})

    def test_an_incomplete_record_is_still_a_gap(self):
        key = (PK, 'done/i001')
        row = self.f.rows[key]
        rec = json.loads(bytes(row['b']['B']))
        rec['complete'] = False
        row['b']['B'] = json.dumps(rec).encode()
        rep = self.w.audit(verify_pointers=True)
        self.assertEqual(rep['reasons']['i001'], 'result is not complete')


class Setup(unittest.TestCase):
    def test_the_location_is_checked(self):
        for bad in ('', 'example-bucket/x', 'http://example-bucket/x', 's3://', None, 5):
            with self.assertRaises(ValueError):
                S3Results(bad, client=FakeS3())

    def test_the_location_comes_from_the_environment(self):
        with self.assertRaises(ResultStoreError):
            S3Results.from_env(env={}, client=FakeS3())
        res = S3Results.from_env(env={w3.ENV_URI: 's3://example-bucket/p/'}, client=FakeS3())
        self.assertEqual((res.bucket, res.prefix), ('example-bucket', 'p'))

    def test_the_default_client_needs_conditional_put_and_never_falls_back_to_the_CLI(self):
        def fake_boto(members):
            class Shape:
                pass
            shape = Shape()
            shape.members = members
            client = mock.Mock()
            client._service_model.operation_model.return_value.input_shape = shape
            boto = mock.Mock()
            boto.client.return_value = client
            cfg = mock.Mock()
            return {'boto3': boto, 'botocore': mock.Mock(), 'botocore.config': cfg}, client

        with mock.patch('subprocess.run', side_effect=AssertionError('the CLI was run')), \
                mock.patch('subprocess.Popen', side_effect=AssertionError('the CLI was run')):
            mods, client = fake_boto({'Bucket': 1, 'Key': 1})
            with mock.patch.dict(sys.modules, mods):
                with self.assertRaises(ResultStoreError) as cm:
                    w3.make_client()
            self.assertIn('upgrade botocore', str(cm.exception))
            mods, client = fake_boto({'IfNoneMatch': 1})              # no ChecksumSHA256
            with mock.patch.dict(sys.modules, mods):
                with self.assertRaises(ResultStoreError):
                    w3.make_client()
            mods, client = fake_boto({'IfNoneMatch': 1, 'ChecksumSHA256': 1})
            with mock.patch.dict(sys.modules, mods):
                self.assertIs(w3.make_client(), client)
            mods = {'boto3': None}                                     # import fails
            with mock.patch.dict(sys.modules, mods):
                with self.assertRaises(ResultStoreError) as cm:
                    w3.make_client()
            # the message says why, and where Python looked (2026-12-26: a fleet failed with
            # the bare text and no way to tell the cause)
            self.assertIn('ModuleNotFoundError', str(cm.exception))
            self.assertIn('PISOT_AWS_LIB_DIR', str(cm.exception))
            self.assertIn('python ', str(cm.exception))

    def test_bad_constructor_values_are_refused(self):
        for kw in ({'threshold': -1}, {'max_put_bytes': 0}, {'retries': 0}, {'chunk': 0}):
            with self.assertRaises(ValueError):
                S3Results(URI, client=FakeS3(), **kw)

    def test_ids_in_a_key_are_checked(self):
        res = S3Results(URI, client=FakeS3())
        for args in (('a/b', 'i', 1), ('L', '../x', 1), ('L', 'i', 0), ('L', 'i', True),
                     ('L', 'i', '1')):
            with self.assertRaises(ValueError):
                res.key_for(*args, 'a' * 64)


class NothingDeletes(unittest.TestCase):
    def test_the_fake_has_no_delete_call(self):
        rec = Recorder(FakeS3())
        with self.assertRaises(AttributeError):
            rec.delete_object(Bucket=BUCKET, Key='k')

    def test_a_whole_lifecycle_calls_only_put_head_and_get(self):
        s3 = FakeS3()
        rec = Recorder(s3)
        res = S3Results(URI, client=rec, sleep=lambda s: None, backoff=0)
        w, f, clock = make(3, results=res)
        s3.script['put'] = ['lost']
        w.finish(w.claim('i000'), BIG, complete=True)
        w.finish(w.claim('i001'), b'x' * 100, complete=True)
        w.fetch_result('i000')
        w.verify_results()
        w.audit(verify_pointers=True)
        self.assertTrue(rec.methods)
        self.assertLessEqual(rec.methods, {'put_object', 'head_object', 'get_object'})

    def test_the_sources_name_no_delete_and_no_bucket(self):
        here = os.path.dirname(os.path.abspath(w3.__file__))
        for name in ('work_list_s3.py', 'work_list.py'):
            with open(os.path.join(here, name)) as fh:
                src = fh.read()
            self.assertIsNone(re.search(r'delete_object|DeleteObject|remove_object|s3api|'
                                        r'subprocess|aws s3 rm|\.delete\(', src), name)
            self.assertIsNone(re.search(r's3://[A-Za-z0-9]', src), name)     # only s3://<bucket>
            self.assertIsNone(re.search(r'AKIA|arn:aws|\b\d{12}\b', src), name)

    def test_unknown_put_followed_by_403_head_retries_instead_of_fatal(self):
        """Regression (SM-BUG-05): on roles without s3:ListBucket, 403 head_object after a timed-out put means absent."""
        class NoListBucketS3(FakeS3):
            def __init__(self):
                super().__init__()
                self.puts = 0

            def put_object(self, **kw):
                self.puts += 1
                if self.puts == 1:
                    raise TimeoutError('read timed out before landing')
                return super().put_object(**kw)

            def head_object(self, Bucket, Key):
                if (Bucket, Key) not in self.objects:
                    err = Exception('Forbidden')
                    err.response = {'Error': {'Code': '403'}, 'ResponseMetadata': {'HTTPStatusCode': 403}}
                    raise err
                return super().head_object(Bucket=Bucket, Key=Key)

        s3 = NoListBucketS3()
        res = S3Results(URI, client=s3, sleep=lambda s: None, backoff=0)
        ptr = res.upload(LIST, 'i000', 1, 'n1/w1', b'hello' * 20, 'application/octet-stream')
        self.assertEqual(s3.puts, 2)
        self.assertEqual(res.fetch(ptr), b'hello' * 20)


if __name__ == '__main__':
    unittest.main()
