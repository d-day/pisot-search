"""Small review witnesses, no enumeration, grid, solver, or external packages.

The cache checks characterize the reviewed revision, not desired behaviour.
"""
import ast
from fractions import Fraction as F
import hashlib
from math import comb
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

SOURCE = Path(__file__).resolve().parents[2] / 'muse-resume/pipeline/q_search.py'


def functions():
    """Use the actual cache paths without loading sympy or any worker."""
    names = {'ceiling', 'degree_d', '_parts_dir', '_atomic_write', '_qcache_path',
             '_enum_q_mode', '_assemble_qcache', 'process_one_subtask', '_get_Q_lines',
             '_qpart_lines', '_record_qpart', 'EnumError', 'EnumTimeout'}
    tree = ast.parse(SOURCE.read_text(encoding='utf-8'))
    tree.body = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in names]
    scope = dict(os=os, Fraction=F, tempfile=tempfile, time=time, subprocess=subprocess,
                 hashlib=hashlib, re=re, sys=sys, ENUM_Q_VERSION=7, ENUM_Q='unused')
    exec(compile(tree, str(SOURCE), 'exec'), scope)
    assert names <= scope.keys()
    return scope


def cache(root):
    s = functions()
    s['CKPT_DIR'] = root
    ceil = s['ceiling']('A', 14, 1, 4)
    assert ceil == s['ceiling']('B', 14, 0, 4)
    assert s['_enum_q_mode']('A', 1) == 'A1B0'
    assert s['_enum_q_mode']('B', 0) == 'B0'
    # Only the empty part survived a restore. The part with one line is absent.
    parts = Path(s['_parts_dir']('A', 14, 1, 4))
    parts.mkdir()
    (parts / 'empty.txt').write_text('')
    # Before the fix (reviewed revision): the assembler took whatever parts existed ...
    #     s['_assemble_qcache']('A', 14, 1, 4)
    #     assert Path(s['_qcache_path'](14, 4, ceil)).read_text() == ''     # an empty cache was published
    # Now the split state records each completed piece, and the missing part refuses publication.
    state = dict(qparts={}, qcache_refused=0)
    for tag, text in (('one', '1 -6 11 -6\n'), ('empty', '')):
        s['_atomic_write'](str(parts / (tag + '.txt')), text)
        s['_record_qpart'](state, 'A', 14, 1, 4, tag, len(text.splitlines()))
    (parts / 'one.txt').unlink()                    # the part with the line is lost
    qp = Path(s['_qcache_path'](14, 4, ceil))
    qp.write_text('stale\n')
    assert s['_assemble_qcache']('A', 14, 1, 4, state=state) is None
    assert not qp.exists() and state['qcache_refused'] == 1, state
    print('Missing part -> refused:', state['qcache_refused_reason'])
    # B0 then finds no cache and enumerates its own tree. The reviewed revision did this instead:
    #     status, st = s['process_one_subtask']('B', 14, 0, 4)       # with the empty cache above
    #     assert status == 'cache_complete' and st['complete'] and not st['queue']
    #     print('Missing part ->', status, 'with', st['Q_count'], 'lines')
    state = dict(complete=False, subtasks_done=0, Q_count=0, queue=['pending'], elapsed=0)
    # A successful child may still be partial. No process is launched.
    s['_run_child'] = lambda *args: SimpleNamespace(
        returncode=0, stdout='', stderr='RESUME_CURSOR 55 70\n')
    args = (14, 4, s['ceiling']('A', 14, 1, 4, trace_k=1), 1, True)
    qp1 = Path(s['_qcache_path'](14, 4, args[2], mode='A1B0', trace_k=1))
    # Before the fix: the first call cached the partial output, the second returned `qcache_hit`:
    #     for hit in (False, True):
    #         lines, err, cached = s['_get_Q_lines'](*args, mode='A1B0', trace_k=1)
    #         assert not lines and cached == hit
    for _ in range(2):
        try:
            s['_get_Q_lines'](*args, mode='A1B0', trace_k=1)
        except s['EnumError'] as e:
            err = e
        else:
            raise AssertionError('a cursor with exit 0 must raise')
        assert not qp1.exists()
    print('Exit 0 with a cursor -> raises, no cache:', str(err)[-60:].strip())


def divrem(p, h):
    """Descending coefficients, monic divisor."""
    w = list(p)
    quotient = []
    for i in range(len(p) - len(h) + 1):
        lead = w[i]
        quotient.append(lead)
        for j, x in enumerate(h):
            w[i+j] -= lead * x
    return quotient, w[1-len(h):]


def blocks():
    # Recover Phi_m recursively from z^m - 1, then compare each lift.
    hs = {3: (1, -1), 4: (1, -2), 5: (1, -3, 1), 6: (1, -3),
          7: (1, -5, 6, -1), 8: (1, -4, 2), 9: (1, -6, 9, -1),
          10: (1, -5, 5), 12: (1, -4, 1), 14: (1, -7, 14, -7),
          18: (1, -6, 9, -3)}
    cyclo = {}
    for m in range(1, max(hs)+1):
        p = [1] + [0]*(m-1) + [-1]
        for k in range(1, m):
            if m % k == 0:
                p, rem = divrem(p, cyclo[k])
                assert not any(rem)
        cyclo[m] = p
    for m, h in hs.items():
        d = len(h) - 1
        lift = [0] * (2*d + 1)
        for i, coeff in enumerate(h):
            for j in range(2*(d-i) + 1):
                lift[i+j] += coeff * comb(2*(d-i), j)
        assert lift == cyclo[m]
        # Bound every update and product for t <= 17, L <= 60.
        assert 17 * 60 * 5**17 * (1 + max(map(abs, h)))**(18-d) < 2**127
    print(len(hs), 'lifts and signed 128-bit bounds passed')


def parity():
    # Q=(y-1)(y-2)(y-3). The full Q is even at the endpoints.
    # Its quotient by h4 is odd at both, and the constant of Q is negative.
    q = [1, -6, 11, -6]
    for y in (0, 4):
        value = sum(c*y**(3-i) for i, c in enumerate(q))
        assert abs(value) == 6 and (value // (y-2)) % 2
    assert (-1)**3 * q[-1] == 6
    print('Signed endpoint and fixed-factor parity passed')


def rounded(x):
    """Nearest 64-significand-bit value, ties to even."""
    if x == 0:
        return F(0)
    e = abs(x.numerator).bit_length() - x.denominator.bit_length()
    if abs(x) < F(2)**e:
        e -= 1
    unit = F(2)**(e-63)
    return round(x/unit) * unit


def stress():
    # h7, Q = h7 * (2*y^14 + h7). Synthetic, outside the all-real domain.
    h = [1, -5, 6, -1]
    _, r = divrem([6, -20, 12] + [0]*14, h)
    product = F(1)
    for a, b in [(0, 1), (1, 2), (3, 4)]:
        def poly(x):
            return ((x-5)*x+6)*x-1
        for _ in range(100):
            mid = F(a+b, 2)
            if poly(mid)*poly(a) < 0:
                b = mid
            else:
                a = mid
        y = rounded(a)
        assert y == rounded(b)
        pv = F(0)
        for coeff in r:
            pv = rounded(rounded(pv*y) + coeff)
        pv = abs(pv)
        assert pv > F(1, 10**9)
        product *= pv
    # |Norm(2*h7' * y^14)| = 8*49, since Norm(y) = 1.
    print('Remainder', r, 'relative norm error', float(product/392 - 1))
    assert abs(product/392 - 1) > F(1, 10**7)


if __name__ == '__main__':
    blocks()
    parity()
    stress()
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as folder:
        cache(folder)
