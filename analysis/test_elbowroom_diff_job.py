"""M5 driver tests using fixtures only; no grid work."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from analysis import elbowroom_diff_job as D


def result(stdout=b'x', stderr=b'nodes=1 elapsed=2\n', status='complete', rc=0):
    return dict(stdout=stdout, stderr=stderr, status=status, returncode=rc)


class M5Tests(unittest.TestCase):
    def test_only_elapsed_is_ignored(self):
        self.assertEqual(D.classify(result(), result(stderr=b'nodes=1 elapsed=99\n')), 'match')
        self.assertEqual(D.classify(result(), result(stderr=b'nodes=2 elapsed=2\n')), 'different')
        self.assertEqual(D.classify(result(), result(stdout=b'y')), 'different')

    def test_failure_and_timeout_are_undecided_even_if_output_matches(self):
        for status in ('timeout', 'error'):
            self.assertEqual(D.classify(result(), result(status=status, rc=None)), 'undecided')
        with patch.object(D.subprocess, 'run', side_effect=subprocess.TimeoutExpired('enum', 1, output=b'partial')):
            got = D.run_one('enum', [], {}, 1)
        self.assertEqual((got['status'], got['stdout']), ('timeout', b'partial'))

    def test_staged_main_pinned_and_invalid_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / 'main.c'
            p.write_bytes(b'source')
            digest = hashlib.sha256(b'source').hexdigest()
            raw, meta = D.reference_bytes('main', p, 'a' * 40, digest)
            self.assertEqual((raw, meta['sha256']), (b'source', digest))
            with self.assertRaises(ValueError):
                D.reference_bytes('main', p, 'a' * 40, 'b' * 64)
            with self.assertRaises(ValueError):
                D.reference_bytes('main', p, 'main', digest)

    def test_base_pin(self):
        raw, meta = D.reference_bytes('base')
        self.assertEqual(D.sha(raw), meta['sha256'])

    def test_resume_cursor_is_not_success(self):
        completed = subprocess.CompletedProcess([], 0, b'', b'RESUME_CURSOR 1 2\n')
        with patch.object(D.subprocess, 'run', return_value=completed):
            self.assertEqual(D.run_one('enum', [], {}, 1)['status'], 'timeout')

    def test_dashboard_run_records_undecided_and_clears_switches(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cases = root / 'cases.json'
            cases.write_text(json.dumps([{'cell': ['B', 8, 1, 2], 'mode': 'B1', 'args': [8, 2]}]))
            calls = []

            def run(binary, args, env, timeout):
                calls.append(env)
                return result(status='timeout', rc=None) if len(calls) == 2 else result()

            compiled = subprocess.CompletedProcess([], 0, b'', b'')
            with patch.object(D.subprocess, 'run', return_value=compiled), patch.object(D, 'run_one', side_effect=run), \
                    patch.dict('os.environ', {'ENUM_Q_ELBOWROOM_MARGINS': '1', 'TZX_FOO': '1'}):
                rc = D.main([str(root / 'out'), '1', '--mode', 'm5', '--cases', str(cases),
                             '--reference', 'base', '--feed', str(root)])
            record = json.loads((root / 'out/0-comparison.json').read_text())
            self.assertEqual((rc, record['classification']), (1, 'undecided'))
            self.assertTrue(all('ENUM_Q_ELBOWROOM_MARGINS' not in e and 'TZX_FOO' not in e for e in calls))
            self.assertTrue((root / 'results.jsonl').exists())


if __name__ == '__main__':
    unittest.main()
