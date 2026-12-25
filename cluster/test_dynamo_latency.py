"""Tests for cluster/dynamo_latency.py against the in-memory fake of the DynamoDB
client from test_piece_store_dynamo.py.  No network, no botocore.

They check what the probe promises: every put is a first write of its own item,
the numbers are plain and complete, a failed write turns the result bad (exit 1),
nothing is half written, and the namespace keeps probe items apart from real ones.

Run:  python3 -m unittest cluster.test_dynamo_latency -v
"""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dynamo_latency as dl  # noqa: E402
from test_piece_store_dynamo import FakeDynamo, store  # noqa: E402


def load(path):
    with open(path) as f:
        return json.load(f)


def save(path, text):
    with open(path, 'w') as f:
        f.write(text)


class Probe(unittest.TestCase):
    def test_every_phase_writes_n_new_items_and_reads_them_back(self):
        st, fake = store(namespace='latency-probe/r1')
        res = dl.run_probe(st, 'r1', 7, writers=(2, 3))
        self.assertTrue(res['ok'], res['problems'])
        self.assertEqual(res['problems'], [])
        self.assertEqual(len(fake.items), 21)             # 7 per phase, 3 phases
        self.assertEqual(len(set(fake.puts)), 21)         # no key written twice
        self.assertEqual(res['put_1_writer']['n'], 7)
        self.assertEqual(res['get']['n'], 7)
        self.assertEqual(res['put_2_writers']['n'], 7)
        self.assertEqual(res['put_3_writers']['n'], 7)
        for key in ('put_1_writer', 'get', 'put_2_writers', 'put_3_writers'):
            for f in ('mean', 'p50', 'p95', 'max', 'total'):
                self.assertIn(f, res[key])
        for key in ('put_2_writers', 'put_3_writers'):
            self.assertIn('wall', res[key])
            self.assertIn('per_second', res[key])

    def test_items_are_one_kilobyte_and_stay_in_the_probe_namespace(self):
        st, fake = store(namespace='latency-probe/r2')
        dl.run_probe(st, 'r2', 3, writers=(2,))
        self.assertTrue(fake.items)
        for (pk, sk), data in fake.items.items():
            self.assertTrue(pk.startswith('latency-probe/r2/'), pk)
            self.assertEqual(len(data), dl.BODY_BYTES)
            self.assertEqual(json.loads(data)['probe'], 'r2')

    def test_body_is_exactly_the_size_and_valid_json_for_any_index(self):
        for i in (0, 7, 59999):
            b = dl.body(i, 'run-x')
            self.assertEqual(len(b), dl.BODY_BYTES)
            self.assertEqual(json.loads(b)['i'], i)

    def test_a_write_that_is_not_written_makes_the_result_bad(self):
        fake = FakeDynamo()
        fake.put_script = [None, 'denied']                # second put is refused for good
        st, _ = store(fake)
        with self.assertRaises(Exception):
            dl.run_probe(st, 'r3', 5, writers=(2,))

    def test_an_item_that_already_exists_is_reported_not_hidden(self):
        st, fake = store(namespace='latency-probe/r4')
        # plant the first name so the first put comes back 'exists'
        st.put_if_absent(dl.name('r4', 0), b'x')
        res = dl.run_probe(st, 'r4', 4, writers=(2,))
        self.assertFalse(res['ok'])
        self.assertTrue(any('not written' in p for p in res['problems']), res['problems'])

    def test_a_throttled_write_that_retries_is_counted_and_still_passes(self):
        fake = FakeDynamo()
        fake.put_script = ['throttle', None]
        st, _ = store(fake)
        res = dl.run_probe(st, 'r5', 3, writers=(2,))
        self.assertTrue(res['ok'], res['problems'])
        self.assertGreaterEqual(res['pushback'], 1)
        self.assertEqual(res['store_counters'].get('throttled'), 1)

    def test_a_missing_item_after_its_write_fails_the_read_check(self):
        st, fake = store()
        real = st.get_bytes
        st.get_bytes = lambda n: None if n.endswith('-00002.json') else real(n)
        res = dl.run_probe(st, 'r6', 4, writers=(2,))
        self.assertFalse(res['ok'])
        self.assertTrue(any('get: item 2' in p for p in res['problems']), res['problems'])

    def test_summary_of_nothing_and_of_one_value(self):
        self.assertEqual(dl.summary([]), {'n': 0})
        s = dl.summary([0.5])
        self.assertEqual((s['n'], s['mean'], s['p50'], s['p95'], s['max']), (1, 0.5, 0.5, 0.5, 0.5))

    def test_summary_percentiles_of_a_known_list(self):
        s = dl.summary([i / 100 for i in range(1, 101)])
        self.assertEqual(s['n'], 100)
        self.assertAlmostEqual(s['p50'], 0.51)
        self.assertAlmostEqual(s['p95'], 0.96)
        self.assertAlmostEqual(s['max'], 1.0)


