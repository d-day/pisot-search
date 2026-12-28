"""Tests for muse-resume/pipeline/check_item.py: one batch of survivors of a work-list job.

The verifier is replaced by a stub (the real one is the same code check_run.py uses and is exercised
by the checker run itself); what is tested here is the cutting of the file into items and the
bookkeeping of one item.

    python3 -m unittest analysis.test_check_item -v
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
if PIPE not in sys.path:
    sys.path.insert(0, PIPE)
import check_item as ci  # noqa: E402
import check_run  # noqa: E402

REAL = 'analysis/survivor_budgets/recert_results_2026-12-22.jsonl'


def rows(n, t=12):
    return [{'case': 'A', 't': t + k // 5, 'delta': 0, 'L': 3, 'Q': [k, k + 1, 1]} for k in range(n)]


class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name

    def survivors(self, data, name='s.jsonl'):
        with open(os.path.join(self.d, name), 'w') as f:
            for r in data:
                f.write(json.dumps(r) + '\n')
        return name

    def item(self, payload, name='item.json'):
        path = os.path.join(self.d, name)
        with open(path, 'w') as f:
            json.dump(payload, f)
        return path

    def run_item(self, payload, answer, out='out'):
        with contextlib.redirect_stdout(io.StringIO()):
            rc = ci.run_item(self.item(payload), os.path.join(self.d, out), 1, repo=self.d, serial=answer)
        with open(os.path.join(self.d, out, 'result.json')) as f:
            return rc, json.load(f)


def batch(name, first, count, n, **kw):
    return dict({'file': name, 't_min': 1, 't_max': 99, 'per_cell': 0, 'first': first, 'count': count, 'n': n}, **kw)


class MakeItems(Folder):
    def test_the_items_cover_every_survivor_once_in_the_order_load_survivors_gives(self):
        name = self.survivors(rows(23))
        items = ci.make_items(os.path.join(self.d, name), per_item=5, rel=name)
        self.assertEqual([i for i, _ in items], ['s00000', 's00001', 's00002', 's00003', 's00004'])
        self.assertEqual([p['count'] for _, p in items], [5, 5, 5, 5, 3])
        self.assertEqual([p['first'] for _, p in items], [0, 5, 10, 15, 20])
        self.assertTrue(all(p['n'] == 23 and p['file'] == name for _, p in items))

    def test_the_list_is_the_same_every_time(self):
        name = self.survivors(rows(40))
        a = ci.make_items(os.path.join(self.d, name), per_item=7, rel=name)
        b = ci.make_items(os.path.join(self.d, name), per_item=7, rel=name)
        self.assertEqual(a, b)

    def test_a_t_range_and_a_cap_per_cell_narrow_the_survivors_the_items_name(self):
        name = self.survivors(rows(20))                                   # t = 12 .. 15, five to a line
        items = ci.make_items(os.path.join(self.d, name), per_item=100, t_min=13, t_max=14, rel=name)
        self.assertEqual(items[0][1]['n'], 10)
        capped = ci.make_items(os.path.join(self.d, name), per_item=100, per_cell=1, rel=name)
        self.assertEqual(capped[0][1]['n'], 4)

    def test_a_bad_batch_size_or_an_empty_selection_is_refused(self):
        name = self.survivors(rows(5))
        for bad in (0, -1, ci.MAX_PER_ITEM + 1):
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                ci.make_items(os.path.join(self.d, name), per_item=bad)
        with self.assertRaises(SystemExit):
            ci.make_items(os.path.join(self.d, name), t_min=50)

    def test_the_real_survivor_file_is_cut_into_items_that_add_up_to_all_1167(self):
        path = os.path.join(REPO, REAL)
        items = ci.make_items(path, per_item=100, rel=REAL)
        self.assertEqual(sum(p['count'] for _, p in items), 1167)
        whole = check_run.load_survivors(path)
        glued = [s for _, p in items for s in whole[p['first']:p['first'] + p['count']]]
        self.assertEqual(glued, whole)


def good(i, it):
    return {'status': 'EMPTY', 'sec': 1.0, 'stage_sec': {'walk': 1.0}}


class OneItem(Folder):
    def test_a_batch_of_empty_survivors_is_complete_and_written_down(self):
        name = self.survivors(rows(10))
        rc, res = self.run_item(batch(name, 3, 4, 10), good)
        self.assertEqual(rc, 0)
        self.assertEqual((res['complete'], res['checked'], res['empty'], res['found'], res['open'], res['errors']),
                         (True, 4, 4, 0, 0, 0))
        with open(os.path.join(self.d, 'out', 'survivors.jsonl')) as f:
            lines = [json.loads(x) for x in f]
        self.assertEqual([l['Q'][0] for l in lines], [3, 4, 5, 6])         # the survivors first .. first+count
        self.assertEqual(res['stage_sec'], {'walk': 4.0})

    def test_a_found_survivor_is_counted_and_named_not_lost(self):
        name = self.survivors(rows(6))

        def answer(i, it):
            return {'status': 'FOUND' if i == 1 else 'EMPTY', 'sec': 1.0, 'stage_sec': {'lll': 1.0},
                    'pisot_solutions': [[1, 2]]}
        rc, res = self.run_item(batch(name, 0, 6, 6), answer)
        self.assertEqual((res['complete'], res['found'], res['empty']), (True, 1, 5))
        self.assertEqual([x['Q'] for x in res['found_items']], [[1, 2, 1]])

    def test_a_survivor_that_ran_out_of_budget_is_open_not_empty_and_the_item_is_still_complete(self):
        name = self.survivors(rows(4))

        def answer(i, it):
            return {'status': 'BUDGET_EXCEEDED' if i == 2 else 'EMPTY', 'sec': 1.0, 'stage_sec': {'lll': 1.0}}
        rc, res = self.run_item(batch(name, 0, 4, 4), answer)
        self.assertEqual((res['complete'], res['empty'], res['open'], res['open_by_status']),
                         (True, 3, 1, {'BUDGET_EXCEEDED': 1}))
        self.assertEqual(res['open_items'][0]['status'], 'BUDGET_EXCEEDED')

    def test_a_survivor_whose_check_raised_an_error_makes_the_item_incomplete_so_it_is_run_again(self):
        name = self.survivors(rows(4))

        def answer(i, it):
            return {'status': 'ERROR', 'error': 'boom', 'sec': 0.1, 'stage_sec': {'check': 0.1}} if i == 0 else good(i, it)
        rc, res = self.run_item(batch(name, 0, 4, 4), answer)
        self.assertEqual((rc, res['complete'], res['errors']), (0, False, 1))

    def test_a_known_answer_that_the_check_does_not_repeat_is_counted_as_a_disagreement(self):
        data = rows(3)
        data[1]['status'] = 'FOUND'
        data[0]['status'] = 'EMPTY'
        name = self.survivors(data)
        rc, res = self.run_item(batch(name, 0, 3, 3), good)
        self.assertEqual((res['agree'], res['disagree']), (1, 1))

    def test_a_file_that_is_not_the_one_the_list_was_made_from_fails_the_item_and_checks_nothing(self):
        name = self.survivors(rows(10))
        calls = []
        rc, res = self.run_item(batch(name, 0, 5, 12), lambda i, it: calls.append(i) or good(i, it))   # list made for 12
        self.assertEqual((rc, res['complete'], calls), (1, False, []))
        self.assertIn('differs', res['note'])
        self.assertFalse(os.path.exists(os.path.join(self.d, 'out', 'survivors.jsonl')))

    def test_an_item_past_the_end_of_the_file_fails(self):
        name = self.survivors(rows(5))
        rc, res = self.run_item(batch(name, 4, 3, 5), good)
        self.assertEqual((rc, res['complete']), (1, False))

    def test_a_missing_file_is_a_failed_item_with_a_reason(self):
        rc, res = self.run_item(batch('nothing.jsonl', 0, 1, 1), good)
        self.assertEqual((rc, res['complete']), (1, False))
        self.assertIn('cannot start', res['note'])

    def test_what_result_json_names_is_capped_so_it_fits_a_table_record(self):
        name = self.survivors(rows(60))

        def answer(i, it):
            return {'status': 'FOUND', 'sec': 1.0, 'stage_sec': {'lll': 1.0}, 'pisot_solutions': []}
        rc, res = self.run_item(batch(name, 0, 60, 60), answer)
        self.assertEqual(res['found'], 60)
        self.assertEqual(len(res['found_items']), ci.MAX_LISTED)
        self.assertLess(len(json.dumps(res)), 20000)

    def test_one_error_or_one_stage_total_is_the_sum_of_its_survivors(self):
        name = self.survivors(rows(3))

        def answer(i, it):
            return {'status': 'EMPTY', 'sec': 2.0, 'stage_sec': {'walk': 1.0, 'lll': 1.0}}
        rc, res = self.run_item(batch(name, 0, 3, 3), answer)
        self.assertEqual((res['sec'], res['stage_sec']), (6.0, {'lll': 3.0, 'walk': 3.0}))


POOL_SCRIPT = """
import sys
sys.path[:0] = [{here!r}, {base!r}]
import check_item as ci
import pool_stub

