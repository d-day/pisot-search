#!/usr/bin/env python3
"""The steps of the `sweep` suite of suite.py: the certificate search on an explicit list of cells, read from a shard file.

  python3 sweep.py validate SHARD                       check a shard file and list its cells; runs nothing
  python3 sweep.py prepare OUT --shard SHARD --engine rust|python [--search BIN] [--rs-dir DIR]
                           [--check-engine rust|python] [--check BIN] [--allow-repin]
  python3 sweep.py cell OUT --cell N [--workers W] [--budget-min M|none]
  python3 sweep.py check OUT [--workers W] [--stall-min M]

`fin` (fin.py) retries the survivors of one finished t=14 search with fixed polynomial sets.  This suite searches what a
shard file names, for any t, in the file's order, with the drivers of gen/ (python) or rust/certsearch/drivers (rust):

  root cell     drive2.py on a windows file cut down to the cell (its masks and its A_1), with the first set of `sets`;
                then, if `sets` has more than one entry, push.py on the survivors of that cell with the other sets, tried
                in order as push.py does (node limit 200000 as fin, file suffix `_w`, L >= L and L <= L)
  level2 cell   the level-2 driver's job() for every (mask, class, A_1) of the cell (as the parity suite runs level 2:
                the driver's own command line needs the root result files of the whole cell), once per set; the first set
                writes to `l2/`, set k (k >= 2) to `l2_set<k>/`, because the driver's file names do not name the set

A cell is finished when its driver(s) exited 0 and every result file the cell needs exists.  Then, and only then,
OUT/sweep/cells/<id>/cell.json is written (under a temporary name, then renamed); a cell that has it is skipped.
Nothing here decides whether an exclusion is right.  The search is float arithmetic; only certificates checked by
certify2.py count, and nothing here writes claims, caps or "closed": the claims come later, from collect.py, over the
merged results (docs/T14_T15_MULTINODE_PLAN.md, "How the work is split and checked").

THE SHARD FILE (JSON).  One file is one node's work; this program does not split work.  Unknown keys, missing keys and
values the drivers cannot take are refused, and so are two cells that would search the same branch:

  {"v": 1,                               required, the format version
   "note": "...",                        optional, free text
   "windows": "path",                    optional, relative to the shard file: a windows file (keys "t=15 A0 L=7").
                                         Every (mask, A_1) of every cell must be alive in it, and its sha256 is pinned
   "cells": [                            required, not empty, searched in this order
     {"t": 15, "case": "A0", "L": 7,     required; t >= 1, L >= 1, case A0 A1 B0 B1
      "level": "root",                   required, root or level2
      "mask": 0,                         0..7; optional for root (absent: all 8 masks), required for level2
      "A1": [49, 50] or {"lo": 49, "hi": 55},   required; every value inside certify2.a1_range(t, case, L)
      "sets": ["c5,c7", "c5,c7,c11"],    required, not empty; each a comma list of polynomial groups of certify2.GROUPS,
                                         or "-" for none
      "classes": ["11", "10"],           level2 only, optional (absent: every admissible class of the mask)
      "maxnodes": 200000,                level2 only, optional (default 200000, as the retired ops/fin2.sh)
      "note": "..."}]}                   optional

Output (OUT/sweep): lib/ (one rootgen.py, certify2.py, recheck.py for the whole run), shard.json and windows.json (copies),
sweep.json (the settings of prepare), cells/<id>/ (the drivers' own files), and OUT/pins.json: the commit, the engine, the
binary and its sha256, the CERTSEARCH_* switches, the numpy and scipy versions, the sha256 of the shard file, of the
windows file and of certify2.py.

`check` re-checks every certificate file under cells/ exactly, and writes recheck.json in each folder and
OUT/sweep/recheck.json.  It checks certificates only: no claim is made here, so none is checked.  Before any checker
runs, a per-file count (certificate_inventory) matches every result file with its certificate file: a root job's
"leaves" must be exactly its certificate lines, a won retry needs its certificate file, a level-2 job's "records" must be
exactly its lines; an unreadable result file, a certificate file without a result file or a folder whose result files
promise certificates it does not have fails the check.  Its engine is chosen at prepare (--check-engine):
  rust (default)  rust/certcheck-fast (--check BIN, pinned to its sha256 at prepare) in CERTCHECK_MODE=both, with all
                  workers, on flat views of the files (OUT/sweep/check_view/set<k>/: links, never copies; level-2 sets
                  k >= 2 get a view each, because the driver gives every set the same file names).  It fails on an exit
                  status other than 0, a failed certificate, a disagreement of the fast path and the exact function, an
                  unusable record, a missing or doubled summary line, groups other than the view's, and a group whose
                  certificate count is not the number of certificate lines of its files.  Two folders that give one view
                  the same file name fail closed before anything runs.
  python          recheck.py (certify2.py: exact rationals, outward-rounded intervals, series tail bounds), on up to
                  --workers folders at once, with a watchdog per folder (--stall-min); a folder fails when recheck.py
                  checked fewer certificates than its files hold.
The checker is pinned like the binary: another check engine, certcheck-fast sha256 or path at a later `prepare` is
refused without --allow-repin (a first pin, after a start with the rust engine and no --check, is not a change).

Every step prints its own last line `SWEEP OK: ...` or `SWEEP FAILED: ...`.  Exit status: 0 OK, 1 failed, and for `cell`
also 10 (EXIT_PARTIAL: stopped or skipped by the time budget; no cell.json, so not finished) and 11 (EXIT_UNDECIDED:
finished, but jobs stopped by their node limit or retry attempts that ended in an error decided nothing; listed under
`undecided` in cell.json).  A JSON key given twice in one object of the shard or windows file is refused.

cell.json records the cell's definition (DEFINITION and the engine), the shard file's sha256, the commit and the binary's
sha256, and `binaries`: every binary that made jobs of the cell, in order (cells/<id>/binaries.json, kept as the cell
runs).  A later call skips the cell only when the definition, the shard sha256 and the commit are the same, and fails
otherwise; a cell.json with crashed jobs fails every later call.  A later `prepare` with another binary or under another
commit than the first one is refused unless --allow-repin is given; sweep.json and pins.json keep the commit, pins.json
the binary_history and the commit_history.  A stop (SIGTERM, SIGINT) or a failed driver removes
the cell's cut-off files (clean_partial.py)."""
import argparse
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
CUTS = os.path.join(REPO, 'analysis', 'root_coordinate_cuts')
GEN = os.path.join(CUTS, 'gen')
RS = os.path.join(HERE, 'drivers')
sys.path.insert(0, HERE)
import fin  # noqa: E402  (the engine environment, the process-group runner and the stop handler are fin's)

ENGINES = fin.ENGINES
LEVELS = ('root', 'level2')
CASES = ('A0', 'A1', 'B0', 'B1')
MASKS = tuple(range(8))
SHARD_KEYS = {'v', 'note', 'windows', 'cells'}
CELL_KEYS = {'t', 'case', 'L', 'level', 'mask', 'A1', 'sets', 'classes', 'maxnodes', 'note'}
REQUIRED = ('t', 'case', 'L', 'level', 'A1', 'sets')
MAXNODES_ROOT = 400000          # fixed inside drive2.py and rs_drive2.py; recorded in pins.json, not settable
MAXNODES_PUSH = fin.MAXNODES_PUSH
MAXNODES_L2 = 200000            # the value the retired ops/fin2.sh used
SUFFIX = 'w'                    # T14CUTS_SUFFIX of the push of a root cell (fin uses y, push.py's default is x)
EXIT_PARTIAL = 10              # a cell the time budget stopped or skipped: not finished (the suite gives it no row)
EXIT_UNDECIDED = 11            # a cell the drivers finished, with jobs that decided nothing (node limit, retry error)
PUSH_RE = re.compile(r'^DONE push: (\d+) of (\d+) excluded', re.M)
CHECK_ENGINES = ('rust', 'python')      # the exact re-check: rust/certcheck-fast (default) or recheck.py (certify2.py)
CHECK_CRATE = 'certcheck-fast'          # the crate with CERTCHECK_MODE (rust/build.sh builds it, as for certcheck_run.py)
CHECK_MODE = 'both'                     # the fast path and the exact function on every record; any disagreement fails


class ShardError(ValueError):
    pass


def certify2():
    if CUTS not in sys.path:
        sys.path.insert(0, CUTS)
    import certify2 as C
    return C


def is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def read_json(path):
    with open(path) as f:
        return json.load(f)


def no_repeats(pairs):
    """object_pairs_hook: a key given twice in one JSON object is refused (json.load would keep the last one silently)."""
    seen = {}
    for k, v in pairs:
        if k in seen:
            raise ShardError('the key %r is given twice in one JSON object' % (k,))
        seen[k] = v
    return seen


def read_json_strict(path, what):
    try:
        with open(path) as f:
            return json.load(f, object_pairs_hook=no_repeats)
    except (OSError, ValueError) as ex:
        if isinstance(ex, ShardError):
            raise ShardError('%s %s: %s' % (what, path, ex))
        raise ShardError('%s %s cannot be read: %r' % (what, path, ex))


def write_json(path, data):
    with open(path + '.tmp', 'w') as f:
        json.dump(data, f, indent=1, sort_keys=True)
    os.replace(path + '.tmp', path)


def say(ok, text):
    print(('SWEEP OK: ' if ok else 'SWEEP FAILED: ') + text, flush=True)
    return 0 if ok else 1


# ---------------------------------------------------------------- the shard file

def parse_set(text, where, groups):
    if not isinstance(text, str) or not text.strip():
        raise ShardError('%s: a set is a comma list of polynomial groups or "-", not %r' % (where, text))
    if text.strip() == '-':
        return ()
    names = [g.strip() for g in text.split(',')]
    bad = [g for g in names if g not in groups]
    if bad:
        raise ShardError('%s: unknown polynomial group(s) %s (known: %s)' % (where, ', '.join(map(repr, bad)), ', '.join(sorted(groups))))
    if len(set(names)) != len(names):
        raise ShardError('%s: a group is named twice in %r' % (where, text))
    return tuple(names)


def set_arg(groups):
    """The GROUPS argument of the drivers: a comma list, or - for none."""
    return ','.join(groups) or '-'


