"""A record of each Astra walk call, for comparing two walk engines in test runs (PISOT_TEST_WALK_TRACE=1).

traced(check, trace, cap) returns a function that calls `check` with the same arguments, returns
what it returns and raises what it raises, and appends one small entry to the list `trace`:

  cap           the max_prefixes the caller asked for
  ret           the walk's return values [unres, prefixes, last level], as the caller unpacks them
  complete      info['complete'] (False when the walk was cut off or returned early)
  candidates    the number of polynomials in info['candidates'], or None when there is no list
  candidates_sha256  SHA-256 of the canonical JSON of that list IN ORDER (sorted keys, no spaces),
                so two engines that leave the same polynomials in another order differ
  raised        [exception type, message] when the walk raised; then there is no ret

Nothing here changes a result. A failure while building the entry itself is recorded as
trace_error, never raised. The list is the caller's own, so survivors checked at the same time
(threads or processes) cannot mix their entries.
"""
import hashlib
import json


def candidates_digest(cands):
    return hashlib.sha256(json.dumps(cands, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _record(entry, ret, info):
    try:
        entry['ret'] = [int(x) for x in ret]
    except Exception:
        entry['ret'] = repr(ret)[:200]
    info = info if isinstance(info, dict) else {}
    entry['complete'] = bool(info.get('complete'))
    cands = info.get('candidates')
    entry['candidates'] = len(cands) if cands is not None else None
    entry['candidates_sha256'] = candidates_digest(cands) if cands is not None else None


def traced(check, trace, cap):
    def run(*a, **kw):
        entry = {'cap': cap}
        try:
            ret = check(*a, **kw)
        except BaseException as e:
            entry['raised'] = [type(e).__name__, str(e)[:200]]
            trace.append(entry)
            raise
        try:
            _record(entry, ret, kw.get('info'))
        except Exception as e:              # the record is best effort; the result is never touched
            entry['trace_error'] = repr(e)[:200]
        trace.append(entry)
        return ret
    return run
