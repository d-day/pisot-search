#!/usr/bin/env python3
"""Watch a program the harness did not start, and show it on the dashboard as a test run.

run.sh starts this in place of the worker for a watch-only run (PISOT_TEST_FOREIGN, set by
`test.sh <node> start --watch-unit PATTERN`). It starts nothing and never signals the program
or anything else: it only reads. The program is found by the name of its systemd unit, for
example `p1kit-runner@*.service`, never by a process number, so a program that restarts under
a new instance name is still the same watched program.

Settings, through the environment (the pattern is the only required one):

  PISOT_TEST_FOREIGN       unit name pattern: letters, digits, @ . _ : - and the wildcards * and ?,
                           ending in .service. It may not match the node's own pisot units.
  PISOT_TEST_FOREIGN_GAP   seconds with no matching unit running, after one was seen, before the
                           watch ends (default 120: a program that restarts between steps is
                           not over)
  PISOT_TEST_FOREIGN_WAIT  seconds to wait for a first matching unit before giving up (default 1800)
  PISOT_TEST_FOREIGN_LOG   optional: a log file of the program. The last `[done/total]` in its end is
                           shown as progress (the form the Lean build prints). Absolute path, no `..`.

Each tick writes stages.json in the run folder: what runs, for how long, the CPU, memory and disk
the unit used (read from its cgroup), progress if the log gives it, and an estimate of the time
left only when the progress is steady enough to believe. Nothing here knows whether the program
succeeded: when it ends the result is the unit's own exit status if systemd still has it, and
otherwise "ended, result unknown". A watch that is stopped leaves the program running.

Exit status, read by run.sh:
  0   the watched program ended (or nothing matching ever started: see stages.json `result`)
  75  the watch was stopped on request; the program is untouched
  2   the settings are wrong (bad pattern, or one that names the node's own units)
"""
import argparse
import fnmatch
import json
import os
import re
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import run_about  # noqa: E402  (cluster/run_about.py: the plain-English description of a run)

PATTERN_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9@._:*?-]{0,78}\.service')
UNIT_RE = re.compile(r'[A-Za-z0-9@._:-]{1,120}\.service')
LOG_RE = re.compile(r'/[A-Za-z0-9._/-]{1,200}')
RATIO_RE = re.compile(rb'\[(\d{1,9})/(\d{1,9})\]')
OWN_UNITS = ('pisot-node.service',)
TAIL_BYTES = 64 * 1024
# The time left is shown only when the progress has gone on for a while at a steady pace.
ETA_MIN_SPAN = 600.0
ETA_MIN_STEPS = 3


class Refused(Exception):
    """The settings cannot be used; starting again would not help."""


def log(msg):
    print(f'[foreign] {msg}', flush=True)


def check_pattern(pattern):
    if not PATTERN_RE.fullmatch(pattern or ''):
        raise Refused('PISOT_TEST_FOREIGN must be a unit name pattern ending in .service: '
                      'letters, digits, @ . _ : - and the wildcards * ?')
    # The node's own service is never the thing to watch, and a pattern that could be it is refused.
    if any(fnmatch.fnmatchcase(own, pattern) for own in OWN_UNITS) or pattern.startswith(('pisot', '*', '?')):
        raise Refused(f'{pattern!r} could match the node\'s own units')


def sh(argv, timeout=20):
    """stdout of a read-only command, '' if it fails or is missing."""
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return ''
    return p.stdout if p.returncode == 0 else ''


