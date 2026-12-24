#!/usr/bin/env python3
"""The steps of the `fin` suite of suite.py: what ops/fin.sh does after a root search, as dashboard steps with a time limit.

  python3 fin.py prepare OUT --results DIR --windows FILE --engine rust|python [--search BIN] [--lmin N] [--sets S]
  python3 fin.py redo|fallback|push OUT [--workers N] [--budget-min M]
  python3 fin.py claims|check OUT [--workers N]

fin.sh, for one t (here t = 14 only), runs: redo of crashed jobs, retry of the survivors (fallback), a push with more
polynomial sets, the claims, and the exact re-check.  These steps do the same, with three differences:

  - they work on a COPY of the results folder (OUT/fin/results), so the original, and its archive, is never touched;
  - the three search steps (redo, fallback, push) share a time budget.  A step that uses up the budget is stopped, the
    cut-off files it leaves are removed (clean_partial.py), and the step ends `FIN OK: ... PARTIAL`.  Later search steps
    are skipped the same way.  The claims and the exact re-check always run, on whatever the search steps made, so a
    time limit never skips the judge;
  - the engine is the one asked for with --engine (T14CUTS_ENGINE, gen/engine.py): rust uses the --search binary
    (pinned to its sha256 at prepare time, so a binary replaced between steps is refused) and the drivers of this
    checkout; python uses the drivers of gen/.  An engine that cannot be used stops the step; the other engine never runs
    instead.

Nothing here decides whether an exclusion is right: the search is float arithmetic and proves nothing.
`check` runs recheck.py, i.e. certify2.py (exact rationals, outward-rounded intervals, series tail bounds), over every
certificate and claim in the copy, including those the original run made.
A PARTIAL search is an incomplete search, not a failed one: more A_1 may stay alive than with a longer budget.
Every step prints its own last line `FIN OK: ...` or `FIN FAILED: ...`; exit status 0 is OK."""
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
sys.path.insert(0, GEN)
T = 14
MAXNODES_PUSH = 200000                      # as ops/fin.sh
DEFAULT_SETS = 'c5,c7,c11;c5,c7,c14,c18;c5,c7,c11,c14,c18'      # as ops/fin.sh
DEFAULT_LMIN = 7
ENGINES = ('rust', 'python')
CELL_RE = re.compile(r'^t=(\d+) ([AB])(\d) L=(\d+)$')
GRACE_SEC = 20
CHECK_RE = re.compile(r'groups (\d+); certificates: (\d+) checked, (\d+) failed; root claims: (\d+) checked, (\d+) uncovered; '
                      r'leaf claims: (\d+) checked, (\d+) uncovered')


def base(out):
    return os.path.join(out, 'fin')


def results_dir(out):
    return os.path.join(base(out), 'results')


def lib(out):
    return os.path.join(base(out), 'lib')


def read_json(path):
    with open(path) as f:
        return json.load(f)


def write_json(path, data):
    with open(path + '.tmp', 'w') as f:
        json.dump(data, f, indent=1, sort_keys=True)
    os.replace(path + '.tmp', path)


