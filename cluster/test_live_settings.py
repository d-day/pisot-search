"""Live settings: a few node settings changed from the bucket, with no node touched (docs/LIVE_SETTINGS.md).

    python3 -m unittest cluster.test_live_settings -v

The settings file in S3 is checked setting by setting against `live_settings.SCHEMA`; the job loop writes what
applies to the node's data folder; run.sh and the sidecars read it from there. `job.py config` writes the S3 side.
"""
import argparse
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'node'))
sys.path.insert(0, os.path.join(HERE, 'ops'))
sys.path.insert(0, os.path.join(REPO, 'muse-resume', 'pipeline'))
os.environ['PISOT_NO_BEHIND_CHECK'] = '1'

import job as cli  # noqa: E402
import job_loop  # noqa: E402
import jobs as J  # noqa: E402
import live_settings as LS  # noqa: E402
import node_watch  # noqa: E402
import pisot_ntfy  # noqa: E402


def doc(**settings):
    return {'v': 1, 'settings': settings, 'ts': 1, 'by': 'test', 'note': ''}


class Tmp(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.path = os.path.join(self.dir, LS.NAME)
        self.env = {'PISOT_DATA': self.dir}

    def put_local(self, values, age=0, **extra):
        st = LS.state(values, {k: 'fleet' for k in values}, {}, {}, now=time.time() - age)
        st.update(extra)
        with open(self.path, 'w') as f:
            json.dump(st, f)


class Values(unittest.TestCase):
    def test_each_setting_takes_a_whole_number_in_its_range(self):
        for name, (kind, lo, hi, _) in LS.SCHEMA.items():
            self.assertEqual(LS.parse_value(name, lo), (True, lo), name)
            self.assertEqual(LS.parse_value(name, str(hi)), (True, hi), name)
            self.assertFalse(LS.parse_value(name, lo - 1)[0], name)
            self.assertFalse(LS.parse_value(name, hi + 1)[0], name)
            for bad in (True, 1.5, 'x', None, [], '', '-1'):
                self.assertFalse(LS.parse_value(name, bad)[0], (name, bad))

    def test_odd_text_is_refused_and_never_raises(self):
        for bad in ('²', '٣', '1' * 5000, ' ', '１２３', '12a', '1e2', '0x10', '4' * 10, 10 ** 40, float('inf'), float('nan')):
            ok, why = LS.parse_value('PISOT_IDLE_GRACE_SEC', bad)
            self.assertFalse(ok, repr(bad)[:30])
        values, errors = LS.validate(doc(PISOT_IDLE_GRACE_SEC='²', PISOT_BARK_TTL_SEC=20))     # one odd value costs only itself
        self.assertEqual((values, sorted(errors)), ({'PISOT_BARK_TTL_SEC': 20}, ['PISOT_IDLE_GRACE_SEC']))

    def test_a_name_outside_the_list_is_refused(self):
        for name in ('PISOT_BUDGET_USD', 'PISOT_REF', 'PISOT_T_MAX', 'PISOT_NTFY_TOPIC', 'PISOT_POWEROFF_WHEN_IDLE', 'nope'):
            self.assertEqual(LS.parse_value(name, 1), (False, 'not a live setting'))

    def test_the_list_is_the_five_phase_one_settings(self):
        self.assertEqual(sorted(LS.SCHEMA), ['PISOT_BARK_TTL_SEC', 'PISOT_DISK_WARN_PCT', 'PISOT_IDLE_GRACE_SEC',
                                              'PISOT_JOBS_STAY_FOR_HELD_MIN', 'PISOT_STATUS_FULL_SEC'])

    def test_no_money_code_or_proof_setting_is_in_the_list(self):
        forbidden = re.compile(r'BUDGET|HOURLY|REPO|REF$|TOKEN|KEY|TOPIC|T_MIN|T_MAX|CAPS|SUB_TIMEOUT|ONLY_CELLS|MODE|S3_QUEUE|SHARD'
                               r'|SEARCHER|VERIFIER|POWEROFF|CLOUD_STOP|AUTO_UPDATE|JOBS$')
        for name in LS.SCHEMA:
            self.assertIsNone(forbidden.search(name), name)

    def test_the_grace_range_fits_the_loops_retries_and_the_guards_backstop(self):
        _, lo, hi, _ = LS.SCHEMA['PISOT_IDLE_GRACE_SEC']
        self.assertGreater(lo, job_loop.RETRY_WAIT_SEC + job_loop.DEFAULT_POLL_SEC)        # a gave-way job is offered again in time
        crash = float(re.search(r'crash_wait=([\d.]+)', open(os.path.join(HERE, 'node', 'job_loop.py')).read()).group(1))
        self.assertGreater(lo, crash + job_loop.DEFAULT_POLL_SEC)       # ... and a crashed one: crash_wait plus one poll
        run_sh = open(os.path.join(HERE, 'node', 'run.sh')).read()
        margin = int(re.search(r'IDLE=\$\(\(GRACE / 60 \+ (\d+)\)\)', run_sh).group(1))
        self.assertLess(hi / 60, margin)       # with the node's own grace under a minute, the backstop (margin minutes) outlasts the live maximum


class Documents(unittest.TestCase):
    def test_bad_values_are_left_out_and_the_rest_kept(self):
        values, errors = LS.validate(doc(PISOT_IDLE_GRACE_SEC=180, PISOT_DISK_WARN_PCT=99, PISOT_BUDGET_USD=100))
        self.assertEqual(values, {'PISOT_IDLE_GRACE_SEC': 180})
        self.assertEqual(sorted(errors), ['PISOT_BUDGET_USD', 'PISOT_DISK_WARN_PCT'])

    def test_a_document_that_is_not_a_settings_document_gives_nothing(self):
        for bad in (None, [], {}, {'v': 2, 'settings': {}}, {'v': 1}, {'v': 1, 'settings': []}, 'x'):
            values, errors = LS.validate(bad)
            self.assertEqual(values, {})
            self.assertIn('*', errors)

    def test_the_nodes_file_wins_over_the_fleets(self):
        values, source, errors = LS.merge(doc(PISOT_IDLE_GRACE_SEC=180, PISOT_BARK_TTL_SEC=30), doc(PISOT_IDLE_GRACE_SEC=60))
        self.assertEqual(values, {'PISOT_IDLE_GRACE_SEC': 60, 'PISOT_BARK_TTL_SEC': 30})
        self.assertEqual(source, {'PISOT_IDLE_GRACE_SEC': 'node', 'PISOT_BARK_TTL_SEC': 'fleet'})
        self.assertEqual(errors, {})

    def test_a_missing_file_is_just_absent(self):
        self.assertEqual(LS.merge(None, None), ({}, {}, {}))
        self.assertEqual(LS.merge(None, doc(PISOT_BARK_TTL_SEC=0))[0], {'PISOT_BARK_TTL_SEC': 0})

    def test_an_error_is_named_with_the_file_it_came_from(self):
        _, _, errors = LS.merge(doc(PISOT_DISK_WARN_PCT=0), doc(PISOT_IDLE_GRACE_SEC=5))
        self.assertEqual(sorted(errors), ['fleet:PISOT_DISK_WARN_PCT', 'node:PISOT_IDLE_GRACE_SEC'])


class LocalFile(Tmp):
    def test_a_fresh_value_applies(self):
        self.put_local({'PISOT_IDLE_GRACE_SEC': 180})
        self.assertEqual(LS.get('PISOT_IDLE_GRACE_SEC', env=self.env), '180')
        self.assertIsNone(LS.get('PISOT_BARK_TTL_SEC', env=self.env))

    def test_no_file_or_a_broken_file_means_none(self):
        self.assertIsNone(LS.get('PISOT_IDLE_GRACE_SEC', env=self.env))
        for text in ('', 'x', '[]', '{"v": 1}', '{"v": 2, "fetched_ts": 1, "values": {}}'):
            with open(self.path, 'w') as f:
                f.write(text)
            self.assertIsNone(LS.get('PISOT_IDLE_GRACE_SEC', env=self.env), text)

    def test_a_file_older_than_a_quarter_of_an_hour_is_ignored(self):
        self.put_local({'PISOT_IDLE_GRACE_SEC': 180}, age=LS.MAX_AGE_SEC - 5)
        self.assertEqual(LS.get('PISOT_IDLE_GRACE_SEC', env=self.env), '180')
        self.put_local({'PISOT_IDLE_GRACE_SEC': 180}, age=LS.MAX_AGE_SEC + 5)
        self.assertIsNone(LS.get('PISOT_IDLE_GRACE_SEC', env=self.env))

    def test_a_file_from_the_future_is_ignored(self):
        self.put_local({'PISOT_IDLE_GRACE_SEC': 180}, age=-3600)
        self.assertIsNone(LS.get('PISOT_IDLE_GRACE_SEC', env=self.env))

    def test_a_test_run_and_an_opted_out_node_never_use_it(self):
        self.put_local({'PISOT_IDLE_GRACE_SEC': 180})
        self.assertIsNone(LS.get('PISOT_IDLE_GRACE_SEC', env=dict(self.env, PISOT_TEST_OVERLAY='/tmp/overlay')))
        self.assertIsNone(LS.get('PISOT_IDLE_GRACE_SEC', env=dict(self.env, PISOT_LIVE_SETTINGS='0')))
        self.assertEqual(LS.get('PISOT_IDLE_GRACE_SEC', env=dict(self.env, PISOT_TEST_OVERLAY='')), '180')

    def test_a_value_edited_by_hand_out_of_range_is_not_used(self):
        self.put_local({'PISOT_IDLE_GRACE_SEC': 100000, 'PISOT_BUDGET_USD': 999})
        self.assertIsNone(LS.get('PISOT_IDLE_GRACE_SEC', env=self.env))
        self.assertIsNone(LS.get('PISOT_BUDGET_USD', env=self.env))

    def test_live_then_the_nodes_own_setting_then_the_default(self):
        env = dict(self.env, PISOT_IDLE_GRACE_SEC='90')
        self.assertEqual(LS.effective('PISOT_IDLE_GRACE_SEC', 45, env=env), '90')
        self.assertEqual(LS.effective('PISOT_IDLE_GRACE_SEC', 45, env=self.env), '45')
        self.put_local({'PISOT_IDLE_GRACE_SEC': 180})
        self.assertEqual(LS.effective('PISOT_IDLE_GRACE_SEC', 45, env=env), '180')


class FromTheShell(Tmp):
    def run_cli(self, *args, **env):
        e = dict(os.environ, PISOT_DATA=self.dir, **env)
        e.pop('PISOT_TEST_OVERLAY', None)
        return subprocess.run([sys.executable, os.path.join(HERE, 'live_settings.py'), *args],
                              capture_output=True, text=True, env=e, timeout=30)

    def test_get_prints_the_live_value_or_nothing(self):
        self.assertEqual(self.run_cli('get', 'PISOT_IDLE_GRACE_SEC').stdout, '')
        self.put_local({'PISOT_IDLE_GRACE_SEC': 180})
        r = self.run_cli('get', 'PISOT_IDLE_GRACE_SEC')
        self.assertEqual((r.returncode, r.stdout), (0, '180\n'))
        self.assertEqual(self.run_cli('get', 'PISOT_BARK_TTL_SEC').stdout, '')
        self.assertEqual(self.run_cli('get', 'PISOT_IDLE_GRACE_SEC', PISOT_LIVE_SETTINGS='0').stdout, '')

    def test_show_lists_what_applies_and_what_was_refused(self):
        with open(self.path, 'w') as f:
            json.dump(LS.state({'PISOT_IDLE_GRACE_SEC': 180}, {'PISOT_IDLE_GRACE_SEC': 'node'},
                               {'fleet:PISOT_DISK_WARN_PCT': 'must be 1 to 50'}, {}), f)
        out = self.run_cli('show').stdout
        self.assertIn('PISOT_IDLE_GRACE_SEC=180  (node)', out)
        self.assertIn('refused fleet:PISOT_DISK_WARN_PCT: must be 1 to 50', out)

    def test_run_sh_asks_the_helper_when_the_countdown_starts(self):
        text = open(os.path.join(HERE, 'node', 'run.sh')).read()
        body = text[text.index('power_off_after_grace() {'):]
        body = body[:body.index('\n}\n')]
        self.assertIn('GRACE="$(live_get PISOT_IDLE_GRACE_SEC "$GRACE")"', body)       # read when the wait begins, not at start-up
        self.assertLess(body.index('live_get'), body.index('wind_down.py'))
        self.assertIn('live_settings.py" get "$1"', text)

    def test_the_helper_function_falls_back_to_the_default(self):
        try:
            ok = shutil.which('bash') and subprocess.run(['python3', '-c', 'pass'], capture_output=True, timeout=30).returncode == 0
        except OSError:
            ok = False
        if not ok:
            self.skipTest('needs bash and a working python3 (the Windows python3 is a stub); run it in WSL or CI')
        text = open(os.path.join(HERE, 'node', 'run.sh')).read()
        fn = text[text.index('live_get() {'):]
        fn = fn[:fn.index('\n}\n') + 3]
        for have, want in ((None, '45'), ('180', '180')):
            if have:
                self.put_local({'PISOT_IDLE_GRACE_SEC': int(have)})
            r = subprocess.run(['bash', '-c', f'DATA={self.dir}; SRC={REPO}; {fn}\nlive_get PISOT_IDLE_GRACE_SEC 45'],
                               capture_output=True, text=True, timeout=30)
            self.assertEqual(r.stdout, want, r.stderr)
        r = subprocess.run(['bash', '-c', f'DATA={self.dir}; SRC=/nonexistent; {fn}\nlive_get PISOT_IDLE_GRACE_SEC 45'],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.stdout, '45')                                                # a missing helper changes nothing


class Consumers(Tmp):
    def test_the_bark_delay_follows_the_live_value(self):
        self.assertEqual(pisot_ntfy.bark_ttl(dict(self.env)), 10.0)
        self.assertEqual(pisot_ntfy.bark_ttl(dict(self.env, PISOT_BARK_TTL_SEC='30')), 30.0)
        self.put_local({'PISOT_BARK_TTL_SEC': 0})
        self.assertEqual(pisot_ntfy.bark_ttl(dict(self.env, PISOT_BARK_TTL_SEC='30')), 0.0)

    def test_the_disk_warning_level_follows_the_live_value(self):
        class Disk:
            warn = 0.10

            def __init__(self):
                self.seen = []

            def check(self):
                self.seen.append(self.warn)

        class Cloud:
            kind = None
        a = argparse.Namespace(data=self.dir, disk_warn_pct=10.0, disk_every=0.0, spot_every=0.0)
        disk = Disk()
        old = os.environ.get('PISOT_DATA')
        os.environ['PISOT_DATA'] = self.dir

        def loop():
            node_watch.run(a, cloud=Cloud(), disk=disk, notify=lambda *x, **k: None, sleep=lambda s: None, max_loops=1)
        try:
            loop()
            self.put_local({'PISOT_DISK_WARN_PCT': 25})
            loop()
            os.remove(self.path)            # the live value is removed: back to the flag's 10
            loop()
        finally:
            if old is None:
                os.environ.pop('PISOT_DATA', None)
            else:
                os.environ['PISOT_DATA'] = old
        self.assertEqual(disk.seen, [0.10, 0.25, 0.10])

    def test_the_status_feed_reads_its_interval_from_the_helper(self):
        text = open(os.path.join(REPO, 'muse-resume', 'pipeline', 'watch_status.py')).read()
        self.assertIn("live_settings.get('PISOT_STATUS_FULL_SEC')", text)


class FakeStore:
    uri = 's3://b/queue/jobs'

    def __init__(self):
        self.docs, self.fail = {}, False
        self.reads = 0
        self.reported = []

    def jobs(self):
        return {}, {}

    def owner(self, jid):
        return None

    def live_read(self, name):
        self.reads += 1
        if self.fail:
            raise J.S3Transient('down')
        return self.docs.get(name, (None, None))

    def report(self, node, what):
        self.reported.append(what)
        return True


class JobLoop(Tmp):
    def loop(self, env=None, node='n1'):
        self.store, self.now = FakeStore(), [1000.0]
        x = job_loop.Loop(self.store, node, dict(env or {}), self.dir, self.dir, clock=lambda: self.now[0])
        x.code = 'abc'
        return x

    def say(self, x):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            x.refresh_live()
        return out.getvalue()

    def test_the_loop_writes_what_applies_and_says_what_changed(self):
        x = self.loop()
        self.store.docs = {'fleet': (doc(PISOT_IDLE_GRACE_SEC=180, PISOT_BARK_TTL_SEC=0), '"e1"'),
                           'node-n1': (doc(PISOT_IDLE_GRACE_SEC=60), '"e2"')}
        said = self.say(x)
        self.assertIn('live setting PISOT_IDLE_GRACE_SEC: 60 (from the node file)', said)
        self.assertIn('live setting PISOT_BARK_TTL_SEC: 0 (from the fleet file)', said)
        self.assertEqual(LS.get('PISOT_IDLE_GRACE_SEC', env=self.env), '60')
        self.assertEqual(LS.get('PISOT_BARK_TTL_SEC', env=self.env), '0')
        with open(self.path) as f:
            self.assertEqual(json.load(f)['etags'], {'fleet': '"e1"', 'node': '"e2"'})
        self.now[0] += LS.LIVE_SEC + 1
        self.assertEqual(self.say(x), '')                                       # nothing changed: nothing said

    def test_it_reads_only_every_live_sec(self):
        x = self.loop()
        self.say(x)
        n = self.store.reads
        self.now[0] += LS.LIVE_SEC - 1
        self.say(x)
        self.assertEqual(self.store.reads, n)
        self.now[0] += 2
        self.say(x)
        self.assertEqual(self.store.reads, n + 2)                               # the fleet's file and this node's

    def test_removing_a_file_sends_the_node_back_to_its_own_value(self):
        x = self.loop()
        self.store.docs = {'fleet': (doc(PISOT_IDLE_GRACE_SEC=180), '"e"')}
        self.say(x)
        self.store.docs = {}
        self.now[0] += LS.LIVE_SEC + 1
        self.assertIn("PISOT_IDLE_GRACE_SEC: removed, the node's own value applies", self.say(x))
        self.assertIsNone(LS.get('PISOT_IDLE_GRACE_SEC', env=self.env))

    def test_a_refused_value_is_said_once_and_the_rest_apply(self):
        x = self.loop()
        self.store.docs = {'fleet': (doc(PISOT_IDLE_GRACE_SEC=5, PISOT_BARK_TTL_SEC=20), '"e"')}
        said = self.say(x)
        self.assertIn('live setting fleet:PISOT_IDLE_GRACE_SEC refused: must be 45 to 480', said)
        self.assertEqual(LS.get('PISOT_BARK_TTL_SEC', env=self.env), '20')
        self.now[0] += LS.LIVE_SEC + 1
        self.assertNotIn('refused', self.say(x))

    def test_an_s3_failure_keeps_the_file_which_then_ages_out(self):
        x = self.loop()
        self.store.docs = {'fleet': (doc(PISOT_IDLE_GRACE_SEC=180), '"e"')}
        self.say(x)
        self.store.fail = True
        self.now[0] += LS.LIVE_SEC + 1
        self.assertIn('cannot be read', self.say(x))
        self.now[0] += LS.LIVE_SEC + 1
        self.assertEqual(self.say(x), '')                                       # said once
        self.assertEqual(LS.get('PISOT_IDLE_GRACE_SEC', env=self.env), '180')   # still within a quarter of an hour
        self.store.fail = False
        self.now[0] += LS.LIVE_SEC + 1
        self.assertIn('can be read again', self.say(x))

    def test_a_store_without_live_settings_and_the_opt_outs_change_nothing(self):
        x = self.loop()
        x.store = type('OldStore', (), {'jobs': lambda self: ({}, {}), 'owner': lambda self, j: None})()
        self.assertEqual(self.say(x), '')
        self.assertFalse(os.path.exists(self.path))
        for env in ({'PISOT_LIVE_SETTINGS': '0'}, {'PISOT_TEST_OVERLAY': '/tmp/x'}):
            x = self.loop(env)
            self.store.docs = {'fleet': (doc(PISOT_IDLE_GRACE_SEC=180), '"e"')}
            self.say(x)
            self.assertFalse(os.path.exists(self.path), env)

    def test_the_held_cells_wait_follows_the_live_value(self):
        x = self.loop({'PISOT_JOBS_STAY_FOR_HELD_MIN': '5'})
        self.assertEqual(x.stay_sec(), 300.0)
        self.put_local({'PISOT_JOBS_STAY_FOR_HELD_MIN': 35})
        self.assertEqual(x.stay_sec(), 35 * 60.0)

    def test_the_report_carries_the_grace_and_what_the_node_applies(self):
        x = self.loop({'PISOT_IDLE_GRACE_SEC': '45'})
        x.report()
        self.assertEqual((self.store.reported[-1]['grace_sec'], self.store.reported[-1]['live']), (45, {}))
        self.put_local({'PISOT_IDLE_GRACE_SEC': 180})
        x.reported = (None, 0.0)
        x.report()
        self.assertEqual((self.store.reported[-1]['grace_sec'], self.store.reported[-1]['live']),
                         (180, {'PISOT_IDLE_GRACE_SEC': 180}))


class MemoryStore:
    """The live part of JobStore over a dict, with S3's conditional writes."""

    def __init__(self):
        self.objs, self.tags, self.n, self.reports = {}, {}, 0, {}

    def live_read(self, name):
        return (json.loads(self.objs[name]), self.tags[name]) if name in self.objs else (None, None)

    def live_write(self, name, d, if_match=None, if_none_match=False):
        if (if_none_match and name in self.objs) or (if_match and self.tags.get(name) != if_match):
            return False
        self.n += 1
        self.objs[name], self.tags[name] = json.dumps(d), f'"{self.n}"'
        return True

    def nodes(self):
        return self.reports


class Args:
    def __init__(self, action, words=(), node=None, all=False, note='', by='me', json=False, force=False):
        self.action, self.words, self.node, self.all, self.note, self.by, self.json = action, list(words), node, all, note, by, json
        self.force = force


class Command(unittest.TestCase):
    def setUp(self):
        self.store, self.told = MemoryStore(), []
        self.tell = unittest.mock.patch.object(cli, 'tell', lambda *a, **k: self.told.append((a, k)))
        self.tell.start()
        self.addCleanup(self.tell.stop)

    def run_cmd(self, *a, **k):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.config(self.store, Args(*a, **k), 5000)
        return rc, out.getvalue()

    def test_set_writes_the_fleet_file_and_tells_the_phone(self):
        rc, out = self.run_cmd('set', ['PISOT_IDLE_GRACE_SEC=180'])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(self.store.objs['fleet'])['settings'], {'PISOT_IDLE_GRACE_SEC': 180})
        self.assertIn('PISOT_IDLE_GRACE_SEC = 180', out)
        (action, name, detail), _ = self.told[-1]
        self.assertEqual((action, name), ('config', 'fleet'))
        self.assertIn('every node: PISOT_IDLE_GRACE_SEC = 180', detail)

    def test_a_second_set_changes_only_what_it_names_and_reports_the_old_value(self):
        self.run_cmd('set', ['PISOT_IDLE_GRACE_SEC=180'])
        _, out = self.run_cmd('set', ['PISOT_IDLE_GRACE_SEC=120', 'PISOT_BARK_TTL_SEC=0'])
        self.assertIn('PISOT_IDLE_GRACE_SEC 180 -> 120', out)
        self.assertEqual(json.loads(self.store.objs['fleet'])['settings'], {'PISOT_BARK_TTL_SEC': 0, 'PISOT_IDLE_GRACE_SEC': 120})

    def test_the_same_value_again_writes_nothing(self):
        self.run_cmd('set', ['PISOT_IDLE_GRACE_SEC=180'])
        tag, told = self.store.tags['fleet'], len(self.told)
        _, out = self.run_cmd('set', ['PISOT_IDLE_GRACE_SEC=180'])
        self.assertIn('nothing written', out)
        self.assertEqual((self.store.tags['fleet'], len(self.told)), (tag, told))

    def test_one_wrong_word_writes_nothing_and_names_the_choices(self):
        for words in (['PISOT_IDLE_GRACE_SEC=5'], ['PISOT_BUDGET_USD=999'], ['PISOT_IDLE_GRACE_SEC'], ['PISOT_IDLE_GRACE_SEC=180', 'PISOT_DISK_WARN_PCT=0']):
            with self.assertRaises(SystemExit) as cm:
                self.run_cmd('set', words)
            self.assertIn('nothing was written', str(cm.exception))
            self.assertIn('PISOT_STATUS_FULL_SEC 10-60', str(cm.exception))
            self.assertEqual(self.store.objs, {})
            self.assertEqual(self.told, [])

    def test_a_node_file_is_its_own(self):
        self.store.reports = {'aws-east1': {'ts': 1}}
        self.run_cmd('set', ['PISOT_IDLE_GRACE_SEC=60'], node='aws-east1')
        self.assertIn('node-aws-east1', self.store.objs)
        self.assertNotIn('fleet', self.store.objs)
        self.assertIn('node aws-east1: ', self.told[-1][0][2])

    def test_clear_removes_a_setting_and_the_file_when_it_is_empty(self):
        self.run_cmd('set', ['PISOT_IDLE_GRACE_SEC=180', 'PISOT_BARK_TTL_SEC=0'])
        self.run_cmd('clear', ['PISOT_IDLE_GRACE_SEC'])
        self.assertEqual(json.loads(self.store.objs['fleet'])['settings'], {'PISOT_BARK_TTL_SEC': 0})
        _, out = self.run_cmd('clear', [], all=True)
        self.assertEqual(json.loads(self.store.objs['fleet'])['settings'], {})     # an empty file, written conditionally: no delete
        self.assertIn('cleared PISOT_BARK_TTL_SEC', out)
        self.assertEqual(LS.merge(json.loads(self.store.objs['fleet']), None), ({}, {}, {}))
        _, out = self.run_cmd('clear', ['PISOT_BARK_TTL_SEC'])
        self.assertIn('nothing to clear', out)

    def test_clear_loses_to_a_newer_write_instead_of_erasing_it(self):
        self.run_cmd('set', ['PISOT_IDLE_GRACE_SEC=180'])
        real = self.store.live_write
        calls = []

        def racing(name, d, **cond):
            calls.append(1)
            if len(calls) == 1:
                real(name, doc(PISOT_IDLE_GRACE_SEC=180, PISOT_BARK_TTL_SEC=9))       # somebody added a setting meanwhile
            return real(name, d, **cond)
        self.store.live_write = racing
        with unittest.mock.patch.object(cli.time, 'sleep', lambda s: None):
            self.run_cmd('clear', ['PISOT_IDLE_GRACE_SEC'])
        self.assertEqual(json.loads(self.store.objs['fleet'])['settings'], {'PISOT_BARK_TTL_SEC': 9})

    def test_a_node_name_nobody_reported_under_is_refused_unless_forced(self):
        self.store.reports = {'aws-east1': {'ts': 1}}
        with self.assertRaises(SystemExit) as cm:
            self.run_cmd('set', ['PISOT_IDLE_GRACE_SEC=60'], node='aws-esat1')
        self.assertIn('Known: aws-east1', str(cm.exception))
        self.assertEqual(self.store.objs, {})
        self.run_cmd('set', ['PISOT_IDLE_GRACE_SEC=60'], node='aws-east1')
        self.run_cmd('set', ['PISOT_IDLE_GRACE_SEC=60'], node='not-started-yet', force=True)
        self.assertEqual(sorted(self.store.objs), ['node-aws-east1', 'node-not-started-yet'])

    def test_clear_needs_a_name_and_only_known_ones(self):
        with self.assertRaises(SystemExit):
            self.run_cmd('clear', [])
        with self.assertRaises(SystemExit) as cm:
            self.run_cmd('clear', ['PISOT_BUDGET_USD'])
        self.assertIn('Not live settings', str(cm.exception))

    def test_a_write_that_loses_a_race_is_tried_again(self):
        real = self.store.live_write
        calls = []

        def racing(name, d, **cond):
            calls.append(1)
            if len(calls) == 1:                       # another writer got in between the read and the write
                real(name, doc(PISOT_BARK_TTL_SEC=7))
            return real(name, d, **cond)
        self.store.live_write = racing
        with unittest.mock.patch.object(cli.time, 'sleep', lambda s: None):
            self.run_cmd('set', ['PISOT_IDLE_GRACE_SEC=180'])
        self.assertEqual(json.loads(self.store.objs['fleet'])['settings'], {'PISOT_BARK_TTL_SEC': 7, 'PISOT_IDLE_GRACE_SEC': 180})

    def test_show_says_who_has_applied_it(self):
        self.run_cmd('set', ['PISOT_IDLE_GRACE_SEC=180'])
        self.store.reports = {'a': {}, 'b': {}}
        self.run_cmd('set', ['PISOT_IDLE_GRACE_SEC=60'], node='b')
        self.store.reports = {'a': {'live': {'PISOT_IDLE_GRACE_SEC': 180}, 'ts': 4990},
                              'b': {'live': {}, 'ts': 4990},
                              'c': {'ts': 4000}}
        _, out = self.run_cmd('show')
        lines = {l.split()[0]: l for l in out.splitlines() if l.startswith('  ') and 'should' in l}
        self.assertIn('applied', lines['a'])
        self.assertIn('waiting', lines['b'])
        self.assertIn('old code', lines['c'])
        self.assertIn('fleet: PISOT_IDLE_GRACE_SEC=180', out)
        rc, js = self.run_cmd('show', json=True)
        self.assertEqual(json.loads(js)['nodes']['b']['should'], {'PISOT_IDLE_GRACE_SEC': 60})

    def test_the_phone_notice_names_the_settings_not_a_job(self):
        n = pisot_ntfy.job_action('config', 'fleet', 'every node: PISOT_IDLE_GRACE_SEC 45 -> 180', 'me')
        self.assertEqual(n.text, 'settings changed')
        self.assertIn('fleet settings', n.body)
        self.assertNotIn('fleet job', n.body)


class StoreObjects(unittest.TestCase):
    def test_the_job_store_keeps_them_next_to_the_jobs_under_live(self):
        s = object.__new__(J.JobStore)
        s.q = type('Q', (), {'prefix': 'queue/jobs'})()
        self.assertEqual(s._key('live', 'fleet'), 'queue/jobs/live/fleet.json')
        self.assertEqual(s._key('live', LS.node_object('aws-east1')), 'queue/jobs/live/node-aws-east1.json')


import unittest.mock  # noqa: E402  (used above)

if __name__ == '__main__':
    unittest.main()
