#!/usr/bin/env python3
"""Read-only summary of the live trace -2 unit search frontier.

Reads the repository's ground-truth sources directly:
  * muse-resume/pipeline/watch_status.py (_expected_keys, _l_cap, _degree_d)
  * muse-resume/pipeline/q_search_results.jsonl + ledger/ (cluster/ledger_archive.py)
  * docs/certified_rows.json
  * docs/exclusion_library.json
  * analysis/root_coordinate_cuts/certify2.py (a1_range)

Examples:
  python3 analysis/frontier.py                         row summary for t = 2..17
  python3 analysis/frontier.py --t 14                  every universe cell of t = 14
  python3 analysis/frontier.py --t 14-15 --open-only   only open cells in t = 14..15
  python3 analysis/frontier.py --t 14 --open-only --cells-arg
  python3 analysis/frontier.py --t 14 --json           machine-readable JSON
"""
import argparse
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
CLUSTER = os.path.join(REPO, 'cluster')
RCC = os.path.join(REPO, 'analysis', 'root_coordinate_cuts')
for p in (PIPE, CLUSTER, RCC):
    if p not in sys.path:
        sys.path.insert(0, p)

import ledger_archive  # noqa: E402
import watch_status as ws  # noqa: E402
try:
    import certify2  # noqa: E402
except ImportError:  # pragma: no cover - fallback if moved
    certify2 = None

LEDGER = os.path.join(PIPE, 'q_search_results.jsonl')
CERTIFIED = os.path.join(REPO, 'docs', 'certified_rows.json')
EXCLUSIONS = os.path.join(REPO, 'docs', 'exclusion_library.json')
T_MIN_DEFAULT, T_MAX_DEFAULT = 2, 17


def cell_id(case, t, delta, L):
    return f'{case}{t}.{delta}.{L}'


def quad_id(case, t, delta, L):
    return f'{t}|{case}{delta}|{L}'


def a1_bounds(case, t, delta, L):
    """Exact admissible A_1 range [lo, hi] for (case, t, delta, L), trace -2."""
    if certify2 is not None:
        lo, hi = certify2.a1_range(t, f'{case}{delta}', L)
        return [int(lo), int(hi)]
    e = 1 if case == 'A' else 0
    return [L * (2 + e - delta) + (L * L) // 2 + 1, 2 * t * L - 1]


def load_ledger_keys(ledger_path=LEDGER, archive_dir=None, t_min=None, t_max=None):
    """Set of (case, t, delta, L) keys present in the committed ledger + archived cells."""
    import re
    found = set()
    # Extract (case, t, delta, L) from the header of each JSONL line without parsing giant survivor arrays.
    hdr = re.compile(r'"case"\s*:\s*"([AB])".*?"t"\s*:\s*(\d+).*?"delta"\s*:\s*([01]).*?"L"\s*:\s*(\d+)')
    if os.path.exists(ledger_path):
        with open(ledger_path, encoding='utf-8') as f:
            for ln in f:
                if not ln.strip():
                    continue
                m = hdr.search(ln[:300])
                if m:
                    case, t, delta, L = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))
                else:
                    r = json.loads(ln)
                    case, t, delta, L = r['case'], int(r['t']), int(r['delta']), int(r['L'])
                if (t_min is None or t >= t_min) and (t_max is None or t <= t_max):
                    found.add((case, t, delta, L))
    arch = archive_dir if archive_dir is not None else ledger_archive.ARCHIVE
    pat = re.compile(r'([AB])_(\d+)_d([01])_L(\d+)\.json\.gz$')
    for path in ledger_archive.archive_files(arch):
        m = pat.search(os.path.basename(path))
        if m:
            t = int(m.group(2))
            if (t_min is None or t >= t_min) and (t_max is None or t <= t_max):
                found.add((m.group(1), t, int(m.group(3)), int(m.group(4))))
    return found


