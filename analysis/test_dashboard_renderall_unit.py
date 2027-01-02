"""Unit tests for the conductor in docs/dashboard/renderall.js.

Run: python3 analysis/test_dashboard_renderall_unit.py
Runs the node assertions (docs/dashboard/renderall.test.js); skipped without node.
"""
import os
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_renderall_unit_helpers():
    if not shutil.which('node'):
        print('[skip] node unavailable; renderall unit tests skipped')
        return
    r = subprocess.run(['node', 'docs/dashboard/renderall.test.js'], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr + r.stdout)[-2000:]
    assert 'renderall unit checks passed' in r.stdout, r.stdout[-500:]
    print('[ok] renderall conductor passes its node unit tests')


if __name__ == '__main__':
    test_renderall_unit_helpers()
    print('all dashboard renderall unit checks passed')
