"""The two Astra walks must be exactly the reviewed versions:

    python3 -m unittest discover -s analysis -p test_astra_walk_reviewed.py

analysis/astra/walk_reviewed.json is the one list of reviewed versions; the start-up check of the proof path
(muse-resume/pipeline/walk_selection.py) reads the same file. test_astra_walk_drift.py compares only the three
blocks verify_fast.py copies; this test covers every byte of both files, the rest of verify.check included.
Standard library only. Line endings are normalised as git stores them, so a Windows checkout passes too.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ASTRA = os.path.join(HERE, 'astra')
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'muse-resume', 'pipeline'))
import walk_selection as ws  # noqa: E402

FILES = ('verify.py', 'verify_fast.py')


def problems(folder):
    want = ws.reviewed(folder)
    return [f'{n} is git blob {got[0]}, the reviewed version is {want[n][0]}. {ws.REVIEW_NEEDED}'
            for n in FILES for got in [ws.file_ids(os.path.join(folder, n))] if got != want[n]]


class Reviewed(unittest.TestCase):
    def test_both_walks_are_the_reviewed_versions(self):
        self.assertEqual(problems(ASTRA), [])

    def copy(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        for n in FILES + (ws.REVIEWED,):
            shutil.copy(os.path.join(ASTRA, n), d)
        return d

    def edit(self, path, old, new):
        with open(path, 'rb') as f:
            data = f.read()
        self.assertIn(old, data)
        with open(path, 'wb') as f:
            f.write(data.replace(old, new))

    def test_a_change_outside_the_copied_blocks_fails_and_says_what_to_do(self):
        d = self.copy()
        self.edit(os.path.join(d, 'verify.py'), b'2**48', b'2**47')      # the determinant test: no drift guard
        got = problems(d)
        self.assertEqual(len(got), 1)
        for text in ('verify.py', 'math-fable or ASTRA', 'analysis/astra/walk_reviewed.json'):
            self.assertIn(text, got[0])

    def test_line_endings_do_not_matter(self):
        d = self.copy()
        for n in FILES:
            p = os.path.join(d, n)
            with open(p, 'rb') as f:
                lf = f.read().replace(b'\r\n', b'\n')
            for data in (lf, lf.replace(b'\n', b'\r\n')):
                with open(p, 'wb') as f:
                    f.write(data)
                self.assertEqual(problems(d), [])

    def test_the_file_ids_are_gits(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        p = os.path.join(d, 'x')
        with open(p, 'wb') as f:
            f.write(b'hello\n')
        self.assertEqual(ws.file_ids(p)[0], 'ce013625030ba8dba906f756967f9e9ca394464a')     # git hash-object

    def test_the_list_holds_full_ids(self):
        with open(os.path.join(ASTRA, ws.REVIEWED), encoding='utf-8') as f:
            files = json.load(f)['files']
        self.assertEqual(set(files), set(FILES))
        for ids in files.values():
            self.assertRegex(ids['git_blob'], '^[0-9a-f]{40}$')
            self.assertRegex(ids['sha256'], '^[0-9a-f]{64}$')


if __name__ == '__main__':
    unittest.main()
