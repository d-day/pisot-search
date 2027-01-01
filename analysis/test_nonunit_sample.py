"""Checks for the rough non-unit sampler (analysis/nonunit/README.md). Needs gcc; skipped without it.

- With no negative root allowed (Y = 0) the exact count equals enum_q RAW's leaf count (taken from
  enum_q runs on 2026-12-30) and, for k = 1, the count of products of distinct cyclotomic half-forms.
- With a negative root (Y = -2 to -5; m = 2, 3) the exact count equals a brute force over the coefficient box with
  exact Sturm sequences in Fractions: an independent check of the interlacing and the "at most one
  root <= 0" rule.
- The sampler's estimate is within 4 standard errors of the exact node and leaf counts.
- The weighted sampler nu_is.c is within 4 standard errors of the exact count at every depth, with no
  table, a model table from nu_table.py and a random table (any table keeps it unbiased); it refuses a
  zero floor, and with a zero floor and a table that misses most children it reads low (the check can fail).
"""
import json
import os
import random
import sys
import shutil
import subprocess
import tempfile
import unittest
from fractions import Fraction
from itertools import product

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nonunit")
GCC = shutil.which("gcc")


def poly_rem(a, b):
    a = list(a)
    while len(a) >= len(b) and any(a):
        f = a[-1] / b[-1]
        sh = len(a) - len(b)
        for i, c in enumerate(b):
            a[sh + i] -= f * c
        a.pop()
    while a and a[-1] == 0:
        a.pop()
    return a


def sturm(p):  # p ascending, Fractions
    seq = [p, [i * c for i, c in enumerate(p)][1:]]
    while len(seq[-1]) > 1:
        r = poly_rem(seq[-2], seq[-1])
        if not r:
            break
        seq.append([-c for c in r])
    return seq


def ev(p, x):
    s = Fraction(0)
    for c in reversed(p):
        s = s * x + c
    return s


def changes(seq, x):
    v = [ev(p, x) for p in seq]
    v = [s for s in v if s != 0]
    return sum(1 for a, b in zip(v, v[1:]) if (a > 0) != (b > 0))


def real_distinct(k, cs):
    """Exact integer discriminant test for m = 2, 3 (a fast filter before the Sturm count)."""
    if len(cs) == 2:
        b, c = cs
        return b * b - 4 * k * c > 0
    b, c, d = cs
    a = k
    return 18 * a * b * c * d - 4 * b ** 3 * d + b * b * c * c - 4 * a * c ** 3 - 27 * a * a * d * d > 0


def brute(m, k, Y):
    """Integer Q = k y^m + ..., m distinct real roots in (Y, 4), at most one root <= 0."""
    R = max(abs(Y), 4)
    from math import comb
    boxes = [range(-k * comb(m, i) * R ** i, k * comb(m, i) * R ** i + 1) for i in range(1, m + 1)]
    n = 0
    for cs in product(*boxes):  # cs = coefficients of y^{m-1} .. y^0
        at4 = sum(c * 4 ** (m - 1 - i) for i, c in enumerate(cs)) + k * 4 ** m
        atY = sum(c * Y ** (m - 1 - i) for i, c in enumerate(cs)) + k * Y ** m
        if at4 <= 0 or atY * (-1) ** m <= 0 or not real_distinct(k, cs):   # necessary signs first
            continue
        p = [Fraction(c) for c in reversed(cs)] + [Fraction(k)]
        if ev(p, Y) == 0 or ev(p, 4) == 0:
            continue
        seq = sturm(p)
        if len(seq[-1]) > 1:          # repeated root
            continue
        if len(seq) - 1 < m:          # gcd(p, p') non-constant
            continue
        if changes(seq, Fraction(Y)) - changes(seq, Fraction(4)) != m:
            continue
        if changes(seq, Fraction(Y)) - changes(seq, Fraction(0)) > 1:
            continue
        n += 1
    return n


