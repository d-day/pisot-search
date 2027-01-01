"""The ledger store manifest (issue #942): cell records kept outside git are read through it.

muse-resume/pipeline/ledger/store_manifest.json lists records kept in the locked external store with their sha256.
These tests build a scratch ledger and check, with a fake store and no network or credentials, that
  * a record is found in git, else in the local cache, and its sha256 is checked on every read;
  * a missing record or a wrong hash raises with a message that says what to do, and nothing falls back;
  * cluster/ledger_store.py fetches into the cache, prints sizes first, verifies, and fails clearly without access;
  * CI (checks/check_results.py) and the pin (checks/certify_pin.py) treat an entry like a committed file;
  * `ledger_archive.py add --to-store` records a new cell in the manifest and the cache, not in git.
"""
import gzip
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
sys.path.insert(0, os.path.join(REPO, 'checks'))
sys.path.insert(0, os.path.join(REPO, 'cluster'))
import certify_pin  # noqa: E402
import check_results  # noqa: E402
import committed_ledger as cl  # noqa: E402
import ledger_store  # noqa: E402

la = cl.archive()
S3, OCI = 'ledger-store-s3', 'ledger-store-oci'
SECRET_BUCKET = 'a-bucket-name-that-must-never-be-printed'


def row(case='B', t=14, delta=1, L=5, n=2, origin=None):
    r = {'case': case, 't': t, 'delta': delta, 'L': L, 'd': 2 * t + delta + 2, 'Q_count': 7,
         'split': {'nodes_total': 100},
         'survivors': [{'Q': [L, -i - 3], 'A_coeffs_asc': [1], 'F0': 1.5, 'LB': 1.0, 'lll_status': 'EMPTY',
                        'beta': 2.5} for i in range(n)]}
    if origin:
        r['origin'] = origin
    return r


def entry_for(record, stores=(), origin=None):
    """The manifest entry the archive tool would write for `record` (and the gzip bytes)."""
    data = la.encode(record)
    rel = f't{record["t"]}/{la.cell_name(record["case"], record["t"], record["delta"], record["L"])}.json.gz'
    e = {'file': rel, 'key': 'ledger/' + rel, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
         'line_sha256': hashlib.sha256(json.dumps(record).encode('utf-8')).hexdigest(), 'stores': list(stores)}
    if origin:
        e['origin'] = origin
    return e, data


class Scratch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.archive = os.path.join(self.tmp, 'ledger')
        self.main = os.path.join(self.tmp, 'q_search_results.jsonl')
        open(self.main, 'w').close()
        os.environ.pop(cl.CACHE_ENV, None)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def path(self, entry):
        return os.path.join(self.archive, *entry['file'].split('/'))

    def write_manifest(self, *entries):
        os.makedirs(self.archive, exist_ok=True)
        doc = cl.load_manifest_doc(self.archive) if os.path.exists(os.path.join(self.archive, cl.MANIFEST)) \
            else {'about': 'x', 'stores': {}, 'records': []}
        doc['records'] = list(entries)
        cl.write_manifest_doc(self.archive, doc)

    def git_copy(self, entry, data):
        os.makedirs(os.path.dirname(self.path(entry)), exist_ok=True)
        with open(self.path(entry), 'wb') as f:
            f.write(data)

    def cache_copy(self, entry, data):
        p = cl.cache_path(entry, self.archive)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'wb') as f:
            f.write(data)
        return p


