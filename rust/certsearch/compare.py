#!/usr/bin/env python3
"""The steps of the `compare` suite of suite.py: the same few retry jobs of the t=14 search, run through the Python engine
and through the Rust engine, side by side.

  python3 compare.py prepare OUT --results DIR --search BIN [--jobs SPEC] [--rs-dir DIR] [--engines rust,python]
                             [--maxnodes N --sets SETS]
  python3 compare.py run OUT --engine rust|python [--workers N] [--budget-min M]
  python3 compare.py report OUT

A job is one survivor of the root search, written CASE:L:MASK:CLASS:A1, for example B1:3:2:01:11 (case B1, L 3, mask 2,
class [0,1], A_1 = 11).  SPEC is a list of them separated by `;`.  The default is the seven jobs whose retry ended in a
run error in the first fin run (certsearch-fin-1): five node-budget errors and two "empty cell without a certificate".

What this answers: does the Python engine fail on the same jobs as the Rust engine, in the same way?  It does not decide
whether any exclusion is right.  Nothing here certifies anything: the search is float arithmetic and proves nothing, and
no certify2.py run is made.  An exclusion that one engine finds here is reported and is NOT a checked exclusion.

How: `prepare` makes, for each engine, a small results folder of its own (OUT/compare/rust, OUT/compare/python) that holds
copies of the root result files the jobs come from, cut down to those jobs.  The original results folder is only read.
The retry driver (gen/fallback.py, through gen/engine.py) then runs on each folder, with no earlier retry result in it,
so every job is searched from the start.  `report` prints one line per job and engine, and what differs.

Two options change what is run.  --engines rust (or python) runs one engine only: the report then lists the results and
compares nothing.  --maxnodes N with --sets S runs the push driver (gen/push.py) instead of the retry driver: each job is
tried with the polynomial sets S (`;` between sets, `,` inside a set) and a node limit of N instead of the retry's 60,000.
The folder holds only the asked jobs, so nothing else is searched.  This is how to ask "does a larger node limit settle a job
that ran out of nodes?" without a run over all survivors.
--diag (with --diag-progress N, default 5000 solves) makes each Rust attempt also write what happened at the cell where it
stopped: `certsearch one` is run with CERTSEARCH_DIAG=1 and the retry or push driver keeps its sidecar next to the result
files, as diag_<job>_<set>.json (events, heartbeats, depth profile) and repro_<job>_<set>_<i>.json (the cell, replayable by
`certsearch node FILE`).  The report then lists them under each job.  It changes nothing that is searched or excluded.
Every step prints its own last line `FIN OK: ...` or `FIN FAILED: ...`; exit status 0 is OK."""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import threading
import signal
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fin                                    # the running, stopping and engine-environment code is the fin suite's own

GEN, CUTS, T = fin.GEN, fin.CUTS, fin.T
ENGINES = ('rust', 'python')
DEFAULT_JOBS = ('A1:2:0:00:8;B1:3:0:01:11;B1:3:2:01:11;B1:3:2:11:11;B1:4:0:11:15;B1:4:0:11:16;B1:4:0:11:18')


def base(out):
    return os.path.join(out, 'compare')


def folder(out, engine):
    return os.path.join(base(out), engine)


def lib(out):
    return os.path.join(base(out), 'lib')


def parse_jobs(spec):
    """'B1:3:2:01:11;...' -> [(case, L, mask, (c0, c1), A1)], or raises ValueError."""
    jobs = []
    for part in [p.strip() for p in spec.split(';') if p.strip()]:
        f = part.split(':')
        if len(f) != 5 or f[0] not in ('A0', 'A1', 'B0', 'B1') or len(f[3]) != 2 or not set(f[3]) <= {'0', '1'}:
            raise ValueError('bad job %r: want CASE:L:MASK:CLASS:A1, like B1:3:2:01:11' % part)
        job = (f[0], int(f[1]), int(f[2]), (int(f[3][0]), int(f[3][1])), int(f[4]))
        if job in jobs:
            raise ValueError('job %r is listed twice' % part)
        jobs.append(job)
    if not jobs:
        raise ValueError('no job asked for')
    return jobs


def name_of(job, push=False):
    """The name of the result file of a job: the retry driver's, or (push=True) the push driver's, which ends in _x."""
    case, L, mask, cls, a1 = job
    return 'fb_t%d_%s_L%d_m%d_c%d%d_%d%s' % (T, case, L, mask, cls[0], cls[1], a1, '_x' if push else '')


