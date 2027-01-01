"""Tests for checks/check_nodes.py. They use the real example files, page and docs/disks.json, then break copies."""
import copy, datetime, os, shutil, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_nodes as cn

with open(cn.DASHBOARD, encoding='utf-8') as _f:
    PAGE = _f.read()
DISK = {'alias': 'made-up-disk', 'kind': 'snapshot', 'provider': 'aws', 'place': 'us-east-1', 'size_gb': 30,
        'made_on': '2026-12-20', 'source_node': 'aws-east1', 'purpose': 'For tests.', 'keep_until': 'Never.',
        'stored_gb': 8.0, 'stored_on': '2026-12-25'}


class Nodes(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = os.path.join(t.name, 'clusters')
        shutil.copytree(cn.CLUSTERS, self.dir, ignore=lambda d, names: [n for n in names if not n.endswith('.example')])
        self.doc = copy.deepcopy(cn.load_disks())

    def err(self, html=PAGE, **kw):
        return cn.problems(self.doc, self.dir, html, ids=None, **kw)[0]

    def edit(self, name, old, new):
        p = os.path.join(self.dir, name + '.env.example')
        with open(p, encoding='utf-8') as f:
            text = f.read()
        self.assertIn(old, text)
        with open(p, 'w', encoding='utf-8') as f:
            f.write(text.replace(old, new))

    def page(self, old, new):
        self.assertIn(old, PAGE)
        return PAGE.replace(old, new)

    def has(self, err, *words):
        self.assertTrue(any(all(w in e for w in words) for e in err), (words, err))

    def test_the_real_files_are_clean(self):
        self.assertEqual(self.err(), [])

    def test_an_example_file_for_a_node_the_page_does_not_show(self):
        shutil.copy(os.path.join(self.dir, 'aws-east1.env.example'), os.path.join(self.dir, 'aws-north9.env.example'))
        self.has(self.err(), 'aws-north9', 'not on the dashboard')

    def test_a_missing_template_and_an_unknown_cloud(self):
        os.remove(os.path.join(self.dir, 'oci-prod.env.example'))
        self.edit('aws-east2', 'PROVIDER=aws', 'PROVIDER=azure')
        err = self.err()
        self.has(err, 'oci-prod', 'does not exist')
        self.has(err, 'aws-east2', 'azure')

    def test_a_disk_outside_its_clouds_limits(self):
        self.edit('aws-east1', 'AWS_VOLUME_GB=100', 'AWS_VOLUME_GB=4')
        self.edit('gcp-central', 'GCP_DISK_GB=100', 'GCP_DISK_GB=5000')
        self.edit('oci-prod', 'OCI_BOOT_GB=100', 'OCI_BOOT_GB=big')
        err = self.err()
        self.has(err, 'aws-east1', 'below')
        self.has(err, 'gcp-central', 'above')
        self.has(err, 'oci-prod', 'not a number')

    def test_a_price_is_required(self):
        self.edit('aws-west2', 'PISOT_HOURLY_USD=0.52', 'PISOT_HOURLY_USD=0')
        self.has(self.err(), 'aws-west2', 'PISOT_HOURLY_USD')

    def test_a_feed_that_is_not_the_nodes(self):
        self.has(self.err(self.page('status_oci_s3_ad1.json', 'status_oci_s3_ad2.json')), 'ORA-S3', 'not the feed')
        self.has(self.err(self.page('status_oci_s3_ad1.json', 'status_oci_e5_ad1.json')), 'more than one tag')

    def test_a_tag_with_no_node_or_no_feed(self):
        self.has(self.err(self.page("'ORA-S3': 'oci-s3-ad1', ", '')), 'ORA-S3', 'does not name its node')
        self.has(self.err(self.page("LOCAL: 'local-pc' }", "LOCAL: 'local-pc', 'AWS-X9': 'aws-x9' }")), 'AWS-X9', 'no feed')
        self.has(self.err('<html></html>'), 'could not read')

    def test_the_orchestrators_tag_reads_the_machine_that_takes_no_jobs(self):
        self.has(self.err(self.page('status_oci_free_micro.json', 'status_oci_other.json')), 'ORCH', 'takes no jobs')
        self.has(self.err(self.page('const DEFAULT_ORCH_NODE', 'const DEFAULT_GONE')), 'ORCH', 'takes no jobs')

    def test_limits_are_required_for_each_cloud(self):
        del self.doc['disk_limits']['oci']
        self.has(self.err(), 'disk_limits.oci')

    def test_frozen_disks_are_checked_against_the_pages_nodes(self):
        frozen = self.doc['disks']['frozen']
        frozen.append(dict(DISK))
        self.assertEqual(self.err(), [])
        frozen[-1]['source_node'] = 'no-such-node'
        self.has(self.err(), 'made-up-disk', 'no-such-node')
        frozen[-1] = dict(DISK, purpose='Copy of ' + 'snap' + '-' + '0a1b2c3d4e5f60718')   # built from parts: no real id
        err = self.err()
        self.has(err, 'disks.json', 'private identifier')
        self.assertFalse(any('0a1b2c3d4e5f60718' in e for e in err), 'the error must not repeat the id')

    def test_an_old_date_only_warns(self):
        err, warn = cn.problems(self.doc, self.dir, PAGE, today=datetime.date(2027, 6, 1), ids=None)
        self.assertEqual(err, [])
        self.assertTrue(any('disks.verified_on' in w for w in warn), warn)


class Disks(unittest.TestCase):
    """docs/disks.json: the frozen disks, their rates and the private id file."""

    def setUp(self):
        self.doc = copy.deepcopy(cn.load_disks())
        self.frozen = self.doc['disks']['frozen']
        # The tests edit disks by position; the real file may list none, so add made-up ones.
        for i in range(4):
            self.frozen.insert(i, dict(DISK, alias=f'made-up-disk-{i}'))

    def check(self, ids=None, **kw):
        return cn.problems(self.doc, html=PAGE, ids=ids, **kw)

    def test_the_private_id_file_matches_when_this_machine_has_it(self):
        ids = cn.read_ids()
        if ids is None:
            self.skipTest('no docs/disk_ids.local.json here (normal on CI)')
        self.assertEqual(cn.problems(cn.load_disks(), html=PAGE, ids=ids, today=datetime.date(2026, 12, 25)), ([], []))

    def test_fields_are_required(self):
        del self.frozen[0]['keep_until']
        self.frozen[1]['source_node'] = 'no-such-node'
        self.frozen[2]['size_gb'] = 0
        self.frozen[3]['kind'] = 'cake'
        err, _ = self.check()
        for word in ('keep_until', 'no-such-node', 'size_gb', 'cake'):
            self.assertTrue(any(word in e for e in err), (word, err))

    def test_stored_data_and_rates_are_checked(self):
        self.frozen[0]['stored_gb'] = 999                   # more than the disk's size
        self.frozen[1]['stored_gb'] = -1                    # not positive
        del self.frozen[2]['stored_on']                     # no day it was read
        self.frozen.append(dict(DISK, alias='made-up-google-disk', provider='gcp', place='us', source_node='gcs-cent1',
                                stored_gb=1.0))
        rates = self.doc['disks']['rates']
        del rates['gcp']                                    # a stored Google disk with no rate
        rates['aws']['usd_per_gb_month'] = 0
        del rates['aws']['basis']
        err, _ = self.check()
        for word in ('more than size_gb', 'stored_gb must be a positive', 'stored_on date', 'disks.rates.gcp is missing',
                     'usd_per_gb_month must be a positive', 'missing field `basis`'):
            self.assertTrue(any(word in e for e in err), (word, err))

    def test_a_disk_with_no_stored_size_only_warns(self):
        del self.frozen[0]['stored_gb'], self.frozen[0]['stored_on']
        err, warn = self.check()
        self.assertEqual(err, [])
        self.assertTrue(any('made-up-disk-0' in w and 'disk_sizes.py' in w for w in warn), warn)

    def test_the_real_file_has_every_stored_size_and_a_rate_for_each_cloud_that_has_one(self):
        disks = cn.load_disks()['disks']
        for d in disks['frozen']:
            self.assertGreater(d.get('stored_gb', 0), 0, d['alias'])
            self.assertLessEqual(d['stored_gb'], d['size_gb'], d['alias'])
            self.assertIsNotNone(cn.month_usd(d, disks['rates']), d['alias'])

    def test_month_cost_is_data_held_times_the_rate(self):
        rates = {'aws': {'usd_per_gb_month': 0.05}}
        self.assertAlmostEqual(cn.month_usd({'provider': 'aws', 'stored_gb': 20}, rates), 1.0)
        self.assertIsNone(cn.month_usd({'provider': 'aws'}, rates))
        self.assertIsNone(cn.month_usd({'provider': 'gcp', 'stored_gb': 5}, rates))

    def test_duplicate_alias(self):
        self.frozen[1]['alias'] = self.frozen[0]['alias']
        self.assertTrue(any('appears twice' in e for e in self.check()[0]))

    def test_private_id_file_checks(self):
        ids = {d['alias']: 'x' for d in self.frozen}
        err, warn = self.check(ids)
        self.assertEqual(err, [])
        self.assertTrue(all('does not list' in w or 'days old' in w for w in warn), warn)
        err, _ = self.check({k: v for k, v in ids.items() if k != 'made-up-disk-0'})
        self.assertTrue(any('made-up-disk-0' in e and 'no id' in e for e in err), err)
        _, warn = self.check(dict(ids, **{'mystery-disk': 'x', 'disk:aws-east1': 'x'}))
        self.assertTrue(any('mystery-disk' in w for w in warn), warn)
        self.assertFalse(any('disk:aws-east1' in w for w in warn), warn)


if __name__ == '__main__':
    unittest.main()
