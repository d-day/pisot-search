"""Checks for the shadow ledger / phase timing (measurement only).

Run:  python3 analysis/test_shadow_ledger.py
Needs sympy and mpmath (cluster/requirements.txt). The end-to-end checks also
need muse-resume/pipeline/enum_q: they build it with gcc if it is missing (the
binary is git-ignored) and are skipped with a message only when there is no compiler.
"""
import json, os, shutil, subprocess, sys, tempfile

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)

sys.path.insert(0, os.path.join(REPO, 'analysis'))

import q_search  # noqa: E402
import worker    # noqa: E402

PHASE_KEYS = {'prefilter_sec', 'amgm_sec', 'lll_sec'}


def _ledger_lines(t, case=None, limit=40):
    """Some real Q lines (survivors and non-survivors) from the repo ledger."""
    out = []
    for ln in open(os.path.join(PIPE, 'q_search_results.jsonl')):
        r = json.loads(ln)
        if r['t'] == t and (case is None or r['case'] == case) and r['survivors']:
            for s in r['survivors'][:limit]:
                out.append((r['case'], r['t'], r['delta'], r['L'],
                            ' '.join(str(x) for x in s['Q'])))
    return out


def test_filter_timing_is_measurement_only():
    rows = _ledger_lines(9)
    assert rows, 'no t=9 survivors in the repo ledger'
    groups = {}
    for case, t, delta, L, line in rows:
        groups.setdefault((case, t, delta, L), []).append(line)
    n = 0
    for (case, t, delta, L), lines in list(groups.items())[:3]:
        a = q_search.filter_lines(case, t, delta, L, lines)
        timing = {}
        b = q_search.filter_lines(case, t, delta, L, lines, timing=timing)
        # lll_sec is wall time (differs run to run); everything else must match.
        strip = lambda res: (json.dumps([{k: v for k, v in r.items() if k != 'lll_sec'}
                                         for r in res[0]], sort_keys=True), res[1])
        assert strip(a) == strip(b), f'filter output changed with timing on for {case}{t} d{delta} L{L}'
        assert set(timing) == PHASE_KEYS and all(v >= 0 for v in timing.values()), timing
        n += len(lines)
    print(f'[ok] filter_lines output identical with timing on ({n} real Q lines); phases {sorted(PHASE_KEYS)}')


def test_shadow_ledger_writer():
    tmp = tempfile.mkdtemp()
    try:
        p = os.path.join(tmp, 'sub', 'shadow.jsonl')
        sl = worker.ShadowLedger(p)
        sl.emit('run_start', host='h', vcpus=4)
        sl.emit('subtask_attempt', phases={'enum_sec': 0.5}, key=('A', 9, 1, 4))
        sl.close()
        ev = [json.loads(l) for l in open(p)]
        assert [e['event'] for e in ev] == ['run_start', 'subtask_attempt']
        assert ev[0]['run_id'] == ev[1]['run_id'] and ev[0]['event_id'] != ev[1]['event_id']
        assert ev[0]['ts_wall'].endswith('Z') and 'ts_mono' in ev[0]
        # disabled: no file, emit is a no-op
        q = os.path.join(tmp, 'off.jsonl')
        off = worker.ShadowLedger(q, enabled=False)
        off.emit('run_start')
        assert not os.path.exists(q)
        # unopenable path (a directory): disabled, never raises
        bad = worker.ShadowLedger(tmp)
        bad.emit('run_start')
        assert bad.f is None
        print('[ok] ShadowLedger writes, disables cleanly, never raises')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _have_enum_q():
    """True if enum_q is there; builds it (like test_decouple_check.py) when it is missing and gcc is."""
    if os.access(q_search.ENUM_Q, os.X_OK):
        return True
    cc = shutil.which('gcc') or shutil.which('cc')
    if cc is None:
        print('[skip] end-to-end checks: no built enum_q at', q_search.ENUM_Q, 'and no C compiler')
        return False
    tmp_exe = q_search.ENUM_Q + '.%d.tmp' % os.getpid()
    subprocess.run([cc, '-O2', '-o', tmp_exe, os.path.join(PIPE, 'enum_q.c'), '-lm'], check=True)
    os.replace(tmp_exe, q_search.ENUM_Q)         # atomic, so a test in another process never sees half a binary
    print('[built] enum_q at', q_search.ENUM_Q, '(git-ignored; cluster/build_linux.sh builds the node version)')
    return True


def test_run_spec_isolated_phases():
    if not _have_enum_q():
        return
    tmp = tempfile.mkdtemp()
    old = q_search.CKPT_DIR
    try:
        q_search.CKPT_DIR = tmp
        st = q_search.load_or_init_split('B', 5, 0, 7)
        out = q_search.run_spec_isolated('B', 5, 0, 7, st['queue'][0], 120)
        ph = out['phases']
        assert {'enum_sec', 'qparts_sec', 'filter_sec', 't_end'} <= set(ph) and PHASE_KEYS <= set(ph), ph
        assert ph['filter_sec'] + 1e-6 >= ph['prefilter_sec'] + ph['amgm_sec'] + ph['lll_sec']
        print('[ok] run_spec_isolated returns phases', sorted(k for k in ph if k != 't_end'))
    finally:
        q_search.CKPT_DIR = old
        shutil.rmtree(tmp, ignore_errors=True)


