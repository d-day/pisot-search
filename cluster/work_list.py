#!/usr/bin/env python3
"""WorkList: a shared list of independent items, kept in the DynamoDB table of
piece_store_dynamo.py.  Many nodes (and many workers per node) take items from
it; each item has a lease while someone works on it, and one write-once result.

A PROTOTYPE.  Nothing in the job runner or the workers uses it yet.  The design
and its open questions are in docs/SHARED_WORK_LIST.md; read that first.

Records of a list `<L>` (all under the partition `[<namespace>/]pieces/wl.<L>`,
so the piece store's own put_if_absent, get_bytes, list_names and namespace
rules apply unchanged):

  sk = item/<id>    write-once  b = {"id", "payload"}          (put_if_absent)
  sk = lease/<id>   updated     o owner, a attempt, x expiry (epoch ms),
                                n nonce, f seal (epoch ms, present = done)
  sk = done/<id>    write-once  b = result record              (put_if_absent)

State of an item, from its records:
  open     no lease record
  leased   lease record, not sealed, expiry + skew margin not reached
  expired  lease record, not sealed, expiry + skew margin passed (claimable)
  done     sealed lease, or a done record (deep status)

Rules:
  * A claim is ONE conditional update_item on the lease record:
      attribute_not_exists(a) OR (x < now - skew AND attribute_not_exists(f))
    and it adds 1 to the attempt number a.  a is the fencing token.
  * A renewal extends x only while o and a still match (and f is absent).
  * The result is the write-once done record (put_if_absent), carrying owner
    and attempt; the lease is then sealed (f set) so nobody claims it again.
    The done record is the truth; the seal only stops needless claims.  A seal
    that never landed is healed by the next claim, which finds the result.
  * Nothing here deletes anything (the node role may not delete).  A lease
    is given back by setting its expiry to 0.
  * Expiry is judged on the claimant's own clock plus a margin.  A second
    runner of an item can only duplicate work: the result is write-once.

Errors are those of DynamoPieceStore: throttling is retried with jittered
backoff and then raises S3Transient; an error that will not fix itself raises
DynamoPermanent at once; a result over the item limit raises ItemTooLarge
before anything is written.
"""
import json, os, random, re, sys, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from piece_store import S3Transient  # noqa: E402
from piece_store_dynamo import (DynamoPermanent, ItemTooLarge,  # noqa: E402,F401
                                classify_dynamo_error)

MAX_PAYLOAD_BYTES = 4096
DEFAULT_LEASE_S = 900          # 15 minutes
DEFAULT_SKEW_S = 60
_ID_OK = re.compile(r'^[A-Za-z0-9._-]{1,128}$')
_MAX_PASSES = 3

COUNTER_NAMES = ('claims_won', 'claims_lost', 'takeovers', 'healed',
                 'renewals', 'lost_leases', 'releases',
                 'finish_written', 'finish_exists', 'seals', 'seal_failed',
                 'items_written', 'items_same', 'throttled')


class PayloadTooLarge(ValueError):
    """An item's payload is over MAX_PAYLOAD_BYTES; nothing was written."""


class ItemConflict(ValueError):
    """An item id already exists with a different payload; nothing was written
    by the call that raised it."""


class Lease:
    """What a worker holds while it works on one item.  attempt is the fencing
    token: it grows by one at every claim of the item."""
    __slots__ = ('list_id', 'item_id', 'owner', 'attempt', 'nonce',
                 'expires_ms', 'confirmed_ms', 'payload', 'lost')

    def __init__(self, list_id, item_id, owner, attempt, nonce, expires_ms,
                 confirmed_ms, payload=None):
        self.list_id, self.item_id, self.owner = list_id, item_id, owner
        self.attempt, self.nonce = attempt, nonce
        self.expires_ms, self.confirmed_ms = expires_ms, confirmed_ms
        self.payload = payload
        self.lost = False

    def __repr__(self):
        return (f'Lease({self.list_id}/{self.item_id} owner={self.owner} '
                f'attempt={self.attempt} expires_ms={self.expires_ms})')


class ItemState:
    __slots__ = ('item_id', 'state', 'owner', 'attempt', 'expires_ms', 'sealed')

    def __init__(self, item_id, state, owner=None, attempt=0, expires_ms=None, sealed=False):
        self.item_id, self.state, self.owner = item_id, state, owner
        self.attempt, self.expires_ms, self.sealed = attempt, expires_ms, sealed

    def __repr__(self):
        return (f'ItemState({self.item_id} {self.state} owner={self.owner} '
                f'attempt={self.attempt})')


