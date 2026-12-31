"""verify_access must fail loudly when the queue cannot be read.

Run:  python3 -m unittest cluster/test_s3_queue.py -v
"""
import contextlib, io, json, os, stat, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import s3_queue
from s3_queue import S3WorkQueue


class FakeClient:
    def __init__(self, fail):
        self.fail = fail

    def list_objects_v2(self, **kw):
        if self.fail:
            raise RuntimeError('NoSuchBucket')
        return {'Contents': []}


class VerifyAccess(unittest.TestCase):
    def test_boto_path_ok(self):
        S3WorkQueue('s3://b/q', client=FakeClient(False)).verify_access()

    def test_boto_path_failure_raises(self):
        with self.assertRaises(RuntimeError) as cm:
            S3WorkQueue('s3://b/q', client=FakeClient(True)).verify_access()
        self.assertIn('not readable', str(cm.exception))

    def _cli_queue(self, script):
        d = tempfile.mkdtemp()
        aws = os.path.join(d, 'aws')
        with open(aws, 'w') as f:
            f.write('#!/bin/sh\n' + script + '\n')
        os.chmod(aws, os.stat(aws).st_mode | stat.S_IEXEC)
        q = S3WorkQueue('s3://b/q', client=FakeClient(False))
        q.s3, q.aws = None, aws
        return q

    @unittest.skipIf(os.name == 'nt', 'needs a POSIX shell script as the fake aws')
    def test_cli_path_ok(self):
        self._cli_queue('echo "{}"').verify_access()

    @unittest.skipIf(os.name == 'nt', 'needs a POSIX shell script as the fake aws')
    def test_cli_path_failure_raises(self):
        q = self._cli_queue('echo "NoSuchBucket" >&2; exit 254')
        with self.assertRaises(RuntimeError) as cm:
            q.verify_access()
        self.assertIn('NoSuchBucket', str(cm.exception))


class Bucket:
    """In-memory S3 with ETags and conditional puts; `fail` makes every call
    raise like a network timeout."""
    def __init__(self):
        self.objs, self.n, self.fail, self.mtime = {}, 0, False, {}

    def _chk(self):
        if self.fail:
            raise TimeoutError('read timed out')

    def put_object(self, Bucket, Key, Body, IfNoneMatch=None, IfMatch=None, **kw):
        self._chk()
        cur = self.objs.get(Key)
        if IfNoneMatch and cur is not None:
            raise PreconditionFailed()
        if IfMatch and (cur is None or cur[1] != IfMatch):
            raise PreconditionFailed()
        self.n += 1
        self.objs[Key] = (bytes(Body), f'"{self.n}"')

    def get_object(self, Bucket, Key):
        self._chk()
        if Key not in self.objs:
            err = PreconditionFailed()
            err.response = {'Error': {'Code': 'NoSuchKey'}, 'ResponseMetadata': {'HTTPStatusCode': 404}}
            raise err
        body, etag = self.objs[Key]
        return {'Body': io.BytesIO(body), 'ETag': etag}

    def head_object(self, Bucket, Key):
        self._chk()
        if Key not in self.objs:
            raise PreconditionFailed()
        return {'ETag': self.objs[Key][1]}

    def delete_object(self, Bucket, Key):
        self._chk()
        self.objs.pop(Key, None)

    def list_objects_v2(self, Bucket=None, Prefix='', **kw):
        import datetime
        return {'Contents': [
            {'Key': k, 'LastModified': self.mtime.get(
                k, datetime.datetime.now(datetime.timezone.utc))}
            for k in sorted(self.objs) if k.startswith(Prefix)]}


try:
    from botocore.exceptions import ClientError as _CE

    class PreconditionFailed(_CE):
        def __init__(self):
            super().__init__({'Error': {'Code': '412'}}, 'op')
except Exception:  # boto3 absent: s3_queue treats every exception as ClientError
    class PreconditionFailed(Exception):
        pass


