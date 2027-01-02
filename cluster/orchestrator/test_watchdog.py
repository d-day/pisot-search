"""Offline test of the orchestrator watchdog: aws, gcloud and oci are stubs that
keep state in a temp folder, so no account or machine is touched.

    python3 -m unittest cluster.orchestrator.test_watchdog -v

Needs bash (the watchdog drives cluster/ops/lib.sh). Skipped where bash is missing.
"""
import gzip
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
WATCHDOG = os.path.join(HERE, 'watchdog.py')

AWS = r'''#!/bin/bash
echo "aws $*" >> "$T/calls.log"
if [ "$1 $2" = "s3 cp" ]; then
  src="$3" dst="$4"
  if [ "$dst" = - ]; then
    [ -f "$T/s3err" ] && { echo "fatal error: An error occurred (403) when calling the HeadObject operation: Forbidden" >&2; exit 1; }
    f="$T/s3/${src#s3://}"
    [ -f "$f" ] || { echo "fatal error: An error occurred (404) when calling the HeadObject operation: Key \"${src#s3://*/}\" does not exist" >&2; exit 1; }
    cat "$f"; exit 0
  fi
  mkdir -p "$(dirname "$T/s3/${dst#s3://}")"; cp "$src" "$T/s3/${dst#s3://}"; exit 0
fi
case "$*" in
  *"State.Name"*) cat "$T/state_aws" ;;
  *"describe-volumes"*) [ -f "$T/volumes_fail" ] && { echo "An error occurred (UnauthorizedOperation) when calling the DescribeVolumes operation" >&2; exit 254; }
     cat "$T/volumes" 2>/dev/null || echo 0 ;;
  *"start-instances"*) echo running > "$T/state_aws" ;;
esac
'''
GCLOUD = r'''#!/bin/bash
echo "gcloud $*" >> "$T/calls.log"
case "$*" in
  *"instances describe"*) case "$(cat "$T/state_gcp")" in running) echo RUNNING ;; stopped) echo TERMINATED ;; *) exit 1 ;; esac ;;
  *"instances start"*) echo running > "$T/state_gcp" ;;
esac
'''
OCI = r'''#!/bin/bash
echo "oci $*" >> "$T/calls.log"
case "$*" in
  *"compute instance get"*preemption-action*) echo TERMINATE ;;
  *"compute instance get"*time-created*) echo 2026-01-01T00:00:00.123000+00:00 ;;
  *"compute instance get"*) case "$(cat "$T/state_oci")" in running) echo RUNNING ;; stopped) echo STOPPED ;; *) exit 1 ;; esac ;;
  *"--action START"*) echo running > "$T/state_oci" ;;
  *"--action STOP"*) [ -f "$T/stop_fail" ] && { echo "ServiceError: 403 NotAuthorizedOrNotFound" >&2; exit 1; }; echo stopped > "$T/state_oci" ;;
esac
'''

CLUSTERS = {
    'g1': 'PROVIDER=gcp\nGCP_PROJECT=p\nGCP_ZONE=z\nGCP_INSTANCE=g1\nGCP_MACHINE_TYPE=c4-highcpu-32\n'
          'PISOT_STATUS_S3_URI=s3://bkt/status_g1.json\nPISOT_BUDGET_USD=8\n',
    'o1': 'PROVIDER=oci\nOCI_COMPARTMENT_ID=ocid1.compartment.x\nOCI_SHAPE=VM.Standard.E5.Flex\n'
          'OCI_NODE_ID=ocid1.instance.x\nPISOT_STATUS_S3_URI=s3://bkt/status_oci_prod.json\nPISOT_BUDGET_USD=8\n',
    'a1': 'PROVIDER=aws\nAWS_REGION=us-east-1\nAWS_INSTANCE_TYPE=c7i.8xlarge\nAWS_NODE_ID=i-x\n'
          'PISOT_STATUS_S3_URI=s3://bkt/status_a1.json\n',
    'nofeed': 'PROVIDER=gcp\nGCP_PROJECT=p\nGCP_ZONE=z\nGCP_INSTANCE=g1\nGCP_MACHINE_TYPE=c4-highcpu-32\n',
}
WORKING = {'cum_usd': 1.25, 'completed_tasks': 10, 'active_tasks': [{'label': 'A13 d1 L7'}]}


def setUpModule():
    sys.path[:0] = [HERE, os.path.dirname(HERE)]
    import example_nodes
    import watchdog
    example_nodes.no_real_files(watchdog, watchdog.node_facts)      # a laptop's real cluster files must not change an answer


