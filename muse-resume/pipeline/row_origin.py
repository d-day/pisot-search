#!/usr/bin/env python3
"""Where a results-ledger row came from, and the rule for letting a new row in.

A row of q_search_results.jsonl (or of a cell file in ledger/) used to say what was found but
not which run found it, at which commit, or whether that run was proof work or a test.  A cell
searched in a test run could then be imported into the ledger and look like any other.  Now a
worker writes an `origin` into every row it finishes:

    {"v": 1, "mode": "proof" | "test", "run": "<test run id, empty for proof>",
     "git_sha": "<commit the worker ran>", "table": "<DynamoDB table, empty without the
     piece queue>", "region": "...", "namespace": "<its records' namespace in that table>",
     "enum_q_version": <q_search.ENUM_Q_VERSION the worker ran>,
     "caps_version": "<worker.py caps_version: hash of the caps and exclusions in force>",
     "qcache_reuse": <true when the worker may finish an A1 or B0 cell from the shared Q-cache,
                      false when PISOT_QCACHE_REUSE is off>,
     "enum_env": "<12 hex digits: hash of the ENUM_Q_* settings the worker passed to enum_q>"}

The last four are the SEARCH_SWITCHES below: the settings that must be the same on every cell of
one row t.  A worker writes all of them on every row.  A row from a worker older than a switch
leaves it out, and cluster/certify_rows.py then counts that cell as unstamped (from t = 14:
docs/t14-readiness/certification-problems.md, issue #942).

`origin` is an extra field: nothing that reads rows looks at it, and the digests that bind a row
to its done record (piece_worker.result_binding) leave it out.

The rule for a NEW row (checks/check_results.py in CI, and `cluster/ledger_archive.py add`):

  * it has an origin of the form above;
  * a proof origin names the commit that ran it and no test run;
  * a test origin names its run, and that run is listed in checks/approved_test_origins.json.
    Putting a test run in that list is a decision, made in a reviewed change, with a reason.

A row that was already in the ledger is never checked (older rows have no origin).  A new row
that cannot have one (written by an older worker) is let in only if its cell is listed with a
reason in checks/origin_exceptions.json; a test origin is never excused that way.
"""
import json
import os

VERSION = 1
MODES = ('proof', 'test')
TEXT_FIELDS = ('run', 'git_sha', 'table', 'region', 'namespace')


def _is_version(v):
    return type(v) is int and v >= 1


def _is_text(v):
    return isinstance(v, str) and bool(v)


def _is_flag(v):
    return type(v) is bool


def _is_hash12(v):
    """Twelve lowercase hex digits, the way q_search.enum_env_hash writes one."""
    return isinstance(v, str) and len(v) == 12 and all(c in '0123456789abcdef' for c in v)


# THE SWITCH SET: the origin fields that must agree across every cell of one row before
# cluster/certify_rows.py certifies it (from STAMPED_FROM_T).  Each name maps to the test a recorded
# value must pass.  The order is the order the certifier reports them in.  Adding a switch later is
# ONE edit, here: build() accepts it, problems() checks it, the certifier groups by it, and
# worker._search_switches must then supply it (analysis/test_row_origin.py fails until it does).
#
# In, because the setting is allowed in proof work AND changes what a cell's search excludes or replays:
#   enum_q_version  which cuts enum_q ran (q_search.ENUM_Q_VERSION); a cut is a set of exclusions.
#   caps_version    which L caps and whole-cell exclusions were in force (worker.py caps_version hash).
#   qcache_reuse    whether an A1 or B0 cell could be replayed from the shared Q-cache instead of
#                   enumerated (PISOT_QCACHE_REUSE, PR #938, review A17).  True is written explicitly.
#   enum_env        12 hex digits: a hash of every ENUM_Q_* setting the worker passed to enum_q, apart from
#                   logging-only ones (q_search.enum_env_hash; the list and the reason for each exclusion
#                   are beside it).  enum_q.c reads about 35 settings and only q_search.RESEARCH_ENV is
#                   refused in proof work; this records the rest.  With none set it is
#                   q_search.ENUM_ENV_NONE.  The certifier needs nothing more than this entry.
# Out, with the reason:
#   research switches (q_search.RESEARCH_ENV): a worker refuses proof work while one is off its
#     default, so in proof work they are all at their defaults and ENUM_Q_VERSION names those defaults.
#     (enum_env hashes them too, so a run that got past that refusal would still show.)
#   PISOT_ASTRA_WALK: which walk decides a survivor; every survivor records its own walk and the
#     certifier judges it (evidence.proof_decision), and the fast walk is proven identical.
#   qcache_hit: a fact about one cell (it WAS replayed), not a setting; it differs by cell on purpose.
#   origin.mode: proof or test is decided per row by check_results.py; it is not a search setting.
#   PISOT_EXCLUSIONS (live caps): only says which cells a run leaves to others; caps_version covers
#     the tables that decide the universe.
SEARCH_SWITCHES = {
    'enum_q_version': _is_version,
    'caps_version': _is_text,
    'qcache_reuse': _is_flag,
    'enum_env': _is_hash12,
}

