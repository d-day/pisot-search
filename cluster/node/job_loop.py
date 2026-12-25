#!/usr/bin/env python3
"""A node that takes jobs: run the most important one, then the next.

run.sh starts this instead of a worker when PISOT_JOBS is set (docs/JOBS.md). Each
job is one more run.sh, started with the job's settings, so a job runs exactly as
the same work set up in node.env would: same status feed, budget guard, notices,
drain and folders. While there is no job, a run.sh without a worker keeps the feed
and the guard going through the grace period and then powers the node off.

How a job's run.sh ended decides what happens to the job:
  0    every cell is done: mark the job done
  75   stopped: by this loop, to change jobs, or by the node itself (budget cap)
  76   other nodes hold the remaining cells: look again when that changes
  77   a copy of this run started by hand is running here: not a crash; try again in a minute
  2    the job's settings are refused: this node leaves the job alone
  else a crash: try again, and leave the job alone after 3 crashes

This process never stops a job because S3 cannot be read. SIGTERM, SIGINT and
SIGUSR1 are passed on, and the loop ends when the work has drained (exit 75).
"""
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import jobs as J  # noqa: E402

EXIT_STOPPED = 75
EXIT_STRAY = 77             # run.sh found a copy of the run started by hand (stray guard)
MAX_CRASHES = 3
REPORT_SEC = 300
GB = 1 << 30
DISK_SAMPLE_SEC = 10        # how often the data disk is looked at, so a short peak is not missed
DISK_KEEP = 30              # growth is remembered for this many jobs


def _int_or(text, default):
    try:
        return int(text)
    except (TypeError, ValueError):
        return default


def log(msg):
    print(f'[jobs] {msg}', flush=True)


