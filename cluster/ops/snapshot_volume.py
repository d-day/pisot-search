#!/usr/bin/env python3
"""Make a volume from a frozen AWS snapshot, attach it to a node, and clean up afterwards.

    python3 cluster/ops/snapshot_volume.py attach ALIAS --node NODE [--yes] [--dry-run]
    python3 cluster/ops/snapshot_volume.py detach ALIAS [--yes] [--dry-run]
    python3 cluster/ops/snapshot_volume.py status

ALIAS is a frozen disk in docs/fleet.json (`aws-e1-archive`); NODE is a node there (`aws-east1`).
This is the laptop half of docs/SNAPSHOT_INSPECT.md. The program job `cluster/snapshot_inspect.py`
does the reading on the node. Run this where the cloud CLIs and docs/disk_ids.local.json are: in WSL.

  attach   creates a gp3 volume from the snapshot in the node's availability zone, tags it
           `pisot-snapshot-inspect=ALIAS`, and attaches it to the node. It refuses when the
           snapshot and the node are in different regions (a snapshot makes volumes only in its own
           region), when the node does not exist, or when a volume for this alias already exists.
           It costs a few cents an hour while the volume exists; it prints an upper bound first.
  detach   finds the volume by that tag, checks it was made from this alias's snapshot, detaches it,
           waits, and deletes it. It touches nothing without the tag and the matching snapshot.
  status   lists the tagged volumes it can find (alias, region, state). Free.

It never prints a cloud id: the id file holds them, and AWS's own messages are scrubbed before
they are shown. --dry-run still reads from AWS (read-only) but creates, attaches and deletes nothing.
"""
import argparse
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), 'checks'))
import check_fleet  # noqa: E402

TAG = 'pisot-snapshot-inspect'
DEVICE = '/dev/sdf'
GP3_USD_PER_GB_MONTH = 0.08          # list price in the US regions; an upper-bound estimate, not read from the Pricing API
HOURS_PER_MONTH = 730
ID_RE = re.compile(r'\b(snap|vol|i|ami|sg|subnet)-[0-9a-f]{8,}\b')
STATES = 'pending,running,stopping,stopped'


class Stop(Exception):
    """A reason to stop that the person should read. Nothing is half-done unless the message says so."""


def scrub(text):
    return ID_RE.sub(lambda m: m.group(1) + '-<id>', str(text))


def real_run(cmd, timeout=900):
    """(returncode, stdout and stderr together) of a command; never raises."""
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout)
        return p.returncode, p.stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, str(e)


def aws(run, region, *args, timeout=900):
    """Run an aws command, return its parsed JSON; raise Stop with a scrubbed message when it fails."""
    rc, out = run(['aws', '--region', region, '--output', 'json', *args], timeout=timeout)
    if rc != 0:
        raise Stop('aws ' + ' '.join(args[:2]) + ' failed: ' + scrub(out).strip()[:300])
    try:
        return json.loads(out) if out.strip() else None
    except ValueError:
        raise Stop('aws gave an answer this tool could not read: ' + scrub(out)[:200])


def snapshot_of(fleet, ids, alias):
    """(region, snapshot id, size in GB) of an AWS frozen disk, or Stop."""
    d = next((x for x in fleet['disks']['frozen'] if x['alias'] == alias), None)
    if d is None:
        raise Stop(f'`{alias}` is not a frozen disk in docs/fleet.json')
    if d['provider'] != 'aws' or d['kind'] != 'snapshot':
        raise Stop(f'`{alias}` is a {d["provider"]} {d["kind"]}; this tool reads AWS snapshots only')
    entries = ids.get('ids', ids)
    e = entries.get(alias)
    if not e or not e.get('id'):
        raise Stop(f'no id for `{alias}` in the private id file')
    return e.get('region') or d['place'], e['id'], d['size_gb']


def node_of(fleet, name):
    n = next((x for x in fleet['nodes'] if x['name'] == name), None)
    if n is None:
        raise Stop(f'`{name}` is not a node in docs/fleet.json')
    if n['provider'] != 'aws' or not n.get('cluster_file'):
        raise Stop(f'`{name}` is not an AWS node with a cluster file')
    return n


def tagged_volumes(run, region, alias):
    out = aws(run, region, 'ec2', 'describe-volumes', '--filters', f'Name=tag:{TAG},Values={alias}',
              '--query', 'Volumes[].{id:VolumeId,state:State,snap:SnapshotId,az:AvailabilityZone,'
                         'gb:Size,att:Attachments[0].InstanceId}', timeout=120) or []
    return out


def estimate(size_gb, hours=1.0):
    return round(size_gb * GP3_USD_PER_GB_MONTH / HOURS_PER_MONTH * hours, 4)


