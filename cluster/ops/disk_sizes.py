#!/usr/bin/env python3
"""Read how much data each frozen disk holds, and record it in docs/fleet.json.

    python3 cluster/ops/disk_sizes.py                  read the clouds, print what each frozen disk holds; writes nothing
    python3 cluster/ops/disk_sizes.py --write          also write `stored_gb` and `stored_on` into docs/fleet.json
    python3 cluster/ops/disk_sizes.py --ids PATH       use another copy of the private id file

Run it where the cloud CLIs and docs/disk_ids.local.json are: in WSL on the laptop.
It only lists and describes snapshots, which costs nothing, and it never prints a cloud id.
After --write, run `python3 checks/check_fleet.py --write` so docs/FLEET.md follows.

What "holds" means, per cloud (the dashboard shows it next to the disk's size):
  * AWS:    FullSnapshotSizeInBytes, the data in the snapshot. AWS bills only the blocks a snapshot adds to its
            chain of snapshots, so this is the most the snapshot can cost. fleet.json marks the AWS rate as an upper bound.
  * Google: storageBytes, the bytes Google bills for the snapshot.
Both are turned into GB the way the clouds count them (1 GB = 2^30 bytes), the unit disk sizes and prices use.
Oracle has no frozen disks today; a cloud with no reader here is listed as "not read".
"""
import argparse
import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, 'checks'))
import check_fleet  # noqa: E402

GIB = 2 ** 30


def gib(n_bytes):
    """Bytes as the clouds count gigabytes, to two places."""
    return round(float(n_bytes) / GIB, 2)


def read_aws(items, run):
    """items: [(alias, region, snapshot id)]. Returns ({alias: {'size_gb', 'stored_gb'}}, notes)."""
    found, notes = {}, []
    by_region = {}
    for alias, region, sid in items:
        by_region.setdefault(region, []).append((alias, sid))
    for region, pairs in sorted(by_region.items()):
        rc, out = run(['aws', 'ec2', 'describe-snapshots', '--region', region, '--output', 'json',
                       '--snapshot-ids'] + [sid for _, sid in pairs])
        try:
            snaps = {s['SnapshotId']: s for s in json.loads(out)['Snapshots']} if rc == 0 else None
        except (ValueError, KeyError, TypeError):
            snaps = None
        if snaps is None:
            notes += [f"{alias}: could not read AWS in {region}" for alias, _ in pairs]
            continue
        for alias, sid in pairs:
            s = snaps.get(sid)
            if s is None:
                notes.append(f"{alias}: AWS in {region} no longer has the snapshot the id file names")
            elif s.get('State') != 'completed':
                notes.append(f"{alias}: the snapshot is {s.get('State')}, not completed; not read")
            elif s.get('FullSnapshotSizeInBytes') is None:
                notes.append(f"{alias}: AWS gave no size for it; not read")
            else:
                found[alias] = {'size_gb': s.get('VolumeSize'), 'stored_gb': gib(s['FullSnapshotSizeInBytes'])}
    return found, notes


def read_gcp(items, run):
    """items: [(alias, snapshot id or name)]. Returns ({alias: {...}}, notes)."""
    found, notes = {}, []
    if not items:
        return found, notes
    rc, out = run(['gcloud', 'compute', 'snapshots', 'list', '--format=json(id,name,diskSizeGb,storageBytes)'])
    try:
        snaps = json.loads(out) if rc == 0 else None
    except ValueError:
        snaps = None
    if not isinstance(snaps, list):
        return found, [f"{alias}: could not read Google's snapshots" for alias, _ in items]
    for alias, sid in items:
        s = next((x for x in snaps if sid in (str(x.get('id')), x.get('name'))), None)
        if s is None:
            notes.append(f"{alias}: Google no longer has the snapshot the id file names")
        elif s.get('storageBytes') is None:
            notes.append(f"{alias}: Google gave no stored size for it; not read")
        else:
            found[alias] = {'size_gb': int(s['diskSizeGb']) if s.get('diskSizeGb') is not None else None,
                            'stored_gb': gib(s['storageBytes'])}
    return found, notes


