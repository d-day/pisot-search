#!/usr/bin/env python3
"""SPOTLIGHT: search only where a Pisot polynomial is most likely. docs/SPOTLIGHT.md.

The proof search covers everything and hopes to find nothing. SPOTLIGHT is the
opposite: a small, bright part of one row (t = 17 by default), chosen so that
the known negative-trace Pisot polynomials would be inside it. It proves
nothing and its results never count toward the proof.

Two beams:

  cyclotomic   L = 1. Q is a product of distinct cyclotomic factors, so the
               whole beam is listed here in exact arithmetic, with no searcher.
               P_2 is in it. The candidates go to a checker run.
  margin       L >= 2. The searcher runs with ENUM_Q_SPOT_MARGIN (every test
               against the mass budget F0 uses F0 - margin) and
               ENUM_Q_SPOT_LMAX, as a test run on one machine. Rungs go from
               brightest to widest; ENUM_Q_SPOT_NODES stops a run at the budget.

Commands (none of them runs the searcher or the verifier):

  spotlight.py cyclotomic --t 17 --out FILE   list the L = 1 beam for a checker run
  spotlight.py margin --case B --delta 1 --trace-k 1 --Q 2 -23 102 ...
                                              the margin F0 - LB of one Q
  spotlight.py budget                         the node budget and where it comes from
  spotlight.py plan [--used N]                the rungs, as test-run commands
  spotlight.py report RUN_FOLDER [...]        nodes used by rungs, against the budget
"""
import argparse
import json
import math
import os
import re
import sys
from fractions import Fraction

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')

# ---- how much of t = 17 the beam may use ------------------------------------
# All of t = 17, in searcher nodes. Nobody has run it; this is the dashboard's
# own budget table (docs/dashboard.html, v061Nodes: 35e12 at t = 15, about 10x
# per step of t). The ledger gives 6.3e11 measured nodes at t = 13, so the same
# rule from there gives 6.3e15. The smaller figure is used: it makes the beam
# smaller, never larger.
T17_NODES = 3.5e15
TRIM = 1e-6                 # the beam is at most this share of t = 17 (99.9999% trimmed)
# The worker stops taking new pieces at ENUM_Q_SPOT_NODES; pieces already running
# finish. The rungs are given the budget less this share, to leave room for those.
RESERVE = 0.10
PIECE_SEC = 20              # --sub-timeout of a rung: a piece stops itself after 10 s

# ---- the rungs of the margin beam, brightest first --------------------------
# Margins sit just below the measured margins of the three known negative-trace
# Pisot units (KNOWN below), so each rung keeps "everything with at least as
# much room as" one of them. L grows as the margin drops, because high-margin
# near-misses in the ledger are all at L <= 4 (docs/SPOTLIGHT.md, evidence).
LADDER = (
    # id, margin, lmax, why this margin
    ('r1', '0.40', 2, 'just under the margin of the degree-17 trace -1 unit (0.409), which has L = 2'),
    ('r2', '0.34', 3, 'just under the margin of P_2 (0.344)'),
    ('r3', '0.25', 3, 'between P_2 and P_1'),
    ('r4', '0.17', 4, 'just under the margin of P_1 (0.171), the smallest of the three'),
    ('r5', '0.10', 4, 'the widest rung: about 9 in 100 ledger near-misses have this much room'),
)

# The known negative-trace Pisot units, as (case, delta, trace k, cyclotomic
# indices of Q or its coefficients). Their margins calibrate the rungs.
KNOWN = {
    'P_1 (degree 16, trace -1)': ('A', 1, 1, {'S': (3, 5, 7)}),
    'P_2 (degree 38, trace -2)': ('A', 1, 2, {'S': (3, 5, 7, 11, 13)}),
    'P17 (degree 17, trace -1)': ('B', 1, 1, {'Q': (2, -23, 102, -222, 250, -141, 36, -3)}),
}


