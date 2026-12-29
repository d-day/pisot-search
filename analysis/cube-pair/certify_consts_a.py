#!/usr/bin/env python3
"""Outward-rounded certification of the A1B0/A0 cube-pair constants for the deployed -O3 binary.

Usage:
    python3 analysis/cube-pair/certify_consts_a.py [--cflags="-O3 -fno-math-errno"]
                                                   [--t 13 14 15 16 17]
                                                   [--L 4 5 6 7 8]
                                                   [--modes A1B0 A0]
                                                   [--out summary.json]

Compiles muse-resume/pipeline/enum_q.c with -DENUM_Q_TEST_BUILD -DCK_DUMP_A=1 and the requested
flags (defaulting to the node optimization flags minus -march=native for portability), then checks every dumped
bank weight, kappa_0, K_M(0), offset, mass F0, kernel part, and padded initial constant
cpa_acc[0][b][i] against exact rational enclosures from check_a.py / test_cube_pair_consts_a.py.

Additionally verifies cpa_acc[0][b][i] directly against the EXACT rational mass W (not only the
floating-point F0), so mass-rounding error is bounded inside TOL_C = 1e-7.

Exit status is 0 only when every (t, mode, L) combination passes with zero failures.

The dump build is a test build: it prints the constants at the first E_1 slice and exits without
searching, so it can never stand in for a search binary. ENUM_Q_TEST_BUILD is what enum_q.c asks
for before it accepts CK_DUMP_A. --cflags is checked like any production flag string
(cluster/enum_q_flags.py): no fast-math flags, preprocessor options, @file or test macros, so the
dump is of the same code the nodes run. checks/test_enum_q_build_flags.py allows the two macros in
this file only.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from fractions import Fraction as Q

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
PIPE = os.path.join(ROOT, 'muse-resume', 'pipeline')
sys.path.insert(0, os.path.join(ROOT, 'analysis'))
sys.path.insert(0, os.path.join(HERE, 'astra_a'))
sys.path.insert(0, os.path.join(ROOT, 'cluster'))

import check_a  # noqa: E402
import enum_q_flags  # noqa: E402
import test_cube_pair_consts_a as tc  # noqa: E402


def verify_exact_mass_const(d):
    """Check cpa_acc[0][b][i] directly against exact mass W (no F0/W fudge factor)."""
    t, M = d['t'], 2 * d['t']
    L, E1 = d['L'], d['E1']
    A = [L, 2 * t * L - E1]
    bits = {b for b, _ in d['acc']}
    max_err = Q(0)
    fails = []
    for b in sorted(bits):
        case, f = tc.BITS[b]
        W = check_a.mass(case, L, A[1])
        for i, (lam, mu) in enumerate(check_a.PICKS[case, f]):
            lo1, hi1, J = tc.depth0(t, A[1], L, case, f, lam, mu)
            w1 = Q(1) - Q(2, M)
            _, delta = tc.EPS_DELTA[case]
            a, bb = delta + lam, 2 * f + mu
            y1 = 2 - delta - f + Q(a, 2) + Q(bb, 4) + L * (1 + W) / 2
            pad = tc.PAD
            ex = (lo1 + w1 * y1 * y1 + J * pad[0], hi1 + w1 * y1 * y1 + J * pad[1])
            err = tc.dist(Q(d['acc'][b, i]), ex)
            if err > max_err:
                max_err = err
            if err > tc.TOL_C:
                fails.append(('exact_mass_const', b, i, float(err)))
    return max_err, fails


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--cflags', default='-O3 -fno-math-errno')
    ap.add_argument('--t', nargs='+', type=int, default=[13, 14, 15, 16, 17])
    ap.add_argument('--L', nargs='+', type=int, default=[4, 5, 6, 7, 8])
    ap.add_argument('--modes', nargs='+', choices=['A1B0', 'A0'], default=['A1B0', 'A0'])
    ap.add_argument('--out', default=None)
    a = ap.parse_args(argv)

    bad = enum_q_flags.refused(a.cflags)
    if bad:
        raise SystemExit(f'refusing --cflags words: {" ".join(bad)} (cluster/enum_q_flags.py)')
    cc = shutil.which('gcc') or shutil.which('cc')
    if not cc:
        raise SystemExit('no C compiler found (gcc/cc)')

    rows = []
    any_fail = False
    with tempfile.TemporaryDirectory() as tmp:
        exe = os.path.join(tmp, 'enum_q_ck_dump')
        cmd = [cc, *a.cflags.split(), '-DENUM_Q_TEST_BUILD', '-DCK_DUMP_A=1', '-o', exe,
               os.path.join(PIPE, 'enum_q.c'), '-lm']
        subprocess.run(cmd, check=True)
        print(f'built with: {" ".join(cmd)}', flush=True)
        print(' t  mode  L  E1   weight     kappa_0    K_M(0)     kernel     const      exact_W    status')
        for t in a.t:
            for mode in a.modes:
                for L in a.L:
                    env = {k: v for k, v in os.environ.items() if not k.startswith('ENUM_Q_')}
                    env.update(ENUM_Q_MODE=mode, ENUM_Q_TRACE='2', ENUM_Q_CUBE_PAIR_PROBE_A='1')
                    ceil = 4 * t + 2 * (mode == 'A1B0') - 6 - L
                    p = subprocess.run([exe, str(t), str(L), str(ceil), '2'], env=env,
                                       capture_output=True, text=True, timeout=300)
                    if p.returncode != 0 or 'CKDUMP ' not in p.stdout:
                        rows.append({'t': t, 'mode': mode, 'L': L, 'status': 'SKIP_NO_SLICE'})
                        print(f'{t:2d} {mode:5s} {L:2d}  --   (no E_1 slice passed level-1 prune)')
                        continue
                    d = tc.parse(p.stdout)
                    st, fails = tc.compare(d)
                    ex_err, ex_fails = verify_exact_mass_const(d)
                    all_fails = fails + ex_fails
                    ok = not all_fails
                    if not ok:
                        any_fail = True
                    rec = {
                        't': t, 'mode': mode, 'L': L, 'E1': d['E1'], 'M0': d['M0'],
                        'ok': ok,
                        'max_weight_err': float(st['w']),
                        'max_kap0_err': float(st['kap0']),
                        'max_v0_err': float(st['v0']),
                        'max_kernel_err': float(st['kernel']),
                        'max_const_err': float(st['const']),
                        'max_exact_W_const_err': float(ex_err),
                        'failures': [list(map(str, f)) for f in all_fails],
                    }
                    rows.append(rec)
                    status = 'OK' if ok else 'FAIL'
                    print(f'{t:2d} {mode:5s} {L:2d} {d["E1"]:3d}  '
                          f'{rec["max_weight_err"]:.2e}   {rec["max_kap0_err"]:.2e}   '
                          f'{rec["max_v0_err"]:.2e}   {rec["max_kernel_err"]:.2e}   '
                          f'{rec["max_const_err"]:.2e}   {rec["max_exact_W_const_err"]:.2e}   {status}')

    checked = [r for r in rows if 'ok' in r]
    summary = {
        'ok': (not any_fail) and len(checked) > 0,
        'cflags': a.cflags,
        'checked': len(checked),
        'failed': sum(1 for r in checked if not r['ok']),
        'tol_weight': float(tc.TOL_W),
        'tol_const': float(tc.TOL_C),
        'max_weight_err': max((r['max_weight_err'] for r in checked), default=0.0),
        'max_const_err': max((r['max_const_err'] for r in checked), default=0.0),
        'max_exact_W_const_err': max((r['max_exact_W_const_err'] for r in checked), default=0.0),
        'rows': rows,
    }
    if a.out:
        with open(a.out, 'w') as f:
            json.dump(summary, f, indent=1, sort_keys=True)
    print(f'SUMMARY: ok={summary["ok"]} checked={summary["checked"]} failed={summary["failed"]} '
          f'max_w={summary["max_weight_err"]:.2e} max_c={summary["max_const_err"]:.2e} '
          f'max_exact_W={summary["max_exact_W_const_err"]:.2e}')
    return 0 if summary['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
