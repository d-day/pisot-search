"""The grace commitment: a node never powers itself off sooner than
PISOT_IDLE_GRACE_SEC (45 seconds by default) after it runs out of work (cluster/node/README.md,
"Running out of work").

Only three things end it early: the budget cap, PISOT_IDLE_GRACE_SEC=0, and a Spot reclaim.
This test lists every place in the node code that powers the machine off (poweroff, shutdown, halt,
reboot, with or without sudo or a path). A new one fails here,
so whoever adds it must route it through `power_off_after_grace` or make it a budget stop,
and then say so in the allow-list below.

Run: python3 -m unittest cluster.node.test_grace_commitment -v
"""
import ast
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CLUSTER = os.path.dirname(HERE)

# Code that can run on a node. Tests, docs and the ops scripts on the laptop are not listed.
def node_code():
    found = []
    for folder in (HERE, CLUSTER):
        for name in sorted(os.listdir(folder)):
            path = os.path.join(folder, name)
            if os.path.isfile(path) and name.endswith(('.sh', '.py')) and not name.startswith('test_'):
                found.append(path)
    return found


# Any way to stop the machine: poweroff, shutdown, halt or reboot, as a command, with or without
# sudo and a path, or as a list element of a subprocess call, or `systemctl poweroff`. Comments,
# docstrings, messages and names such as idle_poweroff are not calls.
VERB = r'(?:poweroff|shutdown|halt|reboot)'
SH_CALL = re.compile(r'(?:^|[;&|(`]|\s)(?:sudo\s+(?:-\S+\s+)*)?(?:/(?:usr/)?s?bin/)?' + VERB + r'(?:\s|;|$|\))'
                     r'|systemctl\s+' + VERB + r'\b')
PY_ELEMENT = re.compile(r'^(?:sudo\s+(?:-\S+\s+)*)?(?:/(?:usr/)?s?bin/)?(?:systemctl\s+)?' + VERB + r'(?:\s.*)?$')

# (file, why it is allowed). Each file's count must match exactly.
ALLOWED = {
    'run.sh': (2, 'power_off_after_grace (after wind_down.py), and the budget-cap stop'),
    'gcp_budget_guard.py': (2, 'the budget cap, and the idle backstop set at grace + 10 minutes'),
    'bootstrap.sh': (1, 'the sudoers line that lets the node user power off; it runs nothing'),
}


def sh_hits(path):
    with open(path, encoding='utf-8') as f:
        return [(n, line.rstrip('\n')) for n, line in enumerate(f, 1)
                if not line.lstrip().startswith('#') and SH_CALL.search(line)]