def parse_a1(value, where, lo, hi):
    if isinstance(value, dict):
        if set(value) != {'lo', 'hi'} or not (is_int(value['lo']) and is_int(value['hi'])) or value['lo'] > value['hi']:
            raise ShardError('%s: A1 as a range is {"lo": a, "hi": b} with integers a <= b, not %r' % (where, value))
        a1 = list(range(value['lo'], value['hi'] + 1))
    elif isinstance(value, list) and value and all(is_int(a) for a in value):
        if len(set(value)) != len(value):
            raise ShardError('%s: an A1 value is listed twice' % where)
        a1 = sorted(value)
    else:
        raise ShardError('%s: A1 is a non-empty list of integers or {"lo": a, "hi": b}, not %r' % (where, value))
    out = [a for a in a1 if not lo <= a <= hi]
    if out:
        raise ShardError('%s: A1 %s outside the admissible window %d..%d of certify2.a1_range' % (where, out[:5], lo, hi))
    return a1


def cell_id(n, c):
    return '%03d-t%d-%s-L%d-%s-%s' % (n, c['t'], c['case'], c['L'], 'root' if c['level'] == 'root' else 'l2',
                                     'mall' if c['mask'] is None else 'm%d' % c['mask'])


def load_shard(path):
    """(document, cells): the cells in the file's order, each a dict with n (1-based), id, grid (case letter, t, delta, L),
    t, case, L, level, mask (None: all), masks, A1 (sorted list), sets (lists of group names), classes (level2: list of
    [i, j]; root: None), maxnodes, note.  Anything wrong raises ShardError with the place and the reason."""
    doc = read_json_strict(path, 'the shard file')
    if not isinstance(doc, dict):
        raise ShardError('the shard file is a JSON object {"v": 1, "cells": [...]}')
    extra = sorted(set(doc) - SHARD_KEYS)
    if extra:
        raise ShardError('unknown key(s) %s at the top of the shard file (known: %s)' % (extra, ', '.join(sorted(SHARD_KEYS))))
    if type(doc.get('v')) is not int or doc['v'] != 1:          # not true, not 1.0
        raise ShardError('the shard file needs "v": 1 (the format version), not %r' % (doc.get('v'),))
    if 'note' in doc and not isinstance(doc['note'], str):
        raise ShardError('"note" is text')
    cells = doc.get('cells')
    if not isinstance(cells, list) or not cells:
        raise ShardError('"cells" is a non-empty list')
    win = None
    if 'windows' in doc:
        if not isinstance(doc['windows'], str) or not doc['windows']:
            raise ShardError('"windows" is the path of a windows file, relative to the shard file')
        wpath = windows_path(path, doc)
        win = read_json_strict(wpath, 'the windows file')
        if not isinstance(win, dict):
            raise ShardError('the windows file %s is not a JSON object' % wpath)
    C = certify2()
    out = []
    for n, raw in enumerate(cells, 1):
        where = 'cell %d' % n
        if not isinstance(raw, dict):
            raise ShardError('%s is not a JSON object' % where)
        extra = sorted(set(raw) - CELL_KEYS)
        if extra:
            raise ShardError('%s: unknown key(s) %s (known: %s)' % (where, extra, ', '.join(sorted(CELL_KEYS))))
        missing = [k for k in REQUIRED if k not in raw]
        if missing:
            raise ShardError('%s: missing %s' % (where, ', '.join(missing)))
        t, case, L, level = raw['t'], raw['case'], raw['L'], raw['level']
        if not is_int(t) or t < 1:
            raise ShardError('%s: t is an integer >= 1, not %r' % (where, t))
        if case not in CASES:
            raise ShardError('%s: case is one of %s, not %r' % (where, ', '.join(CASES), case))
        if not is_int(L) or L < 1:
            raise ShardError('%s: L is an integer >= 1, not %r' % (where, L))
        if level not in LEVELS:
            raise ShardError('%s: level is root or level2, not %r' % (where, level))
        lo, hi = C.a1_range(t, case, L)
        if lo > hi:
            raise ShardError('%s: t=%d %s L=%d has no admissible A1 (certify2.a1_range gives %d..%d)' % (where, t, case, L, lo, hi))
        mask = raw.get('mask')
        if mask is not None and (not is_int(mask) or mask not in MASKS):
            raise ShardError('%s: mask is an integer 0..7, not %r' % (where, mask))
        if level == 'level2' and mask is None:
            raise ShardError('%s: a level2 cell needs its mask (one level-2 job is one mask, class and A1)' % where)
        a1 = parse_a1(raw['A1'], where, lo, hi)
        if not isinstance(raw['sets'], list) or not raw['sets']:
            raise ShardError('%s: sets is a non-empty list of polynomial sets' % where)
        sets = [parse_set(s, '%s, set %d' % (where, k), C.GROUPS) for k, s in enumerate(raw['sets'], 1)]
        if len({frozenset(x) for x in sets}) != len(sets):          # "c5,c7" and "c7,c5" are the same set
            raise ShardError('%s: a polynomial set is listed twice' % where)
        if 'note' in raw and not isinstance(raw['note'], str):
            raise ShardError('%s: note is text' % where)
        masks = list(MASKS) if mask is None else [mask]
        admissible = {m: [list(c) for c in C.classes(case, m) if C.rules(case, m, {}, c) is not None] for m in masks}
        classes, maxnodes = None, None
        if level == 'root':
            for k in ('classes', 'maxnodes'):
                if k in raw:
                    raise ShardError('%s: %s is for level2 cells only (the root driver searches every class, with its own node limit)' % (where, k))
        else:
            if 'classes' in raw:
                cl = raw['classes']
                if not isinstance(cl, list) or not cl or not all(isinstance(x, str) and re.fullmatch('[01][01]', x) for x in cl) \
                        or len(set(cl)) != len(cl):
                    raise ShardError('%s: classes is a non-empty list of different classes "11", "10", "01", "00", not %r' % (where, cl))
                classes = [[int(x[0]), int(x[1])] for x in cl]
                bad = [x for x in classes if x not in admissible[mask]]
                if bad:
                    raise ShardError('%s: class(es) %s are not admissible for %s mask %d' % (where, bad, case, mask))
            else:
                classes = admissible[mask]
            maxnodes = raw.get('maxnodes', MAXNODES_L2)
            if not is_int(maxnodes) or maxnodes < 1:
                raise ShardError('%s: maxnodes is an integer >= 1, not %r' % (where, maxnodes))
            for a in a1:
                try:
                    C.a2_range(t, L, a)
                except (AssertionError, ZeroDivisionError) as ex:
                    raise ShardError('%s: A1=%d has no level-2 range (certify2.a2_range: %r)' % (where, a, ex))
        if win is not None:
            key = 't=%d %s L=%d' % (t, case, L)
            if key not in win or not isinstance(win[key], dict):
                raise ShardError('%s: the windows file has no key %r' % (where, key))
            alive = win[key].get('alive', {})
            if not isinstance(alive, dict) or not all(isinstance(v, list) and all(is_int(a) for a in v) for v in alive.values()):
                raise ShardError('%s: the windows file key %r has no "alive" object of mask -> list of A1' % (where, key))
            for m in masks:
                gone = sorted(set(a1) - set(alive.get(str(m), [])))
                if gone:
                    raise ShardError('%s: A1 %s of mask %d are not alive in the windows file (key %r)' % (where, gone[:5], m, key))
        c = dict(n=n, t=t, case=case, L=L, level=level, mask=mask, masks=masks, A1=a1, sets=[list(s) for s in sets],
                 classes=classes, maxnodes=maxnodes, note=raw.get('note', ''), grid=[case[0], t, int(case[1]), L])
        c['id'] = cell_id(n, c)
        out.append(c)
    for i, a in enumerate(out):
        for b in out[i + 1:]:
            if (a['t'], a['case'], a['L'], a['level']) != (b['t'], b['case'], b['L'], b['level']):
                continue
            if not set(a['masks']) & set(b['masks']) or not set(a['A1']) & set(b['A1']):
                continue
            if a['level'] == 'level2' and not {tuple(x) for x in a['classes']} & {tuple(x) for x in b['classes']}:
                continue
            raise ShardError('cells %d and %d search the same branch (t=%d %s L=%d %s, A1 %s): put all its sets in one cell' % (
                a['n'], b['n'], a['t'], a['case'], a['L'], a['level'], sorted(set(a['A1']) & set(b['A1']))[:5]))
    return doc, out


def windows_path(shard, doc):
    return os.path.join(os.path.dirname(os.path.abspath(shard)), doc['windows'])


# ---------------------------------------------------------------- folders and settings

def base(out):
    return os.path.join(out, 'sweep')


def lib(out):
    return os.path.join(base(out), 'lib')


def cell_dir(out, cell):
    return os.path.join(base(out), 'cells', cell['id'])


def load_cfg(out):
    path = os.path.join(base(out), 'sweep.json')
    if not os.path.exists(path):
        raise SystemExit('SWEEP FAILED: no %s: run `prepare` first' % path)
    return read_json(path)


def engine_env(cfg, t, base_env=None):
    """fin's engine environment (engine, binary, pin and driver folder from prepare; every CERTSEARCH_* switch and every
    T14CUTS_* setting that changes what is searched removed from the caller's environment), for this cell's t."""
    env = fin.engine_env(cfg, base_env)
    env['T14CUTS_T'] = str(t)
    return env


def switches(env):
    return {k: v for k, v in sorted(env.items()) if k.startswith('CERTSEARCH_')}


def version_of(name):
    try:
        from importlib import metadata
        return metadata.version(name)
    except Exception:          # not installed, or no metadata: recorded as unknown
        return None


# ---------------------------------------------------------------- prepare

def read_pins(out):
    try:
        pins = read_json(os.path.join(out, 'pins.json'))
        return pins if isinstance(pins, dict) else {}
    except (OSError, ValueError):
        return {}


def now_utc():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def checker_of(cfg):
    """(check engine, certcheck path, certcheck sha256) of a sweep.json; a folder prepared before --check-engine existed
    was checked with recheck.py (python), as run_check reads it."""
    return (cfg.get('check_engine') or 'python', cfg.get('check'), cfg.get('check_sha256'))


