"""Offline scheduler regression tests. No cloud credentials or number theory dependencies."""
import concurrent.futures as cf
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
PIPE = ROOT / 'muse-resume' / 'pipeline'
sys.path[:0] = [str(PIPE), str(ROOT / 'cluster')]
import qcache_reuse
import reconcile
import run_about
import s3_queue
import watch_status


# What a test run must say about itself (the worker refuses a run without it).
ABOUT = run_about.encode({
    'what': 'A worker is told to give up on one cell, so we can see how it ends when a cell has failed three times.',
    'learn': 'Whether a job with a dropped cell is reported as unfinished and is never reported as done.',
    'series': 'This is one check of the fault settings used to try the held cells rollout on a real machine.'})


class ReconcileTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.path = self.base / 'results.jsonl'
        self.cfg = self.base / 'caps.json'
        self.key = ('B', 13, 1, 7)
        self.row = dict(case='B', t=13, delta=1, L=7)

    def caps(self, version, keys):
        self.cfg.write_text(json.dumps(dict(trace_k=2, version=version, exclude=keys)))

    def test_partial_append_and_replacement(self):
        src = reconcile.Results(self.path)
        self.path.write_text('{"case":')
        self.assertFalse(src.read())
        with self.path.open('a') as f:
            f.write(json.dumps(self.row)[8:] + '\n')
        self.assertEqual(src.read(), {self.key})
        self.assertFalse(src.read())
        new = self.base / 'replacement'
        new.write_text(json.dumps(dict(self.row, L=8)) + '\n')
        new.replace(self.path)
        self.assertEqual(src.read(), {('B',13,1,8)})

    def test_archived_cells_count_as_done(self):
        # A cell kept as a file under ledger/ has no S3 marker and no main-file row,
        # yet a node must not redo it.
        arch = self.base / 'ledger'
        (arch / 't14').mkdir(parents=True)
        (arch / 't14' / 'B_14_d1_L5.json.gz').write_bytes(b'x')
        (arch / 't14' / 'B_14_d1_L5.compact.json').write_text('{}')
        self.path.write_text(json.dumps(self.row) + '\n')
        src = reconcile.Results(self.path, str(arch))
        self.assertEqual(src.read(), {self.key, ('B', 14, 1, 5)})
        self.assertEqual(src.read(), {('B', 14, 1, 5)})  # main file: only new rows
        self.assertEqual(reconcile.Results(self.path).read(), {self.key})  # no archive given
        p = reconcile.Poll(src, None, reconcile.Exclusions(None), MagicMock(), 0)
        done = set()
        p.update(done, print)
        self.assertIn(('B', 14, 1, 5), done)

    def test_version_and_rollback(self):
        c = reconcile.Exclusions(self.cfg)
        self.caps(1, [self.key])
        self.assertTrue(c.refresh())
        for version, rows in [(1, []), (2, []), (3, [self.key, ['B', 4, 3, 0]])]:
            self.caps(version, rows)
            with self.assertRaises(ValueError):
                c.refresh()
        self.assertEqual((c.version, c.keys), (1, {self.key}))

    def test_remote_poll_is_nonblocking(self):
        io = MagicMock()
        future = io.submit.return_value = cf.Future()
        queue = MagicMock()
        queue.list_done.return_value = ['B_13_d1_L7', 'other']
        p = reconcile.Poll(reconcile.Results(self.path), queue, reconcile.Exclusions(None), io, 0)
        done = set()
        p.update(done, print)
        p.update(done, print)
        io.submit.assert_called_once()
        future.set_result(reconcile.remote_done(queue))
        p.update(done, print)
        self.assertEqual(done, {self.key})

    def test_release_does_not_overwrite_successor(self):
        q = s3_queue.S3WorkQueue('s3://bucket/test', client=MagicMock())
        q._put = MagicMock()
        for session in ['other', q._session]:
            q._owned['task'] = 'claim'
            q._get_json_with_etag = lambda _: ({'session': session}, 'token')
            q.release('task')
            self.assertFalse(q.owns('task'))
        q._put.assert_called_once()
        self.assertEqual(q._put.call_args.kwargs, {'if_match':'token'})
        self.assertEqual(json.loads(q._put.call_args.args[1])['ts'], 0)

    def test_worker_drains_without_result(self):
        self.run_worker('capped')

    def test_external_completion(self):
        self.run_worker('done_elsewhere')

    def run_erroring_worker(self, env=None, test_run=False, search_ok=False):
        """One cell whose every subtask ends in an error. Returns (exit code, attempts, results file exists).
        search_ok: the search itself answers well, so only a fault hook can make the cell fail."""
        self.caps(1, [])
        q = MagicMock()
        q.ENUM_Q = str(self.base / 'missing')
        q.ENUM_Q_VERSION = 1
        q.enum_env_hash.return_value, q.enum_env_items.return_value = '0123456789ab', []
        q.degree_d.return_value = 29
        q.ceiling.side_effect = lambda *args, **kw: int(args == self.key)
        q._qcache_path.return_value = str(self.base / 'not-cached')
        q.load_or_init_split.return_value = dict(queue=[[1], [2]], complete=False, subtasks_done=0,
                                                 splits=0, Q_count=0, survivors=[])
        q.apply_spec_outcome.side_effect = lambda st, res, **kw: ('pending_atomic', st)   # as q_search does on an error
        spec = importlib.util.spec_from_file_location('test_worker_err', PIPE / 'worker.py')
        worker = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, q_search=q, stage1=MagicMock()):
            spec.loader.exec_module(worker)
        tries = []
        worker.run_spec_isolated = lambda *a: tries.append(a) or (
            {'status': 'ok'} if search_ok and len(tries) <= 10 else {'status': 'error', 'error': 'boom'})   # a stuck run ends
        worker.Poll = lambda *a: reconcile.Poll(*a, interval=0)
        results = self.path
        if test_run:          # a test run keeps its results and checkpoints in a folder named after it
            results = self.base / 'fault-test' / 'results.jsonl'
            results.parent.mkdir(exist_ok=True)
            env = dict(env or {}, PISOT_TEST_ABOUT=ABOUT)
        args = ['worker', '--workers', '1', '--t-min', '13', '--t-max', '13',
                '--caps-mode', 'certified', '--results-file', str(results)]
        if test_run:
            args += ['--test-run', 'fault-test', '--ckpt-dir', str(results.parent / 'ckpt')]
        code = 0
        with patch.object(sys, 'argv', args), patch.dict(os.environ, PISOT_EXCLUSIONS=str(self.cfg),
                PISOT_SHADOW_LEDGER='0', **(env or {})), patch.object(cf, 'ProcessPoolExecutor', cf.ThreadPoolExecutor):
            try:
                worker.main()
            except SystemExit as e:
                code = e.code
        return code, len(tries), results.exists(), worker

    def test_a_cell_dropped_after_three_errors_is_not_a_finished_job(self):
        """The cell gets no result and no done marker. The worker must not then exit 0, which makes the node
        mark the whole job done (and, on a proof job, announce the fleet as done)."""
        code, tries, wrote, worker = self.run_erroring_worker()
        self.assertEqual(tries, 3)                       # three errors, then it is dropped
        self.assertFalse(wrote)                          # no result row for it
        self.assertNotEqual(code, 0, 'exit 0 says the job is finished while a cell has no result')
        self.assertEqual(code, worker.EXIT_QUARANTINED)
        self.assertNotIn(code, (0, worker.EXIT_STOPPED, worker.EXIT_HELD_ELSEWHERE))

    def test_a_cell_the_job_asked_to_fail_is_dropped_like_one_that_failed_for_real(self):
        """PISOT_FAIL_CELL: the search is fine, the hook makes the cell fail, and the worker ends the same
        way: three tries, no result, the quarantine exit."""
        code, tries, wrote, worker = self.run_erroring_worker(env=dict(PISOT_FAIL_CELL='B13.1.7'), test_run=True,
                                                              search_ok=True)
        self.assertEqual(code, worker.EXIT_QUARANTINED)
        self.assertEqual(tries, 3)
        self.assertFalse(wrote)

    def test_the_fault_hooks_are_refused_outside_a_test_run_and_when_misspelt(self):
        for env, test_run in ((dict(PISOT_FAIL_CELL='B13.1.7'), False), (dict(PISOT_CRASH_AFTER_SEC='60'), False),
                              (dict(PISOT_FAIL_CELL='B13'), True), (dict(PISOT_CRASH_AFTER_SEC='0'), True),
                              (dict(PISOT_FAIL_CELL='B13.1.9'), True)):        # a cell this run does not search
            with self.subTest(env=env, test_run=test_run):
                code, tries, wrote, worker = self.run_erroring_worker(env=env, test_run=test_run, search_ok=True)
                self.assertEqual(code, 2)
                self.assertEqual(tries, 0)              # it refused before any search

    def run_worker(self, reason):
        self.caps(1, [])
        q = MagicMock()
        q.ENUM_Q = str(self.base / 'missing')
        q.ENUM_Q_VERSION = 1
        q.enum_env_hash.return_value, q.enum_env_items.return_value = '0123456789ab', []
        q.degree_d.return_value = 29
        q.ceiling.side_effect = lambda *args, **kw: int(args == self.key)
        q._qcache_path.return_value = str(self.base / 'not-cached')
        q.load_or_init_split.return_value = dict(queue=[[1],[2]], complete=False)
        spec = importlib.util.spec_from_file_location('test_worker', PIPE / 'worker.py')
        worker = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, q_search=q, stage1=MagicMock()):
            spec.loader.exec_module(worker)
        def run(*args):
            if reason == 'capped':
                self.caps(2, [self.key])
            else:
                self.path.write_text(json.dumps(self.row)+'\n')
            return {'discard':True}
        worker.run_spec_isolated = run
        worker.Poll = lambda *a: reconcile.Poll(*a, interval=0)
        args = ['worker','--workers','1','--t-min','13','--t-max','13',
                '--caps-mode','certified','--results-file',str(self.path)]
        log = self.base / 'events'
        with patch.object(sys, 'argv', args), patch.dict(os.environ,
                PISOT_EXCLUSIONS=str(self.cfg), PISOT_SHADOW_LEDGER_PATH=str(log),
                PISOT_SHADOW_LEDGER='1'), patch.object(cf, 'ProcessPoolExecutor', cf.ThreadPoolExecutor):
            worker.main()
        if reason == 'capped':
            self.assertFalse(self.path.exists())
        else:
            self.assertEqual(json.loads(self.path.read_text()), self.row)
        q.apply_spec_outcome.assert_not_called()
        q._archive_split.assert_called_once_with(*self.key, reason)
        events = [json.loads(line)['event'] for line in log.read_text().splitlines()]
        self.assertEqual(events.count('task_abandoned'), 1)
        self.assertEqual(events.count('subtask_discarded'), 1)

    A1, B0 = ('A', 13, 1, 2), ('B', 13, 0, 2)

    def run_twins(self, done_at=None, a1_free_at=None, qcache=False, sync=None, wait='0.3', markers=None,
                  claim_done=()):
        """Run the worker over one A1/B0 pair on a fake queue. A1 is held by
        another node; it appears in done/ at the done_at-th listing, or its lease
        lapses at the a1_free_at-th claim attempt. Returns (events, exit code, q)."""
        self.caps(1, [])
        events = []
        n = {'done': 0, 'a1': 0}
        cache = self.base / 'qcache'

        class FakeQueue:
            def __init__(self, *a, **kw): self.mine = set()
            def verify_access(self): pass
            def list_done(self):
                n['done'] += 1
                done = ['A_13_d1_L2'] if done_at and n['done'] >= done_at else []
                events.append(('list_done', tuple(done)))
                return done
            def claim_ages(self): return {}
            def get_done(self, name):
                # a done marker's record, as S3WorkQueue.get_done gives it (an Exception is raised, as a bad S3 read)
                rec = (markers or {}).get(name)
                if isinstance(rec, Exception):
                    raise rec
                return rec
            def try_claim(self, name):
                events.append(('claim', name))
                if name.startswith('A'):
                    n['a1'] += 1
                ok = bool(a1_free_at) and (name.startswith('B') or n['a1'] >= a1_free_at)
                if ok:
                    self.mine.add(name)
                return ok
            def owns(self, name): return name in self.mine
            def mark_done(self, name, row):
                events.append(('mark_done', name))
                if qcache:
                    cache.write_text('')
            def release(self, name): pass
            def release_all(self): events.append(('release_all',))
            def close(self): pass

        if claim_done:          # the claim of these cells answers 'done' (a marker written since the listing)
            def try_claim_info(self, name):
                events.append(('claim', name))
                if name in claim_done:
                    return {'claimed': False, 'kind': None, 'previous_host': None, 'reason': 'done'}
                ok = self.try_claim(name)
                return {'claimed': ok, 'kind': 'claim' if ok else None, 'previous_host': None}
            FakeQueue.try_claim_info = try_claim_info
        q = MagicMock()
        q.ENUM_Q = str(self.base / 'missing')
        q.ENUM_Q_VERSION = 1
        q.enum_env_hash.return_value, q.enum_env_items.return_value = '0123456789ab', []
        q.degree_d.return_value = 29
        q.ceiling.side_effect = lambda *args, **kw: int(args[:4] in (self.A1, self.B0))
        q._qcache_path.return_value = str(cache)
        q._split_state_path.return_value = str(self.base / 'no-split-state')   # a MagicMock path is read as fd 1
        q.load_or_init_split.side_effect = lambda case, t, delta, L, **kw: dict(
            case=case, t=t, delta=delta, L=L, queue=[], complete=True)
        q.split_result.side_effect = lambda st, **kw: dict(
            case=st['case'], t=st['t'], delta=st['delta'], L=st['L'],
            survivors=[], Q_count=0, stderr='', **qcache_reuse.row_fields())    # as q_search's rows do
        spec = importlib.util.spec_from_file_location('test_worker_b0', PIPE / 'worker.py')
        worker = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, q_search=q, stage1=MagicMock()):
            spec.loader.exec_module(worker)
        worker.Poll = lambda *a: reconcile.Poll(*a, interval=0)
        args = ['worker', '--workers', '1', '--t-min', '13', '--t-max', '13',
                '--caps-mode', 'certified', '--results-file', str(self.path),
                '--s3-queue', 's3://bucket/test']
        code = 0
        with patch.object(sys, 'argv', args), patch.dict(sys.modules,
                s3_queue=MagicMock(S3WorkQueue=FakeQueue),
                ckpt_sync=MagicMock(CheckpointSync=lambda *a, **kw: sync)), \
                patch.dict(os.environ, PISOT_EXCLUSIONS=str(self.cfg), PISOT_SHADOW_LEDGER='0',
                           PISOT_CKPT_SYNC='1' if sync else '0', PISOT_HELD_POLL_SEC='0.01',
                           PISOT_HELD_WAIT_SEC=wait), \
                patch.object(cf, 'ProcessPoolExecutor', cf.ThreadPoolExecutor):
            try:
                worker.main()
            except SystemExit as e:
                code = e.code
        return events, code, q

    def test_b0_waits_for_remote_a1_twin(self):
        """A1 held by another node: B0 is not tried until A1 is done. If the A1
        owner still holds B0 then, this node idles out with 76, not 0."""
        events, code, q = self.run_twins(done_at=3)
        first_b0 = events.index(('claim', 'B_13_d0_L2'))
        first_a1_done = events.index(('list_done', ('A_13_d1_L2',)))
        self.assertLess(first_a1_done, first_b0,
                        'B0 was claimed while its A1 twin was still running elsewhere')
        self.assertEqual(code, 76)
        q.load_or_init_split.assert_not_called()

    def test_b0_waiting_on_held_a1_still_idles_out(self):
        """A waiting B0 must not keep an idle node alive for ever, or let it
        report the job finished."""
        events, code, q = self.run_twins()
        claims = [e[1] for e in events if e[0] == 'claim']
        self.assertEqual(code, 76)
        self.assertEqual(set(claims), {'A_13_d1_L2'})
        self.assertGreater(len(claims), 1)
        q.load_or_init_split.assert_not_called()

    def test_lapsed_a1_is_taken_once_and_b0_follows(self):
        events, code, q = self.run_twins(a1_free_at=3)
        self.assertEqual(code, 0)
        self.assertEqual([e for e in events if e[0] == 'claim'],
                         [('claim', 'A_13_d1_L2')] * 3 + [('claim', 'B_13_d0_L2')])
        self.assertEqual([c.args for c in q.load_or_init_split.call_args_list],
                         [self.A1, self.B0])
        self.assertEqual([e[1] for e in events if e[0] == 'mark_done'],
                         ['A_13_d1_L2', 'B_13_d0_L2'])

    def test_b0_checkpoint_not_pulled_over_ready_qcache(self):
        for qcache, pulled in ((True, [self.A1]), (False, [self.A1, self.B0])):
            with self.subTest(qcache=qcache):
                self.path.unlink(missing_ok=True)
                (self.base / 'qcache').unlink(missing_ok=True)
                sync = MagicMock()
                sync.local_state.return_value = None
                sync.pull_if_further.return_value = 'no_remote'
                sync.snapshot.return_value = None
                _, code, _ = self.run_twins(a1_free_at=1, qcache=qcache, sync=sync)
                self.assertEqual(code, 0)
                self.assertEqual([c.args[0] for c in sync.pull_if_further.call_args_list], pulled)

    def test_qcache_filter_is_not_raced_by_plain_specs(self):
        """While a B0 cell is being filtered from the A1 qcache, idle workers must
        not also enumerate its specs (seen on E2, 2026-12-21, B13 d0 L6)."""
        self.caps(1, [])
        key = self.B0
        cache = self.base / 'qcache'
        cache.write_text('')
        def state(complete):
            return dict(case='B', t=13, delta=0, L=2, queue=[] if complete else [[1], [2], [3]],
                        complete=complete, subtasks_done=0, splits=0, Q_count=0, survivors=[])
        q = MagicMock()
        q.ENUM_Q = str(self.base / 'missing')
        q.ENUM_Q_VERSION = 1
        q.enum_env_hash.return_value, q.enum_env_items.return_value = '0123456789ab', []
        q.degree_d.return_value = 29
        q.ceiling.side_effect = lambda *args, **kw: int(args[:4] == key)
        q._qcache_path.return_value = str(cache)
        q.load_or_init_split.side_effect = lambda *a, **kw: state(False)
        q.split_result.side_effect = lambda st, **kw: dict(
            case='B', t=13, delta=0, L=2, survivors=[], Q_count=0, stderr='', **qcache_reuse.row_fields())
        spec = importlib.util.spec_from_file_location('test_worker_qc', PIPE / 'worker.py')
        worker = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, q_search=q, stage1=MagicMock()):
            spec.loader.exec_module(worker)
        def slow_filter(*a):
            worker.time.sleep(0.3)
            return 'cache_complete', state(True)
        worker.process_one_subtask = slow_filter
        plain = []
        worker.run_spec_isolated = lambda *a: plain.append(a) or {'discard': True}
        q.apply_spec_outcome.side_effect = lambda st, res, **kw: ('subtask_done', st)
        args = ['worker', '--workers', '4', '--t-min', '13', '--t-max', '13',
                '--caps-mode', 'certified', '--results-file', str(self.path)]
        with patch.object(sys, 'argv', args), patch.dict(os.environ,
                PISOT_EXCLUSIONS=str(self.cfg), PISOT_SHADOW_LEDGER='0'), \
                patch.object(cf, 'ProcessPoolExecutor', cf.ThreadPoolExecutor):
            worker.main()
        self.assertEqual(plain, [])
        self.assertEqual(len(self.path.read_text().splitlines()), 1)

    def test_watcher(self):
        self.path.write_text(json.dumps(self.row)+'\n')
        for L in (6,7,9):
            (self.base / f'split_{L}.json').write_text(json.dumps(dict(self.row, L=L, nodes_total=L)))
        with patch.object(watch_status, 'RESULTS', self.path), patch.object(
                watch_status, 'CKPT_DIR', self.base), patch.object(
                watch_status, 'ARCHIVE_DIR', self.base / 'ledger'), patch.object(
                watch_status, 'live_caps', reconcile.Exclusions(None)):
            st = watch_status.collect_state()
        self.assertEqual(st['active_nodes'], 6)
        self.assertEqual({r['reason'] for r in st['inactive_checkpoints']}, {'done','capped'})


if __name__ == '__main__':
    unittest.main()
