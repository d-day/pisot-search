"""MODE_A1B0 alive-mask pruning (default on in ENUM_Q_VERSION=3; ENUM_Q_A1B0_ALIVE=0 rolls back):
python3 -m unittest analysis.test_a1b0_alive

Checks the default-on MODE_A1B0 alive-mask pruning in enum_q.c:
- on by default in MODE_A1B0, rolled back only on exact raw '0', and inert outside MODE_A1B0
  (including smode and non-'0' values like '2', ' 0 ');
- never drops any valid A1 or B0 Stage-2 AM-GM survivor across full trace -2 / trace -1
  cells AND real t=11..13 A1 and B0 survivor windows (including L=7 with astra_on=1),
  preserving exact search ordering with no duplicate lines;
- handles ENUM_Q_TP_MIN_W=2 (wide-to-narrow sibling transitions without stale lat_ready_) and ENUM_Q_VB=0;
- narrows subtrees when A1 or B0 dies (a1b0_drop_a1 > 0, a1b0_drop_b0 > 0,
  a1b0_nodes_b0 > 0, a1b0_par_b0_cuts > 0) and partitions nodes_total exactly;
- RESUME_CURSOR (deterministic + forced live SIGUSR2) produces exact ordered Q lines and
  consistent combined node counts;
- C, q_search, worker.check_research_env, and piece_store agree on every raw value.
"""
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(ROOT, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
sys.path.insert(0, os.path.join(ROOT, 'cluster'))

import piece_store  # noqa: E402
import q_search  # noqa: E402
import worker  # noqa: E402

CC = shutil.which('gcc') or shutil.which('cc')
SWITCH = 'ENUM_Q_A1B0_ALIVE'
TOKEN = re.compile(r'(?<!\S)([a-z][a-z0-9_]*)=(\d+)(?!\S)')


def counters(stderr):
    return {k: int(v) for k, v in TOKEN.findall(stderr)}


def strip_elapsed(stderr):
    return re.sub(r' elapsed=\d+ ', ' ', stderr)


def is_subsequence(sub, full):
    it = iter(full)
    return all(x in it for x in sub)


def ceil_args(t, L, trace_k=2, prefix=''):
    c = q_search.ceiling('A', t, 1, L, trace_k=trace_k)
    base = f'{t} {L} {c.numerator} {c.denominator}'
    return f'{base} {prefix}' if prefix else base


def stage2_survivors(case, t, delta, L, lines, trace_k=2, stop_after_one=False):
    d = q_search.degree_d(case, t, delta)
    out = set()
    for ln in lines:
        qc = [int(x) for x in ln.split()]
        if case == 'B' and delta == 0:
            q0 = qc[-1]
            q4 = sum(c * (4 ** (t - i)) for i, c in enumerate(qc))
            if (q0 & 1) or (q4 & 1):
                continue
        A = q_search.reconstruct_A(qc, delta)
        _, _, ok = q_search.amgm_filter(case, A, d, L, trace_k=trace_k)
        if ok:
            out.add(tuple(qc))
            if stop_after_one:
                return out
    return out


def assert_same_stage2(test, case, t, delta, L, got_lines, ref_lines, trace_k=2):
    """Exact Stage-2 AM-GM parity: F(got) == F(ref) iff F(got - ref) == F(ref - got) == empty."""
    only_got = got_lines - ref_lines
    only_ref = ref_lines - got_lines
    if only_got:
        test.assertEqual(stage2_survivors(case, t, delta, L, only_got, trace_k=trace_k), set())
    if only_ref:
        test.assertEqual(stage2_survivors(case, t, delta, L, only_ref, trace_k=trace_k), set())


@unittest.skipUnless(CC, 'needs a C compiler')
class A1B0AliveMask(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.exe = os.path.join(cls.tmp.name, 'enum_q')
        p = subprocess.run(
            [CC, '-O3', '-fno-math-errno', '-Wall', '-Wextra', '-o', cls.exe, os.path.join(PIPE, 'enum_q.c'), '-lm'],
            capture_output=True, text=True,
        )
        if p.returncode != 0:
            raise AssertionError(f'compile failed:\n{p.stderr}')
        if p.stderr.strip():
            raise AssertionError(f'compiler warnings:\n{p.stderr}')
        cls.cache = {}

    def run_q(self, args, mode='A1B0', trace_k=2, **env):
        key = (args, mode, trace_k, tuple(sorted(env.items())))
        if key not in self.cache:
            full = {k: v for k, v in os.environ.items() if not k.startswith('ENUM_Q_')}
            full.update(env, ENUM_Q_MODE=mode, ENUM_Q_TRACE=str(trace_k))
            p = subprocess.run([self.exe, *args.split()], env=full, capture_output=True, text=True, timeout=300)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.cache[key] = (p.stdout, p.stderr)
        return self.cache[key]

    def test_on_by_default_and_inert_on_other_modes(self):
        a1b0_args = ceil_args(8, 3)
        base_out, base_err = self.run_q(a1b0_args, 'A1B0')
        self.assertIn('a1b0_alive_mode=1', base_err)
        for val in ('1', '', '2', ' 0 '):
            out, err = self.run_q(a1b0_args, 'A1B0', **{SWITCH: val})
            self.assertEqual(out, base_out, repr(val))
            self.assertEqual(strip_elapsed(err), strip_elapsed(base_err), repr(val))
            self.assertIn('a1b0_alive_mode=1', err, repr(val))

        off_out, off_err = self.run_q(a1b0_args, 'A1B0', **{SWITCH: '0'})
        self.assertNotIn('a1b0_', off_err)

        for mode, args, extra in (
            ('RAW', ceil_args(6, 2), {}),
            ('A0', '7 3 23 2', {}),
            ('A1', ceil_args(8, 3), {}),
            ('B0', ceil_args(8, 3), {}),
            ('B1', '8 3 27 2', {}),
            ('A1', ceil_args(7, 3), {'ENUM_Q_F': '3'}),
            ('B0', ceil_args(7, 3), {'ENUM_Q_F': '3'}),
        ):
            r_out, r_err = self.run_q(args, mode, **{**extra, SWITCH: '0'})
            d_out, d_err = self.run_q(args, mode, **extra)
            self.assertEqual(d_out, r_out, (mode, extra))
            self.assertEqual(strip_elapsed(d_err), strip_elapsed(r_err), (mode, extra))
            self.assertNotIn('a1b0_', d_err, (mode, extra))

    def test_trace2_full_cells_and_real_t11_t13_survivor_windows(self):
        cases = [
            (7, 2, '', False, False),
            (7, 3, '', False, False),
            (7, 4, '', False, False),
            (8, 3, '', False, False),
            (8, 4, '', False, False),
            (8, 7, '', False, False),                                     # L=7 (astra_on=1)
            (11, 3, '53 53 397 397 1649 1649', True, False),              # A11.1.3 survivor
            (11, 4, '70 70 520 520 2145 2145', False, True),              # B11.0.4 (19 survivors)
            (11, 5, '85 85 613 613 2454 2454', False, True),              # B11.0.5 (13 survivors, par_B0 cuts)
            (11, 6, '98 98 679 679 2614 2614 6154 6154', False, True),    # B11.0.6 survivor
            (12, 4, '75 75 605 605 2757 2757 7843 7843', True, False),    # A12.1.4 survivor
            (12, 7, '125 125 960 960 4162 4162 11251 11251', False, True),# B12.0.7 survivor (astra_on=1)
            (13, 3, '65 65 614 614 3325 3325 11425 11425', True, False),  # A13.1.3 survivor
            (13, 3, '65 65 615 615 3341 3341 11533 11533', False, True),  # B13.0.3 survivor
        ]
        saw_drop_a1 = 0
        saw_drop_b0 = 0
        saw_b0_nodes = 0
        saw_par_cuts = 0
        for t, L, prefix, want_a1, want_b0 in cases:
            args = ceil_args(t, L, trace_k=2, prefix=prefix)
            with self.subTest(t=t, L=L, prefix=prefix):
                off_out, off_err = self.run_q(args, 'A1B0', **{SWITCH: '0'})
                on_out, on_err = self.run_q(args, 'A1B0', **{SWITCH: '1'})
                a1_out, _ = self.run_q(args, 'A1')
                b0_out, _ = self.run_q(args, 'B0')

                off_list = off_out.splitlines()
                on_list = on_out.splitlines()
                off_lines = set(off_list)
                on_lines = set(on_list)
                self.assertEqual(len(on_list), len(on_lines), 'duplicate Q emitted')
                self.assertTrue(is_subsequence(on_list, off_list), f'order/extra Q in t={t} L={L} {prefix}')

                assert_same_stage2(self, 'A', t, 1, L, on_lines, set(a1_out.splitlines()))
                assert_same_stage2(self, 'A', t, 1, L, on_lines, off_lines)
                assert_same_stage2(self, 'B', t, 0, L, on_lines, set(b0_out.splitlines()))
                assert_same_stage2(self, 'B', t, 0, L, on_lines, off_lines)
                if want_a1:
                    self.assertTrue(stage2_survivors('A', t, 1, L, on_lines, stop_after_one=True))
                if want_b0:
                    self.assertTrue(stage2_survivors('B', t, 0, L, on_lines, stop_after_one=True))

                c_on = counters(on_err)
                c_off = counters(off_err)
                self.assertEqual(c_on['a1b0_alive_mode'], 1)
                self.assertEqual(
                    c_on['a1b0_nodes_both'] + c_on['a1b0_nodes_a1'] + c_on['a1b0_nodes_b0'],
                    c_on['nodes_total'],
                )
                self.assertLessEqual(c_on['nodes_total'], c_off['nodes_total'])
                saw_drop_a1 += c_on['a1b0_drop_a1']
                saw_drop_b0 += c_on['a1b0_drop_b0']
                saw_b0_nodes += c_on['a1b0_nodes_b0']
                saw_par_cuts += c_on['a1b0_par_b0_cuts']

        self.assertGreater(saw_drop_a1, 0)
        self.assertGreater(saw_drop_b0, 0)
        self.assertGreater(saw_b0_nodes, 0)
        self.assertGreater(saw_par_cuts, 0)

    def test_stale_lat_ready_under_tp_min_w_2_and_vb_off(self):
        # Regression for stale lat_ready_[n] across wide-to-narrow sibling transitions when
        # ENUM_Q_TP_MIN_W >= 2, plus ENUM_Q_VB=0 fallback coverage.
        for t, L, prefix in (
            (11, 4, '70 70 520 520 2145 2145'),
            (11, 5, '85 85 613 613 2454 2454'),
        ):
            args = ceil_args(t, L, trace_k=2, prefix=prefix)
            ref_out, _ = self.run_q(args, 'A1B0', **{SWITCH: '1'})
            w2_out, w2_err = self.run_q(args, 'A1B0', **{SWITCH: '1', 'ENUM_Q_TP_MIN_W': '2'})
            ref_lines = set(ref_out.splitlines())
            w2_list = w2_out.splitlines()
            w2_lines = set(w2_list)
            self.assertEqual(len(w2_list), len(w2_lines))
            self.assertTrue(ref_lines <= w2_lines, f'ENUM_Q_TP_MIN_W=2 dropped Q on t={t} L={L}')
            assert_same_stage2(self, 'A', t, 1, L, w2_lines, ref_lines)
            assert_same_stage2(self, 'B', t, 0, L, w2_lines, ref_lines)
            c = counters(w2_err)
            self.assertEqual(
                c['a1b0_nodes_both'] + c['a1b0_nodes_a1'] + c['a1b0_nodes_b0'],
                c['nodes_total'],
            )
            # Cold resume at a mid-list prefix under ENUM_Q_TP_MIN_W=2 matches uninterrupted suffix.
            qc = [int(x) for x in w2_list[len(w2_list) // 2].split()]
            target_prefix = [abs(x) for x in qc[1:6]]
            cursor = ','.join(str(x) for x in target_prefix)
            res_out, _ = self.run_q(
                args, 'A1B0', **{SWITCH: '1', 'ENUM_Q_TP_MIN_W': '2', 'ENUM_Q_RESUME': cursor}
            )
            expected = [ln for ln in w2_list if [abs(int(x)) for x in ln.split()[1:6]] >= target_prefix]
            self.assertEqual(res_out.splitlines(), expected)

        # Moment bounds disabled (ENUM_Q_VB=0): still preserves all survivors and accounts for all nodes.
        vb_args = ceil_args(7, 3, trace_k=2)
        vb_off, _ = self.run_q(vb_args, 'A1B0', ENUM_Q_VB='0')
        vb_on, vb_err = self.run_q(vb_args, 'A1B0', **{SWITCH: '1', 'ENUM_Q_VB': '0'})
        self.assertTrue(is_subsequence(vb_on.splitlines(), vb_off.splitlines()))
        assert_same_stage2(self, 'A', 7, 1, 3, set(vb_on.splitlines()), set(vb_off.splitlines()))
        assert_same_stage2(self, 'B', 7, 0, 3, set(vb_on.splitlines()), set(vb_off.splitlines()))
        cv = counters(vb_err)
        self.assertEqual(cv['a1b0_nodes_both'] + cv['a1b0_nodes_a1'] + cv['a1b0_nodes_b0'], cv['nodes_total'])

    def test_trace1_parity(self):
        saw_witness = 0
        for t, L in ((5, 2), (6, 2), (6, 3), (7, 2), (7, 3)):
            args = ceil_args(t, L, trace_k=1)
            with self.subTest(t=t, L=L):
                off_out, _ = self.run_q(args, 'A1B0', trace_k=1, **{SWITCH: '0'})
                on_out, on_err = self.run_q(args, 'A1B0', trace_k=1, **{SWITCH: '1'})
                a1_out, _ = self.run_q(args, 'A1', trace_k=1)
                b0_out, _ = self.run_q(args, 'B0', trace_k=1)

                on_list = on_out.splitlines()
                off_list = off_out.splitlines()
                on_lines = set(on_list)
                self.assertEqual(len(on_list), len(on_lines))
                self.assertTrue(is_subsequence(on_list, off_list))
                assert_same_stage2(self, 'A', t, 1, L, on_lines, set(a1_out.splitlines()), trace_k=1)
                assert_same_stage2(self, 'B', t, 0, L, on_lines, set(b0_out.splitlines()), trace_k=1)
                if not saw_witness and (
                    stage2_survivors('A', t, 1, L, on_lines, trace_k=1, stop_after_one=True)
                    or stage2_survivors('B', t, 0, L, on_lines, trace_k=1, stop_after_one=True)
                ):
                    saw_witness += 1
                c = counters(on_err)
                self.assertEqual(
                    c['a1b0_nodes_both'] + c['a1b0_nodes_a1'] + c['a1b0_nodes_b0'],
                    c['nodes_total'],
                )
        self.assertGreater(saw_witness, 0, 'expected at least one nonempty trace_k=1 survivor witness')

    def test_resume_cursor_exact_equivalence(self):
        # Single (E1, E2, E3) bucket of B11.0.4 emits >= 19 real Q lines quickly.
        args = ceil_args(11, 4, trace_k=2, prefix='70 70 520 520 2145 2145')
        full_out, _ = self.run_q(args, 'A1B0', **{SWITCH: '1'})
        full_lines = full_out.splitlines()
        self.assertGreater(len(full_lines), 10)

        # Deterministic mid-run resume check using exact E1..E5 prefixes from emitted lines.
        for idx in sorted({0, len(full_lines) // 3, (2 * len(full_lines)) // 3}):
            qc = [int(x) for x in full_lines[idx].split()]
            target_prefix = [abs(c) for c in qc[1:6]]
            cursor = ','.join(str(x) for x in target_prefix)
            res_out, res_err = self.run_q(args, 'A1B0', **{SWITCH: '1', 'ENUM_Q_RESUME': cursor})
            expected = [ln for ln in full_lines if [abs(int(x)) for x in ln.split()[1:6]] >= target_prefix]
            self.assertEqual(res_out.splitlines(), expected, f'resume mismatch at cursor={cursor}')
            self.assertNotIn('RESUME_CURSOR', res_err)

        # Forced live SIGUSR2 interrupt + resume round-trip (must actually observe RESUME_CURSOR).
        if hasattr(signal, 'SIGUSR2'):
            sig_args = ceil_args(11, 4, trace_k=2, prefix='70 70 520 520 2144 2146')
            whole_out, whole_err = self.run_q(sig_args, 'A1B0', **{SWITCH: '1'})
            whole_lines = whole_out.splitlines()
            whole_c = counters(whole_err)

            env_base = {k: v for k, v in os.environ.items() if not k.startswith('ENUM_Q_')}
            env_base.update(ENUM_Q_MODE='A1B0', ENUM_Q_TRACE='2', **{SWITCH: '1', 'ENUM_Q_MAX_SEC': '300'})
            out1 = err1 = m = None
            for delay in (0.05, 0.02, 0.01, 0.005):
                proc = subprocess.Popen(
                    [self.exe, *sig_args.split()],
                    env=env_base, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                )
                time.sleep(delay)
                if proc.poll() is None:
                    proc.send_signal(signal.SIGUSR2)
                out1, err1 = proc.communicate(timeout=60)
                self.assertEqual(proc.returncode, 0, err1)
                m = re.search(r'^RESUME_CURSOR\s+(.+)$', err1, re.M)
                if m:
                    break
            self.assertIsNotNone(m, 'SIGUSR2 did not interrupt run before completion')
            cursor = ','.join(m.group(1).split())
            out2, err2 = self.run_q(sig_args, 'A1B0', **{SWITCH: '1', 'ENUM_Q_RESUME': cursor})
            self.assertEqual(out1.splitlines() + out2.splitlines(), whole_lines)
            self.assertNotIn('RESUME_CURSOR', err2)
            c1, c2 = counters(err1), counters(err2)
            for c in (c1, c2):
                self.assertEqual(c['a1b0_nodes_both'] + c['a1b0_nodes_a1'] + c['a1b0_nodes_b0'], c['nodes_total'])
            self.assertEqual(c1['nodes_total'] + c2['nodes_total'], whole_c['nodes_total'])
            for k in ('a1b0_nodes_both', 'a1b0_nodes_a1', 'a1b0_nodes_b0', 'a1b0_drop_a1', 'a1b0_drop_b0'):
                self.assertEqual(c1[k] + c2[k], whole_c[k], k)

    def test_q_search_worker_and_c_exact_agreement(self):
        # C, q_search.research_settings, and worker.check_research_env must agree on every raw value.
        # At ENUM_Q_VERSION = 3, ENUM_Q_A1B0_ALIVE defaults to '1'; only exact raw '0' rolls back.
        a1b0_args = ceil_args(8, 3)
        for raw, active in (
            (None, True),
            ('', True),
            ('1', True),
            ('0', False),
            ('2', True),
            (' 0 ', True),
        ):
            env = {} if raw is None else {SWITCH: raw}
            _, err = self.run_q(a1b0_args, 'A1B0', **env)
            c_active = ('a1b0_alive_mode=1' in err)
            self.assertEqual(c_active, active, repr(raw))
            is_rollback = (not active)
            self.assertEqual(q_search.research_settings(env), (f'{SWITCH}=0' if is_rollback else ''), repr(raw))
            refusal = worker.check_research_env('', env)
            if is_rollback:
                self.assertIsNotNone(refusal, repr(raw))
                self.assertIn(SWITCH, refusal)
                self.assertIsNone(worker.check_research_env('test-run-1', env))
            else:
                self.assertIsNone(refusal, repr(raw))

        err = self.run_q(a1b0_args, 'A1B0')[1]
        got = {k: v for k, v in counters(err).items() if k.startswith('a1b0_')}
        kept = q_search.parse_research_counters(err)
        self.assertEqual({k: v for k, v in kept.items() if k.startswith('a1b0_')}, got)
        self.assertIn(SWITCH, q_search.RESEARCH_ENV)
        self.assertEqual(q_search.research_counter_fields(err, {SWITCH: '0'})['research_counters'], kept)
        self.assertNotIn('research_counters', q_search.research_counter_fields(err, {}))
        both = piece_store.sum_counters([kept, kept])
        self.assertEqual(both['a1b0_alive_mode'], 1)
        self.assertEqual(both['a1b0_nodes_b0'], 2 * kept['a1b0_nodes_b0'])
        self.assertEqual(both['a1b0_drop_a1'], 2 * kept['a1b0_drop_a1'])
        self.assertTrue(all(piece_store._COUNTER_NAME.fullmatch(k) for k in kept))


if __name__ == '__main__':
    unittest.main()
