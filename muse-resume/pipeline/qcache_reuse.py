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
# Reuse off: a done A1/B0 cell whose record cannot be read right now is held out of `done` and asked again
# every HOLD_RETRY_SEC. After HOLD_GIVE_UP_SEC of that the run stops with an error naming the cell (review
# A17, N5). 900 s is piece_worker.TRANSIENT_GIVE_UP_SEC, the limit the same run already gives the table or S3
# being unreachable (an unreadable record is that outage seen from one cell), so a run that survives that outage
# survives this one, and a record that is still unreadable after 15 minutes is not a bad moment. The stop is
# safe to repeat: nothing was counted, and a restart reads the record afresh.
HOLD_GIVE_UP_SEC = 900.0
HOLD_RETRY_SEC = 10.0      # how often a held cell is asked again (classic worker; the piece queue has its own pace)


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


def row_fields(env=None):
    """{'qcache_reuse': False} with reuse off; {} otherwise, so a default row, done summary, run record or
    cell identity is byte for byte what it was before the switch existed. The same field marks a result row,
    a piece-queue done summary, the shadow ledger's run_start event and a piece-queue cell's identity."""
    return {} if enabled(env) else {'qcache_reuse': False}


def announce(log=print):
    """One line `qcache_reuse=off` at worker start when reuse is off (nothing otherwise, so a default log is
    unchanged). Returns True when it printed."""
    if enabled():
        return False
    log('qcache_reuse=off (no A1 or B0 cell is finished from the shared A1B0 Q-cache)', flush=True)
    return True


def reused_done_problem(summary, what='its done summary'):
    """With reuse off: why a record of an A1 or B0 cell's finish cannot stand, or None. The record is a piece
    queue's done summary (the default `what`), a result row or an S3 done marker.
    One that says `qcache_hit`, or does not say `qcache_reuse: false`, comes from a node with reuse
    on or on code older than the switch; the cell may never have been enumerated. With reuse on: None."""
    if enabled():
        return None
    if not isinstance(summary, dict):
        return f'{what} is unreadable'
    if summary.get('qcache_hit'):
        return f'{what} says qcache_hit (finished from the shared Q-cache)'
    if summary.get('qcache_reuse') is not False:
        return (f'{what} does not say qcache_reuse=false (written by a node with reuse on, '
                'or by code older than the switch)')
    return None


# ---- cells that are already done (review A17, gaps N1, N2, G4) -------------------------------------------------
#
# With reuse off, a cell the run counts as done must have been enumerated with reuse off. `reused_done_problem`
# judges one record. The functions below gather every record a cell's "done" can come from, so that a node
# starting late, a classic (non-piece-queue) worker and an earlier run's rows are held to the same rule as a
# piece-queue done summary. A cell that fails is never counted and the run stops (`Refused`): its row, marker
# and summary cannot be replaced (the results file only grows, markers are written once), so the cell could not
# be searched again in this place anyway.

import gzip
import json
import re

SCOPE = (('A', 1), ('B', 0))      # the cells that may use the shared A1B0 Q-cache
TAIL_BYTES = 1 << 20              # an archived row ends with its flags: only the end of it is kept


class Refused(RuntimeError):
    """A done A1 or B0 cell that cannot stand with reuse off (text names the cell and the fix)."""


def in_scope(key):
    """True for an A1 or B0 cell key (case, t, delta, L)."""
    return (key[0], key[2]) in SCOPE


def cell_label(key):
    case, t, delta, L = key
    return f'{case}_{t}_d{delta}_L{L}'


def fields_of(row):
    """The two fields the rule reads, from a result row, a done marker or a done summary."""
    return {'qcache_hit': row.get('qcache_hit'), 'qcache_reuse': row.get('qcache_reuse')}


_FLAG = re.compile(rb'"(qcache_hit|qcache_reuse)":\s*(true|false)')


def archive_fields(path, tail_bytes=TAIL_BYTES):
    """The flags of an archived cell file (one gzip line, tens of MB). The file is streamed and only its last
    `tail_bytes` are kept; a flag the end does not hold is left out, so the cell then fails the rule."""
    tail = b''
    with gzip.open(path, 'rb') as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            tail = (tail + chunk)[-tail_bytes:]
    return {m.group(1).decode(): m.group(2) == b'true' for m in _FLAG.finditer(tail)}


