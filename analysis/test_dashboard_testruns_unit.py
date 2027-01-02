"""Unit tests for the test-run merging helpers in docs/dashboard/testruns.js.

Run: python3 analysis/test_dashboard_testruns_unit.py
Runs the node assertions (docs/dashboard/testruns.test.js); skipped without node.
"""
import os
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_testruns_unit_helpers():
    if not shutil.which('node'):
        print('[skip] node unavailable; testruns unit tests skipped')
        return
    r = subprocess.run(['node', 'docs/dashboard/testruns.test.js'], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr + r.stdout)[-2000:]
    assert 'testruns unit checks passed' in r.stdout, r.stdout[-500:]
    print('[ok] testruns pure helpers pass their node unit tests')


if __name__ == '__main__':
    test_testruns_unit_helpers()
    print('all dashboard testruns unit checks passed')
