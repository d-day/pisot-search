#!/usr/bin/env python3
"""Check a cell's pieces in DynamoDB against the test run's local result (Part B, PR-2).

A test run with PISOT_TEST_PIECE_MIRROR=dynamo copies every piece outcome of its
cells into the DynamoDB pieces table (cluster/piece_store_dynamo.py), under the
namespace test-runs/<run id> (muse-resume/pipeline/piece_mirror.py). This
script reads that copy through DynamoPieceStore (botocore, in-process; never
the aws command line) and checks it, piece by piece, against the run's own
results:

  * roots.json holds exactly the first queue load_or_init_split makes;
  * every partial or split record lists exactly the children that
    q_search._continue_specs / q_search._split_spec make from its spec,
    cursor and split depth;
  * the pieces form one complete tree: nothing missing, nothing reached
    twice, no record outside the tree, no record listing itself as a child
    (a stop with no progress is never committed; one whose retry never
    finished shows as a missing piece);
  * every data file matches its sha256, size and line count, wherever it
    is kept: its own item (a version 1 record) or base64 inside the out
    record (version 2, one write per piece); a cell may hold both, and the
    same content gets the same verdict either way;
  * no Q line appears twice, and the Q lines, their count and the survivors
    equal the local ones.

Node counts are not compared: they depend on where each attempt stopped.

A version 2 record whose inline bytes are missing, not valid base64, or do
not match their entry is malformed: FAIL, never "not checked".

What memory is bounded, and what is not:
  * one data file: never unpacked past piece_store.MAX_UNPACKED (8 MiB);
    one that would be is malformed (FAIL).  Files are streamed, never held
    unpacked: one line at a time, read twice (count and check, then keep).
  * the whole cell: the audit keeps a 128-bit digest per distinct Q line and
    per distinct survivor (about 80 MB per million), at most --max-kept-lines
    of them (default MAX_KEPT_LINES, 2,000,000).  A cell with more is not
    judged: the duplicate, survivor and Q set checks say "could not check"
    and the result is INCOMPLETE (exit 2), never FAIL or PASS for that
    reason; raise --max-kept-lines, at that memory cost, to audit it.
    Repeated lines (a highly packed file of one line over and over) cost
    nothing more.  Keeping stops after any failed data check (FAIL already).
  * not bounded: the out records, all read into memory at once by
    list_out (each at most one 400 KB item; a version 2 record carries its
    data files inside it), and the local Q lines and results row, which
    are read whole as before.

A data file the mirror left out because it was over DynamoDB's 400 KB item
limit (a version 1 record's `data_skipped`) is reported as not checked, and so are
the totals it would feed (Q lines, Q_count, survivors): the result is then
INCOMPLETE (exit 2) at best, never PASS.  A record the mirror never wrote
(it fell behind, a write failed, the run ended first) is a missing piece: FAIL.

Run (reads DynamoDB only; needs botocore and read access to the table):
  python3 cluster/audit_cell.py --test-run RUN \\
      --cell B13.1.7 --results RUN_DIR/results.jsonl [--ckpt-dir RUN_DIR/ckpt]
      [--local-q FILE_OR_FOLDER] [--table pisot-pieces] [--region us-east-1]
      [--max-kept-lines 2000000]

--table and --region default to PISOT_PIECES_TABLE and PISOT_PIECES_REGION,
else pisot-pieces and us-east-1.

A proof run has no run id: give --proof-queue (the path of its shared S3 queue,
q/t14 or s3://bucket/q/t14) in place of --test-run, and the records are read from
the namespace proof/<that path> (piece_worker.run_namespace).  Exactly one of the
two is required.  A run that took its table from the pool (`table` in its job
spec) lives in that table: pass it with --table and its region with --region.

Local Q lines, in this order: --local-q; else the cell's parts folder in
--ckpt-dir (an unfinished cell); else, for an A1 cell, the qcache it leaves
there when it finishes. The report says which one was compared.

Exit status: 0 every check passed; 1 a check failed; 2 nothing failed but a
check could not be made (for example the local Q lines are gone: a finished
cell's parts folder is removed by cleanup_split, and only A1 keeps a qcache),
or the audit itself could not run (a missing --results file, a bad --cell,
an unexpected error): it then prints "could not check: <reason>", never a
traceback. Read the report.
"""
import argparse, collections, contextlib, hashlib, json, os, re, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.join(os.path.dirname(HERE), 'muse-resume', 'pipeline')
for _p in (HERE, PIPELINE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import q_search                      # noqa: E402
import qcache_reuse                  # noqa: E402
import piece_store                   # noqa: E402
from s3_queue import S3Transient     # noqa: E402

PASS, FAIL, UNCHECKED = 0, 1, 2
RUN_ID_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}')     # worker.py's _RUN_ID_RE


