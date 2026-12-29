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
sys.path.insert(0, os.path.join(HERE, '..'))
import grace_state  # noqa: E402  (the countdown file the status feed, the job report and the dashboard read)
import pisot_ntfy  # noqa: E402

EXIT_GRACE_OVER = 0
EXIT_BUDGET_CAP = 3
EST_MAX_AGE_SEC = 300   # the guard rewrites its estimate every minute
POLL_SEC = 5            # short, so a stay_up file made late in a 45 s wait still counts


def read_json(path):
    if not path:
        return None
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def seconds_to_cap(est, now):
    """Seconds until the budget guard's cap, from its estimate file. None if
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
    return max(0.0, left / rate * 3600.0)


def plan(grace_sec, hourly_usd, est, now):
    """(seconds to wait, cost of that wait in USD or None, shortened by the cap?)
    A wait cut short by the cap is rounded down to whole minutes once it is a minute or more."""
    secs = float(grace_sec)
    cap = seconds_to_cap(est, now)
    capped = cap is not None and cap < secs
    if capped:
        secs = cap // 60 * 60 if cap >= 60 else math.floor(cap)
    cost = secs / 3600.0 * hourly_usd if hourly_usd > 0 else None
    return int(secs), cost, capped


def spent_now(a, now):
    """The budget guard's spend estimate while it is fresh, else the cost file's."""
    est = read_json(a.budget_est)
    try:
        if now - float(est['ts']) <= EST_MAX_AGE_SEC:
            return float(est['est_usd'])
    except (KeyError, TypeError, ValueError):
        pass
    spent = (read_json(a.cost_state) or {}).get('cum_usd')
    return float(spent) if spent is not None else None


def countdown_notice(a, headline, secs, cost, capped, spent, now, first):
    """The countdown notice (wording and layout: pisot_ntfy.countdown)."""
    return pisot_ntfy.countdown(
        headline, secs, time.strftime('%H:%M:%S UTC' if secs % 60 else '%H:%M UTC', time.gmtime(now + secs)), a.stay_file,
        detail=a.detail if headline else '', cost=cost, rate=a.hourly_usd or None, spent=spent,
        budget=a.budget_usd or None, capped=capped,
        priority=a.priority if first else 'default', tags=a.tags if first else 'hourglass')


def stay_notice(a, headline, first):
    return pisot_ntfy.staying_up(
        headline, a.stay_file, a.grace_sec, detail=a.detail if headline else '',
        cap=round(0.95 * a.budget_usd, 2) if a.budget_usd > 0 else None,
        priority=a.priority if first else 'low', tags=a.tags if first else 'pause_button')


def run(a, now=time.time, sleep=time.sleep, notify=pisot_ntfy.send, log=print):
    """Wait out the grace period. While it runs, --until-file says when it ends (grace_state.py)."""
    try:
        return _wait(a, now, sleep, notify, log)
    finally:
        grace_state.clear(a.until_file)     # over, capped or stopped: the node is no longer in grace


def _wait(a, now, sleep, notify, log):
    headline = a.headline   # only the first notice repeats the reason
    hit = lambda: os.path.exists(a.hit_file) if a.hit_file else False
    staying = lambda: os.path.exists(a.stay_file)
    while True:
        if hit():
            return EXIT_BUDGET_CAP
        if staying():
            grace_state.write(a.until_file, stay=True)
            log('stay file present: countdown paused')
            n = stay_notice(a, headline, first=headline is not None)  # first: the reason's priority
            notify(n.text, n.body, priority=n.priority, tags=n.tags)
            headline = None
            while staying():
                if hit():
                    return EXIT_BUDGET_CAP
                grace_state.write(a.until_file, stay=True)      # refreshed, so a leftover can be told from a live pause
                sleep(POLL_SEC)
            log('stay file removed: new countdown')
            continue
        t = now()
        secs, cost, capped = plan(a.grace_sec, a.hourly_usd, read_json(a.budget_est), t)
        n = countdown_notice(a, headline, secs, cost, capped, spent_now(a, t), t,
                             first=headline is not None)
        log(f'{n.text} | ' + n.body.replace('\n', ' | '))
        notify(n.text, n.body, priority=n.priority, tags=n.tags)
        headline = None
        deadline = t + secs
        grace_state.write(a.until_file, until=deadline)
        while now() < deadline:
            if hit():
                return EXIT_BUDGET_CAP
            if staying():
                break
            sleep(min(POLL_SEC, max(0.0, deadline - now())))
        else:
            # The last sleep ran into the deadline: look once more, so a stay_up file made
            # during it is not missed.
            if hit():
                return EXIT_BUDGET_CAP
            if staying():
                continue
            return EXIT_GRACE_OVER


def parse(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--headline', default='out of work', help='why: "job done", "idle", ...')
    ap.add_argument('--detail', default='', help='one short line for the first notice')
    ap.add_argument('--priority', default='default', help='ntfy priority of the first notice')
    ap.add_argument('--tags', default='hourglass', help='ntfy tags of the first notice')
    ap.add_argument('--grace-sec', type=int, default=45, help='how long to wait, in seconds')
    ap.add_argument('--hourly-usd', type=float, default=0.0)
    ap.add_argument('--budget-usd', type=float, default=0.0)
    ap.add_argument('--budget-est', default='', help="budget guard's estimate file")
    ap.add_argument('--cost-state', default='', help='cost_state.json (spend so far)')
    ap.add_argument('--stay-file', required=True)
    ap.add_argument('--hit-file', default='')
    ap.add_argument('--until-file', default='',
                    help='where to write when the countdown ends (cluster/grace_state.py), for the dashboard and the job report')
    return ap.parse_args(argv)


if __name__ == '__main__':
    sys.exit(run(parse()))