@unittest.skipUnless(shutil.which('bash'), 'needs bash')
class WatchdogTest(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.t, 'bin'))
        os.makedirs(os.path.join(self.t, 'ops', 'clusters'))
        shutil.copy(os.path.join(REPO, 'cluster', 'ops', 'lib.sh'), os.path.join(self.t, 'ops'))
        for name, body in (('aws', AWS), ('gcloud', GCLOUD), ('oci', OCI)):
            p = os.path.join(self.t, 'bin', name)
            with open(p, 'w', newline='\n') as f:
                f.write(body)
            os.chmod(p, 0o755)
        for name, body in CLUSTERS.items():
            with open(os.path.join(self.t, 'ops', 'clusters', name + '.env'), 'w', newline='\n') as f:
                f.write(body)
        for p in ('gcp', 'oci', 'aws'):
            self.state(p, 'running')

    def tearDown(self):
        shutil.rmtree(self.t, ignore_errors=True)

    def state(self, provider, st):
        with open(os.path.join(self.t, f'state_{provider}'), 'w') as f:
            f.write(st + '\n')

    def put(self, key, doc, gz=False):
        p = os.path.join(self.t, 's3', 'bkt', key)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        raw = json.dumps(doc).encode()
        with open(p, 'wb') as f:
            f.write(gzip.compress(raw) if gz else raw)

    def run_once(self, clusters, *args, **env):
        e = dict(os.environ, T=self.t, HOME=self.t, PISOT_OPS_DIR=os.path.join(self.t, 'ops'),
                 PISOT_ORCH_ENV=os.path.join(self.t, 'none.env'), ORCH_CLUSTERS=clusters,
                 ORCH_STATUS_S3_URI='s3://bkt/status_orchestrator.json', ORCH_HOST='orch-test',
                 PATH=os.path.join(self.t, 'bin') + os.pathsep + os.environ['PATH'], POLL='0', **env)
        for k in ('NTFY_TOPIC', 'OCI_AUTH'):
            e.setdefault(k, '')
        open(os.path.join(self.t, 'calls.log'), 'w').close()
        r = subprocess.run([sys.executable, WATCHDOG, '--once', *args], env=e, capture_output=True, text=True,
                           timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        with open(os.path.join(self.t, 'calls.log')) as f:
            calls = f.read()
        with open(os.path.join(self.t, '.cache', 'pisot', 'status_orchestrator.json')) as f:
            status = json.load(f)
        return calls, status, r.stdout

    def row(self, status, name):
        return next(n for n in status['nodes'] if n['name'] == name)

    def test_preempted_node_is_started(self):
        self.state('gcp', 'stopped')
        self.put('status_g1.json', WORKING, gz=True)
        calls, status, _ = self.run_once('g1')
        self.assertIn('gcloud compute instances start g1', calls)
        row = self.row(status, 'g1')
        self.assertEqual((row['state'], row['note'], row['provider']), ('pending', 'started by the watchdog', 'gcp'))
        self.assertEqual(row['spend_usd'], 1.25)

    def test_parked_node_stays_off(self):
        self.state('gcp', 'stopped')
        self.put('status_g1.json', WORKING)
        self.put('parked/g1.json', {'cluster': 'g1', 'reason': 'stopped by stop.sh'})
        calls, status, _ = self.run_once('g1')
        self.assertNotIn('instances start', calls)
        self.assertEqual(self.row(status, 'g1')['hold'], 'stopped by stop.sh')

    def test_reasons_to_stay_off(self):
        self.state('gcp', 'stopped')
        for feed, why in ((dict(WORKING, cum_usd=7.7), 'budget $7.70 of $8.00'),
                          ({'cum_usd': 1, 'completed_tasks': 26, 'active_tasks': []}, 'finished (26 tasks)'),
                          (dict(WORKING, test_run={'id': 't9-a'}), 'test run t9-a')):
            self.put('status_g1.json', feed)
            calls, status, _ = self.run_once('g1')
            self.assertNotIn('instances start', calls, why)
            self.assertTrue(self.row(status, 'g1')['note'].startswith(why), self.row(status, 'g1'))

    def test_budget_cap_alerts(self):
        self.state('gcp', 'stopped')
        self.put('status_g1.json', dict(WORKING, cum_usd=7.7))
        _, status, _ = self.run_once('g1')
        self.assertTrue(any(a.startswith('Orchestrator: budget cap (g1)') for a in status['alerts']), status['alerts'])

    def test_unreadable_means_do_not_start(self):
        self.state('gcp', 'stopped')
        calls, status, _ = self.run_once('g1')        # no feed at all
        self.assertNotIn('instances start', calls)
        self.assertIn('feed unreadable', self.row(status, 'g1')['note'])
        self.put('status_g1.json', WORKING)
        open(os.path.join(self.t, 's3err'), 'w').close()   # every read refused
        calls, status, _ = self.run_once('g1')
        self.assertNotIn('instances start', calls)
        self.assertTrue(status['alerts'], 'an unreadable marker is an alert')

    def test_watch_only_and_no_feed(self):
        self.state('gcp', 'stopped')
        self.put('status_g1.json', WORKING)
        calls, status, _ = self.run_once('g1:watch nofeed')
        self.assertNotIn('instances start', calls)
        self.assertEqual(self.row(status, 'g1')['mode'], 'watch')
        self.assertEqual(self.row(status, 'nofeed')['note'], 'no status feed: watch only')

    def test_oracle_with_instance_principal(self):
        self.state('oci', 'stopped')
        self.put('status_oci_prod.json', WORKING)
        calls, status, _ = self.run_once('o1', OCI_AUTH='instance_principal')
        self.assertIn('oci --auth instance_principal compute instance action --instance-id ocid1.instance.x --action START', calls)
        self.assertEqual(self.row(status, 'o1')['provider'], 'oci')

    def test_aws_and_running_nodes(self):
        self.state('aws', 'stopped')
        self.put('status_a1.json', WORKING)
        self.put('status_g1.json', dict(WORKING, cum_usd=2.0))
        calls, status, _ = self.run_once('a1 g1')
        self.assertIn('start-instances --instance-ids i-x', calls)
        self.assertNotIn('instances start', calls)        # g1 is running
        self.assertEqual(status['spend_usd'], 3.25)

    def test_a_node_with_a_snapshot_volume_attached_is_held_not_failed(self):
        self.state('aws', 'stopped')
        self.put('status_a1.json', WORKING)
        with open(os.path.join(self.t, 'volumes'), 'w') as f:
            f.write('1\n')
        for _ in range(4):                          # more than FAILS_BEFORE_ALERT: it is a hold, not a failed start
            calls, status, out = self.run_once('a1')
        self.assertNotIn('start-instances', calls)
        self.assertIn('describe-volumes', calls)
        self.assertIn('Name=tag-key,Values=pisot-snapshot-inspect', calls)
        self.assertIn('Name=attachment.instance-id,Values=i-x', calls)
        row = self.row(status, 'a1')
        self.assertEqual(row['note'], 'start refused: a snapshot-inspection volume is attached')
        self.assertNotIn('start failed', json.dumps(status))
        self.assertTrue([a for a in status['alerts'] if 'start refused (a1)' in a], status['alerts'])
        self.assertNotIn('vol-', out + json.dumps(status))      # no volume id is printed or published

    def test_the_hold_ends_when_the_volume_is_gone(self):
        self.state('aws', 'stopped')
        self.put('status_a1.json', WORKING)
        vol = os.path.join(self.t, 'volumes')
        with open(vol, 'w') as f:
            f.write('1\n')
        calls, status, _ = self.run_once('a1')
        self.assertNotIn('start-instances', calls)
        os.remove(vol)                              # a person deleted it
        calls, status, _ = self.run_once('a1')
        self.assertIn('start-instances --instance-ids i-x', calls)
        self.assertEqual(self.row(status, 'a1')['note'], 'started by the watchdog')

    def test_a_guard_that_cannot_ask_aws_starts_the_node_and_says_so(self):
        self.state('aws', 'stopped')
        self.put('status_a1.json', WORKING)
        open(os.path.join(self.t, 'volumes_fail'), 'w').close()
        calls, status, out = self.run_once('a1')
        self.assertIn('start-instances --instance-ids i-x', calls)
        self.assertIn('could not check for a snapshot-inspection volume', self.row(status, 'a1')['note'])
        self.assertTrue([a for a in status['alerts'] if 'restart guard blind (a1)' in a], status['alerts'])
        self.assertIn('warning: a1: could not check', out)

    def test_dry_run_starts_nothing_publishes_nothing(self):
        self.state('gcp', 'stopped')
        self.put('status_g1.json', WORKING)
        calls, status, _ = self.run_once('g1', '--dry-run')
        self.assertNotIn('instances start', calls)
        self.assertEqual(self.row(status, 'g1')['note'], 'started by the watchdog (dry run)')
        self.assertNotIn('status_orchestrator.json', calls)

    def test_status_file_for_the_dashboard(self):
        self.put('status_g1.json', WORKING)
        calls, status, _ = self.run_once('g1', ORCH_BUDGET_USD='80', ORCH_SHAPE='A1 2c/12GB')
        self.assertIn('s3://bkt/status_orchestrator.json', calls)
        with open(os.path.join(self.t, 's3', 'bkt', 'status_orchestrator.json')) as f:
            self.assertEqual(json.load(f), status)
        self.assertEqual(status['host'], 'orch-test')
        self.assertEqual(status['watchdog']['state'], 'running')
        self.assertIsInstance(status['watchdog']['last_check_ts'], int)
        self.assertEqual((status['budget_usd'], status['shape']), (80.0, 'A1 2c/12GB'))
        self.assertEqual(self.row(status, 'g1')['state'], 'running')

    def test_never_stops_deploys_or_deletes(self):
        with open(WATCHDOG) as f:
            src = f.read()
        for word in ('node_stop_cloud', 'node_terminate', 'deploy.sh', 'teardown.sh', 'stop.sh'):
            self.assertNotIn(f"'{word}'", src)
            self.assertNotIn(f'ops(name, "{word}', src)
        # The one stop it has: an Oracle guest that is off but still billed (ORCH_STOP_OFF_GUESTS). Exactly one call
        # of that name, and no other command that begins "node_stop".
        self.assertEqual(src.count("ops(name, 'node_stop"), 0)
        self.assertEqual(src.count("ops(name, 'OPS_ACTION_BY=orchestrator node_stop_off_guest'"), 1)
        self.assertEqual(src.count('node_stop_'), src.count('node_stop_off_guest'))

    # An Oracle guest that powered itself off is still RUNNING to Oracle, which bills it (docs/ORACLE.md).
    def guest_off(self, parked_ago=3600, fed_ago=3600, by='node'):
        self.state('oci', 'running')
        now = int(time.time())
        self.put('status_oci_prod.json', dict(WORKING, updated_ts=now - fed_ago))
        self.put('parked/o1.json', {'cluster': 'o1', 'parked_ts': now - parked_ago, 'by': by,
                                    'reason': 'powered itself off: out of work'})

    def test_an_off_guest_oracle_still_bills_is_left_alone_unless_asked(self):
        self.guest_off()
        calls, status, _ = self.run_once('o1')
        self.assertNotIn('--action STOP', calls)
        self.assertEqual(self.row(status, 'o1')['state'], 'stopped')       # node_state reads it as stopped
        self.assertNotIn('stop_off_guests', status)

    def test_an_off_guest_oracle_still_bills_gets_an_api_stop(self):
        self.guest_off()
        calls, status, _ = self.run_once('o1', ORCH_STOP_OFF_GUESTS='1')
        self.assertIn('--action STOP', calls)
        self.assertNotIn('--action START', calls)                          # parked by the node: left off
        self.assertEqual(calls.count('--action STOP'), 1)
        self.assertEqual(self.row(status, 'o1')['note'], 'stopped an Oracle guest that was off but still billed')
        self.assertEqual(status['stop_off_guests'], {'stopped': 1, 'failed': 0})
        calls, status, _ = self.run_once('o1', ORCH_STOP_OFF_GUESTS='1')   # Oracle now says STOPPED
        self.assertNotIn('--action STOP', calls)
        self.assertEqual(status['stop_off_guests'], {'stopped': 0, 'failed': 0})

    def test_an_off_preemptible_guest_is_deleted_and_the_log_says_so(self):
        with open(os.path.join(self.t, 'ops', 'clusters', 'o1.env'), 'a', newline='\n') as f:
            f.write('OCI_PREEMPTIBLE=1\n')
        self.guest_off()
        calls, status, out = self.run_once('o1', ORCH_STOP_OFF_GUESTS='1')
        self.assertIn('compute instance terminate', calls)
        self.assertNotIn('--action STOP', calls)
        self.assertEqual(self.row(status, 'o1')['note'], 'deleted an Oracle guest that was off but still billed')
        self.assertIn('deleted the machine', out)
        self.assertNotIn('sent STOP', out)

    def test_a_working_oracle_node_is_never_stopped(self):
        for kw in (dict(fed_ago=30), dict(parked_ago=30, fed_ago=30), dict(by='alice')):
            self.guest_off(**kw)
            calls, status, _ = self.run_once('o1', ORCH_STOP_OFF_GUESTS='1')
            self.assertNotIn('--action STOP', calls, kw)
        self.guest_off()
        os.remove(os.path.join(self.t, 's3', 'bkt', 'status_oci_prod.json'))       # unreadable feed
        calls, _, _ = self.run_once('o1', ORCH_STOP_OFF_GUESTS='1')
        self.assertNotIn('--action STOP', calls)
        self.state('oci', 'running')
        self.put('status_oci_prod.json', WORKING)                                    # no marker at all
        os.remove(os.path.join(self.t, 's3', 'bkt', 'parked', 'o1.json'))
        calls, _, _ = self.run_once('o1', ORCH_STOP_OFF_GUESTS='1')
        self.assertNotIn('--action STOP', calls)

    def test_only_oracle_is_ever_sent_this_stop(self):
        self.state('gcp', 'running')
        self.put('status_g1.json', dict(WORKING, updated_ts=1))
        self.put('parked/g1.json', {'cluster': 'g1', 'parked_ts': 1, 'by': 'node', 'reason': 'powered itself off'})
        calls, _, _ = self.run_once('g1', ORCH_STOP_OFF_GUESTS='1')
        self.assertNotIn('stop', calls)

    def test_a_dry_run_sends_no_stop(self):
        self.guest_off()
        calls, status, _ = self.run_once('o1', '--dry-run', ORCH_STOP_OFF_GUESTS='1')
        self.assertNotIn('--action STOP', calls)
        self.assertEqual(self.row(status, 'o1')['note'], 'stopped an Oracle guest that was off but still billed (dry run)')

    def test_a_failed_stop_is_counted_and_alerted(self):
        self.guest_off()
        open(os.path.join(self.t, 'stop_fail'), 'w').close()
        calls, status, _ = self.run_once('o1', ORCH_STOP_OFF_GUESTS='1')
        self.assertIn('--action STOP', calls)
        self.assertEqual(status['stop_off_guests'], {'stopped': 0, 'failed': 1})
        self.assertTrue(any(a.startswith('Orchestrator: Oracle STOP failed (o1)') for a in status['alerts']), status['alerts'])


class FakeSender:
    """Stands in for watch_status.PulseSender: keeps what was submitted."""
    def __init__(self):
        self.texts, self.sent, self.failures, self.closed = [], 0, 0, False
        self.got = threading.Event()

    def submit(self, text):
        self.texts.append(text)
        self.sent += 1
        self.got.set()

    def close(self):
        self.closed = True


class PulseTest(unittest.TestCase):
    """The one-second pulse that makes the dashboard's orchestrator dot beat (cluster/relay)."""
    def setUp(self):
        sys.path.insert(0, HERE)
        import watchdog
        self.wd = watchdog
        self.conf = {'ORCH_STATUS_S3_URI': 's3://bkt/status_orchestrator.json'}

    def make(self, **conf):
        return self.wd.Watchdog(dict(self.conf, **conf))

    def test_off_by_default(self):
        w = self.make()
        self.assertFalse(w.start_pulse())
        self.assertIsNone(w.pulse)
        doc = w.status([])
        self.assertNotIn('pulse', doc)
        self.assertNotIn('pulse_url', doc)

    def test_url_without_token_stays_off(self):
        w = self.make(ORCH_PULSE_URL='https://relay.example/')
        self.assertFalse(w.start_pulse())
        self.assertIsNone(w.pulse)

    def test_dry_run_never_pulses(self):
        w = self.wd.Watchdog(dict(self.conf, ORCH_PULSE_URL='https://relay.example/', ORCH_PULSE_TOKEN='t'), dry_run=True)
        self.assertFalse(w.start_pulse(sender=FakeSender()))

    def test_payload_is_small_and_names_the_feed(self):
        w = self.make()
        w.pulse_feed, w.last_check_ts = 'status_orchestrator', 1_800_000_000
        p = w.pulse_payload(now=1_800_000_123.456)
        self.assertEqual((p['kind'], p['v'], p['feed']), ('pulse', 1, 'status_orchestrator'))
        self.assertEqual((p['updated_ts'], p['updated_ms']), (1_800_000_123, 1_800_000_123_456))
        self.assertEqual(p['publish_interval_sec'], 1.0)
        self.assertEqual(p['watchdog'], {'state': 'running', 'last_check_ts': 1_800_000_000,
                                         'started_ts': w.started_ts})
        self.assertLess(len(json.dumps(p)), 400)

    def test_pulses_flow_every_second_and_stop_cleanly(self):
        w = self.make()
        old, self.wd.PULSE_EVERY_SEC = self.wd.PULSE_EVERY_SEC, 0.05     # a fast clock, same code
        try:
            s = FakeSender()
            self.assertTrue(w.start_pulse(sender=s))
            deadline = time.time() + 5
            while len(s.texts) < 3 and time.time() < deadline:
                time.sleep(0.02)
            w.stop_pulse()
        finally:
            self.wd.PULSE_EVERY_SEC = old
        self.assertGreaterEqual(len(s.texts), 3)
        self.assertTrue(s.closed)
        stamps = [json.loads(t)['updated_ms'] for t in s.texts]
        self.assertEqual(stamps, sorted(stamps))
        self.assertEqual(json.loads(s.texts[0])['feed'], 'status_orchestrator')
        n = len(s.texts)
        time.sleep(0.2)
        self.assertEqual(len(s.texts), n, 'no pulse after stop')

    def test_status_advertises_the_relay_and_counters_when_on(self):
        w = self.make()
        s = FakeSender()
        w.start_pulse(sender=s)
        w.pulse_url = 'wss://relay.example/ws'
        s.sent, s.failures = 7, 2
        doc = w.status([])
        w.stop_pulse()
        self.assertEqual(doc['pulse_url'], 'wss://relay.example/ws')
        self.assertEqual(doc['pulse'], {'feed': 'status_orchestrator', 'sent': 7, 'failures': 2})

    def test_a_failing_sender_does_not_kill_the_loop(self):
        w = self.make()
        old, self.wd.PULSE_EVERY_SEC = self.wd.PULSE_EVERY_SEC, 0.05

        class Bad(FakeSender):
            def submit(self, text):
                self.sent += 1
                raise OSError('relay down')
        try:
            s = Bad()
            w.start_pulse(sender=s)
            deadline = time.time() + 5
            while s.sent < 3 and time.time() < deadline:
                time.sleep(0.02)
            alive = w.pulse_thread.is_alive()
            w.stop_pulse()
        finally:
            self.wd.PULSE_EVERY_SEC = old
        self.assertGreaterEqual(s.sent, 3)
        self.assertTrue(alive)

    def test_real_sender_class_is_importable_and_feed_name_is_valid(self):
        """The real PulseSender (standard library) loads from the pipeline folder, and the feed name
        passes the relay's /^[A-Za-z0-9_.-]{1,64}$/."""
        import re
        sys.path.insert(0, self.wd.PIPELINE)
        from watch_status import PulseSender
        self.assertTrue(callable(PulseSender.viewer_url))
        self.assertEqual(PulseSender.viewer_url('https://r.example/x'), 'wss://r.example/x/ws')
        w = self.make(ORCH_STATUS_S3_URI='s3://bkt/odd name!.json')
        w.start_pulse(sender=FakeSender())
        w.stop_pulse()
        self.assertTrue(re.match(r'^[A-Za-z0-9_.-]{1,64}$', w.pulse_feed), w.pulse_feed)


class GuardAlertsTest(unittest.TestCase):
    """One Watchdog object over several rounds: a hold is not a failed start, and its alert comes again for a second incident."""
    def setUp(self):
        sys.path.insert(0, HERE)
        import watchdog
        self.wd = watchdog
        self.state, self.rc, self.warn, self.sent = 'stopped', 3, [], []
        info = dict(provider='aws', status_uri='s3://bkt/status_a1.json', budget=0.0, node_name='a1', wake='off',
                    hourly_usd=None, workers=None, jobs_enabled=False, queue_enabled=False)

        def fake_ops(cluster, script, dry_run=False, timeout=180):
            fake_ops.warnings = list(self.warn) if 'node_start' in script else []
            if script == 'node_state':
                return 0, self.state
            return (self.rc, '') if 'node_start' in script else (0, '')
        fake_ops.warnings = []
        feed = json.dumps(WORKING).encode()
        patches = [mock.patch.object(self.wd, 'ops', fake_ops), mock.patch.object(self.wd, 'cluster_info', lambda c: dict(info)),
                   mock.patch.object(self.wd, 's3_read', lambda uri: ('ok', feed) if 'parked' not in uri else ('missing', None))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.w = self.wd.Watchdog({})
        self.w.notify = lambda title, body, key=None: self.sent.append(key) if key not in self.sent else None

    def test_refusals_are_never_counted_as_failed_starts(self):
        for _ in range(5):
            row = self.w.check('a1', 'restart')
        self.assertEqual(row['note'], 'start refused: a snapshot-inspection volume is attached')
        self.assertEqual(self.w.fails.get('a1', 0), 0)

    def test_the_alert_is_asked_for_every_round_and_the_key_clears_when_the_node_runs(self):
        keys = []
        self.w.notify = lambda title, body, key=None: keys.append(key)
        self.w.check('a1', 'restart')
        self.w.check('a1', 'restart')
        self.assertEqual(keys, [('guard', 'a1'), ('guard', 'a1')])      # dedup is notify's job, on the key
        self.w.alerted.add(('guard', 'a1'))
        self.state = 'running'                                          # a person deleted the volume and started it
        self.w.check('a1', 'restart')
        self.assertNotIn(('guard', 'a1'), self.w.alerted, 'a second incident must be able to alert again')


class CpuTest(unittest.TestCase):
    """This machine's CPU for the dashboard bar's sparkline: read from /proc/stat, sent in the pulse and the file."""
    def setUp(self):
        sys.path.insert(0, HERE)
        import watchdog
        self.wd = watchdog

    def stat(self, text):
        p = os.path.join(tempfile.mkdtemp(), 'stat')
        with open(p, 'w') as f:
            f.write(text)
        self.addCleanup(shutil.rmtree, os.path.dirname(p), True)
        return p

    def test_reads_busy_and_total_from_proc_stat(self):
        # user nice system idle iowait irq softirq steal, then guest (already counted in user, so ignored)
        p = self.stat('cpu  100 10 50 800 40 0 0 0 99 0\ncpu0 1 1 1 1 1 0 0 0 0 0\n')
        self.assertEqual(self.wd.read_cpu_times(p), (160, 1000))        # busy = total - idle - iowait

    def test_no_proc_stat_or_garbage_is_none(self):
        self.assertIsNone(self.wd.read_cpu_times(os.path.join(tempfile.gettempdir(), 'no-such-stat-file')))
        self.assertIsNone(self.wd.read_cpu_times(self.stat('hello world\n')))
        self.assertIsNone(self.wd.read_cpu_times(self.stat('cpu  a b c d e\n')))

    def test_percent_between_readings(self):
        self.assertEqual(self.wd.cpu_pct((10, 100), (30, 200)), 20.0)
        self.assertEqual(self.wd.cpu_pct((10, 100), (110, 200)), 100.0)
        self.assertIsNone(self.wd.cpu_pct(None, (1, 2)))
        self.assertIsNone(self.wd.cpu_pct((5, 5), (5, 5)), 'no time passed: nothing to say')

    def make(self, readings):
        w = self.wd.Watchdog({'ORCH_STATUS_S3_URI': 's3://bkt/status_orchestrator.json'})
        it = iter(readings)
        w.cpu_reader = lambda: next(it)
        return w

    def test_first_reading_is_only_a_baseline(self):
        w = self.make([(0, 0), (10, 100), (60, 200)])
        self.assertIsNone(w.sample_cpu(now=1000.0))
        self.assertEqual(w.cpu_fields(), {})
        self.assertEqual(w.sample_cpu(now=1001.0), 10.0)
        self.assertEqual(w.sample_cpu(now=1002.0), 50.0)
        self.assertEqual(w.cpu_fields(), {'cpu_pct': 50.0})

    def test_status_file_carries_two_minutes_and_the_pulse_only_the_latest(self):
        w = self.make([(0, 0)] + [(5 * i, 100 * i) for i in range(1, 150)])
        for i in range(150):
            w.sample_cpu(now=1000.0 + i)
        doc = w.status([])
        self.assertEqual(len(doc['cpu_hist']), self.wd.CPU_KEEP)
        self.assertEqual(doc['cpu_pct'], 5.0)
        self.assertEqual(doc['cpu_hist_ms'], (1000 + 149) * 1000)    # the last of 150 samples, taken at now=1149
        self.assertEqual(doc['cpu_step_sec'], 1.0)
        w.pulse_feed = 'status_orchestrator'
        p = w.pulse_payload(now=2000.0)
        self.assertEqual(p['cpu_pct'], 5.0)
        self.assertNotIn('cpu_hist', p)
        self.assertLess(len(json.dumps(p)), 400)

    def test_no_cpu_fields_where_there_is_no_proc_stat(self):
        w = self.make([None, None])
        self.assertIsNone(w.sample_cpu())
        self.assertIsNone(w.sample_cpu())
        doc = w.status([])
        self.assertTrue(not any(k.startswith('cpu') for k in doc), doc)

    def test_sampler_thread_runs_and_stops(self):
        w = self.wd.Watchdog({})
        n = {'i': 0}

        def reader():
            n['i'] += 1
            return (n['i'], n['i'] * 10)
        w.cpu_reader = reader
        old, self.wd.CPU_SAMPLE_SEC = self.wd.CPU_SAMPLE_SEC, 0.02
        try:
            self.assertTrue(w.start_cpu())
            deadline = time.time() + 5
            while len(w.cpu_hist) < 3 and time.time() < deadline:
                time.sleep(0.02)
            w.stop_cpu()
        finally:
            self.wd.CPU_SAMPLE_SEC = old
        self.assertGreaterEqual(len(w.cpu_hist), 3)
        self.assertEqual(w.cpu_pct, 10.0)
        seen = n['i']
        time.sleep(0.1)
        self.assertEqual(n['i'], seen, 'no reading after stop')

    def test_sampler_stays_off_without_proc_stat(self):
        w = self.wd.Watchdog({})
        w.cpu_reader = lambda: None
        self.assertFalse(w.start_cpu())
        self.assertIsNone(w.cpu_thread)


class CpuMinutesTest(unittest.TestCase):
    """The CPU minute log (ORCH_CPU_MINUTES): one mean a minute on disk, and Oracle's idle rule applied to it.
    It exists because nothing recorded the micro's CPU over days, so the keep-alive claim had no data behind it."""
    START = 6000                                   # a whole minute (6000 = 100 * 60)

    def setUp(self):
        sys.path.insert(0, HERE)
        import watchdog
        self.wd = watchdog
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, 'sub', 'cpu_minutes.jsonl')

    def make(self, on=True, **conf):
        c = dict(conf)
        if on:
            c.update(ORCH_CPU_MINUTES='1', ORCH_CPU_MINUTES_FILE=self.path)
        w = self.wd.Watchdog(c)
        w.cpu_reader = lambda: None
        w.rule = dict(self.wd.IDLE_RULE_DEFAULT)
        return w

    def drive(self, w, start, busy_per_sec):
        """Feed one reading a second from `start` (the first is only a baseline), 100 jiffies a second in all."""
        readings, busy = [], 0
        for i, b in enumerate([0] + list(busy_per_sec)):
            busy += b
            readings.append((busy, 100 * i))
        it = iter(readings)
        w.cpu_reader = lambda: next(it)
        for i in range(len(readings)):
            w.sample_cpu(now=float(start - 1 + i))

    def lines(self):
        with open(self.path, encoding='utf-8') as f:
            return [json.loads(x) for x in f if x.strip()]

    def test_off_by_default_writes_nothing_and_adds_no_field(self):
        w = self.make(on=False)
        self.assertFalse(w.open_cpu_log())
        self.drive(w, self.START, [50] * 200)
        self.assertFalse(os.path.exists(os.path.dirname(self.path)))
        self.assertNotIn('cpu_minutes', w.status([]))
        for v in ('', '0', 'off', 'no'):
            self.assertFalse(self.make(on=False, ORCH_CPU_MINUTES=v).open_cpu_log(), v)

    def test_a_finished_minute_is_the_mean_of_its_seconds_and_goes_to_the_file(self):
        w = self.make()
        self.assertTrue(w.open_cpu_log(now=self.START))
        # minute 6000: 30 s at 10% then 30 s at 90% = 50%. Minute 6060: all at 20%. Minute 6120 is left open.
        self.drive(w, self.START, [10] * 30 + [90] * 30 + [20] * 60 + [5] * 10)
        self.assertEqual(self.lines(), [{'ts': 6000, 'pct': 50.0, 'n': 60}, {'ts': 6060, 'pct': 20.0, 'n': 60}])
        doc = w.cpu_fields(full=True, now=self.START + 200)['cpu_minutes']
        self.assertEqual((doc['minutes'], doc['written'], doc['errors'], doc['loaded']), (2, 2, 0, 0))
        self.assertIn('cpu_minutes', w.status([]), 'the status file carries it')

    def test_a_partial_minute_is_not_recorded(self):
        w = self.make()
        w.open_cpu_log(now=self.START)
        # Starts 20 s into the minute (a restart): only 40 readings that minute, under the 45 needed.
        self.drive(w, self.START + 20, [90] * 40 + [10] * 70)
        self.assertEqual([x['ts'] for x in self.lines()], [6060])

    def test_the_summary_is_what_oracles_rule_sees(self):
        w = self.make()
        w.open_cpu_log(now=self.START)
        # Ten whole minutes at 1% and two at 60%: 2 of 12 minutes are at or over 20%.
        busy = [1] * 600 + [60] * 120 + [1]
        self.drive(w, self.START, busy)
        doc = w.cpu_fields(full=True, now=self.START + 800)['cpu_minutes']
        self.assertEqual((doc['minutes'], doc['minutes_over'], doc['since_ts'], doc['last_ts']), (12, 2, 6000, 6660))
        self.assertEqual((doc['median'], doc['pct'], doc['verdict']), (1.0, 60.0, 'above'))
        self.assertEqual(doc['rule_cpu_pct'], 20.0)
        self.assertEqual(doc['minutes_expected'], 7 * 1440)
        self.assertLess(doc['coverage'], 0.01)

    def test_quiet_minutes_give_a_below_verdict(self):
        w = self.make()
        w.open_cpu_log(now=self.START)
        self.drive(w, self.START, [3] * 400)
        doc = w.cpu_fields(full=True, now=self.START + 400)['cpu_minutes']
        self.assertEqual((doc['pct'], doc['minutes_over'], doc['verdict']), (3.0, 0, 'below'))

    def test_the_summary_agrees_with_the_keep_alive(self):
        import keepalive
        rule = {'cpu_pct': 20.0, 'percentile': 95.0, 'days': 1.0}
        vals = [float((i * 7) % 41) for i in range(1440)]
        mins = [(i * 60, v) for i, v in enumerate(vals)]
        got = self.wd.summarize_minutes(mins, 1440 * 60, rule)
        want = keepalive.judge(vals, 24, rule, 1)
        self.assertEqual((got['pct'], got['median'], got['minutes_over'], got['need_share']),
                         (want['pct'], want['median'], want['minutes_over'], want['need_share']))

    def test_old_minutes_fall_out_of_the_window(self):
        rule = {'cpu_pct': 20.0, 'percentile': 95.0, 'days': 1.0}
        now = 10 * 86400
        got = self.wd.summarize_minutes([(now - 2 * 86400, 99.0), (now - 100, 1.0)], now, rule)
        self.assertEqual((got['minutes'], got['pct'], got['verdict']), (1, 1.0, 'below'))
        self.assertEqual(self.wd.summarize_minutes([], now, rule)['minutes'], 0)

    def test_a_restart_reads_the_file_back_and_drops_old_repeated_and_broken_lines(self):
        os.makedirs(os.path.dirname(self.path))
        now = 20 * 86400
        with open(self.path, 'w') as f:
            f.write(json.dumps({'ts': now - 30 * 86400, 'pct': 50.0}) + '\n')      # older than window + slack
            f.write(json.dumps({'ts': now - 600, 'pct': 7.0}) + '\n')
            f.write(json.dumps({'ts': now - 600, 'pct': 99.0}) + '\n')             # a repeated minute: first kept
            f.write('not json\n{"ts": 1}\n{"ts": 5, "pct": 500}\n')
            f.write(json.dumps({'ts': now - 540, 'pct': 9.0}) + '\n')
        w = self.make()
        self.assertTrue(w.open_cpu_log(now=now))
        self.assertEqual(list(w.cpu_minutes), [(now - 600, 7.0), (now - 540, 9.0)])
        self.assertEqual(w.cpu_log_loaded, 2)
        self.assertEqual([(x['ts'], x['pct']) for x in self.lines()], [(now - 600, 7.0), (now - 540, 9.0)])

    def test_a_minute_already_in_the_file_is_not_written_twice(self):
        w = self.make()
        w.open_cpu_log(now=self.START)
        self.drive(w, self.START, [10] * 70)
        w2 = self.make()
        w2.open_cpu_log(now=self.START + 100)
        self.drive(w2, self.START, [10] * 70)                    # the same minute again, after a restart
        self.assertEqual([x['ts'] for x in self.lines()], [6000])

    def test_the_file_is_trimmed_once_it_is_a_day_longer_than_what_is_kept(self):
        w = self.make()
        w.open_cpu_log(now=self.START)
        w.cpu_log_lines = 1440 + 2                               # pretend a long run has filled it
        self.drive(w, self.START, [10] * 70)
        self.assertEqual(w.cpu_log_lines, 1)
        self.assertEqual([x['ts'] for x in self.lines()], [6000])

    def test_a_file_that_cannot_be_written_is_counted_and_never_stops_sampling(self):
        w = self.make()
        w.open_cpu_log(now=self.START)
        w.cpu_log = os.path.join(self.dir, 'missing-dir', 'x.jsonl')
        self.drive(w, self.START, [10] * 130)
        self.assertEqual(w.cpu_log_errors, 2)
        self.assertEqual(w.cpu_log_written, 0)
        self.assertEqual(len(w.cpu_minutes), 2, 'the minutes are still kept in memory for the status file')

    def test_a_file_that_cannot_be_opened_leaves_recording_off(self):
        blocker = os.path.join(self.dir, 'sub')
        with open(blocker, 'w') as f:
            f.write('a file where the folder should be')
        w = self.make()
        self.assertFalse(w.open_cpu_log(now=self.START))
        self.assertIsNone(w.cpu_log)

    def test_the_rule_comes_from_the_fleet_list_with_a_fallback(self):
        import keepalive
        self.assertEqual(self.wd.idle_rule(), keepalive.load_rule())
        self.assertEqual(self.wd.idle_rule(os.path.join(self.dir, 'none.json')), self.wd.IDLE_RULE_DEFAULT)
        bad = os.path.join(self.dir, 'bad.json')
        with open(bad, 'w') as f:
            json.dump({'oracle': {'free_allowance': {'idle_rule': {'cpu_pct': 200, 'percentile': 95, 'days': 7}}}}, f)
        self.assertEqual(self.wd.idle_rule(bad), self.wd.IDLE_RULE_DEFAULT)


class CpuTrendTest(unittest.TestCase):
    """The micro's idle margin: one 95th percentile per UTC day for the dashboard's bars, a risk level from the
    last 24 h, and (ORCH_CPU_WARN) one alert per level."""
    NOW = 20 * 86400                                  # a UTC midnight

    def setUp(self):
        sys.path.insert(0, HERE)
        import watchdog
        self.wd = watchdog
        self.rule = dict(watchdog.IDLE_RULE_DEFAULT)
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)

    def minutes(self, count, value_of):
        """`count` whole minutes ending just before NOW, oldest first; value_of(i) with i = minutes before NOW."""
        return [(self.NOW - 60 * i, value_of(i)) for i in range(count, 0, -1)]

    def week(self, last_day, older):
        return self.minutes(7 * 1440, lambda i: last_day(i) if i <= 1440 else older(i))

    def summary(self, mins):
        return self.wd.summarize_minutes(mins, self.NOW, self.rule)

    def test_one_percentile_per_utc_day_newest_last_and_short_days_left_out(self):
        day = lambda ts: time.strftime('%Y-%m-%d', time.gmtime(ts))
        d3, d2, d1 = self.NOW - 3 * 86400, self.NOW - 2 * 86400, self.NOW - 86400
        mins = [(d3 + 60 * i, 5.0) for i in range(1440)]                              # a whole day at 5%
        mins += [(d2 + 60 * i, 50.0 if i % 2 else 1.0) for i in range(1440)]          # half the minutes busy
        mins += [(d1 + 60 * i, 9.0) for i in range(30)]                               # 30 minutes only: left out
        mins += [(self.NOW + 60 * i, 33.0) for i in range(100)]                       # today, partial but over 60
        daily = self.wd.daily_percentiles(mins, self.rule)
        self.assertEqual([(d['day'], d['minutes'], d['pct']) for d in daily],
                         [(day(d3), 1440, 5.0), (day(d2), 1440, 50.0), (day(self.NOW), 100, 33.0)])

    def test_each_day_carries_its_share_and_the_ratio_that_colours_its_bar(self):
        # 1440 minutes with every 5th at 50%: 20% of the minutes are over, and the rule needs 5.0% (73 of 1440).
        mins = [(self.NOW + 60 * i, 50.0 if i % 5 == 0 else 1.0) for i in range(1440)]
        day, = self.wd.daily_percentiles(mins, self.rule)
        self.assertEqual(day['share_over'], 0.2)
        self.assertEqual(day['ratio'], round(0.2 / (73 / 1440), 2))
        self.assertAlmostEqual(day['ratio'], 3.95, places=2)
        quiet = self.wd.daily_percentiles([(self.NOW + 60 * i, 1.0) for i in range(1440)], self.rule)[0]
        self.assertEqual((quiet['share_over'], quiet['ratio']), (0.0, 0.0), 'a day that is never busy is a 0, not an error')

    def test_the_status_ratio_agrees_with_the_summary_need_share(self):
        mins = self.week(lambda i: 50.0 if i % 3 == 0 else 1.0, lambda i: 50.0 if i % 3 == 0 else 1.0)
        doc = self.summary(mins)
        full = [d for d in doc['daily'] if d['minutes'] == 1440]
        self.assertTrue(full)
        for d in full:
            self.assertAlmostEqual(d['ratio'], d['share_over'] / doc['last24']['need_share'], places=1)

    def test_at_most_seven_days(self):
        mins = [(self.NOW - 10 * 86400 + 60 * i, 25.0) for i in range(10 * 1440)]
        daily = self.wd.daily_percentiles(mins, self.rule)
        self.assertEqual(len(daily), 7)
        self.assertEqual(daily[-1]['minutes'], 1440)

    def test_status_carries_daily_last24_and_risk_only_when_there_is_data(self):
        self.assertNotIn('daily', self.summary([]))
        doc = self.summary(self.week(lambda i: 50.0 if i % 3 == 0 else 1.0, lambda i: 50.0 if i % 3 == 0 else 1.0))
        self.assertEqual(len(doc['daily']), 7)
        self.assertEqual(doc['last24']['minutes'], 1440)
        self.assertEqual(doc['risk'], 'ok')

    def test_each_risk_level(self):
        third = lambda i: 50.0 if i % 3 == 0 else 1.0                   # a third of the minutes over the line
        twelfth = lambda i: 50.0 if i % 12 == 0 else 1.0                # 8%: passes, but under 3x the 5% needed
        fiftieth = lambda i: 50.0 if i % 50 == 0 else 1.0               # 2%: the day alone would fail
        quiet = lambda i: 1.0
        self.assertEqual(self.summary(self.week(third, third))['risk'], 'ok')
        self.assertEqual(self.summary(self.week(twelfth, third))['risk'], 'watch')
        low = self.summary(self.week(fiftieth, third))
        self.assertEqual((low['verdict'], low['risk']), ('above', 'low'))
        idle = self.summary(self.week(quiet, quiet))
        self.assertEqual((idle['verdict'], idle['risk']), ('below', 'idle'))

    def test_no_level_is_given_for_a_day_that_is_too_little_recorded(self):
        doc = self.summary(self.minutes(100, lambda i: 1.0))
        self.assertNotIn('risk', doc)
        self.assertEqual(doc['last24']['minutes'], 100)
        thin = self.summary(self.minutes(1440 - 200, lambda i: 1.0))         # under 90% of the day
        self.assertNotIn('risk', thin)

    def test_a_young_log_cannot_say_idle_but_a_quiet_day_is_low(self):
        doc = self.summary(self.minutes(2 * 1440, lambda i: 1.0))            # 2 of 7 days: coverage far under 0.9
        self.assertEqual((doc['verdict'], doc['risk']), ('below', 'low'))

    def watchdog(self, warn=True, topic='t'):
        conf = {'ORCH_CPU_MINUTES': '1', 'ORCH_CPU_MINUTES_FILE': os.path.join(self.dir, 'm.jsonl')}
        if warn:
            conf['ORCH_CPU_WARN'] = '1'
        if topic:
            conf['NTFY_TOPIC'] = topic
        w = self.wd.Watchdog(conf)
        w.rule = dict(self.rule)
        w.open_cpu_log(now=self.NOW)
        return w

    def set_minutes(self, w, mins):
        with w.cpu_lock:
            w.cpu_minutes = self.wd.collections.deque(mins)
            w.cpu_summary = None

    def test_warning_is_off_by_default(self):
        w = self.watchdog(warn=False)
        self.set_minutes(w, self.week(lambda i: 1.0, lambda i: 1.0))
        with mock.patch.object(self.wd.urllib.request, 'urlopen') as sent:
            self.assertIsNone(w.check_cpu_risk(now=self.NOW))
        sent.assert_not_called()
        self.assertEqual(w.alerts, [])
        self.assertIn('risk', w.cpu_fields(full=True, now=self.NOW)['cpu_minutes'], 'the field still shows')

    def test_one_alert_per_level_until_it_clears(self):
        third = lambda i: 50.0 if i % 3 == 0 else 1.0
        twelfth = lambda i: 50.0 if i % 12 == 0 else 1.0
        fiftieth = lambda i: 50.0 if i % 50 == 0 else 1.0
        w = self.watchdog()
        with mock.patch.object(self.wd.urllib.request, 'urlopen') as sent:
            self.set_minutes(w, self.week(third, third))
            self.assertEqual(w.check_cpu_risk(now=self.NOW), 'ok')
            self.assertEqual(sent.call_count, 0)
            self.set_minutes(w, self.week(twelfth, third))
            self.assertEqual(w.check_cpu_risk(now=self.NOW), 'watch')
            self.assertEqual(w.check_cpu_risk(now=self.NOW), 'watch')
            self.assertEqual(sent.call_count, 1, 'sent once however many rounds it lasts')
            self.assertEqual(len(w.alerts), 2, 'but it stays on the bar every round')
            self.set_minutes(w, self.week(fiftieth, third))
            self.assertEqual(w.check_cpu_risk(now=self.NOW), 'low')
            self.assertEqual(sent.call_count, 2)
            self.set_minutes(w, self.week(third, third))                 # recovered
            self.assertEqual(w.check_cpu_risk(now=self.NOW), 'ok')
            self.assertFalse([k for k in w.alerted if k[0] == 'cpu-risk'])
            self.set_minutes(w, self.week(twelfth, third))               # worse again: sent again
            w.check_cpu_risk(now=self.NOW)
            self.assertEqual(sent.call_count, 3)
        body = sent.call_args[0][0].data.decode()
        self.assertIn('close to Oracle', body)
        self.assertNotRegex(body, r'ocid1|s3://|ntfy\.sh')

    def test_too_little_recorded_sends_nothing(self):
        w = self.watchdog()
        self.set_minutes(w, self.minutes(100, lambda i: 1.0))
        with mock.patch.object(self.wd.urllib.request, 'urlopen') as sent:
            self.assertIsNone(w.check_cpu_risk(now=self.NOW))
        sent.assert_not_called()

    def test_idle_alert_names_the_window(self):
        w = self.watchdog(topic='')
        self.set_minutes(w, self.week(lambda i: 1.0, lambda i: 1.0))
        self.assertEqual(w.check_cpu_risk(now=self.NOW), 'idle')
        self.assertIn('Oracle may stop the free machine', w.alerts[-1])
        self.assertTrue(w.alerts[-1].startswith('Orchestrator: free micro CPU idle'))

    def test_a_failure_in_the_check_does_not_stop_the_round(self):
        w = self.watchdog()
        w.clusters = []
        with mock.patch.object(w, 'check_cpu_risk', side_effect=RuntimeError('boom')):
            self.assertEqual(w.round(), [])


