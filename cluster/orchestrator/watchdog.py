#!/usr/bin/env python3
"""Orchestrator watchdog: restarts preempted nodes, leaves parked ones off, and
publishes status_orchestrator.json for the dashboard's orchestrator bar.

    python3 cluster/orchestrator/watchdog.py            # loop every ORCH_CHECK_SEC
    python3 cluster/orchestrator/watchdog.py --once     # one round, then exit
    python3 cluster/orchestrator/watchdog.py --dry-run  # say what it would start

It drives the same cluster files and provider code as cluster/ops (lib.sh), so
AWS, GCP and Oracle nodes are handled alike. It only ever reads state and starts
nodes: it never stops, deploys or deletes anything. Give its cloud accounts no
more than that (docs/ORCHESTRATOR.md).

Settings (environment, or KEY=value lines in ~/.config/pisot/orchestrator.env):
  ORCH_CLUSTERS        cluster names under cluster/ops/clusters/; NAME:watch = report only
  ORCH_CHECK_SEC       seconds between rounds (default 120)
  ORCH_STATUS_S3_URI   where to publish the status file (optional)
  ORCH_HOST, ORCH_SHAPE  labels for the bar (default: hostname, none)
  ORCH_BUDGET_USD      total budget shown on the bar (optional)
  NTFY_TOPIC           alerts: budget cap, repeated failed starts, unreadable markers

A stopped node is started again only when all of these hold:
  * it is not parked (stop.sh or test.sh end wrote s3://<bucket>/parked/<cluster>.json);
  * its status feed can be read, and says it neither finished nor hit 95% of its budget;
  * its feed is not a test run (a test node powers itself off when the test is over).
Anything unreadable means "do not start" for this round: a wrong start costs money,
a skipped one only waits for the next round.
"""
import argparse
import gzip
import json
import os
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
OPS = os.environ.get('PISOT_OPS_DIR') or os.path.join(REPO, 'cluster', 'ops')
CONF = os.environ.get('PISOT_ORCH_ENV') or os.path.expanduser('~/.config/pisot/orchestrator.env')
FAILS_BEFORE_ALERT = 3
BUDGET_FRACTION = 0.95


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
        if k.startswith('ORCH_') or k in ('NTFY_TOPIC', 'OCI_AUTH'):
            conf[k] = v
    return conf


def ops(cluster, script, dry_run=False, timeout=180):
    """Run a snippet with cluster/ops/lib.sh loaded for one cluster. Returns (rc, stdout)."""
    env = dict(os.environ, DRY_RUN='1' if dry_run else '0')
    cmd = ['bash', '-c', f'. "$1/lib.sh"; load_cluster "$2"; {script}', '_', OPS, cluster]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, ''
    if r.returncode and r.stderr.strip():
        log(f'{cluster}: {r.stderr.strip().splitlines()[-1]}')
    return r.returncode, r.stdout


def cluster_info(cluster):
    rc, out = ops(cluster, 'printf "%s\\n" "$PROVIDER" "${PISOT_STATUS_S3_URI:-}" "${PISOT_BUDGET_USD:-0}"')
    if rc:
        return None
    provider, status, budget = (out.splitlines() + ['', '', ''])[:3]
    try:
        budget = float(budget or 0)
    except ValueError:
        budget = 0.0
    return {'provider': provider, 'status_uri': status, 'budget': budget}


def s3_read(uri):
    """('ok', bytes) | ('missing', None) | ('error', message). Uses the aws CLI's credentials."""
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


def parse_json(raw):
    if raw[:2] == b'\x1f\x8b':          # status files are uploaded gzipped
        raw = gzip.decompress(raw)
    return json.loads(raw.decode('utf-8'))


def parked_uri(status_uri, cluster):
    bucket = status_uri[len('s3://'):].split('/', 1)[0]
    return f's3://{bucket}/parked/{cluster}.json'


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


