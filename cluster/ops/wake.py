#!/usr/bin/env python3
"""Start the machines a queued job needs (docs/JOBS.md, "Wake nodes").

  job.py start bench-1 --t 9 ... --wake 2       queue the job, then start up to 2 nodes
  job.py wake bench-1 [--wake 2] [--dry-run]    start nodes for a job that is already queued
  evaluate.py run cut-7 ... --wake 1
  job.py start bench-1 --t 9 ... --wake auto    the system picks the node: one that is up already, else the cheapest
  job.py start bench-1 --t 9 ... --wake auto --prefer fastest
                                                a one-off test: one that is up already, else the node with the most cores

`--wake auto` never asks which node. It prints one `placement:` line with the pick. The only question left is
about money, and only when a machine has to be powered on; with no one to ask, it says how to approve.

It runs once, on this machine, and starts nothing without a confirmation (or --yes). Nodes power
themselves off after the grace period when no job is left, so nothing here stops a machine.

A node is started only when ALL of these hold; anything unreadable means no:
  * it is not a machine marked as taking no jobs (the orchestrator's);
  * its cluster file says WAKE=auto (not local, and inside the job's --node / owner / --same-node-as set);
  * if the job sets --disk-gb, its last report shows enough free disk (+ 20% room, crediting prior growth);
  * no person parked it. A marker the node wrote itself for "out of work", "idle" or "job done"
    is fine. Budget cap, crash loop, failed self-test and unreadable markers are not;
  * its last report to the job list says it powers itself off when idle (a held node does not);
  * its status feed can be read, the budget is set, and what it has SPENT is under 95% of its budget
    (PISOT_BUDGET_USD in its own cluster file, its only limit); a start
    puts at most what is left of that budget at risk, or the job's own per-node limit (`--budget`) if smaller.
  * it is not busy with another job: a running node whose last report names a different job is never picked,
    because new work would disturb the old (a job pinned to a node by --node, --alone's owner or --same-node-as
    still counts that node as up, since it can run nowhere else).
Nodes already running or starting, and not busy, count toward the number asked for.

A `NODE_SHAPE=flex` node (Oracle, docs/ORACLE.md) is different in one way: with WAKE=auto and no machine
(state `none` or `terminated`) it is started by `node.sh acquire`, which tries shapes, sizes and domains until one is
accepted (or all are refused: exit 3). Then ALSO hold: the job's memory need is passed to `acquire`; the flex limits
(cluster/flex_budget.py: $80 a day, $250 in all, 6 nodes, 2 at 64 vCPU) leave room, where unreadable spend means no;
its price is the HIGHEST its cluster file allows (`FLEX_MAX_HOURLY_USD`). The state `unknown` is never startable.
`PISOT_FLEX_AUTO_START=1` lets `--wake auto` do this without the go/defer question (default: it asks). Fixed
nodes are judged exactly as before.

A node in its grace period (out of work, waiting to power itself off; its job-list report has `grace_until`) counts
as off: it is judged by the rules above like a stopped node, so it is priced, ordered and capped like one and is
never skipped as busy, about to start queued work, or outside-busy. Starting it is then a no-op (`start.sh` says
`already running`); the job is already in the list and the node takes it within its 5 s look at the list.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import shlex
import sys
import threading
import time

import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_STATUS_BASE_URL = 'https://pisot-search-status-773643949985.s3.us-east-2.amazonaws.com'
STATUS_STALE_SEC = 300
NODE_FEED_FRESH_SEC = 300   # a node's own status feed older than this says nothing about what it is doing now
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, 'cluster'))
sys.path.insert(0, os.path.join(REPO, 'cluster', 'orchestrator'))
import flex_budget as FB  # noqa: E402  (money and size limits for flex nodes)
import jobs as J  # noqa: E402
import live_settings as LS  # noqa: E402
import node_facts as NF  # noqa: E402
import watchdog as W  # noqa: E402  (starting nodes from Python, reading S3 and the markers)

AUTO = 'auto'           # --wake auto: the system decides which node, and how many
AUTO_NODES = 1          # ... and "how many" is one: the cheapest node that fits; --wake N asks for more
CHEAPEST, FASTEST = 'cheapest', 'fastest'   # --prefer: which stopped node to start first (default CHEAPEST)
FLEET_HARD, FLEET_WARN = 450.0, 360.0   # modelled dollars, all clouds together (Drew, 2026-12-31; was 300, 240).
                                        # No cloud's own limit is checked here: Amazon's is $200 (docs/BILLED_COST.md)
BUDGET_FRACTION = 0.95
# What a node writes in its own marker when it powers off with nothing wrong (run.sh).
OK_NODE_REASONS = ('out of work', 'idle', 'job done', 'test run done', 'job done earlier')


def node_facts():
    """{node: facts} from the cluster files (cluster/node_facts.py)."""
    return NF.nodes(W.clusters_dir())


def facts_of(c):
    """The facts of one cluster, looked up by its node name, then its cluster name; {} when there are none."""
    known = node_facts()
    return known.get(c.get('node')) or known.get(c.get('name')) or {}


def nodes_that_take_no_jobs():
    """Names of the nodes that take no jobs: the machine that runs the orchestrator, always, and any node whose
    cluster file says PISOT_TAKES_JOBS=no. Unreadable files add none: a guard that cannot look does not block."""
    return {NF.ORCHESTRATOR_HOST} | {name for name, n in node_facts().items() if n.get('takes_jobs') is False}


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


def job_limit(job):
    """Dollars one node may spend on this job per start (`--budget`), or 0 when the job sets none."""
    b = (job or {}).get('budget_usd') or 0
    return float(b) if isinstance(b, (int, float)) and not isinstance(b, bool) and b > 0 else 0.0


def node_vcpus(c):
    """Cores of one node, from its machine type or size in its cluster file, or None when unknown. `--prefer fastest` uses this: more cores is faster, and a node with none known comes last."""
    v = facts_of(c).get('vcpus')
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
        return int(v)
    sizes = (c.get('flex') or {}).get('vcpus')
    return max(sizes) if sizes else None


def order_key(c, prefer=CHEAPEST):
    """Sort key for the order to try nodes in: cheapest first, or (`--prefer fastest`) most cores first,
    then cheapest, then name. The job's own limits (`judge`) and the budget caps (`plan`) apply either way."""
    if prefer == FASTEST:
        return (-(node_vcpus(c) or 0), c['hourly'], c['name'])
    return (c['hourly'], c['name'])


def at_risk(c, job, spent=0.0):
    """Dollars a start could put at risk on this node: what it may still spend of its budget (the budget minus
    what it has SPENT), and no more than the job's per-node limit (`--budget`) when the job sets one.
    The fleet total is checked against this."""
    room = max(0.0, c['budget'] - spent)
    limit = job_limit(job)
    return min(limit, room) if limit else room


def unmanaged_busy(c, now=None):
    """Cores of CPU a node uses outside its own service (a program somebody started by hand), or None when the
    node's own status feed is missing, older than NODE_FEED_FRESH_SEC, or does not say `busy`.
    This is the dashboard's "unmanaged activity" (muse-resume/pipeline/unmanaged_activity.py); the job list's
    report cannot show it, because the program is not a job."""
    feed = c.get('feed')
    if not isinstance(feed, dict):
        return None
    u = feed.get('unmanaged')
    if not isinstance(u, dict) or u.get('state') != 'busy':
        return None
    cores = u.get('cores')
    if not isinstance(cores, (int, float)) or isinstance(cores, bool):
        return None
    try:
        age = (time.time() if now is None else now) - float(feed['updated_ts'])
    except (KeyError, TypeError, ValueError):
        return None
    return float(cores) if age <= NODE_FEED_FRESH_SEC else None


