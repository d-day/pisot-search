"""The grace commitment: a node never powers itself off sooner than
PISOT_IDLE_GRACE_MIN after it runs out of work (cluster/node/README.md, "Running out of work").

Only three things end it early: the budget cap, PISOT_IDLE_GRACE_MIN=0, and a Spot reclaim.
This test lists every place in the node code that runs `poweroff`. A new one fails here,
so whoever adds it must route it through `power_off_after_grace` or make it a budget stop,
and then say so in the allow-list below.

Run: python3 -m unittest cluster.node.test_grace_commitment -v
"""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CLUSTER = os.path.dirname(HERE)

# Code that can run on a node. Tests, docs and the ops scripts on the laptop are not listed.
NODE_CODE = [
    os.path.join(HERE, name) for name in sorted(os.listdir(HERE))
    if name.endswith(('.sh', '.py')) and not name.startswith('test_')
] + [os.path.join(CLUSTER, 'gcp_budget_guard.py')]

# An executable poweroff: a shell command (.sh) or a subprocess argument list (.py), not
# a comment, a docstring or a message.
SH_CALL = re.compile(r"sudo\s+poweroff")
PY_CALL = re.compile(r"\[\s*'sudo'\s*,\s*'poweroff'\s*\]")

# (file, why it is allowed). Each file's count must match exactly.
ALLOWED = {
    'run.sh': (2, 'power_off_after_grace (after wind_down.py), and the budget-cap stop'),
    'gcp_budget_guard.py': (2, 'the budget cap, and the idle backstop set at grace + 10 minutes'),
}


def code_lines(path):
    with open(path, encoding='utf-8') as f:
        for n, line in enumerate(f, 1):
            if line.lstrip().startswith('#'):
                continue
            yield n, line.rstrip('\n')


def poweroff_calls(path):
    call = SH_CALL if path.endswith('.sh') else PY_CALL
    return [(n, line) for n, line in code_lines(path) if call.search(line)]


class GraceCommitment(unittest.TestCase):

    def test_every_poweroff_site_is_known(self):
        found = {os.path.basename(p): poweroff_calls(p) for p in NODE_CODE}
        found = {name: hits for name, hits in found.items() if hits}
        unknown = sorted(set(found) - set(ALLOWED))
        self.assertEqual(
            unknown, [],
            f'new poweroff in {unknown}: a node must stay up PISOT_IDLE_GRACE_MIN minutes after it '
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

    def test_idle_backstop_fires_after_the_grace_period(self):
        """The guard's idle poweroff must not undercut the grace period."""
        path = os.path.join(HERE, 'run.sh')
        with open(path, encoding='utf-8') as f:
            text = f.read()
        self.assertRegex(text, r'IDLE=\$\(\(GRACE \+ \d+\)\)')
        extra = int(re.search(r'IDLE=\$\(\(GRACE \+ (\d+)\)\)', text).group(1))
        self.assertGreater(extra, 0)

    def test_default_grace_is_five_everywhere(self):
        """One number, in code and in the example config."""
        checks = [
            (os.path.join(HERE, 'run.sh'), r'GRACE="\$\{PISOT_IDLE_GRACE_MIN:-5\}"'),
            (os.path.join(HERE, 'run.sh'), r"\*\[!0-9\]\*\) GRACE=5 ;;"),
            (os.path.join(HERE, 'job_loop.py'), r"PISOT_IDLE_GRACE_MIN'\), 5\)"),
            (os.path.join(HERE, 'node.env.example'), r'^PISOT_IDLE_GRACE_MIN=5$'),
            # test.sh warns when a node's own node.env differs from the default.
            (os.path.join(CLUSTER, 'ops', 'test.sh'), r'^DEFAULT_GRACE_MIN=5$'),
        ]
        for path, pattern in checks:
            with open(path, encoding='utf-8') as f:
                self.assertTrue(re.search(pattern, f.read(), re.M),
                                f'{os.path.basename(path)}: missing {pattern}')


if __name__ == '__main__':
    unittest.main()
