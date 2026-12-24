"""The exclusion library says what the repository's own tables say.

    python3 analysis/test_exclusion_library.py
"""
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HERE, 'exclusion_library'))
import build_library as lib  # noqa: E402


def page_table(name):
    with open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
        html = f.read()
    return re.search(r'const %s = \{(.*?)\};' % name, html, re.S).group(1)


class ExclusionLibrary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = lib.build()
        cls.events = {e['id']: e for e in cls.data['events']}

    def test_files_are_current(self):
        self.assertEqual(lib.main(['--check']), 0, 'run analysis/exclusion_library/build_library.py')

    def test_events_are_in_date_order(self):
        dates = [e['date'] for e in self.data['events']]
        self.assertEqual(dates, sorted(dates))

    def test_every_event_has_a_known_status_and_a_source(self):
        for e in self.data['events']:
            self.assertIn(e['status'], lib.STATUS, e['id'])
            self.assertTrue(e['source'], e['id'])
            self.assertTrue(e['history'], e['id'])

    def test_what_workers_skip_is_what_the_dashboard_draws(self):
        """The wired events, taken together, give the dashboard's HEAT_ASTRA_EXCL on t = 8..17."""
        page = {k: int(n) for k, n in re.findall(r"'(\d+\|[AB][01])':(\d+)", page_table('HEAT_ASTRA_EXCL'))}
        wired = [e for e in self.data['events'] if e['wired'] and 'thresholds' in e]
        for t in range(8, 18):
            for q in lib.QUADS:
                key = f'{t}|{q}'
                mine = min((e['thresholds'][key] for e in wired if key in e['thresholds']), default=None)
                self.assertEqual(mine, page[key], key)

    def test_counts_match_the_repository_text(self):
        self.assertEqual(self.events['astra-pr7']['grid_new_quadrants'], 78)    # "78 of 263 tasks"
        self.assertEqual(self.events['root-caps']['grid_new_quadrants'], 15)    # "15 more tasks"
        self.assertEqual(self.events['root-coord']['grid_new_quadrants'], 19)   # "19 quadrants"
        self.assertEqual(len(self.events['astra-pr7']['thresholds']), 23)       # "the 23 cells"
        self.assertEqual(len(self.events['low-t-certs']['thresholds']), 40)     # "all 40 cells"

    def test_proposed_cells_are_the_dashboard_outline(self):
        page = set()
        for t, q, ls in re.findall(r"'(\d+)\|([AB][01])': \[([\d, ]+)\]", page_table('HEAT_ROOT_COORD')):
            page |= {(int(t), q, int(x)) for x in ls.split(',')}
        beyond = set()      # closed here, and by no event that workers or the old caps use
        for key in self.events['root-coord']['cells']:
            t, q, L = key.split('|')
            t, L = int(t), int(L)
            if not any(lib.covers(dict(e, cellset=set(e.get('cells', ()))), t, q, L)
                       for e in self.data['events'] if e['id'] not in ('root-coord', 'low-t-certs')):
                beyond.add((t, q, L))
        self.assertEqual(beyond, page)

    def test_new_certificates_are_never_weaker_than_the_old_claim(self):
        claimed = self.events['claimed-caps']['thresholds']
        for key, thr in self.events['low-t-certs']['thresholds'].items():
            self.assertLessEqual(thr, claimed[key], key)


if __name__ == '__main__':
    unittest.main()
