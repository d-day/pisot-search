#!/usr/bin/env python3
"""DynamoPieceQueue: DynamoDB-backed piece queue for sharing enum_q searches
across all cores and all nodes (Part B of docs/GRANULAR_WORK_DESIGN.md).

Why: S3WorkQueue leases whole (case, t, delta, L) cells for 30 minutes, so fast
nodes hoard every square in the grid while late or smaller nodes sit idle.
DynamoPieceQueue breaks every cell into disjoint pieces in the DynamoDB table
`pisot-pieces` (in-process botocore, ~4 ms/write, zero aws CLI calls), with
short leases, clock-skew protection, fleet-wide idle demand heartbeats for
aggressive splitting, and in-process boto3 S3 spill (work_list_s3.S3Results)
for data blobs above `spill_bytes` (default 3 KB) so the fleet stays inside
the 25 WCU/s free-tier table.  Every call is paced to a per-node share of the
table's 25 read and 25 write units per second (BudgetedClient).

Partition layout under `store.namespace` (e.g. `test-runs/<run id>`):

  pk = [<ns>/]pieces/_run
    sk = cell/<cell>          mutable cell index: s ('open'|'done'), u (ms), f (seal ms)
    sk = heartbeat/<owner>    node capacity + idle cores: c, i, x (expiry ms), u (ms)

  pk = [<ns>/]pieces/<cell>
    sk = roots.json           write-once initial queue (piece_store.make_roots)
    sk = open/<pid>.json      write-once child piece spec (roots stay in roots.json)
    sk = lease/<pid>          mutable lease: o owner, a attempt, x expiry ms, n nonce, f seal
    sk = lease/__assemble__   mutable lease for single-winner cell assembly
    sk = out/<pid>.json       write-once commit record (v1 split, v2 inline, v3 S3-spilled)
    sk = done/cell.json       write-once assembled cell summary (+ optional A1 qcache pointer)

Nothing is ever deleted (node IAM policy has no DeleteItem).  Proof safety:
every piece commit is write-once with identity verification against roots.json,
children are always published before sealing the parent lease, takeovers heal
any crashed post-commit publish, and assembly requires piece_store.walk().complete.
"""
import collections
import concurrent.futures
import contextlib
import gzip
import json
import os
import random
import re
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import piece_store as ps  # noqa: E402
import work_list as wl  # noqa: E402
from piece_store import S3Transient  # noqa: E402
from piece_store_dynamo import (DynamoPermanent, ItemTooLarge,  # noqa: E402
                                classify_dynamo_error)
from work_list_s3 import ResultTooLarge  # noqa: E402

DEFAULT_LEASE_S = 300          # 5 min piece lease; renewed every lease_s / 3
DEFAULT_SKEW_S = 30            # expiry margin before takeover
DEFAULT_SKEW_LIMIT_S = 30      # clock skew guard (same as work_list.py)
DEFAULT_SPILL_BYTES = 3_000    # a piece whose gzipped data is above this spills its big files to S3
KEEP_INLINE_BYTES = 1_024      # a spilled piece still keeps files this small inside its record
TABLE_UNITS = 25               # the always-free table: 25 read and 25 write units per second, whole fleet
MAX_TABLE_UNITS = 500          # hard system-wide cap for symmetric table capacity
FLEET_SHARE = 0.8              # the part of them this queue may use (the rest: other jobs, mirror)
DEFAULT_SCAN_S = 8.0           # a node re-reads a cell's pieces and leases at most this often
DEFAULT_HEARTBEAT_TTL_S = 45   # fleet idle-demand heartbeat lifetime
ASSEMBLE_LEASE_PID = '__assemble__'
_LOSSES_BEFORE_RESCAN = 3
_OWNER_OK = re.compile(r'^[A-Za-z0-9._:/-]{1,128}$')

COUNTER_NAMES = (
    'cells_seeded', 'cells_assembled', 'cells_repaired',
    'pieces_claimed', 'pieces_stolen', 'pieces_claim_lost', 'pieces_healed',
    'pieces_committed_done', 'pieces_committed_partial', 'pieces_committed_split',
    'pieces_already_committed', 'children_published',
    'blobs_inline', 'blobs_spilled',
    'leases_renewed', 'leases_lost', 'leases_released', 'leases_sealed',
    'heartbeats_sent', 'throttled', 'scans', 'scans_skipped', 'pieces_refused',
    'claims_cut_short', 'seals_failed',
    'skew_refusals', 'skew_unknown', 'skew_stale', 'skew_bad_samples',
)


class PieceLease:
    """A lease held on one piece (or on __assemble__) of a cell."""
    __slots__ = ('cell', 'pid', 'spec', 'owner', 'attempt', 'nonce',
                 'expires_ms', 'confirmed_ms', 'confirmed_mono', 'lost', 'skewed')

    def __init__(self, cell, pid, spec, owner, attempt, nonce, expires_ms,
                 confirmed_ms, confirmed_mono):
        self.cell, self.pid, self.spec = cell, pid, spec
        self.owner, self.attempt, self.nonce = owner, attempt, nonce
        self.expires_ms, self.confirmed_ms = expires_ms, confirmed_ms
        self.confirmed_mono = confirmed_mono
        self.lost = False
        self.skewed = False

    def __repr__(self):
        return (f'PieceLease({self.cell}/{self.pid} owner={self.owner} '
                f'attempt={self.attempt} expires_ms={self.expires_ms})')


def _gz(data_bytes):
    return gzip.compress(bytes(data_bytes), mtime=0)


def _num(attr, default=None):
    try:
        return int(attr['N'])
    except (KeyError, TypeError, ValueError):
        return default


def _lease_row(it):
    return {
        'owner': it.get('o', {}).get('S'),
        'attempt': _num(it.get('a'), 0),
        'expires_ms': _num(it.get('x'), 0),
        'nonce': it.get('n', {}).get('S'),
        'sealed': 'f' in it,
    }


def _sdk_retried(exc):
    try:
        return int(((getattr(exc, 'response', None) or {}).get('ResponseMetadata') or {})
                   .get('RetryAttempts') or 0) > 0
    except (AttributeError, TypeError, ValueError):
        return False


class PieceRefused(ValueError):
    """A piece outcome that must not be committed (the queue wrote nothing)."""


class CountMismatch(PieceRefused):
    """The Q or survivor lines handed over do not match the counts the piece reported."""


class PieceTooBig(PieceRefused):
    """The piece's data would unpack to more than a reader may read back (piece_store.MAX_UNPACKED)."""


class AssemblyError(RuntimeError):
    """A cell whose pieces all finished cannot be assembled (a count or data check failed)."""


class LeaseLost(RuntimeError):
    """The assembly lease was lost while data was being read."""


