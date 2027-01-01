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
     "caps_version": "<worker.py caps_version: hash of the caps and exclusions in force>"}

`enum_q_version` and `caps_version` say which cuts and which L caps produced the row, so a row
can be checked for rows of one t that were searched under different code.  Workers older than
these two fields leave them out; nothing requires them yet (docs/t14-readiness/
certification-problems.md, part 2, would).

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

APPROVED = os.path.join('checks', 'approved_test_origins.json')
EXCEPTIONS = os.path.join('checks', 'origin_exceptions.json')


def build(test_run='', git_sha='', *, table='', region='', namespace='',
          enum_q_version=None, caps_version=None):
    """The origin of the rows one worker run writes.  `enum_q_version` and `caps_version` are
    recorded only when given, so a caller that passes neither gets the origin it got before."""
    o = {'v': VERSION, 'mode': 'test' if test_run else 'proof', 'run': test_run or '',
         'git_sha': git_sha or '', 'table': table or '', 'region': region or '',
         'namespace': namespace or ''}
    if enum_q_version is not None:
        o['enum_q_version'] = enum_q_version
    if caps_version is not None:
        o['caps_version'] = caps_version
    return o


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
    ev = o.get('enum_q_version')
    if 'enum_q_version' in o and (isinstance(ev, bool) or not isinstance(ev, int) or ev < 1):
        out.append(f'origin enum_q_version {ev!r} is not a whole number of at least 1')
    cv = o.get('caps_version')
    if 'caps_version' in o and (not isinstance(cv, str) or not cv):
        out.append(f'origin caps_version {cv!r} is not non-empty text')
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
