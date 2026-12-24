"""Checks for the readiness report (analysis/readiness_report.py) and the
argument checks of its driver (cluster/ops/readiness.py), on made-up node folders.

Run:  python3 -m unittest analysis.test_readiness_report -v
"""
import datetime, io, json, os, shutil, sys, tempfile, unittest
from contextlib import redirect_stderr

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, 'analysis'))
sys.path.insert(0, os.path.join(REPO, 'cluster', 'ops'))
import readiness_report as rr  # noqa: E402
import readiness  # noqa: E402

T0 = 1_800_000_000.0
CELLS = [('A', 12, 1, 3), ('B', 12, 1, 3), ('B', 12, 0, 3)]


def iso(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).isoformat().replace('+00:00', 'Z')


def row(key, status='EMPTY'):
    c, t, d, L = key
    return {'case': c, 't': t, 'delta': d, 'L': L, 'Q_count': 5,
            'survivors': [{'Q': [L, 1, 2], 'lll_status': status}]}


class Fleet:
    """Writes node folders as test.sh collects them, a ledger and plan.json."""

    def __init__(self, root):
        self.root = root
        self.ledger = os.path.join(root, 'ledger.jsonl')
        with open(self.ledger, 'w') as f:
            for k in CELLS:
                f.write(json.dumps(row(k)) + '\n')
        self.plan = {'run_id': 'ready-1', 'events': []}

    def node(self, name, events, results):
        d = os.path.join(self.root, name, 'ready-1')
        os.makedirs(d)
        with open(os.path.join(d, 'run.json'), 'w') as f:
            json.dump({'run_id': 'ready-1', 'cells': [list(c) for c in CELLS]}, f)
        with open(os.path.join(d, 'results.jsonl'), 'w') as f:
            for r in results:
                f.write(json.dumps(r) + '\n')
        with open(os.path.join(d, 'shadow_ledger.jsonl'), 'w') as f:
            for t, ev, fields in events:
                f.write(json.dumps(dict(fields, event=ev, ts_wall=iso(T0 + t))) + '\n')

    def event(self, kind, node, at):
        self.plan['events'].append({'kind': kind, 'node': node, 'at': T0 + at})

    def write_plan(self):
        with open(os.path.join(self.root, 'plan.json'), 'w') as f:
            json.dump(self.plan, f)


def claim(key, kind='claim'):
    c, t, d, L = key
    return {'case': c, 't': t, 'delta': d, 'L': L, 'claim_kind': kind}


def finish(key):
    c, t, d, L = key
    return {'case': c, 't': t, 'delta': d, 'L': L}


def attempt(sec):
    return {'attempt_wall_sec': sec}


A1, B1, B0 = CELLS


class ReadinessReportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.f = Fleet(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def good_fleet(self):
        drain = {'drain_sec': 1.9, 'paused': 4, 'abandoned': 0, 'lost_core_sec': 0.0}
        # steady: works throughout; takes over the crashed node's cell at 1,900 s.
        self.f.node('steady', [
            (0, 'run_start', {'workers': 2}), (1, 'task_claim', claim(A1)),
            (50, 'subtask_attempt', attempt(90)), (100, 'task_finish', finish(A1)),
            (1900, 'task_claim', claim(B0, 'steal')), (1950, 'subtask_attempt', attempt(80)),
            (2000, 'task_finish', finish(B0)), (2001, 'run_end', {})],
            [row(A1), row(B0)])
        # preempted at 300 s (drains), back at 600 s.
        self.f.node('pre', [
            (0, 'run_start', {'workers': 2}), (2, 'task_claim', claim(B1)),
            (290, 'subtask_attempt', attempt(500)), (301, 'run_end', {'drain': drain}),
            (600, 'run_start', {'workers': 2}), (601, 'task_claim', claim(B1, 'steal')),
            (700, 'task_finish', finish(B1)), (701, 'run_end', {})],
            [row(B1)])
        # crashed at 1,000 s holding B0: no run_end.
        self.f.node('cra', [
            (0, 'run_start', {'workers': 2}), (3, 'task_claim', claim(B0)),
            (900, 'subtask_attempt', attempt(400))], [])
        self.f.event('preempt', 'pre', 300)
        self.f.event('crash', 'cra', 1000)
        self.f.write_plan()

    def test_good_fleet_passes(self):
        self.good_fleet()
        text, ok = rr.report(self.tmp, ledger=self.f.ledger)
        self.assertTrue(ok, text)
        self.assertIn('PASSED', text)
        self.assertIn('3 of 3 done, by 3 nodes', text)
        self.assertIn('**Preemption**, pre', text)
        self.assertIn('drain 1.9 s, 4 pieces saved, 0.0 core-s lost; working again after 5.0 min', text)
        self.assertIn('**Crash**, cra', text)
        self.assertIn('it held 1 cells; 1 claimed again, the last after 15.0 min', text)
        self.assertIn('No cell was finished by more than one node', text)

    def test_wrong_answer_fails(self):
        self.good_fleet()
        with open(self.f.ledger, 'w') as f:
            for k in CELLS:
                f.write(json.dumps(row(k, 'FOUND' if k == A1 else 'EMPTY')) + '\n')
        text, ok = rr.report(self.tmp, ledger=self.f.ledger)
        self.assertFalse(ok)
        self.assertIn('EMPTY in the test, FOUND in the ledger', text)

    def test_cell_never_taken_over_fails(self):
        self.good_fleet()
        shutil.rmtree(os.path.join(self.tmp, 'steady'))
        self.f.node('steady', [(0, 'run_start', {'workers': 2}), (1, 'task_claim', claim(A1)),
                               (100, 'task_finish', finish(A1)), (101, 'run_end', {})], [row(A1)])
        text, ok = rr.report(self.tmp, ledger=self.f.ledger)
        self.assertFalse(ok)
        self.assertIn('1 cells have no result', text)
        self.assertIn('1 of its 1 cells were never claimed again', text)

    def test_crash_that_held_nothing_fails(self):
        self.good_fleet()
        shutil.rmtree(os.path.join(self.tmp, 'cra'))
        self.f.node('cra', [(0, 'run_start', {'workers': 2}), (900, 'subtask_attempt', attempt(400))], [])
        text, ok = rr.report(self.tmp, ledger=self.f.ledger)
        self.assertFalse(ok)
        self.assertIn('takeover was not tested', text)

    def test_slow_takeover_fails(self):
        self.good_fleet()
        text, ok = rr.report(self.tmp, ledger=self.f.ledger, lease_ttl=200)
        self.assertFalse(ok)
        self.assertIn('more than the 3.3 min lease and 7 min to spare', text)

    def test_drain_that_abandons_pieces_fails(self):
        self.good_fleet()
        shutil.rmtree(os.path.join(self.tmp, 'pre'))
        bad = {'drain_sec': 30.3, 'paused': 1, 'abandoned': 3, 'lost_core_sec': 700.0}
        self.f.node('pre', [(0, 'run_start', {'workers': 2}), (2, 'task_claim', claim(B1)),
                            (301, 'run_end', {'drain': bad}), (600, 'run_start', {'workers': 2}),
                            (700, 'task_finish', finish(B1)), (701, 'run_end', {})], [row(B1)])
        text, ok = rr.report(self.tmp, ledger=self.f.ledger)
        self.assertFalse(ok)
        self.assertIn('3 pieces abandoned at the drain deadline', text)

    def test_busy_share_and_segments(self):
        evs = [dict(event='run_start', workers=2, _t=0.0), dict(event='subtask_attempt', attempt_wall_sec=100, _t=50.0),
               dict(event='run_end', _t=100.0), dict(event='run_start', workers=2, _t=200.0),
               dict(event='subtask_attempt', attempt_wall_sec=100, _t=250.0)]
        s = rr.node_summary(evs)
        self.assertEqual(s['segments'], 2)
        self.assertAlmostEqual(s['busy_pct'], 100 * 200 / (2 * 100 + 2 * 50))

    def test_duplicate_work_is_listed_not_failed(self):
        self.good_fleet()
        with open(os.path.join(self.tmp, 'pre', 'ready-1', 'shadow_ledger.jsonl'), 'a') as f:
            f.write(json.dumps(dict(finish(A1), event='task_finish', ts_wall=iso(T0 + 702))) + '\n')
        text, ok = rr.report(self.tmp, ledger=self.f.ledger)
        self.assertTrue(ok, text)
        self.assertIn('1 cells finished by more than one node', text)


class ReadinessArgsTest(unittest.TestCase):
    def refused(self, argv):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            readiness.main(argv)

    def test_needs_three_different_nodes_and_work(self):
        self.refused(['--nodes', 'a', '--run-id', 'r', '--t', '12'])
        self.refused(['--nodes', 'a,b,c,d', '--run-id', 'r', '--t', '12'])
        self.refused(['--nodes', 'a,a,b', '--run-id', 'r', '--t', '12'])
        self.refused(['--nodes', 'a,b,c', '--run-id', 'r'])

    def test_preempted_node_back_before_its_stop(self):
        self.refused(['--nodes', 'a,b,c', '--run-id', 'r', '--t', '12',
                      '--preempt-at', '20', '--preempt-for', '15', '--stop-at', '30'])

    def test_short_lease_is_passed_to_the_nodes_and_the_report(self):
        ops = readiness.Ops.__new__(readiness.Ops)
        ops.a = readiness.argparse.Namespace(run_id='r', by='x', what='w', learn='l', series='s', budget=1,
                                             keep=5, t='11', cells=None, set=['PISOT_REF=1'], lease_ttl=60)
        args = ops.start_args()
        self.assertIn('PISOT_TEST_LEASE_TTL=60', args)
        self.assertIn('PISOT_REF=1', args)
        ops.a.lease_ttl = 1800
        self.assertNotIn('PISOT_TEST_LEASE_TTL=1800', ops.start_args())

    def test_a_failed_step_is_written_down_and_the_run_goes_on(self):
        ops = readiness.Ops.__new__(readiness.Ops)
        ops.plan = {'events': []}
        ops.dry = True
        ops.save = lambda: None
        ops.start = lambda node: (_ for _ in ()).throw(SystemExit(f'{node}: did not start'))
        ops.step('resume', 'n1')
        self.assertEqual(ops.plan['failed_steps'][0]['node'], 'n1')

    def test_a_refused_start_ends_the_nodes_already_started(self):
        ops = readiness.Ops.__new__(readiness.Ops)
        ops.a = readiness.argparse.Namespace(nodes=['a', 'b', 'c'])
        ops.plan = {'events': []}
        ops.save = lambda: None
        calls = []

        def test_sh(node, action, *extra, check=True):
            calls.append((node, action))
            if node == 'b' and action == 'start':
                raise SystemExit('b: the node takes jobs (PISOT_JOBS)')
            return 0
        ops.test_sh = test_sh
        ops.start_args = lambda: []
        self.assertFalse(ops.start_all())
        self.assertEqual(calls, [('a', 'start'), ('b', 'start'), ('a', 'end')])
        self.assertEqual(ops.plan['failed_steps'][0]['node'], 'b')

    def test_the_run_is_done_when_a_node_says_so(self):
        # The crashed node finished one cell before it went off: the nodes that are on
        # have two of three in their results, and the queue says the run is done.
        ops = readiness.Ops.__new__(readiness.Ops)
        ops.a = readiness.argparse.Namespace(run_id='r')
        outs = {'a': '[["A", 12, 1, 3]] 3 1', 'b': '[["B", 12, 1, 3]] 3 0'}
        ops.lib = lambda n, script, timeout=0: 'running' if script == 'node_state' else outs[n]
        self.assertEqual(ops.progress(['a', 'b']), (2, 3, True))
        outs['a'] = '[] 0 0'
        self.assertEqual(ops.progress(['a', 'b']), (1, 3, False))

    def test_two_nodes_the_crash_comes_last(self):
        self.refused(['--nodes', 'a,b', '--run-id', 'r', '--t', '12', '--stop-at', '10', '--crash-at', '11'])

    def test_two_nodes_are_accepted_and_share_every_role(self):
        seen = {}
        orig = readiness.Ops.run
        readiness.Ops.run = lambda self: seen.update(roles=self.a.roles, nodes=self.a.nodes) or 0
        try:
            readiness.main(['--nodes', 'a,b', '--run-id', 'r', '--t', '12', '--preempt-at', '2', '--preempt-for', '1', '--stop-at', '12', '--crash-at', '20'])
        finally:
            readiness.Ops.run = orig
        self.assertEqual(seen['roles'], ('a', 'b', 'b'))
        self.assertEqual(seen['nodes'], ['a', 'b'])


class ShortLeaseReportTest(ReadinessReportTest):
    def test_short_lease_scales_the_allowed_wait(self):
        self.good_fleet()   # the crashed node's cell waits 15 min
        text, ok = rr.report(self.tmp, ledger=self.f.ledger, lease_ttl=60)
        self.assertFalse(ok)
        self.assertIn('more than the 1.0 min lease and 2 min to spare', text)


if __name__ == '__main__':
    unittest.main()
