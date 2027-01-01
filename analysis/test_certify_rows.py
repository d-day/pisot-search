"""Checks for cluster/certify_rows.py and recheck evidence in watch_status.

Run: python3 analysis/test_certify_rows.py

This file is not in recurring CI (ANALYSIS_PULLED in the Makefile). CI checks only the
ledger hash-pin (checks/certify_pin.py, issue #823): the ledger blobs are immutable in the
git tree, so re-verifying identical bytes proves nothing new. To re-verify in full by hand
(about 70-110 s), run `python3 analysis/test_certify_rows.py --full`, then refresh the pin
with `python3 checks/certify_pin.py --write` in the same pull request.
"""
import hashlib
import json
import os
import random
import shutil
import sys
import tempfile
from unittest import mock

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, 'muse-resume', 'pipeline'))
sys.path.insert(0, os.path.join(REPO, 'cluster'))

import certify_rows as cr  # noqa: E402
import row_origin  # noqa: E402
import watch_status as ws  # noqa: E402

T = 9  # a small row: 26 cells


def _row(key, survivors, q_count=None):
    case, t, delta, L = key
    return {'case': case, 't': t, 'delta': delta, 'L': L,
            'Q_count': len(survivors) if q_count is None else q_count,
            'survivors': [{'Q': list(q), 'lll_status': st} for q, st in survivors]}


def _recert(key, q, status):
    return {'key': cr.surv_key(*key, q), 'case': key[0], 't': key[1],
            'delta': key[2], 'L': key[3], 'Q': list(q), 'status': status}


def _state(ledger, recert=()):
    rows, bad = cr.certify(ledger, cr.load_recert(list(recert)), t_range=[T])
    return (rows or bad)[0], bool(rows)


# A frozen copy of cluster/certify_rows.certify as it was at be6d538, before the speedup of
# 2026-12-27. test_same_answers_as_the_reference runs both on random ledgers and demands the
# same output, so the faster code cannot change which rows are certified.
def _reference_certify(ledger_rows, recert, t_range=cr.T_RANGE):
    by_key = {}
    for r in ledger_rows:
        by_key.setdefault((r['case'], r['t'], r['delta'], r['L']), []).append(r)
    rows, not_certified = [], []
    for t in t_range:
        expected = ws._expected_keys(t, cr.capped)
        missing = sorted(k for k in expected if k not in by_key)
        conflicts, undecided, found = [], 0, 0
        undecided_cells = {}
        empty_inline = empty_recert = 0
        digest = hashlib.sha256()
        for key in sorted(k for k in by_key if k[1] == t):
            recs = by_key[key]
            status = {}  # Q tuple -> set of inline statuses across duplicates
            shapes = set()
            for r in recs:
                qs = []
                for s in r.get('survivors') or []:
                    q = tuple(int(c) for c in s['Q'])
                    status.setdefault(q, set()).add(s.get('lll_status') or 'MISSING')
                    qs.append(q)
                shapes.add((r.get('Q_count'), tuple(sorted(qs))))
            if key in expected and len(shapes) > 1:
                conflicts.append('%s_%d_d%d_L%d' % key)
            for q, sts in sorted(status.items()):
                rc = recert.get(cr.surv_key(*key, q))
                if 'FOUND' in sts or rc == 'FOUND':
                    found += 1
                    continue
                if key not in expected:
                    continue  # outside the universe: only FOUND matters
                if 'EMPTY' in sts:
                    empty_inline += 1
                elif rc == 'EMPTY':
                    empty_recert += 1
                else:
                    undecided += 1
                    cell = undecided_cells.setdefault(key, [0, 0])
                    cell[0] += 1
                    if 'BUDGET_EXCEEDED' in sts:
                        cell[1] += 1
            if key in expected:
                q_count = recs[0].get('Q_count')
                digest.update(json.dumps([list(key), q_count, [list(q) for q in sorted(status)]],
                                         separators=(',', ':')).encode())
        entry = {'t': t, 'degrees': f'{2 * t + 2}-{2 * t + 4}', 'cells': len(expected),
                 'cells_with_records': len(expected) - len(missing),
                 'survivors': empty_inline + empty_recert + undecided,
                 'empty_inline': empty_inline, 'empty_recheck': empty_recert,
                 'undecided': undecided, 'found': found,
                 'undecided_cells': [
                     {'case': case, 'delta': delta, 'L': L, 'undecided': n,
                      'budget_exceeded': b}
                     for (case, _t, delta, L), (n, b)
                     in sorted(undecided_cells.items())],
                 'conflicting_cells': conflicts}
        if expected and not missing and not conflicts and not undecided and not found:
            entry['cells_sha256'] = digest.hexdigest()
            rows.append(entry)
        else:
            reasons = []
            if missing:
                reasons.append(f'{len(missing)} cells without a ledger record')
            if conflicts:
                reasons.append(f'{len(conflicts)} cells with conflicting records')
            if undecided:
                reasons.append(f'{undecided} survivors undecided')
            if found:
                reasons.append(f'{found} survivors FOUND (valid Pisot: check by hand)')
            entry['reason'] = '; '.join(reasons) or 'empty universe'
            not_certified.append(entry)
    return rows, not_certified


