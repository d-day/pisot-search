"""Offline checks for deep prefix splitting (E1..EK) and resume fan-out.

Run:  python3 analysis/test_split_deep.py
Needs sympy and mpmath (q_search imports them); skipped with a message if not.

* _split_spec / _continue_specs partition a box of prefixes exactly
  (every point covered once), down to depth 6, starting from classic 3-range
  specs and resume dicts as found in existing checkpoints.
* _emax_prefix (the finite hi used when a new level is padded in) is never
  below L*e_k for random root sets y in (0,4)^t.
* PISOT_SPLIT_DEPTH=0 keeps the old behaviour.
"""
import itertools, math, os, random, sys
from fractions import Fraction

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, 'muse-resume', 'pipeline'))

try:
    import q_search as q
except ImportError as e:  # pragma: no cover
    print(f'[skip] {e} (pip install -r cluster/requirements.txt)')
    sys.exit(0)

V = 3        # values per level in the synthetic box
DEPTH = 6
T, L, CEIL = 12, 2, Fraction(22)


def contains(ranges, p):
    for j, (lo, hi) in enumerate(ranges):
        if p[j] < lo or (hi is not None and p[j] > hi):
            return False
    return True


def covered(spec, p):
    """Points a spec enumerates: its ranges, and with a resume cursor c only
    prefixes at or after c (enum_q restarts the subtree at c)."""
    if not contains(q._spec_ranges(spec), p):
        return False
    c = q._spec_resume(spec)
    return c is None or tuple(p[:len(c)]) >= tuple(c)


BOX = list(itertools.product(range(1, V + 1), repeat=DEPTH))


def assert_partition(parent_points, specs, what):
    for p in parent_points:
        n = sum(covered(s, p) for s in specs)
        assert n == 1, f'{what}: point {p} covered {n} times by {specs}'
    for s in specs:
        for p in BOX:
            if covered(s, p):
                assert p in parent_points, f'{what}: {s} covers {p} outside parent'


class FlatBounds:
    """Pad new levels with [1, V] instead of the real Maclaurin bound, so the
    synthetic box is the whole universe."""
    def __enter__(self):
        self.saved = q._emax, q._emax_prefix
        q._emax = lambda t, L, c, k: V
        q._emax_prefix = lambda t, L, c, k, spec: V
    def __exit__(self, *a):
        q._emax, q._emax_prefix = self.saved


def test_split_partitions_to_depth():
    rng = random.Random(1)
    with FlatBounds():
        for start in ([[1, V], [1, V], [1, None]], [[2, 2], [1, 3], [1, None]]):
            pts = {p for p in BOX if contains(start, p)}
            leaves, work = [], [start]
            while work:
                s = work.pop()
                kids = q._split_spec(s, T, L, CEIL, depth=DEPTH)
                if kids is None or (len(s) >= 4 and rng.random() < 0.15):
                    leaves.append(s)
                    continue
                a, b = kids
                assert {p for p in pts if contains(a, p)}.isdisjoint(
                    {p for p in pts if contains(b, p)})
                work += kids
            assert_partition(pts, leaves, f'split from {start}')
            assert max(len(s) for s in leaves) == DEPTH
            # atomic leaves are exactly the single points of the depth-6 prefix
            assert all(lo == hi for s in leaves if q._split_spec(s, T, L, CEIL, depth=DEPTH) is None
                       for lo, hi in s)
    print(f'[ok] _split_spec partitions the box down to E{DEPTH}')