class CouldNotCheck(Exception):
    """The audit could not run to the end: nothing is known about the cell."""


def cell_label(key):
    case, t, delta, L = key
    return f'{case}_{t}_d{delta}_L{L}'


def parse_cell(text):
    """(case, t, delta, L) from 'B13.1.7' or 'B_13_d1_L7'."""
    m = re.fullmatch(r'([AB])(\d+)\.([01])\.(\d+)', text) or \
        re.fullmatch(r'([AB])_(\d+)_d([01])_L(\d+)', text)
    if not m:
        raise ValueError(f'cell {text!r}: write it as B13.1.7 or B_13_d1_L7')
    return m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))


def q_lines(text):
    return [ln for ln in text.splitlines() if ln.strip()]


def iter_q_lines(raw):
    """q_lines(gunzip(raw).decode('utf-8')), streamed: the same lines in the
    same order, but only one line is held at a time.  Splitting at b'\\n'
    first changes nothing (that byte is never inside a UTF-8 character,
    and every splitlines boundary lies inside one such segment).  Raises
    ValueError (UnicodeDecodeError included) like the unstreamed version."""
    for seg in piece_store.iter_lines(raw):
        for ln in seg.decode('utf-8').splitlines():
            if ln.strip():
                yield ln


def digest(line):
    """A line's digest: BLAKE2b with a 16-byte (128-bit) output over the
    line's exact UTF-8 bytes, as an int.  Cryptographic and the same in
    every process (never Python's seeded hash()); the pieces' lines and the
    local lines go through this same function, so the Q set and survivor
    comparisons are exact unless two different lines collide: about 2^-128
    for any one pair, about n^2 / 2^129 over n lines (below 10^-26 for
    10^6 lines).  About 78 MB per million in a set (a full line of ~45
    characters costs about 120 MB per million)."""
    return int.from_bytes(hashlib.blake2b(line.encode('utf-8'), digest_size=16).digest(), 'big')


def digests_sha256(digests):
    """sha256 of the sorted distinct digests: a short name for a Q set in the
    report, the same for the pieces and for the local lines."""
    return hashlib.sha256(b''.join(d.to_bytes(16, 'big') for d in sorted(digests))).hexdigest()


# Distinct Q lines and survivors whose digests the audit keeps at most, so
# their memory stays near MAX_KEPT_LINES x 80 bytes (measured: 78 MB per
# million in a set, 86 MB in a Counter).  About 5x the biggest real cell
# found in every results file and ledger at hand (t=2..17): B_13_d1_L5 with
# 193,989 Q lines and 184,663 survivors, 378,652 in all; the most Q lines
# alone is B_8_d1_L5 with 230,172.  The few t=14..17 rows found hold at
# most 1 Q line, so a big t=14 or t=15 cell may pass this limit.  A cell
# past the limit is not judged: the audit
# says it could not check (exit 2); --max-kept-lines raises it, at about
# 80 MB more memory per million lines.
MAX_KEPT_LINES = 2_000_000


def canon(obj):
    return json.dumps(obj, sort_keys=True)


@contextlib.contextmanager
def _with_init_e2_geo(init_e2_geo):
    """Temporarily apply an explicit init_e2_geo flag to PISOT_INIT_E2_GEO.
    When None (legacy record without the key), leave the caller's env alone."""
    if init_e2_geo is None:
        yield
        return
    old = os.environ.get('PISOT_INIT_E2_GEO')
    os.environ['PISOT_INIT_E2_GEO'] = '1' if init_e2_geo else '0'
    try:
        yield
    finally:
        if old is None:
            os.environ.pop('PISOT_INIT_E2_GEO', None)
        else:
            os.environ['PISOT_INIT_E2_GEO'] = old


def first_queue(key, trace_k, init_e2_geo=None):
    """The queue load_or_init_split makes for a fresh cell, built in a scratch
    folder so no checkpoint is read or written."""
    old = q_search.CKPT_DIR
    with tempfile.TemporaryDirectory() as d, _with_init_e2_geo(init_e2_geo):
        q_search.CKPT_DIR = d
        try:
            return q_search.load_or_init_split(*key, trace_k=trace_k)['queue']
        finally:
            q_search.CKPT_DIR = old


def expected_children(rec, key, trace_k, split_bias_pct=None):
    """What the local path queues for this record, or a string saying why
    it cannot be recomputed."""
    case, t, delta, L = key
    ceil = q_search.ceiling(case, t, delta, L, trace_k=trace_k)
    spec, depth = rec['spec'], rec.get('split_depth')
    if not isinstance(depth, int):
        return 'it has no whole-number split_depth'
    if rec['kind'] == 'partial':
        return q_search._continue_specs(spec, rec['cursor'], t, L, ceil, depth=depth)
    if q_search._spec_resume(spec):
        return 'a resumed piece is never split (a timeout puts it back as it is)'
    kids = q_search._split_spec(q_search._spec_ranges(spec), t, L, ceil, depth=depth,
                                bias_pct=split_bias_pct)
    return 'its spec cannot be split' if kids is None else kids


