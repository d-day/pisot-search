#!/usr/bin/env python3
"""Guard the trace -2 results ledger against hand edits and lost rows.

    python3 checks/check_results.py [--base REV]

Checks muse-resume/pipeline/q_search_results.jsonl as it is now, and, if it changed
since REV, against the version at REV. It enforces what merge_results.py and the
pipeline guarantee when they write the file:

  * every line is one JSON object written exactly as json.dumps writes it
    (hand edits almost never reproduce that byte for byte);
  * every row has case, t, delta, L and survivors, and no (case, t, delta, L) repeats;
  * no row present at REV disappears (a stale `git reset` or hand delete);
  * no existing row's survivor set changes (merge_results.py refuses that too).

Other fields of an existing row may change (merge order); those are reported, not failed.
Exit 1 on any failure.
"""
import argparse, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gitdiff import annotate, changed_files, resolve_base, show

PATH = 'muse-resume/pipeline/q_search_results.jsonl'
REQUIRED = ('case', 't', 'delta', 'L', 'survivors')


def parse(text, path=PATH, level='error'):
    """Return (rows_by_key, problems) where problems is [(line, message)]."""
    rows, problems = {}, []
    for i, ln in enumerate(text.splitlines(), 1):
        if not ln.strip():
            problems.append((i, 'blank line'))
            continue
        try:
            r = json.loads(ln)
        except json.JSONDecodeError as e:
            problems.append((i, f'not valid JSON ({e.msg})'))
            continue
        if not isinstance(r, dict):
            problems.append((i, 'not a JSON object'))
            continue
        if json.dumps(r) != ln:
            problems.append((i, 'not written by json.dumps (hand-edited?); merge rows with merge_results.py'))
        missing = [k for k in REQUIRED if k not in r]
        if missing:
            problems.append((i, f'missing field(s) {missing}'))
            continue
        key = (r['case'], r['t'], r['delta'], r['L'])
        if key in rows:
            problems.append((i, f'duplicate task {key} (first on line {rows[key][0]})'))
            continue
        rows[key] = (i, r)
    return rows, problems


def survivors(r):
    return sorted(json.dumps(s.get('Q') if isinstance(s, dict) else s) for s in r.get('survivors', []))


def compare(base_rows, head_rows):
    """Return (errors, notes) comparing two parsed ledgers."""
    errors, notes = [], []
    for key, (_, old) in base_rows.items():
        if key not in head_rows:
            errors.append((0, f'task {key} was in the ledger and has been removed'))
            continue
        line, new = head_rows[key]
        if survivors(old) != survivors(new):
            errors.append((line, f'survivor set of existing task {key} changed'))
        elif old != new:
            notes.append((line, f'task {key}: fields other than survivors changed'))
    return errors, notes


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--base', default='')
    a = ap.parse_args(argv)
    if not os.path.exists(PATH):
        print(f'results guard: {PATH} not found; nothing to check')
        return 0
    head_rows, problems = parse(open(PATH, encoding='utf-8').read())
    fails = 0
    for line, msg in problems:
        fails += 1
        annotate('error', PATH, line, msg)
    base = resolve_base(a.base)
    if base and PATH in changed_files(base, 'MD'):
        old = show(base, PATH)
        if old is not None:
            base_rows, _ = parse(old)
            errors, notes = compare(base_rows, head_rows)
            for line, msg in errors:
                fails += 1
                annotate('error', PATH, line, msg)
            for line, msg in notes[:20]:
                annotate('notice', PATH, line, msg)
            print(f'results guard: {len(head_rows) - len(base_rows):+d} task(s) since {base}')
    print(f'results guard: {len(head_rows)} task(s), {fails} problem(s)')
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
