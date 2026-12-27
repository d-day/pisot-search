#!/usr/bin/env python3
"""Compare two checker runs survivor by survivor: the reference walk first, the fast walk second.

  python analysis/astra/compare_walk_runs.py REF FAST [--manifest FILE] [--allow-missing-trace] [--json]

REF and FAST are run folders that hold survivors.jsonl (as job.py wait copies them, for example
~/pisot-test-runs/<run>/<node>/) or survivors.jsonl files. REF ran with PISOT_TEST_WALK=python, FAST with
PISOT_TEST_WALK=fast, both with PISOT_TEST_WALK_TRACE=1. Lines are keyed by (case, t, delta, L, Q),
and also by "k" (trace -k) on a line that has one other than the search's 2: the known-answer controls.

The comparison is STRICT by default: a missing record is a failure, never a pass. Exit code 0 means
zero differences AND every check below passed. Any one of these gives exit code 1:

  differences         per key, any field of FIELDS that differs (walk_trace whole: cap, return values,
                      complete, number of candidates and the hash of the candidate list in order,
                      analysis/astra/walk_trace.py)
  only_in_ref / only_in_fast   a key on one side only
  duplicate_keys      a key on more than one line of the same file (the first line is the one compared)
  trace_problems      a line whose walk_trace is absent, not a list, empty, has an entry that is not an
                      object with the walk_trace.py fields (cap and either `raised`, or ret [3 whole
                      numbers], complete, candidates, candidates_sha256), or has a trace_error. Either side.
                      --allow-missing-trace turns this check (and only this) off: NOT acceptable for a
                      proof-grade comparison. Empty traces are legitimate when the walk cap is 0 (the
                      walk is skipped), and only then is that flag the right tool.
  ref_wrong_engine    a REF line whose walk block names an engine other than python (a REF line with no
                      walk block is what the python walk writes, so that is fine)
  fast_not_fast       a FAST line whose walk.engine is not 'fast' (no walk block counts)
  fallbacks           a FAST line whose walk.fallbacks is not 0 (absent counts)
  error_lines         a line (either side) with status ERROR: that survivor stayed undecided
  known_answer        a line (either side) that contradicts the answer it was given: known FOUND but
                      status not FOUND (a real Pisot polynomial lost, or never settled), or known
                      EMPTY but status FOUND. Known EMPTY and still undecided is not a failure.
  cross_check         a line whose own numbers disagree (see below)
  manifest            with --manifest: a key of the manifest missing on either side, or a key on either
                      side that the manifest does not list

Cross-checks, on lines with a usable trace. Each trace entry is one walk call, and verify_fast counts a
call even when it raises, so on a FAST line walk.calls == the number of trace entries. verify_fast adds
the second return value of every call that returns, so walk.prefixes == the sum of ret[1] over the entries
without `raised`. On a line of either side, the top-level `prefixes` (astra_prefixes) is the prefix count
of the call that settled the survivor, which is the last call, so when it is not null it must equal ret[1] of
the last entry. Not cross-checked, because the formats do not tie them together: walk.sec (wall time of
calls versus the stage timing), and the REF side's walk counters (the python walk writes none).

--manifest FILE is an input survivors file (for example analysis/survivor_budgets/recert_results_2026-12-22.jsonl
or easy_sample_2026-12-26.jsonl). Like check_run.load_survivors, which the run itself uses, it is read as a
SET of keys: a key repeated in the manifest is one survivor (recert_results_2026-12-22.jsonl has 28 such
repeats; they are counted in the report, not failed). If the run was cut with --t-min, --t-max or --per-cell,
give a manifest cut the same way. Without --manifest the summary says that coverage was not checked against
an expected input; that note does not change the exit code.

Speed (sums of stage_sec.walk and sec, the ratio REF/FAST overall and per cell, the median and 95th
percentile of the per-survivor walk ratio) is only reported; it never fails the comparison.
"""
import argparse
import collections
import json
import os
import re
import sys

FIELDS = ('status', 'method', 'bb_nodes', 'leaves', 'search_complete', 'prefixes', 'pisot_solutions',
          'walk_trace')
RET_FIELDS = ('ret', 'complete', 'candidates', 'candidates_sha256')
SHOWN = 20                      # examples printed per failing check


def survivors_path(path):
    return os.path.join(path, 'survivors.jsonl') if os.path.isdir(path) else path


def key_of(r):
    k = r.get('k', 2)           # as check_run.trace_k_of: no k, or 2, is the search's own trace
    if not _is_int(k):
        raise ValueError(f'k is not a whole number: {k!r}')
    return (r['case'], r['t'], r['delta'], r['L'], tuple(int(c) for c in r['Q'])) + ((k,) if k != 2 else ())


