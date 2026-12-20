#!/usr/bin/env python3
"""Solution-integrity tooling for the trace -2 Pisot search.

Two independent jobs, deliberately stdlib-only and importing nothing
from the pipeline it checks (q_search / pisot_solver / worker):

1. bundle  -- per-half-degree certificate bundle. Streams the results
   ledger, recomputes the certified task universe from the caps tables
   (copied from worker.py; caps_version hash uses worker.py's formula,
   so a bundle records exactly which caps it was checked against), and
   writes certificates/trace2_t<t>_certificate.json plus a Markdown
   summary: universe size, completed/missing/extra tasks, Q_count,
   nodes, survivors by LLL status, undecided count, ledger SHA-256.

2. replay  -- independent replay checker. Re-derives every sampled
   survivor from first principles: reconstructs A(z) from Q(y) with its
   own convolution, verifies leading coefficient == L, degree, ceiling,
   recorded A_coeffs_asc, LB <= F0, LLL status sanity (FOUND requires
   solutions, EMPTY forbids them, BUDGET_EXCEEDED/ERROR/missing counts
   as undecided, never as ruled out), duplicate keys and duplicate
   survivor Q within a task. Deterministic sampling with --seed.

Usage:
  python3 cluster/solution_integrity.py bundle --t 12
  python3 cluster/solution_integrity.py bundle --t 12 --t 13
  python3 cluster/solution_integrity.py replay --sample 2000 --seed 1
  python3 cluster/solution_integrity.py replay --full

Exit code 0 = clean, 1 = integrity findings, 2 = usage/IO error.
"""
import argparse
import hashlib
import json
import os
import random
import re
import subprocess
import sys
from fractions import Fraction
from math import comb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_LEDGER = os.path.join(
    ROOT, 'muse-resume', 'pipeline', 'q_search_results.jsonl')
CERT_DIR = os.path.join(ROOT, 'certificates')

# --- caps tables, copied from muse-resume/pipeline/worker.py ---------
# If worker.py's tables change, caps_version below changes with them
# only if these copies are updated too; the bundle records the hash so
# a stale copy is detectable against a run's shadow-ledger caps_version.
CLAIMED = [(22, 6, 9), (25, 9, 10), (28, 9, 12), (30, 11, 13),
           (32, 11, 13), (34, 12, 14), (35, 13, 14), (36, 13, 15),
           (37, 14, 15)]
WEAKER = [(22, 14, 17), (25, 15, 19), (28, 17, 19), (30, 17, 20),
          (32, 18, 21), (34, 19, 21), (35, 19, 22), (36, 20, 22),
          (37, 20, 23)]
ASTRA_EXCL_L = {
    (12, 'B', 0): 9,  (12, 'B', 1): 8,  (12, 'A', 0): 9,  (12, 'A', 1): 8,
    (13, 'B', 0): 9,  (13, 'B', 1): 9,  (13, 'A', 0): 9,  (13, 'A', 1): 9,
    (14, 'B', 0): 10, (14, 'B', 1): 10, (14, 'A', 0): 10, (14, 'A', 1): 10,
    (15, 'B', 0): 11, (15, 'B', 1): 10, (15, 'A', 0): 11, (15, 'A', 1): 10,
    (16, 'B', 0): 11, (16, 'B', 1): 11, (16, 'A', 0): 11, (16, 'A', 1): 11,
    (17, 'B', 0): 12, (17, 'B', 1): 11, (17, 'A', 0): 12,
}
TRACE_K = 2
D_MAX = 37
CASE_DELTA = (('A', 0), ('A', 1), ('B', 0), ('B', 1))
KNOWN_LLL_STATUSES = {'EMPTY', 'FOUND', 'BUDGET_EXCEEDED', 'ERROR'}


def ceiling(case, t, delta, L):
    if case == 'A':
        return Fraction(4 * t + 2 * delta - 2 * (TRACE_K + 1) - L, 2)
    return Fraction(4 * t + 2 * delta - 2 * TRACE_K - L, 2)


def degree_d(case, t, delta):
    return 2 * t + delta + (3 if case == 'A' else 2)


def l_cap(case, t, delta, d, caps_mode='certified'):
    if caps_mode == 'none':
        return 60
    if caps_mode == 'large':
        return 16 if case == 'A' else 19
    table = CLAIMED if caps_mode in ('claimed', 'certified') else WEAKER
    cap = 60
    for dmax, ca, cb in table:
        if d <= dmax:
            cap = ca if case == 'A' else cb
            break
    if caps_mode in ('claimed', 'certified'):
        excl = ASTRA_EXCL_L.get((t, case, delta))
        if excl is not None and excl - 1 < cap:
            cap = excl - 1
    return cap


