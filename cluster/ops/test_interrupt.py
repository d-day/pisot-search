"""Tests for `job.py interrupt` (cluster/ops/interrupt.py). Everything that touches the world is a fake:
no cloud command runs, no machine is touched, no bucket is read."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE)))
import example_nodes  # noqa: E402
import interrupt as INT  # noqa: E402

NOW = 1_800_000_000
FRESH = 900
PIN = 'a' * 40
OTHER = 'b' * 40
URI = 's3://bucket/queue/up/gcs-cent1.json'

ENTRY = {'name': 'gcs-cent1', 'provider': 'gcp', 'spot': True, 'takes_jobs': True, 'cluster_file': 'gcp-central'}


def setUpModule():
    example_nodes.no_real_files(INT.node_facts)      # a laptop's real cluster files must not change an answer


def job(**kw):
    j = {'id': 'int-1', 'state': 'on', 'proof': False, 'pin': PIN, 'program': False,
         'settings': {'PISOT_TEST_LEASE_TTL': '300'}, 'work': 'search', 'copy': True}
    j.update(kw)
    return j


def work_of(j):
    return j.get('work')


def copies(j):
    return bool(j.get('copy'))


def reports(node='gcs-cent1', ts=NOW - 5, jid='int-1'):
    return {node: {'job': jid, 'ts': ts}}


def make_plan(how='notice', j=None, rep=None, entry=ENTRY):
    return INT.plan(j or job(), how, reports() if rep is None else rep, NOW, FRESH, work_of, copies,
                    entry_of=lambda n: dict(entry) if entry else None)


def reasons(**kw):
    try:
        make_plan(**kw)
    except INT.Refused as e:
        return e.reasons
    return []


def has(rs, word):
    return any(word in r for r in rs)


class Plan(unittest.TestCase):
    def test_a_pinned_search_job_on_one_spot_google_node_is_accepted(self):
        p = make_plan('notice')
        self.assertEqual((p['node'], p['cluster'], p['provider'], p['pin']), ('gcs-cent1', 'gcp-central', 'gcp', PIN))

    def test_abrupt_with_a_short_lease_is_accepted(self):
        self.assertEqual(make_plan('abrupt')['lease_ttl'], '300')

    def test_a_job_that_is_not_on(self):
        self.assertTrue(has(reasons(j=job(state='done')), 'not a job that is on'))

    def test_a_proof_job(self):
        self.assertTrue(has(reasons(j=job(proof=True)), 'proof job'))

    def test_a_job_that_is_not_search_work(self):
        self.assertTrue(has(reasons(j=job(work='certs')), 'only a `search` test job'))

    def test_an_unpinned_job(self):
        self.assertTrue(has(reasons(j=job(pin=None)), 'not pinned'))

    def test_a_job_that_does_not_copy_its_results(self):
        self.assertTrue(has(reasons(j=job(copy=False)), '--copy-results'))

    def test_abrupt_without_a_lease_setting(self):
        self.assertTrue(has(reasons(how='abrupt', j=job(settings={})), 'PISOT_TEST_LEASE_TTL'))

    def test_abrupt_with_a_long_lease(self):
        self.assertTrue(has(reasons(how='abrupt', j=job(settings={'PISOT_TEST_LEASE_TTL': '1800'})), 'PISOT_TEST_LEASE_TTL'))

    def test_abrupt_with_a_lease_that_is_not_a_number(self):
        self.assertTrue(has(reasons(how='abrupt', j=job(settings={'PISOT_TEST_LEASE_TTL': 'x'})), 'PISOT_TEST_LEASE_TTL'))

    def test_notice_needs_no_lease_setting(self):
        self.assertEqual(reasons(how='notice', j=job(settings={})), [])

    def test_a_wrong_how(self):
        self.assertTrue(has(reasons(how='gently'), '--how'))

    def test_no_node_running_it(self):
        self.assertTrue(has(reasons(rep={}), 'exactly one node'))

    def test_two_nodes_running_it(self):
        rep = dict(reports(), **reports('aws-east1'))
        self.assertTrue(has(reasons(rep=rep), '2 are'))

    def test_a_stale_report_does_not_count(self):
        self.assertTrue(has(reasons(rep=reports(ts=NOW - FRESH - 1)), 'exactly one node'))

    def test_a_node_on_another_job_does_not_count(self):
        self.assertTrue(has(reasons(rep=reports(jid='other-1')), 'exactly one node'))

    def test_a_node_that_is_not_spot(self):
        self.assertTrue(has(reasons(entry=dict(ENTRY, spot=False)), 'not a Spot'))

    def test_a_node_not_on_google(self):
        self.assertTrue(has(reasons(entry=dict(ENTRY, provider='aws')), 'only gcp is built'))

    def test_a_node_that_takes_no_jobs(self):
        self.assertTrue(has(reasons(entry=dict(ENTRY, takes_jobs=False)), 'takes no jobs'))

    def test_a_node_without_a_cluster_file(self):
        self.assertTrue(has(reasons(entry=dict(ENTRY, cluster_file='')), 'cluster_file'))

    def test_a_node_missing_from_the_fleet_file(self):
        self.assertTrue(has(reasons(entry=None), 'no entry in docs/fleet.json'))

    def test_every_reason_is_named_at_once(self):
        rs = reasons(j=job(proof=True, pin=None, copy=False), entry=dict(ENTRY, spot=False))
        self.assertGreaterEqual(len(rs), 4)

    def test_the_cluster_files_give_a_google_spot_node_this_accepts(self):
        with example_nodes.only(INT.node_facts):
            e = INT.fleet_entry('gcs-cent1')
        self.assertIsNotNone(e)
        self.assertTrue(e['spot'] and e['provider'] == 'gcp' and e['cluster_file'])

    def test_the_fleet_entry_of_an_unknown_node_or_file_is_none(self):
        with example_nodes.only(INT.node_facts):
            self.assertIsNone(INT.fleet_entry('no-such-node'))
        self.assertIsNone(INT.fleet_entry('x', path=os.path.join(HERE, 'no-such-file.json')))


class Preview(unittest.TestCase):
    def test_it_says_nothing_was_done(self):
        for how in INT.HOWS:
            t = INT.preview(make_plan(how))
            self.assertIn('Nothing was done. Add --yes', t)
            self.assertIn('gcs-cent1', t)

    def test_both_modes_warn_that_a_stopped_machine_may_be_started(self):
        for how in INT.HOWS:
            self.assertIn('starting the machine if it stays stopped', INT.preview(make_plan(how)))

    def test_each_how_names_its_own_command(self):
        self.assertIn('instances stop', INT.preview(make_plan('notice')))
        self.assertIn('instances reset', INT.preview(make_plan('abrupt')))


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class World:
    """A fake machine: `ops` runs the named shell function, `read` is the up signal, `start_node` the start script."""

    def __init__(self, boots, states=(), cloud_rc=0, up_uri=URI, start_ok=True, before='running'):
        self.boots = list(boots)            # what each read of the up file returns, the last one repeating
        self.before = before                # the machine's state when the command looks, before any cloud command
        self.states = list(states)          # what each later node_state returns (the wait loop)
        self.cloud_rc, self.up_uri, self.start_ok = cloud_rc, up_uri, start_ok
        self.calls, self.started, self.clock = [], 0, Clock()

    def ops(self, cluster, script, timeout=180):
        self.calls.append((cluster, script))
        if script == 'node_up_uri':
            return (0, self.up_uri + '\n') if self.up_uri else (1, '')
        if script.startswith('node_interrupt'):
            return self.cloud_rc, ''
        if script == 'node_state':
            if not self.interrupted():
                return 0, self.before + '\n'
            return 0, (self.states.pop(0) if self.states else 'running') + '\n'
        raise AssertionError(script)

    def read(self, uri):
        b = self.boots.pop(0) if len(self.boots) > 1 else self.boots[0]
        if b is None:
            return 'missing', None
        return 'ok', json.dumps({'boot_id': b}).encode()

    def start_node(self, cluster):
        self.started += 1
        return self.start_ok

    def run(self, how='notice', wait_sec=600, save=None):
        return INT.execute(make_plan(how), self.ops, self.read, self.start_node, clock=self.clock,
                           sleep=self.clock.sleep, say=lambda *_: None, wait_sec=wait_sec, poll_sec=10, save=save)

    def interrupted(self):
        return [c for c in self.calls if c[1].startswith('node_interrupt')]


class Execute(unittest.TestCase):
    def test_a_new_boot_id_ends_the_wait(self):
        w = World(['old', 'old', 'new'])
        r = w.run('abrupt')
        self.assertEqual((r['old_boot'], r['new_boot'], r['started']), ('old', 'new', False))
        self.assertEqual(w.interrupted(), [('gcp-central', 'node_interrupt abrupt')])
        self.assertEqual(w.started, 0)

    def test_a_stopped_machine_is_started_once_and_the_wait_goes_on(self):
        w = World(['old', 'old', 'old', 'new'], states=['stopped', 'stopped', 'running'])
        r = w.run('notice')
        self.assertTrue(r['started'])
        self.assertEqual(w.started, 1)
        self.assertEqual(w.interrupted(), [('gcp-central', 'node_interrupt notice')])

    def test_a_failed_start_is_an_error_that_mentions_capacity(self):
        w = World(['old'], states=['stopped'], start_ok=False)
        with self.assertRaises(RuntimeError) as c:
            w.run('notice')
        self.assertIn('capacity', str(c.exception))

    def test_no_new_boot_is_an_error_after_the_wait(self):
        w = World(['old'])
        with self.assertRaises(RuntimeError) as c:
            w.run('abrupt', wait_sec=60)
        self.assertIn('no new boot', str(c.exception))
        self.assertEqual(w.started, 0)                  # it was not stopped, so it was not started either

    def test_an_unreadable_old_boot_refuses_before_any_cloud_command(self):
        w = World([None])
        with self.assertRaises(INT.Refused):
            w.run('notice')
        self.assertEqual(w.interrupted(), [])

    def test_a_missing_up_location_refuses_before_any_cloud_command(self):
        w = World(['old'], up_uri='')
        with self.assertRaises(INT.Refused):
            w.run('notice')
        self.assertEqual(w.interrupted(), [])

    def test_a_failed_cloud_command_is_an_error_and_nothing_is_started(self):
        w = World(['old'], cloud_rc=1)
        with self.assertRaises(RuntimeError) as c:
            w.run('notice')
        self.assertIn('fleet --live', str(c.exception))
        self.assertEqual(w.started, 0)

    def test_the_same_boot_id_is_not_a_restart(self):
        w = World(['old', 'old', 'old', 'old'])
        with self.assertRaises(RuntimeError):
            w.run('notice', wait_sec=30)

    def test_an_empty_boot_id_is_not_a_restart(self):
        w = World(['old', '', '', 'new'])
        self.assertEqual(w.run('abrupt')['new_boot'], 'new')

    def test_a_machine_that_is_already_stopped_is_not_touched(self):
        for state in ('stopped', 'pending', 'stopping', 'none'):
            w = World(['old'], before=state)
            with self.assertRaises(INT.Refused) as c:
                w.run('notice')
            self.assertIn(state, str(c.exception))
            self.assertEqual((w.interrupted(), w.started), ([], 0))

    def test_a_cluster_file_of_another_node_is_not_touched(self):
        w = World(['old'], up_uri='s3://bucket/queue/up/aws-east1.json')
        with self.assertRaises(INT.Refused) as c:
            w.run('abrupt')
        self.assertIn('gcs-cent1.json', str(c.exception))
        self.assertEqual(w.interrupted(), [])

    def test_a_reset_that_leaves_the_machine_stopped_starts_it_and_says_so(self):
        w = World(['old', 'old', 'new'], states=['stopped', 'running'])
        r = w.run('abrupt')
        self.assertEqual((r['started'], w.started), (True, 1))
        self.assertEqual(w.interrupted(), [('gcp-central', 'node_interrupt abrupt')])

    def test_the_record_is_planned_first_then_saved_after_the_cut_and_again_on_the_new_boot(self):
        saved = []
        w = World(['old', 'old', 'new'])
        w.run('abrupt', save=lambda r: saved.append((r, list(w.interrupted()))))
        self.assertEqual(len(saved), 3)
        planned, cut, back = saved
        self.assertEqual(planned[1], [])                                          # planned before any cloud command
        self.assertTrue(planned[0]['planned'])
        self.assertEqual(cut[1], [('gcp-central', 'node_interrupt abrupt')])      # saved after the command ran
        self.assertNotIn('planned', cut[0])
        self.assertEqual((cut[0]['job'], cut[0]['node'], cut[0]['how'], cut[0]['pin'], cut[0]['old_boot']),
                         ('int-1', 'gcs-cent1', 'abrupt', PIN, 'old'))
        self.assertEqual(cut[0]['at'], 1000.0)
        self.assertNotIn('new_boot', cut[0])
        self.assertEqual((back[0]['new_boot'], back[0]['at']), ('new', 1000.0))

    def test_the_record_is_kept_when_the_machine_never_comes_back(self):
        saved = []
        w = World(['old'])
        with self.assertRaises(RuntimeError):
            w.run('abrupt', wait_sec=30, save=saved.append)
        self.assertEqual(len(saved), 2)
        self.assertNotIn('planned', saved[1])
        self.assertNotIn('new_boot', saved[1])

    def test_nothing_is_saved_when_nothing_was_touched(self):
        for w in (World(['old'], before='stopped'), World([None])):
            saved = []
            with self.assertRaises(INT.Refused):
                w.run('notice', save=saved.append)
            self.assertEqual(saved, [])

    def test_a_failed_cloud_command_leaves_only_the_planned_record(self):
        saved = []
        with self.assertRaises(RuntimeError):
            World(['old'], cloud_rc=1).run('notice', save=saved.append)
        self.assertEqual([bool(r.get('planned')) for r in saved], [True])

    def test_a_record_that_cannot_be_planned_stops_before_the_machine_is_touched(self):
        def full(rec):
            raise PermissionError('disk full')
        w = World(['old'])
        with self.assertRaises(INT.Refused) as c:
            w.run('abrupt', save=full)
        self.assertIn('nothing was touched', str(c.exception))
        self.assertEqual((w.interrupted(), w.started), ([], 0))

    def test_a_record_that_cannot_be_saved_after_the_cut_does_not_leave_the_machine_off(self):
        calls = []

        def fails_after_the_plan(rec):
            calls.append(rec)
            if len(calls) > 1:
                raise PermissionError('disk full')
        w = World(['old', 'old', 'new'], states=['stopped', 'running'])
        r = w.run('abrupt', save=fails_after_the_plan)
        self.assertEqual((r['new_boot'], r['started'], w.started), ('new', True, 1))



def write(folder, name, lines):
    with open(os.path.join(folder, name), 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')


AT = 1_700_000_000.0
BEFORE = '2023-11-14T22:00:00.000Z'      # 13 minutes before AT (22:13:20 UTC)
AFTER = '2023-11-14T22:20:00.000Z'       # 6 minutes after AT


_RUNS = iter(range(10 ** 6))


def start_line(sha, ts=BEFORE, dirty=False):
    return json.dumps({'event': 'run_start', 'run_id': f'run{next(_RUNS)}', 'ts_wall': ts, 'git_sha': sha, 'git_dirty': dirty})


class Folder(unittest.TestCase):
    def folder(self, starts, run_sha=PIN, torn=False, node='gcs-cent1', pin_lines=None, resumed=()):
        """starts: sha, or (sha, ts_wall), or (sha, ts_wall, dirty). The folder is named after the node, as `collect` does."""
        parent = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(parent, ignore_errors=True))
        d = os.path.join(parent, node)
        os.mkdir(d)
        lines = [start_line(*((x,) if isinstance(x, str) else x)) for x in starts] + [json.dumps({'event': 'cell_done'})]
        # a resumed worker: events under a new run_id and no run_start, as seen on the first real run
        lines += [json.dumps({'event': 'task_claim', 'run_id': f'resumed{i}', 'ts_wall': ts}) for i, ts in enumerate(resumed)]
        if torn:
            lines.append('{"event": "run_st')
        write(d, 'shadow_ledger.jsonl', lines)
        if run_sha is not None:
            write(d, 'run.json', [json.dumps({'git_sha': run_sha})])
        write(d, 'worker_excerpt.log', ['# worker.log'] + [f'[pin] ready pin={x} checkout=reused'
                                                           for x in (pin_lines if pin_lines is not None else [PIN[:7]])])
        return d

    CUT = {'node': 'gcs-cent1', 'at': AT}

    def rows(self, d, cut=CUT):
        return {n: ok for n, ok, _ in INT.check_folder(d, PIN, cut)}

    GOOD = [(PIN, BEFORE), (PIN, AFTER)]

    def test_a_start_before_the_cut_and_one_after_pass(self):
        r = self.rows(self.folder(self.GOOD))
        self.assertTrue(all(r.values()), r)
        self.assertIn('a worker run before the cut', r)
        self.assertIn('a worker run after the cut', r)

    def test_a_worker_restart_without_the_cut_is_not_an_interruption(self):
        # both starts are before the cut: the worker crashed or the job was stopped and started, nothing else
        r = self.rows(self.folder([(PIN, BEFORE), (PIN, '2023-11-14T22:05:00Z')]))
        self.assertTrue(r['a worker run before the cut'])
        self.assertFalse(r['a worker run after the cut'])

    def test_one_start_only_has_no_start_after_the_cut(self):
        self.assertFalse(self.rows(self.folder([(PIN, BEFORE)]))['a worker run after the cut'])

    def test_starts_only_after_the_cut_have_none_before_it(self):
        self.assertFalse(self.rows(self.folder([(PIN, AFTER), (PIN, AFTER)]))['a worker run before the cut'])

    def test_a_ts_wall_that_is_a_number_or_garbage(self):
        r = self.rows(self.folder([(PIN, AT - 5), (PIN, AT + 5)]))
        self.assertTrue(r['a worker run before the cut'] and r['a worker run after the cut'])
        r = self.rows(self.folder([(PIN, 'not a time'), (PIN, None)]))
        self.assertFalse(r['a worker run before the cut'] or r['a worker run after the cut'])

    def test_another_nodes_folder_needs_no_start_around_the_cut(self):
        r = self.rows(self.folder([(PIN, BEFORE)], node='aws-east1'))
        self.assertNotIn('a worker run after the cut', r)
        self.assertTrue(all(r.values()), r)

    def test_without_a_record_no_cut_rows_are_made(self):
        r = self.rows(self.folder(self.GOOD), cut=None)
        self.assertNotIn('a worker run after the cut', r)

    def test_a_start_on_other_code_fails(self):
        self.assertFalse(self.rows(self.folder([(PIN, BEFORE), (OTHER, AFTER)]))['every start on the pin'])

    def test_a_start_with_changed_tracked_files_fails(self):
        r = self.rows(self.folder([(PIN, BEFORE), (PIN, AFTER, True)]))
        self.assertFalse(r['every start clean'])
        self.assertTrue(r['every start on the pin'])

    def test_a_start_where_git_could_not_tell_is_not_called_dirty(self):
        d = self.folder([(PIN, BEFORE), (PIN, AFTER, None)])
        self.assertTrue(self.rows(d)['every start clean'])

    def test_run_json_on_other_code_fails(self):
        self.assertFalse(self.rows(self.folder(self.GOOD, run_sha=OTHER))['run.json on the pin'])

    def test_a_missing_run_json_fails(self):
        self.assertFalse(self.rows(self.folder(self.GOOD, run_sha=None))['run.json on the pin'])

    def test_a_resumed_worker_without_a_run_start_counts_as_a_run_after_the_cut(self):
        # what the first real run showed: events under a new run_id, and no run_start for it
        r = self.rows(self.folder([(PIN, BEFORE)], resumed=[AFTER, AFTER]))
        self.assertTrue(all(r.values()), r)

    def test_a_resumed_worker_that_began_before_the_cut_is_not_after_it(self):
        self.assertFalse(self.rows(self.folder([(PIN, BEFORE)], resumed=[BEFORE]))['a worker run after the cut'])

    def test_the_restarted_worker_must_name_the_pin(self):
        r = self.rows(self.folder(self.GOOD, pin_lines=['bbbbbbb']))
        self.assertFalse(r['the restarted worker is on the pin'])
        r = self.rows(self.folder(self.GOOD, pin_lines=[PIN[:7], 'bbbbbbb']))
        self.assertFalse(r['the restarted worker is on the pin'])
        r = self.rows(self.folder(self.GOOD, pin_lines=[]))
        self.assertFalse(r['the restarted worker is on the pin'])

    def test_a_line_torn_by_the_power_cut_is_skipped(self):
        self.assertTrue(all(self.rows(self.folder(self.GOOD, torn=True)).values()))

    def test_no_ledger_at_all_fails(self):
        parent = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(parent, ignore_errors=True))
        d = os.path.join(parent, 'gcs-cent1')
        os.mkdir(d)
        r = self.rows(d)
        self.assertFalse(r['a worker run before the cut'] or r['a worker run after the cut'])
        self.assertFalse(r['every start on the pin'])


class Command(unittest.TestCase):
    """`job.py interrupt` itself: a preview changes nothing, and a refusal exits 2 without touching a machine."""

    def setUp(self):
        import job as cli
        self.cli = cli
        self.runs = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(self.runs, ignore_errors=True))
        env = mock.patch.dict(os.environ, {'TEST_RUNS_DIR': self.runs})
        env.start()
        self.addCleanup(env.stop)
        # the real cluster files of the computer the test runs on must not change which file is used
        empty = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(empty, ignore_errors=True))
        clusters = mock.patch.object(cli.wake.W, 'clusters_dir', lambda: empty)
        clusters.start()
        self.addCleanup(clusters.stop)

    def patched(self):
        """work_of / copies_results as the tests say, and a fleet entry that is not read from docs/fleet.json."""
        real_plan = INT.plan
        return [mock.patch.object(self.cli.J, 'work_of', work_of),
                mock.patch.object(self.cli.J, 'copies_results', copies),
                mock.patch.object(INT, 'plan', lambda *a, **k: real_plan(*a, entry_of=lambda n: dict(ENTRY), **k))]

    def cluster_name(self, files):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(d, ignore_errors=True))
        for f in files:
            open(os.path.join(d, f + '.env'), 'w').close()
        with mock.patch.object(self.cli.wake.W, 'clusters_dir', lambda: d):
            return self.cli.interrupt_cluster_name({'cluster': 'gcp-central', 'node': 'gcs-cent1'})

    def test_the_fleet_file_name_is_used_when_that_file_exists(self):
        self.assertEqual(self.cluster_name(['gcp-central', 'gcs-cent1']), 'gcp-central')

    def test_the_nodes_own_file_is_used_when_only_it_exists(self):
        self.assertEqual(self.cluster_name(['gcs-cent1']), 'gcs-cent1')

    def test_no_file_at_all_keeps_the_fleet_name_so_the_refusal_names_it(self):
        self.assertEqual(self.cluster_name([]), 'gcp-central')

    def run_cmd(self, **kw):
        cli = self.cli
        out, err = io.StringIO(), io.StringIO()
        now = int(__import__('time').time())

        class Store:
            def get(self, jid):
                return job(**kw.get('job', {}))

            def nodes(self):
                return kw.get('nodes', reports(ts=now))

        class A:
            id, how, yes, check, baseline = 'int-1', kw.get('how', 'notice'), kw.get('yes', False), False, None

        called = []
        patches = self.patched() + [mock.patch.object(
            INT, 'execute', lambda *a_, **k_: (called.append((a_, k_)), {'seconds': 7})[1])]
        for pt in patches:
            pt.start()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = cli.interrupt_cmd(Store(), A, now)
        finally:
            for pt in reversed(patches):
                pt.stop()
        return rc, out.getvalue(), err.getvalue(), called

    def test_without_yes_it_only_previews(self):
        rc, out, err, called = self.run_cmd()
        self.assertEqual((rc, called), (0, []))
        self.assertIn('Nothing was done', out)

    def test_a_refusal_exits_2_and_names_the_reason(self):
        rc, out, err, called = self.run_cmd(job={'proof': True}, yes=True)
        self.assertEqual((rc, called), (2, []))
        self.assertIn('proof job', err)

    def test_with_yes_it_runs_the_interruption_and_says_how_to_check(self):
        rc, out, err, called = self.run_cmd(yes=True, how='abrupt')
        self.assertEqual(rc, 0)
        self.assertEqual(len(called), 1)
        args, kw = called[0]
        self.assertEqual((args[0]['node'], args[0]['how'], args[0]['cluster']), ('gcs-cent1', 'abrupt', 'gcp-central'))
        self.assertIs(kw['save'], self.cli.save_interrupt_record)
        self.assertIn('interrupt int-1 --how abrupt --check', out)

    def test_a_job_that_was_already_cut_is_not_cut_again(self):
        self.cli.save_interrupt_record({'job': 'int-1', 'node': 'gcs-cent1', 'how': 'notice', 'at': AT, 'new_boot': 'b'})
        rc, out, err, called = self.run_cmd(yes=True)
        self.assertEqual((rc, called), (2, []))
        self.assertIn('already interrupted once', err)

    def test_a_record_that_was_only_planned_does_not_block_another_try(self):
        self.cli.save_interrupt_record({'job': 'int-1', 'node': 'gcs-cent1', 'how': 'notice', 'at': AT, 'planned': True})
        rc, out, err, called = self.run_cmd(yes=True)
        self.assertEqual((rc, len(called)), (0, 1))

    def test_a_refusal_from_the_run_itself_exits_2(self):
        def refuse(*a, **k):
            raise INT.Refused(['int-1 is stopped now'])
        out, err = io.StringIO(), io.StringIO()
        now = int(__import__('time').time())

        class Store:
            def get(self, jid):
                return job()

            def nodes(self):
                return reports(ts=now)

        class A:
            id, how, yes, check, baseline = 'int-1', 'notice', True, False, None

        patches = self.patched() + [mock.patch.object(INT, 'execute', refuse)]
        for pt in patches:
            pt.start()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = self.cli.interrupt_cmd(Store(), A, now)
        finally:
            for pt in reversed(patches):
                pt.stop()
        self.assertEqual(rc, 2)
        self.assertIn('nothing was done', err.getvalue())

    def test_the_record_is_written_and_read_back_for_the_same_job_and_mode_only(self):
        rec = {'job': 'int-1', 'node': 'gcs-cent1', 'how': 'abrupt', 'at': AT, 'old_boot': 'x'}
        self.cli.save_interrupt_record(rec)
        self.assertEqual(self.cli.load_interrupt_record('int-1', 'abrupt'), rec)
        self.assertIsNone(self.cli.load_interrupt_record('int-1', 'notice'))
        self.assertIsNone(self.cli.load_interrupt_record('int-2', 'abrupt'))
        self.assertTrue(self.cli.interrupt_record_path('int-1').startswith(self.runs))

    def test_a_record_that_is_unreadable_or_incomplete_is_none(self):
        with open(self.cli.interrupt_record_path('int-1'), 'w') as f:
            f.write('{"job": "int-1", "how": "abrupt"')
        self.assertIsNone(self.cli.load_interrupt_record('int-1', 'abrupt'))
        self.cli.save_interrupt_record({'job': 'int-1', 'how': 'abrupt', 'node': 'gcs-cent1'})      # no `at`
        self.assertIsNone(self.cli.load_interrupt_record('int-1', 'abrupt'))


class Check(unittest.TestCase):
    """`job.py interrupt --check`: what it needs, and what it will not call a pass."""

    GOOD = [(PIN, BEFORE), (PIN, AFTER)]
    SUMMARY = {'compared_with_ledger': 6, 'not_compared': ['t11 q3'], 'faults': 0}

    def setUp(self):
        import job as cli
        self.cli = cli
        self.runs = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(self.runs, ignore_errors=True))
        env = mock.patch.dict(os.environ, {'TEST_RUNS_DIR': self.runs})
        env.start()
        self.addCleanup(env.stop)
        self.how = 'abrupt'

    def record(self, **kw):
        rec = {'job': 'int-1', 'node': 'gcs-cent1', 'how': 'abrupt', 'pin': PIN, 'at': AT, 'old_boot': 'a', 'new_boot': 'b'}
        rec.update(kw)
        self.cli.save_interrupt_record(rec)

    def folders(self, starts, node='gcs-cent1'):
        parent = os.path.join(self.runs, 'int-1')
        d = os.path.join(parent, node)
        os.makedirs(d)
        write(d, 'shadow_ledger.jsonl', [start_line(*s) for s in starts])
        write(d, 'run.json', [json.dumps({'git_sha': PIN})])
        write(d, 'worker_excerpt.log', [f'[pin] ready pin={PIN[:7]} checkout=reused'])
        return d

    def check(self, state='done', folders=(), rc=0, summary=None, **kw):
        out, err = io.StringIO(), io.StringIO()
        stdout = json.dumps(self.SUMMARY if summary is None else summary, indent=2) + '\n' + ('PASS' if rc == 0 else 'FAIL') + '\n'
        done = mock.Mock(returncode=rc, stdout=stdout, stderr='')
        with mock.patch.object(self.cli, 'collect', lambda store, j: list(folders)), \
                mock.patch.object(self.cli.subprocess, 'run', return_value=done) as run, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.cli.interrupt_check(None, job(state=state, **kw), self.how)
        return code, out.getvalue(), err.getvalue(), run

    def test_everything_in_order_passes_and_says_how_many_cells_were_compared(self):
        self.record()
        code, out, err, run = self.check(folders=[self.folders(self.GOOD)])
        self.assertEqual(code, 0, out + err)
        self.assertIn('cells compared with the ledger: 6', out)
        self.assertIn('finished but not compared (no ledger row): 1', out)
        self.assertNotIn('--strict', run.call_args[0][0])

    def test_a_checker_note_on_a_pass_is_shown_and_not_a_full_pass(self):
        self.record()
        out_text = json.dumps(self.SUMMARY) + '\nnote: 70 EMPTY survivors in the ledger are not listed by the test\nPASS\n'
        done = mock.Mock(returncode=0, stdout=out_text, stderr='')
        out = io.StringIO()
        with mock.patch.object(self.cli, 'collect', lambda store, j: [self.folders(self.GOOD)]), \
                mock.patch.object(self.cli.subprocess, 'run', return_value=done), contextlib.redirect_stdout(out):
            code = self.cli.interrupt_check(None, job(state='done'), 'abrupt')
        self.assertEqual(code, 1)
        self.assertIn('note: 70 EMPTY survivors', out.getvalue())
        self.assertIn('NOT CONFIRMED', out.getvalue())

    def test_a_record_made_for_another_pin_is_not_used(self):
        self.record(pin=OTHER)
        code, out, err, run = self.check(folders=[self.folders(self.GOOD)])
        self.assertEqual(code, 2)
        self.assertIn('another pin', err)
        run.assert_not_called()

    def test_a_record_that_was_only_planned_is_not_used(self):
        self.record(planned=True)
        code, out, err, run = self.check(folders=[self.folders(self.GOOD)])
        self.assertEqual(code, 2)
        self.assertIn('only planned', err)
        run.assert_not_called()

    def test_a_job_that_is_still_on_is_not_checked(self):
        self.record()
        code, out, err, run = self.check(state='on')
        self.assertEqual(code, 2)
        run.assert_not_called()

    def test_without_a_record_nothing_is_checked(self):
        code, out, err, run = self.check(folders=[self.folders(self.GOOD)])
        self.assertEqual(code, 2)
        self.assertIn('no record', err)
        run.assert_not_called()

    def test_a_record_for_the_other_mode_does_not_count(self):
        self.record(how='notice')
        self.assertEqual(self.check(folders=[self.folders(self.GOOD)])[0], 2)

    def test_two_starts_with_no_cut_between_them_fail(self):
        self.record()
        code, out, err, run = self.check(folders=[self.folders([(PIN, BEFORE), (PIN, '2023-11-14T22:05:00Z')])])
        self.assertEqual(code, 1)
        self.assertIn('FAIL  a worker run after the cut', out)

    def test_a_cut_never_seen_back_fails(self):
        self.record()
        rec = self.cli.load_interrupt_record('int-1', 'abrupt')
        rec.pop('new_boot')
        self.cli.save_interrupt_record(rec)
        code, out, err, run = self.check(folders=[self.folders(self.GOOD)])
        self.assertEqual(code, 1)
        self.assertIn('never seen back', err)

    def test_no_folder_from_the_interrupted_node_fails(self):
        self.record()
        code, out, err, run = self.check(folders=[self.folders(self.GOOD, node='aws-east1')])
        self.assertEqual(code, 1)
        self.assertIn('no run folder from gcs-cent1', out)

    def test_no_folders_at_all_fails(self):
        self.record()
        self.assertEqual(self.check(folders=[])[0], 1)

    def test_zero_cells_compared_is_not_a_pass(self):
        self.record()
        code, out, err, run = self.check(folders=[self.folders(self.GOOD)], summary={'compared_with_ledger': 0, 'not_compared': ['a', 'b']})
        self.assertEqual(code, 1)
        self.assertIn('NOT CHECKED: no cell was compared', out)

    def test_a_failing_answer_check_fails_and_shows_its_output(self):
        self.record()
        code, out, err, run = self.check(folders=[self.folders(self.GOOD)], rc=1)
        self.assertEqual(code, 1)
        self.assertIn('check_test_run.py: FAIL', out)

    def test_abrupt_says_what_it_did_not_check(self):
        self.record()
        self.assertIn('NOT CHECKED: that a cell was taken back only after its old lease', self.check(folders=[self.folders(self.GOOD)])[1])



class Baseline(unittest.TestCase):
    """`--check --baseline <job>`: checker notes a clean run of the same cells on the same pin also prints do not block."""

    CELLS = [['B', 11, 1, 2], ['B', 11, 1, 3]]
    SUMMARY = {'compared_with_ledger': 2, 'not_compared': [], 'faults': 0}
    NOTE = 'note: B11 d1 L3: 326 EMPTY survivors in the ledger are not listed by the test'

    def setUp(self):
        import job as cli
        self.cli = cli
        self.runs = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(self.runs, ignore_errors=True))
        env = mock.patch.dict(os.environ, {'TEST_RUNS_DIR': self.runs})
        env.start()
        self.addCleanup(env.stop)
        self.cli.save_interrupt_record({'job': 'int-1', 'node': 'gcs-cent1', 'how': 'abrupt', 'pin': PIN, 'at': AT,
                                        'old_boot': 'a', 'new_boot': 'b'})
        self.jobs = {'int-1': job(state='done'), 'base-1': job(id='base-1', state='done')}
        self.dirs = {'int-1': [self.folder('int-1', [(PIN, BEFORE), (PIN, AFTER)])],
                     'base-1': [self.folder('base-1', [(PIN, BEFORE)])]}
        self.notes = {'int-1': [self.NOTE], 'base-1': [self.NOTE]}
        self.rc = {'int-1': 0, 'base-1': 0}

    def folder(self, jid, starts, cells=None):
        d = os.path.join(self.runs, jid, 'gcs-cent1')
        os.makedirs(d)
        write(d, 'shadow_ledger.jsonl', [start_line(*s) for s in starts])
        write(d, 'run.json', [json.dumps({'git_sha': PIN, 'cells': self.CELLS if cells is None else cells})])
        write(d, 'worker_excerpt.log', [f'[pin] ready pin={PIN[:7]} checkout=reused'])
        return d

    def run_checker(self, args, **kw):
        jid = 'base-1' if any(os.sep + 'base-1' + os.sep in x for x in args) else 'int-1'
        out = json.dumps(self.SUMMARY) + '\n' + ''.join(n + '\n' for n in self.notes[jid]) + 'PASS\n'
        return mock.Mock(returncode=self.rc[jid], stdout=out, stderr='')

    def check(self, baseline='base-1'):
        store = mock.Mock()
        store.get.side_effect = self.jobs.get
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(self.cli, 'collect', lambda st, j: list(self.dirs[j['id']])), \
                mock.patch.object(self.cli.subprocess, 'run', side_effect=self.run_checker), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.cli.interrupt_check(store, self.jobs['int-1'], 'abrupt', baseline)
        return code, out.getvalue()

    def test_the_same_notes_as_the_clean_run_pass(self):
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn('the 1 notes above are the same as on the clean run base-1', out)
        self.assertNotIn('NOT CONFIRMED', out)

    def test_without_a_baseline_the_notes_still_block(self):
        code, out = self.check(baseline=None)
        self.assertEqual(code, 1)
        self.assertIn('NOT CONFIRMED', out)
        self.assertIn('--baseline', out)

    def test_a_note_only_the_interrupted_run_has_blocks(self):
        self.notes['int-1'] = [self.NOTE, 'note: B11 d1 L2: 2 EMPTY survivors in the ledger are not listed by the test']
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn('only here:     note: B11 d1 L2', out)

    def test_a_note_only_the_clean_run_has_blocks(self):
        self.notes['int-1'] = []
        self.notes['int-1'] = ['note: B11 d1 L3: 325 EMPTY survivors in the ledger are not listed by the test']
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn('only in base-1: ' + self.NOTE, out)

    def test_a_baseline_on_another_pin_does_not_count(self):
        self.jobs['base-1']['pin'] = OTHER
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn('could not be compared with base-1: base-1 ran on another pin', out)

    def test_a_baseline_with_other_cells_does_not_count(self):
        self.dirs['base-1'] = [self.folder('base-2', [(PIN, BEFORE)], cells=self.CELLS[:1])]
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn('covers other cells', out)

    def test_a_baseline_that_was_interrupted_does_not_count(self):
        self.cli.save_interrupt_record({'job': 'base-1', 'node': 'gcs-cent1', 'how': 'notice', 'pin': PIN, 'at': AT,
                                        'old_boot': 'a', 'new_boot': 'b'})
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn('was interrupted itself', out)

    def test_a_baseline_still_on_missing_or_itself_does_not_count(self):
        self.jobs['base-1']['state'] = 'on'
        self.assertIn('base-1 is still on', self.check()[1])
        self.assertIn('no job nope', self.check(baseline='nope')[1])
        self.assertIn('the interrupted job itself', self.check(baseline='int-1')[1])

    def test_a_baseline_the_checker_fails_on_does_not_count(self):
        self.rc['base-1'] = 1
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn('check_test_run.py fails on base-1', out)

    def test_a_failing_answer_check_is_not_rescued_by_a_baseline(self):
        self.rc['int-1'] = 1
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertNotIn('same as on the clean run', out)

    def test_baseline_without_check_is_refused(self):
        import argparse
        store = mock.Mock()
        store.get.return_value = self.jobs['int-1']
        a = argparse.Namespace(id='int-1', how='abrupt', yes=False, check=False, baseline='base-1')
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(self.cli.interrupt_cmd(store, a, 0), 2)
        self.assertIn('only with --check', err.getvalue())



def ev(event, cell, ts, **kw):
    case, t, delta, L = cell
    return json.dumps(dict(event=event, case=case, t=t, delta=delta, L=L, ts_wall=ts, run_id='r', **kw))


A, B = ('A', 11, 1, 4), ('B', 11, 0, 5)
T_BEFORE, T_AFTER = '2023-11-14T22:10:00.000Z', '2023-11-14T22:20:00.000Z'      # AT is 22:13:20 UTC


class Lease(unittest.TestCase):
    """The lease wait after a power cut, from the claim facts worker.py writes (prev_age_sec, lease_ttl, ...)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(self.tmp, ignore_errors=True))
        self.cut = {'node': 'gcs-cent1', 'at': AT}

    def check(self, lines, node='gcs-cent1'):
        d = os.path.join(self.tmp, node)
        os.makedirs(d, exist_ok=True)
        write(d, 'shadow_ledger.jsonl', lines)
        return INT.lease_check(d, self.cut)

    def steal(self, cell, age, **kw):
        facts = dict(claim_kind='steal', prev_host='h', prev_age_sec=age, prev_released=False, prev_same_session=False,
                     lease_ttl=300)
        return ev('task_claim', cell, T_AFTER, **dict(facts, **kw))

    def test_cells_taken_back_after_their_lease_ran_out_pass(self):
        rows, why = self.check([ev('task_claim', A, T_BEFORE), ev('task_claim', B, T_BEFORE),
                                ev('task_held', A, T_AFTER, prev_host='h', prev_age_sec=120, lease_ttl=300),
                                self.steal(A, 305.2), self.steal(B, 325)])
        self.assertIsNone(why)
        self.assertEqual(rows[0][:2], ('cells taken back only after their lease ran out', True))
        self.assertIn('2 cell(s) open at the cut, lease 300 s', rows[0][2])
        self.assertIn('A11.1.4 305.2 s', rows[0][2])
        self.assertIn('1 held report(s)', rows[0][2])

    def test_a_cell_finished_before_the_cut_is_not_open(self):
        rows, why = self.check([ev('task_claim', A, T_BEFORE), ev('task_finish', A, T_BEFORE),
                                ev('task_claim', B, T_BEFORE), self.steal(B, 400)])
        self.assertTrue(rows[0][1])
        self.assertIn('1 cell(s) open', rows[0][2])

    def test_each_way_of_taking_a_cell_too_soon_or_not_at_all_fails(self):
        for after, want in ((self.steal(A, 120), 'inside 300 s'),
                            (self.steal(A, 400, prev_same_session=True), 'same session'),
                            (self.steal(A, None, prev_released=True), 'released'),
                            (ev('task_claim', A, T_AFTER, claim_kind='claim', lease_ttl=300), 'claimed fresh'),
                            (ev('task_held', A, T_AFTER, prev_host='h', prev_age_sec=50, lease_ttl=300),
                             'not claimed again')):
            with self.subTest(want):
                rows, why = self.check([ev('task_claim', A, T_BEFORE), after])
                self.assertIsNone(why)
                self.assertFalse(rows[0][1])
                self.assertIn(want, rows[1][0])

    def check_with_answers(self, lines, answered):
        d = os.path.join(self.tmp, 'gcs-cent1')
        os.makedirs(d, exist_ok=True)
        write(d, 'results.jsonl', [json.dumps(dict(case=c[0], t=c[1], delta=c[2], L=c[3], d=24)) for c in answered])
        return self.check(lines)

    def test_a_cell_answered_at_the_cut_and_never_claimed_again_is_named_not_failed(self):
        # intr-g-4: B11.0.4 finished as the power went; its answer was saved, its task_finish line was not.
        rows, why = self.check_with_answers([ev('task_claim', A, T_BEFORE), ev('task_claim', B, T_BEFORE),
                                             self.steal(A, 344.2)], [B])
        self.assertIsNone(why)
        self.assertEqual(rows[0][:2], ('cells taken back only after their lease ran out', True))
        self.assertEqual(len(rows), 1)
        self.assertIn('1 cell(s) open at the cut', rows[0][2])
        self.assertIn('finished at the cut, answer saved but finish line lost with the power, never claimed again: '
                      'B11.0.5', rows[0][2])

    def test_an_answer_does_not_excuse_a_cell_claimed_too_soon_after_the_cut(self):
        rows, why = self.check_with_answers([ev('task_claim', A, T_BEFORE), self.steal(A, 120)], [A])
        self.assertFalse(rows[0][1])
        self.assertIn('inside 300 s', rows[1][0])

    def test_a_cell_with_no_answer_and_no_claim_after_the_cut_still_fails(self):
        rows, why = self.check_with_answers([ev('task_claim', A, T_BEFORE), ev('task_claim', B, T_BEFORE),
                                             self.steal(A, 400)], [A])
        self.assertFalse(rows[0][1])
        self.assertIn('B11.0.5: not claimed again', rows[1][0])

    def test_only_cells_answered_at_the_cut_cannot_be_told(self):
        rows, why = self.check_with_answers([ev('task_claim', B, T_BEFORE), self.steal(A, 400)], [B])
        self.assertEqual(rows, [])
        self.assertIn('no cell was claimed and unfinished', why)
        self.assertIn('finished at the cut', why)

    def test_a_run_from_before_claim_logging_cannot_be_told(self):
        rows, why = self.check([ev('task_claim', A, T_BEFORE), ev('task_claim', A, T_AFTER, claim_kind='steal')])
        self.assertEqual(rows, [])
        self.assertIn('code from before claim logging', why)

    def test_nothing_open_at_the_cut_cannot_be_told(self):
        rows, why = self.check([ev('task_claim', A, T_BEFORE), ev('task_finish', A, T_BEFORE), self.steal(B, 400)])
        self.assertEqual(rows, [])
        self.assertIn('no cell was claimed and unfinished', why)

    def test_another_nodes_folder_is_not_judged(self):
        self.assertEqual(self.check([ev('task_claim', A, T_BEFORE), self.steal(A, 1)], node='aws-east1'), ([], None))

    def test_the_check_command_prints_the_lease_rows_and_fails_on_a_bad_one(self):
        import job as cli
        runs = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(runs, ignore_errors=True))
        with mock.patch.dict(os.environ, {'TEST_RUNS_DIR': runs}):
            cli.save_interrupt_record({'job': 'int-1', 'node': 'gcs-cent1', 'how': 'abrupt', 'pin': PIN, 'at': AT,
                                       'old_boot': 'a', 'new_boot': 'b'})
            for age, code in ((400, 0), (100, 1)):
                d = os.path.join(runs, f'int-{age}', 'gcs-cent1')
                os.makedirs(d)
                write(d, 'shadow_ledger.jsonl', [start_line(PIN, BEFORE), ev('task_claim', A, T_BEFORE),
                                                 json.dumps({'event': 'x', 'run_id': 'r2', 'ts_wall': T_AFTER}),
                                                 self.steal(A, age)])
                write(d, 'run.json', [json.dumps({'git_sha': PIN})])
                write(d, 'worker_excerpt.log', [f'[pin] ready pin={PIN[:7]} checkout=reused'])
                summary = json.dumps({'compared_with_ledger': 1, 'not_compared': []}) + '\nPASS\n'
                out = io.StringIO()
                with mock.patch.object(cli, 'collect', lambda store, j, d=d: [d]), \
                        mock.patch.object(cli.subprocess, 'run', return_value=mock.Mock(returncode=0, stdout=summary, stderr='')), \
                        contextlib.redirect_stdout(out):
                    got = cli.interrupt_check(None, job(state='done'), 'abrupt')
                self.assertEqual(got, code, out.getvalue())
                self.assertNotIn('NOT CHECKED: that a cell', out.getvalue())
                self.assertIn(('PASS' if code == 0 else 'FAIL') + '  cells taken back only after their lease ran out',
                              out.getvalue())


if __name__ == '__main__':
    unittest.main()
