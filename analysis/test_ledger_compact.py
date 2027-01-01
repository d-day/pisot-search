"""One reader for the committed ledger (main file + per-cell files) and the summary files."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PIPE = os.path.join(HERE, '..', 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
import committed_ledger  # noqa: E402
import recertify  # noqa: E402
import watch_status as ws  # noqa: E402

la = committed_ledger.archive()


def row(case='B', t=13, delta=1, L=5, statuses=('EMPTY', 'EMPTY'), nodes=100):
    return {'case': case, 't': t, 'delta': delta, 'L': L, 'd': 2 * t + delta + 2, 'Q_count': 7,
            'split': {'nodes_total': nodes},
            'survivors': [{'Q': [L, -i - 3], 'A_coeffs_asc': [1], 'F0': 1.5, 'LB': 1.0, 'lll_status': s,
                           'beta': 2.5} for i, s in enumerate(statuses)]}


class Ledger(unittest.TestCase):
    """A scratch ledger: three cells in the main file, two as their own files."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.main = os.path.join(self.tmp, 'q_search_results.jsonl')
        self.archive = os.path.join(self.tmp, 'ledger')
        self.in_main = [row(L=2), row(L=3), row(case='A', L=4)]
        with open(self.main, 'w') as f:
            for r in self.in_main:
                f.write(json.dumps(r) + '\n')
        self.in_archive = [row(L=5, statuses=('EMPTY', 'BUDGET_EXCEEDED', 'EMPTY', 'ERROR')),
                           row(t=14, L=6)]
        for r in self.in_archive:
            src = os.path.join(self.tmp, f"{r['t']}_{r['L']}.json")
            with open(src, 'w') as f:
                json.dump(r, f)
            self.assertEqual(la.add([src], self.main, self.archive, allow_no_origin=True), 0)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def keys(self, rows):
        return {(r['case'], r['t'], r['delta'], r['L']) for r in rows}

    def test_every_cell_is_found_in_both_stores(self):
        want = self.keys(self.in_main + self.in_archive)
        self.assertEqual(la.committed_keys(self.main, self.archive), want)
        self.assertEqual(self.keys(la.iter_rows(self.main, self.archive)), want)
        self.assertEqual(la.archived_keys(self.archive), self.keys(self.in_archive))

    def test_only_opens_the_cell_files_it_is_asked_for(self):
        only = {('B', 14, 1, 6), ('B', 13, 1, 2)}
        self.assertEqual(self.keys(la.iter_rows(self.main, self.archive, only)), only)

    def test_no_main_file_and_no_archive_give_nothing(self):
        self.assertEqual(list(la.iter_rows('', os.path.join(self.tmp, 'missing'))), [])
        self.assertEqual(la.committed_keys('', os.path.join(self.tmp, 'missing')), set())

    def test_add_writes_a_summary_that_decodes_to_the_compact_row(self):
        for r in self.in_archive:
            key = (r['case'], r['t'], r['delta'], r['L'])
            got = la.read_compact(la.compact_path(key, self.archive))
            want = ws._compact_row(r)
            self.assertEqual({k: v for k, v in got.items() if not k.startswith('_')},
                             {k: v for k, v in want.items() if not k.startswith('_')})
            fin = ws._resolved_und(got, {})
            self.assertEqual(ws._row_fingerprint(got, fin), ws._row_fingerprint(want, ws._resolved_und(want, {})))

    def test_summarize_writes_missing_and_check_finds_missing_and_stale(self):
        self.assertEqual(la.summarize(self.archive, check=True), 0)
        key = ('B', 13, 1, 5)
        path = la.compact_path(key, self.archive)
        os.remove(path)
        self.assertEqual(la.summarize(self.archive, check=True), 1)          # missing
        self.assertFalse(os.path.exists(path))                               # --check writes nothing
        self.assertEqual(la.summarize(self.archive), 0)                      # writes it
        self.assertEqual(la.summarize(self.archive, check=True), 0)
        with open(path) as f:
            doc = json.load(f)
        doc['n_surv'] += 1
        with open(path, 'w') as f:
            json.dump(doc, f)
        self.assertEqual(la.summarize(self.archive, check=True), 1)          # stale

    def test_dashboard_counts_archived_cells_from_summaries(self):
        rows = ws.archived_rows(self.archive)
        self.assertEqual(self.keys(rows), self.keys(self.in_archive))
        by = {(r['t'], r['L']): r for r in rows}
        self.assertEqual((by[(13, 5)]['n_surv'], by[(13, 5)]['n_empty'], len(by[(13, 5)]['und'])), (4, 2, 2))
        self.assertEqual(by[(14, 6)]['nodes'], 100)
        self.assertEqual(ws.archived_keys(self.archive), self.keys(self.in_archive))

    def test_recertify_sees_undecided_candidates_of_archived_cells(self):
        got = recertify.undecided_survivors(self.main)
        self.assertEqual(sorted((c, t, d, L, tuple(Q), st) for c, t, d, L, Q, st in got),
                         [('B', 13, 1, 5, (5, -6), 'ERROR'), ('B', 13, 1, 5, (5, -4), 'BUDGET_EXCEEDED')])
        only = recertify.undecided_survivors(self.main, task=('B', 14, 1, 6))
        self.assertEqual(only, [])


