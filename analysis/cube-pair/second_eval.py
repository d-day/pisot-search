#!/usr/bin/env python3
"""Second, independent evaluator for the A1B0 cube-pair probe trace.

usage: python3 second_eval.py TRACEFILE [--max-lines N]

TRACEFILE is what enum_q writes with ENUM_Q_CUBE_PAIR_PROBE_A=1 and
ENUM_Q_CUBE_PAIR_PROBE_A_TRACE=TRACEFILE (line format in the docstring of replay_a.py):

    CPA t L mode n mask_in mask_out F0 E E_0..E_n A A_0..A_n V v_00..v_53

This module re-scores every line with 50-digit mpmath arithmetic, from the integers E alone.
It shares no code with astra_a/check_a.py or replay_a.py, so it is a check on them as well as
on enum_q. Only the formulas of astra_a/kernel_a.md (sections 1, 2 and 5) are common input.

For every line it:
  1. validates the line: field count, integer and hex-float parsing, finite values, mode
     A1B0 (A0 records are refused with an explicit error), t and L in the supported set,
     E_0 = L = A_0, A recomputed from E, masks inside the A1B0 tree, mask_out inside
     mask_in, four scores for each live bit and four '-' for each dead or A0 bit;
  2. checks F0 against the exact mass W = (2 A_1 - 4 L - L^2) / L^2 (positive integer
     numerator required) within 1e-12 relative;
  3. rebuilds both alive masks, mask_in (after depth n-1) and mask_out (after depth n),
     from the integer prefix, evaluating all four bits at every depth; a bit is cleared only
     when some pick's padded score is below -1e-5 by more than AMBIGUOUS (a proven kill);
  4. compares, for each live bit and pick, enum_q's float score with the padded score
     (mass padded by 1 + 1e-6, i.e. J log(1 + 1e-6) added once), and enum_q's mask rule
     (cleared iff some float score < -1e-5) with its own masks.

Prints one JSON summary and exits 1 on any malformed line, any coefficient or mass mismatch,
any unconfirmed kill, any mask that differs from the rebuilt one (in either direction), any
pick whose kill decision differs, any float score more than 1e-6 from the evaluator's, or an
empty trace. Scores within AMBIGUOUS of the threshold are counted as `ambiguous` and never
confirm a kill.

Error model: ASTRA's review bounds the score error at 50 digits below 1e-23 for t = 13, 14 and
L = 2..8 (conditional on mpmath's arithmetic). AMBIGUOUS = 1e-20 leaves room for that.
"""
import argparse
import json
import math
import sys
from fractions import Fraction
from functools import lru_cache
from math import comb

try:
    import mpmath
except ImportError:  # pragma: no cover
    sys.exit('second_eval.py needs mpmath (pip install mpmath)')

CTX = mpmath.MPContext()     # a private context: importing this module changes no global state
CTX.dps = 50
MPF = CTX.mpf

MODE_A0, MODE_A1B0 = 1, 5
TREE = 0x0F                                        # bits 0..3: a1f0 a1f1 b0f0 b0f1
NAMES = ('a1f0', 'a1f1', 'b0f0', 'b0f1')
BITS = (('A1', 0), ('A1', 1), ('B0', 0), ('B0', 1))
EPS_DELTA = {'A1': (1, 1), 'B0': (0, 0)}
# kernel_a.md section 5, in bit order, (lambda, mu)
PICKS = (((6, 0), (10, 28), (20, 0), (16, 16)),
         ((12, 20), (16, 10), (6, 24), (24, 4)),
         ((4, 2), (10, 28), (20, 0), (16, 16)),
         ((4, 4), (12, 20), (16, 10), (6, 24)))
COS3 = (Fraction(1), Fraction(1, 2), Fraction(-1, 2), Fraction(-1), Fraction(-1, 2), Fraction(1, 2))

SUPPORTED_T = range(13, 18)       # the probe's scope; the error budget is reviewed for t = 13, 14 only
SUPPORTED_L = range(2, 9)         # worker range at t = 13, 14 under the certified/claimed caps
N_V = 24                          # 6 bits x 4 picks; bits 4, 5 (A0) are '-' in A1B0 lines

