"""Real Pisot units never fail the A1B0 / A0 cube-pair bound:
python3 -m unittest analysis.test_cube_pair_real_units_a

The bound of analysis/cube-pair/astra_a/kernel_a.md section 2 is a necessary condition:
a prefix of a real Pisot unit must keep a score B_j >= 0 for its own bit. This runs the
fixed units in analysis/cube-pair/astra_a/real_units_a.txt (written by real_units_gen.py)
through it at the section 5 charge picks of check_a.py, kernel order M = 2t, depths
1 .. t-1, and checks:

- each unit is a Pisot unit with its outside root above 1 (exact Schur-Cohn test), and
  its stored trace, t, L, case and f are re-derived;
- the poles lie on the unit circle (exact Sturm count), the residues are positive and
  sum to the mass formula W (floating point, 1e-6, as review/sound.py);
- N and D of kernel_a.md's table match the poles and the degree of the actual unit;
- the exact lower bound of every score is >= 0 (0 violations allowed);
- real_units.score_bounds is check_a.scores exactly when the trace is -2.

Mutation controls must be caught: a wrong mass constant, N off by one, an odd M, a
residue with its sign flipped, polynomials that are not Pisot, a Pisot polynomial that
is not a unit, and a reflected unit. Which of them the score itself catches, and which
only a sharper identity catches, is printed and pinned below (the reviewer warned that
the score has little power on the constants).

Standard library only, on purpose: CI installs only cluster/requirements.txt (sympy,
mpmath; no numpy), and nothing here may be skipped.
"""
import ast
import os
import sys
import time
import unittest
from fractions import Fraction as Q

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASTRA_A = os.path.join(ROOT, 'analysis', 'cube-pair', 'astra_a')
sys.path.insert(0, ASTRA_A)

import check_a  # noqa: E402  (pinned, read-only)
import real_units as R  # noqa: E402
import real_units_gen  # noqa: E402

DATA = os.path.join(ASTRA_A, 'real_units_a.txt')
PRODUCTION = dict(traces=range(3, 11), t=range(13, 19), L=range(4, 9))
BITS = [(c, f) for c in ('A1', 'B0', 'A0') for f in (0, 1)]


def load_rows():
    rows = []
    with open(DATA, encoding='utf-8') as fh:
        for line in fh:
            if line.startswith('#') or not line.strip():
                continue
            src, trace, t, L, case, f, d, coeffs = line.split()
            rows.append(dict(src=src, trace=int(trace), t=int(t), L=int(L), case=case,
                             f=int(f), d=int(d), P=[int(x) for x in coeffs.split(',')]))
    return rows


ROWS = load_rows()
UNITS = []      # (row, verified info)
SCORES = []     # (row, worst (lo, hi, pick, j))
ELAPSED = {}


def setUpModule():
    t0 = time.time()
    for row in ROWS:
        info = R.verify_unit(row['P'])
        UNITS.append((row, info))
    ELAPSED['verify'] = time.time() - t0
    t0 = time.time()
    for row, info in UNITS:
        SCORES.append((row, R.score_unit(info)))
    ELAPSED['score'] = time.time() - t0


def negatives(label, W_scale=None, **knobs):
    """Units whose own bit gets a definitely negative score under the given knobs; prints
    how many, how many of them are in the production regime, and the new lowest score."""
    out, low = [], None
    for row, info in UNITS:
        kw = dict(knobs, W=info['W'] * W_scale) if W_scale is not None else knobs
        worst = R.score_unit(info, **kw)
        low = worst[0] if low is None else min(low, worst[0])
        if worst[1] < 0:
            out.append(row)
    reg = sum(1 for r in out if r['t'] >= 13 and r['L'] >= 4)
    sys.stderr.write('[control] %-28s %3d negative (%d with t>=13, L>=4); lowest score %.3f (unmutated %.3f)\n'
                     % (label, len(out), reg, float(low), float(min(w[0] for _, w in SCORES))))
    return out


