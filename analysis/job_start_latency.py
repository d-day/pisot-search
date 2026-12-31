#!/usr/bin/env python3
"""How long from `job.py start` until a node starts the job? Read-only.

  python3 analysis/job_start_latency.py pull OUT.json       # needs boto3 and S3 read access; ~15 s
  python3 analysis/job_start_latency.py report OUT.json [--svg docs/assets/job_start_latency.svg]

`pull` copies two things from the job list's bucket into one file: every job spec and `where` note
(`queue/jobs/`), and the cost ledger's per-minute records (`cost/minutes/`). `report` needs only the
standard library.

A job is counted when it was never restarted (`started_ts == created_ts`) and a node noted its first
start (`where/<job>@<node>.json`, `first_ts`). The wait is `first_ts - created_ts`. Each job falls in
one class, decided from the ledger of the node that started it (docs/JOBS.md, "How fast a job starts"):

  behind another job  the node spent more than 60 s on other jobs between creation and the start
  powered off         otherwise, and the node had no ledger record covering the creation second
  already on          otherwise (the node was in its grace period, idle or held)
"""
import argparse
import bisect
import collections
import json
import os
import sys
import time

SLACK_SEC = 90          # a ledger record covers its stretch plus this much (records are per minute)
BEHIND_SEC = 60         # more than this on another job in the wait: the job queued behind it
CLASSES = ('already on', 'powered off', 'behind another job')
# Commit 1f0c0970 made a node read the job list every 5 s instead of every 30 s (2026-12-26 13:31 -0500).
# A node runs it from its next update, so the new system is read off the jobs whose start a node wrote
# as a `where` note: that code (dcba2d3c, 2026-12-27) is built on the 5 s default. Jobs from before the
# change, whose start comes from the ledger, are the old system. Jobs in between have unknown code.
POLL_CHANGE_TS = 1798309880      # 2026-12-26T18:31:20Z
ERAS = ('new', 'old')


def pull(out):
    import boto3
    from concurrent.futures import ThreadPoolExecutor
    uri = open(os.path.expanduser('~/.config/pisot/jobs_uri')).read().strip().rstrip('/')
    bucket, _, prefix = uri[len('s3://'):].partition('/')
    s3 = boto3.client('s3')

    def keys(pfx):
        token, found = None, []
        while True:
            kw = dict(Bucket=bucket, Prefix=pfx, **({'ContinuationToken': token} if token else {}))
            r = s3.list_objects_v2(**kw)
            found += [o['Key'] for o in r.get('Contents') or [] if o['Key'].endswith('.json') or o['Key'].endswith('.jsonl')]
            if not r.get('IsTruncated'):
                return found
            token = r['NextContinuationToken']

    def get(k):
        return s3.get_object(Bucket=bucket, Key=k)['Body'].read().decode('utf-8', 'replace')

    with ThreadPoolExecutor(16) as ex:
        spec_keys, where_keys, hour_keys = (keys(f'{prefix}/spec/'), keys(f'{prefix}/where/'), keys('cost/minutes/'))
        specs = [json.loads(b) for b in ex.map(get, spec_keys)]
        wheres = [json.loads(b) for b in ex.map(get, where_keys)]
        hours = list(ex.map(get, hour_keys))
    ledger = {}
    for body in hours:
        for line in body.splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and 'ts' in r and 'node' in r:
                ledger[(r['node'], r['ts'])] = {k: r.get(k) for k in ('ts', 'secs', 'node', 'kind', 'id')}
    keep = ('id', 'created_ts', 'started_ts', 'kind', 'proof')
    json.dump({'pulled_at': int(time.time()),
               'specs': {s['id']: {k: s.get(k) for k in keep} for s in specs if 'id' in s},
               'where': [{k: w.get(k) for k in ('job', 'node', 'first_ts', 'last_ts')} for w in wheres],
               'ledger': sorted(ledger.values(), key=lambda r: (r['node'], r['ts']))}, open(out, 'w'))
    print(f'{len(specs)} jobs, {len(wheres)} where notes, {len(ledger)} ledger records -> {out}', file=sys.stderr)


