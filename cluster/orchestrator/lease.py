#!/usr/bin/env python3
"""Active/standby orchestrator lease on S3 (FULL-ORCHESTRATION).

Uses S3 conditional writes (If-None-Match: "*" / If-Match: <etag>) on a private
lease object (e.g. s3://<bucket>/leases/orchestrator.json). No s3:DeleteObject
is required: graceful release writes expires_ts=0 with If-Match.

Refuses to claim active if neither boto3 (cluster/node/aws_lib.py) nor AWS CLI
>= 2.17.30 supports conditional PutObject writes.
"""
import json
import os
import re
import subprocess
import time
import uuid

DEFAULT_TTL_SEC = 420
MIN_TTL_SEC = 240
CLOCK_SKEW_SEC = 15
FENCE_MARGIN_SEC = 60
SUSPEND_JUMP_SEC = 30
CLI_MIN_VERSION = (2, 17, 30)


class LeaseError(RuntimeError):
    pass


def host_slug(name):
    s = re.sub(r'[^a-z0-9]+', '_', str(name or 'orch').lower()).strip('_')
    return s or 'orch'


def parse_s3_uri(uri):
    if not uri or not uri.startswith('s3://'):
        raise LeaseError(f'bad lease URI: {uri!r}')
    rest = uri[len('s3://'):]
    if '/' not in rest:
        raise LeaseError(f'lease URI needs a key path: {uri!r}')
    bucket, key = rest.split('/', 1)
    return bucket, key.rstrip('/')


def _parse_aws_version(text):
    m = re.search(r'aws-cli/(\d+)\.(\d+)\.(\d+)', text or '')
    if not m:
        return None
    return tuple(int(g) for g in m.groups())


def supports_conditional_writes(client=None, aws_bin='aws'):
    """Return (ok, reason). Checks boto3 PutObject input shape or aws CLI version."""
    if client is not None:
        try:
            members = client.meta.service_model.operation_model('PutObject').input_shape.members
            if {'IfNoneMatch', 'IfMatch'} <= set(members):
                return True, 'boto3'
            return False, 'boto3 PutObject lacks IfNoneMatch/IfMatch'
        except Exception as exc:
            return False, f'boto3 probe failed: {exc}'
    try:
        r = subprocess.run([aws_bin, '--version'], capture_output=True, text=True, timeout=15)
        ver_text = (r.stdout or '') + (r.stderr or '')
        ver = _parse_aws_version(ver_text)
        if ver is None:
            return False, f'could not parse aws --version: {ver_text.strip()[:80]}'
        if ver >= CLI_MIN_VERSION:
            return True, f'aws-cli {ver[0]}.{ver[1]}.{ver[2]}'
        return False, f'aws-cli {ver[0]}.{ver[1]}.{ver[2]} lacks conditional PutObject (< 2.17.30)'
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f'aws CLI unavailable: {exc}'


