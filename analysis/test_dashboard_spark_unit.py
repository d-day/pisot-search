"""Unit tests for the sparkline's pure helpers in docs/dashboard/spark.js.

Run: python3 analysis/test_dashboard_spark_unit.py
Runs the node assertions (docs/dashboard/spark.test.js); skipped without node.
"""
import os
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_spark_unit_helpers():
    if not shutil.which('node'):
        print('[skip] node unavailable; spark unit tests skipped')
        return
    r = subprocess.run(['node', 'docs/dashboard/spark.test.js'], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr + r.stdout)[-2000:]
    assert 'spark unit checks passed' in r.stdout, r.stdout[-500:]
    print('[ok] spark pure helpers pass their node unit tests')


if __name__ == '__main__':
    test_spark_unit_helpers()
    print('all dashboard spark unit checks passed')
