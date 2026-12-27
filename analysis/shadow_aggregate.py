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

Nodes per first coefficient E_1 (which values of E_1 the search effort goes to):
  … --by-e1 --test-run <run id>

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


def _e1_label(prefix):
    """The E_1 range of a piece, from `subtask_attempt.prefix` (its first range):
    an int when E_1 is fixed (every piece of the first queue and of its resumes
    and splits), 'lo..hi' or 'lo..' for a wider or open range, None when the
    event carries no prefix (an older ledger)."""
    try:
        lo, hi = prefix[0][0], prefix[0][1]
    except (TypeError, IndexError, KeyError):
        return None
    if not isinstance(lo, int):
        return None
    if hi == lo:
        return lo
    return f'{lo}..' if hi is None else f'{lo}..{hi}'


def by_first_coefficient(recs):
    """Nodes per value of the first coefficient E_1, for each cell.

    recs: parsed shadow-ledger events (dicts) from one run or from many shards.
    Returns {(case, t, delta, L): {'nodes': N, 'pieces': n, 'rows': [...]}} where
    each row, ordered by E_1 descending, is
        {'e1', 'a1', 'nodes', 'share', 'pieces', 'attempts', 'timeouts',
         'sec', 'enum_sec', 'check_sec', 'lost_sec'}
    a1 = 2 t L - E_1 (the certificates' A_1; not the pipeline's own a1, which is
    A_1 + delta L).  Every spec or piece `subtask_attempt` counts once, with the
    nodes of that attempt only (a resumed piece does not recount the nodes its
    stopped run already counted), so the rows add up to the cell's search nodes.
    Attempts without a `prefix` are kept in a row with e1 None, so the total still
    matches the cell.  `pieces` counts distinct spec_hash values, `attempts` all
    attempts.  Measurement only: nothing here feeds any proof decision."""
    cells = {}
    for rec in recs:
        if rec.get('event') != 'subtask_attempt' or rec.get('kind') not in ('spec', 'piece'):
            continue
        try:
            cell = (rec['case'], rec['t'], rec['delta'], rec['L'])
        except KeyError:
            continue
        e1 = _e1_label(rec.get('prefix'))
        row = cells.setdefault(cell, {}).setdefault(e1, {
            'nodes': 0, 'attempts': 0, 'timeouts': 0, 'sec': 0.0, 'enum_sec': 0.0,
            'check_sec': 0.0, 'lost_sec': 0.0, 'hashes': set()})
        nodes = rec.get('nodes') if isinstance(rec.get('nodes'), int) else 0
        sec = rec.get('elapsed') if isinstance(rec.get('elapsed'), (int, float)) else (
            rec.get('attempt_wall_sec') if isinstance(rec.get('attempt_wall_sec'), (int, float)) else 0.0)
        ph = rec.get('phases') or {}
        row['nodes'] += nodes
        row['attempts'] += 1
        row['sec'] += sec
        row['enum_sec'] += ph.get('enum_sec') or 0.0
        row['check_sec'] += (ph.get('qparts_sec') or 0.0) + (ph.get('filter_sec') or 0.0)
        if rec.get('outcome') == 'timeout':
            row['timeouts'] += 1
            row['lost_sec'] += sec
        if rec.get('spec_hash'):
            row['hashes'].add(rec['spec_hash'])
    out = {}
    for cell, rows in cells.items():
        _case, t, _delta, L = cell
        total = sum(r['nodes'] for r in rows.values())
        order = sorted((k for k in rows if isinstance(k, int)), reverse=True)
        order += sorted((k for k in rows if isinstance(k, str)))
        order += [None] if None in rows else []
        table = []
        for k in order:
            r = rows[k]
            table.append({
                'e1': k, 'a1': (2 * t * L - k) if isinstance(k, int) else None,
                'nodes': r['nodes'], 'share': (r['nodes'] / total if total else None),
                'pieces': len(r['hashes']), 'attempts': r['attempts'],
                'timeouts': r['timeouts'], 'sec': round(r['sec'], 3),
                'enum_sec': round(r['enum_sec'], 3), 'check_sec': round(r['check_sec'], 3),
                'lost_sec': round(r['lost_sec'], 3)})
        out[cell] = {'nodes': total, 'pieces': sum(x['pieces'] for x in table), 'rows': table}
    return out


def e1_table_lines(profile, cell):
    """Markdown table for one cell of by_first_coefficient(), for report.md."""
    rows = profile[cell]['rows']
    lines = ['| E_1 | A_1 | Nodes | Share | Seconds |', '|---|---|---|---|---|']
    for r in rows:
        share = f"{100.0 * r['share']:.2f}%" if r['share'] is not None else '?'
        e1 = '?' if r['e1'] is None else str(r['e1'])
        a1 = '?' if r['a1'] is None else str(r['a1'])
        lines.append(f"| {e1} | {a1} | {r['nodes']:,} | {share} | {r['sec']:,.1f} |")
    return lines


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
    ap.add_argument('--by-e1', action='store_true',
                    help='also print the nodes per first coefficient E_1 for each cell '
                         '(needs ledgers written with the piece prefix; older ones give one row)')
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
    if args.by_e1:
        prof = by_first_coefficient([rec for _s, _l, rec in events])
        summary['by_e1'] = {'%s%d d%d L%d' % cell: v for cell, v in sorted(prof.items())}
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
