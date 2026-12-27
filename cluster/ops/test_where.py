"""Tests for the records of where a job's data lives (JobStore.record_data / data_of) and `job.py where`.
No cloud and no S3: the store runs on an in-memory stand-in for the bucket."""
import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE)))
import job as cli  # noqa: E402
import jobs as J  # noqa: E402

NOW = 1_800_000_000


class FakeS3:
    def __init__(self):
        self.objs = {}

    def list_objects_v2(self, Bucket, Prefix, **kw):
        return {'Contents': [{'Key': k, 'ETag': 'e'} for k in sorted(self.objs) if k.startswith(Prefix)],
                'IsTruncated': False}


class FakeQ:
    prefix, bucket = 'queue/jobs', 'b'

    def __init__(self):
        self.s3 = FakeS3()

    def _put(self, key, data, **cond):
        self.s3.objs[key] = data
        return True

    def _get_json(self, key):
        raw = self.s3.objs.get(key)
        return json.loads(raw) if raw else None


def store():
    s = J.JobStore.__new__(J.JobStore)
    s.uri, s.q, s._cache = 's3://b/queue/jobs', FakeQ(), {}
    return s


def spec(jid, **kw):
    return J.check(dict({'id': jid, 't_min': 9, 't_max': 9, 'created_ts': 1, 'started_ts': 1}, **kw))


NOTE = {'dir': 'speculative/big-1', 'gb': 310, 'first_ts': NOW - 7200, 'last_ts': NOW - 3600,
        'state': 'ended', 'exists': True}


class Notes(unittest.TestCase):
    def test_a_note_is_kept_per_job_and_node_and_read_back(self):
        s = store()
        self.assertTrue(s.record_data('big-1', 'aws-east1', NOTE))
        self.assertTrue(s.record_data('big-1', 'aws-east2', dict(NOTE, gb=12)))
        got = s.data_of('big-1')
        self.assertEqual(sorted(got), ['aws-east1', 'aws-east2'])
        self.assertEqual((got['aws-east1']['gb'], got['aws-east2']['gb']), (310, 12))
        self.assertEqual(got['aws-east1']['job'], 'big-1')
        self.assertEqual(got['aws-east1']['dir'], 'speculative/big-1')

    def test_a_node_writing_again_replaces_its_note(self):
        s = store()
        s.record_data('big-1', 'aws-east1', dict(NOTE, state='running', gb=0))
        s.record_data('big-1', 'aws-east1', NOTE)
        got = s.data_of('big-1')
        self.assertEqual((len(got), got['aws-east1']['state'], got['aws-east1']['gb']), (1, 'ended', 310))

    def test_another_job_with_a_similar_id_is_not_mixed_in(self):
        s = store()
        s.record_data('big-1', 'aws-east1', NOTE)
        s.record_data('big-10', 'aws-east2', NOTE)
        s.record_data('big', 'aws-west2', NOTE)
        self.assertEqual(sorted(s.data_of('big-1')), ['aws-east1'])
        self.assertEqual(sorted(s.data_of('big')), ['aws-west2'])

    def test_only_the_known_fields_are_written(self):
        s = store()
        s.record_data('big-1', 'aws-east1', dict(NOTE, secret='x', path='/var/lib/pisot/data/speculative/big-1'))
        got = s.data_of('big-1')['aws-east1']
        self.assertNotIn('secret', got)
        self.assertNotIn('path', got)

    def test_no_note_is_an_empty_answer(self):
        self.assertEqual(store().data_of('nothing-1'), {})

    def test_job_nodes_uses_the_owner_first_then_the_notes_then_the_reports(self):
        s = store()
        reports = {'aws-west2': {'ts': NOW, 'ran_jobs': ['big-1']}}
        self.assertEqual(s.job_nodes('big-1', reports=reports), ['aws-west2'])      # the old way still works
        s.record_data('big-1', 'aws-east1', NOTE)
        self.assertEqual(s.job_nodes('big-1', reports=reports), ['aws-east1'])      # the note is firmer
        s.q._put(s._key('claims', 'big-1'), json.dumps({'node': 'oci-big-1', 'ts': 1}).encode())
        self.assertEqual(s.job_nodes('big-1', reports=reports), ['oci-big-1'])      # an owner claim beats both

    def test_a_job_that_ran_long_ago_is_found_although_the_reports_forgot_it(self):
        s = store()
        s.record_data('old-1', 'aws-east1', NOTE)
        self.assertEqual(s.job_nodes('old-1', reports={'aws-east1': {'ts': NOW, 'ran_jobs': ['new-9']}}),
                         ['aws-east1'])

    def test_a_store_without_notes_still_answers_job_nodes(self):
        class Plain:                            # the kind of stand-in the node tests use
            def owner(self, jid):
                return None

            def nodes(self):
                return {}

            def get(self, jid):
                return None
        self.assertEqual(J.JobStore.job_nodes(Plain(), 'x-1', reports={'n': {'ran_jobs': ['x-1']}}), ['n'])


