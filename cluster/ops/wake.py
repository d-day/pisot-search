#!/usr/bin/env python3
"""Start the machines a queued job needs (docs/JOBS.md, "Wake nodes").

  job.py start bench-1 --t 9 ... --wake 2       queue the job, then start up to 2 nodes
  job.py wake bench-1 [--wake 2] [--dry-run]    start nodes for a job that is already queued
  evaluate.py run cut-7 ... --wake 1

It runs once, on this machine, and starts nothing without a confirmation (or --yes). Nodes power
themselves off after the grace period when no job is left, so nothing here stops a machine.

A node is started only when ALL of these hold; anything unreadable means no:
  * it is not a machine docs/fleet.json marks `takes_jobs: false` (the orchestrator's);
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
import threading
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


def judge(c, job, owner=None, allowed_nodes=None):
    """('start' | 'up' | 'skip', why) for one cluster. c is a dict from gather()."""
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


def start_node(name, ops=W.ops):
    rc, _ = ops(name, 'bash "$OPS_DIR/start.sh" "$CLUSTER" --no-wait --yes >&2', timeout=600)
    return rc == 0


def run(job, store, wanted, dry_run=False, yes=False, say=print, ask=input, ops=W.ops, read=W.s3_read,
        names=None, reports=None, prefetch=None, clock=time.time):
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


def orchestrator_fleet(status_uri, reports=None, read=W.s3_read, fleet_path=W.FLEET, now=None):
    """Node rows from the orchestrator's published feed: no cluster files or cloud calls needed.
    The feed gives state, spend and why a node is parked; cores and $/hr come from docs/fleet.json,
    disk and job from the job list's reports. Budget and the PC's local node are not in it.
    Returns [] when the feed cannot be read."""
    if not status_uri:
        return []
    kind, raw = read(status_uri)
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
        })
    return sorted(rows, key=lambda r: (r['hourly_usd'], r['cluster']))


def format_fleet(rows):
    if not rows:
        return (f'no cluster files (*.env) found in {W.clusters_dir()}\n'
                'The real ones live in the WSL ops clone ~/pisot-ops-main/cluster/ops/clusters. '
                'Run this from WSL, or set PISOT_CLUSTERS_DIR (or put the path in ~/.config/pisot/clusters_dir).')
    out = ['node             prov   state     cores  $/hr   budget rem     disk free   wake   job']
    for r in rows:
        cores = str(r['workers']) if r['workers'] is not None else '-'
        rate = f"${r['hourly_usd']:.2f}" if r['hourly_usd'] else '$0.00'
        rem = f"${r['remaining_usd']:.2f}/{r['budget_usd']:.0f}" if r['remaining_usd'] is not None else (
            f"${r['spent_usd']:.2f} used" if r.get('source') == 'orchestrator' else '-')
        disk = (f"{r['disk_free_gb']:g}/{r['disk_total_gb']:g}G"
                if r['disk_free_gb'] is not None and r['disk_total_gb'] is not None else '-')
        out.append(
            f"{r['node']:<16} {r['provider']:<6} {r['state']:<9} {cores:<6} {rate:<6} "
            f"{rem:<14} {disk:<11} {r['wake']:<6} {r['job'] or '-'}"
        )
    # The cloud calling a node running proves only that the machine is on. A node that takes jobs reports
    # to the job list every few minutes, so a long silence means the guest is off or its agent is stuck.
    for r in rows:
        age = r.get('report_age_sec')
        if r['state'] == 'running' and r['provider'] != 'local' and age is not None and age > SILENT_SEC:
            out.append(f"  {r['node']}: the cloud says running, but it has not reported to the job list for "
                       f"{age / 3600:.1f} h (its guest may be off or its job agent stuck); check before queueing work for it")
    if any(r.get('source') == 'orchestrator' for r in rows):
        out.append(f"state is from the orchestrator's feed, {rows[0].get('feed_age_sec', '?')} s old; "
                   'cores and $/hr are from docs/fleet.json; budgets and the PC node are not in it.')
        out += [f"  {r['node']}: {r['hold']}" for r in rows if r.get('hold') and r['state'] != 'running']
    return '\n'.join(out)
