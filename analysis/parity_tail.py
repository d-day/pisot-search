#!/usr/bin/env python3
"""Tail-penalty parity gate (enum_q v0.5).

The tail penalty only removes prefixes all of whose completions violate the whole-polynomial
AM-GM bound, and every leaf that enum_q emits has passed that same bound with its exact
discriminant.  So switching the penalty off must not change the output at all:

    ENUM_Q_TAIL=1  and  ENUM_Q_TAIL=0   =>   identical Q lines.

The comparison is done with ENUM_Q_LEAF_FACTORED=0, where the leaf sets are large (thousands of
Q per task at t = 9..10), which makes it a much sharper zero-false-prune test than comparing
Stage-2 survivors.  Every recorded Stage-2 survivor in q_search_results.jsonl for the tested
tasks is also checked to be present.

Usage:
  python3 analysis/parity_tail.py            # default suite
  python3 analysis/parity_tail.py --quick
"""
import argparse, json, os, re, subprocess, sys, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)


def enum_bin():
    if os.environ.get('ENUM_Q_BIN'):
        return os.environ['ENUM_Q_BIN']
    for nm in ('enum_q.exe', 'enum_q'):
        p = os.path.join(PIPE, nm)
        if os.path.exists(p):
            return p
    raise SystemExit('enum_q binary not found; build it first')


