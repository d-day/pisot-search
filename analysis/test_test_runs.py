"""Test runs (PISOT_MODE=speculative): isolated from the proof, shared between
nodes, and shown on the dashboard exactly as they are.

Run: python3 analysis/test_test_runs.py

The last two tests run real workers (enum_q, worker.py, watch_status.py)
against a local stand-in for S3 (analysis/fake_aws.py). They are skipped where
gcc or the maths packages are missing.
"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
sys.path.insert(0, os.path.join(REPO, 'analysis'))

import check_test_run as ctr  # noqa: E402
import shadow_aggregate as agg  # noqa: E402
import watch_status as ws  # noqa: E402
from reconcile import Exclusions  # noqa: E402

RUN = 't10-a'
ABOUT = {'what': 'The small t=10 row is searched again to try out the way several machines share work.',
         'learn': 'Whether two machines working together get the same answers as one machine alone.',
         'series': 'This test stands alone and has no follow-up.'}
Q_ORDER = ('A0', 'A1', 'B0', 'B1')
NOW = 1_800_000_000_000


def _worker():
    try:
        import worker
        return worker
    except ImportError as exc:
        print(f'[skip] worker not importable here ({exc})')
        return None


def _row(key, statuses=('EMPTY',), nodes=100):
    case, t, delta, L = key
    return {'case': case, 't': t, 'delta': delta, 'L': L, 'Q_count': 1,
            'split': {'nodes_total': nodes},
            'survivors': [{'Q': [i + 1, 5], 'lll_status': s, 'beta': 2.5}
                          for i, s in enumerate(statuses)]}


def _universe(t):
    def capped(case, t_, delta, L):
        return L > ws._l_cap(case, t_, delta, ws._degree_d(case, t_, delta))
    return sorted(ws._expected_keys(t, capped))


def _as_feed(st, now_ms, **extra):
    st = {k: v for k, v in st.items() if k != 'rows'}
    return dict(st, updated_ms=now_ms, updated_ts=now_ms // 1000,
                publish_interval_sec=1, publish_period_sec=1, vcpus=2, **extra)


class Node:
    """One node's folder for a test run, and the watcher state read from it."""

    def __init__(self, tmp, name, cells, run=RUN):
        self.dir = os.path.join(tmp, name, 'speculative', run)
        self.run, self.cells = run, cells
        os.makedirs(os.path.join(self.dir, 'ckpt'))
        self.write_run()

    def write_run(self, **extra):
        with open(os.path.join(self.dir, 'run.json'), 'w') as f:
            json.dump(dict({'run_id': self.run, 'caps_mode': 'certified', 'sub_timeout': 2,
                            'cells': [list(c) for c in self.cells]}, **extra), f)

    def finish(self, *keys, **kw):
        with open(os.path.join(self.dir, 'results.jsonl'), 'a') as f:
            for k in keys:
                f.write(json.dumps(_row(k, **kw)) + '\n')

    def working(self, key, done=3, left=7, surv=0):
        case, t, delta, L = key
        name = f'split_{case}_{t}_{delta}_{L}.json'
        with open(os.path.join(self.dir, 'ckpt', name), 'w') as f:
            json.dump({'case': case, 't': t, 'delta': delta, 'L': L, 'subtasks_done': done,
                       'queue': [0] * left, 'nodes_total': 1000, 'surv_count': surv,
                       'dead_pisots': 0, 'valid_pisots': 0}, f)

    def idle(self):
        shutil.rmtree(os.path.join(self.dir, 'ckpt'))
        os.makedirs(os.path.join(self.dir, 'ckpt'))

    def state(self):
        old = ws.TEST_DIR, ws.TEST_RUN_ID, ws.TEST_QUEUE
        ws.TEST_DIR, ws.TEST_RUN_ID, ws.TEST_QUEUE = self.dir, self.run, ''
        try:
            return ws.collect_state()
        finally:
            ws.TEST_DIR, ws.TEST_RUN_ID, ws.TEST_QUEUE = old

    def feed(self, now_ms, **extra):
        return _as_feed(self.state(), now_ms, **extra)


class ProofDir:
    """Points the watcher's proof paths at a small, known proof ledger."""

    def __enter__(self):
        self.tmp = tempfile.mkdtemp()
        self.old = ws.RESULTS, ws.CKPT_DIR, ws.live_caps, ws.RECERT_PATHS
        ws.RESULTS = os.path.join(self.tmp, 'proof.jsonl')
        ws.CKPT_DIR = os.path.join(self.tmp, 'proof_ckpt')
        ws.live_caps, ws.RECERT_PATHS = Exclusions(None), []
        os.makedirs(ws.CKPT_DIR)
        with open(ws.RESULTS, 'w') as f:
            for k in _universe(12)[:5]:
                f.write(json.dumps(_row(k)) + '\n')
        ws._ledgers.clear()
        return self.tmp

    def __exit__(self, *exc):
        ws.RESULTS, ws.CKPT_DIR, ws.live_caps, ws.RECERT_PATHS = self.old
        ws._ledgers.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)


def render(*steps):
    """Feeds -> what the real dashboard page draws. None without node."""
    if not shutil.which('node'):
        print('[skip] node unavailable; dashboard rendering skipped')
        return None
    with open(os.path.join(REPO, 'analysis', 'dashboard_page.js')) as f:
        harness = f.read()
    with open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
        page = f.read()
    r = subprocess.run(['node', '-e', harness], capture_output=True,
                       input=json.dumps({'html': page, 'steps': steps}).encode())
    assert r.returncode == 0, r.stderr.decode()[-2000:]
    return [json.loads(line) for line in r.stdout.decode().splitlines()]


def _rows(page, test):
    return {r['t']: r for r in page['rows'] if r['test'] is test}


def _quad(row, key):
    case, _, delta, L = key
    return row['cells'][L - 2].split(',')[Q_ORDER.index(f'{case}{delta}')]


# --- the worker's refusals -------------------------------------------------

def test_worker_refuses_research_cut_outside_test_run():
    w = _worker()
    if w is None:
        return
    for ok in ({}, {'ENUM_Q_CUBE_PAIR': ''}, {'ENUM_Q_CUBE_PAIR': '2'}):
        assert w.check_research_env('', ok) is None, ok
    for override in ('0', '1', ' 1 '):
        env = {'ENUM_Q_CUBE_PAIR': override}
        assert 'ENUM_Q_CUBE_PAIR' in w.check_research_env('', env), override
        assert w.check_research_env(RUN, env) is None, override
    env = {'ENUM_Q_CUBE_PAIR': '2', 'ENUM_Q_X': 'y', 'PATH': '/bin'}
    assert w.enum_q_env(env) == {'ENUM_Q_CUBE_PAIR': '2', 'ENUM_Q_X': 'y'}
    # A test run cannot be finished with other settings than it began with.
    path = os.path.join(tempfile.mkdtemp(), 'run.json')
    assert w.check_resume_env(path, RUN, {}) is None                 # new run
    with open(path, 'w') as f:
        json.dump({'run_id': RUN}, f)                                 # older run.json
    assert w.check_resume_env(path, RUN, env) is None
    with open(path, 'w') as f:
        json.dump({'run_id': RUN, 'enum_q_env': {'ENUM_Q_CUBE_PAIR': '2'}}, f)
    assert w.check_resume_env(path, RUN, {'ENUM_Q_CUBE_PAIR': '2'}) is None
    assert 'new run id' in w.check_resume_env(path, RUN, {})
    assert 'new run id' in w.check_resume_env(path, RUN, {'ENUM_Q_CUBE_PAIR': '1'})
    assert w.check_resume_env(path, 'other', {}) is None


def test_tp_fast_is_a_research_switch():
    # At ENUM_Q_VERSION = 2, ENUM_Q_TP_FAST=1 and ENUM_Q_CUBE_PAIR=2 are the
    # approved defaults. Non-default overrides (such as =0 or =1) must still be
    # refused on proof work and kept apart in checkpoints and run records.
    w = _worker()
    if w is None:
        return
    assert 'ENUM_Q_TP_FAST' in w.q_search.RESEARCH_ENV
    assert w.RESEARCH_ENV is w.q_search.RESEARCH_ENV
    assert w.q_search.research_settings({'ENUM_Q_TP_FAST': '1'}) == ''
    assert w.q_search.research_settings({'ENUM_Q_CUBE_PAIR': '2'}) == ''
    assert w.q_search.research_settings({'ENUM_Q_TP_FAST': '0'}) == 'ENUM_Q_TP_FAST=0'
    both = {'ENUM_Q_CUBE_PAIR': '1', 'ENUM_Q_TP_FAST': '0'}
    assert w.q_search.research_settings(both) == 'ENUM_Q_CUBE_PAIR=1,ENUM_Q_TP_FAST=0'
    for ok in ({'ENUM_Q_TP_FAST': ''}, {'ENUM_Q_TP_FAST': '1'}):
        assert w.check_research_env('', ok) is None, ok
    msg = w.check_research_env('', {'ENUM_Q_TP_FAST': '0'})
    assert msg and 'ENUM_Q_TP_FAST' in msg
    assert w.check_research_env(RUN, {'ENUM_Q_TP_FAST': '0'}) is None


class _OnceQueue:
    """Stand-in for S3WorkQueue's create-only blob, shared by 'nodes'."""
    def __init__(self, store=None, broken=False):
        self.store, self.broken = ({} if store is None else store), broken

    def put_blob_once(self, name, body):
        if self.broken or name in self.store:
            return False
        self.store[name] = body
        return True

    def get_blob(self, name):
        return None if self.broken else self.store.get(name)


def test_nodes_joining_a_shared_run_must_match_its_settings():
    w = _worker()
    if w is None:
        return
    store = {}
    on, off = {'ENUM_Q_CUBE_PAIR': '2'}, {}
    assert w.check_shared_run_env(_OnceQueue(store), RUN, on) is None     # first node
    assert json.loads(store[w.RUN_SETTINGS])['enum_q_env'] == on
    assert w.check_shared_run_env(_OnceQueue(store), RUN, on) is None     # added later
    for other in (off, {'ENUM_Q_CUBE_PAIR': '1'}, dict(on, ENUM_Q_X='y')):
        assert 'same settings' in w.check_shared_run_env(_OnceQueue(store), RUN, other)
    store[w.RUN_SETTINGS] = b'not json'
    assert 'unreadable' in w.check_shared_run_env(_OnceQueue(store), RUN, on)
    # A queue it can neither write nor read: refuse rather than guess.
    msg = w.check_shared_run_env(_OnceQueue(broken=True), RUN, on, tries=2, wait=0)
    assert 'could not' in msg


