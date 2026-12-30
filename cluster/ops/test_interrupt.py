"""Tests for `job.py interrupt` (cluster/ops/interrupt.py). Everything that touches the world is a fake:
no cloud command runs, no machine is touched, no bucket is read."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE)))
import interrupt as INT  # noqa: E402

NOW = 1_800_000_000
FRESH = 900
PIN = 'a' * 40
OTHER = 'b' * 40
URI = 's3://bucket/queue/up/gcs-cent1.json'

ENTRY = {'name': 'gcs-cent1', 'provider': 'gcp', 'spot': True, 'takes_jobs': True, 'cluster_file': 'gcp-central'}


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

    def test_the_fleet_file_names_a_google_spot_node_this_accepts(self):
        e = INT.fleet_entry('gcs-cent1')
        self.assertIsNotNone(e)
        self.assertTrue(e['spot'] and e['provider'] == 'gcp' and e['cluster_file'])

    def test_the_fleet_entry_of_an_unknown_node_or_file_is_none(self):
        self.assertIsNone(INT.fleet_entry('no-such-node'))
        self.assertIsNone(INT.fleet_entry('x', path=os.path.join(HERE, 'no-such-file.json')))


class Preview(unittest.TestCase):
    def test_it_says_nothing_was_done(self):
        for how in INT.HOWS:
            t = INT.preview(make_plan(how))
            self.assertIn('Nothing was done. Add --yes', t)
            self.assertIn('gcs-cent1', t)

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

    def __init__(self, boots, states=(), cloud_rc=0, up_uri=URI, start_ok=True, per_read=None):
        self.boots = list(boots)            # what each read of the up file returns, the last one repeating
        self.states = list(states)          # what each node_state returns
        self.cloud_rc, self.up_uri, self.start_ok = cloud_rc, up_uri, start_ok
        self.calls, self.started, self.clock = [], 0, Clock()

    def ops(self, cluster, script, timeout=180):
        self.calls.append((cluster, script))
        if script == 'node_up_uri':
            return (0, self.up_uri + '\n') if self.up_uri else (1, '')
        if script.startswith('node_interrupt'):
            return self.cloud_rc, ''
        if script == 'node_state':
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

    def run(self, how='notice', wait_sec=600):
        return INT.execute(make_plan(how), self.ops, self.read, self.start_node, clock=self.clock,
                           sleep=self.clock.sleep, say=lambda *_: None, wait_sec=wait_sec, poll_sec=10)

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


def write(folder, name, lines):
    with open(os.path.join(folder, name), 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')


def start_line(sha):
    return json.dumps({'event': 'run_start', 'ts_wall': 1, 'git_sha': sha})


class Folder(unittest.TestCase):
    def folder(self, starts, run_sha=PIN, torn=False):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(d, ignore_errors=True))
        lines = [start_line(s) for s in starts] + [json.dumps({'event': 'cell_done'})]
        if torn:
            lines.append('{"event": "run_st')
        write(d, 'shadow_ledger.jsonl', lines)
        if run_sha is not None:
            write(d, 'run.json', [json.dumps({'git_sha': run_sha})])
        return d

    def rows(self, d):
        return {n: ok for n, ok, _ in INT.check_folder(d, PIN)}

    def test_two_starts_on_the_pin_pass(self):
        self.assertTrue(all(self.rows(self.folder([PIN, PIN])).values()))

    def test_one_start_fails(self):
        r = self.rows(self.folder([PIN]))
        self.assertFalse(r['two or more starts'])
        self.assertTrue(r['every start on the pin'])

    def test_a_start_on_other_code_fails(self):
        self.assertFalse(self.rows(self.folder([PIN, OTHER]))['every start on the pin'])

    def test_run_json_on_other_code_fails(self):
        self.assertFalse(self.rows(self.folder([PIN, PIN], run_sha=OTHER))['run.json on the pin'])

    def test_a_missing_run_json_fails(self):
        self.assertFalse(self.rows(self.folder([PIN, PIN], run_sha=None))['run.json on the pin'])

    def test_a_line_torn_by_the_power_cut_is_skipped(self):
        self.assertTrue(all(self.rows(self.folder([PIN, PIN], torn=True)).values()))

    def test_no_ledger_at_all_fails(self):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(d, ignore_errors=True))
        r = self.rows(d)
        self.assertFalse(r['two or more starts'])
        self.assertFalse(r['every start on the pin'])


class Command(unittest.TestCase):
    """`job.py interrupt` itself: a preview changes nothing, and a refusal exits 2 without touching a machine."""

    def run_cmd(self, **kw):
        import job as cli
        out, err = io.StringIO(), io.StringIO()

        class Store:
            def get(self, jid):
                return job(**kw.get('job', {}))

            def nodes(self):
                return kw.get('nodes', reports(ts=int(__import__('time').time())))

        class A:
            id, how, yes, check = 'int-1', kw.get('how', 'notice'), kw.get('yes', False), False

        called = []
        real = INT.execute
        INT.execute = lambda *a_, **k_: (called.append(1), {'seconds': 7})[1]
        real_w, real_c = cli.J.work_of, cli.J.copies_results
        cli.J.work_of, cli.J.copies_results = work_of, copies
        real_fe = INT.fleet_entry
        INT.fleet_entry = lambda n, path=None: dict(ENTRY)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = cli.interrupt_cmd(Store(), A, int(__import__('time').time()))
        finally:
            INT.execute, cli.J.work_of, cli.J.copies_results, INT.fleet_entry = real, real_w, real_c, real_fe
        return rc, out.getvalue(), err.getvalue(), called

    def test_without_yes_it_only_previews(self):
        rc, out, err, called = self.run_cmd()
        self.assertEqual((rc, called), (0, []))
        self.assertIn('Nothing was done', out)

    def test_a_refusal_exits_2_and_names_the_reason(self):
        rc, out, err, called = self.run_cmd(job={'proof': True}, yes=True)
        self.assertEqual((rc, called), (2, []))
        self.assertIn('proof job', err)

    def test_with_yes_it_runs_the_interruption(self):
        rc, out, err, called = self.run_cmd(yes=True)
        self.assertEqual(called, [1])


if __name__ == '__main__':
    unittest.main()
