"""Tests for the list of sampler runs the Cutboard page compares (docs/sampler_runs.json, analysis/sampler_runs.py,
and the comparison panel of docs/sampler.html).

The page's comparison functions are plain functions between two marker comments; they run here in node on
the shipped runs. Those tests are skipped, and say so, where node is missing.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.environ.get('PISOT_REPO') or os.path.dirname(HERE)
sys.path.insert(0, HERE)
import sampler_runs as SR  # noqa: E402

PAGE = os.path.join(REPO, 'docs', 'sampler.html')
RUNS = os.path.join(REPO, 'docs', 'sampler_runs.json')
DATA = os.path.join(REPO, 'docs', 'sampler_data.json')


def shipped():
    with open(RUNS, encoding='utf-8') as f:
        return json.load(f)


def data_with(cells, **sounding):
    return {'cells': cells, 'sounding': dict({'generated': '2026-12-30 sounding-job', 'where': 'fleet', 'paths': 100,
                                             'paths_per_slice': 10, 'wall_sec': 5}, **sounding)}


SAMPLED = {'t': 14, 'L': 2, 'sampled_log10': 8.0, 'sampled_rel_se': 0.05, 'paths': 1000, 'state': 'ready'}
UNSAMPLED = {'t': 8, 'L': 2, 'state': 'measured'}


class ShippedFile(unittest.TestCase):
    def test_it_is_valid(self):
        self.assertEqual(SR.problems(shipped()), [])

    def test_it_lists_the_two_first_runs_in_order(self):
        self.assertEqual([r['id'] for r in shipped()['runs']][:2], ['sampler-1', 'sampler-2'])

    def test_each_run_has_the_same_cells(self):
        keys = [[(c['t'], c['L']) for c in r['cells']] for r in shipped()['runs']]
        self.assertTrue(all(k == keys[0] for k in keys))
        self.assertEqual(len(keys[0]), 28)

    def test_a_longer_run_has_ten_times_the_paths_per_cell(self):
        a, b = shipped()['runs'][:2]
        self.assertEqual(b['paths_per_slice'], 10 * a['paths_per_slice'])
        self.assertEqual(b['paths'], 10 * a['paths'])

    def test_the_first_run_is_what_the_cutboard_holds(self):
        """sampler-1 is what docs/sampler_data.json was filled from; a change to one without the other is noticed."""
        with open(DATA, encoding='utf-8') as f:
            data = json.load(f)
        if data['sounding'].get('job') != 'sampler-1':
            self.skipTest('the Cutboard now holds another run')
        self.assertEqual(SR.cells_of(data), shipped()['runs'][0]['cells'])


class Adding(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, 'runs.json')
        self.addCleanup(shutil.rmtree, self.dir, True)

    def run_of(self, run_id='x-1', cells=(SAMPLED, UNSAMPLED), **kw):
        return SR.run_from(data_with(list(cells)), run_id, **kw)

    def test_only_sampled_cells_are_kept(self):
        run = self.run_of()
        self.assertEqual(run['cells'], [{'t': 14, 'L': 2, 'log10': 8.0, 'rel_se': 0.05, 'paths': 1000}])
        self.assertEqual((run['date'], run['label'], run['where']), ('2026-12-30', 'x-1', 'fleet'))

    def test_a_file_with_no_sampled_cell_is_refused(self):
        with self.assertRaises(ValueError):
            self.run_of(cells=[UNSAMPLED])

    def test_a_bad_id_is_refused(self):
        for bad in ('', 'a b', '../x', '-x'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.run_of(bad)

    def test_add_makes_the_file_and_is_read_back(self):
        SR.add(self.path, self.run_of())
        self.assertEqual(SR.problems(SR.load(self.path)), [])
        self.assertEqual(SR.load(self.path)['runs'][0]['id'], 'x-1')

    def test_a_second_run_with_the_same_id_needs_replace(self):
        SR.add(self.path, self.run_of())
        with self.assertRaises(ValueError):
            SR.add(self.path, self.run_of())
        doc = SR.add(self.path, self.run_of(label='again'), replace=True)
        self.assertEqual([r['label'] for r in doc['runs']], ['again'])

    def test_a_bad_file_is_never_written(self):
        run = self.run_of()
        run['paths'] = 0
        with self.assertRaises(ValueError):
            SR.add(self.path, run)
        self.assertFalse(os.path.exists(self.path))

    def test_the_problems_name_what_is_wrong(self):
        run = self.run_of()
        run['cells'] = run['cells'] * 2
        self.assertTrue(any('twice' in p for p in SR.problems({'runs': [run]})))
        self.assertTrue(any('same id' in p for p in SR.problems({'runs': [self.run_of(), self.run_of()]})))
        self.assertTrue(SR.problems({'runs': []}))

    def test_the_command_line_adds_and_checks(self):
        src = os.path.join(self.dir, 'in.json')
        with open(src, 'w') as f:
            json.dump(data_with([SAMPLED]), f)
        self.assertEqual(SR.main(['add', 'cli-1', '--data', src, '--runs', self.path, '--where', 'fleet: n1']), 0)
        self.assertEqual(SR.load(self.path)['runs'][0]['where'], 'fleet: n1')
        self.assertEqual(SR.main(['check', '--runs', self.path]), 0)
        self.assertEqual(SR.main(['add', 'cli-1', '--data', src, '--runs', self.path]), 2)      # a repeat is refused


class Page(unittest.TestCase):
    def setUp(self):
        with open(PAGE, encoding='utf-8') as f:
            self.page = f.read()

    def test_the_page_picks_a_and_b_from_the_sample_library(self):
        # The A/B picker over docs/samples/ superseded the sampler_runs
        # compare panel; the compare functions below are still the page's.
        for token in ('id="samples"', 'fetchJson("samples/index.json")',
                      'RUN-COMPARE-BEGIN', 'RUN-COMPARE-END'):
            self.assertIn(token, self.page)

    def test_a_failed_load_does_not_stop_the_page_silently(self):
        self.assertIn('data failed to load', self.page)
        self.assertIn('fetchJson("sampler_data.json")', self.page)

    def test_the_runs_are_fetched_not_embedded(self):
        self.assertNotIn('"sampler-2"', self.page)


def in_node(expression):
    """The JSON of an expression evaluated with the page's comparison functions and the shipped runs."""
    with open(PAGE, encoding='utf-8') as f:
        page = f.read()
    m = re.search(r'// RUN-COMPARE-BEGIN.*?\n(.*?)// RUN-COMPARE-END', page, re.S)
    code = m.group(1) + '\nconst RUNS = JSON.parse(require("fs").readFileSync(process.argv[1], "utf8")).runs;\n' \
        'console.log(JSON.stringify(' + expression + '));\n'
    p = subprocess.run(['node', '-e', code, RUNS], capture_output=True, text=True, check=False, timeout=60)
    if p.returncode:
        raise AssertionError(p.stderr)
    return json.loads(p.stdout)


