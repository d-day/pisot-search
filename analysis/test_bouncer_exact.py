"""bouncer (A.18): ENUM_Q_BOUNCER_EXACT=1 makes the prefilter's float rejection a proposal (issue #1011).

  python3 -m unittest analysis.test_bouncer_exact -v        (needs gcc; q_search needs mpmath and sympy; about 5 s)

prefilter_rejects in muse-resume/pipeline/q_search.py rejects a Q when the float whole-polynomial bound
exceeds F0 by more than 1e-9, and nothing bounds the float error by 1e-9. With the switch on, the exact
Fraction comparison that already decides the 1e-9 band decides every float rejection too.

- switch: research only, exact "1" only, refused on proof work, recorded in research_settings.
- off: the same decision as before on every Q of a real cell; with the switch unset nothing is counted.
- on: never rejects a Q that off keeps, and on real cells every float rejection is confirmed.
- fault injection: with the float bound inflated, off drops Q the exact rule keeps; on keeps exactly those.
- the exact rule agrees with a 60-digit evaluation of lb_rest + extra > F0.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'muse-resume', 'pipeline', 'enum_q.c')
CC = shutil.which('gcc')
sys.path.insert(0, os.path.join(ROOT, 'muse-resume', 'pipeline'))

SWITCH = 'ENUM_Q_BOUNCER_EXACT'
# (case, delta, t, L, enum_q mode): RAW emits every Q the tree reaches, so the prefilter sees many.
CELLS = (('B', 1, 7, 2, 'RAW'), ('A', 0, 8, 3, 'RAW'), ('B', 0, 7, 3, 'RAW'), ('A', 1, 7, 2, 'RAW'))

try:
    import q_search
    import worker
except ImportError as e:                    # q_search needs mpmath and sympy; CI has them
    q_search = worker = None
    IMPORT_ERROR = str(e)
else:
    IMPORT_ERROR = ''


def _counts():
    return dict(q_search.PREFILTER_EXACT_COUNTS)


def _delta_counts(before):
    now = q_search.PREFILTER_EXACT_COUNTS
    return {k: now[k] - before[k] for k in now}


def _mismatches(a, b):
    """How many decisions differ (a count, so a failure does not diff two long lists)."""
    assert len(a) == len(b)
    return sum(1 for x, y in zip(a, b) if x != y)


def _truth(Qc, case, delta, L, d):
    """The exact decision: the float bound is used only to find F0, extra and P_rest."""
    w = q_search.whole_lb(Qc, case, delta, L, d)
    if w is None:
        return False
    F0, _lb, extra, P_rest = w
    return F0 <= 0 or q_search._whole_lb_exact_rejects(Qc, L, d, F0, extra, P_rest)


@unittest.skipIf(q_search is None, IMPORT_ERROR)
class Switch(unittest.TestCase):
    def test_research_switch(self):
        self.assertIn(SWITCH, q_search.RESEARCH_ENV)
        self.assertEqual(q_search.research_settings({SWITCH: '1'}), SWITCH + '=1')
        for off in ('', '0', '2', ' 1', 'yes'):
            self.assertEqual(q_search.research_settings({SWITCH: off}), '', repr(off))
            self.assertFalse(q_search.bouncer_exact_on({SWITCH: off}), repr(off))
        self.assertTrue(q_search.bouncer_exact_on({SWITCH: '1'}))
        self.assertFalse(q_search.bouncer_exact_on({}))
        self.assertIsNotNone(worker.check_research_env(False, {SWITCH: '1'}))      # proof work refuses it
        self.assertIsNone(worker.check_research_env(True, {SWITCH: '1'}))          # test runs may use it
        self.assertIsNone(worker.check_research_env(False, {SWITCH: '0'}))

    def test_exact_rule_against_60_digits(self):
        from decimal import Decimal, localcontext
        cases = 0
        with localcontext() as ctx:
            ctx.prec = 60
            for Qc, case, delta, L, d in _sample_lines(limit=400):
                w = q_search.whole_lb(Qc, case, delta, L, d)
                if w is None:
                    continue
                F0, _lb, extra, P_rest = w
                E = 2 * (len(Qc) - 1)
                x = Decimal(P_rest.denominator) / (Decimal(L) ** d * Decimal(P_rest.numerator))
                lb = E * (x.ln() / E).exp() + Decimal(extra.numerator) / Decimal(extra.denominator)
                f0 = Decimal(F0.numerator) / Decimal(F0.denominator)
                if abs(lb - f0) < Decimal(10) ** -40:
                    continue                     # too close for 60 digits to call; none expected
                self.assertEqual(q_search._whole_lb_exact_rejects(Qc, L, d, F0, extra, P_rest), lb > f0,
                                 (Qc, case, delta, L))
                cases += 1
        self.assertGreater(cases, 100)


_LINES = None


def _sample_lines(limit=None):
    """[(Qc, case, delta, L, d), ...] from enum_q on CELLS, built once."""
    global _LINES
    if _LINES is None:
        if not CC:
            raise unittest.SkipTest('gcc not found')
        tmp = tempfile.mkdtemp()
        exe = os.path.join(tmp, 'enum_q')
        r = subprocess.run([CC, '-O1', '-o', exe, SRC, '-lm'], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[-2000:]
        out = []
        for case, delta, t, L, mode in CELLS:
            ceil = q_search.ceiling(case, t, delta, L)
            env = {k: v for k, v in os.environ.items() if not k.startswith('ENUM_Q_')}
            env.update(ENUM_Q_MODE=mode, ENUM_Q_TRACE='2')
            r = subprocess.run([exe, str(t), str(L), str(ceil.numerator), str(ceil.denominator)],
                               capture_output=True, text=True, env=env, timeout=60)
            assert r.returncode == 0, r.stderr[-300:]
            d = q_search.degree_d(case, t, delta)
            out += [([int(x) for x in ln.split()], case, delta, L, d) for ln in r.stdout.splitlines() if ln.strip()]
        shutil.rmtree(tmp)
        _LINES = out
    return _LINES if limit is None else _LINES[:limit]


@unittest.skipIf(q_search is None, IMPORT_ERROR)
class Decisions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lines = _sample_lines()
        assert len(cls.lines) > 1000, len(cls.lines)

    def test_off_is_unchanged_and_silent(self):
        env = {k: v for k, v in os.environ.items() if k != SWITCH}
        before = _counts()
        with mock.patch.dict(os.environ, env, clear=True):
            unset = [q_search.prefilter_rejects(*x) for x in self.lines]
        self.assertEqual(_delta_counts(before), {'proposed': 0, 'confirmed': 0, 'refused': 0})
        off = [q_search.prefilter_rejects(*x, exact=False) for x in self.lines]
        self.assertEqual(_mismatches(unset, off), 0)
        self.assertGreater(sum(off), 0)

    def test_on_confirms_every_real_rejection(self):
        before = _counts()
        off = [q_search.prefilter_rejects(*x, exact=False) for x in self.lines]
        with mock.patch.dict(os.environ, {SWITCH: '1'}):
            on = [q_search.prefilter_rejects(*x) for x in self.lines]
        c = _delta_counts(before)
        self.assertEqual(_mismatches(on, off), 0)       # no float error showed up on these cells
        self.assertEqual(c['proposed'], c['confirmed'] + c['refused'])
        self.assertEqual(c['refused'], 0)
        self.assertGreater(c['proposed'], 0)
        self.assertEqual(_mismatches(on, [_truth(*x) for x in self.lines]), 0)

    def test_fault_injected_float_rejection_is_refused(self):
        real = q_search.whole_lb

        def inflated(*a, **k):                          # a float bound 1,000 times too big
            w = real(*a, **k)
            return None if w is None else (w[0], w[1] * 1000.0 + 1.0, w[2], w[3])

        truth = [_truth(*x) for x in self.lines]
        with mock.patch.object(q_search, 'whole_lb', inflated):
            off = [q_search.prefilter_rejects(*x, exact=False) for x in self.lines]
            before = _counts()
            on = [q_search.prefilter_rejects(*x, exact=True) for x in self.lines]
            c = _delta_counts(before)
        wrongly_dropped = sum(1 for o, tr in zip(off, truth) if o and not tr)
        self.assertGreater(wrongly_dropped, 0)          # the fault matters on these cells
        self.assertEqual(_mismatches(on, truth), 0)     # the switch undoes it exactly
        self.assertEqual(c['refused'], wrongly_dropped)


if __name__ == '__main__':
    unittest.main()
