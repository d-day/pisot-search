#!/usr/bin/env python3
"""Pieces of a cell kept in S3, so any node can run any open piece (Part B of
docs/GRANULAR_WORK_DESIGN.md).  Library only: nothing calls it yet, and it
changes nothing about how cells run or what counts toward the proof.

Layout under the queue prefix of an S3WorkQueue:

  pieces/<cell>/roots.json                          the cell's initial pieces (created once)
  pieces/<cell>/open/<pid>.json                     a runnable piece
  pieces/<cell>/claims/<pid>.json                   piece lease (record only; no heartbeat here)
  pieces/<cell>/out/<pid>.json                      the ONE commit record of a piece
  pieces/<cell>/data/<pid>/<attempt>/q.txt.gz       Q lines of that attempt
  pieces/<cell>/data/<pid>/<attempt>/surv.jsonl.gz  survivors of that attempt

Out records come in two versions; a cell may hold both:
  v 1  each data file of a `done`/`partial` record is its own object (the
       data/ keys above); the entry names it by `key`.
  v 2  each data file sits INSIDE the out record: the entry carries the
       gzipped bytes as base64 in `b64` (no `key`, no data object), next to
       the same name, sha256, bytes and lines.  One write per finished
       piece instead of three.  validate_out() decodes the bytes and checks
       them against the entry's size, sha256 and line count, so a v2 record
       whose inline bytes are missing, undecodable or do not match is
       invalid.
Any other version is refused, as before.  roots.json and claims stay v 1.

A piece id (pid) is the first 16 hex of sha256 of json.dumps(spec,
sort_keys=True): the same value the shadow ledger calls spec_hash.

<cell> is worker.py's S3 task key text, f'{case}_{t}_d{delta}_L{L}'.
s3_queue.py puts task keys into S3 keys raw, with no escaping; cell_key()
keeps the text unchanged too but refuses any character outside
[A-Za-z0-9_.-] (such as '/'), so a cell can never reach another cell's keys.

Strictness, because the records feed a proof:
  * a read never turns an S3 error into "absent": only NoSuchKey / 404 is
    absence, anything else raises S3Transient;
  * conditional writes report one of four results ('written', 'exists',
    'conflict', 'unknown') instead of True/False, and an unclear write is
    settled by reading the object back;
  * data is named per attempt (a random 12-hex string) and never overwritten;
  * walk() reports missing, duplicate, orphan and invalid pieces.

Speed: list_out(), list_open() and assemble() fetch records one at a time.
They are meant for small cells and tests.  At about 0.5-1 s per object on
the aws CLI path, PR-3/4 must fetch in parallel or in batches.

A stop with no progress is never committed.  A resumed piece that stops
again at its own cursor gets back exactly one child, identical to itself
(q_search._continue_specs).  Committing that would take the piece's only out
key and leave no place for the attempt that does the work, so validate_out()
rejects any record whose children include its own pid.  The caller commits
nothing and the piece is retried, as after an atomic timeout or an error.
"""
import base64, binascii, hashlib, json, math, os, re, subprocess, sys, tempfile, threading, time
import uuid, zlib
from dataclasses import asdict, dataclass, field

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from s3_queue import S3Transient  # noqa: E402

RECORD_VERSION = 1
INLINE_VERSION = 2                       # out records whose data files sit inside them
SPILL_VERSION = 3                        # out records whose data entries are inline b64 or S3 pointers
OUT_VERSIONS = (RECORD_VERSION, INLINE_VERSION, SPILL_VERSION)
# The most a reader unpacks of one data file.  Chosen from real files (700
# Q parts, 10 cell Q files, 23 survivor files from t=8..12 runs, packed as
# piece_mirror does): the largest unpacks to 1,567,150 bytes and the highest
# unpacked/packed ratio is 8.9; a stored file also fits one 400 KiB item, so
# at that ratio about 3.6 MB.  8 MiB is over 4x the first and 2x the second.
MAX_UNPACKED = 8 * 1024 * 1024
_UNPACK_CHUNK = 1 << 16
KINDS = ('done', 'partial', 'split')
DATA_NAMES = ('q.txt.gz', 'surv.jsonl.gz')
STAT_KEYS = ('prefilter_rejected', 'mod2_rejected', 'exact_checked')
IDENTITY_KEYS = ('enum_q_version', 'code_id', 'mode', 'trace_k', 'split_depth',
                 'research', 'caps')
# Optional `research_counters` of an out record: enum_q's research counters for that attempt.
# Measurement only: outside the identity, the pid and every hash. All are summed over a cell's
# pieces except these, which name a setting and take the maximum.
COUNTER_MAX_KEYS = ('a1b0_alive_mode', 'cube_pair_mode', 'cp_probe_mode', 'cp_probe_m2',
                    'cpa_mode', 'cpc_mode', 'tz_exact', 'lf_exact', 'a14x', 'en_exact', 'tzp_exact',
                    'lat_exact', 'am_exact', 'lat_exact_gram_max_ppm')
_COUNTER_NAME = re.compile(r'^[a-z][a-z0-9_]{0,39}$')
_HEX12 = re.compile(r'^[0-9a-f]{12}$')
_HEX16 = re.compile(r'^[0-9a-f]{16}$')
_HEX64 = re.compile(r'^[0-9a-f]{64}$')
_CELL_OK = re.compile(r'^[A-Za-z0-9_.\-]+$')

# Error codes S3 (boto3 or the aws CLI) uses for each outcome.
_EXISTS_CODES = {'PreconditionFailed', '412'}
_CONFLICT_CODES = {'ConditionalRequestConflict', '409'}
_ABSENT_CODES = {'NoSuchKey', '404', 'NotFound'}


# ---------------------------------------------------------------------------
# pure helpers (no S3)
# ---------------------------------------------------------------------------
def pid_of(spec):
    """Piece id: first 16 hex of sha256 of json.dumps(spec, sort_keys=True).
    Equal to the shadow ledger's spec_hash for the same spec."""
    return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:16]


def cell_key(cell):
    """The cell's key text, as worker.py uses it for S3 task keys
    (f'{case}_{t}_d{delta}_L{L}').  Accepts that string or the
    (case, t, delta, L) tuple.  The text is used unchanged (no escaping);
    a key with any character outside [A-Za-z0-9_.-] is refused with
    ValueError."""
    if isinstance(cell, (tuple, list)):
        if len(cell) != 4:
            raise ValueError(f'cell tuple must be (case, t, delta, L), got {cell!r}')
        case, t, delta, L = cell
        cell = f'{case}_{t}_d{delta}_L{L}'
    if not isinstance(cell, str) or not _CELL_OK.match(cell):
        raise ValueError(f'cell key {cell!r} is not safe inside an S3 key')
    return cell


def new_attempt():
    """A fresh random attempt id (12 hex).  Never derived from the spec: two
    runs of one piece may stop at different cursors, so their data must not
    share a key."""
    return uuid.uuid4().hex[:12]


