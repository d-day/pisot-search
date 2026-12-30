"""Tests for what `job.py show` and `job.py list` say about a running or waiting job, and for the
snapshot_min job field. No cloud and no S3: everything is plain data."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE)))
import job as cli  # noqa: E402
import jobs as J  # noqa: E402

NOW = 1_800_000_000


def spec(jid, **kw):
    base = {'id': jid, 't_min': 9, 't_max': 9, 'created_ts': 1, 'started_ts': 1, 'state': 'on'}
    return J.check(dict(base, **kw))


class SnapshotField(unittest.TestCase):
    def test_off_by_default_and_not_stored_when_unused(self):
        job = spec('a-1', copy=True)
        self.assertEqual(job['snapshot_min'], 0)
        self.assertNotIn('snapshot_min', J.stored(job))        # a node that has not updated still reads it

    def test_it_is_stored_when_used(self):
        job = spec('a-1', copy=True, snapshot_min=10)
        self.assertEqual(J.stored(job)['snapshot_min'], 10)

    def test_it_needs_the_run_folder_to_be_copied(self):
        with self.assertRaises(J.BadJob):
            spec('a-1', snapshot_min=10)

    def test_it_must_be_a_whole_number_in_range(self):
        for bad in (-1, 1.5, True, J.MAX_SNAPSHOT_MIN + 1, '5'):
            with self.assertRaises(J.BadJob, msg=repr(bad)):
                spec('a-1', copy=True, snapshot_min=bad)

    def test_a_proof_job_cannot_have_it(self):
        with self.assertRaises(J.BadJob):
            spec('p-1', proof=True, queue='s3://b/queue/q', snapshot_min=5)

    def test_the_command_line_flag_reaches_the_job(self):
        a = cli.parser().parse_args(['start', 'x-1', '--t', '9', '--copy-results', '--snapshot-min', '10'])
        self.assertEqual(cli.wanted(a)['snapshot_min'], 10)
        b = cli.parser().parse_args(['start', 'x-2', '--t', '9', '--copy-results'])
        self.assertNotIn('snapshot_min', cli.wanted(b))


class ExpediteAndTable(unittest.TestCase):
    """`--expedite` and `--table` reach the job; left out, the job is written as before."""

    class MemStore:
        def get(self, jid): return None
        def add(self, j): raise AssertionError('written')
        def jobs(self): return {}, {}
        def nodes(self): return {}

    def parse(self, *extra):
        return cli.parser().parse_args(['start', 'x-1', '--t', '9', '--pin', 'none', *extra])

    def test_left_out_nothing_is_added_to_the_job(self):
        want = cli.wanted(self.parse())
        self.assertNotIn('expedite', want)
        self.assertNotIn('table', want)

    def test_the_flags_reach_the_job(self):
        want = cli.wanted(self.parse('--expedite', '--table', 'auto'))
        self.assertEqual((want['expedite'], want['table']), (True, 'auto'))

    def test_expedite_means_prefer_fastest_and_the_job_keeps_it(self):
        a = cli.parser().parse_args(['start', 'x-1', '--t', '9', '--pin', 'none', '--expedite', '--dry-run',
                                     '--what', 'A small search is run as a new job, only to try the expedite flag of the job command.',
                                     '--learn', 'Whether the expedite flag is stored in the job and also picks the faster node to start.',
                                     '--series', 'This test stands alone and has no follow-up.'])
        self.assertEqual(a.prefer, 'cheapest')
        job, _ = cli.start(self.MemStore(), a, 9100)
        self.assertEqual(a.prefer, 'fastest')
        self.assertIs(job['expedite'], True)

    def test_a_bad_table_name_is_refused(self):
        a = self.parse('--table', 'a b', '--dry-run')
        with self.assertRaises(J.BadJob):
            cli.start(self.MemStore(), a, 9100)


class CopyByDefault(unittest.TestCase):
    """A new test job copies its run folder unless told not to, so its results can be read after the node is off."""

    def want(self, *argv):
        a = cli.parser().parse_args(['start', 'c-1', *argv])
        return cli.with_copy_default(a, cli.wanted(a))

    def test_a_new_search_copies_without_being_asked(self):
        self.assertIs(self.want('--t', '9').get('copy'), True)
        self.assertIs(self.want('--cells', 'B10.1.4', '--alone').get('copy'), True)

    def test_no_copy_results_turns_it_off(self):
        self.assertNotIn('copy', self.want('--t', '9', '--no-copy-results'))

    def test_the_two_flags_together_are_refused(self):
        with self.assertRaises(SystemExit):
            self.want('--t', '9', '--copy-results', '--no-copy-results')

    def test_jobs_that_say_they_are_big_or_are_not_searches_stay_as_they_were(self):
        self.assertNotIn('copy', self.want('--t', '9', '--disk-gb', '120'))
        self.assertNotIn('copy', self.want('--t', '9', '--proof', '--queue', 's3://b/queue/q'))
        self.assertNotIn('copy', self.want('--program', 'echo hi', '--code', 'abc1234'))
        self.assertIs(self.want('--t', '9', '--disk-gb', '120', '--copy-results').get('copy'), True)   # asked for: still on

    def test_a_job_that_already_copies_is_left_alone(self):
        self.assertFalse(J.copy_by_default({'certs': 'x'}))
        self.assertFalse(J.copy_by_default({'proof': True}))
        self.assertTrue(J.copy_by_default({'t_min': 9, 't_max': 9}))


class ShowNotes(unittest.TestCase):
    def notes(self, job, jobs=None, reports=None, data=None):
        return cli.status_notes(job, jobs or {job['id']: job}, reports or {}, data or {}, NOW)

    def test_the_start_time_is_the_nodes_own_note_not_the_creation_time(self):
        job = spec('e-1', created_ts=NOW - 99999)
        out = self.notes(job, data={'aws-east2': {'first_ts': NOW - 3600, 'last_ts': NOW - 60, 'state': 'running'}})
        row = out['ran_on']['aws-east2']
        self.assertEqual(row['state'], 'running')
        self.assertEqual(row['first_started'], cli.iso_utc(NOW - 3600))
        self.assertNotEqual(row['first_started'], cli.iso_utc(NOW - 99999))

    def test_a_running_job_shows_the_nodes_progress_code_and_snapshots(self):
        job = spec('e-1', copy=True, snapshot_min=10)
        reports = {'aws-east2': {'ts': NOW - 30, 'job': 'e-1', 'progress': [0, 1], 'code': 'abc123456789',
                                 'snapshots': [3, 1]}}
        out = self.notes(job, reports=reports)
        self.assertEqual(out['running_on'], {'aws-east2': {'progress': [0, 1], 'snapshots': [3, 1],
                                                            'code': 'abc123456789'}})
        self.assertNotIn('waiting', out)

    def test_a_stale_report_does_not_count_as_running(self):
        job = spec('e-1')
        out = self.notes(job, reports={'n1': {'ts': NOW - 5000, 'job': 'e-1'}})
        self.assertNotIn('running_on', out)
        self.assertIn('waiting', out)

    def test_a_waiting_job_says_what_each_node_is_busy_with_and_what_is_ahead(self):
        mine = spec('mine', created_ts=5)
        ahead = spec('older', created_ts=2)
        running = spec('busy', created_ts=1)
        later = spec('newer', created_ts=9)
        done = spec('finished', created_ts=0, state='done')
        jobs = {j['id']: j for j in (mine, ahead, running, later, done)}
        reports = {'n1': {'ts': NOW, 'job': 'busy'}, 'n2': {'ts': NOW, 'state': 'idle'}}
        out = self.notes(mine, jobs=jobs, reports=reports)['waiting']
        self.assertEqual(out['nodes'], {'n1': 'busy', 'n2': 'idle'})
        self.assertEqual(out['waiting_jobs_ahead'], ['older'])      # not the running, newer or done ones

    def test_a_job_for_one_node_is_not_held_up_by_jobs_for_others(self):
        mine = spec('mine', created_ts=5, shared=False, nodes=['n1'])
        other = spec('other', created_ts=2, shared=False, nodes=['n2'])
        same = spec('same', created_ts=3, shared=False, nodes=['n1'])
        out = self.notes(mine, jobs={j['id']: j for j in (mine, other, same)},
                         reports={'n1': {'ts': NOW, 'state': 'idle'}, 'n2': {'ts': NOW, 'state': 'idle'}})['waiting']
        self.assertEqual(out['waiting_jobs_ahead'], ['same'])
        self.assertEqual(list(out['nodes']), ['n1'])

    def test_a_job_that_never_started_has_no_ran_on(self):
        out = self.notes(spec('e-1', state='stopped'))
        self.assertNotIn('ran_on', out)


class ListShowsCode(unittest.TestCase):
    def test_a_node_line_shows_its_commit_when_it_reports_one(self):
        nodes = {'n1': {'ts': NOW - 10, 'state': 'idle', 'code': '3667656abcde'},
                 'n2': {'ts': NOW - 10, 'state': 'idle'}}
        text = cli.listing({}, {}, nodes, NOW)
        line1 = next(l for l in text.splitlines() if l.strip().startswith('n1'))
        line2 = next(l for l in text.splitlines() if l.strip().startswith('n2'))
        self.assertIn('code 3667656abcde', line1)
        self.assertNotIn('code', line2)


class IntentRecipes(unittest.TestCase):
    ABOUT = ('--what', 'A test job verifies the intent recipe front-end produces a valid job spec.',
             '--learn', 'Whether defaults, cost quote, and job validation succeed with no new job type.',
             '--series', 'This test stands alone as part of the unit tests.')

    def test_measure_cut_builds_valid_job_with_defaults_and_quote(self):
        import contextlib
        import io
        out = io.StringIO()
        a = cli.parser().parse_args([
            'measure-cut', 'cut-demo', '--searcher', 'abc1234', '--profile', 'b1', '--pick-only', *self.ABOUT,
        ])
        with contextlib.redirect_stdout(out):
            start_argv = cli._intent_argv(a)
        self.assertIn('cost quote:', out.getvalue())
        sa = cli.parser().parse_args(start_argv + ['--pin', 'none'])
        want = cli.with_copy_default(sa, cli.wanted(sa))
        self.assertEqual(want['kind'], 'verification')
        self.assertEqual(want['budget_usd'], 2.0)
        self.assertIs(want['copy'], True)
        self.assertEqual(want['cells'], ['B10.1.4', 'B10.1.5', 'B10.1.6', 'B10.1.7'])
        job = J.check(dict(want, id=sa.id, created_ts=1, started_ts=1))
        self.assertFalse(job['proof'])

    def test_check_parity_defaults_to_t9_and_budget_one(self):
        import contextlib
        import io
        out = io.StringIO()
        a = cli.parser().parse_args([
            'check-parity', 'par-demo', '--searcher', 'abc1234', '--dry-run', *self.ABOUT,
        ])
        with contextlib.redirect_stdout(out):
            start_argv = cli._intent_argv(a)
        self.assertIn('cost quote:', out.getvalue())
        sa = cli.parser().parse_args(start_argv + ['--pin', 'none'])
        want = cli.with_copy_default(sa, cli.wanted(sa))
        self.assertEqual((want['t_min'], want['t_max']), (9, 9))
        self.assertEqual(want['budget_usd'], 1.0)
        self.assertEqual(want['kind'], 'verification')
        self.assertIs(want['copy'], True)
        J.check(dict(want, id=sa.id, created_ts=1, started_ts=1))

    def test_estimate_cost_defaults_to_eta_sub_timeout_120_and_budget_two(self):
        import contextlib
        import io
        out = io.StringIO()
        a = cli.parser().parse_args([
            'estimate-cost', 'eta-16', '--t', '16', '--pick-only', *self.ABOUT,
        ])
        with contextlib.redirect_stdout(out):
            start_argv = cli._intent_argv(a)
        self.assertIn('no prior ledger timing for t=16', out.getvalue())
        sa = cli.parser().parse_args(start_argv + ['--pin', 'none'])
        want = cli.with_copy_default(sa, cli.wanted(sa))
        self.assertEqual((want['t_min'], want['t_max']), (16, 16))
        self.assertEqual(want['kind'], 'eta')
        self.assertEqual(want['budget_usd'], 2.0)
        self.assertEqual(want['sub_timeout'], 120)
        self.assertIs(want['copy'], True)
        J.check(dict(want, id=sa.id, created_ts=1, started_ts=1))


if __name__ == '__main__':
    unittest.main()
