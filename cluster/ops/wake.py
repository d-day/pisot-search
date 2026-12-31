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
  * it is not a machine docs/fleet.json marks `takes_jobs: false` (the orchestrator's);
  * its cluster file says WAKE=auto (not local, and inside the job's --node / owner / --same-node-as set);
  * if the job sets --disk-gb, its last report shows enough free disk (+ 20% room, crediting prior growth);
  * no person parked it. A marker the node wrote itself for "out of work", "idle" or "job done"
    is fine. Budget cap, crash loop, failed self-test and unreadable markers are not;
  * its last report to the job list says it powers itself off when idle (a held node does not);
  * its status feed can be read, the budget is set, and what it has SPENT is under 95% of its cap: the smaller
    of its hard cap (its budget) and its pacing cap (`pacing_cap_usd` for that node in docs/fleet.json); a start
    puts at most what is left under that cap at risk, or the job's own per-node limit (`--budget`) if smaller.
  * it is not busy with another job: a running node whose last report names a different job is never picked,
    because new work would disturb the old (a job pinned to a node by --node, --alone's owner or --same-node-as
    still counts that node as up, since it can run nowhere else).
Nodes already running or starting, and not busy, count toward the number asked for.

A node in its grace period (out of work, waiting to power itself off; its job-list report has `grace_until`) counts
as off: it is judged by the rules above like a stopped node, so it is priced, ordered and capped like one and is
never skipped as busy, about to start queued work, or outside-busy. Starting it is then a no-op (`start.sh` says
`already running`); the job is already in the list and the node takes it within its 5 s look at the list.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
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
import jobs as J  # noqa: E402
import watchdog as W  # noqa: E402  (starting nodes from Python, reading S3 and the markers)

WAKE_MAX = 2            # nodes one command may start
AUTO = 'auto'           # --wake auto: the system decides which node, and how many
AUTO_NODES = 1          # ... and "how many" is one: the cheapest node that fits; --wake N asks for more
CHEAPEST, FASTEST = 'cheapest', 'fastest'   # --prefer: which stopped node to start first (default CHEAPEST)
PACING_CAP_DEFAULT = 30.0   # used only for a node with no readable `pacing_cap_usd` in docs/fleet.json
FLEET_HARD, FLEET_WARN = 450.0, 360.0   # modelled dollars, all clouds together (Drew, 2026-12-31; was 300, 240).
                                        # No cloud's own limit is checked here: Amazon's is $200 (docs/BILLED_COST.md)
BUDGET_FRACTION = 0.95
# What a node writes in its own marker when it powers off with nothing wrong (run.sh).
OK_NODE_REASONS = ('out of work', 'idle', 'job done', 'test run done', 'job done earlier')


def nodes_that_take_no_jobs(path=None):
    """Names of the nodes docs/fleet.json marks `takes_jobs: false` (the machine that runs the orchestrator).
    An unreadable file gives none: a guard that cannot look does not block."""
    try:
        with open(path or os.path.join(REPO, 'docs', 'fleet.json'), encoding='utf-8') as f:
            return {n['name'] for n in json.load(f).get('nodes', []) if n.get('takes_jobs') is False}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return set()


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


def pacing_cap(c, path=None):
    """The pacing cap in dollars for one node: `pacing_cap_usd` on its entry in docs/fleet.json (looked up by the
    cluster's node name, then its cluster name). A file that cannot be read, a node with no entry, or a value
    that is not a positive number gives PACING_CAP_DEFAULT: a broken file must not switch the guard off."""
    try:
        with open(path or os.path.join(REPO, 'docs', 'fleet.json'), encoding='utf-8') as f:
            nodes = {n['name']: n for n in json.load(f).get('nodes', [])}
        v = (nodes.get(c.get('node')) or nodes.get(c.get('name')) or {})['pacing_cap_usd']
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return PACING_CAP_DEFAULT
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else PACING_CAP_DEFAULT


def node_vcpus(c, path=None):
    """Cores of one node: `vcpus` on its entry in docs/fleet.json (looked up like `pacing_cap`), or None when
    unknown. `--prefer fastest` uses this: more cores is faster, and a node with none known comes last."""
    try:
        with open(path or os.path.join(REPO, 'docs', 'fleet.json'), encoding='utf-8') as f:
            nodes = {n['name']: n for n in json.load(f).get('nodes', [])}
        v = (nodes.get(c.get('node')) or nodes.get(c.get('name')) or {})['vcpus']
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None


def order_key(c, prefer=CHEAPEST):
    """Sort key for the order to try nodes in: cheapest first, or (`--prefer fastest`) most cores first,
    then cheapest, then name. The job's own limits (`judge`) and the budget caps (`plan`) apply either way."""
    if prefer == FASTEST:
        return (-(node_vcpus(c) or 0), c['hourly'], c['name'])
    return (c['hourly'], c['name'])


def node_cap(c):
    """The most a node may spend before auto-wake leaves it off: the smaller of its hard cap (its own budget)
    and its pacing cap (an Oracle node has a $90 hard cap and, today, a $30 pacing cap)."""
    return min(c['budget'], pacing_cap(c))


def at_risk(c, job, spent=0.0):
    """Dollars a start could put at risk on this node: what it may still spend under its cap (`node_cap` minus
    what it has SPENT), and no more than the job's per-node limit (`--budget`) when the job sets one.
    The fleet total is checked against this."""
    room = max(0.0, node_cap(c) - spent)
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
        return 'skip', 'it runs the orchestrator and takes no jobs (takes_jobs is false in docs/fleet.json)'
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
    if c['state'] != 'stopped' and not grace:
        return 'skip', f'its state is {c["state"] or "unknown"}, not stopped'
    why = marker_verdict(c['marker'])
    if why:
        return 'skip', why
    if not rep:
        return 'skip', 'it has never reported to the job list: start it once with start.sh'
    if not rep.get('idle_poweroff'):
        return 'skip', 'its last report does not say it powers off when idle (held, or an older node)'
    budget = c['budget']
    if not budget > 0:
        return 'skip', 'its budget is not set'
    feed = c['feed']
    if not isinstance(feed, dict):
        return 'skip', 'its status feed cannot be read'
    spent = float(feed.get('cum_usd', feed.get('est_usd', 0)) or 0)
    cap = node_cap(c)
    if spent >= cap * BUDGET_FRACTION:
        return 'skip', f'it has spent ${spent:.2f} of its ${cap:.2f} cap'
    left = f'${c["hourly"]:.2f}/h, ${cap - spent:.2f} of its ${cap:.2f} cap left'
    return 'start', f'in its grace period, counted as off; {left}' if grace else left


def plan(job, clusters, wanted, unfinished=None, fleet_spent=0.0, owner=None, allowed_nodes=None, prefer=CHEAPEST,
         queued=None):
    """[(name, action, why)] for the clusters, in the order to try them.
    wanted: how many nodes to have working on the job (capped at WAKE_MAX, 1 for an --alone job,
    and at the cells still unfinished). fleet_spent: modelled dollars all nodes have spent so far.
    prefer: CHEAPEST (the default) or FASTEST, the order to try stopped nodes in."""
    cap = 1 if not job['shared'] else min(wanted, WAKE_MAX)
    if unfinished is not None:
        cap = min(cap, unfinished)
    verdicts = [(c, *judge(c, job, owner=owner, allowed_nodes=allowed_nodes, queued=queued))
                for c in sorted(clusters, key=lambda c: order_key(c, prefer))]
    up = sum(1 for _, action, _ in verdicts if action == 'up')
    out, room, budget_total = [], max(0, cap - up), fleet_spent
    for c, action, why in verdicts:
        if action == 'start':
            worst = at_risk(c, job, spent=float((c['feed'] or {}).get('cum_usd', 0) or 0))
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
         'feed': None, 'report': reports.get(node) if reports else None}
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


def gather_facts(names, ops=W.ops, read=W.s3_read):
    """Everything about the clusters that does not depend on the job or on the job list's reports
    (cluster file, cloud state, parked marker, status feed). 'report' is left empty: see attach_reports()."""
    if not names:
        return []
    if len(names) == 1:
        one = _gather_one(names[0], {}, ops, read)
        return [] if one is None else [one]
    with ThreadPoolExecutor(max_workers=min(8, len(names))) as pool:
        return [c for c in pool.map(lambda n: _gather_one(n, {}, ops, read), names) if c is not None]


def attach_reports(clusters, reports):
    for c in clusters:
        c['report'] = reports.get(c['node'])
    return clusters


def gather(names, reports, ops=W.ops, read=W.s3_read):
    return attach_reports(gather_facts(names, ops, read), reports)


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
    if todo:
        note = lambda n: ', in its grace period, counted as off' if n in grace else ''   # noqa: E731
        if prefer == FASTEST:
            return ('placement: no node is up that can take it; picked ' +
                    ', '.join(f'{n} (fastest eligible, {cores[n] or "?"} vCPU, ${price.get(n, 0):.2f}/h{note(n)})'
                              for n in todo))
        return ('placement: no node is up that can take it; picked ' +
                ', '.join(f'{n} (cheapest eligible, ${price.get(n, 0):.2f}/h{note(n)})' for n in todo))
    return 'placement: no node can take it right now (the reasons are listed above)'


def start_node(name, ops=W.ops):
    rc, _ = ops(name, 'bash "$OPS_DIR/start.sh" "$CLUSTER" --no-wait --yes >&2', timeout=600)
    return rc == 0


def run(job, store, wanted, dry_run=False, yes=False, say=print, ask=input, ops=W.ops, read=W.s3_read,
        names=None, reports=None, prefetch=None, clock=time.time, prefer=CHEAPEST):
    """Plan and (after confirmation) start nodes for the job. Returns the names started.
    prefetch: a Prefetch begun earlier; its facts replace the cloud reads done here."""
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
    steps = plan(job, clusters, wanted, fleet_spent=fleet, owner=owner, allowed_nodes=allowed_nodes, prefer=prefer,
                 queued=queued)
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
    if not yes:
        # The one question left is about money, never about which node: the pick is already made above.
        try:
            answer = ask(f'Start {", ".join(todo)}? This costs money while they run. [y/N] ')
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
    say(f'wake: launching {len(todo)} start(s) together' if len(todo) > 1 else 'wake: launching the start')
    started, timing = [], []

    def one(name):
        t = clock()
        return start_node(name, ops), clock() - t
    with ThreadPoolExecutor(max_workers=len(todo)) as pool:
        results = list(pool.map(one, todo))
    for name, (ok, took) in zip(todo, results):
        if ok:
            started.append(name)
            say(f'{name}: starting')
            timing.append(f'{name} {took:.1f} s')
        else:
            say(f'{name}: could not start it; run the command again to try another node')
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
                         'node_state 2>/dev/null || echo ""')
    if rc:
        return None
    lines = (text.splitlines() + [''] * 8)[:8]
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
    }


