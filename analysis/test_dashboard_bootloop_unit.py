"""Unit tests for the boot loop in docs/dashboard/bootloop.js.

Run: python3 analysis/test_dashboard_bootloop_unit.py
Runs the node assertions (docs/dashboard/bootloop.test.js); skipped without node.
"""
import os
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_bootloop_unit_helpers():
    if not shutil.which('node'):
        print('[skip] node unavailable; bootloop unit tests skipped')
        return
    r = subprocess.run(['node', 'docs/dashboard/bootloop.test.js'], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr + r.stdout)[-2000:]
    assert 'bootloop unit checks passed' in r.stdout, r.stdout[-500:]
    print('[ok] boot loop helpers pass their node unit tests')


if __name__ == '__main__':
    test_bootloop_unit_helpers()
    print('all dashboard bootloop unit checks passed')
