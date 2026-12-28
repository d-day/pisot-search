"""The pinned AWS library for the nodes: installing it (cluster/node/aws_lib.py), and the
work queue talking to S3 through it.

Run:  python3 -m unittest cluster.test_aws_lib -v

The Queue tests need the real library and are skipped without it. To run them (CI does):
  PISOT_AWS_LIB_DIR=$(python3 cluster/node/aws_lib.py --root /tmp/aws_lib) \\
      python3 -m unittest cluster.test_aws_lib -v
They use a small S3 stand-in on this machine: no cloud, no credentials.
"""
import hashlib
import http.server
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'node'))
import aws_lib  # noqa: E402
import s3_queue  # noqa: E402
from s3_queue import S3Transient, S3WorkQueue  # noqa: E402


class PinnedList(unittest.TestCase):
    def test_every_package_has_a_version_and_a_hash(self):
        with open(aws_lib.LIST) as f:
            lines = [ln.strip() for ln in f if ln.strip() and not ln.startswith('#')]
        for ln in lines:
            self.assertRegex(ln, r'^[a-z0-9-]+==[0-9][0-9.]* --hash=sha256:[0-9a-f]{64}$')
        self.assertLessEqual({'boto3', 'botocore', 's3transfer', 'jmespath', 'urllib3'},
                             {ln.split('==')[0] for ln in lines})


# Stands in for python: `-m pip install ... --target DIR` makes DIR, `-c` is the check.
FAKE_PYTHON = '''#!/bin/sh
echo "$*" | tr '\\n' ' ' >> "$FAKE_LOG"; echo >> "$FAKE_LOG"
if [ "$1" = -c ]; then [ -z "$FAKE_OLD" ] || { echo "PutObject has no IfNoneMatch" >&2; exit 1; }; echo "boto3 9.9"; exit 0; fi
[ -z "$FAKE_PIP_FAILS" ] || { echo "no network" >&2; exit 1; }
while [ $# -gt 0 ]; do [ "$1" = --target ] && mkdir -p "$2/boto3"; shift; done
'''


