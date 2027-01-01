#!/usr/bin/env python3
"""Zero-token live progress watcher + self-refreshing dashboard publisher.

Supports:
  - Live JSON status publishing (`--status-json`, `--s3-uri`, `--gcs-uri`,
    `--gist-id`) for the self-refreshing dashboard (`docs/dashboard.html`),
    every 1s by default, scheduled from tick start; uploads run on a
    background thread (latest payload wins).
  - Event-only push alerts via `ntfy.sh`/Bark (`--ntfy-topic`) or Telegram:
    a newly found valid Pisot, and nothing else. Periodic status snapshots
    are off entirely (docs/NOTIFICATIONS.md); `--notify-sec` and
    `--ntfy-alerts-only` are accepted and ignored so an old launcher or a
    stale sidecar command line cannot bring them back.

Usage:
  python3 watch_status.py --once
  python3 watch_status.py --s3-uri s3://<status-bucket>/status_aws.json --ntfy-topic <topic> --ntfy-alerts-only
"""
import argparse
from array import array
import base64
import datetime
import glob
import gzip
import hashlib
import evidence
from reconcile import Exclusions
from unmanaged_activity import Meter as UnmanagedMeter
import json
import math
import os
import platform
import re
import select
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import zlib
from fractions import Fraction

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(BASE, '..', '..', 'cluster'))
try:
    import grace_state      # the grace period's countdown file, written by cluster/node/wind_down.py
except ImportError:         # this file is also run away from a full checkout: then no node shows `grace`
    grace_state = None
try:
    import live_settings    # settings changed from the bucket (docs/LIVE_SETTINGS.md)
except ImportError:
    live_settings = None
RESULTS = os.path.join(BASE, 'q_search_results.jsonl')
CKPT_DIR = os.path.join(BASE, 'q_search_checkpoint')
ARCHIVE_DIR = os.path.join(BASE, 'ledger')   # one gzip file per big cell, cluster/ledger_archive.py

# A node in a test run (PISOT_MODE=speculative; run.sh sets these three) reports
# the run's own results, checkpoints and queue in a separate 'test_run' block.
# The proof fields keep describing the proof, read from the same places as
# always, so nothing a test run does can move a proof total.
TEST_DIR = os.environ.get('PISOT_TEST_DIR', '').strip()
TEST_RUN_ID = os.environ.get('PISOT_TEST_RUN_ID', '').strip()
TEST_QUEUE = os.environ.get('PISOT_TEST_QUEUE', '').strip().rstrip('/')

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

# Root-bound whole-cell exclusions (analysis/root_caps/). Must stay identical to
# ROOT_EXCL_L in worker.py (checked by analysis/test_quickfix.py).
ROOT_EXCL_L = {
    (14, 'B', 0): 9,  (14, 'B', 1): 9,  (14, 'A', 0): 9,  (14, 'A', 1): 8,
    (15, 'B', 0): 10, (15, 'B', 1): 9,  (15, 'A', 0): 10, (15, 'A', 1): 9,
    (16, 'B', 1): 10, (16, 'A', 0): 10, (16, 'A', 1): 10,
    (17, 'B', 0): 11, (17, 'B', 1): 10, (17, 'A', 0): 11,
}

# Root-coordinate whole-cell closures: a copy of COORD_EXCL_L in worker.py, where the
# evidence is cited (kept identical; checked by analysis/test_quickfix.py).
COORD_EXCL_L = {
    (14, 'B', 0): 7,  (14, 'B', 1): 7,  (14, 'A', 0): 7,  (14, 'A', 1): 7,
    (15, 'B', 0): 8,  (15, 'B', 1): 7,  (15, 'A', 0): 8,  (15, 'A', 1): 8,
}

def _l_cap(case, t, delta, d):
    """L cap for --caps-mode certified: claimed table, then Astra exclusions,
    the root-bound exclusions and the root-coordinate closures (same logic as
    worker.py l_cap)."""
    cap = 60
    for dmax, ca, cb in CLAIMED:
        if d <= dmax:
            cap = ca if case == 'A' else cb
            break
    for excl_table in (ASTRA_EXCL_L, ROOT_EXCL_L, COORD_EXCL_L):
        excl = excl_table.get((t, case, delta))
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
# QUEUE_DONE_SEC; a failed listing keeps the last good set. The first
# listing is synchronous (so the first tick is complete); later refreshes
# run on a background thread so a slow listing never delays the 1 s tick,
# which uses the last good set meanwhile.
QUEUE_DONE_SEC = float(os.environ.get('PISOT_QUEUE_DONE_SEC', '30'))
_QUEUE_DONE_RE = re.compile(r'([AB])_(\d+)_d(\d+)_L(\d+)\.json$')
_queue_done = {}  # queue URI -> {'ts', 'keys', 'fetched', 'thread'}


