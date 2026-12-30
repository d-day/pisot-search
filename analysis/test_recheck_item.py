"""recheck_item.py: stage a certificate folder, cut it into items, check an item, add the items up.

The checker itself (recheck.run) is replaced by a stub: nothing here runs certify2 or touches the search grid.
Run: python3 -m unittest analysis.test_recheck_item
"""
import contextlib
import glob
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'muse-resume', 'pipeline'))
import recheck_item as ri  # noqa: E402

ROOT = 'root_t14_A0_L7_m%d_0001.jsonl'
CLAIM = {'t': 14, 'case': 'A0', 'L': 7, 'mask': 0}


def answer(rc=0, **kw):
    out = {'rc': rc, 'leaves': [3, 1 if rc else 0], 'claims': [1, 0], 'qclaims': [0, 0], 'worst': -1.5, 'sec': 0.5,
           'l2': [0, 0, 0, 0], 'bad': ['FAIL x'] if rc else [], 'table': [], 'files': ['a', 'b']}
    out.update(kw)
    return out


def ok(paths):
    return answer()


class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.folder = os.path.join(self.d, 'certs')
        os.makedirs(self.folder)

    def put(self, name, lines):
        with open(os.path.join(self.folder, name), 'w') as f:
            for x in lines:
                f.write((x if isinstance(x, str) else json.dumps(x)) + '\n')

    def make(self):
        """A folder with two root groups (masks 0 and 1), claims for the first, and one leaf group."""
        self.put(ROOT % 0, [{'k': 1}])
        self.put(ROOT % 1, [{'k': 2}])
        self.put('claims_1.jsonl', [CLAIM])
        self.put('leaf_t12_B1_L4_0014.jsonl', [{'case': 'B1', 't': 12, 'L': 4}])

    def staged(self, out='stage'):
        self.make()
        path = os.path.join(self.d, out)
        with contextlib.redirect_stdout(io.StringIO()):
            manifest = ri.stage(self.folder, path)
        return path, manifest

    def item(self, payload, name='item.json'):
        path = os.path.join(self.d, name)
        with open(path, 'w') as f:
            json.dump(payload, f)
        return path

    def run_item(self, stage_dir, payload, check=ok, out='out'):
        with contextlib.redirect_stdout(io.StringIO()):
            rc = ri.run_item(self.item(payload), os.path.join(self.d, out), ri.Source(folder=stage_dir), check, 'c' * 64, 'r' * 64)
        with open(os.path.join(self.d, out, 'result.json')) as f:
            return rc, json.load(f)