def first_checker_pin(checker):
    """True when nothing can have been checked with this checker: the rust engine with no certcheck-fast pinned (a sweep
    prepared without --recheck); check_rust refuses to run then."""
    return checker[0] == 'rust' and checker[2] is None


def describe_checker(checker):
    engine, path, sha = checker
    if engine == 'python':
        return 'engine python (recheck.py with the pinned certify2.py)'
    return 'engine rust, %s %s, sha256 %s' % (CHECK_CRATE, path or '(none pinned)', sha)


def prepare(out, shard, engine, search, rs_dir=None, allow_repin=False, check_engine='rust', check=None):
    if engine not in ENGINES:
        return say(False, '--engine must be rust or python, not %r' % engine)
    if engine == 'rust' and not (search and os.path.isfile(search)):
        return say(False, 'the rust engine needs --search BIN (an existing certsearch binary)')
    if check_engine not in CHECK_ENGINES:
        return say(False, '--check-engine must be rust or python, not %r' % check_engine)
    if check and not os.path.isfile(check):
        return say(False, '--check %s: no such file (the certcheck-fast binary)' % check)
    try:
        doc, cells = load_shard(shard)
    except ShardError as ex:
        return say(False, 'the shard file %s is refused: %s' % (shard, ex))
    shard_sha = fin.sha256(shard)
    os.makedirs(base(out), exist_ok=True)
    cfg_path = os.path.join(base(out), 'sweep.json')
    old = read_json(cfg_path) if os.path.exists(cfg_path) else None
    old_pins = read_pins(out)
    checker_now = fin.sha256(os.path.join(CUTS, 'certify2.py'))
    import suite
    commit = suite.commit(out)
    if old is not None:
        # prepare runs at every start of the suite (a restart, or another node taking the job over): the run must be the
        # same run; another binary or another commit only with --allow-repin, loudly
        if old.get('shard_sha256') != shard_sha:
            return say(False, 'this output folder belongs to another shard file (sha256 %s, not %s): use a new output folder' % (
                old.get('shard_sha256'), shard_sha))
        if old.get('engine') != engine:
            return say(False, 'this output folder was started with the %s engine, not %s: use a new output folder' % (old.get('engine'), engine))
        if old.get('checker_sha256') != checker_now:
            return say(False, 'this output folder was started with another certify2.py (sha256 %s, not %s): use a new output folder' % (
                old.get('checker_sha256'), checker_now))
        # a folder prepared before sweep.json recorded the commit: the commit of its pins.json
        old_commit = old['commit'] if 'commit' in old else old_pins.get('commit')
        if old_commit != commit and not allow_repin:
            return say(False, 'this output folder was started under commit %r, and this start runs commit %r: refused, nothing '
                              'changed. Pass --allow-repin to go on under the new commit (cells finished under the old one then '
                              'fail when called again), or use a new output folder' % (old_commit, commit))
        new_sha = fin.sha256(search) if search else None
        if old.get('search_sha256') != new_sha and not allow_repin:
            return say(False, 'the binary is not the one this run started with (sha256 %s, now %s): refused, nothing changed, so '
                              'that no cell mixes two binaries unasked. Pass --allow-repin to go on with the new binary (each '
                              'cell.json then lists every binary that made it), or use a new output folder' % (
                                  old.get('search_sha256'), new_sha))
        # the exact re-check: the checker pinned is the checker that runs. Another engine, another certcheck-fast (sha256) or
        # another path only with --allow-repin. A first pin is not a change: a run prepared with the rust check engine and no
        # --check (a sweep started without --recheck) could not have checked anything (check_rust refuses without a pin)
        before, now = checker_of(old), checker_of(dict(check_engine=check_engine, check=os.path.abspath(check) if check else None,
                                                       check_sha256=fin.sha256(check) if check else None))
        if before != now and not first_checker_pin(before) and not allow_repin:
            return say(False, 'the exact re-check is not the one this run started with (%s; now %s): refused, nothing changed, '
                              'so that the checker pinned is the checker that runs. Pass --allow-repin to go on with the new '
                              'checker (pins.json keeps check_history, recheck.json names the checker that ran), or use a new '
                              'output folder' % (describe_checker(before), describe_checker(now)))
    L = lib(out)
    os.makedirs(L, exist_ok=True)
    # one checker for the whole run: copied at the first prepare; a later prepare only checks that it is still the same
    for src in (os.path.join(GEN, 'rootgen.py'), os.path.join(CUTS, 'certify2.py'), os.path.join(CUTS, 'recheck.py')):
        dst = os.path.join(L, os.path.basename(src))
        if old is None or not os.path.exists(dst):
            shutil.copyfile(src, dst)
    if old is not None and fin.sha256(os.path.join(L, 'certify2.py')) != old.get('checker_sha256'):
        return say(False, '%s is not the certify2.py this run was prepared with: use a new output folder' % os.path.join(L, 'certify2.py'))
    shutil.copyfile(shard, os.path.join(base(out), 'shard.json'))
    win_sha = None
    if 'windows' in doc:
        wp = windows_path(shard, doc)
        shutil.copyfile(wp, os.path.join(base(out), 'windows.json'))
        win_sha = fin.sha256(wp)
    cfg = dict(engine=engine, search=os.path.abspath(search) if search else None, search_sha256=fin.sha256(search) if search else None,
               rs_dir=os.path.abspath(rs_dir or RS), shard=os.path.abspath(shard), shard_sha256=shard_sha, windows_sha256=win_sha,
               checker_sha256=fin.sha256(os.path.join(L, 'certify2.py')), cells=cells, commit=commit,
               check_engine=check_engine, check=os.path.abspath(check) if check else None, check_sha256=fin.sha256(check) if check else None)
    # fail closed: an engine that cannot be used stops here, before any cell has run (and before sweep.json changes)
    env = engine_env(cfg, cells[0]['t'])
    p = subprocess.run([sys.executable, os.path.join(GEN, 'engine.py'), 'check'], env=env, capture_output=True, text=True)
    print(p.stdout.strip(), flush=True)
    if p.returncode:
        print(p.stderr.strip(), flush=True)
        return say(False, 'the engine asked for (%s) cannot be used; nothing was run and the other engine was not tried' % engine)
    pins_path = os.path.join(out, 'pins.json')
    history = list(old_pins.get('binary_history') or []) if old is not None else []
    commits = list(old_pins.get('commit_history') or []) if old is not None else []
    if old is not None:
        if not commits and 'commit' in old_pins:          # pins.json of a run prepared before the history was kept
            commits = [dict(commit=old_pins['commit'], since=None)]
        if old.get('search_sha256') != cfg['search_sha256']:
            print('RE-PINNED (--allow-repin): the binary changed since the last start (%s %s -> %s %s); the cells not yet finished '
                  'run with the new one, each cell.json lists every binary that made it' % (
                      old.get('search'), old.get('search_sha256'), cfg['search'], cfg['search_sha256']), flush=True)
        elif (old.get('search'), old.get('rs_dir')) != (cfg['search'], cfg['rs_dir']):
            print('MOVED: the same binary (sha256 %s) is now at %s, the drivers in %s' % (cfg['search_sha256'], cfg['search'], cfg['rs_dir']),
                  flush=True)
        before, now = checker_of(old), checker_of(cfg)
        if before != now:
            if first_checker_pin(before):
                print('CHECKER PINNED: the exact re-check of this run is now %s (none was pinned before, so none could have '
                      'run)' % describe_checker(now), flush=True)
            else:
                print('RE-PINNED (--allow-repin): the exact re-check changed since the last start (%s -> %s); the check runs '
                      'once, after every cell, and its recheck.json names the checker that ran' % (
                          describe_checker(before), describe_checker(now)), flush=True)
        old_commit = old['commit'] if 'commit' in old else old_pins.get('commit')
        if old_commit != commit:
            print('RE-PINNED (--allow-repin): the commit changed since the last start (%r -> %r); cells finished under the old '
                  'commit fail when called again' % (old_commit, commit), flush=True)
    if not history or history[-1].get('sha256') != cfg['search_sha256']:
        history.append(dict(path=cfg['search'], sha256=cfg['search_sha256'], since=now_utc()))
    if not commits or commits[-1].get('commit') != commit:
        commits.append(dict(commit=commit, since=now_utc()))
    checks = list(old_pins.get('check_history') or []) if old is not None else []
    if old is not None and not checks:                    # pins.json of a run prepared before the history was kept
        checks = [dict(zip(('engine', 'path', 'sha256'), checker_of(old)), since=None)]
    if not checks or (checks[-1].get('engine'), checks[-1].get('path'), checks[-1].get('sha256')) != checker_of(cfg):
        checks.append(dict(zip(('engine', 'path', 'sha256'), checker_of(cfg)), since=now_utc()))
    write_json(cfg_path, cfg)
    pins = dict(status='computed, unreviewed', commit=commit, commit_history=commits,
                commit_note='' if commit else 'UNKNOWN: no program.json next to the output folder and no git checkout',
                engine=engine, engine_line=p.stdout.strip(),
                binary=dict(path=cfg['search'], sha256=cfg['search_sha256']) if engine == 'rust' else None,
                binary_history=history if engine == 'rust' else [],
                driver_dir=cfg['rs_dir'] if engine == 'rust' else GEN,
                certify2_sha256=cfg['checker_sha256'], shard_sha256=shard_sha, windows_sha256=win_sha, check_engine=check_engine,
                certcheck=dict(path=cfg['check'], sha256=cfg['check_sha256'], crate=CHECK_CRATE, mode=CHECK_MODE) if check else None,
                check_history=checks,
                switches=dict(passed_to_the_search=switches(env), removed_from_the_runner=switches(os.environ)),
                settings=fin.settings(env), python=sys.version.split()[0], numpy=version_of('numpy'), scipy=version_of('scipy'),
                maxnodes=dict(root=MAXNODES_ROOT, push=MAXNODES_PUSH, level2_default=MAXNODES_L2), push_suffix=SUFFIX,
                cells=len(cells))
    write_json(pins_path, pins)
    print('settings: %s' % (fin.settings(env) or 'none set'), flush=True)
    return say(True, '%d cells; engine %s; shard sha256 %s; checker certify2.py sha256 %s; check engine %s%s; pins in %s' % (
        len(cells), engine, shard_sha, cfg['checker_sha256'], check_engine,
        ' (%s sha256 %s)' % (CHECK_CRATE, cfg['check_sha256']) if check else '', pins_path))


