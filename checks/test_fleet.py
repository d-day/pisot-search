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

    def test_every_oracle_node_can_exist_at_once(self):
        # There is one `oracle` group, and no rule that one part of it excludes another.
        def go(f):
            for n in f['nodes']:
                if n['group'] == 'oracle':
                    n['state'] = 'exists'
        err, _ = broken(go)
        self.assertEqual(err, [])

    def test_oracle_is_one_group(self):
        fleet = cf.load()
        self.assertEqual({n['name'] for n in fleet['nodes'] if n['group'] == 'oracle'},
                         {'oci-e5-ad1', 'oci-e3-ad2', 'oci-s3-ad1', 'oci-big-1'})
        self.assertEqual(fleet['plan']['oracle'], 4)
        for gone in ('oracle_small', 'oracle_big'):
            self.assertNotIn(gone, fleet['plan'])
        for gone in ('groups_are_exclusive', 'active_group', 'why_exclusive'):
            self.assertNotIn(gone, fleet['oracle'])

    def test_the_old_group_names_are_not_groups(self):
        for old in ('oracle-small', 'oracle-big'):
            err, _ = broken(lambda f: node(f, 'oci-s3-ad1').update(group=old))
            self.assertTrue(any('unknown group' in e and old in e for e in err), err)

    def test_the_oracle_plan_count_is_enforced(self):
        err, _ = broken(lambda f: f['nodes'].remove(node(f, 'oci-big-1')))
        self.assertTrue(any('plan says 4' in e and '`oracle`' in e for e in err), err)

    def test_free_arm_allowance_is_not_oversubscribed(self):
        def go(f):
            f['nodes'].append(dict(node(f, 'oci-free-micro'), name='an-a1', group='oracle-free',
                                   shape='VM.Standard.A1.Flex', ocpus=4, vcpus=4, memory_gb=24,
                                   status_feed='status_an_a1.json', cluster_file=None, dashboard_tag=None,
                                   dashboard_note='x'))
            f['plan']['oracle_free_a1'] = 1
        err, _ = broken(go)
        self.assertTrue(any('free allowance' in e for e in err), err)

    def test_the_orchestrator_host_takes_no_jobs(self):
        micro = node(cf.load(), 'oci-free-micro')
        self.assertIs(micro.get('takes_jobs'), False)
        self.assertEqual((micro['dashboard_tag'], micro['status_feed'], micro['hourly_usd']),
                         ('ORCH', 'status_oci_free_micro.json', 0))      # its tag and feed on the page; always free
        err, _ = broken(lambda f: node(f, 'oci-free-micro').update(takes_jobs='no'))
        self.assertTrue(any('takes_jobs' in e for e in err), err)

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

    def test_page_lists_the_oracle_nodes_without_an_either_or_rule(self):
        text = cf.render(cf.load())
        self.assertNotIn('The Oracle rule', text)
        self.assertNotIn('but not both', text)
        self.assertNotIn('Active Oracle group', text)
        section = text.split('## Oracle\n')[1].split('## Oracle Always Free Arm')[0]
        for name in ('oci-e5-ad1', 'oci-e3-ad2', 'oci-s3-ad1', 'oci-big-1'):
            self.assertIn(f'`{name}`', section)
        self.assertIn('| Oracle | 4 | `oracle` |', text.split('## The plan')[1].split('## Spending caps')[0])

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


class PacingCap(unittest.TestCase):
    def test_every_node_that_takes_jobs_has_a_cap_above_zero(self):
        for n in cf.load()['nodes']:
            if n.get('takes_jobs') is not False and n['provider'] != 'local':
                self.assertGreater(n['pacing_cap_usd'], 0, n['name'])

    def test_a_missing_cap_is_refused(self):
        err, _ = broken(lambda f: node(f, 'oci-e5-ad1').pop('pacing_cap_usd'))
        self.assertTrue(any('oci-e5-ad1' in e and 'pacing_cap_usd' in e for e in err), err)

    def test_the_orchestrator_host_and_this_pcs_node_need_none(self):
        fleet = cf.load()
        self.assertNotIn('pacing_cap_usd', node(fleet, 'oci-free-micro'))
        self.assertNotIn('pacing_cap_usd', node(fleet, 'local-pc'))
        err, _ = cf.problems(fleet, ids=None)
        self.assertEqual(err, [])

    def test_a_cap_that_is_not_a_positive_number_is_refused(self):
        for bad in (0, -1, True, '30'):
            err, _ = broken(lambda f: node(f, 'aws-east1').update(pacing_cap_usd=bad))
            self.assertTrue(any('aws-east1' in e and 'pacing_cap_usd' in e for e in err), (bad, err))

    def test_the_page_shows_each_nodes_cap_and_explains_both_caps(self):
        page = cf.render(cf.load())
        self.assertIn('## Spending caps', page)
        self.assertIn('Hard cap', page)
        for n in cf.load()['nodes']:
            if 'pacing_cap_usd' in n:
                self.assertIn(f"| `{n['name']}` | ${n['pacing_cap_usd']:g} |", page)


