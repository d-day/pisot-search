#!/usr/bin/env python3
"""Compare two checker runs survivor by survivor: the reference walk first, the fast walk second.

  python analysis/astra/compare_walk_runs.py REF FAST [--json]

REF and FAST are run folders that hold survivors.jsonl (as job.py wait copies them, for example
~/pisot-test-runs/<run>/<node>/) or survivors.jsonl files. Lines are keyed by (case, t, delta, L, Q);
the first line of a key counts and later ones are counted as duplicates. Reported:

  only_in_ref / only_in_fast  keys in one run only
  differences                 per key, every field of FIELDS whose values differ
  fast_not_fast / fallbacks   FAST lines whose walk.engine is not 'fast', or with walk.fallbacks > 0
  speed                       sums of stage_sec.walk and sec, the ratio REF/FAST overall and per cell,
                              and the median and 95th percentile of the per-survivor walk ratio

walk_trace is compared whole: cap, return values, complete, number of candidates and the hash of the
candidate list in order (analysis/astra/walk_trace.py). Exit code 0 only when nothing differs: no key in
one run only, no field difference, every FAST line on the fast walk with no fallback. Speed never fails it.
"""
import argparse
import collections
import json
import os
import sys

FIELDS = ('status', 'method', 'bb_nodes', 'leaves', 'prefixes', 'pisot_solutions', 'walk_trace')


def survivors_path(path):
    return os.path.join(path, 'survivors.jsonl') if os.path.isdir(path) else path


def key_of(r):
    return (r['case'], r['t'], r['delta'], r['L'], tuple(int(c) for c in r['Q']))


def load(path):
    """({key: first line}, duplicate count)."""
    lines, dup = {}, 0
    with open(survivors_path(path)) as f:
        for raw in f:
            if not raw.strip():
                continue
            r = json.loads(raw)
            k = key_of(r)
            if k in lines:
                dup += 1
            else:
                lines[k] = r
    return lines, dup


def _quantile(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * (len(xs) - 1) + 0.5))] if xs else None


def _ratio(a, b):
    return round(a / b, 3) if b else None


def walk_sec(r):
    return (r.get('stage_sec') or {}).get('walk', 0.0)


def compare(ref_path, fast_path):
    ref, ref_dup = load(ref_path)
    fast, fast_dup = load(fast_path)
    both = sorted(set(ref) & set(fast))
    diffs = []
    for k in both:
        changed = {f: [ref[k].get(f), fast[k].get(f)] for f in FIELDS if ref[k].get(f) != fast[k].get(f)}
        if changed:
            diffs.append({'key': list(k[:4]) + [list(k[4])], 'fields': changed})
    not_fast = [list(k[:4]) for k in sorted(fast) if (fast[k].get('walk') or {}).get('engine') != 'fast']
    fallbacks = [list(k[:4]) for k in sorted(fast) if (fast[k].get('walk') or {}).get('fallbacks', 0) > 0]
    cells = collections.defaultdict(lambda: [0.0, 0.0])
    per = []
    for k in both:
        a, b = walk_sec(ref[k]), walk_sec(fast[k])
        cells['%s%d.%d.%d' % k[:4]][0] += a
        cells['%s%d.%d.%d' % k[:4]][1] += b
        if a > 0 and b > 0:
            per.append(a / b)
    wr, wf = sum(walk_sec(ref[k]) for k in both), sum(walk_sec(fast[k]) for k in both)
    sr, sf = sum(ref[k].get('sec', 0.0) for k in both), sum(fast[k].get('sec', 0.0) for k in both)
    report = {
        'ref': survivors_path(ref_path), 'fast': survivors_path(fast_path),
        'compared': len(both), 'duplicates': [ref_dup, fast_dup],
        'only_in_ref': [list(k[:4]) + [list(k[4])] for k in sorted(set(ref) - set(fast))],
        'only_in_fast': [list(k[:4]) + [list(k[4])] for k in sorted(set(fast) - set(ref))],
        'differences': diffs, 'fast_not_fast': not_fast, 'fallbacks': fallbacks,
        'speed': {'walk_sec': [round(wr, 3), round(wf, 3)], 'walk_ratio': _ratio(wr, wf),
                  'sec': [round(sr, 3), round(sf, 3)], 'sec_ratio': _ratio(sr, sf),
                  'per_survivor_walk_ratio': {'n': len(per), 'median': _r(_quantile(per, 0.5)),
                                              'p95': _r(_quantile(per, 0.95))},
                  'cells': {c: {'walk_sec': [round(a, 3), round(b, 3)], 'ratio': _ratio(a, b)}
                            for c, (a, b) in sorted(cells.items())}},
    }
    report['ok'] = not (report['only_in_ref'] or report['only_in_fast'] or diffs or not_fast or fallbacks)
    return report


def _r(x):
    return round(x, 3) if x is not None else None


def summary(rep):
    s = rep['speed']
    out = [f"compared {rep['compared']} survivors: {rep['ref']} vs {rep['fast']}",
           f"only in ref {len(rep['only_in_ref'])}, only in fast {len(rep['only_in_fast'])}, "
           f"duplicates {rep['duplicates']}",
           f"differences {len(rep['differences'])}, not on the fast walk {len(rep['fast_not_fast'])}, "
           f"with fallbacks {len(rep['fallbacks'])}"]
    for d in rep['differences'][:20]:
        out.append(f"  DIFF {d['key'][:4]} {sorted(d['fields'])}")
    out.append(f"walk seconds {s['walk_sec'][0]} vs {s['walk_sec'][1]} (ratio {s['walk_ratio']}); "
               f"all seconds {s['sec'][0]} vs {s['sec'][1]} (ratio {s['sec_ratio']})")
    p = s['per_survivor_walk_ratio']
    out.append(f"per survivor walk ratio: median {p['median']}, p95 {p['p95']} over {p['n']}")
    for c, v in s['cells'].items():
        out.append(f"  {c}: walk {v['walk_sec'][0]} vs {v['walk_sec'][1]}, ratio {v['ratio']}")
    out.append('SAME' if rep['ok'] else 'DIFFERENT')
    return '\n'.join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('ref')
    ap.add_argument('fast')
    ap.add_argument('--json', action='store_true', help='print the whole report as JSON')
    a = ap.parse_args(argv)
    rep = compare(a.ref, a.fast)
    print(json.dumps(rep, indent=1) if a.json else summary(rep))
    return 0 if rep['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
