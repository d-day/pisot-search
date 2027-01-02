#!/usr/bin/env python3
"""Build the exclusion library from the repository's own tables.

    python3 analysis/exclusion_library/build_library.py           write the three files
    python3 analysis/exclusion_library/build_library.py --check   exit 1 if they are stale

Writes docs/exclusion_library.json (the data), docs/exclusion_library.html (a page that
carries the same data, so it opens from disk) and docs/intro.html (the visual introduction,
which carries the same data plus the few numbers its story quotes; see story()).
Standard library only.

An exclusion is a statement that a block of the search holds no Pisot polynomial of trace -2,
so the search need not look there.  The block here is a quadrant: one (t, case, delta, L), the
square a cell of the heat map is made of.  The library has three kinds of entry (see entries.py):
exclusions, work in progress, and cuts inside the search tree.  Every number is read from a file
of the repository, never typed in here:

    CLAIMED, ASTRA_EXCL_L, ROOT_EXCL_L,
    COORD_EXCL_L                         muse-resume/pipeline/worker.py (what workers skip)
    81 certificates for t = 2..11        analysis/astra/caps_check_run.txt
    root-coordinate certificates         analysis/root_coordinate_cuts/certs/summary.json
    cells the claims check closed        analysis/root_coordinate_cuts/certs/claims-t14-8/claims_report.txt
    the sweep branches' target squares   analysis/exclusion_library/sweep_snapshot.json
    the intro's cost figures             docs/dashboard.html (ETA_ROWS, ROOT_CAP_KEEP, COORD_CAP_KEEP)
                                         + docs/dashboard/eta.js (etaSpeed, etaBurn)
    the intro's first-design figure      muse-resume/pipeline/README.md (the pilot's extrapolation)
    the intro's degrees 16, 38, 72 ...   README.md (the table of k and degree)

The dates, people, pull requests and review states are the one thing that lives in entries.py,
each with the commit or document that records it.
"""
import ast
import cmath
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from entries import CERTIFIED, CUT_STATUS, CUTS, EVENTS, LEFT_OUT, PROGRESS, PROGRESS_STATUS, STATUS  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
OUT_JSON = os.path.join(REPO, 'docs', 'exclusion_library.json')
OUT_HTML = os.path.join(REPO, 'docs', 'exclusion_library.html')
OUT_INTRO = os.path.join(REPO, 'docs', 'intro.html')
TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'template.html')
INTRO_TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'intro_template.html')
SNAPSHOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sweep_snapshot.json')
D_MAX = 37                    # the search covers degrees up to 37; the known example has degree 38
QUADS = ('A0', 'A1', 'B0', 'B1')
GRID_T = range(8, 18)         # rows of the dashboard heat map
GRID_L = range(2, 16)         # its columns


def read(path):
    with open(os.path.join(REPO, path), encoding='utf8') as f:
        return f.read()


def worker_tables():
    """CLAIMED, ASTRA_EXCL_L, ROOT_EXCL_L and COORD_EXCL_L as written in worker.py."""
    tree = ast.parse(read('muse-resume/pipeline/worker.py'))
    want = {'CLAIMED', 'ASTRA_EXCL_L', 'ROOT_EXCL_L', 'COORD_EXCL_L'}
    found = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id in want:
            found[node.targets[0].id] = ast.literal_eval(node.value)
    missing = want - set(found)
    if missing:
        raise SystemExit(f'worker.py no longer defines {sorted(missing)}')
    return found


def degree_d(case, t, delta):          # q_search.degree_d
    return 2 * t + delta + (3 if case == 'A' else 2)


def claimed_thresholds(claimed):
    """First excluded L of the CLAIMED table, per 't|quad', for every t with degree <= D_MAX."""
    out = {}
    for t in range(2, 18):
        for q in QUADS:
            d = degree_d(q[0], t, int(q[1]))
            if d > D_MAX:
                continue
            for dmax, cap_a, cap_b in claimed:
                if d <= dmax:
                    out[f'{t}|{q}'] = (cap_a if q[0] == 'A' else cap_b) + 1
                    break
    return out


