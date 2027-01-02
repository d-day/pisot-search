"""Unit tests for the heat action playback in docs/dashboard/playback.js.

Run: python3 analysis/test_dashboard_playback_unit.py
Runs the node assertions (docs/dashboard/playback.test.js); skipped without node.
"""
import os
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_playback_unit_helpers():
    if not shutil.which('node'):
        print('[skip] node unavailable; playback unit tests skipped')
        return
    r = subprocess.run(['node', 'docs/dashboard/playback.test.js'], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr + r.stdout)[-2000:]
    assert 'playback unit checks passed' in r.stdout, r.stdout[-500:]
    print('[ok] playback pure helpers pass their node unit tests')


if __name__ == '__main__':
    test_playback_unit_helpers()
    print('all dashboard playback unit checks passed')
