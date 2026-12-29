#!/usr/bin/env python3
"""WorkList: a shared list of independent items, kept in the DynamoDB table of
piece_store_dynamo.py.  Many nodes (and many workers per node) take items from
it; each item has a lease while someone works on it, and one write-once result.

Work-list jobs use it (cluster/node/work_list_runner.py, docs/WORK_LIST_JOBS.md); nothing
else does yet.  The design and its open questions are in docs/SHARED_WORK_LIST.md.

Records of a list `<L>` (all under the partition `[<namespace>/]pieces/wl.<L>`,
so the piece store's own put_if_absent, get_bytes, list_names and namespace
rules apply unchanged):

  sk = item/<id>    write-once  b = {"id", "payload"}          (put_if_absent)
  sk = lease/<id>   updated     o owner, a attempt, x expiry (epoch ms),
                                n nonce, f seal (epoch ms, present = done),
                                ks the ids of the children of a split item,
                                set together with the seal (see finish)
  sk = done/<id>    write-once  b = result record              (put_if_absent)
                    a large result is stored in S3 instead and the record
                    holds `pointer` (work_list_s3.py)

  sk = child/<id>   write-once  b = {"id", "payload", "parent", "depth"}
                    an item made by splitting another one (see finish).  It is
                    found through the `ks` of its sealed parent, never by a
                    query of its own, so a reader that sees the seal sees it.
  sk = manifest/list write-once {"v", "n", "sha256"}: how many items the list
                    has and a hash of their ids and payloads, written by
                    add_items AFTER the last item.  Until it exists and matches
                    the items present, claim and status raise ListIncomplete.
  sk = lease/<id> may also hold fs, the set of attempt numbers that ended
                    incomplete (its size is the failure count).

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
  * The result is the write-once done record (put_if_absent), carrying owner,
    attempt and `complete` (true).  finish(..., complete=False) writes no
    result: it gives the lease back and counts a failure (fs).  The lease is
    sealed (f set) after a complete result so nobody claims it again.
    The done record is the truth; the seal only stops needless claims.  A seal
    that never landed is healed by the next claim, which finds the result.
  * Nothing here deletes anything (the node role may not delete).  A lease
    is given back by setting its expiry to 0.
  * Expiry is judged on the claimant's own wall clock plus a margin; the
    owner's own "is my lease still good" timers take the older age of the
    monotonic and the wall clock.  A second runner of an item can only
    duplicate work: the result is write-once.

Errors are those of DynamoPieceStore: throttling is retried with jittered
backoff and then raises S3Transient; an error that will not fix itself raises
DynamoPermanent at once (a kind of S3Transient: use retryable(exc), not
isinstance, to decide whether asking again can help); a result over the item
limit raises ItemTooLarge before anything is written.
"""
import collections, email.utils, hashlib, json, os, random, re, sys, threading, time, weakref

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from piece_store import S3Transient  # noqa: E402
from piece_store_dynamo import (DynamoPermanent, ItemTooLarge,  # noqa: E402,F401
                                classify_dynamo_error)

JSON_TYPE = 'application/json'      # as in work_list_s3.py (which this file does not import)
OCTET_TYPE = 'application/octet-stream'
MAX_PAYLOAD_BYTES = 4096
MAX_SPLIT_CHILDREN = 64        # items one split may make
MAX_SPLIT_BYTES = 120_000      # their payloads together: the done record must stay under the 400 KB item limit
MAX_SPLIT_DEPTH = 4            # a child of a child of ...; the deepest a list may be asked to go
_SUFFIX_OK = re.compile(r'^[A-Za-z0-9_-]{1,32}$')
DEFAULT_LEASE_S = 900          # 15 minutes
DEFAULT_SKEW_S = 60
_ID_OK = re.compile(r'^[A-Za-z0-9._-]{1,128}$')
DEFAULT_SKEW_LIMIT_S = 30      # node clock may differ from the server's by this much
SKEW_WINDOW = 16               # recent clock samples kept
SKEW_SAMPLE_TTL_S = 300        # a sample older than this (monotonic) is not used
SKEW_REFRESH_MIN_S = 5         # a refresh that got no sample is not repeated sooner than this
SKEW_STEP_TOL_S = 2.0          # wall minus monotonic may move this much before old samples are dropped
_MAX_PASSES = 20               # rescans in one claim_next call
_LOSSES_BEFORE_RESCAN = 3      # lost claims in a row before the scan is redone

COUNTER_NAMES = ('claims_won', 'claims_lost', 'takeovers', 'healed',
                 'renewals', 'lost_leases', 'releases',
                 'finish_written', 'finish_exists', 'finish_incomplete', 'finish_resent',
                 'seals', 'seal_failed', 'items_written', 'items_same',
                 'manifests_written', 'throttled',
                 'skew_refusals', 'skew_unknown', 'skew_stale', 'skew_bad_samples',
                 'pointer_written', 'pointer_orphaned',
                 'splits_written', 'children_written', 'children_healed')


class PayloadTooLarge(ValueError):
    """An item's payload is over MAX_PAYLOAD_BYTES; nothing was written."""


class ItemConflict(ValueError):
    """An item id already exists with a different payload; nothing was written
    by the call that raised it."""


def retryable(e):
    """True when `e` is an S3Transient that asking again can fix.  A
    DynamoPermanent (access denied, no table) is a kind of S3Transient in the
    code, so `isinstance(e, S3Transient)` alone is true for it too and a
    runner that retries on that test would retry "access denied" for ever.
    Use this instead."""
    return isinstance(e, S3Transient) and not getattr(e, 'permanent', False)


class SplitRefused(ValueError):
    """A split that would break a limit (children, depth, size, list size) or that this list does
    not allow.  Nothing was written; asking again with the same split will not help."""


class ClockSkew(RuntimeError):
    """This node's clock differs from DynamoDB's by more than the limit (even
    after allowing for the error of the measurement).  Nothing was written.
    Raised instead of returning "nothing to claim", so a worker cannot mistake
    a bad clock for a finished list."""


class ListIncomplete(RuntimeError):
    """The list has no manifest yet, or the items present do not match it:
    add_items has not finished.  Nothing may be claimed or counted."""


class ListComplete(ItemConflict):
    """The list already has a manifest and the items given are not exactly the
    ones it describes (extra, missing or changed).  Nothing was written."""


