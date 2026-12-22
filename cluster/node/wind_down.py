#!/usr/bin/env python3
"""Grace period before a node that has run out of work powers itself off.

run.sh calls this when the worker has nothing left to do: the job finished, or
every remaining cell is leased by another node. It sends one notice that says
when the node will power off and what the wait costs, then waits.

Exit codes:
  0  the grace period ran out; run.sh powers the node off
  3  the budget guard hit its cap meanwhile (the guard powers the node off)

While --stay-file exists the countdown is paused. Removing the file starts a
fresh countdown with a new notice. The budget guard keeps running throughout,
so its 95% cap still applies; the countdown is shortened to end at that cap.
"""
import argparse
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'muse-resume', 'pipeline'))
import pisot_ntfy  # noqa: E402

EXIT_GRACE_OVER = 0
EXIT_BUDGET_CAP = 3
EST_MAX_AGE_SEC = 300   # the guard rewrites its estimate every minute
POLL_SEC = 15


def read_json(path):
    if not path:
        return None
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def minutes_to_cap(est, now):
    """Minutes until the budget guard's cap, from its estimate file. None if
    there is no guard, its file is stale, or the file is unreadable."""
    if not isinstance(est, dict):
        return None
    try:
        if now - float(est['ts']) > EST_MAX_AGE_SEC:
            return None
        rate = float(est['rate_usd_h'])
        left = float(est['cap_usd']) - float(est['est_usd'])
    except (KeyError, TypeError, ValueError):
        return None
    if rate <= 0:
        return None
    return max(0.0, left / rate * 60.0)


def plan(grace_min, hourly_usd, est, now):
    """(minutes to wait, cost of that wait in USD or None, shortened by the cap?)"""
    mins = float(grace_min)
    cap = minutes_to_cap(est, now)
    capped = cap is not None and cap < mins
    if capped:
        mins = math.floor(cap)
    cost = mins / 60.0 * hourly_usd if hourly_usd > 0 else None
    return int(mins), cost, capped


def countdown_notice(a, headline, mins, cost, capped, spent, now):
    off = 'off now' if mins <= 0 else f'off in {mins}m'
    title = f'{headline}, {off}' if headline else off
    lines = [a.detail] if (headline and a.detail) else []
    lines.append('Off at ' + time.strftime('%H:%M UTC', time.gmtime(now + mins * 60)))
    if cost is None:
        lines.append(f'{mins}m buffer: cost unknown')
    else:
        lines += [f'{mins}m buffer ~ ${cost:.2f}', f'(at ${a.hourly_usd:.2f}/h)']
    if capped:
        lines.append('Cut short by budget cap')
    if spent is not None:
        lines.append(f'Spent ~ ${spent:.2f}' + (f' of ${a.budget_usd:.2f}' if a.budget_usd > 0 else ''))
    lines += ['Keep it up:', f'touch {a.stay_file}', 'Off now: sudo poweroff']
    return title, '\n'.join(lines)


def stay_notice(a, headline):
    title = f'{headline}, staying up' if headline else 'staying up'
    lines = [a.detail] if (headline and a.detail) else []
    lines += ['stay_up file found', 'Up until you remove it;',
              f'then off after {a.grace_min}m']
    if a.budget_usd > 0:
        lines.append(f'Cap: 95% of ${a.budget_usd:.2f}')
    else:
        lines.append('No budget cap here:')
        lines.append('power off by hand')
    return title, '\n'.join(lines)


def run(a, now=time.time, sleep=time.sleep, notify=pisot_ntfy.send, log=print):
    headline = a.headline   # only the first notice repeats the reason
    hit = lambda: os.path.exists(a.hit_file) if a.hit_file else False
    staying = lambda: os.path.exists(a.stay_file)
    while True:
        if hit():
            return EXIT_BUDGET_CAP
        if staying():
            log('stay file present: countdown paused')
            title, body = stay_notice(a, headline)
            first = headline is not None   # the first notice carries the reason's priority
            notify(title, body, priority=a.priority if first else 'low',
                   tags=a.tags if first else 'pause_button')
            headline = None
            while staying():
                if hit():
                    return EXIT_BUDGET_CAP
                sleep(POLL_SEC)
            log('stay file removed: new countdown')
            continue
        t = now()
        mins, cost, capped = plan(a.grace_min, a.hourly_usd, read_json(a.budget_est), t)
        spent = (read_json(a.cost_state) or {}).get('cum_usd')
        title, body = countdown_notice(a, headline, mins, cost,
                                       capped, float(spent) if spent is not None else None, t)
        log(f'{title} | ' + body.replace('\n', ' | '))
        first = headline is not None
        notify(title, body, priority=a.priority if first else 'default',
               tags=a.tags if first else 'hourglass')
        headline = None
        deadline = t + mins * 60
        while now() < deadline:
            if hit():
                return EXIT_BUDGET_CAP
            if staying():
                break
            sleep(min(POLL_SEC, max(0.0, deadline - now())))
        else:
            return EXIT_GRACE_OVER


def parse(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--headline', default='out of work', help='why: "job done", "idle", ...')
    ap.add_argument('--detail', default='', help='one short line for the first notice')
    ap.add_argument('--priority', default='default', help='ntfy priority of the first notice')
    ap.add_argument('--tags', default='hourglass', help='ntfy tags of the first notice')
    ap.add_argument('--grace-min', type=int, default=30)
    ap.add_argument('--hourly-usd', type=float, default=0.0)
    ap.add_argument('--budget-usd', type=float, default=0.0)
    ap.add_argument('--budget-est', default='', help="budget guard's estimate file")
    ap.add_argument('--cost-state', default='', help='cost_state.json (spend so far)')
    ap.add_argument('--stay-file', required=True)
    ap.add_argument('--hit-file', default='')
    return ap.parse_args(argv)


if __name__ == '__main__':
    sys.exit(run(parse()))
