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
    json.dump({'inputs': [{'path': p, 'blob_sha': s} for p, s in sorted(shas.items())]}, f)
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
