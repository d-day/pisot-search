#!/usr/bin/env python3
"""Mutation check for verify_fast.py: each deliberate bug below must make analysis/test_astra_walk_fast.py fail.

  python analysis/astra/walk_fast_mutants.py            # all mutants, a few minutes
  python analysis/astra/walk_fast_mutants.py 3 7        # only these

Each mutant replaces one piece of verify_fast.py's source, is loaded as a module in place of verify_fast,
and the comparison tests run against it (stopping at the first failure). A mutant that no test catches is
listed as SURVIVED; EQUIVALENT marks the ones expected to survive because they cannot change any result,
with the reason. Exit code 1 if a mutant not marked EQUIVALENT survives.
"""
import os
import sys
import time
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ANALYSIS = os.path.dirname(HERE)
sys.path[:0] = [HERE, ANALYSIS]
import test_astra_walk_fast as T  # noqa: E402

# (what the bug is, old text, new text, reason when it cannot change a result)
MUTANTS = [
    ('lower bound of c rounded down, not up', '-((hnG - B*hd)//Ghd)', '(B*hd - hnG)//Ghd', None),
    ('upper bound of c exclusive', '(B*ld - lnG)//Gld + 1', '(B*ld - lnG)//Gld', None),
    ('det test >= instead of >', 'if hm[-1]>0:', 'if hm[-1]>=0:', None),
    ('shift 1/L dropped at level 1', 'shift=F(1,L) if n==1 else F(0)', 'shift=F(0)', None),
    ('cap off by one', 'nodes>max_prefixes', 'nodes>=max_prefixes', None),
    ('first level skipped', 'levels=range(1,', 'levels=range(2,', None),
    ('1/L term of ys[1] dropped', 'sub=C[n-1]+(GL if n==1 else 0)', 'sub=C[n-1]', None),
    ('moment constant of the wrong index', 'sub=C[n-1]+', 'sub=C[n-2]+', None),
    ('sign of the last Bareiss step', 'row[m] = (piv * row[m] - a * a) // prev', 'row[m] = (piv * row[m] + a * a) // prev', None),
    ('previous pivot not updated', '        prev = piv\n', '        prev = prev\n', None),
    ('pivot row taken from the new row', '- a * H[j][k - 1]) // prev', '- a * row[j]) // prev', None),
    ('sign of the symmetry condition', 'if c*G!=Dj*G+sign*V:continue', 'if c*G!=Dj*G-sign*V:continue', None),
    ('symmetry test one level late', 'tail=j*2>=d', 'tail=j*2>d', None),
    ('new value (base+c)/L', 'P=(B-c*G)//L', 'P=(B+c*G)//L', None),
    ('base uses D one place off', 'x*D[n+2-i]', 'x*D[n+1-i]', None),
    ('identity term of the first row dropped', '    row[m] += G\n', '    row[m] += G * (m > 0)\n', None),
    ('denominator check one factor L short', 'den=L**(n+2)*2', 'den=L**(n+1)*2', None),
    ('final values over the wrong G', 'F(x,G) for x in S', 'F(x,G*L) for x in S', None),
    ('paths visited in reverse order', 'if hm[-1]>0:out.append((S+[P],Yc,Hs+[hm]))',
     'if hm[-1]>0:out.insert(0,(S+[P],Yc,Hs+[hm]))', None),
    ('denominator check on the new moment only', 'if any((v*den)%G for v in Yc):', 'if (Yc[-1]*den)%G or (n==1 and (Yc[0]*den)%G):',
     'the older moments passed the same check one level up with den/L, so they pass it with den'),
    ('G with a smaller power of L', 'G=2*W*L**d', 'G=2*W*L**(d//2)',
     None),
]
CLASSES = (T.TestCRange, T.TestDeterminants, T.TestQRows, T.TestHard, T.TestOddInputs, T.TestZeroDeterminant,
           T.TestPlanted)


def load(src):
    mod = types.ModuleType('verify_fast')
    mod.__file__ = os.path.join(HERE, 'verify_fast.py')
    exec(compile(src, 'verify_fast.py', 'exec'), mod.__dict__)
    return mod


def caught(src):
    """(caught, first failing test) for a mutated source."""
    real = T.vf
    T.vf = load(src)
    try:
        for cls in CLASSES:
            if 'setUpClass' in cls.__dict__:
                cls.setUpClass()
            for name in unittest.TestLoader().getTestCaseNames(cls):
                res = unittest.TestResult()
                cls(name).run(res)
                if res.failures or res.errors:
                    return True, f'{cls.__name__}.{name}'
        return False, ''
    finally:
        T.vf = real


def main(argv):
    src = open(os.path.join(HERE, 'verify_fast.py')).read()
    pick = [int(a) for a in argv] or range(len(MUTANTS))
    bad = 0
    for i in pick:
        what, old, new, why = MUTANTS[i]
        if src.count(old) != 1:
            print(f'{i:2d} NOT APPLIED ({src.count(old)} matches): {what}', flush=True)
            bad += 1
            continue
        t0 = time.time()
        hit, test = caught(src.replace(old, new))
        tag = 'caught' if hit else ('EQUIVALENT' if why else 'SURVIVED')
        bad += not hit and not why
        print(f'{i:2d} {tag:10s} {time.time() - t0:6.1f}s  {what}' + (f'  [{test}]' if hit else f'  ({why})' if why else ''),
              flush=True)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