def _list_queue_done(q):
    try:
        out = subprocess.run(['aws', 's3', 'ls', q + '/done/'], capture_output=True,
                             text=True, timeout=30, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    keys = set()
    for line in out.splitlines():
        m = _QUEUE_DONE_RE.search(line.strip())
        if m:
            keys.add((m[1], int(m[2]), int(m[3]), int(m[4])))
    return keys


def _refresh_queue_done(q):
    keys = _list_queue_done(q)
    if keys is not None:
        _queue_done[q]['keys'] = keys  # one reference swap: readers see old or new
    _queue_done[q]['fetched'] = True


def _queue_done_keys(queue=None):
    """Done markers of the proof queue (PISOT_S3_QUEUE), or of queue."""
    q = (os.environ.get('PISOT_S3_QUEUE', '') if queue is None else queue).rstrip('/')
    if not q:
        return set()
    qd = _queue_done.setdefault(q, {'ts': 0.0, 'keys': set(), 'fetched': False,
                                    'thread': None})
    th = qd['thread']
    if time.time() - qd['ts'] >= QUEUE_DONE_SEC and not (th and th.is_alive()):
        qd['ts'] = time.time()
        if not qd['fetched']:
            _refresh_queue_done(q)
        else:
            th = threading.Thread(target=_refresh_queue_done, args=(q,), daemon=True)
            qd['thread'] = th
            th.start()
    return qd['keys']


def archived_keys(archive=None):
    """(case, t, delta, L) of every cell kept as its own gzip file under ledger/.

    File names only, nothing is opened. An archived cell is not a row of
    q_search_results.jsonl, so without this it counts as done only while its
    queue done marker is in S3, and a cell that ran as a test run never has one.
    """
    import committed_ledger
    return committed_ledger.archived_keys(ARCHIVE_DIR if archive is None else archive)


_archived_rows = {}   # summary file -> ((mtime_ns, size), compact row)


def archived_rows(archive=None):
    """Compact rows of the archived cells, from the small summary file beside each one.

    A cell file is too big to open here (the machine has 1 GB), so a cell without a
    summary file counts as done by name but adds nothing to the totals.
    """
    import committed_ledger as la
    root = ARCHIVE_DIR if archive is None else archive
    out = []
    for p in la.summary_files(root):        # not reference-only files (ledger/reference_only.json)
        try:
            st = os.stat(p)
        except OSError:
            continue
        sig = (st.st_mtime_ns, st.st_size)
        hit = _archived_rows.get(p)
        if not hit or hit[0] != sig:
            try:
                hit = (sig, la.read_compact(p))
            except (OSError, ValueError, KeyError, TypeError):
                continue
            _archived_rows[p] = hit
        out.append(hit[1])
    return out


# Dashboard action taxonomy. These names are the contract between the
# shadow-ledger events workers actually emit, the status feed, and the
# emoji key in docs/dashboard.html. CI checks every mapping below against
# representative emitted records and checks the dashboard key has exactly
# these actions.
ACTION_NAMES = ('claim', 'steal', 'split', 'timeout', 'qcache', 'waiting',
                'release', 'complete', 'recertify', 'fault')

# Every shadow-ledger event type worker.py emits, and what the dashboard does
# with it: the actions it can map to (normalize_shadow_action decides which
# from the record's fields), or an empty tuple plus the reason it is not an
# action. analysis/test_dashboard_actions.py greps worker.py's emit sites and
# fails if an event is missing here or an action has no emitting event.
SHADOW_EVENTS = {
    'task_claim': (('claim', 'steal'), 'claim_kind from the atomic S3 write'),
    'task_waiting': (('waiting',), 'B0 waits for its A1 twin'),
    'task_abandoned': (('release',), 'lease lost or released'),
    'subtask_discarded': (('release',), 'in-flight result dropped while draining'),
    'task_finish': (('complete',), 'cell finished'),
    'recertify_start': (('recertify',), 'undecided survivors sent to recheck'),
    'task_quarantined': (('fault',), 'cell set aside'),
    'checkpoint_pull_error': (('fault',), 'checkpoint download raised'),
    'archive_error': (('fault',), 'a stale checkpoint could not be read at startup'),
    'mark_done_error': (('fault',), 's3 mark_done failed after retries; cell quarantined'),
    'checkpoint_push': (('fault',), 'only result failed/error; pushed, answers_only, '
                                    'remote_ahead are routine'),
    'checkpoint_pull': (('fault',), 'only result bad_blob; pulled, kept_local, '
                                    'incompatible are routine'),
    'subtask_attempt': (('qcache', 'fault', 'timeout', 'split'),
                        'kind/status/outcome; subtask_done, resumed and '
                        'complete are routine progress'),
    'run_start': ((), 'process lifecycle, shown by the feed going live'),
    'run_end': ((), 'process lifecycle, shown by the feed going stale/idle'),
    'split_at_cursor': ((), 'a stopped piece was replaced by its remainder pieces; '
                            'progress, not a queue action (the attempt shows as resumed)'),
    'pieces_shared': ((), 'idle cores asked long pieces to stop and be shared; node-level, '
                          'the pieces themselves show up as resumed'),
    'plain_fanout': ((), 'measurement: in-memory fan-out of a stopped piece remainder'),
    'check_chunks_queued': ((), 'measurement: candidate lines queued for parallel survivor checks'),
    'check_chunk_done': ((), 'measurement: one parallel survivor-check chunk finished'),
    'checkpoint_archived': ((), 'housekeeping after done/capped/mismatch'),
    'task_held': ((), 'diagnostics: a claim found the cell leased by another node, with '
                      'the age of that lease (once per holder); the wait shows as held'),
    'held_elsewhere_wait': ((), 'node-level idle: every remaining cell is leased '
                                   'elsewhere; no single cell to mark (not '
                                   '"waiting on twin"), the empty active list shows it'),
}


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
    if event in ('task_quarantined', 'checkpoint_pull_error', 'archive_error', 'mark_done_error'):
        return 'fault'
    if event == 'checkpoint_push':
        # ckpt_sync.push -> pushed|answers_only|remote_ahead|failed; the worker
        # reports an exception as 'error ...'. Only failures are unusual.
        res = str(rec.get('result') or '')
        return 'fault' if res == 'failed' or res.startswith('error') else None
    if event == 'checkpoint_pull':
        # pulled|answers_only|kept_local|incompatible are routine; a corrupt blob is not.
        return 'fault' if rec.get('result') == 'bad_blob' else None
    if event == 'subtask_attempt':
        if rec.get('kind') == 'qcache':
            return 'qcache'
        if rec.get('status') == 'exception' or rec.get('outcome') == 'error':
            return 'fault'
        # Splitting is what the worker does with a timed-out subtask, so nearly
        # every split carries outcome=timeout. 'timeout' is only the one that
        # could not be split (queued to retry with a doubled limit).
        if rec.get('status') == 'split':
            return 'split'
        if rec.get('outcome') == 'timeout':
            return 'timeout'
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
    """{survivor key -> 'EMPTY'|'FOUND'|'UNRESOLVED'} from recheck evidence files, in any order: FOUND
    wins, then an unresolved direct test, which stays undecided (evidence.py), then EMPTY.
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
                    d = evidence.decision(r, recheck=True)
                    if r.get('key') and d != evidence.OPEN:
                        found[r['key']] = evidence.combine([d, found.get(r['key'], evidence.OPEN)])
            cached = _recert_cache[path] = (sig, found)
        for k, v in cached[1].items():
            out[k] = evidence.combine([v, out.get(k, evidence.OPEN)])
    return out


def _q_text(q):
    return ','.join(str(int(c)) for c in q)


def _surv_key(key, q):
    return '%s|%d|%d|%d|' % key + _q_text(q)


_STATUS_STR = {}


def _compact_row(r):
    """The parts of a ledger row the watcher uses, without survivor bodies.

    A t=13 ledger holds ~470k survivors; keeping every survivor dict (Q, A
    coefficients, F0, LB) in memory and walking them each tick is what made a
    tick cost seconds. Kept per row: the cell key, Q_count, node count, the
    survivors' raw lll_status values in order (the certificate fingerprint
    hashes that list), and the survivor key of each one not EMPTY/FOUND (so
    recheck evidence can settle it), and which of those are held by an
    unresolved direct test. `_qh` has a hash of every survivor's Q, so a FOUND
    or unresolved recheck of an inline EMPTY is seen too, and `_qz` has the Qs
    themselves, compressed, to settle a hash match (hash(-1) == hash(-2)).
    The summary file of an archived cell has neither, only `found_q`, the Q
    of each solution (see _overruled).
    `split.nodes_total` is kept for callers that read it.
    """
    surv = r.get('survivors') or []
    raw = [s.get('lll_status') for s in surv]
    key = (r.get('case'), r.get('t'), r.get('delta'), r.get('L'))
    und = []
    und_beta = []
    found, found_q = [], []
    held = set()
    qh, qs = array('q'), []
    for i, s in enumerate(surv):
        d = evidence.decision(s)
        try:
            h, q = hash(tuple(s['Q'])), _q_text(s['Q'])
        except (KeyError, TypeError, ValueError):
            h, q = 0, ''
        qh.append(h)
        qs.append(q)
        if d == 'FOUND':
            found.append((i, s.get('beta')))
            found_q.append(q)
        elif d != 'EMPTY':
            if d == 'UNRESOLVED':
                held.add(i)
            try:
                und.append((i, _surv_key(key, s.get('Q') or ())))
            except (TypeError, ValueError):
                und.append((i, None))  # malformed row: no recheck can match
            und_beta.append(s.get('beta'))
    out = {'case': key[0], 't': key[1], 'delta': key[2], 'L': key[3],
           'Q_count': r.get('Q_count'), 'n_surv': len(surv),
           'nodes': _row_nodes(r), 'raw': raw, 'und': und,
           'und_beta': und_beta, 'found': found, 'd': r.get('d'),
           'n_empty': len(surv) - len(und) - len(found),
           'n_found': len(found), 'held': held, 'found_q': found_q, '_qh': qh,
           '_qz': zlib.compress('\n'.join(qs).encode(), 1)}
    sp = r.get('split')
    if isinstance(sp, dict) and 'nodes_total' in sp:
        out['split'] = {'nodes_total': sp['nodes_total']}
    if und:
        # Statuses can still change (recheck evidence): keep them, shared.
        out['raw'] = [_STATUS_STR.setdefault(x, x) if isinstance(x, str) else x
                      for x in raw]
    else:
        # Nothing left to resolve: the fingerprint is final, drop the list.
        _row_fingerprint(out, ())
        out['raw'] = None
    return out


def _strong_rechecks(resolved):
    """{cell: {Q as text: 'FOUND'|'UNRESOLVED'}} of the rechecks that outrank an inline EMPTY."""
    out = {}
    for k, v in resolved.items():
        if v in ('FOUND', 'UNRESOLVED'):
            case, t, delta, L, q = k.split('|')
            out.setdefault((case, int(t), int(delta), int(L)), {})[q] = v
    return out


def _overruled(cr, strong):
    """[(i, 'FOUND'|'UNRESOLVED')]: the row's inline EMPTY survivors that a recheck contradicts."""
    here = strong.get((cr['case'], cr['t'], cr['delta'], cr['L']))
    if not here:
        return []
    if '_qh' not in cr:
        # An archived cell's summary names its undecided survivors and its solutions, so any other strong
        # recheck is of an inline EMPTY. One from before solutions were named (found_q None) cannot tell a
        # repeat of its solution from a new answer: it shows only the solution it has.
        if cr['found_q'] is None:
            return []
        named = {k.split('|')[-1] for _, k in cr['und'] if k} | set(cr['found_q'])
        return [(-1, v) for q, v in sorted(here.items()) if q not in named]
    other = {i for i, _ in cr['und']} | {i for i, _ in cr['found']}
    hashes = {hash(tuple(map(int, q.split(',')))) for q in here}
    maybe = [i for i, h in enumerate(cr['_qh']) if h in hashes and i not in other]
    if not maybe:
        return []
    qs = zlib.decompress(cr['_qz']).decode().split('\n')
    return [(i, here[qs[i]]) for i in maybe if qs[i] in here]


def _valid_cells(crows, resolved):
    """FOUND survivors (inline, or settled FOUND by recheck evidence) with
    their cell, degree and beta, in ledger and survivor order."""
    out, strong = [], _strong_rechecks(resolved)
    for cr in crows:
        hits = list(cr['found'])
        hits += [(i, beta) for (i, k), beta in zip(cr['und'], cr['und_beta'])
                 if resolved.get(k) == 'FOUND']
        hits += [(i, None) for i, v in _overruled(cr, strong) if v == 'FOUND']
        degree = cr['d'] or _degree_d(cr['case'], cr['t'], cr['delta'])
        for _, beta in sorted(hits, key=lambda h: h[0]):
            out.append({'case': cr['case'], 't': cr['t'],
                        'delta': cr['delta'], 'L': cr['L'],
                        'degree': degree, 'beta': beta})
    return out


def _resolved_und(cr, resolved):
    """Final status of each not-EMPTY/FOUND survivor of a compact row."""
    raw, held = cr['raw'], cr['held']
    return tuple('UNRESOLVED' if i in held and resolved.get(k) != 'FOUND'
                 else resolved.get(k, str(raw[i] or 'MISSING')) for i, k in cr['und'])


def _row_fingerprint(cr, fin):
    """Same value as hashing {'Q_count', 'statuses'} over full survivors.
    Cached on the row, keyed by the resolved statuses that can change."""
    cached = cr.get('_fp')
    if cached and cached[0] == fin:
        return cached[1]
    statuses = list(cr['raw'])
    for (i, _), st in zip(cr['und'], fin):
        statuses[i] = st
    fp = hashlib.sha256(json.dumps(
        {'Q_count': cr['Q_count'], 'statuses': statuses},
        sort_keys=True).encode()).hexdigest()[:16]
    cr['_fp'] = (fin, fp)
    return fp


