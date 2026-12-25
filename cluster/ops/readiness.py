#!/usr/bin/env python3
"""Readiness run: one test job shared by several nodes, with what a real run meets.

  readiness.py --nodes A,B,C[,D...] [--roles R,R,R...] (--t N | --cells CELL,...) --run-id ID [options]

The run is a test job on the shared job list (cluster/ops/job.py, docs/JOBS.md), limited
to the named nodes, so it takes the path a t=14 run takes: the job list, the test
queue's leases, checkpoints and drains. Each node has a role:
  steady   works throughout;
  preempt  is powered off the way a cloud provider reclaims a spot machine (the
           operating system shuts down and the worker drains), comes back, and later
           gets a clean stop (stop.sh) and a start again (start.sh);
  crash    powers off at once, with no drain and no hand-back, and stays off, so the
           others must take over its cells once their leases lapse;
  both     the preempt events, then the crash (for two-node runs).
Without --roles: two nodes are steady,both; three or more are steady,preempt,crash
and steady for the rest. Nodes with the same role meet their events at the same time.

When the job is done, every node that is off (crashed, or idle past its grace) is powered
on again to hand in its files, every node's run folder is copied to <runs dir>/<run id>/<node>/<run id>/, the nodes
whose current job is this one (or none) are stopped with stop.sh, and
analysis/readiness_report.py writes the report (docs/READINESS.md).

Every node must take jobs (PISOT_JOBS, not held), must have reported to the job list,
and must not be on another job; the run checks this first and starts nothing if not.
--budget is checked by this script from each node's own cost state, once a minute: a
node past it stops the job. If the script dies, only the node's own cap (PISOT_BUDGET_USD)
is left. Times are minutes from the start. --dry-run prints the plan and the commands,
and calls no cloud and no S3.

--bringup --nodes A[,B...] runs the bring-up check instead (bringup.py): each node is
powered on, self-tested, its settings read, and stopped again; no job is made.
"""
import argparse
import base64
import json
import os
import subprocess
import sys
import time

OPS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(OPS))
ROLES = ('steady', 'preempt', 'crash', 'both')
WHAT = ('{n} machines share one job from the same list of work. One is shut down the way '
        'a cloud provider takes back a cheap machine and then comes back, and is later '
        'stopped and started again. One fails without warning and stays off.')
LEARN = ('Whether the machines pass work between them and carry on after each event, '
         'with exactly the right answers and the settings planned for the next stage.')
SERIES = 'The check that the system is ready for the next stage of the search, December 2026.'
NUMBERS = {2: 'Two', 3: 'Three', 4: 'Four', 5: 'Five', 6: 'Six', 7: 'Seven', 8: 'Eight'}
LEASE_TTL = 1800      # the test queue's lease: jobs have no setting for it (jobs.py)

# Prints "<done keys as JSON> <total> <1 if job_done> <cum_usd or -1>" for a run folder on a
# node. results.jsonl holds only the cells this node finished; job_done is written when
# the worker exits 0, which in a shared run means every cell in the queue is done, also
# the ones a node that is now off finished. cum_usd is the node's spend so far
# (cost_state.json, two folders up).
PROGRESS_PY = r'''
import json, os, sys
d = sys.argv[1]
fin = int(os.path.exists(os.path.join(d, 'job_done')))
try:
    cum = float(json.load(open(os.path.join(d, '..', '..', 'cost_state.json'))).get('cum_usd', -1))
except (OSError, ValueError, TypeError, AttributeError):
    cum = -1.0
try:
    cells = {tuple(c) for c in json.load(open(os.path.join(d, 'run.json')))['cells']}
except (OSError, ValueError):
    print('[] 0', fin, cum); raise SystemExit
done = set()
try:
    for line in open(os.path.join(d, 'results.jsonl')):
        try:
            r = json.loads(line); done.add((r['case'], r['t'], r['delta'], r['L']))
        except (ValueError, KeyError):
            pass
except OSError:
    pass
print(json.dumps(sorted(done & cells)), len(cells), fin, cum)
'''


def log(msg):
    print(time.strftime('%H:%M:%S'), msg, flush=True)


def default_roles(n):
    return ['steady', 'both'] if n == 2 else ['steady', 'preempt', 'crash'] + ['steady'] * (n - 3)


