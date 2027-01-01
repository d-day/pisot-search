#!/usr/bin/env python3
"""Ledger records kept beside the results ledger, one gzip file per cell.

The results ledger muse-resume/pipeline/q_search_results.jsonl is one file, and
GitHub refuses files over 100 MB. Some t=13 cell records are tens of MB each,
so cells that do not fit go here instead:

  muse-resume/pipeline/ledger/t<t>/<case>_<t>_d<delta>_L<L>.json.gz

Each file is gzip of exactly one ledger line (json.dumps of the record, then a
newline), the same record a node writes to S3 queue done/<cell>.json. The
committed ledger is q_search_results.jsonl plus every file here except those
ledger/reference_only.json lists (kept for checking, never counted; a cell whose
file is listed there is archived again as <cell>.r2.json.gz). A cell is in
one place only, and archived files are never changed or removed
(checks/check_results.py enforces both).

Beside each cell file is a small summary, `<cell>.compact.json`, that the dashboard reads
because it cannot open a cell file. A tool that needs the whole ledger uses iter_rows,
committed_keys, archived_keys or compact_rows below (from the pipeline folder: the helper
committed_ledger.py finds this module), never q_search_results.jsonl alone.

Store manifest (issue #942): no more result data goes into GitHub. ledger/store_manifest.json lists cell
records kept in the locked external store (`ledger-store`); committed_ledger.py reads them from git or from
a local cache that cluster/ledger_store.py fills, and checks their sha256 on every read. `add` still
writes git files by default. `add --to-store` writes the record into the cache and the manifest instead
(stores: [], "not uploaded yet"); CI refuses that entry until `ledger_store.py put` has uploaded it, and
that needs node write access to the store, which does not exist yet.

  python3 cluster/ledger_archive.py add done/*.json   # archive S3 done records (and write each summary)
  python3 cluster/ledger_archive.py add --slim big.json   # leave A_coeffs_asc out
  python3 cluster/ledger_archive.py add --allow-no-origin old.json   # a record with no `origin` (older worker)
  python3 cluster/ledger_archive.py add --to-store done/*.json   # record in store_manifest.json, not in git (see below)
  python3 cluster/ledger_archive.py summarize [--check]   # write missing summaries, or verify all
  python3 cluster/ledger_archive.py list
"""
import argparse
import gzip
import hashlib
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(REPO, 'muse-resume', 'pipeline', 'q_search_results.jsonl')
ARCHIVE = os.path.join(REPO, 'muse-resume', 'pipeline', 'ledger')
sys.path.insert(0, os.path.join(REPO, 'muse-resume', 'pipeline'))
import evidence  # noqa: E402
import row_origin  # noqa: E402

REQUIRED = ('case', 't', 'delta', 'L', 'survivors')
# Fields of each survivor that --slim leaves out because Q gives them again. A_coeffs_asc is
# 30 numbers beside Q's 15 and is half of a large cell's compressed size. The row says which
# fields it lacks (`"slim"`), and checks/check_survivors.py accepts that mark and nothing else.
SLIM_FIELDS = ('A_coeffs_asc',)


def cell_name(case, t, delta, L):
    return f'{case}_{t}_d{delta}_L{L}'


def archive_path(key, archive=ARCHIVE):
    """Where the cell's committed record is or goes (committed_ledger.cell_file: past reference-only files)."""
    return _committed().cell_file(key, archive)


def archive_files(archive=ARCHIVE):
    """Every cell file. A folder that cannot be read raises; it is not an empty one."""
    return _committed().list_files(archive)


def read_text(path):
    """The one ledger line stored in an archive file, without its newline. A file that is not in git is read
    from the store cache (committed_ledger.read_text); sha256 is checked against the store manifest, if listed."""
    return _committed().read_text(path)


def read_record(path):
    return json.loads(read_text(path))


# --- One reader for the whole committed ledger ---------------------------------------------
# The committed ledger is q_search_results.jsonl plus the cell files above. Tools that need
# "every cell" or "every row" use these, so none can read one store and miss the other.

