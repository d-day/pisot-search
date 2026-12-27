"""Every moment determinant of verify_fast.check must equal verify.check's: python -m unittest discover -s analysis -p test_astra_walk_const.py

Why this file exists. analysis/test_astra_walk_fast.py compares only what the two walks return. A change
that moves a moment determinant a little without flipping its sign leaves every return value the same,
so those tests cannot see it: with 2**48 replaced by 2**47 in verify_fast.py all of them still pass
(math-fable's review, mutant R11). Here the value of each determinant is compared as well.

Method (no product code is changed; the modules are patched only inside each comparison, with mock):
- verify.check: verify.det is wrapped and records every matrix it is given while verify.check runs.
  verify.resultant also calls det, on Sylvester matrices that are not moment matrices, so it is wrapped
  too and det calls made from inside it are not recorded. The moment matrix of a level-n prefix is
  M[i][j] = den*(2**48*ys[|i-j|] + [i==j]) of size n+1 >= 2.
- verify_fast.check: verify_fast._extend is wrapped. Its result h[-1] is the determinant of
  M'[i][j] = 2**48*Y[|i-j|] + G*[i==j] = G*(2**48*ys[|i-j|] + [i==j]), the value the keep test reads.
  The root call (one row, before any keep test) is not recorded; verify.check has no such call either.
- Both are normalised as det / M[0][0]**size, with M[0][0] the engine's own corner entry: M[0][0] in
  verify.check, H[0][0] (row 0's pivot as the walk built it) in verify_fast. For a matrix c*B with c > 0
  this is det(B) / B[0][0]**size whatever c is, so den and G cancel and the two lists of exact
  Fractions, taken in call order with the matrix size, must be equal. The corner is never 0: it is
  scale*(2**48*mass + 1) with mass > 0.
The returned values, raised exceptions and `info` are compared too, and verify_fast must not fall back
to verify.check (its fallback would compare the reference with itself).

analysis/astra/walk_fast_mutants.py runs this file against deliberate bugs in verify_fast.py; the ones
listed there as missed by test_astra_walk_fast.py (2**47 among them) must be caught here.
Standard library only.
"""
import json
import os
import random
import sys
import unittest
from fractions import Fraction as F
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
ASTRA = os.path.join(HERE, 'astra')
PIPELINE = os.path.join(REPO, 'muse-resume', 'pipeline')
for p in (ASTRA, PIPELINE, REPO, HERE):
    if p not in sys.path:
        sys.path.insert(0, p)
import verify                        # noqa: E402
import verify_fast as vf             # noqa: E402  (walk_fast_mutants.py swaps this for a mutant)
import test_astra_walk_fast as T     # noqa: E402  (its inputs: FULL_DEPTH, planted; module only, so its tests are not re-run here)

ROWS = json.load(open(os.path.join(ASTRA, 'q.json')))


def outcome(fn, case, delta, q, **kw):
    """('ok', return value, info) or ('raise', exception type, message)."""
    info = {}
    try:
        return ('ok', fn(case, delta, list(q), info=info, **kw), info)
    except Exception as e:
        return ('raise', type(e).__name__, str(e))


def ref_trace(case, delta, q, **kw):
    """(outcome of verify.check, [(size, det / M[0][0]**size), ...] of its moment matrices in call order)."""
    real_det, real_res = verify.det, verify.resultant
    rec, inside = [], [0]

    def det(M):
        v = real_det(M)
        if not inside[0]:
            rec.append((len(M), F(v, M[0][0] ** len(M))))
        return v

    def resultant(a, b):
        inside[0] += 1
        try:
            return real_res(a, b)
        finally:
            inside[0] -= 1
    with mock.patch.object(verify, 'det', det), mock.patch.object(verify, 'resultant', resultant):
        return outcome(verify.check, case, delta, q, **kw), rec


def fast_trace(case, delta, q, **kw):
    """(outcome of verify_fast.check, the same list from its _extend calls, fallbacks during the call)."""
    real = vf._extend
    rec = []

    def extend(H, Y, G):
        h = real(H, Y, G)
        if len(Y) >= 2:
            rec.append((len(Y), F(h[-1], H[0][0] ** len(Y))))
        return h
    before = vf.STATS['fallbacks']
    with mock.patch.object(vf, '_extend', extend):
        out = outcome(vf.check, case, delta, q, **kw)
    return out, rec, vf.STATS['fallbacks'] - before