class Lease:
    """What a worker holds while it works on one item.  attempt is the fencing
    token: it grows by one at every claim of the item."""
    __slots__ = ('list_id', 'item_id', 'owner', 'attempt', 'nonce',
                 'expires_ms', 'confirmed_ms', 'confirmed_mono', 'payload', 'lost', 'skewed')

    def __init__(self, list_id, item_id, owner, attempt, nonce, expires_ms,
                 confirmed_ms, confirmed_mono, payload=None):
        self.list_id, self.item_id, self.owner = list_id, item_id, owner
        self.attempt, self.nonce = attempt, nonce
        # expires_ms and confirmed_ms are wall-clock milliseconds (what the
        # table sees); confirmed_mono is the monotonic time in seconds of the
        # last confirmed renewal, the only one trusted()/due() read.
        self.expires_ms, self.confirmed_ms = expires_ms, confirmed_ms
        self.confirmed_mono = confirmed_mono
        self.payload = payload
        self.lost = False
        self.skewed = False           # renew refused because the clock is off

    def __repr__(self):
        return (f'Lease({self.list_id}/{self.item_id} owner={self.owner} '
                f'attempt={self.attempt} expires_ms={self.expires_ms})')


class ItemState:
    __slots__ = ('item_id', 'state', 'owner', 'attempt', 'expires_ms', 'sealed', 'failures')

    def __init__(self, item_id, state, owner=None, attempt=0, expires_ms=None, sealed=False,
                 failures=0):
        self.item_id, self.state, self.owner = item_id, state, owner
        self.attempt, self.expires_ms, self.sealed = attempt, expires_ms, sealed
        self.failures = failures

    def __repr__(self):
        return (f'ItemState({self.item_id} {self.state} owner={self.owner} '
                f'attempt={self.attempt})')


def check_id(what, value):
    if not isinstance(value, str) or not _ID_OK.fullmatch(value):
        raise ValueError(f'{what} {value!r}: use 1 to 128 letters, digits, ".", "_" or "-"')
    return value


def _dumps(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':')).encode()


def digest_of(items):
    """sha256 (hex) over the sorted (id, payload) pairs of {id: payload}."""
    return hashlib.sha256(_dumps([[i, items[i]] for i in sorted(items)])).hexdigest()


def parse_http_date(value):
    """Seconds since the epoch (UTC) of an RFC 1123 HTTP `Date` header such as
    'Fri, 25 Dec 2026 13:47:01 GMT'; resolution one second.  ValueError for
    anything else.  A naive result is taken as UTC, as HTTP dates are."""
    if not isinstance(value, str):
        raise ValueError(f'not a date: {value!r}')
    try:
        dt = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError) as e:
        raise ValueError(f'not a date: {value!r}') from e
    if dt is None:
        raise ValueError(f'not a date: {value!r}')
    if dt.tzinfo is None:
        import datetime
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.timestamp()