def _committed():
    """muse-resume/pipeline/committed_ledger.py, which holds the summary format."""
    pipe = os.path.join(REPO, 'muse-resume', 'pipeline')
    if pipe not in sys.path:
        sys.path.insert(0, pipe)
    import committed_ledger
    return committed_ledger


def archived_keys(archive=ARCHIVE):
    """(case, t, delta, L) of every archived cell, from file names only (nothing is opened).
    A file is named for the one cell it holds; checks/check_results.py makes sure of that."""
    return _committed().archived_keys(archive)


def committed_keys(ledger=None, archive=ARCHIVE):
    """Every cell in the committed ledger: the main file and the archive."""
    return ledger_keys(LEDGER if ledger is None else ledger) | archived_keys(archive)


def iter_rows(ledger=None, archive=ARCHIVE, only=None):
    """Every committed row, one at a time: the main file in order, then the archive by name.
    only: a set of cells. Archived files for other cells are not opened (main-file lines are
    still read). A torn last line of the main file is skipped."""
    path = LEDGER if ledger is None else ledger
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if only is None or (r.get('case'), r.get('t'), r.get('delta'), r.get('L')) in only:
                    yield r
    for p in archive_files(archive):
        if only is not None and _committed().key_of_name(p) not in only:
            continue
        yield read_record(p)


# --- Compact summary beside each cell file ---------------------------------------------------
# The dashboard runs on a machine with 1 GB of memory and cannot open a cell file (one is
# hundreds of MB once read). `<cell>.compact.json` holds what it keeps of the row, in the shape
# watch_status._compact_row makes: counts, nodes, the status of every candidate (run-length
# coded) and the key of each undecided one.

COMPACT_SUFFIX = '.compact.json'


def compact_path(key, archive=ARCHIVE):
    return _committed().summary_path(key, archive)


def encode_compact(cr):
    return _committed().encode_compact(cr)


def decode_compact(doc):
    return _committed().decode_compact(doc)


def _pipeline():
    pipe = os.path.join(REPO, 'muse-resume', 'pipeline')
    if pipe not in sys.path:
        sys.path.insert(0, pipe)
    import watch_status
    return watch_status


def compact_doc(record):
    """The summary document of one ledger record."""
    return encode_compact(_pipeline()._compact_row(record))


def read_compact(path):
    return _committed().read_compact(path)


def compact_rows(archive=ARCHIVE):
    """The compact row of every archived cell that has a summary file."""
    return _committed().compact_rows(archive)


def write_compact(record, archive=ARCHIVE, out=None):
    key = (record['case'], record['t'], record['delta'], record['L'])
    out = out or compact_path(key, archive)
    tmp = out + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(compact_doc(record), f, separators=(',', ':'), sort_keys=True)
        f.write('\n')
    os.replace(tmp, out)
    return out


def summarize(archive=ARCHIVE, check=False):
    """Write the summary file of each archived cell that lacks one. With check=True write
    nothing, and also compare each summary with the cell file. Returns the number of problems.
    Reference-only cell files (committed_ledger.reference_files) are covered too."""
    problems = 0
    for p in _committed().list_files(archive, reference=True):
        key = _committed().key_of_name(p)
        if key is None:
            continue
        out = _committed().summary_of(p)
        have = os.path.exists(out)
        if not have and not check:
            write_compact(read_record(p), archive, out)
            print(f'{cell_name(*key)}: summary written')
            continue
        if not have:
            print(f'{cell_name(*key)}: no summary file'); problems += 1
            continue
        if check:
            with open(out, encoding='utf-8') as f:
                stored = json.load(f)
            want = json.loads(json.dumps(compact_doc(read_record(p)), sort_keys=True))
            if stored != want:
                print(f'{cell_name(*key)}: summary differs from the cell file'); problems += 1
    return problems


def records(archive=ARCHIVE):
    return [read_record(p) for p in archive_files(archive)]


def slim_record(record):
    """A copy of a ledger record without SLIM_FIELDS in its survivors, marked `slim`."""
    out = dict(record)
    out['survivors'] = [{k: v for k, v in s.items() if k not in SLIM_FIELDS}
                        for s in record['survivors']]
    out['slim'] = sorted(set(record.get('slim') or ()) | set(SLIM_FIELDS))
    return out