class PublishTest(unittest.TestCase):
    """The status file goes up again every ORCH_PUBLISH_SEC inside a round, so its time and CPU stay fresh."""
    def setUp(self):
        sys.path.insert(0, HERE)
        import watchdog
        from unittest import mock
        self.wd, self.mock = watchdog, mock

    def drive(self, conf, sleeps_allowed, fail_on=()):
        """Run the real loop on a fake clock: sleeping moves the clock, and the sleep after sleeps_allowed stops it."""
        w = self.wd.Watchdog(dict({'ORCH_CHECK_SEC': '120'}, **conf))
        now, slept, docs, rounds = [1000.0], [], [], []

        def sleep(sec):
            if len(slept) >= sleeps_allowed:
                raise KeyboardInterrupt
            slept.append(sec)
            now[0] += sec

        def round_():
            w.last_check_ts = int(now[0])
            rounds.append(now[0])
            return []

        def publish(doc):
            docs.append(doc)
            if len(docs) in fail_on:
                raise OSError('upload failed')
        w.round, w.publish = round_, publish
        w.start_cpu = w.start_pulse = lambda *a, **k: False
        with self.mock.patch.object(self.wd.time, 'time', lambda: now[0]), \
                self.mock.patch.object(self.wd.time, 'sleep', sleep):
            w.run()
        return w, slept, docs, rounds

    def test_default_uploads_every_30_seconds_inside_a_120_second_round(self):
        w, slept, docs, rounds = self.drive({}, sleeps_allowed=5)
        self.assertEqual(slept, [30] * 5)
        self.assertEqual(rounds, [1000.0, 1120.0])      # the checks themselves still run every 120 s
        running = [d for d in docs if d['watchdog']['state'] == 'running']
        self.assertEqual([d['updated_ts'] for d in running], [1000, 1030, 1060, 1090, 1120, 1150])
        self.assertEqual([d['watchdog']['last_check_ts'] for d in running], [1000] * 4 + [1120] * 2)      # honest: no check was claimed in between
        self.assertEqual(docs[-1]['watchdog']['state'], 'stopped')

    def test_off_means_one_upload_per_round_as_before(self):
        for value in ('0', '-5', '120', '500'):
            with self.subTest(value):
                w, slept, docs, rounds = self.drive({'ORCH_PUBLISH_SEC': value}, sleeps_allowed=2)
                self.assertEqual(slept, [120, 120])
                self.assertEqual([d['updated_ts'] for d in docs if d['watchdog']['state'] == 'running'], [1000, 1120, 1240])
                self.assertNotIn('publish_every_sec', docs[0])

    def test_the_setting_is_read_with_a_floor_and_a_fallback(self):
        f = self.wd.publish_every
        self.assertEqual([f(v, 120) for v in (None, '', '45', '3', 'abc', '0')], [30, 30, 45, 10, 30, 0])
        self.assertEqual(f('30', 30), 0)        # a round no longer than the step: nothing to fill in

    def test_a_failed_upload_is_logged_and_the_loop_goes_on(self):
        w, slept, docs, rounds = self.drive({}, sleeps_allowed=5, fail_on=(2,))
        self.assertEqual(slept, [30] * 5)
        self.assertEqual(len(rounds), 2)
        self.assertEqual(w.republished, 3)      # four in-round uploads were tried, one failed

    def test_the_file_says_how_often_it_is_refreshed(self):
        w, slept, docs, rounds = self.drive({}, sleeps_allowed=2)
        self.assertEqual((docs[0]['publish_every_sec'], docs[0]['republished']), (30, 0))
        self.assertEqual(docs[2]['republished'], 1)      # uploads made before this one


