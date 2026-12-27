#!/usr/bin/env python3
"""DynamoPieceStore: the PieceStore of piece_store.py, kept in a DynamoDB
table instead of S3.  Used by the test-run piece mirror
(muse-resume/pipeline/piece_mirror.py) and cluster/audit_cell.py.

Why: on the nodes Ubuntu's apt botocore predates S3 conditional writes, so
s3_queue.py spawns the `aws` CLI for every call (measured about 9.7 s per
piece, about 3 calls).  DynamoDB's
conditional put (ConditionExpression='attribute_not_exists(pk)') works in
every botocore version, so each call runs in-process over a kept-open HTTPS
connection.  Only the low-level botocore client API is used (no boto3).

It is a subclass of PieceStore: everything above the four primitives
(_key, _put_once, _get_once and the list loop) is inherited unchanged, so the
rules that feed the proof are the same code: the four write outcomes
('written' | 'exists' | 'conflict' | 'unknown'), write-once with read-back,
identity checks against roots.json, and strict reads (only a true "not
found" is absent; everything else raises S3Transient).

Table (created outside this module): name pisot-pieces, key pk (String,
HASH) + sk (String, RANGE).  An object name 'pieces/<cell>/<rest>' becomes

  pk = 'pieces/<cell>'      one partition per cell
  sk = '<rest>'             e.g. 'out/<pid>.json', 'data/<pid>/<attempt>/q.txt.gz'

so list_names('pieces/<cell>/out') is one Query: pk = ... AND begins_with(sk,
'out/'), paginated with LastEvaluatedKey.  A name that is not under
'pieces/<cell>/' goes to pk '_' with the whole name as sk.  The record bytes
are one binary attribute 'b'.  Nothing here ever deletes an item (node
identities may not).

namespace (optional, e.g. 'test-runs/<run id>') goes in front of every pk:
pk = '<namespace>/pieces/<cell>'.  Object names, data keys inside records and
list_names() results stay exactly as without it, so the same records read
back the same way; only the partition differs.  Runs with different ids never
meet.  The SAME id is one run: a restart, or test.sh --run-id X used again,
continues it, and records written by an earlier launch count as this run's
(nothing can be deleted to make room).  So a passing audit says the stored
records cover the cell, not that the latest launch wrote them; a test of the
mirror itself needs a fresh run id.

Errors:
  ConditionalCheckFailedException      the item exists            -> 'exists'
  throttling (ProvisionedThroughputExceededException, ThrottlingException,
    RequestLimitExceeded, ...)         request was rejected unexecuted
                                                                  -> 'conflict' (retry)
  5xx, timeouts, connection errors     outcome unclear            -> 'unknown' (write)
                                                                  /  S3Transient (read)
  AccessDenied, ResourceNotFound, validation, any other 4xx
                                       will not fix itself        -> S3Transient with
                                       .permanent set: raised at once, never retried,
                                       never read as absent
Retries use jittered exponential backoff and are bounded by `retries`.

Threads: one store (and its one botocore client) may be used by several
threads at once, as the piece mirror's writers do.  Counters change only
under a lock (PieceStore._bump) and the per-cell roots.json cache is filled
by one strict read.  pushback() (throttling replies plus botocore's own
retries) lets a caller slow down when the table pushes back.

An item over 400 KB raises ItemTooLarge (a ValueError) before it is written:
no write happens before the size check (commit_out may first read the cell's
roots.json, once per cell, for its identity check).
The piece mirror relies on that: it first tries a finished piece as one
version 2 out record (data files inline, base64), and only when that record
raises ItemTooLarge writes the version 1 way (data items, then the record).
"""
import os, random, re, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from piece_store import PieceStore, S3Transient, _client_error_code  # noqa: E402

