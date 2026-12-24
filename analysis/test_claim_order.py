"""Checks for the claim orders (PISOT_CLAIM_ORDER, muse-resume/pipeline/claim_order.py)
on the real t=12 and t=13 cells and the committed ledger, and for the simulation.

Run:  python3 -m unittest analysis.test_claim_order -v
"""
import itertools, os, re, sys, unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, os.path.join(REPO, 'analysis'))
sys.path.insert(0, PIPE)
sys.path.insert(0, os.path.join(REPO, 'cluster'))
import claim_order as CO  # noqa: E402
import claim_order_sim as S  # noqa: E402

COSTS = CO.load_costs(PIPE)
NODES = ['n0', 'n1', 'n2']

# Node n0 of n0,n1,n2, run ready-1: the order each strategy gives (worker.py's
# certified-caps cells; costs from the committed ledger).
ORDERS = {
    ('12', 'longest'): 'A12.1.6,B12.0.6,A12.1.5,B12.0.5,A12.0.7,A12.0.8,A12.0.2,A12.1.3,B12.0.3,A12.1.2,B12.0.2,B12.1.6,B12.1.7,A12.0.6,B12.0.8,B12.1.5,A12.1.4,B12.0.4,A12.0.5,B12.1.4,A12.0.4,A12.1.7,B12.0.7,B12.1.3,A12.0.3,B12.1.2',
    ('12', 'balanced'): 'A12.1.6,B12.0.6,B12.0.8,A12.0.7,B12.1.4,A12.0.2,B12.1.3,A12.0.4,A12.0.5,B12.1.5,A12.0.6,B12.1.6,A12.1.3,B12.0.3,A12.1.7,B12.0.7,A12.0.8,A12.1.4,B12.0.4,A12.1.5,B12.0.5,B12.1.7,A12.0.3,A12.1.2,B12.0.2,B12.1.2',
    ('12', 'random'): 'A12.0.8,A12.1.7,B12.0.7,B12.1.7,A12.0.4,A12.0.2,B12.1.3,B12.1.5,A12.1.5,B12.0.5,A12.1.6,B12.0.6,A12.0.3,A12.1.4,B12.0.4,B12.0.8,A12.0.6,B12.1.2,A12.1.2,B12.0.2,A12.0.5,A12.1.3,B12.0.3,B12.1.6,B12.1.4,A12.0.7',
    ('13', 'longest'): 'A13.1.7,B13.0.7,A13.1.5,B13.0.5,B13.1.6,A13.0.6,A13.0.5,B13.1.3,A13.1.2,B13.0.2,A13.1.8,B13.0.8,A13.1.6,B13.0.6,B13.1.7,B13.1.8,A13.0.7,A13.0.8,B13.1.5,A13.1.4,B13.0.4,B13.1.4,A13.0.4,A13.1.3,B13.0.3,A13.0.3,B13.1.2,A13.0.2',
    ('13', 'balanced'): 'A13.1.7,B13.0.7,B13.1.8,B13.1.6,A13.1.4,B13.0.4,A13.0.5,A13.0.3,A13.1.3,B13.0.3,B13.1.4,B13.1.5,A13.0.7,B13.1.7,A13.1.8,B13.0.8,B13.1.3,A13.0.4,A13.0.6,A13.0.8,A13.1.5,B13.0.5,A13.1.6,B13.0.6,A13.1.2,B13.0.2,B13.1.2,A13.0.2',
}


def text(keys):
    return ','.join(f'{c}{t}.{d}.{L}' for c, t, d, L in keys)


def first_window_spread(t, how, order=NODES):
    return S.spread(S.first_windows(S.cell_set(t), how, COSTS, NODES, order).values())