def _certificate_from_compact(crows, done_keys, capped, resolved=None,
                              expected_for=None):
    resolved = resolved or {}
    strong = _strong_rechecks(resolved)
    done_set = set(done_keys)
    by_t = {}
    for cr in crows:
        by_t.setdefault(cr['t'], []).append(cr)
    out = []
    for t in range(8, 18):
        expected = expected_for(t) if expected_for else _expected_keys(t, capped)
        records = {}
        duplicate_rows = 0
        outside_rows = 0
        outside_undecided = 0
        outside_valid = 0
        for cr in by_t.get(t, ()):
            key = (cr['case'], t, cr['delta'], cr['L'])
            fin = _resolved_und(cr, resolved)
            over = _overruled(cr, strong)
            n_found = cr['n_found'] + sum(1 for x in (*fin, *(v for _, v in over)) if x == 'FOUND')
            n_und = sum(1 for x in (*fin, *(v for _, v in over)) if x not in ('EMPTY', 'FOUND'))
            if key not in expected:
                # Extra rows beyond the certified universe do not block a
                # certificate by existing; only unresolved/valid survivors
                # in them do.
                outside_rows += 1
                outside_valid += n_found
                outside_undecided += n_und
                continue
            label = f'{key[0]}_{t}_d{key[2]}_L{key[3]}'
            rec = records.get(label)
            if rec is None:
                records[label] = {
                    'undecided': n_und,
                    'budget_exceeded': sum(1 for x in fin if x == 'BUDGET_EXCEEDED'),
                    'valid': n_found,
                    'rows': 1,
                    'fingerprint': _row_fingerprint(cr, fin) if not over else hashlib.sha256(
                        json.dumps([_row_fingerprint(cr, fin), over]).encode()).hexdigest()[:16],
                }
            else:
                rec['rows'] += 1
                duplicate_rows += 1
        out.append({
            't': t,
            'total': len(expected),
            'done': len(expected & done_set),
            'records': records,
            'duplicate_rows': duplicate_rows,
            'outside_rows': outside_rows,
            'outside_undecided': outside_undecided,
            'outside_valid': outside_valid,
        })
    return out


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

    `rows` are full ledger rows; collect_state uses the same computation on
    its cached compact rows (_certificate_from_compact).
    """
    return _certificate_from_compact([_compact_row(r) for r in rows],
                                     done_keys, capped, resolved)


class LedgerIndex:
    """Incrementally parsed results ledger (compact rows, see _compact_row).

    Parses only complete lines appended since the last call. A trailing line
    without its newline is parsed provisionally each call but not committed,
    so the rows always equal a full reparse of the file as it is now (torn
    JSON is skipped, as a full parse skips it). A full reparse happens when
    the file's identity changes, it is shorter than the parsed offset, or
    its first 4 KiB or the bytes just before the offset changed (rewritten
    in place).
    """
    HEAD = 4096
    TAIL = 256

    def __init__(self, path):
        self.path = path
        self.reparses = 0
        self._clear(None)

    def _clear(self, ident):
        self.ident = ident
        self.offset = 0
        self.head = b''
        self.tail = b''
        self.rows = []

    def _unchanged(self, f, size):
        if size < self.offset:
            return False
        if self.head:
            f.seek(0)
            if f.read(len(self.head)) != self.head:
                return False
        if self.tail:
            f.seek(self.offset - len(self.tail))
            if f.read(len(self.tail)) != self.tail:
                return False
        return True

    def refresh(self):
        try:
            st = os.stat(self.path)
        except OSError:
            self._clear(None)
            return []
        ident = (st.st_dev, st.st_ino)
        with open(self.path, 'rb') as f:
            if ident != self.ident or not self._unchanged(f, st.st_size):
                self._clear(ident)
                self.reparses += 1
            f.seek(self.offset)
            data = f.read()
        cut = data.rfind(b'\n') + 1
        complete, rest = data[:cut], data[cut:]
        for line in complete.split(b'\n'):
            cr = self._parse(line)
            if cr is not None:
                self.rows.append(cr)
        if complete:
            self.offset += len(complete)
            # Head check only covers committed bytes, so a provisional tail
            # that is later rewritten does not force a reparse.
            if len(self.head) < self.HEAD:
                self.head = (self.head + complete)[:min(self.HEAD, self.offset)]
            self.tail = (self.tail + complete)[-self.TAIL:]
        tail_row = self._parse(rest)
        return self.rows + [tail_row] if tail_row is not None else list(self.rows)

    @staticmethod
    def _parse(line):
        if not line.strip():
            return None
        try:
            return _compact_row(json.loads(line))
        except ValueError:
            return None  # torn/partial line: a full parse skips it too


_ledgers = {}
_ckpt_cache = {}  # path -> (mtime_ns, size, parsed json)
_expected_cache = {}  # (caps version, t) -> expected keys


def _read_checkpoint(p):
    st = os.stat(p)
    sig = (st.st_mtime_ns, st.st_size)
    hit = _ckpt_cache.get(p)
    if hit and hit[0] == sig:
        return hit[1], st.st_mtime
    with open(p) as src:
        d = json.load(src)
    _ckpt_cache[p] = (sig, d)
    return d, st.st_mtime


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
        where = {'dev': st.st_dev, 'ino': st.st_ino, 'offset': offset}
        if any(self.state.get(k) != v for k, v in where.items()):
            # Persist only on change: at a 1s tick an idle ledger would
            # otherwise rewrite the state file every second.
            self.state.update(where)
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


def _pct_floor(done, tot):
    """Percent to one decimal, never 100.0 before done == total."""
    if not tot:
        return 100.0
    pct = 100.0 * done / tot
    return 100.0 if done >= tot else min(99.9, math.floor(pct * 10) / 10)


def collect_state():
    try:
        live_caps.refresh()
    except (ValueError, OSError) as exc:
        print('Keeping last accepted exclusions:', exc, flush=True)

    def capped(case, t, delta, L):
        return ((case, t, delta, L) in live_caps.keys or
                L > _l_cap(case, t, delta, _degree_d(case, t, delta)))

    caps_sig = (live_caps.version, frozenset(live_caps.keys))
    if _expected_cache.get('sig') != caps_sig:
        _expected_cache.clear()
        _expected_cache['sig'] = caps_sig

    def expected_for(t):
        if t not in _expected_cache:
            _expected_cache[t] = _expected_keys(t, capped)
        return _expected_cache[t]

    # Worker appends rows concurrently; a tick can read a partial final line
    # (huge survivor rows). LedgerIndex parses only appended complete lines
    # and skips a torn tail exactly as a full reparse would; the next tick
    # sees the completed row. Never crash the watcher.
    path = str(RESULTS)
    index = _ledgers.get(path)
    if index is None:
        index = _ledgers[path] = LedgerIndex(path)
    rows = index.refresh()
    have = {(r['case'], r['t'], r['delta'], r['L']) for r in rows}
    # The committed ledger is the main file plus the per-cell files (cluster/ledger_archive.py).
    rows = rows + [r for r in archived_rows() if (r['case'], r['t'], r['delta'], r['L']) not in have]
    done_keys = {(r['case'], r['t'], r['delta'], r['L']) for r in rows}
    done_keys |= _queue_done_keys()
    done_keys |= archived_keys()

    resolved = recert_resolved()
    # Identity of FOUND survivors, so the dashboard can tell the expected
    # degree-38 witness (A17 d1 L1) from an unexpected valid Pisot.
    valid_cells = _valid_cells(rows, resolved)
    tot_surv_done = sum(r['n_surv'] for r in rows)
    strong = _strong_rechecks(resolved)
    dead_done = sum(r['n_empty'] - len(_overruled(r, strong)) for r in rows)
    valid_done = len(valid_cells)
    pend_done = tot_surv_done - dead_done - valid_done

    # What this node is working on: the test run's cells if it is in one, else
    # the proof's. Only proof work adds to the proof totals below.
    test = _test_run_state() if TEST_DIR else None
    work = test['work'] if test else _scan_checkpoints(CKPT_DIR, done_keys, capped)
    none = {'surv': 0, 'dead': 0, 'valid': 0, 'pending': 0}
    mine = none if test else work

    cov_by_t = []
    for t in range(8, 14):
        expected = expected_for(t)
        cov_by_t.append({'t': t, 'deg': f'{2*t+2}-{2*t+4}',
                         'done': len(expected & done_keys),
                         'total': len(expected)})

    # Per-quadrant completion for the dashboard coverage heatmap. Without
    # this the dashboard only knows aggregate done/total per t and can
    # only colour a quadrant green once the whole t row is complete.
    # Restricted to the heatmap grid (t=8..17, L=2..15) to keep the
    # status payload small.
    coverage_cells = [
        {'case': case, 't': t, 'delta': delta, 'L': L, 'state': 'done'}
        for (case, t, delta, L) in sorted(done_keys, key=_cell_sort_key)
        if isinstance(t, int) and isinstance(L, int)
        and 8 <= t <= 17 and 2 <= L <= 15
    ]

    done_nodes = test['done_nodes'] if test else sum(r['nodes'] for r in rows)
    return {
        # Compact rows (see _compact_row): cell key, Q_count, n_surv, nodes,
        # split.nodes_total; survivor bodies are not kept.
        'rows': rows,
        'completed_tasks': len(rows),
        'surv_done': tot_surv_done,
        'surv_active': mine['surv'],
        'dead_pisots': dead_done + mine['dead'],
        'valid_pisots': valid_done + mine['valid'],
        'valid_cells': valid_cells,
        'pending_lll': pend_done + mine['pending'],
        'active_nodes': work['active_nodes'],
        'done_nodes': done_nodes,
        'total_nodes': done_nodes + work['tot_nodes'],
        'active_tasks': work['active_tasks'],
        'inactive_checkpoints': work['inactive'],
        'coverage_by_t': cov_by_t,
        'coverage_cells': coverage_cells,
        'certificate_by_t': _certificate_from_compact(
            rows, done_keys, capped, resolved, expected_for),
        'run_mode': _feed_run_mode(),
        'test_run': test['run'] if test else None,
        'test_certificate_by_t': test['certificate_by_t'] if test else None,
    }


def _feed_run_mode():
    """This node's mode. A node in a test run never reports itself as proof."""
    mode = normalize_run_mode()
    return 'speculative' if TEST_DIR and mode == 'proof' else mode


def _scan_checkpoints(ckpt_dir, done_keys, capped):
    """Read the split checkpoints in ckpt_dir: the cells being worked on now
    (active_tasks) and the leftovers (inactive), with their counts."""
    cks = []
    inactive = []
    fresh = set()
    now = time.time()
    seen = set()
    for p in sorted(glob.glob(os.path.join(ckpt_dir, 'split_*.json'))):
        seen.add(p)
        try:
            d, mtime = _read_checkpoint(p)
            age = now - mtime
            key = d['case'], d['t'], d['delta'], d['L']
            reason = ('done' if key in done_keys else
                      'capped' if capped(*key) else None)
            if reason:
                inactive.append({'file': os.path.basename(p), 'reason': reason})
            else:
                cks.append((os.path.basename(p), d, age))
                if age <= ACTIVE_STALE_SEC:
                    fresh.add(key)
        except (ValueError, OSError, KeyError, TypeError):
            pass
    for p in [p for p in _ckpt_cache if p not in seen]:
        del _ckpt_cache[p]  # checkpoint archived/removed

    tot_nodes = sum(d.get('nodes_total', 0) for _, d, _ in cks)
    tot_surv_active = 0
    dead_active = valid_active = pend_active = 0

    ck_keys = {(d['case'], d['t'], d['delta'], d['L']) for _, d, _ in cks}
    active_tasks = []
    active_nodes = 0
    for fname, d, age in cks:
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
            'done': done, 'total': tot, 'pct': _pct_floor(done, tot),
            'nodes': d.get('nodes_total', 0),
            'Q': d.get('Q_count', 0),
            'surv': s_cnt,
            'dead_pisots': d_,
            'valid_pisots': v_,
            'pending_lll': p_,
            'ckpt_age_sec': round(max(0.0, age), 1),
            'state': state,
            'waiting_on': waiting_on,
        })
        if isinstance(d.get('stage'), dict):  # checker run: survivors per stage now
            active_tasks[-1]['stage'] = d['stage']
    return {'active_tasks': active_tasks, 'inactive': inactive,
            'active_nodes': active_nodes, 'tot_nodes': tot_nodes,
            'surv': tot_surv_active, 'dead': dead_active,
            'valid': valid_active, 'pending': pend_active}


