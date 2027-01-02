"""CI checks tying dashboard labels/actions to states clusters can emit.

Run: python3 analysis/test_dashboard_actions.py

The contract under test is deliberately end-to-end at the schema level:
worker shadow-ledger records -> watch_status.normalize_shadow_action ->
status-feed action_feed/certificate_by_t -> dashboard ACTION_DEFS and
certificate merge/state functions. If a worker event, queue claim kind,
survivor status, or dashboard label drifts, one of these checks fails.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
sys.path.insert(0, os.path.join(REPO, 'cluster'))

import watch_status as ws  # noqa: E402
from s3_queue import ClientError, S3WorkQueue  # noqa: E402


def test_shadow_action_mapping_covers_emitted_states():
    cases = [
        ({'event': 'task_claim', 'claim_kind': 'claim'}, 'claim'),
        ({'event': 'task_claim'}, 'claim'),  # pre-claim_kind ledgers
        ({'event': 'task_claim', 'claim_kind': 'steal'}, 'steal'),
        ({'event': 'subtask_attempt', 'kind': 'spec', 'status': 'split',
          'outcome': 'done'}, 'split'),
        ({'event': 'subtask_attempt', 'kind': 'spec', 'status': 'split',
          'outcome': 'timeout'}, 'split'),   # a timed-out subtask that was split
        ({'event': 'subtask_attempt', 'kind': 'spec', 'status': 'pending_atomic',
          'outcome': 'timeout'}, 'timeout'),   # could not be split: retried
        ({'event': 'subtask_attempt', 'kind': 'qcache',
          'status': 'cache_complete'}, 'qcache'),
        ({'event': 'task_waiting', 'waiting_on': 'A13 d1 L5'}, 'waiting'),
        ({'event': 'task_abandoned', 'reason': 'lease_lost'}, 'release'),
        ({'event': 'subtask_discarded', 'reason': 'capped'}, 'release'),
        ({'event': 'task_finish'}, 'complete'),
        ({'event': 'recertify_start', 'undecided': 3}, 'recertify'),
        ({'event': 'task_quarantined', 'reason': 'boom'}, 'fault'),
        ({'event': 'subtask_attempt', 'kind': 'spec',
          'status': 'exception'}, 'fault'),
        ({'event': 'subtask_attempt', 'kind': 'spec', 'status': 'split',
          'outcome': 'error'}, 'fault'),
        ({'event': 'checkpoint_push', 'result': 'failed'}, 'fault'),
        ({'event': 'checkpoint_pull', 'result': 'bad_blob'}, 'fault'),
        ({'event': 'checkpoint_pull_error', 'error': 'x'}, 'fault'),
        ({'event': 'archive_error', 'error': 'x'}, 'fault'),
    ]
    for rec, expected in cases:
        got = ws.normalize_shadow_action(rec)
        assert got == expected, (rec, got, expected)
    assert {expected for _, expected in cases} == set(ws.ACTION_NAMES)
    # Measurement/provenance and ordinary progress are not queue actions.
    for rec in ({'event': 'run_start'}, {'event': 'run_end'},
                {'event': 'checkpoint_archived'},
                {'event': 'held_elsewhere_wait'},
                {'event': 'checkpoint_push', 'result': 'pushed'},
                {'event': 'checkpoint_pull', 'result': 'kept_local'},
                {'event': 'subtask_attempt', 'kind': 'spec',
                 'status': 'subtask_done', 'outcome': 'done'},
                {'event': 'subtask_attempt', 'kind': 'spec',
                 'status': 'complete', 'outcome': 'done'}, {}, None):
        assert ws.normalize_shadow_action(rec) is None, rec

    worker = open(os.path.join(PIPE, 'worker.py')).read()
    for token in ("shadow.emit('task_claim'", "claim_kind=claim_kinds.pop",
                  "shadow.emit('task_waiting'", "shadow.emit('task_finish'",
                  "shadow.emit('recertify_start'",
                  "shadow.emit('task_quarantined'", "'run_mode': self.run_mode"):
        assert token in worker, token
    print('[ok] shadow records map to exactly the dashboard action taxonomy')


_EMIT_RE = re.compile(r"(?:shadow\.emit|_report)\(\s*'([a-z_]+)'")


def test_emit_sites_contract():
    """Every worker emit site is in SHADOW_EVENTS and vice versa, and every
    dashboard action has an emitting event. A new event type fails here
    until it is mapped to an action or given an explicit non-action reason.
    """
    src = open(os.path.join(PIPE, 'worker.py')).read()
    literal = _EMIT_RE.findall(src)
    emitted = set(literal)
    assert emitted, 'no emit sites found in worker.py'
    # The only non-literal emit calls are the _report pass-through and its
    # definition; a new dynamic emit would dodge the audit, so it fails.
    assert src.count('shadow.emit(') == sum(
        1 for m in re.finditer(r"shadow\.emit\(\s*'", src)) + 1, \
        'dynamic shadow.emit call besides _report'
    assert len(re.findall(r'\b_report\(', src)) == sum(
        1 for m in re.finditer(r"\b_report\(\s*'", src)) + 1, \
        'dynamic _report call'
    missing = emitted - set(ws.SHADOW_EVENTS)
    assert not missing, f'worker emits unmapped events: {sorted(missing)}'
    stale = set(ws.SHADOW_EVENTS) - emitted
    assert not stale, f'SHADOW_EVENTS lists events nothing emits: {sorted(stale)}'
    for event, (actions, reason) in ws.SHADOW_EVENTS.items():
        assert reason, event
        assert set(actions) <= set(ws.ACTION_NAMES), (event, actions)
    covered = {a for actions, _ in ws.SHADOW_EVENTS.values() for a in actions}
    assert covered == set(ws.ACTION_NAMES), set(ws.ACTION_NAMES) - covered
    # normalize_shadow_action agrees with the table for field variations.
    variants = [{}, {'claim_kind': 'steal'}, {'claim_kind': 'claim'},
                {'kind': 'qcache', 'status': 'cache_complete'},
                {'kind': 'spec', 'status': 'split', 'outcome': 'done'},
                {'kind': 'spec', 'status': 'split', 'outcome': 'timeout'},
                {'kind': 'spec', 'status': 'pending_atomic', 'outcome': 'timeout'},
                {'kind': 'spec', 'status': 'exception'},
                {'kind': 'spec', 'status': 'subtask_done', 'outcome': 'error'},
                {'kind': 'spec', 'status': 'resumed', 'outcome': 'done'},
                {'result': 'failed'}, {'result': 'error: boom'},
                {'result': 'pushed'}, {'result': 'remote_ahead'},
                {'result': 'bad_blob'}, {'result': 'pulled'},
                {'result': 'incompatible'}]
    seen = set()
    for event, (actions, _) in ws.SHADOW_EVENTS.items():
        for v in variants:
            got = ws.normalize_shadow_action(dict(v, event=event))
            assert got is None or got in actions, (event, v, got)
            if got:
                seen.add((event, got))
        for a in actions:
            assert (event, a) in seen, f'{event} never yields {a}'
    print(f'[ok] {len(emitted)} worker event types audited: each maps to an '
          'action or a stated non-action; every action has an emitter')


def test_run_mode_contract():
    for value in ('proof', 'production', '', None):
        assert ws.normalize_run_mode(value) == 'proof'
    for value in ('test', 'smoke', 'rapid', 'cluster-test'):
        assert ws.normalize_run_mode(value) == 'test'
    assert ws.normalize_run_mode('speculative') == 'speculative'
    assert ws.normalize_run_mode('surprise') == 'unknown'
    print('[ok] run-mode contract: only proof can certify')


def _capped(case, t, delta, L):
    return L > ws._l_cap(case, t, delta, ws._degree_d(case, t, delta))


def _row(key, statuses):
    case, t, delta, L = key
    return {'case': case, 't': t, 'delta': delta, 'L': L, 'Q_count': 1,
            'survivors': [{} if st is None else {'lll_status': st}
                          for st in statuses]}


def test_certificate_evidence():
    expected = ws._expected_keys(8, _capped)
    assert len(expected) == 26
    rows = [_row(key, ['EMPTY']) for key in sorted(expected)]
    cert = {r['t']: r for r in ws.certificate_by_t(rows, expected, _capped)}[8]
    assert cert['total'] == cert['done'] == 26
    assert len(cert['records']) == 26
    assert cert['duplicate_rows'] == cert['outside_rows'] == 0
    assert cert['outside_undecided'] == cert['outside_valid'] == 0
    assert all(r['undecided'] == r['valid'] == 0
               for r in cert['records'].values())

    # BUDGET_EXCEEDED, ERROR and a missing status are undecided; FOUND is
    # valid; neither may be silently treated as dead/certified.
    keys = sorted(expected)
    rows[0] = _row(keys[0], ['BUDGET_EXCEEDED', 'ERROR', None, 'FOUND'])
    rows.append(rows[1])                       # duplicate in-universe row
    rows.append(_row(('A', 8, 0, 60), ['BUDGET_EXCEEDED', 'FOUND']))
    cert = {r['t']: r for r in ws.certificate_by_t(rows, expected, _capped)}[8]
    first = cert['records'][f'{keys[0][0]}_8_d{keys[0][2]}_L{keys[0][3]}']
    assert first['undecided'] == 3 and first['valid'] == 1, first
    assert first['budget_exceeded'] == 1, first
    assert cert['duplicate_rows'] == 1 and cert['outside_rows'] == 1
    assert cert['outside_undecided'] == 1 and cert['outside_valid'] == 1
    print('[ok] certificate evidence counts undecided/valid/duplicate/outside')


def test_action_feed_tail_counts_once():
    tmp = tempfile.mkdtemp()
    try:
        ledger = os.path.join(tmp, 'shadow_ledger.jsonl')
        state = os.path.join(tmp, 'actions.json')
        events = [
            {'event': 'task_claim', 'event_id': '1', 'claim_kind': 'steal',
             'case': 'B', 't': 13, 'delta': 1, 'L': 5,
             'ts_wall': '2026-12-21T00:00:00.000Z', 'run_mode': 'proof'},
            {'event': 'subtask_attempt', 'event_id': '2', 'kind': 'spec',
             'status': 'split', 'outcome': 'timeout', 'case': 'B', 't': 13,
             'delta': 1, 'L': 5, 'ts_wall': '2026-12-21T00:00:01.000Z'},
            {'event': 'run_start', 'event_id': 'ignored'},
        ]
        with open(ledger, 'w') as f:
            for ev in events:
                f.write(json.dumps(ev) + '\n')
            f.write('{"event":"task_finish"')  # partial worker write
        feed = ws.ActionFeed(ledger, state)
        snap = feed.snapshot()
        assert snap['counts']['steal'] == 1, snap
        assert snap['counts']['split'] == 1, snap
        assert snap['counts']['complete'] == 0, snap
        assert [e['action'] for e in snap['recent']] == ['steal', 'split']

        with open(ledger, 'a') as f:
            f.write(', "event_id":"3", "case":"B", "t":13, "delta":1, "L":5}\n')
        snap = ws.ActionFeed(ledger, state).snapshot()  # watcher restart
        assert snap['counts']['steal'] == 1, snap  # no recount
        assert snap['counts']['complete'] == 1, snap
        print('[ok] action feed tails, holds partial lines, resumes once')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _s3_error(code, operation):
    if ClientError is Exception:
        return ClientError(code)
    return ClientError({'Error': {'Code': code, 'Message': code}}, operation)


class FakeS3:
    def __init__(self):
        self.objects = {}  # key -> (body bytes, etag)
        self.n = 0

    def head_object(self, Bucket, Key):
        if Key not in self.objects:
            raise _s3_error('NotFound', 'HeadObject')
        return {'ETag': self.objects[Key][1]}

    def get_object(self, Bucket, Key):
        body, etag = self.objects[Key]
        return {'Body': _Body(body), 'ETag': etag}

    def put_object(self, Bucket, Key, Body, ContentType=None,
                   IfNoneMatch=None, IfMatch=None):
        if IfNoneMatch == '*' and Key in self.objects:
            raise _s3_error('PreconditionFailed', 'PutObject')
        if IfMatch is not None and self.objects.get(Key, (None, None))[1] != IfMatch:
            raise _s3_error('PreconditionFailed', 'PutObject')
        self.n += 1
        self.objects[Key] = (Body, f'etag-{self.n}')
        return {}


class _Body:
    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body


def test_queue_claim_vs_steal():
    fake = FakeS3()
    q = S3WorkQueue('s3://bucket/queue', lease_ttl=60, host='new', client=fake)
    assert q.try_claim_info('B_13_d1_L5') == {
        'claimed': True, 'kind': 'claim', 'previous_host': None}
    # A live lease cannot be stolen.
    other = S3WorkQueue('s3://bucket/queue', lease_ttl=60, host='other',
                        client=fake)
    assert other.try_claim_info('B_13_d1_L5')['claimed'] is False
    # Expire it: the next conditional takeover is honestly a steal.
    key = 'queue/claims/B_13_d1_L5.json'
    body = json.loads(fake.objects[key][0])
    body['ts'] = int(time.time()) - 3600
    fake.objects[key] = (json.dumps(body).encode(), 'etag-old')
    info = other.try_claim_info('B_13_d1_L5')
    assert {k: info[k] for k in ('claimed', 'kind', 'previous_host')} == {
        'claimed': True, 'kind': 'steal', 'previous_host': 'new'}, info
    # ...and it says how old the lease it took was (claim logging, docs/JOBS.md "Interrupting a machine").
    assert info['previous_age_sec'] > 60 and info['lease_ttl'] == 60, info
    assert not info['previous_released'] and not info['previous_same_session'], info
    print('[ok] S3 queue distinguishes fresh claim from stale-lease steal')


JS_TEST = r"""
const assert = require('assert');
__DEFS__
function heatFeedMode(data) {
  const mode = String((data && data.run_mode) || 'proof').toLowerCase();
  return mode === 'proof' || mode === 'production' ? 'proof' : 'test';
}
__FUNCS__
assert.deepStrictEqual(ACTION_DEFS.map(x => x[0]), __ACTION_NAMES__);

