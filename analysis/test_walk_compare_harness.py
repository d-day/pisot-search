"""What a full comparison of the two Astra walks needs from the checker run:
python3 -m unittest discover -s analysis -p test_walk_compare_harness.py

* check_run.load_survivors reads survivors.csv.gz, takes easy or hard rows, and one part of n.
* A line's own "k" reaches the verifier, the output, a resumed run and compare_walk_runs.py.
* check_run.Run closes a cell exactly when the rescan it replaced did, without the rescan.
* make_walk_manifests.py lists the same rows on its own, and refuses a population that does not add up.
"""
import contextlib
import csv
import gzip
import io
import json
import os
import random
import signal
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BUDGETS = os.path.join(HERE, 'survivor_budgets')
for p in (BUDGETS, os.path.join(HERE, 'astra'), os.path.join(REPO, 'muse-resume', 'pipeline')):
    if p not in sys.path:
        sys.path.insert(0, p)
import check_item  # noqa: E402
import check_run  # noqa: E402
import compare_walk_runs as cw  # noqa: E402
import make_walk_controls as mc  # noqa: E402
import make_walk_manifests as mm  # noqa: E402
import planted_check  # noqa: E402

REAL = os.path.join(HERE, 'survivor_stats', 'data', 'survivors.csv.gz')
HARD = os.path.join(BUDGETS, 'recert_results_2026-12-22.jsonl')
SAMPLE = os.path.join(BUDGETS, 'easy_sample_2026-12-26.jsonl')


def key(it):
    return it['case'], it['t'], it['delta'], it['L'], tuple(it['Q'])


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name

    def jsonl(self, rows, name='s.jsonl'):
        path = os.path.join(self.d, name)
        with open(path, 'w') as f:
            f.writelines(json.dumps(r) + '\n' for r in rows)
        return path

    def csv(self, rows, name='s.csv.gz'):
        """rows: (case, t, delta, L, Q, tier). The columns are out of order and some are not used."""
        path = os.path.join(self.d, name)
        with gzip.open(path, 'wt', encoding='utf-8', newline='') as f:
            w = csv.writer(f)
            w.writerow(['tier', 'tier_name', 'case', 'L', 't', 'delta', 'Q', 'inline_status'])
            for case, t, delta, L, Q, tier in rows:
                w.writerow([tier, 'T \u2264', case, L, t, delta, ' '.join(map(str, Q)),
                            'BUDGET_EXCEEDED' if tier else 'EMPTY'])
        return path


def population(n=103):
    """n rows in an order load_survivors does not use (t falls), every tenth one hard."""
    return [('AB'[i % 2], 13 - i % 3, 1, 3, (3, -i, 5), (i % 10 == 0) * (1 + i % 3)) for i in range(n)]


