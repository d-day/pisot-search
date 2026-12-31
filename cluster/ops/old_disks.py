#!/usr/bin/env python3
"""Kept disks of a flex node, and whether each is safe to delete. REPORT ONLY: nothing here deletes anything.

  job.py disks oci-flex-1

A flex node that is reclaimed (or released) leaves its boot disk behind, and its replacement starts on a fresh
disk, so disks pile up and are billed until someone deletes them. This lists them (size, age, domain NUMBER; never
a cloud ID) and says for each one `safe`, `not safe` or `unknown`, with the evidence read from the shared stores:

  not safe  the node's last report says a run folder could not be copied to S3, or a job it ran keeps its results
            only on the machine (and the store shows none in S3)
  unknown   anything the stores cannot prove: the job list or the node's report cannot be read, the node never
            reported, no job of its is on record, or it worked on a proof / queue job (a claim in a work queue names
            the machine by hostname, not by node name, so which cells this node had claimed cannot be matched)
  safe      every job on record for the node is shown BY THE STORE to have ended here with its results in S3 (a data
            note that says `ended`, and results in S3 newer than the run's start); nothing is running there now

The verdict is about the NODE, so it is the same for each of its kept disks (a claim or a result has no disk on it).
`safe` means "nothing the shared stores show is still only on this machine"; it is not a promise about files no store
knows of. A disk is listed only when the cloud read worked: an unreadable list is an error, never "no disks".
There is no delete code in this file; deleting is `oci_disks.sh <cluster> --delete`, which asks you to type the name.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import jobs as J  # noqa: E402

SAFE, NOT_SAFE, UNKNOWN = 'safe', 'not safe', 'unknown'

# What the cluster's own library says: its node name and shape, then one `<id> <domain> <GB> <made>` row per kept disk.
LIST_SCRIPT = ('printf "%s\\n" "$PROVIDER" "${NODE_SHAPE:-fixed}" "${PISOT_NODE_NAME:-$CLUSTER}"; '
               '[ "$PROVIDER" = oci ] && [ "${NODE_SHAPE:-fixed}" = flex ] && { oci_kept_disks || echo "LISTFAILED"; }')


def parse_disks(lines):
    """[{domain, gb, made}] from `<id> <domain> <GB> <made>` rows. The cloud ID is dropped here, at once."""
    out = []
    for ln in lines:
        parts = ln.split()
        if len(parts) < 4:
            continue
        m = re.search(r'AD-?(\d+)\s*$', parts[1], re.I)
        try:
            gb = float(parts[2])
        except ValueError:
            gb = None
        out.append({'domain': int(m.group(1)) if m else None, 'gb': gb, 'made': parts[3]})
    return out


def read_disks(cluster, ops):
    """(status, node, disks): status is 'ok', 'not_flex', 'unreadable'. Unreadable never means "no disks"."""
    rc, text = ops(cluster, LIST_SCRIPT)
    lines = text.splitlines()
    if len(lines) < 3:
        return 'unreadable', None, []
    provider, shape, node = lines[:3]
    if provider != 'oci' or shape != 'flex':
        return 'not_flex', node, []
    if 'LISTFAILED' in lines[3:] or rc != 0:
        return 'unreadable', node, []
    return 'ok', node, parse_disks(lines[3:])


def noted_jobs(store, node):
    """Job ids the shared store has a data note for on this node (kept for good, unlike the node's report)."""
    return sorted(n.rsplit('@', 1)[0] for n in store._list('where') if n.rsplit('@', 1)[-1] == node)


def shown_copied(store, jid, node, spec):
    """(True | False | None, text): does the shared store ITSELF show this job's results are in S3 after it finished
    here? True needs both: the data note `where/<job>@<node>` says `ended` (the node writes that after its copy), and the
    results folder in S3 holds an object at least as new as the run's start. Not the job's settings, and not the node's
    latest report: a replacement machine reports under the same node name and a machine that lost power never says
    what it had not copied. None: the store cannot show it (unreadable, no note, still `running`, nothing in S3)."""
    try:
        note = store.data_of(jid).get(node)
        newest = store.newest_copy(jid, node, program=bool(spec.get('program')))
    except Exception as e:
        return None, f'{jid}: the store cannot be read ({str(e)[:60]})'
    if not note:
        return None, f'{jid}: no data note for this node, so it is not shown that the job ended here'
    if note.get('state') != 'ended':
        return None, (f'{jid}: its data note still says `{note.get("state")}`: the machine stopped before the job ended '
                      f'(or a newer machine is running it), so what it had not copied is not known')
    if newest is None:
        return None, f'{jid}: nothing from this node is in S3 for it'
    first = note.get('first_ts')
    if not isinstance(first, (int, float)) or newest < first:
        return None, f'{jid}: what is in S3 is older than this run, or the run start is unknown'
    return True, f'{jid}: ended here and its results are in S3 (newest object after the run started)'


def judge_node(node, store, now=None):
    """(verdict, evidence, missing) for the node's kept disks, from the shared stores."""
    evidence, missing = [], []
    try:
        reports = store.nodes()
        noted = noted_jobs(store, node)
    except Exception as e:      # an unreadable store is "cannot tell", never "nothing there"
        return UNKNOWN, [], [f'the job list or its data notes cannot be read ({str(e)[:100]})']
    rep = reports.get(node)
    if rep is None:
        return UNKNOWN, [], [f'{node} has no report in the job list (it never reported, or the report was removed)']
    not_copied = sorted(str(j) for j in (rep.get('not_copied') or []))
    jobs = sorted(set(noted) | {str(j) for j in (rep.get('ran_jobs') or [])} | ({rep['job']} if rep.get('job') else set()))
    if not_copied:
        evidence.append(f'its last report says the run folder of {", ".join(not_copied)} was not copied to S3')
    if rep.get('job'):
        missing.append(f'{node} has a job running now ({rep["job"]}): its disk is in use, so nothing can be called safe')
    if not jobs:
        missing.append('no job is on record for this node (its report keeps only the latest few, and no data note exists)')
    unsure, lone = [], []
    for jid in jobs:
        try:
            spec = store.get(jid)
        except Exception as e:
            unsure.append(f'{jid}: its job file cannot be read ({str(e)[:60]})')
            continue
        if spec is None:
            unsure.append(f'{jid}: the job file is gone, so it cannot be said where its results went')
        elif spec.get('proof') or spec.get('queue'):
            unsure.append(f'{jid}: a proof/queue job; its claims name the machine by hostname, not by node name, so '
                          f'the cells {node} had claimed cannot be matched to it')
        else:
            ok, text = shown_copied(store, jid, node, spec)
            if ok:
                evidence.append(text)
            elif not (J.copies_results(spec) or spec.get('program')):
                lone.append(f'{jid}: it does not copy its results to S3, so they exist only on the machine')
            else:
                unsure.append(text)
    evidence += lone
    if not_copied or lone:
        return NOT_SAFE, evidence, missing + unsure
    if unsure or missing:
        return UNKNOWN, evidence, missing + unsure
    return SAFE, evidence, []


def report(cluster, store, ops, say=print):
    """Print the kept disks of one flex cluster with a verdict each. Returns 0, or 1 when the disks could not be listed."""
    status, node, disks = read_disks(cluster, ops)
    if status == 'unreadable':
        say(f'{cluster}: the kept disks could not be listed (the cloud read failed), so nothing can be said about them')
        return 1
    if status == 'not_flex':
        say(f'{cluster}: not a flex Oracle node (NODE_SHAPE=flex); this report is only for those')
        return 1
    if not disks:
        say(f'{cluster}: no kept disks')
        return 0
    verdict, evidence, missing = judge_node(node, store)
    say(f'{cluster}: {len(disks)} kept disk(s), billed until deleted. Report only: nothing is deleted here.')
    for d in disks:
        gb = f'{d["gb"]:g} GB' if d['gb'] is not None else 'size unknown'
        say(f'  {gb}, made {d["made"]}, domain {d["domain"] if d["domain"] is not None else "?"}: {verdict.upper()}')
    for line in evidence:
        say(f'    evidence: {line}')
    for line in missing:
        say(f'    missing: {line}')
    say('  (the verdict is about the node: a claim or a result has no disk on it. To delete: oci_disks.sh '
        f'{cluster} --delete, which asks you to type the name.)')
    return 0
