#!/usr/bin/python3 -I
"""Mount, or unmount, the one extra disk of a node, read-only, for a snapshot inspection.

This is the root-owned half of docs/SNAPSHOT_INSPECT.md. It is installed on a node only on
request, by `cluster/ops/snapshot_mount_setup.sh`, as /usr/local/sbin/pisot-snapshot-mount
(owned by root, so the `pisot` user cannot edit it), and the sudoers rule that goes with it
names exactly two commands:

    sudo /usr/local/sbin/pisot-snapshot-mount mount
    sudo /usr/local/sbin/pisot-snapshot-mount umount

It takes no device name, path or option from its caller. That is the whole safety argument:
a program that can run `sudo ... mount` can mount the one spare disk and nothing else.

  mount    finds the disks that have nothing mounted on them (the node's own disk always has).
           It goes on only if exactly one such disk exists, and that disk (or its largest
           partition) holds an ext4 file system. It mounts it on /mnt/pisot-snapshot with
           ro,noload,nosuid,nodev,noexec,errors=remount-ro and prints one JSON line on stdout:
           {"mount": path, "device": ..., "disk_bytes": ..., "recovery": "yes"|"no"|"unknown"}.
           It refuses if something is already mounted there: run umount first.
  umount   unmounts /mnt/pisot-snapshot, and nothing else. Not mounted is not an error.
  status   says what is mounted there.

Why read-only and `noload`: the file system on a snapshot may have an unfinished journal.
`noload` reads it as it is instead of replaying (writing) the journal. A snapshot of a running
machine can then be missing its newest changes, so `recovery` says whether the journal still
needed replaying ("yes"): the reader must treat such a disk as not fully read.

Exit status: 0 done, 2 refused (nothing was changed), 1 the system command failed.
"""
import json
import os
import re
import subprocess
import sys

MOUNT_POINT = '/mnt/pisot-snapshot'
OPTIONS = 'ro,noload,nosuid,nodev,noexec,errors=remount-ro'
FS_OK = ('ext4',)
DEVICE_RE = re.compile(r'^/dev/(nvme\d+n\d+(p\d+)?|xvd[a-z]+\d*|sd[a-z]+\d*|vd[a-z]+\d*)$')
ENV = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LC_ALL': 'C'}


class Refused(Exception):
    """The request is not one this helper will do. Nothing was changed."""


def sh(cmd):
    """(returncode, stdout, stderr) of a system command, with a fixed environment."""
    p = subprocess.run(cmd, capture_output=True, text=True, env=ENV)
    return p.returncode, p.stdout, p.stderr


def mountpoints(dev):
    """Every mount point on a device or below it (a partition, an LVM volume)."""
    found = [m for m in (dev.get('mountpoints') or []) if m]
    if dev.get('mountpoint'):                       # older util-linux names the field in the singular
        found.append(dev['mountpoint'])
    for child in dev.get('children') or []:
        found += mountpoints(child)
    return found


def choose(tree):
    """The device to mount, from lsblk -J -b -p output. Raises Refused unless it is unambiguous."""
    return choose_with_disk(tree)[0]


def choose_with_disk(tree):
    """(device to mount, the whole disk it is on). Raises Refused unless it is unambiguous."""
    disks = [d for d in tree.get('blockdevices', []) if d.get('type') == 'disk']
    free = [d for d in disks if not mountpoints(d)]
    if len(free) != 1:
        raise Refused(f'expected exactly one disk with nothing mounted on it, found {len(free)} '
                      f'(of {len(disks)} disks); attach one snapshot volume with snapshot_volume.py first')
    disk = free[0]
    kids = [c for c in disk.get('children') or [] if c.get('type') == 'part']
    pool = kids if kids else [disk]
    fits = [d for d in pool if d.get('fstype') in FS_OK]
    if not fits:
        have = sorted({str(d.get('fstype')) for d in pool})
        raise Refused(f'no {"/".join(FS_OK)} file system on the spare disk (it has: {", ".join(have)})')
    best = max(fits, key=lambda d: int(d.get('size') or 0))
    path = best.get('name', '')
    if not DEVICE_RE.match(path):
        raise Refused(f'refusing an unexpected device name: {path!r}')
    return path, disk


def lsblk():
    rc, out, err = sh(['lsblk', '-J', '-b', '-p', '-o', 'NAME,TYPE,FSTYPE,SIZE,MOUNTPOINTS'])
    if rc != 0:                                     # util-linux before 2.37 has no MOUNTPOINTS
        rc, out, err = sh(['lsblk', '-J', '-b', '-p', '-o', 'NAME,TYPE,FSTYPE,SIZE,MOUNTPOINT'])
    if rc != 0:
        raise RuntimeError('lsblk failed: ' + err.strip())
    return json.loads(out)


def is_mounted():
    return os.path.ismount(MOUNT_POINT)


def recovery(dev):
    """'yes' if the file system's journal still needs replaying, 'no' if not, 'unknown' if it cannot be read."""
    rc, out, _ = sh(['dumpe2fs', '-h', dev])
    if rc != 0:
        return 'unknown'
    for line in out.splitlines():
        if line.startswith('Filesystem features:'):
            return 'yes' if 'needs_recovery' in line.split() else 'no'
    return 'unknown'


LOCK_FILE = '/run/pisot-snapshot-mount.lock'


def _with_lock(fn):
    try:
        import fcntl
    except ImportError:
        return fn()
    try:
        fd = open(LOCK_FILE, 'w')
    except OSError:
        return fn()
    try:
        fcntl.flock(fd.fileno(), fcntl.LOCK_EX)
        return fn()
    finally:
        try:
            fcntl.flock(fd.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        fd.close()


def do_mount():
    def _run():
        if is_mounted():
            raise Refused(f'something is already mounted on {MOUNT_POINT}; run umount first, so a leftover is never read as a new disk')
        dev, disk = choose_with_disk(lsblk())
        needs = recovery(dev)
        os.makedirs(MOUNT_POINT, mode=0o755, exist_ok=True)
        rc, _, err = sh(['mount', '-t', 'ext4', '-o', OPTIONS, dev, MOUNT_POINT])
        if rc != 0:
            print('mount failed: ' + err.strip(), file=sys.stderr)
            return 1
        print(f'mounted {dev} read-only (journal recovery needed: {needs})', file=sys.stderr)
        print(json.dumps({'mount': MOUNT_POINT, 'device': dev, 'disk_bytes': int(disk.get('size') or 0), 'recovery': needs}))
        return 0
    return _with_lock(_run)


def do_umount():
    def _run():
        if not is_mounted():
            print('not mounted; nothing to do', file=sys.stderr)
            return 0
        rc, _, err = sh(['umount', MOUNT_POINT])
        if rc != 0:
            print('umount failed: ' + err.strip(), file=sys.stderr)
            return 1
        print('unmounted', file=sys.stderr)
        return 0
    return _with_lock(_run)


def do_status():
    print(f'{MOUNT_POINT}: {"mounted" if is_mounted() else "not mounted"}')
    return 0


def main(argv):
    if len(argv) != 1 or argv[0] not in ('mount', 'umount', 'status'):
        print('usage: pisot-snapshot-mount mount|umount|status', file=sys.stderr)
        return 2
    if os.geteuid() != 0:
        print('refused: this helper runs as root, through sudo', file=sys.stderr)
        return 2
    try:
        return {'mount': do_mount, 'umount': do_umount, 'status': do_status}[argv[0]]()
    except Refused as e:
        print('refused: ' + str(e), file=sys.stderr)
        return 2
    except (RuntimeError, OSError, ValueError) as e:
        print('failed: ' + str(e), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
