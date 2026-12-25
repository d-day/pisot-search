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
  *"compute instance get"*) case "$(cat "$T/state_oci")" in running) echo RUNNING ;; stopped) echo STOPPED ;; *) exit 1 ;; esac ;;
  *"--action START"*) echo running > "$T/state_oci" ;;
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
        self.assertNotIn("ops(name, 'node_stop", src)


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


if __name__ == '__main__':
    unittest.main()
