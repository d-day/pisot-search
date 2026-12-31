"""A second calculation for the six disputed B0 leaves, independent of the checker."""
from fractions import Fraction as F
import json
from math import prod
from pathlib import Path
import tarfile
import unittest


def examples():
    archive = Path(__file__).resolve().parents[1]/'certs'/'sample_t14_L8.tgz'
    with tarfile.open(archive) as f:
        for cls,lines in [('00',[32,348,365,366,534]),('01',[25])]:
            name = f'root_t14_B0_L8_m0_c{cls}_49_51.jsonl'
            raw = f.extractfile(name).read().splitlines()
            for line in lines:
                yield cls,line,json.loads(raw[line-1])


def c7(i):
    # One sign change in each of (0,1), (1,2), (2,4) accounts for the cubic.
    def positive(x):
        return x**3-5*x**2+6*x-1 > 0
    l,h = F(i),F(i+1)
    for _ in range(85):
        m = (l+h)/2
        if positive(l)==positive(m):
            l = m
        else:
            h = m
    return l,h


def series(x):
    # For 1 <= x <= 2 bound the tail by a geometric series.
    z = (x-1)/(x+1)
    s = 2*sum(z**j/j for j in range(1,48,2))
    return s,s+2*z**49/(49*(1-z*z))


def log_interval(x):
    k = x.numerator.bit_length()-x.denominator.bit_length()
    if x < F(2)**k:
        k -= 1
    unit = F(2)**(k-80)
    n = x//unit
    lo = series(F(n,2**80))[0]
    hi = series(F(n+1,2**80))[1]
    a,b = series(F(2))
    return lo+min(k*a,k*b),hi+max(k*a,k*b)


def derivative(z,others):
    # Derivative of a product divided by the product, by the product rule.
    p,d = 1,0
    for root in others:
        d,p = d*(z-root)+p,p*(z-root)
    return F(d,p)


def arithmetic(r):
    """Enclose the maximum of the affine tangent over each of two boxes."""
    y,v = r['x'][:14],r['x'][14:]
    D = r['den']
    u,w = (F(n,r['lden']) for n in r['nu'])
    gy = [u+D*derivative(i,v) for i in y]
    gv = [w+D*derivative(j,y) for j in v]
    n = F(2*8**14*prod(abs(i-j) for i in y for j in v), D**196)
    log = log_interval(n)
    constant = -196-u*(28-F(r['range'][1],8))-22*w
    cuts = {'s1':(1,1),'s2':(2,2),'c7.0':c7(0),'c7.1':c7(1)}
    edges = [(0,0),*(cuts[s] for s in r['cuts']),(4,4)]
    intervals = [(a,b) for a,b,count in zip(edges,edges[1:],r['counts'])
                 for _ in range(count)]
    below = [a for a,b in intervals]
    above = [b for a,b in intervals]
    # y_i < v_i < y_{i+1}. The last root has no right neighbour.
    cap = tuple(22-sum(a[1-i] for a in below[:-1]) for i in (0,1))
    terms = list(zip(gy,below,above))+list(zip(gv[:-1],below,above[1:]))
    def box(last):
        bounds = [constant+val for val in log]
        for c,a,b in terms+[(gv[-1],below[-1],last)]:
            pair = [c*x for x in (a if c<0 else b)]
            bounds[0] += min(pair)
            bounds[1] += max(pair)
        return bounds
    return box((22,22)),box(cap),cap,gv[-1]


class LastRoot(unittest.TestCase):
    def test_six(self):
        from witness import verify
        for cls,line,r in examples():
            with self.subTest(cls=cls,line=line):
                self.assertEqual((r['t'],r['case'],r['L'],r['mask']),(14,'B0',8,0))
                self.assertEqual((r['gst'],r['wpos']),({'c7':'n'},{}))
                self.assertEqual(r['lam'],{'n':r['lden']})
                self.assertFalse(r.get('kap'))
                self.assertGreater(r['nu'][0],0)
                y,v = r['x'][:14],r['x'][14:]
                self.assertTrue(all(a<b for a,b in zip(y,v)))
                self.assertTrue(all(a<b for a,b in zip(v,y[1:])))
                old,new,cap,g = arithmetic(r)
                self.assertGreater(g,0)
                self.assertLess(cap[1],22)
                self.assertGreater(old[0],0)
                self.assertLess(new[1],-11)
                self.assertLess(new[1]-new[0],F(1,10**15))
                _,scaled = verify(r)
                self.assertLessEqual(new[0],scaled/r['lden'])
                self.assertLessEqual(scaled/r['lden'],new[1])


if __name__=='__main__':
    unittest.main()