def read_int(path):
    try:
        with open(path) as f:
            return int(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def kv_file(path):
    out = {}
    try:
        with open(path) as f:
            for line in f:
                k, _, v = line.partition(' ')
                try:
                    out[k] = int(v.split()[0])
                except (ValueError, IndexError):
                    pass
    except OSError:
        pass
    return out


def io_totals(path):
    """(bytes read, bytes written) over every device in io.stat, or (None, None)."""
    r = w = 0
    found = False
    try:
        with open(path) as f:
            for line in f:
                for k, v in re.findall(r'\b(rbytes|wbytes)=(\d+)', line):
                    found = True
                    if k == 'rbytes':
                        r += int(v)
                    else:
                        w += int(v)
    except OSError:
        return None, None
    return (r, w) if found else (None, None)


class Systemd:
    """The questions asked of systemd. Replaced in tests."""

    def __init__(self, systemctl='systemctl', cgroup_root='/sys/fs/cgroup'):
        self.systemctl = list(systemctl) if isinstance(systemctl, (list, tuple)) else [systemctl]
        self.root = cgroup_root

    def active(self, pattern):
        """Names of the running units that match the pattern."""
        out = sh([*self.systemctl, 'list-units', '--type=service', '--state=active,activating,reloading',
                  '--plain', '--no-legend', '--no-pager', pattern])
        names = [ln.split()[0] for ln in out.splitlines() if ln.split()]
        return sorted(n for n in names if UNIT_RE.fullmatch(n) and fnmatch.fnmatchcase(n, pattern))

    def cgroup(self, unit):
        path = sh([*self.systemctl, 'show', '-p', 'ControlGroup', '--value', unit]).strip()
        if not path.startswith('/') or '..' in path:
            return None
        return self.root + path

    def result(self, unit):
        """(Result, ExecMainStatus) of a unit systemd still remembers, else (None, None)."""
        out = sh([*self.systemctl, 'show', '-p', 'Result', '-p', 'ExecMainStatus', '-p', 'LoadState', unit])
        got = dict(ln.partition('=')[::2] for ln in out.splitlines())
        if got.get('LoadState') != 'loaded':
            return None, None
        try:
            status = int(got.get('ExecMainStatus', ''))
        except ValueError:
            status = None
        return got.get('Result') or None, status


def sample_units(sd, units):
    """Totals over the running units' cgroups: cpu microseconds, memory, tasks, io bytes."""
    tot = {'cpu_usec': 0, 'mem': 0, 'pids': 0, 'rbytes': 0, 'wbytes': 0}
    seen = {k: False for k in tot}
    for u in units:
        cg = sd.cgroup(u)
        if not cg:
            continue
        for key, val in (('cpu_usec', kv_file(os.path.join(cg, 'cpu.stat')).get('usage_usec')),
                         ('mem', read_int(os.path.join(cg, 'memory.current'))),
                         ('pids', read_int(os.path.join(cg, 'pids.current')))):
            if val is not None:
                tot[key] += val
                seen[key] = True
        r, w = io_totals(os.path.join(cg, 'io.stat'))
        if r is not None:
            tot['rbytes'] += r
            tot['wbytes'] += w
            seen['rbytes'] = seen['wbytes'] = True
    return {k: (v if seen[k] else None) for k, v in tot.items()}


def read_ratio(path):
    """(done, total) from the last [done/total] in the end of the file, or None."""
    try:
        with open(path, 'rb') as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - TAIL_BYTES))
            tail = f.read()
    except OSError:
        return None
    found = RATIO_RE.findall(tail)
    if not found:
        return None
    done, total = (int(x) for x in found[-1])
    return (done, total) if 0 <= done <= total and total > 0 else None


class Progress:
    """The log's [done/total] over time, and an estimate of the time left that is only given when
    the count has risen at least ETA_MIN_STEPS times over at least ETA_MIN_SPAN seconds, and the
    pace of the later half is within half to double of the earlier half."""

    def __init__(self):
        self.points = []            # (time, done) each time done changed
        self.total = None

    def add(self, now, done, total):
        if total != self.total:
            self.points, self.total = [], total
        if not self.points or done != self.points[-1][1]:
            self.points.append((now, done))

    def eta(self, now):
        pts = self.points
        if len(pts) < ETA_MIN_STEPS + 1 or pts[-1][0] - pts[0][0] < ETA_MIN_SPAN or self.total is None:
            return None
        done = pts[-1][1]
        if done >= self.total:
            return None
        mid = len(pts) // 2

        def rate(a, b):
            dt = pts[b][0] - pts[a][0]
            return (pts[b][1] - pts[a][1]) / dt if dt > 0 else 0
        early, late = rate(0, mid), rate(mid, len(pts) - 1)
        if early <= 0 or late <= 0 or not 0.5 <= late / early <= 2:
            return None
        whole = (pts[-1][1] - pts[0][1]) / (pts[-1][0] - pts[0][0])
        return int((self.total - done) / whole)


