"""The exclusion library says what the repository's own tables say.

    python3 analysis/test_exclusion_library.py
"""
import html as htmllib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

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
        self.assertEqual(self.events['root-coord']['grid_new_quadrants'], 20)   # "20 quadrants"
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
        self.assertEqual(cuts['tp-fast']['grid_quadrants'], 560)           # the tail penalty of A.6: every non-RAW mode
        self.assertEqual(cuts['mirror-pairs']['grid_quadrants'], 112)      # t = 14 and 15, all four cases, L = 2..15
        self.assertEqual(cuts['extended-case-a-walk']['grid_quadrants'], 280)   # case A only

    def test_cuts_the_proof_search_uses_match_the_docs_table(self):
        """CUTS_AND_EXCLUSIONS.md lists the cuts that are on by default."""
        with open(os.path.join(REPO, 'docs', 'CUTS_AND_EXCLUSIONS.md'), encoding='utf-8') as f:
            doc = f.read()
        for needle in ('Energy-LP', 'mass-moment prefix prune', 'endpoint-first', 'endpoint-dual',
                       'forced Q(1) = 0', 'Integer-lattice tail', 'ASTRA exact verifier', 'walk',
                       'Cube-pair cut', 'Double-precision tail penalty'):
            self.assertIn(needle, doc)
        on = {c['id'] for c in self.data['cuts'] if c['on']}
        listed = {'energy-bounds', 'leaf-disc', 'astra-moment', 'endpoint-first', 'endpoint-dual',
                  'phi3', 'lattice-tail', 'exact-tree-prunes', 'leaf-factored', 'parity-b0',
                  'shared-a1b0', 'astra-exact', 'walk-leftovers', 'stage2-filters', 'lll-certifier',
                  'cube-pair', 'tp-fast'}       # the last two became defaults at ENUM_Q_VERSION = 2 (PR #643)
        unlisted = {c['id'] for c in self.data['cuts'] if c['status'] == 'unlisted'}
        self.assertEqual(unlisted, set())
        self.assertEqual(on, listed)                  # every active production cut is on docs/FABLE_REVIEW.md

    def test_every_item_of_the_review_list_is_in_the_library_or_left_out_on_purpose(self):
        """Section A items 1..19 and every row of section B of docs/FABLE_REVIEW.md have an entry, or a reason."""
        with open(os.path.join(REPO, 'docs', 'FABLE_REVIEW.md'), encoding='utf-8') as f:
            doc = f.read()
        a = doc.split('## A. Already used', 1)[1].split('## B. Proposed', 1)[0]
        b = doc.split('## B. Proposed', 1)[1].split('Details for Section B', 1)[0]
        have = {item for kind in ('events', 'progress', 'cuts', 'left_out') for e in self.data[kind] for item in e['review_items']}
        numbers = re.findall(r'^### (\d+)\. ', a, re.M)
        self.assertEqual(numbers, [str(n) for n in range(1, 20)], 'section A changed shape')
        for n in numbers:
            self.assertIn('A.' + n, have, f'item A.{n} of docs/FABLE_REVIEW.md is in no entry of the library')
        rows = [re.sub(r'[*`]', '', line.split('|')[1]).strip() for line in b.splitlines()
                if line.startswith('| ') and not line.startswith('| Item') and not line.startswith('|---')]
        self.assertGreaterEqual(len(rows), 9)
        for row in rows:
            self.assertTrue(any(row.startswith(item[2:]) or item[2:] in row for item in have if item.startswith('B.')),
                            f'row "{row}" of section B is in no entry of the library')

    def test_every_entry_says_which_review_items_it_stands_for(self):
        for kind in ('events', 'progress', 'cuts', 'left_out'):
            for e in self.data[kind]:
                self.assertIsInstance(e['review_items'], list, e['id'])

    def test_every_card_has_a_picture_of_the_grid(self):
        """Open the page in a browser: each exclusion, piece of work and cut has a small map, and the three kinds are all there."""
        exe = IntroPage._find_browser()
        if not exe:
            self.skipTest('no Chrome, Chromium or Edge is installed')
        want = len(self.data['events']) + len(self.data['progress']) + len(self.data['cuts'])
        probe = ('<script>(function(){var pre=document.createElement("pre");pre.id="probe";var o={};'
                 '["events","progress","cuts"].forEach(function(k){o[k]=document.querySelectorAll("#"+k+" article").length;'
                 'o[k+"_maps"]=document.querySelectorAll("#"+k+" article svg.mini").length;});'
                 'o.cert=document.querySelectorAll("#cert article svg.mini").length;'
                 'o.left=document.querySelectorAll("#left .lo").length;pre.textContent=JSON.stringify(o);document.body.appendChild(pre);})();</script></body>')
        with open(os.path.join(REPO, 'docs', 'exclusion_library.html'), encoding='utf-8') as f:
            page = f.read().replace('</body>', probe)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'probe.html'
            path.write_text(page, encoding='utf-8')
            r = subprocess.run([exe, '--headless=new', '--disable-gpu', '--no-sandbox', '--virtual-time-budget=4000',
                                '--user-data-dir=' + str(Path(tmp) / 'profile'), '--dump-dom', path.as_uri()],
                               capture_output=True, timeout=120)
        found = re.search(r'<pre id="probe">(.*?)</pre>', r.stdout.decode('utf-8', 'replace'), re.S)
        self.assertTrue(found, 'the browser did not run the page script: ' + r.stderr.decode('utf-8', 'replace')[-400:])
        got = json.loads(htmllib.unescape(found.group(1)))
        for kind in ('events', 'progress', 'cuts'):
            self.assertEqual(got[kind], len(self.data[kind]), kind)
            self.assertEqual(got[kind + '_maps'], got[kind], f'a card of {kind} has no map')
        self.assertEqual(sum(got[k + '_maps'] for k in ('events', 'progress', 'cuts')), want)
        self.assertEqual(got['left'], len(self.data['left_out']))
        self.assertEqual(got['cert'], 1, 'the certified rows card has no map')

    def test_certified_rows_are_the_files_rows_and_the_layer_is_off_and_under_by_default(self):
        cert = self.data['certified']
        with open(os.path.join(REPO, 'docs', 'certified_rows.json'), encoding='utf-8') as f:
            doc = json.load(f)
        self.assertEqual([r['t'] for r in cert['rows']], [r['t'] for r in doc['certified']])
        self.assertEqual([r['t'] for r in cert['not_certified']], [r['t'] for r in doc['not_certified']])
        for r, d in zip(cert['rows'], doc['certified']):
            self.assertEqual((r['cells'], r['survivors'], r['found']), (d['cells'], d['survivors'], d['found']))
        for quote in cert['caveat_quote']:          # the two cells the file itself says are not run again
            self.assertIn(quote, doc['scope'])
        self.assertEqual({(c['t'], c['q'], c['L']) for c in cert['caveats']}, {(13, 'B1', 7), (13, 'B1', 8)})
        with open(os.path.join(HERE, 'exclusion_library', 'template.html'), encoding='utf-8') as f:
            tpl = f.read()
        self.assertIn('cert: false, certTop: false', tpl)    # off, and under the exclusions, until asked
        self.assertNotIn('certified-rows', [o['id'] for o in self.data['left_out']])

    def test_the_dashboard_links_to_the_explorer_from_the_header_icon_only(self):
        # The ⊘ header icon is the one dashboard link to the explorer.
        with open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
            html = f.read()
        self.assertEqual(html.count('href="exclusion_library.html"'), 1)
        self.assertRegex(html, r'class="tab-btn icon-tab excl" href="exclusion_library.html"[^>]*aria-label="Exclusion explorer">⊘</a>')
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
                         {'astra-moment', 'endpoint-first', 'endpoint-dual', 'phi3', 'parity-b0', 'shared-a1b0', 'cube-pair',
                          'exact-leaf-rc', 'extended-case-a-walk', 'mirror-pairs'})
        self.assertEqual({k for k, v in scope.items() if v == 'unrecorded'}, {'astra-walk', 'claude-pruning'})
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