class BudgetedClient:
    """Wraps a botocore DynamoDB client and paces its calls to a read and a write unit rate.

    Why: the table is always-free only up to 25 read and 25 write units per second for the whole
    fleet; a throttled call costs a retry and a burst of throttles stalls every node.  Each call
    asks for ConsumedCapacity, charges what the table says it used (an estimate if it says
    nothing), and a thread that finds its bucket in debt sleeps until the debt is paid.  A
    debt model, not a hard gate: one call is never refused, only delayed."""
    _OPS = {'put_item': 'w', 'update_item': 'w', 'delete_item': 'w', 'get_item': 'r', 'query': 'r'}

    def __init__(self, client, read_units_s, write_units_s, *, mono=time.monotonic,
                 sleep=time.sleep, burst_s=2.0):
        self._c = client
        self._mono, self._sleep, self.burst_s = mono, sleep, float(burst_s)
        self._lock = threading.Lock()
        self.rate = {'r': float(read_units_s), 'w': float(write_units_s)}
        if min(self.rate.values()) <= 0:
            raise ValueError('unit rates must be positive')
        self._tokens = {k: v * self.burst_s for k, v in self.rate.items()}
        self._at = self._mono()
        self.used = {'r': 0.0, 'w': 0.0}
        self.calls = 0
        self.waited_s = 0.0
        self.waited_by_kind = {'r': 0.0, 'w': 0.0}
        self._local = threading.local()

    @contextlib.contextmanager
    def urgent(self):
        """Calls made inside are charged but never made to wait: a lease renewal or a heartbeat
        is one small write, and must not queue behind a big read that has run the bucket into debt."""
        depth = getattr(self._local, 'urgent', 0)
        self._local.urgent = depth + 1
        try:
            yield
        finally:
            self._local.urgent = depth

    def set_rates(self, read_units_s, write_units_s):
        with self._lock:
            self.rate = {'r': max(0.1, float(read_units_s)), 'w': max(0.1, float(write_units_s))}

    def _refill(self):
        now = self._mono()
        dt, self._at = max(0.0, now - self._at), now
        for k in ('r', 'w'):
            self._tokens[k] = min(self.rate[k] * self.burst_s, self._tokens[k] + dt * self.rate[k])

    def _pay_debt(self, kind):
        if getattr(self._local, 'urgent', 0):
            return
        with self._lock:
            self._refill()
            wait = -self._tokens[kind] / self.rate[kind] if self._tokens[kind] < 0 else 0.0
        if wait > 0:
            self._sleep(wait)
            with self._lock:
                self.waited_s += wait
                self.waited_by_kind[kind] += wait

    def _charge(self, kind, resp, estimate):
        units = estimate
        try:
            got = (resp or {}).get('ConsumedCapacity') or {}
            if 'CapacityUnits' in got:
                units = float(got['CapacityUnits'])
        except (AttributeError, TypeError, ValueError):
            pass
        with self._lock:
            self._refill()
            self._tokens[kind] -= units
            self.used[kind] += units
            self.calls += 1

    def snapshot_delta(self):
        """Cumulative counters for computing per-heartbeat demand deltas."""
        with self._lock:
            return {
                'r': self.used['r'],
                'w': self.used['w'],
                'waited_r': self.waited_by_kind['r'],
                'waited_w': self.waited_by_kind['w'],
                'waited_s': self.waited_s,
                'rate_r': self.rate['r'],
                'rate_w': self.rate['w'],
            }

    def __getattr__(self, name):
        attr = getattr(self._c, name)
        kind = self._OPS.get(name)
        if kind is None or not callable(attr):
            return attr

        def call(**kw):
            kw.setdefault('ReturnConsumedCapacity', 'TOTAL')
            self._pay_debt(kind)
            try:
                resp = attr(**kw)
            except Exception:
                self._charge(kind, None, 1.0)     # a refused call still cost a round trip
                raise
            self._charge(kind, resp, 1.0)
            return resp
        return call