class Report:
    def __init__(self):
        self.failed, self.unchecked, self.passed = [], [], []

    def fail(self, msg):
        self.failed.append(msg)

    def skip(self, msg):
        self.unchecked.append(msg)

    def ok(self, msg):
        self.passed.append(msg)

    @property
    def status(self):
        return FAIL if self.failed else UNCHECKED if self.unchecked else PASS

    def text(self, cell):
        head = {PASS: f'PASS: every check on {cell} passed.',
                FAIL: f'FAIL: {len(self.failed)} check(s) on {cell} failed.',
                UNCHECKED: f'INCOMPLETE: nothing failed on {cell}, but '
                           f'{len(self.unchecked)} check(s) could not be made.'}[self.status]
        out = [head]
        for title, items in (('Failed', self.failed), ('Not checked', self.unchecked),
                             ('Passed', self.passed)):
            if items:
                out.append(f'{title}:')
                out += [f'  - {m}' for m in items]
        return '\n'.join(out)


def _load_a1_done(store, twin_cell, a1_done=None):
    """Return (summary_dict_or_None, error_str_or_None) for twin A1's done/cell.json."""
    if a1_done is not None:
        return a1_done, None
    getter = getattr(store, 'get_cell_done', None)
    if callable(getter):
        try:
            return getter(twin_cell), None
        except Exception as e:
            return None, f'twin {twin_cell} done/cell.json could not be read ({e})'
    get_bytes = getattr(store, 'get_bytes', None)
    if callable(get_bytes):
        try:
            body = get_bytes(f'pieces/{twin_cell}/done/cell.json')
            return (None if body is None else json.loads(body)), None
        except Exception as e:
            return None, f'twin {twin_cell} done/cell.json could not be read ({e})'
    return None, None