class Stage(Folder):
    def test_every_group_of_the_plan_is_staged_with_its_files_and_hashes(self):
        path, m = self.staged()
        self.assertEqual([g['id'] for g in m['groups']], ['g00000', 'g00001', 'g00002'])
        self.assertEqual({tuple(g['key']) for g in m['groups']}, {(14, 'A0', 7, 0), (14, 'A0', 7, 1), ('leaf', 'leaf_t12_B1_L4_0014.jsonl')})
        first = next(g for g in m['groups'] if g['key'][3:] == [0])
        with open(os.path.join(path, 'groups', first['id'], 'group.json'), 'rb') as f:
            body = f.read()
        self.assertEqual(ri.sha256_bytes(body), first['digest'])
        names = [e['name'] for e in json.loads(body)['files']]
        self.assertEqual(names, [ROOT % 0, 'claims_14_A0_7_0.jsonl'])           # its files, then the claims made for it
        for e in json.loads(body)['files']:
            self.assertTrue(os.path.exists(os.path.join(path, 'groups', first['id'], e['name'])))
        self.assertEqual(len(m['inputs_sha256']), 64)
        self.assertEqual(m['input_files'], 4)
        self.assertEqual(sorted(g['cell'] for g in m['groups']), [['A', 14, 0, 7], ['A', 14, 0, 7], ['B', 12, 1, 4]])

    def test_the_inputs_digest_is_the_one_a_single_node_recheck_gives(self):
        _, m = self.staged()
        digest, _ = ri.recheck_run.inputs_digest(ri.recheck_run.input_hashes(self.folder))
        self.assertEqual(m['inputs_sha256'], digest)

    def test_claims_without_certificate_files_are_refused(self):
        self.make()
        self.put('claims_2.jsonl', [{'t': 15, 'case': 'A0', 'L': 7, 'mask': 0}])
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stdout(io.StringIO()):
            ri.stage(self.folder, os.path.join(self.d, 'x'))
        self.assertIn('claims without certificate files', str(cm.exception))

    def test_a_folder_with_a_subfolder_is_refused_and_ignored_names_are_printed(self):
        self.make()
        self.put('notes.txt', ['x'])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ri.stage(self.folder, os.path.join(self.d, 'x'))
        self.assertIn("IGNORED: 1 entries are not certificate files and were not read: 'notes.txt'", out.getvalue())
        os.mkdir(os.path.join(self.folder, 'more'))                 # it may hold certificates that would not be read
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stdout(io.StringIO()):
            ri.stage(self.folder, os.path.join(self.d, 'y'))
        self.assertIn('SUBFOLDERS NOT CHECKED', str(cm.exception))
        self.assertIn("'more'", str(cm.exception))
        self.assertFalse(os.path.exists(os.path.join(self.d, 'y', 'manifest.json')))

    def test_staging_twice_into_the_same_folder_works_and_leaves_the_operators_files_alone(self):
        self.make()
        out = os.path.join(self.d, 'x')
        with contextlib.redirect_stdout(io.StringIO()):
            first = ri.stage(self.folder, out)
            again = ri.stage(self.folder, out)                          # a restarted staging job
        self.assertEqual(first, again)
        # the operator moves a file aside as a backup and puts a changed one in its place, then the job stages again
        name = os.path.join(self.folder, ROOT % 0)
        backup = os.path.join(self.d, 'backup.jsonl')
        os.rename(name, backup)
        with open(name, 'w') as f:
            f.write('{"k": 3}\n')
        with open(backup) as f:
            before = f.read()
        with contextlib.redirect_stdout(io.StringIO()):
            third = ri.stage(self.folder, out)
        with open(backup) as f:
            self.assertEqual(f.read(), before)                          # the kept file did not change
        self.assertNotEqual(third['inputs_sha256'], first['inputs_sha256'])
        self.assertEqual(glob.glob(os.path.join(out, 'groups', '*', '*.part')), [])

    def test_a_stop_signal_during_the_check_is_not_reported_as_a_crash(self):
        path, m = self.staged()

        def stopped(files):
            raise SystemExit(143)
        with self.assertRaises(SystemExit):
            self.run_item(path, {'stage': 's', 'gid': m['groups'][0]['id'], 'digest': m['groups'][0]['digest'],
                                 'n': 3, 'inputs': m['inputs_sha256']}, stopped)
        self.assertEqual(glob.glob(os.path.join(self.d, '*.in')), [])

    def test_a_file_that_changes_while_it_is_staged_is_refused(self):
        self.make()
        real = ri.recheck_run.input_hashes
        ri.recheck_run.input_hashes = lambda folder: {f: (size, '0' * 64) for f, (size, sha) in real(folder).items()}
        try:
            with self.assertRaises(SystemExit) as cm, contextlib.redirect_stdout(io.StringIO()):
                ri.stage(self.folder, os.path.join(self.d, 'x'))
        finally:
            ri.recheck_run.input_hashes = real
        self.assertIn('changed while', str(cm.exception))

    def test_an_empty_folder_and_a_missing_one_are_refused(self):
        for folder in (self.folder, os.path.join(self.d, 'nope')):
            with self.subTest(folder=folder), self.assertRaises(SystemExit):
                ri.stage(folder, os.path.join(self.d, 'x'))


