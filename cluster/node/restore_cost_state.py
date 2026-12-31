#!/usr/bin/env python3
"""Give a node on a fresh disk the spending its old machine had (docs/ORACLE.md, "Flex nodes").

A node keeps its lifetime spend only in cost_state.json on its own disk. A flex node is made again on a FRESH disk,
so that file is gone and the budget would start again at $0. The node's own last status feed (PISOT_STATUS_S3_URI)
still holds cum_usd and cum_elapsed_sec, so when the file is missing this copies them into it. run.sh calls this
BEFORE the status sidecar overwrites the feed with the new machine's first report.

  restore_cost_state.py --uri s3://bucket/status_x.json --cost-state $DATA/cost_state.json

Exit 0, and what it did on one line:
  present   cost_state.json is already there: nothing is read, nothing changes (every node that has the file)
  none      the feed OBJECT does not exist (404 / NoSuchKey; the node has never reported): spend really is 0
  restored  cost_state.json written from the feed
Exit 4: the feed could not be read (a missing bucket, no URI, any error), or does not hold a spend. That is NOT zero. The caller must keep the node
from taking paid work and say why (run.sh sets PISOT_HOLD=1).
"""
import argparse
import gzip
import json
import os
import subprocess
import sys
import time

AWS = os.environ.get('PISOT_AWS_BIN', 'aws')



def bucket_exists(uri):
    """True only when S3 confirms the bucket is there. `aws s3 cp` prints the same "(404) ... Not Found" for a missing
    object and a missing bucket (seen with aws-cli 2.44.5, 2026-12-31), so a new node's first start needs this question."""
    bucket = uri.split('://', 1)[-1].split('/', 1)[0]
    try:
        return subprocess.run([AWS, 's3api', 'head-bucket', '--bucket', bucket], capture_output=True, timeout=60).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def is_missing_object(err):
    """True only for "this OBJECT is not there". A missing bucket ("The specified bucket does not exist", NoSuchBucket),
    a bare "(404) Not Found" (a missing bucket gives it too: fetch asks bucket_exists) and every other failure are errors, never "spent nothing"."""
    low = err.lower()
    if 'nosuchbucket' in low or 'bucket' in low:
        return False
    if 'nosuchkey' in low or 'specified key does not exist' in low:
        return True
    return '(404)' in err and 'key' in low and 'does not exist' in low


def fetch(uri):
    """('ok', bytes) | ('missing', None) | ('error', reason). Only a clear "no such object" is missing."""
    try:
        r = subprocess.run([AWS, 's3', 'cp', uri, '-', '--only-show-errors'], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 'error', type(e).__name__
    if r.returncode == 0:
        return 'ok', r.stdout
    err = r.stderr.decode('utf-8', 'replace')
    if is_missing_object(err) or ('(404)' in err and bucket_exists(uri)):
        return 'missing', None
    return 'error', f'aws exit {r.returncode}'


def spend_from(raw):
    """(cum_usd, cum_elapsed_sec) from a feed body, or None when it does not hold both."""
    try:
        if raw[:2] == b'\x1f\x8b':
            raw = gzip.decompress(raw)
        feed = json.loads(raw.decode('utf-8'))
        usd, sec = float(feed['cum_usd']), float(feed['cum_elapsed_sec'])
    except (ValueError, KeyError, TypeError, OSError, EOFError, UnicodeDecodeError):
        return None
    if not (usd >= 0 and sec >= 0) or usd != usd or sec != sec or usd == float('inf') or sec == float('inf'):
        return None
    return usd, sec


def restore(uri, path, tries=3, wait=5.0, sleep=time.sleep):
    """Returns (exit code, one-line answer)."""
    if os.path.exists(path):
        return 0, 'present'
    if not uri:
        return 4, 'unreadable: no status URI, so the old spend cannot be looked up; spend is NOT assumed to be 0'
    why = ''
    for i in range(max(1, tries)):
        if i:
            sleep(wait)
        kind, val = fetch(uri)
        if kind == 'missing':
            return 0, 'none (the feed does not exist: a new node, spend 0)'
        if kind == 'ok':
            got = spend_from(val)
            if got:
                tmp = path + '.tmp'
                with open(tmp, 'w') as f:
                    json.dump({'cum_usd': round(got[0], 4), 'cum_elapsed_sec': round(got[1], 1),
                               'updated_ts': int(time.time()), 'restored_from': 'status feed'}, f)
                os.replace(tmp, path)
                return 0, f'restored cum_usd={got[0]:.3f} cum_elapsed_sec={got[1]:.0f} from the last status feed'
            why = 'the feed has no usable cum_usd and cum_elapsed_sec'
        else:
            why = f'the feed could not be read ({val})'
    return 4, f'unreadable: {why} after {max(1, tries)} tries; spend is NOT assumed to be 0'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--uri', default='')
    ap.add_argument('--cost-state', required=True)
    ap.add_argument('--tries', type=int, default=3)
    ap.add_argument('--wait', type=float, default=5.0)
    a = ap.parse_args(argv)
    rc, msg = restore(a.uri, a.cost_state, a.tries, a.wait)
    print(f'[restore-spend] {msg}')
    return rc


if __name__ == '__main__':
    sys.exit(main())
