"""CPU used outside the node's own service (muse-resume/pipeline/unmanaged_activity.py).

A program somebody started by hand is invisible to the harness, so a node busy with it showed
as idle on the dashboard. The meter compares the whole machine's CPU time with its own
service's, from fake /proc/stat and cgroup files here, so nothing real is read.

Run: python3 -m unittest analysis.test_unmanaged_activity -v
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'muse-resume', 'pipeline'))
import unmanaged_activity as U  # noqa: E402

HZ = 100   # ticks per second in the fake /proc/stat


class Kernel:
    """Fake /proc/stat, /proc/self/cgroup and one service cgroup, advanced by hand."""

    def __init__(self, unit='/system.slice/pisot-node.service'):
        self.dir = tempfile.mkdtemp()
        self.stat = os.path.join(self.dir, 'stat')
        self.selfcg = os.path.join(self.dir, 'self_cgroup')
        self.root = os.path.join(self.dir, 'cgroup')
        self.host = dict(user=0, nice=0, system=0, idle=0, iowait=0, irq=0, softirq=0, steal=0)
        self.own_usec = 0
        self.unit = unit
        os.makedirs(self.cg_dir(unit), exist_ok=True)
        with open(self.selfcg, 'w') as f:
            f.write(f'0::{unit}\n')
        self.write()

    def cg_dir(self, unit=None):
        return os.path.join(self.root, (unit or self.unit).strip('/'))

    def write(self):
        h = self.host
        with open(self.stat, 'w') as f:
            f.write('cpu  %d %d %d %d %d %d %d %d 0 0\n' % (
                h['user'], h['nice'], h['system'], h['idle'], h['iowait'], h['irq'],
                h['softirq'], h['steal']))
        with open(os.path.join(self.cg_dir(), 'cpu.stat'), 'w') as f:
            f.write(f'usage_usec {int(self.own_usec)}\nuser_usec 0\nsystem_usec 0\n')

    def run(self, seconds, harness_cores=0.0, other_cores=0.0, steal_cores=0.0):
        """Let `seconds` pass with this much CPU used by the harness, by something else, stolen."""
        self.host['user'] += int((harness_cores + other_cores) * seconds * HZ)
        self.host['steal'] += int(steal_cores * seconds * HZ)
        self.own_usec += harness_cores * seconds * 1e6
        self.write()

    def meter(self, vcpus=12, **kw):
        return U.Meter(vcpus, stat=self.stat, self_cgroup=self.selfcg, root=self.root,
                       override='', clk_tck=HZ, **kw)

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def drive(k, m, seconds, step=5, **cores):
    """Run `seconds` in `step` ticks, sampling at each; returns the last report."""
    r = None
    for _ in range(int(seconds / step)):
        k.run(step, **cores)
        drive.now += step
        r = m.sample(drive.now)
    return r


class MeterTest(unittest.TestCase):
    def setUp(self):
        self.k = Kernel()
        self.addCleanup(self.k.close)
        drive.now = 1_000_000.0
        self.m = self.k.meter()
        self.m.sample(drive.now)

    def test_no_verdict_before_a_minute_of_history(self):
        r = drive(self.k, self.m, 30, other_cores=8)
        self.assertEqual((r['state'], r['cores']), ('unknown', None))

    def test_a_program_outside_the_service_is_busy(self):
        r = drive(self.k, self.m, 150, harness_cores=1, other_cores=11)
        self.assertEqual(r['state'], 'busy')
        self.assertAlmostEqual(r['cores'], 11.0, delta=0.3)
        self.assertEqual(r['flips'], 1)
        self.assertIsNotNone(r['since_ts'])

    def test_the_harness_alone_is_never_unmanaged(self):
        r = drive(self.k, self.m, 600, harness_cores=12)
        self.assertEqual(r['state'], 'none')
        self.assertLess(r['cores'], 0.1)

    def test_steal_from_a_neighbour_is_not_our_activity(self):
        r = drive(self.k, self.m, 300, harness_cores=2, steal_cores=6)
        self.assertEqual(r['state'], 'none')

    def test_idle_time_and_iowait_do_not_count(self):
        self.k.host['idle'] += 10_000
        self.k.host['iowait'] += 5_000
        self.k.write()
        r = drive(self.k, self.m, 300)
        self.assertEqual(r['state'], 'none')

    def test_small_housekeeping_stays_below_the_threshold(self):
        # 12 cores: it takes 1 core to count. A tenth of a core does not.
        r = drive(self.k, self.m, 300, other_cores=0.1)
        self.assertEqual(r['state'], 'none')

    def test_the_threshold_grows_with_the_machine(self):
        big = self.k.meter(vcpus=64)           # 5% of 64 cores = 3.2
        t = drive.now
        for _ in range(60):
            self.k.run(5, other_cores=2)
            t += 5
            r = big.sample(t)
        self.assertEqual(r['state'], 'none')
        self.assertAlmostEqual(big.on_cores, 3.2)

    def test_a_short_dip_does_not_end_it_but_a_long_stop_does(self):
        drive(self.k, self.m, 150, other_cores=8)
        r = drive(self.k, self.m, 60)          # one minute of nothing
        self.assertEqual(r['state'], 'busy')
        self.assertEqual(r['flips'], 1)
        r = drive(self.k, self.m, 400)         # long enough for the 5-minute mean to fall
        self.assertEqual(r['state'], 'none')
        self.assertEqual(r['flips'], 2)
        self.assertIsNone(r['since_ts'])

    def test_it_does_not_flap_on_a_program_that_pauses(self):
        flips = set()
        for _ in range(6):
            drive(self.k, self.m, 120, other_cores=8)
            r = drive(self.k, self.m, 30)
            flips.add(r['flips'])
        self.assertEqual(flips, {1})

    def test_a_restarted_service_resets_the_count_without_a_false_burst(self):
        drive(self.k, self.m, 150, harness_cores=4)
        self.k.own_usec = 0                    # the service restarted: its counter began again
        self.k.write()
        r = drive(self.k, self.m, 150, harness_cores=4)
        self.assertEqual(r['state'], 'none')

    def test_never_negative(self):
        # the service's counter can run a tick ahead of /proc/stat
        self.k.own_usec += 3e6
        self.k.write()
        r = drive(self.k, self.m, 120)
        self.assertGreaterEqual(r['cores'], 0.0)


class Unknown(unittest.TestCase):
    def setUp(self):
        drive.now = 2_000_000.0

    def run_unmanaged(self, k, **kw):
        m = k.meter(**kw)
        for _ in range(40):
            k.run(5, other_cores=8)
            drive.now += 5
            r = m.sample(drive.now)
        return r

    def test_not_a_pisot_service_is_unknown_not_a_guess(self):
        for unit in ('/user.slice/user-1000.slice/session-3.scope', '/system.slice/ssh.service',
                     '/user.slice/user-1000.slice/user@1000.service', '/'):
            k = Kernel(unit)
            self.addCleanup(k.close)
            self.assertEqual(self.run_unmanaged(k)['state'], 'unknown', unit)

    def test_a_user_level_node_service_is_recognised(self):
        k = Kernel('/user.slice/user-1000.slice/user@1000.service/app.slice/pisot-node.user.service')
        self.addCleanup(k.close)
        self.assertEqual(self.run_unmanaged(k)['state'], 'busy')

    def test_the_cgroup_can_be_named_in_the_settings(self):
        k = Kernel('/system.slice/other.service')
        self.addCleanup(k.close)
        m = U.Meter(12, stat=k.stat, self_cgroup=k.selfcg, root=k.root,
                    override='/system.slice/other.service', clk_tck=HZ)
        for _ in range(40):
            k.run(5, other_cores=8)
            drive.now += 5
            r = m.sample(drive.now)
        self.assertEqual(r['state'], 'busy')

    def test_no_cgroup_v2_or_no_proc_is_unknown(self):
        k = Kernel()
        self.addCleanup(k.close)
        with open(k.selfcg, 'w') as f:
            f.write('12:cpu,cpuacct:/system.slice/pisot-node.service\n')   # cgroup v1
        self.assertEqual(self.run_unmanaged(k)['state'], 'unknown')
        k2 = Kernel()
        self.addCleanup(k2.close)
        m = U.Meter(12, stat=os.path.join(k2.dir, 'no-such-proc-stat'), self_cgroup=k2.selfcg,
                    root=k2.root, override='', clk_tck=HZ)       # nothing to read there
        for _ in range(40):
            k2.run(5, other_cores=8)
            drive.now += 5
            r = m.sample(drive.now)
        self.assertEqual(r['state'], 'unknown')

    def test_the_report_names_nothing(self):
        # the feed is public: no unit names, paths or commands
        k = Kernel()
        self.addCleanup(k.close)
        text = json.dumps(self.run_unmanaged(k))
        self.assertEqual(set(json.loads(text)), {'state', 'cores', 'since_ts', 'flips'})
        for word in ('pisot-node', 'service', '/', 'system.slice'):
            self.assertNotIn(word, text)


class Wiring(unittest.TestCase):
    """watch_status publishes it, and the pulse carries it."""

    def test_the_feed_publishes_the_field_in_the_full_file_and_the_pulse(self):
        with open(os.path.join(os.path.dirname(HERE), 'muse-resume', 'pipeline',
                               'watch_status.py'), encoding='utf-8') as f:
            src = f.read()
        self.assertIn("'unmanaged': unmanaged,", src)
        pulse = src[src.index('PULSE_FIELDS = ('):src.index('PULSE_RECENT')]
        self.assertIn("'unmanaged'", pulse)
        self.assertIn('unmanaged_meter.sample(now)', src)


if __name__ == '__main__':
    unittest.main()
