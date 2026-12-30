"""The real cube-pair cut in the A1B0 tree (ENUM_Q_CUBE_PAIR_A, on by default since ENUM_Q_VERSION = 5):
python3 -m unittest analysis.test_cube_pair_cut_a

The cut runs the count-only probe's test (cpa_prepare, cpa_step in enum_q.c) and prunes a
prefix where all four A1B0 bits are clear. Its gate (cpc_gate, cpc_allow) is trace -2,
MODE_A1B0 only, ordinary Q, tier 0 (M = 2t) and (t, L) in cpc_allow: t = 13 and 16 with
L = 4..8, t = 14 and 15 with L = 4..7. The switch is on when unset, empty or exactly "1"; any
other value (0 is the rollback) turns it off. Checked here on small windows, at t = 13 (most from
analysis/test_cube_pair_probe_a.py) and at t = 14, 15 and 16:

- (a) answers with the cut on equal the cut-off answers (ENUM_Q_CUBE_PAIR_A=0), with
  ENUM_Q_A1B0_ALIVE unset, 0 and 1; every counter but cpc_* equals the reviewed test-only cut
  build's (-DCPA_TEST_CUT=1);
- (b) per-depth node counts are the cut-off run's minus the probe's cpa_shadow_<n>, and
  cpc_cuts_<n> equals the probe's cpa_kill_<n>; with the probe on too it keeps counting;
- (c) outside the gate (A0, t = 12, t = 14 with L = 8, t = 13 with L = 9, B1, B0, S-mode,
  trace -1, any switch value but unset, empty or exactly "1") the output is byte for byte the
  cut-off output; test-only builds that add (13, 9..9) or (14, 8..8) to cpc_allow do cut those
  windows, so the gate is what stops it;
- (d) a run stopped and resumed, hop after hop, gives the uninterrupted answers (the stop is
  the SIGUSR2 path, triggered after a fixed number of candidates in the test build, so it does
  not depend on timing),
  per-depth nodes and cut counters;
- (e) the answers over a partition of a window by E_2 ranges (q_search._split_spec) are the
  whole window's answers, and nodes and cut counters below depth 1 add up; deeper splits and
  pieces from _continue_specs (resumed and plain) too, with cpc_cuts_<n> counted per attempt;
- (f) with ENUM_Q_CUBE_PAIR_A=0 the output equals that of the commit before the cut (BASE), when
  git can read it or CPC_BASE_SRC names its enum_q.c (CI checks out one commit: skipped there);
  with the cut on, the output equals that of the commit before the counter cpc_fp_unsupported
  (BASE_ON, or CPC_BASE_ON_SRC) but for that counter, which is 0;
- (g) broken copies of the cut fail the checks above;
- (h) fail closed: in a test build (CPC_TEST_HOOKS) a perturbed weight, kappa_0, padded constant,
  offset or mass makes the start-up certification fail on every slice (cpc_cert_fail), so the
  cut never acts and the output is the cut-off output (also at t = 16); a perturbation far below
  its tolerance does not; so does a changed SSE or x87 rounding, flush or precision setting
  (CPC_TEST_FPENV, also at t = 15); a forced overflow in vb_prepare_checked (CPC_TEST_OVF_DEPTH
  after both estimates, CPC_TEST_OVF_EST together with the early return of the az estimate)
  switches the cut off (cpc_ovf = 1), checking goes on for the rest of the slice
  (cpc_ovf_nodes > cpc_ovf) and the answers are unchanged. Copies that skip any of these fail.
- q_search keeps cpc_*; proof work refuses any switch value other than unset, empty or "1".
- CutA needs a machine where the certification can pass (x86-64, GCC 13 or later); elsewhere it
  skips with the reason, and CutUnsupported shows the cut stays off there. CutUnsupported also
  runs on supported machines with a -mfpmath=387 build, where CPC_FP_OK is 0
  (test_cube_pair_consts_a.fp_ok reads the real predicate from the preprocessor, which also
  turns it off for -mlong-double-64). There every refused slice counts in cpc_fp_unsupported as
  well as cpc_cert_fail, and each process prints one CPC_FP_UNSUPPORTED line. The run-time reasons
  in (h) count in cpc_cert_fail only and print no such line.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(ROOT, 'muse-resume', 'pipeline')
SRC = os.path.join(PIPE, 'enum_q.c')
sys.path.insert(0, PIPE)
sys.path.insert(0, os.path.join(ROOT, 'cluster'))
sys.path.insert(0, os.path.join(ROOT, 'analysis'))

import piece_store  # noqa: E402
import q_search  # noqa: E402
from test_cube_pair_probe_a import (CC, PROBE, ALIVE, WA5, WA6, WA4, W05, W06,  # noqa: E402
                                    counters, per_depth_nodes)
from test_cube_pair_consts_a import CERT_OK, CERT_WHY, fp_ok  # noqa: E402

CUT = 'ENUM_Q_CUBE_PAIR_A'
BASE = '0c96ebf9'          # origin/main just before the cut was added
BASE_ON = '16be2cda'       # origin/main just before cpc_fp_unsupported was added (the cut is on by default)
WA7 = ('A1B0', '13 7 41 2 140 140 1204 1204 5840 5840 17634 17634')                    # L = 7, in the gate
IN_GATE = (WA5, WA6, WA4, WA7)
L8 = ('A1B0', '13 8 40 2 150 150 1199 1199 5360 5360 14815 14815')                      # t = 13, L = 8: in the gate
T14 = ('A1B0', '14 5 47 2 105 105 951 951 4876 4876 15644 15644')                       # t = 14, L = 5: in the gate
T14_4 = ('A1B0', '14 4 48 2 95 95 996 996 6078 6078 23976 23976')                       # t = 14, L = 4
T14_6 = ('A1B0', '14 6 46 2 136 136 1348 1348 7688 7688 27956 27956 67948 67948')       # t = 14, L = 6
T14_7 = ('A1B0', '14 7 45 2 155 155 1500 1500 8351 8351 29651 29651 70424 70424 114337 114337')  # t = 14, L = 7
T15 = ('A1B0', '15 5 51 2 126 126 1405 1405 9142 9142 38562 38562 110875 110875')       # t = 15, L = 5: in the gate (v6)
T16 = ('A1B0', '16 8 52 2 205 205 2335 2335 15606 15606 68080 68080 204162 204162')   # t = 16, L = 8: in the gate (v6)
IN_GATE_NEW = (T14_4, T14, T14_6, T14_7, L8, T15, T16)  # entries added after t = 13, L = 4..7 (fewer settings each)
T14_8 = ('A1B0', '14 8 44 2 172 172 1611 1611 8650 8650 29511 29511 67112 67112 104043 104043')  # t = 14, L = 8: outside
T13_9 = ('A1B0', '13 9 39 2 169 169 1365 1365 6231 6231 17796 17796 33333 33333')       # t = 13, L = 9: outside
T12 = ('A1B0', '12 5 39 2 74 74 465 465 1638 1638')                                     # t = 12
B1 = ('B1', '13 7 43 2 140 140 1204 1204 5840 5842')
B0 = ('B0', '13 4 46 2 69 69 513 513 2158 2158')
SMODE = ('A0', '13 6 40 2 94 94 636 636 2438 2438')
SMODE_ENV = {'ENUM_Q_F': '3', 'ENUM_Q_S': '3'}
# whole windows split by E_2 for (e): (mode, t, L, ceiling, [[lo, hi], ...] over E_1..E_k)
SPLIT = (('A1B0', 13, 5, Fraction(43, 2), [[102, 102], [900, 916], [4640, 4640], [15073, 15073], [32590, 32590]]),
         ('A1B0', 13, 4, Fraction(46, 2), [[66, 66], [460, 490], [1943, 1943]]),
         ('A1B0', 14, 6, Fraction(46, 2), [[136, 136], [1340, 1356], [7688, 7688], [27956, 27956], [67948, 67948]]),
         ('A1B0', 13, 8, Fraction(40, 2), [[150, 150], [1190, 1206], [5360, 5360], [14815, 14815]]))
ALIVES = (None, '', '0', '1')     # None: ENUM_Q_A1B0_ALIVE not in the environment at all
CUT_NAME = re.compile(r' cpc_[a-z0-9_]+=\d+')
NOTHING = re.compile(r'(?!)')
FP_COUNTER = re.compile(r' cpc_fp_unsupported=\d+')
FP_NOTE = re.compile(r'^CPC_FP_UNSUPPORTED .*\n', re.M)      # enum_q's diagnostic line
# WA6 with five E_1 slices in the gate, so five refusals in one process where CPC_FP_OK is 0
SLICES = ('A1B0', '13 6 42 2 116 120 1046 1046 5233 5233 16662 16662 35412 35412 51298 51298')


def strip(stderr, names=CUT_NAME):
    """The stderr without elapsed time and without the given counters."""
    return re.sub(r' elapsed=\d+ ', ' ', names.sub('', stderr))


def depth_counts(c, name, t):
    return [c.get(f'{name}_{n}', 0) for n in range(1, t + 1)]


# Broken copies of the cut for (g), all in one build: (name, old text, new text), where MUT(k) is
# true only when CPC_TEST_MUTANT=k, k = position + 1. Each mutant must fail some check.
MUT_DEF = ('static int cpc_mut_id(void){ static int m=-1; if(m<0){ const char *e=getenv("CPC_TEST_MUTANT");'
           ' m=e?atoi(e):0; } return m; }\n#define MUT(k) (cpc_mut_id()==(k))\n'
           # CPC_TEST_STOP_AT=N (same build): stop like SIGUSR2 at the N-th candidate tested after
           # the cursor path, so a stop does not depend on the machine's speed.
           'static int cpc_test_stop(void){ static long long n=-1, k=0; if(n<0){ const char *e='
           'getenv("CPC_TEST_STOP_AT"); n=e?atoll(e):0; } return n>0 && ++k>=n; }\n')
STOP_OLD, STOP_NEW = 'if(!resuming && (stop_asked ||', 'if(!resuming && (stop_asked || cpc_test_stop() ||'
STOP_STEPS = 15000          # candidates per stopped attempt in (d) and (e)
T14_7_STEPS, L8_STEPS = 700, 60   # the same for the smaller windows of the new entries (4 and 5 hops)
MUTANTS = (
    ('kill_all', '#define CPA_KILL_BELOW (-1e-5)', '#define CPA_KILL_BELOW (MUT(1) ? 1e300 : -1e-5)'),
    ('eager', '  if(!cpa_step(n)) return 0;\n  if(cpc_on)',            # also resume_skip (MUT(4))
     '  if((MUT(4) && resuming) || (!cpa_step(n) && (!MUT(2) || cpa_mask[n]==cpa_mask[n-1]))) return 0;\n'
     '  if(cpc_on)'),
    ('count_depth', 'if(!resuming) cpc_cuts[n]++;', 'if(!resuming) cpc_cuts[n+MUT(3)]++;'),
    ('resume_skip', None, None),                                    # cpa_step skipped on the cursor path
    ('no_table', '    if(t==cpc_allow[i][0] && L>=cpc_allow[i][1] && L<=cpc_allow[i][2]) return 1;\n  return 0;',
     '    if(t==cpc_allow[i][0] && L>=cpc_allow[i][1] && L<=cpc_allow[i][2]) return 1;\n  return MUT(5);'),
    ('a0_too', 'if(trace_k!=2 || mode!=MODE_A1B0 ||',
     'if(trace_k!=2 || (mode!=MODE_A1B0 && !(MUT(6) && mode==MODE_A0)) ||'),
    ('switch_loose', 'cenv=(!copt || !*copt || strcmp(copt,"1")==0);',
     'cenv=(!copt || !*copt || (MUT(7) ? atoi(copt)==1 : strcmp(copt,"1")==0));'),
    ('cert_skip', 'if(cut){ cpc_used=1; if(cpc_cert(F))', 'if(cut){ cpc_used=1; if(MUT(8) || cpc_cert(F))'),
    ('ovf_ignored', 'if(cpc_on){ cpc_on=0; cpc_ovf++; }', 'if(cpc_on && !MUT(9)){ cpc_on=0; cpc_ovf++; }'),
    # the overflow test after the az estimate's early return, as before the review of PR 781
    ('ovf_late', "  if(ovf) return vb_overflow();                     // before the estimate's return",
     "  if(ovf && !MUT(10)) return vb_overflow();          // before the estimate's return"),
    # checking stops once an overflow has switched the cut off
    ('chk_stops', 'if(__builtin_expect(vb_chk,0))', 'if(__builtin_expect(MUT(11) ? cpc_on : vb_chk,0))'),
    ('fpenv_skip', 'if(!CPC_FP_OK || !cpc_fpenv_ok()) return 0;',
     'if(!CPC_FP_OK || (!MUT(12) && !cpc_fpenv_ok())) return 0;'),
)
TEST = '-DENUM_Q_TEST_BUILD'         # enum_q.c refuses the test macros without it
HOOKS = [TEST, '-DCPC_TEST_HOOKS=1']  # CPC_TEST_BUMP, _FPENV, _OVF_DEPTH and _OVF_EST (see (h))
BUMPS = ('w', 'k0', 'c', 'o', 'f')    # each must fail the certification
OVF_DEPTH = '12'                      # deep enough that dropping the moments there stays cheap
OVF_DEPTHS = {T14_6[1]: '10'}          # this t = 14 window has no checked node at depth 12
FPENVS = ('mxcsr_rc', 'mxcsr_ftz', 'mxcsr_daz', 'x87_rc', 'x87_pc')   # each must fail the certification
MUT_ID = {m[0]: i + 1 for i, m in enumerate(MUTANTS)}


@unittest.skipUnless(CC and CERT_OK, f'certification not supported here: {CERT_WHY} (CutUnsupported runs)')
class CutA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        with open(SRC, 'rb') as fh:
            src = fh.read().decode().replace('\r\n', '\n')
        anchor = '#ifndef CPA_TEST_CUT\n'
        assert src.count(anchor) == 1
        mut = src.replace(anchor, MUT_DEF + anchor)
        assert mut.count(STOP_OLD) == 1
        mut = mut.replace(STOP_OLD, STOP_NEW)
        for name, old, new in MUTANTS:
            if old is not None:
                assert mut.count(old) == 1, (name, mut.count(old))
                mut = mut.replace(old, new)
        sources = {'plain': SRC, 'mut': os.path.join(cls.tmp.name, 'mut.c')}
        with open(sources['mut'], 'w') as fh:
            fh.write(mut)
        flags = {'plain': [], 'testcut': [TEST, '-DCPA_TEST_CUT=1'], 'mut': HOOKS, 'hooks': HOOKS,
                 't13l9': [TEST, '-DCPC_TEST_ALLOW_T=13', '-DCPC_TEST_ALLOW_LMIN=9', '-DCPC_TEST_ALLOW_LMAX=9'],
                 't14l8': [TEST, '-DCPC_TEST_ALLOW_T=14', '-DCPC_TEST_ALLOW_LMIN=8', '-DCPC_TEST_ALLOW_LMAX=8']}
        # BASE's enum_q.c for (f), when it can be read (CPC_BASE_SRC=<file> where git cannot).
        cls.base_src = os.environ.get('CPC_BASE_SRC')
        if not cls.base_src:
            r = subprocess.run(['git', '-C', ROOT, 'show', f'{BASE}:muse-resume/pipeline/enum_q.c'],
                               capture_output=True)
            if r.returncode == 0:
                cls.base_src = os.path.join(cls.tmp.name, 'base.c')
                with open(cls.base_src, 'wb') as fh:
                    fh.write(r.stdout)
        if cls.base_src:
            sources['base'], flags['base'] = cls.base_src, []
        # The same for BASE_ON (CPC_BASE_ON_SRC=<file> where git cannot).
        cls.base_on_src = os.environ.get('CPC_BASE_ON_SRC')
        if not cls.base_on_src:
            r = subprocess.run(['git', '-C', ROOT, 'show', f'{BASE_ON}:muse-resume/pipeline/enum_q.c'],
                               capture_output=True)
            if r.returncode == 0:
                cls.base_on_src = os.path.join(cls.tmp.name, 'base_on.c')
                with open(cls.base_on_src, 'wb') as fh:
                    fh.write(r.stdout)
        if cls.base_on_src:
            sources['base_on'], flags['base_on'] = cls.base_on_src, []
        cls.exe, builds = {}, []
        for name in flags:
            cls.exe[name] = os.path.join(cls.tmp.name, 'enum_q_' + name)
            builds.append(subprocess.Popen([CC, '-O2', *flags[name], '-o', cls.exe[name],
                                            sources.get(name, SRC), '-lm']))
        assert all(b.wait() == 0 for b in builds), 'enum_q did not build'
        cls.cache = {}

    def binary(self, build):
        """(executable, extra environment) of a build name; 'mut_<name>' is the mutant build."""
        if build.startswith('mut_'):
            return self.exe['mut'], {'CPC_TEST_MUTANT': str(MUT_ID[build[4:]])}
        return self.exe[build], {}

    def stop_binary(self, build):
        """The build with the CPC_TEST_STOP_AT stop: the mutant build, with no mutant for 'plain'."""
        if build == 'plain':
            return self.exe['mut'], {}
        assert build.startswith('mut_'), build
        return self.binary(build)

    def run_q(self, win, build='plain', **env):
        mode, args = win
        key = (mode, args, build, tuple(sorted(env.items())))
        if key not in self.cache:
            full = {k: v for k, v in os.environ.items() if not k.startswith('ENUM_Q_')}
            exe, extra = self.binary(build)
            full.update(ENUM_Q_MODE=mode, ENUM_Q_TRACE='2', **extra)
            full.update(env)
            full = {k: v for k, v in full.items() if v is not None}       # None: leave the variable unset
            p = subprocess.run([exe, *args.split()], env=full, capture_output=True, text=True, timeout=600)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.cache[key] = (p.stdout, p.stderr)
        return self.cache[key]

    # ---- the checks, as lists of problems so that (g) can run them on broken builds ----
    def problems_answers(self, build='plain', wins=IN_GATE, alives=ALIVES):
        """(a): answers equal the cut-off run's; counters but cpc_* equal the test-only cut's."""
        bad = []
        for win in wins:
            for alive in alives:
                off_out, off_err = self.run_q(win, **{CUT: '0', ALIVE: alive})
                on_out, on_err = self.run_q(win, build, **{CUT: '1', ALIVE: alive})
                tc_out, tc_err = self.run_q(win, 'testcut', **{CUT: '0', PROBE: '1', ALIVE: alive})
                if on_out != off_out:
                    bad.append(('answers', win, alive))
                if strip(on_err) != strip(tc_err, re.compile(r' cpa_[a-z0-9_]+=\d+')):
                    bad.append(('counters', win, alive))
                c = counters(on_err)
                if c.get('cpc_mode') != 1 or 'cpa_mode' in c:
                    bad.append(('names', win, alive))
        return bad

    def problems_nodes(self, build='plain', wins=IN_GATE, alives=('0', '1')):
        """(b): nodes = cut-off nodes - cpa_shadow, depth by depth; cpc_cuts_<n> = cpa_kill_<n>."""
        bad = []
        for win in wins:
            t = int(win[1].split()[0])
            for alive in alives:
                p_err = self.run_q(win, **{CUT: '0', PROBE: '1', ALIVE: alive})[1]
                on_err = self.run_q(win, build, **{CUT: '1', ALIVE: alive})[1]
                both_err = self.run_q(win, build, **{CUT: '1', PROBE: '1', ALIVE: alive})[1]
                p, on, both = counters(p_err), counters(on_err), counters(both_err)
                want = [a - b for a, b in zip(per_depth_nodes(p_err), depth_counts(p, 'cpa_shadow', t))]
                if per_depth_nodes(on_err) != want or per_depth_nodes(both_err) != want:
                    bad.append(('nodes', win, alive))
                if depth_counts(on, 'cpc_cuts', t) != depth_counts(p, 'cpa_kill', t) or \
                        on.get('cpc_cuts') != p.get('cpa_kill') or not on.get('cpc_cuts'):
                    bad.append(('cuts', win, alive))
                # With the probe on too: the probe counts as before, minus what the cut skipped.
                pk = {k: v for k, v in p.items() if k.startswith('cpa_') and 'shadow' not in k}
                bk = {k: v for k, v in both.items() if k.startswith('cpa_') and 'shadow' not in k}
                if pk != bk or both.get('cpa_shadow') != 0 or \
                        {k: v for k, v in both.items() if k.startswith('cpc_')} != \
                        {k: v for k, v in on.items() if k.startswith('cpc_')}:
                    bad.append(('probe_too', win, alive))
        return bad

    def outside_cases(self):
        """(window, env) pairs where the switch is on but the cut must not act, and pairs where
        the switch is not exactly "1"."""
        cases = [(win, {CUT: '1', ALIVE: a}) for win in (W05, W06, T12, T14_8, T13_9) for a in ('0', '1')]
        cases += [(B1, {CUT: '1'}), (B0, {CUT: '1'}), (SMODE, {CUT: '1', **SMODE_ENV}),
                  (WA4, {CUT: '1', 'ENUM_Q_TRACE': '1'})]
        cases += [(WA4, {CUT: v}) for v in ('0', '01', ' 1', '1 ', 'yes', '2', '+1', '1\t')]
        cases += [(WA4, {CUT: v, PROBE: '1'}) for v in ('0', ' 1', 'yes')]
        return cases

    def problems_outside(self, build='plain'):
        """(c): byte-identical output and no cpc_* name outside the gate."""
        bad = []
        for win, env in self.outside_cases():
            off_env = dict(env, **{CUT: '0'})
            on_out, on_err = self.run_q(win, build, **env)
            off_out, off_err = self.run_q(win, **off_env)
            if (on_out, strip(on_err, NOTHING)) != (off_out, strip(off_err, NOTHING)):
                bad.append(('changed', win, env))
            if 'cpc_' in on_err:
                bad.append(('names', win, env))
        return bad

    def hop_run(self, win, build, env, steps):
        """Run win, stopping after `steps` candidates (CPC_TEST_STOP_AT), resume from RESUME_CURSOR,
        again and again. Returns (stdout lines, summed counters, summed per-depth nodes, hops)."""
        mode, args = win
        full = {k: v for k, v in os.environ.items() if not k.startswith(('ENUM_Q_', 'CPC_TEST_'))}
        exe, extra = self.stop_binary(build)
        full.update(ENUM_Q_MODE=mode, ENUM_Q_TRACE='2', ENUM_Q_MAX_SEC='600', CPC_TEST_STOP_AT=str(steps),
                    **extra, **env)
        lines, tot, nodes, cursor, hops = [], {}, None, None, 0
        while True:
            e = dict(full)
            if cursor:
                e['ENUM_Q_RESUME'] = cursor
            p = subprocess.run([exe, *args.split()], env=e, capture_output=True, text=True, timeout=600)
            out, err = p.stdout, p.stderr
            self.assertEqual(p.returncode, 0, err)
            hops += 1
            lines += out.splitlines()
            for k, v in counters(err).items():
                if k.startswith(('cpc_cuts', 'cpa_kill', 'cpa_hits', 'cpa_shadow', 'cpa_dead')) or k == 'solutions':
                    tot[k] = tot.get(k, 0) + v
            d = per_depth_nodes(err)
            nodes = d if nodes is None else [a + b for a, b in zip(nodes, d)]
            m = re.search(r'^RESUME_CURSOR((?:\s+-?\d+)+)$', err, re.M)
            if not m:
                return lines, tot, nodes, hops
            cursor = ','.join(m.group(1).split())
            self.assertLess(hops, 200)

    def problems_resume(self, build='plain', envs=({CUT: '1'}, {CUT: '1', PROBE: '1'}), win=WA6, steps=STOP_STEPS):
        """(d): hop-by-hop resumed runs equal the uninterrupted run (cut on, probe on and off)."""
        bad = []
        for env in envs:
            out, err = self.run_q(win, **env)                   # the plain build, not stopped
            c = counters(err)
            want_tot = {k: v for k, v in c.items()
                        if k.startswith(('cpc_cuts', 'cpa_kill', 'cpa_hits', 'cpa_shadow', 'cpa_dead'))
                        or k == 'solutions'}
            lines, tot, nodes, hops = self.hop_run(win, build, env, steps)
            if hops < 3:
                bad.append(('too_few_hops', hops))
            if lines != out.splitlines() or tot != want_tot or nodes != per_depth_nodes(err):
                bad.append(('resume', env, hops))
        return bad

    def problems_split(self, build='plain'):
        """(e): a partition by E_2 ranges gives the whole window's answers and counts."""
        bad = []
        for mode, t, L, ceil, spec in SPLIT:
            def win(s):
                return (mode, ' '.join([str(t), str(L), str(ceil.numerator), str(ceil.denominator)] +
                                       [f'{lo} {hi}' for lo, hi in s]))
            pieces, todo = [], [spec]
            while todo:                       # halve E_2 (q_search's split) down to ranges of <= 4
                s = todo.pop(0)
                halves = q_search._split_spec(s, t, L, ceil, depth=2, bias_pct=50)
                if halves and s[1][1] - s[1][0] >= 4:
                    todo += halves
                else:
                    pieces.append(s)
            assert len(pieces) >= 4 and all(p[0] == spec[0] for p in pieces), pieces
            for alive in (None, '1'):
                env = {CUT: '1', ALIVE: alive}
                w_out, w_err = self.run_q(win(spec), build, **env)
                wc = counters(w_err)
                lines, nodes, cuts = [], [0] * t, [0] * t
                for p in pieces:
                    o, e = self.run_q(win(p), build, **env)
                    lines += o.splitlines()
                    nodes = [a + b for a, b in zip(nodes, per_depth_nodes(e))]
                    cuts = [a + b for a, b in zip(cuts, depth_counts(counters(e), 'cpc_cuts', t))]
                if lines != w_out.splitlines() or nodes[1:] != per_depth_nodes(w_err)[1:] or \
                        cuts[1:] != depth_counts(wc, 'cpc_cuts', t)[1:] or not sum(cuts[1:]):
                    bad.append(('split', mode, L, alive))
        return bad

    def run_spec(self, mode, t, L, ceil, spec, build, env, stop_at=None):
        """One q_search spec (list of ranges, or {'ranges', 'resume'}) the way _run_enum_q runs it;
        with stop_at, stopped after that many candidates (CPC_TEST_STOP_AT, the stop build).
        Returns (stdout, stderr, cursor list or None)."""
        args = [str(t), str(L), str(ceil.numerator), str(ceil.denominator)]
        for lo, hi in q_search._spec_ranges(spec):
            args += [str(lo), str(hi or 0)]
        exe, extra = self.stop_binary(build) if stop_at else self.binary(build)
        full = {k: v for k, v in os.environ.items() if not k.startswith(('ENUM_Q_', 'CPC_TEST_'))}
        full.update(ENUM_Q_MODE=mode, ENUM_Q_TRACE='2', ENUM_Q_MAX_SEC='600', **extra, **env)
        if stop_at:
            full['CPC_TEST_STOP_AT'] = str(stop_at)
        resume = q_search._spec_resume(spec)
        if resume:
            full['ENUM_Q_RESUME'] = ','.join(map(str, resume))
        p = subprocess.run([exe, *args], env=full, capture_output=True, text=True, timeout=600)
        out, err = p.stdout, p.stderr
        self.assertEqual(p.returncode, 0, err)
        m = re.search(r'^RESUME_CURSOR((?:\s+-?\d+)+)$', err, re.M)
        return out, err, ([int(x) for x in m.group(1).split()] if m else None)

    def problems_split_deep(self, build='plain'):
        """(e), deeper: cpc_cuts_<n> are per-attempt counts.

        1. WA4 has one kill, at depth 3. Pieces split at E_4 (q_search._split_spec) each enter that
           killed ancestor again, so each one reports cpc_cuts_3=1: counts at or above the split
           level repeat, counts below it add up.
        2. WA6 run as q_search runs a stopped piece: stopped (CPC_TEST_STOP_AT), continued with
           _continue_specs (one resume spec plus plain sibling specs), a sibling split again with
           _split_spec, stopped and continued again. The ancestors these pieces enter again lie on a
           cursor path, so they are alive: answers and cpc_cuts_<n> at every depth add up to the
           whole window's, and nodes do below the deepest fixed level."""
        bad = []
        mode, t, L, ceil = 'A1B0', 13, 4, Fraction(46, 2)
        spec = [[66, 66], [473, 473], [1943, 1943]]
        pieces, todo = [], [spec]
        while todo and len(pieces) + len(todo) < 4:
            halves = q_search._split_spec(todo.pop(0), t, L, ceil, depth=6, bias_pct=50)
            todo += halves
        pieces = todo
        assert len(pieces) == 4 and all(len(p) == 4 and p[:3] == spec for p in pieces), pieces
        w_out, w_err, _ = self.run_spec(mode, t, L, ceil, spec, build, {CUT: '1'})
        whole = depth_counts(counters(w_err), 'cpc_cuts', t)
        if whole != [0, 0, 1] + [0] * (t - 3):
            bad.append(('deep_fixture', whole))
        got = [depth_counts(counters(self.run_spec(mode, t, L, ceil, p, build, {CUT: '1'})[1]), 'cpc_cuts', t)
               for p in pieces]
        if any(g != whole for g in got):                      # the depth-3 kill, once per piece
            bad.append(('deep_repeat', got))
        mode, t, L, ceil = 'A1B0', 13, 6, Fraction(42, 2)
        spec = [[120, 120], [1046, 1046], [5233, 5233], [16662, 16662], [35412, 35412], [51298, 51298]]
        depth = 10
        for env in ({CUT: '1'}, {CUT: '1', PROBE: '1'}):
            w_out, w_err, _ = self.run_spec(mode, t, L, ceil, spec, 'plain', env)
            queue, lines, nodes, cuts, stops, kinds = [spec], [], [0] * t, [0] * t, 0, set()
            while queue:
                s = queue.pop(0)
                o, e, cur = self.run_spec(mode, t, L, ceil, s, build, env, STOP_STEPS if stops < 4 else None)
                lines += o.splitlines()
                nodes = [a + b for a, b in zip(nodes, per_depth_nodes(e))]
                cuts = [a + b for a, b in zip(cuts, depth_counts(counters(e), 'cpc_cuts', t))]
                kinds.add('resume' if q_search._spec_resume(s) else 'plain')
                if cur:
                    stops += 1
                    cont = q_search._continue_specs(s, cur, t, L, ceil, depth=depth)
                    plain = [c for c in cont[1:] if q_search._split_spec(c, t, L, ceil, depth=depth)]
                    if plain and 'split' not in kinds:              # split one sibling as well
                        cont.remove(plain[0])
                        cont += q_search._split_spec(plain[0], t, L, ceil, depth=depth)
                        kinds.add('split')
                    queue += cont
            if stops < 2 or not {'resume', 'plain', 'split'} <= kinds:
                bad.append(('deep_too_few_stops', stops, sorted(kinds)))
            if sorted(lines) != sorted(w_out.splitlines()) or len(set(lines)) != len(lines):
                bad.append(('deep_answers', env))
            if cuts != depth_counts(counters(w_err), 'cpc_cuts', t) or not sum(cuts):
                bad.append(('deep_cuts', env, cuts))
            if nodes[depth:] != per_depth_nodes(w_err)[depth:]:
                bad.append(('deep_nodes', env))
        return bad

    def problems_cert(self, build='hooks', wins=(WA6, T14_6, T16)):
        """(h): a perturbed constant fails the certification on every slice, so the output is the
        cut-off output plus cpc_* names; a perturbation far below the tolerance changes nothing."""
        bad = []
        for win in wins:
            off_out, off_err = self.run_q(win, **{CUT: '0'})
            on_out, on_err = self.run_q(win, **{CUT: '1'})
            for bump in BUMPS:
                out, err = self.run_q(win, build, **{CUT: '1', 'CPC_TEST_BUMP': bump})
                c = counters(err)
                if out != off_out:
                    bad.append(('answers', win, bump))
                if c.get('cpc_cuts') != 0 or not c.get('cpc_cert_fail') or c.get('cpc_ovf') != 0:
                    bad.append(('cert', win, bump))
                if strip(err) != strip(off_err):
                    bad.append(('nodes', win, bump))
            out, err = self.run_q(win, build, **{CUT: '1', 'CPC_TEST_BUMP': 'w_small'})
            if (out, strip(err, NOTHING)) != (on_out, strip(on_err, NOTHING)):
                bad.append(('resolution', win))
        return bad

    def problems_ovf(self, build='hooks', wins=(WA6, T14_6)):
        """(h): a forced overflow switches the cut off for the slice and is counted once, also when
        it comes with the az estimate's early return; checking goes on after the cut is off
        (cpc_ovf_nodes > cpc_ovf); answers stay the cut-off answers."""
        bad = []
        for win in wins:
            off_out = self.run_q(win, **{CUT: '0'})[0]
            on = counters(self.run_q(win, **{CUT: '1'})[1])
            for kind, var in (('ovf', 'CPC_TEST_OVF_DEPTH'), ('ovf_est', 'CPC_TEST_OVF_EST')):
                out, err = self.run_q(win, build, **{CUT: '1', var: OVF_DEPTHS.get(win[1], OVF_DEPTH)})
                c = counters(err)
                if out != off_out:
                    bad.append(('answers', win, kind))
                if c.get('cpc_ovf') != 1 or c.get('cpc_cert_fail') != 0 or c.get('cpc_cuts', 0) > on['cpc_cuts']:
                    bad.append((kind, win, c.get('cpc_ovf'), c.get('cpc_cuts')))
                elif not c.get('cpc_ovf_nodes', 0) > c['cpc_ovf']:
                    bad.append(('ovf_nodes', win, kind, c.get('cpc_ovf_nodes')))
        return bad

    def problems_fpenv(self, build='hooks', wins=(WA6,)):
        """(h): a floating-point environment other than the assumed one fails the certification,
        so the output is the cut-off output plus cpc_* names."""
        bad = []
        for win in wins:
            off_out, off_err = self.run_q(win, **{CUT: '0'})
            for fe in FPENVS:
                out, err = self.run_q(win, build, **{CUT: '1', 'CPC_TEST_FPENV': fe})
                c = counters(err)
                if out != off_out or strip(err) != strip(off_err):
                    bad.append(('answers', win, fe))
                if c.get('cpc_cuts') != 0 or not c.get('cpc_cert_fail'):
                    bad.append(('fpenv', win, fe))
        return bad

    # ---- the tests ----
    def test_a_answers_and_counters(self):
        self.assertEqual(self.problems_answers(), [])
        self.assertEqual(self.problems_answers(wins=IN_GATE_NEW, alives=(None, '0')), [])
        for win in IN_GATE + IN_GATE_NEW:                     # the real constants always pass
            c = counters(self.run_q(win, **{CUT: '1'})[1])
            self.assertEqual((c['cpc_cert_fail'], c['cpc_ovf']), (0, 0), win)
            self.assertGreater(c['cpc_cuts'], 0, win)

    def test_b_nodes_are_cutoff_minus_skipped(self):
        self.assertEqual(self.problems_nodes(), [])
        self.assertEqual(self.problems_nodes(wins=IN_GATE_NEW, alives=('1',)), [])

    def test_c_nothing_outside_the_gate(self):
        self.assertEqual(self.problems_outside(), [])
        # The probe does kill in these windows, so only the gate keeps the cut out ...
        for win in (W05, W06, T14_8, T13_9):
            self.assertGreater(counters(self.run_q(win, **{CUT: '0', PROBE: '1'})[1])['cpa_kill'], 0, win)
        # ... and test-only builds that add (13, 9..9) or (14, 8..8) to cpc_allow cut them,
        # with the same answers, while the windows of the default entries are cut as before.
        for build, win in (('t13l9', T13_9), ('t14l8', T14_8)):
            for alive in ('', '1'):
                with self.subTest(build=build, alive=alive):
                    on_out, on_err = self.run_q(win, build, **{CUT: '1', ALIVE: alive})
                    p = counters(self.run_q(win, **{CUT: '0', PROBE: '1', ALIVE: alive})[1])
                    self.assertEqual(on_out, self.run_q(win, **{CUT: '0', ALIVE: alive})[0])
                    self.assertEqual(counters(on_err)['cpc_cuts'], p['cpa_kill'])
                    a_out, a_err = self.run_q(WA5, build, **{CUT: '1', ALIVE: alive})
                    b_out, b_err = self.run_q(WA5, **{CUT: '1', ALIVE: alive})
                    self.assertEqual((a_out, strip(a_err, NOTHING)), (b_out, strip(b_err, NOTHING)))
            self.assertNotIn('cpc_', self.run_q(T13_9 if build == 't14l8' else T14_8, build, **{CUT: '1'})[1])
            self.assertNotIn('cpc_', self.run_q(T12, build, **{CUT: '1'})[1])

    def test_c_alive_mask_untouched(self):
        # The cut never reads or writes the ALIVE_* masks. In the source: no cpa_*/cpc_* function
        # names them. In runs: with the alive mask off (0) and on (unset, 1) the cut's answers are
        # the cut-off answers of the same setting (test_a), and the a1b0_* counters equal those of
        # the reviewed test-only cut build.
        with open(SRC, encoding='utf-8') as fh:
            src = fh.read()
        block = src[src.index('#ifndef CPA_TEST_CUT'):src.index('static inline int ed_cut(')]
        self.assertIn('static inline int cpa_cut(int n)', block)
        self.assertIsNone(re.search(r'ALIVE|a1b0_|\bcm\b|alive_mask|root_mask|node_mask', block))
        for win in IN_GATE + (T14_6,):
            outs = set()
            for alive in ALIVES:
                out, err = self.run_q(win, **{CUT: '1', ALIVE: alive})
                c = counters(err)
                tc = counters(self.run_q(win, 'testcut', **{CUT: '0', PROBE: '1', ALIVE: alive})[1])
                self.assertEqual({k: v for k, v in c.items() if k.startswith('a1b0_')},
                                 {k: v for k, v in tc.items() if k.startswith('a1b0_')})
                self.assertEqual(c.get('a1b0_alive_mode', 0), 0 if alive == '0' else 1)
                outs.add(out)
            self.assertEqual(len(outs), 1, win)           # same answers with the alive mask off and on

    def test_d_resume(self):
        self.assertEqual(self.problems_resume(), [])
        for win, steps in ((T14_7, T14_7_STEPS), (L8, L8_STEPS)):         # the new gate entries
            with self.subTest(win=win):
                self.assertEqual(self.problems_resume(envs=({CUT: '1'},), win=win, steps=steps), [])

    def test_e_split(self):
        self.assertEqual(self.problems_split(), [])

    def test_e_split_deeper_with_resumed_pieces(self):
        self.assertEqual(self.problems_split_deep(), [])

    def test_f_default_output_equals_base(self):
        if not self.base_src:
            self.skipTest(f'git cannot read {BASE} (shallow checkout) and CPC_BASE_SRC is unset')
        for win, env in [(w, e) for w in (WA4, WA7, W05, B1, L8) for e in ({}, {ALIVE: '0'}, {PROBE: '1'})] + \
                [(WA5, {}), (WA6, {})]:
            with self.subTest(win=win, env=env):
                new_out, new_err = self.run_q(win, **{CUT: '0', **env})
                old_out, old_err = self.run_q(win, 'base', **env)
                self.assertEqual((new_out, strip(new_err, NOTHING)), (old_out, strip(old_err, NOTHING)))

    def test_f_cut_on_output_equals_commit_before_the_counter(self):
        if not self.base_on_src:
            self.skipTest(f'git cannot read {BASE_ON} (shallow checkout) and CPC_BASE_ON_SRC is unset')
        for win, env in [(w, e) for w in IN_GATE + IN_GATE_NEW + (SLICES,) for e in ({}, {PROBE: '1'})] + \
                [(w, {}) for w in (W05, B1, B0, T12)]:
            with self.subTest(win=win, env=env):
                new_out, new_err = self.run_q(win, **env)
                old_out, old_err = self.run_q(win, 'base_on', **env)
                self.assertEqual((new_out, strip(new_err, FP_COUNTER)), (old_out, strip(old_err, NOTHING)))
                self.assertNotIn('cpc_fp_unsupported', old_err)
                self.assertEqual(counters(new_err).get('cpc_fp_unsupported'), 0 if 'cpc_mode' in old_err else None)
                self.assertNotIn('CPC_FP_UNSUPPORTED', new_err)

    def test_g_mutant_build_unbroken_by_default(self):
        # With CPC_TEST_MUTANT unset the mutant build behaves as the plain one.
        for win, env in ((WA5, {CUT: '1'}), (WA4, {CUT: '1', PROBE: '1'}), (W05, {CUT: '1'}), (WA6, {})):
            with self.subTest(win=win, env=env):
                m_out, m_err = self.run_q(win, 'mut', **env)
                p_out, p_err = self.run_q(win, **env)
                self.assertEqual((m_out, strip(m_err, NOTHING)), (p_out, strip(p_err, NOTHING)))

    def test_g_broken_cuts_fail(self):
        # Each mutant must fail with the problem it breaks, not with any problem: the resume mutant
        # must give a resume difference (answers, counters or nodes), not only too few stops.
        small = {'wins': (WA4, WA5), 'alives': ('1',)}          # fewer runs: each mutant must still fail
        checks = {'cert_skip': (self.problems_cert, {'wins': (WA6,)}, 'cert'),
                  'ovf_ignored': (self.problems_ovf, {'wins': (WA6,)}, 'ovf'),
                  'ovf_late': (self.problems_ovf, {'wins': (WA6,)}, 'ovf_est'),
                  'chk_stops': (self.problems_ovf, {'wins': (WA6,)}, 'ovf_nodes'),
                  'fpenv_skip': (self.problems_fpenv, {}, 'fpenv'),
                  'kill_all': (self.problems_answers, small, 'answers'),
                  'eager': (self.problems_nodes, small, 'nodes'),
                  'count_depth': (self.problems_nodes, small, 'cuts'),
                  'resume_skip': (self.problems_resume, {'envs': ({CUT: '1'},)}, 'resume'),
                  'no_table': (self.problems_outside, {}, 'changed'),
                  'a0_too': (self.problems_outside, {}, 'changed'),
                  'switch_loose': (self.problems_outside, {}, 'changed')}
        self.assertEqual(set(checks), {m[0] for m in MUTANTS})
        for name, (check, kw, kind) in checks.items():
            with self.subTest(mutant=name):
                bad = check('mut_' + name, **kw)
                self.assertIn(kind, {b[0] for b in bad}, (name, bad))

    def test_h_certification_fails_closed(self):
        self.assertEqual(self.problems_cert(), [])
        # With no hook variable set, the hooks build is the plain build.
        for win in (WA6, T14_6):
            a, b = self.run_q(win, 'hooks', **{CUT: '1'}), self.run_q(win, **{CUT: '1'})
            self.assertEqual((a[0], strip(a[1], NOTHING)), (b[0], strip(b[1], NOTHING)))

    def test_h_overflow_switches_the_cut_off(self):
        self.assertEqual(self.problems_ovf(), [])

    def test_h_floating_point_environment(self):
        self.assertEqual(self.problems_fpenv(wins=(WA6, T14_6, T15)), [])

    def test_h_run_time_reasons_are_not_fp_unsupported(self):
        """A refused floating-point environment and a failed comparison count in cpc_cert_fail only,
        an overflow in cpc_ovf only: cpc_fp_unsupported is for the compile-time predicate."""
        for env, name in ((dict(CPC_TEST_FPENV='mxcsr_rc'), 'cpc_cert_fail'),
                          (dict(CPC_TEST_FPENV='x87_pc'), 'cpc_cert_fail'),
                          (dict(CPC_TEST_BUMP='w'), 'cpc_cert_fail'),
                          (dict(CPC_TEST_OVF_DEPTH=OVF_DEPTH), 'cpc_ovf')):
            with self.subTest(env=env):
                err = self.run_q(WA6, 'hooks', **{CUT: '1', **env})[1]
                c = counters(err)
                got = {k for k in ('cpc_cert_fail', 'cpc_ovf', 'cpc_fp_unsupported') if c[k]}
                self.assertEqual(got, {name})
                self.assertNotIn('CPC_FP_UNSUPPORTED', err)

    def test_counters_kept_and_switch_is_research(self):
        err = self.run_q(WA5, **{CUT: '1'})[1]
        cut = {k: v for k, v in counters(err).items() if k.startswith('cpc_')}
        self.assertGreater(cut['cpc_cuts'], 0)
        kept = q_search.parse_research_counters(err)
        self.assertEqual({k: v for k, v in kept.items() if k.startswith('cpc_')}, cut)
        self.assertEqual(q_search.research_counter_fields(err, {CUT: '0'})['research_counters'], kept)
        self.assertNotIn('research_counters', q_search.research_counter_fields(err, {}))
        both = piece_store.sum_counters([kept, kept])
        self.assertEqual(both['cpc_mode'], 1)
        self.assertEqual(both['cpc_cuts'], 2 * kept['cpc_cuts'])
        self.assertTrue(all(piece_store._COUNTER_NAME.fullmatch(k) for k in kept))
        self.assertIn(CUT, q_search.RESEARCH_ENV)
        self.assertEqual(q_search.RESEARCH_DEFAULTS[CUT], '1')
        self.assertIn(CUT, q_search.RESEARCH_STRICT_DEFAULT)
        self.assertIn('cpc_mode', q_search.RESEARCH_MAX_COUNTERS)
        self.assertIn('cpc_mode', piece_store.COUNTER_MAX_KEYS)
        for default_ok in ({}, {CUT: ''}, {CUT: '1'}):
            self.assertEqual(q_search.research_settings(default_ok), '', default_ok)
        import worker
        for default_ok in ({}, {CUT: ''}, {CUT: '1'}):
            self.assertIsNone(worker.check_research_env(False, default_ok), default_ok)
        for bad in ('0', ' 1', '1 ', '01', 'yes', '2'):
            self.assertEqual(q_search.research_settings({CUT: bad}), f'{CUT}={bad}', bad)
            self.assertIsNotNone(worker.check_research_env(False, {CUT: bad}), bad)
            self.assertIn(CUT, worker.check_research_env('', {CUT: bad}))
            self.assertIsNone(worker.check_research_env(True, {CUT: bad}), bad)
        self.assertEqual((cut['cpc_cert_fail'], cut['cpc_ovf']), (0, 0))
        self.assertEqual((cut['cpc_ovf_nodes'], cut['cpc_fp_unsupported']), (0, 0))
        self.assertEqual(q_search.cube_pair_cut_faults(cut), {})
        text = ('cpc_mode=1 cpc_cuts=5 cpc_cert_fail=2 cpc_ovf=1 cpc_ovf_nodes=7 cpc_cuts_3=5 cpc_cuts_=1 '
                'cpc_mode_2=1 xcpc_cuts=2 cpc_kill=3 cpc_cert_fail_3=1 cpc_ovf_nodes_2=1')
        parsed = q_search.parse_research_counters(text)
        self.assertEqual(parsed, {'cpc_mode': 1, 'cpc_cuts': 5, 'cpc_cert_fail': 2, 'cpc_ovf': 1,
                                  'cpc_ovf_nodes': 7, 'cpc_cuts_3': 5})
        # Spec change (spot-check of PR 791, item 7): cpc_ovf_nodes counts as a fault too.
        self.assertEqual(q_search.cube_pair_cut_faults(parsed), {'cpc_cert_fail': 2, 'cpc_ovf': 1,
                                                                 'cpc_ovf_nodes': 7})
        self.assertEqual(q_search.cube_pair_cut_faults({'cpc_ovf_nodes': 1}), {'cpc_ovf_nodes': 1})
        self.assertEqual(q_search.cube_pair_cut_faults({'cpc_ovf': 1}), {'cpc_ovf': 1})
        self.assertEqual(q_search.cube_pair_cut_faults(None), {})
        self.assertEqual(piece_store.sum_counters([{'cpc_cert_fail': 2, 'cpc_ovf': 1}] * 2),
                         {'cpc_cert_fail': 4, 'cpc_ovf': 2})


