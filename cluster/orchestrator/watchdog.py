#!/usr/bin/env python3
"""Orchestrator watchdog: restarts preempted nodes, leaves parked ones off, and
publishes status_orchestrator.json for the dashboard's orchestrator bar.

    python3 cluster/orchestrator/watchdog.py            # loop every ORCH_CHECK_SEC
    python3 cluster/orchestrator/watchdog.py --once     # one round, then exit
    python3 cluster/orchestrator/watchdog.py --dry-run  # say what it would start

It drives the same cluster files and provider code as cluster/ops (lib.sh), so
AWS, GCP and Oracle nodes are handled alike. It reads state and starts nodes, and
deploys and deletes nothing. It stops exactly one kind of thing, and only when
ORCH_STOP_OFF_GUESTS=1: an Oracle instance whose guest has powered itself off but
which Oracle still lists as RUNNING and bills (docs/ORACLE.md). Nothing else is ever
stopped (docs/ORCHESTRATOR.md).

Settings (environment, or KEY=value lines in ~/.config/pisot/orchestrator.env):
  ORCH_CLUSTERS        cluster names under cluster/ops/clusters/; NAME:watch = report only
  ORCH_CHECK_SEC       seconds between rounds (default 120)
  ORCH_PUBLISH_SEC     seconds between status-file uploads inside a round (default 30, at least 10; 0 = once
                       per round). Keeps the file's time and CPU line fresh between the slower checks
  ORCH_STATUS_S3_URI   where to publish the status file (optional)
  ORCH_HOST, ORCH_SHAPE  labels for the bar (default: hostname, none)
  ORCH_BUDGET_USD      total budget shown on the bar (optional)
  ORCH_CPU_MINUTES     1 = record this machine's CPU as one mean per minute, and put the last 7 days' median,
                       95th percentile and share of minutes at or over Oracle's idle line in the status file
                       (off by default; docs/ORCHESTRATOR.md, "CPU minute log")
  ORCH_CPU_MINUTES_FILE  where the minutes go (default ~/.cache/pisot/cpu_minutes.jsonl)
  ORCH_CPU_WARN        1 = with the minute log on, send an alert when the last 24 h come close to Oracle's idle
                       line, and again at each worse level (off by default; "CPU minute log" in docs/ORCHESTRATOR.md)
  ORCH_STOP_OFF_GUESTS 1 = send Oracle an API STOP for a node whose guest powered itself off (its own parked
                       marker, no feed update since) while Oracle still lists it RUNNING and bills it. The
                       guest is already off, so nothing is lost. Off by default; counted in the status file
  ORCH_PULSE_URL       pulse relay base URL (cluster/relay): with ORCH_PULSE_TOKEN, a small pulse goes
                       out every second, so the dashboard's orchestrator dot beats like a node's
  ORCH_PULSE_TOKEN     the relay's node token; keep it in the env file (chmod 600), never in git
  NTFY_TOPIC           alerts: budget cap, repeated failed starts, unreadable markers
  PISOT_BARK_KEY       the same alerts through Bark (docs/NOTIFICATIONS.md); either or both.
                       Also turns on the Bark delete reaper: nodes register below-high
                       notices under queue/bark/ in the status bucket, and this process
                       deletes each one only after verifying its claim (node down, node
                       checked in healthy, or TTL passed). A lingering notice is an
                       unverified claim. Needs s3:GetObject, s3:DeleteObject and
                       s3:ListBucket on queue/bark/* (docs/ORCHESTRATOR.md)
  PISOT_BARK_SERVER    self-hosted Bark server (default https://api.day.app)
  ORCH_BARK_POLL_SEC   seconds between Bark registry checks (default 5; 0 = once per round)
  ORCH_BARK_REGISTRY_URI  registry base (default queue/bark/ in the status bucket)

A stopped node is started again only when all of these hold:
  * it is not parked (stop.sh or test.sh end wrote s3://<bucket>/parked/<cluster>.json);
  * its status feed can be read, and says it neither finished nor hit 95% of its budget;
  * its feed is not a test run (a test node powers itself off when the test is over).
Anything unreadable means "do not start" for this round: a wrong start costs money,
a skipped one only waits for the next round.
"""
import argparse
import collections
import gzip
import json
import math
import os
import re
import signal
import threading
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, 'cluster'))
import live_settings  # noqa: E402
import node_facts  # noqa: E402
from node_facts import clusters_dir  # noqa: E402
OPS = os.environ.get('PISOT_OPS_DIR') or os.path.join(REPO, 'cluster', 'ops')
CONF = os.environ.get('PISOT_ORCH_ENV') or os.path.expanduser('~/.config/pisot/orchestrator.env')
PIPELINE = os.path.join(REPO, 'muse-resume', 'pipeline')
FAILS_BEFORE_ALERT = 3
GUARD_REFUSED_RC = 3       # lib.sh snapshot_volume_guard: a snapshot-inspection volume is attached, so the node is not started
BUDGET_FRACTION = 0.95
PULSE_EVERY_SEC = 1.0
PUBLISH_EVERY_SEC = 30      # default for ORCH_PUBLISH_SEC
PUBLISH_MIN_SEC = 10        # the least it may be set to (0 turns it off)
PULSE_LOG_EVERY_SEC = 300
CPU_SAMPLE_SEC = 1.0        # this machine's CPU, one reading a second (the dashboard bar's sparkline)
CPU_KEEP = 120              # readings kept for the status file: the last two minutes
CPU_MINUTE_MIN_SAMPLES = 45  # a minute with fewer one-second readings (start-up, a stall) is not recorded
CPU_LOG_SLACK_DAYS = 1      # the minutes file keeps this many days past the rule's window before it is rewritten
CPU_LOG_DEFAULT = '~/.cache/pisot/cpu_minutes.jsonl'
CPU_DAILY_DAYS = 7          # the dashboard's little bars: one per UTC day, newest last
CPU_DAILY_MIN_MINUTES = 60  # a day with fewer recorded minutes is not drawn
CPU_WATCH_FACTOR = 3.0      # "watch": the last 24 h have under this many times the share of busy minutes the rule needs
CPU_RISK_MIN_COVERAGE = 0.9  # no warning level is worked out from a window that is less recorded than this
CPU_RISK_LEVELS = ('watch', 'low', 'idle')
IDLE_RULE = os.path.join(HERE, 'idle_rule.json')
IDLE_RULE_DEFAULT = {'cpu_pct': 20.0, 'percentile': 95.0, 'days': 7.0}    # used only if idle_rule.json cannot be read
STATUS_STALE_SEC = 300
REPORT_SILENT_SEC = 900
BARK_POLL_SEC = 5            # default for ORCH_BARK_POLL_SEC: how often the delete registry is checked
BARK_FEED_FRESH_SEC = 90     # a started node is healthy while its status feed is this fresh
BARK_OFF_SILENCE_SEC = 180   # feed silence that, with no provider answer, confirms a node is down
BARK_STATE_CHECK_SEC = 30    # at most one fresh provider state check per node per this long
LEAK_RE = re.compile(
    r'(?:s3://|gs://|ntfy\.sh/|ocid1\.|arn:aws|\bi-[0-9a-f]{17}\b|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b|-----BEGIN)'
)
OK_NODE_REASONS = ('out of work', 'idle', 'finished', 'completed')


def log(msg):
    print(f"[{time.strftime('%H:%M:%SZ', time.gmtime())}] {msg}", flush=True)


def load_conf(path=CONF):
    """KEY=value lines (no shell): the file only names clusters and labels."""
    conf = {}
    if os.path.exists(path):
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    k, v = line.split('=', 1)
                    conf[k.strip()] = v.strip().strip('"').strip("'")
    for k, v in os.environ.items():
        if k.startswith('ORCH_') or k in ('NTFY_TOPIC', 'PISOT_BARK_KEY', 'PISOT_BARK_SERVER', 'OCI_AUTH'):
            conf[k] = v
    return conf


def read_cpu_times(path='/proc/stat'):
    """(busy, total) jiffies of the whole machine from /proc/stat, or None where there is none (not Linux)."""
    try:
        with open(path) as f:
            parts = f.readline().split()
        vals = [int(x) for x in parts[1:9]]     # user nice system idle iowait irq softirq steal
    except (OSError, ValueError):
        return None
    if not parts or parts[0] != 'cpu' or len(vals) < 5:
        return None
    return sum(vals) - vals[3] - vals[4], sum(vals)


def cpu_pct(prev, cur):
    """Busy share between two readings, 0 to 100 with one decimal; None when there is nothing to compare."""
    if not prev or not cur or cur[1] <= prev[1]:
        return None
    return round(max(0.0, min(100.0, 100.0 * (cur[0] - prev[0]) / (cur[1] - prev[1]))), 1)


def idle_rule(path=IDLE_RULE):
    """Oracle's idle rule {cpu_pct, percentile, days} from idle_rule.json,
    the same file keepalive.py reads. The built-in numbers are used only if the file cannot be read."""
    try:
        with open(path, encoding='utf-8') as f:
            rule = json.load(f)
        out = {k: float(rule[k]) for k in ('cpu_pct', 'percentile', 'days')}
    except (OSError, KeyError, TypeError, ValueError):
        return dict(IDLE_RULE_DEFAULT)
    if not (0 < out['cpu_pct'] < 100 and 0 < out['percentile'] < 100 and out['days'] > 0):
        return dict(IDLE_RULE_DEFAULT)
    return out


def nearest_rank(values, p):
    """Nearest rank, as keepalive.py does: the smallest value with at least p% of the values at or below it."""
    v = sorted(values)
    return v[max(0, math.ceil(p / 100.0 * len(v)) - 1)]


def need_share(n, rule):
    """The share of n minutes that must be at or over the line for the rule's percentile to reach it."""
    return (n - math.ceil(rule['percentile'] / 100.0 * n) + 1) / n