def py_hits(path):
    with open(path, encoding='utf-8') as f:
        tree = ast.parse(f.read())
    docstrings = {id(n.value) for n in ast.walk(tree)
                  if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
    return [(n.lineno, n.value) for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings
            and PY_ELEMENT.search(n.value.strip())]


def poweroff_calls(path):
    return sh_hits(path) if path.endswith('.sh') else py_hits(path)


class GraceCommitment(unittest.TestCase):

    def test_every_poweroff_site_is_known(self):
        found = {os.path.basename(p): poweroff_calls(p) for p in node_code()}
        found = {name: hits for name, hits in found.items() if hits}
        unknown = sorted(set(found) - set(ALLOWED))
        self.assertEqual(
            unknown, [],
            f'new poweroff in {unknown}: a node must stay up PISOT_IDLE_GRACE_SEC seconds after it '
            'runs out of work. Use power_off_after_grace in run.sh, or make it a budget-cap stop, '
            'and add it to ALLOWED in this test with the reason.')
        for name, (want, why) in ALLOWED.items():
            got = len(found.get(name, []))
            self.assertEqual(
                got, want,
                f'{name}: expected {want} poweroff call(s) ({why}), found {got}: {found.get(name)}')

    def test_run_sh_poweroffs_are_the_grace_path_and_the_cap(self):
        """The first poweroff in run.sh is inside power_off_after_grace, after the wait; the
        second is the budget-cap branch, which tests BUDGET_HIT first."""
        path = os.path.join(HERE, 'run.sh')
        with open(path, encoding='utf-8') as f:
            text = f.read().split('\n')
        hits = [n for n, _ in poweroff_calls(path)]
        start = next(i for i, l in enumerate(text, 1) if l.startswith('power_off_after_grace()'))
        end = next(i for i in range(start, len(text)) if text[i - 1] == '}')
        self.assertTrue(start < hits[0] < end, 'first poweroff is not inside power_off_after_grace')
        wait = next(i for i in range(start, end) if 'wind_down.py' in text[i - 1])
        self.assertLess(wait, hits[0], 'poweroff comes before wind_down.py in power_off_after_grace')
        window = '\n'.join(text[hits[1] - 8:hits[1]])
        self.assertIn('BUDGET_HIT', window, 'second poweroff is not the budget-cap branch')

    def test_the_scan_sees_every_way_to_power_off(self):
        """The scan itself: each of these must count, and ordinary words and names must not."""
        for line in ('sudo poweroff', 'sleep 5; sudo poweroff; exit 75', 'sudo systemctl poweroff',
                     'sudo shutdown -h now', 'sudo /usr/sbin/poweroff', 'sudo -n poweroff',
                     'systemctl reboot', '  halt', 'if x; then poweroff; fi'):
            self.assertTrue(SH_CALL.search(line), line)
        for line in ('log "powering off ($1)"', 'idle_poweroff=1', 'PISOT_POWEROFF_WHEN_IDLE=1', 'shutting_down && off_notice',
                     'echo the machine shut down', 'off_notice "machine shut down"'):
            self.assertFalse(SH_CALL.search(line), line)
        tree = ast.parse("import subprocess\n"
                         "subprocess.run(['sudo', 'poweroff'])\n"
                         'subprocess.run(["sudo", "poweroff"])\n'
                         "subprocess.run(['sudo', 'shutdown', '-h', 'now'])\n"
                         "subprocess.run(['systemctl', 'poweroff'])\n"
                         "os.system('sudo systemctl poweroff')\n"
                         "d = {'idle_poweroff': 1}\n"
                         "msg = 'powered off'\n")
        seen = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                and PY_ELEMENT.search(n.value.strip())]
        self.assertEqual(sorted(seen), ['poweroff', 'poweroff', 'poweroff', 'shutdown', 'sudo systemctl poweroff'])

    def test_idle_backstop_fires_after_the_grace_period(self):
        """The guard's idle poweroff must not undercut the grace period."""
        path = os.path.join(HERE, 'run.sh')
        with open(path, encoding='utf-8') as f:
            text = f.read()
        # GRACE is in seconds, the guard's idle limit in minutes: the limit is the grace period rounded down, plus a margin.
        self.assertRegex(text, r'IDLE=\$\(\(GRACE / 60 \+ \d+\)\)')
        extra = int(re.search(r'IDLE=\$\(\(GRACE / 60 \+ (\d+)\)\)', text).group(1))
        self.assertGreater(extra, 0)

    def test_default_grace_is_45_seconds_everywhere(self):
        """One number, in code and in the example config."""
        checks = [
            (os.path.join(HERE, 'run.sh'), r'GRACE="\$\{PISOT_IDLE_GRACE_SEC:-45\}"'),
            (os.path.join(HERE, 'run.sh'), r"\*\[!0-9\]\*\) GRACE=45 ;;"),
            (os.path.join(HERE, 'job_loop.py'), r"effective\('PISOT_IDLE_GRACE_SEC', 45,"),
            (os.path.join(HERE, 'node.env.example'), r'^PISOT_IDLE_GRACE_SEC=45$'),
            (os.path.join(HERE, 'wind_down.py'), r"'--grace-sec', type=int, default=45"),
            # test.sh warns when a node's own node.env differs from the default.
            (os.path.join(CLUSTER, 'ops', 'test.sh'), r'^DEFAULT_GRACE_SEC=45$'),
        ]
        for path, pattern in checks:
            with open(path, encoding='utf-8') as f:
                self.assertTrue(re.search(pattern, f.read(), re.M),
                                f'{os.path.basename(path)}: missing {pattern}')