class LeaseRobustness(unittest.TestCase):
    """2026-12-21: a timed-out S3 call killed E1's heartbeat thread; its leases
    lapsed while it kept running, W2 took the same cells, and both ran them."""

    def setUp(self):
        self.b = Bucket()
        self.a = S3WorkQueue('s3://b/q', lease_ttl=1800, client=self.b, host='a')
        self.c = S3WorkQueue('s3://b/q', lease_ttl=1800, client=self.b, host='c')
        self.a._hb = self.c._hb = object()   # keep tests single-threaded

    def test_transient_failure_keeps_lease_inside_window(self):
        self.assertTrue(self.a.try_claim('A_13_d0_L7'))
        self.b.fail = True
        self.a._renew_once()                     # must not raise
        self.assertTrue(self.a.owns('A_13_d0_L7'))

    def test_unconfirmed_renewal_gives_lease_up_before_it_can_be_stolen(self):
        self.assertTrue(self.a.try_claim('A_13_d0_L7'))
        self.b.fail = True
        self.a._renewed['A_13_d0_L7'] -= 1800 * 2 / 3 + 1
        self.a._renew_once()
        self.assertFalse(self.a.owns('A_13_d0_L7'))  # worker now sees lease_lost

    def test_stolen_lease_is_dropped_at_once(self):
        self.assertTrue(self.a.try_claim('A_13_d0_L7'))
        key = 'q/claims/A_13_d0_L7.json'
        body = json.loads(self.b.objs[key][0])
        body['ts'] = 0                            # looks stale to c
        self.b.objs[key] = (json.dumps(body).encode(), '"stale"')
        self.assertTrue(self.c.try_claim('A_13_d0_L7'))
        self.a._renew_once()
        self.assertFalse(self.a.owns('A_13_d0_L7'))
        self.assertTrue(self.c.owns('A_13_d0_L7'))

    def test_renewal_success_refreshes(self):
        self.assertTrue(self.a.try_claim('A_13_d0_L7'))
        self.a._renewed['A_13_d0_L7'] = 0
        self.a._renew_once()
        self.assertTrue(self.a.owns('A_13_d0_L7'))
        self.assertGreater(self.a._renewed['A_13_d0_L7'], 0)

    def test_try_claim_never_raises_on_timeout(self):
        self.b.fail = True
        self.assertFalse(self.a.try_claim('A_13_d0_L7'))

    def test_own_session_claim_is_taken_back(self):
        self.assertTrue(self.a.try_claim('A_13_d0_L7'))
        with self.a._lock:                        # heartbeat gave up on it
            self.a._owned.clear()
        self.assertTrue(self.a.try_claim('A_13_d0_L7'))
        self.assertFalse(self.c.try_claim('A_13_d0_L7'))

    def test_claim_ages_from_one_listing(self):
        import datetime
        self.assertTrue(self.a.try_claim('A_13_d0_L7'))
        self.assertTrue(self.a.try_claim('B_13_d1_L8'))
        old = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=2)
        self.b.mtime['q/claims/B_13_d1_L8.json'] = old
        ages = self.c.claim_ages()
        self.assertLess(ages['A_13_d0_L7'], 60)
        self.assertGreater(ages['B_13_d1_L8'], 7000)
        self.assertNotIn('A_13_d1_L6', ages)

    def test_a_steal_and_a_held_cell_say_how_old_the_lease_was(self):
        # Claim logging (docs/JOBS.md, "Interrupting a machine"): the ledger must show a lost node's cell was taken
        # only after its lease ran out.
        self.assertTrue(self.a.try_claim('A_13_d0_L7'))
        held = self.c.try_claim_info('A_13_d0_L7')
        self.assertFalse(held['claimed'])
        self.assertEqual((held['previous_host'], held['previous_released'], held['previous_same_session'],
                          held['lease_ttl']), ('a', False, False, 1800))
        self.assertLess(held['previous_age_sec'], 60)
        key = 'q/claims/A_13_d0_L7.json'
        body = json.loads(self.b.objs[key][0])
        body['ts'] -= 2000                        # the owner lost power 2000 s ago
        self.b.objs[key] = (json.dumps(body).encode(), '"stale"')
        stole = self.c.try_claim_info('A_13_d0_L7')
        self.assertEqual((stole['claimed'], stole['kind'], stole['previous_host']), (True, 'steal', 'a'))
        self.assertGreater(stole['previous_age_sec'], 1800)
        self.assertFalse(stole['previous_released'] or stole['previous_same_session'])

    def test_a_fresh_claim_has_no_lease_facts_and_a_released_one_says_released(self):
        info = self.a.try_claim_info('A_13_d1_L8')
        self.assertEqual(info, {'claimed': True, 'kind': 'claim', 'previous_host': None})
        self.a.release('A_13_d1_L8')
        stole = self.c.try_claim_info('A_13_d1_L8')
        self.assertEqual((stole['kind'], stole['previous_released'], stole['previous_age_sec']), ('steal', True, None))

    def test_own_session_take_back_says_so(self):
        self.assertTrue(self.a.try_claim('A_13_d0_L7'))
        with self.a._lock:
            self.a._owned.clear()
        self.assertTrue(self.a.try_claim_info('A_13_d0_L7')['previous_same_session'])

    def test_released_claim_is_free_to_others(self):
        self.assertTrue(self.a.try_claim('A_13_d1_L8'))
        self.a.release('A_13_d1_L8')
        body = json.loads(self.b.objs['q/claims/A_13_d1_L8.json'][0])
        self.assertEqual((body['session'], body['ts']), (None, 0))
        self.assertTrue(self.c.try_claim('A_13_d1_L8'))

    def test_deleted_claim_is_dropped_immediately_on_renew(self):
        """Regression (SM-BUG-13): deleted claim (absent) must not be treated as transient for 2/3 TTL."""
        self.assertTrue(self.a.try_claim('A_13_d0_L9'))
        del self.b.objs['q/claims/A_13_d0_L9.json']
        self.a._renew_once()
        self.assertFalse(self.a.owns('A_13_d0_L9'))

    def test_transient_503_put_keeps_lease_inside_window(self):
        """Regression (SM-BUG-13): 503 SlowDown on renew PUT is transient, not immediate lease_lost."""
        self.assertTrue(self.a.try_claim('A_13_d0_L10'))

        class SlowDown(s3_queue.ClientError):
            def __init__(self):
                super().__init__({'Error': {'Code': 'SlowDown'}, 'ResponseMetadata': {'HTTPStatusCode': 503}}, 'PutObject')
                self.response = {'Error': {'Code': 'SlowDown'}, 'ResponseMetadata': {'HTTPStatusCode': 503}}

        orig_put = self.b.put_object
        self.b.put_object = lambda **kw: (_ for _ in ()).throw(SlowDown())
        try:
            self.a._renew_once()
        finally:
            self.b.put_object = orig_put
        self.assertTrue(self.a.owns('A_13_d0_L10'))

    def test_mark_done_does_not_delete_successor_claim(self):
        """Regression (SM-BUG-13): stale mark_done must not delete another session's claim."""
        self.assertTrue(self.a.try_claim('A_13_d0_L11'))
        key = 'q/claims/A_13_d0_L11.json'
        body = json.loads(self.b.objs[key][0])
        body['ts'] = 0
        self.b.objs[key] = (json.dumps(body).encode(), '"stale"')
        self.assertTrue(self.c.try_claim('A_13_d0_L11'))
        # Node a still thinks it owns the task locally and calls mark_done.
        self.a.mark_done('A_13_d0_L11', {'case': 'A', 't': 13, 'delta': 0, 'L': 11})
        self.assertIn(key, self.b.objs)
        self.assertEqual(json.loads(self.b.objs[key][0])['session'], self.c._session)

    def test_get_done_reads_the_marker_row_and_raises_on_a_bad_read(self):
        """get_done (read only by a PISOT_QCACHE_REUSE=0 worker to check how a cell was finished)."""
        self.assertIsNone(self.a.get_done('A_13_d0_L12'))
        self.assertTrue(self.a.try_claim('A_13_d0_L12'))
        row = {'case': 'A', 't': 13, 'delta': 0, 'L': 12, 'qcache_hit': False, 'qcache_reuse': False}
        self.a.mark_done('A_13_d0_L12', row)
        got = self.a.get_done('A_13_d0_L12')
        self.assertEqual({k: got[k] for k in row}, row)
        self.a._get_json_with_etag = lambda k: (_ for _ in ()).throw(s3_queue.S3Transient('timeout'))
        with self.assertRaises(s3_queue.S3Transient):
            self.a.get_done('A_13_d0_L12')

    def test_release_all_continues_after_transient_error(self):
        """Regression (SM-BUG-13): transient error releasing one cell must not strand remaining leases."""
        self.assertTrue(self.a.try_claim('A_13_d0_L1'))
        self.assertTrue(self.a.try_claim('A_13_d0_L2'))
        orig_get = self.a._get_json_with_etag
        calls = {'n': 0}

        def flaky(k):
            calls['n'] += 1
            if calls['n'] == 1:
                raise s3_queue.S3Transient('timeout')
            return orig_get(k)

        with mock.patch.object(self.a, '_get_json_with_etag', side_effect=flaky):
            self.a.release_all()
        self.assertFalse(self.a.owns('A_13_d0_L1'))
        self.assertFalse(self.a.owns('A_13_d0_L2'))
        # Second claim was cleanly expired despite first failing.
        b2 = json.loads(self.b.objs['q/claims/A_13_d0_L2.json'][0])
        self.assertEqual(b2['ts'], 0)


