"""The claim loop of a work-list job (work_list_runner.py), on the real WorkList over the fake table
of cluster/test_work_list.py.  The items' programs are real child processes (tiny python scripts).

  python3 -m unittest cluster.node.test_work_list_runner -v
"""
import argparse
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, 'cluster'))
sys.path.insert(0, HERE)
import program_job as PJ  # noqa: E402
import run_about  # noqa: E402
import work_list as wl  # noqa: E402
import work_list_runner as R  # noqa: E402
import work_list_s3 as WS3  # noqa: E402
from piece_store import S3Transient  # noqa: E402
from test_work_list import LIST, FakeTable, make, other  # noqa: E402
from piece_store_dynamo import DynamoPieceStore  # noqa: E402
from test_work_list_s3 import FakeS3  # noqa: E402

OK = ('import json,sys; p=json.load(open(sys.argv[1])); '
      'json.dump({"complete": True, "k": p["k"]}, open(sys.argv[2]+"/result.json","w"))')
FAIL = 'import sys; sys.exit(1)'
NO_MARK = 'import json,sys; json.dump({"complete": False}, open(sys.argv[2]+"/result.json","w"))'
SLOW = ('import json,sys,time; time.sleep(0.6); '
        'json.dump({"complete": True}, open(sys.argv[2]+"/result.json","w"))')
HANG = 'import time; time.sleep(60)'
# The description every job needs before a node runs it (cluster/run_about.py).
ABOUT = run_about.encode({
    'what': 'A test of the runner itself: it starts a few tiny programs and checks that their files are copied.',
    'learn': 'Whether the runner does its work when a description is given, so that nothing here is skipped.',
    'series': 'This test stands alone, as part of the unit tests.'})
ACCOUNT = '4321' * 3                    # made up, and built here so no real-looking id sits in the source
ARN = 'arn:aws:sts::' + ACCOUNT + ':assumed-role/r/i-1'


class Env:
    """A fake table with n items, a clock that the loop's sleeps move, and a runner for a program."""

    def __init__(self, n=3, owner='n1/1', **kw):
        self.tmp = tempfile.TemporaryDirectory()
        self.w, self.f, self.clock = make(n, owner=owner, **kw)
        self.f.attach_clock(self.clock, 0.0)
        self.logs = []
        self.children = []
        self.stopped = False

    def close(self):
        for c in self.children:
            if c.poll() is None:
                c.kill()
                c.wait()
        self.tmp.cleanup()

    def sleep(self, s):
        self.clock.t += s                 # time passes for the lease; the real wait is short
        time.sleep(0.02)

    def runner(self, script, w=None, **kw):
        w = w or self.w
        run_dir = os.path.join(self.tmp.name, w.owner.replace('/', '_'))
        out = os.path.join(run_dir, 'out')
        os.makedirs(out, exist_ok=True)

        def spawn(item_file, item_out, item_id, attempt):
            c = subprocess.Popen([sys.executable, '-c', script, item_file, item_out],
                                 start_new_session=True)
            self.children.append(c)
            return c
        args = dict(spawn=spawn, kill=lambda c: R.kill_group(c, grace=0.2, sleep=time.sleep),
                    stop=lambda: self.stopped, log=self.logs.append, sleep=self.sleep, tick=1.0,
                    idle_poll=1.0, pause=1.0, finish_retry_s=100.0, max_outage_s=100.0, clock=self.clock.mono)
        args.update(kw)
        return R.ListRunner(w, out, run_dir, **args)


