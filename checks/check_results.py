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
Store manifest (muse-resume/pipeline/ledger/store_manifest.json): cell records kept in the locked external
store are listed there with their sha256. CI has no store credentials, so a record that is not in git is checked
by the manifest alone (name, key, hash format, a copy of its origin) and reported as "by hash only"; one that is
in git is also checked against its sha256. An entry is never changed or removed, `stores` only gains aliases,
and an entry that is neither in git nor uploaded (`stores` empty) is refused.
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
MANIFEST_PATH = ARCHIVE + '/' + committed_ledger.MANIFEST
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
    """Every cell file in git plus every manifest record that is not (reference-only ones too)."""
    files = glob.glob(os.path.join(archive, 't*', '*.json.gz'))
    have = {os.path.normpath(p) for p in files}
    return sorted(files + [p for p in committed_ledger.store_only_files(archive, reference=True)
                           if os.path.normpath(p) not in have])


def check_archive(head_rows, archive=ARCHIVE, stats=None):
    """Return ([(path, message)], number of archived cells, reference-only files not counted).
    `stats`, if given, is filled with {'in_git': n, 'cached': n, 'hash_only': [files]}: how each manifest record
    was checked (bytes in git, a fetched copy, or the manifest alone)."""
    problems, seen = [], {}
    stats = {} if stats is None else stats
    stats.update({'in_git': 0, 'cached': 0, 'hash_only': []})
    try:
        refs = committed_ledger.reference_entries(archive)
        ents = committed_ledger.manifest_entries(archive)
    except ValueError as e:
        return [(f'{archive}/{committed_ledger.REFERENCE_LIST} or {committed_ledger.MANIFEST}', str(e))], 0
    files = archive_files(archive)
    for ref in sorted(refs):
        if not os.path.exists(ref) and ref not in ents:
            problems.append((ref.replace(os.sep, '/'), f'listed in {committed_ledger.REFERENCE_LIST} but not there'))
    for path in files:
        path = path.replace(os.sep, '/')
        entry = ents.get(os.path.normpath(path))
        hash_only = False
        if entry is not None:
            problems += [(path, m) for m in manifest_entry_problems(entry, path, archive)]
            try:
                local, _ = committed_ledger.find_record(path, archive, ents)
            except committed_ledger.StoreMissing:
                hash_only, local = True, None
                stats['hash_only'].append(entry['file'])
            except committed_ledger.StoreError as e:
                problems.append((path, str(e)))
                continue
            else:
                stats['in_git' if os.path.exists(path) else 'cached'] += 1
        else:
            local = path
        if hash_only:
            text = None
        else:
            try:
                with gzip.open(local, 'rt', encoding='utf-8', newline='') as f:
                    text = f.read()
            except (OSError, EOFError, UnicodeDecodeError) as e:
                problems.append((path, f'not a readable gzip file ({e})'))
                continue
            if text.endswith('\n'):
                text = text[:-1]
            if entry is not None and hashlib.sha256(text.encode('utf-8')).hexdigest() != entry['line_sha256']:
                problems.append((path, f'the ledger line does not match line_sha256 in {committed_ledger.MANIFEST}'))
        ref = refs.get(os.path.normpath(path))
        if ref is not None:             # kept for checking, not part of the ledger
            if entry is not None and entry['line_sha256'] != ref['line_sha256']:
                problems.append((path, f'{committed_ledger.MANIFEST} and {committed_ledger.REFERENCE_LIST} disagree on line_sha256'))
            elif text is not None and hashlib.sha256(text.encode('utf-8')).hexdigest() != ref['line_sha256']:
                problems.append((path, f'reference-only file does not match its line_sha256 in {committed_ledger.REFERENCE_LIST}'))
            continue
        if text is None:                # by hash only: the name is all CI can check
            key = committed_ledger.key_of_name(path)
            rows = {key: None}
        else:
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


