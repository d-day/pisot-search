"""The second, independent evaluator for the A1B0 cube-pair probe trace:
python3 -m unittest analysis.test_cube_pair_second_eval

analysis/cube-pair/second_eval.py re-scores CPA trace lines with 50-digit mpmath and rebuilds
both alive masks from the integer prefix. The fixture testdata/second_eval_a13_1_5.trace is 33
lines of a real trace, written by enum_q (gcc -O2) with ENUM_Q_CUBE_PAIR_PROBE_A=1 on the path
of the README's example command (t = 13, L = 5, A1B0): depths 1 to 12, 39 bit kills, lines with
partial input masks.

- Control: the clean fixture passes, every kill is confirmed and the largest gap to enum_q's
  float scores is far below 1e-6.
- Trace mutations, each of which must fail: an input live bit removed, an output live bit
  removed, a NaN score, a positive score replaced by -1, a changed pick index (two scores of a
  bit swapped), an invalid mode, an A0 record, a damaged inactive slot, and other malformed
  lines (field count, E_0, t, A, infinity).
- Evaluator mutations, each of which must fail on the clean fixture: no mass pad, a changed
  pick table, a wrong weight, a wrong factor offset.
- The module imports nothing from check_a.py or replay_a.py and changes no global mpmath state.
"""
import ast
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CUBE = os.path.join(ROOT, 'analysis', 'cube-pair')
FIXTURE = os.path.join(CUBE, 'testdata', 'second_eval_a13_1_5.trace')
sys.path.insert(0, CUBE)

import second_eval as se  # noqa: E402

with open(FIXTURE) as _f:
    CLEAN = [ln.rstrip('\n') for ln in _f if ln.strip()]


def fields(line):
    return line.split()


def v_start(f):
    return 13 + 2 * int(f[4])


def find(pred):
    """Index and fields of the first fixture line whose fields satisfy pred."""
    for k, ln in enumerate(CLEAN):
        f = fields(ln)
        if pred(f):
            return k, f
    raise AssertionError('no fixture line fits')


def with_line(k, f):
    lines = list(CLEAN)
    lines[k] = ' '.join(f)
    return lines


@contextmanager
def fresh_caches():
    caches = (se.node, se.constant, se.weight, se.h_series)
    for c in caches:
        c.cache_clear()
    try:
        yield
    finally:
        for c in caches:
            c.cache_clear()