def check_id(what, value):
    if not isinstance(value, str) or not _ID_OK.match(value):
        raise ValueError(f'{what} {value!r}: use 1 to 128 letters, digits, ".", "_" or "-"')
    return value


def _dumps(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':')).encode()


def _num(attr, default=None):
    try:
        return int(attr['N'])
    except (KeyError, TypeError, ValueError):
        return default


class WorkList:
    """One list.  `store` is a DynamoPieceStore (its namespace, table, retries,
    backoff and counters are used as they are).  One WorkList may be shared by
    the threads of a program: counters and the item cache are locked.

    owner     who is asking: unique per worker, e.g. '<node>/<worker>'
    lease_s   length of a lease; renew every lease_s / 3
    skew_s    margin added to expiry before a lease may be taken over
    clock     seconds since the epoch (tests pass a fake)
    """

    def __init__(self, store, list_id, owner, lease_s=DEFAULT_LEASE_S,
                 skew_s=DEFAULT_SKEW_S, clock=None, rng=None):
        check_id('list id', list_id)
        if not owner or not isinstance(owner, str):
            raise ValueError('owner must be a non-empty string')
        if lease_s <= 0 or skew_s < 0:
            raise ValueError('lease_s must be positive and skew_s not negative')
        self.store, self.list_id, self.owner = store, list_id, owner
        self.lease_ms, self.skew_ms = int(lease_s * 1000), int(skew_s * 1000)
        self.clock = clock or time.time
        self.rng = rng or random.Random()
        self.counters = {k: 0 for k in COUNTER_NAMES}
        self._lock = threading.Lock()
        self._items = None            # {item id: payload}, filled by items()

    # ---- small helpers ------------------------------------------------------
    def _bump(self, k, v=1):
        with self._lock:
            self.counters[k] += v

    def now_ms(self):
        return int(self.clock() * 1000)

    def _name(self, kind, item_id=''):
        return f'pieces/wl.{self.list_id}/{kind}/{item_id}'.rstrip('/')

    def _key(self, kind, item_id):
        return self.store._key(self._name(kind, item_id))

    def _ddb(self, op, retry_transient, **kw):
        """One DynamoDB call with the store's retry rules.  Returns
        ('ok', response), ('exists', exc) when a condition failed, or
        ('unknown', exc) for a 5xx/timeout when retry_transient is False.
        Throttling is counted, backed off and retried; when the tries run out,
        or on a retried transient error, raises S3Transient.  A permanent
        error raises DynamoPermanent at once."""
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

    def _query(self, kind):
        """All raw items whose sk starts with '<kind>/', strongly consistent,
        paginated.  A failed page raises: a partial list is never returned."""
        pk = self.store._pk(f'pieces/wl.{self.list_id}')
        out, start = [], None
        while True:
            kw = {'ConsistentRead': True,
                  'KeyConditionExpression': '#p = :p AND begins_with(#s, :s)',
                  'ExpressionAttributeNames': {'#p': 'pk', '#s': 'sk'},
                  'ExpressionAttributeValues': {':p': {'S': pk}, ':s': {'S': kind + '/'}}}
            if start:
                kw['ExclusiveStartKey'] = start
            _, r = self._ddb('query', True, **kw)
            out.extend(r.get('Items', []))
            start = r.get('LastEvaluatedKey')
            if not start:
                return out

    def _put_once(self, name, body):
        """put_if_absent with retries: 'written' or 'exists'.  A throttled put
        is retried; a put whose outcome is unknown is read back."""
        store = self.store
        for i in range(store.retries):
            r = store.put_if_absent(name, body)          # may raise ItemTooLarge
            if r in ('written', 'exists'):
                return r
            if r == 'conflict':
                self._bump('throttled')
            else:                                         # 'unknown': did it land?
                have = store.get_bytes(name)
                if have is not None:
                    return 'written' if have == body else 'exists'
            if i + 1 < store.retries:
                store._sleep(i)
        raise S3Transient(f'put {name}: gave up after {store.retries} tries')

    @staticmethod
    def _lease_row(it):
        return {'owner': it.get('o', {}).get('S'), 'attempt': _num(it.get('a'), 0),
                'expires_ms': _num(it.get('x'), 0), 'nonce': it.get('n', {}).get('S'),
                'sealed': 'f' in it}

    def _get_lease_row(self, item_id):
        pk, sk = self._key('lease', item_id)
        _, r = self._ddb('get_item', True, Key={'pk': {'S': pk}, 'sk': {'S': sk}},
                         ConsistentRead=True)
        it = r.get('Item')
        return self._lease_row(it) if it else None

    # ---- the item list -----------------------------------------------------
    def items(self, refresh=False):
        """{item id: payload}.  Read once per WorkList (items are write-once),
        again when refresh is true."""
        with self._lock:
            if self._items is not None and not refresh:
                return dict(self._items)
        got = {}
        for it in self._query('item'):
            rec = json.loads(bytes(it['b']['B']))
            got[rec['id']] = rec['payload']
        with self._lock:
            self._items = got
            return dict(got)

    def add_items(self, items):
        """Write the item list, write-once and idempotent.  `items` is a dict
        {id: payload} or an iterable of (id, payload).  An id that already
        exists with the same payload is left alone; with a different payload
        the call raises ItemConflict BEFORE writing anything.  A payload over
        MAX_PAYLOAD_BYTES raises PayloadTooLarge.  Returns
        {'written': n, 'same': n}."""
        pairs = list(items.items()) if isinstance(items, dict) else list(items)
        bodies, seen = {}, set()
        for item_id, payload in pairs:
            check_id('item id', item_id)
            if item_id in seen:
                raise ValueError(f'item id {item_id!r} is given twice')
            seen.add(item_id)
            enc = _dumps(payload)
            if len(enc) > MAX_PAYLOAD_BYTES:
                raise PayloadTooLarge(f'item {item_id}: payload is {len(enc)} bytes '
                                      f'(limit {MAX_PAYLOAD_BYTES}); nothing was written')
            bodies[item_id] = (payload, _dumps({'id': item_id, 'payload': payload}))
        have = self.items(refresh=True)
        for item_id, (payload, _) in bodies.items():
            if item_id in have and _dumps(have[item_id]) != _dumps(payload):
                raise ItemConflict(f'item {item_id} exists with a different payload')
        written = same = 0
        for item_id, (payload, body) in bodies.items():
            if item_id in have:
                same += 1
                continue
            r = self._put_once(self._name('item', item_id), body)
            if r == 'written':
                written += 1
            else:                                        # someone wrote it just now
                rec = json.loads(self.store.get_bytes(self._name('item', item_id)))
                if _dumps(rec['payload']) != _dumps(payload):
                    raise ItemConflict(f'item {item_id} exists with a different payload')
                same += 1
        self._bump('items_written', written)
        self._bump('items_same', same)
        self.items(refresh=True)
        return {'written': written, 'same': same}

    # ---- claim -------------------------------------------------------------
    def try_claim(self, item_id):
        """Try to take one item.  Returns (lease, reason): (Lease, 'won') or
        (Lease, 'takeover') when this call now owns it, else (None, 'held')
        when another lease is live or the item has a result, or (None, 'done')
        when the item had a result the seal did not show (now sealed)."""
        check_id('item id', item_id)
        pk, sk = self._key('lease', item_id)
        now = self.now_ms()
        exp = now + self.lease_ms
        nonce = '%016x' % self.rng.getrandbits(64)
        kw = {'Key': {'pk': {'S': pk}, 'sk': {'S': sk}},
              'UpdateExpression': 'SET #o = :o, #a = if_not_exists(#a, :z) + :one, '
                                  '#x = :x, #n = :n',
              'ConditionExpression': 'attribute_not_exists(#a) OR '
                                     '(#x < :cut AND attribute_not_exists(#f))',
              'ExpressionAttributeNames': {'#o': 'o', '#a': 'a', '#x': 'x', '#n': 'n', '#f': 'f'},
              'ExpressionAttributeValues': {':o': {'S': self.owner}, ':z': {'N': '0'},
                                            ':one': {'N': '1'}, ':x': {'N': str(exp)},
                                            ':n': {'S': nonce},
                                            ':cut': {'N': str(now - self.skew_ms)}},
              'ReturnValues': 'ALL_NEW'}
        attempt = None
        for _ in range(self.store.retries):
            st, r = self._ddb('update_item', False, **kw)
            if st == 'exists':
                self._bump('claims_lost')
                return None, 'held'
            if st == 'ok':
                attempt = _num((r.get('Attributes') or {}).get('a'))
                break
            # 'unknown': the update may have landed and its reply been lost.
            row = self._get_lease_row(item_id)
            if row and row['owner'] == self.owner and row['nonce'] == nonce:
                attempt = row['attempt']
                break
            self.store._sleep(0)
        if attempt is None:
            raise S3Transient(f'claim {item_id}: no answer after {self.store.retries} tries')
        # A takeover may have landed on an item whose result is already there
        # but whose seal never was.  Look, and seal it instead of running it.
        if attempt > 1 and self.store.get_bytes(self._name('done', item_id)) is not None:
            self._seal(item_id)
            self._bump('healed')
            return None, 'done'
        lease = Lease(self.list_id, item_id, self.owner, attempt, nonce, exp, now)
        self._bump('claims_won')
        if attempt > 1:
            self._bump('takeovers')
            return lease, 'takeover'
        return lease, 'won'

    def claim(self, item_id):
        """The Lease, or None when the item is held by a live lease or has a
        result.  Never takes an item that has a result."""
        return self.try_claim(item_id)[0]

    # ---- renew / release ---------------------------------------------------
    def _lease_update(self, lease, expr_values, set_expr):
        pk, sk = self._key('lease', lease.item_id)
        vals = {':o': {'S': lease.owner}, ':a': {'N': str(lease.attempt)}}
        vals.update(expr_values)
        st, _ = self._ddb('update_item', True,
                          Key={'pk': {'S': pk}, 'sk': {'S': sk}},
                          UpdateExpression=set_expr,
                          ConditionExpression='#o = :o AND #a = :a AND attribute_not_exists(#f)',
                          ExpressionAttributeNames={'#o': 'o', '#a': 'a', '#x': 'x', '#f': 'f'},
                          ExpressionAttributeValues=vals)
        return st == 'ok'

    def renew(self, lease):
        """Extend the lease by lease_s from now, only if this worker still owns
        it with the same attempt number.  True if extended.  False if the lease
        is lost (taken over, or the item has a result): the worker must stop,
        and lease.lost is set.  A call that cannot be answered raises
        S3Transient; the caller then treats the lease as unconfirmed (see
        trusted())."""
        now = self.now_ms()
        exp = now + self.lease_ms
        if self._lease_update(lease, {':x': {'N': str(exp)}}, 'SET #x = :x'):
            lease.expires_ms, lease.confirmed_ms = exp, now
            self._bump('renewals')
            return True
        lease.lost = True
        self._bump('lost_leases')
        return False

    def release(self, lease):
        """Give the item back now (expiry 0), e.g. on a clean stop.  Only if
        still the owner with the same attempt.  True if released."""
        if self._lease_update(lease, {':x': {'N': '0'}}, 'SET #x = :x'):
            lease.expires_ms = 0
            self._bump('releases')
            return True
        lease.lost = True
        return False

    def due(self, lease):
        """True when a renewal is due (a third of the lease has passed since
        the last confirmed one)."""
        return self.now_ms() - lease.confirmed_ms >= self.lease_ms / 3

    def trusted(self, lease):
        """False once the last confirmed renewal is older than two thirds of
        the lease, or the lease is known lost: stop working then, because
        another node may take the item soon (as s3_queue.py does)."""
        return (not lease.lost
                and self.now_ms() - lease.confirmed_ms < self.lease_ms * 2 / 3)

    # ---- finish ------------------------------------------------------------
    def finish(self, lease, result, program=None):
        """Write the result of the item, write-once: 'written' when this call
        made it the result, 'exists' when another result was there first (the
        first result stands).  The record carries item, owner, attempt, the
        finish time and `program` (caller's dict, e.g. commit and binary
        sha256), plus `result` (any JSON; keep it small, or put a pointer
        {"uri", "bytes", "sha256"} to a file kept elsewhere).  Does not check
        that the lease is still held: a stale owner's result is accepted if it
        is first, and its attempt number shows in the record.  Raises
        ItemTooLarge (nothing written) when the record does not fit one item."""
        rec = {'v': 1, 'list': self.list_id, 'item': lease.item_id,
               'owner': lease.owner, 'attempt': lease.attempt,
               'finished_ms': self.now_ms(), 'program': program, 'result': result}
        out = self._put_once(self._name('done', lease.item_id), _dumps(rec))
        self._bump('finish_' + out)
        self._seal(lease.item_id)
        return out

    def _seal(self, item_id):
        """Mark the lease record done so no one claims it.  Best effort: if it
        cannot be done now the item is still correct (the done record rules),
        and the next claim heals it."""
        pk, sk = self._key('lease', item_id)
        try:
            self._ddb('update_item', True, Key={'pk': {'S': pk}, 'sk': {'S': sk}},
                      UpdateExpression='SET #f = :t', ConditionExpression='attribute_exists(#a)',
                      ExpressionAttributeNames={'#a': 'a', '#f': 'f'},
                      ExpressionAttributeValues={':t': {'N': str(self.now_ms())}})
            self._bump('seals')
        except S3Transient:
            self._bump('seal_failed')

    # ---- status and scanning ----------------------------------------------
    def _states(self, deep=False):
        items = self.items()
        leases = {it['sk']['S'][len('lease/'):]: self._lease_row(it)
                  for it in self._query('lease')}
        done = set()
        if deep:
            pre = f'pieces/wl.{self.list_id}/done/'
            done = {n[len(pre):] for n in self.store.list_names(f'pieces/wl.{self.list_id}/done')}
        cut = self.now_ms() - self.skew_ms
        out = {}
        for item_id in sorted(items):
            row = leases.get(item_id)
            if item_id in done or (row and row['sealed']):
                out[item_id] = ItemState(item_id, 'done', row and row['owner'],
                                         row['attempt'] if row else 0,
                                         row and row['expires_ms'], bool(row and row['sealed']))
            elif row is None:
                out[item_id] = ItemState(item_id, 'open')
            else:
                st = 'expired' if row['expires_ms'] < cut else 'leased'
                out[item_id] = ItemState(item_id, st, row['owner'], row['attempt'],
                                         row['expires_ms'])
        return out

    def status(self, deep=False):
        """{item id: ItemState}, from two strongly consistent Queries (item
        list is cached).  deep=True also lists the done records, which finds
        results whose seal is missing, at the read cost of the result bodies."""
        return self._states(deep)

    def counts(self, deep=False):
        c = {'open': 0, 'leased': 0, 'expired': 0, 'done': 0}
        for s in self._states(deep).values():
            c[s.state] += 1
        return c

    def list_open(self):
        """Ids that could be claimed now: never claimed, or lease expired."""
        return [i for i, s in self._states().items() if s.state in ('open', 'expired')]

    def claim_next(self):
        """Scan once for a claimable item and take it: open items first, then
        expired leases, each list starting at a random place so that many
        workers do not all try the same first item.  Returns a Lease (with
        .payload set) or None when nothing is claimable right now."""
        for _ in range(_MAX_PASSES):
            states = self._states()
            payloads = self.items()
            cand = []
            for kind in ('open', 'expired'):
                ids = [i for i, s in states.items() if s.state == kind]
                if ids:
                    k = self.rng.randrange(len(ids))
                    cand += ids[k:] + ids[:k]
            if not cand:
                return None
            for item_id in cand:
                lease = self.claim(item_id)
                if lease:
                    lease.payload = payloads.get(item_id)
                    return lease
            # every candidate was taken by someone else meanwhile: look again
        return None

    def iter_claim(self):
        """Generator of leases: each step scans and claims the next item, and
        it stops when nothing is claimable right now (items may still be
        leased to others; the caller decides whether to wait and ask again)."""
        while True:
            lease = self.claim_next()
            if lease is None:
                return
            yield lease

    # ---- audit ---------------------------------------------------------------
    def read_result(self, item_id):
        """The parsed done record of an item, or None."""
        body = self.store.get_bytes(self._name('done', item_id))
        return None if body is None else json.loads(body)

    def audit(self):
        """One row per item that has a result: who wrote it, with which
        attempt, and whether a later attempt existed (`superseded`: the owner
        who won the write had already lost its lease).  Reads every result
        body, so it costs about the total size of the results in read units
        divided by 4 KB."""
        leases = {it['sk']['S'][len('lease/'):]: self._lease_row(it)
                  for it in self._query('lease')}
        rows = []
        for item_id in sorted(self.items()):
            rec = self.read_result(item_id)
            if rec is None:
                continue
            row = leases.get(item_id)
            last = row['attempt'] if row else rec['attempt']
            rows.append({'item': item_id, 'owner': rec['owner'], 'attempt': rec['attempt'],
                         'last_attempt': last, 'superseded': rec['attempt'] < last,
                         'program': rec.get('program'), 'sealed': bool(row and row['sealed'])})
        return rows
