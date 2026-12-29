#!/usr/bin/env python3
"""Replay the A1B0/A0 count-only probe's decisions (ENUM_Q_CUBE_PAIR_PROBE_A) in exact arithmetic.

usage: python3 replay_a.py TRACE [TRACE ...]

TRACE is the file enum_q writes when run with ENUM_Q_CUBE_PAIR_PROBE_A=1 and
ENUM_Q_CUBE_PAIR_PROBE_A_TRACE=TRACE: one line per cpa_step call on a prefix whose
mask was not yet empty,

    CPA t L mode n mask_in mask_out F0 E E_0..E_n A A_0..A_n V v_00..v_53

with E the enumerated coefficients, A = AZ_ (the coefficients of G(z) = z^t Q(2+z+1/z)),
F0 = cur_F0, and v_bi the floating score cpa_step compares with -1e-5 for bit b and
charge pair i ('-' when bit b was already clear). Bits: 0 a1f0, 1 a1f1, 2 b0f0, 3 b0f1,
4 a0f0, 5 a0f1.

For every line this script, from the integers alone:
  1. checks A against E (A_k = sum_i (-1)^i C(2(t-i), k-i) E_i) and cur_F0 against the
     exact mass W of kernel_a.md section 1;
  2. computes, with astra_a/check_a.py (ASTRA's rational checker: logarithms and kernel
     weights enclosed in rational intervals), an exact interval for every bit's score at
     every depth 1..n, with the mass padded by 1 + 1e-6 exactly as enum_q pads it. The
     constant comes from check_a.scores; the moment terms are added along the depth-first
     path so that each line costs a few exact operations; the first 20 lines and every
     250th are also recomputed in full by check_a.scores and must agree exactly;
  3. rebuilds the exact mask along the path (a bit is cleared only when an exact upper
     bound is below -1e-5, so an exact kill is a proven kill) and flags
       - UNCONFIRMED KILL: a bit enum_q cleared at this call that no exact score clears;
       - WRONG MASK: a bit clear in enum_q's mask but set in the exact mask;
       - missed kill (harmless): a bit enum_q keeps that the exact bound clears;
  4. reports how far the floating scores are from the exact ones;
  5. recounts enum_q's cpa_hits_*, cpa_kill and cpa_dead_* (totals and _<n>) from the
     masks in the trace, for comparison with its summary line ("counts"; nonzero only).

Prints one JSON summary line and exits 1 on any unconfirmed kill, wrong mask, bad line,
coefficient mismatch, full-check difference, or a score gap above 1e-6.
"""
import json
import math
import os
import sys
from fractions import Fraction as Q
from functools import lru_cache
from math import comb

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'astra_a'))
import check_a  # noqa: E402  ASTRA's exact kernel (needs assertions on)

BITS = (('A1', 0), ('A1', 1), ('B0', 0), ('B0', 1), ('A0', 0), ('A0', 1))
NAMES = ('a1f0', 'a1f1', 'b0f0', 'b0f1', 'a0f0', 'a0f1')
MODE_A0, MODE_A1B0 = 1, 5
TREE = {MODE_A1B0: 0x0F, MODE_A0: 0x30}
THRESH = -Q(1, 100000)
PAD = check_a.ln(Q(1000001, 1000000))           # enclosure of log(1 + 1e-6)
GAP_LIMIT = 1e-6


FULL_EVERY = 250        # every 250th line (and the first 20) is also replayed in full by check_a.scores


def moment(case, f, lam, mu, k, ck):
    """Charged moment m_k + q_k of kernel_a.md section 2 (keep +1): check_a.scores' formula."""
    eps, delta = {'A1': (1, 1), 'B0': (0, 0), 'A0': (1, 0)}[case]
    s = (-1) ** k
    return s * ck + eps * s + Q(delta + lam, 2) + (Q(mu, 2) - f) * check_a.cos3(k)


@lru_cache(maxsize=None)
def constant(t, L, A1, b, i):
    """Exact enclosure of bit b, pick i's padded score before any moment term is subtracted.

    Taken from check_a.scores at depth 1 by adding its own k = 1 term back (exact rationals)."""
    case, f = BITS[b]
    lam, mu = check_a.PICKS[case, f][i]
    lo1, hi1, J = next(check_a.scores(t, [L, A1], case, f, lam, mu))
    wl, wh = check_a.weights(2 * t, 1)
    y = moment(case, f, lam, mu, 1, Q(-A1, L))
    return lo1 + wh * y * y + J * PAD[0], hi1 + wl * y * y + J * PAD[1]