class LiveBudgetTest(unittest.TestCase):
    """A live PISOT_BUDGET_USD replaces the cluster file's budget (docs/LIVE_SETTINGS.md)."""
    def setUp(self):
        sys.path.insert(0, HERE)
        import watchdog
        self.wd = watchdog
        self.logged = []
        p = mock.patch.object(self.wd, 'log', self.logged.append)
        p.start()
        self.addCleanup(p.stop)

    def make(self, settings=None, broken=False, uri='s3://b/queue/jobs'):
        class Store:
            def live_read(self, name):
                if broken:
                    raise OSError('bucket unreachable')
                doc = {'v': 1, 'settings': {'PISOT_BUDGET_USD': settings}}
                return (doc if settings is not None and name == 'node-a1' else None), 'tag'
        w = self.wd.Watchdog({'ORCH_JOBS_URI': uri})
        w.job_store = Store()
        return w

    def budget(self, w, **info):
        return w.live_budget('a1', dict({'budget': 8.0, 'node_name': 'a1'}, **info))['budget']

    def test_the_live_value_is_used_and_nothing_else_changes_it(self):
        self.assertEqual(self.budget(self.make(90)), 90.0)
        self.assertEqual(self.budget(self.make()), 8.0)
        self.assertEqual(self.budget(self.make(90), live_off=True), 8.0)
        self.assertEqual(self.budget(self.make(90), budget=0.0), 0.0)
        self.assertEqual(self.budget(self.make(90, uri='')), 8.0)
        self.assertEqual(self.logged, [])

    def test_an_unreachable_bucket_keeps_the_cluster_files_and_is_logged_once(self):
        w = self.make(broken=True)
        self.assertEqual((self.budget(w), self.budget(w)), (8.0, 8.0))
        self.assertEqual(len(self.logged), 1)
        self.assertIn("using the cluster file's $8", self.logged[0])


