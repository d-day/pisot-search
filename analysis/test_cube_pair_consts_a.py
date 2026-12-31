"""The C kernel constants of the A1B0/A0 cube-pair test against exact enclosures:
python3 -m unittest analysis.test_cube_pair_consts_a

The cube-pair probe for A1B0 and A0 (ENUM_Q_CUBE_PAIR_PROBE_A=1, cpa_prepare and cpa_step in
muse-resume/pipeline/enum_q.c) reads bank member 0, which must have M = 2t, and from it only:

- kappa_0 and K_M(0) (ck_kap0_[0], ck_v0_[0]), inside the constant cpa_acc[0][b][i];
- the weights w_k = -kappa_k (ck_kap_T_[k][0]) for k = 1..t-1;
- the offsets cpa_off[b][i][k] (halves, so exact) and the constant cpa_acc[0][b][i] itself,
  which adds the logarithms of kernel_a.md section 2 to the kernel part.

A test-only build (-DCK_DUMP_A=1) prints all of these as hex floats at the first E_1 slice where
the probe applies and exits. For t = 13..17, in both trees, this test compares them with exact
rational enclosures built from analysis/cube-pair/astra_a/check_a.py (imported, not changed):

- each weight within 1e-11 of the exact value, and inside check_a.weights(2t, k) widened by
  1e-11. check_a's enclosure is up to 3.4e-10 wide at the largest k (its series tail has no
  lower bound), so it cannot certify 1e-11 alone; tight_series adds the tail lower bound
  sum_{i>r} j^2/(i (M^2 i^2 - j^2)) >= j^2/(2 M^2 (r+1)^2), which brings the width under 1e-12;
- the whole padded constant cpa_acc[0][b][i] within 1e-7 of check_a.scores' depth-0 bound
  (rebuilt from its first yield: the k = 1 weight 1 - 2/M is exact), plus J log(1 + 1e-6) and
  the rounding of the mass to a double;
- the kernel part kappa_0 T^2 - K_M(0) (N + S) within 1e-7 of (T^2/M - N - S)(1 + H_1)
  + (N + S) log M (kernel_a.md section 8), and every offset exactly.

Each check runs on three builds: -O2, and the node flags of cluster/build_linux.sh,
-O3 -fno-math-errno -march=native and -O3 -fno-math-errno -march=x86-64-v3 (heterogeneous
nodes). The last two may contract a*b+c into one fused multiply-add, so their bits can differ.

The A1B0 dumps also carry enum_q's own start-up certification (cpc_cert, which the real cut
runs once per E_1 slice; analysis/cube-pair/ERROR_BUDGET_A.md): where cert_platform says this
compiler and build are supported (decided without asking CPC_FP_OK, the guard under test),
CPC_FP_OK must be 1 and all 1000 repeated certifications must pass; its independent reference weights, kappa_0 and K_M(0) must lie within 1e-13 of
the exact enclosures above, and its one-time costs are printed. The bumped builds below must
make it fail.

The largest differences per t are printed (python3 -m unittest -v shows them). Mutation
controls, kept here so that they keep running: a 1e-9 change to one weight or to kappa_0
(-DCK_DUMP_A_BUMP=k), the wrong t, the wrong M and two swapped weights must each fail.
Bracketing controls show the resolution: on the parsed dump, moving any one weight by 2e-11
(either sign) must fail and by 5e-12 must pass; moving any one cpa_acc[0] by 2e-7 must fail
and by 5e-8 must pass.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from functools import cache
from fractions import Fraction as Q

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(ROOT, 'muse-resume', 'pipeline')
sys.path.insert(0, os.path.join(ROOT, 'analysis', 'cube-pair', 'astra_a'))
sys.path.insert(0, os.path.join(ROOT, 'cluster'))

import check_a  # noqa: E402
import enum_q_flags  # noqa: E402

CC = shutil.which('gcc') or shutil.which('cc')
TOL_W, TOL_C = Q(1, 10**11), Q(1, 10**7)
R, UNIT = 4096, 10**22                       # the terms and scale inside check_a.series
BITS = {0: ('A1', 0), 1: ('A1', 1), 2: ('B0', 0), 3: ('B0', 1), 4: ('A0', 0), 5: ('A0', 1)}
EPS_DELTA = {'A1': (1, 1), 'B0': (0, 0), 'A0': (1, 0)}
TREE_BITS = {'A1B0': {0, 1, 2, 3}, 'A0': {4, 5}}
MODE_NUM = {'A1B0': 5, 'A0': 1}              # enum_q's MODE_A1B0 and MODE_A0
# (t, mode, L): every t of the probe's scope, both trees; the first E_1 slice that passes the
# level-1 prune is dumped
RUNS = [(t, mode, L) for t in range(13, 18) for mode, L in (('A1B0', 5), ('A0', 6))]
# The dump builds: -O2 and the two flag sets the nodes use (cluster/build_linux.sh, ARCH_FLAGS).
NODE = ['-O3', '-fno-math-errno']


def fp_ok(cc=CC, flags=()):
    """CPC_FP_OK exactly as enum_q.c computes it with this compiler and these flags (1 or 0), read
    from the preprocessor; None when the compiler is missing or does not take the flags."""
    if not cc:
        return None
    p = subprocess.run([cc, *flags, '-dM', '-E', os.path.join(PIPE, 'enum_q.c')], capture_output=True, text=True)
    m = re.search(r'^#define CPC_FP_OK (\d+)', p.stdout, re.M) if p.returncode == 0 else None
    return int(m.group(1)) if m else None


def cert_platform(cc=CC, flags=()):
    """(supported, why not): whether enum_q's start-up certification must pass with this compiler
    and these flags. Decided without CPC_FP_OK, so that a guard that wrongly rejects a build fails
    the tests instead of switching them off: GCC 13 or later (not clang) for x86-64 with the
    standard ABI (not x32), read from the compiler's own macros without the flags, and only flags
    the production builders accept (enum_q_flags.ALLOWED: no -mfpmath, fast-math or
    -mlong-double-64)."""
    if not cc:
        return False, 'no C compiler'
    p = subprocess.run([cc, '-dM', '-E', '-x', 'c', os.devnull], capture_output=True, text=True,
                       env=enum_q_flags.compiler_env())
    if p.returncode != 0:
        return False, f'{cc} cannot list its predefined macros'
    m = dict(re.findall(r'^#define (\w+) (.*)$', p.stdout, re.M))
    if '__x86_64__' not in m or '__ILP32__' in m:
        return False, f'{cc} does not target x86-64 with the standard ABI'
    if '__clang__' in m or int(m.get('__GNUC__', 0)) < 13:
        return False, f'{cc} is not GCC 13 or later'
    try:
        enum_q_flags.compiler_words(' '.join(flags))
    except ValueError as e:
        return False, f'not an approved build configuration: {e}'
    return True, ''


CERT_OK, CERT_WHY = cert_platform()
if not CERT_OK and CC:
    print(f'NOTE: cube-pair certification is not supported here ({CERT_WHY}); positive certification '
          'checks skip and the fallback checks (cut stays off) run instead', file=sys.stderr)
# Node-flag builds: always where they are supported, elsewhere only where the compiler takes the
# flags (-march needs x86-64).
NODE_BUILDS = {'dump_native': NODE + ['-march=native'], 'dump_v3': NODE + ['-march=x86-64-v3']}
BUILDS = {'dump': ['-O2'], **{k: v for k, v in NODE_BUILDS.items() if cert_platform(CC, v)[0] or fp_ok(CC, v) is not None}}
BUILD_CERT = {k: cert_platform(CC, v)[0] for k, v in BUILDS.items()}   # must each build certify?
X86 = fp_ok(CC, ['-march=x86-64-v3']) is not None
TOL_REF = Q(1, 10**13)                      # cpc_cert's reference values against the exact enclosures
PAD = check_a.ln(Q(1000001, 1000000))


def tight_series(M, j):
    """check_a.series(M, j) with a lower bound for its tail: after r terms each term is at least
    j^2/(M^2 i^3), and sum_{i>r} i^-3 >= 1/(2 (r+1)^2). The upper end keeps check_a's rounding
    allowance and uses i^2 - j^2/M^2 >= i^2 (1 - j^2/(M^2 r^2)) with the integral bound."""
    lo, hi = check_a.series(M, j)
    assert hi - lo == Q(R, UNIT) + Q(j * j, 2 * R * R * (M * M - j * j)), 'check_a.series changed'
    return lo + Q(j * j, 2 * M * M * (R + 1) ** 2), lo + Q(R, UNIT) + Q(j * j, 2 * (M * M * R * R - j * j))


@cache
def tight_weights(M, k):
    """check_a.weights(M, k) with tight_series in place of check_a.series."""
    base = Q(1, k) - Q(2, M)
    if k == 1:
        return base, base
    w = tuple(base + Q(2 * (M - k), M * M) * (x - y)
              for x, y in zip(tight_series(M, k), reversed(tight_series(M, 1))))
    wl, wh = check_a.weights(M, k)
    assert wl <= w[0] <= w[1] <= wh
    return w


def parse(stdout):
    head = [ln for ln in stdout.splitlines() if ln.startswith('CKDUMP ')]
    assert len(head) == 1 and stdout.rstrip().endswith('END'), stdout[-500:]
    d = {k: (float.fromhex(v) if k == 'F0' else int(v)) for k, v in re.findall(r'(\w+)=(\S+)', head[0])}
    d['kap'], d['acc'], d['off'], d['refw'] = {}, {}, {}, {}
    for ln in stdout.splitlines():
        f = ln.split()
        if f[0] == 'KAP0':
            d['kap0'] = float.fromhex(f[1])
        elif f[0] == 'V0':
            d['v0'] = float.fromhex(f[1])
        elif f[0] == 'KAP':
            d['kap'][int(f[1])] = float.fromhex(f[2])
        elif f[0] == 'ACC':
            d['acc'][int(f[1]), int(f[2])] = float.fromhex(f[3])
        elif f[0] == 'OFF':
            d['off'][int(f[1]), int(f[2]), int(f[3])] = float.fromhex(f[4])
        elif f[0] == 'CERT':
            d['cert'] = dict(re.findall(r'(\w+)=(\S+)', ln))
        elif f[0] == 'REFW':
            d['refw'][int(f[1])] = Q(f[2])          # decimal, read exactly
        elif f[0] in ('REFK0', 'REFV0'):
            d[f[0].lower()] = Q(f[1])
    return d


@cache
def depth0(t, A1, L, case, f, lam, mu):
    """check_a.scores' first yield, cached for the bracketing controls."""
    return next(check_a.scores(t, [L, A1], case, f, lam, mu))


