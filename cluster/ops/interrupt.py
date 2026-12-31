"""`job.py interrupt`: cut the power to the Spot machine that is running a pinned test job, then bring it back.

It tests what no other test can: a whole machine lost in the middle of a job, as in a Spot reclaim
(docs/JOBS.md, "Interrupting a machine"). Nothing here runs unless the caller adds --yes; without it
`plan` and `preview` only read. Only Google Cloud is supported so far (`lib.sh` `node_interrupt`).

Everything that touches the world is passed in (`ops`, `read`, `start_node`, `clock`, `sleep`), so the tests
run on fakes and no machine is ever touched by them.
"""
import datetime
import json
import os
import re
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))

NOTICE, ABRUPT = 'notice', 'abrupt'
HOWS = (NOTICE, ABRUPT)
MAX_LEASE_SEC = 600         # `abrupt` waits for the machine's old lease to run out: a short one keeps the run short
WAIT_SEC = 600              # how long to wait for the machine to report a new boot before giving up
POLL_SEC = 10
PROVIDERS = ('gcp',)        # AWS needs its own wiring (no `node_interrupt` branch yet)


class Refused(Exception):
    """The command will not run. `.reasons` is every reason found, so one run of the command names them all."""

    def __init__(self, reasons):
        super().__init__('; '.join(reasons))
        self.reasons = list(reasons)


def fleet_entry(node, path=None):
    """The entry of docs/fleet.json for `node`, or None when the file or the entry cannot be read."""
    try:
        with open(path or os.path.join(REPO, 'docs', 'fleet.json'), encoding='utf-8') as f:
            for n in json.load(f).get('nodes', []):
                if n.get('name') == node:
                    return n
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return None


def running_nodes(job_id, reports, now, fresh_sec):
    """The nodes whose fresh report says they are running `job_id`."""
    return sorted(n for n, r in reports.items() if r.get('job') == job_id and now - r.get('ts', 0) < fresh_sec)


def plan(job, how, reports, now, fresh_sec, work_of, copies_results, entry_of=fleet_entry):
    """The facts for one interruption, or `Refused` naming every reason. Reads nothing from the cloud.
    work_of(job) and copies_results(job) come from cluster/jobs.py."""
    bad = []
    if how not in HOWS:
        bad.append(f'--how must be one of {", ".join(HOWS)}')
    if job.get('state') != 'on':
        bad.append(f'{job["id"]} is not a job that is on')
    if job.get('proof'):
        bad.append('it is a proof job; a test of this kind never touches proof work')
    if work_of(job) != 'search':
        bad.append(f'it does {work_of(job)} work; only a `search` test job is accepted')
    if not job.get('pin'):
        bad.append('it is not pinned (start it with --pin <commit>): an update after the restart could change its code')
    if not copies_results(job):
        bad.append('it does not copy its results (start it with --copy-results): nothing could be checked afterwards')
    if how == ABRUPT:
        ttl = (job.get('settings') or {}).get('PISOT_TEST_LEASE_TTL')
        if not ttl or not str(ttl).isdigit() or int(ttl) > MAX_LEASE_SEC:
            bad.append(f'`abrupt` needs the setting PISOT_TEST_LEASE_TTL={MAX_LEASE_SEC} or less (it is {ttl or "not set"}): '
                       'the restarted node waits for its old lease to run out')
    nodes = running_nodes(job['id'], reports, now, fresh_sec)
    entry = None
    if len(nodes) != 1:
        bad.append(f'exactly one node must be running it, and {len(nodes)} are' + (f' ({", ".join(nodes)})' if nodes else ''))
    else:
        entry = entry_of(nodes[0])
        if entry is None:
            bad.append(f'{nodes[0]} has no entry in docs/fleet.json')
        else:
            if not entry.get('spot'):
                bad.append(f'{nodes[0]} is not a Spot machine')
            if entry.get('provider') not in PROVIDERS:
                bad.append(f'{nodes[0]} runs on {entry.get("provider")}; only {", ".join(PROVIDERS)} is built so far')
            if entry.get('takes_jobs') is False:
                bad.append(f'{nodes[0]} takes no jobs')
            if not entry.get('cluster_file'):
                bad.append(f'{nodes[0]} has no cluster_file in docs/fleet.json')
    if bad:
        raise Refused(bad)
    return {'job': job['id'], 'how': how, 'pin': job['pin'], 'node': nodes[0], 'cluster': entry['cluster_file'],
            'provider': entry['provider'], 'lease_ttl': (job.get('settings') or {}).get('PISOT_TEST_LEASE_TTL')}


