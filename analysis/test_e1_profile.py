"""Tests for the nodes-per-first-coefficient (E_1) profile: python3 -m unittest analysis.test_e1_profile

Measurement only. The shadow ledger's subtask_attempt events carry the piece's
prefix (q_search.spec_prefix_fields); shadow_aggregate.by_first_coefficient adds
them up per E_1; test_run_report prints the table for a run of one cell.
"""
import json
import os
import sys
import tempfile
import unittest
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(REPO, 'muse-resume', 'pipeline'))

import q_search  # noqa: E402
import shadow_aggregate as sa  # noqa: E402
import test_run_report as trr  # noqa: E402


def attempt(e1, nodes, h, outcome='complete', sec=1.0, cell=('B', 14, 1, 5), kind='spec', prefix=True,
            hi=None, **extra):
    """A subtask_attempt event of a piece with E_1 fixed to e1 (or up to hi)."""
    case, t, delta, L = cell
    ev = {'event': 'subtask_attempt', 'kind': kind, 'case': case, 't': t, 'delta': delta, 'L': L,
          'spec_hash': h, 'nodes': nodes, 'outcome': outcome, 'elapsed': sec, 'status': 'subtask_done'}
    if prefix:
        ev['prefix'] = [[e1, e1 if hi is None else hi], [1, 40], [1, None]]
    ev.update(extra)
    return ev


class SpecPrefix(unittest.TestCase):
    def test_list_dict_and_json_text(self):
        spec = [[7, 7], [1, 40], [1, None]]
        want = {'prefix': [[7, 7], [1, 40], [1, None]]}
        self.assertEqual(q_search.spec_prefix_fields(spec), want)
        self.assertEqual(q_search.spec_prefix_fields({'ranges': spec, 'resume': [7, 3]}), want)
        self.assertEqual(q_search.spec_prefix_fields(json.dumps(spec, sort_keys=True)), want)

    def test_only_the_first_levels(self):
        spec = [[7, 7], [1, 40], [3, 3], [1, 2], [5, None]]
        self.assertEqual(len(q_search.spec_prefix_fields(spec)['prefix']), 3)
        self.assertEqual(len(q_search.spec_prefix_fields(spec, levels=5)['prefix']), 5)

    def test_never_raises(self):
        for bad in (None, 5, 'not json', '{"a": 1}', [], [1, 2], {'ranges': None}, b'\xff'):
            self.assertIn(q_search.spec_prefix_fields(bad), ({}, {'prefix': []}), bad)

    def test_resumed_and_split_pieces_keep_e1(self):
        """The pieces a stopped piece is fanned out into (q_search._continue_specs) all keep E_1."""
        spec = [[7, 7], [1, 40], [1, None]]
        cursor = [7, 12, 3, 9, 2]
        kids = q_search._continue_specs(spec, cursor, 13, 3, Fraction(41, 2), depth=6)
        self.assertGreaterEqual(len(kids), 2)
        for kid in kids:
            self.assertEqual(q_search.spec_prefix_fields(kid)['prefix'][0], [7, 7], kid)
            self.assertEqual(q_search.spec_prefix_fields(json.dumps(kid, sort_keys=True))['prefix'][0],
                             [7, 7], kid)

    def test_first_queue_pieces_have_e1_fixed(self):
        """Every piece of the initial queue (load_or_init_split) has a single E_1."""
        with tempfile.TemporaryDirectory() as tmp:
            old = q_search.CKPT_DIR
            try:
                q_search.CKPT_DIR = tmp
                st = q_search.load_or_init_split('B', 6, 1, 3)
            finally:
                q_search.CKPT_DIR = old
        self.assertTrue(st['queue'])
        e1s = set()
        for sp in st['queue']:
            lo, hi = q_search.spec_prefix_fields(sp)['prefix'][0]
            self.assertEqual(lo, hi, sp)
            e1s.add(lo)
        self.assertGreater(len(e1s), 1)


