#!/usr/bin/env python3
"""Two piece tables behind one client: twice the free table units for one queue.

Why: the always-free DynamoDB table gives 25 read and 25 write units a second per
region, and the piece queue paces itself to a share of them (docs/PIECE_QUEUE.md).
A second always-free table in another region gives another 25.  SplitClient sends
each item to one of the two tables, so a queue can use both.

How it picks: an item's table depends only on its key, `crc32(pk, sk) & 1`.  So the
same item is always read, written and conditionally updated in the same table (every
conditional write stays atomic: it is still one item in one table).  Items of one
piece (its lease, out record, open spec) do not have to share a table.

A query names a pk and an sk prefix; the items under it can sit in either table, so
a query asks both and returns the merged items.  It pages each table to the end
inside the call, so the caller never sees a half answer: if either table fails, the
whole query raises.  A caller may not pass Limit or ExclusiveStartKey.

A run's records must all be written with the same setting.  Turn the split on or off
only for a run id that has no records yet; a run id that started in one table is not
found in the other.  Test runs get a fresh id per job, so a job's setting is fixed.

Off by default: nothing here is used unless the job sets
PISOT_TEST_PIECE_QUEUE_TABLE2=1 (docs/JOBS.md).
"""
import concurrent.futures
import contextlib
import threading
import zlib

SECOND_TABLE = 'pisot-pieces-2'
SECOND_REGION = 'us-east-2'


def side_of(pk, sk):
    """0 or 1: the table an item lives in.  Stable across processes and machines."""
    return zlib.crc32(f'{pk}\x00{sk}'.encode()) & 1


def _key_of(kw):
    src = kw.get('Key') or kw.get('Item')
    if not src or 'pk' not in src or 'sk' not in src:
        raise ValueError('a split call needs Key or Item with pk and sk')
    return src['pk']['S'], src['sk']['S']


class SplitClient:
    """The DynamoDB client surface the queue and the store use (put_item, get_item,
    update_item, delete_item, query), over two clients.  Anything else goes to the
    first client (exceptions, meta)."""

    _KEYED = ('put_item', 'get_item', 'update_item', 'delete_item')

    def __init__(self, clients, tables, parallel_query=False):
        if len(clients) != 2 or len(tables) != 2:
            raise ValueError('a split needs exactly two clients and two table names')
        self._c = list(clients)
        self._t = list(tables)
        self._lock = threading.Lock()
        self.calls = [0, 0]                 # calls sent to each table (diagnostics)
        self._parallel_query = bool(parallel_query)
        self._qpool = (concurrent.futures.ThreadPoolExecutor(max_workers=2)
                       if self._parallel_query else None)

    def close(self):
        if self._qpool is not None:
            self._qpool.shutdown(wait=True)
            self._qpool = None

    def _query_side(self, side, kw, urgent=False):
        items, start = [], None
        cm = (self._c[side].urgent()
              if urgent and hasattr(self._c[side], 'urgent')
              else contextlib.nullcontext())
        with cm:
            while True:
                r = self._send(side, 'query', dict(kw, **({'ExclusiveStartKey': start} if start else {})))
                items.extend(r.get('Items', []))
                start = r.get('LastEvaluatedKey')
                if not start:
                    return items

    def _send(self, side, op, kw):
        with self._lock:
            self.calls[side] += 1
        return getattr(self._c[side], op)(**dict(kw, TableName=self._t[side]))

    def _keyed(self, op):
        def call(**kw):
            return self._send(side_of(*_key_of(kw)), op, kw)
        return call

    def query(self, **kw):
        if 'Limit' in kw or 'ExclusiveStartKey' in kw:
            raise ValueError('a split query reads each table to the end: no Limit or ExclusiveStartKey')
        if self._qpool is not None:
            urgent = any(getattr(getattr(c, '_local', None), 'urgent', 0) > 0 for c in self._c)
            f0 = self._qpool.submit(self._query_side, 0, kw, urgent)
            f1 = self._qpool.submit(self._query_side, 1, kw, urgent)
            items = f0.result() + f1.result()
            return {'Items': items, 'Count': len(items)}
        items = self._query_side(0, kw) + self._query_side(1, kw)
        return {'Items': items, 'Count': len(items)}

    def __getattr__(self, name):
        if name in self._KEYED:
            return self._keyed(name)
        return getattr(self._c[0], name)


class MultiBudget:
    """BudgetedClient surface (piece_queue_dynamo.BudgetedClient) over one budget per
    table: each table has its own unit rate, so a busy table cannot spend the other's."""

    def __init__(self, budgets):
        self._b = list(budgets)

    @property
    def tables(self):
        return list(self._b)

    @contextlib.contextmanager
    def urgent(self):
        with contextlib.ExitStack() as st:
            for b in self._b:
                st.enter_context(b.urgent())
            yield

    def set_rates(self, read_units_s, write_units_s):
        for b in self._b:
            b.set_rates(read_units_s, write_units_s)

    @property
    def rate(self):
        return {k: sum(b.rate[k] for b in self._b) for k in ('r', 'w')}

    @property
    def used(self):
        return {k: sum(b.used[k] for b in self._b) for k in ('r', 'w')}

    @property
    def calls(self):
        return sum(b.calls for b in self._b)

    @property
    def waited_s(self):
        return sum(b.waited_s for b in self._b)

    def snapshot_delta(self):
        snaps = [b.snapshot_delta() for b in self._b]
        return {
            'r': sum(s['r'] for s in snaps),
            'w': sum(s['w'] for s in snaps),
            'waited_r': sum(s['waited_r'] for s in snaps),
            'waited_w': sum(s['waited_w'] for s in snaps),
            'waited_s': sum(s['waited_s'] for s in snaps),
            'rate_r': sum(s['rate_r'] for s in snaps),
            'rate_w': sum(s['rate_w'] for s in snaps),
        }
