"""Tests for cluster/ops/disk_sizes.py with a fake cloud: nothing is read from a real cloud or written to the real file."""
import contextlib
import copy
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import disk_sizes as ds  # noqa: E402

GIB = 2 ** 30
# Built from parts so this file holds nothing that looks like a real cloud id (checks/check_secrets.py).
FAKE_IDS = {'aws-a': 'snap' + '-' + '0' + 'a' * 16, 'aws-b': 'snap' + '-' + '0' + 'b' * 16,
            'aws-c': 'snap' + '-' + '0' + 'c' * 16, 'gcp-d': '1234567890123456789'}


def fleet():
    def d(alias, prov, size, place):
        return {'alias': alias, 'kind': 'snapshot', 'provider': prov, 'place': place, 'size_gb': size,
                'made_on': '2026-12-20', 'source_node': 'n', 'purpose': 'x', 'keep_until': 'y'}
    return {'disks': {'frozen': [d('aws-a', 'aws', 30, 'us-east-1'), d('aws-b', 'aws', 100, 'us-east-1'),
                                 d('aws-c', 'aws', 30, 'us-east-2'), d('gcp-d', 'gcp', 30, 'us-central1')]}}


IDS = {'ids': {'aws-a': {'id': FAKE_IDS['aws-a'], 'region': 'us-east-1'},
               'aws-b': {'id': FAKE_IDS['aws-b'], 'region': 'us-east-1'},
               'aws-c': {'id': FAKE_IDS['aws-c'], 'region': 'us-east-2'},
               'gcp-d': {'id': FAKE_IDS['gcp-d']}}}


class Cloud:
    """Answers aws and gcloud commands from a table, and remembers every command it was asked."""

    def __init__(self, aws=None, gcp=None, fail=()):
        self.calls, self.aws, self.gcp, self.fail = [], aws or {}, gcp or [], set(fail)

    def __call__(self, cmd, timeout=120):
        self.calls.append(cmd)
        if cmd[0] == 'aws':
            region = cmd[cmd.index('--region') + 1]
            if region in self.fail:
                return 255, ''
            asked = cmd[cmd.index('--snapshot-ids') + 1:]
            return 0, json.dumps({'Snapshots': [self.aws[i] for i in asked if i in self.aws]})
        if cmd[0] == 'gcloud':
            return (255, '') if 'gcloud' in self.fail else (0, json.dumps(self.gcp))
        return 127, 'unknown'


def snap(sid, size, nbytes, state='completed'):
    s = {'SnapshotId': sid, 'VolumeSize': size, 'State': state}
    if nbytes is not None:
        s['FullSnapshotSizeInBytes'] = nbytes
    return s


def good_cloud():
    return Cloud(aws={FAKE_IDS['aws-a']: snap(FAKE_IDS['aws-a'], 30, 9 * GIB),
                      FAKE_IDS['aws-b']: snap(FAKE_IDS['aws-b'], 100, int(10.5 * GIB)),
                      FAKE_IDS['aws-c']: snap(FAKE_IDS['aws-c'], 30, 8 * GIB)},
                 gcp=[{'id': FAKE_IDS['gcp-d'], 'name': 'x', 'diskSizeGb': '30', 'storageBytes': str(2 * GIB)}])


class Reading(unittest.TestCase):
    def test_gigabytes_are_binary_like_the_clouds_count_them(self):
        self.assertEqual(ds.gib(9479651328), 8.83)
        self.assertEqual(ds.gib(1788300928), 1.67)

    def test_each_frozen_disk_is_read_by_its_id(self):
        found, notes = ds.readings(fleet(), IDS, good_cloud())
        self.assertEqual(notes, [])
        self.assertEqual(found['aws-a'], {'size_gb': 30, 'stored_gb': 9.0})
        self.assertEqual(found['aws-b']['stored_gb'], 10.5)
        self.assertEqual(found['aws-c']['stored_gb'], 8.0)
        self.assertEqual(found['gcp-d'], {'size_gb': 30, 'stored_gb': 2.0})

    def test_it_only_lists_and_describes(self):
        cloud = good_cloud()
        ds.readings(fleet(), IDS, cloud)
        verbs = {(c[0], c[1], c[2]) for c in cloud.calls}
        self.assertEqual(verbs, {('aws', 'ec2', 'describe-snapshots'), ('gcloud', 'compute', 'snapshots')})
        for c in cloud.calls:
            self.assertTrue(c[3] in ('--region', 'list'), c)
        # one AWS call per region, not per snapshot
        self.assertEqual(sum(1 for c in cloud.calls if c[0] == 'aws'), 2)

    def test_a_disk_with_no_id_is_not_read(self):
        ids = copy.deepcopy(IDS)
        del ids['ids']['aws-a']
        found, notes = ds.readings(fleet(), ids, good_cloud())
        self.assertNotIn('aws-a', found)
        self.assertTrue(any('aws-a' in n and 'no id' in n for n in notes), notes)

    def test_an_unfinished_snapshot_is_not_read(self):
        cloud = good_cloud()
        cloud.aws[FAKE_IDS['aws-b']] = snap(FAKE_IDS['aws-b'], 100, 5 * GIB, state='pending')
        found, notes = ds.readings(fleet(), IDS, cloud)
        self.assertNotIn('aws-b', found)
        self.assertTrue(any('aws-b' in n and 'pending' in n for n in notes), notes)

    def test_a_snapshot_with_no_size_is_not_read(self):
        cloud = good_cloud()
        cloud.aws[FAKE_IDS['aws-a']] = snap(FAKE_IDS['aws-a'], 30, None)
        found, notes = ds.readings(fleet(), IDS, cloud)
        self.assertNotIn('aws-a', found)
        self.assertTrue(any('aws-a' in n for n in notes), notes)

    def test_a_snapshot_the_cloud_no_longer_has_is_said(self):
        cloud = good_cloud()
        del cloud.aws[FAKE_IDS['aws-c']]
        found, notes = ds.readings(fleet(), IDS, cloud)
        self.assertNotIn('aws-c', found)
        self.assertTrue(any('aws-c' in n and 'no longer has' in n for n in notes), notes)

    def test_a_cloud_that_cannot_be_read_leaves_the_others_alone(self):
        found, notes = ds.readings(fleet(), IDS, Cloud(good_cloud().aws, good_cloud().gcp, fail={'us-east-2', 'gcloud'}))
        self.assertEqual(sorted(found), ['aws-a', 'aws-b'])
        self.assertTrue(any('aws-c' in n for n in notes) and any('gcp-d' in n for n in notes), notes)


