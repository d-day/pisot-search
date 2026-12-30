#!/usr/bin/env python3
"""recheck.py - run certify2 on a directory of certificate files, in parallel.

    python recheck.py DIR [nproc]
    python recheck.py --windows LOG [LOG ...]     # window report from earlier re-check logs, runs no checker

DIR holds root files  root_t<T>_<case>_L<L>_m<mask>_*.jsonl[.gz], retry files  fb_t<T>_..., level-2 files  l2_t<T>_...,
claim files  claims*.jsonl[.gz]  and leaf files  leaf_*.jsonl[.gz] / hard_*.jsonl[.gz].
Nothing is decided here: every group of files is handed unchanged to certify2.main, exactly as
    python certify2.py <files of one (t, case, L, mask)> <its claims>
would do; a (t, case, L, mask) group is self-contained because a claim only uses leaves of its own cell.
Exit status 0 only if every group passes.

The first line printed is the sha256 of the certify2.py that does the checking, so a log says which checker made it.
After the groups, a WINDOW REPORT says for every (t, case, L) whether the printed `excluded:` intervals of all 8 masks
cover the whole admissible A_1 window certify2.a1_range(t, case, L).  "CLOSED" is decided here, from the checker's own
output, not from the float tables of gen/collect.py.  Open windows do not change the exit status (a partial run is
legitimate) unless RECHECK_REQUIRE_CLOSED=1 is set; a failed group makes the report invalid and it says so."""
import contextlib, io, json, os, re, sys, tempfile, time, unicodedata
from multiprocessing import Pool
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def checker_sha256():
    import hashlib
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'certify2.py'), 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def window_report(lines, a1_range):
    """lines: the `  t=T CASE L=L excluded: mask M A1 lo..hi, mask M A1 lo..hi` lines the checker prints.
    Returns (report lines, number closed, number open).  A mask with no printed interval counts as not covered at all."""
    cover = {}
    for l in lines:
        m = re.match(r'\s*t=(\d+) ([AB][01]) L=(\d+) excluded: (.*)$', l)
        if not m:
            continue
        key = (int(m.group(1)), m.group(2), int(m.group(3)))
        for mk, lo, hi in re.findall(r'mask (\d+) A1 (\d+)\.\.(\d+)', m.group(4)):
            cover.setdefault(key, {}).setdefault(int(mk), []).append((int(lo), int(hi)))
    out = []; closed = opened = 0
    def rng(vals):
        r = []
        for x in sorted(vals):
            if r and x == r[-1][1] + 1: r[-1][1] = x
            else: r.append([x, x])
        return ','.join('%d' % a if a == b else '%d..%d' % (a, b) for a, b in r)
    for key in sorted(cover, key=lambda k: (k[0], k[1], -k[2])):
        t, case, L = key; lo, hi = a1_range(t, case, L)
        window = set(range(lo, hi + 1)); left = {}
        for mask in range(8):
            have = set()
            for a, b in cover[key].get(mask, []):
                have.update(range(max(a, lo), min(b, hi) + 1))
            if window - have: left[mask] = sorted(window - have)
        if not left:
            closed += 1; out.append('  window t=%d %s L=%d: A_1 %d..%d, all 8 masks covered: CLOSED' % (t, case, L, lo, hi))
        else:
            opened += 1
            n = sum(len(v) for v in left.values()); a1s = sorted({x for v in left.values() for x in v})
            out.append('  window t=%d %s L=%d: A_1 %d..%d, OPEN: %d (mask, A_1) branches not covered, A_1 values %s; masks with a gap: %s' % (
                t, case, L, lo, hi, n, rng(a1s), ','.join(str(m_) for m_ in sorted(left))))
    return out, closed, opened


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


def list_folder(d):
    """(certificate files, ignored names, subfolders) of folder d, split as the Rust checkers split it: a file is a
    certificate file if its name ends in .jsonl or .jsonl.gz (dot files too); a subfolder is never read."""
    files, ignored, subfolders = [], [], []
    for b in sorted(os.listdir(d)):
        if any(unicodedata.category(c) == 'Cc' for c in b):
            raise ValueError('a file name has a control character: %r' % b)
        p = os.path.join(d, b)
        if os.path.isdir(p):
            subfolders.append(b)
        elif b.endswith('.jsonl') or b.endswith('.jsonl.gz'):
            files.append(p)
        else:
            ignored.append(b)
    return files, ignored, subfolders


def folder_lines(ignored, subfolders):
    """The IGNORED and SUBFOLDERS NOT CHECKED lines for the ignored names and subfolders of list_folder, '' for none."""
    ign = 'IGNORED: %d entries are not certificate files and were not read: %s' % (
        len(ignored), ', '.join(repr(n) for n in ignored[:50])) if ignored else ''
    sub = 'SUBFOLDERS NOT CHECKED: %d subfolders may hold certificates and were not read: %s' % (
        len(subfolders), ', '.join(repr(n) for n in subfolders[:50])) if subfolders else ''
    return ign, sub


