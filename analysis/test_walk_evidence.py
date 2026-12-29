"""The failures an independent review of the proof-side fast walk reproduced (docs/ASTRA_WALK_FAST.md):

    python3 -m unittest discover -s analysis -p test_walk_evidence.py

Which code runs, and what happens to an answer when it is merged, reloaded, counted or its progress dropped.
All data is made up; needs sympy and mpmath, like the solver.
"""
import contextlib
import errno
import io
import itertools
import json
import os
import shutil
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_walk_selection as base  # noqa: E402  (its skip without sympy is this file's too)
from test_walk_selection import CELL, LINES, PIPE, Q_CAND, ROWS, run_python  # noqa: E402
import certify_rows  # noqa: E402
import evidence  # noqa: E402
import ledger_archive  # noqa: E402
import merge_results  # noqa: E402
import pisot_solver  # noqa: E402
import q_search  # noqa: E402
import recertify  # noqa: E402
import watch_status  # noqa: E402
from checks import check_results, check_survivors  # noqa: E402

KEY = ('A', 12, 1, 2)
WALK = {'engine': 'fast', 'source': {'verify.py': '3526faee1f1d', 'verify_fast.py': 'f3d723c90b1c'},
        'method': 'lll', 'calls': 1, 'fallbacks': 0, 'caps': {'walk': 2000, 'late': 0, 'lll': 1000000}}
HELD_WALK = dict(WALK, method='astra_unresolved', unresolved=[{'cap': 2000, 'roots_outside': 1}])


def surv(status, method='lll', q=Q_CAND, **more):
    return {'Q': list(q), 'lll_status': status, 'lll_method': method, **more}


EMPTY, OPEN = surv('EMPTY'), surv('BUDGET_EXCEEDED')
FOUND = surv('FOUND', pisot_solutions=[{'P_desc': [1, -1, -1], 'beta': 1.6, 'next_mod': 0.6}])
HELD = surv('BUDGET_EXCEEDED', 'astra_unresolved', astra_walk=HELD_WALK)


def row(*survivors, key=KEY):
    return dict(zip(('case', 't', 'delta', 'L'), key), Q_count=1, survivors=list(survivors))


def recheck(s, key=KEY):
    """The same answer as a recheck record."""
    out = {k: v for k, v in s.items() if not k.startswith('lll_')}
    return {**out, 'status': s['lll_status'], 'method': s['lll_method'], 'key': recertify.surv_key(*key, s['Q']),
            **dict(zip(('case', 't', 'delta', 'L'), key)), 'max_nodes': 1, 'solver': 2}


def certified(rows, rechecks=(), key=KEY):
    """(is the row certified when `key` is its only cell, its entry)"""
    with mock.patch.object(watch_status, '_expected_keys', lambda t, capped: {key}):
        yes, no = certify_rows.certify(rows, certify_rows.load_recert(rechecks), [key[1]])
    return bool(yes), (yes + no)[0]


class Files(base.Base):
    def setUp(self):
        super().setUp()
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)

    def file(self, name, records):
        p = os.path.join(self.d, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w') as f:
            f.writelines(json.dumps(r) + '\n' for r in records)
        return p


class TestSettingOutsideATestRun(Files):
    """Review item 11: PISOT_WALK_ENGINE=fast must never reach proof work."""
    WORKER = 'import sys, worker; sys.argv[0] = "worker.py"; worker.main()'
    TEST = {'PISOT_RUN_MODE': 'speculative', 'PISOT_TEST_RUN_ID': 'r1'}

    def worker(self, *args, **env):
        return run_python(self.WORKER, '--t-min', '1', '--t-max', '1', *args, PYTHONPATH=PIPE, **env)

    def test_a_proof_worker_refuses_it(self):
        args = ('--results-file', os.path.join(self.d, 'x.jsonl'), '--ckpt-dir', os.path.join(self.d, 'c'))
        for more in ({}, {'PISOT_ASTRA_WALK': 'python'}, {'PISOT_RUN_MODE': 'proof'}, self.TEST):
            with self.subTest(more):
                r = self.worker(*args, PISOT_WALK_ENGINE='fast', **more)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn('PISOT_WALK_ENGINE', r.stderr)

    def test_direct_calls_and_a_recheck_refuse_it(self):
        with mock.patch.dict(os.environ, {'PISOT_WALK_ENGINE': 'fast'}):
            for call in (lambda: q_search.filter_lines(*CELL, LINES[:1]), self.run_case,
                         lambda: recertify._work((*CELL, ROWS[0], 7, 2, 0)), lambda: q_search._check_settings(2)):
                self.forget()
                with self.assertRaises(self.ws.WalkSelectionError):
                    call()
            self.forget()
            with self.assertRaises(SystemExit) as e:
                recertify.main(['--results', os.devnull, '--summary'])
            self.assertIn('PISOT_WALK_ENGINE', str(e.exception))

    def test_only_exact_values(self):
        for bad in (' fast ', 'FAST', 'c'):
            with mock.patch.dict(os.environ, {'PISOT_WALK_ENGINE': bad, **self.TEST}):
                self.forget()
                with self.assertRaises(self.ws.WalkSelectionError):
                    q_search._check_settings(2)

    def test_a_direct_recheck_in_a_test_run_refuses_the_proof_setting(self):
        for mark in ({'PISOT_TEST_RUN_ID': 'r1'}, {'PISOT_RUN_MODE': 'speculative'}):
            with mock.patch.dict(os.environ, {'PISOT_ASTRA_WALK': 'fast', **mark}):
                self.forget()
                with self.assertRaises(SystemExit) as e:
                    with contextlib.redirect_stdout(io.StringIO()):
                        recertify.main(['--results', os.devnull, '--summary'])
                self.assertIn('a test run must not have it', str(e.exception))

    def test_a_test_checkpoint_is_not_resumed_by_proof_work_or_by_another_run(self):
        saved = []
        real = q_search._atomic_write

        def write(p, text):
            saved.append((p, text))
            real(p, text)

        def run():
            """resumed_from, with the checkpoint as it was after two lines put back for the next run."""
            with mock.patch.object(q_search, '_get_Q_lines', lambda *a, **kw: (LINES, '', False)), \
                    mock.patch.object(q_search, 'CKPT_DIR', self.d), mock.patch.object(q_search, '_atomic_write', write):
                out = q_search.run_case(*CELL, batch=2)['resumed_from']
            if saved:
                real(*saved[-1])
            return out
        self.select_test()
        self.assertEqual((run(), run()), (0, 2))
        self.select_test(run='r2')
        self.assertEqual(run(), 0)
        with mock.patch.dict(os.environ):
            for k in ('PISOT_WALK_ENGINE', 'PISOT_RUN_MODE', 'PISOT_TEST_RUN_ID'):
                os.environ.pop(k)
            self.forget()
            self.assertEqual(run(), 0)


class BoundWalk(Files):
    """Review item 1: proof work runs the reviewed bytes, whatever else the process holds."""
    PRE = ('import types, pisot_solver as solver, verify, verify_fast as vf, walk_selection as w\n'
           'def clone(f, **g): return types.FunctionType(f.__code__, dict(f.__globals__, **g), f.__name__, f.__defaults__)\n')

    def start(self, change, after='print("started")'):
        return run_python(self.PRE + change + '\nw.start()\n' + after, PYTHONPATH=PIPE, PISOT_ASTRA_WALK='fast')

    def test_the_golden_ratio_control(self):
        """The recursive binding of verify.outside: the code object is the reviewed one, the answer is not."""
        r = self.start('p = [1, -1, -1]\nprint(solver.decide_astra_candidates([p])[0])\n'
                       'verify.outside = clone(verify.outside, outside=lambda p: 0)\n'
                       'print(solver.decide_astra_candidates([p])[0])')
        self.assertEqual(r.stdout.split()[:2], ['FOUND', 'EMPTY'], r.stderr)      # the control works
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn('started', r.stdout)
        self.assertIn('verify.py: outside in memory', r.stderr)

    def test_what_is_refused_at_the_start(self):
        for change in ('class C:\n def __new__(cls, *a): return (0, 7, None)\nvf._walk = C',
                       'vf.check = clone(vf.check, _walk=lambda *a: (0, 8, None))',
                       'vf._TWO48 = 2 ** 47', 'vf._TWO48 = float(2 ** 48)',
                       'verify.check.__defaults__ = (3, False, None, None, None)',
                       'verify.F = float', 'verify.gcd = lambda *a: 1', 'verify.range = lambda *a: []',
                       'vf._Fallback = KeyError', 'del verify.controls'):
            with self.subTest(change):
                r = self.start(change)
                self.assertNotEqual(r.returncode, 0, r.stdout)
                self.assertNotIn('started', r.stdout)
                self.assertIn('in memory is not the one in the reviewed file', r.stderr)

    def test_a_replacement_after_the_start_is_never_used(self):
        """The old check kept the ids it had read at the start and let the solver use what had come since."""
        r = self.start('', 'import json, recertify\n'
                       'def no(*a, **k): raise SystemExit("the replacement ran")\n'
                       'vf.check = vf._walk = verify.check = verify.outside = verify.mul = no\n'
                       'vf._TWO48 = 1\n'
                       'r = recertify._work(("A", 12, 1, 2, %r, 1, 2, 0))\n' % Q_CAND +
                       'q = recertify._work(("A", 6, 1, 1, %r, 9, 1, 0))\n' % base.Q_PISOT +
                       'print(json.dumps([r["status"], r["method"], q["status"], q["method"]]))')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout.splitlines()[-1]),
                         ['EMPTY', 'astra_candidates', 'FOUND', 'astra_candidates'])

    def test_a_change_inside_the_bound_walk_stops_the_next_survivor(self):
        for change in ('g["_TWO48"] = 1', 'g["_walk"] = lambda *a: (0, 1, 1)', 'g["abs"] = lambda x: 0', 'del g["_num"]',
                       'g["_walk"].__code__ = (lambda *a: (0, 1, 1)).__code__'):
            with self.subTest(change):
                r = self.start('', 'import recertify\ng = w._bound.check.__globals__\n' + change +
                               '\nrecertify._work(("A", 12, 1, 2, %r, 1, 2, 0))\nprint("checked")' % Q_CAND)
                self.assertIn('changed in memory after the start-up check', r.stderr)
                self.assertNotIn('checked', r.stdout)

    def test_a_replaced_field_of_the_bound_walk_stops_the_next_survivor(self):
        """The control: with this `outside` the direct test calls the golden ratio's [1, -1, -1] EMPTY."""
        work = 'import recertify\nr = recertify._work(("A", 6, 1, 1, %r, 9, 1, 0))\nprint(r["status"], r["method"])' % base.Q_PISOT
        control = ('p = [1, -1, -1]\nprint(solver.decide_astra_candidates([p], bound=w._bound)[0])\n')
        def answers(r):
            return [ln for ln in r.stdout.splitlines() if not ln.startswith('Astra walk')]
        r = self.start('', control + work)
        self.assertEqual(answers(r), ['FOUND', 'FOUND astra_candidates'], r.stderr)
        for field, value in (('outside', 'lambda p: 0'), ('mul', 'lambda a, b: [1]'), ('stats', 'dict(w._bound.stats)'),
                             ('check', 'lambda *a, info=None, **k: info.update(complete=True, candidates=[]) or (0, 1, 1)'),
                             ('outside', 'clone(w._bound.outside)')):
            with self.subTest(field, value=value):
                r = self.start('', f'w._bound = w._bound._replace({field}={value})\n' + control + work)
                if value == 'lambda p: 0':
                    self.assertEqual(answers(r)[0], 'EMPTY', r.stderr)
                self.assertLessEqual(len(answers(r)), 1, answers(r))        # no answer for the survivor
                self.assertIn('is not the one that was checked at the start', r.stderr)

    def test_the_loaded_modules_are_left_alone(self):
        import verify
        import verify_fast
        self.select('fast')
        self.ws.current()
        self.assertIs(sys.modules['verify'], verify)
        self.assertIs(sys.modules['verify_fast'], verify_fast)
        self.assertIsNot(self.ws._bound.check, verify_fast.check)
        self.assertIs(self.ws._bound.check.__globals__['_ref'].outside, self.ws._bound.outside)