class ManifestReads(Scratch):
    def test_hit_in_git_is_checked_against_the_manifest(self):
        r = row()
        e, data = entry_for(r, [S3])
        self.git_copy(e, data)
        self.write_manifest(e)
        self.assertEqual(la.read_record(self.path(e)), r)
        self.assertEqual(la.read_text(self.path(e)), json.dumps(r))

    def test_hit_in_the_cache_when_git_does_not_have_it(self):
        r = row()
        e, data = entry_for(r, [S3, OCI])
        self.cache_copy(e, data)
        self.write_manifest(e)
        self.assertEqual(la.read_record(self.path(e)), r)
        self.assertEqual(cl.archived_keys(self.archive), {('B', 14, 1, 5)})
        self.assertEqual(la.iter_rows(self.main, self.archive).__next__(), r)

    def test_listers_name_a_record_that_is_not_here_without_opening_it(self):
        e, _ = entry_for(row(), [S3])
        self.write_manifest(e)
        self.assertEqual(cl.archived_keys(self.archive), {('B', 14, 1, 5)})
        self.assertEqual([os.path.normpath(p) for p in cl.archive_files(self.archive)], [os.path.normpath(self.path(e))])
        self.assertEqual(la.committed_keys(self.main, self.archive), {('B', 14, 1, 5)})

    def test_miss_raises_and_says_how_to_fetch(self):
        e, _ = entry_for(row(), [S3])
        self.write_manifest(e)
        with self.assertRaises(cl.StoreMissing) as cm:
            la.read_record(self.path(e))
        msg = str(cm.exception)
        self.assertIn('ledger_store.py fetch t14/B_14_d1_L5.json.gz', msg)
        self.assertIn(f'{e["bytes"]:,} bytes', msg)
        with self.assertRaises(cl.StoreError):       # the whole-ledger reader stops too; it does not skip the cell
            list(la.iter_rows(self.main, self.archive))

    def test_hash_mismatch_in_the_cache_raises(self):
        r = row()
        e, data = entry_for(r, [S3])
        self.cache_copy(e, data[:-1] + bytes([data[-1] ^ 1]))
        self.write_manifest(e)
        with self.assertRaises(cl.StoreError) as cm:
            la.read_record(self.path(e))
        self.assertIn('sha256', str(cm.exception))
        self.assertNotIsInstance(cm.exception, cl.StoreMissing)

    def test_wrong_size_in_the_cache_raises(self):
        e, data = entry_for(row(), [S3])
        self.cache_copy(e, data + b'x')
        self.write_manifest(e)
        with self.assertRaisesRegex(cl.StoreError, 'bytes'):
            la.read_record(self.path(e))

    def test_a_changed_git_file_is_caught_by_the_manifest(self):
        e, data = entry_for(row(), [S3])
        self.git_copy(e, la.encode(row(n=3)))        # different survivors, same name
        self.write_manifest(e)
        with self.assertRaisesRegex(cl.StoreError, 'the copy in git'):
            la.read_record(self.path(e))

    def test_a_wrong_line_sha256_raises_even_when_the_bytes_match(self):
        e, data = entry_for(row(), [S3])
        e['line_sha256'] = '0' * 64
        self.git_copy(e, data)
        self.write_manifest(e)
        with self.assertRaisesRegex(cl.StoreError, 'line_sha256'):
            la.read_record(self.path(e))

    def test_no_manifest_changes_nothing(self):
        e, data = entry_for(row())
        self.git_copy(e, data)
        self.assertEqual(cl.manifest_entries(self.archive), {})
        self.assertEqual(la.read_record(self.path(e)), row())
        with self.assertRaises(FileNotFoundError):    # not in git, not in a manifest: not a store problem
            la.read_record(os.path.join(self.archive, 't14', 'B_14_d1_L9.json.gz'))

    def test_a_bad_manifest_raises(self):
        os.makedirs(self.archive)
        for doc in ({'records': [{'file': 't14/B_14_d1_L5.json.gz'}]},
                    {'records': [dict(entry_for(row())[0], sha256='xyz')]},
                    {'records': [dict(entry_for(row())[0], stores=['somewhere'])]},
                    {'records': [dict(entry_for(row())[0], file='t14/notacell.json.gz')]}, {'nothing': 1}):
            with open(os.path.join(self.archive, cl.MANIFEST), 'w') as f:
                json.dump(doc, f)
            with self.assertRaises(ValueError, msg=doc):
                cl.archived_keys(self.archive)

    def test_a_reference_only_record_in_the_manifest_is_not_counted(self):
        e, data = entry_for(row(), [S3])
        self.write_manifest(e)
        with open(os.path.join(self.archive, cl.REFERENCE_LIST), 'w') as f:
            json.dump({'files': [{'file': e['file'], 'line_sha256': e['line_sha256'], 'date': 'd', 'decided_by': 'x',
                                  'reason': 'r'}]}, f)
        self.assertEqual(cl.archived_keys(self.archive), set())
        self.assertEqual([os.path.normpath(p) for p in cl.reference_files(self.archive)], [os.path.normpath(self.path(e))])

    def test_the_cache_is_not_read_as_a_git_file(self):
        e, data = entry_for(row())
        self.cache_copy(e, data)                     # a fetched copy, but no manifest entry and no git file
        self.assertEqual(cl.archived_keys(self.archive), set())

    def test_repo_manifest_matches_the_committed_files(self):
        repo_archive = os.path.join(PIPE, 'ledger')
        ents = cl.manifest_entries(repo_archive)
        self.assertIn(os.path.normpath(os.path.join(repo_archive, 't14', 'B_14_d1_L5.json.gz')), ents)
        for p, e in ents.items():
            self.assertTrue(os.path.exists(p), p)    # nothing is deleted from git in this change
            self.assertEqual(cl.sha256_file(p), e['sha256'], p)
            self.assertEqual(e['key'], 'ledger/' + e['file'])
        refs = cl.reference_entries(repo_archive)
        for p, ref in refs.items():
            self.assertEqual(ents[p]['line_sha256'], ref['line_sha256'])      # B14.1.5 keeps one decision


