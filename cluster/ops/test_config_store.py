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

    def test_default_bucket_from_jobs_uri(self):
        with tempfile.TemporaryDirectory() as td:
            uri_file = os.path.join(td, 'jobs_uri')
            with open(uri_file, 'w', encoding='utf-8') as f:
                f.write('s3://my-jobs-bucket/queue/jobs\n')
            self.assertEqual(CS.default_bucket_from_jobs_uri(path=uri_file, environ={}), 'my-jobs-bucket')
            self.assertEqual(CS.default_bucket_from_jobs_uri(path=uri_file, environ={'PISOT_JOBS': 's3://env-bucket/q'}), 'env-bucket')
            self.assertIsNone(CS.default_bucket_from_jobs_uri(path=os.path.join(td, 'missing'), environ={}))

    def test_pull_defaults_to_cache_dir_and_jobs_uri_bucket(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            cache = os.path.join(td, 'clusters')
            rec = CS.build_record('aws-east1', {'PROVIDER': 'aws', 'AWS_REGION': 'us-east-1'})
            with mock.patch.object(CS, 'DEFAULT_CACHE_DIR', cache), \
                    mock.patch.object(CS, 'default_bucket_from_jobs_uri', return_value='my-bkt'), \
                    mock.patch.object(CS, '_s3_list_configs', return_value=['aws-east1']) as m_list, \
                    mock.patch.object(CS, '_s3_get', return_value=rec) as m_get:
                rc = CS.main(['pull', '--secrets', os.path.join(td, 'no-secrets')])
            self.assertEqual(rc, 0)
            m_list.assert_called_once_with('my-bkt')
            m_get.assert_called_once_with('my-bkt', 'aws-east1')
            self.assertTrue(os.path.isfile(os.path.join(cache, 'aws-east1.env')))

    def test_node_facts_uses_cache_dir_and_autopulls_once(self):
        from unittest import mock
        cluster_dir = os.path.dirname(HERE)
        if cluster_dir not in sys.path:
            sys.path.insert(0, cluster_dir)
        import node_facts as NF
        with tempfile.TemporaryDirectory() as td:
            home = os.path.join(td, 'home')
            ops = os.path.join(td, 'ops')
            cache = os.path.join(home, '.config', 'pisot', 'clusters')
            os.makedirs(os.path.join(ops, 'clusters'))
            os.makedirs(cache)
            with open(os.path.join(ops, 'config_store.py'), 'w', encoding='utf-8') as f:
                f.write('# stub\n')
            with open(os.path.join(home, '.config', 'pisot', 'jobs_uri'), 'w', encoding='utf-8') as f:
                f.write('s3://my-bkt/queue\n')
            NF._AUTOPULL_TRIED.discard(cache)

            def fake_run(cmd, **kw):
                with open(os.path.join(cache, 'aws-east1.env'), 'w', encoding='utf-8') as f:
                    f.write('PROVIDER=aws\n')

            with mock.patch.object(NF.subprocess, 'run', side_effect=fake_run) as m_run:
                self.assertEqual(NF.clusters_dir(home=home, ops_dir=ops, environ={}), cache)
                m_run.assert_called_once()
                self.assertEqual(NF.clusters_dir(home=home, ops_dir=ops, environ={}), cache)
                m_run.assert_called_once()
            NF._AUTOPULL_TRIED.discard(cache)


if __name__ == '__main__':
    unittest.main()
