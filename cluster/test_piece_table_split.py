"""Tests for cluster/piece_table_split.py: one piece queue over two DynamoDB tables.

Uses the in-memory table of test_piece_queue_dynamo.py twice.  No network, no botocore.

Run:  python3 -m unittest cluster.test_piece_table_split -v
"""
import os, sys, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from piece_queue_dynamo import DynamoPieceQueue  # noqa: E402
from piece_store import pid_of  # noqa: E402
from piece_store_dynamo import DynamoPieceStore  # noqa: E402
from piece_table_split import MultiBudget, SplitClient, side_of  # noqa: E402
from test_piece_queue_dynamo import (CELL, KID_A1, KID_A2, ROOT_A, ROOT_B, Clock,  # noqa: E402
                                     FakeTable, finish, ident, lines, make_queue)


def split_queue(t1, t2, owner='n1/aaaa', clock=None, **kw):
    return make_queue(t1, owner=owner, clock=clock, second=(t2, 'pisot-pieces-2'), **kw)


class Routing(unittest.TestCase):
    def test_an_item_always_goes_to_the_same_table(self):
        for pk, sk in (('p', 'lease/x'), ('test-runs/r1/pieces/A_12', 'out/abc.json')):
            self.assertEqual({side_of(pk, sk) for _ in range(5)}, {side_of(pk, sk)})
        self.assertIn(side_of('p', 'lease/x'), (0, 1))

    def test_the_two_tables_get_about_half_each(self):
        n1 = sum(side_of('pieces/c', f'lease/p{i}') for i in range(2000))
        self.assertTrue(900 < n1 < 1100, n1)

    def test_each_item_family_lands_in_both_tables(self):
        for fam in ('lease/', 'out/', 'open/'):
            sides = {side_of('pieces/c', f'{fam}p{i}') for i in range(40)}
            self.assertEqual(sides, {0, 1}, fam)


class Client(unittest.TestCase):
    def setUp(self):
        self.t1, self.t2 = FakeTable(), FakeTable()
        self.c = SplitClient([self.t1, self.t2], ['one', 'two'])

    def put(self, sk):
        return self.c.put_item(TableName='ignored', Item={'pk': {'S': 'p'}, 'sk': {'S': sk}, 'b': {'B': b'x'}},
                               ConditionExpression='attribute_not_exists(pk)')

    def test_a_put_is_written_to_one_table_and_read_back_from_it(self):
        for i in range(20):
            self.put(f'k{i}')
        self.assertEqual(len(self.t1.items) + len(self.t2.items), 20)
        self.assertTrue(self.t1.items and self.t2.items)
        for i in range(20):
            r = self.c.get_item(TableName='x', Key={'pk': {'S': 'p'}, 'sk': {'S': f'k{i}'}}, ConsistentRead=True)
            self.assertIn('Item', r)

    def test_a_second_put_of_the_same_item_is_refused_by_the_same_table(self):
        self.put('same')
        with self.assertRaises(Exception) as cm:
            self.put('same')
        self.assertIn('ConditionalCheckFailed', repr(cm.exception.__dict__) + repr(cm.exception))

    def test_a_query_returns_the_items_of_both_tables(self):
        for i in range(30):
            self.put(f'lease/{i:02d}')
        self.put('open/zz')
        r = self.c.query(TableName='x', ConsistentRead=True, KeyConditionExpression='#p = :p AND begins_with(#s, :s)',
                         ExpressionAttributeNames={'#p': 'pk', '#s': 'sk'},
                         ExpressionAttributeValues={':p': {'S': 'p'}, ':s': {'S': 'lease/'}})
        self.assertEqual(sorted(i['sk']['S'] for i in r['Items']), [f'lease/{i:02d}' for i in range(30)])
        self.assertNotIn('LastEvaluatedKey', r)

    def test_a_query_pages_each_table_to_the_end(self):
        self.t1.page = self.t2.page = 3
        for i in range(25):
            self.put(f'lease/{i:02d}')
        r = self.c.query(TableName='x', ConsistentRead=True, KeyConditionExpression='#p = :p AND begins_with(#s, :s)',
                         ExpressionAttributeNames={'#p': 'pk', '#s': 'sk'},
                         ExpressionAttributeValues={':p': {'S': 'p'}, ':s': {'S': 'lease/'}})
        self.assertEqual(len(r['Items']), 25)

    def test_a_failed_table_fails_the_whole_query(self):
        self.put('lease/a')
        self.t2.script['query'] = ['5xx']
        with self.assertRaises(Exception):
            self.c.query(TableName='x', KeyConditionExpression='#p = :p',
                         ExpressionAttributeValues={':p': {'S': 'p'}})

    def test_a_query_with_limit_or_start_key_is_refused(self):
        for extra in ({'Limit': 5}, {'ExclusiveStartKey': {'pk': {'S': 'p'}, 'sk': {'S': 'a'}}}):
            with self.assertRaises(ValueError):
                self.c.query(TableName='x', KeyConditionExpression='#p = :p',
                             ExpressionAttributeValues={':p': {'S': 'p'}}, **extra)

    def test_the_call_gets_the_name_of_the_table_it_goes_to(self):
        seen = []
        orig1, orig2 = self.t1.put_item, self.t2.put_item
        self.t1.put_item = lambda **kw: (seen.append((1, kw['TableName'])), orig1(**kw))[1]
        self.t2.put_item = lambda **kw: (seen.append((2, kw['TableName'])), orig2(**kw))[1]
        for i in range(10):
            self.put(f'n{i}')
        self.assertTrue(all(name == {1: 'one', 2: 'two'}[side] for side, name in seen))
        self.assertEqual({s for s, _ in seen}, {1, 2})


