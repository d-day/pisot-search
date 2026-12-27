#!/usr/bin/env python3
"""Read what a frozen snapshot holds, and say whether the ledger on main already has it.

A program job (docs/JOBS.md, "Program jobs"); the whole recipe is docs/SNAPSHOT_INSPECT.md.

    python3 cluster/ops/job.py start inspect-e1-archive --node aws-east1 --code <commit> --workdir cluster \\
        --program "snapshot_inspect.py --out {out} --code {code} --alias aws-e1-archive --expect-gb 100" \\
        --what ... --learn ... --series ...

Before it runs, on the laptop: `snapshot_mount_setup.sh <cluster>` and `snapshot_volume.py attach`.

What it does, in order:
  1. unmounts anything left at the mount point, then mounts the node's one spare disk read-only with
     `sudo /usr/local/sbin/pisot-snapshot-mount mount`
  2. walks it once: sizes by folder (three levels deep), every `q_search_results.jsonl`, every `q_search_checkpoint/`
  3. compares each results file with the committed ledger of this commit (`q_search_results.jsonl` plus the
     gzip files in `muse-resume/pipeline/ledger/`): per cell, the counts and a hash of the survivors
  4. lists checkpoint cells and whether the ledger already has them
  5. unmounts, whatever happened, and writes `report.json` and `report.md` into --out

The report holds counts, file names, sizes and cell keys, and never the content of a file. A snapshot
is of a machine's whole disk and holds keys and settings; none of them is read or copied. Symbolic links
are never followed: on a mounted snapshot an absolute link points at the running node, not at the snapshot.

The verdict is COVERED only when everything was read and matched. It is UNDECIDED when anything stops that:
the walk ran out of time, a folder could not be read (the `pisot` user cannot enter another user's home),
the disk's journal still needed replaying (the newest changes may be missing), the disk is not the size
asked for, or nothing recognisable was found. A look that did not finish is never "nothing there".

Exit status: 0 the report is written (read its verdict), 1 it could not mount, read or unmount, 75 stopped on request.
"""
import argparse
import hashlib
import json
import os
import re
import signal
import stat
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ledger_archive  # noqa: E402

HELPER = '/usr/local/sbin/pisot-snapshot-mount'
MOUNT_POINT = '/mnt/pisot-snapshot'
RESULTS_NAME = 'q_search_results.jsonl'
CKPT_NAME = 'q_search_checkpoint'
CELL_RE = re.compile(r'(?:split|qparts|surv|ckpt)_([AB])_t(\d+)_d(\d+)_L(\d+)')
OTHER_RESULTS_RE = re.compile(r'q_search_results|recert_results|results\.jsonl|unwind.*\.tar\.gz|-\d{8}T\d{6}Z\.tgz', re.I)   # anywhere in a name: listed, never read
OTHER_CKPT_RE = re.compile(r'q_search_checkpoint', re.I)                       # q_search_checkpoint_tr3, a backup_ copy and the like: listed, never read
ROOT_ONLY = ('/lost+found', '/root', '/etc/ssl/private', '/var/lib/private')   # folders only root can enter on any Linux disk: listed, not blocking
# A folder the pisot user was refused entry to (a permission error, nothing else) is also set aside (listed, not
# blocking) when root or a service account (uid below 1000) owns it and it is one of these system folders, or inside one: the ones seen on real disks
# (`aws-e1-archive`) that hold logs, caches and service state. Any other folder blocks, known place or not: another
# user's folder, /home, /opt, /srv, /mnt, /media, /data, docker or database data, a path with a name like pisot or
# q_search, a path that could not be looked at, and any file or folder that failed to open inside a results file
# or a checkpoint folder. Search output lives in those places, and root owns anything that was run with sudo, so root
# ownership alone proves nothing. A new system folder on another disk blocks until it is added here, which is the
# safe direction; the report always lists what was set aside.
SYSTEM_FOLDERS = ('/tmp/snap-private-tmp', '/var/log/private', '/var/log/chrony', '/var/log/unattended-upgrades',
                  '/var/log/amazon', '/var/spool/rsyslog', '/var/spool/cron/crontabs', '/var/lib/apt/lists/partial',
                  '/var/lib/polkit-1', '/var/lib/chrony', '/var/lib/udisks2', '/var/lib/snapd/void',
                  '/var/lib/snapd/cookie', '/var/lib/update-notifier/package-data-downloads/partial',
                  '/var/lib/amazon', '/var/cache/apt/archives/partial', '/var/cache/ldconfig', '/var/cache/pollinate',
                  '/var/cache/private', '/var/cache/apparmor', '/etc/credstore.encrypted', '/etc/credstore',
                  '/etc/polkit-1', '/etc/sudoers.d', '/etc/multipath', '/var/lib/ubuntu-advantage')
