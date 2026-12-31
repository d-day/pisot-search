#!/usr/bin/env python3
"""Test-shortening loop: pick slow test files, ask Fable to shorten them, gate the answer mechanically.

Run by .github/workflows/shorten-tests.yml after a finished `tests` run on main.  Docs: docs/TEST_SHORTENING.md.
Standard library only.  Subcommands, in the order the workflow runs them:

  select   rank test files by recorded CI seconds, take the top 10 not yet processed, rank them by
           how approachable they look and say why                -> JSON + Markdown
  profile  free pre-check in CI: time each test and its sleeps; skip files whose time cannot be cut,
           keep the first 2 that pass, and note their slow tests (no model, no token)
  propose  one model call per picked file, through the Message Batches API (half price) by default;
           counts tokens and dollars; refuses past the budget gate
  gate     the mechanical checks on one proposal: tests pass, assertion inventory not smaller,
           mutants that the original kills are killed by the shortened file, measured seconds
  record   fold results into checks/shorten_ledger.json (spend per file, status, seconds)
  report   the pull request body for one accepted file

Money: nothing here spends past HARD_CAP_USD in total.  Past the `approved_usd` line in the ledger
(5.0 until Drew raises it in a pull request) `propose` stops and asks.
"""
import argparse
import ast
import collections
import datetime as dt
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
LEDGER = os.path.join(HERE, 'shorten_ledger.json')
WEIGHTS = os.path.join(HERE, 'shard_weights.json')
EXCLUDED = os.path.join(HERE, 'shorten_excluded.json')

MODEL = 'claude-fable-5-2'     # default; the ledger's `model` switches to another entry of PRICES
API_URL = 'https://api.anthropic.com/v1/messages'
BATCH_URL = 'https://api.anthropic.com/v1/messages/batches'
API_VERSION = '2026-10-21'
HARD_CAP_USD = 30.0
DEFAULT_APPROVED_USD = 5.0
MAX_OUT_TOKENS = 64000        # Fable always thinks; thinking counts as output and needs room (streamed)
GUARDED_CHARS = 30000          # at most this much imported code goes into one prompt
MAX_VOID_CALLS = 2             # a file whose answer was cut off this many times is recorded as rejected
PRICE_IN, PRICE_OUT = 8.0, 40.0  # USD per million tokens, claude-fable-5-2 list price (2026-12); repository variables override
# The models the ledger's `model` may name, with list prices in USD per million tokens (in, out), 2026-12.
PRICES = {'claude-fable-5-2': (PRICE_IN, PRICE_OUT), 'claude-opus-5-6': (4.0, 20.0)}
EFFORT = 'high'               # default; the ledger's `effort` may be 'high' or 'medium'
EFFORTS = ('high', 'medium')
BATCH = True                   # default; the ledger's `batch` sends calls through the Message Batches API
BATCH_DISCOUNT = 0.5           # batched requests cost half, input and output
BATCH_POLL_S = 60
BATCH_MAX_WAIT_S = 5 * 3600    # the propose job gives up after this; the batch id is in proposals/batch.txt
PRECHECK = True                # default; the ledger's `precheck` turns the free CI pre-check on or off
NOTIFY_TITLE = 'shorten-tests'  # every Bark notice of this loop has this title, so they stack as one group
SLOW_SHARE = 0.8               # the prompt shows the slowest tests that make up this share of the file's time ...
SLOW_MAX = 15                  # ... but at most this many; the other tests are shown as one-line stubs
CHARS_PER_TOKEN = 3.0          # pessimistic, for the worst-case cost before a call
TOP_N = 10                     # n: how many of the slowest unprocessed files to look at (ledger `top_n` overrides)
PICK_M = 2                     # m: how many of those to send to Fable per batch (ledger `pick_m` overrides)
MIN_SAVING = 0.25              # accept bar: a shortening must save at least this share of its runtime (ledger `min_saving`)
MIN_SAVED_S = 5.0              # ... and at least this many measured seconds (ledger `min_saved_s`)
HALT_SAVING = 0.10             # stop rule: a batch where no file saves this much halts the loop
TUNE_ENABLED = True            # self-tuning: Fable proposes new loop settings as a pull request (ledger `tune_enabled`)
TUNE_EVERY_FILES = 6           # ... once this many more files are in the ledger since the last tune (ledger `tune_every_files`)
# What a tune may change, and within what range.  Budget, hard cap and the gate checks are never tunable.
TUNABLE = {'top_n': (2, 50, int), 'pick_m': (1, 5, int), 'min_saving': (0.10, 0.90, float), 'min_saved_s': (1.0, 120.0, float)}
MUTANTS_WANTED = 3
MUTANT_ATTEMPTS = 12

HEX64 = re.compile(r'\b[0-9a-f]{64}\b')


# ----------------------------------------------------------------------------- ledger

def load_ledger(path=None):
    path = path or LEDGER
    if not os.path.exists(path):
        return {'approved_usd': DEFAULT_APPROVED_USD, 'top_n': TOP_N, 'pick_m': PICK_M, 'min_saving': MIN_SAVING,
                'min_saved_s': MIN_SAVED_S, 'tune_enabled': TUNE_ENABLED, 'tune_every_files': TUNE_EVERY_FILES,
                'tuned_at_files': 0, 'halted': '', 'model': MODEL, 'effort': EFFORT, 'batch': BATCH,
                'precheck': PRECHECK, 'entries': {}, 'tunes': [], 'void_calls': []}
    with open(path, encoding='utf-8') as f:
        d = json.load(f)
    d.setdefault('approved_usd', DEFAULT_APPROVED_USD)
    d.setdefault('top_n', TOP_N)
    d.setdefault('pick_m', PICK_M)
    d.setdefault('min_saving', MIN_SAVING)
    d.setdefault('min_saved_s', MIN_SAVED_S)
    d.setdefault('tune_enabled', TUNE_ENABLED)
    d.setdefault('tune_every_files', TUNE_EVERY_FILES)
    d.setdefault('tuned_at_files', 0)
    d.setdefault('halted', '')
    d.setdefault('model', MODEL)
    d.setdefault('effort', EFFORT)
    d.setdefault('batch', BATCH)
    d.setdefault('precheck', PRECHECK)
    d.setdefault('entries', {})
    d.setdefault('tunes', [])
    d.setdefault('void_calls', [])
    return d


def save_ledger(d, path=None):
    """One entry per line, so two pull requests that add different files do not conflict."""
    lines = ['{', '"approved_usd": %s,' % json.dumps(d['approved_usd']),
             '"top_n": %s,' % json.dumps(d.get('top_n', TOP_N)), '"pick_m": %s,' % json.dumps(d.get('pick_m', PICK_M)),
             '"min_saving": %s,' % json.dumps(d.get('min_saving', MIN_SAVING)),
             '"min_saved_s": %s,' % json.dumps(d.get('min_saved_s', MIN_SAVED_S)),
             '"tune_enabled": %s,' % json.dumps(d.get('tune_enabled', TUNE_ENABLED)),
             '"tune_every_files": %s,' % json.dumps(d.get('tune_every_files', TUNE_EVERY_FILES)),
             '"tuned_at_files": %s,' % json.dumps(d.get('tuned_at_files', 0)),
             '"halted": %s,' % json.dumps(d['halted']),
             '"model": %s,' % json.dumps(d.get('model', MODEL)),
             '"effort": %s,' % json.dumps(d.get('effort', EFFORT)),
             '"batch": %s,' % json.dumps(d.get('batch', BATCH)),
             '"precheck": %s,' % json.dumps(d.get('precheck', PRECHECK)),
             '"entries": {']
    items = sorted(d['entries'].items())
    for i, (k, v) in enumerate(items):
        lines.append('%s: %s%s' % (json.dumps(k), json.dumps(v, sort_keys=True), ',' if i < len(items) - 1 else ''))
    lines += ['},', '"tunes": [']
    tunes = d.get('tunes', [])
    for i, t in enumerate(tunes):
        lines.append('%s%s' % (json.dumps(t, sort_keys=True), ',' if i < len(tunes) - 1 else ''))
    lines += ['],', '"void_calls": [']
    voids = d.get('void_calls', [])
    for i, t in enumerate(voids):
        lines.append('%s%s' % (json.dumps(t, sort_keys=True), ',' if i < len(voids) - 1 else ''))
    lines += [']', '}']
    with open(path or LEDGER, 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(lines) + '\n')