class Queue(unittest.TestCase):
    def setUp(self):
        self.t1, self.t2 = FakeTable(), FakeTable()
        self.q, self.clock = split_queue(self.t1, self.t2)
        self.q.seed_cell(CELL, ident(), [ROOT_A, ROOT_B])

    def test_a_full_cell_runs_through_both_tables_and_assembles(self):
        leases, _ = self.q.claim_next([CELL], max_claims=5)
        self.assertEqual(len(leases), 2)
        for l in leases:
            self.assertEqual(finish(self.q, l, nq=3, ns=1, q_bytes=lines(3, l.pid[:6]))[0], 'committed')
        status, info = self.q.try_assemble(CELL)
        self.assertEqual(status, 'ready')
        data = self.q.assemble_data(CELL, info['cov'], info['outs'])
        self.assertEqual((len(data['q_lines']), len(data['survivors']), data['leaves']), (6, 2, 2))
        self.q.finish_assemble(CELL, info['lease'], {'cell': CELL})
        self.assertEqual(self.q.list_cells(), {CELL: 'done'})

    def test_a_split_publishes_children_and_the_scan_sees_them(self):
        l = self.q.claim_next([CELL], max_claims=1)[0][0]
        self.q.commit_piece(l, kind='split', identity=ident(), split_depth=6,
                            children=[KID_A1, KID_A2], nodes=3)
        seen = self.q.scan(CELL, force=True)
        self.assertTrue({pid_of(KID_A1), pid_of(KID_A2)} <= set(seen['specs']))
        self.assertTrue(seen['leases'][l.pid]['sealed'])

    def test_the_records_really_are_spread_over_both_tables(self):
        # more pieces than two: split a root a few times so there are enough items to spread
        l = self.q.claim_next([CELL], max_claims=1)[0][0]
        self.q.commit_piece(l, kind='split', identity=ident(), split_depth=6, children=[KID_A1, KID_A2], nodes=3)
        for _ in range(3):
            self.q.scan(CELL, force=True)
            for lease in self.q.claim_next([CELL], max_claims=8)[0]:
                finish(self.q, lease, nq=1, ns=0)
        self.assertTrue(self.t1.items and self.t2.items, (len(self.t1.items), len(self.t2.items)))

    def test_two_nodes_cannot_both_claim_a_piece(self):
        other, _ = split_queue(self.t1, self.t2, owner='n2/bbbb', clock=self.clock)
        mine = self.q.claim_next([CELL], max_claims=8)[0]
        theirs = other.claim_next([CELL], max_claims=8)[0]
        self.assertEqual((len(mine), len(theirs)), (2, 0))

    def test_the_answer_is_the_same_as_with_one_table(self):
        def run(q):
            q.seed_cell(CELL, ident(), [ROOT_A, ROOT_B])
            for l in q.claim_next([CELL], max_claims=5)[0]:
                finish(q, l, nq=3, ns=1, q_bytes=lines(3, l.pid[:6]))
            st, info = q.try_assemble(CELL)
            d = q.assemble_data(CELL, info['cov'], info['outs'])
            return st, sorted(d['q_lines']), len(d['survivors']), d['leaves']
        one, _ = make_queue(FakeTable())
        two, _ = split_queue(FakeTable(), FakeTable())
        self.assertEqual(run(one), run(two))


