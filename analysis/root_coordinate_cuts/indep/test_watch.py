"""Independent arithmetic for four watch leaves and the missing-file list.

To regenerate the table, read the original claims_report.json as the sole
argument. No calls to the general tangent, polynomial table or box builder.
"""
from collections import defaultdict
import csv
from fractions import Fraction as F
import hashlib
import json
from math import prod
from pathlib import Path
import re
import sys
import unittest

from test_b0 import log_interval  # independent rational series, no checker calls

HERE = Path(__file__).resolve().parent
REPORT_HASH = '16ec558b0d972a3e86f81a4c71eb58b850cd705c0a3e5fe36e5b271fcb48d335'


def watch(r):
    """Use derivatives of the products and the explicit A0 boxes."""
    y = [F(i,r['den']) for i in r['x'][:14]]
    v = [F(i,r['den']) for i in r['x'][14:]]
    if not (len(v)==15 and y[0]>0 and v[-1]>4 and
            all(a<b<c for a,b,c in zip(y,v,y[1:]+[4]))):
        raise ValueError('not in the required sign chamber')
    # No cofactors. All even sites have the same parity as U(0).
    divisor = 2-r['cls'][0]
    u,w = (F(i,r['lden']) for i in r['nu'])
    constant = -u*F(150,7)-w*F(51,2)
    lower = upper = constant
    dy,dv = [u]*14,[w]*15
    for name,k in r['lam'].items():
        weight = F(k,r['lden'])
        if weight<0:
            raise ValueError('negative weight')
        if name=='n':
            value = 7**15*prod(abs(a-b) for a in y for b in v)
            # The 210 log distances each contribute -1 to the intercept.
            offset = -210
            for roots,other,grad in ((y,v,dy),(v,y,dv)):
                for i,a in enumerate(roots):
                    # Differentiate P(a) = product(a-b) by the product rule.
                    p,d = 1,0
                    for b in other:
                        p,d = p*(a-b),d*(a-b)+p
                    grad[i] += weight*d/p
        else:
            if name not in ('X0','X4','W0','W4') or (name=='W0' and divisor!=1):
                raise ValueError('unavailable site')
            x,g,scale = (y,dy,F(7,divisor)) if name[0]=='X' else (v,dv,F(2,divisor))
            site = int(name[1])
            value = scale*abs(prod(a-site for a in x))
            offset = 0
            for i,a in enumerate(x):
                g[i] += weight/(a-site)
                offset -= a/(a-site)
        l,h = log_interval(value)
        lower += weight*(l+offset)
        upper += weight*(h+offset)
    # The first 28 variables lie in (0,4). The final companion lies above 4.
    support = sum(max(0,4*g) for g in dy+dv[:-1])+max(4*dv[-1],F(51,2)*dv[-1])
    return lower+support,upper+support


def free_numerator(L,mask,a):
    fixed = (mask&1)+2*((mask>>1)&1)+3*((mask>>2)&1)
    return L*(30-fixed)-a


def rows(lines):
    groups = defaultdict(set)
    for line in lines:
        m = re.match(r'CLAIM WITHOUT CERTIFICATE FILE t=15 ([AB][01]) L=(\d+) mask=([0-7]) '
                     r'A_1=(-?\d+) class ([01]{2}):',line)
        if not m:
            raise ValueError('unexpected entry')
        case,l,mask,a,cls = m.groups()
        groups[case,int(l),int(mask)].add((int(a),cls))
    if len(groups)!=121 or sum(map(len,groups.values()))!=5554:
        raise ValueError('missing or duplicate entries')
    for (case,l,mask),pairs in sorted(groups.items()):
        # Within a group the smallest A1 maximizes the required free sum.
        a,cls = min(pairs)
        top = free_numerator(l,mask,a)
        if top>0:
            raise ValueError(f'unexplained pair {case} {l} {mask} {a} {cls}')
        zeros = sum(free_numerator(l,mask,b)==0 for b,_ in pairs)
        yield case,l,mask,a,cls,free_numerator(l,mask,0),top,len(pairs),zeros


def regenerate(path):
    raw = Path(path).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=REPORT_HASH:
        raise ValueError('different report')
    data = list(rows(json.loads(raw)['per_t']['15']['cross_check']))
    write_rows(data)


def write_rows(data):
    with (HERE/'empty121.csv').open('w',newline='',encoding='utf8') as f:
        writer = csv.writer(f,lineterminator='\n')
        writer.writerow(['case','L','mask','min_A1','class','cutoff','max_numerator','pairs','equal'])
        writer.writerows(data)


class Watch(unittest.TestCase):
    def test_watch(self):
        records = [json.loads(s) for s in (HERE/'watch.jsonl').read_bytes().splitlines()]
        self.assertEqual([r['cls'] for r in records],[[0,0],[0,1],[1,0],[1,1]])
        for r in records:
            self.assertEqual((r['t'],r['case'],r['L'],r['mask'],r['range']),(14,'A0',7,0,[46,46]))
            self.assertFalse(r['gst'] or r['cuts'] or r['wpos'] or r.get('kap'))
            low,high = watch(r)
            self.assertLess(high-low,F(1,10**20))
            self.assertLess(high,0)
            self.assertAlmostEqual(float(low),(-1.0242769941545042,-0.36046836977037944)[r['cls'][0]],14)

    def test_group_table(self):
        with (HERE/'empty121.csv').open() as f:
            data = list(csv.DictReader(f))
        self.assertEqual(len({(r['case'],r['L'],r['mask']) for r in data}),121)
        self.assertEqual(sum(int(r['pairs']) for r in data),5554)
        self.assertEqual(sum(int(r['equal']) for r in data),38)
        for r in data:
            fixed = [j for j in (1,2,3) if int(r['mask']) & 2**(j-1)]
            self.assertEqual(int(r['cutoff']),int(r['L'])*(30-sum(fixed)))
            n = int(r['cutoff'])-int(r['min_A1'])
            self.assertEqual(n,int(r['max_numerator']))
            self.assertLessEqual(n,0)

    def test_near_boundary(self):
        # The named A0 pair uses mask 2 and class 11. Change 57 to 55.
        # The new free sum 1/2 can actually be realized in this open box.
        self.assertEqual([free_numerator(2,2,a) for a in (55,56,57)],[1,0,-1])
        poles = [F(i,210) for i in range(1,15)]+[2,4]
        v = [(a+b)/2 for a,b in zip(poles,poles[1:])]
        v.append(30-sum(v))
        self.assertEqual(sum(poles[:-1]),F(5,2))
        self.assertTrue(all(a<b<c for a,b,c in zip(poles,v,poles[1:])) and v[-1]>4)
        self.assertEqual(sum(v),30)
        # Only this cross-check calls the implementation under test.
        from coverage_check import Proof
        self.assertEqual(Proof((15,'A0',2,2)).open_values((1,1),None,(55,57),True),[55])


if __name__=='__main__':
    if len(sys.argv)==2 and sys.argv[1].endswith('.json'):
        regenerate(sys.argv[1])
    else:
        unittest.main()