def audit(store, key, row, local_q=None, trace_k=None, local_source='the given lines',
          max_kept_lines=MAX_KEPT_LINES, a1_done=None):
    """Check cell `key`'s pieces in `store` (a piece_store.PieceStore) against
    its local results row (a dict, or None) and local Q lines (a list, or None
    when they are not available; `local_source` names where they came from,
    for the report).  At most `max_kept_lines` distinct line digests are
    kept; a cell with more is reported as not checked, never failed for
    that reason. Returns a Report."""
    rep = Report()
    cell = cell_label(key)
    case, t, delta, L = key
    try:
        roots_rec = store.get_roots(cell)
    except (S3Transient, ValueError) as e:
        rep.fail(f'roots.json could not be read or is malformed ({e}); nothing else '
                 'was checked.')
        return rep
    if roots_rec is None:
        if (case, delta) == ('B', 0) and isinstance(row, dict) and row.get('qcache_hit'):
            twin_cell = cell_label(('A', t, 1, L))
            try:
                twin_roots = store.get_roots(twin_cell)
            except (S3Transient, ValueError) as e:
                rep.fail(f'B0 cell finished from the A1 qcache, but twin {twin_cell} '
                         f'roots.json could not be read ({e}).')
                return rep
            if twin_roots is None:
                rep.fail(f'B0 cell claims qcache_hit=True, but twin {twin_cell} has no '
                         'roots.json in the store.')
                return rep
            twin_ident = twin_roots.get('identity') or {}
            if twin_ident.get('enum_q_version') != q_search.ENUM_Q_VERSION:
                rep.fail(f'twin {twin_cell} used enum_q version '
                         f'{twin_ident.get("enum_q_version")}, this checkout has '
                         f'{q_search.ENUM_Q_VERSION}.')
                return rep
            rep.ok(f'B0 cell finished from twin {twin_cell} qcache (no piece records expected).')
            surv = row.get('survivors')
            if not isinstance(surv, list) or not all(isinstance(s, dict) for s in surv):
                rep.fail('B0 row survivors must be a list of dicts.')
            else:
                rep.ok(f'B0 row carries survivors list ({len(surv)} entries; note: survivor '
                       're-filtering is not re-run by audit_cell.py).')
            twin_done, done_err = _load_a1_done(store, twin_cell, a1_done=a1_done)
            if done_err is not None:
                rep.fail(done_err)
            elif twin_done is None:
                rep.skip(f'twin {twin_cell} done/cell.json is not available (give --a1-done '
                         'or use a store with get_cell_done/get_bytes to verify qcache binding).')
            elif not isinstance(twin_done, dict):
                rep.fail(f'twin {twin_cell} done/cell.json is not a JSON object.')
            else:
                q_count = row.get('Q_count')
                if twin_done.get('Q_count') != q_count:
                    rep.fail(f'twin {twin_cell} done/cell.json Q_count is '
                             f'{twin_done.get("Q_count")}, B0 row has {q_count}.')
                elif twin_done.get('qcache_lines') != q_count:
                    rep.fail(f'twin {twin_cell} done/cell.json qcache_lines is '
                             f'{twin_done.get("qcache_lines")}, B0 row has {q_count}.')
                else:
                    row_sha = (row.get('qcache_sha256')
                               or (row.get('coverage') or {}).get('qcache_sha256'))
                    if row_sha is not None and twin_done.get('qcache_sha256') != row_sha:
                        rep.fail(f'B0 row qcache_sha256 ({row_sha}) does not match twin '
                                 f'{twin_cell} done/cell.json ({twin_done.get("qcache_sha256")}).')
                    else:
                        rep.ok(f'B0 row matches twin {twin_cell} done/cell.json '
                               f'(Q_count={q_count}, qcache_lines={q_count}'
                               + (f', qcache_sha256={row_sha[:16]}' if row_sha else '') + ').')
            if local_q is not None:
                if row.get('Q_count') != len(local_q):
                    rep.fail(f'local Q_count is {row.get("Q_count")}, but {local_source} has '
                             f'{len(local_q)} lines.')
                else:
                    rep.ok(f'Q_count matches {local_source} ({len(local_q)}).')
            else:
                rep.skip(f'B0 qcache lines from {twin_cell} were not re-filtered here '
                         '(give --local-q to compare Q_count).')
            return rep
        rep.fail('roots.json is missing: the mirror never wrote this cell (a cell finished '
                 'from the A1 qcache, or resumed before the mirror saw it, is skipped); '
                 'nothing else was checked.')
        return rep
    ident = roots_rec.get('identity') or {}
    if trace_k is None:
        trace_k = ident.get('trace_k', 2)
    init_e2_geo = ident.get('init_e2_geo')
    if init_e2_geo is not None and not isinstance(init_e2_geo, bool):
        rep.fail(f'identity init_e2_geo {init_e2_geo!r} is not a bool.')
        init_e2_geo = None
    split_bias_pct = ident.get('split_bias_pct')
    if split_bias_pct is not None and (
            not isinstance(split_bias_pct, int) or isinstance(split_bias_pct, bool)
            or not 10 <= split_bias_pct <= 90):
        rep.fail(f'identity split_bias_pct {split_bias_pct!r} is not an int in 10..90.')
        split_bias_pct = None

    # 1. Identity and roots.
    if ident.get('enum_q_version') != q_search.ENUM_Q_VERSION:
        rep.fail(f'the run used enum_q version {ident.get("enum_q_version")}, this checkout '
                 f'has {q_search.ENUM_Q_VERSION}: the recomputed pieces would not compare.')
    if ident.get('mode') != q_search._enum_q_mode(case, delta):
        rep.fail(f'identity mode {ident.get("mode")!r} is not this cell\'s '
                 f'{q_search._enum_q_mode(case, delta)!r}.')
    if roots_rec.get('cell') != cell:
        rep.fail(f'roots.json names cell {roots_rec.get("cell")!r}, not {cell}.')
    want = first_queue(key, trace_k, init_e2_geo=init_e2_geo)
    got = [r.get('spec') for r in roots_rec.get('roots') or []]
    pids = [r.get('pid') for r in roots_rec.get('roots') or []]
    if got != want:
        rep.fail(f'roots.json has {len(got)} first pieces that differ from the '
                 f'{len(want)} load_or_init_split makes.')
    elif pids != [piece_store.pid_of(s) for s in want]:
        rep.fail('roots.json piece ids do not match their specs.')
    elif roots_rec.get('roots_sha256') != piece_store.roots_sha256(pids):
        rep.fail('roots.json roots_sha256 does not match its piece ids.')
    else:
        geo_note = '' if init_e2_geo is None else f' (init_e2_geo={init_e2_geo})'
        rep.ok(f'roots.json equals the {len(want)} first pieces load_or_init_split makes{geo_note}.')

    # 2. Every record on its own.
    try:
        outs = store.list_out(cell)
    except Exception as e:
        rep.fail(f'the out records could not all be read ({e!r}); nothing else was checked.')
        return rep
    bad_children = 0
    for pid in sorted(outs):
        rec = outs[pid]
        try:
            piece_store.validate_out(rec)
        except ValueError as e:
            rep.fail(f'piece {pid}: record is malformed: {e}')
            continue
        if rec.get('pid') != pid:
            rep.fail(f'piece {pid}: its record is stored under another id ({rec.get("pid")}).')
        if rec.get('cell') != cell:
            rep.fail(f'piece {pid}: record names cell {rec.get("cell")!r}.')
        if rec.get('identity') != ident:
            rep.fail(f'piece {pid}: identity differs from roots.json.')
        kind = rec['kind']
        if kind == 'split' and rec.get('split_depth') != (ident.get('split_depth') or 3):
            rep.fail(f'piece {pid}: split with depth {rec.get("split_depth")}, but the local '
                     f'path splits with {ident.get("split_depth") or 3}.')
        if kind != 'split' and rec.get('split_depth') != ident.get('split_depth'):
            rep.fail(f'piece {pid}: {kind} with depth {rec.get("split_depth")}, but the '
                     f'local path uses {ident.get("split_depth")}.')
        if kind in ('partial', 'split'):
            try:
                exp = expected_children(rec, key, trace_k, split_bias_pct=split_bias_pct)
            except Exception as e:
                raise CouldNotCheck(f'recomputing the children of piece {pid} failed '
                                    f'({e!r})') from e
            have = [c['spec'] for c in rec['children']]
            if isinstance(exp, str):
                rep.fail(f'piece {pid}: recorded as {kind}, but {exp}.')
                bad_children += 1
            elif have != exp:
                rep.fail(f'piece {pid}: its {len(have)} recorded children are not the '
                         f'{len(exp)} the local path makes from its '
                         f'{"cursor" if kind == "partial" else "spec"}.')
                bad_children += 1
    if not bad_children:
        rep.ok('every partial and split record lists exactly the children the local path makes.')

    # 3. The tree.
    cov = piece_store.walk(roots_rec, outs)
    for name, what in (('missing', 'reachable but never committed'),
                       ('duplicates', 'reached twice'),
                       ('orphans', 'committed but outside the tree')):
        items = sorted(set(getattr(cov, name)))
        if items:
            rep.fail(f'{len(items)} piece(s) {what}: {", ".join(items[:8])}'
                     + (' ...' if len(items) > 8 else ''))
    for pid, why in cov.invalid:
        rep.fail(f'walk found an unusable record {pid}: {why}')
    if cov.complete:
        rep.ok(f'the pieces form one complete tree: {len(cov.leaves)} finished, '
               f'{len(cov.splits)} split or continued.')
    elif not (cov.missing or cov.duplicates or cov.orphans or cov.invalid):
        rep.fail('the tree is not complete (no finished piece).')

    # 4. Data files: store.get_data reads a version 1 file from its own item
    # and takes a version 2 file from its record (checking size, sha256 and
    # line count); everything after that is the same for both.  Each file is
    # streamed twice (never held unpacked): once to count and check its
    # lines, once to keep their digests (Q lines in a set, survivors in a
    # Counter) for step 5.  Keeping stops once a check has failed (the
    # verdict is FAIL already) or when the cell has more than max_kept_lines
    # distinct Q lines and survivors (step 5 then says it could not check);
    # the line counts go on either way.
    q_seen, surv_seen = set(), collections.Counter()
    q_total, surv_total, q_dups, rec_q, data_bad = 0, 0, 0, 0, 0
    keeping, over_limit = True, None          # over_limit: the piece where keeping stopped
    not_stored = {'q.txt.gz': [], 'surv.jsonl.gz': []}     # pids whose file was left out
    with_data = [pid for pid in sorted(set(cov.leaves) | set(cov.splits))
                 if outs.get(pid) and outs[pid].get('kind') in ('done', 'partial')]
    kept_pieces = 0
    for pid in with_data:
        rec = outs[pid]
        rec_q += rec.get('Q_count', 0)
        piece_kept = True
        by_name = {d.get('name'): d for d in rec.get('data') or []}
        marked = rec.get('data_skipped', [])
        if not isinstance(marked, list) or not set(marked) <= set(not_stored):
            rep.fail(f'piece {pid}: data_skipped {marked!r} is not a list of data file names.')
            data_bad += 1
            marked = []
        for name in ('q.txt.gz', 'surv.jsonl.gz'):
            if data_bad:
                keeping = False
            ref = by_name.get(name)
            if ref is None:
                rep.fail(f'piece {pid}: no {name}.')
                data_bad += 1
                continue
            if name in marked or ref.get('skipped'):
                rep.skip(f'piece {pid}: {name} ({ref.get("bytes")} bytes) was not stored: '
                         f'over the DynamoDB item limit, so it was not checked.')
                not_stored[name].append(pid)
                piece_kept = False
                continue
            is_q = name == 'q.txt.gz'
            try:
                raw = store.get_data(cell, ref)
                # Pass 1: count and check.  iter_q_lines streams; a file over
                # piece_store.MAX_UNPACKED unpacked raises ValueError.
                n, json_err = 0, None
                for ln in iter_q_lines(raw):
                    n += 1
                    if not is_q and json_err is None:
                        try:
                            json.loads(ln)
                        except ValueError as e:
                            json_err = e
            except ValueError as e:
                if 'no blob_store' in str(e):
                    rep.skip(f'piece {pid}: {name} points to S3 but --blob-uri was not given, '
                             'so it was not checked.')
                    not_stored[name].append(pid)
                    piece_kept = False
                    continue
                rep.fail(f'piece {pid}: {name} is corrupted: {e}')
                data_bad += 1
                piece_kept = False
                continue
            except Exception as e:
                rep.fail(f'piece {pid}: {name} could not be read or unpacked ({e!r}).')
                data_bad += 1
                piece_kept = False
                continue
            if ref.get('lines') is not None and ref['lines'] != n:
                rep.fail(f'piece {pid}: {name} has {n} lines, its entry says {ref["lines"]}.')
                data_bad += 1
            if is_q:
                if n != rec.get('Q_count'):
                    rep.fail(f'piece {pid}: {n} Q lines, record says {rec.get("Q_count")}.')
                    data_bad += 1
                q_total += n
            else:
                if n != rec.get('survivors'):
                    rep.fail(f'piece {pid}: {n} survivors, record says {rec.get("survivors")}.')
                    data_bad += 1
                if json_err is not None:
                    rep.fail(f'piece {pid}: a survivor line is not JSON ({json_err}).')
                    data_bad += 1
                    piece_kept = False
                    continue
                surv_total += n
            # Pass 2: keep the digests, unless a check failed or the limit is
            # reached (a digest already held costs nothing more).
            if data_bad:
                keeping = False
            if not keeping:
                piece_kept = False
                continue
            for ln in iter_q_lines(raw):
                d = digest(ln) if is_q else digest(canon(json.loads(ln)))
                if (d not in (q_seen if is_q else surv_seen)
                        and len(q_seen) + len(surv_seen) >= max_kept_lines):
                    keeping, over_limit, piece_kept = False, pid, False
                    break
                if not is_q:
                    surv_seen[d] += 1
                elif d in q_seen:
                    q_dups += 1
                else:
                    q_seen.add(d)
        if piece_kept and keeping:
            kept_pieces += 1
    if data_bad:
        keeping = False                       # what was kept is not the whole cell
    q_gone, surv_gone = not_stored['q.txt.gz'], not_stored['surv.jsonl.gz']
    if not data_bad:
        rep.ok('every data file (own item or inline) matches its sha256, line count and '
               'record.' if not
               (q_gone or surv_gone) else
               'every data file that was stored matches its sha256, line count and record.')
    # Why the kept digests do not cover the cell, or None when they do.
    if over_limit is not None:
        unkept = (f'could not check: the cell has more than {max_kept_lines} distinct Q '
                  f'lines and survivors (the --max-kept-lines limit); keeping stopped at '
                  f'piece {over_limit}, so the lines of {kept_pieces} of {len(with_data)} '
                  f'pieces were audited; raise --max-kept-lines (about 80 MB more memory '
                  f'per million lines) to audit it all')
    elif not keeping:
        unkept = 'a data check above failed, so the lines after it were not kept'
    else:
        unkept = None

    # 5. Q lines and survivors against the local result.  A Q file that was
    # not stored leaves its lines out of every total below, so those totals
    # are not compared (never passed); a duplicate among the lines that were
    # read is still a failure.  Counts come from every readable file; the
    # duplicate, survivor and Q set comparisons need the kept digests.
    gone = (f'{len(q_gone)} piece(s) have no stored Q file ({", ".join(q_gone[:8])}'
            + (' ...' if len(q_gone) > 8 else '') + ')')
    if q_dups:
        rep.fail(f'{q_dups} Q line(s) appear in more than one piece.')
    elif unkept:
        rep.skip(f'duplicate Q lines were not checked: {unkept}.')
    elif q_gone:
        rep.skip(f'no Q line appears twice among the {q_total} stored, but {gone}.')
    else:
        rep.ok(f'no Q line appears twice ({q_total} lines).')
    if q_gone:
        rep.skip(f'the records\' Q total ({rec_q}) was not compared with the files: {gone}.')
    elif rec_q != q_total:
        rep.fail(f'records add up to {rec_q} Q lines, their files hold {q_total}.')
    if row is None:
        rep.skip('no local results row for this cell: Q_count and survivors were not compared.')
    else:
        if q_gone:
            rep.skip(f'local Q_count ({row.get("Q_count")}) was not compared: {gone}.')
        elif row.get('Q_count') != q_total or row.get('Q_count') != rec_q:
            rep.fail(f'local Q_count is {row.get("Q_count")}, the pieces hold {q_total} '
                     f'(records say {rec_q}).')
        else:
            rep.ok(f'Q_count matches the local result ({q_total}).')
        local_surv = collections.Counter(digest(canon(s)) for s in row.get('survivors') or [])
        if surv_gone:
            rep.skip(f'survivors were not compared: {len(surv_gone)} piece(s) have no stored '
                     f'survivors file ({", ".join(surv_gone[:8])}'
                     + (' ...' if len(surv_gone) > 8 else '') + ').')
        elif unkept:
            rep.skip(f'survivors were not compared: {unkept}.')
        elif surv_seen != local_surv:
            rep.fail(f'the pieces hold {surv_total} survivors that are not the '
                     f'{sum(local_surv.values())} of the local result.')
        else:
            rep.ok(f'survivors equal the local result ({surv_total}).')
    if local_q is None:
        rep.skip('the local Q lines are not available (a finished cell\'s parts folder is '
                 'removed and only an A1 cell keeps a qcache; give --local-q), so the Q '
                 'set was not compared.')
    elif q_gone:
        rep.skip(f'the Q set was not compared with the local one from {local_source}: {gone}.')
    elif unkept:
        rep.skip(f'the Q set was not compared with the local one from {local_source}: '
                 f'{unkept}.')
    else:
        local_seen = {digest(ln) for ln in local_q}
        a, b = digests_sha256(q_seen), digests_sha256(local_seen)
        if q_seen != local_seen:
            rep.fail(f'the Q set of the pieces (digest sha256 {a[:16]}, {len(q_seen)} lines) '
                     f'is not the local one from {local_source} (digest sha256 {b[:16]}, '
                     f'{len(local_seen)} lines).')
        else:
            rep.ok(f'the Q set equals the local one from {local_source} '
                   f'(digest sha256 {a[:16]}).')
    return rep


