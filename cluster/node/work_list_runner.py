#!/usr/bin/env python3
"""The claim loop of a work-list job (docs/WORK_LIST_JOBS.md): many nodes, one list of items.

program_job.py calls `ListRunner.run()` instead of starting its program once.  The loop takes
the next free item from the shared list (cluster/work_list.py), runs the job's program on it,
keeps the lease alive while the program runs, and records the answer.  It follows the
"Runner requirements" of docs/SHARED_WORK_LIST.md:

  * require_clock() before the first claim; a skewed or unreadable clock stops the node.
  * Items whose failure count reached the cap are not claimed again; when every item is done or
    capped the list is settled and the loop ends ('done', or 'incomplete' if some are capped).
  * renew whenever due(); stop the program when trusted() is false or renew says the lease is lost.
  * complete=True only when the program exited 0 AND wrote {item_out}/result.json with
    "complete": true; anything else is finish(complete=False): the failure count goes up.
  * finish is repeated for minutes on a transient error, with the result kept.  A permanent
    error (access denied, no table) ends the node's work: retryable() is false for it.
  * a stop request gives every held lease back (release) and ends the loop.

The loop does one item at a time per node; the program uses the node's cores.
"""
import json
import os
import random
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import work_list as wl  # noqa: E402
from piece_store import S3Transient  # noqa: E402

FAIL_CAP = 3                    # failures of one item before the list skips it
MAX_ITEMS = 2000                # a list this size costs about 70,000 write units over its life
IDLE_POLL_S = 15.0              # nothing free to claim (others hold the rest): look again
FINISH_RETRY_S = 600.0          # how long a result is kept and sent again
OUTAGE_PAUSE_S = 5.0
MAX_OUTAGE_S = 900.0            # a table that does not answer for this long ends the node's work


class Refused(Exception):
    """The list cannot run as given; starting again would not help."""


class Failed(Exception):
    """This start failed; a later one may work."""


def parse_items(path):
    """{id: payload} from a JSON-lines file: one {"id": ..., "payload": ...} per line."""
    try:
        with open(path, encoding='utf-8') as f:
            lines = [ln for ln in f.read().splitlines() if ln.strip()]
    except (OSError, UnicodeDecodeError) as e:
        raise Refused(f'cannot read the items file {path}: {e}')
    if not lines:
        raise Refused(f'the items file {path} has no items')
    if len(lines) > MAX_ITEMS:
        raise Refused(f'the items file has {len(lines)} items; the first version takes at most {MAX_ITEMS}')
    items = {}
    for n, line in enumerate(lines, 1):
        try:
            row = json.loads(line)
            item_id = row['id']
            payload = row.get('payload', {})
        except (ValueError, KeyError, AttributeError, TypeError):
            raise Refused(f'items line {n} is not {{"id": ..., "payload": ...}}')
        try:
            wl.check_id('item id', item_id)
        except ValueError as e:
            raise Refused(f'items line {n}: {e}')
        if item_id in items:
            raise Refused(f'items line {n}: id {item_id!r} is given twice')
        items[item_id] = payload
    return items


def make_list(job_id, node, lease_s, env):
    """The WorkList of this job on this node (list id = job id).  No results store: a result must
    fit in a table record in the first version."""
    from piece_store_dynamo import DynamoPieceStore
    store = DynamoPieceStore(host=node, namespace='')
    return wl.WorkList(store, job_id, f'{node}/1', lease_s=lease_s)


