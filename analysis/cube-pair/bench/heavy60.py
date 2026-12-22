"""Fixed-time comparison on heavy B1 t=13 subtasks (trace -2).

usage: python3 heavy60.py SEC PER_L SCAN      (paper run: 60 2 40)
Scans the first SCAN queued subtasks per L in 4..7, keeps those that do not
finish in 4 s, and runs PER_L of them for SEC seconds each with: baseline,
ENUM_Q_CUBE_PAIR=1 (count hits only) and =2 (prune). Prints one JSON line per
subtask: nodes, endpoint-dual prunes, cube-pair hits and the resume cursor.
Needs bench/setup.sh first; WORKDIR from $ABENCH (default ~/abench).
"""
import os, sys, subprocess, time, json, tempfile, re, concurrent.futures as cf
B = os.environ.get('ABENCH', os.path.expanduser('~/abench'))
sys.path.insert(0, os.path.join(B, 'pipe_base'))
import q_search as q
q.CKPT_DIR = tempfile.mkdtemp()
SEC = int(sys.argv[1]); PER_L = int(sys.argv[2]); SCAN = int(sys.argv[3])
def run(binary, L, ceil, spec, extra, sec):
    args = ['nice', '-n', '19', binary, '13', str(L), str(ceil.numerator), str(ceil.denominator)]
    for lo, hi in spec: args += [str(lo), str(hi or 0)]
    env = dict(os.environ, ENUM_Q_MODE='B1', ENUM_Q_TRACE='2', ENUM_Q_MAX_SEC=str(sec), **extra)
    t0 = time.time()
    p = subprocess.run(args, env=env, capture_output=True, text=True, timeout=sec + 60)
    err = p.stderr or ''
    g = lambda k: (lambda m: int(m.group(1)) if m else None)(re.search(k + r'=(\d+)', err))
    cur = re.search(r'RESUME_CURSOR((?:\s+-?\d+)+)', err)
    return dict(wall=round(time.time() - t0, 1), nodes=g('nodes_total'), ed=g('ed_prunes'),
                cp=sum(int(x) for x in re.findall(r'cube_pair_\d+=(\d+)', err)),
                cp_by_depth={k: int(v) for k, v in re.findall(r'cube_pair_(\d+)=(\d+)', err)},
                cursor=[int(x) for x in cur.group(1).split()] if cur else None,
                out=len([l for l in p.stdout.splitlines() if l.strip()]))
jobs = []
for L in (4, 5, 6, 7):
    st = q.load_or_init_split('B', 13, 1, L); ceil = q.ceiling('B', 13, 1, L)
    with cf.ThreadPoolExecutor(2) as ex:
        pr = list(ex.map(lambda sp: (sp, run(B + '/enum_base', L, ceil, sp, {}, 4)), st['queue'][:SCAN]))
    heavy = [sp for sp, r in pr if r['cursor'] is not None]   # did not finish in 4 s
    print(json.dumps({'L': L, 'scanned': len(pr), 'heavy': len(heavy)}), flush=True)
    for sp in heavy[:PER_L]: jobs.append((L, ceil, sp))
def one(j):
    L, ceil, sp = j
    return L, sp, [run(B + '/enum_base', L, ceil, sp, {}, SEC),
                   run(B + '/enum_patched', L, ceil, sp, {'ENUM_Q_CUBE_PAIR': '1'}, SEC),
                   run(B + '/enum_patched', L, ceil, sp, {'ENUM_Q_CUBE_PAIR': '2'}, SEC)]
with cf.ThreadPoolExecutor(2) as ex:
    for L, sp, (b, m1, m2) in ex.map(one, jobs):
        print(json.dumps({'L': L, 'e1': sp[0][0], 'e2': sp[1],
            'base': {k: b[k] for k in ('nodes', 'ed', 'cursor', 'out')},
            'mode1': {'nodes': m1['nodes'], 'cube_hits': m1['cp'], 'by_depth': m1['cp_by_depth'], 'cursor': m1['cursor']},
            'mode2': {k: m2[k] for k in ('nodes', 'ed', 'cp', 'cursor', 'out')}}), flush=True)
