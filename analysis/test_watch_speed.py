"""Checks for the 1s status pipeline (docs/DASHBOARD_SPEED_PLAN.md).

Run: python3 analysis/test_watch_speed.py

- incremental ledger parsing equals a full reparse (growth, torn final
  line, truncation, replacement, in-place rewrite);
- collect_state on the incremental index equals collect_state from scratch;
- checkpoint cache invalidates on mtime/size change;
- the publish loop's period is the interval, not interval + tick;
- the publisher never blocks the tick and always ends on the newest payload;
- action events are counted once across watcher restarts at a 1s cadence;
- dashboard poll default/floor, per-feed stale window and heartbeat beat
  (JS, skipped if node is unavailable).
"""
import datetime
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
os.environ.pop('PISOT_S3_QUEUE', None)

import watch_status as ws  # noqa: E402
from reconcile import Exclusions  # noqa: E402


def _row(case, t, delta, L, statuses, nodes=1000):
    return {
        'case': case, 't': t, 'delta': delta, 'L': L,
        'Q_count': 10 * len(statuses) + L,
        'split': {'nodes_total': nodes, 'subtasks': 3},
        'survivors': [{'Q': [i + 1, L, -i], 'A': [1, 2, 3],
                       'lll_status': st} for i, st in enumerate(statuses)],
    }


ROWS = [
    _row('A', 8, 0, 2, ['EMPTY', 'EMPTY']),
    _row('B', 8, 1, 3, ['EMPTY', 'BUDGET_EXCEEDED', 'FOUND']),
    _row('A', 9, 1, 2, []),
    _row('B', 9, 0, 4, ['ERROR', None]),
    _row('A', 13, 1, 2, ['EMPTY', 'BUDGET_EXCEEDED', 'BUDGET_EXCEEDED']),
    _row('A', 13, 1, 2, ['EMPTY']),  # duplicate row for one cell
    _row('A', 30, 0, 9, ['BUDGET_EXCEEDED']),  # outside the universe
]


def _full_parse(path):
    """The pre-index watcher: reparse every line, skip torn/blank lines."""
    out = []
    if not os.path.exists(path):
        return out
    with open(path) as f:
        for line in f:
            if not line.strip():
                continue
            try:
                out.append(ws._compact_row(json.loads(line)))
            except ValueError:
                continue
    return out


def _same(index, path):
    got = index.refresh()
    want = _full_parse(path)
    assert got == want, (len(got), len(want))
    return got


def test_incremental_equals_full():
    tmp = tempfile.mkdtemp()
    try:
        path = os.path.join(tmp, 'results.jsonl')
        idx = ws.LedgerIndex(path)
        assert idx.refresh() == []  # missing file
        lines = [json.dumps(r) for r in ROWS]
        with open(path, 'w') as f:
            f.write('\n'.join(lines[:3]) + '\n')
        assert len(_same(idx, path)) == 3
        assert idx.reparses == 1
        # Growth: only appended lines are parsed.
        with open(path, 'a') as f:
            f.write(lines[3] + '\n\n')
        assert len(_same(idx, path)) == 4
        # Torn final line (worker mid-write): skipped, as a full parse does.
        half = len(lines[4]) // 2
        with open(path, 'a') as f:
            f.write(lines[4][:half])
        assert len(_same(idx, path)) == 4
        # Completed without its newline yet: valid JSON, provisionally
        # included (a full parse reads it too), but not committed.
        with open(path, 'a') as f:
            f.write(lines[4][half:])
        assert len(_same(idx, path)) == 5
        with open(path, 'a') as f:
            f.write('\n' + lines[5] + '\n' + lines[6] + '\n')
        assert len(_same(idx, path)) == 7
        assert idx.reparses == 1, idx.reparses  # never reparsed while growing
        # Truncation (file shorter than the parsed offset).
        with open(path, 'w') as f:
            f.write('\n'.join(lines[:2]) + '\n')
        assert len(_same(idx, path)) == 2
        assert idx.reparses == 2
        # Replacement by rename (new inode), same length, other content.
        alt = os.path.join(tmp, 'alt.jsonl')
        swapped = [lines[1], lines[0]]
        with open(alt, 'w') as f:
            f.write('\n'.join(swapped) + '\n')
        os.replace(alt, path)
        got = _same(idx, path)
        assert [r['case'] for r in got] == ['B', 'A']
        # In-place rewrite keeping the size: head bytes changed.
        with open(path, 'r+') as f:
            f.write(lines[1].replace('"B"', '"A"', 1))
        got = _same(idx, path)
        assert [r['case'] for r in got] == ['A', 'A']
        # In-place rewrite of the last committed line only (head unchanged).
        with open(path, 'w') as f:
            f.write('\n'.join(lines[:4]) + '\n')
        _same(idx, path)
        with open(path, 'r+') as f:
            f.seek(len('\n'.join(lines[:3])) + 1)
            f.write(lines[3].replace('"ERROR"', '"EMPTY"', 1)[:len(lines[3])])
        got = _same(idx, path)
        assert got[3]['n_empty'] == 1, got[3]
        print('[ok] incremental ledger == full reparse (growth, torn, '
              'truncate, replace, rewrite)')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_compact_certificate_matches_full_rows():
    resolved = {ws._surv_key(('A', 13, 1, 2), [2, 2, -1]): 'EMPTY'}
    capped = lambda case, t, delta, L: L > 12
    done = {('A', 8, 0, 2), ('B', 8, 1, 3)}
    full = ws.certificate_by_t(ROWS, done, capped, resolved)
    crows = [ws._compact_row(r) for r in ROWS]
    fast = ws._certificate_from_compact(crows, done, capped, resolved)
    assert full == fast
    # Cached fingerprints follow newly arriving recheck evidence.
    resolved[ws._surv_key(('A', 13, 1, 2), [3, 2, -2])] = 'EMPTY'
    again = ws._certificate_from_compact(crows, done, capped, resolved)
    assert again == ws.certificate_by_t(ROWS, done, capped, resolved)
    rec13 = {r['t']: r for r in again}[13]['records']['A_13_d1_L2']
    assert rec13['undecided'] == 0 and rec13['rows'] == 2, rec13
    assert again != fast
    # Settled rows drop their status list; unsettled rows keep it.
    assert crows[0]['raw'] is None and crows[1]['raw'] is not None
    print('[ok] compact certificate == full-row certificate, cache follows evidence')