function certFeed(records, extra) {
  return {tag: 'AWS-E2', data: {run_mode: 'proof', certificate_by_t: [
    Object.assign({t: 12, total: 2, done: 2, records,
                   duplicate_rows: 0, outside_rows: 0}, extra || {})]}};
}
const clean = {
  A_12_d0_L2: {undecided: 0, valid: 0, rows: 1, fingerprint: 'a'},
  B_12_d1_L2: {undecided: 0, valid: 0, rows: 1, fingerprint: 'b'},
};
// Live feeds alone never certify, however clean they look.
let cert = mergeCertificateByT([certFeed(clean)]).get(12);
assert.strictEqual(certificateState(cert), 'open');
assert.strictEqual(certificateState(cert, undefined), 'open');

// The lock comes only from a certified_rows.json entry that passes the
// row-level sanity checks.
const goodRow = {t: 12, cells: 26, cells_with_records: 26, survivors: 3,
                 empty_inline: 2, empty_recheck: 1, undecided: 0, found: 0,
                 cells_sha256: 'ab'.repeat(32)};
let rows = certifiedRowsMap({certified: [goodRow]});
assert.strictEqual(certificateState(cert, rows.get(12)), 'certified');
assert.strictEqual(certificateState(undefined, rows.get(12)), 'certified');
for (const bad of [
  {...goodRow, undecided: 1}, {...goodRow, found: 1},
  {...goodRow, cells_with_records: 25}, {...goodRow, cells_sha256: undefined},
  {...goodRow, cells: 0}, {...goodRow, t: '12'},
]) {
  assert.strictEqual(certifiedRowsMap({certified: [bad]}).size, 0, JSON.stringify(bad));
}
assert.strictEqual(certifiedRowsMap(null).size, 0);
assert.strictEqual(certifiedRowsMap({not_certified: [goodRow]}).size, 0);

