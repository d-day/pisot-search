#!/usr/bin/env python3
"""Build the known-answer controls for comparing the two Astra walks (docs/TEST_RUNS.md).

A survivor run only ever answers "nothing found", so it cannot show that a walk keeps a real Pisot
polynomial. These rows can: each comes from a polynomial P that is Pisot. Lines have the format
check_run.py reads, plus "k" (the trace of P is -k; left out when it is 2) and "P" (for the reader).

  planted    the first PLANTED polynomials of analysis/astra/planted_check.py's sources (SOURCES below)
             that have t >= 2, degree <= MAX_DEGREE and a reference walk (verify.check, the caps of
             recertify.py) that finishes with P among its candidates. Known answer: FOUND.
             The fast walk is not consulted, so a row is never left out because that walk fails on it.
  degree 16  the McKee-Smyth polynomial of trace -1, k = 1. Known answer: FOUND.
  degree 38  the known polynomial of trace -2 (A17, delta 1, L = 1). It has no known answer here: the walk
             may stop at its cap, so two runs are compared on it but it need not come back FOUND.

  python3 analysis/survivor_budgets/make_walk_controls.py            # rewrites the file, about 15 seconds
  python3 analysis/survivor_budgets/make_walk_controls.py --check    # exits 1 if it would change

Data only: nothing here changes the search, the ledger or what is certified.
"""
import argparse
import json
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'astra'))
import planted_check  # noqa: E402
import verify  # noqa: E402

OUT = os.path.join(HERE, 'walk_controls_2026-12-27.jsonl')
SOURCES = {'coef': 1, 'random': 6000, 'seed': 1, 'family_n': 24}
PLANTED = 200
MAX_DEGREE = 16
WALK_CAPS = {'A': 20_000, 'B': 2_000}       # recertify.ASTRA_CAP_A and _B (a test holds them together)
P16 = [1, 1, -1, -4, -6, -7, -7, -7, -6, -4, -2, -1, 0, 1, 2, 2, 1]


def degree_38():
    """[11][13] P16 - z A [24], with A = [2][3][5][7] (docs/Pisot-family-conjecture.md)."""
    A = [1]
    for p in (2, 3, 5, 7):
        A = verify.mul(A, [1] * p)
    big = verify.mul(P16, verify.mul([1] * 11, [1] * 13))
    return [x - y for x, y in zip(big, [0] + verify.mul(A, [1] * 24) + [0])]


def row(P, known):
    case, delta, Q, k = planted_check.setup(P)
    return {'case': case, 't': len(Q) - 1, 'delta': delta, 'L': Q[0], 'Q': Q, **({'k': k} if k != 2 else {}),
            **({'status': known} if known else {}), 'P': P}


def keeps(r):
    """The reference walk finishes on this row and P is among what it leaves."""
    info = {}
    try:
        verify.check(r['case'], r['delta'], r['Q'], k=r.get('k', 2), max_prefixes=WALK_CAPS[r['case']], info=info)
    except Exception:       # as pisot_solver: the walk gives no answer here
        return False
    return bool(info.get('complete')) and r['P'] in info['candidates']


def planted(limit=PLANTED):
    out, seen = [], set()
    for _, P in planted_check.sources(types.SimpleNamespace(**SOURCES)):
        if len(P) - 1 > MAX_DEGREE or not planted_check.is_pisot(P):
            continue
        st = planted_check.setup(P)
        if isinstance(st, str) or st[2][0] <= 0 or len(st[2]) < 3:
            continue
        r = row(P, 'FOUND')
        key = (r['case'], r['delta'], tuple(r['Q']), r.get('k', 2))
        if key in seen or not keeps(r):
            continue
        seen.add(key)
        out.append(r)
        if len(out) == limit:
            return out
    raise SystemExit(f'ERROR: only {len(out)} planted polynomials, {limit} wanted')


def build():
    rows = planted() + [row(P16, 'FOUND'), row(degree_38(), None)]
    return ''.join(json.dumps(r, separators=(',', ':')) + '\n' for r in rows), len(rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--check', action='store_true', help='fail if the file on disk differs')
    args = ap.parse_args()
    text, n = build()
    if args.check:
        with open(OUT, newline='') as f:
            same = f.read() == text
        print(f'{os.path.basename(OUT)}: {"up to date" if same else "DIFFERS"} ({n} controls)')
        sys.exit(0 if same else 1)
    with open(OUT, 'w', newline='\n') as f:
        f.write(text)
    print(f'wrote {OUT}: {n} controls')


if __name__ == '__main__':
    main()