class Items(Folder):
    def test_one_item_per_group_and_the_list_is_the_same_every_time(self):
        path, m = self.staged()
        a = ri.make_items(ri.read_manifest(ri.Source(folder=path)), 'stage-1')
        b = ri.make_items(ri.read_manifest(ri.Source(folder=path)), 'stage-1')
        self.assertEqual(a, b)
        self.assertEqual([i for i, _ in a], ['g00000', 'g00001', 'g00002'])
        for _, p in a:
            self.assertLessEqual(len(json.dumps(p)), 4096)
            self.assertEqual((p['stage'], p['n'], p['inputs']), ('stage-1', 3, m['inputs_sha256']))

    def test_a_folder_with_another_hash_than_expected_is_refused(self):
        path, m = self.staged()
        manifest = ri.read_manifest(ri.Source(folder=path))
        ri.make_items(manifest, 's', m['inputs_sha256'])
        with self.assertRaises(SystemExit):
            ri.make_items(manifest, 's', '0' * 64)

    def test_a_manifest_that_is_not_ours_is_refused(self):
        path, m = self.staged()
        for edit in (lambda x: x.update(version=2), lambda x: x.update(groups=[]),
                     lambda x: x['groups'].reverse(), lambda x: x['groups'][0].update(digest='short'),
                     lambda x: x['groups'][0].update(id='../x')):
            bad = json.loads(json.dumps(m))
            edit(bad)
            ri._write_json(os.path.join(path, 'manifest.json'), bad)
            with self.subTest(), self.assertRaises(SystemExit):
                ri.read_manifest(ri.Source(folder=path))

    def test_the_command_line_prints_the_items_as_json_lines(self):
        path, _ = self.staged()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ri.main(['make-items', '--stage', 'stage-1', '--stage-dir', path])
        self.assertEqual(rc, 0)
        lines = [json.loads(x) for x in buf.getvalue().splitlines()]
        self.assertEqual([x['id'] for x in lines], ['g00000', 'g00001', 'g00002'])


