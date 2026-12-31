"""Check saved replay_folder.py outputs against the certificate folder they claim to cover.

Usage: python3 check_indep_outputs.py --out OUT_DIR --data DATA_DIR --t 15
           --expect-claims 117 --expect-groups 96 [--expect-certs 436457]
       --outputs-only skips the DATA_DIR checks.

replay_folder.py can report a false pass: a group with no loaded claims skips
coverage, zero groups pass, claims*.jsonl.gz and claim files in other folders
are ignored, and a .jsonl/.jsonl.gz pair is read twice. This script closes those
gaps. It does not check the certificates themselves (the checker core does), and
it imports nothing from the checker.

Prints one line per check, the SHA-256 of every file read, and RESULT: PASS or
FAIL. Exit code 0 only on PASS.
"""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re

# Same pattern as replay_folder.py.
NAME = re.compile(r'_t(\d+)_([AB][01])_L(\d+)_m([0-7])_')

failures = []


def report(name, bad, good):
    """One line per check. `bad` is a list of problems; empty means it passed."""
    if bad:
        failures.append(name)
        more = ' (+%d more)' % (len(bad) - 5) if len(bad) > 5 else ''
        print('FAIL %s: %s%s' % (name, '; '.join(map(str, bad[:5])), more))
    else:
        print('PASS %s: %s' % (name, good))


def read(path):
    """Read once, so the printed hash is of the bytes that were checked."""
    raw = path.read_bytes()
    print('SHA256 %s %s' % (sha256(raw).hexdigest(), path.as_posix()))
    return gzip.decompress(raw) if path.name.endswith('.gz') else raw


def unique(pairs):
    d = dict(pairs)
    if len(d) != len(pairs):
        raise ValueError('duplicate JSON key')
    return d


def rows(path):
    for i, line in enumerate(read(path).splitlines(), 1):
        r = json.loads(line, object_pairs_hook=unique)
        if not isinstance(r, dict):
            raise ValueError('line %d is not an object' % i)
        yield i, r


def check_details(a):
    """Returns {key: detail} and the list of problems found."""
    details, bad = {}, []
    paths = sorted(a.out.glob('detail-*.json'))
    for p in paths:
        try:
            d = json.loads(read(p), object_pairs_hook=unique)
            key = tuple(d['key'])
            if p.name != 'detail-%s-%s-%s-%s.json' % key or key[0] != a.t:
                bad.append('%s: key %s does not match the name or --t' % (p.name, key))
            if d['complete'] is not True:
                bad.append('%s: complete=%r' % (p.name, d['complete']))
            for field in ('failed', 'uncovered'):
                if type(d[field]) is not int or d[field] != 0:
                    bad.append('%s: %s=%r' % (p.name, field, d[field]))
            if d['errors'] != []:
                bad.append('%s: errors not empty' % p.name)
            if type(d['claims']) is not int or d['claims'] < 1:
                bad.append('%s: claims=%r' % (p.name, d['claims']))
            if type(d['checked']) is not int or type(d['files']) is not int:
                raise ValueError('checked/files not integers')
            details[key] = d
        except Exception as exc:
            bad.append('%s: unreadable (%r)' % (p.name, exc))
    report('details', bad, '%d files complete, 0 failed, 0 uncovered, no errors, all with claims'
           % len(paths))
    report('group-count', [] if len(paths) == a.expect_groups == len(details) else
           ['%d detail files (%d usable), expected %d' % (len(paths), len(details), a.expect_groups)],
           '%d groups' % len(paths))
    claims = sum(d['claims'] for d in details.values() if type(d['claims']) is int)
    report('detail-claims', [] if claims == a.expect_claims else
           ['details hold %d claims, expected %d' % (claims, a.expect_claims)], '%d claims' % claims)
    certs = sum(d['checked'] for d in details.values())
    if a.expect_certs is not None:
        report('detail-certs', [] if certs == a.expect_certs else
               ['details checked %d, expected %d' % (certs, a.expect_certs)],
               '%d certificates' % certs)
    else:
        print('INFO details checked %d certificates' % certs)
    return details


def resolve(data):
    """The folder replay_folder.py would use, including its one-subfolder fallback."""
    if any(NAME.search(p.name) for p in data.iterdir()):
        return data
    subs = [d for d in data.rglob('*') if d.is_dir() and any(d.glob('claims*.jsonl'))]
    if len(subs) != 1:
        raise ValueError('expected one folder with claims*.jsonl under %s, found %d' % (data, len(subs)))
    return subs[0]


