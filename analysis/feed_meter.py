#!/usr/bin/env python3
"""Is the 1-second dashboard worth it?

Reads the `meter` block each watcher puts in its full status feed and the
pulse relay's usage counters (GET /stats), then answers three questions:

  1. How much data flows: uploads and pulses per day per node, sizes.
  2. How much live viewing there is: viewer-hours per day, peak viewers.
  3. What that costs now (S3 every 30 s + free relay) against serving the
     same viewers from S3 alone at 1 s or 5 s, and how close the relay is
     to the Cloudflare free limits.

  python3 analysis/feed_meter.py                 # the feeds docs/dashboard.html reads
  python3 analysis/feed_meter.py URL [URL ...]   # other status feed URLs
  python3 analysis/feed_meter.py --relay https://<relay-host> --json

The relay address comes from the feeds' `pulse_url`, so it never has to be
written down. Standard library only.
"""
import argparse
import gzip
import json
import os
import re
import sys
import time
import urllib.request

# us-east-2 list prices (2026). S3 egress: the first 100 GB/month per account
# is free, shared with everything else in the account.
S3_PUT = 0.005 / 1000
S3_GET = 0.0004 / 1000
EGRESS_PER_GB = 0.09
NOT_MODIFIED_BYTES = 300          # a 304 reply: headers only
DASH_FULL_POLL_CAP_SEC = 10       # docs/dashboard.html: full feed polled at most every 10 s
# Cloudflare Workers Free plan, per day. Incoming WebSocket messages count
# 20:1 as requests; a Durable Object is billed at 128 MB while awake.
CF_FREE_REQUESTS = 100_000
CF_FREE_GB_S = 13_000
CF_WS_RATIO = 20
CF_DO_GB = 0.125
DAY = 86400.0
# Below this much live viewing per day the relay is not earning its keep.
LOW_VIEWER_HOURS = 0.5

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def fetch_json(url, timeout=15):
    req = urllib.request.Request(url, headers={'User-Agent': 'pisot-feed-meter',
                                               'Cache-Control': 'no-cache'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    if raw[:2] == b'\x1f\x8b':       # stored gzipped (Content-Encoding: gzip)
        raw = gzip.decompress(raw)
    return json.loads(raw)


def dashboard_feed_urls(path=os.path.join(REPO, 'docs', 'dashboard.html')):
    """The status feed URLs the dashboard reads by default."""
    with open(path, encoding='utf-8') as f:
        html = f.read()
    urls = re.findall(r"const DEFAULT_GCP = '(https://[^']+)'", html)
    block = re.search(r'const DEFAULT_AWS_LIST = \[(.*?)\];', html, re.S)
    if block:
        urls += re.findall(r"url: '(https://[^']+)'", block.group(1))
    return list(dict.fromkeys(urls))


def relay_stats_url(pulse_url):
    """wss://host/ws -> https://host/stats (ws:// -> http:// for local tests)."""
    m = re.match(r'^(wss?)://([^/]+)', pulse_url or '')
    if not m:
        return None
    return ('https' if m.group(1) == 'wss' else 'http') + '://' + m.group(2) + '/stats'


def feed_rates(feed, now):
    """Per-day rates from one feed's meter block (None if the watcher is older)."""
    m = feed.get('meter')
    if not isinstance(m, dict) or not m.get('since_ts'):
        return None
    span = max(60.0, now - float(m['since_ts']))
    per_day = DAY / span
    full_n, pulses = m.get('full_uploads', 0), m.get('pulses', 0)
    return {
        'feed': feed.get('feed_id') or feed.get('host') or '?',
        'host': feed.get('host'),
        'since_ts': m['since_ts'],
        'span_hours': span / 3600,
        'full_per_day': full_n * per_day,
        'full_avg_gz': (m.get('full_bytes', 0) / full_n) if full_n else 0,
        'full_failures': m.get('full_failures', 0),
        'pulses_per_day': pulses * per_day,
        'pulse_avg_bytes': (m.get('pulse_bytes', 0) / pulses) if pulses else 0,
        'pulse_failures': m.get('pulse_failures', 0),
        'pulse_connects': m.get('pulse_connects', 0),
        'full_interval_sec': feed.get('publish_interval_sec'),
    }


def relay_usage(stats, n_feeds, now, pulse_sec=1.0):
    """Per-day relay usage: newest complete day, today so far, 7-day average."""
    days = (stats or {}).get('days') or {}
    today = time.strftime('%Y-%m-%d', time.gmtime(now))
    elapsed_today = max(60.0, now % DAY)
    rows = []
    for day in sorted(days, reverse=True)[:7]:
        c = days[day]
        covered = elapsed_today if day == today else DAY
        scale = DAY / covered
        pulses = c.get('pulses_in', 0)
        # Each viewer gets every pulse, so delivered/pulses_in = mean viewers
        # while pulses flowed; n_feeds pulses arrive every pulse_sec.
        mean_viewers = c.get('delivered', 0) / pulses if pulses else 0.0
        active_sec = min(covered, pulses * pulse_sec / max(1, n_feeds))
        requests = (pulses / CF_WS_RATIO + c.get('node_connects', 0)
                    + c.get('viewer_connects', 0) + c.get('viewers_rejected', 0) + c.get('snapshots', 0))
        rows.append({
            'day': day,
            'partial': day == today,
            'pulses_in': pulses,
            'mean_viewers': mean_viewers,
            'viewer_hours': mean_viewers * active_sec / 3600 * scale,
            'peak_viewers': c.get('peak_viewers', 0),
            'viewer_connects': c.get('viewer_connects', 0) * scale,
            'viewers_rejected': c.get('viewers_rejected', 0),
            'dropped': c.get('dropped_rate', 0) + c.get('dropped_size', 0),
            'requests_pct': 100 * requests * scale / CF_FREE_REQUESTS,
            'gb_s_pct': 100 * active_sec * CF_DO_GB * scale / CF_FREE_GB_S,
            'delivered_mb': c.get('delivered_bytes', 0) * scale / 1e6,
        })
    full_days = [r for r in rows if not r['partial']] or rows
    avg = {k: sum(r[k] for r in full_days) / len(full_days)
           for k in ('viewer_hours', 'requests_pct', 'gb_s_pct', 'mean_viewers')} if full_days else {}
    return {'days': rows, 'avg': avg,
            'viewers_now': (stats or {}).get('viewers_now'),
            'nodes_now': (stats or {}).get('nodes_now')}


def costs(rates, viewer_hours):
    """USD/day for the current split design and for S3-only alternatives,
    for the same nodes and the same amount of live viewing."""
    nodes = [r for r in rates if r]
    n = len(nodes)
    gz = (sum(r['full_avg_gz'] for r in nodes) / n) if n else 3500.0
    view_sec = viewer_hours * 3600

    def s3_only(period):
        puts = n * DAY / period
        gets = view_sec / period * n                  # each viewer reads every feed
        gb = gets * gz / 1e9
        return {'usd': puts * S3_PUT + gets * S3_GET + gb * EGRESS_PER_GB,
                'puts': puts, 'gets': gets, 'egress_gb': gb}

    puts = sum(r['full_per_day'] for r in nodes)
    full_every = max([r['full_interval_sec'] or 30 for r in nodes] or [30])
    poll = min(DASH_FULL_POLL_CAP_SEC, max(1.0, full_every))
    gets = view_sec / poll * n
    changed = gets * min(1.0, poll / full_every)   # full replies; the rest are 304s
    gb = (changed * gz + (gets - changed) * NOT_MODIFIED_BYTES) / 1e9
    split = {'usd': puts * S3_PUT + gets * S3_GET + gb * EGRESS_PER_GB,
             'puts': puts, 'gets': gets, 'egress_gb': gb}
    return {'split_now': split, 's3_only_1s': s3_only(1.0), 's3_only_5s': s3_only(5.0),
            'avg_full_gz': gz, 'nodes': n}


def verdict(usage, cost):
    lines = []
    avg = usage.get('avg') or {}
    days = usage.get('days') or []
    if not days:
        lines.append('No relay counters yet: the relay is not deployed or no node has a '
                     'token, so dashboards read the full feeds alone.')
        return lines
    vh = avg.get('viewer_hours', 0)
    if vh < LOW_VIEWER_HOURS:
        lines.append(f'Live viewing is low ({vh:.2f} viewer-hours/day). The relay is free but '
                     'mostly unwatched; switching it off (unset PISOT_PULSE_URL on the nodes) '
                     'loses nothing but 1 s updates for occasional visitors.')
    else:
        saved = cost['s3_only_1s']['usd'] - cost['split_now']['usd']
        lines.append(f'Live viewing ~{vh:.1f} viewer-hours/day. Serving that from S3 alone at '
                     f'1 s would cost ${cost["s3_only_1s"]["usd"]:.2f}/day; the split costs '
                     f'${cost["split_now"]["usd"]:.3f}/day (saves ${saved:.2f}/day).')
    top = max(avg.get('requests_pct', 0), avg.get('gb_s_pct', 0))
    if top >= 90:
        lines.append(f'Relay is at {top:.0f}% of a Cloudflare free limit: on a bad day pulses stop '
                     'until 00:00 UTC (dashboards fall back to 30 s). Slow the pulse '
                     '(PISOT_STATUS_INTERVAL=1) or move to Workers Paid ($5/month).')
    if any(d['viewers_rejected'] for d in days):
        lines.append('Viewers were turned away at MAX_VIEWERS; raise it in cluster/relay/wrangler.toml.')
    return lines


def render(rates, usage, cost, lines):
    out = ['Feeds (meter counts restart with the watcher)']
    out.append(f'  {"feed":<20} {"since":>7} {"full/day":>9} {"gz KB":>6} '
               f'{"pulses/day":>11} {"pulse B":>8} {"fails":>6}')
    for r in rates:
        if r is None:
            continue
        out.append(f'  {r["feed"][:20]:<20} {r["span_hours"]:>6.1f}h {r["full_per_day"]:>9.0f} '
                   f'{r["full_avg_gz"] / 1024:>6.1f} {r["pulses_per_day"]:>11.0f} '
                   f'{r["pulse_avg_bytes"]:>8.0f} {r["full_failures"] + r["pulse_failures"]:>6}')
    old = sum(1 for r in rates if r is None)
    if old:
        out.append(f'  ({old} feed(s) have no meter yet: older watcher)')
    out.append('')
    out.append('Relay (per UTC day; today scaled up from the time so far)')
    if usage['days']:
        out.append(f'  {"day":<11} {"viewer-h":>8} {"peak":>5} {"mean":>5} {"joins":>6} '
                   f'{"req %":>6} {"GB-s %":>7} {"drops":>6}')
        for d in usage['days']:
            out.append(f'  {d["day"] + ("*" if d["partial"] else ""):<11} {d["viewer_hours"]:>8.2f} '
                       f'{d["peak_viewers"]:>5} {d["mean_viewers"]:>5.2f} {d["viewer_connects"]:>6.0f} '
                       f'{d["requests_pct"]:>6.1f} {d["gb_s_pct"]:>7.1f} {d["dropped"]:>6}')
        out.append(f'  now: {usage["viewers_now"]} viewer(s), {usage["nodes_now"]} node(s) connected')
    else:
        out.append('  no counters')
    out.append('')
    if not cost['nodes']:
        out.append('Cost: no metered node yet (nodes need the new watch_status.py)')
        out.append('')
        return '\n'.join(out + lines)
    out.append(f'Cost per day for {cost["nodes"]} node(s) and the viewing above '
               f'(full feed {cost["avg_full_gz"] / 1024:.1f} KB gzipped)')
    for key, label in (('split_now', 'now: S3 every 30 s + relay (free)'),
                       ('s3_only_1s', 'S3 only, 1 s'), ('s3_only_5s', 'S3 only, 5 s')):
        c = cost[key]
        out.append(f'  {label:<36} ${c["usd"]:>7.3f}   {c["puts"]:>8.0f} PUT  '
                   f'{c["gets"]:>9.0f} GET  {c["egress_gb"]:>6.2f} GB out')
    out.append('  (S3 egress is free for the first 100 GB/month across the account; the '
               'figures assume it is used up)')
    out.append('')
    out += lines
    return '\n'.join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('feeds', nargs='*', help='status feed URLs (default: the dashboard\'s)')
    ap.add_argument('--relay', help='relay base URL (default: from the feeds\' pulse_url)')
    ap.add_argument('--json', action='store_true', help='print the numbers as JSON')
    args = ap.parse_args(argv)
    now = time.time()
    urls = args.feeds or dashboard_feed_urls()
    feeds, rates = [], []
    for url in urls:
        try:
            feed = fetch_json(url)
        except Exception as exc:     # a stopped node's feed may be missing
            print(f'  [warn] {url.rsplit("/", 1)[-1]}: {type(exc).__name__}: {exc}', file=sys.stderr)
            continue
        feeds.append(feed)
        rates.append(feed_rates(feed, now))
    stats_url = (args.relay.rstrip('/') + '/stats') if args.relay else next(
        (relay_stats_url(f.get('pulse_url')) for f in feeds if f.get('pulse_url')), None)
    stats = None
    if stats_url:
        try:
            stats = fetch_json(stats_url)
        except Exception as exc:
            print(f'  [warn] relay stats: {type(exc).__name__}: {exc}', file=sys.stderr)
    n_feeds = sum(1 for r in rates if r and r['pulses_per_day'] > 0) or (stats or {}).get('nodes_now') or 1
    # Seconds between pulses, from the busiest feed's own meter (0.5 by default, 1 on older nodes).
    fastest = max((r['pulses_per_day'] for r in rates if r), default=0)
    pulse_sec = min(1.0, DAY / fastest) if fastest else 1.0
    usage = relay_usage(stats, n_feeds, now, pulse_sec)
    cost = costs(rates, (usage.get('avg') or {}).get('viewer_hours', 0.0))
    lines = verdict(usage, cost)
    if args.json:
        print(json.dumps({'feeds': [r for r in rates if r], 'relay': usage,
                          'cost_usd_per_day': cost, 'verdict': lines}, indent=2))
    else:
        print(render(rates, usage, cost, lines))
    return 0


if __name__ == '__main__':
    sys.exit(main())