class WhyTheLibraryIsNotUsed(unittest.TestCase):
    """2026-12-26: six nodes logged 'S3 calls go through the aws command' and the piece queue
    then said boto3 was needed, and nothing said why boto3 could not be imported."""

    def _queue_without_boto3(self, error, lib_dir):
        err = io.StringIO()
        with mock.patch.object(s3_queue, 'boto3', None), \
                mock.patch.object(s3_queue, 'BOTO3_IMPORT_ERROR', error), \
                mock.patch.object(s3_queue, 'AWS_LIB_DIR', lib_dir), \
                mock.patch.object(s3_queue, '_aws_bin', return_value=sys.executable), \
                contextlib.redirect_stderr(err):
            S3WorkQueue('s3://b/q')
        return err.getvalue()

    def test_a_failed_import_is_logged_with_its_reason_and_the_search_path(self):
        said = self._queue_without_boto3("ModuleNotFoundError: No module named 'boto3'", '/nope/aws_lib')
        self.assertIn("ModuleNotFoundError: No module named 'boto3'", said)
        self.assertIn('PISOT_AWS_LIB_DIR=/nope/aws_lib (missing, not on sys.path)', said)
        self.assertIn('using the aws command', said)

    def test_the_facts_name_the_folder_when_it_is_there_and_on_the_path(self):
        d = tempfile.mkdtemp()
        with mock.patch.object(s3_queue, 'AWS_LIB_DIR', d), mock.patch.object(sys, 'path', [d]):
            self.assertIn(f'PISOT_AWS_LIB_DIR={d} (exists, on sys.path)', s3_queue.import_facts())
        with mock.patch.object(s3_queue, 'AWS_LIB_DIR', ''):
            self.assertIn('PISOT_AWS_LIB_DIR not set', s3_queue.import_facts())


