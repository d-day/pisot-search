"""Time each test of one file, and the part of it spent in time.sleep (checks/shorten_tests.py profile).

Runs the file the way `python -m unittest discover -s DIR -p FILE` does, in this process, with time.sleep
wrapped so that every sleep in this process (threads included) is counted.  Sleeps inside child processes
are not seen: their time shows up as waiting, which the pre-check treats as work that cannot be cut.

Usage: python checks/shorten_profile_runner.py DIR PATTERN OUT_JSON   (run from the repository root)
Writes {"ok", "tests_run", "total": {"wall", "cpu", "sleep"}, "tests": {test id: {"wall", "cpu", "sleep"}}}.
"""
import json
import os
import sys
import threading
import time
import unittest


def main(test_dir, pattern, out_path):
    sys.path.insert(0, os.getcwd())         # as `python -m unittest` does
    slept = [0.0]
    lock = threading.Lock()
    real_sleep = time.sleep

    def counting_sleep(secs):
        t0 = time.monotonic()
        try:
            real_sleep(secs)
        finally:
            with lock:
                slept[0] += time.monotonic() - t0

    time.sleep = counting_sleep             # before discovery, so `from time import sleep` gets it too
    rows = {}

    class Timed(unittest.TextTestResult):
        def startTest(self, test):
            self._t0 = (time.monotonic(), time.process_time(), slept[0])
            super().startTest(test)

        def stopTest(self, test):
            super().stopTest(test)
            w0, c0, s0 = self._t0
            wall = time.monotonic() - w0
            rows[test.id()] = {'wall': round(wall, 3), 'cpu': round(time.process_time() - c0, 3),
                               'sleep': round(min(slept[0] - s0, wall), 3)}

    w0, c0 = time.monotonic(), time.process_time()
    suite = unittest.defaultTestLoader.discover(test_dir, pattern=pattern)
    result = unittest.TextTestRunner(resultclass=Timed, verbosity=0, stream=sys.stderr).run(suite)
    wall = time.monotonic() - w0
    out = {'ok': result.wasSuccessful() and result.testsRun > 0, 'tests_run': result.testsRun,
           'total': {'wall': round(wall, 3), 'cpu': round(time.process_time() - c0, 3), 'sleep': round(min(slept[0], wall), 3)},
           'tests': rows}
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=1)
    return 0 if out['ok'] else 1


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:4]))
