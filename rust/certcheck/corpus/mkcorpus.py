#!/usr/bin/env python3
"""mkcorpus.py - build the corpus of deliberately changed certificates.

    python3 -I mkcorpus.py SAMPLE_DIR OUT_DIR [PER_SOURCE]

SAMPLE_DIR holds copies of node directories (chk87, fbx, l2trial, l2trial_m3, l2, leafs, hard).
Nothing here judges a certificate: the script only edits records.  Two kinds of output:

  OUT_DIR/records/<name>.jsonl + <name>.idx.json
      every line is one leaf record, either unchanged ("control") or with one edit.  The verdict on a
      line does not depend on the other lines, so two checkers can be compared line by line.
  OUT_DIR/groups/<variant>/
      a complete group of files with a claim, unchanged ("base") or with one edit, for the verdict on
      the claim.

Fixed seed: the corpus is reproducible.
"""
import copy
import glob
import json
import os
import random
import sys
from fractions import Fraction
from math import gcd

SEED = 20261223


def dump(r):
    return json.dumps(r, separators=(',', ':')) + '\n'


def read(f):
    out = []
    for ln, line in enumerate(open(f), 1):
        if line.strip():
            out.append((ln, json.loads(line)))
    return out


# ----------------------------------------------------------------------------- edits of one record
def edits(r, rng):
    """list of (name, edited record)"""
    out = []

    def add(name, fn):
        m = copy.deepcopy(r)
        if fn(m) is not False:
            out.append((name, m))

    q = r['type'] == 'qleaf'
    lam = r.get('lam', {})
    nz = sorted(k for k, v in lam.items() if v > 0)
    if nz:
        k = rng.choice(nz)
        add('neg_lam:' + k, lambda m: m['lam'].__setitem__(k, -m['lam'][k]))
        k2 = rng.choice(nz)
        add('lam_x2:' + k2, lambda m: m['lam'].__setitem__(k2, 2 * m['lam'][k2]))
        add('lam_x1.001:' + k2, lambda m: m['lam'].__setitem__(k2, m['lam'][k2] + m['lam'][k2] // 1000 + 1))
        add('lam_drop:' + k2, lambda m: m['lam'].pop(k2) and None)
        # the same multiplier under the name of another constraint
        k3 = rng.choice(nz)
        if k3[0] in 'XW' and len(k3) == 2:
            for d in (1, 2):
                new = k3[0] + str((int(k3[1]) + d) % 5)
                if new not in lam:
                    add('lam_rename:%s->%s' % (k3, new), lambda m, new=new: m['lam'].__setitem__(new, m['lam'].pop(k3)))
        if k3 == 'n':
            add('lam_rename:n->X2', lambda m: m['lam'].__setitem__('X2', m['lam'].pop('n')) if 'X2' not in m['lam'] else False)
        if k3.startswith('XG'):
            add('lam_rename:%s->WG' % k3, lambda m: m['lam'].__setitem__('WG' + k3[2:], m['lam'].pop(k3)) if 'WG' + k3[2:] not in m['lam'] else False)
        if k3.startswith('WG'):
            add('lam_rename:%s->XG' % k3, lambda m: m['lam'].__setitem__('XG' + k3[2:], m['lam'].pop(k3)) if 'XG' + k3[2:] not in m['lam'] else False)
    kap = r.get('kap') or {}
    if kap:
        k = rng.choice(sorted(kap))
        add('neg_kap:' + k, lambda m: m['kap'].__setitem__(k, -m['kap'][k]))
        add('kap_drop:' + k, lambda m: m['kap'].pop(k) and None)
        for d in (1, -1, 2):
            new = str(int(k) + d)
            if int(new) >= 0 and new not in kap:
                add('kap_move:%s->%s' % (k, new), lambda m, new=new: m['kap'].__setitem__(new, m['kap'].pop(k)))
        add('kap_x3:' + k, lambda m: m['kap'].__setitem__(k, 3 * m['kap'][k]))
    else:
        add('kap_add:0', lambda m: m.__setitem__('kap', {'0': 1}))
    if r['type'] == 'leaf2':
        for f in ('mu2', 'sg2'):
            if r[f] > 0:
                add('neg_' + f, lambda m, f=f: m.__setitem__(f, -m[f]))
                add(f + '_x2', lambda m, f=f: m.__setitem__(f, 2 * m[f]))
            else:
                add(f + '_set', lambda m, f=f: m.__setitem__(f, m['lden'] // 100 + 1))
        add('a2_lo-1', lambda m: m['a2'].__setitem__(0, m['a2'][0] - 1))
        add('a2_hi+1', lambda m: m['a2'].__setitem__(1, m['a2'][1] + 1))
        add('a2_lo-4', lambda m: m['a2'].__setitem__(0, m['a2'][0] - 4))
        add('a2_hi+4', lambda m: m['a2'].__setitem__(1, m['a2'][1] + 4))
        add('range_hi+1(two A1)', lambda m: m['range'].__setitem__(1, m['range'][1] + 1))
        add('range_shift+1', lambda m: m.__setitem__('range', [m['range'][0] + 1, m['range'][1] + 1]))
        add('range_shift-1', lambda m: m.__setitem__('range', [m['range'][0] - 1, m['range'][1] - 1]))
    elif r['type'] == 'leaf':
        add('range_lo-1', lambda m: m['range'].__setitem__(0, m['range'][0] - 1))
        add('range_hi+1', lambda m: m['range'].__setitem__(1, m['range'][1] + 1))
        add('range_lo-3', lambda m: m['range'].__setitem__(0, m['range'][0] - 3))
        add('range_hi+3', lambda m: m['range'].__setitem__(1, m['range'][1] + 3))
    x = r['x']
    den = r['den']
    n = sum(r['counts']) if not q else 0
    if x and den > 1:
        add('x0_below_zero', lambda m: m['x'].__setitem__(0, -1 - m['x'][0]))
        i = rng.randrange(len(x))
        add('x_shift_1/64:%d' % i, lambda m: m['x'].__setitem__(i, m['x'][i] + den // 64))
        add('x_shift_-1/64:%d' % i, lambda m: m['x'].__setitem__(i, m['x'][i] - den // 64))
        add('x_shift_2^-20:%d' % i, lambda m: m['x'].__setitem__(i, m['x'][i] + (den >> 20)))
        add('x_above_four:%d' % i, lambda m: m['x'].__setitem__(i, 5 * den))
        if len(x) > 1:
            j = rng.randrange(len(x) - 1)
            add('x_swap_neighbours:%d' % j, lambda m: m['x'].__setitem__(slice(j, j + 2), [m['x'][j + 1], m['x'][j]]))
        if not q and 0 < n < len(x):
            add('x_swap_y0_v0', lambda m: (m['x'].__setitem__(0, r['x'][n]), m['x'].__setitem__(n, r['x'][0])) and None)
        add('x_drop_last', lambda m: m['x'].pop() and None)
        add('den_x2', lambda m: m.__setitem__('den', 2 * m['den']))
    add('lden_x3', lambda m: m.__setitem__('lden', 3 * m['lden']))
    step = max(1, r['lden'] // 1000)
    for a in (0, 1):
        add('nu%d+' % a, lambda m, a=a: m['nu'].__setitem__(a, m['nu'][a] + step))
        add('nu%d-' % a, lambda m, a=a: m['nu'].__setitem__(a, m['nu'][a] - step))
    add('L+1', lambda m: m.__setitem__('L', m['L'] + 1))
    if r['L'] > 1:
        add('L-1', lambda m: m.__setitem__('L', m['L'] - 1))
    sib = {'A0': 'B1', 'B1': 'A0', 'A1': 'B0', 'B0': 'A1'}
    add('case_same_m:' + sib[r['case']], lambda m: m.__setitem__('case', sib[r['case']]) if r['case'] in ('A0', 'B1') else False)
    for c in ('A0', 'A1', 'B0', 'B1'):
        if c != r['case'] and not (r['case'] in ('A0', 'B1') and c == sib[r['case']]):
            add('case:' + c, lambda m, c=c: m.__setitem__('case', c))
            break
    wp = r.get('wpos', {})
    if wp:
        k = rng.choice(sorted(wp))
        add('wpos+1:' + k, lambda m: m['wpos'].__setitem__(k, m['wpos'][k] + 1))
        if wp[k] > 0:
            add('wpos-1:' + k, lambda m: m['wpos'].__setitem__(k, m['wpos'][k] - 1))
        add('wpos_drop:' + k, lambda m: m['wpos'].pop(k) and None)
    gst = r.get('gst', {})
    aux = sorted(k for k in gst if k.startswith('c'))
    if aux:
        k = rng.choice(aux)
        for s in 'nqw':
            if s != gst[k]:
                add('state:%s=%s->%s' % (k, gst[k], s), lambda m, s=s: m['gst'].__setitem__(k, s))
        add('state_drop:' + k, lambda m: m['gst'].pop(k) and None)
    res = sorted(k for k in gst if k.startswith('m'))
    if res:
        k = rng.choice(res)
        i, j = int(gst[k][0]), int(gst[k][1])
        md = 4 if k == 'm4' else 3
        add('residue:%s=%s->%d%d' % (k, gst[k], (i + 1) % md, j), lambda m: m['gst'].__setitem__(k, '%d%d' % ((i + 1) % md, j)))
        add('residue:%s=%s->%d%d' % (k, gst[k], (i + 1) % md, (j + 1) % md), lambda m: m['gst'].__setitem__(k, '%d%d' % ((i + 1) % md, (j + 1) % md)))
        add('residue_drop:' + k, lambda m: m['gst'].pop(k) and None)
    if q:
        Q = r['Q']
        add('Q_last+1', lambda m: m['Q'].__setitem__(len(Q) - 1, Q[-1] + 1))
        add('Q_last-1', lambda m: m['Q'].__setitem__(len(Q) - 1, Q[-1] - 1))
        add('Q_second+1', lambda m: m['Q'].__setitem__(1, Q[1] + 1))
        add('Q_reversed', lambda m: m.__setitem__('Q', Q[::-1]))
    else:
        for c in ([0, 0], [0, 1], [1, 0], [1, 1]):
            if c != r['cls']:
                add('class:%d%d' % tuple(c), lambda m, c=c: m.__setitem__('cls', c))
        cn = r['counts']
        cand = [a for a in range(len(cn) - 1) if cn[a] > 0]
        if cand:
            a = rng.choice(cand)
            add('count_move_right:%d' % a, lambda m: (m['counts'].__setitem__(a, cn[a] - 1), m['counts'].__setitem__(a + 1, cn[a + 1] + 1)) and None)
        cand = [a for a in range(1, len(cn)) if cn[a] > 0]
        if cand:
            a = rng.choice(cand)
            add('count_move_left:%d' % a, lambda m: (m['counts'].__setitem__(a, cn[a] - 1), m['counts'].__setitem__(a - 1, cn[a - 1] + 1)) and None)
        add('mask_flip_bit0', lambda m: m.__setitem__('mask', m['mask'] ^ 1))
        cuts = r['cuts']
        # a rational cut whose denominator divides L, placed between the same neighbours
        rc = [i for i, c in enumerate(cuts) if c.startswith('r')]
        if rc:
            i = rng.choice(rc)
            new = rational_between(r, i)
            if new:
                add('rational_cut_D_divides_L:%s->%s' % (cuts[i], new), lambda m: m['cuts'].__setitem__(i, new))
            nn, dd = cuts[i][1:].split('/')
            add('rational_cut_not_lowest:%s' % cuts[i], lambda m: m['cuts'].__setitem__(i, 'r%d/%d' % (2 * int(nn), 2 * int(dd))))
        if len(cuts) >= 2:
            i = rng.randrange(len(cuts) - 1)
            add('cuts_swap:%d' % i, lambda m: m['cuts'].__setitem__(slice(i, i + 2), [cuts[i + 1], cuts[i]]))
    return out


AUXV = None


def cut_value(name):
    """approximate value of a cut point (used only to place an edited cut; nothing is decided with it)"""
    import math
    if name[0] == 's':
        return float(name[1:])
    if name[0] == 'r':
        a, b = name[1:].split('/')
        return int(a) / int(b)
    g, k = name.split('.')
    m = int(g[1:])
    vals = sorted(set(round(2 + 2 * math.cos(2 * math.pi * j / m), 12) for j in range(1, m) if gcd(j, m) == 1))
    return vals[int(k)]


def rational_between(r, i):
    cuts = r['cuts']
    lo = cut_value(cuts[i - 1]) if i > 0 else 0.0
    hi = cut_value(cuts[i + 1]) if i + 1 < len(cuts) else 4.0
    L = r['L']
    for D in range(2, L + 1):
        if L % D:
            continue
        for N in range(1, 4 * D):
            if gcd(N, D) == 1 and lo + 1e-9 < N / D < hi - 1e-9 and 'r%d/%d' % (N, D) not in cuts:
                return 'r%d/%d' % (N, D)
    return None


def sample_leaves(files, types, want, rng, prefer=None):
    pool = []
    for f in files:
        for ln, r in read(f):
            if r.get('type') in types:
                pool.append((f, ln, r))
    rng.shuffle(pool)
    if prefer:
        pool.sort(key=lambda t: 0 if prefer(t[2]) else 1)
    return pool[:want]


def records(sample, out, per):
    rng = random.Random(SEED)
    os.makedirs(os.path.join(out, 'records'), exist_ok=True)
    g = lambda *p: sorted(glob.glob(os.path.join(sample, *p)))
    odd_state = lambda r: any(v in ('q', 'w') for v in r.get('gst', {}).values())
    big_poly = lambda r: any(k in r.get('gst', {}) for k in ('c8', 'c11', 'c12'))
    sources = [
        ('root_L78', [f for f in g('chk87', '*.jsonl') if 'claims' not in f], ('leaf',), None),
        ('root_states', g('fbx', 'fb_*.jsonl') + g('fbx', 'root_*.jsonl'), ('leaf',), odd_state),
        ('root_bigpoly', g('fbx', 'fb_*.jsonl'), ('leaf',), big_poly),
        ('root_farkas', g('fbx', '*.jsonl') + g('chk87', '*.jsonl'), ('leaf',), lambda r: not r.get('lam')),
        ('level2', g('l2trial', '*.jsonl') + g('l2', '*.jsonl'), ('leaf2',), None),
        ('level2_rational', g('l2trial', '*.jsonl') + g('l2', '*.jsonl'), ('leaf2',), lambda r: any(c.startswith('r') for c in r['cuts'])),
        ('level2_residue', g('l2trial_m3', '*.jsonl'), ('leaf2', 'leaf'), lambda r: any(k.startswith('m') for k in r.get('gst', {}))),
        ('leafmode', g('leafs', '*.jsonl') + g('hard', '*.jsonl'), ('qleaf',), None),
        ('leafmode_states', g('leafs', '*.jsonl'), ('qleaf',), odd_state),
    ]
    for name, files, types, prefer in sources:
        files = [f for f in files if not os.path.basename(f).startswith('claims')]
        picked = sample_leaves(files, types, per, rng, prefer)
        lines, idx = [], []
        for f, ln, r in picked:
            lines.append(dump(r))
            idx.append(['control', os.path.basename(f), ln])
            for mname, m in edits(r, rng):
                lines.append(dump(m))
                idx.append([mname, os.path.basename(f), ln])
        open(os.path.join(out, 'records', name + '.jsonl'), 'w').writelines(lines)
        json.dump(idx, open(os.path.join(out, 'records', name + '.idx.json'), 'w'))
        print('records/%s: %d source leaves, %d lines' % (name, len(picked), len(lines)))


# ----------------------------------------------------------------------------- edits of a whole group
def write_group(out, variant, files, claims, note):
    d = os.path.join(out, 'groups', variant)
    os.makedirs(d, exist_ok=True)
    for name, recs in files.items():
        open(os.path.join(d, name), 'w').writelines(dump(r) for r in recs)
    open(os.path.join(d, 'claims_x.jsonl'), 'w').writelines(dump(c) for c in claims)
    open(os.path.join(d, 'NOTE.txt'), 'w').write(note + '\n')


def w_forbidden_point(r):
    """a cut point of the leaf's pattern at which a w split is not allowed, by section 10 with the rules of
    section 8 (chosen conservatively: only points where the derivation leaves no doubt)"""
    if r.get('wpos') is None:
        return None
    case, cls = r['case'], r['cls']
    mask = r['mask']
    for c in r['cuts']:
        if c in r['wpos']:
            continue
        if c[0] == 'r':
            return c, 'a rational point'
        if c[0] == 's':
            j = int(c[1:])
            if mask >> (j - 1) & 1:
                continue
            if j == 2 and case in ('A1', 'B0'):
                return c, 'site 2 in case %s: no W2 without the mask' % case
            if j in (1, 3) and cls[1] == 0:
                return c, 'site %d with U(%d) even' % (j, j)
        elif r['gst'].get(c.split('.')[0]) == 'w':
            return c, 'a root of a polynomial in state w'
    return None


def groups(sample, out, per):
    rng = random.Random(SEED + 1)
    g = lambda *p: sorted(glob.glob(os.path.join(sample, *p)))
    cells = {}
    for d in ('chk87', 'fbx'):
        for f in g(d, '*.jsonl'):
            b = os.path.basename(f)
            if b.startswith('claims'):
                continue
            p = b.split('_')
            if p[0] not in ('root', 'fb'):
                continue
            cells.setdefault((d, int(p[1][1:]), p[2], int(p[3][1:]), int(p[4][1:])), []).append(f)
    claims = {}
    for f in g('chk87', 'claims*.jsonl') + g('fbx', 'claims*.jsonl'):
        for _, r in read(f):
            claims.setdefault((r['t'], r['case'], r['L'], r['mask']), []).append(r)
    made = 0
    for key in sorted(cells):
        d, t, case, L, mask = key
        cl = claims.get((t, case, L, mask))
        if not cl:
            continue
        files = {os.path.basename(f): [r for _, r in read(f)] for f in cells[key]}
        nrec = sum(len(v) for v in files.values())
        if nrec > 4000:
            continue
        tag = '%s_t%d_%s_L%d_m%d' % (d, t, case, L, mask)
        write_group(out, tag + '__base', files, cl, 'unchanged group: must pass')
        made += 1
        # claim one integer too wide, at each end
        for side in (0, 1):
            c2 = copy.deepcopy(cl)
            c2[0]['range'][side] += (-1, 1)[side]
            write_group(out, tag + '__claim_wide_%s' % ('lo', 'hi')[side], files, c2, 'claim range one integer too wide')
        # one record missing (a child of some split, or a split)
        where = [(n, i) for n, v in files.items() for i in range(len(v))]
        rng.shuffle(where)
        for n, i in where[:per]:
            f2 = dict(files)
            f2[n] = files[n][:i] + files[n][i + 1:]
            write_group(out, tag + '__missing_%s_%d_%s' % (n.split('_')[5], i + 1, files[n][i]['type']), f2, cl, 'record %s:%d removed (%s)' % (n, i + 1, files[n][i]['type']))
        # a leaf replaced by a w split at a point where it is not allowed, with the leaf copied to both children
        done = 0
        for n, i in where:
            r = files[n][i]
            if r['type'] != 'leaf' or done >= 3:
                continue
            if r['wpos'] and r.get('kap'):
                continue      # a new position would renumber the slacks of the old ones
            fp = w_forbidden_point(r)
            if not fp:
                continue
            p, why = fp
            sp = {k: copy.deepcopy(r[k]) for k in ('t', 'case', 'L', 'mask', 'cls', 'gst', 'cuts', 'counts', 'wpos')}
            sp['type'] = 'split'
            sp['by'] = ['w', p]
            # number of roots of Q~ below p: delta + free roots + fixed roots of Q (mask sites, state-q roots) below p
            delta = 1 if case in ('A1', 'B1') else 0
            below = delta
            for a, c in enumerate(r['cuts']):
                below += r['counts'][a]
                if c == p:
                    break
                if (c[0] == 's' and mask >> (int(c[1:]) - 1) & 1) or (c[0] == 'c' and r['gst'].get(c.split('.')[0]) == 'q'):
                    below += 1
            kids = []
            for c in (below - 1, below):
                if c < 0:
                    continue
                k = copy.deepcopy(r)
                k['wpos'][p] = c
                kids.append(k)
            f2 = dict(files)
            f2[n] = files[n][:i] + [sp] + kids + files[n][i + 1:]
            write_group(out, tag + '__w_split_forbidden_%s_%d' % (n.split('_')[5], i + 1), f2, cl,
                        'leaf %s:%d replaced by a w split at %s (%s) and the same leaf for both children' % (n, i + 1, p, why))
            done += 1
        # children in state q of an even polynomial: remove the records of one of the two classes
        for poly in ('c8', 'c12', 'c16', 'c24'):
            for n, v in files.items():
                root_cls = [int(n.split('_')[5][1]), int(n.split('_')[5][2])]
                flipped = [i for i, r in enumerate(v) if r.get('gst', {}).get(poly) == 'q' and r['cls'] != root_cls]
                same = [i for i, r in enumerate(v) if r.get('gst', {}).get(poly) == 'q' and r['cls'] == root_cls]
                for label, drop in (('other_class', flipped), ('own_class', same)):
                    if drop and flipped:
                        f2 = dict(files)
                        f2[n] = [r for i, r in enumerate(v) if i not in set(drop)]
                        write_group(out, tag + '__%s_state_q_without_%s_%s' % (poly, label, n.split('_')[5]), f2, cl,
                                    '%s: the %d records in state q of %s with the %s removed' % (n, len(drop), poly, label.replace('_', ' ')))
    print('groups: %d base groups' % made)


def state_q_groups(sample, out, per_poly=2, limit=33000):
    """Children in state q of an even polynomial (q_8, q_12, q_16, q_24), section 10: the class of the child is
    not that of the parent, so the child has to be covered under each class the rules allow.  The material is in
    the fb_* files (one A1 and one class of the parent per file).  A group is the fb file, the other fb files of
    the same cell and A1, and the root_* files of the cell whose range holds that A1; the claim is the single
    A1 (written here, it is not one of the sample's claims).  Variants: the records in state q under the class
    that differs from the parent's removed, and those under the parent's own class removed."""
    g = lambda *p: sorted(glob.glob(os.path.join(sample, *p)))
    cand = []
    for f in g('fbx', 'fb_*.jsonl'):
        b = os.path.basename(f)[:-6].split('_')
        if len(b) != 7:
            continue          # fb_..._x files: another format of name
        t, case, L, mask, a1 = int(b[1][1:]), b[2], int(b[3][1:]), int(b[4][1:]), int(b[6])
        root_cls = [int(b[5][1]), int(b[5][2])]
        recs = [r for _, r in read(f)]
        for poly in ('c8', 'c12', 'c16', 'c24'):
            flipped = [i for i, r in enumerate(recs) if r.get('gst', {}).get(poly) == 'q' and r['cls'] != root_cls]
            same = [i for i, r in enumerate(recs) if r.get('gst', {}).get(poly) == 'q' and r['cls'] == root_cls]
            if not flipped:
                continue
            others = [x for x in g('fbx', 'fb_t%d_%s_L%d_m%d_c??_%d.jsonl' % (t, case, L, mask, a1)) if x != f]
            roots = []
            for x in g('fbx', 'root_t%d_%s_L%d_m%d_c??_*_*.jsonl' % (t, case, L, mask)):
                q = os.path.basename(x)[:-6].split('_')
                if int(q[6]) <= a1 <= int(q[7]):
                    roots.append(x)
            size = len(recs) + sum(sum(1 for _ in open(x)) for x in others + roots)
            cand.append((poly, size, f, others, roots, flipped, same, (t, case, L, mask, a1)))
    made = 0
    for poly in ('c8', 'c12', 'c16', 'c24'):
        for _, size, f, others, roots, flipped, same, (t, case, L, mask, a1) in sorted(c for c in cand if c[0] == poly and c[1] <= limit)[:per_poly]:
            files = {os.path.basename(x): [r for _, r in read(x)] for x in [f] + others + roots}
            n = os.path.basename(f)
            cl = [dict(type='claim', t=t, case=case, L=L, mask=mask, range=[a1, a1])]
            tag = 'fbx_t%d_%s_L%d_m%d_A%d_%s' % (t, case, L, mask, a1, n.split('_')[5])
            write_group(out, tag + '__%s_state_q_base' % poly, files, cl,
                        'unchanged files, claim for A1 = %d written by mkcorpus (not a claim of the sample)' % a1)
            for label, drop in (('other_class', flipped), ('own_class', same)):
                if not drop:
                    continue
                f2 = dict(files)
                f2[n] = [r for i, r in enumerate(files[n]) if i not in set(drop)]
                write_group(out, tag + '__%s_state_q_without_%s' % (poly, label), f2, cl,
                            '%s: the %d records in state q of %s under the %s removed' % (
                                n, len(drop), poly, "class that differs from the parent's" if label == 'other_class' else "parent's own class"))
            made += 1
            print('state q: %s  %s  %d records, %d under the other class, %d under the own class' % (tag, poly, size, len(flipped), len(same)))
    print('state q: %d base groups' % made)


# level-2 claims of one (cell, mask, A1), copied on 2026-12-23 from out/root/claims_l2_t14.jsonl on gcs-cent1
# (the sample has the certificate files of this A1 but no file of level-2 claims)
L2_CLAIMS = [dict(type='claim2', t=14, case='A0', L=5, mask=0, A1=30, range=[21, 87]),
             dict(type='claim2', t=14, case='A0', L=5, mask=0, A1=30, range=[103, 153])]


def l2_groups(sample, out, per=3):
    """Level-2 claims (section 13) with all their files: unchanged, each claim one A2 too wide at each end,
    and single records removed (leaf2 certificates and splits of the l2_* files)."""
    rng = random.Random(SEED + 2)
    c = L2_CLAIMS[0]
    t, case, L, mask, a1 = c['t'], c['case'], c['L'], c['mask'], c['A1']
    g = lambda *p: sorted(glob.glob(os.path.join(sample, *p)))
    names = g('fbx', 'l2_t%d_%s_L%d_m%d_c??_%d.jsonl' % (t, case, L, mask, a1))
    for x in g('fbx', 'root_t%d_%s_L%d_m%d_c??_*_*.jsonl' % (t, case, L, mask)):
        q = os.path.basename(x)[:-6].split('_')
        if int(q[6]) <= a1 <= int(q[7]):
            names.append(x)
    files = {os.path.basename(x): [r for _, r in read(x)] for x in names}
    tag = 'l2x_t%d_%s_L%d_m%d_A%d' % (t, case, L, mask, a1)
    write_group(out, tag + '__base', files, L2_CLAIMS, 'unchanged files, level-2 claims as on the node: must pass')
    for i, cl in enumerate(L2_CLAIMS):
        for side in (0, 1):
            c2 = copy.deepcopy(L2_CLAIMS)
            c2[i]['range'][side] += (-1, 1)[side]
            write_group(out, tag + '__claim%d_wide_%s' % (i + 1, ('lo', 'hi')[side]), files, c2,
                        'level-2 claim %d: range of A2 one integer too wide (%s)' % (i + 1, c2[i]['range']))
    for ty in ('leaf2', 'split'):
        where = [(n, i) for n, v in files.items() if n.startswith('l2_') for i, r in enumerate(v) if r['type'] == ty]
        rng.shuffle(where)
        for n, i in where[:per]:
            f2 = dict(files)
            f2[n] = files[n][:i] + files[n][i + 1:]
            write_group(out, tag + '__missing_%s_%d_%s' % (n.split('_')[5], i + 1, ty), f2, L2_CLAIMS,
                        'record %s:%d removed (%s)' % (n, i + 1, ty))
    print('level 2: %d files, %d records per group' % (len(files), sum(len(v) for v in files.values())))


if __name__ == '__main__':
    sample, out = sys.argv[1], sys.argv[2]
    per = int(sys.argv[3]) if len(sys.argv) > 3 else 60
    only = os.environ.get('MKCORPUS_ONLY')
    if not only:
        records(sample, out, per)
        groups(sample, out, max(8, per // 4))
    if only in (None, 'stateq'):
        state_q_groups(sample, out)
    if only in (None, 'l2'):
        l2_groups(sample, out)
