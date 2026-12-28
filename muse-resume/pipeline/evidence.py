"""What a saved answer for one survivor counts as, and which of several answers wins. Standard library only.

One rule for every program that merges, reloads or counts answers, whatever order they come in:

  FOUND       a valid Pisot polynomial is on record. Nothing clears it.
  UNRESOLVED  a direct test is on record as unresolved (docs/ASTRA_WALK_FAST.md): undecided, and no EMPTY clears it.
  EMPTY       ruled out.
  OPEN        anything else: undecided (BUDGET_EXCEEDED, ERROR, no status).

A record is a survivor of a ledger row (lll_status, lll_method) or a recheck record (status, method). The
reader knows which and says so (recheck=True): the fields present do not decide it. A record with an answer
in the other kind's field too counts as the stronger of the two, and as EMPTY only if both say so: a field
that is there without a value (null) does not say so.
"""
import functools
import json
import os
import re

FOUND, UNRESOLVED, EMPTY, OPEN = ORDER = ('FOUND', 'UNRESOLVED', 'EMPTY', 'OPEN')
HELD_METHOD = 'astra_unresolved'            # pisot_solver.ASTRA_UNRESOLVED
WALK_METHODS = ('astra_exact', 'astra_candidates', 'lll', HELD_METHOD)
WALK_FILES = ('verify.py', 'verify_fast.py')


def _status(rec, recheck=False):
    return (rec.get('status'), rec.get('method')) if recheck else (rec.get('lll_status'), rec.get('lll_method'))


def held(rec):
    """Is an unresolved direct test on this record? Either marker is enough."""
    w = rec.get('astra_walk')
    return HELD_METHOD in (rec.get('lll_method'), rec.get('method')) or (
        isinstance(w, dict) and (bool(w.get('unresolved')) or w.get('method') == HELD_METHOD))


def decision(rec, recheck=False):
    """FOUND, UNRESOLVED, EMPTY or OPEN for one record."""
    status, other = _status(rec, recheck)[0], rec.get('lll_status' if recheck else 'status', EMPTY)
    if FOUND in (status, other) or rec.get('pisot_solutions'):
        return FOUND
    if held(rec):
        return UNRESOLVED
    return EMPTY if status == EMPTY and other == EMPTY else OPEN


def combine(decisions):
    """The decision that wins; OPEN when there is none."""
    return min(decisions, key=ORDER.index, default=OPEN)


def proof_decision(rec, recheck=False):
    """decision(), but an EMPTY whose provenance is not that of a valid proof run excludes nothing."""
    d = decision(rec, recheck)
    return UNRESOLVED if d == EMPTY and walk_problems(rec, recheck) else d


def strong(rec):
    """Is this ledger survivor evidence that must outlive a restart: a solution or a hold?"""
    return decision(rec) in (FOUND, UNRESOLVED)


def by_q(survivors):
    """{Q: (decision, record)}: the strongest record of each survivor, the first among equals."""
    out = {}
    for s in survivors or []:
        q, d = tuple(int(c) for c in s['Q']), decision(s)
        if q not in out or ORDER.index(d) < ORDER.index(out[q][0]):
            out[q] = (d, s)
    return out


def reconcile(survivors, others, append=False):
    """The survivors, each replaced by the record in `others` for the same Q when that one is stronger.
    append: records of `others` whose Q is not listed are added at the end instead of being left out."""
    best = by_q(others)
    out = []
    for s in survivors:
        d, o = best.get(tuple(int(c) for c in s['Q']), (OPEN, None))
        out.append(o if o is not None and ORDER.index(d) < ORDER.index(decision(s)) else s)
    if append:
        have = {tuple(int(c) for c in s['Q']) for s in out}
        out += [s for q, (_, s) in best.items() if q not in have]
    return out


def _count(v, low=0):
    return type(v) is int and v >= low


@functools.lru_cache(maxsize=None)
def _reviewed_ids():
    """{file name: the first 12 digits of its reviewed blob id} from walk_reviewed.json, None if it cannot be read."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'analysis', 'astra', 'walk_reviewed.json')
    try:
        with open(path, encoding='utf-8') as f:
            files = json.load(f)['files']
        return {n: files[n]['git_blob'][:12] for n in WALK_FILES}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def walk_problems(rec, recheck=False):
    """What is wrong with a record's astra_walk (the provenance of a walk that is not the reference), as a
    list of messages; [] for a record without one, which means the reference walk."""
    if 'astra_walk' not in rec:
        return []
    w = rec['astra_walk']
    if not isinstance(w, dict):
        return ['astra_walk is not an object']
    status, method = _status(rec, recheck)
    out = []
    if w.get('engine') != 'fast':
        out.append(f'astra_walk names the engine {w.get("engine")!r}, not fast')
    if w.get('scope', 'proof') != 'proof':
        out.append('astra_walk says a test run made this answer')
    src = w.get('source')
    if not isinstance(src, dict) or set(src) != set(WALK_FILES) \
            or not all(isinstance(b, str) and re.fullmatch('[0-9a-f]{12}', b) for b in src.values()):
        out.append('astra_walk does not name the source ids of verify.py and verify_fast.py')
    elif src != _reviewed_ids():
        out.append('astra_walk names source ids that are not the reviewed ones in analysis/astra/walk_reviewed.json'
                   if _reviewed_ids() else 'analysis/astra/walk_reviewed.json cannot be read, so no source id is accepted')
    calls, fallbacks, caps = w.get('calls'), w.get('fallbacks'), w.get('caps')
    if not _count(calls, 0 if status == 'ERROR' else 1):
        out.append(f'astra_walk has {calls!r} calls')
    elif not _count(fallbacks) or fallbacks > calls:
        out.append(f'astra_walk has {fallbacks!r} fallbacks in {calls} calls')
    if not isinstance(caps, dict) or set(caps) != {'walk', 'late', 'lll'} or not all(map(_count, caps.values())):
        out.append('astra_walk does not name its three caps')
    errors = w.get('errors', [])
    if not isinstance(errors, list) or (_count(calls) and len(errors) > calls):
        out.append('astra_walk lists more errors than calls')
    if w.get('method') not in WALK_METHODS and not (w.get('method') is None and status == 'ERROR'):
        out.append(f'astra_walk names the method {w.get("method")!r}')
    elif w.get('method') != method and status != 'ERROR' and not rec.get('withheld'):
        out.append(f'astra_walk names the method {w.get("method")!r}, the record {method!r}')
    if held(rec):
        if status == 'EMPTY':
            out.append('EMPTY although the direct test of a polynomial is unresolved')
        if not rec.get('withheld') and status != 'FOUND' \
                and (method != HELD_METHOD or w.get('method') != HELD_METHOD or not w.get('unresolved')):
            out.append('only one of the two marks of an unresolved direct test is there')
    return out