@unittest.skipIf(os.name == 'nt', 'nodes are Linux')
class Install(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = os.path.join(t.name, 'aws_lib')
        self.python = os.path.join(t.name, 'python')
        self.log = os.path.join(t.name, 'log')
        with open(self.python, 'w') as f:
            f.write(FAKE_PYTHON)
        os.chmod(self.python, 0o755)
        env = mock.patch.dict(os.environ, {'FAKE_LOG': self.log, 'FAKE_PIP_FAILS': '', 'FAKE_OLD': ''})
        env.start()
        self.addCleanup(env.stop)
        quiet = mock.patch.object(aws_lib, 'log')
        self.said = quiet.start()
        self.addCleanup(quiet.stop)

    def ensure(self, **kw):
        return aws_lib.ensure(self.root, python=self.python, **kw)

    def pips(self):
        try:
            with open(self.log) as f:
                return [ln for ln in f if ln.startswith('-m pip')]
        except OSError:
            return []

    def test_installs_once_from_the_hashed_list(self):
        dest = self.ensure()
        self.assertTrue(os.path.isdir(os.path.join(dest, 'boto3')))
        self.assertEqual(self.ensure(), dest)
        self.assertEqual(len(self.pips()), 1)
        for word in ('--require-hashes', '--no-deps', '--only-binary=:all:', aws_lib.LIST):
            self.assertIn(word, self.pips()[0])

    def test_a_changed_list_gets_its_own_folder(self):
        other = os.path.join(os.path.dirname(self.root), 'list.txt')
        with open(other, 'w') as f:
            f.write('boto3==9.9\n')
        self.assertNotEqual(self.ensure(), self.ensure(req=other))
        self.assertEqual(len(self.pips()), 2)

    def test_a_failure_gives_none_and_is_retried_later(self):
        os.environ['FAKE_PIP_FAILS'] = '1'
        self.assertIsNone(self.ensure())
        self.assertIn('no network', self.said.call_args[0][0])
        os.environ['FAKE_PIP_FAILS'] = ''
        self.assertIsNone(self.ensure())                 # too soon
        self.assertEqual(len(self.pips()), 1)
        self.assertIsNotNone(self.ensure(now=lambda: time.time() + aws_lib.RETRY_SEC + 1))

    def test_a_library_without_conditional_writes_is_refused(self):
        os.environ['FAKE_OLD'] = '1'
        self.assertIsNone(self.ensure())
        self.assertFalse(os.path.exists(aws_lib.folder(self.root)))

    def test_what_a_cut_off_install_left_is_removed(self):
        os.makedirs(os.path.join(self.root, 'tmp', 'half'))
        self.assertFalse(os.path.exists(os.path.join(self.ensure(), 'half')))

    def test_two_starts_at_once_install_once(self):
        out = []
        threads = [threading.Thread(target=lambda: out.append(self.ensure())) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(set(out)), 1)
        self.assertIsNotNone(out[0])
        self.assertEqual(len(self.pips()), 1)

    def test_the_command_prints_only_the_folder(self):
        with mock.patch.object(aws_lib, 'ensure', return_value='/x/y'), mock.patch('builtins.print') as p:
            self.assertEqual(aws_lib.main(['--root', self.root]), 0)
        p.assert_called_once_with('/x/y')
        with mock.patch.object(aws_lib, 'ensure', return_value=None), mock.patch('builtins.print') as p:
            self.assertEqual(aws_lib.main(['--root', self.root]), 1)
        p.assert_not_called()


class FakeS3(http.server.BaseHTTPRequestHandler):
    """The S3 calls the queue makes, with S3's conditional writes. Lists two keys a page."""
    protocol_version = 'HTTP/1.1'
    objs, lock, broken, bare = {}, threading.Lock(), False, False

    def log_message(self, *a):
        pass

    def _send(self, code, body=b'', **headers):
        self.send_response(code)
        for k, v in headers.items():
            self.send_header(k.replace('_', '-'), v)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def _error(self, code, name):
        self._send(code, f'<Error><Code>{name}</Code></Error>'.encode())

    def _body(self):
        if self.headers.get('Transfer-Encoding') != 'chunked':
            raw = self.rfile.read(int(self.headers.get('Content-Length') or 0))
            if 'aws-chunked' not in self.headers.get('Content-Encoding', ''):
                return raw
            out, rest = b'', raw
            while True:
                size, _, rest = rest.partition(b'\r\n')
                n = int(size.split(b';')[0], 16)
                if n == 0:
                    return out
                out, rest = out + rest[:n], rest[n + 2:]
        out = b''
        while True:
            n = int(self.rfile.readline().split(b';')[0], 16)
            if n == 0:
                while self.rfile.readline().strip():
                    pass
                return out
            out += self.rfile.read(n)
            self.rfile.readline()

    def _key(self):
        return urllib.parse.unquote(urllib.parse.urlsplit(self.path).path).split('/', 2)[2]

    def do_PUT(self):
        body, key = self._body(), self._key()
        if FakeS3.broken:
            self.close_connection = True
            return
        with self.lock:
            cur = self.objs.get(key)
            if self.headers.get('If-None-Match') == '*' and cur is not None:
                return self._error(412, 'PreconditionFailed')
            want = self.headers.get('If-Match')
            if want and (cur is None or cur[1] != want):
                return self._error(412, 'PreconditionFailed')
            tag = '"' + hashlib.md5(body).hexdigest() + '"'
            self.objs[key] = (body, tag)
        self._send(200, ETag=tag)

    def do_GET(self):
        if FakeS3.broken:
            self.close_connection = True
            return
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query, keep_blank_values=True)
        if 'list-type' in q:
            return self._list(q)
        cur = self.objs.get(self._key())
        if FakeS3.bare:
            return self._send(404)
        if cur is None:
            return self._error(404, 'NoSuchKey')
        self._send(200, cur[0], ETag=cur[1])
    do_HEAD = do_GET

    def _list(self, q):
        prefix, after = q.get('prefix', [''])[0], q.get('continuation-token', [''])[0]
        keys = sorted(k for k in self.objs if k.startswith(prefix) and k > after)
        page, more = keys[:2], len(keys) > 2
        rows = ''.join(f'<Contents><Key>{k}</Key><LastModified>2026-12-25T00:00:00.000Z</LastModified>'
                       f'<ETag>{self.objs[k][1]}</ETag></Contents>' for k in page)
        nxt = f'<NextContinuationToken>{page[-1]}</NextContinuationToken>' if more else ''
        self._send(200, f'<ListBucketResult><IsTruncated>{str(more).lower()}</IsTruncated>{nxt}{rows}'
                        '</ListBucketResult>'.encode(), Content_Type='application/xml')

    def do_DELETE(self):
        self.objs.pop(self._key(), None)
        self._send(204)


