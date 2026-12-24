#!/usr/bin/env python3
"""Offline simulation of claim orders (PISOT_CLAIM_ORDER, claim_order.py). No cloud.

  python3 analysis/claim_order_sim.py [--t 12|13|12-13] [--perturb 0.5] [--trials 20]

Nodes of 32 cores claim cells from one queue, first come, first served, each in its own
claim order, with a window of 5 cells shared out over its cores. Costs are the committed
ledger's seconds on all cores (claim_order.load_costs). Scenarios: all nodes start
together; nodes start 5 minutes apart; and 5 minutes apart with the second node
preempted at 10 min for 5 min (it hands its cells back and keeps their progress) and the
third crashed at 20 min (its cells wait out a 30 min lease and lose the work since their
last 10-minute checkpoint). With --perturb, every cell's true cost is the ledger's times
a random factor exp(N(0, s)) while the orders still use the ledger, as when it is wrong.

A model, not a measurement: one cell may use every core of its node, splitting has no
overhead, and an A1 cell and its B0 twin are one unit (the B0 runs from A1's cache).
"""
import argparse
import math
import os
import random
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PIPE = os.path.join(os.path.dirname(HERE), 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
import claim_order as CO  # noqa: E402

# The cells worker.py searches with certified caps, in its own order (computed with
# worker.py at d1f14a0, 2026-12-24: its --only-cells report).
T12 = ('B12.1.2,A12.1.2,B12.0.2,A12.0.2,B12.1.3,A12.1.3,B12.0.3,A12.0.3,B12.1.4,A12.1.4,B12.0.4,'
       'A12.0.4,B12.1.5,A12.1.5,B12.0.5,A12.0.5,B12.1.6,A12.1.6,B12.0.6,A12.0.6,B12.1.7,A12.1.7,'
       'B12.0.7,A12.0.7,B12.0.8,A12.0.8')
T13 = ('B13.1.2,A13.1.2,B13.0.2,A13.0.2,B13.1.3,A13.1.3,B13.0.3,A13.0.3,B13.1.4,A13.1.4,B13.0.4,'
       'A13.0.4,B13.1.5,A13.1.5,B13.0.5,A13.0.5,B13.1.6,A13.1.6,B13.0.6,A13.0.6,B13.1.7,A13.1.7,'
       'B13.0.7,A13.0.7,B13.1.8,A13.1.8,B13.0.8,A13.0.8')
STRATEGIES = tuple(n for n in CO.NAMES if n != 'random')   # random has its own table: it varies by seed
CORES, WINDOW, LEASE, CKPT = 32, 5, 1800, 600


def cells(text):
    out = []
    for c in text.split(','):
        case, rest = c[0], c[1:]
        t, d, L = rest.split('.')
        out.append((case, int(t), int(d), int(L)))
    return out


def cell_set(t):
    return {'12': cells(T12), '13': cells(T13), '12-13': cells(T12) + cells(T13)}[t]


def unit_orders(pending, how, costs, nodes, run_id='sim'):
    """{node: [unit, ...]}: each node's claim order as units (A1 with its B0)."""
    units = {}
    for t in sorted({k[1] for k in pending}):
        for u in CO._units([k for k in pending if k[1] == t]):
            for k in u:
                units[k] = u
    out = {}
    for n in nodes:
        seen, order = set(), []
        for k in CO.reorder(pending, how, costs, node=n, nodes=nodes, run_id=run_id):
            u = units[k]
            if u not in seen:
                seen.add(u)
                order.append(u)
        out[n] = order
    return out


def first_windows(pending, how, costs, nodes, start_order):
    """Cost of each node's first window when nodes start one after another."""
    orders = unit_orders(pending, how, costs, nodes)
    taken, out = set(), {}
    for n in start_order:
        got = []
        for u in orders[n]:
            if len(got) == WINDOW:
                break
            if u not in taken:
                taken.add(u)
                got.append(u)
        out[n] = sum(costs.get(k, 0.0) for u in got for k in u)
    return out


def spread(values):
    values = list(values)
    m = statistics.mean(values)
    return (max(values) - min(values)) / m if m else 0.0


def simulate(pending, how, plan_costs, true_costs, n, stagger=0.0, events=False, dt=10.0,
             run_id='sim'):
    """Returns (finish h, idle h of the first node to finish, load spread)."""
    nodes = [f'n{i}' for i in range(n)]
    orders = unit_orders(pending, how, plan_costs, nodes, run_id)
    left = {u: sum(true_costs.get(k, 0.0) for k in u) for u in orders[nodes[0]]}
    saved = dict(left)                    # work left at the last checkpoint
    owner, done = {}, set()
    active = {x: [] for x in nodes}
    start = {x: i * stagger for i, x in enumerate(nodes)}
    down_until, crashed, lapse = {}, set(), {}
    work = {x: 0.0 for x in nodes}
    last_busy = {x: 0.0 for x in nodes}
    pre = (nodes[1], 600, 300) if events and n > 1 else None
    crash = (nodes[2], 1200) if events and n > 2 else None
    t = 0.0
    while len(done) < len(left) and t < 7 * 24 * 3600:
        if pre and abs(t - pre[1]) < dt / 2:
            for u in active[pre[0]]:          # a drain: progress kept, leases handed back
                owner.pop(u, None)
                saved[u] = left[u]
            active[pre[0]] = []
            down_until[pre[0]] = t + pre[2]
        if crash and abs(t - crash[1]) < dt / 2:
            x = crash[0]
            crashed.add(x)
            for u in active[x]:
                lapse[u] = t + LEASE
            active[x] = []
        for u, when in list(lapse.items()):
            if t >= when:                     # lease run out: back to the last checkpoint
                owner.pop(u, None)
                left[u] = saved[u]
                del lapse[u]
        if t > 0 and int(t) % CKPT == 0:
            for x in nodes:
                for u in active[x]:
                    saved[u] = left[u]
        for x in nodes:
            if x in crashed or t < start[x] or t < down_until.get(x, 0):
                continue
            while len(active[x]) < WINDOW:
                u = next((u for u in orders[x] if u not in done and u not in owner), None)
                if u is None:
                    break
                owner[u] = x
                active[x].append(u)
            if active[x]:
                share = CORES * dt / len(active[x])
                for u in list(active[x]):
                    used = min(share, left[u])
                    left[u] -= used
                    work[x] += used
                    if left[u] <= 1e-9:
                        done.add(u)
                        active[x].remove(u)
                        owner.pop(u, None)
                last_busy[x] = t + dt
        t += dt
    alive = [x for x in nodes if x not in crashed]
    finish = max(last_busy.values())
    first = min(alive, key=lambda x: last_busy[x])
    return finish / 3600, (finish - last_busy[first]) / 3600, spread(work[x] for x in alive)


def table(t='12-13', perturb=0.5, trials=10, counts=(2, 3, 4, 6, 8)):
    pending = cell_set(t)
    costs = CO.load_costs(PIPE)
    rows = []
    for how in STRATEGIES:
        for n in counts:
            res = {}
            for name, kw in (('together', {}), ('5 min apart', {'stagger': 300}),
                             ('apart + preempt + crash', {'stagger': 300, 'events': True})):
                res[name] = simulate(pending, how, costs, costs, n, **kw)
            pert = []
            for s in range(trials):
                rng = random.Random(1000 + s)
                true = {k: v * math.exp(rng.gauss(0, perturb)) for k, v in costs.items()}
                pert.append(simulate(pending, how, costs, true, n, stagger=300, events=True)[0])
            rows.append((how, n, res, statistics.median(pert), max(pert)))
    return rows


def random_table(t='12', seeds=200, counts=(3, 4)):
    """`random` over many seeds (a seed is a run id): for each node count and scenario,
    the median and the worst finish, and the share of draws worse than `list`."""
    pending = cell_set(t)
    costs = CO.load_costs(PIPE)
    rows = []
    for n in counts:
        for name, kw in (('together', {}),
                         ('apart + preempt + crash', {'stagger': 300, 'events': True})):
            base = simulate(pending, 'list', costs, costs, n, **kw)[0]
            finish, idle = [], []
            for s in range(seeds):
                f, i, _ = simulate(pending, 'random', costs, costs, n, run_id=f'seed{s}', **kw)
                finish.append(f)
                idle.append(i)
            rows.append((n, name, base, statistics.median(finish), max(finish),
                         statistics.median(idle), sum(f > base + 1e-9 for f in finish) / seeds))
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--random-seeds', type=int, default=0,
                    help='print the table for the random order over this many seeds (e.g. 200)')
    ap.add_argument('--t', default='12-13', choices=('12', '13', '12-13'))
    ap.add_argument('--perturb', type=float, default=0.5)
    ap.add_argument('--trials', type=int, default=10)
    ap.add_argument('--nodes', default='2,3,4,6,8')
    a = ap.parse_args()
    counts = tuple(int(x) for x in a.nodes.split(','))
    if a.random_seeds:
        print(f't={a.t}; hours on the ledger\'s scale; random order over {a.random_seeds} seeds')
        print('| Nodes | Scenario | list: finish | random: median finish | random: worst finish | '
              'random: median first idle | Draws worse than list |')
        print('|---|---|---|---|---|---|---|')
        for n, name, base, med, worst, idle, share in random_table(a.t, a.random_seeds, counts):
            print(f'| {n} | {name} | {base:.1f} | {med:.1f} | {worst:.1f} | {idle:.1f} | {share:.0%} |')
        return
    print(f't={a.t}; hours on the ledger\'s scale; last column: ledger costs x exp(N(0,{a.perturb})), '
          f'{a.trials} draws, apart + preempt + crash')
    print('| Order | Nodes | Together: finish / first idle / spread | 5 min apart: finish | '
          'Apart + preempt + crash: finish / first idle / spread | Wrong costs: median / worst finish |')
    print('|---|---|---|---|---|---|')
    for how, n, r, med, worst in table(a.t, a.perturb, a.trials, counts):
        a1, b1, c1 = r['together']
        a3, b3, c3 = r['apart + preempt + crash']
        print(f'| {how} | {n} | {a1:.1f} / {b1:.1f} / {c1:.2f} | {r["5 min apart"][0]:.1f} | '
              f'{a3:.1f} / {b3:.1f} / {c3:.2f} | {med:.1f} / {worst:.1f} |')


if __name__ == '__main__':
    main()