def kjson(k):
    return list(k[:4]) + [list(k[4])] + list(k[5:])


def read_lines(path):
    """Every non-blank line of a jsonl file, parsed; a bad line names its file and line number."""
    out = []
    with open(path) as f:
        for n, raw in enumerate(f, 1):
            if not raw.strip():
                continue
            try:
                r = json.loads(raw)
                key_of(r)
            except (ValueError, KeyError, TypeError) as e:
                raise SystemExit(f'ERROR: {path} line {n}: not a survivor line ({e!r})')
            out.append(r)
    return out


def load(path):
    """({key: first line}, [key of each extra line])."""
    lines, dups = {}, []
    for r in read_lines(survivors_path(path)):
        k = key_of(r)
        if k in lines:
            dups.append(k)
        else:
            lines[k] = r
    return lines, dups


def _quantile(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * (len(xs) - 1) + 0.5))] if xs else None


def _ratio(a, b):
    return round(a / b, 3) if b else None


def _r(x):
    return round(x, 3) if x is not None else None


def walk_sec(r):
    return (r.get('stage_sec') or {}).get('walk', 0.0)


def _is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def trace_problems(r):
    """What is wrong with this line's walk_trace, as short strings; [] when it is usable."""
    tr = r.get('walk_trace')
    if tr is None:
        return ['walk_trace missing']
    if not isinstance(tr, list):
        return ['walk_trace is not a list']
    if not tr:
        return ['walk_trace is empty']
    out = []
    for i, e in enumerate(tr):
        if not isinstance(e, dict):
            out.append(f'entry {i} is not an object')
            continue
        if 'trace_error' in e:
            out.append(f"entry {i} has trace_error {str(e['trace_error'])[:80]}")
        if not _is_int(e.get('cap')):
            out.append(f'entry {i}: cap missing or not a whole number')
        if 'raised' in e:
            rs = e['raised']
            if not (isinstance(rs, list) and len(rs) == 2 and all(isinstance(x, str) for x in rs)):
                out.append(f'entry {i}: raised is not [type, message]')
            continue
        miss = [f for f in RET_FIELDS if f not in e]
        if miss:
            out.append(f"entry {i}: missing {','.join(miss)}")
            continue
        ret = e['ret']
        if not (isinstance(ret, list) and len(ret) == 3 and all(_is_int(x) for x in ret)):
            out.append(f'entry {i}: ret is not 3 whole numbers')
        if not isinstance(e['complete'], bool):
            out.append(f'entry {i}: complete is not true/false')
        c, h = e['candidates'], e['candidates_sha256']
        if not (c is None or _is_int(c)):
            out.append(f'entry {i}: candidates is not a number or null')
        if not (h is None or (isinstance(h, str) and re.fullmatch(r'[0-9a-f]{64}', h))):
            out.append(f'entry {i}: candidates_sha256 is not a SHA-256 or null')
        if (c is None) != (h is None):
            out.append(f'entry {i}: candidates and candidates_sha256 disagree about a list')
    return out


def cross_problems(r, fast_side):
    """Disagreements between a line's own counters and its trace (the trace must be usable)."""
    tr = r['walk_trace']
    out = []
    w = r.get('walk')
    if fast_side and isinstance(w, dict):
        if w.get('calls') != len(tr):
            out.append(f"walk.calls {w.get('calls')} != {len(tr)} trace entries")
        total = sum(e['ret'][1] for e in tr if 'raised' not in e)
        if w.get('prefixes') != total:
            out.append(f"walk.prefixes {w.get('prefixes')} != trace prefix sum {total}")
    if r.get('prefixes') is not None:
        last = tr[-1]
        got = None if 'raised' in last else last['ret'][1]
        if got != r['prefixes']:
            out.append(f"prefixes {r['prefixes']} != last trace entry's {got}")
    return out


def _contradicts_known(r):
    """True when a line's status contradicts the answer it was given (see known_answer above)."""
    known, status = r.get('known'), r.get('status')
    if known == 'FOUND':
        return status != 'FOUND'
    return known == 'EMPTY' and status == 'FOUND'


def _engine(r):
    w = r.get('walk')
    return w.get('engine') if isinstance(w, dict) else ('<not an object>' if w is not None else None)


