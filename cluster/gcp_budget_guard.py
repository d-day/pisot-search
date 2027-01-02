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
     Runs alongside worker.py inside the VM. Sends one ntfy warning when the
     estimated spend passes 50% and 80% of the budget (once per budget value,
     remembered in --alert-state across restarts), and at 95% stops the worker
     cleanly and runs `sudo poweroff`. Writes its estimate to --est-file every
     minute so run.sh's grace period can end before the cap. Also powers off
     after --idle-kill-min minutes with no worker, unless --stay-file exists:
     a backstop for when run.sh itself fails to power off an idle node.
"""
import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                '..', 'muse-resume', 'pipeline'))
import pisot_ntfy  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import live_settings  # noqa: E402

BUDGET_WARN_LEVELS = (0.50, 0.80)
CAP_FRACTION = 0.95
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
    # Always Free shapes (no runtime cap from estimated rate)
    'VM.Standard.E2.1.Micro': 0.0,
}


PRICE_MARGIN = 1.35


def conservative_rate(machine_type, override_hourly=0.0):
    if override_hourly > 0:
        return override_hourly * PRICE_MARGIN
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
    if rate <= 0:
        return 0, 0.0
    mins = max(10, int((budget_usd / rate) * 60))
    return mins, rate


def _cloud_stop():
    """Before a poweroff: end the cloud's billing where the cloud needs a stop of its own (cloud_stop.py;
    a no-op elsewhere and with PISOT_CLOUD_STOP=0). Never raises, never waits more than 40 s."""
    if os.environ.get('PISOT_CLOUD_STOP', '1') != '1':
        return
    try:
        subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'node', 'cloud_stop.py')],
                       timeout=40, check=False)
    except Exception as e:
        print(f'cloud_stop failed: {e}', flush=True)


def _ntfy(topic, notice):
    """Send a pisot_ntfy notice (wording lives there). An empty topic sends nothing."""
    pisot_ntfy.send_notice(notice, to=topic or '')


def warnings_due(frac, budget_usd, sent):
    """Warning levels reached and not yet sent for this budget value."""
    done = set(sent.get(f'{budget_usd:.2f}', ()))
    return [lv for lv in BUDGET_WARN_LEVELS if frac >= lv and lv not in done]


def _load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write_json(path, obj):
    if not path:
        return
    try:
        tmp = f'{path}.tmp'
        with open(tmp, 'w') as f:
            json.dump(obj, f)
        os.replace(tmp, path)
    except OSError as e:
        print(f'cannot write {path}: {e}', flush=True)


# What run.sh starts as the worker: a search, a checker run (check_run.py or
# certcheck_run.py), or a program job (program_job.py). A node
# running any of these is busy, and at the cap each is told to stop before the poweroff.
WORKER_PATTERN = r'(worker|check_run|program_job)\.py'


def _worker_alive():
    try:
        out = subprocess.check_output(['pgrep', '-f', WORKER_PATTERN], text=True)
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


def _signal_main_workers():
    """Send SIGTERM only to top-level worker processes, not forked pool children."""
    if not os.path.isdir('/proc'):
        subprocess.run(['pkill', '-TERM', '-f', WORKER_PATTERN], check=False)
        return
    pat = re.compile(WORKER_PATTERN)
    matched = {}
    for entry in os.listdir('/proc'):
        if not entry.isdigit():
            continue
        pid = int(entry)
        try:
            with open(f'/proc/{pid}/cmdline', 'rb') as f:
                cmd = f.read().replace(b'\x00', b' ').decode('utf-8', 'replace')
            if not pat.search(cmd):
                continue
            ppid = 0
            with open(f'/proc/{pid}/stat', 'r', encoding='utf-8', errors='replace') as f:
                stat_txt = f.read()
            rp = stat_txt.rfind(')')
            if rp != -1:
                parts = stat_txt[rp + 2:].split()
                if len(parts) > 1:
                    ppid = int(parts[1])
            matched[pid] = ppid
        except (OSError, ValueError):
            continue
    roots = [pid for pid, ppid in matched.items() if ppid not in matched]
    if not roots:
        subprocess.run(['pkill', '-TERM', '-f', WORKER_PATTERN], check=False)
        return
    for pid in roots:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


def budget_in_use(node_budget_usd):
    """(dollars, source): the live PISOT_BUDGET_USD if one applies on this node (docs/LIVE_SETTINGS.md),
    else the node's own cap. A value over HARD_ACCOUNT_CEILING_USD is never used."""
    st = live_settings.read_local()
    live = live_settings.get(live_settings.BUDGET)
    if live is not None and 0 < float(live) <= HARD_ACCOUNT_CEILING_USD:
        return float(live), f'live setting ({((st or {}).get("source") or {}).get(live_settings.BUDGET, "?")})'
    return node_budget_usd, 'node.env'


