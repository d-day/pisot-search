"""Small local record probes. Run with a directory containing both release binaries."""
import contextlib
import gzip
import io
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(HERE), str(ROOT), str(ROOT.parents[1]/'rust/certcheck/corpus')]
import certify2
import mkcorpus
from coverage_check import Proof, record
from patterns import CLASSES, cell, children, initial

CELL = dict(t=16, case='B1', L=2, mask=0)
BASE = dict(CELL, type='leaf', cls=[0, 0], gst={}, cuts=[], counts=[16], wpos={},
            den=1, lden=1, x=[0]*33, lam={}, nu=[0, 0], range=[5, 5])
CLAIM = dict(CELL, type='claim', range=[5, 5])


def all_classes(row):
    return [dict(row, cls=list(c)) for c in CLASSES]


def groups():
    # b1=32, nu_y*b1=-2**63. Negating its fixed point encoding overflows.
    edge = dict(BASE, nu=[-(1 << 58), 0], kap={'1': 1 << 58})
    good = dict(BASE, range=[65, 65], nu=[-1, 0], kap={'0': 1})
    yield 'edge-alone', [edge]
    yield 'edge-group', [good] + all_classes(edge) + [CLAIM]
    yield 'edge-neighbor', [good, dict(edge, nu=[edge['nu'][0]+1, 0])]
    yield 'bare', [CLAIM]
    wide = dict(CLAIM, range=[-(1 << 63), (1 << 63)-1])
    yield 'wide', [wide]
    yield 'wide2', [dict(wide, type='claim2', A1=5)]
    moment = dict(BASE, a2=[1000, 1000], mu2=1, sg2=0)
    yield 'type-confusion', all_classes(moment) + [CLAIM]
    yield 'level2', all_classes(dict(moment, type='leaf2')) + [
        dict(CLAIM, type='claim2', A1=5, range=[1000, 1000])]
    yield 'moment-edge', [good, dict(BASE, type='leaf2', t=2, L=1, mask=2,
        counts=[1, 0, 0], cuts=['r1/2', 's2'], x=[0]*4, range=[2, 2],
        a2=[4, 4], mu2=0, sg2=1 << 61)]
    q = dict(t=2, case='B1', L=3, Q=[3, -4, 1], gst={}, wpos={}, type='qleaf',
             den=2, lden=1, nu=[0, -2], lam={'W0': 1}, x=[1]*3)
    qc = dict(type='qclaim', t=2, case='B1', L=3, Q=q['Q'])
    yield 'known', [q, qc]
    yield 'known-slack', [dict(q, kap={'0': 1}), qc]
    yield 'known-split', [dict(qc, type='qsplit', gst={}, wpos={}, by=['g', 'c5']),
                          dict(q, gst={'c5':'n'}), qc]
    yield 'known-sign', [dict(q, x=[-1, 1, 1]), qc]
    yield 'known-bare', [qc]
    yield 'known-repeated', [dict(qc, L=1, Q=[1, -2, 1])]
    yield 'known-end', [dict(qc, L=1, Q=[1, -5, 4])]
    mixed = dict(q, type='leaf', mask=0, counts=[2], cuts=[], range=[9, 9])
    yield 'known-as-root', all_classes(mixed) + [
        dict(CLAIM, t=2, L=3, range=[9, 9])]
    mirror = dict(BASE, t=2, L=1, x=[0]*5, counts=[1, 1, 0], range=[0, 0],
                  cuts=['c5.0', 'c10.1'], gst={'c5':'n', 'c10':'n'},
                  kap={'1':1, '3':1}, nu=[1, 0])
    yield 'mirror', [mirror]
    yield 'mirror-shift', [dict(mirror, range=[1, 1])]
    trace = dict(type='claim', t=2, case='B0', L=4, mask=0, range=[4, 4])
    yield 'trace', [trace, dict(trace, type='claim2', A1=4)]
    yield 'no-mask-field', [{k:v for k,v in trace.items() if k!='mask'}]
    masks = [dict(CLAIM, mask=i, range=[65, 65]) for i in range(8)]
    yield 'eight', masks
    yield 'seven', masks[:-1]
    yield 'summary', [dict(CLAIM, type='claim2', L=1 << 60, A1=0, range=[0, 0])]
    yield 'strict-zero', [dict(good, range=[64, 64])]
    yield 'weak-zero', [dict(good, range=[64, 64], kap={})]
    yield 'two-members', [good, CLAIM]
    for cls in ([1, 0], [0, 0]):
        leaves = all_classes(dict(moment, type='leaf2', t=4, counts=[4], x=[0]*9))
        parent = next(r for r in leaves if r['cls']==cls)
        leaves.remove(parent)
        split = dict(type='split', t=4, case='B1', L=2, mask=0, cls=cls, cuts=[],
                     counts=[4], gst={}, wpos={}, by=['w','s4'])
        pair = dict(CLAIM, t=4, type='claim2', A1=5, range=[1000, 1000])
        kids = [dict(parent, wpos={'s4':j}) for j in (4,5)]
        if cls[0]:
            yield 'w', leaves + [split, *kids, pair]
            yield 'w-drop', leaves + [split, kids[0], pair]
        else:
            yield 'w-forbidden', leaves + [split, *kids, pair]
    whole = parity_tree()
    yield 'parity', whole
    yield 'parity-drop', [r for r in whole if not (
        r['type']=='leaf2' and r['gst'].get('c8')=='q' and r['cls']==[1, 0])]
    yield 'parity-shift', whole[:-1]+[dict(whole[-1], range=[999, 1000])]
    short, middle = sample()
    claim = dict(type='claim', t=14, case='A0', L=8, mask=0, range=[57, 59])
    yield 'sample', short+[claim]
    yield 'sample-shift', short+[dict(claim, range=[58, 60])]
    yield 'sample-drop', short[:3]+short[4:]+[claim]
    yield 'sample-c5', middle+[dict(claim, range=[60, 66])]
    yield 'sample-auto', [r for r in middle if not (
        r['type']=='split' and r['gst']=={'c5':'w'} and r['counts']==[1, 6, 7]
        and r['by']==['cut','c5.1'])]+[dict(claim, range=[60, 66])]
    r = short[0]
    yield 'negative', [dict(r, lam=dict(r['lam'], n=-r['lam']['n']))]
    yield 'rounded', [dict(r, x=[(r['x'][0]+8)//16*16]+r['x'][1:])]
    yield 'non-dyadic', [dict(r, den=3*r['den'], x=[3*z for z in r['x']])]


def parity_tree():
    """Only split class 00. Require the changed class on the q branch."""
    key = (4, 'B1', 2, 0)
    out = []

    def visit(p, steps):
        row = dict(t=4, case='B1', L=2, mask=0, cls=list(p.cls), gst=dict(p.gst),
                   cuts=list(p.cuts), counts=list(p.counts), wpos=dict(p.wpos))
        if p.limits() is None:
            return
        if steps:
            by = steps[0]
            out.append(dict(row, type='split', by=by))
            for ch in children(p, by):
                visit(ch, [] if dict(ch.gst).get('c8')=='n' else steps[1:])
        else:
            pat = certify2.make_pat(*key, certify2.nodekey(row))
            if not pat.empty(5):
                out.append(dict(row, type='leaf2', range=[5, 5], a2=[1000, 1000],
                                mu2=1, sg2=0, den=1, lden=1, lam={}, nu=[0, 0],
                                x=[0]*pat.n))

    for cls in CLASSES:
        steps = [('g','m4'), ('g','c8'), ('cut','c8.0'), ('cut','c8.1')] if cls==(0,0) else []
        visit(next(initial(key, cls)), steps)
    return out + [dict(CLAIM, t=4, type='claim2', A1=5, range=[1000, 1000])]


def sample():
    with tarfile.open(ROOT/'certs/sample_t14_L8.tgz') as archive:
        def subset(suffix):
            return [record(line) for c in ('00', '01', '10', '11')
                    for line in archive.extractfile(f'root_t14_A0_L8_m0_c{c}_{suffix}.jsonl')]
        return subset('57_59'), subset('60_66')


def rust(binary, mode, path):
    env = dict(os.environ, RAYON_NUM_THREADS='1', CERTCHECK_MODE=mode,
               CERTCHECK_MSGS='5000')
    for k in ('CERTCHECK_SKIP', 'CERTCHECK_WORST_START', 'CERTCHECK_TRACE'):
        env.pop(k, None)
    proc = subprocess.run([binary, '--files', path], env=env, capture_output=True,
                          text=True, timeout=20)
    if proc.returncode not in (0, 1) or 'RESULT:' not in proc.stdout:
        raise RuntimeError((proc.returncode, proc.stdout, proc.stderr))
    return proc.returncode == 0, proc.stdout, proc.stderr


def python(path):
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        try:
            ok = certify2.main([str(path)]) == 0
        except (KeyError, AssertionError, ValueError) as exc:
            print(repr(exc))
            ok = False
    return ok, buf.getvalue(), ''


def independent(rows):
    proofs = {}
    try:
        for i, row in enumerate(rows):
            key = cell(row)
            proofs.setdefault(key, Proof(key)).add(row, str(i))
        return all(not p.report()['errors'] for p in proofs.values())
    except (ValueError, KeyError):
        return False


PROGRAMS = [('certcheck','exact'), ('certcheck-fast','fast'), ('certcheck-fast','both')]


def corpus(bindir, tmp):
    short, middle = sample()
    rng = random.Random(mkcorpus.SEED)
    rows = []
    for row in [short[0], next(r for r in middle if r['type']=='leaf'
                              and r['gst']=={'c5':'q'}),
                next(r for r in parity_tree() if r['type']=='leaf2')]:
        rows.append(('control', row))
        rows.extend(mkcorpus.edits(row, rng))
    path = tmp/'edits.jsonl'
    path.write_text(''.join(mkcorpus.dump(r) for _,r in rows))
    verdicts = [[independent([r]) for _,r in rows]]
    for ok, out, err in [python(path)] + [rust(bindir/b, m, path) for b,m in PROGRAMS]:
        failed = {int(i) for i in re.findall(r'^FAIL .*?edits\.jsonl:(\d+)', out, re.M)}
        count = re.search(r'certificates: (\d+) checked, (\d+) failed', out)
        if (not count or tuple(map(int,count.groups()))!=(len(rows),len(failed))
                or ok!=bool(not failed) or 'FASTBUG' in err or 'INTERNAL' in out):
            raise RuntimeError((out,err))
        verdicts.append([i not in failed for i in range(1,len(rows)+1)])
    print('corpus', len(rows), 'accepted', list(map(sum,verdicts)))
    for i, votes in enumerate(zip(*verdicts), 1):
        if len(set(votes))!=1:
            print('difference',i,rows[i-1][0],votes)


def run(bindir, tmp):
    if not __debug__:
        raise RuntimeError('certify2 requires assertions')
    print('case independent python exact fast both FASTBUGs')
    for name, rows in groups():
        data = [mkcorpus.dump(r).encode() for r in rows]
        if name=='two-members':
            path = tmp/'cases.jsonl.gz'
            path.write_bytes(b''.join(map(gzip.compress,data)))
        else:
            path = tmp/'cases.jsonl'
            path.write_bytes(b''.join(data))
        # Never allocate or enumerate a range of 2**64 values in Python.
        wide = name.startswith('wide')
        known = any(r['type'].startswith('q') for r in rows)
        if name=='two-members':
            rows = [record(line) for line in gzip.decompress(path.read_bytes()).splitlines()]
        results = [None if wide or known else independent(rows),
                   None if wide or name=='summary' else python(path)[0]]
        for binary, mode in PROGRAMS:
            ok, out, err = rust(bindir/binary, mode, path)
            results.append(ok)
            if name=='summary':
                print(mode, next(line for line in out.splitlines() if 'admissible A_2' in line))
            if mode=='both':
                bugs = err.count('FASTBUG')
            if '--verbose' in sys.argv:
                print(name, mode, out, err)
        print(name, *['-' if v is None else int(v) for v in results], bugs, flush=True)
    corpus(bindir, tmp)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as d:
        run(Path(sys.argv[1]).resolve(), Path(d))