def test_piece_queue_nodes_and_whole_cell_nodes_cannot_share_a_run():
    w = _worker()
    if w is None:
        return
    store = {}
    pq, plain = {'PISOT_TEST_PIECE_QUEUE': 'dynamo'}, {}
    assert w.check_shared_run_env(_OnceQueue(store), RUN, pq) is None
    assert json.loads(store[w.RUN_SETTINGS])['piece_queue'] == 'dynamo'
    assert w.check_shared_run_env(_OnceQueue(store), RUN, pq) is None
    for other in (plain, {'PISOT_TEST_PIECE_QUEUE': '0'}):                # both mean "off"
        assert 'PISOT_TEST_PIECE_QUEUE' in w.check_shared_run_env(_OnceQueue(store), RUN, other)
    store = {}
    assert w.check_shared_run_env(_OnceQueue(store), RUN, plain) is None
    # With the setting off the run is recorded exactly as before this field existed.
    assert set(json.loads(store[w.RUN_SETTINGS])) == {'run_id', 'enum_q_env', 'host', 'ts'}
    assert w.check_shared_run_env(_OnceQueue(store), RUN, {'PISOT_TEST_PIECE_QUEUE': '0'}) is None
    assert 'PISOT_TEST_PIECE_QUEUE' in w.check_shared_run_env(_OnceQueue(store), RUN, pq)
    # Nodes that split to different depths cannot share a run either.
    store = {}
    deep = dict(pq, PISOT_TEST_PIECE_QUEUE_SPLIT_DEPTH='6')
    assert w.check_shared_run_env(_OnceQueue(store), RUN, deep) is None
    assert w.check_shared_run_env(_OnceQueue(store), RUN, deep) is None
    assert 'split depth' in w.check_shared_run_env(_OnceQueue(store), RUN, pq)
    assert 'split depth' in w.check_shared_run_env(
        _OnceQueue(store), RUN, dict(pq, PISOT_TEST_PIECE_QUEUE_SPLIT_DEPTH='5'))
    # A run recorded before this field existed counts as off.
    store[w.RUN_SETTINGS] = json.dumps({'run_id': RUN, 'enum_q_env': {}}).encode()
    assert w.check_shared_run_env(_OnceQueue(store), RUN, plain) is None
    assert 'PISOT_TEST_PIECE_QUEUE' in w.check_shared_run_env(_OnceQueue(store), RUN, pq)


def test_only_cells_leaves_just_the_named_cells():
    import only_cells as oc
    keep = [oc.parse_cell('B13.1.5'), oc.parse_cell('A13.0.4')]
    data = oc.exclusions(keep, 13, 13)
    path = os.path.join(tempfile.mkdtemp(), 'only.json')
    with open(path, 'w') as f:
        json.dump(data, f)
    ex = Exclusions(path)
    ex.refresh()                       # the worker's own loader accepts it
    assert [k for k in _universe(13) if k not in ex.keys] == sorted(keep)
    for bad in ('B13.2.5', 'C13.1.5', 'B13.1.1', 'B18.1.5', 'B13.1'):
        try:
            oc.parse_cell(bad)
        except Exception:
            continue
        raise AssertionError(bad)
    try:
        oc.exclusions(keep, 14, 14)
    except ValueError:
        pass
    else:
        raise AssertionError('a cell outside the t range was accepted')


def test_worker_refuses_mixed_locations():
    w = _worker()
    if w is None:
        return
    ok = dict(test_run=RUN, s3_queue=f's3://b/queue/t12-13/test-runs/{RUN}',
              results_file=f'/d/speculative/{RUN}/results.jsonl',
              ckpt_dir=f'/d/speculative/{RUN}/ckpt')
    assert w.check_test_run_args(**ok) is None
    assert w.check_test_run_args(**dict(ok, s3_queue='')) is None          # one node alone
    assert w.check_test_run_args(**dict(ok, s3_queue=ok['s3_queue'] + '/')) is None
    assert w.check_test_run_args('', 's3://b/queue/t12-13', '', '') is None  # proof
    for bad in (dict(s3_queue='s3://b/queue/t12-13'),                       # proof queue
                dict(s3_queue='s3://b/queue/t12-13/test-runs/other'),
                dict(s3_queue=f's3://b/test-runs/{RUN}/sub'),
                dict(results_file='/d/q_search_results.jsonl'),             # proof results
                dict(results_file=''), dict(ckpt_dir=''),
                dict(ckpt_dir='/d/q_search_checkpoint'),                    # proof checkpoints
                dict(test_run='../x'), dict(test_run='a/b'), dict(test_run='x' * 65)):
        assert w.check_test_run_args(**dict(ok, **bad)), bad
    # The other direction: a proof worker on a test queue would believe the
    # test's done markers.
    assert 'proof' in w.check_test_run_args('', ok['s3_queue'], '', '')
    tmp = tempfile.mkdtemp()
    old = os.environ.get('PISOT_RUN_MODE')
    try:
        os.environ['PISOT_RUN_MODE'] = 'proof'
        p = os.path.join(tmp, 'ledger.jsonl')
        led = w.ShadowLedger(p, test_run=RUN)
        led.emit('task_claim')
        led.close()
        with open(p) as f:
            rec = json.loads(f.read())
        assert rec['test_run'] == RUN and rec['run_mode'] == 'speculative', rec
    finally:
        os.environ.pop('PISOT_RUN_MODE')
        if old is not None:
            os.environ['PISOT_RUN_MODE'] = old
        shutil.rmtree(tmp, ignore_errors=True)
    print('[ok] test work only in the run\'s own places, proof work never there')


# --- the status feed -------------------------------------------------------

def test_feed_keeps_proof_and_test_apart():
    cells = _universe(10)
    with ProofDir() as tmp:
        before = ws.collect_state()
        node = Node(tmp, 'n1', cells)
        node.finish(cells[0], cells[1], statuses=('EMPTY', 'BUDGET_EXCEEDED'))
        node.finish(cells[2], statuses=('FOUND',))
        node.working(cells[3], surv=9)
        st = node.state()
        # Whatever the test does, every proof figure stays put.
        for k in ('completed_tasks', 'surv_done', 'surv_active', 'dead_pisots', 'valid_pisots',
                  'valid_cells', 'pending_lll', 'coverage_by_t', 'coverage_cells',
                  'certificate_by_t'):
            assert st[k] == before[k], (k, st[k], before[k])
        assert before['test_run'] is None and before['run_mode'] == 'proof'
        assert st['run_mode'] == 'speculative'
        run = st['test_run']
        assert (run['id'], run['total'], run['done']) == (RUN, len(cells), 3), run
        assert run['valid'] == 1 and run['surv'] == 2 * 2 + 1 + 9, run
        (row,) = run['rows']
        shown = {(q[0], 10, int(q[1]), i + 2): c
                 for q, s in row['cells'].items() for i, c in enumerate(s)}
        assert len(shown) == 4 * 14
        for k, c in shown.items():
            assert c == ('d' if k in cells[:3] else 'p' if k in cells else 'x'), (k, c)
        # What the node is doing now is the test's work, labelled as such.
        (task,) = st['active_tasks']
        assert task['test_run'] == RUN and task['pct'] == 30.0
        assert st['total_nodes'] == 3 * 100 + 1000
        (cert,) = st['test_certificate_by_t']
        assert cert['t'] == 10 and cert['done'] == 3 and len(cert['records']) == 3
        # An excluded cell the run was told to include is simply part of it.
        node.cells = cells + [('A', 10, 0, 14)]
        node.write_run()
        assert node.state()['test_run']['rows'][0]['cells']['A0'][12] == 'p'
        node.write_run(cells=None)      # unreadable: keep the last good list
        assert node.state()['test_run']['total'] == len(cells) + 1
        # A node that stopped working on the run reports no active cells.
        with open(os.path.join(node.dir, 'ended'), 'w') as f:
            f.write('failed\n')
        st = node.state()
        assert st['test_run']['ended'] == 'failed' and st['active_tasks'] == []
    print('[ok] feed: proof figures untouched by a test run; test row = the run\'s own cells')


def test_pulse_carries_the_test_row():
    with ProofDir() as tmp:
        every = [k for t in range(8, 18) for k in _universe(t)]
        node = Node(tmp, 'n1', every)
        node.finish(*every[::2])
        for k in every[1:9:2]:
            node.working(k)
        full = node.feed(1, action_feed={
            'counts': {}, 'recent': [{'id': 's', 'action': 'steal'}]
            + [{'id': str(i), 'action': 'split'} for i in range(60)]})
        p = ws.pulse_payload(full, 'status_x', 1.0, 1.0)
        assert p['test_run']['rows'] == full['test_run']['rows']
        assert len(p['test_run']['rows']) == 10
        assert 'test_certificate_by_t' not in p
        assert len(json.dumps(p)) < 8192, len(json.dumps(p))     # the relay's limit is 16 KB
        kinds = [e['action'] for e in p['action_feed']['recent']]
        assert len(kinds) == ws.PULSE_RECENT and kinds[0] == 'steal', kinds
        assert p['action_feed']['recent'][-1]['id'] == '59'
        assert 'test_run' not in ws.pulse_payload({'run_mode': 'proof'}, 'x', 1.0, 1.0)
    print('[ok] pulse: every test row each second; a burst of splits keeps the steal')


def test_row_percent_counts_running_cells():
    """A row whose cells are all under way does not read 0%, and is not 100% until every cell is done."""
    cells = _universe(10)
    with ProofDir() as tmp:
        proof = _as_feed(ws.collect_state(), NOW)
        a = Node(tmp, 'n1', cells)
        a.working(cells[0], done=1, left=99)    # 1% in
        a.working(cells[1], done=3, left=7)     # 30% in
        feed = a.feed(NOW)
        pages = render({'now': NOW, 'gcp': feed, 'aws': {'AWS-E2': proof}})
        if pages is None:
            return
        row = _rows(pages[0], True)[10]
        want = round(100 * (0.01 + 0.3) / len(cells))
        assert row['pct'] == f'{max(1, want)}%' and 'finished, 2 running' in row['title'], row
        assert row['pct'] != '0%'
    print('[ok] a test row counts the running cells in its percentage, never 0% while one runs')


def test_aggregator_leaves_tests_out():
    def ev(i, **kw):
        return ('', '', 0, i), '', dict({'event': 'subtask_attempt', 'kind': 'spec'}, **kw)
    events = [ev(0), ev(1, run_mode='proof'), ev(2, run_mode='speculative', test_run=RUN),
              ev(3, run_mode='test'), ev(4, run_mode='speculative', test_run='other')]
    assert len(agg.select(events)) == 2
    assert len(agg.select(events, 'all')) == 5
    assert len(agg.select(events, test_run=RUN)) == 1
    print('[ok] timing summary: proof events only unless a test run is asked for')


# --- the dashboard ---------------------------------------------------------