class S3LeaseBackend:
    """Thin conditional-write S3 backend backed by boto3 or aws CLI v2."""

    def __init__(self, uri, client=None, aws_bin='aws'):
        self.uri = uri
        self.bucket, self.key = parse_s3_uri(uri)
        self.client = client
        self.aws_bin = aws_bin

    def get(self):
        """Return (doc_dict_or_None, etag_or_None). Raises LeaseError on transient/403 errors."""
        if self.client is not None:
            try:
                r = self.client.get_object(Bucket=self.bucket, Key=self.key)
                raw = r['Body'].read()
                etag = (r.get('ETag') or '').strip()
                return json.loads(raw.decode('utf-8')), etag
            except Exception as exc:
                code = getattr(exc, 'response', {}).get('Error', {}).get('Code', '')
                if code in ('NoSuchKey', '404'):
                    return None, None
                raise LeaseError(f'get lease failed: {exc}') from exc
        import tempfile
        fd, path = tempfile.mkstemp(prefix='pisot-lease-get-', suffix='.json')
        os.close(fd)
        try:
            try:
                r = subprocess.run(
                    [self.aws_bin, 's3api', 'get-object', '--bucket', self.bucket,
                     '--key', self.key, path, '--query', 'ETag', '--output', 'text'],
                    capture_output=True, text=True, timeout=30,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise LeaseError(f'get-object failed: {exc}') from exc
            if r.returncode != 0:
                err = r.stderr or ''
                if 'NoSuchKey' in err or '(404)' in err:
                    return None, None
                raise LeaseError((err.strip().splitlines() or ['get-object failed'])[-1])
            etag = (r.stdout or '').strip()
            try:
                with open(path, 'rb') as f:
                    raw = f.read()
                return json.loads(raw.decode('utf-8')), etag
            except (OSError, ValueError) as exc:
                raise LeaseError(f'parse lease failed: {exc}') from exc
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass

    def put_conditional(self, doc, if_none_match=None, if_match=None):
        """Return (True, new_etag) on success, (False, None) on 412 conflict. Raises LeaseError otherwise."""
        body = json.dumps(doc, separators=(',', ':')).encode('utf-8')
        if self.client is not None:
            kw = {'Bucket': self.bucket, 'Key': self.key, 'Body': body, 'ContentType': 'application/json'}
            if if_none_match:
                kw['IfNoneMatch'] = if_none_match
            if if_match:
                kw['IfMatch'] = if_match
            try:
                r = self.client.put_object(**kw)
                return True, (r.get('ETag') or '').strip()
            except Exception as exc:
                code = getattr(exc, 'response', {}).get('Error', {}).get('Code', '')
                if code in ('PreconditionFailed', 'ConditionalRequestConflict', '412'):
                    return False, None
                raise LeaseError(f'put lease failed: {exc}') from exc
        import tempfile
        fd, path = tempfile.mkstemp(prefix='pisot-lease-', suffix='.json')
        try:
            with os.fdopen(fd, 'wb') as f:
                f.write(body)
            cmd = [self.aws_bin, 's3api', 'put-object', '--bucket', self.bucket,
                   '--key', self.key, '--body', path, '--content-type', 'application/json',
                   '--query', 'ETag', '--output', 'text']
            if if_none_match:
                cmd += ['--if-none-match', if_none_match]
            if if_match:
                cmd += ['--if-match', if_match]
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise LeaseError(f'put-object failed: {exc}') from exc
            if r.returncode == 0:
                return True, r.stdout.strip()
            err = r.stderr or ''
            if 'PreconditionFailed' in err or 'ConditionalRequestConflict' in err or '(412)' in err:
                return False, None
            raise LeaseError((err.strip().splitlines() or ['put-object failed'])[-1])
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass


class Lease:
    """Active/standby lease state machine with sleep/wake clock-jump fencing."""

    def __init__(self, owner, backend, ttl_sec=DEFAULT_TTL_SEC, session=None):
        self.owner = owner
        self.backend = backend
        self.ttl_sec = max(MIN_TTL_SEC, int(ttl_sec or DEFAULT_TTL_SEC))
        self.session = session or uuid.uuid4().hex
        self.is_active = False
        self.etag = None
        self.lease_owner = None
        self.expires_ts = None
        self.acquired_ts = None
        self._last_wall = None
        self._last_mono = None
        self._valid_until_mono = 0.0
        self._valid_until_wall = 0.0

    def _record_held(self, doc, etag, now, mono):
        self.is_active = True
        self.etag = etag
        self.lease_owner = self.owner
        self.acquired_ts = int(doc['acquired_ts'])
        self.expires_ts = int(doc['expires_ts'])
        self._last_wall = now
        self._last_mono = mono
        margin = min(FENCE_MARGIN_SEC, self.ttl_sec // 4)
        self._valid_until_mono = mono + self.ttl_sec - margin
        self._valid_until_wall = self.expires_ts - margin

    def _demote(self, doc=None):
        self.is_active = False
        self.etag = None
        if isinstance(doc, dict):
            self.lease_owner = doc.get('owner')
            self.expires_ts = doc.get('expires_ts')
        else:
            self.lease_owner = None
            self.expires_ts = None

    def is_fenced_ok(self, now=None, mono=None):
        """True only while both monotonic and wall clocks confirm the lease margin holds."""
        if not self.is_active or self._last_wall is None or self._last_mono is None:
            return False
        now = time.time() if now is None else now
        mono = time.monotonic() if mono is None else mono
        if mono >= self._valid_until_mono or now >= self._valid_until_wall:
            return False
        wall_dt = now - self._last_wall
        mono_dt = mono - self._last_mono
        if abs(wall_dt - mono_dt) > SUSPEND_JUMP_SEC:
            return False
        return True

    def acquire_or_renew(self, now=None, mono=None):
        """Try to acquire, renew, or take over an expired lease. Returns True iff active."""
        now = float(time.time() if now is None else now)
        mono = float(time.monotonic() if mono is None else mono)
        now_i = int(now)
        try:
            doc, etag = self.backend.get()
        except LeaseError:
            self._demote()
            return False
        if doc is None:
            cand = {
                'v': 1, 'owner': self.owner, 'session': self.session,
                'acquired_ts': now_i, 'renewed_ts': now_i,
                'expires_ts': now_i + self.ttl_sec, 'ttl_sec': self.ttl_sec,
            }
            try:
                ok, new_etag = self.backend.put_conditional(cand, if_none_match='*')
            except LeaseError:
                self._demote()
                return False
            if ok:
                self._record_held(cand, new_etag, now, mono)
                return True
            self._demote()
            return False
        ours = (doc.get('owner') == self.owner and doc.get('session') == self.session)
        expired = now > float(doc.get('expires_ts') or 0) + CLOCK_SKEW_SEC
        if ours or expired:
            cand = {
                'v': 1, 'owner': self.owner, 'session': self.session,
                'acquired_ts': int(doc['acquired_ts']) if ours and doc.get('acquired_ts') else now_i,
                'renewed_ts': now_i,
                'expires_ts': now_i + self.ttl_sec, 'ttl_sec': self.ttl_sec,
            }
            try:
                ok, new_etag = self.backend.put_conditional(cand, if_match=etag)
            except LeaseError:
                self._demote()
                return False
            if ok:
                self._record_held(cand, new_etag, now, mono)
                return True
            self._demote()
            return False
        self._demote(doc)
        return False

    def release(self, now=None):
        """Gracefully expire the lease using IfMatch (no s3:DeleteObject needed)."""
        if not self.is_active or not self.etag:
            self._demote()
            return False
        now_i = int(time.time() if now is None else now)
        cand = {
            'v': 1, 'owner': None, 'session': None,
            'acquired_ts': None, 'renewed_ts': now_i,
            'expires_ts': 0, 'ttl_sec': self.ttl_sec,
        }
        try:
            ok, _ = self.backend.put_conditional(cand, if_match=self.etag)
        except LeaseError:
            ok = False
        self._demote({'owner': None, 'expires_ts': 0})
        return ok
