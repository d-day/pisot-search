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


def touch(path, text=''):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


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
        self.results = os.path.join(self.pipe_on_disk, 'q_search_results.jsonl')
        os.makedirs(self.disk)

    def inspect(self, **kw):
        return si.inspect_tree(self.disk, si.ledger_rows(self.code), **kw)

    def verdict(self, **kw):
        return si.verdict(self.inspect(**kw))


class Ledger(Base):
    def test_the_ledger_is_the_results_file_plus_the_gzip_cells(self):
        led = si.ledger_rows(self.code)
        self.assertEqual(set(led), {('A', 12, 0, 2), ('A', 12, 0, 3), ('A', 13, 0, 5)})
        self.assertEqual(led[('A', 12, 0, 3)][:2], (4, 2))


class Results(Base):
    def test_rows_are_counted_as_same_differing_missing_and_unreadable(self):
        write_jsonl(self.results, [row('A', 12, 0, 2), row('A', 12, 0, 3, q=9, surv=2), row('B', 13, 1, 4)],
                    extra=['{not json', '{"case": "A"}'])
        f = self.inspect()['results_files'][0]
        self.assertEqual((f['rows'], f['in_ledger_same'], f['in_ledger_differ'], f['not_in_ledger'], f['unreadable']), (5, 1, 1, 1, 2))
        self.assertEqual(f['not_in_ledger_cells'], [['B', 13, 1, 4]])
        self.assertEqual(f['path'], '/var/lib/pisot/data/pipeline/q_search_results.jsonl')

    def test_a_snapshot_whose_rows_are_all_in_the_ledger_is_covered(self):
        write_jsonl(self.results, [row('A', 12, 0, 2), row('A', 13, 0, 5, surv=1)])
        self.assertTrue(self.verdict().startswith('COVERED'))

    def test_a_row_the_ledger_lacks_is_for_a_person_never_covered(self):
        write_jsonl(self.results, [row('A', 12, 0, 2), row('B', 13, 1, 4)])
        v = self.verdict()
        self.assertTrue(v.startswith('READ BY A PERSON'), v)
        self.assertIn('1 result rows not in the ledger', v)

    def test_same_counts_but_different_survivors_is_not_covered(self):
        other = row('A', 12, 0, 3, q=4, surv=2)
        other['survivors'] = [[9, 9], [8, 8]]
        write_jsonl(self.results, [row('A', 12, 0, 2), other])
        v = self.verdict()
        self.assertTrue(v.startswith('READ BY A PERSON'), v)
        self.assertIn('1 that differ', v)

    def test_an_unreadable_line_alone_is_not_covered(self):
        write_jsonl(self.results, [row('A', 12, 0, 2)], extra=['oops'])
        self.assertTrue(self.verdict().startswith('READ BY A PERSON'))

    def test_odd_rows_are_counted_as_unreadable_and_never_crash_the_run(self):
        bad = ['{"case": ["A"], "t": 12, "delta": 0, "L": 2}', '{"case": "A", "t": "12", "delta": 0, "L": 2}',
               '{"case": "A", "t": true, "delta": 0, "L": 2}', '[1, 2]', '"text"', '{"case": "Z", "t": 1, "delta": 0, "L": 2}',
               '{"case": "A", "t": 12, "delta": 0, "L": 2, "survivors": 5}']
        write_jsonl(self.results, [], extra=bad)
        f = self.inspect()['results_files'][0]
        self.assertEqual((f['rows'], f['unreadable'] + f['in_ledger_differ']), (7, 7))

    def test_other_results_like_files_are_listed_and_stop_a_covered_verdict(self):
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        touch(os.path.join(self.pipe_on_disk, 'q_search_results_tr2.jsonl'), '{}\n')
        touch(os.path.join(self.disk, 'home', 'x', 'unwind-e1-2026-12-20.tar.gz'), 'x')
        rep = self.inspect()
        self.assertEqual(rep['other_files_count'], 2)
        self.assertTrue(si.verdict(rep).startswith('READ BY A PERSON'))
        self.assertIn('Other results-like files', si.markdown(rep, 'x'))