def queued_for_nodes(job, jobs, reports, names, store=None, now=None):
    """{node: [ids of other jobs waiting for it]} for the nodes in `names` (starting, or running with no job).
    A job is waiting when it is on, is not the job being placed, is not a watch, no node has reported working on
    it in the last SILENT_SEC, the node may run it (`--node`, an `--alone` job's owner, `--same-node-as`) and the
    node has not given it up, skipped it for disk or refused it. A node that is starting, or up with no job,
    will take such a job at its next look at the list, so new work would disturb it.
    jobs: {id: job} from the job list; reports: the nodes' reports from the job list."""
    now = time.time() if now is None else now
    taken = {r.get('job') for r in (reports or {}).values()
             if isinstance(r, dict) and r.get('job') and (_report_age(r, now) or 0) <= SILENT_SEC}
    owner_of = getattr(store, 'owner', None)
    nodes_of = getattr(store, 'job_nodes', None)
    out = {n: [] for n in names}
    for j in sorted(jobs.values(), key=J.order):
        if j['id'] == job['id'] or j.get('state') != 'on' or j.get('watch') or j['id'] in taken:
            continue
        owner = owner_of(j['id']) if (j.get('shared') is False and owner_of) else None
        same = (nodes_of(j['same_node_as'], reports=reports) if (j.get('same_node_as') and nodes_of) else None)
        for n in names:
            if j.get('nodes') and n not in j['nodes']:
                continue
            if owner and n != owner:
                continue
            if same is not None and n not in same:
                continue
            rep = (reports or {}).get(n) or {}
            if any(j['id'] in (rep.get(k) or {}) for k in ('given_up', 'skipped_disk', 'refused')):
                continue            # the node has said it will not run it
            out[n].append(j['id'])
    return {n: ids for n, ids in out.items() if ids}


def in_grace(c, now=None):
    """True for a running node with no job that is waiting out its grace period: it has run out of work and
    powers itself off at the deadline in its own report (grace_until, cluster/grace_state.py), unless a job
    arrives first. A deadline that has passed, a paused countdown (stay_up) and a node with a job are not."""
    rep = c.get('report') or {}
    if c.get('state') != 'running' or rep.get('job'):
        return False
    until = rep.get('grace_until')
    if isinstance(until, bool) or not isinstance(until, (int, float)):
        return False
    return until > (time.time() if now is None else now)


POWERING_OFF_SEC = 90   # after a grace deadline: the last upload, the parked marker, the cloud stop and a short sleep


def powering_off(c, now=None):
    """True for a running node with no job that is past its grace deadline, or says it is powering off.
    It has begun to shut down, so a job placed on it would be stranded: it cannot be started (`start.sh` only says
    "already running") and it is no longer a grace period that a job could cut short. A report older than
    POWERING_OFF_SEC past its deadline is treated as an old report, as before."""
    rep = c.get('report') or {}
    if c.get('state') != 'running' or rep.get('job'):
        return False
    feed = c.get('feed')
    if isinstance(feed, dict) and feed.get('powering_off') is True:
        return True
    until = rep.get('grace_until')
    if isinstance(until, bool) or not isinstance(until, (int, float)):
        return False
    late = (time.time() if now is None else now) - until
    return 0 <= late < POWERING_OFF_SEC


FLEX = 'flex'
FLEX_OFF_STATES = ('none', 'terminated')    # a flex node in one of these has no machine: `acquire` may make one
# machines that exist and cost money. `stopped` is among them: a flex node is an Oracle preemptible machine, which cannot
# be stopped at Oracle; `node_state` prints `stopped` when its guest powered itself off while Oracle still says RUNNING,
# and Oracle keeps billing for it. It is released with `node.sh release <cluster>` (never started, never released here).
FLEX_UP_STATES = ('running', 'pending', 'stopping', 'terminating', 'stopped')
STOPPED_FLEX_WHY = ('its guest is off but Oracle may still be billing for the machine, and a preemptible machine cannot '
                    'be started again: release it first with `node.sh release <cluster>`')


def is_flex(c):
    return c.get('node_shape') == FLEX


def flex_acquirable(c):
    """True for a flex node with WAKE=auto and no machine: the one case that starts through `node.sh acquire`.
    An `unknown` state (or any other) is never acquirable: a failed read must not lead to a second paid machine."""
    return is_flex(c) and c.get('state') in FLEX_OFF_STATES


def flex_note(c):
    """The range a flex node may be made in, in words, and the highest price: what the user is asked to approve."""
    f = c.get('flex') or {}
    shapes = f.get('shapes') or []
    sizes = f.get('vcpus') or []
    bits = [f'{shapes[0]}' + (f' (+{len(shapes) - 1} other shape(s) if it is refused)' if len(shapes) > 1 else '')
            if shapes else 'the shapes in its cluster file']
    bits.append(' or '.join(str(v) for v in sizes) + ' vCPU' if sizes else 'the sizes in its cluster file')
    mem = f.get('memory_gb')
    bits.append(f'{mem:g} GB or more' if mem else 'the memory in its cluster file')
    return f'flex, tried in order: {"; ".join(bits)}; HIGHEST price ${c["hourly"]:.2f}/h'