class FleetStatusTest(unittest.TestCase):
    """PR 1 (FULL-ORCHESTRATION): secret-free status_fleet.json, off by default."""

    def setUp(self):
        sys.path.insert(0, HERE)
        import watchdog
        self.wd = watchdog
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)

    def make(self, **conf):
        c = {
            'ORCH_STATUS_S3_URI': 's3://bkt/status_orchestrator.json',
            'ORCH_FLEET_FILE': os.path.join(self.dir, 'status_fleet.json'),
            'ORCH_HOST': 'oci-free-micro',
        }
        c.update(conf)
        return self.wd.Watchdog(c, dry_run=True)

    def test_off_by_default_writes_nothing(self):
        w = self.make()
        self.assertFalse(w.publish_fleet)
        w.publish_extras([{'name': 'aws-east1', 'provider': 'aws', 'state': 'running'}])
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'status_fleet.json')))

    def test_schema_fallbacks_cpu_and_availability(self):
        w = self.make(ORCH_PUBLISH_FLEET='1')
        w.cpu_pct = 12.3
        w.last_check_ts = 1000
        w.last_fleet_meta = {
            'oci-s3-ad1': {
                'node_name': 'oci-s3-ad1', 'provider': 'oci', 'wake': 'auto',
                'budget': 8.0, 'hourly_usd': 0.13, 'workers': 6,
                'jobs_enabled': True, 'queue_enabled': True, 'hold_by': None,
            },
            'aws-east2': {
                'node_name': 'aws-east2', 'provider': 'aws', 'wake': 'auto',
                'budget': 8.0, 'hourly_usd': 0.39, 'workers': 32,
                'jobs_enabled': True, 'queue_enabled': False, 'hold_by': 'person',
            },
            'aws-east1': {
                'node_name': 'aws-east1', 'provider': 'aws', 'wake': 'off',
                'budget': 8.0, 'hourly_usd': 0.39, 'workers': 16,
                'jobs_enabled': True, 'queue_enabled': False, 'hold_by': None,
            },
        }
        w.last_feeds = {
            'oci-s3-ad1': {'vcpus': 6, 'cpu_pct': 0.0, 'updated_ts': 900, 'disk': {'free_gb': 40, 'total_gb': 50}},
            'aws-east1': {'vcpus': 16, 'cpu_pct': 87.6, 'updated_ts': 1020},
        }
        w.last_reports = {
            'aws-east1': {'ts': 1010, 'disk_free_gb': 65, 'disk_total_gb': 100, 'job': 'bench-1', 'idle_poweroff': True},
        }
        rows = [
            {'name': 'oci-s3-ad1', 'mode': 'restart', 'provider': 'oci', 'state': 'stopped', 'spend_usd': 1.5},
            {'name': 'aws-east2', 'mode': 'watch', 'provider': 'aws', 'state': 'stopped', 'spend_usd': 1.25, 'hold': 'stop.sh'},
            {'name': 'aws-east1', 'mode': 'watch', 'provider': 'aws', 'state': 'running', 'spend_usd': 2.0},
        ]
        import example_nodes
        with example_nodes.only(self.wd.node_facts):        # whether a node is spot comes from its cluster file
            doc = w.fleet_status(rows, now=1030)
        self.assertEqual(doc['v'], 1)
        self.assertEqual(doc['age_sec'], 30)
        self.assertEqual(doc['stale_after_sec'], 300)
        self.assertEqual(doc['cpu_pct'], 12.3)
        self.assertFalse(doc['includes_local'])
        self.assertIn('notes', doc)
        by_name = {n['name']: n for n in doc['nodes']}
        self.assertEqual(by_name['oci-s3-ad1']['availability'], 'STOPPED_WAKEABLE')
        self.assertEqual(by_name['oci-s3-ad1']['disk_source'], 'status_feed')
        self.assertEqual(by_name['oci-s3-ad1']['remaining_usd'], 6.5)
        self.assertEqual(by_name['aws-east2']['availability'], 'PARKED')
        self.assertEqual(by_name['aws-east2']['hold_by'], 'person')
        self.assertEqual(by_name['aws-east1']['availability'], 'RUNNING_BUSY')
        self.assertEqual(by_name['aws-east1']['cpu_pct'], 87.6)
        self.assertEqual(by_name['aws-east1']['disk_source'], 'job_report')
        self.assertEqual(by_name['aws-east1']['disk_free_gb'], 65)
        self.assertEqual(by_name['aws-east1']['job'], 'bench-1')
        self.assertEqual(by_name['aws-east1']['report_age_sec'], 20)
        self.assertIs(by_name['aws-east1']['spot'], True)
        self.assertIs(by_name['aws-east1']['takes_jobs'], True)
        self.assertIsNone(self.wd.has_private_leak(json.dumps(doc)))

    def test_leak_guard_blocks_upload(self):
        w = self.make(ORCH_PUBLISH_FLEET='1')
        bad = {'nodes': [{'note': 's3://secret-bucket/queue/x'}]}
        ok = w.publish_file(bad, 's3://bkt/status_fleet.json',
                            os.path.join(self.dir, 'blocked.json'), label='status_fleet', check_leak=True)
        self.assertFalse(ok)
        self.assertEqual(w.leak_blocks, 1)
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'blocked.json')))

    def test_compute_availability_edge_cases(self):
        ca = self.wd.compute_availability
        self.assertEqual(ca('running', report_age_sec=901), 'RUNNING_SILENT')
        self.assertEqual(ca('running', report_age_sec=60), 'RUNNING_IDLE')
        self.assertEqual(ca('stopped', hold='powered itself off: out of work', hold_by='node', wake='auto'), 'STOPPED_WAKEABLE')
        self.assertEqual(ca('stopped', hold='powered itself off: budget cap', hold_by='node', wake='auto'), 'PARKED')
        self.assertEqual(ca('stopped', budget_usd=10.0, spend_usd=9.5, wake='auto'), 'BUDGET_CAP')
        self.assertEqual(ca('stopped', wake='off'), 'STOPPED_MANUAL')
        self.assertEqual(ca('pending'), 'PENDING')
        self.assertEqual(ca('stopping'), 'STOPPING')