def watch_budget(machine_type, budget_usd, ntfy_topic, override_hourly=0.0,
                 idle_kill_min=10, cost_state_path='', hit_file='',
                 alert_state='', est_file='', stay_file=''):
    rate = conservative_rate(machine_type, override_hourly)
    prior_usd = _read_cost_state_usd(cost_state_path)
    node_budget_usd = budget_usd
    cap_usd = CAP_FRACTION * budget_usd
    t0 = time.monotonic()
    idle_since = None
    sent = _load_json(alert_state, {}) if alert_state else {}

    def refresh_budget():
        nonlocal budget_usd, cap_usd
        new, source = budget_in_use(node_budget_usd)
        if new != budget_usd:
            print(f'budget cap changed: ${budget_usd:.2f} -> ${new:.2f} ({source})', flush=True)
            budget_usd = new
        cap_usd = CAP_FRACTION * budget_usd

    def write_est(est_usd):
        _write_json(est_file, {'ts': time.time(), 'est_usd': round(est_usd, 4),
                               'rate_usd_h': rate, 'budget_usd': budget_usd,
                               'cap_usd': round(cap_usd, 4)})

    refresh_budget()
    write_est(prior_usd)
    while True:
        time.sleep(60)
        refresh_budget()
        elapsed_hr = max(0.0, (time.monotonic() - t0) / 3600.0)
        est_usd = max(prior_usd + elapsed_hr * rate,
                      _read_cost_state_usd(cost_state_path))
        frac = est_usd / budget_usd if budget_usd > 0 else 1.0
        write_est(est_usd)

        if frac >= CAP_FRACTION:
            # Tell run.sh first: once the worker exits, run.sh stops its sidecars,
            # this guard included, so the poweroff below may never be reached.
            if hit_file:
                try:
                    with open(hit_file, 'w') as f:
                        f.write(f'{est_usd:.4f} of {budget_usd:.2f}\n')
                except OSError as e:
                    print(f'cannot write {hit_file}: {e}', flush=True)
            _ntfy(ntfy_topic, pisot_ntfy.budget_cap(est_usd, cap_usd, budget_usd))
            _signal_main_workers()
            # The worker drains on SIGTERM (default 30s) and then uploads what it has
            # (checkpoints, or a program job's output): wait for it instead of a fixed 5s.
            for _ in range(300):
                if not _worker_alive():
                    break
                time.sleep(1)
            _cloud_stop()
            r = subprocess.run(['sudo', 'poweroff'], check=False)
            if r is None or r.returncode == 0:
                return
            print(f'stop command failed (rc={r.returncode}); keeping guard alive to retry', flush=True)
            continue

        due = warnings_due(frac, budget_usd, sent)
        if due:
            _ntfy(ntfy_topic, pisot_ntfy.budget_warning(max(due), est_usd, cap_usd, budget_usd, rate))
            sent.setdefault(f'{budget_usd:.2f}', []).extend(due)
            _write_json(alert_state, sent)

        staying = bool(stay_file) and os.path.exists(stay_file)
        if idle_kill_min <= 0 or staying or _worker_alive():
            idle_since = None
        else:
            if idle_since is None:
                idle_since = time.monotonic()
            elif (time.monotonic() - idle_since) >= idle_kill_min * 60:
                _ntfy(ntfy_topic, pisot_ntfy.idle_backstop(idle_kill_min))
                _cloud_stop()
                r = subprocess.run(['sudo', 'poweroff'], check=False)
                if r is None or r.returncode == 0:
                    return
                print(f'stop command failed (rc={r.returncode}); keeping guard alive to retry', flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--calc', action='store_true', help='print safe --max-run-duration in minutes')
    ap.add_argument('--watch', action='store_true', help='run live in-VM budget + idle guard')
    ap.add_argument('--machine-type', required=True)
    ap.add_argument('--budget-usd', type=float, required=True)
    ap.add_argument('--hourly-usd', type=float, default=0.0)
    ap.add_argument('--ntfy-topic', type=str, default=os.environ.get('PISOT_NTFY_TOPIC', ''),
                    help='ntfy topic; empty sends nothing (no default topic)')
    ap.add_argument('--idle-kill-min', type=int, default=10,
                    help='power off after this many minutes with no worker; 0 disables (hold mode)')
    ap.add_argument('--alert-state', default='',
                    help='remembers which budget warnings were sent, across restarts')
    ap.add_argument('--est-file', default='',
                    help='spend estimate rewritten every minute (read by wind_down.py)')
    ap.add_argument('--stay-file', default='',
                    help='while this file exists the idle poweroff is suspended')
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
        if rate <= 0:
            sys.stderr.write(
                f'[budget_guard] {args.machine_type} is $0.00/hr -> no runtime cap\n'
            )
        else:
            sys.stderr.write(
                f'[budget_guard] {args.machine_type} budget=${args.budget_usd:.2f} '
                f'@ conservative ${rate:.2f}/hr -> hard GCP cap --max-run-duration={mins}m\n'
            )
    elif args.watch:
        calc_max_minutes(args.machine_type, args.budget_usd, args.hourly_usd)  # enforce ceiling
        watch_budget(args.machine_type, args.budget_usd, args.ntfy_topic,
                     args.hourly_usd, args.idle_kill_min, args.cost_state, args.hit_file,
                     args.alert_state, args.est_file, args.stay_file)
    else:
        ap.error('Specify --calc or --watch')


if __name__ == '__main__':
    main()