def read_row(results_path, key):
    """The last results row for `key`, or None."""
    row = None
    with open(results_path) as f:
        for ln in f:
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if isinstance(r, dict) and (r.get('case'), r.get('t'), r.get('delta'),
                                        r.get('L')) == key:
                row = r
    return row


def read_local_q(key, local_q=None, ckpt_dir=None, trace_k=2):
    """(lines, source) of the cell's local Q lines, or (None, None): from
    --local-q (a file, or a folder of .txt parts), else the cell's parts folder
    in --ckpt-dir, else (A1 only) the qcache it leaves there when finished.
    `source` says in plain words which one, for the report."""
    def from_path(p):
        if os.path.isdir(p):
            out = []
            for fn in sorted(os.listdir(p)):
                if fn.endswith('.txt'):
                    with open(os.path.join(p, fn)) as f:
                        out += q_lines(f.read())
            return out
        with open(p) as f:
            return q_lines(f.read())
    if local_q:
        return from_path(local_q), f'--local-q {local_q}'
    if not ckpt_dir:
        return None, None
    case, t, delta, L = key
    old = q_search.CKPT_DIR
    q_search.CKPT_DIR = ckpt_dir
    try:
        cand = [(q_search._parts_dir(case, t, delta, L), 'the cell\'s parts folder')]
        if (case, delta) == ('A', 1):
            ceil = q_search.ceiling(case, t, delta, L, trace_k=trace_k)
            qp = q_search._qcache_path(t, L, ceil, mode='A1B0', trace_k=trace_k)
            # With PISOT_QCACHE_REUSE off the shared qcache is not a source of anything (logs qcache_reuse_off).
            if not qcache_reuse.blocked(f'{case}{t}.{delta}.{L}', qp):
                cand.append((qp, 'the A1 qcache'))
    finally:
        q_search.CKPT_DIR = old
    for p, what in cand:
        if os.path.exists(p):
            return from_path(p), f'{what} {p}'
    return None, None


