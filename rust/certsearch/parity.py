#!/usr/bin/env python3
"""Does the Rust certificate search do what the Python one does?  The steps of the `parity` suite of suite.py.

  python3 parity.py prepare OUT
  python3 parity.py root|l2|claims|check python|rust OUT [--search BIN] [--workers N]
  python3 parity.py compare OUT

The same three benchmark jobs as the `bench` suite (suite.BENCH: t=14 A0 L=7, B1 L=7, and level 2 of B1 L=6),
run once by the Python drivers (analysis/root_coordinate_cuts/gen) and once by the Rust drivers
(rust/certsearch/drivers), both from the same copy of rootgen.py and certify2.py in OUT/parity/lib.
The two root cells are run with ALL admissible parity classes of their mask, because a claim "these A_1 are
excluded" needs every class (certify2 re-derives the coverage). Then, for each engine:

  root     the drivers' own command line, on a windows file with the benchmark windows of mask 0
  l2       the one level-2 job of the benchmark, through the drivers' job() function (the Python level-2
           driver needs the root survivors to make its job list, which a one-job parity run does not have)
  claims   gen/collect.py: claim records for the A_1 excluded in every class (root only)
  check    recheck.py, i.e. certify2.py, on the certificates and claims: exact rationals, outward-rounded
           intervals, series tail bounds. This is the only judge of the exclusions here.
  compare  both engines side by side: Rust must keep every exclusion Python has (claims and result files);
           extra Rust exclusions are listed for review (they are inside claims certify2 accepted)

PARITY PASSED needs: both engines checked clean by certify2 (0 certificates failed, 0 claims uncovered), no job
with an error, and no A_1 or A_2 that Python excluded and Rust did not. What it does NOT show: level-2 exclusions
are checked as certificates only (a level-2 claim needs the level-1 survivors of the whole cell), and three jobs are
a sample. Nothing here counts toward the proof.
Every step prints its own last line `PARITY OK: ...` or `PARITY FAILED: ...`; exit status 0 is OK."""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
CUTS = os.path.join(REPO, 'analysis', 'root_coordinate_cuts')
GEN = os.path.join(CUTS, 'gen')
RS = os.path.join(HERE, 'drivers')
sys.path.insert(0, HERE)
sys.path.insert(0, CUTS)
T = 14
GROUPS = ('c5', 'c7')
MAXNODES_L2 = 200000
ENGINES = ('python', 'rust')


def bench_jobs():
    """The root cells and the level-2 job of suite.BENCH: ([(case, L, mask, lo, hi)], [(case, L, mask, cls, A1)])."""
    import suite
    roots, l2s = [], []
    for _name, argv, _we, _ws in suite.BENCH:
        if argv[0] == 'root':          # root t case L mask cls lo hi dir maxnodes groups
            roots.append((argv[2], int(argv[3]), int(argv[4]), int(argv[6]), int(argv[7])))
            assert int(argv[1]) == T
        elif argv[0] == 'l2':          # l2 t case L mask cls A1 dir maxnodes groups
            l2s.append((argv[2], int(argv[3]), int(argv[4]), (int(argv[5][0]), int(argv[5][1])), int(argv[6])))
            assert int(argv[1]) == T and int(argv[8]) == MAXNODES_L2
        else:
            raise ValueError('unknown benchmark job ' + argv[0])
    return roots, l2s


def windows(roots):
    """The windows file of drive2.py for these cells: only the mask and the A_1 range of the benchmark job."""
    import certify2
    out = {}
    for case, L, mask, lo, hi in roots:
        a, b = certify2.a1_range(T, case, L)
        assert a <= lo <= hi <= b, (case, L, lo, hi, a, b)
        out['t=%d %s L=%d' % (T, case, L)] = dict(lo=a, hi=b, alive={str(mask): list(range(lo, hi + 1))})
    return out


def base(out):
    return os.path.join(out, 'parity')


