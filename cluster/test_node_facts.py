"""The facts about a node come from its cluster file, and from nowhere else (cluster/node_facts.py)."""
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
for d in ('orchestrator', 'ops', ''):
    sys.path.insert(0, os.path.join(HERE, d))
import cost  # noqa: E402
import evaluate  # noqa: E402
import interrupt  # noqa: E402
import node_facts  # noqa: E402
import wake  # noqa: E402

FLEX = ('PROVIDER=oci\nPISOT_NODE_NAME=f1\nNODE_SHAPE=flex\nFLEX_VCPUS="64 32"  # biggest first\n'
        'OCI_PREEMPTIBLE=1\nPISOT_HOURLY_USD=0.248\n')
AWS = 'PROVIDER=aws\nAWS_INSTANCE_TYPE=c7i.8xlarge\nAWS_SPOT=1\nPISOT_HOURLY_USD=0.40\n'
MICRO = 'PROVIDER=oci\nOCI_SHAPE=VM.Standard.E2.1.Micro\nPISOT_TAKES_JOBS=no\n'


class Facts(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = t.name

    def put(self, name, text):
        with open(os.path.join(self.dir, name + '.env'), 'w', encoding='utf-8') as f:
            f.write(text)

    def get(self, name):
        return node_facts.nodes(self.dir).get(name)

    def size(self, text):
        self.put('x', text)
        return self.get('x').get('vcpus')

    def test_a_cluster_file_gives_size_price_place_and_spot(self):
        self.put('a', AWS + 'AWS_REGION=us-west-2\n')
        self.assertEqual(self.get('a'), {'name': 'a', 'cluster_file': 'a', 'provider': 'aws', 'spot': True,
                                         'place': 'us-west-2', 'vcpus': 32, 'hourly_usd': 0.40})
        self.assertIsNone(self.get('b'))                       # no cluster file on this computer

    def test_a_file_that_names_no_cloud_is_no_node(self):
        self.put('x', 'PISOT_HOURLY_USD=0.40\n')
        self.assertIsNone(self.get('x'))

    def test_a_free_machine_costs_0_and_a_missing_price_is_unknown(self):
        self.put('free', 'PROVIDER=oci\nOCI_SHAPE=VM.Standard.E2.1.Micro\nPISOT_HOURLY_USD=0\n')
        self.put('pc', 'PROVIDER=local\n')
        self.put('b', 'PROVIDER=aws\n')
        self.put('c', 'PROVIDER=aws\nPISOT_HOURLY_USD=-1\n')
        self.assertEqual((self.get('free')['hourly_usd'], self.get('free')['vcpus'], self.get('pc')['hourly_usd']), (0, 2, 0))
        self.assertNotIn('hourly_usd', self.get('b'))
        self.assertNotIn('hourly_usd', self.get('c'))

    def test_the_orchestrators_machine_takes_no_jobs_whatever_its_file_says(self):
        for more in ('', 'PISOT_TAKES_JOBS=yes\n'):
            self.put('oci-free-micro', 'PROVIDER=oci\n' + more)
            self.assertIs(self.get('oci-free-micro')['takes_jobs'], False, more)

    def test_a_flex_node(self):
        self.put('flex-1', FLEX)
        f = self.get('f1')
        self.assertEqual((f['cluster_file'], f['vcpus'], f['spot'], f['hourly_usd']), ('flex-1', 64, True, 0.248))

    def test_the_size_of_each_kind_of_machine(self):
        self.assertEqual(self.size('PROVIDER=aws\nAWS_INSTANCE_TYPE=c7i.xlarge\n'), 4)
        self.assertEqual(self.size('PROVIDER=gcp\nGCP_MACHINE_TYPE=c4-highcpu-32\n'), 32)
        self.assertEqual(self.size('PROVIDER=oci\nOCI_SHAPE=VM.Standard.E5.Flex\nOCI_OCPUS=4\n'), 8)
        self.assertEqual(self.size('PROVIDER=oci\nOCI_SHAPE=VM.Standard.A1.Flex\nOCI_OCPUS=4\n'), 4)
        self.assertIsNone(self.size(MICRO))
        self.assertIsNone(self.size('PROVIDER=aws\n'))

    def test_spot_has_the_same_defaults_as_node_sh(self):
        for text, want in (('PROVIDER=aws\n', True), ('PROVIDER=aws\nAWS_SPOT=0\n', False), ('PROVIDER=oci\n', False)):
            self.put('x', text)
            self.assertIs(self.get('x')['spot'], want, text)

    def test_a_line_the_shell_must_work_out_is_unknown(self):
        self.put('x', 'PROVIDER=aws\nPISOT_HOURLY_USD=$RATE\nAWS_INSTANCE_TYPE="c7i.8xlarge" # note\n')
        self.assertNotIn('hourly_usd', self.get('x'))
        self.assertEqual(self.get('x')['vcpus'], 32)

    def test_nothing_readable_gives_nothing(self):
        self.assertEqual(node_facts.nodes('/no/such/folder'), {})

    def test_every_reader_answers_from_the_cluster_files(self):
        self.put('aws-x', AWS)
        self.put('flex-1', FLEX)
        self.put('micro', MICRO)
        with mock.patch.object(wake.W, 'clusters_dir', lambda: self.dir), \
                mock.patch.object(node_facts, 'clusters_dir', lambda: self.dir):
            self.assertEqual(wake.nodes_that_take_no_jobs(), {'micro', 'oci-free-micro'})
            self.assertEqual(wake.node_vcpus({'name': 'flex-1', 'node': 'f1'}), 64)
            self.assertEqual(interrupt.node_entry('aws-x')['cluster_file'], 'aws-x')
            self.assertEqual(cost.fleet_clouds(), {'aws-x': 'aws', 'f1': 'oci', 'micro': 'oci'})
            self.assertEqual(evaluate.quote_cost(['B17.1.9'], rows={})['node'], 'f1')
            meta = wake.W.load_fleet_meta()
            self.assertEqual(meta['f1'], {'vcpus': 64, 'hourly_usd': 0.248, 'takes_jobs': True, 'spot': True})
            self.assertFalse(meta['micro']['takes_jobs'])


if __name__ == '__main__':
    unittest.main()
