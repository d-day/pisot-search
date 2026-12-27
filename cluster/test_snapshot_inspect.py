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
                rep = dict(self.inspect(), device='/dev/x', journal_recovery=state)
                self.assertTrue(si.verdict(rep).startswith('UNDECIDED: the disk\'s journal'), si.verdict(rep))
        self.assertTrue(si.verdict(dict(self.inspect(), device='/dev/x', journal_recovery='no')).startswith('COVERED'))
        self.assertTrue(si.verdict(dict(self.inspect(), device='/dev/x')).startswith('UNDECIDED'), 'a missing answer is unknown, not no')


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


class CloseVariants(Base):
    """Disks that hold nothing usable, or hold it where this tool does not look, must never be COVERED."""

    def test_only_an_empty_checkpoint_folder(self):
        os.makedirs(os.path.join(self.pipe_on_disk, 'q_search_checkpoint'))
        self.assertTrue(self.verdict().startswith('UNDECIDED: nothing recognisable'), self.verdict())

    def test_only_a_zero_byte_results_file(self):
        touch(self.results, '')
        self.assertTrue(self.verdict().startswith('UNDECIDED: nothing recognisable'), self.verdict())

    def test_a_checkpoint_folder_of_only_links_is_not_covered(self):
        ck = os.path.join(self.pipe_on_disk, 'q_search_checkpoint')
        touch(os.path.join(self.tmp, 'elsewhere', 'split_A_t12_d0_L2.json'), 'x')
        os.makedirs(ck)
        try:
            os.symlink(os.path.join(self.tmp, 'elsewhere', 'split_A_t12_d0_L2.json'), os.path.join(ck, 'split_A_t12_d0_L2.json'))
            os.symlink(os.path.join(self.tmp, 'elsewhere'), os.path.join(ck, 'qparts_A_t12_d0_L2'), target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest('this platform cannot make symbolic links')
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        v = self.verdict()
        self.assertTrue(v.startswith('READ BY A PERSON'), v)

    def test_other_named_checkpoint_folders_and_results_files_are_listed(self):
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        os.makedirs(os.path.join(self.pipe_on_disk, 'q_search_checkpoint_tr3'))
        touch(os.path.join(self.pipe_on_disk, 'q_search_results.jsonl.bak'), '{}')
        touch(os.path.join(self.disk, 'home', 'x', 'recert_results.jsonl'), '{}')
        rep = self.inspect()
        self.assertEqual(rep['other_files_count'], 3)
        self.assertTrue(si.verdict(rep).startswith('READ BY A PERSON'))

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'needs a named pipe')
    def test_a_named_pipe_called_results_is_never_opened(self):
        os.makedirs(self.pipe_on_disk)
        os.mkfifo(self.results)
        rep = self.inspect()                          # would hang forever if it were opened
        self.assertEqual(rep['results_files'], [])
        self.assertEqual(rep['other_files_count'], 1)

    def test_the_undecided_line_still_says_what_was_found(self):
        write_jsonl(self.results, [row('A', 12, 0, 2), row('B', 13, 1, 4)])
        real_walk = os.walk

        def denied(top, followlinks=False, onerror=None):
            onerror(PermissionError(13, 'denied', os.path.join(self.disk, 'home', 'ubuntu')))
            return real_walk(top, followlinks=followlinks, onerror=onerror)
        with mock.patch.object(si.os, 'walk', denied):
            v = si.verdict(self.inspect())
        self.assertTrue(v.startswith('UNDECIDED'))
        self.assertIn('1 result rows not in the ledger', v)

    def test_root_only_folders_are_listed_but_do_not_block(self):
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        real_walk = os.walk

        def denied(top, followlinks=False, onerror=None):
            for d in ('root', 'lost+found'):
                onerror(PermissionError(13, 'denied', os.path.join(self.disk, d)))
            return real_walk(top, followlinks=followlinks, onerror=onerror)
        with mock.patch.object(si.os, 'walk', denied):
            rep = self.inspect()
        self.assertEqual(rep['unreadable_count'], 0)
        self.assertEqual(rep['root_only_skipped'], ['/lost+found', '/root'])
        self.assertTrue(si.verdict(rep).startswith('COVERED'))
        self.assertIn('System paths the job may not enter', si.markdown(rep, 'x'))

    @unittest.skipIf(sys.platform == 'win32' or (hasattr(os, 'geteuid') and os.geteuid() == 0), 'needs a real folder only another user can enter')
    def test_a_real_unreadable_folder_makes_it_undecided(self):
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        locked = os.path.join(self.disk, 'home', 'ubuntu')
        touch(os.path.join(locked, 'pisot-search', 'q_search_results.jsonl'), json.dumps(row('B', 13, 1, 4)) + '\n')
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o755)
        v = self.verdict()
        self.assertTrue(v.startswith('UNDECIDED'), v)