def judge(c, job, owner=None, allowed_nodes=None, queued=None, now=None):
    """('start' | 'up' | 'skip', why) for one cluster. c is a dict from gather().
    queued: {node: [job ids]} from queued_for_nodes(): a starting or idle node with jobs waiting for it is not free.
    A node in its grace period counts as off: it is judged by the rules for a stopped node (budget, cost, order)
    and never as `up` (docs/JOBS.md, "Grace counts as off"). Two differences from a stopped node: it is still
    skipped for queued work it is about to start (a stopped node is protected by `pending` once started; a node
    in grace is not), and a node past its deadline is skipped as powering off."""
    if c['provider'] == 'local':
        return 'skip', 'this PC runs its own node: use test.sh'
    if c['name'] in nodes_that_take_no_jobs() or c['node'] in nodes_that_take_no_jobs():
        return 'skip', 'it takes no jobs (it runs the orchestrator, or its cluster file says PISOT_TAKES_JOBS=no)'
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
    if rep and any(job['id'] in (rep.get(k) or {}) for k in ('given_up', 'refused')):
        return 'skip', 'it already gave up on or refused this job'
    if job.get('disk_gb') and rep:
        free = rep.get('disk_free_gb')
        if free is None:
            return 'skip', 'its last report has no free disk space (older node)'
        grew = (rep.get('disk_job_growth_gb') or {}).get(job['id'], 0)
        fits, need = J.disk_ok(job, free, grew)
        if not fits:
            return 'skip', f'only {free:g} GB free (needs {need} GB)'
    if job.get('memory_gb') and not flex_acquirable(c):
        fits, need = J.memory_ok(job, (rep or {}).get('memory_gb'))
        if not fits:
            have = (rep or {}).get('memory_gb')
            return 'skip', (f'it has {have:g} GB of memory (needs {need} GB)' if isinstance(have, (int, float))
                            and not isinstance(have, bool) else
                            f'its last report has no memory size (older node); the job needs {need} GB')
    if powering_off(c, now):
        return 'skip', 'it is powering off (its grace period ended): start the job again once it is off'
    grace = in_grace(c, now)
    if grace and not (job['nodes'] or owner or allowed_nodes):
        waiting = (queued or {}).get(c['node'])
        if waiting:     # a job is already queued for it and it takes the job within 5 s: do not give it a second one
            return 'skip', (f'in its grace period, about to start work for {len(waiting)} queued job(s) '
                            f'({", ".join(waiting[:3])}{", ..." if len(waiting) > 3 else ""}): new work would disturb it')
    if c['state'] in ('running', 'pending') and not grace:
        why = marker_verdict(c['marker'])
        if why:
            return 'skip', why
        busy = (rep or {}).get('job') if c['state'] == 'running' else None
        pinned = bool(job['nodes'] or owner or allowed_nodes)   # the job can run nowhere else: leave it to queue
        if busy and busy != job['id'] and not pinned:
            return 'skip', f'busy with {busy}: new work would disturb it'
        waiting = (queued or {}).get(c['node'])
        if waiting and not pinned and busy != job['id']:      # starting, or running with no job yet
            return 'skip', (f'{"starting" if c["state"] == "pending" else "about to start work"} for '
                            f'{len(waiting)} queued job(s) ({", ".join(waiting[:3])}'
                            f'{", ..." if len(waiting) > 3 else ""}): new work would disturb it')
        outside = unmanaged_busy(c)
        if outside is not None and not pinned:
            return 'skip', f'busy with unmanaged activity ({outside:.1f} cores outside its service): new work would disturb it'
        return 'up', f'already {c["state"]}'
    if is_flex(c) and c['state'] == 'stopped':
        return 'skip', STOPPED_FLEX_WHY
    if c['state'] != 'stopped' and not grace and not flex_acquirable(c):
        return 'skip', f'its state is {c["state"] or "unknown"}, not stopped'
    flex = is_flex(c)
    if flex and not (c.get('flex') or {}).get('max_hourly', 0) > 0:
        return 'skip', 'FLEX_MAX_HOURLY_USD is not set in its cluster file (a flex node needs its price limit)'
    why = marker_verdict(c['marker'])
    if why:
        return 'skip', why
    first = False
    if not rep:
        # A flex node with no machine has never had to report: nothing can be held on it. That holds only when the job
        # list was really read (run() says so); otherwise a missing report is "cannot tell", and it is refused.
        if flex_acquirable(c) and c.get('reports_read') is True:
            first = True
        else:
            return 'skip', 'it has never reported to the job list: start it once with start.sh'
    elif not rep.get('idle_poweroff'):
        return 'skip', 'its last report does not say it powers off when idle (held, or an older node)'
    cap = c['budget']
    if not cap > 0:
        return 'skip', 'its budget is not set'
    feed = c['feed']
    if flex and c.get('feed_read') == 'missing':
        feed = {}                   # no feed yet is a fact (nothing has run), not a failed read
    if not isinstance(feed, dict):
        return 'skip', 'its status feed cannot be read'
    spent = float(feed.get('cum_usd', feed.get('est_usd', 0)) or 0)
    if spent >= cap * BUDGET_FRACTION:
        return 'skip', f'it has spent ${spent:.2f} of its ${cap:.2f} cap'
    left = f'${c["hourly"]:.2f}/h, ${cap - spent:.2f} of its ${cap:.2f} cap left'
    if flex:
        left = f'{flex_note(c)}; ${cap - spent:.2f} of its ${cap:.2f} cap left'
        if flex_acquirable(c):
            left = 'no machine yet' + ('; this is its first start (it has never reported)' if first else '') + ': ' + left
    return 'start', f'in its grace period, counted as off; {left}' if grace else left


FLEX_CLEAR_STATES = FLEX_OFF_STATES + FLEX_UP_STATES


def flex_counts_up(c):
    """A flex machine the limits count: any state but `none` and `terminated`. That includes `stopped` (Oracle may
    still bill it), `unknown` and an empty state (the last two also refuse the start, see flex_unclear)."""
    return is_flex(c) and c.get('state') not in FLEX_OFF_STATES


def flex_unclear(clusters):
    """Names (with the reason) of flex clusters whose machine cannot be told, plus clusters whose file could not be
    loaded at all (they may be flex). Any one of them refuses every flex start: a paid machine may be running there."""
    bad = [f'{x["name"]} (state {x.get("state") or "empty"})' for x in clusters
           if is_flex(x) and x.get('state') not in FLEX_CLEAR_STATES]
    bad += [f'{n} (its cluster file or machine state could not be read)' for n in getattr(clusters, 'failed', [])]
    return bad


def flex_room(c, spent):
    """What a flex node can still spend of its OWN budget, whatever job it takes next: the day and total limits use
    this, not the job's --budget (the machine may take other jobs after this one)."""
    return max(0.0, c['budget'] - spent)


def flex_up_entry(c, now, s):
    """One flex machine that exists, as flex_budget counts it: its size (None if unknown) and what it can still spend today."""
    spent = float((c.get('feed') or {}).get('cum_usd', 0) or 0)
    room = max(0.0, c['budget'] - spent)
    return {'name': c['name'], 'vcpus': (c.get('flex_now') or {}).get('vcpus'),
            'exposure': FB.exposure_usd((c.get('flex') or {}).get('max_hourly') or 0, room, now)}


def flex_gate(c, job, up_flex, facts, now, s, worst):
    """(ok, why, sizes) for starting flex node `c`: the flex limits (cluster/flex_budget.py). `facts` is what
    flex_budget.facts() returned (or None when nobody read the spend, which refuses). `up_flex` grows with each accepted
    start, so several starts in one plan count each other."""
    if facts is None:
        return False, 'the flex limits were not checked, so no flex node is started', []
    f = c.get('flex') or {}
    state = dict(facts, up=up_flex, now=now)
    new = {'name': c['name'], 'vcpus': list(f.get('vcpus') or []) or [None],
           'exposure': FB.exposure_usd(f.get('max_hourly') or 0, worst, now)}
    return FB.check_start(state, new, s)