class ListRunner:
    """Runs the claim loop.  `spawn(argv_for_item, item_id, attempt)` is given by the caller and
    returns a subprocess-like object (poll, pid); `kill(child)` ends it and everything it started.
    `stop()` returns a truthy value when a stop was asked for."""

    def __init__(self, work, out, run_dir, spawn, kill, stop, log=print, program=None,
                 sleep=time.sleep, clock=time.monotonic, rng=None, tick=1.0, fail_cap=FAIL_CAP,
                 idle_poll=IDLE_POLL_S, finish_retry_s=FINISH_RETRY_S, pause=OUTAGE_PAUSE_S,
                 max_outage_s=MAX_OUTAGE_S, kick=None):
        self.wl, self.out, self.run_dir = work, out, run_dir
        self.spawn, self.kill, self.stop, self.log = spawn, kill, stop, log
        self.program = program or {}
        self.sleep, self.clock = sleep, clock
        self.rng = rng or random.Random()
        self.tick, self.cap, self.idle_poll = tick, fail_cap, idle_poll
        self.finish_retry_s, self.pause, self.max_outage_s = finish_retry_s, pause, max_outage_s
        self.kick = kick or (lambda: None)           # the periodic copy of the output folder
        self.done_here = []                          # items this node finished
        self.failed_here = []
        self.skipped = []
        self.fatal = None

    # ---- table calls that may meet a short outage ---------------------------------
    def _retry(self, what, fn):
        """fn(), asked again after a pause when the error is one asking again can fix, for up to
        max_outage_s.  A permanent error, or an outage that lasts, is raised."""
        t0 = self.clock()
        while True:
            try:
                return fn()
            except wl.ClockSkew:
                raise
            except S3Transient as e:
                if not wl.retryable(e) or self.clock() - t0 > self.max_outage_s:
                    raise
                self.log(f'{what}: the table did not answer ({e!r}); asking again')
                if self.stop():
                    raise
                self.sleep(self.pause)

    # ---- the loop ----------------------------------------------------------------------
    def run(self):
        """'done', 'incomplete' (some items were skipped after {cap} failures), 'stopped', or
        'failed' (self.fatal says why: a skewed clock, access denied, a table that stays silent)."""
        try:
            self.wl.require_clock()
            while True:
                if self.fatal:
                    return 'failed'
                if self.stop():
                    return 'stopped'
                states = self._retry('status', self.wl.status)
                final = [s for s in states.values() if s.state == 'done' or s.failures >= self.cap]
                if len(final) == len(states):
                    skipped = sorted(s.item_id for s in states.values()
                                     if s.state != 'done' and s.failures >= self.cap)
                    self.skipped = skipped
                    return 'incomplete' if skipped else 'done'
                lease = self._take(states)
                if lease is None:
                    self.kick()
                    self.sleep(self.idle_poll)
                    continue
                if self._work(lease) == 'stopped':
                    return 'stopped'
        except wl.ClockSkew as e:
            self.fatal = f'the clock cannot be trusted: {e}'
        except S3Transient as e:
            self.fatal = (f'the table refused this node ({e!r})' if not wl.retryable(e)
                          else f'the table did not answer for {self.max_outage_s:.0f} s ({e!r})')
        return 'failed'

    def _take(self, states):
        cand = [i for i, s in states.items()
                if s.state in ('open', 'expired') and s.failures < self.cap]
        self.rng.shuffle(cand)
        payloads = self.wl.items()
        for item_id in cand:
            if self.stop():
                return None
            lease, _why = self._retry('claim', lambda: self.wl.try_claim(item_id))
            if lease is not None:
                lease.payload = payloads.get(item_id)
                return lease
        return None

    # ---- one item ------------------------------------------------------------------------
    def _work(self, lease):
        item_id, attempt = lease.item_id, lease.attempt
        item_out = os.path.join(self.out, item_id, str(attempt))
        os.makedirs(item_out, exist_ok=True)
        os.makedirs(os.path.join(self.run_dir, 'items'), exist_ok=True)
        item_file = os.path.join(self.run_dir, 'items', f'{item_id}.{attempt}.json')
        with open(item_file, 'w', encoding='utf-8') as f:
            json.dump(lease.payload, f)
        self.log(f'item {item_id}, attempt {attempt}: running')
        child = self.spawn(item_file, item_out, item_id, attempt)
        why = None
        try:
            while True:
                rc = child.poll()
                if rc is not None:
                    break
                if self.stop():
                    why = 'stop'
                    break
                try:
                    if self.wl.due(lease):
                        if not self.wl.renew(lease):
                            why = 'skewed' if lease.skewed else 'lost'
                            break
                    if not self.wl.trusted(lease):
                        why = 'untrusted'
                        break
                except wl.ClockSkew:
                    why = 'skewed'
                    break
                except S3Transient as e:
                    if not wl.retryable(e):
                        self.fatal = f'the table refused this node ({e!r})'
                        why = 'fatal'
                        break
                    # unconfirmed: trusted() stops the program once two thirds of the lease have passed
                    if not self.wl.trusted(lease):
                        why = 'untrusted'
                        break
                self.kick()
                self.sleep(self.tick)
        finally:
            if why is not None or child.poll() is None:
                self.kill(child)
        if why == 'stop':
            self._give_back(lease, failed=False)
            self.log(f'item {item_id}: stopped, the lease is given back')
            return 'stopped'
        if why == 'fatal':
            self._give_back(lease, failed=False)
            return 'stopped'
        if why is not None:
            # The item may already belong to another node: the program is stopped, nothing is
            # recorded, and the lease is released only if it is still ours.
            self.log(f'item {item_id}: lease {why}; the program was stopped, nothing recorded')
            if why != 'lost':
                self._give_back(lease, failed=False)
            return None
        rc = child.poll()
        result, complete, note = self._read_result(item_out, rc)
        self._finish(lease, result, complete, note)
        self.kick()
        return None

    @staticmethod
    def _read_result(item_out, rc):
        """(result, complete, note).  Complete only if the program exited 0 and its
        result.json says "complete": true."""
        path = os.path.join(item_out, 'result.json')
        if rc != 0:
            return None, False, f'the program exited with status {rc}'
        try:
            with open(path, encoding='utf-8') as f:
                res = json.load(f)
        except (OSError, ValueError) as e:
            return None, False, f'no readable {os.path.basename(path)}: {e}'
        if not isinstance(res, dict) or res.get('complete') is not True:
            return res, False, 'result.json does not say "complete": true'
        return res, True, ''

    def _finish(self, lease, result, complete, note):
        item_id = lease.item_id
        t0 = self.clock()
        while True:
            try:
                out = self.wl.finish(lease, result, self.program, complete=complete)
                break
            except (wl.ItemTooLarge, ValueError) as e:      # a result that cannot be stored will not fit next time
                self.log(f'item {item_id}: the result cannot be stored ({e}); counted as a failure')
                self._give_back(lease, failed=True)
                self.failed_here.append(item_id)
                return
            except S3Transient as e:
                if not wl.retryable(e):
                    self.fatal = f'the table refused this node ({e!r})'
                    return
                if self.stop() or self.clock() - t0 > self.finish_retry_s:
                    self.log(f'item {item_id}: the result could not be recorded ({e!r}); '
                             'the lease runs out and the item is taken again')
                    return
                try:
                    self.wl.renew(lease)           # the lease must not run out while the result waits
                except (S3Transient, wl.ClockSkew):
                    pass
                self.sleep(self.pause)
        if complete:
            self.done_here.append(item_id)
            self.log(f'item {item_id}: done ({out})')
        else:
            self.failed_here.append(item_id)
            self.log(f'item {item_id}: failed ({note}); the item is given back')
            # back off: a failing item is claimable again at once, by this node too
            self.sleep(min(60.0, 5.0 * self.failed_here.count(item_id)))

    def _give_back(self, lease, failed):
        try:
            self.wl.release(lease, failed=failed)
        except (S3Transient, wl.ClockSkew) as e:
            self.log(f'item {lease.item_id}: could not give the lease back ({e!r}); it runs out by itself')


def kill_group(child, grace=2.0, sleep=time.sleep):
    """End the program and anything it started (its own process group)."""
    if not hasattr(os, 'killpg'):                   # a laptop running the tests; nodes are Linux
        child.terminate()
        sleep(0)
        child.kill()
    else:
        for sig, pause in ((signal.SIGTERM, grace), (signal.SIGKILL, 0)):
            try:
                os.killpg(child.pid, sig)
            except OSError:
                break
            sleep(pause)
    try:
        child.wait(timeout=10)
    except (subprocess.TimeoutExpired, OSError):
        pass