class Changes(unittest.TestCase):
    def found(self):
        return ds.readings(fleet(), IDS, good_cloud())[0]

    def test_new_figures_are_listed_and_would_be_written(self):
        lines, todo = ds.changes(fleet(), self.found())
        self.assertEqual(sorted(todo), [('aws-a', 9.0), ('aws-b', 10.5), ('aws-c', 8.0), ('gcp-d', 2.0)])
        self.assertTrue(all(l.startswith('NEW') for l in lines), lines)

    def test_a_size_that_differs_is_reported_and_left_for_a_person(self):
        f = fleet()
        f['disks']['frozen'][0]['size_gb'] = 40
        lines, todo = ds.changes(f, self.found())
        self.assertTrue(any(l.startswith('DIFF aws-a') and 'size_gb' in l for l in lines), lines)

    def test_more_data_than_the_disk_is_not_written(self):
        found = self.found()
        found['aws-a']['stored_gb'] = 31.0
        lines, todo = ds.changes(fleet(), found)
        self.assertNotIn('aws-a', [a for a, _ in todo])
        self.assertTrue(any(l.startswith('DIFF aws-a') for l in lines), lines)

    def test_a_disk_not_read_keeps_what_the_file_has(self):
        f = fleet()
        f['disks']['frozen'][0]['stored_gb'] = 7.0
        found = self.found()
        del found['aws-a']
        lines, todo = ds.changes(f, found)
        self.assertNotIn('aws-a', [a for a, _ in todo])
        self.assertTrue(any('aws-a: not read (file keeps 7.0)' in l for l in lines), lines)

    def test_apply_records_the_data_and_the_day(self):
        _, todo = ds.changes(fleet(), self.found())
        out = ds.apply(fleet(), todo, '2026-12-25')
        d = {x['alias']: x for x in out['disks']['frozen']}
        self.assertEqual((d['aws-b']['stored_gb'], d['aws-b']['stored_on']), (10.5, '2026-12-25'))


class Main(unittest.TestCase):
    def run_main(self, argv, cloud):
        with tempfile.TemporaryDirectory() as tmp:
            ids = os.path.join(tmp, 'ids.json')
            with open(ids, 'w') as f:
                json.dump(IDS, f)
            out = io.StringIO()
            saved = []
            with mock.patch.object(ds.check_nodes, 'load_disks', return_value=fleet()), \
                    mock.patch.object(ds, 'save', side_effect=saved.append), contextlib.redirect_stdout(out):
                rc = ds.main(['--ids', ids] + argv, run=cloud, today='2026-12-25')
        return rc, out.getvalue(), saved

    def test_without_write_nothing_is_written(self):
        rc, out, saved = self.run_main([], good_cloud())
        self.assertEqual((rc, saved), (0, []))
        self.assertIn('read 4 of 4; nothing was changed', out)

    def test_write_saves_every_figure_and_says_what_to_run_next(self):
        rc, out, saved = self.run_main(['--write'], good_cloud())
        self.assertEqual(rc, 0)
        self.assertEqual(len(saved), 1)
        self.assertEqual({d['alias']: d['stored_gb'] for d in saved[0]['disks']['frozen']},
                         {'aws-a': 9.0, 'aws-b': 10.5, 'aws-c': 8.0, 'gcp-d': 2.0})
        self.assertIn('check_fleet.py --write', out)

    def test_no_cloud_id_is_ever_printed(self):
        _, out, _ = self.run_main(['--write'], Cloud(fail={'us-east-2', 'gcloud'}))
        for i in FAKE_IDS.values():
            self.assertNotIn(i, out)
        rc, out, _ = self.run_main([], good_cloud())
        for i in FAKE_IDS.values():
            self.assertNotIn(i, out)

    def test_nothing_read_writes_nothing(self):
        rc, out, saved = self.run_main(['--write'], Cloud(fail={'us-east-1', 'us-east-2', 'gcloud'}))
        self.assertEqual((rc, saved), (1, []))

    def test_a_missing_id_file_is_a_clear_error(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = ds.main(['--ids', os.path.join(tempfile.gettempdir(), 'no-such-ids-file.json')], run=good_cloud())
        self.assertEqual(rc, 2)
        self.assertIn('lives on the laptop only', err.getvalue())


if __name__ == '__main__':
    unittest.main()