APPROVED = os.path.join('checks', 'approved_test_origins.json')
EXCEPTIONS = os.path.join('checks', 'origin_exceptions.json')


def build(test_run='', git_sha='', *, table='', region='', namespace='', **switches):
    """The origin of the rows one worker run writes.  `switches` are values of SEARCH_SWITCHES, each
    recorded only when given, so a caller that passes none gets the origin it got before (a worker
    passes all of them).  A name that is not a switch is refused."""
    unknown = sorted(set(switches) - set(SEARCH_SWITCHES))
    if unknown:
        raise TypeError(f'build() got {unknown}, which are not in SEARCH_SWITCHES {list(SEARCH_SWITCHES)}')
    o = {'v': VERSION, 'mode': 'test' if test_run else 'proof', 'run': test_run or '',
         'git_sha': git_sha or '', 'table': table or '', 'region': region or '',
         'namespace': namespace or ''}
    for name in SEARCH_SWITCHES:
        if switches.get(name) is not None:
            o[name] = switches[name]
    return o


def switch_values(origin):
    """The values of SEARCH_SWITCHES from a row's origin, in the constant's order, or None when the
    origin is not an object or any of them is missing or of the wrong type."""
    if not isinstance(origin, dict):
        return None
    values = tuple(origin.get(name) for name in SEARCH_SWITCHES)
    return values if all(ok(v) for ok, v in zip(SEARCH_SWITCHES.values(), values)) else None


def stamp(row, origin):
    """Put a copy of `origin` in a finished row, in place, and return the row.  A row that
    already has one keeps it.  No origin (None) leaves the row as it is."""
    if origin is None or 'origin' in row:
        return row
    row['origin'] = dict(origin)
    return row


def problems(row, approved=()):
    """Why `row` may not enter the ledger as a new row; [] when it may.  `approved` holds the
    test run ids that checks/approved_test_origins.json lists."""
    o = row.get('origin') if isinstance(row, dict) else None
    if o is None:
        return ['has no origin: it was written by a worker that does not record one']
    if not isinstance(o, dict):
        return ['its origin is not an object']
    out = []
    if o.get('v') != VERSION:
        out.append(f'origin version {o.get("v")!r} is not {VERSION}')
    for k in TEXT_FIELDS:
        if not isinstance(o.get(k, ''), str):
            out.append(f'origin {k} is not text')
    for name, ok in SEARCH_SWITCHES.items():
        if name in o and not ok(o[name]):
            out.append(f'origin {name} {o[name]!r} is not written the way this switch is')
    mode = o.get('mode')
    run = o.get('run') if isinstance(o.get('run', ''), str) else ''
    if mode not in MODES:
        out.append(f'origin mode {mode!r} is not one of {list(MODES)}')
    elif mode == 'proof':
        if run:
            out.append(f'a proof origin names a test run ({run!r})')
        if not o.get('git_sha'):
            out.append('a proof origin must name the commit that ran it')
    else:
        if not run:
            out.append('a test origin must name its run')
        elif run not in approved:
            out.append(f'test run {run!r} is not listed in {APPROVED}; listing it, with a reason, '
                       'is a reviewed decision')
    return out


def load_approved(path=APPROVED):
    """{test run id: reason}.  A missing file lists nothing."""
    return _load(path, 'runs')


def load_exceptions(path=EXCEPTIONS):
    """{cell name: reason} of new rows that may enter without an origin."""
    return _load(path, 'cells')


def _load(path, field):
    try:
        with open(path, encoding='utf-8') as f:
            doc = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise ValueError(f'{path} cannot be read ({e}); refusing to guess what it lists') from e
    got = doc.get(field) if isinstance(doc, dict) else None
    if not isinstance(got, dict) or not all(isinstance(v, str) and v.strip() for v in got.values()):
        raise ValueError(f'{path} must be {{"{field}": {{name: reason, ...}}}} with a reason for each')
    return got


def verdict(row, cell, approved, exceptions):
    """Problems that remain after an exception for `cell` is taken into account.  An exception
    covers only a missing origin, never a test run that is not approved."""
    found = problems(row, approved)
    if cell in exceptions and found and row.get('origin') is None:
        return []
    return found