// Identical baseline records from another proof feed dedupe, not duplicate.
cert = mergeCertificateByT([certFeed(clean), certFeed(clean)]).get(12);
assert.strictEqual(cert.record_count, 2);

// Enumeration complete with undecided survivors shows the undecided count.
const undecided = JSON.parse(JSON.stringify(clean));
undecided.A_12_d0_L2.undecided = 22;
cert = mergeCertificateByT([certFeed(undecided)]).get(12);
assert.strictEqual(certificateState(cert), 'undecided');
assert.strictEqual(cert.undecided, 22);

const conflict = JSON.parse(JSON.stringify(clean));
conflict.A_12_d0_L2.fingerprint = 'different';
cert = mergeCertificateByT([certFeed(clean), certFeed(conflict)]).get(12);
assert.strictEqual(cert.conflicts, 1);

// A test/speculative feed never contributes proof evidence.
const testFeed = certFeed(clean);
testFeed.data.run_mode = 'test';
assert.strictEqual(mergeCertificateByT([testFeed]).size, 0);

// Committed-evidence fallback: old live feeds without certificate_by_t
// still render a complete undecided row (spots + green-box count).
const undDoc = {not_certified: [
  {t: 12, cells: 26, cells_with_records: 26, undecided: 22, found: 0,
   conflicting_cells: [],
   undecided_cells: [{case: 'B', delta: 1, L: 5, undecided: 3}]},
  {t: 13, cells: 28, cells_with_records: 10, undecided: 1099, found: 0,
   conflicting_cells: [], undecided_cells: []},
]};
const undRows = undecidedRowsMap(undDoc);
assert.strictEqual(undRows.get(12).undecided, 22);
// Incomplete rows keep their undecided evidence (spots + count)...
assert.strictEqual(undRows.get(13).undecided, 1099);
// ...but do not become a complete 'undecided' row state.
assert.strictEqual(certificateState(null, null, undRows.get(13)), 'unknown');
assert.strictEqual(certificateState(null, null, undRows.get(12)), 'undecided');
assert.strictEqual(certificateState(null, {t: 12}, undRows.get(12)), 'certified');