class Merging(Files):
    """Review items 2 and 9: a merge, an archive step or the results guard must not lose or accept a conflict."""

    def merge(self, *rows):
        out = os.path.join(self.d, 'out.jsonl')
        merge_results.merge_jsonl([self.file(f'{i}.jsonl', [r]) for i, r in enumerate(rows)], out)
        with open(out) as f:
            return [json.loads(x) for x in f]

    def test_merge_keeps_the_strongest_answer_in_any_order(self):
        for answers, want in (((EMPTY, HELD), HELD), ((EMPTY, FOUND), FOUND), ((EMPTY, HELD, FOUND), FOUND),
                              ((OPEN, EMPTY), EMPTY), ((OPEN, HELD, EMPTY), HELD)):
            for some in itertools.permutations(answers):
                merged = self.merge(*map(row, some))
                self.assertEqual(merged[0]['survivors'], [want])
                self.assertEqual(certified(merged)[0], want is EMPTY)

    def test_merge_of_agreeing_rows_is_unchanged(self):
        first = dict(row(EMPTY), host='a')
        self.assertEqual(self.merge(first, dict(row(dict(EMPTY, lll_sec=9)), host='b')), [first])

    def test_archiving_a_cell_the_ledger_has_reports_what_would_be_lost(self):
        ledger, archive = self.file('ledger.jsonl', [row(EMPTY)]), os.path.join(self.d, 'archive')
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            for i, (s, problems) in enumerate(((HELD, 1), (FOUND, 1), (surv('EMPTY', q=ROWS[0]), 1), (EMPTY, 0), (OPEN, 0))):
                self.assertEqual(ledger_archive.add([self.file(f'done{i}.json', [row(s)])], ledger, archive, allow_no_origin=True), problems, s)
        self.assertFalse(os.path.exists(archive))
        self.assertIn('UNRESOLVED', out.getvalue())

    def test_a_slim_record_keeps_its_answer(self):
        """`ledger_archive.py add --slim` drops the coefficients and nothing the evidence rule reads."""
        self.select('fast')
        fast = q_search.filter_lines(*CELL, LINES[:1])[0][0]                            # a real row with astra_walk
        self.assertIn('A_coeffs_asc', fast)
        rows = [fast] + [dict(s, Q=q, A_coeffs_asc=[1, 2]) for s, q in zip((HELD, FOUND, OPEN), ROWS[1:] + [[3] * 10])]
        ledger, archive = self.file('ledger.jsonl', []), os.path.join(self.d, 'archive')
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ledger_archive.add([self.file('done.json', [row(*rows, key=CELL)])], ledger, archive, slim=True, allow_no_origin=True), 0)
        got = ledger_archive.read_record(ledger_archive.archive_path(CELL, archive))
        self.assertEqual(got['survivors'], [{k: v for k, v in s.items() if k != 'A_coeffs_asc'} for s in rows])
        self.assertEqual([evidence.proof_decision(s) for s in got['survivors']], ['EMPTY', 'UNRESOLVED', 'FOUND', 'OPEN'])
        slim = ledger_archive.slim_record({**row(fast, key=CELL), 'd': 21})
        self.assertEqual(check_survivors.check_row(slim)[0], [])
        bad = dict(fast, astra_walk=dict(fast['astra_walk'], calls=0))                  # its provenance is still checked
        self.assertTrue(check_survivors.check_row(ledger_archive.slim_record({**row(bad, key=CELL), 'd': 21}))[0])
        for s in (EMPTY, HELD, FOUND, OPEN):
            r = row(s)
            self.assertEqual(certified([ledger_archive.slim_record(r)])[0], certified([r])[0])

    def test_a_slim_record_that_disagrees_with_the_ledger_is_still_reported(self):
        ledger, archive = self.file('ledger.jsonl', [row(EMPTY)]), os.path.join(self.d, 'archive')
        with contextlib.redirect_stdout(io.StringIO()):
            for i, (s, problems) in enumerate(((HELD, 1), (FOUND, 1), (surv('EMPTY', q=ROWS[0]), 1), (EMPTY, 0))):
                done = self.file(f'done{i}.json', [row(dict(s, A_coeffs_asc=[1, 2]))])
                self.assertEqual(ledger_archive.add([done], ledger, archive, slim=True, allow_no_origin=True), problems, s)
        self.assertFalse(os.path.exists(archive))

    def errors(self, old, new):
        return check_results.compare({KEY: (1, row(old))}, {KEY: (1, row(new))})[0]

    def test_the_results_guard_fails_on_a_changed_answer(self):
        for old, new in ((EMPTY, HELD), (EMPTY, FOUND), (HELD, EMPTY), (FOUND, EMPTY), (HELD, OPEN), (FOUND, HELD), (EMPTY, OPEN),
                         (dict(EMPTY, astra_walk=WALK), EMPTY)):
            self.assertEqual(len(self.errors(old, new)), 1, (old, new))
        for old, new in ((OPEN, EMPTY), (OPEN, FOUND), (OPEN, HELD), (HELD, FOUND), (EMPTY, dict(EMPTY, lll_sec=1.0))):
            self.assertEqual(self.errors(old, new), [], (old, new))


