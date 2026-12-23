#!/usr/bin/env python3
"""recheck.py - run certify2 on a directory of certificate files, in parallel.

    python recheck.py DIR [nproc]

DIR holds root files  root_t<T>_<case>_L<L>_m<mask>_*.jsonl[.gz], retry files  fb_t<T>_..., level-2 files  l2_t<T>_...,
claim files  claims*.jsonl[.gz]  and leaf files  leaf_*.jsonl[.gz] / hard_*.jsonl[.gz].
Nothing is decided here: every group of files is handed unchanged to certify2.main, exactly as
    python certify2.py <files of one (t, case, L, mask)> <its claims>
would do; a (t, case, L, mask) group is self-contained because a claim only uses leaves of its own cell.
Exit status 0 only if every group passes."""
import contextlib, glob, gzip, io, json, os, re, sys, tempfile, time
from multiprocessing import Pool
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def run(files):
    import certify2
    buf = io.StringIO()
    t0 = time.time()
    with contextlib.redirect_stdout(buf):
        rc = certify2.main(files)
    out = buf.getvalue()
    num = lambda pat: [int(x) for x in re.search(pat, out).groups()] if re.search(pat, out) else [0, 0]
    worst = re.search(r'least negative proved bound: (\S+)', out)
    l2 = re.search(r'level 2: (\d+) \(cell, A_1\) checked; (\d+) closed completely; \(A_1, A_2\) pairs (\d+) admissible, (\d+) left open', out)
    return dict(rc=rc, leaves=num(r'leaf certificates: (\d+) checked, (\d+) failed'), claims=num(r'claims: (\d+) checked, (\d+) uncovered'),
                qclaims=num(r'leaf claims \(Q excluded\): (\d+) checked, (\d+) uncovered'), worst=float(worst.group(1)) if worst else None,
                sec=time.time() - t0, files=[os.path.basename(f) for f in files[:2]], l2=[int(x) for x in l2.groups()] if l2 else [0, 0, 0, 0],
                bad=[l for l in out.splitlines() if l.startswith(('FAIL', 'UNCOVERED', 'QCLAIM'))][:5],
                table=[l for l in out.splitlines() if l.startswith('  t=')])


if __name__ == '__main__':
    d = sys.argv[1]; nproc = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    op = lambda p: gzip.open(p, 'rt') if p.endswith('.gz') else open(p)
    groups, claims = {}, {}
    for f in sorted(glob.glob(os.path.join(d, '*.jsonl')) + glob.glob(os.path.join(d, '*.jsonl.gz'))):
        b = os.path.basename(f)
        m = re.match(r'(?:root|fb|l2)_t(\d+)_([AB][01])_L(\d+)_m(\d+)_', b)
        if m:
            groups.setdefault((int(m.group(1)), m.group(2), int(m.group(3)), int(m.group(4))), []).append(f)
        elif b.startswith('claims'):
            for line in op(f):
                if line.strip():
                    r = json.loads(line)
                    claims.setdefault((r['t'], r['case'], r['L'], r['mask']), []).append(line)
        else:
            groups[('leaf', b)] = [f]
    tmp = tempfile.mkdtemp()
    jobs = []
    for k, files in sorted(groups.items(), key=str):
        if k in claims:
            cf = os.path.join(tmp, 'claims_%s_%s_%s_%s.jsonl' % k)
            open(cf, 'w').writelines(claims[k])
            files = files + [cf]
        jobs.append(files)
    orphan = [k for k in claims if k not in groups]
    t0 = time.time()
    tot = dict(leaves=[0, 0], claims=[0, 0], qclaims=[0, 0]); worst = None; rc = 0; cpu = 0.0; table = []; l2 = [0, 0, 0, 0]
    with Pool(nproc) as p:
        for r in p.imap_unordered(run, jobs):
            for k in tot:
                tot[k][0] += r[k][0]; tot[k][1] += r[k][1]
            cpu += r['sec']; rc |= r['rc']; table += r['table']; l2 = [a + b for a, b in zip(l2, r['l2'])]
            if r['worst'] is not None: worst = r['worst'] if worst is None else max(worst, r['worst'])
            if r['rc']: print('GROUP FAILED', r['files'], r['bad'], flush=True)
    for l in sorted(table): print(l)
    print('groups %d; certificates: %d checked, %d failed; root claims: %d checked, %d uncovered; leaf claims: %d checked, %d uncovered' % (
        len(jobs), tot['leaves'][0], tot['leaves'][1], tot['claims'][0], tot['claims'][1], tot['qclaims'][0], tot['qclaims'][1]))
    if l2[0]:
        print('level 2: %d (cell, mask, A_1) with checked claims; %d closed completely; (A_1, A_2) pairs %d admissible, %d left open' % tuple(l2))
    print('least negative proved bound: %s;  wall %.0f s, CPU %.0f s on %d processes' % (worst, time.time() - t0, cpu, nproc))
    if orphan:
        rc = 1; print('CLAIMS WITHOUT CERTIFICATE FILES:', orphan[:5])
    print('RESULT:', 'FAILED' if rc else 'all certificates passed, all claims covered')
    sys.exit(rc)
