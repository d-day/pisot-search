"""Tests for cluster/ops/flex_status.py: the PUBLIC status_flex_<cluster>.json (Interface C).

No cloud IDs, no domain names, only the domain number; a failed read or write only warns.
  python3 -m unittest cluster.ops.test_flex_status -v
"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import flex_status as fs  # noqa: E402

ATT = {'ts': 1, 'shape': 'VM.Standard.E4.Flex', 'vcpus': 64, 'memory_gb': 128, 'ad': 3, 'hourly_usd': 0.5, 'outcome': 'no_capacity'}


class StatusTests(unittest.TestCase):
    def test_uri_is_the_folder_of_the_node_object(self):
        self.assertEqual(fs.status_uri('s3://b/some/status_oci.json', 'oci-f'), 's3://b/some/status_flex_oci-f.json')
        self.assertIsNone(fs.status_uri('gs://b/x.json', 'c'))
        self.assertIsNone(fs.status_uri('s3://b', 'c'))

    def test_shape_of_the_file(self):
        d = fs.build('c', 'created', [ATT], shape='VM.Standard.E4.Flex', vcpus=32, memory_gb=64, hourly_usd=0.25, now=100)
        self.assertEqual(set(d), {'v', 'cluster', 'state', 'updated_ts', 'shape', 'vcpus', 'memory_gb', 'market', 'hourly_usd', 'attempts'})
        self.assertEqual((d['v'], d['market'], d['updated_ts'], d['vcpus']), (1, 'preemptible', 100, 32))
        self.assertEqual(set(d['attempts'][0]), {'ts', 'shape', 'vcpus', 'memory_gb', 'ad', 'hourly_usd', 'outcome'})

    def test_no_machine_means_null_fields(self):
        for state in ('searching', 'no_capacity', 'account_limit', 'released', 'error'):
            d = fs.build('c', state, [ATT], shape='VM.Standard.E4.Flex', vcpus=32, memory_gb=64, hourly_usd=0.25)
            self.assertEqual([d[k] for k in ('shape', 'vcpus', 'memory_gb', 'market', 'hourly_usd')], [None] * 5, state)

    def test_all_states_and_outcomes_accepted_others_not(self):
        for s in ('searching', 'created', 'no_capacity', 'account_limit', 'released', 'error'):
            fs.build('c', s, [])
        with self.assertRaises(ValueError):
            fs.build('c', 'bogus', [])
        for o in ('created', 'no_capacity', 'limit', 'account_limit', 'error'):
            self.assertEqual(len(fs.build('c', 'error', [dict(ATT, outcome=o)])['attempts']), 1)
        self.assertEqual(fs.build('c', 'error', [dict(ATT, outcome='weird')])['attempts'], [])

    def test_at_most_20_attempts_newest_last(self):
        d = fs.build('c', 'no_capacity', [dict(ATT, ts=i) for i in range(30)])
        self.assertEqual([a['ts'] for a in d['attempts']], list(range(10, 30)))

    def test_nothing_private_gets_through(self):
        dirty = dict(ATT, ad='ocid1.availabilitydomain.oc1..xyz', shape='VM.Standard.E4.Flex')
        dirty['extra'] = 'ocid1.instance.oc1..secret'
        d = fs.build('c', 'error', [dirty, dict(ATT, shape='ocid1.instance.oc1..x y'), dict(ATT, ad='tenant:US-ASHBURN-AD-3')])
        text = json.dumps(d)
        self.assertNotIn('ocid1', text)
        self.assertNotIn('tenant', text)
        self.assertNotIn('ASHBURN', text)
        self.assertEqual([a['ad'] for a in d['attempts']], [None, None])   # a name is dropped, never copied; only a number passes

    def test_bad_cluster_name_refused(self):
        with self.assertRaises(ValueError):
            fs.build('../x', 'error', [])


if __name__ == '__main__':
    unittest.main()