class Ops:
    def __init__(self, a):
        self.a, self.dry = a, a.dry_run
        self.root = os.path.join(os.path.expanduser(a.runs_dir), a.run_id)
        self.plan = {'run_id': a.run_id, 'job': a.run_id, 'path': 'jobs',
                     'nodes': dict(zip(('steady', 'preempt', 'crash'), a.roles)),
                     'roles': dict(a.role_of), 'machines': {}, 'spend': {},
                     'settings': {k: getattr(a, k) for k in
                                  ('preempt_at', 'preempt_for', 'stop_at', 'crash_at', 'budget')},
                     'events': []}
        self._store = None

    # ---- what talks to the outside ----
    def lib(self, node, script, timeout=1200):
        """Run a bash snippet with lib.sh loaded for this node's cluster file."""
        cmd = f'. "{OPS}/lib.sh"; DRY_RUN={int(self.dry)}; load_cluster "$1" >/dev/null; {script}'
        if self.dry and not script.startswith('echo'):
            log(f'[dry-run] {node}: {script}')
            return ''
        try:
            r = subprocess.run(['bash', '-c', cmd, 'readiness', node], capture_output=True,
                               text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return ''
        return r.stdout.strip()

    def ops(self, script, *args, check=True):
        """Run cluster/ops/<script> (start.sh, stop.sh, job.py) with these arguments."""
        path = os.path.join(OPS, script)
        cmd = ([sys.executable] if script.endswith('.py') else ['bash']) + [path, *args]
        if script.endswith('.py') and self.a.jobs:
            cmd[2:2] = ['--jobs', self.a.jobs]
        log(('[dry-run] ' if self.dry else '') + ' '.join([script, *args]))
        if self.dry:
            return 0
        r = subprocess.run(cmd)
        if r.returncode and check:
            raise SystemExit(f'{script} {" ".join(args[:2])} failed ({r.returncode})')
        return r.returncode

    def store(self):
        """The job list (cluster/jobs.py), read with the same address job.py uses."""
        if self._store is None:
            sys.path.insert(0, OPS)
            sys.path.insert(0, os.path.dirname(OPS))
            import job as jobcli  # noqa: E402  (job.py, beside this file)
            import jobs as J      # noqa: E402
            self._store = J.JobStore(jobcli.jobs_uri(self.a.jobs))
        return self._store

    def record(self, kind, node):
        self.plan['events'].append({'kind': kind, 'node': node, 'at': time.time()})
        self.save()

    def failed(self, step, node, why):
        log(f'STEP FAILED: {step} {node}: {why}')
        self.plan.setdefault('failed_steps', []).append({'step': step, 'node': node, 'why': str(why)})
        self.save()

    def save(self):
        if self.dry:
            return
        os.makedirs(self.root, exist_ok=True)
        with open(os.path.join(self.root, 'plan.json'), 'w') as f:
            json.dump(self.plan, f, indent=1)

    # ---- before anything starts ----
    def preflight(self):
        """Refusals, before any node or job is touched. [] when the run may go ahead."""
        a, out = self.a, []
        for n in a.nodes:
            info = self.lib(n, 'echo "$PROVIDER|${AWS_INSTANCE_TYPE:-}${GCP_MACHINE_TYPE:-}'
                               '${OCI_SHAPE:+$OCI_SHAPE/${OCI_OCPUS:-?}}"')
            provider, _, machine = info.partition('|')
            self.plan['machines'][n] = machine or provider or '?'
            if not provider:
                out.append(f'{n}: no cluster file clusters/{n}.env here')
            elif provider == 'local':
                out.append(f'{n}: this PC cannot take part: its node has no shared queue, '
                           'and a crash or preemption cannot be played on it')
        if self.dry:
            log('[dry-run] would check the job list: no job named '
                f'{a.run_id} yet, and every node has reported and is on no other job')
            return out
        try:
            st = self.store()
            if st.get(a.run_id) is not None:
                out.append(f'{a.run_id}: a job of that name exists; use a new --run-id')
            reports = st.nodes()
        except Exception as e:      # an unreadable list must stop the run, not look empty
            return out + [f'the job list cannot be read: {e}']
        now = time.time()
        for n in a.nodes:
            r = reports.get(n)
            if r is None:
                out.append(f'{n}: has never reported to the job list; it needs PISOT_JOBS in its '
                           'node.env and PISOT_HOLD=0 (docs/JOBS.md, "Set up a node")')
            elif now - r.get('ts', 0) < 900 and r.get('job') not in (None, a.run_id):
                out.append(f'{n}: is working on job {r["job"]}; wait for it, never stop it '
                           'without asking whoever started it')
        return out

    def job_args(self):
        a = self.a
        args = ['start', a.run_id, '--kind', 'verification', '--by', a.by,
                '--what', a.what, '--learn', a.learn, '--series', a.series,
                '--priority', str(a.priority)]
        args += ['--t', a.t] if a.t else []
        if a.cells:
            args += ['--cells', *[c for c in a.cells.split(',') if c]]
        for n in a.nodes:
            args += ['--node', n]
        return args

    # ---- what happens to the nodes ----
    def start(self, node, wait=False):
        """Power a node on (or leave it on) and clear a parked marker; its job loop takes
        the job up again by itself. Without wait the schedule is not held up by a boot."""
        self.ops('start.sh', node, *([] if wait else ['--no-wait']))

    def step(self, what, node):
        """One planned step. A step that fails is written down and the run goes on, so the
        nodes still get collected and stopped, and the report says what failed."""
        fn = {'preempt': self.preempt, 'back': self.start, 'stop': self.clean_stop,
              'resume': self.start, 'crash': self.crash}[what]
        try:
            fn(node)
        except SystemExit as e:
            self.failed(what, node, e)

    def preempt(self, node):
        log(f'{node}: preempting (power off with an operating-system shutdown, like a reclaimed spot machine)')
        self.record('preempt', node)
        self.lib(node, 'node_stop_cloud; wait_state stopped 600')

    def clean_stop(self, node):
        log(f'{node}: clean stop with stop.sh (patient drain, power off)')
        self.record('stop', node)
        self.ops('stop.sh', node)

    def crash(self, node):
        log(f'{node}: crashing (immediate power-off: no drain, no hand-back) and parking it')
        self.record('crash', node)
        self.lib(node, "park_node 'readiness run: simulated crash'; "
                       "node_ssh \"sudo sh -c 'sync; echo 1 > /proc/sys/kernel/sysrq; "
                       "echo o > /proc/sysrq-trigger'\" >/dev/null 2>&1; wait_state stopped 600", timeout=900)

    def progress(self, nodes):
        """(cells these nodes finished, total cells, whether one of them says the whole run
        is done, {node: spend so far}, [nodes that are on]), from the nodes that are on. Cells a crashed node
        finished before it went off are in no running node's results, so the count alone
        can stay short."""
        done, total, fin, spend, on = set(), 0, False, {}, []
        b64 = base64.b64encode(PROGRESS_PY.encode()).decode()
        for n in nodes:
            if self.lib(n, 'node_state') != 'running':
                continue
            on.append(n)
            out = self.lib(n, f'node_ssh "echo {b64} | base64 -d | $SUDO python3 - '
                              f'$NODE_HOME/data/speculative/{self.a.run_id}" 2>/dev/null', timeout=180)
            try:
                keys, tot, f, cum = out.rsplit(' ', 3)
                done |= {tuple(k) for k in json.loads(keys)}
                total = max(total, int(tot))
                fin = fin or f == '1'
                if float(cum) >= 0:
                    spend[n] = float(cum)
            except ValueError:
                continue
        return len(done), total, fin, spend, on

    def job_state(self):
        try:
            job = self.store().get(self.a.run_id)
        except Exception as e:
            log(f'the job list cannot be read just now ({e!r})'[:200])
            return None
        return job['state'] if job else None

    def over_budget(self, spend):
        """Nodes whose spend since the run began is past --budget. The first reading of a
        node is its start; time before that reading (boot, self-test) is not counted."""
        out = []
        for n, cum in spend.items():
            first = self.plan['spend'].setdefault(n, [cum, cum])
            first[1] = cum
            if cum - first[0] > self.a.budget:
                out.append(n)
        return out

    # ---- the run ----
    def schedule(self):
        a, plan = self.a, []
        for n, r in a.role_of.items():
            if r in ('preempt', 'both'):
                plan += [(a.preempt_at, 'preempt', n), (a.preempt_at + a.preempt_for, 'back', n),
                         (a.stop_at, 'stop', n), (a.stop_at + 2, 'resume', n)]
            if r in ('crash', 'both'):
                plan.append((a.crash_at, 'crash', n))
        return sorted(plan, key=lambda p: (p[0], a.nodes.index(p[2])))

    def run(self):
        a = self.a
        plan = self.schedule()
        log(f'readiness run {a.run_id} as a test job on {len(a.nodes)} nodes: '
            + ', '.join(f'{n} {r}' for n, r in a.role_of.items()))
        for m, what, n in plan:
            log(f'  at {m:>4.0f} min: {what} {n}')
        refused = self.preflight()
        if refused:
            for r in refused:
                log(f'REFUSED: {r}')
            log('nothing was started')
            return 1
        try:
            self.ops('job.py', *self.job_args())
        except SystemExit as e:
            log(f'the job was not added ({e}); nothing was started')
            return 1
        for n in a.nodes:
            try:
                self.start(n)
            except SystemExit as e:
                self.failed('start', n, e)
        t0 = time.time()
        self.plan['t0'] = t0
        self.save()
        if self.dry:
            for _, what, n in plan:
                self.step(what, n)
            return self.finish(t0, done=True)
        last, deadline, quiet = None, t0 + a.max_hours * 3600, 0
        while True:
            now = (time.time() - t0) / 60
            while plan and plan[0][0] <= now:
                _, what, n = plan.pop(0)
                self.step(what, n)
            crashed = {e['node'] for e in self.plan['events'] if e['kind'] == 'crash'}
            d, t, fin, spend, on = self.progress([n for n in a.nodes if n not in crashed])
            state = self.job_state()
            fin = fin or state == 'done'
            if (d, t, fin) != last:
                log(f'{d}/{t} cells done by the nodes that are on'
                    + ('; the job is done' if fin else ''))
                last = (d, t, fin)
            over = self.over_budget(spend)
            if over:
                self.failed('budget', ','.join(over), f'spent more than ${a.budget} since the start; stopping the job')
                break
            pending = any(w in ('back', 'resume') for _, w, _ in plan)
            if fin and not pending:
                break
            # Every node that should be working is off by itself (grace period over):
            # nothing will finish the job, so stop waiting.
            quiet = quiet + 1 if not pending and not on and now > 5 else 0
            if quiet >= 3:
                self.failed('wait', '-', 'every node that should work is off and the job is not done')
                break
            if time.time() > deadline:
                self.failed('wait', '-', f'stopped after {a.max_hours} h with {d}/{t} cells done')
                break
            time.sleep(a.poll)
        return self.finish(t0, done=fin)

    def collect(self, node):
        """Copy the node's run folder here, without code and checkpoints. True if the copy worked."""
        to = os.path.join(self.root, node, self.a.run_id)
        if self.dry:
            log(f'[dry-run] {node}: copy $NODE_HOME/data/speculative/{self.a.run_id} to {to}')
            return True
        os.makedirs(to, exist_ok=True)
        tgz = os.path.join(to, '.run.tgz')
        out = self.lib(node, f'node_ssh "sudo tar -C $NODE_HOME/data/speculative/{self.a.run_id} '
                             f'--exclude=./code --exclude=./ckpt -cz ." > "{tgz}" && tar -xzf "{tgz}" -C "{to}" '
                             f'&& echo COLLECTED; rm -f "{tgz}"', timeout=900)
        return out.endswith('COLLECTED')

    def reachable(self, node):
        """True if the node answers over SSH. A cloud can still call a machine running that has
        powered itself off (the crash is a guest power-off), so the state alone is not enough."""
        return self.lib(node, 'node_ssh true >/dev/null 2>&1 && echo yes', timeout=120).endswith('yes')

    def finish(self, t0, done):
        """Stop the job if it is not done, bring crashed nodes back to hand in their files,
        collect, stop the nodes that are still ours, report."""
        a = self.a
        if not done:
            self.ops('job.py', 'stop', a.run_id, check=False)
            if not self.dry:
                time.sleep(180)     # nodes save their place within a minute or so
        # Crashed nodes, and nodes that powered themselves off after their idle grace, hold
        # results nobody else has: power them on to hand them in. The job is done or
        # stopped, so they take nothing.
        for n in a.nodes:
            if self.dry:
                off = a.role_of[n] in ('crash', 'both')
            else:
                state = self.lib(n, 'node_state')
                off = state != 'running' or not self.reachable(n)
                if state == 'running' and off:
                    # The cloud says running but nothing answers: the guest is powered off. Stop it
                    # for the cloud first, so that start brings it up again.
                    log(f'{n}: the cloud says running but it does not answer over SSH; stopping it first')
                    self.lib(n, 'node_stop_cloud; wait_state stopped 600', timeout=900)
            if off:
                log(f'{n}: powering on again to hand in its files')
                try:
                    self.start(n, wait=True)
                except SystemExit as e:
                    self.failed('return', n, e)
        try:
            reports = {} if self.dry else self.store().nodes()
        except Exception:
            reports = {}
        for n in a.nodes:
            if not self.dry and self.lib(n, 'node_state') != 'running':
                self.failed('collect', n, 'off; its folder could not be copied')
                continue
            if not self.collect(n):
                self.failed('collect', n, 'its run folder could not be copied: the node did not answer, or has '
                                          'no folder for this run, so its results are missing from the report')
            job = (reports.get(n) or {}).get('job')
            if job not in (None, a.run_id):
                log(f'{n}: now on job {job}; left on, not stopped')
                continue
            self.ops('stop.sh', n, check=False)
        self.plan['end'] = time.time()
        self.save()
        if self.dry:
            return 0
        rep = os.path.join(self.root, 'report.md')
        r = subprocess.run([sys.executable, os.path.join(REPO, 'analysis', 'readiness_report.py'),
                            '--runs-dir', self.root, '--out', rep, '--lease-ttl', str(LEASE_TTL)])
        failed = self.plan.get('failed_steps', [])
        for f in failed:
            log(f"FAILED STEP: {f['step']} {f['node']}: {f['why']}")
        log(f'report: {rep} ({"passed" if r.returncode == 0 and not failed else "FAILED"}), '
            f'{(time.time() - t0) / 60:.0f} min in all')
        return 1 if (r.returncode or failed) else 0


def main(argv=None):
    # --bringup: check nodes can take part, with no job (bringup.py; docs/READINESS.md).
    if '--bringup' in (sys.argv[1:] if argv is None else argv):
        import bringup
        return bringup.main(argv)
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument('--nodes', required=True, help='two or more cluster names, in role order')
    ap.add_argument('--roles', help='one per node: steady, preempt, crash or both '
                                    '(default: steady,both for two nodes; steady,preempt,crash,steady... for more)')
    ap.add_argument('--run-id', required=True, help='also the job id: a new one for every attempt')
    ap.add_argument('--t', help='half-degrees, e.g. 12 or 12-13')
    ap.add_argument('--cells', help='only these cells, e.g. B13.1.7,B13.1.8 (replaces --t: only these are searched)')
    ap.add_argument('--by', default='Claude')
    ap.add_argument('--what', help='plain English for the dashboard; must differ from every other job\'s '
                                   '(default: a description of this run with the number of machines)')
    ap.add_argument('--learn', default=LEARN)
    ap.add_argument('--series', default=SERIES)
    ap.add_argument('--priority', type=int, default=0, help='job priority (default 0: interrupts nothing)')
    ap.add_argument('--jobs', help='address of the job list (default as job.py: $PISOT_JOBS or ~/.config/pisot/jobs_uri)')
    ap.add_argument('--budget', type=float, default=4.0,
                    help='dollars each node may spend on this run; checked by this script once a minute')
    ap.add_argument('--preempt-at', type=float, default=10)
    ap.add_argument('--preempt-for', type=float, default=5)
    ap.add_argument('--stop-at', type=float, default=30)
    ap.add_argument('--crash-at', type=float, default=20)
    ap.add_argument('--lease-ttl', type=int, default=LEASE_TTL,
                    help='only 1800 is possible: a test job has no lease setting (docs/READINESS.md)')
    ap.add_argument('--poll', type=float, default=60)
    ap.add_argument('--max-hours', type=float, default=6)
    ap.add_argument('--runs-dir', default=os.environ.get('TEST_RUNS_DIR', '~/pisot-test-runs'))
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args(argv)
    a.nodes = [n for n in a.nodes.split(',') if n]
    if len(a.nodes) < 2 or len(set(a.nodes)) != len(a.nodes):
        ap.error('--nodes: two or more different cluster names')
    roles = [r for r in a.roles.split(',') if r] if a.roles else default_roles(len(a.nodes))
    if len(roles) != len(a.nodes) or set(roles) - set(ROLES):
        ap.error('--roles: one of steady, preempt, crash or both for each node')
    if 'steady' not in roles:
        ap.error('--roles: at least one node must be steady, to finish the work and take cells over')
    if not set(roles) & {'preempt', 'both'} or not set(roles) & {'crash', 'both'}:
        ap.error('--roles: the run needs a preempted node and a crashed node (or one node that is both)')
    a.role_of = dict(zip(a.nodes, roles))

    def first(*want):
        return next(n for n in a.nodes if a.role_of[n] in want)
    # The first node of each role, as plan.json and the two-node form always had them.
    a.roles = (first('steady'), first('preempt', 'both'), first('crash', 'both'))
    if a.lease_ttl != LEASE_TTL:
        ap.error('--lease-ttl: a test job always uses the 1800 s lease; a shorter one needs a '
                 'job setting that does not exist yet (docs/READINESS.md, "Short mechanics check")')
    if not (a.t or a.cells):
        ap.error('say which work: --t or --cells')
    if a.what is None:
        a.what = WHAT.format(n=NUMBERS.get(len(a.nodes), str(len(a.nodes))))
    if not a.preempt_at + a.preempt_for < a.stop_at:
        ap.error('the preempted node must be back before its clean stop')
    if 'both' in roles and not a.crash_at > a.stop_at + 2:
        ap.error('a node that is both preempted and crashed crashes last: after the clean stop and the start again')
    return Ops(a).run()


if __name__ == '__main__':
    sys.exit(main())
