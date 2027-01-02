#!/usr/bin/env python3
"""Piece-shared search worker over DynamoPieceQueue (Part B of
docs/GRANULAR_WORK_DESIGN.md, test runs only while gated by
PISOT_TEST_PIECE_QUEUE=dynamo).

Instead of leasing whole (case, t, delta, L) cells in S3, every node shares
individual prefix-range pieces of every active cell through the DynamoDB table
`pisot-pieces` (cluster/piece_queue_dynamo.py).  Small piece outputs stay inline
in DynamoDB (v2); larger blobs (> PISOT_TEST_PIECE_QUEUE_SPILL_BYTES, default 3 KB)
spill to S3 via in-process boto3 (cluster/work_list_s3.py, never the aws CLI).

Aggressive splitting across cores AND across nodes:
  * Cells are seeded on demand (lowest t first, respecting A1 before B0) with
    exact load_or_init_split roots.json (compatible with cluster/audit_cell.py).
  * When a freshly seeded cell has fewer open pieces than the fleet's cores,
    proactive pure-Python _split_spec commits fan the root ranges out before
    enum_q even starts, so every node lights up immediately.
  * Each node publishes a lightweight heartbeat (total_cores, idle_cores) to
    DynamoDB.  Whenever local cores OR any other live node has idle cores and
    open pieces are scarce, busy nodes send SIGUSR2 to their longest-running
    enum_q processes (older than PISOT_TEST_PIECE_QUEUE_SHARE_SEC, default 10 s),
    committing a partial record and publishing all disjoint _continue_specs
    children (up to depth t-1) to DynamoDB open/ for any idle core or node to
    claim immediately.
  * When every piece of a cell is sealed, one node claims lease/__assemble__,
    runs piece_store.walk() to positively prove 100% tree coverage, merges and
    verifies all Q lines and survivors, writes results.jsonl + S3 done/, uploads
    the A1 qcache for any node to filter B0 in parallel across its cores, and
    seals the cell done.
"""
import collections
import concurrent.futures
import contextlib
import gzip
import hashlib
import json
import multiprocessing
import os
import random
import signal
import socket
import sys
import tempfile
import threading
import traceback
import time
import uuid

import evidence
import q_search
import qcache_reuse
import row_origin
from reconcile import label

ENV = 'PISOT_TEST_PIECE_QUEUE'
PROOF_ENV = 'PISOT_PIECE_QUEUE'
ON = 'dynamo'
LEASE_ENV = ENV + '_LEASE_SEC'
SPILL_ENV = ENV + '_SPILL_BYTES'
SHARE_ENV = ENV + '_SHARE_SEC'
DEPTH_ENV = ENV + '_SPLIT_DEPTH'
PROACTIVE_ENV = ENV + '_PROACTIVE_SPLIT'
FANOUT_ENV = ENV + '_FANOUT'
TABLE_UNITS_ENV = ENV + '_TABLE_UNITS'
TABLE_REFRESH_PACED_ENV = ENV + '_TABLE_REFRESH_PACED_SEC'
IO_WORKERS_ENV = ENV + '_IO_WORKERS'

DEFAULT_LEASE_SEC = 300
DEFAULT_SPILL_BYTES = 3_000
DEFAULT_SHARE_SEC = 10.0
DEFAULT_SPLIT_DEPTH = 99      # q_search._split_depth(t) clamps to t - 1
DEFAULT_TABLE_UNITS = 25
MAX_TABLE_UNITS = 700
TABLE_UNITS_REFRESH_SEC = 30.0 # how often live describe_table capacity is re-checked
DEFAULT_TABLE_REFRESH_PACED_SEC = 5.0   # while the node waits for the table budget; 0 = off (always 30 s)
PACED_RECENT_SEC = 10.0        # a node counts as paced this long after it last waited for the table budget
DEFAULT_IO_WORKERS = 1
MAX_IO_WORKERS = 16
HEARTBEAT_EVERY_SEC = 10.0
STUCK_POLLS = 10               # idle polls with nothing anyone can do before a node gives up
TRANSIENT_GIVE_UP_SEC = 900.0  # the table or S3 unreachable this long ends the run (exit 1)
B0_QCACHE_TRIES = 3            # times filtering a cell from the qcache may fail before it is searched the usual way
REFRESH_EVERY_SEC = 10.0       # how often the list of finished cells is read
IDLE_POLL_SEC = 4.0
PIECES_PROGRESS_SEC = 2.0     # how often pieces.json / ddb_telemetry.jsonl are updated (local only)
MAX_PROACTIVE_ROUNDS = 8       # splits a new cell gets before its search starts; more come while it runs
MAX_FANOUT = 16                # most splits one stopped piece's children get (setting FANOUT)
MAX_SHARE_ASK = 8              # pieces one node asks to have split in one go
DEFAULT_UNITS_PER_S = 3.0      # read and write units a second until the fleet size is known
PAUSE_EVERY_SEC = 0.5
B0_CHUNK_LINES = 256          # lines per worker process when filtering A1 qcache in parallel


def _proof_name(name):
    return name.replace('PISOT_TEST_PIECE_QUEUE', PROOF_ENV, 1)


def _get(env, name, default=''):
    """Read PISOT_TEST_PIECE_QUEUE* first when set, else PISOT_PIECE_QUEUE*."""
    val = env.get(name, '')
    if val.strip() != '':
        return val
    return env.get(_proof_name(name), default)


def requested(env=None):
    env = os.environ if env is None else env
    return _get(env, ENV).strip() not in ('', '0')


def _parse_int(env, name, default, lo, hi):
    raw = _get(env, name).strip()
    if raw == '':
        return default
    if not raw.isdigit() or not lo <= int(raw) <= hi:
        raise ValueError(f'{name}={raw!r}: use a whole number from {lo} to {hi} (default {default}).')
    return int(raw)


def _parse_float(env, name, default, lo, hi):
    raw = _get(env, name).strip()
    if raw == '':
        return default
    try:
        v = float(raw)
    except ValueError:
        v = -1.0
    if not lo <= v <= hi:
        raise ValueError(f'{name}={raw!r}: use a number from {lo} to {hi} (default {default}).')
    return v


def settings(env=None):
    env = os.environ if env is None else env
    return {
        'lease_s': _parse_int(env, LEASE_ENV, DEFAULT_LEASE_SEC, 60, 3600),
        'spill_bytes': _parse_int(env, SPILL_ENV, DEFAULT_SPILL_BYTES, 0, 350_000),
        'share_sec': _parse_float(env, SHARE_ENV, DEFAULT_SHARE_SEC, 0.0, 600.0),
        'split_depth': _parse_int(env, DEPTH_ENV, DEFAULT_SPLIT_DEPTH, 0, 99),
        'proactive_split': _get(env, PROACTIVE_ENV, '1').strip() != '0',
        'fanout': _parse_int(env, FANOUT_ENV, 0, 0, MAX_FANOUT),
        'table_units': _parse_int(env, TABLE_UNITS_ENV, DEFAULT_TABLE_UNITS, 1, MAX_TABLE_UNITS),
        'table_refresh_paced_sec': _parse_float(env, TABLE_REFRESH_PACED_ENV, DEFAULT_TABLE_REFRESH_PACED_SEC, 0.0, TABLE_UNITS_REFRESH_SEC),
        'io_workers': _parse_int(env, IO_WORKERS_ENV, DEFAULT_IO_WORKERS, 1, MAX_IO_WORKERS),
    }


def _pin_aws_lib():
    """Put the node's pinned boto3/botocore folder (PISOT_AWS_LIB_DIR, cluster/node/aws_lib.py)
    first on the path, as cluster/s3_queue.py does.  It must happen before the first botocore
    import: a botocore already loaded from the system (an older one) stays in sys.modules, and
    the pinned boto3 then fails to load on top of it (2026-12-26: "No module named
    'botocore.vendored'", every shared piece-queue test)."""
    d = os.environ.get('PISOT_AWS_LIB_DIR', '')
    if d and d not in sys.path:
        sys.path.insert(0, d)


def botocore_problem():
    """None if botocore (the in-process DynamoDB client) can be imported,
    else the reason in plain words."""
    _pin_aws_lib()
    try:
        import botocore.session      # noqa: F401
        import botocore.config       # noqa: F401
    except Exception as exc:
        return repr(exc)
    return None


def research_list(env=None):
    """The research switches that are on, sorted, as ['NAME=value', ...]."""
    s = q_search.research_settings(env)
    return sorted(x for x in s.split(',') if x)


def check_args(test_run, s3_queue, env=None):
    """Refusal message for PISOT_TEST_PIECE_QUEUE / PISOT_PIECE_QUEUE, or None when off/valid."""
    env = os.environ if env is None else env
    test_v = env.get(ENV, '').strip()
    proof_v = env.get(PROOF_ENV, '').strip()
    if test_v not in ('', '0'):
        if test_v != ON:
            return f'{ENV}={test_v!r}: use {ON} (on) or 0 (off).'
        if not test_run:
            return (f'{ENV}={ON} is for test runs only until parity is verified and proof '
                    f'rollout is approved. Pass --test-run, or use {PROOF_ENV}={ON} for proof work.')
        active_env = ENV
    elif proof_v not in ('', '0'):
        if proof_v != ON:
            return f'{PROOF_ENV}={proof_v!r}: use {ON} (on) or 0 (off).'
        active_env = PROOF_ENV
    else:
        return None
    if not s3_queue:
        return (f'{active_env}={ON} needs the shared S3 queue (--s3-queue) for '
                'done markers, settings checks and S3 blob spill.')
    try:
        settings(env)
    except ValueError as e:
        return str(e)
    why = botocore_problem()
    if why:
        return (f'{active_env}={ON} needs botocore (in-process DynamoDB client), but it cannot '
                f'be imported here: {why}.')
    return None


def _cluster_dir():
    return os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                        '..', '..', 'cluster'))


def _ensure_cluster_path():
    d = _cluster_dir()
    if d not in sys.path:
        sys.path.insert(0, d)


def _cell_identity(key, caps, trace_k, split_depth):
    _ensure_cluster_path()
    import piece_store as ps
    case, t, delta, L = key
    mode = q_search._enum_q_mode(case, delta)
    research = research_list()
    enum_q_env = {k: v for k, v in sorted(os.environ.items())
                  if k.startswith('ENUM_Q_') and v != ''}
    return ps.make_identity(
        enum_q_version=q_search.ENUM_Q_VERSION,
        code_id=json.dumps([q_search.ENUM_Q_VERSION, trace_k, mode, ','.join(research)],
                           separators=(',', ':')),
        mode=mode, trace_k=trace_k, split_depth=split_depth,
        research=research, caps=caps,
        init_e2_geo=bool(q_search.init_e2_geo_enabled()),
        split_bias_pct=int(q_search.split_bias_pct()),
        enum_q_env=enum_q_env,
        walk_engine=os.environ.get('PISOT_WALK_ENGINE', '').strip() or 'default',
        inline_lll_nodes=os.environ.get('PISOT_INLINE_LLL_NODES', '').strip() or 'default',
        # Only with reuse off (a default identity is unchanged): nodes that disagree about the cache cannot
        # share a cell, because roots.json (written by whoever seeds it) must match every piece's identity.
        **qcache_reuse.row_fields(),
    )


def result_binding(row, ident=None, qcache_sha256=None):
    """Deterministic digests binding a cell's results row to done/cell.json."""
    surv_canon = sorted(json.dumps(s, sort_keys=True) for s in (row.get('survivors') or []))
    payload = {'Q_count': row['Q_count'], 'survivors': surv_canon}
    out = {
        'result_sha256': hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(',', ':')).encode('utf-8')
        ).hexdigest(),
    }
    if ident is not None:
        out['identity_sha256'] = hashlib.sha256(
            json.dumps(ident, sort_keys=True, separators=(',', ':')).encode('utf-8')
        ).hexdigest()
    if qcache_sha256:
        out['qcache_sha256'] = qcache_sha256
    return out


_GEO_LOCK = threading.RLock()


@contextlib.contextmanager
def _with_init_e2_geo(init_e2_geo):
    """Temporarily apply an explicit init_e2_geo bool to PISOT_INIT_E2_GEO."""
    if init_e2_geo is None:
        yield
        return
    with _GEO_LOCK:
        old = os.environ.get('PISOT_INIT_E2_GEO')
        os.environ['PISOT_INIT_E2_GEO'] = '1' if init_e2_geo else '0'
        try:
            yield
        finally:
            if old is None:
                os.environ.pop('PISOT_INIT_E2_GEO', None)
            else:
                os.environ['PISOT_INIT_E2_GEO'] = old