def total_spend(ledger):
    """Every dollar the loop has spent: shortening calls, tuning calls and calls whose answer was cut off."""
    return round(sum(e.get('usd', 0.0) for e in ledger['entries'].values())
                 + sum(t.get('usd', 0.0) for t in ledger.get('tunes', []))
                 + sum(v.get('usd', 0.0) for v in ledger.get('void_calls', [])), 6)


def tune_due(ledger):
    """True when enough new files are in the ledger since the last tune, and tuning is on."""
    return bool(ledger.get('tune_enabled', TUNE_ENABLED)) and \
        files_tried(ledger) - int(ledger.get('tuned_at_files', 0)) >= int(ledger.get('tune_every_files', TUNE_EVERY_FILES))


def files_tried(ledger):
    """Ledger files a model call was spent on: files the free pre-check skipped do not count."""
    return sum(1 for e in ledger['entries'].values() if e.get('status') != 'skipped')


# ----------------------------------------------------------------------------- selection

def label_file(label):
    """`analysis.test_x [2/4]` and `analysis/test_x.py` both name analysis/test_x.py."""
    label = re.sub(r'\s*\[\d+/\d+\]$', '', label)
    if label.endswith('.py'):
        return label.replace('\\', '/')
    return label.replace('.', '/') + '.py'


def seconds_by_file(weights):
    out = collections.defaultdict(float)
    for label, sec in weights.items():
        out[label_file(label)] += float(sec)
    return dict(out)


def excluded_files(repo=REPO):
    p = os.path.join(repo, 'checks', 'shorten_excluded.json')
    if not os.path.exists(p):
        return {}
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def _is_assertion(node):
    if isinstance(node, ast.Assert):
        return 'assert'
    if isinstance(node, ast.Call):
        f = node.func
        name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ''
        if name.startswith('assert') or name in ('fail', 'raises'):
            return name
    return ''


def _own_nodes(fn):
    """Nodes of one function, not those of functions nested inside it."""
    stack = list(ast.iter_child_nodes(fn))
    while stack:
        n = stack.pop()
        yield n
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            stack.extend(ast.iter_child_nodes(n))


def _functions(tree):
    """(qualified name, node) for every function, classes included in the name."""
    def walk(node, prefix):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)):
                q = prefix + ch.name
                yield q, ch
                yield from walk(ch, q + '.')
            elif isinstance(ch, ast.ClassDef):
                yield from walk(ch, prefix + ch.name + '.')
    yield from walk(tree, '')


def signals(src):
    """What makes a test file easy to shorten without weakening it, counted from its source."""
    tree = ast.parse(src)
    sleeps = polls = big = 0
    assertions = []
    stmts = collections.defaultdict(set)     # statement shape -> test functions that repeat it
    for q, fn in _functions(tree):
        for n in _own_nodes(fn):
            if isinstance(n, ast.Call):
                f = n.func
                name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ''
                if name == 'sleep':
                    sleeps += 1
                if name == 'range' and any(isinstance(a, ast.Constant) and isinstance(a.value, int)
                                           and a.value >= 1000 for a in n.args):
                    big += 1
            if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mult) and any(
                    isinstance(a, ast.Constant) and isinstance(a.value, int) and a.value >= 1000
                    for a in (n.left, n.right)):
                big += 1
            if isinstance(n, ast.While) and any(
                    isinstance(m, ast.Call) and getattr(m.func, 'attr', getattr(m.func, 'id', '')) in ('sleep', 'time', 'monotonic')
                    for m in ast.walk(n)):
                polls += 1
            if isinstance(n, (ast.Assert, ast.Expr)):
                inner = n if isinstance(n, ast.Assert) else n.value
                if _is_assertion(inner):
                    assertions.append(ast.dump(inner))
            if isinstance(n, (ast.Assign, ast.Expr)) and any(isinstance(m, ast.Call) for m in ast.walk(n)) \
                    and not (isinstance(n, ast.Expr) and _is_assertion(n.value)):
                stmts[ast.dump(n)].add(q)
    dup_asserts = len(assertions) - len(set(assertions))
    dup_fixtures = sum(len(v) - 1 for v in stmts.values() if len(v) > 1)
    return {'sleeps': sleeps, 'polls': polls, 'big_inputs': big, 'dup_asserts': dup_asserts,
            'dup_fixtures': dup_fixtures}


def score(sig):
    """Each signal is capped at 10 so one noisy count (repeated statements in a big file) cannot outvote sleeps."""
    c = lambda k: min(sig[k], 10)
    return 3 * c('sleeps') + 3 * c('polls') + 2 * c('big_inputs') + c('dup_asserts') + c('dup_fixtures')


def why(sig):
    names = {'sleeps': 'sleep calls', 'polls': 'polling loops', 'big_inputs': 'oversized inputs (range or repeat of 1000 or more)',
             'dup_asserts': 'duplicated assertions', 'dup_fixtures': 'fixture statements repeated across tests'}
    parts = ['%d %s' % (sig[k], names[k]) for k in names if sig[k]]
    return ', '.join(parts) if parts else 'no strong signal; chosen for its CI seconds alone'


def select(repo=REPO, ledger=None, weights=None, top_n=None, pick_m=None):
    """Look at the `top_n` slowest unprocessed files and pick the `pick_m` easiest to shorten.
    Both come from the ledger unless given here."""
    ledger = ledger if ledger is not None else load_ledger()
    top_n = int(top_n if top_n is not None else ledger.get('top_n', TOP_N))
    pick_m = int(pick_m if pick_m is not None else ledger.get('pick_m', PICK_M))
    if not 1 <= pick_m <= top_n:
        raise ValueError('need 1 <= pick_m <= top_n, got pick_m=%d top_n=%d' % (pick_m, top_n))
    if weights is None:
        with open(os.path.join(repo, 'checks', 'shard_weights.json'), encoding='utf-8') as f:
            weights = json.load(f)
    out = {'files': [], 'candidates': [], 'considered': [], 'skipped': {}, 'stop_reason': '', 'spent_usd': total_spend(ledger),
           'top_n': top_n, 'pick_m': pick_m, 'tune_due': False}
    if ledger['halted']:
        out['stop_reason'] = 'halted: ' + ledger['halted']
        return out
    if out['spent_usd'] >= ledger['approved_usd']:
        out['stop_reason'] = 'spend %.2f USD reached the approved line %.2f USD; Drew raises approved_usd in checks/shorten_ledger.json' % (
            out['spent_usd'], ledger['approved_usd'])
        return out
    if tune_due(ledger):
        # This run tunes instead of shortening: one budget check, and the tune pull request holds back the
        # next batch (select waits while a shorten/* pull request is open), so new settings apply to it.
        out['tune_due'] = True
        return out
    excl = excluded_files(repo)
    ranked = sorted(seconds_by_file(weights).items(), key=lambda kv: -kv[1])
    cands = []
    for path, sec in ranked:
        full = os.path.join(repo, path)
        if path in ledger['entries']:
            continue                                  # processed already: never re-attacked
        if path in excl:
            out['skipped'][path] = excl[path]
        elif not path.endswith('.py') or not os.path.isfile(full):
            out['skipped'][path] = 'not a Python file on disk'
        else:
            with open(full, encoding='utf-8') as f:
                src = f.read()
            if HEX64.search(src):
                out['skipped'][path] = 'pins a hash (64 hex digits in the file): immutable-artifact test'
            else:
                cands.append((path, sec, src))
        if len(cands) >= top_n:
            break
    scored = []
    for path, sec, src in cands:
        sig = signals(src)
        scored.append({'path': path, 'seconds': round(sec, 1), 'score': score(sig), 'signals': sig, 'why': why(sig)})
    out['considered'] = scored
    out['candidates'] = sorted(scored, key=lambda r: (-r['score'], -r['seconds']))
    out['files'] = out['candidates'][:pick_m]
    return out


# ----------------------------------------------------------------------------- assertion inventory

def inventory(src):
    """{function: {assertion kind: count}} for every function in the file."""
    inv = {}
    for q, fn in _functions(ast.parse(src)):
        c = collections.Counter(k for n in _own_nodes(fn) for k in [_is_assertion(n)] if k)
        inv[q] = dict(c)
    return inv