class Loop:
    def __init__(self, store, node, env, data, src, poll=30.0, tick=1.0, crash_wait=30.0,
                 update_sec=600.0, clock=time.monotonic):
        self.store, self.node, self.env, self.data, self.src = store, node, env, data, src
        self.poll, self.tick, self.crash_wait = poll, tick, crash_wait
        self.update_sec, self.clock = update_sec, clock
        self.child = None           # the running run.sh
        self.job = None             # its job; None while idle
        self.asked = False          # did this loop tell the child to stop?
        self.stop = None            # signal that asked the whole node to stop
        self.passed_on = False      # has the child been sent it?
        self.jobs, self.bad = {}, {}
        self.readable = None
        self.held = {}              # job id -> queue state when its cells were all held
        self.crashes = {}           # job id -> crashes in a row
        self.not_before = {}        # job id -> clock time of the next try
        self.updated_at = clock()   # run.sh's service updated the code at this start
        self.reported = (None, 0.0)
        self.disk_total = self.disk_used = None     # GB of the data disk, last looked at
        self.disk_seen = None                       # clock time of that look
        self.disk_base = None                       # (job id, GB used when it started)
        self.disk_path = os.path.join(data, 'jobs_disk_growth.json')
        try:
            with open(self.disk_path) as f:
                self.disk_growth = {str(k): float(v) for k, v in json.load(f).items()}
        except (OSError, ValueError, AttributeError, TypeError):
            self.disk_growth = {}                   # job id -> most GB the disk grew while it ran here
        self.given_up_path = os.path.join(data, 'jobs_given_up.json')
        try:
            with open(self.given_up_path) as f:
                self.given_up = {str(k): v for k, v in json.load(f).items()}
        except (OSError, ValueError, AttributeError):
            self.given_up = {}      # job id -> {"started_ts", "why"}

    # ---- signals ---------------------------------------------------------
    def on_signal(self, signum, frame=None):
        self.stop = signum
        self.passed_on = False
        self.pass_on()

    def pass_on(self):
        if self.stop is not None and not self.passed_on and self.child is not None:
            self.send(self.stop)
            self.passed_on = True

    def send(self, signum):
        try:
            self.child.send_signal(signum)
        except OSError:
            pass

    # ---- choosing --------------------------------------------------------
    def refresh(self):
        try:
            self.jobs, bad = self.store.jobs()
        except J.S3Transient as e:
            if self.readable is not False:
                log(f'the job list cannot be read; keeping on with what is known ({e})')
            self.readable = False
            return
        if self.readable is False:
            log('the job list can be read again')
        self.readable = True
        for name in sorted(set(bad) - set(self.bad)):
            log(f'job {name} refused: {bad[name]}')
        self.bad = bad

    def open_to_me(self, job):
        """May this node take the job now? Reads S3 only for owned or held jobs."""
        jid = job['id']
        if job['state'] != 'on' or (job['nodes'] and self.node not in job['nodes']):
            return False
        if self.given_up.get(jid, {}).get('started_ts') == job['started_ts']:
            return False
        if self.clock() < self.not_before.get(jid, 0.0):
            return False
        if not job['shared']:
            return self.store.owner(jid) in (None, self.node)
        if jid in self.held:
            try:
                done, free = J.queue_state(J.queue_of(self.store.uri, job))
            except Exception as e:
                log(f'queue of {jid} cannot be read: {e!r}'[:200])
                return False
            if not free and done == self.held[jid]:
                self.not_before[jid] = self.clock() + max(self.poll, 60.0)
                return False
        return True

    def best(self, above=None):
        """The job to run now; with `above`, only one of higher priority than that."""
        for job in sorted(self.jobs.values(), key=J.order):
            if above is not None and job['priority'] <= above:
                return None
            if (self.job is None or job['id'] != self.job['id']) and self.open_to_me(job):
                return job
        return None

    def reason_to_leave(self):
        now = self.jobs.get(self.job['id'])
        if now is not None:
            if now['state'] != 'on':
                return f'it is {now["state"]}'
            if now['nodes'] and self.node not in now['nodes']:
                return 'it is no longer for this node'
            self.job = now          # a new priority or restart counts at once
        other = self.best(above=self.job['priority'])
        return f'{other["id"]} is more important' if other else None

    # ---- children --------------------------------------------------------
    def start(self, job):
        """Start run.sh for the job, or without work when job is None."""
        if job is None:
            env = J.child_env(self.env, self.node, 'idle')
            if self.env.get('PISOT_POWEROFF_WHEN_IDLE', '1') == '1':
                env['PISOT_JOB_IDLE'] = '1'
                env['PISOT_JOB_IDLE_WHY'] = ('no job for this node' if self.readable
                                             else 'the job list cannot be read')
            else:
                env['PISOT_HOLD'] = '1'
            log('no job to run')
        else:
            env = J.job_env(self.env, self.node, self.store.uri, job)
            what = (f'program {job["program"][0]} from {job["code"]}' if job['program']
                    else f't={job["t_min"]}..{job["t_max"]}')
            log(f'starting {job["id"]}: {what}, '
                f'{"proof" if job["proof"] else "test"}, priority {job["priority"]}')
        self.job, self.asked, self.passed_on = job, False, False
        self.disk_base = None
        self.look_at_disk(force=True)           # the disk as the job finds it
        self.child = subprocess.Popen(['bash', os.path.join(HERE, 'run.sh')], env=env,
                                      stdin=subprocess.DEVNULL)
        self.pass_on()              # a stop may have arrived while it was starting
        self.report()

    def look_at_disk(self, force=False):
        """Note how full the data disk is, and how much it has grown since this job started.
        Looks at most every DISK_SAMPLE_SEC. Free space, and the growth per job (the node's
        own record of what a job needed), are for the report and for `job.py list`."""
        now = self.clock()
        if not force and self.disk_seen is not None and now - self.disk_seen < DISK_SAMPLE_SEC:
            return
        self.disk_seen = now
        try:
            u = shutil.disk_usage(self.data)
        except OSError:
            return
        self.disk_total, self.disk_used = u.total / GB, u.used / GB
        if self.job is None:
            self.disk_base = None
            return
        jid = self.job['id']
        if self.disk_base is None or self.disk_base[0] != jid:
            self.disk_base = (jid, self.disk_used)
        grew = max(0.0, self.disk_used - self.disk_base[1])
        if grew > self.disk_growth.get(jid, 0.0):
            self.disk_growth[jid] = grew
            for old in list(self.disk_growth)[:-DISK_KEEP]:
                del self.disk_growth[old]
            try:
                with open(self.disk_path + '.tmp', 'w') as f:
                    json.dump(self.disk_growth, f)
                os.replace(self.disk_path + '.tmp', self.disk_path)
            except OSError as e:
                log(f'could not save disk growth: {e}')

    def disk_fields(self):
        """The disk part of the report, in whole GB, so it changes only when it matters."""
        if self.disk_total is None:
            return {}
        return {'disk_total_gb': round(self.disk_total),
                'disk_free_gb': int((self.disk_total - self.disk_used) // 5 * 5),
                'disk_job_growth_gb': {k: math.ceil(v) for k, v in self.disk_growth.items()}}

    def wait(self, seconds):
        """The child's exit status, or None if it is still running after `seconds`."""
        end = self.clock() + seconds
        while True:
            self.look_at_disk()
            rc = self.child.poll()
            if rc is not None:
                self.child = None
                return rc
            if self.stop is not None:
                self.pass_on()
            elif self.clock() >= end:
                return None
            time.sleep(self.tick)

    def give_up(self, job, why):
        log(f'{job["id"]}: {why}; this node will not try it again unless it is started again')
        self.given_up[job['id']] = {'started_ts': job['started_ts'], 'why': why}
        try:
            with open(self.given_up_path + '.tmp', 'w') as f:
                json.dump(self.given_up, f)
            os.replace(self.given_up_path + '.tmp', self.given_up_path)
        except OSError as e:
            log(f'could not save that: {e}')

    def ended(self, rc):
        """The child is gone. Returns the loop's own exit status, or None to go on."""
        job, asked = self.job, self.asked
        self.look_at_disk(force=True)           # last look while the job still counts as running
        self.job = None
        if self.stop is not None:
            log('stopped on request')
            return EXIT_STOPPED
        if job is None:
            if asked:
                return None
            if rc == 0:             # the grace period is over and the node is powering off
                return 0
            log(f'the idle run.sh ended with status {rc}')
            time.sleep(self.crash_wait)
            return None
        jid = job['id']
        log(f'{jid} ended with status {rc}')
        if rc not in (0, 2, 75, 76, EXIT_STRAY):
            n = self.crashes[jid] = self.crashes.get(jid, 0) + 1
            if n >= MAX_CRASHES:
                self.crashes.pop(jid)
                self.give_up(job, f'{n} crashes, the last with status {rc}')
            else:
                self.not_before[jid] = self.clock() + self.crash_wait
            return None
        self.crashes.pop(jid, None)
        if rc == 2:
            self.give_up(job, 'its settings were refused (see the lines above)')
        elif rc == 75 and not asked:
            log('stopped by the node itself, as at the budget cap')
            return EXIT_STOPPED
        elif rc == EXIT_STRAY:
            log(f'{jid}: another copy of this run is already running on this machine, '
                f'started outside the harness; not starting a second one, trying again later')
            self.not_before[jid] = self.clock() + max(self.poll, 60.0)
        elif rc == 76:
            log(f'{jid}: other nodes hold the remaining cells')
            try:
                self.held[jid] = J.queue_state(J.queue_of(self.store.uri, job))[0]
            except Exception:
                self.held[jid] = -1
            self.not_before[jid] = self.clock() + max(self.poll, 60.0)
        elif rc == 0:
            self.held.pop(jid, None)
            try:
                self.store.finish(jid, job['started_ts'])
                log(f'{jid} is done')
            except (J.S3Transient, J.BadJob) as e:   # tried again: the next run ends at once
                log(f'could not mark {jid} done: {e}')
                self.not_before[jid] = self.clock() + max(self.poll, 60.0)
        return None

    # ---- housekeeping ----------------------------------------------------
    def head(self):
        p = subprocess.run(['git', '-C', self.src, 'rev-parse', 'HEAD'], capture_output=True,
                           text=True, check=False)
        return p.stdout.strip()

    def update(self):
        """A node may stay up for days, so it looks for new code between jobs as well
        as at each start, by the same rules (update.sh). True: the code changed."""
        if self.clock() - self.updated_at < self.update_sec:
            return False
        self.updated_at = self.clock()
        old = self.head()
        subprocess.run(['bash', os.path.join(HERE, 'update.sh')], env=self.env,
                       stdin=subprocess.DEVNULL, check=False)
        return self.head() != old

    def report(self):
        """For `job.py list`. Written on every change and every few minutes."""
        what = {'state': 'running' if self.job else 'idle',
                # for `job.py wake`: will this node power itself off when it has no job?
                'idle_poweroff': self.env.get('PISOT_POWEROFF_WHEN_IDLE', '1') == '1'
                                 and self.env.get('PISOT_HOLD', '0') != '1',
                'grace_min': _int_or(self.env.get('PISOT_IDLE_GRACE_MIN'), 30),
                'job': self.job['id'] if self.job else None,
                'given_up': {k: v['why'] for k, v in self.given_up.items()
                             if self.jobs.get(k, {}).get('started_ts') == v.get('started_ts')}}
        what.update(self.disk_fields())
        # A change in the disk numbers alone waits for the next regular report; anything else goes at once.
        last, at = self.reported
        core = lambda d: {k: v for k, v in d.items() if not k.startswith('disk_')}
        if last is not None and core(what) == core(last) and self.clock() - at < REPORT_SEC:
            return
        try:
            if self.store.report(self.node, what):
                self.reported = (what, self.clock())
        except Exception as e:
            log(f'could not report: {e!r}'[:200])

    # ---- the loop --------------------------------------------------------
    def step(self):
        """One round. Returns an exit status, 'restart' for new code, or None."""
        if self.stop is None:
            self.refresh()
        if self.child is None:
            if self.stop is not None:
                return EXIT_STOPPED
            job = self.best()
            if job is not None and self.update():
                return 'restart'
            if self.stop is not None:       # it arrived during the update
                return EXIT_STOPPED
            if job is not None and not job['shared'] and not self.store.claim(job['id'], self.node):
                self.not_before[job['id']] = self.clock() + max(self.poll, 60.0)
                job = None
            self.start(job)
        elif self.stop is None and not self.asked:
            if self.job is None:
                job = self.best()
                if job is not None:
                    log(f'{job["id"]} is waiting')
                    self.asked = True
                    self.send(signal.SIGTERM)
            else:
                why = self.reason_to_leave()
                if why:
                    log(f'leaving {self.job["id"]}: {why}')
                    self.asked = True
                    self.send(signal.SIGUSR1)    # patient: running searches save their place
        self.report()
        rc = self.wait(self.poll)
        return None if rc is None else self.ended(rc)

    def run(self):
        for s in (signal.SIGTERM, signal.SIGINT, signal.SIGUSR1):
            signal.signal(s, self.on_signal)
        while True:
            try:
                out = self.step()
            except Exception as e:      # ending here would kill the job without a drain
                log(f'error, going on: {e!r}')
                time.sleep(min(self.poll, 30.0))
                continue
            if out is not None:
                return out


def main():
    env = dict(os.environ)
    data = env.get('PISOT_DATA') or '/var/lib/pisot/data'
    src = env.get('PISOT_SRC') or os.path.abspath(os.path.join(HERE, '..', '..'))
    node = env.get('PISOT_NODE_NAME') or 'node'
    try:
        store = J.JobStore(env.get('PISOT_JOBS', ''))
    except (J.BadJob, RuntimeError) as e:
        log(f'cannot use the job list: {e}')
        return 2
    log(f'{node} takes jobs from the shared list')
    loop = Loop(store, node, env, data, src, poll=float(env.get('PISOT_JOBS_POLL_SEC') or 30),
                crash_wait=float(env.get('PISOT_JOBS_CRASH_WAIT_SEC') or 30),
                update_sec=float(env.get('PISOT_JOBS_UPDATE_SEC') or 600))
    out = loop.run()
    if out == 'restart':
        log('new code: starting again')
        os.execve('/bin/bash', ['bash', os.path.join(HERE, 'run.sh')], env)
    return out


if __name__ == '__main__':
    sys.exit(main())