THRESH = -MPF(1) / 100000
PAD = CTX.log(1 + MPF(1) / 10**6)
AMBIGUOUS = MPF(10) ** -20
GAP_LIMIT = 1e-6
F0_REL = 1e-12
H_TERMS, H_TAIL = 2000, 6         # direct terms, then geometric tail terms (zeta tails)


class LineError(ValueError):
    """A malformed or unsupported trace line."""


# ---- kernel weights ----------------------------------------------------------------------

@lru_cache(maxsize=None)
def _power_sum(p):
    return CTX.fsum(MPF(1) / MPF(i) ** p for i in range(1, H_TERMS + 1))


@lru_cache(maxsize=None)
def h_series(M, j):
    """sum_{i>=1} j^2 / (i (M^2 i^2 - j^2)), for 1 <= j <= M/2."""
    s = CTX.fsum(MPF(j * j) / (i * (M * M * i * i - j * j)) for i in range(1, H_TERMS + 1))
    x = MPF(j * j) / (M * M)
    for m in range(1, H_TAIL + 1):
        s += x ** m * (CTX.zeta(2 * m + 1) - _power_sum(2 * m + 1))
    return s


@lru_cache(maxsize=None)
def weight(M, k):
    """w_k = -kappa_k (kernel.md section 5) for 1 <= k < M."""
    return (max(MPF(0), MPF(1) / k - MPF(2) / M)
            + 2 * (M - k) * (h_series(M, min(k, M - k)) - h_series(M, 1)) / (M * M))


def offset(b, i, k):
    """Exact offset of s_k c_k: eps s_k + (delta + lambda)/2 + (mu/2 - f) cos(k pi / 3)."""
    case, f = BITS[b]
    eps, delta = EPS_DELTA[case]
    lam, mu = PICKS[b][i]
    s = (-1) ** k
    return eps * s + Fraction(delta + lam, 2) + (Fraction(mu, 2) - f) * COS3[k % 6]


def _xlog(c, x):
    return MPF(0) if c == 0 else c * CTX.log(x)


@lru_cache(maxsize=None)
def constant(t, L, A1, b, i):
    """(padded score before any moment term, J) for bit b, pick i (kernel_a.md section 2)."""
    case, f = BITS[b]
    eps, delta = EPS_DELTA[case]
    lam, mu = PICKS[b][i]
    M = 2 * t
    num = 2 * A1 - 4 * L - L * L
    if num <= 0:
        raise LineError(f'mass numerator 2*A1-4L-L^2 = {num} is not positive')
    W = MPF(num) / (L * L)
    N = M + eps - 2 * f
    D = M + eps + delta + 2
    J = N + delta * lam + f * mu
    U = D + N + lam + mu - J
    a, bb = delta + lam, 2 * f + mu
    T = N + MPF(a + bb) / 2
    S = MPF(a * a) / 4 + MPF(bb * bb) / 8
    I = MPF(bb * bb) * CTX.log(3) / 16
    E = (_xlog(lam, lam) if delta else -lam * CTX.log(2))
    E += _xlog(mu, mu * CTX.sqrt(3) / 2) if f else -eps * mu * CTX.log(3) / 2
    H1 = h_series(M, 1)
    v = 1 - CTX.log(M) + H1
    p = (v + CTX.log(M)) / M
    B = p * T * T - v * (N + S) - I + U * CTX.log(L) + J * CTX.log(L * W / J) + E
    return B + J * PAD, J


# ---- exact Newton sums and the scores along a prefix -------------------------------------

@lru_cache(maxsize=1 << 16)
def node(t, A):
    """For the prefix A = (A_0..A_n): (Newton sums c_1..c_n, moment sums[b][i] through depth n,
    scores[b][i] at depth n, proven alive mask after depth n, ambiguous (b, i) at depth n).
    Depth 0 is the full tree with no scores."""
    n = len(A) - 1
    if n == 0:
        return (), ((MPF(0),) * 4,) * 4, None, TREE, ()
    cs, prev, _, mask, _ = node(t, A[:-1])
    c = Fraction(-n * A[n] - sum(A[i] * cs[n - i - 1] for i in range(1, n)), A[0])
    cs = cs + (c,)
    w = weight(2 * t, n)
    sums, scores, ambiguous = [], [], []
    for b in range(4):
        srow, row = [], []
        for i in range(4):
            acc = prev[b][i] + w * _sq((-1) ** n * c + offset(b, i, n))
            sc = constant(t, A[0], A[1], b, i)[0] - acc
            srow.append(acc)
            row.append(sc)
            if abs(sc - THRESH) <= AMBIGUOUS:
                ambiguous.append((b, i))
            elif sc < THRESH:
                mask &= ~(1 << b)
        sums.append(tuple(srow))
        scores.append(tuple(row))
    return cs, tuple(sums), tuple(scores), mask, tuple(ambiguous)