def test_dashboard_draws_the_run():
    cells = _universe(10)
    with ProofDir() as tmp:
        proof = _as_feed(ws.collect_state(), NOW)
        a, b = Node(tmp, 'n1', cells), Node(tmp, 'n2', cells)
        a.finish(cells[0])
        b.finish(cells[1], statuses=('BUDGET_EXCEEDED',))
        a.working(cells[2])
        b.working(cells[3])
        gcp = a.feed(NOW, action_feed={'counts': {'steal': 7}, 'since_ts': NOW // 1000,
                                       'recent': []})
        e1 = b.feed(NOW)

        def failed(feed):
            return dict(feed, test_run=dict(feed['test_run'], ended='failed'), active_tasks=[])
        later = dict(proof, updated_ms=NOW + 60000)
        pages = render(
            {'now': NOW, 'gcp': proof, 'aws': {'AWS-E2': proof}},
            {'now': NOW, 'gcp': gcp, 'aws': {'AWS-E1': e1, 'AWS-E2': proof}},
            # one node failed, the other works on: the row stays
            {'now': NOW, 'gcp': failed(gcp), 'aws': {'AWS-E1': e1, 'AWS-E2': proof}},
            # both failed: back to normal
            {'now': NOW, 'gcp': failed(gcp), 'aws': {'AWS-E1': failed(e1), 'AWS-E2': proof}},
            # both went silent (crashed, reclaimed): back to normal
            {'now': NOW + 60000, 'gcp': gcp, 'aws': {'AWS-E1': e1, 'AWS-E2': later}})
        if pages is None:
            return
        plain, live, one_left, both_failed, silent = pages
        assert not _rows(plain, True)
        row = _rows(live, True)[10]
        assert row['title'].startswith(f'test run {RUN} · t=10: 2/{len(cells)} tasks'), row
        # 2 finished cells and 2 running at 30% each
        assert row['pct'] == f'{round(100 * (2 + 2 * 0.3) / len(cells))}%' and row['lit'] == 2, row  # GCP and E1 are in this run; E2 is live but not in it
        assert _quad(row, cells[0]) == 'done' and _quad(row, cells[1]) == 'hardspot'
        assert _quad(row, cells[2]) == 'active-gcp' and _quad(row, cells[3]) == 'active-aws1'
        for case in 'AB':
            for delta in (0, 1):
                for L in range(2, 16):
                    k = (case, 10, delta, L)
                    if k not in cells[:4]:
                        assert _quad(row, k) == ('pending' if k in cells else 'excluded'), k
        assert row['und'] == '1' and row['green'], row
        # The run's cells and events are in its own box, not in production's.
        (box,) = live['boxes']
        assert box['name'] == row['tag'] == 'TEST 1' and box['ts'] == [10], box
        assert box['events']['steal'] == 7 and live['events']['steal'] == 0
        assert sorted(box['tasks']) == sorted(f'{c}{t} d{d} L{L}' for c, t, d, L in cells[2:4])
        assert box['meta'] == f'2 active (GCP 1 · AWS-E1 1) · 2/{len(cells)} cells', box['meta']
        assert live['active'] == plain['active'] and not plain['boxes']
        # Normal rows, totals and banner are the same with and without the test.
        assert _rows(live, False) == _rows(plain, False)
        assert live['kpi']['done'] == plain['kpi']['done']
        assert live['kpi']['surv'] == plain['kpi']['surv']
        assert live['banner'] == plain['banner'] == ''
        # the failed node's running cell no longer counts (it is pending again); the finished cells still do
        assert _rows(one_left, True)[10]['pct'] == f'{round(100 * (2 + 0.3) / len(cells))}%'
        assert _quad(_rows(one_left, True)[10], cells[2]) == 'pending'
        for page in (both_failed, silent):
            assert not _rows(page, True) and page['events']['steal'] == 0
            assert _rows(page, False) == _rows(plain, False)
            assert page['boxes'] == [] and page['active'] == plain['active']

        # A valid Pisot in a test is loud, but never the proof's banner; and
        # nodes that disagree about the cells are flagged.
        c = Node(tmp, 'n4', cells[:-1])
        c.finish(cells[0], statuses=('FOUND',))
        c.working(cells[5])
        page, = render({'now': NOW, 'gcp': c.feed(NOW), 'aws': {'AWS-E1': e1}})
        assert f'Test run {RUN} reported a valid Pisot' in page['banner']
        assert 'different cells' in _rows(page, True)[10]['title']
    print('[ok] dashboard: test row right cell by cell, normal rows unchanged, '
          'gone when the run fails or goes silent')


def test_two_runs_at_once():
    """Two runs, on the same t, on different nodes: two boxes, nothing mixed."""
    ten = _universe(10)
    more = [k for t in (8, 9, 10) for k in _universe(t)]
    with ProofDir() as tmp:
        a = Node(tmp, 'n1', ten, run='smoke-1')
        b = Node(tmp, 'n2', more, run='bench-1')
        t0 = NOW // 1000
        a.write_run(kind='smoke', by='Drew', started_ts=t0 - 90, git_sha='2cfc1ef8f68b')
        b.write_run(kind='benchmark', by='<b>x', started_ts=t0 - 30, about=dict(ABOUT, learn='Is <i>it</i> faster?'))
        a.finish(ten[0])
        a.working(ten[1])
        b.working(ten[2])

        def feeds(ms, **kw):
            return dict({'now': ms, 'gcp': b.feed(ms, action_feed={'counts': {'split': 5}}),
                         'aws': {'AWS-E1': a.feed(ms, action_feed={'counts': {'split': 3}})}}, **kw)
        proof = _as_feed(ws.collect_state(), NOW)
        only_b = feeds(NOW, aws={'AWS-E1': proof})
        pages = render(feeds(NOW), only_b, feeds(NOW, hover='bench-1'), feeds(NOW + 1000),
                       feeds(NOW, gcp=proof))
        if pages is None:
            return
        both, one, hovered, redrawn, ended = pages
        # Numbered by start time, whichever feed comes first.
        first, second = both['boxes']
        assert (first['name'], second['name']) == ('TEST 1', 'TEST 2')
        assert first['color'] != second['color']
        assert first['info'] == ['Smoke', 'started by Drew', '2 s split timer', 'running 1.5m',
                                 'code 2cfc1ef'], first['info']
        # Text from a feed that is not a plain word is never put on the page.
        assert second['info'] == ['Benchmark', '2 s split timer', 'running 30s'], second['info']
        assert first['ts'] == [10] and second['ts'] == [8, 9, 10], (first['ts'], second['ts'])
        assert first['events']['split'] == 3 and second['events']['split'] == 5
        assert len(first['tasks']) == len(second['tasks']) == 1
        tens = [r for r in both['rows'] if r['test'] and r['t'] == 10]
        assert [r['tag'] for r in tens] == ['TEST 1', 'TEST 2'] and all(r['green'] for r in tens)
        assert _quad(tens[0], ten[0]) == 'done' and _quad(tens[1], ten[0]) == 'pending'
        # When one ends, the other keeps its number and color.
        (left,) = one['boxes']
        assert (left['name'], left['color']) == ('TEST 2', second['color'])
        # The mouse on a run's about button opens its description. It stays open when the page
        # redraws, and closes with the run.
        assert second['about'] == 'bench-1' != first['about'], (first['about'], second['about'])
        assert not both['tip'] and not ended['tip'], (both['tip'], ended['tip'])
        assert hovered['tip'] == redrawn['tip'], redrawn['tip']
        for text in ('TEST 2 · Benchmark', ABOUT['what'], ABOUT['series'], 'on t=8-10', 'Runs on GCP ',
                     'Is &#60;i&#62;it&#60;/i&#62; faster?', 'does not change the proof'):
            assert text in hovered['tip'], (text, hovered['tip'])
        assert '<b>x' not in hovered['tip']
        # The button is left of the kind; the description is left of the whole page (which
        # starts at 290 in the stand-in page) and no wider than the space there.
        assert first['first'] == 'button', first['first']
        assert hovered['tipBox'] == ['20px', '274px'], hovered['tipBox']
        # A run without its own text says so, unless the notes file has one for it.
        notes = {'runs': {'smoke-1': dict(ABOUT, what='From the notes file.')}, 'self_tests': {}}
        bare, noted = render(feeds(NOW, hover='smoke-1'), feeds(NOW, hover='smoke-1', notes=notes))
        assert 'Nobody wrote down' in bare['tip'] and 'From the notes file.' in noted['tip'], (bare, noted)
        # Pulses leave the text out to stay small; the page keeps the one from the full file.
        full = b.feed(NOW)
        pulse = json.loads(json.dumps(ws.pulse_payload(dict(full, updated_ms=NOW + 1000), 'status_x', 1.0, 1.0)))
        assert full['test_run']['about'] and 'about' not in pulse['test_run'], pulse['test_run']
        live, = render({'now': NOW + 1000, 'gcp': full, 'pulse': pulse, 'hover': 'bench-1'})
        assert ABOUT['what'] in live['tip'], live['tip']
    print('[ok] two runs at once: own rows, box, counts and color; numbers stay put')


def test_run_details_are_kept():
    w = _worker()
    if w is None:
        return
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, 'run.json')
        env = {'PISOT_TEST_KIND': 'eta', 'PISOT_TEST_BY': 'a b'}
        new = w.test_run_details(path, RUN, env)
        assert new['kind'] == 'eta' and 'by' not in new, new
        w.write_run_file(path, {'run_id': RUN, 'started_ts': 123})
        assert w.test_run_details(path, RUN, {}) == {'started_ts': 123}
        assert w.test_run_details(path, 'other', {})['started_ts'] > 123
        ra = w._run_about()
        w.write_run_file(path, {'run_id': RUN, 'about': ABOUT})
        assert w.test_run_details(path, RUN, {})['about'] == ABOUT
        assert 'about' not in w.test_run_details(path, 'other', {})
        assert w.test_run_details(path, 'other', {'PISOT_TEST_ABOUT': ra.encode(ABOUT)})['about'] == ABOUT
    print('[ok] run details: kind and starter checked, a resumed run keeps its start time')


def test_finished_run_clears():
    cells = _universe(10)
    with ProofDir() as tmp:
        # Each node knows only its own cells; the page counts the union.
        a, b = Node(tmp, 'n1', cells), Node(tmp, 'n2', cells)
        a.finish(*cells[::2])
        b.finish(*cells[1::2])

        def both(ms):
            return {'now': ms, 'gcp': a.feed(ms), 'aws': {'AWS-E1': b.feed(ms)}}
        pages = render(both(NOW), both(NOW + 29000), both(NOW + 31000))
        if pages is None:
            return
        for page in pages[:2]:
            row = _rows(page, True)[10]
            assert row['pct'] == '100%', row
            assert all(_quad(row, k) == 'done' for k in cells)
        assert not _rows(pages[2], True)
        # A page opened later learns from the feed that the run is long over,
        # also after the watcher restarted.
        whole = Node(tmp, 'n3', cells)
        whole.finish(*cells)
        fin = whole.feed(NOW)['test_run']['finished_ts']
        ws._ledgers.clear()
        assert whole.feed(NOW)['test_run']['finished_ts'] == fin
        (soon,) = render({'now': fin * 1000 + 5000, 'gcp': whole.feed(fin * 1000 + 5000)})
        (late,) = render({'now': fin * 1000 + 40000, 'gcp': whole.feed(fin * 1000 + 40000)})
        assert _rows(soon, True) and not _rows(late, True)
    print('[ok] a finished run shows 100% green for 30 s, then the page is back to normal')


def test_test_row_equals_normal_row():
    """The same work, once as proof and once as a test: identical cells."""
    cells = _universe(12)       # a row where the grid's exclusions are the caps
    with ProofDir() as tmp:
        node = Node(tmp, 'n1', cells)
        node.finish(*cells[5:9])
        node.finish(cells[9], statuses=('BUDGET_EXCEEDED', 'EMPTY'))
        node.finish(cells[10], statuses=('ERROR',))
        node.working(cells[12])
        test = node.feed(NOW)
        old = ws.RESULTS, ws.CKPT_DIR
        ws.RESULTS = os.path.join(node.dir, 'results.jsonl')
        ws.CKPT_DIR = os.path.join(node.dir, 'ckpt')
        try:
            proof = _as_feed(ws.collect_state(), NOW)
        finally:
            ws.RESULTS, ws.CKPT_DIR = old
        pages = render({'now': NOW, 'aws': {'AWS-W2': proof}},
                       {'now': NOW, 'aws': {'AWS-W2': test}})
        if pages is None:
            return
        as_proof, as_test = _rows(pages[0], False)[12], _rows(pages[1], True)[12]
        assert as_test['cells'] == as_proof['cells'], (as_test['cells'], as_proof['cells'])
        assert as_test['pct'] == as_proof['pct'], (as_test['pct'], as_proof['pct'])
        assert as_test['und'] == as_proof['und'] == '2', (as_test['und'], as_proof['und'])
        joined = ','.join(as_test['cells'])
        for cls in ('done', 'active-aws3', 'undspot', 'hardspot', 'excluded', 'pending'):
            assert cls in joined, cls
    print('[ok] same work as proof and as test draws the same cells, % and undecided count')