GRID_L = range(2, 16)  # the heatmap's columns
_run_file = {'sig': None, 'data': None}


def _read_run_file(path):
    """The worker's run.json (cached), or None before the worker wrote it. A
    failed read keeps the last good copy."""
    try:
        st = os.stat(path)
        sig = (path, st.st_mtime_ns, st.st_size)
        if sig != _run_file['sig']:
            with open(path) as f:
                data = json.load(f)
            data['keys'] = frozenset((c, int(t), int(d), int(L))
                                     for c, t, d, L in data['cells'])
            _run_file['sig'], _run_file['data'] = sig, data
    except (OSError, ValueError, KeyError, TypeError):
        if (_run_file['sig'] or (None,))[0] != path:
            return None
    return _run_file['data']


def _test_file(name):
    try:
        with open(os.path.join(TEST_DIR, name)) as f:
            return f.read().strip()
    except OSError:
        return ''


PIECES_MAX_AGE_SEC = 120
_PIECE_CELL_RE = re.compile(r'^([AB])_(\d+)_d([01])_L(\d+)$')


def _pieces_doc():
    """Fresh parsed pieces.json written by piece_worker.py, or None."""
    try:
        with open(os.path.join(TEST_DIR, 'pieces.json')) as f:
            doc = json.load(f)
        if not isinstance(doc, dict) or time.time() - float(doc['ts']) > PIECES_MAX_AGE_SEC:
            return None
        return doc
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _pieces_active_tasks(doc, test_run_id):
    """Build active_tasks entries from pieces.json so DynamoDB piece-queue runs
    highlight their active cells and progress bars on the dashboard grid."""
    if not doc:
        return [], 0, 0
    age = round(max(0.0, time.time() - float(doc['ts'])), 1)
    tasks, tot_nodes, tot_surv = [], 0, 0
    for ckey, c in sorted((doc.get('cells') or {}).items()):
        m = _PIECE_CELL_RE.match(str(ckey))
        if not m or not isinstance(c, dict):
            continue
        case, t, delta, L = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))
        done, total = int(c.get('done', 0)), int(c.get('total', 0))
        nodes = int(c.get('nodes', 0))
        surv = int(c.get('surv', 0))
        tot_nodes += nodes
        tot_surv += surv
        tasks.append({
            'label': f'{case}{t} d{delta} L{L}',
            'case': case, 't': t, 'delta': delta, 'L': L,
            'done': done, 'total': total, 'pct': _pct_floor(done, total),
            'nodes': nodes, 'Q': int(c.get('Q', 0)), 'surv': surv,
            'dead_pisots': 0, 'valid_pisots': 0, 'pending_lll': 0,
            'ckpt_age_sec': age, 'state': 'running', 'waiting_on': None,
            'test_run': test_run_id,
        })
    return tasks, tot_nodes, tot_surv


def _pieces_action_counts(doc):
    """Map pieces.json counters onto dashboard ACTION_NAMES for the event icons."""
    c = (doc or {}).get('counters') or {}
    if not isinstance(c, dict) or not c:
        return {}
    return {
        'claim': int(c.get('pieces_claimed', 0)),
        'steal': int(c.get('pieces_stolen', 0)),
        'split': int(c.get('pieces_committed_split', 0)),
        'timeout': int(c.get('pieces_timeouts', 0)),
        'qcache': int(c.get('pieces_qcache', 0)),
        'waiting': int(c.get('pieces_waiting', 0)),
        'release': int(c.get('leases_released', 0)),
        'complete': int(c.get('cells_assembled', 0)),
        'fault': int(c.get('pieces_refused', 0)) + int(c.get('seals_failed', 0))
                 + int(c.get('pieces_faults', 0)),
    }


def _merge_pieces_actions(snap, doc=None):
    """Overlay fresh pieces.json counts onto action_feed counts so DynamoDB
    piece-queue runs populate the dashboard event icons live."""
    if not TEST_DIR:
        return snap
    doc = _pieces_doc() if doc is None else doc
    extra = _pieces_action_counts(doc)
    if not extra:
        return snap
    counts = dict((snap or {}).get('counts') or {})
    for k, v in extra.items():
        counts[k] = max(int(counts.get(k, 0)), int(v))
    out = dict(snap or {})
    out['counts'] = counts
    return out


def _pieces_state(doc=None):
    """The piece queue's counts (pieces.json, written by piece_worker.py), summed over the cells it is
    working on, or None when this run does not use the queue or the file has gone quiet."""
    doc = _pieces_doc() if doc is None else doc
    if doc is None:
        return None
    try:
        total = {k: 0 for k in ('total', 'open', 'leased', 'expired', 'done')}
        for c in (doc.get('cells') or {}).values():
            for k in total:
                total[k] += int(c.get(k, 0))
        fleet = doc.get('fleet') or {}
        return dict(total, ts=int(doc['ts']), cells=len(doc.get('cells') or {}),
                    cells_done=int(doc.get('cells_done', 0)),
                    nodes=int(fleet.get('nodes', 0)), cores=int(fleet.get('cores', 0)),
                    idle_cores=int(fleet.get('idle_cores', 0)))
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def _pieces_ddb(doc=None):
    """Optional DynamoDB capacity/demand object from pieces.json, or None when absent."""
    doc = _pieces_doc() if doc is None else doc
    if doc is None:
        return None
    raw = doc.get('ddb')
    if not isinstance(raw, dict):
        return None
    try:
        actual = int(raw.get('actual', 25))
        if actual <= 0:
            actual = 25
    except (ValueError, TypeError):
        actual = 25
    try:
        cap_max = int(raw.get('max', 200))
        if cap_max <= 0:
            cap_max = 200
    except (ValueError, TypeError):
        cap_max = 200
    try:
        wanted_s = max(0.0, round(float(raw.get('wanted_s', 0) or 0), 1))
    except (ValueError, TypeError):
        wanted_s = 0.0
    try:
        paced_s = max(0.0, round(float(raw.get('paced_s', 0) or 0), 1))
    except (ValueError, TypeError):
        paced_s = 0.0
    try:
        sdk_retried = max(0, int(raw.get('sdk_retried', 0) or 0))
    except (ValueError, TypeError):
        sdk_retried = 0
    out = {
        'actual': actual,
        'max': cap_max,
        'wanted_s': wanted_s,
        'paced_s': paced_s,
        'sdk_retried': sdk_retried,
    }
    table = raw.get('table')
    if isinstance(table, str) and re.fullmatch(r'[A-Za-z0-9._-]{3,255}', table):
        out['table'] = table       # only for a table other than the default one (cluster/piece_queue_dynamo.py)
    return out


def _test_stages():
    """A checker run's totals (check_run.py writes stages.json), or None."""
    try:
        data = json.loads(_test_file('stages.json') or 'null')
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _test_finished_ts(complete):
    """When every cell of the run was first seen done, kept in the run folder
    so a watcher restart or a page reload does not show a finished run again."""
    if not complete:
        return None
    saved = _test_file('finished')
    if saved.isdigit():
        return int(saved)
    now = int(time.time())
    try:
        with open(os.path.join(TEST_DIR, 'finished'), 'w') as f:
            f.write(str(now))
    except OSError:
        pass
    return now


