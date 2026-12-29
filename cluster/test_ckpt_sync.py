"""Portable checkpoints: a successor resumes from the furthest copy.

Run:  python3 -m unittest cluster/test_ckpt_sync.py -v
"""
import io, json, os, shutil, subprocess, sys, tempfile, time, types, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import s3_queue  # noqa: E402
from s3_queue import S3WorkQueue
from ckpt_sync import CheckpointSync

KEY = ('A', 13, 0, 7)


class NoSuchKey(s3_queue.ClientError):
    """What S3 answers for an object that is not there."""
    def __init__(self, key):
        super().__init__({'Error': {'Code': 'NoSuchKey', 'Message': key}}, 'GetObject')
        self.response = {'Error': {'Code': 'NoSuchKey'}}


class FakeS3:
    """Shared in-memory bucket: two queues on it are two nodes."""
    def __init__(self):
        self.objs = {}

    def put_object(self, Bucket, Key, Body, **kw):
        self.objs[Key] = bytes(Body)

    def get_object(self, Bucket, Key):
        if Key not in self.objs:
            raise NoSuchKey(Key)
        return {'Body': io.BytesIO(self.objs[Key]), 'ETag': '"x"'}

    def list_objects_v2(self, **kw):
        return {'Contents': []}


def fake_qs(ckpt_dir):
    """The slice of q_search that CheckpointSync uses, rooted at ckpt_dir."""
    qs = types.SimpleNamespace(ENUM_Q_VERSION=3)
    qs._split_state_path = lambda c, t, d, L: os.path.join(ckpt_dir, f'split_{c}_t{t}_d{d}_L{L}.json')
    qs._surv_path = lambda c, t, d, L: os.path.join(ckpt_dir, f'surv_{c}_t{t}_d{d}_L{L}.jsonl')
    qs._parts_dir = lambda c, t, d, L: os.path.join(ckpt_dir, f'qparts_{c}_t{t}_d{d}_L{L}')
    qs._enum_q_mode = lambda c, d: f'{c}{d}'
    def archive(c, t, d, L, reason):
        dest = os.path.join(ckpt_dir, 'archived', f'{c}_t{t}_d{d}_L{L}_{reason}_{time.time_ns()}')
        os.makedirs(dest)
        for p in (qs._split_state_path(c, t, d, L), qs._surv_path(c, t, d, L),
                  qs._parts_dir(c, t, d, L)):
            if os.path.exists(p):
                shutil.move(p, os.path.join(dest, os.path.basename(p)))
        return dest
    qs._archive_split = archive
    return qs


class OnceS3(FakeS3):
    """FakeS3 that honours IfNoneMatch='*' like S3 conditional writes."""
    def put_object(self, Bucket, Key, Body, **kw):
        if kw.get('IfNoneMatch') == '*' and Key in self.objs:
            raise s3_queue.ClientError({"Error": {"Code": "PreconditionFailed"}}, "PutObject")
        self.objs[Key] = bytes(Body)


class Node:
    def __init__(self, bucket, name):
        self.dir = tempfile.mkdtemp(prefix=f'ckpt_{name}_')
        self.qs = fake_qs(self.dir)
        q = S3WorkQueue('s3://b/queue/t12-13', client=bucket, host=name)
        self.sync = CheckpointSync(q, self.qs, trace_k=2, host=name)

    def write(self, nodes, subtasks, surv_rows, extra_sidecar=0, parts=('p1',),
              enum_version=3, complete=False):
        st = {'case': 'A', 't': 13, 'delta': 0, 'L': 7, 'enum_version': enum_version,
              'trace_k': 2, 'mode': 'A0', 'queue': [[1, 2]] * 5, 'subtasks_done': subtasks,
              'nodes_total': nodes, 'survivors': [], 'surv_count': surv_rows,
              'complete': complete}
        with open(self.qs._split_state_path(*KEY), 'w') as f:
            json.dump(st, f)
        with open(self.qs._surv_path(*KEY), 'w') as f:
            for i in range(surv_rows + extra_sidecar):
                f.write(json.dumps({'q': i}) + '\n')
        pd = self.qs._parts_dir(*KEY)
        os.makedirs(pd, exist_ok=True)
        for p in parts:
            with open(os.path.join(pd, p + '.txt'), 'w') as f:
                f.write(f'{p}-lines\n')

    def state(self):
        return self.sync.local_state(KEY)

    def sidecar(self):
        with open(self.qs._surv_path(*KEY)) as f:
            return [ln for ln in f if ln.strip()]