# --- the accuracy checker --------------------------------------------------

SURV = 'analysis/survivor_budgets/recert_results_2026-12-22.jsonl'


def test_checker_run_bookkeeping():
    """check_run.Run: stage totals, files, events and resume, without solving."""
    if _worker() is None:
        return
    import check_run
    items = check_run.load_survivors(os.path.join(REPO, SURV), t_max=12, per_cell=2)
    assert len(check_run.load_survivors(os.path.join(REPO, SURV))) == 1167
    caps = check_run.walk_caps_from({'PISOT_TEST_WALK_CAP_B': '0'})
    assert caps['B'] == 0 and caps['A'] > 0, caps
    assert check_run.walk_caps_from({'PISOT_TEST_WALK_CAP_B': '0'}, cap_b=50)['B'] == 50
    assert check_run.budget_from({}, 'MAX_NODES', 20) == 20
    assert check_run.budget_from({'PISOT_TEST_MAX_NODES': ' 200000000 '}, 'MAX_NODES', 20) == 200000000
    for bad in ('0', '-5', '2e8', 'x'):
        try:
            check_run.budget_from({'PISOT_TEST_LATE_CAP': bad}, 'LATE_CAP', 20)
            raise AssertionError(bad)
        except SystemExit as e:
            assert 'PISOT_TEST_LATE_CAP' in str(e), e
    kw = check_run.solver_kwargs('B', 20, 300, caps)
    assert kw['use_astra'] is False and kw['astra_cap'] is None, kw
    assert 'use_astra' not in check_run.solver_kwargs('A', 20, 300, caps)
    assert [i['t'] for i in items] == sorted(i['t'] for i in items)
    seen = []

    class Shadow:
        def emit(self, event, **kw):
            seen.append(event)
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, 'ckpt'))
        run = check_run.Run(tmp, items, Shadow())
        first = check_run.cell_of(items[0])
        run.open_cell(first)
        run.enter(0, 'walk')
        run.enter(0, 'lll')
        run.enter(0, 'late')
        run.write()
        t = run.totals()
        assert t['late'] == {'entered': 1, 'settled': 0, 'now': 1, 'sec': 0}, t
        ck, = os.listdir(os.path.join(tmp, 'ckpt'))
        with open(os.path.join(tmp, 'ckpt', ck)) as f:
            assert json.load(f)['stage'] == {'late': 1}
        other = {'EMPTY': 'FOUND', 'FOUND': 'EMPTY'}
        items[0]['known'] = 'EMPTY'
        run.finish(0, {'status': other['EMPTY'], 'sec': 3, 'stage_sec': {'walk': 1, 'lll': 1, 'late': 1}})
        for i in run.cells[first][1:]:
            run.finish(i, {'status': 'EMPTY', 'sec': 1, 'stage_sec': {'walk': 1}})
        t = run.totals()
        assert t['disagree'] == 1 and t['found'] == 1 and t['late']['settled'] == 1, t
        assert not os.listdir(os.path.join(tmp, 'ckpt')) and first in run.finished
        assert seen[:2] == ['task_claim', 'recertify_start'] and seen[-1] == 'task_finish', seen
        with open(run.path, 'a') as f:
            f.write('{"torn')
        again = check_run.Run(tmp, items)
        assert again.totals() == t and again.finished == run.finished
        again.close_if_done(first)
        with open(os.path.join(tmp, 'results.jsonl')) as f:
            assert len(f.readlines()) == 1             # not written twice
    print('[ok] checker run: stages, events, files and resume add up')


def test_dashboard_draws_a_checker_run():
    cells = [('B', 13, 1, 3), ('A', 13, 1, 4)]
    with ProofDir() as tmp:
        n = Node(tmp, 'n1', cells, run='chk')
        n.write_run(work='survivors', kind='verification')
        n.finish(cells[0])
        n.working(cells[1])
        path = os.path.join(n.dir, 'ckpt', 'split_A_13_1_4.json')
        with open(path) as f:
            ck = json.load(f)
        with open(path, 'w') as f:
            json.dump(dict(ck, stage={'walk': 2, 'lll': 1}), f)
        with open(os.path.join(n.dir, 'stages.json'), 'w') as f:
            json.dump({'total': 1167, 'cells': 2, 'done': 816, 'empty': 816, 'found': 0, 'open': 0,
                       'disagree': 0, 'walk': {'entered': 819, 'settled': 205, 'now': 2, 'sec': 1},
                       'lll': {'entered': 612, 'settled': 611, 'now': 1, 'sec': 1}}, f)
        feed = n.feed(NOW)
        assert feed['test_run']['stages']['walk']['settled'] == 205
        assert feed['active_tasks'][0]['stage'] == {'walk': 2, 'lll': 1}
        page, = render({'now': NOW, 'gcp': feed}) or [None]
        if page is None:
            return
        row = _rows(page, True)[13]
        assert _quad(row, cells[0]) == 'done' and _quad(row, cells[1]) == 'active-gcp'
        assert _quad(row, ('A', 13, 0, 9)) == 'faint', row
        (box,) = page['boxes']
        assert box['meta'].endswith('1/2 cells · 816/1,167 settled'), box['meta']
    print('[ok] dashboard: a checker run shows its stages, and faint cells where nothing is to check')


def test_dashboard_draws_a_certificate_check():
    cells = [('A', 14, 0, 7), ('B', 14, 1, 8), ('A', 14, 0, 8)]
    with ProofDir() as tmp:
        n = Node(tmp, 'n1', cells, run='certs')
        n.write_run(work='certs', kind='verification')
        n.finish(cells[0], cells[1])
        n.working(cells[2])
        with open(os.path.join(n.dir, 'stages.json'), 'w') as f:
            json.dump({'work': 'certs', 'total': 5, 'cells': 3, 'done': 4, 'cells_done': 2,
                       'bytes': 4_000_000, 'bytes_done': 3_000_000, 'certs': 39855, 'certs_failed': 2,
                       'claims': 13, 'claims_uncovered': 0, 'leaf_claims': 0, 'leaf_claims_uncovered': 0,
                       'failed_groups': ['cell 14 B1 8 0'], 'failed_cells': ['B|14|1|8'],
                       'worst': '-2e-1', 'disagree': 0, 'mode': 'fast'}, f)
        feed = n.feed(NOW)
        run = feed['test_run']
        assert run['work'] == 'certs' and run['stages']['certs'] == 39855, run
        row, = [r for r in run['rows'] if r['t'] == 14]
        assert row['cells']['B1'][8 - 2] == 'f' and row['cells']['A0'][7 - 2] == 'd', row
        assert row['done'] == 2, row
        page, = render({'now': NOW, 'gcp': feed}) or [None]
        if page is None:
            return
        line = _rows(page, True)[14]
        assert _quad(line, cells[0]) == 'done' and _quad(line, cells[1]) == 'failed', line
        assert _quad(line, cells[2]) == 'active-gcp'
        assert _quad(line, ('A', 14, 0, 9)) == 'faint', line
        (box,) = page['boxes']
        assert box['meta'].endswith('2/3 cells · 4/5 groups'), box['meta']
        html = box['html']
        assert 'Certificates<b>39,855</b>' in html and 'class="stage bad">Failed<b>2</b>' in html, html
        assert 'Bound<b>-2e-1</b>' in html and 'Survivors' not in html
    print('[ok] dashboard: a certificate check shows its totals, and a failed cell in red')


def test_dashboard_draws_a_program_run():
    """A program job whose program writes cells and steps itself (rust/certsearch/suite.py): its cells are
    on the grid, a failed one in red, and the box shows the steps, the step now, the time and the verdict."""
    cells = [('A', 14, 0, 7), ('B', 14, 1, 7), ('B', 14, 1, 6)]
    with ProofDir() as tmp:
        n = Node(tmp, 'n1', cells, run='prog')
        n.write_run(work='program', kind='program')
        n.finish(cells[0], cells[1])
        n.working(cells[2])
        with open(os.path.join(n.dir, 'stages.json'), 'w') as f:
            json.dump({'work': 'program', 'total': 30, 'done': 24, 'failed': 1, 'failed_steps': ['bench-root-B1-L7-c00'],
                       'failed_cells': ['B|14|1|7'], 'cells': 3, 'cells_done': 2, 'now': 'bench-l2-B1-L6-c10',
                       'now_sec': 7.0, 'sec': 125.0, 'eta_sec': 30.0, 'result': 'running'}, f)
        feed = n.feed(NOW)
        run = feed['test_run']
        assert run['work'] == 'program' and run['stages']['done'] == 24, run
        row, = [r for r in run['rows'] if r['t'] == 14]
        assert row['cells']['B1'][7 - 2] == 'f' and row['cells']['A0'][7 - 2] == 'd', row
        assert row['cells']['B1'][6 - 2] == 'p' and row['done'] == 2, row
        page, = render({'now': NOW, 'gcp': feed}) or [None]
        if page is None:
            return
        line = _rows(page, True)[14]
        assert _quad(line, cells[0]) == 'done' and _quad(line, cells[1]) == 'failed', line
        assert _quad(line, cells[2]) == 'active-gcp', line
        assert _quad(line, ('A', 14, 0, 9)) == 'faint', line
        (box,) = page['boxes']
        assert box['meta'].endswith('24/30 steps · 2/3 cells done'), box['meta']
        html = box['html']
        assert 'class="stage bad">Steps<b>24/30</b>' in html, html
        # A long step name gets the smaller type; before the end it is a status, not a verdict.
        assert 'class="stage long">Step now<b>bench-l2-B1-L6-c10</b>' in html, html
        assert 'Elapsed<b>2 min 5 s</b><em>about 30 s left' in html and 'Status<b>running</b>' in html, html
        assert 'Verdict' not in html and 'Survivors' not in html, html
        # What belongs to the proof's search does not appear: action marks, the peak band,
        # survivor marks, the event key.
        for gone in ('action-slot', ' peak', '🟢', '☠', 'event-key', 'claim'):
            assert gone not in html, (gone, html)
        # The box has the whole t row (L = 2..15), so its cells show where they sit; only its own cells are lit.
        assert re.findall(r'class="colhead"[^>]*>(\d+)<', html) == [str(L) for L in range(2, 16)], html
        assert html.count('class="hcell') == 14, html
        assert '<span class="pct full">2/3</span>' in html and ' steps</span>' in html, html
        assert 'Program run · <span class="test-name">' in html and 'Testing Checkpoints' not in html, html
        # When it has ended, the box gives a verdict and the total time.
        with open(os.path.join(n.dir, 'stages.json'), 'w') as f:
            json.dump({'work': 'program', 'total': 30, 'done': 30, 'failed': 0, 'cells': 3, 'cells_done': 3,
                       'now': '', 'sec': 43.0, 'eta_sec': 0, 'result': 'passed'}, f)
        page, = render({'now': NOW, 'gcp': n.feed(NOW)})
        html = page['boxes'][0]['html']
        assert 'Verdict<b>passed</b>' in html and '<em>in all</em>' in html and 'Status' not in html, html
    print('[ok] dashboard: a program run shows its cells, a failed one in red, and its steps')