def test_split_at_cursor_event_fields():
    from fractions import Fraction
    spec = [[1, 40], [1, 60], [1, 80]]
    cursor = [5, 7, 3, 9, 2]
    kids = q_search._continue_specs(spec, cursor, 13, 3, Fraction(41, 2), depth=6)
    key = json.dumps(spec, sort_keys=True)
    f = worker.split_at_cursor_fields(key, cursor, kids, split_depth=6)
    assert f['cursor_len'] == 5 and f['split_depth'] == 6, f
    assert len(f['children']) == len(kids) >= 2, f
    assert f['parent'] == worker.hashlib.sha256(key.encode()).hexdigest()[:16]
    assert len(set(f['children'])) == len(kids), 'children must be distinct'
    assert all(len(h) == 16 for h in f['children'] + [f['parent']])
    assert worker.split_at_cursor_fields(key, None, [])['cursor_len'] == 0
    print(f"[ok] split_at_cursor fields: cursor {f['cursor_len']}, {len(kids)} children")


def test_queue_front_children_with_real_apply():
    """The children found by position match what apply_spec_outcome queued,
    also when a child equals its parent (a stop before any progress)."""
    from fractions import Fraction
    cursor = [5, 7, 3, 9, 2]
    cases = [
        [[1, 40], [1, 60], [1, 80]],                                   # first stop
        {'ranges': [[5, 5], [7, 7], [3, 3], [9, 9], [2, 2], [1, None]],  # no progress
         'resume': cursor},
    ]
    for parent in cases:
        others = [[[50, 60], [1, 9], [1, 9]], [[61, 70], [1, 9], [1, 9]]]
        for queue in ([parent] + others, others + [parent], others):
            before = list(queue)
            was_in = parent in queue
            kids = q_search._continue_specs(parent, cursor, 13, 3, Fraction(41, 2))
            after = list(queue)
            if was_in:
                after.remove(parent)
            after[0:0] = kids                      # what apply_spec_outcome does
            got = worker.queue_front_children(after, len(before), was_in)
            assert got == kids, (parent, queue, got, kids)
    # the no-progress child really is identical to its parent
    assert q_search._continue_specs(cases[1], cursor, 13, 3, Fraction(41, 2)) == [cases[1]]
    print('[ok] children found by queue position, also when a child equals its parent')


def test_worker_end_to_end():
    if not _have_enum_q():
        return
    tmp = tempfile.mkdtemp()
    try:
        nodes_total = {}      # cell -> the cell's search nodes, from the results file

        def run(name, env_extra):
            d = os.path.join(tmp, name)
            env = dict(os.environ, **env_extra)
            env.pop('PISOT_SHADOW_LEDGER_PATH', None)
            r = subprocess.run([sys.executable, os.path.join(PIPE, 'worker.py'),
                                '--t-min', '2', '--t-max', '5', '--caps-mode', 'certified',
                                '--workers', '2', '--ckpt-dir', os.path.join(d, 'ck'),
                                '--results-file', os.path.join(d, 'r.jsonl')],
                               capture_output=True, text=True, timeout=600, env=env)
            assert r.returncode == 0, r.stderr[-2000:]
            res = {}
            for ln in open(os.path.join(d, 'r.jsonl')):
                x = json.loads(ln)
                res[(x['case'], x['t'], x['delta'], x['L'])] = (x['Q_count'], x['survivors'])
                nodes_total[(x['case'], x['t'], x['delta'], x['L'])] = (x.get('split') or {}).get('nodes_total')
            return d, res
        d_on, on = run('on', {})
        d_off, off = run('off', {'PISOT_SHADOW_LEDGER': '0'})
        assert on == off, 'results differ with the shadow ledger on vs off'
        assert not os.path.exists(os.path.join(d_off, 'shadow_ledger.jsonl')), 'kill-switch ignored'
        ev = [json.loads(l) for l in open(os.path.join(d_on, 'shadow_ledger.jsonl'))]
        kinds = [e['event'] for e in ev]
        assert kinds[0] == 'run_start' and kinds[-1] == 'run_end', kinds[:3]
        n_fin = kinds.count('task_finish')
        assert n_fin == len(on) and kinds.count('task_claim') == len(on), (n_fin, len(on))
        rs = ev[0]
        for k in ('host', 'vcpus', 'git_sha', 'enum_q_sha256', 'workers', 'sub_timeout',
                  'caps_version'):
            assert k in rs, k
        att = [e for e in ev if e['event'] == 'subtask_attempt' and e['kind'] == 'spec']
        assert att and all({'enum_sec', 'filter_sec'} <= set(e['phases']) for e in att)
        assert all('checkpoint_sec' in e for e in att)
        # Each piece says which E_1 it covers, and the nodes per E_1 add up to the cell's nodes.
        assert all(e.get('prefix') and e['prefix'][0][0] == e['prefix'][0][1] for e in att), 'no E_1 on a piece'
        import shadow_aggregate
        prof = shadow_aggregate.by_first_coefficient(ev)
        checked = 0
        for cell, p in prof.items():
            assert all(r['e1'] is not None for r in p['rows']), cell
            if nodes_total.get(cell):
                assert p['nodes'] == nodes_total[cell], (cell, p['nodes'], nodes_total[cell])
                checked += 1
        assert checked, 'no cell with a node total to compare'
        print(f'[ok] worker end-to-end: {len(on)} tasks identical with ledger on/off; '
              f'{len(att)} spec attempts logged, nodes per E_1 add up on {checked} cells; kill-switch writes nothing')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
    print('all checks passed')