def preview(p):
    cmd = {NOTICE: 'gcloud compute instances stop (a shutdown request, like the notice before a reclaim)',
           ABRUPT: 'gcloud compute instances reset (power cut, like a host failure)'}[p['how']]
    lines = [f'{p["job"]}: interrupt {p["node"]} ({p["how"]})',
             f'  job pinned to code {p["pin"][:12]}',
             f'  cloud command: {cmd}',
             f'  then: wait for {p["node"]} to report a new boot, starting the machine if it stays stopped (that costs money)',
             f'  gives up after {WAIT_SEC} s without a new boot; nothing is stopped for you then']
    if p['how'] == ABRUPT:
        lines.append(f'  the restarted node waits for its old lease ({p["lease_ttl"]} s) before taking its cells back')
    lines.append('Nothing was done. Add --yes to do it.')
    return '\n'.join(lines)


def boot_id(read, uri):
    """(status, boot_id) from the node's own up signal. status is 'ok', 'missing' or 'error'."""
    st, body = read(uri)
    if st != 'ok':
        return st, ''
    try:
        return 'ok', str(json.loads(body).get('boot_id') or '')
    except (ValueError, AttributeError):
        return 'error', ''


def execute(p, ops, read, start_node, clock=time.time, sleep=time.sleep, say=print, wait_sec=WAIT_SEC, poll_sec=POLL_SEC,
            save=None):
    """Interrupt the machine and wait until it reports a new boot. Returns a dict on success.
    Raises Refused before touching the machine when the machine is not running, the cluster file is not this node's,
    or the old boot cannot be read; and RuntimeError afterwards when the machine does not come back (the message says
    what to check; nothing is repaired automatically).
    save(record) is called with what `--check` needs: first a record marked `planned` BEFORE the cloud command (if it
    cannot be saved, nothing is touched), then the same record right after the command succeeds (old boot and the
    time of the cut), then again with the new boot. A save that fails after the cut only warns: the machine is
    already off, and it must still be waited for and started. Without the record a later check could not tell an
    interruption from an ordinary restart of the worker."""
    cluster = p['cluster']
    rc, out = ops(cluster, 'node_up_uri')
    uri = out.strip()
    if rc != 0 or not uri.startswith('s3://'):
        raise Refused([f'{p["node"]}: cannot tell where it reports its boot (no PISOT_STATUS_S3_URI in its cluster file)'])
    if not uri.endswith(f'/{p["node"]}.json'):
        raise Refused([f'the cluster file {cluster} reports to {uri.rsplit("/", 1)[-1]}, not to {p["node"]}.json: '
                       'it may belong to another machine, so nothing was touched'])
    rc, state = ops(cluster, 'node_state')
    if rc != 0 or state.strip() != 'running':
        raise Refused([f'{p["node"]} is {state.strip() or "in an unknown state"} now, not running (its last report may be old): '
                       'nothing was touched, so no machine is started for a test that cannot happen'])
    st, old = boot_id(read, uri)
    if not old:
        raise Refused([f'{p["node"]}: its last boot cannot be read from {uri} ({st}); without it a restart could not be told apart'])
    t0 = clock()
    record = {'job': p['job'], 'node': p['node'], 'how': p['how'], 'pin': p['pin'], 'at': t0, 'old_boot': old}

    def keep(rec):
        try:
            save(dict(rec))
        except OSError as e:
            say(f'WARNING: the record of the interruption could not be saved ({e}); `--check` will refuse until it is')

    if save:
        try:
            save(dict(record, planned=True))
        except OSError as e:
            raise Refused([f'the record of the interruption cannot be saved ({e}): nothing was touched'])
    say(f'{p["node"]}: interrupting ({p["how"]}); boot before: {old[:8]}')
    rc, _ = ops(cluster, f'node_interrupt {p["how"]}', timeout=300)
    if rc != 0:
        raise RuntimeError(f'the cloud command failed (exit {rc}). The machine may be in any state: '
                           f'check it with job.py fleet --live before doing anything else')
    if save:
        keep(record)
    started = False
    deadline = t0 + wait_sec
    while clock() < deadline:
        st, now_boot = boot_id(read, uri)
        if now_boot and now_boot != old:
            took = clock() - t0
            say(f'{p["node"]}: back on a new boot {now_boot[:8]} after {took:.0f} s' + (' (started by this command)' if started else ''))
            done = dict(record, new_boot=now_boot, seconds=round(took), started=started)
            if save:
                keep(done)
            return done
        if not started:
            rc, state = ops(cluster, 'node_state')
            if rc == 0 and state.strip() == 'stopped':
                say(f'{p["node"]}: the machine is stopped; starting it once')
                if not start_node(cluster):
                    raise RuntimeError('the machine stayed stopped and the start command failed (no Spot capacity?). '
                                       f'Check job.py fleet --live; stop the job with job.py stop {p["job"]}')
                started = True
        sleep(poll_sec)
    raise RuntimeError(f'no new boot reported within {wait_sec} s. Check job.py fleet --live for the machine, '
                       f'then job.py stop {p["job"]} if it is not coming back')