def label(job):
    case, L, mask, cls, a1 = job
    return '%s L=%d mask=%d cls=%s A1=%d' % (case, L, mask, list(cls), a1)


def say(ok, text):
    return fin.say(ok, text)


def load_cfg(out):
    path = os.path.join(base(out), 'compare.json')
    if not os.path.exists(path):
        raise SystemExit('FIN FAILED: no %s: run `prepare` first' % path)
    return fin.read_json(path)


def engine_cfg(cfg, engine):
    return dict(engine=engine, search=cfg['search'], search_sha256=cfg['search_sha256'], rs_dir=cfg['rs_dir'])


def parse_sets(maxnodes, sets):
    """Raises ValueError unless --maxnodes and --sets are both given and sensible, or both absent."""
    if (maxnodes is None) != (sets is None):
        raise ValueError('--maxnodes and --sets go together: both for the push driver, neither for the retry driver')
    if maxnodes is None:
        return
    if maxnodes < 1:
        raise ValueError('--maxnodes must be at least 1')
    parts = [x.strip() for x in sets.split(';')]
    if not parts or any(x in ('', '-') for x in parts):
        raise ValueError('--sets must name polynomial sets separated by ;, none empty and none "-" (which means no push in the fin suite)')


def parse_engines(spec):
    es = [e.strip() for e in (spec or '').split(',') if e.strip()]
    if not es or len(set(es)) != len(es) or not set(es) <= set(ENGINES):
        raise ValueError('--engines is rust, python or rust,python, not %r' % spec)
    return sorted(es, key=ENGINES.index)


def prepare(out, results, search, jobs_spec, rs_dir, engines_spec='rust,python', maxnodes=None, sets=None, diag=None):
    """diag: None, or the heartbeat interval in solves of the diagnostics of the Rust engine"""
    try:
        jobs = parse_jobs(jobs_spec)
        engines = parse_engines(engines_spec)
        parse_sets(maxnodes, sets)
    except ValueError as ex:
        return say(False, str(ex))
    if not (search and os.path.isfile(search)):
        return say(False, 'the rust engine needs --search BIN (an existing certsearch binary)')
    results = os.path.abspath(results)
    here = os.path.realpath(base(out))
    src = os.path.realpath(results)
    if src == here or src.startswith(here + os.sep) or here.startswith(src + os.sep):
        return say(False, 'the results folder and the output folder contain each other (%s, %s)' % (src, here))
    files = sorted(glob.glob(os.path.join(results, 'root_t%d_*.res.json' % T)))
    if not files:
        return say(False, 'no t=%d root result files in %s' % (T, results))
    # which root result file does each job come from?  exactly one must list it as a survivor
    want = {}
    for f in files:
        try:
            r = fin.read_json(f)
        except (OSError, ValueError):
            continue
        key = (r.get('case'), r.get('L'), r.get('mask'), tuple(r.get('cls') or ()))
        for job in jobs:
            if key == job[:4] and str(job[4]) in (r.get('survivors') or {}):
                want.setdefault(job, []).append((f, r))
    for job in jobs:
        n = len(want.get(job, []))
        if n != 1:
            return say(False, 'job %s: %d root result files list it as a survivor in %s, expected exactly one' % (label(job), n, results))
    want_jobs = [list(j[:3]) + [list(j[3]), j[4]] for j in jobs]
    push = None if maxnodes is None else dict(maxnodes=maxnodes, sets=sets)
    if diag is not None and diag < 1:
        return say(False, '--diag-progress must be at least 1')
    pending = os.path.join(base(out), 'compare.json')
    if os.path.exists(pending):
        old = fin.read_json(pending)
        if old.get('jobs') != want_jobs or os.path.realpath(old.get('source', '')) != src:
            return say(False, 'the folder %s was prepared for other jobs or another results folder: use a new output folder' % base(out))
        if old.get('engines') != engines or old.get('push') != push:
            return say(False, 'the folder %s was prepared with other engines or other push settings: use a new output folder' % base(out))
        if old.get('diag') != diag:
            return say(False, 'the folder %s was prepared with other diagnostics settings: use a new output folder' % base(out))
        if old.get('rs_dir') != os.path.abspath(rs_dir or fin.RS):
            return say(False, 'the folder %s was prepared with another driver folder: use a new output folder' % base(out))
        if old.get('search_sha256') != fin.sha256(search):
            return say(False, 'the folder %s was prepared with another binary: use a new output folder' % base(out))
        cfg = old                             # a second prepare of the same run keeps the work already done in the folders
    else:
        shutil.rmtree(base(out), ignore_errors=True)
        L = lib(out)
        os.makedirs(L)
        for src in (os.path.join(GEN, 'rootgen.py'), os.path.join(CUTS, 'certify2.py')):      # rootgen.py imports certify2; as fin.py
            shutil.copyfile(src, os.path.join(L, os.path.basename(src)))
        cut = {}                              # root file -> the survivors of it that are asked for
        for job in jobs:
            f, r = want[job][0]
            cut.setdefault(f, (r, []))[1].append(job[4])
        for e in engines:
            os.makedirs(folder(out, e))
            for f, (r, a1s) in cut.items():
                r2 = dict(r, survivors={str(a): r['survivors'][str(a)] for a in sorted(a1s)}, err=None)
                fin.write_json(os.path.join(folder(out, e), os.path.basename(f)), r2)
        cfg = dict(search=os.path.abspath(search), search_sha256=fin.sha256(search), rs_dir=os.path.abspath(rs_dir or fin.RS),
                   jobs=want_jobs, source=results, t=T, engines=engines, push=push, diag=diag)
        fin.write_json(pending, cfg)
    for e in engines:                         # fail closed: an engine that cannot be used stops here, before any search
        env = fin.engine_env(engine_cfg(cfg, e))
        p = subprocess.run([sys.executable, os.path.join(GEN, 'engine.py'), 'check'], env=env, capture_output=True, text=True)
        print('%s: %s' % (e, p.stdout.strip()), flush=True)
        if p.returncode:
            print(p.stderr.strip(), flush=True)
            return say(False, 'the %s engine cannot be used; nothing was run' % e)
    return say(True, '%d jobs; a folder of their root result files for each of the engines %s%s' % (
        len(jobs), ', '.join(engines), '' if push is None else '; push driver, node limit %d, sets %s' % (maxnodes, sets)) +
        ('' if diag is None else '; diagnostics on (heartbeat every %d solves)' % diag))


