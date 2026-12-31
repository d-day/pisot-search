"""Tests for the Cutboard A/B differential (docs/sampler.html, samples library).

The page's A/B functions are plain functions between marker comments; they run
here in node on the shipped samples. Those tests are skipped, and say so,
where node is missing.
"""
import json
import os
import re
import shutil
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.environ.get('PISOT_REPO') or os.path.dirname(HERE)
PAGE = os.path.join(REPO, 'docs', 'sampler.html')
INDEX = os.path.join(REPO, 'docs', 'samples', 'index.json')


def in_node(expression):
    """The JSON of an expression evaluated with the page's A/B functions,
    the shipped index, and both shipped samples as A and B."""
    with open(PAGE, encoding='utf-8') as f:
        page = f.read()
    blocks = []
    for name in ('RUN-COMPARE', 'AB'):
        m = re.search(r'// %s-BEGIN.*?\n(.*?)// %s-END' % (name, name), page, re.S)
        blocks.append(m.group(1))
    code = '\n'.join(blocks) + """
const fs=require("fs"), path=require("path");
const INDEX=JSON.parse(fs.readFileSync(process.argv[1],"utf8"));
const load=id=>JSON.parse(fs.readFileSync(path.join(path.dirname(process.argv[1]),
  INDEX.find(e=>e.id===id).file),"utf8"));
const A=load(pickDefaults(INDEX).a), B=load(pickDefaults(INDEX).b);
console.log(JSON.stringify(%s));
""" % expression
    p = subprocess.run(['node', '-e', code, INDEX], capture_output=True, text=True, check=False, timeout=60)
    if p.returncode:
        raise AssertionError(p.stderr)
    return json.loads(p.stdout)


class Page(unittest.TestCase):
    def setUp(self):
        with open(PAGE, encoding='utf-8') as f:
            self.page = f.read()

    def test_modes_and_stubs(self):
        for token in ('data-mode="overall"', 'data-mode="diff"', 'Overall · A', 'A/B diff',
                      'Coverage', 'Audit ↻', 'Frontier', 'Excluded why'):
            self.assertIn(token, self.page)

    def test_fetches_library_and_exact_not_embedded(self):
        for token in ('fetchJson("sampler_data.json")', 'fetchJson("samples/index.json")',
                      'fetchJson("certified_exact.json")', '"samples/"+e.file'):
            self.assertIn(token, self.page)
        self.assertNotIn('2026-12-29-fleet-20000', self.page)

    def test_shareable_url_params(self):
        for token in ('params.get("a")', 'params.get("b")', 'params.get("mode")',
                      'new URLSearchParams({a:idA,b:idB,mode:mode})'):
            self.assertIn(token, self.page)

    def test_anchored_grid_and_top_slot(self):
        self.assertIn('.topslot{height:28px;min-height:28px;max-height:28px', self.page)
        self.assertIn('for(let t=8;t<=17;t++)', self.page)

    def test_exact_overlay_caveat_is_on_the_page(self):
        self.assertIn('exact ≠ sampled quantity', self.page)
        self.assertIn('◆ exact certified', self.page)


@unittest.skipUnless(shutil.which('node'), 'node is missing; the page functions were not run')
class ABFunctions(unittest.TestCase):
    def test_defaults_are_pinned_baseline_and_latest(self):
        with open(INDEX, encoding='utf-8') as f:
            index = json.load(f)
        pinned = [e['id'] for e in index if e.get('pinned_baseline')]
        out = in_node('pickDefaults(INDEX)')
        if pinned:
            self.assertEqual(out['a'], pinned[0])
        self.assertEqual(out['b'], in_node('sortSamplesNewest(INDEX)[0].id'))

    def test_picker_is_newest_first(self):
        dates = in_node('sortSamplesNewest(INDEX).map(e=>e.date)')
        self.assertEqual(dates, sorted(dates, reverse=True))

    def test_quadrant_diff_falls_back_to_cell_when_split_missing(self):
        # 2026-12-29-fleet-20000 recorded no quadrant split: every quadrant must
        # report the cell delta, labelled source "cell", sigma from rel_se.
        out = in_node(
            '(() => { const F=load("2026-12-29-fleet-20000");'
            ' return QUADRANTS.map(q=>quadrantDiff(cellOfRun(A,14,7),cellOfRun(F,14,7),q)); })()'
        )
        cell = in_node('compareCell(cellOfRun(A,14,7),cellOfRun(load("2026-12-29-fleet-20000"),14,7))')
        for d in out:
            self.assertEqual(d['source'], 'cell')
            self.assertEqual(d['sigma'], 'cell rel_se')
            self.assertAlmostEqual(d['d'], cell['d'], places=9)
            self.assertAlmostEqual(d['sd'], cell['sd'], places=9)

    def test_quadrant_diff_uses_quadrants_when_both_recorded(self):
        out = in_node('quadrantDiff({log10:10,rel_se:0.05,quadrants:{B1:9.5}},'
                      '{log10:10,rel_se:0.05,quadrants:{B1:9.0}},"B1")')
        self.assertEqual(out['source'], 'quadrant')
        self.assertAlmostEqual(out['d'], -0.5)
        self.assertFalse(out['noise'])

    def test_unsampled_quadrant_diff_is_null(self):
        self.assertIsNone(in_node('quadrantDiff(cellOfRun(A,8,2),cellOfRun(B,8,2),"A0")'))

    def test_diff_colour_hatches_noise_and_diverges(self):
        out = in_node('[diffColor(0.01,true),diffColor(-0.3,false),diffColor(0.3,false)]')
        self.assertIn('repeating-linear-gradient', out[0])
        self.assertIn('46,230,168', out[1])    # green: B smaller
        self.assertIn('248,113,113', out[2])   # red: B bigger

    def test_settings_delta_names_what_changed(self):
        out = in_node('settingsDelta(A.metadata,B.metadata)')
        joined = ' · '.join(out['lines'])
        self.assertIn('paths/slice', joined)
        # Both shipped samples record settings {}: the calibration case.
        self.assertTrue(out['sameSettings'])

    def test_settings_delta_detects_a_real_change(self):
        out = in_node('settingsDelta({settings:{X:"1"},paths_per_slice:10},'
                      '{settings:{X:"0"},paths_per_slice:10})')
        self.assertFalse(out['sameSettings'])
        self.assertIn('X: 1 → 0', out['lines'])

    def test_shrink_ab_only_where_shadow_measured(self):
        out = in_node('[shrinkAB({name:"Cube-pair"},A,B),shrinkAB({name:"Energy-LP + Toeplitz"},A,B)]')
        self.assertAlmostEqual(out[0]['a'], 0.745, places=3)
        self.assertIsNone(out[0]['b'])          # B recorded no shadow cuts
        self.assertEqual(out[1], {'a': None, 'b': None, 'key': None})


if __name__ == '__main__':
    unittest.main()