class StandardLibraryOnly(unittest.TestCase):
    def test_no_third_party_imports(self):
        """The test and its helpers import only the standard library, so CI cannot skip them."""
        allowed = set(sys.stdlib_module_names) | {'check_a', 'real_units', 'real_units_gen'}
        for path in (__file__, R.__file__, real_units_gen.__file__, check_a.__file__):
            with open(path, encoding='utf-8') as fh:
                tree = ast.parse(fh.read())
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    names = [node.module]
                for n in names:
                    self.assertIn(n.split('.')[0], allowed, (path, n))


class DataFile(unittest.TestCase):
    def test_file_is_what_the_generator_writes(self):
        with open(DATA, encoding='utf-8') as fh:
            self.assertEqual(fh.read(), real_units_gen.render(real_units_gen.build()),
                             'rerun analysis/cube-pair/astra_a/real_units_gen.py')

    def test_coverage(self):
        reg = [r for r in ROWS if r['t'] >= 13 and r['L'] >= 4]
        self.assertGreaterEqual(len(ROWS), 200)
        for tr in PRODUCTION['traces']:
            self.assertTrue(any(r['trace'] == tr for r in reg), tr)
        for t in PRODUCTION['t']:
            self.assertTrue(any(r['t'] == t for r in reg), t)
        for L in PRODUCTION['L']:
            self.assertTrue(any(r['L'] == L for r in reg), L)
        for case, f in BITS:
            self.assertGreaterEqual(sum(1 for r in reg if (r['case'], r['f']) == (case, f)), 10, (case, f))
        self.assertGreaterEqual(sum(1 for r in ROWS if r['src'].startswith('sound')), 20)
        self.assertTrue(any(r['src'] == 'sound-P2' for r in ROWS))   # the degree-38 trace -2 unit
        self.assertTrue(any(r['d'] <= 8 for r in ROWS) and any(r['d'] == 38 for r in ROWS))
        # just outside the regime: t = 12, L = 3, L >= 9
        self.assertTrue(any(r['t'] == 12 for r in ROWS))
        self.assertTrue(any(r['t'] >= 13 and r['L'] == 3 for r in ROWS))
        self.assertTrue(any(r['t'] >= 13 and r['L'] >= 9 for r in ROWS))


class ScoreMatchesChecker(unittest.TestCase):
    """At trace -2 the general score is ASTRA's check_a.scores, bound for bound."""

    def test_fixtures_and_examples(self):
        n = 0
        prefixes = []
        for name, (q, saved) in check_a.FIXTURES.items():
            t, delta, L = map(int, name[1:].split('.'))
            A = [sum(q[i] * check_a.comb(2 * (t - i), k - i) for i in range(k + 1)) for k in range(t)]
            prefixes.append((t, A, ('A1', 'B0') if delta else ('A0',)))
        prefixes += [(13, [7, 40], ('A1', 'B0', 'A0')), (16, [6, 31], ('A1', 'B0', 'A0')),
                     (13, [6, 32], ('A1', 'A0')), (16, [6, 37], ('A1', 'A0'))]
        for t, A, cases in prefixes:
            for case in cases:
                W = check_a.mass(case, A[0], A[1])
                if W <= 0:
                    continue
                for f in (0, 1):
                    etas = (None, 0, Q(1, 64), 1) if case != 'B0' else (None,)
                    for lam, mu in check_a.PICKS[case, f]:
                        for eta in etas:
                            ours = list(R.score_bounds(t, A, case, f, lam, mu, W, 2, eta))
                            theirs = list(check_a.scores(t, A, case, f, lam, mu, eta))
                            self.assertEqual(ours, theirs, (t, A[:2], case, f, lam, mu, eta))
                            n += 1
        self.assertGreater(n, 100)

    def test_general_mass_is_check_a_mass_at_trace_minus_2(self):
        for case in ('A1', 'B0', 'A0'):
            for L in range(1, 12):
                for A1 in range(-5, 80):
                    self.assertEqual(R.mass_general(case, L, A1, 2), check_a.mass(case, L, A1))