const counts = mergeActionCounts([
  {data: {action_feed: {counts: {claim: 2, steal: 1}}}},
  {data: {action_feed: {counts: {claim: 3, fault: 4}}}},
  {data: {}},
]);
assert.strictEqual(counts.claim, 5);
assert.strictEqual(counts.steal, 1);
assert.strictEqual(counts.fault, 4);
assert.strictEqual(counts.complete, 0);
console.log('[ok] dashboard certificate/action merge contract');
"""


def test_dashboard_contract():
    html = open(os.path.join(REPO, 'docs', 'dashboard.html')).read()
    shipped = html + open(os.path.join(REPO, 'docs', 'dashboard', 'eta.js')).read()  # the ETA tab moved to eta.js
    shipped += open(os.path.join(REPO, 'docs', 'dashboard', 'heartbeat.js')).read()  # so did beat timing
    shipped += open(os.path.join(REPO, 'docs', 'dashboard', 'certactions.js')).read()  # so did the certificate/action merges
    shipped += open(os.path.join(REPO, 'docs', 'dashboard', 'playback.js')).read()  # so did heat action playback
    shipped += open(os.path.join(REPO, 'docs', 'dashboard', 'heatmap.js')).read()  # so did the heat grid renderer
    shipped += open(os.path.join(REPO, 'docs', 'dashboard', 'heatprefix.js')).read()  # so did the heat prefix helpers
    # Labels/layout invariants from the approved mockup.
    assert 'CERTIFIED <span class="emoji-fixed">🔒</span>' in html
    assert '<span class="undbox"></span>${fmtCount(undecidedCount)}' in shipped
    # Partial live ledger must not understate the committed count:
    # per-cell max of live vs committed undecided evidence.
    assert 'committedCells.get(k) || 0' in shipped
    # Heartbeat: ping ring plus age counter, beats only on a fresh
    # publish timestamp, and no poll label.
    assert 'id="heartbeat" class="ping-ring"' in html
    assert 'id="heartbeat-age" class="heartbeat-age"' in html
    assert 'font-variant-numeric:tabular-nums' in html
    assert 'setInterval(tickHeartbeatAge, 100)' in shipped
    assert 'LIVE · poll' not in html and '>poll<' not in html
    assert 'newest <= lastBeatTs' in shipped
    assert 'pingRing' in html
    # Mouseovers: terse titles everywhere, no box-size changes.
    for tip in ('Enumerated; not yet certified',
                'Survivor neither EMPTY nor FOUND; blocks certification',
                'Certified caps: excluded cells need no enumeration',
                'Live nodes/sec, seven V32 fleet (OCI flex + AWS + GCP)',
                'Survivors / proven EMPTY; valid = FOUND',
                'flat at 0 = offline',
                'Assume a new cut halves remaining nodes',
                'Stale lease taken over',
                'peak-cost band',
                'Last publish'):
        assert tip in html, tip
    assert 'Normal — no unusual action' in shipped  # actionTip moved to heatprefix.js
    assert 'Calibrated nodes ÷ live speed/burn' in shipped  # the ETA verdict title, now in eta.js
    # Cell tooltip: exact per-quadrant undecided, live vs committed max.
    assert 'quadUndecided' in shipped
    assert '⏱️ ${budget}' in shipped
    assert 'Math.max(live?.undecided || 0, committed?.undecided || 0)' in shipped
    # Any-row undecided spots/count; ⏱️ hardspot distinction.
    assert "cls = und.budget >= und.und ? 'hardspot' : 'undspot'" in shipped
    assert '.hquad.hardspot{background:#134e4a' in html
    assert 'rgba(251,191,36,.55)' in html
    assert '⏱️' in html
    assert 'const undecided = undecidedCount > 0' in shipped
    assert 'cap from L=${ex}' in shipped
    assert 'subtasks' in html and 'pending' in html
    # Row/green-box/% titles carry the breakdown and done/total.
    assert 'undBreakdown' in shipped
    assert "${undecidedCount.toLocaleString('en-US')} undecided: ${undBreakdown}" in shipped
    assert '${covRow.done}/${covRow.total} tasks' in shipped
    assert '❔' not in html and '❓' not in html
    assert '.hquad.undspot{background:#0f766e' in html
    assert 'heatActionPop' in html and "span.classList.add('fade')" in shipped
    assert '.heat-row.certified::before' in html
    assert '.heat-row.test-row::before' in html
    assert '.heat-row.idle .hcell{opacity:.68' in html
    assert '.action-slot{width:17px;min-width:17px;max-width:17px' in html
    # Test rows reuse the production .hcell height; no shrunken override.
    assert '.test-row .hcell' not in html
    # Test quadrants behave exactly like production (Drew, 2026-12-22):
    # pending dark, then the working node's own color, green only after
    # the simulated work completes. No pale test-done color anywhere.
    assert '#dbeafe' not in html and 'testdone' not in html
    # One renderer draws proof and test cells; only the view differs, so a
    # test row cannot drift from a normal one. Its undecided spots are the
    # run's own (analysis/test_test_runs.py renders both and compares).
    assert 'cellHtml(mode, t, L, rowState, marks.peakBand)' in shipped  # a program run's box only drops the peak band
    assert 'const und = view.undecided(t, L, quads[qi]);' in shipped
    assert 'heatTestDoneCells' not in html
    assert "cls = (L + qi) % 3 === 0 ? 'cert2' : 'cert';" in shipped
    # Test-active takes the working node's color from the feed it
    # arrived on, never a guessed cluster.
    assert 'HEAT_CLUSTER[a.svcTag] ? a.svcTag : feed.tag' in shipped
    for cls in ('active-gcp', 'active-aws1', 'active-aws2', 'active-aws3'):
        assert f'.hquad.{cls}' in html, cls
    # Test row label: t= aligned left, TEST aligned right in the label
    # column, slots stay fixed-width (Drew, 2026-12-22).
    assert ('<span class="test-label"><span>t=${t}</span>'
            '<span class="test-tag">${run.name}${differ ? \'!\' : \'\'}</span></span>') in shipped
    assert '.rowlabel .test-label{display:flex;justify-content:space-between' in html
    # Exclusions stay in on the test row, taken from the run's own cell list
    # (behaviour checked in analysis/test_test_runs.py).
    assert 'testCellState(run.rows.get(t), L, q)' in shipped
    assert "excl===4?'<span class=\"x\">✕</span>':''" in shipped
    # Test row keeps the right-side % marker: the run's done / total tasks (and running cells),
    # like a normal row.
    assert 'rowPct(testRow.done, testRow.total, prog)' in shipped
    # Always the same green as a full row (Drew, 2026-12-22).
    # (A program run counts its cells instead: "2/3".)
    assert '<span class="pct full">${marks.countsSteps ? `${testRow.done}/${testRow.total}` : `${testPct}%`}</span>' in shipped
    # Compact key/counter sits below the chart caption.
    assert html.index('peak-caption') < html.index('id="heatEventKey"')
    # Existing details remain.
    for token in ('Excluded by branch caps', '▲ L = 4–7',
                  'Each cell = 4 quadrants', 't = half-degree'):
        assert token in html, token

    if not shutil.which('node'):
        print('[skip] node unavailable; dashboard JS contract skipped')
        return
    defs = re.search(r'const ACTION_DEFS = \[.*?\n\];', html, re.S)
    assert defs, 'ACTION_DEFS not found'
    funcs = []
    for name in ('mergeCertificateByT', 'certificateState',
                 'certifiedRowsMap', 'undecidedRowsMap', 'mergeActionCounts'):
        m = re.search(r'function %s\(.*?^\}\n' % name, shipped, re.S | re.M)
        assert m, f'{name} not found in the shipped page'
        funcs.append(m.group(0))
    script = (JS_TEST.replace('__DEFS__', defs.group(0))
              .replace('__FUNCS__', '\n'.join(funcs))
              .replace('__ACTION_NAMES__', json.dumps(list(ws.ACTION_NAMES))))
    r = subprocess.run(['node', '-e', script], capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    assert r.returncode == 0, r.stderr
    print('[ok] dashboard labels, fixed emoji slots, key placement')


def test_queued_dashboard_decisions():
    """Drew-approved 2026-12-21 decisions 1,2,3,4,7,10,11,12,13.

    Skipped 5/6/8/9 must stay unbuilt: no OPEN tag, no proof strip,
    no burn-down."""
    html = open(os.path.join(REPO, 'docs', 'dashboard.html')).read()
    shipped = html + open(os.path.join(REPO, 'docs', 'dashboard', 'format.js')).read()  # formatters moved out
    shipped += open(os.path.join(REPO, 'docs', 'dashboard', 'found.js')).read()  # so did the found banner
    shipped += open(os.path.join(REPO, 'docs', 'dashboard', 'feeds.js')).read()  # so did the feed merges
    shipped += open(os.path.join(REPO, 'docs', 'dashboard', 'heatmap.js')).read()  # so did the heat grid renderer
    shipped += open(os.path.join(REPO, 'docs', 'dashboard', 'renderall.js')).read()  # so did the conductor
    # 4: coverage-by-t deleted entirely.
    assert 'covList' not in html and 'Coverage by Half-Degree' not in html
    # 1: shared-ledger totals take max, never sum across feeds.
    assert "sharedMax('completed_tasks')" in shipped
    assert 'completed_tasks: Math.max(0,' in shipped
    assert 'valid.reduce((s, x) => s + (x.data.completed_tasks' not in html
    # 2: provider cards removed entirely (stale-throughput claim went with them).
    assert 'svc-card' not in html and 'svcGrid' not in html
    # 3: event counts carry the counting window.
    assert 'since watcher start' in shipped and 'since_ts' in shipped
    # 7+12: frontier default, deep link, copy ID.
    assert 'Frontier default' in shipped
    assert "searchParams.set('t', t)" in shipped
    assert 'copy-cell' in shipped and 'data-copy' in shipped
    # 11: cap bar went with the provider cards; no cap invented in the page.
    assert 'CapBar' not in html
    # Expected-witness marker A+D: gold quadrant, row star, legend.
    assert '.hquad.expected{background:#3b2f0b' in html
    assert '★ witness A17δ1' in html
    assert 'Expected witness A17 δ1 L=1 · degree 38' in html  # full detail in tooltip
    assert 'expected β here' in shipped and 'exp-star' in shipped
    assert "cls = expectedFound ? 'cert' : 'expected'" in shipped
    # Number space: undecided counts abbreviate past 999 (<=4 chars, exact
    # in tooltip), so the done column shrinks and the grid gains the width.
    assert 'repeat(14,minmax(0,1fr)) 46px' in html
    # Mobile: CERTIFIED word hidden (lock + stronger rail stay), label/done
    # columns shrink so heat cells grow; desktop keeps the word.
    assert '.rowlabel .cert-word{display:none}' in html
    assert '.heat-row.certified::before{width:5px' in html
    assert 'grid-template-columns:46px repeat(14,minmax(0,1fr)) 40px' in html
    assert '.rowlabel{white-space:nowrap}' in html  # t=17 star stays inline
    assert '.heat-legend{gap:3px 8px;font-size:10px' in html  # mobile legend
    assert '.heat-legend{display:flex;flex-wrap:wrap;gap:5px 12px' in html  # tight legend all sizes
    for short in ('>E1</span>', '>E2</span>', '>W2</span>', '>excluded</span>'):
        assert short in html, short
    assert 'function fmtCount(n)' in shipped
    assert '${fmtCount(undecidedCount)}' in shipped
    assert 'fmtShort(totSurv)' in shipped and 'fmtShort(totDead)' in shipped
    # Skipped decisions stay out.
    assert '>OPEN<' not in html and 'proof-status strip' not in html
    assert 'burn-down' not in html and 'burndown' not in html
    # Watcher/run.sh contract for 3 and 13.
    run_sh = open(os.path.join(REPO, 'cluster', 'node', 'run.sh')).read()
    assert 'PISOT_SHADOW_LEDGER_PATH:-$DATA/shadow_ledger.jsonl' in run_sh
    watch = open(os.path.join(PIPE, 'watch_status.py')).read()
    assert "'valid_cells'" in watch and 'PISOT_SERVICE_BUDGET_USD' in watch
    if not shutil.which('node'):
        print('[skip] node unavailable; found-state JS checks skipped')
        return
    funcs = []
    m = re.search(r'const EXPECTED_WITNESS = \{.*?\};', shipped, re.S)
    assert m; funcs.append(m.group(0))
    for name in ('isExpectedWitness', 'foundState', 'fmtCount'):
        m = re.search(r'function %s\(.*?^\}\n' % name, shipped, re.S | re.M)
        assert m, name; funcs.append(m.group(0))
    script = '\n'.join(funcs) + """