class FlexFleetTest(unittest.TestCase):
    """DRAWBRIDGE step 4: status_fleet.json carries the flex fields (Interface D), read from status_flex_<cluster>.json.
    Fixed nodes are unchanged; an unreadable file only leaves the fields out."""

    NOW = 1798700100

    def setUp(self):
        sys.path.insert(0, HERE)
        import watchdog
        self.wd = watchdog
        self.reads = []
        self.files = {}          # uri -> ('ok', bytes) | ('missing', None) | ('error', 'why')

        def fake_read(uri):
            self.reads.append(uri)
            return self.files.get(uri, ('missing', None))
        p = mock.patch.object(self.wd, 's3_read', fake_read)
        p.start()
        self.addCleanup(p.stop)
        self.state = 'none'
        self.info = {'provider': 'oci', 'status_uri': 's3://bkt/status_oci_flex_1.json', 'budget': 30.0,
                     'node_name': 'oci-flex-1', 'wake': 'auto', 'hourly_usd': 0.7, 'workers': 32,
                     'jobs_enabled': True, 'queue_enabled': True, 'node_shape': 'flex'}

        def fake_ops(cluster, script, dry_run=False, timeout=180):
            fake_ops.warnings = []
            return (0, self.state) if script == 'node_state' else (0, '')
        fake_ops.warnings = []
        for target, repl in (('ops', fake_ops), ('cluster_info', lambda c: dict(self.info))):
            q = mock.patch.object(self.wd, target, repl)
            q.start()
            self.addCleanup(q.stop)
        self.w = self.wd.Watchdog({'ORCH_STATUS_S3_URI': 's3://bkt/status_orchestrator.json'}, dry_run=True)
        self.w.notify = lambda *a, **k: None

    def flex_doc(self, state='searching', **kw):
        doc = {'v': 1, 'cluster': 'oci-flex-1', 'state': state, 'updated_ts': self.NOW - 30, 'shape': None, 'vcpus': None,
               'memory_gb': None, 'market': 'preemptible', 'hourly_usd': None, 'attempts': [
                   {'ts': self.NOW - 60, 'shape': 'VM.Standard.E4.Flex', 'vcpus': 64, 'memory_gb': 64, 'ad': 1,
                    'hourly_usd': 0.448, 'outcome': 'no_capacity'}]}
        doc.update(kw)
        return doc

    def put(self, doc, cluster='oci-flex-1'):
        self.files[f's3://bkt/status_flex_{cluster}.json'] = ('ok', json.dumps(doc).encode())

    def node(self, state=None, hold=None):
        row = self.w.check('oci-flex-1', 'watch')
        if state:
            row['state'] = state
        if hold:
            row['hold'] = hold
        doc = self.w.fleet_status([row], now=self.NOW)
        return doc['nodes'][0]

    def test_each_flex_state(self):
        got = {}
        self.state = 'none'
        for fstate in ('searching', 'no_capacity', 'account_limit', 'released', 'error'):
            self.put(self.flex_doc(fstate))
            got[fstate] = self.node()['flex_state']
        self.assertEqual(got, {'searching': 'searching', 'no_capacity': 'no_capacity', 'account_limit': 'account_limit', 'released': 'off', 'error': 'off'})
        # a try refused for the account limit is kept, with its words left to the page
        doc = self.flex_doc('searching')
        doc['attempts'] = [dict(doc['attempts'][0], outcome='account_limit')]
        self.assertEqual(self.wd.clean_flex(doc)['attempts'][0]['outcome'], 'account_limit')
        # created while the cloud has nothing, and nobody parked it: the machine was taken back
        self.put(self.flex_doc('created', shape='VM.Standard.E4.Flex', vcpus=32, memory_gb=64, hourly_usd=0.248))
        self.assertEqual(self.node()['flex_state'], 'reclaimed')
        self.assertEqual(self.node(state='terminated')['flex_state'], 'reclaimed')
        self.assertEqual(self.node(hold='released by person')['flex_state'], 'off', 'parked on purpose is not reclaimed')
        # the cloud says it runs
        self.state = 'running'
        n = self.node()
        self.assertEqual((n['flex_state'], n['node_shape']), ('running', 'flex'))
        self.assertEqual((n['shape'], n['memory_gb'], n['market'], n['hourly_usd'], n['vcpus']),
                         ('VM.Standard.E4.Flex', 64.0, 'preemptible', 0.248, 32), 'the machine that exists, not the file default')

    def test_cloud_unknown_never_means_reclaimed(self):
        self.state = 'unknown'
        self.put(self.flex_doc('created', shape='VM.Standard.E4.Flex', vcpus=32, memory_gb=64, hourly_usd=0.248))
        n = self.node()
        self.assertNotIn('flex_state', n)
        self.assertEqual(n['node_shape'], 'flex')

    def test_missing_file_means_off_and_unreadable_leaves_fields_out(self):
        self.assertEqual(self.node()['flex_state'], 'off')          # no file yet and no machine
        self.assertNotIn('flex_attempts', self.node())
        self.files['s3://bkt/status_flex_oci-flex-1.json'] = ('error', 'AccessDenied')
        n = self.node()
        self.assertEqual(n['node_shape'], 'flex')
        for key in ('flex_state', 'flex_ts', 'flex_attempts', 'shape', 'memory_gb', 'market'):
            self.assertNotIn(key, n, key)
        self.files['s3://bkt/status_flex_oci-flex-1.json'] = ('ok', b'{not json')
        self.assertNotIn('flex_state', self.node())
        self.files['s3://bkt/status_flex_oci-flex-1.json'] = ('ok', json.dumps({'v': 2, 'state': 'created'}).encode())
        self.assertNotIn('flex_state', self.node(), 'a file of another version is not guessed at')
        self.state = 'running'
        self.assertEqual(self.node()['flex_state'], 'running', 'the cloud still answers when the file does not')

    def test_only_the_last_five_tries_and_only_plain_fields(self):
        tries = [{'ts': self.NOW - 600 + i, 'shape': 'VM.Standard.E4.Flex', 'vcpus': 32, 'memory_gb': 64, 'ad': 1 + i % 3,
                  'hourly_usd': 0.25, 'outcome': 'no_capacity', 'ocid': 'ocid1.instance.oc1..secret', 'domain': 'AbCd:US-ASHBURN-AD-1'}
                 for i in range(9)]
        tries.append({'ts': 5, 'shape': 'not a shape!', 'vcpus': -4, 'memory_gb': 'lots', 'ad': 'x', 'hourly_usd': None, 'outcome': 'weird'})
        self.put(self.flex_doc(attempts=tries, tenancy='ocid1.tenancy.oc1..zzz'))
        n = self.node()
        self.assertEqual(len(n['flex_attempts']), 5)
        self.assertEqual(n['flex_attempts'][-1]['ts'], self.NOW - 600 + 8, 'a try with an unknown outcome is dropped, the newest stay')
        self.assertIsNone(self.wd.has_private_leak(json.dumps(n)))
        self.assertNotIn('ocid', json.dumps(n))
        self.assertNotIn('AbCd', json.dumps(n))

    def test_fixed_nodes_add_nothing_and_make_no_extra_read(self):
        self.info = dict(self.info, node_shape='fixed', provider='aws', status_uri='s3://bkt/status_aws_east1.json')
        row = self.w.check('oci-flex-1', 'watch')
        self.assertEqual([u for u in self.reads if '/status_flex_' in u], [], 'no flex read for a fixed node')
        doc = self.w.fleet_status([row], now=self.NOW)
        node = doc['nodes'][0]
        for key in ('node_shape', 'shape', 'memory_gb', 'market', 'flex_state', 'flex_ts', 'flex_attempts'):
            self.assertNotIn(key, node, key)
        # a cluster_info without the new field (older stubs) behaves as fixed
        self.info.pop('node_shape')
        self.w.check('oci-flex-1', 'watch')
        self.assertEqual([u for u in self.reads if '/status_flex_' in u], [])

    def test_six_flex_nodes(self):
        rows = []
        for i in range(1, 7):
            name = f'oci-flex-{i}'
            self.w.last_fleet_meta[name] = dict(self.info, node_name=name)
            self.put(self.flex_doc('searching' if i % 2 else 'no_capacity'), cluster=name)
            self.w.last_flex[name] = self.wd.clean_flex(self.flex_doc('searching' if i % 2 else 'no_capacity'))
            rows.append({'name': name, 'mode': 'watch', 'provider': 'oci', 'state': 'none'})
        doc = self.w.fleet_status(rows, now=self.NOW)
        self.assertEqual(sorted(n['flex_state'] for n in doc['nodes']), ['no_capacity'] * 3 + ['searching'] * 3)

    def test_the_flex_file_is_read_from_the_folder_of_the_nodes_feed(self):
        self.info['status_uri'] = 's3://bkt/some/dir/status_oci_flex_1.json'
        self.w.check('oci-flex-1', 'watch')
        self.assertIn('s3://bkt/some/dir/status_flex_oci-flex-1.json', self.reads)
        self.assertEqual(self.wd.flex_status_uri('', 'x'), '')
        self.assertEqual(self.wd.flex_status_uri('gs://b/x.json', 'x'), '')


class JobsStatusTest(unittest.TestCase):
    """PR 2 (FULL-ORCHESTRATION): strict-allowlist status_jobs.json, off by default."""

    def setUp(self):
        sys.path.insert(0, HERE)
        import watchdog
        self.wd = watchdog
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)

    def make(self, **conf):
        c = {
            'ORCH_STATUS_S3_URI': 's3://bkt/status_orchestrator.json',
            'ORCH_JOBS_FILE': os.path.join(self.dir, 'status_jobs.json'),
            'ORCH_FLEET_FILE': os.path.join(self.dir, 'status_fleet.json'),
            'ORCH_HOST': 'oci-free-micro',
        }
        c.update(conf)
        return self.wd.Watchdog(c, dry_run=True)

    def test_off_by_default_writes_nothing(self):
        w = self.make()
        self.assertFalse(w.publish_jobs)
        w.publish_extras([], include_jobs=True)
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'status_jobs.json')))

    def test_strict_allowlist_counts_and_done_limit(self):
        w = self.make(ORCH_PUBLISH_JOBS='1', ORCH_JOBS_DONE_LIMIT='2')
        good = [
            {
                'id': 'bench-1', 'state': 'on', 'proof': False, 'work': 'search',
                't_min': 9, 't_max': 9, 'cells': ['B9.1.1', 'B9.1.2'],
                'priority': 1, 'shared': False, 'nodes': ['aws-east2'],
                'kind': 'benchmark', 'by': 'Drew', 'created_ts': 1000, 'started_ts': 1005,
                'disk_gb': 10, 'budget_usd': 2.0,
                'about': {'what': 'speed test', 'learn': 'throughput', 'series': 'bench', 'extra': 'drop-me'},
                'queue': 's3://secret-bucket/queue/bench-1',
                'program': '/opt/secret/run.sh',
                'note': 'private note with s3://foo',
                'settings': {'ENUM_Q': 'secret'},
            },
            {'id': 'done-1', 'state': 'done', 'started_ts': 100},
            {'id': 'done-2', 'state': 'done', 'started_ts': 200},
            {'id': 'done-3', 'state': 'done', 'started_ts': 300},
        ]
        bad = [{'id': 'bad-1', 'error': 'raw secret'}]
        reports = {
            'aws-east2': {'job': 'bench-1', 'ts': 1050, 'given_up': {}},
            'oci-s3-ad1': {'job': 'other', 'ts': 1050, 'given_up': {'bench-1': 'raw secret error'}},
            'stale': {'job': 'bench-1', 'ts': 1004, 'given_up': {'bench-1': 'old attempt'}},
        }
        doc = w.jobs_status(good, bad, reports, now=1100)
        self.assertEqual(doc['counts'], {'on': 1, 'stopped': 0, 'done': 3, 'refused': 1})
        self.assertEqual(doc['done_limit'], 2)
        self.assertEqual([j['id'] for j in doc['jobs']], ['bench-1', 'done-3', 'done-2'])
        j0 = doc['jobs'][0]
        self.assertEqual(j0['cells_count'], 2)
        self.assertEqual(j0['active_nodes'], ['aws-east2'])
        self.assertEqual(j0['given_up_nodes'], ['oci-s3-ad1'])
        self.assertEqual(j0['refusal_status'], {'oci-s3-ad1': 'failed'})
        self.assertEqual(j0['about'], {'what': 'speed test', 'learn': 'throughput', 'series': 'bench'})
        for forbidden in ('queue', 'program', 'note', 'settings', 'cells'):
            self.assertNotIn(forbidden, j0)
        self.assertNotIn('raw secret error', json.dumps(doc))
        self.assertNotIn('secret-bucket', json.dumps(doc))
        self.assertIsNone(self.wd.has_private_leak(json.dumps(doc)))

    def test_shared_nodes_read_once_per_round(self):
        w = self.make(ORCH_PUBLISH_FLEET='1', ORCH_PUBLISH_JOBS='1', ORCH_JOBS_URI='s3://bkt/queue/jobs')
        calls = {'nodes': 0, 'jobs': 0}

        class FakeStore:
            def nodes(self):
                calls['nodes'] += 1
                return {'aws-east2': {'ts': 1000, 'disk_free_gb': 50, 'disk_total_gb': 100, 'job': 'j1'}}

            def jobs(self):
                calls['jobs'] += 1
                return ([{'id': 'j1', 'state': 'on'}], [])

        w.job_store = FakeStore()
        w._read_jobs_round(now=1020)
        self.assertEqual(calls, {'nodes': 1, 'jobs': 1})
        self.assertEqual(w.jobs_source, 'ok')
        self.assertIsNotNone(w.last_jobs_doc)

    def test_jobs_status_accepts_dict_from_job_store(self):
        w = self.make(ORCH_PUBLISH_JOBS='1')
        good = {'bench-1': {'id': 'bench-1', 'state': 'on', 'proof': False, 'work': 'search'}}
        doc = w.jobs_status(good, [], {}, now=1100)
        self.assertEqual(doc['counts'], {'on': 1, 'stopped': 0, 'done': 0, 'refused': 0})
        self.assertEqual([j['id'] for j in doc['jobs']], ['bench-1'])


