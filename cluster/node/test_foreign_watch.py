"""Tests for cluster/node/foreign_watch.py: the watch-only run for a program the harness did not start.

Run from the repository top: python3 -m unittest cluster.node.test_foreign_watch

A fake systemctl (a small Python script) and a fake cgroup tree stand in for the machine, so nothing
here needs systemd or root. The fake logs every call, so a test can show that only reading
commands were ever used.
"""
import json
import os
import signal
import sys
import tempfile
import textwrap
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from cluster import run_about  # noqa: E402
from cluster.node import foreign_watch as fw  # noqa: E402

# The description every watch needs before it starts (cluster/run_about.py): no description, no box.
ABOUT = run_about.encode({
    'what': 'A test of the watcher itself: it follows a pretend program and records what the program does.',
    'learn': 'Whether the watcher still reads and reports when a description is given, so that nothing here is skipped.',
    'series': 'This test stands alone, as part of the unit tests.'})

FAKE = textwrap.dedent('''
    import json, os, sys
    state = json.load(open(os.environ["FAKE_STATE"]))
    with open(os.environ["FAKE_LOG"], "a") as f:
        f.write(" ".join(sys.argv[1:]) + "\\n")
    a = sys.argv[1:]
    if a[0] == "list-units":
        for u in state["active"]:
            print(u + " loaded active running  some description")
    elif a[0] == "show" and "ControlGroup" in a:
        print("/system.slice/" + a[-1])
    elif a[0] == "show":
        print("Result=" + state.get("result", "success"))
        print("ExecMainStatus=" + str(state.get("status", 0)))
        print("LoadState=" + state.get("load", "loaded"))
''')


class Fake:
    """A scratch folder with the fake systemctl and a cgroup tree, and helpers to change them."""

    def __init__(self, test):
        self.tmp = tempfile.TemporaryDirectory()
        test.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name
        self.script = os.path.join(self.dir, 'fake_systemctl.py')
        with open(self.script, 'w') as f:
            f.write(FAKE)
        self.state_path = os.path.join(self.dir, 'state.json')
        self.log = os.path.join(self.dir, 'calls.log')
        self.root = os.path.join(self.dir, 'cg')
        os.makedirs(self.root)
        self.state = {'active': []}
        self.save()
        os.environ['FAKE_STATE'], os.environ['FAKE_LOG'] = self.state_path, self.log
        test.addCleanup(lambda: [os.environ.pop(k, None) for k in ('FAKE_STATE', 'FAKE_LOG')])

    def save(self):
        with open(self.state_path, 'w') as f:
            json.dump(self.state, f)

    def systemd(self):
        return fw.Systemd([sys.executable, self.script], self.root)

    def unit(self, name, cpu_usec=0, mem=1 << 30, pids=7, rbytes=0, wbytes=0):
        cg = os.path.join(self.root, 'system.slice', name)
        os.makedirs(cg, exist_ok=True)
        with open(os.path.join(cg, 'cpu.stat'), 'w') as f:
            f.write(f'usage_usec {cpu_usec}\nuser_usec {cpu_usec}\nsystem_usec 0\n')
        with open(os.path.join(cg, 'memory.current'), 'w') as f:
            f.write(f'{mem}\n')
        with open(os.path.join(cg, 'pids.current'), 'w') as f:
            f.write(f'{pids}\n')
        with open(os.path.join(cg, 'io.stat'), 'w') as f:
            f.write(f'8:0 rbytes={rbytes} wbytes={wbytes} rios=1 wios=1\n')

    def calls(self):
        try:
            with open(self.log) as f:
                return [ln.split() for ln in f.read().splitlines()]
        except OSError:
            return []


