"""Unit tests for the feed fetching/merging helpers in docs/dashboard/feeds.js.

Run: python3 analysis/test_dashboard_feeds_unit.py
Runs the node assertions (docs/dashboard/feeds.test.js); skipped without node.
"""
import os
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_feeds_unit_helpers():
    if not shutil.which('node'):
        print('[skip] node unavailable; feeds unit tests skipped')
        return
    r = subprocess.run(['node', 'docs/dashboard/feeds.test.js'], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr + r.stdout)[-2000:]
    assert 'feeds unit checks passed' in r.stdout, r.stdout[-500:]
    print('[ok] feeds pure helpers pass their node unit tests')


if __name__ == '__main__':
    test_feeds_unit_helpers()
    print('all dashboard feeds unit checks passed')
