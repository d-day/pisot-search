#!/usr/bin/env python3
"""Single-worker checkpointed pipeline worker.

Stage A: exact Z[omega] kill check for d=37 L=1 survivor + controls summary.
Stage B: Stage-2 Q(y) enumeration for L>=2, t increasing, both cases,
         AM-GM + Phi_3 integrality filter, results appended to
         q_search_results.jsonl (resume: completed keys skipped).
Progress: progress_pipeline.txt rewritten after each (case,t,delta,L) task.

L caps modes (--caps-mode):
  none    unconditional: L bounded only by trace ceiling >0 (default)
  claimed CONDITIONAL: degree-dependent caps table from
          ../../analysis/subagent1_cap_lp.py (39-poly strict-convexity
          Smyth LP + mod-2 resultant theorem; run that script to verify)
  certified alias for claimed (backed by ../../analysis/subagent1_cap_lp.py)
  weaker  CONDITIONAL: caps from our own Smyth LP + S-splitting
          (LP-numeric modulo interval certificate; same report)
  large   CONDITIONAL legacy: L<=16 A / L<=19 B (unverified)
--assume-large-L-caps kept as alias for --caps-mode large.
"""
import argparse, concurrent.futures, datetime, hashlib, json, multiprocessing, os, re, signal, socket, subprocess, sys, threading, time, uuid
import q_search
import piece_worker
import qcache_reuse
import row_origin
import switch_guard
import walk_selection
import fault_hooks
from reconcile import Exclusions, Results, Poll, label, remote_done
from stage1 import A_poly, write_progress
from q_search import (run_case, amgm_filter, ceiling, degree_d,
                    cleanup_qcache, process_one_subtask, split_result,
                    cleanup_split, load_or_init_split, EnumTimeout,
                    run_spec_isolated, apply_spec_outcome,
                    run_enum_only, run_check_chunk_isolated,
                    apply_enum_outcome, apply_check_chunk_outcome,
                    _qcache_path, _enum_q_mode, _save_split, filter_lines)

BASE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(BASE, 'q_search_results.jsonl')

# Exit status when stopped by a signal with work left. 0 still means "all done",
# so callers can tell a clean pause (resume later) from a finished job.
EXIT_STOPPED = 75
# Exit status when this node is idle but the job is not finished: every remaining
# cell is leased by another node. run.sh must not mark the job done for it.
EXIT_HELD_ELSEWHERE = 76
# Exit status when nothing is left to do but cells were dropped after three errors each
# (quarantined): the job is NOT finished and must not be marked done or announced as done.
EXIT_QUARANTINED = 79
PULL_RETRY_SEC = (1, 5)        # waits between tries to take over a claimed cell's saved answers

# Graceful stop. SIGTERM/SIGINT drain briefly (cloud preemption gives ~30s);
# SIGUSR1 drains patiently so nearly every in-flight subtask finishes and is
# checkpointed. A later SIGTERM shortens a patient drain. No signal handler runs
# anything heavy: the main loop reads this dict.
# Either way the drain normally takes seconds: the worker asks every running enum_q
# to save its place and stop (_pause_enum_q). The limits above are only the fallback.
_STOP = {'sig': None, 'at': None, 'deadline': None, 'short': 30.0, 'patient': 180.0,
         'count': 0}
PAUSE_EVERY_SEC = 0.5


def _on_stop_signal(signum, frame):
    now = time.time()
    patient = hasattr(signal, 'SIGUSR1') and signum == signal.SIGUSR1
    limit = _STOP['patient'] if patient else _STOP['short']
    deadline = now + limit
    _STOP['count'] = _STOP.get('count', 0) + 1
    if _STOP['sig'] is None:
        _STOP['sig'], _STOP['at'], _STOP['deadline'] = signum, now, deadline
    elif _STOP['deadline'] is not None and deadline < _STOP['deadline']:
        _STOP['deadline'] = deadline


def _descendants(root):
    """All descendant pids of root (pool helper, pool workers, enum_q)."""
    try:
        out = subprocess.run(['ps', '-eo', 'pid=,ppid='], capture_output=True,
                             text=True, timeout=5).stdout
    except Exception:
        return []
    kids = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            kids.setdefault(int(parts[1]), []).append(int(parts[0]))
    found, todo = [], [root]
    while todo:
        for child in kids.get(todo.pop(), []):
            found.append(child)
            todo.append(child)
    return found


def _pool_init(ckpt_dir, filter_stop=None):
    """Pool processes ignore SIGUSR2, and so does each enum_q they start until it
    installs its handler: a pause request can arrive too early but never kill one.
    A survivor check in progress is stopped through filter_stop instead: the
    worker sets it when it drains, and the check saves its place and returns."""
    _child_paths(ckpt_dir)
    q_search.FILTER_STOP = filter_stop
    walk_selection.current()       # a fast walk that must not run stops the pool here
    # test_reconcile.py swaps in a thread pool; only a main thread may set signals.
    if threading.current_thread() is threading.main_thread():
        if hasattr(signal, 'SIGUSR2'):
            signal.signal(signal.SIGUSR2, signal.SIG_IGN)
        # Forked pool children reset stop signals to SIG_DFL so an OOM-killed
        # sibling triggers BrokenProcessPool immediately instead of hanging
        # forever inside submit(). gcp_budget_guard.py signals only the main
        # worker PID (not pool children) so budget-cap stops drain cleanly.
        for sig_name in ('SIGTERM', 'SIGINT', 'SIGUSR1'):
            if hasattr(signal, sig_name):
                signal.signal(getattr(signal, sig_name), signal.SIG_DFL)


def _pause_enum_q():
    """Ask every running enum_q to print its resume cursor and exit (SIGUSR2)."""
    if not hasattr(signal, 'SIGUSR2'):
        return
    for pid in _descendants(os.getpid()):
        try:
            with open(f'/proc/{pid}/comm') as f:
                if f.read().strip() == 'enum_q':
                    os.kill(pid, signal.SIGUSR2)
        except OSError:
            pass


def share_long_sec(env=None):
    """PISOT_SHARE_LONG_SEC: with idle cores and nothing queued, pieces running at
    least this long are paused so their remainder can be shared. 0 (default) = off."""
    raw = (os.environ if env is None else env).get('PISOT_SHARE_LONG_SEC', '').strip()
    try:
        sec = float(raw or 0)
    except ValueError:
        sec = -1.0
    if not 0 <= sec < float('inf'):
        print(f'PISOT_SHARE_LONG_SEC={raw!r} ignored: use seconds, 0 = off', flush=True)
        return 0.0
    return sec


def share_fanout(env=None):
    """PISOT_SHARE_FANOUT: after a stopped piece returns its remainder, halve its
    last plain range child up to this many times in memory (0 to 16; 0 = off)."""
    raw = (os.environ if env is None else env).get('PISOT_SHARE_FANOUT', '').strip()
    if raw == '':
        return 0
    try:
        n = int(raw)
    except ValueError:
        n = -1
    if not 0 <= n <= 16:
        print(f'PISOT_SHARE_FANOUT={raw!r} ignored: use 0 to 16, 0 = off', flush=True)
        return 0
    return n


def share_low_water(env=None):
    """PISOT_SHARE_LOW_WATER: trigger PISOT_SHARE_LONG_SEC proactively when fewer
    than this many open pieces remain queued across active cells (0 to 128; 0 = off)."""
    raw = (os.environ if env is None else env).get('PISOT_SHARE_LOW_WATER', '').strip()
    if raw == '':
        return 0
    try:
        n = int(raw)
    except ValueError:
        n = -1
    if not 0 <= n <= 128:
        print(f'PISOT_SHARE_LOW_WATER={raw!r} ignored: use 0 to 128, 0 = off', flush=True)
        return 0
    return n


def share_request_count(workers, in_flight_n, open_queued, low_water=0):
    """How many running pieces to ask to stop now: idle cores, or enough to refill
    the local queue up to low_water when low_water > 0."""
    idle_now = max(0, workers - in_flight_n)
    if low_water > 0:
        return max(idle_now, max(0, low_water - open_queued))
    return idle_now

def decouple_check_enabled(env=None):
    """PISOT_DECOUPLE_CHECK: run enum_q and filter_lines in separate pool tasks so
    leftover ranges publish immediately and candidate lines check in parallel (0 = off)."""
    return (os.environ if env is None else env).get('PISOT_DECOUPLE_CHECK', '').strip() == '1'


def check_chunk_lines(env=None):
    """PISOT_CHECK_CHUNK_LINES: candidate Q lines per parallel check task when
    PISOT_DECOUPLE_CHECK=1 (1 to 100000, default 256)."""
    raw = (os.environ if env is None else env).get('PISOT_CHECK_CHUNK_LINES', '').strip()
    if raw == '':
        return 256
    try:
        n = int(raw)
    except ValueError:
        n = 0
    if not 1 <= n <= 100000:
        print(f'PISOT_CHECK_CHUNK_LINES={raw!r} ignored: use 1 to 100000 (default 256)',
              flush=True)
        return 256
    return n


def _check_chunk_key(ch):
    return f"__chk__{ch['tag']}:{ch['start']}:{ch['end']}"


def _running_enum_q():
    """[(age in seconds, pid, start tick)] of this worker's enum_q, oldest first."""
    found = []
    try:
        with open('/proc/uptime') as f:
            up = float(f.read().split()[0])
        hz = os.sysconf('SC_CLK_TCK')
    except (OSError, ValueError, AttributeError):
        return found
    for pid in _descendants(os.getpid()):
        try:
            with open(f'/proc/{pid}/stat') as f:
                head, _, tail = f.read().rpartition(')')
        except OSError:
            continue
        if head.partition('(')[2] == 'enum_q':
            tick = int(tail.split()[19])
            found.append((up - tick / hz, pid, tick))
    return sorted(found, reverse=True)


def _share_long_pieces(idle, min_sec, asked):
    """Work sharing inside a node: ask the longest-running enum_q, at most one per
    idle core, to save its place (SIGUSR2, as in a drain). Its remainder comes back
    through _continue_specs as disjoint pieces that idle cores can take, so nothing
    is searched twice or skipped. `asked` holds the processes already asked.
    Returns how many were asked now."""
    if not hasattr(signal, 'SIGUSR2'):
        return 0
    running = _running_enum_q()
    asked &= {(pid, tick) for _, pid, tick in running}
    n = 0
    for age, pid, tick in running:
        if n >= idle or age < min_sec:
            break
        if (pid, tick) in asked:
            continue
        try:
            os.kill(pid, signal.SIGUSR2)
        except OSError:
            continue
        asked.add((pid, tick))
        n += 1
    return n


def _kill_pool_children():
    """Stop the subtask pool and every enum_q it started."""
    victims = _descendants(os.getpid())
    for p in multiprocessing.active_children():
        try:
            p.terminate()
        except Exception:
            pass
    for pid in victims:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    time.sleep(0.5)
    sigkill = getattr(signal, 'SIGKILL', signal.SIGTERM)
    # Re-scan descendants before SIGKILL so any enum_q started during the 0.5 s wait is caught.
    victims = set(victims) | set(_descendants(os.getpid()))
    for p in multiprocessing.active_children():
        try:
            os.kill(p.pid, sigkill)
        except OSError:
            pass
    for pid in victims:
        try:
            with open(f'/proc/{pid}/comm') as f:
                if f.read().strip() == 'enum_q':
                    os.kill(pid, sigkill)
        except OSError:
            pass


def parse_shard_spec(spec):
    """Parse shard spec '0/2', '1/2', or weighted '0,1/3' -> (set_of_indices, total)."""
    if not spec:
        return None, 1
    if '/' not in spec:
        raise ValueError(f'Invalid --shard {spec!r}: expected I/N or I,J/N (e.g. 0,1/3)')
    lhs, rhs = spec.split('/', 1)
    total = int(rhs)
    if total < 1:
        raise ValueError(f'Invalid --shard total {total}: must be >= 1')
    indices = set()
    for part in lhs.split(','):
        idx = int(part.strip())
        if not (0 <= idx < total):
            raise ValueError(f'Shard index {idx} out of range [0, {total - 1}]')
        indices.add(idx)
    if not indices:
        raise ValueError(f'Empty shard indices in {spec!r}')
    return indices, total


def shard_bucket(case, t, delta, L, total):
    """Deterministic, resume-invariant shard bucket in [0, total-1].
    Keeps A1 and B0 twins in the exact same bucket so B0 always hits A1's qcache."""
    tag = 'A1B0' if (case == 'A' and delta == 1) or (case == 'B' and delta == 0) else f'{case}{delta}'
    h = hashlib.sha256(f'{t}:{L}:{tag}'.encode()).hexdigest()[:8]
    return int(h, 16) % total

# A test run's shared queue is <any queue>/test-runs/<run id>: its claims, done
# markers and checkpoints sit under the run's own prefix, so no proof worker
# ever lists them and a test worker cannot reach a proof queue.
_RUN_ID_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}')


# Research switches in enum_q.c that change which branches are searched. They
# are recorded with every run, and a worker refuses proof work while one is on.
RESEARCH_ENV = q_search.RESEARCH_ENV
RESEARCH_DEFAULTS = q_search.RESEARCH_DEFAULTS
RESEARCH_EXACT_ACTIVE = getattr(q_search, 'RESEARCH_EXACT_ACTIVE', {})
RESEARCH_STRICT_DEFAULT = getattr(q_search, 'RESEARCH_STRICT_DEFAULT', ())
RUN_SETTINGS = 'run_settings.json'   # in a shared test run's queue folder


def enum_q_env(env=None):
    """The ENUM_Q_* settings enum_q will see, for the run record."""
    env = os.environ if env is None else env
    return {k: env[k] for k in sorted(env) if k.startswith('ENUM_Q_')}


def _search_switches(caps_version, env=None):
    """Every value of row_origin.SEARCH_SWITCHES for this worker, to write into the origin of each
    row it finishes. A switch added to that constant with no value here raises at once, so a worker
    never writes a row that lacks one (analysis/test_row_origin.py checks the two match).
    `qcache_reuse` is written explicitly when reuse is on; the row field of qcache_reuse.row_fields
    still appears only when it is off. `enum_env` hashes the node's ENUM_Q_* environment (os.environ
    when `env` is None), never a value set for one piece (q_search.enum_env_hash)."""
    values = {'enum_q_version': q_search.ENUM_Q_VERSION, 'caps_version': caps_version,
              'qcache_reuse': qcache_reuse.enabled(env), 'enum_env': q_search.enum_env_hash(env)}
    missing = [k for k in row_origin.SEARCH_SWITCHES if k not in values]
    if missing:
        raise RuntimeError(f'worker._search_switches has no value for {missing}: add one for each '
                           'switch in row_origin.SEARCH_SWITCHES')
    return {k: values[k] for k in row_origin.SEARCH_SWITCHES}