def keep_cutoff_diag(d):
    """The sidecar of an attempt that was killed (time budget, stop) is still `fb_<job>.tmp.diag.json`: keep its last heartbeat as
    `diag_fb_<job>_cutoff.json`, so the report can show where the search was when it was stopped."""
    for f in glob.glob(os.path.join(d, 'fb_*.tmp.diag.json')):
        try:
            os.replace(f, os.path.join(d, 'diag_%s_cutoff.json' % os.path.basename(f)[:-len('.tmp.diag.json')]))
        except OSError:
            pass


def run(out, engine, workers, budget):
    cfg = load_cfg(out)
    if engine not in cfg['engines']:
        return say(False, 'the engine %s was not prepared (prepared: %s)' % (engine, ', '.join(cfg['engines'])))
    d = folder(out, engine)
    if budget is not None and budget <= 0:
        return say(True, '%s skipped: the time budget is used up. PARTIAL: the comparison is incomplete' % engine)
    env = fin.engine_env(engine_cfg(cfg, engine))
    if engine == 'rust':
        env['T14CUTS_FBREFUSALS'] = '1'        # a run error then also says what the exact judge refused (the Python engine has no such call)
    if engine == 'rust' and cfg.get('diag') is not None:
        env['CERTSEARCH_DIAG'] = '1'           # output only: a sidecar per attempt that ends in an error or a survivor
        env['CERTSEARCH_PROGRESS'] = str(cfg['diag'])
    print('engine %s; settings: %s' % (engine, fin.settings(env) or 'none set'), flush=True)
    if cfg.get('push'):
        cmd = [sys.executable, os.path.join(GEN, 'engine.py'), 'run', 'push.py', lib(out), d, str(workers), str(T), '0',
               str(cfg['push']['maxnodes']), cfg['push']['sets']]
    else:
        cmd = [sys.executable, os.path.join(GEN, 'engine.py'), 'run', 'fallback.py', lib(out), d, str(workers), str(T)]
    t0 = time.time()
    rc, _text, timed_out = fin.run_logged(cmd, env, budget)
    wall = time.time() - t0
    keep_cutoff_diag(d)
    have = len(glob.glob(os.path.join(d, 'fb_t%d_*.res.json' % T)))      # the folder holds this run's jobs only
    if timed_out:
        crc, _ = fin.clean(d)
        if crc:
            return say(False, '%s was stopped at the time budget and clean_partial.py failed (exit %d)' % (engine, crc))
        return say(True, '%s stopped at the time budget (%.0f s); cut-off files removed. PARTIAL: %d of %d jobs have a result' % (
            engine, wall, have, len(cfg['jobs'])))
    if rc:
        return say(False, '%s exit %d after %.0f s' % (engine, rc, wall))
    if have != len(cfg['jobs']):
        return say(False, '%s finished but %d of %d jobs have a result file' % (engine, have, len(cfg['jobs'])))
    return say(True, '%s done in %.0f s; %d jobs' % (engine, wall, have))