def inventory_diff(old_src, new_src):
    """(problems, notes): a missing function or a smaller count of any assertion kind is a problem."""
    old, new = inventory(old_src), inventory(new_src)
    problems, notes = [], []
    for q, kinds in sorted(old.items()):
        if q not in new:
            problems.append('function removed: %s' % q)
            continue
        for k, n in sorted(kinds.items()):
            m = new[q].get(k, 0)
            if m < n:
                problems.append('%s: %s %d -> %d' % (q, k, n, m))
            elif m > n:
                notes.append('%s: %s %d -> %d' % (q, k, n, m))
        for k in sorted(set(new[q]) - set(kinds)):
            notes.append('%s: %s 0 -> %d' % (q, k, new[q][k]))
    for q in sorted(set(new) - set(old)):
        notes.append('function added: %s' % q)
    return problems, notes


def inventory_totals(src):
    t = collections.Counter()
    for kinds in inventory(src).values():
        t.update(kinds)
    return dict(t)


# ----------------------------------------------------------------------------- mutation

_CMP = {ast.Lt: ast.GtE, ast.Gt: ast.LtE, ast.LtE: ast.Gt, ast.GtE: ast.Lt, ast.Eq: ast.NotEq, ast.NotEq: ast.Eq}
_BIN = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Add}


def mutation_sites(src):
    """Deterministic list of (description, index) for the edits mutate() can make to `src`."""
    sites = []
    for i, n in enumerate(ast.walk(ast.parse(src))):
        if isinstance(n, ast.Compare) and len(n.ops) == 1 and type(n.ops[0]) in _CMP:
            sites.append(('line %d: %s -> %s' % (n.lineno, type(n.ops[0]).__name__, _CMP[type(n.ops[0])].__name__), i))
        elif isinstance(n, ast.BinOp) and type(n.op) in _BIN:
            sites.append(('line %d: %s -> %s' % (n.lineno, type(n.op).__name__, _BIN[type(n.op)].__name__), i))
        elif isinstance(n, ast.Constant) and type(n.value) is int and n.value > 1:
            sites.append(('line %d: constant %d -> %d' % (n.lineno, n.value, n.value + 1), i))
        elif isinstance(n, ast.Return) and n.value is not None and not (
                isinstance(n.value, ast.Constant) and n.value.value is None):
            sites.append(('line %d: return value -> None' % n.lineno, i))
    return sites


def mutate(src, index):
    tree = ast.parse(src)
    for i, n in enumerate(ast.walk(tree)):
        if i != index:
            continue
        if isinstance(n, ast.Compare):
            n.ops = [_CMP[type(n.ops[0])]()]
        elif isinstance(n, ast.BinOp):
            n.op = _BIN[type(n.op)]()
        elif isinstance(n, ast.Constant):
            n.value = n.value + 1
        elif isinstance(n, ast.Return):
            n.value = ast.Constant(value=None)
        return ast.unparse(ast.fix_missing_locations(tree)) + '\n'
    raise IndexError(index)


_git_files = None


def tracked_files(repo=REPO):
    global _git_files
    if _git_files is None:
        _git_files = subprocess.run(['git', 'ls-files'], cwd=repo, capture_output=True, text=True,
                                    check=True).stdout.split('\n')
    return _git_files


def guarded_modules(test_src, test_path, repo=REPO):
    """Repo files the test imports: the code it guards.  Test files and the checks themselves excluded."""
    names = set()
    for n in ast.walk(ast.parse(test_src)):
        if isinstance(n, ast.Import):
            names.update(a.name.split('.')[-1] for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module:
            names.add(n.module.split('.')[-1])
    found = []
    files = [p for p in tracked_files(repo) if p.endswith('.py')]
    for name in sorted(names):
        hits = [p for p in files if os.path.basename(p) == name + '.py' and not name.startswith('test_')
                and not p.startswith(('checks/', 'rust/', 'docs/'))]
        near = [p for p in hits if os.path.dirname(p) == os.path.dirname(test_path)]
        pick = near or (hits if len(hits) == 1 else [])
        found.extend(pick)
    return found


# ----------------------------------------------------------------------------- running tests

def run_tests(test_path, repo=REPO, timeout=900, failfast=False):
    """(passed, seconds, tail of output) for one test file, run the way the Makefile discovers it."""
    d, base = os.path.dirname(test_path) or '.', os.path.basename(test_path)
    cmd = [sys.executable, '-B', '-m', 'unittest', 'discover', '-s', d, '-p', base]
    if failfast:
        cmd.append('-f')
    with tempfile.TemporaryDirectory() as cache:
        env = dict(os.environ, PYTHONPYCACHEPREFIX=cache, PYTHONDONTWRITEBYTECODE='1')
        t0 = time.monotonic()
        try:
            p = subprocess.run(cmd, cwd=repo, env=env, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return False, time.monotonic() - t0, 'timeout after %ds' % timeout
        secs = time.monotonic() - t0
    out = (p.stdout or '') + (p.stderr or '')
    ran_none = re.search(r'^Ran 0 tests', out, re.M) is not None
    return p.returncode == 0 and not ran_none, secs, out[-1500:]


def run_profile(test_path, repo=REPO, timeout=900):
    """Per-test seconds for one file (checks/shorten_profile_runner.py), or {'ok': False, 'error': ...}."""
    d, base = os.path.dirname(test_path) or '.', os.path.basename(test_path)
    runner = os.path.join(HERE, 'shorten_profile_runner.py')
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, 'profile.json')
        env = dict(os.environ, PYTHONPYCACHEPREFIX=os.path.join(tmp, 'pyc'), PYTHONDONTWRITEBYTECODE='1')
        try:
            p = subprocess.run([sys.executable, '-B', runner, d, base, out], cwd=repo, env=env,
                               capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return {'ok': False, 'error': 'timeout after %ds' % timeout}
        if not os.path.exists(out):
            return {'ok': False, 'error': ((p.stdout or '') + (p.stderr or ''))[-300:]}
        with open(out, encoding='utf-8') as f:
            return json.load(f)


def precheck(prof, min_saving=MIN_SAVING, min_saved_s=MIN_SAVED_S):
    """(passes, why, cuttable seconds).  Cuttable: time in sleeps plus this process's own computing.  The rest
    is waiting on child processes, the network or the disk, which smaller edits to the test rarely remove.
    A file passes only if its cuttable seconds alone could meet the acceptance bar."""
    if not prof.get('ok'):
        return False, 'does not pass when profiled: %s' % (prof.get('error') or 'a test failed')[:200], 0.0
    t = prof['total']
    cut = min(t['sleep'] + t['cpu'], t['wall'])
    bar = max(min_saved_s, min_saving * t['wall'])
    why = '%.1f s run: %.1f s sleeping, %.1f s computing, %.1f s waiting; %.1f s cuttable against a %.1f s bar' % (
        t['wall'], t['sleep'], t['cpu'], max(t['wall'] - t['sleep'] - t['cpu'], 0.0), cut, bar)
    return cut >= bar, why, round(cut, 2)


def slow_tests(prof, share=SLOW_SHARE, most=SLOW_MAX):
    """The slowest tests that together make up `share` of the per-test time: [(test id, row), ...]."""
    rows = sorted(prof.get('tests', {}).items(), key=lambda kv: -kv[1]['wall'])
    total = sum(r['wall'] for _, r in rows) or 1.0
    out, acc = [], 0.0
    for tid, r in rows:
        if acc >= share * total or len(out) >= most:
            break
        out.append((tid, r))
        acc += r['wall']
    return out


def profile(selection, out_dir, repo=REPO, ledger=None, run=run_profile, say=print):
    """Walk select's ranked candidates; keep the first `pick_m` that pass the pre-check.  Writes out_dir/profile.json:
    {'files': [paths], 'skipped': {path: why}, 'profiles': {path: {'why', 'slow': [[test id, row], ...]}}}."""
    ledger = ledger if ledger is not None else load_ledger()
    pick_m = int(selection.get('pick_m', ledger.get('pick_m', PICK_M)))
    res = {'files': [], 'skipped': {}, 'profiles': {}, 'precheck': bool(ledger.get('precheck', PRECHECK))}
    cands = [c['path'] for c in (selection.get('candidates') or selection.get('files') or [])]
    if not res['precheck']:
        res['files'] = cands[:pick_m]
    for path in cands:
        if len(res['files']) >= pick_m:
            break
        prof = run(path, repo)
        ok, why, cut = precheck(prof, float(ledger['min_saving']), float(ledger['min_saved_s']))
        res['profiles'][path] = {'why': why, 'cuttable_s': cut,
                                 'slow': [[t, r] for t, r in slow_tests(prof)] if prof.get('ok') else []}
        say('%s %s: %s' % ('PICK' if ok else 'SKIP', path, why))
        if ok:
            res['files'].append(path)
        else:
            res['skipped'][path] = 'pre-check: ' + why
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, 'profile.json'), 'w', encoding='utf-8') as f:
        json.dump(res, f, indent=1)
    return res