def full_scores(t, A, b):
    """[(lo, hi) padded per pick] at the last depth, straight from check_a.scores."""
    case, f = BITS[b]
    out = []
    for lam, mu in check_a.PICKS[case, f]:
        *_, (lo, hi, J) = check_a.scores(t, list(A), case, f, lam, mu)
        out.append((lo + J * PAD[0], hi + J * PAD[1]))
    return out


class Path:
    """Exact data along the current path of the depth-first trace: stack[k-1] holds depth k."""

    def __init__(self):
        self.key, self.stack = None, []

    def extend(self, t, L, mode, A):
        """[(c_k, {b: [(lo, hi) per pick]}, exact mask)] for depths 1..n of prefix A."""
        n = len(A) - 1
        if self.key != (t, L, mode):
            self.key, self.stack = (t, L, mode), []
        keep = 0
        while keep < min(n, len(self.stack)) and self.stack[keep][0] == A[keep + 1]:
            keep += 1
        del self.stack[keep:]
        for k in range(keep + 1, n + 1):
            cs = [e[1] for e in self.stack]
            c = (-k * A[k] - sum(A[i] * cs[k - i - 1] for i in range(1, k))) / Q(A[0])
            prev = self.stack[-1] if self.stack else None
            mask = prev[4] if prev else TREE[mode]
            wl, wh = check_a.weights(2 * t, k)
            sums, scores = {}, {}
            for b in range(6):
                if not TREE[mode] >> b & 1:
                    continue
                case, f = BITS[b]
                sums[b], scores[b] = [], []
                for i, (lam, mu) in enumerate(check_a.PICKS[case, f]):
                    y = moment(case, f, lam, mu, k, c)
                    slo, shi = prev[2][b][i] if prev else (Q(0), Q(0))
                    slo, shi = slo + wl * y * y, shi + wh * y * y
                    sums[b].append((slo, shi))
                    lo0, hi0 = constant(t, L, A[1], b, i)
                    scores[b].append((lo0 - shi, hi0 - slo))
                if any(hi < THRESH for lo, hi in scores[b]):
                    mask &= ~(1 << b)
            self.stack.append((A[k], c, sums, scores, mask))
        return self.stack