DEFAULT_TABLE = 'pisot-pieces'
DEFAULT_REGION = 'us-east-1'
# DynamoDB item limit is 400 KB (409600 bytes), counting key and attribute names.
MAX_ITEM_BYTES = 400 * 1024
_ATTR = 'b'
_NAMESPACE_OK = re.compile(r'^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$')

_EXISTS_CODES = {'ConditionalCheckFailedException'}
_THROTTLE_CODES = {'ProvisionedThroughputExceededException', 'ThrottlingException',
                   'Throttling', 'ThrottledException', 'RequestLimitExceeded',
                   'RequestThrottled', 'TooManyRequestsException'}
_SERVER_CODES = {'InternalServerError', 'InternalFailure', 'ServiceUnavailable',
                 'ServiceUnavailableException', 'RequestTimeout', 'RequestTimeoutException'}
# botocore errors that retrying cannot fix: a malformed request, or no usable
# credentials or region on this machine.
_PERMANENT_NAMES = {'ParamValidationError', 'NoCredentialsError',
                    'PartialCredentialsError', 'NoRegionError'}


def make_client(region, connect_timeout=3, read_timeout=5, max_pool_connections=10, total_sends=None):
    """The low-level DynamoDB client of one region, as DynamoPieceStore builds it."""
    # Imported here so the module loads on a machine without botocore.
    import botocore.session
    from botocore.config import Config
    # Unchanged default: botocore's legacy `max_attempts: 3` means 3 RETRIES, so up to 4 sends.
    # total_sends=1 is one send, no hidden resend (a resend that lands a write the first send
    # already made costs units again).
    retries = ({'mode': 'standard', 'max_attempts': 3} if total_sends is None
               else {'mode': 'standard', 'total_max_attempts': int(total_sends)})
    cfg = Config(connect_timeout=connect_timeout, read_timeout=read_timeout,
                 retries=retries, max_pool_connections=max_pool_connections)
    return botocore.session.get_session().create_client('dynamodb', region_name=region, config=cfg)


class DynamoPermanent(S3Transient):
    """A DynamoDB error that will not fix itself (access denied, missing
    table, validation).  Is an S3Transient so existing callers still catch it,
    but it is raised at once instead of being retried."""
    permanent = True


class ItemTooLarge(ValueError):
    """The object does not fit in one DynamoDB item (400 KB); nothing was
    written.  A ValueError, as before; its own class so a caller can tell it
    from a malformed record."""
    def __init__(self, name, size):
        super().__init__(f'{name}: {size} bytes does not fit in one DynamoDB item '
                         f'(limit {MAX_ITEM_BYTES}); nothing was written')
        self.name, self.size = name, size


def classify_dynamo_error(exc):
    """'exists' | 'throttled' | 'transient' | 'permanent' for an exception
    from a DynamoDB call.  An exception without an error response (timeout,
    connection error) is 'transient'."""
    code, status = _client_error_code(exc)
    if code in _EXISTS_CODES:
        return 'exists'
    if code in _THROTTLE_CODES or status == 429:
        return 'throttled'
    if code in _SERVER_CODES or (isinstance(status, int) and status >= 500):
        return 'transient'
    if code is None and status is None:
        return 'permanent' if type(exc).__name__ in _PERMANENT_NAMES else 'transient'
    return 'permanent'


def split_name(name):
    """(pk, sk) of an object name.  'pieces/<cell>/<rest>' -> ('pieces/<cell>',
    '<rest>'); any other name -> ('_', name)."""
    parts = name.split('/')
    if len(parts) >= 3 and parts[0] == 'pieces' and parts[1] and all(parts[2:]):
        return f'pieces/{parts[1]}', '/'.join(parts[2:])
    if not name or name.endswith('/') or '//' in name:
        raise ValueError(f'object name {name!r} is not usable as a key')
    return '_', name


def item_bytes(pk, sk, body):
    """Size DynamoDB counts for the item: key and attribute names plus values."""
    return (len(pk.encode()) + len(sk.encode()) + len('pk') + len('sk')
            + len(_ATTR) + len(body))


