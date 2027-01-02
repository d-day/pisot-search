"""Checks for the switch-off comparison driver; no search is run."""
import unittest
from analysis.elbowroom_parity_job import normalized


class OutputNormalization(unittest.TestCase):
    def test_only_elapsed_is_ignored(self):
        self.assertEqual(normalized(b'nodes=5 elapsed=2 done\n'), b'nodes=5 done\n')
        self.assertNotEqual(normalized(b'nodes=5 elapsed=2\n'), normalized(b'nodes=6 elapsed=3\n'))


if __name__ == '__main__':
    unittest.main()