def _sq(y):
    y = MPF(y.numerator) / y.denominator
    return y * y


# ---- line parsing ------------------------------------------------------------------------

def _int(s, what):
    try:
        return int(s)
    except ValueError:
        raise LineError(f'{what} is not an integer: {s!r}') from None


def _hex(s, what):
    try:
        x = float.fromhex(s)
    except ValueError:
        raise LineError(f'{what} is not a hex float: {s!r}') from None
    except OverflowError:
        raise LineError(f'{what} is too large for a double: {s!r}') from None
    if not math.isfinite(x):
        raise LineError(f'{what} is not finite: {s!r}')
    return x


def parse(line):
    """Validated record of one CPA line; raises LineError."""
    f = line.split()
    if len(f) < 8 or f[0] != 'CPA':
        raise LineError('not a CPA line')
    t, L, mode, n, m_in, m_out = (_int(x, k) for x, k in zip(f[1:7], ('t', 'L', 'mode', 'n', 'mask_in', 'mask_out')))
    if mode == MODE_A0:
        raise LineError('A0 record (mode 1): this evaluator checks A1B0 lines only')
    if mode != MODE_A1B0:
        raise LineError(f'invalid mode {mode}')
    if t not in SUPPORTED_T:
        raise LineError(f't = {t} outside {SUPPORTED_T.start}..{SUPPORTED_T.stop - 1}')
    if L not in SUPPORTED_L:
        raise LineError(f'L = {L} outside {SUPPORTED_L.start}..{SUPPORTED_L.stop - 1}')
    if not 1 <= n < t:
        raise LineError(f'depth n = {n} outside 1..t-1')
    if len(f) != 2 * n + 37:
        raise LineError(f'{len(f)} fields, expected {2 * n + 37} for n = {n}')
    iE, iA, iV = 8, 10 + n, 12 + 2 * n
    if f[iE] != 'E' or f[iA] != 'A' or f[iV] != 'V':
        raise LineError('E, A or V marker missing or misplaced')
    F0 = _hex(f[7], 'F0')
    E = [_int(x, 'E') for x in f[iE + 1:iA]]
    A = tuple(_int(x, 'A') for x in f[iA + 1:iV])
    if E[0] != L or A[0] != L:
        raise LineError(f'E_0 = {E[0]}, A_0 = {A[0]}, L = {L} differ')
    if not (0 < m_in <= TREE) or m_out & ~m_in or m_out < 0:
        raise LineError(f'masks {m_in}/{m_out} outside the A1B0 tree or mask_out not inside mask_in')
    raw = f[iV + 1:]
    V = []
    for b in range(6):
        live = b < 4 and m_in >> b & 1
        for i in range(4):
            s = raw[4 * b + i]
            if live:
                if s == '-':
                    raise LineError(f'live bit {b} pick {i} has no score')
                V.append(_hex(s, f'score {b}.{i}'))
            else:
                if s != '-':
                    raise LineError(f'inactive slot {b}.{i} holds {s!r}, expected -')
                V.append(None)
    return dict(t=t, L=L, n=n, m_in=m_in, m_out=m_out, F0=F0, E=E, A=A, V=V)


# ---- evaluation --------------------------------------------------------------------------

def _new_summary():
    return dict(lines=0, bad=0, a_mismatch=0, f0_mismatch=0, bit_kills=0, confirmed_kills=0,
                unconfirmed_kills=0, mask_in_wrong=0, mask_out_wrong=0, c_rule_mismatch=0,
                pick_disagree=0, gap_failures=0, ambiguous=0, picks=0, max_gap=0.0,
                min_guard=None, depths={}, examples=[])


