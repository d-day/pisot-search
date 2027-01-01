"""The enum_env search switch: one short hash of the ENUM_Q_* settings a proof worker passed to enum_q.

muse-resume/pipeline/q_search.py (enum_env_hash, ENUM_ENV_UNRECORDED, ENUM_ENV_EMPTY_COUNTS) makes the
hash; worker._search_switches writes it into every cell's origin; row_origin.SEARCH_SWITCHES makes the
certifier (cluster/certify_rows.py, tested in analysis/test_certify_rows.py) demand one value per row.
Issue #942.  One file, well under ten seconds.
"""
import hashlib
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'muse-resume', 'pipeline'))
import q_search  # noqa: E402
import row_origin  # noqa: E402
import worker  # noqa: E402

NONE = q_search.ENUM_ENV_NONE


class Hash(unittest.TestCase):
    def test_no_setting_is_a_fixed_constant(self):
        self.assertEqual(q_search.enum_env_hash({}), NONE)
        self.assertEqual(NONE, hashlib.sha256(b'[]').hexdigest()[:12])
        self.assertEqual(NONE, '4f53cda18c2b')
        self.assertEqual(len(NONE), q_search.ENUM_ENV_HASH_LEN)
        self.assertTrue(row_origin._is_hash12(NONE))

    def test_unrelated_variables_do_not_count(self):
        self.assertEqual(q_search.enum_env_hash({'PATH': '/bin', 'PISOT_WORKERS': '4', 'ENUM_QX': '1'}), NONE)

    def test_the_same_environment_gives_the_same_hash_in_any_order(self):
        a = {'ENUM_Q_ELBOWROOM_LAT_SLACK': '1e-6', 'ENUM_Q_WEIGHIN_RATIO': '2.5'}
        b = dict(reversed(list(a.items())))
        self.assertEqual(q_search.enum_env_hash(a), q_search.enum_env_hash(b))
        self.assertEqual(q_search.enum_env_hash(a), q_search.enum_env_hash(dict(a, PATH='x')))
        self.assertNotEqual(q_search.enum_env_hash(a), NONE)

    def test_a_changed_setting_changes_the_hash(self):
        base = {'ENUM_Q_WEIGHIN_RATIO': '2.5'}
        seen = {q_search.enum_env_hash(base)}
        for other in ({'ENUM_Q_WEIGHIN_RATIO': '2.6'}, {'ENUM_Q_WEIGHIN_RATIO': '2.5', 'ENUM_Q_TOEP_GATE': '3'},
                      {'ENUM_Q_LASTLOOK_EXACT': '0'}, {'ENUM_Q_ENDPOINT_DUAL': '0'}, {'ENUM_Q_CUBE_PAIR_A': '0'},
                      {'ENUM_Q_ELBOWROOM_LAT_U': '3'}, {'ENUM_Q_BOOKENDS_EP_CUT': '0'},
                      {'ENUM_Q_SAMPLE_PATHS': '100'}, {'ENUM_Q_F': '3,4'}, {'ENUM_Q_RESUME': '1,2'}):
            h = q_search.enum_env_hash(other)
            self.assertNotIn(h, seen, other)
            seen.add(h)

    def test_a_name_and_its_value_cannot_be_confused_with_another_pair(self):
        self.assertNotEqual(q_search.enum_env_hash({'ENUM_Q_F': '3', 'ENUM_Q_S': '4'}),
                            q_search.enum_env_hash({'ENUM_Q_F': '3\n', 'ENUM_Q_S': '4'}))
        self.assertNotEqual(q_search.enum_env_hash({'ENUM_Q_F': 'a=b'}),
                            q_search.enum_env_hash({'ENUM_Q_F': 'a', 'ENUM_Q_S': 'b'}))

    def test_a_codename_spelling_hashes_like_the_old_name(self):
        for new, old in q_search.ENUM_Q_RENAMED.items():
            self.assertEqual(q_search.enum_env_hash({new: '0'}), q_search.enum_env_hash({old: '0'}), new)
            self.assertNotEqual(q_search.enum_env_hash({new: '0'}), NONE, new)
            self.assertEqual(q_search.enum_env_items({new: '0'}), [(old, '0')], new)
        # Both spellings at once: the codename's value wins, as in enum_q.c (eq_getenv).
        self.assertEqual(q_search.enum_env_hash({'ENUM_Q_WEIGHIN_RATIO': '2', 'ENUM_Q_ASTRA_RATIO': '9'}),
                         q_search.enum_env_hash({'ENUM_Q_ASTRA_RATIO': '2'}))

    def test_unset_and_empty_are_the_same(self):
        self.assertEqual(q_search.enum_env_hash({'ENUM_Q_WEIGHIN_RATIO': ''}), NONE)
        self.assertEqual(q_search.enum_env_hash({'ENUM_Q_LASTLOOK_EXACT': '', 'ENUM_Q_MODE': ''}), NONE)
        # A codename set empty masks the old name in enum_q.c, so it is no setting either.
        self.assertEqual(q_search.enum_env_hash({'ENUM_Q_WEIGHIN_RATIO': '', 'ENUM_Q_ASTRA_RATIO': '9'}), NONE)

    def test_an_empty_endpoint_dual_is_not_the_same_as_unset(self):
        # enum_q.c ed_init: atoi("") == 0 turns the cut off; unset means mode 2.
        for name in ('ENUM_Q_ENDPOINT_DUAL', 'ENUM_Q_BOOKENDS_DUAL'):
            self.assertNotEqual(q_search.enum_env_hash({name: ''}), NONE, name)
        self.assertEqual(q_search.enum_env_hash({'ENUM_Q_BOOKENDS_DUAL': ''}),
                         q_search.enum_env_hash({'ENUM_Q_ENDPOINT_DUAL': ''}))

    def test_logging_only_settings_do_not_change_it(self):
        for name in q_search.ENUM_ENV_UNRECORDED:
            self.assertEqual(q_search.enum_env_hash({name: '5'}), NONE, name)
        self.assertEqual(q_search.enum_env_hash({'ENUM_Q_HEARTBEAT_SEC': '30', 'ENUM_Q_WEIGHIN_RATIO': '2'}),
                         q_search.enum_env_hash({'ENUM_Q_WEIGHIN_RATIO': '2'}))
        self.assertEqual(set(q_search.ENUM_ENV_UNRECORDED),
                         {'ENUM_Q_HEARTBEAT_SEC', 'ENUM_Q_CUBE_PAIR_TRACE',
                          'ENUM_Q_CUBE_PAIR_PROBE_A_TRACE', 'ENUM_Q_TRACE'})

    def test_per_piece_values_set_by_the_search_are_not_in_a_node_environment(self):
        # q_search sets these on a copy for each piece, never in os.environ, so a node that sets none of
        # them hashes to the constant; a node that DOES set one is recorded (_get_Q_lines passes it on).
        for name in ('ENUM_Q_MODE', 'ENUM_Q_MAX_SEC', 'ENUM_Q_RESUME'):
            self.assertNotEqual(q_search.enum_env_hash({name: '1'}), NONE, name)

    def test_the_default_is_the_process_environment(self):
        saved = {k: os.environ.pop(k) for k in list(os.environ) if k.startswith('ENUM_Q_')}
        try:
            self.assertEqual(q_search.enum_env_hash(), NONE)
            os.environ['ENUM_Q_WEIGHIN_RATIO'] = '2.5'
            self.assertEqual(q_search.enum_env_hash(), q_search.enum_env_hash({'ENUM_Q_WEIGHIN_RATIO': '2.5'}))
        finally:
            os.environ.pop('ENUM_Q_WEIGHIN_RATIO', None)
            os.environ.update(saved)

    def test_every_setting_enum_q_reads_is_recorded_or_named_as_left_out(self):
        src = os.path.join(ROOT, 'muse-resume', 'pipeline', 'enum_q.c')
        import re
        with open(src, encoding='utf-8') as f:
            names = set(re.findall(r'"(ENUM_Q_[A-Z0-9_]+)"', f.read()))
        names -= {'ENUM_Q_VERSION'}
        for name in sorted(names):
            if name in q_search.ENUM_ENV_UNRECORDED:
                continue
            h = q_search.enum_env_hash({name: '1'})
            self.assertNotEqual(h, NONE, f'{name} is read by enum_q.c but not recorded by enum_env')


