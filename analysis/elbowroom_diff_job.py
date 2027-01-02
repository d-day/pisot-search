#!/usr/bin/env python3
"""Dashboard M5 switch-off parity; matched-prefix observations have no proof verdict.

Program exports must include the staged main source and cases file. For --reference
main, pass its full commit id and SHA-256 explicitly; no Git access is needed on
 the node. Each case contains cell, mode and args as in elbowroom_parity_job.py.
"""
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
try:
    from analysis.elbowroom_parity_job import BASE, BASE_FILE, BASE_SHA256, SOURCE, normalized
except ModuleNotFoundError:
    from elbowroom_parity_job import BASE, BASE_FILE, BASE_SHA256, SOURCE, normalized

FLAGS = ['-O3', '-fno-math-errno', '-march=native']


def sha(data):
    return hashlib.sha256(data).hexdigest()


def reference_bytes(kind, path=None, commit=None, digest=None):
    if kind == 'base':
        if path or commit or digest:
            raise ValueError('base reference is already pinned; do not supply main options')
        path, commit, digest = BASE_FILE, BASE, BASE_SHA256
    elif not (path and commit and digest and re.fullmatch(r'[0-9a-f]{40}', commit)
              and re.fullmatch(r'[0-9a-f]{64}', digest)):
        raise ValueError('main requires staged source, full commit and SHA-256')
    data = Path(path).read_bytes()
    if sha(data) != digest:
        raise ValueError('reference source SHA-256 mismatch')
    return data, {'kind': kind, 'commit': commit, 'sha256': digest}


def run_one(binary, args, env, timeout):
    try:
        r = subprocess.run([str(binary), *map(str, args)], env=env, capture_output=True, timeout=timeout)
        status = 'error' if r.returncode else ('timeout' if re.search(rb'(?m)^RESUME_CURSOR(?:\s|$)', r.stderr) else 'complete')
        return {'status': status, 'returncode': r.returncode,
                'stdout': r.stdout, 'stderr': r.stderr}
    except subprocess.TimeoutExpired as e:
        return {'status': 'timeout', 'returncode': None, 'stdout': e.stdout or b'', 'stderr': e.stderr or b''}
    except OSError as e:
        return {'status': 'error', 'returncode': None, 'stdout': b'', 'stderr': str(e).encode()}


def classify(a, b):
    if a['status'] != 'complete' or b['status'] != 'complete':
        return 'undecided'
    if a['stdout'] != b['stdout'] or normalized(a['stderr']) != normalized(b['stderr']):
        return 'different'
    return 'match'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('out')
    ap.add_argument('workers', type=int, help='program job worker allocation (runs serially)')
    ap.add_argument('--mode', choices=['m5'], required=True)
    ap.add_argument('--cases', required=True)
    ap.add_argument('--reference', choices=['base', 'main'], required=True)
    ap.add_argument('--main-source')
    ap.add_argument('--main-commit')
    ap.add_argument('--main-sha256')
    ap.add_argument('--timeout', type=int, default=120)
    ap.add_argument('--feed')
    a = ap.parse_args(argv)
    if a.timeout <= 0 or a.workers < 1:
        ap.error('timeout and workers must be positive')
    try:
        baseline, ref = reference_bytes(a.reference, a.main_source, a.main_commit, a.main_sha256)
        cases = json.loads(Path(a.cases).read_text())
        cells = [tuple(c['cell']) for c in cases]
        if not cells or any(len(c) != 4 for c in cells) or len(set(cells)) != len(cells):
            raise ValueError('cases must have distinct four-element cell labels')
        for case in cases:
            if not isinstance(case['mode'], str) or not isinstance(case['args'], list):
                raise ValueError('each case needs mode and args')
    except (OSError, ValueError, KeyError, TypeError) as exc:
        ap.error(str(exc))
    current = (ROOT / SOURCE).read_bytes()
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    manifest = {'mode': 'm5', 'reference': ref, 'current_sha256': sha(current), 'flags': FLAGS,
                'cases': cases, 'timeout': a.timeout, 'environment': 'ENUM_Q_* and TZX_* cleared; ENUM_Q_MODE set per case'}
    manifest_path = out / 'manifest.json'
    if manifest_path.exists() and json.loads(manifest_path.read_text()) != manifest:
        ap.error('manifest differs; use a fresh output directory')
    manifest_path.write_text(json.dumps(manifest, indent=2) + '\n')
    feed = DashboardFeed(out_dir=str(out), run_dir=a.feed, cells=cells, total_steps=len(cells), sampled=True)
    if not feed.enabled:
        ap.error('dashboard feed required; run as a program job or provide --feed')
    feed.update(result='building')
    binaries = []
    for name, source in [('reference', baseline), ('current', current)]:
        src, binary = out / (name + '.c'), out / name
        src.write_bytes(source)
        try:
            kept = ('PATH', 'HOME', 'TMPDIR', 'LANG', 'LC_ALL', 'LC_CTYPE', 'LC_MESSAGES', 'SOURCE_DATE_EPOCH', 'TERM')
            build = subprocess.run(['gcc', *FLAGS, str(src), '-lm', '-o', str(binary)], capture_output=True,
                                   env={k: os.environ[k] for k in kept if k in os.environ})
        except OSError as exc:
            (out / (name + '.build.stderr')).write_text(str(exc))
            feed.update(result='FAILED')
            return 1
        (out / (name + '.build.stdout')).write_bytes(build.stdout)
        (out / (name + '.build.stderr')).write_bytes(build.stderr)
        if build.returncode:
            feed.update(result='FAILED')
            return 1
        binaries.append(binary)
    all_match = True
    for index, case in enumerate(cases):
        cell = tuple(case['cell'])
        feed.start_cell(cell)
        feed.update(now=str(cell))
        start = time.monotonic()
        env = {k: v for k, v in os.environ.items() if not k.startswith(('ENUM_Q_', 'TZX_'))}
        env['ENUM_Q_MODE'] = case['mode']
        results = [run_one(binary, case['args'], env, a.timeout) for binary in binaries]
        for label, result in zip(('reference', 'current'), results):
            for stream in ('stdout', 'stderr'):
                (out / f'{index}-{label}.{stream}').write_bytes(result[stream])
        verdict = classify(*results)
        record = {'cell': cell, 'classification': verdict,
                  'runs': [{k: r[k] for k in ('status', 'returncode')} for r in results]}
        (out / f'{index}-comparison.json').write_text(json.dumps(record, indent=2) + '\n')
        ok = verdict == 'match'
        feed.finish_cell(cell, ok=ok, extra={'comparison': 'm5', 'classification': verdict, 'reference': ref})
        feed.record_step(time.monotonic() - start, ok=ok)
        feed.update(now='')
        all_match &= ok
    feed.update(result='PASSED' if all_match else 'FAILED')
    return 0 if all_match else 1


if __name__ == '__main__':
    sys.exit(main())
