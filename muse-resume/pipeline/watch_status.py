#!/usr/bin/env python3
"""Zero-token live progress watcher + self-refreshing dashboard publisher.

Supports:
  - Live JSON status publishing (`--status-json`, `--gcs-uri`, `--gist-id`)
    for the self-refreshing mobile dashboard (`docs/dashboard.html`) every 10s.
  - Event-only or periodic push alerts via `ntfy.sh` (`--ntfy-topic`,
    `--ntfy-alerts-only`) or Telegram.

Usage:
  python3 watch_status.py --once
  python3 watch_status.py -i 10 --gcs-uri gs://pisot-search-status-982643161449/status.json --ntfy-topic pisot-search --ntfy-alerts-only
"""
import argparse
import glob
import hashlib
from reconcile import Exclusions
import json
import os
import platform
import re
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
from fractions import Fraction

BASE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(BASE, 'q_search_results.jsonl')
CKPT_DIR = os.path.join(BASE, 'q_search_checkpoint')

CLAIMED = [(22, 6, 9), (25, 9, 10), (28, 9, 12), (30, 11, 13), (32, 11, 13),
           (34, 12, 14), (35, 13, 14), (36, 13, 15), (37, 14, 15)]


# Astra PR #7 whole-branch exclusions (first excluded L, inclusive). Must stay
# identical to ASTRA_EXCL_L in worker.py (checked by analysis/test_quickfix.py),
# so coverage denominators match the certified universe the workers enumerate.
ASTRA_EXCL_L = {
    (12, 'B', 0): 9,  (12, 'B', 1): 8,  (12, 'A', 0): 9,  (12, 'A', 1): 8,
    (13, 'B', 0): 9,  (13, 'B', 1): 9,  (13, 'A', 0): 9,  (13, 'A', 1): 9,
    (14, 'B', 0): 10, (14, 'B', 1): 10, (14, 'A', 0): 10, (14, 'A', 1): 10,
    (15, 'B', 0): 11, (15, 'B', 1): 10, (15, 'A', 0): 11, (15, 'A', 1): 10,
    (16, 'B', 0): 11, (16, 'B', 1): 11, (16, 'A', 0): 11, (16, 'A', 1): 11,
    (17, 'B', 0): 12, (17, 'B', 1): 11, (17, 'A', 0): 12,
}

def _l_cap(case, t, delta, d):
    """L cap for --caps-mode certified: claimed table, then Astra exclusions
    (same logic as worker.py l_cap)."""
    cap = 60
    for dmax, ca, cb in CLAIMED:
        if d <= dmax:
            cap = ca if case == 'A' else cb
            break
    excl = ASTRA_EXCL_L.get((t, case, delta))
    if excl is not None and excl - 1 < cap:
        cap = excl - 1
    return cap


_NODES_RE = re.compile(r'nodes_total=(\d+)')


def _row_nodes(r):
    """Enumeration nodes for one result row.  Split-mode rows carry
    split.nodes_total; legacy rows only have nodes_total=N in stderr;
    qcache-hit rows have none (0)."""
    sp = r.get('split')
    if isinstance(sp, dict) and sp.get('nodes_total') is not None:
        return int(sp['nodes_total'])
    for k in ('nodes_total', 'nodes'):
        if r.get(k) is not None:
            return int(r[k])
    m = _NODES_RE.findall(r.get('stderr') or '')
    return sum(int(x) for x in m) if m else 0


def _ceiling(case, t, delta, L):
    return Fraction(4 * t + 2 * delta - (6 if case == 'A' else 4) - L, 2)


def _degree_d(case, t, delta):
    return 2 * t + delta + (3 if case == 'A' else 2)


def _fmt_nodes(n):
    if n >= 1e9:
        return f'{n / 1e9:.2f}B'
    if n >= 1e6:
        return f'{n / 1e6:.0f}M'
    if n >= 1e3:
        return f'{n / 1e3:.0f}K'
    return str(n)


live_caps = Exclusions(os.environ.get('PISOT_EXCLUSIONS'))


# A checkpoint the worker is running is rewritten after every subtask
# (seconds to a few minutes apart). One untouched for longer is a leftover:
# a task this node released, lost to another node, or held from before a
# restart. Reporting leftovers as active made idle or held nodes show work
# they were not doing. Override with PISOT_ACTIVE_STALE_SEC.
ACTIVE_STALE_SEC = float(os.environ.get('PISOT_ACTIVE_STALE_SEC', '900'))


# Cells finished on other nodes (including retired ones) are recorded only
# as done markers in the shared S3 queue, never in this node's ledger.
# Without them the per-t coverage undercounts. Listed at most every
# QUEUE_DONE_SEC; a failed listing keeps the last good set.
QUEUE_DONE_SEC = float(os.environ.get('PISOT_QUEUE_DONE_SEC', '300'))
_QUEUE_DONE_RE = re.compile(r'([AB])_(\d+)_d(\d+)_L(\d+)\.json$')
_queue_done = {'ts': 0.0, 'keys': set()}


