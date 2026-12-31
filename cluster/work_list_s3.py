#!/usr/bin/env python3
"""S3Results: the S3 side of large results of a WorkList (docs/SHARED_WORK_LIST.md,
"Large results").  A result over about 50 KB does not fit the small DynamoDB
record, so its bytes go to S3 and the done record carries a pointer:

  {"s3_uri", "sha256", "size", "attempt", "owner", "content_type"}

Used by work-list jobs that ask for it (`--big-results s3`, cluster/node/work_list_runner.py
make_list), off by default and not yet tried on a real node.

Order of a write (WorkList.finish does the second and third step):
  1. upload the bytes to a key that belongs to ONE (list, item, attempt, hash);
     conditional create (IfNoneMatch='*'), S3 itself checks the SHA-256;
  2. ask S3 for the size of what it now holds (head_object) and compare;
  3. only then write the done record (write-once) with the pointer.
If step 1 or 2 fails, no record is written.  If step 3 fails or loses the
race, the object stays: nobody reads it, and nothing here deletes anything
(the node role is given no delete right on this prefix).  An object left behind is harmless and can be removed
later by a person with the right to.

Reads are checked, never trusted: fetch() and check() read the object in
chunks, count the bytes and hash them, and compare both with the pointer.  A
pointer whose address is outside this store's own prefix is refused.

Where the objects go comes from the constructor (a URI `s3://<bucket>/<prefix>`)
or from the environment variable named ENV_URI; this file holds no bucket name.
The client is injectable.  Without one, make_client() builds a boto3 client and
REQUIRES a botocore that knows conditional puts; there is no fallback to the
aws command (the work list never shells out).

Not built here: multipart upload (a single put_object holds at most
max_put_bytes, 5 GiB by default; a larger result is refused with ResultTooLarge
before anything is sent), downloads straight to a file, removing objects.
"""
import base64, hashlib, os, re, sys, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import s3_queue  # noqa: E402  (for import_facts)
from piece_store import (S3Transient, _client_absent, _client_error_code,  # noqa: E402
                         classify_client_error)

LARGE_RESULT_BYTES = 50_000          # results above this go to S3
MAX_PUT_BYTES = 5 * 1024 ** 3        # one put_object; S3's own limit for a single request
CHUNK = 1 << 20
ENV_URI = 'WORKLIST_RESULTS_URI'
JSON_TYPE = 'application/json'
OCTET_TYPE = 'application/octet-stream'
_ID_OK = re.compile(r'^[A-Za-z0-9._-]{1,128}$')
_URI = re.compile(r'^s3://([^/\s]+)(?:/(.*))?$')
_THROTTLE_CODES = {'SlowDown', 'Throttling', 'ThrottlingException', 'RequestLimitExceeded',
                   'TooManyRequestsException', '503', '429'}
FORBIDDEN = 'missing or no permission to tell (403)'
COUNTER_NAMES = ('uploads', 'put_calls', 'put_retries', 'readbacks', 'heads', 'gets',
                 'bytes_up', 'bytes_down')


class ResultStoreError(RuntimeError):
    """Will not fix itself: bad setting, access denied, S3 holds something
    other than what was sent.  Nothing was written to the done record."""


class ResultTooLarge(ValueError):
    """The result is over max_put_bytes.  Nothing was sent."""


class ResultCorrupt(RuntimeError):
    """The object a pointer names is missing, has another size or another
    SHA-256 than the pointer says, or lies outside this store."""


def make_client():
    """A boto3 S3 client that can do conditional puts with a checksum, or a
    ResultStoreError.  Never falls back to the aws command."""
    try:
        import boto3
        from botocore.config import Config
    except ImportError as e:
        # Say why: the bare message left a whole fleet's failure unexplained.
        raise ResultStoreError('boto3 is needed for the S3 result store (no aws command '
                               f'fallback is used): {type(e).__name__}: {e}; '
                               f'{s3_queue.import_facts()}') from e
    client = boto3.client('s3', config=Config(
        connect_timeout=15, read_timeout=60,
        retries={'mode': 'standard', 'total_max_attempts': 2}))
    try:
        members = client._service_model.operation_model('PutObject').input_shape.members
        ok = 'IfNoneMatch' in members and 'ChecksumSHA256' in members
    except Exception:
        ok = False
    if not ok:
        raise ResultStoreError('this botocore cannot do conditional puts with a checksum '
                               '(IfNoneMatch, ChecksumSHA256); upgrade botocore. The aws '
                               'command is not used as a fallback')
    return client


