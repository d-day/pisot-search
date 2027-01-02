"""Unit tests for the tutorial-button helpers in docs/dashboard/tour.js.

Run: python3 analysis/test_dashboard_tour_unit.py
Runs the node assertions (docs/dashboard/tour.test.js); skipped without node.
"""
import os
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_tour_unit_helpers():
    if not shutil.which('node'):
        print('[skip] node unavailable; tour unit tests skipped')
        return
    r = subprocess.run(['node', 'docs/dashboard/tour.test.js'], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr + r.stdout)[-2000:]
    assert 'tour unit checks passed' in r.stdout, r.stdout[-500:]
    print('[ok] tour pure helpers pass their node unit tests')


if __name__ == '__main__':
    test_tour_unit_helpers()
    print('all dashboard tour unit checks passed')
