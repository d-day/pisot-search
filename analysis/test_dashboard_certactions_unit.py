"""Unit tests for the certificate/action helpers in docs/dashboard/certactions.js.

Run: python3 analysis/test_dashboard_certactions_unit.py
Runs the node assertions (docs/dashboard/certactions.test.js); skipped without node.
"""
import os
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_certactions_unit_helpers():
    if not shutil.which('node'):
        print('[skip] node unavailable; certactions unit tests skipped')
        return
    r = subprocess.run(['node', 'docs/dashboard/certactions.test.js'], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr + r.stdout)[-2000:]
    assert 'certactions unit checks passed' in r.stdout, r.stdout[-500:]
    print('[ok] certactions pure helpers pass their node unit tests')


if __name__ == '__main__':
    test_certactions_unit_helpers()
    print('all dashboard certactions unit checks passed')