# ---------------------------------------------------------------- one cell

def runs(values):
    """Maximal runs of consecutive integers, as drive2.py makes its jobs."""
    vals = sorted(values)
    out, a, b = [], vals[0], vals[0]
    for x in vals[1:]:
        if x == b + 1:
            b = x
        else:
            out.append((a, b))
            a = b = x
    out.append((a, b))
    return out


def cell_windows(cell):
    """The windows file of drive2.py for this cell alone: its key, its masks and its A_1."""
    lo, hi = certify2().a1_range(cell['t'], cell['case'], cell['L'])
    return {'t=%d %s L=%d' % (cell['t'], cell['case'], cell['L']): dict(lo=lo, hi=hi, alive={str(m): list(cell['A1']) for m in cell['masks']})}


def root_names(cell):
    C = certify2()
    names = []
    for m in cell['masks']:
        for lo, hi in runs(cell['A1']):
            for cls in C.classes(cell['case'], m):
                if C.rules(cell['case'], m, {}, cls) is None:
                    continue
                names.append('root_t%d_%s_L%d_m%d_c%d%d_%d_%d' % (cell['t'], cell['case'], cell['L'], m, cls[0], cls[1], lo, hi))
    return names


def l2_names(cell):
    return ['l2_t%d_%s_L%d_m%d_c%d%d_%d' % (cell['t'], cell['case'], cell['L'], cell['mask'], c[0], c[1], a)
            for c in cell['classes'] for a in cell['A1']]


def l2_folder(k):
    return 'l2' if k == 1 else 'l2_set%d' % k


def crashed(r):
    """A job whose result records a crash; a node budget that ran out is not a crash (as fin.crashed_jobs)."""
    return bool(r.get('err')) and 'budget' not in str(r['err'])


def node_limited(r):
    """A job stopped by its node limit: it decided nothing about the A_1 (or A_2) it did not finish."""
    return bool(r.get('err')) and 'budget' in str(r['err'])


def summarise(cell, d):
    """What the drivers wrote, read back from their result files: counts only, nothing decided.  `undecided` lists the jobs
    that the node limit stopped (with their range) and the retry attempts that ended in an error."""
    s = dict(jobs=0, crashed=[], undecided=[], folders={})
    if cell['level'] == 'root':
        rd = os.path.join(d, 'root')
        surv, excl = set(), 0
        for name in root_names(cell):
            r = read_json(os.path.join(rd, name + '.res.json'))
            s['jobs'] += 1
            excl += len(r.get('excluded') or [])
            surv.update((r['mask'], '%d%d' % tuple(r['cls']), int(a)) for a in (r.get('survivors') or {}))
            if crashed(r):
                s['crashed'].append(name)
            elif node_limited(r):
                s['undecided'].append(dict(job=name, why='node limit', A1=[r.get('lo'), r.get('hi')]))
        won = []
        for f in sorted(glob.glob(os.path.join(rd, 'fb_t%d_*_%s.res.json' % (cell['t'], SUFFIX)))):
            r = read_json(f)
            if r.get('won') is not None:
                won.append([r['mask'], '%d%d' % tuple(r['cls']), r['A1'], r['won']])
            errs = [x for x in (r.get('log') or []) if len(x) > 1 and str(x[1]).startswith('error')]
            if errs:
                s['undecided'].append(dict(job=os.path.basename(f)[:-len('.res.json')], why='retry error',
                                           attempts=[[','.join(x[0]), str(x[1])[:120]] for x in errs]))
        s['folders']['root'] = dict(first_set=cell['sets'][0], excluded_by_the_first_set=excl,
                                    survivors_of_the_first_set=sorted(surv), excluded_by_a_later_set=won)
    else:
        for k in range(1, len(cell['sets']) + 1):
            sd = os.path.join(d, l2_folder(k))
            excl = surv = 0
            for name in l2_names(cell):
                r = read_json(os.path.join(sd, name + '.res.json'))
                s['jobs'] += 1
                excl += len(r.get('excluded') or [])
                surv += len(r.get('survivors') or [])
                if crashed(r):
                    s['crashed'].append(l2_folder(k) + '/' + name)
                elif node_limited(r):
                    s['undecided'].append(dict(job=l2_folder(k) + '/' + name, why='node limit', A2=[r.get('bmin'), r.get('bmax')]))
            s['folders'][l2_folder(k)] = dict(set=cell['sets'][k - 1], a2_excluded=excl, a2_left=surv)
    return s


DEFINITION = ('t', 'case', 'L', 'level', 'mask', 'A1', 'sets', 'classes', 'maxnodes')


def definition(cell, cfg):
    """What a cell searches, as cell.json records it: compared on every later call, so that a cell is only ever skipped as
    finished for the very definition, shard file, engine and commit that finished it."""
    d = {k: cell[k] for k in DEFINITION}
    d['engine'] = cfg['engine']
    return d


def result_files(d):
    return sum(1 for _root, _dirs, files in os.walk(d) for f in files if f.endswith('.res.json'))


def note_binary(d, cfg):
    """Record in cells/<id>/binaries.json that the cell's drivers start now under this binary; returns the list.
    Each entry: sha256, the number of finished jobs (result files) that existed when it started, and the time. A cell
    with no result file yet starts a new list (the files of an earlier start that made nothing were removed), so the
    list names, in order, every binary that made jobs of the cell. The python engine runs no binary: an empty list."""
    path = os.path.join(d, 'binaries.json')
    if cfg['engine'] != 'rust':
        return []
    have = result_files(d)
    runs_ = []
    if have and os.path.exists(path):
        try:
            runs_ = list(read_json(path))
        except (OSError, ValueError, TypeError):
            runs_ = [dict(sha256=None, result_files_at_start=None, since=None, note='binaries.json could not be read')]
    if not runs_ or runs_[-1].get('sha256') != cfg['search_sha256']:
        runs_.append(dict(sha256=cfg['search_sha256'], result_files_at_start=have, since=now_utc()))
        write_json(path, runs_)
    return runs_


def run_report(out):
    """What summary.json and stages.json add for a sweep: the cells made by more than one binary (`repinned`), the
    binaries and commits of the whole run in order, and the checkers with their sha256 (pins.json)."""
    pins = read_pins(out)
    try:
        cells = load_cfg(out)['cells']
    except (SystemExit, OSError, ValueError, KeyError):
        cells = []
    repinned = []
    for c in cells:
        d = cell_dir(out, c)
        marker = os.path.join(d, 'cell.json')
        try:
            if os.path.exists(marker):
                shas, finished = read_json(marker).get('binaries') or [], True
            elif os.path.exists(os.path.join(d, 'binaries.json')):
                shas, finished = [r.get('sha256') for r in read_json(os.path.join(d, 'binaries.json'))], False
            else:
                continue
        except (OSError, ValueError, AttributeError, TypeError):
            continue
        if len(shas) > 1:
            repinned.append(dict(cell=c['id'], binaries=shas, finished=finished))
    ran = None              # the checker the last `check` ran, as its OUT/sweep/recheck.json names it (none before a check)
    try:
        rec = read_json(os.path.join(base(out), 'recheck.json'))
        ran = dict(engine=rec.get('engine'), certcheck_sha256=(rec.get('certcheck') or {}).get('sha256'),
                   certify2_sha256=rec.get('checker_sha256'))
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    return dict(repinned=repinned, binary_history=[h.get('sha256') for h in pins.get('binary_history') or []],
                commit_history=[h.get('commit') for h in pins.get('commit_history') or []],
                checkers=dict(certify2_sha256=pins.get('certify2_sha256'), check_engine=pins.get('check_engine'),
                              certcheck=pins.get('certcheck'), check_history=pins.get('check_history') or [], last_check_ran=ran))


class Budget:
    def __init__(self, minutes):
        self.end = None if minutes is None else time.time() + max(0.0, minutes) * 60

    def left(self):
        return None if self.end is None else max(0.0, (self.end - time.time()) / 60)


CLEAN_ON_STOP = []          # the folders of the cell now running: a stop removes their cut-off files before it exits


def on_stop(signum, _frame):
    """fin's stop (the whole search tree first), then the cut-off files of the cell, so that a later re-check does not fail on
    them; the cell has no cell.json, so it is not finished.  Exit 128 + signal: the step gets no row."""
    for p in list(fin.CURRENT):
        fin.stop_group(p, direct=True)
    for d in CLEAN_ON_STOP:
        try:
            fin.clean(d)
        except Exception:
            pass
    os._exit(128 + signum)