def roots_name(cell):
    return f'pieces/{cell_key(cell)}/roots.json'


def open_name(cell, pid):
    return f'pieces/{cell_key(cell)}/open/{_check_pid(pid)}.json'


def claim_name(cell, pid):
    return f'pieces/{cell_key(cell)}/claims/{_check_pid(pid)}.json'


def out_name(cell, pid):
    return f'pieces/{cell_key(cell)}/out/{_check_pid(pid)}.json'


def data_name(cell, pid, attempt, name):
    if not isinstance(attempt, str) or not _HEX12.match(attempt):
        raise ValueError(f'attempt {attempt!r} is not 12 lowercase hex')
    if name not in DATA_NAMES:
        raise ValueError(f'data name {name!r} is not one of {DATA_NAMES}')
    return f'pieces/{cell_key(cell)}/data/{_check_pid(pid)}/{attempt}/{name}'


def _check_pid(pid):
    if not isinstance(pid, str) or not _HEX16.match(pid):
        raise ValueError(f'pid {pid!r} is not 16 lowercase hex')
    return pid


def _canon(obj):
    """JSON round trip: tuples become lists, so a record compares equal to
    itself after it has been written and read back."""
    return json.loads(json.dumps(obj, sort_keys=True))


def encode_record(rec):
    return json.dumps(rec, sort_keys=True).encode('utf-8')


def make_identity(**kw):
    """The identity a cell's pieces must share: checks the required keys exist
    and normalises (research becomes a sorted list, everything goes through a
    JSON round trip).  Extra keys are kept.

    code_id is an opaque, non-empty string.  PR-2 fills it from the
    checkpoint compatibility tuple (enum version, trace_k, mode, research;
    ckpt_sync.py _expected_compat), NOT from a hash of the enum_q binary:
    nodes can build different binaries from the same source, and pieces
    from them must still be able to join one cell."""
    missing = [k for k in IDENTITY_KEYS if k not in kw]
    if missing:
        raise ValueError(f'identity is missing {", ".join(missing)}')
    if not isinstance(kw['code_id'], str) or not kw['code_id']:
        raise ValueError(f'identity code_id must be a non-empty string, got {kw["code_id"]!r}')
    for k in ('trace_k', 'split_depth'):
        if not isinstance(kw[k], int) or isinstance(kw[k], bool):
            raise ValueError(f'identity {k} must be an int, got {kw[k]!r}')
    if kw['split_depth'] < 0:
        raise ValueError(f'identity split_depth must be >= 0, got {kw["split_depth"]}')
    research = kw['research']
    if research is None:
        research = []
    elif isinstance(research, str):
        research = [research] if research else []
    research = sorted(str(r) for r in research)
    ident = dict(kw, research=research)
    try:
        return _canon(ident)
    except (TypeError, ValueError) as e:
        raise ValueError(f'identity is not JSON serialisable: {e}') from e


def _check_identity(ident, where):
    if not isinstance(ident, dict):
        raise ValueError(f'{where}: identity missing or not an object')
    missing = [k for k in IDENTITY_KEYS if k not in ident]
    if missing:
        raise ValueError(f'{where}: identity is missing {", ".join(missing)}')
    if not isinstance(ident['code_id'], str) or not ident['code_id']:
        raise ValueError(f'{where}: identity code_id must be a non-empty string')


