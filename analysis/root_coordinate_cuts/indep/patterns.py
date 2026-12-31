"""Pattern reconstruction from ranks, with no generator or checker imports."""
from collections import Counter
from dataclasses import dataclass, replace
from fractions import Fraction as F
from itertools import product

from numbers_exact import POLY, ROOTS, before, ends, evaluate, require, upper

PAIRS = {'m3a': (0,3,3), 'm3b': (1,4,3), 'm4': (0,4,4)}
CLASSES = tuple(product(range(2), repeat=2))


def integer(v):
    require(type(v) is int, "expected integer")
    return v


def cell(r):
    t, case, L, mask = integer(r['t']), r['case'], integer(r['L']), integer(r['mask'])
    require(t > 0 and case in ('A0','A1','B0','B1') and L > 0 and 0 <= mask < 8, "cell")
    return (t,case,L,mask)


def sites(mask):
    return tuple(f's{i+1}' for i in range(3) if mask & (1 << i))


def states_at(p, g):
    a,b,m = PAIRS[g]
    n = sum(p.counts)
    if m == 3:
        i = p.cuts.index('s3' if a == 0 else 's1')
        left = sum(p.counts[:i+1])
        n = left if a == 0 else n-left
    return [f'{j}{((-1)**n*j)%m}' for j in range(m)]


@dataclass(frozen=True)
class Pattern:
    key: tuple
    cls: tuple
    gst: tuple
    cuts: tuple
    counts: tuple
    wpos: tuple

    @classmethod
    def read(cls,r):
        p = cls(cell(r),tuple(map(integer,r['cls'])),tuple(sorted(r['gst'].items())),
                tuple(r['cuts']), tuple(map(integer,r['counts'])),
                tuple(sorted((s,integer(n)) for s,n in r['wpos'].items())))
        t,_,L,mask = p.key
        require(p.cls in CLASSES and set(sites(mask)) <= set(p.cuts), "class or mask")
        require(len(p.counts)==len(p.cuts)+1 and min(p.counts)>=0, "counts")
        for g,s in p.gst:
            if g in PAIRS:
                require(s in states_at(p,g), "residue state")
            else:
                require(g in ROOTS and s in ('q','n','w'), "state")
        require(sum(p.counts)+len(p.fixed('q'))==t, "wrong number of Q roots")
        for i,s in enumerate(p.cuts):
            check_cut(p,s)
            require(before(p.edges[i],s), "cut order")
        for s,n in p.wpos:
            require(s in p.edges and 0<=n<=p.m and not s.startswith('r'), "W position")
        return p

    @property
    def edges(self):
        return ('s0',)+self.cuts+('s4',)

    @property
    def m(self):
        t,case,_,_ = self.key
        return t + int(case[1]) + (case[0]=='A')

    def fixed(self, side):
        r = list(sites(self.key[3])) if side == 'q' else []
        for g,s in self.gst:
            if s == side:
                r.extend(ROOTS[g])
        return r

    def targets(self):
        t,case,L,_ = self.key
        return (2*t-upper(Counter(self.fixed('q'))),
                2*t+3*(case[0]=='A')+int(case[1])-2-F(L,2)-upper(Counter(self.fixed('w'))))

    def limits(self):
        """Least positive site values. None for a contradictory class."""
        _,case,_,mask = self.key
        x,w = {},{}
        for j in range(5):
            choices = [k for k in range(1,13) if k%2 == self.cls[j%2]]
            odd = self.cls[j%2]
            for g,s in self.gst:
                if g in PAIRS:
                    a,b,m = PAIRS[g]
                    if j in (a,b):
                        choices = [k for k in choices if k%m == int(s[j==b])]
                elif s == 'q':
                    odd &= evaluate(POLY[g],j)%2
            if not choices:
                return None
            x[j] = min(choices)
            for r in sites(mask):
                odd &= (j-int(r[1]))%2
            pole = (f's{j}' in sites(mask) or (j==0 and case[1]=='1')
                    or (j==4 and case[0]=='A'))
            if j%2 == 0 and case == 'B0':
                if odd:
                    return None
                if pole:
                    w[j] = 1
            elif odd and (j%2 or case != 'A1'):
                w[j] = 1
            elif pole:
                w[j] = 2
        return x,w


def check_cut(p,s):
    if s in ('s1','s2','s3'):
        return
    if s.startswith('r'):
        require(p.key[2] % ends(s)[0].denominator, "possible rational Q root")
        return
    g = s.split('.')[0]
    require(g in dict(p.gst) and s in ROOTS[g], "undeclared cut")


def interval(p,r):
    return sum(before(s,r) for s in p.cuts)


def rank(p,r):
    """Number of poles strictly before a cut, including the possible pole at zero."""
    return ((p.key[1][1]=='1' and r!='s0') + sum(p.counts[:p.edges.index(r)])
            + sum(before(s,r) for s in p.fixed('q')))


def pole(p,r):
    return (r in p.fixed('q') or (r=='s0' and p.key[1][1]=='1')
            or (r=='s4' and p.key[1][0]=='A'))


def options(p,r):
    k = rank(p,r)
    return (k,) if pole(p,r) or not k else (k-1,k)


