"""How much of a node's CPU is used outside the node's own service: "unmanaged activity".

The dashboard decides a node is idle when the harness has no tasks running on it. A program
somebody started by hand, such as a Lean build, is invisible to that rule, so a node working
flat out showed as idle. This measures the difference, from two numbers the kernel keeps:

    unmanaged cores = (CPU time of the whole machine - CPU time of the node's own service)
                      per second of wall time

The node's own service (pisot-node.service) holds the worker, the searches it starts, the
status feed and every other harness process, so nothing needs listing. Anything else counts.

* Whole-machine busy time is user + nice + system + irq + softirq from /proc/stat. Steal is
  left out, so a busy neighbour on a shared cloud host cannot look like our own activity.
  Guest time is already inside user.
* The service's time is `usage_usec` in its cgroup's cpu.stat (cgroup v2, which counts every
  process under it).
* The node's own cgroup must be a `pisot*.service`, or PISOT_HARNESS_CGROUP names it (a path
  under /sys/fs/cgroup). Otherwise there is no telling harness from other work, and the answer
  is "unknown", never a guess.

The answer is `state` busy, none or unknown, plus `cores` (the last 2 minutes' mean), `since_ts`
(when it was noticed, which is up to 2 minutes after it began) and how many times it changed. It carries no unit names, paths or command lines: the feed is public.

Turning on takes the last 2 minutes' mean at or above max(1 core, 5% of the cores). Turning
off takes the last 5 minutes' mean below half of that. A short program does not flicker the
page, and housekeeping that lasts a few minutes shows for a few minutes, which is true.

Standard library only.
"""
import os
from collections import deque

SECTION = 'cpu'
FAST_SEC, SLOW_SEC = 120.0, 300.0
MIN_SPAN_SEC = 60.0          # no verdict before this much history
KEEP_EVERY_SEC = 2.0         # one sample per tick would be 300 numbers a minute for nothing


def read_host_busy(stat='/proc/stat', clk_tck=None):
    """Seconds of CPU the whole machine has been busy with (steal, idle and iowait left out)."""
    clk_tck = clk_tck or os.sysconf('SC_CLK_TCK')
    try:
        with open(stat) as f:
            parts = f.readline().split()
        if parts and parts[0] == SECTION:
            v = [int(x) for x in parts[1:]]
            user, nice, system = v[0], v[1], v[2]
            irq = v[5] if len(v) > 5 else 0
            softirq = v[6] if len(v) > 6 else 0
            return (user + nice + system + irq + softirq) / clk_tck
    except (OSError, ValueError, IndexError):
        pass
    return None


def own_cgroup(self_cgroup='/proc/self/cgroup', root='/sys/fs/cgroup', override=''):
    """The directory of this process's service cgroup (v2), or None when it cannot be told."""
    path = override.strip()
    if not path:
        try:
            with open(self_cgroup) as f:
                lines = f.read().splitlines()
        except OSError:
            return None
        v2 = [ln for ln in lines if ln.startswith('0::')]
        if len(v2) != 1:
            return None
        path = v2[0][3:]
        unit = os.path.basename(path.rstrip('/'))
        if not (unit.startswith('pisot') and unit.endswith('.service')):
            return None
    d = os.path.join(root, path.strip('/'))
    return d if os.path.isfile(os.path.join(d, 'cpu.stat')) else None


def read_cgroup_cpu(directory):
    """Seconds of CPU used by everything in the cgroup, or None."""
    try:
        with open(os.path.join(directory, 'cpu.stat')) as f:
            for line in f:
                if line.startswith('usage_usec '):
                    return int(line.split()[1]) / 1e6
    except (OSError, ValueError, IndexError):
        pass
    return None


class Meter:
    def __init__(self, vcpus, stat='/proc/stat', self_cgroup='/proc/self/cgroup',
                 root='/sys/fs/cgroup', override=None, clk_tck=None):
        self.vcpus = max(1, int(vcpus))
        self.stat, self.self_cgroup, self.root, self.clk_tck = stat, self_cgroup, root, clk_tck
        self.override = os.environ.get('PISOT_HARNESS_CGROUP', '') if override is None else override
        self.samples = deque()          # (time, host seconds, service seconds)
        self.state, self.since, self.flips = 'unknown', None, 0
        self.on_cores = max(1.0, 0.05 * self.vcpus)
        self.off_cores = 0.5 * self.on_cores

    def _mean(self, now, window):
        """Mean unmanaged cores over the last `window` seconds, or None if there is too little."""
        if len(self.samples) < 2:
            return None
        newest = self.samples[-1]
        oldest = self.samples[0]
        for s in self.samples:
            if s[0] >= now - window:
                oldest = s
                break
        span = newest[0] - oldest[0]
        if span < MIN_SPAN_SEC:
            return None
        busy = (newest[1] - oldest[1]) - (newest[2] - oldest[2])
        return max(0.0, busy / span)

    def sample(self, now):
        """Take one reading. Returns {'state', 'cores', 'since_ts', 'flips'}."""
        host = read_host_busy(self.stat, self.clk_tck)
        cg = own_cgroup(self.self_cgroup, self.root, self.override)
        own = read_cgroup_cpu(cg) if cg else None
        if host is None or own is None:
            self.samples.clear()
            self.state, self.since = 'unknown', None
            return self.report(None)
        if self.samples and (own < self.samples[-1][2] or host < self.samples[-1][1]):
            self.samples.clear()        # the service restarted: its counter began again
        if not self.samples or now - self.samples[-1][0] >= KEEP_EVERY_SEC:
            self.samples.append((now, host, own))
        while self.samples and self.samples[0][0] < now - SLOW_SEC - KEEP_EVERY_SEC:
            self.samples.popleft()
        fast, slow = self._mean(now, FAST_SEC), self._mean(now, SLOW_SEC)
        if self.state == 'busy':
            if slow is not None and slow < self.off_cores:
                self.state, self.since = 'none', None
                self.flips += 1
        else:
            if fast is not None and fast >= self.on_cores:
                self.state, self.since = 'busy', int(now)
                self.flips += 1
            elif fast is None:
                self.state = 'unknown'
            else:
                self.state = 'none'
        return self.report(fast)

    def report(self, fast):
        return {'state': self.state,
                'cores': round(fast, 1) if fast is not None else None,
                'since_ts': self.since,
                'flips': self.flips}