class DynamoPieceStore(PieceStore):
    def __init__(self, table=None, region=None, client=None, retries=5, backoff=0.25,
                 host=None, max_backoff=4.0, connect_timeout=3, read_timeout=5,
                 max_pool_connections=10, namespace='', total_sends=None, blob_store=None):
        super().__init__(None, retries=retries, backoff=backoff, host=host or '',
                         blob_store=blob_store)
        if namespace and not _NAMESPACE_OK.match(namespace):
            raise ValueError(f'namespace {namespace!r}: use segments of letters, digits, '
                             f'".", "_" or "-" joined by "/", e.g. test-runs/r1')
        self.namespace = namespace or ''
        self.table = table or os.environ.get('PISOT_PIECES_TABLE') or DEFAULT_TABLE
        self.region = region or os.environ.get('PISOT_PIECES_REGION') or DEFAULT_REGION
        self.max_backoff = float(max_backoff)
        self.counters['throttled'] = 0
        self.counters['sdk_retried'] = 0
        # One botocore client serves every thread that uses this store
        # (botocore clients are safe to share for requests); each thread
        # holds at most one connection at a time, so max_pool_connections
        # must be at least the number of threads making calls at once, or
        # urllib3 opens throwaway connections and logs a warning.
        self.max_pool_connections = int(max_pool_connections)
        if client is None:
            client = make_client(self.region, connect_timeout, read_timeout,
                                 max_pool_connections, total_sends)
        self.ddb = client

    # ---- transport --------------------------------------------------------
    def _pk(self, pk):
        return f'{self.namespace}/{pk}' if self.namespace else pk

    def _key(self, name):
        pk, sk = split_name(name)
        return self._pk(pk), sk

    def delay(self, i):
        """Seconds to wait after failed try i: exponential, capped, half of it
        random, so nodes that were throttled together do not retry together."""
        top = min(self.max_backoff, self.backoff * (2 ** i))
        return top / 2 + random.uniform(0, top / 2)

    def _sleep(self, i):
        if self.backoff > 0:
            time.sleep(self.delay(i))

    def put_if_absent(self, name, body, content_type='application/json'):
        """As PieceStore.put_if_absent ('written' | 'exists' | 'conflict' |
        'unknown'), on DynamoDB.  Raises ItemTooLarge (a ValueError) for a
        record that does not fit in one item (nothing is truncated) and
        DynamoPermanent for an error that retrying cannot fix.  content_type
        is not stored."""
        body = bytes(body)
        pk, sk = self._key(name)
        size = item_bytes(pk, sk, body)
        if size > MAX_ITEM_BYTES:
            raise ItemTooLarge(name, size)
        return super().put_if_absent(name, body, content_type)

    def _note_sdk_retries(self, resp):
        """Count the retries botocore made inside one call (its own throttling
        and 5xx retries, which never reach this module as errors), so a
        caller can see the table pushing back before a call fails."""
        try:
            n = int(((resp or {}).get('ResponseMetadata') or {}).get('RetryAttempts') or 0)
        except (AttributeError, TypeError, ValueError):
            return
        if n > 0:
            self._bump('sdk_retried', n)

    def pushback(self):
        """Throttling replies seen so far plus botocore's own retries: only
        ever grows.  The piece mirror backs off when it grows."""
        c = self.counters
        return c.get('throttled', 0) + c.get('sdk_retried', 0)

    def _put_once(self, key, body, content_type):
        pk, sk = key
        try:
            r = self.ddb.put_item(TableName=self.table,
                                  Item={'pk': {'S': pk}, 'sk': {'S': sk}, _ATTR: {'B': body}},
                                  ConditionExpression='attribute_not_exists(pk)')
            self._note_sdk_retries(r)
            return 'written'
        except Exception as e:
            self._note_sdk_retries(getattr(e, 'response', None))
            kind = classify_dynamo_error(e)
            if kind == 'exists':
                return 'exists'
            if kind == 'throttled':
                self._bump('throttled')
                return 'conflict'
            if kind == 'permanent':
                raise DynamoPermanent(f'put {pk}/{sk}: {e!r}') from e
            return 'unknown'

    def get_bytes(self, name):
        """Bytes of the object, None only if DynamoDB says there is no such
        item.  A permanent error raises DynamoPermanent at once; any other
        failure is retried, then raises S3Transient."""
        key = self._key(name)
        last = None
        for i in range(self.retries):
            try:
                return self._get_once(key)
            except DynamoPermanent:
                raise
            except S3Transient as e:
                last = e
                self._bump('read_transient')
                if i + 1 < self.retries:
                    self._sleep(i)
        raise last

    def _get_once(self, key):
        pk, sk = key
        try:
            r = self.ddb.get_item(TableName=self.table,
                                  Key={'pk': {'S': pk}, 'sk': {'S': sk}},
                                  ConsistentRead=True)
        except Exception as e:
            kind = classify_dynamo_error(e)
            if kind == 'throttled':
                self._bump('throttled')
            cls = DynamoPermanent if kind == 'permanent' else S3Transient
            raise cls(f'get {pk}/{sk}: {e!r}') from e
        item = r.get('Item')
        if not item:
            return None                       # the one true "not found"
        attr = item.get(_ATTR)
        if not isinstance(attr, dict) or not isinstance(attr.get('B'), (bytes, bytearray)):
            raise DynamoPermanent(f'get {pk}/{sk}: item has no binary attribute {_ATTR!r}')
        return bytes(attr['B'])

    def list_names(self, sub):
        """All object names under <sub>/ (a cell's sub-folder such as
        'pieces/<cell>/out', or 'pieces/<cell>' for the whole cell), by Query
        with LastEvaluatedKey pagination.  A failed page raises: a partial list
        must never look like the whole one."""
        parts = sub.rstrip('/').split('/')
        if parts[0] == 'pieces':
            if len(parts) < 2 or not all(parts):
                raise ValueError(f'cannot list {sub!r}: name a cell, e.g. pieces/<cell>/out')
            base = f'pieces/{parts[1]}'
            sk_prefix = '/'.join(parts[2:]) + '/' if len(parts) > 2 else ''
        else:
            base, sk_prefix = '_', '/'.join(parts) + '/'
        pk = self._pk(base)
        names, start = [], None
        while True:
            for i in range(self.retries):
                try:
                    r = self._query_page(pk, sk_prefix, start)
                    break
                except DynamoPermanent:
                    raise
                except S3Transient:
                    self._bump('read_transient')
                    if i + 1 >= self.retries:
                        raise
                    self._sleep(i)
            for it in r.get('Items', []):
                s = it['sk']['S']
                names.append(s if base == '_' else f'{base}/{s}')
            start = r.get('LastEvaluatedKey')
            if not start:
                return names

    def _query_page(self, pk, sk_prefix, start):
        kw = {'TableName': self.table, 'ConsistentRead': True,
              'ProjectionExpression': '#p, #s',
              'ExpressionAttributeNames': {'#p': 'pk', '#s': 'sk'},
              'ExpressionAttributeValues': {':p': {'S': pk}}}
        if sk_prefix:
            kw['KeyConditionExpression'] = '#p = :p AND begins_with(#s, :s)'
            kw['ExpressionAttributeValues'][':s'] = {'S': sk_prefix}
        else:
            kw['KeyConditionExpression'] = '#p = :p'
        if start:
            kw['ExclusiveStartKey'] = start
        try:
            return self.ddb.query(**kw)
        except Exception as e:
            kind = classify_dynamo_error(e)
            if kind == 'throttled':
                self._bump('throttled')
            cls = DynamoPermanent if kind == 'permanent' else S3Transient
            raise cls(f'list {pk}/{sk_prefix}: {e!r}') from e
