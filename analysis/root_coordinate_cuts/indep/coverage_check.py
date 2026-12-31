"""Combine verified ranges. A split covers only the intersection of its children."""
from collections import defaultdict
from functools import lru_cache
import json
from pathlib import Path
import re

from numbers_exact import require
from patterns import CLASSES, Layout, Pattern, cell, children, initial, integer
from witness import span, verify

REPORT = Path(__file__).resolve().parents[1]/'certs'/'claims-t14-8'/'claims_report.txt'


def unique(pairs):
    d = dict(pairs)
    require(len(d)==len(pairs), "duplicate JSON key")
    return d


def record(line):
    return json.loads(line,object_pairs_hook=unique)


def root_claims():
    """The text report prints root ranges, but only counts at level two."""
    result = defaultdict(list)
    for line in REPORT.read_text(encoding='utf-8').splitlines():
        m = re.fullmatch(r'    (14|15) ([AB][01]) L=(\d+) mask=(\d+): (.*)',line)
        if m:
            t,c,l,k,ranges = m.groups()
            key = (int(t),c,int(l),int(k))
            for pair in ranges.split(', '):
                a,b = map(int,pair.split('..'))
                result[key].append((a,b))
    return result


def missing_pairs(report):
    data = record(Path(report).read_bytes())['per_t']['15']['cross_check']
    out = defaultdict(set)
    for line in data:
        m = re.match(r'CLAIM WITHOUT CERTIFICATE FILE t=15 ([AB][01]) L=(\d+) mask=(\d+) '
                     r'A_1=(-?\d+) class ([01])([01]):',line)
        require(m, "unknown empty pair")
        c,l,k,a,i,j = m.groups()
        out[15,c,int(l),int(k)].add((int(a),(int(i),int(j))))
    require(sum(map(len,out.values()))==5554, "empty pair list differs")
    return out


class Proof:
    def __init__(self,key):
        self.key = key
        self.splits = defaultdict(set)
        self.leaves = defaultdict(list)
        self.claims = []
        self.errors = []
        self.checked = self.failed = self.zeros = 0

    def add(self,r,source):
        require(cell(r)==self.key, "wrong cell")
        kind = r['type']
        if kind in ('claim','claim2'):
            self.claims.append((None if kind=='claim' else integer(r['A1']),span(r),source))
        elif kind=='split':
            p = Pattern.read(r)
            by = tuple(r['by'])
            require(len(by)==2 and all(type(s) is str for s in by), "split")
            self.splits[p].add(by)
        else:
            self.checked += 1
            try:
                p,b = verify(r)
            except (ArithmeticError,KeyError,TypeError,ValueError,IndexError) as exc:
                self.failed += 1
                self.errors.append([source,str(exc)])
                return
            self.zeros += b==0
            a,b = span(r)
            self.leaves[p].append((a,b,span(r,'a2') if kind=='leaf2' else None))

    def open_values(self,cls,a1,ab,empty_only=False):
        lo,hi = ab
        all_bits = (1 << (hi-lo+1))-1

        def bits(a,b):
            l,h = max(lo,a),min(hi,b)
            return 0 if h<l else ((1 << (h-l+1))-1) << (l-lo)

        @lru_cache(None)
        def visit(p):
            if p.limits() is None:
                return all_bits
            possible = Layout(p).possible()
            if possible is None:
                return all_bits
            a,b = possible
            if a1 is None:
                done = all_bits ^ bits(a,b)
            else:
                done = 0 if a<=a1<=b else all_bits
            if empty_only or done==all_bits:
                return done
            for l,h,second in self.leaves.get(p,()):
                if a1 is None:
                    if second is None:
                        done |= bits(l,h)
                elif l<=a1<=h:
                    done |= bits(*second) if second else all_bits
            for by in sorted(self.splits.get(p,())):
                if done==all_bits:
                    break
                common = all_bits ^ done
                for child in children(p,by):
                    common &= visit(child)
                    if not common:
                        break
                done |= common
            return done

        missing = 0
        for root in initial(self.key,cls):
            missing |= all_bits ^ visit(root)
        visit.cache_clear()
        return [i for i in range(lo,hi+1) if missing & (1 << (i-lo))]

    def report(self,pairs=()):
        errors = self.errors.copy()
        uncovered = 0
        for a,ab,source in self.claims:
            gaps = {f'{i}{j}': self.open_values((i,j),a,ab) for i,j in CLASSES}
            if any(gaps.values()):
                errors.append([source,"open",a,ab,gaps])
                uncovered += 1
        for cls in CLASSES:
            points = {a for a,c in pairs if c==cls}
            if points:
                require(all(any(a is None and l<=k<=h for a,(l,h),_ in self.claims)
                            for k in points), "pair outside claims")
                bad = points.intersection(self.open_values(cls,None,(min(points),max(points)),True))
                if bad:
                    errors.append(["not empty",cls,sorted(bad)])
        return dict(key=self.key,checked=self.checked,failed=self.failed,zeros=self.zeros,
                    claims=len(self.claims),uncovered=uncovered,empty_pairs=len(pairs),
                    errors=errors)