def _random_case(rng):
    """A ledger and recheck evidence that exercise every branch of certify.

    Each case switches the ways a ledger can be wrong on or off, so some cases certify and
    others hit each blocking reason on its own."""
    miss, bad, found, clash, heal_all = (rng.random() < 0.4, rng.random() < 0.5, rng.random() < 0.25,
                                         rng.random() < 0.3, rng.random() < 0.5)
    ledger, recert_rows = [], []
    for t in (9, 10):
        keys = sorted(ws._expected_keys(t, cr.capped))
        if miss:
            keys = rng.sample(keys, len(keys) - rng.randint(1, 3))
        keys += [('B', t, 1, 99), ('Z', t, 1, 5)]                          # outside the universe
        for k in keys:
            qs = [(rng.randint(-2, 3), rng.randint(0, 3)) for _ in range(rng.randint(0, 4))]
            if rng.random() < 0.05 and qs:
                qs.append(qs[0])                                           # the same Q twice
            st = []
            for _q in qs:
                x = rng.random()
                st.append('FOUND' if found and x < 0.05 else
                          rng.choice(['BUDGET_EXCEEDED', 'ERROR', None]) if bad and x < 0.3 else 'EMPTY')
            q_count = len(qs)
            for q, status in zip(qs, st):
                if status != 'EMPTY' and (heal_all or rng.random() < 0.6):  # settled by a recheck
                    ans = 'EMPTY' if heal_all else rng.choice(['EMPTY', 'EMPTY', 'FOUND'] if found else ['EMPTY'])
                    recert_rows.append(_recert(k, q, ans))
                elif rng.random() < 0.05:
                    recert_rows.append(_recert(k, q, 'BUDGET_EXCEEDED'))   # ignored by load_recert
            for copy in range(rng.choice([1, 1, 1, 2, 3])):
                row_qs, row_st, row_n = qs, st, q_count
                if clash and copy and rng.random() < 0.5:                   # a duplicate that disagrees
                    row_qs, row_st, row_n = qs[:-1], st[:-1], q_count + rng.choice([0, 1])
                ledger.append(_row(k, list(zip(row_qs, row_st)), q_count=row_n))
    recert = cr.load_recert(recert_rows)
    # Keys that never match a survivor, as the old exact-string lookup never matched them.
    recert['B|9|1|5|1,02'] = 'FOUND'      # not how an int is written
    recert['B|9|1|5|x'] = 'FOUND'         # not numbers
    recert['B|9|1|5|'] = 'FOUND'          # an empty Q
    recert['no-bars'] = 'FOUND'
    rng.shuffle(ledger)
    return ledger, recert