def table_thresholds(table):
    return {f'{t}|{case}{delta}': L for (t, case, delta), L in table.items()}


def low_t_thresholds():
    """The 'first excluded L' column of `caps_check.py low`, as saved in caps_check_run.txt."""
    text = read('analysis/astra/caps_check_run.txt')
    section = text.split('caps_check.py low', 1)[1]
    out = {}
    for m in re.finditer(r'^(\d+)\s+([AB][01])\s+(\d+)\s+(\d+)\s+-[\d.]+\s', section, re.M):
        out[f'{m[1]}|{m[2]}'] = int(m[4])
    if len(out) != 40:
        raise SystemExit(f'expected 40 low-t thresholds in caps_check_run.txt, found {len(out)}')
    return out


def claims_ranges():
    """The A_1 ranges claims-t14-8 accepted, by (t, quadrant, L, mask), all as written in its report."""
    text = read('analysis/root_coordinate_cuts/certs/claims-t14-8/claims_report.txt')
    return {m.group(1, 2, 3, 4): [tuple(map(int, r.split('..'))) for r in m[5].split(', ')]
            for m in re.finditer(r'^    (\d+) ([AB][01]) L=(\d+) mask=(\d): ([\d., ]+)$', text, re.M)}


def claims_close(ranges, t, q, L, d):
    """The first run left first coefficients, and claims-t14-8 covers every one of them for all 8 masks."""
    left = d.get('a1_left')
    return bool(left) and all(any(a <= v <= b for a, b in ranges.get((t, q, L, str(mask)), ()))
                              for mask in range(8) for v in left)


def root_coord_cells():
    """Every quadrant whose first coefficients the root-coordinate run covered and checked, plus those it left
    open that the claims check then closed."""
    ranges = claims_ranges()
    cells = []
    for t, cases in summary_squares().items():
        for q, by_l in cases.items():
            for L, d in by_l.items():
                if not d.get('not_finished') and (d['a1_after'] == 0 and d.get('checked')
                                                  or claims_close(ranges, t, q, L, d)):
                    if degree_d(q[0], int(t), int(q[1])) > D_MAX:
                        continue      # degree 38 is outside the search; "outside" outranks "proposed"
                    cells.append(f'{t}|{q}|{L}')
    return sorted(cells, key=lambda s: tuple(int(x) if x.isdigit() else x for x in s.split('|')))


def covers(ev, t, q, L):
    if 'thresholds' in ev:
        thr = ev['thresholds'].get(f'{t}|{q}')
        return thr is not None and L >= thr
    return f'{t}|{q}|{L}' in ev['cellset']


def summary_squares():
    return json.loads(read('analysis/root_coordinate_cuts/certs/summary.json'))['squares']


def partial_cells():
    """Squares the root-coordinate run cut down without closing: some first coefficients A_1 left."""
    cells, left = [], {}
    closed = set(root_coord_cells())
    for t, cases in summary_squares().items():
        for q, by_l in cases.items():
            for L, d in by_l.items():
                if (0 < d['a1_after'] < d['a1_before'] and not d.get('not_finished')
                        and f'{t}|{q}|{L}' not in closed):
                    key = f'{t}|{q}|{L}'
                    cells.append(key)
                    left[key] = f"{d['a1_after']} of {d['a1_before']} first coefficients left ({d['branches_after']} branches)"
    return cells, left


def sweep_cells(stage):
    """Squares a sweep stage names, from the committed snapshot of the unmerged branches."""
    with open(SNAPSHOT, encoding='utf8') as f:
        snap = json.load(f)['stages'][stage]
    cells = list(snap['squares'])
    left = {k: 'searched: ' + ', '.join(f'{n} {lvl} cell' + ('s' if n > 1 else '') for lvl, n in v.items())
            for k, v in snap['squares'].items()}
    return cells, left, snap