class Fake:
    """A store in a dict; nothing here touches a network."""
    def __init__(self, objects=None, fail=None):
        self.objects, self.fail, self.calls = dict(objects or {}), fail, []

    def head(self, key):
        self.calls.append(('head', key))
        return len(self.objects[key])

    def get(self, key, dest):
        self.calls.append(('get', key))
        if self.fail:
            raise self.fail
        with open(dest, 'wb') as f:
            f.write(self.objects[key])

    def put(self, key, src):
        self.calls.append(('put', key))
        if key in self.objects:
            raise RuntimeError('exists ' + SECRET_BUCKET)
        with open(src, 'rb') as f:
            self.objects[key] = f.read()


class FetchTool(Scratch):
    def setUp(self):
        super().setUp()
        self.r = row()
        self.e, self.data = entry_for(self.r, [S3])
        self.write_manifest(self.e)
        self.fake = Fake({self.e['key']: self.data})
        self.old = dict(ledger_store.BACKENDS)
        ledger_store.BACKENDS[S3] = lambda settings: self.fake
        self.lines = []

    def tearDown(self):
        ledger_store.BACKENDS.clear()
        ledger_store.BACKENDS.update(self.old)
        super().tearDown()

    def fetch(self, files=None, **kw):
        return ledger_store.fetch(files or [self.e['file']], self.archive, settings={}, out=self.lines.append, **kw)

    def test_fetch_downloads_verifies_and_the_reader_then_works(self):
        self.assertEqual(self.fetch(), 0)
        self.assertEqual(la.read_record(self.path(self.e)), self.r)
        text = '\n'.join(self.lines)
        self.assertIn(f'{self.e["bytes"]:,} bytes', text)
        self.assertLess(text.index('total to download'), text.index('fetched and verified'))   # size comes first
        self.assertEqual(self.fetch(), 0)                                  # second time: already cached
        self.assertEqual([c for c in self.fake.calls if c[0] == 'get'], [('get', self.e['key'])])

    def test_a_wrong_download_is_discarded(self):
        self.fake.objects[self.e['key']] = self.data[:-1] + bytes([self.data[-1] ^ 1])
        self.assertEqual(self.fetch(), 1)
        self.assertIn('Discarded', '\n'.join(self.lines))
        self.assertFalse(os.path.exists(cl.cache_path(self.e, self.archive)))
        self.assertFalse(os.path.exists(cl.cache_path(self.e, self.archive) + '.part'))

    def test_dry_run_downloads_nothing_and_needs_no_access(self):
        self.assertEqual(self.fetch(dry_run=True), 0)
        self.assertEqual(self.fake.calls, [])
        self.assertIn('total to download', '\n'.join(self.lines))

    def test_a_big_download_needs_yes(self):
        big = dict(self.e, bytes=300 * 1024 * 1024)
        self.write_manifest(big)
        self.assertEqual(self.fetch(), 1)
        self.assertIn('--yes', '\n'.join(self.lines))
        self.assertEqual(self.fake.calls, [])

    def test_a_store_that_does_not_hold_it_is_not_asked(self):
        self.write_manifest(dict(self.e, stores=[]))
        self.assertEqual(self.fetch(), 1)
        self.assertEqual(self.fake.calls, [])

    def test_an_unknown_file_fails(self):
        with self.assertRaises(KeyError):
            self.fetch(['t14/B_14_d1_L9.json.gz'])

    def test_a_failure_never_prints_the_bucket_name(self):
        self.fake.fail = RuntimeError('boom ' + SECRET_BUCKET)
        self.assertEqual(self.fetch(), 1)
        self.assertNotIn(SECRET_BUCKET, '\n'.join(self.lines))

    def test_without_settings_it_says_so_and_exits_2(self):
        ledger_store.BACKENDS[S3] = self.old[S3]
        empty = os.path.join(self.tmp, 'no_such_settings.env')
        err = []
        real = sys.stderr
        sys.stderr = type('W', (), {'write': lambda s, t: err.append(t), 'flush': lambda s: None})()
        try:
            rc = ledger_store.main(['--archive', self.archive, '--env-file', empty, 'fetch', '--yes', self.e['file']])
        finally:
            sys.stderr = real
        self.assertEqual(rc, 2)
        self.assertIn('no access', ''.join(err))

    def test_settings_come_from_the_private_file_or_the_environment(self):
        f = os.path.join(self.tmp, 's.env')
        with open(f, 'w') as h:
            h.write('# comment\nexport LEDGER_S3_BUCKET="abc"\nOTHER=1\n')
        self.assertEqual(ledger_store.load_settings(f, {}), {'LEDGER_S3_BUCKET': 'abc', 'OTHER': '1'})
        self.assertEqual(ledger_store.load_settings(f, {'LEDGER_S3_BUCKET': 'env'})['LEDGER_S3_BUCKET'], 'env')

    def test_head_compares_sizes_without_downloading(self):
        self.assertEqual(ledger_store.head([self.e['file']], self.archive, settings={}, out=self.lines.append), 0)
        self.fake.objects[self.e['key']] = b'short'
        self.assertEqual(ledger_store.head([self.e['file']], self.archive, settings={}, out=self.lines.append), 1)
        self.assertTrue(all(c[0] == 'head' for c in self.fake.calls))

    def test_put_uploads_once_adds_the_alias_and_never_overwrites(self):
        e2, d2 = entry_for(row(L=6), [])
        self.cache_copy(e2, d2)
        self.write_manifest(self.e, e2)
        self.fake.objects.pop(e2['key'], None)
        self.assertEqual(ledger_store.put([e2['file']], self.archive, settings={}, out=self.lines.append), 0)
        self.assertEqual(self.fake.objects[e2['key']], d2)
        self.assertEqual(cl.manifest_entries(self.archive)[os.path.normpath(self.path(e2))]['stores'], [S3])
        self.assertEqual(ledger_store.put([e2['file']], self.archive, settings={}, out=self.lines.append), 1)   # refused
        self.assertNotIn(SECRET_BUCKET, '\n'.join(self.lines))

    def test_status_is_offline(self):
        ledger_store.status(self.archive, out=self.lines.append)
        self.assertIn('NOT HERE', self.lines[0])
        self.assertEqual(self.fake.calls, [])


