"""Replay a staged certificate folder with the independent checker (ASTRA, PR #710).

Usage: python3 replay_folder.py OUT WORKERS --data DIR [--t 15]

It uses the checker core of run.py unchanged (check_group, which drives
coverage_check.Proof). The only difference from run.py's item(): the expected
claim ranges are the folder's own claims*.jsonl, not the claims-t14-8 report,
because this folder was never part of that report. So this run checks that
every claim in the folder is proved by the folder's certificates; it does not
check that the claims cover any A_1 window.

Writes progress.log as it goes, one detail-<group>.json per group and
result.json at the end. Exit code: 0 if every group is complete with no
error, 3 otherwise.
"""
import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
from pathlib import Path
import re
import time

from coverage_check import record
from patterns import cell
from run import check_group, save

NAME = re.compile(r'_t(\d+)_([AB][01])_L(\d+)_m([0-7])_')


def groups(data, t):
    files = defaultdict(dict)
    for p in sorted(data.iterdir()):
        m = NAME.search(p.name)
        if m and p.name.endswith(('.jsonl', '.jsonl.gz')) and not p.name.startswith('claims'):
            key = (int(m[1]), m[2], int(m[3]), int(m[4]))
            if key[0] == t:
                files[key][p.name] = p
    claims = defaultdict(list)
    for path in sorted(data.glob('claims*.jsonl')):
        with path.open('rb') as f:
            for i, line in enumerate(f, 1):
                r = record(line)
                if r.get('t') == t:
                    claims[cell(r)].append((r, f'{path.name}:{i}'))
    return files, claims


def one(key, files, claims, out):
    expected = sorted(tuple(r['range']) for r, _ in claims if r['type'] == 'claim')
    try:
        s = check_group(key, files, claims, out, (), expected, not claims)
    except Exception as exc:  # a refusal by the checker is a failed group, never a crash
        return dict(key=list(key), errors=[str(exc)], complete=False)
    s['complete'] = not s['errors'] and s['failed'] == 0 and s['uncovered'] == 0
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out', type=Path)
    ap.add_argument('workers', type=int)
    ap.add_argument('--data', type=Path, required=True)
    ap.add_argument('--t', type=int, default=15)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    data = a.data
    if not any(NAME.search(p.name) for p in data.iterdir()):
        subs = [d for d in data.rglob('*') if d.is_dir() and any(d.glob('claims*.jsonl'))]
        if len(subs) != 1:
            raise SystemExit('expected one folder with claims*.jsonl under %s, found %d' % (data, len(subs)))
        data = subs[0]
    started = time.monotonic()
    files, claims = groups(data, a.t)
    keys = sorted(set(files) | set(claims))
    log = (a.out / 'progress.log').open('a', encoding='utf-8')
    log.write('%s groups, %s files, %s claims in %s\n' % (
        len(keys), sum(len(v) for v in files.values()), sum(len(v) for v in claims.values()), data))
    log.flush()
    results = []
    with ProcessPoolExecutor(max(1, a.workers)) as ex:
        futs = {ex.submit(one, k, files.get(k, {}), claims.get(k, []), a.out): k for k in keys}
        for f in as_completed(futs):
            k = futs[f]
            s = f.result()
            s['key'] = list(k)
            save(a.out / ('detail-%s-%s-%s-%s.json' % k), s)
            results.append(s)
            log.write('%.0fs %d/%d %s checked=%s failed=%s uncovered=%s complete=%s\n' % (
                time.monotonic() - started, len(results), len(keys), k,
                s.get('checked'), s.get('failed'), s.get('uncovered'), s.get('complete')))
            log.flush()
    bad = [r['key'] for r in results if not r.get('complete')]
    total = dict(
        complete=not bad, groups=len(results), bad_groups=bad,
        certificates=sum(r.get('checked', 0) for r in results),
        failed=sum(r.get('failed', 0) for r in results),
        claims=sum(r.get('claims', 0) for r in results),
        uncovered=sum(r.get('uncovered', 0) for r in results),
        data=str(data), seconds=round(time.monotonic() - started, 1))
    save(a.out / 'result.json', total)
    print(json.dumps(total), flush=True)
    return 0 if total['complete'] else 3


if __name__ == '__main__':
    raise SystemExit(main())
