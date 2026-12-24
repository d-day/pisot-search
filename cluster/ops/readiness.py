#!/usr/bin/env python3
"""Readiness run: one test run shared by three nodes, with what a real run meets.

  readiness.py --nodes A,B[,C] (--t N | --cells CELL,...) --run-id ID [options]

Every node runs the same test run from the shared S3 test queue (test.sh --shared),
with the nodes' own default settings. During the run:
  * node A works throughout;
  * node B is preempted (powered off the way a cloud provider reclaims a spot
    machine: the operating system shuts down and the worker drains), comes back,
    and later gets a clean stop (test.sh end) and a resume;
  * node C crashes: the machine powers off at once, with no drain and no hand-back.
    It stays off, so A and B must take over its cells once their leases lapse.
When every cell is done, C is powered on again to hand in its files, test.sh
collects every node's folder, the nodes are powered off and
analysis/readiness_report.py writes the report (docs/READINESS.md).

Everything goes through test.sh and the ops library: start, resume, collect and
end are test.sh; power off and on are lib.sh. Times are minutes from the start.
A node that takes jobs (PISOT_JOBS in its node.env) cannot take part: test.sh
refuses it, and then the nodes already started are ended and nothing else runs.
--dry-run prints the plan and runs test.sh with --dry-run, changing nothing. It still
reads each node's state from its cloud (test.sh start asks for it).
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
WHAT = ('Three machines share one job from the same list of work. One is shut down the way '
        'a cloud provider takes back a cheap machine and then comes back, and is later '
        'stopped and started again. One fails without warning and stays off.')
LEARN = ('Whether the machines pass work between them and carry on after each event, '
         'with exactly the right answers and the settings planned for the next stage.')
SERIES = 'The check that the system is ready for the next stage of the search, December 2026.'

# Prints "<done keys as JSON> <total> <1 if job_done>" for a run folder on a node.
# results.jsonl holds only the cells this node finished; job_done is written when the
# worker exits 0, which in a shared run means every cell in the queue is done, also the
# ones a node that is now off finished.
PROGRESS_PY = r'''
import json, os, sys
d = sys.argv[1]
fin = int(os.path.exists(os.path.join(d, 'job_done')))
try:
    cells = {tuple(c) for c in json.load(open(os.path.join(d, 'run.json')))['cells']}
except (OSError, ValueError):
    print('[] 0', fin); raise SystemExit
done = set()
try:
    for line in open(os.path.join(d, 'results.jsonl')):
        try:
            r = json.loads(line); done.add((r['case'], r['t'], r['delta'], r['L']))
        except (ValueError, KeyError):
            pass
except OSError:
    pass
print(json.dumps(sorted(done & cells)), len(cells), fin)
'''


def log(msg):
    print(time.strftime('%H:%M:%S'), msg, flush=True)


class Ops:
    def __init__(self, a):
        self.a, self.dry = a, a.dry_run
        self.root = os.path.join(os.path.expanduser(a.runs_dir), a.run_id)
        self.plan = {'run_id': a.run_id, 'nodes': dict(zip(('steady', 'preempt', 'crash'), a.roles)),
                     'settings': {k: getattr(a, k) for k in
                                  ('preempt_at', 'preempt_for', 'stop_at', 'crash_at')},
                     'events': []}

    def lib(self, node, script, timeout=1200):
        """Run a bash snippet with lib.sh loaded for this node's cluster file."""
        cmd = f'. "{OPS}/lib.sh"; DRY_RUN={int(self.dry)}; load_cluster "$1" >/dev/null; {script}'
        if self.dry and not script.startswith(('node_state', 'echo')):
            log(f'[dry-run] {node}: {script}')
            return ''
        try:
            r = subprocess.run(['bash', '-c', cmd, 'readiness', node], capture_output=True,
                               text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return ''
        return r.stdout.strip()

    def test_sh(self, node, action, *extra, check=True):
        env = dict(os.environ, TEST_RUNS_DIR=os.path.join(self.root, node))
        cmd = ['bash', os.path.join(OPS, 'test.sh'), node, action, *extra]
        if self.dry:
            cmd.append('--dry-run')
        log(f'{node}: test.sh {action}')
        r = subprocess.run(cmd, env=env)
        if r.returncode and check:
            raise SystemExit(f'{node}: test.sh {action} failed ({r.returncode}); stopping here. '
                             f'End each node with: test.sh <node> end')
        return r.returncode

    def start_args(self):
        a = self.a
        args = ['--shared', '--run-id', a.run_id, '--kind', 'verification', '--by', a.by,
                '--what', a.what, '--learn', a.learn, '--series', a.series,
                '--budget', str(a.budget), '--keep', str(a.keep)]
        args += ['--t', a.t] if a.t else []
        args += ['--cells', a.cells] if a.cells else []
        for kv in a.set or []:
            args += ['--set', kv]
        if a.lease_ttl != 1800:
            args += ['--set', f'PISOT_TEST_LEASE_TTL={a.lease_ttl}']
        return args

    def record(self, kind, node):
        self.plan['events'].append({'kind': kind, 'node': node, 'at': time.time()})
        self.save()

    def save(self):
        if self.dry:
            return
        os.makedirs(self.root, exist_ok=True)
        with open(os.path.join(self.root, 'plan.json'), 'w') as f:
            json.dump(self.plan, f, indent=1)

    # ---- what happens to the nodes ----
    def start(self, node):
        self.test_sh(node, 'start', *self.start_args())

    def step(self, what, node):
        """One planned step. A step that fails is written down and the run goes on, so the
        nodes still get collected and powered off, and the report says what failed."""
        fn = {'preempt': self.preempt, 'back': self.power_on_and_resume, 'stop': self.clean_stop,
              'resume': self.start, 'crash': self.crash}[what]
        try:
            fn(node)
        except SystemExit as e:
            log(f'STEP FAILED: {what} {node}: {e}')
            self.plan.setdefault('failed_steps', []).append({'step': what, 'node': node, 'why': str(e)})
            self.save()

    def power_on_and_resume(self, node):
        """After a preemption or crash: power on. A node whose test settings survived
        takes the run up again by itself; otherwise test.sh starts it again."""
        st = self.lib(node, 'node_state')
        if st == 'stopped' or self.dry:
            self.lib(node, 'unpark_node; node_start; wait_state running 300 && wait_ssh && wait_service 900')
        ours = self.lib(node, "node_ssh \"f=/var/lib/pisot/data/test.env; [ -e \\$HOME/.pisot/test.env ] "
                              "&& f=\\$HOME/.pisot/test.env; $SUDO sed -n 's/^PISOT_SPECULATIVE_RUN_ID=//p' "
                              "\\$f 2>/dev/null; $SYSTEMCTL is-active pisot-node\" 2>/dev/null")
        lines = ours.split()
        if not self.dry and lines[:1] == [self.a.run_id] and lines[-1:] == ['active']:
            log(f'{node}: back and working on {self.a.run_id} by itself')
        else:
            self.start(node)

    def preempt(self, node):
        log(f'{node}: preempting (power off with an operating-system shutdown, like a reclaimed spot machine)')
        self.record('preempt', node)
        self.lib(node, 'node_stop_cloud; wait_state stopped 600')

    def clean_stop(self, node):
        log(f'{node}: clean stop with test.sh end')
        self.record('stop', node)
        self.test_sh(node, 'end')

    def crash(self, node):
        log(f'{node}: crashing (immediate power-off: no drain, no hand-back) and parking it')
        self.record('crash', node)
        self.lib(node, "park_node 'readiness run: simulated crash'; "
                       "node_ssh \"sudo sh -c 'sync; echo 1 > /proc/sys/kernel/sysrq; "
                       "echo o > /proc/sysrq-trigger'\" >/dev/null 2>&1; wait_state stopped 600", timeout=900)

    def progress(self, nodes):
        """(cells these nodes finished, total cells, whether one of them says the whole run
        is done), from the nodes that are on. Cells the crashed node finished before it
        went off are in no running node's results, so the count alone can stay short."""
        done, total, fin = set(), 0, False
        b64 = base64.b64encode(PROGRESS_PY.encode()).decode()
        for n in nodes:
            if self.lib(n, 'node_state') != 'running':
                continue
            out = self.lib(n, f'node_ssh "echo {b64} | base64 -d | $SUDO python3 - '
                              f'$NODE_HOME/data/speculative/{self.a.run_id}" 2>/dev/null', timeout=180)
            try:
                keys, tot, f = out.rsplit(' ', 2)
                done |= {tuple(k) for k in json.loads(keys)}
                total = max(total, int(tot))
                fin = fin or f == '1'
            except ValueError:
                continue
        return len(done), total, fin

    def start_all(self):
        """Start every node. If test.sh refuses one (a node that takes jobs, one on another
        test run, one doing proof work), end the nodes already started so none is left on
        alone, and stop. The refused node is not touched: it may be someone else's."""
        started = []
        for n in self.a.nodes:
            try:
                self.start(n)
            except SystemExit as e:
                log(f'START FAILED: {n}: {e}')
                for m in started:
                    log(f'{m}: ending it, since the run cannot go ahead')
                    self.test_sh(m, 'end', check=False)
                log(f'{n}: test.sh may have powered it on before refusing it; check it, and do not '
                    f'end or edit a node that takes jobs or is on another run without asking')
                self.plan.setdefault('failed_steps', []).append({'step': 'start', 'node': n, 'why': str(e)})
                self.save()
                return False
            started.append(n)
        return True

    # ---- the run ----
    def run(self):
        a = self.a
        steady, pre, cra = a.roles
        if self.lib(cra, 'echo $PROVIDER') == 'local':
            raise SystemExit(f'{cra}: the crash node must be a cloud machine, not this PC')
        plan = sorted([(a.preempt_at, 'preempt', pre), (a.preempt_at + a.preempt_for, 'back', pre),
                       (a.stop_at, 'stop', pre), (a.stop_at + 2, 'resume', pre),
                       (a.crash_at, 'crash', cra)])
        log(f'readiness run {a.run_id}: steady {steady}, preempted and stopped {pre}, crashed {cra}')
        for m, what, n in plan:
            log(f'  at {m:>4.0f} min: {what} {n}')
        if not self.start_all():
            return 1
        t0 = time.time()
        self.plan['t0'] = t0
        self.save()
        if self.dry:
            for _, what, n in plan:
                self.step(what, n)
            self.finish(t0)
            return 0
        last, deadline = None, t0 + a.max_hours * 3600
        while True:
            now = (time.time() - t0) / 60
            while plan and plan[0][0] <= now:
                _, what, n = plan.pop(0)
                self.step(what, n)
            d, t, fin = self.progress([steady, pre])
            if (d, t, fin) != last:
                log(f'{d}/{t} cells done by the nodes that are on'
                    + ('; a node reports the whole run done' if fin else ''))
                last = (d, t, fin)
            if (fin or (t and d >= t)) and not any(w in ('back', 'resume') for _, w, _ in plan):
                break
            if time.time() > deadline:
                log(f'stopping after {a.max_hours} h with {d}/{t} cells done')
                break
            time.sleep(a.poll)
        return self.finish(t0)

    def finish(self, t0):
        """Bring the crashed node back to hand in its files, collect, power off, report."""
        a = self.a
        cra = a.roles[2]
        if any(e['kind'] == 'crash' for e in self.plan['events']) or self.dry:
            log(f'{cra}: powering on again to hand in its files')
            self.power_on_and_resume(cra)
        for n in a.nodes:
            if self.dry:     # test.sh wait has no dry run: it would try to reach the node
                log(f'[dry-run] {n}: test.sh wait (copies its folder to {self.root}/{n})')
                continue
            self.test_sh(n, 'wait', check=False)
        for n in a.nodes:
            self.test_sh(n, 'end', check=False)
        self.plan['end'] = time.time()
        self.save()
        if self.dry:
            return 0
        rep = os.path.join(self.root, 'report.md')
        r = subprocess.run([sys.executable, os.path.join(REPO, 'analysis', 'readiness_report.py'),
                            '--runs-dir', self.root, '--out', rep,
                            '--lease-ttl', str(self.a.lease_ttl)])
        failed = self.plan.get('failed_steps', [])
        for f in failed:
            log(f"FAILED STEP: {f['step']} {f['node']}: {f['why']}")
        log(f'report: {rep} ({"passed" if r.returncode == 0 and not failed else "FAILED"}), '
            f'{(time.time() - t0) / 60:.0f} min in all')
        return 1 if (r.returncode or failed) else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument('--nodes', required=True, help='three cluster names: steady,preempted,crashed; or two: steady,other, where the '
                         'other node is reclaimed, stopped and resumed, and crashes last')
    ap.add_argument('--run-id', required=True)
    ap.add_argument('--t', help='half-degrees, e.g. 12 or 12-13')
    ap.add_argument('--cells', help='only these cells, e.g. B13.1.7,B13.1.8')
    ap.add_argument('--by', default='Claude')
    ap.add_argument('--what', default=WHAT)
    ap.add_argument('--learn', default=LEARN)
    ap.add_argument('--series', default=SERIES)
    ap.add_argument('--set', action='append', help='passed to test.sh --set')
    ap.add_argument('--budget', type=float, default=4.0, help='dollars per node (test.sh --budget)')
    ap.add_argument('--keep', type=int, default=90,
                    help='test.sh --keep minutes: a node powers itself off this long after its work is done; '
                         'longer than the whole run, so nothing is off before it is collected')
    ap.add_argument('--preempt-at', type=float, default=10)
    ap.add_argument('--preempt-for', type=float, default=5)
    ap.add_argument('--stop-at', type=float, default=30)
    ap.add_argument('--crash-at', type=float, default=20)
    ap.add_argument('--lease-ttl', type=int, default=1800,
                    help='seconds a claim lasts without a heartbeat (default 1800, the real value); '
                         'a shorter one tests the mechanism only, not the measured value')
    ap.add_argument('--poll', type=float, default=60)
    ap.add_argument('--max-hours', type=float, default=6)
    ap.add_argument('--runs-dir', default=os.environ.get('TEST_RUNS_DIR', '~/pisot-test-runs'))
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args(argv)
    a.nodes = [n for n in a.nodes.split(',') if n]
    if len(a.nodes) not in (2, 3) or len(set(a.nodes)) != len(a.nodes):
        ap.error('--nodes: two or three different cluster names')
    # Two nodes: the second takes every event in turn, the crash last. Three: one each.
    a.roles = tuple(a.nodes) if len(a.nodes) == 3 else (a.nodes[0], a.nodes[1], a.nodes[1])
    if not (a.t or a.cells):
        ap.error('say which work: --t or --cells')
    if not a.preempt_at + a.preempt_for < a.stop_at:
        ap.error('the preempted node must be back before its clean stop')
    if len(a.nodes) == 2 and not a.crash_at > a.stop_at + 2:
        ap.error('with two nodes the crash comes last: after the clean stop and the resume')
    return Ops(a).run()


if __name__ == '__main__':
    sys.exit(main())