@unittest.skipUnless(s3_queue.AWS_LIB_DIR, 'set PISOT_AWS_LIB_DIR to the pinned library')
class Queue(unittest.TestCase):
    def setUp(self):
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), FakeS3)
        self.server.daemon_threads = True
        FakeS3.objs, FakeS3.broken, FakeS3.bare = {}, False, False
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.env = {'AWS_ENDPOINT_URL': f'http://127.0.0.1:{self.server.server_port}',
                    'AWS_ACCESS_KEY_ID': 'x', 'AWS_SECRET_ACCESS_KEY': 'x', 'AWS_DEFAULT_REGION': 'us-east-2',
                    'AWS_CONFIG_FILE': os.devnull, 'AWS_SHARED_CREDENTIALS_FILE': os.devnull,
                    'NO_PROXY': '127.0.0.1', 'no_proxy': '127.0.0.1'}
        env = mock.patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)
        # The aws command must not be used at all.
        run = mock.patch.object(s3_queue.subprocess, 'run', side_effect=AssertionError('started a program'))
        run.start()
        self.addCleanup(run.stop)
        self.a, self.b = self.queue('a'), self.queue('b')

    def queue(self, host):
        q = S3WorkQueue('s3://bucket/q', host=host)
        q._hb = object()          # no heartbeat thread
        return q

    def test_the_pinned_library_is_the_one_in_use(self):
        self.assertTrue(s3_queue._pinned())
        cfg = self.a.s3.meta.config
        self.assertEqual((cfg.connect_timeout, cfg.read_timeout), (15, 15))
        self.assertEqual(cfg.retries['total_max_attempts'], 2)

    def test_a_cell_from_claim_to_done(self):
        self.a.verify_access()
        self.assertTrue(self.a.try_claim('A_8_d0_L3'))
        self.assertFalse(self.b.try_claim('A_8_d0_L3'))
        self.a._renewed['A_8_d0_L3'] = 0
        time.sleep(1.1)                                  # a new time stamp, so a new ETag
        self.a._renew_once()
        self.assertGreater(self.a._renewed['A_8_d0_L3'], 0)
        self.a.mark_done('A_8_d0_L3', {'x': 1})
        self.assertEqual(self.b.list_done(), {'A_8_d0_L3'})
        self.assertNotIn('q/claims/A_8_d0_L3.json', FakeS3.objs)
        self.assertFalse(self.b.try_claim('A_8_d0_L3'))
        self.assertEqual(self.b.try_claim_info('A_8_d0_L3').get('reason'), 'done')

    def test_a_released_or_stale_claim_can_be_taken_once(self):
        self.assertTrue(self.a.try_claim('A_8_d0_L3'))
        self.a.release_all()
        self.assertEqual(self.b.try_claim_info('A_8_d0_L3')['kind'], 'steal')
        self.assertFalse(self.a.try_claim('A_8_d0_L3'))

    def test_only_one_of_many_wins_a_claim(self):
        queues = [self.queue(f'n{i}') for i in range(12)]
        for cell in ('A_8_d0_L2', 'A_8_d0_L3', 'B_8_d0_L2'):
            gate, won = threading.Barrier(len(queues)), []

            def go(q):
                gate.wait()
                if q.try_claim(cell):
                    won.append(q.host)
            threads = [threading.Thread(target=go, args=(q,)) for q in queues]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(len(won), 1)

    def test_a_long_listing_and_a_checkpoint_come_back_whole(self):
        for i in range(5):
            self.assertTrue(self.a._put(f'q/done/c{i}.json', b'{}'))
        self.assertEqual(self.b.list_done(), {f'c{i}' for i in range(5)})
        blob = os.urandom(3 << 20)
        self.assertTrue(self.a.put_blob('ckpt/x.tar.gz', blob))
        self.assertEqual(self.b.get_blob('ckpt/x.tar.gz'), blob)
        self.assertEqual(self.b.read_blob('ckpt/x.tar.gz'), blob)
        self.assertIsNone(self.b.read_blob('ckpt/none.json'))
        self.assertTrue(self.a.put_blob_once('one.json', b'1'))
        self.assertFalse(self.b.put_blob_once('one.json', b'2'))

    def test_a_404_that_names_nothing_is_not_a_missing_object(self):
        self.assertTrue(self.a.put_blob('ckpt/x.json', b'1'))
        FakeS3.bare = True
        with self.assertRaises(S3Transient):
            self.b.read_blob('ckpt/x.json')
        FakeS3.bare = False
        self.assertEqual(self.b.read_blob('ckpt/x.json'), b'1')

    def test_a_dropped_connection_is_not_a_refusal(self):
        self.assertTrue(self.a.try_claim('A_8_d0_L3'))
        FakeS3.broken = True
        with self.assertRaises(S3Transient):
            self.a._put('q/x.json', b'1')
        self.assertFalse(self.a.put_blob_once('one.json', b'1'))
        with self.assertRaises(S3Transient):
            self.a.read_blob('one.json')
        self.assertFalse(self.b.try_claim('A_8_d0_L2'))
        self.a._renew_once()
        self.assertTrue(self.a.owns('A_8_d0_L3'))        # kept: nothing says it was taken
        self.a.release_all()                             # and a stop does not crash

    def test_the_log_says_which_way_calls_went(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); from s3_queue import S3WorkQueue\n"
                "q = S3WorkQueue('s3://bucket/q'); q.put_blob('a', b'1'); q.get_blob('a')\n")
        mock.patch.stopall()
        p = subprocess.Popen([sys.executable, '-c', code, HERE], text=True, stderr=subprocess.PIPE,
                             stdout=subprocess.PIPE, env=dict(os.environ, **self.env, PISOT_AWS_LIB='1'))
        out, err = p.communicate(timeout=60)
        self.assertEqual((p.returncode, out), (0, ''))
        self.assertRegex(err, r'S3 calls go through boto3 [\d.]+, pinned')
        self.assertTrue(re.search(r'pinned: 2 calls, ', err), err)


if __name__ == '__main__':
    unittest.main()
