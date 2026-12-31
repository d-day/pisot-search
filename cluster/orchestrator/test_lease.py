"""Tests for cluster/orchestrator/lease.py (PR 5, FULL-ORCHESTRATION)."""
import copy
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import lease as L


class FakeLeaseBackend:
    """In-memory S3 object supporting IfNoneMatch='*' and IfMatch=<etag>."""

    def __init__(self):
        self.doc = None
        self.etag = None
        self.seq = 0
        self.fail_get = False

    def get(self):
        if self.fail_get:
            raise L.LeaseError('S3 outage')
        return copy.deepcopy(self.doc), self.etag

    def put_conditional(self, doc, if_none_match=None, if_match=None):
        if if_none_match == '*' and self.doc is not None:
            return False, None
        if if_match is not None and self.etag != if_match:
            return False, None
        self.seq += 1
        self.doc = copy.deepcopy(doc)
        self.etag = f'"etag-{self.seq}"'
        return True, self.etag


class LeaseTest(unittest.TestCase):
    def test_acquire_renew_contention_takeover_and_release(self):
        b = FakeLeaseBackend()
        a = L.Lease('oci-free-micro', b, ttl_sec=420, session='s1')
        c = L.Lease('local-pc', b, ttl_sec=420, session='s2')

        self.assertTrue(a.acquire_or_renew(now=1000, mono=10.0))
        self.assertFalse(c.acquire_or_renew(now=1010, mono=20.0))
        self.assertEqual(c.lease_owner, 'oci-free-micro')

        # Renew by owner succeeds.
        self.assertTrue(a.acquire_or_renew(now=1100, mono=110.0))
        # Not yet expired even slightly past expires_ts (within CLOCK_SKEW_SEC).
        self.assertFalse(c.acquire_or_renew(now=1520 + 10, mono=530.0))
        # After expiry + skew, standby takes over cleanly.
        self.assertTrue(c.acquire_or_renew(now=1520 + 20, mono=540.0))
        self.assertTrue(c.is_active)
        # Old owner is demoted when it tries to renew.
        self.assertFalse(a.acquire_or_renew(now=1550, mono=560.0))
        self.assertFalse(a.is_active)

        # Graceful release sets expires_ts=0 so another host acquires immediately.
        self.assertTrue(c.release(now=1560))
        self.assertFalse(c.is_active)
        self.assertEqual(b.doc['expires_ts'], 0)
        self.assertTrue(a.acquire_or_renew(now=1561, mono=571.0))

    def test_sleep_wake_clock_jump_fails_fencing(self):
        b = FakeLeaseBackend()
        a = L.Lease('local-pc', b, ttl_sec=420, session='s1')
        self.assertTrue(a.acquire_or_renew(now=1000, mono=10.0))
        self.assertTrue(a.is_fenced_ok(now=1050, mono=60.0))
        # Laptop slept 120 s (wall jumped 120 s, monotonic stayed paused).
        self.assertFalse(a.is_fenced_ok(now=1170, mono=60.0))

    def test_transient_error_demotes_active(self):
        b = FakeLeaseBackend()
        a = L.Lease('oci-free-micro', b, ttl_sec=420, session='s1')
        self.assertTrue(a.acquire_or_renew(now=1000, mono=10.0))
        b.fail_get = True
        self.assertFalse(a.acquire_or_renew(now=1100, mono=110.0))
        self.assertFalse(a.is_active)

    def test_conditional_write_probe_rejects_aws_cli_v1(self):
        fake = mock.Mock(returncode=0, stdout='aws-cli/1.22.34 Python/3.10', stderr='')
        with mock.patch.object(L.subprocess, 'run', return_value=fake):
            ok, reason = L.supports_conditional_writes()
        self.assertFalse(ok)
        self.assertIn('lacks conditional PutObject', reason)

        fake2 = mock.Mock(returncode=0, stdout='aws-cli/2.19.1 Python/3.12', stderr='')
        with mock.patch.object(L.subprocess, 'run', return_value=fake2):
            ok, reason = L.supports_conditional_writes()
        self.assertTrue(ok)
        self.assertIn('aws-cli 2.19.1', reason)

    def test_host_slug(self):
        self.assertEqual(L.host_slug('oci-free-micro'), 'oci_free_micro')
        self.assertEqual(L.host_slug('Drew PC!'), 'drew_pc')

    def test_cli_backend_get_reads_body_and_etag_in_single_call(self):
        """Regression (SM-BUG-01): CLI get() must use a temp outfile + --query ETag in one request."""
        backend = L.S3LeaseBackend('s3://bkt/leases/orchestrator.json', client=None)
        doc = {'v': 1, 'owner': 'host-a', 'session': 's1', 'expires_ts': 2000}
        cmds = []

        def fake_run(cmd, **kw):
            cmds.append(list(cmd))
            # Outfile is the positional arg right after --key <k>
            out_idx = cmd.index('--key') + 2
            with open(cmd[out_idx], 'w', encoding='utf-8') as f:
                L.json.dump(doc, f)
            return mock.Mock(returncode=0, stdout='"etag-atomic-1"\n', stderr='')

        with mock.patch.object(L.subprocess, 'run', side_effect=fake_run):
            got_doc, got_etag = backend.get()
        self.assertEqual(got_doc, doc)
        self.assertEqual(got_etag, '"etag-atomic-1"')
        self.assertEqual(len(cmds), 1, 'must not issue a second head-object call')
        self.assertNotIn('/dev/stdout', cmds[0])
        self.assertIn('--query', cmds[0])

    def test_cli_backend_timeout_and_bad_json_raise_lease_error(self):
        """Regression (SM-BUG-01): CLI timeouts and corrupt JSON wrap as LeaseError instead of crashing."""
        backend = L.S3LeaseBackend('s3://bkt/leases/orchestrator.json', client=None)
        with mock.patch.object(L.subprocess, 'run',
                               side_effect=L.subprocess.TimeoutExpired(['aws'], 30)):
            with self.assertRaises(L.LeaseError):
                backend.get()

        def bad_json_run(cmd, **kw):
            out_idx = cmd.index('--key') + 2
            with open(cmd[out_idx], 'w', encoding='utf-8') as f:
                f.write('{not-json')
            return mock.Mock(returncode=0, stdout='"etag-x"\n', stderr='')

        with mock.patch.object(L.subprocess, 'run', side_effect=bad_json_run):
            with self.assertRaises(L.LeaseError):
                backend.get()

    def test_demote_without_doc_clears_lease_owner(self):
        """Regression (SM-BUG-03): demotion on error/412 must not leave stale self as lease_owner."""
        b = FakeLeaseBackend()
        a = L.Lease('oci-free-micro', b, ttl_sec=420, session='s1')
        self.assertTrue(a.acquire_or_renew(now=1000, mono=10.0))
        self.assertEqual(a.lease_owner, 'oci-free-micro')
        b.fail_get = True
        self.assertFalse(a.acquire_or_renew(now=1100, mono=110.0))
        self.assertIsNone(a.lease_owner)
        self.assertIsNone(a.expires_ts)


if __name__ == '__main__':
    unittest.main()
