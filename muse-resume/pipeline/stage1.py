#!/usr/bin/env python3
"""Stage-1 residue-simplex lattice enumeration.

Cases:
  d37B : trace -2, c0=-1, S=-z*A2 fixed, T unknown anti-reciprocal (target)
  d38A : trace -2, c0=+1, T=z(z-1)A2 fixed, S unknown reciprocal (control)
  d16A : trace -1, c0=+1, T=z(z-1)A1 fixed, S unknown reciprocal (control)

Residue form at a root zeta of the fixed polynomial D (zeta != 0):
    r_zeta = -U(zeta) / (2*zeta*D'(zeta))   (>0 for a Pisot solution)
where U is the unknown polynomial (T in case B, S in case A).
r is affine in the unknown integer coefficients.  We enumerate parity-lattice
points with all r_j > 0 by interval branch-and-bound over coefficient boxes.
Interval coefficients are computed with mpmath at 80 digits and widened;
pruning uses only interval upper bounds <= 0 (rigorous up to the stated
widening, which dwarfs 80-digit rounding).  Leaf points are checked exactly
(integer P, resultants, numeric Pisot root test).
"""
import json, math, os, time
import tempfile
import mpmath as mp
from sympy import Poly, symbols, cyclotomic_poly, resultant, ZZ

mp.mp.dps = 80
z = symbols('z')
BASE = os.path.dirname(os.path.abspath(__file__))
PROGRESS = os.path.join(BASE, 'progress_pipeline.txt')
CHECKPOINT = os.path.join(BASE, 'stage1_checkpoint.json')

def A_poly(primes):
    p = Poly(1, z, domain=ZZ)
    for q in primes:
        p = Poly(p.as_expr() * cyclotomic_poly(q, z), z, domain=ZZ)
    return p

def coeffs_asc(poly):
    d = poly.degree()
    return [int(poly.nth(i)) for i in range(d + 1)]