def test_same_answers_as_the_reference():
    rng = random.Random(20261227)
    seen = set()
    odd = {'B|9|1|5|1,02', 'B|9|1|5|x', 'B|9|1|5|', 'no-bars'}
    why = '3 recheck answers for survivors the ledger does not list (settle by hand)'
    for n in range(300):
        ledger, recert = _random_case(rng)
        for t_range in ([9], [10], [9, 10]):
            want = _reference_certify(ledger, recert, t_range=t_range)
            # The four keys that match no survivor: ignored by the reference, but since then a recheck
            # answer without its survivor blocks the row: t=9 moves to the blocked list, loses its digest
            # and gains the reason. Nothing else may differ.
            got = cr.certify(ledger, {k: v for k, v in recert.items() if k not in odd}, t_range=t_range)
            assert got == want, (n, t_range)
            blocked = [dict({k: v for k, v in e.items() if k != 'cells_sha256'}, unmatched_recheck_cells=['B_9_d1_L5'],
                            reason='; '.join(filter(None, (e.get('reason'), why)))) for e in sum(want, []) if e['t'] == 9]
            strict = [e for e in want[0] if e['t'] != 9], blocked + [e for e in want[1] if e['t'] != 9]
            assert cr.certify(ledger, recert, t_range=t_range) == strict, (n, t_range)
            for e in got[0]:
                seen.add('certified')
                seen.add('certified with recheck') if e['empty_recheck'] else None
            for e in got[1]:
                seen.update(w for w, hit in (
                    ('missing cells', 'without a ledger record' in e['reason']),
                    ('conflicts', e['conflicting_cells']), ('FOUND', e['found']),
                    ('undecided', e['undecided'])) if hit)
    # The random cases must reach every outcome, or the comparison proves little.
    need = {'certified', 'certified with recheck', 'missing cells', 'conflicts', 'FOUND', 'undecided'}
    assert need <= seen, need - seen
    print('[ok] certify gives the same answers as the frozen reference on 900 random ledgers')


def test_rules():
    keys = sorted(ws._expected_keys(T, cr.capped))
    assert len(keys) == 26
    clean = [_row(k, [((1, 2, 3), 'EMPTY')]) for k in keys]
    entry, ok = _state(clean)
    assert ok and entry['survivors'] == entry['empty_inline'] == 26, entry
    assert len(entry['cells_sha256']) == 64

    # 1. A missing cell blocks.
    entry, ok = _state(clean[1:])
    assert not ok and 'without a ledger record' in entry['reason']

    # 3. An undecided survivor blocks until recheck evidence says EMPTY.
    und = list(clean)
    und[0] = _row(keys[0], [((1, 2, 3), 'BUDGET_EXCEEDED'), ((4, 5), None)])
    entry, ok = _state(und)
    assert not ok and entry['undecided'] == 2, entry
    assert entry['undecided_cells'] == [
        {'case': keys[0][0], 'delta': keys[0][2], 'L': keys[0][3],
         'undecided': 2, 'budget_exceeded': 1}], entry['undecided_cells']
    entry, ok = _state(und, [_recert(keys[0], (1, 2, 3), 'EMPTY')])
    assert not ok and entry['undecided'] == 1 and entry['empty_recheck'] == 1
    entry, ok = _state(und, [_recert(keys[0], (1, 2, 3), 'EMPTY'),
                             _recert(keys[0], (4, 5), 'BUDGET_EXCEEDED'),
                             _recert(keys[0], (4, 5), 'EMPTY')])
    assert ok and entry['empty_recheck'] == 2, entry
    # Evidence for a different cell or a different Q does not count.
    entry, ok = _state(und, [_recert(keys[1], (1, 2, 3), 'EMPTY'),
                             _recert(keys[0], (1, 2, 4), 'EMPTY')])
    assert not ok and entry['undecided'] == 2

    # 2. Duplicate records must agree; identical duplicates are fine.
    entry, ok = _state(clean + [clean[0]])
    assert ok
    entry, ok = _state(clean + [_row(keys[0], [((1, 2, 3), 'EMPTY')], q_count=9)])
    assert not ok and entry['conflicting_cells'], entry
    # A duplicate that is EMPTY settles the same Q left undecided in another.
    entry, ok = _state(clean + [_row(keys[0], [((1, 2, 3), 'BUDGET_EXCEEDED')])])
    assert ok

    # 4. FOUND blocks, in or outside the universe.
    entry, ok = _state(clean, [_recert(keys[0], (1, 2, 3), 'FOUND')])
    assert not ok and entry['found'] == 1
    outside = ('A', T, 0, 60)
    assert outside not in keys
    entry, ok = _state(clean + [_row(outside, [((7,), 'FOUND')])])
    assert not ok and entry['found'] == 1
    # Undecided survivors outside the universe do not block.
    entry, ok = _state(clean + [_row(outside, [((7,), 'BUDGET_EXCEEDED')])])
    assert ok

    # Recheck records whose key disagrees with their Q are rejected.
    rec = _recert(keys[0], (1, 2, 3), 'EMPTY')
    rec['Q'] = [9, 9]
    try:
        cr.load_recert([rec])
    except SystemExit:
        pass
    else:
        raise AssertionError('mismatched recheck key accepted')
    print('[ok] row certification rules')