def _fresh_collect():
    ws._ledgers.clear()
    ws._ckpt_cache.clear()
    ws._expected_cache.clear()
    st = ws.collect_state()
    st.pop('rows')
    return st


def test_collect_state_incremental_equals_fresh():
    tmp = tempfile.mkdtemp()
    old = (ws.RESULTS, ws.CKPT_DIR, ws.live_caps, ws.RECERT_PATHS, ws.ARCHIVE_DIR)
    try:
        ws.RESULTS = os.path.join(tmp, 'results.jsonl')
        ws.CKPT_DIR = os.path.join(tmp, 'ckpt')
        ws.ARCHIVE_DIR = os.path.join(tmp, 'ledger')   # not the real archive
        os.makedirs(ws.CKPT_DIR)
        ws.live_caps = Exclusions(None)
        ws.RECERT_PATHS = [os.path.join(tmp, 'recert.jsonl')]
        with open(ws.CKPT_DIR + '/split_A_13_d1_L5.json', 'w') as f:
            json.dump({'case': 'A', 't': 13, 'delta': 1, 'L': 5,
                       'nodes_total': 77, 'subtasks_done': 999,
                       'queue': [1], 'surv_count': 4, 'dead_pisots': 1,
                       'valid_pisots': 0, 'Q_count': 5}, f)
        ws._ledgers.clear()
        for i, r in enumerate(ROWS):
            with open(ws.RESULTS, 'a') as f:
                f.write(json.dumps(r) + '\n')
            inc = ws.collect_state()
            inc.pop('rows')
            fresh = _fresh_collect()
            for st in (inc, fresh):
                for a in st['active_tasks']:
                    a.pop('ckpt_age_sec')
            assert inc == fresh, i
        # Recheck evidence arriving later changes the certificate the same way.
        with open(ws.RECERT_PATHS[0], 'w') as f:
            f.write(json.dumps({'key': ws._surv_key(('B', 8, 1, 3), [2, 3, -1]),
                                'status': 'EMPTY'}) + '\n')
        inc = ws.collect_state()
        inc.pop('rows')
        fresh = _fresh_collect()
        for st in (inc, fresh):
            for a in st['active_tasks']:
                a.pop('ckpt_age_sec')
        assert inc == fresh
        a = inc['active_tasks'][0]
        # 999/1000 subtasks: never rounds to 100%.
        assert a['pct'] == 99.9 and a['pending_lll'] == 3, a
        print('[ok] collect_state incremental == from scratch at every step')
    finally:
        ws.RESULTS, ws.CKPT_DIR, ws.live_caps, ws.RECERT_PATHS, ws.ARCHIVE_DIR = old
        ws._ledgers.clear()
        ws._ckpt_cache.clear()
        ws._expected_cache.clear()
        shutil.rmtree(tmp, ignore_errors=True)


def test_checkpoint_cache_invalidation():
    tmp = tempfile.mkdtemp()
    try:
        p = os.path.join(tmp, 'split_A_13_d1_L5.json')
        with open(p, 'w') as f:
            json.dump({'nodes_total': 10}, f)
        os.utime(p, ns=(1_000_000_000_000, 1_000_000_000_000))
        d1, _ = ws._read_checkpoint(p)
        d2, _ = ws._read_checkpoint(p)
        assert d1 is d2 and d1['nodes_total'] == 10  # unchanged: cached
        # Same size, new mtime: reparsed.
        with open(p, 'w') as f:
            json.dump({'nodes_total': 20}, f)
        os.utime(p, ns=(2_000_000_000_000, 2_000_000_000_000))
        d3, _ = ws._read_checkpoint(p)
        assert d3['nodes_total'] == 20
        # Same mtime, new size: reparsed.
        with open(p, 'w') as f:
            json.dump({'nodes_total': 300}, f)
        os.utime(p, ns=(2_000_000_000_000, 2_000_000_000_000))
        d4, _ = ws._read_checkpoint(p)
        assert d4['nodes_total'] == 300
        print('[ok] checkpoint cache invalidates on mtime or size change')
    finally:
        ws._ckpt_cache.clear()
        shutil.rmtree(tmp, ignore_errors=True)


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        assert s >= 0
        self.t += s


def test_schedule_period_is_interval():
    clk = FakeClock()
    starts = []
    cost = [0.3, 0.3, 2.5, 0.2, 0.3, 0.3]

    def tick():
        starts.append(clk.t)
        clk.t += cost[len(starts) - 1]
        if len(starts) == 4:
            raise RuntimeError('one bad tick')

    errors = []
    n = ws.schedule_loop(tick, 1.0, clock=clk, sleep=clk.sleep,
                         max_ticks=len(cost), on_error=errors.append)
    assert n == len(cost) and len(errors) == 1
    gaps = [round(b - a, 6) for a, b in zip(starts, starts[1:])]
    # 1s period from tick start, not 1.3s; the 2.5s overrun skips the
    # missed slots (no burst) and the loop survives the failing tick.
    assert gaps == [1.0, 1.0, 3.0, 1.0, 1.0], gaps
    assert all(abs(s - round(s)) < 1e-9 for s in starts), starts

    # Real clock: a 0.15s tick at a 0.4s interval keeps a 0.4s period.
    real = []
    ws.schedule_loop(lambda: (real.append(time.monotonic()), time.sleep(0.15)),
                     0.4, max_ticks=5)
    period = (real[-1] - real[0]) / (len(real) - 1)
    assert 0.38 <= period <= 0.48, period
    print(f'[ok] publish period = interval (fake gaps {gaps}, real {period:.3f}s)')