def dist(c, iv):
    """The largest distance from c to a point of the interval iv: a bound on |c - exact|."""
    return max(abs(c - iv[0]), abs(c - iv[1]))


def compare(d, t=None, M=None, swap=None):
    """Return (stats, failures). t and M default to the dump's own t and 2t; a control passes
    others. swap=(j, k) exchanges two weights first."""
    t = t or d['t']
    M = M or 2 * t
    fails, st = [], {}
    if d['M0'] != M:
        fails.append(('M0', d['M0'], M))
    kap = dict(d['kap'])
    if swap:
        kap[swap[0]], kap[swap[1]] = kap[swap[1]], kap[swap[0]]
    # weights w_k = -kappa_k, k = 1..t-1 (cpa_step runs at depths n < t)
    st['w'] = st['w_box'] = st['w_wide'] = Q(0)
    for k in range(1, t):
        c = -Q(kap[k])
        box, tight = check_a.weights(M, k), tight_weights(M, k)
        outside = max(Q(0), box[0] - c, c - box[1])
        err = dist(c, tight)
        st['w'] = max(st['w'], err)
        st['w_box'] = max(st['w_box'], box[1] - box[0])
        st['w_wide'] = max(st['w_wide'], tight[1] - tight[0])
        if outside > TOL_W or err > TOL_W:
            fails.append(('weight', k, float(err)))
    # kappa_0 = (1 + H_1)/M and K_M(0) = 1 + H_1 - log M (kernel_a.md section 8 and enum_q's
    # kap0 = (v0 + log M)/M)
    h1, lnM = tight_series(M, 1), check_a.ln(M)
    kap0 = ((1 + h1[0]) / M, (1 + h1[1]) / M)
    v0 = (1 + h1[0] - lnM[1], 1 + h1[1] - lnM[0])
    st['kap0'], st['v0'] = dist(Q(d['kap0']), kap0), dist(Q(d['v0']), v0)
    # the per-pick constants and offsets
    st['kernel'] = st['const'] = Q(0)
    bits = {b for b, _ in d['acc']}
    want = {MODE_NUM[m]: TREE_BITS[m] for m in TREE_BITS}.get(d['mode'], set())
    if bits != want:
        fails.append(('bits', sorted(bits), sorted(want)))
    L, E1, F0 = d['L'], d['E1'], Q(d['F0'])
    A = [L, 2 * t * L - E1]                       # G's first two coefficients (replay_a: A from E)
    for b in sorted(bits):
        case, f = BITS[b]
        eps, delta = EPS_DELTA[case]
        W = check_a.mass(case, L, A[1])
        if abs(F0 - W) > Q(1, 10**12) * max(1, abs(W)):
            fails.append(('mass', b, float(F0), str(W)))
        for i, (lam, mu) in enumerate(check_a.PICKS[case, f]):
            N = M + eps - 2 * f
            a, bb = delta + lam, 2 * f + mu
            T, S = N + Q(a + bb, 2), Q(a * a, 4) + Q(bb * bb, 8)
            Bc = T * T / M - N - S
            ex = (Bc * (1 + h1[0 if Bc >= 0 else 1]) + (N + S) * lnM[0],
                  Bc * (1 + h1[1 if Bc >= 0 else 0]) + (N + S) * lnM[1])
            err = dist(Q(d['kap0']) * T * T - Q(d['v0']) * (N + S), ex)
            st['kernel'] = max(st['kernel'], err)
            if err > TOL_C:
                fails.append(('kernel', b, i, float(err)))
            if M == 2 * t:                        # check_a.scores is written for M = 2t only
                lo1, hi1, J = depth0(t, A[1], L, case, f, lam, mu)
                w1 = Q(1) - Q(2, M)
                y1 = 2 - delta - f + Q(a, 2) + Q(bb, 4) + L * (1 + W) / 2
                rnd = check_a.ln((1 + Q(1, 10**6)) * F0 / W)
                ex = (lo1 + w1 * y1 * y1 + J * rnd[0], hi1 + w1 * y1 * y1 + J * rnd[1])
                err = dist(Q(d['acc'][b, i]), ex)
                st['const'] = max(st['const'], err)
                if err > TOL_C:
                    fails.append(('constant', b, i, float(err)))
            for k in range(1, t):
                o = (-eps if k & 1 else eps) + Q(a, 2) + (Q(mu, 2) - f) * check_a.cos3(k)
                c = d['off'].get((b, i, k))
                if c is None or Q(c) != o:
                    fails.append(('offset', b, i, k))
    return st, fails


