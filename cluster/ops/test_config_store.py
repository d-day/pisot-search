"""Tests for cluster/ops/config_store.py (PR 4, FULL-ORCHESTRATION)."""
import os
import shutil
import sys
import tempfile
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import config_store as CS

LIVE_53_KEYS = {
    'AWS_INSTANCE_PROFILE', 'AWS_INSTANCE_TYPE', 'AWS_KEY_NAME', 'AWS_REGION',
    'AWS_SECURITY_GROUP', 'AWS_SPOT', 'AWS_SSH_KEY', 'AWS_VOLUME_GB',
    'GCP_AWS_CREDENTIALS_FILE', 'GCP_AWS_REGION', 'GCP_DISK_GB', 'GCP_DISK_TYPE',
    'GCP_INSTANCE', 'GCP_MACHINE_TYPE', 'GCP_PROJECT', 'GCP_SPOT', 'GCP_ZONE',
    'OCI_AD', 'OCI_AWS_CREDENTIALS_FILE', 'OCI_AWS_REGION', 'OCI_BOOT_GB',
    'OCI_COMPARTMENT_ID', 'OCI_MEMORY_GB', 'OCI_OCPUS', 'OCI_PREEMPTIBLE',
    'OCI_SHAPE', 'OCI_SSH_KEY', 'OCI_SUBNET_ID',
    'PISOT_AWS_LIB', 'PISOT_BUDGET_USD', 'PISOT_COST_LEDGER', 'PISOT_HOLD',
    'PISOT_HOURLY_USD', 'PISOT_IDLE_GRACE_MIN', 'PISOT_JOBS', 'PISOT_MACHINE_TYPE',
    'PISOT_NODE_NAME', 'PISOT_NTFY_TOPIC', 'PISOT_POWEROFF_WHEN_DONE',
    'PISOT_PULSE_TOKEN', 'PISOT_PULSE_URL', 'PISOT_REF', 'PISOT_REPO_URL',
    'PISOT_S3_QUEUE', 'PISOT_SHADOW_EGRESS', 'PISOT_SHARD', 'PISOT_STATUS_S3_URI',
    'PISOT_T_MAX', 'PISOT_T_MIN', 'PISOT_WINDOW', 'PISOT_WORKERS', 'PROVIDER', 'WAKE',
}


class ConfigStoreTest(unittest.TestCase):
    def test_groups_disjoint_and_cover_all_53_live_keys(self):
        self.assertEqual(CS.LOCAL_SECRET_KEYS & CS.PRIVATE_ID_KEYS, set())
        self.assertEqual(CS.LOCAL_SECRET_KEYS & CS.PUBLIC_SAFE_KEYS, set())
        self.assertEqual(CS.PRIVATE_ID_KEYS & CS.PUBLIC_SAFE_KEYS, set())
        all_known = CS.LOCAL_SECRET_KEYS | CS.PRIVATE_ID_KEYS | CS.PUBLIC_SAFE_KEYS
        self.assertEqual(LIVE_53_KEYS - all_known, set())
        self.assertIn('PISOT_AWS_LIB', CS.PUBLIC_SAFE_KEYS)

    def test_classify_strips_secrets_and_fails_closed(self):
        env = {
            'PROVIDER': 'aws',
            'PISOT_AWS_LIB': '1',
            'AWS_REGION': 'us-east-2',
            'AWS_SSH_KEY': '/home/u/.ssh/k',
            'PISOT_PULSE_TOKEN': 'tok',
            'PISOT_NTFY_TOPIC': 'topic',
        }
        cfg, omitted = CS.classify_and_strip(env)
        self.assertEqual(cfg, {'AWS_REGION': 'us-east-2', 'PISOT_AWS_LIB': '1', 'PROVIDER': 'aws'})
        self.assertEqual(omitted, ['AWS_SSH_KEY', 'PISOT_NTFY_TOPIC', 'PISOT_PULSE_TOKEN'])

        with self.assertRaises(CS.ConfigError):
            CS.classify_and_strip({'UNKNOWN_KEY': 'val'})

        with self.assertRaises(CS.ConfigError):
            CS.classify_and_strip({'PISOT_HOLD': '-----' + 'BEGIN RSA PRIVATE KEY-----'})

        with self.assertRaises(CS.ConfigError):
            CS.classify_and_strip({'PISOT_REF': 'AKIA' + 'A' * 16})

    def test_privacy_probe_requires_403(self):
        def fake_403(req, timeout=10):
            raise urllib.error.HTTPError(req.full_url, 403, 'Forbidden', {}, None)

        def fake_404(req, timeout=10):
            raise urllib.error.HTTPError(req.full_url, 404, 'Not Found', {}, None)

        class Fake200:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): pass

        self.assertTrue(CS.check_prefix_private('https://x/config/_p.json', urlopen=fake_403))
        with self.assertRaises(CS.ConfigError):
            CS.check_prefix_private('https://x/config/_p.json', urlopen=fake_404)
        with self.assertRaises(CS.ConfigError):
            CS.check_prefix_private('https://x/config/_p.json', urlopen=lambda req, timeout=10: Fake200())

    def test_rebuild_merges_secrets_and_reports_missing(self):
        rec = CS.build_record('aws-east1', {
            'PROVIDER': 'aws', 'AWS_REGION': 'us-east-1',
            'AWS_SSH_KEY': '/k', 'PISOT_NTFY_TOPIC': 't',
        }, now=1000)
        text, missing = CS.rebuild_env(rec, global_secrets={'PISOT_NTFY_TOPIC': 'synthetic-val'})
        self.assertIn('PROVIDER=aws', text)
        self.assertIn('PISOT_NTFY_' + 'TOPIC=synthetic-val', text)
        self.assertEqual(missing, ['AWS_SSH_KEY'])

    def test_diff_ignores_secrets(self):
        rec = CS.build_record('aws-east1', {'PROVIDER': 'aws', 'AWS_REGION': 'us-east-1', 'PISOT_PULSE_TOKEN': 'old'})
        diffs = CS.diff_config({'PROVIDER': 'aws', 'AWS_REGION': 'us-east-2', 'PISOT_PULSE_TOKEN': 'new'}, rec)
        self.assertEqual(diffs, [('AWS_REGION', 'us-east-2', 'us-east-1')])


if __name__ == '__main__':
    unittest.main()