class SystemFolders(Base):
    """Which folders the pisot user could not enter are set aside as root's system space, and which block the verdict."""
    E1_UNREADABLE = ['/tmp/snap-private-tmp', '/home/ubuntu', '/var/log/private', '/var/log/chrony', '/var/log/unattended-upgrades',
                     '/var/log/amazon', '/var/spool/rsyslog', '/var/spool/cron/crontabs', '/var/lib/apt/lists/partial',
                     '/var/lib/polkit-1', '/var/lib/chrony', '/var/lib/udisks2', '/var/lib/snapd/void', '/var/lib/snapd/cookie',
                     '/var/lib/update-notifier/package-data-downloads/partial', '/var/lib/amazon', '/var/cache/apt/archives/partial',
                     '/var/cache/ldconfig', '/var/cache/pollinate', '/var/cache/private', '/var/cache/apparmor/f6da0254.0',
                     '/etc/credstore.encrypted', '/etc/credstore',
                     '/etc/polkit-1/rules.d', '/etc/sudoers.d', '/etc/multipath', '/var/lib/ubuntu-advantage/apt-esm/var/lib/apt/lists/partial']
    E1_OWNERS = {'/home/ubuntu': 1000, '/var/log/chrony': 110, '/var/spool/rsyslog': 102, '/var/lib/apt/lists/partial': 42,
                 '/var/lib/chrony': 110, '/var/lib/update-notifier/package-data-downloads/partial': 42,
                 '/var/lib/ubuntu-advantage/apt-esm/var/lib/apt/lists/partial': 42, '/var/cache/apt/archives/partial': 42,
                 '/var/cache/pollinate': 106}

    def denied_run(self, denied, owners=None):
        """Inspect a disk with a good results file where the walk is denied entry to `denied`; owners maps path to uid (default root)."""
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        real_walk = os.walk
        owners = owners or {}

        def walk(top, followlinks=False, onerror=None):
            for d in denied:
                onerror(PermissionError(13, 'denied', os.path.join(self.disk, d.lstrip('/'))))
            return real_walk(top, followlinks=followlinks, onerror=onerror)
        uid_of = lambda path: owners.get('/' + os.path.relpath(path, self.disk).replace(os.sep, '/'), 0)
        with mock.patch.object(si.os, 'walk', walk), mock.patch.object(si, 'owner_uid', uid_of):
            return self.inspect()

    def test_root_owned_system_folders_are_set_aside_and_counted(self):
        rep = self.denied_run(['/var/lib/polkit-1', '/var/log/private', '/etc/credstore', '/tmp/snap-private-tmp', '/var/cache/pollinate'])
        self.assertEqual((rep['unreadable_count'], rep['root_only_skipped_count']), (0, 5))
        v = si.verdict(rep)
        self.assertTrue(v.startswith('COVERED'), v)
        self.assertIn('5 system paths the pisot user is not allowed to enter were skipped', v)

    def test_the_same_folder_owned_by_another_user_blocks(self):
        rep = self.denied_run(['/var/lib/polkit-1'], owners={'/var/lib/polkit-1': 1000})
        self.assertEqual((rep['unreadable_count'], rep['root_only_skipped_count']), (1, 0))
        self.assertTrue(si.verdict(rep).startswith('UNDECIDED'))

    def test_places_where_search_output_lives_always_block_even_when_root_owns_them(self):
        for path in ('/home/ubuntu', '/home/ubuntu/pisot-search', '/opt/pisot/src/x', '/var/lib/pisot/data/old', '/srv/data', '/mnt/x', '/data'):
            rep = self.denied_run([path])
            self.assertEqual(rep['unreadable_count'], 1, path)
            self.assertTrue(si.verdict(rep).startswith('UNDECIDED'), path)

    def test_an_unknown_place_or_one_that_cannot_be_looked_at_blocks(self):
        self.assertEqual(self.denied_run(['/weird/place'])['unreadable_count'], 1)
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        with mock.patch.object(si, 'owner_uid', lambda p: None), mock.patch.object(
                si.os, 'walk', lambda top, followlinks=False, onerror=None: (onerror(PermissionError(13, 'denied', os.path.join(self.disk, 'var', 'lib', 'x'))), iter(()))[1]):
            self.assertEqual(self.inspect()['unreadable_count'], 1)

    def test_the_e1_archive_folder_list_leaves_only_the_home_folder_blocking(self):
        rep = self.denied_run(self.E1_UNREADABLE, owners=self.E1_OWNERS)   # owners as in the second E1 report
        self.assertEqual(rep['unreadable'], ['/home/ubuntu'])
        self.assertEqual(rep['root_only_skipped_count'], len(self.E1_UNREADABLE) - 1)
        self.assertTrue(si.verdict(rep).startswith('UNDECIDED: 1 folders or files could not be read'))

    def test_a_service_account_owns_a_listed_folder_and_it_is_set_aside_but_a_login_user_does_not(self):
        for uid, aside in ((0, 1), (42, 1), (110, 1), (999, 1), (1000, 0), (1001, 0), (65534, 0)):
            rep = self.denied_run(['/var/lib/chrony'], owners={'/var/lib/chrony': uid})
            self.assertEqual(rep['root_only_skipped_count'], aside, uid)
            self.assertEqual(rep['unreadable_count'], 1 - aside, uid)

    def test_a_service_account_does_not_make_an_unlisted_folder_safe(self):
        rep = self.denied_run(['/var/lib/foo', '/home/svc'], owners={'/var/lib/foo': 110, '/home/svc': 110})
        self.assertEqual((rep['unreadable_count'], rep['root_only_skipped_count']), (2, 0))

    def test_a_blocking_folder_is_reported_with_its_owner_and_mode(self):
        d = os.path.join(self.disk, 'home', 'ubuntu')
        os.makedirs(d)
        self.assertRegex(si.describe_owner(d), r'^owner uid \d+, mode [0-7]+$')
        self.assertEqual(si.describe_owner(os.path.join(d, 'nope')), 'could not be looked at')
        rep = dict(self.denied_run(['/home/ubuntu'], owners={'/home/ubuntu': 1000}))
        self.assertIn('/home/ubuntu', rep['unreadable_info'])
        self.assertIn('owner uid', si.markdown(rep, 'x'))

    def test_the_old_named_folders_are_still_set_aside_without_an_owner(self):
        rep = self.denied_run(['/root', '/lost+found', '/etc/ssl/private', '/var/lib/private'], owners={'/root': 1000})
        self.assertEqual((rep['unreadable_count'], rep['root_only_skipped_count']), (0, 4))


    def test_only_a_refusal_of_entry_sets_a_folder_aside(self):
        # An input/output error on a root-owned system folder is a damaged disk, not a locked door.
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        real_walk = os.walk

        def walk(top, followlinks=False, onerror=None):
            onerror(OSError(5, 'input/output error', os.path.join(self.disk, 'var', 'lib', 'polkit-1')))
            return real_walk(top, followlinks=followlinks, onerror=onerror)
        with mock.patch.object(si.os, 'walk', walk), mock.patch.object(si, 'owner_uid', lambda p: 0):
            rep = self.inspect()
        self.assertEqual((rep['unreadable_count'], rep['root_only_skipped_count']), (1, 0))
        self.assertTrue(si.verdict(rep).startswith('UNDECIDED'))

    def test_a_system_folder_not_on_the_list_blocks(self):
        for path in ('/var/lib/foo', '/var/lib/kubelet', '/var/lib/rancher', '/var/lib/mongodb', '/var/lib/redis', '/var/lib/mariadb',
                     '/etc/foo', '/var/log/foo', '/var/cache/foo', '/var/spool/foo', '/var/lib/polkit-2', '/var/lib/chronyx',
                     '/var/lib/apt', '/var/log', '/var/lib'):
            rep = self.denied_run([path])
            self.assertEqual((rep['unreadable_count'], rep['root_only_skipped_count']), (1, 0), path)
            self.assertTrue(si.verdict(rep).startswith('UNDECIDED'), path)

    def test_something_inside_a_listed_system_folder_is_set_aside(self):
        rep = self.denied_run(['/var/lib/polkit-1/localauthority', '/var/cache/apparmor/f6da0254.0'])
        self.assertEqual((rep['unreadable_count'], rep['root_only_skipped_count']), (0, 2))

    def test_names_that_could_hold_search_output_block_even_inside_system_space(self):
        for path in ('/var/lib/pisot-old', '/var/lib/pisotx', '/var/log/pisot', '/etc/pisot', '/var/lib/foo/q_search_results.jsonl',
                     '/var/lib/foo/q_search_checkpoint', '/var/lib/foo/q_search_checkpoint_tr3/x', '/var/cache/recert_results',
                     '/var/lib/foo/unwind-1.tar.gz', '/var/lib/foo/checkpoints', '/root/q_search_results.jsonl',
                     '/var/lib/foo/clusterx-20261201T101010Z.tgz'):
            rep = self.denied_run([path])
            self.assertEqual((rep['unreadable_count'], rep['root_only_skipped_count']), (1, 0), path)
            self.assertTrue(si.verdict(rep).startswith('UNDECIDED'), path)

    def test_places_that_hold_other_programs_data_or_are_not_system_space_block(self):
        for path in ('/var/lib/docker', '/var/lib/docker/overlay2', '/var/lib/containerd', '/var/lib/mysql', '/var/lib/postgresql/14',
                     '/var/lib/libvirt', '/tmp/run1', '/tmp', '/usr/local/pisot', '/usr/local/bin', '/usr/src', '/var/backups',
                     '/var/backups/old', '/var/tmp/x', '/var', '/boot', '/run/x', '/var/crash', '/var/library', '/etc2', '/var/logs'):
            rep = self.denied_run([path])
            self.assertEqual((rep['unreadable_count'], rep['root_only_skipped_count']), (1, 0), path)

    def test_names_the_tool_itself_uses_for_search_output_block(self):
        for path in ('/var/lib/foo/split_A_t12_d0_L9', '/var/cache/surv_B_t13_d1_L8', '/var/lib/foo/qparts_A_t12_d0_L2',
                     '/var/lib/foo/muse-resume', '/var/lib/certs-t15', '/var/lib/t14run', '/var/lib/ckpt_A_t12_d0_L2',
                     '/var/lib/polkit-1/split_A_t12_d0_L9', '/var/cache/apparmor/muse-resume', '/etc/credstore/t14run'):
            rep = self.denied_run([path])
            self.assertEqual((rep['unreadable_count'], rep['root_only_skipped_count']), (1, 0), path)
            self.assertTrue(si.verdict(rep).startswith('UNDECIDED'), path)

    def test_a_read_error_is_not_described_as_a_home_folder_and_shows_its_error(self):
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        real_walk = os.walk

        def walk(top, followlinks=False, onerror=None):
            onerror(OSError(5, 'Input/output error', os.path.join(self.disk, 'var', 'lib', 'apt')))
            return real_walk(top, followlinks=followlinks, onerror=onerror)
        with mock.patch.object(si.os, 'walk', walk), mock.patch.object(si, 'owner_uid', lambda p: 0):
            rep = self.inspect()
        v = si.verdict(rep)
        self.assertNotIn('home folder', v)
        self.assertIn('Input/output error', si.markdown(rep, 'x'))

    def test_systemd_private_temp_folders_are_system_space(self):
        rep = self.denied_run(['/tmp/systemd-private-0123abcd-chronyd.service-xyz', '/var/tmp/systemd-private-0123abcd-x.service-y'])
        self.assertEqual((rep['unreadable_count'], rep['root_only_skipped_count']), (0, 2))

    def test_a_results_file_or_checkpoint_that_cannot_be_opened_is_never_set_aside(self):
        # The same unreadable paths found while comparing a results file or reading a checkpoint always block.
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        bad = os.path.join(self.disk, 'var', 'lib', 'foo')
        ck = os.path.join(self.disk, 'var', 'cache', 'foo', 'q_search_checkpoint')
        touch(os.path.join(bad, 'q_search_results.jsonl'), json.dumps(row('B', 13, 1, 4)) + '\n')
        touch(os.path.join(ck, 'split_B_t13_d1_L8.json'), 'x')
        real_open = open

        def refuse(path, *a, **k):
            if 'foo' in str(path):
                raise PermissionError(13, 'denied', str(path))
            return real_open(path, *a, **k)
        with mock.patch.object(si, 'owner_uid', lambda p: 0), mock.patch('builtins.open', refuse):
            rep = self.inspect()
        self.assertGreaterEqual(rep['unreadable_count'], 1)
        self.assertEqual(rep['root_only_skipped_count'], 0)
        self.assertTrue(si.verdict(rep).startswith('UNDECIDED'))

    def test_every_set_aside_path_is_listed_even_past_the_blocking_cap(self):
        many = [f'/var/lib/polkit-1/svc{i}' for i in range(si.MAX_PATHS_SHOWN + 15)]
        rep = self.denied_run(many)
        self.assertEqual(rep['root_only_skipped_count'], len(many))
        self.assertEqual(len(rep['root_only_skipped']), len(many))
        md = si.markdown(rep, 'x')
        self.assertTrue(all(f'`{p}`' in md for p in many))

    @unittest.skipIf(sys.platform == 'win32', 'ownership is a Linux idea')
    def test_the_real_owner_lookup_reads_the_folders_owner(self):
        d = os.path.join(self.disk, 'var', 'lib', 'x')
        os.makedirs(d)
        self.assertEqual(si.owner_uid(d), os.lstat(d).st_uid)
        self.assertIsNone(si.owner_uid(os.path.join(d, 'nope')))

    def test_the_owner_lookup_does_not_follow_a_link(self):
        # A link to nowhere can still be looked at itself; following it would fail.
        link = os.path.join(self.disk, 'var', 'lib', 'y')
        os.makedirs(os.path.dirname(link))
        try:
            os.symlink(os.path.join(self.tmp, 'missing-target'), link)
        except (OSError, NotImplementedError):
            self.skipTest('this platform cannot make symbolic links')
        self.assertIsNotNone(si.owner_uid(link))

    def test_a_list_longer_than_the_cap_says_how_many_are_left_out(self):
        many = [f'/var/lib/polkit-1/svc{i}' for i in range(si.MAX_SYSTEM_SHOWN + 3)]
        rep = self.denied_run(many)
        self.assertEqual(rep['root_only_skipped_count'], len(many))
        self.assertIn('and 3 more', si.markdown(rep, 'x'))

