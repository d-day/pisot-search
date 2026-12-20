"""verify_access must fail loudly when the queue cannot be read.

Run:  python3 -m unittest cluster/test_s3_queue.py -v
"""
import os, stat, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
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


if __name__ == '__main__':
    unittest.main()
