#!/usr/bin/env python3
"""Lock-free atomic S3 work-stealing queue for multi-node Pisot cluster runs.

Uses S3 conditional PutObject (IfNoneMatch="*") to atomically claim tasks
across any number of concurrent EC2 / GCP nodes with zero central coordinator.
boto3 is used when it supports conditional writes; otherwise the aws CLI is
shelled out to for every call. On a node with PISOT_AWS_LIB=1, run.sh names the
folder of a pinned boto3 in PISOT_AWS_LIB_DIR (cluster/node/aws_lib.py).

Layout under s3://<bucket>/<prefix>/:
  done/<key>.json     completed task record
  claims/<key>.json   active lease {"host": ..., "ts": ..., "task": ...}
  ckpt/<key>.tar.gz   portable checkpoint of an unfinished task (ckpt_sync.py)
  ckpt/<key>.json     its progress metadata, written after the tarball

Leases: a claim is renewed by a heartbeat thread every lease_ttl/3 while this
process owns it, so long tasks are never mistaken for dead ones. A lease whose
ts is older than lease_ttl (owner preempted / crashed) may be stolen; the
steal is conditional on the ETag observed, so two stealers cannot both win.
"""
import uuid
import argparse, atexit, contextlib, functools, json, os, shutil, socket, subprocess, sys, tempfile, threading, time

# The pinned library goes first on this program's own path. Not PYTHONPATH: the aws
# command is a Python program too, and would load versions it does not support.
AWS_LIB_DIR = os.environ.get('PISOT_AWS_LIB_DIR', '')
if AWS_LIB_DIR and AWS_LIB_DIR not in sys.path:
    sys.path.insert(0, AWS_LIB_DIR)
# Say which way calls go and what they cost, on nodes where the setting is written down
# (0 or 1), so a run with the library can be compared with one without it.
REPORT = bool(os.environ.get('PISOT_AWS_LIB') or os.environ.get('PISOT_TEST_AWS_LIB'))

BOTO3_IMPORT_ERROR = ''     # why boto3 could not be imported, kept so the log can say it
try:
    import boto3
    from botocore.exceptions import ClientError
except Exception as _exc:  # pragma: no cover - CLI fallback
    boto3 = None
    ClientError = Exception
    BOTO3_IMPORT_ERROR = f'{type(_exc).__name__}: {_exc}'


def import_facts():
    """One line on where this program looks for boto3: its Python, the pinned folder and
    whether that folder is on the path. For the message that says boto3 is missing, which
    on its own never says why."""
    if not AWS_LIB_DIR:
        folder = 'PISOT_AWS_LIB_DIR not set'
    else:
        folder = (f'PISOT_AWS_LIB_DIR={AWS_LIB_DIR} ({"exists" if os.path.isdir(AWS_LIB_DIR) else "missing"}, '
                  f'{"on" if AWS_LIB_DIR in sys.path else "not on"} sys.path)')
    return f'python {sys.version.split()[0]} at {sys.executable}; {folder}'


def _client_error_info(exc):
    resp = getattr(exc, 'response', None) or {}
    code = str((resp.get('Error') or {}).get('Code') or '')
    status = (resp.get('ResponseMetadata') or {}).get('HTTPStatusCode')
    return code, status


def _is_transient_client_error(exc):
    if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
        return True
    code, status = _client_error_info(exc)
    if code in ('SlowDown', 'ServiceUnavailable', 'InternalError', 'RequestTimeout',
                'Throttling', 'ThrottlingException', '500', '503'):
        return True
    return isinstance(status, int) and (status >= 500 or status in (408, 429))


class S3Transient(Exception):
    """An S3 call timed out or failed in a way that says nothing about the
    object. Callers must not read it as "absent" or "not ours"."""


def _say(msg):
    print(f'[s3-queue] {msg}', file=sys.stderr, flush=True)


def _pinned():
    """Did boto3 come from the pinned folder?"""
    return bool(AWS_LIB_DIR) and os.path.abspath(boto3.__file__).startswith(
        os.path.abspath(AWS_LIB_DIR) + os.sep)


