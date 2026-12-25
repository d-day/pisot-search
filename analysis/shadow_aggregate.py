#!/usr/bin/env python3
"""Merge shadow-ledger egress chunks into one JSONL + phase-share summary.

watch_status.py tail-syncs each shard's shadow_ledger.jsonl to the status
bucket as deterministic chunks:

    shadow/<shard>/gen<NNNN>/part-<start:012d>-<end:012d>.jsonl

This tool lists/downloads those chunks (S3, GCS, or a local directory
mirror), merges them deduped by event_id and ordered by
(ts_wall, shard, generation, byte offset), and prints a basic summary:
events by type, and for spec subtask_attempt events the phase-time shares
(enum / qparts / filter, with prefilter/amgm/lll sub-phases) and the
timeout rate. Measurement only; nothing here feeds any proof decision.

Usage:
  python3 analysis/shadow_aggregate.py --s3-uri s3://<status-bucket>/shadow/ \
      --out merged_shadow.jsonl
  python3 analysis/shadow_aggregate.py --gcs-uri gs://<status-bucket>/shadow/
  python3 analysis/shadow_aggregate.py --local-dir ./shadow_mirror/

Test runs (PISOT_MODE=speculative) are left out unless asked for:
  … --test-run <run id>    only that run
  … --work all             proof and test events together
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

CHUNK_RE = re.compile(
    r'shadow/(?P<shard>[^/]+)/gen(?P<gen>\d+)/part-(?P<start>\d+)-(?P<end>\d+)\.jsonl$')


def parse_chunk_key(key):
    """(shard, generation, start, end) for an egress chunk key, else None."""
    m = CHUNK_RE.search(key or '')
    if not m:
        return None
    return (m.group('shard'), int(m.group('gen')),
            int(m.group('start')), int(m.group('end')))


def merge_chunks(chunks):
    """chunks: iterable of (key, text). Returns (events, stats) where events
    is a list of (sort_key, raw_line, parsed) deduped by event_id (falling
    back to a line hash) and ordered by ts_wall then file position."""
    seen = set()
    events = []
    stats = {'chunks': 0, 'lines': 0, 'duplicates': 0, 'unparseable': 0,
             'ignored_keys': 0}
    for key, text in chunks:
        meta = parse_chunk_key(key)
        if meta is None:
            stats['ignored_keys'] += 1
            continue
        stats['chunks'] += 1
        shard, gen, start, _end = meta
        pos = start
        for line in text.splitlines():
            line_bytes = len(line.encode('utf-8')) + 1
            if line.strip():
                stats['lines'] += 1
                try:
                    rec = json.loads(line)
                except ValueError:
                    stats['unparseable'] += 1
                    pos += line_bytes
                    continue
                dedupe = rec.get('event_id') or hashlib.sha256(
                    line.encode('utf-8')).hexdigest()
                if dedupe in seen:
                    stats['duplicates'] += 1
                else:
                    seen.add(dedupe)
                    events.append(((rec.get('ts_wall') or '', shard, gen, pos),
                                   line, rec))
            pos += line_bytes
    events.sort(key=lambda e: e[0])
    return events, stats


def select(events, work='proof', test_run=''):
    """Proof events only (the default), one test run's, or everything. A
    shortened timer or a changed verifier in a test must not skew the timing
    figures of the real search."""
    if test_run:
        return [e for e in events if e[2].get('test_run') == test_run]
    if work == 'all':
        return events
    return [e for e in events
            if not e[2].get('test_run')
            and (e[2].get('run_mode') or 'proof') == 'proof']


PHASES = ('enum_sec', 'qparts_sec', 'filter_sec')
SUBPHASES = ('prefilter_sec', 'amgm_sec', 'lll_sec')


def summarize(events):
    """Phase-share / timeout summary over merged events (list of parsed)."""
    by_type = {}
    phase_tot = {p: 0.0 for p in PHASES + SUBPHASES}
    attempts = timeouts = 0
    attempt_wall = checkpoint = 0.0
    shards = set()
    for _sort, _line, rec in events:
        by_type[rec.get('event')] = by_type.get(rec.get('event'), 0) + 1
        if rec.get('event') != 'subtask_attempt' or rec.get('kind') != 'spec':
            continue
        attempts += 1
        if rec.get('outcome') == 'timeout':
            timeouts += 1
        ph = rec.get('phases') or {}
        for p in PHASES + SUBPHASES:
            if isinstance(ph.get(p), (int, float)):
                phase_tot[p] += ph[p]
        if isinstance(rec.get('attempt_wall_sec'), (int, float)):
            attempt_wall += rec['attempt_wall_sec']
        if isinstance(rec.get('checkpoint_sec'), (int, float)):
            checkpoint += rec['checkpoint_sec']
    phase_sum = sum(phase_tot[p] for p in PHASES)
    shares = {p: (round(100.0 * phase_tot[p] / phase_sum, 1)
                  if phase_sum > 0 else None) for p in PHASES}
    return {
        'events': len(events),
        'by_type': by_type,
        'spec_attempts': attempts,
        'timeout_rate': (round(timeouts / attempts, 4) if attempts else None),
        'phase_sec': {p: round(v, 3) for p, v in phase_tot.items()},
        'phase_share_pct': shares,
        'attempt_wall_sec': round(attempt_wall, 3),
        'checkpoint_sec': round(checkpoint, 3),
    }


def _list_local(root):
    out = []
    for dirpath, _dirs, files in os.walk(root):
        for name in sorted(files):
            path = os.path.join(dirpath, name)
            key = os.path.relpath(path, root)
            # Allow mirrors rooted either at the bucket or at shadow/.
            if parse_chunk_key(key) is None:
                key = os.path.join('shadow', key)
            with open(path, encoding='utf-8', errors='replace') as f:
                out.append((key, f.read()))
    return out


def _list_cloud(uri):
    """Download chunks under an s3:// or gs:// prefix to a temp dir."""
    tmp = tempfile.mkdtemp(prefix='shadow-agg-')
    try:
        if uri.startswith('s3://'):
            aws = shutil.which('aws') or os.path.expanduser('~/.local/bin/aws')
            subprocess.run([aws, 's3', 'sync', uri, tmp, '--only-show-errors'],
                           check=True, timeout=600)
        elif uri.startswith('gs://'):
            gcloud = shutil.which('gcloud') or os.path.expanduser(
                '~/google-cloud-sdk/bin/gcloud')
            subprocess.run([gcloud, 'storage', 'rsync', '-r', uri, tmp, '--quiet'],
                           check=True, timeout=600)
        else:
            raise ValueError(f'unsupported URI: {uri}')
        # rsync/sync root is the prefix itself (…/shadow/), so chunk keys
        # arrive as <shard>/genNNNN/…; _list_local re-adds the shadow/ part.
        return _list_local(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument('--s3-uri', help='s3://<status-bucket>/shadow/')
    src.add_argument('--gcs-uri', help='gs://<status-bucket>/shadow/')
    src.add_argument('--local-dir', help='local mirror of the shadow/ prefix')
    ap.add_argument('--out', default='',
                    help='write merged deduped JSONL here (default: summary only)')
    ap.add_argument('--work', choices=['proof', 'all'], default='proof',
                    help='proof events only (default), or test runs too')
    ap.add_argument('--test-run', default='', help='only this test run id')
    args = ap.parse_args(argv)

    chunks = (_list_local(args.local_dir) if args.local_dir
              else _list_cloud(args.s3_uri or args.gcs_uri))
    events, stats = merge_chunks(chunks)
    merged = len(events)
    events = select(events, args.work, args.test_run)
    summary = summarize(events)
    summary['left_out'] = merged - len(events)
    summary.update({f'merge_{k}': v for k, v in stats.items()})
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as f:
            for _sort, line, _rec in events:
                f.write(line + '\n')
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