class Links(Base):
    def make_link(self, target, link):
        os.makedirs(os.path.dirname(link), exist_ok=True)
        try:
            os.symlink(target, link, target_is_directory=os.path.isdir(target))
        except (OSError, NotImplementedError):
            self.skipTest('this platform cannot make symbolic links')

    def test_the_usual_absolute_link_into_the_snapshots_own_data_folder_is_accepted(self):
        # run.sh makes <src>/.../q_search_checkpoint a link to /var/lib/pisot/data/q_search_checkpoint.
        real = os.path.join(self.disk, 'var', 'lib', 'pisot', 'data', 'q_search_checkpoint')
        touch(os.path.join(real, 'split_A_t12_d0_L2.json'), 'x')
        pipe_link = os.path.join(self.disk, 'opt', 'pisot', 'src', 'muse-resume', 'pipeline', 'q_search_checkpoint')
        self.make_link('/var/lib/pisot/data/q_search_checkpoint', pipe_link)
        rep = self.inspect()
        self.assertEqual(rep['links_skipped_count'], 0)
        self.assertEqual(len(rep['checkpoint_dirs']), 1)
        self.assertTrue(self.verdict().startswith('COVERED'), self.verdict())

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

    def good_results_elsewhere(self):
        write_jsonl(os.path.join(self.disk, 'home', 'x', 'q_search_results.jsonl'), [row('A', 12, 0, 2)])

    def test_a_checkpoint_link_to_a_target_that_is_missing_is_not_covered(self):
        # os.walk lists a link to a missing target as a file; it must still be noticed by its name.
        self.good_results_elsewhere()
        self.make_link(os.path.join(self.tmp, 'a-second-disk', 'q_search_checkpoint'), os.path.join(self.pipe_on_disk, 'q_search_checkpoint'))
        rep = self.inspect()
        self.assertEqual(rep['links_skipped_count'], 1)
        self.assertTrue(si.verdict(rep).startswith('READ BY A PERSON'), si.verdict(rep))

    def test_an_absolute_link_to_a_path_that_is_not_in_the_snapshot_is_not_covered(self):
        self.good_results_elsewhere()
        self.make_link('/var/lib/pisot/data/not-on-this-disk', os.path.join(self.pipe_on_disk, 'q_search_checkpoint'))
        self.assertTrue(self.verdict().startswith('READ BY A PERSON'), self.verdict())

    def test_linked_other_checkpoint_and_results_names_are_listed(self):
        self.good_results_elsewhere()
        elsewhere = os.path.join(self.tmp, 'elsewhere')
        os.makedirs(elsewhere)
        touch(os.path.join(elsewhere, 'r.jsonl'), '{}')
        self.make_link(elsewhere, os.path.join(self.pipe_on_disk, 'q_search_checkpoint_tr3'))
        self.make_link(os.path.join(elsewhere, 'r.jsonl'), os.path.join(self.pipe_on_disk, 'q_search_results_tr3.jsonl'))
        rep = self.inspect()
        self.assertEqual(rep['other_files_count'], 2)
        self.assertTrue(si.verdict(rep).startswith('READ BY A PERSON'))