class RealUnits(unittest.TestCase):
    def test_stored_fields_are_rederived(self):
        for row, info in UNITS:
            got = dict(trace=info['trace'], t=info['t'], L=info['L'], case=info['case'],
                       f=info['f'], d=info['d'])
            self.assertEqual(got, {k: row[k] for k in got}, row['P'])

    def test_table_counts_match_the_poles(self):
        """kernel_a.md's N (remaining poles) and D (degree), read off each real unit."""
        for row, info in UNITS:
            N, D = R.bit_counts(info['case'], info['f'], info['t'])
            self.assertEqual(info['n_left'], N, row['P'])
            self.assertEqual(info['d'], D, row['P'])
            self.assertEqual(len(info['poles']), info['d'] - 2)

    def test_no_violation(self):
        """The main claim: no real unit's own bit gets a negative score, at any pick or depth."""
        bad = [(row['src'], row['trace'], row['t'], row['L'], row['case'], row['f'], row['P'],
                float(w[0]), w[2], w[3]) for row, w in SCORES if w[0] < 0]
        lows = sorted((float(w[0]), row['case'], row['f'], row['t'], row['L'], w[2], w[3])
                      for row, w in SCORES)
        reg = [float(w[0]) for row, w in SCORES if row['t'] >= 13 and row['L'] >= 4]
        sys.stderr.write(
            '\n[real units] %d units (%d with t>=13, L>=4); verify %.1f s, score %.1f s\n'
            '[real units] lowest exact score lower bounds: %s\n'
            '[real units] lowest in the production regime: %.3f\n'
            % (len(SCORES), len(reg), ELAPSED['verify'], ELAPSED['score'],
               ', '.join('%.3f %s.f%d t=%d L=%d pick=%s j=%d' % x for x in lows[:3]), min(reg)))
        self.assertEqual(bad, [], 'REAL PISOT UNIT VIOLATES THE BOUND')

    def test_mass_formula_holds(self):
        for row, info in UNITS:
            self.assertLess(abs(info['Wnum'] - float(info['W'])), 1e-6 * (1 + abs(float(info['W']))))


