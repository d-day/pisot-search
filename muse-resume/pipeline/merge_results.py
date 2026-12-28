#!/usr/bin/env python3
"""Safely merge two or more q_search_results.jsonl files from sharded machines.

Deduplicates by (case, t, delta, L), verifies any overlapping keys agree on
survivors, keeps the strongest answer on record for each survivor whatever the file
order (evidence.py: FOUND, then an unresolved direct test, then EMPTY, then undecided;
the first two block certification, so a conflict stays visible), sorts cleanly by (t, L, case, delta), and writes atomically.

Usage:
  python3 merge_results.py -o q_search_results.jsonl laptop_results.jsonl muse_results.jsonl
"""
import argparse, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import evidence  # noqa: E402


def merge_jsonl(input_paths, output_path):
    rows = {}
    total_read = 0
    overlaps = 0
    replaced = 0
    for path in input_paths:
        with open(path) as f:
            for ln in f:
                if not ln.strip():
                    continue
                r = json.loads(ln)
                total_read += 1
                key = (r['case'], r['t'], r['delta'], r['L'])
                if key in rows:
                    overlaps += 1
                    s_old = sorted(s['Q'] for s in rows[key].get('survivors', []))
                    s_new = sorted(s['Q'] for s in r.get('survivors', []))
                    if s_old != s_new:
                        raise ValueError(
                            f'SURVIVOR CONFLICT on {key}: {s_old} vs {s_new} (from {path})'
                        )
                    old = rows[key].get('survivors', [])
                    new = evidence.reconcile(old, r.get('survivors', []))
                    changed = sum(a is not b for a, b in zip(old, new))
                    if changed:
                        replaced += changed
                        rows[key] = dict(rows[key], survivors=new)
                else:
                    rows[key] = r

    ordered = [rows[k] for k in sorted(rows, key=lambda k: (k[1], k[3], k[0], k[2]))]
    tmp = output_path + '.tmp'
    with open(tmp, 'w') as f:
        for r in ordered:
            f.write(json.dumps(r) + '\n')
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, output_path)
    total_surv = sum(len(r.get('survivors', [])) for r in ordered)
    return {'total_read': total_read, 'unique': len(ordered),
            'overlaps': overlaps, 'stronger_answers': replaced, 'total_survivors': total_surv}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('-o', '--output', required=True, help='output merged JSONL path')
    ap.add_argument('inputs', nargs='+', help='input q_search_results.jsonl files')
    args = ap.parse_args()
    stats = merge_jsonl(args.inputs, args.output)
    print(f"Merged {len(args.inputs)} files -> {args.output}: "
          f"{stats['unique']} unique tasks ({stats['overlaps']} overlaps, {stats['stronger_answers']} survivors took a stronger answer from a later file), "
          f"{stats['total_survivors']} total survivors.")


if __name__ == '__main__':
    main()