class Run:
    def __init__(self, a, env, sd):
        self.a, self.env, self.sd = a, env, sd
        self.stop = None

    def on_signal(self, signum, frame=None):
        if self.stop is None:
            self.stop = signum
            log(f'asked to stop watching ({signal.Signals(signum).name}); the program is left running')

    def settings(self):
        e = self.env
        pattern = e.get('PISOT_TEST_FOREIGN', '')
        check_pattern(pattern)
        for name in ('PISOT_TEST_FOREIGN_GAP', 'PISOT_TEST_FOREIGN_WAIT'):
            if e.get(name) and not re.fullmatch(r'[1-9][0-9]{0,6}', e[name]):
                raise Refused(f'{name} must be a whole number of seconds')
        logpath = e.get('PISOT_TEST_FOREIGN_LOG', '')
        if logpath and not (LOG_RE.fullmatch(logpath) and '..' not in logpath):
            raise Refused('PISOT_TEST_FOREIGN_LOG must be an absolute path (letters, digits, . _ / -; no ..)')
        return pattern, int(e.get('PISOT_TEST_FOREIGN_GAP') or 120), int(e.get('PISOT_TEST_FOREIGN_WAIT') or 1800), logpath

    def main(self):
        for s in (signal.SIGTERM, signal.SIGINT, signal.SIGUSR1):
            signal.signal(s, self.on_signal)
        a = self.a
        try:
            pattern, gap, wait, logpath = self.settings()
        except Refused as e:
            log(f'refused: {e}')
            return 2
        run_dir = os.path.abspath(a.run_dir)
        # A watch puts a program on the dashboard, so it needs the plain-English description that
        # says what the program is doing (cluster/run_about.py, refusal): no description, no box.
        why = run_about.refusal(os.path.join(run_dir, 'run.json'),
                                self.env.get('PISOT_TEST_RUN_ID') or os.path.basename(run_dir), self.env)
        if why:
            log(f'refused: {why}')
            return 2
        os.makedirs(run_dir, exist_ok=True)
        self.write_run_file(run_dir, pattern, logpath)
        log(f'watching units {pattern}; the gap that ends it is {gap} s'
            + (f'; progress from {os.path.basename(logpath)}' if logpath else ''))
        start = time.time()
        first_seen = None
        last_active = None
        last_unit = None
        prev = None                 # (time, cpu_usec, rbytes, wbytes)
        peak = cores = 0.0
        cpu_sec = 0.0
        prog = Progress()
        last_log = 0.0
        ticks = 0
        stages = {}
        while True:
            now = time.time()
            units = self.sd.active(pattern)
            ticks += 1
            if units:
                if first_seen is None:
                    first_seen = now
                    log(f'found {", ".join(units[:3])}')
                last_active, last_unit = now, units[0]
            m = sample_units(self.sd, units) if units else {}
            rates = {}
            if units and m.get('cpu_usec') is not None:
                if prev and now > prev[0] and m['cpu_usec'] >= prev[1]:
                    cores = (m['cpu_usec'] - prev[1]) / 1e6 / (now - prev[0])
                    cpu_sec += (m['cpu_usec'] - prev[1]) / 1e6
                    peak = max(peak, cores)
                    for k, i in (('read_bps', 2), ('write_bps', 3)):
                        cur = m.get('rbytes' if i == 2 else 'wbytes')
                        if cur is not None and prev[i] is not None and cur >= prev[i]:
                            rates[k] = int((cur - prev[i]) / (now - prev[0]))
                prev = (now, m['cpu_usec'], m.get('rbytes'), m.get('wbytes'))
            elif not units:
                prev, cores = None, 0.0
            ratio = read_ratio(logpath) if logpath else None
            if ratio:
                prog.add(now, *ratio)
            if self.stop is not None:
                result = 'stopped'
            elif units:
                result = 'running'
            elif first_seen is None:
                result = 'waiting'
            elif now - last_active >= gap:
                result = 'ended'
            else:
                result = 'between'      # none running just now; may be between steps
            if first_seen is None and now - start >= wait and result == 'waiting':
                result = 'never'
            stages = {
                'work': 'foreign', 'result': result,
                'units': len(units),
                'sec': int(now - (first_seen or start)), 'watching_sec': int(now - start),
                'cores': round(cores, 2), 'peak_cores': round(peak, 2), 'cpu_sec': int(cpu_sec),
                'mem_bytes': m.get('mem'), 'pids': m.get('pids'),
                'ticks': ticks, 'updated_ts': int(now),
            }
            stages.update(rates)
            if ratio:
                stages.update(done=ratio[0], total=ratio[1])
                eta = prog.eta(now)
                if eta is not None:
                    stages['eta_sec'] = eta
            self.save(os.path.join(run_dir, 'stages.json'), stages)
            # Which unit it is stays in the run folder (the report reads it); the status feed is public.
            self.save(os.path.join(run_dir, 'watch.json'), {
                'pattern': pattern, 'units': [self.safe_unit(u) for u in units[:5]],
                'last_unit': self.safe_unit(last_unit), 'log': logpath})
            if now - last_log >= 60:
                last_log = now
                log(f'{result}: {len(units)} unit(s), {cores:.1f} cores'
                    + (f', {ratio[0]}/{ratio[1]}' + (f', about {stages["eta_sec"]} s left' if 'eta_sec' in stages else '')
                       if ratio else ''))
            if self.stop is not None:
                self.finish(run_dir, stages, 'stopped', None, None)
                return 75
            if result in ('ended', 'never'):
                rc = self.ended(run_dir, stages, last_unit, result)
                return rc
            time.sleep(a.tick)

    def ended(self, run_dir, stages, last_unit, result):
        if result == 'never':
            log('no matching unit started, so there was nothing to watch')
            self.finish(run_dir, stages, 'never', None, None)
            return 0
        res, status = self.sd.result(last_unit) if last_unit else (None, None)
        log('the watched program ended' + (f': {res}, exit status {status}' if res else ' (result unknown)'))
        self.finish(run_dir, stages, 'ended', res, status)
        return 0

    def finish(self, run_dir, stages, result, res, status):
        stages = dict(stages, result=result, units=0, cores=0.0, updated_ts=int(time.time()))
        if res:
            stages['unit_result'] = res
        if status is not None:
            stages['exit_status'] = status
        self.save(os.path.join(run_dir, 'stages.json'), stages)

    @staticmethod
    def safe_unit(name):
        return re.sub(r'[^A-Za-z0-9._@:-]', '', name or '')[:60]

    def write_run_file(self, run_dir, pattern, logpath):
        """run.json, which the status feed reads for the dashboard's box. A watch has no cells.
        A restart keeps the first start time."""
        path = os.path.join(run_dir, 'run.json')
        run_id = self.env.get('PISOT_TEST_RUN_ID') or os.path.basename(run_dir)
        info = {'v': 1, 'run_id': run_id, 'work': 'foreign', 'shared': False, 'cells': [], 't_min': 1, 't_max': 0,
                'program': pattern, 'started_ts': int(time.time())}
        for key, name in (('kind', 'PISOT_TEST_KIND'), ('by', 'PISOT_TEST_BY')):
            v = self.env.get(name, '').strip()
            if re.fullmatch(r'[A-Za-z0-9._-]{1,24}', v):
                info[key] = v
        about = run_about.decode(self.env.get(run_about.ENV))
        if about:
            info['about'] = about
        try:
            with open(path) as f:
                old = json.load(f)
            if old.get('run_id') == run_id and old.get('started_ts'):
                info['started_ts'] = int(old['started_ts'])
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        self.save(path, info)

    @staticmethod
    def save(path, obj):
        try:
            with open(path + '.tmp', 'w') as f:
                json.dump(obj, f, indent=1)
            os.replace(path + '.tmp', path)
        except OSError:
            pass


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--run-dir', required=True, help='the run folder: run.json and stages.json go here')
    ap.add_argument('--tick', type=float, default=float(os.environ.get('PISOT_FOREIGN_TICK') or 15))
    ap.add_argument('--systemctl', default='systemctl')
    ap.add_argument('--cgroup-root', default='/sys/fs/cgroup')
    a = ap.parse_args(argv)
    return Run(a, dict(os.environ), Systemd(a.systemctl, a.cgroup_root)).main()


if __name__ == '__main__':
    sys.exit(main())