class DynamoPieceQueue:
    """Shared piece queue over DynamoPieceStore (pisot-pieces table).

    Thread-safe: one queue instance may be shared by the worker's dispatch and
    heartbeat/IO threads.  All DynamoDB writes use conditional expressions;
    clock skew is guarded via work_list._Tap.
    """

    def __init__(self, store, owner, *, lease_s=DEFAULT_LEASE_S, skew_s=DEFAULT_SKEW_S,
                 skew_limit_s=DEFAULT_SKEW_LIMIT_S, blob_store=None,
                 spill_bytes=DEFAULT_SPILL_BYTES, heartbeat_ttl_s=DEFAULT_HEARTBEAT_TTL_S,
                 clock=None, mono=None, rng=None, date_parser=None,
                 units_per_s=None, scan_s=DEFAULT_SCAN_S, sleep=None, second=None,
                 table_units=TABLE_UNITS, io_workers=1, burst_s=2.0):
        if not isinstance(owner, str) or not _OWNER_OK.fullmatch(owner):
            raise ValueError(f'owner {owner!r} must be 1..128 safe characters')
        if lease_s <= 0 or skew_s < 0:
            raise ValueError('lease_s must be positive and skew_s non-negative')
        if table_units <= 0 or table_units > MAX_TABLE_UNITS:
            raise ValueError(f'table_units must be between 1 and {MAX_TABLE_UNITS}')
        self.table_units_configured = float(table_units)
        self.table_units = float(table_units)   # units a second each table is provisioned for
        self._table_units_checked = False
        self.store = store
        self.owner = owner
        self.lease_ms = int(lease_s * 1000)
        self.skew_ms = int(skew_s * 1000)
        self.blob_store = blob_store if blob_store is not None else getattr(store, 'blob_store', None)
        if self.blob_store is not None and getattr(store, 'blob_store', None) is None:
            store.blob_store = self.blob_store
        self.spill_bytes = max(0, int(spill_bytes))
        self.heartbeat_ttl_ms = int(heartbeat_ttl_s * 1000)
        self.clock = clock or time.time
        self.mono = mono or time.monotonic
        self.rng = rng or random.Random()
        self.counters = {k: 0 for k in COUNTER_NAMES}
        self._lock = threading.Lock()
        self._roots = {}          # cell -> roots_rec (write-once)
        self._open_cache = {}     # cell -> {pid: spec} (write-once child specs)
        self.scan_s = float(scan_s)
        self._view = {}           # cell -> {'at': mono, 'specs': {pid: spec}, 'leases': {pid: row}}
        self._mine = set()        # (cell, pid) leases this queue holds and has not sealed or released
        self._scan_cost = {}      # cell -> read units its last scan took (with a budget)
        self._fleet_nodes = 1
        self.budget = None
        self.io_workers = max(1, int(io_workers))
        self.burst_s = max(1.0, min(300.0, float(burst_s)))
        self._io_pool = (concurrent.futures.ThreadPoolExecutor(max_workers=self.io_workers)
                         if self.io_workers > 1 else None)
        # second = (client, table name) of a second table (piece_table_split.py): every item lives
        # in one of the two, each table with its own unit budget.  None: one table, as always.
        if second is not None:
            from piece_table_split import MultiBudget, SplitClient
            ends = [store.ddb, second[0]]
            if units_per_s is not None:
                ends = [BudgetedClient(c, units_per_s, units_per_s, mono=self.mono,
                                       sleep=sleep or time.sleep, burst_s=self.burst_s) for c in ends]
                self.budget = MultiBudget(ends)
            store.ddb = SplitClient(ends, [store.table, second[1]],
                                    parallel_query=(self.io_workers > 1))
        elif units_per_s is not None:
            self.budget = BudgetedClient(store.ddb, units_per_s, units_per_s,
                                         mono=self.mono, sleep=sleep or time.sleep,
                                         burst_s=self.burst_s)
            store.ddb = self.budget

        self._tel_prev = self.budget.snapshot_delta() if self.budget is not None else None
        self._tel_prev_sdk = int((getattr(store, 'counters', None) or {}).get('sdk_retried', 0))
        self._tel_prev_mono = self.mono()
        actual_init = (int(round(self.table_units))
                       if float(self.table_units).is_integer() else round(self.table_units, 1))
        self.last_ddb_telemetry = {
            'actual': actual_init,
            'max': MAX_TABLE_UNITS,
            'wanted_s': 0.0,
            'paced_s': 0.0,
            'sdk_retried': 0,
        }
        self.last_ddb_deltas = {
            'wcu_used': 0.0,
            'rcu_used': 0.0,
            'paced_s': 0.0,
            'sdk_retried': 0,
            'wanted_s': 0.0,
        }

        # Reuse WorkList's clock-skew guard on the store's client without touching
        # any list records.  We attach a tiny observer using the exact same interval
        # math as work_list.WorkList.
        self._skew_wl = wl.WorkList(
            store, '__pq_clock__', owner, lease_s=lease_s, skew_s=skew_s,
            clock=self.clock, mono=self.mono, rng=self.rng,
            skew_limit_s=skew_limit_s, date_parser=date_parser,
        )

    def close(self):
        """Shut down concurrent I/O pools if enabled (Flowline 4/4)."""
        if self._io_pool is not None:
            self._io_pool.shutdown(wait=True)
            self._io_pool = None
        close_ddb = getattr(self.store.ddb, 'close', None)
        if callable(close_ddb):
            close_ddb()

    # ---- clock skew delegation --------------------------------------------
    def check_clock(self):
        return self._skew_wl.check_clock()

    def require_clock(self):
        try:
            return self._skew_wl.require_clock()
        except wl.ClockSkew:
            self._sync_skew_counters()
            raise

    def skew_state(self):
        return self._skew_wl.skew_state()

    def _sync_skew_counters(self):
        with self._lock:
            for k in ('skew_refusals', 'skew_unknown', 'skew_stale', 'skew_bad_samples'):
                self.counters[k] = self._skew_wl.counters[k]

    def _guard(self, what, count_unknown=True):
        try:
            self._skew_wl._guard(what, count_unknown=count_unknown)
        finally:
            self._sync_skew_counters()

    # ---- helpers ----------------------------------------------------------
    def _urgent(self):
        """A context in which this queue's calls are never delayed by the unit budget."""
        return self.budget.urgent() if self.budget is not None else contextlib.nullcontext()

    def _bump(self, k, v=1):
        with self._lock:
            self.counters[k] += v

    def now_ms(self):
        return int(self.clock() * 1000)

    def _pk_cell(self, cell):
        return self.store._pk(f'pieces/{ps.cell_key(cell)}')

    def _pk_run(self):
        return self.store._pk('pieces/_run')

    def _ddb(self, op, retry_transient, **kw):
        store = self.store
        fn = getattr(store.ddb, op)
        last = None
        for i in range(store.retries):
            try:
                r = fn(TableName=store.table, **kw)
                store._note_sdk_retries(r)
                return 'ok', r
            except Exception as e:
                store._note_sdk_retries(getattr(e, 'response', None))
                kind = classify_dynamo_error(e)
                if kind == 'exists':
                    return 'exists', e
                if kind == 'permanent':
                    raise DynamoPermanent(f'{op}: {e!r}') from e
                if kind == 'throttled':
                    self._bump('throttled')
                    store._bump('throttled')
                elif not retry_transient:
                    return 'unknown', e
                last = e
                if i + 1 < store.retries:
                    store._sleep(i)
        raise S3Transient(f'{op}: gave up after {store.retries} tries: {last!r}') from last

    def _query(self, pk, sk_prefix, projection=None, consistent=True):
        """All raw items under (pk, begins_with(sk, sk_prefix)); strongly consistent unless
        the caller can live with a slightly old answer (half the read units)."""
        out, start = [], None
        while True:
            kw = {
                'ConsistentRead': bool(consistent),
                'KeyConditionExpression': '#p = :p AND begins_with(#s, :s)',
                'ExpressionAttributeNames': {'#p': 'pk', '#s': 'sk'},
                'ExpressionAttributeValues': {':p': {'S': pk}, ':s': {'S': sk_prefix}},
            }
            if projection:
                kw['ProjectionExpression'] = projection
            if start:
                kw['ExclusiveStartKey'] = start
            _, r = self._ddb('query', True, **kw)
            out.extend(r.get('Items', []))
            start = r.get('LastEvaluatedKey')
            if not start:
                return out

    # ---- fleet heartbeat & idle demand ------------------------------------
    def heartbeat(self, total_cores, idle_cores):
        """Publish this node's capacity and idle cores to _run/heartbeat/<owner>.
        1 WCU per call.  Other busy nodes read this to decide when to split
        long-running pieces aggressively."""
        now = self.now_ms()
        exp = now + self.heartbeat_ttl_ms
        with self._urgent():
            self._ddb(
                'update_item', True,
                Key={'pk': {'S': self._pk_run()}, 'sk': {'S': f'heartbeat/{self.owner}'}},
                UpdateExpression='SET #c = :c, #i = :i, #x = :x, #u = :u',
                ExpressionAttributeNames={'#c': 'c', '#i': 'i', '#x': 'x', '#u': 'u'},
                ExpressionAttributeValues={
                    ':c': {'N': str(int(total_cores))},
                    ':i': {'N': str(max(0, int(idle_cores)))},
                    ':x': {'N': str(exp)},
                    ':u': {'N': str(now)},
                },
            )
        self._bump('heartbeats_sent')

    def fleet_demand(self):
        """Read live node heartbeats from _run in one Query.
        Returns {'nodes', 'total_cores', 'idle_cores', 'other_idle_cores', 'owners'}."""
        now = self.now_ms()
        with self._urgent():        # read by the lease keeper: a paced read would stop its renewals
            rows = self._query(self._pk_run(), 'heartbeat/')
        nodes = total_cores = idle_cores = other_idle = busy = 0
        owners = []
        for it in rows:
            exp = _num(it.get('x'), 0)
            if exp < now:
                continue
            who = it['sk']['S'][len('heartbeat/'):]
            c = max(0, _num(it.get('c'), 0))
            i = max(0, _num(it.get('i'), 0))
            nodes += 1
            total_cores += c
            idle_cores += i
            if who != self.owner:
                other_idle += i
            if i < c:
                busy += 1
            owners.append(who)
        return {
            'nodes': nodes,
            'total_cores': total_cores,
            'idle_cores': idle_cores,
            'other_idle_cores': other_idle,
            'busy_nodes': busy,
            'owners': sorted(owners),
        }

    def _fmt_table_units(self):
        return (int(round(self.table_units))
                if float(self.table_units).is_integer() else round(self.table_units, 1))

    def read_table_units(self):
        """Read-only describe_table lookup of ProvisionedThroughput.

        Returns min(ReadCapacityUnits, WriteCapacityUnits) as float when both
        are present and positive, or None when on-demand/unavailable/errored."""
        try:
            describe = getattr(self.store.ddb, 'describe_table', None)
            if not callable(describe):
                return None
            resp = describe(TableName=self.store.table)
            table = (resp or {}).get('Table') or {}
            billing = (table.get('BillingModeSummary') or {}).get('BillingMode')
            if billing == 'PAY_PER_REQUEST':
                return None
            pt = table.get('ProvisionedThroughput') or {}
            rcu = pt.get('ReadCapacityUnits')
            wcu = pt.get('WriteCapacityUnits')
            if rcu is None or wcu is None:
                return None
            rcu_f, wcu_f = float(rcu), float(wcu)
            if rcu_f <= 0 or wcu_f <= 0:
                return None
            return min(rcu_f, wcu_f)
        except Exception:
            return None

    def refresh_table_units(self, *, log=None, local_cores=None, total_cores=None):
        """Update table_units and BudgetedClient rates from live describe_table.

        Caps the live capacity at MAX_TABLE_UNITS (200) and falls back to the
        existing/configured capacity if describe_table returns None."""
        raw = self.read_table_units()
        if raw is None:
            return None
        capped = min(float(raw), float(MAX_TABLE_UNITS))
        with self._lock:
            prev = self.table_units
            first = not self._table_units_checked
            self._table_units_checked = True
            changed = capped != prev
            if changed:
                self.table_units = capped
                self.last_ddb_telemetry = dict(self.last_ddb_telemetry,
                                               actual=self._fmt_table_units())
        if changed or (first and capped != self.table_units_configured):
            self.set_fleet_nodes(self._fleet_nodes, local_cores=local_cores, total_cores=total_cores)
            if log is not None:
                note = f' (capped from {raw:g} at {MAX_TABLE_UNITS})' if raw > MAX_TABLE_UNITS else ''
                if first:
                    log(f'piece queue: table capacity actual={capped:g} '
                        f'configured={self.table_units_configured:g}{note}', flush=True)
                else:
                    log(f'piece queue: table capacity changed {prev:g} -> {capped:g}{note}',
                        flush=True)
        return capped

    def waited_total(self):
        """Seconds this node has waited for the unit budget since it started (0.0 without a budget)."""
        if self.budget is None:
            return 0.0
        try:
            return float(self.budget.snapshot_delta().get('waited_s', 0.0))
        except Exception:
            return 0.0

    def sample_ddb_telemetry(self):
        """Compute delta demand metrics since the previous heartbeat/sample."""
        now = self.mono()
        cur_sdk = int((getattr(self.store, 'counters', None) or {}).get('sdk_retried', 0))
        cur = self.budget.snapshot_delta() if self.budget is not None else None
        with self._lock:
            dt = max(1.0, now - self._tel_prev_mono)
            sdk_delta = max(0, cur_sdk - self._tel_prev_sdk)
            wcu_used = rcu_used = paced_s = wanted_s = 0.0
            if cur is not None and self._tel_prev is not None:
                prev = self._tel_prev
                rcu_used = max(0.0, cur['r'] - prev['r'])
                wcu_used = max(0.0, cur['w'] - prev['w'])
                waited_r = max(0.0, cur['waited_r'] - prev['waited_r'])
                waited_w = max(0.0, cur['waited_w'] - prev['waited_w'])
                paced_s = max(0.0, cur['waited_s'] - prev['waited_s'])
                wanted_r_s = (rcu_used + waited_r * cur['rate_r']) / dt
                wanted_w_s = (wcu_used + waited_w * cur['rate_w']) / dt
                wanted_s = max(wanted_r_s, wanted_w_s)
            self._tel_prev = cur
            self._tel_prev_sdk = cur_sdk
            self._tel_prev_mono = now
            self.last_ddb_deltas = {
                'wcu_used': round(wcu_used, 1),
                'rcu_used': round(rcu_used, 1),
                'paced_s': round(paced_s, 1),
                'sdk_retried': sdk_delta,
                'wanted_s': round(wanted_s, 1),
            }
            tel = {
                'actual': self._fmt_table_units(),
                'max': MAX_TABLE_UNITS,
                'wanted_s': round(wanted_s, 1),
                'paced_s': round(paced_s, 1),
                'sdk_retried': sdk_delta,
            }
            self.last_ddb_telemetry = tel
            return dict(tel)

    def set_fleet_nodes(self, nodes, local_cores=None, total_cores=None):
        """Give this node its share of the table's read and write units.

        Writes are weighted by core share when local_cores and total_cores are
        given and positive so a large node is not throttled down to a small
        node's budget. Reads give every node a small floor (up to 5.0 RCU/s)
        and split any remaining read budget by core share so small nodes keep
        scanning without starving larger ones."""
        self._fleet_nodes = max(1, int(nodes))
        if self.budget is None:
            return None
        total_r = self.table_units * FLEET_SHARE
        has_cores = (local_cores is not None and total_cores is not None
                     and local_cores > 0 and total_cores > 0)
        if has_cores:
            w_frac = local_cores / max(local_cores, total_cores)
            r_floor = min(5.0, total_r / self._fleet_nodes)
            rem_r = max(0.0, total_r - self._fleet_nodes * r_floor)
            r_share = max(1.0, r_floor + rem_r * w_frac)
        else:
            w_frac = 1.0 / self._fleet_nodes
            r_share = max(1.0, total_r / self._fleet_nodes)
        w_share = max(1.0, total_r * w_frac)
        self.budget.set_rates(r_share, w_share)
        return w_share

    # ---- cell lifecycle ---------------------------------------------------
    def seed_cell(self, cell, identity, root_specs):
        """Create pieces/<cell>/roots.json and register the cell in _run.
        Idempotent across nodes: first writer creates roots.json, others get
        'exists_same', and an already-finished cell returns 'already_done'.
        Raises ValueError on identity/roots mismatch."""
        cell = ps.cell_key(cell)
        if self.get_cell_done(cell) is not None:
            self._mark_run_cell_done(cell)
            return 'already_done'
        res = self.store.put_roots(cell, identity, root_specs)
        if res == 'exists_different':
            raise ValueError(f'cell {cell}: roots.json already exists with a different '
                             f'identity or initial queue')
        roots = self.store.get_roots(cell)
        with self._lock:
            self._roots[cell] = roots
            self._open_cache.setdefault(cell, {})
        now = self.now_ms()
        self._ddb(
            'update_item', True,
            Key={'pk': {'S': self._pk_run()}, 'sk': {'S': f'cell/{cell}'}},
            UpdateExpression='SET #s = :s, #u = :u',
            ConditionExpression='attribute_not_exists(#s)',
            ExpressionAttributeNames={'#s': 's', '#u': 'u'},
            ExpressionAttributeValues={':s': {'S': 'open'}, ':u': {'N': str(now)}},
        )
        if res == 'created':
            self._bump('cells_seeded')
        return res

    def list_cells(self):
        """{cell: 'open' | 'done'} from _run in one Query."""
        out = {}
        for it in self._query(self._pk_run(), 'cell/', consistent=False):
            name = it['sk']['S'][len('cell/'):]
            out[name] = 'done' if ('f' in it or it.get('s', {}).get('S') == 'done') else 'open'
        return out

    def get_roots(self, cell):
        cell = ps.cell_key(cell)
        with self._lock:
            cached = self._roots.get(cell)
        if cached is not None:
            return cached
        rec = self.store.get_roots(cell)
        if rec is not None:
            with self._lock:
                self._roots[cell] = rec
        return rec

    def get_cell_done(self, cell):
        """The assembled cell summary from pieces/<cell>/done/cell.json, or None."""
        cell = ps.cell_key(cell)
        body = self.store.get_bytes(f'pieces/{cell}/done/cell.json')
        return None if body is None else json.loads(body)

    # ---- specs & leases inside one cell -----------------------------------
    def _known_specs(self, cell, consistent=True):
        """{pid: spec} for every root (from cached roots.json) and every published
        child (from open/*.json, fetched in one Query)."""
        cell = ps.cell_key(cell)
        roots = self.get_roots(cell)
        if roots is None:
            return {}
        specs = {r['pid']: r['spec'] for r in roots['roots']}
        pk = self._pk_cell(cell)
        items = self._query(pk, 'open/', consistent=consistent)
        with self._lock:
            cache = self._open_cache.setdefault(cell, {})
            for it in items:
                sk = it['sk']['S']
                if not sk.endswith('.json'):
                    continue
                pid = sk[len('open/'):-5]
                if pid not in cache:
                    rec = json.loads(bytes(it['b']['B']))
                    cache[pid] = rec['spec']
            specs.update(cache)     # also what this node published a moment ago
        return specs

    def _leases(self, cell, consistent=True):
        """{pid: lease_row} for all piece leases in cell (excluding __assemble__)."""
        pk = self._pk_cell(cell)
        out = {}
        for it in self._query(pk, 'lease/', consistent=consistent):
            pid = it['sk']['S'][len('lease/'):]
            if pid == ASSEMBLE_LEASE_PID:
                continue
            out[pid] = _lease_row(it)
        return out

    def _get_lease_row(self, cell, pid):
        pk = self._pk_cell(cell)
        _, r = self._ddb('get_item', True,
                         Key={'pk': {'S': pk}, 'sk': {'S': f'lease/{pid}'}},
                         ConsistentRead=True)
        it = r.get('Item')
        return _lease_row(it) if it else None

    # ---- this node's view of a cell ----------------------------------------
    # One scan reads every piece spec and every lease of a cell (a few read units).  A node
    # keeps the answer for about scan_s seconds and learns of its own claims, releases, seals
    # and children at once, so picking the next piece costs no read.  The view only chooses
    # candidates: every claim is a conditional write, so an old view costs a refused claim,
    # never a double claim.
    def scan(self, cell, force=False):
        cell = ps.cell_key(cell)
        now = self.mono()
        with self._lock:
            v = self._view.get(cell)
        if v is not None and not force:
            # A big cell costs many units to read, and every node reads it: spread the nodes out
            # so that all of them together stay near a quarter of the table's read units.
            read_budget = max(6.0, self.table_units * 0.24)
            every = max(self.scan_s, self._scan_cost.get(cell, 0.0) * self._fleet_nodes / read_budget)
            if now - v['at'] < every * (0.75 + 0.5 * self.rng.random()):
                self._bump('scans_skipped')
                return v
        used0 = self.budget.used['r'] if self.budget is not None else None
        # Leases first: a parent is sealed only after its children are published, so specs read
        # after the leases include the children of every parent the leases show as sealed.
        leases = self._leases(cell, consistent=False)
        specs = self._known_specs(cell, consistent=False)
        if used0 is not None:
            self._scan_cost[cell] = max(0.5, self.budget.used['r'] - used0)
        with self._lock:
            # What this node did a moment ago may be newer than what the table shows.
            for (c, pid) in self._mine:
                if c == cell and pid in specs:
                    row = leases.get(pid)
                    if row is None or (not row.get('sealed') and row['owner'] != self.owner):
                        leases[pid] = {'owner': self.owner, 'attempt': 0,
                                       'expires_ms': self.now_ms() + self.lease_ms,
                                       'nonce': None, 'sealed': False}
            v = {'at': now, 'specs': specs, 'leases': leases}
            self._view[cell] = v
        self._bump('scans')
        return v

    def _note(self, cell, pid, **row):
        """Update one lease row of the local view (a no-op until the cell has been scanned)."""
        if pid == ASSEMBLE_LEASE_PID:
            return
        with self._lock:
            v = self._view.get(cell)
            if v is None:
                return
            cur = v['leases'].get(pid) or {'owner': None, 'attempt': 0, 'expires_ms': 0,
                                           'nonce': None, 'sealed': False}
            cur.update(row)
            v['leases'][pid] = cur

    def _classify(self, cell, skip=()):
        """(fresh_open, expired, live, unsealed) pid lists from the local view."""
        with self._lock:
            v = self._view.get(cell)
            specs = dict(v['specs']) if v else {}
            leases = dict(v['leases']) if v else {}
            mine = {pid for (c, pid) in self._mine if c == cell}
        cut = self.now_ms() - self.skew_ms
        fresh_open, expired, live, unsealed = [], [], 0, 0
        for pid in specs:
            row = leases.get(pid)
            if row is not None and row['sealed']:
                continue
            unsealed += 1
            if (cell, pid) in skip:
                continue
            if pid in mine and not self._lapsed(row, cut):
                live += 1
            elif row is None:
                fresh_open.append(pid)
            elif row['expires_ms'] < cut:
                expired.append(pid)
            else:
                live += 1
        return fresh_open, expired, live, unsealed

    def _lapsed(self, row, cut):
        """True for a lease this queue holds that nobody has renewed for a whole lease length.
        A holder renews every third of a lease, so this only happens when a lease was won and then
        dropped on the floor (an error between winning and starting it).  Counting it as live would
        make a lone node wait for ever; the stale entry is forgotten and the piece can be claimed."""
        return row is not None and row['expires_ms'] + self.lease_ms < cut

    def cell_counts(self, cell, fresh=False, cached=False):
        """{'total', 'open', 'leased', 'expired', 'done'} for one seeded cell, from the local view
        (re-read when fresh=True or when the view is older than scan_s).  With cached=True the view is
        never re-read: the counts are what this node last saw, or None when it has not seen the cell."""
        cell = ps.cell_key(cell)
        if cached:
            with self._lock:
                v = self._view.get(cell)
            if v is None:
                return None
        else:
            v = self.scan(cell, force=fresh)
        cut = self.now_ms() - self.skew_ms
        c = {'total': len(v['specs']), 'open': 0, 'leased': 0, 'expired': 0, 'done': 0}
        with self._lock:
            leases = dict(v['leases'])
            mine = {pid for (cc, pid) in self._mine if cc == cell}
        for pid in v['specs']:
            row = leases.get(pid)
            if row is None:
                c['open'] += 1
            elif row['sealed']:
                c['done'] += 1
            elif (pid in mine and not self._lapsed(row, cut)) or row['expires_ms'] >= cut:
                c['leased'] += 1
            else:
                c['expired'] += 1
        return c

    def _try_claim_raw(self, cell, pid, spec, *, lease_ms=None):
        """Conditional update_item on lease/<pid>.  Returns (PieceLease|None, reason)."""
        pk = self._pk_cell(cell)
        now, mono = self.now_ms(), self.mono()
        dur = self.lease_ms if lease_ms is None else int(lease_ms)
        exp = now + dur
        nonce = '%016x' % self.rng.getrandbits(64)
        kw = {
            'Key': {'pk': {'S': pk}, 'sk': {'S': f'lease/{pid}'}},
            'UpdateExpression': 'SET #o = :o, #a = if_not_exists(#a, :z) + :one, '
                                '#x = :x, #n = :n',
            'ConditionExpression': 'attribute_not_exists(#a) OR '
                                   '(#x < :cut AND attribute_not_exists(#f))',
            'ExpressionAttributeNames': {'#o': 'o', '#a': 'a', '#x': 'x', '#n': 'n', '#f': 'f'},
            'ExpressionAttributeValues': {
                ':o': {'S': self.owner}, ':z': {'N': '0'}, ':one': {'N': '1'},
                ':x': {'N': str(exp)}, ':n': {'S': nonce},
                ':cut': {'N': str(now - self.skew_ms)},
            },
            'ReturnValues': 'ALL_NEW',
        }
        attempt = None
        maybe_landed = False
        for _ in range(self.store.retries):
            st, r = self._ddb('update_item', False, **kw)
            if st == 'exists':
                if maybe_landed or _sdk_retried(r):
                    row = self._get_lease_row(cell, pid)
                    if row and row['owner'] == self.owner and row['nonce'] == nonce:
                        attempt = row['attempt']
                        break
                self._bump('pieces_claim_lost')
                return None, 'held'
            if st == 'ok':
                attempt = _num((r.get('Attributes') or {}).get('a'))
                break
            maybe_landed = True
            row = self._get_lease_row(cell, pid)
            if row and row['owner'] == self.owner and row['nonce'] == nonce:
                attempt = row['attempt']
                break
            self.store._sleep(0)
        if attempt is None:
            raise S3Transient(f'claim {cell}/{pid}: no answer after {self.store.retries} tries')
        lease = PieceLease(cell, pid, spec, self.owner, attempt, nonce, exp, now, mono)
        if pid != ASSEMBLE_LEASE_PID:
            with self._lock:
                self._mine.add((cell, pid))
            self._note(cell, pid, owner=self.owner, attempt=attempt, expires_ms=exp, sealed=False)
        return lease, ('takeover' if attempt > 1 else 'won')

    def _piece_is_known(self, cell, pid):
        """True if pid is a root in roots.json or exists in open/ (cached view first)."""
        with self._lock:
            v = self._view.get(cell)
            if v is not None and pid in v['specs']:
                return True
            if pid in self._open_cache.get(cell, {}):
                return True
        roots = self.get_roots(cell)
        if roots is not None and any(r['pid'] == pid for r in roots['roots']):
            return True
        pk = self._pk_cell(cell)
        _, r = self._ddb('get_item', True,
                         Key={'pk': {'S': pk}, 'sk': {'S': f'open/{pid}.json'}},
                         ConsistentRead=True)
        return 'Item' in r

    def try_claim_piece(self, cell, pid, spec=None):
        """Try to claim one piece.  Heals crashed post-commit children/seal on
        takeover.  Returns (PieceLease|None, 'won'|'takeover'|'held'|'healed'|'missing')."""
        cell = ps.cell_key(cell)
        self._guard('claim')
        if spec is None:
            spec = self.scan(cell)['specs'].get(pid)
            if spec is None:
                return None, 'missing'
        elif not self._piece_is_known(cell, pid):
            return None, 'missing'
        lease, why = self._try_claim_raw(cell, pid, spec)
        if lease is None:
            # Somebody holds it; do not offer it again until the view is re-read.
            self._note(cell, pid, owner='?', expires_ms=self.now_ms() + self.lease_ms)
            return None, why
        # A takeover may land on a piece whose out record already committed
        # before the previous owner crashed while publishing children or sealing.
        if lease.attempt > 1:
            try:
                existing = self.store.get_out(cell, pid)
                if existing is not None:
                    self._heal_existing_out(cell, pid, existing)
                    self._seal(cell, pid)
                    self._bump('pieces_healed')
                    return None, 'healed'
            except BaseException:
                # Won but never handed on: nobody would renew or release it.  Forget it here so
                # this node does not wait for a lease it cannot use; it lapses on its own.
                with self._lock:
                    self._mine.discard((cell, pid))
                self._note(cell, pid, owner='?', expires_ms=0)
                raise
            self._bump('pieces_stolen')
        self._bump('pieces_claimed')
        return lease, why

    def open_pieces(self, cells, skip=()):
        """How many pieces of `cells` are free to claim right now, from the local view (no read
        unless the view is older than the scan interval)."""
        skip, n = set(skip), 0
        for raw in cells:
            cell = ps.cell_key(raw)
            if self.get_roots(cell) is None:
                continue
            self.scan(cell)
            fresh_open, expired, _, _ = self._classify(cell, skip)
            n += len(fresh_open) + len(expired)
        return n

    def claim_next(self, cells, *, max_claims=1, skip=(), on_claim=None):
        """Claim up to `max_claims` open/expired pieces across `cells` (in order), never one in
        `skip` ((cell, pid) pairs this node has given up on).  Returns (leases, stats), stats =
        {'open_left': claimable pieces not claimed, 'live_leased': pieces somebody holds,
        'unsealed': pieces without a seal, 'ready_to_assemble': [cell]}.
        `on_claim(lease)` is called the moment a lease is won, so the caller can start renewing it
        before anything slower happens.  A transient error after at least one lease was won ends
        the call with what it has; with none won it is raised (S3Transient, DynamoPermanent,
        ClockSkew)."""
        self._guard('claim')
        max_claims = max(1, int(max_claims))
        skip = set(skip)
        claimed, ready_to_assemble = [], []
        open_left = live_leased = unsealed_all = 0
        for raw_cell in cells:
            cell = ps.cell_key(raw_cell)
            if self.get_roots(cell) is None:
                continue
            reread = False
            for pass_no in range(2):
                self.scan(cell, force=(pass_no == 1 and reread))
                fresh_open, expired, live, unsealed = self._classify(cell, skip)
                cand = []
                for group in (fresh_open, expired):
                    if group:
                        k = self.rng.randrange(len(group))
                        cand += group[k:] + group[:k]
                if not cand:
                    if unsealed == 0 and self._view[cell]['specs']:
                        ready_to_assemble.append(cell)
                    live_leased += live
                    unsealed_all += unsealed
                    break
                specs = self._view[cell]['specs']
                lost = tried = 0
                healed = False
                if self._io_pool is not None and max_claims - len(claimed) > 1 and len(cand) > 1:
                    idx = 0
                    while idx < len(cand) and len(claimed) < max_claims and lost < _LOSSES_BEFORE_RESCAN:
                        batch_n = min(max_claims - len(claimed), len(cand) - idx, self.io_workers)
                        batch = cand[idx:idx + batch_n]
                        idx += batch_n
                        tried += len(batch)
                        self._guard('claim', count_unknown=False)
                        futs = [self._io_pool.submit(self.try_claim_piece, cell, pid, specs[pid])
                                for pid in batch]
                        perm_exc = trans_exc = None
                        for fut in futs:
                            try:
                                lease, why = fut.result()
                            except DynamoPermanent as exc:
                                perm_exc = perm_exc or exc
                                continue
                            except (S3Transient, wl.ClockSkew) as exc:
                                trans_exc = trans_exc or exc
                                continue
                            if lease is not None:
                                claimed.append(lease)
                                if on_claim is not None:
                                    on_claim(lease)
                                lost = 0
                            elif why == 'held':
                                lost += 1
                            elif why == 'healed':
                                healed = True
                        if perm_exc is not None:
                            raise perm_exc
                        if trans_exc is not None:
                            if not claimed:
                                raise trans_exc
                            self._bump('claims_cut_short')
                            return claimed, {'open_left': open_left, 'live_leased': live_leased,
                                             'unsealed': unsealed_all,
                                             'ready_to_assemble': ready_to_assemble}
                else:
                    for pid in cand:
                        if len(claimed) >= max_claims:
                            break
                        tried += 1
                        try:
                            self._guard('claim', count_unknown=False)
                            lease, why = self.try_claim_piece(cell, pid, specs[pid])
                        except DynamoPermanent:
                            raise
                        except (S3Transient, wl.ClockSkew):
                            if not claimed:
                                raise
                            self._bump('claims_cut_short')
                            return claimed, {'open_left': open_left, 'live_leased': live_leased,
                                             'unsealed': unsealed_all, 'ready_to_assemble': ready_to_assemble}
                        if lease is not None:
                            claimed.append(lease)
                            if on_claim is not None:
                                on_claim(lease)
                            lost = 0
                        elif why == 'held':
                            lost += 1
                            if lost >= _LOSSES_BEFORE_RESCAN:
                                break
                        elif why == 'healed':
                            healed = True            # its children are new work: look again
                if len(claimed) >= max_claims or (lost < _LOSSES_BEFORE_RESCAN and not healed):
                    open_left += max(0, len(cand) - tried)
                    live_leased += live
                    unsealed_all += unsealed
                    break
                # Three claims in a row lost: the view is old, read again.  A healed piece
                # published children: they are already in the view, look again without a read.
                reread = lost >= _LOSSES_BEFORE_RESCAN
            if len(claimed) >= max_claims:
                break
        return claimed, {'open_left': open_left, 'live_leased': live_leased,
                         'unsealed': unsealed_all, 'ready_to_assemble': ready_to_assemble}

    # ---- lease renew / release / trust ------------------------------------
    def _lease_update(self, lease, set_expr, expr_values, require_live=False):
        pk = self._pk_cell(lease.cell)
        vals = {':o': {'S': lease.owner}, ':a': {'N': str(lease.attempt)}}
        vals.update(expr_values)
        cond = '#o = :o AND #a = :a AND attribute_not_exists(#f)'
        if require_live:
            cond += ' AND #x > :zero'
            vals[':zero'] = {'N': '0'}
        with self._urgent():
            st, _ = self._ddb(
                'update_item', True,
                Key={'pk': {'S': pk}, 'sk': {'S': f'lease/{lease.pid}'}},
                UpdateExpression=set_expr,
                ConditionExpression=cond,
                ExpressionAttributeNames={'#o': 'o', '#a': 'a', '#x': 'x', '#f': 'f'},
                ExpressionAttributeValues=vals,
            )
        return st == 'ok'

    def _age_ms(self, lease):
        return max((self.mono() - lease.confirmed_mono) * 1000,
                   self.now_ms() - lease.confirmed_ms)

    def due(self, lease):
        return self._age_ms(lease) >= self.lease_ms / 3

    def trusted(self, lease):
        if self._skew_wl.skew_limit_s is not None:
            try:
                st = self._skew_wl._fresh_state(wait=False)
            except (S3Transient, DynamoPermanent):
                st = self._skew_wl.skew_state()
            self._sync_skew_counters()
            if st['status'] == 'skewed':
                return False
        return (not lease.lost and not lease.skewed
                and self._age_ms(lease) < self.lease_ms * 2 / 3)

    def renew(self, lease):
        with self._urgent():
            return self._renew(lease)

    def _renew(self, lease):
        if lease.lost:
            return False       # somebody else holds it now: asking again only costs a refused write
        if self._skew_wl.skew_limit_s is not None:
            st = self._skew_wl._fresh_state()
            self._sync_skew_counters()
            if st['status'] == 'skewed':
                self._skew_wl._bump('skew_refusals')
                self._sync_skew_counters()
                lease.skewed = True
                return False
            if st['status'] == 'unknown':
                self._skew_wl._bump('skew_unknown')
                self._sync_skew_counters()
        now, mono = self.now_ms(), self.mono()
        exp = now + self.lease_ms
        if self._lease_update(lease, 'SET #x = :x', {':x': {'N': str(exp)}}, require_live=True):
            lease.expires_ms, lease.confirmed_ms, lease.confirmed_mono = exp, now, mono
            self._bump('leases_renewed')
            return True
        lease.lost = True
        with self._lock:
            self._mine.discard((lease.cell, lease.pid))
        self._bump('leases_lost')
        return False

    def release(self, lease):
        """Give a piece lease back immediately (expiry 0), e.g. on clean drain."""
        with self._lock:
            self._mine.discard((lease.cell, lease.pid))
        if lease.lost:
            return False
        self._note(lease.cell, lease.pid, expires_ms=0)
        ok = self._lease_update(lease, 'SET #x = :x', {':x': {'N': '0'}})
        if ok:
            lease.expires_ms = 0
            lease.lost = True       # given back: a lease keeper must not renew it again
            self._bump('leases_released')
            return True
        lease.lost = True
        return False

    def _seal(self, cell, pid):
        pk = self._pk_cell(cell)
        try:
            st, _ = self._ddb(
                'update_item', True,
                Key={'pk': {'S': pk}, 'sk': {'S': f'lease/{pid}'}},
                UpdateExpression='SET #f = :t',
                ConditionExpression='attribute_exists(#a)',
                ExpressionAttributeNames={'#a': 'a', '#f': 'f'},
                ExpressionAttributeValues={':t': {'N': str(self.now_ms())}},
            )
            if st == 'ok':
                self._bump('leases_sealed')
                with self._lock:
                    self._mine.discard((cell, pid))
                self._note(cell, pid, sealed=True)
        except DynamoPermanent:
            raise
        except S3Transient:
            # The out record is the truth and a later takeover seals the lease.  Until then this
            # node must not count the piece as its own live work: show it as free to claim again
            # (the claim waits for the lease to run out) instead of live for ever.
            self._bump('seals_failed')
            with self._lock:
                self._mine.discard((cell, pid))
            self._note(cell, pid, expires_ms=0)

    # ---- publishing children & committing piece outcomes ------------------
    def _publish_children(self, cell, parent_pid, children, serial=False):
        """Write open/<child_pid>.json for every child spec (idempotent).

        Set serial=True when called from inside an _io_pool task (e.g. healing
        inside try_claim_piece) to avoid self-deadlocking the pool."""
        cell = ps.cell_key(cell)
        specs = [entry['spec'] if isinstance(entry, dict) and 'spec' in entry else entry
                 for entry in children]
        if not serial and self._io_pool is not None and len(specs) > 1:
            futs = [(spec, self._io_pool.submit(self.store.publish_open, cell, spec,
                                                parent=parent_pid))
                    for spec in specs]
            published = [(spec, fut.result()) for spec, fut in futs]
            with self._lock:
                cache = self._open_cache.setdefault(cell, {})
                v = self._view.get(cell)
                for spec, cpid in published:
                    cache[cpid] = spec
                    if v is not None:
                        v['specs'][cpid] = spec
            self._bump('children_published', len(published))
            return
        for spec in specs:
            cpid = self.store.publish_open(cell, spec, parent=parent_pid)
            with self._lock:
                self._open_cache.setdefault(cell, {})[cpid] = spec
                v = self._view.get(cell)
                if v is not None:
                    v['specs'][cpid] = spec
            self._bump('children_published')

    def _build_data_entries(self, cell, pid, attempt, q_gz, surv_gz, *, force_spill=False):
        """(version, data_entries).  Keeps both files inside the record (v2, one item) when
        together they are at most `spill_bytes`; above that, files bigger than KEEP_INLINE_BYTES
        go to S3 through the in-process boto3 store and the record holds pointers (v3).  A write
        unit is 1 KB, so a small record is the cheap one.  Without an S3 store the record always
        holds its files (v2); the worker refuses to start without one."""
        files = [('q.txt.gz', q_gz), ('surv.jsonl.gz', surv_gz)]
        total = len(q_gz) + len(surv_gz)
        if self.blob_store is None or (not force_spill and total <= self.spill_bytes):
            # Without an S3 store everything stays in the one record; one that does not fit in
            # an item is then refused (PieceTooBig) by commit_piece.
            entries = [ps.inline_entry(name, raw) for name, raw in files]
            self._bump('blobs_inline', len(entries))
            return ps.INLINE_VERSION, entries
        entries, spilled = [], 0
        list_tag = f'cell.{cell}'
        for name, raw in files:
            if len(raw) > KEEP_INLINE_BYTES:
                try:
                    ptr = self.blob_store.upload(list_tag, f'{pid}.{name}', attempt, self.owner,
                                                 raw, 'application/gzip')
                except ResultTooLarge as e:
                    self._bump('pieces_refused')
                    raise PieceTooBig(str(e)) from e
                entries.append(ps.pointer_entry(name, raw, ptr))
                spilled += 1
                self._bump('blobs_spilled')
            else:
                entries.append(ps.inline_entry(name, raw))
                self._bump('blobs_inline')
        if not spilled:
            return ps.INLINE_VERSION, entries      # a v3 record needs at least one pointer
        return ps.SPILL_VERSION, entries

    def _heal_existing_out(self, cell, root_pid, root_rec):
        """Publish missing leaf open/ children for an already-committed out record.

        When direct fan-out crashes after writing intermediate split out/<pid>
        records, recurse into those splits instead of republishing them to open/."""
        seen = {root_pid}
        pending = [(root_pid, list(root_rec.get('children') or []))]
        while pending:
            parent_pid, children = pending.pop(0)
            to_publish = []
            for ch in children:
                spec = ch['spec'] if isinstance(ch, dict) and 'spec' in ch else ch
                cpid = ps.pid_of(spec)
                if cpid in seen:
                    continue
                seen.add(cpid)
                child_out = self.store.get_out(cell, cpid)
                if child_out is not None:
                    pending.append((cpid, list(child_out.get('children') or [])))
                else:
                    to_publish.append(ch)
            if to_publish:
                self._publish_children(cell, parent_pid, to_publish, serial=True)

    def commit_piece(self, lease, *, kind, identity, split_depth, children=(),
                     q_bytes=b'', surv_jsonl_bytes=b'', cursor=None,
                     Q_count=0, survivors=0, nodes=0, fanout_splits=(),
                     elapsed=None, stats=None, research_counters=None):
        """Commit a piece outcome (done / partial / split), publish all children
        of the winning record to open/, and seal lease/<pid> only afterwards.

        Refuses (PieceRefused, nothing written) a piece whose Q or survivor lines do not number
        what it reported (CountMismatch) or whose data a reader could not unpack (PieceTooBig):
        the out record is write-once, so a wrong one could never be replaced.

        Returns ('committed' | 'exists', winning_rec)."""
        cell, pid = lease.cell, lease.pid
        attempt_hex = f'{lease.attempt:012x}'[-12:]
        if kind == 'split':
            rec = ps.make_out(
                'split', lease.spec, cell, attempt_hex, identity,
                split_depth=split_depth, children=list(children),
                nodes=int(nodes), host=self.owner, version=ps.RECORD_VERSION,
            )
            outcome, winning = self.store.commit_out(cell, rec)
        else:
            q_gz = _gz(q_bytes or b'')
            surv_gz = _gz(surv_jsonl_bytes or b'')
            try:
                q_n = ps.count_lines(q_gz, 'q.txt.gz')
                s_n = ps.count_lines(surv_gz, 'surv.jsonl.gz')
            except ValueError as e:
                self._bump('pieces_refused')
                raise PieceTooBig(f'{cell}/{pid}: {e}') from e
            if q_n != int(Q_count) or s_n != int(survivors):
                self._bump('pieces_refused')
                raise CountMismatch(f'{cell}/{pid}: the piece reported Q_count={Q_count} and '
                                    f'survivors={survivors} but handed over {q_n} Q line(s) and '
                                    f'{s_n} survivor line(s)')
            ver, data = self._build_data_entries(cell, pid, lease.attempt, q_gz, surv_gz)
            rec = ps.make_out(
                kind, lease.spec, cell, attempt_hex, identity,
                split_depth=split_depth, children=list(children),
                data=data, cursor=cursor, Q_count=int(Q_count),
                survivors=int(survivors), nodes=int(nodes),
                host=self.owner, version=ver,
                elapsed=elapsed, stats=stats, research_counters=research_counters,
            )
            try:
                outcome, winning = self.store.commit_out(cell, rec)
            except ItemTooLarge as exc:
                if self.blob_store is None:
                    self._bump('pieces_refused')
                    raise PieceTooBig(f'{cell}/{pid}: {exc}; there is no S3 store to spill to') from exc
                ver, data = self._build_data_entries(cell, pid, lease.attempt, q_gz, surv_gz,
                                                     force_spill=True)
                rec = ps.make_out(
                    kind, lease.spec, cell, attempt_hex, identity,
                    split_depth=split_depth, children=list(children),
                    data=data, cursor=cursor, Q_count=int(Q_count),
                    survivors=int(survivors), nodes=int(nodes),
                    host=self.owner, version=ver,
                    elapsed=elapsed, stats=stats, research_counters=research_counters,
                )
                outcome, winning = self.store.commit_out(cell, rec)
        if outcome == 'committed':
            self._bump(f'pieces_committed_{kind}')
        else:
            self._bump('pieces_already_committed')
        # Always publish the WINNER's children before sealing!
        # Direct fan-out: write intermediate split out/<pid> records only AFTER
        # the parent won (no orphans), publish only the final leaf open/ items,
        # and seal the parent last. Audit and walk() see identical split records.
        winning_children = list(winning.get('children') or [])
        if outcome == 'committed' and kind == 'partial' and fanout_splits and winning_children:
            known_pids = {ps.pid_of(c['spec'] if isinstance(c, dict) and 'spec' in c else c)
                          for c in winning_children}
            split_pids = set()
            all_children = list(winning_children)
            for s_spec, halves in fanout_splits:
                spid = ps.pid_of(s_spec)
                if spid not in known_pids or spid in split_pids or not halves:
                    continue
                s_rec = ps.make_out(
                    'split', s_spec, cell, '000000000000', identity,
                    split_depth=split_depth, children=list(halves),
                    nodes=0, host=self.owner, version=ps.RECORD_VERSION,
                )
                s_out, s_win = self.store.commit_out(cell, s_rec)
                if s_out == 'committed':
                    self._bump('pieces_committed_split')
                split_pids.add(spid)
                for h in (s_win.get('children') or []):
                    h_spec = h['spec'] if isinstance(h, dict) and 'spec' in h else h
                    known_pids.add(ps.pid_of(h_spec))
                    all_children.append(h)
            leaves = [c for c in all_children
                      if ps.pid_of(c['spec'] if isinstance(c, dict) and 'spec' in c else c)
                      not in split_pids]
            if leaves:
                self._publish_children(cell, pid, leaves)
        elif winning_children:
            if outcome == 'exists':
                # Another owner already committed; recurse past any direct fan-out
                # splits instead of republishing already-split children to open/.
                self._heal_existing_out(cell, pid, winning)
            else:
                self._publish_children(cell, pid, winning_children)
        self._seal(cell, pid)
        return outcome, winning

    # ---- fast list_out and proof-grade assembly ---------------------------
    def list_out_fast(self, cell):
        """{pid: out_rec} for every out record of `cell` in ONE paginated Query."""
        cell = ps.cell_key(cell)
        pk = self._pk_cell(cell)
        out = {}
        for it in self._query(pk, 'out/'):
            sk = it['sk']['S']
            if not sk.endswith('.json') or '/' in sk[len('out/'):]:
                raise ValueError(f'unexpected out key {sk!r} in cell {cell}')
            pid = sk[len('out/'):-5]
            out[pid] = json.loads(bytes(it['b']['B']))
        return out

    def try_assemble(self, cell, on_claim=None):
        """Try to assemble a cell whose pieces appear done.

        Returns (status, info):
          'already_done'  done/cell.json already exists (info = summary dict)
          'busy'          another node holds the assembly lease or pieces are open
          'repaired'      walk() found unpublished missing children and published them
          'invalid'       walk() found invalid/duplicate/orphan records (info = Coverage)
          'ready'         walk().complete is True and this node holds lease/__assemble__
                          (info = {'lease', 'roots', 'outs', 'cov'})
        """
        cell = ps.cell_key(cell)
        done_rec = self.get_cell_done(cell)
        if done_rec is not None:
            self._mark_run_cell_done(cell)
            return 'already_done', done_rec
        self._guard('assemble')
        asm_lease, why = self._try_claim_raw(cell, ASSEMBLE_LEASE_PID, None)
        if asm_lease is None:
            return 'busy', {'why': why}
        if on_claim is not None:
            on_claim(asm_lease)     # handed on at once, so its renewals do not wait for the listing
        try:
            done_rec = self.get_cell_done(cell)
            if done_rec is not None:
                self._seal(cell, ASSEMBLE_LEASE_PID)
                self._mark_run_cell_done(cell)
                return 'already_done', done_rec
            roots = self.get_roots(cell)
            if roots is None:
                self.release(asm_lease)
                return 'busy', {'why': 'no_roots'}
            outs = self.list_out_fast(cell)
            cov = ps.walk(roots, outs)
            if cov.invalid or cov.duplicates or cov.orphans:
                self.release(asm_lease)
                return 'invalid', cov
            if cov.missing:
                # Repair: ensure every missing reachable piece is published to open/
                # (roots live in roots.json; children live in their parent's out record).
                spec_by_pid = {r['pid']: r['spec'] for r in roots['roots']}
                parent_of = {}
                for pid, rec in outs.items():
                    for c in rec.get('children') or []:
                        spec_by_pid[c['pid']] = c['spec']
                        parent_of[c['pid']] = pid
                known = self._known_specs(cell)
                repaired = 0
                for mpid in cov.missing:
                    if mpid not in known and mpid in spec_by_pid:
                        self.store.publish_open(cell, spec_by_pid[mpid], parent=parent_of.get(mpid))
                        with self._lock:
                            self._open_cache.setdefault(cell, {})[mpid] = spec_by_pid[mpid]
                        repaired += 1
                if repaired:
                    self._bump('cells_repaired')
                self.release(asm_lease)
                return ('repaired' if repaired else 'busy'), {'missing': cov.missing, 'repaired': repaired}
            if not cov.complete:
                self.release(asm_lease)
                return 'busy', {'why': 'incomplete'}
            return 'ready', {'lease': asm_lease, 'roots': roots, 'outs': outs, 'cov': cov}
        except Exception:
            try:
                self.release(asm_lease)
            except Exception:
                pass
            raise

    def assemble_data(self, cell, cov, outs, keep=None):
        """Download/unpack and verify all Q lines and survivors across every
        reachable done/partial piece in `cov`.  Returns
        {'q_lines': [...], 'survivors': [...], 'nodes_total': int, 'leaves': int, 'splits': int},
        and 'research_counters' when a piece carries them: their sums, with `pieces_counted` of
        `pieces_searched` pieces (fewer means the sums fall short).

        Every piece's file must hold exactly the number of lines its record reports, and the
        cell's totals must be the sums of its pieces: a piece that fails either check raises
        AssemblyError and nothing is returned, so a cell is never finished on short data.
        `keep()` is called before each piece is read, to renew the assembly lease; it raises
        LeaseLost (or anything else) to stop."""
        cell = ps.cell_key(cell)
        q_lines, q_seen = [], set()
        survivors = []
        nodes_total = q_expected = s_expected = 0
        elapsed_total = 0.0
        stats_total = {k: 0 for k in ps.STAT_KEYS}
        counted, searched = [], 0
        pids = sorted(set(cov.leaves) | set(cov.splits))
        for pid in pids:
            rec = outs[pid]
            nodes_total += int(rec.get('nodes', 0))
            if isinstance(rec.get('elapsed'), (int, float)) and not isinstance(rec.get('elapsed'), bool):
                elapsed_total += float(rec['elapsed'])
            rec_stats = rec.get('stats')
            if isinstance(rec_stats, dict):
                for sk in ps.STAT_KEYS:
                    stats_total[sk] += int(rec_stats.get(sk, 0))
            if rec['kind'] == 'split':
                continue
            searched += 1
            if isinstance(rec.get('research_counters'), dict):
                counted.append(rec['research_counters'])
            if keep is not None:
                keep()
            by_name = {d['name']: d for d in rec.get('data') or []}
            q_raw = self.store.get_data(cell, by_name['q.txt.gz'], blob_store=self.blob_store)
            q_text = ps.gunzip(q_raw).decode('utf-8')
            q_here = [ln for ln in q_text.splitlines() if ln.strip()]
            s_raw = self.store.get_data(cell, by_name['surv.jsonl.gz'], blob_store=self.blob_store)
            s_text = ps.gunzip(s_raw).decode('utf-8')
            s_here = [ln for ln in s_text.splitlines() if ln.strip()]
            if len(q_here) != int(rec['Q_count']) or len(s_here) != int(rec['survivors']):
                raise AssemblyError(f'cell {cell} piece {pid}: its record reports Q_count='
                                    f'{rec["Q_count"]} survivors={rec["survivors"]} but its files '
                                    f'hold {len(q_here)} and {len(s_here)} line(s)')
            q_expected += int(rec['Q_count'])
            s_expected += int(rec['survivors'])
            for ln in q_here:
                if ln in q_seen:
                    raise AssemblyError(f'cell {cell}: duplicate Q line across pieces: {ln[:80]!r}')
                q_seen.add(ln)
                q_lines.append(ln)
            survivors.extend(json.loads(ln) for ln in s_here)
        if len(q_lines) != q_expected or len(survivors) != s_expected:
            raise AssemblyError(f'cell {cell}: {len(q_lines)} Q line(s) and {len(survivors)} '
                                f'survivor(s) collected, the pieces report {q_expected} and {s_expected}')
        return {
            'q_lines': q_lines,
            'survivors': survivors,
            'nodes_total': nodes_total,
            'elapsed': round(elapsed_total, 3),
            'stats': stats_total,
            'leaves': len(cov.leaves),
            'splits': len(cov.splits),
            **({'research_counters': {**ps.sum_counters(counted), 'pieces_counted': len(counted),
                                      'pieces_searched': searched}} if counted else {}),
        }

    def finish_assemble(self, cell, asm_lease, summary):
        """Record pieces/<cell>/done/cell.json (write-once), seal the assembly
        lease, and mark cell/<cell> done in _run.  The caller has already written the results
        row: done/cell.json is what says "this cell is finished", so it comes last.  If it
        cannot be written this raises (S3Transient) and the cell stays open."""
        cell = ps.cell_key(cell)
        body = json.dumps(summary, sort_keys=True).encode('utf-8')
        name = f'pieces/{cell}/done/cell.json'
        for i in range(self.store.retries):
            r = self.store.put_if_absent(name, body)
            if r in ('written', 'exists'):
                break
            if i + 1 < self.store.retries:
                self.store._sleep(i)
        else:
            raise S3Transient(f'{name}: could not be written after {self.store.retries} tries')
        self._seal(cell, ASSEMBLE_LEASE_PID)
        self._mark_run_cell_done(cell)
        self._bump('cells_assembled')

    def _mark_run_cell_done(self, cell):
        now = self.now_ms()
        try:
            self._ddb(
                'update_item', True,
                Key={'pk': {'S': self._pk_run()}, 'sk': {'S': f'cell/{cell}'}},
                UpdateExpression='SET #s = :s, #f = :t, #u = :t',
                ConditionExpression='attribute_not_exists(#f)',
                ExpressionAttributeNames={'#s': 's', '#f': 'f', '#u': 'u'},
                ExpressionAttributeValues={':s': {'S': 'done'}, ':t': {'N': str(now)}},
            )
        except DynamoPermanent:
            raise
        except S3Transient:
            pass
