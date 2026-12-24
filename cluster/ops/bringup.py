#!/usr/bin/env python3
"""Bring-up check: can these nodes take part in a readiness run? Starts no job.

  readiness.py --bringup --nodes A[,B...] [--run-id ID] [--budget USD] [--estimate] [--dry-run]
  (the same as bringup.py --nodes ...)

For each node in turn:
  1. Preflight, with the readiness run's refusals: a cluster file here, not this PC, the
     job list readable, not on another job, and off (a node that is on is someone's).
     One refusal and nothing is started.
  2. Power on with start.sh (which runs the node's safe updater), timed.
  3. Wait for the node's power-on self-test (PISOT_POST) and its report to the job list.
     A failed self-test is a failed bring-up.
  4. Read the node's settings over ssh, read-only, and check each against what a
     readiness run needs (ok / wrong / could not read). Nothing is changed: the
     change needed is printed instead.
  5. Stop it with stop.sh (patient drain) and confirm it is off. This happens also
     after a failed step; a node that has taken up another job meanwhile is left on.
  6. Write report.md and plan.json to <runs dir>/<run id>/.

--budget is per node, checked while waiting: the larger of the node's modelled spend
since its first reading and its time on at its hourly rate. Past it, the node is
stopped at once. --dry-run prints every command, calls no cloud and no S3, and writes
nothing. docs/READINESS.md, "Bring-up check", has the evidence for the limits.
"""
import argparse
import base64
import json
import os
import sys
import time

OPS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, OPS)
import readiness as R  # noqa: E402

# Minutes of idle grace a readiness run needs. A crashed node's lease lapses 30 min
# (LEASE_TTL) after its last heartbeat; a node with no free cell checks again every
# 60 s or so (job_loop.py), so a node that ran out of work at the crash must stay up
# about 32 min. 40 leaves 8 min of slack; a node that runs out of work earlier than
# 8 min before the crash needs crash time + 32 min instead (docs/READINESS.md).
GRACE_NEEDED = 40
CAP_RULE = 30.0       # the project's per-node budget rule, in dollars
# Cut-offs, not estimates: start.sh's own waits (lib.sh: running 300 s, ssh 600 s,
# service 900 s) come first; then this long for the self-test and the job-list report,
# the same as start.sh's wait for the service.
POST_WAIT = 900
DEFAULT_BUDGET = 1.0  # dollars per node; see main() for why

