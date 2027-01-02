"""Unit tests for the DDB pill's pure helpers in docs/dashboard/ddb_cap.js.

Run: python3 analysis/test_dashboard_ddb_unit.py
Runs the node assertions (docs/dashboard/ddb_cap.test.js); skipped without node.
"""
import os
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_ddb_unit_helpers():
    if not shutil.which('node'):
        print('[skip] node unavailable; ddb unit tests skipped')
        return
    r = subprocess.run(['node', 'docs/dashboard/ddb_cap.test.js'], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr + r.stdout)[-2000:]
    assert 'ddb unit checks passed' in r.stdout, r.stdout[-500:]
    print('[ok] ddb pure helpers pass their node unit tests')


if __name__ == '__main__':
    test_ddb_unit_helpers()
    print('all dashboard ddb unit checks passed')