def test_version_stamps():
    """Issue #942 part 2: from t = 14, a row certifies only if every record carries the same
    origin search switches (row_origin.SEARCH_SWITCHES). Rows t <= 13 are not checked for them."""
    keys = sorted(ws._expected_keys(14, cr.capped))
    assert len(keys) > 1
    entry, ok = state14([stamped(k) for k in keys])
    assert ok and entry['enum_q_version'] == 7 and entry['caps_version'] == 'abc123def456', entry
    assert entry['qcache_reuse'] is True and entry['enum_env'] == '4f53cda18c2b', entry
    name = '%s_%d_d%d_L%d' % keys[0]
    # One cell searched under another ENUM_Q_VERSION, or other caps: refused, cells named.
    for odd in (stamped(keys[0], v=6), stamped(keys[0], caps='000000000000'),
                stamped(keys[0], reuse=False), stamped(keys[0], env='0123456789ab')):
        entry, ok = state14([odd] + [stamped(k) for k in keys[1:]])
        assert not ok and 'cells disagree on an origin search switch (enum_q_version, caps_version, ' \
            'qcache_reuse, enum_env)' in entry['reason'], entry
        assert name in entry['reason'] and len(entry['version_groups']) == 2, entry
        assert 'enum_q_version' not in entry and 'cells_sha256' not in entry
    # A duplicate record with other stamps counts too.
    entry, ok = state14([stamped(k) for k in keys] + [stamped(keys[0], v=6)])
    assert not ok and entry['version_groups'], entry
    # A missing (or malformed) stamp: refused, cell named.
    for bare in (_row(keys[0], [((1, 2, 3), 'EMPTY')]), stamped(keys[0], caps=''),
                 stamped(keys[0], v='7'), stamped(keys[0], reuse=None), stamped(keys[0], reuse='on'),
                 stamped(keys[0], env=None), stamped(keys[0], env=''), stamped(keys[0], env='ABCDEF012345')):
        entry, ok = state14([bare] + [stamped(k) for k in keys[1:]])
        assert not ok and entry['unstamped_cells'] == [name], entry
        assert ('cells without every origin search switch (enum_q_version, caps_version, qcache_reuse, enum_env): '
                + name) in entry['reason'], entry
    # Records outside the universe are not checked.
    outside = ('A', 14, 0, 60)
    assert outside not in keys
    entry, ok = state14([stamped(k) for k in keys] + [_row(outside, [((7,), 'EMPTY')])])
    assert ok, entry
    # t <= 13: unstamped and mixed rows certify exactly as before, with no new keys.
    t9 = sorted(ws._expected_keys(T, cr.capped))
    plain = [_row(k, [((1, 2, 3), 'EMPTY')]) for k in t9]
    mixed = [stamped(t9[0], v=6)] + plain[1:]
    assert cr.certify(plain, {}, t_range=[T]) == cr.certify(mixed, {}, t_range=[T])
    entry, ok = _state(mixed)
    assert ok and 'enum_q_version' not in entry and 'unstamped_cells' not in entry, entry
    print('[ok] rows from t = 14 need one value of every search switch')


def stamped(key, v=7, caps='abc123def456', reuse=True, env='4f53cda18c2b'):
    """A t=14 record whose origin carries every switch; reuse=None leaves qcache_reuse out and
    env=None leaves enum_env out."""
    r = _row(key, [((1, 2, 3), 'EMPTY')])
    r['origin'] = {'v': 1, 'mode': 'proof', 'enum_q_version': v, 'caps_version': caps, 'qcache_reuse': reuse,
                   'enum_env': env}
    for name, value in (('qcache_reuse', reuse), ('enum_env', env)):
        if value is None:
            del r['origin'][name]
    return r


