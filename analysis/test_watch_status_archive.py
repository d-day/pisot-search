"""The dashboard counts a cell kept as its own gzip file under ledger/ as done."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'muse-resume', 'pipeline'))
import watch_status as ws


class ArchivedKeys(unittest.TestCase):
    def setUp(self):
        self.root = os.path.join(tempfile.mkdtemp(), 'ledger')

    def touch(self, *parts):
        path = os.path.join(self.root, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, 'wb').close()

    def test_a_file_name_gives_the_cell(self):
        self.touch('t14', 'B_14_d1_L5.json.gz')
        self.touch('t13', 'A_13_d0_L8.json.gz')
        self.assertEqual(ws.archived_keys(self.root), {('B', 14, 1, 5), ('A', 13, 0, 8)})

    def test_other_files_and_folders_are_ignored(self):
        self.touch('t14', 'B_14_d1_L5.json.gz.tmp')
        self.touch('t14', 'notes.txt')
        self.touch('t14', 'C_14_d1_L5.json.gz')       # not case A or B
        self.touch('t14', 'B_14_d2_L5.json.gz')       # delta is 0 or 1
        self.touch('other', 'B_14_d1_L6.json.gz')     # folder is not t<number>
        self.assertEqual(ws.archived_keys(self.root), set())

    def test_no_archive_folder_gives_nothing(self):
        self.assertEqual(ws.archived_keys(os.path.join(self.root, 'missing')), set())

    def test_the_committed_archive_is_read_by_default(self):
        got = ws.archived_keys()
        self.assertIn(('B', 13, 1, 5), got)
        # B14.1.5's file (PR #579) is reference-only since 2026-12-31 (ledger/reference_only.json): not done
        self.assertNotIn(('B', 14, 1, 5), got)
        self.assertTrue(all(len(k) == 4 and isinstance(k[1], int) for k in got))


if __name__ == '__main__':
    unittest.main()
