"""Where the short walk spends its time: the profiling part of check_run.py.

PISOT_TEST_PROFILE=1 (a test run's --set) wraps each survivor's walk stages in cProfile.
The child process returns a plain stats dict; the parent adds them up per cell and in
total and writes, into the run folder's profile/ directory:

  <case><t>_d<delta>_L<L>.pstats   one per cell (python3 -m pstats FILE)
  total.pstats                     all cells added up
  report.txt                       the top functions, in words

The seconds are inflated: cProfile adds a cost to every call, and the walk makes very
many small ones. Use the shares, not the seconds. Nothing here changes an answer.
"""
import cProfile
import io
import os
import pstats
import time

WRITE_EVERY = 10.0      # seconds between writes while the run goes on
TOP = 30


def profile_from(env):
    """PISOT_TEST_PROFILE=1 (a test run's --set): profile the walk stages."""
    v = env.get('PISOT_TEST_PROFILE', '').strip()
    if v not in ('', '0', '1'):
        raise SystemExit(f'ERROR: PISOT_TEST_PROFILE must be 0 or 1, not {v!r}')
    return v == '1'


def _short(path):
    """The last two parts of a file path, so no folder of this machine is in the files."""
    if path.startswith(('~', '<')) or not path:
        return path
    parts = path.replace('\\', '/').split('/')
    return '/'.join(parts[-2:])


def child_stats(prof):
    """A profile as a plain dict (picklable) with short file names, or None if empty."""
    if prof is None:
        return None
    stats = pstats.Stats(prof).stats
    if not stats:
        return None

    def key(k):
        return (_short(k[0]), k[1], k[2])
    return {key(f): (cc, nc, tt, ct, {key(c): v for c, v in callers.items()})
            for f, (cc, nc, tt, ct, callers) in stats.items()}


def _add(into, stats):
    for f, st in stats.items():
        into[f] = pstats.add_func_stats(into[f], st) if f in into else st


class _Raw:
    """What pstats.Stats takes besides a file name: an object with create_stats()."""

    def __init__(self, stats):
        self.stats = stats

    def create_stats(self):
        pass


def _stats(raw, stream=None):
    return pstats.Stats(_Raw(dict(raw)), stream=stream)


class Profiles:
    """The sum of the survivors' profiles, per cell and in total."""

    def __init__(self, run_dir):
        self.dir = os.path.join(run_dir, 'profile')
        self.cells, self.total = {}, {}
        self.n_cell, self.n = {}, 0
        self.last = 0.0
        self.dirty = False

    def add(self, cell, stats):
        if not stats:
            return
        _add(self.cells.setdefault(cell, {}), stats)
        _add(self.total, stats)
        self.n_cell[cell] = self.n_cell.get(cell, 0) + 1
        self.n += 1
        self.dirty = True

    def maybe_write(self):
        if self.dirty and time.time() - self.last >= WRITE_EVERY:
            self.write()

    def write(self):
        self.last = time.time()
        if not self.n:
            return
        os.makedirs(self.dir, exist_ok=True)
        for cell, raw in self.cells.items():
            _write(os.path.join(self.dir, '%s%d_d%d_L%d.pstats' % cell), raw)
        _write(os.path.join(self.dir, 'total.pstats'), self.total)
        tmp = os.path.join(self.dir, 'report.txt.tmp')
        with open(tmp, 'w') as f:
            f.write(self.report())
        os.replace(tmp, os.path.join(self.dir, 'report.txt'))
        self.dirty = False

    def report(self):
        out = [f'Profile of the walk stages: {self.n} survivors in {len(self.cells)} cells.',
               'cProfile makes every call slower, so read the shares, not the seconds.',
               'Survivors finished before a resume are not in it.',
               'Cells are not weighted by their size; the per-cell files can be.', '']
        for sort in ('tottime', 'cumulative'):
            buf = io.StringIO()
            _stats(self.total, buf).sort_stats(sort).print_stats(TOP)
            out += [f'== top {TOP} by {sort} ==', buf.getvalue().strip('\n'), '']
        return '\n'.join(out)


def _write(path, raw):
    tmp = path + '.tmp'
    _stats(raw).dump_stats(tmp)
    os.replace(tmp, path)


class Recorder:
    """In the child: one profile per survivor, switched on around the walk stages."""

    def __init__(self):
        self.prof = cProfile.Profile()
        self.on = False

    def enter(self):
        if not self.on:                 # a stage inside a stage is already counted
            self.on = True
            self.prof.enable()
            return True
        return False

    def leave(self, entered):
        if entered:
            self.prof.disable()
            self.on = False
