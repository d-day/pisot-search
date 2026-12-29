"""Guards for ENUM_Q_LAT_U=4 default and ENUM_Q_VERSION=4."""
import collections
import os
import sys
import unittest

PIPELINE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'muse-resume', 'pipeline'))
ASTRA = os.path.abspath(os.path.join(os.path.dirname(__file__), 'astra'))
for p in (PIPELINE, ASTRA):
    if p not in sys.path:
        sys.path.insert(0, p)

import lat_check
import q_search
import worker


class TestLatU4Default(unittest.TestCase):
    def test_version_and_registry(self):
        self.assertGreaterEqual(q_search.ENUM_Q_VERSION, 4)
        self.assertIn('ENUM_Q_LAT_U', q_search.RESEARCH_ENV)
        self.assertEqual(q_search.RESEARCH_DEFAULTS['ENUM_Q_LAT_U'], '4')
        self.assertIn('ENUM_Q_LAT_U', q_search.RESEARCH_STRICT_DEFAULT)

    def test_strict_raw_guard_blocks_rollback_and_whitespace(self):
        for val in ('', '4'):
            env = {'ENUM_Q_LAT_U': val}
            self.assertEqual(q_search.active_research_switches(env), [], repr(val))
            self.assertIsNone(worker.check_research_env(False, env), repr(val))
        self.assertEqual(q_search.active_research_switches({}), [])
        self.assertIsNone(worker.check_research_env(False, {}))
        for val in ('3', '5', ' 4 ', '04', '4\n', '   '):
            env = {'ENUM_Q_LAT_U': val}
            self.assertEqual(q_search.active_research_switches(env), [f'ENUM_Q_LAT_U={val}'], repr(val))
            self.assertIsNotNone(worker.check_research_env(False, env), repr(val))
            self.assertIsNone(worker.check_research_env(True, env), repr(val))

    def test_lat_check_fails_on_missing_with_lat_only(self):
        stat = collections.Counter({'  missing (MISSING_WITH_LAT_ONLY)': 1})
        self.assertEqual(lat_check.failures(stat), 1)
        stat_ok = collections.Counter({'  missing (MISSING_WITH_AND_WITHOUT_LAT)': 2})
        self.assertEqual(lat_check.failures(stat_ok), 0)


if __name__ == '__main__':
    unittest.main()
