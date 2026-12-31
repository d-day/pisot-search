#!/usr/bin/env python3
"""Decide which half-degree rows t are certified, from committed data only.

A row t is CERTIFIED when all four hold:
  1. every cell (case, t, delta, L) in the search universe has a record in the
     committed ledger: muse-resume/pipeline/q_search_results.jsonl plus the
     per-cell files under muse-resume/pipeline/ledger/ (cluster/ledger_archive.py);
  2. duplicate records of a cell agree (same Q_count, same survivor set);
  3. every survivor of those cells is EMPTY, either inline in the ledger or
     by an EMPTY record in the committed recheck evidence
     (certificates/recert_results.jsonl, written by recertify.py);
  4. no survivor anywhere in row t is FOUND (that would be a valid Pisot).
A survivor with an unresolved direct test on record (method astra_unresolved or its mark in
astra_walk, only written with the fast Astra walk: docs/ASTRA_WALK_FAST.md) is undecided, whatever
other records say EMPTY. So is an EMPTY whose astra_walk is not that of a valid proof run
(muse-resume/pipeline/evidence.py has both rules). A recheck record for a cell of the row whose
survivor the ledger does not list blocks the row too: one of the two is wrong.
From t = 14 on (STAMPED_FROM_T), every record of a universe cell must also carry the origin stamps
enum_q_version and caps_version (muse-resume/pipeline/row_origin.py), and all records of the row must
agree on both, so a row never mixes cells searched under different cuts or caps (issue #942).
Rows t <= 13 predate the stamps and are not checked for them.

The universe is the one the workers and dashboard use (watch_status
._expected_keys): d <= 37, 2 <= L <= 60, positive ceiling, L at most the
certified cap table, the ASTRA exclusions, at t = 14-17 the root-bound
exclusions (analysis/root_caps/) and, at t = 14-15, the root-coordinate
closures (analysis/root_coordinate_cuts/).

Output is docs/certified_rows.json, which the dashboard reads for its
CERTIFIED lock. It is deterministic (no timestamps) and pins the input files
by SHA-256, so anyone can rebuild it and compare:

  python3 cluster/certify_rows.py           # rewrite docs/certified_rows.json
  python3 cluster/certify_rows.py --check   # exit 1 if it is out of date
"""
import argparse
import hashlib
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import evidence  # noqa: E402
import ledger_archive  # noqa: E402
import watch_status as ws  # noqa: E402

LEDGER = os.path.join(PIPE, 'q_search_results.jsonl')
RECERT = os.path.join(REPO, 'certificates', 'recert_results.jsonl')
OUT = os.path.join(REPO, 'docs', 'certified_rows.json')
T_RANGE = range(2, 18)
UNRESOLVED = evidence.HELD_METHOD    # pisot_solver.ASTRA_UNRESOLVED
STAMPED_FROM_T = 14                  # rows from here on must carry one enum_q_version and caps_version

SCOPE = ('trace -2, units (|c0| = 1), d <= 37, caps_mode=certified '
         '(claimed L-cap table + ASTRA exclusions + root-bound exclusions at '
         't = 14-17, which are not reviewed yet + root-coordinate closures at '
         't = 14-15, for units only), double-precision enum_q '
         'with conservative margins. Same scope as '
         'certificates/trace2_partial_certificate.json. '
         'Open: two cells of row t = 13 (B13 delta=1 L=7, E1 slice 125; '
         'B13 delta=1 L=8, slices 141-143) were searched before the PR #128 '
         'Phi3 fix and are not yet run again (docs/reviews/A7_rerun_cells.md, '
         'issue #349); row t = 13 is certified as the rule below reads, with '
         'that exception.')
RULE = ('every universe cell has a ledger record; duplicate records agree; '
        'every survivor EMPTY inline or by recheck evidence; no FOUND in the row; '
        'from t = 14, every record carries the same origin enum_q_version and caps_version')