def children(p,by):
    kind,r = by
    if kind == 'cut':
        check_cut(p,r)
        require(r not in p.cuts, "duplicate cut")
        i = interval(p,r)
        n = p.counts[i]
        for j in range(n+1):
            yield replace(p,cuts=p.cuts[:i]+(r,)+p.cuts[i:],
                          counts=p.counts[:i]+(j,n-j)+p.counts[i+1:])
    elif kind == 'w':
        require(r in p.edges and r not in dict(p.wpos), "unknown or repeated W cut")
        if r.startswith('s'):
            require(int(r[1]) in p.limits()[1], "possible W zero")
        else:
            require(r.startswith('c') and r not in p.fixed('w'), "possible W zero")
        for k in options(p,r):
            yield replace(p,wpos=tuple(sorted(p.wpos+((r,k),))))
    else:
        require(kind=='g' and r not in dict(p.gst), "unknown or repeated split")
        for s in states_at(p,r) if r in PAIRS else ('n','w','q'):
            entries = tuple(sorted(p.gst+((r,s),)))
            if s != 'q':
                require(r in PAIRS or r in ROOTS, "unknown polynomial")
                yield replace(p,gst=entries)
                continue
            counts = list(p.counts)
            for root in ROOTS[r]:
                counts[interval(p,root)] -= 1
            if min(counts)<0:
                continue
            for parity in CLASSES:
                if all(parity[i]*evaluate(POLY[r],i)%2==p.cls[i] for i in (0,1)):
                    yield replace(p,counts=tuple(counts),cls=parity,
                                  gst=tuple(pair for pair in entries if pair[0] not in PAIRS))


def compositions(n,k):
    if k==1:
        yield (n,)
    else:
        for i in range(n+1):
            for rest in compositions(n-i,k-1):
                yield (i,)+rest


def initial(key,cls):
    cuts = sites(key[3])
    for counts in compositions(key[0]-len(cuts),len(cuts)+1):
        yield Pattern(key,cls,(),cuts,counts,())


class Layout:
    """Interleave poles and W. Variables are integer slots and constants are labels."""
    def __init__(self,p):
        _,case,_,_ = p.key
        self.p = p
        self.empty = False
        self.box = []
        self.slacks = []
        q,w = p.fixed('q'),p.fixed('w')
        self.ready = set(q+w) <= set(p.cuts)
        self.n = sum(p.counts)
        self.y = ['s0'] if case[1]=='1' else []
        for a,b,count in zip(p.edges,p.edges[1:],p.counts):
            for _ in range(count):
                i = len(self.box)
                self.y.append(i)
                self.box.append((a,b))
                self.slacks.extend([(a,i),(i,b)])
            if b in q:
                self.y.append(b)
        if case[0]=='A':
            self.y.append('s4')
        if len(w)>p.m:
            self.empty = True
        if not self.ready:
            return
        fixed = {}
        for s in w:
            k = rank(p,s)-1
            if k < 0 or k in fixed:
                self.empty = True
                return
            fixed[k] = s
        self.v = []
        for i in range(p.m):
            if i in fixed:
                self.v.append(fixed[i])
            else:
                self.v.append(len(self.box))
                self.box.append(('s0',None))
        for a,b in zip(self.chain,self.chain[1:]):
            self.less(a,b)
        for r,n in p.wpos:
            if n not in options(p,r) or r in w:
                self.empty = True
                return
            if n:
                self.less(self.v[n-1],r)
            if n<p.m:
                self.less(r,self.v[n])
        # Propagate lower bounds forward, upper bounds backward.
        for seq,side in ((self.chain,0),(self.chain[::-1],1)):
            edge = None
            for var in seq:
                if isinstance(var,str):
                    if edge and not (before(var,edge) if side else before(edge,var)):
                        self.empty = True
                    edge = var
                else:
                    bounds = list(self.box[var])
                    b = bounds[side]
                    if edge and (not b or (before(edge,b) if side else before(b,edge))):
                        bounds[side] = edge
                    edge = bounds[side]
                    self.box[var] = tuple(bounds)
        if any(b and not before(a,b) for a,b in self.box):
            self.empty = True

    @property
    def chain(self):
        return [s for pair in zip(self.y,self.v) for s in pair]

    def less(self,a,b):
        if isinstance(a,str) and isinstance(b,str):
            self.empty |= not before(a,b)
        else:
            self.slacks.append((a,b))
            if isinstance(a,str):
                lo,hi = self.box[b]
                if before(lo,a):
                    self.box[b] = (a,hi)
            if isinstance(b,str):
                lo,hi = self.box[a]
                if not hi or before(b,hi):
                    self.box[a] = (lo,b)

    def possible(self):
        """Inclusive A1 interval, or None. Strict sums only for nonempty variable sets."""
        if self.empty:
            return None
        y,v = self.p.targets()
        if self.ready:
            vb = self.box[self.n:]
            if not vb and v != 0:
                return None
            if vb and -upper(Counter({r:-n for r,n in Counter(a for a,b in vb).items()})) >= v:
                return None
            if vb and all(b for a,b in vb) and upper(Counter(b for a,b in vb)) <= v:
                return None
        L = self.p.key[2]
        if not self.n:
            return (int(y*L),int(y*L))
        left = Counter(a for a,b in self.box[:self.n])
        right = Counter(b for a,b in self.box[:self.n])
        lo = (y-upper(right))*L
        hi = (y+upper({r:-n for r,n in left.items()}))*L
        return (lo//1+1, -((-hi)//1)-1)