class PulseNodesTest(unittest.TestCase):
    """PR 6 (FULL-ORCHESTRATION): compact node status, cpu%, and job/hold on the existing 1 s pulse."""

    def setUp(self):
        sys.path.insert(0, HERE)
        import watchdog
        self.wd = watchdog

    def test_off_by_default_keeps_pulse_small(self):
        w = self.wd.Watchdog({'ORCH_STATUS_S3_URI': 's3://bkt/status_orchestrator.json'})
        w.pulse_feed = 'status_orchestrator'
        w.last_rows = [{'name': 'aws-east1', 'state': 'running'}]
        p = w.pulse_payload(now=2000.0)
        self.assertNotIn('nodes', p)
        self.assertLess(len(json.dumps(p)), 400)

    def test_on_includes_compact_status_cpu_and_task(self):
        w = self.wd.Watchdog({'ORCH_STATUS_S3_URI': 's3://bkt/status_orchestrator.json', 'ORCH_PULSE_NODES': '1'})
        w.pulse_feed = 'status_orchestrator'
        w.last_rows = [
            {'name': 'aws-east1', 'state': 'running'},
            {'name': 'aws-east2', 'state': 'stopped', 'hold': 'stop.sh'},
        ]
        w.last_feeds = {'aws-east1': {'cpu_pct': 47.2}}
        w.last_reports = {'aws-east1': {'job': 'bench-1'}}
        p = w.pulse_payload(now=2000.0)
        self.assertEqual(p['nodes'], [
            {'n': 'aws-east1', 's': 'running', 'c': 47.2, 'j': 'bench-1'},
            {'n': 'aws-east2', 's': 'stopped', 'c': None, 'j': None},
        ])

    def test_hold_is_not_sent_as_the_job(self):
        """A parked node's hold reaches the page in the status file; as `j` too it showed twice on the dashboard."""
        w = self.wd.Watchdog({'ORCH_STATUS_S3_URI': 's3://bkt/status_orchestrator.json', 'ORCH_PULSE_NODES': '1'})
        w.pulse_feed = 'status_orchestrator'
        w.last_rows = [
            {'name': 'oci-e3-ad2', 'state': 'running', 'hold': 'powered itself off: out of work'},
            {'name': 'aws-east1', 'state': 'running', 'hold': 'stop.sh'},
        ]
        w.last_reports = {'aws-east1': {'job': 'bench-1'}}
        p = w.pulse_payload(now=2000.0)
        self.assertEqual([x['j'] for x in p['nodes']], [None, 'bench-1'])
        self.assertNotIn('powered itself off', json.dumps(p))


class UnstaffedJobTest(unittest.TestCase):
    """A job that is on while no node is awake to work on it (the lease trap), off by default."""

    def setUp(self):
        sys.path.insert(0, HERE)
        import watchdog
        self.wd = watchdog
        self.sent = []

    def make(self, **conf):
        w = self.wd.Watchdog(dict({'ORCH_JOBS_URI': 's3://bkt/queue/jobs'}, **conf), dry_run=True)
        w.jobs_source = 'ok'
        w.notify = lambda title, body, key=None: self.sent.append((title, body, key)) or w.alerts.append(title)
        return w

    def feed(self, w, now, jobs=None, reports=None, rows=()):
        w.last_good_jobs = {'a': {'id': 'a', 'state': 'on'}} if jobs is None else jobs
        w.last_reports = reports or {}
        w.check_unstaffed(list(rows), now=now)

    def test_off_by_default(self):
        w = self.make()
        self.assertEqual(w.alert_unstaffed_sec, 0)
        self.feed(w, 1000, reports={'n1': {'job': 'a', 'ts': 1000}})
        self.feed(w, 99999)
        self.assertEqual(self.sent, [])
        self.assertFalse(w.unstaffed)

    def test_an_alert_comes_when_the_nodes_that_ran_a_job_are_all_off_for_long_enough(self):
        w = self.make(ORCH_ALERT_UNSTAFFED_MIN='10')
        self.assertEqual(w.alert_unstaffed_sec, 600)
        self.feed(w, 1000, reports={'n1': {'job': 'a', 'ts': 1000}})                # a node is working on it
        self.feed(w, 1500, reports={'n1': {'job': None, 'ts': 1500}})               # idle, so awake: nothing to say
        self.feed(w, 1500 + 900 + 1, reports={'n1': {'job': None, 'ts': 1500}})      # its report is silent: off
        self.assertEqual(self.sent, [])                                             # the clock has only just started
        self.feed(w, 1500 + 900 + 1 + 300, reports={'n1': {'job': None, 'ts': 1500}})
        self.assertEqual(self.sent, [])
        self.feed(w, 1500 + 900 + 1 + 600, reports={'n1': {'job': None, 'ts': 1500}})
        self.assertEqual(len(self.sent), 1)
        title, body, key = self.sent[0]
        self.assertEqual(title, 'Orchestrator: job has no node awake')
        self.assertIn('job.py wake a --wake auto', body)
        self.assertEqual(key, ('unstaffed', 'a'))
        self.assertNotRegex(body, r's3://|arn:')                                    # nothing private in a phone alert

    def test_no_alert_for_a_job_no_node_was_seen_running(self):
        w = self.make(ORCH_ALERT_UNSTAFFED_MIN='1')
        for t in (1000, 5000, 90000):                                               # queued, nobody woken yet
            self.feed(w, t)
        self.assertEqual(self.sent, [])

    def test_a_node_that_is_awake_or_being_started_is_not_an_empty_fleet(self):
        w = self.make(ORCH_ALERT_UNSTAFFED_MIN='1')
        self.feed(w, 1000, reports={'n1': {'job': 'a', 'ts': 1000}})
        self.feed(w, 90000, reports={'n2': {'job': None, 'ts': 90000}})             # another node, idle but up
        self.feed(w, 90300, reports={'n2': {'job': None, 'ts': 90300}})
        self.assertEqual(self.sent, [])
        w.last_fleet_meta = {'c1': {'node_name': 'n9'}}
        self.feed(w, 90400, reports={}, rows=[{'name': 'c1', 'state': 'pending'}])  # `job.py wake` has started one
        self.feed(w, 90600, reports={}, rows=[{'name': 'c1', 'state': 'pending'}])
        self.assertEqual(self.sent, [])

    def test_a_node_the_cloud_says_is_stopped_is_asleep_at_once(self):
        # Seen on a real node: it was stopped on purpose, but its last report stayed fresh for 15 minutes, so the
        # alert came about 25 minutes after the stop instead of 10.
        w = self.make(ORCH_ALERT_UNSTAFFED_MIN='10')
        self.feed(w, 1000, reports={'n1': {'job': 'a', 'ts': 1000}})
        stopped = [{'name': 'n1', 'state': 'stopped'}]
        last = {'n1': {'job': None, 'ts': 1100}}                                    # fresh for another 900 s
        self.feed(w, 1100, reports=last, rows=stopped)                              # the clock starts here
        self.feed(w, 1400, reports=last, rows=stopped)
        self.assertEqual(self.sent, [])
        self.feed(w, 1700, reports=last, rows=stopped)                              # 600 s later, not 1500 s
        self.assertEqual(len(self.sent), 1)

    def test_a_stopped_node_that_last_reported_the_job_does_not_count_as_working_on_it(self):
        w = self.make(ORCH_ALERT_UNSTAFFED_MIN='10')
        self.feed(w, 1000, reports={'n1': {'job': 'a', 'ts': 1000}})
        stale = {'n1': {'job': 'a', 'ts': 1090}}                                    # the last report before it stopped
        for t in (1100, 1400, 1700):
            self.feed(w, t, reports=stale, rows=[{'name': 'n1', 'state': 'stopping'}])
        self.assertEqual(len(self.sent), 1)

    def test_a_running_node_with_a_fresh_report_is_still_awake(self):
        w = self.make(ORCH_ALERT_UNSTAFFED_MIN='1')
        self.feed(w, 1000, reports={'n1': {'job': 'a', 'ts': 1000}})
        for t in (1100, 5000):
            self.feed(w, t, reports={'n1': {'job': None, 'ts': t}}, rows=[{'name': 'n1', 'state': 'running'}])
        self.assertEqual(self.sent, [])

    def test_a_job_for_named_nodes_needs_one_of_them_awake(self):
        w = self.make(ORCH_ALERT_UNSTAFFED_MIN='1')
        jobs = {'a': {'id': 'a', 'state': 'on', 'nodes': ['n1']}}
        self.feed(w, 1000, jobs=jobs, reports={'n1': {'job': 'a', 'ts': 1000}})
        other = {'n2': {'job': None, 'ts': 5000}}                                   # awake, but not allowed to take it
        self.feed(w, 5000, jobs=jobs, reports=other)
        self.feed(w, 5100, jobs=jobs, reports=dict(other, n2={'job': None, 'ts': 5100}))
        self.assertEqual(len(self.sent), 1)

    def test_a_budget_stop_alert_identifies_the_blocker_and_clears_on_retry(self):
        w = self.make(ORCH_ALERT_UNSTAFFED_MIN='1')
        jobs = {'a': {'id': 'a', 'state': 'on', 'nodes': ['n1'], 'started_ts': 1000}}
        reports = {'n1': {'job': None, 'ts': 1070, 'given_up_attempts': {'a': 1000},
                          'given_up': {'a': 'its budget of $0.7 is spent on this node'}}}
        self.feed(w, 1070, jobs=jobs, reports=reports)
        self.feed(w, 1130, jobs=jobs, reports=reports)
        self.assertEqual(len(self.sent), 1)
        title, body, _ = self.sent[0]
        self.assertIn('needs attention', title)
        self.assertIn('n1: budget exhausted', body)
        self.assertIn('job.py show a', body)
        self.assertNotIn('job.py wake', body)
        self.feed(w, 1140, jobs={'a': dict(jobs['a'], started_ts=1140)}, reports=reports)
        self.assertEqual(len(self.sent), 1)

    def test_the_alert_clears_when_the_job_ends_or_a_node_takes_it_again(self):
        w = self.make(ORCH_ALERT_UNSTAFFED_MIN='1')
        self.feed(w, 1000, reports={'n1': {'job': 'a', 'ts': 1000}})
        self.feed(w, 5000)
        self.feed(w, 5100)
        self.assertEqual(len(self.sent), 1)
        w.alerted.add(('unstaffed', 'a'))                                           # as notify does with a real key
        self.feed(w, 5200, reports={'n3': {'job': 'a', 'ts': 5200}})                # a node took it up again
        self.assertNotIn(('unstaffed', 'a'), w.alerted)
        self.assertIsNone(w.unstaffed['a']['empty_since'])
        w.alerted.add(('unstaffed', 'a'))
        self.feed(w, 5300, jobs={'a': {'id': 'a', 'state': 'done'}})                # the job is over
        self.assertNotIn(('unstaffed', 'a'), w.alerted)
        self.assertNotIn('a', w.unstaffed)

    def test_with_the_real_notify_it_is_sent_once_and_shown_every_round(self):
        w = self.wd.Watchdog({'ORCH_JOBS_URI': 's3://bkt/queue/jobs', 'ORCH_ALERT_UNSTAFFED_MIN': '1'}, dry_run=True)
        w.jobs_source = 'ok'
        self.feed(w, 1000, reports={'n1': {'job': 'a', 'ts': 1000}})
        with mock.patch.object(self.wd, 'log') as log:
            for t, on_bar in ((5000, 0), (5100, 1), (5200, 1)):                     # the first round only starts the clock
                w.alerts = []                                                       # the bar starts each round empty
                self.feed(w, t)
                self.assertEqual(len(w.alerts), on_bar, t)
        self.assertEqual(sum('no node awake' in str(c) for c in log.call_args_list), 1)   # logged and sent once
        self.assertIn(('unstaffed', 'a'), w.alerted)
        self.assertEqual(len(w.alerts), 1)                                          # still on the bar in the last round

    def test_the_alert_is_asked_for_every_round_so_the_bar_keeps_showing_it(self):
        w = self.make(ORCH_ALERT_UNSTAFFED_MIN='1')
        self.feed(w, 1000, reports={'n1': {'job': 'a', 'ts': 1000}})
        for t in (5000, 5100, 5200, 5300):
            self.feed(w, t)
        self.assertEqual(len(self.sent), 3)                                         # `notify` itself sends once per key