class Switch(unittest.TestCase):
    def test_enum_env_is_a_search_switch_of_twelve_hex_digits(self):
        self.assertIn('enum_env', row_origin.SEARCH_SWITCHES)
        ok = row_origin.SEARCH_SWITCHES['enum_env']
        self.assertTrue(ok(NONE))
        for bad in ('', 'ABCDEF012345', '4f53cda18c2', '4f53cda18c2bb', None, 12, True, '4f53cda18c2g'):
            self.assertFalse(ok(bad), bad)

    def test_the_worker_writes_it_into_the_origin(self):
        got = worker._search_switches('0123abcdef45', {})
        self.assertEqual(got['enum_env'], NONE)
        self.assertEqual(list(got), list(row_origin.SEARCH_SWITCHES))
        cut = worker._search_switches('0123abcdef45', {'ENUM_Q_WEIGHIN_RATIO': '2.5'})
        self.assertNotEqual(cut['enum_env'], NONE)
        o = row_origin.build('', 'abc123', **cut)
        self.assertEqual(o['enum_env'], cut['enum_env'])
        self.assertEqual(row_origin.problems({'origin': o}), [])
        self.assertIsNotNone(row_origin.switch_values(o))

    def test_a_cell_without_it_is_unstamped_and_a_malformed_one_is_refused(self):
        o = row_origin.build('', 'abc123', **worker._search_switches('0123abcdef45', {}))
        self.assertIsNotNone(row_origin.switch_values(o))
        self.assertIsNone(row_origin.switch_values({k: v for k, v in o.items() if k != 'enum_env'}))
        self.assertTrue(row_origin.problems({'origin': dict(o, enum_env='not-a-hash')}))


if __name__ == '__main__':
    unittest.main()