# Run as root on the node (python3 -), read-only. Prints one JSON line. Addresses are
# reported only as set or not, so nothing private reaches this side.
STATUS_PY = r'''
import glob, json, os, subprocess, time
KEYS = ('PISOT_JOBS', 'PISOT_HOLD', 'PISOT_IDLE_GRACE_MIN', 'PISOT_BUDGET_USD',
        'PISOT_COST_LEDGER', 'PISOT_POST')
ADDR = ('PISOT_JOBS', 'PISOT_COST_LEDGER')
DATA = '/var/lib/pisot/data'
out = {}
env = {}
try:
    for line in open('/etc/pisot/node.env'):
        k, sep, v = line.strip().partition('=')
        if sep and k in KEYS:
            env[k] = v.strip().strip('"\'')
    out['env'] = {k: (bool(v) if k in ADDR else v) for k, v in env.items()}
except OSError as e:
    out['env'] = None
    out['env_error'] = type(e).__name__
try:
    out['service'] = subprocess.run(['systemctl', 'is-active', 'pisot-node'], capture_output=True,
                                    text=True, timeout=30).stdout.strip()
except Exception:
    out['service'] = '?'
post = {'kind': env.get('PISOT_POST') or 'default'}
try:
    lines = subprocess.run(['journalctl', '-u', 'pisot-node', '-b', '--no-pager', '-o', 'cat'],
                           capture_output=True, text=True, timeout=60).stdout.splitlines()
    lines = [l for l in lines if 'self-test' in l]
except Exception:
    lines = None
if lines:
    last = lines[-1]
    post['line'] = last[-200:]
    if 'passed in' in last:
        post['result'] = 'passed'
        try:
            post['seconds'] = int(last.split('passed in')[1].split()[0])
        except (IndexError, ValueError):
            pass
    elif 'FAILED' in last:
        post['result'] = 'failed'
    elif 'stopped' in last:
        post['result'] = 'stopped'
    else:
        post['result'] = 'running'
elif lines is not None:
    post['result'] = 'skipped' if post['kind'] in ('off', '0') else 'none'
else:
    post['result'] = 'unknown'
out['post'] = post
try:
    out['cum_usd'] = float(json.load(open(os.path.join(DATA, 'cost_state.json')))['cum_usd'])
except Exception:
    out['cum_usd'] = None
if env.get('PISOT_JOBS'):
    code = ("import os, sys; sys.path.insert(0, '/opt/pisot/src/cluster'); import jobs\n"
            "try:\n jobs.JobStore(os.environ['PISOT_JOBS']).nodes(); print('ok')\n"
            "except Exception as e:\n"
            " print('denied' if ('AccessDenied' in repr(e) or '403' in repr(e)) else 'error ' + type(e).__name__)")
    try:
        r = subprocess.run(['sudo', '-u', 'pisot', 'bash', '-c',
                            'set -a; . /etc/pisot/node.env; set +a; exec python3 -c "$0"', code],
                           capture_output=True, text=True, timeout=120)
        out['queue'] = (r.stdout.strip().splitlines() or ['error no output'])[-1][:60]
    except Exception as e:
        out['queue'] = 'error ' + type(e).__name__
else:
    out['queue'] = 'no PISOT_JOBS'
print(json.dumps(out))
'''


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def check_settings(node, status, reported, need_ledger=False):
    """Rows of (setting, value, status, needs, change, blocks) for one node.
    status: what STATUS_PY printed (None if it could not be read); reported: whether
    the node wrote a fresh report to the job list after this start."""
    env = (status or {}).get('env')
    env_file = '/etc/pisot/node.env'
    rows = []

    def row(name, value, ok, needs, change, blocks=True):
        st = 'could not read' if ok is None else ('ok' if ok else 'wrong')
        rows.append({'setting': name, 'value': value, 'status': st, 'needs': needs,
                     'change': '' if ok else change, 'blocks': blocks and ok is not True})

    def setting(key):
        return None if env is None else env.get(key)

    restart = f'then restart its service (or start it again); also in clusters/{node}.env'
    jobs = setting('PISOT_JOBS')
    row('PISOT_JOBS', '?' if env is None else ('set' if jobs else 'not set'),
        None if env is None else bool(jobs), 'set: the node takes jobs',
        f'add PISOT_JOBS=<the job list address> to {env_file} on {node}, {restart}')
    hold = setting('PISOT_HOLD')
    row('PISOT_HOLD', '?' if env is None else (hold or '0 (not set)'),
        None if env is None else (hold or '0') != '1', '0: not held',
        f'cluster/ops/release.sh {node} (sets PISOT_HOLD=0 and restarts the service)')
    g = setting('PISOT_IDLE_GRACE_MIN')
    gv = _num(g) if g else 30.0
    row('PISOT_IDLE_GRACE_MIN', '?' if env is None else (g or '30 (default)'),
        None if env is None else (gv is not None and gv >= GRACE_NEEDED),
        f'{GRACE_NEEDED} minutes or more',
        f'set PISOT_IDLE_GRACE_MIN={GRACE_NEEDED} in {env_file} on {node}, {restart}')
    b = setting('PISOT_BUDGET_USD')
    bv = _num(b)
    row('PISOT_BUDGET_USD', '?' if env is None else (b or 'not set (no cap)'),
        None if env is None else (bv is not None and 0 < bv <= CAP_RULE),
        f'a cap of at most ${CAP_RULE:.0f}',
        f'set PISOT_BUDGET_USD={CAP_RULE:.0f} in {env_file} on {node}, {restart}')
    led = setting('PISOT_COST_LEDGER')
    if env is not None and not need_ledger and not led:
        rows.append({'setting': 'PISOT_COST_LEDGER', 'value': 'not set', 'status': 'ok',
                     'needs': 'only for a speed-and-cost estimate (--estimate)', 'change': '',
                     'blocks': False})
    else:
        row('PISOT_COST_LEDGER', '?' if env is None else ('set' if led else 'not set'),
            None if env is None else bool(led), 'set, for a speed-and-cost estimate',
            f'add PISOT_COST_LEDGER=<the cost ledger address> to {env_file} on {node}, {restart} '
            '(docs/COST_LEDGER.md)')
    q = (status or {}).get('queue')
    if q is None:
        ok, value = None, '?'
    elif q == 'ok':
        ok, value = (True if reported else None), ('job list read; report written' if reported
                                                  else 'job list read; no report seen')
    elif q == 'denied':
        ok, value = False, 'access denied reading the job list'
    elif q == 'no PISOT_JOBS':
        ok, value = None, 'not checked: no PISOT_JOBS'
    else:
        ok, value = None, q
    row('queue permission', value, ok,
        'read the job list, write its report (claims in queue/test-runs/ cannot be checked read-only)',
        'give the node get, put, delete and list on queue/jobs/* and queue/test-runs/* '
        '(docs/JOBS.md, "Set up a node")')
    return rows