class Disks(unittest.TestCase):
    def frozen(self, f):
        return f['disks']['frozen']

    def made_up(self, i):
        return {'alias': f'made-up-disk-{i}', 'kind': 'snapshot', 'provider': 'aws', 'place': 'us-east-1',
                'size_gb': 30, 'made_on': '2026-12-20', 'source_node': 'aws-east1',
                'purpose': 'A made-up disk for tests.', 'keep_until': 'Never.',
                'stored_gb': 8.0, 'stored_on': '2026-12-25'}

    def padded(self, f, n=4):
        # The tests below edit disks by position; the real file may list none, so add made-up ones.
        disks = self.frozen(f)
        while len(disks) < n:
            disks.append(self.made_up(len(disks)))
        return disks

    def test_disk_outside_its_limits(self):
        err, _ = broken(lambda f: node(f, 'aws-east1').update(disk_gb=4))
        self.assertTrue(any('aws-east1' in e and 'below' in e for e in err), err)
        err, _ = broken(lambda f: node(f, 'aws-east1').update(disk_gb=20000))
        self.assertTrue(any('aws-east1' in e and 'above' in e for e in err), err)

    def test_a_different_maximum_needs_a_reason(self):
        def go(f):
            node(f, 'oci-s3-ad1').update(disk_max_gb=200)       # a limit of its own, with no reason given
        err, _ = broken(go)
        self.assertTrue(any('disk_max_note' in e for e in err), err)

    def test_node_disk_uses_the_override_else_the_provider(self):
        fleet = cf.load()
        own = dict(node(fleet, 'oci-s3-ad1'), disk_max_gb=200)
        self.assertEqual(cf.node_disk(fleet, own), (50, 50, 200))
        self.assertEqual(cf.node_disk(fleet, node(fleet, 'oci-s3-ad1'))[2], 30720)

    def test_missing_limits_for_a_provider(self):
        err, _ = broken(lambda f: f['disk_limits'].pop('gcp'))
        self.assertTrue(any('disk_limits.gcp' in e for e in err), err)

    def test_frozen_disk_fields_are_required(self):
        def go(f):
            self.padded(f)
            del self.frozen(f)[0]['keep_until']
            self.frozen(f)[1]['source_node'] = 'no-such-node'
            self.frozen(f)[2]['size_gb'] = 0
            self.frozen(f)[3]['kind'] = 'cake'
        err, _ = broken(go)
        for word in ('keep_until', 'no-such-node', 'size_gb', 'cake'):
            self.assertTrue(any(word in e for e in err), (word, err))

    def test_stored_data_and_rates_are_checked(self):
        def go(f):
            self.padded(f)
            self.frozen(f)[0]['stored_gb'] = 999            # more than the disk's size
            self.frozen(f)[1]['stored_gb'] = -1             # not positive
            del self.frozen(f)[2]['stored_on']              # no day it was read
            google = dict(self.frozen(f)[3], alias='made-up-google-disk', provider='gcp', place='us',
                          source_node='gcs-cent1', size_gb=30, stored_gb=1.0, kind='snapshot')
            self.frozen(f).append(google)                   # the real file may list no Google disk
            del f['disks']['rates']['gcp']                  # a stored Google disk with no rate
            f['disks']['rates']['aws']['usd_per_gb_month'] = 0
            del f['disks']['rates']['aws']['basis']
        err, _ = broken(go)
        for word in ('more than size_gb', 'stored_gb must be a positive', 'stored_on date', 'disks.rates.gcp is missing',
                     'usd_per_gb_month must be a positive', 'missing field `basis`'):
            self.assertTrue(any(word in e for e in err), (word, err))

    def test_a_disk_with_no_stored_size_only_warns(self):
        def go(f):
            self.padded(f, 1)
            del self.frozen(f)[0]['stored_gb'], self.frozen(f)[0]['stored_on']
        err, warn = broken(go)
        self.assertEqual(err, [])
        self.assertTrue(any(self.made_up(0)['alias'] in w and 'disk_sizes.py' in w for w in warn), warn)

    def test_the_real_file_has_every_stored_size_and_a_rate_for_each_cloud_that_has_one(self):
        fleet = cf.load()
        for d in fleet['disks']['frozen']:
            self.assertGreater(d.get('stored_gb', 0), 0, d['alias'])
            self.assertLessEqual(d['stored_gb'], d['size_gb'], d['alias'])
            self.assertIsNotNone(cf.month_usd(d, fleet['disks']['rates']), d['alias'])

    def test_month_cost_is_data_held_times_the_rate(self):
        rates = {'aws': {'usd_per_gb_month': 0.05}}
        self.assertAlmostEqual(cf.month_usd({'provider': 'aws', 'stored_gb': 20}, rates), 1.0)
        self.assertIsNone(cf.month_usd({'provider': 'aws'}, rates))
        self.assertIsNone(cf.month_usd({'provider': 'gcp', 'stored_gb': 5}, rates))

    def test_duplicate_alias(self):
        def go(f):
            self.padded(f, 2)
            self.frozen(f)[1]['alias'] = self.frozen(f)[0]['alias']
        err, _ = broken(go)
        self.assertTrue(any('appears twice' in e for e in err), err)

    def test_a_cloud_id_in_the_file_is_refused(self):
        # Built from parts so this test file holds nothing that looks like a real id.
        fake = 'snap' + '-' + '0a1b2c3d4e5f60718'
        def go(f):
            self.padded(f, 1)
            self.frozen(f)[0]['purpose'] = f'Copy kept as {fake}.'
        err, _ = broken(go)
        self.assertTrue(any('private identifier' in e for e in err), err)
        self.assertFalse(any(fake in e for e in err), 'the error must not repeat the id')

    def test_private_id_file_checks(self):
        fleet = copy.deepcopy(cf.load())
        self.padded(fleet, 2)
        ids = {d['alias']: 'x' for d in fleet['disks']['frozen']}
        err, warn = cf.problems(fleet, ids=ids)
        self.assertEqual(err, [])
        self.assertTrue(warn == [] or all('does not list' in w or 'days old' in w for w in warn), warn)
        gone = dict(ids)
        victim = fleet['disks']['frozen'][0]['alias']       # any listed disk; none is special
        gone.pop(victim)
        err, _ = cf.problems(fleet, ids=gone)
        self.assertTrue(any(victim in e and 'no id' in e for e in err), err)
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


