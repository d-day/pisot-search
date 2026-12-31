"""Tests for rust/certsearch/sweep.py, the `sweep` suite of suite.py: the certificate search on the cells a shard file names.

The searches are not run here (they need the real binary and numpy/scipy): a stand-in binary and stand-in Rust drivers
write result files of the drivers' own names and record how they were called, so the shard file, the order, the resume,
the time budget, the stop, the pins and the dashboard files are tested.

    python3 -m unittest analysis.test_certsearch_sweep -v
"""
import contextlib
import io
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
CS = os.path.join(REPO, 'rust', 'certsearch')
CUTS = os.path.join(REPO, 'analysis', 'root_coordinate_cuts')
EXAMPLE = os.path.join(CS, 'data', 'sweep_example_stage1.json')
sys.path.insert(0, CS)
import fin  # noqa: E402
import suite  # noqa: E402
import sweep  # noqa: E402

POSIX = os.name == 'posix'
ENV_KEYS = ('CERTSEARCH', 'T14CUTS_ENGINE', 'T14CUTS_RS_DIR', 'T14CUTS_RS_SHA256', 'T14CUTS_RS_ALLOW_UNPINNED', 'T14CUTS_SUFFIX',
            'T14CUTS_L2OUT', 'T14CUTS_ONLY', 'T14CUTS_LMIN', 'T14CUTS_LMAX', 'T14CUTS_FBQUICK', 'T14CUTS_T', 'STUB_SLEEP', 'STUB_FAIL',
            'STUB_SURVIVE', 'STUB_SKIP', 'STUB_CRASH', 'STUB_SLEEP_LO', 'STUB_PUSH_ERR', 'STUB_STOP_LO')


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', newline='\n') as f:
        f.write(data if isinstance(data, str) else json.dumps(data))


def get(path):
    with open(path) as f:
        return json.load(f)