def _queue_done_keys():
    q = os.environ.get('PISOT_S3_QUEUE', '').rstrip('/')
    if not q:
        return set()
    if time.time() - _queue_done['ts'] < QUEUE_DONE_SEC:
        return _queue_done['keys']
    _queue_done['ts'] = time.time()
    try:
        out = subprocess.run(['aws', 's3', 'ls', q + '/done/'], capture_output=True,
                             text=True, timeout=30, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return _queue_done['keys']
    keys = set()
    for line in out.splitlines():
        m = _QUEUE_DONE_RE.search(line.strip())
        if m:
            keys.add((m[1], int(m[2]), int(m[3]), int(m[4])))
    _queue_done['keys'] = keys
    return keys


# Dashboard action taxonomy. These names are the contract between the
# shadow-ledger events workers actually emit, the status feed, and the
# emoji key in docs/dashboard.html. CI checks every mapping below against
# representative emitted records and checks the dashboard key has exactly
# these actions.
ACTION_NAMES = ('claim', 'steal', 'split', 'timeout', 'qcache', 'waiting',
                'release', 'complete', 'recertify', 'fault')


def normalize_run_mode(value=None):
    """Canonical run mode shared by worker, watcher and dashboard.

    Proof is the only mode whose results may close a certificate row.
    Smoke/rapid/cluster tests and speculative runs are displayed on a
    duplicate test row instead of overwriting proof state.
    """
    mode = str(value if value is not None else
               os.environ.get('PISOT_RUN_MODE', 'proof')).strip().lower()
    if mode in ('', 'proof', 'production', 'prod'):
        return 'proof'
    if mode in ('test', 'testing', 'smoke', 'rapid', 'cluster-test',
                'cluster_test'):
        return 'test'
    if mode in ('speculative', 'speculation'):
        return 'speculative'
    return 'unknown'


def normalize_shadow_action(rec):
    """Map one worker shadow-ledger record to a dashboard action.

    Returns None for measurement/provenance records that are not queue
    actions (run_start, ordinary subtask_done, checkpoint archival, ...).
    The mapping deliberately keys off fields worker.py emits today:
    task_claim.claim_kind, subtask_attempt.kind/status/outcome, and the
    task_* lifecycle events.
    """
    if not isinstance(rec, dict):
        return None
    event = rec.get('event')
    if event == 'task_claim':
        return 'steal' if rec.get('claim_kind') == 'steal' else 'claim'
    if event == 'task_waiting':
        return 'waiting'
    if event in ('task_abandoned', 'subtask_discarded'):
        return 'release'
    if event == 'task_finish':
        return 'complete'
    if event == 'recertify_start':
        return 'recertify'
    if event == 'task_quarantined':
        return 'fault'
    if event == 'subtask_attempt':
        if rec.get('kind') == 'qcache':
            return 'qcache'
        if rec.get('status') == 'exception' or rec.get('outcome') == 'error':
            return 'fault'
        if rec.get('outcome') == 'timeout':
            return 'timeout'
        if rec.get('status') == 'split':
            return 'split'
    return None


def _expected_keys(t, capped):
    keys = set()
    for L in range(2, 61):
        for case in ('A', 'B'):
            for delta in (0, 1):
                deg = _degree_d(case, t, delta)
                if (deg <= 37 and not capped(case, t, delta, L)
                        and _ceiling(case, t, delta, L) > 0):
                    keys.add((case, t, delta, L))
    return keys


# Recheck evidence (recertify.py output). A survivor the inline check left
# undecided counts as settled once any recheck record says EMPTY (or FOUND).
# Read from the node data dir (PISOT_RECERT_RESULTS, set by run.sh), beside
# the ledger, and the committed evidence in certificates/.
RECERT_PATHS = [p for p in (
    os.environ.get('PISOT_RECERT_RESULTS'),
    os.path.join(BASE, 'recert_results.jsonl'),
    os.path.join(os.path.dirname(os.path.dirname(BASE)), 'certificates',
                 'recert_results.jsonl'),
) if p]
_recert_cache = {}


def recert_resolved(paths=None):
    """{survivor key -> 'EMPTY'|'FOUND'} from recheck evidence files.
    Keys match recertify.surv_key. Missing or torn files are skipped."""
    out = {}
    for path in (RECERT_PATHS if paths is None else paths):
        try:
            st = os.stat(path)
        except OSError:
            continue
        sig = (st.st_mtime_ns, st.st_size)
        cached = _recert_cache.get(path)
        if not cached or cached[0] != sig:
            found = {}
            with open(path) as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if r.get('status') in ('EMPTY', 'FOUND') and r.get('key'):
                        if found.get(r['key']) != 'FOUND':
                            found[r['key']] = r['status']
            cached = _recert_cache[path] = (sig, found)
        for k, v in cached[1].items():
            if out.get(k) != 'FOUND':
                out[k] = v
    return out


def _surv_key(key, q):
    return '%s|%d|%d|%d|' % key + ','.join(str(int(c)) for c in q)


def certificate_by_t(rows, done_keys, capped, resolved=None):
    """Per-t certificate evidence from this node's ledger + done markers.

    A row is not certified merely because enumeration reached 100%. The
    dashboard merges `records` across feeds (identical records dedupe by
    fingerprint; conflicting records block certification) and certifies
    only when every expected task is done, every expected task has a
    ledger record, and undecided/valid/duplicate counts are zero
    (including unresolved survivors in rows outside the universe).
    Missing/BUDGET_EXCEEDED/ERROR LLL statuses are undecided, never dead,
    unless `resolved` (recheck evidence, see recert_resolved) settles them.
    This feed only drives the dashboard's undecided counts; the CERTIFIED
    lock comes from docs/certified_rows.json (cluster/certify_rows.py).
    """
    resolved = resolved or {}

    def _status(key, s):
        st = s.get('lll_status')
        if st in ('EMPTY', 'FOUND'):
            return st
        return resolved.get(_surv_key(key, s.get('Q') or ()), str(st or 'MISSING'))
    out = []
    for t in range(8, 18):
        expected = _expected_keys(t, capped)
        records = {}
        duplicate_rows = 0
        outside_rows = 0
        outside_undecided = 0
        outside_valid = 0
        for r in rows:
            if r.get('t') != t:
                continue
            key = (r.get('case'), t, r.get('delta'), r.get('L'))
            if key not in expected:
                # Extra rows beyond the certified universe do not block a
                # certificate by existing; only unresolved/valid survivors
                # in them do.
                outside_rows += 1
                for surv in r.get('survivors', []):
                    status = _status(key, surv)
                    if status == 'FOUND':
                        outside_valid += 1
                    elif status != 'EMPTY':
                        outside_undecided += 1
                continue
            statuses = [_status(key, s) for s in r.get('survivors', [])]
            label = f'{key[0]}_{t}_d{key[2]}_L{key[3]}'
            rec = records.get(label)
            if rec is None:
                fingerprint = hashlib.sha256(json.dumps(
                    {'Q_count': r.get('Q_count'), 'statuses': statuses},
                    sort_keys=True).encode()).hexdigest()[:16]
                records[label] = {
                    'undecided': sum(1 for x in statuses
                                     if x not in ('EMPTY', 'FOUND')),
                    'budget_exceeded': sum(
                        1 for x in statuses if x == 'BUDGET_EXCEEDED'),
                    'valid': sum(1 for x in statuses if x == 'FOUND'),
                    'rows': 1,
                    'fingerprint': fingerprint,
                }
            else:
                rec['rows'] += 1
                duplicate_rows += 1
        out.append({
            't': t,
            'total': len(expected),
            'done': len(expected & set(done_keys)),
            'records': records,
            'duplicate_rows': duplicate_rows,
            'outside_rows': outside_rows,
            'outside_undecided': outside_undecided,
            'outside_valid': outside_valid,
        })
    return out


class ActionFeed:
    """Tail the worker shadow ledger into dashboard action counts/events.

    State (offset + counts + recent events) persists beside the ledger so
    watcher restarts do not recount. On first sight of a long ledger only
    the last megabyte seeds the counters; after that every appended
    complete line is counted once. Never raises into the watcher.
    """

    def __init__(self, ledger_path=None, state_path=None,
                 seed_bytes=1024 * 1024, recent_limit=64):
        self.path = ledger_path or os.environ.get(
            'PISOT_SHADOW_LEDGER_PATH') or os.path.join(BASE, 'shadow_ledger.jsonl')
        self.state_path = state_path or os.environ.get(
            'PISOT_ACTION_FEED_STATE') or (self.path + '.actions.json')
        self.seed_bytes = max(1024, int(seed_bytes))
        self.recent_limit = max(1, int(recent_limit))
        self.state = {'dev': None, 'ino': None, 'offset': None,
                      'counts': {name: 0 for name in ACTION_NAMES},
                      'recent': [], 'since_ts': int(time.time())}
        try:
            with open(self.state_path) as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                for k in self.state:
                    if k in saved:
                        self.state[k] = saved[k]
                counts = {name: 0 for name in ACTION_NAMES}
                counts.update({k: int(v) for k, v in
                               (self.state.get('counts') or {}).items()
                               if k in counts})
                self.state['counts'] = counts
                self.state['recent'] = list(self.state.get('recent') or [])[-self.recent_limit:]
        except (OSError, ValueError, TypeError):
            pass

    def _save(self):
        try:
            tmp = self.state_path + '.tmp'
            with open(tmp, 'w') as f:
                json.dump(self.state, f)
            os.replace(tmp, self.state_path)
        except OSError:
            pass

    def _ingest(self, chunk, skip_partial_first=False):
        lines = chunk.splitlines()
        if skip_partial_first and lines:
            lines = lines[1:]
        for line in lines:
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            action = normalize_shadow_action(rec)
            if action is None:
                continue
            self.state['counts'][action] += 1
            self.state['recent'].append({
                'id': rec.get('event_id'),
                'ts': rec.get('ts_wall'),
                'action': action,
                'case': rec.get('case'), 't': rec.get('t'),
                'delta': rec.get('delta'), 'L': rec.get('L'),
                'mode': normalize_run_mode(rec.get('run_mode') or 'proof'),
            })
        self.state['recent'] = self.state['recent'][-self.recent_limit:]

    def snapshot(self):
        try:
            st = os.stat(self.path)
        except OSError:
            return {'counts': dict(self.state['counts']),
                    'recent': list(self.state['recent']),
                    'since_ts': self.state.get('since_ts')}
        offset = self.state.get('offset')
        seed = False
        if offset is None:
            offset = max(0, st.st_size - self.seed_bytes)
            seed = offset > 0
        elif ((self.state.get('ino') is not None and
               (st.st_dev, st.st_ino) != (self.state.get('dev'),
                                          self.state.get('ino')))
              or st.st_size < int(offset)):
            offset = 0
        offset = int(offset)
        if st.st_size > offset:
            try:
                with open(self.path, 'rb') as f:
                    f.seek(offset)
                    data = f.read(16 * 1024 * 1024)
                cut = data.rfind(b'\n')
                if cut >= 0:
                    chunk = data[:cut + 1]
                    self._ingest(chunk, skip_partial_first=seed)
                    offset += len(chunk)
            except OSError:
                pass
        self.state.update({'dev': st.st_dev, 'ino': st.st_ino,
                           'offset': offset})
        self._save()
        return {'counts': dict(self.state['counts']),
                'recent': list(self.state['recent']),
                'since_ts': self.state.get('since_ts')}


def _checkpoint_state(key, ck_keys, done_keys):
    """Best-known state for a checkpoint file, for dashboard labels.

    watch_status only sees checkpoint files and the local ledger; it does
    not know the worker's active window or in-flight specs, so anything it
    cannot determine is 'unknown', never fabricated as running.

    The one state it can determine: a B-delta0 checkpoint whose A-delta1
    twin (same t, L) still has a checkpoint and is not done locally. The
    worker deliberately does not activate B0 until its twin completes, so
    B0 hits the A1 Q-cache instead of duplicating enumeration
    (worker.py _refill_active). Such a checkpoint is waiting, not frozen.
    Capped/done checkpoints never reach active_tasks (they are reported
    in inactive_checkpoints), so no capped/done_elsewhere state is emitted
    here; done-elsewhere is not knowable from local files alone.
    """
    case, t, delta, L = key
    if case == 'B' and delta == 0:
        twin = ('A', t, 1, L)
        if twin in ck_keys and twin not in done_keys:
            return 'waiting_twin', f'A{t} d1 L{L}'
    return 'unknown', None


def collect_state():
    try:
        live_caps.refresh()
    except (ValueError, OSError) as exc:
        print('Keeping last accepted exclusions:', exc, flush=True)

    def capped(case, t, delta, L):
        return ((case, t, delta, L) in live_caps.keys or
                L > _l_cap(case, t, delta, _degree_d(case, t, delta)))

    rows = []
    if os.path.exists(RESULTS):
        with open(RESULTS) as f:
            # Worker appends rows concurrently; a tick can read a partial
            # final line (huge survivor rows). Skip unparseable lines --
            # the next tick sees the completed row. Never crash the watcher.
            rows = []
            for l in f:
                if not l.strip():
                    continue
                try:
                    rows.append(json.loads(l))
                except ValueError:
                    continue
    done_keys = {(r['case'], r['t'], r['delta'], r['L']) for r in rows}
    done_keys |= _queue_done_keys()
    def _count_lll(surv_list):
        dead = valid = pend = 0
        for s in surv_list:
            st = s.get('lll_status')
            if st == 'EMPTY':
                dead += 1
            elif st == 'FOUND':
                valid += 1
            else:
                pend += 1
        return dead, valid, pend

    # Identity of FOUND survivors, so the dashboard can tell the expected
    # degree-38 witness (A17 d1 L1) from an unexpected valid Pisot.
    resolved = recert_resolved()
    valid_cells = []
    for r in rows:
        key = (r.get('case'), r.get('t'), r.get('delta'), r.get('L'))
        for surv in r.get('survivors', []):
            st_ = surv.get('lll_status')
            if st_ != 'FOUND':
                st_ = resolved.get(_surv_key(key, surv.get('Q') or ()), st_)
            if st_ == 'FOUND':
                valid_cells.append({
                    'case': key[0], 't': key[1], 'delta': key[2],
                    'L': key[3],
                    'degree': r.get('d') or _degree_d(key[0], key[1], key[2]),
                    'beta': surv.get('beta'),
                })
    tot_surv_done = sum(len(r.get('survivors', [])) for r in rows)
    dead_done = valid_done = pend_done = 0
    for r in rows:
        d_, v_, p_ = _count_lll(r.get('survivors', []))
        dead_done += d_; valid_done += v_; pend_done += p_

    cks = []
    inactive = []
    fresh = set()
    now = time.time()
    for p in sorted(glob.glob(os.path.join(CKPT_DIR, 'split_*.json'))):
        try:
            with open(p) as src:
                d = json.load(src)
            age = now - os.path.getmtime(p)
            key = d['case'], d['t'], d['delta'], d['L']
            reason = ('done' if key in done_keys else
                      'capped' if capped(*key) else None)
            if reason:
                inactive.append({'file': os.path.basename(p), 'reason': reason})
            else:
                cks.append((os.path.basename(p), d))
                if age <= ACTIVE_STALE_SEC:
                    fresh.add(key)
        except (ValueError, OSError):
            pass

    tot_nodes = sum(d.get('nodes_total', 0) for _, d in cks)
    done_nodes = sum(_row_nodes(r) for r in rows)
    tot_surv_active = 0
    dead_active = valid_active = pend_active = 0

    ck_keys = {(d['case'], d['t'], d['delta'], d['L']) for _, d in cks}
    active_tasks = []
    active_nodes = 0
    for fname, d in cks:
        key = (d['case'], d['t'], d['delta'], d['L'])
        state, waiting_on = _checkpoint_state(key, ck_keys, done_keys)
        # A waiting B-delta0 is untouched by design while its twin runs here.
        if key not in fresh and not (state == 'waiting_twin' and
                                     ('A', key[1], 1, key[3]) in fresh):
            inactive.append({'file': fname, 'reason': 'idle'})
            continue
        active_nodes += d.get('nodes_total', 0)
        done = d.get('subtasks_done', 0)
        rem = len(d.get('queue', []))
        tot = done + rem
        pct = (100.0 * done / tot) if tot else 100.0
        if 'surv_count' in d:
            s_cnt = int(d.get('surv_count', 0))
            d_ = int(d.get('dead_pisots', 0))
            v_ = int(d.get('valid_pisots', 0))
            p_ = int(d.get('pending_lll', max(0, s_cnt - d_ - v_)))
        else:
            s_list = d.get('survivors', [])
            s_cnt = len(s_list)
            d_, v_, p_ = _count_lll(s_list)
        tot_surv_active += s_cnt
        dead_active += d_; valid_active += v_; pend_active += p_
        active_tasks.append({
            'label': f"{d['case']}{d['t']} d{d['delta']} L{d['L']}",
            'case': d['case'], 't': d['t'], 'delta': d['delta'], 'L': d['L'],
            'done': done, 'total': tot, 'pct': round(pct, 1),
            'nodes': d.get('nodes_total', 0),
            'Q': d.get('Q_count', 0),
            'surv': s_cnt,
            'dead_pisots': d_,
            'valid_pisots': v_,
            'state': state,
            'waiting_on': waiting_on,
        })

    cov_by_t = []
    for t in range(8, 14):
        expected = 0
        done_t = 0
        for L in range(2, 61):
            for case in ('A', 'B'):
                for delta in (0, 1):
                    deg = _degree_d(case, t, delta)
                    if not capped(case, t, delta, L) and _ceiling(case, t, delta, L) > 0 and deg <= 37:
                        expected += 1
                        if (case, t, delta, L) in done_keys:
                            done_t += 1
        cov_by_t.append({'t': t, 'deg': f'{2*t+2}-{2*t+4}', 'done': done_t, 'total': expected})

    # Per-quadrant completion for the dashboard coverage heatmap. Without
    # this the dashboard only knows aggregate done/total per t and can
    # only colour a quadrant green once the whole t row is complete.
    # Restricted to the heatmap grid (t=8..17, L=2..15) to keep the
    # status payload small.
    coverage_cells = [
        {'case': case, 't': t, 'delta': delta, 'L': L, 'state': 'done'}
        for (case, t, delta, L) in sorted(done_keys)
        if 8 <= t <= 17 and 2 <= L <= 15
    ]

    return {
        'rows': rows,
        'completed_tasks': len(rows),
        'surv_done': tot_surv_done,
        'surv_active': tot_surv_active,
        'dead_pisots': dead_done + dead_active,
        'valid_pisots': valid_done + valid_active,
        'valid_cells': valid_cells,
        'pending_lll': pend_done + pend_active,
        'active_nodes': active_nodes,
        'done_nodes': done_nodes,
        'total_nodes': done_nodes + tot_nodes,
        'active_tasks': active_tasks,
        'inactive_checkpoints': inactive,
        'coverage_by_t': cov_by_t,
        'coverage_cells': coverage_cells,
        'certificate_by_t': certificate_by_t(rows, done_keys, capped,
                                             recert_resolved()),
        'run_mode': normalize_run_mode(),
    }


def format_snapshot(st=None):
    if st is None:
        st = collect_state()
    rows = st['rows']
    new_rows = rows[357:]
    lines = [
        f"Done: {st['completed_tasks']} (+{len(new_rows)}) | {_fmt_nodes(st['active_nodes'])} nodes",
        f"Surv: {st['surv_done']} done, {st['surv_active']} active | Dead: {st['dead_pisots']} | VALID PISOT: {st['valid_pisots']}",
        '',
    ]
    for r in new_rows[-5:]:
        lines.append(
            f"NEW {r['case']}{r['t']} d{r['delta']} L{r['L']} s={len(r['survivors'])}"
        )
    for a in st['active_tasks']:
        nd = _fmt_nodes(a['nodes'])
        lines.append(f"{a['label']:<11s} {a['pct']:4.0f}% {nd:>5s} s={a['surv']}")
    return '\n'.join(lines)


def send_telegram(token, chat_id, text):
    url = f'https://api.telegram.org/bot{token}/sendMessage'
    data = urllib.parse.urlencode({'chat_id': chat_id, 'text': text}).encode('utf-8')
    req = urllib.request.Request(url, data=data, method='POST')
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode('utf-8'))


