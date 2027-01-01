"""checks/certify_pin.py: the ledger hash-pin (issue #823).

The pin must fail when any pinned blob moves, pass when none does, and never read a row:
the fake `git` below only ever answers `ls-files -s`, so a check that tried to read file
bytes would fail here.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import certify_pin as P  # noqa: E402


def ls_files(shas):
    return ''.join('100644 %s 0\t%s\n' % (sha, path) for path, sha in sorted(shas.items()))


class Fake:
    def __init__(self, shas):
        self.shas, self.calls = shas, []

    def __call__(self, *args):
        self.calls.append(args)
        return ls_files(self.shas)


SHAS = {'a/ledger.jsonl': 'a' * 40, 'b/recert.jsonl': 'b' * 40}


def pin_file(shas):
    f = tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8')
    json.dump({'inputs': [{'path': p, 'blob_sha': s} for p, s in sorted(shas.items())],
               'store_records': P.store_records()}, f)
    f.close()
    return f.name


class Check(unittest.TestCase):
    def test_matching_blobs_pass_and_only_the_index_is_asked(self):
        fake = Fake(SHAS)
        ok, problems = P.check(pin_file(SHAS), runner=fake)
        self.assertTrue(ok)
        self.assertEqual(problems, [])
        self.assertTrue(all(c[0][0] == 'ls-files' for c in fake.calls))

    def test_a_changed_blob_fails_and_names_the_path(self):
        ok, problems = P.check(pin_file(SHAS), runner=Fake(dict(SHAS, **{'a/ledger.jsonl': 'c' * 40})))
        self.assertFalse(ok)
        self.assertEqual(len(problems), 1)
        self.assertIn('a/ledger.jsonl', problems[0])

    def test_a_missing_blob_fails(self):
        ok, problems = P.check(pin_file(SHAS), runner=Fake({'a/ledger.jsonl': 'a' * 40}))
        self.assertFalse(ok)
        self.assertIn('b/recert.jsonl', problems[0])

    def test_the_committed_pin_matches_this_tree(self):
        ok, problems = P.check()
        self.assertTrue(ok, problems)


def manifest_file(records):
    path = os.path.join(tempfile.mkdtemp(), 'store_manifest.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({'records': records}, f)
    return path


def record(name, sha='1' * 64, line='2' * 64, stores=()):
    return {'file': 't14/' + name, 'key': 'ledger/t14/' + name, 'bytes': 5, 'sha256': sha, 'line_sha256': line,
            'stores': list(stores)}


WITH_VERIFIER = dict(SHAS, **{'cluster/certify_rows.py': 'd' * 40})


class StoreRecords(unittest.TestCase):
    """Manifest entries are pinned like committed files: by their sha256, in the pin itself."""

    def pin(self, records, shas=WITH_VERIFIER):
        m = manifest_file(records)
        path = os.path.join(tempfile.mkdtemp(), 'pin.json')
        old = P.pinned_paths
        P.pinned_paths = lambda: sorted(shas)
        try:
            P.write(path, runner=Fake(shas), manifest_path=m)
        finally:
            P.pinned_paths = old
        return path

    def test_unchanged_entries_pass_without_the_bytes(self):
        recs = [record('B_14_d1_L5.json.gz')]
        path = self.pin(recs)
        ok, problems = P.check(path, runner=Fake(WITH_VERIFIER), manifest_path=manifest_file(recs))
        self.assertTrue(ok, problems)

    def test_a_changed_entry_fails(self):
        path = self.pin([record('B_14_d1_L5.json.gz')])
        ok, problems = P.check(path, runner=Fake(WITH_VERIFIER), manifest_path=manifest_file([record('B_14_d1_L5.json.gz', sha='3' * 64)]))
        self.assertFalse(ok)
        self.assertIn('changed', problems[0])

    def test_a_removed_entry_fails(self):
        path = self.pin([record('B_14_d1_L5.json.gz'), record('B_14_d1_L6.json.gz')])
        ok, problems = P.check(path, runner=Fake(WITH_VERIFIER), manifest_path=manifest_file([record('B_14_d1_L6.json.gz')]))
        self.assertFalse(ok)
        self.assertIn('B_14_d1_L5.json.gz: store manifest entry removed', problems[0])

    def test_a_new_entry_needs_the_pin_refreshed(self):
        path = self.pin([record('B_14_d1_L5.json.gz')])
        ok, problems = P.check(path, runner=Fake(WITH_VERIFIER), manifest_path=manifest_file(
            [record('B_14_d1_L5.json.gz'), record('B_14_d1_L6.json.gz')]))
        self.assertFalse(ok)
        self.assertIn('not in the pin', problems[0])

    def test_a_store_alias_added_later_is_not_an_identity_change(self):
        # `stores` is outside the pinned identity, so uploading a record later does not break the pin
        path = self.pin([record('B_14_d1_L5.json.gz')])
        ok, problems = P.check(path, runner=Fake(WITH_VERIFIER), manifest_path=manifest_file(
            [record('B_14_d1_L5.json.gz', stores=['ledger-store-s3'])]))
        self.assertTrue(ok, problems)

    def test_no_manifest_means_no_records(self):
        self.assertEqual(P.store_records(os.path.join(tempfile.mkdtemp(), 'none.json')), [])


class Main(unittest.TestCase):
    def run_main(self, *argv, runner):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            rc = P.main(list(argv), runner=runner)
        return rc, buf.getvalue()

    def test_check_mode_reports_the_reverify_steps_on_mismatch(self):
        rc, out = self.run_main('--pin', pin_file(SHAS),
                                runner=Fake(dict(SHAS, **{'a/ledger.jsonl': 'c' * 40})))
        self.assertEqual(rc, 1)
        self.assertIn('cluster/certify_rows.py --check', out)
        self.assertIn('certify_pin.py --write', out)

    def test_write_then_check_round_trips(self):
        shas = dict(SHAS, **{'cluster/certify_rows.py': 'd' * 40})
        path = os.path.join(tempfile.mkdtemp(), 'pin.json')
        old = P.pinned_paths
        P.pinned_paths = lambda: sorted(shas)
        try:
            rc, _ = self.run_main('--write', '--pin', path, runner=Fake(shas))
        finally:
            P.pinned_paths = old
        self.assertEqual(rc, 0)
        with open(path, encoding='utf-8') as f:
            pin = json.load(f)
        self.assertEqual(pin['verifier']['command'], 'python3 cluster/certify_rows.py --check')
        self.assertEqual(pin['verifier']['blob_sha'], 'd' * 40)
        ok, _ = P.check(path, runner=Fake(shas))
        self.assertTrue(ok)


if __name__ == '__main__':
    unittest.main()