@unittest.skipUnless(GCC, "needs gcc")
class NuSample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.exe = os.path.join(cls.tmp, "nu")
        subprocess.run([GCC, "-O2", "-o", cls.exe, os.path.join(HERE, "nu_sample.c"), "-lm"], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_nu(self, m, k, Y, paths=0, seed=0):
        out = subprocess.run([self.exe, str(m), str(k), str(Y), str(paths), str(seed)],
                             capture_output=True, text=True, check=True).stdout
        return json.loads(out)

    def test_matches_enum_q_raw_without_negative_root(self):
        known = {(4, 1): 35, (4, 2): 615, (4, 3): 3137, (5, 1): 67, (5, 2): 2093, (6, 1): 127, (7, 1): 225}
        for (m, k), n in known.items():
            self.assertEqual(self.run_nu(m, k, 0)["leaves"], n, (m, k))

    def test_matches_brute_force_with_negative_root(self):
        for m, k, Y in [(2, 1, -3), (2, 2, -3), (2, 3, -5), (3, 1, -2)]:
            self.assertEqual(self.run_nu(m, k, Y)["leaves"], brute(m, k, Y), (m, k, Y))

    def test_sampler_agrees_with_exact(self):
        ex = self.run_nu(4, 1, -5)
        sa = self.run_nu(4, 1, -5, paths=20000, seed=7)
        for key in ("nodes", "leaves"):
            self.assertLess(abs(sa[key] - ex[key]), 4 * sa[key + "_se"], key)
        self.assertEqual(sa["width"][0], ex["width"][0])   # the first level is exact in every path


@unittest.skipUnless(GCC, "needs gcc")
class NuIs(unittest.TestCase):
    M, K, Y = 4, 1, -5

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.exact_exe = os.path.join(cls.tmp, "nu")
        cls.exe = os.path.join(cls.tmp, "nu_is")
        subprocess.run([GCC, "-O2", "-o", cls.exact_exe, os.path.join(HERE, "nu_sample.c"), "-lm"], check=True)
        subprocess.run([GCC, "-O2", "-o", cls.exe, os.path.join(HERE, "nu_is.c"), "-lm"], check=True)
        out = subprocess.run([cls.exact_exe, str(cls.M), str(cls.K), str(cls.Y), "0", "0"],
                             capture_output=True, text=True, check=True).stdout
        cls.width = json.loads(out)["width"]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def table(self, name, J, rows):
        path = os.path.join(self.tmp, name)
        with open(path, "w") as f:
            f.write("%d 128\n" % J)
            for r in rows:
                f.write(" ".join("%g" % x for x in r) + "\n")
        return path

    def run_is(self, J, table="-", seed=3, env=None, check=True):
        p = subprocess.run([self.exe, str(self.M), str(self.K), str(self.Y), "500", "30", str(seed), str(J), table],
                           capture_output=True, text=True, env=dict(os.environ, **(env or {})))
        if check:
            self.assertEqual(p.returncode, 0, p.stderr)
            return json.loads(p.stdout)
        return p

    def test_unbiased_with_any_table(self):
        rnd = random.Random(5)
        for J in range(1, self.M + 1):
            exact = self.width[J - 1]
            tables = {"plain": "-",
                      "random": self.table("rn%d" % J, J, [[rnd.random() ** 4 for _ in range(128)] for _ in range(J)])}
            if J >= 2:
                tables["model"] = os.path.join(self.tmp, "model%d" % J)
                subprocess.run([sys.executable, os.path.join(HERE, "nu_table.py"), str(self.Y), str(J), "100", "1",
                                tables["model"]], check=True)
            for name, t in tables.items():
                d = self.run_is(J, t)
                self.assertEqual(len(d["reps_W"]), 30)
                if J == 1:
                    self.assertEqual(d["mean"], exact)   # one interval at the root: exact
                    continue
                self.assertLess(abs(d["mean"] - exact), 4 * d["se"], (J, name, d["mean"], d["se"], exact))

    def test_zero_floor_refused_and_reads_low(self):
        J = self.M
        shifted = self.table("sh", J, [[1 if b < 8 else 0 for b in range(128)] for _ in range(J)])
        self.assertEqual(self.run_is(J, shifted, env={"NU_FLOOR": "0"}, check=False).returncode, 2)
        d = self.run_is(J, shifted, env={"NU_FLOOR": "0", "NU_ALLOW_ZERO_FLOOR": "1"})
        self.assertLess(d["mean"], 0.5 * self.width[J - 1])


if __name__ == "__main__":
    unittest.main()
