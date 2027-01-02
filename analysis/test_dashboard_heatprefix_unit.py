"""Unit tests for the heat prefix helpers in docs/dashboard/heatprefix.js.

Run: python3 analysis/test_dashboard_heatprefix_unit.py
Runs the node assertions (docs/dashboard/heatprefix.test.js); skipped without node.
"""
import os
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_heatprefix_unit_helpers():
    if not shutil.which('node'):
        print('[skip] node unavailable; heatprefix unit tests skipped')
        return
    r = subprocess.run(['node', 'docs/dashboard/heatprefix.test.js'], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr + r.stdout)[-2000:]
    assert 'heatprefix unit checks passed' in r.stdout, r.stdout[-500:]
    print('[ok] heatprefix pure helpers pass their node unit tests')


if __name__ == '__main__':
    test_heatprefix_unit_helpers()
    print('all dashboard heatprefix unit checks passed')
