"""Unit tests for the test-run about popups in docs/dashboard/testabout.js.

Run: python3 analysis/test_dashboard_testabout_unit.py
Runs the node assertions (docs/dashboard/testabout.test.js); skipped without node.
"""
import os
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_testabout_unit_helpers():
    if not shutil.which('node'):
        print('[skip] node unavailable; testabout unit tests skipped')
        return
    r = subprocess.run(['node', 'docs/dashboard/testabout.test.js'], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr + r.stdout)[-2000:]
    assert 'testabout unit checks passed' in r.stdout, r.stdout[-500:]
    print('[ok] testabout popup helpers pass their node unit tests')


if __name__ == '__main__':
    test_testabout_unit_helpers()
    print('all dashboard testabout unit checks passed')