class _Tap:
    """Stands in for the store's botocore client and tells every WorkList that
    uses the store about each response (for its Date header) and about when the
    call was sent and answered.  It changes nothing else: calls and errors go
    through untouched.  One tap per store, however many WorkLists share it."""
    def __init__(self, inner):
        self._inner = inner
        self._observers = weakref.WeakSet()
        self._lock = threading.Lock()

    def add(self, obs):
        with self._lock:
            self._observers.add(obs)

    def __getattr__(self, name):
        fn = getattr(self._inner, name)
        if name.startswith('_') or not callable(fn):
            return fn

        def call(*a, **kw):
            with self._lock:
                obs = list(self._observers)
            sent = [(o, o._tap_before()) for o in obs]
            try:
                r = fn(*a, **kw)
            except Exception as e:
                for o, t0 in sent:
                    o._tap_after(t0, getattr(e, 'response', None))
                raise
            if isinstance(r, dict):           # can_paginate, get_paginator etc. are not responses
                for o, t0 in sent:
                    o._tap_after(t0, r)
            return r
        return call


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
    clock     seconds since the epoch (tests pass a fake); used for the expiry
              written to the table and for judging other owners' expiry
    skew_limit_s  the node's clock may differ from DynamoDB's by this much
              before claims are refused (None switches the guard off)
    date_parser   turns the `Date` header text into epoch seconds (tests pass a
              fake); default parse_http_date
    results   an S3Results (work_list_s3.py) or None.  With it, a result over
              its threshold, and any bytes or file result, is stored in S3 and
              the done record carries a pointer (see finish)
    splits    how deep an item may be split into child items (0, the default, switches
              splitting off: a list then reads and writes exactly what it did before).
              See finish(split=...).
    max_items most items the list may hold in all, children included (None: no limit)
    mono      monotonic seconds (tests pass a fake); with the wall clock it
              ages the owner's own timers (due, trusted): the older age wins,
              so a step back of the wall clock cannot extend trust and a
              suspend that stops the monotonic clock cannot hide the age
    """

    def __init__(self, store, list_id, owner, lease_s=DEFAULT_LEASE_S,
                 skew_s=DEFAULT_SKEW_S, clock=None, rng=None, mono=None,
                 skew_limit_s=DEFAULT_SKEW_LIMIT_S, date_parser=None, results=None,
                 splits=0, max_items=None):
        check_id('list id', list_id)
        if not owner or not isinstance(owner, str):
            raise ValueError('owner must be a non-empty string')
        if lease_s <= 0 or skew_s < 0:
            raise ValueError('lease_s must be positive and skew_s not negative')
        self.store, self.list_id, self.owner = store, list_id, owner
        self.lease_ms, self.skew_ms = int(lease_s * 1000), int(skew_s * 1000)
        self.clock = clock or time.time
        self.mono = mono or time.monotonic
        self.rng = rng or random.Random()
        self.counters = {k: 0 for k in COUNTER_NAMES}
        self._lock = threading.Lock()
        self._items = None            # {item id: payload}, filled by items()
        self._verified = False        # manifest read and matched (write-once, so kept)
        self.skew_limit_s = skew_limit_s
        self.date_parser = date_parser or parse_http_date
        self.results = results
        if not isinstance(splits, int) or isinstance(splits, bool) or not 0 <= splits <= MAX_SPLIT_DEPTH:
            raise ValueError(f'splits must be a whole number from 0 to {MAX_SPLIT_DEPTH}')
        self.splits, self.max_items = splits, max_items
        self._kids = {}               # {child id: (payload, parent, depth)}, as last read (splits only)
        self._samples = collections.deque(maxlen=SKEW_WINDOW)   # (mono, lo, hi, wall - mono)
        self._refresh_mono = None     # when the last refresh that got NO sample was tried
        self._refresh_lock = threading.Lock()   # one refresh at a time; the others wait for its answer
        self._refresh_gen = 0         # refreshes finished; a thread that waited sees if one ended while it waited
        self._refresh_failed = False  # the last finished refresh got no answer
        self._refresh_permanent = False   # ... and the error was a permanent one
        self._tl = threading.local()  # per thread: replies seen without a Date header
        if not isinstance(store.ddb, _Tap):
            store.ddb = _Tap(store.ddb)
        store.ddb.add(self)

    # ---- clock skew ---------------------------------------------------------
    def _tap_before(self):
        return (self.clock(), self.mono())

    def _tap_after(self, sent, resp):
        """Take one clock sample from a response, if it has a usable Date
        header.  Never raises: a bad header is counted and ignored.

        The server wrote the header at some moment s inside the call.  On this
        node's clock that moment lies between `sent` and `recv`.  The header
        says the server's clock then read D, rounded down to a second, so it
        really read something in [D, D + 1).  The node's offset, node clock
        minus server clock, is therefore somewhere in
            [sent - (D + 1), recv - D].
        We keep that interval: its middle is the estimate, half its width is
        the error bound (one second of header resolution plus the call's own
        duration, halved)."""
        if self.skew_limit_s is None:
            return
        try:
            headers = ((resp or {}).get('ResponseMetadata') or {}).get('HTTPHeaders') or {}
            raw = next((v for k, v in headers.items() if str(k).lower() == 'date'), None)
            if raw is None:
                self._tl.nodate = getattr(self._tl, 'nodate', 0) + 1   # this thread's own reply only
                return
            d = self.date_parser(raw)
            recv = self.clock()
            sent, sent_mono = sent
            # A step of the wall clock during the call makes its duration, and so the sample, meaningless.
            if d is None or recv < sent or abs((recv - self.mono()) - (sent - sent_mono)) > SKEW_STEP_TOL_S:
                raise ValueError('no usable time')
        except Exception:                                    # noqa: BLE001
            self._bump('skew_bad_samples')
            return
        with self._lock:
            m = self.mono()
            self._samples.append((m, sent - (d + 1), recv - d, self.clock() - m))

    def skew_state(self):
        """The node's clock against DynamoDB's, from the recent samples:
        {'status': 'ok' | 'skewed' | 'unknown', 'estimate_s', 'bound_s',
        'samples', 'used', 'age_s', 'limit_s'}.  estimate_s is node minus
        server (positive = this node is ahead) and the true offset lies within
        estimate_s +- bound_s, assuming the offset did not change over the
        samples used.  The newest sample is used, and older ones are folded in
        (their intervals intersected) as long as they agree with it.  Samples
        older than SKEW_SAMPLE_TTL_S, taken before a step of the wall clock
        (wall minus monotonic moved by more than SKEW_STEP_TOL_S), or none at
        all, give 'unknown'.  Status
        is 'skewed' only when |estimate_s| - bound_s is over the limit, so the
        measurement's own error never causes a refusal."""
        with self._lock:
            samples = list(self._samples)
        now = self.mono()
        out = {'status': 'unknown', 'estimate_s': None, 'bound_s': None,
               'samples': len(samples), 'used': 0,
               'age_s': (now - samples[-1][0]) if samples else None,
               'limit_s': self.skew_limit_s}
        # A step of the wall clock (NTP, a resume from suspend) moves wall minus monotonic.
        # A sample taken before it says nothing about the clock now: it is not used, so
        # the state is 'unknown' and the guarded call asks again (see _fresh_state).
        wm = self.clock() - now
        fresh = [x[:3] for x in samples
                 if now - x[0] <= SKEW_SAMPLE_TTL_S and abs(wm - x[3]) <= SKEW_STEP_TOL_S]
        if not fresh:
            return out
        _, lo, hi = fresh[-1]
        used = 1
        for _, a, b in reversed(fresh[:-1]):
            if max(lo, a) > min(hi, b):
                break
            lo, hi, used = max(lo, a), min(hi, b), used + 1
        est, bound = (lo + hi) / 2, (hi - lo) / 2
        out.update(estimate_s=est, bound_s=bound, used=used, status='ok')
        if self.skew_limit_s is not None and abs(est) - bound > self.skew_limit_s:
            out['status'] = 'skewed'
        return out

    def check_clock(self):
        """One cheap read (the manifest) purely to get a clock sample, then
        skew_state().  The runner calls it once at start, before the first
        claim: 'ok' go on, 'skewed' stop and tell the user, 'unknown' means the
        replies carry no usable Date header and the guard cannot protect this
        node (log it loudly; claims still work).  Guarded calls use this
        themselves when their samples have gone stale (see _fresh_state)."""
        pk, sk = self._key('manifest', 'list')
        self._ddb('get_item', True, Key={'pk': {'S': pk}, 'sk': {'S': sk}}, ConsistentRead=True)
        return self.skew_state()

    def require_clock(self):
        """The check the runner makes once at start, before the first claim (the
        user's decision on open question 11: fail closed).  Takes a sample like
        check_clock() and returns the state only when it is 'ok'.  Raises
        ClockSkew when the clock is 'skewed', and also when it is 'unknown'
        (no usable `Date` header: DynamoDB always sends one, so a missing one
        means a proxy or a broken client, and the guard could not protect this
        node).  The message says which.  Does nothing when the guard is off
        (`skew_limit_s` None).  Only start is fail-closed: once a node has had
        samples, a later 'unknown' is still counted and allowed (see
        _fresh_state)."""
        if self.skew_limit_s is None:
            return self.skew_state()
        st = self.check_clock()
        if st['status'] == 'skewed':
            self._bump('skew_refusals')
            raise ClockSkew(f'start refused: this node is {st["estimate_s"]:+.1f} s '
                            f'(+- {st["bound_s"]:.1f}) from DynamoDB\'s clock; limit '
                            f'{self.skew_limit_s} s')
        if st['status'] == 'unknown':
            self._bump('skew_refusals')
            raise ClockSkew('start refused: DynamoDB\'s replies carry no usable Date header, '
                            'so this node\'s clock cannot be checked')
        return st

    def _fresh_state(self, wait=True):
        """skew_state(), but when this node HAS had samples and all of them are
        too old (an idle wait, a backoff after ClockSkew) take a fresh one first
        with check_clock(), so that "no fresh sample" cannot pass a skewed node.
        Counts skew_stale for each such refresh.  A refresh that got no sample
        is not repeated within SKEW_REFRESH_MIN_S.  A node that has never had a
        sample (no Date header at all) is not asked to try again each time: it
        is 'unknown' and the caller counts skew_unknown.  May raise what a
        DynamoDB read raises (S3Transient, DynamoPermanent)."""
        st = self.skew_state()
        if self.skew_limit_s is None or st['status'] != 'unknown' or not st['samples']:
            return st
        with self._lock:
            gen = self._refresh_gen
        if not wait:                         # trusted(): never wait behind another thread's slow read
            if not self._refresh_lock.acquire(blocking=False):
                return st
        else:
            self._refresh_lock.acquire()
        try:
            st = self.skew_state()           # another thread may have refreshed while we waited
            if st['status'] != 'unknown':
                return st
            with self._lock:
                ended_while_waiting, failed = self._refresh_gen != gen, self._refresh_failed
                permanent = self._refresh_permanent
            if ended_while_waiting and failed:
                # The refresh that ran while we waited got no answer.  Do not repeat the read
                # one thread after the other during an outage: this call fails the same way.
                msg = 'clock refresh: the read that ran just before got no answer'
                raise (DynamoPermanent if permanent else S3Transient)(msg)
            now = self.mono()
            last = self._refresh_mono
            if last is not None and now - last < SKEW_REFRESH_MIN_S:
                return st
            self._bump('skew_stale')
            nodate0 = getattr(self._tl, 'nodate', 0)
            try:
                st = self.check_clock()      # raises when the read gets no answer: nothing is recorded,
            except BaseException as e:       # so the next call asks again
                with self._lock:
                    self._refresh_gen += 1
                    self._refresh_failed = True
                    self._refresh_permanent = not retryable(e) and isinstance(e, S3Transient)
                raise
            with self._lock:
                self._refresh_gen += 1
                self._refresh_failed = False
                self._refresh_permanent = False
            no_header = getattr(self._tl, 'nodate', 0) > nodate0   # only this refresh's own replies
            # Only a refresh whose reply had no Date header at all arms the rate limit: after one
            # that brought a sample, or a bad or step-spoiled one, the next call asks again.
            self._refresh_mono = now if (st['status'] == 'unknown' and no_header) else None
            return st
        finally:
            self._refresh_lock.release()

    def _guard(self, what, count_unknown=True):
        """Raise ClockSkew if the clock is off.  When only old samples exist,
        refresh first (_fresh_state).  Counts 'unknown' if it still cannot be
        told (count_unknown False for a repeat check inside one call).  Does
        nothing when the guard is off."""
        if self.skew_limit_s is None:
            return
        st = self._fresh_state()
        if st['status'] == 'skewed':
            self._bump('skew_refusals')
            raise ClockSkew(f'{what} refused: this node is {st["estimate_s"]:+.1f} s '
                            f'(+- {st["bound_s"]:.1f}) from DynamoDB\'s clock; limit '
                            f'{self.skew_limit_s} s')
        if st['status'] == 'unknown' and count_unknown:
            self._bump('skew_unknown')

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

    @staticmethod
    def _sdk_retried(exc):
        """True if botocore retried this call before giving up (the same
        ResponseMetadata.RetryAttempts that DynamoPieceStore._note_sdk_retries
        reads).  A condition failure after a retry may be the echo of our own
        first send, which landed."""
        try:
            return int(((getattr(exc, 'response', None) or {}).get('ResponseMetadata') or {})
                       .get('RetryAttempts') or 0) > 0
        except (AttributeError, TypeError, ValueError):
            return False

    def _put_once(self, name, body):
        """put_if_absent with retries: 'written' or 'exists'.  A throttled put
        is retried; a put whose outcome is unknown is read back.  An 'exists'
        is also read back: if the stored bytes are exactly ours, an earlier
        send of this very put landed (botocore retried it after a lost reply),
        so it is 'written'.  The loser of a real race pays one read for it."""
        store = self.store
        for i in range(store.retries):
            r = store.put_if_absent(name, body)          # may raise ItemTooLarge
            if r == 'exists':
                have = store.get_bytes(name)
                return 'written' if have == body else 'exists'
            if r == 'written':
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

    def _is_our_record(self, lease, rec):
        """True when the stored result is this worker's own, for this attempt, with
        the same result, program and pointer: only `finished_ms` and `skew` differ,
        as they do between two sends of one finish."""
        have = self.store.get_bytes(self._name('done', lease.item_id))
        if have is None:
            return False
        try:
            old = json.loads(have)
        except ValueError:
            return False
        if not isinstance(old, dict) or old.get('owner') != lease.owner or old.get('attempt') != lease.attempt:
            return False
        a = {k: v for k, v in old.items() if k not in ('finished_ms', 'skew')}
        b = {k: v for k, v in rec.items() if k not in ('finished_ms', 'skew')}
        return a == b

    @staticmethod
    def _lease_row(it):
        return {'owner': it.get('o', {}).get('S'), 'attempt': _num(it.get('a'), 0),
                'expires_ms': _num(it.get('x'), 0), 'nonce': it.get('n', {}).get('S'),
                'sealed': 'f' in it,
                'kids': [c for c in (it.get('ks') or {}).get('S', '').split(',') if c],
                'failures': len((it.get('fs') or {}).get('NS') or [])}

    def _get_lease_row(self, item_id):
        pk, sk = self._key('lease', item_id)
        _, r = self._ddb('get_item', True, Key={'pk': {'S': pk}, 'sk': {'S': sk}},
                         ConsistentRead=True)
        it = r.get('Item')
        return self._lease_row(it) if it else None

    # ---- the item list -----------------------------------------------------
    def items(self, refresh=False):
        """{item id: payload}.  The listed items are read once per WorkList (items are
        write-once), again when refresh is true.  Child items made by splits are added
        as status() (or audit) finds them; this call reads no children itself."""
        base = self._base_items(refresh)
        with self._lock:
            base.update({i: k[0] for i, k in self._kids.items()})
        return base

    def _load_children(self, ids):
        """Read the child records named by sealed parents.  A child record never changes, so
        each is read once and kept.  Children are written BEFORE the seal that names them,
        so a missing one is a read that has to be repeated (S3Transient), not a gap."""
        with self._lock:
            need = [i for i in ids if i not in self._kids]
        for cid in sorted(need):
            body = self.store.get_bytes(self._name('child', cid))
            if body is None:
                raise S3Transient(f'child {cid} is named by a sealed item but its record is not there yet')
            rec = json.loads(body)
            with self._lock:
                self._kids[cid] = (rec['payload'], rec.get('parent'), int(rec.get('depth') or 1))

    def _scan(self):
        """(items, lease rows) in one consistent view.  The lease rows are read FIRST: a sealed
        parent names its children (`ks`), and they were written before the seal, so a node that
        sees the seal also sees the children.  Reading the children first could miss a split that
        lands between the two reads and call the list settled."""
        self._verify()
        leases = {it['sk']['S'][len('lease/'):]: self._lease_row(it)
                  for it in self._query('lease')}
        items = self._base_items()
        if self.splits:
            named = {c for row in leases.values() for c in row['kids']}
            self._load_children(named)
            with self._lock:
                items.update({c: self._kids[c][0] for c in named})
        return items, leases

    def depth_of(self, item_id):
        """How many splits made this item: 0 for a listed item.  Children are known
        after items() or status() has seen them."""
        with self._lock:
            k = self._kids.get(item_id)
        return k[2] if k else 0

    def split_left(self, item_id):
        """How many more times this item may be split (0 when splitting is off)."""
        return max(0, self.splits - self.depth_of(item_id))

    def _base_items(self, refresh=False):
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

    def _read_manifest(self):
        body = self.store.get_bytes(self._name('manifest', 'list'))
        return None if body is None else json.loads(body)

    def _verify(self):
        """Raise ListIncomplete unless the manifest exists and describes
        exactly the items present.  Both are write-once, so a pass is kept."""
        if self._verified:
            return
        man = self._read_manifest()
        if man is None:
            raise ListIncomplete(f'list {self.list_id}: no manifest, so add_items has not '
                                 f'finished (or never ran); nothing may be claimed or counted')
        have = self._base_items(refresh=True)
        if len(have) != man['n'] or digest_of(have) != man['sha256']:
            raise ListIncomplete(f'list {self.list_id}: the manifest says {man["n"]} items '
                                 f'but {len(have)} are present or their hash differs')
        self._verified = True

    def add_items(self, items):
        """Write the whole item list, then its manifest.  `items` is a dict
        {id: payload} or an iterable of (id, payload), ALL the items of the
        list: the manifest (item count and sha256 over the sorted ids and
        payloads) is written last and says "the list is complete".  Until it
        exists, claim and status raise ListIncomplete.

        Idempotent: after a crash midway, call again with the same items; the
        missing ones are written and the manifest follows.  A complete list
        called again with exactly its items does nothing.  With a manifest
        present, extra, missing or changed items raise ListComplete; without
        one, an id with a different payload raises ItemConflict, and so does an
        item in the table that is not in the list given (nothing is written
        in either case).  A payload over MAX_PAYLOAD_BYTES raises
        PayloadTooLarge.  Returns {'written': n, 'same': n}."""
        pairs = list(items.items()) if isinstance(items, dict) else list(items)
        if not pairs:
            raise ValueError('an empty item list is not a list')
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
        given = {i: bodies[i][0] for i in bodies}
        want = {'v': 1, 'n': len(given), 'sha256': digest_of(given)}
        man = self._read_manifest()
        if man is not None:
            if (man['n'], man['sha256']) != (want['n'], want['sha256']):
                raise ListComplete(f'list {self.list_id} is complete with {man["n"]} items; '
                                   f'the {want["n"]} items given differ from it; nothing written')
            self._bump('items_same', len(given))
            return {'written': 0, 'same': len(given)}
        have = self._base_items(refresh=True)
        extra = sorted(set(have) - set(given))
        if extra:
            raise ItemConflict(f'the table holds items that are not in the list given: '
                               f'{extra[:5]}; nothing written')
        for item_id, payload in given.items():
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
        r = self._put_once(self._name('manifest', 'list'), _dumps(want))
        if r == 'written':
            self._bump('manifests_written')
        else:
            man = self._read_manifest()
            if (man['n'], man['sha256']) != (want['n'], want['sha256']):
                raise ListComplete(f'list {self.list_id}: another manifest was written first '
                                   f'and differs from this one')
        have = self._base_items(refresh=True)
        if len(have) != want['n'] or digest_of(have) != want['sha256']:
            raise ListIncomplete(f'list {self.list_id}: concurrent write changed items while '
                                 f'writing manifest ({len(have)} present vs {want["n"]} expected)')
        self._verified = True          # we just wrote and verified the items and manifest
        return {'written': written, 'same': same}

    # ---- claim -------------------------------------------------------------
    def try_claim(self, item_id):
        """Try to take one item.  Returns (lease, reason): (Lease, 'won') or
        (Lease, 'takeover') when this call now owns it, else (None, 'held')
        when another lease is live or the item has a result, or (None, 'done')
        when the item had a result the seal did not show (now sealed).  Raises
        ClockSkew, writing nothing, when the node's clock is off (see
        skew_state()); that is an error and not a (None, ...) outcome so a
        worker cannot read it as "nothing left to do"."""
        check_id('item id', item_id)
        self._verify()
        self._guard('claim')
        return self._try_claim(item_id)

    def _try_claim(self, item_id):
        check_id('item id', item_id)
        self._verify()
        pk, sk = self._key('lease', item_id)
        now, mono = self.now_ms(), self.mono()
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
        maybe_landed = False                 # an earlier send in this call got no answer
        for _ in range(self.store.retries):
            st, r = self._ddb('update_item', False, **kw)
            if st == 'exists':
                # botocore resends a call whose reply was lost; if the first send
                # landed, the resend fails the condition against our own write.  Our
                # own retry after an 'unknown' answer can fail the same way, when the
                # first send landed late.  So after either, look: is the lease ours?
                if maybe_landed or self._sdk_retried(r):
                    row = self._get_lease_row(item_id)
                    if row and row['owner'] == self.owner and row['nonce'] == nonce:
                        attempt = row['attempt']
                        break
                self._bump('claims_lost')
                return None, 'held'
            if st == 'ok':
                attempt = _num((r.get('Attributes') or {}).get('a'))
                break
            # 'unknown': the update may have landed and its reply been lost.
            maybe_landed = True
            row = self._get_lease_row(item_id)
            if row and row['owner'] == self.owner and row['nonce'] == nonce:
                attempt = row['attempt']
                break
            self.store._sleep(0)
        if attempt is None:
            raise S3Transient(f'claim {item_id}: no answer after {self.store.retries} tries')
        # A takeover may have landed on an item whose result is already there
        # but whose seal never was.  Look, and seal it instead of running it.
        if attempt > 1:
            body = self.store.get_bytes(self._name('done', item_id))
            if body is not None:
                # A split's children are written after its result and before the seal, so a
                # node that was lost in between left them missing: write them now (the
                # result lists them), then seal.
                kids = (json.loads(body).get('split') or [])
                if kids:
                    self._write_children(item_id, kids)
                    self._bump('children_healed', len(kids))
                self._seal(item_id, [k['id'] for k in kids])
                self._bump('healed')
                return None, 'done'
        lease = Lease(self.list_id, item_id, self.owner, attempt, nonce, exp, now, mono)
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
    def _lease_update(self, lease, set_expr, expr_values, extra_names=None, require_live=False):
        """update_item on our own lease: only while still the owner with the
        same attempt and not sealed.  When require_live is True, also require
        #x > 0 so a late renew cannot resurrect an explicitly released lease."""
        pk, sk = self._key('lease', lease.item_id)
        vals = {':o': {'S': lease.owner}, ':a': {'N': str(lease.attempt)}}
        vals.update(expr_values)
        names = {'#o': 'o', '#a': 'a', '#x': 'x', '#f': 'f'}
        names.update(extra_names or {})
        cond = '#o = :o AND #a = :a AND attribute_not_exists(#f)'
        if require_live:
            cond += ' AND #x > :zero'
            vals[':zero'] = {'N': '0'}
        st, _ = self._ddb('update_item', True,
                          Key={'pk': {'S': pk}, 'sk': {'S': sk}},
                          UpdateExpression=set_expr,
                          ConditionExpression=cond,
                          ExpressionAttributeNames=names,
                          ExpressionAttributeValues=vals)
        return st == 'ok'

    def renew(self, lease):
        """Extend the lease by lease_s from now, only if this worker still owns
        it with the same attempt number.  True if extended.  False if the lease
        is lost (taken over, or the item has a result): the worker must stop,
        and lease.lost is set.  A call that cannot be answered raises
        S3Transient; the caller then treats the lease as unconfirmed (see
        trusted()).  If the node's clock is off by more than the limit, renew
        writes nothing, counts a refusal, sets lease.skewed and returns False:
        the owner must stop (the lease runs out by itself, or release() it).
        The lease is not lost in the table, so lease.lost stays False.  If
        the node's clock samples are all too old (an idle wait) a fresh one is
        taken first (see _fresh_state)."""
        if self.skew_limit_s is not None:
            st = self._fresh_state()           # a node that idled past the sample TTL asks again
            if st['status'] == 'skewed':
                self._bump('skew_refusals')
                lease.skewed = True
                return False
            if st['status'] == 'unknown':
                self._bump('skew_unknown')
        now, mono = self.now_ms(), self.mono()
        exp = now + self.lease_ms
        if self._lease_update(lease, 'SET #x = :x', {':x': {'N': str(exp)}}, require_live=True):
            lease.expires_ms, lease.confirmed_ms, lease.confirmed_mono = exp, now, mono
            self._bump('renewals')
            return True
        lease.lost = True
        self._bump('lost_leases')
        return False

    def release(self, lease, failed=False):
        """Give the item back now (expiry 0), e.g. on a clean stop.  Only if
        still the owner with the same attempt.  True if released.  failed=True
        also records this attempt number in the set `fs` of failed attempts;
        the failure count is the size of that set.  It is kept apart from the
        attempt number (which grows at every claim, failed or not), and adding
        the same attempt twice changes nothing, so a resend after a lost reply
        cannot count one failure twice."""
        if failed:
            ok = self._lease_update(lease, 'SET #x = :x ADD #fs :s',
                                    {':x': {'N': '0'}, ':s': {'NS': [str(lease.attempt)]}},
                                    {'#fs': 'fs'})
        else:
            ok = self._lease_update(lease, 'SET #x = :x', {':x': {'N': '0'}})
        if ok:
            lease.expires_ms = 0
            self._bump('releases')
            return True
        lease.lost = True
        return False

    def _age_ms(self, lease):
        """Age of the last confirmed renewal, the larger of what the monotonic
        clock and the wall clock say.  The monotonic clock cannot be set back
        by an NTP step, but it may stand still while a virtual machine is
        suspended; the wall clock jumps over a suspend.  Either one saying
        "old" is enough, so a step back never extends trust and a suspend
        never hides the age.  A step forward makes the owner stop early, which
        only costs a little work."""
        return max((self.mono() - lease.confirmed_mono) * 1000,
                   self.now_ms() - lease.confirmed_ms)

    def due(self, lease):
        """True when a renewal is due (a third of the lease has passed since
        the last confirmed one, by either clock)."""
        return self._age_ms(lease) >= self.lease_ms / 3

    def trusted(self, lease):
        """False once the last confirmed renewal is older than two thirds of
        the lease by either clock (see _age_ms), or the lease is known lost:
        stop working then, because another node may take the item soon (as
        s3_queue.py does).  Also False if the node's clock is skewed; when its
        samples are all too old this reads the table once to get a fresh one."""
        if self.skew_limit_s is not None:
            try:
                st = self._fresh_state(wait=False)   # may read the table once, if samples are stale
            except (S3Transient, DynamoPermanent):
                st = self.skew_state()         # cannot ask: renew will fail the same way
            if st['status'] == 'skewed':
                return False
        return (not lease.lost and not lease.skewed
                and self._age_ms(lease) < self.lease_ms * 2 / 3)

    # ---- finish ------------------------------------------------------------
    def finish(self, lease, result, program=None, *, complete, content_type=None, split=None):
        """Say the work on this item has ended.  `complete` is required: True
        only if the result is the whole answer for the item (the program ended
        normally AND says it covered everything: no time cap, no early stop).

        complete=True: write the result, write-once: 'written' when this call
        made it the result, 'exists' when another result was there first (the
        first result stands), then seal the lease.  The record carries item,
        owner, attempt, complete, the finish time and `program` (caller's dict,
        e.g. commit and binary sha256), plus `result` (any JSON; keep it small,
        or give the WorkList a results store: see below).
        Does not check that the lease is still held: a stale owner's result is
        accepted if it is first, and its attempt shows in the record.  Raises
        ItemTooLarge (nothing written) when the record does not fit one item.
        A throttled write raises S3Transient after about 3 s; the runner must
        keep its result and call finish again.

        complete=False: nothing is written and the item is NOT done.  The lease
        is given back and the item's failure count goes up (release(failed=
        True)), so the item can be claimed again.  Returns 'incomplete'.

        Large results (only with a results store, S3Results): a JSON result
        whose text is over the store's threshold, and any `bytes` or file
        (`os.PathLike`) result, is uploaded first and the record then holds
        `pointer` {s3_uri, sha256, size, attempt, owner, content_type} and
        `result` None.  The upload is checked (size, SHA-256) BEFORE the
        record is written; if it fails nothing is written and the error is
        raised (S3Transient: call finish again; the repeat meets its own
        object).  If the record then loses the race ('exists') the object is an
        orphan: harmless, never deleted here.  Without a store a bytes or file
        result is refused (ValueError) and large JSON stays inline.

        Splitting (only a list opened with splits > 0): `split` is a list of
        (suffix, payload) pairs, or {"id": suffix, "payload": ...} dicts.  The
        item's work is then covered by the child items `<item>.<suffix>`, not
        by this result.  The children are listed IN the done record, so the
        split and the result are one write-once record and cannot disagree:
        either the whole split exists or none of it does.  The child records
        (sk = child/<id>) are written after it and before the seal; a node lost
        in between leaves them missing, and the next claim of the item (it is
        not sealed) writes them from the record.  If another result was there
        first, that one stands, and ITS children (if any) are the ones written.
        Raises SplitRefused (nothing written) for more than MAX_SPLIT_CHILDREN
        children, a deeper split than `splits` allows, payloads over
        MAX_SPLIT_BYTES together, more items than `max_items`, or a bad suffix;
        PayloadTooLarge for one payload over MAX_PAYLOAD_BYTES."""
        if not isinstance(complete, bool):
            raise ValueError('finish needs complete=True or complete=False')
        if split is not None and not complete:
            raise ValueError('only a complete result can split the item')
        if not complete:
            self.release(lease, failed=True)
            self._bump('finish_incomplete')
            return 'incomplete'
        kids = None
        if split is not None:
            # A resend of a split whose record landed (the reply was lost) is the same split: take
            # the children from that record, so limits that moved since cannot refuse it.
            kids = self._own_split(lease)
            if kids is None:
                kids = self._plan_split(lease, split)
        pointer, inline = self._pointer_for(lease, result, content_type)
        st = self.skew_state()
        skew = (None if st['status'] == 'unknown' else
                {'estimate_s': round(st['estimate_s'], 3), 'bound_s': round(st['bound_s'], 3),
                 'samples': st['used']})
        rec = {'v': 1, 'list': self.list_id, 'item': lease.item_id,
               'owner': lease.owner, 'attempt': lease.attempt, 'complete': True,
               'finished_ms': self.now_ms(), 'skew': skew,
               'program': program, 'result': inline}
        if pointer is not None:
            rec['pointer'] = pointer
        if kids is not None:
            rec['split'] = kids
        out = self._put_once(self._name('done', lease.item_id), _dumps(rec))
        if out == 'exists' and self._is_our_record(lease, rec):
            out = 'written'                  # an earlier finish of ours landed (its read-back failed)
            self._bump('finish_resent')
        self._bump('finish_' + out)
        if pointer is not None:
            self._bump('pointer_written' if out == 'written' else 'pointer_orphaned')
        # The children that count are those of the record that stands: ours, or the one
        # that was there first.  They are written before the seal, never after it.
        stands = []
        if self.splits or kids is not None:
            stands = (kids or []) if out == 'written' else ((self.read_result(lease.item_id) or {}).get('split') or [])
            if stands:
                self._write_children(lease.item_id, stands)
                if out == 'written':
                    self._bump('splits_written')
        self._seal(lease.item_id, [k['id'] for k in stands])
        return out

    def _own_split(self, lease):
        """The children in this worker's own earlier done record of this attempt, or None."""
        rec = self.read_result(lease.item_id)
        if rec and rec.get('owner') == lease.owner and rec.get('attempt') == lease.attempt and rec.get('split'):
            return rec['split']
        return None

    def _plan_split(self, lease, split):
        """The children of a split as they go into the done record:
        [{"id", "payload", "depth"}, ...].  Raises SplitRefused or PayloadTooLarge."""
        if not self.splits:
            raise SplitRefused('this list does not allow splitting (it was opened with splits=0)')
        if not isinstance(split, (list, tuple)) or not split:
            raise SplitRefused('a split needs a non-empty list of children')
        if len(split) > MAX_SPLIT_CHILDREN:
            raise SplitRefused(f'a split may make at most {MAX_SPLIT_CHILDREN} children, not {len(split)}')
        known, _ = self._scan()              # fresh view: the depth and the item count come from it
        if lease.item_id not in known:
            raise SplitRefused(f'item {lease.item_id} is not in this list')
        depth = self.depth_of(lease.item_id) + 1
        if depth > self.splits:
            raise SplitRefused(f'item {lease.item_id} is already {depth - 1} splits deep; this list '
                               f'allows {self.splits}')
        kids, seen, total = [], set(), 0
        for ch in split:
            if isinstance(ch, dict):
                suffix, payload = ch.get('id'), ch.get('payload', {})
            else:
                try:
                    suffix, payload = ch
                except (TypeError, ValueError):
                    raise SplitRefused('a child is (suffix, payload) or {"id": suffix, "payload": ...}')
            if not isinstance(suffix, str) or not _SUFFIX_OK.match(suffix):
                raise SplitRefused(f'child suffix {suffix!r} must be 1 to 32 of A-Z a-z 0-9 _ -')
            cid = f'{lease.item_id}.{suffix}'
            check_id('item id', cid)
            if cid in seen:
                raise SplitRefused(f'child {cid} is given twice')
            seen.add(cid)
            enc = _dumps(payload)
            if len(enc) > MAX_PAYLOAD_BYTES:
                raise PayloadTooLarge(f'child {cid}: payload is {len(enc)} bytes (limit {MAX_PAYLOAD_BYTES}); '
                                      'nothing was written')
            total += len(enc)
            kids.append({'id': cid, 'payload': payload, 'depth': depth})
        if total > MAX_SPLIT_BYTES:
            raise SplitRefused(f'the children together are {total} bytes (limit {MAX_SPLIT_BYTES})')
        # A child id is a fresh name.  The exception is this very split sent again (the first send landed,
        # its answer was lost): its children exist already, with this item as their parent.
        with self._lock:
            mine = {c for c, k in self._kids.items() if k[1] == lease.item_id}
        clash = sorted(c['id'] for c in kids if c['id'] in known and c['id'] not in mine)
        if clash:
            raise SplitRefused(f'items {clash[:3]} exist already')
        if self.max_items is not None and len(known) + len([c for c in kids if c['id'] not in known]) > self.max_items:
            raise SplitRefused(f'the list has {len(known)} items; {len(kids)} more would pass the limit '
                               f'of {self.max_items}')
        return kids

    def _write_children(self, parent, kids):
        """Write the child records of a split (write-once, so repeating is safe)."""
        for k in kids:
            body = _dumps({'id': k['id'], 'payload': k['payload'], 'parent': parent, 'depth': k['depth']})
            r = self._put_once(self._name('child', k['id']), body)
            with self._lock:
                self._kids[k['id']] = (k['payload'], parent, k['depth'])
            if r == 'written':
                self._bump('children_written')
            else:
                have = json.loads(self.store.get_bytes(self._name('child', k['id'])))
                if _dumps(have['payload']) != _dumps(k['payload']) or have.get('parent') != parent:
                    raise ItemConflict(f'child {k["id"]} exists with a different payload or parent')

    def _pointer_for(self, lease, result, content_type):
        """(pointer, inline result).  Uploads when the result is large (or
        bytes or a file); the pointer is None when it stays inline."""
        blob = isinstance(result, (bytes, bytearray, memoryview, os.PathLike))
        if self.results is None:
            if blob:
                raise ValueError('a bytes or file result needs a results store (S3Results)')
            return None, result
        if blob:
            source, ctype = result, content_type or OCTET_TYPE
        else:
            source = _dumps(result)
            if len(source) <= self.results.threshold:
                return None, result
            ctype = JSON_TYPE
        ptr = self.results.upload(self.list_id, lease.item_id, lease.attempt, lease.owner,
                                  source, ctype)
        return ptr, None

    def _seal(self, item_id, kids=None):
        """Mark the lease record done so no one claims it; `kids` (ids of the children of a
        split item, already written) are named on it in the same write.  Best effort for
        trouble that may pass (throttling, timeouts): the item is still
        correct, the done record rules, and the next claim heals it.  A
        permanent error (access denied, no table) is raised: the result is
        already written, but the caller must hear that sealing is broken."""
        pk, sk = self._key('lease', item_id)
        expr = 'SET #f = :t'
        names, vals = {'#a': 'a', '#f': 'f'}, {':t': {'N': str(self.now_ms())}}
        if kids:
            expr += ', #k = :k'
            names['#k'] = 'ks'
            vals[':k'] = {'S': ','.join(kids)}
        try:
            st, _ = self._ddb('update_item', True, Key={'pk': {'S': pk}, 'sk': {'S': sk}},
                              UpdateExpression=expr,
                              ConditionExpression='attribute_exists(#a)',
                              ExpressionAttributeNames=names,
                              ExpressionAttributeValues=vals)
        except DynamoPermanent:
            raise
        except S3Transient:
            self._bump('seal_failed')
            return
        if st == 'ok':
            self._bump('seals')

    # ---- status and scanning ----------------------------------------------
    def _states(self, deep=False):
        items, leases = self._scan()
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
                                         row and row['expires_ms'], bool(row and row['sealed']),
                                         row['failures'] if row else 0)
            elif row is None:
                out[item_id] = ItemState(item_id, 'open')
            else:
                st = 'expired' if row['expires_ms'] < cut else 'leased'
                out[item_id] = ItemState(item_id, st, row['owner'], row['attempt'],
                                         row['expires_ms'], failures=row['failures'])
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
        """Scan for a claimable item and take it: open items first, then
        expired leases, each list starting at a random place so that many
        workers do not all try the same first item.  After
        _LOSSES_BEFORE_RESCAN lost claims in a row the scan is redone, because
        the snapshot is stale (a lost claim costs a write unit, a rescan about
        4 read units), at most _MAX_PASSES times.  Returns a Lease (with
        .payload set) or None when nothing is claimable right now.  Raises
        ClockSkew when the node's clock is off, before the scan and again before
        each claim (the scan itself takes clock samples)."""
        self._verify()
        self._guard('claim')
        for _ in range(_MAX_PASSES):
            states = self._states()                       # also brings fresh clock samples
            payloads = self.items()
            cand = []
            for kind in ('open', 'expired'):
                ids = [i for i, s in states.items() if s.state == kind]
                if ids:
                    k = self.rng.randrange(len(ids))
                    cand += ids[k:] + ids[:k]
            if not cand:
                return None
            lost = 0
            for item_id in cand:
                # The scan and every lost claim bring samples; a skewed verdict that
                # arrives only now must stop the claim, not follow it.
                self._guard('claim', count_unknown=False)
                lease = self._try_claim(item_id)[0]
                if lease:
                    lease.payload = payloads.get(item_id)
                    return lease
                lost += 1
                if lost >= _LOSSES_BEFORE_RESCAN:
                    break
            # the snapshot is stale: look again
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

    def _record_problem(self, rec):
        """Why a done record is not a finished answer, or None."""
        if rec.get('complete') is not True:
            return 'result is not complete'
        ptr = rec.get('pointer')
        if ptr is None:
            return None
        if self.results is None:
            return 'points to S3 but this WorkList has no results store'
        return self.results.check(ptr)

    def verify_results(self):
        """Check every pointer to S3: the object exists, has the recorded size
        and SHA-256 (read in chunks).  {'checked': n, 'problems': {item:
        reason}}.  Items without a done record are not its business (audit
        lists them).  A reason starting 'unreadable' means a read failed, not
        that the object is bad.  The claims step must call this (or audit())
        before it trusts a pointer.  Costs one S3 GET per pointer, streamed."""
        items, _ = self._scan()
        checked, problems = 0, {}
        for item_id in sorted(items):
            rec = self.read_result(item_id)
            if rec is None or rec.get('pointer') is None:
                continue
            checked += 1
            why = self._record_problem(rec)
            if why:
                problems[item_id] = why
        return {'checked': checked, 'problems': problems}

    def fetch_result(self, item_id):
        """The result of an item, or None if it has no done record.  Inline:
        the stored value.  Pointer: the object, checked for size and SHA-256
        (ResultCorrupt if wrong; S3Transient if unreadable); parsed JSON if its
        content type is JSON, else bytes."""
        rec = self.read_result(item_id)
        if rec is None:
            return None
        ptr = rec.get('pointer')
        if ptr is None:
            return rec['result']
        if self.results is None:
            raise ValueError('the result is in S3 and this WorkList has no results store')
        data = self.results.fetch(ptr)
        return json.loads(data) if ptr.get('content_type') == JSON_TYPE else data

    def audit(self, *, verify_pointers):
        """{'rows': [...], 'gaps': [...], 'reasons': {...}}.  One row per item that has a result:
        who wrote it, with which attempt, whether a later attempt existed
        (`superseded`: the owner who won the write had already lost its lease),
        `complete`, `program`, and whether the lease is sealed.  `gaps` lists
        the ids that are NOT a finished answer: no result at all, or a result
        whose `complete` is not true (a record written by someone else's code),
        or a pointer whose S3 object is missing, has another size or SHA-256,
        or could not be read (`reasons` says which, per id).  Reads every
        result body, so it costs about the total result size divided by 4 KB
        in read units, plus one streamed S3 GET per pointer unless
        verify_pointers is False (then pointers are listed unchecked).
        verify_pointers has no default: every caller must choose, because True
        reads every pointed-to object once, which is gigabytes for big sweeps."""
        items, leases = self._scan()
        rows, gaps, reasons = [], [], {}
        for item_id in sorted(items):
            rec = self.read_result(item_id)
            if rec is None:
                gaps.append(item_id)
                reasons[item_id] = 'no result'
                continue
            row = leases.get(item_id)
            last = row['attempt'] if row else rec['attempt']
            rows.append({'item': item_id, 'owner': rec['owner'], 'attempt': rec['attempt'],
                         'last_attempt': last, 'superseded': rec['attempt'] < last,
                         'complete': rec.get('complete') is True, 'skew': rec.get('skew'),
                         'program': rec.get('program'), 'sealed': bool(row and row['sealed']),
                         'pointer': rec.get('pointer'),
                         'split': [k['id'] for k in rec.get('split') or []]})
            why = (self._record_problem(rec) if verify_pointers or rec.get('pointer') is None
                   else (None if rec.get('complete') is True else 'result is not complete'))
            lost = [k['id'] for k in rec.get('split') or [] if k['id'] not in items]
            if lost and not why:         # a split whose children are not (yet) there is not a finished answer
                why = f'split into {len(lost)} children that are not there yet: {lost[:3]}'
            if why:
                gaps.append(item_id)
                reasons[item_id] = why
        return {'rows': rows, 'gaps': sorted(gaps), 'reasons': reasons}