class OneItem(Folder):
    def root0(self, m):
        """The index of the group of the root files with mask 0 (the groups are in the order recheck.plan sorts them)."""
        return next(i for i, g in enumerate(m['groups']) if g['key'] == [14, 'A0', 7, 0])

    def payload(self, path, m, i=None, **kw):
        g = m['groups'][self.root0(m) if i is None else i]
        return dict({'stage': 's', 'gid': g['id'], 'digest': g['digest'], 'n': len(m['groups']), 'inputs': m['inputs_sha256']}, **kw)

    def gdir(self, path, m):
        return os.path.join(path, 'groups', m['groups'][self.root0(m)]['id'])

    def test_a_group_is_fetched_checked_and_its_answer_written_down(self):
        path, m = self.staged()
        seen = []
        rc, res = self.run_item(path, self.payload(path, m), lambda files: seen.append(files) or answer())
        self.assertEqual((rc, res['complete'], res['rc'], res['gid']), (0, True, 0, m['groups'][self.root0(m)]['id']))
        self.assertEqual([os.path.basename(f) for f in seen[0]], [ROOT % 0, 'claims_14_A0_7_0.jsonl'])
        self.assertNotIn('files', res['answer'])
        self.assertEqual((res['checker_sha256'], res['inputs']), ('c' * 64, m['inputs_sha256']))
        self.assertEqual(glob.glob(os.path.join(self.d, '*.in')), [])                 # the fetched copy is removed

    def test_the_answer_keeps_only_the_table_lines_the_window_report_reads(self):
        path, m = self.staged()
        keep = '  t=14 A0 L=7 excluded: mask 0 A1 1..3'
        rc, res = self.run_item(path, self.payload(path, m),
                                lambda files: answer(table=[keep, '  t=14 A0 L=7 level 2: (A_1, A_2) open [1, 2, 3]']))
        self.assertEqual((rc, res['answer']['table']), (0, [keep]))

    def test_a_failed_certificate_fails_the_item_so_the_job_can_never_end_as_passed(self):
        path, m = self.staged()
        rc, res = self.run_item(path, self.payload(path, m), lambda files: answer(rc=1))
        self.assertEqual((rc, res['complete'], res['rc'], res['failed_certificate']), (ri.UNFINISHED, False, 1, True))
        self.assertEqual(res['answer']['bad'], ['FAIL x'])               # the answer is kept, for whoever reads the output
        self.assertIn('GROUP FAILED', res['note'])

    def test_a_file_that_differs_from_the_staged_copy_fails_the_item_and_checks_nothing(self):
        path, m = self.staged()
        with open(os.path.join(self.gdir(path, m), ROOT % 0), 'a') as f:
            f.write('{"k": 99}\n')
        calls = []
        rc, res = self.run_item(path, self.payload(path, m), lambda files: calls.append(1) or answer())
        self.assertEqual((rc, res['complete'], calls), (1, False, []))
        self.assertIn('differs', res['note'])
        self.assertEqual(glob.glob(os.path.join(self.d, '*.in')), [])

    def test_a_same_size_change_is_caught_by_the_hash(self):
        path, m = self.staged()
        p = os.path.join(self.gdir(path, m), ROOT % 0)
        with open(p, 'rb') as f:
            data = f.read()
        self.assertIn(b'1', data)
        with open(p, 'wb') as f:
            f.write(data.replace(b'1', b'7'))
        rc, res = self.run_item(path, self.payload(path, m))
        self.assertEqual((rc, res['complete']), (1, False))
        self.assertIn('differs', res['note'])

    def test_a_group_json_that_is_not_the_one_the_list_was_made_from_fails_the_item(self):
        path, m = self.staged()
        with open(os.path.join(self.gdir(path, m), 'group.json'), 'ab') as f:
            f.write(b' ')
        rc, res = self.run_item(path, self.payload(path, m))
        self.assertEqual((rc, res['complete']), (1, False))
        self.assertIn('changed', res['note'])

    def test_a_missing_staged_file_fails_the_item_with_a_reason(self):
        path, m = self.staged()
        os.remove(os.path.join(self.gdir(path, m), ROOT % 0))
        rc, res = self.run_item(path, self.payload(path, m))
        self.assertEqual((rc, res['complete']), (1, False))
        self.assertIn('cannot fetch', res['note'])

    def test_a_checker_that_crashes_is_not_an_answer(self):
        path, m = self.staged()

        def boom(files):
            raise RuntimeError('out of memory')
        rc, res = self.run_item(path, self.payload(path, m), boom)
        self.assertEqual((rc, res['complete']), (1, False))
        self.assertIn('crashed', res['note'])
        self.assertEqual(glob.glob(os.path.join(self.d, '*.in')), [])

    def test_a_bad_group_id_or_name_is_refused(self):
        path, m = self.staged()
        rc, res = self.run_item(path, self.payload(path, m, gid='../g00000'))
        self.assertEqual((rc, res['complete']), (1, False))
        gdir = self.gdir(path, m)
        with open(os.path.join(gdir, 'group.json'), 'rb') as f:
            group = json.load(f)
        group['files'][0]['name'] = '../../manifest.json'
        body = json.dumps(group, sort_keys=True).encode()
        with open(os.path.join(gdir, 'group.json'), 'wb') as f:
            f.write(body)
        rc, res = self.run_item(path, self.payload(path, m, digest=ri.sha256_bytes(body)))
        self.assertEqual((rc, res['complete']), (1, False))
        self.assertIn('not plain', res['note'])

    def test_the_source_never_reads_outside_the_staged_folder(self):
        path, _ = self.staged()
        for rel in ('../x', 'a/../../x', '/etc/passwd'):
            with self.subTest(rel=rel), self.assertRaises(ri.Unreadable):
                ri.Source(folder=path).fetch(rel, os.path.join(self.d, 'y'))


