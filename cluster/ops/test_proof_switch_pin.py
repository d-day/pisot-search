"""`job.py start` refuses a proof job from t = 14 on code that cannot write every search switch
(muse-resume/pipeline/switch_guard.py, #942).  Real git in throw-away repositories; no network, no cloud, no S3:
the job list is a stand-in, and every start is --queue-only.

Two clones:  `fresh` has origin/main with all four switches (enum_env included);  `stale` has an origin/main from before
enum_env, while its own checkout (the code the certifier will run from) already has it.

Run:  python3 -m unittest cluster.ops.test_proof_switch_pin -v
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
from test_pin_code import ABOUT, Store, git  # noqa: E402

OLD = "SEARCH_SWITCHES = {\n    'enum_q_version': 1,\n    'caps_version': 2,\n    'qcache_reuse': 3,\n}\n"
NEW = OLD.replace("    'qcache_reuse': 3,\n", "    'qcache_reuse': 3,\n    'enum_env': 4,\n")
ROW_ORIGIN = 'muse-resume/pipeline/row_origin.py'
QUEUE = ['--queue', 's3://b/queue/proof']


def commit(repo, note, switches):
    for path, body in ((ROW_ORIGIN, switches), (pin_code.FLOOR, '#!/bin/bash\n')):
        full = os.path.join(repo, *path.split('/'))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, 'w', newline='\n') as f:
            f.write(body)
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', note)
    return git(repo, 'rev-parse', 'HEAD')


class Clones:
    tmp = None

    @classmethod
    def build(cls):
        cls.tmp = tempfile.mkdtemp()
        # stale: origin/main is the code from before enum_env; the checkout also has a local commit with it
        origin = os.path.join(cls.tmp, 'o1')
        subprocess.run(['git', 'init', '-q', '-b', 'main', origin], check=True)
        cls.old = commit(origin, 'before enum_env', OLD)
        cls.stale = os.path.join(cls.tmp, 'stale')
        subprocess.run(['git', 'clone', '-q', origin, cls.stale], check=True, capture_output=True)
        commit(cls.stale, 'the certifier with enum_env, not merged', NEW)
        # fresh: origin/main has it
        origin2 = os.path.join(cls.tmp, 'o2')
        subprocess.run(['git', 'init', '-q', '-b', 'main', origin2], check=True)
        commit(origin2, 'before enum_env', OLD)
        cls.new = commit(origin2, 'enum_env added', NEW)
        cls.fresh = os.path.join(cls.tmp, 'fresh')
        subprocess.run(['git', 'clone', '-q', origin2, cls.fresh], check=True, capture_output=True)


class Start(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Clones.build()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(Clones.tmp, ignore_errors=True)

    def start(self, repo, *args, store=None, jid='p-1'):
        """(the job as stored or None, what was printed, the error or None)"""
        store, out, err = store or Store(), io.StringIO(), None
        a = cli.parser().parse_args(['start', jid, *args, '--queue-only'])
        with mock.patch.object(cli, 'REPO_ROOT', repo), contextlib.redirect_stdout(out):
            try:
                cli.start(store, a, int(time.time()))
            except (J.BadJob, SystemExit) as e:
                err = str(e)
        return store.specs.get(jid), out.getvalue(), err

    # ---- proof jobs ----
    def test_a_proof_job_at_t14_on_an_old_pin_is_refused_and_nothing_is_added(self):
        store = Store()
        job, _, err = self.start(Clones.stale, '--proof', '--t', '14', *QUEUE, store=store)
        self.assertIsNone(job)
        self.assertEqual(store.specs, {})
        self.assertIn('enum_env', err)
        self.assertIn(Clones.old[:12], err)
        self.assertIn('git fetch origin', err)               # the message says what to do
        self.assertIn('update.sh', err)
        self.assertIn('Nothing was added', err)

    def test_the_range_counts_not_only_its_start(self):
        job, _, err = self.start(Clones.stale, '--proof', '--t', '13-15', *QUEUE)
        self.assertIsNone(job)
        self.assertIn('enum_env', err)

    def test_a_proof_job_at_t14_on_a_new_pin_is_allowed(self):
        job, out, err = self.start(Clones.fresh, '--proof', '--t', '14', *QUEUE)
        self.assertIsNone(err)
        self.assertEqual(job['pin'], Clones.new)
        self.assertIn('added as a PROOF job', out)

    def test_a_proof_job_at_t13_on_an_old_pin_is_allowed(self):
        job, _, err = self.start(Clones.stale, '--proof', '--t', '13', *QUEUE)
        self.assertIsNone(err)
        self.assertEqual(job['pin'], Clones.old)

    def test_named_cells_below_t14_in_a_wider_range_are_allowed(self):
        job, _, err = self.start(Clones.stale, '--proof', '--t', '13-14', '--cells', 'B13.1.7', *QUEUE)
        self.assertIsNone(err)
        self.assertEqual(job['cells'], ['B13.1.7'])

    # ---- test jobs ----
    def test_a_test_job_at_t14_is_allowed_on_an_old_pin(self):
        for args, jid in (((), 't-1'), (('--pin', 'main'), 't-2'), (('--pin', 'none'), 't-3')):
            job, _, err = self.start(Clones.stale, '--t', '14', *ABOUT, *args, jid=jid)
            self.assertIsNone(err, args)
            self.assertEqual(job['pin'], '' if args[-1:] == ('none',) else Clones.old)

    # ---- a proof job that exists ----
    def stopped_proof_job(self, pin, t=14):
        return J.check({'id': 'p-1', 'proof': True, 't_min': t, 't_max': t, 'queue': 's3://b/queue/proof',
                        'pin': pin, 'state': 'stopped', 'created_ts': 1, 'started_ts': 1, 'about': {}})

    def test_a_stopped_proof_job_is_not_turned_on_again_on_an_old_pin(self):
        store = Store()
        store.specs['p-1'] = self.stopped_proof_job(Clones.old)
        _, _, err = self.start(Clones.stale, store=store)
        self.assertIn('enum_env', err)
        self.assertIn('Nothing was changed', err)
        self.assertEqual(store.specs['p-1']['state'], 'stopped')

    def test_a_stopped_proof_job_on_a_new_pin_or_below_t14_is_turned_on(self):
        for repo, pin, t in ((Clones.fresh, Clones.new, 14), (Clones.stale, Clones.old, 13)):
            store = Store()
            store.specs['p-1'] = self.stopped_proof_job(pin, t)
            _, _, err = self.start(repo, store=store)
            self.assertIsNone(err)
            self.assertEqual(store.specs['p-1']['state'], 'on')

    def test_a_checkout_that_cannot_say_what_is_needed_refuses_a_t14_proof_job(self):
        with mock.patch.object(cli.switch_guard, 'switches_of_tree', return_value=(None, 'no row_origin.py here')):
            job, _, err = self.start(Clones.fresh, '--proof', '--t', '14', *QUEUE)
        self.assertIsNone(job)
        self.assertIn('cannot tell which search switches the certifier requires', err)
        self.assertIn('Nothing was added', err)


if __name__ == '__main__':
    unittest.main()
