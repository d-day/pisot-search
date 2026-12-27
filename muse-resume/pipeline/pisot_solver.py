#!/usr/bin/env python3
"""Fast exact Stage-1 residue-simplex certifier using LLL + interval branch-and-bound.

Handles all four unit cases (A0, A1, B0, B1) and any negative trace k (default 2).
For a given half-degree polynomial Q(y) (descending coeffs) and delta in {0, 1}:
  1. Builds the exact linear residue map r_j(u) = const_j + sum_k M_{jk} u_k at
     60-digit mpmath precision (matching stage1.py), verifying sum w_j r_j == F0.
  2. Applies LLL basis reduction to the normalized simplex lattice in R^{dim+1},
     collapsing skewed 10^18 coordinate boxes into compact reduced boxes.
  3. Runs exact interval-pruned branch-and-bound over the LLL-reduced box with
     50-digit mpmath verification on every surviving integer point and exact
     Pisot root verification.

Usage:
  python3 pisot_solver.py --self-test         # verify d16A (tr=-1) & d38A (tr=-2) controls
  python3 pisot_solver.py --check-results     # certify every survivor in q_search_results.jsonl + checkpoints
"""
import argparse, glob, json, os, sys, time
from fractions import Fraction
import mpmath as mp

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)
import q_search

_ASTRA_DIR = os.path.abspath(os.path.join(BASE, '..', '..', 'analysis', 'astra'))
_astra_verify = None
if os.path.isdir(_ASTRA_DIR):
    if _ASTRA_DIR not in sys.path:
        sys.path.insert(0, _ASTRA_DIR)
    try:
        import verify as _astra_verify
    except Exception:
        _astra_verify = None


# ---- the branch-and-bound loop in C (bb_walk.c), opt-in -----------------------------
BB_SRC = os.path.join(BASE, 'bb_walk.c')
BB_FLAGS = ['-O2', '-ffp-contract=off', '-pthread']


def bb_binary():
    """Path of bb_walk, built from bb_walk.c when missing. The file name carries a hash
    of the source and the build flags, so a binary built from other source or flags is
    never run. RuntimeError if it cannot be built: the C loop was asked for, so it is
    not silently replaced."""
    import glob, hashlib, shutil, subprocess, tempfile
    with open(BB_SRC, 'rb') as f:
        tag = hashlib.sha256(f.read() + ' '.join(BB_FLAGS).encode()).hexdigest()[:16]
    binary = os.path.join(BASE, 'bb_walk-' + tag)
    if os.path.exists(binary):
        return binary
    cc = shutil.which('gcc') or shutil.which('cc')
    if not cc:
        raise RuntimeError('bb_engine c needs gcc to build bb_walk.c')
    fd, tmp = tempfile.mkstemp(prefix='bb_walk-tmp.', dir=BASE)
    os.close(fd)
    p = subprocess.run([cc] + BB_FLAGS + ['-o', tmp, BB_SRC, '-lm'],
                       capture_output=True, text=True)
    if p.returncode != 0:
        os.unlink(tmp)
        raise RuntimeError('building bb_walk.c failed: ' + p.stderr.strip()[-300:])
    os.replace(tmp, binary)
    for old in glob.glob(os.path.join(BASE, 'bb_walk-' + '[0-9a-f]' * 16)):
        if old != binary:          # a binary of earlier source: no longer used
            try:
                os.unlink(old)
            except OSError:
                pass
    return binary