def readings(fleet, ids, run):
    """Ask each cloud about the frozen disks in fleet.json. Returns ({alias: reading}, notes)."""
    if isinstance(ids, str):
        with open(ids, encoding='utf-8') as f:
            ids = json.load(f)
    entries = ids.get('ids', ids)
    aws, gcp, notes = [], [], []
    for d in fleet['disks']['frozen']:
        e = entries.get(d['alias'])
        if not e or not e.get('id'):
            notes.append(f"{d['alias']}: no id in the private id file; not read")
        elif d['provider'] == 'aws':
            aws.append((d['alias'], e.get('region') or d['place'], e['id']))
        elif d['provider'] == 'gcp':
            gcp.append((d['alias'], e['id']))
        else:
            notes.append(f"{d['alias']}: no reader for {d['provider']} yet; not read")
    found, n1 = read_aws(aws, run)
    f2, n2 = read_gcp(gcp, run)
    found.update(f2)
    return found, notes + n1 + n2


def changes(fleet, found):
    """One line per frozen disk, and the list of (alias, new stored_gb) a --write would make."""
    lines, todo = [], []
    for d in fleet['disks']['frozen']:
        a, r = d['alias'], found.get(d['alias'])
        if r is None:
            lines.append(f"?    {a}: not read (file keeps {d.get('stored_gb', 'nothing')})")
            continue
        if r['size_gb'] is not None and r['size_gb'] != d['size_gb']:
            lines.append(f"DIFF {a}: file says {d['size_gb']:g} GB, the cloud says {r['size_gb']} GB; fix size_gb by hand")
        if r['stored_gb'] > d['size_gb']:
            lines.append(f"DIFF {a}: holds {r['stored_gb']:g} GB, more than its size {d['size_gb']:g} GB; not written")
            continue
        old = d.get('stored_gb')
        todo.append((a, r['stored_gb']))
        lines.append(f"{'ok  ' if old == r['stored_gb'] else 'NEW '} {a}: holds {r['stored_gb']:g} of {d['size_gb']:g} GB"
                     + ('' if old == r['stored_gb'] else f" (file says {old if old is not None else 'nothing'})"))
    return lines, todo


def apply(fleet, todo, today):
    for alias, stored in todo:
        for d in fleet['disks']['frozen']:
            if d['alias'] == alias:
                d['stored_gb'] = stored
                d['stored_on'] = today
    return fleet


def save(fleet, path=check_fleet.FLEET_JSON):
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(json.dumps(fleet, indent=2, ensure_ascii=False) + '\n')


def main(argv=None, run=check_fleet.real_run, today=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--write', action='store_true', help='write stored_gb and stored_on into docs/fleet.json')
    ap.add_argument('--ids', default=check_fleet.DISK_IDS, help='the private id file (default: docs/disk_ids.local.json)')
    a = ap.parse_args(argv)
    if not os.path.exists(a.ids):
        print(f"no id file at {a.ids}: it lives on the laptop only (git ignores it); pass --ids PATH", file=sys.stderr)
        return 2
    fleet = check_fleet.load()
    found, notes = readings(fleet, a.ids, run)
    lines, todo = changes(fleet, found)
    print('\n'.join(lines + [f"note {n}" for n in notes]))
    if a.write:
        if not todo:
            print('nothing read, so nothing written')
            return 1
        day = today or datetime.date.today().isoformat()
        save(apply(fleet, todo, day))
        print(f"wrote stored_gb for {len(todo)} frozen disk(s) into docs/fleet.json; now run `python3 checks/check_fleet.py --write`")
    else:
        print(f"read {len(found)} of {len(fleet['disks']['frozen'])}; nothing was changed (add --write to record it)")
    return 1 if notes and not found else 0


if __name__ == '__main__':
    sys.exit(main())