class Pattern(unittest.TestCase):
    def test_a_unit_name_pattern_is_accepted(self):
        for p in ('p1kit-runner@*.service', 'lean-build.service', 'job@a?c.service', 'x:y_z.service'):
            fw.check_pattern(p)

    def test_anything_else_is_refused(self):
        for p in ('', 'p1kit-runner', '*.service', '?x.service', 'a b.service', 'a;rm.service', 'a/b.service',
                  '$(x).service', 'a\\x2db.service', '.service', '-x.service'):
            with self.assertRaises(fw.Refused, msg=p):
                fw.check_pattern(p)

    def test_the_nodes_own_units_are_refused(self):
        for p in ('pisot-node.service', 'pisot*.service', 'pisot-n?de.service'):
            with self.assertRaises(fw.Refused, msg=p):
                fw.check_pattern(p)


class Reading(unittest.TestCase):
    def test_the_last_ratio_in_the_end_of_the_log(self):
        with tempfile.NamedTemporaryFile('w', delete=False, suffix='.log') as f:
            f.write('x' * 100000 + '\n[7585/7624] Building a\n[7586/7624] Building b\n')
        self.addCleanup(os.unlink, f.name)
        self.assertEqual(fw.read_ratio(f.name), (7586, 7624))

    def test_no_ratio_or_no_file_is_none(self):
        self.assertIsNone(fw.read_ratio('/nonexistent/x.log'))
        with tempfile.NamedTemporaryFile('w', delete=False) as f:
            f.write('nothing here [a/b] and [9/3]\n')
        self.addCleanup(os.unlink, f.name)
        self.assertIsNone(fw.read_ratio(f.name))   # done above total is not a ratio

    def test_units_are_found_by_pattern_and_measured(self):
        fake = Fake(self)
        fake.state['active'] = ['p1kit-runner@a.service', 'other.service', 'p1kit-runner@b.service']
        fake.save()
        fake.unit('p1kit-runner@a.service', cpu_usec=5_000_000, mem=2 << 30, pids=3, rbytes=10, wbytes=20)
        fake.unit('p1kit-runner@b.service', cpu_usec=1_000_000, mem=1 << 30, pids=4, rbytes=1, wbytes=2)
        sd = fake.systemd()
        units = sd.active('p1kit-runner@*.service')
        self.assertEqual(units, ['p1kit-runner@a.service', 'p1kit-runner@b.service'])   # 'other' is not matched
        m = fw.sample_units(sd, units)
        self.assertEqual((m['cpu_usec'], m['mem'], m['pids'], m['rbytes'], m['wbytes']),
                         (6_000_000, 3 << 30, 7, 11, 22))

    def test_a_missing_cgroup_gives_none_not_zero(self):
        fake = Fake(self)
        m = fw.sample_units(fake.systemd(), ['ghost.service'])
        self.assertTrue(all(v is None for v in m.values()), m)

    def test_only_reading_commands_are_used(self):
        fake = Fake(self)
        fake.state['active'] = ['a.service']
        fake.save()
        fake.unit('a.service')
        sd = fake.systemd()
        sd.active('a.service')
        sd.cgroup('a.service')
        sd.result('a.service')
        verbs = {c[0] for c in fake.calls()}
        self.assertEqual(verbs, {'list-units', 'show'})


class Estimate(unittest.TestCase):
    def feed(self, pairs, total=100):
        p = fw.Progress()
        for t, d in pairs:
            p.add(t, d, total)
        return p

    def test_a_steady_climb_gives_an_estimate(self):
        p = self.feed([(0, 10), (300, 20), (600, 30), (900, 40), (1200, 50)])
        self.assertEqual(p.eta(1200), 1500)          # 10 per 300 s, 50 left

    def test_too_short_or_too_few_steps_gives_none(self):
        self.assertIsNone(self.feed([(0, 10), (100, 20), (200, 30), (300, 40)]).eta(300))   # under 10 min
        self.assertIsNone(self.feed([(0, 10), (400, 20), (800, 30)]).eta(800))               # too few steps

    def test_an_uneven_pace_gives_none(self):
        p = self.feed([(0, 1), (100, 2), (200, 3), (300, 4), (1200, 5), (2100, 6)])
        self.assertIsNone(p.eta(2100))

    def test_finished_or_a_new_total_resets(self):
        self.assertIsNone(self.feed([(0, 90), (300, 95), (600, 100), (900, 100)], total=100).eta(900))
        p = fw.Progress()
        p.add(0, 5, 10)
        p.add(10, 1, 20)
        self.assertEqual(p.points, [(10, 1)])