def certificate_files(d):
    """For the callers of plan() other than this command line (recheck_run.py, recheck_item.py): the certificate files of
    folder d.  Prints the IGNORED line, and refuses (SystemExit) a folder with a subfolder, which may hold certificates that
    plan() does not read, and a file name with a control character."""
    try:
        files, ignored, subfolders = list_folder(d)
    except (OSError, ValueError) as ex:
        raise SystemExit('ERROR: %s' % ex)
    ign, sub = folder_lines(ignored, subfolders)
    if ign:
        print(ign, flush=True)
    if sub:
        raise SystemExit('ERROR: %s; refused, nothing was checked' % sub)
    return files


def plan(d, tmp):
    """Group the files of folder d exactly as the command line does.
    Returns ([(key, files)], orphan claim keys): key is (t, case, L, mask), or ('leaf', file name);
    a group's claims are written to a file in tmp and added to its files."""
    import certify2
    op = certify2.strict_lines
    groups, claims = {}, {}
    for f in list_folder(d)[0]:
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
    jobs = []
    for k, files in sorted(groups.items(), key=str):
        if k in claims:
            cf = os.path.join(tmp, 'claims_%s_%s_%s_%s.jsonl' % k)
            open(cf, 'w').writelines(claims[k])
            files = files + [cf]
        jobs.append((k, files))
    orphan = [k for k in claims if k not in groups]
    return jobs, orphan


if __name__ == '__main__':
    if sys.argv[1] == '--windows':
        import certify2
        lines = [l.rstrip('\n') for f in sys.argv[2:] for l in open(f, encoding='utf-8', errors='replace')]
        rep_, nc, no = window_report(lines, certify2.a1_range)
        print('\n'.join(rep_)); print('WINDOW REPORT from logs: %d windows CLOSED, %d OPEN (checker of THIS tree: sha256 %s; the logs name their own)' % (nc, no, checker_sha256()))
        sys.exit(0)
    print('checker: certify2.py sha256 %s' % checker_sha256(), flush=True)
    d = sys.argv[1]
    if len(sys.argv) > 3:
        sys.exit('recheck.py: unexpected argument(s) after NPROC: %r' % sys.argv[3:])
    try:
        nproc = int(sys.argv[2]) if len(sys.argv) > 2 else 4
        if not 1 <= nproc <= 4096:           # the limit of the Rust checkers
            raise ValueError
    except ValueError:
        sys.exit('recheck.py: NPROC is not a number from 1 to 4096: %r' % sys.argv[2])
    try:
        _, ignored, subfolders = list_folder(d)
    except (OSError, ValueError) as ex:
        sys.exit('recheck.py: %s' % ex)
    planned, orphan = plan(d, tempfile.mkdtemp())
    jobs = [files for _, files in planned]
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
    import certify2
    wrep, nclosed, nopen = window_report(table, certify2.a1_range)
    print('groups %d; certificates: %d checked, %d failed; root claims: %d checked, %d uncovered; leaf claims: %d checked, %d uncovered' % (
        len(jobs), tot['leaves'][0], tot['leaves'][1], tot['claims'][0], tot['claims'][1], tot['qclaims'][0], tot['qclaims'][1]))
    if l2[0]:
        print('level 2: %d (cell, mask, A_1) with checked claims; %d closed completely; (A_1, A_2) pairs %d admissible, %d left open' % tuple(l2))
    print('least negative proved bound: %s;  wall %.0f s, CPU %.0f s on %d processes' % (worst, time.time() - t0, cpu, nproc))
    if orphan:
        rc = 1; print('CLAIMS WITHOUT CERTIFICATE FILES:', orphan[:5])
    if tot['leaves'][0] + tot['claims'][0] + tot['qclaims'][0] == 0:     # an empty folder proves nothing
        rc = 1; print('NOTHING CHECKED: no certificate and no claim was read')
    ign, sub = folder_lines(ignored, subfolders)
    if ign:
        print(ign)
    if sub:                                  # they may hold certificates
        rc = 1; print(sub)
    if wrep:
        print('WINDOW REPORT%s' % (' (INVALID: a group failed)' if rc else ''))
        for l in wrep: print(l)
        print('windows: %d CLOSED, %d OPEN' % (nclosed, nopen))
    print('RESULT:', 'FAILED' if rc else 'all certificates passed, all claims covered' + (' (%d entries not read)' % len(ignored) if ignored else ''))
    if os.environ.get('RECHECK_REQUIRE_CLOSED') == '1' and nopen:
        print('RECHECK_REQUIRE_CLOSED=1 and %d window(s) are open' % nopen); rc = 1
    sys.exit(rc)
