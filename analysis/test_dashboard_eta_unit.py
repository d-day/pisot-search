"""Unit tests for the Bench & ETA tab's pure helpers in docs/dashboard/eta.js.

Run: python3 analysis/test_dashboard_eta_unit.py
Runs the node assertions (docs/dashboard/eta.test.js); skipped without node.
"""
import os
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_eta_unit_helpers():
    if not shutil.which('node'):
        print('[skip] node unavailable; ETA unit tests skipped')
        return
    r = subprocess.run(['node', 'docs/dashboard/eta.test.js'], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr + r.stdout)[-2000:]
    assert 'eta unit checks passed' in r.stdout, r.stdout[-500:]
    print('[ok] ETA pure helpers pass their node unit tests')


if __name__ == '__main__':
    test_eta_unit_helpers()
    print('all dashboard ETA unit checks passed')
