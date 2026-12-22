"""Checks for cluster/certify_rows.py and recheck evidence in watch_status.

Run: python3 analysis/test_certify_rows.py
"""
import json
import os
import shutil
import sys
import tempfile

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, 'muse-resume', 'pipeline'))
sys.path.insert(0, os.path.join(REPO, 'cluster'))

import certify_rows as cr  # noqa: E402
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
    # The committed docs/certified_rows.json must match the committed data.
    assert cr.main(['--check']) == 0
    print('[ok] --check detects stale output; committed file is current')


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
        assert la.add(done + [p], ledger, archive) == 0
        assert len(la.archive_files(archive)) == 2
        assert la.read_text(la.archive_files(archive)[0]) == json.dumps(la.read_record(la.archive_files(archive)[0]))
        assert la.add(done, ledger, archive) == 0           # idempotent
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
        assert la.add(done[:1], ledger, archive) == 1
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
    test_check_mode_and_committed_file()
    test_archived_cells_count_as_ledger_records()
    test_watch_status_uses_recheck_evidence()
    print('all certify_rows checks passed')
