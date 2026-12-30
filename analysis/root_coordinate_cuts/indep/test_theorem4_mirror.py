"""Local exact algebra checks for Theorem 4 and the section 9 mirror identity."""
from collections import Counter
from fractions import Fraction
from itertools import combinations_with_replacement, product
from math import prod
from pathlib import Path
import re
import unittest

from test_circle import divide, inside, mul, strip, unlift, value


def abs_resultant(q, w):
    """Absolute Sylvester determinant by fraction-free elimination, low powers first."""
    t, m = len(q)-1, len(w)-1
    rows = [[0]*j + p + [0]*(n-1-j) for p, n in ((q, m), (w, t)) for j in range(n)]
    prev = 1
    for i in range(t+m-1):
        k = next((k for k in range(i, t+m) if rows[k][i]), None)
        if k is None:
            return 0
        rows[i], rows[k] = rows[k], rows[i]
        pivot = rows[i][i]
        for r in rows[i+1:]:
            for j in range(i+1, t+m):
                r[j], rem = divmod(pivot*r[j] - r[i]*rows[i][j], prev)
                if rem:
                    raise ArithmeticError("inexact determinant division")
        prev = pivot
    return abs(rows[-1][-1])


def unit_pairs():
    """Reuse the disk test and coordinate conversion, without certificate code."""
    for d in range(3, 8):
        for s in (-1, 1):
            e = int(s == 1)
            delta = (d-e) % 2
            case = ('A' if e else 'B') + str(delta)
            for mid in product(range(-2, 3), repeat=d-1):
                p = [s, *mid, 1]
                if sum(p) >= 0 or inside(p) != d-1:
                    continue
                h = [s*b-a for a, b in zip(p, reversed(p))][1:-1]
                w = [s*b+a for a, b in zip(p, reversed(p))]
                for flag, site in ((e, 1), (delta, -1)):
                    if flag:
                        h = strip(h, site)
                    else:
                        w = strip(w, site)
                yield case, list(map(int, unlift(h))), list(map(int, unlift(w)))


def root_product(q, w):
    """Evaluate product W(y_i) by reducing W mod Q and using Vieta, t <= 2."""
    if len(q) == 1:
        return 1
    _, rem = divide(w, q)
    if len(q) == 2:
        return rem[0]
    a, b = rem
    c, u, leading = q
    return a*a + Fraction(c*b*b-u*a*b, leading)


def table(crate):
    path = Path(__file__).resolve().parents[3] / 'rust' / crate / 'src' / 'table.rs'
    raw = path.read_text(encoding='utf8').split('const RAW:')[1].split('];')[0]
    rows = re.findall(r'\("(c\d+)", &\[([^]]+)\], (?:true|false)\)', raw)
    return {name: tuple(map(int, coeffs.split(',')))[::-1] for name, coeffs in rows}


def root_cells(p):
    """Sign changes in open dyadic cells prove the full ordered list by degree."""
    scale = 128
    signs = []
    for k in range(4*scale+1):
        v = sum(a*k**j * scale**(len(p)-1-j) for j, a in enumerate(p))
        if v == 0:
            raise ValueError("grid point is a root")
        signs.append(v > 0)
    return [k for k in range(4*scale) if signs[k] != signs[k+1]]


