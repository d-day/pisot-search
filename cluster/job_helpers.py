#!/usr/bin/env python3
"""Zero-dependency helpers for custom program jobs and work-list jobs (docs/JOBS.md).

Import from any script in the repository (or inside a program job via `{code}/cluster`):

  import os, sys
  sys.path.insert(0, os.path.join(os.environ.get('PISOT_CODE', '.'), 'cluster'))
  from job_helpers import DashboardFeed, ProgressReporter, StopFlag, WorkItem

Provides:
  * StopFlag          graceful SIGTERM/SIGINT/SIGUSR1 handling (exit 75 on stop)
  * WorkItem          read `{item}` payload, write atomic `{item_out}/result.json` with `"complete": true`
  * DashboardFeed     atomic updates to `run.json`, `stages.json`, `ckpt/`, and `results.jsonl`
  * ProgressReporter  60 s progress lines with rate and conservative ETA
"""
import json
import os
import signal
import sys
import time

EXIT_STOPPED = 75
# Conservative ceiling for inline DynamoDB result records (real item limit is 400 KB).
MAX_INLINE_RESULT_BYTES = 300_000


def atomic_write_json(path, obj):
    """Write JSON via a sibling temporary file and atomic replace."""
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = f'{path}.{os.getpid()}.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)


def append_jsonl(path, obj):
    """Append one JSON line and flush it immediately (BREADCRUMBS)."""
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, 'a', encoding='utf-8') as f:
        f.write(json.dumps(obj, sort_keys=True) + '\n')
        f.flush()


class StopFlag:
    """Catch stop signals so a job can checkpoint partial work and exit 75."""

    def __init__(self, install=True):
        self.signum = None
        if install:
            self.install()

    def install(self):
        for name in ('SIGTERM', 'SIGINT', 'SIGUSR1'):
            sig = getattr(signal, name, None)
            if sig is not None:
                try:
                    signal.signal(sig, self._handle)
                except ValueError:
                    pass

    def _handle(self, signum, _frame):
        if self.signum is None:
            self.signum = signum

    @property
    def requested(self):
        return self.signum is not None

    def exit_if_stopped(self):
        if self.requested:
            sys.exit(EXIT_STOPPED)


class WorkItem:
    """Contract wrapper for one item in a work-list job (`docs/WORK_LIST_JOBS.md`)."""

    def __init__(self, item_path, out_dir, item_id='', attempt=1, workers=1):
        self.item_path = item_path
        self.out_dir = out_dir
        self.item_id = item_id or os.environ.get('PISOT_ITEM_ID', '')
        self.attempt = int(attempt or os.environ.get('PISOT_ITEM_ATTEMPT') or 1)
        self.workers = int(workers or os.environ.get('PISOT_WORKERS') or (os.cpu_count() or 1))
        with open(item_path, encoding='utf-8') as f:
            self.payload = json.load(f)

    @classmethod
    def from_args(cls, item_path, out_dir, workers=None):
        return cls(item_path, out_dir, workers=workers)

    def complete(self, summary=None, *, max_bytes=MAX_INLINE_RESULT_BYTES):
        """Write `{item_out}/result.json` with `"complete": true` atomically.
        Raises ValueError if the JSON exceeds `max_bytes`."""
        data = dict(summary or {})
        data['complete'] = True
        encoded = json.dumps(data, sort_keys=True).encode('utf-8')
        if len(encoded) > max_bytes:
            raise ValueError(
                f'result.json is {len(encoded)} bytes (limit {max_bytes}); '
                'write bulky data to separate files in {item_out} and keep result.json a small summary'
            )
        os.makedirs(self.out_dir, exist_ok=True)
        path = os.path.join(self.out_dir, 'result.json')
        atomic_write_json(path, data)
        return path


