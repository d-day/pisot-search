#!/usr/bin/env python3
"""Record which squares the unmerged certificate-sweep branches target.

    python3 analysis/exclusion_library/snapshot_sweeps.py

The sweep stages live on branches that are never merged (`runs/sweep-*`), so their shard files
are not on `main`.  This reads each shard file from `origin/<branch>` and writes the squares it
names, the branch tip and the file's sha256 to `sweep_snapshot.json`, which is committed.
`build_library.py` reads only that file, so the library does not depend on the branches staying.
Rerun it when a branch moves; the commit shows what changed.  Needs git and a fetched `origin`.
"""
import collections
import hashlib
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..'))
OUT = os.path.join(HERE, 'sweep_snapshot.json')
DATA = 'rust/certsearch/data/'

STAGES = [
    # id, branch, file-name prefix of its shard files (the number of shards can change when a branch is re-cut)
    ('stage1a', 'runs/sweep-stage1a', 'sweep_stage1a'),
    ('stage1b', 'runs/sweep-stage1b', 'sweep_stage1b'),
    ('stage2', 'runs/sweep-stage2', 'sweep_stage2'),
]


def git(*args):
    return subprocess.check_output(['git', '-C', REPO, *args])


def shard_files(branch, prefix):
    names = git('ls-tree', '--name-only', f'origin/{branch}', DATA).decode().split()
    found = sorted(n[len(DATA):] for n in names if re.fullmatch(re.escape(DATA + prefix) + r'(_\d+)?\.json', n))
    if not found:
        raise SystemExit(f'no shard files named {prefix}*.json on origin/{branch}')
    return found


def main():
    out = {'about': 'Squares named by the shard files of the unmerged sweep branches. '
                    'Written by snapshot_sweeps.py; do not edit by hand.', 'stages': {}}
    for stage, branch, prefix in STAGES:
        files = shard_files(branch, prefix)
        tip = git('rev-parse', f'origin/{branch}').decode().strip()
        squares = collections.defaultdict(collections.Counter)
        hashes = {}
        for name in files:
            raw = git('show', f'origin/{branch}:{DATA}{name}')
            hashes[name] = hashlib.sha256(raw).hexdigest()
            for cell in json.loads(raw)['cells']:
                squares[f"{cell['t']}|{cell['case']}|{cell['L']}"][cell['level']] += 1
        out['stages'][stage] = {
            'branch': branch, 'tip': tip, 'files': hashes,
            'squares': {k: dict(v) for k, v in sorted(squares.items(),
                        key=lambda kv: (int(kv[0].split('|')[0]), kv[0].split('|')[1], int(kv[0].split('|')[2])))},
        }
        print(stage, branch, tip[:7], len(squares), 'squares')
    with open(OUT, 'w', encoding='utf8', newline='\n') as f:
        json.dump(out, f, indent=1)
        f.write('\n')
    print('wrote', os.path.relpath(OUT, REPO))


if __name__ == '__main__':
    sys.exit(main())
