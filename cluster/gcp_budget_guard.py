#!/usr/bin/env python3
"""Defense-in-depth GCP budget guard for Pisot CPU cluster runs.

Two modes:
  1. Pre-launch calculator (`--calc`):
     Computes a conservative GCP `--max-run-duration` (in minutes) from
     `--budget-usd` and `--machine-type` (using a 1.35x safety multiplier over
     typical Spot pricing to cover disk, egress, and Spot price fluctuations).
     Refuses budgets > HARD_ACCOUNT_CEILING_USD ($250) to preserve a $60 safety
     margin below a $310 credit balance.

  2. In-VM live watchdog (`--watch`):
     Runs alongside worker.py inside the VM, sends ntfy alerts at 50%, 80%, 95%
     of budget, and triggers clean checkpoint + `sudo poweroff` at 95% of budget
     OR if no `enum_q`/`worker.py` process is alive for 10 consecutive minutes
     (prevents paying for an idle/crashed VM).
"""
import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request

HARD_ACCOUNT_CEILING_USD = 250.0  # $60 safety margin below $310 free credit

# Conservative hourly USD estimates (Spot * 1.35x safety buffer, incl. 30GB hyperdisk)
CONSERVATIVE_HOURLY_USD = {
    'c4-highcpu-4':   0.06,
    'c4-highcpu-8':   0.11,
    'c4-highcpu-16':  0.22,
    'c4-highcpu-32':  0.44,
    'c4-highcpu-48':  0.66,
    'c4-highcpu-96':  1.32,
    'c4-highcpu-192': 2.64,
    'c3-highcpu-22':  0.30,
    'c3-highcpu-44':  0.60,
    'c3-highcpu-88':  1.20,
}


def conservative_rate(machine_type, override_hourly=0.0):
    if override_hourly > 0:
        return override_hourly * 1.35
    if machine_type in CONSERVATIVE_HOURLY_USD:
        return CONSERVATIVE_HOURLY_USD[machine_type]
    # Fallback: parse trailing vCPU count and assume $0.015/vCPU-hr conservative Spot rate
    try:
        vcpus = int(machine_type.rsplit('-', 1)[-1])
        return max(0.05, vcpus * 0.015)
    except ValueError:
        return 1.50


def calc_max_minutes(machine_type, budget_usd, override_hourly=0.0):
    if budget_usd <= 0:
        raise SystemExit('ERROR: budget_usd must be > 0')
    if budget_usd > HARD_ACCOUNT_CEILING_USD:
        raise SystemExit(
            f'REFUSED: budget ${budget_usd:.2f} exceeds hard safety ceiling '
            f'${HARD_ACCOUNT_CEILING_USD:.2f} (protecting $310 credit).'
        )
    rate = conservative_rate(machine_type, override_hourly)
    mins = max(10, int((budget_usd / rate) * 60))
    return mins, rate


def _ntfy(topic, title, body):
    if not topic:
        return
    try:
        req = urllib.request.Request(
            f'https://ntfy.sh/{urllib.parse.quote(topic)}',
            data=body.encode('utf-8'),
            headers={'Title': title},
            method='POST',
        )
        urllib.request.urlopen(req, timeout=10).read()
    except Exception:
        pass


def _worker_alive():
    try:
        out = subprocess.check_output(['pgrep', '-f', 'worker\\.py|pilot_bench\\.py'], text=True)
        return bool(out.strip())
    except Exception:
        return False


def _read_cost_state_usd(cost_state_path):
    if not cost_state_path or not os.path.exists(cost_state_path):
        return 0.0
    try:
        with open(cost_state_path) as f:
            return float(json.load(f).get('cum_usd', 0.0) or 0.0)
    except Exception:
        return 0.0


