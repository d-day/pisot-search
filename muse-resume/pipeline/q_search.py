#!/usr/bin/env python3
"""Stage-2 L>=2 pilot: enumerate Q(y), reconstruct A, AM-GM filter.

Fast pre-filter (sound): whole-polynomial AM-GM bound.
For irreducible factors g_i of A (excluding z+1 when delta=1, handled
exactly), factored AM-GM terms T_i=e_i*x_i^(1/e_i) with
x_i=Lg_i^-d/prod_{g_i}|D'| satisfy prod x_i = L^-d/P_rest, so weighted
AM-GM gives sum T_i >= E*(L^-d/P_rest)^(1/E), E=2t.  P_rest =
prod over pair roots |D'| is exact via disc(Q), Q(0), Q(4):
  prod_j Q'(y_j)^2 = L^(4-2t) disc(Q)^2
  delta0: P = disc^2*|Q0|*|Q4| / L^(2t-2)      (case B)
  delta1: P = disc^2*Q0^2*|Q4| / L^(2t-1)      (case B)
  case A: extra |z-1| per pair multiplies P by |Q4|/L, plus r1=1/|A(1)|.
  delta1: z=-1 factor term 1/|Q0| (B) or 1/(2|Q0|) (A).
Reject only if float bound (from exact integers) exceeds F0 by rel.
margin 1e-9, or exact rational comparison in the margin zone.
Otherwise fall through to exact sympy factored filter (incl. Phi_3
integrality).  Pre-filter therefore never rejects a true survivor
up to the stated margin, which is >> float log/exp error (~1e-12).
"""
import hashlib, json, math, os, re, shutil, subprocess, sys, tempfile, threading, time
from fractions import Fraction
from math import comb, exp, gcd, log
import mpmath as mp
from sympy import Poly, symbols, ZZ
import evidence
import qcache_reuse
import walk_selection

z, y = symbols('z y')
BASE = os.path.dirname(os.path.abspath(__file__))
ENUM_Q = os.path.join(BASE, 'enum_q')
CKPT_DIR = os.path.join(BASE, 'q_search_checkpoint')
ENUM_Q_VERSION = 8
# v8: the last-look exact re-check (ENUM_Q_LASTLOOK_EXACT, recorded as ENUM_Q_LF_EXACT) is on by default:
# a leaf rejected by the floating-point factored test is kept unless integer arithmetic confirms it.
# Rows from earlier versions gain no credit for it. PROOF-PATH go and ASTRA sign-off: see the PR.
# v7: the A1B0 cube-pair cut also runs on CPUs whose compiler reports __FLT_EVAL_METHOD__ 16
# (AVX512-FP16 with -march=native); until v6 it was silently off there. Same answers, other tree.
# Defaults built into enum_q.c at ENUM_Q_VERSION = 8.
# Passing a non-default value (for example ENUM_Q_CUBE_PAIR_A=0, ENUM_Q_LAT_U=3,
# ENUM_Q_A1B0_ALIVE=0, ENUM_Q_CUBE_PAIR=0/1, or ENUM_Q_TP_FAST=0) changes the search tree,
# so worker.py refuses proof work with one set and ckpt_sync keeps those checkpoints separate.
# ENUM_Q_CUBE_PAIR_PROBE=1 (default off) only counts and leaves the tree as it is; it is
# listed here so that proof work refuses it too and its cp_probe_* counters are kept.
# ENUM_Q_CUBE_PAIR_PROBE_A=1 (default off) is the same for the A1B0 and A0 trees (cpa_*
# counters); enum_q.c activates it only on exact raw "1", unlike ENUM_Q_A1B0_ALIVE below.
# ENUM_Q_CUBE_PAIR_A=1 (default on since v5, PROOF-PATH approved 2026-12-29; v7 also on AVX512-FP16 CPUs) is the real
# cube-pair cut in the A1B0 tree (cpc_* counters, gate in enum_q.c cpc_allow: 18 (t, L) pairs).
# Any nonempty raw value other than exact "1" (including "0" rollback or whitespace) is
# refused on proof work and isolated in checkpoints.
# ENUM_Q_A1B0_ALIVE=1 (default on since v3) narrows MODE_A1B0 subtrees once A1 or B0 is
# proved dead; enum_q.c disables it only on exact raw "0" (rollback).
# ENUM_Q_LAT_U=4 (default on in v4) runs the integer-lattice tail at up to four unknown
# coefficients; any nonempty raw value other than exact "4" (including "3" rollback or
# whitespace-padded values) is refused for proof work and isolated in checkpoints.
# ENUM_Q_TZ_EXACT=1 (default off; docs/reviews/elbowroom_A6_tz_exact_design.md) makes a Toeplitz rejection
# wait for an exact integer certificate and keeps the node without one (tz_exact_* counters);
# enum_q.c activates it only on exact raw "1".
# ENUM_Q_LF_EXACT=1 (default on since v8, codename switch ENUM_Q_LASTLOOK_EXACT) makes the leaf factored
# rejection (A.15) a proposal that integer arithmetic must confirm; unconfirmed leaves are kept
# (lf_exact_* counters, design in docs/reviews/last-look_A15_lf_exact_design.md). Unset, empty or exact "1"
# means on; any other nonempty raw value (including "0" rollback) is refused on proof work and isolated in
# checkpoints, like ENUM_Q_CUBE_PAIR_A. The pipeline records it under the old name (see ENUM_Q_RENAMED).
# ENUM_Q_A14_EXACT=1 (default off; docs/reviews/A14_exact_guards_design.md) makes the double-precision
# guards of the derivative chain (the root-bracket guards and the cuts that document lists as sites) only
# propose an exclusion: it stands when integers prove it, and the candidate is kept when they refuse it
# or cannot decide. Three exceptions, all counted, where the double decision stands without a proof:
# outside the certificate's size limits, below a parent the certificate could not decide (a14x_*_unc),
# and in fixed-factor mode (a14x_mode_unc). A run is covered only when each of those counters is zero
# in every piece. One exclusion is not a proposal of the double code: a node whose ancestor is proved
# to have no full set of roots is pruned (a14x_node_prune). Other cuts (energy, lattice, Toeplitz,
# cube-pair, moment, leaf) are not covered. The bounds the split below puts on E_1..E_K are checked in integers too
# (a14x_split lines). enum_q.c turns it on for exact raw "1" only. It can keep candidates the default
# drops, so the tree differs and proof work refuses it until it is reviewed.
RESEARCH_ENV = ('ENUM_Q_A1B0_ALIVE', 'ENUM_Q_CUBE_PAIR', 'ENUM_Q_CUBE_PAIR_PROBE',
                'ENUM_Q_CUBE_PAIR_PROBE_A', 'ENUM_Q_CUBE_PAIR_A', 'ENUM_Q_TP_FAST', 'ENUM_Q_LAT_U',
                'ENUM_Q_TZ_EXACT', 'ENUM_Q_LF_EXACT', 'ENUM_Q_A14_EXACT')
RESEARCH_DEFAULTS = {'ENUM_Q_A1B0_ALIVE': '1', 'ENUM_Q_CUBE_PAIR': '2', 'ENUM_Q_TP_FAST': '1',
                     'ENUM_Q_LAT_U': '4', 'ENUM_Q_CUBE_PAIR_A': '1', 'ENUM_Q_LF_EXACT': '1'}
RESEARCH_EXACT_ACTIVE = {'ENUM_Q_A1B0_ALIVE': '0', 'ENUM_Q_CUBE_PAIR_PROBE_A': '1', 'ENUM_Q_TZ_EXACT': '1',
                         'ENUM_Q_A14_EXACT': '1'}
RESEARCH_STRICT_DEFAULT = ('ENUM_Q_LAT_U', 'ENUM_Q_CUBE_PAIR_A', 'ENUM_Q_LF_EXACT')


# Codename switch names (docs/CODENAMES.md): new name -> old name. enum_q.c reads the new name first and
# the old one when the new is unset. The pipeline records and checks switches under their old names, so
# saved research identities and proof-work refusals are unchanged; canonical_switch_env folds a new name
# into its old one (the new value wins) before any check.
ENUM_Q_RENAMED = {'ENUM_Q_ELBOWROOM': 'ENUM_Q_VB', 'ENUM_Q_ELBOWROOM_TAIL': 'ENUM_Q_TAIL',
                  'ENUM_Q_ELBOWROOM_TAIL_MIN_W': 'ENUM_Q_TP_MIN_W',
                  'ENUM_Q_ELBOWROOM_TOEP_GATE': 'ENUM_Q_TOEP_GATE', 'ENUM_Q_ELBOWROOM_LAT': 'ENUM_Q_LAT',
                  'ENUM_Q_ELBOWROOM_LAT_U': 'ENUM_Q_LAT_U', 'ENUM_Q_ELBOWROOM_LAT_QUAD': 'ENUM_Q_LAT_QUAD',
                  'ENUM_Q_ELBOWROOM_LAT_SLACK': 'ENUM_Q_LAT_SLACK',
                  'ENUM_Q_ELBOWROOM_LAT_BUDGET': 'ENUM_Q_LAT_BUDGET',
                  'ENUM_Q_ELBOWROOM_TAIL_FAST': 'ENUM_Q_TP_FAST',
                  'ENUM_Q_ELBOWROOM_TZ_EXACT': 'ENUM_Q_TZ_EXACT', 'ENUM_Q_WEIGHIN': 'ENUM_Q_ASTRA',
                  'ENUM_Q_WEIGHIN_BUDGET': 'ENUM_Q_ASTRA_BUDGET',
                  'ENUM_Q_WEIGHIN_MIN_N': 'ENUM_Q_ASTRA_MIN_N', 'ENUM_Q_WEIGHIN_RATIO': 'ENUM_Q_ASTRA_RATIO',
                  'ENUM_Q_BOOKENDS_EP_CUT': 'ENUM_Q_EP_CUT', 'ENUM_Q_BOOKENDS_DUAL': 'ENUM_Q_ENDPOINT_DUAL',
                  'ENUM_Q_TWINPAIR_ALIVE': 'ENUM_Q_A1B0_ALIVE',
                  'ENUM_Q_LASTLOOK_FACTORED': 'ENUM_Q_LEAF_FACTORED',
                  'ENUM_Q_LASTLOOK_EXACT': 'ENUM_Q_LF_EXACT'}


def canonical_switch_env(env=None):
    """A copy of env where each renamed switch set under its new name also appears under its old name."""
    env = os.environ if env is None else env
    out = dict(env)
    for new, old in ENUM_Q_RENAMED.items():
        if new in env:
            out[old] = env[new]
    return out


# ENUM_ENV: every ENUM_Q_* setting a proof worker hands to enum_q, as one short hash written into the
# origin of each cell row (row_origin.SEARCH_SWITCHES 'enum_env'; issue #942). enum_q.c reads about 35 of
# them; RESEARCH_ENV is refused in proof work, but the rest (ENUM_Q_WEIGHIN_RATIO, ENUM_Q_ELBOWROOM*,
# ENUM_Q_BOOKENDS_*, ...) were neither refused nor recorded. The hash is of the NODE-LEVEL environment
# (os.environ when the worker starts): the values q_search sets itself on a copy for each piece
# (ENUM_Q_MODE, ENUM_Q_TRACE, ENUM_Q_MAX_SEC, ENUM_Q_RESUME in _run_enum_q / _get_Q_lines) never
# reach it, so no piece makes a cell unique. A node-level ENUM_Q_MODE, ENUM_Q_MAX_SEC or ENUM_Q_RESUME
# IS hashed: _get_Q_lines passes them through to enum_q, where ENUM_Q_RESUME skips part of the tree and
# ENUM_Q_MAX_SEC stops it early with a cursor that path throws away.
#
# Left out of the hash, each read in enum_q.c:
#   ENUM_Q_HEARTBEAT_SEC            hb_sec/hb_on (getenv ~line 3998) are read only by heartbeat() (~3066),
#                                   which formats one line to stderr. q_search splits HEARTBEAT lines
#                                   off stderr before it parses it (_run_child).
#   ENUM_Q_CUBE_PAIR_TRACE          a file name: cp_trace_f (~324) is only ever fprintf'd to (~296-309) and
#   ENUM_Q_CUBE_PAIR_PROBE_A_TRACE  cpa_trace_f (~768, ~821-835) likewise; no pruning reads either. A
#                                   file that cannot be opened stops enum_q with exit 2, not a changed tree.
#   ENUM_Q_TRACE                    trace_k, a cell parameter: BOTH callers overwrite it (_get_Q_lines and
#                                   _run_enum_q set env['ENUM_Q_TRACE'] = str(trace_k) unconditionally), so a
#                                   node-level value never reaches enum_q. trace_k is a row field already.
# Everything else is in, including ENUM_Q_SAMPLE_PATHS/_SEED/ENUM_Q_SHADOW (the sampler changes what is
# enumerated) and ENUM_Q_F/_S/_QF (S-mode). CPC_TEST_* are read only by a build with -DCPC_TEST_HOOKS;
# cluster/enum_q_flags.py refuses that macro in every production build, so they are not ENUM_Q_* and not here.
ENUM_ENV_UNRECORDED = ('ENUM_Q_HEARTBEAT_SEC', 'ENUM_Q_CUBE_PAIR_TRACE',
                       'ENUM_Q_CUBE_PAIR_PROBE_A_TRACE', 'ENUM_Q_TRACE')
# An empty value is the same as an unset one, and is left out, for every setting but these: enum_q.c's
# ed_init reads ENUM_Q_ENDPOINT_DUAL (new name ENUM_Q_BOOKENDS_DUAL) with atoi, and atoi("") is 0, which
# turns the cut OFF, whereas unset means mode 2. So an empty value there is recorded as the value "".
ENUM_ENV_EMPTY_COUNTS = ('ENUM_Q_ENDPOINT_DUAL',)
ENUM_ENV_HASH_LEN = 12


