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

A node runs `concurrency` items at once (default 1: the program then uses the node's cores).

Splitting (off unless the list was opened with splits, `--split-depth` of a job): a program that
finds its item too big for one run may write {"complete": true, "split": [{"id": "a", "payload": {...}},
...]} in result.json and exit 0.  The item is then done, and its work is covered by the child items
"<item>.<id>" that every node sees and claims like any other.  The program is told how many more times
it may split in PISOT_ITEM_SPLIT_LEFT.  Without splits, such a result counts as a failure of the item.
"""
import json
import os
import random
import re
import signal
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import work_list as wl  # noqa: E402
import work_list_s3 as wls  # noqa: E402
from piece_store import S3Transient  # noqa: E402

FAIL_CAP = 3                    # failures of one item before the list skips it
MAX_ITEMS = 2000                # a list this size costs about 70,000 write units over its life
IDLE_POLL_S = 15.0              # nothing free to claim (others hold the rest): look again
FINISH_RETRY_S = 600.0          # how long a result is kept and sent again
OUTAGE_PAUSE_S = 5.0
MAX_OUTAGE_S = 900.0            # a table that does not answer for this long ends the node's work
# An item id is a folder name under the output folder: no dot first (so never "." or ".."), no newline.
SAFE_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}')
RESERVED_IDS = ('work_list_summary.json', 'winning_results.jsonl')      # names this node writes in the output folder itself
_ACCOUNT = re.compile(r'\b\d{12}\b')
_ARN = re.compile(r'arn:aws[a-z-]*:\S+')


class Refused(Exception):
    """The list cannot run as given; starting again would not help."""


class Failed(Exception):
    """This start failed; a later one may work."""


class _Stopped(Exception):
    """A stop was asked for while the table did not answer."""


def safe_id(item_id):
    return bool(SAFE_ID.fullmatch(item_id)) and item_id not in RESERVED_IDS


def clean(text):
    """An error text without account numbers or ARNs: the log and the summary are copied to S3."""
    return _ARN.sub('<arn>', _ACCOUNT.sub('<account>', str(text)))


def _why(e):
    return clean(repr(e))


def parse_items(path):
    """{id: payload} from a JSON-lines file: one {"id": ..., "payload": ...} per line."""
    try:
        with open(path, encoding='utf-8') as f:
            lines = [ln for ln in f.read().split('\n') if ln.strip()]     # not splitlines(): U+2028 is legal inside JSON text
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
        if not safe_id(item_id):
            raise Refused(f'items line {n}: id {item_id!r} must start with a letter or digit, have no '
                          'other characters than letters, digits, ".", "_" and "-", and not be '
                          + ' or '.join(RESERVED_IDS))
        if item_id in items:
            raise Refused(f'items line {n}: id {item_id!r} is given twice')
        items[item_id] = payload
    return items


def make_list(job_id, node, lease_s, env, splits=0, results_uri=''):
    """The WorkList of this job on this node (list id = job id).  Without `results_uri` there is no
    results store: a result must fit in a table record.  With it (s3://bucket/prefix), a result over
    50 KB goes to S3 and the record holds a pointer.  `splits` is how deep an item may be split."""
    from piece_store_dynamo import DynamoPieceStore
    store = DynamoPieceStore(host=node, namespace='')
    results = None
    if results_uri:
        try:
            results = wls.S3Results(results_uri)
        except ValueError as e:
            raise Refused(f'cannot use S3 for large results: {clean(e)}')
        except wls.ResultStoreError as e:           # no boto3 or an old botocore: a later start may work
            raise Failed(f'cannot use S3 for large results: {clean(e)}')
    return wl.WorkList(store, job_id, f'{node}/1', lease_s=lease_s, results=results, splits=splits,
                       max_items=MAX_ITEMS if splits else None)


class ListRunner:
    """Runs the claim loop.  `spawn(argv_for_item, item_id, attempt)` is given by the caller and
    returns a subprocess-like object (poll, pid); `kill(child)` ends it and everything it started.
    `stop()` returns a truthy value when a stop was asked for."""

    def __init__(self, work, out, run_dir, spawn, kill, stop, log=print, program=None,
                 sleep=None, clock=time.monotonic, rng=None, tick=1.0, fail_cap=FAIL_CAP,
                 idle_poll=IDLE_POLL_S, finish_retry_s=FINISH_RETRY_S, pause=OUTAGE_PAUSE_S,
                 max_outage_s=MAX_OUTAGE_S, kick=None, save=None, concurrency=1):
        self.wl, self.out, self.run_dir = work, out, run_dir
        self.spawn, self.kill, self.stop, self.log = spawn, kill, stop, log
        self.program = program or {}
        self.sleep = sleep or (lambda seconds: time.sleep(seconds))      # looked up when called, so a test can move it
        self.clock = clock
        self.rng = rng or random.Random()
        self.tick, self.cap, self.idle_poll = tick, fail_cap, idle_poll
        self.finish_retry_s, self.pause, self.max_outage_s = finish_retry_s, pause, max_outage_s
        self.kick = kick or (lambda: None)           # the periodic copy of the output folder
        # save(item_out, 'item/attempt') -> True once that folder is in S3.  A result is recorded only after it.
        self.save = save
        self.concurrency = max(1, int(concurrency))
        self._lock = threading.Lock()
        self._active = set()                         # item ids currently claimed/running on this node
        self.unsaved = 0                             # items in a row whose output could not be copied
        self.done_here = []                          # items this node finished
        self.failed_here = []
        self.skipped = []
        self.split_here = {}                         # items this node split: {item: number of children}
        self.uncounted = {}                          # failures this node could not record in the table
        self.fatal = None
        self._started_at = None
        self._item_times = []
        self._stage_counts = (0, 0, 0)               # (total, done, failed)
        self._stage_written_at = -1e9
        self._stage_lock = threading.Lock()          # one stages.json write at a time (several slots)

    def _eta_sec(self, left, now_sec):
        with self._lock:
            times = list(self._item_times)
        if not times or left <= 0:
            return 0
        mean = sum(times) / len(times)
        if now_sec >= mean:
            return 0
        # this node runs `concurrency` items at once, so its list shrinks that much faster
        return round(left * mean / self.concurrency - now_sec, 1)

    def _write_stages(self, total, done, failed, now_item='', now_sec=0.0, result='running'):
        """Write stages.json for the dashboard and `job.py wait`. Best effort; never fails the run."""
        self._stage_counts = (total, done, failed)
        if self.concurrency > 1:       # several items run here at once: say which, not just the last one started
            with self._lock:
                running = sorted(self._active)
            if running:
                now_item = ', '.join(running)[:120]
        elapsed = 0.0 if self._started_at is None else max(0.0, self.clock() - self._started_at)
        left = max(0, total - done - failed)
        data = {
            'work': 'program',
            'total': total,
            'done': done,
            'failed': failed,
            'cells': 0,
            'cells_done': 0,
            'failed_cells': [],
            'now': now_item,
            'now_sec': round(max(0.0, now_sec), 1),
            'sec': round(elapsed, 1),
            'eta_sec': 0 if result != 'running' else self._eta_sec(left, now_sec),
            'result': result,
        }
        path = os.path.join(self.run_dir, 'stages.json')
        try:
            with self._stage_lock:
                os.makedirs(self.run_dir, exist_ok=True)
                tmp = path + '.tmp'
                with open(tmp, 'w', encoding='utf-8') as f:
                    json.dump(data, f, indent=1)
                os.replace(tmp, path)
                self._stage_written_at = self.clock()
        except OSError:
            pass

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
                self.log(f'{what}: the table did not answer ({_why(e)}); asking again')
                if self.stop():
                    raise _Stopped()
                self.sleep(self.pause)

    # ---- the loop ----------------------------------------------------------------------
    def _halted(self):
        with self._lock:
            return bool(self.fatal) or bool(self.stop())

    def _set_fatal(self, msg):
        with self._lock:
            if not self.fatal:
                self.fatal = msg

    def _run_slot(self):
        """One worker slot: claim and run items until settled, stopped, or fatal."""
        try:
            while True:
                if self.fatal:
                    self._write_stages(*self._stage_counts, result='FAILED')
                    return 'failed'
                if self.stop():
                    self._write_stages(*self._stage_counts, result='stopped')
                    return 'stopped'
                states = self._retry('status', self.wl.status)
                total = len(states)
                done_n = sum(1 for s in states.values() if s.state == 'done')
                with self._lock:
                    skipped = sorted(s.item_id for s in states.values()
                                     if s.state != 'done' and self._capped_unlocked(s))
                    settled = done_n + len(skipped) == total
                if settled and skipped:
                    try:
                        deep_states = self._retry('status', lambda: self.wl.status(deep=True))
                    except TypeError:
                        deep_states = None
                    if deep_states is not None:
                        unsealed = [iid for iid in skipped
                                    if iid in deep_states and deep_states[iid].state == 'done']
                        if unsealed:
                            for iid in unsealed:
                                try:
                                    self._retry('claim', lambda i=iid: self.wl.try_claim(i))
                                except S3Transient:
                                    pass
                            self.sleep(self.idle_poll)
                            continue
                with self._lock:
                    if settled:
                        self.skipped = skipped
                if settled:
                    res = 'INCOMPLETE' if skipped else 'passed'
                    self._write_stages(total, done_n, len(skipped), result=res)
                    return 'incomplete' if skipped else 'done'
                self._write_stages(total, done_n, len(skipped), result='running')
                lease = self._take(states)
                if lease is None:
                    self.kick()
                    self.sleep(self.idle_poll)
                    continue
                try:
                    if self._work(lease) == 'stopped':
                        self._write_stages(*self._stage_counts, result='stopped')
                        return 'stopped'
                finally:
                    with self._lock:
                        self._active.discard(lease.item_id)
        except _Stopped:
            self._write_stages(*self._stage_counts, result='stopped')
            return 'stopped'
        except wl.ClockSkew as e:
            self._set_fatal(f'the clock cannot be trusted: {clean(e)}')
        except S3Transient as e:
            self._set_fatal(f'the table refused this node ({_why(e)})' if not wl.retryable(e)
                            else f'the table did not answer for {self.max_outage_s:.0f} s ({_why(e)})')
        self._write_stages(*self._stage_counts, result='FAILED')
        return 'failed'

    def run(self):
        """'done', 'incomplete' (some items were skipped after {cap} failures), 'stopped', or
        'failed' (self.fatal says why: a skewed clock, access denied, a table that stays silent)."""
        self._started_at = self.clock()
        try:
            self._retry('clock', self.wl.require_clock)
        except _Stopped:
            self._write_stages(*self._stage_counts, result='stopped')
            return 'stopped'
        except wl.ClockSkew as e:
            self._set_fatal(f'the clock cannot be trusted: {clean(e)}')
            self._write_stages(*self._stage_counts, result='FAILED')
            return 'failed'
        except S3Transient as e:
            self._set_fatal(f'the table refused this node ({_why(e)})' if not wl.retryable(e)
                            else f'the table did not answer for {self.max_outage_s:.0f} s ({_why(e)})')
            self._write_stages(*self._stage_counts, result='FAILED')
            return 'failed'
        if self.concurrency == 1:
            return self._run_slot()
        outcomes = [None] * self.concurrency

        def worker(idx):
            try:
                outcomes[idx] = self._run_slot()
            except Exception as e:
                self._set_fatal(f'worker slot crashed ({type(e).__name__}: {clean(e)})')
                self._write_stages(*self._stage_counts, result='FAILED')
                outcomes[idx] = 'failed'

        threads = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(self.concurrency)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        if self.fatal or 'failed' in outcomes or any(o is None for o in outcomes):
            return 'failed'
        if self.stop() or 'stopped' in outcomes:
            return 'stopped'
        if self.skipped:
            return 'incomplete'
        return 'done'

    def _capped_unlocked(self, s):
        return s.failures + self.uncounted.get(s.item_id, 0) >= self.cap

    def _capped(self, s):
        with self._lock:
            return self._capped_unlocked(s)

    def split_left(self, item_id):
        """How many more times this item may be split (0 when the job does not allow splits)."""
        fn = getattr(self.wl, 'split_left', None)
        return fn(item_id) if fn else 0

    def _take(self, states):
        with self._lock:
            cand = [i for i, s in states.items()
                    if s.state in ('open', 'expired') and not self._capped_unlocked(s)
                    and safe_id(i) and i not in self._active]
            self.rng.shuffle(cand)
        payloads = self.wl.items()
        for item_id in cand:
            if self._halted():
                return None
            with self._lock:
                if item_id in self._active:
                    continue
                self._active.add(item_id)
            try:
                lease, _why = self._retry('claim', lambda iid=item_id: self.wl.try_claim(iid))
            except BaseException:
                with self._lock:
                    self._active.discard(item_id)
                raise
            if lease is not None:
                lease.payload = payloads.get(item_id)
                return lease
            with self._lock:
                self._active.discard(item_id)
        return None

    # ---- one item ------------------------------------------------------------------------
    def _work(self, lease):
        item_id, attempt = lease.item_id, lease.attempt
        item_out = os.path.join(self.out, item_id, str(attempt))
        item_started = self.clock()
        self._write_stages(*self._stage_counts, now_item=item_id, now_sec=0.0, result='running')
        try:
            os.makedirs(item_out, exist_ok=True)
            os.makedirs(os.path.join(self.run_dir, 'items'), exist_ok=True)
            item_file = os.path.join(self.run_dir, 'items', f'{item_id}.{attempt}.json')
            with open(item_file, 'w', encoding='utf-8') as f:
                json.dump(lease.payload, f)
            self.log(f'item {item_id}, attempt {attempt}: running')
            child = self.spawn(item_file, item_out, item_id, attempt)
        except OSError as e:                # a full disk, or a program that cannot be started: a fault of this node
            self._set_fatal(f'cannot start item {item_id} ({clean(e)}); the lease is given back')
            self.log(self.fatal)
            self._give_back(lease, failed=False)
            return None
        why = None
        try:
            while True:
                rc = child.poll()
                if rc is not None:
                    break
                if self.stop():
                    why = 'stop'
                    break
                if self.fatal:
                    why = 'fatal'
                    break
                why = self._confirm(lease)
                if why is not None:
                    break
                now = self.clock()
                if now - self._stage_written_at >= 10.0:
                    self._write_stages(*self._stage_counts, now_item=item_id,
                                       now_sec=now - item_started, result='running')
                self.kick()
                self.sleep(self.tick)
            if why is None:
                # The program may have ended in the tick in which a renewal was due: the result is
                # recorded only by a node that still holds the lease.
                why = self._confirm(lease)
        finally:
            # Also when the program ended by itself: whatever it started must not run on into the next item.
            self.kill(child)
        if why is not None:
            return self._drop(lease, item_id, why)
        rc = child.poll()
        result, complete, note = self._read_result(item_out, rc)
        split = None
        if complete and isinstance(result, dict) and result.get('split') is not None:    # "split": null is no split
            result = dict(result)
            split = result.pop('split')
            bad = self._unsafe_child(item_id, split)
            if not getattr(self.wl, 'splits', 0):
                complete, note, split = False, ('the program asked to split the item, but this job does not '
                                                'allow splits (start it with --split-depth)'), None
            elif bad:
                complete, note, split = False, (f'the split makes the item id {bad!r}, which is not a safe folder '
                                                'name (or is reserved), so nobody could run it'), None
        if complete and self.save is not None:
            # The table keeps the result at once, so the files must be in S3 first: a node that is lost
            # after recording would leave an item that counts as done and has no output.
            why = self._save_output(lease, item_id, attempt, item_out)
            if why is not None:
                return self._drop(lease, item_id, why)
            with self._lock:
                self.unsaved = 0
        self._finish(lease, result, complete, note, split)
        if complete and split is None:
            with self._lock:
                self._item_times.append(max(0.0, self.clock() - item_started))
        self.kick()
        return None

    @staticmethod
    def _unsafe_child(item_id, split):
        """The first child id of a split that could not be run (an item id is a folder name), or None.
        A split that is not well formed is left to WorkList.finish, which refuses it."""
        if not isinstance(split, (list, tuple)):
            return None
        for ch in split:
            suffix = ch.get('id') if isinstance(ch, dict) else (ch[0] if isinstance(ch, (list, tuple)) and ch else None)
            if isinstance(suffix, str) and not safe_id(f'{item_id}.{suffix}'):
                return f'{item_id}.{suffix}'
        return None

    def _drop(self, lease, item_id, why):
        """The item ends here with no result: 'stopped' for a stop, else None."""
        if why == 'stop':
            self._give_back(lease, failed=False)
            self.log(f'item {item_id}: stopped, the lease is given back')
            return 'stopped'
        if why == 'fatal':                  # self.fatal says why; run() ends with 'failed'
            self._give_back(lease, failed=False)
            return None
        if why == 'skipped':
            with self._lock:
                self.unsaved = 0                # the copy itself works
            self.log(f'item {item_id}: some files of its output cannot be copied (a broken link, a pipe or an '
                     'unreadable file), so nothing is recorded; counted as a failure of the item')
            self._give_back(lease, failed=True)
            return None
        if why == 'unsaved':
            with self._lock:
                self.unsaved += 1
                too_many = self.unsaved >= 3
            self.log(f'item {item_id}: its output could not be copied to S3, so nothing is recorded and the item '
                     'is run again')
            if too_many:
                self._set_fatal('the output of 3 items in a row could not be copied to S3: this node cannot do the job')
            self._give_back(lease, failed=False)
            return None
        # The item may already belong to another node: the program is stopped, nothing is
        # recorded, and the lease is released only if it is still ours.
        self.log(f'item {item_id}: lease {why}; the program was stopped, nothing recorded')
        if why != 'lost':
            self._give_back(lease, failed=False)
        return None

    def _save_output(self, lease, item_id, attempt, item_out):
        """None once the item's output is in S3 and the lease is still ours, else why not."""
        t0 = self.clock()
        while True:
            saved = self.save(item_out, f'{item_id}/{attempt}')
            if saved == 'skipped':          # the copy worked but left files out: the item's own fault, not an outage
                return 'skipped'
            if saved:
                return self._confirm(lease)
            if self.stop():
                return 'stop'
            if self.clock() - t0 > self.finish_retry_s:
                return 'unsaved'
            why = self._confirm(lease)          # the lease is renewed while the copy is tried again
            if why is not None:
                return why
            self.sleep(self.pause)

    def _confirm(self, lease):
        """None while the lease is held and trusted; else why not: 'lost', 'skewed', 'untrusted' or 'fatal'.
        Renews when a renewal is due."""
        try:
            if self.wl.due(lease) and not self.wl.renew(lease):
                return 'skewed' if lease.skewed else 'lost'
            if not self.wl.trusted(lease):
                return 'untrusted'
        except wl.ClockSkew:
            return 'skewed'
        except S3Transient as e:
            if not wl.retryable(e):
                self._set_fatal(f'the table refused this node ({_why(e)})')
                return 'fatal'
            # unconfirmed: trusted() stops the program once two thirds of the lease have passed
            if not self.wl.trusted(lease):
                return 'untrusted'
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

    def _finish(self, lease, result, complete, note, split=None):
        item_id = lease.item_id
        t0 = self.clock()
        while True:
            try:
                kw = {} if split is None else {'split': split}
                out = self.wl.finish(lease, result, self.program, complete=complete, **kw)
                break
            except wls.ResultStoreError as e:               # the result store will not take it from this node
                self._set_fatal(f'the result store refused this node ({_why(e)})')
                self._give_back(lease, failed=False)
                return
            except (wl.ItemTooLarge, ValueError) as e:      # a result that cannot be stored will not fit next time
                self.log(f'item {item_id}: the result cannot be stored ({clean(e)}); counted as a failure')
                self._give_back(lease, failed=True)
                with self._lock:
                    self.failed_here.append(item_id)
                return
            except S3Transient as e:
                if not wl.retryable(e):
                    self._set_fatal(f'the table refused this node ({_why(e)})')
                    return
                if self.stop():
                    self.log(f'item {item_id}: stopped while the result waited ({_why(e)}); '
                             'the lease is given back and the item is run again')
                    self._give_back(lease, failed=False)
                    return
                if self.clock() - t0 > self.finish_retry_s:
                    self.log(f'item {item_id}: the result could not be recorded ({_why(e)}); '
                             'the lease runs out and the item is taken again')
                    if not complete:       # the table does not know this failure: this node counts it
                        with self._lock:
                            self.uncounted[item_id] = self.uncounted.get(item_id, 0) + 1
                    return
                # The lease must not run out while the result waits, and a result is recorded only
                # while it is still ours.
                why = self._confirm(lease)
                if why is not None:
                    self.log(f'item {item_id}: the lease is no longer ours ({why}); the result is dropped')
                    if why in ('skewed', 'untrusted'):
                        self._give_back(lease, failed=not complete)
                    return
                self.sleep(self.pause)
        if complete:
            with self._lock:
                self.done_here.append(item_id)
            if split is not None and out == 'written':
                with self._lock:
                    self.split_here[item_id] = len(split)
                self.log(f'item {item_id}: split into {len(split)} items ({out})')
            elif split is not None:
                self.log(f'item {item_id}: another result was recorded first ({out}); this split was dropped')
            else:
                self.log(f'item {item_id}: done ({out})')
        else:
            with self._lock:
                self.failed_here.append(item_id)
                fails = self.failed_here.count(item_id)
            self.log(f'item {item_id}: failed ({note}); the item is given back')
            # back off: a failing item is claimable again at once, by this node too
            self.sleep(min(60.0, 5.0 * fails))

    def _give_back(self, lease, failed):
        try:
            self.wl.release(lease, failed=failed)
        except (S3Transient, wl.ClockSkew) as e:
            self.log(f'item {lease.item_id}: could not give the lease back ({_why(e)}); it runs out by itself')
            if failed:      # the table does not know this failure: this node counts it, so the cap still holds
                with self._lock:
                    self.uncounted[lease.item_id] = self.uncounted.get(lease.item_id, 0) + 1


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