def load_json(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except OSError:
        return {}


def _cut_applies(cut, case, t, delta, L):
    if not cut.get('on', False):
        return False
    scope = cut.get('scope')
    if scope == 'everywhere':
        return True
    fp = cut.get('footprint')
    if not isinstance(fp, dict):
        return False
    cases = fp.get('cases') or ()
    t_rng = fp.get('t') or (0, 0)
    l_rng = fp.get('L') or (0, 0)
    return (f'{case}{delta}' in cases
            and t_rng[0] <= t <= t_rng[1]
            and l_rng[0] <= L <= l_rng[1])


def index_exclusion_library(lib):
    """Return (proposed_by_quad, progress_by_quad, active_cuts_list)."""
    proposed = {}
    progress = {}
    for ev in lib.get('events') or ():
        if ev.get('status') == 'proposed' or not ev.get('wired', True):
            for q in ev.get('cells') or ():
                proposed.setdefault(q, []).append(ev['id'])
    for pr in lib.get('progress') or ():
        for q in pr.get('cells') or ():
            progress.setdefault(q, []).append(pr['id'])
    active_cuts = [c for c in (lib.get('cuts') or ()) if c.get('on', False)]
    return proposed, progress, active_cuts


def _capped(case, t, delta, L):
    return L > ws._l_cap(case, t, delta, ws._degree_d(case, t, delta))


def build_frontier(t_min=T_MIN_DEFAULT, t_max=T_MAX_DEFAULT, ledger_path=LEDGER,
                   certified_path=CERTIFIED, exclusions_path=EXCLUSIONS):
    """Build structured frontier data for half-degrees t_min..t_max."""
    done = load_ledger_keys(ledger_path, t_min=t_min, t_max=t_max)
    cert_doc = load_json(certified_path)
    cert_ts = {int(r['t']) for r in cert_doc.get('certified') or ()}
    proposed, progress, active_cuts_list = index_exclusion_library(load_json(exclusions_path))

    rows = []
    cells = []
    for t in range(t_min, t_max + 1):
        universe = sorted(ws._expected_keys(t, _capped), key=lambda k: (k[3], k[0], k[2]))
        row_done = 0
        row_open = 0
        row_proposed = 0
        for key in universe:
            case, _, delta, L = key
            q = quad_id(case, t, delta, L)
            in_ledger = key in done
            prop = sorted(set(proposed.get(q, ())))
            prog = sorted(set(progress.get(q, ())))
            active_cuts = sorted(c['id'] for c in active_cuts_list if _cut_applies(c, case, t, delta, L))
            status = 'done' if in_ledger else 'open'
            if in_ledger:
                row_done += 1
            else:
                row_open += 1
                if prop:
                    row_proposed += 1
            entry = {
                'cell': cell_id(case, t, delta, L),
                'case': case,
                't': t,
                'delta': delta,
                'L': L,
                'd': ws._degree_d(case, t, delta),
                'status': status,
                'a1_range': a1_bounds(case, t, delta, L),
                'proposed_exclusions': prop,
                'progress': prog,
                'cuts': active_cuts,
            }
            cells.append(entry)
        rows.append({
            't': t,
            'degrees': f'{2 * t + 2}-{min(37, 2 * t + 4)}',
            'certified': t in cert_ts,
            'universe': len(universe),
            'done': row_done,
            'open': row_open,
            'open_with_proposed_exclusion': row_proposed,
        })
    return {'t_range': [t_min, t_max], 'rows': rows, 'cells': cells}


def parse_t_range(text):
    lo, sep, hi = text.partition('-')
    try:
        a, b = int(lo), int(hi if sep else lo)
    except ValueError:
        raise argparse.ArgumentTypeError('use one half-degree (14) or a range (14-17)')
    if not (2 <= a <= b <= 20):
        raise argparse.ArgumentTypeError('t must be between 2 and 20 with lo <= hi')
    return a, b


def format_rows(rows):
    lines = ['t   degrees  status     done/total  open  proposed']
    for r in rows:
        st = 'CERTIFIED' if r['certified'] else 'open'
        lines.append(
            f"{r['t']:<3} {r['degrees']:<8} {st:<10} "
            f"{r['done']:>4}/{r['universe']:<5}  {r['open']:>4}  {r['open_with_proposed_exclusion']:>8}"
        )
    return '\n'.join(lines)


def format_cells(cells):
    lines = ['cell      d   status  A1 range      proposed         progress']
    for c in cells:
        lo, hi = c['a1_range']
        prop = ','.join(c['proposed_exclusions']) or '-'
        prog = ','.join(c['progress']) or '-'
        lines.append(
            f"{c['cell']:<9} {c['d']:<3} {c['status']:<7} "
            f"[{lo:>3}, {hi:>3}]    {prop:<16} {prog}"
        )
    return '\n'.join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--t', type=parse_t_range, help='half-degree (14) or range (14-17); default summary for 2-17')
    ap.add_argument('--open-only', action='store_true', help='show only open (unsearched, uncapped) cells')
    ap.add_argument('--cells-arg', action='store_true',
                    help='print comma-separated cell names for job.py --cells / evaluate.py --cells')
    ap.add_argument('--json', action='store_true', help='emit structured JSON')
    a = ap.parse_args(argv)

    t_min, t_max = a.t if a.t else (T_MIN_DEFAULT, T_MAX_DEFAULT)
    data = build_frontier(t_min, t_max)
    cells = [c for c in data['cells'] if (not a.open_only or c['status'] == 'open')]

    if a.cells_arg:
        print(','.join(c['cell'] for c in cells))
        return 0
    if a.json:
        out = dict(data, cells=cells) if (a.t or a.open_only) else data
        print(json.dumps(out, indent=1))
        return 0
    if a.t or a.open_only:
        print(format_rows(data['rows']))
        print()
        print(format_cells(cells))
    else:
        print(format_rows(data['rows']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