class Undecided(Base):
    def test_an_empty_disk_is_undecided_not_covered(self):
        os.makedirs(os.path.join(self.disk, 'etc'))
        v = self.verdict()
        self.assertTrue(v.startswith('UNDECIDED: nothing recognisable'), v)

    def test_a_folder_that_could_not_be_read_makes_it_undecided(self):
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        real_walk = os.walk

        def walk_with_a_denied_folder(top, followlinks=False, onerror=None):
            if onerror:
                onerror(PermissionError(13, 'Permission denied', os.path.join(self.disk, 'home', 'ubuntu')))
            return real_walk(top, followlinks=followlinks, onerror=onerror)
        with mock.patch.object(si.os, 'walk', walk_with_a_denied_folder):
            rep = self.inspect()
        self.assertEqual(rep['unreadable_count'], 1)
        self.assertEqual(rep['unreadable'], ['/home/ubuntu'])
        self.assertTrue(si.verdict(rep).startswith('UNDECIDED: 1 folders or files could not be read'), si.verdict(rep))
        self.assertIn('## Could not be read', si.markdown(rep, 'x'))

    def test_an_unfinished_walk_is_undecided_never_covered(self):
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        ticks = iter(range(0, 1000, 100))
        rep = self.inspect(max_seconds=150, clock=lambda: next(ticks))
        self.assertFalse(rep['complete'])
        self.assertTrue(si.verdict(rep).startswith('UNDECIDED'))

    def test_a_journal_that_needed_replaying_is_undecided(self):
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        for state in ('yes', 'unknown'):
            with self.subTest(state):
                rep = dict(self.inspect(), journal_recovery=state)
                self.assertTrue(si.verdict(rep).startswith('UNDECIDED: the disk\'s journal'), si.verdict(rep))
        self.assertTrue(si.verdict(dict(self.inspect(), journal_recovery='no')).startswith('COVERED'))


class Checkpoints(Base):
    def test_checkpoint_cells_say_whether_the_ledger_has_them(self):
        ck = os.path.join(self.pipe_on_disk, 'q_search_checkpoint')
        for name, text in (('split_A_t12_d0_L2.json', 'aaaa'), ('split_A_t12_d1_L9.json', 'bb'), ('qparts_A_t12_d1_L9.txt', 'c'),
                           ('qparts_A_t12_d0_L2/abc.txt', '')):
            touch(os.path.join(ck, name), text)
        d = self.inspect()['checkpoint_dirs'][0]
        by = {tuple(c['cell']): c for c in d['cells']}
        self.assertTrue(by[('A', 12, 0, 2)]['in_ledger'])
        self.assertFalse(by[('A', 12, 1, 9)]['in_ledger'])
        self.assertEqual((by[('A', 12, 1, 9)]['files'], by[('A', 12, 1, 9)]['bytes']), (2, 3))
        self.assertEqual(d['cells_not_in_ledger'], 1)
        self.assertIn('checkpoint cells the ledger lacks', self.verdict())

    def test_the_ckpt_file_names_the_search_writes_are_recognised(self):
        touch(os.path.join(self.pipe_on_disk, 'q_search_checkpoint', 'ckpt_B_t13_d1_L8.json'), '{}')
        d = self.inspect()['checkpoint_dirs'][0]
        self.assertEqual([c['cell'] for c in d['cells']], [['B', 13, 1, 8]])
        self.assertTrue(self.verdict().startswith('READ BY A PERSON'))

    def test_files_of_an_unknown_kind_in_a_checkpoint_folder_are_not_ignored(self):
        ck = os.path.join(self.pipe_on_disk, 'q_search_checkpoint')
        touch(os.path.join(ck, 'split_A_t12_d0_L2.json'), 'x')
        touch(os.path.join(ck, 'mystery.dat'), 'x')
        touch(os.path.join(ck, 'q_t12_L6_c19_1_B0_tr2_v1.txt'), 'x')    # a known piece file: fine
        touch(os.path.join(ck, '.tmp_abc.part'), 'x')                    # a temporary file: fine
        d = self.inspect()['checkpoint_dirs'][0]
        self.assertEqual(d['unmatched_files'], 1)
        self.assertTrue(self.verdict().startswith('READ BY A PERSON'))