def first_difference(a, b):
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            return i, x, y
    return min(len(a), len(b)), 'length', (len(a), len(b))


class Compare(unittest.TestCase):
    def same(self, case, delta, q, **kw):
        """Assert equal outcomes and equal determinant lists; return (outcome, number of determinants)."""
        ref, t_ref = ref_trace(case, delta, q, **kw)
        new, t_new, fell = fast_trace(case, delta, q, **kw)
        where = f'{case} {delta} {q} {kw}'
        self.assertEqual(new, ref, where)
        if ref[0] == 'ok':
            self.assertEqual(fell, 0, 'verify_fast fell back to verify.check: ' + where)
        if t_new != t_ref:
            self.fail(f'moment determinants differ (first at index, ref, fast): {first_difference(t_ref, t_new)} {where}')
        return ref, len(t_ref)


class TestMomentDeterminantsQRows(Compare):
    def test_every_q_json_row_with_a_small_cap(self):
        dets = 0
        for case, delta, q in ROWS:
            dets += self.same(case, delta, q, max_prefixes=40)[1]
        self.assertGreater(dets, 1000)          # DIAGNOSTICS: the hooks did record (1144 on 2026-12-27)

    def test_long_q_json_rows_at_full_depth(self):
        for i in (30, 249):
            r, n = self.same(*ROWS[i])
            self.assertEqual(r[0], 'ok')
            self.assertTrue(r[2].get('complete'))
            self.assertGreater(n, 0)


class TestMomentDeterminantsFullDepth(Compare):
    def test_full_depth_cases_that_end_with_candidates(self):
        with_cands = 0
        for case, delta, q in T.FULL_DEPTH[:4]:
            r, n = self.same(case, delta, q, max_prefixes=20000)
            self.assertEqual(r[0], 'ok')
            self.assertTrue(r[2].get('complete'))
            with_cands += bool(r[2]['candidates'])
        self.assertGreaterEqual(with_cands, 2)


class TestMomentDeterminantsPlanted(Compare):
    @classmethod
    def setUpClass(cls):
        cls.items = T.planted(80)

    def test_planted_paths_and_small_full_walks(self):
        cases = set()
        for case, delta, Q, k, P in self.items:
            r, _ = self.same(case, delta, Q, k=k, control=P)
            cases.add((case, r[0]))
            if len(P) <= 11:
                self.same(case, delta, Q, k=k, max_prefixes=150)
        self.assertIn(('A', 'ok'), cases)
        self.assertIn(('B', 'ok'), cases)


class TestMomentDeterminantsPerturbed(Compare):
    def test_perturbed_rows_other_case_delta_and_trace(self):
        rng = random.Random(13)
        kinds = set()
        for _ in range(60):
            case, delta, q = rng.choice(ROWS)
            q = list(q)
            q[rng.randrange(len(q))] += rng.choice((-2, -1, 1, 2))
            r, _ = self.same(rng.choice('AB'), rng.choice((0, 1)), q, k=rng.choice((1, 2, 3)), max_prefixes=30)
            kinds.add(r[0])
        self.assertIn('ok', kinds)


class TestTheTraceSeesWhatOutcomesMiss(unittest.TestCase):
    """The comparison itself: hooks change no result, and a moved constant that leaves every result the same
    on these inputs is still seen in the determinants."""

    def test_hooks_change_no_result(self):
        for case, delta, q in ROWS[::50] + T.FULL_DEPTH[:1]:
            kw = {'max_prefixes': 60}
            self.assertEqual(ref_trace(case, delta, q, **kw)[0], outcome(verify.check, case, delta, q, **kw))
            self.assertEqual(fast_trace(case, delta, q, **kw)[0], outcome(vf.check, case, delta, q, **kw))

    def test_2_47_keeps_these_outcomes_but_not_the_determinants(self):
        moved = 0
        with mock.patch.object(vf, '_TWO48', 2 ** 47):
            for case, delta, q in ROWS[::25]:
                ref, t_ref = ref_trace(case, delta, q, max_prefixes=40)
                new, t_new, _ = fast_trace(case, delta, q, max_prefixes=40)
                self.assertEqual(new, ref, 'the outcome changed too; pick inputs where only determinants move')
                moved += t_new != t_ref
        self.assertGreater(moved, 0)


if __name__ == '__main__':
    unittest.main()