def fleet_snapshot(reports=None, ops=W.ops, read=W.s3_read, names=None):
    """Live read-only summary of every configured cluster, for proposal preparation."""
    names = _list_clusters(ops) if names is None else list(names)
    if not names:
        return []
    reports = reports or {}
    if len(names) == 1:
        one = _fleet_one(names[0], reports, ops, read)
        return [] if one is None else [one]
    with ThreadPoolExecutor(max_workers=min(8, len(names))) as pool:
        rows = [r for r in pool.map(lambda n: _fleet_one(n, reports, ops, read), names) if r is not None]
    return sorted(rows, key=lambda r: (r['hourly_usd'], r['cluster']))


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


def orchestrator_fleet(status_uri, reports=None, read=W.s3_read, fleet_path=W.FLEET, now=None):
    """Node rows from the orchestrator's published feed: no cluster files or cloud calls needed.
    The feed gives state, spend and why a node is parked; cores and $/hr come from docs/fleet.json,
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
    try:
        with open(fleet_path, encoding='utf-8') as f:
            known = {n['name']: n for n in json.load(f).get('nodes', [])}
    except (OSError, ValueError, TypeError, AttributeError):
        known = {}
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
                   'cores and $/hr are from docs/fleet.json; budgets and the PC node are not in it.')
        out += [f"  {r['node']}: {r['hold']}" for r in rows if r.get('hold') and r['state'] != 'running']
    return '\n'.join(out)