def kind_of(status):
    """The part of a retry status that says what happened: survives, excluded, or the kind of run error."""
    if status.startswith('error '):
        s = status
        for k in ('node budget exhausted', 'empty cell without a certificate'):
            if k in s:
                return 'error: ' + k
        return 'error: other'
    return status


def same_as(entry):
    """What two engines must share for one set to count as the same outcome: the set and what happened.  A run error of a
    kind this program does not know is compared by its full text, so two different errors never look alike; the two known
    kinds are compared by name, because the engines write the cell of an empty cell differently."""
    gs, kind, full, _nodes = entry
    return (gs, full if kind == 'error: other' else kind)


def outcome(path):
    """(won, [(set, kind, full status, nodes)], sec) of a retry result file, or None."""
    if not os.path.exists(path):
        return None
    r = fin.read_json(path)
    return r.get('won'), [(x[0], kind_of(x[1]), x[1], x[2]) for x in r['log']], r.get('sec')


def diag_lines(path):
    """The diagnostics file of one attempt, as report lines: what stopped it, what the judge said, where the search was."""
    try:
        d = fin.read_json(path)
    except (OSError, ValueError) as ex:
        return ['  %s: unreadable (%r)' % (os.path.basename(path), ex)]
    last = d.get('last') or {}
    hist = d.get('depth_hist') or {}
    deepest = sorted(hist.items(), key=lambda kv: -kv[1])[:3]
    last = d.get('final') or last              # the end of the run, or the last heartbeat of a run that has none
    out = ['           diagnostics %s: %s; %s solves in %.0f s, deepest %s, %d heartbeats%s' % (
        os.path.basename(path)[len('diag_'):-len('.json')], 'finished' if d.get('done') else 'CUT OFF (no end record; the state is that of the last heartbeat)',
        last.get('solves'), last.get('sec') or 0, last.get('maxdepth'), len(d.get('samples') or []),
        '; busiest depths %s' % ', '.join('%s:%s' % kv for kv in deepest) if deepest else '')]
    for ev in d.get('events') or []:
        if ev.get('kind') == 'empty cell without a certificate':
            vs = ev.get('verdicts') or []
            out.append('           EVENT empty cell at solve %s, depth %s, A1 %s: Farkas certificate %s, %s candidates all refused, largest gap %s; %s chains, n %s' % (
                ev.get('solve'), ev.get('depth'), ev.get('a1'), 'present' if ev.get('farkas') else 'ABSENT', ev.get('candidates'), ev.get('margin'),
                ev.get('chains'), ev.get('n')))
            for v in vs[:6]:
                out.append('             denominator %s refused: %s' % (v.get('lden'), v.get('refused')))
            if len(vs) > 6:
                out.append('             ... and %d more' % (len(vs) - 6))
        else:
            out.append('           EVENT %s at solve %s, depth %s, A1 %s; solves by depth %s' % (
                ev.get('kind'), ev.get('solve'), ev.get('depth'), ev.get('a1'), json.dumps(ev.get('depth_hist'), sort_keys=True)))
    if d.get('dropped_events'):
        out.append('           (%d more events not kept)' % d['dropped_events'])
    return out


def diag_report(out, cfg, engine, job, push):
    """The diagnostics files of a job of the Rust engine, when the run asked for them."""
    if engine != 'rust' or cfg.get('diag') is None:
        return
    for dp in sorted(glob.glob(os.path.join(folder(out, engine), 'diag_%s_*.json' % name_of(job, push)))):
        for line in diag_lines(dp):
            print(line, flush=True)


