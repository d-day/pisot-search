"""checks/ledger_pin.py: the hash-pins for the full survivor and compact-summary checks.

Each pin must fail when any pinned blob moves, when the file set the full check reads
changes, and pass when nothing moved; and it must never read a row: the fake `git` below
only ever answers `ls-files -s`, so a check that tried to read file bytes would fail here.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ledger_pin as P  # noqa: E402


def ls_files(shas):
    return ''.join('100644 %s 0\t%s\n' % (sha, path) for path, sha in sorted(shas.items()))


class Fake:
    def __init__(self, shas):
        self.shas, self.calls = shas, []

    def __call__(self, *args):
        self.calls.append(args)
        return ls_files(self.shas)


SHAS = {'a/ledger.jsonl': 'a' * 40, 'b/cell.json.gz': 'b' * 40,
        'checks/check_survivors.py': 'c' * 40}


def pin_file(shas):
    f = tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8')
    json.dump({'inputs': [{'path': p, 'blob_sha': s} for p, s in sorted(shas.items())]}, f)
    f.close()
    return f.name


class Check(unittest.TestCase):
    def patched_paths(self, paths):
        old = P.pinned_paths
        P.pinned_paths = lambda name: list(paths)
        self.addCleanup(lambda: setattr(P, 'pinned_paths', old))

    def test_matching_blobs_pass_and_only_the_index_is_asked(self):
        self.patched_paths(sorted(SHAS))
        fake = Fake(SHAS)
        ok, problems = P.check('survivors', pin_file(SHAS), runner=fake)
        self.assertTrue(ok)
        self.assertEqual(problems, [])
        self.assertTrue(all(c[0][0] == 'ls-files' for c in fake.calls))

    def test_a_changed_blob_fails_and_names_the_path(self):
        self.patched_paths(sorted(SHAS))
        moved = dict(SHAS, **{'a/ledger.jsonl': 'd' * 40})
        ok, problems = P.check('survivors', pin_file(SHAS), runner=Fake(moved))
        self.assertFalse(ok)
        self.assertEqual(len(problems), 1)
        self.assertIn('a/ledger.jsonl', problems[0])

    def test_a_missing_blob_fails(self):
        self.patched_paths(sorted(SHAS))
        ok, problems = P.check('survivors', pin_file(SHAS),
                               runner=Fake({'a/ledger.jsonl': 'a' * 40}))
        self.assertFalse(ok)
        self.assertIn('b/cell.json.gz', problems[0])

    def test_a_new_ledger_file_fails_even_at_the_same_blobs(self):
        # A cell added without refreshing the pin must not slip through: the set of files
        # the full check reads is part of what the pin states.
        self.patched_paths(sorted(SHAS) + ['b/new_cell.json.gz'])
        ok, problems = P.check('survivors', pin_file(SHAS), runner=Fake(SHAS))
        self.assertFalse(ok)
        self.assertIn('b/new_cell.json.gz', problems[0])

    def test_the_committed_pins_match_this_tree(self):
        for name in sorted(P.CONFIGS):
            ok, problems = P.check(name)
            self.assertTrue(ok, (name, problems))


class Main(unittest.TestCase):
    def run_main(self, *argv, runner):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            rc = P.main(list(argv), runner=runner)
        return rc, buf.getvalue()

    def test_check_mode_reports_the_reverify_steps_on_mismatch(self):
        # main() takes no --pin (the pin path is per-name); point it at the temp pin instead.
        old = P.pinned_paths
        P.pinned_paths = lambda name: sorted(SHAS)
        saved = P.pin_path
        P.pin_path = lambda name: pin_file(SHAS)
        try:
            rc, out = self.run_main('survivors',
                                    runner=Fake(dict(SHAS, **{'a/ledger.jsonl': 'e' * 40})))
        finally:
            P.pinned_paths = old
            P.pin_path = saved
        self.assertEqual(rc, 1)
        self.assertIn('checks/check_survivors.py', out)
        self.assertIn('ledger_pin.py survivors --write', out)

    def test_write_then_check_round_trips(self):
        shas = dict(SHAS, **{'checks/ledger_pin.py': 'f' * 40})
        path = os.path.join(tempfile.mkdtemp(), 'pin.json')
        old = P.pinned_paths
        P.pinned_paths = lambda name: sorted(shas)
        saved = P.pin_path
        P.pin_path = lambda name: path
        try:
            rc, _ = self.run_main('survivors', '--write', runner=Fake(shas))
        finally:
            P.pinned_paths = old
            P.pin_path = saved
        self.assertEqual(rc, 0)
        with open(path, encoding='utf-8') as f:
            pin = json.load(f)
        self.assertEqual(pin['verifier']['command'], 'python3 checks/check_survivors.py')
        self.assertEqual(pin['verifier']['blob_sha'], 'c' * 40)
        old = P.pinned_paths
        P.pinned_paths = lambda name: sorted(shas)
        try:
            ok, _ = P.check('survivors', path, runner=Fake(shas))
        finally:
            P.pinned_paths = old
        self.assertTrue(ok)


if __name__ == '__main__':
    unittest.main()
