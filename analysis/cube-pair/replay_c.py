#!/usr/bin/env python3
"""Replay enum_q's own cube-pair decisions (ENUM_Q_CUBE_PAIR) in exact arithmetic.

usage: python3 replay_c.py TRACE [TRACE ...]

TRACE is the file enum_q writes when run with ENUM_Q_CUBE_PAIR=1 or 2 and
ENUM_Q_CUBE_PAIR_TRACE=TRACE: one line per cp_cut call,

    CP mode t L n mask_in mask_out F0 E E_0..E_n A A_0..A_n V v_00..v_13

with E the enumerated coefficients, A = AZ_ (the coefficients of
G(z) = z^t Q(2+z+1/z)), F0 = cur_F0 and v_fi the floating value cp_cut compares
with -1e-5 for factor case f and charge pair i.

For every line this script, from the integers alone:
  1. checks A against E (A_n = sum_i (-1)^i C(2(t-i), n-i) E_i);
  2. rebuilds the exact two-case mask at every depth 1..n with the exact
     rational bound of astra/check_sample.py (kernel weights rounded down,
     logarithms and the ceiling rounded up, so an exact kill is a proven kill),
     generalised from depth t-4 to depth k: the moments m_1..m_k enter, the
     rest are dropped (each contributes <= 0);
  3. flags a WRONG PRUNE when enum_q's mask has a bit cleared that the exact
     mask still has set, at that depth or any earlier one, and also checks
     that each bit cleared at this call is cleared by the exact bound at this
     depth;
  4. reports how far the floating values v_fi are from the exact ones.

Prints one JSON summary line and exits 1 on any wrong prune or bad line.
"""
import json, math, os, sys
from fractions import Fraction
from math import comb

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'astra'))
import check_sample as ast            # ASTRA's exact rational kernel, ceiling and weights


def hexfloat(s):
    return float.fromhex(s)


def exact_tests(t, L, A1, cs, mask_prev):
    """Exact mask after the depth-k test, given Newton sums cs = [c_1..c_k] (scaled
    integers as in check_sample.verify) and the exact mask before it. Returns
    (mask, values) with values[f][i] the exact upper bound (Fraction) for each pick."""
    k = len(cs)
    D = t                                   # common scale L^(2D), D >= k
    h = [0] * 6
    for j, c in enumerate(cs, 1):
        w = ast.weight(2 * t, j) * ast.SCALE // 1
        w = w * L ** (2 * (D - j))
        m = 4 * (-1) ** j * c
        one = 2 * L ** j
        co = [2, 1, -1, -2, -1, 1][j % 6] * L ** j
        for i, v in enumerate((m * m, 2 * m * one, 2 * m * co, one * one, 2 * one * co, co * co)):
            h[i] += w * v
    alive = mask_prev
    values = [[None] * 4 for _ in range(2)]
    scale = 16 * L ** (2 * D)
    for f in (0, 1):
        for i, (l, u) in enumerate(ast.PICKS[f]):
            a, b = l + 1, u - 2 * f
            energy = h[0] + a * h[1] + b * h[2] + a * a * h[3] + a * b * h[4] + b * b * h[5]
            ceil = ast.ceiling(t, L, A1, f, l, u)
            values[f][i] = Fraction(ceil * scale - energy, scale * ast.SCALE)
        if alive & (1 << f):
            if any(v < 0 for v in values[f]):
                alive &= ~(1 << f)
    return alive, values


def newton_next(A, L, cs):
    k = len(cs) + 1
    c = -k * A[k] * L ** (k - 1) - sum(A[j] * cs[k - j - 1] * L ** (j - 1) for j in range(1, k))
    return c


