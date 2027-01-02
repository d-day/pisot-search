"""Checks for the switch-off comparison driver; no search is run."""
import hashlib
import unittest
from analysis import elbowroom_parity_job as P
from analysis.elbowroom_parity_job import normalized


class OutputNormalization(unittest.TestCase):
    def test_only_elapsed_is_ignored(self):
        self.assertEqual(normalized(b'nodes=5 elapsed=2 done\n'), b'nodes=5 done\n')
        self.assertNotEqual(normalized(b'nodes=5 elapsed=2\n'), normalized(b'nodes=6 elapsed=3\n'))


class BaselineSnapshot(unittest.TestCase):
    def test_vendored_bytes_match_pin(self):
        raw = (P.ROOT / P.BASELINE_FILE).read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), P.BASELINE_SHA256)


if __name__ == '__main__':
    unittest.main()
