"""Unit tests for the billing helpers in docs/dashboard/billing.js.

Run: python3 analysis/test_dashboard_billing_unit.py
Runs the node assertions (docs/dashboard/billing.test.js); skipped without node.
"""
import os
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_billing_unit_helpers():
    if not shutil.which('node'):
        print('[skip] node unavailable; billing unit tests skipped')
        return
    r = subprocess.run(['node', 'docs/dashboard/billing.test.js'], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr + r.stdout)[-2000:]
    assert 'billing unit checks passed' in r.stdout, r.stdout[-500:]
    print('[ok] billing pure helpers pass their node unit tests')


if __name__ == '__main__':
    test_billing_unit_helpers()
    print('all dashboard billing unit checks passed')
