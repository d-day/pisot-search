#!/usr/bin/env python3
"""Check that every survivor saved in the results ledger is consistent.

    python3 checks/check_survivors.py [--ledger FILE]

Imports nothing from the pipeline that wrote the ledger, except evidence.py, the one rule for what a
saved answer counts as. For every row it checks the
degree and that the trace ceiling is positive. For every survivor it checks:

  * Q has t+1 integer coefficients and leading coefficient L;
  * the saved A_coeffs_asc is exactly A(z) = z^t Q((z+1)^2/z) (z+1)^delta,
    unless the row says it left that field out on purpose (`"slim": ["A_coeffs_asc"]`,
    written by cluster/ledger_archive.py --slim; a row without that mark must have it);
  * the saved lower bound LB does not exceed F0 (else it should have been filtered);
  * the LLL status fits the saved solutions: FOUND has some, EMPTY has none;
  * astra_walk, which only a row checked with another walk than the reference has, says which
    walk ran, from which source, with which caps, and counts its calls and fallbacks; its method is
    the row's, and it was not a test run (evidence.walk_problems, docs/ASTRA_WALK_FAST.md).

The polynomial is not rebuilt coefficient by coefficient, as q_search.py does it, but
compared at one integer x chosen above the root bound of the difference. Two integer
polynomials that agree there are equal, so this is exact and shares no formula code.

The same Q saved twice in a row is a note, not a failure, unless the two copies
disagree about EMPTY and FOUND. Undecided survivors (BUDGET_EXCEEDED, ERROR, no
status) are counted, never treated as ruled out.

Archived cells (one gzip file per cell under muse-resume/pipeline/ledger/, see
cluster/ledger_archive.py) are part of the ledger and are checked the same way.

This does not show that the search found every candidate, and it does not redo the
LLL step. Exit 1 on any failure.
"""
import argparse, glob, gzip, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gitdiff import annotate
sys.path.insert(1, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'muse-resume', 'pipeline'))
import evidence

PATH = 'muse-resume/pipeline/q_search_results.jsonl'
ARCHIVE = 'muse-resume/pipeline/ledger'
STATUSES = ('EMPTY', 'FOUND', 'BUDGET_EXCEEDED', 'ERROR', None)
SHOWN = 20


def ints(v):
    return isinstance(v, list) and all(type(x) is int for x in v)


def matches(Q, A, delta):
    """Is A (ascending) exactly z^t Q((z+1)^2/z) (z+1)^delta, Q descending?"""
    t = len(Q) - 1
    if len(A) != 2 * t + delta + 1:
        return False
    # Every coefficient of the true polynomial is at most sum|Q| * 4^t * 2^delta, so
    # the difference D has coefficients of size at most M. A nonzero integer
    # polynomial has no root beyond 1 + M, hence D(x) = 0 only if D = 0.
    M = sum(map(abs, Q)) * 4 ** t * 2 ** delta + max(map(abs, A))
    x = 1 << (M.bit_length() + 1)
    want, power = 0, 1
    for c in Q:                         # Horner in (x+1)^2, with x^i on the i-th term
        want = want * (x + 1) ** 2 + c * power
        power *= x
    have = 0
    for c in reversed(A):
        have = have * x + c
    return have == want * (x + 1) ** delta