def caps_version(caps_mode='certified'):
    """Same formula as worker.py's shadow-ledger caps_version."""
    return hashlib.sha256(json.dumps(
        [caps_mode, CLAIMED, WEAKER,
         sorted((list(k), v) for k, v in ASTRA_EXCL_L.items())],
        sort_keys=True).encode()).hexdigest()[:12]


def task_universe(t, caps_mode='certified'):
    """Certified task set for half-degree t, mirroring worker.py:
    L>=2, ceiling>0, d<=37, L<=l_cap. Live exclusions (PISOT_EXCLUSIONS)
    are runtime state and intentionally not baked in here."""
    out = []
    for L in range(2, 61):
        for case, delta in CASE_DELTA:
            if ceiling(case, t, delta, L) <= 0:
                continue
            d = degree_d(case, t, delta)
            if d > D_MAX or L > l_cap(case, t, delta, d, caps_mode):
                continue
            out.append((case, t, delta, L))
    return sorted(out)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def git_head():
    try:
        return subprocess.check_output(
            ['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    except Exception:
        return 'unknown'


def iter_ledger(path):
    """Yield (lineno, row_or_None, error_or_None). Partial trailing
    rows (mid-append reads) are reported, not silently skipped."""
    with open(path, 'r', encoding='utf-8') as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                yield i, json.loads(line), None
            except json.JSONDecodeError as e:
                yield i, None, f'line {i}: invalid JSON ({e.msg})'


def row_key(row):
    return (row.get('case'), row.get('t'), row.get('delta'), row.get('L'))


def survivor_status_counts(rows):
    counts = {}
    undecided = 0
    for row in rows:
        for s in row.get('survivors') or []:
            st = s.get('lll_status')
            counts[st] = counts.get(st, 0) + 1
            if st != 'EMPTY' and st != 'FOUND':
                undecided += 1
    return counts, undecided


_NODES_RE = re.compile(r'nodes_total=(\d+)')


def row_nodes(row):
    m = _NODES_RE.search(row.get('stderr') or '')
    return int(m.group(1)) if m else 0


# --- bundle -----------------------------------------------------------

def bundle(args):
    if not os.path.exists(args.ledger):
        print(f'ledger not found: {args.ledger}', file=sys.stderr)
        return 2
    ledger_sha = sha256_file(args.ledger)
    by_t = {}
    findings = []
    seen = {}
    for lineno, row, err in iter_ledger(args.ledger):
        if err:
            findings.append(err)
            continue
        key = row_key(row)
        if key in seen:
            findings.append(
                f'duplicate ledger key {key} at lines {seen[key]} and {lineno}')
        seen.setdefault(key, lineno)
        by_t.setdefault(row.get('t'), []).append(row)

    os.makedirs(args.out_dir, exist_ok=True)
    exit_code = 1 if findings else 0
    for t in args.t:
        universe = task_universe(t, args.caps_mode)
        rows = by_t.get(t, [])
        done_keys = {row_key(r) for r in rows}
        missing = [k for k in universe if k not in done_keys]
        extra = sorted(k for k in done_keys if k not in set(universe))
        counts, undecided = survivor_status_counts(rows)
        cert = {
            'kind': 'trace2_half_degree_certificate',
            'trace': -TRACE_K,
            't': t,
            'caps_mode': args.caps_mode,
            'caps_version': caps_version(args.caps_mode),
            'git_head': args.git_head or git_head(),
            'ledger': os.path.relpath(args.ledger, ROOT),
            'ledger_sha256': ledger_sha,
            'universe_tasks': len(universe),
            'completed_tasks': len([k for k in universe if k in done_keys]),
            'missing_tasks': [list(k) for k in missing],
            'extra_tasks_outside_universe': [list(k) for k in extra],
            'complete': not missing,
            'Q_count_total': sum(r.get('Q_count') or 0 for r in rows),
            'nodes_total': sum(row_nodes(r) for r in rows),
            'survivors_total': sum(len(r.get('survivors') or []) for r in rows),
            'survivors_by_lll_status': {str(k): v for k, v in
                                        sorted(counts.items(), key=lambda kv: str(kv[0]))},
            'valid_pisots': counts.get('FOUND', 0),
            'undecided_survivors': undecided,
            'duplicate_survivor_Q': sum(
                len(r.get('survivors') or [])
                - len({tuple(s.get('Q') or []) for s in r.get('survivors') or []})
                for r in rows),
            'caveats': [
                'Units |c0|=1, L>=2 enumeration; L=1 handled by proof.',
                'Conditional on certified Smyth LP L-caps + Astra '
                'whole-branch exclusions (caps_version above).',
                'enum_q is exploration-grade double precision with '
                'conservative margins; survivors are exact-checked.',
                'BUDGET_EXCEEDED/ERROR/missing LLL status = undecided, '
                'never counted as ruled out.',
                'Live PISOT_EXCLUSIONS runtime state is not baked into '
                'the universe; extra/missing lists make drift visible.',
            ],
        }
        if missing or extra or undecided:
            exit_code = 1
        json_path = os.path.join(args.out_dir, f'trace2_t{t}_certificate.json')
        md_path = os.path.join(args.out_dir, f'trace2_t{t}_certificate.md')
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(cert, f, indent=2, sort_keys=True)
            f.write('\n')
        with open(md_path, 'w', encoding='utf-8') as f:
            f.write(render_bundle_md(cert))
        print(f't={t}: {cert["completed_tasks"]}/{cert["universe_tasks"]} tasks, '
              f'{cert["survivors_total"]} survivors, '
              f'valid={cert["valid_pisots"]}, undecided={undecided}, '
              f'missing={len(missing)}, extra={len(extra)} -> {json_path}')
    for msg in findings:
        print(f'FINDING: {msg}')
    return exit_code


def render_bundle_md(c):
    lines = [
        f'# Trace −2 certificate bundle — t = {c["t"]}',
        '',
        f'- **Tasks complete:** {"yes" if c["complete"] else "NO"} '
        f'({c["completed_tasks"]}/{c["universe_tasks"]} certified tasks)'
        + (' — but undecided survivors remain, so this is not yet a '
           'closed proof for this t' if c['undecided_survivors'] else ''),
        f'- **Valid Pisots:** {c["valid_pisots"]} · '
        f'**Undecided survivors:** {c["undecided_survivors"]}',
        f'- **Survivors:** {c["survivors_total"]} '
        f'({c["survivors_by_lll_status"]})',
        f'- **Q enumerated:** {c["Q_count_total"]} · '
        f'**Nodes:** {c["nodes_total"]:,}',
        f'- **Caps:** {c["caps_mode"]} (`caps_version={c["caps_version"]}`)',
        f'- **Ledger:** `{c["ledger"]}` sha256 `{c["ledger_sha256"]}`',
        f'- **Git HEAD at bundling:** `{c["git_head"]}`',
        '',
    ]
    if c['missing_tasks']:
        lines += ['## Missing tasks', '']
        lines += [f'- `{k}`' for k in c['missing_tasks']] + ['']
    if c['extra_tasks_outside_universe']:
        lines += ['## Rows outside the certified universe', '']
        lines += [f'- `{k}`' for k in c['extra_tasks_outside_universe']] + ['']
    lines += ['## Caveats', ''] + [f'- {x}' for x in c['caveats']] + ['']
    return '\n'.join(lines)


# --- replay -----------------------------------------------------------

def reconstruct_A_coeffs(Qc, delta):
    """Independent copy of the Q->A reconstruction (exact integers):
    A0 = z^t Q((z+1)^2/z) = sum_i Qc[i] z^i (z+1)^(2(t-i)), times
    (z+1) when delta=1. Coefficients ascending."""
    t = len(Qc) - 1
    A = [0] * (2 * t + 1)
    for i, c in enumerate(Qc):
        if c == 0:
            continue
        k = t - i
        for j in range(2 * k + 1):
            A[i + j] += c * comb(2 * k, j)
    if delta:
        B = [0] * (len(A) + 1)
        for i, c in enumerate(A):
            B[i] += c
            B[i + 1] += c
        A = B
    return A


def check_row(row):
    """Return list of integrity findings for one ledger row."""
    out = []
    case, t, delta, L = row_key(row)
    key = (case, t, delta, L)
    if case not in ('A', 'B') or delta not in (0, 1) \
            or not isinstance(t, int) or not isinstance(L, int):
        return [f'{key}: malformed task key']
    if row.get('d') != degree_d(case, t, delta):
        out.append(f'{key}: d={row.get("d")} != {degree_d(case, t, delta)}')
    if ceiling(case, t, delta, L) <= 0:
        out.append(f'{key}: non-positive ceiling')
    seen_q = set()
    for s in row.get('survivors') or []:
        Q = s.get('Q')
        if not isinstance(Q, list) or len(Q) != t + 1 \
                or not all(isinstance(x, int) for x in Q):
            out.append(f'{key}: survivor Q malformed (len/type)')
            continue
        if tuple(Q) in seen_q:
            out.append(f'{key}: duplicate survivor Q {Q}')
        seen_q.add(tuple(Q))
        if Q[0] != L:
            out.append(f'{key}: Q leading coeff {Q[0]} != L={L}')
        A = reconstruct_A_coeffs(Q, delta)
        if A[-1] != L:
            out.append(f'{key}: reconstructed A leading coeff {A[-1]} != L={L}')
        if s.get('A_coeffs_asc') is not None and s['A_coeffs_asc'] != A:
            out.append(f'{key}: recorded A_coeffs_asc != reconstruction')
        F0, LB = s.get('F0'), s.get('LB')
        if isinstance(F0, (int, float)) and isinstance(LB, (int, float)):
            if LB > F0 + 1e-9:
                out.append(f'{key}: survivor LB {LB} > F0 {F0} '
                           f'(should have been filtered)')
        st = s.get('lll_status')
        sols = s.get('pisot_solutions') or []
        if st == 'FOUND' and not sols:
            out.append(f'{key}: FOUND with no pisot_solutions')
        if st == 'EMPTY' and sols:
            out.append(f'{key}: EMPTY but pisot_solutions present')
        if st is not None and st not in KNOWN_LLL_STATUSES:
            out.append(f'{key}: unknown lll_status {st!r}')
    return out


def replay(args):
    if not os.path.exists(args.ledger):
        print(f'ledger not found: {args.ledger}', file=sys.stderr)
        return 2
    rows = []
    findings = []
    seen = {}
    for lineno, row, err in iter_ledger(args.ledger):
        if err:
            findings.append(err)
            continue
        key = row_key(row)
        if key in seen:
            findings.append(
                f'duplicate ledger key {key} at lines {seen[key]} and {lineno}')
        seen.setdefault(key, lineno)
        if args.t is None or row.get('t') in args.t:
            rows.append(row)
    total = len(rows)
    if not args.full and args.sample and args.sample < total:
        rows = random.Random(args.seed).sample(rows, args.sample)
    checked_survivors = 0
    undecided = 0
    for row in rows:
        findings.extend(check_row(row))
        _, u = survivor_status_counts([row])
        undecided += u
        checked_survivors += len(row.get('survivors') or [])
    print(f'replay: checked {len(rows)}/{total} rows, '
          f'{checked_survivors} survivors, {undecided} undecided, '
          f'{len(findings)} findings')
    from collections import Counter
    kinds = Counter(f.split(': ', 1)[1].split(' [')[0]
                    if ': ' in f else f for f in findings)
    for kind, n in kinds.most_common():
        print(f'  {n:>7}  {kind}')
    for msg in findings[:args.max_findings]:
        print(f'FINDING: {msg}')
    if len(findings) > args.max_findings:
        print(f'... and {len(findings) - args.max_findings} more')
    return 1 if findings else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest='cmd', required=True)

    b = sub.add_parser('bundle', help='per-t certificate bundle')
    b.add_argument('--t', type=int, action='append', required=True,
                   help='half-degree to bundle (repeatable)')
    b.add_argument('--ledger', default=DEFAULT_LEDGER)
    b.add_argument('--out-dir', default=CERT_DIR)
    b.add_argument('--git-head', default='', help='override recorded git HEAD')
    b.add_argument('--caps-mode', default='certified',
                   choices=['none', 'claimed', 'certified', 'weaker', 'large'])
    b.set_defaults(fn=bundle)

    r = sub.add_parser('replay', help='independent replay checker')
    r.add_argument('--ledger', default=DEFAULT_LEDGER)
    r.add_argument('--t', type=int, action='append',
                   help='restrict to half-degree (repeatable)')
    r.add_argument('--sample', type=int, default=2000,
                   help='rows to sample (default 2000)')
    r.add_argument('--seed', type=int, default=1)
    r.add_argument('--full', action='store_true', help='check every row')
    r.add_argument('--max-findings', type=int, default=50)
    r.set_defaults(fn=replay)

    args = ap.parse_args()
    return args.fn(args)


if __name__ == '__main__':
    sys.exit(main())