def plan(job, clusters, wanted, unfinished=None, fleet_spent=0.0, owner=None, allowed_nodes=None, prefer=CHEAPEST,
         queued=None, flex_facts=None, flex_settings=None, now=None, refused=(), others=()):
    """[(name, action, why)] for the clusters, in the order to try them.
    wanted: how many nodes to have working on the job (1 for an --alone job, and capped
    at the cells still unfinished; the money limits below still apply). fleet_spent: modelled dollars all nodes have spent so far.
    prefer: CHEAPEST (the default) or FASTEST, the order to try stopped nodes in.
    flex_facts: what flex_budget.facts() read (a callable giving it is fine, called once, only if a flex node would
    start); without it no flex node starts. flex_settings: flex_budget.settings(). refused: nodes whose `acquire`
    said no capacity in this run; they are skipped and the next node is tried. others: clusters that may not start in
    this run (a run limited to some names) but still count for the flex limits.
    A flex node that starts gets `c['flex_pick'] = {'vcpus': [...], 'narrowed': bool}`: the sizes to pass on."""
    now = time.time() if now is None else now
    cap = 1 if not job['shared'] else wanted
    if unfinished is not None:
        cap = min(cap, unfinished)
    verdicts = [(c, *judge(c, job, owner=owner, allowed_nodes=allowed_nodes, queued=queued))
                for c in sorted(clusters, key=lambda c: order_key(c, prefer))]
    up = sum(1 for _, action, _ in verdicts if action == 'up')
    out, room, budget_total = [], max(0, cap - up), fleet_spent
    flex_s = flex_settings or FB.settings()
    up_flex, facts, facts_read = None, None, False
    counted = FactList(list(clusters) + list(others))
    counted.failed = list(getattr(clusters, 'failed', ())) + list(getattr(others, 'failed', ()))
    unclear = flex_unclear(counted)
    for c, action, why in verdicts:
        if action == 'start' and c['name'] in refused:
            action, why = 'skip', 'Oracle had no capacity for it a moment ago (every shape and size tried was refused)'
        if action == 'start':
            worst = at_risk(c, job, spent=float((c['feed'] or {}).get('cum_usd', 0) or 0))
            if room <= 0:
                action, why = 'skip', f'enough nodes ({cap}) are already wanted'
            elif budget_total + worst > FLEET_HARD:
                action, why = 'skip', (f'the fleet would pass ${FLEET_HARD:.0f} '
                                       f'(${budget_total:.2f} spent, modelled, plus ${worst:.2f} of its budget)')
            else:
                ok = True
                if is_flex(c) and unclear:
                    ok, action = False, 'skip'
                    why = 'no flex node is started: the machine of ' + ', '.join(unclear) + ' cannot be told'
                elif is_flex(c):
                    if not facts_read:
                        facts, facts_read = (flex_facts() if callable(flex_facts) else flex_facts), True
                    if up_flex is None:
                        up_flex = [flex_up_entry(x, now, flex_s) for x in counted
                                   if flex_counts_up(x) and x['name'] != c['name']]
                    spent_here = float((c['feed'] or {}).get('cum_usd', 0) or 0)
                    ok, fwhy, sizes = flex_gate(c, job, up_flex, facts, now, flex_s, flex_room(c, spent_here))
                    if ok:
                        narrowed = sizes != list((c.get('flex') or {}).get('vcpus') or [None])
                        c['flex_pick'] = {'vcpus': [v for v in sizes if v], 'narrowed': narrowed}
                        up_flex.append({'name': c['name'], 'vcpus': max(sizes) if all(sizes) else None,
                                        'exposure': FB.exposure_usd((c.get('flex') or {}).get('max_hourly') or 0,
                                                                    flex_room(c, spent_here), now)})
                        why += f'; {fwhy}' + ('; the big sizes are full, so only the smaller ones are tried' if narrowed else '')
                    else:
                        action, why = 'skip', fwhy
                if ok:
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
                         'if [ "$PROVIDER" != local ] && [ "${NODE_SHAPE:-fixed}" = flex ]; then '
                         # flex: the checked read (lib.sh `node_state_checked`: `none` only when asked twice); without that
                         # function the state is `unknown`, so no flex node starts. Whatever its WAKE.
                         '{ type node_state_checked >/dev/null 2>&1 && node_state_checked || echo unknown; }; '
                         'else if [ "$PROVIDER" != local ] && [ "${WAKE:-}" = auto ]; then node_state; else echo ""; fi; fi; '
                         'printf "%s\\n" "${NODE_SHAPE:-fixed}" "${FLEX_SHAPES:-}" "${FLEX_VCPUS:-}" '
                         '"${FLEX_MEMORY_GB:-}" "${FLEX_MAX_HOURLY_USD:-}" "${PISOT_LIVE_SETTINGS:-1}"')
    if rc:
        return None
    lines = text.splitlines() + [''] * 13
    (provider, wake, node, status, budget, hourly, *state), flex_lines = lines[:7], lines[7:12]
    num = lambda x: float(x) if x.replace('.', '', 1).isdigit() else 0.0
    c = {'name': name, 'provider': provider, 'wake': wake, 'node': node, 'budget': num(budget),
         'hourly': num(hourly), 'state': (state[0] if state else '') or '', 'marker': None,
         'feed': None, 'report': reports.get(node) if reports else None}
    if lines[12].strip() == '0':
        c['live_off'] = True
    if flex_lines[0].strip() == FLEX:       # anything else (unset, `fixed`, a typo) is a fixed node, as on main
        shapes, vcpus, mem, top = flex_lines[1:5]
        c['node_shape'] = FLEX
        c['flex'] = {'shapes': shapes.split(), 'vcpus': [int(v) for v in vcpus.split() if v.isdigit()],
                     'memory_gb': num(mem) or None, 'max_hourly': num(top)}
        if c['state'] in FLEX_OFF_STATES:
            c['hourly'] = c['flex']['max_hourly']       # no machine yet: judged and ordered at the highest price it may cost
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
        c['feed_read'] = kind
        if kind == 'ok':
            try:
                c['feed'] = W.parse_json(raw)
            except ValueError:
                c['feed_read'] = 'error'
        if is_flex(c):      # public status file (Interface C): size of a running machine, and the last account refusal
            info = flex_status(status, name, read)
            c['account_limit_ts'] = account_limit_ts(info)
            if c['state'] not in FLEX_OFF_STATES:       # a machine (or an unclear state): its size, unknown counts as big
                c['flex_now'] = {'vcpus': flex_now_vcpus(info)}
    return c


def flex_status(status, cluster, read):
    """The public `status_flex_<cluster>.json` (written by node.sh) as a dict, or None when it cannot be read.
    The file is for display and hints; None is never evidence of anything."""
    try:
        base = status.rsplit('/', 1)[0]
        kind, raw = read(f'{base}/status_flex_{cluster}.json')
        if kind != 'ok':
            return None
        d = W.parse_json(raw)
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def flex_now_vcpus(info):
    """vCPU of the machine a flex cluster has now (from its status file), or None when unknown: an unknown size counts as big."""
    v = (info or {}).get('vcpus')
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None


def account_limit_ts(info):
    """When a flex status file says `state` = `account_limit`: its `updated_ts`, else None. Only the file's STATE starts
    the wait: an `account_limit` attempt at a larger size, followed by a smaller size that was accepted, does not."""
    if not isinstance(info, dict) or info.get('state') != 'account_limit':
        return None
    ts = info.get('updated_ts')
    return ts if isinstance(ts, (int, float)) and not isinstance(ts, bool) else None


class FactList(list):
    """The cluster facts, plus `failed`: names whose cluster file or state could not be read. A failed cluster
    may be a flex node with a paid machine, so the flex limits refuse while any exists (flex_unclear)."""
    failed = ()


def gather_facts(names, ops=W.ops, read=W.s3_read):
    """Everything about the clusters that does not depend on the job or on the job list's reports
    (cluster file, cloud state, parked marker, status feed). 'report' is left empty: see attach_reports()."""
    out = FactList()
    if not names:
        return out
    if len(names) == 1:
        got = [_gather_one(names[0], {}, ops, read)]
    else:
        with ThreadPoolExecutor(max_workers=min(8, len(names))) as pool:
            got = list(pool.map(lambda n: _gather_one(n, {}, ops, read), names))
    out.extend(c for c in got if c is not None)
    out.failed = [n for n, c in zip(names, got) if c is None]
    return out


def attach_reports(clusters, reports):
    for c in clusters:
        c['report'] = reports.get(c['node'])
    return clusters


def gather(names, reports, ops=W.ops, read=W.s3_read):
    return attach_reports(gather_facts(names, ops, read), reports)


def apply_live_budgets(clusters, store, say=print):
    """Put the live PISOT_BUDGET_USD (docs/LIVE_SETTINGS.md) in place of the cluster file's budget, on the clusters
    that have one set. A cluster whose file sets no budget (its node runs no budget guard) or says
    PISOT_LIVE_SETTINGS=0 keeps its own. When the bucket cannot be read the cluster file's value stays, and say()
    tells so."""
    if not hasattr(store, 'live_read'):
        return clusters
    mine = [c for c in clusters if c['budget'] > 0 and not c.get('live_off')]
    got, unread = LS.live_budgets(store, [c['node'] for c in mine])
    for c in mine:
        if c['node'] in got:
            c['budget'] = got[c['node']]
        elif c['node'] in unread:
            say(f'wake: {c["node"]}: live budget unreadable, using the cluster file\'s ${c["budget"]:g} '
                f'({unread[c["node"]]})')
    return clusters


class Prefetch:
    """gather_facts() running in a background thread, started before the job is written, so the slow
    cloud reads overlap the job-list work. It decides nothing: run() still plans, checks and starts only
    after the job is in the list, from these facts plus the reports read afterwards."""

    def __init__(self, names=None, ops=W.ops, read=W.s3_read, clock=time.time):
        self.clock = clock
        self.began = clock()
        self.finished = None
        self._value = self._error = None
        self._thread = threading.Thread(target=self._work, args=(names, ops, read), daemon=True)
        self._thread.start()

    def _work(self, names, ops, read):
        try:
            self._value = gather_facts(_list_clusters(ops) if names is None else names, ops, read)
        except BaseException as e:  # re-raised in result(), where run() would have raised it before
            self._error = e
        self.finished = self.clock()

    def result(self):
        """(clusters, seconds the gathering took, seconds this call waited for it)."""
        asked = self.clock()
        self._thread.join()
        if self._error is not None:
            raise self._error
        return self._value, self.finished - self.began, max(0.0, self.finished - asked)