class CheckpointSyncTest(unittest.TestCase):
    def setUp(self):
        self.bucket = FakeS3()
        self.e1 = Node(self.bucket, 'e1')
        self.e2 = Node(self.bucket, 'e2')

    def test_successor_resumes_from_stranded_copy(self):
        self.e1.write(nodes=900, subtasks=321, surv_rows=4, parts=('a', 'b'))
        self.assertEqual(self.e1.sync.push(KEY), 'pushed')
        self.assertEqual(self.e2.sync.pull_if_further(KEY), 'pulled')
        self.assertEqual(self.e2.state()['nodes_total'], 900)
        self.assertEqual(len(self.e2.sidecar()), 4)
        self.assertEqual(sorted(os.listdir(self.e2.qs._parts_dir(*KEY))), ['a.txt', 'b.txt'])

    def test_lagging_local_copy_is_archived_not_deleted(self):
        self.e1.write(nodes=900, subtasks=321, surv_rows=4)
        self.e1.sync.push(KEY)
        self.e2.write(nodes=100, subtasks=40, surv_rows=1, parts=('old',))
        self.assertEqual(self.e2.sync.pull_if_further(KEY), 'pulled')
        arch = os.path.join(self.e2.dir, 'archived')
        (sub,) = os.listdir(arch)
        with open(os.path.join(arch, sub, os.path.basename(self.e2.qs._split_state_path(*KEY)))) as f:
            self.assertEqual(json.load(f)['nodes_total'], 100)
        self.assertEqual(self.e2.state()['nodes_total'], 900)

    def test_further_local_copy_is_kept(self):
        self.e1.write(nodes=100, subtasks=40, surv_rows=1)
        self.e1.sync.push(KEY)
        self.e2.write(nodes=900, subtasks=321, surv_rows=4)
        self.assertEqual(self.e2.sync.pull_if_further(KEY), 'kept_local')
        self.assertEqual(self.e2.state()['nodes_total'], 900)
        self.assertFalse(os.path.exists(os.path.join(self.e2.dir, 'archived')))

    def test_push_never_overwrites_a_further_remote(self):
        self.e1.write(nodes=900, subtasks=321, surv_rows=4)
        self.e1.sync.push(KEY)
        self.e2.write(nodes=100, subtasks=40, surv_rows=1)
        self.assertEqual(self.e2.sync.push(KEY), 'remote_ahead')
        self.assertEqual(self.e2.sync.remote_meta(KEY)['nodes_total'], 900)

    def test_sidecar_is_cut_to_the_recorded_count(self):
        # Survivors appended after the last split save must not travel with it.
        self.e1.write(nodes=900, subtasks=321, surv_rows=4, extra_sidecar=3)
        self.e1.sync.push(KEY)
        self.e2.sync.pull_if_further(KEY)
        self.assertEqual(len(self.e2.sidecar()), 4)

    def test_short_sidecar_is_never_shipped(self):
        self.e1.write(nodes=900, subtasks=321, surv_rows=4)
        with open(self.e1.qs._surv_path(*KEY), 'w') as f:
            f.write('{"q": 0}\n')
        self.assertIsNone(self.e1.sync.snapshot(KEY))
        self.assertEqual(self.e1.sync.push(KEY), 'nothing')

    def test_research_switch_checkpoints_never_mix(self):
        # A checkpoint made with a cut on is a different tree: a node with the
        # cut off must not resume it, and the other way round.
        self.e1.qs.research_settings = lambda: 'ENUM_Q_CUBE_PAIR=2'
        self.e1.write(nodes=900, subtasks=321, surv_rows=4)
        self.assertEqual(self.e1.sync.push(KEY), 'pushed')
        self.assertEqual(self.e1.sync.remote_meta(KEY)['research'], 'ENUM_Q_CUBE_PAIR=2')
        self.assertEqual(self.e2.sync.pull_if_further(KEY), 'incompatible')
        self.assertIsNone(self.e2.state())
        e3 = Node(self.bucket, 'e3')
        e3.qs.research_settings = lambda: 'ENUM_Q_CUBE_PAIR=2'
        self.assertEqual(e3.sync.pull_if_further(KEY), 'pulled')
        e4 = Node(self.bucket, 'e4')
        e4.qs.research_settings = lambda: 'ENUM_Q_CUBE_PAIR=1'
        self.assertEqual(e4.sync.pull_if_further(KEY), 'incompatible')

    def test_checkpoints_without_research_field_stay_compatible(self):
        # Every checkpoint pushed before this field existed was made with no
        # research switch, and proof nodes keep resuming them.
        self.e1.write(nodes=900, subtasks=321, surv_rows=4)
        self.e1.sync.push(KEY)
        self.assertNotIn('research', self.e1.sync.remote_meta(KEY))
        self.e2.qs.research_settings = lambda: ''
        self.assertEqual(self.e2.sync.pull_if_further(KEY), 'pulled')

    def test_put_blob_once_creates_only_once(self):
        bucket = OnceS3()
        a = S3WorkQueue('s3://b/queue/t12-13/test-runs/r1', client=bucket, host='a')
        b = S3WorkQueue('s3://b/queue/t12-13/test-runs/r1', client=bucket, host='b')
        self.assertTrue(a.put_blob_once('run_settings.json', b'{"x": 1}'))
        self.assertFalse(b.put_blob_once('run_settings.json', b'{"x": 2}'))
        self.assertEqual(b.get_blob('run_settings.json'), b'{"x": 1}')

    def test_incompatible_remote_is_ignored(self):
        self.e1.write(nodes=900, subtasks=321, surv_rows=4, enum_version=2)
        self.e1.sync.push(KEY)
        self.assertEqual(self.e2.sync.pull_if_further(KEY), 'incompatible')
        self.assertIsNone(self.e2.state())

    def test_tampered_tarball_is_rejected(self):
        self.e1.write(nodes=900, subtasks=321, surv_rows=4)
        self.e1.sync.push(KEY)
        tar_key = 'queue/t12-13/ckpt/A_13_d0_L7.tar.gz'
        self.bucket.objs[tar_key] = self.bucket.objs[tar_key][:-10] + b'0' * 10
        self.e2.write(nodes=100, subtasks=40, surv_rows=1)
        self.assertEqual(self.e2.sync.pull_if_further(KEY), 'bad_blob')
        self.assertEqual(self.e2.state()['nodes_total'], 100)

    def test_deep_specs_move_intact(self):
        # Specs deeper than E1..E3, plain and with a resume cursor (PISOT_SPLIT_DEPTH).
        deep = [[[9, 9], [30, 30], [50, 50], [40, 44], [1, None]],
                {'ranges': [[9, 9], [30, 30], [50, 50], [45, 45], [12, 12], [3, 3]],
                 'resume': [9, 30, 50, 45, 12, 3, 1]}]
        self.e1.write(nodes=900, subtasks=700, surv_rows=2)
        p = self.e1.qs._split_state_path(*KEY)
        with open(p) as f:
            st = json.load(f)
        st['queue'] = deep
        with open(p, 'w') as f:
            json.dump(st, f)
        self.assertEqual(self.e1.sync.push(KEY), 'pushed')
        self.assertEqual(self.e2.sync.pull_if_further(KEY), 'pulled')
        self.assertEqual(self.e2.state()['queue'], deep)

    def test_metadata_that_cannot_be_read_is_not_missing_metadata(self):
        self.e1.write(nodes=100, subtasks=40, surv_rows=1)
        self.e1.sync.push(KEY)
        self.e2.write(nodes=900, subtasks=321, surv_rows=4)
        name, real = 'queue/t12-13/ckpt/A_13_d0_L7.json', self.bucket.get_object
        before = dict(self.bucket.objs)

        def denied(**kw):
            raise s3_queue.ClientError({'Error': {'Code': 'AccessDenied'}}, 'GetObject')

        def bare_404(**kw):                 # what the library makes of a 404 without a body
            raise s3_queue.ClientError({'Error': {'Code': '404', 'Message': 'Not Found'}}, 'GetObject')

        def times_out(**kw):
            raise TimeoutError('read timed out')
        for fault in (denied, bare_404, times_out, b'', b'{"nodes_total": 1', b'[]', b'{}'):
            if isinstance(fault, bytes):
                self.bucket.objs[name] = fault
            else:
                self.bucket.get_object = fault
            now = dict(self.bucket.objs)
            for call in (self.e2.sync.pull_if_further, self.e2.sync.import_evidence, self.e2.sync.push):
                with self.assertRaises((s3_queue.S3Transient, ValueError)):
                    call(KEY)
            self.assertEqual(self.bucket.objs, now)                     # nothing was replaced
            self.bucket.objs, self.bucket.get_object = dict(before), real
        self.assertEqual(self.e2.sync.push(KEY), 'pushed')

    def test_read_blob_with_the_aws_command(self):
        q = S3WorkQueue('s3://b/q', client=self.bucket)
        q.s3, q.aws = None, 'aws'

        def answers(code, stderr='', body=b''):
            def run(cmd, **kw):
                if code is None:
                    raise subprocess.TimeoutExpired(cmd, 60)
                with open(cmd[-1], 'wb') as f:
                    f.write(body)
                return subprocess.CompletedProcess(cmd, code, None, stderr)
            return mock.patch.object(s3_queue.subprocess, 'run', run)
        with answers(0, body=b'x'):
            self.assertEqual(q.read_blob('a'), b'x')
        with answers(254, 'An error occurred (NoSuchKey) when calling the GetObject operation: ...'):
            self.assertIsNone(q.read_blob('a'))
        for bad in (answers(254, 'An error occurred (AccessDenied) when calling ...'),
                    answers(254, 'An error occurred (404) when calling the GetObject operation: Not Found'), answers(255, 'Could not connect'), answers(None)):
            with bad, self.assertRaises(s3_queue.S3Transient):
                q.read_blob('a')

    def test_no_remote(self):
        self.assertEqual(self.e2.sync.pull_if_further(KEY), 'no_remote')

    def test_stale_push_metadata_fails_cas_when_remote_advanced_mid_push(self):
        """Regression (SM-BUG-10): stale writer cannot overwrite newer metadata after ETag changes."""
        class ETagS3(FakeS3):
            def __init__(self):
                super().__init__()
                self.etags = {}
                self.seq = 0

            def put_object(self, Bucket, Key, Body, IfMatch=None, IfNoneMatch=None, **kw):
                cur = self.etags.get(Key)
                if IfNoneMatch == '*' and Key in self.objs:
                    raise s3_queue.ClientError({'Error': {'Code': 'PreconditionFailed'}}, 'PutObject')
                if IfMatch is not None and cur != IfMatch:
                    raise s3_queue.ClientError({'Error': {'Code': 'PreconditionFailed'}}, 'PutObject')
                self.seq += 1
                self.objs[Key] = bytes(Body)
                self.etags[Key] = f'"e{self.seq}"'

            def get_object(self, Bucket, Key):
                if Key not in self.objs:
                    raise NoSuchKey(Key)
                return {'Body': io.BytesIO(self.objs[Key]), 'ETag': self.etags[Key]}

        bkt = ETagS3()
        n1 = Node(bkt, 'n1')
        n2 = Node(bkt, 'n2')
        n1.write(nodes=100, subtasks=10, surv_rows=1)
        self.assertEqual(n1.sync.push(KEY), 'pushed')
        n1.write(nodes=200, subtasks=20, surv_rows=2)
        n2.write(nodes=800, subtasks=80, surv_rows=4)
        # Simulate n2 pushing between n1's remote_meta read and n1's metadata put.
        orig_tar = n1.sync._tar_name
        raced = {'done': False}

        def interleave(k):
            if not raced['done']:
                raced['done'] = True
                self.assertEqual(n2.sync.push(k), 'pushed')
            return orig_tar(k)

        with mock.patch.object(n1.sync, '_tar_name', side_effect=interleave):
            self.assertEqual(n1.sync.push(KEY), 'failed')
        self.assertEqual(n2.sync.remote_meta(KEY)['nodes_total'], 800)

    def test_bad_blob_allows_next_push_to_replace_and_recover(self):
        """Regression (SM-BUG-10 / M1): after bad_blob, next push replaces tarball + metadata."""
        bkt = FakeS3()
        n1 = Node(bkt, 'n1')
        n2 = Node(bkt, 'n2')
        n1.write(nodes=800, subtasks=80, surv_rows=4)
        self.assertEqual(n1.sync.push(KEY), 'pushed')
        tar_k = f'{n1.sync.q.prefix}/ckpt/A_13_d0_L7.tar.gz'
        bkt.objs[tar_k] = b'corrupt'
        n2.write(nodes=300, subtasks=30, surv_rows=2)
        self.assertEqual(n2.sync.pull_if_further(KEY), 'bad_blob')
        self.assertEqual(n2.sync.push(KEY), 'pushed')
        n3 = Node(bkt, 'n3')
        self.assertEqual(n3.sync.pull_if_further(KEY), 'pulled')


if __name__ == '__main__':
    unittest.main()