def local_trace_k(store, cell):
    """trace_k from the cell's roots.json identity, or 2 (the search's own)
    when roots.json is missing or unreadable: audit() reports that itself."""
    try:
        rec = store.get_roots(cell)
    except Exception:
        return 2
    tk = ((rec or {}).get('identity') or {}).get('trace_k')
    return tk if isinstance(tk, int) and not isinstance(tk, bool) else 2


PROOF_PATH_RE = re.compile(r'[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*')


def proof_namespace(queue):
    """The namespace of a proof run: proof/<its shared S3 queue's path> (piece_worker.run_namespace).

    `queue` is the path (q/t14) or the whole s3://bucket/q/t14.  The bucket name is dropped
    because the namespace never carries it.  CouldNotCheck for anything that names no path."""
    text = (queue or '').strip()
    if text.startswith('s3://'):
        text = text[len('s3://'):].partition('/')[2]
    text = text.strip('/')
    if not PROOF_PATH_RE.fullmatch(text) or any(p in ('.', '..') for p in text.split('/')):
        raise CouldNotCheck(f'--proof-queue {queue!r}: give the path of the proof run\'s shared '
                            'S3 queue (q/t14 or s3://bucket/q/t14), letters, digits, ".", "_", "-" and "/" only.')
    return f'proof/{text}'


