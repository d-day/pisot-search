"""Tests for checks/check_fleet.py. They use the real fleet.json and cluster files, then break copies."""
import copy, datetime, os, sys, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_fleet as cf


def broken(mutate):
    fleet = copy.deepcopy(cf.load())
    mutate(fleet)
    return cf.problems(fleet, ids=None)      # None: pretend this machine has no private id file


def node(fleet, name):
    return next(n for n in fleet['nodes'] if n['name'] == name)


class Fleet(unittest.TestCase):
    def test_real_file_is_clean(self):
        err, _ = cf.problems(cf.load(), ids=None)
        self.assertEqual(err, [])

    def test_private_id_file_matches_when_this_machine_has_it(self):
        ids = cf.read_ids()
        if ids is None:
            self.skipTest('no docs/disk_ids.local.json here (normal on CI)')
        err, warn = cf.problems(cf.load(), ids=ids)
        self.assertEqual(err, [])
        self.assertEqual(warn, [])

    def test_page_is_up_to_date(self):
        with open(cf.FLEET_MD, encoding='utf-8') as f:
            self.assertEqual(f.read(), cf.render(cf.load()))

    def test_plan_counts_are_enforced(self):
        err, _ = broken(lambda f: f['nodes'].remove(node(f, 'aws-west2')))
        self.assertTrue(any('plan says 3' in e and '`aws`' in e for e in err), err)

    def test_dropping_a_cluster_file_node_is_caught(self):
        def go(f):
            f['nodes'].remove(node(f, 'local-pc'))
            f['plan']['local'] = 0
        err, _ = broken(go)
        self.assertTrue(any('local-pc' in e and 'neither' in e for e in err), err)

    def test_shape_drift_against_example_file(self):
        def go(f):
            node(f, 'aws-east1')['shape'] = 'c7i.4xlarge'
        err, _ = broken(go)
        self.assertTrue(any('AWS_INSTANCE_TYPE' in e for e in err), err)

    def test_dashboard_feed_mismatch(self):
        def go(f):
            node(f, 'oci-s3-ad1')['status_feed'] = 'status_oci_s3_ad2.json'
        err, _ = broken(go)
        self.assertTrue(any('ORA-S3' in e for e in err), err)

    def test_small_and_big_cannot_both_exist(self):
        def go(f):
            node(f, 'oci-big-1')['state'] = 'stopped'
        err, _ = broken(go)
        self.assertTrue(any('oci-big-1' in e and 'cannot both exist' in e for e in err), err)

    def test_switching_group_is_allowed_when_the_other_is_gone(self):
        def go(f):
            f['oracle']['active_group'] = 'big'
            node(f, 'oci-big-1')['state'] = 'running'
            for n in f['nodes']:
                if n['group'] == 'oracle-small':
                    n['state'] = 'terminated'
        err, _ = broken(go)
        self.assertEqual(err, [])

    def test_free_arm_allowance_is_not_oversubscribed(self):
        def go(f):
            f['nodes'].append(dict(node(f, 'oci-free-a1'), name='second-a1', status_feed='status_second.json',
                                   cluster_file=None, dashboard_tag=None, dashboard_note='x'))
            f['plan']['oracle_free_a1'] = 2
        err, _ = broken(go)
        self.assertTrue(any('free allowance' in e for e in err), err)

    def test_unproven_node_must_say_why(self):
        def go(f):
            node(f, 'oci-free-micro')['proven'] = False
            node(f, 'oci-free-micro').pop('proven_note', None)
        err, _ = broken(go)
        self.assertTrue(any('oci-free-micro' in e and 'proven_note' in e for e in err), err)

    def test_free_micro_allowance_is_enforced(self):
        def go(f):
            for i in (2, 3):
                f['nodes'].append(dict(node(f, 'oci-free-micro'), name=f'micro{i}', status_feed=f'status_micro{i}.json'))
            f['plan']['oracle_free_micro'] = 3
        err, _ = broken(go)
        self.assertTrue(any('free micro' in e for e in err), err)

    def test_page_states_the_oracle_rule(self):
        text = cf.render(cf.load())
        self.assertIn('either** the Oracle small group **or** the Oracle big node, **but not both', text)
        for name in ('oci-e5-ad1', 'oci-e3-ad2', 'oci-s3-ad1', 'oci-big-1'):
            self.assertIn(f'`{name}`', text.split('## The plan')[0])

    def test_page_says_oracle_first(self):
        text = cf.render(cf.load())
        self.assertIn('## Which cloud first', text)
        self.assertIn('1. **Oracle.**', text)
        self.assertIn('2. **Google.**', text)
        self.assertIn('3. **AWS.**', text)

    def test_preference_is_required(self):
        err, _ = broken(lambda f: f.pop('preference'))
        self.assertTrue(any('preference.order' in e for e in err), err)

    def test_preference_order_is_enforced(self):
        def go(f):
            f['preference']['order'].reverse()
        err, _ = broken(go)
        self.assertTrue(any('oracle, google, aws' in e for e in err), err)

    def test_stale_date_only_warns(self):
        err, warn = cf.problems(cf.load(), today=datetime.date(2027, 6, 1))
        self.assertEqual(err, [])
        self.assertTrue(any('days old' in w for w in warn), warn)

    def test_unknown_state_and_missing_field(self):
        def go(f):
            node(f, 'local-pc')['state'] = 'maybe'
            del node(f, 'gcs-cent1')['hourly_basis']
        err, _ = broken(go)
        self.assertTrue(any('maybe' in e for e in err))
        self.assertTrue(any('hourly_basis' in e for e in err))


