"""Unit tests for the provider-pills helpers in docs/dashboard/pills.js.

Run: python3 analysis/test_dashboard_pills_unit.py
Runs the node assertions (docs/dashboard/pills.test.js); skipped without node.
"""
import os
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_pills_unit_helpers():
    if not shutil.which('node'):
        print('[skip] node unavailable; pills unit tests skipped')
        return
    r = subprocess.run(['node', 'docs/dashboard/pills.test.js'], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr + r.stdout)[-2000:]
    assert 'pills unit checks passed' in r.stdout, r.stdout[-500:]
    print('[ok] pills pure helpers pass their node unit tests')


if __name__ == '__main__':
    test_pills_unit_helpers()
    print('all dashboard pills unit checks passed')