class MutationControls(unittest.TestCase):
    """Each control breaks one ingredient on purpose; the pipeline must notice."""

    def test_a_wrong_mass_constant(self):
        # Sharp channel 1: the residue sum no longer matches the formula, on every unit.
        for row, info in UNITS:
            wrong = R.mass_general(info['case'], info['L'], info['G'][1], info['k'] + 1)
            self.assertGreater(abs(info['Wnum'] - float(wrong)), 1e-3, row['P'])
        # Sharp channel 2: the first moment no longer matches W (check_a's own identity).
        for row, info in UNITS:
            wrong = info['W'] + Q(2, info['L'])
            with self.assertRaises(AssertionError, msg=row['P']):
                R.score_unit(info, W=wrong)
        # Score channel, identity switched off: weak, as the reviewer found. Pinned counts.
        counts = []
        for label, scale in (('W/2', Q(1, 2)), ('W/10', Q(1, 10)), ('W/100', Q(1, 100))):
            counts.append(len(negatives(label + ', identity off', W_scale=scale, mass_check=False)))
        self.assertEqual(counts, CONTROL_SCORE_NEGATIVES['mass'])

    def test_b_n_off_by_one(self):
        # Sharp channel: kernel_a.md's N against the count of the unit's remaining poles.
        for row, info in UNITS:
            N, _ = R.bit_counts(info['case'], info['f'], info['t'])
            self.assertNotEqual(info['n_left'], N + 1)
            self.assertNotEqual(info['n_left'], N - 1)
        # Score channel: weak, as the reviewer found. Pinned counts.
        up, down = negatives('N + 1', n_shift=1), negatives('N - 1', n_shift=-1)
        self.assertEqual((len(up), len(down)), CONTROL_SCORE_NEGATIVES['N'])

    def test_c_odd_m(self):
        row, info = UNITS[0]
        with self.assertRaises(ValueError):
            R.score_unit(info, M=2 * info['t'] + 1)
        with self.assertRaises(ValueError):
            R.score_unit(info, M=2 * info['t'] - 1)
        # Score channel with the guard bypassed: pinned count.
        neg = negatives('M = 2t + 1, guard off', M_shift=1, odd_ok=True)
        self.assertEqual(len(neg), CONTROL_SCORE_NEGATIVES['M'])

    def test_d_one_residue_sign_flipped(self):
        def flip(res):
            return [-res[0]] + res[1:]
        for row, info in UNITS:
            with self.assertRaises(AssertionError, msg=row['P']):
                R.verify_unit(row['P'], tamper=flip)

    def test_e_not_pisot_is_rejected(self):
        cases = {
            'two roots outside': [1, -1, -2, 0, 2, 1],       # (z^2-z-1)(z^3-z-1)
            'Salem (Lehmer)': [1, 1, 0, -1, -1, -1, -1, -1, 0, 1, 1],
            'cube-root factor x plastic': [1, 1, 0, -2, -2, -1],   # (z^2+z+1)(z^3-z-1)
            'cyclotomic only': [1, 0, 0, 0, 0, -1],
            'golden ratio squared twice': [1, -6, 11, -6, 1],  # (z^2-3z+1)^2: reciprocal
        }
        for name, P in cases.items():
            self.assertFalse(R.is_pisot(P), name)
            with self.assertRaises(R.Reject, msg=name) as cm:
                R.verify_unit(P)
            self.assertEqual(str(cm.exception), 'not Pisot', name)
        self.assertEqual(R.schur_cohn([1, -1, -2, 0, 2, 1]), (3, 2))

    def test_f_non_unit_pisot(self):
        # Pisot (one root outside, none on the circle) but constant term +-2: kernel_a.md
        # assumes a unit, so the pipeline refuses it before any bound is evaluated.
        for P in ([1, -4, 2], [1, -5, 1, -2], [1, -3, 1, -2]):
            self.assertTrue(R.is_pisot(P), P)
            with self.assertRaises(R.Reject) as cm:
                R.verify_unit(P)
            self.assertEqual(str(cm.exception), 'not a unit', P)
            with self.assertRaises(R.Reject):
                R.decompose(P)

    def test_g_reflected_unit(self):
        # z -> -z moves the outside root below -1, where the mass identity changes sign.
        row, _ = UNITS[0]
        P = [c * (-1) ** i for i, c in enumerate(row['P'])]
        if P[0] != 1:
            P = [-c for c in P]
        with self.assertRaises(R.Reject) as cm:
            R.verify_unit(P)
        self.assertEqual(str(cm.exception), 'outside root is below -1')

    def test_h_detector_sees_negative_scores(self):
        """The score check can fire on real units: bits a unit does not belong to (not
        claimed by the bound) go negative on some of them."""
        neg = 0
        for row, info in UNITS:
            if info['case'] == 'B0' or info['t'] < 2:
                continue
            other = 1 - info['f']
            A = info['G'][:info['t']]
            for lam, mu in check_a.PICKS[info['case'], other]:
                if any(hi < 0 for lo, hi, J in R.score_bounds(
                        info['t'], A, info['case'], other, lam, mu, info['W'], info['k'])):
                    neg += 1
                    break
        sys.stderr.write('[control h] wrong-f bit negative on %d units\n' % neg)
        self.assertGreater(neg, 0)


# Score-channel counts of the controls on real_units_a.txt, measured when the file was
# made. A change means the data or the score changed; look before updating.
# The score alone catches a halved mass on a few units, never N off by one or an odd M;
# the sharp identities above catch all three on every unit.
CONTROL_SCORE_NEGATIVES = {'mass': [12, 28, 177], 'N': (0, 0), 'M': 0}


if __name__ == '__main__':
    unittest.main()