def run_cell(out, n, workers, budget_min, shard_sha=None, cell_id=None):
    cfg = load_cfg(out)
    cells = cfg['cells']
    if not 1 <= n <= len(cells):
        return say(False, 'there is no cell %d (the shard file has %d)' % (n, len(cells)))
    cell = cells[n - 1]
    # the suite names the shard file and the cell it planned; a sweep.json of another file or order is refused, not used
    if shard_sha is not None and shard_sha != cfg.get('shard_sha256'):
        return say(False, 'cell %d: the shard file of this run has sha256 %s, but %s was prepared from %s: use a new output folder' % (
            n, shard_sha, os.path.join(base(out), 'sweep.json'), cfg.get('shard_sha256')))
    if cell_id is not None and cell_id != cell['id']:
        return say(False, 'cell %d is %s in sweep.json, not %s as planned' % (n, cell['id'], cell_id))
    import suite
    commit = suite.commit(out)
    want = dict(definition=definition(cell, cfg), shard_sha256=cfg['shard_sha256'], commit=commit)
    d = cell_dir(out, cell)
    marker = os.path.join(d, 'cell.json')
    if os.path.exists(marker):
        try:
            got = read_json(marker)
        except (OSError, ValueError) as ex:
            return say(False, 'cell %s: its cell.json cannot be read (%r)' % (cell['id'], ex))
        diff = [k for k in want if got.get(k) != want[k]]
        if diff:
            return say(False, 'cell %s: cell.json was written for another %s (%s): not skipped, not run; use a new output folder' % (
                cell['id'], ' and '.join(diff), '; '.join('%s %r, now %r' % (k, got.get(k), want[k]) for k in diff)[:300]))
        if got.get('crashed'):
            return say(False, 'cell %s finished earlier, but %d jobs ended with an error (not a node limit), e.g. %s' % (
                cell['id'], len(got['crashed']), got['crashed'][0]))
        if got.get('undecided'):
            print('SWEEP OK: cell %s already finished (%s): skipped. UNDECIDED: %d jobs' % (cell['id'], marker, len(got['undecided'])), flush=True)
            return EXIT_UNDECIDED
        return say(True, 'cell %s already finished (%s): skipped' % (cell['id'], marker))
    if budget_min is not None and budget_min <= 0:
        say(True, 'cell %s skipped: the time budget is used up. PARTIAL: the cell is not finished' % cell['id'])
        return EXIT_PARTIAL
    budget = Budget(budget_min)
    os.makedirs(d, exist_ok=True)
    made_by = note_binary(d, cfg)
    env = engine_env(cfg, cell['t'])
    print('cell %s; engine %s; settings: %s' % (cell['id'], cfg['engine'], fin.settings(env) or 'none set'), flush=True)
    t0 = time.time()

    def step(cmd, folder, step_env, what):
        """(output, None) when the command finished, else (output, exit status of this step; its line already printed)."""
        CLEAN_ON_STOP[:] = [folder]
        rc, text, timed_out = fin.run_logged(cmd, step_env, budget.left())
        CLEAN_ON_STOP[:] = []
        if timed_out or rc:
            crc, _ = fin.clean(folder)            # cut-off files would make a later re-check fail
            if crc:
                return text, say(False, '%s: %s ended (%s) and clean_partial.py failed (exit %d)' % (
                    cell['id'], what, 'time budget' if timed_out else 'exit %d' % rc, crc))
        if timed_out:
            say(True, '%s: %s stopped at the time budget after %.0f s; cut-off files removed. PARTIAL: the cell is not finished' % (
                cell['id'], what, time.time() - t0))
            return text, EXIT_PARTIAL
        if rc:
            return text, say(False, '%s: %s exit %d; cut-off files removed' % (cell['id'], what, rc))
        return text, None

    if cell['level'] == 'root':
        rd = os.path.join(d, 'root')
        os.makedirs(rd, exist_ok=True)
        win = os.path.join(d, 'windows.json')
        write_json(win, cell_windows(cell))
        cmd = [sys.executable, os.path.join(GEN, 'engine.py'), 'run', 'drive2.py', lib(out), win, rd, str(workers),
               set_arg(cell['sets'][0]), str(cell['L'])]
        _text, end = step(cmd, rd, env, 'the root search')
        if end is not None:
            return end
        missing = [x for x in root_names(cell) if not os.path.exists(os.path.join(rd, x + '.res.json'))]
        if missing:
            return say(False, '%s: the root driver ended without %d of its result files, e.g. %s' % (cell['id'], len(missing), missing[0]))
        if len(cell['sets']) > 1:
            push_env = dict(env, T14CUTS_SUFFIX=SUFFIX, T14CUTS_LMAX=str(cell['L']))
            cmd = [sys.executable, os.path.join(GEN, 'engine.py'), 'run', 'push.py', lib(out), rd, str(workers), str(cell['t']),
                   str(cell['L']), str(MAXNODES_PUSH), ';'.join(set_arg(s) for s in cell['sets'][1:])]
            text, end = step(cmd, rd, push_env, 'the retry with the later sets')
            if end is not None:
                return end
            m = PUSH_RE.search(text)
            if not m:
                return say(False, '%s: the retry ended without its DONE line' % cell['id'])
            made = len(glob.glob(os.path.join(rd, 'fb_t%d_*_%s.res.json' % (cell['t'], SUFFIX))))
            if made < int(m.group(2)):
                return say(False, '%s: the retry says %s jobs but wrote %d result files' % (cell['id'], m.group(2), made))
    else:
        for k, groups in enumerate(cell['sets'], 1):
            sd = os.path.join(d, l2_folder(k))
            os.makedirs(sd, exist_ok=True)
            jobs = os.path.join(d, 'jobs_%s.json' % l2_folder(k))
            write_json(jobs, [[cell['t'], cell['case'], cell['L'], cell['mask'], c, a, sd, groups, cell['maxnodes']]
                              for c in cell['classes'] for a in cell['A1']])
            cmd = [sys.executable, os.path.abspath(__file__), 'l2run', lib(out), sd, str(workers), jobs]
            _text, end = step(cmd, sd, env, 'level 2 with set %d (%s)' % (k, set_arg(groups)))
            if end is not None:
                return end
            missing = [x for x in l2_names(cell) if not os.path.exists(os.path.join(sd, x + '.res.json'))]
            if missing:
                return say(False, '%s: level 2 ended without %d of its result files, e.g. %s' % (cell['id'], len(missing), missing[0]))
    summary = summarise(cell, d)
    summary.update(want, cell=cell['id'], n=n, sec=round(time.time() - t0, 1), search_sha256=cfg['search_sha256'],
                   binaries=[r['sha256'] for r in made_by], binary_runs=made_by,
                   status=('the drivers finished this cell' + (', with jobs that decided nothing (undecided)' if summary['undecided'] else '')
                           + (', with crashed jobs' if summary['crashed'] else '') + '; computed, unreviewed, not checked here'))
    # Written also for a cell with crashed jobs: the drivers did finish, and the record of the crash is what a later call reads
    # to fail again. Not writing it would leave the cell "unfinished", and a rerun would skip the crashed jobs (their result
    # files exist) and could then look clean.
    write_json(marker, summary)
    if summary['crashed']:
        return say(False, '%s finished, but %d jobs ended with an error (not a node limit), e.g. %s' % (
            cell['id'], len(summary['crashed']), summary['crashed'][0]))
    if summary['undecided']:
        print('SWEEP OK: %s finished in %.0f s: %d jobs. UNDECIDED: %d jobs decided nothing (node limit or retry error), see %s' % (
            cell['id'], summary['sec'], summary['jobs'], len(summary['undecided']), marker), flush=True)
        return EXIT_UNDECIDED
    return say(True, '%s finished in %.0f s: %d jobs' % (cell['id'], summary['sec'], summary['jobs']))


def l2run(lib_dir, d, workers, jobs_file):
    """Internal: run the level-2 driver's job() of the engine on a list of jobs, in parallel.  The environment is the
    engine environment of the cell (engine.import_driver resolves it and fails closed)."""
    sys.argv = [sys.argv[0], lib_dir]             # the drivers read LIB from argv[1] when they are imported
    sys.path.insert(0, lib_dir)
    sys.path.insert(0, GEN)
    import engine
    try:
        eng, mod = engine.import_driver('drive_l2')
    except engine.EngineError as ex:
        print('ERROR: %s' % ex, flush=True)
        return 1
    print(eng.line(), flush=True)
    jobs = [(t, case, L, mask, tuple(cls), a, out, tuple(groups), mx) for t, case, L, mask, cls, a, out, groups, mx in read_json(jobs_file)]
    for j in jobs:
        if j[6] != d:
            print('ERROR: a job writes to %s, not to %s' % (j[6], d), flush=True)
            return 1
    from multiprocessing import Pool
    n = 0
    with Pool(max(1, workers)) as p:
        for r in p.imap_unordered(mod.job, jobs):
            n += 1
            print('%s L=%d mask=%d cls=%s A1=%d: A_2 %d..%d: excluded %d, survive %d, %.0fs %s' % (
                r['case'], r['L'], r['mask'], r['cls'], r['A1'], r['bmin'], r['bmax'], len(r['excluded']), len(r['survivors']),
                r['sec'], r.get('err') or ''), flush=True)
    print('DONE level 2: %d jobs' % n, flush=True)
    return 0


# ---------------------------------------------------------------- the exact re-check

CERT_SUFFIXES = ('.jsonl', '.jsonl.gz')     # what certcheck and recheck.py read as certificate files
RESULT_SUFFIX = '.res.json'
SUBFOLDER_RE = re.compile(r'root|l2|l2_set([2-9]|[1-9][0-9]+)')


def count_records(path):
    """(certificate lines, split lines, problem or None) of one certificate file.  A split is a line whose JSON object has
    "type": "split"; every other non-empty line counts as a certificate.  Only lines that contain the word split are
    parsed (a split record cannot be written without it); the exact checker parses every line, fails a certificate that
    does not hold and counts a record that is neither a certificate nor a split as unusable, which fails the check too,
    and its certificate count must then still match this one (rust: per group; python: per folder)."""
    import gzip
    certs = splits = 0
    try:
        with (gzip.open(path, 'rt') if path.endswith('.gz') else open(path)) as f:
            for n, line in enumerate(f, 1):
                text = line.strip()
                if not text:
                    continue
                if 'split' in text:
                    try:
                        rec = json.loads(text)
                    except ValueError:
                        return certs, splits, 'line %d is not JSON' % n
                    if isinstance(rec, dict) and rec.get('type') == 'split':
                        splits += 1
                        continue
                certs += 1
    except (OSError, EOFError, UnicodeDecodeError) as ex:
        return certs, splits, 'cannot be read: %r' % (ex,)
    return certs, splits, None