class _CallStats:
    """Count and time this program's S3 calls, for all its queues together. A call made
    inside another one is not counted twice."""

    def __init__(self):
        self.n, self.sec, self.slowest, self.how = 0, 0.0, 0.0, ''
        self._lock, self._local = threading.Lock(), threading.local()

    def timed(self, fn, *a, **kw):
        if getattr(self._local, 'inside', False):
            return fn(*a, **kw)
        self._local.inside, t0 = True, time.perf_counter()
        try:
            return fn(*a, **kw)
        finally:
            sec = time.perf_counter() - t0
            self._local.inside = False
            with self._lock:
                self.n, self.sec, self.slowest = self.n + 1, self.sec + sec, max(self.slowest, sec)

    def line(self):
        mean = 1000 * self.sec / self.n if self.n else 0.0
        return (f'{self.n} calls, {self.sec:.1f} s in total, mean {mean:.0f} ms, '
                f'slowest {1000 * self.slowest:.0f} ms')

    def report(self, how):
        """Log the way calls go now, and what they cost when the program ends."""
        self.how = how
        _say(f'S3 calls go through {how}')
        atexit.register(lambda: _say(f'{how}: {self.line()}'))


STATS = _CallStats()


def _timed(fn):
    @functools.wraps(fn)
    def call(self, *a, **kw):
        return STATS.timed(fn, self, *a, **kw)
    return call


def _aws_bin():
    return shutil.which('aws') or os.path.expanduser('~/.local/bin/aws')


def parse_s3_uri(uri):
    assert uri.startswith('s3://'), f'Invalid S3 URI: {uri}'
    rest = uri[5:].rstrip('/')
    parts = rest.split('/', 1)
    return parts[0], (parts[1] if len(parts) > 1 else '')