def encode(record):
    """Deterministic bytes for a record: no file name, mtime 0."""
    return gzip.compress((json.dumps(record) + '\n').encode('utf-8'), compresslevel=9, mtime=0)


def ledger_keys(ledger=LEDGER):
    keys = set()
    if os.path.exists(ledger):
        with open(ledger, encoding='utf-8') as f:
            for ln in f:
                if ln.strip():
                    r = json.loads(ln)
                    keys.add((r['case'], r['t'], r['delta'], r['L']))
    return keys


def ledger_rows(keys, ledger=LEDGER):
    """{cell key: [its ledger records]} for the given cells."""
    out = {}
    if keys and os.path.exists(ledger):
        with open(ledger, encoding='utf-8') as f:
            for ln in f:
                if ln.strip():
                    r = json.loads(ln)
                    key = (r['case'], r['t'], r['delta'], r['L'])
                    if key in keys:
                        out.setdefault(key, []).append(r)
    return out


def lost_evidence(have, new):
    """What would be lost by keeping only the committed records `have` of a cell and not `new`:
    another survivor list, or a solution or unresolved direct test they do not have."""
    ours = evidence.by_q([s for r in have for s in r.get('survivors') or []])
    theirs = evidence.by_q(new.get('survivors'))
    out = [] if set(ours) == set(theirs) else ['the survivor lists differ']
    out += [f'{d} for Q={list(q)}, committed as {ours[q][0]}' for q, (d, s) in sorted(theirs.items())
            if q in ours and evidence.strong(s) and evidence.combine([d, ours[q][0]]) != ours[q][0]]
    return out


def manifest_entry(record, path, data):
    """The store_manifest.json entry of a record whose cell file (gzip bytes `data`) is named `path`: no stores yet."""
    rel = os.path.basename(os.path.dirname(path)) + '/' + os.path.basename(path)
    entry = {'file': rel, 'key': 'ledger/' + rel, 'bytes': len(data),
             'sha256': hashlib.sha256(data).hexdigest(),
             'line_sha256': hashlib.sha256(json.dumps(record).encode('utf-8')).hexdigest(),
             'stores': []}
    if isinstance(record.get('origin'), dict):
        entry['origin'] = record['origin']       # so CI can apply the origin rule without the bytes
    return entry


def add_to_store(record, out, archive=ARCHIVE):
    """Record a new cell in the store manifest instead of git: the gzip goes into the local store cache, the
    entry (stores: [], not uploaded yet) into ledger/store_manifest.json. Writing the object to the store itself
    is `cluster/ledger_store.py put`, which needs node write access. Returns the entry."""
    c = _committed()
    data = encode(record)
    entry = manifest_entry(record, out, data)
    doc = c.load_manifest_doc(archive)
    doc['records'].append(entry)
    cached = c.cache_path(entry, archive)
    os.makedirs(os.path.dirname(cached), exist_ok=True)
    with open(cached + '.tmp', 'wb') as f:
        f.write(data)
    os.replace(cached + '.tmp', cached)
    c.write_manifest_doc(archive, doc)
    return entry