def certified_rows():
    """The rows docs/certified_rows.json certifies, with their counts, and the rows it says are not certified."""
    doc = json.loads(read('docs/certified_rows.json'))
    keep = ('t', 'degrees', 'cells', 'survivors', 'empty_inline', 'empty_recheck', 'undecided', 'found')
    out = dict(CERTIFIED)
    out['source'] = [{'label': a, 'url': b} for a, b in CERTIFIED['source']]
    out['rows'] = [{k: r[k] for k in keep} for r in doc['certified']]
    out['not_certified'] = [{'t': r['t'], 'reason': r['reason']} for r in doc['not_certified']]
    out['scope'] = doc['scope']
    return out


def footprint_covers(fp, t, q, L):
    return q in fp['cases'] and fp['t'][0] <= t <= fp['t'][1] and fp['L'][0] <= L <= fp['L'][1]


def build():
    w = worker_tables()
    astra, root = table_thresholds(w['ASTRA_EXCL_L']), table_thresholds(w['ROOT_EXCL_L'])
    thresholds = {
        'range-d37': {f'{t}|{q}': 2 for t in range(2, 18) for q in QUADS
                      if degree_d(q[0], t, int(q[1])) > D_MAX},
        'claimed-caps': claimed_thresholds(w['CLAIMED']),
        'astra-pr7': astra,
        'low-t-certs': low_t_thresholds(),
        'root-caps': root,
        'root-coord-import': table_thresholds(w['COORD_EXCL_L']),
    }
    events = []
    for meta in EVENTS:
        ev = {k: v for k, v in meta.items() if k != 'source'}
        ev['source'] = [{'label': a, 'url': b} for a, b in meta['source']]
        if meta['id'] in thresholds:
            ev['thresholds'] = dict(sorted(thresholds[meta['id']].items(),
                                           key=lambda kv: (int(kv[0].split('|')[0]), kv[0])))
        elif meta['id'] == 'root-coord':
            ev['cells'] = root_coord_cells()
        events.append(ev)
    for ev in events:
        ev['cellset'] = set(ev.get('cells', ()))
    # What each event adds to the heat-map grid beyond all earlier ones.
    seen = set()
    for ev in events:
        grid = {(t, q, L) for t in GRID_T for q in QUADS for L in GRID_L if covers(ev, t, q, L)}
        ev['grid_quadrants'] = len(grid)
        ev['grid_new_quadrants'] = len(grid - seen)
        seen |= grid
    excluded_anywhere = lambda key: any(covers(e, *_split(key)) for e in events)   # noqa: E731

    progress = []
    for meta in PROGRESS:
        pr = {k: v for k, v in meta.items() if k not in ('source', 'stage')}
        pr['source'] = [{'label': a, 'url': b} for a, b in meta['source']]
        if meta['id'] == 'rc-partial':
            cells, left = partial_cells()
            # Show only the blocks no exclusion covers: elsewhere the work is already beside the point.
            cells = [c for c in cells if not excluded_anywhere(c)]
            pr['cells'], pr['left'] = sorted(cells, key=_sort_key), {c: left[c] for c in cells}
        elif 'stage' in meta:
            cells, left, snap = sweep_cells(meta['stage'])
            pr['cells'], pr['left'] = cells, left
            pr['snapshot'] = {'branch': snap['branch'], 'tip': snap['tip']}
        pr['grid_quadrants'] = len({c for c in pr['cells'] if _in_grid(c)})
        progress.append(pr)

    cuts = []
    for meta in CUTS:
        c = {k: v for k, v in meta.items() if k != 'source'}
        c['source'] = [{'label': a, 'url': b} for a, b in meta['source']]
        fp = meta['footprint']
        c['grid_quadrants'] = 0 if fp is None else sum(
            footprint_covers(fp, t, q, L) for t in GRID_T for q in QUADS for L in GRID_L)
        # everywhere: draws nothing useful, so the page only says so; subset: has a footprint worth drawing
        c['scope'] = 'unrecorded' if fp is None else \
            'everywhere' if c['grid_quadrants'] == len(GRID_T) * len(QUADS) * len(GRID_L) else 'subset'
        cuts.append(c)

    for ev in events:
        del ev['cellset']
    order = {'event': 0, 'progress': 1}
    steps = [(e['date'], order['event'], i, 'event', e['id']) for i, e in enumerate(events)] + \
            [(p['date'], order['progress'], i, 'progress', p['id']) for i, p in enumerate(progress)]
    timeline = [{'kind': k, 'id': i} for _, _, _, k, i in sorted(steps)]
    return {
        'about': 'Every exclusion the project has produced, the work aimed at more, and the cuts inside the '
                 'search tree, for the trace -2 search, and what is left out on purpose. Built by analysis/exclusion_library/build_library.py '
                 'from worker.py, caps_check_run.txt, summary.json and sweep_snapshot.json. Do not edit by hand.',
        'grid': {'t': [GRID_T[0], GRID_T[-1]], 'L': [GRID_L[0], GRID_L[-1]], 'd_max': D_MAX},
        'status': STATUS, 'progress_status': PROGRESS_STATUS, 'cut_status': CUT_STATUS,
        'events': events, 'progress': progress, 'cuts': cuts, 'left_out': LEFT_OUT, 'certified': certified_rows(), 'timeline': timeline,
    }


