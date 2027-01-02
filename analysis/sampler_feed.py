"""The dashboard's cell feed for the Sounding (tree sampler), docs/SOUNDING.md.

A job that samples cells must show each cell as it is touched (AGENTS.md, CELL-VISIBLE). The dashboard
reads the same four files for every program run (muse-resume/pipeline/watch_status.py), written next to
{out} like rust/certsearch/suite.py does:

  run.json      the cells of the run: one quadrant (case, t, delta, L) for each of the four cases of each (t, L)
  ckpt/         one file for a quadrant being sampled now: the dashboard draws it as active
  results.jsonl one row for a finished quadrant, which turns it to done
  stages.json   the box: cells done of all, the cell now, time, ETA, the verdict

`sampled: true` in run.json and stages.json tells the page to draw this run's cells as sampled (dots), never
as searched: a sampled cell is evidence about tree size, not coverage. Each results row carries
`sampled: true` too, so nothing that reads rows can take one for a search.

A failure to write is ignored: the feed must never fail a run.
"""
import json
import os
import threading
import time

CASES = [("A", 0), ("A", 1), ("B", 0), ("B", 1)]
FEED_SEC = 10  # a checkpoint file older than 15 minutes counts as idle, so refresh well inside that
# The marks a program run shows (docs/dashboard/checkpoint.js, SHOWS_KEYS); the same as rust/certsearch/suite.py.
SHOWS = {"action_marks": False, "event_key": False, "frozen_mark": False, "peak_band": False,
         "survivor_marks": False, "counts_steps": True}


def write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f)
    os.replace(tmp, path)


class SamplerFeed:
    """Files for one run. `units` is the list of (t, L) cells in the order they are sampled."""

    def __init__(self, folder, units, t0=None):
        self.dir, self.units = folder, list(units)
        self.t0 = t0 if t0 is not None else time.time()
        self.cells = [(c, t, d, L) for t, L in self.units for c, d in CASES]
        self.lock = threading.Lock()
        self.finished = set()       # quadrants with a results row
        self.units_done = 0
        self.now, self.since, self.result = "", 0.0, "building"
        self.took = []              # seconds per finished unit, for the ETA
        self.stop = threading.Event()
        self.beat = None

    # -- life of the run -------------------------------------------------------------------------------
    def start(self, result="building"):
        with self.lock:
            self.result = result
            try:
                os.makedirs(os.path.join(self.dir, "ckpt"), exist_ok=True)
                path = os.path.join(self.dir, "run.json")
                try:
                    with open(path) as f:
                        info = json.load(f)
                except (OSError, ValueError):
                    info = {}
                info.update(work="program", cells=[list(c) for c in self.cells], v=1, shared=False,
                            sampled=True, t_min=min(t for t, _ in self.units),
                            t_max=max(t for t, _ in self.units))
                info.setdefault("run_id", os.path.basename(self.dir))
                write_json(path, info)
                self.finished = self._rows_written()
            except (OSError, ValueError):
                pass
        self.write()

    def heartbeat(self):
        """Refresh the files every FEED_SEC so a long quadrant is not read as idle."""
        def loop():
            while not self.stop.wait(FEED_SEC):
                self.write()
        self.beat = threading.Thread(target=loop, daemon=True)
        self.beat.start()

    def finish(self, result):
        self.stop.set()
        with self.lock:
            self.now, self.result = "", result
        self.write()

    # -- one quadrant ----------------------------------------------------------------------------------
    def begin(self, t, L, case, delta):
        with self.lock:
            self.now, self.since = "t%d-L%d" % (t, L), time.time()
            self.result = "running"
        self._ckpt(case, t, delta, L)
        self.write()

    def done(self, t, L, case, delta, sec=0.0):
        """The quadrant is finished: a results row, and the checkpoint goes."""
        key = (case, t, delta, L)
        with self.lock:
            if key not in self.finished:
                try:
                    row = {"case": case, "t": t, "delta": delta, "L": L, "Q_count": 0,
                           "split": {"nodes_total": 0, "subtasks_done": 1}, "elapsed": round(sec, 3),
                           "survivors": [], "sampled": True, "program": {"steps": ["sample"], "failed": []}}
                    with open(os.path.join(self.dir, "results.jsonl"), "a") as f:
                        f.write(json.dumps(row) + "\n")
                        f.flush()
                    self.finished.add(key)
                except OSError:
                    pass
            try:
                os.remove(self._ckpt_path(case, t, delta, L))
            except OSError:
                pass
        self.write()

    def unit_done(self, t, L, sec):
        with self.lock:
            self.units_done += 1
            self.took.append(sec)
            self.now = ""
        self.write()

    def restore(self, t, L):
        """A (t, L) cell finished by an earlier start: make sure its four quadrants show as done."""
        for c, d in CASES:
            self.done(t, L, c, d)
        with self.lock:
            self.units_done += 1

    # -- files -----------------------------------------------------------------------------------------
    def _ckpt_path(self, case, t, delta, L):
        return os.path.join(self.dir, "ckpt", "split_%s_%d_%d_%d.json" % (case, t, delta, L))

    def _ckpt(self, case, t, delta, L):
        try:
            write_json(self._ckpt_path(case, t, delta, L), {
                "case": case, "t": t, "delta": delta, "L": L, "subtasks_done": 0, "queue": [0],
                "nodes_total": 0, "surv_count": 0, "dead_pisots": 0, "valid_pisots": 0, "stage": {}})
        except OSError:
            pass

    def _rows_written(self):
        out = set()
        try:
            with open(os.path.join(self.dir, "results.jsonl")) as f:
                for line in f:
                    try:
                        r = json.loads(line)
                        out.add((r["case"], r["t"], r["delta"], r["L"]))
                    except (ValueError, KeyError):
                        continue
        except OSError:
            pass
        return out

    def write(self):
        try:
            self._write()
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _write(self):
        with self.lock:
            now = time.time()
            # Keep the live quadrant's checkpoint fresh: it is read as idle after 15 minutes.
            for key in self._active():
                p = self._ckpt_path(*key)
                if os.path.exists(p):
                    os.utime(p, None)
            left = len(self.units) - self.units_done
            now_sec = round(now - self.since, 1) if self.now else 0
            eta = round(left * sum(self.took) / len(self.took)) if self.took and left else 0
            write_json(os.path.join(self.dir, "stages.json"), {
                "work": "program", "total": len(self.units), "done": self.units_done, "failed": 0,
                "failed_steps": [], "failed_cells": [], "cells": len(self.cells),
                "cells_done": len(self.finished), "shared_cells": [], "shows": SHOWS, "sampled": True,
                "now": self.now, "now_sec": now_sec, "sec": round(now - self.t0, 1), "eta_sec": eta,
                "result": self.result})

    def _active(self):
        ck = os.path.join(self.dir, "ckpt")
        try:
            names = os.listdir(ck)
        except OSError:
            return []
        out = []
        for n in names:
            parts = n[len("split_"):-len(".json")].split("_") if n.startswith("split_") and n.endswith(".json") else []
            if len(parts) == 4:
                out.append((parts[0], int(parts[1]), int(parts[2]), int(parts[3])))
        return out