def _verify_assembled_tree(k, trace_k, roots, outs):
    """Pure-Python check of roots.json and partial/split children during assembly.
    Returns an error message string if invalid, else None."""
    _ensure_cluster_path()
    import piece_store as ps
    ident = (roots or {}).get('identity') or {}
    # The assembled row gets this worker's origin. Agreement among the stored
    # pieces alone cannot establish that they ran the current proof filter.
    if ident.get('enum_q_version') != q_search.ENUM_Q_VERSION:
        return 'roots.json enum_q_version differs from the assembler'
    if ident.get('research') != research_list():
        return 'roots.json research settings differ from the assembler'
    init_e2_geo = ident.get('init_e2_geo')
    if init_e2_geo is not None and not isinstance(init_e2_geo, bool):
        return f'identity init_e2_geo {init_e2_geo!r} is not a bool'
    with _with_init_e2_geo(init_e2_geo):
        want_roots = _first_queue_for(k, trace_k)
    got_entries = (roots or {}).get('roots') or []
    got_roots = [r.get('spec') for r in got_entries]
    if got_roots != want_roots:
        return (f'roots.json has {len(got_roots)} root(s) that differ from the '
                f'{len(want_roots)} expected by _first_queue_for')
    got_pids = [r.get('pid') for r in got_entries]
    if got_pids != [ps.pid_of(s) for s in want_roots]:
        return 'roots.json piece ids do not match their specs'
    split_bias_pct = ident.get('split_bias_pct')
    if split_bias_pct is not None and (
            not isinstance(split_bias_pct, int) or isinstance(split_bias_pct, bool)
            or not 10 <= split_bias_pct <= 90):
        return f'identity split_bias_pct {split_bias_pct!r} is not an int in 10..90'
    case, t, delta, L = k
    ceil = q_search.ceiling(case, t, delta, L, trace_k=trace_k)
    for pid in sorted(outs):
        rec = outs[pid]
        kind = rec.get('kind')
        if kind not in ('partial', 'split'):
            continue
        depth = rec.get('split_depth')
        if not isinstance(depth, int) or isinstance(depth, bool):
            return f'piece {pid}: {kind} has no whole-number split_depth'
        spec = rec['spec']
        if kind == 'partial':
            exp = q_search._continue_specs(spec, rec['cursor'], t, L, ceil, depth=depth)
        else:
            if q_search._spec_resume(spec):
                return f'piece {pid}: resumed piece recorded as split'
            exp = q_search._split_spec(q_search._spec_ranges(spec), t, L, ceil,
                                       depth=depth, bias_pct=split_bias_pct)
            if exp is None:
                return f'piece {pid}: recorded as split, but spec cannot be split'
        have = [c['spec'] for c in (rec.get('children') or [])]
        if have != exp:
            return (f'piece {pid}: its {len(have)} recorded {kind} children differ from '
                    f'the {len(exp)} expected')
    return None


def _first_queue_for(key, trace_k):
    """Exact initial queue from q_search.load_or_init_split without touching CKPT_DIR."""
    with _GEO_LOCK:
        old = q_search.CKPT_DIR
        with tempfile.TemporaryDirectory() as d:
            q_search.CKPT_DIR = d
            try:
                return q_search.load_or_init_split(*key, trace_k=trace_k)['queue']
            finally:
                q_search.CKPT_DIR = old


class PieceQueueFatal(RuntimeError):
    """The run cannot go on and no other node can mend it: the worker ends with exit code 1."""


class B0FilterError(RuntimeError):
    """Filtering a cell from A1's qcache failed in the filter itself (not in what comes after it)."""


class LeaseKeeper(threading.Thread):
    """The worker's second thread.  It renews every lease the worker holds, sends the fleet
    heartbeat and reads the fleet's demand, so a long step in the main loop (an assembly, a
    survivor filter, a slow commit, a wait on the table budget) cannot let a lease run out or
    make the node look dead.  A lost lease is left alone: asking again only costs a refused
    write.  Its calls are never delayed by the unit budget (BudgetedClient.urgent)."""

    def __init__(self, pq, workers, every=1.0, log=print, mono=time.monotonic, paced_refresh_sec=0.0):
        super().__init__(name='piece-lease-keeper', daemon=True)
        self.pq, self.workers, self.every, self.log, self.mono = pq, workers, every, log, mono
        self.paced_refresh_sec = paced_refresh_sec    # 0 = off: always the usual 30 s
        self._last_waited = 0.0                       # total seconds waited for the budget at the last look
        self._paced_at = None                         # mono time the node last waited for the budget
        self.fast_checks = 0                          # table re-reads made on the short interval
        self._leases = {}
        self._mutex = threading.Lock()
        self._halt = threading.Event()
        self.idle = workers              # idle cores, set by the main loop after each refill
        self.stopping = False            # set on a drain: offer no idle cores
        self.demand = {'nodes': 1, 'total_cores': workers, 'idle_cores': workers,
                       'other_idle_cores': 0, 'busy_nodes': 0}
        self.renewed = self.failed = self.beats = 0
        self._last_beat = None
        self._last_idle = None
        self._last_units_check = None

    def add(self, lease):
        with self._mutex:
            self._leases[(lease.cell, lease.pid)] = lease

    def drop(self, lease):
        with self._mutex:
            self._leases.pop((lease.cell, lease.pid), None)

    def held(self):
        with self._mutex:
            return list(self._leases.values())

    def stop(self):
        self._halt.set()
        if self.is_alive() and threading.current_thread() is not self:
            self.join(timeout=5.0)      # a renewal still under way must not undo a release

    def tick(self):
        for lease in self.held():
            if lease.lost:
                continue
            try:
                if self.pq.due(lease) and self.pq.renew(lease):
                    self.renewed += 1
            except Exception as exc:    # the main loop meets the same error on its own call
                self.failed += 1
                self.log(f'piece queue: renewing {lease.cell}/{lease.pid}: {exc!r}', flush=True)
        now = self.mono()
        idle = 0 if self.stopping else self.idle
        flipped = self._last_idle is not None and (idle == 0) != (self._last_idle == 0)
        since = None if self._last_beat is None else now - self._last_beat
        if since is None or since >= HEARTBEAT_EVERY_SEC or (flipped and since >= 2.0):
            try:
                sample = getattr(self.pq, 'sample_ddb_telemetry', None)
                if callable(sample):
                    sample()
                self.pq.heartbeat(self.workers, idle)
                self._last_beat, self._last_idle = now, idle
                self.beats += 1
                self.demand = self.pq.fleet_demand()
                self.pq.set_fleet_nodes(max(1, self.demand.get('nodes', 1)),
                                        local_cores=self.workers,
                                        total_cores=self.demand.get('total_cores'))
            except Exception as exc:
                self._last_beat = now          # try again in one interval, not every second
                self.failed += 1
                self.log(f'piece queue: heartbeat: {exc!r}', flush=True)
        interval = TABLE_UNITS_REFRESH_SEC
        if self.paced_refresh_sec > 0:
            # A node that waits for the table budget wants to know at once when the table is raised.
            waited = getattr(self.pq, 'waited_total', None)
            total = waited() if callable(waited) else 0.0
            if total > self._last_waited:
                self._paced_at = now
            self._last_waited = total
            if self._paced_at is not None and now - self._paced_at < PACED_RECENT_SEC:
                interval = self.paced_refresh_sec
        if self._last_units_check is None or now - self._last_units_check >= interval:
            if interval < TABLE_UNITS_REFRESH_SEC and self._last_units_check is not None:
                self.fast_checks += 1
            self._last_units_check = now
            refresh = getattr(self.pq, 'refresh_table_units', None)
            if callable(refresh):
                try:
                    refresh(log=self.log, local_cores=self.workers,
                            total_cores=self.demand.get('total_cores'))
                except Exception as exc:
                    self.log(f'piece queue: describe_table: {exc!r}', flush=True)

    def run(self):
        while True:
            self.tick()
            if self._halt.wait(self.every):
                return


def _append_row_once(results_path, row):
    """Append a finished cell's row unless this file already holds one for the cell, so a retry
    after a failed step later in the finish never writes the row twice.  True when written."""
    key = (row['case'], row['t'], row['delta'], row['L'])
    try:
        with open(results_path) as f:
            for ln in f:
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(r, dict) and (r.get('case'), r.get('t'), r.get('delta'), r.get('L')) == key:
                    return False
    except OSError:
        pass
    _repair_tail(results_path)
    with open(results_path, 'a') as f:
        f.write(json.dumps(row) + '\n')
        f.flush()
        os.fsync(f.fileno())
    return True


def _repair_tail(results_path):
    """A crash in the middle of a write leaves a last line with no line break.  If it is a whole row
    it only needs its line break; if it is half a row (it does not parse) it is not a row at all, and
    is cut off so that it cannot take the next row with it or stop the results reader later."""
    try:
        with open(results_path, 'rb+') as f:
            data = f.read()
            if not data or data.endswith(b'\n'):
                return
            start = data.rfind(b'\n') + 1
            try:
                json.loads(data[start:].decode('utf-8'))
                f.seek(0, os.SEEK_END)
                f.write(b'\n')
            except ValueError:
                f.truncate(start)
            f.flush()
            os.fsync(f.fileno())
    except OSError:
        pass


def _run_piece_isolated(case, t, delta, L, spec, eff_timeout, trace_k):
    """Run one spec in a pool worker and return its outcome + raw Q bytes so the
    parent can commit straight to DynamoDB without depending on local split files.
    The Q file stays on disk until the commit has landed (cleanup_piece), so a commit that
    has to be retried does not search the piece again."""
    res = q_search.run_spec_isolated(case, t, delta, L, spec, eff_timeout, trace_k)
    if res.get('status') in ('done', 'resumed'):
        pdir = q_search._parts_dir(case, t, delta, L)
        q_path = os.path.join(pdir, q_search._spec_tag(spec) + '.txt')
        with open(q_path, 'rb') as f:       # unreadable is an error, never an empty piece
            res['q_bytes'] = f.read()
    return res


def cleanup_piece(case, t, delta, L, spec):
    """Remove a committed piece's saved search state and its Q file."""
    try:
        q_search.clear_saved_check(case, t, delta, L, spec)
        os.remove(os.path.join(q_search._parts_dir(case, t, delta, L),
                               q_search._spec_tag(spec) + '.txt'))
    except OSError:
        pass


def _filter_chunk(case, t, delta, L, lines, trace_k):
    """Filter one slice of A1 qcache lines in a worker process (for parallel B0)."""
    return q_search.filter_lines(case, t, delta, L, lines, trace_k=trace_k)


def _qcache_blob_name(t, L, trace_k):
    return f'qcache/A1B0_t{t}_L{L}_tr{trace_k}_v{q_search.ENUM_Q_VERSION}.txt.gz'


def qcache_matches_a1(summary, blob):
    """True when `summary` (A1's done/cell.json) records exactly this qcache: its sha256 and its
    line count.  B0 is filtered from that blob, so it must be the very one A1's assembly wrote."""
    if not isinstance(summary, dict) or not isinstance(blob, (bytes, bytearray)):
        return False
    if summary.get('qcache_sha256') != hashlib.sha256(blob).hexdigest():
        return False
    try:
        n = sum(1 for ln in gzip.decompress(blob).decode('utf-8').splitlines() if ln.strip())
    except (OSError, ValueError, EOFError):
        return False
    return summary.get('qcache_lines') == n == summary.get('Q_count')


