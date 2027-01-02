"""bouncer (A.18): ENUM_Q_BOUNCER_EXACT=1 makes the prefilter's float rejection a proposal (issue #1011).

  python3 -m unittest analysis.test_bouncer_exact -v        (needs gcc; q_search needs mpmath and sympy; about 5 s)

Version 9 confirms float rejection proposals by default. The old unproved 1e-9 shortcut is test-only.

- switch: unset, empty and "1" are proof settings. All other values are isolated.
- off: explicit rollback leaves the counters at zero.
- on: never rejects a Q that off keeps, and on real cells every float rejection is confirmed.
- fault injection: with the float bound inflated, off drops Q the exact rule keeps; on keeps exactly those.
- the exact rule agrees with a 60-digit evaluation of lb_rest + extra > F0.
"""
import json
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


def _counts(stats):
    return {k: stats['bouncer_' + k] for k in ('proposed', 'confirmed', 'refused')}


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
    def test_proof_default(self):
        self.assertEqual(q_search.ENUM_Q_VERSION, 9)
        self.assertIn(SWITCH, q_search.RESEARCH_ENV)
        self.assertIn(SWITCH, q_search.RESEARCH_STRICT_DEFAULT)
        for env in ({}, {SWITCH: ''}, {SWITCH: '1'}):
            self.assertTrue(q_search.bouncer_exact_on(env))
            self.assertEqual(q_search.research_settings(env), '')
            self.assertIsNone(worker.check_research_env(False, env))
        for off in ('0', '2', ' 1', '1 ', '01', 'yes', '1\n'):
            env = {SWITCH: off}
            self.assertFalse(q_search.bouncer_exact_on(env))
            self.assertEqual(q_search.research_settings(env), SWITCH + '=' + off)
            self.assertIn(SWITCH, worker.check_research_env(False, env))
            self.assertIsNone(worker.check_research_env(True, env))

    def test_exact_boundary_with_inflated_float(self):
        for t in (12, 13, 17):
            # L^d P_rest = 2^(2t), so the exact root term is t.
            for offset in (-1, 0, 1):
                extra = Fraction(1, 3)
                w = (t + extra + Fraction(offset, 10**80), 1e6, extra, Fraction(2**(2*t), 3**29))
                stats = q_search.filter_stats()
                with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(q_search, 'whole_lb', return_value=w):
                    reject = q_search.prefilter_rejects([1]*(t+1), 'A', 1, 3, 29, stats=stats)
                self.assertEqual(reject, offset < 0)
                self.assertEqual(_counts(stats), {'proposed': 1, 'confirmed': int(reject), 'refused': int(not reject)})

    def test_checkpoint_does_not_import_rollback_or_legacy_decisions(self):
        cell = ('A', 12, 1, 3)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(q_search, 'CKPT_DIR', tmp), \
                mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(q_search, '_get_Q_lines', return_value=(['1 1'] * 2, '', False)), \
                mock.patch.object(q_search, 'whole_lb', return_value=(Fraction(1), 10., Fraction(0), Fraction(1, 3**28))):
            path = q_search._ckpt_path(*cell)
            current = dict(enum_version=9, research='', trace_k=2, mode=q_search._enum_q_mode('A', 1))
            for stamp, expected in (({}, 0), (dict(current, enum_version=8), 0),
                                    (dict(current, research=SWITCH + '=0'), 0),
                                    (dict(current, trace_k=1), 0), (dict(current, mode='RAW'), 0),
                                    (current, 1)):
                stats = q_search.filter_stats()
                stats.update(bouncer_proposed=1, bouncer_confirmed=1, prefilter_rejected=1)
                with open(path, 'w') as f:
                    json.dump(dict(stamp, next_index=1, Q_count=2, survivors=[], stats=stats), f)
                row = q_search.run_case(*cell)
                self.assertEqual(row['resumed_from'], expected)
                self.assertEqual(row['stats']['bouncer_confirmed'], 2)

    def test_split_checkpoint_isolates_rollback(self):
        cell = ('A', 12, 1, 3)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(q_search, 'CKPT_DIR', tmp), \
                mock.patch.dict(os.environ, {SWITCH: '0'}, clear=True):
            state = q_search.load_or_init_split(*cell)
            state['stats']['prefilter_rejected'] = 42
            q_search._save_split(state)
            self.assertEqual(q_search.load_or_init_split(*cell)['stats']['prefilter_rejected'], 42)
            del os.environ[SWITCH]
            fresh = q_search.load_or_init_split(*cell)
            self.assertEqual(fresh['stats'], q_search.filter_stats())
            self.assertEqual(fresh['research'], '')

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
        stats = q_search.filter_stats()
        with mock.patch.dict(os.environ, {SWITCH: '0'}):
            rollback = [q_search.prefilter_rejects(*x, stats=stats) for x in self.lines]
        self.assertEqual(_counts(stats), {'proposed': 0, 'confirmed': 0, 'refused': 0})
        off = [q_search.prefilter_rejects(*x, exact=False) for x in self.lines]
        self.assertEqual(_mismatches(rollback, off), 0)
        self.assertGreater(sum(off), 0)

    def test_on_confirms_every_real_rejection(self):
        stats = q_search.filter_stats()
        off = [q_search.prefilter_rejects(*x, exact=False) for x in self.lines]
        with mock.patch.dict(os.environ):
            os.environ.pop(SWITCH, None)
            on = [q_search.prefilter_rejects(*x, stats=stats) for x in self.lines]
        c = _counts(stats)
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
            stats = q_search.filter_stats()
            on = [q_search.prefilter_rejects(*x, exact=True, stats=stats) for x in self.lines]
            c = _counts(stats)
        wrongly_dropped = sum(1 for o, tr in zip(off, truth) if o and not tr)
        self.assertGreater(wrongly_dropped, 0)          # the fault matters on these cells
        self.assertEqual(_mismatches(on, truth), 0)     # the switch undoes it exactly
        self.assertEqual(c['refused'], wrongly_dropped)


if __name__ == '__main__':
    unittest.main()
