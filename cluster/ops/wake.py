#!/usr/bin/env python3
"""Start the machines a queued job needs (docs/JOBS.md, "Wake nodes").

  job.py start bench-1 --t 9 ... --wake 2       queue the job, then start up to 2 nodes
  job.py wake bench-1 [--wake 2] [--dry-run]    start nodes for a job that is already queued
  evaluate.py run cut-7 ... --wake 1

It runs once, on this machine, and starts nothing without a confirmation (or --yes). Nodes power
themselves off after the grace period when no job is left, so nothing here stops a machine.

A node is started only when ALL of these hold; anything unreadable means no:
  * its cluster file says WAKE=auto (not local, and inside the job's --node / owner / --same-node-as set);
  * if the job sets --disk-gb, its last report shows enough free disk (+ 20% room, crediting prior growth);
  * no person parked it. A marker the node wrote itself for "out of work", "idle" or "job done"
    is fine. Budget cap, crash loop, failed self-test and unreadable markers are not;
  * its last report to the job list says it powers itself off when idle (a held node does not);
  * its status feed can be read and is under 95% of its budget, and the budget is at most $30.
Nodes already running or starting count toward the number asked for.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, 'cluster'))
sys.path.insert(0, os.path.join(REPO, 'cluster', 'orchestrator'))
import jobs as J  # noqa: E402
import watchdog as W  # noqa: E402  (starting nodes from Python, reading S3 and the markers)

WAKE_MAX = 2            # nodes one command may start
NODE_BUDGET_MAX = 30.0  # a node's own cap, in dollars
FLEET_HARD, FLEET_WARN = 200.0, 160.0   # the smaller cloud total (Amazon, $200)
BUDGET_FRACTION = 0.95
# What a node writes in its own marker when it powers off with nothing wrong (run.sh).
OK_NODE_REASONS = ('out of work', 'idle', 'job done', 'test run done', 'job done earlier')


def marker_verdict(marker):
    """Why a parked node must stay off, or None if it may start. marker: None, a dict or 'unreadable'."""
    if marker is None:
        return None
    if not isinstance(marker, dict):
        return 'its parked marker cannot be read'
    reason = str(marker.get('reason') or '')
    if marker.get('by') == 'node' and any(ok in reason for ok in OK_NODE_REASONS):
        return None
    return f'parked ({marker.get("by") or "someone"}: {reason or "no reason"})'


def judge(c, job, owner=None, allowed_nodes=None):
    """('start' | 'up' | 'skip', why) for one cluster. c is a dict from gather()."""
    if c['provider'] == 'local':
        return 'skip', 'this PC runs its own node: use test.sh'
    if c['wake'] != 'auto':
        return 'skip', 'WAKE=auto is not set in its cluster file'
    if job['nodes'] and c['node'] not in job['nodes']:
        return 'skip', 'the job is limited to other nodes'
    if owner and c['node'] != owner:
        return 'skip', f'owned by {owner} (its local files are there)'
    if allowed_nodes is not None:
        if not allowed_nodes:
            return 'skip', f'waiting for {job["same_node_as"]} to run on a node first'
        if c['node'] not in allowed_nodes:
            return 'skip', f'needs the node that ran {job["same_node_as"]} ({", ".join(allowed_nodes)})'
    rep = c['report']
    if job.get('disk_gb') and rep:
        free = rep.get('disk_free_gb')
        if free is None:
            return 'skip', 'its last report has no free disk space (older node)'
        grew = (rep.get('disk_job_growth_gb') or {}).get(job['id'], 0)
        fits, need = J.disk_ok(job, free, grew)
        if not fits:
            return 'skip', f'only {free:g} GB free (needs {need} GB)'
    if c['state'] in ('running', 'pending'):
        return 'up', f'already {c["state"]}'
    if c['state'] != 'stopped':
        return 'skip', f'its state is {c["state"] or "unknown"}, not stopped'
    why = marker_verdict(c['marker'])
    if why:
        return 'skip', why
    if not rep:
        return 'skip', 'it has never reported to the job list: start it once with start.sh'
    if not rep.get('idle_poweroff'):
        return 'skip', 'its last report does not say it powers off when idle (held, or an older node)'
    budget = c['budget']
    if not 0 < budget <= NODE_BUDGET_MAX:
        return 'skip', f'its budget is ${budget:.2f}; it must be set and at most ${NODE_BUDGET_MAX:.0f}'
    feed = c['feed']
    if not isinstance(feed, dict):
        return 'skip', 'its status feed cannot be read'
    spent = float(feed.get('cum_usd', feed.get('est_usd', 0)) or 0)
    if spent >= budget * BUDGET_FRACTION:
        return 'skip', f'it has spent ${spent:.2f} of ${budget:.2f}'
    return 'start', f'${c["hourly"]:.2f}/h, ${budget - spent:.2f} of budget left'


def plan(job, clusters, wanted, unfinished=None, fleet_spent=0.0, owner=None, allowed_nodes=None):
    """[(name, action, why)] for the clusters, in the order to try them.
    wanted: how many nodes to have working on the job (capped at WAKE_MAX, 1 for an --alone job,
    and at the cells still unfinished). fleet_spent: modelled dollars all nodes have spent so far."""
    cap = 1 if not job['shared'] else min(wanted, WAKE_MAX)
    if unfinished is not None:
        cap = min(cap, unfinished)
    verdicts = [(c, *judge(c, job, owner=owner, allowed_nodes=allowed_nodes))
                for c in sorted(clusters, key=lambda c: (c['hourly'], c['name']))]
    up = sum(1 for _, action, _ in verdicts if action == 'up')
    out, room, budget_total = [], max(0, cap - up), fleet_spent
    for c, action, why in verdicts:
        if action == 'start':
            worst = c['budget'] - float((c['feed'] or {}).get('cum_usd', 0) or 0)
            if room <= 0:
                action, why = 'skip', f'enough nodes ({cap}) are already wanted'
            elif budget_total + worst > FLEET_HARD:
                action, why = 'skip', (f'the fleet would pass ${FLEET_HARD:.0f} '
                                       f'(${budget_total:.2f} spent, modelled, plus ${worst:.2f} of its budget)')
            else:
                room -= 1
                budget_total += worst
                if budget_total > FLEET_WARN:
                    why += f'; WARNING: the fleet could reach ${budget_total:.2f}, over ${FLEET_WARN:.0f}'
        out.append((c['name'], action, why))
    return out


# ---- gathering the facts (cloud calls; replaced by fakes in the tests) -----------------
def _gather_one(name, reports, ops, read):
    rc, text = ops(name, 'printf "%s\\n" "$PROVIDER" "${WAKE:-}" "${PISOT_NODE_NAME:-$CLUSTER}" '
                         '"${PISOT_STATUS_S3_URI:-}" "${PISOT_BUDGET_USD:-0}" "${PISOT_HOURLY_USD:-0}"; '
                         'if [ "$PROVIDER" != local ] && [ "${WAKE:-}" = auto ]; then node_state; else echo ""; fi')
    if rc:
        return None
    provider, wake, node, status, budget, hourly, *state = (text.splitlines() + [''] * 7)[:7]
    num = lambda x: float(x) if x.replace('.', '', 1).isdigit() else 0.0
    c = {'name': name, 'provider': provider, 'wake': wake, 'node': node, 'budget': num(budget),
         'hourly': num(hourly), 'state': (state[0] if state else '') or '', 'marker': None,
         'feed': None, 'report': reports.get(node)}
    if status and provider != 'local':
        if wake == 'auto':
            kind, raw = read(W.parked_uri(status, name))
            if kind == 'ok':
                try:
                    c['marker'] = W.parse_json(raw)
                except ValueError:
                    c['marker'] = 'unreadable'
            elif kind == 'error':
                c['marker'] = 'unreadable'
        kind, raw = read(status)
        if kind == 'ok':
            try:
                c['feed'] = W.parse_json(raw)
            except ValueError:
                pass
    return c


def gather(names, reports, ops=W.ops, read=W.s3_read):
    if not names:
        return []
    if len(names) == 1:
        one = _gather_one(names[0], reports, ops, read)
        return [] if one is None else [one]
    with ThreadPoolExecutor(max_workers=min(8, len(names))) as pool:
        return [c for c in pool.map(lambda n: _gather_one(n, reports, ops, read), names) if c is not None]


def start_node(name, ops=W.ops):
    rc, _ = ops(name, 'bash "$OPS_DIR/start.sh" "$CLUSTER" --no-wait --yes >&2', timeout=600)
    return rc == 0


def run(job, store, wanted, dry_run=False, yes=False, say=print, ask=input, ops=W.ops, read=W.s3_read,
        names=None, reports=None):
    """Plan and (after confirmation) start nodes for the job. Returns the names started."""
    reports = store.nodes() if reports is None else reports
    owner = None if job.get('shared', True) else getattr(store, 'owner', lambda _: None)(job['id'])
    allowed_nodes = None
    if job.get('same_node_as'):
        finder = getattr(store, 'job_nodes', None)
        allowed_nodes = finder(job['same_node_as'], reports=reports) if finder else []
    names = names if names is not None else _list_clusters(ops)
    clusters = gather(names, reports, ops, read)
    fleet = sum(float((c['feed'] or {}).get('cum_usd', 0) or 0) for c in clusters)
    steps = plan(job, clusters, wanted, fleet_spent=fleet, owner=owner, allowed_nodes=allowed_nodes)
    for name, action, why in steps:
        say(f'  {name:<14} {action:<6} {why}')
    todo = [name for name, action, _ in steps if action == 'start']
    if not todo:
        say('nothing to start')
        return []
    if dry_run:
        say(f'dry run: would start {", ".join(todo)}')
        return []
    if not yes and ask(f'Start {", ".join(todo)}? This costs money while they run. [y/N] ').strip().lower() != 'y':
        say('not started')
        return []
    started = []
    for name in todo:
        if start_node(name, ops):
            started.append(name)
            say(f'{name}: starting')
        else:
            say(f'{name}: could not start it; run the command again to try another node')
    return started


def _list_clusters(ops):
    d = os.path.join(W.OPS, 'clusters')
    try:
        return sorted(f[:-4] for f in os.listdir(d) if f.endswith('.env'))
    except OSError:
        return []