class Links(Base):
    def make_link(self, target, link):
        os.makedirs(os.path.dirname(link), exist_ok=True)
        try:
            os.symlink(target, link, target_is_directory=os.path.isdir(target))
        except (OSError, NotImplementedError):
            self.skipTest('this platform cannot make symbolic links')

    def test_a_link_to_the_running_node_is_not_followed_and_is_listed(self):
        outside = os.path.join(self.tmp, 'running-node', 'q_search_checkpoint')
        touch(os.path.join(outside, 'split_B_t13_d1_L8.json'), 'x')
        self.make_link(outside, os.path.join(self.pipe_on_disk, 'q_search_checkpoint'))
        rep = self.inspect()
        self.assertEqual(rep['checkpoint_dirs'], [])
        self.assertEqual(rep['links_skipped_count'], 1)
        self.assertTrue(self.verdict().startswith('READ BY A PERSON'))

    def test_a_results_file_that_is_a_link_is_not_read(self):
        outside = os.path.join(self.tmp, 'elsewhere.jsonl')
        write_jsonl(outside, [row('A', 12, 0, 2)])
        self.make_link(outside, self.results)
        rep = self.inspect()
        self.assertEqual(rep['results_files'], [])
        self.assertEqual(rep['links_skipped_count'], 1)


class Walk(Base):
    def test_folder_sizes_group_three_levels_deep_and_hide_secret_folders(self):
        for rel, n in (('var/lib/pisot/data/a.bin', 5000), ('var/lib/apt/x.bin', 9000), ('home/ubuntu/.ssh/key', 7000)):
            touch(os.path.join(self.disk, rel), 'x' * n)
        names = [b['path'] for b in self.inspect()['biggest_folders']]
        self.assertIn('/var/lib/pisot', names)
        self.assertIn('/var/lib/apt', names)
        self.assertFalse([n for n in names if '.ssh' in n], names)


class Report(Base):
    def run_main(self, *extra):
        out = os.path.join(self.tmp, 'out')
        with contextlib.redirect_stdout(io.StringIO()):
            rc = si.main(['--out', out, '--code', self.code, *extra])
        return rc, out

    def test_the_report_never_holds_the_content_of_any_file(self):
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        for rel in ('etc/pisot/node.env', 'home/ubuntu/.ssh/authorized_keys', 'home/ubuntu/.aws/credentials'):
            touch(os.path.join(self.disk, rel), SECRET)
        rc, out = self.run_main('--mount-root', self.disk, '--alias', 'aws-x-archive')
        self.assertEqual(rc, 0)
        for name in ('report.json', 'report.md'):
            self.assertNotIn(SECRET, read(os.path.join(out, name)))
        self.assertIn('# Snapshot inspection: `aws-x-archive`', read(os.path.join(out, 'report.md')))

    def test_a_secret_inside_a_results_row_does_not_reach_the_report(self):
        evil = {'case': SECRET, 't': SECRET, 'delta': 0, 'L': 2, 'Q_count': SECRET, 'survivors': [SECRET], 'stderr': SECRET}
        evil2 = dict(row('B', 13, 1, 4), survivors=[[SECRET]], stderr=SECRET, extra=SECRET)
        write_jsonl(self.results, [evil, evil2, row('A', 12, 0, 2)], extra=[SECRET, '{"case": "' + SECRET + '"}'])
        touch(os.path.join(self.pipe_on_disk, 'q_search_checkpoint', f'split_A_t12_d1_L9_{SECRET}.json'), SECRET)
        rc, out = self.run_main('--mount-root', self.disk)
        self.assertEqual(rc, 0)
        for name in ('report.json', 'report.md'):
            self.assertNotIn(SECRET, read(os.path.join(out, name)), name)

    def test_the_disk_size_is_checked_against_the_expected_one(self):
        fake = lambda verb: (0, [json.dumps({'mount': self.disk, 'device': '/dev/x', 'disk_bytes': 30 * 2 ** 30, 'recovery': 'no'})], '')
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        with mock.patch.object(si, 'sudo_helper', fake):
            _, out = self.run_main('--expect-gb', '100')
        self.assertIn('UNDECIDED: the disk is 30.00 GB but 100 GB was expected', read(os.path.join(out, 'report.md')))
        with mock.patch.object(si, 'sudo_helper', fake):
            _, out = self.run_main('--expect-gb', '30')
        self.assertIn('**COVERED', read(os.path.join(out, 'report.md')))