class ProgressReporter:
    """Emit periodic progress lines (default every 60 s) with rate and ETA."""

    def __init__(self, total, interval_sec=60.0, label='progress', stream=None, clock=time.monotonic):
        self.total = int(total)
        self.interval_sec = float(interval_sec)
        self.label = label
        self.stream = stream if stream is not None else sys.stdout
        self.clock = clock
        self.started_at = clock()
        self.last_at = self.started_at

    def maybe_log(self, done, extra='', force=False):
        now = self.clock()
        if not force and now - self.last_at < self.interval_sec:
            return False
        self.last_at = now
        elapsed = max(0.0, now - self.started_at)
        rate = done / elapsed if done > 0 and elapsed > 0 else 0.0
        rem = max(0, self.total - done)
        eta = f'{rem / rate:.0f} s' if rate > 0 and rem > 0 else ('0 s' if rem == 0 else '?')
        tail = f' | {extra}' if extra else ''
        print(f'[{self.label}] {done}/{self.total} done, elapsed {elapsed:.1f} s, eta {eta}{tail}',
              file=self.stream, flush=True)
        return True


class DashboardFeed:
    """Write the dashboard test-run files (`run.json`, `stages.json`, `ckpt/`, `results.jsonl`)
    next to `PISOT_OUT` when running inside a program job. Safe no-op outside a program job.

    `results.jsonl` holds one row per finished cell, passed or failed. A failed cell's row says `"ok": false`:
    the page draws a cell red only when it has a row and is in `failed_cells`. A restart reads the rows back,
    and a cell that starts again loses its old row, because the page never shows a cell with a row as active.

    `sampled=True` marks a program that only samples cells (e.g. a sampler, or windows of a cell):
    `run.json`, `stages.json` and every results row say `sampled`, so the dashboard draws the cells as dots
    and never as searched coverage (AGENTS.md, `CELL-VISIBLE-KIND`)."""

    def __init__(self, out_dir=None, cells=(), total_steps=0, run_dir=None, clock=time.monotonic,
                 sampled=False):
        self.clock = clock
        self.sampled = bool(sampled)
        self.started_at = clock()
        self.cells = [tuple(c) for c in cells]
        self.total_steps = int(total_steps)
        self.done_steps = 0
        self.failed_steps = 0
        self.cells_done = set()
        self.failed_cells = set()
        self._step_times = []
        self._rows = {}             # this run's cells with a row in results.jsonl: {cell: row}
        if run_dir is not None:
            self.run_dir = run_dir
        else:
            out = out_dir or os.environ.get('PISOT_OUT', '')
            cand = os.path.dirname(os.path.abspath(out)) if out else ''
            self.run_dir = cand if cand and os.path.isfile(os.path.join(cand, 'program.json')) else None
        if self.run_dir and self.cells:
            self._register_cells()
            self._restore_rows()

    @property
    def enabled(self):
        return self.run_dir is not None

    def _register_cells(self):
        path = os.path.join(self.run_dir, 'run.json')
        try:
            with open(path, encoding='utf-8') as f:
                info = json.load(f)
        except (OSError, ValueError):
            info = {'v': 1, 'work': 'program'}
        ts = [int(c[1]) for c in self.cells]
        info['work'] = 'program'
        if self.sampled:
            info['sampled'] = True
        info['cells'] = [[c[0], int(c[1]), int(c[2]), int(c[3])] for c in self.cells]
        if ts:
            info['t_min'], info['t_max'] = min(ts), max(ts)
        try:
            atomic_write_json(path, info)
        except OSError:
            pass

    def _results_path(self):
        return os.path.join(self.run_dir, 'results.jsonl')

    def _read_rows(self):
        """[(line, cell or None, row)] of results.jsonl; a line that is not a cell's row has no cell."""
        out = []
        try:
            with open(self._results_path(), encoding='utf-8') as f:
                lines = f.read().split('\n')
        except (OSError, ValueError):
            return out
        for line in lines:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                cell = (row['case'], int(row['t']), int(row['delta']), int(row['L']))
            except (ValueError, KeyError, TypeError):
                row = cell = None
            out.append((line, cell, row))
        return out

    def _restore_rows(self):
        """After a restart: the cells an earlier start finished are done or failed until they start again."""
        mine = set(self.cells)
        for _line, cell, row in self._read_rows():
            if cell in mine:
                self._note_row(cell, row)

    def _note_row(self, cell, row):
        self._rows[cell] = row
        name = '%s|%d|%d|%d' % cell
        if row.get('ok') is False:
            self.cells_done.discard(cell)
            self.failed_cells.add(name)
        else:
            self.failed_cells.discard(name)
            self.cells_done.add(cell)

    def _drop_row(self, cell):
        """Take a cell's row out of results.jsonl (atomic replace; every other line is kept as it is)."""
        if cell not in self._rows:
            return
        keep = [line for line, c, _row in self._read_rows() if c != cell]
        path = self._results_path()
        tmp = f'{path}.{os.getpid()}.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            f.write(''.join(line + '\n' for line in keep))
        os.replace(tmp, path)
        del self._rows[cell]
        self.cells_done.discard(cell)
        self.failed_cells.discard('%s|%d|%d|%d' % cell)

    def _ckpt_path(self, cell):
        case, t, delta, L = cell
        return os.path.join(self.run_dir, 'ckpt', f'split_{case}_{t}_{delta}_{L}.json')

    def start_cell(self, cell):
        if not self.run_dir:
            return
        case, t, delta, L = cell
        try:
            self._drop_row((case, int(t), int(delta), int(L)))
            atomic_write_json(self._ckpt_path(cell), {
                'case': case, 't': int(t), 'delta': int(delta), 'L': int(L),
                'subtasks_done': 0, 'queue': [1],
            })
        except OSError:
            pass

    def finish_cell(self, cell, ok=True, extra=None):
        """The cell has ended: one row in results.jsonl (`"ok": false` if it failed), and its checkpoint goes."""
        if not self.run_dir:
            return
        case, t, delta, L = cell
        key = (case, int(t), int(delta), int(L))
        row = {'case': case, 't': int(t), 'delta': int(delta), 'L': int(L), 'survivors': []}
        if self.sampled:
            row['sampled'] = True
        if extra:
            row.update(extra)
        if not ok:
            row['ok'] = False
        try:
            self._drop_row(key)
            append_jsonl(self._results_path(), row)
        except OSError:
            pass
        self._note_row(key, row)
        try:
            os.remove(self._ckpt_path(cell))
        except OSError:
            pass

    def record_step(self, duration_sec, ok=True):
        if ok:
            self.done_steps += 1
            self._step_times.append(max(0.0, float(duration_sec)))
        else:
            self.failed_steps += 1

    def update(self, now='', now_sec=0.0, result='running', shared_cells=()):
        if not self.run_dir:
            return
        elapsed = max(0.0, self.clock() - self.started_at)
        left = max(0, self.total_steps - self.done_steps - self.failed_steps)
        eta = 0
        if result == 'running' and self._step_times and left > 0:
            mean = sum(self._step_times) / len(self._step_times)
            if now_sec < mean:
                eta = round(left * mean - now_sec, 1)
        data = {
            'work': 'program',
            'total': self.total_steps,
            'done': self.done_steps,
            'failed': self.failed_steps,
            'cells': len(self.cells),
            'cells_done': len(self.cells_done),
            'failed_cells': sorted(self.failed_cells),
            'now': str(now)[:40],
            'now_sec': round(max(0.0, float(now_sec)), 1),
            'sec': round(elapsed, 1),
            'eta_sec': eta,
            'result': result,
        }
        if shared_cells:
            data['shared_cells'] = list(shared_cells)
        if self.sampled:
            data['sampled'] = True
        try:
            atomic_write_json(os.path.join(self.run_dir, 'stages.json'), data)
        except OSError:
            pass
