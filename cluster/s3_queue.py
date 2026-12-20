#!/usr/bin/env python3
"""Lock-free atomic S3 work-stealing queue for multi-node Pisot cluster runs.

Uses AWS S3 conditional PutObject (--if-none-match "*") to atomically claim tasks
across any number of concurrent EC2 / GCP nodes with zero central coordinator.

Layout under s3://<bucket>/<prefix>/:
  done/<key>.json     completed task record
  claims/<key>.json   active lease {"host": ..., "ts": ...}

Stale leases older than `lease_ttl` (default 1800s) are automatically stolen if
the owning Spot instance was preempted before finishing.
"""
import argparse, json, os, shutil, socket, subprocess, time


def _aws_bin():
    return shutil.which('aws') or os.path.expanduser('~/.local/bin/aws')


def parse_s3_uri(uri):
    assert uri.startswith('s3://'), f'Invalid S3 URI: {uri}'
    rest = uri[5:].rstrip('/')
    parts = rest.split('/', 1)
    bucket = parts[0]
    prefix = parts[1] if len(parts) > 1 else ''
    return bucket, prefix


class S3WorkQueue:
    def __init__(self, s3_uri, lease_ttl=1800, host=None):
        self.bucket, self.prefix = parse_s3_uri(s3_uri)
        self.lease_ttl = int(lease_ttl)
        self.host = host or socket.gethostname()
        self.aws = _aws_bin()
        if not (self.aws and os.path.exists(self.aws)):
            raise RuntimeError('aws CLI not found for --s3-queue')

    def _k(self, sub, key):
        return f'{self.prefix}/{sub}/{key}.json' if self.prefix else f'{sub}/{key}.json'

    def _list_keys(self, sub):
        pfx = f'{self.prefix}/{sub}/' if self.prefix else f'{sub}/'
        p = subprocess.run(
            [self.aws, 's3api', 'list-objects-v2', '--bucket', self.bucket, '--prefix', pfx,
             '--query', 'Contents[].[Key,LastModified]', '--output', 'json'],
            capture_output=True, text=True, timeout=20, check=False,
        )
        if p.returncode != 0 or not p.stdout.strip() or p.stdout.strip() == 'null':
            return {}
        rows = json.loads(p.stdout)
        out = {}
        for full_k, lm in rows:
            name = os.path.basename(full_k)
            if name.endswith('.json'):
                out[name[:-5]] = lm
        return out

    def list_done(self):
        return set(self._list_keys('done').keys())

    def _get_json(self, s3_key):
        p = subprocess.run(
            [self.aws, 's3', 'cp', f's3://{self.bucket}/{s3_key}', '-', '--only-show-errors'],
            capture_output=True, text=True, timeout=15, check=False,
        )
        if p.returncode != 0:
            return None
        try:
            return json.loads(p.stdout)
        except Exception:
            return None

    def try_claim(self, task_key):
        """Atomically claim `task_key`. Returns True iff this worker now owns the lease."""
        done_key = self._k('done', task_key)
        # Fast check: already done?
        chk = subprocess.run(
            [self.aws, 's3api', 'head-object', '--bucket', self.bucket, '--key', done_key],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False,
        )
        if chk.returncode == 0:
            return False

        claim_key = self._k('claims', task_key)
        payload = json.dumps({'host': self.host, 'ts': int(time.time()), 'task': task_key}).encode('utf-8')
        tmp = f'/tmp/s3claim_{os.getpid()}.json'
        with open(tmp, 'wb') as f:
            f.write(payload)
        try:
            # Atomic conditional create: succeeds ONLY if claim_key does not exist!
            p = subprocess.run(
                [self.aws, 's3api', 'put-object', '--bucket', self.bucket, '--key', claim_key,
                 '--body', tmp, '--if-none-match', '*', '--content-type', 'application/json'],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15, check=False,
            )
            if p.returncode == 0:
                return True
            # Already claimed: check if lease is stale (> lease_ttl seconds old)
            existing = self._get_json(claim_key)
            if existing and (time.time() - float(existing.get('ts', 0))) > self.lease_ttl:
                # Steal stale lease
                p2 = subprocess.run(
                    [self.aws, 's3api', 'put-object', '--bucket', self.bucket, '--key', claim_key,
                     '--body', tmp, '--content-type', 'application/json'],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15, check=False,
                )
                return p2.returncode == 0
            return False
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass

    def mark_done(self, task_key, result_dict):
        """Upload completed task record to done/<task_key>.json."""
        done_key = self._k('done', task_key)
        tmp = f'/tmp/s3done_{os.getpid()}.json'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(result_dict, f)
        try:
            subprocess.run(
                [self.aws, 's3api', 'put-object', '--bucket', self.bucket, '--key', done_key,
                 '--body', tmp, '--content-type', 'application/json'],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20, check=False,
            )
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass

    def status_summary(self):
        done = self._list_keys('done')
        claims = self._list_keys('claims')
        active = set(claims.keys()) - set(done.keys())
        return {'done': len(done), 'active_claims': len(active), 'active_keys': sorted(active)}


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--s3-queue', required=True)
    args = ap.parse_args()
    q = S3WorkQueue(args.s3_queue)
    print(json.dumps(q.status_summary(), indent=2))