def certificate_inventory(out):
    """Every certificate the result files under cells/ promise, file by file, and every reason the files do not match.
    Returns dict(problems=[...], folders={folder: dict(expected=certificates in its files, files={certificate file name:
    certificate lines})}).  The rules (the drivers: gen/drive2.py, push.py, drive_l2.py and the rs_*.py drivers with
    `certsearch root|one|l2` write NAME.res.json next to NAME.jsonl, the result file last):

      root_NAME.res.json  "leaves": n.  NAME.jsonl holds exactly n certificate lines (and any number of splits).  Both
                          drivers count a leaf when they write it (rootgen.Search.emit; search.rs emit: nleaf), on an
                          error too; an rs_ job whose binary died has leaves 0 and no NAME.jsonl (rsbin.drop_partial),
                          so a missing file is 0 lines, which only "leaves": 0 allows.
      fb_NAME.res.json    "won" not null: NAME.jsonl exists with at least 1 certificate line.  The result file does not
                          say how many (push.py and rs_push.py keep no count), so a won retry is checked for at least
                          one.  "won" null: no NAME.jsonl (push.py writes it only for a set that won).
      l2_NAME.res.json    "records": n.  NAME.jsonl holds exactly n lines, certificates and splits together (both drivers
                          count every record they write: len(s.records), search.rs nrec), and at least 1 certificate if
                          "excluded" is not empty.  It cannot tell a missing certificate from one replaced by a split:
                          the result file does not count them apart.

    A result file that cannot be read or lacks its count, a certificate file without a result file, two certificate
    files for one result, a result file of another kind and a folder other than root, l2 or l2_set<k> are problems."""
    problems, folders = [], {}
    for f in sorted(glob.glob(os.path.join(base(out), 'cells', '*', '*'))):
        if not os.path.isdir(f):
            continue
        rel = os.path.relpath(f, base(out))
        names = sorted(os.listdir(f))
        results = {n[:-len(RESULT_SUFFIX)] for n in names if n.endswith(RESULT_SUFFIX)}
        certs = {}
        for n in names:
            for suf in CERT_SUFFIXES:
                if n.endswith(suf):
                    certs.setdefault(n[:-len(suf)], []).append(n)
        if not results and not certs:
            continue
        if not SUBFOLDER_RE.fullmatch(os.path.basename(f)):
            problems.append('%s: a folder of result or certificate files the sweep does not make (root, l2 or l2_set<k>)' % rel)
            continue
        files = {}
        for stem in sorted(set(certs) - results):
            problems.append('%s/%s: a certificate file with no result file' % (rel, certs[stem][0]))
        for stem in sorted(results):
            where = '%s/%s%s' % (rel, stem, RESULT_SUFFIX)
            try:
                r = read_json(os.path.join(f, stem + RESULT_SUFFIX))
                if not isinstance(r, dict):
                    raise ValueError('not a JSON object')
            except (OSError, ValueError) as ex:
                problems.append('%s cannot be read (%s): the certificates it promises are not known' % (where, ex))
                continue
            mine = certs.get(stem, [])
            if len(mine) > 1:
                problems.append('%s: two certificate files for one result: %s' % (where, ', '.join(mine)))
                continue
            c = s = 0
            if mine:
                c, s, why = count_records(os.path.join(f, mine[0]))
                if why:
                    problems.append('%s/%s %s' % (rel, mine[0], why))
                    continue
                files[mine[0]] = c
            held = ('its certificate file %s holds %d certificate lines' % (mine[0], c)) if mine else 'it has no certificate file'
            if stem.startswith('root_'):
                n = r.get('leaves')
                if not is_int(n) or n < 0:
                    problems.append('%s has no "leaves" count (%r)' % (where, n))
                elif c != n:
                    problems.append('%s says %d leaves, but %s' % (where, n, held))
            elif stem.startswith('fb_'):
                if 'won' not in r:
                    problems.append('%s has no "won"' % where)
                elif r['won'] is not None and c < 1:
                    problems.append('%s won with %s, but %s' % (where, r['won'], held))
                elif r['won'] is None and mine:
                    problems.append('%s did not win, but has the certificate file %s' % (where, mine[0]))
            elif stem.startswith('l2_'):
                n = r.get('records')
                if not is_int(n) or n < 0:
                    problems.append('%s has no "records" count (%r)' % (where, n))
                elif c + s != n:
                    problems.append('%s says %d records, but %s' % (where, n, (
                        'its certificate file %s holds %d (%d certificates, %d splits)' % (mine[0], c + s, c, s)) if mine else held))
                elif r.get('excluded') and c < 1:
                    problems.append('%s excluded %d values of A_2, but %s' % (where, len(r['excluded']), held))
            else:
                problems.append('%s: a result file the drivers do not write (root_, fb_ or l2_)' % where)
        folders[f] = dict(expected=sum(files.values()), files=files)
    return dict(problems=problems, folders=folders)


def inventory_failed(out, engine, inv, extra):
    """The check ends before any checker runs: the result files and the certificate files do not match."""
    rec = dict(engine=engine, failed_folders=inv['problems'], count_problems=len(inv['problems']), certificates=0, note=NO_CLAIMS,
               why='the per-file count failed before any checker ran: every result file must have exactly the certificate '
                   'lines it promises', **extra)
    write_json(os.path.join(base(out), 'recheck.json'), rec)
    return say(False, '%d problems in the per-file count, nothing checked: %s' % (len(inv['problems']), '; '.join(inv['problems'][:3])))


STALL_MIN = 10.0          # check, python engine: a folder whose recheck.py prints nothing and idles this long is stopped
STALL_CPU_SHARE = 0.05    # "idles": its process group used less than this share of one core between two looks
WATCH_POLL_SEC = 5.0      # how often the watchdog looks
DEAD_WORKER = 'unknown record type at '      # certify2.py raises SystemExit with this; in a pool worker that hangs recheck.py
NO_CLAIMS = 'certificates only: this run makes no claim, so none is checked'


def group_cpu_sec(pgid):
    """CPU seconds used so far by the live processes of process group pgid (and the children they have collected), read
    from /proc; None where there is no /proc (the CPU test is then off)."""
    if not os.path.isdir('/proc/self'):
        return None
    tick = os.sysconf('SC_CLK_TCK') if hasattr(os, 'sysconf') else 100
    total = 0
    for name in os.listdir('/proc'):
        if not name.isdigit():
            continue
        try:
            with open('/proc/%s/stat' % name) as f:
                rest = f.read().rsplit(')', 1)[1].split()
        except (OSError, IndexError):
            continue                       # gone meanwhile
        if len(rest) > 14 and rest[2] == str(pgid):
            total += sum(int(x) for x in rest[11:15])     # utime, stime, cutime, cstime
    return total / float(tick)


class Watch:
    """The watchdog of one recheck.py call (fin.run_logged calls it every `poll` seconds with the output so far).
    It stops the call, and keeps the reason in `why`, when
      - a line says certify2.py met a record type it does not know: certify2.py then raises SystemExit, which ends the
        multiprocessing pool worker of recheck.py without an answer, and recheck.py waits for it for ever; or
      - for `stall_sec` seconds the call printed nothing and its process group used less than STALL_CPU_SHARE of one
        core in every interval between two looks (never where /proc cannot be read: a long check is not a stall)."""

    def __init__(self, stall_sec, poll=None):
        self.stall_sec, self.poll = stall_sec, poll or WATCH_POLL_SEC
        self.why, self.seen = None, 0
        self.since = self.last_t = time.time()
        self.last_cpu = None

    def __call__(self, p, lines):
        new, self.seen = lines[self.seen:], len(lines)
        for line in new:
            if line.startswith(DEAD_WORKER):
                self.why = ('certify2.py cannot read a record (%s): it raises SystemExit, which ends a pool worker of recheck.py '
                            'without an answer, so recheck.py would wait for ever; stopped at once' % line.strip()[:160])
                return self.why
        now, cpu = time.time(), group_cpu_sec(p.pid)
        busy = cpu is None or self.last_cpu is None or cpu - self.last_cpu >= STALL_CPU_SHARE * (now - self.last_t)
        if new or busy:
            self.since = now
        self.last_t, self.last_cpu = now, cpu
        if self.stall_sec and now - self.since >= self.stall_sec:
            self.why = ('recheck.py printed nothing and its processes used under %d%% of one core for %.0f s: stopped as a stall '
                        '(not a slow check, which keeps a core busy)' % (100 * STALL_CPU_SHARE, now - self.since))
            return self.why
        return None


def certificate_folders(out):
    """The folders the checkers read (those with certificate files).  A folder with result files and no certificate file
    is not one, but certificate_inventory still counts what its result files promise."""
    return sorted(f for f in glob.glob(os.path.join(base(out), 'cells', '*', '*')) if os.path.isdir(f)
                  and any(glob.glob(os.path.join(f, '*' + suf)) for suf in CERT_SUFFIXES))


def run_check(out, workers, stall_min=STALL_MIN):
    cfg = load_cfg(out)
    finished = [c['id'] for c in cfg['cells'] if os.path.exists(os.path.join(cell_dir(out, c), 'cell.json'))]
    unfinished = [c['id'] for c in cfg['cells'] if c['id'] not in finished]
    folders = certificate_folders(out)
    if not folders:
        return say(False, 'no certificate files under %s' % os.path.join(base(out), 'cells'))
    # a folder prepared before the option existed was checked with recheck.py
    if (cfg.get('check_engine') or 'python') == 'rust':
        return check_rust(out, cfg, folders, max(1, workers), finished, unfinished)
    return check_python(out, cfg, folders, max(1, workers), finished, unfinished, stall_min)


# ---------------------------------------------------------------- the exact re-check with rust/certcheck-fast

class CheckError(Exception):
    pass


CELL_FILE_RE = re.compile(r'(?:root|fb|l2)_t(\d+)_(A0|A1|B0|B1)_L(\d+)_m(\d+)_')
SUMMARY_RE = re.compile(r'^groups (\d+); certificates: (\d+) checked, (\d+) failed; root claims: (\d+) checked, (\d+) uncovered; '
                        r'leaf claims: (\d+) checked, (\d+) uncovered$', re.M)
FAST_RE = re.compile(r'^fast path: (\d+) accepted, (\d+) left to the exact function; disagreements \(CERTCHECK_MODE=both\): (\d+);', re.M)
UNUSABLE_RE = re.compile(r'; unusable records: (\d+);', re.M)
PASSED_LINE = 'RESULT: all certificates passed, all claims covered'
# In folder mode certcheck adds ' (N entries not read)' when it ignored entries that are not certificate files, as the
# .res.json files beside the certificates always are; nothing else may follow.
PASSED_RE = re.compile(re.escape(PASSED_LINE) + r'( \(\d+ entries not read\))?')


def group_of(name):
    """The group certcheck puts a file in (its cell_of_name): 'cell T CASE L MASK', 'file NAME', or None for a claims
    file (its records join the groups of their own cells)."""
    m = CELL_FILE_RE.match(name)
    if m:
        return 'cell %d %s %d %d' % (int(m.group(1)), m.group(2), int(m.group(3)), int(m.group(4)))
    return None if name.startswith('claims') else 'file %s' % name