def test_continue_specs_partition_remainder():
    rng = random.Random(2)
    with FlatBounds():
        for trial in range(200):
            # a spec as it might sit in a checkpoint: 3 classic ranges or deeper
            k = rng.choice([3, 3, 4, 5, 6])
            ranges = []
            for j in range(k):
                lo = rng.randint(1, V)
                hi = rng.choice([None, rng.randint(lo, V)])
                ranges.append([lo, hi])
            prior = None
            if rng.random() < 0.3:      # already a resume spec
                n0 = rng.randint(1, DEPTH)
                prior = [rng.randint(r[0], r[1] or V) if j < k else rng.randint(1, V)
                         for j, r in enumerate(ranges + [[1, V]] * (n0 - k))][:n0]
            spec = {'ranges': ranges, 'resume': prior} if prior else ranges
            todo = [p for p in BOX if covered(spec, p)]
            if not todo:
                continue
            # enum_q stops at some point of its remaining work, cursor depth n
            stop = rng.choice(todo)
            n = rng.randint(1, DEPTH)
            cursor = list(stop[:n])
            # A resumed run stops strictly past its own cursor: enum_q checks
            # the clock every 4096 loop steps counted from 0 per process, so
            # it cannot stop while still walking down the old cursor path.
            if prior and (tuple(cursor) < tuple(prior[:n]) or
                          (n <= len(prior) and tuple(cursor) == tuple(prior[:n]))):
                continue
            remainder = {p for p in todo if tuple(p[:n]) >= tuple(cursor)}
            for depth in (0, 3, 4, 6):
                kids = q._continue_specs(spec, cursor, T, L, CEIL, depth=depth)
                assert q._spec_resume(kids[0]) == cursor
                assert all(not isinstance(s, dict) for s in kids[1:])
                assert len(kids) <= 1 + min(n, depth)
                assert_partition(remainder, kids, f'continue {spec} at {cursor} depth {depth}')
                # a plain piece can be split further; the parts still partition it
                for s in kids[1:]:
                    sub = q._split_spec(s, T, L, CEIL, depth=DEPTH)
                    if sub:
                        assert_partition({p for p in BOX if contains(s, p)}, sub, 'resplit')
    print('[ok] _continue_specs covers exactly the remainder after a cursor')


def esym(ys):
    e = [1.0] + [0.0] * len(ys)
    for y in ys:
        for k in range(len(ys), 0, -1):
            e[k] += e[k - 1] * y
    return e


def test_emax_prefix_is_safe():
    rng = random.Random(3)
    checked = 0
    for _ in range(4000):
        t = rng.randint(4, 16)
        L = rng.randint(2, 8)
        ys = [rng.uniform(0, 4) * rng.random() ** 2 for _ in range(t)]
        ceil = Fraction(int(sum(ys) * 4) + 1, 4)   # e1 < ceiling, as in the search
        e = esym(ys)
        for k in range(2, t + 1):
            spec = [[1, None]] * (k - 1)
            hi1 = math.ceil(L * e[k - 1])
            lo2 = math.floor(L * e[k - 2]) if k > 2 else 1
            if hi1 < 1 or lo2 < 1:
                continue
            spec[k - 2] = [1, hi1]
            if k > 2:
                spec[k - 3] = [lo2, None]
            b = q._emax_prefix(t, L, ceil, k, spec)
            assert L * e[k] <= b, (t, L, k, ys, L * e[k], b)
            assert b <= q._emax(t, L, ceil, k)
            checked += 1
    print(f'[ok] _emax_prefix >= L*e_k on {checked} random (t, L, k, roots)')


def test_legacy_depth_zero_and_checkpoints():
    old = os.environ.get('PISOT_SPLIT_DEPTH')
    try:
        os.environ['PISOT_SPLIT_DEPTH'] = '0'
        assert q._split_depth(13) == 0
        legacy = [[5, 5], [7, 7], [3, 3]]
        assert q._split_spec(legacy, 13, 3, Fraction(41, 2)) is None
        r = q._continue_specs(legacy, [5, 7, 3, 9, 2], 13, 3, Fraction(41, 2))
        assert r == [{'ranges': legacy, 'resume': [5, 7, 3, 9, 2]}]
        os.environ['PISOT_SPLIT_DEPTH'] = '6'
        assert q._split_depth(13) == 6 and q._split_depth(5) == 4 and q._split_depth(3) == 3
        kids = q._split_spec(legacy, 13, 3, Fraction(41, 2))
        assert kids[0][:3] == legacy and kids[1][:3] == legacy
        assert kids[0][3][0] == 1 and kids[1][3][0] == kids[0][3][1] + 1
        os.environ.pop('PISOT_SPLIT_DEPTH')
        assert q._split_depth(13) == q.SPLIT_DEPTH_DEFAULT
    finally:
        if old is None:
            os.environ.pop('PISOT_SPLIT_DEPTH', None)
        else:
            os.environ['PISOT_SPLIT_DEPTH'] = old
    print('[ok] PISOT_SPLIT_DEPTH=0 is the old behaviour; 3-range specs deepen to E4')


if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
    print('all checks passed')