def send_ntfy(topic, text, title=None, priority='default'):
    url = f'https://ntfy.sh/{urllib.parse.quote(topic)}'
    import pisot_ntfy  # titles name the node: "<node>: <title>"
    t_str = pisot_ntfy.title_for(title or f"Pisot [{time.strftime('%H:%M')}]")
    req = urllib.request.Request(
        url,
        data=text.encode('utf-8'),
        headers={'Title': t_str, 'Priority': priority},
        method='POST',
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status


def upload_gcs(local_path, gcs_uri, content_type='application/json', timeout=15):
    gcloud = shutil.which('gcloud') or os.path.expanduser('~/google-cloud-sdk/bin/gcloud')
    if not (gcloud and os.path.exists(gcloud)):
        return False
    r = subprocess.run(
        [gcloud, 'storage', 'cp', local_path, gcs_uri,
         '--cache-control=no-cache, max-age=0', f'--content-type={content_type}', '--quiet'],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout, check=False,
    )
    return r.returncode == 0


def upload_s3(local_path, s3_uri, content_type='application/json', timeout=15):
    aws = shutil.which('aws') or os.path.expanduser('~/.local/bin/aws')
    if not (aws and os.path.exists(aws)):
        return False
    r = subprocess.run(
        [aws, 's3', 'cp', local_path, s3_uri,
         '--cache-control', 'no-cache, max-age=0', '--content-type', content_type, '--only-show-errors'],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout, check=False,
    )
    return r.returncode == 0


# ---------------------------------------------------------------------------
# Shadow-ledger egress.
#
# worker.py appends timing/provenance events to shadow_ledger.jsonl on the
# shard's local disk (measurement only). Without egress that data never
# leaves the box, so phase timing / timeout waste cannot be aggregated for
# honest ETAs. ShadowEgress tail-syncs new complete lines to the same
# status bucket the dashboard JSON already goes to (S3 on AWS, GCS on GCP),
# reusing upload_s3/upload_gcs and their existing credentials. It never
# blocks or crashes the watcher: every failure logs once per attempt and
# leaves the offset untouched for the next cadence tick.
#
# Key layout (deterministic, so a re-upload after a crash overwrites the
# identical chunk instead of duplicating it):
#   shadow/<shard>/gen<NNNN>/part-<start:012d>-<end:012d>.jsonl
# <start>/<end> are byte offsets in that generation of the local file.
# Generation increments when the file identity changes (rotation/replace)
# or it shrinks below the synced offset (truncation), so offsets from
# different incarnations of the file never collide. The aggregator
# (analysis/shadow_aggregate.py) orders by shard/gen/start and dedupes by
# event_id.
# ---------------------------------------------------------------------------

def _sanitize_shard(name):
    s = re.sub(r'[^A-Za-z0-9_.-]+', '-', str(name or '')).strip('-.')
    return s or 'shard'


def _bucket_root(uri):
    """'s3://bucket/status_x.json' -> 's3://bucket'; '' if not bucket-like."""
    m = re.match(r'^((?:s3|gs)://[^/]+)(?:/.*)?$', uri or '')
    return m.group(1) if m else ''


class ShadowEgress:
    def __init__(self, ledger_path, shard, dest_root, uploader,
                 interval_sec=60, max_bytes=4 * 1024 * 1024,
                 state_path=None, enabled=True):
        self.path = ledger_path
        self.shard = _sanitize_shard(shard)
        self.dest_root = (dest_root or '').rstrip('/')
        self.uploader = uploader  # (local_path, uri) -> bool
        self.interval = max(0, int(interval_sec))
        self.max_bytes = max(1024, int(max_bytes))
        self.state_path = state_path or (ledger_path + '.egress.json')
        self.enabled = bool(enabled and self.dest_root and uploader
                            and self.interval > 0)
        self._last_attempt = None
        self._samples = []  # (ts, events) synced, for events/min
        self.state = {'dev': None, 'ino': None, 'generation': 0, 'offset': 0,
                      'events_total': 0, 'last_event_ts': None,
                      'last_sync_ts': None}
        if self.enabled:
            try:
                with open(self.state_path) as f:
                    saved = json.load(f)
                for k in self.state:
                    if k in saved:
                        self.state[k] = saved[k]
            except (OSError, ValueError):
                pass

    def _save_state(self):
        tmp = self.state_path + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(self.state, f)
        os.replace(tmp, self.state_path)

    def _chunk_uri(self, start, end):
        return (f"{self.dest_root}/shadow/{self.shard}/"
                f"gen{self.state['generation']:04d}/"
                f"part-{start:012d}-{end:012d}.jsonl")

    def maybe_sync(self, now=None, force=False):
        """Sync at most once per interval. Returns summary dict or None.
        Never raises."""
        if not self.enabled:
            return None
        now = time.time() if now is None else now
        if (not force and self._last_attempt is not None
                and now - self._last_attempt < self.interval):
            return self.summary(now)
        self._last_attempt = now
        try:
            self._sync_once(now)
        except Exception as e:  # measurement must never break the watcher
            print(f'  [warn] shadow egress failed: {e!r}', flush=True)
        return self.summary(now)

    def _sync_once(self, now):
        try:
            st = os.stat(self.path)
        except OSError:
            return  # worker hasn't created it (or kill-switch is on)
        offset = int(self.state['offset'])
        if (self.state['ino'] is not None
                and (st.st_dev, st.st_ino) != (self.state['dev'], self.state['ino'])):
            offset = 0
            self.state['generation'] += 1
        elif st.st_size < offset:
            offset = 0
            self.state['generation'] += 1
        self.state['dev'], self.state['ino'] = st.st_dev, st.st_ino
        if st.st_size == offset:
            self.state['offset'] = offset
            self._save_state()
            return
        with open(self.path, 'rb') as f:
            if offset > 0:
                # Guard against same-inode replacement: the byte before the
                # synced offset must be the newline we stopped at.
                f.seek(offset - 1)
                if f.read(1) != b'\n':
                    offset = 0
                    self.state['generation'] += 1
            f.seek(offset)
            data = f.read(self.max_bytes)
            # Only complete lines; a partial last line waits for the worker
            # to finish it. A single line longer than the cap is read
            # through (bounded) rather than stalling egress forever.
            while b'\n' not in data and len(data) < 16 * 1024 * 1024:
                more = f.read(self.max_bytes)
                if not more:
                    break
                data += more
        cut = data.rfind(b'\n')
        if cut < 0:
            self.state['offset'] = offset
            self._save_state()
            return
        chunk = data[:cut + 1]
        end = offset + len(chunk)
        tmp = self.path + '.egress.tmp'
        with open(tmp, 'wb') as f:
            f.write(chunk)
        try:
            ok = self.uploader(tmp, self._chunk_uri(offset, end))
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        if not ok:
            print('  [warn] shadow egress upload failed; will retry', flush=True)
            self.state['offset'] = offset
            self._save_state()
            return
        n_events = 0
        last_ts = self.state['last_event_ts']
        for line in chunk.splitlines():
            if not line.strip():
                continue
            n_events += 1
            try:
                ts = json.loads(line).get('ts_wall')
                if ts and (last_ts is None or ts > last_ts):
                    last_ts = ts
            except ValueError:
                pass
        self.state['offset'] = end
        self.state['events_total'] = int(self.state['events_total']) + n_events
        self.state['last_event_ts'] = last_ts
        self.state['last_sync_ts'] = int(now)
        self._samples.append((now, n_events))
        self._samples = [(t, n) for t, n in self._samples if now - t <= 600]
        self._save_state()

    def summary(self, now=None):
        if not self.enabled:
            return None
        now = time.time() if now is None else now
        try:
            size = os.path.getsize(self.path)
        except OSError:
            size = None
        window = [(t, n) for t, n in self._samples if now - t <= 600]
        epm = None
        if len(window) >= 2:
            span_min = (window[-1][0] - window[0][0]) / 60.0
            if span_min > 0:
                epm = round(sum(n for _, n in window[1:]) / span_min, 2)
        return {
            'shard': self.shard,
            'events_total': int(self.state['events_total']),
            'events_per_min': epm,
            'last_event_ts': self.state['last_event_ts'],
            'last_sync_age_sec': (round(now - self.state['last_sync_ts'], 1)
                                  if self.state['last_sync_ts'] else None),
            'pending_bytes': (max(0, size - int(self.state['offset']))
                              if size is not None else None),
            'generation': int(self.state['generation']),
        }


def upload_gist(payload_text, gist_id, token):
    if not (gist_id and token):
        return False
    body = json.dumps({'files': {'pisot_status.json': {'content': payload_text}}}).encode('utf-8')
    req = urllib.request.Request(
        f'https://api.github.com/gists/{gist_id}',
        data=body,
        method='PATCH',
        headers={
            'Authorization': f'token {token}',
            'Accept': 'application/vnd.github+json',
            'Content-Type': 'application/json',
            'User-Agent': 'pisot-watch-status',
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--once', action='store_true')
    ap.add_argument('-i', '--interval', type=int, default=300)
    ap.add_argument('--telegram', action='store_true')
    ap.add_argument('--telegram-token-file', type=str, default='')
    ap.add_argument('--telegram-chat-id', type=str, default='')
    ap.add_argument('--ntfy-topic', type=str, default='')
    ap.add_argument('--ntfy-alerts-only', action='store_true',
                    help='only send ntfy push when a valid Pisot polynomial is found')
    ap.add_argument('--delay-first', action='store_true')
    ap.add_argument('--status-json', type=str, default=os.path.join(BASE, 'status_live.json'),
                    help='local path to write live dashboard JSON')
    ap.add_argument('--gcs-uri', type=str, default='',
                    help='optional GCS URI (e.g. gs://bucket/status.json) to overwrite every tick')
    ap.add_argument('--s3-uri', type=str, default='',
                    help='optional S3 URI (e.g. s3://bucket/status_aws.json) to overwrite every tick')
    ap.add_argument('--gist-id', type=str, default='',
                    help='optional GitHub Gist ID to PATCH in place (uses GITHUB_TOKEN)')
    ap.add_argument('--hourly-usd', type=float, default=0.0,
                    help='estimated hourly USD cost for dashboard display')
    ap.add_argument('--prior-usd', type=float, default=-1.0,
                    help='override prior cumulative USD (default: auto-load from cost_state.json)')
    ap.add_argument('--cost-state', type=str, default=os.path.join(BASE, 'cost_state.json'),
                    help='persistent file tracking cumulative cost across restarts/preemptions')
    ap.add_argument('--shadow-shard', type=str,
                    default=os.environ.get('PISOT_SHARD_ID', ''),
                    help='shard id for shadow-ledger egress keys '
                         '(default: PISOT_SHARD_ID or hostname)')
    ap.add_argument('--shadow-egress-interval', type=int,
                    default=int(os.environ.get('PISOT_SHADOW_EGRESS_INTERVAL', '60')),
                    help='seconds between shadow-ledger tail-syncs to the status '
                         'bucket; 0 disables (also PISOT_SHADOW_EGRESS=0, or the '
                         'worker kill-switch PISOT_SHADOW_LEDGER=0)')
    ap.add_argument('--shadow-egress-max-bytes', type=int,
                    default=int(os.environ.get('PISOT_SHADOW_EGRESS_MAX_BYTES',
                                               str(4 * 1024 * 1024))),
                    help='cap on bytes uploaded per shadow-ledger sync')
    args = ap.parse_args()

    prior_usd = 0.0
    prior_elapsed = 0.0
    if args.cost_state and os.path.exists(args.cost_state):
        try:
            cs = json.load(open(args.cost_state))
            prior_usd = float(cs.get('cum_usd', 0.0))
            prior_elapsed = float(cs.get('cum_elapsed_sec', 0.0))
        except Exception:
            pass
    if args.prior_usd >= 0.0:
        prior_usd = args.prior_usd

    tg_token = os.environ.get('TELEGRAM_BOT_TOKEN', '').strip()
    if args.telegram_token_file and os.path.exists(args.telegram_token_file):
        tg_token = open(args.telegram_token_file).read().strip()
    tg_chat = (args.telegram_chat_id or os.environ.get('TELEGRAM_CHAT_ID', '')).strip()
    gh_token = os.environ.get('GITHUB_TOKEN', '').strip()

    def _read_proc_cpu():
        try:
            with open('/proc/stat') as f:
                parts = f.readline().split()
            if parts and parts[0] == 'cpu':
                vals = [int(x) for x in parts[1:]]
                idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
                total = sum(vals)
                return total - idle, total
        except Exception:
            pass
        return None

    # Shadow-ledger egress: same bucket as the status JSON (S3 preferred if
    # both are configured, so chunks land in exactly one place).
    if args.s3_uri:
        shadow_root, shadow_upload = _bucket_root(args.s3_uri), \
            lambda p, u: upload_s3(p, u, content_type='application/x-ndjson', timeout=60)
    elif args.gcs_uri:
        shadow_root, shadow_upload = _bucket_root(args.gcs_uri), \
            lambda p, u: upload_gcs(p, u, content_type='application/x-ndjson', timeout=60)
    else:
        shadow_root, shadow_upload = '', None
    action_feed = ActionFeed()
    shadow_egress = ShadowEgress(
        os.environ.get('PISOT_SHADOW_LEDGER_PATH')
        or os.path.join(BASE, 'shadow_ledger.jsonl'),
        shard=args.shadow_shard or platform.node(),
        dest_root=shadow_root,
        uploader=shadow_upload,
        interval_sec=args.shadow_egress_interval,
        max_bytes=args.shadow_egress_max_bytes,
        enabled=(os.environ.get('PISOT_SHADOW_EGRESS', '1') != '0'
                 and os.environ.get('PISOT_SHADOW_LEDGER', '1') != '0'),
    )

    t_start = time.time()
    init_st = collect_state()
    base_done = init_st['completed_tasks']
    prev_valid = init_st['valid_pisots']
    prev_done = base_done
    prev_surv = init_st['surv_done'] + init_st['surv_active']
    node_samples = [(t_start, init_st['total_nodes'])]
    prev_cpu = _read_proc_cpu()
    history = []

    def tick(first=False):
        nonlocal prev_valid, prev_done, prev_surv, prev_cpu
        now = time.time()
        st = collect_state()
        tot_n = st['total_nodes']
        if not first:
            node_samples.append((now, tot_n))
            # Keep a 60s rolling window so 120s subtask batching doesn't cause 0.1M/s dips
            while len(node_samples) > 2 and (now - node_samples[1][0]) >= 60.0:
                node_samples.pop(0)
            old_ts, old_n = node_samples[0]
            dt = max(now - old_ts, 1e-3)
            dn = tot_n - old_n
            nps = (dn / dt) if dn >= 0 else 0.0
        else:
            nps = 0.0

        cpu_pct = None
        cur_cpu = _read_proc_cpu()
        if cur_cpu is not None and prev_cpu is not None and not first:
            dtot = cur_cpu[1] - prev_cpu[1]
            dbusy = cur_cpu[0] - prev_cpu[0]
            if dtot > 0:
                cpu_pct = round(100.0 * dbusy / dtot, 1)
        if cur_cpu is not None:
            prev_cpu = cur_cpu

        if not first:
            history.append({'ts': int(now), 'nps': round(nps, 1), 'cpu': cpu_pct})
            if len(history) > 60:
                del history[:-60]

        elapsed = now - t_start
        est_usd = (elapsed / 3600.0) * args.hourly_usd if args.hourly_usd > 0 else 0.0
        cum_usd = prior_usd + est_usd
        cum_elapsed = prior_elapsed + elapsed
        if args.cost_state and args.hourly_usd > 0:
            try:
                tmp_c = args.cost_state + '.tmp'
                with open(tmp_c, 'w') as fc:
                    json.dump({'cum_usd': round(cum_usd, 4), 'cum_elapsed_sec': round(cum_elapsed, 1), 'updated_ts': int(now)}, fc)
                os.replace(tmp_c, args.cost_state)
            except Exception:
                pass
        shadow_summary = shadow_egress.maybe_sync(now, force=first)
        payload = {
            'updated_ts': int(now),
            'updated_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now)),
            'host': platform.node(),
            'vcpus': os.cpu_count() or 1,
            'elapsed_sec': round(elapsed, 1),
            'cum_elapsed_sec': round(cum_elapsed, 1),
            'est_usd': round(est_usd, 3),
            'cum_usd': round(cum_usd, 3),
            'current_nps': round(nps, 1),
            'cpu_pct': cpu_pct,
            'completed_tasks': st['completed_tasks'],
            'session_completed': max(0, st['completed_tasks'] - base_done),
            'surv_done': st['surv_done'],
            'surv_active': st['surv_active'],
            'dead_pisots': st['dead_pisots'],
            'valid_pisots': st['valid_pisots'],
            'valid_cells': st.get('valid_cells', []),
            # Per-service budget cap, set by ops (same value on every node
            # of the service). Absent = unknown; dashboard shows no bar.
            'budget_cap_usd': (float(os.environ['PISOT_SERVICE_BUDGET_USD'])
                               if os.environ.get('PISOT_SERVICE_BUDGET_USD')
                               else None),
            'pending_lll': st['pending_lll'],
            'active_nodes': st['active_nodes'],
            'coverage_by_t': st['coverage_by_t'],
            'coverage_cells': st.get('coverage_cells', []),
            'certificate_by_t': st.get('certificate_by_t', []),
            'run_mode': st.get('run_mode', 'proof'),
            'action_feed': action_feed.snapshot(),
            'active_tasks': st['active_tasks'],
            'inactive_checkpoints': st['inactive_checkpoints'],
            'history': history,
            # Additive/backward-compatible: absent consumers ignore it.
            'shadow': shadow_summary,
        }
        payload_text = json.dumps(payload)
        if args.status_json:
            tmp = args.status_json + '.tmp'
            with open(tmp, 'w') as f:
                f.write(payload_text)
            os.replace(tmp, args.status_json)
            if args.gcs_uri:
                upload_gcs(args.status_json, args.gcs_uri)
            if args.s3_uri:
                upload_s3(args.status_json, args.s3_uri)
        if args.gist_id and gh_token:
            try:
                upload_gist(payload_text, args.gist_id, gh_token)
            except Exception:
                pass

        msg = format_snapshot(st)
        if args.once or not (args.gcs_uri or args.s3_uri):
            print('\n' + msg, flush=True)

        cur_surv = st['surv_done'] + st['surv_active']
        cur_valid = st['valid_pisots']
        should_notify = True
        alert_title = None
        alert_prio = 'default'
        if args.ntfy_alerts_only:
            # Strict alerts-only policy: ONLY ping ntfy on a newly discovered valid Pisot
            should_notify = cur_valid > prev_valid
            if should_notify:
                alert_title = f"!!! VALID PISOT FOUND ({cur_valid}) !!!"
                alert_prio = 'urgent'
        prev_valid = cur_valid
        prev_done = st['completed_tasks']
        prev_surv = cur_surv

        if args.telegram and should_notify and tg_token and tg_chat:
            try:
                send_telegram(tg_token, tg_chat, msg)
            except Exception as e:
                print(f'  [warn] telegram send failed: {e}', flush=True)
        if args.ntfy_topic and should_notify:
            try:
                send_ntfy(args.ntfy_topic, msg, title=alert_title, priority=alert_prio)
            except Exception as e:
                print(f'  [warn] ntfy send failed: {e}', flush=True)

    if args.once:
        tick(first=True)
        return
    try:
        if args.delay_first:
            time.sleep(args.interval)
        tick(first=True)
        while True:
            time.sleep(args.interval)
            tick(first=False)
    except KeyboardInterrupt:
        print('\nStopped watcher.')


if __name__ == '__main__':
    main()
