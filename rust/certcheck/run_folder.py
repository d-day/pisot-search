#!/usr/bin/env python3
"""Program job: run the exact checker rust/certcheck over one staged folder of certificates.

    run_folder.py --data DIR --out OUT --workers N --mode dry|full [--wait-min M]

It builds rust/certcheck from this checkout with rust/build.sh (the build folder is reused by later runs).

--mode dry   Builds (also rust/certcheck-fast, to time it on the same groups), checks the committed sample (analysis/root_coordinate_cuts/certs/sample_t14_L8.tgz), then
             waits up to --wait-min minutes for DIR to be staged (the file DIR.staged next to it) and times the
             checker on three groups of DIR, to estimate how long the whole folder takes.  It checks no claim
             of DIR as a whole: a warm-up and a measurement only.
--mode full  Hashes every input file, then runs `certcheck DIR` with NPROC=N.  --checker fast-exact | fast-fast
             runs rust/certcheck-fast in mode exact or fast instead (benchmarks; --no-hash skips the hashing).

Everything goes to OUT: progress.log (one line per step, as it happens), certcheck.out / .err, result.json
(verdict, counts, seconds, binary sha256, sha256 of the input list).  The exit code is 0 whenever the checker
ran, whatever its verdict (result.json has it; a failed check must not be retried as if the node had failed);
3 when the run could not be set up (build failed, folder missing), which the job system does not retry.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
SAMPLE = os.path.join(REPO, 'analysis', 'root_coordinate_cuts', 'certs', 'sample_t14_L8.tgz')
GROUP = re.compile(r'^(?:root|leaf)_t(\d+)_(A0|A1|B0|B1)_L(\d+)_m(\d)_')


class Run:
    def __init__(self, out):
        self.out = out
        os.makedirs(out, exist_ok=True)
        self.result = {'started': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}

    def log(self, msg):
        line = '%s %s' % (time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), msg)
        print(line, flush=True)
        with open(os.path.join(self.out, 'progress.log'), 'a') as f:
            f.write(line + '\n')

    def save(self):
        tmp = os.path.join(self.out, 'result.json.tmp')
        with open(tmp, 'w') as f:
            json.dump(self.result, f, indent=1, sort_keys=True)
        os.replace(tmp, os.path.join(self.out, 'result.json'))


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def build(run, crate='certcheck'):
    t0 = time.time()
    bindir = os.path.join(run.out, 'bin')
    p = subprocess.run(['bash', os.path.join(REPO, 'rust', 'build.sh'), crate, bindir],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    run.log('build %s rc=%d %.0fs: %s' % (crate, p.returncode, time.time() - t0, p.stdout.strip().splitlines()[-1:] or ''))
    if p.returncode != 0:
        with open(os.path.join(run.out, 'build-%s.log' % crate), 'w') as f:
            f.write(p.stdout)
        return None
    b = os.path.join(bindir, crate)
    run.result.setdefault('binaries', {})[crate] = {'sha256': sha256_file(b), 'build_seconds': round(time.time() - t0, 1)}
    return b


def check(run, binary, folder, nproc, name, env=None):
    """Runs `certcheck folder`; returns a summary dict and writes NAME.out / NAME.err."""
    t0 = time.time()
    o, e = os.path.join(run.out, name + '.out'), os.path.join(run.out, name + '.err')
    with open(o, 'w') as fo, open(e, 'w') as fe:
        rc = subprocess.run([binary, folder], stdout=fo, stderr=fe, env=dict(os.environ, NPROC=str(nproc), **(env or {}))).returncode
    text = open(o).read()
    res = [ln for ln in text.splitlines() if ln.startswith('RESULT')]
    m = re.search(r'certificates: (\d+) checked, (\d+) failed', text)
    fp = [ln for ln in open(e).read().splitlines() if ln.startswith('fast path')]
    s = {'rc': rc, 'seconds': round(time.time() - t0, 1), 'result': res[-1] if res else None,
         'certificates': int(m.group(1)) if m else None, 'failed': int(m.group(2)) if m else None,
         'fail_lines': [ln for ln in text.splitlines() if ln.startswith('FAIL')][:20], 'fast_path': fp[-1] if fp else None}
    run.log('%s: rc=%d %.0fs %s | certificates %s, failed %s' % (name, rc, s['seconds'], s['result'], s['certificates'], s['failed']))
    return s


def groups_of(folder):
    g = {}
    for n in os.listdir(folder):
        m = GROUP.match(n)
        if m and os.path.isfile(os.path.join(folder, n)):
            g.setdefault(m.groups(), []).append(n)
    return g


def dry(run, binary, fastbin, data, nproc, wait_min):
    tmp = os.path.join(run.out, 'tmp')
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(os.path.join(tmp, 'sample'))
    with tarfile.open(SAMPLE) as t:
        try:
            t.extractall(os.path.join(tmp, 'sample'), filter='data')
        except TypeError:          # Python without extraction filters
            t.extractall(os.path.join(tmp, 'sample'))
    run.result['sample'] = check(run, binary, os.path.join(tmp, 'sample'), nproc, 'sample')
    run.save()
    marker = data.rstrip('/') + '.staged'
    t_end = time.time() + 60 * wait_min
    while not os.path.exists(marker) and time.time() < t_end:
        time.sleep(10)
    if not os.path.exists(marker):
        run.log('folder not staged within %d min (%s); no timing' % (wait_min, marker))
        run.result['timing'] = None
        return
    g = groups_of(data)
    sizes = sorted((sum(os.path.getsize(os.path.join(data, n)) for n in v), k) for k, v in g.items())
    total = sum(s for s, _ in sizes)
    pick = [sizes[len(sizes) * q // 4] for q in (1, 2, 3)] if len(sizes) >= 4 else sizes
    gd = os.path.join(tmp, 'groups')
    os.makedirs(gd)
    for _, k in pick:
        for n in g[k]:
            try:
                os.link(os.path.join(data, n), os.path.join(gd, n))
            except OSError:
                shutil.copy2(os.path.join(data, n), os.path.join(gd, n))
    s = check(run, binary, gd, nproc, 'groups')
    if fastbin:
        run.result['timing_fast_exact'] = check(run, fastbin, gd, nproc, 'groups-fast-exact', {'CERTCHECK_MODE': 'exact'})
        run.result['timing_fast_fast'] = check(run, fastbin, gd, nproc, 'groups-fast-fast', {'CERTCHECK_MODE': 'fast'})
    picked = sum(sz for sz, _ in pick)
    s.update({'groups_total': len(sizes), 'groups_timed': [list(k) for _, k in pick], 'bytes_timed': picked,
              'bytes_total': total,
              'estimate_full_seconds_by_bytes': round(s['seconds'] * total / picked) if picked else None,
              'note': 'three groups of one folder run with fewer parallel groups than the whole folder, so the '
                      'estimate is an upper bound when the folder has many groups'})
    run.result['timing'] = s
    run.log('estimate for the whole folder: about %s s (by bytes; %d groups, %.1f MB timed of %.1f MB)' % (
        s['estimate_full_seconds_by_bytes'], len(sizes), picked / 1e6, total / 1e6))
    shutil.rmtree(tmp, ignore_errors=True)


def full(run, binary, data, nproc, checker='certcheck', hash_inputs=True):
    env = {'certcheck': None, 'fast-exact': {'CERTCHECK_MODE': 'exact'}, 'fast-fast': {'CERTCHECK_MODE': 'fast'}}[checker]
    if not hash_inputs:
        run.result['check'] = check(run, binary, data, nproc, checker, env)
        return
    t0 = time.time()
    names = sorted(n for n in os.listdir(data) if os.path.isfile(os.path.join(data, n)))
    lines = ['%s  %s' % (sha256_file(os.path.join(data, n)), n) for n in names]
    with open(os.path.join(run.out, 'inputs.sha256'), 'w') as f:
        f.write('\n'.join(lines) + '\n')
    run.result['inputs'] = {'files': len(names), 'list_sha256': hashlib.sha256(('\n'.join(lines) + '\n').encode()).hexdigest()}
    run.log('hashed %d input files in %.0fs' % (len(names), time.time() - t0))
    run.save()
    run.result['check'] = check(run, binary, data, nproc, checker, env)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--workers', type=int, required=True)
    ap.add_argument('--mode', choices=('dry', 'full'), required=True)
    ap.add_argument('--wait-min', type=int, default=20)
    ap.add_argument('--checker', choices=('certcheck', 'fast-exact', 'fast-fast'), default='certcheck',
                    help='full mode: rust/certcheck, or rust/certcheck-fast in mode exact or fast (benchmarks)')
    ap.add_argument('--no-hash', action='store_true', help='full mode: do not hash the inputs')
    a = ap.parse_args()
    run = Run(a.out)
    run.result.update({'mode': a.mode, 'data': a.data, 'workers': a.workers, 'checker': a.checker,
                       'commit': os.environ.get('PISOT_CODE_COMMIT') or os.environ.get('PISOT_TEST_GIT_SHA')})
    nproc = max(1, min(a.workers, 4096))
    run.log('start mode=%s data=%s workers=%d' % (a.mode, a.data, nproc))
    if a.mode == 'full' and not os.path.isdir(a.data):
        run.log('ERROR: %s is not a folder' % a.data)
        run.result['error'] = 'no folder'
        run.save()
        return 3
    binary = build(run, 'certcheck' if a.checker == 'certcheck' or a.mode == 'dry' else 'certcheck-fast')
    if not binary:
        run.result['error'] = 'build failed'
        run.save()
        return 3
    run.save()
    if a.mode == 'dry':
        fastbin = build(run, 'certcheck-fast')   # benchmark only: the same groups with both checkers
        run.save()
        dry(run, binary, fastbin, a.data, nproc, a.wait_min)
    else:
        full(run, binary, a.data, nproc, a.checker, not a.no_hash)
    run.result['ended'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    run.save()
    run.log('done')
    return 0


if __name__ == '__main__':
    sys.exit(main())
