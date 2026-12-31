"""Small algebra, format, coverage and single-witness tests, no grid traversal."""
from fractions import Fraction as F
import tarfile
import unittest

from coverage_check import Proof, record, root_claims
from numbers_exact import BOUND, POLY, evaluate, log_upper, resultant, upper
from patterns import CLASSES, Layout, Pattern, children, initial
from run import SAMPLE
from witness import moment, verify


class Independent(unittest.TestCase):
    def setUp(self):
        self.key = (4,'A0',2,0)
        self.root = next(initial(self.key,(0,0)))

    def test_algebra(self):
        for label,(a,b) in BOUND.items():
            p = POLY[label.split('.')[0]]
            self.assertLess(evaluate(p,a)*evaluate(p,b),0)
        self.assertEqual(resultant('c5','c10'),4)
        self.assertEqual(upper({'c5.0':1,'c10.1':1,'s4':-1}),0)
        self.assertEqual(upper({'c8.0':-1,'c8.1':-1,'s4':1}),0)
        self.assertEqual(upper({f'c7.{i}':1 for i in range(3)}),5)
        self.assertLess(log_upper(F(1,2)),F(-69,100))
        self.assertGreater(log_upper(F(2)),F(69,100))

    def test_endpoint_exceptions(self):
        for case,j in [('A0',4),('B1',0)]:
            p = next(initial((4,case,2,0),(1,0)))
            self.assertEqual(p.limits()[1][j],1)
        self.assertIsNone(next(initial((4,'B0',2,0),(1,0))).limits())
        p = next(initial((4,'B0',2,2),(1,0)))
        self.assertEqual(p.limits()[1][2],1)

    def test_class_preimages(self):
        for g,side in [('c8',0),('c16',0),('c12',1),('c24',1),('c5',None)]:
            for cls in CLASSES:
                p = next(initial((8,'A0',2,0),cls))
                actual = {q.cls for q in children(p,('g',g)) if (g,'q') in q.gst}
                expected = {c for c in CLASSES if tuple(0 if i==side else c[i]
                                                        for i in range(2))==cls}
                self.assertEqual(actual,expected)

    def test_splits(self):
        cut = list(children(self.root,('cut','s1')))
        self.assertEqual([q.counts for q in cut],[(i,4-i) for i in range(5)])
        with self.assertRaises(ValueError):
            list(children(cut[1],('w','s1')))
        with self.assertRaises(ValueError):
            list(children(self.root,('cut','r1/2')))
        self.assertEqual(len(list(children(self.root,('cut','r1/3')))),5)
        p = next(children(self.root,('g','m4')))
        self.assertTrue(all('m4' not in dict(q.gst) for q in children(p,('g','c5'))
                            if ('c5','q') in q.gst))

    def test_intersection(self):
        proof = Proof(self.key)
        proof.splits[self.root].add(('g','c5'))
        children_list = list(children(self.root,('g','c5')))
        for p in children_list:
            proof.leaves[p].append((3,4,None))
        self.assertEqual(proof.open_values((0,0),None,(3,4)),[])
        proof.leaves[children_list[0]] = [(4,4,None)]
        self.assertEqual(proof.open_values((0,0),None,(3,4)),[3])
        proof.leaves[self.root].append((3,3,(5,6)))
        self.assertEqual(proof.open_values((0,0),3,(4,7)),[4,7])
        self.assertEqual(proof.open_values((0,0),None,(3,4)),[3])

    def test_strict_boundary(self):
        r = dict(type='leaf',case='A0',t=4,L=2,mask=0,cls=[0,0],cuts=[],counts=[4],
                 gst={},wpos={},den=1,lden=1,lam={},nu=[-1,0],range=[16,16],
                 kap={str(i):1 for i in (0,2,4,6)})
        self.assertEqual(verify(r)[1],0)
        with self.assertRaises(ValueError):
            verify(dict(r,kap={}))
        with self.assertRaises(ValueError):
            verify(dict(r,range=[15,16]))
        self.assertEqual(moment(2,1,1,2),5)

    def test_real_witness(self):
        with tarfile.open(SAMPLE) as f:
            r = record(f.extractfile('root_t14_A0_L8_m0_c00_57_59.jsonl').readline())
        self.assertLess(verify(r)[1],0)
        with self.assertRaisesRegex(ValueError,'negative'):
            verify(dict(r,lam={'n':-1}))
        r['x'][0] = r['x'][14]
        with self.assertRaisesRegex(ValueError,'interlacing'):
            verify(r)

    def test_last_root_with_cut(self):
        # v5 < 4 by the cut, but sum v = 6 and the first four exceed
        # 0 + 1 + 1 + 1. With v5 <= 3 the strict witness closes at zero.
        r=dict(type='leaf',t=4,case='B1',L=2,mask=0,cls=[1,0],gst={},cuts=['s1','s2'],
               counts=[0,3,1],wpos={'s4':5},den=1,lden=2,lam={},nu=[2,-2],range=[3,3],
               kap={'10':2,'12':2,'14':2,'16':3},x=[])
        self.assertEqual(verify(r)[1],0)
        with self.assertRaisesRegex(ValueError,'nonnegative'):
            verify(dict(r,range=[3,4]))

    def test_intermediate_split(self):
        with tarfile.open(SAMPLE) as f:
            rows = f.extractfile('root_t14_A0_L8_m0_c11_60_66.jsonl')
            for _ in range(133):
                line = rows.readline()
        r = record(line)
        self.assertEqual(r['by'],['cut','c5.1'])
        parent = Pattern.read(r)
        self.assertFalse(Layout(parent).ready)
        parts = list(children(parent,r['by']))
        self.assertEqual([p.counts for p in parts],[(1,6,i,7-i) for i in range(8)])
        self.assertTrue(all(Layout(p).ready for p in parts))
        self.assertEqual(sum(Layout(p).possible() is None for p in parts),2)

    def test_deleted_c5_split(self):
        key = (14,'A0',8,0)
        proof = Proof(key)
        target = 'root_t14_A0_L8_m0_c11_60_66.jsonl'
        removed = []
        with tarfile.open(SAMPLE) as archive:
            for entry in archive:
                if not entry.name.startswith('root_t14_A0_L8_m0_c11_'):
                    continue
                for i,line in enumerate(archive.extractfile(entry),1):
                    r = record(line)
                    source = f'{entry.name}:{i}'
                    if entry.name==target and i==133:
                        removed.append((r,source))
                    else:
                        proof.add(r,source)
        (cut,source), = removed
        self.assertEqual((cut['type'],cut['by']),('split',['cut','c5.1']))
        self.assertEqual((proof.checked,proof.failed),(197,0))
        self.assertEqual(proof.open_values((1,1),None,(57,223)),list(range(60,67)))
        proof.add(cut,source)
        self.assertEqual(proof.open_values((1,1),None,(57,223)),[])

    def test_report(self):
        self.assertEqual(root_claims()[14,'A0',8,0],[(57,223)])
        p = Proof((15,'A0',2,2))
        self.assertEqual(p.open_values((1,1),None,(57,57),True),[])
        with self.assertRaises(ValueError):
            record('{"t":14,"t":15}')


if __name__=='__main__':
    unittest.main()