def report(out):
    cfg = load_cfg(out)
    jobs = [(j[0], j[1], j[2], tuple(j[3]), j[4]) for j in cfg['jobs']]
    engines, push = cfg['engines'], bool(cfg.get('push'))
    if push:
        print('push driver, node limit %d, sets %s' % (cfg['push']['maxnodes'], cfg['push']['sets']), flush=True)
    differ, missing, found = [], [], 0
    for job in jobs:
        res = {e: outcome(os.path.join(folder(out, e), name_of(job, push) + '.res.json')) for e in engines}
        print('%s' % label(job), flush=True)
        for e in engines:
            o = res[e]
            if o is None:
                print('  %-6s no result' % e, flush=True)
                missing.append((label(job), e))
                diag_report(out, cfg, e, job, push)          # an attempt that was stopped still shows where it was
                continue
            won, log, sec = o
            print('  %-6s %s in %s s' % (e, 'EXCLUDED with %s (NOT checked)' % won if won is not None else 'still survives', sec), flush=True)
            for gs, kind, full, nodes in log:
                print('           set %-24s %-34s %7s nodes' % ('+'.join(gs) or '(none)', kind, nodes), flush=True)
                if kind.startswith('error'):
                    print('             %s' % full[:900], flush=True)
            diag_report(out, cfg, e, job, push)
        if all(res[e] is not None for e in engines):
            found += 1
            if len(engines) < 2:
                continue
            same = (res['rust'][0] == res['python'][0] and [same_as(x) for x in res['rust'][1]] == [same_as(x) for x in res['python'][1]])
            if not same:
                differ.append(label(job))
                print('  DIFFERENT: the two engines did not reach the same outcome set by set', flush=True)
    gone = '' if not missing else '. PARTIAL: no result for ' + '; '.join('%s (%s)' % m for m in missing)
    if len(engines) < 2:
        won = [label(j) for j in jobs if (outcome(os.path.join(folder(out, engines[0]), name_of(j, push) + '.res.json')) or (None,))[0] is not None]
        return say(True, 'one engine (%s): %d of %d jobs have a result; excluded here: %d%s%s. Nothing was compared and nothing here is certified' % (
            engines[0], found, len(jobs), len(won), ': ' + '; '.join(won) if won else '', gone))
    note = ('both engines have a result for %d of %d jobs; same outcome on %d, different on %d%s%s' % (
        found, len(jobs), found - len(differ), len(differ), ': ' + '; '.join(differ) if differ else '', gone))
    return say(True, note + '. Node counts differ between the engines by design. Nothing here is certified')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('step', choices=('prepare', 'run', 'report'))
    ap.add_argument('out')
    ap.add_argument('--results', help='prepare: the folder of the finished t=14 root search (only read)')
    ap.add_argument('--search', help='prepare: the certsearch binary of the rust engine')
    ap.add_argument('--jobs', default=DEFAULT_JOBS, help='prepare: CASE:L:MASK:CLASS:A1 jobs separated by ;')
    ap.add_argument('--rs-dir', help='prepare: the folder of the rs_*.py drivers (default: this checkout; for tests)')
    ap.add_argument('--engines', default='rust,python', help='prepare: rust, python or rust,python (default both)')
    ap.add_argument('--maxnodes', type=int, help='prepare: use the push driver with this node limit (and --sets) instead of the retry driver')
    ap.add_argument('--sets', help='prepare: polynomial sets of the push driver, like c5,c7,c11;c5,c7,c14,c18')
    ap.add_argument('--diag', action='store_true', help='prepare: the rust engine also writes diagnostics of the cell where an attempt stops (output only)')
    ap.add_argument('--diag-progress', type=int, default=5000, help='prepare, with --diag: heartbeat every this many solves (default 5000)')
    ap.add_argument('--engine', choices=ENGINES, help='run: which engine')
    ap.add_argument('--workers', type=int, default=os.cpu_count() or 1)
    ap.add_argument('--budget-min', type=float, help='run: stop after this many minutes')
    a = ap.parse_args(argv)
    out = os.path.abspath(a.out)
    old = {}
    if os.name == 'posix' and threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGTERM, signal.SIGINT):
            old[sig] = signal.signal(sig, fin.on_stop)
    try:
        if a.step == 'prepare':
            if not a.results:
                ap.error('prepare needs --results')
            return prepare(out, a.results, a.search, a.jobs, a.rs_dir, a.engines, a.maxnodes, a.sets, a.diag_progress if a.diag else None)
        if a.step == 'run':
            if not a.engine:
                ap.error('run needs --engine')
            return run(out, a.engine, a.workers, a.budget_min)
        return report(out)
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)


if __name__ == '__main__':
    sys.exit(main())