SYSTEM_UID_BELOW = 1000       # root and the service accounts (chrony, _apt, syslog); a login user is 1000 or more
SYSTEM_NAME_PREFIXES = ('/tmp/systemd-private-', '/var/tmp/systemd-private-')
ALWAYS_BLOCK_RE = re.compile(r'pisot|q_search|recert|results\.jsonl|unwind|checkpoint|muse-resume|certs-t\d|t\d+run', re.I)   # in any part of the path
BENIGN_CKPT_RE = re.compile(r'^(q_t\d+_L\d+_.*\.txt|\.tmp.*|.*\.part)$')      # piece files and temporary files of a running cell
SKIP_LISTING = ('.ssh', '.aws', '.config', '.gnupg')                           # folders by these names are never listed in the report
MAX_KEYS_SHOWN = 40
MAX_PATHS_SHOWN = 25
MAX_SYSTEM_SHOWN = 500      # the set-aside list is shown in full up to here: "listed below" has to be true


class Stopped(Exception):
    pass


def on_term(signum, frame):
    raise Stopped()


def valid_key(r):
    """(case, t, delta, L) of a ledger row, or None unless it is exactly a cell: case A or B and whole numbers."""
    if not isinstance(r, dict) or r.get('case') not in ('A', 'B'):
        return None
    nums = [r.get(k) for k in ('t', 'delta', 'L')]
    if any(isinstance(n, bool) or not isinstance(n, int) for n in nums):
        return None
    return (r['case'], *nums)


def signature(r):
    """What two rows of one cell must share: the count, and a hash of the survivors themselves."""
    surv = r.get('survivors', [])
    digest = hashlib.sha256(json.dumps(surv, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()[:16]
    return (r.get('Q_count'), len(surv) if isinstance(surv, list) else -1, digest)


def ledger_rows(code):
    """{(case, t, delta, L): signature} of the ledger in this commit."""
    pipe = os.path.join(code, 'muse-resume', 'pipeline')
    rows = {}
    path = os.path.join(pipe, RESULTS_NAME)
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            for ln in f:
                if ln.strip():
                    r = json.loads(ln)
                    rows[valid_key(r) or (r['case'], r['t'], r['delta'], r['L'])] = signature(r)
    for p in ledger_archive.archive_files(os.path.join(pipe, 'ledger')):
        r = ledger_archive.read_record(p)
        rows[(r['case'], r['t'], r['delta'], r['L'])] = signature(r)
    return rows


def compare_results(path, ledger):
    """How one results file stands against the ledger. Cell keys only; no row content."""
    same = differ = bad = total = 0
    missing, differing = [], []
    with open(path, encoding='utf-8', errors='replace') as f:
        for ln in f:
            if not ln.strip():
                continue
            total += 1
            try:
                r = json.loads(ln)
                key = valid_key(r)
                sig = signature(r) if key else None
            except (ValueError, TypeError, AttributeError):
                key = None
            if key is None:
                bad += 1
            elif key not in ledger:
                missing.append(key)
            elif ledger[key] != sig:
                differ += 1
                differing.append(key)
            else:
                same += 1
    return {'rows': total, 'in_ledger_same': same, 'in_ledger_differ': differ, 'unreadable': bad,
            'not_in_ledger': len(missing), 'not_in_ledger_cells': [list(k) for k in sorted(set(missing))[:MAX_KEYS_SHOWN]],
            'differ_cells': [list(k) for k in sorted(set(differing))[:MAX_KEYS_SHOWN]]}


def checkpoint_cells(ckpt_dir, ledger, unreadable):
    """Cells with checkpoint files in a folder, the bytes each holds, and whether the ledger has the cell."""
    cells, unmatched, links = {}, 0, 0
    newest = oldest = None

    def onerror(e):
        unreadable.append(str(getattr(e, 'filename', '') or ckpt_dir))
    for dirpath, dirnames, names in os.walk(ckpt_dir, followlinks=False, onerror=onerror):
        links += sum(1 for d in dirnames if os.path.islink(os.path.join(dirpath, d)))     # a linked folder is not entered
        for n in names:
            fp = os.path.join(dirpath, n)
            if os.path.islink(fp):
                links += 1
                continue
            m = CELL_RE.search(n) or CELL_RE.search(os.path.basename(dirpath))
            if not m:
                if not BENIGN_CKPT_RE.match(n):
                    unmatched += 1
                continue
            key = (m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4)))
            try:
                st = os.stat(fp)
            except OSError:
                unreadable.append(fp)
                continue
            c = cells.setdefault(key, {'files': 0, 'bytes': 0})
            c['files'] += 1
            c['bytes'] += st.st_size
            newest = st.st_mtime if newest is None else max(newest, st.st_mtime)
            oldest = st.st_mtime if oldest is None else min(oldest, st.st_mtime)
    out = [{'cell': list(k), 'files': v['files'], 'bytes': v['bytes'], 'in_ledger': k in ledger} for k, v in sorted(cells.items())]
    return {'cells': out, 'cells_not_in_ledger': sum(1 for c in out if not c['in_ledger']),
            'unmatched_files': unmatched, 'links_inside': links, 'oldest': oldest, 'newest': newest}


