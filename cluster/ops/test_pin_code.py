"""Tests for `job.py start --pin` (cluster/ops/pin_code.py): the commit is stored as a full id, and one no node could
fetch is refused. Real git in throw-away repositories; no network, no cloud, no S3: the job list is a stand-in.

Run:  python3 -m unittest cluster.ops.test_pin_code -v
"""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
os.environ['PISOT_NO_BEHIND_CHECK'] = '1'      # job.main() must not fetch in these tests
os.environ['OPS_NOTIFY'] = '0'                 # and must not send a phone notice
import job as cli  # noqa: E402
import jobs as J  # noqa: E402
import pin_code  # noqa: E402

ABOUT = ['--what', 'A short search of one line is queued to see which code a pinned job runs on.',
         '--learn', 'Whether the job stores the full commit id that it was pinned to when it was made.',
         '--series', 'This test stands alone, as part of the unit tests.']


def git(repo, *args):
    p = subprocess.run(['git', '-C', repo, '-c', 'user.name=t', '-c', 'user.email=t@t', *args],
                       capture_output=True, text=True, check=True)
    return p.stdout.strip()


class Store:
    uri = 's3://b/queue/jobs'

    def __init__(self, *jobs):
        self.specs = {j['id']: J.check(j) for j in jobs}

    def get(self, jid):
        return self.specs.get(jid)

    def jobs(self):
        return dict(self.specs), {}

    def add(self, j):
        self.specs[j['id']] = J.check(j)
        return True

    def change(self, jid, edit):
        self.specs[jid] = J.check(edit(self.specs[jid]) or self.specs[jid])
        return self.specs[jid]

    def nodes(self):
        return {}

    def owner(self, jid):
        return None


