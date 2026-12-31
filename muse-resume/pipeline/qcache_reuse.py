"""The PISOT_QCACHE_REUSE switch: may a cell use the shared A1B0 Q-cache instead of enumerating?

B0 can skip its own tree by filtering the Q lines A1 left in the shared cache; A1 can read its own file back.
A cache that lacks lines makes B0 miss candidates (docs/reviews/A17_clean_run_astra.md), so a run can turn every
such use off. Unset or `1`: as before. Anything else, `0` included: no reader takes the cache in place of
enumeration (a mistyped value fails towards enumerating). The writers keep writing the cache; nothing reads it.

Kept in a module of its own, with no imports from the search, so that every reader (q_search, worker,
piece_worker, cluster/audit_cell) asks the same question and a test that replaces q_search cannot change the answer.
"""
import os

ENV = 'PISOT_QCACHE_REUSE'
_LOGGED = set()


def enabled(env=None):
    """True when the shared A1B0 cache may stand in for enumeration (the setting is unset or `1`)."""
    return (os.environ if env is None else env).get(ENV, '').strip() in ('', '1')


def blocked(label, path=None, exists=None):
    """True when reuse is off: the caller must enumerate. Prints `qcache_reuse_off <cell>` once per process and
    cell when a cache for it exists (it would have been used): the file `path`, or `exists` for a cache that is
    not a local file (the piece queue's copy in S3)."""
    if enabled():
        return False
    if exists is None:
        exists = path is not None and os.path.exists(path)
    if label not in _LOGGED and exists:
        _LOGGED.add(label)
        print(f'qcache_reuse_off {label}', flush=True)
    return True


def row_fields():
    """{'qcache_reuse': False} for a result row made with reuse off; {} otherwise, so a default row is unchanged."""
    return {} if enabled() else {'qcache_reuse': False}