def resolves_inside(root, link, known):
    """True if an absolute link, read as a path inside the snapshot, ends at a results file or checkpoint folder already read.
    run.sh makes /opt/pisot/src/.../q_search_checkpoint a link to /var/lib/pisot/data/...: on a mounted snapshot that is the
    snapshot's own folder, found at root + that path, and the real one on the running node must never be read."""
    try:
        target = os.readlink(link)
        if not os.path.isabs(target):
            return False
        mapped = os.path.realpath(os.path.join(root, target.lstrip('/')))
        top = os.path.realpath(root)
        return mapped.startswith(top + os.sep) and mapped in {os.path.realpath(k) for k in known}
    except OSError:
        return False


def under(path, prefixes):
    return any(path == x or path.startswith(x + '/') for x in prefixes)


def owner_uid(path):
    """The numeric owner of a path on the snapshot (the folder itself can be looked at when it cannot be entered)."""
    try:
        return os.lstat(path).st_uid
    except OSError:
        return None


def system_folder(rel_path, uid):
    """True for a refused-entry path that is root's own system space, not a place search output would be."""
    if any(ALWAYS_BLOCK_RE.search(part) or OTHER_RESULTS_RE.search(part) or CELL_RE.search(part) for part in rel_path.split('/')):
        return False
    if under(rel_path, ROOT_ONLY):
        return True
    if uid is None or uid >= SYSTEM_UID_BELOW:
        return False
    return under(rel_path, SYSTEM_FOLDERS) or rel_path.startswith(SYSTEM_NAME_PREFIXES)


def describe_owner(path):
    try:
        st = os.lstat(path)
    except OSError:
        return 'could not be looked at'
    return f'owner uid {st.st_uid}, mode {stat.S_IMODE(st.st_mode):o}'


def is_regular(path):
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def walk(root, max_seconds, clock=time.monotonic):
    """One pass over the mounted tree. Returns the findings and whether the pass finished."""
    start = clock()
    sizes, results, ckpts, others, links, unreadable, files = {}, [], [], [], [], [], 0
    complete = True

    denied = []
    errors = {}

    def onerror(e):
        # Only a refusal of entry can be a system folder; any other error (a damaged disk, a bad name) always blocks.
        path = str(getattr(e, 'filename', '') or root)
        if isinstance(e, PermissionError):
            denied.append(path)
        else:
            unreadable.append(path)
            errors[path] = str(getattr(e, 'strerror', '') or type(e).__name__)
    for dirpath, dirnames, names in os.walk(root, followlinks=False, onerror=onerror):
        if clock() - start > max_seconds:
            complete = False
            break
        rel = os.path.relpath(dirpath, root)
        top = '/' if rel == '.' else '/' + '/'.join(rel.split(os.sep)[:3])
        for n in dirnames + names:
            # A name like a results file or checkpoint folder is never passed over, whatever it turns out to be:
            # os.walk lists a link to a missing target under files and a link to a folder under folders.
            if n in (RESULTS_NAME, CKPT_NAME) or OTHER_RESULTS_RE.search(n) or OTHER_CKPT_RE.search(n):
                p = os.path.join(dirpath, n)
                if os.path.islink(p):
                    (links if n in (RESULTS_NAME, CKPT_NAME) else others).append(p)
                elif n == CKPT_NAME and os.path.isdir(p):
                    ckpts.append(p)
                elif n == RESULTS_NAME and is_regular(p):
                    results.append(p)
                else:
                    others.append(p)                     # another name, a folder, a pipe, a device or an archive: listed, never opened
        for n in names:
            files += 1
            fp = os.path.join(dirpath, n)
            try:
                st = os.lstat(fp)
            except OSError:
                unreadable.append(fp)
                continue
            blocks = getattr(st, 'st_blocks', None)      # disk use; Windows has none, and uses the file size
            sizes[top] = sizes.get(top, 0) + (blocks * 512 if blocks is not None else st.st_size)
    links = [p for p in links if not resolves_inside(root, p, set(results) | set(ckpts))]
    return {'complete': complete, 'files_seen': files, 'seconds': round(clock() - start, 1), 'sizes': sizes,
            'results_files': results, 'checkpoint_dirs': ckpts, 'other_files': others, 'links': links, 'unreadable': unreadable, 'denied': denied, 'errors': errors}


