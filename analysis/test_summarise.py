"""gen/summarise.py reads a node's result either as a folder (what `job.py results` copies) or as the bundle
file the old ops/small.sh made, and gives the same summary for both.

  python3 -m unittest analysis.test_summarise -v

The bundle below is written out by hand in the format small.sh printed (tables and level-2 tables reduced to
what the picture needs, claims and logs as text), and the folder holds the same data as the node's own files.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SUMMARISE = os.path.join(HERE, 'root_coordinate_cuts', 'gen', 'summarise.py')

RECHECK_LOG = ('root claims: 3 checked, 0 uncovered\n'
               'certificates: 120 checked, 0 failed\n'
               'wall 40 s, CPU 900 s on 30 processes\n'
               'RESULT: all certificates passed, all claims covered\n')
CLAIMS = '{"claim": 1}\n{"claim": 2}\n{"claim": 3}\n'

# The files as a node holds them.
RAW_TABLE = {'7 A0': {'old': [1, 2, 3, 4], 'new': [3], 'pairs_old': 12, 'pairs_new': 2, 'not_finished': [],
                      'per_mask': {'0': [3], '1': []}}}
RAW_FULL = {'7 A0': {'old': [1, 2, 3, 4, 5], 'new': [3], 'pairs_old': 14, 'pairs_new': 2, 'not_finished': []}}
RAW_OLD = {'7 A0': {'old': [1, 2, 3, 4], 'new': [3, 4], 'pairs_old': 12, 'pairs_new': 5, 'not_finished': [], 'per_mask': {'0': [3, 4]}}}
RAW_TABLE_15 = {'9 B1': {'old': [5, 6], 'new': [], 'pairs_old': 4, 'pairs_new': 0}}
RAW_L2 = [{'L': 7, 'case': 'A0', 'mask': 0, 'A1': 3, 'admissible': 40, 'surviving': [1, 2], 'note': 'x', 'extra': 'dropped'}]

# The same, as small.sh reduced them.
BUNDLE = {
    'tables': {
        'out/root/table_t14.json': {'7 A0': {'old': 4, 'new': [3], 'pairs_old': 12, 'pairs_new': 2, 'not_finished': [],
                                              'per_mask': {'0': [3]}}},
        'out/root_t15/table_t15.json': {'9 B1': {'old': 2, 'new': [], 'pairs_old': 4, 'pairs_new': 0, 'not_finished': [],
                                                 'per_mask': {}}},
        'logs/table_t14_full.json': {'7 A0': {'old': 5, 'new': [3], 'pairs_old': 14, 'pairs_new': 2, 'not_finished': [],
                                               'per_mask': {}}},
        'logs/table_t14_old.json': {'7 A0': {'old': 4, 'new': [3, 4], 'pairs_old': 12, 'pairs_new': 5, 'not_finished': [],
                                             'per_mask': {'0': [3, 4]}}},
    },
    'l2': {'out/root/table_l2_t14.json': [{'L': 7, 'case': 'A0', 'mask': 0, 'A1': 3, 'admissible': 40, 'left': 2, 'note': 'x'}]},
    'logs': {'logs/recheck_t14.log': RECHECK_LOG},
    'claims': {'out/root/claims_t14.jsonl': CLAIMS},
}


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', newline='\n') as f:
        f.write(text if isinstance(text, str) else json.dumps(text))


def make_folder(root, nested=True):
    """A folder of results as `job.py results` copies it: with out/ (as on a node), or with root* directly in it."""
    base = os.path.join(root, 'out') if nested else root
    write(os.path.join(base, 'root', 'table_t14.json'), RAW_TABLE)
    write(os.path.join(base, 'root', 'table_l2_t14.json'), RAW_L2)
    write(os.path.join(base, 'root', 'claims_t14.jsonl'), CLAIMS)
    write(os.path.join(base, 'root_t15', 'table_t15.json'), RAW_TABLE_15)
    write(os.path.join(base, 'root', 'x1.jsonl'), '{"certificate": 1}\n')           # certificates are never read
    write(os.path.join(root, 'logs', 'recheck_t14.log'), RECHECK_LOG)
    write(os.path.join(root, 'logs', 'table_t14_full.json'), RAW_FULL)
    write(os.path.join(root, 'logs', 'table_t14_old.json'), RAW_OLD)


class Summarise(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.t, ignore_errors=True)
        self.n = 0

    def run_summarise(self, fetched):
        self.n += 1
        out = os.path.join(self.t, 'out%d' % self.n)
        p = subprocess.run([sys.executable, '-I', SUMMARISE, fetched, out], capture_output=True, text=True, check=False)
        self.assertEqual(p.returncode, 0, p.stderr)
        with open(os.path.join(out, 'summary.json')) as f:
            return json.load(f), out, p.stdout

    def fetched(self, **nodes):
        """A FETCHED_DIR: a folder for each node given as a folder, a NODE.json for each bundle."""
        d = tempfile.mkdtemp(dir=self.t)
        for name, what in nodes.items():
            if isinstance(what, dict):
                write(os.path.join(d, name + '.json'), what)
            else:
                make_folder(os.path.join(d, name), nested=(what == 'nested'))
        return d

    def tree(self, out, node):
        files = {}
        for root, _, names in os.walk(os.path.join(out, node)):
            for n in names:
                with open(os.path.join(root, n), newline='') as f:
                    files[os.path.relpath(os.path.join(root, n), out).replace(os.sep, '/')] = f.read()
        return files

    def test_a_folder_and_a_bundle_give_the_same_summary_and_files(self):
        from_bundle, out_b, text_b = self.run_summarise(self.fetched(n1=BUNDLE))
        for layout in ('nested', 'flat'):
            with self.subTest(layout=layout):
                from_folder, out_f, text_f = self.run_summarise(self.fetched(n1=layout))
                self.assertEqual(from_folder, from_bundle)
                self.assertEqual(text_f, text_b)
                self.assertEqual(self.tree(out_f, 'n1'), self.tree(out_b, 'n1'))

    def test_the_summary_says_what_the_checker_printed(self):
        s, _, _ = self.run_summarise(self.fetched(n1='nested'))
        square = s['squares']['14']['A0']['7']
        self.assertEqual((square['a1_before'], square['a1_after'], square['branches_after'], square['checked']), (5, 1, 2, True))
        self.assertEqual(s['squares']['15']['B1']['9']['a1_after'], 0)
        self.assertEqual(s['squares']['15']['B1']['9']['checked'], False)       # no re-check log for t = 15
        self.assertEqual((square['baseline_branches'], square['left_of_baseline_branches']), (12, 5))
        self.assertEqual(s['level2']['n1 t=14'][0]['left'], 2)

    def test_certificate_files_are_not_read_and_not_copied(self):
        _, out, _ = self.run_summarise(self.fetched(n1='nested'))
        self.assertNotIn('x1.jsonl', ' '.join(self.tree(out, 'n1')))

    def test_folders_and_bundles_can_be_mixed_and_each_is_a_node(self):
        s, out, _ = self.run_summarise(self.fetched(a=BUNDLE, b='nested'))
        self.assertEqual({c['node'] for c in s['checks']}, {'a', 'b'})
        self.assertTrue(os.path.isdir(os.path.join(out, 'a')) and os.path.isdir(os.path.join(out, 'b')))

    def test_a_folder_with_no_results_is_left_out(self):
        d = self.fetched(n1='nested')
        os.makedirs(os.path.join(d, 'empty'))
        s, out, _ = self.run_summarise(d)
        self.assertEqual({c['node'] for c in s['checks']}, {'n1'})
        self.assertFalse(os.path.exists(os.path.join(out, 'empty')))

    def test_a_log_over_400_kb_is_cut_to_its_last_60000_characters(self):
        d = self.fetched(n1='nested')
        write(os.path.join(d, 'n1', 'logs', 'big.log'), 'A' * 400000 + 'END\n')
        _, out, _ = self.run_summarise(d)
        text = self.tree(out, 'n1')['n1/big.log']
        self.assertEqual((len(text), text.endswith('END\n')), (60000, True))


if __name__ == '__main__':
    unittest.main()
