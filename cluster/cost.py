#!/usr/bin/env python3
"""The cost ledger: what every minute of every machine cost, and what it was doing.

A node that has PISOT_COST_LEDGER set runs `cost.py watch` next to its other sidecars. It
writes one record per minute (more exactly, one per stretch of one activity) to its own
disk and to S3. People read the totals with `cost.py report`. See docs/COST_LEDGER.md.

Layout under the ledger address (PISOT_COST_LEDGER, e.g. s3://<bucket>/cost):
  minutes/<node>/<YYYYMMDDTHH>.jsonl   the node's records for one UTC hour, rewritten as it goes
  standing/<YYYY-MM-DD>.json           costs that run while nothing does: disks, snapshots
  billed/<cloud>/<YYYY-MM-DD>.json     what the provider billed that day (or a figure recorded by hand)

A record: {"ts", "secs", "node", "kind", "id", "rate", "usd"}. `kind` is what the machine
was doing (proof, test, selftest, drain, grace, idle, hold, boot, gap, other) and `id`
names the job or test run. `usd` is rate x secs / 3600, with the rate in dollars an hour.

    cost.py watch    --data D --node N --hourly-usd R [--uri URI|local]
    cost.py standing --config FILE [--days N]
    cost.py billed   --cloud aws --days N --run          (asks Cost Explorer: about one cent a call)
    cost.py billed   --cloud gcp --date D --usd X --note TEXT   (a figure recorded by hand)
    cost.py report   [--since D] [--until D] [--config FILE] [--json] [--publish URI]
    cost.py sync     --publish URI [--run] [--gcp-table T] [--oci-tenancy OCID] [--cap aws=200]   (billed totals for the dashboard)
    cost.py compare  --ledger FILE --cost-state FILE --cost-start FILE
"""
import argparse
import datetime
import json
import os
import re
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from s3_queue import S3WorkQueue, _aws_bin, parse_s3_uri  # noqa: E402

try:
    import fcntl
except ImportError:         # Windows: nodes are Linux; the tests do not need the lock
    fcntl = None

LEDGER_NAME = 'cost_ledger.jsonl'
UPLOADED_NAME = 'cost_uploaded'      # the last hour that is finished and uploaded
ACTIVITY_NAME = 'activity'
TICK_SEC = 60
HOUR = 3600
KINDS = ('proof', 'test', 'selftest', 'drain', 'grace', 'idle', 'hold', 'boot', 'gap', 'other')
URI_FILE = '~/.config/pisot/cost_uri'
CONFIG_FILE = '~/.config/pisot/cost.json'
DAYS_PER_MONTH = 365.0 / 12


def log(msg):
    print(f'[cost] {msg}', flush=True)


# ---- time and labels ---------------------------------------------------------
def utc(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc)


def hour_key(ts):
    return utc(ts).strftime('%Y%m%dT%H')


def day_of(ts):
    return utc(ts).strftime('%Y-%m-%d')


def day_start(day):
    d = datetime.datetime.strptime(day, '%Y-%m-%d').replace(tzinfo=datetime.timezone.utc)
    return int(d.timestamp())