class Where(unittest.TestCase):
    def test_the_staged_copy_is_found_next_to_the_output_of_this_job(self):
        env = {'PISOT_TEST_UPLOAD': 's3://bkt/queue/test-runs/recheck-1/out'}
        self.assertEqual(ri.source_for('stage-1', env).uri, 's3://bkt/queue/test-runs/stage-1/out')

    def test_no_upload_location_or_a_bad_job_id_is_refused(self):
        for env, stage in (({}, 'stage-1'), ({'PISOT_TEST_UPLOAD': 's3://b/x/out'}, 'stage-1'),
                           ({'PISOT_TEST_UPLOAD': 's3://bkt/q/test-runs/r/out'}, '../x'),
                           ({'PISOT_TEST_UPLOAD': 's3://bkt/q/test-runs/r/out'}, '')):
            with self.subTest(env=env, stage=stage), self.assertRaises(SystemExit):
                ri.source_for(stage, env)

    def test_s3_is_read_with_aws_cp_and_a_failure_says_so(self):
        calls = []

        class Done:
            def __init__(self, rc): self.returncode, self.stderr = rc, 'AccessDenied'

        def fake_run(cmd, **kw):
            calls.append(cmd)
            return Done(1)
        real = ri.subprocess.run
        ri.subprocess.run = fake_run
        try:
            with tempfile.TemporaryDirectory() as d, self.assertRaises(ri.Unreadable) as cm:
                ri.Source(uri='s3://bkt/q/test-runs/s/out', sleep=lambda sec: None).fetch('groups/g00000/x', os.path.join(d, 'x'))
        finally:
            ri.subprocess.run = real
        self.assertEqual((len(calls), calls[0][:4]), (ri.FETCH_TRIES, ['aws', 's3', 'cp', 's3://bkt/q/test-runs/s/out/groups/g00000/x']))
        self.assertIn('AccessDenied', str(cm.exception))


