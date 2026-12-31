#!/usr/bin/env python3
"""The public status file of a flex node: status_flex_<cluster>.json (docs/ORACLE.md, "Flex nodes").

Written by node.sh acquire and release; for display and hints only. It is never the proof that a machine does or
does not exist, so a failed read or write only warns, and exits 0.

  flex_status.py prior --uri s3://bucket/status_oci_flex_1.json --cluster oci-flex-1
      prints the attempts in the file now, one JSON object per line (nothing if there is no file or it cannot be read)
  flex_status.py write --uri ... --cluster ... --state searching|created|no_capacity|account_limit|released|error
      [--attempts-file F] [--shape S --vcpus N --memory-gb N --hourly-usd X]
      writes the file; --uri is the node's own status URI, the file goes beside it

PUBLIC: every value is checked here, so no cloud ID, domain name or message text can get in. A domain is only its number.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

STATES = ('searching', 'created', 'no_capacity', 'account_limit', 'released', 'error')
OUTCOMES = ('created', 'no_capacity', 'limit', 'account_limit', 'error')
MAX_ATTEMPTS = 20
SHAPE_RE = re.compile(r'^[A-Za-z0-9._-]{1,40}$')
CLUSTER_RE = re.compile(r'^[A-Za-z0-9._-]{1,60}$')
AWS = os.environ.get('PISOT_AWS_BIN', 'aws')


def warn(msg):
    print(f'warning: flex status: {msg}', file=sys.stderr)


def status_uri(node_uri, cluster):
    """The folder of the node's own status object, plus status_flex_<cluster>.json."""
    if not node_uri.startswith('s3://') or '/' not in node_uri[5:]:
        return None
    return node_uri.rsplit('/', 1)[0] + f'/status_flex_{cluster}.json'


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return round(f, 4) if f == f and f not in (float('inf'), float('-inf')) else None


def clean_attempt(a):
    """One attempt with only the public fields, or None when it is not a usable attempt."""
    if not isinstance(a, dict):
        return None
    shape = a.get('shape')
    outcome = a.get('outcome')
    ts, vcpus, ad = _int(a.get('ts')), _int(a.get('vcpus')), _int(a.get('ad'))
    if not (isinstance(shape, str) and SHAPE_RE.match(shape)) or outcome not in OUTCOMES or ts is None or vcpus is None:
        return None
    return {'ts': ts, 'shape': shape, 'vcpus': vcpus, 'memory_gb': _int(a.get('memory_gb')), 'ad': ad,
            'hourly_usd': _num(a.get('hourly_usd')), 'outcome': outcome}


def read_object(uri):
    """The JSON object at the address, or None. A missing or unreadable file is None; callers only display."""
    try:
        r = subprocess.run([AWS, 's3', 'cp', uri, '-', '--only-show-errors'], capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        warn(f'could not read the old file ({type(e).__name__})')
        return None
    if r.returncode != 0:
        return None
    try:
        obj = json.loads(r.stdout.decode('utf-8'))
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def build(cluster, state, attempts, shape=None, vcpus=None, memory_gb=None, hourly_usd=None, now=None):
    if state not in STATES:
        raise ValueError(f'bad state {state!r}')
    if not CLUSTER_RE.match(cluster):
        raise ValueError('bad cluster name')
    rows = [c for c in (clean_attempt(a) for a in attempts) if c][-MAX_ATTEMPTS:]
    have = state == 'created' and shape and SHAPE_RE.match(shape)
    return {'v': 1, 'cluster': cluster, 'state': state, 'updated_ts': int(now if now is not None else time.time()),
            'shape': shape if have else None, 'vcpus': _int(vcpus) if have else None,
            'memory_gb': _int(memory_gb) if have else None, 'market': 'preemptible' if have else None,
            'hourly_usd': _num(hourly_usd) if have else None, 'attempts': rows}


def cmd_prior(a):
    uri = status_uri(a.uri, a.cluster)
    obj = read_object(uri) if uri else None
    for row in (obj or {}).get('attempts', []) if isinstance((obj or {}).get('attempts', []), list) else []:
        c = clean_attempt(row)
        if c:
            print(json.dumps(c, separators=(',', ':')))
    return 0


def cmd_write(a):
    uri = status_uri(a.uri, a.cluster)
    if not uri:
        warn('no usable PISOT_STATUS_S3_URI, so no status file is written')
        return 0
    attempts = []
    if a.attempts_file and os.path.exists(a.attempts_file):
        with open(a.attempts_file) as f:
            for line in f:
                try:
                    attempts.append(json.loads(line))
                except ValueError:
                    continue
    try:
        doc = build(a.cluster, a.state, attempts, a.shape, a.vcpus, a.memory_gb, a.hourly_usd)
    except ValueError as e:
        warn(str(e))
        return 0
    body = json.dumps(doc, separators=(',', ':')).encode()
    try:
        r = subprocess.run([AWS, 's3', 'cp', '-', uri, '--content-type', 'application/json',
                            '--cache-control', 'no-cache, max-age=0', '--only-show-errors'],
                           input=body, capture_output=True, timeout=30)
        if r.returncode != 0:
            warn(f'could not write {os.path.basename(uri)}; it is for display only')
        else:
            print(f'flex status: {os.path.basename(uri)} now says {a.state}')
    except (OSError, subprocess.TimeoutExpired) as e:
        warn(f'could not write the file ({type(e).__name__}); it is for display only')
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name in ('prior', 'write'):
        p = sub.add_parser(name)
        p.add_argument('--uri', required=True)
        p.add_argument('--cluster', required=True)
        if name == 'write':
            p.add_argument('--state', required=True, choices=STATES)
            p.add_argument('--attempts-file', default='')
            p.add_argument('--shape')
            p.add_argument('--vcpus')
            p.add_argument('--memory-gb')
            p.add_argument('--hourly-usd')
    a = ap.parse_args(argv)
    return {'prior': cmd_prior, 'write': cmd_write}[a.cmd](a)


if __name__ == '__main__':
    sys.exit(main())