def test_dashboard_shows_the_undecided_cells_of_a_sweep():
    """A sweep (rust/certsearch/suite.py --suites sweep) passes with cells whose jobs decided nothing (stages.json
    `undecided`): the verdict stays `passed`, and the box says how many such cells there are, in an amber box of its own.
    With none, nothing extra is shown."""
    cells = [('A', 15, 0, 7), ('B', 15, 0, 7)]
    with ProofDir() as tmp:
        n = Node(tmp, 'n1', cells, run='prog')
        n.write_run(work='program', kind='program')
        n.finish(cells[0])
        n.working(cells[1])                    # as in the program-run test above: a run with nothing in progress has no box
        stages = {'work': 'program', 'total': 4, 'done': 4, 'failed': 0, 'cells': 2, 'cells_done': 2, 'now': '', 'sec': 43.0,
                  'eta_sec': 0, 'result': 'passed', 'recheck': 'passed'}

        def box(**more):
            with open(os.path.join(n.dir, 'stages.json'), 'w') as f:
                json.dump(dict(stages, **more), f)
            page, = render({'now': NOW, 'gcp': n.feed(NOW)}) or [None]
            return None if page is None else page['boxes'][0]['html']

        html = box(undecided=[])
        if html is None:
            return
        assert 'Verdict<b>passed</b><em>all steps passed</em>' in html and 'Undecided' not in html, html
        html = box(undecided=['sweep-001-t15-A0-L7-root-m0', 'sweep-002-t15-A0-L7-root-m1'])
        assert 'class="stage hot">Undecided<b>2</b><em>cells: jobs decided nothing</em>' in html, html
        assert 'class="stage hot">Verdict<b>passed</b><em>all steps passed · 2 with undecided jobs</em>' in html, html
        html = box(undecided=['sweep-001-t15-A0-L7-root-m0'], recheck='not asked (no exact re-check ran)')
        assert 'Undecided<b>1</b><em>cell: jobs decided nothing</em>' in html, html
        assert 'all steps passed · no exact re-check ran · 1 with undecided jobs' in html, html
    print('[ok] dashboard: a sweep that passed with undecided cells says how many, without changing the verdict')


def test_dashboard_draws_cells_that_share_one_progress_as_one_row():
    """A program run whose steps work on all its cells together (the fin run) names those cells in stages.json
    (shared_cells): they are lit on the grid as before, but the task list has one row, not one identical bar each."""
    cells = [('A', 14, 0, 7), ('B', 14, 1, 7), ('B', 14, 1, 6)]
    names = ['A|14|0|7', 'B|14|1|7']
    with ProofDir() as tmp:
        n = Node(tmp, 'n1', cells, run='prog')
        n.write_run(work='program', kind='program')
        for c in cells:
            n.working(c, done=2, left=4)
        stages = {'work': 'program', 'total': 6, 'done': 2, 'failed': 0, 'cells': 3, 'cells_done': 0,
                  'now': 'fin-redo', 'now_sec': 7.0, 'sec': 125.0, 'eta_sec': 30.0, 'result': 'running'}

        def box(shared):
            with open(os.path.join(n.dir, 'stages.json'), 'w') as f:
                json.dump(dict(stages, shared_cells=shared), f)
            page, = render({'now': NOW, 'gcp': n.feed(NOW)}) or [None]
            return None if page is None else page['boxes'][0]['html']

        html = box([])
        if html is None:
            return
        assert html.count('class="task-row') == 3, html          # nothing named: a row per cell, as before
        html = box(names)
        assert html.count('class="task-row') == 2, html          # the two shared cells are one row; the third keeps its own
        assert '2 cells, one progress: A14 d0 L7, B14 d1 L7' in html and 'B14 d1 L6' in html, html
        assert html.count('33%<span class="task-subtasks"> · 2/6 steps</span>') == 2, html
        # all three cells are still lit on the grid
        page, = render({'now': NOW, 'gcp': n.feed(NOW)})
        line = _rows(page, True)[14]
        assert all(_quad(line, c).startswith('active') for c in cells), line
        # one shared cell alone is not a group: it keeps its row
        assert box(['A|14|0|7']).count('class="task-row') == 3
    print('[ok] dashboard: cells that share one progress are one row, the rest keep theirs')


def test_dashboard_draws_no_frozen_mark_on_a_program_run():
    """A program run has long steps and no count that moves inside one, so a task whose count has not changed for
    11 minutes is not marked frozen. Any other test run still is."""
    cells = [('A', 14, 0, 7), ('B', 14, 1, 7)]

    def last_box(work):
        with ProofDir() as tmp:
            n = Node(tmp, 'n1', cells, run='prog')
            if work:
                n.write_run(work=work, kind=work)
                with open(os.path.join(n.dir, 'stages.json'), 'w') as f:
                    json.dump({'work': work, 'total': 7, 'done': 6, 'failed': 0, 'cells': 2, 'cells_done': 0,
                               'now': 'fin-check', 'now_sec': 700.0, 'sec': 900.0, 'eta_sec': 0, 'result': 'running'}, f)
            for c in cells:
                n.working(c, done=2, left=4)
            # 11 minutes of polls with nothing changed; the page pauses its frozen timer over gaps above 7 s
            ticks = [NOW + i * 5000 for i in range(135)]
            pages = render(*[{'now': t, 'gcp': n.feed(t)} for t in ticks])
            return None if pages is None else pages[-1]['boxes'][0]['html']

    html = last_box('program')
    if html is None:
        return
    assert html.count('class="task-row') == 2 and 'frozen' not in html, html
    assert '🧊' in last_box(None), 'a search test run still shows a frozen task'
    print('[ok] dashboard: a program run shows no frozen mark, another test run still does')


def test_each_kind_of_run_shows_the_marks_its_kind_has():
    """docs/TEST_RUNS.md, "The shared visuals": a program run (one node, steps and whole cells) shows no node action
    marks, event counts or peak band; every other kind of run is drawn as a search is. Written out here, not read from
    the page's RUN_MARKS table, so that a wrong table entry fails."""
    cells = [('A', 14, 0, 7), ('B', 14, 1, 7)]
    for work, kind, has_marks in ((None, 'smoke', True), ('survivors', 'verification', True), ('certs', None, True),
                                  ('recheck', None, True), ('program', 'program', False)):
        with ProofDir() as tmp:
            n = Node(tmp, 'n1', cells, run='prog')
            n.write_run(**{k: v for k, v in (('work', work), ('kind', kind)) if v})
            n.finish(cells[0])
            n.working(cells[1], done=2, left=4)
            page, = render({'now': NOW, 'gcp': n.feed(NOW)}) or [None]
            if page is None:
                return
            box = page['boxes'][0]['html']
            seen = {'action marks': 'action-slot' in json.dumps(page), 'event counts': 'event-key' in box,
                    'peak band': ' peak' in box}
            for mark, shown in seen.items():
                assert shown == has_marks, (work, mark, shown, 'expected', has_marks)
    print('[ok] dashboard: each kind of run shows the marks its kind has')


def test_the_frozen_mark_is_only_for_runs_whose_count_moves_inside_a_step():
    """docs/TEST_RUNS.md, "The shared visuals": after 11 minutes with no change a search and a checker run show the
    frozen mark; a program run, a certificate check and a recheck do not, because they report a step or a group only
    when it ends, so a long one looks the same as a stuck one. Expectations written out from the rule, not read from
    the page's RUN_MARKS table."""
    cells = [('A', 14, 0, 7), ('B', 14, 1, 7)]
    for work, kind, frozen in ((None, 'smoke', True), ('survivors', 'verification', True), ('certs', None, False),
                               ('recheck', None, False), ('program', 'program', False)):
        with ProofDir() as tmp:
            n = Node(tmp, 'n1', cells, run='prog')
            n.write_run(**{k: v for k, v in (('work', work), ('kind', kind)) if v})
            for c in cells:
                n.working(c, done=2, left=4)
            ticks = [NOW + i * 5000 for i in range(135)]       # 11 minutes of polls; the page pauses its timer over gaps above 7 s
            pages = render(*[{'now': t, 'gcp': n.feed(t)} for t in ticks])
            if pages is None:
                return
            shown = '🧊' in pages[-1]['boxes'][0]['html']
            assert shown == frozen, (work, 'frozen mark shown' if shown else 'frozen mark missing', 'expected', frozen)
    print('[ok] dashboard: the frozen mark shows for a search and a checker run, not for a program run, a certificate check or a recheck')


def test_a_run_can_say_what_it_shows_and_the_page_ignores_what_it_cannot_read():
    """`shows` in a run's stages.json (docs/TEST_RUNS.md) overrides the page's table line for its `work`; a key the
    page does not know, or a value that is not true or false, changes nothing."""
    cells = [('A', 14, 0, 7), ('B', 14, 1, 7)]
    base = {'work': 'survivors', 'total': 4, 'cells': 2, 'cells_done': 0, 'result': 'running'}

    def box(shows, polls=1):
        with ProofDir() as tmp:
            n = Node(tmp, 'n1', cells, run='prog')
            n.write_run(work='survivors', kind='verification')
            for c in cells:
                n.working(c, done=2, left=4)
            st = dict(base) if shows is None else dict(base, shows=shows)
            with open(os.path.join(n.dir, 'stages.json'), 'w') as f:
                json.dump(st, f)
            ticks = [NOW + i * 5000 for i in range(polls)]
            pages = render(*[{'now': t, 'gcp': n.feed(t)} for t in ticks])
            return None if pages is None else pages[-1]['boxes'][0]['html']

    plain = box(None)
    if plain is None:
        return
    assert 'event-key' in plain, plain                           # a checker run shows its event counts
    assert 'event-key' not in box({'event_key': False}), 'a run that says it has no event counts shows none'
    assert '🧊' in box(None, polls=135) and '🧊' not in box({'frozen_mark': False}, polls=135), \
        'a run that says its count does not move inside a step loses the frozen mark that the table gives a checker run'
    # nothing the page cannot read changes anything: not a string, not a number, not an unknown key, not the title
    junk = {'event_key': 'no', 'frozen_mark': 1, 'action_marks': None, 'bogus': False, 'title': 'Hacked', 'counts_steps': [True]}
    assert box(junk) == plain, 'unreadable `shows` values must be ignored'
    assert box('event_key') == plain and box([False]) == plain, '`shows` that is not an object must be ignored'
    print('[ok] dashboard: a run can say what it shows; unreadable values are ignored')


