#!/usr/bin/env python3
"""Build the exclusion library from the repository's own tables.

    python3 analysis/exclusion_library/build_library.py           write the two files
    python3 analysis/exclusion_library/build_library.py --check   exit 1 if they are stale

Writes docs/exclusion_library.json (the data) and docs/exclusion_library.html (a page that
carries the same data, so it opens from disk).  Standard library only.

An exclusion is a statement that a block of the search holds no Pisot polynomial of trace -2,
so the search need not look there.  The block here is a quadrant: one (t, case, delta, L), the
square a cell of the heat map is made of.  Every number below is read from a file of the
repository, never typed in here:

    CLAIMED, ASTRA_EXCL_L, ROOT_EXCL_L   muse-resume/pipeline/worker.py (what workers skip)
    81 certificates for t = 2..11        analysis/astra/caps_check_run.txt
    root-coordinate certificates         analysis/root_coordinate_cuts/certs/summary.json

The dates, people, pull requests and review states are the one thing that lives in this file
(EVENTS below), each with the commit or document that records it.
"""
import ast
import json
import os
import re
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
OUT_JSON = os.path.join(REPO, 'docs', 'exclusion_library.json')
OUT_HTML = os.path.join(REPO, 'docs', 'exclusion_library.html')
TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'template.html')
GH = 'https://github.com/d-day/pisot-search'
D_MAX = 37                    # the search covers degrees up to 37; the known example has degree 38
QUADS = ('A0', 'A1', 'B0', 'B1')
GRID_T = range(8, 18)         # rows of the dashboard heat map
GRID_L = range(2, 16)         # its columns

# Strongest first.  `reviewed` beats `certified` beats `proposed` beats `unproven` beats `scope`:
# a block that two exclusions cover shows the better-supported one.
STATUS = {
    'reviewed': {'rank': 4, 'color': '#38bdf8', 'label': 'Certified, reviewed once',
                 'text': 'Exact certificates, machine-checked, and one reviewer found no gap. '
                         'A second reviewer from another model is still wanted.'},
    'certified': {'rank': 3, 'color': '#fbbf24', 'label': 'Certified, not reviewed',
                  'text': 'Exact certificates, machine-checked. Nobody but the author has read the argument.'},
    'proposed': {'rank': 2, 'color': '#c084fc', 'label': 'Proposed',
                 'text': 'Certificates exist and a checker accepted them. No worker skips these blocks, '
                         'and no cap table lists them.'},
    'unproven': {'rank': 1, 'color': '#fb923c', 'label': 'Claimed, unproven',
                 'text': 'A claimed cap that no proof in this repository supports.'},
    'scope': {'rank': 0, 'color': '#64748b', 'label': 'Outside the search',
              'text': 'Not a theorem: the search is defined to stop here.'},
}