def add(paths, ledger=LEDGER, archive=ARCHIVE, slim=False, allow_no_origin=False, to_store=False):
    """Archive done records not already committed. Returns the number of problems.
    With slim=True each record is archived through slim_record.
    With to_store=True a new record goes in the store manifest and the local cache, not in git (add_to_store).

    A new record must say where it came from (muse-resume/pipeline/row_origin.py): an origin that
    names its commit (proof) or an approved test run (checks/approved_test_origins.json). One with
    no origin at all is archived only with allow_no_origin=True, which is loud and never covers a
    test run that is not approved; CI (checks/check_results.py) applies the same rule."""
    problems, incoming = 0, []
    approved = row_origin.load_approved(os.path.join(REPO, row_origin.APPROVED))
    exceptions = row_origin.load_exceptions(os.path.join(REPO, row_origin.EXCEPTIONS))
    for p in paths:
        with open(p, encoding='utf-8') as f:
            incoming.append((p, json.load(f)))
    in_ledger = ledger_rows({tuple(r.get(k) for k in REQUIRED[:4]) for _, r in incoming if isinstance(r, dict)}, ledger)
    for p, r in incoming:
        if not isinstance(r, dict) or any(k not in r for k in REQUIRED):
            print(f'{p}: not a ledger record'); problems += 1
            continue
        if slim:
            r = slim_record(r)
        key = (r['case'], r['t'], r['delta'], r['L'])
        name = cell_name(*key)
        if key in in_ledger:
            lost = lost_evidence(in_ledger[key], r)
            if lost:
                print(f'{name}: already in {os.path.basename(ledger)}, but {p} disagrees and must be settled '
                      f'by hand: ' + '; '.join(lost[:5]))
                problems += 1
            else:
                print(f'{name}: already in {os.path.basename(ledger)}, skipped')
            continue
        out = archive_path(key, archive)
        if os.path.exists(out) or os.path.normpath(out) in _committed().manifest_entries(archive):
            try:
                same = read_record(out) == r
            except _committed().StoreError as e:
                print(f'{name}: in the store manifest but cannot be compared with {p}: {e}')
                problems += 1
                continue
            if same:
                print(f'{name}: already archived')
            else:
                print(f'{name}: archived copy differs from {p}; archived records never change')
                problems += 1
            continue
        found = row_origin.verdict(r, name, approved, exceptions)
        if found and allow_no_origin and r.get('origin') is None:
            print(f'{name}: WARNING no origin; archived because of --allow-no-origin. '
                  'CI will refuse this cell unless checks/origin_exceptions.json lists it with a reason.')
            found = []
        if found:
            print(f'{name}: not archived, {p}: ' + '; '.join(found))
            problems += 1
            continue
        if to_store:
            os.makedirs(os.path.dirname(out), exist_ok=True)      # the summary goes in git beside where the file would be
            entry = add_to_store(r, out, archive)
            print(f'{name}: recorded in {_committed().MANIFEST} (not in git), {len(r["survivors"])} survivors, '
                  f'{entry["bytes"]:,} bytes. NOT uploaded yet: CI refuses the entry until '
                  f'`python3 cluster/ledger_store.py put {entry["file"]}` has run where the store can be written.')
            write_compact(r, archive)
            continue
        os.makedirs(os.path.dirname(out), exist_ok=True)
        tmp = out + '.tmp'
        with open(tmp, 'wb') as f:
            f.write(encode(r))
        os.replace(tmp, out)
        print(f'{name}: archived, {len(r["survivors"])} survivors, '
              f'{os.path.getsize(out):,} bytes')
        write_compact(r, archive)
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    a_add = sub.add_parser('add', help='archive S3 done records (cell JSON files)')
    a_add.add_argument('files', nargs='+')
    a_add.add_argument('--slim', action='store_true',
                       help='leave out ' + ', '.join(SLIM_FIELDS) + ' of each survivor, and mark the row')
    a_add.add_argument('--to-store', action='store_true',
                       help='record each new cell in ledger/store_manifest.json and the local store cache, not in git '
                            '(needs `ledger_store.py put` afterwards; git files stay the default)')
    a_add.add_argument('--allow-no-origin', action='store_true',
                       help='archive a record that has no `origin` field (written by an older worker); '
                            'never covers a test run that is not approved')
    sub.add_parser('list', help='list archived cells')
    s = sub.add_parser('summarize', help='write the compact summary of cells that lack one')
    s.add_argument('--check', action='store_true', help='write nothing; exit 1 if one is missing or stale')
    s.add_argument('--archive', default=ARCHIVE)
    for p in (a_add,):
        p.add_argument('--ledger', default=LEDGER)
        p.add_argument('--archive', default=ARCHIVE)
    a = ap.parse_args(argv)
    if a.cmd == 'add':
        return 1 if add(a.files, a.ledger, a.archive, a.slim, a.allow_no_origin, a.to_store) else 0
    if a.cmd == 'summarize':
        return 1 if summarize(a.archive, a.check) else 0
    for p in archive_files():
        r = read_record(p)
        print(f'{cell_name(r["case"], r["t"], r["delta"], r["L"])}  '
              f'{len(r["survivors"]):>8} survivors  {os.path.getsize(p):>12,} bytes')
    return 0


if __name__ == '__main__':
    sys.exit(main())
