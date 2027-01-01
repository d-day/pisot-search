"""Tests for cluster/ops/snapshot_volume.py with a fake AWS: no cloud is read or changed, and no id is printed."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import example_nodes  # noqa: E402
import snapshot_volume as sv  # noqa: E402

# Built from parts so this file holds nothing that looks like a real cloud id (checks/check_secrets.py).
SNAP = 'snap' + '-' + '0' + 'a' * 16
VOL = 'vol' + '-' + '0' + 'b' * 16
INST = 'i' + '-' + '0' + 'c' * 16


def setUpModule():
    example_nodes.no_real_files(sv.node_facts)      # a laptop's real cluster files must not change an answer


def fleet():
    return {
        'disks': {'frozen': [
            {'alias': 'aws-x-archive', 'kind': 'snapshot', 'provider': 'aws', 'place': 'us-east-1', 'size_gb': 100},
            {'alias': 'gcp-y', 'kind': 'snapshot', 'provider': 'gcp', 'place': 'us', 'size_gb': 30}]},
        'nodes': [{'name': 'aws-east1', 'provider': 'aws', 'cluster_file': 'aws-east1', 'place': 'us-east-1'},
                  {'name': 'aws-west2', 'provider': 'aws', 'cluster_file': 'aws-west2', 'place': 'us-west-2'},
                  {'name': 'oci-a', 'provider': 'oci', 'cluster_file': None, 'place': 'us-ashburn-1'}]}


IDS = {'ids': {'aws-x-archive': {'id': SNAP, 'region': 'us-east-1'}, 'gcp-y': {'id': '12345'}}}


class FakeAws:
    """Answers aws commands from state, and remembers every command."""

    def __init__(self, volumes=None, instances=None, fail=()):
        self.calls, self.fail = [], tuple(fail)
        self.volumes = list(volumes or [])
        self.instances = [{'id': INST, 'az': 'us-east-1a', 'st': 'running'}] if instances is None else instances

    def __call__(self, cmd, timeout=0):
        self.calls.append(cmd)
        text = ' '.join(cmd)
        if any(f in text for f in self.fail):
            return 255, f'An error occurred: cannot do {VOL} on {INST} with {SNAP}'
        if 'describe-volumes' in text:
            if 'tag-key' in text:                     # status: by the tag key alone, in the region asked
                return 0, json.dumps([dict(v, alias='aws-x-archive') for v in self.volumes if '--region us-east-1' in text])
            return 0, json.dumps(self.volumes)
        if 'describe-instances' in text:
            return 0, json.dumps(self.instances)
        if 'create-volume' in text:
            self.volumes.append({'id': VOL, 'state': 'available', 'snap': SNAP, 'az': 'us-east-1a', 'gb': 100, 'att': None})
            return 0, json.dumps({'VolumeId': VOL})
        return 0, ''

    def verbs(self):
        return [c[c.index('ec2') + 1] for c in self.calls if 'ec2' in c]


def go(argv, aws, ids=IDS, inp=None):
    out, err = io.StringIO(), io.StringIO()
    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False) as f:
        json.dump(ids, f)
    try:
        with mock.patch.object(sv, 'load_fleet', return_value=fleet()), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = sv.main(['--ids', f.name] + argv, run=aws, ask=(lambda prompt: inp or 'n'))
    finally:
        os.unlink(f.name)
    return rc, out.getvalue(), err.getvalue()


class LoadFleet(unittest.TestCase):
    def test_disks_come_from_disks_json_and_nodes_from_the_cluster_files(self):
        with example_nodes.only(sv.node_facts):
            f = sv.load_fleet()
        self.assertIsInstance(f['disks']['frozen'], list)
        n = sv.node_of(f, 'aws-east1')
        self.assertEqual((n['place'], n['cluster_file']), ('us-east-1', 'aws-east1'))
        with self.assertRaises(sv.Stop):
            sv.node_of(f, 'gcs-cent1')                    # Google
        with self.assertRaises(sv.Stop):
            sv.node_of(f, 'no-such-node')


class Attach(unittest.TestCase):
    def test_attach_makes_tags_and_attaches_in_the_nodes_zone(self):
        aws = FakeAws()
        rc, out, err = go(['attach', 'aws-x-archive', '--node', 'aws-east1', '--yes'], aws)
        self.assertEqual(rc, 0, err)
        self.assertEqual([v for v in aws.verbs() if v in ('create-volume', 'attach-volume')], ['create-volume', 'attach-volume'])
        create = next(c for c in aws.calls if 'create-volume' in c)
        self.assertEqual(create[create.index('--availability-zone') + 1], 'us-east-1a')
        self.assertEqual(create[create.index('--snapshot-id') + 1], SNAP)
        self.assertIn('pisot-snapshot-inspect', ' '.join(create))
        self.assertIn('aws-x-archive', ' '.join(create))

    def test_nothing_it_prints_holds_a_cloud_id(self):
        aws = FakeAws()
        _, out, err = go(['attach', 'aws-x-archive', '--node', 'aws-east1', '--yes'], aws)
        for text in (out, err):
            for bad in (SNAP, VOL, INST):
                self.assertNotIn(bad, text)

    def test_an_aws_error_is_scrubbed(self):
        aws = FakeAws(fail=('create-volume',))
        rc, out, err = go(['attach', 'aws-x-archive', '--node', 'aws-east1', '--yes'], aws)
        self.assertEqual(rc, 1)
        for bad in (SNAP, VOL, INST):
            self.assertNotIn(bad, out + err)
        self.assertIn('stopped:', err)

    def test_dry_run_reads_but_creates_nothing_and_says_the_cost(self):
        aws = FakeAws()
        rc, out, _ = go(['attach', 'aws-x-archive', '--node', 'aws-east1', '--dry-run'], aws)
        self.assertEqual(rc, 0)
        self.assertEqual([v for v in aws.verbs() if v not in ('describe-volumes', 'describe-instances')], [])
        self.assertIn('at most $0.011 an hour', out)

    def test_it_asks_unless_told_and_no_means_no(self):
        aws = FakeAws()
        with mock.patch.object(sv, 'input_is_tty', return_value=True):
            rc, _, err = go(['attach', 'aws-x-archive', '--node', 'aws-east1'], aws, inp='n')
        self.assertEqual(rc, 1)
        self.assertIn('aborted', err)
        self.assertNotIn('create-volume', aws.verbs())

    def test_it_refuses_when_it_cannot_ask(self):
        aws = FakeAws()
        with mock.patch.object(sv, 'input_is_tty', return_value=False):
            rc, _, err = go(['attach', 'aws-x-archive', '--node', 'aws-east1'], aws)
        self.assertEqual(rc, 1)
        self.assertIn('--yes', err)
        self.assertNotIn('create-volume', aws.verbs())

    def test_another_region_is_refused_with_the_reason(self):
        aws = FakeAws()
        rc, _, err = go(['attach', 'aws-x-archive', '--node', 'aws-west2', '--yes'], aws)
        self.assertEqual(rc, 1)
        self.assertIn('own region', err)
        self.assertEqual(aws.calls, [])

    def test_a_second_attach_for_the_same_alias_is_refused(self):
        aws = FakeAws(volumes=[{'id': VOL, 'state': 'in-use', 'snap': SNAP, 'az': 'us-east-1a', 'gb': 100, 'att': INST}])
        rc, _, err = go(['attach', 'aws-x-archive', '--node', 'aws-east1', '--yes'], aws)
        self.assertEqual(rc, 1)
        self.assertIn('already exists', err)
        self.assertNotIn('create-volume', aws.verbs())

    def test_a_node_that_is_missing_or_not_aws_is_refused(self):
        for node in ('nope', 'oci-a'):
            with self.subTest(node):
                rc, _, err = go(['attach', 'aws-x-archive', '--node', node, '--yes'], FakeAws())
                self.assertEqual(rc, 1)

    def test_only_aws_snapshots_in_the_fleet_file_with_an_id(self):
        for alias in ('gcp-y', 'not-a-disk'):
            rc, _, err = go(['attach', alias, '--node', 'aws-east1', '--yes'], FakeAws())
            self.assertEqual(rc, 1, alias)
        rc, _, err = go(['attach', 'aws-x-archive', '--node', 'aws-east1', '--yes'], FakeAws(), ids={'ids': {}})
        self.assertEqual(rc, 1)
        self.assertIn('no id', err)

    def test_a_half_done_attach_says_how_to_clean_up(self):
        aws = FakeAws(fail=('attach-volume',))
        rc, _, err = go(['attach', 'aws-x-archive', '--node', 'aws-east1', '--yes'], aws)
        self.assertEqual(rc, 1)
        self.assertIn('detach aws-x-archive', err)

    def test_a_node_that_is_not_running_is_refused_because_it_could_boot_from_the_copy(self):
        for st in ('stopped', 'pending', 'stopping'):
            with self.subTest(st):
                aws = FakeAws(instances=[{'id': INST, 'az': 'us-east-1a', 'st': st}])
                rc, _, err = go(['attach', 'aws-x-archive', '--node', 'aws-east1', '--yes'], aws)
                self.assertEqual(rc, 1)
                self.assertIn('must be running', err)
                self.assertIn('boot from the old copy', err)
                self.assertNotIn('create-volume', aws.verbs())

    def test_it_reminds_you_to_detach_before_any_stop(self):
        _, out, _ = go(['attach', 'aws-x-archive', '--node', 'aws-east1', '--yes'], FakeAws())
        self.assertIn('detach `aws-x-archive` before this node stops', out)

    def test_a_failed_create_says_how_to_check_for_a_leftover(self):
        aws = FakeAws(fail=('create-volume',))
        rc, _, err = go(['attach', 'aws-x-archive', '--node', 'aws-east1', '--yes'], aws)
        self.assertEqual(rc, 1)
        self.assertIn('run `status`', err)

    def test_an_unreadable_create_answer_is_a_clean_stop_not_a_crash(self):
        class Odd(FakeAws):
            def __call__(self, cmd, timeout=0):
                if 'create-volume' in cmd:
                    return 0, json.dumps({'unexpected': 1})
                return super().__call__(cmd, timeout)
        rc, _, err = go(['attach', 'aws-x-archive', '--node', 'aws-east1', '--yes'], Odd())
        self.assertEqual(rc, 1)
        self.assertIn('run `status`', err)

    def test_no_or_many_machines_for_the_node_is_refused(self):
        for insts in ([], [{'id': INST, 'az': 'a', 'st': 'running'}] * 2):
            rc, _, err = go(['attach', 'aws-x-archive', '--node', 'aws-east1', '--yes'], FakeAws(instances=insts))
            self.assertEqual(rc, 1)


class Detach(unittest.TestCase):
    def vol(self, **kw):
        return dict({'id': VOL, 'state': 'in-use', 'snap': SNAP, 'az': 'us-east-1a', 'gb': 100, 'att': INST, 'attstate': 'attached'}, **kw)

    def test_detach_detaches_waits_and_deletes_its_own_volume(self):
        aws = FakeAws(volumes=[self.vol()])
        rc, out, err = go(['detach', 'aws-x-archive', '--yes'], aws)
        self.assertEqual(rc, 0, err)
        verbs = [v for v in aws.verbs() if v not in ('describe-volumes',)]
        self.assertEqual(verbs, ['detach-volume', 'wait', 'delete-volume'])
        self.assertIn('itself is untouched', out)

    def test_a_volume_not_made_from_the_snapshot_is_left_alone(self):
        aws = FakeAws(volumes=[self.vol(snap='snap' + '-' + '0' + 'd' * 16)])
        rc, _, err = go(['detach', 'aws-x-archive', '--yes'], aws)
        self.assertEqual(rc, 1)
        self.assertNotIn('delete-volume', aws.verbs())
        self.assertNotIn('detach-volume', aws.verbs())

    def test_nothing_to_detach_is_fine(self):
        rc, out, _ = go(['detach', 'aws-x-archive', '--yes'], FakeAws())
        self.assertEqual(rc, 0)
        self.assertIn('nothing to do', out)

    def test_dry_run_deletes_nothing(self):
        aws = FakeAws(volumes=[self.vol()])
        rc, _, _ = go(['detach', 'aws-x-archive', '--dry-run'], aws)
        self.assertEqual(rc, 0)
        self.assertEqual(set(aws.verbs()), {'describe-volumes'})

    def test_a_volume_already_detaching_is_waited_for_not_detached_again(self):
        aws = FakeAws(volumes=[self.vol(state='in-use', attstate='detaching')])     # EC2: the volume stays in-use
        rc, _, err = go(['detach', 'aws-x-archive', '--yes'], aws)
        self.assertEqual(rc, 0, err)
        self.assertNotIn('detach-volume', aws.verbs())
        self.assertIn('delete-volume', aws.verbs())

    def test_the_query_asks_for_the_attachment_state(self):
        aws = FakeAws(volumes=[self.vol()])
        go(['detach', 'aws-x-archive', '--yes'], aws)
        find = ' '.join(next(c for c in aws.calls if 'describe-volumes' in c))
        self.assertIn('Attachments[0].State', find)

    def test_a_volume_already_being_deleted_is_left_alone(self):
        aws = FakeAws(volumes=[self.vol(state='deleting', att=None)])
        go(['detach', 'aws-x-archive', '--yes'], aws)
        self.assertNotIn('delete-volume', aws.verbs())

    def test_an_unattached_volume_is_only_deleted(self):
        aws = FakeAws(volumes=[self.vol(state='available', att=None)])
        go(['detach', 'aws-x-archive', '--yes'], aws)
        self.assertNotIn('detach-volume', aws.verbs())
        self.assertIn('delete-volume', aws.verbs())

    def test_every_delete_is_of_a_volume_found_by_the_tag(self):
        aws = FakeAws(volumes=[self.vol()])
        go(['detach', 'aws-x-archive', '--yes'], aws)
        find = next(c for c in aws.calls if 'describe-volumes' in c)
        self.assertIn('Name=tag:pisot-snapshot-inspect,Values=aws-x-archive', find)


class Status(unittest.TestCase):
    def test_status_lists_without_ids(self):
        aws = FakeAws(volumes=[{'id': VOL, 'state': 'in-use', 'snap': SNAP, 'az': 'a', 'gb': 100, 'att': INST}])
        rc, out, _ = go(['status'], aws)
        self.assertEqual(rc, 0)
        self.assertIn('aws-x-archive: us-east-1, 100 GB, in-use, attached', out)
        self.assertNotIn(VOL, out)
        find = [c for c in aws.calls if 'describe-volumes' in c]
        self.assertTrue(all('Name=tag-key,Values=pisot-snapshot-inspect' in ' '.join(c) for c in find))
        self.assertEqual(sorted({c[c.index('--region') + 1] for c in find}), ['us-east-1', 'us-west-2'])

    def test_status_with_none(self):
        _, out, _ = go(['status'], FakeAws())
        self.assertIn('no snapshot volumes exist', out)

    def test_a_missing_id_file_is_a_usage_error(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(sv.main(['--ids', os.path.join(tempfile.gettempdir(), 'no-such-ids.json'), 'status'], run=FakeAws()), 2)


class Scrub(unittest.TestCase):
    def test_scrub_hides_every_kind_of_id(self):
        s = sv.scrub(f'{SNAP} {VOL} {INST} ami-0123456789abcdef0 eni-0123456789abcdef0 vpc-0123456789abcdef0 plain-word')
        self.assertEqual(s, 'snap-<id> vol-<id> i-<id> ami-<id> eni-<id> vpc-<id> plain-word')

    def test_scrub_hides_a_bare_uuid_such_as_a_key_id(self):
        s = sv.scrub('key 1234abcd-12ab-34cd-56ef-1234567890ab denied')
        self.assertNotIn('1234abcd', s)

    def test_a_ctrl_c_during_create_still_says_how_to_clean_up(self):
        class Interrupted(FakeAws):
            def __call__(self, cmd, timeout=0):
                if 'create-volume' in cmd:
                    raise KeyboardInterrupt()
                return super().__call__(cmd, timeout)
        rc, _, err = go(['attach', 'aws-x-archive', '--node', 'aws-east1', '--yes'], Interrupted())
        self.assertEqual(rc, 1)
        self.assertIn('run `status`', err)

    def test_scrub_hides_arns_and_account_numbers(self):
        acct = '1' * 12
        s = sv.scrub(f'User: arn:aws:iam::{acct}:user/some-person is not authorized; account {acct}')
        self.assertNotIn(acct, s)
        self.assertNotIn('some-person', s)
        self.assertIn('not authorized', s)

    def test_an_error_with_an_arn_never_reaches_the_screen(self):
        class Denied(FakeAws):
            def __call__(self, cmd, timeout=0):
                if 'create-volume' in cmd:
                    return 254, 'User: arn:aws:iam::' + '1' * 12 + ':user/some-person is not authorized'
                return super().__call__(cmd, timeout)
        _, out, err = go(['attach', 'aws-x-archive', '--node', 'aws-east1', '--yes'], Denied())
        self.assertNotIn('some-person', out + err)
        self.assertNotIn('1' * 12, out + err)

    def test_real_run_keeps_a_warning_out_of_the_json_but_shows_it_on_failure(self):
        rc, out = sv.real_run([sys.executable, '-c', 'import sys; print("{}"); sys.stderr.write("a warning")'])
        self.assertEqual((rc, out.strip()), (0, '{}'))
        rc, out = sv.real_run([sys.executable, '-c', 'import sys; sys.stderr.write("it failed"); sys.exit(3)'])
        self.assertEqual(rc, 3)
        self.assertIn('it failed', out)


class StateMachineRegressions(unittest.TestCase):
    """Regressions for SM-BUG-34 in snapshot_volume.py."""

    def test_attach_aborts_and_deletes_volume_if_instance_stops_mid_create(self):
        class StopsMidway(FakeAws):
            def __init__(self):
                super().__init__()
                self.desc_calls = 0

            def __call__(self, cmd, timeout=0):
                if 'describe-instances' in cmd:
                    self.desc_calls += 1
                    st = 'running' if self.desc_calls == 1 else 'stopped'
                    return 0, json.dumps([{'id': INST, 'az': 'us-east-1a', 'st': st}])
                return super().__call__(cmd, timeout)

        aws = StopsMidway()
        rc, _, err = go(['attach', 'aws-x-archive', '--node', 'aws-east1', '--yes'], aws)
        self.assertEqual(rc, 1)
        self.assertNotIn('attach-volume', aws.verbs())
        self.assertIn('delete-volume', aws.verbs())
        self.assertIn('changed to stopped', err)

    def test_detach_waits_for_attaching_volume_before_detaching(self):
        vol = {'id': VOL, 'state': 'in-use', 'snap': SNAP, 'az': 'us-east-1a',
               'gb': 100, 'att': INST, 'attstate': 'attaching'}
        aws = FakeAws(volumes=[vol])
        rc, _, err = go(['detach', 'aws-x-archive', '--yes'], aws)
        self.assertEqual(rc, 0, err)
        verbs = [v for v in aws.verbs() if v != 'describe-volumes']
        self.assertEqual(verbs, ['wait', 'detach-volume', 'wait', 'delete-volume'])


if __name__ == '__main__':
    unittest.main()