class Verdict(Folder):
    def results(self, path, m, answers):
        """{id: result} as the items would write them; `answers` maps a group index to its answer (or None: no item)."""
        out = {}
        for i, a in answers.items():
            if a is None:
                continue
            g = m['groups'][i]
            out[g['id']] = {'complete': True, 'gid': g['id'], 'key': g['key'], 'cell': g['cell'], 'rc': a['rc'],
                            'checker_sha256': 'c' * 64, 'recheck_sha256': 'r' * 64, 'digest': g['digest'],
                            'inputs': m['inputs_sha256'], 'answer': a}
        return out

    def summarise(self, m, results):
        return ri.summarise(m, results, lambda t, c, L: (0, 0), lambda lines, f: ([], 0, 0))

    def test_all_groups_answered_and_passed_is_a_pass(self):
        path, m = self.staged()
        v = self.summarise(m, self.results(path, m, {0: answer(), 1: answer(), 2: answer()}))
        self.assertEqual((v['passed'], v['complete'], v['missing']), (True, True, 0))
        self.assertEqual((v['totals']['groups_done'], v['totals']['certificates'], v['totals']['cells_done']), (3, 9, 2))
        self.assertEqual(v['result'], 'all certificates passed, all claims covered')

    def test_a_missing_group_is_never_a_pass(self):
        path, m = self.staged()
        v = self.summarise(m, self.results(path, m, {0: answer(), 1: answer()}))
        self.assertEqual((v['passed'], v['complete'], v['missing'], v['missing_groups']), (False, False, 1, ['g00002']))
        self.assertEqual(v['result'], 'FAILED or incomplete')

    def test_an_incomplete_item_counts_as_missing(self):
        path, m = self.staged()
        res = self.results(path, m, {0: answer(), 1: answer(), 2: answer()})
        res['g00001']['complete'] = False
        v = self.summarise(m, res)
        self.assertEqual((v['passed'], v['missing_groups']), (False, ['g00001']))

    def test_a_failed_certificate_fails_the_run(self):   # an item whose group failed has no result, but a joined file may hold one
        path, m = self.staged()
        v = self.summarise(m, self.results(path, m, {0: answer(), 1: answer(rc=1), 2: answer()}))
        self.assertEqual((v['passed'], v['complete'], v['totals']['groups_failed']), (False, True, 1))
        self.assertEqual(v['totals']['cells_done'], 1)                      # a cell with a failed group is never done

    def test_uncovered_claims_fail_the_run(self):
        path, m = self.staged()
        v = self.summarise(m, self.results(path, m, {0: answer(claims=[1, 2]), 1: answer(), 2: answer()}))
        self.assertFalse(v['passed'])

    def test_a_result_for_another_folder_or_group_does_not_count(self):
        path, m = self.staged()
        res = self.results(path, m, {0: answer(), 1: answer(), 2: answer()})
        res['g00000']['inputs'] = '0' * 64
        res['g00001']['gid'] = 'g00002'
        v = self.summarise(m, res)
        self.assertEqual((v['passed'], sorted(v['missing_groups'])), (False, ['g00000', 'g00001']))

    def test_items_checked_by_two_different_checkers_do_not_pass(self):
        path, m = self.staged()
        res = self.results(path, m, {0: answer(), 1: answer(), 2: answer()})
        res['g00001']['checker_sha256'] = 'd' * 64
        v = self.summarise(m, res)
        self.assertEqual((v['passed'], len(v['checkers'])), (False, 2))

    def lines(self, rows):
        out = os.path.join(self.d, 'w.jsonl')
        with open(out, 'w') as f:
            for r in rows:
                f.write((r if isinstance(r, str) else json.dumps(r)) + '\n')
        return out

    def test_a_repeated_identical_line_counts_once_and_a_torn_line_is_skipped(self):
        path, m = self.staged()
        res = self.results(path, m, {0: answer(), 1: answer(), 2: answer()})
        rows = [{'id': i, 'result': r} for i, r in res.items()]
        read = ri.read_results(self.lines(rows + [rows[0], 'torn line']))
        self.assertEqual((len(read), read['g00000']['rc']), (3, 0))
        self.assertTrue(self.summarise(m, read)['passed'])

    def test_two_different_results_for_one_item_are_neither_trusted_in_either_order(self):
        path, m = self.staged()
        res = self.results(path, m, {0: answer(), 1: answer(), 2: answer()})
        good = {'id': 'g00000', 'result': res['g00000']}
        bad = {'id': 'g00000', 'result': dict(res['g00000'], rc=1, answer=answer(rc=1))}
        rest = [{'id': i, 'result': r} for i, r in res.items() if i != 'g00000']
        for order in ((good, bad), (bad, good)):
            with self.subTest(first=order[0] is good):
                read = ri.read_results(self.lines(list(order) + rest))
                self.assertIsNone(read['g00000'])
                v = self.summarise(m, read)
                self.assertEqual((v['passed'], v['missing_groups'], v['conflicting']), (False, ['g00000'], ['g00000']))

    def test_a_result_that_does_not_match_the_manifest_does_not_count(self):
        path, m = self.staged()
        for field, value in (('digest', '0' * 64), ('key', [1, 'A0', 1, 1]), ('cell', ['A', 1, 0, 1]),
                             ('checker_sha256', ''), ('recheck_sha256', None), ('complete', 'yes')):
            res = self.results(path, m, {0: answer(), 1: answer(), 2: answer()})
            res['g00001'][field] = value
            with self.subTest(field=field):
                v = self.summarise(m, res)
                self.assertEqual((v['passed'], v['missing_groups']), (False, ['g00001']))

    def test_items_run_with_two_versions_of_recheck_py_do_not_pass(self):
        path, m = self.staged()
        res = self.results(path, m, {0: answer(), 1: answer(), 2: answer()})
        res['g00001']['recheck_sha256'] = 'e' * 64
        self.assertFalse(self.summarise(m, res)['passed'])

    def test_a_manifest_file_with_another_name_is_refused(self):
        path, m = self.staged()
        other = os.path.join(path, 'other.json')
        shutil.copyfile(os.path.join(path, 'manifest.json'), other)
        with self.assertRaises(SystemExit):
            ri.main(['summarise', '--manifest', other, '--results', self.lines([])])

    def test_the_command_line_adds_up_from_a_manifest_file(self):
        path, m = self.staged()
        res = self.results(path, m, {0: answer(), 1: answer(), 2: answer()})
        out = self.lines([{'id': i, 'result': r} for i, r in res.items()])
        real = ri.summarise
        ri.summarise = lambda manifest, results: real(manifest, results, lambda t, c, L: (0, 0), lambda lines, f: ([], 0, 0))
        try:
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                rc = ri.main(['summarise', '--manifest', os.path.join(path, 'manifest.json'), '--results', out])
        finally:
            ri.summarise = real
        self.assertEqual((rc, json.loads(buf.getvalue())['passed']), (0, True))


