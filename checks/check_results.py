#!/usr/bin/env python3
"""Guard the trace -2 results ledger against hand edits and lost rows.

    python3 checks/check_results.py [--base REV]

Checks muse-resume/pipeline/q_search_results.jsonl as it is now, and, if it changed
since REV, against the version at REV. It enforces what merge_results.py and the
pipeline guarantee when they write the file:

  * every line is one JSON object written exactly as json.dumps writes it
    (hand edits almost never reproduce that byte for byte);
  * every row has case, t, delta, L and survivors, and no (case, t, delta, L) repeats;
  * no row present at REV disappears (a stale `git reset` or hand delete);
  * no existing row's survivor set changes (merge_results.py refuses that too);
  * no survivor's recorded answer (FOUND, unresolved, EMPTY) is taken back or replaced by a
    conflicting one, and no answer changes which walk it says gave it. Deciding an undecided
    survivor, or a solution for an unresolved one, is fine (muse-resume/pipeline/evidence.py).

Other fields of an existing row may change (merge order); those are reported, not failed.

Every row added since REV (to the main file, or as a new cell file) must carry an `origin`
that says which run wrote it: a proof origin names its commit; a test origin names a run that
checks/approved_test_origins.json lists, with a reason. A new row without an origin is let in only
if checks/origin_exceptions.json lists its cell with a reason, and never for an unapproved test
run. Rows already in the ledger are not asked (muse-resume/pipeline/row_origin.py).

Cells too large for that file live beside it, one gzip file per cell
(muse-resume/pipeline/ledger/t<t>/<cell>.json.gz, see cluster/ledger_archive.py).
Each must hold one json.dumps line for the cell its name says, a cell may not be in
both places or archived twice, and an archived file is never changed or removed.
Each cell file also has a small summary file beside it (`<cell>.compact.json`, written by
`cluster/ledger_archive.py`) that the dashboard reads; a cell without one is a failure.
A summary may be corrected later; analysis/test_ledger_compact.py checks it against its cell file.
Files that muse-resume/pipeline/ledger/reference_only.json lists are kept for checking but are not
part of the ledger: each must exist and match its line_sha256, and the cell's next record goes in
`<cell>.r2.json.gz` (muse-resume/pipeline/committed_ledger.py, cell_file).
Exit 1 on any failure.
"""
import argparse, glob, gzip, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gitdiff import annotate, changed_files, resolve_base, show
sys.path.insert(1, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'muse-resume', 'pipeline'))
import committed_ledger
import evidence
import hashlib
import row_origin

PATH = 'muse-resume/pipeline/q_search_results.jsonl'
ARCHIVE = 'muse-resume/pipeline/ledger'
REQUIRED = ('case', 't', 'delta', 'L', 'survivors')


def parse(text, path=PATH, level='error'):
    """Return (rows_by_key, problems) where problems is [(line, message)]."""
    rows, problems = {}, []
    for i, ln in enumerate(text.splitlines(), 1):
        if not ln.strip():
            problems.append((i, 'blank line'))
            continue
        try:
            r = json.loads(ln)
        except json.JSONDecodeError as e:
            problems.append((i, f'not valid JSON ({e.msg})'))
            continue
        if not isinstance(r, dict):
            problems.append((i, 'not a JSON object'))
            continue
        if json.dumps(r) != ln:
            problems.append((i, 'not written by json.dumps (hand-edited?); merge rows with merge_results.py'))
        missing = [k for k in REQUIRED if k not in r]
        if missing:
            problems.append((i, f'missing field(s) {missing}'))
            continue
        key = (r['case'], r['t'], r['delta'], r['L'])
        if key in rows:
            problems.append((i, f'duplicate task {key} (first on line {rows[key][0]})'))
            continue
        rows[key] = (i, r)
    return rows, problems


def survivors(r):
    return sorted(json.dumps(s.get('Q') if isinstance(s, dict) else s) for s in r.get('survivors', []))


def evidence_changes(old, new):
    """What an existing row's new version takes back or contradicts, as messages."""
    a, b = (evidence.by_q([s for s in r['survivors'] if isinstance(s, dict) and s.get('Q')]) for r in (old, new))
    out = []
    for q, (was, s) in sorted(a.items()):
        now, n = b[q]
        if was != now and (was, now) != (evidence.UNRESOLVED, evidence.FOUND) and was != evidence.OPEN:
            out.append(f'survivor {list(q)} was {was} and is now {now}')
        elif was == now != evidence.OPEN and s.get('astra_walk') != n.get('astra_walk'):
            out.append(f'survivor {list(q)}: the record of which walk gave the answer changed')
    return out


def compare(base_rows, head_rows):
    """Return (errors, notes) comparing two parsed ledgers."""
    errors, notes = [], []
    for key, (_, old) in base_rows.items():
        if key not in head_rows:
            errors.append((0, f'task {key} was in the ledger and has been removed'))
            continue
        line, new = head_rows[key]
        if survivors(old) != survivors(new):
            errors.append((line, f'survivor set of existing task {key} changed'))
        elif evidence_changes(old, new):
            errors += [(line, f'task {key}: {m}') for m in evidence_changes(old, new)[:5]]
        elif old != new:
            notes.append((line, f'task {key}: fields other than survivors changed'))
    return errors, notes


def cell_of(key):
    case, t, delta, L = key
    return f'{case}_{t}_d{delta}_L{L}'