class Population(Folder):
    def test_a_csv_gives_the_survivors_and_what_is_known(self):
        rows = population()
        items = check_run.load_survivors(self.csv(rows))
        self.assertEqual({key(i): i['known'] for i in items}, {r[:5]: None if r[5] else 'EMPTY' for r in rows})
        self.assertEqual([i['t'] for i in items], sorted(i['t'] for i in items))
        self.assertTrue(all(type(c) is int for i in items for c in i['Q']))

    def test_easy_is_tier_0_and_hard_is_the_rest(self):
        rows = population()
        path = self.csv(rows)
        for tier, want in (('easy', {r[:5] for r in rows if not r[5]}), ('hard', {r[:5] for r in rows if r[5]})):
            self.assertEqual({key(i) for i in check_run.load_survivors(path, tier=tier)}, want)

    def test_a_tier_of_a_jsonl_file_is_refused_not_ignored(self):
        with self.assertRaises(SystemExit) as e:
            check_run.load_survivors(SAMPLE, tier='easy')
        self.assertIn('PISOT_TEST_SURVIVORS_TIER', str(e.exception))

    def test_parts_are_every_nth_row_in_file_order_disjoint_and_complete(self):
        rows = population()
        path = self.csv(rows)
        easy = [r[:5] for r in rows if not r[5]]
        for n in (1, 2, 4, 7, 99):
            parts = [[key(i) for i in check_run.load_survivors(path, tier='easy', part=(i, n))] for i in range(1, n + 1)]
            for i, got in enumerate(parts):
                self.assertEqual(set(got), set(easy[i::n]))
            self.assertEqual(sorted(k for p in parts for k in p), sorted(easy))

    def test_a_part_does_not_depend_on_the_lines_searched_and_repeats_count_once(self):
        rows = [{'case': c, 't': t, 'delta': d, 'L': L, 'Q': Q} for c, t, d, L, Q, _ in population(40)]
        path = self.jsonl(rows[:9] + rows)                 # the first nine are listed twice
        whole = check_run.load_survivors(path, part=(2, 4))
        self.assertEqual({key(i) for i in whole}, {key(dict(r, Q=tuple(r['Q']))) for r in rows[1::4]})
        self.assertEqual(check_run.load_survivors(path, t_min=12, t_max=12, part=(2, 4)),
                         [i for i in whole if i['t'] == 12])

    def test_settings(self):
        choice = check_run.survivor_choice_from
        self.assertEqual(choice({}), ('all', None))
        self.assertEqual(choice({'PISOT_TEST_SURVIVORS_TIER': 'easy', 'PISOT_TEST_SURVIVORS_PART': '4/4'}), ('easy', (4, 4)))
        for name, bad in (('TIER', 'medium'), ('PART', '5/4'), ('PART', '0/4'), ('PART', '1'), ('PART', '1/100'),
                          ('PART', '1/4/4'), ('PART', '-1/4')):
            with self.subTest(bad=bad), self.assertRaises(SystemExit) as e:
                choice({'PISOT_TEST_SURVIVORS_' + name: bad})
            self.assertIn('PISOT_TEST_SURVIVORS_' + name, str(e.exception))

    def test_a_batch_job_cuts_the_same_part_into_items(self):
        self.csv(population(), 's.csv.gz')
        out = io.StringIO()
        env = {'PISOT_TEST_SURVIVORS_TIER': 'easy', 'PISOT_TEST_SURVIVORS_PART': '2/4'}
        with mock.patch.object(check_item, 'REPO', self.d), mock.patch.dict(os.environ, env), \
                contextlib.redirect_stdout(out):
            check_item.main(['make-items', 's.csv.gz', '--per-item', '10'])
        items = [json.loads(line)['payload'] for line in out.getvalue().splitlines()]
        want = check_run.load_survivors(os.path.join(self.d, 's.csv.gz'), tier='easy', part=(2, 4))
        done = []
        for n, payload in enumerate(items):
            f = self.jsonl([payload], f'item{n}.json')
            with contextlib.redirect_stdout(io.StringIO()):         # no settings here: the item itself says the part
                rc = check_item.run_item(f, os.path.join(self.d, f'o{n}'), 1, env={}, repo=self.d,
                                         serial=lambda i, it: done.append(key(it)) or {'status': 'EMPTY', 'sec': 0})
            self.assertEqual(rc, 0)
        self.assertEqual(done, [key(i) for i in want])


class OldRun(check_run.Run):
    """close_if_done as it was: look at every survivor of the cell each time."""

    def close_if_done(self, cell):
        if cell not in self.finished and all(i in self.answer for i in self.cells[cell]):
            self.left[cell] = 0
            super().close_if_done(cell)


class Events:
    def __init__(self):
        self.seen = []

    def emit(self, event, **kw):
        self.seen.append((event, sorted(kw.items())))


def answer(i):
    r = random.Random(i)
    return {'status': r.choice(('EMPTY', 'EMPTY', 'EMPTY', 'FOUND', 'BUDGET_EXCEEDED', 'ERROR')),
            'sec': r.randint(1, 999) / 1000, 'stage_sec': {'walk': 0.5, **({'lll': 1.5} if i % 3 == 0 else {})}}