class Readers(Files):
    """Review items 4, 5, 6 and 9: what a reload, the watcher and the row certifier make of the evidence."""

    def test_a_recheck_reload_does_not_depend_on_the_order(self):
        for recs, want in (((FOUND, EMPTY), 'FOUND'), ((FOUND, HELD, EMPTY), 'FOUND'), ((HELD, EMPTY), None), ((OPEN, EMPTY), 'EMPTY')):
            for some in itertools.permutations(map(recheck, recs)):
                got = recertify.load_recert(self.file('r.jsonl', some))
                self.assertEqual([e['resolved'] for e in got.values()], [want], [r['status'] for r in some])

    def test_the_watcher_compares_the_polynomial_not_its_hash(self):
        """hash(-1) == hash(-2) in Python, so two survivors of a cell can have the same hash."""
        a, b = [2, 5, -1], [2, 5, -2]
        self.assertEqual(hash(tuple(a)), hash(tuple(b)))
        crows = [watch_status._compact_row(row(surv('EMPTY', q=a), surv('EMPTY', q=b)))]

        def resolved(*rechecks):
            with mock.patch.dict(watch_status._recert_cache, clear=True):
                return watch_status.recert_resolved([self.file('recheck.jsonl', rechecks)])
        found, held = recheck(dict(FOUND, Q=a)), recheck(dict(HELD, Q=b))
        self.assertEqual(len(watch_status._valid_cells(crows, resolved(found))), 1)
        for some in ((found, held), (held, found)):
            strong = watch_status._strong_rechecks(resolved(*some))
            self.assertEqual(watch_status._overruled(crows[0], strong), [(0, 'FOUND'), (1, 'UNRESOLVED')])

    def archived(self, *survivors):
        """A results file with nothing in it and the cell in the archive beside it; (path, its summary's row)."""
        import committed_ledger
        main, archive = self.file('q_search_results.jsonl', []), os.path.join(self.d, 'ledger')
        shutil.rmtree(archive, ignore_errors=True)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ledger_archive.add([self.file('done.json', [row(*survivors)])], main, archive, allow_no_origin=True), 0)
            self.assertEqual(ledger_archive.summarize(archive, check=True), 0)
        return main, next(committed_ledger.compact_rows(archive))

    def test_an_archived_hold_is_still_a_hold(self):
        """The summary file is all that rechecks and the live view read of an archived cell."""
        key = recertify.surv_key(*KEY, Q_CAND)
        for held in (HELD, dict(HELD, lll_status='EMPTY')):
            main, cr = self.archived(held, surv('EMPTY', q=ROWS[0]))
            unresolved = set()
            self.assertEqual([x[4] for x in recertify.undecided_survivors(main, unresolved=unresolved)], [Q_CAND])
            self.assertEqual(unresolved, {key})
            self.assertEqual(watch_status._resolved_und(cr, {key: 'EMPTY'}), ('UNRESOLVED',))
        main, cr = self.archived(OPEN)
        unresolved = set()
        self.assertEqual(len(recertify.undecided_survivors(main, unresolved=unresolved)), 1)
        self.assertEqual(unresolved, set())
        self.assertEqual(watch_status._resolved_und(cr, {key: 'EMPTY'}), ('EMPTY',))

    def test_a_recheck_that_contradicts_an_archived_empty_is_seen(self):
        key = recertify.surv_key(*KEY, Q_CAND)
        for inline, answer, valid, overruled in ((EMPTY, 'FOUND', 1, 1), (EMPTY, 'UNRESOLVED', 0, 1), (EMPTY, 'EMPTY', 0, 0),
                                                 (OPEN, 'FOUND', 1, 0), (FOUND, 'FOUND', 1, 0)):
            cr = self.archived(inline)[1]
            self.assertEqual(len(watch_status._valid_cells([cr], {key: answer})), valid, (inline, answer))
            self.assertEqual(len(watch_status._overruled(cr, watch_status._strong_rechecks({key: answer}))), overruled)

    def test_a_cell_with_a_solution_shows_other_rechecks_too(self):
        """As before archiving: a repeat of the solution counts once, a recheck of another survivor counts."""
        import committed_ledger
        a, b = [2, -1], [2, -2]
        survivors = surv('FOUND', q=a, pisot_solutions=FOUND['pisot_solutions']), surv('EMPTY', q=b)
        live, (_, cr) = watch_status._compact_row(row(*survivors)), self.archived(*survivors)
        old = committed_ledger.decode_compact({k: v for k, v in committed_ledger.encode_compact(live).items() if k != 'found_q'})
        for q, answer, valid, overruled in ((a, 'FOUND', 1, 0), (a, 'UNRESOLVED', 1, 0), (b, 'FOUND', 2, 1), (b, 'UNRESOLVED', 1, 1)):
            resolved = {recertify.surv_key(*KEY, q): answer}
            strong = watch_status._strong_rechecks(resolved)
            for c in (live, cr):
                self.assertEqual((len(watch_status._valid_cells([c], resolved)), len(watch_status._overruled(c, strong))),
                                 (valid, overruled), (q, answer))
            self.assertEqual(len(watch_status._valid_cells([old], resolved)), 1)        # an older summary: its own only

    def watch(self, inline, *rechecks):
        """(undecided, valid, valid cells) of the live view."""
        resolved = watch_status.recert_resolved([self.file('r%d.jsonl' % len(os.listdir(self.d)), rechecks)])
        rows = [row(inline)]
        t = {c['t']: c for c in watch_status.certificate_by_t(rows, {KEY}, lambda *k: False, resolved)}[KEY[1]]
        rec, = t['records'].values()
        return rec['undecided'], rec['valid'], len(watch_status._valid_cells(list(map(watch_status._compact_row, rows)), resolved))

    def test_the_watcher_keeps_the_hold_and_the_solution(self):
        for inline, rechecks, want in ((HELD, [EMPTY], (1, 0, 0)), (EMPTY, [HELD], (1, 0, 0)), (EMPTY, [FOUND], (0, 1, 1)),
                                       (HELD, [FOUND], (0, 1, 1)), (OPEN, [HELD, EMPTY], (1, 0, 0)), (OPEN, [EMPTY], (0, 0, 0)),
                                       (OPEN, [], (1, 0, 0)), (EMPTY, [EMPTY], (0, 0, 0)), (FOUND, [EMPTY], (0, 1, 1)),
                                       (surv('EMPTY', astra_walk=HELD_WALK), [], (1, 0, 0))):
            self.assertEqual(self.watch(inline, *map(recheck, rechecks)), want, (inline['lll_status'], [r['lll_status'] for r in rechecks]))

    def test_the_watcher_shows_other_evidence_as_another_record(self):
        """The dashboard merges nodes by fingerprint: a contradicted row must not look like the plain one."""
        def fp(resolved):
            t = {c['t']: c for c in watch_status.certificate_by_t([row(EMPTY)], {KEY}, lambda *k: False, resolved)}[KEY[1]]
            return next(iter(t['records'].values()))['fingerprint']
        k = recertify.surv_key(*KEY, Q_CAND)
        self.assertEqual(fp({}), fp({k: 'EMPTY'}))
        self.assertEqual(len({fp({}), fp({k: 'FOUND'}), fp({k: 'UNRESOLVED'})}), 3)

    def test_a_recheck_of_a_survivor_the_ledger_lacks_blocks_the_row(self):
        other = surv('EMPTY', q=ROWS[0])
        for s in (EMPTY, HELD, FOUND):
            for listed in ([], [other]):
                ok, entry = certified([row(*listed)], [recheck(s)])
                self.assertFalse(ok)
                self.assertIn('1 recheck answers for survivors the ledger does not list', entry['reason'])
        self.assertTrue(certified([row()])[0])
        ok, entry = certified([row(OPEN)], [recheck(EMPTY)])
        self.assertTrue(ok)
        self.assertNotIn('unmatched_recheck_cells', entry)
        # Outside the universe only a solution matters, as for ledger rows.
        away = ('A', 12, 0, 60)
        self.assertTrue(certified([row(EMPTY)], [recheck(EMPTY, away)])[0])
        self.assertFalse(certified([row(EMPTY)], [recheck(FOUND, away)])[0])

    def test_either_mark_of_a_hold_blocks(self):
        only_record = surv('BUDGET_EXCEEDED', None, astra_walk=HELD_WALK)
        del only_record['lll_method']
        only_method = surv('BUDGET_EXCEEDED', 'astra_unresolved')
        for s in (HELD, only_record, only_method, surv('EMPTY', astra_walk=HELD_WALK)):
            self.assertFalse(certified([row(s)], [recheck(EMPTY)])[0], s)
        rec = dict(recheck(HELD), method='lll', status='EMPTY')
        self.assertFalse(certified([row(OPEN)], [rec])[0])

    BAD = (dict(source='?'), dict(source={'verify.py': '3526faee1f1d'}), dict(source=dict(WALK['source'], **{'verify.py': 'x'})),
           dict(calls=-1), dict(calls=0), dict(calls=True), dict(fallbacks=8), dict(fallbacks=-1), dict(method=None), dict(method='astra_exact'),
           dict(caps=None), dict(caps={'walk': 1}), dict(caps={'walk': -1, 'late': 0, 'lll': 1}), dict(engine='python'),
           dict(scope='test'), dict(errors=[1, 2]))

    def check(self, s):
        """check_survivors on one real survivor with this answer."""
        with mock.patch.dict(os.environ, {'STAGE2_INLINE_LLL': '0'}):
            real = q_search.filter_lines(*CELL, LINES[:1])[0][0]
        return check_survivors.check_row({**row({**s, **real}, key=CELL), 'd': 21})[0]

    def test_provenance_is_checked_in_full_and_where_it_is_used(self):
        good = surv('EMPTY', astra_walk=WALK)
        self.assertEqual(self.check(good), [])
        self.assertTrue(certified([row(good)])[0])
        for change in self.BAD:
            bad = surv('EMPTY', astra_walk={**WALK, **change})
            self.assertTrue(self.check(bad), change)
            self.assertFalse(certified([row(bad)])[0], change)
            self.assertFalse(certified([row(OPEN)], [recheck(bad)])[0], change)
        self.assertEqual(self.check(HELD), [])
        for s in (surv('BUDGET_EXCEEDED', 'astra_unresolved'), surv('BUDGET_EXCEEDED', astra_walk=dict(WALK, unresolved=[1])),
                  surv('BUDGET_EXCEEDED', 'astra_unresolved', astra_walk=dict(WALK, method='astra_unresolved'))):
            self.assertTrue(self.check(s), s)

    def test_only_the_reviewed_source_ids_count(self):
        self.assertEqual(self.check(surv('EMPTY', astra_walk=WALK)), [])
        for name in evidence.WALK_FILES:
            s = surv('EMPTY', astra_walk=dict(WALK, source=dict(WALK['source'], **{name: '22eed3b00000'})))
            self.assertTrue(self.check(s))
            self.assertFalse(certified([row(s)])[0])
        with mock.patch.object(evidence, '_reviewed_ids', lambda: None):        # no list: no fast row counts
            self.assertFalse(certified([row(surv('EMPTY', astra_walk=WALK))])[0])
            self.assertTrue(certified([row(EMPTY)])[0])                         # the reference walk needs none

    def test_real_rows_of_every_kind_pass(self):
        """What the solver writes is what the check accepts, an ERROR after a hold included."""
        self.select('fast')
        rows = q_search.filter_lines(*CELL, LINES)[0]
        self.assertEqual(check_survivors.check_row({**row(*rows, key=CELL), 'd': 21})[0], [])

        def boom(*a, **k):
            raise RuntimeError('LLL broke')

        def undecided(cands, dps, undecided=None, bound=None):
            undecided.append({'roots_outside': 1})
            return None, []

        def candidates(*a, info=None, **k):
            info.update(complete=True, candidates=[[1, -1, -1]])
            return 1, 5, 1
        self.ws.current()
        swapped = self.ws._bound._replace(check=candidates)
        with self.assertRaises(self.ws.WalkSelectionError), mock.patch.object(self.ws, '_bound', swapped):
            q_search.filter_lines(*CELL, LINES[:1])             # a swapped walk is refused, so this test
        with mock.patch.object(pisot_solver, '_lll_certify', boom), mock.patch.object(self.ws, '_bound', swapped), \
                mock.patch.object(self.ws, 'intact', lambda bound: None), \
                mock.patch.object(pisot_solver, 'decide_astra_candidates', undecided):      # turns the refusal off
            s = q_search.filter_lines(*CELL, LINES[:1])[0][0]
        self.assertEqual((s['lll_status'], s['lll_method']), ('ERROR', 'astra_unresolved'))      # undecided, and held
        self.assertEqual(check_survivors.check_row({**row(s, key=CELL), 'd': 21})[0], [])