class CliHeadClassification(unittest.TestCase):
    """CLI _head must treat 404/254-empty as absent and network/5xx errors as S3Transient."""

    def _cli_queue(self):
        with mock.patch.object(s3_queue, 'boto3', None), \
                mock.patch.object(s3_queue, '_aws_bin', return_value=sys.executable), \
                contextlib.redirect_stderr(io.StringIO()):
            return S3WorkQueue('s3://b/q')

    def test_cli_head_absent_vs_transient(self):
        q = self._cli_queue()
        with mock.patch.object(s3_queue.subprocess, 'run',
                               return_value=mock.Mock(returncode=254, stdout='', stderr='')):
            self.assertIsNone(q._head('q/k'))
        with mock.patch.object(s3_queue.subprocess, 'run',
                               return_value=mock.Mock(returncode=254, stdout='', stderr='An error occurred (404) Not Found')):
            self.assertIsNone(q._head('q/k'))
        with mock.patch.object(s3_queue.subprocess, 'run',
                               return_value=mock.Mock(returncode=255, stdout='', stderr='Could not connect')):
            with self.assertRaises(s3_queue.S3Transient):
                q._head('q/k')
        with mock.patch.object(s3_queue.subprocess, 'run',
                               return_value=mock.Mock(returncode=254, stdout='', stderr='An error occurred (503) SlowDown')):
            with self.assertRaises(s3_queue.S3Transient):
                q._head('q/k')

    def test_get_json_with_etag_raises_transient_on_auth_decode_or_cli_body_timeout(self):
        q = self._cli_queue()
        with mock.patch.object(q, '_head', return_value='"e1"'), \
                mock.patch.object(q, '_get_json', return_value=None):
            with self.assertRaises(s3_queue.S3Transient):
                q._get_json_with_etag('q/k')

        class FakeErr(Exception):
            def __init__(self, code, status):
                self.response = {'Error': {'Code': code}, 'ResponseMetadata': {'HTTPStatusCode': status}}

        class BotoStub:
            def __init__(self, exc=None, body=b''):
                self._exc, self._body = exc, body

            def get_object(self, **kw):
                if self._exc is not None:
                    raise self._exc
                return {'Body': io.BytesIO(self._body), 'ETag': '"e1"'}

        with mock.patch.object(s3_queue, 'ClientError', FakeErr):
            for err in (FakeErr('AccessDenied', 403), FakeErr('ExpiredToken', 400)):
                q.s3 = BotoStub(exc=err)
                with self.assertRaises(s3_queue.S3Transient):
                    q._get_json_with_etag('q/k')
            q.s3 = BotoStub(body=b'{not json')
            with self.assertRaises(s3_queue.S3Transient):
                q._get_json_with_etag('q/k')
            q.s3 = BotoStub(exc=FakeErr('NoSuchKey', 404))
            self.assertEqual(q._get_json_with_etag('q/k'), (None, None))


if __name__ == '__main__':
    unittest.main()
