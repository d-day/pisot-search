"""Test-only faults for a worker, so a run can see what the fleet does when something breaks.

Two hooks, both off unless a test job sets them (cluster/node/run.sh passes them on in test runs
only, and the worker refuses them outside a test run, so proof work never has them):

  PISOT_CRASH_AFTER_SEC  kill this worker once, that many seconds after it starts, the way a lost
                         machine would: no clean exit, no release of its claims.
  PISOT_FAIL_CELL        make every sub-task of one cell fail, so the worker gives the cell up after
                         three errors and ends with the quarantine exit (79).

A bad value is refused loudly (the worker ends with status 2), never ignored. So is a fault that was
armed and never fired (the run ended first, or the cell was not searched): a test that asked for a fault
and did not get one would otherwise look like a pass. See docs/JOBS.md, "Fault settings".
"""
import os
import re
import signal
import sys
import threading
import time

# The same values cluster/jobs.py SETTINGS and cluster/node/run.sh accept.
CELL_RE = re.compile(r'([AB])([1-9][0-9]?)\.([01])\.([1-9][0-9]?)')
CRASH_RE = re.compile(r'[1-9][0-9]{0,2}|[12][0-9]{3}|3[0-5][0-9]{2}|3600')
MAX_CRASH_SEC = 3600
EXIT_BAD_SETTING = 2
FIRED = {'fail': 0}


class BadFault(Exception):
    pass


def crash_after_sec(env=None):
    """Seconds until the one crash, or None when the hook is off."""
    raw = (os.environ if env is None else env).get('PISOT_CRASH_AFTER_SEC', '')
    if raw == '':
        return None
    if not CRASH_RE.fullmatch(raw):
        raise BadFault(f'PISOT_CRASH_AFTER_SEC={raw!r}: use whole seconds, 1 to {MAX_CRASH_SEC}')
    return int(raw)


def fail_cell(env=None):
    """The cell to fail as a worker key (case, t, delta, L), or None when the hook is off."""
    raw = (os.environ if env is None else env).get('PISOT_FAIL_CELL', '')
    if raw == '':
        return None
    m = CELL_RE.fullmatch(raw)
    if not m:
        raise BadFault(f'PISOT_FAIL_CELL={raw!r}: use one cell such as B12.1.4')
    return (m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4)))


def maybe_fail(key, failing):
    """Raise for every result of the one cell the job asked to fail."""
    if failing is not None and tuple(key) == failing:
        FIRED['fail'] += 1
        raise RuntimeError('test fault: PISOT_FAIL_CELL asked for this cell to fail')


def _parents(proc='/proc'):
    """{pid: parent pid} from one pass over the process table."""
    out = {}
    for name in os.listdir(proc):
        if not name.isdigit():
            continue
        try:
            with open(f'{proc}/{name}/stat') as f:
                stat = f.read()
            # the fields after the command name, which may hold spaces or brackets
            out[int(name)] = int(stat[stat.rindex(')') + 2:].split()[1])
        except (OSError, ValueError, IndexError):
            continue
    return out


def descendants(pid, proc='/proc'):
    """Every process below pid, children first, from one look at the process table."""
    kids = {}
    for child, parent in _parents(proc).items():
        kids.setdefault(parent, []).append(child)
    found, todo = [], [pid]
    while todo:
        for kid in kids.get(todo.pop(), []):
            found.append(kid)
            todo.append(kid)
    return list(reversed(found))


def die_now(pid=None, kill=os.kill, rounds=5):
    """A lost machine takes everything on it: the search processes below the worker go too.
    Without that they would run on and look like a second copy of the run. A process started
    while the others were being killed is caught by the next look, until none are left."""
    pid = os.getpid() if pid is None else pid
    for _ in range(rounds):
        kids = descendants(pid)
        if not kids:
            break
        for kid in kids:
            try:
                kill(kid, signal.SIGKILL)
            except OSError:
                pass
        time.sleep(0.02)
    kill(pid, signal.SIGKILL)


def marker_path(data_dir, job_id=None):
    """The file that remembers a crash already happened for this job on this node."""
    job_id = (os.environ.get('PISOT_JOB_ID', '') if job_id is None else job_id) or 'run'
    safe = re.sub(r'[^A-Za-z0-9._-]', '_', job_id)
    return os.path.join(data_dir, f'fault_crash_done.{safe}')


def start_crash_timer(sec, marker, die=die_now, sleep=time.sleep, say=None):
    """Arm the one crash. Returns the thread, or None when this job already crashed once here
    (the marker exists), so the restarted worker finishes the job instead of dying again."""
    say = say or (lambda msg: print(msg, flush=True))
    if os.path.exists(marker):
        say(f'fault hook: this job already crashed once on this node ({os.path.basename(marker)}); not again')
        return None

    def run():
        sleep(sec)
        try:
            with open(marker, 'w') as f:
                f.write(f'crashed {int(time.time())}\n')
        except OSError as exc:
            say(f'fault hook: could not write {marker}: {exc}; not crashing')
            return
        say(f'fault hook: crashing this worker now, {sec} s after it started (PISOT_CRASH_AFTER_SEC)')
        sys.stdout.flush()
        die()

    t = threading.Thread(target=run, name='fault-crash', daemon=True)
    t.start()
    say(f'fault hook: this worker will crash {sec} s after it started, once (PISOT_CRASH_AFTER_SEC)')
    return t


def unfired(fail, crash_thread):
    """What was armed and never happened, for a run that ended on its own. Empty: nothing to report."""
    out = []
    if fail is not None and not FIRED['fail']:
        out.append(f'fault hook: PISOT_FAIL_CELL={fail} never fired: the cell was never searched in this run')
    if crash_thread is not None:
        out.append('fault hook: PISOT_CRASH_AFTER_SEC never fired: the run ended before the crash was due')
    return out
