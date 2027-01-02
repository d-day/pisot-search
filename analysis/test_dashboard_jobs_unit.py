"""Unit tests for the job timeline's pure helpers in docs/dashboard/jobs_timeline.js.

Run: python3 analysis/test_dashboard_jobs_unit.py
Runs the node assertions (docs/dashboard/jobs_timeline.test.js); skipped without node.
"""
import os
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_jobs_unit_helpers():
    if not shutil.which('node'):
        print('[skip] node unavailable; jobs unit tests skipped')
        return
    r = subprocess.run(['node', 'docs/dashboard/jobs_timeline.test.js'], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr + r.stdout)[-2000:]
    assert 'jobs unit checks passed' in r.stdout, r.stdout[-500:]
    print('[ok] jobs pure helpers pass their node unit tests')


if __name__ == '__main__':
    test_jobs_unit_helpers()
    print('all dashboard jobs unit checks passed')
