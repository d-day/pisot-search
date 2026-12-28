"""The count-only cube-pair probe (ENUM_Q_CUBE_PAIR_PROBE=1): python3 -m unittest analysis.test_cube_pair_probe

The probe counts what wider cube-pair tests would cut and never prunes. Checked here, on two
small B1 windows at t = 13 (L = 4 and 7, where the cut itself runs, and L = 8, where it does not):

- enum_q's answer and every other counter are the same with the probe on and off;
- nothing is printed unless the switch is 1 and the cell is in scope;
- tier 0 repeats the shipped cut: the same hits, and the nodes it reports as saved are exactly
  the nodes the cut saves when it prunes;
- the tiers are nested and the per-depth counters add up;
- q_search keeps the new counters and treats the switch as a research switch.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(ROOT, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
sys.path.insert(0, os.path.join(ROOT, 'cluster'))

import piece_store  # noqa: E402
import q_search  # noqa: E402

CC = shutil.which('gcc') or shutil.which('cc')
PROBE = 'ENUM_Q_CUBE_PAIR_PROBE'
W7 = '13 7 43 2 140 140 1204 1204 5840 5842'      # the cut runs here (L = 4..7)
W8 = '13 8 42 2 158 158 1342 1342 6443 6443'      # the cut does not run here
W4 = '13 4 46 2 87 87 821 821 4417 4417'          # L = 4, emits 2 polynomials (a B13.1.4 survivor prefix)
TOKEN = re.compile(r'(?<!\S)([a-z][a-z0-9_]*)=(\d+)(?!\S)')


def counters(stderr):
    return {k: int(v) for k, v in TOKEN.findall(stderr)}


def without_probe(stderr):
    """The summary line as it is with the probe off: no cp_probe_* names, no elapsed time."""
    return re.sub(r' elapsed=\d+ ', ' ', re.sub(r' cp_probe_[a-z0-9_]+=\d+', '', stderr))


@unittest.skipUnless(CC, 'needs a C compiler')
class Probe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.exe = os.path.join(cls.tmp.name, 'enum_q')
        subprocess.run([CC, '-O2', '-o', cls.exe, os.path.join(PIPE, 'enum_q.c'), '-lm'], check=True)
        cls.cache = {}

    def run_q(self, args, mode='B1', **env):
        key = (args, mode, tuple(sorted(env.items())))
        if key not in self.cache:
            full = {k: v for k, v in os.environ.items() if not k.startswith('ENUM_Q_')}
            full.update(env, ENUM_Q_MODE=mode, ENUM_Q_TRACE='2')
            p = subprocess.run([self.exe, *args.split()], env=full, capture_output=True, text=True, timeout=300)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.cache[key] = (p.stdout, p.stderr)
        return self.cache[key]

    def test_answer_and_other_counters_unchanged(self):
        for args in (W4, W7, W8):
            off_out, off_err = self.run_q(args)
            on_out, on_err = self.run_q(args, **{PROBE: '1'})
            self.assertEqual(on_out, off_out, args)
            self.assertNotIn('cp_probe_', off_err)
            self.assertIn(' cp_probe_mode=1 ', on_err)
            self.assertEqual(without_probe(on_err), without_probe(off_err), args)

    def test_prints_nothing_when_off_or_out_of_scope(self):
        # Each out-of-scope window enters thousands of nodes, so the gate is really exercised.
        for args, mode, env in ((W7, 'B1', {}), (W7, 'B1', {PROBE: '0'}), (W7, 'B1', {PROBE: '2'}),
                                ('13 4 46 2 66 66 473 473 1943 1943', 'A1B0', {PROBE: '1'}),   # other mode
                                ('13 4 46 2 69 69 513 513 2158 2158', 'B0', {PROBE: '1'}),     # other mode
                                ('13 3 47 2 56 56 450 450 2048 2048', 'B1', {PROBE: '1'}),     # L < 4
                                ('12 7 39 2 110 110 751 751 2936 2936', 'B1', {PROBE: '1'}),   # t < 13
                                ('5 3 20 1', 'B1', {PROBE: '1'})):
            out, err = self.run_q(args, mode, **env)
            plain_out, plain_err = self.run_q(args, mode)
            self.assertNotIn('cp_probe_', err, (args, mode, env))
            self.assertEqual((out, without_probe(err)), (plain_out, without_probe(plain_err)), (args, mode, env))

    def test_tier_0_repeats_the_cut(self):
        for args in (W4, W7):
            with self.subTest(args=args):
                self.check_tier_0(args)

    def check_tier_0(self, args):
        p_out, p_err = self.run_q(args, **{PROBE: '1'})                                    # the cut prunes
        c_out, c_err = self.run_q(args, **{PROBE: '1', 'ENUM_Q_CUBE_PAIR': '1'})           # the cut only counts
        pruning, counting = counters(p_err), counters(c_err)
        absent = counters(self.run_q(args, **{PROBE: '1', 'ENUM_Q_CUBE_PAIR': '0'})[1])    # no cut
        # Polynomials the cut drops are leaves under a prefix tier 0 killed (none in these windows).
        lost = len(c_out.splitlines()) - len(p_out.splitlines())
        self.assertEqual(lost, counting.get('cp_probe_shadow0_13', 0))
        self.assertGreater(pruning['cube_pair_cuts'], 1000)
        for c in (pruning, counting):
            self.assertEqual(c['cp_probe_hits0'], c['cube_pair_cuts'])
        self.assertEqual(pruning['cp_probe_shadow0'], 0)
        # The nodes tier 0 reports as saved are the nodes the cut saves when it prunes ...
        for c in (counting, absent):
            self.assertEqual(c['nodes_total'] - c['cp_probe_shadow0'], pruning['nodes_total'])
        # ... and the wider tiers predict the same tree whether or not tier 0 already pruned.
        for tier in '12':
            want = pruning['nodes_total'] - pruning['cp_probe_shadow' + tier]
            self.assertLess(want, pruning['nodes_total'])
            for c in (counting, absent):
                self.assertEqual(c['nodes_total'] - c['cp_probe_shadow' + tier], want)

    def test_tiers_are_nested_and_depths_add_up(self):
        for args in (W4, W7, W8):
            c = counters(self.run_q(args, **{PROBE: '1', 'ENUM_Q_CUBE_PAIR': '1'})[1])
            self.assertEqual(c['cp_probe_m2'], 52)          # the bank member nearest M = 4t at t = 13
            self.assertLessEqual(c['cp_probe_shadow0'], c['cp_probe_shadow1'])
            self.assertLessEqual(c['cp_probe_shadow1'], c['cp_probe_shadow2'])
            self.assertLessEqual(c['cp_probe_shadow2'], c['nodes_total'])
            for kind in ('hits', 'shadow'):
                for tier in '012':
                    name = f'cp_probe_{kind}{tier}'
                    parts = [v for k, v in c.items() if re.fullmatch(name + r'_\d+', k)]
                    self.assertEqual(sum(parts), c[name], name)
                    self.assertTrue(all(v > 0 for v in parts), name)
        at_8 = counters(self.run_q(W8, **{PROBE: '1'})[1])
        self.assertNotIn('cube_pair_cuts', at_8)            # the cut itself stays inside L = 4..7
        self.assertGreater(at_8['cp_probe_hits0'], 1000)
        self.assertGreater(at_8['cp_probe_shadow0'], 1000)

    def test_counters_are_kept_and_the_switch_is_a_research_switch(self):
        err = self.run_q(W8, **{PROBE: '1'})[1]
        probe = {k: v for k, v in counters(err).items() if k.startswith('cp_probe_')}
        kept = q_search.parse_research_counters(err)
        self.assertEqual({k: v for k, v in kept.items() if k.startswith('cp_probe_')}, probe)
        self.assertIn(PROBE, q_search.RESEARCH_ENV)
        self.assertEqual(q_search.research_settings({PROBE: '1'}), PROBE + '=1')
        for off in ({}, {PROBE: ''}, {PROBE: '0'}):
            self.assertEqual(q_search.research_settings(off), '')
        self.assertEqual(q_search.research_counter_fields(err, {PROBE: '1'})['research_counters'], kept)
        self.assertNotIn('research_counters', q_search.research_counter_fields(err, {}))
        both = piece_store.sum_counters([kept, kept])
        self.assertEqual((both['cp_probe_mode'], both['cp_probe_m2']), (1, 52))
        self.assertEqual(both['cp_probe_shadow0'], 2 * kept['cp_probe_shadow0'])
        self.assertTrue(all(piece_store._COUNTER_NAME.fullmatch(k) for k in kept))

    def test_names_the_parser_refuses(self):
        text = 'cp_probe_hits3=1 cp_probe_shadow0_=2 cp_probe_x=3 xcp_probe_mode=1 cp_probe_hits2_12=6'
        self.assertEqual(q_search.parse_research_counters(text), {'cp_probe_hits2_12': 6})


if __name__ == '__main__':
    unittest.main()