# ---- after the job ends: what the run folder shows -----------------------------------------------------
def _lines(path):
    try:
        with open(path, encoding='utf-8') as f:
            for line in f:
                try:
                    yield json.loads(line)
                except ValueError:
                    pass                # a line torn by the power cut
    except OSError:
        return


def _epoch(v):
    """Seconds since 1970 for a `ts_wall` (an ISO UTC text, or already a number), or None."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    try:
        return datetime.datetime.fromisoformat(str(v).replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None


def _pin_lines(path):
    """The pins named by `[pin] ready pin=...` lines of a worker log excerpt."""
    out = []
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            for line in f:
                m = re.match(r'\[pin\] ready pin=([0-9a-f]+)', line)
                if m:
                    out.append(m.group(1))
    except OSError:
        pass
    return out


def _cell(e):
    return (e.get('case'), e.get('t'), e.get('delta'), e.get('L'))


def _name(c):
    return f'{c[0]}{c[1]}.{c[2]}.{c[3]}'


def _at_cut(cells):
    return (f'finished at the cut, answer saved but finish line lost with the power, never claimed again: '
            f'{", ".join(_name(c) for c in cells)}')


def lease_check(folder, cut):
    """After a power cut: were the cells the lost run held taken back only once their lease had run out?
    Returns (rows, None), or ([], why it cannot be told). It reads the claim facts that worker.py writes with each
    `task_claim` steal (prev_age_sec, prev_released, prev_same_session, lease_ttl) and its `task_held` events; a run
    from before that logging has none, and then it cannot be told."""
    if os.path.basename(os.path.normpath(folder)) != cut.get('node'):
        return [], None
    at = cut.get('at')
    timed = [(t, e) for e in _lines(os.path.join(folder, 'shadow_ledger.jsonl'))
             for t in [_epoch(e.get('ts_wall'))] if t is not None]
    timed.sort(key=lambda x: x[0])
    open_cells = set()
    for t, e in timed:
        if t >= at:
            break
        ev = e.get('event')
        if ev == 'task_claim':
            open_cells.add(_cell(e))
        elif ev in ('task_finish', 'task_abandoned', 'task_quarantined'):
            open_cells.discard(_cell(e))
    after = [e for t, e in timed if t > at]
    claims = {}
    for e in after:
        if e.get('event') == 'task_claim':
            claims.setdefault(_cell(e), e)
    # A cell can finish in the last second before the power goes: its answer reaches results.jsonl but its
    # task_finish line is lost with the power, and the restarted run finds it done and never claims it (seen on
    # intr-g-4, B11.0.4). A worker always claims a cell before it runs it, so an answer with no claim after the cut
    # was written before the cut. Such a cell had no lease to wait out; it is named in the detail, not hidden.
    answered = {_cell(r) for r in _lines(os.path.join(folder, 'results.jsonl'))}
    at_cut = sorted((c for c in open_cells if c not in claims and c in answered), key=str)
    open_cells -= set(at_cut)
    held = sum(1 for e in after if e.get('event') == 'task_held' and _cell(e) in open_cells)
    if not open_cells:
        return [], ('no cell was claimed and unfinished at the cut, so no lease had to run out'
                    + (f' ({_at_cut(at_cut)})' if at_cut else ''))
    if not any('lease_ttl' in e for e in after if e.get('event') in ('task_claim', 'task_held')):
        return [], 'the claims after the cut do not say how old the lease was (code from before claim logging)'
    bad, ages = [], []
    for c in sorted(open_cells, key=str):
        e = claims.get(c)
        if e is None:
            bad.append(f'{_name(c)}: not claimed again after the cut')
        elif e.get('claim_kind') != 'steal':
            bad.append(f'{_name(c)}: claimed fresh after the cut; the lost lease was not there to wait for')
        elif e.get('prev_same_session'):
            bad.append(f'{_name(c)}: taken back by the same session, which a machine that lost power cannot be')
        elif e.get('prev_released'):
            bad.append(f'{_name(c)}: its lease had been released, so nothing had to run out')
        elif not isinstance(e.get('prev_age_sec'), (int, float)) or not isinstance(e.get('lease_ttl'), (int, float)):
            bad.append(f'{_name(c)}: the claim does not say how old the lease was')
        elif e['prev_age_sec'] <= e['lease_ttl']:
            bad.append(f'{_name(c)}: taken when its lease was {e["prev_age_sec"]:g} s old, inside {e["lease_ttl"]} s')
        else:
            ages.append(f'{_name(c)} {e["prev_age_sec"]:g} s')
    ttl = next((e['lease_ttl'] for e in after if 'lease_ttl' in e), None)
    detail = (f'{len(open_cells)} cell(s) open at the cut, lease {ttl} s; taken back at lease age '
              f'{", ".join(ages) or "none"}; {held} held report(s) while waiting'
              + (f'; {_at_cut(at_cut)}' if at_cut else ''))
    rows = [('cells taken back only after their lease ran out', not bad, detail)]
    rows += [('  ' + b, False, '') for b in bad]
    return rows, None


def check_folder(folder, pin, cut=None):
    """[(name, ok, detail)] for one copied run folder. Every start must be on the pin and clean. When `cut` (the
    saved record of the interruption) is given and this is the interrupted node's folder, the folder must also show a
    worker run that began before the cut and one that began after it, and the restarted worker's `[pin] ready` line
    in worker_excerpt.log must name the pin. A run is a `run_id` in the shadow ledger: a resumed worker writes events
    under a new `run_id` but no new `run_start` (seen on the first real run, `intr-g-1`). Times are the node's clock
    against this computer's, so a few seconds of difference are ignored by a restart taking minutes, not by a wrongly
    set clock."""
    events = list(_lines(os.path.join(folder, 'shadow_ledger.jsonl')))
    starts = [e for e in events if e.get('event') == 'run_start']
    shas = sorted({str(e.get('git_sha') or '')[:40] for e in starts})
    rows = []
    if cut and os.path.basename(os.path.normpath(folder)) == cut.get('node'):
        at = cut.get('at')
        first = {}
        for e in events:
            t = _epoch(e.get('ts_wall'))
            if e.get('run_id') is not None and t is not None:
                first[e['run_id']] = min(first.get(e['run_id'], t), t)
        before = sum(1 for t in first.values() if t < at)
        after = sum(1 for t in first.values() if t > at)
        rows.append(('a worker run before the cut', before >= 1, f'{before} run(s) began before it'))
        rows.append(('a worker run after the cut', after >= 1, f'{after} run(s) began after it'))
        seen = _pin_lines(os.path.join(folder, 'worker_excerpt.log'))
        rows.append(('the restarted worker is on the pin', bool(seen) and all(p == pin[:7] for p in seen),
                     f'`[pin] ready` lines: {", ".join(seen) or "none"}; pin {pin[:7]}'))
    rows.append(('every start on the pin', bool(starts) and all(s == pin for s in shas),
                 f'{len(starts)} start(s); git_sha: {", ".join(s[:12] for s in shas) or "none"}; pin {pin[:12]}'))
    dirty = sum(1 for e in starts if e.get('git_dirty') is True)
    rows.append(('every start clean', dirty == 0, f'{dirty} start(s) with changed tracked files'))
    try:
        with open(os.path.join(folder, 'run.json'), encoding='utf-8') as f:
            sha = str(json.load(f).get('git_sha') or '')
        rows.append(('run.json on the pin', sha == pin, f'git_sha {sha[:12] or "none"}'))
    except (OSError, ValueError, AttributeError):
        rows.append(('run.json on the pin', False, 'run.json is missing or unreadable'))
    return rows
