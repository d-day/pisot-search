"""`job.py interrupt`: cut the power to the Spot machine that is running a pinned test job, then bring it back.

It tests what no other test can: a whole machine lost in the middle of a job, as in a Spot reclaim
(docs/JOBS.md, "Interrupting a machine"). Nothing here runs unless the caller adds --yes; without it
`plan` and `preview` only read. Only Google Cloud is supported so far (`lib.sh` `node_interrupt`).

Everything that touches the world is passed in (`ops`, `read`, `start_node`, `clock`, `sleep`), so the tests
run on fakes and no machine is ever touched by them.
"""
import json
import os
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
             f'  then: wait for {p["node"]} to report a new boot' +
             (', starting the machine if it stays stopped' if p['how'] == NOTICE else ''),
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


def execute(p, ops, read, start_node, clock=time.time, sleep=time.sleep, say=print, wait_sec=WAIT_SEC, poll_sec=POLL_SEC):
    """Interrupt the machine and wait until it reports a new boot. Returns a dict on success.
    Raises Refused before touching the machine when the old boot cannot be read, and RuntimeError afterwards
    when the machine does not come back (the message says what to check; nothing is repaired automatically)."""
    cluster = p['cluster']
    rc, out = ops(cluster, 'node_up_uri')
    uri = out.strip()
    if rc != 0 or not uri.startswith('s3://'):
        raise Refused([f'{p["node"]}: cannot tell where it reports its boot (no PISOT_STATUS_S3_URI in its cluster file)'])
    st, old = boot_id(read, uri)
    if not old:
        raise Refused([f'{p["node"]}: its last boot cannot be read from {uri} ({st}); without it a restart could not be told apart'])
    t0 = clock()
    say(f'{p["node"]}: interrupting ({p["how"]}); boot before: {old[:8]}')
    rc, _ = ops(cluster, f'node_interrupt {p["how"]}', timeout=300)
    if rc != 0:
        raise RuntimeError(f'the cloud command failed (exit {rc}). The machine may be in any state: '
                           f'check it with job.py fleet --live before doing anything else')
    started = False
    deadline = t0 + wait_sec
    while clock() < deadline:
        st, now_boot = boot_id(read, uri)
        if now_boot and now_boot != old:
            took = clock() - t0
            say(f'{p["node"]}: back on a new boot {now_boot[:8]} after {took:.0f} s' + (' (started by this command)' if started else ''))
            return {'old_boot': old, 'new_boot': now_boot, 'seconds': round(took), 'started': started, 'at': t0}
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


def check_folder(folder, pin):
    """[(name, ok, detail)] for one copied run folder: the restarted node ran the pinned code both times."""
    starts = [e for e in _lines(os.path.join(folder, 'shadow_ledger.jsonl')) if e.get('event') == 'run_start']
    shas = sorted({str(e.get('git_sha') or '')[:40] for e in starts})
    rows = [('two or more starts', len(starts) >= 2, f'{len(starts)} `run_start` event(s)'),
            ('every start on the pin', bool(starts) and all(s == pin for s in shas), f'git_sha: {", ".join(s[:12] for s in shas) or "none"}; pin {pin[:12]}')]
    try:
        with open(os.path.join(folder, 'run.json'), encoding='utf-8') as f:
            sha = str(json.load(f).get('git_sha') or '')
        rows.append(('run.json on the pin', sha == pin, f'git_sha {sha[:12] or "none"}'))
    except (OSError, ValueError, AttributeError):
        rows.append(('run.json on the pin', False, 'run.json is missing or unreadable'))
    return rows