def main(paths):
    st = dict(lines=0, depths={}, bit_kills=0, prunes=0, wrong_prunes=0, wrong_local=0,
              exact_kills_missed=0, a_mismatch=0, bad=0, max_f0_rel=0.0,
              max_value_gap=0.0, max_value_gap_padded=0.0, gap_by_depth={}, tightest_kill=None,
              cells=set(), examples=[])
    stack = []      # path cache: stack[k-1] = (A_k, c_k, exact mask after depth k)
    key = None
    for path in paths:
        for line in open(path):
            f = line.split()
            if not f or f[0] != 'CP':
                continue
            try:
                mode, t, L, n, m_in, m_out = map(int, f[1:7])
                F0 = hexfloat(f[7])
                iE, iA, iV = f.index('E'), f.index('A'), f.index('V')
                E = list(map(int, f[iE + 1:iA]))
                A = list(map(int, f[iA + 1:iV]))
                V = [hexfloat(x) for x in f[iV + 1:]]
                assert len(E) == len(A) == n + 1 and len(V) == 8
            except Exception as exc:
                st['bad'] += 1
                if len(st['examples']) < 10:
                    st['examples'].append(dict(bad_line=line[:200], err=str(exc)))
                continue
            st['lines'] += 1
            st['depths'][n] = st['depths'].get(n, 0) + 1
            st['cells'].add((t, L))
            # 1. A from E, independently of enum_q's running sums
            for k in range(n + 1):
                if A[k] != sum((-1) ** i * comb(2 * (t - i), k - i) * E[i] for i in range(k + 1)):
                    st['a_mismatch'] += 1
                    break
            # exact W (the F of the bound) vs enum_q's cur_F0
            W = Fraction(2 * (A[1] + L), L * L) - Fraction(4, L) - 1
            st['max_f0_rel'] = max(st['max_f0_rel'], abs(F0 - float(W)) / abs(float(W)))
            # 2. exact masks along the path (reuse the cached parent path when it matches)
            if key != (t, L) or len(stack) < n - 1 or any(stack[k][0] != A[k + 1] for k in range(n - 1)):
                stack = []
                key = (t, L)
            del stack[n - 1:]
            cs = [s[1] for s in stack]
            mask = stack[-1][2] if stack else 3
            for k in range(len(stack) + 1, n + 1):
                cs.append(newton_next(A, L, cs))
                mask, values = exact_tests(t, L, A[1], cs, mask)
                stack.append((A[k], cs[-1], mask))
            exact_in = stack[n - 2][2] if n >= 2 else 3
            exact_out = stack[n - 1][2]
            # values at this depth for this call (exact, all picks)
            _, values = exact_tests(t, L, A[1], cs, exact_in)
            # 3. soundness
            if exact_out & ~m_out:
                st['wrong_prunes'] += 1
                if len(st['examples']) < 10:
                    st['examples'].append(dict(kind='wrong_prune', t=t, L=L, n=n, A=A,
                                               c_mask=m_out, exact_mask=exact_out))
            killed_here = m_in & ~m_out
            for fbit in (0, 1):
                if killed_here & (1 << fbit):
                    st['bit_kills'] += 1
                    best = min(values[fbit])          # most negative exact bound among the picks
                    cur = st['tightest_kill']             # closest to 0 over all of enum_q's kills
                    st['tightest_kill'] = float(best) if cur is None else max(cur, float(best))
                    if best >= 0:
                        st['wrong_local'] += 1
                        if len(st['examples']) < 10:
                            st['examples'].append(dict(kind='wrong_local', t=t, L=L, n=n, A=A, f=fbit,
                                                       exact=[float(v) for v in values[fbit]],
                                                       c=V[4 * fbit:4 * fbit + 4]))
            if m_out & ~exact_out:
                st['exact_kills_missed'] += 1
            if m_out == 0 and m_in != 0 and mode == 2:
                st['prunes'] += 1
            # 4. floating values vs exact (enum_q pads F by 1e-6: J log(1+1e-6) more lenient)
            for fbit in (0, 1):
                for i, (l, u) in enumerate(ast.PICKS[fbit]):
                    v = V[4 * fbit + i]
                    if not math.isfinite(v):
                        continue
                    ex = float(values[fbit][i])
                    J = 2 * t - 2 * fbit + l + fbit * u
                    st['max_value_gap'] = max(st['max_value_gap'], abs(v - ex))
                    gap = abs(v - ex - J * math.log1p(1e-6))
                    st['max_value_gap_padded'] = max(st['max_value_gap_padded'], gap)
                    st['gap_by_depth'][n] = max(st['gap_by_depth'].get(n, 0.0), gap)
    st['cells'] = sorted(st['cells'])
    st['depths'] = dict(sorted(st['depths'].items()))
    st['gap_by_depth'] = {k: float('%.3g' % v) for k, v in sorted(st['gap_by_depth'].items())}
    print(json.dumps(st))
    ok = st['lines'] > 0 and not (st['wrong_prunes'] or st['wrong_local'] or st['a_mismatch'] or st['bad'])
    return 0 if ok else 1


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1:]))