def scan_results(path, keys):
    """{key: [flags of each row for it]} for the wanted keys, from one pass over a results file. A row that
    does not parse (a half-written last line) is skipped, as the results reader does."""
    wanted, out = set(keys), {}
    try:
        stream = open(path, 'rb')
    except FileNotFoundError:
        return out
    with stream:
        for line in stream:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                key = (row['case'], row['t'], row['delta'], row['L'])
            except (ValueError, KeyError, TypeError):
                continue
            if key in wanted:
                out.setdefault(key, []).append(fields_of(row))
    return out


def verify_done_cells(keys, results_path=None, archive_dir=None, s3q=None, summary_of=None, require_record=True):
    """With reuse off: {key: None if every record of the cell passes, else ('bad', text) or ('wait', text)}.
    Records looked at: the cell's rows in the results file, its archived file under ledger/, its S3 done marker
    (`s3q.get_done`) and its piece-queue done summary (`summary_of(label)`), each judged by `reused_done_problem`.
    'bad': a record fails, or (with `require_record`) none was found. 'wait': a record could not be read now;
    the caller must not count the cell yet. With reuse on every cell passes (nothing is read)."""
    keys = [k for k in keys if in_scope(k)]
    if enabled() or not keys:
        return {k: None for k in keys}
    out, rows, rows_err = {}, {}, None
    try:
        rows = scan_results(results_path, keys) if results_path else {}
    except OSError as exc:
        rows_err = f'the results file cannot be read: {exc!r}'
    for key in keys:
        label = cell_label(key)
        records = [('results file', r) for r in rows.get(key, [])]
        wait = rows_err
        if archive_dir:
            import committed_ledger      # its cell file, past reference-only files (ledger/reference_only.json)
            path = committed_ledger.cell_file(key, archive_dir)
            if os.path.exists(path):
                try:
                    records.append(('committed ledger file', archive_fields(path)))
                except (OSError, EOFError) as exc:
                    out[key] = ('bad', f'its committed ledger file cannot be read ({exc!r})')
                    continue
        if s3q is not None and callable(getattr(s3q, 'get_done', None)):
            try:
                marker = s3q.get_done(label)
            except Exception as exc:       # S3Transient or any read failure: not counted until it reads
                marker, wait = None, wait or f'its S3 done marker cannot be read now ({exc!r})'
            if marker is not None:
                records.append(('S3 done marker', fields_of(marker) if isinstance(marker, dict) else None))
        if summary_of is not None:
            try:
                summary = summary_of(label)
            except Exception as exc:
                summary, wait = None, wait or f'its piece-queue done summary cannot be read now ({exc!r})'
            if summary is not None:
                records.append(('piece-queue done summary', summary))
        verdict = None
        for source, rec in records:
            why = reused_done_problem(rec, f'the {source}')
            if why:
                verdict = ('bad', why)
                break
        if verdict is None and not records and require_record:
            verdict = ('wait', wait) if wait else ('bad', 'no record of how it was finished was found '
                                                           '(results file, committed ledger, S3 marker, piece table)')
        elif verdict is None and wait:
            verdict = ('wait', wait)
        out[key] = verdict
    return out


def refusal_text(key, why, kind='bad'):
    """The one fatal message for a done cell that cannot stand (kind 'bad') or cannot be checked now ('wait')."""
    if kind == 'wait':
        return (f'PISOT_QCACHE_REUSE is off here, but {cell_label(key)} is already done and {why}. '
                'It was not counted. Start the run again when the record can be read.')
    return (f'PISOT_QCACHE_REUSE is off here, but {cell_label(key)} is already done and {why}. Not counting it. '
            "Use a new results file and queue path (so it is enumerated here), or keep it out of this run's t range.")


def hold_text(label, held_sec, why):
    """The fatal message for a done cell whose record stayed unreadable for HOLD_GIVE_UP_SEC (reuse off)."""
    return (f'PISOT_QCACHE_REUSE is off here, but {label} is already done and its record could not be read for '
            f'{held_sec:.0f}s ({why}). It was not counted. Start the run again when the record can be read.')