def view_slot(folder):
    """Which flat view a folder of a cell goes to: root/ and l2/ to view 1, l2_set<k>/ to view k (the level-2 driver gives
    the files of every set the same names, so the sets cannot share one flat folder)."""
    sub = os.path.basename(folder)
    if sub in ('root', 'l2'):
        return 1
    m = re.fullmatch(r'l2_set([0-9]+)', sub)
    if m and int(m.group(1)) >= 2:
        return int(m.group(1))
    raise CheckError('%s: a folder of certificates the sweep does not make (root, l2 or l2_set<k>): refused' % folder)


def build_views(out, folders):
    """certcheck reads one flat folder. The flat views are OUT/sweep/check_view/set<k>/: a symbolic link (or, where links
    cannot be made, a hard link) per certificate file, never a copy. Built afresh at every check. Two folders that give the
    same file name to one view fail closed. Returns {k: (view folder, {file name: (folder, path)})}."""
    root = os.path.join(base(out), 'check_view')
    shutil.rmtree(root, ignore_errors=True)
    if os.path.lexists(root):
        raise CheckError('%s cannot be emptied' % root)
    plan = {}
    for f in folders:
        k = view_slot(f)
        for path in sorted(glob.glob(os.path.join(f, '*.jsonl')) + glob.glob(os.path.join(f, '*.jsonl.gz'))):
            name = os.path.basename(path)
            have = plan.setdefault(k, {})
            if name in have:
                raise CheckError('two folders give the file name %s to one flat view: %s and %s; refused, nothing was checked' % (
                    name, os.path.relpath(have[name][0], base(out)), os.path.relpath(f, base(out))))
            have[name] = (f, os.path.abspath(path))
    views = {}
    for k, files in sorted(plan.items()):
        d = os.path.join(root, 'set%d' % k)
        os.makedirs(d)
        for name, (_f, path) in files.items():
            try:
                os.symlink(path, os.path.join(d, name))
            except OSError:
                try:
                    os.link(path, os.path.join(d, name))
                except OSError as ex:
                    raise CheckError('cannot link %s into %s (no copy is made): %r' % (path, d, ex))
        views[k] = (d, files)
    return views


def read_certcheck(rc, text, planned):
    """What one certcheck run says, and every reason it does not pass: (facts, problems). planned: the groups the view
    must hold. Strict on purpose: the exit status, the summary line (exactly one), the fast-path line of mode both (no
    disagreement, no FASTBUG line), no unusable record, the RESULT line, and a CERTCHECK_GROUP line for exactly the
    planned groups whose certificates add up to the summary's."""
    problems = []
    facts = dict(rc=rc)
    if rc != 0:
        problems.append('exit %s' % rc)
    summ = SUMMARY_RE.findall(text)
    if len(summ) != 1:
        problems.append('%d summary lines (one expected)' % len(summ))
    else:
        g, n, f, c, u, lc, lu = (int(x) for x in summ[0])
        facts.update(groups=g, certificates=n, failed=f, claims=c, uncovered=u, leaf_claims=lc, leaf_uncovered=lu)
        if f:
            problems.append('%d certificates failed' % f)
        if u or lu:
            problems.append('claims uncovered: %d root, %d leaf' % (u, lu))
        if g != len(planned):
            problems.append('%d groups checked, %d in the view' % (g, len(planned)))
    fast = FAST_RE.findall(text)
    if len(fast) != 1:
        problems.append('%d fast-path lines (one expected)' % len(fast))
    else:
        acc, left, dis = (int(x) for x in fast[0])
        facts['fast_path'] = dict(accepted=acc, left_to_exact=left, disagreements=dis)
        if dis:
            problems.append('%d disagreements between the fast path and the exact function' % dis)
    bugs = [l for l in text.splitlines() if l.startswith('FASTBUG')]
    facts['fastbug_lines'] = len(bugs)
    if bugs:
        problems.append('%d FASTBUG lines, e.g. %s' % (len(bugs), bugs[0][:120]))
    unusable = UNUSABLE_RE.findall(text)
    facts['unusable_records'] = int(unusable[0]) if len(unusable) == 1 else None
    if len(unusable) != 1 or int(unusable[0]):
        problems.append('unusable records: %s' % (unusable or 'line not found'))
    if 'CLAIMS WITHOUT CERTIFICATE FILES' in text:
        problems.append('claims without certificate files')
    if not any(PASSED_RE.fullmatch(line) for line in text.splitlines()):
        problems.append('no line %r' % PASSED_LINE)
    listed, groups = None, {}
    for line in text.splitlines():
        try:
            if line.startswith('CERTCHECK_GROUPS '):
                listed = [g['name'] for g in json.loads(line.split(' ', 1)[1])['groups']]
            elif line.startswith('CERTCHECK_GROUP '):
                g = json.loads(line.split(' ', 1)[1])
                groups[g['name']] = g
        except (ValueError, KeyError, TypeError):
            problems.append('a progress line cannot be read: %s' % line[:120])
    facts['group_lines'] = groups
    if listed is None or sorted(listed) != sorted(planned):
        problems.append('certcheck listed groups %s, the view holds %s' % (
            None if listed is None else sorted(listed)[:4], sorted(planned)[:4]))
    if sorted(groups) != sorted(planned):
        problems.append('groups without a result line: %s' % sorted(set(planned) - set(groups))[:4])
    bad = sorted(n for n, g in groups.items() if g.get('failed'))
    if bad:
        problems.append('groups failed: %s' % ', '.join(bad[:4]))
    if 'certificates' in facts and sum(int(g.get('certs') or 0) for g in groups.values()) != facts['certificates']:
        problems.append('the group lines add up to %d certificates, the summary says %d' % (
            sum(int(g.get('certs') or 0) for g in groups.values()), facts['certificates']))
    return facts, problems


def group_lines_wanted(name_counts):
    """{group: certificate lines} from (certificate file name, its certificate lines); claims files belong to no group."""
    want = {}
    for name, n in name_counts:
        g = group_of(name)
        if g:
            want[g] = want.get(g, 0) + n
    return want


def group_count_problems(facts, want, planned):
    """The per-group rule of the rust check: for every planned group with a result line, the certificates certcheck counted
    must EQUAL the certificate lines of the group's files (a missing result line is read_certcheck's problem)."""
    out = []
    for g in planned:
        got = (facts.get('group_lines') or {}).get(g)
        if got is not None and int(got.get('certs') or 0) != want.get(g, 0):
            out.append('group %s: certcheck counted %d certificates, the files hold %d certificate lines' % (
                g, int(got.get('certs') or 0), want.get(g, 0)))
    return out


def check_rust(out, cfg, folders, workers, finished, unfinished):
    binpath, pin = cfg.get('check'), cfg.get('check_sha256')
    if not binpath or not os.path.isfile(binpath):
        return say(False, 'the rust check engine needs the %s binary pinned by prepare (--check BIN); there is none at %r' % (
            CHECK_CRATE, binpath))
    now = fin.sha256(binpath)
    if now != pin:
        return say(False, '%s was replaced since prepare (sha256 %s, pinned %s): not run' % (binpath, now, pin))
    try:
        views = build_views(out, folders)
    except CheckError as ex:
        return say(False, str(ex))
    inv = certificate_inventory(out)
    if inv['problems']:
        return inventory_failed(out, 'rust', inv, dict(mode=CHECK_MODE, certcheck=dict(path=binpath, sha256=pin, crate=CHECK_CRATE),
                                                       ran=False))
    env = dict(os.environ, CERTCHECK_MODE=CHECK_MODE, CERTCHECK_PROGRESS='1')
    for k in ('CERTCHECK_SKIP', 'CERTCHECK_WORST_START'):      # nothing may be skipped, nothing carried over
        env.pop(k, None)
    bad, runs_, total = [], {}, dict(certificates=0, failed=0, claims=0, uncovered=0, leaf_uncovered=0, accepted=0, left_to_exact=0,
                                     disagreements=0)
    for k, (d, files) in sorted(views.items()):
        planned = sorted({g for g in map(group_of, files) if g})
        print('certcheck (%s, mode %s) on %s: %d files, %d groups, %d threads' % (CHECK_CRATE, CHECK_MODE, d, len(files), len(planned),
                                                                                 workers), flush=True)
        rc, text, _cut = fin.run_logged([binpath, d, str(workers)], env)
        facts, problems = read_certcheck(rc, text, planned)
        runs_[k] = (facts, problems)
        for key in ('certificates', 'failed', 'claims', 'uncovered', 'leaf_uncovered'):
            total[key] += int(facts.get(key) or 0)
        for key in ('accepted', 'left_to_exact', 'disagreements'):
            total[key] += int((facts.get('fast_path') or {}).get(key) or 0)
        if problems:
            bad.append('view set%d: %s' % (k, '; '.join(problems[:4])))
        # per group, exactly: the certificates certcheck counted are the certificate lines of the group's files
        want = group_lines_wanted((name, inv['folders'][f]['files'].get(name, 0)) for name, (f, _p) in files.items())
        bad += ['view set%d, %s' % (k, p) for p in group_count_problems(facts, want, planned)]
    # per folder: the counts of the groups that hold only its files (certcheck reports per group, and one group can
    # gather the files of several cells: then the folder has no counts of its own, and only the total is checked)
    owners = {}
    for k, (_d, files) in views.items():
        for name, (f, _p) in files.items():
            owners.setdefault((k, group_of(name)), set()).add(f)
    expected_all = 0
    for f in folders:
        k = view_slot(f)
        facts, problems = runs_[k]
        names = [n for n, (g, _p) in views[k][1].items() if g == f]
        mine = sorted({group_of(n) for n in names})
        own = None not in mine and all(owners[(k, g)] == {f} for g in mine)
        expect = inv['folders'][f]['expected']
        expected_all += expect
        verdict = dict(engine='rust', mode=CHECK_MODE, rc=facts.get('rc'), certcheck_sha256=pin, view='set%d' % k, files=len(names),
                       groups=mine, counts_of_its_own=own, at_least_expected=expect, certificates_in_files=expect,
                       per_file_count='passed', view_problems=problems, note=NO_CLAIMS)
        rel = os.path.relpath(f, base(out))
        if own:
            lines = [facts['group_lines'].get(g) or {} for g in mine]
            verdict.update(certificates=sum(int(x.get('certs') or 0) for x in lines),
                           failed=sum(int(x.get('certs_failed') or 0) for x in lines),
                           claims=sum(int(x.get('claims') or 0) for x in lines),
                           uncovered=sum(int(x.get('claims_uncovered') or 0) for x in lines),
                           leaf_uncovered=sum(int(x.get('leaf_claims_uncovered') or 0) for x in lines))
            if verdict['certificates'] < expect:
                bad.append('%s: %d certificates checked, but the result files imply at least %d' % (rel, verdict['certificates'], expect))
            elif verdict['certificates'] > expect:
                bad.append('%s: %d certificates checked, but its files hold %d certificate lines' % (rel, verdict['certificates'], expect))
        else:
            verdict['certificates'] = None
            verdict['why_no_counts'] = 'a group of certcheck holds files of other folders too (or a claims file): see the total'
        write_json(os.path.join(f, 'recheck.json'), verdict)
    if total['certificates'] < expected_all:
        bad.append('%d certificates checked in all, but the result files imply at least %d' % (total['certificates'], expected_all))
    elif total['certificates'] > expected_all:
        bad.append('%d certificates checked in all, but the files hold %d certificate lines' % (total['certificates'], expected_all))
    if unfinished:
        bad.append('cells not finished, so not covered: %s' % ', '.join(unfinished[:5]))
    rec = dict(engine='rust', mode=CHECK_MODE, certcheck=dict(path=binpath, sha256=pin, crate=CHECK_CRATE), folders=len(folders),
               per_file_count=dict(result_folders=len(inv['folders']), certificates_in_files=expected_all, problems=0),
               views={'set%d' % k: dict(folder=d, files=len(files), rc=runs_[k][0].get('rc'), problems=runs_[k][1],
                                        fast_path=runs_[k][0].get('fast_path'), groups=runs_[k][0].get('groups'))
                      for k, (d, files) in views.items()},
               failed_folders=bad, cells_covered=finished, cells_not_finished=unfinished, note=NO_CLAIMS,
               claims_note='certcheck counts "uncovered" for claim records only; this run writes none, so 0 claims and 0 '
                           'uncovered is what a pass looks like here, and "all claims covered" in its RESULT line is about no claim',
               **total)
    write_json(os.path.join(base(out), 'recheck.json'), rec)
    if bad:
        return say(False, '%d problems: %s' % (len(bad), '; '.join(bad[:3])))
    return say(True, '%d folders in %d flat views, %d certificates checked, 0 failed; fast path and exact function agree '
                     '(0 disagreements, %d left to the exact function) (certificates only, no claims); checker %s sha256 %s' % (
                         len(folders), len(views), total['certificates'], total['left_to_exact'], CHECK_CRATE, pin))