# ---- exact cyclotomic arithmetic (integers only) ----------------------------
def _pmul(a, b):
    r = [0] * (len(a) + len(b) - 1)
    for i, x in enumerate(a):
        if x:
            for j, y in enumerate(b):
                r[i + j] += x * y
    return r


def _pdiv_exact(a, b):
    """a / b for ascending integer polynomials, b monic; the division is exact."""
    a = list(a)
    q = [0] * (len(a) - len(b) + 1)
    for i in range(len(q) - 1, -1, -1):
        q[i] = a[i + len(b) - 1]
        if q[i]:
            for j, c in enumerate(b):
                a[i + j] -= q[i] * c
    assert not any(a), 'cyclotomic division left a remainder'
    return q


_PHI = {}


def cyclotomic(n):
    """Phi_n, ascending integer coefficients."""
    if n not in _PHI:
        p = [-1] + [0] * (n - 1) + [1]
        for d in range(1, n):
            if n % d == 0:
                p = _pdiv_exact(p, cyclotomic(d))
        _PHI[n] = p
    return _PHI[n]


def totient(n):
    return len(cyclotomic(n)) - 1


def mobius(n):
    """mu(n) = the sum of the primitive n-th roots of unity."""
    return -cyclotomic(n)[-2] if n > 1 else 1


_H = {}


def h_poly(m):
    """The y-polynomial of Phi_m for m >= 3: monic, integer, descending, with
    roots y = 2 + 2 cos(2 pi j / m). Phi_m(z) = z^g h_m(z + 1/z + 2), g = phi(m)/2."""
    if m < 3:
        raise ValueError('h_m needs m >= 3: m = 1, 2 are the endpoints y = 4, 0')
    if m not in _H:
        P = cyclotomic(m)
        g = (len(P) - 1) // 2
        # z^-g Phi_m = P[g] + sum_j P[g+j] (z^j + z^-j), and z^j + z^-j = D_j(x),
        # x = z + 1/z = y - 2, with D_0 = 2, D_1 = x, D_j = x D_{j-1} - D_{j-2}.
        x = [-2, 1]                               # ascending in y
        D = [[2], x]
        for _ in range(2, g + 1):
            nxt = _pmul(x, D[-1])
            for i, c in enumerate(D[-2]):
                nxt[i] -= c
            D.append(nxt)
        res = [0] * (g + 1)
        res[0] = P[g]
        for j in range(1, g + 1):
            for i, c in enumerate(D[j]):
                res[i] += P[g + j] * c
        assert res[-1] == 1
        _H[m] = res[::-1]
    return _H[m]


def q_of(S):
    """Q = product of h_m over S (L = 1), descending."""
    q = [1]
    for m in S:
        q = _pmul(q, h_poly(m))
    return q