def count_arg(text):
    """argparse type for --wake: a number of nodes, or `auto` to let the system decide how many (and which)."""
    if text == AUTO:
        return AUTO
    try:
        n = int(text)
    except ValueError:
        n = 0
    if n < 1:
        raise argparse.ArgumentTypeError(f'{text!r}: a number of nodes (1 or more), or "{AUTO}"')
    return n


def count_prefer(text):
    """argparse type for --prefer."""
    if text not in (CHEAPEST, FASTEST):
        raise argparse.ArgumentTypeError(f'{text!r}: "{CHEAPEST}" (the default) or "{FASTEST}"')
    return text


def placement_line(steps, clusters, todo, prefer=CHEAPEST):
    """One plain line that says where `--wake auto` put the job, so no one has to ask which node."""
    price = {c['name']: c['hourly'] for c in clusters}
    cores = {c['name']: node_vcpus(c) for c in clusters}
    grace = {c['name'] for c in clusters if in_grace(c)}
    up = [name for name, action, _ in steps if action == 'up']
    if up:
        return f'placement: {", ".join(up)} already up and can take it; nothing to power on'
    flex = {c['name']: c for c in clusters if is_flex(c)}
    if todo and flex:
        extra = {n: f' [{flex_note(flex[n])}]' for n in todo if n in flex}
    else:
        extra = {}
    if todo:
        note = lambda n: ', in its grace period, counted as off' if n in grace else extra.get(n, '')   # noqa: E731
        if prefer == FASTEST:
            return ('placement: no node is up that can take it; picked ' +
                    ', '.join(f'{n} (fastest eligible, {cores[n] or "?"} vCPU, ${price.get(n, 0):.2f}/h{note(n)})'
                              for n in todo))
        return ('placement: no node is up that can take it; picked ' +
                ', '.join(f'{n} (cheapest eligible, {"up to " if n in flex else ""}${price.get(n, 0):.2f}/h{note(n)})'
                          for n in todo))
    return 'placement: no node can take it right now (the reasons are listed above)'


def start_node(name, ops=W.ops):
    rc, _ = ops(name, 'bash "$OPS_DIR/start.sh" "$CLUSTER" --no-wait --yes >&2', timeout=600)
    return rc == 0


# What one flex start came to (the exit codes of `node.sh acquire`, docs/JOBS.md "Flex nodes").
STARTED, NO_CAPACITY, REFUSED, UNSURE, ACCOUNT_LIMIT = 'started', 'no_capacity', 'refused', 'unsure', 'account_limit'


def flex_acquire(name, job, sizes, ops=W.ops, max_hourly=None):
    """Run `node.sh acquire` for one flex cluster. Exit 0: a machine is running or was created. Exit 3: every choice
    was refused for capacity or quota and nothing was created. Exit 4: Oracle refuses every new machine on the
    account for now; nothing was created and no other node is worth trying. Anything else (1, a timeout, a crash) is UNSURE:
    a machine may exist, so nobody may assume it does not."""
    args = ''
    if job.get('memory_gb'):
        args += f' --memory-gb {int(job["memory_gb"])}'
    if sizes:
        args += ' --vcpus ' + shlex.quote(' '.join(str(v) for v in sizes))
    if max_hourly:      # the price the limits were checked on is the one acquire enforces
        args += f' --max-hourly {float(max_hourly):g}'
    rc, _ = ops(name, f'bash "$OPS_DIR/node.sh" acquire "$CLUSTER" --yes --no-wait{args} >&2', timeout=900)
    return STARTED if rc == 0 else NO_CAPACITY if rc == 3 else ACCOUNT_LIMIT if rc == 4 else UNSURE


def start_flex_checked(c, job, flex_names, ops, read, settings, lock=None, now=None, say=print,
                       halted=lambda: None, store=None):
    """Start one flex node, safely. Under the start lock the facts are read AGAIN for EVERY flex cluster (another start
    may have made a machine while this one waited), the flex limits are checked on them, and only then does the node
    start, and only `acquire` starts a flex node (a stopped one is never started, see STOPPED_FLEX_WHY). Two starts
    at one moment on this computer cannot both pass on stale facts.
    halted: a callable giving a reason (text) when this run must start no further flex node (account limit, or an
    unsure result earlier in the run), else None.
    Returns (STARTED | NO_CAPACITY | ACCOUNT_LIMIT | REFUSED | UNSURE, text)."""
    try:
        with (lock or FB.start_lock)():
            why = halted()
            if why:
                return REFUSED, why
            fresh_list = apply_live_budgets(gather_facts(flex_names, ops, read), store, say)
            fresh = {f['name']: f for f in fresh_list}
            me = fresh.get(c['name'])
            if me is None:
                return REFUSED, 'its cluster file or machine state could not be read again, so nothing was started'
            unclear = flex_unclear(fresh_list)
            if unclear:
                return REFUSED, 'the machine of ' + ', '.join(unclear) + ' cannot be told, so nothing was started'
            if me['state'] == 'stopped':
                return REFUSED, STOPPED_FLEX_WHY + '; nothing was started'
            if me['state'] not in FLEX_OFF_STATES:
                return REFUSED, f'its state is now {me["state"] or "unknown"}, not "none": nothing was started'
            spent = float((me.get('feed') or {}).get('cum_usd', 0) or 0)
            t = (now or time.time)()
            facts = FB.facts(list(fresh.values()), t)
            up = [flex_up_entry(f, t, settings) for f in fresh.values()
                  if f['name'] != c['name'] and flex_counts_up(f)]
            ok, why, sizes = flex_gate(me, job, up, facts, t, settings, flex_room(me, spent))
            if not ok:
                return REFUSED, why
            say(f'wake: {c["name"]}: {why}')
            narrowed = sizes != list((me.get('flex') or {}).get('vcpus') or [None])
            return flex_acquire(c['name'], job, [v for v in sizes if v] if narrowed else None, ops,
                                max_hourly=(me.get('flex') or {}).get('max_hourly')), ''
    except TimeoutError as e:
        return REFUSED, str(e)