def _nonneg_int(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def make_roots(cell, identity, specs, created_ts=None):
    """The roots.json record for a cell whose initial pieces are `specs` (in
    queue order).  Each item is a spec, or a {"pid", "spec"} entry whose pid
    must match its spec."""
    cell = cell_key(cell)
    _check_identity(identity, 'roots')
    specs = list(specs)
    for i, s in enumerate(specs):
        if isinstance(s, dict) and 'spec' in s:
            if 'pid' in s and s['pid'] != pid_of(s['spec']):
                raise ValueError(f'roots: entry {i} pid does not match its spec')
            specs[i] = s['spec']
    specs = _canon(specs)
    if not specs:
        raise ValueError('roots: a cell needs at least one initial piece')
    roots = [{'pid': pid_of(s), 'spec': s} for s in specs]
    pids = [r['pid'] for r in roots]
    if len(set(pids)) != len(pids):
        raise ValueError('roots: two initial pieces have the same pid')
    return {'v': RECORD_VERSION, 'cell': cell, 'identity': _canon(identity),
            'roots': roots, 'roots_sha256': roots_sha256(pids),
            'created_ts': time.time() if created_ts is None else created_ts}


def roots_sha256(pids):
    return hashlib.sha256(json.dumps(list(pids)).encode()).hexdigest()


def validate_roots(rec):
    """Raise ValueError unless rec is a well-formed roots.json record."""
    if not isinstance(rec, dict):
        raise ValueError('roots: record is not an object')
    if rec.get('v') != RECORD_VERSION:
        raise ValueError(f'roots: unknown record version {rec.get("v")!r}')
    cell_key(rec.get('cell'))
    _check_identity(rec.get('identity'), 'roots')
    roots = rec.get('roots')
    if not isinstance(roots, list) or not roots:
        raise ValueError('roots: no initial pieces')
    pids = []
    for r in roots:
        if not isinstance(r, dict) or 'spec' not in r:
            raise ValueError('roots: a root has no spec')
        if r.get('pid') != pid_of(r['spec']):
            raise ValueError(f'roots: root pid {r.get("pid")!r} does not match its spec')
        pids.append(r['pid'])
    if rec.get('roots_sha256') != roots_sha256(pids):
        raise ValueError('roots: roots_sha256 does not match the listed pids')


def validate_out(rec):
    """Raise ValueError (plain message) unless rec is a well-formed out record.

    done    => no children, data present, cursor null
    partial => cursor not null, children non-empty, data present
    split   => no data, children non-empty, cursor null, Q_count = survivors = 0
    Every child pid is pid_of(its spec) and unique in the record; the record's
    pid is pid_of(spec); identity present; data keys point at this record's own
    pid and attempt.  No child may equal the record itself: that is a stop
    with no progress, which must not be committed (the piece is retried).
    It does not compare Q_count or survivors with the data files' line
    counts; the audit (PR-2) checks those.

    Version 1 or 2 (an int; anything else, 2.0 and true included, is an
    unknown version); a split record is always version 1.  A v1 data entry
    names its object by `key` and carries no inline bytes.  A v2 data entry
    has no `key` and no `skipped`, the record no `data_skipped`, and its
    `b64` bytes must decode and match the entry's bytes, sha256 and lines
    (inline_bytes())."""
    if not isinstance(rec, dict):
        raise ValueError('out record is not an object')
    v = rec.get('v')
    if type(v) is not int or v not in OUT_VERSIONS:
        raise ValueError(f'unknown record version {v!r}')
    kind = rec.get('kind')
    if kind not in KINDS:
        raise ValueError(f'kind {kind!r} is not one of {KINDS}')
    if kind == 'split' and v != RECORD_VERSION:
        raise ValueError(f'a split record keeps no data, so it is version {RECORD_VERSION}, '
                         f'not {v!r}')
    if 'spec' not in rec:
        raise ValueError('record has no spec')
    pid = rec.get('pid')
    if pid != pid_of(rec['spec']):
        raise ValueError(f'pid {pid!r} does not match pid_of(spec) = {pid_of(rec["spec"])}')
    cell = cell_key(rec.get('cell'))
    attempt = rec.get('attempt')
    if not isinstance(attempt, str) or not _HEX12.match(attempt):
        raise ValueError(f'attempt {attempt!r} is not 12 lowercase hex')
    _check_identity(rec.get('identity'), f'out {pid}')
    if not _nonneg_int(rec.get('split_depth')):
        raise ValueError(f'split_depth {rec.get("split_depth")!r} is not an int >= 0')
    for k in ('Q_count', 'survivors', 'nodes'):
        if not _nonneg_int(rec.get(k)):
            raise ValueError(f'{k} {rec.get(k)!r} is not an int >= 0')
    if not isinstance(rec.get('host'), str):
        raise ValueError('host missing')
    if not isinstance(rec.get('ts'), (int, float)) or isinstance(rec.get('ts'), bool):
        raise ValueError('ts missing')
    if 'elapsed' in rec:
        el = rec['elapsed']
        if isinstance(el, bool) or not isinstance(el, (int, float)) or not math.isfinite(el) or el < 0:
            raise ValueError(f'elapsed {el!r} is not a finite number >= 0')
    if 'stats' in rec:
        st = rec['stats']
        if not isinstance(st, dict):
            raise ValueError(f'stats {st!r} is not an object')
        for sk, sv in st.items():
            if not _nonneg_int(sv):
                raise ValueError(f'stats[{sk!r}] {sv!r} is not an int >= 0')
    if 'research_counters' in rec:
        rc = rec['research_counters']
        if not isinstance(rc, dict):
            raise ValueError(f'research_counters {rc!r} is not an object')
        for ck, cv in rc.items():
            if not _COUNTER_NAME.match(str(ck)) or not _nonneg_int(cv):
                raise ValueError(f'research_counters[{ck!r}] {cv!r} is not a counter name with an int >= 0')

    cursor = rec.get('cursor', 'absent')
    if cursor == 'absent':
        raise ValueError('cursor missing (use null)')
    if kind == 'partial':
        if not isinstance(cursor, list) or not cursor or \
                not all(isinstance(c, int) and not isinstance(c, bool) for c in cursor):
            raise ValueError('partial record needs a non-empty cursor of ints')
    elif cursor is not None:
        raise ValueError(f'{kind} record must have cursor null')

    children = rec.get('children')
    if not isinstance(children, list):
        raise ValueError('children missing')
    if kind == 'done' and children:
        raise ValueError('done record must have no children')
    if kind in ('partial', 'split') and not children:
        raise ValueError(f'{kind} record needs children')
    seen = set()
    for c in children:
        if not isinstance(c, dict) or 'spec' not in c:
            raise ValueError('a child has no spec')
        if c.get('pid') != pid_of(c['spec']):
            raise ValueError(f'child pid {c.get("pid")!r} does not match its spec')
        if c['pid'] in seen:
            raise ValueError(f'child pid {c["pid"]} listed twice')
        if c['pid'] == pid:
            raise ValueError(f'piece {pid} lists itself as a child: a stop with no progress '
                             f'must not be committed; commit nothing and retry the piece')
        seen.add(c['pid'])

    data = rec.get('data')
    if not isinstance(data, list):
        raise ValueError('data missing')
    if kind == 'split':
        if data:
            raise ValueError('split record must have no data')
        if rec['Q_count'] or rec['survivors']:
            raise ValueError('split record keeps no data, so Q_count and survivors must be 0')
    else:
        names = sorted(str(d.get('name')) for d in data if isinstance(d, dict))
        if len(names) != len(data) or names != sorted(DATA_NAMES):
            raise ValueError(f'{kind} record needs exactly the data files {DATA_NAMES}')
        for d in data:
            if v == RECORD_VERSION:
                want = data_name(cell, pid, attempt, d['name'])
                if d.get('key') != want:
                    raise ValueError(f'data key {d.get("key")!r} should be {want!r}')
                if 'b64' in d:
                    raise ValueError(f'data {d["name"]}: a version 1 entry names its object '
                                     f'and carries no inline bytes (b64)')
                if 'pointer' in d:
                    raise ValueError(f'data {d["name"]}: a version 1 entry carries no S3 pointer')
            elif v == INLINE_VERSION:
                for k in ('key', 'skipped', 'pointer'):
                    if k in d:
                        raise ValueError(f'data {d["name"]}: a version 2 entry has its bytes '
                                         f'inline and no {k!r}')
            else:
                for k in ('key', 'skipped'):
                    if k in d:
                        raise ValueError(f'data {d["name"]}: a version 3 entry carries no {k!r}')
                if ('b64' in d) == ('pointer' in d):
                    raise ValueError(f'data {d["name"]}: a version 3 entry needs exactly one of '
                                     f'b64 or pointer')
            if not isinstance(d.get('sha256'), str) or not _HEX64.match(d['sha256']):
                raise ValueError(f'data {d["name"]}: sha256 is not 64 lowercase hex')
            for k in ('bytes', 'lines'):
                if not _nonneg_int(d.get(k)):
                    raise ValueError(f'data {d["name"]}: {k} is not an int >= 0')
            if v == INLINE_VERSION or (v == SPILL_VERSION and 'b64' in d):
                inline_bytes(d)
            elif v == SPILL_VERSION:
                validate_pointer(d, bind=(cell, pid))
    if v == SPILL_VERSION and kind != 'split' and not any('pointer' in d for d in data):
        raise ValueError('a version 3 record spills at least one data file to S3; '
                         'all-inline data is version 2')
    if v in (INLINE_VERSION, SPILL_VERSION) and 'data_skipped' in rec:
        raise ValueError(f'a version {v} record keeps every data file stored, so it has no '
                         'data_skipped')


def sum_counters(dicts):
    """One {name: int} from many: sums, except COUNTER_MAX_KEYS (maximum). Names come out in
    reading order, with cube_pair_4 before cube_pair_10."""
    out = {}
    for d in dicts:
        for k, v in d.items():
            out[k] = max(out.get(k, 0), v) if k in COUNTER_MAX_KEYS else out.get(k, 0) + v
    return {k: out[k] for k in sorted(
        out, key=lambda k: [int(p) if p.isdigit() else p for p in re.split(r'(\d+)', k)])}


def make_out(kind, spec, cell, attempt, identity, *, split_depth, children=(), data=(),
             cursor=None, Q_count=0, survivors=0, nodes=0, host='', ts=None,
             version=RECORD_VERSION, elapsed=None, stats=None, research_counters=None):
    """Build (and validate) an out record.  children are specs; their pids
    are computed here.  version 1 takes data entries from put_data(),
    version 2 entries from inline_entry().

    split_depth is required and is the depth the local call ACTUALLY used to
    make the children, not the identity's value: for `split`,
    q_search._split_spec uses `_split_depth(t) or 3`; for `partial`,
    q_search._continue_specs uses `_split_depth(t)` (which may be 0).  For
    `done` pass `_split_depth(t)`.  The audit recomputes the children with
    exactly this depth."""
    spec = _canon(spec)
    rec = {'v': version, 'kind': kind, 'pid': pid_of(spec), 'spec': spec,
           'cell': cell_key(cell), 'attempt': attempt, 'identity': _canon(identity),
           'cursor': _canon(cursor) if cursor is not None else None,
           'split_depth': split_depth,
           'children': [{'pid': pid_of(c), 'spec': c} for c in _canon(list(children))],
           'data': _canon(list(data)), 'Q_count': Q_count, 'survivors': survivors,
           'nodes': nodes, 'host': host, 'ts': time.time() if ts is None else ts}
    if elapsed is not None:
        rec['elapsed'] = round(max(0.0, float(elapsed)), 3)
    if stats is not None:
        rec['stats'] = {k: int(stats.get(k, 0)) for k in STAT_KEYS}
    if research_counters:
        rec['research_counters'] = dict(research_counters)
    validate_out(rec)
    return rec


def make_claim(cell, pid, host, ts=None, session=None):
    """A piece lease record (PR-4 will write and renew these; nothing here
    does)."""
    return {'v': RECORD_VERSION, 'cell': cell_key(cell), 'pid': _check_pid(pid),
            'host': host, 'session': session,
            'ts': int(time.time()) if ts is None else ts}


def iter_gunzip(data_bytes, cap=MAX_UNPACKED):
    """The unpacked bytes of gzip data, in chunks, never more than `cap`
    bytes in all members together (None: no cap; only for data this process
    just packed).  Accepts nothing at all, or one or more gzip members with
    NUL padding after a member.  It never accepts what gzip.decompress
    refuses (fuzzed against it, about 14,000 inputs), and it is stricter on
    purpose: zlib refuses reserved header flag bits and a bad header CRC
    (FHCRC), which gzip.decompress accepts (or, on Python 3.15, refuses).
    Raises ValueError for anything it refuses (not gzip, cut short, trailing
    garbage, those header faults) and as soon as the unpacked size passes
    `cap`, so a small, highly packed file cannot make a reader unpack more
    than `cap` bytes.  What a caller keeps of the chunks is up to it."""
    rest = bytes(data_bytes)
    if not rest:
        return
    total = 0
    while True:
        d = zlib.decompressobj(wbits=31)            # one gzip member
        buf = rest
        try:
            while True:
                out = d.decompress(buf, _UNPACK_CHUNK)
                if out:
                    total += len(out)
                    if cap is not None and total > cap:
                        raise ValueError(f'gzip data unpacks to more than {cap} bytes '
                                         f'(the limit); not unpacked further')
                    yield out
                buf = d.unconsumed_tail
                if d.eof:
                    break
                if not buf and not out:
                    raise ValueError('gzip data ends before the end of its stream')
        except zlib.error as e:
            raise ValueError(f'not valid gzip data ({e})') from e
        rest = d.unused_data.lstrip(b'\0')
        if not rest:
            return


def gunzip(data_bytes, cap=MAX_UNPACKED):
    """iter_gunzip joined: the whole unpacked bytes.  The output is at most
    `cap` bytes; memory peaks at about twice that while the chunks are
    joined.  Streaming readers use iter_gunzip or iter_lines instead."""
    return b''.join(iter_gunzip(data_bytes, cap))


def iter_lines(data_bytes, cap=MAX_UNPACKED):
    """The lines of gzip data as bytes, without their b'\\n', streamed
    through iter_gunzip (ValueError past `cap` unpacked bytes).  Only the
    current chunk and the line being built are held.  A last line without
    a newline is still yielded; empty data yields nothing."""
    held = []                       # pieces of the line being built
    for chunk in iter_gunzip(data_bytes, cap):
        parts = chunk.split(b'\n')
        if len(parts) == 1:
            held.append(chunk)
            continue
        held.append(parts[0])
        yield b''.join(held)
        yield from parts[1:-1]
        held = [parts[-1]]
    tail = b''.join(held)
    if tail:
        yield tail


def count_lines(data_bytes, name, cap=MAX_UNPACKED):
    """Lines in a data file (gunzipped when the name ends in .gz, streamed
    through iter_gunzip, so never more than `cap` bytes unpacked: ValueError
    above it).  A last line without a newline still counts."""
    if not name.endswith('.gz'):
        raw = bytes(data_bytes)
        n = raw.count(b'\n')
        if raw and not raw.endswith(b'\n'):
            n += 1
        return n
    n, last = 0, None
    for chunk in iter_gunzip(data_bytes, cap):
        n += chunk.count(b'\n')
        last = chunk[-1:]
    if last is not None and last != b'\n':
        n += 1
    return n


def inline_entry(name, data_bytes):
    """The version 2 `data` entry of one data file: name, sha256, bytes and
    lines (computed here, as put_data does) and the bytes themselves as
    base64 text in `b64`.  Nothing is written.  The writer packed these
    bytes itself, so their lines are counted without the reader's cap (a
    reader still refuses them above it)."""
    if name not in DATA_NAMES:
        raise ValueError(f'data name {name!r} is not one of {DATA_NAMES}')
    data_bytes = bytes(data_bytes)
    return {'name': name, 'sha256': hashlib.sha256(data_bytes).hexdigest(),
            'bytes': len(data_bytes), 'lines': count_lines(data_bytes, name, cap=None),
            'b64': base64.b64encode(data_bytes).decode('ascii')}


def pointer_entry(name, data_bytes, pointer):
    """The version 3 `data` entry for one data file spilled to S3 via
    work_list_s3.S3Results.  Checks that the pointer matches the bytes."""
    if name not in DATA_NAMES:
        raise ValueError(f'data name {name!r} is not one of {DATA_NAMES}')
    data_bytes = bytes(data_bytes)
    # The same 8 MiB unpack cap the readers apply: a piece that could never be read back is
    # refused here, before anything is written (the out record is write-once).
    entry = {'name': name, 'sha256': hashlib.sha256(data_bytes).hexdigest(),
             'bytes': len(data_bytes), 'lines': count_lines(data_bytes, name),
             'pointer': _canon(pointer)}
    validate_pointer(entry)
    return entry


_S3_URI = re.compile(r's3://([A-Za-z0-9][A-Za-z0-9.-]{1,62})/(.+)')
_SPILL_TAIL = re.compile(r'wl\.(?P<list>[^/]+)/(?P<item>[^/]+)/a(?P<attempt>[0-9]+)-(?P<sha>[0-9a-f]{16})')


def validate_pointer(ref, bind=None):
    """Validate a version 3 S3 pointer data entry.  Raises ValueError if malformed
    or inconsistent with its entry's sha256 / bytes.

    `bind` is (cell, pid): the pointer's object must then be the one this piece's own
    data file is stored under, `wl.cell.<cell>/<pid>.<name>/a<attempt>-<sha256[:16]>`
    (work_list_s3.S3Results.key_for), so a record cannot point at another cell's, another
    piece's or another file's data.  validate_out always passes it."""
    name = ref.get('name') if isinstance(ref, dict) else None
    ptr = ref.get('pointer') if isinstance(ref, dict) else None
    if not isinstance(ptr, dict):
        raise ValueError(f'data {name}: pointer must be an object')
    uri = ptr.get('s3_uri')
    m = _S3_URI.fullmatch(uri) if isinstance(uri, str) else None
    if m is None or '..' in uri.split('/') or '' in m.group(2).split('/'):
        raise ValueError(f'data {name}: pointer s3_uri {uri!r} is invalid')
    if ptr.get('sha256') != ref.get('sha256'):
        raise ValueError(f'data {name}: pointer sha256 does not match entry sha256')
    for k, v in (('pointer size', ptr.get('size')), ('entry bytes', ref.get('bytes'))):
        if not _nonneg_int(v):
            raise ValueError(f'data {name}: {k} {v!r} is not an exact int >= 0')
    if ptr['size'] != ref['bytes']:
        raise ValueError(f'data {name}: pointer size does not match entry bytes')
    if bind is not None:
        cell, pid = bind          # pid None (get_data knows the cell only): any piece's `name` file
        tail = _SPILL_TAIL.search(m.group(2))
        want = (f'cell.{cell}', f'{pid}.{name}' if pid else f'.{name}')
        if tail is None or tail.group('list') != want[0] \
                or not (tail.group('item') == want[1] if pid else tail.group('item').endswith(want[1])) \
                or not m.group(2).endswith(tail.group(0)) \
                or tail.group('sha') != str(ref.get('sha256'))[:16] \
                or tail.group('attempt') != str(ptr.get('attempt')):
            raise ValueError(f'data {name}: pointer {uri!r} is not this piece\'s own data '
                             f'file ({want[0]}, {want[1]})')
    att = ptr.get('attempt')
    if not isinstance(att, int) or isinstance(att, bool) or att < 1:
        raise ValueError(f'data {name}: pointer attempt must be a positive int')
    for k in ('owner', 'content_type'):
        if not isinstance(ptr.get(k), str) or not ptr[k]:
            raise ValueError(f'data {name}: pointer {k} missing')
    return ptr


def inline_bytes(ref):
    """The bytes of a version 2 data entry, checked: `b64` must be canonical
    base64 that decodes to exactly `bytes` bytes with sha256 `sha256` and,
    unpacked, `lines` lines.  Raises ValueError otherwise (missing,
    undecodable and mismatching bytes alike: never "absent")."""
    name = ref.get('name') if isinstance(ref, dict) else None
    b64 = ref.get('b64') if isinstance(ref, dict) else None
    if not isinstance(b64, str):
        raise ValueError(f'data {name}: no inline bytes (b64)')
    for k in ('bytes', 'lines'):
        if not _nonneg_int(ref.get(k)):
            raise ValueError(f'data {name}: {k} is not an int >= 0')
    try:
        raw = base64.b64decode(b64.encode('ascii'), validate=True)
    except (binascii.Error, ValueError) as e:
        raise ValueError(f'data {name}: inline bytes are not valid base64 ({e})') from e
    if base64.b64encode(raw).decode('ascii') != b64:
        raise ValueError(f'data {name}: inline bytes are not valid base64 (not canonical)')
    if len(raw) != ref.get('bytes'):
        raise ValueError(f'data {name}: inline bytes are {len(raw)} bytes, '
                         f'its entry says {ref.get("bytes")}')
    sha = hashlib.sha256(raw).hexdigest()
    if sha != ref.get('sha256'):
        raise ValueError(f'data {name}: inline bytes have sha256 {sha}, its entry says '
                         f'{ref.get("sha256")}')
    try:
        n = count_lines(raw, str(name))
    except Exception as e:
        raise ValueError(f'data {name}: inline bytes do not unpack ({e!r})') from e
    if n != ref.get('lines'):
        raise ValueError(f'data {name}: inline bytes hold {n} lines, its entry says '
                         f'{ref.get("lines")}')
    return raw


@dataclass
class Coverage:
    """What walk() found.  Lists of pids, in the order they were reached.

    leaves         pids whose record is `done`
    splits         pids whose record is `partial` or `split`
    missing        pids reachable from the roots with no out record yet
    duplicates     pids reached more than once (two parents, a parent listing
                   it twice, a root listed twice, or a longer cycle)
    orphans        out pids not reachable from the roots
    invalid        [(pid or 'roots', reason)] records that fail validation,
                   sit under the wrong key, or carry another cell or identity
    data_refs      data entries of reachable `done`/`partial` records, each a
                   copy with 'pid' added (a v2 entry keeps its inline `b64`)
    complete       no missing, duplicates, orphans or invalid,
                   and at least one leaf
    """
    leaves: list = field(default_factory=list)
    splits: list = field(default_factory=list)
    missing: list = field(default_factory=list)
    duplicates: list = field(default_factory=list)
    orphans: list = field(default_factory=list)
    invalid: list = field(default_factory=list)
    data_refs: list = field(default_factory=list)
    complete: bool = False

    def as_dict(self):
        return asdict(self)

    def problems(self):
        """Plain-English lines, one per problem; empty when complete."""
        out = []
        if self.missing:
            out.append(f'{len(self.missing)} piece(s) have no result yet: {", ".join(self.missing[:10])}')
        if self.duplicates:
            out.append(f'{len(self.duplicates)} piece(s) are reached more than once: {", ".join(self.duplicates[:10])}')
        if self.orphans:
            out.append(f'{len(self.orphans)} result(s) belong to no piece of this cell: {", ".join(self.orphans[:10])}')
        for pid, why in self.invalid[:10]:
            out.append(f'invalid record {pid}: {why}')
        if not self.leaves:
            out.append('no piece has finished')
        return out


def walk(roots_rec, out_recs):
    """Check the structure of a cell's piece tree.

    Reachability starts at the root pids and follows the children of
    `partial`/`split` records.  Each pid may be reached once; a second arrival
    is a duplicate and is not followed again, so cycles cannot loop.

    A record that lists itself as a child (a no-progress stop that should
    never have been committed) fails validate_out, so it lands in `invalid`
    and is not followed; the guard in the loop below is belt and braces.

    It checks structure only; recomputing the children from the spec and
    cursor needs q_search and is the audit's job."""
    cov = Coverage()
    try:
        validate_roots(roots_rec)
    except (ValueError, TypeError, KeyError, AttributeError) as e:
        cov.invalid.append(('roots', str(e)))
        return cov
    cell, ident = roots_rec['cell'], roots_rec['identity']

    # Records that are unusable are reported once and treated as absent for
    # reachability (so their pid shows up as missing too, if reachable).
    good = {}
    for key_pid, rec in sorted(out_recs.items()):
        try:
            validate_out(rec)
            if rec['pid'] != key_pid:
                raise ValueError(f'stored under {key_pid} but its pid is {rec["pid"]}')
            if rec['cell'] != cell:
                raise ValueError(f'belongs to cell {rec["cell"]}, not {cell}')
            if rec['identity'] != ident:
                raise ValueError('identity differs from roots.json')
        except (ValueError, TypeError, KeyError, AttributeError) as e:
            cov.invalid.append((key_pid, str(e) or repr(e)))
            continue
        good[key_pid] = rec

    seen = set()
    dup = []
    queue = []
    for r in roots_rec['roots']:
        if r['pid'] in seen:
            dup.append(r['pid'])
        else:
            seen.add(r['pid'])
            queue.append(r['pid'])
    i = 0
    while i < len(queue):
        pid = queue[i]
        i += 1
        rec = good.get(pid)
        if rec is None:
            if pid not in out_recs:
                cov.missing.append(pid)
            continue
        if rec['kind'] == 'done':
            cov.leaves.append(pid)
        else:
            cov.splits.append(pid)
        for d in rec['data']:
            cov.data_refs.append(dict(d, pid=pid))
        for c in rec['children']:
            cpid = c['pid']
            if cpid == pid:              # unreachable after validate_out; never loop
                cov.invalid.append((pid, 'lists itself as a child'))
            elif cpid in seen:
                dup.append(cpid)
            else:
                seen.add(cpid)
                queue.append(cpid)
    cov.duplicates = sorted(set(dup))
    cov.orphans = sorted(p for p in out_recs if p not in seen)
    cov.complete = bool(cov.leaves) and not (cov.missing or cov.duplicates or cov.orphans
                                             or cov.invalid)
    return cov


def classify_cli_error(returncode, stderr):
    """Map an `aws s3api put-object` result to 'written' | 'exists' |
    'conflict' | 'unknown' from its exit code and stderr text."""
    if returncode == 0:
        return 'written'
    code = _cli_error_code(stderr)
    if code in _EXISTS_CODES:
        return 'exists'
    if code in _CONFLICT_CODES:
        return 'conflict'
    return 'unknown'


def cli_read_absent(stderr):
    """True only if aws CLI stderr says the object does not exist."""
    return _cli_error_code(stderr) in _ABSENT_CODES


def _cli_error_code(stderr):
    # "An error occurred (PreconditionFailed) when calling the PutObject operation: ..."
    m = re.search(r'An error occurred \(([A-Za-z0-9]+)\)', stderr or '')
    return m.group(1) if m else None


def _client_error_code(exc):
    """(code, http_status) of a botocore ClientError (or anything shaped like
    one), else (None, None)."""
    resp = getattr(exc, 'response', None)
    if not isinstance(resp, dict):
        return None, None
    code = str((resp.get('Error') or {}).get('Code') or '') or None
    status = (resp.get('ResponseMetadata') or {}).get('HTTPStatusCode')
    return code, status


def classify_client_error(exc):
    """Map an exception from boto3 put_object to 'exists' | 'conflict' |
    'unknown'.  Only a real S3 error response says something definite; a
    timeout or anything else is 'unknown'."""
    code, status = _client_error_code(exc)
    if code in _EXISTS_CODES or status == 412:
        return 'exists'
    if code in _CONFLICT_CODES or status == 409:
        return 'conflict'
    return 'unknown'


def _client_absent(exc):
    code, status = _client_error_code(exc)
    return code in _ABSENT_CODES or status == 404


# ---------------------------------------------------------------------------
# S3
# ---------------------------------------------------------------------------
class PieceStore:
    """Pieces of cells under the prefix of an S3WorkQueue (reuses its client
    or aws CLI; sets up nothing of its own)."""

    def __init__(self, queue, retries=3, backoff=1.0, host=None, blob_store=None):
        self.q = queue
        self.retries = max(1, int(retries))
        self.backoff = float(backoff)
        self.host = host or getattr(queue, 'host', '')
        self.blob_store = blob_store
        # Diagnostics: how often each path ran.  One store may serve several
        # threads (the piece mirror's writers), so counters change only
        # through _bump, under a lock.
        self.counters = {'put_written': 0, 'put_exists': 0, 'put_conflict': 0,
                         'put_unknown': 0, 'readback': 0, 'read_transient': 0}
        self._counters_lock = threading.Lock()
        # roots.json is write-once, so a copy read once stays true.
        self._roots = {}
        self._roots_lock = threading.Lock()   # one strict read per cell, not one per thread

    def _bump(self, k, v=1):
        with self._counters_lock:
            self.counters[k] = self.counters.get(k, 0) + v

    # ---- transport --------------------------------------------------------
    def _key(self, name):
        return self.q._blob_key(name)

    def _sleep(self, i):
        if self.backoff > 0:
            time.sleep(self.backoff * (i + 1))

    def put_if_absent(self, name, body, content_type='application/json'):
        """Create <prefix>/<name> only if absent.  Returns 'written',
        'exists' (412), 'conflict' (409: a concurrent write, retry) or
        'unknown' (timeout, other error, lost reply: the write may or may not
        have landed).  Never raises for S3 errors."""
        r = self._put_once(self._key(name), body, content_type)
        self._bump('put_' + r)
        return r

    def _put_once(self, s3_key, body, content_type):
        if self.q.s3 is not None:
            try:
                self.q.s3.put_object(Bucket=self.q.bucket, Key=s3_key, Body=body,
                                     ContentType=content_type, IfNoneMatch='*')
                return 'written'
            except Exception as e:
                return classify_client_error(e)
        fd, tmp = tempfile.mkstemp(prefix='piece_put_')
        try:
            with os.fdopen(fd, 'wb') as f:
                f.write(body)
            cmd = [self.q.aws, 's3api', 'put-object', '--bucket', self.q.bucket,
                   '--key', s3_key, '--body', tmp, '--content-type', content_type,
                   '--if-none-match', '*']
            try:
                p = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                   text=True, timeout=120, check=False)
            except (subprocess.TimeoutExpired, OSError):
                return 'unknown'
            return classify_cli_error(p.returncode, p.stderr)
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass

    def get_bytes(self, name):
        """Bytes of <prefix>/<name>, None only if S3 says it does not exist.
        Any other failure, after retries, raises S3Transient."""
        s3_key = self._key(name)
        last = None
        for i in range(self.retries):
            try:
                return self._get_once(s3_key)
            except S3Transient as e:
                last = e
                self._bump('read_transient')
                if i + 1 < self.retries:
                    self._sleep(i)
        raise last

    def _get_once(self, s3_key):
        if self.q.s3 is not None:
            try:
                r = self.q.s3.get_object(Bucket=self.q.bucket, Key=s3_key)
                return r['Body'].read()
            except Exception as e:
                if _client_absent(e):
                    return None
                raise S3Transient(f'get {s3_key}: {e!r}') from e
        fd, tmp = tempfile.mkstemp(prefix='piece_get_')
        os.close(fd)
        try:
            try:
                p = subprocess.run([self.q.aws, 's3api', 'get-object', '--bucket',
                                    self.q.bucket, '--key', s3_key, tmp],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                   text=True, timeout=300, check=False)
            except (subprocess.TimeoutExpired, OSError) as e:
                raise S3Transient(f'get {s3_key}: {e!r}') from e
            if p.returncode != 0:
                if cli_read_absent(p.stderr):
                    return None
                raise S3Transient(f'get {s3_key}: {(p.stderr or "").strip()[:300]}')
            with open(tmp, 'rb') as f:
                return f.read()
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass

    def get_json(self, name):
        """Parsed JSON of <prefix>/<name>, None only if absent.  Unreadable:
        S3Transient.  Not JSON: ValueError."""
        body = self.get_bytes(name)
        if body is None:
            return None
        try:
            return json.loads(body)
        except ValueError as e:
            raise ValueError(f'{name} is not valid JSON: {e}') from e

    def list_names(self, sub):
        """All object names (relative to the queue prefix) under <sub>/,
        paginated.  A failed listing raises S3Transient: a partial list
        must never look like the whole one."""
        pfx = self._key(sub.rstrip('/') + '/')
        strip = len(self._key(''))
        names = []
        token = None
        while True:
            for i in range(self.retries):
                try:
                    r = self._list_page(pfx, token)
                    break
                except S3Transient:
                    self._bump('read_transient')
                    if i + 1 >= self.retries:
                        raise
                    self._sleep(i)
            names += [o['Key'][strip:] for o in r.get('Contents', [])]
            if not r.get('IsTruncated'):
                return names
            token = r.get('NextContinuationToken')
            if not token:
                raise S3Transient(f'list {pfx}: truncated page without a continuation token')

    def _list_page(self, pfx, token):
        if self.q.s3 is not None:
            kw = {'Bucket': self.q.bucket, 'Prefix': pfx}
            if token:
                kw['ContinuationToken'] = token
            try:
                return self.q.s3.list_objects_v2(**kw)
            except Exception as e:
                raise S3Transient(f'list {pfx}: {e!r}') from e
        cmd = [self.q.aws, 's3api', 'list-objects-v2', '--bucket', self.q.bucket,
               '--prefix', pfx, '--output', 'json', '--no-paginate']
        if token:
            cmd += ['--continuation-token', token]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
        except (subprocess.TimeoutExpired, OSError) as e:
            raise S3Transient(f'list {pfx}: {e!r}') from e
        if p.returncode != 0:
            raise S3Transient(f'list {pfx}: {(p.stderr or "").strip()[:300]}')
        if not p.stdout.strip():          # the CLI prints nothing for an empty prefix
            return {'Contents': []}
        try:
            return json.loads(p.stdout)
        except ValueError as e:
            raise S3Transient(f'list {pfx}: unparsable reply') from e

    def _create(self, name, body, same, content_type='application/json'):
        """Write-once with read-back.  `same(existing_bytes)` says whether a
        stored object is the one we meant to write.  Returns
        ('written'|'same'|'different', existing_bytes_or_None).  Raises
        S3Transient if the outcome stays unknown after retries."""
        for i in range(self.retries):
            r = self.put_if_absent(name, body, content_type)
            if r == 'written':
                return 'written', None
            if r == 'conflict':          # another write in flight: try again
                self._sleep(i)
                continue
            # 'exists' or 'unknown': look at what is there.
            self._bump('readback')
            cur = self.get_bytes(name)   # raises S3Transient if unreadable
            if cur is None:
                if r == 'exists':
                    # 412 yet absent: S3 never deletes these, so this is
                    # an inconsistency, not a free slot.
                    raise S3Transient(f'{name}: write refused as existing, but it reads as absent')
                self._sleep(i)           # our write did not land: try again
                continue
            return ('same' if same(cur) else 'different'), cur
        # Out of retries: one last look before giving up.
        cur = self.get_bytes(name)
        if cur is not None:
            return ('same' if same(cur) else 'different'), cur
        raise S3Transient(f'{name}: write outcome still unknown after {self.retries} tries')

    # ---- roots ------------------------------------------------------------
    def put_roots(self, cell, identity, roots):
        """Create pieces/<cell>/roots.json from the cell's initial specs.
        Returns 'created', 'exists_same' (same identity and roots) or
        'exists_different'."""
        rec = make_roots(cell, identity, roots)

        def same(b):
            try:
                cur = json.loads(b)
            except ValueError:
                return False
            return isinstance(cur, dict) and cur.get('identity') == rec['identity'] and \
                cur.get('roots_sha256') == rec['roots_sha256']

        r, _ = self._create(roots_name(cell), encode_record(rec), same)
        return {'written': 'created', 'same': 'exists_same',
                'different': 'exists_different'}[r]

    def get_roots(self, cell):
        """roots.json of the cell, or None if truly absent.  Raises
        S3Transient if unreadable and ValueError if malformed."""
        rec = self.get_json(roots_name(cell))
        if rec is not None:
            validate_roots(rec)
            self._roots[cell_key(cell)] = rec
        return rec

    def _cell_roots(self, cell):
        """roots.json of the cell, from this store's cache or a strict read.
        Absent: ValueError (roots must be created first).  Unreadable:
        S3Transient.  Threads that need the same cell at once share one
        read (the lock is held only until the cell is cached)."""
        rec = self._roots.get(cell_key(cell))
        if rec is None:
            with self._roots_lock:
                rec = self._roots.get(cell_key(cell))
                if rec is None:
                    rec = self.get_roots(cell)
        if rec is None:
            raise ValueError(f'cell {cell_key(cell)} has no roots.json: roots must be '
                             f'created (put_roots) before any piece is committed')
        return rec

    def cell_has_roots(self, cell):
        return self.get_roots(cell) is not None

    # ---- open pieces --------------------------------------------------------
    def publish_open(self, cell, spec, parent=None):
        """Advertise a runnable piece; idempotent.  Returns its pid."""
        spec = _canon(spec)
        pid = pid_of(spec)
        rec = {'pid': pid, 'spec': spec, 'parent': parent, 'created_ts': time.time()}

        def same(b):
            try:
                return json.loads(b).get('spec') == spec
            except (ValueError, AttributeError):
                return False

        r, _ = self._create(open_name(cell, pid), encode_record(rec), same)
        if r == 'different':
            raise ValueError(f'open/{pid}.json holds a different spec (pid collision?)')
        return pid

    def list_open(self, cell):
        return self._list_records(cell, 'open')

    # ---- data -------------------------------------------------------------
    def put_data(self, cell, pid, attempt, name, data_bytes):
        """Write one data file of an attempt (never overwrites).  Returns its
        `data` entry: name, key, sha256 (computed here), bytes, lines."""
        key = data_name(cell, pid, attempt, name)
        data_bytes = bytes(data_bytes)
        sha = hashlib.sha256(data_bytes).hexdigest()
        entry = {'name': name, 'key': key, 'sha256': sha, 'bytes': len(data_bytes),
                 'lines': count_lines(data_bytes, name, cap=None)}   # bytes we packed
        ctype = 'application/gzip' if name.endswith('.gz') else 'application/octet-stream'
        r, _ = self._create(key, data_bytes,
                            lambda b: hashlib.sha256(b).hexdigest() == sha, ctype)
        if r == 'different':
            raise ValueError(f'{key} already holds different bytes; attempt ids must be fresh')
        return entry

    def get_data(self, cell, ref, blob_store=None):
        """Bytes of a data entry, checked against its sha256 and size.
        Raises ValueError on mismatch or if the object is missing.

        A version 2/3 entry with `b64` holds its bytes inline (checked by
        inline_bytes()).  A version 3 entry with `pointer` fetches from S3
        through `blob_store` (work_list_s3.S3Results, checked for prefix,
        size, sha256 and line count).  An entry mixing `b64`, `pointer` or
        `key` is refused."""
        if isinstance(ref, dict) and 'b64' in ref:
            if 'key' in ref:
                raise ValueError(f'data entry {ref.get("name")!r} has both inline bytes and '
                                 f'a key')
            if 'pointer' in ref:
                raise ValueError(f'data entry {ref.get("name")!r} has both inline bytes and '
                                 f'a pointer')
            return inline_bytes(ref)
        if isinstance(ref, dict) and 'pointer' in ref:
            if 'key' in ref:
                raise ValueError(f'data entry {ref.get("name")!r} has both pointer and key')
            ptr = validate_pointer(ref, bind=(cell_key(cell), None))
            bs = blob_store if blob_store is not None else self.blob_store
            if bs is None:
                raise ValueError(f'data entry {ref.get("name")!r} points to S3 but no blob_store '
                                 f'was given')
            try:
                body = bs.fetch(ptr)
            except Exception as e:
                if isinstance(e, S3Transient):
                    raise
                raise ValueError(f'data entry {ref.get("name")!r}: {e}') from e
            sha = hashlib.sha256(body).hexdigest()
            if sha != ref.get('sha256'):
                raise ValueError(f'data entry {ref.get("name")!r}: sha256 {sha} does not match '
                                 f'({ref.get("sha256")})')
            if 'bytes' in ref and len(body) != ref['bytes']:
                raise ValueError(f'data entry {ref.get("name")!r}: {len(body)} bytes, record '
                                 f'says {ref["bytes"]}')
            if 'lines' in ref:
                n = count_lines(body, str(ref.get('name')))
                if n != ref['lines']:
                    raise ValueError(f'data entry {ref.get("name")!r}: {n} lines, record says '
                                     f'{ref["lines"]}')
            return body
        key = ref.get('key') if isinstance(ref, dict) else None
        if not isinstance(key, str) or not key.startswith(f'pieces/{cell_key(cell)}/data/'):
            raise ValueError(f'data ref {key!r} is not a data file of cell {cell_key(cell)}')
        body = self.get_bytes(key)
        if body is None:
            raise ValueError(f'data file {key} is missing')
        sha = hashlib.sha256(body).hexdigest()
        if sha != ref.get('sha256'):
            raise ValueError(f'data file {key}: sha256 {sha} does not match the record '
                             f'({ref.get("sha256")})')
        if 'bytes' in ref and len(body) != ref['bytes']:
            raise ValueError(f'data file {key}: {len(body)} bytes, record says {ref["bytes"]}')
        return body

    # ---- out records ----------------------------------------------------------
    def commit_out(self, cell, rec):
        """Commit the one result record of a piece.  Returns ('committed', rec)
        or ('exists', existing_rec); raises S3Transient if the outcome cannot
        be settled, or if the stored record is not a valid out record, and
        ValueError if rec is malformed.  A loser's data files stay in S3,
        unreferenced.

        Before writing, the record's identity must equal the identity in the
        cell's roots.json (read strictly, cached per cell).  The out key is
        write-once, so a wrongly identified commit could never be replaced
        and would stall the cell for good; it is refused with ValueError,
        and so is a commit to a cell with no roots.json."""
        validate_out(rec)
        if rec['cell'] != cell_key(cell):
            raise ValueError(f'record is for cell {rec["cell"]}, not {cell_key(cell)}')
        rec = _canon(rec)
        roots = self._cell_roots(cell)
        if rec['identity'] != roots['identity']:
            diff = sorted(k for k in set(rec['identity']) | set(roots['identity'])
                          if rec['identity'].get(k) != roots['identity'].get(k))
            raise ValueError(f'piece {rec["pid"]}: identity differs from roots.json of '
                             f'{cell_key(cell)} in {", ".join(diff)}; not committed')
        name = out_name(cell, rec['pid'])

        def same(b):
            try:
                return json.loads(b) == rec
            except ValueError:
                return False

        r, cur = self._create(name, encode_record(rec), same)
        if r == 'written':
            return 'committed', rec
        if r == 'same':                  # our own earlier write (reply was lost)
            return 'committed', rec
        try:
            existing = json.loads(cur)
            validate_out(existing)
        except (ValueError, TypeError, KeyError, AttributeError) as e:
            raise S3Transient(f'{name} already holds a record from another writer, but it '
                              f'is not a valid out record ({e}); refusing to return it') from e
        return 'exists', existing

    def get_out(self, cell, pid):
        return self.get_json(out_name(cell, pid))

    def list_out(self, cell):
        return self._list_records(cell, 'out')

    def _list_records(self, cell, sub):
        """{pid: record} of pieces/<cell>/<sub>/.  An object that is listed
        but cannot be read raises instead of being skipped."""
        base = f'pieces/{cell_key(cell)}/{sub}'
        out = {}
        for name in self.list_names(base):
            rest = name[len(base) + 1:]
            if '/' in rest or not rest.endswith('.json'):
                raise ValueError(f'unexpected object {name} in {base}/')
            rec = self.get_json(name)
            if rec is None:
                raise S3Transient(f'{name} was listed but reads as absent')
            out[rest[:-5]] = rec
        return out

    # ---- whole cell ---------------------------------------------------------
    def assemble(self, cell):
        """(Coverage, roots_rec, out_recs) of a cell.  ValueError if the cell
        has no roots.json."""
        roots = self.get_roots(cell)
        if roots is None:
            raise ValueError(f'cell {cell_key(cell)} has no roots.json')
        outs = self.list_out(cell)
        return walk(roots, outs), roots, outs