def run_main(*argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = sweep.main(list(argv))
    return rc, buf.getvalue()


def root_cell(**kw):
    c = dict(t=15, case='A0', L=7, level='root', mask=0, A1=[49, 50], sets=['c5,c7'])
    c.update(kw)
    return c


def l2_cell(**kw):
    c = dict(t=14, case='B1', L=6, level='level2', mask=0, A1=[31], sets=['c5,c7'], classes=['10'])
    c.update(kw)
    return c


# The stand-in drivers write what the real ones write (names from drive2.py, push.py and drive_l2.py) and nothing else.
DRIVE2_STUB = textwrap.dedent('''\
    import json, os, sys, time
    sys.path.insert(0, sys.argv[1])
    import certify2 as C
    lib, win, out, nproc, groups = sys.argv[1:6]
    Ls = [int(x) for x in sys.argv[6:]]
    T = int(os.environ['T14CUTS_T'])
    calls = os.path.join(out, 'drive2_calls.log')
    with open(calls, 'a') as f:
        f.write(json.dumps(dict(argv=sys.argv[1:], windows=json.load(open(win)), t=T, binary=os.environ.get('CERTSEARCH'),
                                knobs=sorted(k for k in os.environ if k.startswith('CERTSEARCH_')))) + '\\n')
    open(os.path.join(out, 'drive2_pid'), 'w').write(str(os.getpid()))
    survive = [int(x) for x in os.environ.get('STUB_SURVIVE', '').split(',') if x]
    def runs(l):
        l = sorted(l); o = []; a = b = l[0]
        for x in l[1:]:
            if x == b + 1: b = x
            else: o.append((a, b)); a = b = x
        o.append((a, b)); return o
    for key, w in json.load(open(win)).items():
        tt, case, Ltxt = key.split(); L = int(Ltxt[2:])
        for mask, alive in sorted(w['alive'].items()):
            for lo, hi in runs(alive):
                for cls in C.classes(case, int(mask)):
                    if C.rules(case, int(mask), {}, cls) is None: continue
                    name = 'root_t%d_%s_L%d_m%d_c%d%d_%d_%d' % (T, case, L, int(mask), cls[0], cls[1], lo, hi)
                    if os.path.exists(os.path.join(out, name + '.res.json')): continue
                    if os.environ.get('STUB_SLEEP') and os.environ.get('STUB_SLEEP_LO', str(lo)) == str(lo):
                        open(os.path.join(out, name + '.jsonl'), 'w').write('{"cut')       # what a job that is killed leaves
                        time.sleep(float(os.environ['STUB_SLEEP']))
                    if os.environ.get('STUB_SKIP') == name: continue
                    if os.environ.get('STUB_STOP_LO') == str(lo): sys.exit(3)       # a driver that dies half way
                    open(os.path.join(out, name + '.jsonl'), 'w').write('{"leaf": 1}\\n')
                    sv = {str(a): {} for a in range(lo, hi + 1) if a in survive}
                    r = dict(case=case, L=L, mask=int(mask), cls=list(cls), lo=lo, hi=hi, groups=groups.split(','),
                             excluded=[a for a in range(lo, hi + 1) if a not in survive], survivors=sv, leaves=1, solves=1, sec=0.0,
                             err=os.environ.get('STUB_CRASH'), file=name + '.jsonl')
                    json.dump(r, open(os.path.join(out, name + '.res.json'), 'w'))
    if os.environ.get('STUB_FAIL'):
        open(os.path.join(out, 'root_t%d_cut_0_0.jsonl' % T), 'w').write('{"cut')      # a job the failure cut off
        sys.exit(3)
    print('done', flush=True)
    ''')
PUSH_STUB = textwrap.dedent('''\
    import glob, json, os, sys
    lib, out, nproc, T, lmin, mx, sets = sys.argv[1:8]
    json.dump(dict(argv=sys.argv[1:], suffix=os.environ.get('T14CUTS_SUFFIX'), lmax=os.environ.get('T14CUTS_LMAX')),
              open(os.path.join(out, 'push_args.json'), 'w'))
    n = 0
    for f in sorted(glob.glob(os.path.join(out, 'root_t%s_*.res.json' % T))):
        r = json.load(open(f))
        for a in r['survivors']:
            name = 'fb_t%s_%s_L%d_m%d_c%d%d_%s_%s' % (T, r['case'], r['L'], r['mask'], r['cls'][0], r['cls'][1], a, os.environ.get('T14CUTS_SUFFIX', 'x'))
            json.dump(dict(case=r['case'], L=r['L'], mask=r['mask'], cls=r['cls'], A1=int(a), won=None if os.environ.get('STUB_PUSH_ERR') else sets.split(';')[0].split(','),
                           log=[[s.split(','), 'error: boom'] for s in sets.split(';')] if os.environ.get('STUB_PUSH_ERR') else [], sec=0),
                      open(os.path.join(out, name + '.res.json'), 'w'))
            open(os.path.join(out, name + '.jsonl'), 'w').write('{"leaf": 1}\\n')
            n += 1
    print('DONE push: %d of %d excluded' % (n, n), flush=True)
    ''')
L2_STUB = textwrap.dedent('''\
    import json, os, sys
    sys.path.insert(0, sys.argv[1])
    def job(a):
        T, case, L, mask, cls, A1, outdir, groups, mx = a
        name = 'l2_t%d_%s_L%d_m%d_c%d%d_%d' % (T, case, L, mask, cls[0], cls[1], A1)
        res = os.path.join(outdir, name + '.res.json')
        if os.path.exists(res):
            return json.load(open(res))
        open(os.path.join(outdir, name + '.jsonl'), 'w').write('{"leaf": 1}\\n' * 2)      # records=2: the driver counts every line
        r = dict(t=T, case=case, L=L, mask=mask, cls=list(cls), A1=A1, groups=list(groups), bmin=1, bmax=3, excluded=[1, 2],
                 survivors=[3], err=None, solves=1, records=2, wit={}, sec=0.0, maxnodes=mx, binary=os.environ.get('CERTSEARCH'))
        json.dump(r, open(res, 'w'))
        return r
    ''')


class Fixture(unittest.TestCase):
    """A shard file and (POSIX) a stand-in Rust engine."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = self.tmp.name
        self.out = os.path.join(d, 'run', 'out')
        self.shard = os.path.join(d, 'shard.json')
        self.rs = os.path.join(d, 'rs')
        put(os.path.join(self.rs, 'rs_drive2.py'), DRIVE2_STUB)
        put(os.path.join(self.rs, 'rs_push.py'), PUSH_STUB)
        put(os.path.join(self.rs, 'rs_drive_l2.py'), L2_STUB)
        for n in ('fallback', 'leafdrive'):
            put(os.path.join(self.rs, 'rs_%s.py' % n), '')
        self.binary = os.path.join(self.rs, 'certsearch')
        put(self.binary, '#!/bin/sh\necho "linear program: ok"\n')
        if POSIX:
            os.chmod(self.binary, 0o755)
        self.env = {k: v for k, v in os.environ.items() if k not in ENV_KEYS}
        patcher = mock.patch.dict(os.environ, self.env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def write_shard(self, cells, **top):
        doc = dict(v=1, cells=cells)
        doc.update(top)
        put(self.shard, doc)
        return self.shard

    def prepare(self, engine='rust', *more):
        args = ['prepare', self.out, '--shard', self.shard, '--engine', engine]
        if engine == 'rust':
            args += ['--search', self.binary, '--rs-dir', self.rs]
        return run_main(*(args + list(more)))

    def rebuild(self, text='another build'):
        """Another binary at the same path, as a node that builds the code again gets."""
        put(self.binary, '#!/bin/sh\n# %s\necho "linear program: ok"\n' % text)
        if POSIX:
            os.chmod(self.binary, 0o755)
        return fin.sha256(self.binary)

    def cdir(self, n):
        cell = get(os.path.join(self.out, 'sweep', 'sweep.json'))['cells'][n - 1]
        return os.path.join(self.out, 'sweep', 'cells', cell['id'])


# ---------------------------------------------------------------- the shard file

class ShardFile(Fixture):
    def load(self, cells, **top):
        return sweep.load_shard(self.write_shard(cells, **top))[1]

    def refused(self, cells, words, **top):
        with self.assertRaises(sweep.ShardError) as cm:
            self.load(cells, **top)
        self.assertIn(words, str(cm.exception))

    def test_a_good_file_is_read_in_its_order_and_normalised(self):
        cells = self.load([root_cell(A1={'lo': 49, 'hi': 51}), root_cell(case='B0', mask=None, A1=[45, 44]), l2_cell()])
        self.assertEqual([c['id'] for c in cells], ['001-t15-A0-L7-root-m0', '002-t15-B0-L7-root-mall', '003-t14-B1-L6-l2-m0'])
        self.assertEqual(cells[0]['A1'], [49, 50, 51])
        self.assertEqual(cells[1]['A1'], [44, 45])
        self.assertEqual(cells[1]['masks'], list(range(8)))                  # no mask: all eight
        self.assertEqual(cells[0]['grid'], ['A', 15, 0, 7])
        self.assertEqual(cells[2]['classes'], [[1, 0]])
        self.assertEqual(cells[2]['maxnodes'], sweep.MAXNODES_L2)
        self.assertIsNone(cells[0]['classes'])

    def test_a_level2_cell_without_classes_gets_every_admissible_class(self):
        cell = l2_cell(case='B0')
        del cell['classes']
        got = self.load([cell])[0]['classes']
        self.assertTrue(got)
        sys.path.insert(0, CUTS)
        import certify2 as C
        self.assertEqual(got, [list(c) for c in C.classes('B0', 0) if C.rules('B0', 0, {}, c) is not None])

    def test_the_example_file_is_valid_and_follows_the_plan(self):
        """Every cell of the example, in order, against the branches rebuilt here from the tables it names."""
        _doc, cells = sweep.load_shard(EXAMPLE)
        self.assertIn('EXAMPLE', get(EXAMPLE)['note'])
        sys.path.insert(0, CUTS)
        import certify2 as C
        certs = os.path.join(CUTS, 'certs')
        t15 = get(os.path.join(certs, 'aws-west2', 'table_t15.json'))
        t14 = get(os.path.join(certs, 'gcs-cent1', 'table_t14_full.json'))
        l2 = get(os.path.join(certs, 'gcs-cent1', 'table_l2_t14.json'))
        want = []                       # (t, case, L, level, mask, A1, classes or None, number of sets)

        def root(table, t, L, case):
            for m in sorted(table['%d %s' % (L, case)]['per_mask'], key=int):
                want.append((t, case, L, 'root', int(m), sorted(table['%d %s' % (L, case)]['per_mask'][m]), None, 4))
        for case in ('A0', 'A1', 'B0'):
            root(t15, 15, 7, case)
        root(t14, 14, 7, 'A0')
        for case in ('A0', 'A1', 'B0', 'B1'):
            root(t14, 14, 6, case)
        for L in (6, 5, 4, 3, 2):
            for case in ('A0', 'A1', 'B0', 'B1'):
                lo, hi = C.a1_range(15, case, L)
                want.append((15, case, L, 'root', None, list(range(lo, hi + 1)), None, 1))
        done_l2 = {(r['L'], r['case'], r['mask'], r['A1']) for r in l2 if r['note'] == []}        # level 2 finished there

        def level2(L):
            for case in ('A0', 'A1', 'B0', 'B1'):
                pm = t14['%d %s' % (L, case)]['per_mask']
                for m in sorted(pm, key=int):
                    left = sorted(a for a in pm[m] if (L, case, int(m), a) not in done_l2)
                    if left:
                        every = sorted([list(c) for c in C.classes(case, int(m)) if C.rules(case, int(m), {}, c) is not None])
                        want.append((14, case, L, 'level2', int(m), left, every, 1))
        level2(4)
        # the L=5 group: the level-2 branches of L=5 that did not finish, with the classes their note names
        l5 = {}
        for r in l2:
            if r['L'] == 5 and r['note']:
                cls = sorted([int(i), int(j)] for i, j in re.findall(r'\((\d), (\d)\)', r['note'][0]))
                l5.setdefault((r['case'], r['mask'], json.dumps(cls)), []).append(r['A1'])
        for (case, m, cls), a1 in l5.items():
            want.append((14, case, 5, 'level2', m, sorted(a1), json.loads(cls), 1))
        level2(3)
        level2(2)
        got = [(c['t'], c['case'], c['L'], c['level'], c['mask'], c['A1'], None if c['classes'] is None else sorted(c['classes']),
                len(c['sets'])) for c in cells]
        self.assertEqual(len(got), len(want))
        for n, (g, w) in enumerate(zip(got, want), 1):
            self.assertEqual(g, w, 'cell %d' % n)
        self.assertEqual(sum(len(c['A1']) for c in cells[:3]), 10)               # t=15 L=7: 10 branches
        self.assertEqual(sum(len(c['A1']) for c in cells if c['t'] == 14 and c['L'] == 6 and c['level'] == 'root'), 19)
        self.assertEqual(sum(len(c['A1']) for c in cells if c['level'] == 'level2' and c['L'] != 5), 270)
        l5cells = [(c['case'], c['mask'], c['A1']) for c in cells if c['level'] == 'level2' and c['L'] == 5]
        self.assertEqual(l5cells, [('A1', 0, [28]), ('B1', 0, [23]), ('B1', 0, [25, 26])])
        self.assertIn(18, next(c['A1'] for c in cells if (c['case'], c['L'], c['level'], c['mask']) == ('A1', 3, 'level2', 0)))

    def test_unknown_keys_are_refused(self):
        self.refused([root_cell()], 'unknown key', extra=1)
        self.refused([root_cell(maxnode=5)], 'unknown key')

    def test_missing_fields_are_refused(self):
        for k in ('t', 'case', 'L', 'level', 'A1', 'sets'):
            c = root_cell()
            del c[k]
            self.refused([c], 'missing ' + k)
        put(self.shard, {'cells': [root_cell()]})
        with self.assertRaises(sweep.ShardError):
            sweep.load_shard(self.shard)
        self.refused([], '"cells" is a non-empty list')

    def test_values_the_drivers_cannot_take_are_refused(self):
        self.refused([root_cell(t=0)], 't is an integer')
        self.refused([root_cell(t=True)], 't is an integer')
        self.refused([root_cell(t='15')], 't is an integer')
        self.refused([root_cell(case='C0')], 'case is one of')
        self.refused([root_cell(L=0)], 'L is an integer')
        self.refused([root_cell(t=1, L=5, A1=[1])], 'no admissible A1')       # a1_range(1, A0, 5) is empty
        self.refused([root_cell(level='level3')], 'level is root or level2')
        self.refused([root_cell(mask=8)], 'mask is an integer 0..7')
        self.refused([l2_cell(mask=None)], 'needs its mask')
        self.refused([root_cell(A1=[10])], 'outside the admissible window')
        self.refused([root_cell(A1=[49, 49])], 'listed twice')
        self.refused([root_cell(A1=[])], 'non-empty list')
        self.refused([root_cell(A1={'lo': 52, 'hi': 50})], 'integers a <= b')
        self.refused([root_cell(sets=[])], 'sets is a non-empty list')
        self.refused([root_cell(sets=['c5,q99'])], 'unknown polynomial group')
        self.refused([root_cell(sets=['c5,c7', 'c5,c7'])], 'listed twice')
        self.refused([root_cell(sets=['c5,c5'])], 'named twice')
        self.refused([root_cell(sets=[''])], 'a set is a comma list')
        self.refused([root_cell(classes=['11'])], 'level2 cells only')
        self.refused([root_cell(maxnodes=5)], 'level2 cells only')
        self.refused([l2_cell(classes=['12'])], 'classes is a non-empty list')
        self.refused([l2_cell(maxnodes=0)], 'maxnodes is an integer')

    def test_a_class_that_is_not_admissible_is_refused(self):
        sys.path.insert(0, CUTS)
        import certify2 as C
        bad = [c for c in C.classes('B0', 0) if C.rules('B0', 0, {}, c) is None]
        self.assertTrue(bad, 'the test needs a class that is not admissible')
        self.refused([l2_cell(case='B0', A1=[34], classes=['%d%d' % bad[0]])], 'not admissible')

    def test_two_cells_on_the_same_branch_are_refused(self):
        self.refused([root_cell(), root_cell(A1=[50, 51])], 'cells 1 and 2 search the same branch')
        self.refused([root_cell(), root_cell(mask=None, A1=[50])], 'same branch')            # all masks include mask 0
        self.refused([l2_cell(), l2_cell(classes=['10', '11'])], 'same branch')

    def test_cells_that_do_not_overlap_are_fine(self):
        self.assertEqual(len(self.load([root_cell(), root_cell(A1=[51])])), 2)
        self.assertEqual(len(self.load([root_cell(), root_cell(mask=1)])), 2)
        self.assertEqual(len(self.load([l2_cell(), l2_cell(classes=['11'])])), 2)
        self.assertEqual(len(self.load([root_cell(t=14, case='B1', L=6, A1=[31]), l2_cell()])), 2)       # root and level 2

    def test_a_whole_window_cell_can_be_split_into_chunks_on_disjoint_a1_ranges(self):
        """Task 3 / README "Splitting a whole-window cell into chunks": the README's example, t=15 A0 L=6, window 37..179."""
        lo, hi = sweep.certify2().a1_range(15, 'A0', 6)
        self.assertEqual((lo, hi), (37, 179))
        whole = self.load([root_cell(L=6, mask=None, A1={'lo': lo, 'hi': hi})])
        chunks = self.load([root_cell(L=6, mask=None, A1={'lo': 37, 'hi': 108}), root_cell(L=6, mask=None, A1={'lo': 109, 'hi': 179})])
        self.assertEqual([c['id'] for c in chunks], ['001-t15-A0-L6-root-mall', '002-t15-A0-L6-root-mall'])
        self.assertEqual(sorted(chunks[0]['A1'] + chunks[1]['A1']), whole[0]['A1'])          # together the whole window
        names = [set(sweep.root_names(c)) for c in chunks]
        self.assertFalse(names[0] & names[1])                                                 # no file name in common
        self.assertEqual(len(names[0]) + len(names[1]), 2 * len(sweep.root_names(whole[0])))  # a job per chunk, mask, class
        self.refused([root_cell(L=6, mask=None, A1={'lo': 37, 'hi': 108}), root_cell(L=6, mask=None, A1={'lo': 108, 'hi': 179})],
                     'same branch')                                                           # overlapping chunks are refused

    def test_a_windows_file_must_have_every_branch_alive(self):
        win = {'t=15 A0 L=7': {'lo': 41, 'hi': 209, 'alive': {'0': [49, 50, 51]}}}
        put(os.path.join(self.tmp.name, 'w', 'win.json'), win)
        self.assertEqual(len(self.load([root_cell()], windows='w/win.json')), 1)              # relative to the shard file
        self.refused([root_cell(A1=[49, 52])], 'not alive in the windows file', windows='w/win.json')
        self.refused([root_cell(mask=None)], 'not alive', windows='w/win.json')
        self.refused([root_cell(L=8, A1=[60])], 'has no key', windows='w/win.json')
        self.refused([root_cell()], 'cannot be read', windows='w/nowhere.json')

    def test_the_version_is_the_integer_1(self):
        for v in (True, 1.0, '1', 2):
            put(self.shard, '{"v": %s, "cells": [%s]}' % (json.dumps(v), json.dumps(root_cell())))
            with self.assertRaises(sweep.ShardError, msg=repr(v)) as cm:
                sweep.load_shard(self.shard)
            self.assertIn('"v": 1', str(cm.exception))

    def test_a_key_given_twice_is_refused_at_every_level(self):
        cell = json.dumps(root_cell())
        for text, where in (('{"v": 1, "v": 1, "cells": [%s]}' % cell, 'top'),
                            ('{"v": 1, "cells": [%s]}' % cell.replace('"L": 7', '"L": 7, "L": 8'), 'cell'),
                            ('{"v": 1, "cells": [%s]}' % cell.replace('"A1": [49, 50]', '"A1": {"lo": 49, "hi": 50, "hi": 51}'), 'A1')):
            put(self.shard, text)
            with self.assertRaises(sweep.ShardError, msg=where) as cm:
                sweep.load_shard(self.shard)
            self.assertIn('given twice', str(cm.exception))
        put(os.path.join(self.tmp.name, 'win.json'), '{"t=15 A0 L=7": {"alive": {"0": [49, 50], "0": [51]}}}')
        self.refused([root_cell()], 'given twice', windows='win.json')

    def test_the_same_set_in_another_order_is_listed_twice(self):
        self.refused([root_cell(sets=['c5,c7', 'c7,c5'])], 'listed twice')

    def test_alive_that_is_not_an_object_is_refused_not_a_traceback(self):
        put(os.path.join(self.tmp.name, 'win.json'), {'t=15 A0 L=7': {'alive': [49, 50]}})
        self.refused([root_cell()], 'no "alive" object', windows='win.json')
        put(os.path.join(self.tmp.name, 'win.json'), {'t=15 A0 L=7': {'alive': {'0': [49, '50']}}})
        self.refused([root_cell()], 'no "alive" object', windows='win.json')

    def test_a_file_that_is_not_json_is_refused(self):
        put(self.shard, '{"v": 1, ')
        with self.assertRaises(sweep.ShardError):
            sweep.load_shard(self.shard)

    def test_validate_prints_the_cells_and_says_ok(self):
        self.write_shard([root_cell(), l2_cell()])
        rc, text = run_main('validate', self.shard)
        self.assertEqual(rc, 0, text)
        self.assertIn('001-t15-A0-L7-root-m0', text)
        self.assertIn('SWEEP OK: 2 cells', text)
        self.write_shard([root_cell(case='X')])
        self.assertEqual(run_main('validate', self.shard)[0], 1)


# ---------------------------------------------------------------- the plan and the suite's arguments

class Plan(Fixture):
    def plan(self, cells, engine='rust', recheck=False):
        _d, c = sweep.load_shard(self.write_shard(cells))
        return suite.plan({'sweep'}, '/o', 4, sweep=dict(shard=self.shard, engine=engine, cells=c, rs_dir=None, recheck=recheck, check_min=77))

    def test_the_steps_are_the_cells_in_the_file_order(self):
        names = [s.name for s in self.plan([root_cell(), l2_cell(), root_cell(A1=[55])], recheck=True)]
        self.assertEqual(names, ['selftest', 'sweep-prepare', 'sweep-001-t15-A0-L7-root-m0', 'sweep-002-t14-B1-L6-l2-m0',
                                 'sweep-003-t15-A0-L7-root-m0', 'sweep-check'])

    def test_the_python_engine_has_no_selftest_and_no_recheck_unless_asked(self):
        names = [s.name for s in self.plan([root_cell()], engine='python')]
        self.assertEqual(names, ['sweep-prepare', 'sweep-001-t15-A0-L7-root-m0'])

    def test_cell_steps_are_search_steps_with_the_budget_and_one_grid_cell(self):
        steps = {s.name: s for s in self.plan([root_cell(), l2_cell()], recheck=True)}
        s = steps['sweep-002-t14-B1-L6-l2-m0']
        self.assertEqual((s.kind, s.cells, s.partial_has_no_row, s.shared), ('search', [('B', 14, 1, 6)], True, False))
        self.assertIn('{BUDGET}', s.argv)
        self.assertEqual(s.argv[s.argv.index('--cell') + 1], '2')
        self.assertEqual((steps['sweep-check'].kind, steps['sweep-check'].cells, steps['sweep-check'].limit_min), ('fin', [], 77))
        self.assertIn('--search', steps['sweep-prepare'].argv)

    def test_prepare_gets_the_check_engine_and_with_rust_the_checker_to_pin(self):
        prep = {s.name: s for s in self.plan([root_cell()], recheck=True)}['sweep-prepare'].argv
        self.assertEqual(prep[prep.index('--check-engine') + 1], 'rust')                  # the default
        self.assertEqual(prep[prep.index('--check') + 1], '{CHECK}')
        _d, c = sweep.load_shard(self.shard)
        steps = suite.plan({'sweep'}, '/o', 4, sweep=dict(shard=self.shard, engine='rust', cells=c, rs_dir=None, recheck=True, check_min=7,
                                                          check_engine='python', stall_min=3, allow_repin=True))
        prep = steps[1].argv
        self.assertEqual(prep[prep.index('--check-engine') + 1], 'python')
        self.assertNotIn('--check', prep)
        self.assertIn('--allow-repin', prep)
        chk = steps[-1].argv
        self.assertEqual(chk[chk.index('--stall-min') + 1], '3')

    def test_default_suites_do_not_include_sweep(self):
        self.assertFalse([s for s in suite.plan({'gate', 'bench'}, '/o', 4) if s.name.startswith('sweep-')])

    def test_no_limit_means_no_budget(self):
        self.assertIsNone(suite.budget_left(100, None))
        self.assertEqual(suite.budget_left(60, 2), 1.0)

    def test_judge_reads_the_sweep_line_and_the_exit_code(self):
        self.assertTrue(suite.judge_sweep(0, 'x\nSWEEP OK: done')[0])
        self.assertEqual(suite.judge_sweep(1, 'SWEEP FAILED: boom'), (False, 'FAILED: boom'))
        self.assertFalse(suite.judge_sweep(0, 'SWEEP FAILED: boom')[0])
        self.assertFalse(suite.judge_sweep(0, 'FIN OK: not this suite')[0])
        self.assertFalse(suite.judge_sweep(1, 'SWEEP OK: but the exit code says no')[0])
        self.assertTrue(suite.judge_sweep(sweep.EXIT_PARTIAL, 'SWEEP OK: stopped')[0])           # partial and undecided are read
        self.assertTrue(suite.judge_sweep(sweep.EXIT_UNDECIDED, 'SWEEP OK: done. UNDECIDED: 1 jobs')[0])      # from the exit code
        self.assertFalse(suite.judge_sweep(12, 'SWEEP OK: an exit code nobody gave')[0])
        self.assertEqual((suite.EXIT_PARTIAL, suite.EXIT_UNDECIDED), (sweep.EXIT_PARTIAL, sweep.EXIT_UNDECIDED))

    def test_cells_carry_the_shard_sha_their_id_and_a_cap_and_the_check_waits_for_them(self):
        steps = {s.name: s for s in self.plan([root_cell(), l2_cell()], recheck=True)}
        s = steps['sweep-001-t15-A0-L7-root-m0']
        self.assertEqual(s.argv[s.argv.index('--shard-sha256') + 1], fin.sha256(self.shard))
        self.assertEqual(s.argv[s.argv.index('--cell-id') + 1], '001-t15-A0-L7-root-m0')
        self.assertEqual(s.limit_min, suite.CELL_MIN)
        self.assertEqual(steps['sweep-check'].after, ['sweep-001-t15-A0-L7-root-m0', 'sweep-002-t14-B1-L6-l2-m0'])
        self.assertTrue(steps['sweep-prepare'].always)


class SuiteArguments(Fixture):
    def run_suite(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            rc = suite.main(list(args))
        return rc, buf.getvalue()

    def test_sweep_needs_a_shard_file(self):
        rc, text = self.run_suite(self.out, '--suites', 'sweep', '--list')
        self.assertEqual(rc, 2)
        self.assertIn('--shard', text)

    def test_a_bad_shard_file_stops_the_suite_before_anything_runs(self):
        self.write_shard([root_cell(case='Z9')])
        rc, text = self.run_suite(self.out, '--suites', 'sweep', '--shard', self.shard)
        self.assertEqual(rc, 2)
        self.assertIn('is refused', text)
        self.assertFalse(os.path.exists(self.out))

    def test_sweep_runs_on_its_own(self):
        self.write_shard([root_cell()])
        rc, text = self.run_suite(self.out, '--suites', 'sweep,gate', '--shard', self.shard, '--list')
        self.assertEqual(rc, 2)
        self.assertIn('runs on its own', text)

    def test_list_prints_the_steps(self):
        self.write_shard([root_cell(), l2_cell()])
        rc, text = self.run_suite(self.out, '--suites', 'sweep', '--shard', self.shard, '--engine', 'python', '--recheck', '--list')
        self.assertEqual(rc, 0, text)
        self.assertIn('sweep-002-t14-B1-L6-l2-m0', text)
        self.assertIn('sweep-check', text)
        self.assertNotIn('selftest', text)


# ---------------------------------------------------------------- the dashboard files

class Dashboard(Fixture):
    def test_cells_on_one_square_share_it_and_the_square_fills_when_all_are_done(self):
        _d, cells = sweep.load_shard(self.write_shard([root_cell(t=14, case='A1', L=6, A1=[35]), root_cell(t=14, case='A1', L=6, mask=2, A1=[37]),
                                                       root_cell()]))
        steps = suite.plan({'sweep'}, '/o', 2, sweep=dict(shard=self.shard, engine='python', cells=cells, rs_dir=None, recheck=True, check_min=5))
        folder = os.path.join(self.tmp.name, 'feed')
        done = {}
        feed = suite.Feed(folder, steps, done, time.time())
        feed.start('running')
        run = get(os.path.join(folder, 'run.json'))
        self.assertEqual(run['work'], 'program')
        self.assertEqual(run['cells'], [['A', 14, 1, 6], ['A', 15, 0, 7]])
        st = get(os.path.join(folder, 'stages.json'))
        self.assertEqual((st['total'], st['cells'], st['cells_done'], st['shared_cells']), (5, 2, 0, []))
        done['sweep-prepare'] = {'ok': True, 'sec': 1.0, 'ran': True}
        feed.begin(steps[1])
        ck = get(os.path.join(folder, 'ckpt', 'split_A_14_1_6.json'))
        self.assertEqual((ck['subtasks_done'], len(ck['queue'])), (0, 2))          # two cells of the file on this square
        done[steps[1].name] = {'ok': True, 'sec': 2.0, 'ran': True}
        feed.end()
        self.assertFalse(os.path.exists(os.path.join(folder, 'results.jsonl')))
        done[steps[2].name] = {'ok': True, 'sec': 2.0, 'ran': True}
        feed.end()
        with open(os.path.join(folder, 'results.jsonl')) as f:
            rows = [json.loads(l) for l in f]
        self.assertEqual([(r['case'], r['t'], r['delta'], r['L']) for r in rows], [('A', 14, 1, 6)])
        self.assertFalse(os.path.exists(os.path.join(folder, 'ckpt', 'split_A_14_1_6.json')))
        self.assertEqual(get(os.path.join(folder, 'stages.json'))['cells_done'], 1)

    def test_a_failed_cell_turns_its_square_red(self):
        _d, cells = sweep.load_shard(self.write_shard([root_cell()]))
        steps = suite.plan({'sweep'}, '/o', 2, sweep=dict(shard=self.shard, engine='python', cells=cells, rs_dir=None, recheck=False, check_min=5))
        folder = os.path.join(self.tmp.name, 'feed')
        done = {s.name: {'ok': True, 'sec': 1.0, 'ran': True} for s in steps}
        done[steps[-1].name]['ok'] = False
        feed = suite.Feed(folder, steps, done, time.time())
        feed.start('running')
        self.assertEqual(get(os.path.join(folder, 'stages.json'))['failed_cells'], ['A|15|0|7'])


# ---------------------------------------------------------------- prepare and the pins

class Prepare(Fixture):
    def test_pins_record_the_shard_the_checker_the_engine_and_the_versions(self):
        put(os.path.join(self.tmp.name, 'win.json'), {'t=15 A0 L=7': {'alive': {'0': [49, 50]}}})
        self.write_shard([root_cell()], windows='win.json')
        with mock.patch.dict(os.environ, {'CERTSEARCH_SEED': '0'}):
            rc, text = self.prepare('python')
        self.assertEqual(rc, 0, text)
        self.assertIn('SWEEP OK: 1 cells; engine python', text.strip().splitlines()[-1])
        pins = get(os.path.join(self.out, 'pins.json'))
        self.assertEqual(pins['shard_sha256'], fin.sha256(self.shard))
        self.assertEqual(pins['windows_sha256'], fin.sha256(os.path.join(self.tmp.name, 'win.json')))
        self.assertEqual(pins['certify2_sha256'], fin.sha256(os.path.join(CUTS, 'certify2.py')))
        self.assertEqual(pins['engine'], 'python')
        self.assertIsNone(pins['binary'])
        self.assertEqual(pins['switches'], {'passed_to_the_search': {}, 'removed_from_the_runner': {'CERTSEARCH_SEED': '0'}})
        for k in ('numpy', 'scipy', 'python', 'commit', 'maxnodes', 'push_suffix'):
            self.assertIn(k, pins)
        self.assertEqual(pins['status'], 'computed, unreviewed')
        for f in ('rootgen.py', 'certify2.py', 'recheck.py'):
            self.assertTrue(os.path.exists(os.path.join(sweep.lib(self.out), f)), f)
        self.assertTrue(os.path.exists(os.path.join(self.out, 'sweep', 'windows.json')))

    def test_another_shard_file_in_the_same_output_folder_is_refused(self):
        self.write_shard([root_cell()])
        self.assertEqual(self.prepare('python')[0], 0)
        self.assertEqual(self.prepare('python')[0], 0)                       # the same file again is fine
        self.write_shard([root_cell(A1=[51])])
        rc, text = self.prepare('python')
        self.assertEqual(rc, 1)
        self.assertIn('use a new output folder', text)

    def test_another_engine_in_the_same_output_folder_is_refused(self):
        self.write_shard([root_cell()])
        self.assertEqual(self.prepare('python')[0], 0)
        rc, text = run_main('prepare', self.out, '--shard', self.shard, '--engine', 'rust', '--search', self.binary, '--rs-dir', self.rs)
        self.assertEqual(rc, 1)
        self.assertIn('started with the python engine', text)

    def test_a_changed_checker_in_lib_is_refused(self):
        self.write_shard([root_cell()])
        self.assertEqual(self.prepare('python')[0], 0)
        with open(os.path.join(sweep.lib(self.out), 'certify2.py'), 'a') as f:
            f.write('\n# changed\n')
        rc, text = self.prepare('python')
        self.assertEqual(rc, 1)
        self.assertIn('not the certify2.py this run was prepared with', text)

    def test_no_commit_known_is_said_in_the_pins(self):
        self.write_shard([root_cell()])
        with mock.patch.object(suite, 'commit', return_value=''):
            self.assertEqual(self.prepare('python')[0], 0)
        pins = get(os.path.join(self.out, 'pins.json'))
        self.assertEqual(pins['commit'], '')
        self.assertIn('UNKNOWN', pins['commit_note'])
        with mock.patch.object(suite, 'commit', return_value='b' * 40):
            self.assertEqual(self.prepare('python')[0], 1)                    # unknown -> known is a change of commit
            self.assertEqual(self.prepare('python', '--allow-repin')[0], 0)
        self.assertEqual(get(os.path.join(self.out, 'pins.json'))['commit_note'], '')

    @unittest.skipUnless(POSIX, 'the stand-in binary is a script')
    def test_another_binary_at_a_later_start_is_refused_unless_allowed_then_re_pinned_loudly(self):
        self.write_shard([root_cell()])
        self.assertEqual(self.prepare('rust')[0], 0)
        first = fin.sha256(self.binary)
        second = self.rebuild()
        rc, text = self.prepare('rust')                                       # no flag: refused, nothing changes
        self.assertEqual(rc, 1, text)
        self.assertIn('--allow-repin', text)
        self.assertEqual(get(os.path.join(self.out, 'sweep', 'sweep.json'))['search_sha256'], first)
        self.assertEqual([h['sha256'] for h in get(os.path.join(self.out, 'pins.json'))['binary_history']], [first])
        rc, text = self.prepare('rust', '--allow-repin')
        self.assertEqual(rc, 0, text)
        self.assertIn('RE-PINNED', text)
        pins = get(os.path.join(self.out, 'pins.json'))
        self.assertEqual([h['sha256'] for h in pins['binary_history']], [first, second])
        self.assertEqual(pins['binary']['sha256'], second)
        self.assertEqual(get(os.path.join(self.out, 'sweep', 'sweep.json'))['search_sha256'], second)
        rc, text = self.prepare('rust')                                       # the same binary again: no flag needed, no new entry
        self.assertEqual(rc, 0, text)
        self.assertNotIn('RE-PINNED', text)
        self.assertEqual(len(get(os.path.join(self.out, 'pins.json'))['binary_history']), 2)

    def test_another_commit_at_a_later_start_is_refused_unless_allowed(self):
        self.write_shard([root_cell()])
        with mock.patch.object(suite, 'commit', return_value='a' * 40):
            self.assertEqual(self.prepare('python')[0], 0)
            self.assertEqual(self.prepare('python')[0], 0)                   # the same commit again is fine
        self.assertEqual(get(os.path.join(self.out, 'sweep', 'sweep.json'))['commit'], 'a' * 40)
        with mock.patch.object(suite, 'commit', return_value='b' * 40):
            rc, text = self.prepare('python')
        self.assertEqual(rc, 1, text)
        self.assertIn('commit', text)
        self.assertIn('--allow-repin', text)
        pins = get(os.path.join(self.out, 'pins.json'))
        self.assertEqual(pins['commit'], 'a' * 40)                            # refused: the pins still name the first commit
        with mock.patch.object(suite, 'commit', return_value='b' * 40):
            rc, text = self.prepare('python', '--allow-repin')
        self.assertEqual(rc, 0, text)
        self.assertIn('RE-PINNED', text)
        pins = get(os.path.join(self.out, 'pins.json'))
        self.assertEqual(pins['commit'], 'b' * 40)
        self.assertEqual([h['commit'] for h in pins['commit_history']], ['a' * 40, 'b' * 40])

    def test_an_unknown_commit_after_a_known_one_is_a_change_too(self):
        self.write_shard([root_cell()])
        with mock.patch.object(suite, 'commit', return_value='a' * 40):
            self.assertEqual(self.prepare('python')[0], 0)
        with mock.patch.object(suite, 'commit', return_value=''):
            self.assertEqual(self.prepare('python')[0], 1)

    def test_a_bad_shard_or_engine_fails(self):
        self.write_shard([root_cell(L='7')])
        rc, text = self.prepare('python')
        self.assertEqual(rc, 1)
        self.assertIn('is refused', text)
        self.write_shard([root_cell()])
        self.assertIn('rust or python', self.prepare('perl')[1])
        self.assertEqual(run_main('prepare', self.out, '--shard', self.shard, '--engine', 'rust')[0], 1)        # no binary

    @unittest.skipUnless(POSIX, 'the stand-in binary is a script')
    def test_the_rust_binary_is_pinned(self):
        self.write_shard([root_cell()])
        rc, text = self.prepare('rust')
        self.assertEqual(rc, 0, text)
        self.assertIn('(pinned)', text)
        pins = get(os.path.join(self.out, 'pins.json'))
        self.assertEqual(pins['binary'], {'path': self.binary, 'sha256': fin.sha256(self.binary)})

    @unittest.skipUnless(POSIX, 'the stand-in binary is a script')
    def test_a_binary_that_fails_its_selftest_stops_prepare_and_no_other_engine_runs(self):
        self.write_shard([root_cell()])
        put(self.binary, '#!/bin/sh\necho broken\nexit 1\n')
        os.chmod(self.binary, 0o755)
        rc, text = self.prepare('rust')
        self.assertEqual(rc, 1)
        self.assertIn('other engine was not tried', text)


# ---------------------------------------------------------------- one cell

@unittest.skipUnless(POSIX, 'the stand-in binary is a script')
class Cells(Fixture):
    def setUp(self):
        super().setUp()
        self.write_shard([root_cell(A1=[49, 50, 52]), root_cell(case='B0', A1=[44], sets=['c5,c7', 'c5,c7,c11', 'c8']),
                          l2_cell(classes=['10', '11'], sets=['c5,c7', 'c8'], maxnodes=1234)])
        rc, text = self.prepare('rust')
        self.assertEqual(rc, 0, text)

    def calls(self, n):
        with open(os.path.join(self.cdir(n), 'root', 'drive2_calls.log')) as f:
            return [json.loads(l) for l in f]

    def test_a_root_cell_runs_the_driver_on_its_own_windows_and_is_marked_finished(self):
        rc, text = run_main('cell', self.out, '--cell', '1', '--workers', '3')
        self.assertEqual(rc, 0, text)
        (c,) = self.calls(1)
        rd = os.path.join(self.cdir(1), 'root')
        self.assertEqual(c['argv'], [sweep.lib(self.out), os.path.join(self.cdir(1), 'windows.json'), rd, '3', 'c5,c7', '7'])
        self.assertEqual(c['windows']['t=15 A0 L=7']['alive'], {'0': [49, 50, 52]})
        self.assertEqual((c['t'], c['binary'], c['knobs']), (15, self.binary, []))
        self.assertTrue(os.path.exists(os.path.join(rd, 'root_t15_A0_L7_m0_c11_49_50.res.json')))
        self.assertTrue(os.path.exists(os.path.join(rd, 'root_t15_A0_L7_m0_c11_52_52.res.json')))
        marker = get(os.path.join(self.cdir(1), 'cell.json'))
        self.assertEqual(marker['jobs'], len(sweep.root_names(get(os.path.join(self.out, 'sweep', 'sweep.json'))['cells'][0])))
        self.assertIn('not checked here', marker['status'])
        self.assertNotIn('push_args.json', os.listdir(rd))                      # one set: no retry

    def test_a_finished_cell_is_skipped(self):
        self.assertEqual(run_main('cell', self.out, '--cell', '1')[0], 0)
        rc, text = run_main('cell', self.out, '--cell', '1')
        self.assertEqual(rc, 0, text)
        self.assertIn('already finished', text)
        self.assertEqual(len(self.calls(1)), 1)                                 # the driver did not run again

    def test_later_sets_retry_the_survivors_with_push(self):
        with mock.patch.dict(os.environ, {'STUB_SURVIVE': '44'}):
            rc, text = run_main('cell', self.out, '--cell', '2', '--workers', '2')
        self.assertEqual(rc, 0, text)
        rd = os.path.join(self.cdir(2), 'root')
        a = get(os.path.join(rd, 'push_args.json'))
        self.assertEqual(a['argv'], [sweep.lib(self.out), rd, '2', '15', '7', '200000', 'c5,c7,c11;c8'])
        self.assertEqual((a['suffix'], a['lmax']), ('w', '7'))
        marker = get(os.path.join(self.cdir(2), 'cell.json'))
        self.assertTrue(marker['folders']['root']['survivors_of_the_first_set'])
        self.assertTrue(marker['folders']['root']['excluded_by_a_later_set'])

    def test_a_level2_cell_runs_every_class_and_a1_once_per_set(self):
        rc, text = run_main('cell', self.out, '--cell', '3', '--workers', '2')
        self.assertEqual(rc, 0, text)
        for folder in ('l2', 'l2_set2'):
            names = sorted(f for f in os.listdir(os.path.join(self.cdir(3), folder)) if f.endswith('.res.json'))
            self.assertEqual(names, ['l2_t14_B1_L6_m0_c10_31.res.json', 'l2_t14_B1_L6_m0_c11_31.res.json'], folder)
        r = get(os.path.join(self.cdir(3), 'l2_set2', 'l2_t14_B1_L6_m0_c10_31.res.json'))
        self.assertEqual((r['groups'], r['maxnodes'], r['binary']), (['c8'], 1234, self.binary))
        self.assertIn('engine: rust certsearch', text)

    def test_a_driver_that_fails_leaves_the_cell_unfinished_without_cut_off_files(self):
        with mock.patch.dict(os.environ, {'STUB_FAIL': '1'}):
            rc, text = run_main('cell', self.out, '--cell', '1')
        self.assertEqual(rc, 1)
        self.assertIn('SWEEP FAILED', text)
        self.assertFalse(os.path.exists(os.path.join(self.cdir(1), 'cell.json')))
        self.assertNotIn('root_t15_cut_0_0.jsonl', os.listdir(os.path.join(self.cdir(1), 'root')))

    def test_the_suite_s_shard_sha_and_cell_id_must_match_sweep_json(self):
        sha = fin.sha256(self.shard)
        rc, text = run_main('cell', self.out, '--cell', '1', '--shard-sha256', '0' * 64, '--cell-id', '001-t15-A0-L7-root-m0')
        self.assertEqual(rc, 1)
        self.assertIn('use a new output folder', text)
        rc, text = run_main('cell', self.out, '--cell', '1', '--shard-sha256', sha, '--cell-id', '001-t15-B0-L7-root-m0')
        self.assertEqual(rc, 1)
        self.assertIn('not 001-t15-B0-L7-root-m0 as planned', text)
        self.assertFalse(os.path.exists(os.path.join(self.cdir(1), 'root')))                 # nothing ran
        rc, text = run_main('cell', self.out, '--cell', '1', '--shard-sha256', sha, '--cell-id', '001-t15-A0-L7-root-m0')
        self.assertEqual(rc, 0, text)

    def test_cell_json_records_the_definition_the_shard_and_the_commit(self):
        with mock.patch.object(suite, 'commit', return_value='c' * 40):
            self.assertEqual(run_main('cell', self.out, '--cell', '3')[0], 0)
        m = get(os.path.join(self.cdir(3), 'cell.json'))
        self.assertEqual(m['definition'], dict(t=14, case='B1', L=6, level='level2', mask=0, A1=[31], sets=[['c5', 'c7'], ['c8']],
                                               classes=[[1, 0], [1, 1]], maxnodes=1234, engine='rust'))
        self.assertEqual((m['shard_sha256'], m['commit'], m['search_sha256']), (fin.sha256(self.shard), 'c' * 40, fin.sha256(self.binary)))

    def test_a_finished_cell_whose_definition_changed_fails_and_is_not_skipped(self):
        self.assertEqual(run_main('cell', self.out, '--cell', '1')[0], 0)
        path = os.path.join(self.out, 'sweep', 'sweep.json')
        cfg = get(path)
        cfg['cells'][0]['sets'] = [['c5', 'c7', 'c11']]
        put(path, cfg)
        rc, text = run_main('cell', self.out, '--cell', '1')
        self.assertEqual(rc, 1)
        self.assertIn('cell.json was written for another definition', text)
        self.assertEqual(len(self.calls(1)), 1)                                 # not run again either

    def test_a_finished_cell_from_another_commit_or_shard_fails(self):
        self.assertEqual(run_main('cell', self.out, '--cell', '1')[0], 0)
        with mock.patch.object(suite, 'commit', return_value='d' * 40):
            rc, text = run_main('cell', self.out, '--cell', '1')
        self.assertEqual(rc, 1)
        self.assertIn('another commit', text)
        path = os.path.join(self.out, 'sweep', 'sweep.json')
        cfg = get(path)
        cfg['shard_sha256'] = 'e' * 64
        put(path, cfg)
        rc, text = run_main('cell', self.out, '--cell', '1')
        self.assertEqual(rc, 1)
        self.assertIn('another shard_sha256', text)

    def test_a_missing_result_file_leaves_the_cell_unfinished(self):
        with mock.patch.dict(os.environ, {'STUB_SKIP': 'root_t15_A0_L7_m0_c11_52_52'}):
            rc, text = run_main('cell', self.out, '--cell', '1')
        self.assertEqual(rc, 1)
        self.assertIn('without 1 of its result files', text)
        self.assertFalse(os.path.exists(os.path.join(self.cdir(1), 'cell.json')))

    def test_crashed_jobs_fail_the_step_but_the_driver_did_finish(self):
        with mock.patch.dict(os.environ, {'STUB_CRASH': "RuntimeError('boom')"}):
            rc, text = run_main('cell', self.out, '--cell', '1')
        self.assertEqual(rc, 1)
        self.assertIn('ended with an error', text)
        self.assertTrue(get(os.path.join(self.cdir(1), 'cell.json'))['crashed'])
        rc, text = run_main('cell', self.out, '--cell', '1')                   # called again: it fails again, it is not skipped as OK
        self.assertEqual(rc, 1)
        self.assertIn('jobs ended with an error', text)
        self.assertEqual(len(self.calls(1)), 1)

    def test_a_node_limit_is_not_a_crash_but_the_cell_is_undecided(self):
        with mock.patch.dict(os.environ, {'STUB_CRASH': 'node budget exhausted'}):
            rc, text = run_main('cell', self.out, '--cell', '1')
        self.assertEqual(rc, sweep.EXIT_UNDECIDED, text)
        m = get(os.path.join(self.cdir(1), 'cell.json'))
        self.assertIn('UNDECIDED: %d jobs' % m['jobs'], text)                  # every job hit the node limit here
        self.assertEqual((m['crashed'], len(m['undecided'])), ([], m['jobs']))
        u = m['undecided'][0]
        self.assertEqual((u['job'][:19], u['why'], u['A1']), ('root_t15_A0_L7_m0_c', 'node limit', [49, 50]))
        self.assertIn('undecided', m['status'])
        rc, text = run_main('cell', self.out, '--cell', '1')                   # skipped, and still undecided
        self.assertEqual(rc, sweep.EXIT_UNDECIDED, text)
        self.assertIn('already finished', text)

    def test_retry_attempts_that_end_in_an_error_make_the_cell_undecided(self):
        with mock.patch.dict(os.environ, {'STUB_SURVIVE': '44', 'STUB_PUSH_ERR': '1'}):
            rc, text = run_main('cell', self.out, '--cell', '2')
        self.assertEqual(rc, sweep.EXIT_UNDECIDED, text)
        us = get(os.path.join(self.cdir(2), 'cell.json'))['undecided']
        self.assertTrue(us)
        for u in us:
            self.assertEqual((u['why'], u['attempts']), ('retry error', [['c5,c7,c11', 'error: boom'], ['c8', 'error: boom']]))

    def test_the_time_budget_stops_the_cell_removes_cut_off_files_and_leaves_it_unfinished(self):
        with mock.patch.dict(os.environ, {'STUB_SLEEP': '60'}):
            rc, text = run_main('cell', self.out, '--cell', '1', '--budget-min', '0.02')
        self.assertEqual(rc, sweep.EXIT_PARTIAL, text)
        last = text.strip().splitlines()[-1]
        self.assertTrue(last.startswith('SWEEP OK:') and 'PARTIAL' in last, last)
        rd = os.path.join(self.cdir(1), 'root')
        self.assertFalse([f for f in os.listdir(rd) if f.endswith('.jsonl')])        # clean_partial.py removed the cut-off file
        self.assertFalse(os.path.exists(os.path.join(self.cdir(1), 'cell.json')))
        rc, text = run_main('cell', self.out, '--cell', '1', '--budget-min', 'none')      # started again with time: it finishes
        self.assertEqual(rc, 0, text)
        self.assertTrue(os.path.exists(os.path.join(self.cdir(1), 'cell.json')))

    def test_a_used_up_budget_skips_the_cell_as_partial(self):
        rc, text = run_main('cell', self.out, '--cell', '1', '--budget-min', '0')
        self.assertEqual(rc, sweep.EXIT_PARTIAL, text)
        self.assertIn('PARTIAL', text)
        self.assertFalse(os.path.exists(os.path.join(self.cdir(1), 'root')))

    def test_a_cell_resumed_under_another_binary_names_both_in_order(self):
        """Review finding A: 4 of the cell's 8 jobs made by binary A, the other 4 by binary B after a re-pin."""
        self.out = os.path.join(self.tmp.name, 'run2', 'out')               # a run of its own (setUp prepared another shard)
        self.write_shard([root_cell(A1=[49, 50, 52, 53])])                   # 2 runs of A_1 x 4 classes: 8 jobs
        self.assertEqual(self.prepare('rust')[0], 0)
        first = fin.sha256(self.binary)
        with mock.patch.dict(os.environ, {'STUB_STOP_LO': '52'}):           # the driver dies after the 4 jobs of 49..50
            self.assertEqual(run_main('cell', self.out, '--cell', '1')[0], 1)
        rd = os.path.join(self.cdir(1), 'root')
        self.assertEqual(len([f for f in os.listdir(rd) if f.endswith('.res.json')]), 4)
        second = self.rebuild('the build of the node that took the job over')
        self.assertEqual(self.prepare('rust', '--allow-repin')[0], 0)
        rc, text = run_main('cell', self.out, '--cell', '1')
        self.assertEqual(rc, 0, text)
        m = get(os.path.join(self.cdir(1), 'cell.json'))
        self.assertEqual(m['jobs'], 8)
        self.assertEqual(m['binaries'], [first, second])
        self.assertEqual([r['result_files_at_start'] for r in m['binary_runs']], [0, 4])
        self.assertEqual(m['search_sha256'], second)
        report = sweep.run_report(self.out)
        self.assertEqual(report['repinned'], [dict(cell='001-t15-A0-L7-root-m0', binaries=[first, second], finished=True)])
        self.assertEqual(report['binary_history'], [first, second])

    def test_a_cell_made_by_one_binary_names_one(self):
        self.assertEqual(run_main('cell', self.out, '--cell', '1')[0], 0)
        self.assertEqual(get(os.path.join(self.cdir(1), 'cell.json'))['binaries'], [fin.sha256(self.binary)])
        self.assertEqual(sweep.run_report(self.out)['repinned'], [])

    def test_a_cell_number_outside_the_file_fails(self):
        self.assertEqual(run_main('cell', self.out, '--cell', '4')[0], 1)

    def test_stopping_a_cell_stops_its_driver_and_a_restart_finishes_it(self):
        env = dict(os.environ, STUB_SLEEP='120')
        p = subprocess.Popen([sys.executable, os.path.join(CS, 'sweep.py'), 'cell', self.out, '--cell', '1'], env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        pidfile = os.path.join(self.cdir(1), 'root', 'drive2_pid')
        try:
            end = time.time() + 30
            while time.time() < end and not (os.path.exists(pidfile) and os.path.getsize(pidfile)):
                time.sleep(0.1)
            self.assertTrue(os.path.exists(pidfile), 'the stand-in driver did not start')
            with open(pidfile) as f:
                driver = int(f.read())
            p.send_signal(signal.SIGTERM)                                   # what the suite sends a step it stops
            self.assertEqual(p.wait(timeout=60), 128 + signal.SIGTERM)
            end = time.time() + 10
            while time.time() < end and alive(driver):
                time.sleep(0.1)
            self.assertFalse(alive(driver), 'the driver is still running')
        finally:
            if p.poll() is None:
                p.kill()
        self.assertFalse(os.path.exists(os.path.join(self.cdir(1), 'cell.json')))
        self.assertFalse([f for f in os.listdir(os.path.join(self.cdir(1), 'root')) if f.endswith('.jsonl')])      # no cut-off file
        rc, text = run_main('cell', self.out, '--cell', '1')
        self.assertEqual(rc, 0, text)


def alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:                                    # a zombie that has not been reaped yet is not running
        with open('/proc/%d/stat' % pid) as f:
            return f.read().rsplit(')', 1)[1].split()[0] != 'Z'
    except OSError:
        return True


# ---------------------------------------------------------------- the exact re-check

class Check(Fixture):
    LINE = 'groups 1; certificates: %d checked, %d failed; root claims: 0 checked, 0 uncovered; leaf claims: 0 checked, 0 uncovered'

    def setUp(self):
        super().setUp()
        self.write_shard([root_cell()])
        rc, text = self.prepare('python', '--check-engine', 'python')
        self.assertEqual(rc, 0, text)
        self.folder = os.path.join(self.cdir(1), 'root')
        put(os.path.join(self.folder, 'root_t15_A0_L7_m0_c11_49_50.jsonl'), '{"leaf": 1}\n' * 3)       # as many as its leaves
        put(os.path.join(self.folder, 'root_t15_A0_L7_m0_c11_49_50.res.json'), {'leaves': 3, 'excluded': [49, 50]})
        put(os.path.join(self.cdir(1), 'cell.json'), {'status': 'the drivers finished this cell'})

    def recheck_says(self, line, code=0, sha=None):
        sha = sha or fin.sha256(os.path.join(CUTS, 'certify2.py'))
        put(os.path.join(sweep.lib(self.out), 'recheck.py'),
            'import sys\nprint("certify2.py sha256 %s")\nprint(%r)\nsys.exit(%d)\n' % (sha, line, code))
        return run_main('check', self.out)

    def test_a_clean_check_writes_its_result_next_to_the_files(self):
        rc, text = self.recheck_says(self.LINE % (3, 0))
        self.assertEqual(rc, 0, text)
        self.assertIn('3 certificates checked, 0 failed (certificates only, no claims)', text)
        v = get(os.path.join(self.folder, 'recheck.json'))
        self.assertEqual((v['certificates'], v['failed'], v['rc']), (3, 0, 0))
        self.assertIn('none is checked', v['note'])
        self.assertEqual(get(os.path.join(self.out, 'sweep', 'recheck.json'))['certificates'], 3)

    def test_a_failed_certificate_fails(self):
        self.assertEqual(self.recheck_says(self.LINE % (3, 1))[0], 1)

    def test_a_nonzero_exit_or_no_summary_fails(self):
        self.assertEqual(self.recheck_says(self.LINE % (3, 0), code=1)[0], 1)
        self.assertEqual(self.recheck_says('RESULT: all certificates passed')[0], 1)

    def test_no_certificate_checked_where_the_results_name_some_fails(self):
        rc, text = self.recheck_says(self.LINE % (0, 0))
        self.assertEqual(rc, 1)
        self.assertIn('0 certificates checked, but the result files imply at least 3', text)

    def test_fewer_certificates_than_the_result_files_imply_fails(self):
        rc, text = self.recheck_says(self.LINE % (2, 0))
        self.assertEqual(rc, 1)
        self.assertIn('imply at least 3', text)
        self.assertEqual(get(os.path.join(self.folder, 'recheck.json'))['at_least_expected'], 3)

    def test_a_cell_without_cell_json_fails_the_check_even_if_its_files_pass(self):
        os.remove(os.path.join(self.cdir(1), 'cell.json'))
        rc, text = self.recheck_says(self.LINE % (3, 0))
        self.assertEqual(rc, 1)
        self.assertIn('cells not finished, so not covered: 001-t15-A0-L7-root-m0', text)
        total = get(os.path.join(self.out, 'sweep', 'recheck.json'))
        self.assertEqual((total['cells_covered'], total['cells_not_finished']), ([], ['001-t15-A0-L7-root-m0']))

    def test_another_checker_than_the_one_prepared_fails(self):
        rc, text = self.recheck_says(self.LINE % (3, 0), sha='0' * 64)
        self.assertEqual(rc, 1)
        self.assertIn('not the one prepared', text)

    def test_no_certificate_files_fails(self):
        os.remove(os.path.join(self.folder, 'root_t15_A0_L7_m0_c11_49_50.jsonl'))
        rc, text = run_main('check', self.out)
        self.assertEqual(rc, 1)
        self.assertIn('no certificate files', text)

    def stub(self, body):
        put(os.path.join(sweep.lib(self.out), 'recheck.py'), 'import sys, time\nprint("certify2.py sha256 %s", flush=True)\n%s\n' % (
            fin.sha256(os.path.join(CUTS, 'certify2.py')), body))

    def test_a_recheck_whose_pool_worker_died_is_stopped_at_once(self):
        """certify2.py raises SystemExit on a record type it does not know; in recheck.py's pool that hangs for ever (C)."""
        self.stub('print("unknown record type at x.jsonl:1", flush=True)\ntime.sleep(120)\nprint(%r)' % (self.LINE % (3, 0)))
        t0 = time.time()
        with mock.patch.object(sweep, 'WATCH_POLL_SEC', 0.2):
            rc, text = run_main('check', self.out)                            # default stall limit (10 minutes): not what stops it
        self.assertEqual(rc, 1, text)
        self.assertLess(time.time() - t0, 60)
        self.assertIn('cannot read a record', text)
        self.assertIn('stopped at once', get(os.path.join(self.folder, 'recheck.json'))['stopped'])

    @unittest.skipUnless(os.path.isdir('/proc/self'), 'the stall test reads /proc')
    def test_an_idle_recheck_is_stopped_as_a_stall(self):
        self.stub('time.sleep(120)\nprint(%r)' % (self.LINE % (3, 0)))
        t0 = time.time()
        with mock.patch.object(sweep, 'WATCH_POLL_SEC', 0.2):
            rc, text = run_main('check', self.out, '--stall-min', '0.03')
        self.assertEqual(rc, 1, text)
        self.assertLess(time.time() - t0, 60)
        self.assertIn('stopped as a stall', text)
        self.assertIn('stall', get(os.path.join(self.out, 'sweep', 'recheck.json'))['failed_folders'][0])

    @unittest.skipUnless(os.path.isdir('/proc/self'), 'the stall test reads /proc')
    def test_a_busy_recheck_that_prints_nothing_is_not_a_stall(self):
        self.stub('end = time.time() + 4\nwhile time.time() < end:\n    pass\nprint(%r)' % (self.LINE % (3, 0)))
        with mock.patch.object(sweep, 'WATCH_POLL_SEC', 0.2):
            rc, text = run_main('check', self.out, '--stall-min', '0.03')     # 1.8 s without a line, but a core busy
        self.assertEqual(rc, 0, text)

    def test_a_check_without_the_watchdog_still_works(self):
        self.stub('print(%r)' % (self.LINE % (3, 0)))
        self.assertEqual(run_main('check', self.out, '--stall-min', '0')[0], 0)


class CheckParallel(Fixture):
    """The python engine runs recheck.py on several folders at once, at most --workers of them."""
    LINE = Check.LINE
    STUB = textwrap.dedent('''\
        import os, sys, time
        d, nproc = sys.argv[1], sys.argv[2]
        bar = os.environ['STUB_BARRIER']
        open(os.path.join(bar, os.path.basename(os.path.dirname(d))), 'w').write(nproc)
        end = time.time() + 20
        while len(os.listdir(bar)) < 2 and time.time() < end:      # waits for the other folder: only parallel calls get on
            time.sleep(0.05)
        print("certify2.py sha256 %s")
        print(%r %% (3 if len(os.listdir(bar)) >= 2 else 0, 0))
        ''')

    def setUp(self):
        super().setUp()
        self.write_shard([root_cell(), root_cell(A1=[55])])
        rc, text = self.prepare('python', '--check-engine', 'python')
        self.assertEqual(rc, 0, text)
        for n, (lo, hi) in ((1, (49, 50)), (2, (55, 55))):
            name = 'root_t15_A0_L7_m0_c11_%d_%d' % (lo, hi)
            put(os.path.join(self.cdir(n), 'root', name + '.jsonl'), '{"leaf": 1}\n' * 3)       # as many as its leaves
            put(os.path.join(self.cdir(n), 'root', name + '.res.json'), {'leaves': 3})
            put(os.path.join(self.cdir(n), 'cell.json'), {'status': 'the drivers finished this cell'})
        self.bar = os.path.join(self.tmp.name, 'barrier')
        os.makedirs(self.bar)

    def test_folders_are_checked_at_the_same_time_with_the_workers_shared(self):
        put(os.path.join(sweep.lib(self.out), 'recheck.py'), self.STUB % (fin.sha256(os.path.join(CUTS, 'certify2.py')), self.LINE))
        with mock.patch.dict(os.environ, {'STUB_BARRIER': self.bar}):
            rc, text = run_main('check', self.out, '--workers', '4')
        self.assertEqual(rc, 0, text)
        self.assertEqual(sorted(os.listdir(self.bar)), ['001-t15-A0-L7-root-m0', '002-t15-A0-L7-root-m0'])
        for name in os.listdir(self.bar):
            with open(os.path.join(self.bar, name)) as f:
                self.assertEqual(f.read(), '2')                               # 4 workers, 2 folders at a time: 2 processes each
        self.assertEqual(get(os.path.join(self.out, 'sweep', 'recheck.json'))['certificates'], 6)

    def test_the_results_are_the_same_one_at_a_time_and_in_parallel(self):
        stub = 'import os, sys\nprint("certify2.py sha256 %s")\nprint(%r %% (3 if "001-" in sys.argv[1] else 4, 0))\n' % (
            fin.sha256(os.path.join(CUTS, 'certify2.py')), self.LINE)
        put(os.path.join(sweep.lib(self.out), 'recheck.py'), stub)
        got = {}
        for w in ('1', '4'):
            self.assertEqual(run_main('check', self.out, '--workers', w)[0], 0)
            got[w] = [get(os.path.join(self.cdir(n), 'root', 'recheck.json')) for n in (1, 2)] + \
                [get(os.path.join(self.out, 'sweep', 'recheck.json'))]
        self.assertEqual(got['1'], got['4'])
        self.assertEqual(got['1'][2]['certificates'], 7)


# The lines rust/certcheck-fast prints (src/main.rs): CERTCHECK_GROUPS and CERTCHECK_GROUP on stderr with
# CERTCHECK_PROGRESS, the summary line, the split-records line, the fast-path line on stderr, RESULT. One certificate per
# line of a file that is not a split. Knobs: STUB_CC_FAIL (a failed certificate), STUB_CC_DISAGREE (fast and exact disagree;
# the real binary still passes then, its verdict is the exact one), STUB_CC_NOSUMMARY, STUB_CC_EXIT, STUB_CC_DROP (one
# certificate fewer), STUB_CC_EXTRA (one more), STUB_CC_HIDE (a group not listed), STUB_CC_LOG (how it was called).
CERTCHECK_STUB = textwrap.dedent('''\
    #!/usr/bin/env python3
    import json, os, re, sys
    d, nproc = sys.argv[1], sys.argv[2]
    env = os.environ
    if env.get('STUB_CC_LOG'):
        with open(env['STUB_CC_LOG'], 'a') as f:
            f.write(json.dumps(dict(argv=sys.argv[1:], mode=env.get('CERTCHECK_MODE'), progress=env.get('CERTCHECK_PROGRESS'),
                                    skip=env.get('CERTCHECK_SKIP'), files=sorted(os.listdir(d)),
                                    links=all(os.path.islink(os.path.join(d, n)) for n in os.listdir(d)))) + '\\n')
    groups = {}
    for n in sorted(os.listdir(d)):
        m = re.match(r'(?:root|fb|l2)_t(\\d+)_(A0|A1|B0|B1)_L(\\d+)_m(\\d+)_', n)
        key = 'cell %d %s %d %d' % (int(m.group(1)), m.group(2), int(m.group(3)), int(m.group(4))) if m else 'file ' + n
        with open(os.path.join(d, n)) as f:
            groups[key] = groups.get(key, 0) + sum(1 for l in f if l.strip() and '"split"' not in l)     # splits are not certificates
    names = sorted(groups)[1 if env.get('STUB_CC_HIDE') else 0:]
    sys.stderr.write('CERTCHECK_GROUPS ' + json.dumps({'groups': [{'name': n, 'files': 1, 'bytes': 1, 'claims': 0} for n in names],
                                                       'threads': int(nproc)}) + '\\n')
    tot = fail = 0
    for i, n in enumerate(names):
        c = groups[n] - (1 if env.get('STUB_CC_DROP') and i == 0 else 0) + (1 if env.get('STUB_CC_EXTRA') and i == 0 else 0)
        f = 1 if env.get('STUB_CC_FAIL') and i == 0 else 0
        if f:
            print('GROUP FAILED ' + n)
            print('FAIL x.jsonl:1: the bound is not negative')
        sys.stderr.write('CERTCHECK_GROUP ' + json.dumps({'name': n, 'failed': bool(f), 'certs': c, 'certs_failed': f, 'claims': 0,
                         'claims_uncovered': 0, 'claims2': 0, 'leaf_claims': 0, 'leaf_claims_uncovered': 0, 'splits': 0,
                         'bad_records': 0, 'messages': f, 'sec': 0.0, 'worst_so_far': '-1e0'}) + '\\n')
        tot += c
        fail += f
    if not env.get('STUB_CC_NOSUMMARY'):
        print('groups %d; certificates: %d checked, %d failed; root claims: 0 checked, 0 uncovered; leaf claims: 0 checked, '
              '0 uncovered' % (len(names), tot, fail))
    print('of the root claims, level-2 claims: 0 checked, 0 uncovered; split records: 0; unusable records: 0; '
          'patterns visited by the claims: 0')
    print('least negative proved bound: -1e0;  wall 0.0 s on %s threads' % nproc)
    dis = 1 if env.get('STUB_CC_DISAGREE') else 0
    if dis:
        sys.stderr.write('FASTBUG x.jsonl:1: fast path accepted (-1e0), exact function: the bound is not negative\\n')
    sys.stderr.write('fast path: %d accepted, 1 left to the exact function; disagreements (CERTCHECK_MODE=both): %d; '
                     'largest fast-exact gap (scaled by lden): 0e0\\n' % (tot - 1, dis))
    print('RESULT: ' + ('FAILED' if fail else 'all certificates passed, all claims covered'))
    sys.exit(int(env.get('STUB_CC_EXIT') or (1 if fail else 0)))
    ''')
CC_KNOBS = ('STUB_CC_FAIL', 'STUB_CC_DISAGREE', 'STUB_CC_NOSUMMARY', 'STUB_CC_EXIT', 'STUB_CC_DROP', 'STUB_CC_HIDE', 'STUB_CC_LOG',
            'STUB_CC_EXTRA')


class CheckRustFixture(Fixture):
    """The stand-in certcheck-fast and the helpers of the rust check engine tests (no tests of its own)."""

    def setUp(self):
        super().setUp()
        for k in CC_KNOBS:
            os.environ.pop(k, None)
        self.cc = os.path.join(self.tmp.name, 'cc', 'certcheck-fast')
        put(self.cc, CERTCHECK_STUB)
        os.chmod(self.cc, 0o755)
        self.log = os.path.join(self.tmp.name, 'cc.log')
        os.environ['STUB_CC_LOG'] = self.log

    def files(self, cells, data):
        """data: {(cell number, folder): {file name: (certificate lines, result file)}}"""
        self.write_shard(cells)
        rc, text = self.prepare('python', '--check-engine', 'rust', '--check', self.cc)
        self.assertEqual(rc, 0, text)
        for (n, folder), files in data.items():
            for name, (lines, res) in files.items():
                put(os.path.join(self.cdir(n), folder, name + '.jsonl'), '{"leaf": 1}\n' * lines)
                put(os.path.join(self.cdir(n), folder, name + '.res.json'), res)
        for n in {n for n, _f in data}:
            put(os.path.join(self.cdir(n), 'cell.json'), {'status': 'the drivers finished this cell'})

    def standard(self):
        """A root cell, and a level-2 cell with two sets whose folders hold files of the same name (two views)."""
        l2 = {'l2_t14_B1_L6_m0_c10_31': (2, {'excluded': [1], 'records': 2})}       # records: every line, as the drivers count
        self.files([root_cell(), l2_cell(sets=['c5,c7', 'c8'])],
                   {(1, 'root'): {'root_t15_A0_L7_m0_c11_49_50': (3, {'leaves': 3})}, (2, 'l2'): l2, (2, 'l2_set2'): l2})

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(l) for l in f]

    def check(self, **knobs):
        with mock.patch.dict(os.environ, knobs):
            return run_main('check', self.out, '--workers', '4')


class CertcheckResultLine(unittest.TestCase):
    """read_certcheck and the RESULT line: certcheck adds ' (N entries not read)' when it ignored entries (the .res.json
    files beside the certificates), and nothing else may follow the line."""

    def no_result_line(self, line):
        _facts, problems = sweep.read_certcheck(0, 'least negative proved bound: -1e0\n%s\n' % line, [])
        return any(p.startswith('no line') for p in problems)

    def test_the_line_with_the_number_of_entries_not_read_passes(self):
        self.assertFalse(self.no_result_line(sweep.PASSED_LINE))
        self.assertFalse(self.no_result_line(sweep.PASSED_LINE + ' (3 entries not read)'))
        self.assertFalse(self.no_result_line(sweep.PASSED_LINE + ' (120 entries not read)'))

    def test_the_line_with_other_trailing_text_fails(self):
        for line in (sweep.PASSED_LINE + ' (3 entries not read) but one failed', sweep.PASSED_LINE + ' (x entries not read)',
                     sweep.PASSED_LINE + ' ', sweep.PASSED_LINE + ' (3 entries)', sweep.PASSED_LINE + '(3 entries not read)',
                     sweep.PASSED_LINE + ' (-3 entries not read)', 'RESULT: all certificates passed', 'x ' + sweep.PASSED_LINE):
            self.assertTrue(self.no_result_line(line), line)


@unittest.skipUnless(POSIX, 'the stand-in certcheck is a script')
class CheckRust(CheckRustFixture):
    """--check-engine rust: rust/certcheck-fast in mode both over flat views of links."""

    def test_a_clean_check_runs_mode_both_on_links_and_writes_every_recheck_json(self):
        self.standard()
        rc, text = self.check()
        self.assertEqual(rc, 0, text)
        self.assertIn('fast path and exact function agree', text)
        calls = self.calls()
        self.assertEqual(len(calls), 2)                                       # view set1 (root, l2) and view set2 (l2_set2)
        for c in calls:
            self.assertEqual((c['mode'], c['progress'], c['skip'], c['argv'][1], c['links']), ('both', '1', None, '4', True))
        self.assertEqual(calls[0]['files'], ['l2_t14_B1_L6_m0_c10_31.jsonl', 'root_t15_A0_L7_m0_c11_49_50.jsonl'])
        self.assertEqual(calls[1]['files'], ['l2_t14_B1_L6_m0_c10_31.jsonl'])
        view = os.path.join(self.out, 'sweep', 'check_view', 'set1', 'root_t15_A0_L7_m0_c11_49_50.jsonl')
        self.assertTrue(os.path.islink(view))                                  # a link, not a copy
        self.assertEqual(os.path.realpath(view), os.path.realpath(os.path.join(self.cdir(1), 'root', 'root_t15_A0_L7_m0_c11_49_50.jsonl')))
        total = get(os.path.join(self.out, 'sweep', 'recheck.json'))
        self.assertEqual((total['engine'], total['mode'], total['certificates'], total['failed'], total['disagreements']), ('rust', 'both', 7, 0, 0))
        self.assertEqual(total['certcheck']['sha256'], fin.sha256(self.cc))
        self.assertEqual(sorted(total['views']), ['set1', 'set2'])
        self.assertIn('none is checked', total['note'])
        self.assertIn('0 uncovered is what a pass looks like', total['claims_note'])
        per = [get(os.path.join(self.cdir(n), f, 'recheck.json')) for n, f in ((1, 'root'), (2, 'l2'), (2, 'l2_set2'))]
        self.assertEqual([(v['certificates'], v['counts_of_its_own'], v['view'], v['engine']) for v in per],
                         [(3, True, 'set1', 'rust'), (2, True, 'set1', 'rust'), (2, True, 'set2', 'rust')])
        pins = get(os.path.join(self.out, 'pins.json'))
        self.assertEqual((pins['check_engine'], pins['certcheck']['sha256'], pins['certcheck']['mode']), ('rust', fin.sha256(self.cc), 'both'))
        self.assertEqual(sweep.run_report(self.out)['checkers']['certcheck']['sha256'], fin.sha256(self.cc))

    def test_a_failed_certificate_fails(self):
        self.standard()
        rc, text = self.check(STUB_CC_FAIL='1')
        self.assertEqual(rc, 1, text)
        self.assertIn('1 certificates failed', text)

    def test_a_disagreement_of_fast_and_exact_fails_although_certcheck_passes(self):
        self.standard()
        rc, text = self.check(STUB_CC_DISAGREE='1')
        self.assertEqual(rc, 1, text)
        self.assertIn('disagreements between the fast path and the exact function', text)
        self.assertEqual(get(os.path.join(self.out, 'sweep', 'recheck.json'))['disagreements'], 2)     # once per view

    def test_a_missing_summary_line_fails(self):
        self.standard()
        rc, text = self.check(STUB_CC_NOSUMMARY='1')
        self.assertEqual(rc, 1, text)
        self.assertIn('0 summary lines', text)

    def test_fewer_certificates_than_the_result_files_imply_fails(self):
        self.files([root_cell()], {(1, 'root'): {'root_t15_A0_L7_m0_c11_49_50': (3, {'leaves': 3})}})
        rc, text = self.check(STUB_CC_DROP='1')
        self.assertEqual(rc, 1, text)
        self.assertIn('2 certificates checked, but the result files imply at least 3', text)
        self.assertEqual(get(os.path.join(self.cdir(1), 'root', 'recheck.json'))['certificates'], 2)

    def test_a_non_zero_exit_fails(self):
        self.standard()
        rc, text = self.check(STUB_CC_EXIT='2')
        self.assertEqual(rc, 1, text)
        self.assertIn('exit 2', text)

    def test_a_group_certcheck_does_not_list_fails(self):
        self.standard()
        rc, text = self.check(STUB_CC_HIDE='1')
        self.assertEqual(rc, 1, text)
        self.assertIn('the view holds', text)

    def test_two_folders_with_one_file_name_in_a_view_fail_closed_before_certcheck_runs(self):
        self.standard()
        put(os.path.join(self.cdir(2), 'l2', 'root_t15_A0_L7_m0_c11_49_50.jsonl'), '{"leaf": 1}\n')
        rc, text = self.check()
        self.assertEqual(rc, 1, text)
        self.assertIn('two folders give the file name root_t15_A0_L7_m0_c11_49_50.jsonl to one flat view', text)
        self.assertEqual(self.calls(), [])

    def test_a_binary_replaced_after_prepare_or_none_pinned_fails(self):
        self.standard()
        with open(self.cc, 'a') as f:
            f.write('# changed\n')
        rc, text = self.check()
        self.assertEqual(rc, 1, text)
        self.assertIn('replaced since prepare', text)
        self.out = os.path.join(self.tmp.name, 'run2', 'out')
        self.write_shard([root_cell()])
        self.assertEqual(self.prepare('python', '--check-engine', 'rust')[0], 0)          # no --check: fine until the check
        put(os.path.join(self.cdir(1), 'root', 'root_t15_A0_L7_m0_c11_49_50.jsonl'), '{"leaf": 1}\n')
        rc, text = self.check()
        self.assertEqual(rc, 1, text)
        self.assertIn('needs the certcheck-fast binary', text)

    def test_chunks_of_one_cell_share_a_group_so_only_the_total_is_counted_and_it_is_checked(self):
        """Two cells on disjoint A_1 ranges of one mask (chunks of one whole-window cell): their files go to one group."""
        self.files([root_cell(A1={'lo': 49, 'hi': 50}), root_cell(A1={'lo': 51, 'hi': 52})],
                   {(1, 'root'): {'root_t15_A0_L7_m0_c11_49_50': (3, {'leaves': 3})},
                    (2, 'root'): {'root_t15_A0_L7_m0_c11_51_52': (2, {'leaves': 2})}})
        rc, text = self.check()
        self.assertEqual(rc, 0, text)
        per = [get(os.path.join(self.cdir(n), 'root', 'recheck.json')) for n in (1, 2)]
        self.assertEqual([(v['certificates'], v['counts_of_its_own']) for v in per], [(None, False), (None, False)])
        self.assertEqual(get(os.path.join(self.out, 'sweep', 'recheck.json'))['certificates'], 5)
        rc, text = self.check(STUB_CC_DROP='1')
        self.assertEqual(rc, 1, text)
        self.assertIn('4 certificates checked in all, but the result files imply at least 5', text)

    def test_a_cell_that_is_not_finished_fails_the_check(self):
        self.standard()
        os.remove(os.path.join(self.cdir(2), 'cell.json'))
        rc, text = self.check()
        self.assertEqual(rc, 1, text)
        self.assertIn('cells not finished', text)


SPLIT = '{"type":"split","by":["cut","x"]}\n'      # a split record: not a certificate


@unittest.skipUnless(POSIX, 'the stand-in certcheck is a script')
class CheckCounts(CheckRustFixture):
    """The per-file count (review of PR #247): every result file must have exactly the certificates it promises, file by
    file, before certcheck runs; a group's or a folder's total can no longer hide a missing file."""

    def refused(self, *words):
        rc, text = self.check()
        self.assertEqual(rc, 1, text)
        for w in words:
            self.assertIn(w, text)
        self.assertEqual(self.calls(), [], 'certcheck ran although the files do not match')
        total = get(os.path.join(self.out, 'sweep', 'recheck.json'))
        self.assertFalse(total['ran'])
        self.assertTrue(total['failed_folders'])
        return text

    def test_a_won_retry_cannot_hide_missing_root_certificates(self):
        """Review (a): the root file holds 1 of its 3 leaves, a won retry of the same mask holds 10: 11 >= 4 passed before."""
        self.files([root_cell()], {(1, 'root'): {
            'root_t15_A0_L7_m0_c11_49_50': (1, {'leaves': 3}),
            'fb_t15_A0_L7_m0_c11_50_w': (10, {'won': ['c8']})}})
        self.refused('root_t15_A0_L7_m0_c11_49_50.res.json says 3 leaves, but its certificate file '
                     'root_t15_A0_L7_m0_c11_49_50.jsonl holds 1 certificate lines')

    def test_level2_certificates_cannot_cover_a_root_shortfall_in_a_shared_group(self):
        """Review (b): a root cell and a level-2 cell of one t, case, L and mask share a certcheck group."""
        self.files([root_cell(A1=[49]), dict(root_cell(A1=[49]), level='level2')],
                   {(1, 'root'): {'root_t15_A0_L7_m0_c11_49_49': (1, {'leaves': 3})},
                    (2, 'l2'): {'l2_t15_A0_L7_m0_c11_49': (10, {'excluded': [1, 2, 3], 'records': 10})}})
        text = self.refused('root_t15_A0_L7_m0_c11_49_49.res.json says 3 leaves')
        self.assertNotIn('l2_t15', text)                                    # the level-2 file itself is fine

    def test_a_folder_with_result_files_and_no_certificate_file_fails(self):
        """Review (c): a folder without any .jsonl was not a certificate folder, so its promises were never counted."""
        self.files([root_cell(A1={'lo': 49, 'hi': 50}), root_cell(A1={'lo': 51, 'hi': 52}, mask=1)],
                   {(1, 'root'): {'root_t15_A0_L7_m0_c11_49_50': (3, {'leaves': 3})},
                    (2, 'root'): {'root_t15_A0_L7_m1_c11_51_52': (5, {'leaves': 5})}})
        os.remove(os.path.join(self.cdir(2), 'root', 'root_t15_A0_L7_m1_c11_51_52.jsonl'))
        self.refused('root_t15_A0_L7_m1_c11_51_52.res.json says 5 leaves, but it has no certificate file')

    def test_a_result_file_that_cannot_be_read_fails(self):
        """Review (d): a torn result file was skipped, which lowered the expectation."""
        self.files([root_cell()], {(1, 'root'): {'root_t15_A0_L7_m0_c11_49_50': (1, {'leaves': 1}),
                                                 'root_t15_A0_L7_m0_c10_49_50': (0, {'leaves': 4})}})
        put(os.path.join(self.cdir(1), 'root', 'root_t15_A0_L7_m0_c10_49_50.res.json'), '{"leaves": 4')
        self.refused('root_t15_A0_L7_m0_c10_49_50.res.json cannot be read')

    def test_more_certificate_lines_than_leaves_fail_too(self):
        self.files([root_cell()], {(1, 'root'): {'root_t15_A0_L7_m0_c11_49_50': (4, {'leaves': 3})}})
        self.refused('says 3 leaves, but its certificate file root_t15_A0_L7_m0_c11_49_50.jsonl holds 4 certificate lines')

    def test_a_certificate_file_without_its_result_file_fails(self):
        self.files([root_cell()], {(1, 'root'): {'root_t15_A0_L7_m0_c11_49_50': (3, {'leaves': 3})}})
        put(os.path.join(self.cdir(1), 'root', 'root_t15_A0_L7_m0_c10_49_50.jsonl'), '{"leaf": 1}\n')
        self.refused('root_t15_A0_L7_m0_c10_49_50.jsonl: a certificate file with no result file')

    def test_a_result_file_without_its_count_fails(self):
        self.files([root_cell()], {(1, 'root'): {'root_t15_A0_L7_m0_c11_49_50': (3, {'excluded': [49, 50]})}})
        self.refused('has no "leaves" count')

    def test_retries_need_their_certificate_file_exactly_when_they_won(self):
        self.files([root_cell()], {(1, 'root'): {'root_t15_A0_L7_m0_c11_49_50': (1, {'leaves': 1}),
                                                 'fb_t15_A0_L7_m0_c11_50_w': (1, {'won': ['c8']})}})
        os.remove(os.path.join(self.cdir(1), 'root', 'fb_t15_A0_L7_m0_c11_50_w.jsonl'))
        self.refused("fb_t15_A0_L7_m0_c11_50_w.res.json won with ['c8'], but it has no certificate file")
        put(os.path.join(self.cdir(1), 'root', 'fb_t15_A0_L7_m0_c11_50_w.jsonl'), '{"leaf": 1}\n')
        put(os.path.join(self.cdir(1), 'root', 'fb_t15_A0_L7_m0_c11_50_w.res.json'), {'won': None, 'log': []})
        self.refused('did not win, but has the certificate file fb_t15_A0_L7_m0_c11_50_w.jsonl')

    def test_a_level2_file_must_hold_exactly_its_records_and_a_certificate_if_it_excluded(self):
        self.files([l2_cell()], {(1, 'l2'): {'l2_t14_B1_L6_m0_c10_31': (2, {'excluded': [1], 'records': 3})}})
        self.refused('l2_t14_B1_L6_m0_c10_31.res.json says 3 records, but its certificate file l2_t14_B1_L6_m0_c10_31.jsonl '
                     'holds 2 (2 certificates, 0 splits)')
        put(os.path.join(self.cdir(1), 'l2', 'l2_t14_B1_L6_m0_c10_31.jsonl'), SPLIT * 3)
        self.refused('excluded 1 values of A_2, but its certificate file l2_t14_B1_L6_m0_c10_31.jsonl holds 0 certificate lines')

    def test_splits_are_counted_apart_and_a_job_without_leaves_needs_no_file(self):
        """A root file holds its leaves and any splits; an rs_ job whose binary died has leaves 0 and no file (rsbin.drop_partial),
        and 882 of the 7,896 root result files of stage 1b had leaves 0. All of this passes, and the counts are exact."""
        self.files([root_cell(), l2_cell()], {(1, 'root'): {'root_t15_A0_L7_m0_c11_49_50': (3, {'leaves': 3}),
                                                           'root_t15_A0_L7_m0_c10_49_50': (0, {'leaves': 0})},
                                              (2, 'l2'): {'l2_t14_B1_L6_m0_c10_31': (2, {'excluded': [1], 'records': 3})}})
        with open(os.path.join(self.cdir(1), 'root', 'root_t15_A0_L7_m0_c11_49_50.jsonl'), 'a') as f:
            f.write(SPLIT * 2)
        with open(os.path.join(self.cdir(2), 'l2', 'l2_t14_B1_L6_m0_c10_31.jsonl'), 'a') as f:
            f.write(SPLIT)
        os.remove(os.path.join(self.cdir(1), 'root', 'root_t15_A0_L7_m0_c10_49_50.jsonl'))
        rc, text = self.check()
        self.assertEqual(rc, 0, text)
        total = get(os.path.join(self.out, 'sweep', 'recheck.json'))
        self.assertEqual((total['certificates'], total['per_file_count']['certificates_in_files']), (5, 5))
        self.assertEqual(get(os.path.join(self.cdir(1), 'root', 'recheck.json'))['certificates_in_files'], 3)

    def test_certcheck_counting_more_certificates_than_the_files_hold_fails(self):
        self.files([root_cell()], {(1, 'root'): {'root_t15_A0_L7_m0_c11_49_50': (3, {'leaves': 3})}})
        rc, text = self.check(STUB_CC_EXTRA='1')
        self.assertEqual(rc, 1, text)
        self.assertIn('group cell 15 A0 7 0: certcheck counted 4 certificates, the files hold 3 certificate lines', text)


class CheckCountsPython(Fixture):
    """The per-file count with --check-engine python: the same rules, before recheck.py runs (review (a), (c), (d))."""
    STUB = textwrap.dedent('''\
        import glob, os, sys
        d = sys.argv[1]
        open(os.path.join(os.path.dirname(os.path.dirname(d)), 'recheck_ran'), 'a').write(d + '\\n')
        n = sum(1 for f in glob.glob(os.path.join(d, '*.jsonl')) for l in open(f) if l.strip() and '"split"' not in l)
        print("certify2.py sha256 %s")
        print("groups 1; certificates: %%d checked, 0 failed; root claims: 0 checked, 0 uncovered; leaf claims: 0 checked, "
              "0 uncovered" %% n)
        ''')

    def files(self, cells, data):
        self.write_shard(cells)
        rc, text = self.prepare('python', '--check-engine', 'python')
        self.assertEqual(rc, 0, text)
        put(os.path.join(sweep.lib(self.out), 'recheck.py'), self.STUB % fin.sha256(os.path.join(CUTS, 'certify2.py')))
        for (n, folder), files in data.items():
            for name, (lines, res) in files.items():
                put(os.path.join(self.cdir(n), folder, name + '.jsonl'), '{"leaf": 1}\n' * lines)
                put(os.path.join(self.cdir(n), folder, name + '.res.json'), res)
        for n in {n for n, _f in data}:
            put(os.path.join(self.cdir(n), 'cell.json'), {'status': 'the drivers finished this cell'})

    def ran(self):
        path = os.path.join(self.out, 'sweep', 'cells', 'recheck_ran')
        return open(path).read().split() if os.path.exists(path) else []

    def refused(self, *words):
        rc, text = run_main('check', self.out)
        self.assertEqual(rc, 1, text)
        for w in words:
            self.assertIn(w, text)
        self.assertEqual(self.ran(), [], 'recheck.py ran although the files do not match')
        self.assertFalse(get(os.path.join(self.out, 'sweep', 'recheck.json'))['ran'])

    def test_a_won_retry_cannot_hide_missing_root_certificates(self):
        self.files([root_cell()], {(1, 'root'): {'root_t15_A0_L7_m0_c11_49_50': (1, {'leaves': 3}),
                                                 'fb_t15_A0_L7_m0_c11_50_w': (10, {'won': ['c8']})}})
        self.refused('says 3 leaves, but its certificate file root_t15_A0_L7_m0_c11_49_50.jsonl holds 1 certificate lines')

    def test_a_folder_with_result_files_and_no_certificate_file_fails(self):
        self.files([root_cell(A1={'lo': 49, 'hi': 50}), root_cell(A1={'lo': 51, 'hi': 52}, mask=1)],
                   {(1, 'root'): {'root_t15_A0_L7_m0_c11_49_50': (3, {'leaves': 3})},
                    (2, 'root'): {'root_t15_A0_L7_m1_c11_51_52': (5, {'leaves': 5})}})
        os.remove(os.path.join(self.cdir(2), 'root', 'root_t15_A0_L7_m1_c11_51_52.jsonl'))
        self.refused('root_t15_A0_L7_m1_c11_51_52.res.json says 5 leaves, but it has no certificate file')

    def test_a_result_file_that_cannot_be_read_fails(self):
        self.files([root_cell()], {(1, 'root'): {'root_t15_A0_L7_m0_c11_49_50': (1, {'leaves': 1}),
                                                 'root_t15_A0_L7_m0_c10_49_50': (0, {'leaves': 4})}})
        put(os.path.join(self.cdir(1), 'root', 'root_t15_A0_L7_m0_c10_49_50.res.json'), '{"leaves": 4')
        self.refused('root_t15_A0_L7_m0_c10_49_50.res.json cannot be read')

    def test_files_that_match_pass_with_their_exact_count(self):
        self.files([root_cell(), l2_cell()], {(1, 'root'): {'root_t15_A0_L7_m0_c11_49_50': (3, {'leaves': 3}),
                                                           'fb_t15_A0_L7_m0_c11_50_w': (2, {'won': ['c8']})},
                                              (2, 'l2'): {'l2_t14_B1_L6_m0_c10_31': (2, {'excluded': [1], 'records': 2})}})
        rc, text = run_main('check', self.out)
        self.assertEqual(rc, 0, text)
        self.assertEqual(len(self.ran()), 2)
        total = get(os.path.join(self.out, 'sweep', 'recheck.json'))
        self.assertEqual((total['certificates'], total['per_file_count']['certificates_in_files']), (7, 7))


@unittest.skipUnless(POSIX, 'the stand-in certcheck is a script')
class CheckerPin(CheckRustFixture):
    """The exact re-check is pinned like the search binary: another checker at a restart only with --allow-repin."""

    def other_checker(self, folder='cc2'):
        other = os.path.join(self.tmp.name, folder, 'certcheck-fast')
        put(other, CERTCHECK_STUB + '# another build\n')
        os.chmod(other, 0o755)
        return other

    def pinned(self):
        cfg = get(os.path.join(self.out, 'sweep', 'sweep.json'))
        return cfg['check_engine'], cfg['check'], cfg['check_sha256']

    def test_the_same_checker_at_a_restart_is_allowed(self):
        self.standard()
        before = self.pinned()
        rc, text = self.prepare('python', '--check-engine', 'rust', '--check', self.cc)
        self.assertEqual(rc, 0, text)
        self.assertNotIn('RE-PINNED', text)
        self.assertEqual(self.pinned(), before)
        self.assertEqual(len(get(os.path.join(self.out, 'pins.json'))['check_history']), 1)

    def test_another_checker_is_refused_without_allow_repin_and_nothing_changes(self):
        self.standard()
        before, pins = self.pinned(), get(os.path.join(self.out, 'pins.json'))
        rc, text = self.prepare('python', '--check-engine', 'rust', '--check', self.other_checker())
        self.assertEqual(rc, 1, text)
        self.assertIn('the exact re-check is not the one this run started with', text)
        self.assertIn('--allow-repin', text)
        self.assertEqual(self.pinned(), before)
        self.assertEqual(get(os.path.join(self.out, 'pins.json')), pins)

    def test_another_checker_with_allow_repin_is_re_pinned_loudly_and_named_by_the_check(self):
        self.standard()
        first = fin.sha256(self.cc)
        other = self.other_checker()
        rc, text = self.prepare('python', '--check-engine', 'rust', '--check', other, '--allow-repin')
        self.assertEqual(rc, 0, text)
        self.assertIn('RE-PINNED (--allow-repin): the exact re-check changed', text)
        self.assertEqual(self.pinned(), ('rust', other, fin.sha256(other)))
        pins = get(os.path.join(self.out, 'pins.json'))
        self.assertEqual([h['sha256'] for h in pins['check_history']], [first, fin.sha256(other)])
        self.assertEqual(pins['certcheck']['sha256'], fin.sha256(other))
        rc, text = self.check()
        self.assertEqual(rc, 0, text)
        self.assertEqual(get(os.path.join(self.out, 'sweep', 'recheck.json'))['certcheck']['sha256'], fin.sha256(other))
        checkers = sweep.run_report(self.out)['checkers']
        self.assertEqual((checkers['last_check_ran']['certcheck_sha256'], checkers['certcheck']['sha256']), (fin.sha256(other),) * 2)

    def test_another_check_engine_is_refused_without_allow_repin(self):
        self.standard()
        before = self.pinned()
        rc, text = self.prepare('python', '--check-engine', 'python')
        self.assertEqual(rc, 1, text)
        self.assertIn('--allow-repin', text)
        self.assertEqual(self.pinned(), before)
        rc, text = self.prepare('python', '--check-engine', 'python', '--allow-repin')
        self.assertEqual(rc, 0, text)
        self.assertIn('RE-PINNED', text)
        self.assertEqual(self.pinned()[0], 'python')

    def test_the_same_checker_at_another_path_is_refused_without_allow_repin(self):
        self.standard()
        moved = os.path.join(self.tmp.name, 'moved', 'certcheck-fast')
        put(moved, CERTCHECK_STUB)
        os.chmod(moved, 0o755)
        self.assertEqual(fin.sha256(moved), fin.sha256(self.cc))
        rc, text = self.prepare('python', '--check-engine', 'rust', '--check', moved)
        self.assertEqual(rc, 1, text)
        self.assertIn('--allow-repin', text)

    def test_a_first_checker_after_a_start_without_one_is_pinned_without_the_flag(self):
        """A sweep started without --recheck (rust check engine, no --check) could not have checked anything."""
        self.write_shard([root_cell()])
        self.assertEqual(self.prepare('python', '--check-engine', 'rust')[0], 0)
        rc, text = self.prepare('python', '--check-engine', 'rust', '--check', self.cc)
        self.assertEqual(rc, 0, text)
        self.assertIn('CHECKER PINNED', text)
        self.assertEqual(self.pinned(), ('rust', self.cc, fin.sha256(self.cc)))
        rc, text = self.prepare('python', '--check-engine', 'rust', '--check', self.other_checker())
        self.assertEqual(rc, 1, text)                                       # from then on it is pinned


# ---------------------------------------------------------------- the whole suite

@unittest.skipUnless(POSIX, 'the stand-in binary is a script')
class WholeSuite(Fixture):
    def setUp(self):
        super().setUp()
        self.write_shard([root_cell(), l2_cell()])
        self.feed = os.path.dirname(self.out)
        put(os.path.join(self.feed, 'program.json'), {'sha': 'a' * 40})          # what the program runner leaves

    def args(self, *more):
        return [self.out, '--suites', 'sweep', '--engine', 'rust', '--search', self.binary, '--rs-dir', self.rs,
                '--shard', self.shard, '--workers', '2'] + list(more)

    def run_suite(self, *more):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = suite.main(self.args(*more))
        return rc, buf.getvalue()

    def rows(self):
        with open(os.path.join(self.out, 'rows.jsonl')) as f:
            return [json.loads(l)['name'] for l in f]

    def test_a_run_writes_rows_pins_and_the_dashboard_and_a_restart_skips_what_is_done(self):
        rc, text = self.run_suite()
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.rows(), ['selftest', 'sweep-prepare', 'sweep-001-t15-A0-L7-root-m0', 'sweep-002-t14-B1-L6-l2-m0'])
        summary = get(os.path.join(self.out, 'summary.json'))
        self.assertEqual((summary['verdict'], summary['incomplete'], summary['commit']), ('PASSED', [], 'a' * 40))
        self.assertEqual(get(os.path.join(self.out, 'pins.json'))['commit'], 'a' * 40)
        run = get(os.path.join(self.feed, 'run.json'))
        self.assertEqual((run['work'], run['cells']), ('program', [['A', 15, 0, 7], ['B', 14, 1, 6]]))
        st = get(os.path.join(self.feed, 'stages.json'))
        self.assertEqual((st['result'], st['done'], st['total'], st['cells_done']), ('passed', 4, 4, 2))
        self.assertEqual((summary['recheck'], st['recheck']), ('not asked (no exact re-check ran)',) * 2)
        self.assertEqual((summary['undecided'], st['undecided']), ([], []))
        with open(os.path.join(self.feed, 'results.jsonl')) as f:
            self.assertEqual(len(f.readlines()), 2)
        rc, text = self.run_suite()                                             # PISOT_RESUME: everything has a row
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.rows()[4:], ['sweep-prepare'])                    # only prepare runs again (it re-checks the run)
        self.assertIn('4 already have a row', text)

    def test_with_recheck_the_check_runs_last_over_every_folder(self):
        self.assertEqual(self.run_suite()[0], 0)
        # a stand-in checker (the real certify2.py would refuse the stand-in certificates), then the same run with --recheck:
        # only the new step runs
        sha = fin.sha256(os.path.join(CUTS, 'certify2.py'))
        put(os.path.join(sweep.lib(self.out), 'recheck.py'),
            'import sys\nprint("certify2.py sha256 %s")\nprint("groups 1; certificates: 10 checked, 0 failed; root claims: 0 checked, '
            '0 uncovered; leaf claims: 0 checked, 0 uncovered")\n' % sha)
        rc, text = self.run_suite('--recheck', '--check-engine', 'python')
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.rows()[-1], 'sweep-check')
        self.assertEqual(get(os.path.join(self.out, 'summary.json'))['verdict'], 'PASSED')
        total = get(os.path.join(self.out, 'sweep', 'recheck.json'))
        self.assertEqual((total['folders'], total['certificates']), (2, 20))           # the root folder and the level-2 folder

    def test_the_rust_check_engine_is_the_default_and_its_pin_is_in_the_summary(self):
        cc = os.path.join(self.tmp.name, 'cc', 'certcheck-fast')
        put(cc, CERTCHECK_STUB)
        os.chmod(cc, 0o755)
        with mock.patch.dict(os.environ, {k: '' for k in CC_KNOBS}):
            rc, text = self.run_suite('--recheck', '--check', cc)
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.rows()[-1], 'sweep-check')
        self.assertIn('fast path and exact function agree', text)
        summary = get(os.path.join(self.out, 'summary.json'))
        self.assertEqual((summary['verdict'], summary['recheck']), ('PASSED', 'passed'))
        self.assertEqual(summary['checkers']['certcheck']['sha256'], fin.sha256(cc))
        self.assertEqual(summary['checkers']['certify2_sha256'], fin.sha256(os.path.join(CUTS, 'certify2.py')))
        self.assertEqual(get(os.path.join(self.feed, 'stages.json'))['checkers']['check_engine'], 'rust')
        self.assertEqual(get(os.path.join(self.out, 'sweep', 'recheck.json'))['engine'], 'rust')

    def test_a_budget_that_runs_out_leaves_the_cells_without_a_row_and_lists_them_as_incomplete(self):
        with mock.patch.dict(os.environ, {'STUB_SLEEP': '60'}):
            rc, text = self.run_suite('--limit-min', '0.03')
        self.assertEqual(rc, suite.EXIT_SWEEP_INCOMPLETE, text)
        self.assertEqual(self.rows(), ['selftest', 'sweep-prepare'])
        summary = get(os.path.join(self.out, 'summary.json'))
        self.assertEqual(summary['incomplete'], ['sweep-001-t15-A0-L7-root-m0', 'sweep-002-t14-B1-L6-l2-m0'])
        self.assertEqual(summary['verdict'], 'INCOMPLETE')
        self.assertEqual(get(os.path.join(self.feed, 'stages.json'))['result'], 'INCOMPLETE')
        self.assertIn('INCOMPLETE: 4 steps, 0 failed; SEARCH INCOMPLETE', text)
        self.assertGreater(get(os.path.join(self.out, 'budget_spent.json'))['sec'], 0)
        self.assertFalse(os.path.exists(os.path.join(self.feed, 'results.jsonl')))

    def test_a_stopped_suite_exits_75_and_a_restart_skips_the_finished_cell(self):
        self.write_shard([root_cell(), root_cell(A1=[55])])
        env = dict(os.environ, STUB_SLEEP='120', STUB_SLEEP_LO='55')          # only the second cell's driver hangs
        log = os.path.join(self.tmp.name, 'suite.log')
        second = os.path.join(self.out, 'sweep', 'cells', '002-t15-A0-L7-root-m0', 'root', 'drive2_pid')
        with open(log, 'w') as lf:
            p = subprocess.Popen([sys.executable, os.path.join(CS, 'suite.py')] + self.args(), env=env, stdout=lf, stderr=subprocess.STDOUT)
        try:
            end = time.time() + 60
            while time.time() < end and not (os.path.exists(second) and os.path.getsize(second)):
                time.sleep(0.1)
            self.assertTrue(os.path.exists(second), 'the second cell did not start')
            with open(second) as f:
                driver = int(f.read())
            p.send_signal(signal.SIGTERM)                                         # what job.py stop sends
            self.assertEqual(p.wait(timeout=120), suite.EXIT_STOPPED)
            end = time.time() + 10
            while time.time() < end and alive(driver):
                time.sleep(0.1)
            self.assertFalse(alive(driver), 'the driver is still running')
        finally:
            if p.poll() is None:
                p.kill()
        self.assertEqual(self.rows(), ['selftest', 'sweep-prepare', 'sweep-001-t15-A0-L7-root-m0'])
        self.assertEqual(get(os.path.join(self.feed, 'stages.json'))['result'], 'stopped')
        rc, text = self.run_suite()                                               # started again: the finished cell is skipped
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.rows(), ['selftest', 'sweep-prepare', 'sweep-001-t15-A0-L7-root-m0', 'sweep-prepare',
                                       'sweep-002-t15-A0-L7-root-m0'])
        self.assertIn('3 already have a row', text)
        self.assertFalse([f for f in os.listdir(os.path.dirname(second)) if f.endswith('.jsonl') and 'cut' in open(
            os.path.join(os.path.dirname(second), f)).read()])

    def stub_recheck(self, n):
        sha = fin.sha256(os.path.join(CUTS, 'certify2.py'))
        put(os.path.join(sweep.lib(self.out), 'recheck.py'),
            'import sys\nprint("certify2.py sha256 %s")\nprint("groups 1; certificates: %d checked, 0 failed; root claims: 0 checked, '
            '0 uncovered; leaf claims: 0 checked, 0 uncovered")\n' % (sha, n))

    def first_cell_only(self, prep=(), more=()):
        """The suite with cell 1 finished and cell 2 not, whatever the speed of the machine: cell 1 is run first on its own,
        then the suite starts with a budget of 0, so its cell-1 step finds the cell finished (that check comes before the
        budget) and its cell-2 step is skipped at once as PARTIAL. (A budget of a few seconds that cell 1 had to finish in
        failed on a busy machine.)"""
        self.assertEqual(run_main('prepare', self.out, '--shard', self.shard, '--engine', 'rust', '--search', self.binary,
                                  '--rs-dir', self.rs, *prep)[0], 0)
        self.assertEqual(run_main('cell', self.out, '--cell', '1')[0], 0)
        return self.run_suite('--limit-min', '0', *more)

    def test_the_check_waits_for_every_cell_and_a_restart_checks_them_all(self):
        self.write_shard([root_cell(), root_cell(A1=[55])])
        rc, text = self.first_cell_only(('--check-engine', 'python'), ('--recheck', '--check-engine', 'python'))
        self.assertEqual(rc, suite.EXIT_SWEEP_INCOMPLETE, text)
        self.assertEqual(self.rows(), ['selftest', 'sweep-prepare', 'sweep-001-t15-A0-L7-root-m0'])     # no check row
        self.assertIn('not run sweep-check: 1 of the steps it covers have no row yet', text)
        summary = get(os.path.join(self.out, 'summary.json'))
        self.assertEqual((summary['verdict'], summary['recheck']), ('INCOMPLETE', 'not run (cells left)'))
        self.stub_recheck(10)
        rc, text = self.run_suite('--recheck', '--check-engine', 'python')       # started again with time: the check covers both
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.rows()[-2:], ['sweep-002-t15-A0-L7-root-m0', 'sweep-check'])
        total = get(os.path.join(self.out, 'sweep', 'recheck.json'))
        self.assertEqual(total['cells_covered'], ['001-t15-A0-L7-root-m0', '002-t15-A0-L7-root-m0'])
        self.assertEqual(get(os.path.join(self.out, 'summary.json'))['recheck'], 'passed')

    def test_a_shard_file_edited_between_starts_fails_the_run(self):
        self.assertEqual(self.run_suite()[0], 0)
        self.write_shard([root_cell(), l2_cell(A1=[31, 32])])
        rc, text = self.run_suite()
        self.assertEqual(rc, suite.EXIT_SWEEP_FAILED, text)
        self.assertIn('FAIL sweep-prepare', text)
        self.assertIn('no later step runs', text)
        self.assertEqual(get(os.path.join(self.out, 'summary.json'))['verdict'], 'FAILED')
        self.assertEqual(get(os.path.join(self.feed, 'stages.json'))['result'], 'FAILED')

    def test_a_cell_with_crashed_jobs_fails_the_run_and_every_later_start(self):
        with mock.patch.dict(os.environ, {'STUB_CRASH': "RuntimeError('boom')"}):
            rc, text = self.run_suite()
        self.assertEqual(rc, suite.EXIT_SWEEP_FAILED, text)
        self.assertEqual(get(os.path.join(self.out, 'summary.json'))['failed'], ['sweep-001-t15-A0-L7-root-m0'])
        rc, text = self.run_suite()
        self.assertEqual(rc, suite.EXIT_SWEEP_FAILED, text)

    def test_undecided_jobs_are_recorded_in_the_summary_and_the_dashboard(self):
        with mock.patch.dict(os.environ, {'STUB_CRASH': 'node budget exhausted'}):
            rc, text = self.run_suite()
        self.assertEqual(rc, 0, text)
        self.assertEqual(get(os.path.join(self.out, 'summary.json'))['undecided'], ['sweep-001-t15-A0-L7-root-m0'])
        self.assertEqual(get(os.path.join(self.feed, 'stages.json'))['undecided'], ['sweep-001-t15-A0-L7-root-m0'])
        self.assertIn('cells with undecided jobs: 1', text)

    def test_a_cell_over_its_own_cap_is_stopped_cleaned_and_fails(self):
        with mock.patch.dict(os.environ, {'STUB_SLEEP': '120'}):
            rc, text = self.run_suite('--cell-min', '0.05')
        self.assertEqual(rc, suite.EXIT_SWEEP_FAILED, text)
        self.assertIn('stopped after 0.05 minutes', text)
        with open(os.path.join(self.out, 'rows.jsonl')) as f:
            note = [json.loads(l) for l in f if json.loads(l)['name'] == 'sweep-001-t15-A0-L7-root-m0'][0]['note']
        self.assertIn('went over --cell-min', note)                                  # the row says what to do (F)
        self.assertIn('new output folder with a larger --cell-min', note)
        rd = os.path.join(self.out, 'sweep', 'cells', '001-t15-A0-L7-root-m0', 'root')
        self.assertFalse([f for f in os.listdir(rd) if f.endswith('.jsonl')])           # the cut-off file was removed
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(rd), 'cell.json')))

    def test_another_binary_after_a_takeover_is_refused_unless_allowed_and_then_reported(self):
        self.write_shard([root_cell(), root_cell(A1=[55])])
        self.assertEqual(self.first_cell_only()[0], suite.EXIT_SWEEP_INCOMPLETE)
        first = fin.sha256(self.binary)
        second = self.rebuild('the build of the node that took the job over')
        rc, text = self.run_suite()                                               # no flag: prepare fails, nothing else runs
        self.assertEqual(rc, suite.EXIT_SWEEP_FAILED, text)
        self.assertIn('FAIL sweep-prepare', text)
        self.assertFalse(os.path.exists(os.path.join(self.out, 'sweep', 'cells', '002-t15-A0-L7-root-m0', 'cell.json')))
        rc, text = self.run_suite('--allow-repin')                               # prepare runs at every start: its new row counts
        self.assertEqual(rc, 0, text)
        pins = get(os.path.join(self.out, 'pins.json'))
        self.assertEqual([h['sha256'] for h in pins['binary_history']], [first, second])
        marks = [get(os.path.join(self.out, 'sweep', 'cells', c, 'cell.json'))
                 for c in ('001-t15-A0-L7-root-m0', '002-t15-A0-L7-root-m0')]
        self.assertEqual([m['search_sha256'] for m in marks], [first, second])     # each cell names the binary that made it
        summary = get(os.path.join(self.out, 'summary.json'))
        self.assertEqual(summary['binary_history'], [first, second])
        self.assertEqual(get(os.path.join(self.feed, 'stages.json'))['binary_history'], [first, second])

    def test_a_restart_under_another_commit_fails_instead_of_passing(self):
        """Review finding B: the run finished under commit aaaa; started again under bbbb it must not pass."""
        self.assertEqual(self.run_suite()[0], 0)
        put(os.path.join(self.feed, 'program.json'), {'sha': 'b' * 40})
        rc, text = self.run_suite()
        self.assertEqual(rc, suite.EXIT_SWEEP_FAILED, text)
        self.assertIn('FAIL sweep-prepare', text)
        self.assertEqual(get(os.path.join(self.out, 'summary.json'))['verdict'], 'FAILED')
        self.assertEqual(get(os.path.join(self.out, 'pins.json'))['commit'], 'a' * 40)


if __name__ == '__main__':
    unittest.main()
