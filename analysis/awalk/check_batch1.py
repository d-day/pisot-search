#!/usr/bin/env python3
"""Check the C walk (astra_walk.h via aw_driver) against ASTRA's batch-1 sample.

    python3 check_batch1.py B1DIR DRIVER BANKDIR [--depth 6] [--cap 48] [--per-task N] [--ref-cap 4096]

B1DIR is an extracted ASTRA-batch1.zip (pack.zip + independent.py).  BANKDIR holds
tables made by awalk_tables.py named t{t}_{mode}_L{L}.awk.  For each task it runs the
C walk on the depth-d records, reports the exclusion rate on the uniform sample, and
re-checks every C exclusion with the reference verify_one (both cube states, every
required mode).  Exit 1 if the C walk excludes a prefix the reference retains.
"""
import argparse, json, os, random, subprocess, sys, zipfile
ap = argparse.ArgumentParser()
ap.add_argument('b1'); ap.add_argument('driver'); ap.add_argument('banks')
ap.add_argument('--depth', type=int, default=6); ap.add_argument('--cap', type=int, default=48)
ap.add_argument('--per-task', type=int, default=3000); ap.add_argument('--ref-cap', type=int, default=4096)
ap.add_argument('--seed', type=int, default=1)
a = ap.parse_args()
sys.path.insert(0, a.b1)
os.chdir(a.b1)
from independent import verify_one
z = zipfile.ZipFile('pack.zip')
bad = 0
for s in json.loads(z.read('summary.json')):
    name, t, m, L = s['task'], s['t'], s['mode'], s['L']
    recs = [json.loads(l) for l in z.open(name + '.jsonl')]
    recs = [r for r in recs if r['depth'] == a.depth and r['sample'] in ('uniform', 'all')]
    random.Random(a.seed).shuffle(recs)
    recs = recs[:a.per_task]
    if not recs:
        print(name, 'no records at depth', a.depth); continue
    inp = ''.join(f"{len(r['A'])-1} {' '.join(map(str, r['A']))}\n" for r in recs)
    out = subprocess.run([a.driver, os.path.join(a.banks, f't{t}_{m}_L{L}.awk'), str(a.cap)],
                         input=inp, capture_output=True, text=True, check=True).stdout.split()
    assert len(out) == len(recs)
    cut = [r for r, o in zip(recs, out) if o == '1']
    disagree = 0
    for r in cut:
        A = tuple(r['A'])
        for b in (('A1', 'B0') if m == 'A1B0' else (m,)):
            if not all(verify_one(t, b, A, f, a.ref_cap) for f in (0, 1)):
                disagree += 1; print('  C excludes, reference retains:', name, b, A); break
    bad += disagree
    print(f"{name}: depth {a.depth} records {len(recs)}  C walk{a.cap} excludes {len(cut)} "
          f"({100*len(cut)/len(recs):.2f}%)  reference disagrees on {disagree}", flush=True)
sys.exit(1 if bad else 0)