def lib(out):
    return os.path.join(base(out), 'lib')


def edir(out, engine, kind):
    return os.path.join(base(out), engine, kind)


def settings():
    return ' '.join('%s=%s' % kv for kv in sorted(os.environ.items()) if kv[0].startswith(('CERTSEARCH_', 'T14CUTS_')))


def sha256(path):
    import hashlib
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def read_json(path):
    with open(path) as f:
        return json.load(f)


def write_json(path, data):
    with open(path + '.tmp', 'w') as f:
        json.dump(data, f, indent=1, sort_keys=True)
    os.replace(path + '.tmp', path)


def say(ok, text):
    print(('PARITY OK: ' if ok else 'PARITY FAILED: ') + text, flush=True)
    return 0 if ok else 1


# ---------------------------------------------------------------- prepare

def prepare(out):
    """One lib folder for both engines: the same rootgen.py and certify2.py (and the recheck.py that runs it),
    and the windows file. A rerun replaces them, so the folder always matches this checkout."""
    L = lib(out)
    os.makedirs(L, exist_ok=True)
    for src in (os.path.join(GEN, 'rootgen.py'), os.path.join(CUTS, 'certify2.py'), os.path.join(CUTS, 'recheck.py')):
        shutil.copyfile(src, os.path.join(L, os.path.basename(src)))
    roots, l2s = bench_jobs()
    write_json(os.path.join(base(out), 'windows.json'), windows(roots))
    write_json(os.path.join(base(out), 'jobs.json'), dict(roots=roots, l2=l2s, t=T, groups=list(GROUPS)))
    return say(True, 'lib and windows written; checker certify2.py sha256 %s' % sha256(os.path.join(L, 'certify2.py')))


# ---------------------------------------------------------------- the searches

def engine_env(engine, search):
    env = dict(os.environ, T14CUTS_T=str(T))
    env.pop('T14CUTS_L2OUT', None)         # a job must write where the step looks
    env.pop('T14CUTS_ONLY', None)
    if engine == 'rust':
        env['CERTSEARCH'] = os.path.abspath(search)
    return env


def driver_dir(engine):
    return GEN if engine == 'python' else RS


def run_root(engine, out, search, workers):
    roots, _ = bench_jobs()
    d = edir(out, engine, 'root')
    os.makedirs(d, exist_ok=True)
    script = os.path.join(driver_dir(engine), 'drive2.py' if engine == 'python' else 'rs_drive2.py')
    Ls = sorted({r[1] for r in roots})
    cmd = [sys.executable, script, lib(out), os.path.join(base(out), 'windows.json'), d, str(workers), ','.join(GROUPS)] + [str(x) for x in Ls]
    print('engine %s; settings: %s' % (engine, settings() or 'none set'), flush=True)
    t0 = time.time()
    rc = subprocess.run(cmd, env=engine_env(engine, search)).returncode
    wall = time.time() - t0
    res = load_results(d, 'root_t%d_*.res.json' % T)
    errs = [n for n, r in res.items() if r.get('err')]
    write_json(os.path.join(base(out), engine, 'root_step.json'), dict(wall=round(wall, 1), rc=rc))
    want = expected_root_names(roots)
    missing = sorted(set(want) - set(res))
    if rc or errs or missing:
        return say(False, 'driver exit %d, %d jobs with an error %s, %d of %d expected result files missing %s' % (
            rc, len(errs), errs[:3], len(missing), len(want), missing[:3]))
    return say(True, '%d root jobs, wall %.0f s' % (len(res), wall))


def expected_root_names(roots):
    import certify2
    names = []
    for case, L, mask, lo, hi in roots:
        for cls in certify2.classes(case, mask):
            if certify2.rules(case, mask, {}, cls) is None:
                continue
            names.append('root_t%d_%s_L%d_m%d_c%d%d_%d_%d' % (T, case, L, mask, cls[0], cls[1], lo, hi))
    return names


