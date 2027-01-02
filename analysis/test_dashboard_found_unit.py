"""Unit tests for the found-banner checks in docs/dashboard/found.js.

Run: python3 analysis/test_dashboard_found_unit.py
Runs the node assertions (docs/dashboard/found.test.js); skipped without node.
"""
import os
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_found_unit_helpers():
    if not shutil.which('node'):
        print('[skip] node unavailable; found unit tests skipped')
        return
    r = subprocess.run(['node', 'docs/dashboard/found.test.js'], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr + r.stdout)[-2000:]
    assert 'found unit checks passed' in r.stdout, r.stdout[-500:]
    print('[ok] found pure helpers pass their node unit tests')


if __name__ == '__main__':
    test_found_unit_helpers()
    print('all dashboard found unit checks passed')
