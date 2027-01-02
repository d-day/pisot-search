#!/usr/bin/env python3
"""Run ten matched AB/BA blocks per sampled cell through the program-job feed.

Cases are JSON objects with cell [case,t,delta,L], mode, and enum_q args.
A uses the standard research defaults; B adds elbowroom margins. Both use the
same staged source, binary, arguments and environment. This is research only.
"""
import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'cluster'), str(ROOT / 'muse-resume/pipeline')]
from job_helpers import DashboardFeed
import enum_q_flags
import q_search

FLAGS = '-O3 -fno-math-errno -march=native'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def schedule():
    return [(block, leg) for block in range(10)
            for leg in (('A', 'B') if block % 2 == 0 else ('B', 'A'))]


def run_leg(binary, case, leg, timeout, out, index, block, env_base):
    env = dict(env_base, ENUM_Q_MODE=case['mode'])
    env['ENUM_Q_ELBOWROOM_MARGINS'] = '1' if leg == 'B' else '0'
    args = [str(binary), *map(str, case['args'])]
    start = time.monotonic()
    try:
        proc = subprocess.run(args, env=env, capture_output=True, timeout=timeout)
        stdout, stderr, rc, status = proc.stdout, proc.stderr, proc.returncode, 'completed'
        if any(line.startswith(b'RESUME_CURSOR') for line in stderr.splitlines()):
            status = 'incomplete'
    except subprocess.TimeoutExpired as exc:
        stdout, stderr, rc, status = exc.stdout or b'', exc.stderr or b'', None, 'timeout'
    except OSError as exc:
        stdout, stderr, rc, status = b'', str(exc).encode(), None, 'launch_error'
    elapsed = time.monotonic() - start
    prefix = out / f'{index}-{block:02d}-{leg}'
    prefix.with_suffix('.stdout').write_bytes(stdout)
    prefix.with_suffix('.stderr').write_bytes(stderr)
    return dict(block=block, leg=leg, args=args[1:], env={k: v for k, v in env.items() if k.startswith(('ENUM_Q_', 'TZX_'))},
                seconds=elapsed, status=status, returncode=rc, ok=status == 'completed' and rc == 0,
                stdout_sha256=digest(stdout), stderr_sha256=digest(stderr))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('out')
    ap.add_argument('workers', type=int)
    ap.add_argument('--cases', required=True)
    ap.add_argument('--timeout', type=float, default=120)
    ap.add_argument('--cflags', default=FLAGS)
    ap.add_argument('--feed')
    a = ap.parse_args(argv)
    if a.workers != 1 or a.timeout <= 0:
        ap.error('AB/BA requires one worker and a positive timeout')
    cases = json.loads(Path(a.cases).read_text())
    cells = [tuple(c['cell']) for c in cases]
    if not cases or len(set(cells)) != len(cells) or any(len(c) != 4 for c in cells):
        ap.error('cases must have distinct four-part cells')
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    feed = DashboardFeed(out_dir=str(out), run_dir=a.feed, cells=cells, total_steps=len(cells), sampled=True)
    if not feed.enabled:
        ap.error('dashboard feed required')
    if (out / 'manifest.json').exists():
        raise SystemExit('output already used; choose a fresh directory')
    feed.update(result='building')
    source = (ROOT / 'muse-resume/pipeline/enum_q.c').read_bytes()
    src, binary = out / 'enum_q.c', out / 'enum_q'
    src.write_bytes(source)
    words = enum_q_flags.compiler_words(a.cflags)
    compiler_env = enum_q_flags.compiler_env()
    compiler = subprocess.run(['gcc', '--version'], capture_output=True, text=True, check=True, env=compiler_env).stdout.splitlines()[0]
    subprocess.run(['gcc', *words, '-o', str(binary), str(src), '-lm'], check=True, env=compiler_env)
    env_base = {k: os.environ[k] for k in ('PATH', 'LANG', 'LC_ALL', 'TZ') if k in os.environ}
    env_base.update(q_search.RESEARCH_DEFAULTS)
    compiler_path = Path(shutil.which('gcc', path=compiler_env.get('PATH'))).resolve()
    manifest = dict(compiler_path=str(compiler_path), compiler_sha256=digest(compiler_path.read_bytes()),
                    q_search_sha256=digest((ROOT / 'muse-resume/pipeline/q_search.py').read_bytes()),
                    source_sha256=digest(source), binary_sha256=digest(binary.read_bytes()), compiler=compiler,
                    flags=words, cases=cases, cases_sha256=digest(Path(a.cases).read_bytes()),
                    timeout=a.timeout, workers=a.workers, schedule=schedule(),
                    base_environment=env_base,
                    harness_sha256=digest(Path(__file__).read_bytes()))
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    ok_all = True
    with (out / 'legs.jsonl').open('w') as records:
        for index, case in enumerate(cases):
            cell = tuple(case['cell'])
            feed.start_cell(cell)
            feed.update(now=str(cell))
            start = time.monotonic()
            legs = []
            for block, leg in schedule():
                result = run_leg(binary, case, leg, a.timeout, out, index, block, env_base)
                result['cell'] = list(cell)
                records.write(json.dumps(result, sort_keys=True) + '\n')
                records.flush()
                legs.append(result)
                feed.update(now=f'{cell} block {block + 1} {leg}', now_sec=time.monotonic() - start)
            ok = len(legs) == 20 and all(r['ok'] for r in legs)
            feed.finish_cell(cell, ok=ok, extra={'blocks': 10, 'legs': len(legs),
                             'failed_legs': sum(not r['ok'] for r in legs)})
            feed.record_step(time.monotonic() - start, ok=ok)
            ok_all &= ok
    feed.update(result='PASSED' if ok_all else 'FAILED')
    return 0 if ok_all else 1


if __name__ == '__main__':
    sys.exit(main())
