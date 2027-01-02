"""Unit tests for the flex helpers in docs/dashboard/flex.js.

Run: python3 analysis/test_dashboard_flex_unit.py
Runs the node assertions (docs/dashboard/flex.test.js); skipped without node.
"""
import os
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_flex_unit_helpers():
    if not shutil.which('node'):
        print('[skip] node unavailable; flex unit tests skipped')
        return
    r = subprocess.run(['node', 'docs/dashboard/flex.test.js'], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr + r.stdout)[-2000:]
    assert 'flex unit checks passed' in r.stdout, r.stdout[-500:]
    print('[ok] flex pure helpers pass their node unit tests')


if __name__ == '__main__':
    test_flex_unit_helpers()
    print('all dashboard flex unit checks passed')