def evaluate(lines, max_lines=None):
    """Check an iterable of trace lines; returns the summary dict (see module docstring)."""
    st = _new_summary()

    def example(**kw):
        if len(st['examples']) < 10:
            st['examples'].append(kw)

    seen = 0
    for raw in lines:
        if not raw.strip():
            continue
        if max_lines is not None and seen >= max_lines:
            break
        seen += 1
        try:
            r = parse(raw)
            t, L, n, A, E = r['t'], r['L'], r['n'], r['A'], r['E']
            if any(A[k] != sum((-1) ** i * comb(2 * (t - i), k - i) * E[i] for i in range(k + 1))
                   for k in range(n + 1)):
                st['a_mismatch'] += 1
                example(kind='a_mismatch', E=E, A=list(A))
                continue
            _, _, scores, exp_out, amb = node(t, A)
            Wf = float(Fraction(2 * A[1] - 4 * L - L * L, L * L))
        except (LineError, OverflowError) as exc:
            st['bad'] += 1
            example(kind='bad_line', line=raw[:160].rstrip(), err=str(exc))
            continue
        st['lines'] += 1
        st['depths'][n] = st['depths'].get(n, 0) + 1
        m_in, m_out, V = r['m_in'], r['m_out'], r['V']
        W = Fraction(2 * A[1] - 4 * L - L * L, L * L)
        if abs(r['F0'] - Wf) > F0_REL * abs(Wf):
            st['f0_mismatch'] += 1
            example(kind='f0_mismatch', E=E, F0=r['F0'], W=str(W))
        exp_in = node(t, A[:-1])[3]
        if m_in != exp_in:
            st['mask_in_wrong'] += 1
            example(kind='mask_in_wrong', E=E, mask_in=m_in, rebuilt=exp_in)
        if m_out != (exp_out & m_in):
            st['mask_out_wrong'] += 1
            example(kind='mask_out_wrong', E=E, mask_out=m_out, rebuilt=exp_out & m_in)
        amb = set(amb)
        for b in range(4):
            if not m_in >> b & 1:
                continue
            killed_by_c = not m_out >> b & 1
            c_rule = any(V[4 * b + i] < -1e-5 for i in range(4))
            if c_rule != killed_by_c:
                st['c_rule_mismatch'] += 1
                example(kind='c_rule_mismatch', E=E, bit=NAMES[b], V=V[4 * b:4 * b + 4], mask_out=m_out)
            proven = [i for i in range(4) if (b, i) not in amb and scores[b][i] < THRESH]
            if killed_by_c:
                st['bit_kills'] += 1
                if proven:
                    st['confirmed_kills'] += 1
                else:
                    st['unconfirmed_kills'] += 1
                    example(kind='unconfirmed_kill', E=E, bit=NAMES[b],
                            exact=[float(x) for x in scores[b]], c=V[4 * b:4 * b + 4])
            for i in range(4):
                st['picks'] += 1
                ex, v = scores[b][i], V[4 * b + i]
                guard = float(abs(ex - THRESH))
                st['min_guard'] = guard if st['min_guard'] is None else min(st['min_guard'], guard)
                if (b, i) in amb:
                    st['ambiguous'] += 1
                elif (v < -1e-5) != (ex < THRESH):
                    st['pick_disagree'] += 1
                    example(kind='pick_disagree', E=E, bit=NAMES[b], pick=i, c=v, exact=float(ex))
                gap = float(abs(MPF(v) - ex))
                st['max_gap'] = max(st['max_gap'], gap)
                if gap > GAP_LIMIT:
                    st['gap_failures'] += 1
                    example(kind='gap', E=E, bit=NAMES[b], pick=i, c=v, exact=float(ex), gap=gap)
    st['depths'] = dict(sorted(st['depths'].items()))
    st['ok'] = ok(st)
    return st


FAILURES = ('bad', 'a_mismatch', 'f0_mismatch', 'unconfirmed_kills', 'mask_in_wrong',
            'mask_out_wrong', 'c_rule_mismatch', 'pick_disagree', 'gap_failures')


def ok(st):
    return st['lines'] > 0 and not any(st[k] for k in FAILURES) and st['max_gap'] <= GAP_LIMIT


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('trace')
    ap.add_argument('--max-lines', type=int, default=None, help='stop after N non-blank lines')
    args = ap.parse_args(argv)
    with open(args.trace) as fh:
        st = evaluate(fh, args.max_lines)
    print(json.dumps(st))
    return 0 if st['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