@unittest.skipUnless(CC, 'needs a C compiler')
class ConstsA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.exe, builds = {}, []
        flagsets = dict(BUILDS, bump_w=NODE + ['-DCK_DUMP_A_BUMP=3'], bump_k0=NODE + ['-DCK_DUMP_A_BUMP=0'])
        for name, flags in flagsets.items():
            cls.exe[name] = os.path.join(cls.tmp.name, 'enum_q_' + name)
            builds.append(subprocess.Popen([CC, *flags, '-DENUM_Q_TEST_BUILD', '-DCK_DUMP_A=1', '-o', cls.exe[name],
                                            os.path.join(PIPE, 'enum_q.c'), '-lm']))
        assert all(b.wait() == 0 for b in builds), 'enum_q did not build'
        cls.cache = {}

    def dump(self, t, mode, L, build='dump'):
        key = (t, mode, L, build)
        if key not in self.cache:
            env = {k: v for k, v in os.environ.items() if not k.startswith('ENUM_Q_')}
            env.update(ENUM_Q_MODE=mode, ENUM_Q_TRACE='2', ENUM_Q_CUBE_PAIR_PROBE_A='1')
            ceil = 4 * t + 2 * (mode == 'A1B0') - 6 - L          # q_search.ceiling, times 2
            p = subprocess.run([self.exe[build], str(t), str(L), str(ceil), '2'], env=env,
                               capture_output=True, text=True, timeout=300)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn('CKDUMP ', p.stdout, 'no E_1 slice reached the probe: ' + p.stderr[-300:])
            self.cache[key] = parse(p.stdout)
        return self.cache[key]

    def test_constants_match_exact_enclosures(self):
        for build in BUILDS:
            print(f'\n {build} ({" ".join(BUILDS[build])})')
            print(' t  tree  M  weight     check_a box  tight box  kappa_0    K_M(0)     kernel     constant')
            same = True
            for t, mode, L in RUNS:
                with self.subTest(build=build, t=t, mode=mode):
                    d = self.dump(t, mode, L, build)
                    self.assertEqual((d['t'], d['L'], d['trace_k'], d['M0']), (t, L, 2, 2 * t))
                    st, fails = compare(d)
                    print(f" {t} {mode:5} {d['M0']} " + ' '.join(f'{float(st[k]):.2e}' for k in
                          ('w', 'w_box', 'w_wide', 'kap0', 'v0', 'kernel', 'const')))
                    self.assertEqual(fails, [])
                    self.assertLess(st['w_wide'], TOL_W / 10)      # the enclosure can decide 1e-11
                    self.assertEqual(st['w'] > 0 and st['const'] > 0, True)
                    o2 = self.dump(t, mode, L)
                    same = same and all(d[k] == o2[k] for k in ('kap0', 'v0', 'kap', 'acc', 'off', 'F0'))
            print(f' bit for bit equal to -O2: {same}')

    def test_start_up_certification(self):
        """cpc_cert passes on the real constants, and its own reference values are right."""
        print('\n build        t  cert  ref_us  slice_us  |w-ref|    |const-ref|  ref w vs exact')
        for build in BUILDS:
            if BUILD_CERT[build]:                         # the guard must accept a supported build
                with self.subTest(build=build):
                    self.assertEqual(fp_ok(CC, BUILDS[build]), 1, 'CPC_FP_OK rejects a supported build')
            for t, mode, L in RUNS:
                with self.subTest(build=build, t=t, mode=mode):
                    d = self.dump(t, mode, L, build)
                    if mode != 'A1B0':                    # the cut is A1B0 only, so is the dump's check
                        self.assertNotIn('cert', d)
                        continue
                    c, M = d['cert'], 2 * t
                    if not BUILD_CERT[build]:             # unsupported here: it must fail closed
                        self.assertEqual(c['pass'], '0', (cert_platform(CC, BUILDS[build])[1], c))
                        continue
                    self.assertEqual((c['pass'], c['reps']), ('1000', '1000'), c)
                    self.assertEqual(sorted(d['refw']), list(range(1, t)))
                    worst = max(dist(d['refw'][k], tight_weights(M, k)) for k in range(1, t))
                    self.assertLessEqual(worst, TOL_REF)
                    h1, lnM = tight_series(M, 1), check_a.ln(M)
                    self.assertLessEqual(dist(d['refk0'], ((1 + h1[0]) / M, (1 + h1[1]) / M)), TOL_REF)
                    self.assertLessEqual(dist(d['refv0'], (1 + h1[0] - lnM[1], 1 + h1[1] - lnM[0])), TOL_REF)
                    self.assertLess(float(c['dw']), 1e-13)
                    self.assertLess(float(c['dc']), 1e-10)
                    print(f" {build:12} {t} {c['pass']}/{c['reps']} {int(c['ref_ns']) / 1e3:7.1f} "
                          f"{int(c['slice_ns']) / 1e3:8.2f}  {float(c['dw']):.2e}  {float(c['dc']):.2e}    "
                          f"{float(worst):.2e}")
        if not any(BUILD_CERT.values()):
            print(f'\nSKIP positive certification (only the cut-off fallback was checked): {CERT_WHY}',
                  file=sys.stderr)
            self.skipTest(CERT_WHY)

    def test_expected_support_ignores_the_guard(self):
        """cert_platform never reads enum_q.c, and calls no forbidden build configuration supported."""
        from unittest import mock
        with mock.patch.dict(globals(), fp_ok=None, PIPE=None):
            for flags in BUILDS.values():
                self.assertEqual(cert_platform(CC, flags)[0], CERT_OK, flags)
            for bad in ('-mfpmath=387', '-mfpmath=both', '-mlong-double-64', '-ffast-math'):
                self.assertFalse(cert_platform(CC, ['-O3', bad])[0], bad)

    def test_control_bumped_weight_fails(self):
        for t in (13, 17):
            d = self.dump(t, 'A1B0', 5, 'bump_w')
            st, fails = compare(d)
            self.assertEqual({f[:2] for f in fails}, {('weight', 3)}, fails)
            self.assertEqual(d['cert']['pass'], '0')              # enum_q's own check notices too

    def test_control_bumped_kappa0_fails(self):
        for t, mode, L in ((13, 'A1B0', 5), (17, 'A0', 6)):
            d = self.dump(t, mode, L, 'bump_k0')
            st, fails = compare(d)
            self.assertTrue(fails and {f[0] for f in fails} <= {'kernel', 'constant'}, fails)
            self.assertIn('constant', {f[0] for f in fails})
            if mode == 'A1B0':
                self.assertEqual(d['cert']['pass'], '0')

    def test_control_wrong_t_fails(self):
        d = self.dump(14, 'A1B0', 5)
        for t in (13, 15):
            st, fails = compare(d, t=t)
            self.assertIn('weight', {f[0] for f in fails})
            self.assertIn('constant', {f[0] for f in fails})

    def test_control_wrong_M_fails(self):
        for t, mode, L in ((13, 'A0', 6), (17, 'A1B0', 5)):
            d = self.dump(t, mode, L)
            for M in (2 * t + 1, 2 * t + 2):
                st, fails = compare(d, M=M)
                self.assertIn('weight', {f[0] for f in fails})
                self.assertIn('kernel', {f[0] for f in fails})

    def test_control_swapped_weights_fail(self):
        for t, mode, L in ((13, 'A1B0', 5), (17, 'A0', 6)):
            d = self.dump(t, mode, L)
            for pair in ((1, 2), (t - 2, t - 1)):
                st, fails = compare(d, swap=pair)
                self.assertEqual({f[1] for f in fails if f[0] == 'weight'}, set(pair), fails)

    def test_control_weight_resolution(self):
        for t, mode, L in RUNS:
            d = self.dump(t, mode, L)
            for k in range(1, t):
                for step, fail in ((2e-11, True), (-2e-11, True), (5e-12, False), (-5e-12, False)):
                    with self.subTest(t=t, mode=mode, k=k, step=step):
                        e = dict(d, kap=dict(d['kap']))
                        e['kap'][k] += step
                        fails = compare(e)[1]
                        self.assertEqual([f[:2] for f in fails], [('weight', k)] if fail else [], fails)

    def test_control_constant_resolution(self):
        for t, mode, L in RUNS:
            d = self.dump(t, mode, L)
            for key in d['acc']:
                for step, fail in ((2e-7, True), (-2e-7, True), (5e-8, False), (-5e-8, False)):
                    with self.subTest(t=t, mode=mode, bit=key, step=step):
                        e = dict(d, acc=dict(d['acc']))
                        e['acc'][key] += step
                        fails = compare(e)[1]
                        self.assertEqual([f[:3] for f in fails], [('constant', *key)] if fail else [], fails)