def test_dashboard_draws_a_recheck_run():
    """An exact recheck (recheck_run.py): its own totals box, not the survivors box; a cell with a failed
    group has no results row yet is drawn red; the verdict comes only from `result`."""
    cells = [('A', 14, 0, 7), ('B', 14, 1, 8), ('A', 14, 0, 8), ('B', 14, 0, 8)]
    sha = 'd3a50173' + '0' * 56
    stages = {'work': 'recheck', 'total': 24, 'groups_total': 24, 'groups_done': 10, 'groups_failed': 1,
              'done': 10, 'certificates': 1430812, 'certificates_failed': 2, 'claims': 212, 'claims_uncovered': 0,
              'leaf_claims': 0, 'leaf_claims_uncovered': 0, 'cells': 4, 'cells_done': 1,
              'bytes': 4_000_000, 'bytes_done': 1_000_000, 'failed_cells': ['B|14|1|8'],
              'checker_sha256': sha, 'expected_certificates': 3573077, 'expected_claims': 530}
    with ProofDir() as tmp:
        n = Node(tmp, 'n1', cells, run='rck')
        n.write_run(work='recheck', kind='verification')
        n.finish(cells[0])
        n.working(cells[2])
        with open(os.path.join(n.dir, 'stages.json'), 'w') as f:
            json.dump(stages, f)
        feed = n.feed(NOW)
        run = feed['test_run']
        assert run['work'] == 'recheck' and run['stages']['certificates'] == 1430812, run
        row, = [r for r in run['rows'] if r['t'] == 14]
        # B1 L8 has no results row (a failed group) and is still red; an untouched cell is pending
        assert row['cells']['B1'][8 - 2] == 'f' and row['cells']['A0'][7 - 2] == 'd', row
        assert row['cells']['B0'][8 - 2] == 'p' and row['done'] == 1, row
        page, = render({'now': NOW, 'gcp': feed}) or [None]
        if page is None:
            return
        line = _rows(page, True)[14]
        assert _quad(line, cells[0]) == 'done' and _quad(line, cells[1]) == 'failed', line
        assert _quad(line, cells[2]) == 'active-gcp' and _quad(line, cells[3]) == 'pending', line
        assert _quad(line, ('A', 14, 0, 9)) == 'faint', line
        (box,) = page['boxes']
        # as for a certificate check, the header counts the red cell among the cells settled; the box says 1/4 done
        assert box['meta'].endswith('2/4 cells · 10/24 groups'), box['meta']
        html = box['html']
        assert 'Survivors' not in html and 'settled' not in box['meta'], box
        assert 'Groups<b>10/24</b>' in html and 'Certificates<b>1,430,812</b>' in html, html
        assert 'earlier run 3,573,077' in html and 'earlier run 530' in html, html
        assert 'class="stage bad">Failed<b>2</b>' in html and '1 groups' in html, html
        assert 'Verdict<b>running</b>' in html and 'Verdict<b>passed' not in html, html
        assert 'checker d3a50173' in html and 'exact recheck' in html, html
        assert 'does not mean the search cell has no survivors' in html, html
        # the verdict is only what the run says; a sha that is not 64 hex digits is not drawn
        stages.update(result='passed', checker_sha256='<b>x</b>')
        with open(os.path.join(n.dir, 'stages.json'), 'w') as f:
            json.dump(stages, f)
        page, = render({'now': NOW, 'gcp': n.feed(NOW)})
        html = page['boxes'][0]['html']
        assert 'Verdict<b>passed</b>' in html and '<b>x</b>' not in html and not re.search(r'checker [0-9a-f]{8}', html), html
    print('[ok] dashboard: a recheck run shows its own totals, a failed cell in red, and no survivors')


def test_excluded_cells_show_excluded():
    """The page's limits are the workers' limits, on every line. An excluded
    cell shows excluded even on a finished line, unless it really ran."""
    html = open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8').read()
    table = re.search(r'const HEAT_ASTRA_EXCL = \{(.*?)\};', html, re.S).group(1)
    page = {(int(t), q[0], int(q[1])): int(n) for t, q, n in
            re.findall(r"'(\d+)\|([AB][01])':(\d+)", table)}
    for t in range(8, 18):
        cells = set(_universe(t))
        for case, delta in (('A', 0), ('A', 1), ('B', 0), ('B', 1)):
            for L in range(2, 16):
                runs = (case, t, delta, L) in cells
                assert runs == (L < page[t, case, delta]), (case, t, delta, L)
    with ProofDir():
        past = ('A', 8, 0, 12)                  # beyond the limit, but it was run
        with open(ws.RESULTS, 'a') as f:
            for k in _universe(8) + _universe(10) + [past]:
                f.write(json.dumps(_row(k)) + '\n')
        page, = render({'now': NOW, 'gcp': _as_feed(ws.collect_state(), NOW)})
    rows = {r['t']: r for r in page['rows'] if not r['test']}
    for t in (8, 10):
        ran = set(_universe(t)) | {past}
        assert rows[t]['pct'] == '100%', rows[t]
        for i, cell in enumerate(rows[t]['cells']):
            for q, cls in zip(Q_ORDER, cell.split(',')):
                want = (q[0], t, int(q[1]), i + 2) in ran
                assert (cls == 'excluded') == (not want), (t, i + 2, q, cls)
    print('[ok] excluded cells show excluded on t=8-17; an excluded cell that ran stays done')


def test_root_coordinate_overlay_is_only_an_outline():
    """The quadrants that the root-coordinate certificates close are outlined on the proof row, and nothing else
    about them changes. The table is rebuilt here from analysis/root_coordinate_cuts/certs/summary.json by one rule:
    every first coefficient covered and checked, and not already past the page's cap. A first coefficient the first
    run left counts as covered when the saved report of claims-t14-8 accepts it for all 8 masks. The 14 quadrants at
    t = 14, 15 left the outline on 2026-12-31: they are past the cap now (COORD_EXCL_L, test_coord_caps.py).
    No worker reads this table."""
    html = open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8').read()
    caps = {k: int(n) for k, n in re.findall(
        r"'(\d+\|[AB][01])':(\d+)", re.search(r'const HEAT_ASTRA_EXCL = \{(.*?)\};', html, re.S).group(1))}
    with open(os.path.join(REPO, 'analysis', 'root_coordinate_cuts', 'certs', 'summary.json')) as f:
        summary = json.load(f)
    with open(os.path.join(REPO, 'analysis', 'root_coordinate_cuts', 'certs', 'claims-t14-8', 'claims_report.txt'),
              encoding='utf-8') as f:
        report = {(t, q, L, mask): [tuple(map(int, r.split('..'))) for r in ranges.split(', ')] for t, q, L, mask, ranges
                  in re.findall(r'^    (\d+) ([AB][01]) L=(\d+) mask=(\d): ([\d., ]+)$', f.read(), re.M)}
    want, by_claims = {}, []
    for t, cases in summary['squares'].items():
        for q, ls in cases.items():
            for L, d in ls.items():
                claimed = bool(d.get('a1_left')) and all(
                    any(a <= v <= b for a, b in report.get((t, q, L, str(m)), ())) for m in range(8) for v in d['a1_left'])
                closed = d['a1_after'] == 0 and d.get('checked') or claimed
                if closed and not d.get('not_finished') and int(L) < caps[f'{t}|{q}']:
                    if claimed:
                        by_claims.append((int(t), q, int(L)))
                    want.setdefault((int(t), q), set()).add(int(L))
    table = re.search(r'const HEAT_ROOT_COORD = \{(.*?)\};', html, re.S).group(1)
    page = {(int(t), q): set(map(int, ls.split(','))) for t, q, ls in
            re.findall(r"'(\d+)\|([AB][01])': \[([\d, ]+)\]", table)}
    assert page == want, (sorted(page.items()), sorted(want.items()))
    # was [(14, 'A0', 7)]: that cell is at the cap now, so it is no longer outlined
    assert by_claims == [], by_claims
    # was 20: the 14 at t = 14, 15 are excluded now
    assert sum(len(v) for v in want.values()) == 6, want
    assert not {t for t, _ in want} & {14, 15}, want
    for name in ('worker.py', 'watch_status.py'):
        text = open(os.path.join(REPO, 'muse-resume', 'pipeline', name), encoding='utf-8').read()
        # A comment may cite the evidence (COORD_EXCL_L, a separate table, does); no code may read the table or its source.
        code = '\n'.join(line.split('#', 1)[0] for line in text.splitlines())
        assert 'HEAT_ROOT_COORD' not in text and 'summary.json' not in code and 'root_coordinate' not in code, name
    with ProofDir():
        out = render({'now': NOW, 'gcp': _as_feed(ws.collect_state(), NOW)})
    if out is None:
        return
    page_out, = out
    proof = _rows(page_out, False)
    for t in range(8, 18):
        for i in range(14):
            L = i + 2
            marks = proof[t]['rc'][i]
            classes = proof[t]['cells'][i].split(',')
            for qi, q in enumerate(Q_ORDER):
                assert (marks[qi] == '1') == (L in want.get((t, q), ())), (t, L, q, marks)
                if marks[qi] == '1':
                    assert classes[qi] != 'excluded', (t, L, q, classes)
    print('[ok] dashboard: 6 quadrants closed by root-coordinate certificates are outlined, none of them excluded, '
          'and no worker reads the table')


def test_checker_finds_differences():
    cells = _universe(10)[:6]
    with ProofDir() as tmp:
        a, b = Node(tmp, 'n1', cells), Node(tmp, 'n2', cells)
        a.finish(*cells[:3])
        b.finish(*cells[3:])
        ledger = os.path.join(tmp, 'ledger.jsonl')
        with open(ledger, 'w') as f:
            for k in cells:
                f.write(json.dumps(dict(_row(k), Q_count=999)) + '\n')
        whole = Node(tmp, 'n3', cells)
        whole.finish(*cells)
        feed = whole.feed(1)
        dirs = [a.dir, b.dir]
        problems, s = ctr.check(dirs, [('feed', feed)], ledger)
        assert problems == [], problems
        assert s['finished'] == 6 and s['compared_with_ledger'] == 6, s
        assert s['per_node'] == [3, 3], s

        def one(text, dirs=dirs, feeds=(), ledger=ledger, **kw):
            found = ctr.check(dirs, feeds, ledger, **kw)[0]
            assert len(found) == 1 and text in found[0], (text, found)
        one('3 cells have no result', dirs=[a.dir])
        assert ctr.check([a.dir], (), ledger, partial=True)[0] == []
        one('labelled as proof', feeds=[('f', dict(feed, run_mode='proof'))])
        one('no result', dirs=[a.dir], feeds=[('f', feed)], partial=True)
        one('shows run', feeds=[('f', {'run_mode': 'proof'})])
        extra = Node(tmp, 'n4', cells)
        extra.finish(('A', 10, 0, 13))
        one('outside the run', dirs=dirs + [extra.dir])
        again = Node(tmp, 'n5', cells)
        again.finish(cells[0], statuses=('FOUND',))
        one('EMPTY in one result, FOUND in another result', dirs=dirs + [again.dir])
        # A dead candidate only one side lists is a note (newer cuts drop
        # them earlier), unless strict; a live one is always a difference.
        dead = Node(tmp, 'n7', cells[:1])
        dead.finish(cells[0], statuses=('EMPTY', 'EMPTY'))
        problems, s = ctr.check([dead.dir], (), ledger)
        assert problems == [] and len(s['notes']) == 1, (problems, s)
        one('1 EMPTY survivors in the test are not listed', dirs=[dead.dir], strict=True)
        for status in ('BUDGET_EXCEEDED', 'FOUND', None):
            live = Node(tmp, f'n8{status}', cells[:1])
            live.finish(cells[0], statuses=('EMPTY', status))
            one('missing from the ledger', dirs=[live.dir])
        # The ledger left a survivor undecided and the test does not list it: a
        # difference, unless a later recheck proved it EMPTY.
        row = _row(cells[0], statuses=('EMPTY', 'BUDGET_EXCEEDED'))
        old, rechecks = os.path.join(tmp, 'old.jsonl'), os.path.join(tmp, 'rechecks.jsonl')
        with open(old, 'w') as f:
            f.write(json.dumps(row) + '\n')
        lost = Node(tmp, 'n11', cells[:1])
        lost.finish(cells[0], statuses=('EMPTY',))
        one('missing from the test', dirs=[lost.dir], ledger=old)
        for status, text in (('EMPTY', None), ('FOUND', 'FOUND in the ledger, missing from the test'),
                             ('BUDGET_EXCEEDED', 'missing from the test')):
            with open(rechecks, 'w') as f:
                f.write(json.dumps({'key': ws._surv_key(cells[0], row['survivors'][1]['Q']),
                                    'status': status}) + '\n')
            ws._recert_cache.clear()
            if text:
                one(text, dirs=[lost.dir], ledger=old, rechecks=rechecks)
            else:
                assert ctr.check([lost.dir], (), old, rechecks=rechecks)[0] == []
        # Cells the search leaves out (long self-test): the ledger has no row to
        # compare with, but the exclusions say nothing is FOUND there.
        past = ('A', 10, 0, 13)
        audit = Node(tmp, 'n9', [past])
        audit.finish(past, statuses=('EMPTY', 'BUDGET_EXCEEDED'))
        problems, s = ctr.check([audit.dir], (), ledger)
        assert problems == [] and s['excluded_cells'] == 1 and len(s['notes']) == 1, (problems, s)
        broken = Node(tmp, 'n10', [past])
        broken.finish(past, statuses=('FOUND',))
        one('FOUND in an excluded cell', dirs=[broken.dir])
        fewer = Node(tmp, 'n6', cells[:5])
        one('covers different cells', dirs=dirs + [fewer.dir])
        with open(ledger, 'a') as f:
            f.write(json.dumps(_row(cells[0], statuses=('FOUND',))) + '\n')
        one('EMPTY in the test, FOUND in the ledger')
    print('[ok] checker: coverage, answers and display differences are each reported')