def _split(key):
    t, q, L = key.split('|')
    return int(t), q, int(L)


def _sort_key(key):
    t, q, L = _split(key)
    return t, q, L


def _in_grid(key):
    t, _, L = _split(key)
    return GRID_T[0] <= t <= GRID_T[-1] and GRID_L[0] <= L <= GRID_L[-1]


def render(library):
    data = json.dumps(library, indent=1, ensure_ascii=False)
    with open(TEMPLATE, encoding='utf8') as f:
        page = f.read()
    marker = '/*__LIBRARY__*/null'
    if marker not in page:
        raise SystemExit('template.html lost its data marker')
    return data + '\n', page.replace(marker, json.dumps(library, ensure_ascii=False).replace('</', '<\\/'))


def _num(text):
    return float(text)



def _poly_mul(a, b):
    out = [0] * (len(a) + len(b) - 1)
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            out[i + j] += x * y
    return out


def _poly_sub(a, b):
    n = max(len(a), len(b))
    a, b = [0] * (n - len(a)) + list(a), [0] * (n - len(b)) + list(b)
    return [x - y for x, y in zip(a, b)]


def _primes(n):
    out, k = [], 2
    while len(out) < n:
        if all(k % p for p in out):
            out.append(k)
        k += 1
    return out


def _bracket(n):
    """[n](z) = 1 + z + ... + z^(n-1), as descending coefficients."""
    return [1] * n


def pisot_polynomials():
    """P_1 and P_2, the degree-16 and degree-38 examples, built the way docs/Pisot-family-conjecture.md says.

    P_1 is the McKee-Smyth seed whose coefficients that file lists.  P_{k+1} = [a][b] P_k - z A_k [a+b],
    with a, b the primes p_{2k+3}, p_{2k+4} and A_k the product of [p_j] for j = 1..2k+2.  Descending coefficients.
    """
    doc = read('docs/Pisot-family-conjecture.md')
    m = re.search(r'descending order are\s+((?:-?\d+,\s*)+-?\d+)', doc)
    if not m:
        raise SystemExit('docs/Pisot-family-conjecture.md no longer lists the degree-16 coefficients')
    p1 = [int(x) for x in m.group(1).split(',')]
    pr = _primes(8)                                        # p_1 .. p_8
    k = 1
    a, b = pr[2 * k + 2], pr[2 * k + 3]                    # p_{2k+3}, p_{2k+4}
    A = [1]
    for j in range(2 * k + 2):
        A = _poly_mul(A, _bracket(pr[j]))
    main = _poly_mul(_poly_mul(_bracket(a), _bracket(b)), p1)
    corr = _poly_mul(A, _bracket(a + b)) + [0]             # times z: a trailing zero in descending order
    return {1: p1, 2: _poly_sub(main, corr)}


