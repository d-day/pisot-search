#!/usr/bin/env python3
"""Private S3 config backup and rebuild for cluster/ops/clusters/*.env (FULL-ORCHESTRATION).

Stores non-secret node settings and cloud identifiers in s3://<bucket>/config/<cluster>.json.
Secrets and credential paths NEVER leave the local machine (~/.config/pisot/cluster_secrets.env).
Before any upload, an anonymous HTTPS probe MUST return HTTP 403 (Forbidden).

    python3 cluster/ops/config_store.py verify-privacy --bucket <bucket>
    python3 cluster/ops/config_store.py push --bucket <bucket> [--dry-run]
    python3 cluster/ops/config_store.py pull --bucket <bucket> [--out-dir DIR] [--force]
    python3 cluster/ops/config_store.py diff --bucket <bucket>
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

# Group A: NEVER stored in S3 or public feeds.
LOCAL_SECRET_KEYS = frozenset({
    'AWS_SSH_KEY',
    'GCP_AWS_CREDENTIALS_FILE',
    'OCI_AWS_CREDENTIALS_FILE',
    'OCI_SSH_KEY',
    'OCI_SSH_PUBKEY',
    'PISOT_NTFY_TOPIC',
    'PISOT_BARK_KEY',
    'PISOT_PULSE_TOKEN',
    'ARCHIVE_DIR',
})

# Group B: private cloud IDs and bucket/relay URIs (private config/<cluster>.json only).
PRIVATE_ID_KEYS = frozenset({
    'AWS_AMI',
    'AWS_INSTANCE_PROFILE',
    'AWS_KEY_NAME',
    'AWS_NODE_ID',
    'AWS_SECURITY_GROUP',
    'GCP_AWS_REGION',
    'GCP_INSTANCE',
    'GCP_PROJECT',
    'GCP_SCOPES',
    'OCI_AD',
    'OCI_AWS_REGION',
    'OCI_BURST_GROUP',
    'OCI_COMPARTMENT_ID',
    'OCI_IMAGE_ID',
    'OCI_INSTANCE',
    'OCI_NODE_ID',
    'OCI_PROFILE',
    'OCI_REGION',
    'OCI_SUBNET_ID',
    'PISOT_COST_LEDGER',
    'PISOT_JOBS',
    'PISOT_PULSE_URL',
    'PISOT_S3_QUEUE',
    'PISOT_STATUS_GCS_URI',
    'PISOT_STATUS_S3_URI',
})

# Group C: non-sensitive settings (stored in private config/<cluster>.json; summary in status_fleet.json).
PUBLIC_SAFE_KEYS = frozenset({
    'AWS_INSTANCE_TYPE',
    'AWS_REGION',
    'AWS_SPOT',
    'AWS_VOLUME_GB',
    'FLEX_ADS',                 # domain NUMBERS only
    'FLEX_MAX_HOURLY_USD',
    'FLEX_MEMORY_GB',
    'FLEX_QUOTA_CHECK',
    'FLEX_READ_TIMEOUT',
    'FLEX_SHAPES',
    'FLEX_VCPUS',
    'GCP_DISK_GB',
    'GCP_DISK_TYPE',
    'GCP_MACHINE_TYPE',
    'GCP_SPOT',
    'GCP_ZONE',
    'LOCAL_AUTOSTART',
    'NODE_SHAPE',
    'OCI_BOOT_GB',
    'OCI_KEEP_DISK',
    'OCI_DELETE_TAG',
    'OCI_MEMORY_GB',
    'OCI_OCPUS',
    'OCI_PREEMPTIBLE',
    'OCI_SHAPE',
    'PISOT_ALLOW_ARM_PROOF',
    'PISOT_AUTO_UPDATE',
    'PISOT_AWS_LIB',
    'PISOT_BUDGET_USD',
    'PISOT_CAPS_MODE',
    'PISOT_CLOUD_STOP_HOW',
    'PISOT_DISK_WARN_PCT',
    'PISOT_DRAIN_SECONDS',
    'PISOT_HARNESS_CGROUP',
    'PISOT_HOLD',
    'PISOT_HOURLY_USD',
    'PISOT_IDLE_GRACE_MIN',     # no longer read (minutes); live node.env files still carry it, so it is still backed up
    'PISOT_IDLE_GRACE_SEC',
    'PISOT_MACHINE_TYPE',
    'PISOT_MODE',
    'PISOT_RESTORE_SPEND',
    'PISOT_NODE_NAME',
    'PISOT_PATIENT_DRAIN_SECONDS',
    'PISOT_POST',
    'PISOT_POST_T_MAX',
    'PISOT_POWEROFF_WHEN_DONE',
    'PISOT_POWEROFF_WHEN_IDLE',
    'PISOT_QCACHE_REUSE',
    'PISOT_REF',
    'PISOT_REPO_URL',
    'PISOT_SERVICE_BUDGET_USD',
    'PISOT_SHADOW_EGRESS',
    'PISOT_SHARD',
    'PISOT_SHARE_LONG_SEC',
    'PISOT_STARTUP_BENCH',
    'PISOT_STATUS_FULL_SEC',
    'PISOT_SUB_TIMEOUT',
    'PISOT_TAKES_JOBS',
    'PISOT_T_MAX',
    'PISOT_T_MIN',
    'PISOT_UP_PUSH',
    'PISOT_WINDOW',
    'PISOT_WORKERS',
    'PROVIDER',
    'WAKE',
})

STORE_ALLOWLIST = PRIVATE_ID_KEYS | PUBLIC_SAFE_KEYS

# Hard denylist that cannot be overridden.
SECRET_KEY_RE = re.compile(
    r'(?:TOKEN|SECRET|PASSWORD|CREDENTIAL|SSH_KEY|SSH_PUBKEY|NTFY_TOPIC|BARK_KEY|PRIVATE_KEY|AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY)'
)
SECRET_VAL_RE = re.compile(r'(?:-----BEGIN|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b)')

DEFAULT_SECRETS_FILE = os.path.expanduser('~/.config/pisot/cluster_secrets.env')
DEFAULT_CACHE_DIR = os.path.expanduser('~/.config/pisot/clusters')
DEFAULT_JOBS_URI_FILE = os.path.expanduser('~/.config/pisot/jobs_uri')


def default_bucket_from_jobs_uri(path=None, environ=None):
    """Extract the S3 bucket name from PISOT_JOBS or ~/.config/pisot/jobs_uri."""
    environ = os.environ if environ is None else environ
    uri = environ.get('PISOT_JOBS', '').strip()
    if not uri:
        p = path or DEFAULT_JOBS_URI_FILE
        try:
            with open(p, encoding='utf-8') as f:
                uri = f.read().strip()
        except OSError:
            return None
    m = re.match(r'^s3://([^/]+)(?:/|$)', uri)
    return m.group(1) if m else None


class ConfigError(ValueError):
    pass


def parse_env(path):
    """Parse plain KEY=value lines from a .env file."""
    out = {}
    with open(path, encoding='utf-8') as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith('#') or '=' not in s:
                continue
            k, v = s.split('=', 1)
            k = k.strip()
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
                v = v[1:-1]
            out[k] = v
    return out


def parse_secrets(path):
    """Parse global KEY=value and optional [cluster] KEY=value sections."""
    global_kv, per_cluster = {}, {}
    section = None
    if not path or not os.path.exists(path):
        return global_kv, per_cluster
    with open(path, encoding='utf-8') as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith('#'):
                continue
            if s.startswith('[') and s.endswith(']'):
                section = s[1:-1].strip()
                per_cluster.setdefault(section, {})
                continue
            if '=' not in s:
                continue
            k, v = s.split('=', 1)
            k, v = k.strip(), v.strip()
            if '.' in k and section is None:
                c, rk = k.split('.', 1)
                per_cluster.setdefault(c.strip(), {})[rk.strip()] = v
            elif section:
                per_cluster[section][k] = v
            else:
                global_kv[k] = v
    return global_kv, per_cluster


def classify_and_strip(env_dict):
    """Return (stored_config, omitted_secret_keys). Fails closed on unknown keys or secret values."""
    config = {}
    omitted = []
    for k in sorted(env_dict):
        v = str(env_dict[k])
        if k in LOCAL_SECRET_KEYS or SECRET_KEY_RE.search(k):
            omitted.append(k)
            continue
        if k not in STORE_ALLOWLIST:
            raise ConfigError(f'unclassified key {k!r}: add it to LOCAL_SECRET_KEYS, PRIVATE_ID_KEYS, or PUBLIC_SAFE_KEYS')
        if SECRET_VAL_RE.search(v):
            raise ConfigError(f'value of {k!r} looks like a secret/key material; refusing to store')
        config[k] = v
    return config, sorted(set(omitted))


def check_prefix_private(https_url, urlopen=urllib.request.urlopen):
    """Require HTTP 403 anonymously before uploading anything to config/."""
    req = urllib.request.Request(https_url, method='HEAD')
    try:
        with urlopen(req, timeout=10) as resp:
            code = getattr(resp, 'status', 200)
            raise ConfigError(f'privacy check FAILED: {https_url} returned HTTP {code} (expected 403)')
    except urllib.error.HTTPError as exc:
        if exc.code == 403:
            return True
        raise ConfigError(f'privacy check FAILED: {https_url} returned HTTP {exc.code} (expected 403)') from exc
    except ConfigError:
        raise
    except Exception as exc:
        raise ConfigError(f'privacy check FAILED: could not probe {https_url}: {exc}') from exc


def build_record(cluster, env_dict, now=None):
    config, omitted = classify_and_strip(env_dict)
    return {
        'v': 1,
        'cluster': cluster,
        'updated_ts': int(time.time() if now is None else now),
        'config': config,
        'omitted_secret_keys': omitted,
    }


def rebuild_env(record, global_secrets=None, cluster_secrets=None):
    """Merge stored config + local secrets. Returns (env_text, missing_secret_keys)."""
    global_secrets = global_secrets or {}
    cluster_secrets = cluster_secrets or {}
    merged = dict(record.get('config') or {})
    missing = []
    for k in record.get('omitted_secret_keys') or []:
        if k in cluster_secrets:
            merged[k] = cluster_secrets[k]
        elif k in global_secrets:
            merged[k] = global_secrets[k]
        else:
            missing.append(k)
    lines = [f'{k}={merged[k]}' for k in sorted(merged)]
    return '\n'.join(lines) + '\n', missing


def diff_config(local_env, remote_record):
    """Compare non-secret keys between local .env and remote config/<cluster>.json."""
    local_cfg, _ = classify_and_strip(local_env)
    remote_cfg = remote_record.get('config') or {}
    keys = sorted(set(local_cfg) | set(remote_cfg))
    diffs = []
    for k in keys:
        lv, rv = local_cfg.get(k), remote_cfg.get(k)
        if lv != rv:
            diffs.append((k, lv, rv))
    return diffs


def default_clusters_dir():
    here = os.path.dirname(os.path.abspath(__file__))
    orch = os.path.join(os.path.dirname(here), 'orchestrator')
    if orch not in sys.path:
        sys.path.insert(0, orch)
    import watchdog as W
    return W.clusters_dir()


def _probe_url(bucket, region):
    return f'https://{bucket}.s3.{region}.amazonaws.com/config/_privacy_probe.json'


def _s3_put(bucket, cluster, record):
    uri = f's3://{bucket}/config/{cluster}.json'
    raw = json.dumps(record, indent=1).encode('utf-8')
    r = subprocess.run(['aws', 's3', 'cp', '-', uri, '--content-type', 'application/json',
                        '--only-show-errors'], input=raw, capture_output=True, timeout=60)
    if r.returncode:
        raise RuntimeError((r.stderr.decode('utf-8', 'replace').strip() or 'aws s3 cp failed'))


def _s3_list_configs(bucket):
    r = subprocess.run(['aws', 's3api', 'list-objects-v2', '--bucket', bucket,
                        '--prefix', 'config/', '--output', 'json'],
                       capture_output=True, text=True, timeout=30)
    if r.returncode:
        raise RuntimeError(r.stderr.strip() or 'list-objects-v2 failed')
    data = json.loads(r.stdout) if r.stdout.strip() else {}
    names = []
    for o in data.get('Contents') or []:
        key = o.get('Key', '')
        if key.startswith('config/') and key.endswith('.json') and '/' not in key[len('config/'):]:
            names.append(key[len('config/'):-5])
    return sorted(names)


def _s3_get(bucket, cluster):
    uri = f's3://{bucket}/config/{cluster}.json'
    r = subprocess.run(['aws', 's3', 'cp', uri, '-', '--only-show-errors'],
                       capture_output=True, timeout=60)
    if r.returncode:
        raise RuntimeError(r.stderr.decode('utf-8', 'replace').strip() or f'missing {uri}')
    return json.loads(r.stdout.decode('utf-8'))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name in ('verify-privacy', 'push', 'pull', 'diff'):
        p = sub.add_parser(name)
        p.add_argument('--bucket', default=None)
        p.add_argument('--region', default='us-east-2')
        if name in ('push', 'diff'):
            p.add_argument('--clusters-dir', default=None)
        if name == 'push':
            p.add_argument('--dry-run', action='store_true')
        if name == 'pull':
            p.add_argument('--out-dir', default=None)
            p.add_argument('--secrets', default=DEFAULT_SECRETS_FILE)
            p.add_argument('--force', action='store_true')
    a = ap.parse_args(argv)
    if not a.bucket:
        a.bucket = default_bucket_from_jobs_uri()
    if not a.bucket:
        sys.exit('missing --bucket (and no s3:// URI found in PISOT_JOBS or ~/.config/pisot/jobs_uri)')
    if a.cmd == 'verify-privacy':
        check_prefix_private(_probe_url(a.bucket, a.region))
        print(f'ok: {_probe_url(a.bucket, a.region)} returned HTTP 403')
        return 0
    if a.cmd == 'push':
        check_prefix_private(_probe_url(a.bucket, a.region))
        cdir = a.clusters_dir or default_clusters_dir()
        files = sorted(f for f in os.listdir(cdir) if f.endswith('.env'))
        if not files:
            sys.exit(f'no *.env files found in {cdir}')
        for f in files:
            cluster = f[:-4]
            rec = build_record(cluster, parse_env(os.path.join(cdir, f)))
            if a.dry_run:
                print(f'would push config/{cluster}.json ({len(rec["config"])} keys, omitted {len(rec["omitted_secret_keys"])} secrets)')
            else:
                _s3_put(a.bucket, cluster, rec)
                print(f'pushed config/{cluster}.json ({len(rec["config"])} keys, omitted {len(rec["omitted_secret_keys"])} secrets)')
        return 0
    if a.cmd == 'pull':
        out_dir = a.out_dir or DEFAULT_CACHE_DIR
        os.makedirs(out_dir, exist_ok=True)
        g_sec, c_sec = parse_secrets(a.secrets)
        for cluster in _s3_list_configs(a.bucket):
            dest = os.path.join(out_dir, f'{cluster}.env')
            if os.path.exists(dest) and not a.force:
                print(f'skip {dest} (exists; pass --force to overwrite)')
                continue
            rec = _s3_get(a.bucket, cluster)
            text, missing = rebuild_env(rec, g_sec, c_sec.get(cluster))
            with open(dest, 'w', encoding='utf-8') as out:
                out.write(text)
            try:
                os.chmod(dest, 0o600)
            except OSError:
                pass
            msg = f'wrote {dest}'
            if missing:
                msg += f' (missing secrets: {", ".join(missing)})'
            print(msg)
        return 0
    if a.cmd == 'diff':
        cdir = a.clusters_dir or default_clusters_dir()
        exit_code = 0
        for f in sorted(f for f in os.listdir(cdir) if f.endswith('.env')):
            cluster = f[:-4]
            rec = _s3_get(a.bucket, cluster)
            diffs = diff_config(parse_env(os.path.join(cdir, f)), rec)
            if diffs:
                exit_code = 1
                print(f'{cluster}: {len(diffs)} difference(s)')
                for k, lv, rv in diffs:
                    print(f'  {k}: local={lv!r} remote={rv!r}')
            else:
                print(f'{cluster}: in sync')
        return exit_code
    return 1


if __name__ == '__main__':
    sys.exit(main())
