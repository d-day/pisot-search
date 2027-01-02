"""Unit tests for the formatters in docs/dashboard/format.js.

Run: python3 analysis/test_dashboard_format_unit.py
Runs the node assertions (docs/dashboard/format.test.js); skipped without node.
"""
import os
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_format_unit_helpers():
    if not shutil.which('node'):
        print('[skip] node unavailable; format unit tests skipped')
        return
    r = subprocess.run(['node', 'docs/dashboard/format.test.js'], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr + r.stdout)[-2000:]
    assert 'format unit checks passed' in r.stdout, r.stdout[-500:]
    print('[ok] format pure helpers pass their node unit tests')


if __name__ == '__main__':
    test_format_unit_helpers()
    print('all dashboard format unit checks passed')
