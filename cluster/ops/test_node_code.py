"""Tests for the code checks of a job launch (cluster/ops/node_code.py, job.py, wake.py): commits are stored as full
ids, and a node on code older than the job needs is not picked. Real git in throw-away repositories; no network, no
cloud, no S3: node reports and the job list are stand-ins."""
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
import node_code as NC  # noqa: E402
import wake  # noqa: E402

ABOUT = ['--what', 'A short search of one line is queued to see which code its nodes must run.',
         '--learn', 'Whether the job records full commit ids and the code that its nodes need.',
         '--series', 'This test stands alone, as part of the unit tests.']


def git(repo, *args):
    p = subprocess.run(['git', '-C', repo, '-c', 'user.name=t', '-c', 'user.email=t@t', *args],
                       capture_output=True, text=True, check=True)
    return p.stdout.strip()


class Store:
    uri = 's3://b/queue/jobs'

    def __init__(self, reports=None, *jobs):
        self.reports, self.specs = reports or {}, {j['id']: j for j in jobs}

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
        return self.reports

    def owner(self, jid):
        return None


class RepoCase(unittest.TestCase):
    """origin has old (ENUM_Q_VERSION 1) -> mid (1) -> tip (3) on main, and `side` branched off old. The clone also
    has a commit that was never pushed."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        origin, cls.repo = os.path.join(cls.tmp, 'origin'), os.path.join(cls.tmp, 'clone')
        subprocess.run(['git', 'init', '-q', '-b', 'main', origin], check=True)
        path = os.path.join(origin, *NC.SEARCH_CODE.split('/'))
        os.makedirs(os.path.dirname(path))

        def commit(version, note):
            with open(path, 'w', newline='\n') as f:
                f.write(f'# {note}\nENUM_Q_VERSION = {version}\n')
            git(origin, 'add', '-A')
            git(origin, 'commit', '-q', '-m', note)
            return git(origin, 'rev-parse', 'HEAD')
        cls.old, cls.mid = commit(1, 'old'), commit(1, 'mid')
        cls.tip = commit(3, 'tip')
        git(origin, 'checkout', '-q', '-b', 'side', cls.old)
        cls.side = commit(1, 'side')
        git(origin, 'checkout', '-q', 'main')
        subprocess.run(['git', 'clone', '-q', origin, cls.repo], check=True, capture_output=True)
        git(cls.repo, 'checkout', '-q', '-b', 'mine')
        git(cls.repo, 'commit', '-q', '--allow-empty', '-m', 'never pushed')
        cls.local = git(cls.repo, 'rev-parse', 'HEAD')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        for target, name in ((NC, 'REPO'), (cli, 'REPO_ROOT')):
            p = mock.patch.object(target, name, self.repo)
            p.start()
            self.addCleanup(p.stop)

    def start(self, *args, store=None):
        """(the job as stored or None, what was printed, the error or None)"""
        store, out, err = store or Store(), io.StringIO(), None
        a = cli.parser().parse_args(['start', 'x-1', *args])
        with contextlib.redirect_stdout(out):
            try:
                cli.start(store, a, int(time.time()))
            except (J.BadJob, SystemExit) as e:
                err = str(e)
        return store.specs.get('x-1'), out.getvalue(), err

    def new(self, *args, store=None):
        return self.start('--t', '9', *ABOUT, *args, store=store)


class FullIds(RepoCase):
    def test_a_short_id_is_stored_in_full(self):
        for flag, name in (('--searcher', 'searcher'), ('--verifier', 'verifier')):
            job, out, err = self.new(flag, self.mid[:8])
            self.assertIsNone(err)
            self.assertEqual(job[name], self.mid)
            self.assertIn(f'resolved {flag} {self.mid[:8]} -> {self.mid}', out)

    def test_a_branch_is_stored_as_origins_commit(self):
        self.assertEqual(self.new('--searcher', 'side')[0]['searcher'], self.side)
        git(self.repo, 'branch', '-f', 'main', self.old)            # a local main that fell behind
        self.addCleanup(git, self.repo, 'branch', '-f', 'main', self.tip)
        self.assertEqual(self.new('--searcher', 'main')[0]['searcher'], self.tip)

    def test_an_unknown_commit_is_refused(self):
        for ref in ('deadbeef', 'f' * 40, 'no-such-branch'):
            job, _, err = self.new('--searcher', ref)
            self.assertIsNone(job)
            self.assertIn(f'--searcher {ref}: this clone has no such commit or branch', err)

    def test_a_commit_that_was_never_pushed_is_refused(self):
        for ref in (self.local, self.local[:8], 'mine'):
            job, _, err = self.new('--searcher', ref)
            self.assertIsNone(job)
            self.assertIn('no origin branch known here contains this commit', err)

    def test_the_code_of_a_program_job_is_expanded_too(self):
        prog = ['--program', 'q_search.py', '--workdir', 'muse-resume/pipeline', *ABOUT]
        self.assertEqual(self.start('--code', self.mid[:9], *prog)[0]['code'], self.mid)
        self.assertIn('no origin branch', self.start('--code', 'mine', *prog)[2])

    def test_starting_a_job_again_accepts_another_spelling_of_its_commit(self):
        for stored in (self.mid, self.mid[:8]):                     # the second: written before ids were expanded
            st = Store({}, J.check({'id': 'x-1', 't_min': 9, 't_max': 9, 'searcher': stored, 'state': 'stopped',
                                    'about': dict(zip(('what', 'learn', 'series'), ABOUT[1::2]))}))
            job, _, err = self.start('--searcher', self.mid[:10], store=st)
            self.assertIsNone(err)
            self.assertEqual((job['state'], job['searcher'], job['needs_code']), ('on', stored, ''))
            self.assertIn('other settings (searcher)', self.start('--searcher', 'side', store=st)[2])


class NeedsCode(RepoCase):
    def test_a_new_job_needs_the_tip_of_origin_main(self):
        job, out, _ = self.new()
        self.assertEqual(job['needs_code'], self.tip)
        self.assertEqual(job['needs_code_ts'], int(git(self.repo, 'show', '-s', '--format=%ct', self.tip)))
        self.assertIn(f'needs code: {self.tip[:12]} (the tip of origin/main) or later', out)

    def test_another_commit_or_none(self):
        self.assertEqual(self.new('--needs-code', self.old[:8])[0]['needs_code'], self.old)
        job, out, _ = self.new('--needs-code', 'none')
        self.assertEqual((job['needs_code'], job['needs_code_ts']), ('', 0))
        self.assertIn('needs code: none', out)
        self.assertNotIn('needs_code', J.stored(job))               # nodes on older code still read this job
        self.assertIn('no origin branch', self.new('--needs-code', 'mine')[2])

    def test_a_watch_needs_no_code_unless_told(self):
        watch = ['--watch-unit', 'u@*.service', '--node', 'n1', *ABOUT]
        self.assertEqual(self.start(*watch)[0]['needs_code'], '')
        self.assertEqual(self.start(*watch, '--needs-code', 'main')[0]['needs_code'], self.tip)

    def test_a_job_started_again_keeps_its_need_unless_told(self):
        st = Store()
        self.new('--needs-code', self.old, store=st)
        self.assertEqual(self.start(store=st)[0]['needs_code'], self.old)
        self.assertEqual(self.start('--needs-code', 'none', store=st)[0]['needs_code'], '')

    def test_a_clone_without_origin_main_says_that_nothing_is_checked(self):
        with mock.patch.object(NC, 'MAIN', 'refs/remotes/origin/gone'):
            job, out, err = self.new()
        self.assertIsNone(err)
        self.assertEqual(job['needs_code'], '')
        self.assertIn('NO node is checked', out)

    def test_start_names_a_reporting_node_on_old_code_and_does_not_count_it(self):
        now = int(time.time())
        reports = {'stale': {'ts': now, 'code': self.old[:12]}, 'good': {'ts': now, 'code': self.tip[:12]},
                   'mute': {'ts': now}}
        _, out, _ = self.new(store=Store(reports))
        self.assertIn('nodes that can take it: good, mute', out)
        self.assertIn(f'warning: stale runs {self.old[:7]}, older than the needed {self.tip[:7]}', out)
        self.assertIn('mute: WARNING: its last report names no code', out)

    def test_the_job_format_refuses_anything_but_a_full_id(self):
        for bad in ('main', 'abc1234', 'A' * 40, 7, None):
            with self.subTest(bad), self.assertRaises(J.BadJob):
                J.check({'id': 'a', 't_min': 9, 't_max': 9, 'needs_code': bad})

    def test_a_launch_fetches_main_first_and_says_when_it_could_not(self):
        asked = []
        with mock.patch.object(cli, 'refresh_origin_main', lambda **kw: asked.append(kw) or False), \
                mock.patch.object(cli.J, 'JobStore', lambda *a, **k: Store()), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main(['--jobs', 's3://b/queue/jobs', 'start', 'x-1', '--t', '9', *ABOUT])
        self.assertEqual(asked, [{'max_age': 0}])
        self.assertIn('origin/main could not be fetched', out.getvalue())


class Pick(RepoCase):
    """The pick table of --pick-only, --wake and job.py wake."""

    def cluster(self, name, state, code, **report):
        rep = dict({'idle_poweroff': True, 'ts': time.time()}, **({'code': code[:12]} if code else {}), **report)
        return {'name': name, 'provider': 'aws', 'wake': 'auto', 'node': name, 'state': state, 'marker': None,
                'report': rep, 'feed': {'cum_usd': 1.0}, 'budget': 8.0, 'hourly': 0.4}

    def judge(self, state, code, needs=None, **report):
        job = {'id': 'x-1', 'nodes': [], 'shared': True, 'needs_code': self.tip if needs is None else needs}
        return wake.judge(self.cluster('a', state, code, **report), job)

    def test_an_older_running_node_is_skipped(self):
        self.assertEqual(self.judge('running', self.old),
                         ('skip', f'runs {self.old[:7]}, older than the needed {self.tip[:7]}'))

    def test_a_running_node_on_a_branch_without_the_commit_is_skipped(self):
        action, why = self.judge('running', self.side)
        self.assertEqual(action, 'skip')
        self.assertIn('does not contain the needed', why)

    def test_the_same_or_newer_code_passes(self):
        for needs in (self.tip, self.mid):
            self.assertEqual(self.judge('running', self.tip, needs), ('up', 'already running'))
            action, why = self.judge('stopped', self.tip, needs)
            self.assertEqual(action, 'start')
            self.assertNotIn('WARNING', why)

    def test_a_stopped_older_node_is_warned_about_not_skipped(self):
        action, why = self.judge('stopped', self.old, self.mid)     # both at ENUM_Q_VERSION 1
        self.assertEqual(action, 'start')
        self.assertIn(f'WARNING: it last ran {self.old[:7]}, older than the needed {self.mid[:7]}', why)
        self.assertIn('cannot be known from here', why)
        self.assertNotIn('ENUM_Q_VERSION', why)

    def test_a_stopped_older_node_with_another_search_version_may_hold_its_update(self):
        action, why = self.judge('stopped', self.old)
        self.assertEqual(action, 'start')
        self.assertIn('ENUM_Q_VERSION differs (1 -> 3), so in-flight checkpoints may HOLD that update', why)
        self.assertIn('cluster/ops/update.sh a --check', why)

    def test_a_node_that_is_booting_is_treated_like_a_stopped_one(self):
        action, why = self.judge('pending', self.old)
        self.assertEqual(action, 'up')
        self.assertIn('may HOLD', why)

    def test_an_old_report_of_a_running_node_is_only_a_warning(self):
        action, why = self.judge('running', self.old, ts=time.time() - 7200)
        self.assertEqual(action, 'up')
        self.assertIn('at its last report 120 min ago', why)

    def test_a_missing_or_unknown_commit_is_a_warning_never_a_silent_pass(self):
        for state, action in (('running', 'up'), ('stopped', 'start')):
            for code, words in ((None, 'names no code'), ('?', 'names no code'),
                                ('0123456789ab', 'cannot compare')):
                got, why = self.judge(state, code)
                self.assertEqual(got, action, (state, code))
                self.assertIn('WARNING', why)
                self.assertIn(words, why)

    def test_a_job_with_no_need_checks_nothing(self):
        self.assertEqual(self.judge('running', self.old, ''), ('up', 'already running'))
        self.assertNotIn('WARNING', self.judge('stopped', self.old, '')[1])

    def test_a_held_update_is_named(self):
        self.assertIn('its update is held: ENUM_Q_VERSION 1 -> 3, 2 split files',
                      self.judge('running', self.old, update_held='ENUM_Q_VERSION 1 -> 3, 2 split files')[1])

    def test_the_table_picks_another_node_when_the_running_one_is_too_old(self):
        said, texts = [], {n: f'aws\nauto\n{n}\ns3://b/s_{n}.json\n8\n0.40\n{s}\n'
                           for n, s in (('stale', 'running'), ('good', 'stopped'))}
        now = time.time()
        reports = {'stale': {'ts': now, 'code': self.old[:12], 'idle_poweroff': True},
                   'good': {'ts': now, 'code': self.tip[:12], 'idle_poweroff': True}}
        job = {'id': 'x-1', 'nodes': [], 'shared': True, 'needs_code': self.tip}
        wake.run(job, Store(reports), wake.AUTO, dry_run=True, say=said.append, names=sorted(texts),
                 ops=lambda name, *a, **k: (0, texts[name]),
                 read=lambda uri: ('missing', None) if '/parked/' in uri else ('ok', b'{"cum_usd": 1}'))
        text = '\n'.join(said)
        self.assertRegex(text, rf'stale +skip +runs {self.old[:7]}, older than the needed {self.tip[:7]}')
        self.assertIn('dry run: would start good', text)


class Shown(unittest.TestCase):
    """What the node says about its own code is shown by `list`, `status` and `fleet`."""
    HELD = 'ENUM_Q_VERSION 1 -> 3, 2 split files'

    def test_list_shows_a_held_update_and_a_job_skipped_for_old_code(self):
        rep = {'ts': 990, 'state': 'idle', 'update_held': self.HELD,
               'skipped_code': {'x-1': 'runs aaaaaaa, older than the needed bbbbbbb'}}
        text = cli.listing({}, {}, {'n1': rep}, 1000)
        self.assertIn(f'update held: {self.HELD}', text)
        self.assertIn('skipped x-1: code too old (runs aaaaaaa, older than the needed bbbbbbb)', text)

    def test_status_and_fleet_show_a_held_update(self):
        import json
        doc = {'updated_ts': 1000, 'last_check_ts': 1000, 'nodes': [
            {'name': 'n1', 'state': 'running', 'update_held': self.HELD}, {'name': 'n2', 'state': 'running'}]}
        rows, _ = wake.fleet_from_status('u', lambda url: ('ok', json.dumps(doc).encode()), now=1010)
        text = wake.format_fleet(rows)
        self.assertIn(f'n1: update held: {self.HELD}', text)
        self.assertNotIn('n2: update held', text)


if __name__ == '__main__':
    unittest.main()