def _forbidden(exc):
    """True for S3's 403.  Real S3 also answers 403, not 404, for a key that
    is not there when the role may not list the bucket, so a 403 on a read
    cannot say "missing" or "no right"."""
    code, status = _client_error_code(exc)
    return status == 403 or code in ('AccessDenied', '403')


def _check_id(what, value):
    if not isinstance(value, str) or not _ID_OK.match(value):
        raise ValueError(f'{what}: {value!r} is not 1 to 128 of A-Z a-z 0-9 . _ -')


class S3Results:
    """Large results of one or more lists under one S3 prefix.

    uri            s3://<bucket>/<prefix>; every key made here is below the prefix
    client         an S3 client with put_object, head_object, get_object
                   (tests pass a fake); default make_client()
    threshold      JSON results longer than this many bytes go to S3
    max_put_bytes  largest single upload; above it ResultTooLarge
    retries        tries for a throttled or unknown call before S3Transient
    backoff, sleep wait between tries: backoff * try number seconds
    chunk          size of one read when hashing a file or an object
    """

    def __init__(self, uri, client=None, *, threshold=LARGE_RESULT_BYTES,
                 max_put_bytes=MAX_PUT_BYTES, retries=3, backoff=0.5, sleep=None, chunk=CHUNK):
        m = _URI.match(uri) if isinstance(uri, str) else None
        if not m:
            raise ValueError(f'results location must look like s3://<bucket>/<prefix>, got {uri!r}')
        if threshold < 0 or max_put_bytes <= 0 or retries < 1 or chunk < 1:
            raise ValueError('threshold, max_put_bytes, retries and chunk are out of range')
        self.bucket, self.prefix = m.group(1), (m.group(2) or '').strip('/')
        self.client = client if client is not None else make_client()
        self.threshold, self.max_put_bytes = int(threshold), int(max_put_bytes)
        self.retries, self.backoff, self.chunk = int(retries), backoff, int(chunk)
        self._sleep = sleep or time.sleep
        self.counters = {k: 0 for k in COUNTER_NAMES}
        self._lock = threading.Lock()

    @classmethod
    def from_env(cls, env=None, client=None, **kw):
        env = os.environ if env is None else env
        uri = env.get(ENV_URI)
        if not uri:
            raise ResultStoreError(f'set {ENV_URI} to s3://<bucket>/<prefix> (or pass the '
                                   'location to S3Results)')
        return cls(uri, client=client, **kw)

    def _bump(self, k, v=1):
        with self._lock:
            self.counters[k] += v

    def _wait(self, i):
        if self.backoff > 0:
            self._sleep(self.backoff * (i + 1))

    # ---- addresses ---------------------------------------------------------
    def key_for(self, list_id, item_id, attempt, sha256):
        """One key per list, item, attempt and content: two attempts never
        share a key, and a repeat of the same upload meets its own object."""
        _check_id('list id', list_id)
        _check_id('item id', item_id)
        if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt < 1:
            raise ValueError('attempt must be a positive integer')
        tail = f'wl.{list_id}/{item_id}/a{attempt}-{sha256[:16]}'
        return f'{self.prefix}/{tail}' if self.prefix else tail

    def uri_of(self, key):
        return f's3://{self.bucket}/{key}'

    def _key_of(self, uri):
        """The key a pointer address names, or None if it is not ours."""
        base = f's3://{self.bucket}/'
        if not isinstance(uri, str) or not uri.startswith(base):
            return None
        key = uri[len(base):]
        under = f'{self.prefix}/' if self.prefix else ''
        if not key.startswith(under) or '..' in key.split('/') or len(key) == len(under):
            return None
        return key

    # ---- upload ------------------------------------------------------------
    def _measure(self, source):
        """(size, sha256 hex) of bytes or of the file at a path, hashed while
        reading it in chunks.  Refuses over max_put_bytes before the rest of a
        file is read."""
        h, n = hashlib.sha256(), 0
        if isinstance(source, (bytes, bytearray, memoryview)):
            view = memoryview(source)
            if len(view) > self.max_put_bytes:
                raise ResultTooLarge(self._too_large(len(view)))
            for i in range(0, len(view), self.chunk):
                h.update(view[i:i + self.chunk])
            return len(view), h.hexdigest()
        if os.path.getsize(source) > self.max_put_bytes:
            raise ResultTooLarge(self._too_large(os.path.getsize(source)))
        with open(source, 'rb') as f:
            while True:
                part = f.read(self.chunk)
                if not part:
                    break
                n += len(part)
                if n > self.max_put_bytes:
                    raise ResultTooLarge(self._too_large(n))
                h.update(part)
        return n, h.hexdigest()

    def _too_large(self, n):
        return (f'{n} bytes is over the single-upload limit of {self.max_put_bytes}; '
                'multipart upload is not built')

    def upload(self, list_id, item_id, attempt, owner, source, content_type=OCTET_TYPE):
        """Store `source` (bytes, or the path of a file) and return its pointer.
        Raises ResultTooLarge, ResultStoreError (will not fix itself),
        S3Transient (try the whole call again) or OSError (file unreadable).
        On any raise the caller must NOT write a done record."""
        size, sha = self._measure(source)
        key = self.key_for(list_id, item_id, attempt, sha)
        ptr = {'s3_uri': self.uri_of(key), 'sha256': sha, 'size': size, 'attempt': attempt,
               'owner': owner, 'content_type': content_type}
        self._put_until_there(key, source, size, sha, content_type)
        self._check_size(key, size)
        self._bump('uploads')
        self._bump('bytes_up', size)
        return ptr

    def _put_until_there(self, key, source, size, sha, content_type):
        """put_object until S3 holds the bytes, or raise.  A reply lost after
        the object landed, a 412 on our own key and a 5xx are all settled by
        reading the object back and comparing size and SHA-256."""
        digest = base64.b64encode(bytes.fromhex(sha)).decode()
        last = 'no attempt made'
        for i in range(self.retries):
            if i:
                self._bump('put_retries')
                self._wait(i - 1)
            outcome = self._put_once(key, source, content_type, digest)
            if outcome == 'written':
                return
            if outcome in ('exists', 'unknown'):
                rb = self._readback(key, size, sha, outcome=outcome)
                if rb == 'match':
                    return
                if rb == 'differs':
                    raise ResultStoreError(f'S3 already holds other bytes at {self.uri_of(key)}')
                last = f'put {outcome}, read-back {rb}'
            else:
                last = outcome
        raise S3Transient(f'upload {self.uri_of(key)}: gave up after {self.retries} tries ({last})')

    def _put_once(self, key, source, content_type, digest):
        """'written' | 'exists' | 'unknown' | 'throttled' | 'conflict'; a
        permanent S3 error raises ResultStoreError.  A file that cannot be
        opened raises OSError from here (it is ours, not S3's)."""
        self._bump('put_calls')
        if isinstance(source, (bytes, bytearray, memoryview)):
            return self._send(key, bytes(source), content_type, digest)
        with open(source, 'rb') as f:
            return self._send(key, f, content_type, digest)

    def _send(self, key, body, content_type, digest):
        try:
            self.client.put_object(Bucket=self.bucket, Key=key, Body=body,
                                   ContentType=content_type, IfNoneMatch='*',
                                   ChecksumSHA256=digest)
            return 'written'
        except Exception as e:
            code, status = _client_error_code(e)
            kind = classify_client_error(e)
            if kind in ('exists', 'conflict'):
                return kind
            if code is None:
                return 'unknown'                        # timeout, dropped connection
            if code in _THROTTLE_CODES or status in (429, 503):
                return 'throttled'
            if status == 408 or (isinstance(status, int) and status >= 500):
                return 'unknown'
            raise ResultStoreError(f'put {self.uri_of(key)}: {code} (status {status})') from e

    def _readback(self, key, size, sha, outcome='exists'):
        """'match' | 'absent' | 'differs' | 'unreadable'."""
        self._bump('readbacks')
        self._bump('heads')
        try:
            head = self.client.head_object(Bucket=self.bucket, Key=key)
        except Exception as e:
            if _forbidden(e):
                if outcome == 'unknown':
                    # On roles without s3:ListBucket, S3 returns 403 for an absent key;
                    # after an ambiguous put timeout/5xx, treat as absent so put retries.
                    return 'absent'
                raise ResultStoreError(f'cannot read back {self.uri_of(key)}: {FORBIDDEN}') from e
            return 'absent' if _client_absent(e) else 'unreadable'
        if head.get('ContentLength') != size:
            return 'differs'
        status, detail, _ = self._scan(key, size, sha, keep=False)
        if status == 'forbidden':
            raise ResultStoreError(f'cannot read back {self.uri_of(key)}: {detail}')
        return {'ok': 'match', 'missing': 'absent', 'unreadable': 'unreadable'}.get(status, 'differs')

    def _check_size(self, key, size):
        """head_object after the upload: S3 must hold exactly `size` bytes."""
        for i in range(self.retries):
            self._bump('heads')
            try:
                head = self.client.head_object(Bucket=self.bucket, Key=key)
            except Exception as e:
                if _client_absent(e):
                    raise ResultStoreError(f'{self.uri_of(key)} is missing right after the '
                                           'upload') from e
                if _forbidden(e):
                    raise ResultStoreError(f'cannot check {self.uri_of(key)} after the upload: '
                                           f'{FORBIDDEN}') from e
                if i + 1 < self.retries:
                    self._wait(i)
                continue
            if head.get('ContentLength') != size:
                raise ResultStoreError(f'S3 holds {head.get("ContentLength")} bytes at '
                                       f'{self.uri_of(key)}, sent {size}')
            return
        raise S3Transient(f'head {self.uri_of(key)}: gave up after {self.retries} tries')

    # ---- read --------------------------------------------------------------
    def _scan(self, key, size, sha, keep):
        """Read an object in chunks.  Returns (status, detail, data) with
        status 'ok' | 'missing' | 'forbidden' | 'size' | 'sha' | 'unreadable'.  Stops
        reading as soon as more than `size` bytes have arrived."""
        self._bump('gets')
        try:
            body = self.client.get_object(Bucket=self.bucket, Key=key)['Body']
        except Exception as e:
            if _client_absent(e):
                return 'missing', 'object missing', None
            if _forbidden(e):
                return 'forbidden', FORBIDDEN, None
            return 'unreadable', f'unreadable ({_client_error_code(e)[0] or type(e).__name__})', None
        h, n, parts = hashlib.sha256(), 0, []
        try:
            while True:
                part = body.read(self.chunk)
                if not part:
                    break
                n += len(part)
                self._bump('bytes_down', len(part))
                if n > size:
                    return 'size', f'more than the {size} bytes recorded', None
                h.update(part)
                if keep:
                    parts.append(part)
        except Exception as e:
            return 'unreadable', f'unreadable ({_client_error_code(e)[0] or type(e).__name__})', None
        finally:
            close = getattr(body, 'close', None)
            if close:
                close()
        if n != size:
            return 'size', f'{n} bytes found, {size} recorded', None
        if h.hexdigest() != sha:
            return 'sha', 'sha256 differs from the pointer', None
        return 'ok', '', b''.join(parts)

    def _parse_pointer(self, ptr):
        """(key, size, sha) of a well-formed pointer, else a reason string."""
        if not isinstance(ptr, dict):
            return 'malformed pointer'
        size, sha = ptr.get('size'), ptr.get('sha256')
        if (not isinstance(size, int) or isinstance(size, bool) or size < 0
                or not isinstance(sha, str) or not re.fullmatch(r'[0-9a-f]{64}', sha)):
            return 'malformed pointer'
        key = self._key_of(ptr.get('s3_uri'))
        if key is None:
            return 'address is outside this results store'
        return key, size, sha

    def check(self, ptr):
        """None if the object named by the pointer exists with the recorded
        size and SHA-256, else a short reason.  Reads it in chunks, keeps
        nothing.  'unreadable ...' means undecided (a read failed), not
        corrupt."""
        parsed = self._parse_pointer(ptr)
        if isinstance(parsed, str):
            return parsed
        key, size, sha = parsed
        status, detail, _ = self._scan(key, size, sha, keep=False)
        return None if status == 'ok' else detail

    def fetch(self, ptr):
        """The bytes of the object, after checking size and SHA-256.  Raises
        ResultCorrupt (missing, wrong size, wrong hash, foreign address) or
        S3Transient (could not read it, try again)."""
        parsed = self._parse_pointer(ptr)
        if isinstance(parsed, str):
            raise ResultCorrupt(parsed)
        key, size, sha = parsed
        for i in range(self.retries):
            status, detail, data = self._scan(key, size, sha, keep=True)
            if status == 'ok':
                return data
            if status != 'unreadable':
                raise ResultCorrupt(f'{ptr["s3_uri"]}: {detail}')
            if i + 1 < self.retries:
                self._wait(i)
        raise S3Transient(f'read {ptr["s3_uri"]}: gave up after {self.retries} tries')