def recheck_folders(out, folders, workers, stall_min):
    """recheck.py on every folder, up to `workers` folders at a time (each folder's groups get workers // that many
    processes, at least 1). One folder at a time streams its output; several print each folder's output when it ends.
    Returns {folder: (exit code, output, watchdog reason or None)} ."""
    k = max(1, min(workers, len(folders)))
    nproc = max(1, workers // k)
    lock = threading.Lock()

    def one(f):
        w = Watch(stall_min * 60) if stall_min else None
        rc, text, stopped = fin.run_logged([sys.executable, os.path.join(lib(out), 'recheck.py'), f, str(nproc)], dict(os.environ),
                                           watchdog=w, echo=k == 1)
        why = w.why if (w and stopped) else None
        if k > 1:
            with lock:
                print('---- recheck.py %s: exit %s%s' % (os.path.relpath(f, base(out)), rc, '; ' + why if why else ''), flush=True)
                sys.stdout.write(text if text.endswith('\n') or not text else text + '\n')
                sys.stdout.flush()
        elif why:
            print('---- %s: %s' % (os.path.relpath(f, base(out)), why), flush=True)
        return f, (rc, text, why)
    if k == 1:
        return dict(one(f) for f in folders)
    from concurrent.futures import ThreadPoolExecutor
    print('recheck.py on %d folders, %d at a time, %d processes each' % (len(folders), k, nproc), flush=True)
    with ThreadPoolExecutor(max_workers=k) as ex:
        return dict(ex.map(one, folders))


def check_python(out, cfg, folders, workers, finished, unfinished, stall_min):
    inv = certificate_inventory(out)
    if inv['problems']:
        return inventory_failed(out, 'python', inv, dict(checker_sha256=[], ran=False))
    total = dict(folders=0, certificates=0, failed=0, claims=0, uncovered=0, leaf_uncovered=0)
    bad, shas = [], set()
    ran = recheck_folders(out, folders, workers, stall_min)
    for f in folders:
        rc, text, why = ran[f]
        sha = re.search(r'certify2\.py sha256 ([0-9a-f]{64})', text)
        got = fin.parse_check(text)
        expect = inv['folders'][f]['expected']
        verdict = dict(rc=rc, engine='python', checker_sha256=sha.group(1) if sha else None, at_least_expected=expect,
                       certificates_in_files=expect, per_file_count='passed', note=NO_CLAIMS, **(got or {}))
        if why:
            verdict['stopped'] = why
        write_json(os.path.join(f, 'recheck.json'), verdict)
        rel = os.path.relpath(f, base(out))
        shas.add(verdict['checker_sha256'])
        total['folders'] += 1
        if got:
            for k in ('certificates', 'failed', 'claims', 'uncovered', 'leaf_uncovered'):
                total[k] += got[k]
        if why:
            bad.append('%s: %s' % (rel, why))
        elif rc or not got or got['failed'] or got['uncovered'] or got['leaf_uncovered']:
            bad.append('%s: exit %d, %s' % (rel, rc, got or 'summary line not found'))
        elif got['certificates'] < expect:
            bad.append('%s: %d certificates checked, but the result files imply at least %d' % (rel, got['certificates'], expect))
    if unfinished:
        bad.append('cells not finished, so not covered: %s' % ', '.join(unfinished[:5]))
    total.update(engine='python', checker_sha256=sorted(s for s in shas if s), failed_folders=bad, cells_covered=finished,
                 per_file_count=dict(result_folders=len(inv['folders']), certificates_in_files=sum(
                     inv['folders'][f]['expected'] for f in folders), problems=0),
                 cells_not_finished=unfinished, note=NO_CLAIMS)
    write_json(os.path.join(base(out), 'recheck.json'), total)
    if bad:
        return say(False, '%d of %d folders: %s' % (len(bad), len(folders), '; '.join(bad[:3])))
    if shas != {cfg['checker_sha256']}:
        return say(False, 'the checker that ran (%s) is not the one prepared (%s)' % (sorted(map(str, shas)), cfg['checker_sha256']))
    return say(True, '%d folders, %d certificates checked, 0 failed (certificates only, no claims); checker certify2.py sha256 %s' % (
        len(folders), total['certificates'], cfg['checker_sha256']))


# ---------------------------------------------------------------- command line

def budget_arg(text):
    if text is None or str(text).lower() == 'none':
        return None
    return float(text)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ['l2run']:
        if len(argv) != 5:
            print('usage: sweep.py l2run LIB DIR WORKERS JOBS.json', file=sys.stderr)
            return 2
        return l2run(argv[1], argv[2], int(argv[3]), argv[4])
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('step', choices=('validate', 'prepare', 'cell', 'check'))
    ap.add_argument('target', help='validate: the shard file; the other steps: the output folder')
    ap.add_argument('--shard', help='prepare: the shard file')
    ap.add_argument('--engine', default='rust', help='prepare: rust (default) or python')
    ap.add_argument('--search', help='prepare: the certsearch binary (rust engine)')
    ap.add_argument('--rs-dir', help='prepare: the folder of the rs_*.py drivers (default: rust/certsearch/drivers of this checkout; for tests)')
    ap.add_argument('--check-engine', default='rust', help='prepare: the exact re-check of `check`: rust (default, %s in mode '
                                                           '%s) or python (recheck.py)' % (CHECK_CRATE, CHECK_MODE))
    ap.add_argument('--check', help='prepare: the %s binary of the rust check engine (pinned to its sha256)' % CHECK_CRATE)
    ap.add_argument('--allow-repin', action='store_true',
                    help='prepare: go on although the binary, the commit or the exact re-check (engine, certcheck-fast '
                         'sha256 or path) differs from the first start (refused without it)')
    ap.add_argument('--cell', type=int, help='cell: its number in the shard file, from 1')
    ap.add_argument('--workers', type=int, default=os.cpu_count() or 1)
    ap.add_argument('--budget-min', type=budget_arg, help='cell: stop after this many minutes (none: no limit)')
    ap.add_argument('--shard-sha256', help='cell: the sha256 of the shard file the suite planned from (refused if sweep.json differs)')
    ap.add_argument('--cell-id', help='cell: the id the suite planned for this number (refused if sweep.json differs)')
    ap.add_argument('--stall-min', type=float, default=STALL_MIN,
                    help='check, python engine: stop a folder whose recheck.py prints nothing and idles this many minutes '
                         '(default %g; 0: off)' % STALL_MIN)
    a = ap.parse_args(argv)
    if a.step == 'validate':
        try:
            _doc, cells = load_shard(a.target)
        except ShardError as ex:
            return say(False, str(ex))
        for c in cells:
            print('%-28s A1 %s; sets %s%s' % (c['id'], ','.join('%d..%d' % r if r[0] != r[1] else str(r[0]) for r in runs(c['A1'])),
                                             ' | '.join(set_arg(s) for s in c['sets']),
                                             '' if c['classes'] is None else '; classes %s' % ','.join('%d%d' % tuple(x) for x in c['classes'])))
        return say(True, '%d cells' % len(cells))
    out = os.path.abspath(a.target)
    old = {}
    if os.name == 'posix' and threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGTERM, signal.SIGINT):    # the suite stops a step with SIGTERM: stop the search tree, then leave
            old[sig] = signal.signal(sig, on_stop)
    try:
        if a.step == 'prepare':
            if not a.shard:
                ap.error('prepare needs --shard')
            return prepare(out, a.shard, a.engine, a.search, a.rs_dir, a.allow_repin, a.check_engine, a.check)
        if a.step == 'cell':
            if a.cell is None:
                ap.error('cell needs --cell N')
            return run_cell(out, a.cell, max(1, a.workers), a.budget_min, a.shard_sha256, a.cell_id)
        return run_check(out, max(1, a.workers), a.stall_min)
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)


if __name__ == '__main__':
    sys.exit(main())