BLOB = GH + '/blob/main/'
EVENTS = [
    {
        'id': 'range-d37', 'date': '2026-12-19', 'status': 'scope', 'wired': True,
        'title': 'Degrees above 37 are not searched',
        'who': 'Project definition',
        'plain': 'The search proves that nothing of degree 37 or less beats the known degree-38 example. '
                 'Case A with delta 1 at t = 17 has degree 38, so the whole quadrant is out of range.',
        'where': 'degree_d(case, t, delta) > d_max in worker.py',
        'source': [('commit 70ded57', GH + '/commit/70ded57')],
        'check': None, 'review': 'Not a claim to review.',
        'history': [('2026-12-19', 'In the first commit.')],
    },
    {
        'id': 'l1-unique', 'date': '2026-12-19', 'status': 'reviewed', 'wired': True,
        'title': 'L = 1 needs no search',
        'who': 'ASTRA (PR #5, Round 2 section 3)',
        'plain': 'Every monic unit denominator is covered by an exact cyclotomic sieve, '
                 'so the leading coefficient L = 1 is never enumerated. '
                 'This is the column left of the grid (the grid starts at L = 2), at every t.',
        'where': 'worker.py searches L from 2',
        'outside_grid': 'L = 1, every t',
        'source': [('docs/ASTRA-Round-2.md', BLOB + 'docs/ASTRA-Round-2.md'),
                   ('commit 0fcb70d', GH + '/commit/0fcb70d')],
        'check': 'python3 analysis/astra/l1_check.py formulas sieve premises',
        'review': 'Reviewed 2026-12-22 by Fable, no gap found (item A.4). '
                  'For trace -2 up to degree 37 the sieve alone is enough.',
        'history': [('2026-12-19', 'ASTRA Round 2 proofs added.'),
                    ('2026-12-22', 'Fable review, no gap: docs/reviews/A4_L1_uniqueness.md.')],
    },
    {
        'id': 'claimed-caps', 'date': '2026-12-19', 'status': 'unproven', 'wired': True,
        'title': 'Claimed L caps by degree',
        'who': 'Credited to analysis/subagent1_cap_lp.py (a linear programme)',
        'plain': 'The first table of caps: above a degree-dependent L there is said to be no Pisot unit. '
                 'It is the only cap the worker applies at t = 11 and below. '
                 'A later report found all nine caps "unproven as stated".',
        'where': 'CLAIMED in worker.py (initial commit, no PR)',
        'source': [('commit 70ded57', GH + '/commit/70ded57'),
                   ('handoff_verify2/caps/REPORT.md', BLOB + 'muse-resume/handoff_verify2/caps/REPORT.md')],
        'check': None,
        'review': 'Item A.10: the claim is unproven. The 81 certificates of 2026-12-22 replace it '
                  '(next but one in this list).',
        'history': [('2026-12-19', 'In the first commit; workers skip these blocks from then on.'),
                    ('2026-12-22', 'Found unproven while reviewing item A.1; replaced by certificates, '
                                   'worker.py unchanged.')],
    },
    {
        'id': 'astra-pr7', 'date': '2026-12-20', 'status': 'reviewed', 'wired': True,
        'title': "ASTRA's whole-branch caps, t = 12 to 17",
        'who': 'ASTRA (PR #7)',
        'plain': 'For 23 (t, case, delta) branches, a rational energy inequality proves that no Pisot unit '
                 'of trace -2 has L at or above a threshold. 48 certificates, each recomputed exactly. '
                 'Workers skip 78 of 263 tasks because of it.',
        'where': 'ASTRA_EXCL_L in worker.py',
        'source': [('PR #7', GH + '/pull/7'), ('docs/ASTRA-branches.md', BLOB + 'docs/ASTRA-branches.md'),
                   ('commit f04d000 (wired in)', GH + '/commit/f04d000')],
        'check': 'python3 analysis/astra/caps_check.py witnesses kernel premises',
        'review': 'Reviewed 2026-12-22 by Fable, no gap found (item A.1, PR #117). '
                  'A second reviewer from another model is still wanted.',
        'history': [('2026-12-20', 'Certificates added (e156fca), merged as PR #7, wired into worker.py (f04d000).'),
                    ('2026-12-22', 'Fable review, no gap: docs/reviews/A1_astra_L_caps.md.')],
    },
    {
        'id': 'low-t-certs', 'date': '2026-12-22', 'status': 'certified', 'wired': False,
        'title': '81 certificates for t = 2 to 11',
        'who': "Fable, with ASTRA's optimiser (PR #117)",
        'plain': 'The same kind of certificate as ASTRA\'s, for the low rows. '
                 'Every threshold is at or below the older claimed cap, so everything the search skipped '
                 'at t = 11 and below is now backed by a proof. They prove more than the search skips: '
                 'the blocks between the proved threshold and the old cap were searched anyway.',
        'where': 'analysis/astra/caps_low_witnesses.json; worker.py not changed',
        'source': [('PR #117', GH + '/pull/117'),
                   ('docs/reviews/A1_astra_L_caps.md', BLOB + 'docs/reviews/A1_astra_L_caps.md'),
                   ('caps_check_run.txt', BLOB + 'analysis/astra/caps_check_run.txt')],
        'check': 'python3 analysis/astra/caps_check.py low',
        'review': 'Not independently reviewed: Fable produced them and reviewed ASTRA\'s 48, not these (item A.10).',
        'history': [('2026-12-22', 'Produced and checked; merged as PR #117.')],
    },
    {
        'id': 'root-caps', 'date': '2026-12-22', 'status': 'certified', 'wired': True,
        'title': 'Root-bound caps, t = 14 to 17',
        'who': 'Fable (PR #146)',
        'plain': 'One or two values of L just below ASTRA\'s threshold, in 15 more blocks, '
                 'by 140 rational certificates over every first coefficient and every vanishing pattern. '
                 'Workers skip these 15 blocks now.',
        'where': 'ROOT_EXCL_L in worker.py',
        'source': [('PR #146', GH + '/pull/146'), ('analysis/root_caps/', BLOB + 'analysis/root_caps/README.md'),
                   ('review request, PR #149', GH + '/pull/149')],
        'check': 'python3 analysis/root_caps/check_caps.py witnesses',
        'review': 'Not reviewed (item A.13). A review is requested from ASTRA: docs/ASTRA_REVIEW_ROOT_CAPS.md.',
        'history': [('2026-12-22', 'Certificates (91b1ec7), switched on in worker.py (a9569ee), merged as PR #146.'),
                    ('2026-12-22', 'Review request for ASTRA merged as PR #149.')],
    },
    {
        'id': 'root-coord', 'date': '2026-12-23', 'status': 'proposed', 'wired': False,
        'title': 'Root-coordinate certificates, t = 14 to 17',
        'who': 'Fable (PR #184)',
        'plain': 'A new kind of cut: for a block whose every admissible first coefficient is covered by an '
                 'exactly checked certificate, the block holds no candidate. '
                 'The dashboard outlines the blocks this closes beyond today\'s caps; no worker reads them.',
        'where': 'analysis/root_coordinate_cuts/certs/summary.json; outline in HEAT_ROOT_COORD in dashboard.html',
        'source': [('PR #184', GH + '/pull/184'),
                   ('analysis/root_coordinate_cuts/', BLOB + 'analysis/root_coordinate_cuts/README.md'),
                   ('dashboard outline, PR #214', GH + '/pull/214')],
        'check': 'python3 analysis/root_coordinate_cuts/recheck.py (see its README)',
        'review': 'Computed, unreviewed. The README asks for an independent model or person.',
        'history': [('2026-12-23', 'Certificates and README merged as PR #184; outlined on the dashboard (#214).'),
                    ('2026-12-24', 'Dashboard toggle "Proposed exclusions" counts them in the ETA rows.')],
    },
]


