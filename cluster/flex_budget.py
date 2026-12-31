"""Money and size limits for flex Oracle nodes that a job may start (docs/JOBS.md, "Flex nodes").

A job started with `--wake auto` may start a `NODE_SHAPE=flex` node (cluster/ops/wake.py). Before it does, this
module answers one question: is there room? Room means ALL of these hold, counting spend as modelled dollars
(rate x time, never a bill) and the day as the UTC day:

  * at most FLEX_MAX_NODES flex nodes up (default 6), counting this start;
  * at most FLEX_MAX_BIG of them at FLEX_BIG_VCPUS vCPU or more (default 2 at 64). A size of unknown cores
    counts as big; when the big places are full the start is narrowed to the smaller sizes (`--vcpus`);
  * spent today + what the flex nodes already up and this start can still spend today <= FLEX_DAY_USD (default 80);
  * spent in total + that same amount                                                <= FLEX_TOTAL_USD (default 250).

"Can still spend today" for one node is the least of: its highest hourly price x the hours left in the UTC day,
and what is left under its own cap (the smaller of its budget and its pacing cap). A node is never stopped by
these limits: they only gate a start. A node left running past midnight is counted again, for the new day, by
the next start.

Spend that cannot be read means NO. "Not read" is never "zero": an unreadable status feed of a flex node, or an
unreadable cost ledger when one is set, refuses the start. A flex node whose status feed does not exist yet has
spent nothing (that is a fact, not a failure of the read).

Two starts at one moment cannot both pass on stale facts: `start_lock()` serialises them on this computer and the
caller reads the facts again inside it. Two computers starting at the same moment are NOT serialised; each could
pass on facts that do not yet include the other's machine. The most that can add up is one start's exposure per
extra computer (docs/JOBS.md says so).

Pure functions and a lock: no cloud call is made here except the optional ledger read, which is injected.
"""
import contextlib
import datetime
import math
import os
import time

DEFAULT_DAY_USD = 80.0
DEFAULT_TOTAL_USD = 250.0
DEFAULT_MAX_NODES = 6
DEFAULT_MAX_BIG = 2
DEFAULT_BIG_VCPUS = 64

ENV_DAY, ENV_TOTAL = 'PISOT_FLEX_DAY_USD', 'PISOT_FLEX_TOTAL_USD'
ENV_NODES, ENV_BIG, ENV_BIG_VCPUS = 'PISOT_FLEX_MAX_NODES', 'PISOT_FLEX_MAX_BIG', 'PISOT_FLEX_BIG_VCPUS'
ENV_AUTO = 'PISOT_FLEX_AUTO_START'          # 1/on/yes/true: `--wake auto` may create a flex node without asking
ENV_LOCK = 'PISOT_FLEX_LOCK'                # where the start lock file is (default ~/.config/pisot/flex_start.lock)
LOCK_WAIT_SEC = 120


def _number(text, default, whole=False):
    """A positive number from a setting, or `default` when it is missing, broken or negative: a typo must never
    raise a limit. Zero is allowed (it means none may start)."""
    try:
        v = float(str(text).strip())
    except (TypeError, ValueError):
        return default
    if math.isnan(v) or math.isinf(v) or v < 0:
        return default
    return int(v) if whole else v


def settings(environ=None):
    """The limits, from the environment, with the defaults above for anything unset or unreadable."""
    e = os.environ if environ is None else environ
    return {
        'day_usd': _number(e.get(ENV_DAY), DEFAULT_DAY_USD),
        'total_usd': _number(e.get(ENV_TOTAL), DEFAULT_TOTAL_USD),
        'max_nodes': _number(e.get(ENV_NODES), DEFAULT_MAX_NODES, whole=True),
        'max_big': _number(e.get(ENV_BIG), DEFAULT_MAX_BIG, whole=True),
        'big_vcpus': _number(e.get(ENV_BIG_VCPUS), DEFAULT_BIG_VCPUS, whole=True) or DEFAULT_BIG_VCPUS,
    }


def auto_start_on(environ=None):
    """Is the automatic launch setting on? Off unless it says so in so many words."""
    e = os.environ if environ is None else environ
    return str(e.get(ENV_AUTO, '')).strip().lower() in ('1', 'on', 'yes', 'true')


