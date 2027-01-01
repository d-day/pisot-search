"""The facts about a node come from its cluster file first, docs/fleet.json second (cluster/node_facts.py)."""
import json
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
        self.dir = os.path.join(t.name, 'clusters')
        os.mkdir(self.dir)
        os.mkdir(os.path.join(t.name, 'docs'))
        self.repo, self.fleet = t.name, os.path.join(t.name, 'docs', 'fleet.json')

    def put(self, name, text):
        with open(os.path.join(self.dir, name + '.env'), 'w', encoding='utf-8') as f:
            f.write(text)

    def list(self, *nodes):
        with open(self.fleet, 'w', encoding='utf-8') as f:
            json.dump({'nodes': list(nodes)}, f)

    def get(self, name):
        return node_facts.nodes(self.fleet, self.dir).get(name)

    def size(self, text):
        self.put('x', text)
        return self.get('x').get('vcpus')

    def test_the_cluster_file_wins_and_the_list_fills_the_gaps(self):
        self.put('a', AWS)
        self.list({'name': 'a', 'provider': 'aws', 'hourly_usd': 0.52, 'vcpus': 8, 'place': 'us-west-2'},
                  {'name': 'b', 'provider': 'gcp', 'vcpus': 32})
        a = self.get('a')
        self.assertEqual((a['hourly_usd'], a['vcpus'], a['spot'], a['place']), (0.40, 32, True, 'us-west-2'))
        self.assertEqual(self.get('b')['vcpus'], 32)           # no cluster file on this computer

    def test_a_node_the_list_calls_terminated_stays_terminated(self):
        self.put('a', AWS)
        self.list({'name': 'a', 'state': 'terminated'})
        self.assertEqual(self.get('a')['state'], 'terminated')

    def test_a_flex_node_needs_no_entry_in_the_list(self):
        self.put('flex-1', FLEX)
        f = self.get('f1')                                     # no fleet.json at all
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
        self.assertEqual(node_facts.nodes('/no/such/file.json', '/no/such/folder'), {})

    def test_every_reader_answers_with_no_fleet_json(self):
        self.put('aws-x', AWS)
        self.put('flex-1', FLEX)
        self.put('micro', MICRO)
        with mock.patch.object(wake, 'REPO', self.repo), mock.patch.object(wake.W, 'clusters_dir', lambda: self.dir), \
                mock.patch.object(interrupt, 'REPO', self.repo), mock.patch.object(evaluate, 'FLEET', self.fleet), \
                mock.patch.object(wake.W, 'FLEET', self.fleet), \
                mock.patch.object(node_facts, 'clusters_dir', lambda: self.dir), \
                mock.patch.object(cost, '__file__', os.path.join(self.repo, 'cluster', 'cost.py')):
            self.assertEqual(wake.nodes_that_take_no_jobs(), {'micro'})
            self.assertEqual(wake.node_vcpus({'name': 'flex-1', 'node': 'f1'}), 64)
            self.assertEqual(interrupt.fleet_entry('aws-x')['cluster_file'], 'aws-x')
            self.assertEqual(cost.fleet_clouds(), {'aws-x': 'aws', 'f1': 'oci', 'micro': 'oci'})
            self.assertEqual(evaluate.quote_cost(['B17.1.9'], rows={})['node'], 'f1')
            meta = wake.W.load_fleet_meta()
            self.assertEqual(meta['f1'], {'vcpus': 64, 'hourly_usd': 0.248, 'takes_jobs': True, 'spot': True})
            self.assertFalse(meta['micro']['takes_jobs'])


if __name__ == '__main__':
    unittest.main()