class NoLiveState(unittest.TestCase):
    """The file says whether a machine exists, never whether it is running."""

    def test_states_are_only_about_existing(self):
        self.assertEqual({n['state'] for n in cf.load()['nodes']} - cf.STATES, set())
        self.assertEqual(cf.STATES, {'exists', 'planned', 'terminated', 'absent'})

    def test_running_and_stopped_are_refused(self):
        for word in ('running', 'stopped', 'held'):
            def go(f, word=word):
                node(f, 'local-pc')['state'] = word
            err, _ = broken(go)
            self.assertTrue(any(word in e for e in err), (word, err))

    def test_the_page_does_not_claim_a_power_state(self):
        page = cf.render(cf.load())
        self.assertIn('not whether it is running', page)
        self.assertNotIn('| stopped |', page)
        self.assertNotIn('| running |', page)


class Refresh(unittest.TestCase):
    """--refresh reads the clouds through a command runner and writes nothing."""

    def setUp(self):
        import tempfile
        self.dir = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(self.dir, ignore_errors=True))
        for n in cf.load()['nodes']:
            if n['provider'] != 'local' and n['state'] != 'terminated':
                open(os.path.join(self.dir, n['name'] + '.env'), 'w').close()

    def report(self, states, prices=''):
        calls = []

        def run(cmd):
            calls.append(cmd)
            if cmd[0] == 'aws':
                return 0, prices
            name = cmd[-1].split('load_cluster ')[1].split(' ')[0]
            return 0, states.get(name, 'stopped') + '\n'
        return cf.refresh_report(cf.load(), run, self.dir), calls

    def test_matching_clouds_report_no_difference(self):
        lines, _ = self.report({})
        self.assertTrue(lines[-1].startswith('refresh: 0 difference(s)'), lines)
        self.assertFalse(any(x.startswith('DIFF') for x in lines), lines)

    def test_a_machine_the_cloud_does_not_have_is_a_difference(self):
        lines, _ = self.report({'aws-east2': 'none'})
        self.assertTrue(any(x.startswith('DIFF aws-east2') for x in lines), lines)

    def test_running_is_shown_but_is_not_a_difference(self):
        lines, _ = self.report({'aws-east1': 'running'})
        self.assertTrue(any('aws-east1' in x and 'running' in x and x.startswith('ok') for x in lines), lines)

    def test_a_missing_cluster_file_is_not_a_difference(self):
        os.remove(os.path.join(self.dir, 'gcs-cent1.env'))
        lines, _ = self.report({})
        self.assertTrue(any(x.startswith('?') and 'gcs-cent1' in x for x in lines), lines)

    def test_a_spot_price_far_from_the_recorded_one_is_a_difference(self):
        lines, _ = self.report({}, 'us-east-1a\t2026-12-25T09:00:00+00:00\t0.900\n')
        self.assertTrue(any(x.startswith('DIFF aws-east1') and '$' in x for x in lines), lines)

    def test_a_close_spot_price_is_not(self):
        lines, _ = self.report({}, 'us-east-1a\t2026-12-25T09:00:00+00:00\t0.620\n')
        self.assertFalse(any(x.startswith('DIFF aws-east1') for x in lines), lines)

    def test_it_changes_no_file(self):
        def snap():
            out = []
            for path in (cf.FLEET_JSON, cf.FLEET_MD):
                with open(path, 'rb') as f:
                    out.append(f.read())
            return out
        before = snap()
        self.report({'aws-east2': 'none'})
        self.assertEqual(before, snap())


if __name__ == '__main__':
    unittest.main()
