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

    def test_timeline_holds_every_event_and_progress_entry_in_date_order(self):
        ids = [x['id'] for x in self.data['timeline']]
        want = [e['id'] for e in self.data['events']] + [p['id'] for p in self.data['progress']]
        self.assertEqual(sorted(ids), sorted(want))
        by_id = {e['id']: e for e in self.data['events'] + self.data['progress']}
        dates = [by_id[i]['date'] for i in ids]
        self.assertEqual(dates, sorted(dates))

    def test_progress_is_never_an_exclusion(self):
        """Work in progress sits on blocks that no exclusion covers, except where it names them on purpose."""
        partial = next(p for p in self.data['progress'] if p['id'] == 'rc-partial')
        events = [dict(e, cellset=set(e.get('cells', ()))) for e in self.data['events']]
        for key in partial['cells']:
            t, q, L = key.split('|')
            self.assertFalse(any(lib.covers(e, int(t), q, int(L)) for e in events), key)

    def test_sweep_squares_come_from_the_snapshot(self):
        counts = {p['id']: len(p['cells']) for p in self.data['progress']}
        self.assertEqual((counts['sweep-1a'], counts['sweep-1b'], counts['sweep-2']), (22, 20, 20))
        with open(lib.SNAPSHOT, encoding='utf8') as f:
            snap = json.load(f)
        for stage in snap['stages'].values():
            self.assertRegex(stage['tip'], r'^[0-9a-f]{40}$')
            self.assertTrue(stage['files'])

    def test_cut_footprints_on_the_map(self):
        cuts = {c['id']: c for c in self.data['cuts']}
        self.assertEqual(cuts['endpoint-dual']['grid_quadrants'], 140)     # B1: 10 rows x 14 columns
        self.assertEqual(cuts['astra-moment']['grid_quadrants'], 360)      # L >= 7: 9 columns x 10 rows x 4
        self.assertEqual(cuts['cube-pair']['grid_quadrants'], 20)          # B1, t 13..17, L 4..7
        self.assertEqual(cuts['energy-bounds']['grid_quadrants'], 560)
        self.assertEqual(cuts['tp-fast']['grid_quadrants'], 0)             # no footprint recorded

    def test_cuts_the_proof_search_uses_match_the_docs_table(self):
        """CUTS_AND_EXCLUSIONS.md lists the cuts that are on by default."""
        with open(os.path.join(REPO, 'docs', 'CUTS_AND_EXCLUSIONS.md'), encoding='utf-8') as f:
            doc = f.read()
        for needle in ('Energy-LP', 'mass-moment prefix prune', 'endpoint-first', 'endpoint-dual',
                       'forced Q(1) = 0', 'Integer-lattice tail', 'ASTRA exact verifier', 'walk'):
            self.assertIn(needle, doc)
        on = {c['id'] for c in self.data['cuts'] if c['on']}
        listed = {'energy-bounds', 'leaf-disc', 'astra-moment', 'endpoint-first', 'endpoint-dual',
                  'phi3', 'lattice-tail', 'astra-exact', 'walk-leftovers'}
        unlisted = {c['id'] for c in self.data['cuts'] if c['status'] == 'unlisted'}
        self.assertEqual(unlisted, {'exact-tree-prunes', 'leaf-factored', 'parity-b0', 'stage2-filters', 'lll-certifier'})
        self.assertEqual(on, listed | unlisted)       # everything not on the review list is on, and nothing else is

    def test_the_dashboard_links_to_the_explorer_twice(self):
        with open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
            html = f.read()
        self.assertEqual(html.count('href="exclusion_library.html"'), 2)
        self.assertTrue(os.path.exists(os.path.join(REPO, 'docs', 'exclusion_library.html')))


    def test_cell_buttons_pass_L_through_a_lowercase_data_attribute(self):
        # HTML lowercases attribute names, so dataset.L is undefined and the detail panel read L = NaN.
        with open(os.path.join(HERE, 'exclusion_library', 'template.html'), encoding='utf-8') as f:
            html = f.read()
        self.assertNotIn('dataset.L', html)
        self.assertNotIn('data-L=', html)
        self.assertIn('data-l="${L}"', html)
        self.assertIn('+b.dataset.l', html)


    def test_cut_scope_says_whether_a_map_is_worth_drawing(self):
        scope = {c['id']: c['scope'] for c in self.data['cuts']}
        self.assertEqual({k for k, v in scope.items() if v == 'subset'},
                         {'astra-moment', 'endpoint-first', 'endpoint-dual', 'phi3', 'parity-b0', 'cube-pair', 'exact-leaf-rc'})
        self.assertEqual({k for k, v in scope.items() if v == 'unrecorded'}, {'tp-fast', 'astra-walk', 'claude-pruning'})
        for c in self.data['cuts']:
            if c['scope'] == 'subset':
                self.assertTrue(0 < c['grid_quadrants'] < 560, c['id'])
            elif c['scope'] == 'everywhere':
                self.assertEqual(c['grid_quadrants'], 560, c['id'])

    def test_a_square_outside_the_search_is_never_drawn_as_proposed(self):
        # 17|A1|11 is degree 38; the root-coordinate run covers it, but the search stops at 37.
        rc = next(e for e in self.data['events'] if e['id'] == 'root-coord')
        self.assertNotIn('17|A1|11', rc['cells'])
        for key in rc['cells']:
            t, q, _ = key.split('|')
            self.assertLessEqual(lib.degree_d(q[0], int(t), int(q[1])), lib.D_MAX, key)

    def test_the_sweep_snapshot_names_every_shard_file_of_its_branch(self):
        with open(lib.SNAPSHOT, encoding='utf-8') as f:
            snap = json.load(f)
        for stage, data in snap['stages'].items():
            self.assertRegex(data['tip'], r'^[0-9a-f]{40}$')
            self.assertTrue(data['files'], stage)


if __name__ == '__main__':
    unittest.main()