def _filter_b0_from_qcache(ex, key, lines, workers, trace_k, stop_state, on_tick=None):
    """Filter A1's Q lines for B0 across all local worker processes in parallel.
    Returns (survivors, stats, elapsed) or None if stopped early."""
    case, t, delta, L = key
    t0 = time.time()
    if not lines:
        return [], q_search.filter_stats(), 0.0
    chunk_sz = max(1, min(B0_CHUNK_LINES, (len(lines) + max(1, workers * 4) - 1) // max(1, workers * 4)))
    chunks = [lines[i:i + chunk_sz] for i in range(0, len(lines), chunk_sz)]
    futs = [ex.submit(_filter_chunk, case, t, delta, L, ch, trace_k) for ch in chunks]
    all_surv = []
    tot_stats = q_search.filter_stats()
    for fut in futs:
        while not fut.done():
            if stop_state.get('sig') is not None:
                for f in futs:
                    f.cancel()
                return None
            if on_tick is not None and not on_tick():
                for f in futs:
                    f.cancel()
                return None
            time.sleep(0.1)
        surv, st = fut.result()
        all_surv.extend(surv)
        for k in tot_stats:
            tot_stats[k] += st.get(k, 0)
    return all_surv, tot_stats, time.time() - t0


def run_namespace(s3q, test_run):
    """Where a shared run keeps its records in DynamoDB (the namespace of cluster/piece_store_dynamo.py).

    A test run: `test-runs/<run id>`.  Proof work has no run id; every node on one shared queue must
    meet in one place and two queues must never mix, so it is `proof/<the queue's path>`.  Only the
    path is used, never the bucket name, because this name appears in the status feed.
    Raises PieceQueueFatal when a proof run has no queue path to name it by."""
    if test_run:
        return f'test-runs/{test_run}'
    path = str(getattr(s3q, 'prefix', '') or '').strip('/')
    if not path:
        raise PieceQueueFatal('a proof run keeps its piece records under the path of its shared S3 queue, '
                              'and this queue has no path (use s3://bucket/path, not s3://bucket)')
    return f'proof/{path}'


def build_queue(s3q, test_run, host, *, env=None, client=None, blob_store=None,
                clock=None, mono=None, rng=None, skew_limit_s=30, units_per_s=DEFAULT_UNITS_PER_S):
    """Construct DynamoPieceQueue for a shared test run."""
    _ensure_cluster_path()
    from piece_queue_dynamo import DynamoPieceQueue
    from piece_store_dynamo import DynamoPieceStore
    from work_list_s3 import S3Results, ResultStoreError

    cfg = settings(env)
    namespace = run_namespace(s3q, test_run)
    if blob_store is None and s3q is not None:
        blob_uri = f's3://{s3q.bucket}/{s3q._blob_key("piece-blobs")}'
        try:
            if s3q.s3 is not None:
                blob_store = S3Results(blob_uri, client=s3q.s3)
            else:
                blob_store = S3Results(blob_uri)
        except (ResultStoreError, ValueError) as exc:
            raise PieceQueueFatal(f'the S3 store for big pieces is unavailable ({exc}); without it '
                                  'pieces would be written into the table, which the free table '
                                  'cannot carry') from exc
    if blob_store is None:
        raise PieceQueueFatal('no S3 store for big pieces (a shared S3 queue is needed)')
    pool_conn = max(16, cfg['io_workers'] + 8)
    try:
        store = DynamoPieceStore(
            client=client, host=host, namespace=namespace,
            max_pool_connections=pool_conn, blob_store=blob_store,
        )
    except ValueError as exc:      # a name the table cannot use: stop with the reason, not a traceback
        raise PieceQueueFatal(f'cannot open the piece table for {namespace!r}: {exc}') from exc
    owner = f'{host}/{uuid.uuid4().hex[:8]}'
    raw_burst = (os.environ.get('PISOT_TEST_PIECE_QUEUE_BURST_SEC', '')
                 or os.environ.get('PISOT_PIECE_QUEUE_BURST_SEC', '')).strip()
    try:
        burst_s = float(raw_burst) if raw_burst else 2.0
    except ValueError:
        burst_s = 2.0
    burst_s = max(1.0, min(300.0, burst_s))
    pq = DynamoPieceQueue(
        store, owner, lease_s=cfg['lease_s'], spill_bytes=cfg['spill_bytes'],
        blob_store=blob_store, skew_limit_s=skew_limit_s,
        clock=clock, mono=mono, rng=rng, units_per_s=units_per_s,
        table_units=cfg['table_units'], io_workers=cfg['io_workers'],
        burst_s=burst_s,
    )
    return pq, cfg


def run_piece_queue(
    *,
    pq,
    cfg,
    pending,
    done,
    s3q,
    results_path,
    caps,
    trace_k,
    workers,
    sub_timeout,
    max_subtasks,
    shadow,
    live_caps,
    stop_state,
    pool_init,
    pause_enum_q,
    share_long_pieces,
    kill_pool_children,
    start_recertify,
    write_progress,
    t0,
    log=print,
    require_clock=True,
    executor_factory=None,
    sleep=time.sleep,
    mono=time.monotonic,
    rng=None,
    notify=None,
    progress_path=None,
    origin=None,
    start_done=(),
):
    """Main dispatch loop for DynamoDB piece-shared search.

    `origin` (row_origin.build) is written into every row this loop assembles; None leaves
    rows without one, which checks/check_results.py refuses for new ledger rows.

    Returns {'exit_code': 0|1|75, 'tasks_done': int, 'subtasks_run': int,
             'pieces_shared': int, 'counters': dict, 'error': str}.  Exit 1 means the run cannot
    finish by itself (a piece given up on after three errors, a cell that cannot be assembled, a
    permanent table or bucket error); 75 is a drain.
    """
    _ensure_cluster_path()
    import piece_store as ps
    import work_list as wl
    from piece_store import S3Transient
    from piece_store_dynamo import DynamoPermanent
    from piece_queue_dynamo import AssemblyError, LeaseLost, PieceRefused
    from work_list_s3 import ResultStoreError

    rng = rng or random.Random()
    if require_clock:
        pq.require_clock()

    # Apply requested split depth for this process and pool workers.
    old_depth_env = os.environ.get('PISOT_SPLIT_DEPTH')
    if cfg['split_depth'] is not None:
        os.environ['PISOT_SPLIT_DEPTH'] = str(cfg['split_depth'])

    key_by_cell = {label(k): k for k in pending}
    remaining = list(pending)
    seeded = []           # cell keys seeded locally or seen open in DynamoDB
    seeded_set = set()
    identities = {}       # cell_str -> identity dict
    cell_t_depth = {}     # cell_str -> (t, split_depth)
    assembled_done = set(label(k) for k in done)
    cell_local_stats = {}     # cell_key -> {'nodes': int, 'Q': int, 'surv': int}
    local_actions = {'timeout': 0, 'qcache': 0, 'waiting': 0, 'fault': 0}
    b0_waiting = set()
    b0_fails = {}         # B0 cell -> times filtering it from the qcache failed
    b0_retry_at = {}      # B0 cell -> mono time before which its qcache path is not tried again
    asm_soft = {}         # cell -> mono time its finish first failed for a bad moment; cleared only by progress
    pending_finish = {}   # cell -> what a finish needs again, once its row is in the file
    reconcile_since = {}  # cell -> mono time a restart began finishing it
    quarantined = set()   # (cell, pid) pieces this node gave up on after 3 errors
    piece_errors = {}     # (cell, pid) -> consecutive errors
    atomic_round = {}     # (cell, pid) -> times it ran out of time and could not be split
    asm_next_at = {}      # cell -> mono time of the next assembly attempt
    asm_defer_until = {}  # cell -> mono time until which a small node defers claiming __assemble__
    asm_fail = {}         # cell -> assembly attempts that failed a check
    blocked = {}          # cell -> why it cannot be assembled
    reconcile_checked = False   # the list of cells in the table has been read once since the start
    reconcile_left = []   # cells finished in this file but not yet in the table: retried until done
    to_commit = []        # finished pieces whose commit hit a transient error: dicts
    fatal = []

    keeper = LeaseKeeper(pq, workers, every=1.0, log=log, mono=mono,
                         paced_refresh_sec=cfg['table_refresh_paced_sec'])
    fan_stats = {'splits': 0, 'partials': 0}

    def _note(event, **fields):
        try:
            shadow.emit(event, **fields)
        except Exception:
            pass

    # Timing counters (diagnostics only; nothing here changes what the worker does).  `dsec` holds
    # the seconds the single dispatch thread spent in each call.  The names do not nest, except
    # that the three assembly_* parts are included in `assemble`, and that an `assemble` which
    # repeats the end of a cell's finish while seeding is included in `seed`.  They are logged in
    # the summary as `dispatch_<name>_sec` and `dispatch_<name>_n`.
    dsec = collections.Counter()
    dcnt = collections.Counter()

    def _timed(name, fn, *args, **kwargs):
        t_in = time.time()
        try:
            return fn(*args, **kwargs)
        finally:
            dsec[name] += time.time() - t_in
            dcnt[name] += 1

    def _timer(name, fn):
        def inner(*args, **kwargs):
            return _timed(name, fn, *args, **kwargs)
        return inner

    def _b0_waits_pq(k):
        if not (k[0] == 'B' and k[2] == 0) or not qcache_reuse.enabled():
            return False        # with PISOT_QCACHE_REUSE off there is nothing to wait for: B0 enumerates its own tree
        twin = ('A', k[1], 1, k[3])
        if twin in done or label(twin) in assembled_done or twin in live_caps.keys:
            return False
        return twin in remaining or label(twin) in seeded_set

    refresh_at = [0.0]
    reuse_checked = set()       # A1/B0 cells whose records passed (reuse off only)
    reuse_held_since = {}       # cell -> when its done summary first could not be read (reuse off only; N5)
    _UNREAD = object()

    def _hold(cell_str, why):
        """Reuse off: this cell's done summary cannot be read right now, so it is not counted and the caller asks
        again. The wait ends after qcache_reuse.HOLD_GIVE_UP_SEC (review A17, N5): a record unreadable that long
        is not a bad moment. Returns False (not counted)."""
        held = mono() - reuse_held_since.setdefault(cell_str, mono())
        if held > qcache_reuse.HOLD_GIVE_UP_SEC:
            log(f'qcache_reuse refused {cell_str}: {why} (held {held:.0f}s)', flush=True)
            raise PieceQueueFatal(qcache_reuse.hold_text(cell_str, held, why))
        return False

    def _accept(k, cell_str, summary=_UNREAD):
        """Every place that counts a cell as done asks this first. With reuse off, an A1 or B0 cell that
        another node finished as a cache hit, or without saying reuse was off, never enumerated: stop (never
        count it). Returns True when the cell may be counted: reuse on, not an A1/B0 cell, or its done summary
        passed (read once per cell; pass `summary` when the caller holds it). False when the summary cannot be
        read right now or is missing: the cell is not counted yet and the caller asks again later."""
        if qcache_reuse.enabled() or not qcache_reuse.in_scope(k) or cell_str in reuse_checked:
            return True
        if summary is _UNREAD:
            try:
                summary = pq.get_cell_done(cell_str)
            except S3Transient as exc:
                return _hold(cell_str, f'the table or S3 said {exc!r}')
            if summary is None:
                return _hold(cell_str, 'its done summary is not in the table')
        why = qcache_reuse.reused_done_problem(summary)
        if why:
            by = summary.get('assembled_by', 'another node') if isinstance(summary, dict) else 'another node'
            log(f'qcache_reuse refused {cell_str}: finished by {by}: {why}', flush=True)
            raise PieceQueueFatal(
                f'PISOT_QCACHE_REUSE is off here, but {cell_str} was finished by {by}: {why}. '
                'Not counting it. Use the same setting on every node, on current code, or a new queue path.')
        reuse_checked.add(cell_str)
        return True

    def _check_start_summaries():
        """Reuse off: the A1/B0 cells already done at start passed their rows, ledger files and S3 markers in
        worker.py; here their piece-queue done summaries (if any) are read. One line says how many."""
        cells = [k for k in start_done if qcache_reuse.in_scope(k)]
        refused = 0
        for k in cells:
            cell_str = label(k)
            for attempt in range(3):
                try:
                    summary = pq.get_cell_done(cell_str)
                    break
                except S3Transient as exc:
                    if attempt == 2:
                        raise PieceQueueFatal(f'{cell_str} is done but its done summary cannot be read to check '
                                              f'it (PISOT_QCACHE_REUSE is off): {exc!r}. Start the run again.')
                    sleep(2.0)
            if summary is not None:
                try:
                    _accept(k, cell_str, summary)
                except PieceQueueFatal:
                    refused += 1
                    raise
            else:
                reuse_checked.add(cell_str)
        log(f'qcache_reuse start check (piece table): {len(cells)} done A1/B0 cell(s) checked, '
            f'{refused} refused', flush=True)

    def _refresh_done_cells(force=False):
        """Sync done cells from the DynamoDB _run index, at most every REFRESH_EVERY_SEC (a
        cell's own finish updates the local sets at once)."""
        nonlocal remaining
        if not force and mono() < refresh_at[0]:
            return
        refresh_at[0] = mono() + REFRESH_EVERY_SEC * (0.75 + 0.5 * rng.random())
        try:
            cells_map = pq.list_cells()
        except DynamoPermanent:
            raise
        except S3Transient:
            cells_map = {}
        for cell_str, st in cells_map.items():
            if st == 'done':
                k = key_by_cell.get(cell_str)
                if k is not None and not _accept(k, cell_str):
                    continue            # reuse off and its summary cannot be read yet: not counted, asked again
                assembled_done.add(cell_str)
                if k is not None:
                    done.add(k)
            elif st == 'open' and cell_str in key_by_cell and cell_str not in seeded_set:
                k = key_by_cell[cell_str]
                if not _b0_waits_pq(k):
                    seeded.append(k)
                    seeded_set.add(cell_str)
        remaining = [k for k in remaining if k not in done and label(k) not in assembled_done
                     and k not in live_caps.keys]
        seeded[:] = [k for k in seeded if k not in done and label(k) not in assembled_done
                     and k not in live_caps.keys]
        seeded.sort(key=lambda k: (k[1], k[3], 0 if (k[0], k[2]) == ('B', 1) else
                                   1 if (k[0], k[2]) == ('A', 1) else
                                   2 if (k[0], k[2]) == ('B', 0) else 3))

    def _ensure_identity(k):
        cell_str = label(k)
        if cell_str not in identities:
            _, t, _, _ = k
            sd = q_search._split_depth(t)
            identities[cell_str] = _cell_identity(k, caps, trace_k, sd)
            cell_t_depth[cell_str] = (t, sd)
        return identities[cell_str]

    def _proactive_split_cell(k, target_open):
        """If a freshly seeded cell has fewer open pieces than target_open,
        halve splittable specs in Python (0 ms CPU, a few write units per split) so every core
        on every node gets work immediately."""
        if not cfg['proactive_split']:
            return
        cell_str = label(k)
        case, t, delta, L = k
        ceil = q_search.ceiling(case, t, delta, L, trace_k=trace_k)
        split_depth = q_search._split_depth(t) or 3
        ident = _ensure_identity(k)
        max_rounds = min(MAX_PROACTIVE_ROUNDS, max(4, target_open))
        for _ in range(max_rounds):
            if stop_state.get('sig') is not None:
                return
            cnt = pq.cell_counts(cell_str)
            if cnt['open'] >= target_open:
                return
            leases, _ = pq.claim_next([cell_str], max_claims=1, skip=quarantined)
            if not leases:
                return
            lease = leases[0]
            try:
                if q_search._spec_resume(lease.spec):
                    pq.release(lease)
                    return
                kids = q_search._split_spec(q_search._spec_ranges(lease.spec), t, L, ceil,
                                            depth=split_depth)
                if not kids:
                    pq.release(lease)
                    return
                pq.commit_piece(
                    lease, kind='split', identity=ident,
                    split_depth=split_depth, children=kids, nodes=0,
                )
            except BaseException:
                # Won here, handed to nobody: give it back, or this node waits for its own lease.
                _release_quietly(lease)
                raise

    def _plan_fanout(k, kids, split_depth=None):
        """Plan up to `fanout` halvings of the LAST plain range child purely in memory.

        Returns [(spec, halves), ...] so commit_piece can write intermediate split
        records directly after the parent wins and publish only the final leaves
        to open/ (no self-steal race, no extra claim/seal WCU per split)."""
        budget = cfg.get('fanout', 0)
        if budget <= 0:
            return []
        _case, t, _delta, L = k
        ceil = q_search.ceiling(_case, t, _delta, L, trace_k=trace_k)
        depth = split_depth or q_search._split_depth(t) or 3
        plain = [c for c in kids if not q_search._spec_resume(c)]
        queue = plain[-1:]
        planned = []
        while queue and len(planned) < budget:
            spec = queue.pop(0)
            halves = q_search._split_spec(q_search._spec_ranges(spec), t, L, ceil, depth=depth)
            if not halves:
                continue
            planned.append((spec, halves))
            queue.extend(halves)
        return planned

    def _fan_out(k, kids):
        """FANOUT (off by default): right after a piece that stopped early has committed its
        children, halve the LAST plain range child (the rest of the outermost level, E_1 above
        the cursor) and then the halves, at most `fanout` times in all.  A one-node run showed
        that child carries almost all the work and every long chain (the first three children
        did 33 s in all, that child 2,813 s), and that without this it runs alone until it
        times out.  Each halving is a `split` record made by `_split_spec`, exactly what a
        timed-out piece or the proactive split commits, so the audit sees nothing new.  The
        resume child and the nearer siblings are never split.  Returns the splits made."""
        budget = cfg.get('fanout', 0)
        if budget <= 0:
            return 0
        cell_str = label(k)
        case, t, delta, L = k
        ceil = q_search.ceiling(case, t, delta, L, trace_k=trace_k)
        split_depth = q_search._split_depth(t) or 3
        ident = _ensure_identity(k)
        plain = [c for c in kids if not q_search._spec_resume(c)]
        queue = plain[-1:]
        made = 0
        while queue and made < budget and stop_state.get('sig') is None:
            spec = queue.pop(0)
            halves = q_search._split_spec(q_search._spec_ranges(spec), t, L, ceil, depth=split_depth)
            if not halves:
                continue
            lease, _why = pq.try_claim_piece(cell_str, ps.pid_of(spec), spec)
            if lease is None:           # another node took it: it is being worked, leave it
                continue
            keeper.add(lease)
            try:
                pq.commit_piece(lease, kind='split', identity=ident, split_depth=split_depth,
                                children=halves, nodes=0)
            except (PieceRefused, ValueError) as exc:
                log(f'piece queue: fan-out of {cell_str}/{lease.pid} refused ({exc}); stopping '
                    'the fan-out here', flush=True)
                _release_quietly(lease)
                break
            keeper.drop(lease)
            made += 1
            queue.extend(halves)
        if made:
            fan_stats['splits'] += made
            fan_stats['partials'] += 1
            _note('pieces_fanned', cell=cell_str, splits=made, total=fan_stats['splits'])
        return made

    def _seed_next_cell(ex, target_open):
        """Seed the next unseeded cell (lowest t first).  For a B0 cell whose A1
        qcache exists in S3 and matches what A1's assembly recorded, filter it across all local
        cores right away instead of re-enumerating."""
        for k in list(remaining):
            cell_str = label(k)
            if cell_str in pending_finish:
                _try_assemble_cells([cell_str])     # its row is written: repeat the steps after it
                continue
            if cell_str in seeded_set or cell_str in assembled_done or cell_str in blocked:
                continue
            if b0_retry_at.get(cell_str, 0.0) > mono() and (k[0], k[2]) == ('B', 0):
                continue
            if _b0_waits_pq(k):
                if k not in b0_waiting:
                    b0_waiting.add(k)
                    _note('task_waiting', case=k[0], t=k[1], delta=k[2], L=k[3],
                          waiting_on=f'A{k[1]} d1 L{k[3]}')
                    local_actions['waiting'] += 1
                continue
            # Fast B0 qcache path: A1's assembled qcache, if it is the one A1's summary names.
            # (Never with PISOT_QCACHE_REUSE off: the cell is seeded and searched below, like A1.)
            if (k[0], k[2]) == ('B', 0) and s3q is not None \
                    and b0_fails.get(cell_str, 0) < B0_QCACHE_TRIES \
                    and not qcache_reuse.blocked(cell_str, exists=(('A', k[1], 1, k[3]) in done or
                                                                   label(('A', k[1], 1, k[3])) in assembled_done)) \
                    and pq.get_roots(cell_str) is None:
                qblob = s3q.get_blob(_qcache_blob_name(k[1], k[3], trace_k))
                twin = label(('A', k[1], 1, k[3]))
                if qblob is not None and qcache_matches_a1(pq.get_cell_done(twin), qblob):
                    try:
                        if _try_finish_b0_qcache(ex, k, qblob):
                            return True
                    except (DynamoPermanent, ResultStoreError):
                        raise
                    except B0FilterError as exc:
                        b0_fails[cell_str] = b0_fails.get(cell_str, 0) + 1
                        left = B0_QCACHE_TRIES - b0_fails[cell_str]
                        log(f'piece queue: filtering {cell_str} from the qcache failed: {exc!r}; '
                            + (f'trying again ({left} more)' if left > 0
                               else 'searching it the usual way instead'), flush=True)
                        b0_retry_at[cell_str] = mono() + (60.0 if left > 0 else 0.0)
                        if left > 0:
                            continue
                    except Exception as exc:
                        # After the filter (the marker, the table, the lease): a bad moment, not a bad
                        # filter.  The B0 search is not started over for it.
                        _soft_fail(cell_str, exc)
                        log(f'piece queue: finishing {cell_str} from the qcache hit a bad moment: '
                            f'{exc!r}; trying again', flush=True)
                        b0_retry_at[cell_str] = mono() + 20.0
                        continue
                    # Another node is already assembling B0; skip seeding B0 for enum_q.
                    b0_retry_at[cell_str] = mono() + 20.0
                    continue
            ident = _ensure_identity(k)
            roots = _first_queue_for(k, trace_k)
            res = pq.seed_cell(cell_str, ident, roots)
            if res == 'already_done':
                _accept(k, cell_str)        # reuse off: stops on a reused summary here, not at the next refresh
            seeded.append(k)
            seeded_set.add(cell_str)
            if res == 'created':
                log(f'piece queue: seeded {cell_str} ({len(roots)} root pieces)', flush=True)
                _note('task_claim', case=k[0], t=k[1], delta=k[2], L=k[3],
                      claim_kind='seed', queue_len=len(roots))
                _proactive_split_cell(k, target_open)
            return True
        return False

    def _asm_keeper(asm_lease):
        def keep():
            if pq.due(asm_lease) and not pq.renew(asm_lease):
                raise LeaseLost(f'assembly lease of {asm_lease.cell} was lost')
            if not pq.trusted(asm_lease):
                raise LeaseLost(f'assembly lease of {asm_lease.cell} can no longer be trusted')
        return keep

    def _record_finished_cell(k, row, asm_lease, qcache_blob=None, cov=None):
        """Finish a cell in an order a crash can repeat: the results row (once), the S3 marker,
        and only then done/cell.json, the record every node believes."""
        case, t, delta, L = k
        cell_str = label(k)
        # A solution or an unresolved test this node has saved for the cell wins over the pieces' EMPTY,
        # whichever node or fanned-out piece that came from. Only this node's: the queue does not carry them.
        saved = q_search.saved_evidence(*k)
        if saved:
            row['survivors'] = evidence.reconcile(row['survivors'], saved, append=True)
        if not qcache_reuse.enabled() and qcache_reuse.in_scope(k):
            # Reuse off: the row this node built must say it enumerated; it is not written otherwise.
            why = qcache_reuse.reused_done_problem(qcache_reuse.fields_of(row), 'the row this node built')
            if why:
                log(f'qcache_reuse refused {cell_str}: {why}', flush=True)
                raise PieceQueueFatal(f'PISOT_QCACHE_REUSE is off here, but {cell_str} was assembled here and {why}.')
        other = pq.get_cell_done(cell_str)
        if other is not None:
            # Another node finished it while this one worked (its lease ran out): its row stands.
            _accept(k, cell_str, other)     # reuse off: stops if that node took the cache
            _release_quietly(asm_lease)
            pending_finish.pop(cell_str, None)
            done.add(k)
            assembled_done.add(cell_str)
            log(f'piece queue: {cell_str} was finished by another node; no second row', flush=True)
            return
        # Only the holder of the assembly lease writes the row: renew it first, so the window in
        # which another node could take the cell and write a second row is as short as it can be.
        if not pq.renew(asm_lease) or not pq.trusted(asm_lease):
            raise LeaseLost(f'assembly lease of {cell_str} was lost before its row was written')
        if not _append_row_once(results_path, row):
            log(f'piece queue: {cell_str} already has its row in {results_path}', flush=True)
        # The row is in the file.  If a later step has a bad moment this node keeps the assembly
        # lease and repeats the steps itself, so no other node takes the cell and writes a second row.
        pending_finish[cell_str] = dict(k=k, row=row, lease=asm_lease, qcache=qcache_blob, cov=cov)
        summary = {
            'cell': cell_str, 'Q_count': row['Q_count'],
            'survivors': len(row['survivors']),
            'nodes_total': (row.get('split') or {}).get('nodes_total', 0),
            'qcache_hit': bool(row.get('qcache_hit')),
            'assembled_by': pq.owner, 'ts': time.time(),
            **qcache_reuse.row_fields(),
        }
        cov_row = row.get('coverage') if isinstance(row.get('coverage'), dict) else {}
        qcache_sha = (hashlib.sha256(qcache_blob).hexdigest() if qcache_blob is not None
                      else row.get('qcache_sha256') or cov_row.get('qcache_sha256'))
        binding = result_binding(row, qcache_sha256=qcache_sha)
        if cov_row.get('identity_sha256'):
            binding['identity_sha256'] = cov_row['identity_sha256']
        summary.update(binding)
        if cov is not None:
            summary.update(leaves=len(cov.leaves), splits=len(cov.splits))
        if s3q is not None:
            if qcache_blob is not None:
                if not s3q.put_blob(_qcache_blob_name(t, L, trace_k), qcache_blob,
                                    content_type='application/gzip'):
                    raise RuntimeError('the qcache could not be uploaded to S3')
                summary['qcache_sha256'] = qcache_sha
                summary['qcache_lines'] = row['Q_count']
            s3q.mark_done(cell_str, row)
        if not pq.renew(asm_lease):
            raise LeaseLost(f'assembly lease of {cell_str} was lost before it could be finished')
        pq.finish_assemble(cell_str, asm_lease, summary)
        keeper.drop(asm_lease)
        asm_soft.pop(cell_str, None)
        pending_finish.pop(cell_str, None)
        reconcile_since.pop(cell_str, None)
        reuse_checked.add(cell_str)         # a no-op with reuse on: the row passed the check above
        done.add(k)
        assembled_done.add(cell_str)
        if k in remaining:
            remaining.remove(k)
        if k in seeded:
            seeded.remove(k)
        log(f'{k} COMPLETE (piece-queue) Q {row["Q_count"]} surv {len(row["survivors"])}',
            flush=True)
        n_undecided = sum(1 for s in row['survivors']
                          if s.get('lll_status') in ('BUDGET_EXCEEDED', 'ERROR'))
        if n_undecided:
            start_recertify(k, n_undecided)
        _note('task_finish', case=case, t=t, delta=delta, L=L,
              Q_count=row['Q_count'], survivors=len(row['survivors']),
              nodes_total=summary['nodes_total'],
              qcache_hit=bool(row.get('qcache_hit')))

    def _try_finish_b0_qcache(ex, k, qblob):
        """Claim B0's assembly lease, filter A1's qcache across all cores, write done."""
        case, t, delta, L = k
        cell_str = label(k)
        existing = pq.get_cell_done(cell_str)
        if existing is not None:
            _accept(k, cell_str, existing)
            done.add(k)
            assembled_done.add(cell_str)
            return True
        if pq.get_roots(cell_str) is not None:
            return False
        asm_lease, _ = pq._try_claim_raw(cell_str, '__assemble__', None)
        if asm_lease is None:
            return False
        keeper.add(asm_lease)
        try:
            existing = pq.get_cell_done(cell_str)
            if existing is not None:
                _accept(k, cell_str, existing)
                pq._seal(cell_str, '__assemble__')
                keeper.drop(asm_lease)
                done.add(k)
                assembled_done.add(cell_str)
                return True
            if pq.get_roots(cell_str) is not None:
                _release_quietly(asm_lease)
                return False
            raw_text = gzip.decompress(qblob).decode('utf-8')
            lines = [ln for ln in raw_text.splitlines() if ln.strip()]
            keep = _asm_keeper(asm_lease)

            def _tick():
                try:
                    keep()
                    return True
                except LeaseLost:
                    return False
                except S3Transient:
                    return pq.trusted(asm_lease)

            try:
                res = _filter_b0_from_qcache(ex, k, lines, workers, trace_k, stop_state, on_tick=_tick)
            except (DynamoPermanent, ResultStoreError):
                raise
            except Exception as exc:
                raise B0FilterError(repr(exc)) from exc
            if res is None:
                _release_quietly(asm_lease)
                return False
            surv, stats, elapsed = res
            qcache_sha = hashlib.sha256(qblob).hexdigest()
            row = {
                'case': case, 't': t, 'delta': delta, 'L': L,
                'd': q_search.degree_d(case, t, delta),
                'ceiling': float(q_search.ceiling(case, t, delta, L, trace_k=trace_k)),
                'Q_count': len(lines), 'survivors': surv,
                'stderr': 'qcache_hit (piece-queue parallel)',
                'elapsed': round(elapsed, 3), 'stats': stats,
                'resumed_from': 0, 'qcache_hit': True,
                'qcache_sha256': qcache_sha,
                'split': {'subtasks_done': 1, 'splits': 0, 'timeouts': 0, 'nodes_total': 0},
            }
            row_origin.stamp(row, origin)
            row['coverage'] = result_binding(row, ident=_ensure_identity(k),
                                             qcache_sha256=qcache_sha)
            _record_finished_cell(k, row, asm_lease)
            local_actions['qcache'] += 1
            return True
        except Exception:
            if cell_str in pending_finish:
                raise           # the row is in the file: keep the lease, _try_assemble_cells repeats the steps
            _release_quietly(asm_lease)
            raise

    def _soft_fail(cell_str, exc):
        """A bad moment while finishing a cell.  The clock starts at the first one and stops only when
        the cell makes progress, so slow attempts cannot keep postponing the end of a lasting outage."""
        first = asm_soft.setdefault(cell_str, mono())
        if mono() - first > TRANSIENT_GIVE_UP_SEC:
            raise PieceQueueFatal(f'{cell_str} could not be finished for {mono() - first:.0f}s: {exc!r}')

    def _assembly_failed(cell_str, why, hard):
        n = asm_fail.get(cell_str, 0) + (1 if hard else 0)
        asm_fail[cell_str] = n
        delay = min(300.0, 5.0 * (2 ** min(n + (0 if hard else 1), 6)))
        asm_next_at[cell_str] = mono() + delay * (0.75 + 0.5 * rng.random())
        log(f'piece queue: assembly of {cell_str} failed ({n}/5): {why}; trying again in '
            f'{delay:.0f}s', flush=True)
        if hard and n >= 5 and cell_str not in blocked:
            blocked[cell_str] = why
            log(f'ERROR: piece queue: {cell_str} cannot be assembled: {why}', flush=True)
            _note('task_blocked', cell=cell_str, reason=str(why)[:500])

    def _run_assemble_bg(cell_str, k):
        """Run the slow listing and data-fetch parts of cell assembly off the
        dispatch thread.  Returns a verdict tuple for _reap_assemblies() to
        apply on the main thread so state dicts stay single-threaded."""
        taken = []

        def _hand_on(lease, taken=taken):
            taken.append(lease)
            keeper.add(lease)       # renewed from the keeper thread while the pieces are listed
        t_a = time.time()
        try:
            status, info = pq.try_assemble(cell_str, on_claim=_hand_on)
        except (DynamoPermanent, ResultStoreError) as exc:
            for lease in taken:
                keeper.drop(lease)
            return ('fatal', cell_str, exc, None)
        except S3Transient as exc:
            for lease in taken:
                keeper.drop(lease)
            return ('soft_fail', cell_str, exc, None)
        except BaseException as exc:
            for lease in taken:
                keeper.drop(lease)
            return ('fatal', cell_str, exc, None)
        try_sec = time.time() - t_a
        if status != 'ready':
            for lease in taken:
                keeper.drop(lease)
            if status == 'already_done':
                return ('already_done', cell_str, k, try_sec)
            if status == 'repaired':
                return ('repaired', cell_str, info['repaired'], try_sec)
            if status == 'invalid':
                return ('invalid', cell_str, '; '.join(info.problems()), try_sec)
            held = isinstance(info, dict) and info.get('why') not in (None, 'incomplete', 'no_roots')
            return ('not_ready', cell_str, held, try_sec)
        asm_lease, roots, outs, cov = info['lease'], info['roots'], info['outs'], info['cov']
        why_tree = _verify_assembled_tree(k, trace_k, roots, outs)
        if why_tree is not None:
            _release_quietly(asm_lease)
            return ('hard_fail', cell_str, why_tree, try_sec)
        t_b = time.time()
        try:
            data = pq.assemble_data(cell_str, cov, outs, keep=_asm_keeper(asm_lease))
            data_sec = time.time() - t_b
            case, t, delta, L = k
            q_lines = data['q_lines']
            surv = data['survivors']
            qcache_gz = None
            qcache_sha = None
            qtext = None
            if (case, delta) == ('A', 1):
                qtext = ('\n'.join(q_lines) + ('\n' if q_lines else '')).encode('utf-8')
                qcache_gz = gzip.compress(qtext, mtime=0)
                qcache_sha = hashlib.sha256(qcache_gz).hexdigest()
            row = {
                'case': case, 't': t, 'delta': delta, 'L': L,
                'd': q_search.degree_d(case, t, delta),
                'ceiling': float(q_search.ceiling(case, t, delta, L, trace_k=trace_k)),
                'Q_count': len(q_lines), 'survivors': surv,
                'stderr': (f'piece_queue leaves={data["leaves"]} splits={data["splits"]} '
                           f'nodes_total={data["nodes_total"]}'),
                'elapsed': float(data.get('elapsed', 0.0)),
                'stats': dict(data.get('stats') or {'prefilter_rejected': 0,
                                                    'mod2_rejected': 0,
                                                    'exact_checked': 0}),
                'resumed_from': 0, 'qcache_hit': False, **qcache_reuse.row_fields(),
                'split': {'subtasks_done': data['leaves'], 'splits': data['splits'],
                          'timeouts': 0, 'nodes_total': data['nodes_total']},
                'coverage': {'roots_sha256': roots['roots_sha256'],
                             'leaves': data['leaves'], 'splits': data['splits'],
                             'nodes_total': data['nodes_total']},
            }
            row_origin.stamp(row, origin)
            counters = data.get('research_counters')
            if counters:            # a research switch on, or a cube-pair cut fault (q_search.CUBE_PAIR_CUT_FAULTS)
                row['research_counters'] = counters
                row['stderr'] += ' research: ' + ' '.join(f'{n}={v}' for n, v in counters.items())
                fault = q_search.cube_pair_fault_text(counters)
                if fault:
                    row['stderr'] += ' CUBE_PAIR_FAULT' + fault
            row['coverage'].update(
                result_binding(row, ident=roots.get('identity'), qcache_sha256=qcache_sha))
            return ('ready', cell_str, k, row, asm_lease, qcache_gz, qtext, cov, data, try_sec, data_sec)
        except (DynamoPermanent, ResultStoreError) as exc:
            _release_quietly(asm_lease)
            return ('fatal', cell_str, exc, None)
        except (AssemblyError, ValueError, KeyError) as exc:
            _release_quietly(asm_lease)
            return ('hard_fail', cell_str, repr(exc), try_sec)
        except Exception as exc:
            return ('data_soft_fail', cell_str, exc, asm_lease, try_sec)

    def _apply_assemble_result(res):
        tag = res[0]
        cell_str = res[1]
        if tag == 'fatal':
            raise res[2]
        if tag == 'soft_fail':
            exc = res[2]
            _soft_fail(cell_str, exc)
            _assembly_failed(cell_str, repr(exc), hard=False)
            return
        if tag == 'already_done':
            k, try_sec = res[2], res[3]
            dsec['assembly_try'] += try_sec
            dcnt['assembly_try'] += 1
            if not _accept(k, cell_str):
                asm_next_at[cell_str] = mono() + 5.0 * (0.75 + 0.5 * rng.random())
                return                  # reuse off and its summary cannot be read yet: asked again
            done.add(k)
            assembled_done.add(cell_str)
            return
        if tag == 'repaired':
            repaired, try_sec = res[2], res[3]
            dsec['assembly_try'] += try_sec
            dcnt['assembly_try'] += 1
            asm_soft.pop(cell_str, None)
            log(f'piece queue: repaired {repaired} unpublished child(ren) in {cell_str}',
                flush=True)
            return
        if tag == 'invalid':
            why, try_sec = res[2], res[3]
            dsec['assembly_try'] += try_sec
            dcnt['assembly_try'] += 1
            _assembly_failed(cell_str, why, hard=True)
            return
        if tag == 'not_ready':
            held, try_sec = res[2], res[3]
            dsec['assembly_try'] += try_sec
            dcnt['assembly_try'] += 1
            if not held:
                asm_soft.pop(cell_str, None)
            asm_next_at[cell_str] = mono() + 5.0 * (0.75 + 0.5 * rng.random())
            return
        if tag == 'hard_fail':
            why, try_sec = res[2], res[3]
            dsec['assembly_try'] += try_sec
            dcnt['assembly_try'] += 1
            asm_soft.pop(cell_str, None)
            _assembly_failed(cell_str, why, hard=True)
            return
        if tag == 'data_soft_fail':
            exc, asm_lease, try_sec = res[2], res[3], res[4]
            dsec['assembly_try'] += try_sec
            dcnt['assembly_try'] += 1
            if cell_str not in pending_finish or isinstance(exc, LeaseLost):
                pending_finish.pop(cell_str, None)
                _release_quietly(asm_lease)
            _soft_fail(cell_str, exc)
            _assembly_failed(cell_str, repr(exc), hard=False)
            return
        if tag == 'ready':
            _, _, k, row, asm_lease, qcache_gz, qtext, cov, data, try_sec, data_sec = res
            dsec['assembly_try'] += try_sec
            dcnt['assembly_try'] += 1
            dsec['assembly_data'] += data_sec
            dcnt['assembly_data'] += 1
            if stop_requested and _drain_over():
                log(f'piece queue: drain deadline; skipping finish of {cell_str} and '
                    'releasing its assembly lease', flush=True)
                _release_quietly(asm_lease)
                return
            t_c = time.time()
            try:
                if qtext is not None:
                    case, t, delta, L = k
                    ceil = q_search.ceiling(case, t, delta, L, trace_k=trace_k)
                    q_search._atomic_write(
                        q_search._qcache_path(t, L, ceil, mode='A1B0', trace_k=trace_k),
                        qtext.decode('utf-8'),
                    )
                _record_finished_cell(k, row, asm_lease, qcache_blob=qcache_gz, cov=cov)
            except (DynamoPermanent, ResultStoreError, PieceQueueFatal):
                raise                    # PieceQueueFatal: a reused or unflagged cell with reuse off: stop at once
            except Exception as exc:
                if cell_str not in pending_finish or isinstance(exc, LeaseLost):
                    pending_finish.pop(cell_str, None)
                    _release_quietly(asm_lease)
                _soft_fail(cell_str, exc)
                _assembly_failed(cell_str, repr(exc), hard=False)
                return
            finally:
                dsec['assembly_finish'] += time.time() - t_c
                dcnt['assembly_finish'] += 1
            _note('cell_assembled', cell=cell_str, leaves=data['leaves'],
                  splits=data['splits'], try_sec=round(try_sec, 4),
                  data_sec=round(data_sec, 4), finish_sec=round(time.time() - t_c, 4))

    def _reap_assemblies(wait_any=False):
        if not in_flight_asm:
            return
        if wait_any and not any(f.done() for f in in_flight_asm.values()):
            concurrent.futures.wait(
                in_flight_asm.values(), timeout=0.5,
                return_when=concurrent.futures.FIRST_COMPLETED)
        for cell_str in [c for c, f in list(in_flight_asm.items()) if f.done()]:
            fut = in_flight_asm.pop(cell_str)
            _apply_assemble_result(fut.result())

    def _try_assemble_cells(cells_to_check):
        for cell_str in cells_to_check:
            k = key_by_cell.get(cell_str)
            if k is None or cell_str in assembled_done or cell_str in blocked:
                continue
            if cell_str in in_flight_asm:
                continue
            if asm_next_at.get(cell_str, 0.0) > mono():
                continue
            pend = pending_finish.get(cell_str)
            if pend is not None:
                # The row is already in the file: repeat the steps after it, holding the same lease.
                try:
                    _record_finished_cell(pend['k'], pend['row'], pend['lease'],
                                          qcache_blob=pend['qcache'], cov=pend['cov'])
                except (DynamoPermanent, ResultStoreError, PieceQueueFatal):
                    raise                # PieceQueueFatal: reuse off and the row or its twin cannot stand (N4): stop
                except LeaseLost:
                    pending_finish.pop(cell_str, None)      # taken over: the normal path decides now
                    _release_quietly(pend['lease'])
                except Exception as exc:
                    _soft_fail(cell_str, exc)
                    _assembly_failed(cell_str, repr(exc), hard=False)
                continue
            if workers < 16 and keeper.demand.get('total_cores', workers) >= 32:
                defer_until = asm_defer_until.get(cell_str)
                now = mono()
                if defer_until is None:
                    asm_defer_until[cell_str] = now + 8.0 + 4.0 * rng.random()
                    continue
                if now < defer_until:
                    continue
            in_flight_asm[cell_str] = asm_ex.submit(_run_assemble_bg, cell_str, k)

    def _release_quietly(lease):
        keeper.drop(lease)
        try:
            pq.release(lease)
        except Exception:
            pass

    def _give_up(k, lease, reason):
        """A piece failed.  Count it; after three in a row this node stops claiming it."""
        cell_str = lease.cell
        key = (cell_str, lease.pid)
        piece_errors[key] = piece_errors.get(key, 0) + 1
        log(f'piece {cell_str}/{lease.pid} ERROR {piece_errors[key]}/3: {reason}', flush=True)
        _release_quietly(lease)
        if piece_errors[key] >= 3 and key not in quarantined:
            quarantined.add(key)
            log(f'piece {cell_str}/{lease.pid} QUARANTINED on this node (3 errors; other nodes '
                'may still try it)', flush=True)
            _note('task_quarantined', case=k[0], t=k[1], delta=k[2], L=k[3],
                  piece=lease.pid, reason=str(reason)[:500])
            if notify is not None:
                try:
                    notify(k, reason)
                except Exception:
                    pass

    def _commit_now(entry):
        t_in = time.time()
        try:
            return _commit_now_raw(entry)
        finally:
            d = time.time() - t_in
            entry['commit_sec'] = entry.get('commit_sec', 0.0) + d
            dsec['commit'] += d
            dcnt['commit'] += 1

    def _commit_now_raw(entry):
        """Commit one finished piece.  Returns 'committed', 'exists' or 'refused'
        when settled, or None when a transient error means try again later."""
        k, lease = entry['k'], entry['lease']
        try:
            outcome, _winning = pq.commit_piece(lease, **entry['kwargs'])
        except DynamoPermanent:
            raise
        except ResultStoreError:
            raise
        except PieceRefused as exc:
            _give_up(k, lease, f'refused: {exc}')
            return 'refused'
        except S3Transient as exc:
            entry['tries'] += 1
            since = entry.setdefault('since', mono())
            if mono() - since > TRANSIENT_GIVE_UP_SEC:
                raise PieceQueueFatal(f'piece {lease.cell}/{lease.pid} could not be committed for '
                                      f'{mono() - since:.0f}s: {exc!r}')
            entry['next_at'] = mono() + min(60.0, 2.0 ** entry['tries']) * (0.75 + 0.5 * rng.random())
            log(f'piece {lease.cell}/{lease.pid}: commit failed ({exc!r}); keeping the result and '
                f'trying again (try {entry["tries"]})', flush=True)
            return None
        except ValueError as exc:       # e.g. identity differs from roots.json: never retried
            _give_up(k, lease, f'refused: {exc}')
            return 'refused'
        keeper.drop(lease)
        piece_errors.pop((lease.cell, lease.pid), None)
        if entry.get('cleanup'):
            cleanup_piece(*entry['cleanup'])
        return outcome

    def _drain_over():
        """True once a stop signal's drain deadline has passed: no new commit may start."""
        return stop_state.get('sig') is not None and time.time() >= (stop_state.get('deadline') or 0)

    def _commit_or_keep(entry):
        """Commit a finished piece now, unless a drain's deadline has passed: then keep it for the
        last try (which also stops at the deadline) so the node leaves on time.  Returns the
        commit outcome ('committed'/'exists'/'refused') when settled, or None when kept."""
        if _drain_over():
            to_commit.append(entry)
            return None
        outcome = _commit_now(entry)
        if not outcome:
            to_commit.append(entry)
            return None
        return outcome

    def _flush_commits():
        for entry in list(to_commit):
            if _drain_over():       # checked before each try: one slow try can use up the drain
                return
            if entry['next_at'] > mono():
                continue
            if _commit_now(entry):
                to_commit.remove(entry)

    def _reconcile_finished(strict=False):
        """A cell this node's results file or the S3 markers call done, but the table still shows
        open, had its finish cut short (a crash between the row, the marker and done/cell.json).
        Finish it now, so B0 can use A1's qcache and every node sees it done.  The row is not
        written twice."""
        by_label = {label(k): k for k in done}
        try:
            cells_map = pq.list_cells()
        except S3Transient:
            if strict:
                raise           # the main loop's outage clock decides how long to wait
            return False
        todo = [c for c, st in cells_map.items() if st == 'open' and c in by_label]
        for c in todo:
            key_by_cell.setdefault(c, by_label[c])
            assembled_done.discard(c)
        if todo:
            log(f'piece queue: finishing {len(todo)} cell(s) whose last run stopped before its '
                f'summary was written: {", ".join(sorted(todo))}', flush=True)
            reconcile_left.extend(c for c in todo if c not in reconcile_left)
            _try_assemble_cells(todo)
        return True

    progress_at = [0.0]

    def _write_pieces_progress(force=False):
        """pieces.json, read by the status feed: how many pieces of the cells this node knows about
        are open, leased or done, from the local view (no extra table reads), and what the fleet
        looks like.  A status file is never worth stopping the search for."""
        if not progress_path or stop_requested or (not force and mono() < progress_at[0]):
            return              # nothing while draining: a drain's last seconds are not for status
        progress_at[0] = mono() + PIECES_PROGRESS_SEC
        try:
            cells = {}
            for k in seeded:
                c = label(k)
                if c not in assembled_done and c not in blocked:
                    counts = pq.cell_counts(c, cached=True)     # what this node last saw: no table read
                    if counts is not None:
                        ls = cell_local_stats.get(c)
                        if ls:
                            counts = dict(counts, **ls)
                        cells[c] = counts
            demand = keeper.demand
            doc = {'ts': int(time.time()), 'node': pq.owner.split('/')[0], 'cells': cells,
                   'cells_done': len(assembled_done),
                   'fleet': {'nodes': demand.get('nodes', 1), 'cores': demand.get('total_cores', workers),
                             'idle_cores': demand.get('idle_cores', 0)},
                   'in_flight': len(in_flight), 'to_commit': len(to_commit),
                   'counters': dict({n: pq.counters.get(n, 0) for n in
                                     ('pieces_claimed', 'pieces_stolen', 'pieces_healed',
                                      'pieces_committed_split', 'pieces_committed_done',
                                      'leases_released', 'cells_assembled',
                                      'pieces_refused', 'seals_failed')},
                                    pieces_timeouts=local_actions['timeout'],
                                    pieces_qcache=local_actions['qcache'],
                                    pieces_waiting=local_actions['waiting'],
                                    pieces_faults=local_actions['fault']),
                   'ddb': dict(getattr(pq, 'last_ddb_telemetry', {
                       'actual': int(round(getattr(pq, 'table_units', DEFAULT_TABLE_UNITS))),
                       'max': MAX_TABLE_UNITS,
                       'wanted_s': 0.0,
                       'paced_s': 0.0,
                       'sdk_retried': 0,
                   }))}
            tmp = progress_path + '.tmp'
            with open(tmp, 'w') as f:
                json.dump(doc, f)
            os.replace(tmp, progress_path)
            tel_path = os.path.join(os.path.dirname(progress_path), 'ddb_telemetry.jsonl')
            tel_row = {'ts': doc['ts'], 'node': doc['node'], **doc['ddb']}
            with open(tel_path, 'a') as f:
                f.write(json.dumps(tel_row, separators=(',', ':')) + '\n')
        except Exception:
            pass

    def _busy_pieces():
        """Pieces this node is running or holds a result for: never claimed a second time, even if
        their lease looks lapsed from here."""
        return ({(v[1].cell, v[1].pid) for v in in_flight.values()}
                | {(e['lease'].cell, e['lease'].pid) for e in to_commit}
                | {(m['lease'].cell, m['lease'].pid) for m in in_flight_commits.values()})

    def _nap(seconds):
        end = mono() + seconds
        while mono() < end and stop_state.get('sig') is None:
            sleep(min(0.5, max(0.0, end - mono())))

    def _attempt_timing(res, t_collect, entry, kwargs):
        """Extra fields for a finished piece's note: where its time went, how long the result
        waited for the dispatch thread, how long the commit took, and (for a piece that stopped
        early) the children that now carry the rest of its range."""
        out = {}
        try:
            phases = res.get('phases') or {}
            t_end = phases.get('t_end')
            out['phases'] = {name: round(v, 4) for name, v in phases.items()
                             if name != 't_end' and isinstance(v, (int, float))}
            if 'enum_sec' in out['phases'] or 'filter_sec' in out['phases']:
                out['compute_sec'] = round(
                    out['phases'].get('enum_sec', 0.0) + out['phases'].get('filter_sec', 0.0), 4)
            if isinstance(t_end, (int, float)):
                out['collect_wait_sec'] = round(max(0.0, t_collect - t_end), 4)
            out['commit_sec'] = round(entry.get('commit_sec', 0.0), 4)
            kids = kwargs.get('children') or ()
            out['n_children'] = len(kids)
            out['children'] = [ps.pid_of(c) for c in list(kids)[:12]]
        except Exception:
            pass
        return out

    _refresh_done_cells = _timer('refresh', _refresh_done_cells)
    _seed_next_cell = _timer('seed', _seed_next_cell)
    _try_assemble_cells = _timer('assemble', _try_assemble_cells)
    _nap = _timer('nap', _nap)

    # ---- main loop --------------------------------------------------------
    filter_stop = multiprocessing.Event()
    in_flight = {}          # Future -> (key, PieceLease, eff_timeout, submit_ts)
    in_flight_commits = {}  # Future -> meta dict for pipelined commits (Flowline 4/4)
    in_flight_asm = {}      # cell_str -> Future for background cell assembly
    asm_ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    io_workers = max(1, int(cfg.get('io_workers', 1)))
    commit_ex = (concurrent.futures.ThreadPoolExecutor(max_workers=io_workers)
                 if io_workers > 1 else None)
    commits_pipelined = 0
    subtasks_run = 0
    pieces_shared = 0
    share_asked = set()
    share_at = 0.0
    open_hint = 0
    transient_n = 0
    transient_since = None
    failed_last_round = False
    stop_requested = False
    paused_at = 0.0
    stuck_polls = 0
    error = ''

    def _run_commit_bg(entry, do_fanout, ident, split_depth):
        t_in = time.time()
        lease = entry['lease']
        kwargs = dict(entry['kwargs'])
        planned = []
        if do_fanout and cfg.get('fanout', 0) > 0 and kwargs.get('kind') == 'partial':
            planned = _plan_fanout(entry['k'], kwargs.get('children') or (),
                                   split_depth=split_depth)
            if planned:
                kwargs['fanout_splits'] = planned
        try:
            outcome, _winning = pq.commit_piece(lease, **kwargs)
        except (DynamoPermanent, ResultStoreError) as exc:
            return ('perm', exc, time.time() - t_in, 0)
        except (PieceRefused, ValueError) as exc:
            return ('refused', exc, time.time() - t_in, 0)
        except S3Transient as exc:
            return ('transient', exc, time.time() - t_in, 0)
        fan_made = len(planned) if outcome == 'committed' else 0
        return ('ok', None, time.time() - t_in, fan_made)

    def _reap_commits(wait_any=False, wait_all=False):
        if not in_flight_commits:
            return
        if wait_all:
            while in_flight_commits and not _drain_over():
                concurrent.futures.wait(
                    in_flight_commits.keys(), timeout=0.25,
                    return_when=concurrent.futures.FIRST_COMPLETED)
                _reap_commits(wait_any=False, wait_all=False)
            return
        if wait_any and not any(f.done() for f in in_flight_commits):
            concurrent.futures.wait(
                in_flight_commits.keys(), timeout=0.5,
                return_when=concurrent.futures.FIRST_COMPLETED)
        for fut in [f for f in list(in_flight_commits) if f.done()]:
            meta = in_flight_commits.pop(fut)
            entry = meta['entry']
            k, lease = entry['k'], entry['lease']
            st_bg, exc, c_sec, fan_made = fut.result()
            entry['commit_sec'] = entry.get('commit_sec', 0.0) + c_sec
            dsec['commit'] += c_sec
            dcnt['commit'] += 1
            if st_bg == 'perm':
                raise exc
            if st_bg == 'refused':
                _give_up(k, lease, f'refused: {exc}')
            elif st_bg == 'transient':
                entry['tries'] += 1
                since = entry.setdefault('since', mono())
                if mono() - since > TRANSIENT_GIVE_UP_SEC:
                    raise PieceQueueFatal(f'piece {lease.cell}/{lease.pid} could not be committed '
                                          f'for {mono() - since:.0f}s: {exc!r}')
                entry['next_at'] = mono() + min(60.0, 2.0 ** entry['tries']) * (0.75 + 0.5 * rng.random())
                log(f'piece {lease.cell}/{lease.pid}: commit failed ({exc!r}); keeping the result '
                    f'and trying again (try {entry["tries"]})', flush=True)
                to_commit.append(entry)
            else:
                keeper.drop(lease)
                piece_errors.pop((lease.cell, lease.pid), None)
                if entry.get('cleanup'):
                    cleanup_piece(*entry['cleanup'])
                if fan_made:
                    fan_stats['splits'] += fan_made
                    fan_stats['partials'] += 1
                    _note('pieces_fanned', cell=lease.cell, splits=fan_made,
                          total=fan_stats['splits'])
            if meta.get('emit_attempt'):
                case, t, delta, L = k
                _note('subtask_attempt', case=case, t=t, delta=delta, L=L,
                      kind='piece', spec_hash=lease.pid, status=meta['st_kind'],
                      **q_search.spec_prefix_fields(lease.spec),
                      Q_count=meta['q_count'], survivors=meta['surv_len'], nodes=meta['nodes'],
                      attempt_wall_sec=round(time.time() - meta['sub_ts'], 4),
                      **_attempt_timing(meta['res'], meta['t_collect'], entry, entry['kwargs']))

    def _commit_limit():
        units = getattr(pq, 'table_units', DEFAULT_TABLE_UNITS)
        return 1 if units < 100 else io_workers

    def _wait_commit_slot():
        while len(in_flight_commits) >= _commit_limit() and not _drain_over():
            _reap_commits(wait_any=True)

    def _cells_ready(cells):
        busy_cells = {m['lease'].cell for m in in_flight_commits.values()} | set(in_flight_asm)
        return [c for c in cells if c not in busy_cells]

    if executor_factory is None:
        def executor_factory():
            return concurrent.futures.ProcessPoolExecutor(
                max_workers=workers, initializer=pool_init,
                initargs=(q_search.CKPT_DIR, filter_stop),
            )

    log(f'piece queue ON (dynamo): owner={pq.owner} workers={workers} '
        f'lease={cfg["lease_s"]}s spill={cfg["spill_bytes"]}B '
        f'share={cfg["share_sec"]:g}s split_depth={cfg["split_depth"]}'
        + (f' io_workers={io_workers}' if io_workers > 1 else ''), flush=True)

    refresh_units = getattr(pq, 'refresh_table_units', None)
    if callable(refresh_units):
        refresh_units(log=log, local_cores=workers)
        keeper._last_units_check = mono()

    keeper.start()
    try:
        if start_done and not qcache_reuse.enabled():
            _check_start_summaries()
        with executor_factory() as ex:
            try:
                reconcile_checked = bool(_reconcile_finished())
            except (S3Transient, wl.ClockSkew) as exc:
                log(f'piece queue: could not check for unfinished cells yet: {exc!r}', flush=True)
            while True:
                try:
                    if failed_last_round:
                        failed_last_round = False       # this round decides whether the outage is over
                    else:
                        transient_n, transient_since = 0, None
                    if not stop_requested:
                        _refresh_done_cells()
                    _write_pieces_progress()
                    if not reconcile_checked and not stop_requested:
                        # The start could not read the list of cells: until it has, a cell this file
                        # calls done may still be open in the table, and the run must not end.
                        reconcile_checked = bool(_reconcile_finished(strict=True))
                    if reconcile_left:
                        # A quick restart can find the dead run's assembly lease still held: retry.
                        reconcile_left[:] = [c for c in reconcile_left if c not in assembled_done]
                        if reconcile_left and all(c in blocked for c in reconcile_left):
                            raise PieceQueueFatal('cannot finish: ' + '; '.join(
                                f'{c}: {blocked[c]}' for c in reconcile_left[:3]))
                        for c in reconcile_left:
                            since = reconcile_since.setdefault(c, mono())
                            if mono() - since > TRANSIENT_GIVE_UP_SEC:
                                raise PieceQueueFatal(f'{c} was finished in this results file but '
                                                      f'could not be finished in the table for '
                                                      f'{mono() - since:.0f}s')
                        if reconcile_left and not stop_requested:
                            _try_assemble_cells(list(reconcile_left))
                    _reap_commits()
                    _reap_assemblies()
                    if not remaining and not in_flight and not in_flight_commits \
                            and not in_flight_asm and not to_commit and not reconcile_left \
                            and reconcile_checked:
                        break
                    if max_subtasks and subtasks_run >= max_subtasks \
                            and not in_flight and not in_flight_commits and not in_flight_asm \
                            and not to_commit and not pending_finish:
                        break

                    # Stop signal handling
                    if stop_state.get('sig') is not None:
                        if not stop_requested:
                            stop_requested = True
                            keeper.stopping = True
                            filter_stop.set()
                            log(f'piece queue: stop signal {stop_state["sig"]}; pausing '
                                f'{len(in_flight)} in-flight piece(s)', flush=True)
                        if in_flight and time.time() >= (stop_state.get('deadline') or 0):
                            log(f'piece queue: drain deadline; releasing {len(in_flight)} lease(s)',
                                flush=True)
                            kill_pool_children()
                            for _f, (_k, lease, _et, _ts) in list(in_flight.items()):
                                _release_quietly(lease)
                            in_flight.clear()
                            ex.shutdown(wait=False, cancel_futures=True)
                            break
                        if in_flight and time.time() - paused_at >= PAUSE_EVERY_SEC:
                            pause_enum_q()
                            paused_at = time.time()

                    _flush_commits()

                    last_demand = keeper.demand

                    # Refill local worker slots from DynamoDB pieces
                    claim_stats = None
                    if not stop_requested and (not max_subtasks or subtasks_run < max_subtasks):
                        slots = workers - len(in_flight)
                        if max_subtasks:
                            slots = min(slots, max_subtasks - subtasks_run - len(in_flight))
                        if slots > 0:
                            fleet_cores = max(workers, last_demand.get('total_cores', workers))
                            target_open = max(2 * workers, 2 * fleet_cores)
                            if not seeded:
                                _seed_next_cell(ex, target_open)
                                _refresh_done_cells(force=True)
                            active_cells = [label(k) for k in seeded if label(k) not in blocked]
                            claimed, claim_stats = _timed(
                                'claim', pq.claim_next, active_cells, max_claims=slots,
                                skip=quarantined | _busy_pieces(), on_claim=keeper.add)
                            open_hint = claim_stats['open_left']
                            if claim_stats['ready_to_assemble']:
                                ready = _cells_ready(claim_stats['ready_to_assemble'])
                                if ready:
                                    _try_assemble_cells(ready)
                            # If still have idle slots, seed another cell so work never starves!
                            while len(claimed) < slots and _seed_next_cell(ex, target_open):
                                _refresh_done_cells(force=True)
                                active_cells = [label(k) for k in seeded if label(k) not in blocked]
                                more, claim_stats = _timed(
                                    'claim', pq.claim_next, active_cells,
                                    max_claims=slots - len(claimed),
                                    skip=quarantined | _busy_pieces(), on_claim=keeper.add)
                                claimed.extend(more)
                                open_hint = claim_stats['open_left']
                                if claim_stats['ready_to_assemble']:
                                    _try_assemble_cells(claim_stats['ready_to_assemble'])
                                if not more:
                                    break
                            for lease in claimed:
                                k = key_by_cell[lease.cell]
                                case, t, delta, L = k
                                _ensure_identity(k)
                                # A piece that ran out of time and could not be split gets longer.
                                rounds = atomic_round.get((lease.cell, lease.pid), 0)
                                eff = sub_timeout * (2 ** min(rounds, 4))
                                fut = ex.submit(_run_piece_isolated, case, t, delta, L,
                                                lease.spec, eff, trace_k)
                                in_flight[fut] = (k, lease, eff, time.time())
                        keeper.idle = max(0, workers - len(in_flight))

                    # Aggressive splitting across BOTH local cores AND remote idle nodes!  The idle
                    # demand is divided among the busy nodes: each answers its share, not all of it.
                    share_sec = cfg['share_sec']
                    if share_sec > 0 and not stop_requested and in_flight:
                        local_idle = max(0, workers - len(in_flight))
                        remote_idle = last_demand.get('other_idle_cores', 0)
                        busy = max(1, last_demand.get('busy_nodes', 0))
                        total_cores = last_demand.get('total_cores', 0)
                        idle_cores = last_demand.get('idle_cores', 0)
                        busy_cores = total_cores - idle_cores if total_cores > 0 else 0
                        if busy_cores > workers:
                            my_share = -(-(remote_idle * workers) // busy_cores)
                        else:
                            my_share = -(-remote_idle // busy)
                        need_splits = local_idle + my_share
                        if need_splits > 0:
                            # What is free to claim now, from the local view: not what it was the last
                            # time this node had a free core (that made busy nodes ignore idle ones).
                            open_hint = pq.open_pieces([label(k) for k in seeded if label(k) not in blocked],
                                                       quarantined)
                        if need_splits > 0 and open_hint < need_splits \
                                and time.time() - share_at >= min(1.0, share_sec):
                            share_at = time.time()
                            ask_n = min(len(in_flight), max(1, need_splits), MAX_SHARE_ASK)
                            n = share_long_pieces(ask_n, share_sec, share_asked)
                            if n:
                                pieces_shared += n
                                _note('pieces_shared', asked=n, idle=local_idle,
                                      remote_idle=remote_idle, total=pieces_shared)

                    if not in_flight:
                        if in_flight_commits and not _drain_over():
                            _reap_commits(wait_any=True)
                            continue
                        if in_flight_asm and not _drain_over():
                            _reap_assemblies(wait_any=True)
                            continue
                        if stop_requested:
                            _reap_commits(wait_all=True)
                            try:        # one last try each, within the drain deadline; else searched again
                                for entry in list(to_commit):
                                    if _drain_over():
                                        break
                                    if _commit_now(entry):
                                        to_commit.remove(entry)
                            except (S3Transient, wl.ClockSkew, PieceQueueFatal):
                                pass            # a drain leaves with exit 75; the piece is searched again
                            break
                        if not remaining and not to_commit and not reconcile_left and reconcile_checked:
                            break
                        if to_commit:
                            _nap(1.0)
                            continue
                        # Other nodes hold the last in-flight pieces: the heartbeat above says this
                        # node is idle, so busy nodes split them.  Cells whose pieces are all sealed
                        # are assembled (rate-limited per cell); then wait, with a little jitter.
                        _refresh_done_cells()
                        if not remaining and not reconcile_left and reconcile_checked:
                            break
                        # A node with nothing to do and nothing anyone else is doing is stuck:
                        # every piece left was given up on, or every cell left cannot be assembled.
                        if claim_stats is not None and (quarantined or blocked):
                            idle_all = (claim_stats['open_left'] == 0 and claim_stats['live_leased'] == 0
                                        and not claim_stats['ready_to_assemble'])
                            only_blocked = all(label(k) in blocked for k in remaining)
                            stuck_polls = stuck_polls + 1 if (idle_all or only_blocked) else 0
                            if stuck_polls >= STUCK_POLLS:
                                error = (f'stuck: {len(quarantined)} piece(s) given up on and '
                                         f'{len(blocked)} cell(s) that cannot be assembled '
                                         f'({"; ".join(f"{c}: {w}" for c, w in list(blocked.items())[:3])})')
                                raise PieceQueueFatal(error)
                        else:
                            stuck_polls = 0
                        _nap(IDLE_POLL_SEC * (0.75 + 0.5 * rng.random()))
                        continue

                    write_progress(
                        f'stage2_piece_queue_{len(in_flight)}',
                        time.time() - t0, len(done), 0, 0,
                        f'workers={workers} in_flight={[v[0] for v in in_flight.values()]}\n',
                    )
                    done_futs, _ = _timed(
                        'wait', concurrent.futures.wait,
                        in_flight.keys(),
                        timeout=PAUSE_EVERY_SEC if stop_requested else 1.0,
                        return_when=concurrent.futures.FIRST_COMPLETED,
                    )
                    t_collect = time.time()
                    for fut in done_futs:
                        k, lease, eff_timeout, sub_ts = in_flight.pop(fut)
                        case, t, delta, L = k
                        cell_str = lease.cell
                        ident = _ensure_identity(k)
                        split_depth = q_search._split_depth(t)
                        try:
                            res = fut.result()
                        except Exception as exc:
                            _give_up(k, lease, f'exception {exc!r}')
                            continue

                        st_kind = res.get('status')
                        if st_kind == 'paused':
                            _release_quietly(lease)
                            continue
                        if st_kind == 'error':
                            # Never split on an error: that would hide it behind a storm of children.
                            _give_up(k, lease, f'enum_q error: {res.get("error")}')
                            continue
                        if st_kind == 'timeout':
                            ceil = q_search.ceiling(case, t, delta, L, trace_k=trace_k)
                            kids = (None if q_search._spec_resume(lease.spec)
                                    else q_search._split_spec(q_search._spec_ranges(lease.spec),
                                                              t, L, ceil, depth=split_depth or 3))
                            if kids:
                                entry = {'k': k, 'lease': lease, 'tries': 0, 'next_at': 0.0,
                                         'kwargs': dict(kind='split', identity=ident,
                                                        split_depth=split_depth or 3, children=kids,
                                                        nodes=0)}
                                if commit_ex is not None and not _drain_over():
                                    _wait_commit_slot()
                                if commit_ex is not None and not _drain_over():
                                    cfut = commit_ex.submit(_run_commit_bg, entry, False, ident,
                                                            split_depth or 3)
                                    in_flight_commits[cfut] = {'entry': entry, 'lease': lease,
                                                               'emit_attempt': False}
                                    commits_pipelined += 1
                                else:
                                    _commit_or_keep(entry)
                                subtasks_run += 1
                            else:
                                key = (cell_str, lease.pid)
                                atomic_round[key] = atomic_round.get(key, 0) + 1
                                _release_quietly(lease)
                            continue

                        q_bytes = res.get('q_bytes')
                        surv = res.get('survivors') or []
                        surv_bytes = ('\n'.join(json.dumps(s) for s in surv)
                                      + ('\n' if surv else '')).encode('utf-8')
                        q_count = int(res.get('Q_count', 0))
                        nodes = int(res.get('nodes', 0))
                        piece_elapsed = res.get('elapsed')
                        if piece_elapsed is None or isinstance(piece_elapsed, bool):
                            piece_elapsed = max(0.0, t_collect - sub_ts)
                        piece_stats = res.get('stats') if isinstance(res.get('stats'), dict) else None
                        piece_counters = res.get('research_counters')
                        ls = cell_local_stats.setdefault(cell_str, {'nodes': 0, 'Q': 0, 'surv': 0})
                        ls['nodes'] += nodes
                        ls['Q'] += q_count
                        ls['surv'] += len(surv)
                        if q_bytes is None:
                            _give_up(k, lease, 'the search returned no Q lines')
                            continue

                        if st_kind == 'resumed':
                            ceil = q_search.ceiling(case, t, delta, L, trace_k=trace_k)
                            cursor = res.get('resume_cursor')
                            kids = q_search._continue_specs(lease.spec, cursor, t, L, ceil,
                                                            depth=split_depth)
                            if any(ps.pid_of(c) == lease.pid for c in kids):
                                # No-progress stop: never commit (validate_out refuses self-child).
                                # Run it again with more time.
                                key = (cell_str, lease.pid)
                                atomic_round[key] = atomic_round.get(key, 0) + 1
                                _release_quietly(lease)
                                continue
                            kwargs = dict(kind='partial', identity=ident, split_depth=split_depth,
                                          children=kids, q_bytes=q_bytes, surv_jsonl_bytes=surv_bytes,
                                          cursor=cursor, Q_count=q_count, survivors=len(surv),
                                          nodes=nodes, elapsed=piece_elapsed, stats=piece_stats,
                                          research_counters=piece_counters)
                        else:
                            kwargs = dict(kind='done', identity=ident, split_depth=split_depth,
                                          children=(), q_bytes=q_bytes, surv_jsonl_bytes=surv_bytes,
                                          cursor=None, Q_count=q_count, survivors=len(surv),
                                          nodes=nodes, elapsed=piece_elapsed, stats=piece_stats,
                                          research_counters=piece_counters)
                        entry = {'k': k, 'lease': lease, 'tries': 0, 'next_at': 0.0, 'kwargs': kwargs,
                                 'cleanup': (case, t, delta, L, lease.spec)}
                        if commit_ex is not None and not _drain_over():
                            _wait_commit_slot()
                        if commit_ex is not None and not _drain_over():
                            cfut = commit_ex.submit(
                                _run_commit_bg, entry, kwargs['kind'] == 'partial',
                                ident, split_depth)
                            in_flight_commits[cfut] = {
                                'entry': entry, 'lease': lease, 'emit_attempt': True,
                                'res': res, 't_collect': t_collect, 'sub_ts': sub_ts,
                                'st_kind': st_kind, 'q_count': q_count,
                                'surv_len': len(surv), 'nodes': nodes,
                            }
                            commits_pipelined += 1
                            subtasks_run += 1
                        else:
                            if _commit_or_keep(entry) == 'committed' and kwargs['kind'] == 'partial':
                                _fan_out(k, kwargs['children'])
                            subtasks_run += 1
                            _note('subtask_attempt', case=case, t=t, delta=delta, L=L,
                                  kind='piece', spec_hash=lease.pid, status=st_kind,
                                  **q_search.spec_prefix_fields(lease.spec),
                                  Q_count=q_count, survivors=len(surv), nodes=nodes,
                                  attempt_wall_sec=round(time.time() - sub_ts, 4),
                                  **_attempt_timing(res, t_collect, entry, kwargs))
                except DynamoPermanent:
                    raise
                except (S3Transient, wl.ClockSkew) as exc:
                    # A bad moment on the table, S3 or the clock: keep every result in hand,
                    # give back leases that were won but never started, wait, and go on.
                    # The clock of the outage starts at the first failure and stops only after a whole
                    # clean round, never because two failures were far apart.
                    now_m = mono()
                    if transient_since is None:
                        transient_since = now_m
                    transient_n += 1
                    failed_last_round = True
                    for lease in keeper.held():
                        if not any(lease is v[1] for v in in_flight.values()) \
                                and not any(e['lease'] is lease for e in to_commit) \
                                and not any(m['lease'] is lease for m in in_flight_commits.values()) \
                                and not any(lease is p['lease'] for p in pending_finish.values()) \
                                and not (lease.pid == '__assemble__' and lease.cell in in_flight_asm):
                            _release_quietly(lease)
                    if now_m - transient_since > TRANSIENT_GIVE_UP_SEC:
                        raise PieceQueueFatal(f'the table, S3 or the clock failed for '
                                              f'{now_m - transient_since:.0f}s: {exc!r}')
                    log(f'piece queue: {exc!r}; waiting and going on (try {transient_n})', flush=True)
                    _nap(min(30.0, 2.0 ** min(transient_n, 5)))
            if not stop_requested and not qcache_reuse.enabled():
                # Reuse off, last look before the run ends: every A1/B0 cell this run counts as done has passed
                # `_accept` (or its row check). Any that did not is checked now, so no path ends the run without it.
                left = [k for k in list(key_by_cell.values()) + list(start_done)
                        if k in done and qcache_reuse.in_scope(k) and label(k) not in reuse_checked]
                for k in left:
                    if not _accept(k, label(k)):
                        raise PieceQueueFatal(f'{label(k)} is counted as done but its done summary cannot be '
                                              'read to check it (PISOT_QCACHE_REUSE is off).')
                log(f'qcache_reuse end check: {len(left)} done A1/B0 cell(s) had not been checked', flush=True)
    except PieceQueueFatal as exc:
        error = str(exc)
        log(f'ERROR: piece queue: {error}', flush=True)
    except (DynamoPermanent, ResultStoreError) as exc:
        error = f'permanent error: {exc!r}'
        log(f'ERROR: piece queue: {error}', flush=True)
    except Exception as exc:
        error = f'unexpected error: {exc!r}'
        log(f'ERROR: piece queue: {error}\n{traceback.format_exc()}', flush=True)
    finally:
        if commit_ex is not None:
            commit_ex.shutdown(wait=True)
            try:
                _reap_commits()
            except Exception as exc:
                log(f'ERROR: piece queue commit cleanup failed: {exc!r}', flush=True)
                if not error:
                    error = f'commit cleanup error: {exc!r}'
        asm_ex.shutdown(wait=not stop_requested, cancel_futures=stop_requested)
        keeper.stop()
        # Release any remaining leases on exit and restore PISOT_SPLIT_DEPTH.
        for lease in keeper.held():
            try:
                pq.release(lease)
            except Exception:
                pass
        try:
            pq.heartbeat(workers, 0)
        except Exception:
            pass
        close_pq = getattr(pq, 'close', None)
        if callable(close_pq):
            close_pq()
        if old_depth_env is None:
            os.environ.pop('PISOT_SPLIT_DEPTH', None)
        else:
            os.environ['PISOT_SPLIT_DEPTH'] = old_depth_env

    counters = dict(pq.counters)
    counters.update(keeper_renewed=keeper.renewed, keeper_failed=keeper.failed,
                    quarantined=len(quarantined), blocked_cells=len(blocked),
                    commits_left_at_drain=(len(to_commit) + len(in_flight_commits)) if stop_requested else 0)
    if io_workers > 1:
        counters.update(io_workers=io_workers, commits_pipelined=commits_pipelined)
    if counters['commits_left_at_drain']:
        log(f'piece queue: left with {len(to_commit)} finished piece(s) not committed; their leases '
            'are given back and they are searched again', flush=True)
    if cfg.get('fanout', 0):
        counters.update(fanout_splits=fan_stats['splits'], fanout_partials=fan_stats['partials'])
    if cfg.get('table_units', 25) != 25:
        counters.update(table_units=cfg['table_units'])
    if cfg.get('table_refresh_paced_sec'):
        counters.update(table_refresh_paced_sec=cfg['table_refresh_paced_sec'],
                        table_fast_checks=keeper.fast_checks)
    if pq.budget is not None:
        counters.update(units_read=round(pq.budget.used['r'], 1),
                        units_written=round(pq.budget.used['w'], 1),
                        paced_sec=round(pq.budget.waited_s, 1))
    store_counters = getattr(getattr(pq, 'store', None), 'counters', None)
    if isinstance(store_counters, dict):
        counters['sdk_retried'] = store_counters.get('sdk_retried', 0)
    for name in sorted(dsec):
        counters[f'dispatch_{name}_sec'] = round(dsec[name], 1)
        counters[f'dispatch_{name}_n'] = dcnt[name]
    log(f'piece queue summary: {json.dumps(counters, sort_keys=True)}', flush=True)
    return {
        'exit_code': 1 if error else (75 if stop_requested else 0),
        'error': error,
        'tasks_done': len(done),
        'subtasks_run': subtasks_run,
        'pieces_shared': pieces_shared,
        'counters': counters,
    }