class Certificates(Files):
    """Review item 3: a certificate is not made over evidence it did not read."""

    def build(self, inline, rechecks=(), archived=(), sidecar=(), fresh='EMPTY', solutions=(), keep_archive=False):
        import generate_certificates as gc
        for name in ('enum_q.c', 'pisot_solver.py'):
            shutil.copy(os.path.join(PIPE, name), self.d)
        s = dict(inline, F0=1.0, LB=0.5)
        self.file('q_search_results.jsonl', [row(s)])
        cert = os.path.dirname(self.file('certificates/recert_results.jsonl', rechecks))
        ckpt = os.path.join(self.d, 'q_search_checkpoint')
        shutil.rmtree(ckpt, ignore_errors=True)
        if not keep_archive:
            shutil.rmtree(os.path.join(self.d, 'ledger'), ignore_errors=True)
        if archived:
            p = ledger_archive.archive_path(KEY, os.path.join(self.d, 'ledger'))
            os.makedirs(os.path.dirname(p))
            with open(p, 'wb') as f:
                f.write(ledger_archive.encode(row(*archived)))
            ledger_archive.write_compact(row(*archived), os.path.join(self.d, 'ledger'))
        if sidecar:
            self.file('q_search_checkpoint/split_A_t12_d1_L2.json', [dict(row(), survivors=[])])
            self.file('q_search_checkpoint/surv_A_t12_d1_L2.jsonl', sidecar)
        res = {'status': fresh, 'bb_nodes': 1, 'simplex_points': 0, 'pisot_solutions': list(solutions), 'elapsed': 0.0}
        with mock.patch.object(gc, 'PIPE_DIR', self.d), mock.patch.object(gc, 'CERT_DIR', cert), \
                mock.patch.object(q_search, 'CKPT_DIR', ckpt), \
                mock.patch.object(gc.concurrent.futures, 'ProcessPoolExecutor', ThreadPoolExecutor), \
                mock.patch.object(gc.pisot_solver, 'certify_Q_simplex', lambda *a, **k: dict(res)), \
                contextlib.redirect_stdout(io.StringIO()):
            return gc.build_trace2_partial_certificate(1)['amgm_survivors_stage1_certificates']

    def test_saved_evidence_stops_it(self):
        for kw in (dict(inline=OPEN, rechecks=[recheck(HELD)]), dict(inline=EMPTY, rechecks=[recheck(HELD)]),
                   dict(inline=OPEN, archived=[HELD]), dict(inline=EMPTY, sidecar=[HELD]), dict(inline=HELD),
                   dict(inline=OPEN, rechecks=[recheck(FOUND)]),                 # the new check says EMPTY
                   dict(inline=FOUND), dict(inline=EMPTY, rechecks=[recheck(FOUND)]),
                   dict(inline=OPEN, rechecks=[recheck(EMPTY)], fresh='FOUND', solutions=FOUND['pisot_solutions']),
                   dict(inline=EMPTY, rechecks=[recheck(dict(HELD, Q=ROWS[0]))])):          # not in the ledger
            with self.subTest(kw):
                with self.assertRaises(RuntimeError):
                    self.build(**kw)

    def test_kept_evidence_without_a_split_file_stops_it(self):
        ckpt = os.path.join(self.d, 'q_search_checkpoint')
        for strong in (HELD, FOUND):
            shutil.rmtree(ckpt, ignore_errors=True)
            with mock.patch.object(q_search, 'CKPT_DIR', ckpt), contextlib.redirect_stdout(io.StringIO()):
                q_search.keep_evidence(*KEY, [strong])
            with mock.patch.object(shutil, 'rmtree'), self.assertRaises(RuntimeError):      # build() keeps the folder
                self.build(EMPTY)

    def test_an_answer_of_an_archived_cell_stops_it(self):
        """The certificate counts archived cells as completed, but does not list their survivors."""
        import generate_certificates as gc
        cell = ('A', 13, 1, 2)
        archive = os.path.join(self.d, 'ledger')
        for s, stops in ((EMPTY, False), (OPEN, False), (HELD, True), (FOUND, True), (dict(EMPTY, astra_walk={}), True)):
            with self.subTest(s):
                shutil.rmtree(archive, ignore_errors=True)
                with contextlib.redirect_stdout(io.StringIO()):
                    ledger_archive.add([self.file('done.json', [row(s, key=cell)])], self.file('none.jsonl', []), archive, allow_no_origin=True)
                with mock.patch.object(gc, 'PIPE_DIR', self.d), mock.patch.object(gc, 'CERT_DIR', self.d), \
                        mock.patch.object(q_search, 'CKPT_DIR', os.path.join(self.d, 'none')):
                    saved = gc.saved_evidence([], {}, {cell: ledger_archive.archive_path(cell, archive)})
                with self.assertRaises(RuntimeError) if stops else contextlib.nullcontext():
                    gc.settle_from_evidence([], saved, {cell})
        with mock.patch.object(q_search, 'CKPT_DIR', self.d), mock.patch.object(gc, 'PIPE_DIR', os.path.join(self.d, 'none')), \
                mock.patch.object(gc, 'CERT_DIR', self.d), contextlib.redirect_stdout(io.StringIO()):
            q_search.keep_evidence(*cell, [HELD])
            self.archive(row(EMPTY, key=cell), archive)
            saved = gc.saved_evidence([], {}, {cell: ledger_archive.archive_path(cell, archive)})
            self.assertEqual([where for recs in saved.values() for where, _ in recs], ['evidence kept on this machine'])

    def test_an_archive_file_without_its_partner_stops_it(self):
        """An interruption between the two writes of `ledger_archive.py add` leaves a cell without a summary."""
        import committed_ledger
        cell, archive = ('A', 13, 1, 5), os.path.join(self.d, 'ledger')
        gz, summary = ledger_archive.archive_path(cell, archive), committed_ledger.summary_path(cell, archive)

        def torn():
            with open(summary, 'w') as f:
                f.write('{"case":"A"')

        def other_cell():
            shutil.copy(summary, committed_ledger.summary_path(('A', 13, 1, 6), archive))
        for s in (EMPTY, HELD, FOUND):
            for gap in (lambda: os.remove(summary), lambda: os.remove(gz), torn, other_cell, None):
                self.archive(row(s, key=cell), archive)
                if gap:
                    gap()
                if gap or s is not EMPTY:
                    with self.assertRaisesRegex(ValueError if gap else RuntimeError, 'unpaired' if gap else 'settled by hand'):
                        self.build(EMPTY, keep_archive=True)
                else:
                    self.assertEqual(len(self.build(EMPTY, keep_archive=True)), 1)

    def archive(self, record, archive):
        shutil.rmtree(archive, ignore_errors=True)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ledger_archive.add([self.file('done.json', [record])], self.file('none.jsonl', []), archive, allow_no_origin=True), 0)

    def test_an_archive_file_named_for_another_cell_stops_it(self):
        import generate_certificates as gc
        archive = os.path.join(self.d, 'ledger')
        self.archive(row(HELD, key=('A', 13, 1, 5)), archive)
        gz = ledger_archive.archive_path(('A', 13, 1, 5), archive)
        os.replace(gz, gz.replace('L5', 'L6'))
        with mock.patch.object(gc, 'PIPE_DIR', self.d), self.assertRaisesRegex(RuntimeError, 'holds another cell'):
            gc.saved_evidence([], {}, {('A', 13, 1, 6): gz.replace('L5', 'L6')})

    def test_an_archive_folder_or_file_that_cannot_be_read_stops_it(self):
        """At any of the reads, also after the files were paired."""
        cell, archive = ('A', 13, 1, 5), os.path.join(self.d, 'ledger')
        folder, gz = os.path.join(archive, 't13'), ledger_archive.archive_path(cell, archive)
        real_scan, real_list, real_open = os.scandir, os.listdir, open
        for n in range(1, 6):
            for remove in (False, True):
                self.archive(row(HELD, key=cell), archive)
                seen = [0]

                def listing(real):
                    def f(p='.', *a):
                        if os.fspath(p) == folder:
                            seen[0] += 1
                            if seen[0] == n and not remove:
                                raise OSError(errno.EIO, 'Input/output error', folder)
                            if seen[0] == n:
                                os.remove(gz)
                        return real(p, *a)
                    return f
                with mock.patch.object(os, 'scandir', listing(real_scan)), mock.patch.object(os, 'listdir', listing(real_list)), \
                        self.assertRaises((OSError, ValueError, RuntimeError), msg=(n, remove)):
                    self.build(EMPTY, keep_archive=True)
        self.archive(row(HELD, key=cell), archive)

        def broken(p, *a, **k):
            if p == gz:
                raise OSError(errno.EIO, 'Input/output error', gz)
            return real_open(p, *a, **k)
        with mock.patch('builtins.open', broken), self.assertRaises(OSError):
            self.build(EMPTY, keep_archive=True)

    def test_a_recheck_file_that_cannot_be_read_stops_it(self):
        import generate_certificates as gc
        os.makedirs(os.path.join(self.d, 'recert_results.jsonl'))               # a folder in its place
        with mock.patch.object(gc, 'PIPE_DIR', self.d), mock.patch.object(gc, 'CERT_DIR', self.d), self.assertRaises(OSError):
            gc.saved_evidence([], {})
        with self.assertRaises(OSError):
            certify_rows._jsonl(os.path.join(self.d, 'recert_results.jsonl'))

    def test_an_empty_answer_that_does_not_count_is_not_reused(self):
        for bad in (dict(EMPTY, astra_walk={}), dict(HELD, lll_status='EMPTY')):
            with self.assertRaises(RuntimeError):                       # the new check says EMPTY, a recheck FOUND
                self.build(bad, [recheck(FOUND)])
            c, = self.build(bad, [recheck(FOUND)], fresh='FOUND', solutions=FOUND['pisot_solutions'])
            self.assertEqual((c['status'], [p['P_desc'] for p in c['pisot_solutions']]), ('FOUND', [[1, -1, -1]]))

    def test_a_reused_answer_never_drops_a_solution(self):
        import generate_certificates as gc

        def settle(items, saved, cells):
            for it in items:
                it.update(saved_empty=True, prior_solutions=FOUND['pisot_solutions'])
        with mock.patch.object(gc, 'settle_from_evidence', settle), self.assertRaisesRegex(RuntimeError, 'taken as EMPTY'):
            self.build(EMPTY)

    def test_agreeing_evidence_does_not_and_a_saved_solution_stays(self):
        self.assertEqual([c['status'] for c in self.build(OPEN, [recheck(EMPTY)])], ['EMPTY'])
        self.assertEqual([c['status'] for c in self.build(EMPTY, [recheck(EMPTY)])], ['EMPTY'])
        other = {'P_desc': [1, -2, -1], 'beta': 2.4, 'next_mod': 0.4}
        c, = self.build(FOUND, fresh='FOUND', solutions=[other])
        self.assertEqual([p['P_desc'] for p in c['pisot_solutions']], [[1, -2, -1], [1, -1, -1]])