def enum_env_items(env=None):
    """[(name, value), ...] sorted by name: the ENUM_Q_* settings enum_q would see in `env` (default
    os.environ) that can change which polynomials it keeps. A codename spelling is folded into the old
    name (canonical_switch_env, new value wins) and only the old name is listed, so the two spellings of
    one setting give one list. Unset and empty are the same (see ENUM_ENV_EMPTY_COUNTS), logging-only
    settings are left out (ENUM_ENV_UNRECORDED)."""
    env = canonical_switch_env(env)
    out = []
    for name in sorted(env):
        value = env[name]
        if not name.startswith('ENUM_Q_') or name in ENUM_Q_RENAMED or name in ENUM_ENV_UNRECORDED:
            continue
        if value == '' and name not in ENUM_ENV_EMPTY_COUNTS:
            continue
        out.append((name, value))
    return out


def enum_env_hash(env=None):
    """The first ENUM_ENV_HASH_LEN hex digits of SHA-256 over enum_env_items(env) as compact JSON.
    With no setting at all this is the constant ENUM_ENV_NONE."""
    blob = json.dumps(enum_env_items(env), separators=(',', ':'))
    return hashlib.sha256(blob.encode('utf-8')).hexdigest()[:ENUM_ENV_HASH_LEN]


# The hash of an environment with no recorded ENUM_Q_* setting: sha256('[]')[:12]. Every proof node at the
# enum_q defaults writes this value; analysis/test_enum_env.py pins it.
ENUM_ENV_NONE = '4f53cda18c2b'


def active_research_switches(env=None):
    """List of 'NAME=value' strings for every non-default research switch active in env."""
    env = os.environ if env is None else env
    env = canonical_switch_env(env)
    out = []
    for k in RESEARCH_ENV:
        if k in RESEARCH_EXACT_ACTIVE:
            raw = env.get(k, '')
            if raw == RESEARCH_EXACT_ACTIVE[k]:
                out.append(f'{k}={raw}')
        elif k in RESEARCH_STRICT_DEFAULT:
            raw = env.get(k, '')
            if raw != '' and raw != RESEARCH_DEFAULTS.get(k, ''):
                out.append(f'{k}={raw}')
        else:
            v = env.get(k, '').strip()
            if v and v != RESEARCH_DEFAULTS.get(k, '0'):
                out.append(f'{k}={v}')
    return out


def research_settings(env=None):
    """Non-default search switches that are set, as 'NAME=value,...' ('' when none)."""
    return ','.join(active_research_switches(env))


# Counters in enum_q's summary line that a research run wants kept. enum_q leaves some out
# (cube_pair_* when the cut never applied, cp_probe_* unless ENUM_Q_CUBE_PAIR_PROBE=1 applied,
# cpa_* unless ENUM_Q_CUBE_PAIR_PROBE_A=1 applied, cpc_* unless ENUM_Q_CUBE_PAIR_A=1 applied,
# ep_fast_* when both are 0) and prints all but cube_pair_*, cp_probe_*, cpa_* and cpc_* on
# ordinary runs too
# (ep_fast_* is not about ENUM_Q_TP_FAST), so what is printed does not say whether a research
# switch was on.
_RESEARCH_COUNTER_RE = re.compile(
    r'(?<!\S)(a1b0_(?:alive_mode|drop_(?:a1|b0)|nodes_(?:both|a1|b0)|par_b0_cuts)'
    r'|cube_pair_(?:mode|cuts|\d+)|cp_probe_(?:mode|m2|(?:hits|shadow)[0-2](?:_\d+)?)'
    r'|cpa_(?:mode|(?:kill|shadow|dead_(?:a1|b0)|hits_(?:a1|b0|a0)f[01])(?:_\d+)?)'
    r'|cpc_(?:mode|cuts(?:_\d+)?|cert_fail|ovf(?:_nodes)?|fp_unsupported)'
    r'|ep_fast_(?:accept|fallback)|tail_(?:nodes|prunes)|ep_prunes'
    r'|lat_(?:prunes|quad)|leaf_cert_(?:calls|none|overturned)'
    r'|tz_exact(?:_(?:calls|confirm|keep|nonneg|guard|mismatch))?'
    r'|lf_exact(?:_(?:proposed|confirmed|refused|undecided|guard|table_diff|div))?'
    r'|a14x(?:_[a-z0-9_]+)?)=(\d+)(?!\S)')


def parse_research_counters(stderr):
    """{name: int} of every research counter printed in an enum_q stderr ({} when none)."""
    return {k: int(v) for k, v in _RESEARCH_COUNTER_RE.findall(stderr or '')}


def research_counter_fields(stderr, env=None):
    """The optional counter fields of a finished piece's outcome (measurement only, like 'phases').

    `cube_pair` {'mode', 'cuts'}: when enum_q printed them.
    `research_counters` {name: int}: all counters while a research switch is on
    (research_settings). Otherwise only the cube-pair cut's fault counters that are above zero
    (CUBE_PAIR_FAULT_COUNTERS), which the default (proof) configuration must keep too; a clean
    ordinary run's outcome and row stay as they were. A fault also prints a CUBE_PAIR_FAULT line
    to stderr (cube_pair_cut_faults explains what a fault means), then enum_q's own
    CPC_FP_UNSUPPORTED line when it printed one: enum_q's stderr is captured, so without this
    the compiler and formats would never reach the node's log."""
    c = parse_research_counters(stderr)
    out = {}
    if 'cube_pair_mode' in c and 'cube_pair_cuts' in c:
        out['cube_pair'] = {'mode': c['cube_pair_mode'], 'cuts': c['cube_pair_cuts']}
    if c and research_settings(env):
        out['research_counters'] = c
    else:
        kept = {k: c[k] for k in CUBE_PAIR_FAULT_COUNTERS if c.get(k, 0) > 0}
        if kept:
            out['research_counters'] = kept
    if cube_pair_cut_faults(c):
        print('CUBE_PAIR_FAULT' + cube_pair_fault_text(c) + ': the A1B0 cube-pair cut switched itself '
              'off in some slice; the answers are kept, but the run is not a clean comparison '
              '(analysis/cube-pair/ERROR_BUDGET_A.md)', file=sys.stderr, flush=True)
        for line in (stderr or '').splitlines():
            if line.startswith(FP_UNSUPPORTED_PREFIX):
                print(line, file=sys.stderr, flush=True)
    return out


# Counters of the A1B0 cube-pair cut (ENUM_Q_CUBE_PAIR_A) that mean it switched itself off in some
# slice: a failed start-up certification (cpc_cert_fail) or an overflow in the checked moments
# (cpc_ovf, and cpc_ovf_nodes, the nodes where one was found; any of them above zero is a
# fault, so a row with cpc_ovf_nodes alone cannot pass as clean). cpc_fp_unsupported counts the
# cpc_cert_fail slices where the build itself was the reason (CPC_FP_OK is 0 in enum_q.c). The answers stay right, but node counts then differ from a run where the cut stayed
# on, and a resumed piece starts a new slice in which the cut can be on again. A parity check or
# a proof review must treat either as a failure to investigate (analysis/cube-pair/ERROR_BUDGET_A.md).
# What a fault does: the result is correct and is kept (throwing it away would only re-run a
# correct search). The fault is recorded instead, in every configuration: the outcome's and the
# row's research_counters keep the counters, the row's stderr gets a CUBE_PAIR_FAULT note, a
# CUBE_PAIR_FAULT line goes to the log, and analysis/check_test_run.fault_problem (used by the
# answer check of test runs, the test-run report and cluster/ops/evaluate.py, apart from the
# answer comparison) reports a problem, so such a run never passes as a clean parity or
# proof-comparison run.
CUBE_PAIR_CUT_FAULTS = ('cpc_cert_fail', 'cpc_ovf', 'cpc_ovf_nodes', 'cpc_fp_unsupported')
# Kept even without a research switch: all of the fault counters.
CUBE_PAIR_FAULT_COUNTERS = CUBE_PAIR_CUT_FAULTS
# Start of the line enum_q prints once per process when cpc_fp_unsupported begins to count.
FP_UNSUPPORTED_PREFIX = 'CPC_FP_UNSUPPORTED '


def cube_pair_cut_faults(counters):
    """{name: count} of the cube-pair cut's fault counters above zero ({} when there are none)."""
    return {k: counters[k] for k in CUBE_PAIR_CUT_FAULTS if (counters or {}).get(k, 0) > 0}


def cube_pair_fault_text(counters):
    """' name=n ...' of the fault counters above zero ('' when there are none)."""
    c = counters or {}
    if not cube_pair_cut_faults(c):
        return ''
    return ''.join(f' {k}={c[k]}' for k in CUBE_PAIR_FAULT_COUNTERS if c.get(k, 0) > 0)


# Counters that are a setting, not a count: the cell keeps their largest value, not a sum.
# The same names as cluster/piece_store.py COUNTER_MAX_KEYS (a test keeps them equal).
RESEARCH_MAX_COUNTERS = ('a1b0_alive_mode', 'cube_pair_mode', 'cp_probe_mode', 'cp_probe_m2',
                         'cpa_mode', 'cpc_mode', 'tz_exact', 'lf_exact', 'a14x')


def merge_research_counters(state, counters, env=None):
    """Add one searched attempt's research counters to a cell's split state (the classic worker).

    The piece queue keeps them per piece; this is the same for a worker that runs a cell from
    its own split state. Call it before the attempt's nodes are added to `nodes_total`.
    It touches the state only while a research switch is on or the attempt brought counters
    (an ordinary run brings only cube-pair fault counters, and only above zero), so an ordinary
    clean run's state,
    checkpoint and row stay as they were. Once it has begun, every later attempt counts as
    searched, clean or not, so pieces_searched stays right. The first time it does, it records how many nodes
    the cell had already searched without counts (a run resumed from older progress)."""
    if not counters and not research_settings(env) and 'research_counters' not in state:
        return              # once counting has begun (a fault, say), every later attempt is counted as searched
    if 'research_counters' not in state:
        state['research_counters'] = {}
        state['research_pieces_counted'] = 0
        state['research_pieces_searched'] = 0
        state['research_uncounted_nodes'] = state.get('nodes_total', 0)
    tot = state['research_counters']
    for k, v in (counters or {}).items():
        tot[k] = max(tot.get(k, 0), v) if k in RESEARCH_MAX_COUNTERS else tot.get(k, 0) + v
    state['research_pieces_searched'] += 1
    if counters:
        state['research_pieces_counted'] += 1


def research_row_fields(state):
    """The cell row's research fields from its split state ({} when nothing was counted).

    `research_counters`: the sums, with `pieces_counted` and `pieces_searched` as in a
    piece-queue row; `research_uncounted_nodes`: nodes searched before counting began (only
    when there were any, so the sums then fall short of the cell)."""
    tot = state.get('research_counters')
    if not tot:
        return {}
    names = sorted(tot, key=lambda k: [int(p) if p.isdigit() else p for p in re.split(r'(\d+)', k)])
    out = {'research_counters': {**{k: tot[k] for k in names},
                                 'pieces_counted': state.get('research_pieces_counted', 0),
                                 'pieces_searched': state.get('research_pieces_searched', 0)}}
    if state.get('research_uncounted_nodes'):
        out['research_uncounted_nodes'] = state['research_uncounted_nodes']
    return out

# Node budget for the inline Stage-1 check of each AM-GM survivor. Survivors
# that exceed it are stored BUDGET_EXCEEDED (undecided) and settled later by
# recertify.py. 2026-12-22 data (docs/SURVIVOR_BUDGETS.md): 50k left ~0.24% of
# survivors undecided, and 97% of those settled under 1M nodes in ~6-13 s.
INLINE_LLL_NODES = int(os.environ.get('PISOT_INLINE_LLL_NODES', '1000000'))

def ceiling(case, t, delta, L, trace_k=2):
    if case == 'A':
        return Fraction(4 * t + 2 * delta - 2 * (trace_k + 1) - L, 2)
    return Fraction(4 * t + 2 * delta - 2 * trace_k - L, 2)

def degree_d(case, t, delta):
    return 2 * t + delta + (3 if case == 'A' else 2)

def reconstruct_A_coeffs(Qcoeffs_desc, delta):
    """A coeffs ascending, exact integer convolution.
    A0 = z^t Q((z+1)^2/z) = sum_i Qc[i] z^i (z+1)^(2(t-i))."""
    t = len(Qcoeffs_desc) - 1
    A = [0] * (2 * t + 1)
    for i, c in enumerate(Qcoeffs_desc):
        if c == 0:
            continue
        k = t - i
        for j in range(2 * k + 1):
            A[i + j] += c * comb(2 * k, j)
    if delta:
        B = [0] * (len(A) + 1)
        for i, c in enumerate(A):
            B[i] += c
            B[i + 1] += c
        A = B
    return A

def reconstruct_A(Qcoeffs_desc, delta):
    coeffs_asc = reconstruct_A_coeffs(Qcoeffs_desc, delta)
    return Poly.from_list(coeffs_asc[::-1], z, domain=ZZ)

def _mod_phi3(coeffs_asc):
    """Reduce sum c_k z^k modulo Phi_3 = z^2+z+1, returning (a, b) for a+bz.
    Uses z^3 = 1 and z^2 = -z-1, so exponents cycle with period 3."""
    a = b = 0
    for k, c in enumerate(coeffs_asc):
        r = k % 3
        if r == 0:
            a += c
        elif r == 1:
            b += c
        else:
            a -= c; b -= c
    return a, b