def keep_set(prof):
    """(class, method) pairs of the slow tests in a pre-check note, or None when there is no note."""
    if not prof or not prof.get('slow'):
        return None
    return set(tuple(t.split('.')[-2:]) for t, _ in prof['slow'])


def hidden_spans(src, keep):
    """Character ranges [start, end) of `src` that excerpt() replaces with stubs, so the model never saw them."""
    if keep is None:
        return []
    starts = [0]
    for line in src.split('\n'):
        starts.append(starts[-1] + len(line) + 1)
    spans = []
    for cls in ast.parse(src).body:
        if not isinstance(cls, ast.ClassDef):
            continue
        for fn in cls.body:
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name.startswith('test') \
                    and (cls.name, fn.name) not in keep and fn.body:
                spans.append((starts[fn.body[0].lineno - 1], starts[fn.end_lineno]))
    return sorted(spans)


def excerpt(src, keep):
    """The file with every test method not in `keep` (a set of (class, method)) cut to its `def` line and a stub.
    Returns (text, number of tests cut).  Edits copied from the text still match the real file."""
    tree = ast.parse(src)
    lines = src.split('\n')
    cuts = []
    for cls in tree.body:
        if not isinstance(cls, ast.ClassDef):
            continue
        for fn in cls.body:
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name.startswith('test') \
                    and (cls.name, fn.name) not in keep and fn.body:
                first, last = fn.body[0].lineno, fn.end_lineno
                indent = lines[first - 1][:len(lines[first - 1]) - len(lines[first - 1].lstrip())]
                cuts.append((first, last, indent))
    for first, last, indent in sorted(cuts, reverse=True):
        lines[first - 1:last] = [indent + '...  # fast test, not shown: leave it alone']
    return '\n'.join(lines), len(cuts)


def best_of(test_path, repo, runs=2):
    times = []
    for _ in range(runs):
        ok, secs, tail = run_tests(test_path, repo)
        if not ok:
            return False, None, tail
        times.append(secs)
    return True, min(times), ''


def gate(path, new_file, repo=REPO, seed_text=None, say=print, min_saving=MIN_SAVING, min_saved_s=MIN_SAVED_S):
    """Mechanical checks on one proposal.  Leaves the tree as it found it.  Returns the result dict."""
    full = os.path.join(repo, path)
    with open(full, encoding='utf-8') as f:
        old_src = f.read()
    with open(new_file, encoding='utf-8') as f:
        new_src = f.read()
    res = {'file': path, 'ok': False, 'reasons': [], 'before_s': None, 'after_s': None, 'saving': None,
           'inventory_old': inventory_totals(old_src), 'inventory_new': None, 'inventory_notes': [], 'mutants': []}
    d, base = os.path.dirname(full), os.path.basename(full)
    orig_copy = os.path.join(d, 'test__orig_' + base[len('test_'):] if base.startswith('test_') else 'test__orig_' + base)
    try:
        ast.parse(new_src)
    except SyntaxError as e:
        res['reasons'].append('shortened file does not parse: %s' % e)
        return res
    problems, notes = inventory_diff(old_src, new_src)
    res['inventory_new'], res['inventory_notes'] = inventory_totals(new_src), notes
    if problems:
        res['reasons'] += ['assertion inventory smaller: ' + p for p in problems]
        return res
    # Measure before, then swap in the shortened file.
    ok, before, tail = best_of(path, repo)
    if not ok:
        res['reasons'].append('the ORIGINAL file fails on this runner, nothing to compare: ' + tail[-300:])
        return res
    res['before_s'] = round(before, 2)
    try:
        shutil.copyfile(full, orig_copy)
        with open(full, 'w', encoding='utf-8', newline='\n') as f:
            f.write(new_src)
        ok, after, tail = best_of(path, repo)
        if not ok:
            res['reasons'].append('shortened file fails its tests: ' + tail[-300:])
            return res
        res['after_s'] = round(after, 2)
        res['saving'] = round(1 - after / before, 4) if before > 0 else 0.0
        saved = before - after
        if res['saving'] < min_saving or saved < min_saved_s:
            res['reasons'].append('saves %.1f%% (%.2f s); the bar is %d%% and %.1f s' % (
                100 * res['saving'], saved, round(100 * min_saving), min_saved_s))
            return res
        res['mutants'] = mutation_gate(path, orig_copy, repo, old_src, before, say)
        bad = [m for m in res['mutants'] if m['original_fails'] and not m['shortened_fails']]
        informative = [m for m in res['mutants'] if m['original_fails']]
        if bad:
            res['reasons'] += ['mutant survives the shortened test but not the original: ' + m['mutant'] for m in bad]
        if len(informative) < 2:
            res['reasons'].append('only %d mutants the original kills (need 2 or more)' % len(informative))
        res['ok'] = not res['reasons']
        return res
    finally:
        with open(full, 'w', encoding='utf-8', newline='\n') as f:
            f.write(old_src)
        if os.path.exists(orig_copy):
            os.remove(orig_copy)


def mutation_gate(path, orig_copy, repo, old_src, before_s, say=print):
    """Break the guarded code a few ways.  The original test must fail on it (else the mutant says nothing);
    the shortened test must then fail too."""
    mods = guarded_modules(old_src, path, repo)
    sites = []
    for m in mods:
        with open(os.path.join(repo, m), encoding='utf-8') as f:
            src = f.read()
        sites += [(m, desc, idx) for desc, idx in mutation_sites(src)]
    rnd = random.Random(int(hashlib.sha256(path.encode()).hexdigest()[:8], 16))
    rnd.shuffle(sites)
    timeout = max(60, int(before_s * 3 + 60))
    rel_copy = os.path.relpath(orig_copy, repo).replace('\\', '/')
    out = []
    for m, desc, idx in sites[:MUTANT_ATTEMPTS]:
        if sum(1 for x in out if x['original_fails']) >= MUTANTS_WANTED:
            break
        full = os.path.join(repo, m)
        with open(full, encoding='utf-8') as f:
            src = f.read()
        try:
            with open(full, 'w', encoding='utf-8', newline='\n') as f:
                f.write(mutate(src, idx))
            o_ok, _, _ = run_tests(rel_copy, repo, timeout=timeout, failfast=True)
            rec = {'mutant': '%s %s' % (m, desc), 'original_fails': not o_ok, 'shortened_fails': None}
            if not o_ok:
                n_ok, _, _ = run_tests(path, repo, timeout=timeout, failfast=True)
                rec['shortened_fails'] = not n_ok
        finally:
            with open(full, 'w', encoding='utf-8', newline='\n') as f:
                f.write(src)
        say('mutant %s: original fails=%s shortened fails=%s' % (rec['mutant'], rec['original_fails'], rec['shortened_fails']))
        out.append(rec)
    return out


# ----------------------------------------------------------------------------- Fable call

INSTRUCTION = """You shorten the runtime of one test file without weakening it.

Rules, all binding:
- Same assertions: every assertion in the file stays, with the same meaning.  Do not delete, merge, loosen or
  skip an assertion or a test function, and do not change a tolerance, an expected value or an exception type.
- Same guarded behaviour: the test must still fail whenever the code it guards is broken.
- Make it faster only by smaller or fewer inputs, shared fixtures, removing sleeps and polling, and removing
  work whose result no assertion reads.  If a file guards a proof or a certificate, every assertion stays.
- Never change a pinned hash, a constant that an assertion compares against the code, or the guarded code.
- Keep every test function name.
- Tests shown as `...  # fast test, not shown` were left out to save space: do not edit them, and copy every <old>
  from the text shown.  The slow tests, with their measured seconds, are listed under the file.

Answer with edits, not the whole file.  Each edit replaces one piece of the file: <old> must be copied exactly
from the file, including indentation, and must occur exactly once in it (add surrounding lines to make it
unique).  Edits apply in order.  Answer in exactly this form and nothing else:
<edit>
<old>
exact text from the file
</old>
<new>
its replacement
</new>
</edit>
...more <edit> blocks...
<justifications>
one line per edit: what changed, and why no assertion lost strength
</justifications>
"""


