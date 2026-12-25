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
not match their entry is malformed: FAIL, never "not checked".  No data file
is unpacked past piece_store.MAX_UNPACKED (64 MiB): one that would be is
refused (FAIL), so a small, highly packed file cannot exhaust the audit.

A data file the mirror left out because it was over DynamoDB's 400 KB item
limit (a version 1 record's `data_skipped`) is reported as not checked, and so are
the totals it would feed (Q lines, Q_count, survivors): the result is then
INCOMPLETE (exit 2) at best, never PASS.  A record the mirror never wrote
(it fell behind, a write failed, the run ended first) is a missing piece: FAIL.

Run (reads DynamoDB only; needs botocore and read access to the table):
  python3 cluster/audit_cell.py --test-run RUN \\
      --cell B13.1.7 --results RUN_DIR/results.jsonl [--ckpt-dir RUN_DIR/ckpt]
      [--local-q FILE_OR_FOLDER] [--table pisot-pieces] [--region us-east-1]

--table and --region default to PISOT_PIECES_TABLE and PISOT_PIECES_REGION,
else pisot-pieces and us-east-1.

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
import argparse, collections, hashlib, json, os, re, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.join(os.path.dirname(HERE), 'muse-resume', 'pipeline')
for _p in (HERE, PIPELINE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import q_search                      # noqa: E402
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


def set_sha256(lines):
    """sha256 of the sorted distinct lines, one per line."""
    return hashlib.sha256(''.join(ln + '\n' for ln in sorted(set(lines))).encode()).hexdigest()


def canon(obj):
    return json.dumps(obj, sort_keys=True)


def first_queue(key, trace_k):
    """The queue load_or_init_split makes for a fresh cell, built in a scratch
    folder so no checkpoint is read or written."""
    old = q_search.CKPT_DIR
    with tempfile.TemporaryDirectory() as d:
        q_search.CKPT_DIR = d
        try:
            return q_search.load_or_init_split(*key, trace_k=trace_k)['queue']
        finally:
            q_search.CKPT_DIR = old


def expected_children(rec, key, trace_k):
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
    kids = q_search._split_spec(q_search._spec_ranges(spec), t, L, ceil, depth=depth)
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


def audit(store, key, row, local_q=None, trace_k=None, local_source='the given lines'):
    """Check cell `key`'s pieces in `store` (a piece_store.PieceStore) against
    its local results row (a dict, or None) and local Q lines (a list, or None
    when they are not available; `local_source` names where they came from,
    for the report). Returns a Report."""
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
        rep.fail('roots.json is missing: the mirror never wrote this cell (a cell finished '
                 'from the A1 qcache, or resumed before the mirror saw it, is skipped); '
                 'nothing else was checked.')
        return rep
    ident = roots_rec.get('identity') or {}
    if trace_k is None:
        trace_k = ident.get('trace_k', 2)

    # 1. Identity and roots.
    if ident.get('enum_q_version') != q_search.ENUM_Q_VERSION:
        rep.fail(f'the run used enum_q version {ident.get("enum_q_version")}, this checkout '
                 f'has {q_search.ENUM_Q_VERSION}: the recomputed pieces would not compare.')
    if ident.get('mode') != q_search._enum_q_mode(case, delta):
        rep.fail(f'identity mode {ident.get("mode")!r} is not this cell\'s '
                 f'{q_search._enum_q_mode(case, delta)!r}.')
    if roots_rec.get('cell') != cell:
        rep.fail(f'roots.json names cell {roots_rec.get("cell")!r}, not {cell}.')
    want = first_queue(key, trace_k)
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
        rep.ok(f'roots.json equals the {len(want)} first pieces load_or_init_split makes.')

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
                exp = expected_children(rec, key, trace_k)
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
    # line count); everything after that is the same for both.
    all_q, all_surv, rec_q, data_bad = [], [], 0, 0
    not_stored = {'q.txt.gz': [], 'surv.jsonl.gz': []}     # pids whose file was left out
    for pid in sorted(set(cov.leaves) | set(cov.splits)):
        rec = outs.get(pid)
        if not rec or rec.get('kind') not in ('done', 'partial'):
            continue
        rec_q += rec.get('Q_count', 0)
        by_name = {d.get('name'): d for d in rec.get('data') or []}
        marked = rec.get('data_skipped', [])
        if not isinstance(marked, list) or not set(marked) <= set(not_stored):
            rep.fail(f'piece {pid}: data_skipped {marked!r} is not a list of data file names.')
            data_bad += 1
            marked = []
        for name in ('q.txt.gz', 'surv.jsonl.gz'):
            ref = by_name.get(name)
            if ref is None:
                rep.fail(f'piece {pid}: no {name}.')
                data_bad += 1
                continue
            if name in marked or ref.get('skipped'):
                rep.skip(f'piece {pid}: {name} ({ref.get("bytes")} bytes) was not stored: '
                         f'over the DynamoDB item limit, so it was not checked.')
                not_stored[name].append(pid)
                continue
            try:
                raw = store.get_data(cell, ref)
                # never more than piece_store.MAX_UNPACKED bytes (ValueError above)
                text = piece_store.gunzip(raw).decode('utf-8')
            except ValueError as e:
                rep.fail(f'piece {pid}: {name} is corrupted: {e}')
                data_bad += 1
                continue
            except Exception as e:
                rep.fail(f'piece {pid}: {name} could not be read or unpacked ({e!r}).')
                data_bad += 1
                continue
            lines = q_lines(text)
            if ref.get('lines') is not None and ref['lines'] != len(lines):
                rep.fail(f'piece {pid}: {name} has {len(lines)} lines, its entry says {ref["lines"]}.')
                data_bad += 1
            if name == 'q.txt.gz':
                if len(lines) != rec.get('Q_count'):
                    rep.fail(f'piece {pid}: {len(lines)} Q lines, record says {rec.get("Q_count")}.')
                    data_bad += 1
                all_q += lines
            else:
                if len(lines) != rec.get('survivors'):
                    rep.fail(f'piece {pid}: {len(lines)} survivors, record says {rec.get("survivors")}.')
                    data_bad += 1
                try:
                    all_surv += [canon(json.loads(ln)) for ln in lines]
                except ValueError as e:
                    rep.fail(f'piece {pid}: a survivor line is not JSON ({e}).')
                    data_bad += 1
    q_gone, surv_gone = not_stored['q.txt.gz'], not_stored['surv.jsonl.gz']
    if not data_bad:
        rep.ok('every data file (own item or inline) matches its sha256, line count and '
               'record.' if not
               (q_gone or surv_gone) else
               'every data file that was stored matches its sha256, line count and record.')

    # 5. Q lines and survivors against the local result.  A Q file that was
    # not stored leaves its lines out of every total below, so those totals
    # are not compared (never passed); a duplicate among the lines that were
    # read is still a failure.
    gone = (f'{len(q_gone)} piece(s) have no stored Q file ({", ".join(q_gone[:8])}'
            + (' ...' if len(q_gone) > 8 else '') + ')')
    distinct = set(all_q)
    if len(distinct) != len(all_q):
        rep.fail(f'{len(all_q) - len(distinct)} Q line(s) appear in more than one piece.')
    elif q_gone:
        rep.skip(f'no Q line appears twice among the {len(all_q)} stored, but {gone}.')
    else:
        rep.ok(f'no Q line appears twice ({len(all_q)} lines).')
    if q_gone:
        rep.skip(f'the records\' Q total ({rec_q}) was not compared with the files: {gone}.')
    elif rec_q != len(all_q):
        rep.fail(f'records add up to {rec_q} Q lines, their files hold {len(all_q)}.')
    if row is None:
        rep.skip('no local results row for this cell: Q_count and survivors were not compared.')
    else:
        if q_gone:
            rep.skip(f'local Q_count ({row.get("Q_count")}) was not compared: {gone}.')
        elif row.get('Q_count') != len(all_q) or row.get('Q_count') != rec_q:
            rep.fail(f'local Q_count is {row.get("Q_count")}, the pieces hold {len(all_q)} '
                     f'(records say {rec_q}).')
        else:
            rep.ok(f'Q_count matches the local result ({len(all_q)}).')
        local_surv = collections.Counter(canon(s) for s in row.get('survivors') or [])
        if surv_gone:
            rep.skip(f'survivors were not compared: {len(surv_gone)} piece(s) have no stored '
                     f'survivors file ({", ".join(surv_gone[:8])}'
                     + (' ...' if len(surv_gone) > 8 else '') + ').')
        elif collections.Counter(all_surv) != local_surv:
            rep.fail(f'the pieces hold {len(all_surv)} survivors that are not the '
                     f'{sum(local_surv.values())} of the local result.')
        else:
            rep.ok(f'survivors equal the local result ({len(all_surv)}).')
    if local_q is None:
        rep.skip('the local Q lines are not available (a finished cell\'s parts folder is '
                 'removed and only an A1 cell keeps a qcache; give --local-q), so the Q '
                 'set was not compared.')
    elif q_gone:
        rep.skip(f'the Q set was not compared with the local one from {local_source}: {gone}.')
    else:
        a, b = set_sha256(all_q), set_sha256(local_q)
        if a != b:
            rep.fail(f'the Q set of the pieces (sha256 {a[:16]}, {len(distinct)} lines) is not '
                     f'the local one from {local_source} (sha256 {b[:16]}, '
                     f'{len(set(local_q))} lines).')
        else:
            rep.ok(f'the Q set equals the local one from {local_source} (sha256 {a[:16]}).')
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
            cand.append((q_search._qcache_path(t, L, ceil, mode='A1B0', trace_k=trace_k),
                         'the A1 qcache'))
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


def open_store(test_run, table, region):
    """DynamoPieceStore of the test run's namespace (test-runs/<run id>)."""
    if not RUN_ID_RE.fullmatch(test_run or ''):
        raise CouldNotCheck(f'--test-run {test_run!r}: use 1-64 letters, digits, ".", "_" '
                            'or "-", starting with a letter or digit.')
    from piece_store_dynamo import DynamoPieceStore
    try:
        return DynamoPieceStore(table=table, region=region, namespace=f'test-runs/{test_run}')
    except ImportError as e:
        raise CouldNotCheck(f'botocore, the in-process DynamoDB client, cannot be imported '
                            f'({e}); records are never read through the aws command '
                            'line') from e


def main(argv=None, store=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--test-run', required=True,
                    help='the run id; its records are under test-runs/<run id> in the table')
    ap.add_argument('--table', default=os.environ.get('PISOT_PIECES_TABLE') or 'pisot-pieces',
                    help='DynamoDB table (default: PISOT_PIECES_TABLE, else pisot-pieces)')
    ap.add_argument('--region', default=os.environ.get('PISOT_PIECES_REGION') or 'us-east-1',
                    help='its region (default: PISOT_PIECES_REGION, else us-east-1)')
    ap.add_argument('--cell', required=True, help='B13.1.7 or B_13_d1_L7')
    ap.add_argument('--results', required=True, help="the run's results.jsonl")
    ap.add_argument('--ckpt-dir', default='', help="the run's ckpt folder (local Q lines)")
    ap.add_argument('--local-q', default='', help='a file or folder of the local Q lines')
    args = ap.parse_args(argv)          # a usage error exits 2 with argparse's message
    try:
        key = parse_cell(args.cell)
        if store is None:
            store = open_store(args.test_run, args.table, args.region)
        try:
            row = read_row(args.results, key)
        except OSError as e:
            raise CouldNotCheck(f'the results file {args.results} cannot be read '
                                f'({e.strerror or e})') from e
        tk = local_trace_k(store, cell_label(key))
        local_q, source = read_local_q(key, args.local_q, args.ckpt_dir, trace_k=tk)
        rep = audit(store, key, row, local_q, trace_k=None, local_source=source)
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
