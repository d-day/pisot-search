"""Replay a staged certificate folder with the independent checker (ASTRA, PR #710).

Usage: python3 replay_folder.py OUT WORKERS --data DIR --claims-table PATH [--t 15]

It uses the checker core of run.py unchanged (check_group, which drives
coverage_check.Proof). The difference from run.py's item(): the required claim
ranges come from --claims-table, not the claims-t14-8 report, because this
folder was never part of that report. The table is a JSON list of rows
  {"t": 15, "case": "A0", "L": 8, "mask": 0, "range": [57, 239]}
with one row for each root claim (rows for another t are ignored). A group's
root claims in the folder's claims*.jsonl must equal its rows exactly, and be
proved by the folder's certificates. Whether the table itself holds the right
A_1 windows is for its author and reviewer: this script does not check that.

The run is refused (nothing is checked) if a claim or certificate-like file
under DIR would be skipped, a stem is both .jsonl and .jsonl.gz, or the groups
and the table differ. Other files are listed as unmatched_files.

Deletes any old result.json first. Writes progress.log as it goes, one
detail-<group>.json per group and result.json at the end. Exit code: 0 if every
group is complete with no error, 3 otherwise.
"""
import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import time

from coverage_check import record
from numbers_exact import require
from patterns import cell, integer
from run import check_group, save

NAME = re.compile(r'_t(\d+)_([AB][01])_L(\d+)_m([0-7])_')


def digest(path):
    h = sha256()
    with path.open('rb') as f:
        for piece in iter(lambda: f.read(1024 * 1024), b''):
            h.update(piece)
    return h.hexdigest()


