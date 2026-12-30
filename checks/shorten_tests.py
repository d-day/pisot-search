#!/usr/bin/env python3
"""Test-shortening loop: pick slow test files, ask Fable to shorten them, gate the answer mechanically.

Run by .github/workflows/shorten-tests.yml after a finished `tests` run on main.  Docs: docs/TEST_SHORTENING.md.
Standard library only.  Subcommands, in the order the workflow runs them:

  select   rank test files by recorded CI seconds, take the top 10 not yet processed, pick the 2
           most approachable and say why                        -> JSON + Markdown
  propose  one Fable call per picked file; counts tokens and dollars; refuses past the budget gate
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

MODEL = 'claude-fable-5-2'
API_URL = 'https://api.anthropic.com/v1/messages'
API_VERSION = '2026-10-21'
HARD_CAP_USD = 30.0
DEFAULT_APPROVED_USD = 5.0
MAX_OUT_TOKENS = 64000        # Fable always thinks; thinking counts as output and needs room (streamed)
GUARDED_CHARS = 100000         # at most this much imported code goes into one prompt
MAX_VOID_CALLS = 2             # a file whose answer was cut off this many times is recorded as rejected
PRICE_IN, PRICE_OUT = 8.0, 40.0  # USD per million tokens, claude-fable-5-2 list price (2026-12); repository variables override
EFFORT = 'high'               # recommended starting effort for Fable 5.2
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
                'tuned_at_files': 0, 'halted': '', 'entries': {}, 'tunes': [], 'void_calls': []}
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
        len(ledger['entries']) - int(ledger.get('tuned_at_files', 0)) >= int(ledger.get('tune_every_files', TUNE_EVERY_FILES))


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
    out = {'files': [], 'considered': [], 'skipped': {}, 'stop_reason': '', 'spent_usd': total_spend(ledger),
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
    out['files'] = sorted(scored, key=lambda r: (-r['score'], -r['seconds']))[:pick_m]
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


def build_prompt(path, test_src, seconds, modules):
    parts = [INSTRUCTION, '\nFile: %s\nCI seconds recorded for it: %.1f\n' % (path, seconds),
             '\n<test_file>\n%s\n</test_file>\n' % test_src]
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


def cost(tokens_in, tokens_out, price_in, price_out):
    """Dollars, prices in USD per million tokens."""
    return (tokens_in * price_in + tokens_out * price_out) / 1e6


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


def apply_edits(src, edits):
    """(new source, problems).  Any problem rejects the answer: an edit must name text that occurs exactly once."""
    problems = []
    if not edits:
        return None, ['no <edit> blocks in the answer']
    for i, (old, new) in enumerate(edits, 1):
        if old is None or new is None:
            problems.append('edit %d lacks <old> or <new>' % i)
            continue
        n = src.count(old)
        if n != 1:
            problems.append('edit %d: <old> occurs %d times, not once' % (i, n))
            continue
        src = src.replace(old, new, 1)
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


def _prices_and_token(env, say):
    """(price in, price out, token) or None after saying what is missing."""
    token = env.get('ANTHROPIC_ACCESS_TOKEN', '')
    try:
        p_in = float(env.get('FABLE_USD_PER_MTOK_IN') or PRICE_IN)
        p_out = float(env.get('FABLE_USD_PER_MTOK_OUT') or PRICE_OUT)
    except ValueError:
        say('setup wrong: FABLE_USD_PER_MTOK_IN and FABLE_USD_PER_MTOK_OUT must be numbers when set; '
            'without a price the dollar budget cannot be enforced')
        return None
    if not token:
        say('setup missing: no Anthropic access token (the OIDC exchange step did not run)')
        return None
    return p_in, p_out, token


def fable_call(prompt, spent, ledger, setup, post, say, what):
    """One budget-checked Fable call.  Returns (exit code, response, tokens in, tokens out, dollars);
    a non-zero code (3 awaiting approval, 4 hard cap) means no call was made."""
    p_in, p_out, token = setup
    worst = cost(len(prompt) / CHARS_PER_TOKEN, MAX_OUT_TOKENS, p_in, p_out)
    if spent + worst > ledger['approved_usd']:
        # Strict: the call is made only if even its worst case stays under the approved line.
        say('STOP: %.2f USD spent plus %.2f USD worst case for %s passes the approved %.2f USD.  '
            'Drew approves more by raising approved_usd.' % (spent, worst, what, ledger['approved_usd']))
        return 3, None, 0, 0, 0.0
    if spent + worst > HARD_CAP_USD:
        say('STOP: %.2f USD spent plus %.2f USD worst case for %s passes the %.0f USD hard cap' % (spent, worst, what, HARD_CAP_USD))
        return 4, None, 0, 0, 0.0
    body = {'model': MODEL, 'max_tokens': MAX_OUT_TOKENS, 'output_config': {'effort': EFFORT},
            'messages': [{'role': 'user', 'content': prompt}]}
    headers = {'authorization': 'Bearer ' + token, 'anthropic-version': API_VERSION, 'content-type': 'application/json'}
    resp = post(API_URL, headers, body)
    u = resp.get('usage', {})
    t_in, t_out = int(u.get('input_tokens', 0)), int(u.get('output_tokens', 0))
    return 0, resp, t_in, t_out, round(cost(t_in, t_out, p_in, p_out), 6)


def response_text(resp):
    return ''.join(b.get('text', '') for b in resp.get('content', []) if b.get('type') == 'text')


def propose(files, out_dir, repo=REPO, ledger=None, post=http_post, env=None, say=print):
    """One Fable call per file.  Returns the exit code: 0 done, 3 awaiting approval, 4 hard cap, 5 setup missing."""
    env = os.environ if env is None else env
    ledger = ledger if ledger is not None else load_ledger()
    setup = _prices_and_token(env, say)
    if setup is None:
        return 5
    with open(os.path.join(repo, 'checks', 'shard_weights.json'), encoding='utf-8') as f:
        secs = seconds_by_file(json.load(f))
    spent = total_spend(ledger)
    os.makedirs(out_dir, exist_ok=True)
    code = 0
    for path in files:
        if spent >= ledger['approved_usd']:
            say('STOP: spent %.2f USD >= approved %.2f USD.  Drew approves more by raising approved_usd.' % (spent, ledger['approved_usd']))
            return 3
        with open(os.path.join(repo, path), encoding='utf-8') as f:
            src = f.read()
        mods = []
        for m in guarded_modules(src, path, repo):
            with open(os.path.join(repo, m), encoding='utf-8') as f:
                mods.append((m, f.read()))
        prompt = build_prompt(path, src, secs.get(path, 0.0), mods)
        rc, resp, t_in, t_out, usd = fable_call(prompt, spent, ledger, setup, post, say, path)
        if rc:
            return rc
        spent += usd
        text = response_text(resp)
        new_src, just, problems, n_edits = None, '', [], 0
        if resp.get('stop_reason') == 'end_turn':
            edits, just = parse_edits(text)
            n_edits = len(edits)
            new_src, problems = apply_edits(src, edits)
        else:
            problems = ['answer stopped at %s' % resp.get('stop_reason')]
        slug = path.replace('/', '__')
        meta = {'file': path, 'tokens_in': t_in, 'tokens_out': t_out, 'usd': usd, 'model': MODEL,
                'stop_reason': resp.get('stop_reason'), 'justifications': just, 'parsed': new_src is not None,
                'edits': n_edits, 'problems': problems}
        with open(os.path.join(out_dir, slug + '.json'), 'w', encoding='utf-8') as f:
            json.dump(meta, f, indent=1)
        if new_src is not None:
            with open(os.path.join(out_dir, slug + '.py'), 'w', encoding='utf-8', newline='\n') as f:
                f.write(new_src)
        say('%s: %d tokens in, %d out, %.4f USD; cumulative %.4f USD' % (path, t_in, t_out, usd, spent))
    return code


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
    setup = _prices_and_token(env, say)
    if setup is None:
        return 5
    rc, resp, t_in, t_out, usd = fable_call(tune_prompt(ledger), total_spend(ledger), ledger, setup, post, say, 'the tune')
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
    res = {'tokens_in': t_in, 'tokens_out': t_out, 'usd': usd, 'model': MODEL, 'stop_reason': resp.get('stop_reason'),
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
    ledger['tuned_at_files'] = len(ledger['entries'])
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

def record(results, proposals, ledger=None, today=None, batch_max_saving=None):
    """Fold gate results (and proposals that never reached the gate) into the ledger.
    The halt rule looks at the whole batch: pass `batch_max_saving` when recording only part of it."""
    ledger = ledger if ledger is not None else load_ledger()
    today = today or dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d')
    savings = []
    ledger.setdefault('void_calls', [])
    for path, meta in sorted(proposals.items()):
        res = results.get(path)
        e = {'date': today, 'tokens_in': meta['tokens_in'], 'tokens_out': meta['tokens_out'], 'usd': meta['usd']}
        earlier = sum(1 for v in ledger['void_calls'] if v.get('file') == path)
        if res is None and meta.get('stop_reason') == 'max_tokens' and earlier + 1 < MAX_VOID_CALLS:
            # Cut off by our output budget, not judged on its merits: the spend counts, the file stays eligible.
            ledger['void_calls'].append(dict(e, file=path, status='void',
                                             reason='answer cut off at max_tokens (try %d of %d)' % (earlier + 1, MAX_VOID_CALLS)))
            continue
        if res is None:
            why = '; '.join(meta.get('problems') or []) or ('no usable answer from the model' if not meta.get('parsed') else 'gate did not run')
            e.update(status='rejected', reason=why[:400])
            savings.append(0.0)
        else:
            e.update(status='accepted' if res['ok'] else 'rejected', before_s=res.get('before_s'), after_s=res.get('after_s'),
                     reason='; '.join(res['reasons'])[:400])
            savings.append(res['saving'] or 0.0)
        ledger['entries'][path] = e
    best = batch_max_saving if batch_max_saving is not None else (max(savings) if savings else None)
    if best is not None and best < HALT_SAVING:
        ledger['halted'] = 'a batch saved under %d%% on every file (%s): the remaining seconds look inherent' % (
            100 * HALT_SAVING, today)
    return ledger


def report(path, res, meta, ledger, selection_why=''):
    spent = total_spend(ledger)
    inv_o, inv_n = res['inventory_old'], res['inventory_new']
    lines = ['## %s' % path, '',
             'Shortened by `%s` through `checks/shorten_tests.py`; one file per pull request.' % MODEL, '',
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
    lines += ['', '### Fable spend', '',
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
    p = sub.add_parser('propose'); p.add_argument('--files', nargs='+', required=True); p.add_argument('--out', required=True)
    g = sub.add_parser('gate'); g.add_argument('--file', required=True); g.add_argument('--new', required=True); g.add_argument('--out', required=True)
    r = sub.add_parser('record'); r.add_argument('--results', required=True); r.add_argument('--proposals', required=True)
    r.add_argument('--batch-max-saving', type=float, help='best saving of the whole batch, when recording part of it')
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
    if a.cmd == 'propose':
        return propose(a.files, a.out)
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
        led = record(load_dir(a.results, '.json'), load_dir(a.proposals, '.json'), batch_max_saving=a.batch_max_saving)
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