def test_publisher_latest_wins_off_thread():
    got = []
    gate = threading.Event()

    def slow_sink(text):
        gate.wait(5)
        got.append(text)
        return True

    pub = ws.Publisher([('slow', slow_sink)])
    t0 = time.perf_counter()
    for i in range(50):
        pub.submit(f'payload-{i}')
    submit_ms = (time.perf_counter() - t0) * 1000
    assert submit_ms < 50, submit_ms  # the tick never waits on the network
    gate.set()
    assert pub.wait_idle(5)
    assert got[-1] == 'payload-49', got
    assert len(got) <= 3, got  # intermediate payloads dropped, no backlog
    pub.submit('payload-50')
    assert pub.wait_idle(5) and got[-1] == 'payload-50'
    assert pub.published == len(got) and pub.period_sec is not None

    def failing(text):
        raise OSError('network down')
    bad = ws.Publisher([('bad', failing)])
    bad.submit('x')
    assert bad.wait_idle(5) and bad.failures == 1 and bad.published == 0
    print('[ok] publisher: non-blocking submit, newest payload wins')


def test_rate_limit():
    clk = FakeClock()
    gate = ws.RateLimit(30, clock=clk)
    fired = []
    for _ in range(120):  # two minutes of 1s ticks
        fired.append(gate.ready())
        clk.sleep(1.0)
    assert sum(fired) == 4 and fired[0], sum(fired)
    assert gate.ready(force=True)
    print('[ok] periodic history/notify gates fire once per period at 1s ticks')