class CommittedLedger(unittest.TestCase):
    def test_every_committed_cell_file_has_a_current_summary(self):
        # Hashed pin (checks/ledger_pin.py compact), not the full summarize --check: that
        # decompresses every cell file (~30 s) to compare each summary. The pin records the
        # blob SHA of every cell file, summary and the summarizing code, verified against a
        # full `python3 cluster/ledger_archive.py summarize --check` pass; identical blobs
        # prove the same pairings. Refresh: run that command, then
        # `python3 checks/ledger_pin.py compact --write` (in this same pull request).
        pin = os.path.join(HERE, '..', 'checks', 'ledger_pin.py')
        p = subprocess.run([sys.executable, pin, 'compact'], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_the_committed_dashboard_feed_leaves_out_the_reference_only_cell(self):
        # B14.1.5's committed file is reference-only (ledger/reference_only.json, Drew 2026-12-31): the
        # dashboard shows the cell as open so it can be run again.
        keys = {(r['case'], r['t'], r['delta'], r['L']) for r in ws.archived_rows(la.ARCHIVE)}
        self.assertNotIn(('B', 14, 1, 5), keys)
        self.assertIn(('B', 13, 1, 5), keys)
        self.assertEqual(keys, la.archived_keys(la.ARCHIVE))


class PartialCertificate(unittest.TestCase):
    def test_archived_cells_count_as_completed_in_the_coverage(self):
        sys.path.insert(0, os.path.join(HERE, '..', 'cluster'))
        import generate_certificates as gc
        tmp = tempfile.mkdtemp()
        old = gc.PIPE_DIR
        try:
            for name in ('enum_q.c', 'pisot_solver.py'):
                open(os.path.join(tmp, name), 'w').write('x')
            main = os.path.join(tmp, 'q_search_results.jsonl')
            with open(main, 'w') as f:
                f.write(json.dumps(row(t=13, L=2)) + '\n')
            src = os.path.join(tmp, 'cell.json')
            json.dump(row(t=13, L=5, statuses=('EMPTY',) * 3), open(src, 'w'))
            self.assertEqual(la.add([src], main, os.path.join(tmp, 'ledger'), allow_no_origin=True), 0)
            gc.PIPE_DIR = tmp
            cert = gc.build_trace2_partial_certificate(1)
        finally:
            gc.PIPE_DIR = old
            shutil.rmtree(tmp, ignore_errors=True)
        c13 = cert['coverage_by_t']['13']
        self.assertEqual(c13['completed_tasks'], 2)                  # one in the main file, one archived
        self.assertEqual(c13['amgm_survivors_completed'], 2 + 3)
        self.assertEqual(cert['ledger_archive_cells'], 1)
        self.assertEqual(cert['summary']['completed_tasks_total'], 2)


class SolverCheckResults(unittest.TestCase):
    def test_check_results_certifies_the_survivors_of_archived_cells_too(self):
        import contextlib
        import io
        import pisot_solver
        tmp = tempfile.mkdtemp()
        old = (pisot_solver.BASE, pisot_solver.certify_Q_simplex)
        seen = []

        def stub(case, delta, Q, trace_k=2):
            seen.append(tuple(Q))
            return {'status': 'EMPTY', 'd': 0, 'lll_box': 0, 'leaves_checked': 0, 'elapsed': 0.0,
                    'pisot_solutions': []}
        try:
            main = os.path.join(tmp, 'q_search_results.jsonl')
            with open(main, 'w') as f:
                f.write(json.dumps(row(L=2, statuses=('EMPTY',) * 2)) + '\n')
            src = os.path.join(tmp, 'cell.json')
            with open(src, 'w') as f:
                json.dump(row(L=5, statuses=('EMPTY',) * 3), f)
            self.assertEqual(la.add([src], main, os.path.join(tmp, 'ledger'), allow_no_origin=True), 0)
            pisot_solver.BASE, pisot_solver.certify_Q_simplex = tmp, stub
            with contextlib.redirect_stdout(io.StringIO()) as out:
                pisot_solver.check_results()
        finally:
            pisot_solver.BASE, pisot_solver.certify_Q_simplex = old
            shutil.rmtree(tmp, ignore_errors=True)
        self.assertEqual(len(seen), 2 + 3)
        self.assertIn('SUMMARY: EMPTY=5', out.getvalue())


class SummaryCodec(unittest.TestCase):
    def test_round_trip_keeps_every_field_with_and_without_undecided_candidates(self):
        for statuses in (('EMPTY',) * 5, ('EMPTY', 'ERROR', 'EMPTY', 'BUDGET_EXCEEDED', 'FOUND', 'EMPTY')):
            cr = ws._compact_row(row(statuses=statuses))
            back = la.decode_compact(json.loads(json.dumps(la.encode_compact(cr))))
            for k in cr:
                if not k.startswith('_'):
                    self.assertEqual(back[k], cr[k], k)
            self.assertEqual(ws._row_fingerprint(back, ws._resolved_und(back, {})),
                             ws._row_fingerprint(cr, ws._resolved_und(cr, {})))

    def test_statuses_are_run_length_coded(self):
        cr = ws._compact_row(row(statuses=('EMPTY',) * 1000 + ('ERROR',) + ('EMPTY',) * 1000))
        runs = la.encode_compact(cr)['raw']
        self.assertEqual(runs, [['EMPTY', 1000], ['ERROR', 1], ['EMPTY', 1000]])


if __name__ == '__main__':
    unittest.main()
