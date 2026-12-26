#!/usr/bin/env python3
"""Keep-alive for the free Oracle micro: measure its CPU and, only if it is short, queue a verification job.

Oracle may stop an Always Free machine whose CPU stays under 20% at the 95th percentile for 7 days.
That rule is read from docs/fleet.json (oracle.free_allowance.idle_rule), not written in here.
At the 95th percentile, 20% or more in more than 5% of the minutes is enough; this asks for twice that.
How much CPU the orchestrator alone gives has not been measured; the watchdog's CPU minute log
(docs/ORCHESTRATOR.md) records it, and this queues nothing while enough minutes are at or over the line.

    python3 cluster/orchestrator/keepalive.py measure          # read-only: the numbers
    python3 cluster/orchestrator/keepalive.py plan             # measure, say what it would queue; queues nothing
    python3 cluster/orchestrator/keepalive.py run --submit     # measure, and queue the job if one is needed

The job is a checker run on known survivors (docs/TEST_RUNS.md, "Try the checker on known survivors"): a
verification test that counts toward nothing, sent through the normal jobs queue (cluster/ops/job.py) to one
node at the lowest priority. Without --submit nothing is ever queued.

Settings (environment, or KEY=value lines in ~/.config/pisot/orchestrator.env):
  KEEPALIVE_HOURS       how far back to look (default 24)
  KEEPALIVE_MARGIN      times the share of minutes the rule needs (default 2)
  KEEPALIVE_NODE        the node that takes the job (default oci-free-micro)
  KEEPALIVE_PER_CELL    survivors per cell in the checker run; sets how long it runs (default 1)
  KEEPALIVE_MIN_GAP_H   hours between two jobs (default 6)
  KEEPALIVE_SURVIVORS   the survivors file, a path in the repository
  KEEPALIVE_INSTANCE_ID, KEEPALIVE_COMPARTMENT_ID   this machine's ids (default: asked from Oracle's metadata service)

Needs on the machine it runs on: the `oci` command, a policy that lets it read metrics (the message names it),
and, for --submit, access to the jobs queue. Exit codes: 0 done, 2 bad setting, 3 not allowed to read the
metrics, 4 the job could not be queued, 5 too little data to decide.
"""
import argparse
import json
import math
import os
import shlex
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import watchdog  # noqa: E402  (its settings reader, so both read the same file)

FLEET = os.path.join(REPO, 'docs', 'fleet.json')
MIN_COVERAGE = 0.5            # fewer minutes than this share of the window: no decision
IMDS = 'http://169.254.169.254/opc/v2/instance/'
EXIT_SETTING, EXIT_DENIED, EXIT_QUEUE, EXIT_DATA = 2, 3, 4, 5