def inspect_tree(root, ledger, max_seconds=1800, clock=time.monotonic):
    found = walk(root, max_seconds, clock)
    rel = lambda p: '/' + os.path.relpath(p, root).replace(os.sep, '/')
    unreadable = list(found['unreadable'])
    top = sorted(found['sizes'].items(), key=lambda kv: -kv[1])
    listed = [(p, b) for p, b in top if not any(part in SKIP_LISTING for part in p.split('/'))]
    results = []
    for p in found['results_files']:
        try:
            results.append(dict(path=rel(p), size=os.path.getsize(p), **compare_results(p, ledger)))
        except OSError:
            unreadable.append(p)
    ckpts = []
    for p in found['checkpoint_dirs']:
        ckpts.append(dict(path=rel(p), **checkpoint_cells(p, ledger, unreadable)))
    shown, expected, info = [], [], {}
    for p in dict.fromkeys(unreadable):                # blocks: results files and checkpoints that failed, and non-permission errors
        r = rel(p) if p.startswith(root) else p
        shown.append(r)
        if p.startswith(root) and len(info) < MAX_PATHS_SHOWN:
            info[r] = describe_owner(p) + (f'; error: {found["errors"][p]}' if p in found['errors'] else '')
    for p in dict.fromkeys(found['denied']):           # refused entry: system space owned by root is set aside, the rest blocks
        inside = p.startswith(root)
        r = rel(p) if inside else p
        if system_folder(r, owner_uid(p) if inside else None):
            expected.append(r)
        elif r not in shown:
            shown.append(r)
            if inside and len(info) < MAX_PATHS_SHOWN:
                info[r] = describe_owner(p)
    return {
        'complete': found['complete'], 'files_seen': found['files_seen'], 'walk_seconds': found['seconds'],
        'total_bytes': sum(found['sizes'].values()),
        'biggest_folders': [{'path': p, 'bytes': b} for p, b in listed[:15]],
        'results_files': results, 'checkpoint_dirs': ckpts,
        'other_files': [{'path': rel(p), 'size': os.lstat(p).st_size if is_regular(p) else 0} for p in found['other_files'][:MAX_PATHS_SHOWN]],
        'other_files_count': len(found['other_files']),
        'links_skipped': [rel(p) for p in found['links'][:MAX_PATHS_SHOWN]], 'links_skipped_count': len(found['links']),
        'unreadable_count': len(shown), 'unreadable': shown[:MAX_PATHS_SHOWN],
        'root_only_skipped': sorted(set(expected))[:MAX_SYSTEM_SHOWN], 'root_only_skipped_count': len(set(expected)),
        'unreadable_info': info,
        'ledger_cells': len(ledger),
    }


def gb(n):
    if isinstance(n, bool) or not isinstance(n, (int, float)):
        return 'unknown'
    return f'{n / 2 ** 30:.2f}'