def check_research_env(test_run, env=None):
    """Refusal message when a non-default search switch is set outside a test run, or None."""
    env = os.environ if env is None else env
    renamed = getattr(q_search, 'ENUM_Q_RENAMED', None)
    if isinstance(renamed, dict):         # a switch set under its codename name counts too
        env = dict(env)
        for new, old in renamed.items():
            if new in env:
                env[old] = env[new]
    exact = RESEARCH_EXACT_ACTIVE if isinstance(RESEARCH_EXACT_ACTIVE, dict) else {}
    strict = RESEARCH_STRICT_DEFAULT if isinstance(RESEARCH_STRICT_DEFAULT, (tuple, list, set, frozenset)) else ()
    on = []
    for k in RESEARCH_ENV:
        if k in exact:
            raw = env.get(k, '')
            if raw == exact[k]:
                on.append(f'{k}={raw}')
        elif k in strict:
            raw = env.get(k, '')
            if raw != '' and raw != RESEARCH_DEFAULTS.get(k, ''):
                on.append(f'{k}={raw}')
        else:
            v = env.get(k, '').strip()
            if v and v != RESEARCH_DEFAULTS.get(k, '0'):
                on.append(f'{k}={v}')
    sample_raw = env.get('ENUM_Q_SAMPLE_PATHS', '')
    if sample_raw != '':
        on.append(f'ENUM_Q_SAMPLE_PATHS={sample_raw}')
    if on and not test_run:
        return (f'{", ".join(on)} is set: that overrides the approved search defaults, for '
                'test runs only. Pass --test-run, or unset it for proof work.')
    return None


_ONLY_CELL_RE = re.compile(r'([AB])([1-9][0-9]?)\.([01])\.([1-9][0-9]?)')


def parse_only_cells(text):
    """{(case, t, delta, L)} for "B13.1.7,B13.1.8", or None when no list is given."""
    if not text:
        return None
    keys = set()
    for part in text.split(','):
        m = _ONLY_CELL_RE.fullmatch(part)
        if not m:
            raise SystemExit(f'ERROR: --only-cells {part!r}: write cells as CASE T.DELTA.L, '
                             'like B13.1.7 (case B, t=13, delta 1, L=7).')
        keys.add((m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))))
    return keys


def check_test_run_args(test_run, s3_queue, results_file, ckpt_dir):
    """Refusal message for an unsafe mix of test-run and proof locations, or
    None. The rule in both directions: test work only in places named after
    the run, proof work never in a test run's places."""
    segments = s3_queue.rstrip('/').split('/') if s3_queue else []
    if not test_run:
        if 'test-runs' in segments:
            return ('--s3-queue is a test run\'s queue (…/test-runs/…); a proof '
                    'worker would take its done markers for finished cells. '
                    'Pass --test-run, or the proof queue.')
        return None
    if not _RUN_ID_RE.fullmatch(test_run):
        return (f'--test-run {test_run!r}: use 1-64 letters, digits, ".", "_" '
                'or "-", starting with a letter or digit.')
    if not (results_file and ckpt_dir):
        return '--test-run needs its own --results-file and --ckpt-dir.'
    run_dir = os.path.dirname(os.path.realpath(results_file))
    if os.path.basename(run_dir) != test_run:
        return (f'--test-run {test_run}: --results-file must be in a folder '
                f'named {test_run}, not {run_dir}.')
    if os.path.dirname(os.path.realpath(ckpt_dir)) != run_dir:
        return f'--test-run {test_run}: --ckpt-dir must be inside {run_dir}.'
    if s3_queue and segments[-2:] != ['test-runs', test_run]:
        return (f'--test-run {test_run}: --s3-queue must end in '
                f'/test-runs/{test_run}, so it cannot be a proof queue.')
    return None


def _child_paths(ckpt_dir):
    """Runs first in every pool process. Python 3.14 no longer forks them, so
    they would import q_search afresh and write an isolated run's Q parts to
    the live q_search_checkpoint/."""
    q_search.CKPT_DIR = ckpt_dir


def pick_order(active, start, interleave_t=False):
    """Offsets from start in the order to look for the next subtask: cells of the
    lowest t first, taking turns within a t. A later t only gets the cores the
    earlier ones cannot use, so rows finish in order and no core waits."""
    n = len(active)
    offsets = range(n)
    if interleave_t:                      # asked to probe several t at once
        return list(offsets)
    return sorted(offsets, key=lambda o: active[(start + o) % n][1])


def pick_next_work(st, busy, spec_key_fn):
    """Pick the next ready unit for one active cell: pending check chunks first,
    then queued enum specs. Keeping checks inside the per-cell round-robin loop
    prevents other cells' enum queues from starving check chunks and blocking
    cell completion / A1B0 qcache publication."""
    if '__qcache__' in busy:
        return None   # being finished from the A1 qcache: its own work is redundant
    for ch in st.get('pending_checks') or ():
        chk_key = _check_chunk_key(ch)
        if chk_key not in busy:
            return 'check', (ch, chk_key)
    for sp in st['queue']:
        sp_key = spec_key_fn(sp)
        if sp_key not in busy:
            return 'spec', (sp, sp_key)
    return None


def claim_order_for(pending, name, interleave_t=False, env=None):
    """PISOT_CLAIM_ORDER: the order this node tries to claim its cells in
    (claim_order.py). Only called when the setting is not the default `list`."""
    import claim_order
    env = os.environ if env is None else env
    if interleave_t:
        print(f'PISOT_CLAIM_ORDER={name} ignored: --interleave-t keeps its own order', flush=True)
        return list(pending)
    if name not in claim_order.NAMES:
        raise SystemExit(f'ERROR: PISOT_CLAIM_ORDER={name!r}: use one of {", ".join(claim_order.NAMES)}')
    nodes = [n for n in env.get('PISOT_CLAIM_NODES', '').split(',') if n]
    out = claim_order.reorder(pending, name, claim_order.load_costs(BASE),
                              node=env.get('PISOT_NODE_NAME', ''), nodes=nodes,
                              run_id=env.get('PISOT_SPECULATIVE_RUN_ID') or env.get('PISOT_JOB_ID', ''))
    print(f'claim_order={name}: ' + ','.join(f'{c}{t}.{d}.{L}' for c, t, d, L in out[:12])
          + (' ...' if len(out) > 12 else ''), flush=True)
    return out


def _run_about():
    """cluster/run_about.py: the plain-English description every test run needs."""
    folder = os.path.abspath(os.path.join(BASE, '..', '..', 'cluster'))
    if folder not in sys.path:
        sys.path.insert(0, folder)
    import run_about
    return run_about


def test_run_details(path, run_id, env=None):
    """What kind of test this is and who started it, for the dashboard's box
    (PISOT_TEST_KIND, PISOT_TEST_BY), its description (PISOT_TEST_ABOUT), a
    swapped searcher or verifier (set by
    cluster/node/test_code.sh), and when: a resumed run keeps its start."""
    env = os.environ if env is None else env
    out = {'started_ts': int(time.time())}
    for key, name in (('kind', 'PISOT_TEST_KIND'), ('by', 'PISOT_TEST_BY'),
                      ('searcher', 'PISOT_TEST_SEARCHER_LABEL'),
                      ('verifier', 'PISOT_TEST_VERIFIER_LABEL')):
        v = env.get(name, '').strip()
        if re.fullmatch(r'[A-Za-z0-9._-]{1,24}', v):
            out[key] = v
        elif v:
            print(f'{name} ignored: use 1-24 letters, digits, . _ or -', flush=True)
    about = _run_about().decode(env.get('PISOT_TEST_ABOUT'))
    if about:
        out['about'] = about
    try:
        with open(path) as f:
            old = json.load(f)
        if old.get('run_id') == run_id and old.get('about') and not about:
            out['about'] = old['about']
        if old.get('run_id') == run_id and old.get('started_ts'):
            out['started_ts'] = int(old['started_ts'])
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return out


def caps_mismatch(old, caps_version):
    """What differs when a test run's record `old` was made under other caps than
    caps_version, or None. A record without caps_version predates COORD_EXCL_L being
    always applied: it covers the same cells only if the old closed-cell test switch was on
    (coord_caps: true)."""
    if caps_version is None:
        return None
    if 'caps_version' in old:
        if old['caps_version'] == caps_version:
            return None
        return f'caps_version {old["caps_version"]}, not {caps_version}'
    if old.get('coord_caps') is True:
        return None
    return f'no caps_version (older code, without the root-coordinate closures), not {caps_version}'


def check_resume_env(path, run_id, env=None, caps_version=None):
    """Refusal message when this test run was started with other ENUM_Q_*
    settings or under other caps, or None: its checkpoints hold a tree searched
    one way, and finishing it another way would mix the two."""
    try:
        with open(path) as f:
            old = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(old, dict) or old.get('run_id') != run_id:
        return None
    differs = caps_mismatch(old, caps_version)
    if differs:
        return (f'test run {run_id} was started with {differs}: it covers other cells. '
                'Finish it with the code and --caps-mode that started it, or use a new run id.')
    if 'enum_q_env' not in old:
        return None
    now = enum_q_env(env)
    if old['enum_q_env'] != now:
        return (f'test run {run_id} was started with ENUM_Q settings '
                f'{old["enum_q_env"]}, not {now}. Use the same settings, or a '
                'new run id.')
    return None


def _check_done_at_start(cells, results_path, archive_dir, s3q, log=print):
    """PISOT_QCACHE_REUSE off: every in-range A1/B0 cell already done (a row in the results file, a committed
    ledger file, an S3 done marker) must say it was enumerated with reuse off. Prints one line with the count
    and one per refused cell; exits with an error naming them if any fails. Returns the cells that passed.
    Fatal rather than 'search it again': the old row, file and marker stay, and the results file only grows, so
    a second search of the cell could not replace them (and would cost its whole search for nothing)."""
    verdicts = qcache_reuse.verify_done_cells(cells, results_path, archive_dir, s3q)
    bad = {k: v for k, v in verdicts.items() if v is not None}
    log(f'qcache_reuse start check: {len(verdicts)} done A1/B0 cell(s) checked (results file, committed ledger, '
        f'S3 markers), {len(bad)} refused', flush=True)
    for k, (kind, why) in sorted(bad.items()):
        log(f'qcache_reuse refused {qcache_reuse.cell_label(k)}: {why}', flush=True)
    if bad:
        k, (kind, why) = sorted(bad.items())[0]
        more = f' ({len(bad) - 1} more cell(s): see the lines above.)' if len(bad) > 1 else ''
        raise SystemExit('ERROR: ' + qcache_reuse.refusal_text(k, why, kind) + more)
    return {k for k, v in verdicts.items() if v is None}


def check_shared_run_env(queue, run_id, env=None, tries=3, wait=2.0, caps_version=None):
    """Refusal message when this node's ENUM_Q_* settings or caps differ from the
    ones the shared test run was started with, or None. The first node to start
    writes them to the run's queue folder (create-only, so two first nodes
    cannot both win); every later node, including one added partway, compares."""
    now = enum_q_env(env)
    env_ = os.environ if env is None else env
    # Nodes working pieces and nodes working whole cells must not share a run: both would
    # search the same cell. A run recorded before this field counts as "off".
    pq = piece_worker._get(env_, piece_worker.ENV).strip()
    pq = '' if pq == '0' else pq
    rec = {'run_id': run_id, 'enum_q_env': now, 'host': socket.gethostname(), 'ts': int(time.time())}
    if pq:          # recorded only when on, so a run without it is recorded exactly as before
        rec['piece_queue'] = pq
        rec['piece_queue_depth'] = piece_worker._get(env_, piece_worker.DEPTH_ENV).strip()
    bias = q_search.split_bias_pct(env_)
    geo = q_search.init_e2_geo_enabled(env_)
    if bias != 50:
        rec['split_bias_pct'] = bias
    if geo:
        rec['init_e2_geo'] = True
    reuse = qcache_reuse.enabled(env_)
    rec.update(qcache_reuse.row_fields(env_))    # recorded only when off: a default run is recorded as before
    if caps_version is not None:
        rec['caps_version'] = caps_version
    body = json.dumps(rec, sort_keys=True).encode()
    for attempt in range(tries):
        if queue.put_blob_once(RUN_SETTINGS, body):
            return None
        raw = queue.get_blob(RUN_SETTINGS)
        if raw:
            try:
                old = json.loads(raw)
            except ValueError:
                old = None
            if not isinstance(old, dict) or not isinstance(old.get('enum_q_env'), dict):
                return f'test run {run_id}: its {RUN_SETTINGS} in the queue is unreadable.'
            if old['enum_q_env'] != now:
                return (f'test run {run_id} was started (on {old.get("host", "?")}) '
                        f'with ENUM_Q settings {old["enum_q_env"]}, not {now}. '
                        'Use the same settings on every node of a run, or a new run id.')
            if str(old.get('piece_queue', '')) != pq or (
                    pq and str(old.get('piece_queue_depth', '')) != rec['piece_queue_depth']):
                return (f'test run {run_id} was started (on {old.get("host", "?")}) with '
                        f'PISOT_TEST_PIECE_QUEUE={old.get("piece_queue", "") or "off"} (split depth '
                        f'{old.get("piece_queue_depth", "") or "default"}), this node has '
                        f'{pq or "off"} ({rec.get("piece_queue_depth", "") or "default"}). Use the same '
                        'settings on every node of a run, or a new run id.')
            if int(old.get('split_bias_pct', 50)) != bias or bool(old.get('init_e2_geo', False)) != geo:
                return (f'test run {run_id} was started (on {old.get("host", "?")}) with '
                        f'split_bias_pct={old.get("split_bias_pct", 50)}, '
                        f'init_e2_geo={bool(old.get("init_e2_geo", False))}; this node has '
                        f'{bias}, {geo}. Use the same settings on every node of a run, or a new run id.')
            if (old.get('qcache_reuse') is not False) != reuse:
                # A record without the field comes from a node with reuse on, or code older than the switch.
                return (f'test run {run_id} was started (on {old.get("host", "?")}) with '
                        f'PISOT_QCACHE_REUSE={"off" if old.get("qcache_reuse") is False else "on"}, this node has '
                        f'{"on" if reuse else "off"}. A node with reuse on can finish B0 from the shared Q-cache '
                        'and the others would count it. Use the same setting (and current code) on every node '
                        'of a run, or a new run id.')
            differs = caps_mismatch(old, caps_version)
            if differs:
                return (f'test run {run_id} was started (on {old.get("host", "?")}) with {differs}. '
                        'Use the same code and --caps-mode on every node of a run, or a new run id.')
            return None
        time.sleep(wait * (attempt + 1))
    return (f'test run {run_id}: could not write or read {RUN_SETTINGS} in the queue, '
            'so this node cannot check its settings match the run.')