def test_action_feed_once_across_restarts_at_1s():
    tmp = tempfile.mkdtemp()
    try:
        ledger = os.path.join(tmp, 'shadow_ledger.jsonl')
        state = os.path.join(tmp, 'actions.json')
        open(ledger, 'w').close()
        expected = {name: 0 for name in ws.ACTION_NAMES}
        feed = ws.ActionFeed(ledger, state)
        n = 0
        events = [('task_claim', {'claim_kind': 'claim'}, 'claim'),
                  ('subtask_attempt', {'kind': 'qcache'}, 'qcache'),
                  ('task_finish', {}, 'complete'),
                  ('subtask_attempt', {'kind': 'spec', 'status': 'subtask_done',
                                       'outcome': 'done'}, None)]
        for sec in range(40):  # 40 one-second ticks, two watcher restarts
            if sec in (13, 27):
                feed = ws.ActionFeed(ledger, state)
            if sec % 3 == 0:
                ev, fields, action = events[(sec // 3) % len(events)]
                n += 1
                line = json.dumps(dict(fields, event=ev, event_id=str(n),
                                       case='A', t=13, delta=1, L=5,
                                       ts_wall='2026-12-21T00:00:%02d.000Z' % sec))
                with open(ledger, 'a') as f:
                    if sec % 2:  # torn write completes on the next tick
                        f.write(line[:10])
                        f.flush()
                        feed.snapshot()
                        f.write(line[10:] + '\n')
                    else:
                        f.write(line + '\n')
                if action:
                    expected[action] += 1
            snap = feed.snapshot()
        assert snap['counts'] == expected, (snap['counts'], expected)
        ids = [e['id'] for e in snap['recent']]
        assert len(ids) == len(set(ids)), ids
        # An idle ledger does not rewrite the state file every tick.
        before = os.stat(state).st_mtime_ns
        time.sleep(0.05)
        for _ in range(5):
            feed.snapshot()
        assert os.stat(state).st_mtime_ns == before
        print('[ok] action events counted once across restarts at 1s ticks')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class MiniWSServer:
    """Just enough of a WebSocket server to test PulseSender: checks the
    bearer token and handshake, unmasks client frames, answers pings, and
    can kick the client (close frame) or ping it."""

    def __init__(self, token='tok'):
        import socket as _s
        self.token = token
        self.sock = _s.socket()
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.messages, self.pongs, self.pings_in = [], [], 0
        self.conns, self.refused, self.paths, self.live = 0, 0, [], []
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c):
        import base64 as b64, hashlib as hl
        req = b''
        while b'\r\n\r\n' not in req:
            chunk = c.recv(4096)
            if not chunk:
                return
            req += chunk
        head, _, buf = req.partition(b'\r\n\r\n')
        lines = head.decode().split('\r\n')
        hdrs = {k.lower(): v.strip() for k, _, v in (ln.partition(':') for ln in lines[1:])}
        self.paths.append(lines[0].split(' ')[1])
        if hdrs.get('authorization') != 'Bearer ' + self.token:
            self.refused += 1
            c.sendall(b'HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\n\r\n')
            c.close()
            return
        acc = b64.b64encode(hl.sha1((hdrs['sec-websocket-key'] + ws._WS_GUID).encode()).digest())
        c.sendall(b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n'
                  b'Connection: Upgrade\r\nSec-WebSocket-Accept: ' + acc + b'\r\n\r\n')
        self.conns += 1
        self.live.append(c)
        while True:
            while True:
                fr = self._frame(buf)
                if fr is None:
                    break
                op, payload, buf = fr
                if op == 1:
                    self.messages.append(payload.decode())
                elif op == 9:
                    self.pings_in += 1
                    c.sendall(bytes([0x8A, len(payload)]) + payload)
                elif op == 10:
                    self.pongs.append(payload)
                elif op == 8:
                    c.close()
                    return
            try:
                chunk = c.recv(65536)
            except OSError:
                return
            if not chunk:
                return
            buf += chunk

    @staticmethod
    def _frame(buf):
        if len(buf) < 2:
            return None
        op, n, i = buf[0] & 0x0F, buf[1] & 0x7F, 2
        assert buf[1] & 0x80, 'client frames must be masked'
        if n == 126:
            if len(buf) < 4:
                return None
            n, i = int.from_bytes(buf[2:4], 'big'), 4
        elif n == 127:
            if len(buf) < 10:
                return None
            n, i = int.from_bytes(buf[2:10], 'big'), 10
        if len(buf) < i + 4 + n:
            return None
        mask, data = buf[i:i + 4], buf[i + 4:i + 4 + n]
        return op, bytes(b ^ mask[k % 4] for k, b in enumerate(data)), buf[i + 4 + n:]

    def kick(self):
        for c in list(self.live):
            try:
                c.sendall(bytes([0x88, 2]) + (4000).to_bytes(2, 'big'))
                c.close()
            except OSError:
                pass
        self.live.clear()

    def ping(self, data=b'hi'):
        for c in list(self.live):
            c.sendall(bytes([0x89, len(data)]) + data)


def _wait(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_pulse_sender_websocket():
    srv = MiniWSServer('tok')
    base = f'http://127.0.0.1:{srv.port}'
    s = ws.PulseSender(base, 'tok', 'status_aws_east2', keepalive_sec=0.3)
    try:
        s.submit('{"n": 1}')
        assert _wait(lambda: srv.messages == ['{"n": 1}']), srv.messages
        assert srv.paths[0] == '/node?feed=status_aws_east2', srv.paths
        big = json.dumps({'pad': 'x' * 70000})       # 64-bit length frame
        s.submit(big)
        assert _wait(lambda: len(srv.messages) == 2 and srv.messages[1] == big)
        srv.ping(b'abc')                               # server ping -> pong
        s.submit('{"n": 2}')
        assert _wait(lambda: srv.pongs == [b'abc']), srv.pongs
        assert _wait(lambda: srv.pings_in >= 1, 2)     # idle keepalive ping
        srv.kick()                                     # relay restart
        time.sleep(0.1)
        for i in range(3, 8):
            s.submit('{"n": %d}' % i)                  # newest must win
        assert _wait(lambda: srv.conns == 2 and srv.messages[-1] == '{"n": 7}', 8), \
            (srv.conns, srv.messages[-3:])
        assert s.failures >= 1 and s.connected
    finally:
        s.close()
    bad = ws.PulseSender(base, 'wrong', 'status_x', keepalive_sec=5)
    try:
        bad.submit('{}')
        assert _wait(lambda: srv.refused >= 1 and bad.failures >= 1)
        assert not bad.connected
    finally:
        bad.close()
    assert ws.PulseSender.viewer_url('https://relay.example.dev') == 'wss://relay.example.dev/ws'
    assert ws.PulseSender.viewer_url('http://127.0.0.1:8787/') == 'ws://127.0.0.1:8787/ws'
    print('[ok] pulse sender: handshake+token, masked frames, ping/pong, '
          'keepalive, reconnect with newest pulse, refused token')


def test_pulse_payload_and_feed_id():
    full = {k: 1 for k in ws.PULSE_FIELDS}
    full.update({'coverage_cells': ['x'] * 500, 'certificate_by_t': ['y'] * 500,
                 'history': [1] * 60, 'valid_cells': [], 'budget_cap_usd': 15.0,
                 'action_feed': {'counts': {'claim': 3}, 'since_ts': 123,
                                 'recent': [{'id': str(i)} for i in range(64)]}})
    p = ws.pulse_payload(full, 'status_aws_east2', 1.0, None)
    assert p['feed'] == 'status_aws_east2' and p['kind'] == 'pulse'
    assert p['publish_interval_sec'] == 1.0 and p['publish_period_sec'] == 1.0
    assert 'coverage_cells' not in p and 'certificate_by_t' not in p and 'history' not in p
    assert p['budget_cap_usd'] == 15.0 and p['valid_cells'] == []
    assert p['action_feed']['since_ts'] == 123 and len(p['action_feed']['recent']) == ws.PULSE_RECENT
    assert ws._feed_id('s3://b/status_aws_east2.json') == 'status_aws_east2'
    assert ws._feed_id('', 'gs://b/x/status_gcs_cent1.json') == 'status_gcs_cent1'
    assert ws._feed_id('', '', 'gcs-cent1') == 'gcs-cent1'
    # A burst travels whole with its exact times; older events keep the small pulse.
    now = 1_800_000_000.5
    def at(i, back):
        ts = datetime.datetime.fromtimestamp(now - back, datetime.timezone.utc)
        return {'id': str(i), 'action': 'split', 'ts': ts.isoformat(timespec='milliseconds').replace('+00:00', 'Z')}
    def sent(recent):
        return ws.pulse_payload(dict(full, updated_ms=int(now * 1000), action_feed={'recent': recent}),
                                'f', 0.5, None)['action_feed']['recent']
    old = [at(i, 60 - i / 10) for i in range(30)]
    burst = [at(100 + i, 1.5 - i / 10) for i in range(15)]
    assert sent(old) == old[-ws.PULSE_RECENT:]
    assert sent(old + burst) == burst, 'every event of a burst is sent, in order, with its own time'
    assert len(sent([at(i, 0.5) for i in range(64)])) == ws.PULSE_BURST
    assert len(sent([dict(at(i, 0.5), ts=None) for i in range(64)])) == ws.PULSE_RECENT
    print('[ok] pulse carries the fast-changing fields only, a burst with exact times; feed id = status object name')


def test_gzip_upload_commands():
    calls = []

    class R:
        returncode = 0
    real_run, real_which = ws.subprocess.run, ws.shutil.which
    ws.subprocess.run = lambda cmd, **kw: (calls.append(cmd), R())[1]
    ws.shutil.which = lambda name: __file__   # any existing path
    try:
        assert ws.upload_s3('f.gz', 's3://b/k.json', content_encoding='gzip')
        assert ws.upload_gcs('f.gz', 'gs://b/k.json', content_encoding='gzip')
        assert ws.upload_s3('l.jsonl', 's3://b/l.jsonl', content_type='application/x-ndjson')
    finally:
        ws.subprocess.run, ws.shutil.which = real_run, real_which
    assert calls[0][-2:] == ['--content-encoding', 'gzip'], calls[0]
    assert '--content-encoding=gzip' in calls[1], calls[1]
    assert not any('encoding' in str(a) for a in calls[2])   # shadow chunks stay plain
    print('[ok] status uploads carry Content-Encoding: gzip; shadow chunks do not')


def test_s3_putter_with_pinned_library():
    """A node with the pinned AWS library (PISOT_AWS_LIB_DIR, the default since run.sh turns it on)
    must start its feed. `_s3_putter` once used `sys` without importing it, so the feed died on
    every start; the other tests stub `_s3_putter` and never saw it."""
    lib = tempfile.mkdtemp()
    old_env = os.environ.get('PISOT_AWS_LIB_DIR')
    old_path = list(sys.path)
    os.environ['PISOT_AWS_LIB_DIR'] = lib
    try:
        ws._s3_putter('s3://bkt/status_x.json')     # a client, or None when botocore is absent; never an error
        assert sys.path[0] == lib, 'the pinned library directory was not put first on the path'
    finally:
        sys.path[:] = old_path
        if old_env is None:
            os.environ.pop('PISOT_AWS_LIB_DIR', None)
        else:
            os.environ['PISOT_AWS_LIB_DIR'] = old_env
        shutil.rmtree(lib, ignore_errors=True)
    print('[ok] the S3 putter starts with PISOT_AWS_LIB_DIR set')


def test_read_disk():
    """The disk figure is measured (used and total in the clouds' GB, 2**30 bytes) and never raises:
    an unreadable path gives None, which the feed publishes as null."""
    d = ws.read_disk(tempfile.gettempdir())
    assert set(d) == {'total_gb', 'used_gb', 'free_gb'}, d
    assert d['total_gb'] > 0 and 0 <= d['used_gb'] <= d['total_gb'], d
    u = shutil.disk_usage(tempfile.gettempdir())
    assert abs(d['total_gb'] - u.total / 2**30) < 0.06, 'GB must be 2**30 bytes, as the clouds count'
    assert ws.read_disk(os.path.join(tempfile.gettempdir(), 'no', 'such', 'dir')) is None
    assert 'disk' not in ws.PULSE_FIELDS
    print('[ok] disk use: measured in cloud GB, None when unreadable, full upload only')


def test_main_split_cadence():
    """Run the real watcher loop: pulses every tick to a relay, gzipped full
    uploads every --full-interval, and early (2s minimum gap) when a cell
    finishes."""
    tmp = tempfile.mkdtemp()
    srv = MiniWSServer('tok')
    uploads = []
    old = (ws.RESULTS, ws.CKPT_DIR, ws.live_caps, ws._s3_putter, ws.schedule_loop, ws.ARCHIVE_DIR)
    env_old = {k: os.environ.get(k) for k in ('PISOT_PULSE_TOKEN', 'PISOT_SHADOW_EGRESS',
                                              'PISOT_SHADOW_LEDGER_PATH', 'PISOT_ACTION_FEED_STATE')}
    try:
        ws.RESULTS = os.path.join(tmp, 'results.jsonl')
        ws.CKPT_DIR = os.path.join(tmp, 'ckpt')
        ws.ARCHIVE_DIR = os.path.join(tmp, 'ledger')   # not the real archive
        os.makedirs(ws.CKPT_DIR)
        with open(ws.RESULTS, 'w') as f:
            f.write(json.dumps(ROWS[0]) + '\n')
        ws.live_caps = Exclusions(None)
        ws._ledgers.clear()
        ws._s3_putter = lambda uri: (lambda gz: uploads.append((time.time(), gz)) or True)
        n_ticks, real_loop = 60, ws.schedule_loop

        def limited(tick, interval, **kw):
            def t():
                tick()
                if len(srv.messages) >= 1 and not hasattr(limited, 'grew') and len(uploads) >= 1 \
                        and time.time() - uploads[0][0] > 0.3:
                    limited.grew = time.time()   # a cell finishes mid-run
                    with open(ws.RESULTS, 'a') as f:
                        f.write(json.dumps(ROWS[1]) + '\n')
            return real_loop(t, interval, max_ticks=n_ticks, **kw)
        ws.schedule_loop = limited
        os.environ.update({'PISOT_PULSE_TOKEN': 'tok', 'PISOT_SHADOW_EGRESS': '0',
                           'PISOT_SHADOW_LEDGER_PATH': os.path.join(tmp, 'shadow.jsonl'),
                           'PISOT_ACTION_FEED_STATE': os.path.join(tmp, 'af.json')})
        argv = ['watch_status.py', '-i', '0.05', '--full-interval', '5.0',
                '--s3-uri', 's3://bucket/status_test_node.json',
                '--pulse-url', f'http://127.0.0.1:{srv.port}',
                '--status-json', os.path.join(tmp, 'status_live.json'),
                '--cost-state', os.path.join(tmp, 'cost.json')]
        real_argv, sys.argv = sys.argv, argv
        try:
            ws.main()
        finally:
            sys.argv = real_argv
        assert _wait(lambda: len(srv.messages) >= n_ticks - 3, 3), len(srv.messages)
        pulse = json.loads(srv.messages[-1])
        assert pulse['feed'] == 'status_test_node' and pulse['publish_interval_sec'] == 0.05
        assert 'certificate_by_t' not in pulse and len(srv.messages[-1]) < 4096
        # First upload at start; the finished cell goes up as soon as the 2s
        # minimum gap allows, well before the 5s periodic upload.
        grew = limited.grew
        before = [t for t, _ in uploads if t < grew]
        after = [(t, gz) for t, gz in uploads if t >= grew]
        assert len(before) == 1 and after, (len(before), len(after))
        gap = after[0][0] - before[-1]
        assert 1.9 <= gap < 3.0, gap
        full = json.loads(gzip.decompress(after[0][1]))
        assert full['completed_tasks'] == 2 and full['publish_interval_sec'] == 5.0
        assert full['pulse_url'] == f'ws://127.0.0.1:{srv.port}/ws'
        assert full['feed_id'] == 'status_test_node'
        d = full['disk']      # measured use of the disk, in every full upload but not in the pulse
        assert d and 0 < d['used_gb'] <= d['total_gb'] and d['free_gb'] >= 0, d
        assert 'disk' not in pulse, 'disk use changes slowly and belongs to the full upload only'
        m = full['meter']   # counters as of that upload: one full upload done, ~2s of pulses
        assert m['full_uploads'] == 1 and m['full_bytes'] == len(uploads[0][1]), m
        assert m['pulses'] >= 15 and m['pulse_connects'] == 1, m
        local = json.load(open(os.path.join(tmp, 'status_live.json')))   # local copy: plain JSON
        assert local['feed_id'] == 'status_test_node'
        lm = local['meter']      # last tick: every pulse and finished upload counted
        assert lm['pulses'] >= n_ticks - 2 and lm['full_uploads'] >= len(uploads) - 1, lm
        assert lm['full_failures'] == 0 and lm['pulse_failures'] == 0, lm
        print(f'[ok] watcher split: {len(srv.messages)} pulses, {len(uploads)} gzipped full '
              f'uploads ({len(after[0][1])} B gz), finished cell uploaded {gap:.2f}s after the '
              f'previous upload (5s interval)')
    finally:
        ws.RESULTS, ws.CKPT_DIR, ws.live_caps, ws._s3_putter, ws.schedule_loop, ws.ARCHIVE_DIR = old
        for k, v in env_old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        ws._ledgers.clear()
        shutil.rmtree(tmp, ignore_errors=True)


def test_valid_cells_compact_equals_full_walk():
    rows = [{'case': 'A', 't': 17, 'delta': 1, 'L': 3, 'Q_count': 3, 'd': 38,
             'survivors': [{'Q': [1, 2], 'lll_status': 'EMPTY'},
                           {'Q': [3, 4], 'lll_status': 'BUDGET_EXCEEDED', 'beta': 3.0013869},
                           {'Q': [5, 6], 'lll_status': 'FOUND', 'beta': 2.5}]},
            _row('B', 9, 0, 4, ['FOUND', 'ERROR'])]
    resolved = {ws._surv_key(('A', 17, 1, 3), [3, 4]): 'FOUND'}

    def full_walk():  # PR #86's per-survivor computation
        out = []
        for r in rows:
            key = (r.get('case'), r.get('t'), r.get('delta'), r.get('L'))
            for surv in r.get('survivors', []):
                st_ = surv.get('lll_status')
                if st_ != 'FOUND':
                    st_ = resolved.get(ws._surv_key(key, surv.get('Q') or ()), st_)
                if st_ == 'FOUND':
                    out.append({'case': key[0], 't': key[1], 'delta': key[2], 'L': key[3],
                                'degree': r.get('d') or ws._degree_d(key[0], key[1], key[2]),
                                'beta': surv.get('beta')})
        return out
    got = ws._valid_cells([ws._compact_row(r) for r in rows], resolved)
    assert got == full_walk() and len(got) == 3, got
    print('[ok] valid_cells from compact rows == #86 full survivor walk')


JS_TEST = r"""
const assert = require('assert');
function mk(search) {
  const params = new URLSearchParams(search);
  __CONSTS__
  return { POLL_MS, LIVE_SEC_FIXED, MISSED_PUBLISHES, RELAY_PARAM, RELAY_RE };
}
let { POLL_MS, LIVE_SEC_FIXED, MISSED_PUBLISHES, RELAY_PARAM, RELAY_RE } = mk('');
assert.strictEqual(POLL_MS, 1000);                       // 1s default
assert.strictEqual(mk('?ms=200').POLL_MS, 1000);         // floor 1000ms
assert.strictEqual(mk('?ms=5000').POLL_MS, 5000);        // override
assert.strictEqual(LIVE_SEC_FIXED, null);
assert.strictEqual(mk('?liveSec=40').LIVE_SEC_FIXED, 40);
__FUNCS__
let NOW = 1766300000000;
Date.now = () => NOW;
const feed = (ageSec, extra) => Object.assign(
  { updated_ms: NOW - ageSec * 1000, updated_ts: Math.floor((NOW - ageSec * 1000) / 1000) }, extra || {});
const fast = { publish_interval_sec: 1, publish_period_sec: 1.1 };
// 1s feed: stale after 5 missed publishes, floor 10s.
assert.strictEqual(liveSecFor(feed(0, fast)), 10);
assert(isLive(feed(9, fast)));
assert(!isLive(feed(11, fast)));
// A slow uploader (GCS CLI ~3s) is judged by its measured period.
const slow = { publish_interval_sec: 1, publish_period_sec: 3 };
assert.strictEqual(liveSecFor(feed(0, slow)), 15);
assert(isLive(feed(14, slow)) && !isLive(feed(16, slow)));
// Old watchers (no cadence fields, ~30s uploads) keep the 150s window.
assert.strictEqual(liveSecFor({ updated_ts: NOW / 1000 }), 150);
assert(isLive({ updated_ts: NOW / 1000 - 120 }));
assert(!isLive(null) && !isLive({}));
// Heartbeat beats only on a fresher live publish.
let lastBeatTs = 0;
const hbAge = { textContent: '—' };
const hbRing = { classList: { remove() {}, add() {} }, offsetWidth: 14 };
const document = { getElementById: id =>
  id === 'heartbeat-age' ? hbAge : id === 'heartbeat' ? hbRing : null };
__BEAT__
const a = feed(1, fast);
assert.strictEqual(beatHeartbeat([a]), true);
assert.strictEqual(hbAge.textContent, '1.0s');
assert.strictEqual(beatHeartbeat([a]), false);            // same publish
const b = Object.assign({}, a, { updated_ms: a.updated_ms + 400 });
assert.strictEqual(b.updated_ts, a.updated_ts);           // same second
assert.strictEqual(beatHeartbeat([b]), true);             // still fresh: beat
assert.strictEqual(hbAge.textContent, '0.6s');             // counter reset
assert.strictEqual(beatHeartbeat([feed(60, fast)]), false); // stale: no beat
assert.strictEqual(beatHeartbeat([]), false);
NOW += 5000; tickHeartbeatAge();
assert.strictEqual(hbAge.textContent, '5.6s');             // stall: keeps counting
NOW -= 5000;
// Pulse overlay: newer pulse fields win; liveness = later of both windows.
const full30 = feed(20, { publish_interval_sec: 30, coverage_cells: [1], active_tasks: ['old'] });
const pl = feed(1, { publish_interval_sec: 1, active_tasks: ['new'], feed: 'status_aws_east2' });
const m1 = withPulse(full30, pl);
assert.deepStrictEqual(m1.active_tasks, ['new']);
assert.deepStrictEqual(m1.coverage_cells, [1]);           // heavy part from the full file
assert(isLive(m1));
// Relay down: pulse 60s old, full file 20s old -> still live on the full
// file's 150s window, showing the full file's data (no STALE flash).
const m2 = withPulse(full30, feed(60, { publish_interval_sec: 1, active_tasks: ['stale'] }));
assert.deepStrictEqual(m2.active_tasks, ['old']);
assert(isLive(m2));
// Both old: stale.
assert(!isLive(withPulse(feed(400, { publish_interval_sec: 30 }), feed(300, fast))));
// Pulse with no full file yet (new node): renders from the pulse.
assert(isLive(withPulse(null, pl)) && withPulse(null, pl).feed === 'status_aws_east2');
assert.strictEqual(withPulse(full30, null), full30);
// Full-file polling follows the feeds' upload interval: 1s floor, 10s cap.
assert.strictEqual(fullPollMs([{ publish_interval_sec: 30 }]), 10000);
assert.strictEqual(fullPollMs([{ publish_interval_sec: 1 }, { publish_interval_sec: 30 }]), 1000);
assert.strictEqual(fullPollMs([{}]), 10000);                // old feeds
assert.strictEqual(fullPollMs([]), 10000);
assert.strictEqual(feedIdOf('https://b.s3.us-east-2.amazonaws.com/status_aws_east2.json'), 'status_aws_east2');
// Relay URL comes from the feeds; only wss?://host[/path]/ws is accepted.
assert.strictEqual(relayUrlFrom([null, { pulse_url: 'wss://pisot-relay.example.workers.dev/ws' }]),
                   'wss://pisot-relay.example.workers.dev/ws');
assert.strictEqual(relayUrlFrom([{ pulse_url: 'javascript:alert(1)' }]), null);
assert.strictEqual(relayUrlFrom([{ pulse_url: 'wss://evil.example/ws?x=<script>' }]), null);
assert.strictEqual(relayUrlFrom([{}]), null);
console.log('[ok] dashboard 1s poll/floor, per-feed stale window, heartbeat, pulse overlay, relay URL');
"""


def test_feed_meter_report():
    """analysis/feed_meter.py: rates from meter blocks, relay usage from
    /stats, the cost comparison, and an end-to-end run against a local
    server serving a gzipped feed whose pulse_url points at that server."""
    import http.server
    import io
    import contextlib
    sys.path.insert(0, os.path.join(REPO, 'analysis'))
    import feed_meter as fm
    now = 1_800_000_000.0
    feed = {'feed_id': 'status_x', 'host': 'h', 'publish_interval_sec': 30,
            'meter': {'since_ts': now - 86400, 'full_uploads': 2880,
                      'full_bytes': 2880 * 3500, 'full_failures': 0,
                      'pulses': 86400, 'pulse_bytes': 86400 * 1700,
                      'pulse_failures': 0, 'pulse_connects': 1}}
    r = fm.feed_rates(feed, now)
    assert round(r['full_per_day']) == 2880 and r['full_avg_gz'] == 3500
    assert round(r['pulses_per_day']) == 86400 and r['pulse_avg_bytes'] == 1700
    assert fm.feed_rates({'host': 'old'}, now) is None
    yday = time.strftime('%Y-%m-%d', time.gmtime(now - 86400))
    stats = {'days': {yday: {'pulses_in': 4 * 86400, 'delivered': 2 * 86400,
                              'node_connects': 4, 'viewer_connects': 10,
                              'peak_viewers': 3}}, 'viewers_now': 1, 'nodes_now': 4}
    u = fm.relay_usage(stats, 4, now)
    d = u['days'][0]
    assert abs(d['mean_viewers'] - 0.5) < 1e-9 and abs(d['viewer_hours'] - 12) < 1e-9, d
    assert abs(d['requests_pct'] - (17280 + 14) / 1000) < 1e-9, d
    assert abs(d['gb_s_pct'] - 86400 * 0.125 / 130) < 1e-9, d
    c = fm.costs([r] * 4, 12)
    assert abs(c['s3_only_1s']['usd'] - (345600 * 5e-6 + 172800 * 4e-7 + 0.6048 * 0.09)) < 1e-9
    assert abs(c['split_now']['puts'] - 11520) < 1e-6 and abs(c['split_now']['gets'] - 17280) < 1e-6
    assert c['split_now']['usd'] < 0.07 < 1.8 < c['s3_only_1s']['usd'], c
    assert any('saves' in ln for ln in fm.verdict(u, c))
    half = fm.relay_usage({'days': {yday: {'pulses_in': 8 * 86400, 'delivered': 4 * 86400}}}, 4, now, 0.5)['days'][0]
    assert abs(half['viewer_hours'] - 12) < 1e-9 and abs(half['requests_pct'] - 34.56) < 1e-9, half
    quiet = fm.relay_usage({'days': {yday: {'pulses_in': 4 * 86400, 'delivered': 0}}}, 4, now)
    assert any('Live viewing is low' in ln for ln in fm.verdict(quiet, fm.costs([r] * 4, 0)))
    assert any('No relay counters' in ln for ln in fm.verdict(fm.relay_usage(None, 1, now), c))
    assert fm.relay_stats_url('wss://relay.example.dev/ws') == 'https://relay.example.dev/stats'
    assert len(fm.dashboard_feed_urls()) >= 4    # the feeds the dashboard reads

    live = dict(feed, meter=dict(feed['meter'], since_ts=time.time() - 3600))
    body = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            data = body.get(self.path)
            self.send_response(200 if data else 404)
            self.end_headers()
            self.wfile.write(data or b'')

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(('127.0.0.1', 0), H)
    port = srv.server_address[1]
    live['pulse_url'] = f'ws://127.0.0.1:{port}/ws'
    body['/status_x.json'] = gzip.compress(json.dumps(live).encode())
    body['/stats'] = json.dumps(stats).encode()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            fm.main([f'http://127.0.0.1:{port}/status_x.json', '--json'])
        rep = json.loads(out.getvalue())
        with contextlib.redirect_stdout(io.StringIO()) as text:
            fm.main([f'http://127.0.0.1:{port}/status_x.json'])
    finally:
        srv.shutdown()
    assert rep['feeds'][0]['feed'] == 'status_x' and rep['relay']['days'][0]['day'] == yday
    assert 'S3 only, 1 s' in text.getvalue()
    print('[ok] feed meter: rates, viewer-hours, free-tier %, cost comparison, gzipped feed + relay /stats')


def test_dashboard_cadence_js():
    if not shutil.which('node'):
        print('[skip] node unavailable; dashboard cadence JS skipped')
        return
    html = open(os.path.join(REPO, 'docs', 'dashboard.html')).read()
    shipped = html + open(os.path.join(REPO, 'docs', 'dashboard', 'pills.js')).read()  # the cadence helpers moved out; the page loads both
    consts = []
    for pat in (r'^const POLL_MS = .*?;$', r'^const LIVE_SEC_FIXED = [\s\S]*?;$',
                r'^const MISSED_PUBLISHES = .*?;$', r'^const RELAY_PARAM = .*?;$',
                r'^const RELAY_RE = .*?;$'):
        m = re.search(pat, html, re.M)
        assert m, pat
        consts.append(m.group(0))
    funcs = []
    for name in ('liveSecFor', 'feedMs', 'feedAgeSec', 'liveUntilMs', 'isLive',
                 'feedIdOf', 'relayUrlFrom', 'withPulse', 'fullPollMs'):
        m = re.search(r'^function %s\(.*?^\}\n' % name, shipped, re.S | re.M)
        assert m, name
        funcs.append(m.group(0))
    shipped += open(os.path.join(REPO, 'docs', 'dashboard', 'heartbeat.js'), encoding='utf-8').read()
    tick = re.search(r'^function tickHeartbeatAge\(.*?^\}\n', shipped, re.S | re.M)
    beat = re.search(r'^function beatHeartbeat\(.*?^\}\n', shipped, re.S | re.M)
    assert tick and beat
    beat_js = tick.group(0) + beat.group(0)
    script = (JS_TEST.replace('__CONSTS__', '\n  '.join(consts))
              .replace('__FUNCS__', '\n'.join(funcs))
              .replace('__BEAT__', beat_js))
    # Top-level `let` bindings from mk('') are the page constants that
    # liveSecFor reads.
    r = subprocess.run(['node', '-e', script], capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    assert r.returncode == 0, r.stderr
    shipped += open(os.path.join(REPO, 'docs', 'dashboard', 'bootloop.js'), encoding='utf-8').read()  # so did the poll loop
    assert 'setInterval(uiTick, POLL_MS)' in html and 'if (!polling &&' in shipped
    assert 'if (document.hidden) return;' in html          # hidden tab: no polls
    assert "fetch(url, { cache: 'no-cache' })" in html      # 304s, no cache-buster


if __name__ == '__main__':
    test_incremental_equals_full()
    test_compact_certificate_matches_full_rows()
    test_collect_state_incremental_equals_fresh()
    test_checkpoint_cache_invalidation()
    test_schedule_period_is_interval()
    test_publisher_latest_wins_off_thread()
    test_rate_limit()
    test_action_feed_once_across_restarts_at_1s()
    test_valid_cells_compact_equals_full_walk()
    test_pulse_payload_and_feed_id()
    test_gzip_upload_commands()
    test_s3_putter_with_pinned_library()
    test_read_disk()
    test_pulse_sender_websocket()
    test_main_split_cadence()
    test_feed_meter_report()
    test_dashboard_cadence_js()
    print('all watch speed checks passed')