def _int_nth_root_floor(n, k):
    """Exact floor(n ** (1 / k)) for integers n >= 0 and k >= 1."""
    if n < 2 or k == 1:
        return n
    # Exact bit-length upper bound for initial Newton guess
    hi = 1 << ((n.bit_length() + k - 1) // k)
    while True:
        nxt = ((k - 1) * hi + n // (hi ** (k - 1))) // k
        if nxt >= hi:
            break
        hi = nxt
    while (hi + 1) ** k <= n:
        hi += 1
    while hi ** k > n:
        hi -= 1
    return hi


_AMGM_SCALE = 10 ** 30


def phi3_integrality_lb(case, A, D, _verified_div=False):
    """If Phi_3 | A, r_omega = -s*P(omega)/delta (s=+1 in case A, -1 in case B),
    delta = omega*D'(omega) in Z[omega].
    r real >0 and P(omega) in Z[omega] => r*delta in Z[omega] =>
    r in (1/gcd(delta coeffs)) Z, so pair contribution 2r >= 2/gcd.
    Returns that exact rational bound (Fraction) or None."""
    if not _verified_div:
        ac = [int(c) for c in A.all_coeffs()[::-1]]
        if _mod_phi3(ac) != (0, 0):
            return None
    # delta = (z * D') mod Phi_3, in integer arithmetic.
    dprime_coeffs_asc = [int(c) for c in D.diff().all_coeffs()[::-1]]
    a, b = _mod_phi3([0] + dprime_coeffs_asc)
    g = gcd(abs(a), abs(b))
    return Fraction(2, g) if g else None

def amgm_filter(case, A, d, L, trace_k=2):
    a1 = int(A.nth(1))
    # Build D by shifting A's ascending coefficients, staying in ZZ:
    # case A: D = z(z-1)A;  case B: D = -zA.
    ac = [int(c) for c in A.all_coeffs()[::-1]]
    if case == 'A':
        F0 = Fraction(2 * a1, L * L) - Fraction(2 * (trace_k + 1), L) - 1
        dc = [0] * (len(ac) + 2)
        for i, c in enumerate(ac):
            dc[i + 2] += c; dc[i + 1] -= c
    else:
        F0 = Fraction(2 * a1, L * L) - Fraction(2 * trace_k, L) - 1
        dc = [0] * (len(ac) + 1)
        for i, c in enumerate(ac):
            dc[i + 1] -= c
    if F0 <= 0:
        return float(F0), None, False
    D = Poly.from_list(dc[::-1], z, domain=ZZ)
    Dprime = D.diff()
    dp_deg = Dprime.degree()
    shift = d - dp_deg
    M = _AMGM_SCALE
    lb = Fraction(0)
    phi3_term = None
    phi3_checked = False
    for g, mult in A.factor_list()[1]:
        e = g.degree(); Lg = abs(int(g.LC()))
        res = abs(int(g.resultant(Dprime)))
        if res == 0:
            return float(F0), float('inf'), False
        # Exact rational lower bound on e * (Lg**(dp_deg - d) / res)**(1/e):
        # u = floor((M**e * num / den)**(1/e)) => e * u / M <= exact term.
        if shift >= 0:
            num = M ** e
            den = (Lg ** shift) * res
        else:
            num = (M ** e) * (Lg ** (-shift))
            den = res
        u = _int_nth_root_floor(num // den, e)
        term = Fraction(e * u, M)
        if g.all_coeffs() == [1, 1] and case == 'B' and d % 2 == 1 and res % 2 == 0:
            # Astra Round-2 Odd Case B (B1) endpoint parity rule:
            # P(-1) == P(1) == -Q(4) == Q(0) (mod 2) and P(-1) != 0 => |P(-1)| >= 2 when 2 | Q(0)
            term = Fraction(2, res)
        if g.all_coeffs() == [1, 1, 1]:
            if not phi3_checked:
                phi3_term = phi3_integrality_lb(case, A, D, _verified_div=True)
                phi3_checked = True
            if phi3_term is not None:
                term = max(term, phi3_term)
        lb += term
    if case == 'A':
        lb += Fraction(1, abs(int(A.eval(1))))
    return float(F0), float(lb), bool(lb <= F0)

# ---------- fast pre-filter ----------
def _bareiss_det(M):
    n = len(M)
    A = [row[:] for row in M]
    sign = 1; prev = 1
    for k in range(n - 1):
        if A[k][k] == 0:
            piv = next((i for i in range(k + 1, n) if A[i][k] != 0), None)
            if piv is None:
                return 0
            A[k], A[piv] = A[piv], A[k]; sign = -sign
        Akk = A[k][k]
        for i in range(k + 1, n):
            Aik = A[i][k]
            if Aik == 0 and prev == Akk:
                continue
            Ai = A[i]; Ak = A[k]
            for j in range(k + 1, n):
                Ai[j] = (Ai[j] * Akk - Aik * Ak[j]) // prev
        prev = Akk
        for i in range(k + 1, n):
            A[i][k] = 0
    return sign * A[n - 1][n - 1]

def disc_Q(Qc):
    """Exact discriminant of Q (desc coeffs) via Bareiss resultant."""
    t = len(Qc) - 1
    if t < 2:
        return 1
    Qp = [Qc[i] * (t - i) for i in range(t)]
    m, n = t, t - 1
    N = m + n
    M = [[0] * N for _ in range(N)]
    for i in range(n):
        row = M[i]
        for j, c in enumerate(Qc):
            row[i + j] = c
    for i in range(m):
        row = M[n + i]
        for j, c in enumerate(Qp):
            row[i + j] = c
    res = _bareiss_det(M)
    return ((-1) ** (t * (t - 1) // 2)) * res // Qc[0]

def whole_lb(Qc, case, delta, L, d, trace_k=2):
    """(F0 Fraction, lb float, extra Fraction, P_rest Fraction) or None
    if degenerate (disc/Q0/Q4 = 0) -> caller must use exact filter."""
    t = len(Qc) - 1
    a1 = 2 * t * L + Qc[1] + (L if delta else 0)
    if case == 'A':
        F0 = Fraction(2 * a1, L * L) - Fraction(2 * (trace_k + 1), L) - 1
    else:
        F0 = Fraction(2 * a1, L * L) - Fraction(2 * trace_k, L) - 1
    Q0 = abs(Qc[-1])
    Q4 = abs(sum(c * 4 ** (t - i) for i, c in enumerate(Qc)))
    disc = abs(disc_Q(Qc))
    if disc == 0 or Q0 == 0 or Q4 == 0:
        return None
    # P_rest = disc^2 * Q0^a * Q4^b / L^c
    a = 2 if delta else 1
    b = 1 + (1 if case == 'A' else 0)
    c = (2 * t - 2) + delta + (1 if case == 'A' else 0)
    P_rest = Fraction(disc * disc * Q0 ** a * Q4 ** b, L ** c)
    extra = Fraction(0)
    if delta:
        extra += Fraction(2 if Q0 % 2 == 0 else 1, Q0) if case == 'B' else Fraction(1, 2 * Q0)
    if case == 'A':
        extra += Fraction(1, Q4) if not delta else Fraction(1, 2 * Q4)
    E = 2 * t
    logP = (2 * log(disc) + a * log(Q0) + b * log(Q4) - c * log(L))
    lb = E * exp((-d * log(L) - logP) / E) + float(extra)
    return F0, lb, extra, P_rest

def prefilter_rejects(Qc, case, delta, L, d, trace_k=2):
    """True only if whole bound provably exceeds F0 (margin/exact)."""
    w = whole_lb(Qc, case, delta, L, d, trace_k=trace_k)
    if w is None:
        return False
    F0, lb, extra, P_rest = w
    if F0 <= 0:
        return True
    f0 = float(F0)
    if lb > f0 * (1 + 1e-9):
        return True
    if lb <= f0 * (1 - 1e-9):
        return False
    # margin zone: exact rational comparison
    # lb_rest > F0-extra  <=>  (F0-extra)^(2t) < (2t)^(2t)/(L^d P_rest)
    t = len(Qc) - 1; E = 2 * t
    gap = F0 - extra
    if gap <= 0:
        return True
    return gap ** E < Fraction(E ** E, L ** d) / P_rest

class EnumError(Exception):
    """enum_q exited nonzero (crash/OOM/bad input). Partial stdout must
    never be checkpointed as a complete enumeration."""
    def __init__(self, t, L, ceil, returncode, stderr='', spec=None):
        super().__init__(f'enum_q t={t} L={L} ceiling={ceil} spec={spec} '
                         f'exited {returncode}: {stderr[-500:]}')
        self.t, self.L, self.ceil = t, L, ceil
        self.returncode, self.stderr, self.spec = returncode, stderr, spec

class EnumTimeout(Exception):
    """enum_q exceeded its timeout; caller should split/record pending,
    never crash.  Carries the (sub)task spec that timed out."""
    def __init__(self, t, L, ceil, timeout, spec=None):
        super().__init__(f'enum_q t={t} L={L} ceiling={ceil} '
                         f'spec={spec} timeout={timeout}s')
        self.t, self.L, self.ceil = t, L, ceil
        self.timeout, self.spec = timeout, spec

def filter_lines(case, t, delta, L, lines, trace_k=2, timing=None):
    """AM-GM filter a batch of Q lines -> (survivors, stats).

    If `timing` is a dict, wall seconds are added to it per phase
    (measurement only; survivors and stats are unaffected):
      prefilter_sec  parse + mod-2 + prefilter_rejects (incl. disc_Q)
      amgm_sec       reconstruct_A + exact factored amgm_filter
      lll_sec        inline LLL certification of survivors
    """
    survivors, stats, _ = _filter_from(case, t, delta, L, lines, trace_k=trace_k,
                                       timing=timing)
    return survivors, stats


def _filter_from(case, t, delta, L, lines, trace_k=2, timing=None, start=0,
                 stats=None, after_line=None, should_stop=None):
    """filter_lines from line `start` on, adding to `stats`.

    Lines are checked one at a time and each one's result depends on that line
    alone, so a check stopped after line i and continued from i+1 gives exactly
    the survivors and counts of an unbroken one.  after_line(i, new_survivors,
    stats) runs after each line (i is the next line to check); should_stop() is
    asked before each line.  Returns (survivors, stats, next_line):
    next_line == len(lines) means every line was checked.
    """
    d = degree_d(case, t, delta)
    survivors = []
    stats = dict(stats) if stats else {'prefilter_rejected': 0, 'mod2_rejected': 0,
                                       'exact_checked': 0}
    clock = time.perf_counter
    t_pre = t_amgm = t_lll = 0.0
    i = start
    while i < len(lines):
        if should_stop is not None and should_stop():
            break
        ln = lines[i]
        i += 1
        n_before = len(survivors)
        c0 = clock()
        Qc = [int(x) for x in ln.split()]
        # Exact mod-2 theorem: case B, even d (delta==0) => 2|Q(0) (and Q(4)==Q(0) mod 4).
        if case == 'B' and d % 2 == 0 and Qc[-1] % 2 != 0:
            stats['mod2_rejected'] += 1
            t_pre += clock() - c0
        elif prefilter_rejects(Qc, case, delta, L, d, trace_k=trace_k):
            stats['prefilter_rejected'] += 1
            t_pre += clock() - c0
        else:
            stats['exact_checked'] += 1
            c1 = clock()
            t_pre += c1 - c0
            A = reconstruct_A(Qc, delta)
            assert int(A.LC()) == L, (Qc, A)
            F0, lb, surv = amgm_filter(case, A, d, L, trace_k=trace_k)
            c2 = clock()
            t_amgm += c2 - c1
            if surv:
                rec = {'Q': Qc,
                       'A_coeffs_asc': reconstruct_A_coeffs(Qc, delta),
                       'F0': F0, 'LB': lb}
                if os.environ.get('STAGE2_INLINE_LLL', '1') != '0':
                    walk = walk_selection.current()   # outside the try: never an ERROR row
                    record, failed = walk_selection.new_record(walk), None
                    try:
                        import pisot_solver
                        c_l = time.perf_counter()
                        lres = pisot_solver.certify_Q_simplex(
                            case, delta, Qc, trace_k=trace_k, max_nodes=INLINE_LLL_NODES,
                            **walk_selection.solver_kwargs(pisot_solver.certify_Q_simplex, walk, record)
                        )
                        rec['lll_status'] = lres['status']
                        # How hard the check was, so budgets can be tuned from data.
                        rec['lll_method'] = lres.get('method')
                        rec['lll_nodes'] = lres.get('bb_nodes')
                        rec['lll_sec'] = round(time.perf_counter() - c_l, 3)
                        if lres['pisot_solutions']:
                            rec['pisot_solutions'] = lres['pisot_solutions']
                        if lres.get('search_complete') is False:
                            rec['lll_search_complete'] = False   # the list above may be short
                    except Exception as e:
                        rec['lll_status'] = 'ERROR'
                        failed = e
                    walk_selection.store(rec, record, failed)
                    t_lll += clock() - c2
                survivors.append(rec)
        if after_line is not None:
            after_line(i, survivors[n_before:], stats)
    if timing is not None:
        timing['prefilter_sec'] = timing.get('prefilter_sec', 0.0) + t_pre
        timing['amgm_sec'] = timing.get('amgm_sec', 0.0) + t_amgm
        timing['lll_sec'] = timing.get('lll_sec', 0.0) + t_lll
    return survivors, stats, i


# ---------- resumable survivor check ----------
# A stop used to throw away every survivor check in progress: the piece's result
# reached the split state only when all its Q lines were checked, and the pool
# process doing it could not be told to stop.  The 2026-12-22 test runs lost
# 135-1,300 core-seconds per stop that way and ran past systemd's 75 s stop limit.
# Now the check saves its place as it goes and stops between two lines.
#
# Set in each pool process by worker.py: a multiprocessing.Event the worker sets
# when it drains.  None (scripts, tests) means a check never stops early.
FILTER_STOP = None
# How often a running check appends its progress (seconds).  A crash loses at
# most this much checking plus the line in hand; a stop loses only that line.
FILTER_SAVE_SEC = 1.0
FILTER_PROGRESS_VERSION = 1
_CODE_ID = None


def _code_id():
    """Fingerprint of the code that produces Q lines and survivor results:
    enum_q, this file and pisot_solver.py.  Saved progress made by any other
    version is never reused."""
    global _CODE_ID
    if _CODE_ID is None:
        h = hashlib.sha256()
        for p in (ENUM_Q, os.path.abspath(__file__), os.path.join(BASE, 'pisot_solver.py')):
            h.update(os.path.basename(p).encode() + b'\0')
            try:
                with open(p, 'rb') as f:
                    h.update(f.read())
            except OSError:
                h.update(b'missing')
        _CODE_ID = h.hexdigest()[:16]
    return _CODE_ID


def _check_settings(trace_k):
    """Everything besides the Q lines that decides a survivor check's result."""
    return {'code': _code_id(), 'trace_k': trace_k, 'research': research_settings(),
            'inline_lll': os.environ.get('STAGE2_INLINE_LLL', '1') != '0',
            'lll_nodes': INLINE_LLL_NODES, **walk_selection.fingerprint()}


def _stop_requested():
    ev = FILTER_STOP
    return ev is not None and ev.is_set()


def _load_filter_progress(path, ident):
    """(next_line, stats, survivors) saved by an earlier check with the same
    ident, else None.  A torn last line (crash mid-write) is ignored."""
    try:
        with open(path) as f:
            raw = f.read().split('\n')
    except FileNotFoundError:
        return None
    try:
        head = json.loads(raw[0])
    except (ValueError, IndexError):
        return None
    if head.get('v') != FILTER_PROGRESS_VERSION or head.get('ident') != ident:
        return None
    nxt, stats, surv = 0, None, []
    for ln in raw[1:]:
        if not ln.strip():
            continue
        try:
            rec = json.loads(ln)
            rec_i, rec_stats, rec_surv = int(rec['i']), dict(rec['stats']), list(rec['surv'])
        except (ValueError, KeyError, TypeError):
            break
        if rec_i < nxt:
            break
        nxt, stats = rec_i, rec_stats
        surv += rec_surv
    return nxt, stats, surv


# ---------- evidence that outlives a restart ----------
# Saved progress is dropped when anything it depends on changed (another walk, other code), and a
# checkpoint is set aside for a further one. A solution or an unresolved direct test in what is dropped
# must not vanish with it: a fresh check that says EMPTY would then stand alone. Such rows (none in any
# run so far) go to one file per cell first, and the cell's result takes them back in.
def _kept_path(case, t, delta, L):
    return os.path.join(CKPT_DIR, f'kept_{case}_t{t}_d{delta}_L{L}.jsonl')


def _strong_rows(path):
    """The FOUND and unresolved survivor rows anywhere in a saved file: a sidecar, a check's progress, a
    split state or a checkpoint. Lines that do not parse are skipped, so a torn file gives what it has.
    No file means no rows. A file that is there and cannot be read raises: a solution may be in it."""
    out = []
    try:
        with open(path) as f:
            for ln in f:
                if 'FOUND' not in ln and 'unresolved' not in ln and 'pisot_solutions' not in ln:
                    continue
                try:
                    rec = json.loads(ln)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                rows = [rec] if 'Q' in rec else (rec.get('surv') or []) + (rec.get('survivors') or [])
                out += [s for s in rows if evidence.strong(s)]
    except FileNotFoundError:
        pass
    return out


def keep_evidence(case, t, delta, L, rows):
    """Add the FOUND and unresolved rows among `rows` to the cell's kept file, unless it has them."""
    path = _kept_path(case, t, delta, L)
    have = evidence.by_q(_strong_rows(path))
    new = [s for q, (d, s) in evidence.by_q(filter(evidence.strong, rows)).items()
           if evidence.combine([d, have.get(q, (evidence.OPEN,))[0]]) != have.get(q, (None,))[0]]
    if new:
        os.makedirs(CKPT_DIR, exist_ok=True)
        with open(path, 'a') as f:
            f.write('\n' + ''.join(json.dumps(s) + '\n' for s in new))      # the \n ends a torn line
            f.flush()
            os.fsync(f.fileno())
        print(f'kept {len(new)} FOUND or unresolved survivor(s) of {case}{t} d{delta} L{L}: {path}', flush=True)


def saved_evidence(case, t, delta, L):
    """Every FOUND or unresolved row this node has saved for the cell, once per survivor."""
    cell, pdir = (case, t, delta, L), _parts_dir(case, t, delta, L)
    paths = [_kept_path(*cell), _surv_path(*cell), _split_state_path(*cell), _ckpt_path(*cell)]
    try:
        paths += [os.path.join(pdir, n) for n in sorted(os.listdir(pdir)) if n.endswith('.filter.jsonl')]
    except FileNotFoundError:
        pass
    return [s for _, s in evidence.by_q([s for p in paths for s in _strong_rows(p)]).values()]


def _with_kept(case, t, delta, L, survivors, append=False):
    """The survivors with the cell's kept evidence applied (evidence.reconcile)."""
    kept = _strong_rows(_kept_path(case, t, delta, L))
    return evidence.reconcile(survivors, kept, append) if kept else survivors


def filter_lines_resumable(case, t, delta, L, lines, progress_path, ident,
                           trace_k=2, timing=None):
    """filter_lines that continues from, and keeps up, a progress file.

    Returns (survivors, stats, done, resumed_from).  done is False when the
    worker asked it to stop (FILTER_STOP); the progress file then holds every
    line checked so far, and the next call with the same ident picks up at the
    next line.  ident must cover everything the result depends on, including
    the exact Q lines; saved progress for any other ident is discarded, except that a
    solution or an unresolved direct test in it is kept and wins over a new EMPTY.
    """
    ident = dict(ident, n_lines=len(lines),
                 lines_sha=hashlib.sha256('\n'.join(lines).encode()).hexdigest()[:16])
    got = _load_filter_progress(progress_path, ident)
    start, stats, prior = got if got else (0, None, [])
    if start > len(lines):
        start, stats, prior = 0, None, []
    resumed = evidence.by_q(prior)
    keep_evidence(case, t, delta, L, [s for s in _strong_rows(progress_path)
                                      if tuple(s['Q']) not in resumed])
    # Rewrite compactly (header + one record), so later appends never follow a
    # torn line and the file stays small however often the check is resumed.
    text = json.dumps({'v': FILTER_PROGRESS_VERSION, 'ident': ident}) + '\n'
    if start:
        text += json.dumps({'i': start, 'stats': stats, 'surv': prior}) + '\n'
    _atomic_write(progress_path, text)
    pend = {'i': start, 'surv': [], 'at': time.monotonic()}
    f = open(progress_path, 'a')

    def save(i, stats_now):
        f.write(json.dumps({'i': i, 'stats': stats_now, 'surv': pend['surv']}) + '\n')
        f.flush()
        pend['i'], pend['surv'], pend['at'] = i, [], time.monotonic()

    def after_line(i, new, stats_now):
        pend['surv'] += new
        if time.monotonic() - pend['at'] >= FILTER_SAVE_SEC:
            save(i, stats_now)

    try:
        surv, stats, nxt = _filter_from(case, t, delta, L, lines, trace_k=trace_k,
                                        timing=timing, start=start, stats=stats,
                                        after_line=after_line,
                                        should_stop=_stop_requested)
        if nxt > pend['i'] or pend['surv']:
            save(nxt, stats)
    finally:
        f.close()
    return _with_kept(case, t, delta, L, prior + surv), stats, nxt >= len(lines), start


def _enum_meta_path(pdir, tag):
    return os.path.join(pdir, tag + '.enum.json')


def _filter_progress_path(pdir, tag):
    return os.path.join(pdir, tag + '.filter.jsonl')


def _spec_tag(spec):
    return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:16]


def _saved_enum(pdir, tag, ident):
    """Q lines and enum_q results of a piece whose search already finished
    with the same settings (it was stopped during its survivor check), or None."""
    try:
        with open(_enum_meta_path(pdir, tag)) as f:
            meta = json.load(f)
        if meta.get('ident') != ident:
            return None
        with open(os.path.join(pdir, tag + '.txt')) as f:
            lines = [ln for ln in f.read().splitlines() if ln.strip()]
    except (OSError, ValueError):
        return None
    if len(lines) != meta.get('Q_count'):
        return None
    return lines, meta.get('stderr', ''), int(meta.get('nodes', 0)), meta.get('resume_cursor')


def clear_saved_check(case, t, delta, L, spec):
    """Remove a merged piece's saved search results and check progress.  Its Q
    lines (<tag>.txt) stay: the A1 qcache is built from them."""
    _clear_saved_tag(case, t, delta, L, _spec_tag(spec))


def _clear_saved_tag(case, t, delta, L, tag):
    """clear_saved_check by tag. The progress may be from before a restart that did not read it (the
    chunked check never does), so its FOUND and unresolved rows are kept first. If that fails nothing is
    removed: the merge is already saved, and split_result reads the file again before the cell is stored."""
    pdir = _parts_dir(case, t, delta, L)
    try:
        keep_evidence(case, t, delta, L, _strong_rows(_filter_progress_path(pdir, tag)))
    except (OSError, UnicodeError) as e:
        print(f'saved check of {case}{t} d{delta} L{L} left in place: {e!r}', flush=True)
        return
    for p in (_enum_meta_path(pdir, tag), _filter_progress_path(pdir, tag)):
        try:
            os.remove(p)
        except OSError:
            pass

# ---------- enumeration with Q-cache dedupe + checkpoint ----------
def _qcache_path(t, L, ceil, mode='A1B0', trace_k=2):
    return os.path.join(
        CKPT_DIR,
        f'q_t{t}_L{L}_c{ceil.numerator}_{ceil.denominator}'
        f'_{mode}_tr{trace_k}_v{ENUM_Q_VERSION}.txt')

def _ckpt_path(case, t, delta, L):
    return os.path.join(CKPT_DIR, f'ckpt_{case}_t{t}_d{delta}_L{L}.json')

def _atomic_write(path, text):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix='.tmp_', suffix='.part')
    try:
        with os.fdopen(fd, 'w') as f:
            f.write(text); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try: os.remove(tmp)
        except OSError: pass
        raise
    try:
        dfd = os.open(d, os.O_RDONLY)
        try: os.fsync(dfd)
        finally: os.close(dfd)
    except OSError:
        pass

def _enum_q_mode(case, delta):
    """Mode passed via ENUM_Q_MODE to enum_q for sound in-tree whole_lb pruning.
    A1 shares qcache with B0, so use 'A1B0' (prunes only when min(lb_A1, lb_B0) > F0)."""
    if case == 'A' and delta == 1:
        return 'A1B0'
    return f'{case}{delta}'

# Progress lines of a running enum_q, off by default. Measurement only: they are
# passed on to the log and never reach the stderr that is stored and parsed.
HEARTBEAT_ENV = 'ENUM_Q_HEARTBEAT_SEC'
HEARTBEAT_PREFIX = 'HEARTBEAT '


def heartbeat_sec(env=None):
    """Seconds between enum_q's progress lines; 0.0 when unset, 0 or not a positive number."""
    try:
        sec = float((os.environ if env is None else env).get(HEARTBEAT_ENV, '').strip() or 0)
    except ValueError:
        return 0.0
    return sec if 0 < sec < float('inf') else 0.0


def heartbeat_note(env=None):
    """What the worker prints about them when it starts: on, or a value it ignores; '' when off."""
    raw = (os.environ if env is None else env).get(HEARTBEAT_ENV, '').strip()
    sec = heartbeat_sec(env)
    if sec:
        return f'enum_q heartbeat: a {HEARTBEAT_PREFIX.strip()} line per running piece every {sec:g}s'
    return '' if raw in ('', '0') else f'{HEARTBEAT_ENV}={raw!r} ignored: use seconds, 0 = off'


def _heartbeat_name(case, t, delta, L, spec=None):
    """{'name': 'B14.1.5 piece=<piece id>'} for _run_enum_q, or {} with heartbeats off."""
    if not heartbeat_sec():
        return {}
    return {'name': f'{case}{t}.{delta}.{L}' + (f' piece={_spec_tag(spec)}' if spec is not None else '')}


def _log_heartbeat(line, name):
    """Print a progress line, with the cell and piece it is about. Pool processes
    share the worker's stdout (worker.log), so it is one write per line. A log
    that cannot be written must not disturb the search."""
    if name:
        line = HEARTBEAT_PREFIX + name + ' ' + line[len(HEARTBEAT_PREFIX):]
    try:
        sys.stdout.write(line.rstrip('\n') + '\n')
        sys.stdout.flush()
    except (OSError, ValueError):
        pass


def _run_child(args, env, timeout, name=None):
    """subprocess.run(args, capture_output=True, text=True), and with heartbeats on
    their lines go to the log as they arrive and are left out of .stderr.
    Raises subprocess.TimeoutExpired like subprocess.run, with the child killed."""
    sec = heartbeat_sec(env)
    if not sec:
        # A value only C's atof would accept ('60s') must not switch them on unread.
        env.pop(HEARTBEAT_ENV, None)
        return subprocess.run(args, env=env, capture_output=True, text=True, timeout=timeout)
    env[HEARTBEAT_ENV] = f'{sec:g}'
    kept, failed = [], []

    def read_stderr(pipe):
        try:
            with pipe:
                for line in pipe:
                    if line.startswith(HEARTBEAT_PREFIX):
                        _log_heartbeat(line, name)
                    else:
                        kept.append(line)
        except Exception as e:
            failed.append(e)

    with subprocess.Popen(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True) as proc:
        # The thread owns stderr from here; communicate() then handles stdout and the timeout.
        reader = threading.Thread(target=read_stderr, args=(proc.stderr,), daemon=True)
        proc.stderr = None
        try:
            reader.start()
            out, _ = proc.communicate(timeout=timeout)
        except BaseException:
            proc.kill()
            raise
    reader.join()
    if failed:
        # Never go on with part of stderr: a lost RESUME_CURSOR would make a
        # stopped piece look finished.
        raise failed[0]
    return subprocess.CompletedProcess(args, proc.returncode, out, ''.join(kept))


def _get_Q_lines(t, L, ceil, timeout, use_cache, mode=None, trace_k=2, name=None):
    """Q lines for (t,L,ceiling); A1 and B0 share identical enumeration.
    Returns (lines, stderr, from_cache)."""
    qp = _qcache_path(t, L, ceil, mode=mode or 'RAW', trace_k=trace_k)
    if use_cache:
        os.makedirs(CKPT_DIR, exist_ok=True)
        # With reuse off no A1 or B0 cache file is read: not the shared A1B0 file (A1 included) and not B0's own
        # `_B0_` file that _assemble_qcache also writes. Other modes keep their own cache. Files are still written below.
        if os.path.exists(qp) and not (mode in ('A1B0', 'B0') and qcache_reuse.blocked(f't{t}.L{L}.{mode}', qp)):
            with open(qp) as f:
                lines = [ln for ln in f.read().splitlines() if ln.strip()]
            return lines, 'qcache_hit', True
    env = dict(os.environ)
    if mode:
        env['ENUM_Q_MODE'] = mode
    env['ENUM_Q_TRACE'] = str(trace_k)
    try:
        proc = _run_child([ENUM_Q, str(t), str(L), str(ceil.numerator),
                           str(ceil.denominator)], env, timeout, name)
    except subprocess.TimeoutExpired as e:
        raise EnumTimeout(t, L, ceil, timeout) from e
    if proc.returncode != 0:
        raise EnumError(t, L, ceil, proc.returncode, proc.stderr.strip())
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    if use_cache:
        _atomic_write(qp, '\n'.join(lines) + ('\n' if lines else ''))
    return lines, proc.stderr.strip(), False

def cleanup_qcache(t, L, ceil, mode='A1B0', trace_k=2):
    try:
        os.remove(_qcache_path(t, L, ceil, mode=mode, trace_k=trace_k))
    except OSError:
        pass

def run_case(case, t, delta, L, timeout=120, checkpoint=True, batch=2000, trace_k=2, d_max=37, mode_override=None):
    """Enumerate and check one cell in this process; None if its ceiling or degree rules it out.
    With checkpoint=True the caller must store the result and then call cleanup_split. Until then the
    cell's kept evidence stays, and as its file name has no trace, a later run in the folder would take it."""
    ceil = ceiling(case, t, delta, L, trace_k=trace_k)
    d = degree_d(case, t, delta)
    if ceil <= 0 or d > d_max:
        return None
    t0 = time.time()
    mode = mode_override if mode_override is not None else _enum_q_mode(case, delta)
    lines, stderr, from_cache = _get_Q_lines(
        t, L, ceil, timeout, checkpoint, mode=mode, trace_k=trace_k,
        **_heartbeat_name(case, t, delta, L))
    survivors = []
    stats = {'prefilter_rejected': 0, 'mod2_rejected': 0, 'exact_checked': 0}
    start = 0
    ckpt = _ckpt_path(case, t, delta, L) if checkpoint else None
    walk_id = walk_selection.fingerprint()      # {} for the reference walk
    if checkpoint and os.path.exists(ckpt):
        try:
            state = json.load(open(ckpt))
            if state.get('Q_count') == len(lines) and state.get('walk', {}) == walk_id:
                start = state['next_index']
                survivors = state['survivors']
                stats = state['stats']
        except (ValueError, KeyError, OSError):
            start = 0
        if not start:
            keep_evidence(case, t, delta, L, _strong_rows(ckpt))
    for idx in range(start, len(lines)):
        Qc = [int(x) for x in lines[idx].split()]
        # Exact mod-2 theorem: case B, d even (delta==0) => 2|Q(0) (and Q(4)==Q(0) mod 4).
        if case == 'B' and d % 2 == 0 and Qc[-1] % 2 != 0:
            stats['mod2_rejected'] += 1
        elif prefilter_rejects(Qc, case, delta, L, d, trace_k=trace_k):
            stats['prefilter_rejected'] += 1
        else:
            stats['exact_checked'] += 1
            A = reconstruct_A(Qc, delta)
            assert int(A.LC()) == L, (Qc, A)
            F0, lb, surv = amgm_filter(case, A, d, L, trace_k=trace_k)
            if surv:
                rec = {'Q': Qc,
                       'A_coeffs_asc': reconstruct_A_coeffs(Qc, delta),
                       'F0': F0, 'LB': lb}
                if os.environ.get('STAGE2_INLINE_LLL', '1') != '0':
                    walk = walk_selection.current()   # outside the try: never an ERROR row
                    record, failed = walk_selection.new_record(walk), None
                    try:
                        import pisot_solver
                        c_l = time.perf_counter()
                        lres = pisot_solver.certify_Q_simplex(
                            case, delta, Qc, trace_k=trace_k, max_nodes=INLINE_LLL_NODES,
                            **walk_selection.solver_kwargs(pisot_solver.certify_Q_simplex, walk, record)
                        )
                        rec['lll_status'] = lres['status']
                        # How hard the check was, so budgets can be tuned from data.
                        rec['lll_method'] = lres.get('method')
                        rec['lll_nodes'] = lres.get('bb_nodes')
                        rec['lll_sec'] = round(time.perf_counter() - c_l, 3)
                        if lres['pisot_solutions']:
                            rec['pisot_solutions'] = lres['pisot_solutions']
                        if lres.get('search_complete') is False:
                            rec['lll_search_complete'] = False   # the list above may be short
                    except Exception as e:
                        rec['lll_status'] = 'ERROR'
                        failed = e
                    walk_selection.store(rec, record, failed)
                survivors.append(rec)
        if checkpoint and (idx + 1) % batch == 0 and idx + 1 < len(lines):
            _atomic_write(ckpt, json.dumps(
                {'case': case, 't': t, 'delta': delta, 'L': L,
                 'Q_count': len(lines), 'next_index': idx + 1,
                 'survivors': survivors, 'stats': stats,
                 **({'walk': walk_id} if walk_id else {})}))
    if checkpoint:
        survivors = _with_kept(case, t, delta, L, survivors, append=True)
        # The caller has not stored the result yet, so the kept evidence stays: a rerun finds it again.
        if os.path.exists(ckpt):
            os.remove(ckpt)
    return {'case': case, 't': t, 'delta': delta, 'L': L, 'd': d,
            'ceiling': float(ceil), 'Q_count': len(lines),
            'survivors': survivors, 'stderr': stderr,
            'elapsed': time.time() - t0, 'stats': stats,
            'resumed_from': start, 'qcache_hit': from_cache, **qcache_reuse.row_fields()}

# ---------- split / checkpointed subtask enumeration ----------
# A spec is [[e1lo,e1hi],[e2lo,e2hi],[e3lo,e3hi],...] (3 ranges classically,
# up to K = _split_depth(t) once E1..E3 are fixed) with hi=None = inf, ranges
# on E_k = L*e_k; missing levels are unrestricted.  Disjoint specs partition
# the Q set exactly (each Q has unique E_1..E_K).  A subtask that times out is
# split in half (E1, then E2, ..., then E_K) and re-queued; one that stops at
# ENUM_Q_MAX_SEC is continued by _continue_specs.  No crash, no lost work
# beyond the timed-out attempt, every completed subtask checkpointed.
# Old checkpoints (3-range lists, {'ranges','resume'} dicts) load unchanged.
# With ENUM_Q_A14_EXACT=1 the bounds the split puts on E_1..E_K (the first E_1, and the finite end given
# to an open range) are compared with integer forms of the same inequalities and never left below them.
# A float bound already at or above the exact one is unchanged, so the pieces are the same unless the
# float arithmetic was wrong. A14X_SPLIT counts the corrections; each one prints an a14x_split line.
A14X_SPLIT = {'e1min_lowered': 0, 'emax_raised': 0, 'prefix_raised': 0}


def _a14x_split_on():
    return os.environ.get('ENUM_Q_A14_EXACT', '') == '1'


def _a14x_note(key, what):
    A14X_SPLIT[key] += 1
    print(f'a14x_split {key}: {what}', flush=True)


def _iroot_floor(a, k):
    """Largest integer r >= 0 with r**k <= a, for integers a >= 0 and k >= 1."""
    if a < 0 or k < 1:
        raise ValueError('_iroot_floor: a >= 0 and k >= 1')
    if k == 1 or a < 2:
        return a
    r = 1 << -(-a.bit_length() // k)           # r**k > a
    while True:
        s = ((k - 1) * r + a // r ** (k - 1)) // k
        if s >= r:
            return r
        r = s


def _a14x_e1min(t, L, q):
    """Smallest E_1 >= 1 with E_1^t >= q t^t L^(t-1): AM-GM on the roots y_j > 0 with
    L prod y_j = |Q(0)| >= q gives (E_1 / (t L))^t >= q / L."""
    n = q * t ** t * L ** (t - 1)
    r = _iroot_floor(n, t)
    return max(1, r if r ** t >= n else r + 1)


def _a14x_emax(t, L, ceil, k):
    """Largest integer E_k with E_k < L C(t,k) (ceil/t)^k, in fractions (Maclaurin, e_1 < ceil)."""
    x = L * comb(t, k) * Fraction(ceil) ** k / Fraction(t) ** k
    return -((-x.numerator) // x.denominator) - 1


def _a14x_prefix(t, L, k, hi1, lo2):
    """Largest integer E_k (k >= 2) that E_{k-1} <= hi1 and E_{k-2} >= lo2 allow, in integers: the smaller of
    Maclaurin (E_k / (L C(t,k)))^(k-1) <= (E_{k-1} / (L C(t,k-1)))^k and, when lo2 > 0, Newton
    E_k E_{k-2} k (t-k+2) <= E_{k-1}^2 (k-1) (t-k+1). For k = 2, E_0 = L."""
    a, b = L * comb(t, k), L * comb(t, k - 1)
    out = _iroot_floor(hi1 ** k * a ** (k - 1) // b ** k, k - 1)
    if k == 2:
        lo2 = L
    if lo2 and lo2 > 0:
        out = min(out, hi1 * hi1 * (k - 1) * (t - k + 1) // (lo2 * k * (t - k + 2)))
    return out


def _emax(t, L, ceil, k):
    """Safe finite upper bound for E_k: Maclaurin e_k <= C(t,k)(e1/t)^k,
    e1 < ceiling.  +2 margin for float/strictness."""
    if k == 1:
        return int(ceil * L) if (ceil * L).denominator == 1 else int(ceil * L) + 1
    best = int(L * comb(t, k) * (float(ceil) / t) ** k) + 2
    if _a14x_split_on():
        exact = _a14x_emax(t, L, ceil, k)
        if best < exact:
            _a14x_note('emax_raised', f't={t} L={L} k={k}: {best} -> {exact}')
            best = exact
    return best

# Deeper prefixes (E4..EK).  enum_q takes any number K of (lo, hi) prefix
# ranges, so once E1..E3 are single values a subtask can still be split (and a
# resumed one fanned out) at E4..EK instead of running serially.  K comes from
# PISOT_SPLIT_DEPTH (default 6, capped at t-1).  PISOT_SPLIT_DEPTH=0 restores
# the old behaviour: split E1..E3 only, and resume a timed-out spec serially.
SPLIT_DEPTH_DEFAULT = 6

def _split_depth(t):
    try:
        k = int(os.environ.get('PISOT_SPLIT_DEPTH', SPLIT_DEPTH_DEFAULT))
    except ValueError:
        k = SPLIT_DEPTH_DEFAULT
    if k <= 0:
        return 0
    return max(3, min(k, t - 1))

def _emax_prefix(t, L, ceil, k, spec):
    """Safe finite upper bound for E_k (k >= 2) given the ranges of E_1..E_{k-1}
    in spec: min of the global bound _emax and, when E_{k-1} (and E_{k-2}) have
    finite ranges, Maclaurin e_k <= C(t,k) (e_{k-1}/C(t,k-1))^(k/(k-1)) and
    Newton e_k <= C(t,k) (e_{k-1}/C(t,k-1))^2 / (e_{k-2}/C(t,k-2)), both of
    which hold for the elementary symmetric functions of t positive reals (the
    roots y_j in (0,4)).  enum_q applies the same two bounds in rec().  Relative
    margin 1e-9 plus 2 keeps float error and strictness on the safe side."""
    best = _emax(t, L, ceil, k)
    if k < 2 or len(spec) < k - 1:
        return best
    hi1 = spec[k - 2][1]
    if hi1 is None:
        return best
    e1 = hi1 / (L * comb(t, k - 1))
    cand = [comb(t, k) * e1 ** (k / (k - 1))]
    if k == 2:
        cand.append(comb(t, 2) * e1 * e1)
    else:
        lo2 = spec[k - 3][0]
        if lo2 and lo2 > 0:
            cand.append(comb(t, k) * e1 * e1 / (lo2 / (L * comb(t, k - 2))))
    bound = int(L * min(cand) * (1 + 1e-9)) + 2
    if _a14x_split_on():
        exact = _a14x_prefix(t, L, k, hi1, spec[k - 3][0] if k >= 3 else None)
        if bound < exact:
            _a14x_note('prefix_raised', f't={t} L={L} k={k}: {bound} -> {exact}')
            bound = exact
    return min(best, bound)

def split_bias_pct(env=None):
    """PISOT_SPLIT_BIAS_PCT: cut point percentage for _split_spec (10 to 90;
    default 50 = exact midpoint). Lower values isolate the dense low-E2 side."""
    raw = (os.environ if env is None else env).get('PISOT_SPLIT_BIAS_PCT', '').strip()
    if raw == '':
        return 50
    try:
        pct = int(raw)
    except ValueError:
        pct = 0
    if not 10 <= pct <= 90:
        return 50
    return pct


def init_e2_geo_enabled(env=None):
    """PISOT_INIT_E2_GEO: use geometrically growing E2 initial chunks in
    load_or_init_split so dense low-E2 starts fine and sparse high-E2 stays coarse."""
    return (os.environ if env is None else env).get('PISOT_INIT_E2_GEO', '').strip() == '1'


def e2_chunks(e2_top, e2max, geo=False):
    """Contiguous disjoint [lo, hi] chunks covering [1, e2_top].

    When geo=False (default): uniform width max(16, e2max // 8).
    When geo=True: doubling widths starting at max(8, e2max // 32) so low-E2
    work starts fine while sparse high-E2 collapses into fewer chunks."""
    if e2_top < 1:
        return []
    out = []
    if not geo:
        width = max(16, e2max // 8)
        for lo in range(1, e2_top + 1, width):
            out.append((lo, min(lo + width - 1, e2_top)))
        return out
    lo = 1
    width = max(8, e2max // 32)
    while lo <= e2_top:
        hi = min(lo + width - 1, e2_top)
        if e2_top - hi < width:
            hi = e2_top
        out.append((lo, hi))
        lo = hi + 1
        width *= 2
    return out


def _split_spec(spec, t, L, ceil, depth=None, bias_pct=None):
    """Two disjoint specs whose union is spec, or None if atomic.  Splits the
    first prefix level (E1, E2, ..., E_depth) whose range has >1 value; levels
    beyond len(spec) are unrestricted ([1, None]) and are padded in only when
    every earlier level is already a single value, so a spec only grows past
    the classic 3 ranges once E1..E3 are fixed."""
    if depth is None:
        depth = _split_depth(t) or 3
    if bias_pct is None:
        bias_pct = split_bias_pct()
    spec = [[lo, hi] for lo, hi in spec]
    for k in range(max(depth, len(spec))):
        if k >= len(spec):
            if k >= depth:
                break
            spec.append([1, None])
        lo, hi = spec[k]
        if hi is None:
            hi = _emax(t, L, ceil, 1) if k == 0 else _emax_prefix(t, L, ceil, k + 1, spec)
            if hi < lo:
                return None          # provably empty: nothing to split
            spec[k][1] = hi
        if hi - lo >= 1:
            if bias_pct == 50:
                mid = (lo + hi) // 2
            else:
                span = hi - lo
                mid = lo + max(0, min(span - 1, (span * bias_pct) // 100))
            a = [[l, h] for l, h in spec]; a[k][1] = mid
            b = [[l, h] for l, h in spec]; b[k][0] = mid + 1
            return [a, b]
    return None

def _continue_specs(spec, cursor, t, L, ceil, depth=None):
    """Specs that together cover exactly the work spec has left after enum_q
    stopped at RESUME_CURSOR c = (c_1..c_n).

    enum_q walks every level in increasing E order, so what is left is the
    subtree at prefix (c_1..c_n) (restarted from scratch: the cursor node was
    not entered) plus, for each level j <= n, the siblings E_j > c_j under
    prefix (c_1..c_{j-1}).  With D = min(n, depth) this returns

      * one resume spec: spec's ranges with E_1..E_D fixed to c_1..c_D and
        resume=c.  It covers the subtree at (c_1..c_D) from the cursor on;
        enum_q does not recount the cursor-path nodes the stopped run counted;
      * for j = D..1, the plain range spec with E_1..E_{j-1} fixed to
        c_1..c_{j-1} and E_j in [c_j + 1, hi_j] (hi_j from spec, or open),
        dropped when empty.  These can run in parallel and split further.

    The pieces are pairwise disjoint (they differ at the first level where one
    is fixed to c_j and the other starts at c_j + 1) and their union is the
    remainder above, so Q lines are neither lost nor duplicated.  With depth 0
    this is just the old single resume spec."""
    ranges = [[lo, hi] for lo, hi in _spec_ranges(spec)]
    if depth is None:
        depth = _split_depth(t)
    D = min(len(cursor), depth)
    if D <= 0:
        return [{'ranges': ranges, 'resume': list(cursor)}]
    def padded(n):
        r = [[lo, hi] for lo, hi in ranges]
        while len(r) < n:
            r.append([1, None])
        return r
    cont = padded(D)
    for j in range(D):
        cont[j] = [cursor[j], cursor[j]]
    out = [{'ranges': cont, 'resume': list(cursor)}]
    for j in range(D, 0, -1):            # level j (1-based), nearest the cursor first
        r = padded(j)
        for i in range(j - 1):
            r[i] = [cursor[i], cursor[i]]
        hi = r[j - 1][1]
        lo = cursor[j - 1] + 1
        if hi is not None and lo > hi:
            continue
        r[j - 1] = [lo, hi]
        out.append(r)
    return out

def _spec_ranges(spec):
    return spec['ranges'] if isinstance(spec, dict) else spec

def _spec_resume(spec):
    return spec.get('resume') if isinstance(spec, dict) else None

def spec_prefix_fields(spec, levels=3):
    """Shadow-ledger fields that say which part of the search a piece covers:
    {'prefix': [[lo, hi], ...]} with the first `levels` ranges of the spec, hi
    None for open.  The first range is the piece's E_1 range; every piece of the
    first queue (load_or_init_split) and every resume or split of it has E_1
    fixed, so lo == hi there.  `spec` is the spec itself or its json text (the
    worker keeps the text).  Measurement only: returns {} for anything it does
    not understand and never raises."""
    try:
        if isinstance(spec, (str, bytes)):
            spec = json.loads(spec)
        return {'prefix': [[r[0], r[1]] for r in _spec_ranges(spec)[:levels]]}
    except Exception:
        return {}

def _run_enum_q(t, L, ceil, timeout, spec=None, mode=None, trace_k=2, name=None):
    args = [ENUM_Q, str(t), str(L), str(ceil.numerator),
            str(ceil.denominator)]
    ranges = _spec_ranges(spec) if spec is not None else None
    resume = _spec_resume(spec) if spec is not None else None
    if ranges is not None:
        for lo, hi in ranges:
            args += [str(lo), str(hi or 0)]
    env = dict(os.environ)
    if mode:
        env['ENUM_Q_MODE'] = mode
    env['ENUM_Q_TRACE'] = str(trace_k)
    if timeout and timeout >= 20:
        env['ENUM_Q_MAX_SEC'] = str(max(10, int(timeout) - 10))
    env.pop('ENUM_Q_RESUME', None)
    if resume:
        env['ENUM_Q_RESUME'] = ','.join(str(x) for x in resume)
    try:
        proc = _run_child(args, env, timeout, name)
    except subprocess.TimeoutExpired as e:
        raise EnumTimeout(t, L, ceil, timeout, spec) from e
    if proc.returncode != 0:
        raise EnumError(t, L, ceil, proc.returncode, proc.stderr.strip(), spec)
    if ranges is not None and len(ranges) > 3 and \
            f'npre={len(ranges)}' not in proc.stderr:
        # An enum_q built before variable-length prefixes reads only E1..E3
        # and would silently enumerate a superset of this spec.
        raise EnumError(t, L, ceil, proc.returncode,
                        f'enum_q ignored prefix ranges beyond E3 (rebuild enum_q): '
                        f'{proc.stderr.strip()[-200:]}', spec)
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    m = re.search(r'nodes_total=(\d+)', proc.stderr)
    rc_m = re.search(r'RESUME_CURSOR((?:\s+-?\d+)+)', proc.stderr)
    resume_cursor = [int(x) for x in rc_m.group(1).split()] if rc_m else None
    return lines, proc.stderr.strip(), int(m.group(1)) if m else 0, resume_cursor

def _split_state_path(case, t, delta, L):
    return os.path.join(CKPT_DIR, f'split_{case}_t{t}_d{delta}_L{L}.json')

def _surv_path(case, t, delta, L):
    return os.path.join(CKPT_DIR, f'surv_{case}_t{t}_d{delta}_L{L}.jsonl')

def _parts_dir(case, t, delta, L):
    return os.path.join(CKPT_DIR, f'qparts_{case}_t{t}_d{delta}_L{L}')

def _append_survivors(state, surv):
    """Append survivors to an O(1) JSONL sidecar and update lightweight counters
    in state, avoiding O(S^2) re-serialization of split_*.json on every subtask."""
    if 'surv_count' not in state:
        legacy = state.get('survivors', [])
        state['surv_count'] = len(legacy)
        state['dead_pisots'] = sum(1 for s in legacy if s.get('lll_status') == 'EMPTY')
        state['valid_pisots'] = sum(1 for s in legacy if s.get('lll_status') == 'FOUND')
        state['pending_lll'] = len(legacy) - state['dead_pisots'] - state['valid_pisots']
    if not surv:
        return
    os.makedirs(CKPT_DIR, exist_ok=True)
    sp = _surv_path(state['case'], state['t'], state['delta'], state['L'])
    with open(sp, 'a') as f:
        for s in surv:
            f.write(json.dumps(s) + '\n')
        f.flush()
        # On disk before the split state that counts them is saved (_save_split fsyncs): without this a power
        # cut kept the counts but lost the lines, and the resumed cell finished without them (intr-g-4, B11.1.5).
        os.fsync(f.fileno())
    state['surv_count'] += len(surv)
    for s in surv:
        st = s.get('lll_status')
        if st == 'EMPTY':
            state['dead_pisots'] += 1
        elif st == 'FOUND':
            state['valid_pisots'] += 1
        else:
            state['pending_lll'] += 1

class SurvivorsLost(OSError):
    """The survivor sidecar holds fewer lines than the split state counts."""


def _sidecar_read(state):
    """(lines, exact): the sidecar lines the split state counts (surv_count less the legacy in-JSON ones), in
    order, each parsed once and ending in a newline; exact is whether the file holds nothing else. Lines past the
    count belong to pieces the state does not count as done (written, then the power went before the split state
    was saved); those pieces run again, so the extra lines are left out. Raises SurvivorsLost if the sidecar has
    fewer whole lines than counted, a torn one among them included."""
    legacy = len(state.get('survivors', []) or [])
    want = int(state.get('surv_count', legacy)) - legacy
    sp = _surv_path(state['case'], state['t'], state['delta'], state['L'])
    lines, raw = [], ''
    if os.path.exists(sp):
        with open(sp) as f:
            raw = f.read()
    for ln in raw.splitlines(keepends=True):
        if len(lines) == max(want, 0):
            break
        if not ln.strip():
            continue
        try:
            json.loads(ln)
        except ValueError:
            raise SurvivorsLost(f'{sp}: survivor line {len(lines) + 1} of {want} is torn') from None
        lines.append(ln if ln.endswith('\n') else ln + '\n')
    if len(lines) < want:
        raise SurvivorsLost(f'{sp}: {len(lines)} survivor line(s), the split state counts {want}')
    return lines, raw == ''.join(lines)


def _sidecar_lines(state):
    return _sidecar_read(state)[0]


def _load_all_survivors(state):
    """Combine any legacy in-JSON survivors with the append-only JSONL sidecar: exactly the lines the split state
    counts. Raises SurvivorsLost (an OSError) if the sidecar is short, so the cell is never stored without them."""
    return list(state.get('survivors', [])) + [json.loads(ln) for ln in _sidecar_lines(state)]

def _archive_split(case, t, delta, L, reason):
    """Move a task's split state, survivor sidecar and qparts dir into
    CKPT_DIR/archived/<task>_<reason>_<utc>/.  Returns the archive dir, or
    None if there was nothing to move.  Raises if a move fails, so a fresh
    run never starts on top of state that could not be set aside."""
    keep_evidence(case, t, delta, L, saved_evidence(case, t, delta, L))
    # The sidecar goes first: a move cut short then leaves a split state with a short sidecar, which
    # load_or_init_split restarts, or Q parts with no split state, which it sets aside as an orphan.
    srcs = [p for p in (_surv_path(case, t, delta, L),
                        _split_state_path(case, t, delta, L),
                        _parts_dir(case, t, delta, L)) if os.path.exists(p)]
    if not srcs:
        return None
    stamp = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())
    base = os.path.join(CKPT_DIR, 'archived',
                        f'{case}_t{t}_d{delta}_L{L}_{reason}_{stamp}')
    dest, n = base, 1
    while os.path.exists(dest):
        n += 1
        dest = f'{base}_{n}'
    os.makedirs(dest)
    for src in srcs:
        shutil.move(src, os.path.join(dest, os.path.basename(src)))
    print(f'archived {case}{t} d{delta} L{L} checkpoint ({reason}) -> {dest}',
          flush=True)
    return dest

def load_or_init_split(case, t, delta, L, trace_k=2):
    """Checkpointed split-task state.  Initial queue: E1 exact
    (descending, heavy end first) x E2 chunks."""
    os.makedirs(CKPT_DIR, exist_ok=True)
    path = _split_state_path(case, t, delta, L)
    if os.path.exists(path):
        try:
            st = json.load(open(path))
            # With reuse off a saved state that finished from the shared qcache (or only checked it) is
            # not trusted: it is set aside and the cell enumerates its own tree.
            distrust = not qcache_reuse.enabled() and bool(st.get('qcache_hit') or st.get('cache_checked'))
            # Backward-compatible version check: legacy v0.7 checkpoints without
            # enum_version default to 1 so live cluster progress is preserved.
            if not distrust and (st.get('case'), st.get('t'), st.get('delta'), st.get('L')) == \
                    (case, t, delta, L) and \
                    st.get('enum_version', 1) == ENUM_Q_VERSION and \
                    st.get('trace_k', trace_k) == trace_k and \
                    st.get('mode', _enum_q_mode(case, delta)) == _enum_q_mode(case, delta):
                try:
                    keep, exact = _sidecar_read(st)
                except SurvivorsLost as e:
                    # Lines the split state counts were lost (a power cut before the sidecar reached the disk).
                    # The pieces that found them are marked done, so resuming would finish the cell without them:
                    # start it fresh instead.
                    print(f'{case}{t} d{delta} L{L}: {e}; starting the cell fresh', flush=True)
                    reason = 'survivors_lost'
                else:
                    if not exact:       # drop lines of pieces that will run again, end the last line
                        _atomic_write(_surv_path(case, t, delta, L), ''.join(keep))
                    return st
            elif distrust:
                print(f'qcache_reuse_off {case}{t}.{delta}.{L}: the saved state finished from the shared '
                      'qcache; starting the cell fresh', flush=True)
                reason = 'qcache_reuse_off'
            else:
                reason = 'incompatible'
        except (ValueError, OSError, AttributeError):
            reason = 'unreadable'
        # Never delete in-flight state: move the split file, survivor sidecar
        # and Q parts aside so they can be inspected or resumed later, then
        # start the task fresh.  (Previously these were deleted, so bumping
        # ENUM_Q_VERSION would have wiped every live checkpoint on restart,
        # and an unreadable split file left stale survivors/parts behind to
        # be mixed into the fresh run.)
        _archive_split(case, t, delta, L, reason)
    elif os.path.exists(_surv_path(case, t, delta, L)) or os.path.exists(_parts_dir(case, t, delta, L)):
        # Survivors or Q parts with no split state (a move cut short): a fresh run appends after them, and the
        # result keeps the first surv_count lines, so old lines would push out new survivors. Set them aside.
        _archive_split(case, t, delta, L, 'orphan')
    ceil = ceiling(case, t, delta, L, trace_k=trace_k)
    e1max = _emax(t, L, ceil, 1) - 1  # E1/L < ceiling strictly
    # Elementary AM-GM lower bound: sum y_j >= t * (q_floor / L)^(1/t)
    # Note: for A1 (shared A1/B0 cache), use q_floor = 1 so cache stays valid for A1.
    q_floor = 2.0 if (case == 'B' and delta == 0) else 1.0
    e1min = max(1, int(math.ceil(t * L * ((q_floor / L) ** (1.0 / t)) - 1e-9)))
    if _a14x_split_on():
        exact = _a14x_e1min(t, L, int(q_floor))
        print(f'a14x_split {case}{t} d{delta} L{L}: first E_1 {e1min}, exact {exact}', flush=True)
        if exact < e1min:
            _a14x_note('e1min_lowered', f't={t} L={L}: {e1min} -> {exact}')
            e1min = exact
    # Pre-split E2 into ~8 chunks as well: timeout waste is sub_timeout
    # per split, so starting finer keeps waste << task time on heavy
    # tasks; empty chunks exit in milliseconds.
    # Order E1 with the empirical survivor sweet spot (F0 in [0.4, 2.0]) first,
    # followed by remaining E1 values descending — identical full partition.
    e2max = _emax(t, L, ceil, 2)
    geo = init_e2_geo_enabled()
    is_A = (case == 'A')
    def _e1_F0(e1_val):
        a1 = 2 * t * L - e1_val + (L if delta else 0)
        return 2.0 * a1 / (L * L) - (2.0 * (trace_k + 1) if is_A else 2.0 * trace_k) / L - 1.0
    all_e1 = list(range(e1max, e1min - 1, -1))
    sweet = [e1 for e1 in all_e1 if 0.4 <= _e1_F0(e1) <= 2.0]
    rest = [e1 for e1 in all_e1 if not (0.4 <= _e1_F0(e1) <= 2.0)]
    ordered_e1 = sweet + rest
    # S7: drop provably-empty specs via Maclaurin e2 <= C(t,2)*(e1/t)^2.
    queue = []
    for e1 in ordered_e1:
        e2cap = int(comb(t, 2) * e1 * e1 / (L * t * t)) + 1
        for lo, hi in e2_chunks(min(e2max, e2cap), e2max, geo=geo):
            queue.append([[e1, e1], [lo, hi], [1, None]])
    state = {'case': case, 't': t, 'delta': delta, 'L': L,
             'enum_version': ENUM_Q_VERSION, 'trace_k': trace_k,
             'mode': _enum_q_mode(case, delta),
             'queue': queue, 'subtasks_done': 0, 'splits': 0,
             'timeouts': 0, 'Q_count': 0, 'nodes_total': 0,
             'survivors': [], 'surv_count': 0,
             'dead_pisots': 0, 'valid_pisots': 0, 'pending_lll': 0,
             'stats': {'prefilter_rejected': 0, 'mod2_rejected': 0,
                       'exact_checked': 0},
             'elapsed': 0.0, 'complete': False, 'pending_atomic': []}
    _save_split(state)
    return state

def _save_split(state):
    _atomic_write(_split_state_path(state['case'], state['t'],
                                    state['delta'], state['L']),
                  json.dumps(state))

def process_one_subtask(case, t, delta, L, sub_timeout=120, trace_k=2):
    """Run ONE subtask (<= sub_timeout enum seconds).  Returns
    (status, state) with status in {'subtask_done','split','complete',
    'pending_atomic','cache_complete'}.  Never raises on timeout."""
    ceil = ceiling(case, t, delta, L, trace_k=trace_k)
    d = degree_d(case, t, delta)
    state = load_or_init_split(case, t, delta, L, trace_k=trace_k)
    if state['complete']:
        return 'complete', state
    # A1/B0 dedupe: complete Q-cache from the twin task -> filter only.
    # Which path B0 takes: if A1 (enum_q mode A1B0) completed on this node
    # before B0 started, B0 filters the shared qcache ('cache_complete',
    # qcache_hit=True).  Otherwise (A1 finished on another node, A1 capped, or
    # B0 already has standalone progress) B0 enumerates its own mode-B0 tree,
    # which prunes harder and yields the same survivors.  worker.py holds B0
    # back while A1 is in progress anywhere so the second case stays rare.
    qp = _qcache_path(t, L, ceil, mode='A1B0', trace_k=trace_k)
    if (case, delta) in (('A', 1), ('B', 0)) and \
            state['subtasks_done'] == 0 and state['Q_count'] == 0 and \
            os.path.exists(qp) and not state.get('cache_checked') and \
            not qcache_reuse.blocked(f'{case}{t}.{delta}.{L}', qp):
        lines = [ln for ln in open(qp).read().splitlines() if ln.strip()]
        t0 = time.time()
        # This checks a whole cell's Q lines in one go, often the longest
        # survivor check of all, so it saves its place and stops the same way.
        pdir = _parts_dir(case, t, delta, L)
        os.makedirs(pdir, exist_ok=True)
        prog = os.path.join(pdir, 'qcache.filter.jsonl')
        ident = dict(_check_settings(trace_k), qcache=os.path.basename(qp),
                     case=case, delta=delta)
        surv, stats, done, _ = filter_lines_resumable(
            case, t, delta, L, lines, prog, ident, trace_k=trace_k)
        if not done:
            # Nothing merged and nothing saved to the split state: the next
            # run takes the qcache path again and continues from `prog`.
            state['elapsed'] += time.time() - t0
            return 'paused', state
        state['cache_checked'] = True
        _append_survivors(state, surv)
        for k in stats: state['stats'][k] += stats[k]
        state['Q_count'] = len(lines)
        state['queue'] = []
        state['complete'] = True
        state['qcache_hit'] = True
        state['elapsed'] += time.time() - t0
        _save_split(state)
        try:
            os.remove(prog)
        except OSError:
            pass
        return 'cache_complete', state
    if not state['queue']:
        if state.get('pending_atomic'):
            # Re-queue timed-out atomic subtasks with escalated timeout;
            # NEVER mark a task complete while pending_atomic is non-empty!
            state['atomic_round'] = state.get('atomic_round', 0) + 1
            state['queue'] = state['pending_atomic']
            state['pending_atomic'] = []
            _save_split(state)
        else:
            state['complete'] = True
            _save_split(state)
            return 'complete', state
    spec = state['queue'].pop(0)
    eff_timeout = sub_timeout * (2 ** min(state.get('atomic_round', 0), 4))
    mode = _enum_q_mode(case, delta)
    t0 = time.time()
    try:
        lines, stderr, nodes, _rc = _run_enum_q(
            t, L, ceil, eff_timeout, spec, mode=mode, trace_k=trace_k,
            **_heartbeat_name(case, t, delta, L, spec))
    except (EnumTimeout, EnumError):
        state['timeouts'] += 1
        state['elapsed'] += time.time() - t0
        children = None if _spec_resume(spec) else _split_spec(_spec_ranges(spec), t, L, ceil)
        if children is None:
            # Atomic or mid-resume spec timed out: record pending and retry on
            # next atomic_round with doubled timeout (preserves exact cursor).
            state['pending_atomic'].append(spec)
            _save_split(state)
            return 'pending_atomic', state
        state['splits'] += 1
        state['queue'] = children + state['queue']
        _save_split(state)
        return 'split', state
    # success: persist Q part (for A1->B0 cache), filter, aggregate
    pdir = _parts_dir(case, t, delta, L)
    os.makedirs(pdir, exist_ok=True)
    tag = hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:16]
    _atomic_write(os.path.join(pdir, tag + '.txt'),
                  '\n'.join(lines) + ('\n' if lines else ''))
    surv, stats = filter_lines(case, t, delta, L, lines, trace_k=trace_k)
    _append_survivors(state, surv)
    for k in stats: state['stats'][k] += stats[k]
    state['Q_count'] += len(lines)
    merge_research_counters(state, research_counter_fields(stderr).get('research_counters'))
    state['nodes_total'] += nodes
    state['elapsed'] += time.time() - t0
    if _rc:
        state['queue'][0:0] = _continue_specs(spec, _rc, t, L, ceil)
        _save_split(state)
        return 'resumed', state
    state['subtasks_done'] += 1
    if not state['queue'] and not state['pending_atomic'] and not state.get('pending_checks'):
        state['complete'] = True
        _assemble_qcache(case, t, delta, L, trace_k=trace_k)
    _save_split(state)
    return ('complete' if state['complete'] else 'subtask_done'), state


def run_spec_isolated(case, t, delta, L, spec, eff_timeout, trace_k=2):
    """Run one prefix-spec subtask without mutating split state (safe to run concurrently).
    Returns dict with status 'done' or 'timeout' plus results."""
    ceil = ceiling(case, t, delta, L, trace_k=trace_k)
    mode = _enum_q_mode(case, delta)
    t0 = time.time()
    c0 = time.perf_counter()
    pdir = _parts_dir(case, t, delta, L)
    tag = _spec_tag(spec)
    # Same piece, same search settings: a saved search result can stand in for
    # running enum_q again (the piece was stopped during its survivor check).
    ident = dict(_check_settings(trace_k), spec=spec, mode=mode, ceil=str(ceil),
                 enum_q_version=ENUM_Q_VERSION)
    saved = _saved_enum(pdir, tag, ident)
    # 'phases' is measurement only (read by worker.py's shadow ledger); it is
    # never merged into split state or the results ledger.
    if saved is not None:
        lines, stderr, nodes, resume_cursor = saved
        c1 = c2 = time.perf_counter()
    else:
        try:
            lines, stderr, nodes, resume_cursor = _run_enum_q(
                t, L, ceil, eff_timeout, spec, mode=mode, trace_k=trace_k,
                **_heartbeat_name(case, t, delta, L, spec))
        except EnumTimeout:
            return {'status': 'timeout', 'spec': spec, 'elapsed': time.time() - t0,
                    'phases': {'enum_sec': time.perf_counter() - c0,
                               't_end': time.time()}}
        except EnumError as e:
            return {'status': 'error', 'spec': spec, 'elapsed': time.time() - t0,
                    'error': repr(e),
                    'phases': {'enum_sec': time.perf_counter() - c0,
                               't_end': time.time()}}
        c1 = time.perf_counter()
        os.makedirs(pdir, exist_ok=True)
        _atomic_write(os.path.join(pdir, tag + '.txt'),
                      '\n'.join(lines) + ('\n' if lines else ''))
        # Written after the Q lines, so its presence means they are complete.
        _atomic_write(_enum_meta_path(pdir, tag), json.dumps(
            {'ident': ident, 'Q_count': len(lines), 'nodes': nodes,
             'resume_cursor': resume_cursor, 'stderr': stderr[-4000:]}))
        c2 = time.perf_counter()
    phases = {'enum_sec': c1 - c0, 'qparts_sec': c2 - c1}
    surv, stats, done, filter_from = filter_lines_resumable(
        case, t, delta, L, lines, _filter_progress_path(pdir, tag), ident,
        trace_k=trace_k, timing=phases)
    phases['filter_sec'] = time.perf_counter() - c2
    phases['t_end'] = time.time()
    resumed = {**({'enum_reused': True} if saved is not None else {}),
               **({'filter_from': filter_from} if filter_from else {})}
    if not done:
        # Stopped between two lines; everything checked so far is saved.  The
        # piece stays queued and its next run continues from here.
        return {'status': 'paused', 'spec': spec, 'Q_count': len(lines),
                'elapsed': time.time() - t0, 'phases': phases, **resumed}
    return {
        **research_counter_fields(stderr),
        **resumed,
        'status': 'resumed' if resume_cursor else 'done',
        'resume_cursor': resume_cursor,
        'spec': spec,
        'Q_count': len(lines),
        'nodes': nodes,
        'survivors': surv,
        'stats': stats,
        'elapsed': time.time() - t0,
        'phases': phases,
    }


def run_enum_only(case, t, delta, L, spec, eff_timeout, trace_k=2):
    """Run only the enum_q search phase for one spec (Flowline 2/4).

    Persists the Q lines to <pdir>/<tag>.txt and returns immediately with the
    resume_cursor so the worker can publish leftover children without waiting
    for filter_lines, and distribute candidate lines across cores in chunks."""
    ceil = ceiling(case, t, delta, L, trace_k=trace_k)
    mode = _enum_q_mode(case, delta)
    t0 = time.time()
    c0 = time.perf_counter()
    pdir = _parts_dir(case, t, delta, L)
    tag = _spec_tag(spec)
    ident = dict(_check_settings(trace_k), spec=spec, mode=mode, ceil=str(ceil),
                 enum_q_version=ENUM_Q_VERSION)
    saved = _saved_enum(pdir, tag, ident)
    if saved is not None:
        lines, stderr, nodes, resume_cursor = saved
        c1 = c2 = time.perf_counter()
    else:
        try:
            lines, stderr, nodes, resume_cursor = _run_enum_q(
                t, L, ceil, eff_timeout, spec, mode=mode, trace_k=trace_k)
        except EnumTimeout:
            return {'status': 'timeout', 'spec': spec, 'tag': tag,
                    'elapsed': time.time() - t0,
                    'phases': {'enum_sec': time.perf_counter() - c0,
                               't_end': time.time()}}
        except EnumError as e:
            return {'status': 'error', 'spec': spec, 'tag': tag,
                    'elapsed': time.time() - t0, 'error': repr(e),
                    'phases': {'enum_sec': time.perf_counter() - c0,
                               't_end': time.time()}}
        c1 = time.perf_counter()
        os.makedirs(pdir, exist_ok=True)
        _atomic_write(os.path.join(pdir, tag + '.txt'),
                      '\n'.join(lines) + ('\n' if lines else ''))
        _atomic_write(_enum_meta_path(pdir, tag), json.dumps(
            {'ident': ident, 'Q_count': len(lines), 'nodes': nodes,
             'resume_cursor': resume_cursor, 'stderr': stderr[-4000:]}))
        c2 = time.perf_counter()
    phases = {'enum_sec': c1 - c0, 'qparts_sec': c2 - c1, 't_end': time.time()}
    resumed = {'enum_reused': True} if saved is not None else {}
    return {
        **research_counter_fields(stderr),
        **resumed,
        'status': 'resumed' if resume_cursor else 'done',
        'resume_cursor': resume_cursor,
        'spec': spec,
        'tag': tag,
        'Q_count': len(lines),
        'nodes': nodes,
        'elapsed': time.time() - t0,
        'phases': phases,
    }


def run_check_chunk_isolated(case, t, delta, L, tag, start, end, trace_k=2):
    """Filter slice [start:end] of saved Q lines <pdir>/<tag>.txt (Flowline 2/4)."""
    t0 = time.time()
    c0 = time.perf_counter()
    pdir = _parts_dir(case, t, delta, L)
    qpath = os.path.join(pdir, tag + '.txt')
    with open(qpath) as f:
        all_lines = [ln for ln in f.read().splitlines() if ln.strip()]
    chunk_lines = all_lines[start:end]
    phases = {}
    surv, stats, nxt = _filter_from(
        case, t, delta, L, chunk_lines, trace_k=trace_k,
        timing=phases, should_stop=_stop_requested)
    phases['filter_sec'] = time.perf_counter() - c0
    phases['t_end'] = time.time()
    if nxt < len(chunk_lines):
        return {
            'status': 'paused',
            'tag': tag, 'start': start, 'end': end,
            'Q_count': len(chunk_lines),
            'elapsed': time.time() - t0,
            'phases': phases,
        }
    return {
        'status': 'done',
        'tag': tag, 'start': start, 'end': end,
        'Q_count': len(chunk_lines),
        'survivors': surv,
        'stats': stats,
        'elapsed': time.time() - t0,
        'phases': phases,
    }


def apply_enum_outcome(state, outcome, trace_k=2, chunk_lines=256, fanout=0):
    """Merge a completed run_enum_only outcome into `state` and checkpoint atomically.

    Publishes _continue_specs children immediately on 'resumed' (Cause 2 fix) and
    queues candidate Q lines into state['pending_checks'] in slices of chunk_lines
    (Cause 3 fix).  Marks state['complete'] only when queue, pending_atomic and
    pending_checks are all empty."""
    case, t, delta, L = state['case'], state['t'], state['delta'], state['L']
    ceil = ceiling(case, t, delta, L, trace_k=trace_k)
    spec = outcome['spec']
    try:
        state['queue'].remove(spec)
    except ValueError:
        pass
    state['elapsed'] += outcome['elapsed']
    if outcome['status'] in ('timeout', 'error'):
        if outcome['status'] == 'error':
            state['enum_errors'] = state.get('enum_errors', 0) + 1
        state['timeouts'] += 1
        children = None if _spec_resume(spec) else _split_spec(_spec_ranges(spec), t, L, ceil)
        if children is None:
            state['pending_atomic'].append(spec)
            _save_split(state)
            return 'pending_atomic', state
        state['splits'] += 1
        state['queue'] = children + state['queue']
        _save_split(state)
        return 'split', state
    merge_research_counters(state, outcome.get('research_counters'))
    state['nodes_total'] += outcome['nodes']
    q_count = int(outcome.get('Q_count', 0))
    tag = outcome['tag']
    chunk_lines = max(1, int(chunk_lines or 256))
    new_chunks = []
    if q_count > 0:
        for i in range(0, q_count, chunk_lines):
            new_chunks.append({'tag': tag, 'start': i, 'end': min(i + chunk_lines, q_count)})
        state.setdefault('pending_checks', []).extend(new_chunks)
    if outcome['status'] == 'resumed':
        kids = _continue_specs(spec, outcome['resume_cursor'], t, L, ceil)
        if fanout:
            kids, made = fan_out_children(kids, t, L, ceil, fanout)
            if made:
                outcome['fanout_splits'] = made
        state['queue'][0:0] = kids
        _save_split(state)
        if not new_chunks:
            clear_saved_check(case, t, delta, L, spec)
        return 'resumed', state
    state['subtasks_done'] += 1
    if not state['queue'] and not state['pending_atomic'] and not state.get('pending_checks'):
        state['complete'] = True
        _assemble_qcache(case, t, delta, L, trace_k=trace_k)
    _save_split(state)
    if not new_chunks:
        clear_saved_check(case, t, delta, L, spec)
    return ('complete' if state['complete'] else 'subtask_done'), state


def apply_check_chunk_outcome(state, chunk, outcome, trace_k=2):
    """Merge a completed run_check_chunk_isolated outcome into `state` atomically."""
    case, t, delta, L = state['case'], state['t'], state['delta'], state['L']
    state['elapsed'] += outcome['elapsed']
    if outcome['status'] == 'paused':
        _save_split(state)
        return 'paused', state
    pending = state.setdefault('pending_checks', [])
    try:
        pending.remove(chunk)
    except ValueError:
        pass
    _append_survivors(state, outcome['survivors'])
    for k in outcome['stats']:
        state['stats'][k] += outcome['stats'][k]
    state['Q_count'] += outcome['Q_count']
    tag = chunk['tag']
    still_has_tag = any(c.get('tag') == tag for c in pending)
    if not state['queue'] and not state['pending_atomic'] and not pending:
        state['complete'] = True
        _assemble_qcache(case, t, delta, L, trace_k=trace_k)
    _save_split(state)
    if not still_has_tag:
        _clear_saved_tag(case, t, delta, L, tag)
    return ('complete' if state['complete'] else 'chunk_done'), state



def fan_out_children(children, t, L, ceil, budget, depth=None):
    """Halve the last plain range child of _continue_specs breadth-first up to
    `budget` times in memory, returning (new_children, splits_made).

    Preserves exact disjoint coverage: each _split_spec call replaces one plain
    range spec with two disjoint halves whose union equals it.  The resume spec
    and nearer sibling ranges are left untouched.  budget <= 0 is a no-op."""
    budget = int(budget or 0)
    out = list(children)
    if budget <= 0 or not out:
        return out, 0
    plain_idx = [i for i, c in enumerate(out) if not _spec_resume(c)]
    if not plain_idx:
        return out, 0
    idx = plain_idx[-1]
    queue = [out[idx]]
    atomic = []
    made = 0
    while queue and made < budget:
        spec = queue.pop(0)
        halves = _split_spec(_spec_ranges(spec), t, L, ceil, depth=depth)
        if not halves:
            atomic.append(spec)
            continue
        made += 1
        queue.extend(halves)
    if made == 0:
        return out, 0
    return out[:idx] + atomic + queue + out[idx + 1:], made


def apply_spec_outcome(state, outcome, trace_k=2, fanout=0):
    """Merge a completed run_spec_isolated outcome into `state` and checkpoint atomically.
    Crash-safe: specs stay in state['queue'] on disk until completed or split."""
    case, t, delta, L = state['case'], state['t'], state['delta'], state['L']
    ceil = ceiling(case, t, delta, L, trace_k=trace_k)
    spec = outcome['spec']
    if outcome['status'] == 'paused':
        # Stopped mid survivor check: nothing to merge yet.  The spec stays
        # queued; its saved search and check progress are picked up next time.
        state['elapsed'] += outcome['elapsed']
        _save_split(state)
        return 'paused', state
    # Remove the completed/timed-out spec from state['queue']
    try:
        state['queue'].remove(spec)
    except ValueError:
        pass
    state['elapsed'] += outcome['elapsed']
    if outcome['status'] in ('timeout', 'error'):
        if outcome['status'] == 'error':
            state['enum_errors'] = state.get('enum_errors', 0) + 1
        state['timeouts'] += 1
        children = None if _spec_resume(spec) else _split_spec(_spec_ranges(spec), t, L, ceil)
        if children is None:
            state['pending_atomic'].append(spec)
            _save_split(state)
            return 'pending_atomic', state
        state['splits'] += 1
        state['queue'] = children + state['queue']
        _save_split(state)
        return 'split', state
    _append_survivors(state, outcome['survivors'])
    for k in outcome['stats']:
        state['stats'][k] += outcome['stats'][k]
    state['Q_count'] += outcome['Q_count']
    merge_research_counters(state, outcome.get('research_counters'))
    state['nodes_total'] += outcome['nodes']
    if outcome['status'] == 'resumed':
        # Zero-waste frontier resume: keep all Q/nodes/survivors and continue
        # at the front of the queue.  The remainder is fanned out into
        # disjoint specs (one resume spec + sibling ranges) so idle workers
        # can take part of it instead of waiting for a serial resume chain.
        kids = _continue_specs(spec, outcome['resume_cursor'], t, L, ceil)
        if fanout > 0:
            kids, made = fan_out_children(kids, t, L, ceil, fanout)
            if made:
                outcome['fanout_splits'] = made
        state['queue'][0:0] = kids
        _save_split(state)
        # Only after the merge is saved: a crash before this line reruns
        # nothing, as the spec has already left the saved queue.
        clear_saved_check(case, t, delta, L, spec)
        return 'resumed', state
    state['subtasks_done'] += 1
    if not state['queue'] and not state['pending_atomic'] and not state.get('pending_checks'):
        state['complete'] = True
        _assemble_qcache(case, t, delta, L, trace_k=trace_k)
    _save_split(state)
    clear_saved_check(case, t, delta, L, spec)
    return ('complete' if state['complete'] else 'subtask_done'), state

def _assemble_qcache(case, t, delta, L, trace_k=2):
    """Concatenate subtask Q parts into the shared A1/B0 qcache."""
    ceil = ceiling(case, t, delta, L, trace_k=trace_k)
    pdir = _parts_dir(case, t, delta, L)
    if not os.path.isdir(pdir):
        return
    lines = []
    for fn in sorted(os.listdir(pdir)):
        if fn.endswith('.txt'):
            lines += [ln for ln in open(os.path.join(pdir, fn))
                      .read().splitlines() if ln.strip()]
    cache_mode = 'A1B0' if (case, delta) == ('A', 1) else _enum_q_mode(case, delta)
    _atomic_write(_qcache_path(t, L, ceil, mode=cache_mode, trace_k=trace_k),
                  '\n'.join(lines) + ('\n' if lines else ''))

def split_result(state, trace_k=2):
    """Result row in the legacy run_case format + split diagnostics.

    Every FOUND or unresolved row saved for the cell is in it, also from the progress of a piece that
    was split after a restart: its children never open the parent's file. Raises OSError if a saved file
    cannot be read; the cell must then not be stored or cleaned up."""
    case, t, delta, L = state['case'], state['t'], state['delta'], state['L']
    survivors, saved = _load_all_survivors(state), saved_evidence(case, t, delta, L)
    if saved:
        survivors = evidence.reconcile(survivors, saved, append=True)
    row = _split_row(state, case, t, delta, L, survivors, trace_k)
    research = research_row_fields(state)
    if research:            # a research switch on, or a cube-pair cut fault (CUBE_PAIR_CUT_FAULTS)
        row.update(research)
        row['stderr'] += ' research: ' + ' '.join(
            f'{n}={v}' for n, v in research['research_counters'].items())
        fault = cube_pair_fault_text(research['research_counters'])
        if fault:
            row['stderr'] += ' CUBE_PAIR_FAULT' + fault
    return row


def _split_row(state, case, t, delta, L, survivors, trace_k):
    return {'case': case, 't': t, 'delta': delta, 'L': L,
            'd': degree_d(case, t, delta),
            'ceiling': float(ceiling(case, t, delta, L, trace_k=trace_k)),
            'Q_count': state['Q_count'],
            'survivors': survivors,
            'stderr': (f"split subtasks_done={state['subtasks_done']} "
                       f"splits={state['splits']} "
                       f"timeouts={state['timeouts']} "
                       f"nodes_total={state['nodes_total']}"),
            'elapsed': state['elapsed'], 'stats': state['stats'],
            'resumed_from': 0,
            'qcache_hit': bool(state.get('qcache_hit')),
            **qcache_reuse.row_fields(),
            'split': {'subtasks_done': state['subtasks_done'],
                      'splits': state['splits'],
                      'timeouts': state['timeouts'],
                      'nodes_total': state['nodes_total']}}

def cleanup_split(case, t, delta, L):
    # Called once the cell's result is recorded, so all saved evidence is in it (split_result).
    for p in [_split_state_path(case, t, delta, L), _surv_path(case, t, delta, L), _kept_path(case, t, delta, L)]:
        try: os.remove(p)
        except OSError: pass
    shutil.rmtree(_parts_dir(case, t, delta, L), ignore_errors=True)


if __name__ == '__main__':
    import sys
    tmax = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    results = []
    for case in 'AB':
        for t in range(1, tmax + 1):
            for delta in (0, 1):
                for L in range(2, 30):
                    r = run_case(case, t, delta, L, timeout=60,
                                 checkpoint=False)
                    if r is None:
                        continue
                    print(case, 't', t, 'delta', delta, 'L', L, 'd', r['d'],
                          'ceil', r['ceiling'], 'Q', r['Q_count'],
                          'surv', len(r['survivors']), r['stats'],
                          f"{r['elapsed']:.2f}s", flush=True)
                    results.append(r)
    json.dump(results, open(os.path.join(BASE, 'stage2_pilot.json'), 'w'), indent=1)