CFG = {{'max_nodes': 1, 'late_cap': 1, 'walk_caps': {{'A': 0, 'B': 0}}, 'first_hit': False, 'bb': ('python', 1)}}

if __name__ == '__main__':
    got = {{}}
    try:
        ci.solve_all([{{}}] * 6, 2, CFG, lambda i, r: got.update({{i: r}}), fn=pool_stub.{fn})
        print('DONE', len(got))
    except Exception as e:
        print('BROKE', type(e).__name__)
"""


class RealPool(Folder):
    """The pool of processes itself, with a stub where the verifier would be (nothing here touches the search)."""

    def run_pool(self, fn, limit=90):
        with open(os.path.join(self.d, 'pool_stub.py'), 'w') as f:
            f.write("import os\n\n\ndef fine(i, item, *args):\n    return {'status': 'EMPTY', 'sec': 0.0}\n\n\n"
                    "def dies(i, item, *args):\n    if i == 2:\n        os._exit(9)      # as when the kernel kills it\n"
                    "    return {'status': 'EMPTY', 'sec': 0.0}\n")
        script = os.path.join(self.d, 'run_pool.py')
        with open(script, 'w') as f:
            f.write(POOL_SCRIPT.format(here=self.d, base=ci.BASE, fn=fn))
        try:
            p = subprocess.run([sys.executable, script], capture_output=True, text=True, timeout=limit)
        except subprocess.TimeoutExpired:
            self.fail(f'the pool did not end in {limit} s')
        return p.stdout.strip().splitlines()[-1:] or p.stderr[-300:]

    def test_a_pool_whose_survivors_are_all_checked_gives_every_answer(self):
        self.assertEqual(self.run_pool('fine'), ['DONE 6'])

    def test_a_pool_process_that_dies_ends_the_item_as_failed_instead_of_hanging_for_ever(self):
        out = self.run_pool('dies')
        self.assertEqual(out[0].split()[0], 'BROKE')


class SameCountOtherFile(Folder):
    def test_a_file_with_the_same_number_of_survivors_but_other_survivors_fails_the_item(self):
        name = self.survivors(rows(10))
        items = ci.make_items(os.path.join(self.d, name), 5, rel=name)
        payload = items[0][1]
        self.assertEqual(len(payload['digest']), 64)
        other = [dict(r, Q=[r['Q'][0] + 100] + r['Q'][1:]) for r in rows(10)]       # 10 survivors again
        self.survivors(other, name)
        calls = []
        rc, res = self.run_item(payload, lambda i, it: calls.append(i) or good(i, it))
        self.assertEqual((rc, res['complete'], calls), (1, False, []))

    def test_every_item_of_one_list_names_the_same_digest(self):
        name = self.survivors(rows(10))
        self.assertEqual(len({p['digest'] for _, p in ci.make_items(os.path.join(self.d, name), 3, rel=name)}), 1)

    def test_a_survivor_file_outside_the_repository_is_refused_by_both_modes(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        with open(os.path.join(outside.name, 's.jsonl'), 'w') as f:
            f.write(json.dumps(rows(1)[0]) + '\n')
        rc, res = self.run_item(batch('../' + os.path.basename(outside.name) + '/s.jsonl', 0, 1, 1), good)
        self.assertEqual((rc, res['complete']), (1, False))
        with self.assertRaises(SystemExit), contextlib.redirect_stdout(io.StringIO()):
            ci.main(['make-items', '../outside.jsonl'])

    def test_bad_settings_refuse_the_list_once_instead_of_failing_every_item(self):
        env = dict(os.environ, PISOT_TEST_BB_THREADS='8')
        p = subprocess.run([sys.executable, os.path.join(ci.BASE, 'check_item.py'), 'make-items',
                            'analysis/survivor_budgets/recert_results_2026-12-22.jsonl'],
                           capture_output=True, text=True, env=env, cwd=ci.REPO, timeout=60)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn('PISOT_TEST_BB_THREADS', p.stderr)
        self.assertEqual(p.stdout, '')


if __name__ == '__main__':
    unittest.main()
