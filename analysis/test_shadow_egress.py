"""Checks for shadow-ledger egress (watch_status.ShadowEgress) and the
aggregator (analysis/shadow_aggregate.py). Measurement only.

Run:  python3 analysis/test_shadow_egress.py
No cloud access: uploads go to an in-memory fake.
"""
import json, os, shutil, sys, tempfile

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
sys.path.insert(0, os.path.join(REPO, 'analysis'))

import shadow_aggregate as agg  # noqa: E402
import watch_status as ws  # noqa: E402


def _ev(eid, ts='2026-12-20T00:00:00.000Z', **kw):
    rec = {'event': 'subtask_attempt', 'event_id': eid, 'run_id': 'r1',
           'ts_wall': ts, 'kind': 'spec', 'outcome': 'done',
           'phases': {'enum_sec': 3.0, 'qparts_sec': 1.0, 'filter_sec': 1.0,
                      'prefilter_sec': 0.2, 'amgm_sec': 0.3, 'lll_sec': 0.5},
           'attempt_wall_sec': 5.0, 'checkpoint_sec': 0.1}
    rec.update(kw)
    return json.dumps(rec) + '\n'


class FakeBucket:
    def __init__(self, fail=False):
        self.objects = {}
        self.fail = fail

    def upload(self, local_path, uri):
        if self.fail:
            return False
        with open(local_path, 'rb') as f:
            self.objects[uri] = f.read()
        return True


def _egress(tmp, bucket, **kw):
    return ws.ShadowEgress(os.path.join(tmp, 'shadow_ledger.jsonl'),
                           shard='aws-east2', dest_root='s3://status-bucket',
                           uploader=bucket.upload, interval_sec=60, **kw)


def test_incremental_offset_and_partial_line():
    tmp = tempfile.mkdtemp()
    try:
        bucket = FakeBucket()
        eg = _egress(tmp, bucket)
        p = eg.path
        with open(p, 'w') as f:
            f.write(_ev('a'))
            f.write(_ev('b')[:20])  # partial line, worker mid-write
        s = eg.maybe_sync(now=1000.0, force=True)
        assert len(bucket.objects) == 1, bucket.objects.keys()
        (uri, data), = bucket.objects.items()
        assert uri.startswith('s3://status-bucket/shadow/aws-east2/gen0000/part-000000000000-'), uri
        assert data.decode() == _ev('a')
        assert s['events_total'] == 1 and s['pending_bytes'] == 20, s
        # cadence: no second attempt inside the interval
        eg.maybe_sync(now=1030.0)
        assert len(bucket.objects) == 1
        # complete the partial line + one more; only the new bytes sync
        with open(p, 'a') as f:
            f.write(_ev('b')[20:])
            f.write(_ev('c', ts='2026-12-20T00:01:00.000Z'))
        s = eg.maybe_sync(now=1061.0)
        assert len(bucket.objects) == 2
        assert s['events_total'] == 3 and s['pending_bytes'] == 0, s
        assert s['last_event_ts'] == '2026-12-20T00:01:00.000Z'
        assert s['events_per_min'] == 1.97, s  # 2 events over the 61s gap
        # restart: state file restores offset, nothing re-uploads
        eg2 = _egress(tmp, bucket)
        eg2.maybe_sync(now=2000.0, force=True)
        assert len(bucket.objects) == 2
        print('[ok] incremental offset, partial line held, cadence, restart resume')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_rotation_and_truncation_bump_generation():
    tmp = tempfile.mkdtemp()
    try:
        bucket = FakeBucket()
        eg = _egress(tmp, bucket)
        with open(eg.path, 'w') as f:
            f.write(_ev('a') + _ev('b'))
        eg.maybe_sync(now=1000.0, force=True)
        # rotation: replace with a new file (new inode)
        os.rename(eg.path, eg.path + '.old')
        with open(eg.path, 'w') as f:
            f.write(_ev('c'))
        s = eg.maybe_sync(now=1061.0)
        assert s['generation'] == 1 and s['events_total'] == 3, s
        assert any('/gen0001/' in u for u in bucket.objects), bucket.objects.keys()
        # truncation in place: size shrinks below the synced offset
        with open(eg.path, 'w') as f:
            f.write(_ev('d')[:10] + '\n')
        s = eg.maybe_sync(now=1122.0)
        assert s['generation'] == 2, s
        print('[ok] rotation and truncation start a new generation')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_caps_and_failure_isolation():
    tmp = tempfile.mkdtemp()
    try:
        bucket = FakeBucket()
        eg = _egress(tmp, bucket, max_bytes=1024)
        lines = [_ev(f'e{i}') for i in range(50)]
        assert sum(len(x) for x in lines) > 1024
        with open(eg.path, 'w') as f:
            f.writelines(lines)
        eg.maybe_sync(now=1000.0, force=True)
        (data,) = bucket.objects.values()
        assert len(data) <= 1024 and data.endswith(b'\n'), len(data)
        # upload failure: offset does not advance, retry uploads same chunk
        bucket.fail = True
        eg.maybe_sync(now=1061.0)
        n_before = len(bucket.objects)
        bucket.fail = False
        eg.maybe_sync(now=1122.0)
        assert len(bucket.objects) == n_before + 1
        # uploader raising is swallowed, never propagates into the watcher
        def boom(_p, _u):
            raise RuntimeError('cloud down')
        eg.uploader = boom
        assert eg.maybe_sync(now=1183.0) is not None
        # disabled egress is a no-op with no summary
        off = ws.ShadowEgress(eg.path, 'x', 's3://b', bucket.upload, enabled=False)
        assert off.maybe_sync(now=1.0, force=True) is None
        print('[ok] byte cap, failure keeps offset, exceptions isolated, kill-switch')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_aggregator_dedupe_order_summary():
    a, b, c = _ev('a'), _ev('b', outcome='timeout'), _ev('c')
    la, lb = len(a.encode()), len(b.encode())
    chunks = [
        # deliberately out of order, with a duplicate of b and junk keys
        (f'shadow/aws-east2/gen0000/part-{la + lb:012d}-{la + lb + len(c):012d}.jsonl', c),
        (f'shadow/aws-east2/gen0000/part-{0:012d}-{la + lb:012d}.jsonl', a + b),
        (f'shadow/aws-east2/gen0000/part-{la:012d}-{la + lb:012d}.jsonl', b),
        ('status_aws_east2.json', '{}'),
        ('shadow/gcp/gen0000/part-000000000000-000000000050.jsonl',
         json.dumps({'event': 'run_start', 'event_id': 'rs',
                     'ts_wall': '2026-12-19T23:59:00.000Z'}) + '\n'),
    ]
    events, stats = agg.merge_chunks(chunks)
    assert [r['event_id'] for _s, _l, r in events] == ['rs', 'a', 'b', 'c'], events
    assert stats['duplicates'] == 1 and stats['ignored_keys'] == 1, stats
    s = agg.summarize(events)
    assert s['spec_attempts'] == 3 and s['timeout_rate'] == round(1 / 3, 4), s
    assert s['phase_share_pct'] == {'enum_sec': 60.0, 'qparts_sec': 20.0,
                                     'filter_sec': 20.0}, s
    assert s['by_type'] == {'run_start': 1, 'subtask_attempt': 3}, s
    print('[ok] aggregator dedupes, orders, phase shares + timeout rate')


if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
    print('all checks passed')