def classify(data):
    """[{id, node, wait, cls, created}] for every countable job."""
    by_node = collections.defaultdict(list)
    for r in data['ledger']:
        by_node[r['node']].append(r)
    for recs in by_node.values():
        recs.sort(key=lambda r: r['ts'])
    first = {}      # job id -> (first start, node, where the time came from)
    for w in data['where']:
        if w.get('first_ts') and (w['job'] not in first or w['first_ts'] < first[w['job']][0]):
            first[w['job']] = (w['first_ts'], w['node'], 'note')
    # Jobs from before the nodes wrote `where` notes: the first ledger record that names the job.
    # Against jobs that have both, it is a median 0 s and a 90th percentile 1 s later than the note.
    for r in data['ledger']:
        if r['kind'] in ('test', 'proof') and r.get('id') in data['specs'] and \
                (r['id'] not in first or (first[r['id']][2] == 'ledger' and r['ts'] < first[r['id']][0])):
            first[r['id']] = (r['ts'], r['node'], 'ledger')
    out = []
    for jid, s in data['specs'].items():
        if jid not in first or s['started_ts'] != s['created_ts']:
            continue
        f, node, src = first[jid]
        c = s['created_ts']
        if f < c:
            continue
        recs = by_node.get(node, [])
        if not recs:
            continue            # no ledger for this node: cannot say what it was doing
        other = sum(max(0, min(r['ts'] + r['secs'], f) - max(r['ts'], c)) for r in recs
                    if r['kind'] in ('test', 'proof') and r.get('id') != jid and r['ts'] <= f and r['ts'] + r['secs'] >= c)
        starts = [r['ts'] for r in recs]
        i = bisect.bisect_right(starts, c) - 1
        kind = next((recs[j]['kind'] for j in (i, i - 1) if j >= 0
                     and recs[j]['ts'] <= c <= recs[j]['ts'] + recs[j]['secs'] + SLACK_SEC), 'off')
        if other > BEHIND_SEC:
            cls = 'behind another job'
        elif kind in ('off', 'boot'):
            cls = 'powered off'
        else:
            cls = 'already on'
        out.append({'id': jid, 'node': node, 'wait': f - c, 'cls': cls, 'created': c, 'src': src,
                    'era': 'new' if src == 'note' else 'old' if c < POLL_CHANGE_TS else 'transition'})
    return out


def pct(values, p):
    v = sorted(values)
    return v[int(p * (len(v) - 1))]


def fmt(sec):
    return f'{sec} s' if sec < 120 else f'{sec / 60:.1f} min' if sec < 7200 else f'{sec / 3600:.1f} h'


def stats(rows):
    table = {}
    for cls in CLASSES:
        v = [r['wait'] for r in rows if r['cls'] == cls]
        if v:
            table[cls] = {'n': len(v), 'min': min(v), 'p50': pct(v, .5), 'p90': pct(v, .9), 'max': max(v),
                          'within_60s': sum(1 for x in v if x <= 60), 'within_300s': sum(1 for x in v if x <= 300)}
    return table


COLORS = {'already on': '#2a9d8f', 'powered off': '#e9a23b', 'behind another job': '#c8553d'}