def verdict(rep):
    """The one-line answer. COVERED needs everything read, something matched, and nothing odd."""
    if rep.get('error'):
        return 'UNDECIDED: ' + rep['error']
    if not rep.get('complete'):
        return 'UNDECIDED: the walk ran out of time before it finished the disk'
    rf, cd = rep.get('results_files', []), rep.get('checkpoint_dirs', [])
    missing = sum(f['not_in_ledger'] for f in rf)
    differ = sum(f['in_ledger_differ'] for f in rf)
    unread = sum(f['unreadable'] for f in rf)
    ckpt = sum(d['cells_not_in_ledger'] for d in cd)
    odd = (sum(d.get('unmatched_files', 0) + d.get('links_inside', 0) for d in cd)
           + rep.get('other_files_count', 0) + rep.get('links_skipped_count', 0))
    found = (f'{missing} result rows not in the ledger, {differ} that differ, {unread} unreadable rows, '
             f'{ckpt} checkpoint cells the ledger lacks, {odd} files or links of a kind this tool lists but does not read')
    if rep.get('unreadable_count'):
        return (f'UNDECIDED: {rep["unreadable_count"]} folders or files could not be read (not allowed to enter, or a read error; '
                f'each is listed with its owner and error below), so what is in them is unknown. What was read: {found}')
    if rep.get('journal_recovery', 'unknown') in ('yes', 'unknown') and 'device' in rep:
        return ('UNDECIDED: the disk\'s journal ' + ('still needed replaying, so the newest changes may be missing'
                if rep.get('journal_recovery') == 'yes' else 'could not be checked') + f'. What was read: {found}')
    if missing or differ or unread or ckpt or odd:
        return 'READ BY A PERSON: ' + found
    evidence = sum(f['in_ledger_same'] for f in rf) + sum(1 for d in cd for c in d['cells'] if c['in_ledger'])
    if not evidence:
        return 'UNDECIDED: nothing recognisable was found (no matching result row, no finished checkpoint cell); wrong disk, an empty one, or an unknown layout'
    n_sys = rep.get('root_only_skipped_count', len(rep.get('root_only_skipped', [])))
    tail = (f' ({n_sys} system paths the pisot user is not allowed to enter were skipped; they are listed below)'
            if n_sys else '')
    return 'COVERED: every result row matches the ledger (cell, counts and survivors) and every checkpoint cell is finished there' + tail


def markdown(rep, alias):
    L = [f'# Snapshot inspection: `{alias}`', '', f'**{verdict(rep)}**', '',
         f'The disk holds {gb(rep.get("total_bytes", 0))} GB in {rep.get("files_seen", 0):,} files '
         f'(walked in {rep.get("walk_seconds", 0)} s, `complete: {str(rep.get("complete")).lower()}`).',
         f'The ledger of this commit has {rep.get("ledger_cells", 0)} cells.']
    if rep.get('device'):
        L += [f'The disk is {gb(rep.get("disk_bytes", 0))} GB; journal recovery needed: `{rep.get("journal_recovery")}`.']
    L += ['', '## Results files', '']
    for f in rep.get('results_files', []):
        L += [f'* `{f["path"]}`: {f["rows"]} rows, {gb(f["size"])} GB; `{f["in_ledger_same"]}` same as the ledger, '
              f'`{f["in_ledger_differ"]}` differ, `{f["not_in_ledger"]}` not in it, `{f["unreadable"]}` unreadable']
        if f['not_in_ledger_cells']:
            L += ['  * not in the ledger: ' + ', '.join('`%s%d.%d.%d`' % (c[0], c[1], c[2], c[3]) for c in f['not_in_ledger_cells'])]
    if not rep.get('results_files'):
        L += ['* none found']
    L += ['', '## Checkpoints', '']
    for d in rep.get('checkpoint_dirs', []):
        L += [f'* `{d["path"]}`: {len(d["cells"])} cells, `{d["cells_not_in_ledger"]}` not finished in the ledger, '
              f'`{d.get("unmatched_files", 0)}` files of an unknown kind']
        for c in d['cells']:
            if not c['in_ledger']:
                k = c['cell']
                L += [f'  * `{k[0]}{k[1]}.{k[2]}.{k[3]}`: {c["files"]} files, {c["bytes"]:,} bytes']
    if not rep.get('checkpoint_dirs'):
        L += ['* none found']
    if rep.get('root_only_skipped'):
        L += ['', f'## System paths the job may not enter (set aside, not read: {rep.get("root_only_skipped_count", len(rep["root_only_skipped"]))} in all)', '']
        L += [f'* `{x}`' for x in rep['root_only_skipped']]
        if rep.get('root_only_skipped_count', 0) > len(rep['root_only_skipped']):
            L += [f'* ... and {rep["root_only_skipped_count"] - len(rep["root_only_skipped"])} more (the report keeps the first {len(rep["root_only_skipped"])})']
    for title, key, count in (('Other results-like files (listed, not read)', 'other_files', 'other_files_count'),
                              ('Links not followed', 'links_skipped', 'links_skipped_count'),
                              ('Could not be read', 'unreadable', 'unreadable_count')):
        if rep.get(count):
            L += ['', f'## {title}', '', f'{rep[count]} in all; the first ones:']
            L += [f'* `{x["path"] if isinstance(x, dict) else x}`'
                  + (f' ({rep["unreadable_info"][x]})' if key == 'unreadable' and x in rep.get('unreadable_info', {}) else '')
                  for x in rep.get(key, [])]
    L += ['', '## Biggest folders', '', '| Folder | GB |', '|---|---|']
    L += [f'| `{b["path"]}` | {gb(b["bytes"])} |' for b in rep.get('biggest_folders', [])]
    return '\n'.join(L) + '\n'


