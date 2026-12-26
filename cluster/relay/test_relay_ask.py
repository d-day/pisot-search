"""Runs the relay's offline "Ask Fable" tests (Node's built-in runner). Skipped, and says so, where node is missing.

    python3 -m unittest cluster.relay.test_relay_ask -v
"""
import os
import shutil
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


class AskTests(unittest.TestCase):
    def test_node_suites(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node unavailable; relay ask tests skipped')
        r = subprocess.run([node, '--test', 'test_ask.mjs', 'test_ask_route.mjs'], cwd=HERE,
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-1000:])


if __name__ == '__main__':
    unittest.main()
