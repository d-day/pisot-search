"""Unit tests for the capacity helpers in docs/dashboard/capmath.js.

Run: python3 analysis/test_dashboard_capmath_unit.py
Runs the node assertions (docs/dashboard/capmath.test.js); skipped without node.
"""
import os
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_capmath_unit_helpers():
    if not shutil.which('node'):
        print('[skip] node unavailable; capmath unit tests skipped')
        return
    r = subprocess.run(['node', 'docs/dashboard/capmath.test.js'], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr + r.stdout)[-2000:]
    assert 'capmath unit checks passed' in r.stdout, r.stdout[-500:]
    print('[ok] capmath pure helpers pass their node unit tests')


if __name__ == '__main__':
    test_capmath_unit_helpers()
    print('all dashboard capmath unit checks passed')