class Clean(unittest.TestCase):
    def test_fixture_passes(self):
        st = se.evaluate(CLEAN)
        self.assertTrue(st['ok'], st)
        self.assertEqual(st['lines'], len(CLEAN))
        self.assertEqual(st['bit_kills'], st['confirmed_kills'])
        self.assertGreaterEqual(st['bit_kills'], 30)
        self.assertLess(st['max_gap'], 1e-10)
        self.assertEqual(set(st['depths']), set(range(1, 13)))
        print(f"\nclean: {st['lines']} lines, {st['bit_kills']} kills confirmed, "
              f"max gap {st['max_gap']:.3g}, closest to the guard {st['min_guard']:.3g}")

    def test_cli(self):
        r = subprocess.run([sys.executable, os.path.join(CUBE, 'second_eval.py'), FIXTURE],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('"ok": true', r.stdout)
        with tempfile.TemporaryDirectory() as d:
            bad = os.path.join(d, 'bad.trace')
            k, f = find(lambda f: True)
            f[3] = '7'
            with open(bad, 'w') as fh:
                fh.write('\n'.join(with_line(k, f)) + '\n')
            r = subprocess.run([sys.executable, os.path.join(CUBE, 'second_eval.py'), bad],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    def test_max_lines(self):
        st = se.evaluate(CLEAN, max_lines=5)
        self.assertEqual(st['lines'], 5)
        self.assertTrue(st['ok'])

    def test_empty_trace_fails(self):
        self.assertFalse(se.evaluate([])['ok'])

    def test_independent_of_rational_checker(self):
        with open(os.path.join(CUBE, 'second_eval.py')) as fh:
            tree = ast.parse(fh.read())
        names = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                names |= {a.name.split('.')[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                names.add((n.module or '').split('.')[0])
            elif isinstance(n, ast.Call) and getattr(n.func, 'id', None) in ('exec', 'eval'):
                self.fail('exec/eval in second_eval.py')
        self.assertFalse(names & {'check_a', 'replay_a', 'replay_job'}, names)
        import mpmath
        self.assertNotEqual(mpmath.mp.dps, se.CTX.dps)   # private context, global left at 15


class TraceMutations(unittest.TestCase):
    """Each mutated trace must make the evaluator fail, for the stated reason."""

    def fails(self, lines, *reasons):
        st = se.evaluate(lines)
        self.assertFalse(st['ok'], st)
        for r in reasons:
            self.assertGreater(st[r], 0, (r, st))
        return st

    def test_remove_input_live_bit(self):
        k, f = find(lambda f: int(f[4]) >= 2 and int(f[5]) & int(f[6]) & 1)
        f[5], f[6] = str(int(f[5]) & ~1), str(int(f[6]) & ~1)
        vs = v_start(f)
        f[vs:vs + 4] = ['-'] * 4
        self.fails(with_line(k, f), 'mask_in_wrong')

    def test_remove_output_live_bit(self):
        k, f = find(lambda f: int(f[6]) & 2)
        f[6] = str(int(f[6]) & ~2)
        self.fails(with_line(k, f), 'unconfirmed_kills', 'mask_out_wrong')

    def test_nan_score(self):
        k, f = find(lambda f: int(f[5]) & 1)
        f[v_start(f)] = 'nan'
        st = self.fails(with_line(k, f), 'bad')
        self.assertIn('not finite', st['examples'][0]['err'])

    def test_infinite_score(self):
        k, f = find(lambda f: int(f[5]) & 1)
        f[v_start(f)] = 'inf'
        self.fails(with_line(k, f), 'bad')

    def test_positive_score_to_minus_one(self):
        k, f = find(lambda f: int(f[6]) & 1 and float.fromhex(f[v_start(f)]) > 0)
        f[v_start(f)] = (-1.0).hex()
        self.fails(with_line(k, f), 'gap_failures', 'c_rule_mismatch', 'pick_disagree')

    def test_changed_pick_index(self):
        k, f = find(lambda f: int(f[5]) & 1)
        vs = v_start(f)
        f[vs], f[vs + 1] = f[vs + 1], f[vs]
        self.fails(with_line(k, f), 'gap_failures')

    def test_invalid_mode(self):
        k, f = find(lambda f: True)
        f[3] = '7'
        st = self.fails(with_line(k, f), 'bad')
        self.assertIn('invalid mode', st['examples'][0]['err'])

    def test_a0_record(self):
        k, f = find(lambda f: True)
        f[3] = '1'
        st = self.fails(with_line(k, f), 'bad')
        self.assertIn('A0 record', st['examples'][0]['err'])

    def test_damaged_inactive_a0_slot(self):
        k, f = find(lambda f: True)
        f[v_start(f) + 16] = (1.0).hex()
        st = self.fails(with_line(k, f), 'bad')
        self.assertIn('inactive slot', st['examples'][0]['err'])

    def test_damaged_dead_bit_slot(self):
        k, f = find(lambda f: int(f[5]) != 15)
        b = next(b for b in range(4) if not int(f[5]) >> b & 1)
        f[v_start(f) + 4 * b] = 'x'
        self.fails(with_line(k, f), 'bad')

    def test_missing_live_score(self):
        k, f = find(lambda f: int(f[5]) & 1)
        f[v_start(f)] = '-'
        self.fails(with_line(k, f), 'bad')

    def test_wrong_field_count(self):
        k, f = find(lambda f: True)
        self.fails(with_line(k, f[:-1]), 'bad')

    def test_e0_not_l(self):
        k, f = find(lambda f: True)
        f[9] = '6'
        self.fails(with_line(k, f), 'bad')

    def test_unsupported_t(self):
        k, f = find(lambda f: True)
        f[1] = '12'
        self.fails(with_line(k, f), 'bad')

    def test_non_integer_prefix(self):
        k, f = find(lambda f: int(f[4]) >= 2)
        f[10] = '1.5'
        self.fails(with_line(k, f), 'bad')

    def test_a_inconsistent_with_e(self):
        k, f = find(lambda f: int(f[4]) >= 2)
        n = int(f[4])
        f[11 + n + 2] = str(int(f[11 + n + 2]) + 1)
        self.fails(with_line(k, f), 'a_mismatch')

    def test_wrong_f0(self):
        k, f = find(lambda f: True)
        f[7] = (float.fromhex(f[7]) * (1 + 1e-9)).hex()
        self.fails(with_line(k, f), 'f0_mismatch')

    def test_f0_relative_tolerance(self):
        # relative error 1.82e-12 exceeds the documented 1e-12 even when the mass is below 1
        k, f = find(lambda f: True)
        f[7] = (float.fromhex(f[7]) * (1 + 1.82e-12)).hex()
        self.fails(with_line(k, f), 'f0_mismatch')

    def test_overflowing_hex_float_is_a_bad_line(self):
        k, f = find(lambda f: int(f[5]) & 1)
        f[13 + 2 * int(f[4])] = '0x1p+1024'
        st = se.evaluate(with_line(k, f))
        self.assertGreaterEqual(st['bad'], 1)
        k, f = find(lambda f: True)
        f[7] = '0x1p+1024'
        self.assertGreaterEqual(se.evaluate(with_line(k, f))['bad'], 1)


class EvaluatorMutations(unittest.TestCase):
    """Each broken evaluator must fail on the clean fixture: the comparison has teeth."""

    def fails(self, **patches):
        with fresh_caches(), mock.patch.multiple(se, **patches):
            st = se.evaluate(CLEAN)
        self.assertFalse(st['ok'], st)
        return st

    def test_no_mass_pad(self):
        st = self.fails(PAD=se.MPF(0))
        self.assertGreater(st['gap_failures'], 0)

    def test_changed_pick_table(self):
        picks = list(se.PICKS)
        picks[2] = (picks[2][1], picks[2][0]) + picks[2][2:]
        self.fails(PICKS=tuple(picks))

    def test_wrong_weight(self):
        real = se.weight.__wrapped__

        def bumped(M, k):
            w = real(M, k)
            return w * (1 + se.MPF(10) ** -4) if k == 6 else w
        self.fails(weight=bumped)

    def test_wrong_factor_offset(self):
        real = se.offset

        def no_cube_shift(b, i, k):          # drops the -f of (mu/2 - f) cos(k pi / 3)
            return real(b, i, k) + se.BITS[b][1] * se.COS3[k % 6]
        self.fails(offset=no_cube_shift)


if __name__ == '__main__':
    unittest.main()
