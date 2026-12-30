"""The count-only cube-pair probe for A1B0 and A0 (ENUM_Q_CUBE_PAIR_PROBE_A=1):
python3 -m unittest analysis.test_cube_pair_probe_a

The probe counts what a cube-pair cut in the A1B0 and A0 trees would skip
(analysis/cube-pair/astra_a/kernel_a.md section 2) and never prunes. Checked here on small
single-prefix windows at t = 13 (prefixes of archived survivors of A13.1.5, A13.1.6, A13.0.5
and A13.0.6, plus an L = 4 window that dies at depth 2), with ENUM_Q_A1B0_ALIVE off and on:

- enum_q's answer and every other counter are the same with the probe on and off;
- nothing is printed unless the switch is exactly "1" and the cell is in scope;
- each tree prints its own names, and the per-depth counters add up to the totals;
- the nodes it reports as saved are exactly the nodes a real cut saves: a test-only build
  (-DCPA_TEST_CUT=1) prunes where the probe kills, and its per-depth node counts are the
  probe's minus cpa_shadow_<n>; a second test-only build (-DCPA_KILL_BELOW=1e300) kills every
  prefix, so cpa_shadow_<n> must equal every depth's node count, leaves included;
- the masks along the four archived fixture paths are check_a.py's EXPECTED masks;
- every bit the probe clears in two small windows is cleared again in exact rational
  arithmetic (analysis/cube-pair/replay_a.py on enum_q's own trace);
- q_search keeps the new counters and treats the switch as a research switch.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(ROOT, 'muse-resume', 'pipeline')
CUBE = os.path.join(ROOT, 'analysis', 'cube-pair')
sys.path.insert(0, PIPE)
sys.path.insert(0, os.path.join(ROOT, 'cluster'))
sys.path.insert(0, os.path.join(CUBE, 'astra_a'))

import check_a  # noqa: E402
import piece_store  # noqa: E402
import q_search  # noqa: E402

CC = shutil.which('gcc') or shutil.which('cc')
PROBE = 'ENUM_Q_CUBE_PAIR_PROBE_A'
ALIVE = 'ENUM_Q_A1B0_ALIVE'
# (mode, window): t L ceiling_num ceiling_den, then E_1..E_k fixed (lo = hi)
WA5 = ('A1B0', '13 5 43 2 102 102 908 908 4640 4640 15073 15073 32590 32590')         # A13.1.5 survivor prefix
WA6 = ('A1B0', '13 6 42 2 120 120 1046 1046 5233 5233 16662 16662 35412 35412 51298 51298')  # A13.1.6
WA4 = ('A1B0', '13 4 46 2 66 66 473 473 1943 1943')                                   # dies at depth 2
W05 = ('A0', '13 5 41 2 100 100 867 867 4287 4287 13391 13391 27676 27676')           # A13.0.5 survivor prefix
W06 = ('A0', '13 6 40 2 117 117 990 990 4781 4781 14592 14592 29471 29471')           # A13.0.6 survivor prefix
WINDOWS = (WA5, WA6, WA4, W05, W06)
# small windows for the exact replay (about 2,100 and 1,500 trace lines)
REPLAY = (('A1B0', WA5[1] + ' 47790 47790 47625 47625'), ('A0', W05[1] + ' 38579 38579'))
A1B0_BITS, A0_BITS = ('a1f0', 'a1f1', 'b0f0', 'b0f1'), ('a0f0', 'a0f1')
TOKEN = re.compile(r'(?<!\S)([a-z][a-z0-9_]*)=(\d+)(?!\S)')


def counters(stderr):
    return {k: int(v) for k, v in TOKEN.findall(stderr)}


def per_depth_nodes(stderr):
    line = [ln for ln in stderr.splitlines() if 'nodes_total=' in ln][-1]
    return [int(x) for x in line.split(' nodes:')[1].split(' npre=')[0].split()]


def without_probe(stderr):
    """The summary line as it is with the probe off: no cpa_* names, no elapsed time."""
    return re.sub(r' elapsed=\d+ ', ' ', re.sub(r' cpa_[a-z0-9_]+=\d+', '', stderr))


TEST = '-DENUM_Q_TEST_BUILD'      # enum_q.c refuses its test macros without it


@unittest.skipUnless(CC, 'needs a C compiler')
class ProbeA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.exe, builds = {}, []
        for name, flags in (('plain', []), ('cut', [TEST, '-DCPA_TEST_CUT=1']), ('all', [TEST, '-DCPA_KILL_BELOW=1e300'])):
            cls.exe[name] = os.path.join(cls.tmp.name, 'enum_q_' + name)
            builds.append(subprocess.Popen([CC, '-O2', *flags, '-o', cls.exe[name],
                                            os.path.join(PIPE, 'enum_q.c'), '-lm']))
        assert all(b.wait() == 0 for b in builds), 'enum_q did not build'
        cls.cache = {}

    def run_q(self, win, build='plain', **env):
        mode, args = win
        key = (mode, args, build, tuple(sorted(env.items())))
        if key not in self.cache:
            full = {k: v for k, v in os.environ.items() if not k.startswith('ENUM_Q_')}
            full.update(ENUM_Q_MODE=mode, ENUM_Q_TRACE='2', ENUM_Q_CUBE_PAIR_A='0')
            full.update(env)
            p = subprocess.run([self.exe[build], *args.split()], env=full, capture_output=True, text=True,
                               timeout=600)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.cache[key] = (p.stdout, p.stderr)
        return self.cache[key]

    def test_answer_and_other_counters_unchanged(self):
        for win in WINDOWS:
            for alive in ('', '1'):
                with self.subTest(win=win, alive=alive):
                    off_out, off_err = self.run_q(win, **{ALIVE: alive})
                    on_out, on_err = self.run_q(win, **{PROBE: '1', ALIVE: alive})
                    self.assertEqual(on_out, off_out)
                    self.assertNotIn('cpa_', off_err)
                    self.assertIn(' cpa_mode=1 ', on_err)
                    self.assertEqual(without_probe(on_err), without_probe(off_err))

    def test_prints_nothing_when_off_or_out_of_scope(self):
        b1 = ('B1', '13 7 43 2 140 140 1204 1204 5840 5842')
        cases = [(WA6, {}), (WA6, {PROBE: '0'}), (WA6, {PROBE: '2'}), (WA6, {PROBE: ' 1'}),
                 (WA6, {PROBE: '1 '}), (WA6, {PROBE: '01'}), (W05, {PROBE: 'yes'}),
                 (b1, {PROBE: '1'}),                                                    # other mode
                 (('B0', '13 4 46 2 69 69 513 513 2158 2158'), {PROBE: '1'}),           # other mode
                 (('A1B0', '12 5 39 2 74 74 465 465 1638 1638'), {PROBE: '1'}),         # t < 13
                 (('A0', '5 3 20 1'), {PROBE: '1'}),                                    # t < 13
                 (('A0', '13 6 40 2 94 94 636 636 2438 2438'),                          # factored (S-mode)
                  {PROBE: '1', 'ENUM_Q_F': '3', 'ENUM_Q_S': '3'}),
                 (W05, {PROBE: '1', 'ENUM_Q_TRACE': '1'})]                              # trace -1
        for win, env in cases:
            with self.subTest(win=win, env=env):
                plain_env = {k: v for k, v in env.items() if k != PROBE}
                out, err = self.run_q(win, **env)
                plain_out, plain_err = self.run_q(win, **plain_env)
                self.assertNotIn('cpa_', err)
                self.assertEqual((out, without_probe(err)), (plain_out, without_probe(plain_err)))
                self.assertGreater(counters(err)['nodes_total'], 0)
        # The B1 probe and the new one do not touch each other.
        on_out, on_err = self.run_q(b1, ENUM_Q_CUBE_PAIR_PROBE='1', **{PROBE: '1'})
        b1_out, b1_err = self.run_q(b1, ENUM_Q_CUBE_PAIR_PROBE='1')
        self.assertIn(' cp_probe_mode=1 ', b1_err)
        self.assertEqual((on_out, without_probe(on_err)), (b1_out, without_probe(b1_err)))
        self.assertNotIn('cp_probe_', self.run_q(WA6, ENUM_Q_CUBE_PAIR_PROBE='1', **{PROBE: '1'})[1])

    def test_names_per_tree_and_depths_add_up(self):
        for win in WINDOWS:
            for alive in ('', '1'):
                with self.subTest(win=win, alive=alive):
                    c = counters(self.run_q(win, **{PROBE: '1', ALIVE: alive})[1])
                    a1b0 = win[0] == 'A1B0'
                    bits, other = (A1B0_BITS, A0_BITS) if a1b0 else (A0_BITS, A1B0_BITS)
                    totals = ['cpa_hits_' + b for b in bits] + ['cpa_kill', 'cpa_shadow']
                    totals += ['cpa_dead_a1', 'cpa_dead_b0'] if a1b0 else []
                    names = {k for k in c if k.startswith('cpa_')}
                    for name in totals:
                        self.assertIn(name, c)
                        parts = {k: v for k, v in c.items() if re.fullmatch(name + r'_\d+', k)}
                        self.assertEqual(sum(parts.values()), c[name], name)
                        self.assertTrue(all(v > 0 for v in parts.values()), name)
                        last = 13 if name == 'cpa_shadow' else 12               # tests run at depths 1..t-1
                        self.assertTrue(all(1 <= int(k.rsplit('_', 1)[1]) <= last for k in parts), name)
                        names -= set(parts) | {name}
                    self.assertEqual(names, {'cpa_mode'})
                    self.assertEqual(c['cpa_mode'], 1)
                    for b in other + (() if a1b0 else ('dead_a1', 'dead_b0')):
                        self.assertFalse(any(k.startswith('cpa_hits_' + b) or k.startswith('cpa_' + b) for k in c))
                    self.assertLessEqual(c['cpa_shadow'], c['nodes_total'])
                    self.assertGreater(c['cpa_kill'], 0)
                    for n in range(1, 13):        # a kill clears at least one bit at that prefix
                        self.assertLessEqual(c.get(f'cpa_kill_{n}', 0),
                                             sum(c.get(f'cpa_hits_{b}_{n}', 0) for b in bits))
        both = counters(self.run_q(WA5, **{PROBE: '1'})[1])
        self.assertGreater(both['cpa_dead_a1'], 1000)
        self.assertGreater(both['cpa_dead_b0'], 100)

    def test_shadow_is_what_a_cut_saves(self):
        for win in WINDOWS:
            for alive in ('', '1'):
                with self.subTest(win=win, alive=alive):
                    p_out, p_err = self.run_q(win, **{PROBE: '1', ALIVE: alive})
                    c_out, c_err = self.run_q(win, 'cut', **{PROBE: '1', ALIVE: alive})
                    p, c = counters(p_err), counters(c_err)
                    shadow = [p.get(f'cpa_shadow_{k}', 0) for k in range(1, 14)]
                    self.assertEqual(per_depth_nodes(c_err),
                                     [a - b for a, b in zip(per_depth_nodes(p_err), shadow)])
                    self.assertEqual(p['nodes_total'] - p['cpa_shadow'], c['nodes_total'])
                    self.assertEqual(c['cpa_shadow'], 0)
                    self.assertGreater(p['cpa_shadow'], 0)
                    # The cut skips only nodes below a killed prefix, so it sees the same kills.
                    self.assertEqual({k: v for k, v in p.items() if k.startswith('cpa_') and 'shadow' not in k},
                                     {k: v for k, v in c.items() if k.startswith('cpa_') and 'shadow' not in k})
                    lost = set(p_out.splitlines()) - set(c_out.splitlines())
                    self.assertEqual(len(lost), shadow[-1])
                    self.assertTrue(set(c_out.splitlines()) <= set(p_out.splitlines()))

    def test_shadow_counts_every_node_when_all_is_killed(self):
        for win in (WA5, W05):
            for alive in ('', '1'):
                with self.subTest(win=win, alive=alive):
                    out, err = self.run_q(win, 'all', **{PROBE: '1', ALIVE: alive})
                    c = counters(err)
                    self.assertEqual([c.get(f'cpa_shadow_{k}', 0) for k in range(1, 14)], per_depth_nodes(err))
                    self.assertEqual(c['cpa_shadow_13'], len(out.splitlines()))
                    self.assertGreaterEqual(c['cpa_shadow_13'], 1)    # the leaf path is counted too
                    self.assertEqual(c['cpa_kill'], c['cpa_kill_1'])
                    self.assertEqual(out, self.run_q(win, **{ALIVE: alive})[0])

    def test_fixture_masks_match_check_a(self):
        for name, (q, _) in check_a.FIXTURES.items():
            with self.subTest(name=name):
                t, delta, L = map(int, name[1:].split('.'))
                E = [abs(x) for x in q[1:]]
                self.assertEqual([(-1) ** i * e for i, e in enumerate(E, 1)], q[1:])
                ceil = 4 * t + 2 * delta - 6 - L                      # q_search.ceiling, times 2
                args = ' '.join([str(t), str(L), str(ceil), '2'] + [f'{e} {e}' for e in E])
                trace = os.path.join(self.tmp.name, name + '.trace')
                out, err = self.run_q(('A1B0' if delta else 'A0', args),
                                      **{PROBE: '1', 'ENUM_Q_CUBE_PAIR_PROBE_A_TRACE': trace})
                with open(trace) as fh:
                    rows = [ln.split() for ln in fh]
                self.assertEqual([int(r[4]) for r in rows], list(range(1, t)))
                shift = 0 if delta else 4                           # the A0 bits sit at 4 and 5
                self.assertEqual([int(r[6]) >> shift for r in rows], check_a.EXPECTED[name])
                self.assertEqual(counters(err)['solutions'], 1)

    def test_kills_confirmed_exactly(self):
        for win in REPLAY:
            for alive in ('', '1'):
                with self.subTest(win=win, alive=alive):
                    trace = os.path.join(self.tmp.name, f'replay_{win[0]}_{alive}.trace')
                    err = self.run_q(win, **{PROBE: '1', ALIVE: alive, 'ENUM_Q_CUBE_PAIR_PROBE_A_TRACE': trace})[1]
                    p = subprocess.run([sys.executable, os.path.join(CUBE, 'replay_a.py'), trace],
                                       capture_output=True, text=True, timeout=600)
                    self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                    st = json.loads(p.stdout)
                    self.assertGreater(st['bit_kills'], 100)
                    self.assertGreater(st['prefix_kills'], 10)
                    for k in ('unconfirmed_kills', 'wrong_masks', 'missed_kills', 'undecided',
                              'pick_sign_disagree', 'full_check_fail', 'bad'):
                        self.assertEqual(st[k], 0, k)
                    self.assertGreater(st['full_checks'], 20)
                    # The summary's counters are the trace's masks counted again (zeros printed only as totals).
                    c = {k: v for k, v in counters(err).items()
                         if k.startswith('cpa_') and 'shadow' not in k and k != 'cpa_mode' and v}
                    self.assertEqual(c, st['counts'])

    def test_counters_are_kept_and_the_switch_is_a_research_switch(self):
        for win in (WA5, W05):
            err = self.run_q(win, **{PROBE: '1'})[1]
            probe = {k: v for k, v in counters(err).items() if k.startswith('cpa_')}
            kept = q_search.parse_research_counters(err)
            self.assertEqual({k: v for k, v in kept.items() if k.startswith('cpa_')}, probe)
            self.assertEqual(q_search.research_counter_fields(err, {PROBE: '1'})['research_counters'], kept)
            self.assertNotIn('research_counters', q_search.research_counter_fields(err, {}))
            both = piece_store.sum_counters([kept, kept])
            self.assertEqual(both['cpa_mode'], 1)
            self.assertEqual(both['cpa_shadow'], 2 * kept['cpa_shadow'])
            self.assertTrue(all(piece_store._COUNTER_NAME.fullmatch(k) for k in kept))
        self.assertIn(PROBE, q_search.RESEARCH_ENV)
        self.assertIn('cpa_mode', q_search.RESEARCH_MAX_COUNTERS)
        self.assertIn('cpa_mode', piece_store.COUNTER_MAX_KEYS)
        self.assertEqual(q_search.research_settings({PROBE: '1'}), PROBE + '=1')
        for off in ({}, {PROBE: ''}, {PROBE: '0'}, {PROBE: ' 1'}, {PROBE: '1 '}, {PROBE: '2'}):
            self.assertEqual(q_search.research_settings(off), '', off)
        sys.path.insert(0, PIPE)
        import worker
        self.assertIsNotNone(worker.check_research_env(False, {PROBE: '1'}))
        self.assertIsNone(worker.check_research_env(True, {PROBE: '1'}))
        self.assertIsNone(worker.check_research_env(False, {PROBE: '0'}))

    def test_names_the_parser_refuses(self):
        text = ('cpa_hits_a2f0=1 cpa_hits_a1f2=2 cpa_mode_3=3 cpa_kill_=4 xcpa_kill=5 cpa_dead_a0=6 '
                'cpa_hits_b0f1_12=7 cpa_shadow_13=8 cpa_dead_b0_4=9')
        self.assertEqual(q_search.parse_research_counters(text),
                         {'cpa_hits_b0f1_12': 7, 'cpa_shadow_13': 8, 'cpa_dead_b0_4': 9})


if __name__ == '__main__':
    unittest.main()