def cyclotomic_sets(t):
    """Every set S of indices m >= 3 with sum phi(m)/2 = t, as sorted tuples.
    These are exactly the squarefree monic Q of degree t with all roots in
    (0, 4) (Kronecker), i.e. the whole L = 1 search space."""
    by_deg = {}
    # phi(m) <= 2t forces m <= 12t in this range (phi(m) >= m/6 for m < 30030).
    assert 12 * t < 30030
    for m in range(3, 12 * t + 1):
        g = totient(m) // 2
        if g <= t:
            by_deg.setdefault(g, []).append(m)
    ms = sorted(m for v in by_deg.values() for m in v)
    deg = {m: totient(m) // 2 for m in ms}
    out = []

    def rec(i, left, cur):
        if left == 0:
            out.append(tuple(cur))
            return
        for j in range(i, len(ms)):
            m = ms[j]
            if deg[m] <= left:
                cur.append(m)
                rec(j + 1, left - deg[m], cur)
                cur.pop()
    rec(0, t, [])
    return out


def ceiling(case, t, delta, L, trace_k=2):
    """The root-sum ceiling of a cell (same formula as q_search.ceiling)."""
    return Fraction(4 * t + 2 * delta - 2 * (trace_k + (1 if case == 'A' else 0)) - L, 2)


def degree_d(case, t, delta):
    return 2 * t + delta + (3 if case == 'A' else 2)


def mass_f0(case, t, delta, L, e1, trace_k=2):
    """F0 as an exact fraction; e1 = L * (sum of the roots of Q)."""
    return 2 * (ceiling(case, t, delta, L, trace_k) * L - e1) / Fraction(L * L)


def _pipeline():
    if PIPE not in sys.path:
        sys.path.insert(0, PIPE)
    import q_search
    return q_search


def margin_of(case, delta, Q, trace_k=2):
    """(F0, LB, margin = F0 - LB) with the pipeline's own exact factored AM-GM
    bound. The margin is what ENUM_Q_SPOT_MARGIN is compared with."""
    qs = _pipeline()
    t, L = len(Q) - 1, Q[0]
    d = qs.degree_d(case, t, delta)
    F0, lb, _ = qs.amgm_filter(case, qs.reconstruct_A(list(Q), delta), d, L, trace_k=trace_k)
    return F0, lb, (None if lb is None else F0 - lb)


def known_margins():
    out = {}
    for name, (case, delta, k, how) in KNOWN.items():
        Q = list(how['Q']) if 'Q' in how else q_of(how['S'])
        out[name] = (case, delta, k, Q) + margin_of(case, delta, Q, trace_k=k)
    return out


def cyclotomic_beam(t, trace_k=2, d_max=None, margin=0.0):
    """The L = 1 beam of row t: every cell's candidates, exactly.

    Returns (survivors, counts). A survivor is {case, t, delta, L, Q, F0, LB, S}
    in the form check_run.py reads. counts says how many Q each step removed.
    Steps: all cyclotomic sets of degree t; F0 > 0 (exact, from mu); the
    pipeline's exact mod-2 rule and AM-GM filter; then margin >= `margin`."""
    qs = _pipeline()
    sets = cyclotomic_sets(t)
    counts = {'sets': len(sets), 'cells': {}}
    survivors = []
    mu_sum = {S: sum(mobius(m) for m in S) for S in sets}
    for case in 'AB':
        for delta in (0, 1):
            d = degree_d(case, t, delta)
            if d_max is not None and d > d_max:
                continue
            ceil = ceiling(case, t, delta, 1, trace_k)
            c = {'d': d, 'mass_positive': 0, 'mod2_rejected': 0, 'amgm_rejected': 0,
                 'margin_rejected': 0, 'kept': 0}
            counts['cells'][f'{case}{delta}'] = c
            for S in sets:
                e1 = 2 * t + mu_sum[S]          # sum over m of phi(m) + mu(m)
                if e1 >= ceil:
                    continue
                c['mass_positive'] += 1
                Q = q_of(S)
                assert -Q[1] == e1
                if case == 'B' and d % 2 == 0 and Q[-1] % 2:
                    c['mod2_rejected'] += 1
                    continue
                if qs.prefilter_rejects(Q, case, delta, 1, d, trace_k=trace_k):
                    c['amgm_rejected'] += 1
                    continue
                F0, lb, ok = qs.amgm_filter(case, qs.reconstruct_A(Q, delta), d, 1, trace_k=trace_k)
                if not ok:
                    c['amgm_rejected'] += 1
                    continue
                if F0 - lb < margin:
                    c['margin_rejected'] += 1
                    continue
                c['kept'] += 1
                survivors.append({'case': case, 't': t, 'delta': delta, 'L': 1, 'Q': Q,
                                  'F0': F0, 'LB': lb, 'S': list(S)})
    return survivors, counts


# ---- budget, plan, report ---------------------------------------------------
def budget_nodes():
    return T17_NODES * TRIM


def rung_nodes(used=0):
    """What a rung may still use: the budget less the reserve and what is spent."""
    return max(0, int(budget_nodes() * (1 - RESERVE)) - int(used))


def rung_settings(rung, used=0):
    return {'ENUM_Q_SPOT_MARGIN': rung[1], 'ENUM_Q_SPOT_LMAX': str(rung[2]),
            'ENUM_Q_SPOT_NODES': str(rung_nodes(used))}


ABOUT = '--what "..." --learn "..." --series "..."'


def rung_test(rung, t=17, by='Drew', used=0, cluster='CLUSTER'):
    """The rung as a test run on one machine (docs/TEST_RUNS.md)."""
    sets = ' '.join(f'--set {k}={v}' for k, v in rung_settings(rung, used).items())
    return (f'bash cluster/ops/test.sh {cluster} start --t {t} --run-id spot-t{t}-{rung[0]} --by {by} '
            f'--sub-timeout {PIECE_SEC} {sets} {ABOUT}')


def rung_job(rung, t=17, by='Drew', used=0):
    """The same rung as a job for one node of the fleet (docs/JOBS.md)."""
    sets = ' '.join(f'--enum-q {k}={v}' for k, v in rung_settings(rung, used).items())
    return (f'python3 cluster/ops/job.py start spot-t{t}-{rung[0]} --t {t} --alone --by {by} '
            f'--sub-timeout {PIECE_SEC} {sets} {ABOUT}')


def read_results(paths):
    """Per run: finished cells, nodes, candidates and their answers. A path is a
    run's folder or its results file. In a folder the worker's own node count
    (ckpt/spot_nodes.json) is used: it includes cells the run did not finish."""
    out = []
    for path in paths:
        row = {'file': path, 'cells': 0, 'nodes': 0, 'candidates': 0, 'answers': {}, 'found': [],
               'stopped': False}
        counter = None
        if os.path.isdir(path):
            try:
                with open(os.path.join(path, 'ckpt', 'spot_nodes.json')) as f:
                    counter = json.load(f)
            except (OSError, ValueError):
                pass
            path = os.path.join(path, 'results.jsonl')
        if not os.path.exists(path) and counter is not None:
            row.update(nodes=int(counter['nodes']), stopped=bool(counter.get('stopped')))
            out.append(row)
            continue
        with open(path) as f:
            for line in f:
                if not line.strip():
                    continue
                r = json.loads(line)
                row['cells'] += 1
                m = re.search(r'nodes_total=(\d+)', r.get('stderr') or '')
                row['nodes'] += int(m.group(1)) if m else 0
                for s in r.get('survivors') or []:
                    row['candidates'] += 1
                    st = s.get('lll_status') or 'not checked'
                    row['answers'][st] = row['answers'].get(st, 0) + 1
                    if st == 'FOUND':
                        row['found'].append({k: r[k] for k in ('case', 't', 'delta', 'L')} | {'Q': s['Q']})
        if counter is not None:
            row.update(nodes=max(row['nodes'], int(counter['nodes'])), stopped=bool(counter.get('stopped')))
        out.append(row)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('cyclotomic', help='list the L = 1 beam for a checker run')
    p.add_argument('--t', type=int, default=17)
    p.add_argument('--trace-k', type=int, default=2)
    p.add_argument('--d-max', type=int, help='leave out cells above this degree (default: keep all four)')
    p.add_argument('--margin', type=float, default=0.0, help='keep only Q with F0 - LB at least this')
    p.add_argument('--out', help='write the candidates here, one JSON object per line')
    p = sub.add_parser('margin', help='the margin F0 - LB of one Q')
    p.add_argument('--case', choices='AB', required=True)
    p.add_argument('--delta', type=int, choices=(0, 1), required=True)
    p.add_argument('--trace-k', type=int, default=2)
    p.add_argument('--Q', type=int, nargs='+', help='coefficients, leading first; default: the known ones')
    sub.add_parser('budget', help='the node budget and where it comes from')
    p = sub.add_parser('plan', help='the rungs, as test-run commands')
    p.add_argument('--t', type=int, default=17)
    p.add_argument('--by', default='Drew')
    p.add_argument('--cluster', default='CLUSTER', help='the machine, as test.sh names it')
    p.add_argument('--used', type=int, default=0, help='nodes earlier rungs have used (spotlight.py report)')
    p = sub.add_parser('report', help='nodes used by rungs, against the budget')
    p.add_argument('results', nargs='+', help="a run's folder (data/speculative/<run>) or results file")
    a = ap.parse_args(argv)

    if a.cmd == 'cyclotomic':
        surv, counts = cyclotomic_beam(a.t, a.trace_k, a.d_max, a.margin)
        print(f't = {a.t}, trace -{a.trace_k}, L = 1: {counts["sets"]} squarefree cyclotomic Q in all')
        for cell, c in counts['cells'].items():
            print(f'  {cell} (degree {c["d"]}): mass F0 > 0 for {c["mass_positive"]}; '
                  f'mod-2 removes {c["mod2_rejected"]}, AM-GM {c["amgm_rejected"]}, '
                  f'margin {c["margin_rejected"]}; kept {c["kept"]}')
        for s in surv:
            print(f'  candidate {s["case"]}{s["delta"]}: cyclotomic indices {s["S"]}, '
                  f'F0 = {s["F0"]:g}, LB = {s["LB"]:.6f}, margin = {s["F0"] - s["LB"]:.4f}')
        if a.out:
            with open(a.out, 'w', newline='\n') as f:
                for s in surv:
                    f.write(json.dumps(s) + '\n')
            print(f'wrote {len(surv)} candidate(s) to {a.out}')
    elif a.cmd == 'margin':
        if a.Q:
            F0, lb, mg = margin_of(a.case, a.delta, a.Q, a.trace_k)
            print(f'F0 = {F0:g}, LB = {lb}, margin = {mg}')
        else:
            for name, (case, delta, k, Q, F0, lb, mg) in known_margins().items():
                print(f'{name}: case {case}, delta {delta}, t = {len(Q) - 1}, L = {Q[0]}, '
                      f'F0 = {F0:g}, LB = {lb:.6f}, margin = {mg:.4f}')
    elif a.cmd == 'budget':
        print(f'all of t = 17: about {T17_NODES:.1e} searcher nodes (an estimate; see the comment in this file)')
        print(f'SPOTLIGHT may use {TRIM:g} of that: {budget_nodes():.2e} nodes ({100 * (1 - TRIM):.4f}% trimmed)')
    elif a.cmd == 'plan':
        print(f'Node budget for all rungs together: {budget_nodes():.2e} (spotlight.py budget).')
        print(f'Already used: {a.used:,}. A rung started now may use {rung_nodes(a.used):,}:')
        print(f'the budget less {RESERVE:.0%} for the pieces that are running when it stops.')
        print('Start one rung at a time, on one machine, after Drew has chosen it (AGENTS.md).\n')
        print(f'beam 0  L = 1, exact: python3 analysis/spotlight.py cyclotomic --t {a.t} --out FILE,')
        print('        then a checker run on FILE (docs/TEST_RUNS.md).')
        if not rung_nodes(a.used):
            print('\nThe node budget is used up: no further rung.')
            return 0
        for rung in LADDER:
            print(f'\nrung {rung[0]}  margin {rung[1]}, L <= {rung[2]}: {rung[3]}')
            print('  ' + rung_test(rung, a.t, a.by, a.used, a.cluster))
            print('  or, as a job for one cloud node:')
            print('  ' + rung_job(rung, a.t, a.by, a.used))
    elif a.cmd == 'report':
        rows, used = read_results(a.results), 0
        for r in rows:
            used += r['nodes']
            print(f'{r["file"]}: {r["cells"]} cells finished, {r["nodes"]:,} nodes, '
                  f'{r["candidates"]} candidates {r["answers"]}'
                  + ('; STOPPED AT ITS NODE BUDGET, so not every cell was searched' if r['stopped'] else ''))
            for hit in r['found']:
                print(f'  FOUND: {json.dumps(hit)}')
        share = used / T17_NODES
        print(f'total {used:,} nodes = {share:.2e} of t = 17 '
              f'({100 * (1 - share):.6f}% trimmed); budget {budget_nodes():.2e}: '
              + ('within budget' if used <= budget_nodes() else 'OVER BUDGET'))
        print(f'next rung: spotlight.py plan --used {used}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