def open_store(test_run, table, region, blob_uri='', proof_queue=''):
    """DynamoPieceStore of a run's namespace: test-runs/<run id>, or proof/<queue path> with proof_queue."""
    if proof_queue:
        namespace = proof_namespace(proof_queue)
    elif not RUN_ID_RE.fullmatch(test_run or ''):
        raise CouldNotCheck(f'--test-run {test_run!r}: use 1-64 letters, digits, ".", "_" '
                            'or "-", starting with a letter or digit.')
    else:
        namespace = f'test-runs/{test_run}'
    from piece_store_dynamo import DynamoPieceStore
    blob_store = None
    if blob_uri:
        from work_list_s3 import S3Results, ResultStoreError
        try:
            blob_store = S3Results(blob_uri)
        except (ResultStoreError, ValueError) as e:
            raise CouldNotCheck(f'--blob-uri {blob_uri!r}: {e}') from e
    try:
        return DynamoPieceStore(table=table, region=region,
                                namespace=namespace,
                                blob_store=blob_store)
    except ImportError as e:
        raise CouldNotCheck(f'botocore, the in-process DynamoDB client, cannot be imported '
                            f'({e}); records are never read through the aws command '
                            'line') from e


def main(argv=None, store=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    which = ap.add_mutually_exclusive_group(required=True)
    which.add_argument('--test-run',
                       help='the run id; its records are under test-runs/<run id> in the table')
    which.add_argument('--proof-queue',
                       help="a proof run's shared S3 queue path (q/t14 or s3://bucket/q/t14); "
                            'its records are under proof/<that path> in the table')
    ap.add_argument('--table', default=os.environ.get('PISOT_PIECES_TABLE') or 'pisot-pieces',
                    help='DynamoDB table (default: PISOT_PIECES_TABLE, else pisot-pieces)')
    ap.add_argument('--region', default=os.environ.get('PISOT_PIECES_REGION') or 'us-east-1',
                    help='its region (default: PISOT_PIECES_REGION, else us-east-1)')
    ap.add_argument('--cell', required=True, help='B13.1.7 or B_13_d1_L7')
    ap.add_argument('--results', required=True, help="the run's results.jsonl")
    ap.add_argument('--ckpt-dir', default='', help="the run's ckpt folder (local Q lines)")
    ap.add_argument('--local-q', default='', help='a file or folder of the local Q lines')
    ap.add_argument('--max-kept-lines', type=int, default=MAX_KEPT_LINES,
                    help='Q and survivor lines whose digests are kept at most (default '
                         f'{MAX_KEPT_LINES}); a bigger cell (e.g. B14.1.5 at ~3.7M Q lines) '
                         'is reported as not checked. Raising it costs about 80 MB of memory '
                         'per million lines.')
    ap.add_argument('--blob-uri', default='',
                    help='optional s3://<bucket>/<prefix> for version 3 S3-spilled piece blobs')
    ap.add_argument('--a1-done', default='',
                    help='optional JSON path to twin A1 done/cell.json (for B0 qcache_hit audits)')
    args = ap.parse_args(argv)          # a usage error exits 2 with argparse's message
    try:
        key = parse_cell(args.cell)
        if store is None:
            extra = {'proof_queue': args.proof_queue} if args.proof_queue else {}
            if args.blob_uri:
                extra['blob_uri'] = args.blob_uri
            store = open_store(args.test_run, args.table, args.region, **extra)
        try:
            row = read_row(args.results, key)
        except OSError as e:
            raise CouldNotCheck(f'the results file {args.results} cannot be read '
                                f'({e.strerror or e})') from e
        a1_done = None
        if args.a1_done:
            try:
                with open(args.a1_done) as f:
                    a1_done = json.load(f)
            except (OSError, ValueError) as e:
                raise CouldNotCheck(f'the --a1-done file {args.a1_done} cannot be read ({e})') from e
        tk = local_trace_k(store, cell_label(key))
        local_q, source = read_local_q(key, args.local_q, args.ckpt_dir, trace_k=tk)
        rep = audit(store, key, row, local_q, trace_k=None, local_source=source,
                    max_kept_lines=args.max_kept_lines, a1_done=a1_done)
    except CouldNotCheck as e:
        print(f'could not check: {e}')
        return UNCHECKED
    except Exception as e:              # never a traceback, never exit 1
        print(f'could not check: {type(e).__name__}: {e}')
        return UNCHECKED
    print(rep.text(cell_label(key)))
    return rep.status


if __name__ == '__main__':
    sys.exit(main())