def poly_roots(coeffs):
    """All complex roots of a monic integer polynomial (descending coefficients), by Aberth-Ehrlich iteration."""
    n = len(coeffs) - 1
    c = [complex(x) for x in coeffs]

    def val(z):
        p = d = 0
        for x in c:
            d = d * z + p
            p = p * z + x
        return p, d
    z = [1.3 * cmath.exp(2j * cmath.pi * (k + .25) / n) for k in range(n)]
    for _ in range(500):
        worst = 0.0
        for k in range(n):
            p, d = val(z[k])
            if p == 0:
                continue
            ratio = p / d
            s = sum(1 / (z[k] - z[j]) for j in range(n) if j != k)
            step = ratio / (1 - ratio * s)
            z[k] -= step
            worst = max(worst, abs(step))
        if worst < 1e-14:
            break
    return z


def story():
    """The numbers the introduction quotes, read from the files that own them.

    Nothing here is typed in: if one of those files changes shape, this raises and says which.
    """
    # The tab's code moved to eta.js; the figures live across both files.
    page = read('docs/dashboard.html') + read('docs/dashboard/eta.js')
    # What the dashboard's Bench & ETA tab says each row costs today (nodes), after the root-bound caps and
    # the root-coordinate closures.
    keep_src = re.search(r'const ROOT_CAP_KEEP = \{(.*?)\};', page, re.S)
    rows_src = re.search(r'const ETA_ROWS = \[(.*?)\n\];', page, re.S)
    coord_src = re.search(r'const COORD_CAP_KEEP = \{(.*?)\};', page, re.S)
    fleet_src = re.search(r'etaSpeed = ([\d.]+), etaBurn = ([\d.]+)', page)
    if not (keep_src and coord_src and rows_src and fleet_src):
        raise SystemExit('dashboard.html + dashboard/eta.js no longer have ROOT_CAP_KEEP, COORD_CAP_KEEP, ETA_ROWS and etaSpeed/etaBurn in the shape intro.html reads')
    keep = {int(t): (_num(a), _num(b)) for t, a, b in re.findall(r'(\d+): \[([\d.]+), ([\d.]+)\]', keep_src.group(1))}
    coord = {int(t): (_num(a), _num(b)) for t, a, b in re.findall(r'(\d+): \[([\d.]+), ([\d.]+)\]', coord_src.group(1))}
    today, raw, kept = {}, {}, {}
    for line in rows_src.group(1).splitlines():
        m = re.match(r'\s*\{ t:(\d+), totalTasks:(\d+), nodes:\[(.*?)\],\s*verdict:', line)
        if not m:
            continue
        t = int(m.group(1))
        nums = [_num(x) for x in re.findall(r'\d+(?:\.\d+)?e\d+', m.group(3))]
        if len(nums) != 2:
            raise SystemExit(f'ETA_ROWS t={t}: expected two node counts, found {nums}')
        k = keep.get(t, (1, 1)) if 'rootKept' in m.group(3) else (1, 1)
        c = coord.get(t, (1, 1)) if 'coordKept' in m.group(3) else (1, 1)
        today[t] = [nums[0] * k[0] * c[0], nums[1] * k[1] * c[1]]
        raw[t] = [nums[0], nums[1]]
        kept[t] = list(k)
    if sorted(today) != list(range(12, 18)):
        raise SystemExit(f'ETA_ROWS no longer covers t = 12..17: {sorted(today)}')
    # The pilot's own extrapolation, the earliest figure the repository has for the whole search.
    pilot = read('muse-resume/pipeline/README.md')
    m1 = re.search(r't=17 astronomically infeasible\s*\(~(\d+e\d+) nodes\)', pilot)
    m2 = re.search(r'Growth ~(\d+)-(\d+)x nodes per t', pilot)
    if not (m1 and m2):
        raise SystemExit('muse-resume/pipeline/README.md lost the pilot extrapolation (1e21 nodes, 25-30x per t)')
    degrees = [[int(k), int(d)] for k, d in re.findall(r'^\| (\d+) \| (\d+) \|$', read('README.md'), re.M)][:5]
    if [d for _, d in degrees] != [16, 38, 72, 122, 188]:
        raise SystemExit(f'README.md degree table changed: {degrees}')
    # Root-bound caps (PR #146): what the dashboard says they save, in nodes, from the raw row to the kept share.
    saved = [sum(raw[t][i] * (1 - kept[t][i]) for t in range(14, 18)) for i in (0, 1)]
    polys = pisot_polynomials()
    roots = {}
    for k, coeffs in polys.items():
        zs = poly_roots(coeffs)
        outside = [z for z in zs if abs(z) > 1]
        inside = [z for z in zs if abs(z) <= 1]
        if len(outside) != 1 or abs(sum(zs).real + k) > 1e-6:
            raise SystemExit(f'P_{k}: expected one root outside the circle and trace -{k}')
        roots[str(k)] = {'degree': len(coeffs) - 1, 'beta': round(outside[0].real, 9),
                         'inner_max': round(max(abs(z) for z in inside), 6),
                         'roots': [[round(z.real, 5) + 0.0, round(z.imag, 5) + 0.0] for z in sorted(zs, key=lambda z: (round(z.real, 9), z.imag))]}
    return {
        'roots': roots,
        'raw': {str(t): v for t, v in sorted(raw.items())},
        'root_caps_saved_nodes': saved,
        'degrees': degrees,
        'd_max': D_MAX,
        'speed_mnps': _num(fleet_src.group(1)),      # millions of nodes a second: the dashboard's default
        'burn_usd_h': _num(fleet_src.group(2)),      # dollars an hour: the dashboard's default
        'today': {str(t): v for t, v in sorted(today.items())},
        'first_design': {'t17_nodes': _num(m1.group(1)), 'growth': [int(m2.group(1)), int(m2.group(2))]},
    }