class TheoremAndMirror(unittest.TestCase):
    def test_units(self):
        counts, odd, integer = Counter(), Counter(), Counter()
        for case, q, w in unit_pairs():
            t, m = len(q)-1, len(w)-1
            self.assertEqual(m, t + (case[0] == 'A') + int(case[1]))
            self.assertGreater(q[-1], 0)
            self.assertEqual(w[-1], 2)
            res = abs_resultant(q, w)
            self.assertEqual(res, q[-1]**m * abs(root_product(q, w)))
            n, rem = divmod(res, 2**(t-(case == 'B0')))
            self.assertEqual(rem, 0, (case, q, w))
            self.assertGreater(n, 0, (case, q, w))
            counts[case, t, q[-1]] += 1
            odd[case] += n % 2
            integer[case] += any(value(q, j) == 0 for j in (1, 2, 3))
        self.assertEqual(sum(counts.values()), 593)
        self.assertEqual(odd, dict(A0=66, A1=40, B0=57, B1=188))
        for case in ('A0', 'A1', 'B0', 'B1'):
            cells = [(t, L) for c, t, L in counts if c == case]
            total = sum(counts[case, t, L] for t, L in cells)
            self.assertGreater(odd[case], 0)
            print(case, total, 'odd n', odd[case], 'integer root', integer[case],
                  't', sorted({t for t, L in cells}), 'L', sorted({L for t, L in cells}))

    def test_b0_examples(self):
        # Q = y-2 and V = 2y-5 from the quartic unit, then a shared root.
        self.assertEqual(inside([-1, 0, 0, -1, 1]), 3)
        for q, w, expected in (([-2, 1], [-5, 2], 1), ([-4, 2], [-4, 2], 0)):
            self.assertEqual([a % 2 for a in q+[0]], [a % 2 for a in [0]+w])
            self.assertEqual(abs_resultant(q, w), expected)

    def test_integer_roots(self):
        counts = Counter()
        for case in ('A0', 'A1', 'B0', 'B1'):
            for t in range(int(case == 'B0'), 4):
                m = t + (case[0] == 'A') + int(case[1])
                for ys in combinations_with_replacement((1, 2, 3), t):
                    for L in range(1, 5):
                        q = [L]
                        for y in ys:
                            q = mul(q, [-y, 1])
                        for low in product((-1, 0, 1), repeat=m):
                            w = [*low, 2]
                            left = [0]*int(case == 'A1') + q
                            right = [0]*int(case == 'B0') + w
                            # The aligned degrees differ by one. W leads with 2.
                            if [a % 2 for a in left] != [a % 2 for a in right[:-1]]:
                                continue
                            res = abs_resultant(q, w)
                            direct = L**m * abs(prod(value(w, y) for y in ys))
                            self.assertEqual(res, direct, (case, q, w))
                            self.assertEqual(res % 2**(t-(case == 'B0')), 0)
                            counts['shared' if res == 0 else 'coprime'] += 1
                            if len(set(ys)) < t:
                                counts['repeated'] += 1
        print(dict(counts))
        self.assertEqual(counts, dict(coprime=824, shared=122, repeated=688))

    def test_mirrors(self):
        polys = table('certcheck')
        self.assertEqual(polys, table('certcheck-fast'))
        pairs = [(5, 10), (7, 14), (9, 18), (11, 22), (13, 26), (15, 30), (21, 42)]
        expected = {f'c{i}': f'c{j}' for a, b in pairs for i, j in ((a, b), (b, a))}
        expected.update({f'c{i}': f'c{i}' for i in (8, 12, 16, 20, 24, 28, 36)})
        expected.update(c17=None, c19=None)
        self.assertEqual(set(polys), set(expected))
        cells = {name: root_cells(p) for name, p in polys.items()}
        for name, p in polys.items():
            d = len(p)-1
            self.assertEqual(len(cells[name]), d)
            # d+1 distinct integer evaluations decide equality in degree <= d.
            matches = [key for key, q in polys.items() if len(q) == len(p)
                       and all(value(q, i) == (-1)**d * value(p, 4-i) for i in range(d+1))]
            partner = expected[name]
            self.assertEqual(matches, [partner] if partner else [], name)
            if partner:
                self.assertEqual(cells[partner], [511-k for k in reversed(cells[name])])
        # b_0 = -1 in degree four: the printed cubic index underestimates.
        self.assertLess(cells['c15'][2]+1, cells['c15'][3])
        print('Table polynomials', len(polys), 'roots', sum(map(len, cells.values())))


if __name__ == '__main__':
    unittest.main()