class Bringup(R.Ops):
    def __init__(self, a):
        self.a, self.dry = a, a.dry_run
        self.root = os.path.join(os.path.expanduser(a.runs_dir), a.run_id)
        self.plan = {'run_id': a.run_id, 'kind': 'bringup', 'budget': a.budget,
                     'estimate': a.estimate, 'nodes': {}, 'events': []}
        self._store = None
        self.started = []

    def failed(self, step, node, why):
        R.log(f'STEP FAILED: {step} {node}: {why}')
        self.plan.setdefault('failed_steps', []).append({'step': step, 'node': node, 'why': str(why)})
        if node in self.plan['nodes']:
            self.plan['nodes'][node]['failed'].append(f'{step}: {why}')
        self.save()

    # ---- 1. preflight ----
    def preflight(self):
        a, out = self.a, []
        for n in a.nodes:
            info = self.lib(n, 'echo "$PROVIDER|${AWS_INSTANCE_TYPE:-}${GCP_MACHINE_TYPE:-}'
                               '${OCI_SHAPE:+$OCI_SHAPE/${OCI_OCPUS:-?}}|${PISOT_HOURLY_USD:-}"')
            provider, _, rest = info.partition('|')
            machine, _, rate = rest.partition('|')
            self.plan['nodes'][n] = {'machine': machine or provider or '?', 'hourly_usd': _num(rate),
                                     'states': [], 'times': {}, 'post': {}, 'settings': [],
                                     'spend': {}, 'failed': []}
            if not provider:
                out.append(f'{n}: no cluster file clusters/{n}.env here')
            elif provider == 'local':
                out.append(f'{n}: this PC cannot take part: its node has no shared queue')
        if out:
            return out
        if self.dry:
            for n in a.nodes:
                self.lib(n, 'node_state')
            R.log('[dry-run] would check the job list: every node on no other job, and every node off')
            return out
        try:
            reports = self.store().nodes()
        except Exception as e:      # an unreadable list must stop the check, not look empty
            return [f'the job list cannot be read: {e!r}'[:300]]
        now = time.time()
        for n in a.nodes:
            r = reports.get(n)
            if r is not None and now - r.get('ts', 0) < 900 and r.get('job') is not None:
                out.append(f'{n}: is working on job {r["job"]}; wait for it, never stop it '
                           'without asking whoever started it')
                continue
            st = self.lib(n, 'node_state')
            if st != 'stopped':
                out.append(f'{n}: is {st or "in an unknown state"}, not off: it may be working for '
                           'another session; ask whoever started it, never stop it here')
        return out

    # ---- 3. and 4. ----
    def status(self, node):
        """What STATUS_PY prints on the node, or None."""
        cmd = 'node_ssh "echo {} | base64 -d | sudo python3 -" 2>/dev/null'
        if self.dry:
            R.log(f'[dry-run] {node}: ' + cmd.format('<STATUS_PY in bringup.py, base64>')
                  + '   (read-only: node.env, self-test lines, cost_state.json, job list read)')
            return None
        out = self.lib(node, cmd.format(base64.b64encode(STATUS_PY.encode()).decode()), timeout=300)
        try:
            return json.loads(out.splitlines()[-1])
        except (ValueError, IndexError):
            return None

    def report_since(self, node, since):
        """The node's job-list report if written after `since`, else None."""
        try:
            r = self.store().nodes().get(node)
        except Exception:
            return None
        return r if r and r.get('ts', 0) >= since else None

    def spent(self, node, first, t_on):
        """Spend since the first reading: the larger of modelled spend and time on x rate."""
        info = self.plan['nodes'][node]
        rate = info.get('hourly_usd') or 0.0
        by_time = (time.time() - t_on) / 3600 * rate
        cum = info['spend'].get('last')
        by_model = (cum - first) if (cum is not None and first is not None) else 0.0
        return max(by_time, by_model)

    def wait_up(self, node, t_on):
        """Wait for the self-test result and the job-list report. Returns the last status."""
        info, a = self.plan['nodes'][node], self.a
        deadline = time.time() + a.post_wait
        status, report = None, None
        while True:
            status = self.status(node) or status
            if status and status.get('cum_usd') is not None:
                info['spend'].setdefault('first', status['cum_usd'])
                info['spend']['last'] = status['cum_usd']
            report = report or self.report_since(node, t_on)
            post = (status or {}).get('post', {}).get('result')
            env = (status or {}).get('env') or {}
            # A held node, or one without PISOT_JOBS, never reports: do not wait for it.
            takes_jobs = bool(env.get('PISOT_JOBS')) and env.get('PISOT_HOLD', '0') != '1'
            if post == 'failed' or (post in ('passed', 'skipped', 'none')
                                    and (report or (status and not takes_jobs))):
                break
            if self.spent(node, info['spend'].get('first'), t_on) > a.budget:
                self.failed('budget', node, f'spent more than ${a.budget:.2f}; stopping it now')
                break
            if time.time() > deadline:
                self.failed('wait', node, f'no self-test result and job-list report within {a.post_wait} s '
                                          f'(self-test: {post or "unknown"}; report: {"yes" if report else "no"})')
                break
            time.sleep(a.poll)
        return status, report

    # ---- one node ----
    def bring_up(self, node):
        a, info = self.a, self.plan['nodes'][node]
        t_on = time.time()
        status = report = None
        try:
            rc = self.ops('start.sh', node, check=False)
            info['times']['start.sh'] = round(time.time() - t_on)
            self.started.append(node)
            if rc:
                self.failed('start', node, f'start.sh ended with status {rc}')
                return
            info['states'].append('on')
            if self.dry:
                R.log(f'[dry-run] {node}: would wait up to {a.post_wait} s for its self-test result and a '
                      f'fresh job-list report, stopping it at once past ${a.budget:.2f}')
                self.status(node)
                return
            t = time.time()
            status, report = self.wait_up(node, t_on)
            info['times']['self-test and report'] = round(time.time() - t)
            post = dict((status or {}).get('post') or {'result': 'unknown'})
            if post.get('result') == 'none' and report:
                post['result'] = 'skipped'      # the job loop reported, so no self-test ran this boot
            info['post'] = post
            if post.get('result') == 'passed':
                info['states'].append('self-test passed')
            elif post.get('result') == 'failed':
                self.failed('self-test', node, post.get('line', 'failed'))
            if report:
                info['states'].append('reported to the job list')
            if any(f.startswith('budget') for f in info['failed']):
                return                  # over budget: straight to the stop
            t = time.time()
            status = self.status(node) or status
            info['times']['settings read'] = round(time.time() - t)
            if status and status.get('cum_usd') is not None:
                info['spend'].setdefault('first', status['cum_usd'])
                info['spend']['last'] = status['cum_usd']
            if status is None:
                self.failed('settings', node, 'the node could not be read over ssh')
        except Exception as e:      # whatever happens, the node is stopped below
            self.failed('bring-up', node, repr(e)[:200])
        finally:
            info['settings'] = check_settings(node, status, bool(report), a.estimate)
            self.stop(node, t_on)

    # ---- 5. ----
    def stop(self, node, t_on):
        info = self.plan['nodes'][node]
        if self.dry:
            R.log(f'[dry-run] {node}: would read the job list first and leave it on if it took up a job')
        else:
            r = None
            try:
                r = self.store().nodes().get(node)
            except Exception:
                pass
            if r and r.get('ts', 0) >= t_on and r.get('job') is not None:
                info['states'].append(f'left on: it took up job {r["job"]}')
                self.failed('stop', node, f'it took up job {r["job"]} while on; left on, not stopped')
                return
        t = time.time()
        rc = self.ops('stop.sh', node, check=False)
        info['times']['stop.sh'] = round(time.time() - t)
        if self.dry:
            return
        st = self.lib(node, 'node_state')
        if rc == 0 and st == 'stopped':
            info['states'].append('off')
        else:
            self.failed('stop', node, f'stop.sh status {rc}; the node is {st or "in an unknown state"}')
        info['on_seconds'] = round(time.time() - t_on)
        rate = info.get('hourly_usd')
        info['cost_usd'] = {'by_time': round(info['on_seconds'] / 3600 * rate, 3) if rate else None,
                            'modelled': (round(info['spend']['last'] - info['spend']['first'], 3)
                                         if 'first' in info['spend'] else None)}

    # ---- 6. ----
    def verdict(self):
        why = []
        for n, info in self.plan['nodes'].items():
            for f in info['failed']:
                why.append(f'{n}: {f}')
            for r in info['settings']:
                if r['blocks']:
                    why.append(f'{n}: {r["setting"]} is {r["status"]} ({r["value"]}); needs {r["needs"]}')
        self.plan['ready'] = not why
        self.plan['because'] = why or ['every node came up, passed its self-test, reported to the job '
                                       'list, has the settings a readiness run needs, and is off again']
        return not why

    def write_report(self):
        p, lines = self.plan, [f'# Bring-up check {self.plan["run_id"]}', '']
        lines += [f'**Ready for a readiness run: {"yes" if p["ready"] else "no"},** because:', '']
        lines += [f'* {w}' for w in p['because']] + ['']
        for n, info in p['nodes'].items():
            lines += [f'## {n}', '', f'* Machine: {info["machine"]}.',
                      f'* States reached: {", ".join(info["states"]) or "none"}.',
                      '* Times: ' + (', '.join(f'{k} {v} s' for k, v in info['times'].items()) or 'none') + '.',
                      f'* Self-test: {info["post"].get("result", "not reached")}'
                      + (f', {info["post"]["seconds"]} s' if 'seconds' in info['post'] else '') + '.']
            sp, cost = info['spend'], info.get('cost_usd') or {}
            lines.append(f'* Modelled spend (cost_state.json): {sp.get("first", "?")} at the first reading, '
                         f'{sp.get("last", "?")} at the last.')
            lines.append(f'* Cost of this check: ${cost.get("by_time")} by time on at the hourly rate, '
                         f'${cost.get("modelled")} modelled; AWS bills have run 1.51 times the model.')
            lines += ['', '| Setting | Value | Status | Needs | Change needed |', '|---|---|---|---|---|']
            lines += [f'| {r["setting"]} | {r["value"]} | {r["status"]} | {r["needs"]} | {r["change"] or "-"} |'
                      for r in info['settings']]
            lines.append('')
        return '\n'.join(lines)

    def run(self):
        a = self.a
        R.log(f'bring-up check {a.run_id} on {", ".join(a.nodes)}; budget ${a.budget:.2f} per node')
        refused = self.preflight()
        if refused:
            for r in refused:
                R.log(f'REFUSED: {r}')
            R.log('nothing was started')
            return 1
        for n in a.nodes:
            self.bring_up(n)
        ok = self.verdict()
        text = self.write_report()
        if self.dry:
            R.log('[dry-run] would write plan.json and report.md to ' + self.root)
            return 0
        self.save()
        with open(os.path.join(self.root, 'report.md'), 'w') as f:
            f.write(text + '\n')
        print(text)
        R.log(f'report: {os.path.join(self.root, "report.md")}')
        return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument('--bringup', action='store_true', help=argparse.SUPPRESS)
    ap.add_argument('--nodes', required=True, help='one or more cluster names')
    ap.add_argument('--run-id', default=time.strftime('bringup-%Y%m%dT%H%M%SZ', time.gmtime()),
                    help='folder name under --runs-dir (no job is made)')
    ap.add_argument('--jobs', help='address of the job list (default as job.py)')
    # Worst case with every cut-off reached: start.sh 300+600+900 s, POST_WAIT 900 s,
    # stop.sh 210+300 s, about 54 min; at the dearest rate in the roster ($0.65/h) that is
    # $0.58 modelled, $0.88 at the 1.51 AWS bill factor. $1 lets that finish.
    ap.add_argument('--budget', type=float, default=DEFAULT_BUDGET,
                    help=f'dollars each node may spend on this check (default {DEFAULT_BUDGET:.2f})')
    ap.add_argument('--estimate', action='store_true',
                    help='the readiness run will also give a speed-and-cost estimate: needs the cost ledger')
    ap.add_argument('--post-wait', type=int, default=POST_WAIT,
                    help=f'seconds to wait for the self-test and the job-list report after start.sh (default {POST_WAIT})')
    ap.add_argument('--poll', type=float, default=30)
    ap.add_argument('--runs-dir', default=os.environ.get('TEST_RUNS_DIR', '~/pisot-test-runs'))
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args(argv)
    a.nodes = [n for n in a.nodes.split(',') if n]
    if not a.nodes or len(set(a.nodes)) != len(a.nodes):
        ap.error('--nodes: one or more different cluster names')
    if a.budget <= 0:
        ap.error('--budget: more than 0')
    return Bringup(a).run()


if __name__ == '__main__':
    sys.exit(main())
