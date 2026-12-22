#!/usr/bin/env python3
"""Multi-shard balance monitor for Pisot cluster runs.

Checks 2+ shard status.json URLs (or local files) and sends an ntfy alert ONLY if
sharding is greatly unbalanced:
  - One shard finished while another still has >=35% of its tasks remaining, OR
  - Fastest shard's progress fraction exceeds slowest shard's by >=30 percentage points
    (once at least 20% average progress has elapsed).

Usage:
  python3 cluster/check_shard_balance.py --urls https://.../shard0.json https://.../shard1.json --ntfy-topic pisot-search
"""
import argparse, json, sys, time, urllib.parse, urllib.request


def load_status(src):
    if src.startswith('http://') or src.startswith('https://'):
        sep = '&' if '?' in src else '?'
        raw = urllib.request.urlopen(f'{src}{sep}ts={int(time.time())}', timeout=15).read()
        if raw[:2] == b'\x1f\x8b':  # status files are uploaded gzipped
            import gzip
            raw = gzip.decompress(raw)
        return json.loads(raw.decode('utf-8-sig'))
    with open(src, 'r', encoding='utf-8-sig') as f:
        return json.load(f)


def send_ntfy(topic, title, body):
    req = urllib.request.Request(
        f'https://ntfy.sh/{urllib.parse.quote(topic)}',
        data=body.encode('utf-8'),
        headers={'Title': title, 'Priority': 'high'},
        method='POST',
    )
    urllib.request.urlopen(req, timeout=15).read()


def check_once(sources, min_gap=0.30):
    rows = []
    for s in sources:
        d = load_status(s)
        done = int(d.get('completed_tasks', 0))
        act = len(d.get('active_tasks', []))
        tot = int(d.get('total_tasks', done + act)) or max(done + act, 1)
        frac = done / tot
        rows.append((d.get('host', s), done, tot, act, frac))
    if len(rows) < 2:
        return False, 'Need >=2 shards'
    fracs = [r[4] for r in rows]
    hi, lo = max(fracs), min(fracs)
    avg = sum(fracs) / len(fracs)
    finished_any = any(r[3] == 0 and r[1] > 0 for r in rows)
    unbalanced = (finished_any and (1.0 - lo) >= 0.35) or (avg >= 0.20 and (hi - lo) >= min_gap)
    summary = '\n'.join(f'  {h}: {d}/{t} ({100*f:.1f}%, active={a})' for h, d, t, a, f in rows)
    return unbalanced, summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--urls', nargs='+', required=True)
    ap.add_argument('--ntfy-topic', default='pisot-search')
    ap.add_argument('--min-gap', type=float, default=0.30)
    ap.add_argument('--interval', type=int, default=0, help='if >0, poll every N seconds')
    args = ap.parse_args()

    alerted = False
    while True:
        unbal, summary = check_once(args.urls, min_gap=args.min_gap)
        if unbal and not alerted:
            alerted = True
            send_ntfy(args.ntfy_topic, 'Pisot Sharding Unbalanced', summary)
            print('[ALERT] Sharding unbalanced:\n' + summary, flush=True)
        elif not unbal:
            alerted = False
        if args.interval <= 0:
            break
        time.sleep(args.interval)


if __name__ == '__main__':
    main()