class S3WorkQueue:
    def __init__(self, s3_uri, lease_ttl=1800, host=None, client=None):
        self.bucket, self.prefix = parse_s3_uri(s3_uri)
        self.lease_ttl = int(lease_ttl)
        self.host = host or socket.gethostname()
        self._session = uuid.uuid4().hex
        self._owned = {}            # task_key -> claim s3 key
        self._renewed = {}          # task_key -> wall time of last confirmed renewal
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._hb = None
        if client is not None:
            self.s3 = client
            self.aws = None
        elif boto3 is not None:
            if _pinned():
                # About the limits the aws command had (15 to 30 s a call), so a call that
                # hangs cannot hold up the lease heartbeat; boto3's defaults allow minutes.
                # They limit silence, not the length of a large upload that keeps moving.
                from botocore.config import Config
                cand = boto3.client('s3', config=Config(
                    connect_timeout=15, read_timeout=15,
                    retries={'mode': 'standard', 'total_max_attempts': 2}))
            else:
                cand = boto3.client('s3')
            # Ubuntu 24.04's apt botocore predates S3 conditional writes
            # (IfNoneMatch / IfMatch on PutObject); fall back to aws CLI if missing.
            try:
                members = cand._service_model.operation_model('PutObject').input_shape.members
                has_cond = ('IfNoneMatch' in members) and ('IfMatch' in members)
            except Exception:
                has_cond = False
            if has_cond:
                self.s3 = cand
                self.aws = None
            else:
                _say(f'boto3 {boto3.__version__} from {os.path.dirname(boto3.__file__)} cannot do '
                     f'conditional writes (IfNoneMatch/IfMatch); using the aws command. {import_facts()}')
                self.s3 = None
                self.aws = _aws_bin()
                if not (self.aws and os.path.exists(self.aws)):
                    raise RuntimeError('botocore lacks IfNoneMatch/IfMatch and aws CLI unavailable')
        else:
            _say(f'boto3 could not be imported ({BOTO3_IMPORT_ERROR or "no error recorded"}); '
                 f'using the aws command. {import_facts()}')
            self.s3 = None
            self.aws = _aws_bin()
            if not (self.aws and os.path.exists(self.aws)):
                raise RuntimeError('neither boto3 nor aws CLI available for --s3-queue')
        if REPORT and client is None and not STATS.how:
            STATS.report('the aws command' if self.s3 is None else
                         f'boto3 {boto3.__version__}, ' + ('pinned' if _pinned() else 'from the system'))

    # ---- key helpers -----------------------------------------------------
    def _k(self, sub, key):
        return f'{self.prefix}/{sub}/{key}.json' if self.prefix else f'{sub}/{key}.json'

    def _payload(self, task_key):
        return json.dumps({'session': self._session, 'host': self.host, 'ts': int(time.time()),
                           'task': task_key}).encode('utf-8')

    # ---- transport -------------------------------------------------------
    @_timed
    def _list_keys(self, sub):
        """{task_key: last_modified} for sub/, paginated (no 1000-key cap)."""
        pfx = f'{self.prefix}/{sub}/' if self.prefix else f'{sub}/'
        out = {}
        if self.s3 is not None:
            token = None
            while True:
                kw = {'Bucket': self.bucket, 'Prefix': pfx}
                if token:
                    kw['ContinuationToken'] = token
                r = self.s3.list_objects_v2(**kw)
                for o in r.get('Contents', []):
                    name = os.path.basename(o['Key'])
                    if name.endswith('.json'):
                        out[name[:-5]] = o.get('LastModified')
                if not r.get('IsTruncated'):
                    return out
                token = r.get('NextContinuationToken')
        token = None
        while True:
            cmd = [self.aws, 's3api', 'list-objects-v2', '--bucket', self.bucket,
                   '--prefix', pfx, '--output', 'json']
            if token:
                cmd += ['--continuation-token', token]
            try:
                p = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
            except (OSError, subprocess.TimeoutExpired) as e:
                raise S3Transient(f'list {pfx}: {e!r}') from e
            if p.returncode != 0 or not p.stdout.strip():
                raise S3Transient(f'list {pfx}: rc={p.returncode} {(p.stderr or "").strip()[:200]}')
            r = json.loads(p.stdout)
            for o in r.get('Contents', []):
                name = os.path.basename(o['Key'])
                if name.endswith('.json'):
                    out[name[:-5]] = o.get('LastModified')
            if not r.get('IsTruncated'):
                return out
            token = r.get('NextContinuationToken')

    @_timed
    def _head(self, s3_key):
        """ETag if object exists, else None. Raises S3Transient on transient S3/network errors."""
        if self.s3 is not None:
            try:
                return self.s3.head_object(Bucket=self.bucket, Key=s3_key).get('ETag')
            except ClientError as e:
                if _is_transient_client_error(e):
                    raise S3Transient(f'head {s3_key}: {e!r}') from e
                return None
            except Exception as e:   # endpoint/read timeouts are not ClientError
                raise S3Transient(f'head {s3_key}: {e!r}') from e
        try:
            p = subprocess.run(
                [self.aws, 's3api', 'head-object', '--bucket', self.bucket, '--key', s3_key,
                 '--query', 'ETag', '--output', 'text'],
                capture_output=True, text=True, timeout=15, check=False)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise S3Transient(f'head {s3_key}: timed out') from e
        if p.returncode == 0 and p.stdout.strip():
            return p.stdout.strip()
        err = p.stderr or ''
        if any(tok in err for tok in ('(404)', 'Not Found', 'NoSuchKey')) or (p.returncode == 254 and not err.strip()):
            return None
        raise S3Transient(f'head {s3_key}: {err.strip()[:200]}')

    @_timed
    def _get_json_with_etag(self, s3_key):
        """(json_or_None, etag_or_None) read as one observation, so a
        conditional write can be made against exactly what was read.
        Returns (None, None) only when S3 confirms the key is absent (404 / NoSuchKey).
        Raises S3Transient on transient, auth, decode, or read errors."""
        if self.s3 is not None:
            try:
                r = self.s3.get_object(Bucket=self.bucket, Key=s3_key)
                return json.loads(r['Body'].read()), r.get('ETag')
            except ClientError as e:
                code, status = _client_error_info(e)
                if code in ('NoSuchKey', 'NotFound', '404') or status == 404:
                    return None, None
                raise S3Transient(f'get {s3_key}: {e!r}') from e
            except Exception as e:
                raise S3Transient(f'get {s3_key}: {e!r}') from e
        etag = self._head(s3_key)
        if etag is None:
            return None, None
        data = self._get_json(s3_key)
        if data is None:
            raise S3Transient(f'get {s3_key}: head returned etag but body read failed')
        return data, etag

    @_timed
    def _get_json(self, s3_key):
        if self.s3 is not None:
            try:
                body = self.s3.get_object(Bucket=self.bucket, Key=s3_key)['Body'].read()
                return json.loads(body)
            except Exception:
                return None
        try:
            p = subprocess.run(
                [self.aws, 's3', 'cp', f's3://{self.bucket}/{s3_key}', '-', '--only-show-errors'],
                capture_output=True, text=True, timeout=15, check=False)
        except subprocess.TimeoutExpired:
            return None
        if p.returncode != 0:
            return None
        try:
            return json.loads(p.stdout)
        except Exception:
            return None

    @_timed
    def _put(self, s3_key, body, if_none_match=False, if_match=None):
        """Conditional put. True iff written, False if S3 refused it. A network
        failure raises S3Transient with boto3; the aws CLI path returns False."""
        if self.s3 is not None:
            kw = {'Bucket': self.bucket, 'Key': s3_key, 'Body': body,
                  'ContentType': 'application/json'}
            if if_none_match:
                kw['IfNoneMatch'] = '*'
            if if_match:
                kw['IfMatch'] = if_match
            try:
                self.s3.put_object(**kw)
                return True
            except ClientError as e:
                if _is_transient_client_error(e):
                    raise S3Transient(f'put {s3_key}: {e!r}') from e
                return False
            except Exception as e:   # endpoint/read timeouts are not ClientError
                raise S3Transient(f'put {s3_key}: {e!r}') from e
        tmp = f'/tmp/s3put_{os.getpid()}_{threading.get_ident()}.json'
        with open(tmp, 'wb') as f:
            f.write(body)
        try:
            cmd = [self.aws, 's3api', 'put-object', '--bucket', self.bucket,
                   '--key', s3_key, '--body', tmp, '--content-type', 'application/json']
            if if_none_match:
                cmd += ['--if-none-match', '*']
            if if_match:
                cmd += ['--if-match', if_match]
            try:
                p = subprocess.run(cmd, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, timeout=20, check=False)
            except subprocess.TimeoutExpired:
                return False
            return p.returncode == 0
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass

    @_timed
    def _delete(self, s3_key):
        if self.s3 is not None:
            try:
                self.s3.delete_object(Bucket=self.bucket, Key=s3_key)
            except Exception:
                pass
            return
        try:
            subprocess.run([self.aws, 's3api', 'delete-object', '--bucket', self.bucket,
                            '--key', s3_key], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=15, check=False)
        except subprocess.TimeoutExpired:
            pass

    # ---- arbitrary objects (task checkpoints) ----------------------------
    def _blob_key(self, name):
        return f'{self.prefix}/{name}' if self.prefix else name

    @_timed
    def put_blob(self, name, body, content_type='application/octet-stream',
                 if_match=None, if_none_match=False):
        """Write <prefix>/<name>. Optional if_match/if_none_match enables CAS. Returns True iff written."""
        s3_key = self._blob_key(name)
        if self.s3 is not None:
            kw = {'Bucket': self.bucket, 'Key': s3_key, 'Body': body,
                  'ContentType': content_type}
            if if_none_match:
                kw['IfNoneMatch'] = '*'
            if if_match:
                kw['IfMatch'] = if_match
            try:
                self.s3.put_object(**kw)
                return True
            except Exception:
                return False
        tmp = f'/tmp/s3blob_{os.getpid()}_{threading.get_ident()}'
        with open(tmp, 'wb') as f:
            f.write(body)
        try:
            cmd = [self.aws, 's3api', 'put-object', '--bucket', self.bucket,
                   '--key', s3_key, '--body', tmp,
                   '--content-type', content_type]
            if if_none_match:
                cmd += ['--if-none-match', '*']
            if if_match:
                cmd += ['--if-match', if_match]
            p = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=300, check=False)
            return p.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass

    def put_blob_once(self, name, body):
        """Create <prefix>/<name> only if it does not exist yet (S3 If-None-Match).
        Returns True iff this call created it."""
        try:
            return self._put(self._blob_key(name), body, if_none_match=True)
        except S3Transient:
            return False

    @_timed
    def get_blob(self, name):
        """Bytes of <prefix>/<name>, or None if absent/unreadable."""
        s3_key = self._blob_key(name)
        if self.s3 is not None:
            try:
                return self.s3.get_object(Bucket=self.bucket, Key=s3_key)['Body'].read()
            except Exception:
                return None
        tmp = f'/tmp/s3blob_get_{os.getpid()}_{threading.get_ident()}'
        try:
            p = subprocess.run([self.aws, 's3', 'cp', f's3://{self.bucket}/{s3_key}', tmp,
                                '--only-show-errors'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=300, check=False)
            if p.returncode != 0:
                return None
            with open(tmp, 'rb') as f:
                return f.read()
        except (OSError, subprocess.TimeoutExpired):
            return None
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass

    @_timed
    def read_blob_with_etag(self, name):
        """(bytes, etag) of <prefix>/<name>, or (None, None) only if S3 says NoSuchKey.
        Any other failure raises S3Transient."""
        s3_key = self._blob_key(name)
        if self.s3 is not None:
            try:
                r = self.s3.get_object(Bucket=self.bucket, Key=s3_key)
                return r['Body'].read(), r.get('ETag')
            except Exception as e:
                code = str(((getattr(e, 'response', None) or {}).get('Error') or {}).get('Code'))
                if code == 'NoSuchKey':         # a bare 404 does not say what is missing
                    return None, None
                raise S3Transient(f'get {s3_key}: {e!r}') from e
        fd, tmp = tempfile.mkstemp(prefix='s3blob_read_')
        os.close(fd)
        try:
            p = subprocess.run(
                [self.aws, 's3api', 'get-object', '--bucket', self.bucket, '--key', s3_key,
                 '--query', 'ETag', '--output', 'text', tmp],
                capture_output=True, text=True, timeout=60, check=False)
            if p.returncode == 0:
                with open(tmp, 'rb') as f:
                    return f.read(), (p.stdout or '').strip() or None
            if '(NoSuchKey)' in (p.stderr or ''):
                return None, None
            raise S3Transient(f'get {s3_key}: {(p.stderr or "").strip()[:300]}')
        except (OSError, subprocess.TimeoutExpired) as e:
            raise S3Transient(f'get {s3_key}: {e!r}') from e
        finally:
            with contextlib.suppress(OSError):
                os.remove(tmp)

    @_timed
    def read_blob(self, name):
        """Bytes of <prefix>/<name>, or None only if S3 says there is no such object. Any other
        failure raises S3Transient: get_blob answers None to that too."""
        data, _ = self.read_blob_with_etag(name)
        return data

    # ---- heartbeat -------------------------------------------------------
    def _heartbeat(self):
        interval = max(1.0, min(300.0, self.lease_ttl / 3.0))
        while not self._stop.wait(interval):
            # This thread must never die: a dead heartbeat let leases lapse
            # while the owner kept running, so a second node took the same
            # cells and both ran them (E1/W2, 2026-12-21).
            try:
                self._renew_once()
            except Exception as exc:  # pragma: no cover - belt and braces
                print('lease heartbeat error (will retry):', repr(exc), flush=True)

    def _renew_once(self):
        with self._lock:
            owned = list(self._owned.items())
        for task_key, claim_key in owned:
            # Renew only if the claim is still ours, conditional on the
            # ETag just observed: if mark_done deleted it or a stealer
            # replaced it in between, IfMatch fails instead of resurrecting.
            try:
                cur, etag = self._get_json_with_etag(claim_key)
                if cur and cur.get('session') == self._session and etag and \
                        self._put(claim_key, self._payload(task_key),
                                  if_match=etag):
                    with self._lock:
                        self._renewed[task_key] = time.time()
                    continue
                # _get_json_with_etag and _put raise S3Transient on transient errors;
                # reaching here means the claim was definitively deleted, stolen, or 412.
                transient = False
            except Exception:
                transient = True
            # A transient failure keeps the lease for now, but once renewal has
            # been unconfirmed for 2/3 of the TTL another node may soon steal
            # it: give it up here, so the worker stops the cell (lease_lost)
            # rather than running alongside the next owner.
            with self._lock:
                last = self._renewed.get(task_key, 0.0)
                if transient and time.time() - last < self.lease_ttl * 2.0 / 3.0:
                    continue
                self._owned.pop(task_key, None)
                self._renewed.pop(task_key, None)

    def _own(self, task_key, claim_key):
        with self._lock:
            self._owned[task_key] = claim_key
            self._renewed[task_key] = time.time()
            if self._hb is None:
                self._hb = threading.Thread(target=self._heartbeat, daemon=True,
                                            name='s3-lease-heartbeat')
                self._hb.start()

    def close(self):
        self._stop.set()

    # ---- public API ------------------------------------------------------
    def verify_access(self):
        """Raise RuntimeError unless the queue prefix can be listed.

        Without this, an unreachable queue (wrong bucket, missing permission, no
        credentials) looks like a queue where every task is already claimed by
        someone else: reads return "not done", writes fail, and the worker would
        report the whole job finished.
        """
        pfx = f'{self.prefix}/' if self.prefix else ''
        if self.s3 is not None:
            try:
                self.s3.list_objects_v2(Bucket=self.bucket, Prefix=pfx, MaxKeys=1)
            except Exception as e:
                raise RuntimeError(f's3://{self.bucket}/{pfx} is not readable: {e}') from e
            return
        p = subprocess.run([self.aws, 's3api', 'list-objects-v2', '--bucket', self.bucket,
                            '--prefix', pfx, '--max-items', '1', '--output', 'json'],
                           capture_output=True, text=True, timeout=60, check=False)
        if p.returncode != 0:
            raise RuntimeError(f's3://{self.bucket}/{pfx} is not readable: '
                               f'{(p.stderr or "").strip()[:300]}')

    def list_done(self):
        return set(self._list_keys('done').keys())

    def get_done(self, task_key):
        """The record a node wrote to done/<task_key>.json (the cell's result row), or None when there is
        none. Raises S3Transient when it cannot be read. Only a reuse-off worker reads it, to check how a
        cell was finished (muse-resume/pipeline/qcache_reuse.py); nothing else calls it."""
        return self._get_json_with_etag(self._k('done', task_key))[0]

    def claim_ages(self):
        """{task_key: seconds since its claim object was last written, or None
        if unknown}, from ONE listing call. Lets a worker skip retrying cells
        whose leases are plainly live without a per-cell round trip (on the
        aws CLI path each try_claim costs several seconds)."""
        out = {}
        now = time.time()
        for key, lm in self._list_keys('claims').items():
            try:
                if hasattr(lm, 'timestamp'):
                    ts = lm.timestamp()
                else:
                    import datetime
                    ts = datetime.datetime.fromisoformat(
                        str(lm).replace('Z', '+00:00')).timestamp()
                out[key] = max(0.0, now - ts)
            except Exception:
                out[key] = None
        return out

    def try_claim_info(self, task_key):
        """Atomically claim `task_key`, reporting how ownership was won.

        Returns {'claimed': bool, 'kind': 'claim'|'steal'|None,
        'previous_host': str|None}. A steal is a successful conditional
        takeover of an expired lease (or of this session's own claim); a fresh
        conditional create is a claim. The queue reports it at the atomic write
        so the dashboard need not guess from snapshots. A timed-out S3 call
        means "not claimed this time", never a crash.

        When a claim object was there (a steal, or a cell still held), the
        answer also says what it found (lease_facts): how old its last renewal
        was, whether it was released or was this session's own, and the lease
        length, so the run's ledger shows that a lost node's cell was taken
        only after its lease ran out (docs/JOBS.md, "Interrupting a machine")."""
        no = {'claimed': False, 'kind': None, 'previous_host': None}
        try:
            if self._head(self._k('done', task_key)) is not None:
                return dict(no, reason='done')
            claim_key = self._k('claims', task_key)
            if self._put(claim_key, self._payload(task_key), if_none_match=True):
                self._own(task_key, claim_key)
                return {'claimed': True, 'kind': 'claim', 'previous_host': None}
            # Already claimed: steal only if stale, conditional on observed ETag
            # so two stealers racing the same stale lease cannot both win. Our
            # own session's claim (a renewal we stopped trusting) is taken back.
            existing, etag = self._get_json_with_etag(claim_key)
            facts = self.lease_facts(existing)
            if existing and etag and (
                    existing.get('session') == self._session or
                    (time.time() - float(existing.get('ts', 0) or 0)) > self.lease_ttl):
                if self._put(claim_key, self._payload(task_key), if_match=etag):
                    self._own(task_key, claim_key)
                    return {'claimed': True, 'kind': 'steal',
                            'previous_host': existing.get('host'), **facts}
            return dict(no, previous_host=existing.get('host') if existing else None, **facts)
        except Exception:
            return no

    def lease_facts(self, existing):
        """What a claim object found in the queue says about its lease: {} when there was none. previous_age_sec is
        None for a released claim (its renewal time is cleared), which any node may take at once."""
        if not isinstance(existing, dict):
            return {}
        try:
            ts = float(existing.get('ts', 0) or 0)
        except (TypeError, ValueError):
            ts = 0.0
        released = ts <= 0 or existing.get('session') is None
        return {'previous_age_sec': None if released else round(time.time() - ts, 1),
                'previous_released': released,
                'previous_same_session': existing.get('session') == self._session,
                'lease_ttl': self.lease_ttl}

    def try_claim(self, task_key):
        """Atomically claim `task_key`. Returns True iff this worker now owns
        the lease (and will heartbeat it until mark_done/close)."""
        return self.try_claim_info(task_key)['claimed']

    def owns(self, task_key):
        with self._lock:
            return task_key in self._owned

    def holds(self, task_key):
        """True if this session still owns the claim for task_key."""
        with self._lock:
            return task_key in self._owned

    def release(self, task_key):
        """Stop renewal and expire only our own generation. Never delete a successor."""
        with self._lock:
            claim = self._owned.pop(task_key, None)
            self._renewed.pop(task_key, None)
        if not claim:
            return
        try:
            current, etag = self._get_json_with_etag(claim)
            if current and etag and current.get('session') == self._session:
                current['ts'] = 0
                current['session'] = None
                self._put(claim, json.dumps(current).encode('utf8'), if_match=etag)
        except S3Transient:
            pass        # the lease runs out by itself; release_all goes on with the others

    def release_all(self):
        """Release every claim this session holds (clean shutdown)."""
        with self._lock:
            names = list(self._owned)
        for name in names:
            try:
                self.release(name)
            except Exception:
                pass

    def mark_done(self, task_key, result_dict):
        """Upload completed task record and release the lease.  If the
        done-record write fails, keep the claim (heartbeat keeps renewing)
        and raise, rather than releasing a task nobody recorded."""
        done_key = self._k('done', task_key)
        body = json.dumps(result_dict).encode('utf-8')
        if not self._put(done_key, body, if_none_match=True):
            # If another node already wrote done/, accept idempotently; otherwise fail.
            if self._head(done_key) is None:
                raise RuntimeError(
                    f's3 mark_done put failed for {task_key}; claim retained')
        with self._lock:
            claim_key = self._owned.pop(task_key, None)
            self._renewed.pop(task_key, None)
        if claim_key:
            try:
                cur, _etag = self._get_json_with_etag(claim_key)
                if cur and cur.get('session') == self._session:
                    self._delete(claim_key)
            except S3Transient:
                pass

    def status_summary(self):
        done = self._list_keys('done')
        claims = self._list_keys('claims')
        active = set(claims.keys()) - set(done.keys())
        return {'done': len(done), 'active_claims': len(active),
                'active_keys': sorted(active)}


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--s3-queue', required=True)
    args = ap.parse_args()
    q = S3WorkQueue(args.s3_queue)
    print(json.dumps(q.status_summary(), indent=2))
