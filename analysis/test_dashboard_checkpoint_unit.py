"""Unit tests for the checkpoint helpers in docs/dashboard/checkpoint.js.

Run: python3 analysis/test_dashboard_checkpoint_unit.py
Runs the node assertions (docs/dashboard/checkpoint.test.js); skipped without node.
"""
import os
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_checkpoint_unit_helpers():
    if not shutil.which('node'):
        print('[skip] node unavailable; checkpoint unit tests skipped')
        return
    r = subprocess.run(['node', 'docs/dashboard/checkpoint.test.js'], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr + r.stdout)[-2000:]
    assert 'checkpoint unit checks passed' in r.stdout, r.stdout[-500:]
    print('[ok] checkpoint pure helpers pass their node unit tests')


if __name__ == '__main__':
    test_checkpoint_unit_helpers()
    print('all dashboard checkpoint unit checks passed')