class Restart(Files):
    """Review item 7: progress may be dropped, a recorded solution or hold may not."""

    def setUp(self):
        super().setUp()
        for name, value in (('CKPT_DIR', self.d), ('FILTER_SAVE_SEC', 0.0)):
            p = mock.patch.object(q_search, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.path = os.path.join(self.d, 'p.jsonl')

    def held(self, n=0):
        return dict(HELD, Q=ROWS[n])

    def progress(self, *survivors):
        """Progress of another version of the code with these rows in it."""
        with open(self.path, 'w') as f:
            f.write(json.dumps({'v': 1, 'ident': {'code': 'other'}}) + '\n')
            f.write(json.dumps({'i': len(survivors), 'stats': {}, 'surv': list(survivors)}) + '\n{"torn')

    def filter(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return q_search.filter_lines_resumable(*CELL, LINES, self.path, q_search._check_settings(2))

    def test_a_restarted_check_keeps_the_hold_and_the_solution(self):
        for strong in (self.held(), dict(FOUND, Q=ROWS[0])):
            self.progress(strong, surv('EMPTY', q=ROWS[1]))
            with contextlib.suppress(OSError):
                os.remove(q_search._kept_path(*CELL))
            for _ in range(2):                              # and again when it is only resumed
                rows, _, done, _ = self.filter()
                self.assertTrue(done)
                self.assertEqual(rows[0], strong)
                self.assertEqual([r['lll_status'] for r in rows[1:]], ['EMPTY', 'EMPTY'])

    def test_plain_progress_leaves_no_file(self):
        self.progress(surv('EMPTY', q=ROWS[0]), surv('BUDGET_EXCEEDED', q=ROWS[1]))
        self.filter()
        self.assertEqual(os.listdir(self.d), ['p.jsonl'])

    def test_run_case_too(self):
        ck = {'Q_count': 3, 'next_index': 2, 'survivors': [self.held()], 'stats': {}, 'walk': {'astra_walk': {'engine': 'fast'}}}
        with open(q_search._ckpt_path(*CELL), 'w') as f:
            json.dump(ck, f)
        with mock.patch.object(q_search, '_get_Q_lines', lambda *a, **kw: (LINES, '', False)), \
                contextlib.redirect_stdout(io.StringIO()):
            r = q_search.run_case(*CELL)
            again = q_search.run_case(*CELL)                    # the first result was never stored
        for r in (r, again):
            self.assertEqual((r['resumed_from'], r['survivors'][0]), (0, self.held()))
        self.assertEqual(os.listdir(self.d), [os.path.basename(q_search._kept_path(*CELL))])
        q_search.cleanup_split(*CELL)                           # what a caller does once it is stored
        self.assertEqual(os.listdir(self.d), [])

    def interrupted(self, strong):
        """(state, spec): a cell of one piece that an older version of the code left during its survivor
        check, with `strong` in the saved progress. The next search of that piece times out."""
        shutil.rmtree(self.d)
        with contextlib.redirect_stdout(io.StringIO()):
            state = q_search.load_or_init_split(*CELL)
        ceil = q_search.ceiling(*CELL)
        spec = next(s for s in state['queue'] if len(q_search._split_spec(s, CELL[1], CELL[3], ceil) or ()) == 2)
        state['queue'] = [spec]
        q_search._save_split(state)

        def check(*a, after_line, **k):
            after_line(1, [strong], {'prefilter_rejected': 0, 'mod2_rejected': 0, 'exact_checked': 1})
            raise KeyboardInterrupt
        old = dict(q_search._check_settings(2), code='older')
        with mock.patch.object(q_search, '_check_settings', lambda *a: old), mock.patch.object(q_search, '_filter_from', check), \
                mock.patch.object(q_search, '_run_enum_q', lambda *a, **k: (LINES, '', 1, None)), \
                self.assertRaises(KeyboardInterrupt):
            q_search.run_spec_isolated(*CELL, spec, 60)
        self.assertEqual(q_search.saved_evidence(*CELL), [strong])
        return state, spec

    def published(self, state, strong):
        """The cell's row has the saved answer, once, and no EMPTY; it is not certified."""
        self.assertTrue(state['complete'])
        with contextlib.redirect_stdout(io.StringIO()):
            r = q_search.split_result(state)
        self.assertEqual([s for s in r['survivors'] if s['Q'] == strong['Q']], [strong])
        self.assertFalse(certified([r], key=CELL)[0])
        q_search.cleanup_split(*CELL)
        self.assertEqual([n for n in os.listdir(self.d) if not n.startswith('q_t')], [])        # the Q cache stays

    def test_a_restart_that_splits_the_piece_keeps_the_answer(self):
        """The children have other names, so nothing opens the parent's progress again."""
        for strong in (self.held(), dict(FOUND, Q=ROWS[0])):
            with self.subTest(strong['lll_status']):
                state, spec = self.interrupted(strong)
                answers = iter(((LINES[:1], '', 1, None), ([], '', 1, None)))

                def enum(t, L, ceil, timeout, piece, **k):
                    if piece == spec:
                        raise q_search.EnumTimeout(t, L, ceil, timeout)
                    return next(answers)
                statuses = []
                with mock.patch.object(q_search, '_run_enum_q', enum), contextlib.redirect_stdout(io.StringIO()):
                    while state['queue']:
                        out = q_search.run_spec_isolated(*CELL, state['queue'][0], 60)
                        statuses += [s['lll_status'] for s in out.get('survivors', [])]
                        last, state = q_search.apply_spec_outcome(state, out)
                self.assertEqual((last, state['splits'], statuses), ('complete', 1, ['EMPTY']))
                self.published(state, strong)

    @contextlib.contextmanager
    def unreadable(self, path, times=None):
        """open() of this file fails with EIO, `times` times or always. (Mode bits do not stop root.)"""
        real, left = open, [times]

        def fail(p, *a, **k):
            if os.fspath(p) == path and left[0] != 0:
                left[0] = left[0] and left[0] - 1
                raise OSError(errno.EIO, 'Input/output error', path)
            return real(p, *a, **k)
        with mock.patch.object(q_search, 'open', fail, create=True):
            yield

    def test_progress_that_cannot_be_read_is_not_taken_for_none(self):
        """The cell is not stored, nothing is deleted, and once the file can be read its answer counts."""
        for strong in (self.held(), dict(FOUND, Q=ROWS[0])):
            for chunked in (False, True):
                with self.subTest(strong['lll_status'], chunked=chunked), contextlib.redirect_stdout(io.StringIO()):
                    state, spec = self.interrupted(strong)
                    path = q_search._filter_progress_path(q_search._parts_dir(*CELL), q_search._spec_tag(spec))
                    with open(path) as f:
                        before = f.read()
                    enum = mock.patch.object(q_search, '_run_enum_q', lambda *a, **k: (LINES[:1], '', 1, None))
                    with self.unreadable(path), enum:
                        if chunked:
                            _, state = q_search.apply_enum_outcome(state, q_search.run_enum_only(*CELL, spec, 60))
                            c, = state['pending_checks']
                            out = q_search.run_check_chunk_isolated(*CELL, c['tag'], c['start'], c['end'])
                            _, state = q_search.apply_check_chunk_outcome(state, c, out)
                        else:
                            with self.assertRaises(OSError):                    # the same piece again
                                q_search.run_spec_isolated(*CELL, spec, 60)
                            _, state = q_search.apply_spec_outcome(state, {'status': 'timeout', 'spec': spec, 'elapsed': 0})
                            while state['queue']:
                                out = q_search.run_spec_isolated(*CELL, state['queue'][0], 60)
                                _, state = q_search.apply_spec_outcome(state, out)
                        self.assertTrue(state['complete'])
                        with self.assertRaises(OSError):
                            q_search.split_result(state)
                        with self.assertRaises(OSError):
                            q_search._archive_split(*CELL, 'incompatible')
                    with open(path) as f:
                        self.assertEqual(f.read(), before)
                    r = q_search.split_result(state)
                    self.assertTrue(all(s == strong for s in r['survivors'] if s['Q'] == strong['Q']))
                    self.assertFalse(certified([r], key=CELL)[0])

    def test_one_failed_read_does_not_replace_the_progress(self):
        self.progress(self.held())
        with open(self.path) as f:
            before = f.read()
        with self.unreadable(self.path, times=1), self.assertRaises(OSError):
            self.filter()
        with open(self.path) as f:
            self.assertEqual(f.read(), before)

    @unittest.skipUnless(hasattr(os, 'geteuid') and os.geteuid() != 0, 'mode bits stop only an ordinary user')
    def test_a_file_without_read_permission(self):
        state, spec = self.interrupted(self.held())
        path = q_search._filter_progress_path(q_search._parts_dir(*CELL), q_search._spec_tag(spec))
        os.chmod(path, 0)
        with contextlib.suppress(PermissionError):
            with open(path):
                self.skipTest('this file system has no mode bits')
        with self.assertRaises(PermissionError):
            q_search.split_result(state)
        self.assertTrue(os.path.exists(path))

    def test_a_worker_sets_such_a_cell_aside_and_goes_on(self):
        """Three finished cells on disk; the progress of two cannot be read (a folder in its place, not text)."""
        good, bad, junk = ('B', 10, 1, 4), ('A', 10, 1, 2), ('B', 10, 1, 5)
        with contextlib.redirect_stdout(io.StringIO()):
            for cell in (good, bad, junk):
                state = q_search.load_or_init_split(*cell)
                state.update(queue=[], complete=True)
                q_search._save_split(state)
        stuck = os.path.join(q_search._parts_dir(*bad), 'x.filter.jsonl')
        os.makedirs(stuck)
        bad_bytes = os.path.join(q_search._parts_dir(*junk), 'x.filter.jsonl')
        os.makedirs(os.path.dirname(bad_bytes), exist_ok=True)
        with open(bad_bytes, 'wb') as f:
            f.write(b'\xff\xfe\n')
        skip = [[c, 10, d, L] for c in 'AB' for d in (0, 1) for L in range(2, 61) if (c, 10, d, L) not in (good, bad, junk)]
        excl, results = self.file('exclusions.json', [{'version': 1, 'trace_k': 2, 'exclude': skip}]), os.path.join(self.d, 'r.jsonl')
        r = run_python('import sys, worker; sys.argv[0] = "worker.py"; worker.main()', '--t-min', '10', '--t-max', '10',
                       '--caps-mode', 'certified', '--workers', '1', '--ckpt-dir', self.d, '--results-file', results,
                       PYTHONPATH=PIPE, PISOT_RECERTIFY='0', PISOT_EXCLUSIONS=excl,
                       PISOT_SHADOW_LEDGER_PATH=os.path.join(self.d, 'shadow.jsonl'))
        with open(results) as f:
            self.assertEqual([json.loads(x)['case'] for x in f], ['B'], r.stdout + r.stderr)
        self.assertEqual(r.stdout.count('saved progress cannot be read'), 2)
        self.assertTrue(os.path.exists(bad_bytes))
        self.assertNotIn('Traceback', r.stderr)
        self.assertNotEqual(r.returncode, 0)                    # the job is not finished
        self.assertTrue(os.path.isdir(stuck))
        self.assertTrue(os.path.exists(q_search._split_state_path(*bad)))

    def test_the_chunked_check_keeps_the_answer(self):
        """It never reads the progress file, and removes it when the piece is merged."""
        for strong in (self.held(), dict(FOUND, Q=ROWS[0])):
            for lines in (LINES[:1], []):
                with self.subTest(strong['lll_status'], lines=len(lines)):
                    state, spec = self.interrupted(strong)
                    with mock.patch.object(q_search, '_run_enum_q', lambda *a, **k: (lines, '', 1, None)), \
                            contextlib.redirect_stdout(io.StringIO()):
                        out = q_search.run_enum_only(*CELL, spec, 60)
                        _, state = q_search.apply_enum_outcome(state, out)
                        for c in list(state.get('pending_checks', [])):
                            done = q_search.run_check_chunk_isolated(*CELL, c['tag'], c['start'], c['end'])
                            _, state = q_search.apply_check_chunk_outcome(state, c, done)
                    self.assertFalse(os.path.exists(q_search._filter_progress_path(q_search._parts_dir(*CELL), q_search._spec_tag(spec))))
                    self.published(state, strong)

    def test_a_split_state_set_aside_too(self):
        """The cell starts again from nothing; its result still has the hold, even for a survivor it did not see."""
        with contextlib.redirect_stdout(io.StringIO()):
            state = q_search.load_or_init_split(*CELL)
            q_search._append_survivors(state, [self.held(0), surv('EMPTY', q=ROWS[1])])
            q_search._save_split(state)
            pdir = q_search._parts_dir(*CELL)
            os.makedirs(pdir)
            self.path = os.path.join(pdir, 'x.filter.jsonl')
            self.progress(self.held(2))
            q_search._archive_split(*CELL, 'incompatible')
            state = q_search.load_or_init_split(*CELL)
        q_search._append_survivors(state, [surv('EMPTY', q=ROWS[0]), surv('EMPTY', q=ROWS[1])])
        got = q_search.split_result(state)['survivors']
        self.assertEqual([(s['Q'], s['lll_method']) for s in got],
                         [(ROWS[0], 'astra_unresolved'), (ROWS[1], 'lll'), (ROWS[2], 'astra_unresolved')])
        q_search.cleanup_split(*CELL)
        self.assertEqual(os.listdir(self.d), ['archived'])


class RowCertifier(Files):
    """ASTRA's fifth review, items 5 and 6: complete rows with one survivor whose answer could be misread."""

    def rows(self, t, cell, s):
        keys = watch_status._expected_keys(t, certify_rows.capped)
        self.assertIn(cell, keys)
        return [row(*([s] if k == cell else []), key=k) for k in sorted(keys)]

    def test_a_recheck_status_on_a_ledger_survivor_certifies_nothing(self):
        for s in ({'Q': list(Q_CAND), 'status': 'EMPTY'}, dict(OPEN, status='EMPTY'), dict(EMPTY, status='BUDGET_EXCEEDED'),
                  dict(EMPTY, status='FOUND'), dict(EMPTY, status=None)):
            yes, no = certify_rows.certify(self.rows(12, KEY, s), {}, [12])
            self.assertEqual((yes, no[0]['undecided'] + no[0]['found']), ([], 1), s)
        yes, _ = certify_rows.certify(self.rows(12, KEY, EMPTY), {}, [12])
        self.assertEqual(len(yes), 1)

    def test_a_ledger_status_on_a_recheck_hides_no_solution(self):
        found = dict(recheck(FOUND), lll_status='EMPTY')
        del found['pisot_solutions']
        for r, n in ((found, 'found'), (dict(recheck(OPEN), lll_status='EMPTY'), 'undecided'),
                     (dict(recheck(EMPTY), lll_status=None), 'undecided'), (dict(recheck(EMPTY), lll_status='EMPTY', status=None), 'undecided')):
            yes, no = certify_rows.certify(self.rows(12, KEY, OPEN), certify_rows.load_recert([r]), [12])
            self.assertEqual((yes, no[0][n]), ([], 1))

    def test_a_second_spelling_of_a_cell_hides_no_solution(self):
        cell = ('B', 9, 1, 5)
        ledger = self.rows(9, cell, surv('EMPTY', q=(5, 2)))
        good, bad = recheck(surv('EMPTY', q=(5, 2)), cell), recheck(surv('FOUND', q=(5, 99)), cell)
        odd = dict(bad, t='09', key='B|09|1|5|5,99')
        for rechecks in ([good, odd], [odd, good]):
            with self.assertRaisesRegex(SystemExit, 'whole numbers'):
                certify_rows.load_recert(rechecks)
            answers = {r['key']: r['status'] for r in rechecks}             # and if one got that far
            yes, no = certify_rows.certify(ledger, answers, [9])
            self.assertEqual((yes, no[0]['unmatched_recheck_cells']), ([], ['B_9_d1_L5']))
        self.assertEqual(len(certify_rows.certify(ledger, certify_rows.load_recert([good]), [9])[0]), 1)
        with self.assertRaisesRegex(SystemExit, 'whole numbers'):
            certify_rows.certify(ledger + [dict(ledger[0], t='09')], {}, [9])

    def test_the_guard_reports_a_recheck_status_in_the_ledger(self):
        for s in ({'Q': list(Q_CAND), 'status': 'EMPTY'}, dict(EMPTY, status='FOUND'), dict(EMPTY, status=None)):
            self.assertTrue(any('recheck field' in p for p in check_survivors.check_row(row(s))[0]))


class Bucket:
    """An in-memory S3 client. fail(key) may raise or change what a read of that object gives."""

    def __init__(self):
        self.objs, self.reads, self.fail = {}, [], lambda key, body: body

    def _get(self, key):
        import s3_queue
        if key not in self.objs:
            e = s3_queue.ClientError({'Error': {'Code': 'NoSuchKey'}}, 'GetObject')
            e.response = {'Error': {'Code': 'NoSuchKey'}}
            raise e
        return self.objs[key]

    def get_object(self, Bucket, Key):
        self.reads.append(Key)
        body = self.fail(Key, self._get(Key))
        return {'Body': io.BytesIO(body), 'ETag': str(hash(self.objs[Key]))}

    def head_object(self, Bucket, Key):
        return {'ETag': str(hash(self._get(Key)))}

    def put_object(self, Bucket, Key, Body, IfNoneMatch=None, IfMatch=None, **kw):
        import s3_queue
        if (IfNoneMatch and Key in self.objs) or (IfMatch and IfMatch != str(hash(self.objs.get(Key)))):
            raise s3_queue.ClientError({'Error': {'Code': 'PreconditionFailed'}}, 'PutObject')
        self.objs[Key] = bytes(Body)

    def delete_object(self, Bucket, Key):
        self.objs.pop(Key, None)

    def list_objects_v2(self, Bucket, Prefix='', **kw):
        return {'Contents': [{'Key': k, 'LastModified': None} for k in sorted(self.objs) if k.startswith(Prefix)]}


class Claims(Files):
    """ASTRA's fifth review, items 1 to 3: the last owner of a cell left a solution or a hold in the metadata of its
    checkpoint, and this node, which has the cell finished as EMPTY, claims it. The real worker, queue and sync."""
    B0 = ('B', 10, 0, 4)
    META = 'q/ckpt/B_10_d0_L4.json'

    def setUp(self):
        super().setUp()
        import ckpt_sync
        import s3_queue
        self.bucket = Bucket()
        real = s3_queue.S3WorkQueue
        self.queue = lambda uri, **kw: real(uri, client=self.bucket, **kw)
        p = mock.patch.object(q_search, 'CKPT_DIR', None)
        p.start()
        self.addCleanup(p.stop)
        self.select('')
        self.sync = ckpt_sync.CheckpointSync(self.queue('s3://b/q'), q_search, host='a')

    def state(self, nodes, s, complete):
        with contextlib.redirect_stdout(io.StringIO()):
            state = q_search.load_or_init_split(*self.B0)
            q_search._append_survivors(state, [s])
            state.update(nodes_total=nodes, Q_count=1)
            if complete:
                state.update(queue=[], complete=True)
            q_search._save_split(state)

    def first_owner(self, s, nodes=1):
        """A node saves one survivor of the cell, unfinished, and sends it. The next node's empty disk is then in place."""
        self.bucket.objs.clear()
        self.bucket.fail = lambda key, body: body
        q_search.CKPT_DIR = tempfile.mkdtemp(dir=self.d)
        self.state(nodes, dict(s, Q=ROWS[0]), False)
        self.assertEqual(self.sync.push(self.B0), 'pushed')
        q_search.CKPT_DIR = tempfile.mkdtemp(dir=self.d)

    def cache(self, *lines):
        with open(q_search._qcache_path(10, 4, q_search.ceiling(*self.B0, trace_k=2), mode='A1B0', trace_k=2), 'w') as f:
            f.writelines(' '.join(map(str, q)) + '\n' for q in lines)

    def paused_check(self, strong):
        """This node filters the finished A1 twin's two cached lines, saves an answer for the first and stops there."""
        self.cache(*ROWS[:2])
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(q_search, '_filter_from', self.one_line([strong])):
            self.assertEqual(q_search.process_one_subtask(*self.B0)[0], 'paused')

    @staticmethod
    def one_line(*found):
        """A _filter_from that is stopped after one line each time; its n-th call finds found[n]."""
        found = list(found)

        def step(*a, start, after_line, **kw):
            new, stats = [dict(s, Q=ROWS[0]) for s in found.pop(0)], {'prefilter_rejected': 0, 'mod2_rejected': 0, 'exact_checked': 1}
            after_line(start + 1, new, stats)
            return new, stats, start + 1
        return step

    def sent(self):
        """The decisions listed in the metadata in the store."""
        return [evidence.decision(s) for s in json.loads(self.bucket.objs[self.META]).get('kept', [])]

    def run_worker(self, strong, cache=False, fail=None, kept_error=0, between=None):
        """(exit code, the stored survivors or None, output). between: what the owner after the first one does; the
        first one then saves EMPTY at 900 nodes."""
        if between:
            self.first_owner(EMPTY, 900)
            with contextlib.redirect_stdout(io.StringIO()):
                between()
        else:
            self.first_owner(strong)
        q_search.CKPT_DIR = tempfile.mkdtemp(dir=self.d)
        self.state(2, surv('EMPTY', q=ROWS[0]), True)
        self.before = dict(self.bucket.objs)
        self.bucket.fail = fail or self.bucket.fail
        self.bucket.reads.clear()
        if cache:
            self.cache()
        code, out = self.work(kept_error)
        done = self.bucket.objs.get('q/done/B_10_d0_L4.json')
        results = os.path.join(q_search.CKPT_DIR, 'r.jsonl')
        if os.path.exists(results):
            with open(results) as f:
                self.assertEqual([json.loads(x) for x in f], [json.loads(done)] if done else [])
        return code, [evidence.decision(s) for s in json.loads(done)['survivors']] if done else None, out

    def work(self, kept_error=0, args=(), more=(), **env):
        """(exit code, output) of the real worker on this node's disk, with B0 its only cell, or that and `more`."""
        import importlib.util
        import multiprocessing
        import reconcile
        import s3_queue
        import stage1
        ckpt = q_search.CKPT_DIR
        before = multiprocessing.get_start_method(allow_none=True)
        multiprocessing.set_start_method('fork', force=True)        # its child process has what the test replaced
        self.addCleanup(multiprocessing.set_start_method, before, force=True)
        spec = importlib.util.spec_from_file_location('worker_claims', os.path.join(PIPE, 'worker.py'))
        worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(worker)
        sys.modules[spec.name] = worker
        self.addCleanup(sys.modules.pop, spec.name, None)
        worker.PULL_RETRY_SEC = (0, 0)
        skip = [[c, 10, d, L] for c in 'AB' for d in (0, 1) for L in range(2, 61) if (c, 10, d, L) not in (self.B0, *more)]
        excl = self.file('exclusions.json', [{'version': 1, 'trace_k': 2, 'exclude': skip}])
        self.cap = lambda: self.file('exclusions.json', [{'version': 2, 'trace_k': 2, 'exclude': skip + [list(self.B0)]}])
        results = os.path.join(ckpt, 'r.jsonl')
        real, left, kept = open, [kept_error], q_search._kept_path(*self.B0)

        def flaky(p, *a, **k):
            if isinstance(p, str) and p == kept and left[0]:
                left[0] -= 1
                raise OSError(errno.EIO, 'Input/output error', p)
            return real(p, *a, **k)
        out, code = io.StringIO(), 0
        env = dict(PISOT_EXCLUSIONS=excl, PISOT_RECERTIFY='0', PISOT_SHADOW_LEDGER='0', PISOT_HELD_WAIT_SEC='0.1', **env)
        argv = ['worker.py', '--t-min', '10', '--t-max', '10', '--caps-mode', 'certified', '--workers', '1',
                '--results-file', results, '--s3-queue', 's3://b/q', *args]
        with mock.patch.object(sys, 'argv', argv), mock.patch.dict(os.environ, env), \
                mock.patch.object(s3_queue, 'S3WorkQueue', self.queue), \
                mock.patch.object(reconcile.Poll.__init__, '__defaults__', (0,)), mock.patch.object(q_search, 'open', flaky, create=True), \
                mock.patch.object(stage1, 'PROGRESS', os.path.join(ckpt, 'progress.txt')), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                worker.main()
            except SystemExit as e:
                code = e.code
        return code, out.getvalue()

    def test_the_answer_of_the_last_owner_is_taken_over(self):
        for strong, want in ((FOUND, 'FOUND'), (HELD, 'UNRESOLVED')):
            for kw in ({}, {'cache': True}, {'kept_error': 1}, {'kept_error': 1, 'cache': True}):
                with self.subTest(want, **kw):
                    code, got, out = self.run_worker(strong, **kw)
                    self.assertEqual((code, got), (0, [want]), out)
                    self.assertIn(self.META, self.bucket.reads)
                    if kw.get('cache'):
                        self.assertNotIn(self.META.replace('.json', '.tar.gz'), self.bucket.reads)

    def test_a_cell_whose_last_answers_cannot_be_read_is_not_stored(self):
        def times_out(key, body):
            if key == self.META:
                raise TimeoutError('read timed out')
            return body

        def cut(key, body):
            return body[:-5] if key == self.META else body
        for strong in (FOUND, HELD):
            for kw in ({'fail': times_out}, {'fail': cut}, {'fail': times_out, 'cache': True}, {'kept_error': 99}):
                with self.subTest(evidence.decision(strong), **kw):
                    code, got, out = self.run_worker(strong, **kw)
                    self.assertEqual((code, got), (79, None), out)
                    self.assertIn('the answers saved by its last owner cannot be read', out)
                    self.assertNotIn('3 ', out.split('QUARANTINED', 1)[1].split('\n')[0])
                    self.assertEqual({k: self.bucket.objs[k] for k in self.before}, self.before)

    def unchanged_but_for_the_answers(self, before):
        tar = self.META.replace('.json', '.tar.gz')
        self.assertEqual(self.bucket.objs[tar], before[tar])
        old, new = (json.loads(o[self.META]) for o in (before, self.bucket.objs))
        new.pop('kept')
        self.assertEqual(new, old)

    def test_an_owner_behind_the_copy_hands_its_answer_to_the_next_one(self):
        """The sixth review: A saves EMPTY at 900 nodes, B saves a stronger answer with less progress, C finishes."""
        def interrupted_cache_check():
            self.sync.import_evidence(self.B0)
            self.paused_check(strong)

        def fresh_start_after_a_bad_body():
            body = self.bucket.objs[self.META.replace('.json', '.tar.gz')]
            self.bucket.fail = lambda key, b: b[:-9] if b == body else b
            self.assertEqual(self.sync.pull_if_further(self.B0), 'bad_blob')
            self.bucket.fail = lambda key, b: b
            self.state(10, dict(strong, Q=ROWS[0]), False)

        def b(save):
            before = dict(self.bucket.objs)
            save()
            for _ in range(2):
                self.assertEqual(self.sync.push(self.B0), 'remote_ahead')
                self.unchanged_but_for_the_answers(before)
        for engine, strong, want in (('', FOUND, 'FOUND'), ('fast', HELD, 'UNRESOLVED')):
            self.select(engine)
            for save in (interrupted_cache_check, fresh_start_after_a_bad_body):
                for cache in (False, True):
                    with self.subTest(want, save=save.__name__, cache=cache):
                        code, got, out = self.run_worker(strong, cache=cache, between=lambda: b(save))
                        self.assertEqual((code, got), (0, [want]), out)

    def test_a_cell_set_aside_or_dropped_sends_its_answers(self):
        """Its lease is given back, so another node may claim it."""
        def fails(*a, **kw):
            raise ValueError('made to fail')

        def capped(key, body):
            if key == self.META:
                self.cap()
            return body
        for strong, want in ((FOUND, 'FOUND'), (HELD, 'UNRESOLVED')):
            for how in ('set aside', 'dropped'):
                with self.subTest(want, how=how):
                    self.first_owner(EMPTY, 900)
                    before = dict(self.bucket.objs)
                    self.paused_check(strong)
                    self.bucket.fail = capped if how == 'dropped' else self.bucket.fail
                    with mock.patch.object(q_search, 'process_one_subtask', fails):
                        code, out = self.work()
                    self.assertEqual(code, 79 if how == 'set aside' else 0, out)
                    self.assertIn('3 errors in a row' if how == 'set aside' else "'capped'", out)
                    self.assertNotIn('q/done/B_10_d0_L4.json', self.bucket.objs)
                    self.assertEqual(self.sent(), [want], out)
                    self.unchanged_but_for_the_answers(before)

    def test_an_older_upload_still_running_does_not_undo_the_last_one(self):
        import threading
        import time
        real, late = self.bucket.put_object, []

        def slow(Key, **kw):
            if Key == self.META and threading.current_thread() is not threading.main_thread() and not late:
                late.append(Key)
                time.sleep(3)
            return real(Key=Key, **kw)

        q_search.CKPT_DIR = tempfile.mkdtemp(dir=self.d)
        self.cache(*ROWS[:3])
        with mock.patch.object(self.bucket, 'put_object', slow), \
                mock.patch.object(q_search, '_filter_from', self.one_line([], [FOUND])):
            code, out = self.work(args=('--max-subtasks', '2'), PISOT_CKPT_SYNC_SEC='0')
        self.assertEqual((code, len(late)), (0, 1), out)
        self.assertEqual(self.sent(), ['FOUND'], out)

    @contextlib.contextmanager
    def first_upload_held(self, limit):
        """The first write of the metadata waits until another one is stored, or `limit` seconds. Gives the list of
        finished writes: (object, the decisions in it or None)."""
        import threading
        real, held, passed, done = self.bucket.put_object, [], threading.Event(), []

        def put(Key, Body, **kw):
            first = Key == self.META and not held
            if first:
                held.append(Key)
                passed.wait(limit)
            real(Key=Key, Body=Body, **kw)
            done.append((Key, [evidence.decision(s) for s in json.loads(Body).get('kept', [])] if Key == self.META else None))
            if Key == self.META and not first:
                passed.set()
        with mock.patch.object(self.bucket, 'put_object', put):
            yield done

    @contextlib.contextmanager
    def first_upload_starts_late(self, limit):
        """The first push begins only when another one has ended, or after `limit` seconds. Gives first_upload_held's list."""
        import ckpt_sync
        import threading
        real, held, passed = ckpt_sync.CheckpointSync.push, [], threading.Event()

        def push(sync, key, snap=None):
            if held:
                try:
                    return real(sync, key, snap)
                finally:
                    passed.set()
            held.append(key)
            passed.wait(limit)
            return real(sync, key, snap)
        with mock.patch.object(ckpt_sync.CheckpointSync, 'push', push), self.first_upload_held(0) as done:
            yield done

    def next_owner(self):
        """What a node that has the cell finished as EMPTY stores for it."""
        q_search.CKPT_DIR = tempfile.mkdtemp(dir=self.d)
        self.state(2, surv('EMPTY', q=ROWS[0]), True)
        code, out = self.work()
        self.assertEqual(code, 0, out)
        return [evidence.decision(s) for s in json.loads(self.bucket.objs['q/done/B_10_d0_L4.json'])['survivors']]

    def after_the_last_answer(self, done, want):
        """The metadata was last written with the answer in it, and only then was the lease given back."""
        keys = [k for k, _ in done]
        last = len(keys) - 1 - keys[::-1].index(self.META)
        self.assertEqual(done[last][1], [want], done)
        self.assertIn('q/claims/B_10_d0_L4.json', keys[last:])
        self.assertNotIn('q/claims/B_10_d0_L4.json', keys[1:last])

    def test_a_cell_dropped_while_an_upload_runs_keeps_its_answer(self):
        """The seventh review: a certificate covers the cell while its periodic upload is under way."""
        for (engine, strong, want), slow in itertools.product((('', FOUND, 'FOUND'), ('fast', HELD, 'UNRESOLVED')),
                                                              (self.first_upload_held, self.first_upload_starts_late)):
            with self.subTest(want, slow=slow.__name__):
                self.select(engine)
                self.bucket.objs.clear()
                q_search.CKPT_DIR = tempfile.mkdtemp(dir=self.d)
                self.cache(*ROWS[:3])
                step, lines = self.one_line([], [strong], []), []

                def capped_on_the_second(*a, **kw):
                    lines.append(1)                     # in the worker's one child process
                    if len(lines) == 2:
                        self.cap()
                    return step(*a, **kw)
                with slow(2) as done, mock.patch.object(q_search, '_filter_from', capped_on_the_second):
                    code, out = self.work(PISOT_CKPT_SYNC_SEC='0')
                self.assertEqual(code, 0, out)
                self.assertIn("'capped'", out)
                self.after_the_last_answer(done, want)
                self.assertEqual((self.sent(), self.next_owner()), ([want], [want]))

    def test_a_stop_waits_for_an_upload_that_takes_longer_than_a_minute(self):
        import concurrent.futures as cf
        real = cf.wait

        def fast_clock(fs, timeout=None, **kw):
            return real(fs, timeout=0.2 if timeout == 60 else timeout, **kw)
        q_search.CKPT_DIR = tempfile.mkdtemp(dir=self.d)
        self.cache(*ROWS[:3])
        with self.first_upload_held(3) as done, mock.patch.object(cf, 'wait', fast_clock), \
                mock.patch.object(q_search, '_filter_from', self.one_line([], [FOUND])):
            code, out = self.work(args=('--max-subtasks', '2'), PISOT_CKPT_SYNC_SEC='0')
        self.assertEqual(code, 0, out)
        self.assertEqual((self.sent(), self.next_owner()), (['FOUND'], ['FOUND']))
        self.after_the_last_answer(done, 'FOUND')
        self.assertIn('an upload of B_10_d0_L4 is still running; its lease is kept', out)

    def test_a_reserved_cell_is_handed_over_with_its_answers(self):
        """The seventh review: the lease of B0 is taken with that of its A1 twin, and given back before B0 ever ran."""
        a1 = ('A', 10, 1, 4)
        for strong, want in ((FOUND, 'FOUND'), (HELD, 'UNRESOLVED')):
            with self.subTest(want):
                self.first_owner(EMPTY, 900)
                before = dict(self.bucket.objs)
                self.paused_check(strong)               # by a worker that was killed before it could send it
                with mock.patch.object(q_search, '_filter_from', self.one_line([])):
                    code, out = self.work(args=('--window', '1', '--max-subtasks', '1'), more=(a1,))
                self.assertEqual(code, 0, out)
                self.assertEqual(json.loads(self.bucket.objs['q/claims/B_10_d0_L4.json'])['ts'], 0)
                self.assertEqual(self.sent(), [want], out)
                self.unchanged_but_for_the_answers(before)
                self.assertEqual(self.next_owner(), [want])


class PortableCheckpoints(Files):
    """Review item 7, cluster/ckpt_sync.py: another node's copy may replace the checkpoint, not the evidence."""

    def setUp(self):
        super().setUp()
        self.blobs = {}
        p = mock.patch.object(q_search, 'CKPT_DIR', None)
        p.start()
        self.addCleanup(p.stop)
        q = contextlib.redirect_stdout(io.StringIO())
        q.__enter__()
        self.addCleanup(q.__exit__, None, None, None)

    def node(self, name, engine=''):
        """This process as another node: its own disk, the shared store and its own setting."""
        import ckpt_sync
        self.select(engine)
        q_search.CKPT_DIR = os.path.join(self.d, name)
        store = mock.Mock(get_blob=self.blobs.get, read_blob=self.blobs.get, put_blob=lambda n, b, *a: self.blobs.update({n: b}) or True)
        return ckpt_sync.CheckpointSync(store, q_search, host=name)

    def write(self, nodes, *survivors):
        state = q_search.load_or_init_split(*CELL)
        q_search._append_survivors(state, list(survivors))
        state['nodes_total'] = nodes
        q_search._save_split(state)

    def result(self):
        return [s.get('lll_method') for s in q_search.split_result(q_search.load_or_init_split(*CELL))['survivors']]

    held = dict(HELD, Q=ROWS[0])
    empty = surv('EMPTY', q=ROWS[0])

    def test_a_pull_keeps_the_local_hold(self):
        sync = self.node('b')
        self.write(2, self.empty)
        self.assertEqual(sync.push(CELL), 'pushed')
        sync = self.node('a')
        self.write(1, self.held)
        self.assertEqual(sync.pull_if_further(CELL), 'pulled')
        self.assertEqual(self.result(), ['astra_unresolved'])

    def test_a_copy_of_the_other_walk_is_not_resumed_or_overwritten_and_its_hold_is_kept(self):
        sync = self.node('a', 'fast')
        self.write(5, self.held)
        self.assertEqual(sync.push(CELL), 'pushed')
        sync = self.node('b')
        self.assertEqual(sync.pull_if_further(CELL), 'incompatible')
        self.write(2, self.empty)
        self.assertEqual(self.result(), ['astra_unresolved'])
        self.assertEqual(sync.push(CELL), 'remote_ahead')
        self.write(9)
        self.assertEqual(sync.push(CELL), 'pushed')             # further now: it replaces the copy, not the hold
        sync = self.node('c')
        self.assertEqual(sync.pull_if_further(CELL), 'pulled')
        self.assertEqual(self.result(), ['astra_unresolved'])

    def test_a_push_behind_a_further_copy_adds_its_answers_and_nothing_else(self):
        for engine, strong in (('', dict(FOUND, Q=ROWS[0])), ('fast', self.held)):
            with self.subTest(engine):
                self.blobs.clear()
                sync = self.node('a' + engine, engine)
                self.write(900, self.empty)
                self.assertEqual(sync.push(CELL), 'pushed')
                before = dict(self.blobs)
                meta = 'ckpt/' + sync._meta_name(CELL).split('/')[-1]
                sync = self.node('b' + engine, engine)
                self.write(10, self.empty)
                self.assertEqual((sync.push(CELL), self.blobs), ('remote_ahead', before))   # nothing to add
                self.write(10, strong)
                real, sync.q.put_blob = sync.q.put_blob, lambda *a: False
                self.assertEqual((sync.push(CELL), self.blobs), ('failed', before))
                sync.q.put_blob = real
                self.assertEqual(sync.push(CELL), 'remote_ahead')
                got = json.loads(self.blobs[meta])
                self.assertEqual([evidence.decision(s) for s in got.pop('kept')], [evidence.decision(strong)])
                self.assertEqual(got, json.loads(before[meta]))
                self.assertEqual({**self.blobs, meta: 0}, {**before, meta: 0})
                once = self.blobs[meta]
                self.assertEqual((sync.push(CELL), self.blobs[meta]), ('remote_ahead', once))
                sync = self.node('c' + engine, engine)
                self.assertEqual(sync.pull_if_further(CELL), 'pulled')
                self.assertEqual(q_search.load_or_init_split(*CELL)['nodes_total'], 900)
                self.assertEqual(self.result(), [strong['lll_method']])

    def test_pushes_of_one_cell_take_turns(self):
        """An older push that has read the metadata and is slow to write must not undo a newer one."""
        import threading
        sync = self.node('a')
        self.write(1, self.empty)
        old = sync.snapshot(CELL)
        self.write(1, self.held)
        new = sync.snapshot(CELL)
        real, reading, second = sync.q.put_blob, threading.Event(), threading.Event()

        def put(name, body, *a):
            if name.endswith('.json') and not reading.is_set():
                reading.set()
                second.wait(1)
            return real(name, body, *a)
        sync.q.put_blob = put
        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(sync.push, CELL, old)
            self.assertTrue(reading.wait(10))
            later = pool.submit(sync.push, CELL, new)
            later.add_done_callback(lambda f: second.set())
            self.assertEqual((first.result(), later.result()), ('pushed', 'pushed'))
        self.assertEqual([evidence.decision(s) for s in sync.remote_meta(CELL)['kept']], ['UNRESOLVED'])

    def test_answers_are_sent_when_there_is_no_checkpoint_to_send(self):
        """The saved split is gone or shorter than its count, so the checkpoint itself is never sent."""
        for further in (True, False):
            with self.subTest(further=further):
                self.blobs.clear()
                if further:
                    sync = self.node('a1')
                    self.write(5, self.empty)
                    self.assertEqual(sync.push(CELL), 'pushed')
                before = dict(self.blobs)
                sync = self.node(f'b{further}')
                self.assertEqual((sync.push(CELL), self.blobs), ('nothing', before))
                self.write(9, self.held, self.empty)
                p = q_search._surv_path(*CELL)
                with open(p) as f:
                    first = f.readline()
                with open(p, 'w') as f:
                    f.write(first)
                self.assertIsNone(sync.snapshot(CELL))
                self.assertEqual(sync.push(CELL), 'answers_only')
                self.assertEqual({k: v for k, v in self.blobs.items() if k.endswith('.gz')},
                                 {k: v for k, v in before.items() if k.endswith('.gz')})
                sync = self.node(f'c{further}')
                self.assertEqual(sync.pull_if_further(CELL), 'pulled' if further else 'answers_only')
                self.write(1, self.empty)
                self.assertEqual(set(self.result()), {'astra_unresolved'})
                self.write(9)
                self.assertEqual(sync.push(CELL), 'pushed')
                self.assertEqual(len(sync.remote_meta(CELL)['kept']), 1)

    def test_a_copy_of_another_trace_is_not_given_these_answers(self):
        sync = self.node('a')
        self.write(5, self.empty)
        self.assertEqual(sync.push(CELL), 'pushed')
        before = dict(self.blobs)
        sync = self.node('b')
        sync.trace_k = 1
        q_search.keep_evidence(*CELL, [self.held])
        self.assertEqual((sync.push(CELL), self.blobs), ('failed', before))

    def test_evidence_of_another_trace_is_not_taken(self):
        """Both traces of a cell have the same name in the store."""
        sync = self.node('a')
        sync.trace_k = 1
        state = q_search.load_or_init_split(*CELL)
        state['trace_k'] = 1
        q_search._append_survivors(state, [dict(FOUND, Q=ROWS[0])])
        q_search._save_split(state)
        self.assertEqual(sync.push(CELL), 'pushed')
        meta = sync.remote_meta(CELL)
        self.assertEqual((meta['trace_k'], len(meta['kept'])), (1, 1))
        sync = self.node('b')
        self.assertEqual(sync.pull_if_further(CELL), 'incompatible')
        self.write(1, self.empty)

        def statuses():
            return [s['lll_status'] for s in q_search.split_result(q_search.load_or_init_split(*CELL))['survivors']]
        self.assertEqual(statuses(), ['EMPTY'])
        self.assertEqual(sync.push(CELL), 'pushed')
        self.assertEqual(statuses(), ['EMPTY'])
        self.assertNotIn('kept', sync.remote_meta(CELL))

    def test_the_reference_walks_metadata_is_as_before(self):
        sync = self.node('a')
        self.write(1, self.empty)
        meta = sync.snapshot(CELL)[1]
        self.assertEqual(set(meta), {'task', 'host', 'ts', 'complete', 'nodes_total', 'subtasks_done', 'queue_len', 'surv_count',
                                     'enum_version', 'trace_k', 'mode', 'sha256', 'bytes'})


class TheRule(unittest.TestCase):
    def test_priority(self):
        for some in itertools.product((FOUND, HELD, EMPTY, OPEN), repeat=2):
            names = [evidence.decision(s) for s in some]
            self.assertEqual(names, [evidence.decision(recheck(s), recheck=True) for s in some])
            self.assertEqual(evidence.combine(names), next(n for n in ('FOUND', 'UNRESOLVED', 'EMPTY', 'OPEN') if n in names))

    def test_the_reader_says_which_fields_count(self):
        """An answer in the other kind's field never makes an EMPTY, and a FOUND there is not lost."""
        q = {'Q': list(Q_CAND)}
        for rec, ledger, again in ((dict(q, status='EMPTY'), 'OPEN', 'EMPTY'), (dict(q, lll_status='EMPTY'), 'EMPTY', 'OPEN'),
                                   (dict(q, status='FOUND', lll_status='EMPTY'), 'FOUND', 'FOUND'),
                                   (dict(q, status='EMPTY', lll_status='FOUND'), 'FOUND', 'FOUND'),
                                   (dict(q, status='EMPTY', lll_status='BUDGET_EXCEEDED'), 'OPEN', 'OPEN'),
                                   (dict(q, status=None, lll_status='EMPTY'), 'OPEN', 'OPEN'),
                                   (dict(q, status='EMPTY', lll_status=None), 'OPEN', 'OPEN'),
                                   (dict(q, status='EMPTY', lll_status='EMPTY'), 'EMPTY', 'EMPTY'),
                                   (dict(q, status='EMPTY', lll_status='EMPTY', method='astra_unresolved'), 'UNRESOLVED', 'UNRESOLVED')):
            self.assertEqual((evidence.decision(rec), evidence.decision(rec, recheck=True)), (ledger, again), rec)

    def test_the_solver_uses_the_same_name(self):
        self.assertEqual(evidence.HELD_METHOD, pisot_solver.ASTRA_UNRESOLVED)


if __name__ == '__main__':
    unittest.main()