class StateMachineRegressionTest(unittest.TestCase):
    """Regressions for Issue 1 (SM-BUG-02 and SM-BUG-03) in watchdog.py."""

    def setUp(self):
        sys.path.insert(0, HERE)
        import watchdog
        self.wd = watchdog

    def test_idle_stops_republishing_when_fencing_fails(self):
        w = self.wd.Watchdog({'ORCH_CHECK_SEC': '120', 'ORCH_PUBLISH_SEC': '30'}, dry_run=True)
        published = []
        w.publish = lambda doc: published.append(doc)
        w.publish_extras = lambda rows, **kw: published.append(('extras', rows))
        w._can_act = lambda: False
        with mock.patch.object(self.wd.time, 'sleep', lambda s: None):
            w.idle([{'name': 'n1', 'state': 'running'}])
        self.assertEqual(published, [])

    def test_round_aborts_remaining_clusters_when_lease_fence_expires(self):
        w = self.wd.Watchdog({'ORCH_CLUSTERS': 'c1 c2 c3'}, dry_run=True)
        w.lease = mock.Mock()
        checked = []

        def fake_check(n, m):
            checked.append(n)
            return {'name': n, 'state': 'running'}

        checks_allowed = iter([True, False, False])
        w._can_act = lambda: next(checks_allowed)
        w.check = fake_check
        w._read_jobs_round = lambda: None
        w.check_unstaffed = lambda rows: None
        w.check_cpu_risk = lambda: None
        rows = w.round()
        self.assertEqual(checked, ['c1'])
        self.assertEqual(len(rows), 1)

    def test_stop_off_guest_failure_does_not_trigger_unreadable_marker_guard(self):
        w = self.wd.Watchdog({'ORCH_STOP_OFF_GUESTS': '1'}, dry_run=True)
        calls = []

        def fake_ops(name, cmd, **kw):
            calls.append(cmd)
            if cmd == 'node_state':
                return 0, 'stopped'
            if 'node_stop_off_guest' in cmd:
                return 2, 'api error'
            if 'node_start' in cmd:
                return 0, ''
            return 0, ''

        fake_ops.warnings = []
        info = {'provider': 'oci', 'status_uri': 's3://bkt/status_oci.json', 'budget': 50.0,
                'node_name': 'oci-1', 'wake': 'auto', 'hourly_usd': 0.5, 'workers': 8,
                'jobs_enabled': True, 'queue_enabled': True}

        def fake_s3_read(uri):
            if 'parked/' in uri:
                return 'missing', ''
            return 'ok', json.dumps({'cum_usd': 1.0, 'mode': 'proof'}).encode()

        with mock.patch.object(self.wd, 'cluster_info', return_value=info), \
                mock.patch.object(self.wd, 'ops', fake_ops), \
                mock.patch.object(self.wd, 's3_read', fake_s3_read):
            row = w.check('oci-1', 'restart')
        self.assertEqual(row['state'], 'pending')
        self.assertNotIn(('marker', 'oci-1'), w.alerted)
        self.assertTrue(any('node_start' in c for c in calls))

    def test_running_silent_beats_stale_running_busy(self):
        label = self.wd.compute_availability(
            'running', job='stuck-job', report_age_sec=self.wd.REPORT_SILENT_SEC + 60,
        )
        self.assertEqual(label, 'RUNNING_SILENT')
        fresh = self.wd.compute_availability('running', job='active-job', report_age_sec=10)
        self.assertEqual(fresh, 'RUNNING_BUSY')

    def test_standby_host_status_does_not_claim_self_as_lease_owner(self):
        w = self.wd.Watchdog({'ORCH_MODE': 'standby', 'ORCH_HOST': 'standby-box'}, dry_run=True)
        w._init_lease()
        w._refresh_role()
        st = w.host_status(now=1000)
        self.assertEqual(st['role'], 'standby')
        self.assertIsNone(st['lease_owner'])


class BarkReaperTest(unittest.TestCase):
    """Orchestrator-verified Bark deletes: a node's registered notice is
    deleted only after its claim verifies, else it lingers (docs/NOTIFICATIONS.md)."""
    def setUp(self):
        sys.path.insert(0, HERE)
        import watchdog
        self.wd = watchdog
        self.now = 1_800_000_000
        self.objects = {}          # uri -> record dict (or raw bytes)
        self.bark_deleted = []
        self.bark_ok = True
        self.provider_state = 'running'
        conf = {'ORCH_STATUS_S3_URI': 's3://bkt/status_orchestrator.json',
                'PISOT_BARK_KEY': 'k', 'ORCH_CLUSTERS': 'a1'}
        self.w = self.wd.Watchdog(conf)
        self.w.last_fleet_meta = {'a1': {'node_name': 'aws-east2',
                                         'status_uri': 's3://bkt/status_aws.json'}}
        self.w.last_feeds = {'a1': {'updated_ts': self.now}}
        self.w.last_rows = [{'name': 'a1', 'state': 'running'}]
        patches = [
            mock.patch.object(self.wd, 's3_list',
                              lambda uri: ('ok', sorted(k for k in self.objects
                                                         if k.startswith(uri)))),
            mock.patch.object(self.wd, 's3_read', self._read),
            mock.patch.object(self.wd, 's3_delete', self._delete),
            mock.patch.object(self.wd, 'ops', self._ops),
            mock.patch.object(self.w, 'bark_delete', self._bark_delete),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def _read(self, uri):
        if uri not in self.objects:
            return 'missing', None
        raw = self.objects[uri]
        return 'ok', raw if isinstance(raw, bytes) else json.dumps(raw).encode()

    def _delete(self, uri):
        return self.objects.pop(uri, None) is not None

    def _ops(self, cluster, script, dry_run=False, timeout=180):
        return (0, self.provider_state) if script == 'node_state' else (0, '')

    def _bark_delete(self, bark_id):
        if self.bark_ok:
            self.bark_deleted.append(bark_id)
        return self.bark_ok

    def register(self, bark_id, event, verify, sent_at=None, node='aws-east2'):
        uri = f's3://bkt/queue/bark/{node}/{bark_id}.json'
        self.objects[uri] = {'v': 1, 'bark_id': bark_id, 'node': node, 'event': event,
                             'sent_at': self.now - 60 if sent_at is None else sent_at,
                             'ttl': 10, 'verify': verify}
        return uri

    def test_ttl_delete_only_after_the_ttl(self):
        uri = self.register('t1', 'job done', 'ttl', sent_at=self.now - 5)
        counts = self.w.process_bark_registry(now=self.now)
        self.assertEqual((counts['waiting'], counts['deleted']), (1, 0))
        self.assertIn(uri, self.objects)
        counts = self.w.process_bark_registry(now=self.now + 10)
        self.assertEqual((counts['waiting'], counts['deleted']), (0, 1))
        self.assertEqual(self.bark_deleted, ['t1'])
        self.assertNotIn(uri, self.objects)               # registry record gone too

    def test_started_deleted_only_after_a_healthy_checkin(self):
        self.register('s1', 'started', 'healthy', sent_at=self.now - 60)
        self.w.last_feeds = {'a1': {'updated_ts': self.now - 3600}}   # stale feed
        self.objects['s3://bkt/status_aws.json'] = {'updated_ts': self.now - 3600}
        counts = self.w.process_bark_registry(now=self.now)
        self.assertEqual((counts['waiting'], counts['deleted']), (1, 0))
        self.objects['s3://bkt/status_aws.json'] = {'updated_ts': self.now - 5}
        counts = self.w.process_bark_registry(now=self.now)
        self.assertEqual(counts['deleted'], 1)
        self.assertEqual(self.bark_deleted, ['s1'])

    def test_powered_off_deleted_only_after_the_provider_confirms_down(self):
        self.register('o1', 'powered off', 'off', sent_at=self.now - 60)
        self.w.last_feeds = {'a1': {'updated_ts': self.now}}          # still checking in
        counts = self.w.process_bark_registry(now=self.now)
        self.assertEqual((counts['waiting'], counts['deleted']), (1, 0))
        self.provider_state = 'stopped'
        self.w.bark_state_checked = {}
        counts = self.w.process_bark_registry(now=self.now + 31)
        self.assertEqual(counts['deleted'], 1)
        self.assertEqual(self.bark_deleted, ['o1'])

    def test_powered_off_feed_silence_confirms_when_provider_does_not(self):
        self.register('o2', 'powered off', 'off', sent_at=self.now - 600)
        self.w.last_feeds = {'a1': {'updated_ts': self.now - 600}}
        self.objects['s3://bkt/status_aws.json'] = {'updated_ts': self.now - 600}
        counts = self.w.process_bark_registry(now=self.now)
        self.assertEqual(counts['deleted'], 1)

    def test_a_failed_bark_delete_leaves_the_record_for_a_retry(self):
        uri = self.register('t2', 'job done', 'ttl')
        self.bark_ok = False
        counts = self.w.process_bark_registry(now=self.now)
        self.assertEqual((counts['failed'], counts['deleted']), (1, 0))
        self.assertIn(uri, self.objects)
        self.bark_ok = True
        self.assertEqual(self.w.process_bark_registry(now=self.now)['deleted'], 1)

    def test_malformed_records_and_no_key_are_left_alone(self):
        self.objects['s3://bkt/queue/bark/aws-east2/bad.json'] = b'not json'
        self.objects['s3://bkt/queue/bark/aws-east2/kept.json'] = {
            'bark_id': 'x', 'node': 'aws-east2', 'event': 'worker crashed',
            'sent_at': self.now - 60, 'ttl': 10, 'verify': 'kept'}
        counts = self.w.process_bark_registry(now=self.now)
        self.assertEqual((counts['seen'], counts['failed'], counts['deleted']), (2, 2, 0))
        self.assertEqual(len(self.objects), 2)
        no_key = self.wd.Watchdog({'ORCH_STATUS_S3_URI': 's3://bkt/status_orchestrator.json'})
        self.assertEqual(no_key.process_bark_registry(now=self.now)['seen'], 0)
        self.assertFalse(no_key.start_bark_reaper())

    def test_counters_reach_the_status_file(self):
        self.register('t3', 'job done', 'ttl')
        self.w.process_bark_registry(now=self.now)
        doc = self.w.status(self.w.last_rows)
        self.assertEqual(doc['bark_deletes']['deleted'], 1)
        self.assertEqual(doc['bark_deletes']['last_ts'], self.now)


if __name__ == '__main__':
    unittest.main()