def write_run_file(path, info):
    """run.json: what this test run is, including the exact cell list this
    worker enumerated. The status feed's test row is drawn from this list, so
    it cannot drift from what the worker really does."""
    tmp = path + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(info, f)
    os.replace(tmp, path)


def split_at_cursor_fields(parent_key, cursor, children, split_depth=None):
    """Fields of the shadow ledger `split_at_cursor` event: a stopped spec
    (parent_key is its json key) was replaced by `children`.  Hashes are the
    first 16 hex of sha256 of the json key, as in `subtask_attempt.spec_hash`.
    cursor_len is the full RESUME_CURSOR length; split_depth is how many levels
    the fan-out may use (q_search._split_depth), so the split reached
    min(cursor_len, split_depth)."""
    h = lambda k: hashlib.sha256(k.encode()).hexdigest()[:16]
    return {'parent': h(parent_key), 'cursor_len': len(cursor or []),
            'split_depth': split_depth,
            'children': [h(json.dumps(c, sort_keys=True)) for c in children]}


def queue_front_children(queue_after, len_before, parent_was_queued):
    """The specs `apply_spec_outcome` put at the front of the queue when an
    attempt ended `resumed`: the parent left the queue (if it was there) and
    the children were inserted at index 0."""
    n = len(queue_after) - (len_before - (1 if parent_was_queued else 0))
    return list(queue_after[:max(n, 0)])


class ShadowLedger:
    """Append-only timing/provenance events (shadow_ledger.jsonl), written only
    by this parent process.  Measurement only: nothing here feeds split state,
    the results ledger or any proof decision.  Never raises into the worker;
    on a write error it prints once and disables itself.
    Kill-switch: PISOT_SHADOW_LEDGER=0.  Path override: PISOT_SHADOW_LEDGER_PATH."""

    def __init__(self, path, enabled=True, test_run=''):
        self.path = path
        self.run_id = uuid.uuid4().hex
        self.test_run = test_run  # test run id: never recorded as proof work
        mode = os.environ.get('PISOT_RUN_MODE', 'proof').strip().lower()
        if test_run and mode in ('', 'proof', 'production', 'prod'):
            mode = 'speculative'
        self.run_mode = ('proof' if mode in ('', 'proof', 'production', 'prod')
                         else 'test' if mode in ('test', 'testing', 'smoke',
                                                 'rapid', 'cluster-test',
                                                 'cluster_test')
                         else 'speculative' if mode in ('speculative',
                                                        'speculation')
                         else 'unknown')
        self.f = None
        if not enabled:
            return
        try:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            self.f = open(path, 'a', buffering=1)
        except OSError as e:
            print(f'shadow ledger disabled (open failed: {e!r})', flush=True)

    def emit(self, event, **fields):
        if self.f is None:
            return
        rec = {'event': event, 'event_id': uuid.uuid4().hex, 'run_id': self.run_id,
               'run_mode': self.run_mode,
               'ts_wall': datetime.datetime.now(datetime.timezone.utc)
                          .isoformat(timespec='milliseconds').replace('+00:00', 'Z'),
               'ts_mono': round(time.monotonic(), 3)}
        if self.test_run:
            rec['test_run'] = self.test_run
        rec.update(fields)
        try:
            self.f.write(json.dumps(rec, default=str) + '\n')
        except Exception as e:  # never let measurement break the search
            print(f'shadow ledger disabled (write failed: {e!r})', flush=True)
            self.close()

    def close(self):
        if self.f is not None:
            try:
                self.f.close()
            except Exception:
                pass
            self.f = None


def _git_state(path):
    """(HEAD sha, dirty tracked files?) for the checkout holding `path`, or (None, None)."""
    try:
        sha = subprocess.run(['git', '-C', path, 'rev-parse', 'HEAD'], capture_output=True,
                             text=True, timeout=5).stdout.strip() or None
        dirty = subprocess.run(['git', '-C', path, 'status', '--porcelain',
                                '--untracked-files=no'], capture_output=True,
                               text=True, timeout=5).stdout.strip() != ''
        return sha, (dirty if sha else None)
    except Exception:
        return None, None


def _file_sha256(path):
    try:
        h = hashlib.sha256()
        with open(path, 'rb') as f:
            for chunk in iter(lambda: f.read(1 << 20), b''):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _cpu_model():
    try:
        for ln in open('/proc/cpuinfo'):
            if ln.startswith('model name'):
                return ln.split(':', 1)[1].strip()
    except OSError:
        pass
    return None


