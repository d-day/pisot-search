"""Checks for the readiness report (analysis/readiness_report.py) and the
argument checks of its driver (cluster/ops/readiness.py), on made-up node folders.

Run:  python3 -m unittest analysis.test_readiness_report -v
"""
import datetime, io, json, os, shutil, sys, tempfile, time, unittest
from contextlib import redirect_stderr, redirect_stdout

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, 'analysis'))
sys.path.insert(0, os.path.join(REPO, 'cluster', 'ops'))
import readiness_report as rr  # noqa: E402
import readiness  # noqa: E402
sys.path.insert(0, os.path.join(REPO, 'cluster'))
import run_about  # noqa: E402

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

    def test_a_failed_step_fails_the_report(self):
        self.good_fleet()
        self.f.plan['failed_steps'] = [{'step': 'stop', 'node': 'pre', 'why': 'stop.sh failed (1)'}]
        self.f.write_plan()
        text, ok = rr.report(self.tmp, ledger=self.f.ledger)
        self.assertFalse(ok)
        self.assertIn('step stop on pre failed', text)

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

    def accepted(self, argv):
        seen = {}
        orig = readiness.Ops.run
        readiness.Ops.run = lambda self: seen.update(a=self.a) or 0
        try:
            readiness.main(argv)
        finally:
            readiness.Ops.run = orig
        return seen['a']

    def ops(self, argv, **extra):
        """An Ops for these arguments, with nothing that reaches a node or S3."""
        ops = readiness.Ops(self.accepted(argv))
        ops.save = lambda: None
        for k, v in extra.items():
            setattr(ops, k, v)
        return ops

    def test_needs_different_nodes_and_work(self):
        self.refused(['--nodes', 'a', '--run-id', 'r', '--t', '12'])
        self.refused(['--nodes', 'a,a,b', '--run-id', 'r', '--t', '12'])
        self.refused(['--nodes', 'a,b,c', '--run-id', 'r'])
        # More than three nodes is the point of the job path: extra nodes are steady.
        a = self.accepted(['--nodes', 'a,b,c,d', '--run-id', 'r', '--t', '12'])
        self.assertEqual(a.role_of, {'a': 'steady', 'b': 'preempt', 'c': 'crash', 'd': 'steady'})

    def test_roles_from_a_list(self):
        a = self.accepted(['--nodes', 'a,b,c,d,e', '--roles', 'steady,crash,preempt,steady,crash',
                           '--run-id', 'r', '--t', '12'])
        self.assertEqual(a.roles, ('a', 'c', 'b'))
        ops = readiness.Ops(a)
        crashes = [(m, n) for m, w, n in ops.schedule() if w == 'crash']
        self.assertEqual(crashes, [(20, 'b'), (20, 'e')])      # two crashes at once
        self.refused(['--nodes', 'a,b,c', '--roles', 'steady,steady,crash', '--run-id', 'r', '--t', '12'])
        self.refused(['--nodes', 'a,b,c', '--roles', 'preempt,crash,crash', '--run-id', 'r', '--t', '12'])
        self.refused(['--nodes', 'a,b', '--roles', 'steady,sleepy', '--run-id', 'r', '--t', '12'])

    def test_preempted_node_back_before_its_stop(self):
        self.refused(['--nodes', 'a,b,c', '--run-id', 'r', '--t', '12',
                      '--preempt-at', '20', '--preempt-for', '15', '--stop-at', '30'])

    def test_short_lease_is_refused_on_the_job_path(self):
        # A test job has no lease setting (cluster/jobs.py drops PISOT_TEST_*), so a short
        # lease could not reach the nodes; the report keeps scaling its wait (below).
        self.refused(['--nodes', 'a,b,c', '--run-id', 'r', '--t', '11', '--lease-ttl', '60'])
        self.accepted(['--nodes', 'a,b,c', '--run-id', 'r', '--t', '11', '--lease-ttl', '1800'])

    def test_the_job_names_the_work_the_nodes_and_the_about_text(self):
        ops = self.ops(['--nodes', 'a,b,c,d', '--run-id', 'ready-9', '--cells', 'A12.1.3,B12.1.3', '--by', 'x'])
        args = ops.job_args()
        self.assertEqual(args[:2], ['start', 'ready-9'])
        self.assertIn('--node', args)
        self.assertEqual([args[i + 1] for i, v in enumerate(args) if v == '--node'], ['a', 'b', 'c', 'd'])
        i = args.index('--cells')
        self.assertEqual(args[i + 1:i + 3], ['A12.1.3', 'B12.1.3'])
        self.assertNotIn('--t', args)
        self.assertEqual(args[args.index('--priority') + 1], '0')
        # The default description passes the dashboard's own rules.
        self.assertEqual(run_about.problems({'what': ops.a.what, 'learn': ops.a.learn,
                                             'series': ops.a.series}), [])
        self.assertTrue(ops.a.what.startswith('Four machines'))

    def test_a_failed_step_is_written_down_and_the_run_goes_on(self):
        ops = readiness.Ops.__new__(readiness.Ops)
        ops.plan = {'events': []}
        ops.dry = True
        ops.save = lambda: None
        ops.start = lambda node: (_ for _ in ()).throw(SystemExit(f'{node}: did not start'))
        ops.step('resume', 'n1')
        self.assertEqual(ops.plan['failed_steps'][0]['node'], 'n1')

    def test_a_refused_node_starts_nothing(self):
        calls = []

        class Store:
            def get(self, job_id):
                return None

            def nodes(self):
                return {'a': {'ts': time.time(), 'job': None},
                        'b': {'ts': time.time(), 'job': 'someone-elses-job'}}   # c never reported
        ops = self.ops(['--nodes', 'a,b,c', '--run-id', 'r', '--t', '12'],
                       lib=lambda n, script, timeout=0: 'aws|c7i.8xlarge' if script.startswith('echo') else '',
                       ops=lambda *args, check=True: calls.append(args) or 0,
                       store=lambda: Store())
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(ops.run(), 1)
        self.assertEqual(calls, [])                    # no job added, no node started
        self.assertIn('b: is working on job someone-elses-job', out.getvalue())
        self.assertIn('c: has never reported to the job list', out.getvalue())
        self.assertEqual(ops.plan['machines']['a'], 'c7i.8xlarge')

    def test_this_pc_cannot_take_part(self):
        ops = self.ops(['--nodes', 'a,b,c', '--run-id', 'r', '--t', '12', '--dry-run'],
                       lib=lambda n, script, timeout=0: 'local|' if n == 'c' else 'gcp|c4-highcpu-32')
        self.assertTrue(any('this PC' in r for r in ops.preflight()))

    def test_the_run_is_done_when_a_node_says_so(self):
        # The crashed node finished one cell before it went off: the nodes that are on
        # have two of three in their results, and the queue says the run is done.
        ops = readiness.Ops.__new__(readiness.Ops)
        ops.a = readiness.argparse.Namespace(run_id='r')
        outs = {'a': '[["A", 12, 1, 3]] 3 1 2.5', 'b': '[["B", 12, 1, 3]] 3 0 -1.0'}
        ops.lib = lambda n, script, timeout=0: 'running' if script == 'node_state' else outs[n]
        self.assertEqual(ops.progress(['a', 'b']), (2, 3, True, {'a': 2.5}, ['a', 'b']))
        outs['a'] = '[] 0 0 -1'
        self.assertEqual(ops.progress(['a', 'b']), (1, 3, False, {}, ['a', 'b']))

    def test_the_budget_counts_from_the_first_reading(self):
        ops = self.ops(['--nodes', 'a,b,c', '--run-id', 'r', '--t', '12', '--budget', '4'])
        self.assertEqual(ops.over_budget({'a': 10.0, 'b': 3.0}), [])
        self.assertEqual(ops.over_budget({'a': 13.9, 'b': 7.5}), ['b'])
        self.assertEqual(ops.plan['spend']['a'], [10.0, 13.9])

    def test_the_dry_run_calls_nothing_outside(self):
        seen = []
        orig = readiness.subprocess.run
        readiness.subprocess.run = lambda cmd, **kw: seen.append(cmd) or \
            type('R', (), {'returncode': 0, 'stdout': 'aws|c7i.8xlarge'})()
        try:
            ops = readiness.Ops(self.accepted(['--nodes', 'a,b,c,d', '--run-id', 'r', '--t', '12', '--dry-run']))
            ops.store = lambda: self.fail('the dry run read the job list')
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(ops.run(), 0)
        finally:
            readiness.subprocess.run = orig
        # Only the local reads of the cluster files ran; every step was printed instead.
        self.assertTrue(all('echo "$PROVIDER' in c[2] for c in seen), seen)
        text = out.getvalue()
        for want in ('job.py start r', 'start.sh d --no-wait', 'node_stop_cloud', 'stop.sh b',
                     'sysrq-trigger', 'start.sh c', 'copy $NODE_HOME/data/speculative/r'):
            self.assertIn(want, text)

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


