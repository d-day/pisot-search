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
import reconcile
import s3_queue
import watch_status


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

    def run_worker(self, reason):
        self.caps(1, [])
        q = MagicMock()
        q.ENUM_Q = str(self.base / 'missing')
        q.ENUM_Q_VERSION = 1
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

    def test_b0_waits_for_remote_a1_twin(self):
        """A1 held by another node: this node must not claim the B0 twin until
        A1 is done (the A1 owner pairs B0 with it and filters it from its
        qcache).  Afterwards a failed B0 claim just drops it."""
        self.caps(1, [])
        a1, b0 = ('A', 13, 1, 2), ('B', 13, 0, 2)
        events = []
        remote = {'done_calls': 0}

        class FakeQueue:
            def __init__(self, *a, **kw): pass
            def verify_access(self): pass
            def list_done(self):
                remote['done_calls'] += 1
                done = ['A_13_d1_L2'] if remote['done_calls'] >= 3 else []
                events.append(('list_done', tuple(done)))
                return done
            def try_claim(self, name):
                events.append(('claim', name))
                return False      # A1: held elsewhere; B0: owner pre-claimed it
            def owns(self, name): return False
            def release(self, name): pass
            def release_all(self): pass
            def close(self): pass

        fake_s3 = MagicMock(S3WorkQueue=FakeQueue)
        q = MagicMock()
        q.ENUM_Q = str(self.base / 'missing')
        q.ENUM_Q_VERSION = 1
        q.degree_d.return_value = 29
        q.ceiling.side_effect = lambda *args, **kw: int(args[:4] in (a1, b0))
        q._qcache_path.return_value = str(self.base / 'not-cached')
        spec = importlib.util.spec_from_file_location('test_worker_b0', PIPE / 'worker.py')
        worker = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, q_search=q, stage1=MagicMock()):
            spec.loader.exec_module(worker)
        worker.Poll = lambda *a: reconcile.Poll(*a, interval=0)
        args = ['worker', '--workers', '1', '--t-min', '13', '--t-max', '13',
                '--caps-mode', 'certified', '--results-file', str(self.path),
                '--s3-queue', 's3://bucket/test']
        with patch.object(sys, 'argv', args), patch.dict(sys.modules, s3_queue=fake_s3), \
                patch.dict(os.environ, PISOT_EXCLUSIONS=str(self.cfg),
                           PISOT_SHADOW_LEDGER='0'), \
                patch.object(cf, 'ProcessPoolExecutor', cf.ThreadPoolExecutor), \
                patch.object(worker.time, 'sleep', lambda s: None):
            worker.main()
        claims = [e[1] for e in events if e[0] == 'claim']
        self.assertEqual(claims[0], 'A_13_d1_L2')
        self.assertIn('B_13_d0_L2', claims)
        first_b0 = events.index(('claim', 'B_13_d0_L2'))
        first_a1_done = events.index(('list_done', ('A_13_d1_L2',)))
        self.assertLess(first_a1_done, first_b0,
                        'B0 was claimed while its A1 twin was still running elsewhere')
        q.load_or_init_split.assert_not_called()

    def test_watcher(self):
        self.path.write_text(json.dumps(self.row)+'\n')
        for L in (6,7,9):
            (self.base / f'split_{L}.json').write_text(json.dumps(dict(self.row, L=L, nodes_total=L)))
        with patch.object(watch_status, 'RESULTS', self.path), patch.object(
                watch_status, 'CKPT_DIR', self.base), patch.object(
                watch_status, 'live_caps', reconcile.Exclusions(None)):
            st = watch_status.collect_state()
        self.assertEqual(st['active_nodes'], 6)
        self.assertEqual({r['reason'] for r in st['inactive_checkpoints']}, {'done','capped'})


if __name__ == '__main__':
    unittest.main()