class ByFirstCoefficient(unittest.TestCase):
    def events(self):
        return [
            {'event': 'run_start'},
            attempt(98, 70, 'a'), attempt(98, 30, 'b'),                    # two pieces of E_1 = 98
            attempt(97, 20, 'c', outcome='timeout', sec=5.0),              # stopped...
            attempt(97, 5, 'd'), attempt(97, 5, 'e'),                      # ...and resumed in two pieces
            attempt(112, 800, 'f', phases={'enum_sec': 2.0, 'qparts_sec': 0.5, 'filter_sec': 1.5}),
            attempt(5, 10, 'g', cell=('A', 13, 0, 4)),                     # another cell, kept apart
            attempt(0, 7, 'p', kind='piece', prefix=False),                # no prefix: an older ledger
            {'event': 'subtask_attempt', 'kind': 'qcache', 'case': 'B', 't': 14, 'delta': 1, 'L': 5, 'nodes': 999},
            {'event': 'subtask_discarded', 'case': 'B', 't': 14, 'delta': 1, 'L': 5},
        ]

    def test_rows_add_up_and_are_ordered(self):
        prof = sa.by_first_coefficient(self.events())
        cell = prof[('B', 14, 1, 5)]
        self.assertEqual([r['e1'] for r in cell['rows']], [112, 98, 97, None])
        self.assertEqual(cell['nodes'], 70 + 30 + 20 + 5 + 5 + 800 + 7)          # qcache is not search work
        self.assertAlmostEqual(sum(r['share'] for r in cell['rows']), 1.0)
        by = {r['e1']: r for r in cell['rows']}
        self.assertEqual(by[98]['nodes'], 100)
        self.assertEqual(by[98]['pieces'], 2)
        self.assertEqual(by[97]['nodes'], 30)
        self.assertEqual((by[97]['attempts'], by[97]['timeouts'], by[97]['lost_sec']), (3, 1, 5.0))
        self.assertEqual((by[112]['enum_sec'], by[112]['check_sec']), (2.0, 2.0))

    def test_a1_follows_the_certificates_convention(self):
        by = {r['e1']: r for r in sa.by_first_coefficient(self.events())[('B', 14, 1, 5)]['rows']}
        self.assertEqual(by[98]['a1'], 2 * 14 * 5 - 98)       # 42, not shifted by delta * L
        self.assertEqual(by[112]['a1'], 28)
        self.assertIsNone(by[None]['a1'])

    def test_cells_are_kept_apart(self):
        prof = sa.by_first_coefficient(self.events())
        self.assertEqual(sorted(prof), [('A', 13, 0, 4), ('B', 14, 1, 5)])
        self.assertEqual(prof[('A', 13, 0, 4)]['nodes'], 10)

    def test_range_pieces_get_a_label(self):
        open_ended = attempt(41, 1, 'b')
        open_ended['prefix'][0] = [41, None]
        rows = sa.by_first_coefficient([attempt(40, 9, 'a', hi=44), open_ended,
                                        attempt(3, 1, 'c')])[('B', 14, 1, 5)]['rows']
        self.assertEqual([r['e1'] for r in rows], [3, '40..44', '41..'])
        self.assertEqual(sa._e1_label([[41, None], [1, 2]]), '41..')

    def test_empty_and_no_search_events(self):
        self.assertEqual(sa.by_first_coefficient([]), {})
        self.assertEqual(sa.by_first_coefficient([{'event': 'run_start'}]), {})

    def test_cli_flag_prints_the_profile(self):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as tmp:
            d = os.path.join(tmp, 'shadow', 'n1', 'gen0001')
            os.makedirs(d)
            lines = [dict(ev, event_id=f'e{i}', ts_wall=f'2026-12-27T01:00:{i:02d}Z')
                     for i, ev in enumerate(self.events()[1:7])]
            with open(os.path.join(d, 'part-000000000000-000000000999.jsonl'), 'w') as f:
                f.writelines(json.dumps(x) + '\n' for x in lines)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                sa.main(['--local-dir', tmp, '--work', 'all', '--by-e1'])
        out = json.loads(buf.getvalue())
        self.assertIn('B14 d1 L5', out['by_e1'])
        self.assertEqual(out['by_e1']['B14 d1 L5']['rows'][0]['e1'], 112)


class Report(unittest.TestCase):
    def run_dir(self, events):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with open(os.path.join(tmp.name, 'shadow_ledger.jsonl'), 'w') as f:
            f.writelines(json.dumps(e) + '\n' for e in events)
        return tmp.name

    def test_one_cell_gets_a_table(self):
        out = '\n'.join(trr._e1_section(self.run_dir(ByFirstCoefficient().events()[:7])))
        self.assertIn('## Nodes by first coefficient, cell B14 d1 L5', out)
        self.assertIn('| 112 | 28 | 800 |', out)
        self.assertIn('| 97 | 43 | 30 |', out)
        self.assertIn('930 nodes in all.', out)

    def test_several_cells_get_a_pointer(self):
        out = '\n'.join(trr._e1_section(self.run_dir(ByFirstCoefficient().events())))
        self.assertIn('2 cells ran', out)
        self.assertNotIn('| 112 |', out)

    def test_older_ledger_without_prefix_gets_nothing(self):
        evs = [attempt(0, 7, 'p', prefix=False), attempt(0, 3, 'q', prefix=False)]
        self.assertEqual(trr._e1_section(self.run_dir(evs)), [])

    def test_missing_ledger_gets_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(trr._e1_section(tmp), [])


if __name__ == '__main__':
    unittest.main()
