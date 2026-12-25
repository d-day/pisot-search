"""The order in which a node tries to claim cells (PISOT_CLAIM_ORDER).

Every node builds the same list of its run's cells (worker.py: lowest t first, then L,
then B1, A1, B0, A0) and claims from the front, first come, first served. So the
first node up takes the front of the list, whatever the cells cost. This module
reorders that list for one node; worker.py calls it only when PISOT_CLAIM_ORDER is set
to something other than `list`, so the default is untouched.

  list      today's order (the default).
  longest   the dearest cells first, dealt by rank: node k of n starts with the k-th,
            (k+n)-th, ... dearest, then the rest dearest first, so the dearest cells
            start at once on different nodes (longest processing time first).
  balanced  for test and readiness runs: the cells are dealt to the run's nodes in a
            snake draft, so each node's first cells and its share cost about the same,
            and a few of the cheapest (one per node, at most a tenth of the cost) are
            kept back for the end of the row, so cells are still free when a crashed
            node's leases lapse and the row ends with short cells.

  random    cost is ignored: each row's cells are shuffled with a seed from (run id, node
            name, cell), so a run can be repeated and every node has its own order.
            The baseline for runs that must not depend on the ledger. A bad draw can
            still give one node the heavy cells.

Rules every order keeps:
  * rows stay in order: cells of a lower t always come first (pick_order);
  * an A1 cell is followed by its B0 twin, which shares its enumeration (_b0_waits);
  * the same cells, each once: only the order changes.

The cost of a cell is the committed ledger's `elapsed` (seconds of search on all cores,
q_search_results.jsonl and ledger/t*/), a good guide to which cells are dear but not to
how long they take on current code. A cell with no ledger entry counts as the dearest
of its row, so an unknown cell starts early instead of ending a run late.
"""
import glob
import gzip
import hashlib
import json
import math
import os

NAMES = ('list', 'longest', 'balanced', 'random')   # add a new order here and in _order_row
RESERVE = 0.10        # balanced: share of a row's cost kept back for the end


def load_costs(base):
    """{(case, t, delta, L): seconds} from the committed ledger under base."""
    out = {}
    paths = [os.path.join(base, 'q_search_results.jsonl')]
    for p in paths:
        try:
            with open(p) as f:
                for line in f:
                    try:
                        r = json.loads(line)
                        out[(r['case'], r['t'], r['delta'], r['L'])] = float(r['elapsed'])
                    except (ValueError, KeyError, TypeError):
                        continue
        except OSError:
            pass
    for p in sorted(glob.glob(os.path.join(base, 'ledger', 't*', '*.json.gz'))):
        try:
            with gzip.open(p) as f:
                r = json.load(f)
            out.setdefault((r['case'], r['t'], r['delta'], r['L']), float(r['elapsed']))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


def _units(row):
    """Cells of one row as claim units: an A1 cell carries its B0 twin after it."""
    keys = set(row)
    twin_of = {('B', t, 0, L): ('A', t, 1, L) for (c, t, d, L) in row if (c, d) == ('A', 1)}
    units = []
    for k in row:
        if k in twin_of and twin_of[k] in keys:
            continue                      # placed after its A1
        if (k[0], k[2]) == ('A', 1) and ('B', k[1], 0, k[3]) in keys:
            units.append((k, ('B', k[1], 0, k[3])))
        else:
            units.append((k,))
    return units


def _cost(unit, costs, unknown):
    return sum(costs.get(k, unknown) for k in unit)


def _seed(*parts):
    return int(hashlib.sha256('|'.join(map(str, parts)).encode()).hexdigest()[:16], 16)


def slot(node, nodes):
    """(this node's place, number of nodes): its index in the run's node list, or a
    place from a hash of its name when the list does not name it."""
    nodes = [n for n in nodes if n]
    if node in nodes:
        return nodes.index(node), len(nodes)
    n = max(1, len(nodes))
    return _seed('slot', node) % n, n


def _order_row(units, how, cost, node, nodes, run_id, share=None):
    if how == 'random':
        # Cost is ignored. A hash of (run, node, cell) gives each node its own fixed shuffle,
        # the same on every machine and every Python version (no random module involved).
        return sorted(units, key=lambda u: _seed('random', run_id, node, u[0]))
    idx = {u: i for i, u in enumerate(units)}
    dear = sorted(units, key=lambda u: (-cost[u], idx[u]))
    if how == 'longest':
        k, n = slot(node, nodes)
        own = dear[k::n]                   # dealt by rank: the k-th, (k+n)-th, ... dearest
        return own + [u for u in dear if u not in own]
    if how == 'balanced':
        k, n = slot(node, nodes)
        reserve = [u for u in dear if share.get(u) == 'reserve']
        rest = [u for u in dear if u not in reserve]
        out = [u for u in rest if share.get(u) == k]
        for j in range(1, n):              # then help the others from the cheap end of their share
            out += list(reversed([u for u in rest if share.get(u) == (k + j) % n]))
        return out + reserve
    raise ValueError(how)


def _shares(plan, nodes, node):
    """balanced: {unit: node place, or 'reserve'}. The cheapest units of each row, up to
    RESERVE of its cost and one per node, are kept back for the end of the row (never
    an unknown cell).
    The rest is dealt row by row, lowest t first, in a snake draft."""
    _, n = slot(node, nodes)
    share, load = {}, [0.0] * n
    for t in sorted(plan):
        units, cost, sure = plan[t]
        total, kept, before = sum(cost.values()), 0.0, len(share)
        for u in sorted(units, key=lambda u: cost[u]):
            if u not in sure or kept + cost[u] > RESERVE * total or len(share) - before >= n:
                break
            share[u] = 'reserve'
            kept += cost[u]
        idx = {u: i for i, u in enumerate(units)}
        rest = sorted((u for u in units if u not in share), key=lambda u: (-cost[u], idx[u]))
        # A snake draft: each round the nodes pick in turn, dearest first, and the order
        # of turns reverses every round; the first pick of a row goes to the node with
        # the least so far. So every node's first cells, and its whole share, cost about
        # the same.
        turns = sorted(range(n), key=lambda b: (load[b], b))
        for r in range(0, len(rest), n):
            for b, u in zip(turns if (r // n) % 2 == 0 else turns[::-1], rest[r:r + n]):
                share[u] = b
                load[b] += cost[u]
    return share


def reorder(pending, how, costs, node='', nodes=(), run_id=''):
    """pending in the order `how` gives for this node. Same cells, rows in order."""
    if how in ('', 'list'):
        return list(pending)
    if how not in NAMES:
        raise ValueError(f'PISOT_CLAIM_ORDER={how!r}: use one of {", ".join(NAMES)}')
    rows = {}
    for k in pending:
        rows.setdefault(k[1], []).append(k)
    plan = {}
    for t in sorted(rows):
        units = _units(rows[t])
        known = [costs[k] for k in rows[t] if k in costs]
        unknown = max(known) if known else 1.0
        cost = {u: _cost(u, costs, unknown) for u in units}
        sure = {u for u in units if all(k in costs for k in u)}
        plan[t] = (units, cost, sure)
    share = _shares(plan, nodes, node) if how == 'balanced' else None
    out = []
    for t in sorted(rows):
        units, cost, _ = plan[t]
        for u in _order_row(units, how, cost, node, list(nodes), run_id, share):
            out += list(u)
    assert sorted(out) == sorted(pending)
    return out