def origin_stamp(r):
    """(enum_q_version, caps_version) from a record's origin, or None if either is missing or
    not of the type row_origin.build writes (a whole number and a text)."""
    o = r.get('origin')
    if not isinstance(o, dict):
        return None
    v, c = o.get('enum_q_version'), o.get('caps_version')
    return (v, c) if type(v) is int and isinstance(c, str) and c else None


def capped(case, t, delta, L):
    return L > ws._l_cap(case, t, delta, ws._degree_d(case, t, delta))


def surv_key(case, t, delta, L, Q):  # same key as recertify.surv_key
    return f'{case}|{t}|{delta}|{L}|' + ','.join(str(int(c)) for c in Q)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _jsonl(path):
    out = []
    try:
        f = open(path)
    except FileNotFoundError:           # any other error stops: a FOUND may be in it
        return out
    with f:
        for n, line in enumerate(f, 1):
            if line.strip():
                try:
                    out.append(json.loads(line))
                except ValueError:
                    raise SystemExit(f'{path}:{n}: not valid JSON')
    return out


def load_recert(rows):
    """surv_key -> 'EMPTY' | 'FOUND' | 'UNRESOLVED' from recheck records (others ignored),
    in any order: FOUND wins over UNRESOLVED, and that over EMPTY. A cell or Q that is not whole
    numbers is refused: its key could be a second spelling of another record's."""
    out = {}
    for r in rows:
        st = evidence.proof_decision(r, recheck=True)
        if st == evidence.OPEN:
            continue
        if not all(type(v) is int for v in (r['t'], r['delta'], r['L'], *r['Q'])):
            raise SystemExit(f'recheck record {r.get("key")}: t, delta, L and Q must be whole numbers')
        k = surv_key(r['case'], r['t'], r['delta'], r['L'], r['Q'])
        if r.get('key') not in (None, k):
            raise SystemExit(f'recheck record key does not match its Q: {r.get("key")}')
        out[k] = evidence.combine([st, out.get(k, evidence.OPEN)])
    return out


