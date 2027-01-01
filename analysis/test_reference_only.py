"""Reference-only cell files (ledger/reference_only.json): kept in git, never counted, never a blocker.

B14.1.5's record from test run e1prof-b14-1 is the first such file (Drew, 2026-12-31). These tests build a
scratch ledger with one cell kept for reference, then check that every reader leaves it out, that the
cell's rerun record goes in `<cell>.r2.json.gz`, and that CI accepts both files but not a changed one.
"""
import gzip
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
sys.path.insert(0, os.path.join(REPO, 'checks'))
import check_results  # noqa: E402
import committed_ledger  # noqa: E402
import qcache_reuse  # noqa: E402
import reconcile  # noqa: E402
import watch_status as ws  # noqa: E402

la = committed_ledger.archive()
KEY = ('B', 14, 1, 5)


def row(case='B', t=14, delta=1, L=5, statuses=('EMPTY', 'EMPTY'), origin=None):
    r = {'case': case, 't': t, 'delta': delta, 'L': L, 'd': 2 * t + delta + 2, 'Q_count': 7,
         'split': {'nodes_total': 100},
         'survivors': [{'Q': [L, -i - 3], 'A_coeffs_asc': [1], 'F0': 1.5, 'LB': 1.0, 'lll_status': s,
                        'beta': 2.5} for i, s in enumerate(statuses)]}
    if origin:
        r['origin'] = origin
    return r


class ReferenceOnly(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.main = os.path.join(self.tmp, 'q_search_results.jsonl')
        self.archive = os.path.join(self.tmp, 'ledger')
        open(self.main, 'w').close()
        self.old = row(statuses=('EMPTY',) * 3)
        self.other = row(L=6)
        for r in (self.old, self.other):
            self.assertEqual(self.add(r), 0)
        self.ref = os.path.join(self.archive, 't14', 'B_14_d1_L5.json.gz')
        self.list_reference(self.ref)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def add(self, r):
        src = os.path.join(self.tmp, 'in.json')
        with open(src, 'w') as f:
            json.dump(r, f)
        return la.add([src], self.main, self.archive, allow_no_origin=True)

    def list_reference(self, path, sha=None):
        if sha is None:
            sha = hashlib.sha256(la.read_text(path).encode('utf-8')).hexdigest()
        doc = {'files': [{'file': 't14/' + os.path.basename(path), 'line_sha256': sha, 'date': '2026-12-31',
                          'decided_by': 'Drew', 'reason': 'test'}]}
        with open(os.path.join(self.archive, committed_ledger.REFERENCE_LIST), 'w') as f:
            json.dump(doc, f)

    def test_readers_leave_it_out(self):
        others = {('B', 14, 1, 6)}
        self.assertEqual(committed_ledger.archived_keys(self.archive), others)
        self.assertEqual(la.committed_keys(self.main, self.archive), others)
        self.assertEqual({(r['case'], r['t'], r['delta'], r['L']) for r in la.iter_rows(self.main, self.archive)}, others)
        rows, cells = committed_ledger.paired_rows(self.archive)
        self.assertEqual(set(rows), others)
        self.assertEqual(set(cells), others)
        self.assertEqual([r['L'] for r in committed_ledger.compact_rows(self.archive)], [6])
        self.assertEqual([r['L'] for r in ws.archived_rows(self.archive)], [6])
        self.assertEqual(ws.archived_keys(self.archive), others)
        self.assertEqual(reconcile.Results(self.main, self.archive).read(), others)     # worker's done set
        self.assertEqual(committed_ledger.reference_files(self.archive), [os.path.normpath(self.ref)])
        self.assertEqual(la.summarize(self.archive, check=True), 0)     # its summary is still checked

    def test_rerun_goes_beside_it_and_counts(self):
        self.assertTrue(la.archive_path(KEY, self.archive).endswith('B_14_d1_L5.r2.json.gz'))
        new = row(statuses=('EMPTY', 'EMPTY'))
        self.assertEqual(self.add(new), 0)
        self.assertEqual(committed_ledger.archived_keys(self.archive), {KEY, ('B', 14, 1, 6)})
        rows, cells = committed_ledger.paired_rows(self.archive)
        self.assertTrue(cells[KEY].endswith('B_14_d1_L5.r2.json.gz'))
        self.assertEqual(rows[KEY]['n_surv'], 2)
        got = [r for r in la.iter_rows(self.main, self.archive) if r['L'] == 5]
        self.assertEqual(got, [new])                                   # one record, the rerun's
        self.assertEqual(self.add(new), 0)                             # adding again: already archived
        # CI: both files are fine, the old one is not counted, nothing is archived twice
        problems, n = check_results.check_archive({}, self.archive)
        self.assertEqual(problems, [])
        self.assertEqual(n, 2)

    def test_ci_refuses_a_changed_or_missing_reference_file(self):
        self.list_reference(self.ref, sha='0' * 64)
        problems, _ = check_results.check_archive({}, self.archive)
        self.assertTrue(any('line_sha256' in m for _, m in problems), problems)
        os.remove(self.ref)
        problems, _ = check_results.check_archive({}, self.archive)
        self.assertTrue(any('not there' in m for _, m in problems), problems)

    def test_ci_refuses_a_rerun_under_the_wrong_name(self):
        os.remove(os.path.join(self.archive, committed_ledger.REFERENCE_LIST))   # nothing reference-only
        r2 = os.path.join(self.archive, 't14', 'B_14_d1_L5.r2.json.gz')
        with open(r2, 'wb') as f:
            f.write(la.encode(row()))
        problems, _ = check_results.check_archive({}, self.archive)
        self.assertTrue(any('belongs in' in m for _, m in problems), problems)

    def test_a_bad_list_raises(self):
        with open(os.path.join(self.archive, committed_ledger.REFERENCE_LIST), 'w') as f:
            json.dump({'files': [{'file': 't14/B_14_d1_L5.json.gz'}]}, f)
        with self.assertRaises(ValueError):
            committed_ledger.archived_keys(self.archive)

    def test_worker_done_check_does_not_take_the_reference_as_a_record(self):
        # qcache_reuse checks A1/B0 cells only, so use a B0 cell here
        b0 = ('B', 14, 0, 7)
        self.assertEqual(self.add(row(delta=0, L=7)), 0)
        self.list_reference(os.path.join(self.archive, 't14', 'B_14_d0_L7.json.gz'))
        seen = []
        real = qcache_reuse.archive_fields
        qcache_reuse.archive_fields = lambda p: seen.append(os.path.basename(p)) or real(p)
        old_env = os.environ.get(qcache_reuse.ENV)
        os.environ[qcache_reuse.ENV] = '0'
        try:
            got = qcache_reuse.verify_done_cells([b0], self.main, self.archive)
        finally:
            qcache_reuse.archive_fields = real
            if old_env is None:
                os.environ.pop(qcache_reuse.ENV)
            else:
                os.environ[qcache_reuse.ENV] = old_env
        self.assertEqual(seen, [])
        self.assertEqual(got[b0][0], 'bad')         # no record: the cell is not done

    def test_repo_list_is_valid(self):
        repo_archive = os.path.join(PIPE, 'ledger')
        refs = committed_ledger.reference_entries(repo_archive)
        self.assertIn(os.path.normpath(os.path.join(repo_archive, 't14', 'B_14_d1_L5.json.gz')), refs)


if __name__ == '__main__':
    unittest.main()