def _task_fields(key):
    case, t, delta, L = key
    return {'case': case, 't': t, 'delta': delta, 'L': L}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--trace-k', type=int, default=2,
                    help='negative trace k (default 2 for trace -2; use 1 for trace -1 benchmark)')
    ap.add_argument('--d-max', type=int, default=0,
                    help='max polynomial degree d to search (0=auto: 37 for trace -2, 15 for trace -1)')
    ap.add_argument('--t-min', type=int, default=1,
                    help='min half-degree t to search (default 1)')
    ap.add_argument('--t-max', type=int, default=0,
                    help='max half-degree t to search (0=auto: 17 for trace -2, 7 for trace -1)')
    ap.add_argument('--interleave-t', action='store_true',
                    help='order tasks by (L, t, case, delta) instead of (t, L, case, delta) to probe multiple t values concurrently')
    ap.add_argument('--assume-large-L-caps', action='store_true')
    ap.add_argument('--caps-mode', choices=['none','claimed','certified','weaker','large'],
                    default='none')
    ap.add_argument('--task-timeout', type=int, default=3600,
                    help='legacy whole-task timeout (unused in split mode)')
    ap.add_argument('--sub-timeout', type=int, default=120,
                    help='per-subtask enum_q timeout; on expiry the '
                         'subtask splits in half and re-queues')
    ap.add_argument('--window', type=int, default=4,
                    help='tasks open at once. The lowest t is served first, '
                         'round-robin within it (no head-of-line blocking)')
    ap.add_argument('--workers', type=int,
                    default=int(os.environ.get('PIPELINE_WORKERS', '1')),
                    help='parallel worker threads running distinct active '
                         'subtasks concurrently (default 1 or PIPELINE_WORKERS)')
    ap.add_argument('--shard', type=str, default='',
                    help='disjoint shard spec I/N or I,J/N (e.g. 0,1/3 on laptop '
                         'and 2/3 on MUSE); deterministic & keeps A1/B0 twins paired')
    ap.add_argument('--s3-queue', type=str, default='',
                    help='optional S3 URI (e.g. s3://bucket/queue/t13/) for atomic dynamic work-stealing')
    ap.add_argument('--lease-ttl', type=int, default=1800,
                    help='S3 work-stealing lease TTL in seconds before stale-lease takeover (default 1800)')
    ap.add_argument('--results-file', type=str, default='',
                    help='override output JSONL results path (optional)')
    ap.add_argument('--ckpt-dir', type=str, default='',
                    help='override checkpoint directory (split state, survivor '
                         'sidecars, Q parts, qcache) and the progress file, so '
                         'isolated re-runs/benchmarks never touch the live '
                         'q_search_checkpoint/; requires --results-file, and '
                         '--test-run if combined with --s3-queue')
    ap.add_argument('--test-run', type=str, default='',
                    help='id of a test run: results count toward nothing. Needs '
                         '--results-file and --ckpt-dir in a folder of that name; '
                         'an --s3-queue must end in /test-runs/<id>')
    ap.add_argument('--only-cells', type=str, default='',
                    help='take only these cells, e.g. B13.1.7,B13.1.8 (CASE T.DELTA.L). '
                         'Every other cell is left alone: not claimed, not marked, '
                         'still pending for other nodes. Works in proof and test runs')
    ap.add_argument('--max-subtasks', type=int, default=0,
                    help='stop after N subtasks (0=run to completion; '
                         'for bounded tests)')
    ap.add_argument('--drain-seconds', type=float,
                    default=float(os.environ.get('PISOT_DRAIN_SECONDS', '30')),
                    help='on SIGTERM/SIGINT: stop taking work and give in-flight '
                         'subtasks this long to finish and checkpoint (default 30, '
                         'or $PISOT_DRAIN_SECONDS)')
    ap.add_argument('--patient-drain-seconds', type=float,
                    default=float(os.environ.get('PISOT_PATIENT_DRAIN_SECONDS', '180')),
                    help='same, for SIGUSR1 (planned stops; default 180)')
    args = ap.parse_args()
    if 'PISOT_TEST_COORD_CAPS' in os.environ:   # removed (#930); refused so that =0 is not silently ignored
        raise SystemExit('ERROR: PISOT_TEST_COORD_CAPS was removed (#930): the root-coordinate closures '
                         'always apply, so it can neither turn them on nor off. Unset it.')
    _STOP['short'], _STOP['patient'] = args.drain_seconds, args.patient_drain_seconds
    for _name in ('SIGTERM', 'SIGINT', 'SIGUSR1'):
        if hasattr(signal, _name):
            signal.signal(getattr(signal, _name), _on_stop_signal)
    shard_indices, shard_total = parse_shard_spec(args.shard)
    trace_k = args.trace_k
    d_max = args.d_max or (37 if trace_k == 2 else (15 if trace_k == 1 else 37))
    t_min = max(1, args.t_min)
    t_max = args.t_max or (17 if trace_k == 2 else (7 if trace_k == 1 else 17))
    if trace_k != 2:
        # Isolate non-trace-2 runs (e.g., trace -1 benchmark) from trace -2 ledgers/checkpoints!
        import stage1
        results_path = args.results_file or os.path.join(BASE, f'q_search_results_tr{trace_k}.jsonl')
        q_search.CKPT_DIR = os.path.join(BASE, f'q_search_checkpoint_tr{trace_k}')
        stage1.PROGRESS = os.path.join(BASE, f'progress_pipeline_tr{trace_k}.txt')
    else:
        results_path = args.results_file or RESULTS
    refusal = check_test_run_args(args.test_run, args.s3_queue,
                                  args.results_file, args.ckpt_dir) \
        or check_research_env(args.test_run) \
        or walk_selection.test_run_refusal(args.test_run) \
        or piece_worker.check_args(args.test_run, args.s3_queue)
    if refusal:
        raise SystemExit('ERROR: ' + refusal)
    walk_engine = walk_selection.start()
    if args.ckpt_dir:
        ckpt_dir = os.path.abspath(args.ckpt_dir)
        live_ckpt = os.path.abspath(os.path.join(BASE, 'q_search_checkpoint'))
        if not args.results_file or \
                os.path.abspath(results_path) == os.path.abspath(RESULTS):
            raise SystemExit('ERROR: --ckpt-dir needs its own --results-file '
                             '(not the live q_search_results.jsonl), so an '
                             'isolated run cannot append to the live ledger.')
        if args.s3_queue and not args.test_run:
            raise SystemExit('ERROR: --ckpt-dir is for isolated runs and cannot '
                             'be combined with --s3-queue (it would claim and '
                             'mark done tasks in a shared queue) unless '
                             '--test-run names a test queue.')
        if os.path.realpath(ckpt_dir) == os.path.realpath(live_ckpt):
            raise SystemExit('ERROR: --ckpt-dir points at the live '
                             'q_search_checkpoint/; use a separate directory.')
        import stage1
        q_search.CKPT_DIR = ckpt_dir
        stage1.PROGRESS = os.path.join(ckpt_dir, 'progress_pipeline.txt')
        os.makedirs(ckpt_dir, exist_ok=True)
        print(f'isolated run: ckpt_dir={ckpt_dir} results={results_path}', flush=True)
    t0 = time.time()
    t_proc_start = time.perf_counter()
    init_phases = {}
    # Stage A exact check
    if trace_k == 2:
        A = A_poly([2, 3, 5, 7, 11, 13])
        kill = amgm_filter('B', A, 37, 1, trace_k=2)
        ctrl = amgm_filter('A', A, 38, 1, trace_k=2)
        write_progress('stageA_zw_kill_check', time.time() - t0, 0, 0, 0,
                       f'd37B_F0_LB_surv={kill}\nd38A_F0_LB_surv={ctrl}\n')
        print('d37B kill check (F0,LB,survivor):', kill, flush=True)
        print('d38A control (F0,LB,survivor):', ctrl, flush=True)
    elif trace_k == 1:
        A1 = A_poly([2, 3, 5, 7])
        ctrl1 = amgm_filter('A', A1, 16, 1, trace_k=1)
        kill1 = amgm_filter('B', A1, 15, 1, trace_k=1)
        print('trace -1 d16A control (F0,LB,survivor):', ctrl1, flush=True)
        print('trace -1 d15B check   (F0,LB,survivor):', kill1, flush=True)
    # Trace -2 only: the committed ledger/ folder beside the results file holds
    # cells too big for the main file; they are done even with no S3 marker.
    import committed_ledger
    ledger = Results(results_path, committed_ledger.archive_dir_of(results_path)
                     if trace_k == 2 else None)
    done = ledger.read()
    caps_mode = 'large' if args.assume_large_L_caps else args.caps_mode
    if trace_k != 2 and caps_mode != 'none':
        raise SystemExit(
            f'ERROR: --caps-mode {caps_mode} is specific to trace -2; '
            f'use --caps-mode none for --trace-k {trace_k} (unconditional).'
        )
    # degree-dependent L caps by dmax row: (A,B); apply row with smallest dmax>=d
    CLAIMED = [(22,6,9),(25,9,10),(28,9,12),(30,11,13),(32,11,13),
               (34,12,14),(35,13,14),(36,13,15),(37,14,15)]
    WEAKER = [(22,14,17),(25,15,19),(28,17,19),(30,17,20),(32,18,21),
              (34,19,21),(35,19,22),(36,20,22),(37,20,23)]
    # Astra PR #7 exact rational whole-branch exclusions (first excluded L, inclusive;
    # 48/48 machine-checked Fraction certificates in docs/ASTRA-branches.zip/check_branches.py).
    ASTRA_EXCL_L = {
        (12, 'B', 0): 9,  (12, 'B', 1): 8,  (12, 'A', 0): 9,  (12, 'A', 1): 8,
        (13, 'B', 0): 9,  (13, 'B', 1): 9,  (13, 'A', 0): 9,  (13, 'A', 1): 9,
        (14, 'B', 0): 10, (14, 'B', 1): 10, (14, 'A', 0): 10, (14, 'A', 1): 10,
        (15, 'B', 0): 11, (15, 'B', 1): 10, (15, 'A', 0): 11, (15, 'A', 1): 10,
        (16, 'B', 0): 11, (16, 'B', 1): 11, (16, 'A', 0): 11, (16, 'A', 1): 11,
        (17, 'B', 0): 12, (17, 'B', 1): 11, (17, 'A', 0): 12,
    }
    # Root-bound whole-cell exclusions (first excluded L, inclusive). Each entry lowers
    # ASTRA's threshold above: every L from this value up to ASTRA's is excluded, for all
    # eight vanishing patterns of Q(1), Q(2), Q(3) and every first coefficient, by the exact
    # certificates in analysis/root_caps/ (python3 analysis/root_caps/check_caps.py witnesses).
    ROOT_EXCL_L = {
        (14, 'B', 0): 9,  (14, 'B', 1): 9,  (14, 'A', 0): 9,  (14, 'A', 1): 8,
        (15, 'B', 0): 10, (15, 'B', 1): 9,  (15, 'A', 0): 10, (15, 'A', 1): 9,
        (16, 'B', 1): 10, (16, 'A', 0): 10, (16, 'A', 1): 10,
        (17, 'B', 0): 11, (17, 'B', 1): 10, (17, 'A', 0): 11,
    }
    # Root-coordinate whole-cell closures (first excluded L, inclusive). Each entry lowers
    # the thresholds above: the certificates of analysis/root_coordinate_cuts exclude every
    # A_1 of the window in all eight masks for each L from this value up to ROOT_EXCL_L,
    # for Pisot UNITS only (review A4b). Approved for proof work by Drew, 2026-12-31
    # (docs/reviews/CELLBLOCK.md). Evidence:
    # docs/reviews/STEP0_root_coordinate_signoff.md (claims-t14-8 for t=14, the archive
    # folder root_t15 for t=15). Checked by analysis/test_coord_caps.py.
    COORD_EXCL_L = {
        (14, 'B', 0): 7,  (14, 'B', 1): 7,  (14, 'A', 0): 7,  (14, 'A', 1): 7,
        (15, 'B', 0): 8,  (15, 'B', 1): 7,  (15, 'A', 0): 8,  (15, 'A', 1): 8,
    }
    # Which cells this run covers. Recorded with a test run, so one started under other caps
    # is not finished under these (check_resume_env, check_shared_run_env).
    caps_version = hashlib.sha256(json.dumps(
        [caps_mode, CLAIMED, WEAKER, sorted((list(k), v) for k, v in ASTRA_EXCL_L.items()),
         sorted((list(k), v) for k, v in ROOT_EXCL_L.items()),
         sorted((list(k), v) for k, v in COORD_EXCL_L.items())],
        sort_keys=True).encode()).hexdigest()[:12]
    def l_cap(case, t, delta, d, upto=3):
        # upto: how many exclusion tables apply (ASTRA, root-bound, root-coordinate).
        if caps_mode == 'none': return 60
        if caps_mode == 'large': return 16 if case=='A' else 19
        table = CLAIMED if caps_mode in ('claimed', 'certified') else WEAKER
        cap = 60
        for dmax,ca,cb in table:
            if d <= dmax:
                cap = ca if case=='A' else cb
                break
        if caps_mode in ('claimed', 'certified'):
            for excl_table in (ASTRA_EXCL_L, ROOT_EXCL_L, COORD_EXCL_L)[:upto]:
                excl = excl_table.get((t, case, delta))
                if excl is not None and excl - 1 < cap:
                    cap = excl - 1
        return cap
    s3q = None
    if args.s3_queue:
        sys.path.insert(0, os.path.abspath(os.path.join(BASE, '..', '..', 'cluster')))
        from s3_queue import S3WorkQueue, STATS as _S3_STATS
        _c0 = _S3_STATS.n
        _tp = time.perf_counter()
        s3q = S3WorkQueue(args.s3_queue, lease_ttl=args.lease_ttl)
        try:
            s3q.verify_access()
        except RuntimeError as e:
            # Exit as a crash, never as "job finished": an unreadable queue would
            # otherwise look like every task is taken, and the node would power off.
            print(f'FATAL: work queue unusable: {e}', flush=True)
            raise SystemExit(2)
        init_phases['verify_access_sec'] = round(time.perf_counter() - _tp, 4)
        if args.test_run:
            _tp = time.perf_counter()
            refusal = check_shared_run_env(s3q, args.test_run, caps_version=caps_version)
            init_phases['shared_env_sec'] = round(time.perf_counter() - _tp, 4)
            if refusal:
                raise SystemExit('ERROR: ' + refusal)
        _tp = time.perf_counter()
        done.update(remote_done(s3q))
        init_phases['remote_done_sec'] = round(time.perf_counter() - _tp, 4)
        init_phases['s3_init_calls'] = _S3_STATS.n - _c0
    # Test-only faults (fault_hooks.py): run.sh gives them to test runs only. A bad value ends the worker
    # at once, because a test that asked for a fault and did not get one would look like a pass.
    try:
        fault_crash_sec = fault_hooks.crash_after_sec()
        fault_cell = fault_hooks.fail_cell()
    except fault_hooks.BadFault as exc:
        print(f'FATAL: {exc}', flush=True)
        raise SystemExit(fault_hooks.EXIT_BAD_SETTING)
    if (fault_crash_sec is not None or fault_cell is not None) and not args.test_run:
        print('FATAL: PISOT_CRASH_AFTER_SEC and PISOT_FAIL_CELL are for test runs only', flush=True)
        raise SystemExit(fault_hooks.EXIT_BAD_SETTING)
    if fault_cell is not None and piece_worker.requested():
        print('FATAL: PISOT_FAIL_CELL does nothing with the piece queue; use it on a plain search job', flush=True)
        raise SystemExit(fault_hooks.EXIT_BAD_SETTING)
    fault_thread = None
    if fault_crash_sec is not None:
        fault_thread = fault_hooks.start_crash_timer(
            fault_crash_sec, fault_hooks.marker_path(os.path.dirname(os.path.abspath(results_path))))
    if fault_cell is not None:
        print(f'fault hook: every sub-task of cell {fault_cell} will fail (PISOT_FAIL_CELL)', flush=True)
    _t_plan_start = time.perf_counter()
    # Portable checkpoints: the lease holder uploads its split state, and a new
    # claimant resumes from the furthest copy instead of starting over.
    ckpt_sync = None
    ckpt_sync_sec = float(os.environ.get('PISOT_CKPT_SYNC_SEC', '600'))
    if s3q is not None and os.environ.get('PISOT_CKPT_SYNC', '1') != '0':
        from ckpt_sync import CheckpointSync
        ckpt_sync = CheckpointSync(s3q, q_search, trace_k=trace_k)
    live_caps = Exclusions(os.environ.get('PISOT_EXCLUSIONS')
                           if caps_mode in ('certified', 'claimed') and trace_k == 2 else None)
    live_caps.refresh()
    print(f'trace_k={trace_k} d_max={d_max} t_range=[{t_min},{t_max}] caps_mode={caps_mode} '
          f'shard={args.shard or "all"} s3_queue={args.s3_queue or "none"}', flush=True)
    hb_note = q_search.heartbeat_note()
    if hb_note:
        print(hb_note, flush=True)
    tasks_done = len(done)
    total_candidates = 0
    # Task order (t, L, (case, delta)): B1 first (largest ceiling/F0, highest
    # survivor density), then A1 immediately followed by its B0 qcache twin,
    # then A0. Exact same complete task set, faster survivor discovery.
    CASE_DELTA_ORDER = (('B', 1), ('A', 1), ('B', 0), ('A', 0))
    only = parse_only_cells(args.only_cells)
    pending = []
    skipped = []
    root_capped = []   # cells only ROOT_EXCL_L removes: reported once, below
    coord_capped = []  # cells only COORD_EXCL_L removes on top of that: reported once, below
    universe = []      # every cell this run covers, done or not (test runs)
    if args.interleave_t:
        outer = ((t, L) for L in range(2, 61) for t in range(t_min, t_max + 1))
    else:
        outer = ((t, L) for t in range(t_min, t_max + 1) for L in range(2, 61))
    for t, L in outer:
        for case, delta in CASE_DELTA_ORDER:
            if ceiling(case, t, delta, L, trace_k=trace_k) <= 0 or \
                    degree_d(case, t, delta) > d_max:
                continue
            if shard_indices is not None and \
                    shard_bucket(case, t, delta, L, shard_total) not in shard_indices:
                continue
            key = (case, t, delta, L)
            if only is not None and key not in only:
                continue        # not this worker's: left pending for other nodes
            if L > l_cap(case, t, delta, degree_d(case, t, delta)) or key in live_caps.keys:
                d = degree_d(case, t, delta)
                if key not in live_caps.keys and L <= l_cap(case, t, delta, d, upto=1):
                    (coord_capped if L <= l_cap(case, t, delta, d, upto=2) else root_capped).append(key)
                skipped.append((key, 'capped'))
                continue
            universe.append(key)
            if key in done:
                skipped.append((key, 'done_elsewhere'))
            else:
                pending.append(key)
    if only is not None:
        # Say what became of each named cell: a typo or a capped cell must not pass
        # for work done.
        planned = set(universe)
        for key in sorted(only - planned):
            case, t, delta, L = key
            if not t_min <= t <= t_max:
                why = 'outside --t-min/--t-max'
            elif ceiling(case, t, delta, L, trace_k=trace_k) <= 0 or degree_d(case, t, delta) > d_max:
                why = 'not a cell of this search'
            elif shard_indices is not None and \
                    shard_bucket(case, t, delta, L, shard_total) not in shard_indices:
                why = 'in another shard'
            else:
                why = 'excluded by a cap, so not searched'
            print(f'only_cells: {case}{t}.{delta}.{L} is {why}', flush=True)
        if not planned:
            raise SystemExit('ERROR: --only-cells names no cell this worker can search '
                             '(see the lines above).')
        print('only_cells=' + ','.join(f'{c}{t}.{d}.{L}' for c, t, d, L in universe)
              + ': every other cell is left pending for other nodes', flush=True)
    if fault_cell is not None and fault_cell not in universe:
        print(f'FATAL: PISOT_FAIL_CELL={fault_cell} is not a cell this worker will search (outside the t range, '
              'not a cell of this search, in another shard or capped); the fault could not happen', flush=True)
        raise SystemExit(fault_hooks.EXIT_BAD_SETTING)
    # With PISOT_QCACHE_REUSE off, a cell that is already done must have been enumerated with reuse off
    # (review A17, N1/G4): checked here, before any work, for the classic and the piece-queue path alike.
    reuse_off = not qcache_reuse.enabled()
    reuse_ok = set()        # in-scope cells whose records passed; a cell outside it is never counted
    reuse_scope = {k for k in universe if qcache_reuse.in_scope(k)}
    if reuse_off:
        start_done = sorted(k for k, why in skipped if why == 'done_elsewhere' and k in reuse_scope)
        reuse_ok.update(_check_done_at_start(start_done, results_path, ledger.archive_dir, s3q))
    order_name = os.environ.get('PISOT_CLAIM_ORDER', '').strip()
    if order_name and order_name != 'list':
        pending[:] = claim_order_for(pending, order_name, args.interleave_t)
    workers = max(1, args.workers)
    # In --s3-queue mode, honor --window so one node doesn't greedily lease all
    # remaining tasks in S3 (32 cores stay saturated by dispatching multiple
    # specs per task across a smaller task window like --window 8).
    window = max(1, args.window) if s3q is not None else max(args.window, workers if workers == 1 else workers + 2)
    lazy_claim = s3q is not None and os.environ.get('PISOT_LAZY_CLAIM', '0') == '1'
    print(f'pending_tasks={len(pending)} done={tasks_done} '
          f'window={window} workers={workers} sub_timeout={args.sub_timeout}'
          + (' lazy_claim=1' if lazy_claim else ''),
          flush=True)
    print(f'root_caps_skipped={len(root_capped)}'
          + (' ' + ','.join(f'{c}{t}.{d}.{L}' for c, t, d, L in sorted(root_capped)) if root_capped else ''),
          flush=True)
    print(f'coord_caps_skipped={len(coord_capped)}'
          + (' ' + ','.join(f'{c}{t}.{d}.{L}' for c, t, d, L in sorted(coord_capped)) if coord_capped else ''),
          flush=True)
    shadow_path = os.environ.get('PISOT_SHADOW_LEDGER_PATH') or \
        os.path.join(os.path.dirname(os.path.abspath(results_path)), 'shadow_ledger.jsonl')
    shadow = ShadowLedger(shadow_path,
                          enabled=os.environ.get('PISOT_SHADOW_LEDGER', '1') != '0',
                          test_run=args.test_run)
    git_sha, git_dirty = _git_state(BASE)
    if args.test_run and not git_sha:     # a test run's own copy of the code
        git_sha = os.environ.get('PISOT_TEST_GIT_SHA') or None
    # Written into every row this run finishes: proof or test, which run, which commit
    # (muse-resume/pipeline/row_origin.py; the piece queue adds its table below).
    origin = row_origin.build(args.test_run, git_sha or '', **_search_switches(caps_version))
    # From t = 14 the certifier refuses a record without every search switch written as row_origin says (#942):
    # stop before the first cell, not after hours of search (switch_guard.py; a test run is never checked this way).
    unstamped = switch_guard.origin_problems(origin, not args.test_run, pending)
    if unstamped:
        raise SystemExit('ERROR: this proof run reaches t >= %d but its rows would lack search switches the certifier '
                         'requires (%s). Nothing was searched.' % (switch_guard.STAMPED_FROM_T, '; '.join(unstamped)))

    run_file = os.path.join(os.path.dirname(os.path.abspath(results_path)), 'run.json')
    if args.test_run:
        refusal = check_resume_env(run_file, args.test_run, caps_version=caps_version) \
            or _run_about().refusal(run_file, args.test_run)
        if refusal:
            raise SystemExit('ERROR: ' + refusal)
    run_details = test_run_details(run_file, args.test_run) if args.test_run else {}

    def _write_run_file():
        if not args.test_run:
            return
        write_run_file(run_file, {
            'v': 1, 'run_id': args.test_run, **run_details, 't_min': t_min, 't_max': t_max,
            'caps_mode': caps_mode, 'caps_version': caps_version,
            'exclusions_version': live_caps.version, 'sub_timeout': args.sub_timeout,
            'workers': workers, 'window': window, 'git_sha': git_sha,
            'git_dirty': git_dirty, 'shared': bool(args.s3_queue),
            'enum_q_env': enum_q_env(),
            'cells': [list(k) for k in universe if k not in live_caps.keys]})
    _write_run_file()
    init_phases['plan_sec'] = round(time.perf_counter() - _t_plan_start, 4)
    init_phases['total_init_sec'] = round(time.perf_counter() - t_proc_start, 4)
    qcache_reuse.announce()
    # The settings behind origin.enum_env, in the log only (every row carries just the hash).
    print(f'enum_env {origin["enum_env"]}: ' + (', '.join(f'{k}={v}' for k, v in q_search.enum_env_items())
                                               or 'no ENUM_Q_* setting that can change the search'), flush=True)
    shadow.emit('run_start', host=socket.gethostname(), vcpus=os.cpu_count(),
                cpu_model=_cpu_model(), git_sha=git_sha, git_dirty=git_dirty,
                enum_q_sha256=_file_sha256(q_search.ENUM_Q),
                enum_q_version=q_search.ENUM_Q_VERSION, enum_q_env=enum_q_env(),
                workers=workers, window=window, sub_timeout=args.sub_timeout,
                caps_mode=caps_mode, caps_version=caps_version, exclusions_version=live_caps.version, trace_k=trace_k,
                t_min=t_min, t_max=t_max, d_max=d_max, shard=args.shard or None,
                s3_queue=bool(args.s3_queue), isolated=bool(args.ckpt_dir),
                pending_tasks=len(pending), done_tasks=tasks_done,
                max_subtasks=args.max_subtasks or None,
                inline_lll=os.environ.get('STAGE2_INLINE_LLL', '1') != '0',
                lazy_claim=lazy_claim,
                **qcache_reuse.row_fields(),
                **({'astra_walk': walk_engine} if walk_engine != 'python' else {}),
                init_phases=init_phases)
    submit_info = {}   # Future -> (submit wall time, eff_timeout, atomic_round)
    submit_since_start = {}  # Future -> perf_counter offset from worker start
    subtasks_run = 0
    active = []        # keys currently admitted into the active window
    states = {}        # key -> loaded split state dict
    in_flight_specs = {}  # key -> set of json-encoded specs currently running
    mark_done_retry = {}  # key -> (first_fail_mono, next_retry_mono, attempts)
    in_flight = {}     # Future -> (key, kind, spec_json)
    # Keys this node already holds the S3 claim for before they are activated:
    # B0 twins claimed together with their A1.
    preclaimed = set()
    claim_kinds = {}  # key -> 'claim'|'steal' from the atomic queue write
    claim_leases = {}  # key -> what a steal found of the old lease, for task_claim
    held_seen = {}     # key -> host last reported holding it (task_held is written once per holder)
    waiting_reported = set()  # B0 keys already emitted as task_waiting
    rr_idx = 0
    _spec_key_cache = {}
    def _spec_key(sp):
        ent = _spec_key_cache.get(id(sp))
        if ent is None or ent[0] is not sp:
            if len(_spec_key_cache) > 200000:
                _spec_key_cache.clear()
            ent = (sp, json.dumps(sp, sort_keys=True))
            _spec_key_cache[id(sp)] = ent
        return ent[1]
    task_errors = {}   # key -> consecutive deterministic error count (B2)
    quarantined = set()

    def _quarantine_task(key, reason):
        if key in quarantined:
            return
        quarantined.add(key)
        if key in active:
            active.remove(key)
        preclaimed.discard(key)
        if not in_flight_specs.get(key):
            states.pop(key, None)
            in_flight_specs.pop(key, None)
            if s3q and s3q.owns(label(key)):
                _upload_in_turn(key, None, release=True)
        print(key, 'QUARANTINED (other workers continue):',
              reason, flush=True)
        shadow.emit('task_quarantined', **_task_fields(key), reason=str(reason)[:500])
        # Topic from PISOT_NTFY_TOPIC or NTFY_TOPIC; unset sends nothing. Never raises.
        import pisot_ntfy
        pisot_ntfy.send_notice(pisot_ntfy.task_quarantined(key, reason))

    recert_procs = []

    def _start_recertify(key, n_undecided):
        """Hand survivors the inline LLL check left undecided to recertify.py,
        as a separate nice'd process so the search keeps its cores and slots.
        It only appends to recert_results.jsonl; the results row is unchanged."""
        if os.environ.get('PISOT_RECERTIFY', '1') == '0':
            return
        recert_procs[:] = [p for p in recert_procs if p.poll() is None]
        case, t, delta, L = key
        cmd = [sys.executable, os.path.join(BASE, 'recertify.py'),
               '--results', results_path, '--task', f'{case},{t},{delta},{L}',
               '--procs', os.environ.get('PISOT_RECERTIFY_PROCS', '2')]
        log_path = os.path.join(os.path.dirname(os.path.abspath(results_path)),
                                'recert.log')
        try:
            with open(log_path, 'a') as lf:
                recert_procs.append(subprocess.Popen(
                    cmd, stdout=lf, stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL, start_new_session=True))
        except OSError as e:
            print(f'recertify launch failed for {key}: {e!r}', flush=True)
            return
        shadow.emit('recertify_start', **_task_fields(key), undecided=n_undecided)

    def _finish_task(key, state):
        nonlocal tasks_done, total_candidates
        reason = _reason(key)
        if reason:
            _abandon(key, reason)
            return
        case, t, delta, L = key
        c_fin = time.perf_counter()
        try:
            r = row_origin.stamp(split_result(state, trace_k=trace_k), origin)
        except (OSError, UnicodeError) as e:
            # A saved file of the cell cannot be read, and a solution may be in it: store and delete nothing.
            _quarantine_task(key, f'saved progress cannot be read: {e!r}')
            return
        if reuse_off:
            _reuse_vet([key], own_row=r)        # a row that took the cache is never written or marked done
        if s3q is not None:
            _wait_for_uploads(key)
            tname = f'{case}_{t}_d{delta}_L{L}'
            try:
                s3q.mark_done(tname, r)
                mark_done_retry.pop(key, None)
            except Exception as exc:
                _report('mark_done_error', **_task_fields(key), error=repr(exc)[:300])
                if stop_requested or _STOP['sig']:
                    return
                if hasattr(s3q, 'holds') and not s3q.holds(tname):
                    # Lease expired or stolen while S3 was unreachable; do not quarantine.
                    mark_done_retry.pop(key, None)
                    return
                now_m = time.monotonic()
                first_at, _next_at, attempts = mark_done_retry.get(key, (now_m, 0.0, 0))
                attempts += 1
                max_retry = min(600.0, float(getattr(s3q, 'lease_ttl', 1200) or 1200) / 2.0)
                if now_m - first_at >= max_retry:
                    mark_done_retry.pop(key, None)
                    _quarantine_task(key, f's3 mark_done failed for {now_m - first_at:.0f}s: {exc!r}')
                    return
                backoff = min(30.0, 2.0 ** min(attempts, 5))
                mark_done_retry[key] = (first_at, now_m + backoff, attempts)
                print(f'  [warn] s3 mark_done failed for {tname} (try {attempts}): {exc!r}; '
                      f'retrying in {backoff:.0f}s', flush=True)
                return
        total_candidates += len(r['survivors'])
        with open(results_path, 'a') as f:
            f.write(json.dumps(r) + '\n'); f.flush()
            os.fsync(f.fileno())
        preclaimed.discard(key)
        tasks_done += 1
        done.add(key)
        active.remove(key)
        states.pop(key, None)
        in_flight_specs.pop(key, None)
        cleanup_split(case, t, delta, L)
        if not (case == 'A' and delta == 1):
            cmode = 'A1B0' if (case, delta) == ('B', 0) else _enum_q_mode(case, delta)
            cleanup_qcache(t, L, ceiling(case, t, delta, L, trace_k=trace_k),
                           mode=cmode, trace_k=trace_k)
        print(key, 'COMPLETE Q', r['Q_count'], 'surv',
              len(r['survivors']), r['stderr'], flush=True)
        n_undecided = sum(1 for s in r['survivors']
                          if s.get('lll_status') in ('BUDGET_EXCEEDED', 'ERROR'))
        if n_undecided:
            _start_recertify(key, n_undecided)
        shadow.emit('task_finish', **_task_fields(key), Q_count=r['Q_count'],
                    survivors=len(r['survivors']), nodes_total=state.get('nodes_total', 0),
                    elapsed=state.get('elapsed', 0.0),
                    subtasks_done=state.get('subtasks_done', 0),
                    splits=state.get('splits', 0), timeouts=state.get('timeouts', 0),
                    qcache_hit=bool(state.get('qcache_hit')),
                    finish_sec=round(time.perf_counter() - c_fin, 6))

    draining = {}

    def _report(event, **fields):
        print(event, fields, flush=True)
        shadow.emit(event, **fields)

    def _archive(key, reason):
        path = q_search._archive_split(*key, reason)
        if path:
            _report('checkpoint_archived', **_task_fields(key), reason=reason, path=path)

    # Scope startup cleanup to this worker's trace, range and shard.
    for key, reason in skipped:
        path = q_search._split_state_path(*key)
        if os.path.exists(path):
            try:
                with open(path) as src:
                    state = json.load(src)
                if state.get('trace_k', 2) == trace_k:
                    _archive(key, reason)
            except (ValueError, OSError) as exc:
                _report('archive_error', error=str(exc))

    def _reason(key):
        if key in live_caps.keys:
            return 'capped'
        if key in done:
            return 'done_elsewhere'
        if s3q and (key in states or key in preclaimed) and not s3q.owns(label(key)):
            return 'lease_lost'
        return None

    def _retire(key):
        reason = draining.pop(key)
        if reason == 'lease_lost':
            # A failed heartbeat is not proof of completion. Preserve the
            # resumable state and go through the normal claim gate again.
            pending.append(key)
        else:
            try:
                _archive(key, reason)
            except (OSError, UnicodeError) as exc:          # left where it is
                _report('archive_error', **_task_fields(key), error=str(exc))
        states.pop(key, None)
        in_flight_specs.pop(key, None)
        if s3q and s3q.owns(label(key)):
            # Its checkpoint is set aside; a solution or hold in it is sent before the lease goes.
            _upload_in_turn(key, None, release=True)

    def _abandon(key, reason):
        if key in active:
            active.remove(key)
        if key in pending:
            pending.remove(key)
        preclaimed.discard(key)
        draining[key] = reason
        _report('task_abandoned', **_task_fields(key), reason=reason,
                caps_version=caps_version, exclusions_version=live_caps.version)
        if not in_flight_specs.get(key):
            _retire(key)

    pool_ref = {}            # the process pool, for _reuse_fatal
    reuse_held = set()       # done-looking cells whose records could not be read yet: kept out of `done`
    reuse_held_since = {}    # cell -> when it was first held; qcache_reuse.HOLD_GIVE_UP_SEC ends the wait (N5)
    reuse_retry = [0.0]

    def _reuse_fatal(message):
        """Stop the worker for a done cell that cannot stand with reuse off: no new work, in-flight searches
        are killed (they would not be used), leases are given back, and the run ends with exit 1."""
        print(f'ERROR: {message}', flush=True)
        shadow.emit('run_end', reason='error', error=message[:500], tasks_done=tasks_done,
                    wall_sec=round(time.time() - t0, 3))
        shadow.close()
        _kill_pool_children()
        if pool_ref.get('ex') is not None:
            pool_ref['ex'].shutdown(wait=False, cancel_futures=True)
        _release_leases()
        raise SystemExit(1)

    def _reuse_vet(keys, own_row=None):
        """Reuse off: the keys of `keys` that may be counted as done. An A1/B0 cell in range that is not yet
        verified has its records read now (results rows, committed ledger, S3 marker); a record that fails
        stops the worker (`_reuse_fatal`), one that cannot be read leaves the cell out and held for a retry.
        `own_row`: the row this node just built for the one key, checked before it is written anywhere."""
        if not reuse_off:
            return set(keys)
        ok = set()
        todo = []
        for k in keys:
            if k in reuse_ok or k not in reuse_scope:
                ok.add(k)
            else:
                todo.append(k)
        if not todo:
            return ok
        if own_row is not None:
            verdicts = {k: (('bad', why) if (why := qcache_reuse.reused_done_problem(
                qcache_reuse.fields_of(own_row), 'the row this node built')) else None) for k in todo}
        else:
            verdicts = qcache_reuse.verify_done_cells(todo, results_path, ledger.archive_dir, s3q)
        for k, v in verdicts.items():
            if v is None:
                reuse_ok.add(k)
                reuse_held.discard(k)
                ok.add(k)
            elif v[0] == 'bad':
                print(f'qcache_reuse refused {qcache_reuse.cell_label(k)}: {v[1]}', flush=True)
                _reuse_fatal(qcache_reuse.refusal_text(k, v[1], 'bad'))
            else:
                now = time.monotonic()
                since = reuse_held_since.setdefault(k, now)
                if now - since > qcache_reuse.HOLD_GIVE_UP_SEC:     # N5: not a bad moment any more
                    print(f'qcache_reuse refused {qcache_reuse.cell_label(k)}: {v[1]} (held {now - since:.0f}s)',
                          flush=True)
                    _reuse_fatal(qcache_reuse.hold_text(qcache_reuse.cell_label(k), now - since, v[1]))
                if k not in reuse_held:
                    print(f'qcache_reuse waiting on {qcache_reuse.cell_label(k)}: {v[1]}', flush=True)
                reuse_held.add(k)
        return ok

    def _reconcile():
        nonlocal tasks_done
        before = len(done), live_caps.version
        poll.update(done, _report)
        if reuse_off:
            # Cells another node finished since the last look (the results file, S3 markers): counted only
            # once their records pass. Held cells are asked again every 10 s; Poll adds them back each time.
            fresh = {k for k in done if k not in reuse_ok and k in reuse_scope}
            cand = fresh | reuse_held
            if cand and (fresh - reuse_held or time.monotonic() >= reuse_retry[0]):
                reuse_retry[0] = time.monotonic() + qcache_reuse.HOLD_RETRY_SEC
                ok = _reuse_vet(sorted(cand))
                done.difference_update(cand - ok)
                done.update(ok & cand)
            else:
                done.difference_update(cand)
        tasks_done = len(done)
        if before[1] != live_caps.version:
            _write_run_file()
        if before != (len(done), live_caps.version):
            for key in pending[:]:
                reason = _reason(key)
                if reason:
                    _abandon(key, reason)
        for key in active[:]:
            reason = _reason(key)
            if reason:
                _abandon(key, reason)
        for key in list(held_elsewhere):
            if key in done or key in live_caps.keys:
                held_elsewhere.discard(key)

    # Cells another node holds a lease on. They used to be dropped on a failed
    # claim, so a node whose remaining cells were all leased elsewhere exited 0
    # ("job finished"), powered off, and stranded its own further-along
    # checkpoints (E1, 2026-12-21). Now they are retried until done.
    held_elsewhere = set()
    held = {'last_retry': time.time(), 'last_full': time.time(), 'idle_since': None}
    held_poll_sec = float(os.environ.get('PISOT_HELD_POLL_SEC', '60'))
    held_full_sec = float(os.environ.get('PISOT_HELD_FULL_SEC', '300'))
    held_wait_sec = float(os.environ.get('PISOT_HELD_WAIT_SEC', str(2 * args.lease_ttl)))

    def _retry_held(force=False):
        """Put held cells back in pending so _refill_active tries them again.
        Claim attempts run on this (dispatch) thread and cost seconds each on
        the aws CLI path, so: never while the window is full, and between full
        retries only for cells whose claim is absent or older than the lease
        TTL according to one listing. A full retry (which also catches
        released claims) runs every PISOT_HELD_FULL_SEC, or when forced
        because the node is otherwise idle."""
        if not held_elsewhere:
            return
        now = time.time()
        if not force:
            if now - held['last_retry'] < held_poll_sec or len(active) >= window:
                return
        held['last_retry'] = now
        keys = sorted(held_elsewhere)
        if force or now - held['last_full'] >= held_full_sec:
            held['last_full'] = now
        else:
            try:
                ages = s3q.claim_ages()
            except Exception:
                ages = None
            if ages is not None:
                def _worth_trying(k):
                    if label(k) not in ages:
                        return True            # no claim object at all
                    age = ages[label(k)]
                    return age is None or age > args.lease_ttl
                keys = [k for k in keys if _worth_trying(k)]
        for key in keys:
            held_elsewhere.discard(key)
            if key not in done and key not in pending and key not in active:
                pending.append(key)

    def _sleep_unless_stopped(sec):
        end = time.time() + sec
        while time.time() < end and _STOP['sig'] is None:
            time.sleep(min(1.0, max(0.0, end - time.time())))

    last_push = {}   # key -> wall time of the last checkpoint upload attempt
    uploads = {}     # key -> its latest upload in the io pool, which runs after the one before it
    claimed = set()  # every cell this process ever claimed; s3q.owns says which it still holds

    def _ckpt_pull(key, body=True):
        """Before (re)starting a claimed cell, take over the answers saved by its last owner, and with
        body resume from the furthest copy. Returns '' or, if that failed each time, why: the cell must
        then not run here, because it could be stored without a solution that is on record."""
        for wait in (*PULL_RETRY_SEC, None):
            try:
                local = ckpt_sync.local_state(key)
                if body:
                    r = ckpt_sync.pull_if_further(key)
                else:
                    r = 'answers_only' if ckpt_sync.import_evidence(key) else 'no_remote'
                break
            except Exception as exc:
                error = repr(exc)[:300]
                _report('checkpoint_pull_error', **_task_fields(key), error=error)
            if wait is None:
                return error
            _sleep_unless_stopped(wait)
        if r != 'no_remote':
            _report('checkpoint_pull', **_task_fields(key), result=r,
                    local_nodes=(local or {}).get('nodes_total'))
        return ''

    def _ckpt_upload(key, snap):
        try:
            r = ckpt_sync.push(key, snap)
        except Exception as exc:
            r = f'error {exc!r}'[:200]
        if r == 'nothing':
            return
        size = {k: snap[1][k] for k in ('nodes_total', 'bytes')} if snap else {}
        if r != 'pushed':
            print('checkpoint push', label(key), r, flush=True)
        shadow.emit('checkpoint_push', **_task_fields(key), result=r, **size)

    def _upload_in_turn(key, snap, release=False):
        """Hand an upload to the io pool. Those of one cell run in the order they were handed over, and the
        lease goes back, with release, only after the last. The pool starts jobs in order, so the one
        waited for here is running or finished, and two threads cannot wait for each other."""
        before = uploads.get(key)

        def run():
            if before is not None:
                concurrent.futures.wait([before])
            if not s3q.owns(label(key)):
                return              # finished or lost since: the cell is no longer this node's to write to
            if ckpt_sync is not None:
                _ckpt_upload(key, snap)
            if release:
                try:
                    s3q.release(label(key))
                except Exception as exc:
                    print('lease release failed, falling back to expiry', label(key), exc, flush=True)
        uploads[key] = io.submit(run)

    def _wait_for_uploads(key):
        """Wait, however long it takes, until no upload of the cell is running: its lease is held till then."""
        while key in uploads and not uploads[key].done():
            concurrent.futures.wait([uploads[key]], timeout=60)
            if not uploads[key].done():
                print(f'WARNING: an upload of {label(key)} is still running; its lease is kept until it ends', flush=True)

    def _ckpt_push_due(force=False):
        """Upload checkpoints of the active cells every PISOT_CKPT_SYNC_SEC (default 600 s).
        Snapshots are taken on this thread, the only writer of split files; uploads go to the io pool.
        When forced (before all leases are released), upload every cell this node holds a lease on, active
        or not, on this thread and after its earlier uploads: whoever claims one next must see a solution
        or hold this node saved for it. Cells with an upload still running come last."""
        if ckpt_sync is None:
            return
        now = time.time()
        keys = list(active)
        if force:
            keys = sorted((k for k in claimed if s3q.owns(label(k))),
                          key=lambda k: (k in uploads and not uploads[k].done(), k))
        for key in keys:
            if force:
                _wait_for_uploads(key)
            if not s3q.owns(label(key)):
                continue
            if not force and now - last_push.get(key, 0) < ckpt_sync_sec:
                continue
            last_push[key] = now
            try:
                snap = ckpt_sync.snapshot(key)
            except Exception as exc:
                print('checkpoint snapshot failed', label(key), repr(exc), flush=True)
                continue
            (_ckpt_upload if force else _upload_in_turn)(key, snap)

    def _b0_waits(k):
        """A1/B0 dedupe.  B-delta0 shares its Q enumeration with A-delta1 at
        the same (t, L): A1 runs enum_q in mode A1B0 and leaves the Q lines in
        the shared qcache, and a B0 task that starts after that only filters
        them (process_one_subtask, 'cache_complete').  So B0 waits while its
        A1 twin is incomplete and in progress anywhere:
          * locally: A1 pending, active or draining on this node;
          * on another node: A1's claim failed here (held_elsewhere).  The A1
            owner normally claims B0 together with A1 and filters it from its
            own qcache; taking B0 here would enumerate the standalone B0 tree
            a second time.
        B0 runs once A1 is done (here: qcache hit; elsewhere: this node only
        gets B0 if the A1 owner did not hold it, and then enumerates the
        standalone B0 tree, which is a valid, harder-pruned alternative with
        the same results).  A B0 task that already started standalone (a
        resumed checkpoint) keeps that path."""
        if not (k[0] == 'B' and k[2] == 0) or not qcache_reuse.enabled():
            return False        # with PISOT_QCACHE_REUSE off there is nothing to wait for: B0 enumerates its own tree
        twin = ('A', k[1], 1, k[3])
        if twin in done or twin in quarantined or twin in live_caps.keys:
            return False
        return twin in active or twin in pending or twin in draining or \
            twin in held_elsewhere

    def _claim(key):
        """Claim via S3 and remember fresh-claim vs steal for task_claim."""
        if not hasattr(s3q, 'try_claim_info'):  # queues without claim kinds
            if s3q.try_claim(label(key)):
                claimed.add(key)
                return True
            return False
        info = s3q.try_claim_info(label(key))
        lease = {f'prev_{k[len("previous_"):]}' if k.startswith('previous_') else k: info[k]
                 for k in ('previous_host', 'previous_age_sec', 'previous_released', 'previous_same_session',
                           'lease_ttl') if k in info}
        if info.get('claimed'):
            claimed.add(key)
            claim_kinds[key] = info.get('kind') or 'claim'
            if info.get('kind') == 'steal' and 'lease_ttl' in info:
                claim_leases[key] = lease
            held_seen.pop(key, None)
            return True
        if info.get('reason') == 'done':
            if key in _reuse_vet([key]):        # reuse off: counted only once its records pass
                done.add(key)
        elif 'lease_ttl' in info and held_seen.get(key) != info.get('previous_host'):
            # Diagnostics for the lease wait: who held the cell and how old its lease was, once per holder.
            held_seen[key] = info.get('previous_host')
            shadow.emit('task_held', **_task_fields(key), **lease)
        return False

    def _report_waiting():
        """Emit task_waiting once per B0 key entering the waiting state."""
        current = {k for k in pending if _b0_waits(k)}
        for key in sorted(current - waiting_reported):
            shadow.emit('task_waiting', **_task_fields(key),
                        waiting_on=f'A{key[1]} d1 L{key[3]}')
        waiting_reported.intersection_update(current)
        waiting_reported.update(current)

    def _b0_cache_ready(k):
        """True if this node has the finished A1 twin's qcache.  B0 then only
        filters it, but solely from a fresh state: pulling another node's partial
        standalone B0 checkpoint would force the slow path. Its saved answers are
        still taken over (_ckpt_pull without body)."""
        case, t, delta, L = k
        if not qcache_reuse.enabled():      # PISOT_QCACHE_REUSE off: B0 never filters the cache, so it pulls its own body
            return False
        return (case, delta) == ('B', 0) and os.path.exists(_qcache_path(
            t, L, ceiling(case, t, delta, L, trace_k=trace_k), mode='A1B0', trace_k=trace_k))

    def _refill_active(max_add=None):
        _report_waiting()
        added = 0
        while pending and len(active) < window and (max_add is None or added < max_add):
            nxt = None
            for i, k in enumerate(pending):
                if _b0_waits(k):
                    continue
                nxt = pending.pop(i); break
            if nxt is None:
                break
            reason = _reason(nxt)
            if reason:
                _abandon(nxt, reason)
                continue
            case, t, delta, L = nxt
            was_preclaimed = nxt in preclaimed
            claim_sec = None
            ckpt_pull_sec = None
            if s3q is not None:
                if was_preclaimed:
                    preclaimed.discard(nxt)
                else:
                    _tc = time.perf_counter()
                    claimed_ok = _claim(nxt)
                    claim_sec = round(time.perf_counter() - _tc, 4)
                    if not claimed_ok:
                        if nxt not in done:
                            held_elsewhere.add(nxt)   # leased elsewhere (or S3 slow): retry later
                        continue
                held['idle_since'] = None
                # Paired A1+B0 claim in S3-queue mode: reserve B0 twin on the
                # same node so B0 gets a 100% local qcache hit instead of 2x work.
                if case == 'A' and delta == 1:
                    b0_key = ('B', t, 0, L)
                    if b0_key in pending and not _reason(b0_key) and _claim(b0_key):
                        preclaimed.add(b0_key)
                if ckpt_sync is not None:
                    _tpull = time.perf_counter()
                    failed = _ckpt_pull(nxt, body=not _b0_cache_ready(nxt))
                    ckpt_pull_sec = round(time.perf_counter() - _tpull, 4)
                    if failed:
                        _quarantine_task(nxt, f'the answers saved by its last owner cannot be read: {failed}')
                        continue
                    last_push[nxt] = time.time()
            c_load = time.perf_counter()
            try:
                st = load_or_init_split(case, t, delta, L, trace_k=trace_k)
            except (OSError, UnicodeError) as e:
                _quarantine_task(nxt, f'saved progress cannot be read: {e!r}')
                continue
            shadow.emit('task_claim', **_task_fields(nxt),
                        claim_kind=claim_kinds.pop(nxt, 'claim'),
                        **claim_leases.pop(nxt, {}),
                        resumed=bool(st.get('subtasks_done') or st.get('nodes_total')),
                        subtasks_done=st.get('subtasks_done', 0),
                        nodes_total=st.get('nodes_total', 0),
                        queue_len=len(st.get('queue', [])),
                        load_sec=round(time.perf_counter() - c_load, 6),
                        b0_preclaimed=was_preclaimed,
                        **({'claim_sec': claim_sec} if claim_sec is not None else {}),
                        **({'ckpt_pull_sec': ckpt_pull_sec} if ckpt_pull_sec is not None else {}))
            active.append(nxt)
            states[nxt] = st
            in_flight_specs[nxt] = set()
            added += 1
        return added

    def _pick_next_spec():
        nonlocal rr_idx
        if not active:
            return None
        # The lowest open t first, round-robin within it; if fewer active keys than workers,
        # naturally dispatches multiple distinct specs from the same task!
        n = len(active)
        for offset in pick_order(active, rr_idx, args.interleave_t):
            k = active[(rr_idx + offset) % n]
            retry_info = mark_done_retry.get(k)
            if retry_info is not None and time.monotonic() < retry_info[1]:
                continue
            st = states[k]
            case, t, delta, L = k
            # Check for A1/B0 qcache hit or already-complete state
            ceil = ceiling(case, t, delta, L, trace_k=trace_k)
            qp = _qcache_path(t, L, ceil, mode='A1B0', trace_k=trace_k)
            if not in_flight_specs[k]:
                if st['complete']:
                    rr_idx = (rr_idx + offset + 1) % max(len(active), 1)
                    return k, 'finish', None
                if (case, delta) in (('A', 1), ('B', 0)) and \
                        st['subtasks_done'] == 0 and st['Q_count'] == 0 and \
                        not st.get('pending_checks') and \
                        os.path.exists(qp) and not st.get('cache_checked') and \
                        not qcache_reuse.blocked(f'{case}{t}.{delta}.{L}', qp):
                    rr_idx = (rr_idx + offset + 1) % max(len(active), 1)
                    return k, 'qcache', None
                if not st['queue'] and st.get('pending_atomic'):
                    st['atomic_round'] = st.get('atomic_round', 0) + 1
                    st['queue'] = st['pending_atomic']
                    st['pending_atomic'] = []
                    _save_split(st)
                if not st['queue'] and not st.get('pending_atomic') and not st.get('pending_checks'):
                    st['complete'] = True
                    if (case, delta) == ('A', 1):
                        # Publish the shared qcache for the B0 twin, as
                        # apply_spec_outcome does when the last spec lands.
                        q_search._assemble_qcache(case, t, delta, L, trace_k=trace_k, state=st)
                    _save_split(st)
                    rr_idx = (rr_idx + offset + 1) % max(len(active), 1)
                    return k, 'finish', None
            # Dispatch ready check chunks or enum specs within the same round-robin
            # pass so other cells' enum queues cannot starve pending checks.
            work = pick_next_work(st, in_flight_specs[k], _spec_key)
            if work is not None:
                kind, payload = work
                rr_idx = (rr_idx + offset + 1) % n
                return k, kind, payload
        return None

    def _release_leases():
        """Hand every queue claim back so a restarted node (or another node)
        can take the task at once instead of waiting out the 30-minute lease."""
        if s3q is None:
            return
        # Upload first: whoever takes a released cell resumes from this copy.
        try:
            _ckpt_push_due(force=True)
        except Exception as exc:
            print('final checkpoint push failed', exc, flush=True)
        try:
            s3q.release_all()
        except Exception as exc:
            print('lease release failed, falling back to expiry', exc, flush=True)
        s3q.close()

    drain = {'in_flight': 0, 'finished': 0, 'paused': 0, 'abandoned': 0,
             'busy_core_sec': 0.0, 'lost_core_sec': 0.0, 'end': None}

    def _drain_metrics():
        """What this stop cost. lost = work thrown away; idle = cores left waiting."""
        sec = max(0.0, (drain['end'] or time.time()) - _STOP['at'])
        return {'drain_sec': round(sec, 2), 'in_flight': drain['in_flight'],
                'finished': drain['finished'], 'paused': drain['paused'],
                'abandoned': drain['abandoned'],
                'lost_core_sec': round(drain['lost_core_sec'], 1),
                'idle_core_sec': round(max(0.0, workers * sec - drain['busy_core_sec']), 1)}

    def _stopped_exit(reason):
        write_progress(f'pipeline_paused_{reason}', time.time() - t0, tasks_done, 0,
                       total_candidates, f'active={active}\n')
        m = _drain_metrics()
        shadow.emit('run_end', reason=reason, subtasks_run=subtasks_run,
                    tasks_done=tasks_done, wall_sec=round(time.time() - t0, 3), drain=m)
        shadow.close()
        t_rel = time.time()
        _release_leases()
        m.update(release_sec=round(time.time() - t_rel, 2), ts=int(_STOP['at']),
                 signal=signal.Signals(_STOP['sig']).name)
        print('drain metrics ' + json.dumps(m), flush=True)
        try:   # the status feed shows this (watch_status.py)
            q_search._atomic_write(os.path.join(os.path.dirname(os.path.abspath(shadow_path)),
                                                'last_drain.json'), json.dumps(m) + '\n')
        except OSError as exc:
            print('could not write last_drain.json', exc, flush=True)
        raise SystemExit(EXIT_STOPPED)

    if piece_worker.requested():
        try:
            pq, pq_cfg = piece_worker.build_queue(s3q, args.test_run, socket.gethostname())
        except piece_worker.PieceQueueFatal as exc:
            raise SystemExit('ERROR: piece queue: ' + str(exc))
        pq_res = piece_worker.run_piece_queue(
            pq=pq, cfg=pq_cfg, pending=pending, done=done, s3q=s3q,
            results_path=results_path,
            origin=row_origin.build(args.test_run, git_sha or '', table=pq.store.table,
                                    region=pq.store.region, namespace=pq.store.namespace,
                                    **_search_switches(caps_version)),
            caps={'mode': caps_mode, 'version': caps_version},
            trace_k=trace_k, workers=workers, sub_timeout=args.sub_timeout,
            max_subtasks=args.max_subtasks, shadow=shadow, live_caps=live_caps,
            stop_state=_STOP, pool_init=_pool_init, pause_enum_q=_pause_enum_q,
            share_long_pieces=_share_long_pieces,
            kill_pool_children=_kill_pool_children,
            start_recertify=_start_recertify, write_progress=write_progress, t0=t0,
            notify=lambda k, why: __import__('pisot_ntfy').send_notice(
                __import__('pisot_ntfy').task_quarantined(k, why)),
            progress_path=os.path.join(os.path.dirname(os.path.abspath(results_path)), 'pieces.json'),
            **({'start_done': sorted(reuse_ok)} if reuse_off else {}),
        )
        write_progress({0: 'pipeline_done', 75: 'pipeline_paused_signal'}.get(
                           pq_res['exit_code'], 'pipeline_failed'),
                       time.time() - t0, pq_res['tasks_done'], 0, total_candidates, '')
        shadow.emit('run_end',
                    reason={0: 'done', 75: 'signal'}.get(pq_res['exit_code'], 'error'),
                    error=pq_res.get('error') or None,
                    subtasks_run=pq_res['subtasks_run'],
                    pieces_shared=pq_res['pieces_shared'],
                    tasks_done=pq_res['tasks_done'],
                    piece_queue=pq_res['counters'],
                    wall_sec=round(time.time() - t0, 3))
        shadow.close()
        if s3q is not None:
            s3q.close()
        if pq_res['exit_code']:
            raise SystemExit(pq_res['exit_code'])
        return

    stop_requested = False
    abandoned = False
    paused_at = 0.0
    share_sec = share_long_sec()
    fanout_n = share_fanout()
    low_water = share_low_water()
    share_asked, share_at, pieces_shared = set(), 0.0, 0
    plain_fanout_splits, plain_fanout_partials = 0, 0
    if share_sec or fanout_n:
        bits = []
        if share_sec:
            bits.append(f'sharing pieces older than {share_sec:g}s when cores are idle')
        if low_water:
            bits.append(f'low-water {low_water}')
        if fanout_n:
            bits.append(f'in-memory fan-out {fanout_n}')
        print(', '.join(bits), flush=True)
    decouple_check = decouple_check_enabled()
    chunk_lines = check_chunk_lines()
    check_chunks_map = {}
    check_chunks_done, check_chunk_sec, early_children_published = 0, 0.0, 0
    if decouple_check:
        print(f'decoupled search/check on (chunk_lines={chunk_lines})', flush=True)
    bias_pct = q_search.split_bias_pct()
    init_geo = q_search.init_e2_geo_enabled()
    if bias_pct != 50 or init_geo:
        print(f'biased splitting active (split_bias_pct={bias_pct}, init_e2_geo={int(init_geo)})',
              flush=True)
    filter_stop = multiprocessing.Event()
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as io, \
            concurrent.futures.ProcessPoolExecutor(
                max_workers=workers, initializer=_pool_init,
                initargs=(q_search.CKPT_DIR, filter_stop)) as ex:
        poll = Poll(ledger, s3q, live_caps, io)
        pool_ref['ex'] = ex
        while pending or active or in_flight or held_elsewhere:
            _reconcile()
            _ckpt_push_due()
            if not stop_requested:
                _retry_held()
            if _STOP['sig'] is not None:
                if not stop_requested:
                    stop_requested = True
                    filter_stop.set()
                    drain['in_flight'] = len(in_flight)
                    print(f"stop signal {_STOP['sig']}: taking no new work; draining "
                          f"{len(in_flight)} in-flight subtask(s) for up to "
                          f"{max(0.0, _STOP['deadline'] - time.time()):.0f}s", flush=True)
                if in_flight and time.time() >= _STOP['deadline']:
                    print(f'drain deadline reached: abandoning {len(in_flight)} in-flight '
                          'subtask(s); they stay queued in their checkpoints', flush=True)
                    drain['end'] = now = time.time()
                    drain['abandoned'] = len(in_flight)
                    drain['busy_core_sec'] += len(in_flight) * (now - _STOP['at'])
                    drain['lost_core_sec'] = sum(now - submit_info[f][0] for f in in_flight)
                    _kill_pool_children()
                    ex.shutdown(wait=False, cancel_futures=True)
                    in_flight.clear()
                    abandoned = True
                    break
                # Repeated: one may have started just now, or not be listening yet.
                if in_flight and time.time() - paused_at >= PAUSE_EVERY_SEC:
                    _pause_enum_q()
                    paused_at = time.time()
            if not stop_requested and not _STOP['sig']:
                _refill_active(max_add=1 if lazy_claim else None)
                while len(in_flight) < workers and not stop_requested and not _STOP['sig']:
                    _reconcile()
                    picked = _pick_next_spec()
                    if picked is None:
                        if lazy_claim and _refill_active(max_add=1):
                            continue
                        break
                    k, kind, payload = picked
                    case, t, delta, L = k
                    st = states[k]
                    if kind == 'finish':
                        _finish_task(k, st)
                        _refill_active(max_add=1 if lazy_claim else None)
                        continue
                    if kind == 'qcache':
                        in_flight_specs[k].add('__qcache__')
                        fut_new = ex.submit(
                            process_one_subtask, case, t, delta, L,
                            args.sub_timeout, trace_k
                        )
                        in_flight[fut_new] = (k, 'qcache', '__qcache__')
                        submit_info[fut_new] = (time.time(), args.sub_timeout, 0)
                        submit_since_start[fut_new] = round(time.perf_counter() - t_proc_start, 4)
                    elif kind == 'check':
                        ch, chk_key = payload
                        in_flight_specs[k].add(chk_key)
                        fut_new = ex.submit(
                            run_check_chunk_isolated, case, t, delta, L,
                            ch['tag'], ch['start'], ch['end'], trace_k
                        )
                        in_flight[fut_new] = (k, 'check', chk_key)
                        check_chunks_map[fut_new] = ch
                        submit_info[fut_new] = (time.time(), 0, 0)
                        submit_since_start[fut_new] = round(time.perf_counter() - t_proc_start, 4)
                    else:
                        sp, sp_key = payload
                        eff_timeout = args.sub_timeout * (2 ** min(st.get('atomic_round', 0), 4))
                        in_flight_specs[k].add(sp_key)
                        fn = run_enum_only if decouple_check else run_spec_isolated
                        fut_new = ex.submit(
                            fn, case, t, delta, L, sp,
                            eff_timeout, trace_k
                        )
                        in_flight[fut_new] = (k, 'enum' if decouple_check else 'spec', sp_key)
                        submit_info[fut_new] = (time.time(), eff_timeout,
                                                st.get('atomic_round', 0))
                        submit_since_start[fut_new] = round(time.perf_counter() - t_proc_start, 4)
            if share_sec and not stop_requested and in_flight \
                    and time.time() - share_at >= min(1.0, share_sec):
                idle_now = max(0, workers - len(in_flight))
                open_queued = sum(
                    max(0, len(states[k]['queue']) - sum(
                        1 for s in in_flight_specs[k] if not s.startswith('__chk__')))
                    + max(0, len(states[k].get('pending_checks') or ()) - sum(
                        1 for s in in_flight_specs[k] if s.startswith('__chk__')))
                    for k in active if k in states)
                want = share_request_count(workers, len(in_flight), open_queued, low_water)
                if want > 0:
                    share_at = time.time()
                    n = _share_long_pieces(want, share_sec, share_asked)
                    if n:
                        pieces_shared += n
                        extra_ev = ({'low_water': low_water, 'open_queued': open_queued}
                                    if low_water > 0 else {})
                        shadow.emit('pieces_shared', asked=n, idle=idle_now,
                                    total=pieces_shared, **extra_ev)
            if not in_flight:
                # B0 cells whose A1 twin is leased elsewhere cannot start either,
                # so they count as held, not as work this node could do.
                blocked = held_elsewhere and not active and all(map(_b0_waits, pending))
                if pending and not blocked and not stop_requested:
                    continue
                if blocked and not stop_requested:
                    # Every remaining cell is leased elsewhere. Wait for one to
                    # be released or for its lease to lapse (a crashed holder's
                    # lease expires within lease_ttl) rather than call it done.
                    if held['idle_since'] is None:
                        held['idle_since'] = time.time()
                        _report('held_elsewhere_wait',
                                cells=[label(k) for k in sorted(held_elsewhere)],
                                waiting_on_a1=[label(k) for k in pending],
                                wait_sec=held_wait_sec)
                    if time.time() - held['idle_since'] < held_wait_sec:
                        _sleep_unless_stopped(held_poll_sec)
                        _retry_held(force=True)
                        continue
                break
            write_progress(f'stage2_parallel_{len(in_flight)}',
                           time.time() - t0, tasks_done, 0,
                           total_candidates,
                           f'workers={workers} in_flight={[v[0] for v in in_flight.values()]}\n')
            done_futs, _ = concurrent.futures.wait(
                in_flight.keys(), timeout=PAUSE_EVERY_SEC if stop_requested else 2,
                return_when=concurrent.futures.FIRST_COMPLETED
            )
            _reconcile()
            for fut in done_futs:
                _reconcile()
                key, kind, sp_key = in_flight.pop(fut)
                chk_obj = check_chunks_map.pop(fut, None)
                sub_ts, sub_timeout_eff, sub_round = submit_info.pop(fut, (None, None, None))
                sub_since_start = submit_since_start.pop(fut, None)
                if _STOP['at'] is not None and stop_requested:
                    drain['end'] = time.time()
                    drain['busy_core_sec'] += max(0.0, drain['end'] - _STOP['at'])
                if key in in_flight_specs:
                    in_flight_specs[key].discard(sp_key)
                if key in draining:
                    shadow.emit('subtask_discarded', **_task_fields(key), reason=draining[key])
                    if not in_flight_specs.get(key):
                        _retire(key)
                    continue
                if key in quarantined:
                    if not in_flight_specs.get(key):
                        states.pop(key, None)
                        in_flight_specs.pop(key, None)
                        if s3q and s3q.owns(label(key)):
                            _upload_in_turn(key, None, release=True)
                    continue
                try:
                    fault_hooks.maybe_fail(key, fault_cell)
                    res = fut.result()
                except Exception as e:
                    task_errors[key] = task_errors.get(key, 0) + 1
                    print(key, f'ERROR {task_errors[key]}/3 (subtask left queued):',
                          repr(e), flush=True)
                    shadow.emit('subtask_attempt', **_task_fields(key), kind=kind,
                                status='exception', error=repr(e)[:500],
                                attempt_wall_sec=(round(time.time() - sub_ts, 6)
                                                  if sub_ts else None))
                    if task_errors[key] >= 3:
                        _quarantine_task(key, f'3 errors in a row: {e!r}')
                    continue
                if kind in ('spec', 'enum') and isinstance(res, dict) and \
                        res.get('status') == 'error':
                    task_errors[key] = task_errors.get(key, 0) + 1
                    print(key, f'ENUM_ERROR {task_errors[key]}/3:',
                          res.get('error'), flush=True)
                    if task_errors[key] >= 3:
                        _quarantine_task(key, f"3 errors in a row: {res.get('error')}")
                        continue
                else:
                    task_errors[key] = 0
                t_done = time.time()
                if kind == 'qcache':
                    status, st = res
                    states[key] = st
                    shadow.emit('subtask_attempt', **_task_fields(key), kind='qcache',
                                status=status, Q_count=st.get('Q_count', 0),
                                survivors=st.get('surv_count'), stats=st.get('stats'),
                                attempt_wall_sec=(round(t_done - sub_ts, 6)
                                                  if sub_ts else None),
                                eff_timeout=sub_timeout_eff)
                elif kind == 'check':
                    st = states[key]
                    c_apply = time.perf_counter()
                    status, st = apply_check_chunk_outcome(st, chk_obj, res, trace_k=trace_k)
                    ckpt_sec = time.perf_counter() - c_apply
                    states[key] = st
                    ph = dict(res.get('phases') or {})
                    ph.pop('t_end', None)
                    if status != 'paused':
                        check_chunks_done += 1
                        check_chunk_sec += ph.get('filter_sec', 0.0)
                    shadow.emit(
                        'check_chunk_done', **_task_fields(key),
                        tag=chk_obj['tag'], start=chk_obj['start'], end=chk_obj['end'],
                        status=status, Q_count=res.get('Q_count', 0),
                        survivors=len(res.get('survivors') or []),
                        stats=res.get('stats'),
                        filter_sec=round(ph.get('filter_sec', 0.0), 6),
                        checkpoint_sec=round(ckpt_sec, 6),
                        attempt_wall_sec=(round(t_done - sub_ts, 6) if sub_ts else None))
                elif kind == 'enum':
                    st = states[key]
                    watch_split = shadow.f is not None and res.get('status') == 'resumed'
                    if watch_split:
                        try:
                            len_before = len(st['queue'])
                            parent_queued = res.get('spec') in st['queue']
                        except Exception:
                            watch_split = False
                    chunks_before = len(st.get('pending_checks') or ())
                    c_apply = time.perf_counter()
                    status, st = apply_enum_outcome(st, res, trace_k=trace_k,
                                                    chunk_lines=chunk_lines,
                                                    fanout=fanout_n)
                    ckpt_sec = time.perf_counter() - c_apply
                    states[key] = st
                    if res.get('fanout_splits'):
                        plain_fanout_splits += res['fanout_splits']
                        plain_fanout_partials += 1
                        shadow.emit('plain_fanout', **_task_fields(key),
                                    splits=res['fanout_splits'],
                                    total=plain_fanout_splits)
                    new_chunks_n = len(st.get('pending_checks') or ()) - chunks_before
                    if new_chunks_n > 0:
                        shadow.emit('check_chunks_queued', **_task_fields(key),
                                    tag=res.get('tag'), chunks=new_chunks_n,
                                    Q_count=res.get('Q_count', 0))
                    if status == 'resumed':
                        early_children_published += 1
                    if watch_split and status == 'resumed':
                        try:
                            kids = queue_front_children(st['queue'], len_before,
                                                        parent_queued)
                            shadow.emit(
                                'split_at_cursor', **_task_fields(key),
                                **split_at_cursor_fields(
                                    sp_key, res.get('resume_cursor'), kids,
                                    q_search._split_depth(st['t'])))
                        except Exception as e:
                            print('shadow ledger: split_at_cursor skipped:', repr(e),
                                  flush=True)
                    if shadow.f is not None:
                        ph = dict(res.get('phases') or {})
                        t_end = ph.pop('t_end', None)
                        shadow.emit(
                            'subtask_attempt', **_task_fields(key), kind='spec',
                            spec_hash=hashlib.sha256(sp_key.encode()).hexdigest()[:16],
                            **q_search.spec_prefix_fields(sp_key),
                            status=status, outcome=res.get('status'),
                            nodes=res.get('nodes', 0), Q_count=res.get('Q_count', 0),
                            survivors=0, elapsed=res.get('elapsed'),
                            phases={k2: round(v2, 6) for k2, v2 in ph.items()},
                            checkpoint_sec=round(ckpt_sec, 6),
                            result_lag_sec=(round(t_done - t_end, 6) if t_end else None),
                            attempt_wall_sec=(round(t_done - sub_ts, 6) if sub_ts else None),
                            submit_since_start_sec=sub_since_start,
                            eff_timeout=sub_timeout_eff, atomic_round=sub_round,
                            decoupled_chunks=new_chunks_n,
                            **({'cube_pair': res['cube_pair']}
                               if res.get('cube_pair') else {}),
                            **({'research_counters': res['research_counters']}
                               if res.get('research_counters') else {}),
                            **({'enum_reused': res['enum_reused']}
                               if res.get('enum_reused') else {}))
                else:
                    st = states[key]
                    # Only a resumed attempt fans out, and only then is the
                    # queue looked at (a copy of its length and one membership test).
                    watch_split = shadow.f is not None and res.get('status') == 'resumed'
                    if watch_split:
                        try:
                            len_before = len(st['queue'])
                            parent_queued = res.get('spec') in st['queue']
                        except Exception:
                            watch_split = False
                    c_apply = time.perf_counter()
                    status, st = apply_spec_outcome(st, res, trace_k=trace_k,
                                                    fanout=fanout_n)
                    ckpt_sec = time.perf_counter() - c_apply
                    states[key] = st
                    if res.get('fanout_splits'):
                        plain_fanout_splits += res['fanout_splits']
                        plain_fanout_partials += 1
                        shadow.emit('plain_fanout', **_task_fields(key),
                                    splits=res['fanout_splits'],
                                    total=plain_fanout_splits)
                    if watch_split and status == 'resumed':
                        # The stopped spec's remainder was fanned out into new
                        # specs (q_search._continue_specs), put at the front of
                        # the queue.  Take them by position: a child can equal
                        # its parent (a stop before any progress), so comparing
                        # keys would lose it.  Measurement only, so a failure
                        # here must never stop the worker.
                        try:
                            kids = queue_front_children(st['queue'], len_before,
                                                        parent_queued)
                            shadow.emit(
                                'split_at_cursor', **_task_fields(key),
                                **split_at_cursor_fields(
                                    sp_key, res.get('resume_cursor'), kids,
                                    q_search._split_depth(st['t'])))
                        except Exception as e:
                            print('shadow ledger: split_at_cursor skipped:', repr(e),
                                  flush=True)
                    if shadow.f is not None:
                        ph = dict(res.get('phases') or {})
                        t_end = ph.pop('t_end', None)
                        shadow.emit(
                            'subtask_attempt', **_task_fields(key), kind='spec',
                            spec_hash=hashlib.sha256(sp_key.encode()).hexdigest()[:16],
                            **q_search.spec_prefix_fields(sp_key),
                            status=status, outcome=res.get('status'),
                            nodes=res.get('nodes', 0), Q_count=res.get('Q_count', 0),
                            survivors=len(res.get('survivors') or []),
                            stats=res.get('stats'), elapsed=res.get('elapsed'),
                            phases={k2: round(v2, 6) for k2, v2 in ph.items()},
                            checkpoint_sec=round(ckpt_sec, 6),
                            result_lag_sec=(round(t_done - t_end, 6) if t_end else None),
                            attempt_wall_sec=(round(t_done - sub_ts, 6) if sub_ts else None),
                            submit_since_start_sec=sub_since_start,
                            eff_timeout=sub_timeout_eff, atomic_round=sub_round,
                            **({'cube_pair': res['cube_pair']}
                               if res.get('cube_pair') else {}),
                            **({'research_counters': res['research_counters']}
                               if res.get('research_counters') else {}),
                            # Continued work: search reused from a stopped run,
                            # survivor check resumed at this line.
                            **{k2: res[k2] for k2 in ('enum_reused', 'filter_from')
                               if res.get(k2)})
                subtasks_run += 1
                if _STOP['at'] is not None and stop_requested:
                    drain['paused' if status in ('resumed', 'paused') else 'finished'] += 1
                print(key, status,
                      f"queue={len(st['queue'])} "
                      f"subtasks_done={st['subtasks_done']} "
                      f"splits={st['splits']} Q={st['Q_count']} "
                      f"surv={st.get('surv_count', len(st['survivors']))}", flush=True)
                if st['complete'] and not in_flight_specs.get(key):
                    _finish_task(key, st)
                if args.max_subtasks and subtasks_run >= args.max_subtasks:
                    stop_requested = True
            if stop_requested and not in_flight:
                if _STOP['sig'] is not None:
                    print('drained cleanly; state checkpointed, rerun to resume', flush=True)
                    _stopped_exit('signal')
                write_progress('pipeline_paused_max_subtasks',
                               time.time() - t0, tasks_done, 0,
                               total_candidates,
                               f'subtasks_run={subtasks_run} '
                               f'active={active}\n')
                print('paused after', subtasks_run, 'subtasks; '
                      'state checkpointed, rerun to resume', flush=True)
                shadow.emit('run_end', reason='max_subtasks', subtasks_run=subtasks_run,
                            tasks_done=tasks_done, wall_sec=round(time.time() - t0, 3))
                shadow.close()
                _release_leases()
                return
    if _STOP['sig'] is not None and (abandoned or pending or active or held_elsewhere):
        # Signal arrived with nothing in flight (or the drain was cut short).
        print('stopped by signal with work remaining; state checkpointed, '
              'rerun to resume', flush=True)
        _stopped_exit('signal_abandoned' if abandoned else 'signal')
    if held_elsewhere:
        # Not finished: other nodes still hold cells. Exit distinctly so the node
        # never writes job_done for a job that is still running elsewhere.
        cells = [label(k) for k in sorted(held_elsewhere.union(pending))]
        print(f'idle {held_wait_sec:.0f}s: remaining cells are leased by other nodes '
              f'{cells}; job NOT finished', flush=True)
        write_progress('pipeline_idle_held_elsewhere', time.time() - t0, tasks_done, 0,
                       total_candidates, f'held_elsewhere={cells}\n')
        shadow.emit('run_end', reason='held_elsewhere', cells=cells,
                    subtasks_run=subtasks_run, tasks_done=tasks_done,
                    wall_sec=round(time.time() - t0, 3))
        shadow.close()
        _release_leases()
        raise SystemExit(EXIT_HELD_ELSEWHERE)
    dropped = sorted(k for k in quarantined if k not in done)
    if dropped:
        # A quarantined cell has no result and no done marker, so the ledger stays right, but
        # exiting 0 here would make the node mark the whole job done.
        cells = [label(k) for k in dropped]
        print(f'{len(cells)} cell(s) set aside after errors {cells}; job NOT finished', flush=True)
        write_progress('pipeline_quarantined', time.time() - t0, tasks_done, 0,
                       total_candidates, f'quarantined={cells}\n')
        shadow.emit('run_end', reason='quarantined', cells=cells,
                    subtasks_run=subtasks_run, tasks_done=tasks_done,
                    wall_sec=round(time.time() - t0, 3))
        shadow.close()
        _release_leases()
        raise SystemExit(EXIT_QUARANTINED)
    never = fault_hooks.unfired(fault_cell, fault_thread)
    if never:
        for line in never:
            print(line, flush=True)
        shadow.emit('run_end', reason='fault_not_fired', subtasks_run=subtasks_run, tasks_done=tasks_done,
                    wall_sec=round(time.time() - t0, 3))
        shadow.close()
        _release_leases()
        raise SystemExit(fault_hooks.EXIT_BAD_SETTING)
    write_progress('pipeline_done', time.time() - t0, tasks_done, 0,
                   total_candidates, '')
    shadow.emit('run_end', reason='done', subtasks_run=subtasks_run,
                pieces_shared=pieces_shared,
                **({'plain_fanout_splits': plain_fanout_splits,
                    'plain_fanout_partials': plain_fanout_partials}
                   if fanout_n else {}),
                **({'decouple_check': True,
                    'check_chunks_done': check_chunks_done,
                    'check_chunk_sec': round(check_chunk_sec, 3),
                    'early_children_published': early_children_published}
                   if decouple_check else {}),
                **({'split_bias_pct': bias_pct} if bias_pct != 50 else {}),
                **({'init_e2_geo': True} if init_geo else {}),
                tasks_done=tasks_done, wall_sec=round(time.time() - t0, 3))
    shadow.close()

if __name__ == '__main__':
    main()