def split_hours(start, end):
    """(s, e) pieces of [start, end) that do not cross an hour, so a day's total is exact."""
    while start < end:
        stop = min(end, (start // HOUR + 1) * HOUR)
        yield start, stop
        start = stop


def label_parts(text):
    """('proof', 'bench-1') from 'proof:bench-1'. Unknown kinds become 'other'."""
    kind, _, ident = (text or '').strip().partition(':')
    kind = kind if kind in KINDS else 'other'
    return kind, re.sub(r'[^A-Za-z0-9._-]', '', ident)[:64]


def read_label(data, default='other'):
    try:
        with open(os.path.join(data, ACTIVITY_NAME)) as f:
            text = f.read().strip()
    except OSError:
        text = ''
    return label_parts(text or default)


def uptime_sec():
    try:
        with open('/proc/uptime') as f:
            return float(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return None


# ---- the ledger in S3 --------------------------------------------------------
class CostStore:
    """Small wrapper over S3WorkQueue's object calls. Names are relative to the ledger address."""

    def __init__(self, uri, client=None, quick=False):
        self.q = S3WorkQueue(uri, client=client)
        if quick and client is None and self.q.s3 is not None:
            try:                                    # the sidecar must never sit long on a slow S3
                import boto3
                from botocore.config import Config
                self.q.s3 = boto3.client('s3', config=Config(connect_timeout=3, read_timeout=10,
                                                             retries={'max_attempts': 1}))
            except Exception:
                pass

    def put(self, name, body, content_type='application/json'):
        return self.q.put_blob(name, body, content_type)

    def put_once(self, name, body):
        return self.q.put_blob_once(name, body)

    def get(self, name):
        return self.q.get_blob(name)

    def get_json(self, name):
        raw = self.get(name)
        try:
            return json.loads(raw) if raw else None
        except ValueError:
            return None

    def list(self, sub):
        """Names under sub/, relative to the ledger address, with no cap at 1000."""
        q = self.q
        pfx = f'{q.prefix}/{sub}/' if q.prefix else f'{sub}/'
        strip = len(q.prefix) + 1 if q.prefix else 0
        out, token = [], None
        while True:
            if q.s3 is not None:
                kw = {'Bucket': q.bucket, 'Prefix': pfx}
                if token:
                    kw['ContinuationToken'] = token
                r = q.s3.list_objects_v2(**kw)
            else:
                cmd = [q.aws, 's3api', 'list-objects-v2', '--bucket', q.bucket, '--prefix', pfx,
                       '--output', 'json'] + (['--continuation-token', token] if token else [])
                p = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
                if p.returncode != 0:
                    raise OSError((p.stderr or 'list failed').strip()[:200])
                r = json.loads(p.stdout) if p.stdout.strip() else {}
            out += [o['Key'][strip:] for o in r.get('Contents') or []]
            token = r.get('NextContinuationToken') if r.get('IsTruncated') else None
            if not token:
                return out


def reading_client():
    """A plain boto3 S3 client for the report, or None where boto3 is missing.

    The report only lists and reads objects, which any boto3 can do. Left to itself, S3WorkQueue sends every call
    through the aws command when boto3 is too old for conditional writes (Ubuntu 24.04's apt copy, as on the
    orchestrator host): about 2.5 CPU seconds an object, hundreds of objects a report, on a 1 GB machine.
    """
    try:
        import boto3
        return boto3.client('s3')
    except Exception:
        return None


# ---- the node's own ledger ---------------------------------------------------
def _valid(r):
    return isinstance(r, dict) and all(isinstance(r.get(k), (int, float)) for k in ('ts', 'secs', 'usd')) \
        and isinstance(r.get('node'), str)


class Local:
    """The node's own ledger file. Memory holds only the hours not yet safely uploaded."""

    def __init__(self, path, keep_from=''):
        self.path = path
        self.hours = {}                             # hour key -> records
        self.covered = 0
        torn = False
        try:
            with open(path, 'rb') as f:
                for raw in f:
                    torn = not raw.endswith(b'\n')
                    try:
                        r = json.loads(raw)
                    except ValueError:
                        continue                    # a torn line after a crash
                    if not _valid(r):
                        continue
                    self.covered = max(self.covered, int(r['ts'] + r['secs']))
                    if hour_key(r['ts']) > keep_from:
                        self.hours.setdefault(hour_key(r['ts']), []).append(r)
        except OSError:
            pass
        if torn:                                    # do not glue the next record onto a half line
            with open(path, 'ab') as f:
                f.write(b'\n')

    def covered_until(self):
        return self.covered

    def add(self, rec):
        self.hours.setdefault(hour_key(rec['ts']), []).append(rec)
        self.covered = max(self.covered, int(rec['ts'] + rec['secs']))
        with open(self.path, 'a') as f:
            f.write(json.dumps(rec, sort_keys=True) + '\n')

    def hour_body(self, key):
        return ''.join(json.dumps(r, sort_keys=True) + '\n' for r in self.hours.get(key, [])).encode()

    def forget_through(self, key):
        for h in [h for h in self.hours if h <= key]:
            del self.hours[h]


class Watcher:
    """Accounts for every second this machine is up, from the moment the sidecar starts, and
    for the time before it (boot, or a gap within the same boot) when it starts."""

    def __init__(self, node, rate, data, store=None, clock=time.time, uptime=uptime_sec,
                 sleep=time.sleep, tick=TICK_SEC):
        self.node, self.rate, self.data, self.store = node, float(rate), data, store
        self.clock, self.uptime, self.sleep, self.tick_sec = clock, uptime, sleep, tick
        self.marker = os.path.join(data, UPLOADED_NAME)
        # Every hour after the marker may still need uploading (after an outage, or a restart).
        # Without S3 there is nothing to upload, so only the current hour is kept in memory.
        through = self._read_marker() if store else hour_key(int(clock()) - HOUR)
        self.local = Local(os.path.join(data, LEDGER_NAME), keep_from=through)
        self.dirty = set(self.local.hours) if store else set()
        self.cursor = 0
        self.stopping = False
        self.upload_ok = True

    def _read_marker(self):
        try:
            with open(self.marker) as f:
                return f.read().strip()
        except OSError:
            return ''

    def account(self, start, end, kind, ident=''):
        for s, e in split_hours(int(start), int(end)):
            self.local.add({'ts': s, 'secs': e - s, 'node': self.node, 'kind': kind, 'id': ident,
                            'rate': self.rate, 'usd': round(self.rate * (e - s) / 3600.0, 6)})
            self.dirty.add(hour_key(s))

    def begin(self):
        """Count the time before this sidecar started, and set the cursor to now."""
        now = int(self.clock())
        up = self.uptime()
        boot = now - int(up) if up is not None else None
        covered = self.local.covered_until()
        if boot is not None and covered >= boot:
            self.account(covered, now, 'gap')       # the machine was on, with no sidecar
        elif boot is not None:
            self.account(boot, now, 'boot')
        self.cursor = max(now, self.local.covered_until())

    def step(self, now=None):
        if not self.cursor:
            self.begin()                            # never account from the epoch
        now = int(self.clock() if now is None else now)
        if now > self.cursor:
            kind, ident = read_label(self.data)
            self.account(self.cursor, now, kind, ident)
            self.cursor = now
        self.upload()
        if self.store is None:                      # keep memory to the current hour
            self.local.forget_through(hour_key(self.cursor - HOUR))

    def upload(self):
        if self.store is None:
            return
        ok = True
        for key in sorted(self.dirty):
            if self.store.put(f'minutes/{self.node}/{key}.jsonl', self.local.hour_body(key),
                              'application/x-ndjson'):
                self.dirty.discard(key)
            else:
                ok = False
        # Hours before the oldest one still waiting, and before this one, are finished for good.
        cur = hour_key(self.cursor)
        waiting = [h for h in self.dirty if h < cur]
        limit = min(waiting) if waiting else cur
        done = [h for h in self.local.hours if h < limit]
        if done:
            self.local.forget_through(max(done))
            try:
                with open(self.marker, 'w') as f:
                    f.write(max(done))
            except OSError:
                pass
        if ok != self.upload_ok:
            log('ledger uploads work again' if ok else 'cannot upload the ledger; keeping it on disk')
            self.upload_ok = ok

    def run(self):
        self.begin()
        self.step()
        due = self.cursor + self.tick_sec
        while not self.stopping:
            self.sleep(0.25)
            if self.clock() >= due:
                self.step()
                due = self.cursor + self.tick_sec
        self.step()                                 # the part of a minute that was running


def take_lock(path, wait=120.0, sleep=time.sleep):
    """Hold the one sidecar lock. The sidecar of the run that just ended may still be finishing
    its last upload, so wait for it: giving up would leave the next run with no ledger."""
    f = open(path, 'w')
    if fcntl is None:
        return f
    end = time.time() + wait
    while True:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except OSError:
            if time.time() >= end:
                f.close()
                return None
            sleep(0.5)


def watch(args):
    os.makedirs(args.data, exist_ok=True)
    lock = take_lock(os.path.join(args.data, 'cost_ledger.lock'))
    if lock is None:
        log('another ledger sidecar still holds the lock after 2 minutes; this one exits')
        return 0
    uri = args.uri or os.environ.get('PISOT_COST_LEDGER', '')
    store = None
    if uri and uri != 'local':
        try:
            store = CostStore(uri, quick=True)
        except Exception as e:          # no S3 library or tool: the disk ledger still runs
            log(f'no upload ({e}); keeping the ledger on disk only')
    if args.hourly_usd <= 0:
        log('PISOT_HOURLY_USD is not set: records will show $0 until it is')
    w = Watcher(args.node, args.hourly_usd, args.data, store)
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: setattr(w, 'stopping', True))
    log(f'{args.node}: ledger at {w.local.path}, {"uploading to " + uri if store else "on disk only"}')
    w.run()
    return 0


# ---- costs that run while nothing does ---------------------------------------
def load_config(path):
    try:
        with open(os.path.expanduser(path or CONFIG_FILE)) as f:
            cfg = json.load(f)
    except (OSError, ValueError) as e:
        sys.exit(f'error: cannot read the cost settings {path or CONFIG_FILE}: {e}')
    cfg.setdefault('nodes', {})
    cfg.setdefault('standing', [])
    return cfg


def standing_day(cfg, day):
    items = []
    for it in cfg['standing']:
        usd = round(float(it['usd_per_month']) / DAYS_PER_MONTH, 6)
        cloud = it.get('cloud') or cfg['nodes'].get(it.get('node', ''), 'unknown')
        items.append({'name': it['name'], 'node': it.get('node', ''), 'cloud': cloud, 'usd': usd})
    return {'date': day, 'items': items, 'computed_ts': int(time.time())}


def standing(store, cfg, days, today=None):
    """Write the daily rows for the last `days` finished days. A day already written is kept:
    changing the settings does not rewrite history. Returns the days written."""
    today = today or day_of(time.time())
    written = []
    for k in range(1, days + 1):
        day = day_of(day_start(today) - k * 86400)
        if store.put_once(f'standing/{day}.json', json.dumps(standing_day(cfg, day), indent=1).encode()):
            written.append(day)
    return written


# ---- what the provider billed ------------------------------------------------
# Usage only: tax, support and monthly fees land on single days and are not what a node cost.
CE_USAGE = ['Usage', 'DiscountedUsage', 'SavingsPlanCoveredUsage']
CE_FILTER = json.dumps({'Dimensions': {'Key': 'RECORD_TYPE', 'Values': CE_USAGE}})


NODE_TAG = 'pisot-cluster'      # deploy.sh puts it on every instance and volume; its value is the node's name


def fetch_aws_billed(start, end, run=subprocess.run):
    """{day: {"usd", "by_service", "estimated", "by_node"?}} for [start, end) from Cost Explorer. Credits and
    refunds are not in the figure, so it is what was used, not what was paid. About one cent a call.

    The same call groups by the node tag, so AWS itself says what each node cost. `by_node` is there only for a day
    on which some cost carries the tag: the tag counts for billing only from the day it was switched on, and what
    is not tagged (S3, the public address, old volumes) is the day's total minus the tagged sum."""
    out, token = {}, None
    while True:
        cmd = [_aws_bin(), 'ce', 'get-cost-and-usage', '--time-period', f'Start={start},End={end}',
               '--granularity', 'DAILY', '--metrics', 'UnblendedCost',
               '--group-by', 'Type=DIMENSION,Key=SERVICE', f'Type=TAG,Key={NODE_TAG}',
               '--filter', CE_FILTER, '--output', 'json']
        if token:
            cmd += ['--next-page-token', token]
        p = run(cmd, capture_output=True, text=True, timeout=120, check=False)
        if p.returncode != 0:
            raise OSError((p.stderr or 'Cost Explorer call failed').strip()[:300])
        answer = json.loads(p.stdout)
        for row in answer.get('ResultsByTime', []):
            day = row['TimePeriod']['Start']
            by = out.setdefault(day, {'usd': 0.0, 'by_service': {}, 'estimated': False})
            for g in row.get('Groups', []):
                amount = round(float(g['Metrics']['UnblendedCost']['Amount']), 4)
                by['by_service'][g['Keys'][0]] = round(by['by_service'].get(g['Keys'][0], 0.0) + amount, 4)
                # the tag key reads 'pisot-cluster$<node>'; no value after the $ means untagged
                node = g['Keys'][1].partition('$')[2] if len(g['Keys']) > 1 else ''
                if node:
                    nodes = by.setdefault('by_node', {})
                    nodes[node] = round(nodes.get(node, 0.0) + amount, 4)
            by['usd'] = round(sum(by['by_service'].values()), 4)
            by['estimated'] = by['estimated'] or bool(row.get('Estimated', False))
        token = answer.get('NextPageToken')
        if not token:
            return out


def record_billed(store, cloud, day, usd, source, note='', by_service=None, final=True):
    obj = {'cloud': cloud, 'date': day, 'usd': round(float(usd), 4), 'source': source,
           'note': note, 'by_service': by_service or {}, 'final': final, 'fetched_ts': int(time.time())}
    return store.put(f'billed/{cloud}/{day}.json', json.dumps(obj, indent=1).encode())


# ---- billed figures for the dashboard (docs/BILLED_COST.md) -------------------
# `sync` fetches what each cloud billed, keeps the last good figure of a cloud that fails, and
# publishes daily totals only (and AWS's per-node figures by tag): no account, no billing account, no service breakdown.
BILLED_NAME = 'status_billed.json'      # the bucket makes only status_*.json public
GCP_TABLE_FILE = '~/.config/pisot/gcp_billing_table'
CE_MIN_GAP_SEC = 3600            # Cost Explorer costs a cent a request: never twice in an hour
DEFAULT_SINCE = '2026-12-01'
_TABLE_RE = re.compile(r'^[A-Za-z0-9_.:-]+$')
_PROJECT_RE = re.compile(r'^[a-z][a-z0-9-]{4,28}[a-z0-9]$')
_DAY_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def gcp_query(table, since, project=''):
    """The BigQuery SQL for one UTC day's cost before credits. The inputs are checked here because
    they go into the text of the query."""
    if not _TABLE_RE.match(table or ''):
        raise ValueError('the billing table name has odd characters')
    if not _DAY_RE.match(since or ''):
        raise ValueError('since must be YYYY-MM-DD')
    if project and not _PROJECT_RE.match(project):
        raise ValueError('the project id has odd characters')
    where = f"usage_start_time >= TIMESTAMP('{since}')"
    if project:
        where += f" AND project.id = '{project}'"
    return ("SELECT FORMAT_DATE('%Y-%m-%d', DATE(usage_start_time, 'UTC')) AS day, "
            f"SUM(cost) AS usd FROM `{table}` WHERE {where} GROUP BY day ORDER BY day")


def fetch_gcp_billed(table, since, project='', run=subprocess.run):
    """{day: {"usd", "estimated"}} from Google's billing export in BigQuery. `cost` is before
    credits. Google's export is usually less than a day behind, so the newest day may grow."""
    cmd = ['bq', 'query', '--use_legacy_sql=false', '--format=json', '--nouse_cache',
           '--max_rows=1000', gcp_query(table, since, project)]
    p = run(cmd, capture_output=True, text=True, timeout=180, check=False)
    if p.returncode != 0:
        raise OSError((p.stderr or p.stdout or 'bq query failed').strip()[:300])
    try:
        rows = json.loads(p.stdout) if p.stdout.strip() else []
    except ValueError as e:
        raise OSError(f'bq printed something other than JSON: {e}')
    out = {}
    for r in rows:
        day = r.get('day')
        if day and _DAY_RE.match(day):
            out[day] = {'usd': round(float(r.get('usd') or 0.0), 4), 'estimated': False}
    return out


_OCID_RE = re.compile(r'^ocid1\.tenancy\.[A-Za-z0-9._-]{10,200}$')
_PROFILE_RE = re.compile(r'^[A-Za-z0-9_.-]{1,64}$')
_AUTH_RE = re.compile(r'^[A-Za-z_]{1,40}$')
OCI_MAX_PAGES = 20


def _oci_bin():
    for d in (os.path.expanduser('~/bin'), os.path.expanduser('~/.local/bin')):
        p = os.path.join(d, 'oci')
        if os.path.exists(p):
            return p
    return 'oci'


def fetch_oci_billed(tenancy, start, end, profile='', run=subprocess.run, auth=''):
    """{day: {"usd", "by_service", "estimated"}} for [start, end) from Oracle's usage API (free to call).
    `computed-amount` is before credits, so it is what was used, not what was paid. The newest day is
    still growing and is marked estimated. Oracle's usage reports run up to a day behind."""
    if not _OCID_RE.match(tenancy or ''):
        raise ValueError('the Oracle tenancy id does not look like ocid1.tenancy.…')
    if profile and not _PROFILE_RE.match(profile):
        raise ValueError('the Oracle profile name has odd characters')
    if auth and not _AUTH_RE.match(auth):
        raise ValueError('the Oracle auth mode has odd characters')
    last = (datetime.date.fromisoformat(end) - datetime.timedelta(days=1)).isoformat()
    out, page = {}, None
    for _ in range(OCI_MAX_PAGES):
        cmd = [_oci_bin(), 'usage-api', 'usage-summary', 'request-summarized-usages', '--tenant-id', tenancy,
               '--time-usage-started', f'{start}T00:00:00Z', '--time-usage-ended', f'{end}T00:00:00Z',
               '--granularity', 'DAILY', '--query-type', 'COST', '--group-by', '["service"]', '--output', 'json']
        if auth:
            cmd += ['--auth', auth]
        if profile:
            cmd += ['--profile', profile]
        if page:
            cmd += ['--page', page]
        p = run(cmd, capture_output=True, text=True, timeout=120, check=False, stdin=subprocess.DEVNULL)
        if p.returncode != 0:
            raise OSError((p.stderr or 'Oracle usage call failed').strip()[:300])
        try:
            answer = json.loads(p.stdout)
        except ValueError as e:
            raise OSError(f'oci printed something other than JSON: {e}')
        for it in ((answer.get('data') or {}).get('items') or []):
            day = str(it.get('time-usage-started') or '')[:10]
            if not _DAY_RE.match(day):
                continue
            by = out.setdefault(day, {'usd': 0.0, 'by_service': {}, 'estimated': day >= last})
            amount = round(float(it.get('computed-amount') or 0.0), 4)
            svc = str(it.get('service') or 'other')
            by['by_service'][svc] = round(by['by_service'].get(svc, 0.0) + amount, 4)
            by['usd'] = round(sum(by['by_service'].values()), 4)
        page = answer.get('opc-next-page')
        if not page:
            return out
    raise OSError('Oracle usage answer has more pages than expected')


def _cloud_entry(days, now, state='ok', error='', fetched_ts=None, cap=None):
    rows = [dict({'date': d, 'usd': round(v['usd'], 4), 'final': not v.get('estimated', False)},
                 **({'by_node': v['by_node']} if v.get('by_node') else {}))
            for d, v in sorted(days.items())]
    e = {'state': state, 'days': rows, 'total_usd': round(sum(r['usd'] for r in rows), 2),
         'through': rows[-1]['date'] if rows else '', 'fetched_ts': int(fetched_ts or now)}
    if error:
        e['error'] = error
    if cap:
        e['cap_usd'] = cap
    return e


def build_billed_summary(prev, results, now, since, caps=None):
    """The published summary. results: {cloud: ('ok', {day: {...}}) | ('not_set_up', why) |
    ('error', why) | ('skipped', None)}. A cloud that fails keeps its last good days and is marked
    stale; one that never worked says not_set_up or error. Never a made-up zero."""
    caps = caps or {}
    prev_clouds = (prev or {}).get('clouds', {})
    clouds = {}
    for cloud, (kind, payload) in sorted(results.items()):
        old = prev_clouds.get(cloud)
        had = old and old.get('days')
        if kind == 'ok':
            e = _cloud_entry(payload, now, cap=caps.get(cloud))
        elif kind == 'skipped' and old:
            e = dict(old)                     # asked too recently: what we have stands
        elif had:
            e = dict(old)
            e['state'], e['error'] = 'stale', str(payload or '')[:200]
        else:
            e = {'state': kind if kind in ('not_set_up', 'error') else 'not_set_up', 'days': [],
                 'total_usd': 0.0, 'through': '', 'fetched_ts': 0}
            if payload:
                e['error'] = str(payload)[:200]
        if caps.get(cloud):
            e['cap_usd'] = caps[cloud]
        clouds[cloud] = e
    return {'generated_ts': int(now), 'since': since, 'basis': 'before credits, UTC days',
            'clouds': clouds}


def read_published(uri):
    """The summary published last time, or None."""
    bucket, key = parse_s3_uri(uri)
    head, _, name = key.rpartition('/')
    raw = S3WorkQueue(f's3://{bucket}/{head}' if head else f's3://{bucket}').get_blob(name)
    try:
        obj = json.loads(raw) if raw else None
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def gcp_table(arg):
    table = arg or os.environ.get('PISOT_GCP_BILLING_TABLE', '')
    if not table:
        try:
            with open(os.path.expanduser(GCP_TABLE_FILE)) as f:
                table = f.read().strip()
        except OSError:
            pass
    return table


def sync_billed(prev, now, since, aws_run, gcp_table_name, gcp_project='', caps=None,
                fetch_aws=fetch_aws_billed, fetch_gcp=fetch_gcp_billed, run=subprocess.run,
                oci_tenancy='', oci_profile='', oci_auth='', fetch_oci=fetch_oci_billed):
    """One round of fetching. Returns (summary, notes). aws_run False: AWS is not asked at all.
    Oracle is asked only when a tenancy is given; without one it is left out of the summary."""
    results, notes = {}, []
    if oci_tenancy:
        try:
            oci_kw = {'run': run, 'auth': oci_auth} if oci_auth else {'run': run}
            days = fetch_oci(oci_tenancy, since, day_of(now + 86400), oci_profile, **oci_kw)
            if days:
                results['oci'] = ('ok', days)
                notes.append('oci: ok')
            else:                              # usage reports run behind: no rows yet is not $0
                results['oci'] = ('not_set_up', 'Oracle has reported no usage yet')
                notes.append('oci: no usage reported yet')
        except (OSError, ValueError) as e:
            results['oci'] = ('error', str(e))
            notes.append(f'oci: {e}')
    old_aws = ((prev or {}).get('clouds') or {}).get('aws') or {}
    if not aws_run:
        results['aws'] = ('skipped', None) if old_aws else ('not_set_up', 'not asked (no --run)')
        notes.append('aws: not asked (no --run)')
    elif old_aws.get('fetched_ts') and now - old_aws['fetched_ts'] < CE_MIN_GAP_SEC \
            and old_aws.get('state') == 'ok':
        results['aws'] = ('skipped', None)
        notes.append('aws: asked less than an hour ago, kept')
    else:
        try:
            end = day_of(now + 86400)             # Cost Explorer's end day is exclusive
            results['aws'] = ('ok', fetch_aws(since, end, run=run))
            notes.append('aws: ok')
        except (OSError, ValueError) as e:
            results['aws'] = ('error', str(e))
            notes.append(f'aws: {e}')
    if not gcp_table_name:
        results['gcp'] = ('not_set_up', 'no billing table set (see docs/BILLED_COST.md)')
        notes.append('gcp: no billing table set')
    else:
        try:
            days = fetch_gcp(gcp_table_name, since, gcp_project, run=run)
            if days:
                results['gcp'] = ('ok', days)
                notes.append('gcp: ok')
            else:                              # an export that is on but still empty is not $0
                results['gcp'] = ('not_set_up', 'the export has no rows yet')
                notes.append('gcp: the export has no rows yet')
        except (OSError, ValueError) as e:
            msg = str(e)
            results['gcp'] = ('not_set_up' if 'Not found' in msg else 'error', msg)
            notes.append(f'gcp: {msg}')
    return build_billed_summary(prev, results, now, since, caps), notes


# ---- the report --------------------------------------------------------------
def read_minutes(store, since, until):
    """(records, conflicts): the records of the days since..until once per (node, ts), and how many
    times two different records claimed the same minute (two machines with one name)."""
    names = []
    for name in store.list('minutes'):
        m = re.fullmatch(r'minutes/[^/]+/(\d{8})T\d{2}\.jsonl', name)
        if m and since <= f'{m.group(1)[:4]}-{m.group(1)[4:6]}-{m.group(1)[6:]}' <= until:
            names.append(name)
    with ThreadPoolExecutor(8) as pool:
        bodies = list(pool.map(lambda n: store.get(n) or b'', names))
    seen, conflicts = {}, 0
    for body in bodies:
        for line in body.decode('utf-8', 'replace').splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if not _valid(r):
                continue
            key = (r['node'], r['ts'])
            if key not in seen:
                seen[key] = r
            elif seen[key] != r:
                conflicts += 1
    return list(seen.values()), conflicts


def read_days(store, sub, since, until):
    out = []
    for name in store.list(sub):
        m = re.search(r'(\d{4}-\d{2}-\d{2})\.json$', name)
        if m and since <= m.group(1) <= until:
            obj = store.get_json(name)
            if isinstance(obj, dict):
                out.append(obj)
    return sorted(out, key=lambda o: o.get('date', ''))


def build_report(recs, standing_rows, billed_rows, nodes_cloud, since, until, conflicts=0):
    """All the arithmetic of the report, on plain lists so it can be tested without S3."""
    by_node, by_kind, by_job, by_day, zero_rate = {}, {}, {}, {}, set()
    compute = {}                                    # (cloud, day) -> usd
    unmapped = set()
    for r in recs:
        usd, day = r['usd'], day_of(r['ts'])
        by_node[r['node']] = by_node.get(r['node'], 0.0) + usd
        by_kind[r['kind']] = by_kind.get(r['kind'], 0.0) + usd
        key = f'{r["kind"]}:{r["id"]}' if r.get('id') else r['kind']
        by_job[key] = by_job.get(key, 0.0) + usd
        by_day[day] = by_day.get(day, 0.0) + usd
        if r.get('rate', 0) <= 0:
            zero_rate.add(r['node'])
        cloud = nodes_cloud.get(r['node'])
        if cloud is None:
            unmapped.add(r['node'])
            continue
        compute[(cloud, day)] = compute.get((cloud, day), 0.0) + usd
    stand_total, stand_by = 0.0, {}
    standing_cd = {}
    for row in standing_rows:
        for it in row['items']:
            stand_total += it['usd']
            stand_by[it['name']] = stand_by.get(it['name'], 0.0) + it['usd']
            standing_cd[(it['cloud'], row['date'])] = standing_cd.get((it['cloud'], row['date']), 0.0) + it['usd']
    billed_cd, provisional, sources = {}, set(), {}
    for b in billed_rows:
        billed_cd[(b['cloud'], b['date'])] = b['usd']
        sources.setdefault(b['cloud'], set()).add(b.get('source', ''))
        if not b.get('final', True):
            provisional.add(b['date'])
    clouds = {}
    for (cloud, day), billed in billed_cd.items():
        c = clouds.setdefault(cloud, {'days': 0, 'billed': 0.0, 'modelled': 0.0})
        c['days'] += 1
        c['billed'] += billed
        c['modelled'] += compute.get((cloud, day), 0.0) + standing_cd.get((cloud, day), 0.0)
    # The comparison only means something when every node of the cloud was in the ledger that day
    # and the standing rows exist: say so where they are not.
    seen_nodes = {(r['node'], day_of(r['ts'])) for r in recs}
    missing = {}
    for (cloud, day) in billed_cd:
        gone = sorted(n for n, c in nodes_cloud.items() if c == cloud and (n, day) not in seen_nodes)
        if gone:
            missing.setdefault(cloud, {})[day] = gone
    stand_days = {row['date'] for row in standing_rows}
    no_standing = sorted({day for (_, day) in billed_cd if day not in stand_days})
    for c in clouds.values():
        c['gap'] = round(c['billed'] - c['modelled'], 4)
        c['gap_pct'] = round(100.0 * c['gap'] / c['billed'], 1) if c['billed'] else 0.0
        c['billed'], c['modelled'] = round(c['billed'], 4), round(c['modelled'], 4)
    rnd = lambda d: {k: round(v, 4) for k, v in sorted(d.items(), key=lambda kv: -kv[1])}  # noqa: E731
    compute_total = sum(by_node.values())
    return {'since': since, 'until': until, 'compute_usd': round(compute_total, 4),
            'standing_usd': round(stand_total, 4), 'modelled_usd': round(compute_total + stand_total, 4),
            'by_node': rnd(by_node), 'by_kind': rnd(by_kind), 'by_job': rnd(by_job),
            'by_day': {k: round(v, 4) for k, v in sorted(by_day.items())}, 'standing': rnd(stand_by),
            'billed': clouds, 'provisional_days': sorted(provisional),
            'nodes_without_rate': sorted(zero_rate), 'nodes_without_cloud': sorted(unmapped),
            'nodes_missing_on_billed_days': missing, 'billed_days_without_standing': no_standing,
            'conflicting_records': conflicts,
            'generated_ts': int(time.time())}


def fleet_clouds(path=None):
    """{node: cloud} from docs/fleet.json, the node list kept in the repo, or {} when it cannot be read."""
    path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'docs', 'fleet.json')
    try:
        with open(path) as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return {}
    return {n['name']: n['provider'] for n in doc.get('nodes', [])
            if isinstance(n, dict) and n.get('name') and n.get('provider')}


def attribute_billed(recs, clouds, nodes_cloud):
    """What each node cost, from what its cloud billed. No cloud is asked per node, so:

    - a cloud with one node (Google here) gives that node its whole bill: basis 'billed';
    - a day on which the cloud itself names the node (`by_node`, AWS by tag) gives that node what the cloud said,
      and the rest of that day (what carries no tag) goes to `unattributed`;
    - any other day is shared out by the nodes' modelled machine time that day (ledger records), and adds up to
      the bill: basis 'est.';
    - a billed day with no modelled time at all goes to `unattributed`, never spread.

    A node with only the cloud's own figures is 'billed'; with any shared-out day it is 'est.', and `billed_usd`
    says how much of its total is the cloud's own.

    recs: ledger records; clouds: the published summary's `clouds`; nodes_cloud: {node: cloud}."""
    by_cd = {}
    for r in recs:
        cloud = nodes_cloud.get(r['node'])
        if cloud is not None:
            d = by_cd.setdefault((cloud, day_of(r['ts'])), {})
            d[r['node']] = d.get(r['node'], 0.0) + r['usd']
    nodes, unattributed, through = {}, {}, {}
    for cloud, ent in sorted(clouds.items()):
        days = [d for d in (ent.get('days') or []) if isinstance(d.get('usd'), (int, float))]
        names = sorted(n for n, c in nodes_cloud.items() if c == cloud)
        if not days or not names:
            continue
        through[cloud] = max(d['date'] for d in days)
        if len(names) == 1:
            nodes[names[0]] = {'usd': round(sum(d['usd'] for d in days), 4), 'basis': 'billed', 'days': len(days),
                               'cloud': cloud}
            continue
        est, own, lost, counted = {}, {}, 0.0, {}
        for d in days:
            named = d.get('by_node') or {}
            if named:
                tagged = 0.0
                for n, v in named.items():
                    if nodes_cloud.get(n) == cloud:
                        own[n] = own.get(n, 0.0) + v
                        counted[n] = counted.get(n, 0) + 1
                        tagged += v
                lost += max(0.0, d['usd'] - tagged)
                continue
            share = by_cd.get((cloud, d['date']), {})
            total = sum(share.values())
            if total <= 0:
                lost += d['usd']
                continue
            for n, v in share.items():
                est[n] = est.get(n, 0.0) + d['usd'] * v / total
                counted[n] = counted.get(n, 0) + 1
        for n in sorted(set(est) | set(own)):
            nodes[n] = {'usd': round(est.get(n, 0.0) + own.get(n, 0.0), 4), 'basis': 'est.' if n in est else 'billed',
                        'days': counted[n], 'cloud': cloud}
            if n in own:
                nodes[n]['billed_usd'] = round(own[n], 4)
        if lost:
            unattributed[cloud] = round(lost, 4)
    return {'nodes': nodes, 'unattributed': unattributed, 'through': through}


def format_report(rep):
    money = lambda v: f'${v:,.2f}'  # noqa: E731
    out = [f'Cost ledger, {rep["since"]} to {rep["until"]} (UTC days)', '',
           f'Modelled total {money(rep["modelled_usd"])}: machines {money(rep["compute_usd"])}, '
           f'standing {money(rep["standing_usd"])}']
    for title, key in (('By node', 'by_node'), ('By what the machine was doing', 'by_job'), ('Standing', 'standing')):
        if rep[key]:
            out += ['', title]
            out += [f'  {money(v):>10}  {k}' for k, v in rep[key].items()]
    out += ['']
    if rep['billed']:
        out.append('Billed, compared with the model on the same days only')
        for cloud, c in sorted(rep['billed'].items()):
            out.append(f'  {cloud}: billed {money(c["billed"])} over {c["days"]} day(s), modelled {money(c["modelled"])}, '
                       f'unattributed {money(c["gap"])} ({c["gap_pct"]}% of the bill)')
        if rep['provisional_days']:
            out.append(f'  still revised by the provider: {", ".join(rep["provisional_days"])}')
    else:
        out.append('No billed figures recorded yet: nothing to compare the model with. See `cost.py billed`.')
    if rep['nodes_without_rate']:
        out.append(f'Warning: no hourly rate set on {", ".join(rep["nodes_without_rate"])}; their machine time shows as $0.')
    for cloud, days in sorted(rep['nodes_missing_on_billed_days'].items()):
        nodes = sorted({n for ns in days.values() for n in ns})
        out.append(f'Warning: {cloud} nodes with no ledger records on some billed days: {", ".join(nodes)}. '
                   'Their cost shows as unattributed.')
    if rep['billed_days_without_standing']:
        out.append('Warning: no standing rows for billed days '
                   f'{", ".join(rep["billed_days_without_standing"])}. Run `cost.py standing`.')
    if rep['conflicting_records']:
        out.append(f'Warning: {rep["conflicting_records"]} minute(s) have two different records: '
                   'two machines may share one node name.')
    if rep['nodes_without_cloud']:
        out.append(f'Warning: no cloud given for {", ".join(rep["nodes_without_cloud"])}; left out of the comparison.')
    return '\n'.join(out)


def report(store, cfg, since, until):
    recs, conflicts = read_minutes(store, since, until)
    return build_report(recs, read_days(store, 'standing', since, until),
                        [b for sub in sorted({n.split('/')[1] for n in store.list('billed') if n.count('/') >= 2})
                         for b in read_days(store, f'billed/{sub}', since, until)],
                        cfg['nodes'], since, until, conflicts)


# ---- checking the ledger against the node's older cost file ------------------
def compare(ledger, cost_state, cost_start):
    """(ledger usd, cost_state.json growth) for a run: they use the same rate and start together,
    so they agree to within a minute of the rate."""
    total = 0.0
    with open(ledger) as f:
        for line in f:
            try:
                total += json.loads(line)['usd']
            except (ValueError, KeyError):
                pass
    def load(path):
        with open(path) as f:
            return float(json.load(f).get('cum_usd', 0.0) or 0.0)
    return round(total, 4), round(load(cost_state) - load(cost_start), 4)


# ---- command line ------------------------------------------------------------
def ledger_uri(arg):
    uri = arg or os.environ.get('PISOT_COST_LEDGER', '')
    if not uri:
        try:
            with open(os.path.expanduser(URI_FILE)) as f:
                uri = f.read().strip()
        except OSError:
            pass
    if not uri.startswith('s3://'):
        sys.exit(f'error: where is the ledger? Pass --uri s3://<bucket>/cost, set PISOT_COST_LEDGER, or put it in {URI_FILE}')
    return uri


def sync_command(a):
    caps = {}
    for item in a.cap:
        cloud, _, usd = item.partition('=')
        try:
            caps[cloud.strip()] = float(usd)
        except ValueError:
            sys.exit(f'error: --cap wants CLOUD=USD, got {item!r}')
    prev = read_published(a.publish)
    summary, notes = sync_billed(prev, time.time(), a.since, a.run, gcp_table(a.gcp_table),
                                 a.gcp_project or os.environ.get('PISOT_GCP_PROJECT', ''), caps,
                                 oci_tenancy=a.oci_tenancy or os.environ.get('PISOT_OCI_TENANCY', ''),
                                 oci_profile=a.oci_profile or os.environ.get('PISOT_OCI_PROFILE', ''),
                                 oci_auth=a.oci_auth or os.environ.get('OCI_AUTH', ''))
    for n in notes:
        log(n)
    body = json.dumps(summary, indent=1)
    if a.dry_run:
        print(body)
        return 0
    bucket, key = parse_s3_uri(a.publish)
    head, _, name = key.rpartition('/')
    out = S3WorkQueue(f's3://{bucket}/{head}' if head else f's3://{bucket}')
    if not out.put_blob(name, body.encode(), 'application/json'):
        log('could not publish')
        return 1
    log(f'published {name}: ' + ', '.join(f'{c} ${e["total_usd"]:.2f} ({e["state"]})'
                                           for c, e in summary['clouds'].items()))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('watch', help='the node sidecar')
    p.add_argument('--data', required=True)
    p.add_argument('--node', required=True)
    p.add_argument('--hourly-usd', type=float, default=0.0)
    p.add_argument('--uri', default='')
    p = sub.add_parser('standing', help='write the daily rows for disks, snapshots and the like')
    p.add_argument('--uri', default='')
    p.add_argument('--config', default='')
    p.add_argument('--days', type=int, default=3)
    p = sub.add_parser('billed', help='record what the provider billed')
    p.add_argument('--uri', default='')
    p.add_argument('--cloud', required=True)
    p.add_argument('--days', type=int, default=7)
    p.add_argument('--run', action='store_true', help='really call Cost Explorer (about one cent)')
    p.add_argument('--date')
    p.add_argument('--usd', type=float)
    p.add_argument('--note', default='')
    p = sub.add_parser('report', help='totals, by node and by activity, against the bill')
    p.add_argument('--uri', default='')
    p.add_argument('--config', default='')
    p.add_argument('--since')
    p.add_argument('--until')
    p.add_argument('--json', action='store_true')
    p.add_argument('--publish', default='', help='also write the summary to this s3:// object')
    p.add_argument('--billed-uri', default='', help="the published billed summary (s3://.../status_billed.json): "
                   'adds billed_by_node, what each node cost from what its cloud billed')
    p = sub.add_parser('sync', help='fetch what AWS and Google billed and publish the daily totals')
    p.add_argument('--publish', required=True, help='s3:// object to write, e.g. s3://<status bucket>/status_billed.json')
    p.add_argument('--since', default=DEFAULT_SINCE, help='first day to total (UTC)')
    p.add_argument('--run', action='store_true', help='really call Cost Explorer (about one cent)')
    p.add_argument('--gcp-table', default='', help='BigQuery billing export table, project.dataset.table')
    p.add_argument('--gcp-project', default='', help='count only this Google project id')
    p.add_argument('--oci-tenancy', default='', help='Oracle tenancy id (ocid1.tenancy...): also total Oracle usage')
    p.add_argument('--oci-profile', default='', help='profile in ~/.oci/config to use for it')
    p.add_argument('--oci-auth', default='', help='Oracle CLI auth mode, e.g. instance_principal (default: OCI_AUTH env)')
    p.add_argument('--cap', action='append', default=[], metavar='CLOUD=USD', help='spend limit to show, e.g. aws=200')
    p.add_argument('--dry-run', action='store_true', help='print the summary, write nothing')
    p = sub.add_parser('compare', help="check a node's ledger against its cost_state.json")
    p.add_argument('--ledger', required=True)
    p.add_argument('--cost-state', required=True)
    p.add_argument('--cost-start', required=True)
    a = ap.parse_args(argv)

    if a.cmd == 'watch':
        return watch(a)
    if a.cmd == 'compare':
        led, old = compare(a.ledger, a.cost_state, a.cost_start)
        print(f'ledger ${led:.4f}   cost_state.json ${old:.4f}   difference ${led - old:+.4f}')
        return 0
    if a.cmd == 'sync':
        return sync_command(a)
    store = CostStore(ledger_uri(a.uri), client=reading_client() if a.cmd == 'report' else None)
    today = day_of(time.time())
    if a.cmd == 'standing':
        days = standing(store, load_config(a.config), a.days)
        print(f'wrote {len(days)} day(s): {", ".join(days) or "none (all already written)"}')
    elif a.cmd == 'billed':
        if a.usd is not None:
            if not a.date:
                sys.exit('error: a figure recorded by hand needs --date')
            ok = record_billed(store, a.cloud, a.date, a.usd, 'manual', a.note)
            print('recorded' if ok else 'could not write')
            return 0 if ok else 1
        if a.cloud != 'aws':
            sys.exit('error: only AWS can be asked; record other clouds with --date, --usd and --note')
        end = today
        start = day_of(day_start(today) - a.days * 86400)
        if not a.run:
            print(f'would ask Cost Explorer for AWS, {start} to {end} (about one cent). Add --run to do it.')
            return 0
        for day, row in sorted(fetch_aws_billed(start, end).items()):
            final = not row['estimated']
            record_billed(store, 'aws', day, row['usd'], 'cost-explorer', 'usage only; credits not subtracted',
                          row['by_service'], final)
            print(f'{day}  ${row["usd"]:.2f}{"" if final else "  (may still change)"}')
    else:
        cfg = load_config(a.config) if (a.config or os.path.exists(os.path.expanduser(CONFIG_FILE))) else {'nodes': {}, 'standing': []}
        until = a.until or today
        since = a.since or day_of(day_start(until) - 6 * 86400)
        rep = report(store, cfg, since, until)
        if a.billed_uri:
            billed = read_published(a.billed_uri)
            if billed and billed.get('clouds'):
                first = billed.get('since') or since
                recs, _ = read_minutes(store, first, until)
                rep['billed_by_node'] = dict(attribute_billed(recs, billed['clouds'], cfg['nodes'] or fleet_clouds()),
                                             since=first)
            else:
                log('no billed summary to share out; billed_by_node left out')
        print(json.dumps(rep, indent=1) if a.json else format_report(rep))
        if a.publish:
            bucket, key = parse_s3_uri(a.publish)
            head, _, name = key.rpartition('/')
            out = S3WorkQueue(f's3://{bucket}/{head}' if head else f's3://{bucket}')
            ok = out.put_blob(name, json.dumps(rep).encode(), 'application/json')
            print('published' if ok else 'could not publish', file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())