def run_l2(engine, out, search, workers):
    _, l2s = bench_jobs()
    d = edir(out, engine, 'l2')
    os.makedirs(d, exist_ok=True)
    env = engine_env(engine, search)
    os.environ.update({k: v for k, v in env.items() if k.startswith(('CERTSEARCH', 'T14CUTS_'))})
    os.environ.pop('T14CUTS_L2OUT', None)
    sys.path.insert(0, lib(out))
    sys.argv = ['drive_l2', lib(out)]            # the drivers read LIB from argv[1] when they are imported
    sys.path.insert(0, driver_dir(engine))
    mod = __import__('drive_l2' if engine == 'python' else 'rs_drive_l2')
    print('engine %s; settings: %s' % (engine, settings() or 'none set'), flush=True)
    if engine == 'rust':
        import rsbin
        print(rsbin.describe(), flush=True)
    t0 = time.time()
    bad = []
    for case, L, mask, cls, A1 in l2s:
        r = mod.job((T, case, L, mask, cls, A1, d, GROUPS, MAXNODES_L2))
        print('%s L=%d mask=%d cls=%s A1=%d: excluded %d, survivors %s, %.0fs %s' % (
            case, L, mask, cls, A1, len(r['excluded']), r['survivors'], r['sec'], r.get('err') or ''), flush=True)
        if r.get('err'):
            bad.append(case)
    wall = time.time() - t0
    write_json(os.path.join(base(out), engine, 'l2_step.json'), dict(wall=round(wall, 1)))
    return say(not bad, '%d level-2 jobs, wall %.0f s%s' % (len(l2s), wall, ('; errors in ' + ','.join(bad)) if bad else ''))


def run_claims(engine, out):
    d = edir(out, engine, 'root')
    claims = os.path.join(d, 'claims_t%d.jsonl' % T)
    for stale in glob.glob(os.path.join(d, 'claims*.jsonl')):
        os.remove(stale)                          # a claims file of an earlier run would be checked as well
    p = subprocess.run([sys.executable, os.path.join(GEN, 'collect.py'), lib(out), d, os.path.join(base(out), 'windows.json'),
                        str(T), claims], capture_output=True, text=True)
    print(p.stdout, flush=True)
    if p.returncode:
        print(p.stderr[-1500:], flush=True)
        return say(False, 'collect.py exit %d' % p.returncode)
    n = 0
    if os.path.exists(claims):
        with open(claims) as f:
            n = sum(1 for _ in f)
    return say(True, '%d claim records' % n)


CHECK_RE = re.compile(r'groups (\d+); certificates: (\d+) checked, (\d+) failed; root claims: (\d+) checked, (\d+) uncovered; '
                      r'leaf claims: (\d+) checked, (\d+) uncovered')


def parse_check(text):
    m = CHECK_RE.search(text)
    if not m:
        return None
    g, n, f, c, u, lc, lu = (int(x) for x in m.groups())
    return dict(groups=g, certificates=n, failed=f, claims=c, uncovered=u, leaf_claims=lc, leaf_uncovered=lu)


def run_check(engine, out, workers):
    verdict = {}
    ok = True
    why = []
    for kind in ('root', 'l2'):
        d = edir(out, engine, kind)
        if not glob.glob(os.path.join(d, '*.jsonl')):
            ok = False
            why.append('%s: no certificate files' % kind)
            continue
        p = subprocess.run([sys.executable, os.path.join(lib(out), 'recheck.py'), d, str(max(1, workers))], capture_output=True, text=True)
        print('--- recheck.py %s %s\n%s' % (engine, kind, p.stdout[-6000:]), flush=True)
        if p.stderr.strip():
            print(p.stderr[-1500:], flush=True)
        sha = re.search(r'certify2\.py sha256 ([0-9a-f]{64})', p.stdout)
        got = parse_check(p.stdout)
        verdict[kind] = dict(rc=p.returncode, checker_sha256=sha.group(1) if sha else None, **(got or {}))
        if p.returncode or not got or got['failed'] or got['uncovered'] or got['leaf_uncovered'] or got['certificates'] == 0:
            ok = False
            why.append('%s: exit %d, %s' % (kind, p.returncode, got or 'summary line not found'))
    write_json(os.path.join(base(out), engine, 'check.json'), verdict)
    return say(ok, '; '.join('%s %s' % (k, {x: v[x] for x in ('certificates', 'failed', 'claims', 'uncovered') if x in v}) for k, v in verdict.items())
               if ok else '; '.join(why))