def attach(fleet, ids, alias, node, run, yes, dry, say=print, ask=input):
    region, snap, size = snapshot_of(fleet, ids, alias)
    n = node_of(fleet, node)
    node_region = n['place']
    if node_region != region:
        raise Stop(f'`{alias}` is in {region} but `{node}` is in {node_region}; a snapshot makes volumes in its own region only. '
                   f'Use a node there, or copy the snapshot to {node_region} first (a separate, costed step).')
    if tagged_volumes(run, region, alias):
        raise Stop(f'a volume for `{alias}` already exists; run `detach {alias}` first')
    res = aws(run, region, 'ec2', 'describe-instances', '--filters', f'Name=tag:pisot-cluster,Values={n["cluster_file"]}',
              f'Name=instance-state-name,Values={STATES}',
              '--query', 'Reservations[].Instances[].{id:InstanceId,az:Placement.AvailabilityZone,st:State.Name}', timeout=120) or []
    if len(res) != 1:
        raise Stop(f'expected one machine for `{node}` in {region}, found {len(res)}')
    inst = res[0]
    say(f'plan: volume of {size} GB from `{alias}` in {inst["az"]}, attached to `{node}` ({inst["st"]}) as {DEVICE}')
    say(f'cost: at most ${estimate(size)} an hour (gp3 at ${GP3_USD_PER_GB_MONTH}/GB-month, an upper bound) until `detach {alias}`')
    if inst['st'] != 'running':
        say(f'note: `{node}` is {inst["st"]}; the volume attaches now and is there when it starts')
    if dry:
        say('dry run: nothing was created'); return 0
    if not yes:
        if input_is_tty() is False:
            raise Stop('confirmation needed but input is not interactive; pass --yes')
        if not ask('create and attach it? [y/N] ').strip().lower().startswith('y'):
            raise Stop('aborted; nothing was created')
    vol = aws(run, region, 'ec2', 'create-volume', '--availability-zone', inst['az'], '--snapshot-id', snap,
              '--volume-type', 'gp3',
              '--tag-specifications',
              f'ResourceType=volume,Tags=[{{Key={TAG},Value={alias}}},{{Key=Name,Value={TAG}-{alias}}}]')['VolumeId']
    try:
        aws(run, region, 'ec2', 'wait', 'volume-available', '--volume-ids', vol)
        aws(run, region, 'ec2', 'attach-volume', '--volume-id', vol, '--instance-id', inst['id'], '--device', DEVICE)
        aws(run, region, 'ec2', 'wait', 'volume-in-use', '--volume-ids', vol)
    except Stop as e:
        raise Stop(f'{e}\nthe volume for `{alias}` was created and may be half attached: run `detach {alias}` to remove it')
    say(f'attached. When the inspection is over, run: snapshot_volume.py detach {alias}')
    return 0


def input_is_tty():
    try:
        return sys.stdin.isatty()
    except (AttributeError, ValueError):
        return False


def detach(fleet, ids, alias, run, yes, dry, say=print, ask=input):
    region, snap, _ = snapshot_of(fleet, ids, alias)
    vols = tagged_volumes(run, region, alias)
    if not vols:
        say(f'no volume tagged for `{alias}` in {region}; nothing to do'); return 0
    for v in vols:
        if v['snap'] != snap:
            raise Stop(f'a volume tagged `{alias}` was not made from its snapshot; leaving it alone, look at it by hand')
    say(f'{len(vols)} volume(s) for `{alias}` in {region}: ' + ', '.join(v['state'] for v in vols))
    if dry:
        say('dry run: nothing was detached or deleted'); return 0
    if not yes:
        if input_is_tty() is False:
            raise Stop('confirmation needed but input is not interactive; pass --yes')
        if not ask('detach and delete them? [y/N] ').strip().lower().startswith('y'):
            raise Stop('aborted; nothing was changed')
    for v in vols:
        if v.get('att'):
            aws(run, region, 'ec2', 'detach-volume', '--volume-id', v['id'])
        aws(run, region, 'ec2', 'wait', 'volume-available', '--volume-ids', v['id'])
        aws(run, region, 'ec2', 'delete-volume', '--volume-id', v['id'])
    say(f'deleted {len(vols)} volume(s); `{alias}` itself is untouched')
    return 0


def status(fleet, ids, run, say=print):
    entries = ids.get('ids', ids)
    seen = 0
    for d in fleet['disks']['frozen']:
        if d['provider'] != 'aws' or d['alias'] not in entries:
            continue
        region = entries[d['alias']].get('region') or d['place']
        for v in tagged_volumes(run, region, d['alias']):
            seen += 1
            say(f'{d["alias"]}: {region}, {v["gb"]} GB, {v["state"]}, {"attached" if v.get("att") else "not attached"}')
    if not seen:
        say('no snapshot volumes exist')
    return 0


def main(argv=None, run=real_run, say=print, ask=input):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--ids', default=check_fleet.DISK_IDS, help='the private id file (default: docs/disk_ids.local.json)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name in ('attach', 'detach', 'status'):
        p = sub.add_parser(name)
        if name != 'status':
            p.add_argument('alias')
            p.add_argument('--yes', action='store_true')
            p.add_argument('--dry-run', action='store_true')
        if name == 'attach':
            p.add_argument('--node', required=True)
    a = ap.parse_args(argv)
    if not os.path.exists(a.ids):
        print(f'no id file at {a.ids}: it lives on the laptop only (git ignores it); pass --ids PATH', file=sys.stderr)
        return 2
    with open(a.ids, encoding='utf-8') as f:
        ids = json.load(f)
    fleet = check_fleet.load()
    try:
        if a.cmd == 'attach':
            return attach(fleet, ids, a.alias, a.node, run, a.yes, a.dry_run, say, ask)
        if a.cmd == 'detach':
            return detach(fleet, ids, a.alias, run, a.yes, a.dry_run, say, ask)
        return status(fleet, ids, run, say)
    except Stop as e:
        print('stopped: ' + scrub(e), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
