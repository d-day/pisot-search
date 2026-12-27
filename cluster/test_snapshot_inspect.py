"""Tests for cluster/snapshot_inspect.py on a made-up mounted disk and a made-up ledger. No mount, no sudo, no cloud."""
import contextlib
import gzip
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import snapshot_inspect as si  # noqa: E402

SECRET = 'SECRET-TOKEN-DO-NOT-COPY'


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def row(case, t, delta, L, q=0, surv=0):
    return {'case': case, 't': t, 'delta': delta, 'L': L, 'Q_count': q, 'survivors': [[1, 2]] * surv, 'stderr': 'x'}


def write_jsonl(path, rows, extra=()):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        for r in rows:
            f.write(json.dumps(r) + '\n')
        for x in extra:
            f.write(x + '\n')


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.code = os.path.join(self.tmp, 'code')
        self.disk = os.path.join(self.tmp, 'disk')
        pipe = os.path.join(self.code, 'muse-resume', 'pipeline')
        write_jsonl(os.path.join(pipe, 'q_search_results.jsonl'), [row('A', 12, 0, 2), row('A', 12, 0, 3, q=4, surv=2)])
        gz = os.path.join(pipe, 'ledger', 't13', 'A_13_d0_L5.json.gz')
        os.makedirs(os.path.dirname(gz))
        with gzip.open(gz, 'wt', encoding='utf-8') as f:
            f.write(json.dumps(row('A', 13, 0, 5, surv=1)) + '\n')
        self.pipe_on_disk = os.path.join(self.disk, 'var', 'lib', 'pisot', 'data', 'pipeline')
        os.makedirs(self.disk)

    def inspect(self, **kw):
        return si.inspect_tree(self.disk, si.ledger_rows(self.code), **kw)


class Ledger(Base):
    def test_the_ledger_is_the_results_file_plus_the_gzip_cells(self):
        self.assertEqual(si.ledger_rows(self.code), {('A', 12, 0, 2): (0, 0), ('A', 12, 0, 3): (4, 2), ('A', 13, 0, 5): (0, 1)})


class Results(Base):
    def test_rows_are_counted_as_same_differing_missing_and_unreadable(self):
        write_jsonl(os.path.join(self.pipe_on_disk, 'q_search_results.jsonl'),
                    [row('A', 12, 0, 2), row('A', 12, 0, 3, q=9, surv=2), row('B', 13, 1, 4)], extra=['{not json', '{"case": "A"}'])
        rep = self.inspect()
        f = rep['results_files'][0]
        self.assertEqual((f['rows'], f['in_ledger_same'], f['in_ledger_differ'], f['not_in_ledger'], f['unreadable']), (5, 1, 1, 1, 2))
        self.assertEqual(f['not_in_ledger_cells'], [['B', 13, 1, 4]])
        self.assertEqual(f['path'], '/var/lib/pisot/data/pipeline/q_search_results.jsonl')

    def test_a_snapshot_whose_rows_are_all_in_the_ledger_is_covered(self):
        write_jsonl(os.path.join(self.pipe_on_disk, 'q_search_results.jsonl'), [row('A', 12, 0, 2), row('A', 13, 0, 5, surv=1)])
        self.assertTrue(si.verdict(self.inspect()).startswith('COVERED'))

    def test_a_row_the_ledger_lacks_is_for_a_person_never_covered(self):
        write_jsonl(os.path.join(self.pipe_on_disk, 'q_search_results.jsonl'), [row('A', 12, 0, 2), row('B', 13, 1, 4)])
        v = si.verdict(self.inspect())
        self.assertTrue(v.startswith('READ BY A PERSON'), v)
        self.assertIn('1 result rows not in the ledger', v)

    def test_an_unreadable_line_alone_is_not_covered(self):
        write_jsonl(os.path.join(self.pipe_on_disk, 'q_search_results.jsonl'), [row('A', 12, 0, 2)], extra=['oops'])
        self.assertTrue(si.verdict(self.inspect()).startswith('READ BY A PERSON'))

    def test_no_results_file_at_all_is_reported_as_none_found(self):
        os.makedirs(os.path.join(self.disk, 'etc'))
        rep = self.inspect()
        self.assertEqual(rep['results_files'], [])
        self.assertIn('* none found', si.markdown(rep, 'x'))


class Checkpoints(Base):
    def test_checkpoint_cells_say_whether_the_ledger_has_them(self):
        ck = os.path.join(self.pipe_on_disk, 'q_search_checkpoint')
        os.makedirs(os.path.join(ck, 'qparts_A_t12_d0_L2'))
        for name, text in (('split_A_t12_d0_L2.json', 'aaaa'), ('split_A_t12_d1_L9.json', 'bb'), ('qparts_A_t12_d1_L9.txt', 'c'),
                           ('qparts_A_t12_d0_L2/abc.txt', '')):
            with open(os.path.join(ck, name), 'w') as f:
                f.write(text)
        d = self.inspect()['checkpoint_dirs'][0]
        by = {tuple(c['cell']): c for c in d['cells']}
        self.assertTrue(by[('A', 12, 0, 2)]['in_ledger'])
        self.assertFalse(by[('A', 12, 1, 9)]['in_ledger'])
        self.assertEqual((by[('A', 12, 1, 9)]['files'], by[('A', 12, 1, 9)]['bytes']), (2, 3))
        self.assertEqual(d['cells_not_in_ledger'], 1)
        self.assertIn('checkpoint cells the ledger lacks', si.verdict(self.inspect()))


