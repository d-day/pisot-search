"""certcheck_item.py: stage a certificate folder, cut it into items, check one group with the Rust checker, add the items up.

The Rust checker (rust/certcheck-fast) is replaced by a stub script that prints what the real one prints (the CERTCHECK_GROUPS
and CERTCHECK_GROUP lines, the summary line, RESULT).  Nothing here builds or runs the real checker, calls a cloud service or
touches the search grid.  One test (RealChecker) runs a real binary if PISOT_TEST_REAL_CERTCHECK names one.
Run: python3 -m unittest analysis.test_certcheck_item
"""
import contextlib
import glob
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
import certcheck_item as ci  # noqa: E402
import certcheck_run as cr  # noqa: E402
import recheck_item as ri  # noqa: E402

POSIX = os.name == 'posix'
ROOT = 'root_t14_A0_L7_m%d_0001.jsonl'
CLAIM = {'t': 14, 'case': 'A0', 'L': 7, 'mask': 0}

# What the real checker prints for a folder with one group, driven by $STUB (ok, fail, uncovered, orphan, crash, wrongname,
# twogroups, lie, nosummary, sleep).  The group is named from the files in the folder, as main.rs does it.
STUB = textwrap.dedent('''\
    #!/usr/bin/env python3
    import json, os, re, sys, time
    if sys.argv[1] == '--selftest':
        print('RESULT: ' + os.environ.get('STUB_SELFTEST', 'self-test passed'))
        sys.exit(0 if os.environ.get('STUB_SELFTEST') is None else 1)
    folder, nproc = sys.argv[1], sys.argv[2]
    names = sorted(os.listdir(folder))
    groups, claims = {}, 0
    for b in names:
        m = re.match(r'(?:root|fb|l2)_t(\\d+)_([AB][01])_L(\\d+)_m(\\d+)_', b)
        lines = [l for l in open(os.path.join(folder, b)) if l.strip()]
        if m:
            groups.setdefault('cell %s %s %s %s' % tuple(m.groups()), []).append(len(lines))
        elif b.startswith('claims'):
            claims += len(lines)
        else:
            groups['file ' + b] = [len(lines)]
    with open(os.environ['STUB_LOG'], 'a') as f:
        f.write(json.dumps({'argv': sys.argv[1:], 'folder': folder, 'files': names, 'nproc': nproc,
                            'env': {k: v for k, v in os.environ.items() if k.startswith('CERTCHECK_')}}) + '\\n')
    how = os.environ.get('STUB', 'ok')
    if how == 'crash':
        os._exit(101)
    if how == 'sleep':
        with open(os.environ['STUB_LOG'] + '.pid', 'w') as f:
            f.write(str(os.getpid()))
        time.sleep(120)
    name = sorted(groups)[0]
    listed = [name] + (['cell 99 A0 1 1'] if how == 'twogroups' else [])
    if how == 'wrongname':
        listed = ['cell 99 A0 1 1']
        name = listed[0]
    certs, fail = sum(groups.get(name, [3])), 0
    uncovered = 1 if how == 'uncovered' else 0
    certs_failed = 1 if how == 'fail' else 0
    failed = bool(certs_failed or uncovered)
    print('CERTCHECK_GROUPS ' + json.dumps({'groups': [{'name': n, 'files': 1, 'bytes': 100, 'claims': claims} for n in listed],
                                            'threads': int(nproc)}), file=sys.stderr, flush=True)
    if failed:
        print('GROUP FAILED ' + name)
        print('certificate 3 of ' + name + ' fails: bound is not below 0' if certs_failed else 'claim 1 of ' + name + ' is not covered')
    g = {'name': name, 'failed': failed, 'certs': certs, 'certs_failed': certs_failed, 'claims': claims, 'claims_uncovered': uncovered,
         'claims2': 0, 'leaf_claims': 0, 'leaf_claims_uncovered': 0, 'splits': 2, 'bad_records': 0, 'messages': int(failed),
         'sec': 0.25, 'worst_so_far': '-1.5e0'}
    if how == 'lie':                       # says it passed but counts a failed certificate
        g['failed'], g['certs_failed'] = False, 1
    print('CERTCHECK_GROUP ' + json.dumps(g), file=sys.stderr, flush=True)
    print('  t=14 A0 L=7 excluded: mask 0 A1 1..3')
    if how != 'nosummary':
        print('groups 1; certificates: %d checked, %d failed; root claims: %d checked, %d uncovered; leaf claims: 0 checked, 0 uncovered'
              % (certs, certs_failed if how != 'lie' else 1, claims, uncovered))
    print('of the root claims, level-2 claims: 0 checked, 0 uncovered; split records: 2; unusable records: 0; patterns visited by the claims: 5')
    print('least negative proved bound: -1.5e0;  wall 0.3 s on %s threads' % nproc)
    print('fast path: 7 accepted, 1 left to the exact function; disagreements (CERTCHECK_MODE=both): 0; largest fast-exact gap (scaled by lden): 0e0',
          file=sys.stderr)
    if how == 'orphan':
        print('CLAIMS WITHOUT CERTIFICATE FILES: [\\'cell 1 A0 1 1 (2 claims)\\']')
    bad = failed or how == 'orphan'
    print('RESULT: ' + ('FAILED' if bad else 'all certificates passed, all claims covered'))
    sys.exit(0 if how == 'lie' else (1 if bad else 0))
    ''')


def silent():
    return contextlib.redirect_stdout(io.StringIO())


class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.folder = os.path.join(self.d, 'certs')
        os.makedirs(self.folder)

    def put(self, name, lines, folder=None):
        with open(os.path.join(folder or self.folder, name), 'w') as f:
            for x in lines:
                f.write((x if isinstance(x, str) else json.dumps(x)) + '\n')

    def make(self):
        """Two root groups (masks 0 and 1), claims for the first, and one leaf group."""
        self.put(ROOT % 0, [{'k': 1}, {'k': 2}])
        self.put(ROOT % 1, [{'k': 3}])
        self.put('claims_1.jsonl', [CLAIM])
        self.put('leaf_t12_B1_L4_0014.jsonl', [{'case': 'B1', 't': 12, 'L': 4}])

    def staged(self, out='stage', stager=None):
        self.make()
        path = os.path.join(self.d, out)
        with silent():
            manifest = (stager or ci.stage)(self.folder, path)
        return path, manifest