class BringupTest(unittest.TestCase):
    """The bring-up check (cluster/ops/bringup.py), with every outside call stubbed."""
    GOOD_ENV = {'PISOT_JOBS': True, 'PISOT_HOLD': '0', 'PISOT_IDLE_GRACE_MIN': '40',
                'PISOT_BUDGET_USD': '30', 'PISOT_COST_LEDGER': True}

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def make(self, argv, state='stopped', reports=None, status=None, start_rc=0, stop_rc=0):
        """A Bringup whose cluster reads, node states, ssh reads, job list, start.sh and
        stop.sh are all stubbed. Records the ops scripts it ran in .calls."""
        import bringup
        a = None

        def capture(self_):
            nonlocal a
            a = self_.a
            return 0
        orig = bringup.Bringup.run
        bringup.Bringup.run = capture
        try:
            bringup.main(argv + ['--runs-dir', self.tmp, '--poll', '0', '--run-id', 'b1'])
        finally:
            bringup.Bringup.run = orig
        b = bringup.Bringup(a)
        b.calls, b.states = [], dict(state) if isinstance(state, dict) else {}
        status = status if status is not None else {
            'env': dict(self.GOOD_ENV), 'service': 'active', 'queue': 'ok', 'cum_usd': 1.0,
            'post': {'kind': 'default', 'result': 'passed', 'seconds': 21, 'line': 'self-test (fast) passed in 21 s'}}
        reports = {} if reports is None else reports

        def lib(node, script, timeout=1200):
            if script.startswith('echo'):
                return {'here': 'local||'}.get(node, 'aws|c7i.8xlarge|0.40')
            if script == 'node_state':
                return b.states.get(node, state if isinstance(state, str) else 'stopped')
            if 'base64 -d' in script:
                b.calls.append(('status', node))
                return '' if status == 'unreadable' else json.dumps(status)
            return ''

        def ops(script, *args, check=True):
            b.calls.append((script, args[0]))
            if script == 'start.sh':
                b.states[args[0]] = 'running'
                return start_rc
            if script == 'stop.sh':
                if not stop_rc:
                    b.states[args[0]] = 'stopped'
                return stop_rc
            return 0

        class Store:
            def nodes(self_):
                if reports == 'unreadable':
                    raise RuntimeError('no list')
                now = time.time()
                return {n: dict(r, ts=r.get('ts', now + 1)) for n, r in reports.items()}
        b.lib, b.ops, b.store = lib, ops, (lambda: Store())
        return b

    def run_quiet(self, b):
        with redirect_stdout(io.StringIO()) as out:
            rc = b.run()
        return rc, out.getvalue()

    def plan(self):
        with open(os.path.join(self.tmp, 'b1', 'plan.json')) as f:
            return json.load(f)

    def test_preflight_refusals_start_nothing(self):
        cases = [
            ({'nodes': 'a,here'}, {}, 'stopped', 'this PC cannot take part'),
            ({'nodes': 'a'}, {'a': {'job': 'proof-t14'}}, 'stopped', 'working on job proof-t14'),
            ({'nodes': 'a'}, {}, 'running', 'not off'),
            ({'nodes': 'a'}, 'unreadable', 'stopped', 'job list cannot be read'),
        ]
        for argv, reports, state, why in cases:
            b = self.make(['--nodes', argv['nodes']], state=state, reports=reports)
            rc, out = self.run_quiet(b)
            self.assertEqual(rc, 1, why)
            self.assertIn(why, out)
            self.assertIn('nothing was started', out)
            self.assertEqual([c for c in b.calls if c[0] in ('start.sh', 'stop.sh')], [], why)

    def test_settings_ok_wrong_and_could_not_read(self):
        import bringup
        good = {'env': dict(self.GOOD_ENV), 'queue': 'ok'}
        rows = {r['setting']: r for r in bringup.check_settings('a', good, True, need_ledger=True)}
        self.assertEqual({r['status'] for r in rows.values()}, {'ok'})
        self.assertFalse(any(r['blocks'] for r in rows.values()))
        bad = {'env': {'PISOT_HOLD': '1', 'PISOT_BUDGET_USD': '270'}, 'queue': 'denied'}
        rows = {r['setting']: r for r in bringup.check_settings('a', bad, False, need_ledger=True)}
        for name in ('PISOT_JOBS', 'PISOT_HOLD', 'PISOT_IDLE_GRACE_MIN', 'PISOT_BUDGET_USD',
                     'PISOT_COST_LEDGER', 'queue permission'):
            self.assertEqual(rows[name]['status'], 'wrong', name)
            self.assertTrue(rows[name]['change'], name)
        self.assertIn('release.sh a', rows['PISOT_HOLD']['change'])
        self.assertIn('PISOT_IDLE_GRACE_MIN=40', rows['PISOT_IDLE_GRACE_MIN']['change'])
        self.assertEqual(rows['PISOT_IDLE_GRACE_MIN']['value'], '30 (default)')
        self.assertIn('PISOT_BUDGET_USD=30', rows['PISOT_BUDGET_USD']['change'])
        rows = bringup.check_settings('a', None, False)
        self.assertEqual({r['status'] for r in rows}, {'could not read'})
        self.assertTrue(all(r['blocks'] for r in rows))
        # Without --estimate a missing cost ledger does not block.
        no_ledger = {'env': {k: v for k, v in self.GOOD_ENV.items() if k != 'PISOT_COST_LEDGER'}, 'queue': 'ok'}
        rows = {r['setting']: r for r in bringup.check_settings('a', no_ledger, True)}
        self.assertFalse(rows['PISOT_COST_LEDGER']['blocks'])

    def test_a_good_node_is_ready_and_off_again(self):
        b = self.make(['--nodes', 'a', '--estimate'], reports={'a': {'job': None}})
        rc, out = self.run_quiet(b)
        self.assertEqual(rc, 0, out)
        p = self.plan()
        self.assertTrue(p['ready'])
        self.assertEqual(p['nodes']['a']['states'], ['on', 'self-test passed', 'reported to the job list', 'off'])
        self.assertEqual(p['nodes']['a']['post']['seconds'], 21)
        self.assertTrue(os.path.exists(os.path.join(self.tmp, 'b1', 'report.md')))

    def test_a_node_is_stopped_even_when_a_step_failed(self):
        failed_post = {'env': dict(self.GOOD_ENV), 'queue': 'ok', 'cum_usd': 1.0,
                       'post': {'result': 'failed', 'line': 'self-test FAILED: DIFFERENCE'}}
        for kw in ({'status': failed_post}, {'status': 'unreadable', 'reports': {'a': {'job': None}}},
                   {'start_rc': 1}):
            b = self.make(['--nodes', 'a,b', '--post-wait', '0'], **kw)
            rc, out = self.run_quiet(b)
            self.assertEqual(rc, 1, kw)
            stops = [c[1] for c in b.calls if c[0] == 'stop.sh']
            self.assertEqual(stops, ['a', 'b'], kw)
            self.assertFalse(self.plan()['ready'], kw)

    def test_a_node_that_took_up_another_job_is_left_on(self):
        reports = {'b': {'job': None}}
        b = self.make(['--nodes', 'a,b'], reports=reports)
        preflight = b.preflight

        def free_at_the_start():        # then it takes up a job while on
            out = preflight()
            reports['a'] = {'job': 'proof-t14'}
            return out
        b.preflight = free_at_the_start
        rc, out = self.run_quiet(b)
        self.assertEqual(rc, 1)
        self.assertEqual([c[1] for c in b.calls if c[0] == 'stop.sh'], ['b'])
        self.assertIn('left on', ' '.join(self.plan()['nodes']['a']['states']))

    def test_the_budget_stops_the_node(self):
        import bringup
        status = {'env': dict(self.GOOD_ENV), 'queue': 'ok', 'cum_usd': 1.0,
                  'post': {'result': 'running'}}
        b = self.make(['--nodes', 'a', '--budget', '0.5', '--post-wait', '3600'], status=status)
        readings = iter([1.0, 1.2, 1.7])

        def climbing(node):
            s = dict(status)
            s['cum_usd'] = next(readings, 1.7)
            b.calls.append(('status', node))
            return s
        b.status = climbing
        orig = bringup.time.sleep
        bringup.time.sleep = lambda s: None
        try:
            rc, out = self.run_quiet(b)
        finally:
            bringup.time.sleep = orig
        self.assertEqual(rc, 1)
        p = self.plan()
        self.assertIn('budget', ' '.join(f['step'] for f in p['failed_steps']))
        self.assertEqual([c[1] for c in b.calls if c[0] == 'stop.sh'], ['a'])
        self.assertEqual(len([c for c in b.calls if c[0] == 'status']), 3)   # no settings read after

    def test_a_held_node_is_not_waited_for(self):
        held = {'env': dict(self.GOOD_ENV, PISOT_HOLD='1'), 'queue': 'ok', 'cum_usd': 1.0,
                'post': {'result': 'passed', 'seconds': 20}}
        b = self.make(['--nodes', 'a', '--post-wait', '3600'], status=held)
        t = time.time()
        rc, out = self.run_quiet(b)
        self.assertLess(time.time() - t, 30)
        self.assertEqual(rc, 1)
        rows = {r['setting']: r for r in self.plan()['nodes']['a']['settings']}
        self.assertEqual(rows['PISOT_HOLD']['status'], 'wrong')
        self.assertEqual([c[1] for c in b.calls if c[0] == 'stop.sh'], ['a'])

    def test_readiness_bringup_flag_and_dry_run_call_nothing_outside(self):
        import bringup
        seen = []
        orig = readiness.subprocess.run
        readiness.subprocess.run = lambda cmd, **kw: seen.append(cmd) or \
            type('R', (), {'returncode': 0, 'stdout': 'aws|c7i.8xlarge|0.40'})()
        orig_store = bringup.Bringup.store
        bringup.Bringup.store = lambda self: self.fail('the dry run read the job list')
        try:
            with redirect_stdout(io.StringIO()) as out:
                rc = readiness.main(['--bringup', '--nodes', 'a,b', '--dry-run', '--runs-dir', self.tmp])
        finally:
            readiness.subprocess.run = orig
            bringup.Bringup.store = orig_store
        self.assertEqual(rc, 0)
        self.assertTrue(all('echo "$PROVIDER' in c[2] for c in seen), seen)
        self.assertEqual(os.listdir(self.tmp), [])       # nothing written
        text = out.getvalue()
        for want in ('node_state', 'start.sh a', 'base64 -d | sudo python3 -', 'stop.sh a', 'start.sh b',
                     'stop.sh b', 'would write plan.json'):
            self.assertIn(want, text)


class ShortLeaseReportTest(ReadinessReportTest):
    def test_short_lease_scales_the_allowed_wait(self):
        self.good_fleet()   # the crashed node's cell waits 15 min
        text, ok = rr.report(self.tmp, ledger=self.f.ledger, lease_ttl=60)
        self.assertFalse(ok)
        self.assertIn('more than the 1.0 min lease and 2 min to spare', text)


if __name__ == '__main__':
    unittest.main()