def run(t, L, ceil, mode, trace_k, tail, e1=None):
    args = [enum_bin(), str(t), str(L), str(ceil.numerator), str(ceil.denominator)]
    if e1 is not None:
        args += [str(e1[0]), str(e1[1]), '1', '0', '1', '0']
    env = dict(os.environ, ENUM_Q_MODE=mode, ENUM_Q_TRACE=str(trace_k),
               ENUM_Q_LEAF_FACTORED='0', ENUM_Q_TAIL='1' if tail else '0')
    t0 = time.time()
    p = subprocess.run(args, env=env, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    m = re.search(r'nodes_total=(\d+)', p.stderr)
    return [ln for ln in p.stdout.splitlines() if ln.strip()], int(m.group(1)), time.time() - t0


def recorded_survivors(only=None):
    """{cell: [Q as text]} from the committed ledger: the main file and the per-cell files."""
    import committed_ledger
    out = {}
    path = os.path.join(PIPE, 'q_search_results.jsonl')
    for r in committed_ledger.archive().iter_rows(path, committed_ledger.archive_dir_of(path), only):
        out[(r['case'], r['t'], r['delta'], r['L'])] = [' '.join(map(str, s['Q']))
                                                       for s in r.get('survivors', [])]
    return out


def check(case, t, delta, L, trace_k=2, shared=False, e1=None, rec=None):
    import q_search
    ceil = q_search.ceiling(case, t, delta, L, trace_k=trace_k)
    if ceil <= 0:
        return None
    mode = 'A1B0' if shared else f'{case}{delta}'
    on, n_on, t_on = run(t, L, ceil, mode, trace_k, True, e1)
    off, n_off, t_off = run(t, L, ceil, mode, trace_k, False, e1)
    assert on == off, (f'OUTPUT MISMATCH {(case, t, delta, L, trace_k, mode, e1)}: '
                       f'{len(on)} lines with tail vs {len(off)} without; '
                       f'missing={sorted(set(off) - set(on))[:5]}')
    nrec = 0
    if rec is not None and trace_k == 2 and e1 is None:
        keys = [(case, t, delta, L)] + ([('B', t, 0, L), ('A', t, 1, L)] if shared else [])
        for k in keys:
            for q in rec.get(k, []):
                assert q in set(on), f'recorded survivor missing for {k}: {q}'
                nrec += 1
    sl = '' if e1 is None else f' E1={e1[0]}..{e1[1]}'
    print(f'  PASS ({case},t={t},d={delta},L={L},tr=-{trace_k},{mode}{sl}) {len(on):6d} Q identical'
          f'{f", {nrec} recorded survivors present" if nrec else ""} | '
          f'v0.4 {n_off:10d} nodes {t_off:7.1f}s | v0.5 {n_on:10d} nodes {t_on:7.1f}s | '
          f'{n_off / max(n_on, 1):4.1f}x nodes {t_off / max(t_on, 1e-9):4.1f}x time', flush=True)
    return n_off, n_on, t_off, t_on, len(on)


# End-to-end controls: true AM-GM survivors must be emitted by the default configuration.
#   P1   : the trace -1 witness (d = 16), whole task (A, t=6, delta=1, L=1)
#   P2   : the trace -2 witness (d = 38), t = 17, L = 1, its (E1,E2,E3) prefix slice
#   Sub2 : an L = 2, d = 36 AM-GM survivor (t = 16), its (E1,E2,E3) prefix slice
CONTROLS = [
    ('P1 (d=16, tr=-1)', 'A1', 1, ['6', '1', '21', '2'],
     '1 -9 30 -46 33 -10 1'),
    ('P2 (d=38, tr=-2)', 'A1', 2, ['17', '1', '63', '2', '29', '29', '382', '382', '3026', '3026'],
     '1 -29 382 -3026 16087 -60660 167201 -342208 523099 -595993 501452 -306307 132306 -38868 7331 -813 46 -1'),
    ('Sub2 (L=2, d=36, tr=-2)', 'A1', 2, ['16', '2', '29', '1', '53', '53', '632', '632', '4486', '4486'],
     '2 -53 632 -4486 21131 -69723 165819 -288158 367076 -340882 227521 -106549 33735 -6826 808 -48 1'),
]


def run_controls():
    for name, mode, trace_k, args, line in CONTROLS:
        env = dict(os.environ, ENUM_Q_MODE=mode, ENUM_Q_TRACE=str(trace_k))
        for k in ('ENUM_Q_TAIL', 'ENUM_Q_VB', 'ENUM_Q_LEAF_FACTORED'):
            env.pop(k, None)
        t0 = time.time()
        p = subprocess.run([enum_bin()] + args, env=env, capture_output=True, text=True)
        assert p.returncode == 0, p.stderr
        out = [ln for ln in p.stdout.splitlines() if ln.strip()]
        m = re.search(r'nodes_total=(\d+)', p.stderr)
        assert line in out, f'CONTROL LOST: {name} is not in the output ({len(out)} Q emitted)'
        print(f'  PASS control {name:24s}: witness emitted ({len(out)} Q, {int(m.group(1)):,} nodes, '
              f'{time.time() - t0:.1f}s)', flush=True)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--quick', action='store_true')
    a = ap.parse_args()
    run_controls()
    suite = []
    for t in ((7, 8) if a.quick else (7, 8, 9)):
        for case in 'AB':
            for delta in (0, 1):
                for L in ((2, 4) if a.quick else (2, 3, 4, 6)):
                    suite.append((case, t, delta, L, 2, False, None))
        for L in (2, 3):
            suite.append(('A', t, 1, L, 2, True, None))
    suite += [('A', 7, 0, 2, 1, False, None), ('B', 7, 1, 3, 1, False, None),
              ('B', 8, 1, 2, 1, False, (27, 29))]
    if not a.quick:
        suite += [('B', 10, 1, 2, 2, False, None), ('A', 10, 0, 4, 2, False, None),
                  ('A', 10, 1, 2, 2, True, None), ('B', 10, 1, 3, 2, False, None),
                  ('B', 10, 1, 4, 2, False, None), ('B', 11, 1, 2, 2, False, None)]
    rec = recorded_survivors({(c, t, d, L) for (c, t, d, L, *_) in suite})
    tot = [0, 0, 0.0, 0.0, 0]
    n = 0
    for s in suite:
        r = check(*s, rec=rec)
        if r:
            n += 1
            for i in range(5):
                tot[i] += r[i]
    print(f'parity_tail: {n} tasks, {tot[4]:,} Q lines identical with and without the tail penalty; '
          f'nodes {tot[0]:,} -> {tot[1]:,} ({tot[0] / max(tot[1], 1):.2f}x), '
          f'time {tot[2]:.0f}s -> {tot[3]:.0f}s ({tot[2] / max(tot[3], 1e-9):.2f}x)')