def _test_run_state():
    """The test run as the dashboard draws it.

    The cell list comes from the worker's own run.json, never from a copy of
    the caps here, so the row shows exactly the cells the run covers. Done
    cells are this node's results plus the shared test queue's done markers
    (cells other nodes finished). One character per cell of the L=2..15 grid:
    d done, f done with a failed certificate group (certificate checks only), p in the
    run and not done, x not part of the run (excluded).
    """
    run = _read_run_file(os.path.join(TEST_DIR, 'run.json')) or {}
    keys = run.get('keys', frozenset())
    path = os.path.join(TEST_DIR, 'results.jsonl')
    index = _ledgers.get(path)
    if index is None:
        index = _ledgers[path] = LedgerIndex(path)
    rows = index.refresh()
    done = {(r['case'], r['t'], r['delta'], r['L']) for r in rows}
    if TEST_QUEUE:
        done |= _queue_done_keys(TEST_QUEUE)
    resolved = recert_resolved([os.path.join(TEST_DIR, 'recert_results.jsonl')])

    def outside(case, t, delta, L):
        return (case, t, delta, L) not in keys
    work = _scan_checkpoints(os.path.join(TEST_DIR, 'ckpt'), done, outside)
    # run.sh writes why this node stopped working on the run (failed, stopped,
    # idle). The dashboard drops a run once no node is working on it.
    ended = _test_file('ended')[:40] or None
    pieces_doc = _pieces_doc()
    if ended:
        work.update(active_tasks=[], active_nodes=0)
    elif not work['active_tasks'] and pieces_doc is not None:
        # DynamoDB piece-queue runs do not write split_*.json checkpoints; build
        # active cell entries from pieces.json so the grid lights up per node.
        pq_tasks, pq_nodes, pq_surv = _pieces_active_tasks(pieces_doc, TEST_RUN_ID)
        if pq_tasks:
            work['active_tasks'] = pq_tasks
            work['active_nodes'] += pq_nodes
            work['surv'] += pq_surv
    for a in work['active_tasks']:
        a['test_run'] = TEST_RUN_ID

    # A certificate check, a recheck, or a program run, names the cells that failed: drawn red.
    stages = _test_stages() if run.get('work') in ('certs', 'program', 'foreign', 'recheck') else None
    failed = set((stages or {}).get('failed_cells') or ())
    recheck = run.get('work') == 'recheck'
    by_t = {}
    for k in keys:
        by_t.setdefault(k[1], set()).add(k)
    grid = []
    for t in sorted(by_t):
        if not 8 <= t <= 17:
            continue
        cells = {}
        for case in ('A', 'B'):
            for delta in (0, 1):
                cells[f'{case}{delta}'] = ''.join(
                    'x' if (case, t, delta, L) not in by_t[t]
                    # a recheck cell with a failed group has no results row, so it is never in done
                    else 'f' if recheck and f'{case}|{t}|{delta}|{L}' in failed
                    else 'p' if (case, t, delta, L) not in done
                    else 'f' if f'{case}|{t}|{delta}|{L}' in failed else 'd'
                    for L in GRID_L)
        fin = by_t[t] & done
        grid.append({'t': t, 'total': len(by_t[t]), 'done': len(fin),
                     'off_grid_done': sum(1 for k in fin if k[3] not in GRID_L),
                     'cells': cells})
    cert = [c for c in _certificate_from_compact(
        rows, done, outside, resolved, lambda t: by_t.get(t, set()))
        if c['t'] in by_t]
    return {
        'work': work,
        'done_nodes': sum(r['nodes'] for r in rows),
        'certificate_by_t': cert,
        'run': {
            'id': TEST_RUN_ID,
            'shared': bool(TEST_QUEUE),
            # Nodes in one run must cover the same cells; the dashboard says
            # so if these differ.
            'cells_sha': hashlib.sha256(json.dumps(sorted(keys)).encode())
                         .hexdigest()[:12] if keys else None,
            'kind': run.get('kind'), 'by': run.get('by'), 'about': run.get('about'),
            'searcher': run.get('searcher'), 'verifier': run.get('verifier'),
            'started_ts': run.get('started_ts'),
            # 'survivors' for a checker run (check_run.py), 'certs' for a
            # certificate check (certcheck_run.py), and its totals. 'recheck' for the exact recheck of saved
            # certificates (recheck_run.py), likewise with totals. 'program' for a program job
            # (cluster/node/program_job.py) whose program writes its own cells and steps.
            'work': run.get('work'),
            'stages': _test_stages() if run.get('work') in ('survivors', 'certs', 'program', 'foreign', 'recheck') else None,
            # The piece queue's counts (docs/PIECE_QUEUE.md); None unless the run uses it.
            'pieces': _pieces_state(pieces_doc),
            'caps_mode': run.get('caps_mode'),
            'sub_timeout': run.get('sub_timeout'),
            'git_sha': (run.get('git_sha') or '')[:12] or None,
            'total': len(keys), 'done': len(keys & done),
            'finished_ts': _test_finished_ts(bool(keys) and keys <= done),
            'ended': ended,
            'rows': grid,
            'surv': sum(r['n_surv'] for r in rows) + work['surv'],
            'dead': sum(r['n_empty'] - len(_overruled(r, _strong_rechecks(resolved))) for r in rows) + work['dead'],
            'valid': len(_valid_cells(rows, resolved)) + work['valid'],
            'valid_cells': _valid_cells(rows, resolved),
        },
    }