def sha256(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def say(ok, text):
    print(('FIN OK: ' if ok else 'FIN FAILED: ') + text, flush=True)
    return 0 if ok else 1


def cells_of(windows):
    """The dashboard cells (case letter, t, delta, L) of a windows file: keys look like `t=14 A0 L=7`."""
    cells = []
    for key in windows:
        m = CELL_RE.match(key)
        if m and int(m.group(1)) == T:
            cells.append((m.group(2), T, int(m.group(3)), int(m.group(4))))
    return sorted(cells)


# ---------------------------------------------------------------- running a program with a time budget

def run_logged(cmd, env, budget_min=None):
    """Run cmd, echo its output as it comes and keep it.  After budget_min minutes the whole process group gets SIGTERM
    (the drivers kill their binary on it), and SIGKILL after GRACE_SEC more.  Returns (exit code, text, timed out)."""
    kw = {'start_new_session': True} if os.name == 'posix' else {}
    p = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace', **kw)
    chunks = []

    def pump():
        for line in p.stdout:
            chunks.append(line)
            sys.stdout.write(line)
            sys.stdout.flush()
    th = threading.Thread(target=pump, daemon=True)
    th.start()
    timed_out = False
    try:
        p.wait(timeout=None if budget_min is None else max(0.0, budget_min) * 60)
    except subprocess.TimeoutExpired:
        timed_out = True
        kill(p, signal.SIGTERM)
        try:
            p.wait(timeout=GRACE_SEC)
        except subprocess.TimeoutExpired:
            kill(p, signal.SIGKILL if hasattr(signal, 'SIGKILL') else signal.SIGTERM)
            p.wait()
    th.join(timeout=10)
    p.stdout.close()
    return p.returncode, ''.join(chunks), timed_out


def kill(p, sig):
    try:
        if os.name == 'posix':
            os.killpg(os.getpgid(p.pid), sig)
        else:
            p.terminate()
    except (OSError, ProcessLookupError):
        pass


# ---------------------------------------------------------------- prepare

def tree_size(path):
    n = b = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                b += os.path.getsize(os.path.join(root, f))
                n += 1
            except OSError:
                pass
    return n, b


def engine_env(cfg, base_env=None):
    """The environment of the engine steps.  The Rust files are those of this checkout unless T14CUTS_RS_DIR names others;
    the binary is pinned to the sha256 it had when `prepare` ran, unless T14CUTS_RS_SHA256 is already set."""
    env = dict(os.environ if base_env is None else base_env, T14CUTS_T=str(T), T14CUTS_ENGINE=cfg['engine'])
    for k in ('T14CUTS_L2OUT', 'T14CUTS_ONLY'):
        env.pop(k, None)                  # a job must write where the step looks
    if cfg['engine'] == 'rust':
        env['CERTSEARCH'] = cfg['search']
        env.setdefault('T14CUTS_RS_DIR', RS)
        env.setdefault('T14CUTS_RS_SHA256', cfg['search_sha256'])
    return env


def settings(env):
    return ' '.join('%s=%s' % kv for kv in sorted(env.items()) if kv[0].startswith(('CERTSEARCH', 'T14CUTS_')))


def load_cfg(out):
    path = os.path.join(base(out), 'fin.json')
    if not os.path.exists(path):
        raise SystemExit('FIN FAILED: no %s: run `prepare` first' % path)
    return read_json(path)


def prepare(out, results, windows, engine, search, lmin, sets):
    if engine not in ENGINES:
        return say(False, '--engine must be rust or python, not %r' % engine)
    if engine == 'rust' and not (search and os.path.isfile(search)):
        return say(False, 'the rust engine needs --search BIN (an existing certsearch binary)')
    results = os.path.abspath(results)
    if not os.path.isdir(results) or not glob.glob(os.path.join(results, 'root_t%d_*.res.json' % T)):
        return say(False, 'no t=%d root result files in %s' % (T, results))
    try:
        win = read_json(windows)
    except (OSError, ValueError) as ex:
        return say(False, 'the windows file cannot be read: %r' % (ex,))
    cells = cells_of(win)
    if not cells:
        return say(False, 'the windows file has no cell of t=%d (keys like "t=%d A0 L=7")' % (T, T))
    os.makedirs(base(out), exist_ok=True)
    # the copy: the original is never written to.  A finished copy has a marker; a half copy is thrown away.
    dest, marker = results_dir(out), os.path.join(base(out), 'results.copied')
    if os.path.exists(marker) and os.path.isdir(dest):
        info = read_json(marker)
        print('results copy found (%d files, %.2f GB from %s): reused' % (info['files'], info['bytes'] / 1e9, info['source']), flush=True)
    else:
        n, size = tree_size(results)
        free = shutil.disk_usage(base(out)).free
        if free < 1.2 * size:
            return say(False, 'not enough disk for a copy of %s: %.1f GB needed, %.1f GB free' % (results, size * 1.2 / 1e9, free / 1e9))
        tmp = dest + '.partial'
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(dest, ignore_errors=True)
        t0 = time.time()
        shutil.copytree(results, tmp)
        os.replace(tmp, dest)
        write_json(marker, dict(source=results, files=n, bytes=size))
        print('copied %d files, %.2f GB in %.0f s' % (n, size / 1e9, time.time() - t0), flush=True)
    # one checker for the whole run, copied from this checkout
    L = lib(out)
    os.makedirs(L, exist_ok=True)
    for src in (os.path.join(GEN, 'rootgen.py'), os.path.join(CUTS, 'certify2.py'), os.path.join(CUTS, 'recheck.py')):
        shutil.copyfile(src, os.path.join(L, os.path.basename(src)))
    shutil.copyfile(windows, os.path.join(base(out), 'windows.json'))
    cfg = dict(engine=engine, search=os.path.abspath(search) if search else None, search_sha256=sha256(search) if search else None,
               lmin=lmin, sets=sets, source=results, t=T, checker_sha256=sha256(os.path.join(L, 'certify2.py')))
    write_json(os.path.join(base(out), 'fin.json'), cfg)
    # fail closed: an engine that cannot be used stops here, before any step has changed the copy
    env = engine_env(cfg)
    p = subprocess.run([sys.executable, os.path.join(GEN, 'engine.py'), 'check'], env=env, capture_output=True, text=True)
    print(p.stdout.strip(), flush=True)
    if p.returncode:
        print(p.stderr.strip(), flush=True)
        return say(False, 'the engine asked for (%s) cannot be used; nothing was run and the other engine was not tried' % engine)
    print('settings: %s' % (settings(env) or 'none set'), flush=True)
    return say(True, '%d cells; results copied to %s; engine %s; checker certify2.py sha256 %s' % (
        len(cells), dest, engine, cfg['checker_sha256']))


# ---------------------------------------------------------------- the search steps

def count(d, pattern):
    return len(glob.glob(os.path.join(d, pattern)))


def clean(d):
    p = subprocess.run([sys.executable, os.path.join(GEN, 'clean_partial.py'), d], capture_output=True, text=True)
    print(p.stdout.strip(), flush=True)
    return p.returncode, p.stdout


def budgeted(out, name, cmd_for, env_extra, budget_min, after):
    """One search step.  cmd_for(cfg, d) is the command; `after` describes what it made (a function of the folder)."""
    cfg = load_cfg(out)
    d = results_dir(out)
    if budget_min is not None and budget_min <= 0:
        return say(True, '%s skipped: the time budget is used up. PARTIAL: the search is incomplete' % name)
    env = dict(engine_env(cfg), **env_extra)
    print('engine %s; settings: %s' % (cfg['engine'], settings(env) or 'none set'), flush=True)
    before = after(d, None, '')
    t0 = time.time()
    rc, text, timed_out = run_logged(cmd_for(cfg, d), env, budget_min)
    wall = time.time() - t0
    if timed_out:
        crc, _ = clean(d)
        if crc:
            return say(False, '%s was stopped at the time budget and clean_partial.py failed (exit %d)' % (name, crc))
        return say(True, '%s stopped at the time budget (%.0f s); cut-off files removed. PARTIAL: the search is incomplete; %s' % (
            name, wall, after(d, before, text)))
    if rc:
        return say(False, '%s exit %d after %.0f s' % (name, rc, wall))
    return say(True, '%s done in %.0f s; %s' % (name, wall, after(d, before, text)))


def made(pattern):
    def f(d, before, text):
        n = count(d, pattern)
        return n if before is None else '%d new result files' % (n - before)
    return f


def redone(d, before, text):
    m = re.search(r'jobs to redo (\d+)', text)
    return 0 if before is None else ('%s crashed jobs redone' % m.group(1) if m else 'no job count in the output')


def run_redo(out, workers, budget):
    def cmd(cfg, d):
        return [sys.executable, os.path.join(GEN, 'redo_errors.py'), lib(out), d, str(workers), str(T)]
    return budgeted(out, 'redo', cmd, {}, budget, redone)


def run_fallback(out, workers, budget):
    def cmd(cfg, d):
        return [sys.executable, os.path.join(GEN, 'engine.py'), 'run', 'fallback.py', lib(out), d, str(workers), str(T)]
    return budgeted(out, 'fallback', cmd, {}, budget, made('fb_t%d_*.res.json' % T))


def run_push(out, workers, budget):
    cfg = load_cfg(out)
    if cfg['sets'] == '-':
        return say(True, 'push skipped: no polynomial sets asked for (--sets -)')

    def cmd(cfg, d):
        return [sys.executable, os.path.join(GEN, 'engine.py'), 'run', 'push.py', lib(out), d, str(workers), str(T),
                str(cfg['lmin']), str(MAXNODES_PUSH), cfg['sets']]
    return budgeted(out, 'push', cmd, {'T14CUTS_SUFFIX': 'y'}, budget, made('fb_t%d_*_y.res.json' % T))


# ---------------------------------------------------------------- claims and the exact re-check

def run_claims(out):
    d = results_dir(out)
    crc, _ = clean(d)                         # as close.sh: a cut-off file would make the re-check fail
    if crc:
        return say(False, 'clean_partial.py exit %d' % crc)
    claims = os.path.join(d, 'claims_t%d.jsonl' % T)
    if os.path.exists(claims):
        os.remove(claims)                     # written again from the result files, as fin.sh does
    p = subprocess.run([sys.executable, os.path.join(GEN, 'collect.py'), lib(out), d, os.path.join(base(out), 'windows.json'),
                        str(T), claims], capture_output=True, text=True)
    print(p.stdout[-6000:], flush=True)
    if p.returncode:
        print(p.stderr[-1500:], flush=True)
        return say(False, 'collect.py exit %d' % p.returncode)
    n = 0
    if os.path.exists(claims):
        with open(claims) as f:
            n = sum(1 for _ in f)
    return say(True, '%d claim records' % n)


def parse_check(text):
    m = CHECK_RE.search(text)
    if not m:
        return None
    g, n, f, c, u, lc, lu = (int(x) for x in m.groups())
    return dict(groups=g, certificates=n, failed=f, claims=c, uncovered=u, leaf_claims=lc, leaf_uncovered=lu)


def run_check(out, workers):
    d = results_dir(out)
    if not glob.glob(os.path.join(d, '*.jsonl')):
        return say(False, 'no certificate files in %s' % d)
    p = subprocess.run([sys.executable, os.path.join(lib(out), 'recheck.py'), d, str(max(1, workers))], capture_output=True, text=True)
    print(p.stdout[-6000:], flush=True)
    if p.stderr.strip():
        print(p.stderr[-1500:], flush=True)
    sha = re.search(r'certify2\.py sha256 ([0-9a-f]{64})', p.stdout)
    got = parse_check(p.stdout)
    verdict = dict(rc=p.returncode, checker_sha256=sha.group(1) if sha else None, **(got or {}))
    write_json(os.path.join(base(out), 'check.json'), verdict)
    if p.returncode or not got or got['failed'] or got['uncovered'] or got['leaf_uncovered'] or got['certificates'] == 0:
        return say(False, 'exit %d, %s' % (p.returncode, got or 'summary line not found'))
    cfg = load_cfg(out)
    if verdict['checker_sha256'] != cfg['checker_sha256']:
        return say(False, 'the checker that ran (%s) is not the one prepared (%s)' % (verdict['checker_sha256'], cfg['checker_sha256']))
    return say(True, '%d certificates checked, 0 failed; %d root claims, 0 uncovered; checker certify2.py sha256 %s' % (
        got['certificates'], got['claims'], verdict['checker_sha256']))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('step', choices=('prepare', 'redo', 'fallback', 'push', 'claims', 'check'))
    ap.add_argument('out')
    ap.add_argument('--results', help='prepare: the folder of the finished root search (it is copied, never changed)')
    ap.add_argument('--windows', help='prepare: the windows file of that search')
    ap.add_argument('--engine', default='rust', help='prepare: rust (default) or python')
    ap.add_argument('--search', help='prepare: the certsearch binary (rust engine)')
    ap.add_argument('--lmin', type=int, default=DEFAULT_LMIN, help='prepare: push only on L at or above this')
    ap.add_argument('--sets', default=DEFAULT_SETS, help='prepare: the polynomial sets of the push, or - for no push')
    ap.add_argument('--workers', type=int, default=os.cpu_count() or 1)
    ap.add_argument('--budget-min', type=float, help='redo, fallback, push: stop after this many minutes')
    a = ap.parse_args(argv)
    out = os.path.abspath(a.out)
    if a.step == 'prepare':
        if not (a.results and a.windows):
            ap.error('prepare needs --results and --windows')
        return prepare(out, a.results, a.windows, a.engine, a.search, a.lmin, a.sets)
    if a.step == 'redo':
        return run_redo(out, a.workers, a.budget_min)
    if a.step == 'fallback':
        return run_fallback(out, a.workers, a.budget_min)
    if a.step == 'push':
        return run_push(out, a.workers, a.budget_min)
    if a.step == 'claims':
        return run_claims(out)
    return run_check(out, a.workers)


if __name__ == '__main__':
    sys.exit(main())