def _bb_walk_c(dim, max_nodes, threads, first_hit, ranges, G_flt, c_flt, rem_max, on_leaf):
    """Run bb_walk on the tables. on_leaf(mv_ord) is called for every leaf, in the
    order they arrive, and returns True for a Pisot solution. With first_hit the walk
    is stopped at the first one. Returns (bb_nodes, budget_hit, stopped, leaves).

    RuntimeError unless the output is well formed to the end: leaf lines, then exactly
    one end line, and exit code 0. A walk that broke off is never read as finished."""
    import subprocess
    hx = float.hex
    lines = [f'{dim} {max_nodes} {threads}',
             ' '.join(f'{lo} {hi}' for lo, hi in ranges)]
    lines += [' '.join(hx(float(x)) for x in row) for row in G_flt]
    lines.append(' '.join(hx(float(x)) for x in c_flt))
    lines += [' '.join(hx(float(x)) for x in row) for row in rem_max]
    proc = subprocess.Popen([bb_binary()], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    leaves, nodes, hit, stopped, ended, bad = 0, 0, False, False, False, None
    try:
        proc.stdin.write('\n'.join(lines) + '\n')   # bb_walk reads it all before it writes
        proc.stdin.close()
        for ln in proc.stdout:
            parts = ln.split()
            if ended:
                bad = 'output after the end line'
            elif len(parts) == dim + 2 and parts[0] == 'L':
                leaves += 1
                nodes = int(parts[1])
                if on_leaf([int(x) for x in parts[2:]]) and first_hit:
                    stopped = True
                    break
            elif len(parts) == 3 and parts[0] == 'E' and parts[2] in ('0', '1'):
                nodes, hit, ended = int(parts[1]), parts[2] == '1', True
            else:
                bad = 'a line that is neither a leaf nor the end: ' + ln.strip()[:80]
            if bad:
                break
    except BrokenPipeError:        # bb_walk refused the input and left; its message follows
        bad = 'bb_walk closed its input'
    finally:
        if proc.poll() is None and (stopped or bad or not ended):
            proc.kill()
        err = proc.stderr.read()
        proc.stdout.close()
        proc.stderr.close()
        proc.wait()
    if bad:
        raise RuntimeError(f'bb_walk failed ({bad}; exit {proc.returncode}): {err.strip()[-300:]}')
    if not stopped and (proc.returncode != 0 or not ended):
        raise RuntimeError(f'bb_walk failed (exit {proc.returncode}): {err.strip()[-300:]}')
    return nodes, hit, stopped, leaves


def lll_reduce(B_cols, delta_lll=0.99):
    """Float-GSO LLL on columns B_cols (each column in R^m).
    Returns unimodular integer matrix U_cols (columns of U) with det(U) = +-1."""
    n = len(B_cols)
    if n == 0:
        return [], []
    m = len(B_cols[0])
    B = [list(c) for c in B_cols]
    U = [[1 if i == j else 0 for i in range(n)] for j in range(n)]

    def dot(a, b):
        return sum(x * y for x, y in zip(a, b))

    def gram_schmidt():
        Bstar, mu, norm2 = [], [[0.0] * n for _ in range(n)], [0.0] * n
        for i in range(n):
            v = list(B[i])
            for j in range(i):
                mu[i][j] = dot(B[i], Bstar[j]) / norm2[j] if norm2[j] > 0 else 0.0
                for r in range(m):
                    v[r] -= mu[i][j] * Bstar[j][r]
            Bstar.append(v)
            norm2[i] = dot(v, v)
        return Bstar, mu, norm2

    Bstar, mu, norm2 = gram_schmidt()
    k = 1
    while k < n:
        for j in range(k - 1, -1, -1):
            q = round(mu[k][j])
            if q != 0:
                for r in range(m):
                    B[k][r] -= q * B[j][r]
                for r in range(n):
                    U[k][r] -= q * U[j][r]
                Bstar, mu, norm2 = gram_schmidt()
        if norm2[k] >= (delta_lll - mu[k][k - 1] ** 2) * norm2[k - 1]:
            k += 1
        else:
            B[k], B[k - 1] = B[k - 1], B[k]
            U[k], U[k - 1] = U[k - 1], U[k]
            Bstar, mu, norm2 = gram_schmidt()
            k = max(k - 1, 1)
    return B, U


ASTRA_CAP = int(os.environ.get('PISOT_ASTRA_CAP', '2000'))


def roots_outside_unit_circle(P, bound=None):
    """Exact number of roots of P with |z| > 1, by the Schur-Cohn recursion in
    integer arithmetic. P: integer coefficients, leading first, with no root
    on |z| = 1. Returns None when the recursion meets a tie it cannot break.
    bound: the start-up-checked walk (walk_selection.Bound) in proof work with the fast walk."""
    src = _astra_verify if bound is None else bound
    try:
        # (2z + 1) adds one root at -1/2, inside the circle, and breaks the
        # |leading| == |constant| tie that every unit polynomial has.
        return src.outside(src.mul(list(P), [2, 1]))
    except ArithmeticError:   # a tie, or a zero polynomial from one
        return None


def _mp_pisot(P_desc):
    """(is_pisot, clear, beta, next_mod) by the same 1e-9 root test the LLL leaf uses.
    clear is False when a root is too close to |z| = 1 to call."""
    rts = mp.polyroots([mp.mpf(c) for c in P_desc], maxsteps=250, extraprec=30)
    mods = sorted((abs(r) for r in rts), reverse=True)
    eps = mp.mpf('1e-9')
    clear = all(abs(m - 1) > eps for m in mods)
    return (mods[0] > 1 + eps and mods[1] < 1 - eps), clear, float(mods[0]), float(mods[1])


# method of a survivor whose direct test is not settled (walk engine fast only). Undecided: more budget
# does not help, and a later EMPTY does not clear it (docs/ASTRA_WALK_FAST.md, "Unresolved decisions").
ASTRA_UNRESOLVED = 'astra_unresolved'


def decide_astra_candidates(cands, dps=60, undecided=None, bound=None):
    """Decide a complete list of Astra candidates: the only polynomials left in the simplex.

    Each P has no root on |z| = 1 (Astra keeps it only if resultant(P, P*) != 0),
    so P is Pisot exactly when it has one root outside the circle.
    Returns ('EMPTY', []) when no candidate is Pisot, ('FOUND', solutions) when
    one is, and (None, []) when any candidate could not be decided.
    undecided: None, or a list that gets the first candidate that could not be decided and why.
    """
    def note(P, n_out, **why):
        if undecided is not None:
            undecided.append({'P_desc': list(P), 'roots_outside': n_out, **why})
    sols = []
    for P in cands:
        n_out = roots_outside_unit_circle(P, **({} if bound is None else {'bound': bound}))
        if n_out is not None and n_out != 1:
            continue
        mp.mp.dps = dps
        try:
            is_pisot, clear, beta, nxt = _mp_pisot(P)
        except Exception as e:
            note(P, n_out, error=repr(e)[:300])
            return None, []
        if not clear or (n_out == 1) != is_pisot:
            note(P, n_out, numeric_pisot=bool(is_pisot), numeric_clear=bool(clear), beta=beta, next_mod=nxt)
            return None, []
        if is_pisot:
            sols.append({'P_desc': list(P), 'beta': beta, 'next_mod': nxt})
    return ('FOUND' if sols else 'EMPTY'), sols


WALK_ENGINES = ('python', 'fast')


def walk_check(engine):
    """The walk function for a walk engine: None for 'python' (verify.check, the default), or
    verify_fast.check for 'fast' (the same answers, integer arithmetic). Two settings select fast:
    PISOT_ASTRA_WALK for proof work, which passes its own checked copy as walk_bound instead
    (walk_selection.py), and PISOT_TEST_WALK for test runs, which use the module returned here.
    An ImportError is raised, not swallowed: the fast walk was asked for, so it is not silently
    replaced."""
    if engine not in WALK_ENGINES:
        raise ValueError(f'walk engine must be one of {WALK_ENGINES}, not {engine!r}')
    if engine == 'python':
        return None
    import verify_fast      # next to verify.py, on the path set above
    return verify_fast.check


def certify_Q_simplex(case, delta, Qc, trace_k=2, dps=60, max_nodes=2000000, use_astra=None,
                      astra_cap=None, astra_late_cap=None, first_hit=False,
                      bb_engine='python', bb_threads=1, walk_engine='python', walk_trace=None,
                      walk_record=None, walk_bound=None):
    """Certify the Stage-1 residue simplex for a single Q(y) (descending integer coeffs).

    When Astra's exact residue-moment verifier (analysis/astra/verify.py) is available and
    enabled (default; disable via STAGE1_ASTRA=0 or use_astra=False), it runs first as an
    exact necessary-condition fast path (~15-30ms, solving high-degree cyclotomic cases like
    A11 d1 L2 in 25 prefixes vs >2M LLL nodes). astra_cap limits its walk (default
    PISOT_ASTRA_CAP, 2000 prefixes).

    If the walk finishes with candidates left, each one is a single polynomial P and is
    tested directly ('astra_candidates'): an exact root count, then the same root test the
    LLL leaf uses. Only when the walk is cut off by the cap, or a candidate cannot be
    decided, does the survivor fall through to the exact LLL + 50-digit mpmath root verifier.

    astra_late_cap (default off): if LLL then runs out of budget and the first walk was
    cut off, the walk is repeated with this larger cap. Long walks are slow (minutes), so
    this comes after LLL, which settles most case B survivors in seconds.

    A Pisot polynomial found by LLL is reported as FOUND even when the budget ran out
    before the box was finished: one verified solution settles the survivor. Then
    'search_complete' is False. EMPTY always means the whole box was searched.

    first_hit (research only, default off): LLL stops at its first Pisot solution
    instead of finishing the box. The answer is still FOUND or not, but the list of
    solutions may be incomplete. Only test runs set it (check_run.py).

    bb_engine='c' (research only, default 'python'): LLL's branch-and-bound loop runs in
    bb_walk.c, on bb_threads threads. With one thread it is the Python loop step for
    step; the exact leaf check and root test stay here. Only test runs set it.

    walk_engine='fast' (default 'python'): Astra's walk runs in analysis/astra/verify_fast.py,
    which must give exactly verify.check's answers with integers instead of Fractions. Proof
    work selects it with PISOT_ASTRA_WALK (walk_selection.py), test runs with PISOT_TEST_WALK.

    walk_bound (default None): the reviewed walk that walk_selection.py checked and loaded.
    Proof work with the fast walk always passes it; the walk, its counters and the exact root
    count then come from it and not from whatever modules the process has loaded.

    walk_trace (research only, default None): a list; each walk call appends a small record
    of what it returned (analysis/astra/walk_trace.py). Only test runs set it
    (PISOT_TEST_WALK_TRACE), to compare two walk engines.

    walk_record (default None): a dict that gets the provenance of a walk that is not the
    reference, for the survivor's ledger row (docs/ASTRA_WALK_FAST.md, "Provenance"). It is
    filled as the check goes, so it is complete up to an exception. Left alone in python mode.

    Returns dict:
      {
        'status': 'EMPTY' | 'FOUND' | 'BUDGET_EXCEEDED',
        'method': 'astra_exact' | 'astra_candidates' | 'lll' | 'astra_unresolved' (fast walk only),
        'd': int, 'L': int, 'F0': float, 'lat_vol': float,
        'lll_box': int, 'bb_nodes': int, 'leaves_checked': int,
        'pisot_solutions': list of {'P_desc': [...], 'beta': float, 'next_mod': float},
        'search_complete': bool (LLL only: False if the budget or first_hit stopped it),
        'simplex_points': int,
        'elapsed': float,
      }
    """
    t0 = time.time()
    t = len(Qc) - 1
    L = Qc[0]
    d = q_search.degree_d(case, t, delta)
    A_asc = q_search.reconstruct_A_coeffs(Qc, delta)  # len = 2t + 1 + delta = deg(A) + 1
    assert A_asc[0] == L and A_asc[-1] == L

    if use_astra is None:
        use_astra = (os.environ.get('STAGE1_ASTRA', '1') != '0')
    walk = walk_check(walk_engine) if walk_bound is None else walk_bound.check
    if walk_bound is not None and walk_engine != 'fast':
        raise ValueError('walk_bound is the fast walk; walk_engine must be fast')
    rec = None                  # provenance: only for a walk that is not the reference
    if walk is not None:
        rec = {} if walk_record is None else walk_record
        used = use_astra and _astra_verify is not None
        rec.update(engine=walk_engine, method=None, calls=0, fallbacks=0,
                   caps={'walk': (ASTRA_CAP if astra_cap is None else astra_cap) if used else 0,
                         'late': astra_late_cap or 0, 'lll': max_nodes})
    more = {} if rec is None else {'rec': rec, 'bound': walk_bound}
    if use_astra and _astra_verify is not None:
        if astra_cap is None:
            astra_cap = ASTRA_CAP
        early, walk_cut = _astra_attempt(case, delta, Qc, trace_k, astra_cap, dps, A_asc, d, t0,
                                         walk=walk, trace=walk_trace, **more)
        if early is not None:
            return _with_provenance(early, rec)
    else:
        walk_cut = False

    res = _lll_certify(case, delta, Qc, trace_k, dps, max_nodes, t0, t, L, d, A_asc,
                       first_hit=first_hit, bb_engine=bb_engine, bb_threads=bb_threads)
    if (res['status'] == 'BUDGET_EXCEEDED' and walk_cut and astra_late_cap
            and astra_late_cap > astra_cap):
        # LLL gave up and the first walk was cut short: let the walk run longer.
        late, _ = _astra_attempt(case, delta, Qc, trace_k, astra_late_cap, dps, A_asc, d, t0,
                                 walk=walk, trace=walk_trace, **more)
        if late is not None:
            late['lll_nodes_spent'] = res['bb_nodes']
            return _with_provenance(late, rec)
        res['elapsed'] = time.time() - t0
    return _with_provenance(res, rec)


def _with_provenance(res, rec):
    """Note in rec which method gave the answer. rec is None in python mode: res as it is.

    When the walk finished but the direct test of a polynomial it left did not, no EMPTY is
    accepted, LLL's included: LLL's leaf check is the same numerical root test, and an exact count
    of one root outside says the polynomial IS Pisot. The survivor stays undecided under the method
    ASTRA_UNRESOLVED. FOUND stands. This only ever turns EMPTY into undecided. It applies in test
    runs of the fast walk too, so there a disagreement shows as undecided and not as EMPTY."""
    if rec is None:
        return res
    method = res.get('method') or 'lll'                 # LLL's early answers name no method
    if rec.get('unresolved') and res['status'] != 'FOUND':
        rec['withheld'] = {'status': res['status'], 'method': method}
        method = ASTRA_UNRESOLVED
        res = dict(res, status='BUDGET_EXCEEDED')
    rec['method'] = method
    return dict(res, method=method)                     # the row and its provenance name the same one


def _astra_attempt(case, delta, Qc, trace_k, cap, dps, A_asc, d, t0, walk=None, trace=None, rec=None,
                   bound=None):
    """Astra's walk up to cap prefixes, then a direct test of whatever it leaves.
    Returns (result dict or None, walk_cut). None means not settled here;
    walk_cut says the walk stopped at the cap, so a higher cap could still help.
    walk: the walk function (walk_check); None is verify.check.
    trace: None, or a list that gets one record of this walk call (walk_trace.py).
    rec: None in python mode, else the provenance dict of certify_Q_simplex. bound: its walk_bound."""
    L = Qc[0]
    check = _astra_verify.check if walk is None else walk
    if trace is not None:
        import walk_trace   # next to verify.py; outside the try, so a missing module is not swallowed
        check = walk_trace.traced(check, trace, cap)
    if rec is not None:
        if bound is None:
            import verify_fast
        stats = verify_fast.STATS if bound is None else bound.stats
        rec['calls'] += 1
        fallbacks = stats['fallbacks']
    cands, undecided = [], []
    try:
        info = {}
        unres, a_nodes, _ = check(case, delta, Qc, k=trace_k, info=info, max_prefixes=cap)
        status, method, sols = None, 'astra_exact', []
        if unres == 0:
            status = 'EMPTY'
        elif info.get('complete') and len(info['candidates']) == unres:
            cands = info['candidates']
            status, sols = decide_astra_candidates(cands, dps, **({} if rec is None else {'undecided': undecided}),
                                                   **({} if bound is None else {'bound': bound}))
            method = 'astra_candidates'
        if status is None:
            return None, a_nodes > cap
        F0_ex = (Fraction(2 * A_asc[1], L * L)
                 - Fraction(2 * (trace_k + (1 if case == 'A' else 0)), L) - 1)
        return {
            'status': status, 'method': method,
            'd': d, 'L': L, 'F0': float(F0_ex), 'lat_vol': 0.0,
            'lll_box': 0, 'bb_nodes': a_nodes, 'astra_prefixes': a_nodes,
            'leaves_checked': len(cands), 'pisot_solutions': sols,
            'simplex_points': 0, 'elapsed': time.time() - t0,
        }, False
    except Exception as e:
        if rec is not None:
            rec.setdefault('errors', []).append({'cap': cap, 'error': f'{type(e).__name__}: {e}'[:300]})
            if cands and not undecided:     # the walk finished; its candidates were not decided
                undecided.append({'error': repr(e)[:300], 'candidates': len(cands)})
        return None, False  # fall through cleanly to exact LLL
    finally:
        if rec is not None:
            rec['fallbacks'] += stats['fallbacks'] - fallbacks
            if undecided:
                rec.setdefault('unresolved', []).extend({'cap': cap, **u} for u in undecided)


def _lll_certify(case, delta, Qc, trace_k, dps, max_nodes, t0, t, L, d, A_asc, first_hit=False,
                 bb_engine='python', bb_threads=1):
    """Exact LLL + interval branch-and-bound over the whole residue simplex."""

    mp.mp.dps = dps

    # Build D(z) coefficients ascending (length d + 1):
    #   Case B: D(z) = -z * A(z)
    #   Case A: D(z) = z * (z - 1) * A(z) = (z^2 - z) * A(z)
    Dc = [0] * (d + 1)
    if case == 'B':
        for i, c in enumerate(A_asc):
            Dc[i + 1] -= c
        s_sym = -1
        known = {d: -2, d - 1: -(L + 2 * trace_k)}
    else:
        for i, c in enumerate(A_asc):
            Dc[i + 1] -= c
            Dc[i + 2] += c
        s_sym = 1
        known = {d: 2, d - 1: L + 2 * trace_k}
    for i, v in list(known.items()):
        known[d - i] = s_sym * v
    Dd = [i * Dc[i] for i in range(1, d + 1)]

    # Free indices i in 2..floor(d/2) (exclude anti-reciprocal middle where d even, s=-1)
    free = []
    for i in range(2, d // 2 + 1):
        if i in known:
            continue
        if s_sym == -1 and 2 * i == d:
            continue  # forced 0
        free.append(i)
    dim = len(free)
    parity = [Dc[i] & 1 for i in free]

    # Orbits of D(z)/z on |z|=1
    y_roots = sorted(mp.re(r) for r in mp.polyroots([mp.mpf(c) for c in Qc], maxsteps=250, extraprec=40))
    assert len(y_roots) == t
    orbits = []
    if delta == 1:
        orbits.append((-mp.mpf(1), 1))
    if case == 'A':
        orbits.append((mp.mpf(1), 1))
    for yr in y_roots:
        ct = (yr - 2) / 2
        st = mp.sqrt(max(mp.mpf(0), 1 - ct * ct))
        orbits.append((mp.mpc(ct, st), 2))
    assert len(orbits) == dim + 1, (len(orbits), dim)

    def eval_asc(c, x):
        v = mp.mpc(0)
        for a in reversed(c):
            v = v * x + a
        return v

    const_p = [0] * (d + 1)
    for i, v in known.items():
        const_p[i] = v
    basis = []
    for i in free:
        b = [0] * (d + 1)
        b[i] += 1
        if d - i != i:
            b[d - i] += s_sym
        basis.append(b)

    a1 = A_asc[1]
    if case == 'A':
        F0 = Fraction(2 * a1, L * L) - Fraction(2 * (trace_k + 1), L) - 1
    else:
        F0 = Fraction(2 * a1, L * L) - Fraction(2 * trace_k, L) - 1
    F0_mp = mp.mpf(F0.numerator) / F0.denominator
    if F0 <= 0:
        return {'status': 'EMPTY', 'd': d, 'L': L, 'F0': float(F0), 'lat_vol': 0.0,
                'lll_box': 0, 'bb_nodes': 0, 'leaves_checked': 0,
                'pisot_solutions': [], 'simplex_points': 0, 'search_complete': True,
                'elapsed': time.time() - t0}

    r_const, M = [], []
    weights = [w for _, w in orbits]
    for zeta, w in orbits:
        denom = 2 * zeta * eval_asc(Dd, zeta)
        r_const.append(mp.re(-eval_asc(const_p, zeta) / denom))
        M.append([mp.re(-eval_asc(b, zeta) / denom) for b in basis])

    # Sanity-check exact residue sum identity sum w_j r_j == F0
    err_c = abs(sum(weights[j] * r_const[j] for j in range(dim + 1)) - F0_mp)
    err_m = max((abs(sum(weights[j] * M[j][k] for j in range(dim + 1))) for k in range(dim)), default=mp.mpf(0))
    assert err_c < mp.mpf('1e-35') and err_m < mp.mpf('1e-35'), (err_c, err_m)

    # Parameterize u_k = parity[k] + 2 * n_k, n in Z^dim
    c_vec = [weights[j] * (r_const[j] + sum(M[j][k] * parity[k] for k in range(dim))) for j in range(dim + 1)]
    G = [[weights[j] * 2 * M[j][k] for k in range(dim)] for j in range(dim + 1)]

    # Exact parity-lattice volume
    G_sub = mp.matrix([[G[j][k] for k in range(dim)] for j in range(1, dim + 1)])
    detG = abs(mp.det(G_sub))
    lat_vol = float((F0_mp ** dim) / (mp.factorial(dim) * detG))

    # LLL reduce normalized columns G[:, k] / F0 in R^{dim+1}
    B_cols = [[float(G[j][k] / F0_mp) for j in range(dim + 1)] for k in range(dim)]
    _, U_cols = lll_reduce(B_cols)
    U_mp = mp.matrix([[U_cols[col][row] for col in range(dim)] for row in range(dim)])
    assert abs(int(round(float(mp.det(U_mp))))) == 1

    G_red_sub = G_sub * U_mp
    G_red_inv = G_red_sub ** -1
    c_sub = mp.matrix([c_vec[j] for j in range(1, dim + 1)])
    m0 = -(G_red_inv * c_sub)
    verts_m = [[m0[k] for k in range(dim)]]
    for col in range(dim):
        verts_m.append([m0[k] + F0_mp * G_red_inv[k, col] for k in range(dim)])

    ranges = []
    box_pts = 1
    for k in range(dim):
        lo = min(v[k] for v in verts_m)
        hi = max(v[k] for v in verts_m)
        # Widen slightly for float safety, then exact check at leaves
        ilo = int(mp.floor(lo - mp.mpf('1e-12'))) + 1
        ihi = int(mp.ceil(hi + mp.mpf('1e-12'))) - 1
        ranges.append((ilo, ihi))
        box_pts *= max(0, ihi - ilo + 1)

    if box_pts == 0:
        return {'status': 'EMPTY', 'd': d, 'L': L, 'F0': float(F0), 'lat_vol': lat_vol,
                'lll_box': 0, 'bb_nodes': 0, 'leaves_checked': 0,
                'pisot_solutions': [], 'simplex_points': 0, 'search_complete': True,
                'elapsed': time.time() - t0}

    # Order coordinates narrowest-first for fastest branch-and-bound pruning
    order = sorted(range(dim), key=lambda k: (ranges[k][1] - ranges[k][0], k))
    G_full_mp = [[sum(G[j][r] * U_cols[order[k]][r] for r in range(dim)) for k in range(dim)]
                 for j in range(dim + 1)]
    ord_ranges = [ranges[k] for k in order]
    G_flt = [[float(G_full_mp[j][k]) for k in range(dim)] for j in range(dim + 1)]
    c_flt = [float(c_vec[j]) for j in range(dim + 1)]

    rem_max = [[0.0] * (dim + 1) for _ in range(dim + 1)]
    for j in range(dim + 1):
        acc = 0.0
        for k in range(dim - 1, -1, -1):
            lo, hi = ord_ranges[k]
            g = G_flt[j][k]
            acc += g * hi if g >= 0 else g * lo
            rem_max[j][k] = acc

    bb_nodes = 0
    leaves_checked = 0
    simplex_points = 0
    pisot_solutions = []
    budget_hit = False
    stopped = False             # first_hit: a Pisot solution was found, stop
    # rows[k][j]: the running sum of constraint j with the first k coordinates set. Each
    # row is written from the row above by one addition and never subtracted back, so
    # its rounding error is at most k additions' worth, however many nodes are walked.
    # (Adding and subtracting on one shared row lets the error grow with the node count,
    # and the pruning line below has only 1e-6 of room.)
    rows = [list(c_flt)] + [[0.0] * (dim + 1) for _ in range(dim)]
    mv_ord = [0] * dim

    def check_leaf(mv_ord):
        """Exact check of one leaf; True if it gives a Pisot solution."""
        nonlocal simplex_points
        for j in range(dim + 1):
            xj = c_vec[j] + sum(G_full_mp[j][r] * mv_ord[r] for r in range(dim))
            if xj <= 0:
                return False
        simplex_points += 1
        # Reconstruct original m -> n = U * m -> u -> P
        mv = [0] * dim
        for pos, orig_k in enumerate(order):
            mv[orig_k] = mv_ord[pos]
        nv = [sum(U_cols[c][r] * mv[c] for c in range(dim)) for r in range(dim)]
        uv = [parity[r] + 2 * nv[r] for r in range(dim)]
        Uc = list(const_p)
        for r, idx_i in enumerate(free):
            Uc[idx_i] += uv[r]
            if d - idx_i != idx_i:
                Uc[d - idx_i] += s_sym * uv[r]
        if case == 'B':
            Pc = [(Dc[i] - Uc[i]) // 2 for i in range(d + 1)]
            assert all((Dc[i] - Uc[i]) % 2 == 0 for i in range(d + 1))
        else:
            Pc = [(Uc[i] - Dc[i]) // 2 for i in range(d + 1)]
            assert all((Uc[i] - Dc[i]) % 2 == 0 for i in range(d + 1))
        P_desc = list(reversed(Pc))
        rts = mp.polyroots([mp.mpf(c) for c in P_desc], maxsteps=250, extraprec=30)
        mods = sorted((abs(r) for r in rts), reverse=True)
        is_pisot = (mods[0] > 1 + mp.mpf('1e-9') and mods[1] < 1 - mp.mpf('1e-9'))
        if is_pisot:
            pisot_solutions.append({
                'P_desc': P_desc, 'beta': float(mods[0]), 'next_mod': float(mods[1])
            })
        return is_pisot

    def rec(k):
        nonlocal bb_nodes, leaves_checked, budget_hit, stopped
        if budget_hit or stopped:
            return
        bb_nodes += 1
        if bb_nodes > max_nodes:
            budget_hit = True
            return
        if k == dim:
            leaves_checked += 1
            if check_leaf(mv_ord) and first_hit:
                stopped = True
            return

        lo, hi = ord_ranges[k]
        cur, nxt = rows[k], rows[k + 1]
        for val in range(lo, hi + 1):
            ok = True
            for j in range(dim + 1):
                if cur[j] + G_flt[j][k] * val + rem_max[j][k + 1] <= -1e-6:
                    ok = False
                    break
            if ok:
                mv_ord[k] = val
                for j in range(dim + 1):
                    nxt[j] = cur[j] + G_flt[j][k] * val
                rec(k + 1)

    if bb_engine == 'c':
        bb_nodes, budget_hit, stopped, leaves_checked = _bb_walk_c(
            dim, max_nodes, bb_threads, first_hit, ord_ranges, G_flt, c_flt, rem_max, check_leaf)
    elif bb_engine == 'python':
        rec(0)
    else:
        raise ValueError(f'bb_engine must be python or c, not {bb_engine!r}')
    # A verified solution settles the survivor whether or not the box was finished.
    status = 'FOUND' if pisot_solutions else ('BUDGET_EXCEEDED' if budget_hit else 'EMPTY')
    return {
        'status': status, 'method': 'lll', 'd': d, 'L': L, 'F0': float(F0), 'lat_vol': lat_vol,
        'lll_box': box_pts, 'bb_nodes': bb_nodes, 'leaves_checked': leaves_checked,
        'pisot_solutions': pisot_solutions, 'simplex_points': simplex_points,
        'search_complete': not (budget_hit or stopped),
        'elapsed': time.time() - t0,
    }


def _y_poly_phi(n):
    import math
    def mul(a, b):
        res = [0.0] * (len(a) + len(b) - 1)
        for i, x in enumerate(a):
            for j, y in enumerate(b): res[i + j] += x * y
        return res
    rs = [2.0 + 2.0 * math.cos(2 * math.pi * k / n) for k in range(1, n // 2 + 1)
          if math.gcd(k, n) == 1 and 2 * k < n]
    p = [1.0]
    for r in rs: p = mul(p, [-r, 1.0])
    return [int(round(c)) for c in reversed(p)]


def _poly_mul(a, b):
    res = [0] * (len(a) + len(b) - 1)
    for i, x in enumerate(a):
        for j, y in enumerate(b): res[i + j] += x * y
    return res


def self_test():
    Q3, Q5, Q7 = _y_poly_phi(3), _y_poly_phi(5), _y_poly_phi(7)
    Q_d16 = _poly_mul(_poly_mul(Q3, Q5), Q7)
    Q_b9 = [3, -43, 253, -792, 1432, -1523, 934, -313, 51, -3]
    Q_b10 = [2, -33, 228, -860, 1937, -2679, 2258, -1119, 306, -41, 2]
    Q_a11 = [2, -35, 261, -1086, 2774, -4511, 4691, -3058, 1195, -259, 27, -1]

    print('=== pisot_solver.py Self-Test ===')
    r16 = certify_Q_simplex('A', 1, Q_d16, trace_k=1)
    print(f"  d16A (trace -1, L=1): status={r16['status']} method={r16['method']} pisot={len(r16['pisot_solutions'])} "
          f"beta={r16['pisot_solutions'][0]['beta']:.6f} ({r16['elapsed']:.3f}s)")
    assert r16['status'] == 'FOUND' and len(r16['pisot_solutions']) == 1
    assert abs(r16['pisot_solutions'][0]['beta'] - 2.0155608) < 1e-5

    rb9 = certify_Q_simplex('B', 1, Q_b9, trace_k=2)
    print(f"  B9 d1 L3 (d=21):      status={rb9['status']} method={rb9['method']} "
          f"nodes={rb9['bb_nodes']:,} ({rb9['elapsed']:.3f}s)")
    assert rb9['status'] == 'EMPTY'

    rb10 = certify_Q_simplex('B', 1, Q_b10, trace_k=2)
    print(f"  B10 d1 L2 (d=23):     status={rb10['status']} method={rb10['method']} "
          f"nodes={rb10['bb_nodes']:,} ({rb10['elapsed']:.3f}s)")
    assert rb10['status'] == 'EMPTY'

    ra11 = certify_Q_simplex('A', 1, Q_a11, trace_k=2)
    print(f"  A11 d1 L2 (d=26):     status={ra11['status']} method={ra11['method']} "
          f"nodes={ra11['bb_nodes']:,} ({ra11['elapsed']:.3f}s)")
    assert ra11['status'] == 'EMPTY' and ra11['method'] == 'astra_exact'
    print('SELF-TEST PASSED!')


def check_results():
    survs = []
    res_path = os.path.join(BASE, 'q_search_results.jsonl')
    if os.path.exists(res_path):
        for ln in open(res_path):
            if not ln.strip(): continue
            r = json.loads(ln)
            for s in r.get('survivors', []):
                survs.append(('done', r['case'], r['t'], r['delta'], r['L'], s))
    # Cells kept as their own files under ledger/ are part of the ledger too.
    import committed_ledger
    for r in committed_ledger.archive().iter_rows('', committed_ledger.archive_dir_of(res_path)):
        for s in r.get('survivors', []):
            survs.append(('done', r['case'], r['t'], r['delta'], r['L'], s))
    for p in sorted(glob.glob(os.path.join(BASE, 'q_search_checkpoint', 'split_*.json'))):
        try: d = json.load(open(p))
        except Exception: continue
        for s in d.get('survivors', []):
            survs.append(('ckpt', d['case'], d['t'], d['delta'], d['L'], s))
    print(f'Certifying {len(survs)} Stage-2 AM-GM survivors via LLL Stage-1...')
    empty = found = budget = 0
    for i, (src, case, t, delta, L, s) in enumerate(survs, 1):
        res = certify_Q_simplex(case, delta, s['Q'], trace_k=2)
        if res['status'] == 'EMPTY': empty += 1
        elif res['status'] == 'FOUND': found += 1
        else: budget += 1
        print(f"  #{i:2d} [{src}] ({case}{t} d{delta} L{L} deg={res['d']}) "
              f"status={res['status']} box={res['lll_box']:,} leaves={res['leaves_checked']} "
              f"({res['elapsed']:.3f}s)")
        if res['pisot_solutions']:
            print('     PISOT FOUND:', res['pisot_solutions'])
    print(f'SUMMARY: EMPTY={empty}, PISOT_FOUND={found}, BUDGET_EXCEEDED={budget}')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--self-test', action='store_true')
    ap.add_argument('--check-results', action='store_true')
    args = ap.parse_args()
    if args.self_test:
        self_test()
    if args.check_results:
        check_results()
    if not (args.self_test or args.check_results):
        self_test()