def build_prompt(path, test_src, seconds, modules, prof=None):
    """`prof` is the pre-check's note for this file ({'why', 'slow'}); with it only the slow tests are shown in full."""
    shown, note = test_src, ''
    if prof and prof.get('slow'):
        keep = keep_set(prof)
        shown, cut = excerpt(test_src, keep)
        note = '\nMeasured in CI: %s\nSlowest tests (wall s, of which sleeping, computing):\n%s\n%d faster tests are stubbed.\n' % (
            prof.get('why', ''), '\n'.join('- %s: %.1f s (%.1f sleep, %.1f cpu)' % (t, r['wall'], r['sleep'], r['cpu'])
                                            for t, r in prof['slow']), cut)
    parts = [INSTRUCTION, '\nFile: %s\nCI seconds recorded for it: %.1f\n' % (path, seconds), note,
             '\n<test_file>\n%s\n</test_file>\n' % shown]
    left = GUARDED_CHARS
    for name, src in modules:
        if left <= 0:
            parts.append('\n<guarded_code path="%s">(left out: imported-code budget used up)</guarded_code>\n' % name)
            continue
        cut = src[:left]
        note = '' if len(cut) == len(src) else '\n... (cut at %d of %d characters)' % (len(cut), len(src))
        parts.append('\n<guarded_code path="%s">\n%s%s\n</guarded_code>\n' % (name, cut, note))
        left -= len(cut)
    return ''.join(parts)


def cost(tokens_in, tokens_out, price_in, price_out, factor=1.0):
    """Dollars, prices in USD per million tokens; `factor` 0.5 for batched requests."""
    return factor * (tokens_in * price_in + tokens_out * price_out) / 1e6


def _block(text, tag):
    m = re.search(r'<%s>\n?(.*?)\n?</%s>' % (tag, tag), text, re.S)
    return m.group(1) if m else None


def parse_edits(text):
    """([(old, new), ...], justifications).  An edit without <old> or <new> is dropped by apply_edits' count check."""
    edits = []
    for blk in re.findall(r'<edit>(.*?)</edit>', text, re.S):
        old, new = _block(blk, 'old'), _block(blk, 'new')
        edits.append((old, new))
    j = re.search(r'<justifications>\s*(.*?)\s*</justifications>', text, re.S)
    return edits, (j.group(1) if j else '')


def apply_edits(src, edits, hidden=()):
    """(new source, problems).  Any problem rejects the answer: an edit must name text that occurs exactly once
    in the part of the file the model was shown.  `hidden` are [start, end) ranges stubbed out of the prompt
    (hidden_spans); an occurrence that touches one cannot be what the model meant, so it is not counted."""
    problems = []
    if not edits:
        return None, ['no <edit> blocks in the answer']
    spans = [list(h) for h in hidden]
    for i, (old, new) in enumerate(edits, 1):
        if old is None or new is None:
            problems.append('edit %d lacks <old> or <new>' % i)
            continue
        hits, at = [], src.find(old) if old else -1
        while at >= 0:
            if not any(at < e and at + len(old) > b for b, e in spans):
                hits.append(at)
            at = src.find(old, at + 1)
        if len(hits) != 1:
            problems.append('edit %d: <old> occurs %d times in the text shown, not once' % (i, len(hits)))
            continue
        at, delta = hits[0], len(new) - len(old)
        src = src[:at] + new + src[at + len(old):]
        for sp in spans:                       # later hidden ranges move with the text
            if sp[0] >= at + len(old):
                sp[0] += delta
                sp[1] += delta
    return (None, problems) if problems else (src, [])