def state14(ledger):
    rows, bad = cr.certify(ledger, {}, t_range=[14])
    return (rows or bad)[0], bool(rows)


def test_cache_reuse_is_one_of_the_switches():
    """Issue #942: PR #938 writes qcache_reuse: false only when reuse is off; the certifier must
    not let a row mix reuse-on and reuse-off cells, nor accept a cell that does not say."""
    keys = sorted(ws._expected_keys(14, cr.capped))
    name = '%s_%d_d%d_L%d' % keys[0]
    # No qcache_reuse at all: unstamped (an old worker, which meant "on" by leaving it out).
    entry, ok = state14([stamped(keys[0], reuse=None)] + [stamped(k) for k in keys[1:]])
    assert not ok and entry['unstamped_cells'] == [name], entry
    # Two cells that differ only in qcache_reuse: two groups, each naming its cells, and no certificate.
    entry, ok = state14([stamped(keys[0], reuse=False)] + [stamped(k) for k in keys[1:]])
    assert not ok and 'cells_sha256' not in entry and 'qcache_reuse' not in entry, entry
    groups = entry['version_groups']
    assert [(g['enum_q_version'], g['caps_version'], g['qcache_reuse']) for g in groups] == [
        (7, 'abc123def456', False), (7, 'abc123def456', True)], groups
    assert groups[0]['cells'] == [name] and len(groups[1]['cells']) == len(keys) - 1, groups
    # A whole row searched with reuse off is fine, and says so.
    entry, ok = state14([stamped(k, reuse=False) for k in keys])
    assert ok and entry['qcache_reuse'] is False, entry
    print('[ok] a row mixing cache reuse on and off is refused')


def test_enum_env_is_one_of_the_switches():
    """Issue #942: a row whose cells were searched under different ENUM_Q_* settings is refused, and a cell
    that does not say is unstamped. The certifier needed no code for it: the constant was enough."""
    keys = sorted(ws._expected_keys(14, cr.capped))
    name = '%s_%d_d%d_L%d' % keys[0]
    assert 'enum_env' in cr.rule() and 'enum_env' in cr.switch_names()
    entry, ok = state14([stamped(keys[0], env=None)] + [stamped(k) for k in keys[1:]])
    assert not ok and entry['unstamped_cells'] == [name], entry
    # Two cells with two different enum_env values: two groups, each naming its cells, no certificate.
    entry, ok = state14([stamped(keys[0], env='0123456789ab')] + [stamped(k) for k in keys[1:]])
    assert not ok and 'cells_sha256' not in entry and 'enum_env' not in entry, entry
    groups = entry['version_groups']
    assert [g['enum_env'] for g in groups] == ['0123456789ab', '4f53cda18c2b'], groups
    assert groups[0]['cells'] == [name] and len(groups[1]['cells']) == len(keys) - 1, groups
    # A whole row under one other value is certified and says which.
    entry, ok = state14([stamped(k, env='0123456789ab') for k in keys])
    assert ok and entry['enum_env'] == '0123456789ab', entry
    print('[ok] a row mixing enum_q settings is refused')