# --- real workers, shared queue --------------------------------------------

SMALL = [('A', 8, 1, 3), ('B', 8, 0, 3), ('A', 8, 0, 2), ('A', 8, 0, 3),
         ('B', 8, 1, 2), ('A', 8, 1, 2), ('B', 8, 0, 2)]


class Fleet:
    """Real workers on a throwaway tree, sharing one stand-in bucket."""
    QUEUE = 's3://bucket/queue/t12-13'

    def __init__(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.pipe = os.path.join(self.tmp, 'muse-resume', 'pipeline')
        self.bucket = os.path.join(self.tmp, 's3')
        os.makedirs(self.pipe)
        for name in os.listdir(PIPE):
            if name.endswith('.py'):
                shutil.copy(os.path.join(PIPE, name), self.pipe)
        os.makedirs(os.path.join(self.tmp, 'cluster'))
        for name in ('s3_queue.py', 'ckpt_sync.py', 'run_about.py'):
            shutil.copy(os.path.join(REPO, 'cluster', name), os.path.join(self.tmp, 'cluster'))
        subprocess.run(['gcc', '-O2', '-o', os.path.join(self.pipe, 'enum_q'),
                        os.path.join(PIPE, 'enum_q.c'), '-lm'], check=True)
        bin_dir = os.path.join(self.tmp, 'bin')
        os.makedirs(bin_dir)
        fake = os.path.join(bin_dir, 'aws')
        with open(fake, 'w') as f:
            f.write(f'#!/bin/sh\nexec "{sys.executable}" "{REPO}/analysis/fake_aws.py" "$@"\n')
        os.chmod(fake, 0o755)
        stub = os.path.join(self.tmp, 'stub')     # never the real S3 client
        os.makedirs(stub)
        with open(os.path.join(stub, 'boto3.py'), 'w') as f:
            f.write('raise ImportError("tests use the stand-in bucket")\n')
        excl = os.path.join(self.tmp, 'exclusions.json')
        with open(excl, 'w') as f:               # a small run: only SMALL is left
            json.dump({'version': 1, 'trace_k': 2,
                       'exclude': [list(k) for k in _universe(8) if k not in SMALL]}, f)
        about = _worker()._run_about().encode(ABOUT)
        self.env = {'PISOT_TEST_ABOUT': about, 'PATH': f'{bin_dir}:{os.environ["PATH"]}', 'HOME': self.tmp,
                    'PYTHONPATH': stub, 'FAKE_AWS_ROOT': self.bucket, 'PISOT_EXCLUSIONS': excl,
                    'PISOT_HELD_POLL_SEC': '1', 'PISOT_HELD_FULL_SEC': '1',
                    'PISOT_CKPT_SYNC_SEC': '1', 'PISOT_RECERTIFY': '0'}
        assert shutil.which('aws', path=self.env['PATH']) == fake

    def dir(self, node):
        return os.path.join(self.tmp, node, 'speculative', RUN)

    def log(self, node):
        with open(os.path.join(self.tmp, node + '.log')) as f:
            return f.read()[-2000:]

    def start(self, node, *extra, shared=True, env=None):
        d = self.dir(node)
        os.makedirs(os.path.join(d, 'ckpt'), exist_ok=True)
        with open(os.path.join(self.tmp, node + '.log'), 'a') as log:
            return subprocess.Popen(
                [sys.executable, '-u', os.path.join(self.pipe, 'worker.py'), '--t-min', '8',
                 '--t-max', '8', '--caps-mode', 'certified', '--workers', '1', '--window', '1',
                 '--results-file', os.path.join(d, 'results.jsonl'), '--ckpt-dir',
                 os.path.join(d, 'ckpt'), '--test-run', RUN, *extra,
                 *(['--s3-queue', f'{self.QUEUE}/test-runs/{RUN}'] if shared else [])],
                env=dict(self.env, **(env or {})), cwd=self.tmp, stdout=log,
                stderr=subprocess.STDOUT)

    def feed(self, node):
        out = os.path.join(self.tmp, node + '.json')
        env = dict(self.env, PISOT_S3_QUEUE=self.QUEUE, PISOT_TEST_DIR=self.dir(node),
                   PISOT_TEST_RUN_ID=RUN, PISOT_TEST_QUEUE=f'{self.QUEUE}/test-runs/{RUN}',
                   PISOT_SHADOW_LEDGER_PATH=os.path.join(self.dir(node), 'shadow_ledger.jsonl'))
        subprocess.run([sys.executable, os.path.join(self.pipe, 'watch_status.py'), '--once',
                        '--status-json', out, '--cost-state', out + '.cost'], env=env, check=True,
                       stdout=subprocess.DEVNULL, timeout=120)
        with open(out) as f:
            return json.load(f)

    def events(self, node):
        with open(os.path.join(self.dir(node), 'shadow_ledger.jsonl')) as f:
            return [json.loads(line) for line in f]

    def assert_proof_untouched(self):
        objects = [os.path.relpath(os.path.join(d, n), self.bucket)
                   for d, _, names in os.walk(self.bucket) for n in names if n != '.lock']
        assert objects and all(o.startswith(f'bucket/queue/t12-13/test-runs/{RUN}/')
                               for o in objects), objects
        self.assert_no_stray()

    def assert_no_stray(self):
        stray = [n for n in os.listdir(self.pipe)
                 if n.startswith(('q_search_results', 'q_search_checkpoint', 'shadow_ledger',
                                  'progress'))]
        assert not stray, stray

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


def _can_run_workers():
    if os.name != 'posix' or not shutil.which('gcc') or _worker() is None:
        print('[skip] real-worker test needs Linux, gcc and the maths packages')
        return False
    return True


def test_earlier_rows_go_first():
    """A later t gets a core only when no earlier t has a piece to give, and the
    cells of one t take turns."""
    worker = _worker()
    if worker is None:
        return
    cells = [('B', 9, 1, 3), ('A', 8, 1, 9), ('B', 9, 1, 4), ('A', 8, 0, 9), ('B', 8, 1, 9)]
    n = len(cells)
    left = {k: 3 for k in cells}
    start, served = 0, []
    while any(left.values()):
        for o in worker.pick_order(cells, start):
            k = cells[(start + o) % n]
            if left[k]:
                left[k] -= 1
                served.append(k)
                start = (start + o + 1) % n
                break
    assert [k[1] for k in served] == [8] * 9 + [9] * 6, served
    for i in range(0, 9, 3):
        assert len(set(served[i:i + 3])) == 3, served
    for start in range(n):
        assert sorted(worker.pick_order(cells, start)) == list(range(n))
        assert worker.pick_order(cells, start, interleave_t=True) == list(range(n))
    print('[ok] earlier rows are served first, and cells of a row take turns')


def test_two_nodes_share_a_run():
    if not _can_run_workers():
        return
    fleet = Fleet()
    try:
        procs = {n: fleet.start(n) for n in ('n1', 'n2')}
        for n, p in procs.items():
            assert p.wait(timeout=300) == 0, fleet.log(n)
        fleet.assert_proof_untouched()
        feeds = [(n, fleet.feed(n)) for n in ('n1', 'n2')]
        problems, s = ctr.check([fleet.dir('n1'), fleet.dir('n2')], feeds)
        assert problems == [], problems
        assert s['finished'] == s['cells'] == len(SMALL) and s['done_twice'] == 0, s
        assert s['compared_with_ledger'] == len(SMALL), s
        assert all(e['test_run'] == RUN and e['run_mode'] == 'speculative'
                   for n in ('n1', 'n2') for e in fleet.events(n))
        # B0 cells reuse their A1 twin's list: the pool processes kept their
        # Q parts in the run's folder, where the cache is built from.
        done = [e for n in ('n1', 'n2') for e in fleet.events(n) if e['event'] == 'task_finish']
        assert any(e['qcache_hit'] for e in done if (e['case'], e['delta']) == ('B', 0)), done
        # Every node's feed shows the whole run, not only its own part.
        assert all(f['test_run']['done'] == len(SMALL) for _, f in feeds)
        assert feeds[0][1]['completed_tasks'] == 0        # nothing in the proof ledger
        print(f'[ok] two real workers shared {s["cells"]} cells ({s["per_node"][0]} + '
              f'{s["per_node"][1]}), answers match the ledger, proof places untouched')
    finally:
        fleet.close()


def test_a_worker_told_only_some_cells_leaves_the_rest_pending():
    """--only-cells is a filter on what a worker claims. The cells it does not name
    stay in the queue untouched: no claim, no done mark, not excluded. Another worker
    without the filter then does exactly those."""
    if not _can_run_workers():
        return
    fleet = Fleet()
    try:
        mine = {('A', 8, 0, 2), ('B', 8, 1, 2)}
        names = {f'{c}_{t}_d{d}_L{L}' for c, t, d, L in mine}
        queue = os.path.join(fleet.bucket, 'bucket', 'queue', 't12-13', 'test-runs', RUN)

        def marks(sub):
            d = os.path.join(queue, sub)
            return {n[:-5] for n in os.listdir(d) if n.endswith('.json')} if os.path.isdir(d) else set()

        def finished(node):
            with open(os.path.join(fleet.dir(node), 'results.jsonl')) as f:
                return {(r['case'], r['t'], r['delta'], r['L']) for r in map(json.loads, f)}

        p = fleet.start('n1', '--only-cells', 'A8.0.2,B8.1.2,B8.1.59')
        assert p.wait(timeout=300) == 0, fleet.log('n1')
        assert finished('n1') == mine, finished('n1')
        assert marks('done') == names, marks('done')
        assert marks('claims') <= names, marks('claims')          # nothing else was ever claimed
        claimed = {(e['case'], e['t'], e['delta'], e['L']) for e in fleet.events('n1') if e['event'] == 'task_claim'}
        assert claimed == mine, claimed
        with open(os.path.join(fleet.tmp, 'n1.log')) as f:
            assert 'only_cells: B8.1.59 is' in f.read()     # a named cell it cannot do is said

        p = fleet.start('n2')
        assert p.wait(timeout=300) == 0, fleet.log('n2')
        assert finished('n2') == set(SMALL) - mine, finished('n2')
        assert len(marks('done')) == len(SMALL), marks('done')

        bad = fleet.start('n3', '--only-cells', 'B8.1', shared=False)
        assert bad.wait(timeout=60) != 0 and 'CASE T.DELTA.L' in fleet.log('n3'), fleet.log('n3')
        fleet.assert_proof_untouched()
        print('[ok] a worker told 2 cells did those 2 and claimed nothing else; '
              f'a second worker did the other {len(SMALL) - 2}')
    finally:
        fleet.close()


def test_a_node_added_with_other_settings_is_refused():
    """A node joining a shared run partway must use the run's ENUM_Q settings,
    so a run never mixes a tree searched with a cut and one searched without."""
    if not _can_run_workers():
        return
    fleet = Fleet()
    try:
        p = fleet.start('n1', '--max-subtasks', '1')
        assert p.wait(timeout=300) == 0, fleet.log('n1')
        settings = os.path.join(fleet.bucket, 'bucket', 'queue', 't12-13', 'test-runs',
                                RUN, 'run_settings.json')
        with open(settings) as f:
            assert json.load(f)['enum_q_env'] == {}
        late = fleet.start('n2', env={'ENUM_Q_CUBE_PAIR': '2'})
        assert late.wait(timeout=120) != 0, fleet.log('n2')
        assert 'same settings on every node' in fleet.log('n2'), fleet.log('n2')
        assert not os.path.exists(os.path.join(fleet.dir('n2'), 'results.jsonl'))
        ok = fleet.start('n3', '--max-subtasks', '1')
        assert ok.wait(timeout=300) == 0, fleet.log('n3')
    finally:
        fleet.close()
    print('[ok] a node added to a shared run with other ENUM_Q settings is refused')


def test_one_node_alone():
    """PISOT_TEST_SHARED=0: no queue, no S3 call at all."""
    if not _can_run_workers():
        return
    fleet = Fleet()
    try:
        p = fleet.start('n1', shared=False)
        assert p.wait(timeout=300) == 0, fleet.log('n1')
        problems, s = ctr.check([fleet.dir('n1')])
        assert problems == [] and s['finished'] == len(SMALL), (problems, s)
        assert not os.path.exists(fleet.bucket), os.listdir(fleet.bucket)
        fleet.assert_no_stray()
        print('[ok] one real worker alone finishes the run without touching S3')
    finally:
        fleet.close()


def test_a_dead_nodes_work_is_stolen():
    if not _can_run_workers():
        return
    fleet = Fleet()
    claims = os.path.join(fleet.bucket, 'bucket', 'queue', 't12-13', 'test-runs', RUN, 'claims')
    try:
        dead = fleet.start('n1', '--lease-ttl', '6')
        end = time.time() + 120
        while not (os.path.isdir(claims) and
                   any(n.endswith('.json') for n in os.listdir(claims))):
            assert time.time() < end and dead.poll() is None, fleet.log('n1')
            time.sleep(0.02)
        dead.send_signal(signal.SIGKILL)       # no drain, no release: a reclaimed node
        dead.wait()
        held = {n[:-5] for n in os.listdir(claims) if n.endswith('.json')}
        assert held
        heir = fleet.start('n2', '--lease-ttl', '6')
        assert heir.wait(timeout=300) == 0, fleet.log('n2')
        stolen = {f"{e['case']}_{e['t']}_d{e['delta']}_L{e['L']}" for e in fleet.events('n2')
                  if e['event'] == 'task_claim' and e.get('claim_kind') == 'steal'}
        assert stolen and stolen <= held, (stolen, held)
        feed = fleet.feed('n2')
        problems, s = ctr.check([fleet.dir('n1'), fleet.dir('n2')], [('n2', feed)])
        assert problems == [] and s['finished'] == len(SMALL), (problems, s)
        assert feed['action_feed']['counts']['steal'] == len(stolen), feed['action_feed']
        fleet.assert_proof_untouched()
        print(f'[ok] a killed node\'s cells ({", ".join(sorted(stolen))}) were stolen after '
              'its lease ran out, and the run still finished complete')
    finally:
        fleet.close()


def test_event_key_shows_only_what_the_run_can_emit():
    """The counts under a test run's box: a search run alone cannot steal (no shared queue), a checker run
    only emits what its runner does, a program run has none; a count that is not zero is always shown."""
    cells = [('A', 11, 0, 7), ('B', 11, 1, 8)]
    every = list(ws.ACTION_NAMES)
    shown = {}
    for name, work, shared, counts in (
            ('search alone', '', False, {}), ('search shared', '', True, {}),
            ('search alone, steal seen', '', False, {'steal': 2}),
            ('survivors', 'survivors', False, {}), ('certs', 'certs', False, {}),
            ('recheck', 'recheck', False, {}), ('program', 'program', False, {})):
        with ProofDir() as tmp:
            n = Node(tmp, 'n1', cells, run='evk')
            n.write_run(**({'work': work} if work else {}))
            n.working(cells[0])
            feed = n.feed(NOW, action_feed={'counts': {a: counts.get(a, 0) for a in every},
                                            'since_ts': NOW // 1000, 'recent': []})
            feed['test_run']['shared'] = shared
            page, = render({'now': NOW, 'gcp': feed}) or [None]
            if page is None:
                return
            shown[name] = list(page['boxes'][0]['events'])
    no_steal = [a for a in every if a != 'steal']
    assert shown['search alone'] == no_steal, shown['search alone']
    assert shown['search shared'] == every, shown['search shared']
    assert shown['search alone, steal seen'] == every, shown['search alone, steal seen']
    assert shown['survivors'] == ['claim', 'complete', 'recertify'], shown['survivors']
    assert shown['certs'] == ['claim', 'complete'] and shown['recheck'] == ['claim', 'complete'], shown
    assert shown['program'] == [], shown['program']
    print('[ok] a run\'s event counts name only the actions it can emit (search alone: no steal; checkers: 2-3; program: none)')


def test_the_header_chips_come_from_nodes_still_running_the_run():
    """Code, who started it, kind and timer describe the nodes working the run now. A node that has
    ended (idle, failed, stopped) is no longer running it, so what it last said is left out."""
    cells = _universe(10)
    with ProofDir() as tmp:
        a, b = Node(tmp, 'n1', cells), Node(tmp, 'n2', cells)
        a.write_run(kind='smoke', by='Drew', git_sha='aaaaaaa11111', sub_timeout=120)
        b.write_run(kind='benchmark', by='Other', git_sha='bbbbbbb22222', sub_timeout=30)
        a.working(cells[0])
        b.working(cells[1])
        working = a.feed(NOW)
        left = b.feed(NOW)
        left = dict(left, test_run=dict(left['test_run'], ended='idle'), active_tasks=[])
        both_working, one_left = render(
            {'now': NOW, 'gcp': working, 'aws': {'AWS-E1': b.feed(NOW)}},
            {'now': NOW, 'gcp': working, 'aws': {'AWS-E1': left}}) or [None, None]
        if one_left is None:
            return
        # The control: while both work, the page shows the first node's facts and both nodes' code.
        assert 'code aaaaaaa, bbbbbbb' in both_working['boxes'][0]['info'], both_working['boxes'][0]['info']
        # The node that left: its code, kind, name and timer are not on the page.
        assert one_left['boxes'][0]['info'][:3] == ['Smoke', 'started by Drew', '120 s split timer'], \
            one_left['boxes'][0]['info']
        assert 'code aaaaaaa' in one_left['boxes'][0]['info'], one_left['boxes'][0]['info']
        assert not any('bbbbbbb' in x or 'Other' in x for x in one_left['boxes'][0]['info'])
    print('[ok] the header chips leave out a node that has ended the run')


def test_piece_counts_reach_the_feed_and_the_page_only_while_fresh():
    """pieces.json (piece_worker.py) -> the feed's test_run.pieces -> a chip in the run's box."""
    cells = _universe(10)
    with ProofDir() as tmp:
        node = Node(tmp, 'n1', cells)
        node.working(cells[1])
        t0 = NOW // 1000

        def write(**over):
            doc = {'ts': t0, 'node': 'n1', 'cells_done': 1,
                   'cells': {'A_10_d1_L5': {'total': 30, 'open': 4, 'leased': 6, 'expired': 0, 'done': 20},
                             'A_10_d1_L6': {'total': 10, 'open': 10, 'leased': 0, 'expired': 0, 'done': 0}},
                   'fleet': {'nodes': 3, 'cores': 12, 'idle_cores': 2}}
            doc.update(over)
            with open(os.path.join(node.dir, 'pieces.json'), 'w') as f:
                json.dump(doc, f)
        assert node.state()['test_run']['pieces'] is None             # a run without the queue
        without = node.feed(NOW)
        write()
        old_time = time.time
        time.time = lambda: t0 + 30
        try:
            pieces = node.state()['test_run']['pieces']
            assert pieces == {'total': 40, 'open': 14, 'leased': 6, 'expired': 0, 'done': 20, 'ts': t0,
                              'cells': 2, 'cells_done': 1, 'nodes': 3, 'cores': 12, 'idle_cores': 2}, pieces
            feed = node.feed(NOW)
            time.time = lambda: t0 + 600                             # the node stopped writing
            assert node.state()['test_run']['pieces'] is None
            with open(os.path.join(node.dir, 'pieces.json'), 'w') as f:
                f.write('{"ts": ')                                   # half a file is no counts, not a crash
            assert node.state()['test_run']['pieces'] is None
        finally:
            time.time = old_time
        pages = render({'now': NOW, 'gcp': feed}, {'now': NOW, 'gcp': without})
        if pages is None:
            return
        page, plain = pages
        assert len(plain['boxes']) == 1 and 'pieces' not in plain['boxes'][0]['info'], plain['boxes']
        assert 'pieces 20/40 done in 2 open cells · 6 leased · 14 open · 2/12 cores idle on 3 nodes' \
            in page['boxes'][0]['info'], page['boxes'][0]['info']
    print('[ok] piece counts reach the feed and the run box while fresh, and vanish when stale or torn')

def test_checker_compares_with_cells_kept_in_the_ledger_archive():
    cells = _universe(10)[:6]
    with ProofDir() as tmp:
        node = Node(tmp, 'n1', cells)
        node.finish(*cells)
        ledger = os.path.join(tmp, 'ledger.jsonl')
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'cluster'))
        import ledger_archive
        with open(ledger, 'w') as f:
            for k in cells[:4]:
                f.write(json.dumps(_row(k)) + '\n')
        archive = os.path.join(tmp, 'ledger')          # the folder beside the results file
        for k in cells[4:]:
            path = ledger_archive.archive_path(k, archive)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'wb') as f:
                f.write(ledger_archive.encode(_row(k)))
        problems, s = ctr.check([node.dir], (), ledger)
        assert problems == [], problems
        assert s['compared_with_ledger'] == 6, s       # 4 from the main file and 2 archived
        # An archived cell that disagrees is a difference, not silently skipped.
        path = ledger_archive.archive_path(cells[5], archive)
        with open(path, 'wb') as f:
            f.write(ledger_archive.encode(_row(cells[5], statuses=('FOUND',))))
        assert ctr.check([node.dir], (), ledger)[0], 'an archived cell that disagrees was not reported'
    print('[ok] the checker compares with cells kept as their own files beside the results file')


if __name__ == '__main__':
    fns = [(name, fn) for name, fn in list(globals().items())
           if re.match(r'test_', name) and callable(fn)]
    if len(sys.argv) == 3 and sys.argv[1] == '--only':
        want = set(sys.argv[2].split(','))
        fns = [pair for pair in fns if pair[0] in want]
        assert fns, sys.argv[2]
    elif len(sys.argv) == 3 and sys.argv[1] == '--shard':
        k_s, n_s = sys.argv[2].split('/', 1)
        k, n = int(k_s), int(n_s)
        assert 1 <= k <= n, sys.argv[2]
        skip = set(filter(None, os.environ.get('PISOT_SKIP_TEST_RUN', '').split(',')))
        fns = [pair for i, pair in enumerate(fns) if i % n == k - 1 and pair[0] not in skip]
    for name, fn in fns:
        fn()
    print('all test-run checks passed')
