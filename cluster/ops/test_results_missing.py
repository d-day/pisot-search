"""Tests for `job.py results` when a node that ran the job has no folder in the copy yet.
No cloud and no S3: `collect` and the store are stand-ins."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE)))
import job as cli  # noqa: E402
import jobs as J  # noqa: E402


def make_job(jid='lj-1', **kw):
    return J.check(dict({'id': jid, 't_min': 12, 't_max': 12, 'created_ts': 1, 'started_ts': 1, 'copy': True}, **kw))


class Store:
    def __init__(self, ran, fail=False):
        self.ran, self.fail = ran, fail

    def job_nodes(self, jid, reports=None):
        if self.fail:
            raise J.S3Transient('cannot read')
        return list(self.ran)


class NoNodesStore:
    """A stand-in with no job_nodes at all, as some test stores are."""


class ShowResults(unittest.TestCase):
    def run_show(self, store, have):
        """have: the node folders collect finds."""
        with tempfile.TemporaryDirectory() as tmp:
            folders = []
            for n in have:
                d = os.path.join(tmp, n)
                os.makedirs(d)
                folders.append(d)
            out = io.StringIO()
            with mock.patch.object(cli, 'collect', return_value=folders), contextlib.redirect_stdout(out):
                ok = cli.show_results(store, make_job())
        return ok, out.getvalue()

    def test_every_node_present_passes_without_a_warning(self):
        ok, text = self.run_show(Store(['a', 'b']), ['a', 'b'])
        self.assertTrue(ok)
        self.assertNotIn('ran this job but nothing', text)

    def test_a_node_that_ran_but_has_no_folder_is_named_and_fails(self):
        ok, text = self.run_show(Store(['a', 'b', 'c']), ['a', 'b'])
        self.assertFalse(ok)
        self.assertIn('c ran this job but nothing from it is here yet', text)
        self.assertIn('results lj-1', text)
        self.assertNotIn('a ran this job', text)
        self.assertNotIn('b ran this job', text)

    def test_several_missing_nodes_each_get_a_line(self):
        ok, text = self.run_show(Store(['a', 'b', 'c']), ['a'])
        self.assertFalse(ok)
        self.assertIn('b ran this job but nothing', text)
        self.assertIn('c ran this job but nothing', text)

    def test_a_folder_of_a_node_that_did_not_run_is_not_a_problem(self):
        ok, text = self.run_show(Store(['a']), ['a', 'extra'])
        self.assertTrue(ok)
        self.assertNotIn('ran this job but nothing', text)

    def test_unreadable_node_list_is_not_a_warning(self):
        ok, text = self.run_show(Store(['a', 'b'], fail=True), ['a'])
        self.assertTrue(ok)
        self.assertNotIn('ran this job but nothing', text)

    def test_store_without_job_nodes_is_not_a_warning(self):
        ok, text = self.run_show(NoNodesStore(), ['a'])
        self.assertTrue(ok)
        self.assertNotIn('ran this job but nothing', text)

    def test_nothing_copied_keeps_its_own_message(self):
        ok, text = self.run_show(Store(['a']), [])
        self.assertTrue(ok)
        self.assertIn('no node has copied anything', text)
        self.assertNotIn('ran this job but nothing', text)


class MissingNodes(unittest.TestCase):
    def test_program_job_has_one_folder_not_one_per_node(self):
        job = {'id': 'p-1', 'program': True}
        self.assertEqual(cli.missing_nodes(Store(['a', 'b']), job, ['/x/p-1']), [])

    def test_names_are_compared_by_folder_name(self):
        job = {'id': 'j', 'program': False}
        self.assertEqual(cli.missing_nodes(Store(['aws-west2', 'oci-e5-ad1']), job,
                                           ['/runs/j/aws-west2']), ['oci-e5-ad1'])


if __name__ == '__main__':
    unittest.main()