class OddNames(Base):
    def test_an_archive_of_a_checkpoint_folder_is_listed(self):
        write_jsonl(os.path.join(self.disk, 'home', 'x', 'q_search_results.jsonl'), [row('A', 12, 0, 2)])
        touch(os.path.join(self.disk, 'home', 'x', 'q_search_checkpoint.tar.gz'), 'x')
        rep = self.inspect()
        self.assertEqual(rep['other_files_count'], 1)
        self.assertTrue(si.verdict(rep).startswith('READ BY A PERSON'))

    def test_a_plain_file_called_checkpoint_is_listed_not_read(self):
        write_jsonl(os.path.join(self.disk, 'home', 'x', 'q_search_results.jsonl'), [row('A', 12, 0, 2)])
        touch(os.path.join(self.disk, 'home', 'x', 'q_search_checkpoint'), 'x')
        rep = self.inspect()
        self.assertEqual((rep['checkpoint_dirs'], rep['other_files_count']), ([], 1))

    def test_a_results_name_that_is_a_folder_is_listed(self):
        write_jsonl(os.path.join(self.disk, 'home', 'x', 'q_search_results.jsonl'), [row('A', 12, 0, 2)])
        os.makedirs(os.path.join(self.disk, 'home', 'y', 'q_search_results.jsonl'))
        rep = self.inspect()
        self.assertEqual((len(rep['results_files']), rep['other_files_count']), (1, 1))

    def test_covered_says_when_root_only_folders_were_not_read(self):
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        real_walk = os.walk

        def denied(top, followlinks=False, onerror=None):
            onerror(PermissionError(13, 'denied', os.path.join(self.disk, 'root')))
            return real_walk(top, followlinks=followlinks, onerror=onerror)
        with mock.patch.object(si.os, 'walk', denied):
            v = si.verdict(self.inspect())
        self.assertTrue(v.startswith('COVERED'), v)
        self.assertIn('1 system paths the pisot user is not allowed to enter were skipped', v)
        self.assertIn('skipped', v)

    def test_names_that_hold_a_results_name_anywhere_or_in_any_case_are_listed(self):
        write_jsonl(os.path.join(self.disk, 'home', 'x', 'q_search_results.jsonl'), [row('A', 12, 0, 2)])
        odd = ('old_q_search_results.jsonl', '.q_search_results.jsonl.swp', 'backup_q_search_checkpoint.tar.gz',
               'results.jsonl.gz', 'q_search_results', 'Q_search_results.jsonl')
        for i, name in enumerate(odd, 1):
            touch(os.path.join(self.disk, 'home', 'y', name), 'x')
            rep = self.inspect()
            self.assertEqual(rep['other_files_count'], i, name)
            self.assertTrue(si.verdict(rep).startswith('READ BY A PERSON'), name)

    def test_a_listed_link_reports_no_size_of_its_target(self):
        target = os.path.join(self.tmp, 'outside.jsonl')
        touch(target, 'x' * 777)
        link = os.path.join(self.disk, 'home', 'x', 'q_search_results_tr3.jsonl')
        os.makedirs(os.path.dirname(link))
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest('this platform cannot make symbolic links')
        rep = self.inspect()
        self.assertEqual([f['size'] for f in rep['other_files']], [0])

    @unittest.skipIf(sys.platform == 'win32', 'needs a file name that is not valid UTF-8')
    def test_a_file_name_that_is_not_utf8_does_not_lose_the_report(self):
        write_jsonl(os.path.join(self.disk, 'home', 'x', 'q_search_results.jsonl'), [row('A', 12, 0, 2)])
        with open(os.path.join(os.fsencode(self.disk), b'home', b'x', b'q_search_results_\xff'), 'wb') as f:
            f.write(b'x')
        out = os.path.join(self.tmp, 'out')
        with contextlib.redirect_stdout(io.StringIO()):
            rc = si.main(['--out', out, '--code', self.code, '--mount-root', self.disk])
        self.assertEqual(rc, 0)
        self.assertTrue(read(os.path.join(out, 'report.md')).startswith('# Snapshot inspection'))

    def test_a_missing_disk_size_is_undecided_not_a_crash(self):
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        fake = lambda verb: (0, [json.dumps({'mount': self.disk, 'device': '/dev/x', 'disk_bytes': None, 'recovery': 'no'})], '')
        out = os.path.join(self.tmp, 'out')
        with mock.patch.object(si, 'sudo_helper', fake), contextlib.redirect_stdout(io.StringIO()):
            rc = si.main(['--out', out, '--code', self.code, '--expect-gb', '100'])
        text = read(os.path.join(out, 'report.md'))
        self.assertEqual(rc, 0)
        self.assertIn('UNDECIDED: the mount helper did not say how big the disk is', text)
        self.assertIn('unknown GB', text)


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
        with mock.patch.object(si.os.path, 'ismount', return_value=True):
            rc, out = self.run_main(fake)
        self.assertEqual(rc, 1)
        text = read(os.path.join(out, 'report.md'))
        self.assertIn('STILL MOUNTED', text)
        self.assertIn('**UNDECIDED', text)

    def test_a_failed_umount_with_nothing_mounted_is_not_a_false_alarm(self):
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        fake, _ = self.helper(umount_rc=1)           # e.g. the helper is not installed: sudo fails
        with mock.patch.object(si.os.path, 'ismount', return_value=False):
            rc, out = self.run_main(fake)
        self.assertEqual(rc, 0)
        self.assertNotIn('STILL MOUNTED', read(os.path.join(out, 'report.md')))

    @unittest.skipIf(sys.platform == 'win32', 'needs a real SIGTERM')
    def test_a_real_sigterm_during_the_final_umount_still_writes_the_report(self):
        import signal as sg
        write_jsonl(self.results, [row('A', 12, 0, 2)])
        base, calls = self.helper()

        def fake(verb):
            if verb == 'umount' and calls.count('umount') == 1:       # the second umount is the one in `finally`
                calls.append(verb)
                os.kill(os.getpid(), sg.SIGTERM)
                return 0, [], ''
            return base(verb)
        old = sg.getsignal(sg.SIGTERM)
        self.addCleanup(sg.signal, sg.SIGTERM, old)
        rc, out = self.run_main(fake)
        self.assertTrue(os.path.exists(os.path.join(out, 'report.md')), 'a stop during the unmount must not lose the report')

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
