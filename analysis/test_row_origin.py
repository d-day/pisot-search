"""The origin of a ledger row, and the rule that lets a new row in (muse-resume/pipeline/row_origin.py).

CI applies the same rule in checks/check_results.py (tested in checks/test_checks.py); this file
tests the rule itself and the gate in cluster/ledger_archive.py `add`.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'muse-resume', 'pipeline'))
sys.path.insert(0, os.path.join(ROOT, 'cluster'))
import ledger_archive  # noqa: E402
import row_origin  # noqa: E402


def cell(L=5, **extra):
    r = {'case': 'B', 't': 13, 'delta': 1, 'L': L, 'd': 30, 'Q_count': 1,
         'survivors': [{'Q': [L, -3, 1]}]}
    r.update(extra)
    return r


PROOF = row_origin.build('', 'abc123')
FULL = {'enum_q_version': 7, 'caps_version': '0123abcdef45', 'qcache_reuse': True, 'enum_env': '4f53cda18c2b'}
TEST = row_origin.build('run-1', 'abc123')


class Build(unittest.TestCase):
    def test_no_test_run_is_a_proof_origin_and_a_run_is_a_test_origin(self):
        self.assertEqual(PROOF['mode'], 'proof')
        self.assertEqual(PROOF['run'], '')
        self.assertEqual(TEST['mode'], 'test')
        self.assertEqual(TEST['run'], 'run-1')

    def test_the_piece_table_is_recorded(self):
        o = row_origin.build('', 'abc', table='t1', region='r1', namespace='proof/x')
        self.assertEqual((o['table'], o['region'], o['namespace']), ('t1', 'r1', 'proof/x'))
        self.assertEqual((PROOF['table'], PROOF['region'], PROOF['namespace']), ('', '', ''))

    def test_search_switches_are_recorded_only_when_given(self):
        o = row_origin.build('', 'abc', enum_q_version=7, caps_version='0123abcdef45')
        self.assertEqual((o['enum_q_version'], o['caps_version']), (7, '0123abcdef45'))
        self.assertNotIn('qcache_reuse', o)
        for name in row_origin.SEARCH_SWITCHES:
            self.assertNotIn(name, PROOF)

    def test_a_false_switch_is_recorded_not_dropped(self):
        self.assertIs(row_origin.build('', 'abc', qcache_reuse=False)['qcache_reuse'], False)
        self.assertIs(row_origin.build('', 'abc', qcache_reuse=True)['qcache_reuse'], True)

    def test_a_name_that_is_not_a_switch_is_refused(self):
        with self.assertRaises(TypeError):
            row_origin.build('', 'abc', enum_q_versoin=7)

    def test_the_switch_set_is_these_four_in_this_order(self):
        self.assertEqual(list(row_origin.SEARCH_SWITCHES),
                         ['enum_q_version', 'caps_version', 'qcache_reuse', 'enum_env'])

    def test_stamp_copies_keeps_an_existing_origin_and_ignores_none(self):
        r = row_origin.stamp(cell(), PROOF)
        self.assertEqual(r['origin'], PROOF)
        self.assertIsNot(r['origin'], PROOF)
        row_origin.stamp(r, TEST)
        self.assertEqual(r['origin'], PROOF)
        self.assertNotIn('origin', row_origin.stamp(cell(), None))


class SwitchSet(unittest.TestCase):
    """SEARCH_SWITCHES is the one place that names the settings that must agree across a row."""

    def test_switch_values_are_in_the_constants_order_or_none(self):
        o = row_origin.build('', 'abc', **FULL)
        self.assertEqual(row_origin.switch_values(o), (7, '0123abcdef45', True, '4f53cda18c2b'))
        self.assertEqual(row_origin.switch_values(dict(o, qcache_reuse=False)),
                         (7, '0123abcdef45', False, '4f53cda18c2b'))
        self.assertIsNone(row_origin.switch_values(None))
        self.assertIsNone(row_origin.switch_values('proof'))
        self.assertIsNone(row_origin.switch_values(PROOF))
        for name in row_origin.SEARCH_SWITCHES:          # any one missing: not stamped
            self.assertIsNone(row_origin.switch_values({k: v for k, v in o.items() if k != name}), name)
        for bad in (dict(o, enum_q_version=True), dict(o, caps_version=''), dict(o, qcache_reuse=0), dict(o, enum_env=''),
                    dict(o, enum_env='4F53CDA18C2B')):
            self.assertIsNone(row_origin.switch_values(bad), bad)

    def test_a_switch_added_to_the_constant_is_built_checked_and_required(self):
        wider = dict(row_origin.SEARCH_SWITCHES, walk_mode=lambda v: v in ('python', 'fast'))
        with mock.patch.object(row_origin, 'SEARCH_SWITCHES', wider):
            o = row_origin.build('', 'abc', **FULL, walk_mode='python')
            self.assertEqual(o['walk_mode'], 'python')
            self.assertEqual(row_origin.problems(cell(origin=o)), [])
            self.assertTrue(row_origin.problems(cell(origin=dict(o, walk_mode='other'))))
            self.assertEqual(row_origin.switch_values(o), (7, '0123abcdef45', True, '4f53cda18c2b', 'python'))
            self.assertIsNone(row_origin.switch_values(row_origin.build('', 'abc', **FULL)))
        with self.assertRaises(TypeError):               # outside the patch it is not a switch
            row_origin.build('', 'abc', walk_mode='python')


class Rule(unittest.TestCase):
    def test_no_origin_is_refused(self):
        self.assertTrue(row_origin.problems(cell()))

    def test_proof_needs_a_commit_and_no_run(self):
        self.assertEqual(row_origin.problems(cell(origin=PROOF)), [])
        self.assertTrue(row_origin.problems(cell(origin=dict(PROOF, git_sha=''))))
        self.assertTrue(row_origin.problems(cell(origin=dict(PROOF, run='run-1'))))

    def test_test_needs_an_approved_run(self):
        self.assertTrue(row_origin.problems(cell(origin=TEST), approved={}))
        self.assertTrue(row_origin.problems(cell(origin=dict(TEST, run='')), approved={'': 'x'}))
        self.assertEqual(row_origin.problems(cell(origin=TEST), approved={'run-1': 'why'}), [])

    def test_bad_shapes_are_refused(self):
        for bad in ('proof', 7, dict(PROOF, v=2), dict(PROOF, mode='other'), dict(PROOF, table=5)):
            self.assertTrue(row_origin.problems(cell(origin=bad)), bad)

    def test_switches_are_optional_but_must_be_well_formed(self):
        good = row_origin.build('', 'abc', **FULL)
        self.assertEqual(row_origin.problems(cell(origin=good)), [])
        self.assertEqual(row_origin.problems(cell(origin=dict(good, qcache_reuse=False))), [])
        for bad in (dict(good, enum_q_version='7'), dict(good, enum_q_version=0),
                    dict(good, enum_q_version=True), dict(good, caps_version=''),
                    dict(good, caps_version=12), dict(good, qcache_reuse='yes'),
                    dict(good, qcache_reuse=1), dict(good, qcache_reuse=None),
                    dict(good, enum_env=''), dict(good, enum_env=7), dict(good, enum_env='xyz')):
            self.assertTrue(row_origin.problems(cell(origin=bad)), bad)

    def test_an_exception_excuses_only_a_missing_origin(self):
        ex = {'B_13_d1_L5': 'old worker'}
        self.assertEqual(row_origin.verdict(cell(), 'B_13_d1_L5', {}, ex), [])
        self.assertTrue(row_origin.verdict(cell(), 'B_13_d1_L6', {}, ex))
        self.assertTrue(row_origin.verdict(cell(origin=TEST), 'B_13_d1_L5', {}, ex))
        self.assertTrue(row_origin.verdict(cell(origin=dict(PROOF, git_sha='')), 'B_13_d1_L5', {}, ex))


class Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def write(self, text):
        p = os.path.join(self.tmp, 'f.json')
        with open(p, 'w') as f:
            f.write(text)
        return p

    def test_a_missing_file_lists_nothing(self):
        self.assertEqual(row_origin.load_approved(os.path.join(self.tmp, 'none.json')), {})

    def test_a_listed_entry_needs_a_reason_and_a_malformed_file_is_an_error(self):
        self.assertEqual(row_origin.load_approved(self.write('{"runs": {"a": "why"}}')), {'a': 'why'})
        for bad in ('{"runs": {"a": ""}}', '{"runs": []}', '{"cells": {}}', 'not json'):
            with self.assertRaises(ValueError, msg=bad):
                row_origin.load_approved(self.write(bad))

    def test_the_shipped_files_load_and_list_nothing_unreviewed(self):
        self.assertIsInstance(row_origin.load_approved(os.path.join(ROOT, row_origin.APPROVED)), dict)
        self.assertIsInstance(row_origin.load_exceptions(os.path.join(ROOT, row_origin.EXCEPTIONS)), dict)


class ArchiveGate(unittest.TestCase):
    """`ledger_archive.add` refuses what CI would refuse."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.ledger = os.path.join(self.tmp, 'q_search_results.jsonl')
        open(self.ledger, 'w').close()
        self.archive = os.path.join(self.tmp, 'ledger')

    def add(self, r, **kw):
        p = os.path.join(self.tmp, f'in_{r["L"]}.json')
        with open(p, 'w') as f:
            json.dump(r, f)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            problems = ledger_archive.add([p], self.ledger, self.archive, **kw)
        return problems, out.getvalue()

    def archived(self, L):
        return os.path.exists(ledger_archive.archive_path(('B', 13, 1, L), self.archive))

    def test_a_record_with_a_proof_origin_is_archived(self):
        problems, _ = self.add(cell(5, origin=PROOF))
        self.assertEqual(problems, 0)
        self.assertTrue(self.archived(5))

    def test_a_record_without_an_origin_is_refused(self):
        problems, out = self.add(cell(6))
        self.assertEqual(problems, 1)
        self.assertIn('no origin', out)
        self.assertFalse(self.archived(6))

    def test_allow_no_origin_lets_it_in_loudly(self):
        problems, out = self.add(cell(7), allow_no_origin=True)
        self.assertEqual(problems, 0)
        self.assertIn('WARNING', out)
        self.assertTrue(self.archived(7))

    def test_a_test_run_that_is_not_approved_is_refused_even_with_the_flag(self):
        problems, out = self.add(cell(8, origin=TEST), allow_no_origin=True)
        self.assertEqual(problems, 1)
        self.assertIn('not listed', out)
        self.assertFalse(self.archived(8))


if __name__ == '__main__':
    unittest.main()
