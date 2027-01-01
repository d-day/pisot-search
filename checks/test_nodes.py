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


if __name__ == '__main__':
    unittest.main()