class Grouping(Folder):
    def test_group_names_are_those_the_checker_prints(self):
        self.assertEqual(ci.group_name([14, 'A0', 7, 0]), 'cell 14 A0 7 0')
        self.assertEqual(ci.group_name(['leaf', 'leaf_t12_B1_L4_0014.jsonl']), 'file leaf_t12_B1_L4_0014.jsonl')
        for bad in ([14, 'C0', 7, 0], [14, 'A0', 7], ['leaf', '../x'], [14.0, 'A0', 7, 0], 'x', ['leaf', 'a b']):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ci.group_name(bad)

    def test_the_port_of_the_checkers_file_names_reads_what_main_rs_reads(self):
        self.assertEqual(ci.cell_of_name('root_t14_A0_L7_m0_0001.jsonl'), (14, 'A0', 7, 0))
        self.assertEqual(ci.cell_of_name('fb_t5_B1_L3_m6_x.jsonl.gz'), (5, 'B1', 3, 6))
        self.assertEqual(ci.cell_of_name('l2_t5_A1_L3_m2_x_y.jsonl'), (5, 'A1', 3, 2))
        for no in ('leaf_t12_B1_L4_0014.jsonl', 'root_t14_C0_L7_m0_x.jsonl', 'root_t14_A0_L7_m0.jsonl', 'root_tX_A0_L7_m0_x.jsonl',
                   'claims_1.jsonl', 'root_t14_A0_L7_mx_1.jsonl'):
            with self.subTest(name=no):
                self.assertIsNone(ci.cell_of_name(no))

    def test_every_staged_group_is_one_group_for_the_checker_with_the_claims_of_the_plan(self):
        path, m = self.staged()
        whole = ci.rust_view(self.folder)
        self.assertEqual(whole[2], [])
        seen = set()
        for g in m['groups']:
            gdir = os.path.join(path, 'groups', g['id'])
            scratch = os.path.join(self.d, 'scratch_' + g['id'])
            os.makedirs(scratch)
            with open(os.path.join(gdir, 'group.json')) as f:
                for e in json.load(f)['files']:
                    shutil.copyfile(os.path.join(gdir, e['name']), os.path.join(scratch, e['name']))
            groups, claims, orphan = ci.rust_view(scratch)
            self.assertEqual((list(groups), orphan), ([ci.group_name(g['key'])], []))
            seen.add(ci.group_name(g['key']))
        self.assertEqual(seen, set(whole[0]))
        # the claims of the folder go to the group the checker would give them to
        self.assertEqual({k: len(v) for k, v in whole[1].items()}, {'cell 14 A0 7 0': 1})

    def test_the_staged_copy_is_the_one_recheck_item_makes(self):
        self.make()
        a, b = os.path.join(self.d, 'a'), os.path.join(self.d, 'b')
        with silent():
            ma, mb = ci.stage(self.folder, a), ri.stage(self.folder, b)
        self.assertEqual(ma, mb)
        self.assertEqual(sorted(os.listdir(os.path.join(a, 'groups'))), sorted(os.listdir(os.path.join(b, 'groups'))))

    def test_a_file_the_plan_skips_but_the_checker_reads_refuses_the_staging(self):
        self.make()
        self.put('.hidden.jsonl', [{'k': 9}])               # glob skips dot files; the checker's read_dir does not
        out = os.path.join(self.d, 'x')
        with self.assertRaises(SystemExit) as cm, silent():
            ci.stage(self.folder, out)
        self.assertIn('other groups', str(cm.exception))
        self.assertFalse(os.path.exists(os.path.join(out, 'manifest.json')))      # not a staged copy

    def test_a_claim_the_checker_cannot_place_refuses_the_staging(self):
        self.make()
        self.put('claims_2.jsonl', [dict(CLAIM, mask=1, t=14.0)])    # the plan puts it with t=14, the checker reads no integer t
        out = os.path.join(self.d, 'x')
        with self.assertRaises(SystemExit) as cm, silent():
            ci.stage(self.folder, out)
        self.assertIn('belong to no group', str(cm.exception))
        self.assertFalse(os.path.exists(os.path.join(out, 'manifest.json')))

    def test_the_command_line_stages_and_says_how_many_groups(self):
        self.make()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ci.main(['stage', self.folder, os.path.join(self.d, 'x')])
        self.assertEqual(rc, 0)
        self.assertIn('3 groups', buf.getvalue())


class Items(Folder):
    def test_one_item_per_group_the_same_list_every_time_naming_the_group_and_mode(self):
        path, m = self.staged()
        a = ci.make_items(ri.read_manifest(ri.Source(folder=path)), 'stage-1')
        b = ci.make_items(ri.read_manifest(ri.Source(folder=path)), 'stage-1')
        self.assertEqual(a, b)
        self.assertEqual([i for i, _ in a], ['g00000', 'g00001', 'g00002'])
        self.assertEqual(sorted(p['group'] for _, p in a), ['cell 14 A0 7 0', 'cell 14 A0 7 1', 'file leaf_t12_B1_L4_0014.jsonl'])
        for _, p in a:
            self.assertLessEqual(len(json.dumps(p)), 4096)
            self.assertEqual((p['stage'], p['mode'], p['inputs']), ('stage-1', 'fast', m['inputs_sha256']))
        self.assertEqual({p['mode'] for _, p in ci.make_items(ri.read_manifest(ri.Source(folder=path)), 's', mode='both')}, {'both'})

    def test_the_payload_is_the_one_recheck_item_makes_plus_group_and_mode(self):
        path, _ = self.staged()
        manifest = ri.read_manifest(ri.Source(folder=path))
        for (i, mine), (j, theirs) in zip(ci.make_items(manifest, 's'), ri.make_items(manifest, 's')):
            self.assertEqual(i, j)
            self.assertEqual({k: v for k, v in mine.items() if k not in ('group', 'mode')}, theirs)

    def test_a_wrong_expected_hash_or_mode_or_key_is_refused(self):
        path, m = self.staged()
        manifest = ri.read_manifest(ri.Source(folder=path))
        ci.make_items(manifest, 's', m['inputs_sha256'])
        with self.assertRaises(SystemExit):
            ci.make_items(manifest, 's', '0' * 64)
        with self.assertRaises(SystemExit):
            ci.make_items(manifest, 's', mode='slow')
        bad = json.loads(json.dumps(manifest))
        bad['groups'][0]['key'] = [1, 'Z9', 1, 1]
        with self.assertRaises(SystemExit):
            ci.make_items(bad, 's')

    def test_the_command_line_prints_the_items_as_json_lines(self):
        path, _ = self.staged()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ci.main(['make-items', '--stage', 'stage-1', '--stage-dir', path, '--mode', 'exact'])
        self.assertEqual(rc, 0)
        lines = [json.loads(x) for x in buf.getvalue().splitlines()]
        self.assertEqual(([x['id'] for x in lines], {x['payload']['mode'] for x in lines}), (['g00000', 'g00001', 'g00002'], {'exact'}))