# ---------------------------------------------------------------- comparison

def load_results(d, pattern):
    res = {}
    for f in sorted(glob.glob(os.path.join(d, pattern))):
        res[os.path.basename(f)[:-len('.res.json')]] = read_json(f)
    return res


def claimed(d):
    """The set of (case, L, mask, A_1) in the root claim records of a folder."""
    s = set()
    for f in glob.glob(os.path.join(d, 'claims*.jsonl')):
        with open(f) as fh:
            for line in fh:
                if line.strip():
                    r = json.loads(line)
                    if r.get('type') == 'claim':
                        s.update((r['case'], r['L'], r['mask'], a) for a in range(r['range'][0], r['range'][1] + 1))
    return s


def compare_sets(py, rs):
    """(lost, extra): what Python has and Rust lacks, and the other way round."""
    return sorted(set(py) - set(rs)), sorted(set(rs) - set(py))


def compare_results(py_res, rs_res, key):
    """Per job present in both: the values of `key` ('excluded') in the two result files. Returns rows and the
    jobs only one engine has."""
    rows = []
    for name in sorted(set(py_res) & set(rs_res)):
        lost, extra = compare_sets([int(a) for a in py_res[name][key]], [int(a) for a in rs_res[name][key]])
        rows.append(dict(job=name, python=len(py_res[name][key]), rust=len(rs_res[name][key]), lost=lost, extra=extra,
                         python_sec=py_res[name].get('sec'), rust_sec=rs_res[name].get('sec')))
    return rows, sorted(set(py_res) ^ set(rs_res))