def compare(ref_path, fast_path, manifest=None, allow_missing_trace=False):
    ref, ref_dups = load(ref_path)
    fast, fast_dups = load(fast_path)
    both = sorted(set(ref) & set(fast))
    diffs = []
    for k in both:
        changed = {f: [ref[k].get(f), fast[k].get(f)] for f in FIELDS if ref[k].get(f) != fast[k].get(f)}
        if changed:
            diffs.append({'key': kjson(k), 'fields': changed})
    not_fast = [list(k[:4]) for k in sorted(fast) if _engine(fast[k]) != 'fast']
    fallbacks = [list(k[:4]) for k in sorted(fast)
                 if isinstance(fast[k].get('walk'), dict) and fast[k]['walk'].get('fallbacks') != 0]
    ref_wrong = [{'key': list(k[:4]), 'engine': _engine(ref[k])} for k in sorted(ref)
                 if _engine(ref[k]) not in (None, 'python')]
    errors = {side: [list(k[:4]) for k in sorted(d) if d[k].get('status') == 'ERROR']
              for side, d in (('ref', ref), ('fast', fast))}
    wrong_known = {side: [kjson(k) for k in sorted(d) if _contradicts_known(d[k])]
                   for side, d in (('ref', ref), ('fast', fast))}
    tproblems = {'ref': [], 'fast': []}
    cross = []
    for side, d in (('ref', ref), ('fast', fast)):
        for k in sorted(d):
            tp = trace_problems(d[k])
            if tp:
                if not allow_missing_trace:
                    tproblems[side].append({'key': kjson(k), 'problems': tp[:5]})
                continue
            cp = cross_problems(d[k], side == 'fast')
            if cp:
                cross.append({'side': side, 'key': kjson(k), 'problems': cp})
    man = None
    if manifest is not None:
        mkeys, mlines = set(), 0
        for r in read_lines(manifest):
            mkeys.add(key_of(r))
            mlines += 1
        man = {'file': manifest, 'keys': len(mkeys), 'repeated_lines': mlines - len(mkeys),
               'missing': {s: [kjson(k) for k in sorted(mkeys - set(d))] for s, d in (('ref', ref), ('fast', fast))},
               'extra': {s: [kjson(k) for k in sorted(set(d) - mkeys)] for s, d in (('ref', ref), ('fast', fast))}}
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
        'compared': len(both), 'duplicates': [len(ref_dups), len(fast_dups)],
        'duplicate_keys': {'ref': [kjson(k) for k in sorted(set(ref_dups))],
                           'fast': [kjson(k) for k in sorted(set(fast_dups))]},
        'only_in_ref': [kjson(k) for k in sorted(set(ref) - set(fast))],
        'only_in_fast': [kjson(k) for k in sorted(set(fast) - set(ref))],
        'differences': diffs, 'fast_not_fast': not_fast, 'fallbacks': fallbacks, 'ref_wrong_engine': ref_wrong,
        'error_lines': errors, 'known_answer': wrong_known, 'allow_missing_trace': allow_missing_trace, 'trace_problems': tproblems,
        'cross_check': cross, 'manifest': man,
        'speed': {'walk_sec': [round(wr, 3), round(wf, 3)], 'walk_ratio': _ratio(wr, wf),
                  'sec': [round(sr, 3), round(sf, 3)], 'sec_ratio': _ratio(sr, sf),
                  'per_survivor_walk_ratio': {'n': len(per), 'median': _r(_quantile(per, 0.5)),
                                              'p95': _r(_quantile(per, 0.95))},
                  'cells': {c: {'walk_sec': [round(a, 3), round(b, 3)], 'ratio': _ratio(a, b)}
                            for c, (a, b) in sorted(cells.items())}},
    }
    report['failures'] = failures(report)
    report['ok'] = not report['failures']
    return report


def failures(rep):
    """{check name: how many} for every check that failed; empty means the comparison passed."""
    man = rep['manifest']
    counts = {
        'differences': len(rep['differences']),
        'only_in_ref': len(rep['only_in_ref']), 'only_in_fast': len(rep['only_in_fast']),
        'duplicate_keys': sum(rep['duplicates']),
        'trace_problems': len(rep['trace_problems']['ref']) + len(rep['trace_problems']['fast']),
        'ref_wrong_engine': len(rep['ref_wrong_engine']),
        'fast_not_fast': len(rep['fast_not_fast']), 'fallbacks': len(rep['fallbacks']),
        'error_lines': len(rep['error_lines']['ref']) + len(rep['error_lines']['fast']),
        'known_answer': len(rep['known_answer']['ref']) + len(rep['known_answer']['fast']),
        'cross_check': len(rep['cross_check']),
        'manifest': sum(len(v) for part in (man['missing'], man['extra']) for v in part.values()) if man else 0,
    }
    return {k: v for k, v in counts.items() if v}