def http_post(url, headers, body, timeout=600):
    """Streamed Messages call (a long answer would time out unstreamed), folded into one response dict:
    {'content': [{'type': 'text', 'text': ...}], 'usage': {...}, 'stop_reason': ...}.  `timeout` is per read."""
    req = urllib.request.Request(url, data=json.dumps(dict(body, stream=True)).encode(), headers=headers, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return fold_stream(line.decode('utf-8') for line in r)
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get('error', {}).get('message', '')
        except Exception:
            msg = ''
        raise RuntimeError('API answered HTTP %d: %s' % (e.code, msg[:200]))


def fold_stream(lines):
    """Fold server-sent events into one response: text deltas joined, usage and stop reason from the events."""
    resp, text = {'usage': {}, 'stop_reason': None}, []
    for line in lines:
        line = line.strip()
        if not line.startswith('data:'):
            continue
        ev = json.loads(line[5:].strip())
        t = ev.get('type')
        if t == 'message_start':
            resp['usage'].update(ev.get('message', {}).get('usage', {}))
        elif t == 'content_block_delta' and ev.get('delta', {}).get('type') == 'text_delta':
            text.append(ev['delta']['text'])
        elif t == 'message_delta':
            resp['stop_reason'] = ev.get('delta', {}).get('stop_reason') or resp['stop_reason']
            resp['usage'].update(ev.get('usage', {}))
        elif t == 'error':
            raise RuntimeError('API stream error: %s' % str(ev.get('error', {}).get('message', ''))[:200])
    resp['content'] = [{'type': 'text', 'text': ''.join(text)}]
    return resp


def call_settings(ledger, say):
    """(model, effort, batch) from the ledger, or None after saying what is wrong.  Fails closed on anything unknown."""
    model, effort, batch = ledger.get('model', MODEL), ledger.get('effort', EFFORT), ledger.get('batch', BATCH)
    if model not in PRICES:
        say('setup wrong: ledger model %r is not one of %s' % (model, ', '.join(sorted(PRICES))))
        return None
    if effort not in EFFORTS:
        say('setup wrong: ledger effort %r is not one of %s' % (effort, ', '.join(EFFORTS)))
        return None
    if not isinstance(batch, bool):
        say('setup wrong: ledger batch must be true or false')
        return None
    return model, effort, batch


def _prices_and_token(env, say, model=MODEL):
    """(price in, price out, token) or None after saying what is missing.  The FABLE_* overrides apply to Fable only."""
    token = env.get('ANTHROPIC_ACCESS_TOKEN', '')
    base_in, base_out = PRICES.get(model, (PRICE_IN, PRICE_OUT))
    fable = model == MODEL
    try:
        p_in = float((fable and env.get('FABLE_USD_PER_MTOK_IN')) or base_in)
        p_out = float((fable and env.get('FABLE_USD_PER_MTOK_OUT')) or base_out)
    except ValueError:
        say('setup wrong: FABLE_USD_PER_MTOK_IN and FABLE_USD_PER_MTOK_OUT must be numbers when set; '
            'without a price the dollar budget cannot be enforced')
        return None
    if not token:
        say('setup missing: no Anthropic access token (the OIDC exchange step did not run)')
        return None
    return p_in, p_out, token


def budget_check(spent, worst, ledger, what, say):
    """0 when a call whose worst case is `worst` dollars may be made; 3 past the approved line, 4 past the hard cap."""
    if spent + worst > ledger['approved_usd']:
        # Strict: the call is made only if even its worst case stays under the approved line.
        say('STOP: %.2f USD spent plus %.2f USD worst case for %s passes the approved %.2f USD.  '
            'Drew approves more by raising approved_usd.' % (spent, worst, what, ledger['approved_usd']))
        return 3
    if spent + worst > HARD_CAP_USD:
        say('STOP: %.2f USD spent plus %.2f USD worst case for %s passes the %.0f USD hard cap' % (spent, worst, what, HARD_CAP_USD))
        return 4
    return 0


def request_body(prompt, model, effort):
    return {'model': model, 'max_tokens': MAX_OUT_TOKENS, 'output_config': {'effort': effort},
            'messages': [{'role': 'user', 'content': prompt}]}


def api_headers(token):
    return {'authorization': 'Bearer ' + token, 'anthropic-version': API_VERSION, 'content-type': 'application/json'}


def usage_of(resp):
    u = resp.get('usage', {})
    return int(u.get('input_tokens', 0)), int(u.get('output_tokens', 0))


def fable_call(prompt, spent, ledger, setup, post, say, what, model=MODEL, effort=EFFORT):
    """One budget-checked, streamed call.  Returns (exit code, response, tokens in, tokens out, dollars);
    a non-zero code (3 awaiting approval, 4 hard cap) means no call was made."""
    p_in, p_out, token = setup
    rc = budget_check(spent, cost(len(prompt) / CHARS_PER_TOKEN, MAX_OUT_TOKENS, p_in, p_out), ledger, what, say)
    if rc:
        return rc, None, 0, 0, 0.0
    resp = post(API_URL, api_headers(token), request_body(prompt, model, effort))
    t_in, t_out = usage_of(resp)
    return 0, resp, t_in, t_out, round(cost(t_in, t_out, p_in, p_out), 6)


def http_request(method, url, headers, body=None, timeout=120):
    """JSON in, JSON out; a URL ending in results returns the raw JSON-lines text."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode('utf-8')
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get('error', {}).get('message', '')
        except Exception:
            msg = ''
        raise RuntimeError('API answered HTTP %d: %s' % (e.code, msg[:200]))
    return raw if url.endswith('/results') else json.loads(raw)


def run_batch(requests, token, out_dir, http=http_request, sleep=time.sleep, say=print,
              poll_s=BATCH_POLL_S, max_wait_s=BATCH_MAX_WAIT_S, notice=lambda *a, **k: None):
    """Send [(custom id, body), ...] as one Message Batch and wait for it.  Returns {custom id: response or None}.
    The batch id goes to out_dir/batch.txt first (not .json: the PR script reads every .json there as a proposal), so a run that gives up can still be collected by hand."""
    h = api_headers(token)
    b = http('POST', BATCH_URL, h, {'requests': [{'custom_id': c, 'params': p} for c, p in requests]})
    with open(os.path.join(out_dir, 'batch.txt'), 'w', encoding='utf-8') as f:
        json.dump({'id': b.get('id'), 'custom_ids': [c for c, _ in requests]}, f)
    say('batch %s sent: %d request(s)' % (b.get('id'), len(requests)))
    notice('batch sent', '%d file(s), results within 5 h' % len(requests), 'hourglass')
    waited = 0
    while b.get('processing_status') != 'ended':
        if waited >= max_wait_s:
            raise RuntimeError('batch %s not ended after %d s; collect it later from proposals/batch.txt' % (b.get('id'), waited))
        sleep(poll_s)
        waited += poll_s
        b = http('GET', BATCH_URL + '/' + b['id'], h)
        say('batch %s: %s after %d s %s' % (b['id'], b.get('processing_status'), waited, b.get('request_counts', {})))
    out = {c: None for c, _ in requests}
    for line in http('GET', b['results_url'], h).splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        r = row.get('result', {})
        if r.get('type') == 'succeeded':
            out[row['custom_id']] = r['message']
        else:
            say('batch request %s: %s %s' % (row.get('custom_id'), r.get('type'), str(r.get('error', ''))[:200]))
    return out


def response_text(resp):
    return ''.join(b.get('text', '') for b in resp.get('content', []) if b.get('type') == 'text')


def propose(files, out_dir, repo=REPO, ledger=None, post=http_post, env=None, say=print, profiles=None,
            http=http_request, sleep=time.sleep, notice=None):
    """One model call per file: all in one Message Batch when the ledger's `batch` is on, else streamed one by one.
    `profiles` is the pre-check's per-file note (profile.json 'profiles').
    Returns the exit code: 0 done, 3 awaiting approval, 4 hard cap, 5 setup missing."""
    env = os.environ if env is None else env
    notice = notice or (lambda *a, **k: notify(*a, env=env, say=say, **k))
    ledger = ledger if ledger is not None else load_ledger()
    settings = call_settings(ledger, say)
    if settings is None:
        return 5
    model, effort, batch = settings
    setup = _prices_and_token(env, say, model)
    if setup is None:
        return 5
    p_in, p_out, token = setup
    factor = BATCH_DISCOUNT if batch else 1.0
    with open(os.path.join(repo, 'checks', 'shard_weights.json'), encoding='utf-8') as f:
        secs = seconds_by_file(json.load(f))
    spent = total_spend(ledger)
    os.makedirs(out_dir, exist_ok=True)
    say('model %s, effort %s, %s' % (model, effort, 'batched (half price)' if batch else 'streamed'))
    jobs, code, worst_sum = [], 0, 0.0
    for path in files:
        with open(os.path.join(repo, path), encoding='utf-8') as f:
            src = f.read()
        mods = []
        for m in guarded_modules(src, path, repo):
            with open(os.path.join(repo, m), encoding='utf-8') as f:
                mods.append((m, f.read()))
        prompt = build_prompt(path, src, secs.get(path, 0.0), mods, (profiles or {}).get(path))
        worst = cost(len(prompt) / CHARS_PER_TOKEN, MAX_OUT_TOKENS, p_in, p_out, factor)
        rc = budget_check(spent + worst_sum, worst, ledger, path, say)
        if rc:
            code = rc
            # A fixed id: while the loop waits at the line, each push replaces this one notice.
            notice('approval line reached' if rc == 3 else 'hard cap reached',
                   '$%.2f spent of $%.2f; next file needs up to $%.2f' % (
                       spent, ledger['approved_usd'] if rc == 3 else HARD_CAP_USD, worst),
                   'heavy_dollar_sign', notice_id='shorten-tests-budget-stop')
            break                              # every file before this one still fits, worst case and all
        worst_sum += worst
        jobs.append((path, src, prompt))
    if not jobs:
        return code
    if batch:
        answers = run_batch([('f%d' % i, request_body(pr, model, effort)) for i, (_, _, pr) in enumerate(jobs)],
                            token, out_dir, http=http, sleep=sleep, say=say, notice=notice)
        responses = [answers.get('f%d' % i) for i in range(len(jobs))]
    else:
        responses = [post(API_URL, api_headers(token), request_body(pr, model, effort)) for _, _, pr in jobs]
    for (path, src, _), resp in zip(jobs, responses):
        if resp is None:
            say('%s: no answer from the batch (errored, expired or canceled; not billed)' % path)
            continue
        t_in, t_out = usage_of(resp)
        usd = round(cost(t_in, t_out, p_in, p_out, factor), 6)
        spent += usd
        text = response_text(resp)
        new_src, just, problems, n_edits = None, '', [], 0
        if resp.get('stop_reason') == 'end_turn':
            edits, just = parse_edits(text)
            n_edits = len(edits)
            new_src, problems = apply_edits(src, edits, hidden_spans(src, keep_set((profiles or {}).get(path))))
        else:
            problems = ['answer stopped at %s' % resp.get('stop_reason')]
        slug = path.replace('/', '__')
        with open(os.path.join(out_dir, slug + '.answer.txt'), 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)                      # the raw answer, so a rejected one can be checked later
        meta = {'file': path, 'tokens_in': t_in, 'tokens_out': t_out, 'usd': usd, 'model': model, 'effort': effort,
                'batched': batch,
                'stop_reason': resp.get('stop_reason'), 'justifications': just, 'parsed': new_src is not None,
                'edits': n_edits, 'problems': problems}
        with open(os.path.join(out_dir, slug + '.json'), 'w', encoding='utf-8') as f:
            json.dump(meta, f, indent=1)
        if new_src is not None:
            with open(os.path.join(out_dir, slug + '.py'), 'w', encoding='utf-8', newline='\n') as f:
                f.write(new_src)
        say('%s: %d tokens in, %d out, %.4f USD; cumulative %.4f USD' % (path, t_in, t_out, usd, spent))
    return code


# ----------------------------------------------------------------------------- phone notices

def notify(text, body='', tags='', notice_id=None, env=None, opener=None, say=print):
    """One Bark notice, titled `shorten-tests` and grouped `node:shorten-tests` (docs/NOTIFICATIONS.md conventions,
    built by muse-resume/pipeline/pisot_ntfy.py).  Always default priority, so every notice of the loop lands in one
    stack, and never auto-deleted: these notices are the record of spend.  A fixed `notice_id` makes a repeat replace
    the earlier notice instead of adding one.  Does nothing without PISOT_BARK_KEY; never raises."""
    env = os.environ if env is None else env
    key = (env.get('PISOT_BARK_KEY') or '').strip()
    if not key:
        return False
    try:
        sys.path.insert(0, os.path.join(REPO, 'muse-resume', 'pipeline'))
        import pisot_ntfy
        req = pisot_ntfy.build_bark_request(key, pisot_ntfy.bark_server(env), NOTIFY_TITLE, text, body, 'default', tags,
                                            notice_id=notice_id)
        (opener or urllib.request.urlopen)(req, timeout=15).read()
        return True
    except Exception as e:          # a notice must never stop the loop
        say('[bark] send failed: %s' % str(e)[:200])
        return False


# ----------------------------------------------------------------------------- self-tuning

TUNE_INSTRUCTION = """You tune the settings of a loop that shortens slow test files without weakening them.

The loop: after each CI run on main it looks at the `top_n` slowest test files not yet tried, picks the `pick_m`
easiest to shorten, asks a model for a faster version of each, and accepts one only if it keeps every assertion,
still fails when the guarded code is broken, and saves at least `min_saving` of its runtime and at least
`min_saved_s` measured seconds.  Each accepted file becomes a pull request a person reviews.  Every model call
costs money against a fixed budget.

Goal: the most CI seconds saved per dollar, without filling the review queue with pull requests not worth reading.

You may change only these settings, within these ranges (pick_m must not exceed top_n):
{bounds}

Current settings:
{current}

Ledger of every file tried so far (status, seconds before and after, tokens, dollars, why it was rejected):
{entries}

Earlier tunes:
{tunes}

Say what the ledger shows, then propose settings.  Keep a setting unchanged when the evidence does not support a change.
Answer in exactly this form:
<reasoning>
what the ledger shows and why each change follows from it
</reasoning>
<params>
{{"top_n": ..., "pick_m": ..., "min_saving": ..., "min_saved_s": ...}}
</params>
"""


def tune_prompt(ledger):
    bounds = '\n'.join('- `%s`: %s to %s' % (k, lo, hi) for k, (lo, hi, _) in TUNABLE.items())
    current = json.dumps({k: ledger[k] for k in TUNABLE}, sort_keys=True)
    entries = '\n'.join('%s: %s' % (k, json.dumps(v, sort_keys=True)) for k, v in sorted(ledger['entries'].items())) or '(none)'
    tunes = '\n'.join(json.dumps(t, sort_keys=True) for t in ledger.get('tunes', [])) or '(none)'
    return TUNE_INSTRUCTION.format(bounds=bounds, current=current, entries=entries, tunes=tunes)


def validate_params(raw):
    """(params, problems).  Any problem rejects the whole proposal: unknown key, missing key, wrong type, out of range."""
    problems = []
    if not isinstance(raw, dict):
        return None, ['params is not a JSON object']
    for k in sorted(set(raw) - set(TUNABLE)):
        problems.append('not tunable: %s' % k)
    out = {}
    for k, (lo, hi, typ) in TUNABLE.items():
        if k not in raw:
            problems.append('missing: %s' % k)
            continue
        v = raw[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or (typ is int and int(v) != v):
            problems.append('%s is not a %s: %r' % (k, typ.__name__, v))
            continue
        v = typ(v)
        if not lo <= v <= hi:
            problems.append('%s=%s outside %s..%s' % (k, v, lo, hi))
        out[k] = v
    if not problems and out['pick_m'] > out['top_n']:
        problems.append('pick_m %d exceeds top_n %d' % (out['pick_m'], out['top_n']))
    return (None, problems) if problems else (out, [])


def tune(out_dir, ledger=None, post=http_post, env=None, say=print):
    """One Fable call that proposes new loop settings.  Writes out_dir/tune.json.  Exit codes as propose."""
    env = os.environ if env is None else env
    ledger = ledger if ledger is not None else load_ledger()
    settings = call_settings(ledger, say)
    if settings is None:
        return 5
    model, effort, _ = settings                # one short call: streamed, never batched
    setup = _prices_and_token(env, say, model)
    if setup is None:
        return 5
    rc, resp, t_in, t_out, usd = fable_call(tune_prompt(ledger), total_spend(ledger), ledger, setup, post, say, 'the tune',
                                            model, effort)
    if rc:
        return rc
    text = response_text(resp) if resp.get('stop_reason') == 'end_turn' else ''
    m = re.search(r'<params>\s*(.*?)\s*</params>', text, re.S)
    r = re.search(r'<reasoning>\s*(.*?)\s*</reasoning>', text, re.S)
    params, problems = None, []
    if not m:
        problems = ['no <params> in the answer (stop reason %s)' % resp.get('stop_reason')]
    else:
        try:
            params, problems = validate_params(json.loads(m.group(1)))
        except ValueError as e:
            problems = ['params is not valid JSON: %s' % e]
    res = {'tokens_in': t_in, 'tokens_out': t_out, 'usd': usd, 'model': model, 'stop_reason': resp.get('stop_reason'),
           'current': {k: ledger[k] for k in TUNABLE}, 'proposed': params, 'problems': problems,
           'reasoning': r.group(1) if r else ''}
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, 'tune.json'), 'w', encoding='utf-8') as f:
        json.dump(res, f, indent=1)
    say('tune: %d tokens in, %d out, %.4f USD; proposed=%s problems=%s' % (t_in, t_out, usd, params, problems))
    return 0


def apply_tune(res, ledger, today=None):
    """Put a tune result into the ledger: its cost always, its settings only if they passed validation."""
    today = today or dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d')
    if res.get('proposed'):
        for k, v in res['proposed'].items():
            ledger[k] = v
    ledger.setdefault('tunes', []).append({'date': today, 'tokens_in': res['tokens_in'], 'tokens_out': res['tokens_out'],
                                           'usd': res['usd'], 'from': res['current'], 'to': res.get('proposed'),
                                           'problems': res.get('problems', [])})
    ledger['tuned_at_files'] = files_tried(ledger)
    return ledger


def tune_report(res, spent_before):
    lines = ['Fable proposes new settings for the test-shortening loop.',
             'Nothing changes until this pull request is merged; the next shortening batch waits for it.', '',
             '## Settings', '']
    if res.get('proposed'):
        for k in TUNABLE:
            a, b = res['current'][k], res['proposed'][k]
            lines.append('- `%s`: `%s` -> `%s`%s' % (k, a, b, '' if a != b else ' (unchanged)'))
    else:
        lines.append('No settings change: the proposal failed validation, so only its cost is recorded.')
        lines += ['- ' + p for p in res.get('problems', [])]
    lines += ['', '## Fable spend', '',
              '- this tune: `%d` tokens in, `%d` out, `%.4f USD`' % (res['tokens_in'], res['tokens_out'], res['usd']),
              '- cumulative in the ledger before this PR: `%.4f USD` of `%.0f USD` hard cap' % (spent_before, HARD_CAP_USD),
              '', '## Fable\'s reasoning', '', res.get('reasoning') or '(none given)', '']
    return '\n'.join(lines)


# ----------------------------------------------------------------------------- record and report

def record(results, proposals, ledger=None, today=None, batch_max_saving=None, skipped=None):
    """Fold gate results (and proposals that never reached the gate) into the ledger.
    The halt rule looks at the whole batch: pass `batch_max_saving` when recording only part of it.
    `skipped` ({path: why}) are files the free pre-check left out: recorded at no cost, never retried."""
    ledger = ledger if ledger is not None else load_ledger()
    today = today or dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d')
    for path, why in sorted((skipped or {}).items()):
        ledger['entries'][path] = {'date': today, 'status': 'skipped', 'reason': why[:400], 'tokens_in': 0, 'tokens_out': 0, 'usd': 0.0}
    savings = []
    ledger.setdefault('void_calls', [])
    for path, meta in sorted(proposals.items()):
        res = results.get(path)
        e = {'date': today, 'tokens_in': meta['tokens_in'], 'tokens_out': meta['tokens_out'], 'usd': meta['usd']}
        earlier = sum(1 for v in ledger['void_calls'] if v.get('file') == path)
        unusable = meta.get('stop_reason') == 'max_tokens' or (
            meta.get('stop_reason') == 'end_turn' and not meta.get('parsed') and meta.get('problems'))
        if res is None and unusable and earlier + 1 < MAX_VOID_CALLS:
            # Cut off, or edits that did not apply: never judged on its merits.  The spend counts, the file stays eligible.
            why = 'answer cut off at max_tokens' if meta.get('stop_reason') == 'max_tokens' else \
                'edits did not apply: ' + '; '.join(meta['problems'])
            ledger['void_calls'].append(dict(e, file=path, status='void',
                                             reason=('%s (try %d of %d)' % (why, earlier + 1, MAX_VOID_CALLS))[:400]))
            continue
        if res is None:
            # Never timed, so it says nothing about whether the seconds are inherent: it does not count toward the halt.
            why = '; '.join(meta.get('problems') or []) or ('no usable answer from the model' if not meta.get('parsed') else 'gate did not run')
            e.update(status='rejected', reason=why[:400])
        else:
            e.update(status='accepted' if res['ok'] else 'rejected', before_s=res.get('before_s'), after_s=res.get('after_s'),
                     reason='; '.join(res['reasons'])[:400])
            savings.append(res['saving'] or 0.0)
        ledger['entries'][path] = e
    # The halt rule reads measured savings only: files that reached the gate.
    best = batch_max_saving if batch_max_saving is not None else (max(savings) if savings else None)
    if best is not None and best < HALT_SAVING:
        ledger['halted'] = 'a batch saved under %d%% on every file (%s): the remaining seconds look inherent' % (
            100 * HALT_SAVING, today)
    return ledger


def report(path, res, meta, ledger, selection_why=''):
    spent = total_spend(ledger)
    inv_o, inv_n = res['inventory_old'], res['inventory_new']
    lines = ['## %s' % path, '',
             'Shortened by `%s` (effort `%s`%s) through `checks/shorten_tests.py`; one file per pull request.' % (
                 meta.get('model', MODEL), meta.get('effort', EFFORT), ', batched' if meta.get('batched') else ''), '',
             '### Seconds (measured on one runner, best of 2 each)', '',
             '- before: `%.2f s`' % res['before_s'], '- after: `%.2f s`' % res['after_s'],
             '- saving: `%.1f%%`' % (100 * res['saving']), '',
             '### Why this file', '', selection_why or '(selection note not recorded)', '',
             '### Assertion inventory', '']
    for k in sorted(set(inv_o) | set(inv_n)):
        lines.append('- `%s`: `%d` -> `%d`' % (k, inv_o.get(k, 0), inv_n.get(k, 0)))
    lines += ['- per-function check: no function removed, no assertion kind lower than before']
    lines += ['  - added: ' + n for n in res['inventory_notes']]
    lines += ['', '### Mutation sample', '', 'A mutant counts only if the original test fails on it; the shortened test must fail too.', '']
    for m in res['mutants']:
        lines.append('- `%s`: original %s, shortened %s' % (m['mutant'], 'fails' if m['original_fails'] else 'passes (not counted)',
                     'fails' if m['shortened_fails'] else ('n/a' if m['shortened_fails'] is None else 'PASSES')))
    lines += ['', '### Model spend', '',
              '- this file: `%d` tokens in, `%d` out, `%.4f USD`' % (meta['tokens_in'], meta['tokens_out'], meta['usd']),
              '- cumulative in the ledger before this PR: `%.4f USD` of `%.0f USD` hard cap (gate at `%.2f USD`)' % (
                  spent, HARD_CAP_USD, ledger['approved_usd']), '',
              '### Changes and why no assertion weakened', '', meta.get('justifications', '') or '(none given)', '']
    return '\n'.join(lines)


# ----------------------------------------------------------------------------- command line

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('select'); s.add_argument('--out', required=True)
    s.add_argument('--top-n', type=int, help='n: slowest unprocessed files to look at (default: ledger top_n)')
    s.add_argument('--pick-m', type=int, help='m: easiest of those to send to Fable (default: ledger pick_m)')
    nt = sub.add_parser('notify', help='one Bark notice titled shorten-tests (no-op without PISOT_BARK_KEY)')
    nt.add_argument('--text', required=True); nt.add_argument('--body', default=''); nt.add_argument('--tags', default='')
    nt.add_argument('--id', help='a fixed id: a repeat replaces the earlier notice')
    pr = sub.add_parser('profile'); pr.add_argument('--selection', required=True); pr.add_argument('--out', required=True)
    p = sub.add_parser('propose'); p.add_argument('--files', nargs='+', required=True); p.add_argument('--out', required=True)
    p.add_argument('--profile', help="the pre-check's profile.json: only the slow tests are shown in full")
    g = sub.add_parser('gate'); g.add_argument('--file', required=True); g.add_argument('--new', required=True); g.add_argument('--out', required=True)
    r = sub.add_parser('record'); r.add_argument('--results', required=True); r.add_argument('--proposals', required=True)
    r.add_argument('--batch-max-saving', type=float, help='best saving of the whole batch, when recording part of it')
    r.add_argument('--profile', help="the pre-check's profile.json: its skipped files go into the ledger at no cost")
    b = sub.add_parser('report'); b.add_argument('--file', required=True); b.add_argument('--results', required=True)
    b.add_argument('--proposals', required=True); b.add_argument('--selection', required=True)
    t = sub.add_parser('tune'); t.add_argument('--out', required=True)
    at = sub.add_parser('apply-tune'); at.add_argument('--tune', required=True); at.add_argument('--body', required=True)
    a = ap.parse_args(argv)
    slug = lambda x: x.replace('/', '__')
    if a.cmd == 'select':
        sel = select(top_n=a.top_n, pick_m=a.pick_m)
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump(sel, f, indent=1)
        print(json.dumps({k: sel[k] for k in ('stop_reason', 'spent_usd', 'tune_due')}))
        for r_ in sel['files']:
            print('PICK %s (%.1f s): %s' % (r_['path'], r_['seconds'], r_['why']))
        return 0
    if a.cmd == 'notify':
        notify(a.text, a.body, a.tags, notice_id=a.id)
        return 0
    if a.cmd == 'profile':
        with open(a.selection, encoding='utf-8') as f:
            res = profile(json.load(f), a.out)
        print('profile: picked %s, skipped %d' % (res['files'], len(res['skipped'])))
        return 0
    if a.cmd == 'propose':
        profs = None
        if a.profile and os.path.exists(a.profile):
            with open(a.profile, encoding='utf-8') as f:
                profs = json.load(f).get('profiles')
        rc = propose(a.files, a.out, profiles=profs)
        # Stopping at the approval line or the hard cap is the loop working as meant: the notice says so, and the
        # job stays green so no failure notice repeats on every push while it waits.
        return 0 if rc in (3, 4) else rc
    if a.cmd == 'tune':
        return tune(a.out)
    if a.cmd == 'apply-tune':
        with open(a.tune, encoding='utf-8') as f:
            res = json.load(f)
        led = load_ledger()
        with open(a.body, 'w', encoding='utf-8') as f:
            f.write(tune_report(res, total_spend(led)))
        save_ledger(apply_tune(res, led))
        return 0
    if a.cmd == 'gate':
        led = load_ledger()
        res = gate(a.file, a.new, min_saving=float(led['min_saving']), min_saved_s=float(led['min_saved_s']))
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump(res, f, indent=1)
        print('%s: ok=%s %s' % (a.file, res['ok'], '; '.join(res['reasons'])))
        return 0
    def load_dir(d, ext):
        out = {}
        for n in os.listdir(d):
            if n.endswith(ext):
                with open(os.path.join(d, n), encoding='utf-8') as f:
                    j = json.load(f)
                out[j['file']] = j
        return out
    if a.cmd == 'record':
        skipped = None
        if a.profile and os.path.exists(a.profile):
            with open(a.profile, encoding='utf-8') as f:
                skipped = json.load(f).get('skipped')
        led = record(load_dir(a.results, '.json'), load_dir(a.proposals, '.json'), batch_max_saving=a.batch_max_saving,
                     skipped=skipped)
        save_ledger(led)
        print('ledger: spend %.4f USD, halted=%r' % (total_spend(led), led['halted']))
        return 0
    if a.cmd == 'report':
        res = load_dir(a.results, '.json')[a.file]
        meta = load_dir(a.proposals, '.json')[a.file]
        with open(a.selection, encoding='utf-8') as f:
            sel = json.load(f)
        w = next((x['why'] for x in sel['considered'] if x['path'] == a.file), '')
        print(report(a.file, res, meta, load_ledger(), 'Picked %d of the %d slowest unprocessed files by recorded CI seconds: %s.' % (
            sel.get('pick_m', PICK_M), sel.get('top_n', TOP_N), w)))
        return 0


if __name__ == '__main__':
    sys.exit(main())