class Main(unittest.TestCase):
    def run_main(self, args, **env):
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=False), \
                redirect_stdout(out), mock.patch('sys.stderr', err):
            code = dl.main(args)
        return code, out.getvalue(), err.getvalue()

    def fake_store(self, fake=None):
        import piece_store_dynamo as pd
        real = pd.DynamoPieceStore
        f = fake or FakeDynamo()

        def make(**kw):
            kw.pop('table', None)
            kw.pop('region', None)
            kw.pop('client', None)
            return real(client=f, backoff=0, **kw)
        return f, mock.patch('piece_store_dynamo.DynamoPieceStore', side_effect=make)

    def test_main_writes_latency_json_whole_and_exits_0(self):
        f, p = self.fake_store()
        with tempfile.TemporaryDirectory() as d, p:
            code, out, err = self.run_main([d, '4', '--n', '5'], PISOT_NODE_NAME='n1')
            self.assertEqual(code, 0, err + out)
            res = load(os.path.join(d, 'latency.json'))
            self.assertTrue(res['ok'])
            self.assertEqual(res['node'], 'n1')
            self.assertEqual(res['table'], 'pisot-pieces')
            self.assertEqual(sorted(os.listdir(d)), ['latency.json'])   # no .tmp left
            self.assertEqual(len(f.items), 15)
            self.assertIn('put_4_writers', out)
            self.assertTrue(out.rstrip().endswith('ok'))

    def test_main_exits_1_and_still_writes_the_numbers_when_a_write_was_not_written(self):
        f, p = self.fake_store()
        with tempfile.TemporaryDirectory() as d, p, \
                mock.patch.object(dl, 'run_probe', return_value={
                    'ok': False, 'problems': ['put 1 writer: 1 not written'],
                    'put_1_writer': {'n': 1, 'mean': 1, 'p50': 1, 'p95': 1, 'max': 1, 'total': 1},
                    'get': {'n': 1, 'mean': 1, 'p50': 1, 'p95': 1, 'max': 1, 'total': 1},
                    'put_4_writers': {'n': 1, 'mean': 1, 'p50': 1, 'p95': 1, 'max': 1, 'total': 1,
                                      'wall': 1, 'per_second': 1},
                    'put_8_writers': {'n': 1, 'mean': 1, 'p50': 1, 'p95': 1, 'max': 1, 'total': 1,
                                      'wall': 1, 'per_second': 1}}):
            code, out, err = self.run_main([d, '1'])
            self.assertEqual(code, 1)
            self.assertIn('PROBLEMS', out)
            self.assertTrue(os.path.exists(os.path.join(d, 'latency.json')))

    def test_main_exits_1_when_the_measurement_itself_stops(self):
        f, p = self.fake_store()
        f.get_fail_all = True
        with tempfile.TemporaryDirectory() as d, p:
            code, out, err = self.run_main([d, '1', '--n', '3'])
            self.assertEqual(code, 1)
            self.assertIn('the measurement stopped', err)
            self.assertFalse(os.path.exists(os.path.join(d, 'latency.json')))

    def test_main_exits_2_when_botocore_cannot_be_imported(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch('piece_store_dynamo.DynamoPieceStore',
                           side_effect=ImportError('No module named botocore')):
            code, out, err = self.run_main([d, '1'])
            self.assertEqual(code, 2)
            self.assertIn('botocore', err)

    def test_main_refuses_n_out_of_range(self):
        for n in ('0', '501', '-3'):
            with tempfile.TemporaryDirectory() as d:
                code, out, err = self.run_main([d, '1', '--n', n])
                self.assertEqual(code, 2, n)

    def test_resume_with_an_existing_result_does_nothing(self):
        f, p = self.fake_store()
        with tempfile.TemporaryDirectory() as d, p:
            save(os.path.join(d, 'latency.json'), '{"keep": 1}')
            code, out, err = self.run_main([d, '1'], PISOT_RESUME='1')
            self.assertEqual(code, 0)
            self.assertEqual(f.items, {})
            self.assertEqual(load(os.path.join(d, 'latency.json')), {'keep': 1})

    def test_without_resume_an_old_result_is_replaced(self):
        f, p = self.fake_store()
        with tempfile.TemporaryDirectory() as d, p:
            save(os.path.join(d, 'latency.json'), '{"keep": 1}')
            env = {k: v for k, v in os.environ.items() if k != 'PISOT_RESUME'}
            with mock.patch.dict(os.environ, env, clear=True):
                code, out, err = self.run_main([d, '1', '--n', '2'])
            self.assertEqual(code, 0, err)
            self.assertTrue(load(os.path.join(d, 'latency.json'))['ok'])


if __name__ == '__main__':
    unittest.main()