class Fetching(Folder):
    def test_a_short_outage_does_not_use_up_the_item(self):
        fails, waits = [3], []

        class Done:
            def __init__(self, rc): self.returncode, self.stderr = rc, 'SlowDown'

        def fake_run(cmd, **kw):
            if fails[0]:
                fails[0] -= 1
                return Done(1)
            with open(cmd[4], 'w') as f:
                f.write('x')
            return Done(0)
        real = ri.subprocess.run
        ri.subprocess.run = fake_run
        try:
            ri.Source(uri='s3://b/q/test-runs/s/out', sleep=waits.append).fetch('manifest.json', os.path.join(self.d, 'm'))
            self.assertEqual(waits, [ri.FETCH_WAIT_S * k for k in (1, 2, 3)])
            fails[0] = 99
            with self.assertRaises(ri.Unreadable) as cm:
                ri.Source(uri='s3://b/q/test-runs/s/out', sleep=lambda s: None).fetch('manifest.json', os.path.join(self.d, 'm2'))
            self.assertIn(f'after {ri.FETCH_TRIES} tries', str(cm.exception))
        finally:
            ri.subprocess.run = real

    def test_a_missing_aws_program_is_not_retried(self):
        waits = []
        with self.assertRaises(ri.Unreadable):
            ri.Source(uri='s3://b/q/test-runs/s/out', aws=os.path.join(self.d, 'no-aws'), sleep=waits.append).fetch(
                'manifest.json', os.path.join(self.d, 'm'))
        self.assertEqual(waits, [])


class Leftovers(Folder):
    def test_the_fetched_files_are_outside_the_folder_the_node_copies_and_old_leftovers_go(self):
        path, m = self.staged()
        g = m['groups'][0]
        stale = os.path.join(self.d, f'{g["id"]}.99999.in')
        os.makedirs(stale)
        with open(os.path.join(stale, 'old.jsonl'), 'w') as f:
            f.write('left by a killed attempt')
        where = []
        payload = {'stage': 's', 'gid': g['id'], 'digest': g['digest'], 'n': 3, 'inputs': m['inputs_sha256']}

        def look(files):
            where.append(files[0])
            return answer()
        self.run_item(path, payload, look, out='up/out/g00000/1')
        self.assertFalse(os.path.exists(stale))
        self.assertTrue(where[0].startswith(self.d + os.sep) and os.sep + 'up' + os.sep not in where[0][len(self.d):])


class TableLines(unittest.TestCase):
    def test_only_the_lines_window_report_reads_are_kept_and_the_report_is_the_same(self):
        import recheck
        lines = ['  t=14 A0 L=7 excluded: mask 0 A1 1..3, mask 1 A1 2..4',
                 '  t=14 A0 L=7 level 2: (A_1, A_2) open [1, 2, 3, 4, 5]',
                 '  t=14 A0 L=7 excluded: mask 2 A1 1..4',
                 '  t=15 B1 L=3 something else']
        kept = ri.slim_table(lines)
        self.assertEqual(kept, [lines[0], lines[2]])
        a1 = lambda t, case, L: (1, 4)
        self.assertEqual(recheck.window_report(kept, a1), recheck.window_report(lines, a1))


if __name__ == '__main__':
    unittest.main()