class Pin(unittest.TestCase):
    """origin has old -> mid -> tip on main, and `side` branched off old. The clone also has an unpushed commit."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        origin, cls.repo = os.path.join(cls.tmp, 'origin'), os.path.join(cls.tmp, 'clone')
        subprocess.run(['git', 'init', '-q', '-b', 'main', origin], check=True)

        def commit(note, floor=True):
            with open(os.path.join(origin, 'f.txt'), 'w', newline='\n') as f:
                f.write(note + '\n')
            marker = os.path.join(origin, *pin_code.FLOOR.split('/'))
            if floor:                       # code that has this file knows test jobs
                os.makedirs(os.path.dirname(marker), exist_ok=True)
                with open(marker, 'w', newline='\n') as f:
                    f.write('#!/bin/bash\n')
            elif os.path.exists(marker):
                os.remove(marker)
            git(origin, 'add', '-A')
            git(origin, 'commit', '-q', '-m', note)
            return git(origin, 'rev-parse', 'HEAD')
        cls.ancient = commit('ancient', floor=False)
        cls.old, cls.mid, cls.tip = commit('old'), commit('mid'), commit('tip')
        git(origin, 'checkout', '-q', '-b', 'side', cls.old)
        cls.side = commit('side')
        git(origin, 'checkout', '-q', 'main')
        subprocess.run(['git', 'clone', '-q', origin, cls.repo], check=True, capture_output=True)
        git(cls.repo, 'checkout', '-q', '-b', 'mine')
        git(cls.repo, 'commit', '-q', '--allow-empty', '-m', 'never pushed')
        cls.local = git(cls.repo, 'rev-parse', 'HEAD')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        p = mock.patch.object(cli, 'REPO_ROOT', self.repo)
        p.start()
        self.addCleanup(p.stop)

    def start(self, *args, store=None, jid='x-1'):
        """(the job as stored or None, what was printed, the error or None)"""
        store, out, err = store or Store(), io.StringIO(), None
        # The fake list has no nodes, so every job here waits for one: --queue-only says so (docs/JOBS.md,
        # "A job no node can take"); these tests are about pins, not placement.
        a = cli.parser().parse_args(['start', jid, *args, '--queue-only'])
        with contextlib.redirect_stdout(out):
            try:
                cli.start(store, a, int(time.time()))
            except (J.BadJob, SystemExit) as e:
                err = str(e)
        return store.specs.get(jid), out.getvalue(), err

    def new(self, *args, **kw):
        return self.start('--t', '9', *ABOUT, *args, **kw)

    # ---- what is stored ----
    def test_a_short_id_is_stored_in_full_and_said(self):
        job, out, err = self.new('--pin', self.mid[:8])
        self.assertIsNone(err)
        self.assertEqual(job['pin'], self.mid)
        self.assertIn(f'resolved --pin {self.mid[:8]} -> {self.mid}', out)
        self.assertIn(f'x-1: added as a test job, pinned to code {self.mid[:12]}', out)

    def test_a_full_id_is_kept_without_a_resolved_line(self):
        job, out, err = self.new('--pin', self.mid)
        self.assertEqual((job['pin'], err), (self.mid, None))
        self.assertNotIn('resolved', out)

    def test_a_branch_means_origins_copy_not_a_local_branch_of_the_same_name(self):
        self.assertEqual(self.new('--pin', 'side')[0]['pin'], self.side)
        git(self.repo, 'branch', '-f', 'main', self.old)            # a local main that fell behind
        self.addCleanup(git, self.repo, 'branch', '-f', 'main', self.tip)
        self.assertEqual(self.new('--pin', 'main')[0]['pin'], self.tip)

    def test_without_a_pin_a_new_test_job_is_pinned_to_origins_main(self):
        git(self.repo, 'branch', '-f', 'main', self.old)            # a local main that fell behind does not count
        self.addCleanup(git, self.repo, 'branch', '-f', 'main', self.tip)
        job, out, err = self.new()
        self.assertEqual((job['pin'], err), (self.tip, None))
        self.assertIn(f'pinned by default to origin/main {self.tip[:12]}', out)
        self.assertIn(f'x-1: added as a test job, pinned to code {self.tip[:12]}', out)

    def test_with_pin_none_the_job_runs_on_the_nodes_own_code_as_before(self):
        job, out, err = self.new('--pin', 'none')
        self.assertEqual((job['pin'], err), ('', None))
        self.assertNotIn('pin', J.stored(job))                      # nodes on older code still read it
        self.assertNotIn('pinned', out)

    def test_without_origins_main_a_new_test_job_is_refused_not_left_unpinned(self):
        store = Store()
        with mock.patch.object(pin_code, 'DEFAULT', 'no-such-branch'):
            job, out, err = self.new(store=store)
        self.assertIsNone(job)
        self.assertIn('git fetch origin', err)
        self.assertIn('--pin', err)
        self.assertEqual(store.specs, {})

    def test_a_proof_job_is_pinned_to_origins_main(self):
        for args, jid in (((), 'p-1'), (('--pin', 'main'), 'p-2'), (('--pin', self.tip[:8]), 'p-3')):
            job, out, err = self.start('--proof', '--t', '9', '--queue', 's3://b/queue/proof', *args, jid=jid)
            self.assertIsNone(err, args)
            self.assertEqual(job['pin'], self.tip)
            self.assertTrue(job['proof'])

    def test_starting_an_existing_job_again_does_not_add_a_pin(self):
        store = Store()
        self.new('--pin', 'none', store=store)
        store.specs['x-1'] = J.check(dict(store.specs['x-1'], state='stopped'))
        _, out, err = self.start(store=store)
        self.assertIsNone(err)
        self.assertEqual(store.specs['x-1']['pin'], '')
        self.assertNotIn('pinned by default', out)

    def test_a_dry_run_says_what_it_would_pin_and_writes_nothing(self):
        store = Store()
        job, out, err = self.new('--pin', self.mid[:8], '--dry-run', store=store)
        self.assertIsNone(err)
        self.assertIsNone(job)
        self.assertIn(f'dry run, nothing written; it would be added as a test job, pinned to code {self.mid[:12]}', out)

    # ---- what is refused ----
    def test_an_unknown_commit_is_refused(self):
        for ref in ('deadbeef', 'f' * 40, 'no-such-branch'):
            job, _, err = self.new('--pin', ref)
            self.assertIsNone(job)
            self.assertIn(f'--pin {ref}: this clone has no such commit or branch', err)

    def test_a_commit_that_was_never_pushed_is_refused(self):
        for ref in (self.local, self.local[:8], 'mine'):
            job, _, err = self.new('--pin', ref)
            self.assertIsNone(job)
            self.assertIn('no origin branch known here contains this commit', err)

    def test_code_from_before_test_jobs_cannot_be_pinned_because_it_would_run_the_job_as_proof_work(self):
        for ref in (self.ancient, self.ancient[:8]):
            job, _, err = self.new('--pin', ref)
            self.assertIsNone(job)
            self.assertIn('older than the first code a job can be pinned to', err)
        self.assertEqual(self.new('--pin', self.old)[0]['pin'], self.old)         # the next commit has the marker

    def test_head_is_refused_because_it_would_mean_origins_default_branch(self):
        for ref in ('HEAD', 'origin/HEAD'):
            job, _, err = self.new('--pin', ref)
            self.assertIsNone(job)
            self.assertIn('name a commit or a branch', err)

    def test_none_cannot_take_the_pin_off_a_pinned_job(self):
        store = Store()
        self.new('--pin', self.mid, store=store)
        _, _, err = self.start('--pin', 'none', store=store)
        self.assertIn('exists with other settings (pin)', err)
        self.assertEqual(store.specs['x-1']['pin'], self.mid)

    def test_with_a_pin_the_searcher_and_verifier_are_by_full_id_too_because_a_branch_moves(self):
        job, out, err = self.new('--pin', self.mid, '--searcher', 'side', '--verifier', self.old[:8])
        self.assertIsNone(err)
        self.assertEqual((job['searcher'], job['verifier']), (self.side, self.old))
        self.assertIn(f'resolved --searcher side -> {self.side}', out)
        _, _, err = self.new('--pin', self.mid, '--searcher', 'mine', jid='x-2')    # never pushed: a node could not get it
        self.assertIn('--searcher', err)
        self.assertIn('no origin branch known here contains this commit', err)
        job, _, _ = self.new('--pin', 'none', '--searcher', 'side', jid='x-3')     # no pin: left as it always was
        self.assertEqual(job['searcher'], 'side')
        job, _, _ = self.new('--searcher', 'side', jid='x-4')                       # the default pin resolves it too
        self.assertEqual((job['pin'], job['searcher']), (self.tip, self.side))

    def test_a_proof_job_on_other_code_or_on_the_nodes_own_code_is_refused(self):
        store = Store()
        for pin, why in ((self.mid, 'runs only on origin/main'), ('side', 'runs only on origin/main'),
                         ('none', 'a proof job must be pinned')):
            job, _, err = self.start('--proof', '--t', '9', '--queue', 's3://b/queue/proof', '--pin', pin, store=store)
            self.assertIsNone(job, pin)
            self.assertIn(why, err)
            self.assertIn('Nothing was added', err)
        self.assertEqual(store.specs, {})

    def test_a_watch_is_refused(self):
        job, _, err = self.start('--watch-unit', 'x@*.service', '--node', 'n1', *ABOUT, '--pin', self.mid)
        self.assertIsNone(job)
        self.assertIn('removed (#818)', err)
        self.assertIn('--program', err)

    # ---- a job that exists ----
    def test_a_job_started_again_keeps_its_pin_and_a_different_one_is_refused(self):
        store = Store()
        self.assertEqual(self.new('--pin', self.mid, store=store)[0]['pin'], self.mid)
        store.specs['x-1'] = J.check(dict(store.specs['x-1'], state='stopped'))
        job, _, err = self.start('--pin', self.mid[:8], store=store)            # the same commit, spelled short
        self.assertIsNone(err)
        self.assertEqual((job['state'], job['pin']), ('on', self.mid))
        job, _, err = self.start('--pin', self.tip, store=store)
        self.assertIn('exists with other settings (pin)', err)
        job, _, err = self.start(store=store)                                   # leaving it out changes nothing
        self.assertEqual(store.specs['x-1']['pin'], self.mid)

    def test_a_job_made_without_a_pin_cannot_gain_one_by_starting_it_again(self):
        store = Store()
        self.new('--pin', 'none', store=store)
        store.specs['x-1'] = J.check(dict(store.specs['x-1'], state='stopped'))
        _, _, err = self.start('--pin', self.mid, store=store)
        self.assertIn('exists with other settings (pin)', err)
        self.assertEqual(store.specs['x-1']['pin'], '')


class Helpers(unittest.TestCase):
    def test_a_name_that_is_not_a_commit_name_is_not_looked_up(self):
        for bad in ('', None, '--output=x', 'a b', '../x', 'x' * 200):
            self.assertIsNone(pin_code.full_commit(bad, os.getcwd()), bad)


if __name__ == '__main__':
    unittest.main()
