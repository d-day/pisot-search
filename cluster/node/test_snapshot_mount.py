"""Tests for the root-owned snapshot-mount helper and its installer (docs/SNAPSHOT_INSPECT.md).

Nothing here mounts anything or needs root: lsblk output is a table, system commands are replaced,
and the installer is run against temporary folders.
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import snapshot_mount as sm  # noqa: E402

INSTALLER = os.path.join(HERE, 'install_snapshot_mount.sh')


def disk(name, children=None, fstype=None, size=8 * 2 ** 30, mounts=None):
    d = {'name': name, 'type': 'disk', 'fstype': fstype, 'size': size, 'mountpoints': mounts or [None]}
    if children:
        d['children'] = children
    return d


def part(name, fstype='ext4', size=8 * 2 ** 30, mounts=None):
    return {'name': name, 'type': 'part', 'fstype': fstype, 'size': size, 'mountpoints': mounts or [None]}


ROOT_DISK = disk('/dev/nvme0n1', [part('/dev/nvme0n1p1', mounts=['/']), part('/dev/nvme0n1p15', 'vfat', mounts=['/boot/efi'])])


class Choose(unittest.TestCase):
    def test_one_spare_disk_with_partitions_picks_the_biggest_ext4(self):
        spare = disk('/dev/nvme1n1', [part('/dev/nvme1n1p1', size=90 * 2 ** 30), part('/dev/nvme1n1p15', 'vfat', size=2 ** 27),
                                      part('/dev/nvme1n1p14', None, size=4 * 2 ** 20)])
        self.assertEqual(sm.choose({'blockdevices': [ROOT_DISK, spare]}), '/dev/nvme1n1p1')

    def test_a_spare_disk_with_a_bare_file_system(self):
        self.assertEqual(sm.choose({'blockdevices': [ROOT_DISK, disk('/dev/nvme1n1', fstype='ext4')]}), '/dev/nvme1n1')

    def test_no_spare_disk_is_refused(self):
        with self.assertRaisesRegex(sm.Refused, 'exactly one disk.*found 0'):
            sm.choose({'blockdevices': [ROOT_DISK]})

    def test_two_spare_disks_are_refused_not_guessed(self):
        tree = {'blockdevices': [ROOT_DISK, disk('/dev/nvme1n1', fstype='ext4'), disk('/dev/nvme2n1', fstype='ext4')]}
        with self.assertRaisesRegex(sm.Refused, 'found 2'):
            sm.choose(tree)

    def test_a_disk_with_anything_mounted_below_it_is_not_spare(self):
        busy = disk('/dev/nvme1n1', [part('/dev/nvme1n1p1', mounts=['/data'])])
        with self.assertRaisesRegex(sm.Refused, 'found 0'):
            sm.choose({'blockdevices': [ROOT_DISK, busy]})

    def test_swap_counts_as_mounted(self):
        busy = disk('/dev/nvme1n1', [part('/dev/nvme1n1p1', 'swap', mounts=['[SWAP]'])])
        with self.assertRaisesRegex(sm.Refused, 'found 0'):
            sm.choose({'blockdevices': [ROOT_DISK, busy]})

    def test_older_lsblk_with_a_single_mountpoint_field(self):
        old_root = {'name': '/dev/xvda', 'type': 'disk', 'size': 1, 'children': [
            {'name': '/dev/xvda1', 'type': 'part', 'fstype': 'ext4', 'size': 1, 'mountpoint': '/'}]}
        self.assertEqual(sm.choose({'blockdevices': [old_root, disk('/dev/xvdf', fstype='ext4')]}), '/dev/xvdf')

    def test_a_file_system_other_than_ext4_is_refused(self):
        with self.assertRaisesRegex(sm.Refused, 'no ext4.*xfs'):
            sm.choose({'blockdevices': [ROOT_DISK, disk('/dev/nvme1n1', fstype='xfs')]})

    def test_a_strange_device_name_is_refused(self):
        with self.assertRaisesRegex(sm.Refused, 'unexpected device name'):
            sm.choose({'blockdevices': [ROOT_DISK, disk('/dev/nvme1n1; reboot', fstype='ext4')]})
        with self.assertRaisesRegex(sm.Refused, 'unexpected device name'):
            sm.choose({'blockdevices': [ROOT_DISK, disk('/etc/passwd', fstype='ext4')]})


FEATURES = 'Filesystem features:      has_journal ext_attr resize_inode dir_index filetype extent 64bit'


class Commands(unittest.TestCase):
    def run_main(self, argv, uid=0, mounted=False, tree=None, sh_rc=0, features=FEATURES, dump_rc=0):
        calls = []

        def fake_sh(cmd):
            calls.append(cmd)
            if cmd[0] == 'dumpe2fs':
                return dump_rc, 'Filesystem volume name: x\n' + features + '\nFilesystem flags: signed_directory_hash\n', ''
            return sh_rc, '', 'boom' if sh_rc else ''
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sm.os, 'geteuid', create=True, return_value=uid), mock.patch.object(sm, 'is_mounted', return_value=mounted), \
                mock.patch.object(sm, 'lsblk', return_value=tree or {'blockdevices': [ROOT_DISK, disk('/dev/nvme1n1', fstype='ext4')]}), \
                mock.patch.object(sm, 'sh', fake_sh), mock.patch.object(sm.os, 'makedirs'), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = sm.main(argv)
        return rc, out.getvalue(), err.getvalue(), calls

    def test_mount_runs_one_read_only_mount_on_the_fixed_path(self):
        rc, out, _, calls = self.run_main(['mount'])
        self.assertEqual(rc, 0)
        self.assertEqual(calls[-1], ['mount', '-t', 'ext4', '-o', 'ro,noload,nosuid,nodev,noexec,errors=remount-ro',
                                     '/dev/nvme1n1', '/mnt/pisot-snapshot'])
        self.assertEqual([c[0] for c in calls], ['dumpe2fs', 'mount'])

    def test_mount_answers_in_json_with_the_disk_size_and_journal_state(self):
        _, out, _, _ = self.run_main(['mount'])
        self.assertEqual(json.loads(out), {'mount': '/mnt/pisot-snapshot', 'device': '/dev/nvme1n1',
                                           'disk_bytes': 8 * 2 ** 30, 'recovery': 'no'})

    def test_a_journal_that_needs_replaying_is_reported_not_hidden(self):
        _, out, _, _ = self.run_main(['mount'], features=FEATURES + ' needs_recovery')
        self.assertEqual(json.loads(out)['recovery'], 'yes')

    def test_an_unreadable_journal_state_is_unknown_not_no(self):
        _, out, _, _ = self.run_main(['mount'], dump_rc=1)
        self.assertEqual(json.loads(out)['recovery'], 'unknown')

    def test_mounting_over_a_leftover_is_refused_not_reported_as_success(self):
        rc, out, err, calls = self.run_main(['mount'], mounted=True)
        self.assertEqual((rc, out, calls), (2, '', []))
        self.assertIn('already mounted', err)

    def test_umount_touches_only_the_fixed_path(self):
        rc, _, _, calls = self.run_main(['umount'], mounted=True)
        self.assertEqual((rc, calls), (0, [['umount', '/mnt/pisot-snapshot']]))
        rc, _, _, calls = self.run_main(['umount'], mounted=False)
        self.assertEqual((rc, calls), (0, []))

    def test_any_other_word_or_extra_argument_is_refused(self):
        for argv in ([], ['mount', '/dev/sda1'], ['mount', '-o', 'rw'], ['remount'], ['--help'], ['mount;reboot']):
            with self.subTest(argv):
                rc, _, err, calls = self.run_main(argv)
                self.assertEqual((rc, calls), (2, []))
                self.assertIn('usage', err)

    def test_only_root_may_run_it(self):
        rc, _, err, calls = self.run_main(['mount'], uid=1000)
        self.assertEqual((rc, calls), (2, []))
        self.assertIn('root', err)

    def test_an_ambiguous_machine_changes_nothing(self):
        rc, _, err, calls = self.run_main(['mount'], tree={'blockdevices': [ROOT_DISK]})
        self.assertEqual((rc, calls), (2, []))
        self.assertIn('refused', err)

    def test_a_failed_mount_is_reported(self):
        rc, out, err, _ = self.run_main(['mount'], sh_rc=32)
        self.assertEqual((rc, out), (1, ''))
        self.assertIn('mount failed', err)


@unittest.skipUnless(shutil.which('bash') and shutil.which('install'), 'needs bash and install')
class Installer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = dict(os.environ, SBIN_DIR=os.path.join(self.tmp, 'sbin'), SUDOERS_DIR=os.path.join(self.tmp, 'sudoers.d'),
                        OWNER=f'{os.getuid()}:{os.getgid()}' if hasattr(os, 'getuid') else '', VISUDO='true', UNMOUNT='true')
        self.helper = os.path.join(self.tmp, 'sbin', 'pisot-snapshot-mount')
        self.rule = os.path.join(self.tmp, 'sudoers.d', 'pisot-snapshot-mount')

    def run_installer(self, *args, **env):
        if not self.env['OWNER']:
            self.skipTest('no uid on this platform')
        return subprocess.run(['bash', INSTALLER, *args], env=dict(self.env, **env), capture_output=True, text=True)

    def test_install_check_remove(self):
        self.assertNotEqual(self.run_installer('--check').returncode, 0)
        p = self.run_installer()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.run_installer('--check').returncode, 0)
        self.assertTrue(os.access(self.helper, os.X_OK))
        p = self.run_installer('--remove')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse(os.path.exists(self.helper) or os.path.exists(self.rule))

    def test_the_sudoers_rule_names_exactly_two_commands(self):
        self.assertEqual(self.run_installer().returncode, 0)
        text = open(self.rule).read()
        h = self.helper
        self.assertEqual(text, f'pisot ALL=(root) NOPASSWD: {h} mount, {h} umount\n')
        self.assertNotIn('ALL\n', text)
        self.assertEqual(text.count('NOPASSWD'), 1)

    def test_a_changed_helper_or_rule_fails_the_check(self):
        self.run_installer()
        with open(self.helper, 'a') as f:
            f.write('# edited\n')
        self.assertNotEqual(self.run_installer('--check').returncode, 0)
        self.run_installer()
        os.remove(self.rule)                         # the installer made it read-only, as sudo wants
        with open(self.rule, 'w') as f:
            f.write('pisot ALL=(ALL) NOPASSWD: ALL\n')
        self.assertNotEqual(self.run_installer('--check').returncode, 0)

    def test_a_rule_visudo_rejects_installs_nothing(self):
        p = self.run_installer(VISUDO='false')
        self.assertNotEqual(p.returncode, 0)
        self.assertFalse(os.path.exists(self.rule))
        self.assertFalse(os.path.exists(self.helper))
        self.assertEqual([n for n in os.listdir(os.path.join(self.tmp, 'sudoers.d'))], [])

    def test_remove_unmounts_first_and_stops_if_it_cannot(self):
        self.run_installer()
        p = self.run_installer('--remove', UNMOUNT='false')
        self.assertNotEqual(p.returncode, 0)
        self.assertIn('could not unmount', p.stderr)
        self.assertTrue(os.path.exists(self.helper) and os.path.exists(self.rule), 'nothing may be removed while a disk is mounted')
        log = os.path.join(self.tmp, 'unmount.log')
        p = self.run_installer('--remove', UNMOUNT=f'touch {log}')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(os.path.exists(log))
        self.assertFalse(os.path.exists(self.helper))

    def test_removing_what_is_not_installed_needs_no_unmount(self):
        self.assertEqual(self.run_installer('--remove', UNMOUNT='false', MOUNTED='false').returncode, 0)

    def test_remove_refuses_when_a_disk_is_mounted_and_the_helper_is_gone(self):
        self.run_installer()
        os.remove(self.helper)
        p = self.run_installer('--remove', MOUNTED='true')
        self.assertNotEqual(p.returncode, 0)
        self.assertIn('helper is gone', p.stderr)
        self.assertTrue(os.path.exists(self.rule), 'the rule stays until the disk is unmounted')

    def test_an_unknown_option_is_refused(self):
        self.assertEqual(self.run_installer('--everything').returncode, 2)


if __name__ == '__main__':
    unittest.main()