class Budgets(unittest.TestCase):
    def test_each_table_has_its_own_unit_budget_and_the_counts_add_up(self):
        t1, t2 = FakeTable(), FakeTable()
        q, _ = split_queue(t1, t2, units_per_s=5, table_units=25)    # the arithmetic is for the free 25-unit tables
        self.assertIsInstance(q.budget, MultiBudget)
        self.assertAlmostEqual(q.set_fleet_nodes(2), 25 * 0.8 / 2)       # per table
        for b in q.budget.tables:
            self.assertAlmostEqual(b.rate['w'], 25 * 0.8 / 2)
        q.seed_cell(CELL, ident(), [ROOT_A, ROOT_B])
        for l in q.claim_next([CELL], max_claims=5)[0]:
            finish(q, l)
        a, b = q.budget.tables
        self.assertGreater(a.used['w'], 0)
        self.assertGreater(b.used['w'], 0)
        self.assertAlmostEqual(q.budget.used['w'], a.used['w'] + b.used['w'])
        self.assertAlmostEqual(t1.units['w'] + t2.units['w'], q.budget.used['w'], delta=1e-6)

    def test_the_unit_rate_follows_the_table_size(self):
        q, _ = make_queue(FakeTable(), units_per_s=5, table_units=100)
        self.assertAlmostEqual(q.set_fleet_nodes(2), 100 * 0.8 / 2)
        q2, _ = split_queue(FakeTable(), FakeTable(), units_per_s=5, table_units=50)
        self.assertAlmostEqual(q2.set_fleet_nodes(1), 50 * 0.8)
        for b in q2.budget.tables:
            self.assertAlmostEqual(b.rate['w'], 40.0)
        with self.assertRaises(ValueError):
            make_queue(FakeTable(), table_units=0)

    def test_no_second_table_keeps_the_single_budget(self):
        q, _ = make_queue(FakeTable(), units_per_s=5)
        self.assertFalse(isinstance(q.budget, MultiBudget))

    def test_urgent_calls_are_not_delayed_in_either_table(self):
        q, _ = split_queue(FakeTable(), FakeTable(), units_per_s=1)
        with q.budget.urgent():
            for b in q.budget.tables:
                self.assertEqual(b._local.urgent, 1)