class ClosingCells(Folder):
    def drive(self, cls, items, order, cut, name):
        """Finish the survivors in `order`, with a stop and a resume after `cut`: all files, events and totals."""
        d = os.path.join(self.d, name)
        os.makedirs(os.path.join(d, 'ckpt'))
        events, log = Events(), []
        for part in (order[:cut], order[cut:]):
            run = cls(d, [dict(i) for i in items], events)
            for cell in run.cells:
                run.close_if_done(cell)
            for n, i in enumerate(part):
                run.open_cell(check_run.cell_of(items[i]))
                run.enter(i, 'walk')
                run.finish(i, answer(i))
                log.append(sorted(run.finished))
                if n % 50 == 0:
                    run.write()
                    log.append((run.totals(), sorted(os.listdir(os.path.join(d, 'ckpt')))))
            run.write()
        files = {}
        for name in ('survivors.jsonl', 'results.jsonl', 'stages.json'):
            with open(os.path.join(d, name)) as f:
                files[name] = f.read()
        self.assertEqual(os.listdir(os.path.join(d, 'ckpt')), [])
        self.assertEqual(len(files['results.jsonl'].splitlines()), len({check_run.cell_of(i) for i in items}))
        return files, events.seen, log

    def test_same_files_events_and_moments_as_the_rescan(self):
        synthetic = [{'case': 'B', 't': 13, 'delta': 1, 'L': 2 + i % 3, 'Q': [2 + i % 3, -i], 'known': None}
                     for i in range(300)]
        for name, items in (('synthetic', synthetic), ('real', check_run.load_survivors(SAMPLE, per_cell=12))):
            order = list(range(len(items)))
            random.Random(5).shuffle(order)
            for cut in (0, len(order) // 3, len(order)):
                with self.subTest(name=name, cut=cut):
                    self.assertEqual(self.drive(check_run.Run, items, order, cut, f'new-{name}-{cut}'),
                                     self.drive(OldRun, items, order, cut, f'old-{name}-{cut}'))

    def test_a_survivor_finished_twice_does_not_close_its_cell_early(self):
        items = [{'case': 'A', 't': 12, 'delta': 0, 'L': 2, 'Q': [2, i], 'known': None} for i in range(2)]
        run = check_run.Run(self.d, items)
        run.finish(0, answer(0))
        run.finish(0, answer(0))
        self.assertEqual(run.finished, set())
        run.finish(1, answer(1))
        self.assertEqual(run.finished, {('A', 12, 0, 2)})

    def test_finishing_a_survivor_does_not_look_at_the_others_of_its_cell(self):
        """Counted, not timed: the rescan looked up n*n/2 answers, 4.5 million here."""
        n = 3000
        looked = [0]

        class Counting(dict):
            def __contains__(self, k):
                looked[0] += 1
                return super().__contains__(k)
        run = check_run.Run(self.d, [{'case': 'A', 't': 12, 'delta': 0, 'L': 2, 'Q': [2, i], 'known': None}
                                     for i in range(n)])
        run.answer = Counting()
        for i in range(n):
            run.finish(i, {'status': 'EMPTY', 'sec': 0.1, 'stage_sec': {'walk': 0.1}})
        self.assertEqual(len(run.finished), 1)
        self.assertLessEqual(looked[0], 3 * n)


class OwnTrace(Folder):
    BASE = {'case': 'A', 't': 6, 'delta': 1, 'L': 1, 'Q': [1, -9, 30, -46, 33, -10, 1]}

    def test_k_is_kept_only_when_it_is_not_the_searchs(self):
        path = self.jsonl([self.BASE, dict(self.BASE, k=2, status='EMPTY'), dict(self.BASE, k=1, status='FOUND')])
        plain, own = check_run.load_survivors(path)[::-1]
        self.assertNotIn('k', plain)
        self.assertEqual((plain['known'], own['k'], own['known']), ('EMPTY', 1, 'FOUND'))
        for bad in ('1', 1.0, True, None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check_run.load_survivors(self.jsonl([dict(self.BASE, k=bad)], 'bad.jsonl'))

    def test_settings_for_the_verifier(self):
        caps = {'A': 5, 'B': 5}
        self.assertEqual(check_run.solver_kwargs('A', 10, 20, caps)['trace_k'], 2)
        self.assertEqual(check_run.solver_kwargs('A', 10, 20, caps, trace_k=-3)['trace_k'], -3)

    def test_two_traces_of_one_q_are_two_survivors_in_the_output_and_on_resume(self):
        items = check_run.load_survivors(self.jsonl([self.BASE, dict(self.BASE, k=1)]))
        run = check_run.Run(self.d, items)
        own = next(i for i, it in enumerate(items) if 'k' in it)
        run.finish(own, answer(1))
        self.assertEqual(list(check_run.Run(self.d, items).answer), [own])
        run.finish(1 - own, answer(2))
        with open(run.path) as f:
            lines = [json.loads(x) for x in f]
        self.assertEqual([x.get('k') for x in lines], [1, None])
        self.assertEqual(list(lines[1])[:6], ['case', 't', 'delta', 'L', 'Q', 'known'])

    def test_batch_items_tell_the_two_apart(self):
        a, b = (check_run.load_survivors(self.jsonl([r], n)) for n, r in (('a', self.BASE), ('b', dict(self.BASE, k=1))))
        self.assertNotEqual(check_item.survivors_digest(a), check_item.survivors_digest(b))

    def test_the_comparison_matches_on_k(self):
        def line(**kw):
            return dict(self.BASE, status='FOUND', stage_sec={'walk': 1.0}, sec=1.0, prefixes=9, **kw, walk_trace=[
                {'cap': 5, 'ret': [1, 9, 3], 'complete': True, 'candidates': 1, 'candidates_sha256': 'a' * 64}])
        fast = {'walk': {'engine': 'fast', 'calls': 1, 'fallbacks': 0, 'prefixes': 9}}
        ref = self.jsonl([line(), line(k=1)], 'ref')
        both = self.jsonl([line(k=2, **fast), line(k=1, **fast)], 'both')
        manifest = self.jsonl([self.BASE, dict(self.BASE, k=1)], 'manifest')
        rep = cw.compare(ref, both, manifest)
        self.assertEqual((rep['failures'], rep['compared'], rep['manifest']['keys']), ({}, 2, 2))
        other = self.jsonl([line(**fast), line(k=3, **fast)], 'other')
        rep = cw.compare(ref, other, manifest)
        self.assertEqual(rep['only_in_ref'], [['A', 6, 1, 1, self.BASE['Q'], 1]])
        self.assertEqual(rep['failures'], {'only_in_ref': 1, 'only_in_fast': 1, 'manifest': 2})
        self.assertIn('ONLY IN FAST', cw.summary(rep))
        with self.assertRaises(SystemExit):
            cw.compare(ref, self.jsonl([line(k='1')], 'bad'))


class Controls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(mc.OUT) as f:
            cls.rows = [json.loads(line) for line in f]

    def test_every_row_is_the_pisot_polynomial_it_names(self):
        self.assertEqual(len(self.rows), mc.PLANTED + 2)
        for r in self.rows:
            self.assertTrue(planted_check.is_pisot(r['P']), r)
            self.assertEqual(planted_check.setup(r['P']), (r['case'], r['delta'], r['Q'], r.get('k', 2)))
            self.assertEqual((r['t'], r['L']), (len(r['Q']) - 1, r['Q'][0]))

    def test_the_two_known_negative_trace_polynomials(self):
        p16, p38 = self.rows[-2:]
        self.assertEqual((len(p16['P']) - 1, p16['k'], p16['status']), (16, 1, 'FOUND'))
        self.assertEqual((len(p38['P']) - 1, p38['case'], p38['t'], p38['delta'], p38['L']), (38, 'A', 17, 1, 1))
        self.assertNotIn('k', p38)
        self.assertNotIn('status', p38)

    def test_the_reference_walk_keeps_them_and_the_file_is_what_the_script_builds(self):
        self.assertTrue(all(mc.keeps(r) for r in self.rows[:10] + self.rows[-2:-1]))
        self.assertEqual(mc.planted(10), self.rows[:10])

    def test_the_caps_are_the_recheckers(self):
        import recertify
        self.assertEqual(mc.WALK_CAPS, {'A': recertify.ASTRA_CAP_A, 'B': recertify.ASTRA_CAP_B})

    def test_check_run_and_the_manifest_read_the_same_rows(self):
        items = check_run.load_survivors(mc.OUT)
        self.assertEqual(len(items), len(self.rows))
        self.assertEqual({cw.key_of(i) for i in items}, set(mm.json_keys(mc.OUT)))
        self.assertEqual({cw.key_of(json.loads(x)) for x in mm.text(mm.json_keys(mc.OUT)).splitlines()},
                         set(mm.json_keys(mc.OUT)))

    def test_the_verifier_finds_them_with_either_walk(self):
        try:
            import pisot_solver
        except ImportError as e:
            self.skipTest(f'the verifier needs sympy and mpmath: {e}')
        from queue import SimpleQueue
        saved = {n: getattr(pisot_solver, n) for n in ('_lll_certify', '_astra_attempt')}
        signals = {n: signal.getsignal(getattr(signal, n)) for n in ('SIGTERM', 'SIGINT')}

        def restore():
            for n, f in saved.items():
                setattr(pisot_solver, n, f)
            for n, h in signals.items():
                signal.signal(getattr(signal, n), h)
            check_run._child.clear()
        self.addCleanup(restore)
        check_run._init_child(SimpleQueue(), False)
        for r in self.rows[:4] + self.rows[-2:-1]:
            got = [check_run._check(0, r, 1, 20001, mc.WALK_CAPS, False, ('python', 1), walk, True)
                   for walk in ('python', 'fast')]
            self.assertEqual([g['status'] for g in got], ['FOUND', 'FOUND'], r)
            self.assertIn(r['P'], [s['P_desc'] for s in got[0]['pisot_solutions']])
            self.assertEqual(got[0]['walk_trace'], got[1]['walk_trace'])
        wrong = {k: v for k, v in self.rows[-2].items() if k != 'k'}       # the same Q with the search's trace
        self.assertNotEqual(check_run._check(0, wrong, 1, 20001, mc.WALK_CAPS)['status'], 'FOUND')
        with mock.patch.object(pisot_solver, 'certify_Q_simplex', lambda case, delta, Qc: None):
            old = check_run._check(0, self.rows[-2], 1, 20001, mc.WALK_CAPS)
        self.assertEqual(old['status'], 'ERROR')            # a verifier that would drop k is not asked
        self.assertIn('trace_k', old['error'])


class Manifests(Folder):
    def test_the_real_population(self):
        """Its own reader and check_run's agree, and easy + hard is all of it with nothing in both."""
        easy, hard = mm.population()
        parts = mm.cut(easy, 4)
        mm.verify(easy, hard, parts, mm.json_keys(HARD))
        self.assertEqual((len(easy), len(hard), [len(p) for p in parts]), (509688, 1167, [127422] * 4))
        got = check_run.load_survivors(REAL, tier='easy', part=(3, 4))
        self.assertEqual(len(got), 127422)
        self.assertEqual({key(i) for i in got}, set(parts[2]))

    def test_what_does_not_add_up_is_refused(self):
        rows = [r[:5] for r in population(40)]
        easy, hard = rows[:36], rows[36:]
        parts = mm.cut(easy, 4)
        mm.verify(easy, hard, parts, hard)
        for name, args in (('twice', (easy + easy[:1], hard, parts, hard)),
                           ('twice', (easy, hard, [parts[0] + parts[0][:1]] + parts[1:], hard)),
                           ('shares', (easy, hard, [parts[0], parts[1] + parts[0][:1]] + parts[2:], hard)),
                           ('miss', (easy, hard, parts[:3], hard)),
                           ('others', (easy[:-1], hard + easy[-1:], parts, hard)),
                           ('differ', (easy, hard, parts, hard[1:]))):
            with self.subTest(name=name), self.assertRaises(mm.Wrong) as e:
                mm.verify(*args)
            self.assertIn(name, str(e.exception))

    def test_the_files_are_written_the_same_way_twice_and_nothing_when_wrong(self):
        rows = population()
        hard = self.jsonl([dict(zip(('case', 't', 'delta', 'L', 'Q'), r)) for r in rows if r[5]], 'hard.jsonl')
        path, folder = self.csv(rows), os.path.join(self.d, 'out')
        found = []
        for _ in range(2):
            with mock.patch.object(mm, 'population', lambda real=mm.population: real(path)), \
                    mock.patch.object(mm, 'HARD', hard), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(mm.main(['--out', folder]), 0)
            read = {}
            for name in sorted(os.listdir(folder)):
                with open(os.path.join(folder, name), 'rb') as f:
                    read[name] = f.read()
            found.append(read)
        self.assertEqual(found[0], found[1])
        self.assertEqual(list(found[0]), ['controls.jsonl'] + [f'easy_{i}of4.jsonl' for i in range(1, 5)])
        for i in range(1, 5):
            self.assertEqual({cw.key_of(r) for r in cw.read_lines(os.path.join(folder, f'easy_{i}of4.jsonl'))},
                             {key(x) for x in check_run.load_survivors(path, tier='easy', part=(i, 4))})
        with mock.patch.object(mm, 'population', lambda real=mm.population: real(path)), \
                contextlib.redirect_stderr(io.StringIO()):          # the real hard file is not this population's
            self.assertEqual(mm.main(['--out', os.path.join(self.d, 'none')]), 1)
        self.assertFalse(os.path.exists(os.path.join(self.d, 'none')))


if __name__ == '__main__':
    unittest.main()