def main(paths):
    st = dict(lines=0, depths={}, cells=set(), bit_kills=0, prefix_kills=0,
              unconfirmed_kills=0, wrong_masks=0, missed_kills=0, undecided=0,
              pick_sign_disagree=0, a_mismatch=0, f0_mismatch=0, bad=0,
              full_checks=0, full_check_fail=0, max_enclosure_width=0.0,
              max_value_gap=0.0, gap_by_depth={}, tightest_kill=None, loosest_keep=None,
              kills_by_bit={n: 0 for n in NAMES}, kills_by_pick={}, sole_by_pick={}, counts={}, examples=[])
    counts = st['counts']

    def count(name, n):
        for key in (name, f'{name}_{n}'):
            counts[key] = counts.get(key, 0) + 1

    def example(**kw):
        if len(st['examples']) < 10:
            st['examples'].append(kw)

    path = Path()
    for name in paths:
        for line in open(name):
            f = line.split()
            if not f or f[0] != 'CPA':
                continue
            try:
                t, L, mode, n, m_in, m_out = map(int, f[1:7])
                F0 = float.fromhex(f[7])
                iE, iA, iV = f.index('E'), f.index('A'), f.index('V')
                E = list(map(int, f[iE + 1:iA]))
                A = tuple(map(int, f[iA + 1:iV]))
                V = [None if x == '-' else float.fromhex(x) for x in f[iV + 1:]]
                assert len(E) == len(A) == n + 1 and len(V) == 24 and mode in TREE
                assert 1 <= n < t and E[0] == L == A[0] and m_in and not (m_in & ~TREE[mode])
                assert all((V[4 * b] is None) == (not m_in >> b & 1) for b in range(6))
            except Exception as exc:  # noqa: BLE001
                st['bad'] += 1
                example(kind='bad_line', line=line[:200], err=repr(exc))
                continue
            st['lines'] += 1
            st['depths'][n] = st['depths'].get(n, 0) + 1
            st['cells'].add((t, L, mode))
            # 1. G from E, independently of enum_q's running sums; W from the integers
            if any(A[k] != sum((-1) ** i * comb(2 * (t - i), k - i) * E[i] for i in range(k + 1))
                   for k in range(n + 1)):
                st['a_mismatch'] += 1
                example(kind='a_mismatch', t=t, L=L, n=n, E=E, A=list(A))
                continue
            W = check_a.mass('A0' if mode == MODE_A0 else 'A1', L, A[1])
            if abs(F0 - float(W)) > 1e-12 * max(1.0, abs(float(W))):
                st['f0_mismatch'] += 1
                example(kind='f0_mismatch', t=t, L=L, n=n, F0=F0, W=str(W))
            # 2-3. exact masks along the path (depth 1..n), kills at this call
            stack = path.extend(t, L, mode, A)
            exact, here_all = stack[n - 1][4], stack[n - 1][3]
            if st['lines'] <= 20 or st['lines'] % FULL_EVERY == 0:
                st['full_checks'] += 1
                for b in here_all:
                    if m_in >> b & 1 and full_scores(t, A, b) != here_all[b]:
                        st['full_check_fail'] += 1
                        example(kind='full_check_fail', t=t, L=L, n=n, E=E, bit=NAMES[b])
            if exact & ~m_out:
                st['wrong_masks'] += 1
                example(kind='wrong_mask', t=t, L=L, n=n, E=E, c_mask=m_out, exact_mask=exact)
            if m_out & ~exact:
                st['missed_kills'] += 1
            if m_out == 0:
                st['prefix_kills'] += 1
            # 5. enum_q's own counters, recounted from the trace's masks (one line per tested prefix)
            for b in range(6):
                if (m_in & ~m_out) >> b & 1:
                    count('cpa_hits_' + NAMES[b], n)
            if m_out == 0:
                count('cpa_kill', n)
            elif mode == MODE_A1B0:
                if m_in & 0x3 and not m_out & 0x3:
                    count('cpa_dead_a1', n)
                if m_in & 0xC and not m_out & 0xC:
                    count('cpa_dead_b0', n)
            for b in range(6):
                if not m_in >> b & 1:
                    continue
                here = here_all[b]
                width = max(float(hi - lo) for lo, hi in here)
                st['max_enclosure_width'] = max(st['max_enclosure_width'], width)
                best_hi = min(hi for lo, hi in here)
                if any(lo < THRESH <= hi for lo, hi in here):
                    st['undecided'] += 1
                if not m_out >> b & 1:              # enum_q cleared bit b at this call
                    st['bit_kills'] += 1
                    st['kills_by_bit'][NAMES[b]] += 1
                    sure = [i for i, (lo, hi) in enumerate(here) if hi < THRESH]   # picks that decide it
                    for i in sure:
                        key = f'{NAMES[b]}:{i}'
                        st['kills_by_pick'][key] = st['kills_by_pick'].get(key, 0) + 1
                        if len(sure) == 1:
                            st['sole_by_pick'][key] = st['sole_by_pick'].get(key, 0) + 1
                    cur = st['tightest_kill']
                    st['tightest_kill'] = float(best_hi) if cur is None else max(cur, float(best_hi))
                    if not best_hi < THRESH:
                        st['unconfirmed_kills'] += 1
                        example(kind='unconfirmed_kill', t=t, L=L, n=n, E=E, bit=NAMES[b],
                                exact=[[float(lo), float(hi)] for lo, hi in here],
                                c=V[4 * b:4 * b + 4])
                else:
                    best_lo = min(lo for lo, hi in here)
                    cur = st['loosest_keep']
                    st['loosest_keep'] = float(best_lo) if cur is None else min(cur, float(best_lo))
                # 4. floating scores against the exact enclosures, pick by pick
                for i, (lo, hi) in enumerate(here):
                    v = V[4 * b + i]
                    if not math.isfinite(v):
                        continue
                    gap = float(max(Q(0), lo - Q(v), Q(v) - hi))   # exact, no rounding
                    st['max_value_gap'] = max(st['max_value_gap'], gap)
                    st['gap_by_depth'][n] = max(st['gap_by_depth'].get(n, 0.0), gap)
                    if (v < -1e-5) != (hi < THRESH):
                        st['pick_sign_disagree'] += 1
    st['cells'] = sorted(st['cells'])
    st['depths'] = dict(sorted(st['depths'].items()))
    st['gap_by_depth'] = {k: float('%.3g' % v) for k, v in sorted(st['gap_by_depth'].items())}
    print(json.dumps(st))
    ok = st['lines'] > 0 and not (st['unconfirmed_kills'] or st['wrong_masks'] or st['bad']
                                  or st['a_mismatch'] or st['f0_mismatch'] or st['full_check_fail']
                                  or st['max_value_gap'] > GAP_LIMIT)
    return 0 if ok else 1


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1:]))