class Worker(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'muse-resume', 'pipeline'))
        import piece_worker
        self.pw = piece_worker

    def test_the_worker_and_the_queue_agree_on_the_default_table_size(self):
        import piece_queue_dynamo
        self.assertEqual(self.pw.DEFAULT_TABLE_UNITS, piece_queue_dynamo.TABLE_UNITS)

    def test_it_is_off_unless_asked_for(self):
        self.assertFalse(self.pw.settings({})['table2'])
        self.assertFalse(self.pw.settings({'PISOT_TEST_PIECE_QUEUE_TABLE2': '0'})['table2'])
        self.assertTrue(self.pw.settings({'PISOT_TEST_PIECE_QUEUE_TABLE2': '1'})['table2'])

    def test_the_table_size_setting(self):
        self.assertEqual(self.pw.settings({})['table_units'], 100)
        self.assertEqual(self.pw.settings({'PISOT_TEST_PIECE_QUEUE_TABLE_UNITS': '25'})['table_units'], 25)
        self.assertEqual(self.pw.settings({'PISOT_TEST_PIECE_QUEUE_TABLE_UNITS': '200'})['table_units'], 200)
        for bad in ('0', '1001', 'x', '-5'):
            with self.assertRaises(ValueError):
                self.pw.settings({'PISOT_TEST_PIECE_QUEUE_TABLE_UNITS': bad})

    def test_anything_but_0_or_1_is_refused(self):
        for bad in ('2', 'yes', '-1'):
            with self.assertRaises(ValueError):
                self.pw.settings({'PISOT_TEST_PIECE_QUEUE_TABLE2': bad})

    def test_build_queue_with_the_setting_uses_both_tables(self):
        from test_piece_queue_dynamo import FakeBlobs
        t1, t2 = FakeTable(), FakeTable()
        pq, cfg = self.pw.build_queue(None, 'r1', 'n1', env={'PISOT_TEST_PIECE_QUEUE_TABLE2': '1'},
                                      client=t1, client2=t2, blob_store=FakeBlobs())
        self.assertTrue(cfg['table2'])
        self.assertIsInstance(pq.budget, MultiBudget)
        pq.close()
        pq, cfg = self.pw.build_queue(None, 'r1', 'n1', env={}, client=t1, blob_store=FakeBlobs())
        self.assertFalse(isinstance(pq.budget, MultiBudget))
        pq.close()

    def test_io_workers_setting_and_parallel_query_claim_publish(self):
        from test_piece_queue_dynamo import FakeBlobs
        self.assertEqual(self.pw.settings({})['io_workers'], 1)
        self.assertEqual(self.pw.settings({'PISOT_TEST_PIECE_QUEUE_IO_WORKERS': '8'})['io_workers'], 8)
        for bad in ('0', '17', '-1', 'abc'):
            with self.assertRaises(ValueError):
                self.pw.settings({'PISOT_TEST_PIECE_QUEUE_IO_WORKERS': bad})
        t1, t2 = FakeTable(), FakeTable()
        pq, cfg = self.pw.build_queue(
            None, 'r1', 'n1',
            env={'PISOT_TEST_PIECE_QUEUE_TABLE2': '1', 'PISOT_TEST_PIECE_QUEUE_IO_WORKERS': '4'},
            client=t1, client2=t2, blob_store=FakeBlobs())
        try:
            self.assertEqual(cfg['io_workers'], 4)
            self.assertEqual(pq.io_workers, 4)
            self.assertTrue(pq.store.ddb._parallel_query)
            roots = [[[i, i], [1, 2], [1, 2]] for i in range(1, 7)]
            pq.seed_cell(CELL, ident(), roots)
            leases, _ = pq.claim_next([CELL], max_claims=6)
            self.assertEqual(len(leases), 6)
            # Commit one as split with 4 children to exercise parallel _publish_children
            kids = [[[100 + i, 100 + i], [1, 2], [1, 2]] for i in range(4)]
            pq.commit_piece(leases[0], kind='split', identity=ident(), split_depth=3,
                            children=kids, nodes=0)
            self.assertEqual(pq.counters['children_published'], 4)
            for l in leases[1:]:
                finish(pq, l)
            more, _ = pq.claim_next([CELL], max_claims=4)
            self.assertEqual(len(more), 4)
            for l in more:
                finish(pq, l)
            st, _ = pq.try_assemble(CELL)
            self.assertEqual(st, 'ready')
        finally:
            pq.close()


if __name__ == '__main__':
    unittest.main()
