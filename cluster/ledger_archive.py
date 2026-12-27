#!/usr/bin/env python3
"""Ledger records kept beside the results ledger, one gzip file per cell.

The results ledger muse-resume/pipeline/q_search_results.jsonl is one file, and
GitHub refuses files over 100 MB. Some t=13 cell records are tens of MB each,
so cells that do not fit go here instead:

  muse-resume/pipeline/ledger/t<t>/<case>_<t>_d<delta>_L<L>.json.gz

Each file is gzip of exactly one ledger line (json.dumps of the record, then a
newline), the same record a node writes to S3 queue done/<cell>.json. The
committed ledger is q_search_results.jsonl plus every file here. A cell is in
one place only, and archived files are never changed or removed
(checks/check_results.py enforces both).

  python3 cluster/ledger_archive.py add done/*.json   # archive S3 done records
  python3 cluster/ledger_archive.py add --slim big.json   # leave A_coeffs_asc out
  python3 cluster/ledger_archive.py list
"""
import argparse
import glob
import gzip
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(REPO, 'muse-resume', 'pipeline', 'q_search_results.jsonl')
ARCHIVE = os.path.join(REPO, 'muse-resume', 'pipeline', 'ledger')
REQUIRED = ('case', 't', 'delta', 'L', 'survivors')
# Fields of each survivor that --slim leaves out because Q gives them again. A_coeffs_asc is
# 30 numbers beside Q's 15 and is half of a large cell's compressed size. The row says which
# fields it lacks (`"slim"`), and checks/check_survivors.py accepts that mark and nothing else.
SLIM_FIELDS = ('A_coeffs_asc',)


def cell_name(case, t, delta, L):
    return f'{case}_{t}_d{delta}_L{L}'


def archive_path(key, archive=ARCHIVE):
    case, t, delta, L = key
    return os.path.join(archive, f't{t}', cell_name(*key) + '.json.gz')


def archive_files(archive=ARCHIVE):
    return sorted(glob.glob(os.path.join(archive, 't*', '*.json.gz')))


def read_text(path):
    """The one ledger line stored in an archive file, without its newline."""
    with gzip.open(path, 'rt', encoding='utf-8', newline='') as f:
        text = f.read()
    return text[:-1] if text.endswith('\n') else text


def read_record(path):
    return json.loads(read_text(path))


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


def add(paths, ledger=LEDGER, archive=ARCHIVE, slim=False):
    """Archive done records not already committed. Returns the number of problems.
    With slim=True each record is archived through slim_record."""
    in_ledger = ledger_keys(ledger)
    problems = 0
    for p in paths:
        with open(p, encoding='utf-8') as f:
            r = json.load(f)
        if not isinstance(r, dict) or any(k not in r for k in REQUIRED):
            print(f'{p}: not a ledger record'); problems += 1
            continue
        if slim:
            r = slim_record(r)
        key = (r['case'], r['t'], r['delta'], r['L'])
        name = cell_name(*key)
        if key in in_ledger:
            print(f'{name}: already in {os.path.basename(ledger)}, skipped')
            continue
        out = archive_path(key, archive)
        if os.path.exists(out):
            if read_record(out) == r:
                print(f'{name}: already archived')
            else:
                print(f'{name}: archived copy differs from {p}; archived records never change')
                problems += 1
            continue
        os.makedirs(os.path.dirname(out), exist_ok=True)
        tmp = out + '.tmp'
        with open(tmp, 'wb') as f:
            f.write(encode(r))
        os.replace(tmp, out)
        print(f'{name}: archived, {len(r["survivors"])} survivors, '
              f'{os.path.getsize(out):,} bytes')
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    a_add = sub.add_parser('add', help='archive S3 done records (cell JSON files)')
    a_add.add_argument('files', nargs='+')
    a_add.add_argument('--slim', action='store_true',
                       help='leave out ' + ', '.join(SLIM_FIELDS) + ' of each survivor, and mark the row')
    sub.add_parser('list', help='list archived cells')
    for p in (a_add,):
        p.add_argument('--ledger', default=LEDGER)
        p.add_argument('--archive', default=ARCHIVE)
    a = ap.parse_args(argv)
    if a.cmd == 'add':
        return 1 if add(a.files, a.ledger, a.archive, a.slim) else 0
    for p in archive_files():
        r = read_record(p)
        print(f'{cell_name(r["case"], r["t"], r["delta"], r["L"])}  '
              f'{len(r["survivors"]):>8} survivors  {os.path.getsize(p):>12,} bytes')
    return 0


if __name__ == '__main__':
    sys.exit(main())