def sudo_helper(verb):
    """(exit status, stdout lines, stderr) of the root helper."""
    p = subprocess.run(['sudo', '-n', HELPER, verb], capture_output=True, text=True)
    return p.returncode, p.stdout.strip().splitlines(), p.stderr.strip()


def write_report(out, rep, alias):
    os.makedirs(out, exist_ok=True)
    for name, text in (('report.json', json.dumps(rep, indent=1) + '\n'), ('report.md', markdown(rep, alias))):
        tmp = os.path.join(out, '.' + name + '.tmp')
        with open(tmp, 'w', encoding='utf-8', errors='backslashreplace', newline='\n') as f:      # an odd file name must not lose the report
            f.write(text)
        os.replace(tmp, os.path.join(out, name))


def mount_disk():
    """Clear any leftover, mount the spare disk, and return the helper's answer. Raises RuntimeError with the reason."""
    sudo_helper('umount')                              # a leftover from an earlier run is never read as this disk
    code, lines, err = sudo_helper('mount')
    if code != 0:
        raise RuntimeError(f'could not mount the spare disk ({err or "no message"}); '
                           f'was snapshot_mount_setup.sh run and the volume attached?')
    try:
        return json.loads(lines[-1])
    except (ValueError, IndexError):
        raise RuntimeError('the mount helper gave an answer this program could not read')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--out', required=True, help='the job output folder ({out})')
    ap.add_argument('--code', default=os.path.dirname(HERE), help='top of the checked-out commit ({code})')
    ap.add_argument('--alias', default='snapshot', help='the frozen disk, for the report heading')
    ap.add_argument('--expect-gb', type=float, help='the disk size to expect (the frozen disk\'s size_gb); a disk off by more than 2%% is undecided')
    ap.add_argument('--max-seconds', type=int, default=1800, help='stop walking after this long (default 1800)')
    ap.add_argument('--mount-root', help='test only: look in this folder instead of mounting a disk')
    a = ap.parse_args(argv)
    signal.signal(signal.SIGTERM, on_term)
    mounted = unmount_failed = False
    rep, rc = {}, 0
    try:
        ledger = ledger_rows(a.code)
        root, info = a.mount_root, {}
        if root is None:
            mounted = True                              # set first: a stop that lands during the mount still unmounts
            info = mount_disk()
            root = info['mount']
        rep = inspect_tree(root, ledger, a.max_seconds)
        if info:
            rep.update(device=info.get('device'), disk_bytes=info.get('disk_bytes'), journal_recovery=info.get('recovery', 'unknown'))
            size = info.get('disk_bytes')
            if a.expect_gb and (isinstance(size, bool) or not isinstance(size, (int, float))):
                rep['error'] = 'the mount helper did not say how big the disk is, so it cannot be matched to the snapshot asked for'
            elif a.expect_gb and abs(size / 2 ** 30 - a.expect_gb) > 0.02 * a.expect_gb:
                rep['error'] = f'the disk is {gb(size)} GB but {a.expect_gb:g} GB was expected: not the snapshot asked for'
    except Stopped:
        rep, rc = {'error': 'stopped on request', 'complete': False}, 75
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as e:
        rep, rc = {'error': f'{type(e).__name__}: {e}', 'complete': False}, 1
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)       # nothing may cut the unmount or the report short
        if mounted:
            code, _, err = sudo_helper('umount')
            # a failed sudo (no helper installed) is not a mounted disk: say STILL MOUNTED only if it is
            unmount_failed = code != 0 and os.path.ismount(MOUNT_POINT)
            if unmount_failed:
                print('WARNING: the disk is still mounted: ' + err, file=sys.stderr)
    if unmount_failed:
        rep['error'] = (rep.get('error', '') + '; ' if rep.get('error') else '') + \
            'the disk is STILL MOUNTED (run snapshot_mount_setup.sh --remove, which unmounts it, before detaching the volume)'
        rc = rc or 1
    rep.setdefault('results_files', []); rep.setdefault('checkpoint_dirs', [])
    write_report(a.out, rep, a.alias)
    print(verdict(rep))
    return rc


if __name__ == '__main__':
    sys.exit(main())