def svg(rows, table, old=()):
    """Cumulative share of jobs started within a wait, one line per class, log time axis.
    old: waits of the earlier system's `already on` jobs, drawn dashed for comparison."""
    import math
    w, h, left, right, top, bottom = 760, 468, 64, 24, 114, 56
    lo, hi = math.log10(5), math.log10(4 * 3600)
    X = lambda s: left + (math.log10(max(s, 5)) - lo) / (hi - lo) * (w - left - right)
    Y = lambda share: top + (1 - share) * (h - top - bottom)
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img" font-family="system-ui,sans-serif" font-size="12">',
         '<title>How long jobs waited before a node started them</title>',
         f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
         f'<text x="{left}" y="22" font-size="14" font-weight="600" fill="#222">Share of jobs a node had started, by time since job.py start</text>']
    for share in (0, .25, .5, .75, 1):
        o.append(f'<line x1="{left}" x2="{w - right}" y1="{Y(share):.1f}" y2="{Y(share):.1f}" stroke="#ddd"/>')
        o.append(f'<text x="{left - 8}" y="{Y(share) + 4:.1f}" text-anchor="end" fill="#555">{int(share * 100)}%</text>')
    for s, label in ((10, '10 s'), (30, '30 s'), (60, '1 min'), (300, '5 min'), (900, '15 min'), (3600, '1 h')):
        o.append(f'<line x1="{X(s):.1f}" x2="{X(s):.1f}" y1="{top}" y2="{h - bottom}" stroke="#eee"/>')
        o.append(f'<text x="{X(s):.1f}" y="{h - bottom + 18}" text-anchor="middle" fill="#555">{label}</text>')
    o.append(f'<text x="{(left + w - right) / 2:.0f}" y="{h - 10}" text-anchor="middle" fill="#555">time from start of the job to the node starting it (log scale)</text>')
    for k, cls in enumerate(CLASSES):
        v = sorted(r['wait'] for r in rows if r['cls'] == cls)
        if not v:
            continue
        pts = [(X(v[0]), Y(0))] + [(X(x), Y((i + 1) / len(v))) for i, x in enumerate(v)]
        d = ' '.join(f'{px:.1f},{py:.1f}' for px, py in pts)
        o.append(f'<polyline points="{d}" fill="none" stroke="{COLORS[cls]}" stroke-width="2.5"/>')
        t = table[cls]
        ly = 46 + k * 18
        o.append(f'<line x1="{left + 12}" x2="{left + 36}" y1="{ly - 4}" y2="{ly - 4}" stroke="{COLORS[cls]}" stroke-width="2.5"/>')
        o.append(f'<text x="{left + 42}" y="{ly}" fill="#222">{cls}: {t["n"]} jobs, median {fmt(t["p50"])}, 90% by {fmt(t["p90"])}</text>')
    if old:
        v = sorted(r['wait'] for r in old)
        pts = [(X(v[0]), Y(0))] + [(X(x), Y((i + 1) / len(v))) for i, x in enumerate(v)]
        d = ' '.join(f'{px:.1f},{py:.1f}' for px, py in pts)
        o.append(f'<polyline points="{d}" fill="none" stroke="{COLORS["already on"]}" stroke-width="2" stroke-dasharray="6 4"/>')
        ly = 46 + len(CLASSES) * 18
        o.append(f'<line x1="{left + 12}" x2="{left + 36}" y1="{ly - 4}" y2="{ly - 4}" stroke="{COLORS["already on"]}" stroke-width="2" stroke-dasharray="6 4"/>')
        o.append(f'<text x="{left + 42}" y="{ly}" fill="#222">already on, before the 5 s poll: {len(v)} jobs, median {fmt(pct(v, .5))}</text>')
    o.append('</svg>')
    return '\n'.join(o)


def report(path, svg_path):
    data = json.load(open(path))
    rows = classify(data)
    if not rows:
        sys.exit('no countable jobs in the file')
    iso = lambda t: time.strftime('%Y-%m-%d', time.gmtime(t))
    tables = {}
    for era in ERAS + ('transition',):
        part = [r for r in rows if r['era'] == era]
        if not part:
            continue
        tables[era] = stats(part)
        lo, hi = min(r['created'] for r in part), max(r['created'] for r in part)
        print(f'\n{era}: {len(part)} jobs created {iso(lo)} to {iso(hi)} (UTC)')
        print(f'{"class":20s} {"n":>4s} {"min":>8s} {"median":>8s} {"p90":>8s} {"max":>8s}  <=60s  <=5min')
        for cls, t in tables[era].items():
            print(f'{cls:20s} {t["n"]:4d} {fmt(t["min"]):>8s} {fmt(t["p50"]):>8s} {fmt(t["p90"]):>8s} {fmt(t["max"]):>8s}'
                  f'  {t["within_60s"]:4d}  {t["within_300s"]:4d}')
    if svg_path:
        new = [r for r in rows if r['era'] == 'new']
        old = [r for r in rows if r['era'] == 'old' and r['cls'] == 'already on']
        with open(svg_path, 'w', encoding='utf-8', newline='\n') as f:
            f.write(svg(new, tables['new'], old) + '\n')
        print(f'chart -> {svg_path}')
    return tables


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = p.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('pull')
    a.add_argument('out')
    b = sub.add_parser('report')
    b.add_argument('file')
    b.add_argument('--svg')
    args = p.parse_args(argv)
    if args.cmd == 'pull':
        pull(args.out)
    else:
        report(args.file, args.svg)


if __name__ == '__main__':
    main()