class Disks(unittest.TestCase):
    def frozen(self, f):
        return f['disks']['frozen']

    def test_disk_outside_its_limits(self):
        err, _ = broken(lambda f: node(f, 'aws-east1').update(disk_gb=4))
        self.assertTrue(any('aws-east1' in e and 'below' in e for e in err), err)
        err, _ = broken(lambda f: node(f, 'aws-east1').update(disk_gb=20000))
        self.assertTrue(any('aws-east1' in e and 'above' in e for e in err), err)

    def test_a_different_maximum_needs_a_reason(self):
        def go(f):
            del node(f, 'oci-free-a1')['disk_max_note']
        err, _ = broken(go)
        self.assertTrue(any('disk_max_note' in e for e in err), err)

    def test_node_disk_uses_the_override_else_the_provider(self):
        fleet = cf.load()
        self.assertEqual(cf.node_disk(fleet, node(fleet, 'oci-free-a1')), (50, 50, 200))
        self.assertEqual(cf.node_disk(fleet, node(fleet, 'oci-s3-ad1'))[2], 30720)

    def test_missing_limits_for_a_provider(self):
        err, _ = broken(lambda f: f['disk_limits'].pop('gcp'))
        self.assertTrue(any('disk_limits.gcp' in e for e in err), err)

    def test_frozen_disk_fields_are_required(self):
        def go(f):
            del self.frozen(f)[0]['keep_until']
            self.frozen(f)[1]['source_node'] = 'no-such-node'
            self.frozen(f)[2]['size_gb'] = 0
            self.frozen(f)[3]['kind'] = 'cake'
        err, _ = broken(go)
        for word in ('keep_until', 'no-such-node', 'size_gb', 'cake'):
            self.assertTrue(any(word in e for e in err), (word, err))

    def test_duplicate_alias(self):
        def go(f):
            self.frozen(f)[1]['alias'] = self.frozen(f)[0]['alias']
        err, _ = broken(go)
        self.assertTrue(any('appears twice' in e for e in err), err)

    def test_a_cloud_id_in_the_file_is_refused(self):
        # Built from parts so this test file holds nothing that looks like a real id.
        fake = 'snap' + '-' + '0a1b2c3d4e5f60718'
        def go(f):
            self.frozen(f)[0]['purpose'] = f'Copy kept as {fake}.'
        err, _ = broken(go)
        self.assertTrue(any('private identifier' in e for e in err), err)
        self.assertFalse(any(fake in e for e in err), 'the error must not repeat the id')

    def test_private_id_file_checks(self):
        fleet = cf.load()
        ids = {d['alias']: 'x' for d in fleet['disks']['frozen']}
        err, warn = cf.problems(fleet, ids=ids)
        self.assertEqual(err, [])
        self.assertTrue(warn == [] or all('does not list' in w or 'days old' in w for w in warn), warn)
        gone = dict(ids)
        gone.pop('gcp-t12-final')
        err, _ = cf.problems(fleet, ids=gone)
        self.assertTrue(any('gcp-t12-final' in e and 'no id' in e for e in err), err)
        extra = dict(ids, **{'mystery-disk': 'x', 'disk:aws-east1': 'x'})
        _, warn = cf.problems(fleet, ids=extra)
        self.assertTrue(any('mystery-disk' in w for w in warn), warn)
        self.assertFalse(any('disk:aws-east1' in w for w in warn), warn)

    def test_stale_disk_list_only_warns(self):
        def go(f):
            f['verified_on'] = '2027-05-30'
            f['disks']['verified_on'] = '2026-12-25'
        fleet = copy.deepcopy(cf.load())
        go(fleet)
        err, warn = cf.problems(fleet, today=datetime.date(2027, 6, 1), ids=None)
        self.assertEqual(err, [])
        self.assertTrue(any('disks.verified_on' in w for w in warn), warn)

    def test_the_page_shows_every_alias(self):
        page = cf.render(cf.load())
        for d in cf.load()['disks']['frozen']:
            self.assertIn(d['alias'], page)


if __name__ == '__main__':
    unittest.main()