def run(job, store, wanted, dry_run=False, yes=False, say=print, ask=input, ops=W.ops, read=W.s3_read,
        names=None, reports=None, prefetch=None, clock=time.time, prefer=CHEAPEST, all_names=None):
    """Plan and (after confirmation) start nodes for the job. Returns the names started.
    prefetch: a Prefetch begun earlier; its facts replace the cloud reads done here."""
    # If the job list cannot be read this raises and nothing is started. A flex node with NO report is a first start only
    # because the list WAS read (`reports_read`); see judge().
    reports = store.nodes() if reports is None else reports
    owner = None if job.get('shared', True) else getattr(store, 'owner', lambda _: None)(job['id'])
    allowed_nodes = None
    if job.get('same_node_as'):
        finder = getattr(store, 'job_nodes', None)
        allowed_nodes = finder(job['same_node_as'], reports=reports) if finder else []
    if prefetch is not None:
        facts, took, waited = prefetch.result()
        clusters = attach_reports(facts, reports)
        say(f'wake: cloud facts took {took:.1f} s; {took - waited:.1f} s of that overlapped the job-list work, '
            f'the plan waited {waited:.1f} s for the rest')
    else:
        names = names if names is not None else _list_clusters(ops)
        clusters = gather(names, reports, ops, read)
    apply_live_budgets(clusters, store, say)
    for c in clusters:
        c['reports_read'] = True
    others = FactList()
    if prefetch is None and names is not None:     # a run limited to some names still counts EVERY flex cluster
        rest = [n for n in (all_names if all_names is not None else _list_clusters(ops)) if n not in names]
        if rest:
            others = apply_live_budgets(gather_facts(rest, ops, read), store, say)
    auto = wanted == AUTO
    wanted = AUTO_NODES if auto else wanted
    fleet = sum(float((c['feed'] or {}).get('cum_usd', 0) or 0) for c in clusters)
    queued = None
    starting = [c['node'] for c in clusters if c['state'] == 'pending'
                or (c['state'] == 'running' and not (c['report'] or {}).get('job'))]
    if starting and hasattr(store, 'jobs'):
        try:
            queued = queued_for_nodes(job, store.jobs()[0], reports, starting, store=store)
        except Exception as e:      # an unreadable job list must not stop a start; say that the check was skipped
            say(f'wake: could not read the job list to see what up nodes are queued for ({str(e)[:80]})')
    flex_clusters = [c for c in list(clusters) + list(others) if is_flex(c)]
    flex_s = FB.settings()
    flex_cache = []

    def flex_facts():           # read once per run, and only if a flex node would start
        if not flex_cache:
            flex_cache.append(FB.facts(flex_clusters, time.time()))
        return flex_cache[0]

    def make_plan(refused=()):
        return plan(job, clusters, wanted, fleet_spent=fleet, owner=owner, allowed_nodes=allowed_nodes, prefer=prefer,
                    queued=queued, flex_facts=flex_facts if flex_clusters else None, flex_settings=flex_s,
                    refused=refused, others=others)
    by_name = {c['name']: c for c in clusters}
    steps = make_plan()
    for name, action, why in steps:
        say(f'  {name:<14} {action:<6} {why}')
    todo = [name for name, action, _ in steps if action == 'start']
    if auto:
        say(placement_line(steps, clusters, todo, prefer))
    if not todo:
        say('nothing to start')
        return []
    if dry_run:
        say(f'dry run: would start {", ".join(todo)}')
        return []
    only_flex = all(is_flex(by_name[n]) for n in todo)
    if not yes and only_flex and auto and FB.auto_start_on():
        say(f'wake: {FB.ENV_AUTO} is on: starting {", ".join(todo)} without asking, inside the flex limits above')
    elif not yes:
        # The one question left is about money, never about which node: the pick is already made above.
        what = ', '.join(n + (f' ({flex_note(by_name[n])})' if is_flex(by_name[n]) else '') for n in todo)
        try:
            answer = ask(f'Start {what}? This costs money while they run. [y/N] ')
        except EOFError:        # no one is at the keyboard (an agent, a script): say how to approve, do not crash
            hint = f' --prefer {prefer}' if prefer != CHEAPEST else ''
            say(f'not started: no one to ask here. To approve this pick: '
                f'python3 cluster/ops/job.py wake {job["id"]} --wake {"auto" if auto else wanted}{hint} --yes')
            return []
        if answer.strip().lower() != 'y':
            say('not started')
            return []
    # The job is already in the list (the caller wrote it before asking), so the nodes may start at once,
    # all together; each message is still said in plan order.
    launched = clock()
    started, timing, refused, tried = [], [], set(), set()
    account_limit = False
    flex_names = [c['name'] for c in flex_clusters] + list(getattr(clusters, 'failed', ())) + list(getattr(others, 'failed', ()))
    halt = {'why': None}        # set when no further flex node may start in this run

    def fixed_one(name):
        t = clock()
        return (STARTED if start_node(name, ops) else UNSURE), '', clock() - t

    def flex_one(name):
        t = clock()
        how, why = start_flex_checked(by_name[name], job, flex_names, ops, read, flex_s, say=say,
                                      halted=lambda: halt['why'], store=store)
        if how == ACCOUNT_LIMIT:
            halt['why'] = 'Oracle refused every new machine on the account a moment ago (account limit)'
        elif how == UNSURE:
            halt['why'] = ('an earlier flex start in this run came out unsure (a machine may exist even though the cloud '
                           'may still say none), so no further flex node is started')
        return how, why, clock() - t

    def flex_in_turn(batch):    # one after another: each re-reads the facts under the lock and `acquire` can take minutes
        return [flex_one(n) for n in batch]
    while True:
        batch = [n for n in todo if n not in tried]
        say(f'wake: launching {len(batch)} start(s) together' if len(batch) > 1 else 'wake: launching the start')
        fixed = [n for n in batch if not is_flex(by_name[n])]
        flexes = [n for n in batch if is_flex(by_name[n])]
        with ThreadPoolExecutor(max_workers=len(fixed) + 1) as pool:
            pending = pool.submit(flex_in_turn, flexes) if flexes else None
            got = dict(zip(fixed, pool.map(fixed_one, fixed)))
            got.update(zip(flexes, pending.result() if pending else []))
        results = [got[n] for n in batch]
        tried.update(batch)
        newly_refused = []
        for name, (how, why, took) in zip(batch, results):
            if how == STARTED:
                started.append(name)
                say(f'{name}: starting')
                timing.append(f'{name} {took:.1f} s')
            elif how == NO_CAPACITY:
                refused.add(name)
                newly_refused.append(name)
                say(f'{name}: Oracle had no capacity (every shape, size and domain it tried was refused or over the limit); '
                    'nothing was created')
            elif how == ACCOUNT_LIMIT:
                account_limit = True
                say(f'{name}: Oracle refuses ALL new machines on this account for now (account limit); nothing was created')
            elif how == REFUSED:
                say(f'{name}: not started: {why}')
            elif is_flex(by_name[name]):
                say(f'{name}: could not tell whether a machine was made; do NOT start it again until you have looked '
                    f'(job.py fleet --live); nothing more was tried for it')
            else:
                say(f'{name}: could not start it; run the command again to try another node')
        if account_limit or not newly_refused:     # an account limit ends the placement: no other flex node is tried
            break
        steps = make_plan(refused)      # the same facts with the refused nodes left out: the next eligible node
        todo = [n for n, a, _ in steps if a == 'start' and n not in tried]
        if not todo:
            break
        say(f'wake: trying the next eligible node: {", ".join(todo)}')
        for n, a, why in steps:
            if n in todo:
                say(f'  {n:<14} {a:<6} {why}')
    if account_limit:
        say(f'Oracle refuses new machines on this account for now, so no flex node can be created for about '
            f'{FB.ACCOUNT_LIMIT_SEC // 60} minutes. The job stays queued: it starts when a node with room takes it. '
            f'Try again later: python3 cluster/ops/job.py wake {job["id"]} --wake auto')
    elif refused and not any(n in started for n in by_name if is_flex(by_name[n])) and not started:
        say(f'Oracle had no capacity right now and no other node can take the job. The job stays queued: it starts '
            f'when a node with room takes it. Try again later: python3 cluster/ops/job.py wake {job["id"]} --wake auto')
    say(f'wake: start asked for in {clock() - launched:.1f} s ({"; ".join(timing) or "none succeeded"})')
    return started


def _list_clusters(ops):
    d = W.clusters_dir()
    try:
        return sorted(f[:-4] for f in os.listdir(d) if f.endswith('.env'))
    except OSError:
        return []


SILENT_SEC = 900    # the job list's own "has reported lately" limit (job.py FRESH_SEC)


def _report_age(rep, now):
    """Seconds since the node last reported to the job list, or None if it never did."""
    try:
        return max(0, int(now - float(rep['ts'])))
    except (TypeError, KeyError, ValueError):
        return None


