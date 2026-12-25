"""Tests for checks/check_fleet.py. They use the real fleet.json and cluster files, then break copies."""
import copy, datetime, os, sys, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_fleet as cf


def broken(mutate):
    fleet = copy.deepcopy(cf.load())
    mutate(fleet)
    return cf.problems(fleet)


def node(fleet, name):
    return next(n for n in fleet['nodes'] if n['name'] == name)


class Fleet(unittest.TestCase):
    def test_real_file_is_clean(self):
        err, _ = cf.problems(cf.load())
        self.assertEqual(err, [])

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
            del node(f, 'oci-free-micro')['proven_note']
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


if __name__ == '__main__':
    unittest.main()