def check_row(r):
    """(problems, repeats, undecided) for one ledger row."""
    try:
        case, t, delta, L, survivors = (r[k] for k in ('case', 't', 'delta', 'L', 'survivors'))
    except (KeyError, TypeError):
        return ['missing case, t, delta, L or survivors'], 0, 0
    if case not in ('A', 'B') or type(t) is not int or t < 1 or type(L) is not int \
            or delta not in (0, 1) or not isinstance(survivors, list):
        return ['malformed task key or survivor list'], 0, 0
    problems, seen, repeats, undecided = [], {}, 0, 0
    slim = r.get('slim') if isinstance(r.get('slim'), list) else []
    d = 2 * t + delta + (3 if case == 'A' else 2)
    if r.get('d') != d:
        problems.append(f'degree is {r.get("d")}, should be {d}')
    if 4 * t + 2 * delta - (6 if case == 'A' else 4) - L <= 0:
        problems.append('trace ceiling is not positive')
    for i, s in enumerate(survivors):
        def bad(msg):
            problems.append(f'survivor {i}: {msg}')
        Q = s.get('Q') if isinstance(s, dict) else None
        if not ints(Q) or len(Q) != t + 1:
            bad(f'Q is not {t + 1} integers')
            continue
        if Q[0] != L:
            bad(f'Q has leading coefficient {Q[0]}, not L')
        A = s.get('A_coeffs_asc')
        if A is None and 'A_coeffs_asc' in slim:
            pass                        # left out of this row on purpose
        elif not ints(A) or not matches(Q, A, delta):
            bad('A_coeffs_asc is not the polynomial Q gives')
        LB, F0 = s.get('LB'), s.get('F0')
        if not all(isinstance(v, (int, float)) for v in (LB, F0)) or not LB <= F0 + 1e-9:
            bad(f'LB {LB} is not at most F0 {F0}')
        status, solutions = s.get('lll_status'), s.get('pisot_solutions')
        if status not in STATUSES:
            bad(f'unknown lll_status {status!r}')
        elif status == 'FOUND' and not solutions:
            bad('FOUND without a solution')
        elif status == 'EMPTY' and solutions:
            bad('EMPTY with a solution')
        if 'status' in s and s['status'] != status:
            bad(f'has the recheck field status {s["status"]!r} beside lll_status {status!r}')
        for msg in evidence.walk_problems(s):
            bad(msg)
        if evidence.held(s) and 'astra_walk' not in s:
            bad('the method astra_unresolved without the astra_walk record that explains it')
        if status == 'EMPTY' and s.get('lll_method') == evidence.HELD_METHOD:
            bad('EMPTY with the method astra_unresolved, which means undecided')
        if status not in ('EMPTY', 'FOUND'):
            undecided += 1
        key = tuple(Q)
        repeats += key in seen
        verdicts = seen.setdefault(key, set())
        if status in ('EMPTY', 'FOUND') and status not in verdicts:
            verdicts.add(status)
            if len(verdicts) == 2:
                bad('EMPTY in one copy of this Q, FOUND in another')
    return problems, repeats, undecided


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--ledger', default=PATH)
    ap.add_argument('--archive', default=ARCHIVE, help='per-cell gzip files (skipped if absent)')
    a = ap.parse_args(argv)
    if not os.path.exists(a.ledger):
        print(f'survivor check: {a.ledger} not found; nothing was checked')
        return 1
    rows = total = undecided = fails = 0

    def lines():
        with open(a.ledger, encoding='utf-8') as f:
            for line, text in enumerate(f, 1):
                yield a.ledger, line, text
        for path in sorted(glob.glob(os.path.join(a.archive, 't*', '*.json.gz'))):
            try:
                with gzip.open(path, 'rt', encoding='utf-8') as f:
                    text = f.read()
            except (OSError, EOFError, UnicodeDecodeError):
                text = '<unreadable gzip>'
            yield path.replace(os.sep, '/'), 1, text

    for where, line, text in lines():
        if not text.strip():
            continue
        rows += 1
        try:
            r = json.loads(text)
        except ValueError:
            problems, repeats, open_ = ['not valid JSON'], 0, 0
        else:
            problems, repeats, open_ = check_row(r)
            if isinstance(r, dict) and isinstance(r.get('survivors'), list):
                total += len(r['survivors'])
        undecided += open_
        for p in problems:
            fails += 1
            if fails <= SHOWN:
                annotate('error', where, line, p)
        if repeats:
            name = f'{r["case"]}{r["t"]} d{r["delta"]} L{r["L"]}'
            print(f'NOTE: {where}:{line}: {name} lists {repeats} survivors more than once')
    if fails > SHOWN:
        print(f'... and {fails - SHOWN} more')
    print(f'survivor check: {rows} task(s), {total} survivors, {undecided} without a verdict '
          f'in the ledger, {fails} problem(s)')
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