class Watching(unittest.TestCase):
    """The whole loop, with the clock and the machine scripted."""

    def run_watch(self, fake, script, env=None, tick=0.0):
        """script: a list of states, one per tick: {'active': [...], 'cpu': usec, ...}. The watch ends
        when it decides to; if the script runs out the last state repeats."""
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        e = {'PISOT_TEST_FOREIGN': 'p1kit-runner@*.service', 'PISOT_TEST_FOREIGN_GAP': '120',
             'PISOT_TEST_RUN_ID': 'watch-t', 'PISOT_TEST_KIND': 'watch', 'PISOT_TEST_BY': 'tester',
             run_about.ENV: ABOUT}
        e.update(env or {})
        sd = fake.systemd()
        run = fw.Run(type('A', (), {'run_dir': d.name, 'tick': tick})(), e, sd)
        clock = {'t': 1_000_000.0, 'i': 0}
        step = script[0]

        def now():
            return clock['t']

        def sleep(sec):
            clock['t'] += 30.0
            clock['i'] += 1
        real_time_mod = fw.time
        # Replace fw.time as a module attribute rather than mutating global time.sleep,
        # which subprocess.run() also calls while waiting for the fake systemctl child.
        fw.time = type('T', (), {'time': staticmethod(now), 'sleep': staticmethod(sleep)})()
        orig_active = sd.active

        def active(pattern):
            nonlocal step
            step = script[min(clock['i'], len(script) - 1)]
            fake.state['active'] = step.get('active', [])
            fake.save()
            for u in step.get('active', []):
                fake.unit(u, cpu_usec=step.get('cpu', 0), mem=step.get('mem', 1 << 30), wbytes=step.get('w', 0))
            if 'result' in step:
                fake.state['result'], fake.state['status'] = step['result']
                fake.save()
            if step.get('stop'):
                run.stop = signal.SIGTERM
            return orig_active(pattern)
        sd.active = active
        try:
            rc = run.main()
        finally:
            fw.time = real_time_mod
        return rc, d.name

    def stages(self, d):
        with open(os.path.join(d, 'stages.json')) as f:
            return json.load(f)

    def test_a_program_that_runs_then_ends(self):
        fake = Fake(self)
        u = ['p1kit-runner@x.service']
        script = [{'active': []},
                  {'active': u, 'cpu': 0}, {'active': u, 'cpu': 600_000_000, 'w': 3_000_000},
                  {'active': u, 'cpu': 1_200_000_000, 'w': 9_000_000, 'result': ('success', 0)},
                  {'active': []}]
        rc, d = self.run_watch(fake, script)
        self.assertEqual(rc, 0)
        s = self.stages(d)
        self.assertEqual((s['work'], s['result'], s['unit_result'], s['exit_status']), ('foreign', 'ended', 'success', 0))
        self.assertAlmostEqual(s['peak_cores'], 20.0, places=1)       # 600 core-seconds in 30 s
        self.assertGreaterEqual(s['cpu_sec'], 1200)
        self.assertEqual(s['units'], 0)
        with open(os.path.join(d, 'run.json')) as f:
            run = json.load(f)
        self.assertEqual((run['work'], run['cells'], run['kind'], run['by']), ('foreign', [], 'watch', 'tester'))

    def test_the_status_feed_gets_no_unit_names(self):
        fake = Fake(self)
        u = ['p1kit-runner@secret-name.service']
        rc, d = self.run_watch(fake, [{'active': u, 'cpu': 1}, {'active': []}])
        self.assertEqual(rc, 0)
        with open(os.path.join(d, 'run.json')) as f:
            run_json = f.read()
        self.assertNotIn('secret-name', json.dumps(self.stages(d)) + run_json)
        self.assertNotIn('p1kit', json.dumps(self.stages(d)))
        with open(os.path.join(d, 'watch.json')) as f:
            watch = json.load(f)
        self.assertEqual(watch['pattern'], 'p1kit-runner@*.service')    # the report has it

    def test_a_gap_shorter_than_the_limit_is_not_the_end(self):
        fake = Fake(self)
        u = ['p1kit-runner@x.service']
        script = [{'active': u, 'cpu': 1}, {'active': []}, {'active': []}, {'active': u, 'cpu': 2}, {'active': []}]
        rc, d = self.run_watch(fake, script)
        self.assertEqual(rc, 0)
        # Two empty ticks (60 s) are under the 120 s gap, so the unit coming back was the same watch.
        self.assertGreaterEqual(self.stages(d)['ticks'], 5)

    def test_a_failed_unit_is_reported_as_failed(self):
        fake = Fake(self)
        u = ['p1kit-runner@x.service']
        rc, d = self.run_watch(fake, [{'active': u, 'cpu': 1, 'result': ('exit-code', 3)}, {'active': []}])
        s = self.stages(d)
        self.assertEqual((s['result'], s['unit_result'], s['exit_status']), ('ended', 'exit-code', 3))

    def test_an_unloaded_unit_means_result_unknown(self):
        fake = Fake(self)
        u = ['p1kit-runner@x.service']
        fake.state['load'] = 'not-found'
        fake.save()
        rc, d = self.run_watch(fake, [{'active': u, 'cpu': 1}, {'active': []}])
        s = self.stages(d)
        self.assertEqual(s['result'], 'ended')
        self.assertNotIn('unit_result', s)       # nothing is guessed

    def test_nothing_ever_starting_ends_the_watch_as_never(self):
        fake = Fake(self)
        rc, d = self.run_watch(fake, [{'active': []}], env={'PISOT_TEST_FOREIGN_WAIT': '60'})
        self.assertEqual(rc, 0)
        self.assertEqual(self.stages(d)['result'], 'never')

    def test_stopping_the_watch_leaves_the_program_and_returns_75(self):
        fake = Fake(self)
        u = ['p1kit-runner@x.service']
        rc, d = self.run_watch(fake, [{'active': u, 'cpu': 1}, {'active': u, 'cpu': 2, 'stop': True}])
        self.assertEqual(rc, 75)
        self.assertEqual(self.stages(d)['result'], 'stopped')
        self.assertEqual({c[0] for c in fake.calls()}, {'list-units', 'show'})   # nothing was stopped or signalled

    def test_progress_from_the_log_is_in_stages(self):
        fake = Fake(self)
        logf = os.path.join(fake.dir, 'p.log')
        with open(logf, 'w') as f:
            f.write('[40/100] x\n')
        u = ['p1kit-runner@x.service']
        rc, d = self.run_watch(fake, [{'active': u, 'cpu': 1}, {'active': []}], env={'PISOT_TEST_FOREIGN_LOG': logf})
        s = self.stages(d)
        self.assertEqual((s['done'], s['total']), (40, 100))
        self.assertNotIn('eta_sec', s)           # one reading is not a pace

    def test_bad_settings_return_2_and_write_nothing(self):
        fake = Fake(self)
        for env in ({'PISOT_TEST_FOREIGN': 'pisot-node.service'}, {'PISOT_TEST_FOREIGN': ''},
                    {'PISOT_TEST_FOREIGN_GAP': 'abc'}, {'PISOT_TEST_FOREIGN_LOG': 'relative.log'},
                    {'PISOT_TEST_FOREIGN_LOG': '/a/../b.log'}):
            rc, d = self.run_watch(fake, [{'active': []}], env=env)
            self.assertEqual(rc, 2, env)
            self.assertFalse(os.path.exists(os.path.join(d, 'stages.json')), env)


if __name__ == '__main__':
    unittest.main()