def check_claims(a, data):
    """Returns claim rows per group."""
    per_group, seen, bad = Counter(), set(), []
    for p in sorted(a.data.rglob('claims*')):
        if p.is_dir():
            continue
        if p.name.endswith('.jsonl.gz'):
            bad.append('compressed claim file %s (ignored by the driver)' % p.as_posix())
        elif p.parent != data:
            bad.append('claim file outside the data folder: %s' % p.as_posix())
    total = 0
    for p in sorted(data.glob('claims*.jsonl')):
        try:
            for i, r in rows(p):
                where = '%s:%d' % (p.name, i)
                if type(r.get('t')) is not int:
                    bad.append('%s: t=%r is not an integer' % (where, r.get('t')))
                    continue
                if r['t'] != a.t:
                    continue
                total += 1
                same = json.dumps(r, sort_keys=True)
                if same in seen:
                    bad.append('%s: duplicate claim row' % where)
                seen.add(same)
                if r.get('type') not in ('claim', 'claim2'):
                    bad.append('%s: type=%r in a claim file' % (where, r.get('type')))
                per_group[r['t'], r['case'], r['L'], r['mask']] += 1
        except Exception as exc:
            bad.append('%s: unreadable (%r)' % (p.name, exc))
    if total != a.expect_claims:
        bad.append('%d claim rows for t=%d, expected %d' % (total, a.t, a.expect_claims))
    report('data-claims', bad, '%d distinct claim rows for t=%d' % (total, a.t))
    return per_group


def inventory(a, data):
    """Returns certificate files per group for --t, after reporting stem clashes."""
    files, stems, other, unmatched = {}, Counter(), [], []
    for p in sorted(data.rglob('*')):
        if p.is_dir() or p.name.startswith('claims'):
            continue
        m = NAME.search(p.name)
        if p.parent != data or not m or not p.name.endswith(('.jsonl', '.jsonl.gz')):
            unmatched.append(p)
            continue
        stems[p.name.removesuffix('.gz')] += 1
        if int(m[1]) != a.t:
            other.append(p)
            continue
        files.setdefault((a.t, m[2], int(m[3]), int(m[4])), []).append(p)
    report('duplicate-stems', ['%s is both .jsonl and .jsonl.gz' % s for s, n in stems.items() if n > 1],
           'none among %d certificate files' % sum(stems.values()))
    for label, paths in (('other-t certificate file', other), ('unmatched file', unmatched)):
        print('INFO %d %ss (not checked)' % (len(paths), label))
        for p in paths:
            print('INFO %s: %s' % (label, p.as_posix()))
    return files


def check_data(a, details):
    data = resolve(a.data)
    print('INFO data folder %s' % data.as_posix())
    claims = check_claims(a, data)
    files = inventory(a, data)

    bad = ['%s has data but no detail file' % (k,) for k in sorted(set(files) | set(claims), key=str)
           if k not in details]
    bad += ['%s has a detail file but no data' % (k,) for k in sorted(details, key=str)
            if k not in files and k not in claims]
    report('data-groups', bad, '%d groups in the data, each with a detail file' % len(details))

    report('group-claims', ['%s: data %d, detail %s' % (k, claims[k], d['claims'])
                            for k, d in sorted(details.items(), key=str) if claims[k] != d['claims']],
           'claim rows match the details in every group')
    report('group-files', ['%s: data %d, detail %s' % (k, len(files.get(k, [])), d['files'])
                           for k, d in sorted(details.items(), key=str)
                           if len(files.get(k, [])) != d['files']],
           'file counts match the details in every group')

    records, bad = Counter(), []
    for key, paths in sorted(files.items()):
        for p in paths:
            try:
                for i, r in rows(p):
                    if r.get('type') in ('leaf', 'leaf2'):
                        records[key] += 1
                    elif r.get('type') != 'split':
                        bad.append('%s:%d: type=%r' % (p.name, i, r.get('type')))
            except Exception as exc:
                bad.append('%s: unreadable (%r)' % (p.name, exc))
    bad += ['%s: data %d, detail %s' % (k, records[k], d['checked'])
            for k, d in sorted(details.items(), key=str) if records[k] != d['checked']]
    total = sum(records.values())
    if a.expect_certs is not None and total != a.expect_certs:
        bad.append('data holds %d certificates, expected %d' % (total, a.expect_certs))
    report('data-certs', bad, '%d certificates (leaf and leaf2), matching every group' % total)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--data', type=Path)
    ap.add_argument('--t', type=int, required=True)
    ap.add_argument('--expect-claims', type=int, required=True)
    ap.add_argument('--expect-groups', type=int, required=True)
    ap.add_argument('--expect-certs', type=int)
    ap.add_argument('--outputs-only', action='store_true')
    a = ap.parse_args(argv)
    if not a.outputs_only and a.data is None:
        ap.error('--data is required without --outputs-only')
    if a.expect_groups < 1 or a.expect_claims < 1:
        ap.error('expected counts must be at least 1')
    failures.clear()
    try:
        details = check_details(a)
        if a.outputs_only:
            print('INFO --outputs-only: the data folder was NOT checked')
        else:
            check_data(a, details)
    except Exception as exc:
        report('run', [repr(exc)], '')
    print('RESULT: %s' % ('FAIL' if failures else 'PASS'))
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