class Failure(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def log(msg):
    print(f"[{time.strftime('%H:%M:%SZ', time.gmtime())}] keepalive: {msg}", flush=True)


def setting(conf, name, default):
    return os.environ.get(name) or conf.get(name) or default


def load_rule(path=FLEET):
    """The idle rule from the fleet list: {cpu_pct, percentile, days}."""
    try:
        with open(path, encoding='utf-8') as f:
            rule = json.load(f)['oracle']['free_allowance']['idle_rule']
        out = {k: float(rule[k]) for k in ('cpu_pct', 'percentile', 'days')}
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise Failure(EXIT_SETTING, f'no usable idle rule in {os.path.relpath(path, REPO)} '
                      f'(oracle.free_allowance.idle_rule): {exc}')
    if not (0 < out['cpu_pct'] < 100 and 0 < out['percentile'] < 100 and out['days'] > 0):
        raise Failure(EXIT_SETTING, f'the idle rule makes no sense: {out}')
    return out


def own_ids(conf):
    """(instance id, compartment id): from settings, else from Oracle's metadata service."""
    iid, comp = setting(conf, 'KEEPALIVE_INSTANCE_ID', ''), setting(conf, 'KEEPALIVE_COMPARTMENT_ID', '')
    if iid and comp:
        return iid, comp
    try:
        req = urllib.request.Request(IMDS, headers={'Authorization': 'Bearer Oracle'})
        with urllib.request.urlopen(req, timeout=5) as r:
            meta = json.load(r)
        return meta['id'], meta['compartmentId']
    except Exception as exc:
        raise Failure(EXIT_SETTING, 'cannot learn this machine\'s ids (run it on the micro, or set '
                      f'KEEPALIVE_INSTANCE_ID and KEEPALIVE_COMPARTMENT_ID): {exc}')


def read_cpu(conf, hours):
    """CPU utilisation, one mean per minute over the window, from Oracle Monitoring."""
    iid, comp = own_ids(conf)
    end = time.time()
    fmt = lambda t: time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(t))  # noqa: E731
    cmd = [setting(conf, 'KEEPALIVE_OCI', 'oci'), 'monitoring', 'metric-data', 'summarize-metrics-data',
           '--compartment-id', comp, '--namespace', 'oci_computeagent',
           '--query-text', f'CpuUtilization[1m]{{resourceId = "{iid}"}}.mean()',
           '--start-time', fmt(end - hours * 3600), '--end-time', fmt(end), '--output', 'json']
    if conf.get('OCI_AUTH'):
        cmd += ['--auth', conf['OCI_AUTH']]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Failure(EXIT_SETTING, f'the oci command did not run: {exc}')
    if r.returncode:
        err = (r.stderr or '').strip()
        if any(w in err for w in ('NotAuthorized', '"status": 404', '"status": 403')):
            raise Failure(EXIT_DENIED, 'Oracle will not let this machine read its metrics. Add the policy '
                          '"Allow dynamic-group <the orchestrator group> to read metrics in compartment <the node compartment>" '
                          f'(needs your approval). Oracle said: {err.splitlines()[-1][:160] if err else "?"}')
        raise Failure(EXIT_SETTING, f'oci failed: {err.splitlines()[-1][:200] if err else r.returncode}')
    try:
        data = json.loads(r.stdout)['data']
        points = [float(p['value']) for p in (data[0]['aggregated-datapoints'] if data else [])]
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        raise Failure(EXIT_SETTING, f'could not read what oci printed: {exc}')
    return points


def percentile(values, p):
    """Nearest rank: the smallest value with at least p% of the values at or below it."""
    v = sorted(values)
    return v[max(0, math.ceil(p / 100.0 * len(v)) - 1)]


def judge(points, hours, rule, margin):
    """The numbers and the verdict. The p-th percentile reaches cpu_pct only if more than (100 - p)% of the
    minutes are at or over it: n - ceil(p/100 * n) + 1 of n minutes. need_share is that, times the margin, as a
    share of n; short is how many more such minutes would make it."""
    expected = int(hours * 60)
    n = len(points)
    out = {'hours': hours, 'minutes_seen': n, 'minutes_expected': expected,
           'coverage': round(n / expected, 3) if expected else 0.0, 'rule': rule, 'margin': margin}
    if not n or n < MIN_COVERAGE * expected:
        out.update(verdict='no_data', short_minutes=0)
        return out
    over = sum(1 for x in points if x >= rule['cpu_pct'])
    needed = math.ceil(margin * (n - math.ceil(rule['percentile'] / 100.0 * n) + 1))
    need_share = needed / n
    short = max(0, needed - over)
    out.update(median=round(percentile(points, 50), 2), pct=round(percentile(points, rule['percentile']), 2),
               minutes_over=over, share_over=round(over / n, 4), need_share=round(need_share, 4),
               short_minutes=short, verdict='short' if short else 'enough')
    return out


def job_command(conf, now=None):
    """The job.py start command, as a list. One job per call; the id carries the UTC date and time."""
    ops = os.environ.get('KEEPALIVE_JOB') or os.path.join(REPO, 'cluster', 'ops', 'job.py')
    job_id = 'keepalive-' + time.strftime('%Y%m%d-%H%M', time.gmtime(time.time() if now is None else now))
    survivors = setting(conf, 'KEEPALIVE_SURVIVORS', 'analysis/survivor_budgets/recert_results_2026-12-22.jsonl')
    return job_id, [sys.executable, ops, 'start', job_id, '--node', setting(conf, 'KEEPALIVE_NODE', 'oci-free-micro'),
                    '--survivors', survivors, '--per-cell', str(setting(conf, 'KEEPALIVE_PER_CELL', '1')),
                    '--workers', '1', '--kind', 'verification', '--by', 'keepalive', '--priority=-10',
                    '--what', 'Run the checker on a few known survivors so the free Oracle micro is not left idle.',
                    '--learn', 'Whether the micro keeps its CPU above the level Oracle needs, and how long a '
                               'small checker run takes on a machine of about 1/8 of a core.',
                    '--series', 'micro keep-alive']


