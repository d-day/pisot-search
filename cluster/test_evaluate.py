"""Tests for cluster/ops/evaluate.py: the reference set, the comparison and the report."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'ops'))
sys.path.insert(0, HERE)
import evaluate as ev  # noqa: E402
import example_nodes  # noqa: E402


def setUpModule():
    example_nodes.no_real_files(ev.node_facts)      # a laptop's real cluster files must not change an answer


def row(key, nodes=100, survivors=(), elapsed=10.0):
    return {'case': key[0], 't': key[1], 'delta': key[2], 'L': key[3], 'elapsed': elapsed,
            'split': {'nodes_total': nodes},
            'survivors': [{'Q': list(q), 'lll_status': s} for q, s in survivors]}


class FakeQueue:
    def __init__(self, rows):
        self.blobs = {f'done/{ev.task_key(k)}.json': json.dumps(r).encode() for k, r in rows.items()}
        self.blobs['done/B_9_d0_L5.json'] = b'{torn'

    def list_done(self):
        return {n[len('done/'):-len('.json')] for n in self.blobs}

    def get_blob(self, name):
        return self.blobs.get(name)


class Reference(unittest.TestCase):
    def test_cell_names_round_trip(self):
        self.assertEqual(ev.key_of('B13.1.7'), ('B', 13, 1, 7))
        self.assertEqual(ev.cell_of(('B', 13, 1, 7)), 'B13.1.7')
        self.assertEqual(ev.task_key(('B', 13, 1, 7)), 'B_13_d1_L7')

    def test_pick_keeps_short_ridge_cells_with_a_counted_search(self):
        rows = {('A', 12, 0, 6): row(('A', 12, 0, 6), elapsed=100),
                ('A', 12, 0, 7): row(('A', 12, 0, 7), elapsed=ev.SECONDS_MAX + 1),   # too long
                ('A', 12, 0, 9): row(('A', 12, 0, 9), elapsed=1),                    # L out of range
                ('A', 10, 0, 6): row(('A', 10, 0, 6), elapsed=1),                    # t too small
                ('A', 14, 0, 6): row(('A', 14, 0, 6), elapsed=1),                    # t too big: the set must not drift
                ('B', 12, 1, 6): row(('B', 12, 1, 6), nodes=0, elapsed=1),           # nothing counted
                ('B', 12, 1, 5): dict(row(('B', 12, 1, 5), elapsed=1), qcache_hit=True)}
        self.assertEqual([c['cell'] for c in ev.pick(rows)], ['A12.0.6'])

    def test_a_case_b_cell_comes_only_with_its_twin(self):
        a, b = ('A', 11, 1, 5), ('B', 11, 0, 5)
        lonely = {b: dict(row(b, nodes=0, survivors=[((1,), 'EMPTY')], elapsed=1), qcache_hit=True)}
        self.assertEqual(ev.pick(lonely), [])
        both = {**lonely, a: row(a, elapsed=9000)}
        self.assertEqual([c['cell'] for c in ev.pick(both)], ['A11.1.5', 'B11.0.5'])
        slow = {**lonely, a: row(a, elapsed=ev.PAIR_MAX + 1)}
        self.assertEqual(ev.pick(slow), [])
        nothing_to_compare = {a: row(a, elapsed=9000), b: dict(row(b, nodes=0, elapsed=1), qcache_hit=True)}
        self.assertEqual(ev.pick(nothing_to_compare), [])

    def test_ledger_rows_are_read_once_per_root(self):
        # ledger_rows reads the main ledger plus every archived gzip cell; report paths ask
        # several times in one process, so the result is cached per root (and callers treat
        # it as read-only). A second call for the same root must not re-read the files.
        root = tempfile.mkdtemp()
        pipe = os.path.join(root, 'muse-resume', 'pipeline')
        os.makedirs(pipe)
        with open(os.path.join(pipe, 'q_search_results.jsonl'), 'w') as f:
            f.write(json.dumps(row(('B', 13, 1, 5))) + '\n')
        first = ev.ledger_rows(root)
        self.assertEqual(list(first), [('B', 13, 1, 5)])
        with open(os.path.join(pipe, 'q_search_results.jsonl'), 'w') as f:
            f.write(json.dumps(row(('B', 13, 1, 6))) + '\n')
        self.assertIs(ev.ledger_rows(root), first)

    def test_the_committed_reference_set_is_what_the_ledger_gives(self):
        committed = ev.load_reference()
        self.assertEqual(committed, ev.pick(ev.ledger_rows()))
        self.assertGreaterEqual(len(committed), 5)


class Judge(unittest.TestCase):
    K = ('A', 11, 0, 5)

    def test_same_answers_pass_and_search_size_is_summed(self):
        got = {self.K: row(self.K, nodes=50)}
        out = ev.judge(got, {self.K: row(self.K, nodes=100)}, reference=[self.K])
        self.assertEqual((out['problems'], out['missing']), ([], []))
        self.assertEqual((out['searched'], out['baseline'], out['counted']), (50, 100, 1))

    def test_cells_a_cache_supplied_are_left_out_of_the_search_size(self):
        k2 = ('B', 11, 0, 5)
        got = {self.K: row(self.K, nodes=50), k2: dict(row(k2, nodes=7), qcache_hit=True)}
        base = {self.K: row(self.K, nodes=100), k2: row(k2, nodes=900)}
        out = ev.judge(got, base)
        self.assertEqual((out['searched'], out['baseline'], out['left_out']), (50, 100, ['B11.0.5']))
        base[k2] = dict(base[k2], qcache_hit=True)                       # or only the ledger's side
        got[k2] = row(k2, nodes=7)
        self.assertEqual(ev.judge(got, base)['left_out'], ['B11.0.5'])

    def test_a_survivor_empty_on_one_side_and_found_on_the_other_is_a_problem(self):
        q = (1, 2, 3)
        got = {self.K: row(self.K, survivors=[(q, 'EMPTY')])}
        out = ev.judge(got, {self.K: row(self.K, survivors=[(q, 'FOUND')])})
        self.assertEqual(len(out['problems']), 1)

    def test_a_survivor_the_candidate_no_longer_lists_is_only_a_note_when_empty(self):
        base = {self.K: row(self.K, survivors=[((1, 2), 'EMPTY')])}
        out = ev.judge({self.K: row(self.K)}, base)
        self.assertEqual((out['problems'], len(out['notes'])), ([], 1))

    def test_a_live_survivor_the_candidate_lost_is_a_problem(self):
        base = {self.K: row(self.K, survivors=[((1, 2), 'FOUND')])}
        self.assertEqual(len(ev.judge({self.K: row(self.K)}, base)['problems']), 1)

    def test_unfinished_cells_are_listed(self):
        out = ev.judge({}, {}, reference=[self.K])
        self.assertEqual(out['missing'], ['A11.0.5'])

    def test_a_cell_without_a_ledger_row_is_a_note_not_a_pass_or_fail(self):
        out = ev.judge({self.K: row(self.K)}, {})
        self.assertEqual((out['problems'], len(out['notes'])), ([], 1))


class Reading(unittest.TestCase):
    def test_read_done_returns_the_finished_cells_and_skips_torn_records(self):
        k1, k2 = ('A', 11, 0, 5), ('A', 11, 0, 6)
        q = FakeQueue({k1: row(k1)})
        got = ev.read_done(q, [k1, k2, ('B', 9, 0, 5)])
        self.assertEqual(list(got), [k1])

    def test_job_cost_sums_the_ledger_records_of_that_job_only(self):
        import cost

        class Store:
            def list(self, sub):
                return ['minutes/n1/20261222T10.jsonl']

            def get(self, name):
                recs = [{'ts': 1797933600 + i * 60, 'secs': 60, 'node': 'n1', 'kind': k, 'id': i_d,
                         'rate': 0.6, 'usd': 0.01} for i, (k, i_d) in
                        enumerate([('test', 'cut-1'), ('test', 'cut-1'), ('test', 'other'), ('idle', '')])]
                return '\n'.join(json.dumps(r) for r in recs).encode()
        out = ev.job_cost(Store(), 'cut-1', 1797933600, now=1797933600 + 3600)
        self.assertEqual(out, {'test': 0.02})

    def test_default_ledger_uri(self):
        self.assertEqual(ev.default_ledger_uri('s3://my-bucket/queue/jobs'), 's3://my-bucket/cost')
        self.assertEqual(ev.default_ledger_uri('s3://my-bucket'), 's3://my-bucket/cost')
        self.assertEqual(ev.default_ledger_uri('s3://my-bucket/'), 's3://my-bucket/cost')
        self.assertEqual(ev.default_ledger_uri('s3://'), '')
        self.assertEqual(ev.default_ledger_uri('/local/queue/jobs'), '')
        self.assertEqual(ev.default_ledger_uri(''), '')
        self.assertEqual(ev.default_ledger_uri(None), '')

    def test_local_run_cost_single_multi_and_missing(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            self.assertIsNone(ev.local_run_cost('missing-job', runs_dir=td))

            single_dir = os.path.join(td, 'single-job')
            os.makedirs(single_dir)
            with open(os.path.join(single_dir, 'report.md'), 'w', encoding='utf-8') as f:
                f.write('# Run report\nAbout $0.020 of node time while it ran.\n')
            self.assertEqual(ev.local_run_cost('single-job', runs_dir=td), {'test': 0.02})

            multi_dir = os.path.join(td, 'multi-job')
            for node, text in (
                ('node-a', 'About $0.015 of node time while it ran.\n'),
                ('node-b', 'about $0.0255 of node time while it ran.\n'),
                ('node-c', 'No cost line here.\n'),
            ):
                os.makedirs(os.path.join(multi_dir, node))
                with open(os.path.join(multi_dir, node, 'report.md'), 'w', encoding='utf-8') as f:
                    f.write(text)
            self.assertEqual(ev.local_run_cost('multi-job', runs_dir=td), {'test': 0.0405})

            no_match_dir = os.path.join(td, 'empty-report')
            os.makedirs(no_match_dir)
            with open(os.path.join(no_match_dir, 'report.md'), 'w', encoding='utf-8') as f:
                f.write('No cost estimate recorded.\n')
            self.assertIsNone(ev.local_run_cost('empty-report', runs_dir=td))


class Report(unittest.TestCase):
    def test_report_says_what_it_does_not_show(self):
        v = {'problems': [], 'notes': [], 'missing': [], 'searched': 50, 'baseline': 100,
             'counted': 1, 'left_out': []}
        text = ev.format_report('cut-1', [{'cell': 'A11.0.5'}], {('A', 11, 0, 5): {}}, v, {'test': 0.5})
        self.assertIn('0.50x', text)
        self.assertIn('time labelled with this job only', text)
        self.assertIn('$0.50', text)
        self.assertIn('do not show the cut is sound', text)

    def test_report_flags_differences_and_missing_cells(self):
        v = {'problems': ['A11 d0 L5: survivor (1,): EMPTY in the candidate, FOUND in the ledger'],
             'notes': [], 'missing': ['A11.0.6'], 'searched': 0, 'baseline': 0}
        text = ev.format_report('cut-1', [{}, {}], {}, v, None)
        self.assertIn('ANSWERS DIFFER', text)
        self.assertIn('not finished: A11.0.6', text)
        self.assertIn('no cost ledger given', text)


class Run(unittest.TestCase):
    def test_run_needs_a_searcher_so_every_node_runs_the_same_code(self):
        with self.assertRaises(SystemExit):
            ev.main(['--jobs', 's3://b/queue/jobs', 'run', 'cut-1', '--what', 'w', '--learn', 'l', '--series', 's'])

    def test_wake_is_passed_on_only_when_asked_for(self):
        import job
        seen = []
        real, job.main = job.main, lambda argv: seen.append(argv) or 0
        base = ['--jobs', 's3://b/queue/jobs', 'run', 'cut-1', '--searcher', 'abc', '--what', 'w', '--learn', 'l',
                '--series', 's']
        try:
            ev.main(base)
            ev.main(base + ['--wake', '2', '--dry-run'])
        finally:
            job.main = real
        self.assertNotIn('--wake', seen[0])
        self.assertEqual(seen[1][seen[1].index('--wake') + 1], '2')
        self.assertIn('--dry-run', seen[1])

    def test_run_adds_one_test_job_for_the_reference_cells(self):
        import job
        seen = []
        real, job.main = job.main, lambda argv: seen.append(argv) or 0
        try:
            ev.main(['--jobs', 's3://b/queue/jobs', 'run', 'cut-1', '--searcher', 'abc1234',
                     '--enum-q', 'ENUM_Q_X=1', '--what', 'w', '--learn', 'l', '--series', 's'])
        finally:
            job.main = real
        argv = seen[0]
        self.assertEqual(argv[:4], ['--jobs', 's3://b/queue/jobs', 'start', 'cut-1'])
        self.assertNotIn('--proof', argv)
        self.assertNotIn('--alone', argv)                       # nodes share the cells
        self.assertEqual(argv[argv.index('--searcher') + 1], 'abc1234')
        cells = argv[argv.index('--cells') + 1].split(',')
        self.assertEqual(cells, [c['cell'] for c in ev.load_reference()])

    def test_run_supports_named_profiles_explicit_cells_budget_alone_and_verifier(self):
        import job
        seen = []
        real, job.main = job.main, lambda argv: seen.append(argv) or 0
        try:
            ev.main(['run', 'cut-b1', '--searcher', 'abc1234', '--profile', 'b1',
                     '--budget', '2', '--alone', '--verifier', 'def5678',
                     '--what', 'w', '--learn', 'l', '--series', 's'])
            ev.main(['run', 'cut-custom', '--searcher', 'abc1234', '--cells', 'B11.1.5,B12.1.4',
                     '--what', 'w', '--learn', 'l', '--series', 's'])
        finally:
            job.main = real
        a1, a2 = seen
        self.assertEqual(a1[a1.index('--cells') + 1].split(','), list(ev.PROFILES['b1']))
        self.assertEqual(a1[a1.index('--budget') + 1], '2.0')
        self.assertEqual(a1[a1.index('--verifier') + 1], 'def5678')
        self.assertIn('--alone', a1)
        self.assertEqual(a2[a2.index('--cells') + 1].split(','), ['B11.1.5', 'B12.1.4'])

    def test_wait_runs_job_wait_then_report(self):
        import job
        calls = []
        real_job, real_rep = job.main, ev.cmd_report
        job.main = lambda argv: calls.append(('job', argv)) or 0
        ev.cmd_report = lambda a: calls.append(('report', a.id)) or 0
        try:
            rc = ev.main(['--jobs', 's3://b/queue/jobs', 'wait', 'cut-1', '--poll', '5'])
        finally:
            job.main, ev.cmd_report = real_job, real_rep
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [('job', ['--jobs', 's3://b/queue/jobs', 'wait', 'cut-1', '--poll', '5']),
                                 ('report', 'cut-1')])


class ReportCommand(unittest.TestCase):
    """cmd_report end to end, with the job list and the queue replaced."""

    def run_report(self, done, proof=False, ledger=None, fault=0):
        """(exit code, text): `done` cells finished, the ledger has the first `ledger` cells (all
        by default), and the first `fault` finished cells record cpc_cert_fail=1."""
        import io
        import contextlib
        import cost
        import jobs
        import s3_queue
        cells = [ev.key_of(c['cell']) for c in ev.load_reference()]
        job = {'proof': proof, 'shared': True, 'queue': 's3://b/q', 'id': 'cut-1', 'state': 'done',
               'created_ts': 1797933600, 'started_ts': 1797933600}

        class Store:
            uri = 's3://b/queue/jobs'

            def __init__(self, uri):
                pass

            def get(self, i):
                return job
        saved = (cost.CostStore, jobs.JobStore, jobs.queue_of, s3_queue.S3WorkQueue, ev.jobcmd_uri, ev.ledger_rows, ev.job_cost, ev.local_run_cost)
        cost.CostStore = lambda uri: object()
        jobs.JobStore, jobs.queue_of = Store, lambda uri, j: 's3://b/queue/test-runs/cut-1'
        got = {k: row(k) for k in cells[:done]}
        for k in cells[:fault]:
            got[k]['research_counters'] = {'cpc_cert_fail': 1}
        s3_queue.S3WorkQueue = lambda uri: FakeQueue(got)
        in_ledger = cells if ledger is None else cells[:ledger]
        ev.jobcmd_uri, ev.ledger_rows = lambda a: 's3://b/queue/jobs', lambda: {k: row(k) for k in in_ledger}
        ev.job_cost, ev.local_run_cost = lambda *args, **kw: None, lambda *args, **kw: None
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                code = ev.main(['report', 'cut-1'])
        finally:
            (cost.CostStore, jobs.JobStore, jobs.queue_of, s3_queue.S3WorkQueue,
             ev.jobcmd_uri, ev.ledger_rows, ev.job_cost, ev.local_run_cost) = saved
        return code, out.getvalue()

    def test_all_cells_finished_and_matching_exits_zero(self):
        code, text = self.run_report(done=len(ev.load_reference()))
        self.assertEqual(code, 0, text)
        self.assertIn('(job done)', text)

    def test_unfinished_cells_exit_two(self):
        code, text = self.run_report(done=2)
        self.assertEqual(code, 2, text)
        self.assertIn('not finished', text)

    def test_a_fault_exits_three_with_a_ledger_row(self):
        n = len(ev.load_reference())
        code, text = self.run_report(done=n, fault=1)
        self.assertEqual(code, 3, text)
        self.assertIn('CUT FAULTS', text)
        self.assertNotIn('ANSWERS DIFFER', text)

    def test_a_fault_exits_three_without_a_ledger_row(self):
        n = len(ev.load_reference())
        code, text = self.run_report(done=n, ledger=0, fault=1)
        self.assertEqual(code, 3, text)
        self.assertIn('CUT FAULTS', text)
        self.assertIn('answers not compared, no ledger row', text)

    def test_a_fault_outranks_unfinished_cells(self):
        code, text = self.run_report(done=2, fault=1)
        self.assertEqual(code, 3, text)

    def test_finished_but_not_compared_exits_four(self):
        n = len(ev.load_reference())
        code, text = self.run_report(done=n, ledger=n - 1)
        self.assertEqual(code, 4, text)
        self.assertIn('answers not compared, no ledger row', text)
        self.assertNotIn('CUT FAULTS', text)

    def test_wait_passes_the_report_status_on(self):
        import job
        real_job, real_rep = job.main, ev.cmd_report
        job.main = lambda argv: 0
        try:
            for status in (1, 2, 3, 4):
                ev.cmd_report = lambda a, s=status: s
                with self.subTest(status=status):
                    self.assertEqual(ev.main(['--jobs', 's3://b/queue/jobs', 'wait', 'cut-1']), status)
        finally:
            job.main, ev.cmd_report = real_job, real_rep

    def test_a_proof_job_is_refused(self):
        with self.assertRaises(SystemExit):
            self.run_report(done=1, proof=True)

    def test_report_uses_the_jobs_own_cells_when_present(self):
        import io
        import contextlib
        import cost
        import jobs
        import s3_queue
        k = ('B', 10, 1, 4)
        job = {'proof': False, 'shared': True, 'queue': 's3://b/q', 'id': 'cut-b1', 'state': 'done',
               'cells': ['B10.1.4'], 'created_ts': 1797933600, 'started_ts': 1797933600}

        class Store:
            uri = 's3://b/queue/jobs'
            def __init__(self, uri): pass
            def get(self, i): return job

        saved = (cost.CostStore, jobs.JobStore, jobs.queue_of, s3_queue.S3WorkQueue, ev.jobcmd_uri, ev.ledger_rows, ev.job_cost, ev.local_run_cost)
        cost.CostStore = lambda uri: object()
        jobs.JobStore, jobs.queue_of = Store, lambda uri, j: 's3://b/queue/test-runs/cut-b1'
        s3_queue.S3WorkQueue = lambda uri: FakeQueue({k: row(k, nodes=50)})
        ev.jobcmd_uri, ev.ledger_rows = lambda a: 's3://b/queue/jobs', lambda: {k: row(k, nodes=100)}
        ev.job_cost, ev.local_run_cost = lambda *args, **kw: None, lambda *args, **kw: None
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                code = ev.main(['report', 'cut-b1'])
        finally:
            (cost.CostStore, jobs.JobStore, jobs.queue_of, s3_queue.S3WorkQueue,
             ev.jobcmd_uri, ev.ledger_rows, ev.job_cost, ev.local_run_cost) = saved
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn('1 of 1 reference cells finished', out.getvalue())
        self.assertIn('0.50x', out.getvalue())


class VerdictAndQuote(unittest.TestCase):
    def test_judge_per_cell_shrink_and_ci_for_multiple_cells(self):
        k1, k2 = ('A', 11, 0, 5), ('A', 11, 0, 6)
        got = {k1: row(k1, nodes=50), k2: row(k2, nodes=25)}
        base = {k1: row(k1, nodes=100), k2: row(k2, nodes=100)}
        out = ev.judge(got, base, reference=[k1, k2])
        self.assertEqual(len(out['per_cell']), 2)
        self.assertAlmostEqual(out['ratio'], 75 / 200)
        self.assertAlmostEqual(out['shrink_factor'], 200 / 75)
        self.assertEqual(out['cells_affected'], ['A11.0.5', 'A11.0.6'])
        self.assertIsNotNone(out['shrink_se'])
        self.assertIsNotNone(out['shrink_ci95'])
        lo, hi = out['shrink_ci95']
        self.assertLess(lo, hi)
        self.assertGreater(lo, 0)

    def test_judge_single_cell_has_no_fabricated_ci(self):
        k1 = ('A', 11, 0, 5)
        out = ev.judge({k1: row(k1, nodes=100)}, {k1: row(k1, nodes=100)}, reference=[k1])
        self.assertIsNone(out['shrink_se'])
        self.assertIsNone(out['shrink_ci95'])
        self.assertEqual(out['cells_affected'], [])
        self.assertAlmostEqual(out['shrink_factor'], 1.0)

    def test_build_verdict_labels_and_json_fields(self):
        k1 = ('A', 11, 0, 5)
        base_v = ev.judge({k1: row(k1, nodes=50)}, {k1: row(k1, nodes=100)}, reference=[k1])
        doc = ev.build_verdict('cut-1', [{'cell': 'A11.0.5'}], {k1: {}}, base_v, {'test': 0.25}, state='done')
        encoded = json.loads(json.dumps(doc))
        self.assertEqual(encoded['verdict'], 'PASS')
        self.assertEqual(encoded['finished_cells'], 1)
        self.assertEqual(encoded['total_cells'], 1)
        self.assertEqual(encoded['cells_affected'], ['A11.0.5'])
        self.assertAlmostEqual(encoded['shrink_factor'], 2.0)
        self.assertIsNone(encoded['shrink_ci95'])
        self.assertEqual(encoded['actual_cost_usd'], 0.25)
        self.assertIn('sound', encoded['soundness_note'])
        self.assertEqual(ev.verdict_label(dict(base_v, problems=['diff'])), 'FAIL_ANSWERS')
        self.assertEqual(ev.verdict_label(dict(base_v, faults=['fault'])), 'FAIL_FAULTS')
        self.assertEqual(ev.verdict_label(dict(base_v, missing=['A11.0.6'])), 'INCOMPLETE')
        self.assertEqual(ev.verdict_label(dict(base_v, uncompared=['A11.0.6'])), 'UNCOMPARED')

    def test_format_report_shows_shrink_ci_and_cells_affected(self):
        v = {
            'problems': [], 'notes': [], 'missing': [], 'searched': 100, 'baseline': 250,
            'counted': 2, 'left_out': [], 'shrink_factor': 2.5, 'shrink_ci95': [1.9, 3.1],
            'cells_affected': ['A11.0.5', 'A11.0.6'],
        }
        text = ev.format_report('cut-2', [{'cell': 'A11.0.5'}, {'cell': 'A11.0.6'}], {1: {}, 2: {}}, v, {'test': 0.5})
        self.assertIn('2.50x shrink (95% CI 1.90x–3.10x)', text)
        self.assertIn('cells affected: A11.0.5, A11.0.6', text)

    def test_report_json_and_out_flags(self):
        import contextlib
        import io
        import tempfile
        import cost
        import jobs
        import s3_queue
        k = ('B', 10, 1, 4)
        job = {'proof': False, 'shared': True, 'queue': 's3://b/q', 'id': 'cut-json', 'state': 'done',
               'cells': ['B10.1.4'], 'created_ts': 1797933600, 'started_ts': 1797933600}

        class Store:
            uri = 's3://b/queue/jobs'
            def __init__(self, uri): pass
            def get(self, i): return job

        saved = (cost.CostStore, jobs.JobStore, jobs.queue_of, s3_queue.S3WorkQueue, ev.jobcmd_uri, ev.ledger_rows, ev.job_cost, ev.local_run_cost)
        cost.CostStore = lambda uri: object()
        jobs.JobStore, jobs.queue_of = Store, lambda uri, j: 's3://b/queue/test-runs/cut-json'
        s3_queue.S3WorkQueue = lambda uri: FakeQueue({k: row(k, nodes=50)})
        ev.jobcmd_uri, ev.ledger_rows = lambda a: 's3://b/queue/jobs', lambda: {k: row(k, nodes=100)}
        ev.job_cost, ev.local_run_cost = lambda *args, **kw: None, lambda *args, **kw: None
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as td:
            vpath = os.path.join(td, 'verdict.json')
            try:
                with contextlib.redirect_stdout(out):
                    code = ev.main(['report', 'cut-json', '--json', '--out', vpath])
            finally:
                (cost.CostStore, jobs.JobStore, jobs.queue_of, s3_queue.S3WorkQueue,
                 ev.jobcmd_uri, ev.ledger_rows, ev.job_cost, ev.local_run_cost) = saved
            self.assertEqual(code, 0)
            stdout_doc = json.loads(out.getvalue())
            with open(vpath, encoding='utf-8') as f:
                file_doc = json.load(f)
        self.assertEqual(stdout_doc, file_doc)
        self.assertEqual(file_doc['verdict'], 'PASS')
        self.assertAlmostEqual(file_doc['shrink_factor'], 2.0)

    def test_build_verdict_with_local_run_cost_fallback(self):
        import tempfile
        k1 = ('A', 11, 0, 5)
        base_v = ev.judge({k1: row(k1, nodes=50)}, {k1: row(k1, nodes=100)}, reference=[k1])
        with tempfile.TemporaryDirectory() as td:
            jdir = os.path.join(td, 'cut-fallback', 'n1')
            os.makedirs(jdir)
            with open(os.path.join(jdir, 'report.md'), 'w', encoding='utf-8') as f:
                f.write('About $0.020 of node time while it ran\n')
            fallback = ev.local_run_cost('cut-fallback', runs_dir=td)
        doc = ev.build_verdict('cut-fallback', [{'cell': 'A11.0.5'}], {k1: {}}, base_v, fallback, state='done')
        self.assertEqual(doc['actual_cost_usd'], 0.02)
        self.assertEqual(doc['cost_by_kind'], {'test': 0.02})

    def test_quote_cost_uses_reference_cells_and_fleet(self):
        ref_cells = [c['cell'] for c in ev.load_reference()]
        with example_nodes.only(ev.node_facts):
            q = ev.quote_cost(ref_cells)
        self.assertEqual(len(q['known_cells']), len(ref_cells))
        self.assertEqual(q['unknown_cells'], [])
        self.assertGreater(q['core_seconds'], 0)
        self.assertIsNotNone(q['node'])
        self.assertGreater(q['est_cost_usd'], 0)
        self.assertIn('cost quote:', ev.format_quote(q))
        with example_nodes.only(ev.node_facts):
            q_unknown = ev.quote_cost(['B17.1.9'], rows={})
        self.assertEqual(q_unknown['known_cells'], [])
        self.assertEqual(q_unknown['unknown_cells'], ['B17.1.9'])
        self.assertIn('no prior ledger timing', ev.format_quote(q_unknown))


if __name__ == '__main__':
    unittest.main()