class Loop(unittest.TestCase):
    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.close)

    def test_one_node_does_every_item_once_and_the_results_are_recorded(self):
        r = self.e.runner(OK)
        self.assertEqual(r.run(), 'done')
        self.assertEqual(sorted(r.done_here), ['i000', 'i001', 'i002'])
        self.assertEqual(self.e.w.counts()['done'], 3)
        rec = self.e.w.read_result('i001')
        self.assertEqual((rec['complete'], rec['result']['k']), (True, 1))
        self.assertTrue(os.path.isfile(os.path.join(r.out, 'i001', '1', 'result.json')))

    def test_an_item_that_keeps_failing_is_skipped_after_three_and_the_list_is_incomplete(self):
        def spawn(item_file, item_out, item_id, attempt):
            script = FAIL if item_id == 'i000' else OK
            c = subprocess.Popen([sys.executable, '-c', script, item_file, item_out], start_new_session=True)
            self.e.children.append(c)
            return c
        in_order = type('InOrder', (), {'shuffle': staticmethod(lambda x: None)})()     # the failing item is first
        r = self.e.runner(OK, spawn=spawn, rng=in_order)
        self.assertEqual(r.run(), 'incomplete')
        self.assertEqual(r.skipped, ['i000'])
        self.assertEqual(r.failed_here.count('i000'), 3)
        self.assertEqual(sorted(r.done_here), ['i001', 'i002'])
        self.assertEqual(self.e.w.status()['i000'].failures, 3)        # not tried a 4th time

    def test_exit_0_without_the_complete_mark_is_a_failure_not_a_result(self):
        r = self.e.runner(NO_MARK, fail_cap=1)
        self.assertEqual(r.run(), 'incomplete')
        self.assertEqual(r.done_here, [])
        self.assertEqual(self.e.w.counts()['done'], 0)
        self.assertTrue(any('complete' in s for s in self.e.logs))

    def test_a_result_file_does_not_count_when_the_program_exited_with_an_error(self):
        script = ('import json,sys; json.dump({"complete": True}, open(sys.argv[2]+"/result.json","w")); sys.exit(3)')
        r = self.e.runner(script, fail_cap=1)
        self.assertEqual(r.run(), 'incomplete')
        self.assertEqual(self.e.w.counts()['done'], 0)

    def test_a_clock_that_cannot_be_checked_stops_the_node_before_it_claims(self):
        self.e.f.date_override = 'not a date'                  # replies with no usable Date header
        r = self.e.runner(OK)
        self.assertEqual(r.run(), 'failed')
        self.assertIn('clock', r.fatal)
        self.assertEqual(self.e.children, [])

    def test_the_lease_is_renewed_while_the_program_runs(self):
        e = Env(1, lease_s=30)
        self.addCleanup(e.close)
        r = e.runner(SLOW)
        self.assertEqual(r.run(), 'done')
        self.assertGreaterEqual(e.w.counters['renewals'], 1)

    def test_a_stop_request_ends_the_program_and_gives_the_lease_back(self):
        r = self.e.runner(HANG)
        calls = []

        def stop():
            calls.append(1)
            return len(calls) > 6            # asked for after the program has started
        r.stop = stop
        self.assertEqual(r.run(), 'stopped')
        self.assertEqual(r.done_here, [])
        self.assertTrue(all(c.poll() is not None for c in self.e.children))     # nothing left running
        self.assertEqual(self.e.w.counts()['leased'], 0)                       # given back, claimable at once
        self.assertEqual(max(s.failures for s in self.e.w.status().values()), 0)   # a stop is not a failure

    def test_a_lost_lease_stops_the_program_and_records_nothing(self):
        e = Env(1)
        self.addCleanup(e.close)
        r = e.runner(HANG)
        real = e.w.renew
        e.w.due = lambda lease: True
        e.w.renew = lambda lease: (setattr(lease, 'lost', True) or False)
        calls = []

        def stop():
            calls.append(1)
            return len(calls) > 40           # safety: the test must not hang
        r.stop = stop
        r._work(e.w.try_claim('i000')[0])
        self.assertTrue(any('lost' in s for s in e.logs))
        self.assertTrue(all(c.poll() is not None for c in e.children))
        self.assertEqual(e.w.counts()['done'], 0)
        self.assertEqual(e.w.status()['i000'].failures, 0)
        del real

    def test_a_skewed_clock_stops_the_node_before_it_claims_anything(self):
        e = Env(2)
        self.addCleanup(e.close)
        e.f.attach_clock(e.clock, 3600.0)                    # this node is an hour ahead of the table
        r = e.runner(OK)
        self.assertEqual(r.run(), 'failed')
        self.assertIn('clock', r.fatal)
        self.assertEqual(e.children, [])
        self.assertEqual(e.w.counters['claims_won'], 0)

    def test_access_denied_ends_the_node_and_is_not_retried(self):
        self.e.f.update_script = ['denied'] * 20
        r = self.e.runner(OK)
        self.assertEqual(r.run(), 'failed')
        self.assertIn('refused', r.fatal)
        self.assertEqual(self.e.children, [])

    def test_a_result_that_cannot_be_recorded_at_once_is_kept_and_sent_again(self):
        e = Env(1)
        self.addCleanup(e.close)
        e.f.put_script = ['throttle'] * 5                    # the first finish gives up after its 5 tries
        r = e.runner(OK)
        self.assertEqual(r.run(), 'done')
        rec = e.w.read_result('i000')
        self.assertEqual((rec['result']['k'], rec['attempt']), (0, 1))          # the first run's result, kept and sent again
        self.assertEqual(len(e.children), 1)                                   # the program did not run a second time

    def test_a_result_too_big_for_the_table_counts_as_a_failure(self):
        e = Env(1)
        self.addCleanup(e.close)
        big = ('import json,sys; json.dump({"complete": True, "pad": "x"*500000}, '
               'open(sys.argv[2]+"/result.json","w"))')
        r = e.runner(big, fail_cap=1)
        self.assertEqual(r.run(), 'incomplete')
        self.assertEqual(e.w.status()['i000'].failures, 1)
        self.assertTrue(any('cannot be stored' in s for s in e.logs))

    def test_two_nodes_share_the_list_and_each_item_has_one_result(self):
        e = Env(8)
        self.addCleanup(e.close)
        w2 = other(e.w, 'n2/1')
        runs = [e.runner(OK), e.runner(OK, w=w2)]
        out = {}

        def go(i):
            out[i] = runs[i].run()
        ts = [threading.Thread(target=go, args=(i,)) for i in (0, 1)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(60)
        self.assertEqual(out, {0: 'done', 1: 'done'})
        self.assertEqual(e.w.counts()['done'], 8)
        got = sorted(runs[0].done_here + runs[1].done_here)
        self.assertEqual(got, sorted(f'i{k:03d}' for k in range(8)))     # nothing done twice


class Safety(unittest.TestCase):
    """What keeps two nodes from recording one item, and a node from outliving its work."""

    def setUp(self):
        self.e = Env(1)
        self.addCleanup(self.e.close)

    def runner(self, script, e=None, **kw):
        e = e or self.e
        r = e.runner(script, **kw)
        n = [0]

        def stop():
            n[0] += 1
            return n[0] > 60                     # a safety net: a broken loop must not hang the test
        if 'stop' not in kw:
            r.stop = stop
        return r

    def lease(self):
        lease = self.e.w.try_claim('i000')[0]
        lease.payload = {'k': 0}
        return lease

    def nothing_recorded_and_given_back(self):
        self.assertEqual(self.e.w.counts()['done'], 0)
        self.assertEqual(self.e.w.counts()['leased'], 0)
        self.assertEqual(self.e.w.status()['i000'].failures, 0)
        self.assertTrue(all(c.poll() is not None for c in self.e.children))

    def test_access_denied_while_an_item_runs_ends_the_node_as_failed_and_not_as_stopped(self):
        r = self.runner(HANG)
        self.e.w.due = lambda lease: True

        def denied(lease):
            raise wl.DynamoPermanent(f'User: {ARN} is not authorized')
        self.e.w.renew = denied
        self.assertEqual(r.run(), 'failed')              # a stop would end the whole job service as a budget stop
        self.assertIn('refused', r.fatal)
        self.assertNotIn(ACCOUNT, r.fatal)               # the summary goes to S3
        self.assertEqual(len(self.e.children), 1)        # not claimed again
        self.nothing_recorded_and_given_back()

    def test_a_lease_that_is_not_trusted_stops_the_program_and_records_nothing(self):
        r = self.runner(HANG)
        self.e.w.trusted = lambda lease: False
        r._work(self.lease())
        self.assertTrue(any('untrusted' in s for s in self.e.logs), self.e.logs)
        self.nothing_recorded_and_given_back()

    def test_a_renewal_that_cannot_be_confirmed_stops_the_program_once_the_lease_is_not_trusted(self):
        r = self.runner(HANG)
        self.e.w.due = lambda lease: True

        def down(lease):
            raise S3Transient('the table is down')
        self.e.w.renew = down
        self.e.w.trusted = lambda lease: False
        r._work(self.lease())
        self.assertTrue(any('untrusted' in s for s in self.e.logs), self.e.logs)
        self.nothing_recorded_and_given_back()

    def test_a_program_that_ends_as_the_lease_runs_out_records_nothing(self):
        def spawn(item_file, item_out, item_id, attempt):
            c = subprocess.Popen([sys.executable, '-c', OK, item_file, item_out], start_new_session=True)
            c.wait()                                       # it has ended before the first check
            self.e.children.append(c)
            return c
        r = self.runner(OK, spawn=spawn)
        self.e.w.trusted = lambda lease: False
        r._work(self.lease())
        self.nothing_recorded_and_given_back()

    def test_a_result_that_waits_is_dropped_when_the_lease_turns_out_to_be_lost(self):
        lease = self.lease()
        self.e.f.put_script = ['throttle'] * 5
        self.e.w.due = lambda lease: True
        self.e.w.renew = lambda lease: (setattr(lease, 'lost', True) or False)
        r = self.runner(OK)
        r._finish(lease, {'complete': True}, True, '')
        self.assertEqual(self.e.w.counts()['done'], 0)
        self.assertTrue(any('no longer ours' in s for s in self.e.logs), self.e.logs)

    def test_a_waiting_result_keeps_the_lease_alive(self):
        e = Env(1, lease_s=30)
        self.addCleanup(e.close)
        e.f.put_script = ['throttle'] * 60                  # twelve rounds of five tries, 5 s apart: 60 s
        r = self.runner(OK, e=e, pause=5.0, finish_retry_s=1000.0)
        self.assertEqual(r.run(), 'done')
        self.assertGreaterEqual(e.w.counters['renewals'], 1)
        self.assertEqual(len(e.children), 1)

    def test_access_denied_while_a_result_is_recorded_ends_the_node_and_is_not_retried(self):
        self.e.f.put_script = ['denied']                    # the next put would work
        r = self.runner(OK)
        self.assertEqual(r.run(), 'failed')
        self.assertIn('refused', r.fatal)
        self.assertEqual(self.e.w.counts()['done'], 0)
        self.assertEqual(len(self.e.children), 1)

    def test_a_failing_item_waits_longer_each_time_before_it_is_taken_again(self):
        sleeps = []

        def sleep(s):
            sleeps.append(s)
            self.e.sleep(s)
        r = self.runner(FAIL, sleep=sleep)
        self.assertEqual(r.run(), 'incomplete')
        self.assertEqual([s for s in sleeps if s > 1.0], [5.0, 10.0, 15.0])

    def test_a_stop_while_the_table_does_not_answer_is_a_stop_and_not_a_failure(self):
        self.e.f.query_script = ['5xx'] * 200
        calls = []

        def stop():
            calls.append(1)
            return len(calls) > 3
        r = self.runner(OK, stop=stop)
        self.assertEqual(r.run(), 'stopped')
        self.assertIsNone(r.fatal)

    def test_a_stop_while_a_result_waits_gives_the_lease_back(self):
        lease = self.lease()
        self.e.f.put_script = ['throttle'] * 5
        r = self.runner(OK, stop=lambda: True)
        r._finish(lease, {'complete': True}, True, '')
        self.assertEqual(self.e.w.counts()['done'], 0)
        self.assertEqual(self.e.w.counts()['leased'], 0)
        self.assertTrue(any('given back' in s for s in self.e.logs), self.e.logs)

    @unittest.skipUnless(hasattr(os, 'killpg'), 'process groups: a node (Linux) only')
    def test_what_a_program_started_does_not_outlive_its_item(self):
        script = ('import json,subprocess,sys; '
                  'b=subprocess.Popen([sys.executable,"-c","import time; time.sleep(60)"]); '
                  'open(sys.argv[2]+"/bg.pid","w").write(str(b.pid)); '
                  'json.dump({"complete": True}, open(sys.argv[2]+"/result.json","w"))')
        r = self.runner(script)
        self.assertEqual(r.run(), 'done')
        with open(os.path.join(r.out, 'i000', '1', 'bg.pid')) as f:
            pid = int(f.read())

        def alive():
            try:
                with open(f'/proc/{pid}/stat') as f:
                    return f.read().rsplit(')', 1)[1].split()[0] != 'Z'
            except OSError:
                return False
        end = time.time() + 5
        while alive() and time.time() < end:
            time.sleep(0.05)
        self.assertFalse(alive(), 'the program left a process behind')

    def test_a_failure_the_table_did_not_record_still_counts_against_the_cap(self):
        e = Env(1)
        self.addCleanup(e.close)
        big = ('import json,sys; json.dump({"complete": True, "pad": "x"*500000}, '
               'open(sys.argv[2]+"/result.json","w"))')

        def spawn(item_file, item_out, item_id, attempt):
            e.f.update_script = ['5xx'] * 40                 # the lease cannot be given back with its failure
            c = subprocess.Popen([sys.executable, '-c', big, item_file, item_out], start_new_session=True)
            e.children.append(c)
            return c
        r = self.runner(OK, e=e, spawn=spawn, fail_cap=1)
        self.assertEqual(r.run(), 'incomplete')
        self.assertEqual(len(e.children), 1)
        self.assertEqual(r.uncounted, {'i000': 1})

    def test_an_item_whose_id_is_not_a_safe_folder_name_is_never_claimed(self):
        e = Env(0)
        self.addCleanup(e.close)
        e.w.add_items({'i000': {'k': 0}, '..': {}, '.hidden': {}})      # as another program might have written them
        r = self.runner(OK, e=e)
        states = e.w.status()
        self.assertEqual(r._take(states).item_id, 'i000')
        self.assertIsNone(r._take({k: v for k, v in states.items() if k != 'i000'}))
        self.assertEqual(e.w.counts()['leased'], 1)         # only i000, by the first call

    def test_a_full_disk_or_a_program_that_cannot_start_gives_the_lease_back_and_ends_failed(self):
        def spawn(item_file, item_out, item_id, attempt):
            raise OSError(28, 'No space left on device')
        r = self.runner(OK, spawn=spawn)
        self.assertEqual(r.run(), 'failed')
        self.assertIn('cannot start item i000', r.fatal)
        self.nothing_recorded_and_given_back()

    def test_a_failed_item_whose_report_does_not_reach_the_table_still_counts_against_the_cap(self):
        e = Env(1)
        self.addCleanup(e.close)

        def spawn(item_file, item_out, item_id, attempt):
            e.f.update_script = ['throttle'] * 400          # the failure cannot be recorded
            c = subprocess.Popen([sys.executable, '-c', FAIL, item_file, item_out], start_new_session=True)
            e.children.append(c)
            return c
        r = self.runner(OK, e=e, spawn=spawn, fail_cap=1, pause=5.0, finish_retry_s=20.0)
        self.assertEqual(r.run(), 'incomplete')
        self.assertEqual(r.uncounted, {'i000': 1})
        self.assertEqual(len(e.children), 1)

    def test_a_result_is_complete_only_when_the_file_says_true(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        path = os.path.join(d.name, 'result.json')
        for text, complete in (('{"complete": true, "k": 1}', True), ('{"k": 1}', False), ('{"complete": 1}', False),
                               ('{"complete": "yes"}', False), ('{"complete": false}', False), ('[true]', False),
                               ('not json', False)):
            with self.subTest(text):
                with open(path, 'w') as f:
                    f.write(text)
                self.assertEqual(R.ListRunner._read_result(d.name, 0)[1], complete)
        self.assertFalse(R.ListRunner._read_result(d.name, 1)[1])         # exit status 1 beats the file
        os.remove(path)
        self.assertFalse(R.ListRunner._read_result(d.name, 0)[1])         # no file

    def test_the_list_is_opened_for_this_job_and_this_node_with_the_lease_of_the_job(self):
        seen = {}

        class FakeStore:
            def __new__(cls, **kw):
                seen.update(kw)
                return self.e.w.store
        import piece_store_dynamo
        with mock.patch.object(piece_store_dynamo, 'DynamoPieceStore', FakeStore):
            work = R.make_list('job-7', 'aws-east1', 1200, {})
        self.assertEqual((seen['host'], seen['namespace']), ('aws-east1', ''))
        self.assertEqual((work.list_id, work.owner, work.lease_ms), ('job-7', 'aws-east1/1', 1200 * 1000))

    def test_a_renewal_refused_for_the_clock_gives_the_lease_back_and_records_nothing(self):
        r = self.runner(HANG)
        self.e.w.due = lambda lease: True
        self.e.w.renew = lambda lease: (setattr(lease, 'skewed', True) or False)
        r._work(self.lease())
        self.assertTrue(any('skewed' in s for s in self.e.logs), self.e.logs)
        self.nothing_recorded_and_given_back()

    def test_a_result_that_cannot_be_recorded_is_dropped_after_the_resend_limit(self):
        self.e.f.put_script = ['throttle'] * 400
        lease = self.lease()
        r = self.runner(OK, pause=5.0, finish_retry_s=20.0)
        r._finish(lease, {'complete': True}, True, '')
        self.assertEqual(self.e.w.counts()['done'], 0)
        self.assertTrue(any('could not be recorded' in s for s in self.e.logs), self.e.logs)

    def test_a_table_that_does_not_answer_for_too_long_ends_the_node(self):
        self.e.f.query_script = ['5xx'] * 10000
        r = self.runner(OK, pause=5.0, max_outage_s=20.0)
        self.assertEqual(r.run(), 'failed')
        self.assertIn('did not answer', r.fatal)

    def test_the_output_is_copied_to_s3_before_the_result_is_recorded(self):
        saved = []

        def save(path, name):
            saved.append((os.path.basename(os.path.dirname(path)), name, self.e.w.counts()['done']))
            return True
        r = self.runner(OK, save=save)
        self.assertEqual(r.run(), 'done')
        self.assertEqual(saved, [('i000', 'i000/1', 0)])           # nothing recorded yet when it was copied
        self.assertEqual(self.e.w.counts()['done'], 1)

    def test_a_result_is_not_recorded_while_the_output_cannot_be_copied_and_the_node_gives_up_after_three(self):
        r = self.runner(OK, save=lambda path, name: False, pause=5.0, finish_retry_s=20.0)
        self.assertEqual(r.run(), 'failed')
        self.assertIn('could not be copied', r.fatal)
        self.assertEqual(self.e.w.counts()['done'], 0)
        self.assertEqual(self.e.w.counts()['leased'], 0)
        self.assertEqual(len(self.e.children), 3)                    # run again each time, then the node stops
        self.assertEqual(self.e.w.status()['i000'].failures, 0)      # an outage is not a failure of the item

    def test_an_output_that_is_copied_at_the_second_try_is_recorded(self):
        tries = []

        def save(path, name):
            tries.append(1)
            return len(tries) > 1
        r = self.runner(OK, save=save, pause=5.0, finish_retry_s=100.0)
        self.assertEqual(r.run(), 'done')
        self.assertEqual((len(tries), len(self.e.children)), (2, 1))

    def test_a_failed_item_is_not_copied_before_it_is_reported(self):
        saved = []
        r = self.runner(FAIL, save=lambda path, name: saved.append(name) or True, fail_cap=1)
        self.assertEqual(r.run(), 'incomplete')
        self.assertEqual(saved, [])

    def test_a_stop_while_the_output_is_copied_gives_the_lease_back(self):
        asked = []

        def stop():
            return len(asked) >= 1
        r = self.runner(OK, save=lambda path, name: asked.append(1) and False, stop=stop, pause=5.0)
        self.assertEqual(r.run(), 'stopped')
        self.assertEqual((len(asked), r.unsaved), (1, 0))             # not asked again, and a stop is not a failed copy
        self.assertEqual(self.e.w.counts()['done'], 0)
        self.assertEqual(self.e.w.counts()['leased'], 0)

    def test_an_output_with_files_left_out_counts_as_a_failure_of_the_item(self):
        r = self.runner(OK, save=lambda path, name: 'skipped', fail_cap=1)
        self.assertEqual(r.run(), 'incomplete')
        self.assertEqual(self.e.w.counts()['done'], 0)
        self.assertEqual(self.e.w.status()['i000'].failures, 1)      # not an outage: the item itself is at fault
        self.assertTrue(any('cannot be copied' in s for s in self.e.logs), self.e.logs)

    def test_a_lease_lost_while_the_output_is_copied_records_nothing(self):
        lease = self.lease()
        self.e.w.due = lambda lease: True
        self.e.w.renew = lambda lease: (setattr(lease, 'lost', True) or False)
        r = self.runner(OK, save=lambda path, name: False, pause=5.0, finish_retry_s=100.0)
        self.assertEqual(r._save_output(lease, 'i000', 1, '/x'), 'lost')
        # and a copy that works but ends after the lease was lost does not count either
        r = self.runner(OK, save=lambda path, name: True)
        self.assertEqual(r._save_output(lease, 'i000', 1, '/x'), 'lost')
        self.assertEqual(self.e.w.counts()['done'], 0)

    def test_the_lease_is_renewed_while_the_copy_is_tried_again(self):
        e = Env(1, lease_s=30)
        self.addCleanup(e.close)
        tries = []

        def save(path, name):
            tries.append(1)
            return len(tries) > 8                       # eight tries, 5 s apart: 40 s, longer than the lease
        r = self.runner(OK, e=e, save=save, pause=5.0, finish_retry_s=1000.0)
        self.assertEqual(r.run(), 'done')
        self.assertGreaterEqual(e.w.counters['renewals'], 1)
        self.assertEqual(len(e.children), 1)

    def test_a_good_copy_between_bad_ones_ends_the_count_of_three_in_a_row(self):
        e = Env(3)
        self.addCleanup(e.close)
        answers = iter([False, False, True, False, False, True, True])
        r = self.runner(OK, e=e, save=lambda path, name: next(answers), finish_retry_s=-1.0)
        self.assertEqual(r.run(), 'done')               # 4 bad copies, never 3 in a row
        self.assertEqual(e.w.counts()['done'], 3)

    def test_an_item_named_like_the_summary_file_is_refused(self):
        with self.assertRaises(R.Refused):
            R.parse_items(self._file_with('{"id": "work_list_summary.json"}\n'))

    def _file_with(self, text):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = os.path.join(d.name, 'items.jsonl')
        with open(p, 'w', encoding='utf-8') as f:
            f.write(text)
        return p

    def test_error_texts_carry_no_account_number_or_role(self):
        text = R.clean(RuntimeError(f'User: {ARN} for {ACCOUNT}'))
        self.assertNotIn(ACCOUNT, text)
        self.assertNotIn('assumed-role', text)


class Items(unittest.TestCase):
    def _file(self, text):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = os.path.join(d.name, 'items.jsonl')
        with open(p, 'w', encoding='utf-8') as f:
            f.write(text)
        return p

    def test_a_good_file(self):
        p = self._file('{"id": "a", "payload": {"k": 1}}\n\n{"id": "b"}\n')
        self.assertEqual(R.parse_items(p), {'a': {'k': 1}, 'b': {}})

    def test_a_line_separator_inside_a_text_does_not_split_the_line(self):
        p = self._file('{"id": "a", "payload": {"t": "x\u2028y"}}\n'.replace('\\u2028', '\u2028'))
        self.assertEqual(R.parse_items(p), {'a': {'t': 'x\u2028y'}})

    def test_bad_files_are_refused_with_the_line_number(self):
        for text, word in (('', 'no items'), ('not json\n', 'line 1'), ('{"id": "a b"}\n', 'line 1'),
                           ('{"id": "a"}\n{"id": "a"}\n', 'twice'), ('{"payload": 1}\n', 'line 1')):
            with self.assertRaises(R.Refused) as cm:
                R.parse_items(self._file(text))
            self.assertIn(word, str(cm.exception))
        with self.assertRaises(R.Refused):
            R.parse_items('/no/such/file')

    def test_ids_that_are_not_safe_folder_names_are_refused(self):
        for bad in ('..', '.', '.hidden', 'a\\n', 'a/b', '-x', '_x', ''):
            with self.subTest(bad), self.assertRaises(R.Refused):
                R.parse_items(self._file(json.dumps({'id': bad}) + '\n'))
        self.assertEqual(list(R.parse_items(self._file('{"id": "a-1.b_2"}\n'))), ['a-1.b_2'])

    def test_too_many_items_are_refused(self):
        text = ''.join(f'{{"id": "i{n}"}}\n' for n in range(R.MAX_ITEMS + 1))
        with self.assertRaises(R.Refused) as cm:
            R.parse_items(self._file(text))
        self.assertIn('at most', str(cm.exception))


@unittest.skipUnless(hasattr(os, 'killpg'), 'process groups: a node (Linux) only')
class RunList(unittest.TestCase):
    """Run.run_list of program_job.py: the list is written, items run, the exit status says how it ended."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.cwd = os.path.join(self.d, 'code', 'work')
        os.makedirs(self.cwd)
        with open(os.path.join(self.cwd, 'run_item.py'), 'w') as f:
            f.write(OK.replace('; ', '\n'))
        self.items = os.path.join(self.cwd, 'items.jsonl')
        self.write_items(3)
        self.w, self.f, self.clock = make(0)
        self.f.attach_clock(self.clock, 0.0)

    def write_items(self, n):
        with open(self.items, 'w') as f:
            for k in range(n):
                f.write(json.dumps({'id': f'i{k:03d}', 'payload': {'k': k}}) + '\n')

    def program(self, script):
        with open(os.path.join(self.cwd, 'run_item.py'), 'w') as f:
            f.write(script.replace('; ', '\n'))

    def run_it(self, items_rel='items.jsonl', stop=None, env=None):
        a = type('A', (), {'sync_sec': 1e9, 'tick': 0.05, 'workers': 1, 'aws': 'aws'})()
        run = PJ.Run(a, dict({'PISOT_JOB_ID': LIST, 'PISOT_NODE_NAME': 'n1'}, **(env or {})))
        run.stop = stop
        out = os.path.join(self.d, 'out')
        os.makedirs(out, exist_ok=True)
        up = PJ.Uploader('aws', out, '', os.path.join(self.d, 'err'))
        argv = [sys.executable, os.path.join(self.cwd, 'run_item.py'), '{item}', '{item_out}']
        info = {'program': ['run_item.py']}
        with mock.patch.object(R, 'make_list', return_value=self.w), \
                mock.patch.object(R.time, 'sleep', lambda s: setattr(self.clock, 't', self.clock.t + s)):
            rc = run.run_list(up, info, os.path.join(self.d, 'program.json'), os.path.join(self.d, 'program.log'),
                              self.d, out, self.cwd, os.path.join(self.d, 'code'), items_rel, 900, argv,
                              {'PISOT_OUT': out}, {'{out}': out}, 'a' * 40)
        return rc, out

    def test_every_item_runs_once_and_the_status_is_0(self):
        rc, out = self.run_it()
        self.assertEqual(rc, 0)
        self.assertEqual(self.w.counts()['done'], 3)
        with open(os.path.join(out, 'work_list_summary.json')) as f:
            s = json.load(f)
        self.assertEqual((s['status'], s['counts']['done'], len(s['done_here'])), ('done', 3, 3))
        self.assertEqual(self.w.read_result('i002')['result']['k'], 2)

    def test_a_missing_or_different_items_file_is_refused_with_status_2(self):
        self.assertEqual(self.run_it('nothere.jsonl')[0], 2)
        self.assertEqual(self.run_it('../../../etc/passwd')[0], 2)
        self.assertEqual(self.run_it()[0], 0)
        self.write_items(4)                                   # a different list under the same job id
        self.assertEqual(self.run_it()[0], 2)

    def test_a_stop_request_gives_status_75(self):
        rc, out = self.run_it(stop=signal_stop())
        self.assertEqual(rc, 75)

    def test_a_skewed_clock_gives_status_1(self):
        self.f.attach_clock(self.clock, 3600.0)
        self.assertEqual(self.run_it()[0], 1)

    def test_items_that_failed_three_times_give_status_78_and_the_summary_says_which(self):
        self.program(FAIL)
        rc, out = self.run_it()
        self.assertEqual(rc, PJ.EXIT_UNFINISHED)
        with open(os.path.join(out, 'work_list_summary.json')) as f:
            s = json.load(f)
        self.assertEqual((s['status'], s['skipped']), ('incomplete', ['i000', 'i001', 'i002']))

    GEN = ('import sys\n'
           'n = int(sys.argv[1])\n'
           'for k in range(n): print(\'{"id": "g%02d", "payload": {"k": %d}}\' % (k, k))\n')

    def generator(self, text=None):
        with open(os.path.join(self.cwd, 'make_items.py'), 'w') as f:
            f.write(text or self.GEN)

    def test_a_list_made_by_a_script_of_the_commit_is_run_like_a_list_from_a_file(self):
        self.generator()
        rc, out = self.run_it(items_rel=PJ.GENERATED, env={'PISOT_TEST_ITEMS_GEN': json.dumps(['make_items.py', '4'])})
        self.assertEqual(rc, 0)
        self.assertEqual(sorted(self.w.items()), ['g00', 'g01', 'g02', 'g03'])
        self.assertEqual(self.w.counts()['done'], 4)

    def test_every_node_gets_the_same_list_and_a_node_whose_script_gives_another_is_refused(self):
        self.generator()
        env = {'PISOT_TEST_ITEMS_GEN': json.dumps(['make_items.py', '3'])}
        self.assertEqual(self.run_it(items_rel=PJ.GENERATED, env=env)[0], 0)
        self.assertEqual(self.run_it(items_rel=PJ.GENERATED, env=env)[0], 0)       # a second node: the same list
        other = {'PISOT_TEST_ITEMS_GEN': json.dumps(['make_items.py', '5'])}
        self.assertEqual(self.run_it(items_rel=PJ.GENERATED, env=other)[0], 2)

    def test_a_script_that_fails_or_is_missing_or_is_not_a_script_refuses_the_job(self):
        self.generator('import sys; sys.exit(3)')
        self.assertEqual(self.run_it(items_rel=PJ.GENERATED, env={'PISOT_TEST_ITEMS_GEN': '["make_items.py"]'})[0], 2)
        self.assertEqual(self.run_it(items_rel=PJ.GENERATED, env={'PISOT_TEST_ITEMS_GEN': '["nope.py"]'})[0], 2)
        for bad in ('not json', '[]', '["run.sh"]', '[1]', '{"a": 1}'):
            with self.subTest(bad=bad):
                self.assertEqual(self.run_it(items_rel=PJ.GENERATED, env={'PISOT_TEST_ITEMS_GEN': bad})[0], 2)

    def test_a_script_outside_the_commit_is_refused(self):
        self.generator()
        with open(os.path.join(self.d, 'outside.py'), 'w') as f:        # a real file, outside the checked-out commit
            f.write(self.GEN)
        link = os.path.join(self.cwd, 'link.py')
        os.symlink(os.path.join(self.d, 'outside.py'), link)
        self.assertEqual(self.run_it(items_rel=PJ.GENERATED, env={'PISOT_TEST_ITEMS_GEN': '["link.py", "2"]'})[0], 2)

    def test_a_job_with_a_split_depth_splits_through_run_list_and_the_summary_and_the_export_count_the_children(self):
        self.w, self.f, self.clock = make(0, splits=1)
        self.f.attach_clock(self.clock, 0.0)
        self.program(
            'import json,os,sys; p=json.load(open(sys.argv[1])); res={"complete": True, "left": os.environ["PISOT_ITEM_SPLIT_LEFT"]}\n'
            'if p["k"] == 0 and os.environ["PISOT_ITEM_SPLIT_LEFT"] == "1": res["split"]=[{"id":"a","payload":{"k":7}},{"id":"b","payload":{"k":8}}]\n'
            'json.dump(res, open(sys.argv[2]+"/result.json","w"))')
        rc, out = self.run_it(env={'PISOT_TEST_ITEM_SPLIT_DEPTH': '1'})
        self.assertEqual(rc, 0)
        with open(os.path.join(out, 'work_list_summary.json')) as f:
            summ = json.load(f)
        self.assertEqual((summ['split_depth'], summ['split_here']), (1, {'i000': 2}))
        with open(os.path.join(out, 'winning_results.jsonl')) as f:
            rows = [json.loads(line) for line in f if line.strip()]
        self.assertEqual([r['id'] for r in rows], ['i000', 'i000.a', 'i000.b', 'i001', 'i002'])
        self.assertEqual(self.w.fetch_result('i000.a')['left'], '0')          # a child may not split again here

    def test_the_split_depth_and_the_results_folder_reach_the_list(self):
        seen = {}

        def fake_make(job_id, node, lease_s, env, **kw):
            seen.update(kw)
            return self.w
        a = type('A', (), {'sync_sec': 1e9, 'tick': 0.05, 'workers': 1, 'aws': 'aws'})()
        run = PJ.Run(a, {'PISOT_JOB_ID': LIST, 'PISOT_NODE_NAME': 'n1', 'PISOT_TEST_ITEM_SPLIT_DEPTH': '2',
                         'PISOT_TEST_LIST_RESULTS': 's3'})
        run.stop = 15                                       # a stop request: the list is built, nothing runs
        out = os.path.join(self.d, 'out')
        os.makedirs(out, exist_ok=True)
        up = PJ.Uploader('aws', out, 's3://bkt/q/test-runs/job-1/out', os.path.join(self.d, 'err'))
        argv = [sys.executable, os.path.join(self.cwd, 'run_item.py'), '{item}', '{item_out}']
        with mock.patch.object(R, 'make_list', fake_make), mock.patch.object(PJ.Uploader, 'finish', return_value=0):
            run.run_list(up, {'program': ['run_item.py']}, os.path.join(self.d, 'program.json'),
                         os.path.join(self.d, 'program.log'), self.d, out, self.cwd, os.path.join(self.d, 'code'),
                         'items.jsonl', 900, argv, {'PISOT_OUT': out}, {'{out}': out}, 'a' * 40)
        self.assertEqual(seen, {'splits': 2, 'results_uri': 's3://bkt/q/test-runs/job-1/list_results'})

    def test_big_results_with_nowhere_to_copy_the_output_are_refused(self):
        rc, out = self.run_it(env={'PISOT_TEST_LIST_RESULTS': 's3'})
        self.assertEqual(rc, 2)

    def test_a_bad_split_depth_or_results_setting_is_refused(self):
        self.assertEqual(self.run_it(env={'PISOT_TEST_ITEM_SPLIT_DEPTH': '9'})[0], 2)
        self.assertEqual(self.run_it(env={'PISOT_TEST_LIST_RESULTS': 'gcs'})[0], 2)

    def test_the_node_name_is_made_safe_for_an_s3_name_and_the_output_is_copied_while_the_job_runs(self):
        rc, seen, a = self.main_run(node='aws east/1', sync_sec=0.0)
        self.assertEqual(rc, 0)
        syncs = [c for c in seen if c[:2] == ['s3', 'sync']]
        self.assertGreaterEqual(len(syncs), 2)                               # during the job, and at the end
        base = 's3://bkt/test-runs/x/out/aws-east-1'                         # the node's folder, and an item's under it
        self.assertTrue(all(c[3] == base or c[3].startswith(base + '/') for c in syncs), syncs)
        self.assertTrue(any(c[3] == 's3://bkt/test-runs/x/aws-east-1.program.log' for c in seen), seen)

    def test_access_denied_while_the_list_is_written_gives_status_1_at_once_and_no_account_number_is_logged(self):
        calls = []

        def denied(items):
            calls.append(1)
            raise R.wl.DynamoPermanent(f'User: {ARN} is not authorized')
        self.w.add_items = denied
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = self.run_it()[0]
        self.assertEqual((rc, len(calls)), (1, 1))                           # not asked again
        self.assertNotIn(ACCOUNT, buf.getvalue())

    def test_a_stop_while_the_list_is_being_written_gives_status_75_not_1(self):
        def down(items):
            raise R.S3Transient('the table did not answer')
        self.w.add_items = down
        with mock.patch.object(PJ.time, 'sleep', lambda s: None):
            self.assertEqual(self.run_it(stop=signal_stop())[0], 75)

    def test_the_program_is_not_given_cloud_keys_or_notice_tokens(self):
        self.program('import json,os,sys; json.dump({"complete": True, "env": sorted(os.environ)}, '
                     'open(sys.argv[2]+"/result.json","w"))')
        rc, _ = self.run_it(env={'AWS_SECRET_ACCESS_KEY': 'x', 'GOOGLE_APPLICATION_CREDENTIALS': 'y',
                                 'PISOT_PULSE_TOKEN': 'z'})
        self.assertEqual(rc, 0)
        seen = self.w.read_result('i000')['result']['env']
        for secret in ('AWS_SECRET_ACCESS_KEY', 'GOOGLE_APPLICATION_CREDENTIALS', 'PISOT_PULSE_TOKEN'):
            self.assertNotIn(secret, seen)
        self.assertIn('PISOT_ITEM_ID', seen)

    def main_run(self, node='n1', sync_sec=1e9):
        """Run.main on a real commit (a git repository made here) and a fake aws that logs its arguments."""
        src = os.path.join(self.d, 'src')
        os.makedirs(os.path.join(src, 'work'))
        shutil.copy(os.path.join(self.cwd, 'run_item.py'), os.path.join(src, 'work', 'run_item.py'))
        shutil.copy(self.items, os.path.join(src, 'work', 'items.jsonl'))
        git = ['git', '-C', src, '-c', 'user.name=t', '-c', 'user.email=t@t']
        subprocess.run(['git', 'init', '-q', src], check=True)
        subprocess.run(git + ['add', '-A'], check=True)
        subprocess.run(git + ['commit', '-q', '-m', 'p'], check=True)
        sha = subprocess.run(['git', '-C', src, 'rev-parse', 'HEAD'], capture_output=True, text=True,
                             check=True).stdout.strip()
        calls = os.path.join(self.d, 'aws_calls')
        aws = os.path.join(self.d, 'aws')
        with open(aws, 'w') as f:
            f.write(f'#!{sys.executable}\nimport json, sys\n'
                    f'open({calls!r}, "a").write(json.dumps(sys.argv[1:]) + "\\n")\n')
        os.chmod(aws, 0o755)
        a = type('A', (), {'run_dir': os.path.join(self.d, 'run'), 'src': src, 'workers': 1, 'sync_sec': sync_sec,
                           'tick': 0.05, 'aws': aws})()
        env = {'PISOT_TEST_PROGRAM': json.dumps(['run_item.py', '{item}', '{item_out}']), 'PISOT_TEST_CODE': sha,
               'PISOT_TEST_WORKDIR': 'work', 'PISOT_TEST_ITEMS': 'items.jsonl', 'PISOT_TEST_LEASE_S': '600',
               'PISOT_TEST_UPLOAD': 's3://bkt/test-runs/x/out', 'PISOT_JOB_ID': LIST, 'PISOT_NODE_NAME': node,
               run_about.ENV: ABOUT}
        with mock.patch.object(R, 'make_list', return_value=self.w):
            rc = PJ.Run(a, env).main()
        with open(calls) as f:
            seen = [json.loads(line) for line in f]
        return rc, seen, a

    def test_a_work_list_job_started_by_main_copies_to_its_own_folder_and_fetches_nothing(self):
        rc, seen, a = self.main_run()
        self.assertEqual(rc, 0)
        self.assertEqual(self.w.counts()['done'], 3)
        out, top = os.path.join(a.run_dir, 'out'), 's3://bkt/test-runs/x'
        self.assertIn(['s3', 'sync', out, f'{top}/out/n1', '--only-show-errors', '--no-progress'], seen)
        for item in ('i000', 'i001', 'i002'):                       # each item's folder, before its result was recorded
            self.assertIn(['s3', 'cp', '--recursive', os.path.join(out, item, '1'), f'{top}/out/n1/{item}/1',
                           '--only-show-errors', '--no-progress'], seen)
        self.assertTrue(any(c[:3] == ['s3', 'cp', os.path.join(a.run_dir, 'program.log')]
                            and c[3] == f'{top}/n1.program.log' for c in seen), seen)
        self.assertTrue(any(c[:3] == ['s3', 'cp', os.path.join(a.run_dir, 'program.json')]
                            and c[3] == f'{top}/n1.program.json' for c in seen), seen)
        # nothing is read from S3: no other node's output, and no program.json to take the commit from
        self.assertEqual([c for c in seen if c[:2] in (['s3', 'sync'], ['s3', 'cp']) and c[2].startswith('s3://')], [])


@unittest.skipUnless(hasattr(os, 'killpg'), 'a fake aws script: a node (Linux) only')
class Copy(unittest.TestCase):
    """Uploader.put_dir against a fake aws that logs its arguments, exits as FAKE_RC says, and sleeps on `sync`."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.calls = os.path.join(self.d, 'calls')
        self.aws = os.path.join(self.d, 'aws')
        with open(self.aws, 'w') as f:
            f.write(f'#!{sys.executable}\nimport json, os, sys, time\n'
                    f'open({self.calls!r}, "a").write(json.dumps(sys.argv[1:]) + "\\n")\n'
                    'if sys.argv[2] == "sync":\n    time.sleep(30)\n'
                    'sys.exit(int(os.environ.get("FAKE_RC", "0")))\n')
        os.chmod(self.aws, 0o755)
        self.out = os.path.join(self.d, 'out')
        os.makedirs(self.out)
        self.up = PJ.Uploader(self.aws, self.out, 's3://bkt/x/out', os.path.join(self.d, 'err'), node='n1')
        self.addCleanup(self.up.stop_sync)

    def calls_seen(self):
        with open(self.calls) as f:
            return [json.loads(line) for line in f]

    def test_the_item_folder_is_copied_with_cp_to_the_nodes_folder(self):
        self.assertIs(self.up.put_dir(self.out, 'i000/1'), True)
        self.assertEqual(self.calls_seen(), [['s3', 'cp', '--recursive', self.out, 's3://bkt/x/out/n1/i000/1',
                                              '--only-show-errors', '--no-progress']])

    def test_the_background_copy_is_ended_before_the_folder_is_copied(self):
        self.up.kick()
        child = self.up.proc
        self.assertIsNotNone(child)
        time.sleep(0.3)
        self.assertIsNone(child.poll())                 # the old copy is still running
        self.assertIs(self.up.put_dir(self.out, 'i000/1'), True)
        self.assertIsNotNone(child.poll())              # and cannot land after the new one
        self.assertIsNone(self.up.proc)

    def test_the_exit_status_says_try_again_or_skipped(self):
        for rc, want in (('1', False), ('2', 'skipped'), ('0', True)):
            with mock.patch.dict(os.environ, {'FAKE_RC': rc}):
                self.assertEqual(self.up.put_dir(self.out, 'i000/1'), want, rc)

    def test_a_copy_that_takes_too_long_is_a_failed_copy(self):
        self.up.aws = os.path.join(self.d, 'slow')
        with open(self.up.aws, 'w') as f:
            f.write(f'#!{sys.executable}\nimport time\ntime.sleep(30)\n')
        os.chmod(self.up.aws, 0o755)
        self.assertIs(self.up.put_dir(self.out, 'i000/1', timeout=1), False)

    def test_no_upload_folder_means_nothing_to_copy(self):
        up = PJ.Uploader(self.aws, self.out, '', os.path.join(self.d, 'err'))
        self.assertIs(up.put_dir(self.out, 'i000/1'), True)
        self.assertFalse(os.path.exists(self.calls))


class Concurrency(unittest.TestCase):
    def test_four_slots_run_four_items_in_parallel_without_duplicate_claims(self):
        e = Env(n=4)
        self.addCleanup(e.close)
        started = []
        lock = threading.Lock()
        barrier = threading.Barrier(4, timeout=5.0)

        def spawn(item_file, item_out, item_id, attempt):
            with lock:
                started.append(item_id)
            barrier.wait()  # proves all 4 slots are running concurrently
            c = subprocess.Popen([sys.executable, '-c', OK, item_file, item_out], start_new_session=True)
            with lock:
                e.children.append(c)
            return c

        r = e.runner(OK, spawn=spawn, concurrency=4, tick=0.05)
        self.assertEqual(r.run(), 'done')
        self.assertEqual(sorted(started), ['i000', 'i001', 'i002', 'i003'])
        self.assertEqual(sorted(r.done_here), ['i000', 'i001', 'i002', 'i003'])
        self.assertEqual(e.w.counts()['done'], 4)

    def test_stop_releases_all_concurrent_leases(self):
        e = Env(n=3)
        self.addCleanup(e.close)
        barrier = threading.Barrier(3, timeout=5.0)

        def spawn(item_file, item_out, item_id, attempt):
            c = subprocess.Popen([sys.executable, '-c', HANG, item_file, item_out], start_new_session=True)
            e.children.append(c)
            barrier.wait()
            e.stopped = True
            return c

        r = e.runner(HANG, spawn=spawn, concurrency=3, tick=0.05)
        self.assertEqual(r.run(), 'stopped')
        self.assertEqual(e.w.counts()['done'], 0)
        # All 3 leases were released cleanly so another node can claim them at once.
        self.assertEqual(len(e.w.list_open()), 3)

    def test_run_list_divides_workers_per_concurrent_slot(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = os.path.join(tmp.name, 'repo')
        subprocess.run(['git', 'init', '-q', repo], check=True)
        subprocess.run(['git', '-C', repo, 'config', 'user.email', 't@example.com'], check=True)
        subprocess.run(['git', '-C', repo, 'config', 'user.name', 'Test'], check=True)
        with open(os.path.join(repo, 'prog.py'), 'w', encoding='utf-8') as f:
            f.write('import json, os, sys\n'
                    'json.dump({"complete": True, "w_arg": int(sys.argv[3]), '
                    '"w_env": int(os.environ["PISOT_WORKERS"])}, '
                    'open(os.path.join(sys.argv[2], "result.json"), "w"))\n')
        with open(os.path.join(repo, 'items.jsonl'), 'w', encoding='utf-8') as f:
            for i in range(4):
                f.write(json.dumps({'id': f'i{i}', 'payload': {'k': i}}) + '\n')
        subprocess.run(['git', '-C', repo, 'add', '.'], check=True)
        subprocess.run(['git', '-C', repo, 'commit', '-q', '-m', 'init'], check=True)
        sha = subprocess.run(['git', '-C', repo, 'rev-parse', 'HEAD'],
                             capture_output=True, text=True, check=True).stdout.strip()
        w, f_store, clock = make(0)
        f_store.attach_clock(clock, 0.0)
        run_dir = os.path.join(tmp.name, 'run')
        env = {
            'PISOT_JOB_ID': 'wl-conc-1', 'PISOT_NODE_NAME': 'n1',
            'PISOT_TEST_PROGRAM': json.dumps(['prog.py', '{item}', '{item_out}', '{workers}']),
            'PISOT_TEST_CODE': sha, 'PISOT_TEST_WORKDIR': '',
            'PISOT_TEST_ITEMS': 'items.jsonl', 'PISOT_TEST_LEASE_S': '600',
            'PISOT_TEST_ITEM_CONCURRENCY': '4', run_about.ENV: ABOUT,
        }
        with mock.patch.object(R, 'make_list', return_value=w):
            rc = PJ.Run(PJ.argparse.Namespace(run_dir=run_dir, src=repo, workers=16, sync_sec=300,
                                              tick=0.05, aws='aws'), env).main()
        self.assertEqual(rc, 0)
        for i in range(4):
            rec = w.read_result(f'i{i}')
            self.assertEqual((rec['result']['w_arg'], rec['result']['w_env']), (4, 4))

    def test_the_progress_feed_stays_whole_and_counts_every_item_with_several_slots(self):
        e = Env(n=6)
        self.addCleanup(e.close)
        r = e.runner(OK, concurrency=3, tick=0.05)
        self.assertEqual(r.run(), 'done')
        with open(os.path.join(r.run_dir, 'stages.json'), encoding='utf-8') as f:
            st = json.load(f)
        self.assertEqual((st['done'], st['total'], st['failed']), (6, 6, 0))
        self.assertEqual(st['result'], 'passed')
        self.assertFalse(os.path.exists(os.path.join(r.run_dir, 'stages.json.tmp')))

    def test_the_eta_counts_the_slots_that_run_at_once(self):
        e = Env(n=1)
        self.addCleanup(e.close)
        one = e.runner(OK)
        four = e.runner(OK, concurrency=4)
        for r in (one, four):
            r._item_times = [40.0]
        self.assertEqual(one._eta_sec(8, 0.0), 320.0)
        self.assertEqual(four._eta_sec(8, 0.0), 80.0)


# k == 0 splits in two; k == 100 (a child) splits again; the rest finish whole.
SPLITTER = (
    'import json,sys; p=json.load(open(sys.argv[1])); k=p["k"]\n'
    'res={"complete": True, "k": k}\n'
    'if k == 0: res["split"]=[{"id":"a","payload":{"k":100}},{"id":"b","payload":{"k":101}}]\n'
    'if k == 100 and __import__("os").environ.get("AGAIN"): res["split"]=[{"id":"x","payload":{"k":200}}]\n'
    'json.dump(res, open(sys.argv[2]+"/result.json","w"))')
BIG = ('import json,sys; json.dump({"complete": True, "blob": "x" * 60000}, open(sys.argv[2]+"/result.json","w"))')
HUGE = ('import json,sys; json.dump({"complete": True, "blob": "x" * 450000}, open(sys.argv[2]+"/result.json","w"))')


class Splits(unittest.TestCase):
    """A program that splits its item: the children are run by whoever is free."""

    def test_the_children_of_a_split_are_run_and_the_list_settles_when_they_are_done(self):
        e = Env(2, splits=1)
        self.addCleanup(e.close)
        r = e.runner(SPLITTER)
        self.assertEqual(r.run(), 'done')
        self.assertEqual(sorted(r.done_here), ['i000', 'i000.a', 'i000.b', 'i001'])
        self.assertEqual(r.split_here, {'i000': 2})
        self.assertEqual(e.w.counts()['done'], 4)
        self.assertEqual(e.w.fetch_result('i000.b')['k'], 101)
        self.assertNotIn('split', e.w.read_result('i000')['result'])         # the key is the record's, not the result's
        self.assertEqual([x['id'] for x in e.w.read_result('i000')['split']], ['i000.a', 'i000.b'])
        self.assertEqual(e.w.audit(verify_pointers=False)['gaps'], [])
        self.assertTrue(any('split into 2' in m for m in e.logs))

    def test_another_node_runs_the_children_the_first_node_made(self):
        e = Env(1, splits=1)
        self.addCleanup(e.close)
        w2 = other(e.w, 'n2/1')
        w2.splits = 1
        a = e.runner(SPLITTER)
        a.stop = lambda: bool(a.done_here)                   # node 1 ends after the split, before any child
        self.assertEqual(a.run(), 'stopped')
        self.assertEqual(a.done_here, ['i000'])
        b = e.runner(SPLITTER, w=w2)
        self.assertEqual(b.run(), 'done')
        self.assertEqual(sorted(b.done_here), ['i000.a', 'i000.b'])
        self.assertEqual(e.w.counts()['done'], 3)

    def test_a_split_is_a_failure_when_the_job_does_not_allow_splits(self):
        e = Env(1)
        self.addCleanup(e.close)
        r = e.runner(SPLITTER, fail_cap=1)
        self.assertEqual(r.run(), 'incomplete')
        self.assertEqual(e.w.counts()['done'], 0)
        self.assertTrue(any('--split-depth' in m for m in e.logs))

    def test_a_child_that_splits_past_the_depth_fails_and_the_rest_still_finishes(self):
        e = Env(1, splits=1)
        self.addCleanup(e.close)
        with mock.patch.dict(os.environ, {'AGAIN': '1'}):
            r = e.runner(SPLITTER, fail_cap=1)
            self.assertEqual(r.run(), 'incomplete')
        self.assertEqual(r.skipped, ['i000.a'])
        self.assertEqual(sorted(r.done_here), ['i000', 'i000.b'])
        self.assertTrue(any('splits deep' in m for m in e.logs))

    def test_the_program_may_split_only_as_often_as_the_list_allows_and_is_told_how_often(self):
        e = Env(1, splits=2)
        self.addCleanup(e.close)
        r = e.runner(SPLITTER)
        self.assertEqual(r.split_left('i000'), 2)
        r.run()
        self.assertEqual(r.split_left('i000.a'), 1)
        self.assertEqual(R.ListRunner.split_left(type('N', (), {'wl': object()})(), 'x'), 0)   # a list without splits

    def test_a_result_store_that_refuses_the_node_ends_it_as_failed_and_gives_the_lease_back(self):
        e = Env(1)
        self.addCleanup(e.close)
        r = e.runner(OK)
        with mock.patch.object(e.w, 'finish', side_effect=WS3.ResultStoreError('denied')):
            self.assertEqual(r.run(), 'failed')
        self.assertIn('result store', r.fatal)
        self.assertEqual(e.w.status()['i000'].state, 'expired')           # the lease was given back at once
        self.assertEqual(e.w.counts()['done'], 0)


class SplitsReview(unittest.TestCase):
    """What the independent review of the first version found."""

    def test_a_child_whose_id_could_not_be_run_is_refused_before_anything_is_recorded(self):
        e = Env(0, splits=1)
        self.addCleanup(e.close)
        e.w.add_items({'winning_results': {'k': 0}})                       # the child would be winning_results.jsonl
        script = ('import json,sys; json.dump({"complete": True, "split": [{"id": "jsonl", "payload": {}}]}, '
                  'open(sys.argv[2]+"/result.json","w"))')
        polls = iter(range(10 ** 6))
        r = e.runner(script, fail_cap=1, stop=lambda: next(polls) > 400)      # a node that waits for ever is stopped
        self.assertEqual(r.run(), 'incomplete')
        self.assertEqual(sorted(e.w.status()), ['winning_results'])          # no child, no half split
        self.assertTrue(any('not a safe folder name' in m for m in e.logs))

    def test_a_split_of_null_is_no_split_whether_splitting_is_on_or_off(self):
        script = ('import json,sys; json.dump({"complete": True, "split": None}, open(sys.argv[2]+"/result.json","w"))')
        for splits in (0, 1):
            with self.subTest(splits=splits):
                e = Env(1, splits=splits)
                self.addCleanup(e.close)
                r = e.runner(script)
                self.assertEqual(r.run(), 'done')
                self.assertEqual(r.split_here, {})
                self.assertIsNone(e.w.read_result('i000')['result']['split'])

    def test_a_split_that_lost_to_an_earlier_result_is_not_reported_as_made(self):
        e = Env(1, splits=1)
        self.addCleanup(e.close)
        r = e.runner(SPLITTER)
        real = e.w.finish                                                  # a program splits; another result stood first

        def late(lease, result, program, **kw):
            real(lease, {'whole': True}, program, complete=True)          # another node's result is there first
            return real(lease, result, program, **kw)
        with mock.patch.object(e.w, 'finish', side_effect=late):
            self.assertEqual(r.run(), 'done')
        self.assertEqual(r.split_here, {})
        self.assertTrue(any('this split was dropped' in m for m in e.logs))
        self.assertEqual(sorted(e.w.status()), ['i000'])


class MakeList(unittest.TestCase):
    """make_list passes the split depth, the item limit and the results store on to the WorkList."""

    def make(self, **kw):
        store = DynamoPieceStore(client=FakeTable(), host='h', backoff=0, retries=3, namespace='')
        with mock.patch('piece_store_dynamo.DynamoPieceStore', return_value=store):
            return R.make_list('job-1', 'n1', 900, {}, **kw)

    def test_by_default_there_are_no_splits_no_limit_and_no_results_store(self):
        w = self.make()
        self.assertEqual((w.splits, w.max_items, w.results), (0, None, None))

    def test_a_split_depth_sets_the_depth_and_the_item_limit(self):
        w = self.make(splits=3)
        self.assertEqual((w.splits, w.max_items), (3, R.MAX_ITEMS))

    def test_a_results_location_builds_the_s3_store(self):
        with mock.patch.object(WS3, 'make_client', return_value=FakeS3()):
            w = self.make(results_uri='s3://bkt/q/job/list_results')
        self.assertIsInstance(w.results, WS3.S3Results)
        self.assertEqual((w.results.bucket, w.results.prefix), ('bkt', 'q/job/list_results'))

    def test_a_bad_location_is_refused_and_a_missing_library_is_a_failed_start_not_a_refusal(self):
        with self.assertRaises(R.Refused):
            self.make(results_uri='not-a-uri')
        with mock.patch.object(WS3, 'make_client', side_effect=WS3.ResultStoreError('old botocore')):
            with self.assertRaises(R.Failed):
                self.make(results_uri='s3://bkt/p')


class BigResults(unittest.TestCase):
    def test_a_result_over_50_kb_goes_to_s3_and_the_table_keeps_a_pointer(self):
        s3 = FakeS3()
        res = WS3.S3Results('s3://b/p', client=s3, sleep=lambda s: None, backoff=0)
        e = Env(1, results=res)
        self.addCleanup(e.close)
        r = e.runner(BIG)
        self.assertEqual(r.run(), 'done')
        rec = e.w.read_result('i000')
        self.assertIsNone(rec['result'])
        self.assertEqual(rec['pointer']['size'] > 60000, True)
        self.assertEqual(len(e.w.fetch_result('i000')['blob']), 60000)
        self.assertEqual(len(s3.objects), 1)

    def test_without_the_store_a_result_too_big_for_a_record_is_a_failure_of_the_item(self):
        e = Env(1)
        self.addCleanup(e.close)
        r = e.runner(HUGE, fail_cap=1)
        self.assertEqual(r.run(), 'incomplete')
        self.assertEqual(e.w.counts()['done'], 0)

    def test_without_the_store_a_result_of_60_kb_still_fits_a_record(self):
        e = Env(1)
        self.addCleanup(e.close)
        self.assertEqual(e.runner(BIG).run(), 'done')
        self.assertIsNone(e.w.read_result('i000').get('pointer'))


class ProgressAndExport(unittest.TestCase):
    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.close)

    def test_runner_writes_stages_json_for_dashboard_and_wait(self):
        r = self.e.runner(OK)
        self.assertEqual(r.run(), 'done')
        with open(os.path.join(r.run_dir, 'stages.json'), encoding='utf-8') as f:
            st = json.load(f)
        self.assertEqual(st['work'], 'program')
        self.assertEqual((st['done'], st['total'], st['failed']), (3, 3, 0))
        self.assertEqual(st['result'], 'passed')

    def test_incomplete_runner_marks_stages_incomplete_with_failed_count(self):
        def spawn(item_file, item_out, item_id, attempt):
            script = FAIL if item_id == 'i000' else OK
            c = subprocess.Popen([sys.executable, '-c', script, item_file, item_out], start_new_session=True)
            self.e.children.append(c)
            return c
        r = self.e.runner(OK, spawn=spawn, fail_cap=1)
        self.assertEqual(r.run(), 'incomplete')
        with open(os.path.join(r.run_dir, 'stages.json'), encoding='utf-8') as f:
            st = json.load(f)
        self.assertEqual((st['done'], st['total'], st['failed']), (2, 3, 1))
        self.assertEqual(st['result'], 'INCOMPLETE')

    def test_write_winning_results_exports_canonical_jsonl(self):
        r = self.e.runner(OK)
        self.assertEqual(r.run(), 'done')
        run_obj = PJ.Run(argparse.Namespace(run_dir=r.run_dir, src='.', workers=1, sync_sec=300, tick=1.0, aws='aws'), {})
        out_path = os.path.join(r.out, 'winning_results.jsonl')
        run_obj.write_winning_results(self.e.w, ['i000', 'i001', 'i002'], out_path)
        with open(out_path, encoding='utf-8') as f:
            rows = [json.loads(line) for line in f if line.strip()]
        self.assertEqual([row['id'] for row in rows], ['i000', 'i001', 'i002'])
        self.assertEqual([row['result']['k'] for row in rows], [0, 1, 2])
        self.assertTrue(all(row['complete'] is True for row in rows))

    def test_write_run_file_records_shared_flag(self):
        run_obj = PJ.Run(argparse.Namespace(run_dir=self.e.tmp.name, src='.', workers=1, sync_sec=300, tick=1.0, aws='aws'),
                         {'PISOT_TEST_RUN_ID': 'wl-1'})
        run_obj.write_run_file(self.e.tmp.name, 'a' * 40, ['run.py'], shared=True)
        with open(os.path.join(self.e.tmp.name, 'run.json'), encoding='utf-8') as f:
            info = json.load(f)
        self.assertIs(info['shared'], True)
        self.assertEqual(info['work'], 'program')


def signal_stop():
    import signal
    return signal.SIGTERM


class StateMachineRegressions(unittest.TestCase):
    """Regressions for SM-BUG-04, SM-BUG-06, and SM-BUG-07 in work_list_runner.py."""

    def test_multi_slot_uncaught_exception_returns_failed_not_done(self):
        e = Env(2)
        self.addCleanup(e.close)
        r = e.runner(OK, concurrency=2)
        with mock.patch.object(r, '_run_slot', side_effect=RuntimeError('boom')):
            self.assertEqual(r.run(), 'failed')
        self.assertIn('RuntimeError', r.fatal or '')

    def test_capped_item_with_unsealed_done_heals_instead_of_incomplete(self):
        e = Env(1)
        self.addCleanup(e.close)
        # Fail twice (fail_cap=2), then write done/i000 without sealing lease/i000.
        for _ in range(2):
            l = e.w.claim('i000')
            e.w.finish(l, {}, complete=False)
        l3 = e.w.claim('i000')
        with mock.patch.object(e.w, '_seal', lambda *a, **k: None):
            e.w.finish(l3, {'ok': True}, complete=True)
        e.clock.t += 2000  # expire unsealed lease
        r = e.runner(OK, fail_cap=2)
        self.assertEqual(r.run(), 'done')
        self.assertEqual(r.skipped, [])

    def test_failed_finish_losing_trust_still_counts_failure(self):
        e = Env(1)
        self.addCleanup(e.close)
        r = e.runner(OK, fail_cap=2)
        lease = e.w.claim('i000')
        with mock.patch.object(e.w, 'finish', side_effect=R.S3Transient('busy')), \
                mock.patch.object(r, '_confirm', return_value='untrusted'):
            r._finish(lease, {}, False, 'rc 1')
        st = e.w.status()['i000']
        self.assertEqual(st.failures, 1)


class ProgramEnv(unittest.TestCase):
    """Which of the node's settings a program may see (program_job.program_env)."""
    NODE = {'PATH': '/bin', 'PISOT_NODE_NAME': 'n1', 'AWS_ACCESS_KEY_ID': 'AK', 'AWS_SECRET_ACCESS_KEY': 'SK',
            'AWS_DEFAULT_REGION': 'us-east-2', 'AWS_SESSION_TOKEN': 'TOK', 'AWS_PROFILE': 'p',
            'OCI_SSH_KEY': 'o', 'GOOGLE_APPLICATION_CREDENTIALS': 'g', 'CLOUDSDK_CORE_PROJECT': 'c',
            'PISOT_PULSE_TOKEN': 'pt', 'PISOT_NTFY_TOPIC': 'nt', 'PISOT_BARK_KEY': 'bk', 'PISOT_RELAY_TOKEN': 'rt'}

    def test_no_cloud_key_reaches_a_program_by_default(self):
        out = PJ.program_env(self.NODE, {'PISOT_OUT': '/o'})
        self.assertEqual(out, {'PATH': '/bin', 'PISOT_NODE_NAME': 'n1', 'PISOT_OUT': '/o'})

    def test_a_job_can_ask_for_the_nodes_s3_key_and_nothing_else(self):
        for v in ('0', '', 'true', '2'):
            with self.subTest(v=v):
                out = PJ.program_env(dict(self.NODE, PISOT_TEST_PROGRAM_AWS_KEY=v), {})
                self.assertFalse([k for k in out if k.startswith('AWS_')])
        out = PJ.program_env(dict(self.NODE, PISOT_TEST_PROGRAM_AWS_KEY='1'), {})
        self.assertEqual({k: v for k, v in out.items() if k.startswith('AWS_')},
                         {'AWS_ACCESS_KEY_ID': 'AK', 'AWS_SECRET_ACCESS_KEY': 'SK', 'AWS_DEFAULT_REGION': 'us-east-2'})
        for secret in ('OCI_SSH_KEY', 'GOOGLE_APPLICATION_CREDENTIALS', 'CLOUDSDK_CORE_PROJECT', 'AWS_SESSION_TOKEN',
                       'AWS_PROFILE', 'PISOT_PULSE_TOKEN', 'PISOT_NTFY_TOPIC', 'PISOT_BARK_KEY', 'PISOT_RELAY_TOKEN'):
            self.assertNotIn(secret, out)


if __name__ == '__main__':
    unittest.main()