def _fleet_one(name, reports, ops, read):
    """Read-only live snapshot of one configured cluster (including local and non-WAKE=auto nodes)."""
    rc, text = ops(name, 'printf "%s\\n" "$PROVIDER" "${WAKE:-}" "${PISOT_NODE_NAME:-$CLUSTER}" '
                         '"${PISOT_STATUS_S3_URI:-}" "${PISOT_BUDGET_USD:-0}" "${PISOT_HOURLY_USD:-0}" '
                         '"${PISOT_WORKERS:-}"; '
                         'node_state 2>/dev/null || echo ""; printf "live=%s\\n" "${PISOT_LIVE_SETTINGS:-1}"')
    if rc:
        return None
    lines = text.splitlines()
    live_off = 'live=0' in lines
    lines = ([x for x in lines if not x.startswith('live=')] + [''] * 8)[:8]
    provider, wake_flag, node, status, budget, hourly, workers, state = lines
    num = lambda x: float(x) if x.replace('.', '', 1).isdigit() else 0.0
    rep = reports.get(node) if reports else None
    feed = None
    if status and provider != 'local':
        kind, raw = read(status)
        if kind == 'ok':
            try:
                feed = W.parse_json(raw)
            except ValueError:
                pass
    spent = float((feed or {}).get('cum_usd', (feed or {}).get('est_usd', 0)) or 0)
    b = num(budget)
    return {
        'cluster': name,
        'node': node or name,
        'provider': provider or 'unknown',
        'state': state or ('local' if provider == 'local' else 'unknown'),
        'workers': int(workers) if workers.isdigit() else None,
        'hourly_usd': num(hourly),
        'budget_usd': b,
        'spent_usd': round(spent, 2),
        'remaining_usd': round(max(0.0, b - spent), 2) if b > 0 else None,
        'wake': wake_flag or 'off',
        'job': (rep or {}).get('job'),
        'disk_free_gb': (rep or {}).get('disk_free_gb'),
        'disk_total_gb': (rep or {}).get('disk_total_gb'),
        'report_age_sec': _report_age(rep, time.time()),
        'grace_until': (rep or {}).get('grace_until'), 'grace_stay': (rep or {}).get('grace_stay'),
        **({'live_off': True} if live_off else {}),
    }


def fleet_snapshot(reports=None, ops=W.ops, read=W.s3_read, names=None, store=None):
    """Live read-only summary of every configured cluster, for proposal preparation.
    With `store`, a live PISOT_BUDGET_USD replaces the cluster file's budget (said on stderr when unreadable)."""
    names = _list_clusters(ops) if names is None else list(names)
    if not names:
        return []
    reports = reports or {}
    if len(names) == 1:
        one = _fleet_one(names[0], reports, ops, read)
        return _fleet_budgets([] if one is None else [one], store)
    with ThreadPoolExecutor(max_workers=min(8, len(names))) as pool:
        rows = [r for r in pool.map(lambda n: _fleet_one(n, reports, ops, read), names) if r is not None]
    return sorted(_fleet_budgets(rows, store), key=lambda r: (r['hourly_usd'], r['cluster']))


def _fleet_budgets(rows, store):
    """apply_live_budgets for fleet_snapshot's rows."""
    cs = [{'node': r['node'], 'budget': r['budget_usd'], 'live_off': r.pop('live_off', False), 'row': r} for r in rows]
    for c in apply_live_budgets(cs, store, say=lambda text: print(text, file=sys.stderr)):
        r, b = c['row'], c['budget']
        if b != r['budget_usd']:
            r.update(budget_usd=b, remaining_usd=round(max(0.0, b - r['spent_usd']), 2))
    return rows


def orchestrator_status_uri(jobs_uri, environ=None):
    """Where the orchestrator publishes its feed: ORCH_STATUS_S3_URI, else beside the job list's bucket."""
    environ = os.environ if environ is None else environ
    if environ.get('ORCH_STATUS_S3_URI'):
        return environ['ORCH_STATUS_S3_URI']
    if jobs_uri.startswith('s3://'):
        return f"s3://{jobs_uri[len('s3://'):].split('/', 1)[0]}/status_orchestrator.json"
    return ''


def public_status_base(environ=None):
    """Public HTTPS base URL of the status bucket (no credentials needed)."""
    environ = os.environ if environ is None else environ
    if environ.get('PISOT_STATUS_URL'):
        return environ['PISOT_STATUS_URL'].rstrip('/')
    try:
        with open(os.path.expanduser('~/.config/pisot/status_url'), encoding='utf-8') as f:
            u = f.read().strip().rstrip('/')
            if u:
                return u
    except OSError:
        pass
    return DEFAULT_STATUS_BASE_URL


def fleet_status_url(environ=None):
    environ = os.environ if environ is None else environ
    return environ.get('PISOT_FLEET_URL') or f'{public_status_base(environ)}/status_fleet.json'


def jobs_status_url(environ=None):
    environ = os.environ if environ is None else environ
    return environ.get('PISOT_JOBS_STATUS_URL') or f'{public_status_base(environ)}/status_jobs.json'