def certify(ledger_rows, recert, t_range=T_RANGE):
    # Speed only, same answers. Index the recheck evidence by cell, then by Q tuple, so a survivor
    # is looked up without building its key string (the t=14 archive has 1.8 million survivors in
    # one cell). A key is indexed by its Q only if writing cell and Q back gives the same string, so a
    # lookup matches exactly when the old `recert.get(surv_key(...))` did. Any other key stays under its
    # text, which no survivor matches, in the cell it names.
    recert_by_cell = {}                     # (case, t, delta, L) -> {Q or text: answer}
    for k, v in recert.items():
        if k.count('|') != 4:
            continue
        case, t, delta, L, qs = k.split('|')
        cell = case, int(t), int(delta), int(L)
        try:
            q = tuple(int(x) for x in qs.split(',')) if qs else ()
        except ValueError:
            q = None
        recert_by_cell.setdefault(cell, {})[k if q is None or surv_key(*cell, q) != k else q] = v
    by_key = {}
    for r in ledger_rows:
        if not all(type(r[k]) is int for k in ('t', 'delta', 'L')):
            raise SystemExit(f'ledger record {[r[k] for k in ("case", "t", "delta", "L")]}: t, delta and L must be whole numbers')
        by_key.setdefault((r['case'], r['t'], r['delta'], r['L']), []).append(r)
    rows, not_certified = [], []
    for t in t_range:
        expected = ws._expected_keys(t, capped)
        missing = sorted(k for k in expected if k not in by_key)
        # cells_sha256 is written only for a certified row, and a row with a missing cell never is,
        # so for such a row skip the sort and the hash (about a third of the work on the t=14 archive).
        want_digest = bool(expected) and not missing
        conflicts, undecided, found = [], 0, 0
        undecided_cells = {}
        check_stamps = t >= STAMPED_FROM_T
        unstamped, stamps = [], {}          # cells without both stamps; (version, caps) -> cells
        empty_inline = empty_recert = 0
        digest = hashlib.sha256()
        # Recheck answers for a survivor that no record of its cell lists. Outside the universe they matter
        # only when one is FOUND, like a ledger row there.
        unmatched = {k: len(a) for k, a in recert_by_cell.items()
                     if k[1] == t and (k in expected or 'FOUND' in a.values())}
        for key in sorted(k for k in by_key if k[1] == t):
            recs = by_key[key]
            in_universe = key in expected
            cell_recert = recert_by_cell.get(key)
            multi = len(recs) > 1  # one record cannot disagree with itself
            status = {}  # Q tuple -> set of inline statuses across duplicates
            shapes = set()
            for r in recs:
                qs = []
                for s in r.get('survivors') or []:
                    q = tuple(map(int, s['Q']))
                    d = evidence.proof_decision(s)
                    st = (d, 'BUDGET_EXCEEDED') if s.get('lll_status') == 'BUDGET_EXCEEDED' else (d,)
                    seen = status.get(q)
                    if seen is None:
                        status[q] = set(st)
                    else:
                        seen.update(st)
                    if multi:
                        qs.append(q)
                if multi:
                    shapes.add((r.get('Q_count'), tuple(sorted(qs))))
            if in_universe and len(shapes) > 1:
                conflicts.append('%s_%d_d%d_L%d' % key)
            if in_universe and check_stamps:
                cell_stamps = {origin_stamp(r) for r in recs}
                if None in cell_stamps:
                    unstamped.append('%s_%d_d%d_L%d' % key)
                for st in cell_stamps - {None}:
                    stamps.setdefault(st, []).append('%s_%d_d%d_L%d' % key)
            if key in unmatched:
                unmatched[key] = sum(q not in status for q in cell_recert)
            ordered = sorted(status.items()) if want_digest else status.items()
            for q, sts in ordered:
                rc = cell_recert.get(q) if cell_recert else None
                if 'FOUND' in sts or rc == 'FOUND':
                    found += 1
                    continue
                if not in_universe:
                    continue  # outside the universe: only FOUND matters
                unresolved = 'UNRESOLVED' in sts or rc == 'UNRESOLVED'
                if 'EMPTY' in sts and not unresolved:
                    empty_inline += 1
                elif rc == 'EMPTY' and not unresolved:
                    empty_recert += 1
                else:
                    undecided += 1
                    cell = undecided_cells.setdefault(key, [0, 0])
                    cell[0] += 1
                    if 'BUDGET_EXCEEDED' in sts:
                        cell[1] += 1
            if in_universe and want_digest:
                q_count = recs[0].get('Q_count')
                digest.update(json.dumps([list(key), q_count, [q for q, _ in ordered]],
                                         separators=(',', ':')).encode())
        unmatched = {k: n for k, n in unmatched.items() if n}
        entry = {'t': t, 'degrees': f'{2 * t + 2}-{2 * t + 4}', 'cells': len(expected),
                 'cells_with_records': len(expected) - len(missing),
                 'survivors': empty_inline + empty_recert + undecided,
                 'empty_inline': empty_inline, 'empty_recheck': empty_recert,
                 'undecided': undecided, 'found': found,
                 'undecided_cells': [
                     {'case': case, 'delta': delta, 'L': L, 'undecided': n,
                      'budget_exceeded': b}
                     for (case, _t, delta, L), (n, b)
                     in sorted(undecided_cells.items())],
                 'conflicting_cells': conflicts}
        if unmatched:       # only then: the committed file stays as it is
            entry['unmatched_recheck_cells'] = ['%s_%d_d%d_L%d' % k for k in sorted(unmatched)]
        if unstamped:
            entry['unstamped_cells'] = unstamped
        mixed = len(stamps) > 1
        if mixed:
            entry['version_groups'] = [{'enum_q_version': v, 'caps_version': c, 'cells': cells}
                                       for (v, c), cells in sorted(stamps.items())]
        if (expected and not missing and not conflicts and not undecided and not found and not unmatched
                and not unstamped and not mixed):
            if check_stamps:
                (entry['enum_q_version'], entry['caps_version']), = stamps
            entry['cells_sha256'] = digest.hexdigest()
            rows.append(entry)
        else:
            reasons = []
            if missing:
                reasons.append(f'{len(missing)} cells without a ledger record')
            if conflicts:
                reasons.append(f'{len(conflicts)} cells with conflicting records')
            if undecided:
                reasons.append(f'{undecided} survivors undecided')
            if found:
                reasons.append(f'{found} survivors FOUND (valid Pisot: check by hand)')
            if unmatched:
                reasons.append(f'{sum(unmatched.values())} recheck answers for survivors the ledger does not list '
                               '(settle by hand)')
            if unstamped:
                reasons.append(f'{len(unstamped)} cells without origin enum_q_version and caps_version: '
                               + ', '.join(unstamped))
            if mixed:
                reasons.append('cells disagree on origin enum_q_version or caps_version: ' + '; '.join(
                    f'{v}/{c}: ' + ', '.join(cells) for (v, c), cells in sorted(stamps.items())))
            entry['reason'] = '; '.join(reasons) or 'empty universe'
            not_certified.append(entry)
    return rows, not_certified