def state_path(conf):
    return setting(conf, 'KEEPALIVE_STATE', os.path.expanduser('~/.cache/pisot/keepalive.json'))


def read_state(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write_state(path, state):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('mode', choices=['measure', 'plan', 'run'])
    ap.add_argument('--submit', action='store_true', help='run only: really queue the job when one is needed')
    ap.add_argument('--json', action='store_true', help='print the numbers as one JSON line')
    ap.add_argument('--hours', type=float, help='window to look at (default KEEPALIVE_HOURS or 24)')
    args = ap.parse_args(argv)
    conf = watchdog.load_conf(os.environ.get('PISOT_ORCH_ENV') or watchdog.CONF)
    try:
        rule = load_rule()
        hours = args.hours or float(setting(conf, 'KEEPALIVE_HOURS', 24))
        margin = float(setting(conf, 'KEEPALIVE_MARGIN', 2))
        res = judge(read_cpu(conf, hours), hours, rule, margin)
        sp = state_path(conf)
        state = read_state(sp)
        state['last_measure'] = dict(res, ts=int(time.time()))
        if args.json:
            print(json.dumps(res, sort_keys=True))
        else:
            log(f"{res['minutes_seen']} of {res['minutes_expected']} minutes read over {hours:g} h; "
                + (f"CPU median {res['median']}%, p{rule['percentile']:g} {res['pct']}%, "
                   f"{res['minutes_over']} minutes at or over {rule['cpu_pct']:g}% "
                   f"({res['share_over']:.1%}; the rule needs {res['need_share']:.1%} with margin {margin:g})"
                   if res['verdict'] != 'no_data' else 'not enough to decide'))
        if args.mode == 'measure':
            write_state(sp, state)
            return EXIT_DATA if res['verdict'] == 'no_data' else 0
        if res['verdict'] == 'no_data':
            log('too little data to decide (the machine was off, or Oracle has no metrics yet): nothing queued')
            state['last_decision'] = {'ts': int(time.time()), 'action': 'none', 'why': 'no_data'}
            write_state(sp, state)
            return EXIT_DATA
        if res['verdict'] == 'enough':
            log('CPU is high enough: nothing queued')
            state['last_decision'] = {'ts': int(time.time()), 'action': 'none', 'why': 'enough'}
            write_state(sp, state)
            return 0
        gap_h = float(setting(conf, 'KEEPALIVE_MIN_GAP_H', 6))
        last = state.get('last_submit', {}).get('ts', 0)
        if time.time() - last < gap_h * 3600:
            log(f"short by {res['short_minutes']} minutes, but a job was queued {(time.time() - last) / 3600:.1f} h ago "
                f"({state['last_submit'].get('job')}): waiting")
            state['last_decision'] = {'ts': int(time.time()), 'action': 'none', 'why': 'recent_job'}
            write_state(sp, state)
            return 0
        job_id, cmd = job_command(conf)
        log(f"short by {res['short_minutes']} minutes at or over {rule['cpu_pct']:g}%: "
            f"{'queueing' if args.mode == 'run' and args.submit else 'would queue'} {job_id}")
        log('command: ' + ' '.join(shlex.quote(c) for c in cmd))
        if args.mode == 'plan' or not args.submit:
            if args.mode == 'run':
                log('add --submit to queue it: nothing queued')
            state['last_decision'] = {'ts': int(time.time()), 'action': 'planned', 'job': job_id,
                                      'short_minutes': res['short_minutes']}
            write_state(sp, state)
            return 0
        r = subprocess.run(cmd, capture_output=True, text=True, cwd=REPO, timeout=300)
        tail = ((r.stdout or '') + (r.stderr or '')).strip().splitlines()[-3:]
        for line in tail:
            log('job.py: ' + line[:200])
        if r.returncode:
            state['last_decision'] = {'ts': int(time.time()), 'action': 'failed', 'job': job_id, 'rc': r.returncode}
            write_state(sp, state)
            raise Failure(EXIT_QUEUE, f'job.py start failed with exit {r.returncode}: nothing was queued')
        state['last_submit'] = {'ts': int(time.time()), 'job': job_id, 'short_minutes': res['short_minutes']}
        state['last_decision'] = {'ts': int(time.time()), 'action': 'queued', 'job': job_id}
        write_state(sp, state)
        return 0
    except Failure as exc:
        log(f'{exc}')
        return exc.code


if __name__ == '__main__':
    sys.exit(main())
