"""Scope, set quantifiers and endpoint tests for the section 10 review."""
from collections import Counter, defaultdict
from dataclasses import replace
from fractions import Fraction
from itertools import combinations_with_replacement, product
from math import comb
from pathlib import Path
import unittest

from coverage_check import Proof, record, root_claims
from numbers_exact import ROOTS, ends
from patterns import Layout, Pattern, children, initial
from test_circle import check, inside, unlift
from witness import verify


def placements(t, mask):
    """Place sorted free roots in gaps by assigning each an interval number."""
    sites = [i for i in (1, 2, 3) if mask & (1 << (i-1))]
    edges = [0, *sites, 4]
    free = t-len(sites)
    if free < 0:
        return
    for slots in combinations_with_replacement(range(len(sites)+1), free):
        lo = sum(sites)+sum(edges[i] for i in slots)
        hi = sum(sites)+sum(edges[i+1] for i in slots)
        yield tuple(slots.count(i) for i in range(len(sites)+1)), lo, hi


class CoverageMath(unittest.TestCase):
    def test_trace_and_fixed_q(self):
        # A genuine unit, but with trace +2. No trace -2 unit in this cell.
        p = [-1, -2, -2, -2, -2, -2, 1]
        self.assertEqual(inside(p), 5)
        self.assertEqual(check(p), ('B0', 2, 4))
        self.assertEqual([x+y for x,y in zip(p,p[::-1])], [0]+[-4]*5+[0])
        proof = Proof((2,'B0',4,0))
        claim = dict(type='claim', t=2, case='B0', L=4, mask=0, range=[4,4])
        proof.add(claim,'root')
        proof.add(dict(claim,type='claim2',A1=4),'pair')
        self.assertEqual(proof.report()['uncovered'],0)
        # Q=4*c5, so Q vanishes at each cut but U=4 does not.
        parent, = initial(proof.key,(0,0))
        q, = [p for p in children(parent,('g','c5')) if ('c5','q') in p.gst]
        for site in ('c5.0','c5.1'):
            q, = children(q,('cut',site))
        self.assertEqual(q.counts,(0,0,0))

    def test_order_must_be_refined(self):
        # Two Pisot units with the same mask and class, but opposite X1 signs.
        for middle in (-2,-1):
            p = [-1,-2,middle,-1,1]
            self.assertEqual(inside(p),3)
            self.assertEqual(check(p),('B0',1,3))
            h = [-a-b for a,b in zip(p,p[::-1])][1:-1]
            self.assertEqual(unlift(h),[-2*middle-6,3])
        r = dict(t=1,case='B0',L=3,mask=0,cls=[0,1],gst={},cuts=[],
                 counts=[1],wpos={},type='leaf',range=[2,4],den=3,
                 lden=1,x=[2,5],lam={'X1':1},nu=[0,0])
        with self.assertRaisesRegex(ValueError,'unknown sign'):
            verify(r)

    def test_initial_boxes(self):
        # Independent pointwise test of the two sum filters before any splits.
        for t,case,L,mask,cls in product(range(1,6),('A0','A1','B0','B1'),
                                        (1,2,3),range(8),product((0,1),repeat=2)):
            key = t,case,L,mask
            boxes = list(placements(t,mask))
            self.assertCountEqual([p.counts for p in initial(key,cls)],
                                  [entry[0] for entry in boxes])
            a,b = -2*t*L-1,2*t*L+1
            expected = set()
            for slots,lo,hi in boxes:
                # A pole at 4 adds four to the lower sum of companion roots.
                # A pole at 0 adds nothing. The last companion is unbounded.
                e,delta = int(case[0]=='A'),int(case[1])
                if 2*(lo+4*e) >= 2*(2*t+3*e+delta-2)-L:
                    continue
                if case=='B0' and not mask&2 and cls[0]:
                    continue
                for x in range(a,b+1):
                    total = 2*t*L-x
                    if (L*lo < total < L*hi if sum(slots) else total == L*lo):
                        expected.add(x)
            actual = Proof(key).open_values(cls,None,(a,b),empty_only=True)
            self.assertEqual(actual,sorted(expected),(key,cls))

    def test_no_free_coordinates(self):
        # Combined trace 17. An empty coordinate sum is exactly zero.
        groups = ('c5','c7','c11')
        cuts = tuple(sorted((r for g in groups for r in ROOTS[g]),key=ends))
        p = Pattern((10,'B0',2,0),(0,0),tuple(sorted((g,'w') for g in groups)),
                    cuts,(1,)*10+(0,),())
        self.assertEqual(Layout(p).possible(),(7,13))
        self.assertIsNone(Layout(replace(p,key=(10,'B0',3,0))).possible())
        q = replace(p,key=(10,'B0',1,0),counts=(0,)*11,
                    gst=tuple(sorted((g,'q') for g in groups)))
        self.assertEqual(Layout(q).possible(),(3,3))

    def test_quantifiers(self):
        # Synthetic premises, not verified witnesses. Isolate the range logic.
        key = (5,'A1',1,0)
        root, = initial(key,(0,0))
        splits = [('g','c5'),('g','c8')]
        parts = [list(children(root,by)) for by in splits]
        self.assertEqual([len(v) for v in parts],[3,4])
        self.assertEqual({q.cls for q in parts[1] if ('c8','q') in q.gst},
                         {(0,0),(1,0)})
        nodes = parts[0]+parts[1]
        for flags in product((False,True),repeat=7):
            covered = all(flags[:3]) or all(flags[3:])
            for second in (None,(-1,1)):
                proof = Proof(key)
                proof.splits[root].update(splits)
                for node,flag in zip(nodes,flags):
                    if flag:
                        proof.leaves[node].append((0,0,second))
                opened = proof.open_values((0,0),None,(-1,1))
                self.assertEqual(opened,[-1,1] if covered and second is None else [-1,0,1])
                pairs = proof.open_values((0,0),0,(-2,2))
                self.assertEqual(pairs,([-2,2] if second else []) if covered else list(range(-2,3)))
                self.assertEqual(proof.open_values((0,0),1,(-2,2)),list(range(-2,3)))

    def test_root_projection(self):
        # Formula (4) and positive sum of pole weights, restricted to integers.
        roots = root_claims()
        totals = Counter()
        complete = set()
        for t,c,L in {key[:3] for key in roots}:
            lower = L*(2+int(c[0]=='A')-int(c[1]))+L*L//2+1
            domain = set(range(lower,2*t*L))
            covered = domain.copy()
            for m in range(8):
                ranges = roots.get((t,c,L,m),[])
                values = {x for a,b in ranges for x in range(a,b+1)}
                self.assertTrue(values <= domain)
                covered &= values
            totals[t] += len(covered)
            if covered == domain:
                complete.add((t,c,L))
        self.assertEqual(totals,{14:3853,15:1865})
        self.assertEqual(complete,set(product([14],('A0','A1','B0','B1'),(7,8,9))))

    def test_published_projection(self):
        # Claim identities only. This reads neither leaves nor cloud results.
        data = Path(__file__).with_name('claims_l2_t14.jsonl').read_bytes()
        roots = root_claims()
        pairs = defaultdict(set)
        for r in map(record,data.splitlines()):
            t,c,L,x,m = (r[k] for k in ('t','case','L','A1','mask'))
            a,b = r['range']
            self.assertLessEqual(a,b)
            pairs[t,c,L,x,m].update(range(a,b+1))
        self.assertEqual((len(pairs),sum(map(len,pairs.values()))),(355,32118))
        excluded = Counter()
        sizes = Counter()
        for t,c,L,x in {k[:4] for k in pairs}:
            p = Fraction(2*t*L-x,L)
            base = L*comb(2*t,2)-(2*t-2)*L*p
            lo = base+L*(p*p-4*p)/2
            hi = base+L*(p*p-p*p/t)/2
            possible = set(range(lo//1+1,hi//1+1))
            common = possible.copy()
            for m in range(8):
                ranges = pairs.get((t,c,L,x,m),set())
                if any(a<=x<=b for a,b in roots.get((t,c,L,m),())):
                    self.assertFalse(ranges)
                else:
                    self.assertTrue(ranges < possible)
                    common &= ranges
            if (t,c,L,x)==(14,'A0',2,10):
                self.assertEqual(possible-common,set(range(25,30)))
                # Shift one inclusive range [-2,24] to [-1,25] in mask 1.
                original = pairs[t,c,L,x,1]
                changed = (original-{-2}) | {25}
                self.assertEqual(len(original),len(changed))
                self.assertEqual(possible-(changed & pairs[t,c,L,x,0]),
                                 {-2,26,27,28,29})
            excluded[L] += len(common)
            sizes[L] += len(possible)
        self.assertEqual(sizes,{2:970,3:2503,4:3857,5:4148,6:2390})
        self.assertEqual(excluded,{2:863,3:2207,4:3428,5:3794,6:2272})


if __name__ == '__main__':
    unittest.main()
