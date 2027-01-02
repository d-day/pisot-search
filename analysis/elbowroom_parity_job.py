#!/usr/bin/env python3
"""Compare switch-off enum_q output with a pinned base, with a sampled dashboard feed."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cluster'))
from job_helpers import DashboardFeed

SOURCE = 'muse-resume/pipeline/enum_q.c'
BASE = 'd57e9ab91a8c9c6611893be3b6e9e835f6970d8e'
# Frozen snapshot of BASE's enum_q.c: program jobs run from a `git archive` export with no
# .git, so the base bytes travel in the commit. Byte-identical to the git blob; the sha256
# below pins them and the driver refuses to compare if they ever differ.
BASELINE_FILE = 'analysis/elbowroom_baseline_d57e9ab9_enum_q.c'
BASELINE_SHA256 = '5a72e32510da9c44c319a4c4bb12d1f925d064088c94636d09abd753b99d5027'


def normalized(data):
    return re.sub(rb' elapsed=\d+', b'', data)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('out')
    ap.add_argument('workers', type=int)
    ap.add_argument('--cases', required=True, help='JSON file of {cell: [case,t,delta,L], mode, args} objects')
    ap.add_argument('--timeout', type=int, default=120)
    ap.add_argument('--feed', default=None)
    a = ap.parse_args()
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    cases = json.loads(Path(a.cases).read_text())
    cells = [tuple(c['cell']) for c in cases]
    if not cases or len(set(cells)) != len(cells):
        ap.error('cases must be nonempty and have distinct cell labels')
    feed = DashboardFeed(out_dir=str(out), run_dir=a.feed, cells=cells, total_steps=len(cells), sampled=True)
    if not feed.enabled:
        ap.error('dashboard feed required; run as a program job or provide --feed')
    feed.update(result='building')
    baseline = (ROOT / BASELINE_FILE).read_bytes()
    if hashlib.sha256(baseline).hexdigest() != BASELINE_SHA256:
        raise SystemExit(f'{BASELINE_FILE} differs from the pinned {BASE[:9]} bytes; refusing to compare')
    current = (ROOT / SOURCE).read_bytes()
    manifest = {'base': BASE, 'source_sha256': [hashlib.sha256(x).hexdigest() for x in (baseline, current)],
                'flags': ['-O3', '-fno-math-errno', '-march=native'], 'cases': cases, 'timeout': a.timeout}
    manifest_path = out / 'manifest.json'
    if manifest_path.exists() and json.loads(manifest_path.read_text()) != manifest:
        raise SystemExit('manifest differs; use a fresh output directory')
    manifest_path.write_text(json.dumps(manifest, indent=2) + '\n')
    binaries = []
    for name, source in [('base', baseline), ('current', current)]:
        src, binary = out / (name + '.c'), out / name
        src.write_bytes(source)
        subprocess.run(['gcc', '-O3', '-fno-math-errno', '-march=native', str(src), '-lm', '-o', str(binary)], check=True)
        binaries.append(binary)
    ok_all = True
    for index, case in enumerate(cases):
        cell = tuple(case['cell'])
        feed.start_cell(cell)
        feed.update(now=str(cell))
        start = time.monotonic()
        env = {k: v for k, v in os.environ.items() if not k.startswith(('ENUM_Q_', 'TZX_'))}
        env['ENUM_Q_MODE'] = case['mode']
        results = []
        try:
            for binary in binaries:
                r = subprocess.run([str(binary), *map(str, case['args'])], env=env, capture_output=True, timeout=a.timeout)
                results.append(r)
            same = all(r.returncode == 0 for r in results) and results[0].stdout == results[1].stdout and normalized(results[0].stderr) == normalized(results[1].stderr)
            for label, r in zip(('base', 'current'), results):
                (out / f'{index}-{label}.stdout').write_bytes(r.stdout)
                (out / f'{index}-{label}.stderr').write_bytes(r.stderr)
        except subprocess.TimeoutExpired:
            same = False
        feed.finish_cell(cell, ok=same, extra={'comparison': 'switch-off', 'base': BASE})
        feed.record_step(time.monotonic() - start, ok=same)
        feed.update(now='')
        ok_all &= same
    feed.update(result='PASSED' if ok_all else 'FAILED')
    return 0 if ok_all else 1


if __name__ == '__main__':
    sys.exit(main())