def read(path):
    with open(os.path.join(REPO, path), encoding='utf8') as f:
        return f.read()


def worker_tables():
    """CLAIMED, ASTRA_EXCL_L and ROOT_EXCL_L as written in worker.py."""
    tree = ast.parse(read('muse-resume/pipeline/worker.py'))
    want = {'CLAIMED', 'ASTRA_EXCL_L', 'ROOT_EXCL_L'}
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


def root_coord_cells():
    """Every quadrant whose first coefficients the root-coordinate run covered and checked."""
    summary = json.loads(read('analysis/root_coordinate_cuts/certs/summary.json'))
    cells = []
    for t, cases in summary['squares'].items():
        for q, by_l in cases.items():
            for L, d in by_l.items():
                if d['a1_after'] == 0 and d.get('checked') and not d.get('not_finished'):
                    cells.append(f'{t}|{q}|{L}')
    return sorted(cells, key=lambda s: tuple(int(x) if x.isdigit() else x for x in s.split('|')))


def covers(ev, t, q, L):
    if 'thresholds' in ev:
        thr = ev['thresholds'].get(f'{t}|{q}')
        return thr is not None and L >= thr
    return f'{t}|{q}|{L}' in ev['cellset']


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
    for ev in events:
        del ev['cellset']
    return {
        'about': 'Every exclusion the project has produced, as blocks of the trace -2 search. '
                 'Built by analysis/exclusion_library/build_library.py from worker.py, '
                 'caps_check_run.txt and summary.json. Do not edit by hand.',
        'grid': {'t': [GRID_T[0], GRID_T[-1]], 'L': [GRID_L[0], GRID_L[-1]], 'd_max': D_MAX},
        'status': STATUS,
        'events': events,
    }


def render(library):
    data = json.dumps(library, indent=1, ensure_ascii=False)
    with open(TEMPLATE, encoding='utf8') as f:
        page = f.read()
    marker = '/*__LIBRARY__*/null'
    if marker not in page:
        raise SystemExit('template.html lost its data marker')
    return data + '\n', page.replace(marker, json.dumps(library, ensure_ascii=False).replace('</', '<\\/'))


def main(argv):
    as_json, as_html = render(build())
    if '--check' in argv:
        def current(path):
            if not os.path.exists(path):
                return None
            with open(path, encoding='utf8', newline='') as f:
                return f.read().replace('\r\n', '\n')      # a Windows checkout may add CR
        stale = [p for p, want in ((OUT_JSON, as_json), (OUT_HTML, as_html)) if current(p) != want]
        for p in stale:
            print('stale:', os.path.relpath(p, REPO))
        return 1 if stale else 0
    for path, text in ((OUT_JSON, as_json), (OUT_HTML, as_html)):
        with open(path, 'w', encoding='utf8', newline='\n') as f:
            f.write(text)
        print('wrote', os.path.relpath(path, REPO))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