def manifest_entry_problems(entry, path, archive=ARCHIVE):
    """Why a manifest entry is not acceptable as it stands (whether or not its bytes are here)."""
    out = []
    if entry['key'] != 'ledger/' + entry['file']:
        out.append(f'key {entry["key"]!r} is not ledger/{entry["file"]}')
    if not entry['stores'] and not os.path.exists(path):
        out.append('is neither in git nor uploaded to a store (stores is empty): upload it with '
                   'cluster/ledger_store.py put before this goes in')
    return out


def manifest_vs_base(base_text, head_text):
    """[messages] for what the head manifest does to the base one: an entry removed or changed, or a store alias
    taken away. Both are manifest files' text (a missing base means nothing to compare)."""
    if base_text is None:
        return []
    def load(text):
        doc = json.loads(text) if text is not None else {}
        return {e['file']: e for e in doc.get('records', []) if isinstance(e, dict) and 'file' in e}
    try:
        old, new = load(base_text), load(head_text)
    except ValueError as e:
        return [f'{committed_ledger.MANIFEST} cannot be read ({e})']
    out = []
    for f, e in sorted(old.items()):
        n = new.get(f)
        if n is None:
            out.append(f'store manifest entry {f} was removed; entries are never removed')
            continue
        for k in committed_ledger.MANIFEST_IDENTITY:
            if n.get(k) != e.get(k):
                out.append(f'store manifest entry {f}: {k} changed; entries are never changed')
        lost = sorted(set(e.get('stores', [])) - set(n.get('stores', [])))
        if lost:
            out.append(f'store manifest entry {f}: lost store(s) {lost}; `stores` only gains aliases')
        if e.get('origin') != n.get('origin'):
            out.append(f'store manifest entry {f}: origin changed; entries are never changed')
    return out


def new_manifest_rows(base, head_text, archive=ARCHIVE):
    """{file: (0, {'origin': ...})} for manifest entries added since `base` whose cell file is not in git, so CI can
    apply the origin rule to a record it cannot open. (A new entry with a git file is checked through the file.)"""
    doc = json.loads(head_text) if head_text else {}
    base_doc = json.loads(show(base, MANIFEST_PATH) or '{}') if base else {}
    old = {e.get('file') for e in base_doc.get('records', []) if isinstance(e, dict)}
    out = {}
    for e in doc.get('records', []):
        if isinstance(e, dict) and e.get('file') not in old and not os.path.exists(os.path.join(archive, *e['file'].split('/'))):
            out[e['file']] = (0, {'origin': e.get('origin')})
    return out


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
    how = {}
    archive_problems, n_archived = check_archive(head_rows, stats=how)
    for path, msg in archive_problems + check_summaries():
        fails += 1
        annotate('error', path, 0, msg)
    base = resolve_base(a.base)
    manifest_text = open(MANIFEST_PATH, encoding='utf-8').read() if os.path.exists(MANIFEST_PATH) else None
    if base:
        for msg in manifest_vs_base(show(base, MANIFEST_PATH), manifest_text):
            fails += 1
            annotate('error', MANIFEST_PATH, 0, msg)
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
    if base and manifest_text:
        try:
            added = {committed_ledger.key_of_name(f): v for f, v in new_manifest_rows(base, manifest_text).items()}
        except ValueError:
            added = {}                  # an unreadable manifest is already a failure above
        if added:
            new_rows[MANIFEST_PATH] = added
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
    if any(how.values()):
        # CI has no store credentials: say plainly which records were only checked by the manifest's hash
        print(f'results guard: store manifest: {how["in_git"]} record(s) in git checked against their sha256, '
              f'{how["cached"]} fetched cop(ies) checked against their sha256, '
              f'{len(how["hash_only"])} checked by the manifest hash only (bytes not read here)'
              + (': ' + ', '.join(how['hash_only'][:10]) + (' ...' if len(how['hash_only']) > 10 else '')
                 if how['hash_only'] else ''))
    print(f'results guard: {len(head_rows)} task(s) + {n_archived} archived, {fails} problem(s)')
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