def summary(rep):
    s = rep['speed']
    out = [f"compared {rep['compared']} survivors: {rep['ref']} vs {rep['fast']}",
           f"only in ref {len(rep['only_in_ref'])}, only in fast {len(rep['only_in_fast'])}, "
           f"duplicate lines {rep['duplicates']}",
           f"differences {len(rep['differences'])}, not on the fast walk {len(rep['fast_not_fast'])}, "
           f"with fallbacks {len(rep['fallbacks'])}, reference on another engine {len(rep['ref_wrong_engine'])}",
           f"trace problems {len(rep['trace_problems']['ref'])} ref / {len(rep['trace_problems']['fast'])} fast, "
           f"cross-check failures {len(rep['cross_check'])}, "
           f"ERROR lines {len(rep['error_lines']['ref'])} ref / {len(rep['error_lines']['fast'])} fast, "
           f"contradicting a known answer {len(rep['known_answer']['ref'])} ref / {len(rep['known_answer']['fast'])} fast"]
    notes = []
    for d in rep['differences'][:SHOWN]:
        out.append(f"  DIFF {d['key'][:4]} {sorted(d['fields'])}")
    for side in ('ref', 'fast'):
        for k in rep['duplicate_keys'][side][:SHOWN]:
            out.append(f'  DUPLICATE KEY in {side}: {k}')
        for k in rep['error_lines'][side][:SHOWN]:
            out.append(f'  ERROR LINE in {side}: {k}')
        for k in rep['known_answer'][side][:SHOWN]:
            out.append(f'  KNOWN ANSWER CONTRADICTED in {side}: {k}')
        for t in rep['trace_problems'][side][:SHOWN]:
            out.append(f"  TRACE {side} {t['key'][:4]}: {'; '.join(t['problems'][:2])}")
    for c in rep['cross_check'][:SHOWN]:
        out.append(f"  CROSS-CHECK {c['side']} {c['key'][:4]}: {'; '.join(c['problems'])}")
    for w in rep['ref_wrong_engine'][:SHOWN]:
        out.append(f"  REF ENGINE {w['key']}: {w['engine']}")
    for k in rep['only_in_ref'][:SHOWN]:
        out.append(f'  ONLY IN REF: {k}')
    for k in rep['only_in_fast'][:SHOWN]:
        out.append(f'  ONLY IN FAST: {k}')
    m = rep['manifest']
    if m:
        out.append(f"manifest {m['file']}: {m['keys']} keys ({m['repeated_lines']} repeated lines read as one); "
                   f"missing ref {len(m['missing']['ref'])} fast {len(m['missing']['fast'])}, "
                   f"extra ref {len(m['extra']['ref'])} fast {len(m['extra']['fast'])}")
        for part in ('missing', 'extra'):
            for side in ('ref', 'fast'):
                for k in m[part][side][:SHOWN]:
                    out.append(f'  MANIFEST {part} in {side}: {k}')
    else:
        notes.append('NOTE: coverage was NOT checked against an expected input (no --manifest): both runs '
                     'could have left out the same survivors.')
    if rep['allow_missing_trace']:
        notes.append('WARNING: --allow-missing-trace is on: missing, empty and malformed walk traces were '
                     'not checked. Not acceptable for a proof-grade comparison.')
    out.append(f"walk seconds {s['walk_sec'][0]} vs {s['walk_sec'][1]} (ratio {s['walk_ratio']}); "
               f"all seconds {s['sec'][0]} vs {s['sec'][1]} (ratio {s['sec_ratio']})")
    p = s['per_survivor_walk_ratio']
    out.append(f"per survivor walk ratio: median {p['median']}, p95 {p['p95']} over {p['n']}")
    for c, v in s['cells'].items():
        out.append(f"  {c}: walk {v['walk_sec'][0]} vs {v['walk_sec'][1]}, ratio {v['ratio']}")
    out += notes
    if rep['ok']:
        out.append('SAME')
    else:
        out.append('DIFFERENT (failed: ' + ', '.join(f'{k} {v}' for k, v in rep['failures'].items()) + ')')
    return '\n'.join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('ref')
    ap.add_argument('fast')
    ap.add_argument('--manifest', metavar='FILE',
                    help='input survivors file: each key must be on both sides exactly once, and nothing else')
    ap.add_argument('--allow-missing-trace', action='store_true',
                    help='do not fail on missing, empty or malformed walk_trace (NOT acceptable for a '
                         'proof-grade comparison)')
    ap.add_argument('--json', action='store_true', help='print the whole report as JSON')
    a = ap.parse_args(argv)
    rep = compare(a.ref, a.fast, a.manifest, a.allow_missing_trace)
    print(json.dumps(rep, indent=1) if a.json else summary(rep))
    return 0 if rep['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