class Watchdog:
    def __init__(self, conf, dry_run=False):
        self.conf, self.dry_run = conf, dry_run
        self.clusters = []
        for item in conf.get('ORCH_CLUSTERS', '').split():
            name, _, mode = item.partition(':')
            self.clusters.append((name, mode or 'restart'))
        self.every = max(30, int(conf.get('ORCH_CHECK_SEC', '120') or 120))
        self.fails, self.alerted, self.alerts = {}, set(), []
        self.started_ts = int(time.time())
        self.last_check_ts = None

    def notify(self, title, body, key=None):
        """One alert per key until it clears. Kept for the bar either way."""
        self.alerts.append(f'{title}: {body}')
        if key is not None:
            if key in self.alerted:
                return
            self.alerted.add(key)
        topic = self.conf.get('NTFY_TOPIC', '')
        log(f'ALERT {title}: {body}')
        if not topic or self.dry_run:
            return
        try:
            req = urllib.request.Request('https://ntfy.sh/' + urllib.parse.quote(topic), data=body.encode(),
                                         headers={'Title': title}, method='POST')
            urllib.request.urlopen(req, timeout=15).read()
        except Exception as exc:  # an alert that cannot be sent must not stop the watchdog
            log(f'ntfy failed: {exc}')

    def check(self, name, mode):
        """One cluster: returns its row for the status file."""
        row = {'name': name, 'mode': mode}
        info = cluster_info(name)
        if info is None:
            row.update(provider='?', state='unknown', note='cluster file unreadable')
            self.notify('Orchestrator: bad cluster file', f'{name}: cannot load clusters/{name}.env', key=('conf', name))
            return row
        row['provider'] = info['provider']
        rc, out = ops(name, 'node_state')
        state = out.strip() if rc == 0 else 'unknown'
        row['state'] = state
        feed = None
        if info['status_uri']:
            kind, raw = s3_read(info['status_uri'])
            if kind == 'ok':
                try:
                    feed = parse_json(raw)
                    row['spend_usd'] = round(float(feed.get('cum_usd', feed.get('est_usd', 0)) or 0), 4)
                except (ValueError, OSError):
                    feed = None
            kind, raw = s3_read(parked_uri(info['status_uri'], name))
            if kind == 'ok':
                try:
                    row['hold'] = parse_json(raw).get('reason') or 'parked'
                except (ValueError, OSError):
                    row['hold'] = 'parked'
            elif kind == 'error':
                row['hold'] = None
                row['note'] = f'parked marker unreadable: {raw}'
        if state != 'stopped' or mode != 'restart':
            if state in ('running', 'pending'):
                self.fails[name] = 0
                self.alerted.discard(('start', name))
            return row
        # A stopped node: start it only when nothing says to leave it off.
        if not info['status_uri']:
            row['note'] = 'no status feed: watch only'
            return row
        if row.get('hold'):
            return row
        if 'note' in row:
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
        log(f'{name}: stopped, not parked, work left: starting it')
        rc, _ = ops(name, 'node_start', dry_run=self.dry_run, timeout=300)
        if rc == 0:
            row['state'] = 'pending'
            row['note'] = 'started by the watchdog' + (' (dry run)' if self.dry_run else '')
            self.fails[name] = 0
        else:
            self.fails[name] = self.fails.get(name, 0) + 1
            row['note'] = f'start failed ({self.fails[name]} in a row)'
            if self.fails[name] >= FAILS_BEFORE_ALERT:
                self.notify(f'Orchestrator: start failed ({name})', f'{name}: {self.fails[name]} failed starts in a row',
                            key=('start', name))
        return row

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
        return doc

    def publish(self, doc):
        uri = self.conf.get('ORCH_STATUS_S3_URI', '')
        local = os.path.expanduser(self.conf.get('ORCH_STATUS_FILE', '~/.cache/pisot/status_orchestrator.json'))
        os.makedirs(os.path.dirname(local), exist_ok=True)
        with open(local, 'w') as f:
            json.dump(doc, f, indent=1)
        if not uri or self.dry_run:
            return
        r = subprocess.run(['aws', 's3', 'cp', local, uri, '--content-type', 'application/json',
                            '--cache-control', 'no-cache, max-age=0', '--only-show-errors'],
                           capture_output=True, text=True, timeout=60)
        if r.returncode:
            log(f'publish failed: {r.stderr.strip()[-200:]}')

    def round(self):
        self.alerts = [a for a in self.alerts if not a.startswith('Orchestrator: ')][-10:]
        rows = [self.check(n, m) for n, m in self.clusters]
        self.last_check_ts = int(time.time())
        return rows

    def run(self, once=False):
        if not self.clusters:
            log('ORCH_CLUSTERS is empty: nothing to watch')
        log(f'watching {len(self.clusters)} cluster(s) every {self.every}s'
            + (' (dry run: starts nothing)' if self.dry_run else ''))
        rows = []
        try:
            while True:
                rows = self.round()
                self.publish(self.status(rows))
                if once:
                    return 0
                time.sleep(self.every)
        except KeyboardInterrupt:
            pass
        finally:
            if not once:
                self.publish(self.status(rows, state='stopped'))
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