def _cell_sort_key(k):
    return tuple((0, x) if isinstance(x, (int, float)) else (1, str(x)) for x in k)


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
        n_surv = r['n_surv'] if 'n_surv' in r else len(r.get('survivors') or [])
        lines.append(
            f"NEW {r['case']}{r['t']} d{r['delta']} L{r['L']} s={n_surv}"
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


def upload_gcs(local_path, gcs_uri, content_type='application/json', timeout=15,
               content_encoding=None):
    gcloud = shutil.which('gcloud') or os.path.expanduser('~/google-cloud-sdk/bin/gcloud')
    if not (gcloud and os.path.exists(gcloud)):
        return False
    try:
        r = subprocess.run(
            [gcloud, 'storage', 'cp', local_path, gcs_uri,
             '--cache-control=no-cache, max-age=0', f'--content-type={content_type}', '--quiet']
            + ([f'--content-encoding={content_encoding}'] if content_encoding else []),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout, check=False,
        )
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def upload_s3(local_path, s3_uri, content_type='application/json', timeout=15,
              content_encoding=None):
    aws = shutil.which('aws') or os.path.expanduser('~/.local/bin/aws')
    if not (aws and os.path.exists(aws)):
        return False
    try:
        r = subprocess.run(
            [aws, 's3', 'cp', local_path, s3_uri,
             '--cache-control', 'no-cache, max-age=0', '--content-type', content_type, '--only-show-errors']
            + (['--content-encoding', content_encoding] if content_encoding else []),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout, check=False,
        )
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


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

    def _chunk_uri(self, start, end, gen=None):
        g = self.state['generation'] if gen is None else gen
        return (f"{self.dest_root}/shadow/{self.shard}/"
                f"gen{g:04d}/"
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
        gen = int(self.state['generation'])
        if (self.state['ino'] is not None
                and (st.st_dev, st.st_ino) != (self.state['dev'], self.state['ino'])):
            offset = 0
            gen += 1
        elif st.st_size < offset:
            offset = 0
            gen += 1
        if st.st_size == offset:
            self.state['dev'], self.state['ino'] = st.st_dev, st.st_ino
            self.state['generation'] = gen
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
                    gen += 1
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
            self.state['dev'], self.state['ino'] = st.st_dev, st.st_ino
            self.state['generation'] = gen
            self.state['offset'] = offset
            self._save_state()
            return
        chunk = data[:cut + 1]
        end = offset + len(chunk)
        tmp = self.path + '.egress.tmp'
        with open(tmp, 'wb') as f:
            f.write(chunk)
        try:
            ok = self.uploader(tmp, self._chunk_uri(offset, end, gen=gen))
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        if not ok:
            print('  [warn] shadow egress upload failed; will retry', flush=True)
            self.state['dev'], self.state['ino'] = st.st_dev, st.st_ino
            self.state['generation'] = gen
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
        self.state['dev'], self.state['ino'] = st.st_dev, st.st_ino
        self.state['generation'] = gen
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


def _s3_putter(s3_uri):
    """A fast in-process S3 PUT for the status JSON, or None.

    `aws s3 cp` starts a Python interpreter per call (~1s), too slow for a
    1s publish. Queue nodes already import boto3/botocore for the S3 work
    queue (cluster/s3_queue.py); where botocore is missing, the status
    upload falls back to upload_s3 (the CLI) and the measured
    publish_period_sec tells the dashboard the slower cadence.
    """
    if not s3_uri.startswith('s3://'):
        return None
    bucket, _, key = s3_uri[5:].partition('/')
    if not (bucket and key):
        return None
    lib = os.environ.get('PISOT_AWS_LIB_DIR')   # the pinned library, when it is on (run.sh)
    if lib and lib not in sys.path:
        sys.path.insert(0, lib)
    try:
        import botocore.session
        client = botocore.session.get_session().create_client('s3')
    except Exception:
        return None

    def put(gz):
        client.put_object(Bucket=bucket, Key=key, Body=gz,
                          ContentType='application/json',
                          ContentEncoding='gzip',
                          CacheControl='no-cache, max-age=0')
        return True
    return put


class Publisher:
    """Uploads the newest status payload off the tick thread.

    The tick hands over each payload with submit() and never waits on the
    network. A background thread uploads whatever is newest when it is
    free (latest wins), so a slow upload drops intermediate payloads
    instead of delaying the tick or building a backlog. `period_sec` is the
    measured time between successful uploads (EWMA); the payload carries it
    so the dashboard can judge staleness against the real cadence.
    """

    def __init__(self, sinks, clock=time.monotonic):
        self.sinks = list(sinks)  # [(name, fn(text) -> bool)]
        self.clock = clock
        self.period_sec = None
        self.last_ok = None
        self.published = 0
        self.failures = 0
        self._cv = threading.Condition()
        self._pending = None
        self._busy = False
        self._last_err = (None, 0.0)
        self._thread = None
        if self.sinks:
            self._thread = threading.Thread(target=self._run, daemon=True,
                                            name='status-publisher')
            self._thread.start()

    def submit(self, text):
        if not self.sinks:
            return
        with self._cv:
            self._pending = text
            self._cv.notify()

    def wait_idle(self, timeout=10.0):
        """Block until the newest payload is uploaded (tests, --once)."""
        end = time.monotonic() + timeout
        with self._cv:
            while self._pending is not None or self._busy:
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self._cv.wait(left)
        return True

    def _log(self, msg):
        last, at = self._last_err
        now = time.monotonic()
        if msg != last or now - at >= 300:
            print(f'  [warn] status publish: {msg}', flush=True)
            self._last_err = (msg, now)

    def _run(self):
        while True:
            with self._cv:
                while self._pending is None:
                    self._cv.wait()
                text, self._pending = self._pending, None
                self._busy = True
            ok = True
            for name, fn in self.sinks:
                try:
                    if not fn(text):
                        ok = False
                        self._log(f'{name} upload failed')
                except Exception as exc:
                    ok = False
                    self._log(f'{name}: {type(exc).__name__}: {exc}')
            now = self.clock()
            if ok:
                if self.last_ok is not None:
                    gap = now - self.last_ok
                    self.period_sec = (gap if self.period_sec is None
                                       else 0.8 * self.period_sec + 0.2 * gap)
                self.last_ok = now
                self.published += 1
            else:
                self.failures += 1
            with self._cv:
                self._busy = False
                self._cv.notify_all()


_WS_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'

# Fields of the full status that change every second, plus the small ones
# the dashboard needs to render a node card from a pulse alone. The heavy
# parts (coverage_cells, certificate_by_t, history, inactive checkpoints)
# change only when a cell finishes and travel in the full upload, which is
# sent immediately when they change (see main()).
PULSE_FIELDS = (
    'updated_ts', 'updated_ms', 'host', 'vcpus', 'elapsed_sec',
    'cum_elapsed_sec', 'est_usd', 'cum_usd', 'hourly_usd', 'current_nps', 'cpu_pct', 'unmanaged',
    'completed_tasks', 'session_completed', 'surv_done', 'surv_active',
    'dead_pisots', 'valid_pisots', 'valid_cells', 'budget_cap_usd',
    'pending_lll', 'active_nodes', 'run_mode', 'active_tasks', 'tick_ms',
    'test_run', 'ddb', 'grace_until', 'grace_stay')
PULSE_RECENT = 8
# A busy node has more than PULSE_RECENT events between two pulses. Events this
# young all travel (each with its exact time, `ts`), so the page can play them
# back at their real spacing; a quiet node's pulse stays small.
PULSE_BURST = 24
PULSE_BURST_SEC = 2.0


def read_last_drain(ledger_path):
    """How the last requested stop went (worker.py writes it), or None."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(ledger_path)),
                               'last_drain.json')) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def _event_time(ev):
    """An event's `ts` (the worker's clock, to the millisecond) as epoch seconds, or None."""
    try:
        return datetime.datetime.fromisoformat(
            str(ev.get('ts')).replace('Z', '+00:00')).timestamp()
    except (ValueError, AttributeError):
        return None


def _pulse_recent(recent, now=None):
    """The last PULSE_RECENT events, but with the newest of each action first
    in line for a slot: a burst of splits must not hide the one steal.
    Events of the last PULSE_BURST_SEC all go, up to PULSE_BURST."""
    recent = list(recent or [])
    slots = PULSE_RECENT
    if now is not None and len(recent) > PULSE_RECENT:
        young = 0
        for ev in reversed(recent[-PULSE_BURST:]):
            at = _event_time(ev)
            if at is None or now - at > PULSE_BURST_SEC:
                break
            young += 1
        slots = max(slots, young)
    newest = {}
    for i, ev in enumerate(recent):
        newest[ev.get('action')] = i
    keep = sorted(newest.values())[-slots:]
    for i in range(len(recent) - 1, -1, -1):
        if len(keep) >= slots:
            break
        if i not in keep:
            keep.append(i)
    return [recent[i] for i in sorted(keep)]


def pulse_payload(full, feed, interval, period):
    """The per-second pulse for the relay: a subset of the full status."""
    p = {k: full[k] for k in PULSE_FIELDS if k in full}
    if isinstance(p.get('test_run'), dict):       # the page keeps the description from the full file
        p['test_run'] = {k: v for k, v in p['test_run'].items() if k != 'about'}
    af = full.get('action_feed') or {}
    p['action_feed'] = {'counts': af.get('counts', {}),
                        'recent': _pulse_recent(af.get('recent'), (full.get('updated_ms') or 0) / 1000),
                        'since_ts': af.get('since_ts')}
    p.update({'v': 1, 'kind': 'pulse', 'feed': feed,
              'publish_interval_sec': interval,
              'publish_period_sec': round(period or interval, 3)})
    return p


def _feed_id(s3_uri='', gcs_uri='', shard=''):
    """Dashboard feed key: the status object's name without .json
    (status_aws_east2), else the sanitized shard name."""
    uri = s3_uri or gcs_uri
    if uri:
        name = uri.rstrip('/').rsplit('/', 1)[-1]
        if name.endswith('.json'):
            name = name[:-5]
        name = re.sub(r'[^A-Za-z0-9_.-]+', '_', name)[:64]
        if name:
            return name
    return _sanitize_shard(shard or platform.node())[:64]


class PulseSender:
    """One WebSocket to the pulse relay (cluster/relay), newest pulse wins.

    Standard library only: shards take code by single-file checkout, so
    the watcher cannot rely on new packages. Like Publisher, submit()
    never blocks the tick; a background thread sends the newest pulse,
    answers pings, sends a keepalive ping when idle, and reconnects with
    backoff (1s doubling to 60s). The relay authenticates nodes by bearer
    token; the token comes from the environment, never from argv or git.
    """

    def __init__(self, base_url, token, feed, timeout=10.0,
                 clock=time.monotonic, keepalive_sec=15.0):
        u = urllib.parse.urlsplit(base_url)
        if u.scheme not in ('https', 'wss', 'http', 'ws') or not u.hostname:
            raise ValueError(f'bad pulse relay URL scheme/host: {u.scheme!r}')
        self.tls = u.scheme in ('https', 'wss')
        self.host = u.hostname
        self.port = u.port or (443 if self.tls else 80)
        self.path = (u.path.rstrip('/') + '/node?feed=' +
                     urllib.parse.quote(feed, safe=''))
        self.token, self.feed, self.timeout = token, feed, timeout
        self.clock, self.keepalive_sec = clock, keepalive_sec
        self.sent = 0
        self.failures = 0
        self.connects = 0
        self.period_sec = None
        self.last_ok = None
        self._cv = threading.Condition()
        self._pending = None
        self._sock = None
        self._buf = b''
        self._stop = False
        self._last_err = (None, 0.0)
        self._last_conn_log = 0.0
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name='pulse-sender')
        self._thread.start()

    @staticmethod
    def viewer_url(base_url):
        """The read-only URL the dashboard connects to (…/ws)."""
        u = urllib.parse.urlsplit(base_url)
        scheme = 'wss' if u.scheme in ('https', 'wss') else 'ws'
        return f'{scheme}://{u.netloc}{u.path.rstrip("/")}/ws'

    @property
    def connected(self):
        return self._sock is not None

    def submit(self, text):
        with self._cv:
            self._pending = text
            self._cv.notify()

    def close(self):
        with self._cv:
            self._stop = True
            self._cv.notify_all()
        self._thread.join(timeout=5)
        self._drop()

    def _log(self, msg):
        last, at = self._last_err
        now = time.monotonic()
        if msg != last or now - at >= 300:
            print(f'  [warn] pulse relay: {msg}', flush=True)
            self._last_err = (msg, now)

    def _run(self):
        backoff = 1.0
        while True:
            with self._cv:
                if self._pending is None and not self._stop:
                    self._cv.wait(timeout=self.keepalive_sec)
                if self._stop:
                    return
                text, self._pending = self._pending, None
            try:
                if self._sock is None:
                    self._connect()
                self._drain()
                if text is None:
                    self._frame(0x9, b'keepalive')
                else:
                    self._frame(0x1, text.encode('utf-8'))
                    now = self.clock()
                    if self.last_ok is not None:
                        gap = now - self.last_ok
                        self.period_sec = (gap if self.period_sec is None
                                           else 0.8 * self.period_sec + 0.2 * gap)
                    self.last_ok = now
                    self.sent += 1
                backoff = 1.0
            except Exception as exc:
                self.failures += 1
                self._log(f'{type(exc).__name__}: {exc}')
                self._drop()
                with self._cv:
                    if text is not None and self._pending is None:
                        self._pending = text  # resend the newest after reconnect
                    deadline = self.clock() + backoff
                    while not self._stop:
                        rem = deadline - self.clock()
                        if rem <= 0:
                            break
                        self._cv.wait(timeout=rem)
                backoff = min(60.0, backoff * 2)

    def _drop(self):
        sock, self._sock, self._buf = self._sock, None, b''
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def _connect(self):
        sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        try:
            if self.tls:
                sock = ssl.create_default_context().wrap_socket(
                    sock, server_hostname=self.host)
            key = base64.b64encode(os.urandom(16)).decode()
            host = self.host if self.port in (80, 443) else f'{self.host}:{self.port}'
            sock.sendall((
                f'GET {self.path} HTTP/1.1\r\nHost: {host}\r\n'
                'Upgrade: websocket\r\nConnection: Upgrade\r\n'
                f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n'
                f'Authorization: Bearer {self.token}\r\n'
                'User-Agent: pisot-watch-status\r\n\r\n').encode())
            resp = b''
            while b'\r\n\r\n' not in resp:
                chunk = sock.recv(4096)
                if not chunk:
                    raise ConnectionError('relay closed during handshake')
                resp += chunk
                if len(resp) > 16384:
                    raise ConnectionError('relay handshake too long')
            head, _, rest = resp.partition(b'\r\n\r\n')
            lines = head.decode('latin-1').split('\r\n')
            if lines[0].split(' ')[1:2] != ['101']:
                raise ConnectionError(f'relay refused: {lines[0][:80]}')
            hdrs = {k.strip().lower(): v.strip() for k, _, v in
                    (ln.partition(':') for ln in lines[1:])}
            want = base64.b64encode(hashlib.sha1(
                (key + _WS_GUID).encode()).digest()).decode()
            if hdrs.get('sec-websocket-accept') != want:
                raise ConnectionError('relay sent a bad Sec-WebSocket-Accept')
        except BaseException:
            sock.close()
            raise
        self._sock, self._buf = sock, rest
        self.connects += 1
        now = time.monotonic()
        if self.connects == 1 or now - self._last_conn_log >= 300:
            print(f'  pulse relay: connected to {self.host} as feed {self.feed} '
                  f'(connection {self.connects})', flush=True)
            self._last_conn_log = now

    def _frame(self, opcode, payload):
        n = len(payload)
        head = bytearray([0x80 | opcode])
        if n < 126:
            head.append(0x80 | n)
        elif n < 65536:
            head.append(0x80 | 126)
            head += n.to_bytes(2, 'big')
        else:
            head.append(0x80 | 127)
            head += n.to_bytes(8, 'big')
        mask = os.urandom(4)
        head += mask
        if n:
            stream = (mask * (n // 4 + 1))[:n]
            payload = (int.from_bytes(payload, 'big') ^
                       int.from_bytes(stream, 'big')).to_bytes(n, 'big')
        self._sock.sendall(bytes(head) + payload)

    def _drain(self):
        """Read whatever the relay sent, without blocking: answer pings,
        surface a close as an error so the loop reconnects."""
        while True:
            ready = select.select([self._sock], [], [], 0)[0]
            if not ready and not (self.tls and self._sock.pending()):
                break
            data = self._sock.recv(65536)
            if not data:
                raise ConnectionError('relay closed the connection')
            self._buf += data
        buf = self._buf
        while len(buf) >= 2:
            op, n, i = buf[0] & 0x0F, buf[1] & 0x7F, 2
            if n == 126:
                if len(buf) < 4:
                    break
                n, i = int.from_bytes(buf[2:4], 'big'), 4
            elif n == 127:
                if len(buf) < 10:
                    break
                n, i = int.from_bytes(buf[2:10], 'big'), 10
            if buf[1] & 0x80:
                i += 4  # servers do not mask; skip a mask if one is sent
            if len(buf) < i + n:
                break
            payload, buf = buf[i:i + n], buf[i + n:]
            if op == 0x8:
                code = int.from_bytes(payload[:2], 'big') if len(payload) >= 2 else 1005
                raise ConnectionError(
                    f'relay closed ({code}) {payload[2:].decode("utf-8", "replace")[:80]}')
            if op == 0x9:
                self._frame(0xA, payload)
        self._buf = buf


def schedule_loop(tick, interval, clock=time.monotonic, sleep=time.sleep,
                  max_ticks=None, on_error=None):
    """Call tick() every `interval` seconds, measured from tick start.

    The period is the interval, not interval + tick time. A tick that runs
    past its slot skips the missed slots (no catch-up burst). A tick that
    raises is reported via on_error and the loop keeps going: the watcher
    is a sidecar nobody restarts. Returns the number of ticks run.
    """
    n = 0
    due = clock()
    while max_ticks is None or n < max_ticks:
        try:
            tick()
        except Exception as exc:  # KeyboardInterrupt still stops the loop
            if on_error:
                on_error(exc)
        n += 1
        due += interval
        now = clock()
        if now >= due:
            due += (int((now - due) // interval) + 1) * interval
        if max_ticks is None or n < max_ticks:
            sleep(max(0.0, due - clock()))
    return n


class RateLimit:
    """True at most once per `every` seconds (first call is True)."""

    def __init__(self, every, clock=time.monotonic):
        self.every, self.clock, self.at = float(every), clock, None

    def ready(self, force=False):
        now = self.clock()
        if force or self.at is None or now - self.at >= self.every:
            self.at = now
            return True
        return False


def read_disk(path):
    """How full the disk holding `path` is, in the clouds' own GB (2**30 bytes), or None.

    Measured, not planned: docs/fleet.json has the planned size. The feed carries
    no path, only the three numbers (the feed is public)."""
    try:
        u = shutil.disk_usage(path)
    except (OSError, ValueError):
        return None
    gb = float(1 << 30)
    return {'total_gb': round(u.total / gb, 1), 'used_gb': round(u.used / gb, 1),
            'free_gb': round(u.free / gb, 1)}


def should_send_notice(new_valid, new_test_valid):
    """The only phone notices watch_status sends: a newly found valid Pisot,
    in the proof or in a test run. There is no periodic status snapshot, on
    any channel, whatever flags the launcher passed (docs/NOTIFICATIONS.md).
    The snapshot text still prints to the console, which is not a notice."""
    return bool(new_valid or new_test_valid)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--once', action='store_true')
    ap.add_argument('--grace-file', default='',
                    help="the countdown file wind_down.py writes while the node waits to power off "
                         "(payload fields grace_until, grace_stay), so the dashboard can show the grace period")
    ap.add_argument('--powering-off', action='store_true',
                    help='mark this upload as the last one before the machine powers itself off '
                         '(payload field powering_off), so the dashboard need not wait for the cloud to say so')
    ap.add_argument('-i', '--interval', type=float,
                    default=float(os.environ.get('PISOT_STATUS_INTERVAL', '0.5')),
                    help='seconds between ticks, measured from tick start: the '
                         'pulse cadence and the local status file '
                         '(default 0.5; PISOT_STATUS_INTERVAL)')
    ap.add_argument('--full-interval', type=float,
                    default=float(os.environ.get('PISOT_STATUS_FULL_SEC', '30')),
                    help='seconds between full (gzipped) status uploads to S3/GCS; '
                         'also sent at once when cells/certificates/FOUND change '
                         '(default 30; PISOT_STATUS_FULL_SEC)')
    ap.add_argument('--pulse-url', type=str,
                    default=os.environ.get('PISOT_PULSE_URL', ''),
                    help='pulse relay base URL (cluster/relay); token from '
                         'PISOT_PULSE_TOKEN. Empty: no pulse, full uploads only')
    ap.add_argument('--feed-id', type=str, default='',
                    help='dashboard feed key (default: status object name)')
    ap.add_argument('--history-sec', type=float,
                    default=float(os.environ.get('PISOT_HISTORY_SEC', '30')),
                    help='seconds between sparkline history points (60 kept)')
    ap.add_argument('--notify-sec', type=float,
                    default=float(os.environ.get('PISOT_NOTIFY_SEC', '300')),
                    help='ignored: periodic status snapshots are off entirely; '
                         'only valid-Pisot alerts are sent')
    ap.add_argument('--telegram', action='store_true')
    ap.add_argument('--telegram-token-file', type=str, default='')
    ap.add_argument('--telegram-chat-id', type=str, default='')
    ap.add_argument('--ntfy-topic', type=str, default='')
    ap.add_argument('--ntfy-alerts-only', action='store_true',
                    help='accepted and ignored: notices are always alerts-only now')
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
        shard=(f'test-{TEST_RUN_ID}-' if TEST_DIR else '')
        + (args.shadow_shard or platform.node()),
        dest_root=shadow_root,
        uploader=shadow_upload,
        interval_sec=args.shadow_egress_interval,
        max_bytes=args.shadow_egress_max_bytes,
        enabled=(os.environ.get('PISOT_SHADOW_EGRESS', '1') != '0'
                 and os.environ.get('PISOT_SHADOW_LEDGER', '1') != '0'),
    )

    # Metering: what this node actually sends, so a later report can say
    # whether the traffic justifies the relay (analysis/feed_meter.py).
    meter = {'since_ts': int(time.time()), 'full_uploads': 0, 'full_bytes': 0,
             'full_failures': 0, 'pulses': 0, 'pulse_bytes': 0}

    def _sink(name, fn, every=0.0):
        """Wrap an uploader; `every` > 0 throttles it (skips count as ok)."""
        gate = RateLimit(every) if every > 0 else None

        def run(item):
            if gate and not gate.ready():
                return True
            return fn(item)
        return name, run

    def _gz_file(gz):
        path = (args.status_json or os.path.join(BASE, 'status_live.json')) + '.gz'
        with open(path + '.tmp', 'wb') as f:
            f.write(gz)
        os.replace(path + '.tmp', path)
        return path

    def _metered(name, fn):
        def run(item):
            ok = fn(item)
            if ok:
                meter['full_uploads'] += 1
                meter['full_bytes'] += len(item['gz'])
            else:
                meter['full_failures'] += 1
            return ok
        return _sink(name, run)

    # The full status goes up gzipped (Content-Encoding: gzip; browsers
    # decompress it transparently): ~33 KB -> ~3.5 KB per upload.
    sinks = []
    if args.s3_uri:
        put = _s3_putter(args.s3_uri)
        sinks.append(_metered('s3', (lambda item: put(item['gz'])) if put else (
            lambda item: upload_s3(_gz_file(item['gz']), args.s3_uri,
                                   content_encoding='gzip'))))
    if args.gcs_uri:
        sinks.append(_metered('gcs', lambda item: upload_gcs(
            _gz_file(item['gz']), args.gcs_uri, content_encoding='gzip')))
    if args.gist_id and gh_token:
        # GitHub's API limit is 5000 requests/hour: keep the gist at 30s.
        sinks.append(_sink('gist', lambda item: upload_gist(item['text'], args.gist_id,
                                                            gh_token) or True,
                           every=30.0))
    publisher = Publisher(sinks)

    feed_id = args.feed_id or _feed_id(args.s3_uri, args.gcs_uri, args.shadow_shard)
    pulse_token = os.environ.get('PISOT_PULSE_TOKEN', '').strip()
    pulse = None
    if args.pulse_url and pulse_token and not args.once:
        try:
            pulse = PulseSender(args.pulse_url, pulse_token, feed_id)
        except ValueError as exc:
            print(f'  [warn] pulse relay disabled: {exc}', flush=True)
    elif args.pulse_url and not pulse_token:
        print('  [warn] pulse relay disabled: PISOT_PULSE_TOKEN is not set', flush=True)
    pulse_view_url = PulseSender.viewer_url(args.pulse_url) if pulse else None
    full_state = {'at': None, 'sig': None}

    t_start = time.time()
    init_st = collect_state()
    base_done = init_st['completed_tasks']
    prev_valid = init_st['valid_pisots']
    prev_test_valid = (init_st['test_run'] or {}).get('valid', 0)
    node_samples = [(t_start, init_st['total_nodes'])]
    cpu_samples = []
    first_cpu = _read_proc_cpu()
    if first_cpu is not None:
        cpu_samples.append((t_start, first_cpu))
    # CPU used outside the node's own service (unmanaged_activity.py): a program somebody
    # started by hand is work, so the dashboard must not call the node idle.
    unmanaged_meter = UnmanagedMeter(os.cpu_count() or 1)
    unmanaged_seen = {'state': None}
    history = []
    history_gate = RateLimit(args.history_sec)
    print_gate = RateLimit(args.history_sec)
    last_tick = {'at': None}
    err_gate = RateLimit(60)
    # How full this node's disk is: read once a minute (it moves slowly), published in every full upload.
    disk_path = os.environ.get('PISOT_DISK_PATH', '').strip() or BASE
    disk_gate = RateLimit(60)
    disk_seen = {'v': None, 'logged': False}

    def tick(first=False):
        nonlocal prev_valid, prev_test_valid
        t0 = time.perf_counter()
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

        # CPU over a ~10s window: per-tick deltas at 1s are mostly noise.
        cpu_pct = None
        cur_cpu = _read_proc_cpu()
        if cur_cpu is not None:
            cpu_samples.append((now, cur_cpu))
            while len(cpu_samples) > 2 and (now - cpu_samples[1][0]) >= 10.0:
                cpu_samples.pop(0)
            if not first and len(cpu_samples) >= 2:
                old = cpu_samples[0][1]
                dtot = cur_cpu[1] - old[1]
                dbusy = cur_cpu[0] - old[0]
                if dtot > 0:
                    cpu_pct = round(100.0 * dbusy / dtot, 1)

        if disk_gate.ready(force=first):
            disk_seen['v'] = read_disk(disk_path)
            if disk_seen['v'] is None:
                if err_gate.ready():
                    print(f'[disk] could not measure {disk_path}', flush=True)
            elif not disk_seen['logged']:
                disk_seen['logged'] = True
                print(f'[disk] publishing use of the disk holding {disk_path}: '
                      f'{disk_seen["v"]["used_gb"]} of {disk_seen["v"]["total_gb"]} GB', flush=True)
        try:
            unmanaged = unmanaged_meter.sample(now)
        except Exception as e:      # a display extra must never stop the feed
            unmanaged = {'state': 'unknown', 'cores': None, 'since_ts': None, 'flips': 0}
            if err_gate.ready():
                print(f'[unmanaged] could not measure: {e!r}'[:200], flush=True)
        if unmanaged['state'] != unmanaged_seen['state']:
            if unmanaged_seen['state'] is not None or unmanaged['state'] == 'busy':
                print(f'[unmanaged] {unmanaged_seen["state"]} -> {unmanaged["state"]}, '
                      f'{unmanaged["cores"]} cores outside the node service '
                      f'(change {unmanaged["flips"]})', flush=True)
            unmanaged_seen['state'] = unmanaged['state']

        # The sparkline keeps 60 points; at a 1s tick that would be one
        # minute, so points are taken every --history-sec (30s: 30 minutes).
        if not first and history_gate.ready():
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
        tick_period = (now - last_tick['at']) if last_tick['at'] else None
        last_tick['at'] = now
        grace_now = grace_state.read(args.grace_file, now) if (grace_state and args.grace_file) else (None, False)
        payload = {
            'updated_ts': int(now),
            'updated_ms': int(now * 1000),
            'updated_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now)),
            # The feed is public: a personal PC is named by its cluster name.
            'host': os.environ.get('PISOT_NODE_NAME', '').strip() or platform.node(),
            'vcpus': os.cpu_count() or 1,
            'elapsed_sec': round(elapsed, 1),
            'cum_elapsed_sec': round(cum_elapsed, 1),
            'est_usd': round(est_usd, 3),
            'cum_usd': round(cum_usd, 3),
            # The fixed modelled rate behind est_usd/cum_usd (PISOT_HOURLY_USD),
            # so the dashboard can show the current burn without guessing it
            # back out of session totals. Modelled, not billed: it excludes
            # disk, public IPv4, snapshots, S3 and transfer (docs/COST_ACCOUNTING.md).
            'hourly_usd': round(args.hourly_usd, 4) if args.hourly_usd > 0 else None,
            'current_nps': round(nps, 1),
            'cpu_pct': cpu_pct,
            # CPU used outside the node's own service: busy, none or unknown, no names.
            'unmanaged': unmanaged,
            # True only on the last upload before the node powers itself off (run.sh final_status powering-off);
            # absent otherwise, so the next boot's first upload clears it. Display only.
            'powering_off': True if args.powering_off else None,
            # While the node waits out its grace period: when it powers off (epoch seconds), or grace_stay when a
            # stay_up file has paused the countdown. Both are absent otherwise. Display only.
            'grace_until': grace_now[0],
            'grace_stay': True if grace_now[1] else None,
            # Measured use of the node's disk (used_gb, total_gb, free_gb), or None when it could not be read.
            'disk': disk_seen['v'],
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
            'action_feed': _merge_pieces_actions(action_feed.snapshot()),
            'active_tasks': st['active_tasks'],
            'inactive_checkpoints': st['inactive_checkpoints'],
            'history': history,
            'tick_ms': round((time.perf_counter() - t0) * 1000, 1),
            # Additive/backward-compatible: absent consumers ignore it.
            'shadow': shadow_summary,
            'last_drain': read_last_drain(
                os.environ.get('PISOT_SHADOW_LEDGER_PATH')
                or os.path.join(BASE, 'shadow_ledger.jsonl')),
        }
        # Cadence fields let the dashboard judge staleness honestly: the
        # full upload's own interval and measured period here; the pulse
        # carries the 1s ones.
        full_interval = args.full_interval if sinks else args.interval
        live_full = live_settings.get('PISOT_STATUS_FULL_SEC') if (sinks and live_settings) else None
        if live_full is not None:       # PISOT_STATUS_FULL_SEC from the bucket (10 to 60), over the flag and node.env
            full_interval = float(live_full)
        payload['feed_id'] = feed_id
        if st['test_run']:
            payload['test_run'] = st['test_run']
            payload['test_certificate_by_t'] = st['test_certificate_by_t']
        ddb_state = _pieces_ddb()
        if ddb_state is not None:
            payload['ddb'] = ddb_state
        if pulse_view_url:
            payload['pulse_url'] = pulse_view_url
        payload['publish_interval_sec'] = full_interval
        payload['publish_period_sec'] = round(
            publisher.period_sec if sinks and publisher.period_sec
            else (full_interval if sinks else (tick_period or args.interval)), 3)
        payload['meter'] = dict(meter, pulse_connects=pulse.connects if pulse else 0,
                                pulse_failures=pulse.failures if pulse else 0)
        # Upload the full status every --full-interval, and at once when a
        # part the pulse does not carry changes (a cell finished, a
        # certificate or FOUND changed, checkpoints came or went), at most
        # every 2s.
        heavy = hashlib.sha1(json.dumps(
            [payload.get(k) for k in ('coverage_by_t', 'coverage_cells',
                                      'certificate_by_t', 'valid_cells',
                                      'inactive_checkpoints', 'completed_tasks',
                                      'run_mode', 'budget_cap_usd',
                                      'test_certificate_by_t', 'grace_until', 'grace_stay')]
            + [(st['test_run'] or {}).get(k) for k in ('rows', 'finished_ts', 'ended')],
            sort_keys=True, default=str).encode()).hexdigest()
        since_full = (time.monotonic() - full_state['at']) if full_state['at'] else None
        full_due = (first or args.once or since_full is None
                    or since_full >= full_interval
                    or (heavy != full_state['sig'] and since_full >= 2.0))
        payload_text = json.dumps(payload)
        if args.status_json:
            tmp = args.status_json + '.tmp'
            with open(tmp, 'w') as f:
                f.write(payload_text)
            os.replace(tmp, args.status_json)
        if full_due:
            full_state['at'], full_state['sig'] = time.monotonic(), heavy
            publisher.submit({'text': payload_text,
                              'gz': gzip.compress(payload_text.encode(), mtime=0)})
        if args.once:
            publisher.wait_idle(timeout=30.0)
        if pulse:
            ptext = json.dumps(pulse_payload(payload, feed_id, args.interval,
                                             pulse.period_sec))
            meter['pulses'] += 1
            meter['pulse_bytes'] += len(ptext)
            pulse.submit(ptext)

        cur_valid = st['valid_pisots']
        new_valid = cur_valid > prev_valid
        cur_test_valid = (st['test_run'] or {}).get('valid', 0)
        new_test_valid = cur_test_valid > prev_test_valid
        msg = None
        if args.once or (not (args.gcs_uri or args.s3_uri) and print_gate.ready(force=first)):
            msg = format_snapshot(st)
            print('\n' + msg, flush=True)

        alert_title = None
        alert_prio = 'default'
        alert_tags = ''
        alert_body = None
        # Alerts only, always: no periodic status snapshot on any channel,
        # with or without --ntfy-alerts-only / --notify-sec.
        should_notify = should_send_notice(new_valid, new_test_valid)
        if new_valid:
            import pisot_ntfy   # wording and layout of the alert live there
            n = pisot_ntfy.pisot_found(cur_valid)
            alert_title, alert_prio, alert_tags, alert_body = n.text, n.priority, n.tags, n.body
        elif new_test_valid:
            import pisot_ntfy
            n = pisot_ntfy.pisot_found_test(cur_test_valid, TEST_RUN_ID)
            alert_title, alert_prio, alert_tags, alert_body = n.text, n.priority, n.tags, n.body
        if not should_notify:
            prev_valid = cur_valid
            prev_test_valid = cur_test_valid
            return
        any_channel = False
        delivered = False
        if args.telegram and tg_token and tg_chat:
            any_channel = True
            try:
                # The alert itself, never a status snapshot.
                send_telegram(tg_token, tg_chat, f'{alert_title}\n{alert_body}')
                delivered = True
            except Exception as e:
                print(f'  [warn] telegram send failed: {e}', flush=True)
        if args.ntfy_topic or os.environ.get('PISOT_BARK_KEY'):
            any_channel = True
            try:
                import pisot_ntfy
                # One sender for both channels: ntfy topic from the flag, Bark
                # key from the environment. Either alone works.
                ok = pisot_ntfy.send(alert_title, alert_body, alert_prio, alert_tags,
                                     to=args.ntfy_topic)
                delivered = bool(ok) or delivered
            except Exception as e:
                print(f'  [warn] notice send failed: {e}', flush=True)
        if not any_channel or delivered:
            prev_valid = cur_valid
            prev_test_valid = cur_test_valid

    def on_error(exc):
        if err_gate.ready():
            print(f'  [warn] status tick failed: {type(exc).__name__}: {exc}', flush=True)

    if args.once:
        tick(first=True)
        return
    state = {'first': True}

    def scheduled_tick():
        first, state['first'] = state['first'], False
        tick(first=first)

    try:
        if args.delay_first:
            time.sleep(args.interval)
        schedule_loop(scheduled_tick, args.interval, on_error=on_error)
    except KeyboardInterrupt:
        print('\nStopped watcher.')


if __name__ == '__main__':
    main()