def compare(out):
    r = {}
    for e in ENGINES:
        res = {k: load_results(edir(out, e, k), pat) for k, pat in (('root', 'root_t%d_*.res.json' % T), ('l2', 'l2_t%d_*.res.json' % T))}
        chk = os.path.join(base(out), e, 'check.json')
        r[e] = dict(res=res, claims=claimed(edir(out, e, 'root')),
                    check=read_json(chk) if os.path.exists(chk) else None,
                    steps={k: read_json(os.path.join(base(out), e, k + '_step.json'))
                           for k in ('root', 'l2') if os.path.exists(os.path.join(base(out), e, k + '_step.json'))})
    problems = []
    for e in ENGINES:
        if not r[e]['check']:
            problems.append('%s: no certify2 check on file' % e)
        else:
            for kind, c in r[e]['check'].items():
                if c.get('rc') or c.get('failed') or c.get('uncovered') or not c.get('certificates'):
                    problems.append('%s %s: certify2 did not pass clean (%s)' % (e, kind, {k: c.get(k) for k in ('rc', 'failed', 'uncovered', 'certificates')}))
        for kind in ('root', 'l2'):
            for name, x in r[e]['res'][kind].items():
                if x.get('err'):
                    problems.append('%s %s: error %s' % (e, name, str(x['err'])[:80]))
            if not r[e]['res'][kind]:
                problems.append('%s: no %s result files' % (e, kind))
    shas = {c['checker_sha256'] for e in ENGINES if r[e]['check'] for c in r[e]['check'].values()}
    if len(shas) > 1:
        problems.append('the two engines were checked by different certify2.py files: %s' % sorted(shas))
    lines = []
    summary = dict(status='computed, unreviewed', checker_sha256=sorted(shas), engines={})
    for kind, key in (('root', 'excluded'), ('l2', 'excluded')):
        rows, only_one = compare_results(r['python']['res'][kind], r['rust']['res'][kind], key)
        if only_one:
            problems.append('%s: jobs that only one engine ran: %s' % (kind, only_one[:3]))
        lines.append('%s jobs (excluded %s per job; Python | Rust):' % (kind, 'A_1' if kind == 'root' else 'A_2'))
        for x in rows:
            lines.append('  %-44s %4d | %4d   lost %s   extra %s   %s | %s s' % (
                x['job'], x['python'], x['rust'], x['lost'][:6] or '-', x['extra'][:6] or '-', x['python_sec'], x['rust_sec']))
            if x['lost']:
                problems.append('%s %s: Python excluded %d value(s) that Rust left alive: %s' % (kind, x['job'], len(x['lost']), x['lost'][:6]))
        summary[kind] = rows
    lost, extra = compare_sets(r['python']['claims'], r['rust']['claims'])
    lines.append('claims (A_1 excluded in every class, exact-checked): Python %d | Rust %d; Python only %s; Rust only %s' % (
        len(r['python']['claims']), len(r['rust']['claims']), lost[:8] or '-', extra[:8] or '-'))
    if lost:
        problems.append('claims: %d A_1 are excluded by Python and not by Rust: %s' % (len(lost), lost[:6]))
    summary['claims'] = dict(python=len(r['python']['claims']), rust=len(r['rust']['claims']), python_only=lost, rust_only=extra)
    for e in ENGINES:
        tot = {k: round(sum(float(x.get('sec') or 0) for x in r[e]['res'][k].values()), 1) for k in ('root', 'l2')}
        wall = {k: v.get('wall') for k, v in r[e]['steps'].items()}
        lines.append('%s: job seconds %s; wall %s' % (e, tot, wall))
        summary['engines'][e] = dict(job_seconds=tot, wall=wall, check=r[e]['check'])
    for l in lines:
        print(l, flush=True)
    summary['verdict'] = 'PASSED' if not problems else 'FAILED'
    summary['problems'] = problems
    write_json(os.path.join(base(out), 'compare.json'), summary)
    for p in problems:
        print('PROBLEM ' + p, flush=True)
    if r['python']['claims'] and r['rust']['claims'] and extra:
        print('NOTE: Rust excluded %d A_1 that Python left alive; each is inside a claim certify2 accepted (review the list in compare.json).' % len(extra))
    return say(not problems, 'Rust keeps every Python exclusion on this sample; both engines pass the exact check' if not problems else '%d problem(s)' % len(problems))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('step', choices=('prepare', 'root', 'l2', 'claims', 'check', 'compare'))
    ap.add_argument('args', nargs='+', help='ENGINE OUT, or OUT for prepare and compare')
    ap.add_argument('--search', help='the certsearch binary (rust engine)')
    ap.add_argument('--workers', type=int, default=os.cpu_count() or 1)
    a = ap.parse_args(argv)
    if a.step in ('prepare', 'compare'):
        if len(a.args) != 1:
            ap.error('%s takes OUT only' % a.step)
        out = os.path.abspath(a.args[0])
        return prepare(out) if a.step == 'prepare' else compare(out)
    if len(a.args) != 2 or a.args[0] not in ENGINES:
        ap.error('%s takes python|rust and OUT' % a.step)
    engine, out = a.args[0], os.path.abspath(a.args[1])
    if engine == 'rust' and a.step in ('root', 'l2') and not (a.search and os.path.exists(a.search)):
        return say(False, 'the rust engine needs --search BIN (an existing certsearch binary)')
    if a.step == 'root':
        return run_root(engine, out, a.search, a.workers)
    if a.step == 'l2':
        return run_l2(engine, out, a.search, a.workers)
    if a.step == 'claims':
        return run_claims(engine, out)
    return run_check(engine, out, a.workers)


if __name__ == '__main__':
    sys.exit(main())