class ClaimOrderTest(unittest.TestCase):
    def test_the_ledger_covers_every_t12_and_t13_cell(self):
        for t in ('12', '13'):
            self.assertEqual([k for k in S.cell_set(t) if k not in COSTS], [], t)

    def test_the_default_is_the_list_unchanged(self):
        for t in ('12', '13', '12-13'):
            cells = S.cell_set(t)
            for name in ('', 'list'):
                self.assertEqual(CO.reorder(cells, name, COSTS, node='n0', nodes=NODES), cells)

    def test_the_worker_reorders_only_when_asked(self):
        with open(os.path.join(PIPE, 'worker.py')) as f:
            src = f.read()
        guard = re.search(r"order_name = os.environ.get\('PISOT_CLAIM_ORDER', ''\).strip\(\)\n"
                          r"    if order_name and order_name != 'list':\n"
                          r"        pending\[:\] = claim_order_for\(", src)
        self.assertIsNotNone(guard, 'the default path must not touch pending')
        self.assertEqual(src.count('claim_order_for('), 2)     # the definition and this one call

    def test_each_order_on_the_real_cells(self):
        for (t, how), want in ORDERS.items():
            got = CO.reorder(S.cell_set(t), how, COSTS, node='n0', nodes=NODES, run_id='ready-1')
            self.assertEqual(text(got), want, (t, how))

    def test_every_order_keeps_the_cells_the_rows_and_the_twins(self):
        cells = S.cell_set('12-13')
        for how in CO.NAMES:
            for node in NODES + ['elsewhere']:
                got = CO.reorder(cells, how, COSTS, node=node, nodes=NODES, run_id='r')
                self.assertEqual(sorted(got), sorted(cells), how)
                ts = [k[1] for k in got]
                self.assertEqual(ts, sorted(ts), f'{how}: rows out of order')
                for i, (c, t, d, L) in enumerate(got):
                    if (c, d) == ('A', 1) and ('B', t, 0, L) in cells:
                        self.assertEqual(got[i + 1], ('B', t, 0, L), f'{how}: B0 twin not after A{t}.1.{L}')

    def test_random_is_repeatable_differs_by_node_and_run_and_ignores_cost(self):
        cells = S.cell_set('12-13')
        a = CO.reorder(cells, 'random', COSTS, node='n0', nodes=NODES, run_id='r1')
        self.assertEqual(a, CO.reorder(cells, 'random', COSTS, node='n0', nodes=NODES, run_id='r1'))
        self.assertNotEqual(a, CO.reorder(cells, 'random', COSTS, node='n1', nodes=NODES, run_id='r1'))
        self.assertNotEqual(a, CO.reorder(cells, 'random', COSTS, node='n0', nodes=NODES, run_id='r2'))
        self.assertNotEqual(a, cells)                     # it is not today's list
        self.assertEqual(a, CO.reorder(cells, 'random', {}, node='n0', nodes=NODES, run_id='r1'))
        self.assertEqual(a, CO.reorder(cells, 'random', COSTS, node='n0', nodes=['x', 'y'], run_id='r1'))

    def test_random_moves_a_twin_as_one_unit_and_orders_each_row_by_a_fixed_hash(self):
        # The order is a hash of (run, node, cell): pinned here so a change is noticed,
        # because a changed shuffle would silently change which node starts on which cell.
        got = CO.reorder(S.cell_set('12'), 'random', COSTS, node='n0', nodes=NODES, run_id='ready-1')
        self.assertEqual(text(got), ORDERS['12', 'random'])

    def test_an_unknown_cell_counts_as_the_dearest_and_is_never_kept_back(self):
        cells = S.cell_set('12')
        costs = dict(COSTS)
        del costs[('B', 12, 1, 2)]              # cheap in the ledger; now unknown
        for how in ('longest', 'balanced'):
            got = CO.reorder(cells, how, costs, node='n0', nodes=['n0'])
            self.assertLess(got.index(('B', 12, 1, 2)), 4, how)
        got = CO.reorder(cells, 'balanced', costs, node='n0', nodes=NODES)
        self.assertNotIn(('B', 12, 1, 2), got[-3:])

    def test_balanced_keeps_cheap_cells_for_the_end_of_each_row(self):
        for t in ('12', '13'):
            got = CO.reorder(S.cell_set(t), 'balanced', COSTS, node='n1', nodes=NODES)
            tail = [k for k in got[-3:]]
            self.assertTrue(all(COSTS[k] <= sorted(COSTS[c] for c in got)[len(got) // 4] for k in tail), (t, tail))

    def test_first_windows_are_balanced_with_three_nodes_in_any_start_order(self):
        # Spread = (dearest - cheapest) / mean of the estimated cost of each node's first
        # 5 claims. At t=12 one cell (A12.1.6 with its B0 twin, 104 of 199 ledger
        # core-hours) fills about half the row, so whoever takes it is far ahead: about
        # 0.94 is the least possible there. At t=13 no cell dominates.
        worst = {}
        for t in ('12', '13'):
            for how in CO.NAMES:
                worst[t, how] = max(first_window_spread(t, how, o) for o in itertools.permutations(NODES))
        for t in ('12', '13'):
            self.assertLess(worst[t, 'balanced'], worst[t, 'list'] * 0.7, (t, worst))
        self.assertLess(worst['12', 'balanced'], 1.4, worst)
        self.assertLess(worst['13', 'balanced'], 0.2, worst)

    def test_the_simulation_finishes_every_cell_and_counts_the_crash(self):
        cells = S.cell_set('12')
        for how in CO.NAMES:
            calm = S.simulate(cells, how, COSTS, COSTS, 3, stagger=300)
            rough = S.simulate(cells, how, COSTS, COSTS, 3, stagger=300, events=True)
            self.assertGreater(calm[0], 104 * 3600 / 32 / 3600 * 0.99, how)    # the dearest cell on one node
            self.assertGreaterEqual(rough[0] + 1e-9, calm[0] - 0.2, how)

    def test_a_job_tells_its_nodes_who_else_is_on_it(self):
        with open(os.path.join(REPO, 'cluster', 'jobs.py')) as f:
            src = f.read()
        self.assertIn("out['PISOT_CLAIM_NODES'] = ','.join(job['nodes'])", src)


if __name__ == '__main__':
    unittest.main()
