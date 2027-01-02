#!/usr/bin/env python3
"""Replay the Step 3b diagnostic slices through a sampled program job."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'cluster'), str(ROOT / 'muse-resume' / 'pipeline')]
from enum_q_flags import compiler_env
from job_helpers import DashboardFeed
from q_search import ceiling, RESEARCH_DEFAULTS

SOURCES = {
    'baseline': ('e6ea0a78c0fec76b4847471094e4c500275ee50e',
                 '31f53fe4e9e74dae3f336c349cbf3b0f99f9f381af75754d00c3b925f7b7748f'),
    'candidate': ('a4e2b733088db12c423e58a543bca38125049e8f',
                  '08e492c3b771b396128655688cb0bba68057576231d20d93517ae28f97a4e866'),
    # PR #1085: the candidate plus exact integer entry, inline rounding steps and compile-time per-check timers (built with -DA6C_PROF).
    'prof': ('833b209dc165a3a80bcba54aaa77a10908a4c437',
             'aeadbe6a60e2eee3568f8ac8bad61328358984a6d0b7fbffd73ddf18468076b4'),
}
SLICES = (
    ('startup', ('A', 11, 0, 5), (77, 77, 1, 77, 1, 0)),
    ('a5', ('A', 11, 0, 5), (67, 67, 309, 385, 1, 0)),
    ('a7', ('A', 11, 0, 7), (89, 89, 476, 515, 1, 0)),
    ('b5', ('B', 11, 1, 5), (82, 82, 583, 612, 1, 0)),
)
VARIANTS = ('baseline', 'off', 'on', 'prof')
FLAGS = ('-O3', '-fno-math-errno', '-march=native', '-g')
COUNTERS = re.compile(rb'\b(nodes_total|a6c_\w+)=(\d+)')


def run_slice(exe, variant, cell, ranges, path, profiler=()):
    case, t, delta, length = cell
    bound = ceiling(case, t, delta, length)
    args = [str(exe), *map(str, (t, length, bound.numerator, bound.denominator, *ranges))]
    env = {key: value for key, value in os.environ.items() if not key.startswith(('ENUM_Q_', 'TZX_'))}
    env.update(RESEARCH_DEFAULTS, ENUM_Q_MODE=f'{case}{delta}', ENUM_Q_TRACE='2',
               ENUM_Q_ELBOWROOM_CERT=str(int(variant in ('on', 'prof'))))
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    start = time.monotonic()
    with path.with_suffix('.stdout').open('wb') as stdout, path.with_suffix('.stderr').open('wb') as stderr:
        proc = subprocess.run([*profiler, *args], env=env, stdout=stdout, stderr=stderr, timeout=90)
    wall = time.monotonic() - start
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    err = path.with_suffix('.stderr').read_bytes()
    lines = path.with_suffix('.stdout').read_bytes().splitlines()
    counters = {key.decode(): int(value) for key, value in COUNTERS.findall(err)}
    ok = proc.returncode == 0 and b'RESUME_CURSOR' not in err and 'nodes_total' in counters
    ok &= (counters.get('a6c_mode') == 1) == (variant in ('on', 'prof'))
    row = dict(variant=variant, wall_seconds=wall,
               cpu_seconds=after.ru_utime - before.ru_utime + after.ru_stime - before.ru_stime,
               q_lines=len(lines), counters=counters, ok=ok)
    return row, sorted(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    parser.add_argument('bundle', type=Path, help='Contains hash-verified baseline.c, candidate.c and prof.c')
    a = parser.parse_args()
    a.out = a.out.resolve()
    a.out.mkdir(parents=True, exist_ok=True)
    cells = list(dict.fromkeys(cell for _, cell, _ in SLICES))
    feed = DashboardFeed(out_dir=str(a.out), cells=cells, total_steps=len(cells), sampled=True)
    if not feed.enabled:
        parser.error('run with job.py start --program and --cell-feed yes')
    feed.update(result='building')
    (a.out / 'manifest.json').write_text(json.dumps(dict(sources=SOURCES, flags=FLAGS, slices=SLICES), indent=2) + '\n')
    for label, (_, digest) in SOURCES.items():
        source = a.bundle / f'{label}.c'
        if hashlib.sha256(source.read_bytes()).hexdigest() != digest:
            parser.error(f'unexpected {label} source hash')
        subprocess.run(['gcc', *FLAGS, *(('-DA6C_PROF',) if label == 'prof' else ()),
                        str(source), '-lm', '-o', str(a.out / label)],
                       env=compiler_env(), check=True, timeout=120)

    perf = shutil.which('perf')
    if perf and subprocess.run([perf, 'stat', '-e', 'cpu-clock', '--', 'true'],
                               capture_output=True, timeout=10).returncode != 0:
        perf = None
    all_ok = True
    with (a.out / 'measurements.jsonl').open('w', buffering=1) as measurements:
        for cell in cells:
            feed.start_cell(cell)
            feed.update(now=str(cell))
            start = time.monotonic()
            cell_ok = True
            for name, slice_cell, ranges in SLICES:
                if slice_cell != cell:
                    continue
                outputs = {}
                for variant in VARIANTS:
                    binary = a.out / {'baseline': 'baseline', 'prof': 'prof'}.get(variant, 'candidate')
                    try:
                        row, outputs[variant] = run_slice(binary, variant, cell, ranges,
                                                          a.out / f'{name}-{variant}')
                    except subprocess.TimeoutExpired:
                        row = dict(variant=variant, ok=False, error='90 second timeout')
                    cell_ok &= row['ok']
                    measurements.write(json.dumps(dict(slice=name, **row)) + '\n')
                cell_ok &= len(outputs) == len(VARIANTS) and all(
                    outputs[v] == outputs['baseline'] for v in VARIANTS)
                if perf and name != 'startup' and cell_ok:
                    for variant in ('off', 'on'):
                        profile = a.out / f'{name}-{variant}.perf.data'
                        prefix = [perf, 'record', '-e', 'cpu-clock', '-F', '199', '--call-graph',
                                  'dwarf', '-o', str(profile), '--']
                        try:
                            row, _ = run_slice(a.out / 'candidate', variant, cell, ranges,
                                               a.out / f'{name}-{variant}-profile', prefix)
                            if row['ok']:
                                with (a.out / f'{name}-{variant}-profile.txt').open('w') as report:
                                    subprocess.run([perf, 'report', '--stdio', '--no-children', '-i', str(profile)],
                                                   stdout=report, check=True, timeout=30)
                        except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as error:
                            print(f'profile unavailable for {name}/{variant}: {error}', flush=True)
            feed.finish_cell(cell, ok=cell_ok, extra={'comparison': 'elbowroom slice diagnostic'})
            feed.record_step(time.monotonic() - start, ok=cell_ok)
            all_ok &= cell_ok
    feed.update(result='PASSED' if all_ok else 'FAILED')
    print(f'Fixed-slice answers: {"match" if all_ok else "failed"}; sampled CPU profiles: {bool(perf)}')
    return 0 if all_ok else 3


if __name__ == '__main__':
    sys.exit(main())