class IntroPage(unittest.TestCase):
    """docs/intro.html, the visual introduction the dashboard links to."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(REPO, 'docs', 'intro.html'), encoding='utf-8') as f:
            cls.html = f.read()
        cls.story = lib.story()

    def test_the_dashboard_links_to_it_from_the_header_button_only(self):
        with open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
            self.assertEqual(f.read().count('href="intro.html"'), 1)

    def test_back_and_next_sit_at_the_foot_of_a_fixed_height_stage(self):
        # the buttons must fall in the same place on every step: the stage has a minimum height tall enough for the
        # tallest step, and the pager is pushed to its foot
        self.assertRegex(self.html, r'\.stage \{[^}]*min-height:\s*\d+px')
        self.assertRegex(self.html, r'#story \{ display:flex; flex-direction:column;')
        self.assertRegex(self.html, r'\.pager \{[^}]*margin-top:auto')

    # ---- the tutorial's size and button place, measured in a real browser ----
    # The canonical size is step 3's: every step's stage is exactly as tall as step 3's, and Back and Next sit at
    # the same place on all seven. A step whose text is too long grows the stage and moves the buttons; shorten it.
    MEASURE = """<script>
(function () {
  const R = { w: innerWidth, steps: [] }, st = document.querySelector('.stage');
  const at = el => Math.round((el.getBoundingClientRect().top - st.getBoundingClientRect().top) * 2) / 2;
  R.minH = parseFloat(getComputedStyle(st).minHeight);
  for (let i = 0; i < 7; i++) {
    go(i, true);
    R.steps.push({ h: Math.round(st.getBoundingClientRect().height * 2) / 2, back: at($('back')), next: at($('next')) });
  }
  go(4, true);                                   // step 5: the first press of Next plays the advances, the second moves on
  R.label0 = $('next').textContent; $('next').click();
  R.after1 = { step: state.step, started: state.mStarted, k: state.k, label: $('next').textContent };
  $('next').click();
  R.after2 = { step: state.step };
  stopAll();
  const pre = document.createElement('pre'); pre.id = 'layout-result'; pre.textContent = JSON.stringify(R); document.body.appendChild(pre);
})();
</script></body>"""

    @staticmethod
    def _find_browser():
        for name in ('google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser', 'chrome', 'msedge'):
            found = shutil.which(name)
            if found:
                return found
        for path in (r'C:\Program Files\Google\Chrome\Application\chrome.exe',
                     r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
                     '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'):
            if os.path.exists(path):
                return path
        return None

    def _measure_in_browser(self):
        exe = self._find_browser()
        if not exe:
            self.skipTest('no Chrome, Chromium or Edge is installed')
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / 'intro_measure.html'
            page.write_text(self.html.replace('</body>', self.MEASURE).replace('max-height:70vh', 'max-height:600px'), encoding='utf-8')
            cmd = [exe, '--headless=new', '--disable-gpu', '--no-sandbox', '--hide-scrollbars', '--window-size=1280,1000',
                   '--virtual-time-budget=4000', '--user-data-dir=' + str(Path(tmp) / 'profile'), '--dump-dom', page.as_uri()]
            r = subprocess.run(cmd, capture_output=True, timeout=120)
        dom = r.stdout.decode('utf-8', 'replace')
        found = re.search(r'<pre id="layout-result">(.*?)</pre>', dom, re.S)
        self.assertTrue(found, 'the browser did not run the page script: ' + r.stderr.decode('utf-8', 'replace')[-400:])
        return json.loads(htmllib.unescape(found.group(1)))

    def test_every_step_has_step_threes_size_and_button_place(self):
        m = self._measure_in_browser()
        if m['w'] < 1160:
            self.skipTest('the browser window is narrower than the full layout (%s px)' % m['w'])
        steps = m['steps']
        canon = steps[2]                               # step 3, The grid
        self.assertEqual(canon['h'], m['minH'], "the stage's minimum height must be step 3's own height")
        for i, s in enumerate(steps, 1):
            self.assertEqual(s['h'], canon['h'], 'step %d makes the stage %spx tall, step 3 makes it %spx: shorten its text' % (i, s['h'], canon['h']))
            self.assertEqual(s['next'], canon['next'], 'Next moves on step %d' % i)
            self.assertEqual(s['back'], canon['back'], 'Back moves on step %d' % i)

    def test_on_step_5_the_first_next_plays_the_advances_and_the_second_moves_on(self):
        m = self._measure_in_browser()
        self.assertEqual(m['label0'], 'Show me the advances')
        self.assertEqual(m['after1']['step'], 4, 'the first press must stay on step 5')
        self.assertTrue(m['after1']['started'])
        self.assertGreaterEqual(m['after1']['k'], 1, 'the first press must show the first advance')
        self.assertEqual(m['after1']['label'], 'Next →')
        self.assertEqual(m['after2']['step'], 5, 'the second press moves to step 6')

    def test_the_step_5_button_is_wired_to_play_the_advances_first(self):
        self.assertIn('startsMontage: true', self.html)
        self.assertIn('nextStartsMontage()', self.html)
        self.assertIn("if (nextStartsMontage()) { montageToggle(); return; }", self.html)
        self.assertNotIn('nextLabel', self.html)

    def test_the_last_step_offers_the_dashboard_next_to_start_over(self):
        self.assertRegex(self.html, r'<a class="btn dashgo" id="dashGo" href="dashboard.html\?toured" hidden>')
        self.assertIn("$('dashGo').hidden = !last;", self.html)

    def test_the_dashboard_link_on_the_last_step_tells_the_dashboard_the_tour_was_taken(self):
        # the intro page itself keeps nothing in the browser; the dashboard records it when it sees ?toured
        self.assertIn('href="dashboard.html?toured"', self.html)
        with open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
            self.assertIn("has('toured')", f.read())

    def test_the_page_carries_the_library_and_the_story_it_was_built_from(self):
        self.assertNotIn('/*__', self.html)
        self.assertIn(json.dumps(self.story, ensure_ascii=False).replace('</', '<\\/'), self.html)
        self.assertIn(json.dumps(lib.build()['timeline'], ensure_ascii=False), self.html)

    def test_story_numbers_are_the_dashboards(self):
        rows = self.story['today']
        self.assertEqual(sorted(rows), ['12', '13', '14', '15', '16', '17'])
        for t, (lo, hi) in rows.items():
            self.assertLess(lo, hi, t)
        # each row costs more than the one above it, as the page says
        mids = [sum(rows[str(t)]) for t in range(12, 18)]
        self.assertEqual(mids, sorted(mids))
        self.assertEqual([d for _, d in self.story['degrees']], [16, 38, 72, 122, 188])
        self.assertEqual(self.story['d_max'], lib.D_MAX)
        self.assertGreater(self.story['speed_mnps'], 0)
        self.assertGreater(self.story['burn_usd_h'], 0)

    def test_the_root_caps_scale_the_t14_to_t17_rows(self):
        """The dashboard multiplies t = 15..17 by ROOT_CAP_KEEP, and t = 15 by COORD_CAP_KEEP too;
        t = 14 is sampler-direct (Cellblock already counted), so no keep factor applies. The story
        must do the same."""
        with open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
            page = f.read()
        raw = {int(t): float(a) for t, a in re.findall(r'rootKept\((\d+), ([\d.]+e\d+), 0\)', page)}
        keep = {int(t): float(a) for t, a, _ in re.findall(r'(\d+): \[([\d.]+), ([\d.]+)\]',
                                                          re.search(r'const ROOT_CAP_KEEP = \{(.*?)\};', page, re.S).group(1))}
        self.assertEqual(sorted(raw), [15, 16, 17])
        coord = {int(t): float(a) for t, a, _ in re.findall(r'(\d+): \[([\d.]+), ([\d.]+)\]',
                                                           re.search(r'const COORD_CAP_KEEP = \{(.*?)\};', page, re.S).group(1))}
        self.assertEqual(sorted(coord), [14, 15])          # root-coordinate closures in the search
        for t, nodes in raw.items():
            self.assertAlmostEqual(self.story['today'][str(t)][0] / (nodes * keep[t] * coord.get(t, 1)), 1.0, places=9)

    def test_the_roots_on_step_one_are_the_pisot_polynomials_own(self):
        roots = self.story['roots']
        self.assertEqual(sorted(roots), ['1', '2'])
        for k, degree, beta in ((1, 16, 2.015560586), (2, 38, 3.001386943)):
            r = roots[str(k)]
            self.assertEqual((r['degree'], len(r['roots'])), (degree, degree))
            self.assertAlmostEqual(r['beta'], beta, places=8)
            self.assertLess(r['inner_max'], 1)
            outside = [z for z in r['roots'] if (z[0] ** 2 + z[1] ** 2) ** 0.5 > 1]
            self.assertEqual(len(outside), 1)
            self.assertAlmostEqual(sum(z[0] for z in r['roots']), -k, delta=1e-3)  # roots are stored to 5 decimals

    def test_every_exclusion_has_a_model_and_a_plain_line(self):
        ids = [e['id'] for e in lib.build()['events']]
        for name in ('WHO', 'SIMPLE'):
            block = re.search(r'const %s = \{(.*?)\n\};' % name, self.html, re.S).group(1)
            self.assertEqual(re.findall(r"^  '([\w-]+)':", block, re.M), ids, name)

    def test_the_tour_has_seven_steps_and_no_wall_step(self):
        steps = re.search(r'const STEPS = \[(.*?)\n\];', self.html, re.S).group(1)
        self.assertEqual(len(re.findall(r"\{ name: '", steps)), 7)
        self.assertNotIn('pWall', self.html)
        self.assertIn('pDetail', self.html)
        self.assertIn('pWhy', self.html)

    def test_it_says_the_conjecture_is_a_persons_not_an_ais(self):
        self.assertIn('a person and not an AI', self.html)
        self.assertIn("<code>D(2) = 38</code> is the author's conjecture", self.html)

    def test_the_pisot_examples_on_step_one_are_pisot(self):
        """Each example's big root is the one root outside the circle, and the powers of phi land on whole numbers."""
        polys = {'Silver ratio': [1, -2, -1], 'Tribonacci number': [1, -1, -1, -1], 'Plastic number': [1, 0, -1, -1]}
        shown = re.findall(r"\{ name: '([^']+)', poly: '[^']+', big: ([\d.]+)", self.html)
        self.assertEqual(sorted(n for n, _ in shown), sorted(polys))
        for name, big in shown:
            roots = lib.poly_roots(polys[name])
            outside = [z for z in roots if abs(z) > 1]
            self.assertEqual(len(outside), 1, name)
            self.assertAlmostEqual(outside[0].real, float(big), places=4, msg=name)
        phi = (1 + 5 ** 0.5) / 2
        for n, lucas in ((5, 11), (10, 123), (20, 15127)):
            self.assertAlmostEqual(phi ** n + (1 - phi) ** n, lucas, places=6)
        self.assertEqual(len(lib.poly_roots([1, -1, -1])), 2)

    def test_the_montage_is_one_box_with_a_collection_and_next_starts_the_search(self):
        self.assertIn('id="mDex"', self.html)
        self.assertEqual(self.html.count('class="mbox"'), 1)
        self.assertNotIn('latest, found by', self.html)
        self.assertIn('Next (start the search)', self.html)
        # the collection has one slot for each model the page names
        models = re.search(r'const MODELS = \{(.*?)\n\};', self.html, re.S).group(1)
        who = re.search(r'const WHO = \{(.*?)\n\};', self.html, re.S).group(1)
        self.assertEqual(sorted(set(re.findall(r"m: '(\w+)'", who))), sorted(re.findall(r'^  (\w+): \{ name', models, re.M)))

    def test_the_grid_step_draws_the_l1_column_with_the_known_example_marked(self):
        self.assertIn('showL1: true', self.html)
        self.assertIn('star38', self.html)
        # the marked square is the one whose degree is 38 in the last row: degree = 2t + delta + (3 if A else 2)
        t = self.story['degrees'][1][1]
        self.assertEqual(t, 38)
        self.assertEqual([q for q in ('A0', 'A1', 'B0', 'B1') if 2 * 17 + int(q[1]) + (3 if q[0] == 'A' else 2) == 38], ['A1'])

    def test_it_makes_no_requests_beyond_its_own_folder(self):
        self.assertEqual(re.findall(r'fetch\(([^,)]*)', self.html), ["'certified_rows.json'"])
        self.assertNotRegex(self.html, r'(src|href)="(?!#)(https?:)?//(?!github\.com/d-day/)')
        self.assertNotIn('XMLHttpRequest', self.html)
        self.assertNotIn('localStorage', self.html)

    def test_it_keeps_the_claim_levels_the_readme_keeps(self):
        for needle in ('not yet refereed', 'draft', 'conjecture', 'second reviewer', 'not a measurement', 'units'):
            self.assertIn(needle, self.html)

    @unittest.skipUnless(shutil.which('node'), 'node is not installed')
    def test_its_script_parses(self):
        script = re.search(r'<script>([\s\S]*?)</script>', self.html).group(1)
        r = subprocess.run(['node', '--input-type=commonjs', '-e', 'new Function(require("fs").readFileSync(0, "utf8"))'],
                           input=script.encode(), capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr.decode()[-800:])


if __name__ == '__main__':
    unittest.main()