class Where(unittest.TestCase):
    def rows(self, s, jid='big-1', reports=None, states=None):
        return cli.where_rows(s, jid, reports or {}, states)

    def test_notes_carry_the_size_folder_and_state(self):
        s = store()
        s.record_data('big-1', 'aws-east1', NOTE)
        (row,) = self.rows(s, states={'aws-east1': 'stopped'})
        self.assertEqual((row['node'], row['gb'], row['dir'], row['fleet_state']),
                         ('aws-east1', 310, 'speculative/big-1', 'stopped'))
        text = cli.where_text('big-1', [row], NOW)
        self.assertIn('its data is on aws-east1', text)
        self.assertIn('about 310 GB', text)
        self.assertIn('in speculative/big-1 under its data folder', text)
        self.assertIn('machine state: stopped', text)
        self.assertIn('--same-node-as big-1 --wake auto', text)

    def test_a_job_from_before_the_notes_is_found_in_the_reports_and_takes_the_bigger_size(self):
        s = store()
        s.record_data('big-1', 'aws-east1', dict(NOTE, gb=100))
        reports = {'aws-east1': {'ts': NOW, 'disk_job_growth_gb': {'big-1': 250}},
                   'aws-east2': {'ts': NOW, 'ran_jobs': ['big-1']}, 'aws-west2': {'ts': NOW, 'ran_jobs': ['other']}}
        rows = {r['node']: r for r in self.rows(s, reports=reports)}
        self.assertEqual(sorted(rows), ['aws-east1', 'aws-east2'])
        self.assertEqual(rows['aws-east1']['gb'], 250)
        self.assertEqual(rows['aws-east2']['source'], 'report')

    def test_an_owner_claim_counts_and_is_marked(self):
        s = store()
        s.q._put(s._key('claims', 'big-1'), json.dumps({'node': 'oci-big-1', 'ts': 1}).encode())
        (row,) = self.rows(s)
        self.assertTrue(row['owner'])
        self.assertIn('owner of the job', cli.where_text('big-1', [row], NOW))

    def test_a_job_that_names_one_node_is_the_last_resort(self):
        s = store()
        s.get = lambda jid: {'nodes': ['aws-west2']} if jid == 'chk-1' else None
        (row,) = self.rows(s, 'chk-1')
        self.assertEqual((row['node'], row['source']), ('aws-west2', 'the job names it (--node)'))

    def test_nothing_known_says_so_and_how_to_go_on(self):
        s = store()
        s.get = lambda jid: None
        self.assertEqual(self.rows(s, 'nope-1'), [])
        self.assertIn('no record of where it ran', cli.where_text('nope-1', [], NOW))
        self.assertIn('--node', cli.where_text('nope-1', [], NOW))

    def test_machine_states_are_said_plainly(self):
        row = dict(NOTE, node='aws-east1', source='note')
        for state, want in (('running', 'machine state: running'), ('stopped', 'its disk stays'),
                            ('not in the fleet list', 'teardown archive'), (None, 'could not be read just now')):
            text = cli.where_text('big-1', [dict(row, fleet_state=state)], NOW)
            self.assertIn(want, text, state)

    def test_data_that_is_gone_is_marked(self):
        row = dict(NOTE, node='aws-east1', source='note', exists=False, fleet_state='running')
        self.assertIn('(gone)', cli.where_text('big-1', [row], NOW))

    def run_main(self, argv, s, states=None):
        out = io.StringIO()
        with mock.patch.object(cli.J, 'JobStore', lambda *a, **k: s), \
                mock.patch.object(cli, 'fleet_states', lambda now: states), \
                contextlib.redirect_stdout(out):
            code = cli.main(['--jobs', 's3://b/queue/jobs', *argv])
        return code, out.getvalue()

    def test_the_command_prints_and_exits_0_when_found_and_1_when_not(self):
        s = store()
        s.record_data('big-1', 'aws-east1', NOTE)
        s.get = lambda jid: None
        code, out = self.run_main(['where', 'big-1'], s, states={'aws-east1': 'stopped'})
        self.assertEqual(code, 0)
        self.assertIn('its data is on aws-east1', out)
        code, out = self.run_main(['where', 'nope-1'], s)
        self.assertEqual(code, 1)
        self.assertIn('no record of where it ran', out)

    def test_json_output_is_a_list_of_nodes(self):
        s = store()
        s.record_data('big-1', 'aws-east1', NOTE)
        code, out = self.run_main(['where', 'big-1', '--json'], s, states={'aws-east1': 'running'})
        self.assertEqual(code, 0)
        (row,) = json.loads(out)
        self.assertEqual((row['node'], row['gb'], row['fleet_state']), ('aws-east1', 310, 'running'))

    def test_a_follow_up_with_same_node_as_is_pinned_by_the_note_alone(self):
        """No owner and nothing in the reports: the note still tells `start` where the data is."""
        s = store()
        s.record_data('big-1', 'aws-east1', NOTE)
        self.assertEqual(s.job_nodes('big-1', reports={}), ['aws-east1'])


if __name__ == '__main__':
    unittest.main()