def hours_left_today(now):
    """Hours from `now` to the end of the UTC day."""
    t = datetime.datetime.fromtimestamp(now, datetime.timezone.utc)
    end = (t + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return (end - t).total_seconds() / 3600.0


def utc_day(now):
    return datetime.datetime.fromtimestamp(now, datetime.timezone.utc).strftime('%Y-%m-%d')


def exposure_usd(max_hourly, cap_room, now):
    """The most one node can still spend today: its highest hourly price for the rest of the UTC day, but no more
    than what is left under its own cap (`cap_room`, dollars)."""
    return round(max(0.0, min(float(max_hourly) * hours_left_today(now), float(cap_room))), 4)


class Unreadable(Exception):
    """Spend could not be read; the start is refused."""


def spent_total(flex_clusters):
    """Lifetime modelled dollars the flex nodes have spent, from their own status feeds (`cum_usd`, kept across a
    fresh disk by the node). Raises Unreadable for any flex node whose feed could not be read. A feed that does
    not exist yet (`feed_read == 'missing'`) is zero: nothing has run."""
    total = 0.0
    for c in flex_clusters:
        how = c.get('feed_read')
        if how == 'missing':
            continue
        feed = c.get('feed')
        if how != 'ok' or not isinstance(feed, dict):
            raise Unreadable(f'the status feed of {c.get("name")} cannot be read')
        v = feed.get('cum_usd', feed.get('est_usd', 0))
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
            raise Unreadable(f'the status feed of {c.get("name")} has no readable spend')
        total += float(v)
    return round(total, 4)


def ledger_uri(environ=None, path=None):
    """Where the cost ledger is (PISOT_COST_LEDGER, else ~/.config/pisot/cost_uri), or '' when none is set."""
    e = os.environ if environ is None else environ
    uri = e.get('PISOT_COST_LEDGER', '')
    if not uri:
        try:
            with open(os.path.expanduser(path or '~/.config/pisot/cost_uri'), encoding='utf-8') as f:
                uri = f.read().strip()
        except OSError:
            uri = ''
    return uri if uri.startswith('s3://') else ''


def read_ledger_today(uri, node_names, now):
    """Dollars the named nodes have spent today (UTC) in the cost ledger. Raises Unreadable when it cannot be read."""
    try:
        import cost as C
        store = C.CostStore(uri, client=C.reading_client())
        day = utc_day(now)
        records, _ = C.read_minutes(store, day, day)
    except Exception as e:      # any failure to read is "cannot tell", never "nothing spent"
        raise Unreadable(f'the cost ledger cannot be read ({str(e)[:80]})')
    names = set(node_names)
    return round(sum(float(r['usd']) for r in records if r.get('node') in names), 4)


def spent_today(flex_clusters, total, now, ledger_uri_=None, ledger_reader=read_ledger_today):
    """(dollars spent today by the flex nodes, how it was found). With a ledger set, today's records of the flex
    nodes. With none, the largest today can be is the lifetime total, so the total stands in for it: safe, and
    stricter than the truth. A ledger that is set but cannot be read raises Unreadable."""
    if ledger_uri_:
        names = [c.get('node') or c.get('name') for c in flex_clusters]
        return ledger_reader(ledger_uri_, names, now), 'the cost ledger'
    return total, 'the nodes\' status feeds (no cost ledger is set, so all spending so far counts as today)'


def facts(flex_clusters, now, environ=None, ledger_reader=read_ledger_today):
    """What the limits are judged on: {'spent_total', 'spent_today', 'how', 'error'}. On any failure to read,
    `error` says why and the numbers are None: the caller must refuse."""
    try:
        total = spent_total(flex_clusters)
        today, how = spent_today(flex_clusters, total, now, ledger_uri(environ), ledger_reader)
        return {'spent_total': total, 'spent_today': today, 'how': how, 'error': None,
                'account_limit_ts': last_account_limit(flex_clusters)}
    except Unreadable as e:
        return {'spent_total': None, 'spent_today': None, 'how': '', 'error': str(e),
                'account_limit_ts': last_account_limit(flex_clusters)}


ACCOUNT_LIMIT_SEC = 3600     # after Oracle refuses every new machine, no flex start for this long


def last_account_limit(flex_clusters):
    """Newest `updated_ts` of any flex node's public status file whose `state` is `account_limit`, or None. A status file
    that is missing or unreadable is only a hint, never evidence of a limit, so it adds nothing here."""
    times = [c['account_limit_ts'] for c in flex_clusters if isinstance(c.get('account_limit_ts'), (int, float))]
    return max(times) if times else None


def is_big(vcpus, s):
    """A node of unknown size counts as big."""
    return vcpus is None or vcpus >= s['big_vcpus']


def check_start(state, new, s):
    """(ok, why, allowed_vcpus) for starting one more flex node.

    state: {'spent_today', 'spent_total', 'error', 'up': [{'name', 'vcpus' (None = unknown), 'exposure'}]}.
    new: {'name', 'vcpus': [sizes the node may be made at, in order], 'exposure'}.
    allowed_vcpus is the list to pass on (`--vcpus`): `new['vcpus']` without the big sizes when the big places are
    full. A refusal gives the reason in plain words and an empty list."""
    if state.get('error'):
        return False, f'flex spend cannot be read, so no flex node is started ({state["error"]})', []
    last = state.get('account_limit_ts')
    now = state.get('now')
    if last is not None and now is not None and now - last < ACCOUNT_LIMIT_SEC:
        mins = max(0, int((now - last) // 60))
        return False, (f'Oracle refused every new machine on the account {mins} min ago (account limit); no flex node '
                       f'is created for {ACCOUNT_LIMIT_SEC // 60} min after a refusal'), []
    up = state['up']
    if len(up) + 1 > s['max_nodes']:
        return False, f'{len(up)} flex node(s) are up already; at most {s["max_nodes"]} may be', []
    sizes = list(new['vcpus'])
    big_up = sum(1 for u in up if is_big(u.get('vcpus'), s))
    if big_up >= s['max_big']:
        sizes = [v for v in sizes if not is_big(v, s)]
        if not sizes:
            return False, (f'{big_up} flex node(s) at {s["big_vcpus"]} vCPU or more (or of unknown size) are up; '
                           f'at most {s["max_big"]} may be, and this one has no smaller size'), []
    committed = sum(float(u.get('exposure') or 0) for u in up) + float(new['exposure'])
    if state['spent_today'] + committed > s['day_usd']:
        return False, (f'the flex day limit ${s["day_usd"]:g}: ${state["spent_today"]:.2f} spent today (UTC) plus up to '
                       f'${committed:.2f} the running flex nodes and this start can still spend today'), []
    if state['spent_total'] + committed > s['total_usd']:
        return False, (f'the flex total limit ${s["total_usd"]:g}: ${state["spent_total"]:.2f} spent in all plus up to '
                       f'${committed:.2f} the running flex nodes and this start can still spend today'), []
    return True, (f'inside the flex limits: ${state["spent_today"] + committed:.2f} of ${s["day_usd"]:g} today, '
                  f'${state["spent_total"] + committed:.2f} of ${s["total_usd"]:g} in all'), sizes


@contextlib.contextmanager
def start_lock(path=None, wait=LOCK_WAIT_SEC, sleep=time.sleep, clock=time.monotonic):
    """Hold the flex-start lock on this computer, or raise TimeoutError after `wait` seconds. Read the facts again
    inside it: another start may have made a machine while this one waited."""
    path = path or os.environ.get(ENV_LOCK) or os.path.expanduser('~/.config/pisot/flex_start.lock')
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    f = open(path, 'a+b')
    end = clock() + wait
    try:
        while True:
            try:
                _lock(f)
                break
            except OSError:
                if clock() >= end:
                    raise TimeoutError(f'another process on this computer is starting a flex node and holds {path}; nothing was started by this run, try again in a minute')
                sleep(1)
        yield
    finally:
        try:
            _unlock(f)
        except OSError:
            pass
        f.close()


try:
    import fcntl

    def _lock(f):
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(f):
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)
except ImportError:         # Windows
    import msvcrt

    def _lock(f):
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)

    def _unlock(f):
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