def build(ledger=LEDGER, recert_path=RECERT, archive=ledger_archive.ARCHIVE):
    ledger_rows = _jsonl(ledger)
    archived = []  # (path, sha256 of the stored line, record)
    for p in ledger_archive.archive_files(archive):
        text = ledger_archive.read_text(p)
        archived.append((p, hashlib.sha256(text.encode('utf-8')).hexdigest(), json.loads(text)))
    recert_rows = _jsonl(recert_path)
    rows, not_certified = certify(ledger_rows + [r for _, _, r in archived],
                                  load_recert(recert_rows))
    rel = lambda p: os.path.relpath(p, REPO).replace(os.sep, '/')
    return {
        'generated_by': 'cluster/certify_rows.py',
        'rule': RULE,
        'scope': SCOPE,
        'inputs': {
            'ledger': {'path': rel(ledger), 'sha256': _sha256(ledger), 'records': len(ledger_rows)},
            # sha256 of each archived line (not of the gzip bytes, which depend on zlib)
            'ledger_archive': [{'path': rel(p), 'line_sha256': h} for p, h, _ in archived],
            # kept in git but not read (ledger/reference_only.json, committed_ledger.reference_files)
            'ledger_reference_only': [rel(p) for p in ledger_archive._committed().reference_files(archive)],
            'recheck': ({'path': rel(recert_path), 'sha256': _sha256(recert_path),
                         'records': len(recert_rows)} if os.path.exists(recert_path)
                        else {'path': rel(recert_path), 'sha256': None, 'records': 0}),
        },
        'certified': rows,
        'not_certified': not_certified,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--check', action='store_true', help='fail if the output is out of date')
    ap.add_argument('--ledger', default=LEDGER)
    ap.add_argument('--recheck', default=RECERT)
    ap.add_argument('--archive', default=ledger_archive.ARCHIVE,
                    help='per-cell ledger files (default: muse-resume/pipeline/ledger)')
    ap.add_argument('--out', default=OUT)
    a = ap.parse_args(argv)
    text = json.dumps(build(a.ledger, a.recheck, a.archive), indent=1) + '\n'
    if a.check:
        cur = open(a.out).read() if os.path.exists(a.out) else ''
        if cur != text:
            print(f'{a.out} is out of date: run python3 cluster/certify_rows.py', file=sys.stderr)
            return 1
        print('certified_rows.json matches the committed ledger and recheck evidence')
        return 0
    with open(a.out, 'w', newline='\n') as f:
        f.write(text)
    doc = json.loads(text)
    print('certified t =', [r['t'] for r in doc['certified']])
    for r in doc['not_certified']:
        print(f"  t={r['t']}: {r['reason']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
