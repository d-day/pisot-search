# Degree-generic port of docs/trace-minus-1-proof/pairs.txt (the paper's Test 2 and Test 3).
#
# For each root sum S_a, pairs a in exact_degN_S{S_a} with b in exactB_degN_S{S_a+2} that agree
# mod 2 coefficientwise, then for EVERY pair:
#   Test 3: rebuild P = (A + B)/2 (stripped of powers of x) and count its roots outside the unit
#           circle with certified enclosures (python-flint acb). A Pisot candidate has exactly 1.
#   Test 2: exact gcd(a, b); for coprime pairs, check with certified real roots the order
#           0 < a_1 < b_1 < ... < a_{N-1} < b_{N-1} < a_N and b_{N-1} < 4 < b_N.
# A pair survives Test 2 only if coprime and correctly ordered. Any undecided certified
# comparison is recorded as 'undecided', never as excluded.
#
# Degree N, padding n = 2N + 1: x^N t^(N-i) = (x+1)^(2(N-i)) x^i, A = (x-1) x^N a(t),
# B = (x+1) x^N b(t). N = 8 reproduces the paper exactly.
#
# usage (run from this folder; needs python-flint): python3 pairsN.py N listdir outdir S_a [S_a ...] [--workers K]
#   listdir holds the UNCOMPRESSED lists (gunzip lists/*.gz first); example: python3 pairsN.py 9 lists_raw out 15 16
import sys, os, json, time, hashlib
from collections import Counter, defaultdict
from multiprocessing import Pool

N = int(sys.argv[1]); LIST = sys.argv[2]; OUT = sys.argv[3]
args = sys.argv[4:]
WORKERS = os.cpu_count()
if '--workers' in args:
    i = args.index('--workers'); WORKERS = int(args[i + 1]); del args[i:i + 2]
SAS = [int(s) for s in args]

def _init():
    global fmpz_poly, arb, ctx
    from flint import fmpz_poly, arb, ctx
    ctx.prec = 200

def poly(c):
    return fmpz_poly(list(reversed(c)))

def lift(c, s):   # (x + s) * sum_i c_i (x+1)^(2(N-i)) x^i
    q = sum((fmpz_poly([1, 1]) ** (2 * (N - i))) * fmpz_poly([0] * i + [1]) * c[i]
            for i in range(N + 1))
    return q * fmpz_poly([s, 1])

class Undecided(Exception):
    pass

def realroots(p):
    rs = [r for r, m in p.complex_roots()]
    if not all(r.imag.contains(0) for r in rs):
        raise Undecided('nonreal root enclosure')
    return sorted([r.real for r in rs], key=lambda r: float(r.mid()))

def less(x, y):
    d = y - x
    if d > 0: return True
    if d < 0: return False
    raise Undecided('comparison')

def order_ok(pa, pb):
    A = realroots(pa); B = realroots(pb)
    p = N - 1
    seq = []
    for i in range(p):
        seq += [A[i], B[i]]
    seq.append(A[p])
    if not less(arb(0), seq[0]): return False
    for x, y in zip(seq, seq[1:]):
        if not less(x, y): return False
    return less(B[p - 1], arb(4)) and less(arb(4), B[p])

def outside(a, b):
    F = lift(a, -1) + lift(b, 1)
    co = [int(x) for x in F.coeffs()]
    if any(x % 2 for x in co):
        return 'odd'
    co = [x // 2 for x in co]
    while co[0] == 0:
        co = co[1:]
    P = fmpz_poly(co)
    n = 0
    for r, m in P.complex_roots():
        ab = abs(r)
        if ab > 1: n += m
        elif not ab < 1: return 'circle?'
    return n

def work(job):
    a_rows, b_rows = job
    cnt = Counter(); notes = []
    t0 = time.process_time()
    for a, b in zip(a_rows, b_rows):
        cnt['pairs'] += 1
        try:
            o = outside(a, b)
        except Exception as e:
            o = 'error'
        cnt['P_outside=%s' % o] += 1
        if o == 1:
            notes.append({'kind': 'P_outside_1', 'a': a, 'b': b})
        if o in ('error', 'odd'):
            notes.append({'kind': 'test3_' + str(o), 'a': a, 'b': b})
        pa, pb = poly(a), poly(b)
        if pa.gcd(pb).degree() > 0:
            cnt['common'] += 1; continue
        # A 'circle?' result on a pair that has a common factor is expected (shared
        # cyclotomic factors) and not written down; on a coprime pair it is kept.
        if o == 'circle?':
            notes.append({'kind': 'test3_circle?', 'a': a, 'b': b})
        try:
            if order_ok(pa, pb):
                cnt['SURVIVOR'] += 1; notes.append({'kind': 'SURVIVOR', 'a': a, 'b': b})
            else:
                cnt['bad_order'] += 1
        except Undecided as e:
            cnt['undecided'] += 1; notes.append({'kind': 'undecided', 'why': str(e), 'a': a, 'b': b})
    return cnt, notes, time.process_time() - t0

def rows(name):
    path = os.path.join(LIST, name)
    data = open(path, 'rb').read()
    return [list(map(int, l.split())) for l in data.decode().splitlines() if l.strip()], \
        hashlib.sha256(data).hexdigest()

def main():
    os.makedirs(OUT, exist_ok=True)
    summary = {'N': N, 'padding': 2 * N + 1, 'workers': WORKERS, 'host': os.uname().nodename,
               'started_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'by_S_a': {}}
    with Pool(WORKERS, initializer=_init) as pool:
        for S in SAS:
            A, ha = rows('exact_deg%d_S%d.txt' % (N, S))
            B, hb = rows('exactB_deg%d_S%d.txt' % (N, S + 2))
            D = defaultdict(list)
            for a in A: D[tuple(x % 2 for x in a)].append(a)
            pa_list, pb_list = [], []
            for b in B:
                for a in D[tuple(x % 2 for x in b)]:
                    pa_list.append(a); pb_list.append(b)
            chunk = 500
            jobs = [(pa_list[i:i + chunk], pb_list[i:i + chunk]) for i in range(0, len(pa_list), chunk)]
            total = Counter(); notes = []; cpu = 0.0; t0 = time.time(); done = 0
            for cnt, nt, sec in pool.imap_unordered(work, jobs):
                total.update(cnt); notes += nt; cpu += sec; done += cnt['pairs']
                if len(jobs) > 20 and done % (chunk * max(1, len(jobs) // 20)) < chunk:
                    print('S_a=%d %d/%d pairs, %.0fs' % (S, done, len(pa_list), time.time() - t0), flush=True)
            wall = time.time() - t0
            res = {'list_a': 'exact_deg%d_S%d.txt' % (N, S), 'sha256_a': ha, 'n_a': len(A),
                   'list_b': 'exactB_deg%d_S%d.txt' % (N, S + 2), 'sha256_b': hb, 'n_b': len(B),
                   'counts': dict(total), 'wall_s': round(wall, 1), 'cpu_s': round(cpu, 1),
                   'ms_per_pair_cpu': round(1000 * cpu / max(1, total['pairs']), 3)}
            summary['by_S_a'][str(S)] = res
            with open(os.path.join(OUT, 'notes_deg%d_Sa%d.jsonl' % (N, S)), 'w') as f:
                for n_ in notes: f.write(json.dumps(n_) + '\n')
            print('S_a=%d' % S, json.dumps(res), flush=True)
    summary['finished_utc'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    with open(os.path.join(OUT, 'summary_deg%d.json' % N), 'w') as f:
        json.dump(summary, f, indent=1)

if __name__ == '__main__':
    main()
