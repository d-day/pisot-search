import json, random, unittest
from fractions import Fraction
from pathlib import Path
from analysis.root_coordinate_cuts.gen import dual_check as d

class CompanionDual(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.units=json.loads((d.ROOT/'data/units1.json').read_text(encoding='utf-8-sig'))

    def spread(self):
        # every 40th unit, plus the largest-degree unit and one with a root at y = 4 (case B, Theorem 2 allows it)
        extra=[max(self.units,key=lambda u:len(u['Wt'])),next(u for u in self.units if d.peval(u['Wt'],4)==0)]
        return self.units[::40]+extra

    def test_exact(self):
        for u in self.spread():
            checks=d.evaluate(u,False)['checks']
            self.assertTrue(all(checks.values()),(u['case'],u['t'],u['L'],checks))

    def test_partner(self):
        result=d.evaluate(self.units[0])
        self.assertTrue(result['partner_pass'],result)

    def test_negative_controls(self):
        self.assertTrue(all(d.controls(self.spread()).values()))

    def test_witness(self):
        rows=d.witness(d.ROOT/'certs/witness_points_t14_L6.jsonl')
        self.assertEqual(len(rows),27)
        self.assertTrue(all(rows[0][k] for k in ('complete','positive','sum','D3','D2')))
        self.assertFalse(rows[4]['complete'])

    def test_resultant(self):
        rng=random.Random(12345)
        def det(a):
            a=[list(map(Fraction,r)) for r in a]; v=Fraction(1)
            for j in range(len(a)):
                p=next((i for i in range(j,len(a)) if a[i][j]),None)
                if p is None: return 0
                if p!=j: a[j],a[p]=a[p],a[j]; v=-v
                pivot=a[j][j]; v*=pivot
                for i in range(j+1,len(a)):
                    c=a[i][j]/pivot
                    for k in range(j+1,len(a)): a[i][k]-=c*a[j][k]
            return v
        for _ in range(30):
            m=rng.randint(1,4); n=rng.randint(1,4)
            a=[rng.choice([-3,-2,-1,1,2,3])]+[rng.randint(-3,3) for _ in range(m)]
            b=[rng.choice([-3,-2,-1,1,2,3])]+[rng.randint(-3,3) for _ in range(n)]
            matrix=[[0]*i+a+[0]*(n-i-1) for i in range(n)]+[[0]*i+b+[0]*(m-i-1) for i in range(m)]
            self.assertEqual(d.resultant(a,b),det(matrix))
