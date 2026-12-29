"""One root-coordinate leaf. Return an upper bound scaled by lden."""
from collections import Counter
from fractions import Fraction as F
from math import comb

from numbers_exact import (POLY, ROOTS, before, ends, evaluate, log_upper,
                           require, resultant, upper)
from patterns import Layout, Pattern, integer, sites


def span(r, field='range'):
    a,b = map(integer,r[field])
    require(a<=b, "reversed range")
    return a,b


def moment(t,L,a,b):
    q = a-2*t*L
    return F(q*q,L*L)-F(2*(b-L*comb(2*t,2)-(2*t-2)*q),L)


def factor(r):
    return (-int(r[1]),1) if r.startswith('s') else POLY[r]


def fixed_product(g,h):
    if g.startswith('s'):
        return abs(evaluate(factor(h),int(g[1])))
    if h.startswith('s'):
        return fixed_product(h,g)
    return resultant(g,h)


class Tangent:
    def __init__(self,r,p):
        self.p = p
        self.layout = layout = Layout(p)
        self.limits = p.limits()
        require(layout.ready and not layout.empty and self.limits, "undefined pattern")
        require(integer(r['lden'])>0 and integer(r['den'])>0, "denominator")
        self.n = layout.n
        self.size = len(layout.box)
        self.x = [F(integer(a),r['den']) for a in r.get('x',[])]
        require(len(self.x)==self.size or (not self.x and not any(r['lam'].values())
                and not r.get('mu2')), "coordinates")
        self.g = [F(0)]*self.size
        self.form = Counter()
        self.base = F(0)
        self.q = list(sites(p.key[3]))+[g for g,s in p.gst if s=='q']
        self.w = [g for g,s in p.gst if s=='w']
        self.order = {var:i for i,var in enumerate(layout.chain)}

    def side(self,i,r):
        if r in self.order:
            return self.order[i] < self.order[r]
        a,b = self.layout.box[i]
        if b and not before(r,b):
            return True
        require(not before(a,r), f"unknown sign at {r}")
        return False

    def at(self,i,g):
        """Return |q(x)| and q'/q after checking every real factor's sign."""
        x = self.x[i]
        for r in ROOTS.get(g,(g,)):
            lo,hi = ends(r)
            require(x < lo if self.side(i,r) else x > hi, f"wrong side of {r}")
        v,der = 0,0
        for c in reversed(factor(g)):
            v,der = x*v+c, x*der+v
        return abs(v),der/v

    def distance(self,left,right):
        """Product over two free sets using their common integral denominator."""
        den = self.den
        z = self.z
        prod = 1
        grad = [F(0)]*self.size
        for i in left:
            for j in right:
                diff = z[i]-z[j]
                require(diff and (diff<0)==(self.order[i]<self.order[j]), "interlacing")
                prod *= abs(diff)
                v = F(den,diff)
                grad[i] += v
                grad[j] -= v
        return F(prod,den**(len(left)*len(right))),grad

    def logterm(self,name,weight):
        _,case,L,_ = self.p.key
        y,v = range(self.n),range(self.n,self.size)
        if name=='n':
            value,grad = self.distance(y,v)
            value *= L**self.p.m * (2 if case=='B0' else 1)
            for g in self.q:
                for h in self.w:
                    value *= fixed_product(g,h)
            products = [(y,self.w),(v,self.q)]
        else:
            require(name[:1] in ('X','W'), "unknown multiplier")
            is_w = name[0]=='W'
            if name[1:2]=='G':
                g = name[2:]
                state = dict(self.p.gst).get(g)
                require(g in POLY and state in ('n','q' if is_w else 'w'), "unavailable factor")
                value = F((2 if is_w else L)**len(ROOTS[g]))
            else:
                require(name[1:] in ('0','1','2','3','4'), "unknown site")
                j = int(name[1:])
                require(j in self.limits[is_w], "possible site zero")
                g = 's'+str(j)
                value = F(2 if is_w else L,self.limits[is_w][j])
            if is_w:
                for h in self.w:
                    value *= fixed_product(h,g)
            products = [(v if is_w else y,[g])]
            grad = [F(0)]*self.size
        for variables,groups in products:
            for g in groups:
                for i in variables:
                    val,d = self.at(i,g)
                    value *= val
                    grad[i] += d
        self.base += weight*(log_upper(value)-sum(x*d for x,d in zip(self.x,grad)))
        for i,d in enumerate(grad):
            self.g[i] += weight*d

    def linear(self,var,c):
        if isinstance(var,str):
            self.form[var] += c
        else:
            self.g[var] += c

    def bound(self,r):
        t,_,L,_ = self.p.key
        a,b = span(r)
        self.den,self.z = r['den'],r.get('x',[])
        for name,w in r['lam'].items():
            require(integer(w)>=0, "negative log multiplier")
            if w:
                self.logterm(name,w)
        strict = False
        for key,w in r.get('kap',{}).items():
            k = int(key)
            require(str(k)==key and 0<=k<len(self.layout.slacks), "slack index")
            require(integer(w)>=0, "negative slack multiplier")
            lo,hi = self.layout.slacks[k]
            self.linear(lo,-w)
            self.linear(hi,w)
            strict |= w>0
        sy,sv = self.p.targets()
        u,v = map(integer,r['nu'])
        self.base += max(u*F(a,L),u*F(b,L))-u*sy-v*sv
        for i in range(self.size):
            self.g[i] += u if i<self.n else v
        mu,sg = integer(r.get('mu2',0)),integer(r.get('sg2',0))
        require(min(mu,sg)>=0, "negative moment multiplier")
        if r['type']=='leaf2':
            require(a==b, "varying A1")
            fixed = sum(c[-2]**2-2*c[-3] if len(c)>=3 else c[0]**2
                        for c in map(factor,self.q))
            self.base += max((mu-sg)*(moment(t,L,a,k)-fixed) for k in span(r,'a2'))
            for i in range(self.n):
                l,h = self.layout.box[i]
                lo,hi = ends(l)[0],ends(h)[1]
                x = self.x[i] if mu else 0
                self.base += mu*x*x-sg*lo*hi
                self.g[i] += sg*(lo+hi)-2*mu*x
        else:
            require(r['type']=='leaf' and not (mu or sg or 'a2' in r), "leaf type")
        last = self.layout.v[-1]
        for i,c in enumerate(self.g):
            if i == last and c > 0:
                continue
            self.linear(self.layout.box[i][c>0],c)
        if isinstance(last,str) or self.g[last] <= 0:
            return self.base+upper(self.form), strict

        # Keep both candidate forms intact so exact cancellations are possible
        # even when a declared cut also bounds the last companion root.
        c = self.g[last]
        cap = self.form.copy()
        for j in range(self.n,last):
            cap[self.layout.box[j][0]] -= c
        best = c*sv+upper(cap)
        edge = self.layout.box[last][1]
        if edge is not None:
            self.linear(edge,c)
            best = min(best,upper(self.form))
        return self.base+best, strict


def verify(r):
    p = Pattern.read(r)
    b,strict = Tangent(r,p).bound(r)
    require(b<0 or (strict and b==0), "nonnegative tangent")
    return p,b