class Mounting(Base):
    def helper(self, mount_rc=0, umount_rc=0, mount_effect=None, recovery='no', size=100 * 2 ** 30):
        calls = []

        def fake(verb):
            calls.append(verb)
            if verb == 'mount':
                if mount_effect:
                    raise mount_effect
                return mount_rc, [json.dumps({'mount': self.disk, 'device': '/dev/x', 'disk_bytes': size, 'recovery': recovery})] if mount_rc == 0 else [''], \
                    '' if mount_rc == 0 else 'refused: expected exactly one disk'
            return umount_rc, [], '' if umount_rc == 0 else 'umount failed: busy'
        return fake, calls

    def run_main(self, fake, *extra):
        out = os.path.join(self.tmp, 'out')
        with mock.patch.object(si, 'sudo_helper', fake), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = si.main(['--out', out, '--code', self.code, *extra])
        return rc, out

    def test_it_clears_a_leftover_first_then_mounts_and_always_unmounts(self):
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        fake, calls = self.helper()
        rc, _ = self.run_main(fake)
        self.assertEqual((rc, calls), (0, ['umount', 'mount', 'umount']))

    def test_it_unmounts_even_when_the_look_fails(self):
        fake, calls = self.helper()
        with mock.patch.object(si, 'inspect_tree', side_effect=OSError('disk error')):
            rc, out = self.run_main(fake)
        self.assertEqual((rc, calls[-1]), (1, 'umount'))
        self.assertIn('UNDECIDED', read(os.path.join(out, 'report.md')))

    def test_a_refused_mount_is_a_failed_run_with_a_hint_and_still_tries_to_unmount(self):
        fake, calls = self.helper(mount_rc=2)
        rc, out = self.run_main(fake)
        self.assertEqual((rc, calls[-1]), (1, 'umount'))
        self.assertIn('snapshot_mount_setup.sh', read(os.path.join(out, 'report.md')))

    def test_a_stop_during_the_mount_itself_still_unmounts(self):
        fake, calls = self.helper(mount_effect=si.Stopped())
        rc, _ = self.run_main(fake)
        self.assertEqual((rc, calls), (75, ['umount', 'mount', 'umount']))

    def test_a_stop_request_exits_75(self):
        fake, calls = self.helper()
        with mock.patch.object(si, 'inspect_tree', side_effect=si.Stopped()):
            rc, _ = self.run_main(fake)
        self.assertEqual((rc, calls[-1]), (75, 'umount'))

    def test_a_disk_that_will_not_unmount_fails_the_job_and_says_so(self):
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        fake, _ = self.helper(umount_rc=1)
        rc, out = self.run_main(fake)
        self.assertEqual(rc, 1)
        text = read(os.path.join(out, 'report.md'))
        self.assertIn('STILL MOUNTED', text)
        self.assertIn('**UNDECIDED', text)

    def test_the_helpers_journal_answer_reaches_the_verdict(self):
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        fake, _ = self.helper(recovery='yes')
        _, out = self.run_main(fake)
        self.assertIn('UNDECIDED: the disk\'s journal still needed replaying', read(os.path.join(out, 'report.md')))

    def test_an_answer_the_program_cannot_read_is_a_clean_failure(self):
        fake = lambda verb: (0, ['not json'], '')
        rc, out = self.run_main(fake)
        self.assertEqual(rc, 1)
        self.assertIn('the mount helper gave an answer this program could not read', read(os.path.join(out, 'report.md')))


if __name__ == '__main__':
    unittest.main()