def commit():
    try:
        run = subprocess.run(['git', '-C', str(Path(__file__).resolve().parent), 'rev-parse', 'HEAD'],
                             capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return run.stdout.strip() if run.returncode == 0 else None


def scan(root, data, t):
    """Sort every file under root into certificates, claim files, refusals and unmatched."""
    files, claim_files, refused, unmatched = defaultdict(dict), [], [], []
    for p in sorted(root.rglob('*')):
        rel = p.relative_to(root).as_posix()
        if p.is_dir():
            if p.is_symlink():
                refused.append('linked folder is not read: ' + rel)
            continue
        low = p.name.lower()
        top = p.parent == data
        m = NAME.search(p.name)
        if low.startswith('claims') and (p.parent != data or '.jsonl' in low):
            if top and p.name.startswith('claims') and p.name.endswith('.jsonl'):
                claim_files.append(p)
            else:
                refused.append('claim file cannot be read: ' + rel)
        elif m:
            key = (int(m[1]), m[2], int(m[3]), int(m[4]))
            if not top:
                refused.append('certificate-like file outside the data folder top level: ' + rel)
            elif p.name.endswith('.res.json'):
                unmatched.append(rel)   # the search's result summary for this file, not a certificate
            elif not p.name.endswith(('.jsonl', '.jsonl.gz')):
                refused.append('certificate-like file is not .jsonl or .jsonl.gz: ' + rel)
            elif key[0] != t:
                refused.append('certificate file is not t=%d: %s' % (t, rel))
            else:
                if p.name.endswith('.gz') and p.with_suffix('').exists():
                    refused.append('stem is both .jsonl and .jsonl.gz: ' + rel)
                files[key][p.name] = p
        else:
            unmatched.append(rel)
    return files, claim_files, refused, unmatched


def load_claims(paths, t, refused):
    claims = defaultdict(list)
    for path in paths:
        with path.open('rb') as f:
            for i, line in enumerate(f, 1):
                source = f'{path.name}:{i}'
                try:
                    r = record(line)
                    require(type(r.get('t')) is int and r['t'] == t, 'claim t is not %d' % t)
                    claims[cell(r)].append((r, source))
                except (AttributeError, KeyError, TypeError, ValueError) as exc:
                    refused.append(f'bad claim row {source}: {type(exc).__name__}: {exc}')
    return claims


def load_table(raw, t, refused):
    table = defaultdict(list)
    try:
        for r in record(raw):
            a, b = map(integer, r['range'])
            require(a <= b, 'empty range')
            key = cell(r)
            if key[0] == t:
                require((a, b) not in table[key], 'duplicate row')
                table[key].append((a, b))
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        refused.append(f'bad claims table: {type(exc).__name__}: {exc}')
    return {k: sorted(v) for k, v in table.items()}


def failure(key, exc):
    return dict(key=list(key), errors=[f'{type(exc).__name__}: {exc}'], complete=False)


def one(key, files, claims, expected, out):
    try:
        s = check_group(key, files, claims, out, (), expected)
    except Exception as exc:  # a refusal by the checker is a failed group, never a crash
        return failure(key, exc)
    s['complete'] = not s['errors'] and s['failed'] == 0 and s['uncovered'] == 0
    return s


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('out', type=Path)
    ap.add_argument('workers', type=int)
    ap.add_argument('--data', type=Path, required=True)
    ap.add_argument('--claims-table', type=Path, required=True)
    ap.add_argument('--t', type=int, default=15)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / 'result.json').unlink(missing_ok=True)
    started = time.monotonic()
    data = a.data
    refused = []
    if not any(NAME.search(p.name) for p in data.iterdir()):
        subs = [d for d in data.rglob('*') if d.is_dir() and any(d.glob('claims*.jsonl'))]
        if len(subs) == 1:
            data = subs[0]
        elif subs:
            refused.append('expected one folder with claims*.jsonl, found %d' % len(subs))
    files, claim_files, skipped, unmatched = scan(a.data, data, a.t)
    refused += skipped
    inputs = {p.relative_to(a.data).as_posix(): dict(sha256=digest(p), size=p.stat().st_size)
              for p in sorted(a.data.rglob('*')) if p.is_file()}
    claims = load_claims(claim_files, a.t, refused)
    raw = a.claims_table.read_bytes()
    table = load_table(raw, a.t, refused)
    keys = sorted(set(files) | set(claims))
    if not keys:
        refused.append('no groups found for t=%d' % a.t)
    refused += ['group is not in the claims table: %s' % (k,) for k in keys if k not in table]
    refused += ['claims table entry has no group: %s' % (k,) for k in sorted(set(table) - set(keys))]
    results = []
    with (a.out / 'progress.log').open('a', encoding='utf-8') as log:
        log.write('%s groups, %s files, %s claims in %s\n' % (
            len(keys), sum(len(v) for v in files.values()), sum(len(v) for v in claims.values()), data))
        for reason in refused:
            log.write('refused: %s\n' % reason)
        log.flush()
        with ProcessPoolExecutor(max(1, a.workers)) as ex:
            futs = {} if refused else {
                ex.submit(one, k, files.get(k, {}), claims.get(k, []), table[k], a.out): k
                for k in keys}
            for f in as_completed(futs):
                k = futs[f]
                try:
                    s = f.result()
                except Exception as exc:  # for example a killed worker
                    s = failure(k, exc)
                s['key'] = list(k)
                save(a.out / ('detail-%s-%s-%s-%s.json' % k), s)
                results.append(s)
                log.write('%.0fs %d/%d %s checked=%s failed=%s uncovered=%s complete=%s\n' % (
                    time.monotonic() - started, len(results), len(keys), k,
                    s.get('checked'), s.get('failed'), s.get('uncovered'), s.get('complete')))
                if not s['complete']:
                    log.write('errors %s: %s\n' % (k, s['errors'][:5]))
                log.flush()
    bad = sorted((r for r in results if not r.get('complete')), key=lambda r: r['key'])
    total = dict(
        complete=not refused and not bad and bool(results), groups=len(results),
        bad_groups=[r['key'] for r in bad],
        certificates=sum(r.get('checked', 0) for r in results),
        failed=sum(r.get('failed', 0) for r in results),
        claims=sum(r.get('claims', 0) for r in results),
        uncovered=sum(r.get('uncovered', 0) for r in results),
        data=str(data), seconds=round(time.monotonic() - started, 1))
    save(a.out / 'result.json', dict(
        total, refused=refused,
        group_errors=[dict(key=r['key'], errors=r['errors'][:5]) for r in bad],
        unmatched_files=unmatched, inputs=inputs,
        claims_table=dict(path=str(a.claims_table), sha256=sha256(raw).hexdigest()),
        git_commit=commit(),
        arguments=dict(out=str(a.out), workers=a.workers, data=str(a.data),
                       claims_table=str(a.claims_table), t=a.t)))
    print(json.dumps(dict(total, refused=refused[:20])), flush=True)
    return 0 if total['complete'] else 3


if __name__ == '__main__':
    raise SystemExit(main())