def render_intro(library):
    with open(INTRO_TEMPLATE, encoding='utf8') as f:
        page = f.read()
    for marker in ('/*__LIBRARY__*/null', '/*__STORY__*/null'):
        if marker not in page:
            raise SystemExit(f'intro_template.html lost its {marker} marker')
    safe = lambda obj: json.dumps(obj, ensure_ascii=False).replace('</', '<\\/')
    return page.replace('/*__LIBRARY__*/null', safe(library)).replace('/*__STORY__*/null', safe(story()))


def main(argv):
    library = build()
    as_json, as_html = render(library)
    as_intro = render_intro(library)
    if '--check' in argv:
        def current(path):
            if not os.path.exists(path):
                return None
            with open(path, encoding='utf8', newline='') as f:
                return f.read().replace('\r\n', '\n')      # a Windows checkout may add CR
        stale = [p for p, want in ((OUT_JSON, as_json), (OUT_HTML, as_html), (OUT_INTRO, as_intro)) if current(p) != want]
        for p in stale:
            print('stale:', os.path.relpath(p, REPO))
        return 1 if stale else 0
    for path, text in ((OUT_JSON, as_json), (OUT_HTML, as_html), (OUT_INTRO, as_intro)):
        with open(path, 'w', encoding='utf8', newline='\n') as f:
            f.write(text)
        print('wrote', os.path.relpath(path, REPO))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