def test_a_new_switch_needs_only_the_constant():
    """Adding a name to row_origin.SEARCH_SWITCHES changes what the certifier demands and records,
    with no edit to certify_rows.py."""
    keys = sorted(ws._expected_keys(14, cr.capped))
    name = '%s_%d_d%d_L%d' % keys[0]
    wider = dict(row_origin.SEARCH_SWITCHES, walk_mode=lambda v: v in ('python', 'fast'))

    def with_walk(key, walk):
        r = stamped(key)
        if walk is not None:
            r['origin']['walk_mode'] = walk
        return r

    with mock.patch.object(row_origin, 'SEARCH_SWITCHES', wider):
        entry, ok = state14([stamped(k) for k in keys])             # none says the new switch
        assert not ok and len(entry['unstamped_cells']) == len(keys), entry
        assert 'walk_mode' in entry['reason'], entry
        entry, ok = state14([with_walk(k, 'python') for k in keys])
        assert ok and entry['walk_mode'] == 'python' and entry['qcache_reuse'] is True, entry
        entry, ok = state14([with_walk(keys[0], 'fast')] + [with_walk(k, 'python') for k in keys[1:]])
        assert not ok and [g['walk_mode'] for g in entry['version_groups']] == ['fast', 'python'], entry
        assert entry['version_groups'][0]['cells'] == [name], entry
        assert 'walk_mode' in cr.rule(), cr.rule()
    assert 'walk_mode' not in cr.rule()
    entry, ok = state14([stamped(k) for k in keys])                 # patch undone: the four switches again
    assert ok and 'walk_mode' not in entry, entry
    print('[ok] a switch added to the constant is required, grouped and recorded')


def test_scope_limits_are_written_by_the_certifier():
    """Part B of #942: what a certified row does NOT claim comes from the code, not from a document."""
    assert cr.SCOPE_LIMITS and all(isinstance(s, str) and s.strip() for s in cr.SCOPE_LIMITS)
    text = ' '.join(cr.SCOPE_LIMITS)
    for need in ('Units only', '#295', 't = 13', '#349', 'cache replay', 'B11.0.2', 'A12.1.7',
                 'B12.0.5', 'B13.0.3'):
        assert need in text, need
    tmp = tempfile.mkdtemp()
    try:
        ledger = os.path.join(tmp, 'ledger.jsonl')
        open(ledger, 'w').close()
        doc = cr.build(ledger=ledger, recert_path=os.path.join(tmp, 'none'), archive=os.path.join(tmp, 'archive'))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    assert doc['scope_limits'] == list(cr.SCOPE_LIMITS), doc['scope_limits']
    assert doc['rule'] == cr.rule() and 'qcache_reuse' in doc['rule']
    # The committed file carries the same list and rule (the cheap check; --full re-reads the ledger).
    with open(os.path.join(REPO, 'docs', 'certified_rows.json'), encoding='utf-8') as f:
        committed = json.load(f)
    assert committed['scope_limits'] == list(cr.SCOPE_LIMITS), 'run python3 cluster/certify_rows.py'
    assert committed['rule'] == cr.rule(), 'run python3 cluster/certify_rows.py'
    print('[ok] the scope limits are in the certifier output')


def test_check_mode_and_committed_file():
    tmp = tempfile.mkdtemp()
    try:
        keys = sorted(ws._expected_keys(T, cr.capped))
        ledger = os.path.join(tmp, 'ledger.jsonl')
        recert = os.path.join(tmp, 'recert.jsonl')
        out = os.path.join(tmp, 'rows.json')
        with open(ledger, 'w') as f:
            for k in keys:
                f.write(json.dumps(_row(k, [((1, 2), 'ERROR')])) + '\n')
        args = ['--ledger', ledger, '--recheck', recert, '--out', out,
                '--archive', os.path.join(tmp, 'archive')]
        assert cr.main(args) == 0
        assert T not in [r['t'] for r in json.load(open(out))['certified']]
        assert cr.main(args + ['--check']) == 0
        with open(recert, 'w') as f:
            for k in keys:
                f.write(json.dumps(_recert(k, (1, 2), 'EMPTY')) + '\n')
        assert cr.main(args + ['--check']) == 1  # evidence changed: stale
        assert cr.main(args) == 0
        assert T in [r['t'] for r in json.load(open(out))['certified']]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # The committed docs/certified_rows.json must match the committed data. That re-reads
    # the whole ledger, so by default only the hash-pin is checked; --full re-verifies.
    if '--full' in sys.argv:
        assert cr.main(['--check']) == 0
        print('[ok] --check detects stale output; committed file is current')
    else:
        import subprocess
        pin = os.path.join(REPO, 'checks', 'certify_pin.py')
        assert subprocess.run([sys.executable, pin]).returncode == 0
        print('[ok] ledger blobs match the pin; full re-verification skipped (use --full)')