class Guards(Scratch):
    """checks/check_results.py and checks/certify_pin.py treat an entry like a committed file."""

    def test_in_git_is_checked_against_sha256_and_a_store_only_record_by_hash_only(self):
        e1, d1 = entry_for(row(L=5), [S3])
        e2, _ = entry_for(row(L=6), [S3])
        for e, d in ((e1, d1),):
            self.git_copy(e, d)
        for e in (e1, e2):
            os.makedirs(os.path.dirname(self.path(e)), exist_ok=True)
            open(self.path(e).replace('.json.gz', '.compact.json'), 'w').close()
        self.write_manifest(e1, e2)
        stats = {}
        problems, n = check_results.check_archive({}, self.archive, stats)
        self.assertEqual(problems, [])
        self.assertEqual((stats['in_git'], stats['cached'], stats['hash_only']), (1, 0, [e2['file']]))
        self.assertEqual(n, 2)

    def test_a_fetched_copy_is_opened_and_checked(self):
        e, d = entry_for(row(), [S3])
        self.cache_copy(e, d)
        self.write_manifest(e)
        stats = {}
        problems, _ = check_results.check_archive({}, self.archive, stats)
        self.assertEqual((problems, stats['cached'], stats['hash_only']), ([], 1, []))
        self.cache_copy(e, d[:-1] + bytes([d[-1] ^ 1]))
        problems, _ = check_results.check_archive({}, self.archive)
        self.assertTrue(any('sha256' in m for _, m in problems), problems)

    def test_git_bytes_that_do_not_match_the_manifest_fail(self):
        e, _ = entry_for(row(), [S3])
        self.git_copy(e, la.encode(row(n=3)))
        self.write_manifest(e)
        problems, _ = check_results.check_archive({}, self.archive)
        self.assertTrue(any('the copy in git' in m for _, m in problems), problems)

    def test_an_entry_that_is_nowhere_durable_fails(self):
        e, _ = entry_for(row(), [])                      # not in git, not uploaded
        self.write_manifest(e)
        problems, _ = check_results.check_archive({}, self.archive)
        self.assertTrue(any('neither in git nor uploaded' in m for _, m in problems), problems)
        e2, d2 = entry_for(row(L=6), [])                 # not uploaded but still in git: fine (t13 today)
        self.git_copy(e2, d2)
        self.write_manifest(e2)
        problems, _ = check_results.check_archive({}, self.archive)
        self.assertEqual(problems, [])

    def test_a_cell_in_the_manifest_and_the_main_file_fails(self):
        e, _ = entry_for(row(), [S3])
        self.write_manifest(e)
        problems, _ = check_results.check_archive({('B', 14, 1, 5): (1, row())}, self.archive)
        self.assertTrue(any('also in' in m for _, m in problems), problems)

    def test_entries_are_never_changed_or_removed_and_stores_only_grow(self):
        e, _ = entry_for(row(), [S3])
        base = json.dumps({'records': [e]})
        ok = json.dumps({'records': [dict(e, stores=[S3, OCI])]})
        self.assertEqual(check_results.manifest_vs_base(base, ok), [])
        self.assertEqual(check_results.manifest_vs_base(None, ok), [])
        self.assertEqual(check_results.manifest_vs_base(base, json.dumps({'records': []}))[0].split(' was ')[1][:7], 'removed')
        for field, value in (('sha256', '9' * 64), ('bytes', 1), ('line_sha256', '8' * 64), ('key', 'ledger/x')):
            got = check_results.manifest_vs_base(base, json.dumps({'records': [dict(e, **{field: value})]}))
            self.assertTrue(got and field in got[0], (field, got))
        got = check_results.manifest_vs_base(base, json.dumps({'records': [dict(e, stores=[])]}))
        self.assertIn('lost store', got[0])
        self.assertTrue(check_results.manifest_vs_base(base, None))            # manifest deleted

    def test_a_new_store_only_entry_gets_the_origin_rule(self):
        e, _ = entry_for(row(), [S3], origin={'v': 1, 'mode': 'test', 'run': 'not-approved'})
        self.write_manifest(e)
        added = check_results.new_manifest_rows(None, json.dumps({'records': [e]}), self.archive)
        self.assertEqual(list(added), [e['file']])
        key = cl.key_of_name(e['file'])
        problems = check_results.origin_problems({key: added[e['file']]}, [], {}, 'm')
        self.assertTrue(problems and 'not listed' in problems[0][2], problems)
        e2, d2 = entry_for(row(L=6), [S3])                 # in git: checked through the file, not here
        self.git_copy(e2, d2)
        self.assertEqual(check_results.new_manifest_rows(None, json.dumps({'records': [e2]}), self.archive), {})

    def test_the_pin_covers_entries_from_the_manifest_without_the_bytes(self):
        e, _ = entry_for(row(), [S3])
        self.write_manifest(e)
        recs = certify_pin.store_records(os.path.join(self.archive, cl.MANIFEST))
        self.assertEqual(recs, [{'path': 'muse-resume/pipeline/ledger/' + e['file'], 'sha256': e['sha256'],
                                 'line_sha256': e['line_sha256']}])