const assert = require('assert');
const exp = {case:'A', t:17, delta:1, L:1, degree:38, beta:3.001386942833};
assert.strictEqual(foundState([{valid_cells:[exp]}], 1), 'expected');
assert.strictEqual(foundState([{valid_cells:[exp]}], 0), 'none');
// Degree < 38, second degree-38 elsewhere, wrong beta, or no identity
// evidence are all the alarm, never calm.
assert.strictEqual(foundState([{valid_cells:[{case:'B',t:13,delta:1,L:3,degree:29}]}], 1), 'unexpected');
assert.strictEqual(foundState([{valid_cells:[exp,{case:'B',t:17,delta:1,L:2,degree:38}]}], 2), 'unexpected');
assert.strictEqual(foundState([{valid_cells:[{...exp, beta:3.5}]}], 1), 'unexpected');
assert.strictEqual(foundState([{}], 1), 'unexpected');
assert.strictEqual(fmtCount(22), '22');
assert.strictEqual(fmtCount(999), '999');
assert.strictEqual(fmtCount(1000), '1K');
assert.strictEqual(fmtCount(1099), '1.1K');
assert.strictEqual(fmtCount(100000), '100K');
assert.strictEqual(fmtCount(612408), '612K');
assert.strictEqual(fmtCount(999999), '1M');
assert.strictEqual(fmtCount(1000000), '1M');
assert.strictEqual(fmtCount(4208119), '4.2M');
console.log('[ok] queued decisions: totals/stale/events/frontier/cap/found/numspace');
"""
    r = subprocess.run(['node', '-e', script], capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    assert r.returncode == 0, r.stderr


_RUNNERS = {'survivors': 'check_run.py', 'certs': 'certcheck_run.py', 'recheck': 'recheck_run.py'}


def _runner_actions(src):
    """The dashboard actions a checker run can emit, read from its own emit sites."""
    events = set(re.findall(r"(?:_emit|shadow\.emit)\(\s*'([a-z_]+)'", src))
    actions = set()
    for event in events:
        if event not in ws.SHADOW_EVENTS:
            # survivor_check, cert_group, run_start, run_end ...: progress or lifecycle, never an action.
            assert ws.normalize_shadow_action({'event': event, 'status': 'EMPTY'}) is None, event
            continue
        candidates = set(ws.SHADOW_EVENTS[event][0])
        if event == 'task_claim':
            # A checker run has no shared queue, so no lease to steal: it writes claim_kind='claim' itself.
            assert "claim_kind='steal'" not in src and 'try_claim_info' not in src
            candidates = {'claim'}
        actions |= candidates
    return actions


def test_event_key_lists_only_what_each_kind_of_run_can_emit():
    """The counts under a test run's box name only actions the run can emit, so a zero means "none
    happened" and never "none can". RUN_ACTIONS in docs/dashboard.html is read against the emit sites
    of each checker run."""
    html = open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8').read()
    with open(os.path.join(REPO, 'docs', 'dashboard', 'certactions.js'), encoding='utf-8') as f:
        html += f.read()  # RUN_ACTIONS moved out; the page loads both
    block = re.search(r'const RUN_ACTIONS = \{(.*?)\};', html, re.S).group(1)
    table = {k: set(re.findall(r"'([a-z]+)'", v)) for k, v in re.findall(r'(\w+): \[(.*?)\]', block)}
    assert set(table) == set(_RUNNERS), table
    for work, name in _RUNNERS.items():
        src = open(os.path.join(PIPE, name)).read()
        assert table[work] == _runner_actions(src), (work, table[work], _runner_actions(src))
        assert table[work] <= set(ws.ACTION_NAMES), work
    print('[ok] a checker run\'s event key is exactly the actions its runner emits: '
          + '; '.join(f'{w} {sorted(a)}' for w, a in sorted(table.items())))


def test_pieces_active_tasks_and_action_counts():
    doc = {
        'ts': int(time.time()),
        'node': 'aws-west2',
        'cells': {
            'A_12_d1_L4': {'total': 450, 'open': 12, 'leased': 32, 'expired': 0, 'done': 406,
                           'nodes': 123456, 'Q': 42, 'surv': 7},
            'bad_key': {'total': 10, 'done': 1},
        },
        'counters': {
            'pieces_claimed': 500, 'pieces_stolen': 3, 'pieces_committed_split': 40,
            'leases_released': 2, 'cells_assembled': 1, 'pieces_refused': 1,
            'seals_failed': 2, 'pieces_timeouts': 4, 'pieces_qcache': 1,
            'pieces_waiting': 5, 'pieces_faults': 1,
        },
    }
    tasks, tot_nodes, tot_surv = ws._pieces_active_tasks(doc, 'fw-test')
    assert len(tasks) == 1, tasks
    t = tasks[0]
    assert (t['label'], t['case'], t['t'], t['delta'], t['L']) == ('A12 d1 L4', 'A', 12, 1, 4)
    assert (t['done'], t['total'], t['nodes'], t['Q'], t['surv']) == (406, 450, 123456, 42, 7)
    assert t['test_run'] == 'fw-test' and t['state'] == 'running'
    assert (tot_nodes, tot_surv) == (123456, 7)

    old_test_dir = ws.TEST_DIR
    ws.TEST_DIR = '/tmp/fake-test-dir'
    try:
        merged = ws._merge_pieces_actions({'counts': {'claim': 10, 'steal': 9}, 'recent': []}, doc)
    finally:
        ws.TEST_DIR = old_test_dir
    assert merged['counts'] == {
        'claim': 500, 'steal': 9, 'split': 40, 'release': 2, 'complete': 1,
        'fault': 4, 'timeout': 4, 'qcache': 1, 'waiting': 5,
    }, merged['counts']
    print('[ok] pieces.json feeds active_tasks and action_feed icons')


if __name__ == '__main__':
    test_shadow_action_mapping_covers_emitted_states()
    test_emit_sites_contract()
    test_run_mode_contract()
    test_certificate_evidence()
    test_action_feed_tail_counts_once()
    test_queue_claim_vs_steal()
    test_dashboard_contract()
    test_queued_dashboard_decisions()
    test_event_key_lists_only_what_each_kind_of_run_can_emit()
    test_pieces_active_tasks_and_action_counts()
    print('all dashboard action/certificate checks passed')