@unittest.skipUnless(CC, 'needs a C compiler')
class CutUnsupported(unittest.TestCase):
    """Where CPC_FP_OK is 0 (not x86-64, GCC older than 13, clang, or x87 evaluation) the cut must
    stay off: every slice counts cpc_cert_fail, nothing is cut, and the answers and node counts are
    those of the same binary with ENUM_Q_CUBE_PAIR_A=0. On a supported machine this is shown with
    a -mfpmath=387 build where the compiler takes it; on an unsupported one with the plain build."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.flags = {}
        # A flag that switches CPC_FP_OK off, only where the compiler takes it (fp_ok reads the real
        # predicate): -mfpmath=387 makes doubles evaluate in x87. (-mlong-double-64 switches it off
        # too, see test_predicate_sees_the_flags, but it also changes the rest of enum_q's search,
        # so a binary built with it is no fallback to run.)
        if fp_ok(CC, ['-mfpmath=387']) == 0:
            cls.flags['x87'] = ['-mfpmath=387']
        if not CERT_OK:
            cls.flags['plain'] = []
        cls.exe = {}
        for name, fl in cls.flags.items():
            cls.exe[name] = os.path.join(cls.tmp.name, 'enum_q_' + name)
            subprocess.run([CC, '-O2', *fl, '-o', cls.exe[name], SRC, '-lm'], check=True)

    def run_q(self, build, win, **env):
        mode, args = win
        full = {k: v for k, v in os.environ.items() if not k.startswith('ENUM_Q_')}
        full.update(ENUM_Q_MODE=mode, ENUM_Q_TRACE='2', **env)
        p = subprocess.run([self.exe[build], *args.split()], env=full, capture_output=True, text=True,
                           timeout=600)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout, p.stderr

    def test_predicate_sees_the_flags(self):
        if fp_ok(CC, ['-march=x86-64-v3']) is None:
            self.skipTest(f'{CC} does not target x86-64')
        self.assertEqual(fp_ok(CC, ['-O3', '-fno-math-errno', '-march=x86-64-v3']), 1 if CERT_OK else 0)
        for fl in (['-mfpmath=387'], ['-mlong-double-64']):
            if fp_ok(CC, fl) is not None:                # taken by this compiler
                self.assertEqual(fp_ok(CC, fl), 0, fl)

    def test_cut_stays_off(self):
        self.assertTrue(self.exe, 'no fallback build could be made here')
        for build in self.exe:
            for win in (WA6, T15):
                with self.subTest(build=build, win=win):
                    on_out, on_err = self.run_q(build, win)                   # default: switch on
                    off_out, off_err = self.run_q(build, win, **{CUT: '0'})
                    c = counters(on_err)
                    self.assertGreater(c.get('cpc_cert_fail', 0), 0, on_err[-300:])
                    self.assertEqual(c.get('cpc_cuts'), 0)
                    self.assertEqual(c.get('cpc_ovf', 0), 0)
                    self.assertEqual(on_out, off_out)
                    self.assertEqual(strip(FP_NOTE.sub('', on_err)), strip(off_err))

    def test_fp_unsupported_is_counted_and_named_once(self):
        """Every slice the build refuses counts in both counters; the reason is printed once."""
        self.assertTrue(self.exe, 'no fallback build could be made here')
        for build, flags in self.flags.items():
            macros = dict(re.findall(r'^#define (\w+) (.*)$', subprocess.run(
                [CC, '-O2', *flags, '-dM', '-E', SRC], capture_output=True, text=True, check=True).stdout, re.M))
            for win, slices in ((WA6, 1), (SLICES, 5)):
                with self.subTest(build=build, win=win):
                    err = self.run_q(build, win)[1]
                    c = counters(err)
                    self.assertEqual((c['cpc_fp_unsupported'], c['cpc_cert_fail'], c['cpc_cuts'], c['cpc_ovf']),
                                     (slices, slices, 0, 0))
                    notes = FP_NOTE.findall(err)
                    self.assertEqual(len(notes), 1, notes)
                    self.assertTrue(notes[0].startswith(q_search.FP_UNSUPPORTED_PREFIX))
                    self.assertIn(f"VERSION={macros['__VERSION__']}", notes[0])
                    self.assertIn(f" FLT_EVAL_METHOD={macros['__FLT_EVAL_METHOD__']} ", notes[0])
                    for name in ('FLT_RADIX=', 'DBL_MANT_DIG=', 'LDBL_MANT_DIG=', 'X86_64=', 'GNUC=', 'CLANG='):
                        self.assertRegex(notes[0], rf' {name}\d+ ')
                    self.assertEqual(counters(notes[0]), {})            # no counter parser reads the line
                    self.assertEqual(q_search.cube_pair_cut_faults(q_search.parse_research_counters(err)),
                                     {'cpc_cert_fail': slices, 'cpc_fp_unsupported': slices})
            with self.subTest(build=build, switch='0'):
                self.assertNotRegex(self.run_q(build, SLICES, **{CUT: '0'})[1], 'cpc_|CPC_')


if __name__ == '__main__':
    unittest.main()