class Binary(unittest.TestCase):
    """ensure_binary with a build function in place of rust/build.sh."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, 'bin')
        self.builds = []
        # a copy of the files the source hash reads, so that a test can change "the source"
        self.repo = os.path.join(self.tmp.name, 'repo')
        for rel in ci.SOURCE_FILES:
            os.makedirs(os.path.dirname(os.path.join(self.repo, rel)), exist_ok=True)
            with open(os.path.join(self.repo, rel), 'w') as f:
                f.write('x ' + rel)
        os.makedirs(os.path.join(self.repo, 'rust', ci.CRATE, 'src'))
        with open(os.path.join(self.repo, 'rust', ci.CRATE, 'src', 'main.rs'), 'w') as f:
            f.write('fn main() {}')

    def build(self, delay=0.0, body='stub binary'):
        def go(out):
            self.builds.append(out)
            time.sleep(delay)
            path = os.path.join(out, ci.CRATE)
            with open(path, 'w') as f:
                f.write(body)
            return path
        return go

    def get(self, **kw):
        args = dict(root=self.root, repo=self.repo, log=lambda m: None, build=self.build(), selftest=lambda p: '')
        args.update(kw)
        return ci.ensure_binary(**args)

    @unittest.skipIf(ci.fcntl is None, 'needs file locks (Linux)')
    def test_it_builds_once_and_then_reuses_the_binary(self):
        a, b = self.get(), self.get()
        self.assertEqual((a['built'], b['built'], len(self.builds)), (True, False, 1))
        self.assertEqual((a['binary_sha256'], a['source_sha256']), (b['binary_sha256'], b['source_sha256']))
        self.assertEqual(a['binary_sha256'], ri.recheck_run.sha256_of(a['path']))
        self.assertEqual(a['source_sha256'], ci.source_sha256(self.repo))

    @unittest.skipIf(ci.fcntl is None, 'needs file locks (Linux)')
    def test_two_callers_at_once_build_once(self):
        got, errors = [], []

        def call():
            try:
                got.append(self.get(build=self.build(delay=0.5)))
            except Exception as e:           # pragma: no cover
                errors.append(e)
        threads = [threading.Thread(target=call) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual((errors, len(self.builds)), ([], 1))
        self.assertEqual(sorted(g['built'] for g in got), [False, False, True])
        self.assertEqual(len({g['binary_sha256'] for g in got}), 1)

    @unittest.skipIf(ci.fcntl is None, 'needs file locks (Linux)')
    def test_the_binary_is_built_under_another_name_and_renamed_into_place(self):
        seen = {}

        def go(out):
            seen['final'] = os.path.exists(os.path.join(self.root, 'certcheck-' + ci.source_sha256(self.repo)[:16]))
            seen['out'] = os.path.basename(out)
            return self.build()(out)
        self.get(build=go)
        self.assertEqual(seen['final'], False)
        self.assertTrue(seen['out'].startswith('.certcheck-') and '.build-' in seen['out'])
        self.assertEqual([n for n in os.listdir(self.root) if '.build-' in n], [])

    @unittest.skipIf(ci.fcntl is None, 'needs file locks (Linux)')
    def test_a_failed_build_or_selftest_leaves_nothing_a_later_call_would_take_for_a_binary(self):
        with self.assertRaises(ci.Refused):
            self.get(build=lambda out: None)
        with self.assertRaises(ci.Refused) as cm:
            self.get(selftest=lambda p: 'ended with status 1')
        self.assertIn('selftest', str(cm.exception))
        self.assertEqual([n for n in os.listdir(self.root) if not n.endswith('.lock')], [])
        self.assertEqual(self.get()['built'], True)

    @unittest.skipIf(ci.fcntl is None, 'needs file locks (Linux)')
    def test_a_binary_changed_after_the_build_or_without_meta_is_built_again(self):
        a = self.get()
        with open(a['path'], 'a') as f:
            f.write(' tampered')
        b = self.get()
        self.assertEqual((b['built'], len(self.builds)), (True, 2))
        os.remove(os.path.join(os.path.dirname(b['path']), 'meta.json'))
        self.assertEqual(self.get()['built'], True)

    @unittest.skipIf(ci.fcntl is None, 'needs file locks (Linux)')
    def test_a_binary_whose_meta_names_another_source_is_built_again(self):
        a = self.get()
        meta = os.path.join(os.path.dirname(a['path']), 'meta.json')
        with open(meta) as f:
            data = json.load(f)
        data['source_sha256'] = '0' * 64
        with open(meta, 'w') as f:
            json.dump(data, f)
        self.assertEqual((self.get()['built'], len(self.builds)), (True, 2))

    @unittest.skipIf(ci.fcntl is None, 'needs file locks (Linux)')
    def test_another_source_is_another_binary(self):
        a = self.get()
        with open(os.path.join(self.repo, 'rust', ci.CRATE, 'src', 'main.rs'), 'w') as f:
            f.write('fn main() { changed }')
        b = self.get()
        self.assertEqual((b['built'], a['source_sha256'] == b['source_sha256'], a['path'] == b['path']), (True, False, False))
        self.assertEqual(self.get()['built'], False)

    @unittest.skipIf(ci.fcntl is None, 'needs file locks (Linux)')
    def test_a_build_left_by_a_killed_item_is_removed(self):
        os.makedirs(self.root)
        stale = os.path.join(self.root, f'.certcheck-{ci.source_sha256(self.repo)[:16]}.build-999999')
        os.makedirs(stale)
        self.get()
        self.assertFalse(os.path.exists(stale))

    @unittest.skipIf(ci.fcntl is None, 'needs file locks (Linux)')
    def test_missing_build_tools_are_named_and_nothing_is_built(self):
        with self.assertRaises(ci.Refused) as cm:
            ci.ensure_binary(self.root, repo=self.repo, log=lambda m: None, which=lambda t: None if t in ('m4', 'gcc') else '/usr/bin/' + t)
        self.assertIn('m4, gcc', str(cm.exception))
        self.assertIn('apt-get install', str(cm.exception))
        # a binary that is there needs no tools
        self.get()
        self.assertEqual(ci.ensure_binary(self.root, repo=self.repo, which=lambda t: None)['built'], False)

    def test_the_source_hash_follows_every_file_the_binary_is_made_from(self):
        base = ci.source_sha256(self.repo)
        for rel in list(ci.SOURCE_FILES) + [f'rust/{ci.CRATE}/src/main.rs']:
            p = os.path.join(self.repo, rel)
            with open(p) as f:
                was = f.read()
            with open(p, 'w') as f:
                f.write(was + ' ')
            with self.subTest(rel=rel):
                self.assertNotEqual(ci.source_sha256(self.repo), base)
            with open(p, 'w') as f:
                f.write(was)
        self.assertEqual(ci.source_sha256(self.repo), base)

    def test_the_real_repository_has_the_files_the_source_hash_reads(self):
        for rel in ci.SOURCE_FILES:
            self.assertTrue(os.path.exists(os.path.join(REPO, rel)), rel)
        self.assertEqual(len(ci.source_sha256()), 64)


@unittest.skipUnless(POSIX, 'the stand-in checker is a script')
class OneItem(Folder):
    def setUp(self):
        super().setUp()
        self.bin = os.path.join(self.d, 'bin')
        os.makedirs(self.bin)
        self.stub = os.path.join(self.bin, ci.CRATE)
        with open(self.stub, 'w') as f:
            f.write(STUB)
        os.chmod(self.stub, 0o755)
        self.log = os.path.join(self.d, 'stub.log')
        self.info = {'path': self.stub, 'binary_sha256': ri.recheck_run.sha256_of(self.stub), 'source_sha256': 's' * 64, 'built': False}
        self.calls = 0

    def binary(self):
        self.calls += 1
        return self.info

    def gid(self, m, key):
        return next(g for g in m['groups'] if g['key'] == key)

    def payload(self, m, key=(14, 'A0', 7, 0), **kw):
        g = self.gid(m, list(key))
        return dict({'stage': 's', 'gid': g['id'], 'digest': g['digest'], 'n': len(m['groups']), 'inputs': m['inputs_sha256'],
                     'group': ci.group_name(list(key)), 'mode': 'fast'}, **kw)

    def run_item(self, path, payload, how='ok', out='out', workers=3, env=None, get_binary=None, **kw):
        item = os.path.join(self.d, 'item.json')
        with open(item, 'w') as f:
            json.dump(payload, f)
        e = dict(os.environ, STUB=how, STUB_LOG=self.log, **(env or {}))
        with silent():
            rc = ci.run_item(item, os.path.join(self.d, out), ri.Source(folder=path), workers, get_binary or self.binary, env=e, **kw)
        with open(os.path.join(self.d, out, 'result.json')) as f:
            return rc, json.load(f)

    def stub_calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(l) for l in f]

    def test_a_group_is_fetched_checked_by_the_binary_and_its_answer_written_down(self):
        path, m = self.staged()
        rc, res = self.run_item(path, self.payload(m))
        self.assertEqual((rc, res['complete'], res['rc'], res['gid']), (0, True, 0, self.gid(m, [14, 'A0', 7, 0])['id']))
        [call] = self.stub_calls()
        self.assertEqual(call['files'], ['claims_14_A0_7_0.jsonl', ROOT % 0])      # the group's files and its claims, nothing else
        self.assertEqual((call['nproc'], call['env']['CERTCHECK_MODE'], call['env']['CERTCHECK_PROGRESS']), ('3', 'fast', '1'))
        a = res['answer']
        self.assertEqual((a['group'], a['mode'], a['leaves'], a['claims'], a['counts']['splits'], a['worst']),
                         ('cell 14 A0 7 0', 'fast', [2, 0], [1, 0], 2, '-1.5e0'))
        self.assertEqual((res['checker_sha256'], res['recheck_sha256'], res['inputs']),
                         (self.info['binary_sha256'], 's' * 64, m['inputs_sha256']))
        self.assertEqual(glob.glob(os.path.join(self.d, '*.in')), [])               # the fetched copy is removed

    def test_a_leaf_file_is_a_group_of_its_own(self):
        path, m = self.staged()
        rc, res = self.run_item(path, self.payload(m, ('leaf', 'leaf_t12_B1_L4_0014.jsonl')))
        self.assertEqual((rc, res['answer']['group']), (0, 'file leaf_t12_B1_L4_0014.jsonl'))

    def test_the_fetched_files_are_outside_the_folder_the_node_copies(self):
        path, m = self.staged()
        self.run_item(path, self.payload(m), out='up/out/g00000/1')
        [call] = self.stub_calls()
        self.assertTrue(call['folder'].startswith(self.d + os.sep))
        self.assertNotIn(os.sep + 'up' + os.sep, call['folder'][len(self.d):])

    def test_the_mode_goes_to_the_checker_and_stray_settings_do_not(self):
        path, m = self.staged()
        rc, res = self.run_item(path, self.payload(m, mode='both'), env={'CERTCHECK_SKIP': '/x', 'CERTCHECK_WORST_START': '1',
                                                                         'CERTCHECK_MSGS': '1', 'CERTCHECK_MODE': 'exact'})
        [call] = self.stub_calls()
        self.assertEqual((rc, call['env']), (0, {'CERTCHECK_MODE': 'both', 'CERTCHECK_PROGRESS': '1'}))
        self.assertEqual(res['answer']['mode'], 'both')

    def test_a_failed_certificate_fails_the_item_so_the_job_can_never_end_as_passed(self):
        path, m = self.staged()
        rc, res = self.run_item(path, self.payload(m), 'fail')
        self.assertEqual((rc, res['complete'], res['rc'], res['failed_certificate']), (ri.UNFINISHED, False, 1, True))
        self.assertEqual(res['answer']['leaves'], [2, 1])                       # the answer is kept, for whoever reads the output
        self.assertIn('GROUP FAILED', res['note'])
        self.assertTrue(any('fails' in b for b in res['answer']['bad']))
        self.assertEqual(glob.glob(os.path.join(self.d, '*.in')), [])

    def test_an_uncovered_claim_fails_the_item_too(self):
        path, m = self.staged()
        rc, res = self.run_item(path, self.payload(m), 'uncovered')
        self.assertEqual((rc, res['complete'], res['answer']['claims']), (ri.UNFINISHED, False, [1, 1]))

    def test_claims_without_certificate_files_fail_the_item(self):
        path, m = self.staged()
        rc, res = self.run_item(path, self.payload(m), 'orphan')
        self.assertEqual((rc, res['complete'], bool(res['answer']['orphans'])), (ri.UNFINISHED, False, True))

    def test_a_checker_that_crashes_is_not_an_answer(self):
        path, m = self.staged()
        rc, res = self.run_item(path, self.payload(m), 'crash')
        self.assertEqual((rc, res['complete']), (1, False))
        self.assertIn('crashed', res['note'])
        self.assertNotIn('failed_certificate', res)
        self.assertEqual(glob.glob(os.path.join(self.d, '*.in')), [])

    def test_output_that_does_not_fit_the_group_is_not_an_answer(self):
        path, m = self.staged()
        for how in ('wrongname', 'twogroups', 'lie', 'nosummary'):
            with self.subTest(how=how):
                rc, res = self.run_item(path, self.payload(m), how, out='out_' + how)
                self.assertEqual((rc, res['complete']), (1, False))
                self.assertIn('crashed', res['note'])

    def test_a_file_that_differs_from_the_staged_copy_fails_the_item_and_checks_nothing(self):
        path, m = self.staged()
        g = self.gid(m, [14, 'A0', 7, 0])
        with open(os.path.join(path, 'groups', g['id'], ROOT % 0), 'a') as f:
            f.write('{"k": 99}\n')
        rc, res = self.run_item(path, self.payload(m))
        self.assertEqual((rc, res['complete'], self.stub_calls()), (1, False, []))
        self.assertIn('differs', res['note'])

    def test_a_same_size_change_is_caught_by_the_hash(self):
        path, m = self.staged()
        p = os.path.join(path, 'groups', self.gid(m, [14, 'A0', 7, 0])['id'], ROOT % 0)
        with open(p, 'rb') as f:
            data = f.read()
        with open(p, 'wb') as f:
            f.write(data.replace(b'1', b'7'))
        rc, res = self.run_item(path, self.payload(m))
        self.assertEqual((rc, self.stub_calls()), (1, []))
        self.assertIn('differs', res['note'])

    def test_a_missing_staged_file_or_a_changed_group_json_fails_the_item_and_checks_nothing(self):
        path, m = self.staged()
        gdir = os.path.join(path, 'groups', self.gid(m, [14, 'A0', 7, 0])['id'])
        with open(os.path.join(gdir, 'group.json'), 'ab') as f:
            f.write(b' ')
        rc, res = self.run_item(path, self.payload(m))
        self.assertEqual((rc, self.stub_calls()), (1, []))
        self.assertIn('changed', res['note'])
        path, m = self.staged('stage2')
        os.remove(os.path.join(path, 'groups', self.gid(m, [14, 'A0', 7, 0])['id'], ROOT % 0))
        rc, res = self.run_item(path, self.payload(m), out='out2')
        self.assertEqual((rc, self.stub_calls()), (1, []))
        self.assertIn('cannot fetch', res['note'])

    def test_a_failed_fetch_of_s3_fails_the_item_and_checks_nothing(self):
        path, m = self.staged()

        class Done:
            returncode, stderr = 1, 'AccessDenied'
        real = ri.subprocess.run
        ri.subprocess.run = lambda cmd, **kw: Done()
        item = os.path.join(self.d, 'item.json')
        with open(item, 'w') as f:
            json.dump(self.payload(m), f)
        try:
            with silent():
                rc = ci.run_item(item, os.path.join(self.d, 'o'), ri.Source(uri='s3://b/q/test-runs/s/out', sleep=lambda s: None),
                                 1, self.binary, env=dict(os.environ, STUB_LOG=self.log))
        finally:
            ri.subprocess.run = real
        self.assertEqual((rc, self.stub_calls()), (1, []))

    def test_no_binary_fails_the_item_before_anything_is_fetched(self):
        path, m = self.staged()

        def none():
            raise ci.Refused('this node has no m4: install it')
        os.remove(os.path.join(path, 'groups', self.gid(m, [14, 'A0', 7, 0])['id'], ROOT % 0))   # would fail a fetch, if it got there
        rc, res = self.run_item(path, self.payload(m), get_binary=none)
        self.assertEqual((rc, res['complete'], self.stub_calls()), (1, False, []))
        self.assertIn('no checker binary', res['note'])
        self.assertIn('no m4', res['note'])

    def test_a_folder_with_a_file_that_is_not_the_groups_is_not_given_to_the_checker(self):
        path, m = self.staged()

        class Extra(ri.Source):
            def fetch(self, rel, dest):
                super().fetch(rel, dest)
                if rel.endswith(ROOT % 0):
                    with open(os.path.join(os.path.dirname(dest), 'root_t14_A0_L7_m5_0001.jsonl'), 'w') as f:
                        f.write('{}\n')
        item = os.path.join(self.d, 'item.json')
        with open(item, 'w') as f:
            json.dump(self.payload(m), f)
        with silent():
            rc = ci.run_item(item, os.path.join(self.d, 'o'), Extra(folder=path), 1, self.binary, env=dict(os.environ, STUB_LOG=self.log))
        self.assertEqual((rc, self.stub_calls()), (1, []))

    def test_a_bad_item_is_refused(self):
        path, m = self.staged()
        for kw in ({'mode': 'slow'}, {'group': None}, {'group': 'cell 1 A0 1 1; rm -rf /'}, {'gid': '../g00000'}):
            with self.subTest(kw=kw):
                rc, res = self.run_item(path, dict(self.payload(m), **kw), out='o' + str(abs(hash(str(kw)))))
                self.assertEqual((rc, res['complete'], self.stub_calls()), (1, False, []))

    def test_a_group_the_payload_does_not_name_is_refused(self):
        path, m = self.staged()
        rc, res = self.run_item(path, self.payload(m, group='cell 14 A0 7 1'))      # the files are those of mask 0
        self.assertEqual((rc, res['complete']), (1, False))
        self.assertIn('did not see the one group', res['note'])

    def test_a_stop_signal_while_checking_kills_the_checker_and_removes_the_fetched_files(self):
        path, m = self.staged()
        item = os.path.join(self.d, 'item.json')
        with open(item, 'w') as f:
            json.dump(self.payload(m), f)
        root = os.path.join(self.d, 'root')
        with silent():
            built = ci.ensure_binary(root, log=lambda s: None, build=self._copy_to, selftest=lambda p: '')
        env = dict(os.environ, STUB='sleep', STUB_LOG=self.log, PISOT_CERTCHECK_BIN=root, PISOT_RECHECK_STAGE_DIR=path)
        p = subprocess.Popen([sys.executable, os.path.join(PIPE, 'certcheck_item.py'), item, os.path.join(self.d, 'o'), '1'], env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        pidfile = self.log + '.pid'
        for _ in range(200):
            if os.path.exists(pidfile):
                break
            time.sleep(0.05)
        self.assertTrue(os.path.exists(pidfile), 'the stand-in checker never started')
        with open(pidfile) as f:
            child = int(f.read())
        self.assertTrue(glob.glob(os.path.join(self.d, '*.in')))                 # the fetched files are there while it runs
        p.send_signal(signal.SIGTERM)
        out, _ = p.communicate(timeout=30)
        self.assertEqual(p.returncode, 128 + signal.SIGTERM, out)
        self.assertEqual(glob.glob(os.path.join(self.d, '*.in')), [])
        for _ in range(100):
            try:
                os.kill(child, 0)
            except OSError:
                break
            time.sleep(0.05)
        else:
            self.fail('the checker is still running')
        self.assertEqual(built['source_sha256'], ci.source_sha256())

    def _copy_to(self, out):
        dest = os.path.join(out, ci.CRATE)
        shutil.copy(self.stub, dest)
        return dest

    def test_the_command_line_runs_an_item_from_a_staged_folder(self):
        path, m = self.staged()
        item = os.path.join(self.d, 'item.json')
        with open(item, 'w') as f:
            json.dump(self.payload(m), f)
        root = os.path.join(self.d, 'root')
        ci.ensure_binary(root, log=lambda s: None, build=self._copy_to, selftest=lambda p: '')
        env = dict(os.environ, STUB='ok', STUB_LOG=self.log, PISOT_CERTCHECK_BIN=root, PISOT_RECHECK_STAGE_DIR=path)
        p = subprocess.run([sys.executable, os.path.join(PIPE, 'certcheck_item.py'), item, os.path.join(self.d, 'o'), '2'], env=env,
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        with open(os.path.join(self.d, 'o', 'result.json')) as f:
            res = json.load(f)
        self.assertEqual((res['complete'], res['recheck_sha256']), (True, ci.source_sha256()))
        [call] = self.stub_calls()
        self.assertEqual(call['nproc'], '2')


class Verdict(Folder):
    BIN, SRC = 'b' * 64, 'c' * 64

    def answer(self, name, rc=0, mode='fast', **kw):
        counts = dict(certs=4, certs_failed=1 if rc else 0, claims=2, claims_uncovered=0, claims2=0, leaf_claims=0,
                      leaf_claims_uncovered=0, splits=1, bad_records=0, messages=0)
        out = {'rc': rc, 'group': name, 'mode': mode, 'failed': bool(rc), 'leaves': [4, counts['certs_failed']], 'claims': [2, 0],
               'qclaims': [0, 0], 'sec': 0.5, 'table': [], 'counts': counts, 'worst': '-1.5e0', 'disagree': 0, 'fast_path': None,
               'orphans': [], 'fastbug': [], 'bad': ['x'] if rc else []}
        out.update(kw)
        return out

    def results(self, m, answers=None, **over):
        """{id: result} as the items write them; `answers` maps a group index to its answer (None: no item)."""
        out = {}
        for i, g in enumerate(m['groups']):
            a = (answers or {}).get(i, self.answer(ci.group_name(g['key'])))
            if a is None:
                continue
            out[g['id']] = dict({'complete': True, 'gid': g['id'], 'key': g['key'], 'cell': g['cell'], 'rc': a['rc'],
                                 'checker_sha256': self.BIN, 'recheck_sha256': self.SRC, 'digest': g['digest'],
                                 'inputs': m['inputs_sha256'], 'answer': a}, **over)
        return out

    def names(self, m):
        return [ci.group_name(g['key']) for g in m['groups']]

    def test_all_groups_answered_and_passed_is_a_pass_with_the_numbers_of_a_single_node_run(self):
        path, m = self.staged()
        v = ci.summarise(m, self.results(m))
        self.assertEqual((v['passed'], v['complete'], v['missing'], v['result']), (True, True, 0, 'passed'))
        self.assertEqual((v['done'], v['total'], v['certs'], v['claims'], v['cells'], v['cells_done']), (3, 3, 12, 6, 2, 2))
        self.assertEqual((v['worst'], v['failed_groups'], v['mode'], v['work']), ('-1.5e0', [], 'fast', 'certs'))

    def test_the_totals_are_those_certcheck_run_keeps_for_the_same_groups(self):
        path, m = self.staged()
        names = self.names(m)
        results = self.results(m, {1: self.answer(names[1], rc=1)})
        v = ci.summarise(m, results)
        with tempfile.TemporaryDirectory() as d:
            plan = [{'name': n, 'files': 0, 'bytes': g['bytes'], 'claims': 0} for n, g in zip(names, m['groups'])]
            run = cr.Run(d, plan, None, 'fast')
            for i, n in enumerate(names):                          # the lines the checker prints, in the order of the folder run
                a = results[m['groups'][i]['id']]['answer']
                run.finish(dict(a['counts'], name=n, failed=a['failed'], sec=a['sec'], worst_so_far='-1.5e0'))
            want = run.totals()
        for k in want:
            self.assertEqual(v[k], want[k], k)

    def test_a_failed_certificate_fails_the_run(self):
        path, m = self.staged()
        n = self.names(m)
        v = ci.summarise(m, self.results(m, {1: self.answer(n[1], rc=1)}))
        self.assertEqual((v['passed'], v['complete'], v['result'], v['failed_groups'], v['certs_failed']), (False, True, 'FAILED', [n[1]], 1))

    def test_uncovered_claims_and_unusable_records_fail_the_run_when_the_checker_says_so(self):
        path, m = self.staged()
        n = self.names(m)
        a = self.answer(n[0], rc=1)
        a['counts'].update(certs_failed=0, claims_uncovered=2)
        self.assertEqual(ci.summarise(m, self.results(m, {0: a}))['result'], 'FAILED')

    def test_a_missing_group_is_never_a_pass(self):
        path, m = self.staged()
        v = ci.summarise(m, self.results(m, {2: None}))
        self.assertEqual((v['passed'], v['complete'], v['missing'], v['missing_groups'], v['result']), (False, False, 1, ['g00002'], 'incomplete'))

    def test_an_incomplete_item_counts_as_missing(self):
        path, m = self.staged()
        res = self.results(m)
        res['g00001']['complete'] = False
        v = ci.summarise(m, res)
        self.assertEqual((v['passed'], v['missing_groups']), (False, ['g00001']))

    def test_a_result_that_does_not_match_the_manifest_does_not_count(self):
        path, m = self.staged()
        for field, value in (('digest', '0' * 64), ('key', [1, 'A0', 1, 1]), ('cell', ['A', 1, 0, 1]), ('gid', 'g00002'),
                             ('inputs', '0' * 64), ('checker_sha256', ''), ('recheck_sha256', None), ('complete', 'yes'), ('rc', 1)):
            res = self.results(m)
            res['g00001'][field] = value
            with self.subTest(field=field):
                v = ci.summarise(m, res)
                self.assertEqual((v['passed'], v['missing_groups']), (False, ['g00001']))

    def test_an_answer_for_another_group_or_with_a_bad_shape_does_not_count(self):
        path, m = self.staged()
        for edit in (lambda a: a.update(group='cell 99 A0 1 1'), lambda a: a.update(mode='slow'), lambda a: a.pop('counts'),
                     lambda a: a['counts'].pop('certs'), lambda a: a['counts'].update(certs='4'), lambda a: a.update(failed=True),
                     lambda a: a.update(sec='x'), lambda a: a['counts'].update(extra=1)):
            res = self.results(m)
            edit(res['g00001']['answer'])
            with self.subTest():
                v = ci.summarise(m, res)
                self.assertEqual((v['passed'], v['missing_groups']), (False, ['g00001']))

    def test_items_made_by_two_binaries_two_sources_or_two_modes_do_not_pass(self):
        path, m = self.staged()
        n = self.names(m)
        for label, edit in (('binary', lambda r: r.update(checker_sha256='d' * 64)), ('source', lambda r: r.update(recheck_sha256='e' * 64)),
                            ('mode', lambda r: r['answer'].update(mode='both'))):
            res = self.results(m)
            edit(res['g00001'])
            with self.subTest(label):
                v = ci.summarise(m, res)
                self.assertEqual((v['passed'], v['complete'], v['mixed']), (False, True, True))
        self.assertEqual(len(ci.summarise(m, self._two_binaries(m))['binaries']), 2)

    def _two_binaries(self, m):
        res = self.results(m)
        res['g00001']['checker_sha256'] = 'd' * 64
        return res

    def lines(self, rows):
        out = os.path.join(self.d, 'w.jsonl')
        with open(out, 'w') as f:
            for r in rows:
                f.write((r if isinstance(r, str) else json.dumps(r)) + '\n')
        return out

    def test_a_repeated_line_counts_once_and_a_torn_line_is_skipped(self):
        path, m = self.staged()
        rows = [{'id': i, 'result': r} for i, r in self.results(m).items()]
        read = ri.read_results(self.lines(rows + [rows[0], 'torn line']))
        self.assertTrue(ci.summarise(m, read)['passed'])

    def test_two_different_results_for_one_item_are_neither_trusted_in_either_order(self):
        path, m = self.staged()
        n = self.names(m)
        res = self.results(m)
        good = {'id': 'g00000', 'result': res['g00000']}
        bad = {'id': 'g00000', 'result': dict(res['g00000'], rc=1, answer=self.answer(n[0], rc=1))}
        rest = [{'id': i, 'result': r} for i, r in res.items() if i != 'g00000']
        for order in ((good, bad), (bad, good)):
            with self.subTest(first=order[0] is good):
                v = ci.summarise(m, ri.read_results(self.lines(list(order) + rest)))
                self.assertEqual((v['passed'], v['missing_groups'], v['conflicting']), (False, ['g00000'], ['g00000']))

    def test_the_worst_bound_is_the_largest_over_the_groups(self):
        path, m = self.staged()
        n = self.names(m)
        v = ci.summarise(m, self.results(m, {0: self.answer(n[0], worst='-2.5e0'), 1: self.answer(n[1], worst='-3.5e-1'),
                                             2: self.answer(n[2], worst=None)}))
        self.assertEqual(v['worst'], '-3.5e-1')

    def test_disagreements_of_mode_both_are_added_up_but_do_not_change_the_verdict_as_in_a_single_node_run(self):
        path, m = self.staged()
        n = self.names(m)
        v = ci.summarise(m, self.results(m, {0: self.answer(n[0], mode='both', disagree=2), 1: self.answer(n[1], mode='both', disagree=1),
                                             2: self.answer(n[2], mode='both')}))
        self.assertEqual((v['disagree'], v['mode'], v['passed']), (3, 'both', True))

    def test_nothing_answered_is_not_a_pass(self):
        path, m = self.staged()
        v = ci.summarise(m, {})
        self.assertEqual((v['passed'], v['missing'], v['result']), (False, 3, 'incomplete'))

    def test_the_command_line_adds_up_from_a_manifest_file(self):
        path, m = self.staged()
        out = self.lines([{'id': i, 'result': r} for i, r in self.results(m).items()])
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = ci.main(['summarise', '--manifest', os.path.join(path, 'manifest.json'), '--results', out, '--out',
                          os.path.join(self.d, 'v.json')])
        self.assertEqual((rc, json.loads(buf.getvalue())['passed']), (0, True))
        with open(os.path.join(self.d, 'v.json')) as f:
            self.assertTrue(json.load(f)['passed'])
        out = self.lines([])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ci.main(['summarise', '--manifest', os.path.join(path, 'manifest.json'), '--results', out]), 1)

    def test_a_manifest_file_with_another_name_is_refused(self):
        path, m = self.staged()
        other = os.path.join(path, 'other.json')
        shutil.copyfile(os.path.join(path, 'manifest.json'), other)
        with self.assertRaises(SystemExit):
            ci.main(['summarise', '--manifest', other, '--results', self.lines([])])


class Parse(unittest.TestCase):
    """parse_run on the lines of the real checker."""
    NAME = 'cell 14 A0 7 0'

    def out(self, certs_failed=0, claims_uncovered=0, bad_records=0, result=None, summary=True, groups=None, fast=True):
        failed = bool(certs_failed or claims_uncovered or bad_records)
        g = {'name': self.NAME, 'failed': failed, 'certs': 5, 'certs_failed': certs_failed, 'claims': 2, 'claims_uncovered': claims_uncovered,
             'claims2': 0, 'leaf_claims': 1, 'leaf_claims_uncovered': 0, 'splits': 0, 'bad_records': bad_records, 'messages': 0,
             'sec': 1.0, 'worst_so_far': '-1e0'}
        err = ['CERTCHECK_GROUPS ' + json.dumps({'groups': [{'name': n} for n in (groups or [self.NAME])], 'threads': 1}),
               'CERTCHECK_GROUP ' + json.dumps(g)]
        if fast:
            err.append('fast path: 9 accepted, 0 left to the exact function; disagreements (CERTCHECK_MODE=both): 4; largest fast-exact gap (scaled by lden): 0e0')
        out = []
        if summary:
            out.append('groups 1; certificates: 5 checked, %d failed; root claims: 2 checked, %d uncovered; leaf claims: 1 checked, 0 uncovered'
                       % (certs_failed, claims_uncovered))
        out.append(result or ('RESULT: FAILED' if failed else 'RESULT: all certificates passed, all claims covered'))
        return '\n'.join(out), '\n'.join(err)

    def test_a_pass_and_a_failure_are_read(self):
        o, e = self.out()
        a = ci.parse_run(o, e, 0, self.NAME, 'fast')
        self.assertEqual((a['rc'], a['leaves'], a['qclaims'], a['disagree'], a['failed']), (0, [5, 0], [1, 0], 4, False))
        o, e = self.out(certs_failed=1)
        self.assertEqual((ci.parse_run(o, e, 1, self.NAME, 'fast')['rc'], ), (1,))

    def test_anything_else_is_a_crash(self):
        cases = {'status 2': (self.out(), 2), 'status -9': (self.out(), -9), 'passed but exit 1': (self.out(), 1),
                 'failed but exit 0': (self.out(certs_failed=1), 0), 'no summary': (self.out(summary=False), 0),
                 'no result': (self.out(result='RESULT: maybe'), 0), 'other group': (self.out(groups=['cell 1 A0 1 1']), 0),
                 'two groups': (self.out(groups=[self.NAME, 'cell 1 A0 1 1']), 0), 'empty': (('', ''), 0),
                 'orphans but exit 0': ((self.out()[0] + '\nCLAIMS WITHOUT CERTIFICATE FILES: []', self.out()[1]), 0)}
        for label, ((o, e), rc) in cases.items():
            with self.subTest(label), self.assertRaises(ci.Crashed):
                ci.parse_run(o, e, rc, self.NAME, 'fast')

    def test_the_finished_group_line_must_be_the_one_group_too(self):
        o, e = self.out()
        lines = e.splitlines()
        other = lines[1].replace(self.NAME, 'cell 1 A0 1 1')
        for label, err in (('other name', '\n'.join([lines[0], other, lines[2]])), ('twice', '\n'.join(lines[:2] + [lines[1]] + lines[2:])),
                           ('none', '\n'.join([lines[0], lines[2]]))):
            with self.subTest(label), self.assertRaises(ci.Crashed):
                ci.parse_run(o, err, 0, self.NAME, 'fast')

    def test_mode_both_needs_the_count_of_disagreements(self):
        o, e = self.out(fast=False)
        ci.parse_run(o, e, 0, self.NAME, 'fast')
        with self.assertRaises(ci.Crashed):
            ci.parse_run(o, e, 0, self.NAME, 'both')

    def test_the_summary_must_agree_with_the_group_line(self):
        o, e = self.out()
        with self.assertRaises(ci.Crashed):
            ci.parse_run(o.replace('5 checked', '6 checked'), e, 0, self.NAME, 'fast')


@unittest.skipUnless(os.environ.get('PISOT_TEST_REAL_CERTCHECK') and POSIX and os.path.exists(os.path.join(REPO, 'analysis', 'root_coordinate_cuts', 'certs', 'sample_t14_L8.tgz')), 'set PISOT_TEST_REAL_CERTCHECK to a built certcheck-fast')
class RealChecker(Folder):
    """A tiny folder (a few real records of the committed sample) through the real binary, once as a folder and once item by item: same counts, same verdict."""

    def real(self):
        return os.environ['PISOT_TEST_REAL_CERTCHECK']

    def folder_run(self, folder):
        env = dict(os.environ, CERTCHECK_PROGRESS='1', CERTCHECK_MODE='fast')
        p = subprocess.run([self.real(), folder, '2'], env=env, capture_output=True, text=True)
        groups = {}
        for l in p.stderr.splitlines():
            if l.startswith('CERTCHECK_GROUP '):
                g = json.loads(l.split(' ', 1)[1])
                groups[g['name']] = g
        return p.returncode, groups

    SAMPLE = os.path.join(REPO, 'analysis', 'root_coordinate_cuts', 'certs', 'sample_t14_L8.tgz')

    def first_lines(self, member, n):
        import tarfile
        with tarfile.open(self.SAMPLE, 'r:gz') as t:
            f = t.extractfile(member)
            return [f.readline().decode().rstrip('\n') for _ in range(n)]

    def test_the_items_of_a_folder_agree_with_the_folder_run(self):
        # The first three records of two real files of the committed sample (two cells), the first record of a third with a line
        # of text after it (a bad record: a failed group), and an unreadable leaf file: four groups, one failing in two ways.
        self.put('root_t14_A0_L8_m0_c00_57_59.jsonl', self.first_lines('root_t14_A0_L8_m0_c00_57_59.jsonl', 3))
        self.put('root_t14_A0_L8_m1_c00_57_223.jsonl', self.first_lines('root_t14_A0_L8_m1_c00_57_223.jsonl', 3))
        self.put('root_t14_A0_L8_m2_c00_57_223.jsonl', self.first_lines('root_t14_A0_L8_m2_c00_57_223.jsonl', 1) + ['not json'])
        self.put('leaf_t12_B1_L4_0001.jsonl', [{'case': 'B1', 't': 12, 'L': 4}])
        want_rc, want = self.folder_run(self.folder)
        self.assertEqual(sorted(want), ['cell 14 A0 8 0', 'cell 14 A0 8 1', 'cell 14 A0 8 2', 'file leaf_t12_B1_L4_0001.jsonl'])
        out = os.path.join(self.d, 'stage')
        with silent():
            m = ci.stage(self.folder, out)
        info = {'path': self.real(), 'binary_sha256': ri.recheck_run.sha256_of(self.real()), 'source_sha256': 's' * 64}
        results = {}
        any_failed = False
        for item_id, payload in ci.make_items(m, 's'):
            item = os.path.join(self.d, item_id + '.json')
            with open(item, 'w') as f:
                json.dump(payload, f)
            with silent():
                rc = ci.run_item(item, os.path.join(self.d, 'o_' + item_id), ri.Source(folder=out), 2, lambda: info)
            with open(os.path.join(self.d, 'o_' + item_id, 'result.json')) as f:
                res = json.load(f)
            results[item_id] = res
            name = payload['group']
            self.assertEqual(res.get('answer', {}).get('counts') is not None, True, res)
            counts = res['answer']['counts']
            for k in cr.Run.COUNTS:
                self.assertEqual(counts[k], want[name][k], (name, k))
            self.assertEqual((rc == 0), not want[name]['failed'], name)
            any_failed |= want[name]['failed']
        self.assertEqual(want_rc == 0, not any_failed)


if __name__ == '__main__':
    unittest.main()
