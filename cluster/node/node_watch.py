#!/usr/bin/env python3
"""Node sidecar: notices for a spot interruption and for a nearly full disk.

Spot interruption: polls the cloud's metadata service every few seconds.
  AWS gives about 2 minutes' warning (spot/instance-action); GCP about 30 s
  (instance/preempted). On a machine that is neither, the check is skipped.
  One notice per interruption. The worker drains on the SIGTERM that the
  shutdown sends, as for any stop.
Disk: checks free space on the data directory every few minutes. One notice
  when it drops below --disk-warn-pct (default 10%), re-armed once it is back
  above 1.5 times that.

run.sh starts this only when a notice channel is set (PISOT_NTFY_TOPIC or PISOT_BARK_KEY). See docs/NOTIFICATIONS.md.
"""
import argparse
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'muse-resume', 'pipeline'))
import pisot_ntfy  # noqa: E402
sys.path.insert(0, os.path.join(HERE, '..'))
try:
    import live_settings  # noqa: E402  (settings changed from the bucket: docs/LIVE_SETTINGS.md)
except ImportError:
    live_settings = None

AWS = 'http://169.254.169.254'
GCP = 'http://metadata.google.internal/computeMetadata/v1'
OCI = 'http://169.254.169.254/opc/v2'


def http(method, url, headers=None, timeout=2.0):
    """(status, body text). Status 0 means the request failed outright."""
    req = urllib.request.Request(url, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        return e.code, ''
    except Exception:
        return 0, ''


class Cloud:
    """Which metadata service answers, and how to ask it about interruptions."""

    def __init__(self, fetch=http):
        self.fetch = fetch
        self.kind = None
        if self._aws_token():
            self.kind = 'aws'
        elif self.fetch('GET', f'{GCP}/instance/id', {'Metadata-Flavor': 'Google'})[0] == 200:
            self.kind = 'gcp'
        elif self.fetch('GET', f'{OCI}/instance/id', {'Authorization': 'Bearer Oracle'})[0] == 200:
            self.kind = 'oci'   # no interruption notice is read for it (interruption() has no branch for it)

    def _aws_token(self):
        st, tok = self.fetch('PUT', f'{AWS}/latest/api/token',
                             {'X-aws-ec2-metadata-token-ttl-seconds': '21600'})
        return tok if st == 200 and tok else ''

    def interruption(self):
        """None, or {'cloud', 'action', 'time'} once an interruption is scheduled."""
        if self.kind == 'aws':
            tok = self._aws_token()
            st, body = self.fetch('GET', f'{AWS}/latest/meta-data/spot/instance-action',
                                  {'X-aws-ec2-metadata-token': tok})
            if st != 200:
                return None   # 404 until AWS schedules an interruption
            try:
                d = json.loads(body)
            except ValueError:
                d = {}
            return {'cloud': 'aws', 'action': d.get('action', 'stop'), 'time': d.get('time', '')}
        if self.kind == 'gcp':
            st, body = self.fetch('GET', f'{GCP}/instance/preempted', {'Metadata-Flavor': 'Google'})
            if st == 200 and body.strip().upper() == 'TRUE':
                return {'cloud': 'gcp', 'action': 'stop', 'time': ''}
        return None


def interruption_notice(ev):
    return pisot_ntfy.spot_interruption(ev['cloud'], ev['action'], ev['time'])


def disk_notice(path, free, total):
    return pisot_ntfy.disk_nearly_full(free, total, path)


class DiskWatch:
    def __init__(self, path, warn_pct, marker):
        self.path, self.warn, self.marker = path, warn_pct / 100.0, marker
        self.sent = os.path.exists(marker)

    def check(self, usage=shutil.disk_usage):
        """A pisot_ntfy.Notice to send, or None."""
        u = usage(self.path)
        frac = u.free / u.total if u.total else 1.0
        if frac >= 1.5 * self.warn and self.sent:
            self.sent = False
            try:
                os.remove(self.marker)
            except OSError:
                pass
        if frac < self.warn and not self.sent:
            self.sent = True
            try:
                open(self.marker, 'w').close()
            except OSError:
                pass   # a full disk may refuse even this; remembered in memory
            return disk_notice(self.path, u.free, u.total)
        return None


def run(a, cloud=None, disk=None, notify=pisot_ntfy.send, sleep=time.sleep, now=time.monotonic,
        max_loops=None):
    cloud = cloud or Cloud()
    disk = disk or DiskWatch(a.data, a.disk_warn_pct, os.path.join(a.data, 'disk_alert_sent'))
    print(f'node_watch: cloud={cloud.kind or "none"}, disk {a.data}', flush=True)
    warned_spot = False
    next_disk = 0.0
    loops = 0
    while max_loops is None or loops < max_loops:
        loops += 1
        if cloud.kind and not warned_spot:
            ev = cloud.interruption()
            if ev:
                warned_spot = True
                n = interruption_notice(ev)
                print(f'{n.text}: {n.body!r}', flush=True)
                notify(n.text, n.body, priority=n.priority, tags=n.tags)
        if now() >= next_disk:
            next_disk = now() + a.disk_every
            if live_settings:           # PISOT_DISK_WARN_PCT from the bucket (1 to 50), over the flag and node.env
                live_warn = live_settings.get('PISOT_DISK_WARN_PCT')
                disk.warn = float(a.disk_warn_pct if live_warn is None else live_warn) / 100.0
            n = disk.check()
            if n:
                print(f'{n.text}: {n.body!r}', flush=True)
                notify(n.text, n.body, priority=n.priority, tags=n.tags)
        sleep(a.spot_every)
    return 0


def parse(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--data', required=True, help='data directory whose disk is watched')
    ap.add_argument('--disk-warn-pct', type=float,
                    default=float(os.environ.get('PISOT_DISK_WARN_PCT', '10')))
    ap.add_argument('--spot-every', type=float, default=5.0, help='seconds between spot checks')
    ap.add_argument('--disk-every', type=float, default=300.0, help='seconds between disk checks')
    return ap.parse_args(argv)


if __name__ == '__main__':
    sys.exit(run(parse()))