@unittest.skipUnless(shutil.which('node'), 'node is missing; the page functions were not run')
class CompareFunctions(unittest.TestCase):
    def test_two_cells_that_differ_by_more_than_two_sd_do_not_agree(self):
        out = in_node('[compareCell({log10:10,rel_se:0.05},{log10:10.02,rel_se:0.05}),'
                      'compareCell({log10:10,rel_se:0.05},{log10:10.5,rel_se:0.05})]')
        self.assertTrue(out[0]['agree'])
        self.assertFalse(out[1]['agree'])
        self.assertAlmostEqual(out[0]['sd'], (0.05 * 2 ** 0.5) / 2.302585, places=5)

    def test_the_row_total_adds_the_cells_and_their_errors(self):
        out = in_node('rowTotal(RUNS[0], 14)')
        a = [c for c in shipped()['runs'][0]['cells'] if c['t'] == 14]
        total = sum(10 ** c['log10'] for c in a)
        sd = sum((10 ** c['log10'] * c['rel_se']) ** 2 for c in a) ** 0.5
        self.assertAlmostEqual(out['rel_se'], sd / total, places=9)
        self.assertEqual(out['cells'], 7)

    def test_a_row_with_no_cells_gives_null(self):
        self.assertIsNone(in_node('rowTotal(RUNS[0], 99)'))

    def test_the_longer_run_has_the_smaller_median_error_and_the_runs_agree(self):
        out = in_node('compareRuns(RUNS[0], RUNS[1])')
        self.assertEqual(out['cells'], 28)
        self.assertLess(out['medianSeB'], out['medianSeA'])
        self.assertGreaterEqual(out['agree'], 24)           # at 2 SD, nearly all of 28 cells should agree

    def test_comparing_a_run_with_itself_agrees_everywhere(self):
        out = in_node('compareRuns(RUNS[0], RUNS[0])')
        self.assertEqual((out['cells'], out['agree']), (28, 28))


if __name__ == '__main__':
    unittest.main()