class Case:
    def __init__(self, name, d, case, primes, known_P=None):
        self.name, self.d, self.case, self.primes = name, d, case, primes
        A = A_poly(primes)
        if case == 'B':
            D = Poly(-z * A.as_expr(), z, domain=ZZ)          # S fixed
            self.unknown_kind = 'anti'                        # T
        else:
            D = Poly(z * (z - 1) * A.as_expr(), z, domain=ZZ) # T fixed
            self.unknown_kind = 'recip'                       # S
        self.D = D
        self.Dc = coeffs_asc(D) + [0] * (d + 1 - len(coeffs_asc(D)))
        # unknown U degree d, (anti-)reciprocal: u_{d-i} = s*u_i, s=+1 recip, -1 anti
        self.s = 1 if self.unknown_kind == 'recip' else -1
        # known coefficients: U_d and U_{d-1} from trace/c0/c1; U_0,U_1 by symmetry.
        # P = (S-T)/2.  Case B: U=T, u_d = c0-1 = -2, u_{d-1} = c1-2 = -5 (c1=-3,L=1)
        # Case A: U=S, u_d = 2, u_{d-1} = c1+2 where c1 = 2+L... trace -2: coeff z^{d-1}=2,
        #   P* coeff z^{d-1}=c1, L=c1-2=1 => c1=3, u_{d-1}=5.  Trace -1 d16: coeff=1,c1=2,u=3.
        if name == 'd37B':
            known = {d: -2, d - 1: -5}
        elif name == 'd38A':
            known = {d: 2, d - 1: 5}
        elif name == 'd16A':
            known = {d: 2, d - 1: 3}
        else:
            raise ValueError(name)
        for i, v in list(known.items()):
            known[d - i] = self.s * v
        self.known = known
        # free indices i=2..floor(d/2) (middle included when d even, recip only;
        # anti middle would be forced 0 and does not occur here)
        self.free = [i for i in range(2, d // 2 + 1) if i not in known]
        # parity: u_i = D_i (mod 2) so that P=(S-T)/2 is integral
        self.parity = [self.Dc[i] & 1 for i in self.free]
        self.known_P = known_P
        self.build_forms()

    def basis_poly_asc(self, i):
        """Unknown-poly basis for free index i (coefficient u_i)."""
        c = [0] * (self.d + 1)
        c[i] += 1
        if self.d - i != i:
            c[self.d - i] += self.s
        return c

    def const_poly_asc(self):
        c = [0] * (self.d + 1)
        for i, v in self.known.items():
            c[i] = v
        return c

    def build_forms(self):
        # root orbits: for each prime p, zeta=exp(2pi i j/p), j=1..p-1;
        # orbit reps j<=p/2 (conjugate pairs share r); weight 2, except zeta=-1 weight1.
        # Case A also zeta=1 (root of T), weight1.
        orbits = []  # (label, zeta, weight, prime or None)
        for p in self.primes:
            for j in range(1, p):
                if j > p // 2:
                    continue
                zeta = mp.e ** (2j * mp.pi * mp.j / p) if False else mp.exp(2 * mp.pi * mp.j * j / p)
                w = 1 if 2 * j == p else 2
                orbits.append((f'p{p}j{j}', zeta, w, p))
        if self.case == 'A':
            orbits.append(('z1', mp.mpc(1), 1, None))
        Dc = self.Dc
        def eval_asc(c, x):
            v = mp.mpc(0)
            for a in reversed(c):
                v = v * x + a
            return v
        def deriv_asc(c):
            return [i * c[i] for i in range(1, len(c))]
        Dd = deriv_asc(Dc)
        const = self.const_poly_asc()
        basis = [self.basis_poly_asc(i) for i in self.free]
        self.labels, self.weights, self.orbit_prime = [], [], []
        self.form_const, self.form_coef = [], []   # r_j = const + sum coef_k u_k
        max_imag = mp.mpf(0)
        for label, zeta, w, p in orbits:
            denom = 2 * zeta * eval_asc(Dd, zeta)
            vals = [-eval_asc(const, zeta) / denom] + \
                   [-eval_asc(b, zeta) / denom for b in basis]
            max_imag = max(max_imag, max(abs(mp.im(v)) for v in vals))
            self.labels.append(label); self.weights.append(w); self.orbit_prime.append(p)
            self.form_const.append(mp.re(vals[0]))
            self.form_coef.append([mp.re(v) for v in vals[1:]])
        self.max_imag = max_imag
        # interval widening for form coefficients (80-digit arithmetic; widen hugely)
        self.eps = mp.mpf('1e-60')

    def r_values(self, u):
        return [float(self.form_const[j] + sum(self.form_coef[j][k] * u[k]
                for k in range(len(u)))) for j in range(len(self.labels))]

    def P_coeffs_desc(self, u):
        Uc = self.const_poly_asc()
        for k, i in enumerate(self.free):
            b = self.basis_poly_asc(i)
            Uc = [a + u[k] * bb for a, bb in zip(Uc, b)]
        if self.case == 'B':   # S=D, T=U, P=(S-T)/2
            Pc = [(self.Dc[i] - Uc[i]) // 2 for i in range(self.d + 1)]
            assert all((self.Dc[i] - Uc[i]) % 2 == 0 for i in range(self.d + 1))
        else:                  # T=D, S=U, P=(S-T)/2
            Pc = [(Uc[i] - self.Dc[i]) // 2 for i in range(self.d + 1)]
            assert all((Uc[i] - self.Dc[i]) % 2 == 0 for i in range(self.d + 1))
        return list(reversed(Pc))

    def amgm_bounds(self):
        """Per-prime lower bound on sum of r over that prime's roots (exact disc formula)."""
        # prod_{Phi_p(zeta)=0} |D'(zeta)| ; D=-zA (B) or z(z-1)A (A), A=prod Phi_q
        # |A'(zeta)| product = |disc Phi_p| * prod_{q!=p} |Res(Phi_p,Phi_q)|
        # disc Phi_p = p^{p-2} (abs), Res(Phi_p,Phi_q)=1 for distinct primes.
        # Case B: |D'|=|A'| at root. Case A: |D'|=|zeta-1||A'|, prod|zeta-1|=p.
        bounds = {}
        for p in self.primes:
            e = p - 1
            prod = mp.mpf(p) ** (p - 2) if p > 2 else mp.mpf(1)
            if self.case == 'A':
                prod *= p
            bounds[p] = e * (1 / prod) ** (mp.mpf(1) / e)
        return bounds

def initial_box(case):
    """Rigorous-ish box containing {u: r_j>=0, weighted sum=F0} via matrix inverse.

    Choose n independent forms, invert (float), bound u from r in [0, F0/w],
    widen by generous factor; then verify widening by checking that the box
    faces are outside the simplex via interval evaluation of the inverse map
    is skipped -- instead widen until LP-free bound is very conservative.
    """
    import numpy as np
    n = len(case.free)
    M = np.array([[float(case.form_coef[j][k]) for k in range(n)]
                  for j in range(len(case.labels))])
    c = np.array([float(x) for x in case.form_const])
    w = np.array(case.weights, dtype=float)
    # F0 from weighted sum at u=0 (identity holds for all u)
    F0 = float(w @ c)
    # select independent rows greedily
    rows = []
    for j in range(len(case.labels)):
        if np.linalg.matrix_rank(M[rows + [j]]) > len(rows):
            rows.append(j)
        if len(rows) == n:
            break
    Minv = np.linalg.inv(M[rows])
    rmax = np.array([F0 / case.weights[j] for j in rows])
    # u = Minv (r_rows - c_rows), r_rows in [0, rmax]
    center = Minv @ (rmax / 2 - c[rows])
    radius = np.abs(Minv) @ (rmax / 2)
    lo = np.floor(center - radius * 1.000001 - 1).astype(int)
    hi = np.ceil(center + radius * 1.000001 + 1).astype(int)
    return lo.tolist(), hi.tolist(), F0

def write_progress(stage, elapsed, boxes, points, candidates, extra=''):
    with open(PROGRESS, 'w') as f:
        f.write(f"stage={stage}\nelapsed_sec={elapsed:.0f}\nboxes_visited={boxes}\n"
                f"lattice_points={points}\ncandidates={candidates}\n{extra}")

def enumerate_case(case, time_budget=120, resume=True, log=print):
    """Interval branch-and-bound over parity lattice points with all r_j>0.

    Returns dict with points found (u vectors), boxes visited, complete flag.
    Checkpoint: stack serialized to CHECKPOINT (per case name) for resume.
    """
    n = len(case.free)
    lo0, hi0, F0 = initial_box(case)
    bounds_amgm = case.amgm_bounds()
    # per-prime orbit index lists and LB (float, slightly lowered for safety)
    prime_orbits = {p: [j for j in range(len(case.labels)) if case.orbit_prime[j] == p]
                    for p in case.primes}
    prime_lb = {p: float(bounds_amgm[p]) * (1 - 1e-12) for p in case.primes}
    # form coefficients as float intervals [a-eps,a+eps] with eps relative
    fc = [float(x) for x in case.form_const]
    fcoef = [[float(x) for x in row] for row in case.form_coef]
    eps = 1e-12
    stack = [(lo0, hi0)]
    points, boxes = [], 0
    ckpt_file = os.path.join(BASE, f'stage1_checkpoint_{case.name}.json')
    if resume and os.path.exists(ckpt_file):
        try:
            ck = json.load(open(ckpt_file))
            if ck.get('case') == case.name and not ck.get('complete'):
                stack = [(a, b) for a, b in ck['stack']]
                points, boxes = ck['points'], ck['boxes']
                log(f"resumed {case.name}: stack={len(stack)} boxes={boxes} points={len(points)}")
        except Exception as e:
            log(f"checkpoint unreadable ({e}); starting fresh")
    t0 = time.time()
    complete = False
    while stack:
        if time.time() - t0 > time_budget:
            break
        lo, hi = stack.pop()
        boxes += 1
        # parity-tighten bounds
        lo = [lo[k] + ((case.parity[k] - lo[k]) & 1) for k in range(n)]
        hi = [hi[k] - ((hi[k] - case.parity[k]) & 1) for k in range(n)]
        if any(lo[k] > hi[k] for k in range(n)):
            continue
        # interval upper bounds for each r_j over box
        r_hi = []
        feasible = True
        for j in range(len(case.labels)):
            v = fc[j]
            for k in range(n):
                a = fcoef[j][k]
                v += a * hi[k] if a > 0 else a * lo[k]
            v += eps * (1 + sum(abs(x) for x in hi))
            r_hi.append(v)
            if v <= 0:
                feasible = False
                break
        if not feasible:
            continue
        # AM-GM per-prime: sum of r over prime orbits (weighted) upper bound < LB?
        for p, idxs in prime_orbits.items():
            ub = sum(case.weights[j] * r_hi[j] for j in idxs)
            if ub < prime_lb[p]:
                feasible = False
                break
        if not feasible:
            continue
        widths = [(hi[k] - lo[k]) // 2 for k in range(n)]  # steps of size2
        if max(widths) == 0:
            u = lo[:]
            r = case.r_values(u)
            if all(x > 0 for x in r):
                points.append(u)
            continue
        # split widest coordinate at parity midpoint
        k = max(range(n), key=lambda kk: widths[kk])
        mid = lo[k] + 2 * (widths[k] // 2)
        lo2, hi2 = lo[:], hi[:]; hi2[k] = mid
        lo3, hi3 = lo[:], hi[:]; lo3[k] = mid + 2
        stack.append((lo2, hi2)); stack.append((lo3, hi3))
        if boxes % 20000 == 0:
            write_progress(f'stage1_{case.name}', time.time() - t0, boxes,
                           len(points), 0, f'stack={len(stack)}\n')
    else:
        complete = True
    if not stack:
        complete = True
    # Atomic checkpoint (unique tmp + fsync + replace + dir fsync): a kill
    # mid-write must not corrupt resume state.
    _d = os.path.dirname(os.path.abspath(ckpt_file))
    _fd, _tmp = tempfile.mkstemp(dir=_d, prefix='.tmp_', suffix='.part')
    try:
        with os.fdopen(_fd, 'w') as _f:
            json.dump({'case': case.name, 'complete': complete, 'stack': stack,
                       'points': points, 'boxes': boxes}, _f)
            _f.flush(); os.fsync(_f.fileno())
        os.replace(_tmp, ckpt_file)
    except BaseException:
        try: os.remove(_tmp)
        except OSError: pass
        raise
    try:
        _dfd = os.open(_d, os.O_RDONLY)
        try: os.fsync(_dfd)
        finally: os.close(_dfd)
    except OSError:
        pass
    return {'case': case.name, 'complete': complete, 'boxes': boxes,
            'points': points, 'F0': F0, 'stack_remaining': len(stack),
            'elapsed': time.time() - t0}

def check_point(case, u):
    """Exact checks for a lattice point: P coeffs, resultants, Pisot test."""
    import numpy as np
    Pc = case.P_coeffs_desc(u)
    P = Poly(sum(int(a) * z ** (case.d - i) for i, a in enumerate(Pc)), z, domain=ZZ)
    res = {}
    for p in case.primes:
        res[p] = int(resultant(P.as_expr(), cyclotomic_poly(p, z), z))
    roots = np.roots(np.array(Pc, dtype=float))
    mods = sorted(abs(roots), reverse=True)
    return {'P_coeffs_desc': Pc, 'resultants': res,
            'max_mod': float(mods[0]), 'second_mod': float(mods[1]),
            'is_pisot': bool(mods[0] > 1 and mods[1] < 1),
            'r': case.r_values(u)}

if __name__ == '__main__':
    import sys
    name = sys.argv[1] if len(sys.argv) > 1 else 'd37B'
    budget = float(sys.argv[2]) if len(sys.argv) > 2 else 60
    spec = {'d37B': (37, 'B', [2, 3, 5, 7, 11, 13]),
            'd38A': (38, 'A', [2, 3, 5, 7, 11, 13]),
            'd16A': (16, 'A', [2, 3, 5, 7])}[name]
    case = Case(name, *spec)
    print(name, 'free', case.free, 'parity', case.parity,
          'orbits', len(case.labels), 'max_imag', mp.nstr(case.max_imag, 3))
    lo, hi, F0 = initial_box(case)
    print('F0', F0, 'box widths', [hi[k] - lo[k] for k in range(len(lo))])
    print('AMGM bounds', {p: float(v) for p, v in case.amgm_bounds().items()},
          'sum', float(sum(case.amgm_bounds().values())))
    out = enumerate_case(case, time_budget=budget, resume=False)
    print({k: v for k, v in out.items() if k != 'points'})
    for u in out['points']:
        print('point u=', u, check_point(case, u))