def origin_problems(rows, approved, exceptions, where):
    """[(where, line, message)] for each of `rows` ({key: (line, row)}) that the origin rule
    (muse-resume/pipeline/row_origin.py) refuses as a new row."""
    out = []
    for key, (line, r) in sorted(rows.items(), key=lambda kv: kv[1][0]):
        for msg in row_origin.verdict(r, cell_of(key), approved, exceptions):
            out.append((where, line, f'new task {key}: {msg}'))
    return out


def archive_files(archive=ARCHIVE):
    return sorted(glob.glob(os.path.join(archive, 't*', '*.json.gz')))


def check_archive(head_rows, archive=ARCHIVE):
    """Return ([(path, message)], number of archived cells, reference-only files not counted)."""
    problems, seen = [], {}
    files = archive_files(archive)
    try:
        refs = committed_ledger.reference_entries(archive)
    except ValueError as e:
        return [(f'{archive}/{committed_ledger.REFERENCE_LIST}', str(e))], len(files)
    for ref in sorted(refs):
        if not os.path.exists(ref):
            problems.append((ref.replace(os.sep, '/'), f'listed in {committed_ledger.REFERENCE_LIST} but not there'))
    for path in files:
        path = path.replace(os.sep, '/')
        try:
            with gzip.open(path, 'rt', encoding='utf-8', newline='') as f:
                text = f.read()
        except (OSError, EOFError, UnicodeDecodeError) as e:
            problems.append((path, f'not a readable gzip file ({e})'))
            continue
        if text.endswith('\n'):
            text = text[:-1]
        ref = refs.get(os.path.normpath(path))
        if ref is not None:             # kept for checking, not part of the ledger
            if hashlib.sha256(text.encode('utf-8')).hexdigest() != ref['line_sha256']:
                problems.append((path, f'reference-only file does not match its line_sha256 in {committed_ledger.REFERENCE_LIST}'))
            continue
        rows, bad = parse(text)
        problems += [(path, msg) for _, msg in bad]
        if '\n' in text or len(rows) != 1:
            if not bad:
                problems.append((path, 'must hold exactly one ledger line'))
            continue
        (key, _), = rows.items()
        case, t, delta, L = key
        want = committed_ledger.cell_file(key, archive).replace(os.sep, '/')
        if os.path.normpath(path) != os.path.normpath(want):
            problems.append((path, f'holds task {key}; it belongs in {want}'))
        if key in head_rows:
            problems.append((path, f'task {key} is also in {PATH}'))
        if key in seen:
            problems.append((path, f'task {key} is archived twice (also {seen[key]})'))
        seen[key] = path
    return problems, len(files) - len([p for p in files if os.path.normpath(p) in refs])


def parse_archive_file(path):
    """(rows_by_key, problems) of one archived cell file; ({}, ...) when it cannot be read
    (check_archive reports that)."""
    try:
        with gzip.open(path, 'rt', encoding='utf-8', newline='') as f:
            text = f.read()
    except (OSError, EOFError, UnicodeDecodeError):
        return {}, []
    return parse(text[:-1] if text.endswith('\n') else text)


def check_summaries(archive=ARCHIVE):
    """[(path, message)] for each archived cell file with no summary file beside it."""
    out = []
    for path in archive_files(archive):
        path = path.replace(os.sep, '/')
        summary = path[:-len('.json.gz')] + '.compact.json'
        if not os.path.exists(summary):
            out.append((path, 'has no summary file; run python3 cluster/ledger_archive.py summarize'))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--base', default='')
    a = ap.parse_args(argv)
    if not os.path.exists(PATH):
        print(f'results guard: {PATH} not found; nothing to check')
        return 0
    head_rows, problems = parse(open(PATH, encoding='utf-8').read())
    fails = 0
    for line, msg in problems:
        fails += 1
        annotate('error', PATH, line, msg)
    archive_problems, n_archived = check_archive(head_rows)
    for path, msg in archive_problems + check_summaries():
        fails += 1
        annotate('error', path, 0, msg)
    base = resolve_base(a.base)
    for path in changed_files(base, 'DMRT'):
        if path.startswith(ARCHIVE + '/') and path.endswith('.json.gz'):
            fails += 1
            annotate('error', path, 0, 'archived ledger files are never changed, moved or removed')
    new_rows = {}                       # rows added since the base: {key: (line, row)}, by where they are
    if base and PATH in changed_files(base, 'MD'):
        old = show(base, PATH)
        if old is not None:
            base_rows, _ = parse(old)
            errors, notes = compare(base_rows, head_rows)
            for line, msg in errors:
                fails += 1
                annotate('error', PATH, line, msg)
            for line, msg in notes[:20]:
                annotate('notice', PATH, line, msg)
            print(f'results guard: {len(head_rows) - len(base_rows):+d} task(s) since {base}')
            new_rows[PATH] = {k: v for k, v in head_rows.items() if k not in base_rows}
    if base:
        for path in changed_files(base, 'A'):
            if path.startswith(ARCHIVE + '/') and path.endswith('.json.gz'):
                rows, _ = parse_archive_file(path)
                if rows:
                    new_rows[path] = rows
    if any(new_rows.values()):
        try:
            approved, exceptions = row_origin.load_approved(), row_origin.load_exceptions()
        except ValueError as e:
            fails += 1
            annotate('error', row_origin.APPROVED, 0, str(e))
        else:
            for where, rows in new_rows.items():
                for path, line, msg in origin_problems(rows, approved, exceptions, where):
                    fails += 1
                    annotate('error', path, line, msg)
    print(f'results guard: {len(head_rows)} task(s) + {n_archived} archived, {fails} problem(s)')
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