def test_archived_cells_count_as_ledger_records():
    import ledger_archive as la
    tmp = tempfile.mkdtemp()
    try:
        keys = sorted(ws._expected_keys(T, cr.capped))
        ledger = os.path.join(tmp, 'ledger.jsonl')
        archive = os.path.join(tmp, 'archive')
        out = os.path.join(tmp, 'rows.json')
        recs = [_row(k, [((1, 2), 'EMPTY')]) for k in keys]
        with open(ledger, 'w') as f:          # all but two cells in the main file
            for r in recs[2:]:
                f.write(json.dumps(r) + '\n')
        args = ['--ledger', ledger, '--recheck', os.path.join(tmp, 'none'),
                '--archive', archive, '--out', out]
        assert cr.main(args) == 0
        assert T not in [r['t'] for r in json.load(open(out))['certified']]
        done = []
        for r in recs[:2]:                    # the other two as S3 done records
            p = os.path.join(tmp, la.cell_name(r['case'], r['t'], r['delta'], r['L']) + '.json')
            with open(p, 'w') as f:
                json.dump(r, f)
            done.append(p)
        # A done record already in the main file is skipped, not archived.
        p = os.path.join(tmp, 'dup.json')
        with open(p, 'w') as f:
            json.dump(recs[2], f)
        assert la.add(done + [p], ledger, archive, allow_no_origin=True) == 0
        assert len(la.archive_files(archive)) == 2
        assert la.read_text(la.archive_files(archive)[0]) == json.dumps(la.read_record(la.archive_files(archive)[0]))
        assert la.add(done, ledger, archive, allow_no_origin=True) == 0           # idempotent
        assert cr.main(args + ['--check']) == 1              # archive changed: stale
        assert cr.main(args) == 0
        doc = json.load(open(out))
        assert T in [r['t'] for r in doc['certified']], doc['not_certified']
        assert len(doc['inputs']['ledger_archive']) == 2
        # Same bytes every time: no timestamp or file name in the gzip header.
        assert la.encode(recs[0]) == la.encode(json.loads(json.dumps(recs[0])))
        # A different record for an archived cell is refused.
        with open(done[0], 'w') as f:
            json.dump(_row(keys[0], [((9, 9), 'EMPTY')]), f)
        assert la.add(done[:1], ledger, archive, allow_no_origin=True) == 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print('[ok] archived cells count as ledger records')


def test_watch_status_uses_recheck_evidence():
    tmp = tempfile.mkdtemp()
    try:
        key = ('B', 13, 1, 4)
        path = os.path.join(tmp, 'recert_results.jsonl')
        with open(path, 'w') as f:
            f.write(json.dumps(_recert(key, (1, 2), 'EMPTY')) + '\n')
            f.write('{"torn')  # partial last line is skipped
        resolved = ws.recert_resolved([path, os.path.join(tmp, 'missing')])
        assert resolved == {cr.surv_key(*key, (1, 2)): 'EMPTY'}, resolved
        capped = lambda *k: False
        rows = [_row(key, [((1, 2), 'BUDGET_EXCEEDED'), ((3, 4), 'BUDGET_EXCEEDED')])]
        rec = {r['t']: r for r in ws.certificate_by_t(rows, set(), capped)}[13]
        assert rec['records']['B_13_d1_L4']['undecided'] == 2
        assert rec['records']['B_13_d1_L4']['budget_exceeded'] == 2
        rec = {r['t']: r for r in ws.certificate_by_t(rows, set(), capped, resolved)}[13]
        assert rec['records']['B_13_d1_L4']['undecided'] == 1, rec
        assert rec['records']['B_13_d1_L4']['budget_exceeded'] == 1, rec
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print('[ok] watch_status counts rechecked survivors as settled')


if __name__ == '__main__':
    test_rules()
    test_same_answers_as_the_reference()
    test_version_stamps()
    test_cache_reuse_is_one_of_the_switches()
    test_enum_env_is_one_of_the_switches()
    test_a_new_switch_needs_only_the_constant()
    test_scope_limits_are_written_by_the_certifier()
    test_check_mode_and_committed_file()
    test_archived_cells_count_as_ledger_records()
    test_watch_status_uses_recheck_evidence()
    print('all certify_rows checks passed')