def daily_percentiles(pts, rule, days=CPU_DAILY_DAYS, min_minutes=CPU_DAILY_MIN_MINUTES):
    """The rule's percentile of each UTC day in `pts` [(minute_start_ts, mean_cpu_pct)], newest last, at most `days`
    days. A day with fewer than `min_minutes` recorded minutes is left out; today counts as a partial day."""
    by = {}
    for ts, p in pts:
        by.setdefault(int(ts // 86400), []).append(p)
    out = []
    for d, v in sorted(by.items()):
        if len(v) < min_minutes:
            continue
        share = sum(1 for p in v if p >= rule['cpu_pct']) / len(v)
        out.append({'day': time.strftime('%Y-%m-%d', time.gmtime(d * 86400)), 'minutes': len(v),
                    'pct': round(nearest_rank(v, rule['percentile']), 2), 'share_over': round(share, 4),
                    'ratio': round(share / need_share(len(v), rule), 2)})    # 1 = just passes the rule; the bar's colour
    return out[-days:]


def last_day_risk(pts, now, rule, verdict, coverage):
    """(risk, last24) for the idle-rule warning. last24 is the rule applied to the last 24 h alone; risk is
    None while that day is less than CPU_RISK_MIN_COVERAGE recorded (start-up, a long stall), else
      idle   the whole window already fails the rule (needs a window that is itself well recorded),
      low    the last 24 h alone would fail it,
      watch  the last 24 h pass, but with under CPU_WATCH_FACTOR times the share of busy minutes the rule needs,
      ok     otherwise."""
    vals = [p for ts, p in pts if ts >= now - 86400]
    n = len(vals)
    if not n:
        return None, {}
    over = sum(1 for p in vals if p >= rule['cpu_pct'])
    pct = nearest_rank(vals, rule['percentile'])
    need = need_share(n, rule)
    last24 = {'minutes': n, 'pct': round(pct, 2), 'share_over': round(over / n, 4), 'need_share': round(need, 4)}
    if n < CPU_RISK_MIN_COVERAGE * 1440:
        return None, last24
    if verdict == 'below' and coverage >= CPU_RISK_MIN_COVERAGE:
        return 'idle', last24
    if pct < rule['cpu_pct']:
        return 'low', last24
    if over / n < CPU_WATCH_FACTOR * need:
        return 'watch', last24
    return 'ok', last24


def summarize_minutes(minutes, now, rule):
    """What Oracle's rule would see in the recorded minutes: [(minute_start_ts, mean_cpu_pct)], newest last.
    The rule calls a machine idle when the percentile-th value of the last `days` days is under cpu_pct,
    which happens when no more than (100 - percentile)% of the minutes are at or over it."""
    expected = int(rule['days'] * 1440)
    pts = [(ts, p) for ts, p in minutes if ts >= now - rule['days'] * 86400]
    out = {'rule_cpu_pct': rule['cpu_pct'], 'rule_percentile': rule['percentile'], 'rule_days': rule['days'],
           'minutes': len(pts), 'minutes_expected': expected, 'coverage': round(len(pts) / expected, 3)}
    if not pts:
        return out
    vals = [p for _, p in pts]
    n = len(vals)
    over = sum(1 for p in vals if p >= rule['cpu_pct'])
    pct = nearest_rank(vals, rule['percentile'])
    out.update(since_ts=pts[0][0], last_ts=pts[-1][0], median=round(nearest_rank(vals, 50), 2), pct=round(pct, 2),
               minutes_over=over, share_over=round(over / n, 4),
               need_share=round((n - math.ceil(rule['percentile'] / 100.0 * n) + 1) / n, 4),
               verdict='above' if pct >= rule['cpu_pct'] else 'below')
    out['daily'] = daily_percentiles(pts, rule)
    risk, last24 = last_day_risk(pts, now, rule, out['verdict'], out['coverage'])
    out['last24'] = last24
    if risk is not None:
        out['risk'] = risk
    return out


def ops(cluster, script, dry_run=False, timeout=180):
    """Run a snippet with cluster/ops/lib.sh loaded for one cluster. Returns (rc, stdout)."""
    env = dict(os.environ, DRY_RUN='1' if dry_run else '0', PISOT_CLUSTERS_DIR=clusters_dir())
    cmd = ['bash', '-c', f'. "$1/lib.sh"; load_cluster "$2"; {script}', '_', OPS, cluster]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, ''
    if r.returncode and r.stderr.strip():
        log(f'{cluster}: {r.stderr.strip().splitlines()[-1]}')
    # A command that worked can still warn; the snapshot-volume check (lib.sh) warns and goes on when it cannot ask AWS.
    ops.warnings = [ln for ln in r.stderr.splitlines() if ln.startswith('warning:')]
    for ln in ops.warnings:
        log(f'{cluster}: {ln}')
    return r.returncode, r.stdout


ops.warnings = []


def is_truthy(val):
    return str(val or '').strip().lower() in ('1', 'on', 'yes', 'true')


def has_private_leak(text):
    """Return the matched pattern name/snippet if a public JSON payload looks like it contains a secret or URI."""
    m = LEAK_RE.search(text or '')
    return m.group(0) if m else None


def sibling_s3_uri(status_uri, filename):
    """s3://bucket/status_orchestrator.json -> s3://bucket/<filename>."""
    if not status_uri or not status_uri.startswith('s3://'):
        return ''
    bucket = status_uri[len('s3://'):].split('/', 1)[0]
    return f's3://{bucket}/{filename}' if bucket else ''


def load_fleet_meta():
    """{node_name: {vcpus, hourly_usd, takes_jobs, spot}} from the cluster files. Cores and price are a fallback for
    what a node's own feed does not say. `spot` is None when it is not known."""
    out = {}
    for name, n in node_facts.nodes(clusters_dir()).items():
        v, h, spot = n.get('vcpus'), n.get('hourly_usd'), n.get('spot')
        out[name] = {
            'vcpus': int(v) if isinstance(v, (int, float)) and v > 0 else None,
            'hourly_usd': float(h) if isinstance(h, (int, float)) and h >= 0 else None,
            'takes_jobs': n.get('takes_jobs') is not False,
            'spot': spot if isinstance(spot, bool) else None,
        }
    return out


def compute_availability(state, hold=None, hold_by=None, wake='off', budget_usd=None, spend_usd=None,
                         job=None, report_age_sec=None, grace_until=None, grace_stay=False, now=None):
    """Unambiguous availability label shared with job.py status and cold research AIs.
    RUNNING_GRACE: out of work and waiting to power itself off (grace_until in the future, or paused by stay_up)."""
    st = (state or 'unknown').lower()
    if st in ('pending', 'starting'):
        return 'PENDING'
    if st in ('stopping', 'shutting-down'):
        return 'STOPPING'
    if st == 'running':
        if report_age_sec is not None and report_age_sec > REPORT_SILENT_SEC:
            return 'RUNNING_SILENT'
        if job:
            return 'RUNNING_BUSY'
        if grace_stay or (grace_until is not None and now is not None and grace_until > now):
            return 'RUNNING_GRACE'
        return 'RUNNING_IDLE'
    if st == 'stopped':
        if budget_usd and budget_usd > 0 and spend_usd is not None and spend_usd >= budget_usd * BUDGET_FRACTION:
            return 'BUDGET_CAP'
        if hold:
            reason_l = str(hold).lower()
            is_ok_node_stop = (hold_by == 'node' and any(tok in reason_l for tok in OK_NODE_REASONS))
            if not is_ok_node_stop:
                return 'PARKED'
        return 'STOPPED_WAKEABLE' if wake == 'auto' else 'STOPPED_MANUAL'
    return 'UNKNOWN'


def cluster_info(cluster):
    fmt = (
        'printf "%s\\n" "$PROVIDER" "${PISOT_STATUS_S3_URI:-}" "${PISOT_BUDGET_USD:-0}" '
        '"${PISOT_NODE_NAME:-}" "${WAKE:-}" "${PISOT_HOURLY_USD:-}" "${PISOT_WORKERS:-}" '
        '"${PISOT_JOBS:+1}" "${PISOT_S3_QUEUE:+1}" "${NODE_SHAPE:-}" "${PISOT_LIVE_SETTINGS:-1}"'
    )
    rc, out = ops(cluster, fmt)
    if rc:
        return None
    parts = (out.splitlines() + [''] * 11)[:11]
    provider, status, budget, node_name, wake, hourly, workers, has_jobs, has_queue, node_shape, live = parts
    try:
        budget = float(budget or 0)
    except ValueError:
        budget = 0.0
    try:
        hourly_usd = float(hourly) if hourly != '' else None
        if hourly_usd is not None and hourly_usd < 0:
            hourly_usd = None
    except ValueError:
        hourly_usd = None
    try:
        workers_n = int(workers) if workers != '' else None
        if workers_n is not None and workers_n <= 0:
            workers_n = None
    except ValueError:
        workers_n = None
    return {
        'provider': provider,
        'status_uri': status,
        'budget': budget,
        'node_name': node_name or cluster,
        'wake': 'auto' if wake.strip().lower() == 'auto' else 'off',
        'hourly_usd': hourly_usd,
        'workers': workers_n,
        'jobs_enabled': bool(has_jobs),
        'queue_enabled': bool(has_queue),
        'node_shape': 'flex' if node_shape.strip().lower() == 'flex' else 'fixed',
        'live_off': live.strip() == '0',
    }


_S3_CLIENT = None
_S3_CLIENT_TRIED = False


def _s3_client():
    """Return a shared boto3 S3 client if installed, else None (falls back to aws CLI)."""
    global _S3_CLIENT, _S3_CLIENT_TRIED
    if not _S3_CLIENT_TRIED:
        _S3_CLIENT_TRIED = True
        try:
            import boto3
            _S3_CLIENT = boto3.client('s3')
        except Exception:
            _S3_CLIENT = None
    return _S3_CLIENT


def _split_s3_uri(uri):
    rest = uri[len('s3://'):]
    return rest.split('/', 1)


def s3_read(uri):
    """('ok', bytes) | ('missing', None) | ('error', message). Prefers boto3, falls back to aws CLI."""
    client = _s3_client() if uri.startswith('s3://') else None
    if client is not None:
        try:
            bucket, key = _split_s3_uri(uri)
            r = client.get_object(Bucket=bucket, Key=key)
            return 'ok', r['Body'].read()
        except Exception as exc:
            code = getattr(exc, 'response', {}).get('Error', {}).get('Code', '')
            if code in ('NoSuchKey', '404'):
                return 'missing', None
            return 'error', str(exc)[:200]
    try:
        r = subprocess.run(['aws', 's3', 'cp', uri, '-', '--only-show-errors'],
                           capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 'error', str(exc)
    if r.returncode == 0:
        return 'ok', r.stdout
    err = r.stderr.decode('utf-8', 'replace')
    if '(404)' in err or 'does not exist' in err or 'NoSuchKey' in err:
        return 'missing', None
    return 'error', (err.strip().splitlines() or ['aws s3 cp failed'])[-1]


def s3_list(uri):
    """('ok', [uri, ...]) | ('error', message): every object under an s3:// prefix.
    Prefers boto3, falls back to the aws CLI, like s3_read."""
    if not uri.startswith('s3://'):
        return 'error', f'not an s3 uri: {uri}'
    bucket, _, prefix = uri[len('s3://'):].partition('/')
    client = _s3_client()
    if client is not None:
        try:
            keys, token = [], None
            while True:
                kw = {'Bucket': bucket, 'Prefix': prefix}
                if token:
                    kw['ContinuationToken'] = token
                r = client.list_objects_v2(**kw)
                keys += [f"s3://{bucket}/{o['Key']}" for o in r.get('Contents', [])]
                if not r.get('IsTruncated'):
                    return 'ok', keys
                token = r.get('NextContinuationToken')
        except Exception as exc:
            return 'error', str(exc)[:200]
    try:
        r = subprocess.run(['aws', 's3', 'ls', '--recursive', uri],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 'error', str(exc)
    if r.returncode:
        return 'error', (r.stderr.strip().splitlines() or ['aws s3 ls failed'])[-1]
    keys = []
    for line in r.stdout.splitlines():
        parts = line.split(None, 3)          # date time size key
        if len(parts) == 4:
            keys.append(f's3://{bucket}/{parts[3]}')
    return 'ok', keys


def s3_delete(uri):
    """True when the object is gone. Prefers boto3, falls back to the aws CLI."""
    if not uri.startswith('s3://'):
        return False
    client = _s3_client()
    if client is not None:
        try:
            bucket, key = _split_s3_uri(uri)
            client.delete_object(Bucket=bucket, Key=key)
            return True
        except Exception as exc:
            log(f's3 delete {uri} failed: {exc}')
            return False
    try:
        r = subprocess.run(['aws', 's3', 'rm', uri, '--only-show-errors'],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        log(f's3 delete {uri} failed: {exc}')
        return False
    if r.returncode:
        log(f's3 delete {uri} failed: {(r.stderr.strip().splitlines() or ["aws s3 rm failed"])[-1]}')
    return r.returncode == 0


def parse_json(raw):
    if raw[:2] == b'\x1f\x8b':          # status files are uploaded gzipped
        raw = gzip.decompress(raw)
    return json.loads(raw.decode('utf-8'))


def parked_uri(status_uri, cluster):
    bucket = status_uri[len('s3://'):].split('/', 1)[0]
    return f's3://{bucket}/parked/{cluster}.json'


FLEX_STATES = ('searching', 'created', 'no_capacity', 'account_limit', 'released', 'error')
FLEX_OUTCOMES = ('created', 'no_capacity', 'limit', 'account_limit', 'error')
FLEX_SHOWN_ATTEMPTS = 5
_FLEX_SHAPE_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9.\-]{0,39}$')


def flex_status_uri(status_uri, cluster):
    """The step-2 status file of a flex node, in the folder of the node's own status feed (Interface C)."""
    if not status_uri or not status_uri.startswith('s3://') or '/' not in status_uri[len('s3://'):]:
        return ''
    return f"{status_uri.rsplit('/', 1)[0]}/status_flex_{cluster}.json"


def _num(v, lo=0, hi=1e6):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi else None


def clean_flex(doc):
    """Keep only the plain facts of a status_flex_<cluster>.json, or None if it is not a v1 file.
    Everything is re-checked here: the page treats this as data, and the public file must stay free of ids."""
    if not isinstance(doc, dict) or doc.get('v') != 1 or doc.get('state') not in FLEX_STATES:
        return None
    shape = doc.get('shape')
    out = {
        'state': doc['state'],
        'ts': int(doc['updated_ts']) if _num(doc.get('updated_ts'), 1, 4e9) is not None else None,
        'shape': shape if isinstance(shape, str) and _FLEX_SHAPE_RE.match(shape) else None,
        'vcpus': int(doc['vcpus']) if _num(doc.get('vcpus'), 1, 4096) is not None else None,
        'memory_gb': round(float(doc['memory_gb']), 1) if _num(doc.get('memory_gb'), 1, 65536) is not None else None,
        'market': 'preemptible' if doc.get('market') == 'preemptible' else None,
        'hourly_usd': round(float(doc['hourly_usd']), 4) if _num(doc.get('hourly_usd'), 0, 10000) is not None else None,
        'attempts': [],
    }
    tries = doc.get('attempts')
    for a in (tries if isinstance(tries, list) else []):
        if not isinstance(a, dict) or a.get('outcome') not in FLEX_OUTCOMES:
            continue
        sh = a.get('shape')
        out['attempts'].append({
            'ts': int(a['ts']) if _num(a.get('ts'), 1, 4e9) is not None else None,
            'shape': sh if isinstance(sh, str) and _FLEX_SHAPE_RE.match(sh) else None,
            'vcpus': int(a['vcpus']) if _num(a.get('vcpus'), 1, 4096) is not None else None,
            'memory_gb': round(float(a['memory_gb']), 1) if _num(a.get('memory_gb'), 1, 65536) is not None else None,
            'ad': int(a['ad']) if _num(a.get('ad'), 1, 99) is not None else None,
            'hourly_usd': round(float(a['hourly_usd']), 4) if _num(a.get('hourly_usd'), 0, 10000) is not None else None,
            'outcome': a['outcome'],
        })
    out['attempts'] = out['attempts'][-FLEX_SHOWN_ATTEMPTS:]
    return out


def flex_state_of(cloud_state, hold, flex):
    """Interface D flex_state, from what the cloud says and what the flex file says, or None when it cannot be told.
    The cloud is the truth about whether a machine exists; the file is only a hint (Interface C).
    `flex` is None when the file is missing, False when it could not be read."""
    if cloud_state in ('running', 'pending'):
        return 'running'
    if flex is False:
        return None                      # unreadable is never "no machine" or "reclaimed"
    if cloud_state in ('none', 'terminated'):
        if flex is None:
            return 'off'
        if flex['state'] == 'searching':
            return 'searching'
        if flex['state'] == 'no_capacity':
            return 'no_capacity'
        if flex['state'] == 'account_limit':
            return 'account_limit'   # not "nothing can be created": a smaller size may still be accepted
        if flex['state'] == 'created':
            return 'off' if hold else 'reclaimed'
        return 'off'
    if cloud_state == 'unknown':
        return None                      # the cloud could not be asked: say nothing rather than guess
    if flex is not None and flex['state'] == 'searching':
        return 'searching'
    return 'off'


def feed_verdict(feed, budget):
    """Why a stopped node should stay off, or None to start it."""
    usd = float(feed.get('cum_usd', feed.get('est_usd', 0.0)) or 0.0)
    if budget > 0 and usd >= budget * BUDGET_FRACTION:
        return f'budget ${usd:.2f} of ${budget:.2f}'
    run = feed.get('test_run')
    if isinstance(run, dict) and run.get('id'):
        return f"test run {run['id']} (a test node powers itself off)"
    active = feed.get('active_tasks', [])
    done = int(feed.get('completed_tasks', 0) or 0)
    if isinstance(active, list) and not active and done > 0:
        return f'finished ({done} tasks)'
    return None


def publish_every(value, every):
    """Seconds between status uploads inside a round: ORCH_PUBLISH_SEC, or 0 for "once per round".
    Empty or unreadable means the default; below PUBLISH_MIN_SEC means the minimum; 0, or a value that
    reaches the round length, means off."""
    try:
        n = PUBLISH_EVERY_SEC if value in (None, '') else int(value)
    except ValueError:
        n = PUBLISH_EVERY_SEC
    if n <= 0:
        return 0
    n = max(PUBLISH_MIN_SEC, n)
    return n if n < every else 0


class Watchdog:
    def __init__(self, conf, dry_run=False):
        self.conf, self.dry_run = conf, dry_run
        self.clusters = []
        for item in conf.get('ORCH_CLUSTERS', '').split():
            name, _, mode = item.partition(':')
            self.clusters.append((name, mode or 'restart'))
        self.every = max(30, int(conf.get('ORCH_CHECK_SEC', '120') or 120))
        self.publish_every = publish_every(conf.get('ORCH_PUBLISH_SEC'), self.every)
        self.republished = 0
        self.stop_off_guests = is_truthy(conf.get('ORCH_STOP_OFF_GUESTS'))
        self.guest_stops = {'stopped': 0, 'failed': 0}
        self.fails, self.alerted, self.alerts = {}, set(), []
        self.started_ts = int(time.time())
        self.last_check_ts = None
        self.cpu_reader = read_cpu_times
        self.cpu_prev = None
        self.cpu_lock = threading.Lock()
        self.cpu_pct = None
        self.cpu_hist = collections.deque(maxlen=CPU_KEEP)
        self.cpu_hist_ms = None
        self.cpu_stop = None
        self.cpu_thread = None
        # CPU minute log (ORCH_CPU_MINUTES): one mean a minute, kept for the rule's window and summarised in the file
        self.cpu_log = None                     # the minutes file's path while recording is on
        self.cpu_minutes = collections.deque()  # (minute start ts, mean busy %), newest last
        self.cpu_bucket = None                  # [minute number, busy jiffies, total jiffies, readings]
        self.cpu_summary = None                 # cached summary, dropped whenever a minute is added
        self.cpu_log_lines = 0                  # lines now in the file
        self.cpu_log_written = 0                # minutes appended since this start
        self.cpu_log_errors = 0                 # file writes that failed since this start
        self.cpu_log_loaded = 0                 # minutes read back from the file at start
        self.warn_cpu = is_truthy(conf.get('ORCH_CPU_WARN'))   # alert when the log nears Oracle's idle line (needs the log)
        self.rule = idle_rule()
        self.pulse = None           # a PulseSender (or any object with submit/close) while pulses are on
        self.pulse_feed = None
        self.pulse_url = None        # the dashboard's read-only relay address, advertised in the status file
        self.pulse_stop = None
        self.pulse_thread = None
        self.state = 'running'
        # Rich public status_fleet.json (off by default unless ORCH_PUBLISH_FLEET=1)
        self.publish_fleet = is_truthy(conf.get('ORCH_PUBLISH_FLEET'))
        self.publish_jobs = is_truthy(conf.get('ORCH_PUBLISH_JOBS'))
        self.jobs_uri = conf.get('ORCH_JOBS_URI', '').strip()
        try:
            self.jobs_done_limit = max(0, int(conf.get('ORCH_JOBS_DONE_LIMIT', '20') or 20))
        except ValueError:
            self.jobs_done_limit = 20
        # Alert for a job that is on while no node is awake to work on it (off by default: minutes, 0 = off)
        try:
            self.alert_unstaffed_sec = 60 * max(0, int(conf.get('ORCH_ALERT_UNSTAFFED_MIN', '0') or 0))
        except ValueError:
            self.alert_unstaffed_sec = 0
        self.unstaffed = {}         # job id -> {'seen': a node was seen running it, 'empty_since': ts or None}
        self.last_good_jobs = None
        self.job_store = None
        self.budget_unread = set()   # clusters whose live budget could not be read (logged once per outage)
        self.jobs_mod = None
        self.last_fleet_meta = {}
        self.last_feeds = {}
        self.last_flex = {}         # flex node -> cleaned status_flex file, None (missing) or False (unreadable)
        self.last_reports = {}
        self.last_rows = []
        self.last_jobs_doc = None
        self.publish_pulse_nodes = is_truthy(conf.get('ORCH_PULSE_NODES'))
        self.jobs_source = 'off'
        self.leak_blocks = 0
        self.owner = self.conf.get('ORCH_HOST') or socket.gethostname()
        self.lease_expires_ts = None
        # Active/standby multi-orchestrator (off by default: ORCH_LEASE_ENABLED=0)
        self.lease_enabled = is_truthy(conf.get('ORCH_LEASE_ENABLED'))
        self.orch_mode = (conf.get('ORCH_MODE') or ('auto' if self.lease_enabled else 'active')).strip().lower()
        self.host_feed_enabled = self.lease_enabled or is_truthy(conf.get('ORCH_HOST_FEED'))
        self.lease = None
        self.role = 'standby' if self.orch_mode == 'standby' else 'active'
        # Bark delete reaper (docs/NOTIFICATIONS.md): on when PISOT_BARK_KEY is set.
        try:
            poll = conf.get('ORCH_BARK_POLL_SEC')
            self.bark_poll_sec = BARK_POLL_SEC if poll in (None, '') else max(0, int(poll))
        except ValueError:
            self.bark_poll_sec = BARK_POLL_SEC
        self.bark_lock = threading.Lock()
        self.bark_deletes = {'seen': 0, 'deleted': 0, 'waiting': 0, 'failed': 0, 'last_ts': None}
        self.bark_bad_keys = set()       # malformed registry objects already logged once
        self.bark_state_checked = {}     # cluster -> ts of the last fresh provider check
        self.bark_stop = None
        self.bark_thread = None
        # CI limits desk (docs/CI_LIMITS.md): off unless ORCH_CI_LIMITS=1.
        self.ci_desk = None
        self.ci_stop = None
        self.ci_thread = None
        # Lowering a piece table from the dashboard (ddb_lower.py): off unless ORCH_DDB_LOWER=1.
        self.lower_desk = None
        self.lower_stop = None
        self.lower_thread = None

    def notify(self, title, body, key=None):
        """One alert per key until it clears. Kept for the bar either way."""
        self.alerts.append(f'{title}: {body}')
        if key is not None:
            if key in self.alerted:
                return
            self.alerted.add(key)
        topic = self.conf.get('NTFY_TOPIC', '')
        bark_key = self.conf.get('PISOT_BARK_KEY', '')
        log(f'ALERT {title}: {body}')
        if self.dry_run or not (topic or bark_key):
            return
        requests = []
        if topic:
            requests.append(('ntfy', urllib.request.Request(
                'https://ntfy.sh/' + urllib.parse.quote(topic), data=body.encode(),
                headers={'Title': title}, method='POST')))
        if bark_key:
            server = (self.conf.get('PISOT_BARK_SERVER') or 'https://api.day.app').rstrip('/')
            payload = {'device_key': bark_key, 'title': 'orchestrator',
                       'subtitle': title.upper(), 'body': body, 'group': 'event:orchestrator-alert',
                       'level': 'timeSensitive', 'id': uuid.uuid4().hex,
                       'icon': 'https://d-day.github.io/pisot-search/icons/warning.png',
                       'url': 'https://d-day.github.io/pisot-search/dashboard.html'}
            requests.append(('bark', urllib.request.Request(
                server + '/push', data=json.dumps(payload).encode(),
                headers={'Content-Type': 'application/json; charset=utf-8'}, method='POST')))
        for channel, req in requests:
            try:
                urllib.request.urlopen(req, timeout=15).read()
            except Exception as exc:  # an alert that cannot be sent must not stop the watchdog
                log(f'{channel} failed: {exc}')

    # ---- Bark delete reaper: delete a node's notice only after verifying it ----
    def bark_registry_base(self):
        """queue/bark/ in the status bucket, where nodes register notices to
        delete (pisot_ntfy.register_bark_delete). '' when no bucket is known."""
        base = (self.conf.get('ORCH_BARK_REGISTRY_URI') or '').strip().rstrip('/')
        if base:
            return base + '/'
        return sibling_s3_uri(self.conf.get('ORCH_STATUS_S3_URI', ''), 'queue/bark/')

    def _bark_cluster(self, node):
        """The cluster whose node name is `node` (or the cluster of that name)."""
        for cluster, meta in self.last_fleet_meta.items():
            if node in (cluster, (meta or {}).get('node_name')):
                return cluster
        return node if node in dict(self.clusters) else None

    def _bark_feed(self, cluster, now):
        """The node's status feed, fresh from S3 when the round's copy is
        stale or missing. Only called while a notice waits on it."""
        feed = self.last_feeds.get(cluster)
        updated = feed.get('updated_ts') if isinstance(feed, dict) else None
        if isinstance(updated, (int, float)) and now - updated <= BARK_FEED_FRESH_SEC:
            return feed
        uri = (self.last_fleet_meta.get(cluster) or {}).get('status_uri', '')
        if uri:
            kind, raw = s3_read(uri)
            if kind == 'ok':
                try:
                    feed = parse_json(raw)
                    self.last_feeds[cluster] = feed
                    return feed
                except (ValueError, OSError):
                    pass
        return feed if isinstance(feed, dict) else None

    def _bark_state(self, cluster, rows, now):
        """The provider's word on one node: the round's row, refreshed with a
        fresh node_state at most every BARK_STATE_CHECK_SEC while a powered-off
        notice waits on it. A round is up to ORCH_CHECK_SEC old, which would
        leave the notice lingering long after the machine stopped."""
        state = next((r.get('state') for r in rows if r.get('name') == cluster), None)
        if state in ('stopped', 'terminated', 'none'):
            return state
        if now - self.bark_state_checked.get(cluster, 0) < BARK_STATE_CHECK_SEC:
            return state
        self.bark_state_checked[cluster] = now
        rc, out = ops(cluster, 'node_state')
        fresh = out.strip() if rc == 0 else ''
        if fresh:
            for r in rows:
                if r.get('name') == cluster:
                    r['state'] = fresh
            return fresh
        return state

    def bark_verified(self, record, rows, now):
        """True when what the notice claimed is now confirmed:
        ttl     the TTL passed;
        healthy the node's status feed is fresh and newer than the notice;
        off     the provider says stopped/terminated/gone, or the feed has
                been silent since the notice for BARK_OFF_SILENCE_SEC.
        Anything unreadable is not verified: the notice lingers, which is
        the dead-man's switch working as intended."""
        verify = record.get('verify')
        sent_at = float(record.get('sent_at') or 0)
        if verify == 'ttl':
            return now >= sent_at + float(record.get('ttl') or 10)
        cluster = self._bark_cluster(record.get('node', ''))
        if cluster is None:
            return False
        if verify == 'healthy':
            feed = self._bark_feed(cluster, now)
            updated = feed.get('updated_ts') if isinstance(feed, dict) else None
            return isinstance(updated, (int, float)) and updated >= sent_at - 5 \
                and now - updated <= BARK_FEED_FRESH_SEC
        if verify == 'off':
            if self._bark_state(cluster, rows, now) in ('stopped', 'terminated', 'none'):
                return True
            feed = self._bark_feed(cluster, now)
            updated = feed.get('updated_ts') if isinstance(feed, dict) else None
            return isinstance(updated, (int, float)) and updated <= sent_at + 30 \
                and now - sent_at >= BARK_OFF_SILENCE_SEC
        return False

    def bark_delete(self, bark_id):
        """POST the Bark delete for one notice id. Failures are logged, never
        swallowed, and the registry record stays for the next check."""
        key = self.conf.get('PISOT_BARK_KEY', '')
        if not key or not bark_id:
            return False
        server = (self.conf.get('PISOT_BARK_SERVER') or 'https://api.day.app').rstrip('/')
        payload = {'device_key': key, 'id': bark_id, 'delete': 1}
        req = urllib.request.Request(
            server + '/push', data=json.dumps(payload).encode(),
            headers={'Content-Type': 'application/json; charset=utf-8'}, method='POST')
        try:
            urllib.request.urlopen(req, timeout=15).read()
            return True
        except Exception as exc:
            log(f'bark delete failed for notice {bark_id}: {exc}')
            return False

    def process_bark_registry(self, rows=None, now=None):
        """One pass over queue/bark/: delete every registered notice whose
        claim verifies, leave the rest lingering. Returns the counters,
        which also go in the status file. No Bark key, no reaper: the
        notices then linger, and the docs say so."""
        # The round and the reaper thread both call this; one pass at a time,
        # or both would delete the same notice and one would log a failure.
        with self.bark_lock:
            return self._process_bark_registry(rows, now)

    def _process_bark_registry(self, rows=None, now=None):
        now = time.time() if now is None else now
        rows = self.last_rows if rows is None else rows
        counts = {'seen': 0, 'deleted': 0, 'waiting': 0, 'failed': 0}
        base = self.bark_registry_base()
        if self.dry_run or not self.conf.get('PISOT_BARK_KEY') or not base:
            return counts
        kind, keys = s3_list(base)
        if kind != 'ok':
            log(f'bark registry list failed ({base}): {keys}')
            counts['failed'] += 1
            self.bark_deletes.update(counts, last_ts=int(now))
            return counts
        for uri in sorted(k for k in keys if k.endswith('.json')):
            counts['seen'] += 1
            kind, raw = s3_read(uri)
            try:
                record = parse_json(raw) if kind == 'ok' else None
            except (ValueError, OSError):
                record = None
            if not isinstance(record, dict) or not record.get('bark_id') \
                    or record.get('verify') not in ('ttl', 'healthy', 'off'):
                counts['failed'] += 1
                if uri not in self.bark_bad_keys:
                    self.bark_bad_keys.add(uri)
                    log(f'bark registry record unreadable, left in place: {uri}')
                continue
            if not self.bark_verified(record, rows, now):
                counts['waiting'] += 1
                continue
            if not self.bark_delete(record['bark_id']):
                counts['failed'] += 1
                continue
            if not s3_delete(uri):
                counts['failed'] += 1
                log(f'bark notice {record["bark_id"]} deleted but its registry record '
                    f'stays for a retry: {uri}')
                continue
            counts['deleted'] += 1
            log(f"bark deleted {record.get('event')!r} from {record.get('node')} "
                f"({record.get('verify')} verified)")
        self.bark_deletes.update(counts, last_ts=int(now))
        return counts

    def start_bark_reaper(self):
        """The registry check on its own thread, every ORCH_BARK_POLL_SEC, so a
        10 s TTL does not wait for the next round. Off without a Bark key, in
        dry runs, or with ORCH_BARK_POLL_SEC=0 (then each round checks)."""
        if self.dry_run or not self.conf.get('PISOT_BARK_KEY') or not self.bark_poll_sec \
                or not self.bark_registry_base():
            return False
        self.bark_stop = threading.Event()
        self.bark_thread = threading.Thread(target=self._bark_loop, daemon=True, name='orch-bark')
        self.bark_thread.start()
        log(f'bark delete reaper on: registry {self.bark_registry_base()}, '
            f'checked every {self.bark_poll_sec}s')
        return True

    def _bark_loop(self):
        while not self.bark_stop.wait(self.bark_poll_sec):
            if self.role != 'active':
                continue
            try:
                self.process_bark_registry()
            except Exception as exc:                     # this thread must not die
                log(f'bark registry check failed (will retry): {exc!r}')

    def stop_bark_reaper(self):
        if self.bark_stop is not None:
            self.bark_stop.set()
            self.bark_thread.join(timeout=3)

    def start_ci_limits(self):
        """The CI limits desk (ci_limits.py) on its own thread, polling the relay every 5 s.
        Off unless ORCH_CI_LIMITS=1 with a relay, its token, a Bark key and the page URL."""
        c = self.conf
        if self.dry_run or not is_truthy(c.get('ORCH_CI_LIMITS')):
            return False
        need = ('ORCH_PULSE_URL', 'ORCH_CI_LIMITS_TOKEN', 'ORCH_CI_LIMITS_PAGE_URL', 'PISOT_BARK_KEY',
                'ORCH_STATUS_S3_URI')
        missing = [k for k in need if not c.get(k)]
        if missing:
            log(f'ci limits desk off: missing {", ".join(missing)}')
            return False
        import ci_limits
        uri = sibling_s3_uri(c['ORCH_STATUS_S3_URI'], ci_limits.OBJECT_NAME)
        server = (c.get('PISOT_BARK_SERVER') or 'https://api.day.app').rstrip('/')
        key = c['PISOT_BARK_KEY']

        def write(text):
            client = _s3_client()
            bucket, k = _split_s3_uri(uri)
            if client is None:
                raise RuntimeError('boto3 is not installed')
            client.put_object(Bucket=bucket, Key=k, Body=text.encode('utf-8'),
                              ContentType='application/json', CacheControl='no-cache, max-age=0')

        state = os.path.expanduser(c.get('ORCH_CI_LIMITS_STATE') or '~/.cache/pisot/ci_limits_pending.json')
        self.ci_desk = ci_limits.Desk(
            c['ORCH_PULSE_URL'], c['ORCH_CI_LIMITS_TOKEN'], c['ORCH_CI_LIMITS_PAGE_URL'], write,
            lambda title, body, url: ci_limits.bark_post(server, key, title, body, url), state, log=log)
        self.ci_stop = threading.Event()
        self.ci_thread = threading.Thread(target=self._ci_loop, daemon=True, name='orch-ci-limits')
        self.ci_thread.start()
        log(f'ci limits desk on: writes {uri}')
        return True

    def _ci_loop(self):
        while not self.ci_stop.wait(5):
            if self.role != 'active':
                continue
            try:
                self.ci_desk.tick()
            except Exception as exc:                     # this thread must not die
                log(f'ci limits desk failed (will retry): {exc!r}')

    def stop_ci_limits(self):
        if self.ci_stop is not None:
            self.ci_stop.set()
            self.ci_thread.join(timeout=3)

    def start_ddb_lower(self):
        """The desk that lowers a piece table after a Bark tap (ddb_lower.py), polling the relay every 5 s.
        Off unless ORCH_DDB_LOWER=1 with a relay, the token shared with it and a Bark key."""
        c = self.conf
        if self.dry_run or not is_truthy(c.get('ORCH_DDB_LOWER')):
            return False
        need = ('ORCH_PULSE_URL', 'ORCH_CI_LIMITS_TOKEN', 'PISOT_BARK_KEY')
        missing = [k for k in need if not c.get(k)]
        if missing:
            log(f'ddb lower desk off: missing {", ".join(missing)}')
            return False
        import ci_limits
        import ddb_lower
        server = (c.get('PISOT_BARK_SERVER') or 'https://api.day.app').rstrip('/')
        key = c['PISOT_BARK_KEY']
        page = c.get('ORCH_DDB_LOWER_PAGE_URL') or 'https://d-day.github.io/pisot-search/dashboard.html'
        state = os.path.expanduser(c.get('ORCH_DDB_LOWER_STATE') or '~/.cache/pisot/ddb_lower_pending.json')

        def bark(title, body, url):
            ci_limits.bark_post(server, key, title, body, url, group='ddb-lower', icon=ddb_lower.ICON)

        self.lower_desk = ddb_lower.Desk(c['ORCH_PULSE_URL'], c['ORCH_CI_LIMITS_TOKEN'], page, None, bark, state, log=log)
        self.lower_stop = threading.Event()
        self.lower_thread = threading.Thread(target=self._lower_loop, daemon=True, name='orch-ddb-lower')
        self.lower_thread.start()
        log('ddb lower desk on')
        return True

    def _lower_loop(self):
        while not self.lower_stop.wait(5):
            if self.role != 'active':
                continue
            try:
                self.lower_desk.tick()
            except Exception as exc:                     # this thread must not die
                log(f'ddb lower desk failed (will retry): {exc!r}')

    def stop_ddb_lower(self):
        if self.lower_stop is not None:
            self.lower_stop.set()
            self.lower_thread.join(timeout=3)

    def live_budget(self, name, info):
        """`info` with the live PISOT_BUDGET_USD in place of the cluster file's budget, when one is set for this node
        (docs/LIVE_SETTINGS.md). Unchanged when none is, without ORCH_JOBS_URI, for a cluster file with no budget (its
        node runs no budget guard) or with PISOT_LIVE_SETTINGS=0, and when the bucket cannot be read."""
        if not self.jobs_uri or info.get('live_off') or not info['budget'] > 0:
            return info
        node = info['node_name']
        try:
            got, unread = live_settings.live_budgets(self._init_job_store(), [node])
        except Exception as exc:        # the job store itself could not be made
            got, unread = {}, {node: f'{type(exc).__name__}: {str(exc)[:120]}'}
        if node in unread:
            if name not in self.budget_unread:
                self.budget_unread.add(name)
                log(f'{name}: live budget unreadable, using the cluster file\'s ${info["budget"]:g}: {unread[node]}')
            return info
        self.budget_unread.discard(name)
        return dict(info, budget=got[node]) if node in got else info

    def check(self, name, mode):
        """One cluster: returns its row for the status file."""
        row = {'name': name, 'mode': mode}
        info = cluster_info(name)
        if info is None:
            row.update(provider='?', state='unknown', note='cluster file unreadable')
            self.last_fleet_meta[name] = {'node_name': name, 'wake': 'off', 'budget': 0.0,
                                          'hourly_usd': None, 'workers': None,
                                          'jobs_enabled': False, 'queue_enabled': False, 'hold_by': None}
            self.last_feeds.pop(name, None)
            self.last_flex.pop(name, None)
            self.notify('Orchestrator: bad cluster file', f'{name}: cannot load clusters/{name}.env', key=('conf', name))
            return row
        self.alerted.discard(('conf', name))
        info = self.live_budget(name, info)
        row['provider'] = info['provider']
        rc, out = ops(name, 'node_state')
        state = out.strip() if rc == 0 else 'unknown'
        row['state'] = state
        feed = None
        hold_by = None
        marker_error = False
        if info['status_uri']:
            kind, raw = s3_read(info['status_uri'])
            if kind == 'ok':
                try:
                    feed = parse_json(raw)
                    row['spend_usd'] = round(float(feed.get('cum_usd', feed.get('est_usd', 0)) or 0), 4)
                    self.alerted.discard(('feed', name))
                except (ValueError, OSError):
                    feed = None
            kind, raw = s3_read(parked_uri(info['status_uri'], name))
            if kind == 'ok':
                self.alerted.discard(('marker', name))
                try:
                    marker = parse_json(raw)
                    row['hold'] = marker.get('reason') or 'parked'
                    by = str(marker.get('by') or '').strip().lower()
                    hold_by = 'node' if by == 'node' else ('person' if by else 'unknown')
                except (ValueError, OSError):
                    row['hold'] = 'parked'
                    hold_by = 'unknown'
            elif kind == 'missing':
                self.alerted.discard(('marker', name))
            elif kind == 'error':
                row['hold'] = None
                row['note'] = f'parked marker unreadable: {raw}'
                marker_error = True
        self.last_fleet_meta[name] = dict(info, hold_by=hold_by)
        self.read_flex(name, info)
        if feed is not None:
            self.last_feeds[name] = feed
        else:
            self.last_feeds.pop(name, None)
        if self.stop_off_guests and info['provider'] == 'oci' and state == 'stopped':
            self.stop_off_guest(name, row)
        if state != 'stopped' or mode != 'restart':
            if state in ('running', 'pending'):
                self.fails[name] = 0
                self.alerted.discard(('start', name))
                self.alerted.discard(('guard', name))
                self.alerted.discard(('guard-check', name))
                self.alerted.discard(('budget', name))
            return row
        # A stopped node: start it only when nothing says to leave it off.
        if not info['status_uri']:
            row['note'] = 'no status feed: watch only'
            return row
        if row.get('hold'):
            return row
        if marker_error:
            self.notify('Orchestrator: cannot read markers', f"{name}: {row['note']}; not starting it",
                        key=('marker', name))
            return row
        if feed is None:
            row['note'] = 'status feed unreadable; not starting it'
            self.notify('Orchestrator: feed unreadable', f'{name}: {row["note"]}', key=('feed', name))
            return row
        why = feed_verdict(feed, info['budget'])
        if why:
            row['note'] = why
            if why.startswith('budget'):
                self.notify(f'Orchestrator: budget cap ({name})', f'{name} stays off: {why}', key=('budget', name))
            return row
        self.alerted.discard(('budget', name))
        log(f'{name}: stopped, not parked, work left: starting it')
        rc, _ = ops(name, 'OPS_ACTION_BY=orchestrator node_start', dry_run=self.dry_run, timeout=300)
        if rc == GUARD_REFUSED_RC:
            # Not a failed start: it is held on purpose until a person deletes the volume (docs/SNAPSHOT_INSPECT.md).
            row['note'] = 'start refused: a snapshot-inspection volume is attached'
            self.notify(f'Orchestrator: start refused ({name})',
                        f'{name} is stopped and not started: a snapshot-inspection volume is attached to it. '
                        f'Delete it with cluster/ops/snapshot_volume.py detach; the watchdog then starts the node.',
                        key=('guard', name))
            return row
        self.alerted.discard(('guard', name))
        if rc == 0:
            row['state'] = 'pending'
            row['note'] = 'started by the watchdog' + (' (dry run)' if self.dry_run else '')
            if any('snapshot-inspection volume' in w for w in ops.warnings):
                # Started, but the guard could not ask AWS (the IAM user lacks ec2:DescribeVolumes): say so, once.
                row['note'] += '; could not check for a snapshot-inspection volume'
                self.notify(f'Orchestrator: restart guard blind ({name})',
                            f'{name} was started without checking for an attached snapshot-inspection volume: '
                            f'the AWS user lacks ec2:DescribeVolumes (docs/ORCHESTRATOR.md).', key=('guard-check', name))
            self.fails[name] = 0
        else:
            self.fails[name] = self.fails.get(name, 0) + 1
            row['note'] = f'start failed ({self.fails[name]} in a row)'
            if self.fails[name] >= FAILS_BEFORE_ALERT:
                self.notify(f'Orchestrator: start failed ({name})', f'{name}: {self.fails[name]} failed starts in a row',
                            key=('start', name))
        return row

    def read_flex(self, name, info):
        """Flex nodes only (fixed nodes make no extra read): fetch the step-2 status file for the page.
        A missing file is remembered as None, an unreadable or malformed one as False; neither stops a round."""
        if info.get('node_shape') != 'flex' or not info.get('status_uri'):
            self.last_flex.pop(name, None)
            return
        uri = flex_status_uri(info['status_uri'], name)
        kind, raw = s3_read(uri) if uri else ('error', 'no folder')
        if kind == 'missing':
            self.last_flex[name] = None
            return
        doc = None
        if kind == 'ok':
            try:
                doc = clean_flex(parse_json(raw))
            except (ValueError, OSError):
                doc = None
        if doc is None:
            log(f'{name}: flex status file unreadable or not v1 ({raw if kind == "error" else "bad content"}): fields left out')
        self.last_flex[name] = doc if doc is not None else False

    def stop_off_guest(self, name, row):
        """Oracle bills an instance whose guest powered itself off for as long as Oracle lists it RUNNING.
        `node_state` reports such a node as stopped, so this asks lib.sh's node_stop_off_guest, which sends
        STOP only after Oracle itself says RUNNING and the guest is proven off (parked marker by the node,
        no feed update since). Anything unreadable means "do nothing"."""
        rc, out = ops(name, 'OPS_ACTION_BY=orchestrator node_stop_off_guest', dry_run=self.dry_run, timeout=120)
        if rc == 0:
            self.guest_stops['stopped'] += 1
            deleted = 'guest-off: deleted' in out.splitlines()       # a preemptible machine cannot be stopped
            row['note'] = f'{"deleted" if deleted else "stopped"} an Oracle guest that was off but still billed' + (' (dry run)' if self.dry_run else '')
            log(f'{name}: guest powered off but Oracle still bills it: ' + ('deleted the machine' if deleted else 'sent STOP'))
            self.alerted.discard(('guest-stop', name))
        elif rc != 1:
            self.guest_stops['failed'] += 1
            row['note'] = 'could not stop an Oracle guest that is off but still billed'
            self.notify(f'Orchestrator: Oracle STOP failed ({name})',
                        f'{name}: its guest is off but Oracle still bills it, and the STOP failed '
                        f'(the orchestrator needs INSTANCE_POWER_ACTIONS, or INSTANCE_DELETE for a preemptible node, docs/ORCHESTRATOR.md)', key=('guest-stop', name))

    def status(self, rows, state='running'):
        spend = sum(r.get('spend_usd', 0) for r in rows)
        doc = {
            'updated_ts': int(time.time()),
            'host': self.conf.get('ORCH_HOST') or socket.gethostname(),
            'shape': self.conf.get('ORCH_SHAPE', ''),
            'check_interval_sec': self.every,
            'watchdog': {'state': state, 'last_check_ts': self.last_check_ts, 'started_ts': self.started_ts},
            'nodes': rows,
            'spend_usd': round(spend, 2),
            'alerts': self.alerts[-10:],
        }
        if self.conf.get('ORCH_BUDGET_USD'):
            doc['budget_usd'] = float(self.conf['ORCH_BUDGET_USD'])
        doc.update(self.cpu_fields(full=True))
        if self.publish_every:
            doc['publish_every_sec'] = self.publish_every
            doc['republished'] = self.republished
        if self.stop_off_guests:
            doc['stop_off_guests'] = dict(self.guest_stops)
        if self.conf.get('PISOT_BARK_KEY'):
            doc['bark_deletes'] = dict(self.bark_deletes)
        if self.pulse is not None:
            # Lets the dashboard find the relay when no node feed is up, and shows the sender's health.
            doc['pulse_url'] = self.pulse_url
            doc['pulse'] = {'feed': self.pulse_feed, 'sent': getattr(self.pulse, 'sent', 0),
                            'failures': getattr(self.pulse, 'failures', 0)}
        return doc

    # ---- pulse (the heartbeat the dashboard's orchestrator dot follows) -------------------------
    def pulse_payload(self, now=None):
        """The per-second pulse: only what changes every second, merged over the status file by the page.
        It proves the process is up; `watchdog.last_check_ts` says whether the check loop still turns."""
        now = time.time() if now is None else now
        p = {'v': 1, 'kind': 'pulse', 'feed': self.pulse_feed,
             'updated_ts': int(now), 'updated_ms': int(now * 1000),
             'publish_interval_sec': PULSE_EVERY_SEC, 'publish_period_sec': PULSE_EVERY_SEC,
             'watchdog': {'state': self.state, 'last_check_ts': self.last_check_ts,
                          'started_ts': self.started_ts}}
        p.update(self.cpu_fields())
        if self.publish_pulse_nodes and self.last_rows:
            compact = []
            for r in self.last_rows:
                cluster = r.get('name', '')
                meta = self.last_fleet_meta.get(cluster) or {}
                feed = self.last_feeds.get(cluster) or {}
                node_name = meta.get('node_name') or cluster
                rep = self.last_reports.get(node_name) or self.last_reports.get(cluster) or {}
                cpu_val = feed.get('cpu_pct')
                cpu_n = round(float(cpu_val), 1) if isinstance(cpu_val, (int, float)) and 0 <= cpu_val <= 100 else None
                job_id = rep.get('job') if isinstance(rep.get('job'), str) and rep.get('job') else None
                compact.append({
                    'n': node_name,
                    's': r.get('state') or 'unknown',
                    'c': cpu_n,
                    # The job only. A parked node's hold already reaches the page as `hold` in the status
                    # file; sending it here too made the dashboard print it twice (task text and "parked: ...").
                    'j': job_id,
                })
            p['nodes'] = compact
        return p

    # ---- this machine's CPU (the dashboard bar's sparkline) -------------------------------------
    def sample_cpu(self, now=None):
        """One reading. The first only sets the baseline. Returns the busy percent, or None."""
        cur = self.cpu_reader()
        prev = self.cpu_prev
        pct = cpu_pct(prev, cur)
        self.cpu_prev = cur
        if pct is None:
            return None
        now = time.time() if now is None else now
        done = None
        with self.cpu_lock:
            self.cpu_pct, self.cpu_hist_ms = pct, int(now * 1000)
            self.cpu_hist.append(pct)
            if self.cpu_log:
                done = self._add_to_minute(now, cur[0] - prev[0], cur[1] - prev[1])
        if done:
            self._append_cpu_minute(*done)
        return pct

    def cpu_fields(self, full=False, now=None):
        """The latest reading (every pulse), and with full=True the last two minutes for the status file, plus the
        minute-log summary when that is on. Empty where the machine has no /proc/stat, so the bar falls back to its text."""
        with self.cpu_lock:
            out = {}
            if self.cpu_pct is not None:
                out['cpu_pct'] = self.cpu_pct
                if full:
                    out.update({'cpu_hist': list(self.cpu_hist), 'cpu_hist_ms': self.cpu_hist_ms,
                                'cpu_step_sec': CPU_SAMPLE_SEC})
            if full and self.cpu_log:
                if self.cpu_summary is None:
                    self.cpu_summary = summarize_minutes(list(self.cpu_minutes),
                                                         time.time() if now is None else now, self.rule)
                out['cpu_minutes'] = dict(self.cpu_summary, written=self.cpu_log_written,
                                          errors=self.cpu_log_errors, loaded=self.cpu_log_loaded)
            return out

    def cpu_summary_now(self, now=None):
        """The minute-log summary, worked out again only after a minute was added."""
        with self.cpu_lock:
            if self.cpu_summary is None:
                self.cpu_summary = summarize_minutes(list(self.cpu_minutes), time.time() if now is None else now, self.rule)
            return self.cpu_summary

    def check_cpu_risk(self, now=None):
        """ORCH_CPU_WARN: one alert per warning level (watch, low, idle) while the log says Oracle's idle rule is
        getting close, cleared when the level changes or the day is fine again. Returns the level worked out, or
        None when it is off or the last day is too little recorded to judge."""
        if not (self.warn_cpu and self.cpu_log):
            return None
        s = self.cpu_summary_now(now)
        risk = s.get('risk')
        if risk is None:
            return None
        for level in CPU_RISK_LEVELS:
            if level != risk:
                self.alerted.discard(('cpu-risk', level))
        if risk == 'ok':
            return risk
        l24, line = s['last24'], s['rule_cpu_pct']
        why = {
            'watch': f"The last 24 h are close to Oracle's idle line: {l24['share_over']:.1%} of minutes are at or over "
                     f"{line:g}% and the rule needs more than {l24['need_share']:.1%}.",
            'low': f"The last 24 h alone would count as idle: their {s['rule_percentile']:g}th percentile is "
                   f"{l24['pct']:g}%, under {line:g}%.",
            'idle': f"Over the last {s['rule_days']:g} days the {s['rule_percentile']:g}th percentile is {s['pct']:g}%, "
                    f"under {line:g}%: Oracle may stop the free machine.",
        }[risk]
        self.notify(f'Orchestrator: free micro CPU {risk}', why, key=('cpu-risk', risk))
        return risk

    # ---- CPU minute log: the evidence for Oracle's idle rule (docs/ORCHESTRATOR.md) -------------
    def open_cpu_log(self, now=None):
        """Turn recording on if ORCH_CPU_MINUTES says so, and read back the minutes already in the file.
        Never raises: a file that cannot be used costs the log, not the watchdog."""
        if str(self.conf.get('ORCH_CPU_MINUTES', '')).strip().lower() not in ('1', 'on', 'yes', 'true'):
            return False
        path = os.path.expanduser(self.conf.get('ORCH_CPU_MINUTES_FILE') or CPU_LOG_DEFAULT)
        now = time.time() if now is None else now
        keep_from = now - (self.rule['days'] + CPU_LOG_SLACK_DAYS) * 86400
        lines, found = 0, []
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if os.path.exists(path):
                with open(path, encoding='utf-8') as f:
                    for line in f:
                        lines += 1
                        try:
                            d = json.loads(line)
                            ts, pct = int(d['ts']), float(d['pct'])
                        except (ValueError, KeyError, TypeError):
                            continue
                        if ts >= keep_from and 0 <= pct <= 100:
                            found.append((ts, pct))
        except OSError as exc:
            log(f'cpu minute log off: cannot use {path}: {exc}')
            return False
        found.sort(key=lambda m: m[0])            # a stable sort: for a repeated minute the file's first line wins
        mins = []
        for ts, pct in found:
            if not mins or ts > mins[-1][0]:      # a restart can repeat a minute: keep the first
                mins.append((ts, pct))
        with self.cpu_lock:
            self.cpu_log, self.cpu_minutes = path, collections.deque(mins)
            self.cpu_log_lines, self.cpu_log_loaded, self.cpu_summary = lines, len(mins), None
        if lines != len(mins):
            self._rewrite_cpu_log()
        log(f'cpu minute log on: {len(mins)} minutes read back, one mean a minute added, kept {self.rule["days"]:g}+{CPU_LOG_SLACK_DAYS} days')
        return True

    def _add_to_minute(self, now, busy, total):
        """Add one second's jiffies to the current minute (the lock is held). When the minute changes, the one that
        ended is recorded if it has enough readings; returns (minute start, mean %, readings) for the file, or None.
        The mean is busy over total jiffies for the minute, the same thing Oracle's one-minute mean measures."""
        idx, done, b = int(now // 60), None, self.cpu_bucket
        if b is not None and b[0] != idx:
            ts = b[0] * 60
            if b[3] >= CPU_MINUTE_MIN_SAMPLES and b[2] > 0 and (not self.cpu_minutes or ts > self.cpu_minutes[-1][0]):
                pct = round(max(0.0, min(100.0, 100.0 * b[1] / b[2])), 2)
                self.cpu_minutes.append((ts, pct))
                self.cpu_summary = None
                done = (ts, pct, b[3])
            horizon = now - (self.rule['days'] + CPU_LOG_SLACK_DAYS) * 86400
            while self.cpu_minutes and self.cpu_minutes[0][0] < horizon:
                self.cpu_minutes.popleft()
            b = None
        if b is None:
            b = self.cpu_bucket = [idx, 0, 0, 0]
        b[1] += busy
        b[2] += total
        b[3] += 1
        return done

    def _append_cpu_minute(self, ts, pct, n):
        try:
            with open(self.cpu_log, 'a', encoding='utf-8') as f:
                f.write(json.dumps({'ts': ts, 'pct': pct, 'n': n}, separators=(',', ':')) + '\n')
            self.cpu_log_written += 1
            self.cpu_log_lines += 1
            if self.cpu_log_lines > len(self.cpu_minutes) + 1440 * CPU_LOG_SLACK_DAYS:
                self._rewrite_cpu_log()        # the file has grown a day past what is kept: drop the old lines
        except OSError as exc:
            self.cpu_log_errors += 1
            log(f'cpu minute log: write failed ({self.cpu_log_errors} so far): {exc}')

    def _rewrite_cpu_log(self):
        with self.cpu_lock:
            mins = list(self.cpu_minutes)
        tmp = self.cpu_log + '.tmp'
        try:
            with open(tmp, 'w', encoding='utf-8') as f:
                for ts, pct in mins:
                    f.write(json.dumps({'ts': ts, 'pct': pct}, separators=(',', ':')) + '\n')
            os.replace(tmp, self.cpu_log)
            self.cpu_log_lines = len(mins)
        except OSError as exc:
            self.cpu_log_errors += 1
            log(f'cpu minute log: rewrite failed: {exc}')

    def start_cpu(self):
        if self.cpu_reader() is None:
            log('cpu sparkline off: no /proc/stat here')
            return False
        self.cpu_stop = threading.Event()
        self.cpu_thread = threading.Thread(target=self._cpu_loop, daemon=True, name='orch-cpu')
        self.cpu_thread.start()
        return True

    def _cpu_loop(self):
        while not self.cpu_stop.wait(CPU_SAMPLE_SEC):
            try:
                self.sample_cpu()
            except Exception as exc:                     # this thread must not die
                log(f'cpu sample error (will retry): {exc!r}')

    def stop_cpu(self):
        if self.cpu_stop is not None:
            self.cpu_stop.set()
            self.cpu_thread.join(timeout=3)

    def start_pulse(self, sender=None):
        """Off unless ORCH_PULSE_URL and ORCH_PULSE_TOKEN are both set (or a sender is given, for tests).
        Never raises: a bad relay setting costs the pulse, not the watchdog."""
        if self.dry_run:
            return False
        url = self.conf.get('ORCH_PULSE_URL', '').strip()
        token = self.conf.get('ORCH_PULSE_TOKEN', '').strip()
        uri = self.conf.get('ORCH_STATUS_S3_URI', '')
        name = uri.rstrip('/').rsplit('/', 1)[-1] if uri else ''
        name = name[:-5] if name.endswith('.json') else name
        self.pulse_feed = ''.join(c if (c.isalnum() or c in '_.-') else '_' for c in name)[:64] or 'status_orchestrator'
        if sender is None:
            if not url:
                return False
            if not token:
                log('pulse relay disabled: ORCH_PULSE_TOKEN is not set')
                return False
            try:
                if PIPELINE not in sys.path:
                    sys.path.insert(0, PIPELINE)
                from watch_status import PulseSender    # standard library only, like this file
                sender = PulseSender(url, token, self.pulse_feed)
                self.pulse_url = PulseSender.viewer_url(url)
            except Exception as exc:
                log(f'pulse relay disabled: {type(exc).__name__}: {exc}')
                return False
        self.pulse = sender
        self.pulse_stop = threading.Event()
        self.pulse_thread = threading.Thread(target=self._pulse_loop, daemon=True, name='orch-pulse')
        self.pulse_thread.start()
        log(f'pulse relay on: feed {self.pulse_feed}, one pulse a second')
        return True

    def _pulse_loop(self):
        last_log = time.monotonic()
        while not self.pulse_stop.wait(PULSE_EVERY_SEC):
            if self.role != 'active':
                continue
            try:
                self.pulse.submit(json.dumps(self.pulse_payload(), separators=(',', ':')))
            except Exception as exc:                     # this thread must not die
                log(f'pulse submit error (will retry): {exc!r}')
            if time.monotonic() - last_log >= PULSE_LOG_EVERY_SEC:
                last_log = time.monotonic()
                log(f'pulse relay: sent {getattr(self.pulse, "sent", "?")}, failures {getattr(self.pulse, "failures", "?")}')

    def stop_pulse(self):
        if self.pulse_stop is not None:
            self.pulse_stop.set()
            self.pulse_thread.join(timeout=3)
        if self.pulse is not None and hasattr(self.pulse, 'close'):
            try:
                self.pulse.close()
            except Exception:
                pass

    def fleet_status(self, rows, reports=None, now=None):
        """Build secret-free v1 status_fleet.json from the cached round snapshot."""
        now_i = int(time.time() if now is None else now)
        reports = self.last_reports if reports is None else reports
        last_check = self.last_check_ts
        age_sec = max(0, now_i - last_check) if last_check is not None else 0
        host = self.conf.get('ORCH_HOST') or socket.gethostname()
        nodes = []
        facts = load_fleet_meta()        # read each round: a new or edited cluster file needs no restart
        includes_local = False
        for r in rows:
            cluster = r.get('name', '')
            meta = self.last_fleet_meta.get(cluster) or {}
            feed = self.last_feeds.get(cluster) or {}
            node_name = meta.get('node_name') or cluster
            static = facts.get(node_name) or facts.get(cluster) or {}
            provider = r.get('provider') or meta.get('provider') or 'unknown'
            if provider == 'local':
                includes_local = True
            rep = reports.get(node_name) or reports.get(cluster) or {}
            vcpus = feed.get('vcpus') if isinstance(feed.get('vcpus'), int) and feed.get('vcpus') > 0 else None
            if vcpus is None:
                vcpus = static.get('vcpus') or meta.get('workers')
            hourly = meta.get('hourly_usd')
            if hourly is None:
                fh = feed.get('hourly_usd')
                hourly = float(fh) if isinstance(fh, (int, float)) and fh >= 0 else static.get('hourly_usd')
            budget = float(meta.get('budget') or 0)
            budget_usd = round(budget, 2) if budget > 0 else None
            spend_raw = r.get('spend_usd')
            spend_usd = round(float(spend_raw), 2) if isinstance(spend_raw, (int, float)) else None
            remaining_usd = round(max(0.0, budget_usd - spend_usd), 2) if (budget_usd is not None and spend_usd is not None) else None
            disk_free = rep.get('disk_free_gb')
            disk_total = rep.get('disk_total_gb')
            disk_source = None
            if disk_free is not None or disk_total is not None:
                disk_source = 'job_report'
            elif isinstance(feed.get('disk'), dict):
                disk_free = feed['disk'].get('free_gb')
                disk_total = feed['disk'].get('total_gb')
                if disk_free is not None or disk_total is not None:
                    disk_source = 'status_feed'
            last_report_ts = rep.get('ts') if isinstance(rep.get('ts'), (int, float)) else None
            last_report_ts = int(last_report_ts) if last_report_ts else None
            report_age_sec = max(0, now_i - last_report_ts) if last_report_ts is not None else None
            feed_ts = feed.get('updated_ts')
            feed_updated_ts = int(feed_ts) if isinstance(feed_ts, (int, float)) and feed_ts > 0 else None
            cpu_val = feed.get('cpu_pct')
            cpu_node = round(float(cpu_val), 1) if isinstance(cpu_val, (int, float)) and 0 <= cpu_val <= 100 else None
            hold = r.get('hold')
            hold_by = meta.get('hold_by') if hold else None
            wake = meta.get('wake') or 'off'
            job_id = rep.get('job') if isinstance(rep.get('job'), str) and rep.get('job') else None
            gu = rep.get('grace_until')       # the node's own report: when its grace period ends (cluster/grace_state.py)
            grace_until = int(gu) if isinstance(gu, (int, float)) and not isinstance(gu, bool) and gu > 0 else None
            grace_stay = rep.get('grace_stay') is True
            state = r.get('state') or 'unknown'
            note = r.get('note')
            if note and has_private_leak(str(note)):
                note = 'note redacted'
            flex_fields = {}
            if cluster in self.last_flex:        # only flex nodes are ever in last_flex
                flex = self.last_flex[cluster]
                fstate = flex_state_of(r.get('state') or 'unknown', hold, flex)
                flex_fields = {'node_shape': 'flex'}
                if fstate is not None:
                    flex_fields['flex_state'] = fstate
                if flex:
                    flex_fields.update(shape=flex['shape'], memory_gb=flex['memory_gb'], market=flex['market'],
                                       flex_ts=flex['ts'], flex_attempts=flex['attempts'])
                    if fstate == 'running':      # the machine that exists, not the cluster file's default
                        if flex['vcpus'] and not (isinstance(feed.get('vcpus'), int) and feed.get('vcpus') > 0):
                            vcpus = flex['vcpus']
                        if flex['hourly_usd'] is not None:
                            hourly = flex['hourly_usd']
            nodes.append({
                'name': node_name,
                'cluster': cluster,
                'provider': provider,
                'mode': r.get('mode') or 'restart',
                'state': state,
                'availability': compute_availability(
                    state, hold=hold, hold_by=hold_by, wake=wake,
                    budget_usd=budget_usd, spend_usd=spend_usd,
                    job=job_id, report_age_sec=report_age_sec,
                    grace_until=grace_until, grace_stay=grace_stay, now=now_i,
                ),
                'hold': hold,
                'hold_by': hold_by,
                'vcpus': vcpus,
                'cpu_pct': cpu_node,
                'hourly_usd': round(hourly, 4) if hourly is not None else None,
                'budget_usd': budget_usd,
                'spend_usd': spend_usd,
                'remaining_usd': remaining_usd,
                'wake': wake,
                'takes_jobs': static.get('takes_jobs', True),
                'spot': static.get('spot'),
                'jobs_enabled': bool(meta.get('jobs_enabled')),
                'queue_enabled': bool(meta.get('queue_enabled')),
                'disk_free_gb': disk_free,
                'disk_total_gb': disk_total,
                'disk_source': disk_source,
                'last_report_ts': last_report_ts,
                'report_age_sec': report_age_sec,
                'feed_updated_ts': feed_updated_ts,
                'job': job_id,
                'idle_poweroff': rep.get('idle_poweroff') if isinstance(rep.get('idle_poweroff'), bool) else None,
                'grace_until': grace_until,
                'grace_stay': grace_stay or None,
                'note': note,
                **flex_fields,
            })
        nodes.sort(key=lambda n: (n['hourly_usd'] or 0.0, n['name']))
        with self.cpu_lock:
            orch_cpu = self.cpu_pct
        return {
            'v': 1,
            'generated_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now_i)),
            'updated_ts': now_i,
            'last_check_ts': last_check,
            'age_sec': age_sec,
            'stale_after_sec': STATUS_STALE_SEC,
            'check_interval_sec': self.every,
            'publish_every_sec': self.publish_every,
            'host': host,
            'owner': self.owner,
            'lease_expires_ts': self.lease_expires_ts,
            'cpu_pct': orch_cpu,
            'includes_local': includes_local,
            'jobs_source': self.jobs_source,
            'notes': {
                'scope': 'Cloud compute nodes watched by the orchestrator. Excludes local-pc (check locally) and the orchestrator host itself (never compute).',
                'availability': 'RUNNING_BUSY | RUNNING_GRACE | RUNNING_IDLE | RUNNING_SILENT | STOPPED_WAKEABLE | STOPPED_MANUAL | PARKED | BUDGET_CAP | PENDING | STOPPING | UNKNOWN.',
                'commands': 'Fast: python3 cluster/ops/job.py status | Fresh cloud check: job.py fleet --live',
            },
            'nodes': nodes,
        }

    def publish_file(self, doc, uri, local, label='status', check_leak=False):
        """Write JSON locally and upload to S3 (unless dry_run or uri empty). Returns True if published/written."""
        text = json.dumps(doc, indent=1)
        if check_leak:
            hit = has_private_leak(text)
            if hit:
                self.leak_blocks += 1
                self.notify(f'Orchestrator: leak blocked ({label})',
                            f'refused to publish {label}: matched {hit}', key=('leak', label))
                return False
        os.makedirs(os.path.dirname(local), exist_ok=True)
        with open(local, 'w', encoding='utf-8') as f:
            f.write(text)
        if not uri or self.dry_run:
            return True
        client = _s3_client() if uri.startswith('s3://') else None
        if client is not None:
            try:
                bucket, key = _split_s3_uri(uri)
                client.put_object(Bucket=bucket, Key=key, Body=text.encode('utf-8'),
                                  ContentType='application/json', CacheControl='no-cache, max-age=0')
                return True
            except Exception as exc:
                log(f'publish {label} failed (boto3): {exc}')
                return False
        r = subprocess.run(['aws', 's3', 'cp', local, uri, '--content-type', 'application/json',
                            '--cache-control', 'no-cache, max-age=0', '--only-show-errors'],
                           capture_output=True, text=True, timeout=60)
        if r.returncode:
            log(f'publish {label} failed: {r.stderr.strip()[-200:]}')
            return False
        return True

    def publish(self, doc):
        uri = self.conf.get('ORCH_STATUS_S3_URI', '')
        local = os.path.expanduser(self.conf.get('ORCH_STATUS_FILE', '~/.cache/pisot/status_orchestrator.json'))
        self.publish_file(doc, uri, local, label='status_orchestrator', check_leak=False)

    def _init_job_store(self):
        """Lazy in-memory JobStore with READERS bounded to 1 on the orchestrator (1 GB RAM safety)."""
        if self.job_store is not None:
            return self.job_store
        if not self.jobs_uri:
            return None
        cluster_dir = os.path.dirname(HERE)
        if cluster_dir not in sys.path:
            sys.path.insert(0, cluster_dir)
        os.environ.setdefault('PISOT_JOBS_READERS', str(self.conf.get('PISOT_JOBS_READERS', '1') or '1'))
        import jobs as J
        self.jobs_mod = J
        self.job_store = J.JobStore(self.jobs_uri, client=_s3_client(), cache_dir=None)
        return self.job_store

    def _read_jobs_round(self, now=None):
        """Read node reports (and job specs if ORCH_PUBLISH_JOBS=1) once per round."""
        if not (self.publish_fleet or self.publish_jobs or self.alert_unstaffed_sec) or not self.jobs_uri:
            self.jobs_source = 'off'
            return
        try:
            store = self._init_job_store()
            if store is None:
                self.jobs_source = 'off'
                return
            reports = store.nodes()
            self.last_reports = reports if isinstance(reports, dict) else {}
            self.jobs_source = 'ok'
            if self.publish_jobs or self.alert_unstaffed_sec:
                good, bad = store.jobs()
                self.last_good_jobs = good
                if self.publish_jobs:
                    self.last_jobs_doc = self.jobs_status(good, bad, self.last_reports, now=now)
        except Exception as exc:
            self.jobs_source = 'error'
            log(f'jobs read failed (keeping previous cache): {exc}')

    def jobs_status(self, good, bad, reports, now=None, done_limit=None):
        """Build strict-allowlist secret-free v1 status_jobs.json."""
        from jobs import reported_refusal, reported_running, refusal_status
        now_i = int(time.time() if now is None else now)
        limit = self.jobs_done_limit if done_limit is None else max(0, int(done_limit))
        J = self.jobs_mod
        reports = reports if isinstance(reports, dict) else {}
        counts = {'on': 0, 'stopped': 0, 'done': 0, 'refused': len(bad or [])}
        open_jobs, done_jobs = [], []
        items = good.values() if isinstance(good, dict) else (good or [])
        for job in items:
            if not isinstance(job, dict):
                continue
            st = job.get('state', 'on')
            if st in counts:
                counts[st] += 1
            if st == 'done':
                done_jobs.append(job)
            else:
                open_jobs.append(job)
        if J is not None and hasattr(J, 'order'):
            open_jobs.sort(key=J.order)
        done_jobs.sort(key=lambda j: int(j.get('started_ts') or j.get('created_ts') or 0), reverse=True)
        selected = open_jobs + done_jobs[:limit]
        out_jobs = []
        for job in selected:
            jid = str(job.get('id') or '')
            work = J.work_of(job) if (J is not None and hasattr(J, 'work_of')) else str(job.get('work') or 'search')
            active_nodes = sorted(
                n for n, rep in reports.items()
                if isinstance(rep, dict) and reported_running(job, rep)
                and (now_i - float(rep.get('ts') or 0)) < REPORT_SILENT_SEC
            )
            refusals = {n: refusal_status(why) for n, rep in sorted(reports.items())
                        if isinstance(rep, dict) and (why := reported_refusal(job, rep))}
            grew_gb, grew_node = (None, None)
            if J is not None and hasattr(J, 'disk_growth'):
                dg = J.disk_growth(jid, reports)
                if dg:
                    grew_gb, grew_node = dg
            raw_about = job.get('about') if isinstance(job.get('about'), dict) else {}
            about = {k: str(raw_about[k]) for k in ('what', 'learn', 'series') if raw_about.get(k)} or None
            cells = job.get('cells') if isinstance(job.get('cells'), list) else []
            out_jobs.append({
                'id': jid,
                'state': job.get('state', 'on'),
                'proof': bool(job.get('proof')),
                'work': work,
                't_min': job.get('t_min'),
                't_max': job.get('t_max'),
                'cells_count': len(cells),
                'priority': int(job.get('priority') or 0),
                'shared': bool(job.get('shared')),
                'nodes': list(job.get('nodes') or []),
                'active_nodes': active_nodes,
                'given_up_nodes': sorted(refusals),
                'refusal_status': refusals,
                'same_node_as': job.get('same_node_as') or None,
                'kind': str(job.get('kind') or ''),
                'by': str(job.get('by') or ''),
                'created_ts': int(job.get('created_ts') or 0),
                'started_ts': int(job.get('started_ts') or 0),
                'disk_gb': int(job.get('disk_gb') or 0),
                'disk_grew_gb': grew_gb,
                'disk_grew_node': grew_node,
                'budget_usd': float(job.get('budget_usd') or 0.0),
                'about': about,
            })
        return {
            'v': 1,
            'generated_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now_i)),
            'updated_ts': now_i,
            'check_interval_sec': self.every,
            'stale_after_sec': STATUS_STALE_SEC,
            'owner': self.owner,
            'done_limit': limit,
            'counts': counts,
            'notes': {
                'scope': 'Active, stopped, and recent done jobs only (counts.done has full total). No queue cells, claims, or S3 URIs.',
                'proof': 'true counts toward the mathematical proof; false is a test run.',
                'commands': 'Full archive/refused: job.py list --all | One job: job.py show <id>',
            },
            'jobs': out_jobs,
        }

    def check_unstaffed(self, rows, now=None):
        """Alert (ORCH_ALERT_UNSTAFFED_MIN, off by default) for a job that is on, that a node was seen running since
        this orchestrator started, and that no node is awake to take: the last nodes powered off while cells held by
        a node that crashed were still locked (their lease lasts up to 30 minutes; docs/TEST_RUNS.md, "the lease
        trap"). It only says so. Waking a node costs money, so that stays a person's decision."""
        jobs = self.last_good_jobs
        if not self.alert_unstaffed_sec or self.jobs_source != 'ok' or jobs is None:
            return
        from jobs import S3Transient, job_scope, node_scope_reason, reported_refusal, reported_running, refusal_status
        now_i = int(time.time() if now is None else now)
        reports = self.last_reports if isinstance(self.last_reports, dict) else {}
        asleep, starting = set(), set()
        for r in rows:              # the cloud's own word for a node beats its last report, which stays fresh for 15 min
            name = (self.last_fleet_meta.get(r['name']) or {}).get('node_name') or r['name']
            if r.get('state') == 'pending':
                starting.add(name)
            elif r.get('state') in ('stopped', 'stopping'):
                asleep.add(name)
        fresh = {n: rep for n, rep in reports.items() if n not in asleep
                 and isinstance(rep, dict) and now_i - float(rep.get('ts') or 0) < REPORT_SILENT_SEC}
        awake = set(fresh) | starting       # a node that is being started counts as awake
        items = jobs.values() if isinstance(jobs, dict) else jobs
        on = {str(j.get('id')): j for j in items if isinstance(j, dict) and j.get('state', 'on') == 'on'}
        for jid in [k for k in self.unstaffed if k not in on]:
            del self.unstaffed[jid]
            self.alerted.discard(('unstaffed', jid))
        for jid, job in sorted(on.items()):
            attempt = job.get('started_ts')
            rec = self.unstaffed.setdefault(jid, {})
            if 'seen' not in rec or rec.get('attempt') != attempt:
                rec.update(attempt=attempt, seen=False, empty_since=None)
                self.alerted.discard(('unstaffed', jid))
            if any(reported_running(job, rep) for rep in fresh.values()):
                rec.update(seen=True, empty_since=None)
                self.alerted.discard(('unstaffed', jid))
                continue
            refusals = {n: why for n, rep in reports.items() if (why := reported_refusal(job, rep))}
            if not rec['seen'] and not refusals:
                continue
            try:
                scope = job_scope(self.job_store, job, reports)
            except S3Transient:
                # Older watchdog roles may not be able to read claims or data notes.
                # Still alert on an unstaffed job. The suggested preview is read-only.
                scope = None, None
            able = {n for n in awake if n not in refusals and not node_scope_reason(job, n, *scope)}
            if able:
                rec['empty_since'] = None
                self.alerted.discard(('unstaffed', jid))
                continue
            if rec['empty_since'] is None:
                rec['empty_since'] = now_i
            waited = now_i - rec['empty_since']
            if waited >= self.alert_unstaffed_sec:
                blocked = {n: refusal_status(why) for n, why in refusals.items()
                           if not node_scope_reason(job, n, *scope)}
                if blocked:
                    detail = ', '.join(f'{n}: {reason}' for n, reason in sorted(blocked.items()))
                    self.notify('Orchestrator: job needs attention',
                                f'{jid} is unstaffed. {detail}. '
                                f'Inspect the attempt: cluster/ops/job.py show {jid}.',
                                key=('unstaffed', jid))
                    continue
                self.notify('Orchestrator: job has no node awake',
                            f'{jid} is on, but no node has been awake to work on it for {waited // 60} min. '
                            f'Cells held by a node that crashed stay locked for up to 30 min. '
                            f'Check placement: cluster/ops/job.py wake {jid} --wake auto --dry-run.',
                            key=('unstaffed', jid))

    def publish_extras(self, rows, include_jobs=False):
        """Publish optional public summary feeds (off by default)."""
        if self.publish_fleet:
            uri = self.conf.get('ORCH_FLEET_S3_URI') or sibling_s3_uri(
                self.conf.get('ORCH_STATUS_S3_URI', ''), 'status_fleet.json')
            local = os.path.expanduser(self.conf.get('ORCH_FLEET_FILE', '~/.cache/pisot/status_fleet.json'))
            self.publish_file(self.fleet_status(rows), uri, local, label='status_fleet', check_leak=True)
        if include_jobs and self.publish_jobs and self.last_jobs_doc is not None:
            uri = self.conf.get('ORCH_JOBS_S3_URI') or sibling_s3_uri(
                self.conf.get('ORCH_STATUS_S3_URI', ''), 'status_jobs.json')
            local = os.path.expanduser(self.conf.get('ORCH_JOBS_FILE', '~/.cache/pisot/status_jobs.json'))
            self.publish_file(self.last_jobs_doc, uri, local, label='status_jobs', check_leak=True)

    def round(self):
        self.alerts = [a for a in self.alerts if not a.startswith('Orchestrator: ')][-10:]
        rows = []
        for n, m in self.clusters:
            if self.lease is not None and not self._can_act():
                break
            rows.append(self.check(n, m))
        self._read_jobs_round()
        try:
            self.check_unstaffed(rows)
        except Exception as exc:    # an alert that cannot be worked out must not stop the watchdog
            log(f'unstaffed-job check failed: {exc!r}')
        try:
            self.check_cpu_risk()
        except Exception as exc:    # a warning that cannot be worked out must not stop the watchdog
            log(f'cpu risk check failed: {exc!r}')
        try:
            self.process_bark_registry(rows)
        except Exception as exc:    # a registry that cannot be read must not stop the watchdog
            log(f'bark registry check failed: {exc!r}')
        self.last_rows = list(rows)
        self.last_check_ts = int(time.time())
        return rows

    def idle(self, rows):
        """Wait out the rest of the round. Every publish_every seconds the status file goes up again with a fresh
        time and CPU line, and the same rows and last_check_ts, so the dashboard sees the watchdog alive without
        a check being claimed that did not happen. A failed upload is logged and tried again at the next one."""
        slept = 0
        while slept < self.every:
            step = min(self.publish_every or self.every, self.every - slept)
            time.sleep(step)
            slept += step
            if slept < self.every:      # the round's own upload follows the next check
                if not self._can_act():
                    return
                try:
                    self.publish(self.status(rows))
                    self.publish_extras(rows)
                    self.republished += 1
                except Exception as e:
                    log(f'status upload failed: {e}')

    def host_status(self, now=None):
        """Per-host public heartbeat status_orch_<host_slug>.json so multiple orchestrators never collide."""
        now_i = int(time.time() if now is None else now)
        with self.cpu_lock:
            orch_cpu = self.cpu_pct
        lease_owner = self.lease.lease_owner if self.lease else (self.owner if self.role == 'active' else None)
        return {
            'v': 1,
            'host': self.conf.get('ORCH_HOST') or socket.gethostname(),
            'role': self.role,
            'lease_enabled': self.lease_enabled,
            'lease_owner': lease_owner,
            'lease_expires_ts': self.lease.expires_ts if self.lease else self.lease_expires_ts,
            'updated_ts': now_i,
            'started_ts': self.started_ts,
            'last_check_ts': self.last_check_ts,
            'shape': self.conf.get('ORCH_SHAPE', ''),
            'cpu_pct': orch_cpu,
        }

    def publish_host_feed(self):
        if not self.host_feed_enabled:
            return
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import lease as L
        slug = L.host_slug(self.conf.get('ORCH_HOST') or socket.gethostname())
        filename = f'status_orch_{slug}.json'
        uri = sibling_s3_uri(self.conf.get('ORCH_STATUS_S3_URI', ''), filename)
        local = os.path.expanduser(f'~/.cache/pisot/{filename}')
        self.publish_file(self.host_status(), uri, local, label=filename[:-5], check_leak=True)

    def _init_lease(self):
        """Set up active/standby lease only when ORCH_LEASE_ENABLED=1. Refuses active without conditional writes."""
        if not self.lease_enabled or self.orch_mode == 'standby':
            return
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import lease as L
        lease_uri = self.conf.get('ORCH_LEASE_S3_URI') or sibling_s3_uri(
            self.conf.get('ORCH_STATUS_S3_URI', ''), 'leases/orchestrator.json')
        ok, why = L.supports_conditional_writes()
        if not ok:
            log(f'lease disabled ({why}): staying standby (never falling back to unconditional writes)')
            self.role = 'standby'
            return
        ttl = int(self.conf.get('ORCH_LEASE_TTL_SEC', str(L.DEFAULT_TTL_SEC)) or L.DEFAULT_TTL_SEC)
        host = self.conf.get('ORCH_HOST') or socket.gethostname()
        self.lease = L.Lease(host, L.S3LeaseBackend(lease_uri), ttl_sec=ttl)

    def _refresh_role(self):
        if self.orch_mode == 'standby':
            self.role = 'standby'
            return False
        if not self.lease_enabled:
            self.role = 'active'
            return True
        if self.lease is None:
            self.role = 'standby'
            return False
        active = self.lease.acquire_or_renew()
        self.role = 'active' if active else 'standby'
        self.owner = self.lease.lease_owner
        self.lease_expires_ts = self.lease.expires_ts
        return active

    def _can_act(self):
        if self.role != 'active':
            return False
        if self.lease is not None and not self.lease.is_fenced_ok():
            return self._refresh_role()
        return True

    def run(self, once=False):
        if not self.clusters:
            log('ORCH_CLUSTERS is empty: nothing to watch')
        log(f'watching {len(self.clusters)} cluster(s) every {self.every}s'
            + (' (dry run: starts nothing)' if self.dry_run else ''))
        rows = []
        self._init_lease()
        if not once:
            self.open_cpu_log()
            self.start_cpu()
            self.start_pulse()
            self.start_bark_reaper()
            self.start_ci_limits()
            self.start_ddb_lower()
        prev_sigterm = None
        if not once and hasattr(signal, 'SIGTERM') and threading.current_thread() is threading.main_thread():
            def _on_term(_signum, _frame):
                raise KeyboardInterrupt
            prev_sigterm = signal.signal(signal.SIGTERM, _on_term)
        try:
            while True:
                if self._refresh_role():
                    rows = self.round()
                    if self._can_act():
                        self.publish(self.status(rows))
                        self.publish_extras(rows, include_jobs=True)
                self.publish_host_feed()
                if once:
                    return 0
                if self.role == 'active':
                    self.idle(rows)
                else:
                    time.sleep(self.every)
        except KeyboardInterrupt:
            pass
        finally:
            if prev_sigterm is not None:
                signal.signal(signal.SIGTERM, prev_sigterm)
            if not once:
                self.state = 'stopped'
                fenced = self.role == 'active' and (self.lease is None or self.lease.is_fenced_ok())
                if fenced:
                    self.publish(self.status(rows, state='stopped'))
                if self.lease is not None and self.lease.is_active:
                    self.lease.release()
                self.publish_host_feed()
            self.stop_bark_reaper()
            self.stop_ci_limits()
            self.stop_ddb_lower()
            self.stop_pulse()
            self.stop_cpu()
        return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--once', action='store_true', help='one round, then exit')
    ap.add_argument('--dry-run', action='store_true', help='start nothing; publish nothing')
    a = ap.parse_args(argv)
    conf = load_conf()
    if conf.get('OCI_AUTH'):     # read by lib.sh's oci_cli in the ops subprocesses
        os.environ['OCI_AUTH'] = conf['OCI_AUTH']
    return Watchdog(conf, dry_run=a.dry_run).run(once=a.once)


if __name__ == '__main__':
    sys.exit(main())
