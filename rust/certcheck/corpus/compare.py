#!/usr/bin/env python3
"""compare.py - run the Rust checker and the Python checker on the corpus of mkcorpus.py and compare.

    python3 compare.py CORPUS_DIR CERTCHECK_BINARY CERTIFY2_PY [REPORT.json]

The Python checker is run as a program (its output is read, its source is not).  Per line of
records/*.jsonl: pass or fail in each checker.  Per group variant: the failed records and the set of
(A1, parity class) that each checker leaves open for the claim.  Every difference is printed with the
record and both messages; nothing is resolved here.
"""
import collections
import functools
from multiprocessing.pool import ThreadPool
import glob
import json
import os
import re
import subprocess
import sys
import time

print = functools.partial(print, flush=True)
NPROC = int(os.environ.get('COMPARE_NPROC', '3'))


def run(cmd, cwd=None, env=None):
    t0 = time.time()
    p = subprocess.run(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return p.returncode, p.stdout, p.stderr, time.time() - t0


def rust_env():
    e = dict(os.environ)
    e['CERTCHECK_MSGS'] = '100000000'
    e['CERTCHECK_DETAIL'] = '1'
    return e


RUST_BAD = re.compile(r'^(FAIL|BAD RECORD) ([^:]+):(\d+): (.*)$')
PY_BAD = re.compile(r'^FAIL ([^:]+):(\d+)\s+(.*)$')
RUST_OPEN = re.compile(r'^OPEN t=(\d+) (\S+) L=(\d+) mask=(\d+) A1=(-?\d+) class=\((\d), (\d)\)')
PY_OPEN = re.compile(r'^UNCOVERED t=(\d+) (\S+) L=(\d+) mask=(\d+) A1=(-?\d+) class=\((\d), (\d)\)')


def records(corpus, rust, py, rep):
    total = collections.Counter()
    for f in sorted(glob.glob(os.path.join(corpus, 'records', '*.jsonl'))):
        name = os.path.basename(f)
        idx = json.load(open(f[:-6] + '.idx.json'))
        rc, out, err, sec_r = run([rust, '--files', f], env=rust_env())
        rbad = {}
        for line in out.splitlines():
            m = RUST_BAD.match(line)
            if m:
                rbad[int(m.group(3))] = m.group(4)
        rust_ok = 'RESULT:' in out
        rc2, out2, err2, sec_p = run([sys.executable, py, name], cwd=os.path.dirname(f))
        pbad = {}
        for line in out2.splitlines():
            m = PY_BAD.match(line)
            if m:
                pbad[int(m.group(2))] = m.group(3)
        py_ok = 'RESULT:' in out2
        crashed = []
        if not py_ok:
            # the Python checker stopped on some line: judge every line on its own
            pbad = {}
            tdir = os.path.join(os.path.dirname(f), '_one')
            os.makedirs(tdir, exist_ok=True)

            def one(arg):
                i, line = arg
                tmp = '%d.jsonl' % i
                open(os.path.join(tdir, tmp), 'w').write(line + '\n')
                rc3, out3, err3, s3 = run([sys.executable, py, tmp], cwd=tdir)
                os.remove(os.path.join(tdir, tmp))
                m = [x for x in (PY_BAD.match(l) for l in out3.splitlines()) if x]
                if m:
                    return i, m[0].group(3), False, s3
                if 'RESULT:' not in out3:
                    return i, 'STOPPED WITHOUT A VERDICT: ' + (err3.strip().splitlines()[-1][:200] if err3.strip() else '?'), True, s3
                return i, None, False, s3

            with ThreadPool(NPROC) as tp:
                for i, msg, cr, s3 in tp.imap(one, list(enumerate(open(f).read().splitlines(), 1))):
                    sec_p += s3
                    if msg is not None:
                        pbad[i] = msg
                    if cr:
                        crashed.append(i)
            os.rmdir(tdir)
        tab = collections.defaultdict(collections.Counter)
        diffs = []
        lines = open(f).read().splitlines()
        for i, (mname, src, sln) in enumerate(idx, 1):
            kind = mname.split(':')[0]
            a, b = i in rbad, i in pbad
            key = ('both_fail' if a and b else 'rust_only_fail' if a else 'python_only_fail' if b else 'both_pass')
            tab[kind][key] += 1
            total[key] += 1
            if a != b:
                diffs.append(dict(file=name, line=i, edit=mname, source='%s:%d' % (src, sln), rust=rbad.get(i, 'pass'), python=pbad.get(i, 'pass'), record=lines[i - 1]))
        print('== records/%s: %d lines; Rust %.1f s, Python %.1f s%s%s' % (name, len(idx), sec_r, sec_p, '' if rust_ok else '  [RUST DID NOT FINISH]',
              '' if py_ok else '  [the Python checker stopped on the whole file (%s); every line was then judged on its own; it stops without a verdict on lines %s]' % (
                  err2.strip().splitlines()[-1][:120] if err2.strip() else '?', crashed[:30])))
        print('   %-34s %6s %9s %9s %10s %12s' % ('edit', 'lines', 'both pass', 'both fail', 'Rust only', 'Python only'))
        for kind in sorted(tab):
            c = tab[kind]
            print('   %-34s %6d %9d %9d %10d %12d' % (kind, sum(c.values()), c['both_pass'], c['both_fail'], c['rust_only_fail'], c['python_only_fail']))
        for d in diffs:
            print('   DIFFERENCE %s:%d edit %s (from %s)\n      Rust:   %s\n      Python: %s' % (d['file'], d['line'], d['edit'], d['source'], d['rust'][:300], d['python'][:300]))
        rep['records'][name] = dict(lines=len(idx), python_stopped_on=crashed, table={k: dict(v) for k, v in tab.items()}, differences=diffs, rust_sec=sec_r, python_sec=sec_p,
                                    rust_reasons=collections.Counter(re.sub(r'\d+', 'N', v)[:90] for v in rbad.values()).most_common(40),
                                    python_reasons=collections.Counter(re.sub(r'\d+', 'N', v)[:90] for v in pbad.values()).most_common(40))
    print('records in total: %s' % dict(total))


def groups(corpus, rust, py, rep):
    agree = differ = 0

    def both(d):
        files = sorted(os.path.basename(f) for f in glob.glob(os.path.join(d, '*.jsonl')))
        return d, run([rust, d, '1'], env=rust_env()), run([sys.executable, py] + files, cwd=d)

    with ThreadPool(NPROC) as tp:
        results = tp.map(both, sorted(glob.glob(os.path.join(corpus, 'groups', os.environ.get('COMPARE_GROUPS', '*')))))
    for d, r1, r2 in results:
        name = os.path.basename(d)
        note = open(os.path.join(d, 'NOTE.txt')).read().strip()
        rc, out, err, sec_r = r1
        ropen, rbad = set(), {}
        for line in out.splitlines():
            m = RUST_OPEN.match(line)
            if m:
                ropen.add(m.groups())
            m = RUST_BAD.match(line)
            if m:
                rbad[(m.group(2), int(m.group(3)))] = m.group(4)
        rnotes = [l for l in out.splitlines() if l.startswith('NOTE')]
        rres = 'pass' if rc == 0 else 'FAILED'
        rc2, out2, err2, sec_p = r2
        popen, pbad = set(), {}
        for line in out2.splitlines():
            m = PY_OPEN.match(line)
            if m:
                popen.add(m.groups())
            m = PY_BAD.match(line)
            if m:
                pbad[(m.group(1), int(m.group(2)))] = m.group(3)
        pres = 'pass' if rc2 == 0 else 'FAILED'
        if 'RESULT:' not in out2:
            pres = 'DID NOT FINISH: ' + (err2.strip().splitlines()[-1][:200] if err2.strip() else '?')
        same = rres == pres and ropen == popen and set(rbad) == set(pbad)
        agree += same
        differ += not same
        print('%s %-62s Rust %-6s (%d records refused, %d (A1, class) open)  Python %-6s (%d, %d)   %s' % (
            'same' if same else 'DIFFERENCE', name, rres, len(rbad), len(ropen), pres, len(pbad), len(popen), note))
        if not same:
            for k in sorted(set(rbad) ^ set(pbad)):
                print('      record %s:%d  Rust: %s   Python: %s' % (k[0], k[1], rbad.get(k, 'pass')[:200], pbad.get(k, 'pass')[:200]))
            for k in sorted(ropen ^ popen)[:20]:
                print('      (A1, class) %s open only in %s' % (k, 'Rust' if k in ropen else 'Python'))
        rep['groups'][name] = dict(note=note, rust=rres, python=pres, same=same, rust_open=sorted(ropen), python_open=sorted(popen),
                                   rust_refused={'%s:%d' % k: v for k, v in rbad.items()}, python_refused={'%s:%d' % k: v for k, v in pbad.items()},
                                   rust_notes=rnotes[:10], rust_sec=sec_r, python_sec=sec_p)
    print('groups: %d with the same verdict, %d different' % (agree, differ))


if __name__ == '__main__':
    corpus, rust, py = sys.argv[1], sys.argv[2], sys.argv[3]
    rep = dict(records={}, groups={})
    if not os.environ.get('COMPARE_GROUPS'):
        records(corpus, rust, py, rep)
    groups(corpus, rust, py, rep)
    if len(sys.argv) > 4:
        json.dump(rep, open(sys.argv[4], 'w'), indent=1)
