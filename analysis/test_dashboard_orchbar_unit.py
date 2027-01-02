"""Unit tests for the orchestrator bar in docs/dashboard/orchbar.js.

Run: python3 analysis/test_dashboard_orchbar_unit.py
Runs the node assertions (docs/dashboard/orchbar.test.js); skipped without node.
"""
import os
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_orchbar_unit_helpers():
    if not shutil.which('node'):
        print('[skip] node unavailable; orchbar unit tests skipped')
        return
    r = subprocess.run(['node', 'docs/dashboard/orchbar.test.js'], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr + r.stdout)[-2000:]
    assert 'orchbar unit checks passed' in r.stdout, r.stdout[-500:]
    print('[ok] orchbar pure helpers pass their node unit tests')


if __name__ == '__main__':
    test_orchbar_unit_helpers()
    print('all dashboard orchbar unit checks passed')