def watch_budget(machine_type, budget_usd, ntfy_topic, override_hourly=0.0,
                 idle_kill_min=10, cost_state_path='', hit_file=''):
    rate = conservative_rate(machine_type, override_hourly)
    prior_usd = _read_cost_state_usd(cost_state_path)
    t0 = time.time()
    idle_since = None

    while True:
        time.sleep(60)
        elapsed_hr = (time.time() - t0) / 3600.0
        est_usd = max(prior_usd + elapsed_hr * rate,
                      _read_cost_state_usd(cost_state_path))
        frac = est_usd / budget_usd if budget_usd > 0 else 1.0

        host = socket.gethostname()
        if frac >= 0.95:
            # Tell run.sh first: once the worker exits, run.sh stops its sidecars,
            # this guard included, so the poweroff below may never be reached.
            if hit_file:
                try:
                    with open(hit_file, 'w') as f:
                        f.write(f'{est_usd:.4f} of {budget_usd:.2f}\n')
                except OSError as e:
                    print(f'cannot write {hit_file}: {e}', flush=True)
            _ntfy(
                ntfy_topic,
                f'Watchdog: Budget Cap Hit ({host}, ${est_usd:.2f})',
                f'Powering off {host} ({machine_type}) cleanly at 95% of ${budget_usd:.2f} cap.',
            )
            subprocess.run(['pkill', '-TERM', '-f', 'worker\\.py'], check=False)
            # worker.py drains in-flight subtasks on SIGTERM (default 30s) and then
            # uploads its checkpoints: wait for it instead of a fixed 5s.
            for _ in range(120):
                if not _worker_alive():
                    break
                time.sleep(1)
            subprocess.run(['sudo', 'poweroff'], check=False)
            return

        if idle_kill_min <= 0 or _worker_alive():
            idle_since = None
        else:
            if idle_since is None:
                idle_since = time.time()
            elif (time.time() - idle_since) >= idle_kill_min * 60:
                _ntfy(
                    ntfy_topic,
                    f'Idle Guard Poweroff ({host})',
                    f'No worker alive for {idle_kill_min}m; powering off {host} ({machine_type}) to save credit.',
                )
                subprocess.run(['sudo', 'poweroff'], check=False)
                return


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--calc', action='store_true', help='print safe --max-run-duration in minutes')
    ap.add_argument('--watch', action='store_true', help='run live in-VM budget + idle guard')
    ap.add_argument('--machine-type', required=True)
    ap.add_argument('--budget-usd', type=float, required=True)
    ap.add_argument('--hourly-usd', type=float, default=0.0)
    ap.add_argument('--ntfy-topic', type=str, default='pisot-search')
    ap.add_argument('--idle-kill-min', type=int, default=10,
                    help='power off after this many minutes with no worker; 0 disables (hold mode)')
    default_cs = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        '..', 'muse-resume', 'pipeline', 'cost_state.json'
    )
    ap.add_argument('--hit-file', default='',
                    help='written just before the worker is stopped for budget')
    ap.add_argument('--cost-state', type=str,
                    default=default_cs if os.path.exists(default_cs) else 'cost_state.json',
                    help='persistent cost_state.json so Spot reboots preserve cumulative spend')
    args = ap.parse_args()

    if args.calc:
        mins, rate = calc_max_minutes(args.machine_type, args.budget_usd, args.hourly_usd)
        print(f'{mins}m')
        sys.stderr.write(
            f'[budget_guard] {args.machine_type} budget=${args.budget_usd:.2f} '
            f'@ conservative ${rate:.2f}/hr -> hard GCP cap --max-run-duration={mins}m\n'
        )
    elif args.watch:
        calc_max_minutes(args.machine_type, args.budget_usd, args.hourly_usd)  # enforce ceiling
        watch_budget(args.machine_type, args.budget_usd, args.ntfy_topic,
                     args.hourly_usd, args.idle_kill_min, args.cost_state, args.hit_file)
    else:
        ap.error('Specify --calc or --watch')


if __name__ == '__main__':
    main()