class Walk(Base):
    def test_an_unfinished_walk_is_undecided_never_covered(self):
        write_jsonl(os.path.join(self.pipe_on_disk, 'q_search_results.jsonl'), [row('A', 12, 0, 2)])
        ticks = iter(range(0, 1000, 100))
        rep = self.inspect(max_seconds=150, clock=lambda: next(ticks))
        self.assertFalse(rep['complete'])
        self.assertTrue(si.verdict(rep).startswith('UNDECIDED'))

    def test_folder_sizes_group_three_levels_deep_and_hide_secret_folders(self):
        for rel, n in (('var/lib/pisot/data/a.bin', 5000), ('var/lib/apt/x.bin', 9000), ('home/ubuntu/.ssh/key', 7000)):
            p = os.path.join(self.disk, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, 'wb') as f:
                f.write(b'x' * n)
        names = [b['path'] for b in self.inspect()['biggest_folders']]
        self.assertIn('/var/lib/pisot', names)
        self.assertIn('/var/lib/apt', names)
        self.assertFalse([n for n in names if '.ssh' in n], names)


class Report(Base):
    def test_the_report_never_holds_the_content_of_any_file(self):
        write_jsonl(os.path.join(self.pipe_on_disk, 'q_search_results.jsonl'), [row('A', 12, 0, 2)])
        for rel in ('etc/pisot/node.env', 'home/ubuntu/.ssh/authorized_keys', 'home/ubuntu/.aws/credentials'):
            p = os.path.join(self.disk, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, 'w') as f:
                f.write(SECRET)
        out = os.path.join(self.tmp, 'out')
        with contextlib.redirect_stdout(io.StringIO()):
            rc = si.main(['--out', out, '--code', self.code, '--mount-root', self.disk, '--alias', 'aws-x-archive'])
        self.assertEqual(rc, 0)
        for name in ('report.json', 'report.md'):
            text = read(os.path.join(out, name))
            self.assertNotIn(SECRET, text)
        self.assertIn('# Snapshot inspection: `aws-x-archive`', read(os.path.join(out, 'report.md')))

    def test_main_mounts_and_always_unmounts(self):
        calls = []

        def fake(verb):
            calls.append(verb)
            return 0, [self.disk], ''
        out = os.path.join(self.tmp, 'out')
        with mock.patch.object(si, 'sudo_helper', fake), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(si.main(['--out', out, '--code', self.code]), 0)
        self.assertEqual(calls, ['mount', 'umount'])

    def test_it_unmounts_even_when_the_look_fails(self):
        calls = []

        def fake(verb):
            calls.append(verb)
            return 0, [self.disk], ''
        with mock.patch.object(si, 'sudo_helper', fake), mock.patch.object(si, 'inspect_tree', side_effect=OSError('disk error')), \
                contextlib.redirect_stdout(io.StringIO()):
            rc = si.main(['--out', os.path.join(self.tmp, 'out'), '--code', self.code])
        self.assertEqual((rc, calls), (1, ['mount', 'umount']))
        self.assertIn('UNDECIDED', read(os.path.join(self.tmp, 'out', 'report.md')))

    def test_a_refused_mount_is_a_failed_run_with_a_hint_and_no_umount(self):
        calls = []

        def fake(verb):
            calls.append(verb)
            return 2, [''], 'refused: expected exactly one disk'
        out = os.path.join(self.tmp, 'out')
        with mock.patch.object(si, 'sudo_helper', fake), contextlib.redirect_stdout(io.StringIO()):
            rc = si.main(['--out', out, '--code', self.code])
        self.assertEqual((rc, calls), (1, ['mount']))
        self.assertIn('snapshot_mount_setup.sh', read(os.path.join(out, 'report.md')))

    def test_a_stop_request_unmounts_and_exits_75(self):
        calls = []

        def fake(verb):
            calls.append(verb)
            return 0, [self.disk], ''
        with mock.patch.object(si, 'sudo_helper', fake), mock.patch.object(si, 'inspect_tree', side_effect=si.Stopped()), \
                contextlib.redirect_stdout(io.StringIO()):
            rc = si.main(['--out', os.path.join(self.tmp, 'out'), '--code', self.code])
        self.assertEqual((rc, calls), (75, ['mount', 'umount']))


if __name__ == '__main__':
    unittest.main()