class RetriesFitInTheGrace(unittest.TestCase):
    """The job loop's own waits before it offers a job again must end before the grace period does.

    A node with an `on` job that is only waiting out a back-off still looks idle to run.sh, which starts
    the countdown at once. A wait of 60 s used to fit in 5 minutes and does not fit in 45 s.
    """

    def test_every_retry_wait_is_shorter_than_the_grace(self):
        with open(os.path.join(HERE, 'job_loop.py'), encoding='utf-8') as f:
            text = f.read()
        grace = int(re.search(r"effective\('PISOT_IDLE_GRACE_SEC', (\d+),", text).group(1))
        retry = float(re.search(r'^RETRY_WAIT_SEC = ([\d.]+)', text, re.M).group(1))
        crash = float(re.search(r'crash_wait=([\d.]+)', text).group(1))
        self.assertLess(retry, grace * 0.75)
        self.assertLess(crash, grace)

    def test_no_wait_in_the_loop_is_a_bare_sixty(self):
        with open(os.path.join(HERE, 'job_loop.py'), encoding='utf-8') as f:
            text = f.read()
        self.assertNotRegex(text, r'not_before\[[^\]]+\] = [^\n]*60\.0')


class OldMinutesSetting(unittest.TestCase):
    """PISOT_IDLE_GRACE_MIN was the setting until the grace period became 45 seconds. Live node.env files still
    carry it (the example file used to), so it must be ignored: read, it would keep those nodes at 5 minutes."""

    def test_nothing_reads_it(self):
        for path in node_code() + [os.path.join(CLUSTER, 'ops', 'test.sh')]:
            with open(path, encoding='utf-8') as f:
                for n, line in enumerate(f, 1):
                    if 'PISOT_IDLE_GRACE_MIN' not in line or line.lstrip().startswith('#'):
                        continue
                    self.assertIn('no longer read', line, f'{os.path.basename(path)}:{n} reads PISOT_IDLE_GRACE_MIN: {line.strip()}')

    def test_run_sh_says_so_when_a_node_still_sets_it(self):
        with open(os.path.join(HERE, 'run.sh'), encoding='utf-8') as f:
            text = f.read()
        self.assertRegex(text, r'\[ -z "\$\{PISOT_IDLE_GRACE_MIN:-\}" \] \|\| log "PISOT_IDLE_GRACE_MIN=')


class CloudStopComesFirst(unittest.TestCase):
    """cloud_stop.py ends the cloud's billing right before a poweroff. It is never a way to power off early:
    it is called only on the line before each poweroff in the two files that power the machine off, and
    it contains no poweroff of its own (so the allow-list above still lists every one)."""

    CALL = {'run.sh': re.compile(r'^\s*cloud_stop\s*$'), 'gcp_budget_guard.py': re.compile(r'^\s*_cloud_stop\(\)\s*$')}

    def lines(self, name):
        path = next(p for p in node_code() if os.path.basename(p) == name)
        with open(path, encoding='utf-8') as f:
            return path, f.read().splitlines()

    def test_every_poweroff_is_right_after_a_cloud_stop(self):
        for name, call in self.CALL.items():
            path, lines = self.lines(name)
            for n, text in poweroff_calls(path):
                with self.subTest(f'{name}:{n}'):
                    self.assertRegex(lines[n - 2], call, f'{name}:{n}: no cloud_stop on the line before this poweroff')

    def test_there_is_no_cloud_stop_call_that_is_not_before_a_poweroff(self):
        for name, call in self.CALL.items():
            path, lines = self.lines(name)
            calls = [i for i, text in enumerate(lines, 1) if call.match(text)]
            self.assertEqual(calls, [n - 1 for n, _ in poweroff_calls(path)], name)

    def test_cloud_stop_itself_powers_nothing_off(self):
        self.assertEqual(poweroff_calls(os.path.join(HERE, 'cloud_stop.py')), [])


if __name__ == '__main__':
    unittest.main()
