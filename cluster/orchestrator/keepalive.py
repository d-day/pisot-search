#!/usr/bin/env python3
"""Keep-alive check for the free Oracle micro: measure its CPU and say whether it is short. It queues nothing.

Oracle may stop an Always Free machine whose CPU stays under 20% at the 95th percentile for 7 days.
That rule is read from docs/fleet.json (oracle.free_allowance.idle_rule), not written in here.
At the 95th percentile, 20% or more in more than 5% of the minutes is enough; this asks for twice that.
The watchdog's CPU minute log (docs/ORCHESTRATOR.md) records the same numbers over days.

    python3 cluster/orchestrator/keepalive.py measure          # read-only: the numbers

The micro runs the orchestrator and takes no jobs (`takes_jobs` is false in docs/fleet.json), so a shortfall is
only reported here: nothing is queued, and `job.py start` refuses `--node oci-free-micro`.

Settings (environment, or KEY=value lines in ~/.config/pisot/orchestrator.env):
  KEEPALIVE_HOURS       how far back to look (default 24)
  KEEPALIVE_MARGIN      times the share of minutes the rule needs (default 2)
  KEEPALIVE_INSTANCE_ID, KEEPALIVE_COMPARTMENT_ID   this machine's ids (default: asked from Oracle's metadata service)

Needs on the machine it runs on: the `oci` command and a policy that lets it read metrics (the message names it).
Exit codes: 0 done, 2 bad setting, 3 not allowed to read the metrics, 5 too little data to decide.
"""
import argparse
import json
import math
import os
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
EXIT_SETTING, EXIT_DENIED, EXIT_DATA = 2, 3, 5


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
    ap.add_argument('mode', choices=['measure'])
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
        if res['verdict'] == 'short':
            log(f"short by {res['short_minutes']} minutes at or over {rule['cpu_pct']:g}%: "
                'nothing is queued, because this machine takes no jobs (docs/ORCHESTRATOR.md)')
        write_state(sp, state)
        return EXIT_DATA if res['verdict'] == 'no_data' else 0
    except Failure as exc:
        log(f'{exc}')
        return exc.code


if __name__ == '__main__':
    sys.exit(main())