@unittest.skipUnless(CC and CERT_OK, f'certification not supported here: {CERT_WHY}')
class CertifyConstsScript(unittest.TestCase):
    """analysis/cube-pair/certify_consts_a.py, the -O3 constants checker that astra_a/REVIEW.md
    asks for: at this commit it passes over the whole production gate; it fails when a
    certification fails, when enum_q fails, or when a production (t, L) is not checked; and it
    refuses flags the node build refuses (cluster/enum_q_flags.py), split the way gcc gets them."""

    @classmethod
    def setUpClass(cls):
        import importlib.util
        path = os.path.join(ROOT, 'analysis', 'cube-pair', 'certify_consts_a.py')
        spec = importlib.util.spec_from_file_location('certify_consts_a', path)
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        exe = os.path.join(cls.tmp.name, 'enum_q_dump')
        subprocess.run([CC, '-O2', '-DENUM_Q_TEST_BUILD', '-DCK_DUMP_A=1', '-o', exe,
                        os.path.join(PIPE, 'enum_q.c'), '-lm'], check=True)
        cls.real = {k: cls.mod.run_dump(exe, *k) for k in ((13, 'A1B0', 5), (16, 'A1B0', 8))}

    def changed(self, key, old, new):
        """The real dump for key with one text change (which must apply)."""
        p = self.real[key]
        self.assertIn(old, p.stdout)
        return subprocess.CompletedProcess(p.args, 0, p.stdout.replace(old, new, 1), p.stderr)

    def run_main(self, *args):
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = self.mod.main(list(args))
        return rc, buf.getvalue()

    def test_production_gate_passes(self):
        rows = self.mod.production_rows()
        self.assertEqual(rows, [(13, 4, 8), (14, 4, 7), (15, 4, 7), (16, 4, 8)])
        rc, out = self.run_main('--modes', 'A1B0')
        self.assertEqual(rc, 0, out)
        self.assertIn('-DENUM_Q_TEST_BUILD -DCK_DUMP_A=1', out)
        self.assertRegex(out, r'SUMMARY: ok=True checked=[1-9]\d* failed=0 errors=0')
        self.assertNotIn('COVERAGE', out)
        self.assertNotIn('SKIP_NO_SLICE', out)
        self.assertRegex(out, r' 1000/1000 ')

    def test_smaller_request_needs_partial(self):
        # Since the review of PR 781 a request that leaves out production (t, L) fails unless
        # --partial says so; with it, the production pairs it asks for must still be checked.
        rc, out = self.run_main('--t', '13', '--L', '5', '--modes', 'A1B0')
        self.assertEqual(rc, 1, out)
        self.assertIn('COVERAGE: production (t, L) not requested', out)
        rc, out = self.run_main('--t', '13', '--L', '5', '--modes', 'A1B0', '--partial')
        self.assertEqual(rc, 0, out)
        self.assertIn('PARTIAL: 1 of 18 production pairs checked', out)
        # Spec change (spot-check of PR 791, item 4): a partial run that checks no production pair
        # is not a pass. This A0-only request used to exit 0; it must now exit 1 and say why.
        rc, out = self.run_main('--t', '16', '--L', '8', '--modes', 'A0', '--partial')
        self.assertEqual(rc, 1, out)
        self.assertIn('PARTIAL: 0 of 18 production pairs checked', out)
        self.assertIn('COVERAGE: no production (t, L) was checked in A1B0', out)
        self.assertIn('A0: 1 of 1 dumps checked', out)
        rc, out = self.run_main('--t', '17', '--L', '5', '--modes', 'A1B0', '--partial')
        self.assertEqual(rc, 1, out)              # t = 17 is outside the gate
        self.assertIn('PARTIAL: 0 of 18 production pairs checked', out)
        rc, out = self.run_main('--t', '16', '--L', '8', '--modes', 'A0')
        self.assertEqual(rc, 1, out)
        self.assertIn('A1B0 not requested', out)

    def patched(self, fake, *args):
        from unittest import mock
        with mock.patch.object(self.mod, 'run_dump', fake):
            return self.run_main(*args)

    def test_failed_certification_fails(self):
        real = self.mod.run_dump

        def fake(exe, t, mode, L):
            p = real(exe, t, mode, L)
            if (t, mode, L) == (16, 'A1B0', 8):
                self.assertIn('CERT pass=1000 reps=1000', p.stdout)
                p.stdout = p.stdout.replace('CERT pass=1000 ', 'CERT pass=0 ')
            return p
        rc, out = self.patched(fake, '--t', '16', '--L', '8', '--modes', 'A1B0', '--partial')
        self.assertEqual(rc, 1, out)
        self.assertRegex(out, r'0/1000 +FAIL')
        self.assertIn('SUMMARY: ok=False', out)
        rc, out = self.patched(fake, '--t', '16', '--L', '7', '--modes', 'A1B0', '--partial')
        self.assertEqual(rc, 0, out)              # the control: the same check on an untouched dump

    def test_failed_enum_q_fails(self):
        import subprocess as sp
        for bad in (sp.CompletedProcess([], 139, '', 'Segmentation fault'),
                    sp.CompletedProcess([], 0, 'CKDUMP t=16 L=8\nKAP0 0x1p+0\n', '')):   # cut off
            with self.subTest(rc=bad.returncode):
                rc, out = self.patched(lambda *a, b=bad: b, '--t', '16', '--L', '8', '--modes', 'A1B0',
                                       '--partial')
                self.assertEqual(rc, 1, out)
                self.assertIn('ERROR (run)', out)
                self.assertIn('errors=1', out)

    def test_dump_must_be_the_one_requested(self):
        # One genuine A13.1.5 dump handed back for every request credits nothing.
        rc, out = self.patched(lambda *a: self.real[(13, 'A1B0', 5)], '--modes', 'A1B0')
        self.assertEqual(rc, 1, out)
        self.assertIn('ERROR (header)', out)
        self.assertIn('not checked in A1B0', out)
        self.assertEqual(self.mod.check_dump(13, 'A1B0', 5, self.real[(13, 'A1B0', 5)])['status'], 'OK')
        for key, old, new, what in (((13, 'A1B0', 5), 'trace_k=2', 'trace_k=1', 'header'),
                                    ((13, 'A1B0', 5), ' L=5 ', ' L=6 ', 'header'),
                                    ((13, 'A1B0', 5), ' mode=5 ', ' mode=1 ', 'header'),
                                    ((16, 'A1B0', 8), 't=16 ', 't=13 ', 'header'),
                                    ((16, 'A1B0', 8), '\nEND', '\nNOT_END', 'run'),
                                    ((16, 'A1B0', 8), '\nEND', '\nEND\nEXTRA', 'run')):
            with self.subTest(change=(old, new)):
                rec = self.mod.check_dump(*key, self.changed(key, old, new))
                self.assertEqual((rec['status'], rec['failures'][0][0]), ('ERROR', what), rec)

    def test_unreadable_dump_is_an_error_row(self):
        import re as _re
        key = (16, 'A1B0', 8)
        text = self.real[key].stdout
        kap1 = _re.search(r'^KAP 1 (\S+)$', text, _re.M).group(1)
        e1 = _re.search(r' E1=-?\d+', text).group(0)

        def without(prefix):
            return '\n'.join(ln for ln in text.split('\n') if not ln.startswith(prefix))
        cases = {'one KAP line': text.replace(f'KAP 1 {kap1}\n', ''),
                 'no KAP lines': without('KAP '),
                 'no KAP0': without('KAP0 '),
                 'no ACC': without('ACC '),
                 'no E1': text.replace(e1, '', 1),
                 'NaN weight': text.replace(f'KAP 1 {kap1}', 'KAP 1 nan'),
                 'infinite weight': text.replace(f'KAP 1 {kap1}', 'KAP 1 inf'),
                 't twice': text.replace('CKDUMP t=16 ', 'CKDUMP t=16 t=16 ', 1)}
        for what, out in cases.items():
            with self.subTest(what):
                self.assertNotEqual(out, text)
                p = subprocess.CompletedProcess([], 0, out, '')
                rec = self.mod.check_dump(*key, p)
                self.assertEqual(rec['status'], 'ERROR', rec)
                self.assertIn(rec['failures'][0][0], ('parse', 'header'), rec)
        out_file = os.path.join(self.tmp.name, 'nan.json')
        p = subprocess.CompletedProcess([], 0, cases['NaN weight'], '')
        rc, out = self.patched(lambda *a: p, '--t', '16', '--L', '8', '--modes', 'A1B0', '--partial',
                               '--out', out_file)
        self.assertEqual(rc, 1, out)
        self.assertIn('ERROR (parse)', out)
        with open(out_file) as f:
            summary = json.load(f)
        self.assertEqual((summary['ok'], summary['errors'], summary['rows'][0]['status']), (False, 1, 'ERROR'))

    def test_timeout_is_an_error_row_and_out_is_written(self):
        def slow(exe, t, mode, L):
            raise subprocess.TimeoutExpired(['enum_q'], 300)
        out_file = os.path.join(self.tmp.name, 'timeout.json')
        rc, out = self.patched(slow, '--t', '16', '--L', '8', '--modes', 'A1B0', '--partial', '--out', out_file)
        self.assertEqual(rc, 1, out)
        self.assertIn('ERROR (timeout)', out)
        with open(out_file) as f:
            summary = json.load(f)
        self.assertEqual(summary['rows'][0]['failures'][0][0], 'timeout')
        self.assertFalse(summary['ok'])

    def test_malformed_cert_line_is_a_failure(self):
        key = (16, 'A1B0', 8)
        for old, new in ((' reps=1000', ''), ('CERT pass=1000', 'CERT pass=x'), ('CERT pass=1000', 'CERT'),
                         (' reps=1000', ' reps=0'), ('CERT pass=', 'CERTX pass=')):
            with self.subTest(change=(old, new)):
                rec = self.mod.check_dump(*key, self.changed(key, old, new))
                self.assertEqual(rec['status'], 'FAIL', rec)
                self.assertTrue(any(f[0] == 'cert' for f in rec['failures']), rec)

    def test_compiles_without_include_paths_from_the_environment(self):
        from unittest import mock
        real_run, envs = subprocess.run, []

        def spy(cmd, *a, **kw):
            if '-DCK_DUMP_A=1' in cmd:
                envs.append(kw.get('env'))
            return real_run(cmd, *a, **kw)
        dirty = {'CPATH': self.tmp.name, 'C_INCLUDE_PATH': self.tmp.name, 'LIBRARY_PATH': self.tmp.name,
                 'LPATH': self.tmp.name}
        with mock.patch.dict(os.environ, dirty), mock.patch.object(self.mod.subprocess, 'run', spy):
            rc, out = self.run_main('--t', '16', '--L', '8', '--modes', 'A1B0', '--partial')
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(envs), 1)
        self.assertIsNotNone(envs[0])
        self.assertFalse(set(dirty) & set(envs[0]))

    def test_no_slice_is_a_skip_but_not_coverage(self):
        import subprocess as sp
        empty = sp.CompletedProcess([], 0, '', '')
        self.assertEqual(self.mod.check_dump(17, 'A1B0', 4, empty)['status'], 'SKIP_NO_SLICE')
        rc, out = self.patched(lambda *a: empty, '--t', '16', '--L', '8', '--modes', 'A1B0', '--partial')
        self.assertEqual(rc, 1, out)
        self.assertIn('not checked in A1B0: [(16, 8)]', out)

    def test_refuses_bad_cflags(self):
        for bad in ('-O3 -ffast-math', '-O3 @f.rsp', '-O3 -DCPA_TEST_CUT=1', '-O3 -include x.h',
                    '-O3 -Wp,-DX', '-O3 -mpc64', '-O3 -UCPC_FP_OK', '-O3 -frandom-seed=x',
                    '-O3 -frandom-seed=x\\ @example.rsp', "-O3 '-march=native'"):
            with self.subTest(cflags=bad):
                with self.assertRaises(SystemExit) as cm:
                    self.run_main('--t', '13', '--L', '5', '--modes', 'A1B0', '--partial', '--cflags', bad)
                self.assertIn('refusing --cflags', str(cm.exception.code))


if __name__ == '__main__':
    unittest.main()
