"""Branch and bound over ordering patterns for the root-coordinate program (float, exploration).

Family 'old': X_j >= xmin_j at the five sites (parity classes), pole numerators, n >= 1.
Family 'new': old + |W~(j)| >= 1 where the parity link  Q~ = y W~ (mod 2)  forces W~(j) odd,
              + pole / stripped-site numerators from the same link.
A parity class is (parE, parO): parity of X_0,X_2,X_4 and of X_1,X_3 (1 = odd, 0 = even)."""
import math
import numpy as np
from model import Model


def site_rules(case, mask, parE, parO, family):
    """returns xmin {site: bound}, wmin {site: bound} for a parity class, or None if the class is impossible."""
    e = int(case[0] == 'A'); dl = int(case[1])
    J = [j for j in (1, 2, 3) if (mask >> (j-1)) & 1]
    B0 = (e == 0 and dl == 0)
    if B0 and 2 not in J and parE == 1:
        return None
    xmin = {}
    for j in (0, 2, 4): xmin[j] = 1.0 if parE else 2.0
    for j in (1, 3): xmin[j] = 1.0 if parO else 2.0
    # parities of Q(j) at non-stripped sites
    Qodd = {}
    for j in (0, 2, 4):
        if j in J: Qodd[j] = None
        else: Qodd[j] = bool(parE) and all((j - jj) % 2 for jj in J)
    for j in (1, 3):
        if j in J: Qodd[j] = None
        else: Qodd[j] = bool(parO) and all((j - jj) % 2 for jj in J)
    wmin = {}
    new = family == 'new'
    # poles at the endpoints
    if dl:
        wmin[0] = 2.0 if case == 'A1' else (1.0 if Qodd[0] else 2.0)
    if e:
        wmin[4] = 2.0 if case == 'A1' else (1.0 if Qodd[4] else 2.0)
    # stripped sites: nu_j^2 = c_j W(j)^2 / 4 >= 1 (old);  new: W(j) even and nonzero at j = 1, 3; W(2) = Q~'(2) mod 2
    cj = {'A0': lambda j: j, 'A1': lambda j: 1, 'B0': lambda j: j*(4-j), 'B1': lambda j: 4-j}[case]
    for j in J:
        old = 2.0/math.sqrt(cj(j))
        if not new:
            wmin[j] = old
        elif j in (1, 3):
            wmin[j] = 2.0
        else:
            wmin[j] = 1.0 if B0 else 2.0
        wmin[j] = max(wmin[j], old)
    if new:
        for j in (1, 3):
            if Qodd[j]: wmin[j] = 1.0
        if case in ('A0', 'B1'):
            for j in (0, 2, 4):
                if j not in wmin and Qodd[j]: wmin[j] = 1.0
    return xmin, wmin


class Node:
    def __init__(self, cuts, counts, wpos):
        self.cuts, self.counts, self.wpos = list(cuts), list(counts), dict(wpos)

    def key(self):
        return (tuple(self.cuts), tuple(self.counts), tuple(sorted(self.wpos.items())))


def solve_node(case, L, t, mask, A1, node, xmin, wmin):
    e = int(case[0] == 'A'); dl = int(case[1])
    J = [j for j in (1, 2, 3) if (mask >> (j-1)) & 1]
    xa = {j: b for j, b in xmin.items() if j in (0, 4) or j in node.cuts}
    wa = {}
    for j, b in wmin.items():
        if j in J or (j == 0) or (j == 4 and e) or j in node.wpos:
            wa[j] = b
    M = Model(case, L, t, mask, A1, node.cuts, node.counts, wpos=node.wpos, xmin=xa, wmin=wa)
    st, val, r = M.solve()
    return M, st, val, r, xa, wa


def root_value(case, L, t, mask, A1, parE, parO, family='new', floor=-30.0, verbose=False, maxnodes=4000):
    """max over all patterns of the program value (2 log n units); returns (value, info)."""
    rules = site_rules(case, mask, parE, parO, family)
    if rules is None:
        return -math.inf, None
    xmin, wmin = rules
    e = int(case[0] == 'A'); dl = int(case[1])
    J = [j for j in (1, 2, 3) if (mask >> (j-1)) & 1]
    tf = t - len(J); m = t + e + dl
    best = (floor, None)
    # initial nodes: cuts = J, all count splits
    def splits(total, parts):
        if parts == 1:
            yield [total]; return
        for a in range(total+1):
            for rest in splits(total-a, parts-1):
                yield [a] + rest
    stack = [Node(J, c, {}) for c in splits(tf, len(J)+1)]
    nsolved = 0
    while stack:
        node = stack.pop()
        nsolved += 1
        if nsolved > maxnodes:
            break
        M, st, val, r, xa, wa = solve_node(case, L, t, mask, A1, node, xmin, wmin)
        if st != 'ok' or val <= best[0]:
            continue
        x = r['x']; sv = M.site_values(x)
        # violated constraints that are not yet in the model
        viol = []
        for j, b in xmin.items():
            if j not in xa and sv[j]['X'] < b*(1-1e-7):
                viol.append((math.log(b/sv[j]['X']), 'X', j))
        for j, b in wmin.items():
            if j not in wa and abs(sv[j]['W']) < b*(1-1e-7):
                viol.append((math.log(b/max(abs(sv[j]['W']), 1e-300)), 'W', j))
        if not viol:
            best = (val, dict(node=node, x=x, sv=sv, lam={c.name: l for c, l in zip(M.cons, r['lam'])}, F=M.F,
                              roots=M.roots(x)))
            if verbose:
                print('   new best %.4f' % val, node.cuts, node.counts, node.wpos, flush=True)
            continue
        viol.sort(reverse=True)
        _, kind, j = viol[0]
        if j not in (0, 4) and j not in node.cuts:
            # cut the y-roots at site j
            edges = [0] + node.cuts + [4]
            a = max(i for i in range(len(edges)-1) if edges[i] < j)
            c = node.counts[a]
            yf = x[:M.tf]
            base = sum(node.counts[:a])
            below = int(np.sum(yf[base:base+c] < j))
            order = sorted(range(c+1), key=lambda s: -abs(s-below))      # nearest split is popped first
            for sp in order:
                cuts = node.cuts[:a] + [j] + node.cuts[a:]
                counts = node.counts[:a] + [sp, c-sp] + node.counts[a+1:]
                stack.append(Node(cuts, counts, node.wpos))
        else:
            # position of the W-site j among the v-roots
            if j == 4:
                opts = [m-1, m]
            else:
                edges = [0] + node.cuts + [4]
                a = edges.index(j)
                nq = dl + sum(node.counts[:a]) + sum(1 for jj in J if jj < j)      # roots of Q~ below j
                opts = [o for o in (nq-1, nq) if 0 <= o <= m]
            for o in opts:
                wp = dict(node.wpos); wp[j] = o
                stack.append(Node(node.cuts, node.counts, wp))
    return best[0], dict(best=best[1], nodes=nsolved)