class AddToStore(Scratch):
    def add(self, r, **kw):
        src = os.path.join(self.tmp, 'in.json')
        with open(src, 'w') as f:
            json.dump(r, f)
        return la.add([src], self.main, self.archive, allow_no_origin=True, **kw)

    def test_default_still_writes_git_and_no_manifest(self):
        self.assertEqual(self.add(row()), 0)
        self.assertTrue(os.path.exists(os.path.join(self.archive, 't14', 'B_14_d1_L5.json.gz')))
        self.assertFalse(os.path.exists(os.path.join(self.archive, cl.MANIFEST)))

    def test_to_store_records_the_manifest_and_cache_not_git(self):
        r = row(origin={'v': 1, 'mode': 'proof', 'git_sha': 'abc', 'run': ''})
        self.assertEqual(self.add(r, to_store=True), 0)
        git_file = os.path.join(self.archive, 't14', 'B_14_d1_L5.json.gz')
        self.assertFalse(os.path.exists(git_file))
        (p, e), = cl.manifest_entries(self.archive).items()
        self.assertEqual(os.path.normpath(git_file), p)
        self.assertEqual(e['stores'], [])
        self.assertEqual(e['origin'], r['origin'])
        self.assertEqual(e['line_sha256'], hashlib.sha256(json.dumps(r).encode()).hexdigest())
        self.assertEqual(e['sha256'], hashlib.sha256(la.encode(r)).hexdigest())
        self.assertTrue(os.path.exists(cl.cache_path(e, self.archive)))
        self.assertTrue(os.path.exists(os.path.join(self.archive, 't14', 'B_14_d1_L5.compact.json')))   # summary stays in git
        self.assertEqual(la.read_record(git_file), r)
        self.assertEqual(cl.archived_keys(self.archive), {('B', 14, 1, 5)})
        self.assertEqual(self.add(r, to_store=True), 0)                    # again: already archived
        self.assertEqual(len(cl.manifest_entries(self.archive)), 1)
        self.assertEqual(self.add(row(n=3), to_store=True), 1)             # a different record never replaces it

    def test_ci_refuses_the_new_entry_until_it_is_uploaded(self):
        self.assertEqual(self.add(row(), to_store=True), 0)
        problems, _ = check_results.check_archive({}, self.archive)
        self.assertTrue(any('neither in git nor uploaded' in m for _, m in problems), problems)
        old = dict(ledger_store.BACKENDS)
        ledger_store.BACKENDS[S3] = lambda settings: Fake()
        try:
            self.assertEqual(ledger_store.put(['t14/B_14_d1_L5.json.gz'], self.archive, settings={}, out=lambda s: None), 0)
        finally:
            ledger_store.BACKENDS.clear()
            ledger_store.BACKENDS.update(old)
        problems, _ = check_results.check_archive({}, self.archive)
        self.assertEqual(problems, [])


if __name__ == '__main__':
    unittest.main()