def http_read(url, timeout=10):
    """Anonymous HTTPS GET -> ('ok', bytes) | ('missing', None) | ('error', msg)."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return 'ok', resp.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return 'missing', None
        return 'error', f'HTTP {exc.code}'
    except Exception as exc:
        return 'error', str(exc)[:120]


def fleet_from_status(url, read_http=http_read, now=None, max_age=STATUS_STALE_SEC):
    """Read v1 status_fleet.json over HTTPS. Returns (rows, meta) or ([], meta)."""
    now_f = float(time.time() if now is None else now)
    meta = {'source': 'none', 'stale': False, 'age_sec': None, 'check_age_sec': None,
            'includes_local': False, 'owner': None, 'cpu_pct': None}
    if not url:
        return [], meta
    kind, raw = read_http(url)
    if kind != 'ok':
        return [], meta
    try:
        doc = W.parse_json(raw)
        nodes = doc['nodes']
        if not isinstance(nodes, list):
            return [], meta
    except (ValueError, KeyError, TypeError, OSError):
        return [], meta
    updated_ts = float(doc.get('updated_ts') or 0)
    last_check_ts = float(doc.get('last_check_ts') or updated_ts or 0)
    pub_age = max(0, int(now_f - updated_ts)) if updated_ts else 0
    check_age = max(0, int(now_f - last_check_ts)) if last_check_ts else pub_age
    stale = bool(pub_age > max_age or check_age > max_age)
    meta.update(
        source='status_fleet', stale=stale, age_sec=pub_age, check_age_sec=check_age,
        includes_local=bool(doc.get('includes_local')), owner=doc.get('owner') or doc.get('host'),
        cpu_pct=doc.get('cpu_pct'),
    )
    rows = []
    for n in nodes:
        if not isinstance(n, dict):
            continue
        rows.append({
            'cluster': n.get('cluster') or n.get('name', ''),
            'node': n.get('name', ''),
            'provider': n.get('provider') or 'unknown',
            'state': n.get('state') or 'unknown',
            'availability': n.get('availability') or '',
            'workers': n.get('vcpus'),
            'cpu_pct': n.get('cpu_pct'),
            'hourly_usd': float(n.get('hourly_usd') or 0),
            'budget_usd': float(n.get('budget_usd') or 0),
            'spent_usd': n.get('spend_usd'),
            'remaining_usd': n.get('remaining_usd'),
            'wake': n.get('wake') or '-',
            'orchestrator_mode': n.get('mode'),
            'job': n.get('job'),
            'disk_free_gb': n.get('disk_free_gb'),
            'disk_total_gb': n.get('disk_total_gb'),
            'hold': n.get('hold'),
            'hold_by': n.get('hold_by'),
            'report_age_sec': n.get('report_age_sec'),
            'grace_until': n.get('grace_until'), 'grace_stay': n.get('grace_stay'),
            'source': 'status_fleet',
            'feed_age_sec': pub_age,
            'check_age_sec': check_age,
            'stale': stale,
            'owner': meta['owner'],
            'includes_local': meta['includes_local'],
        })
    return sorted(rows, key=lambda r: (r['hourly_usd'], r['cluster'])), meta


def jobs_from_status(url, read_http=http_read, now=None, max_age=STATUS_STALE_SEC):
    """Read v1 status_jobs.json over HTTPS. Returns (doc_or_None, meta)."""
    now_f = float(time.time() if now is None else now)
    meta = {'source': 'none', 'stale': False, 'age_sec': None, 'owner': None}
    if not url:
        return None, meta
    kind, raw = read_http(url)
    if kind != 'ok':
        return None, meta
    try:
        doc = W.parse_json(raw)
        if not isinstance(doc.get('jobs'), list) or not isinstance(doc.get('counts'), dict):
            return None, meta
    except (ValueError, KeyError, TypeError, OSError):
        return None, meta
    updated_ts = float(doc.get('updated_ts') or 0)
    age = max(0, int(now_f - updated_ts)) if updated_ts else 0
    stale = bool(age > max_age)
    meta.update(source='status_jobs', stale=stale, age_sec=age, owner=doc.get('owner'))
    return doc, meta


def orchestrator_fleet(status_uri, reports=None, read=W.s3_read, now=None):
    """Node rows from the orchestrator's published feed: no cluster files or cloud calls needed.
    The feed gives state, spend and why a node is parked; cores and $/hr come from `node_facts`,
    disk and job from the job list's reports. Budget and the PC's local node are not in it.
    Returns [] when the feed cannot be read."""
    if not status_uri:
        return []
    reader = http_read if status_uri.startswith(('http://', 'https://')) else read
    kind, raw = reader(status_uri)
    if kind != 'ok':
        return []
    try:
        feed = W.parse_json(raw)
        nodes = feed['nodes']
    except (ValueError, KeyError, TypeError):
        return []
    known = node_facts()
    age = int((now if now is not None else time.time()) - float(feed.get('updated_ts') or 0))
    reports = reports or {}
    rows = []
    for n in nodes:
        name = n.get('name', '')
        rep, info = reports.get(name) or {}, known.get(name) or {}
        rows.append({
            'cluster': name, 'node': name, 'provider': n.get('provider') or info.get('provider') or 'unknown',
            'state': n.get('state') or 'unknown', 'workers': info.get('vcpus'),
            'hourly_usd': float(info.get('hourly_usd') or 0), 'budget_usd': 0.0,
            'spent_usd': round(float(n.get('spend_usd') or 0), 2), 'remaining_usd': None,
            'wake': '-', 'orchestrator_mode': n.get('mode'), 'job': rep.get('job'),
            'disk_free_gb': rep.get('disk_free_gb'), 'disk_total_gb': rep.get('disk_total_gb'),
            'hold': n.get('hold'), 'source': 'orchestrator', 'feed_age_sec': age,
            'report_age_sec': _report_age(rep, now if now is not None else time.time()),
            'grace_until': rep.get('grace_until'), 'grace_stay': rep.get('grace_stay'),
        })
    return sorted(rows, key=lambda r: (r['hourly_usd'], r['cluster']))


def grace_label(r, now=None):
    """`GRACE m:ss` for a running node with no job that waits to power itself off (its report carries
    grace_until, cluster/grace_state.py), `GRACE paused` while a stay_up file holds it, else None.
    The orchestrator reads node reports once a round (`ORCH_CHECK_SEC`, default 120 s), so this feed is up to
    two minutes old and a 45 s grace period is often missed or shown over: a deadline already passed reads `GRACE over?`"""
    if r.get('state') != 'running' or r.get('job'):
        return None
    if r.get('grace_stay') is True:
        return 'GRACE paused'
    until = r.get('grace_until')
    if isinstance(until, bool) or not isinstance(until, (int, float)):
        return None
    left = int(until - (time.time() if now is None else now))
    if left <= 0:
        return 'GRACE over?' if r.get('availability') == 'RUNNING_GRACE' else None
    return f'GRACE {left // 60}:{left % 60:02d} left'


def format_fleet(rows):
    if not rows:
        return (f'no cluster files (*.env) found in {W.clusters_dir()}\n'
                'The real ones live in the WSL ops clone ~/pisot-ops-main/cluster/ops/clusters. '
                'Run this from WSL, or set PISOT_CLUSTERS_DIR (or put the path in ~/.config/pisot/clusters_dir).')
    out = ['node             prov   status             cores  cpu%   $/hr   spent of budget disk free   wake   job']
    for r in rows:
        status = r.get('availability') or r['state']
        status = grace_label(r) or status
        if status == 'PARKED' and r.get('hold'):
            status = f"PARKED ({str(r['hold'])[:18]})"
        cores = str(r['workers']) if r['workers'] is not None else '-'
        cpu = f"{r['cpu_pct']:.0f}%" if isinstance(r.get('cpu_pct'), (int, float)) else '-'
        rate = f"${r['hourly_usd']:.2f}" if r['hourly_usd'] else '$0.00'
        # SPENT first, then the budget it is measured against. This column once printed what was LEFT
        # ("$89.54/90"), which reads as $89.54 spent on an Oracle node that had spent $0.46.
        if r['budget_usd'] > 0 and r.get('spent_usd') is not None:
            rem = f"${r['spent_usd']:.2f} of ${r['budget_usd']:.0f}"
        else:
            rem = (f"${r['spent_usd']:.2f} used" if r.get('source') in ('orchestrator', 'status_fleet') and r.get('spent_usd') is not None else '-')
        disk = (f"{r['disk_free_gb']:g}/{r['disk_total_gb']:g}G"
                if r['disk_free_gb'] is not None and r['disk_total_gb'] is not None else '-')
        out.append(
            f"{r['node']:<16} {r['provider']:<6} {status:<18} {cores:<6} {cpu:<6} {rate:<6} "
            f"{rem:<15} {disk:<11} {r['wake']:<6} {r['job'] or '-'}"
        )
    # The cloud calling a node running proves only that the machine is on. A node that takes jobs reports
    # to the job list every few minutes, so a long silence means the guest is off or its agent is stuck.
    for r in rows:
        age = r.get('report_age_sec')
        if r['state'] == 'running' and r['provider'] != 'local' and age is not None and age > SILENT_SEC:
            out.append(f"  {r['node']}: the cloud says running, but it has not reported to the job list for "
                       f"{age / 3600:.1f} h (its guest may be off or its job agent stuck); check before queueing work for it")
    src = rows[0].get('source')
    if src == 'status_fleet':
        check_age = rows[0].get('check_age_sec', rows[0].get('feed_age_sec', '?'))
        owner = rows[0].get('owner') or 'orchestrator'
        if rows[0].get('stale'):
            out.append(f"WARNING: STALE DATA (status_fleet.json checked {check_age} s ago; threshold {STATUS_STALE_SEC} s) "
                       "— run 'job.py fleet --live' or check orchestrator.")
        else:
            out.append(f"source: status_fleet.json (owner: {owner}, checked {check_age} s ago).")
        if not rows[0].get('includes_local'):
            out.append('note: local-pc is not in this feed (check locally); oci-free-micro is the orchestrator host (never compute).')
    elif src == 'orchestrator':
        out.append(f"state is from the orchestrator's feed, {rows[0].get('feed_age_sec', '?')} s old; "
                   'cores and $/hr are from the cluster files on this computer; budgets and the PC node are not in it.')
        out += [f"  {r['node']}: {r['hold']}" for r in rows if r.get('hold') and r['state'] != 'running']
    return '\n'.join(out)
