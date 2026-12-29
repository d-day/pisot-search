"""A node that is about to power itself off says so, and the Nodes list believes it before the cloud does.

The watchdog asks the cloud for each node's `state` about every two minutes, so a node that has just powered
itself off can still read "running" for minutes. The node knows at once: its last upload before `poweroff`
carries `powering_off: true` (`watch_status.py --powering-off`, called by `run.sh` as `final_status powering-off`),
and the Nodes list then shows "powering off" with no CPU, cost or task.

Run: python3 analysis/test_dashboard_poweringoff.py

Three parts: the watcher writes the field only when asked; `run.sh` asks only on the paths that end in a
poweroff; the real docs/dashboard.html (in node, analysis/dashboard_page.js) honours it only where it should.
The last part is skipped, and says so, where node is missing.
"""
import json
import os
import re
import sys
import tempfile

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, 'muse-resume', 'pipeline'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.pop('PISOT_S3_QUEUE', None)

import watch_status as ws  # noqa: E402
from reconcile import Exclusions  # noqa: E402
import test_test_runs as tr  # noqa: E402
import test_dashboard_orchnode as on  # noqa: E402

NOW = on.NOW


# --- the watcher -----------------------------------------------------------

def _run_once(*extra):
    """One real `watch_status.py --once` with no upload; returns the local status file it wrote."""
    tmp = tempfile.mkdtemp()
    old = (ws.RESULTS, ws.CKPT_DIR, ws.live_caps)
    env_old = {k: os.environ.get(k) for k in ('PISOT_SHADOW_EGRESS', 'PISOT_SHADOW_LEDGER_PATH', 'PISOT_ACTION_FEED_STATE')}
    try:
        ws.RESULTS = os.path.join(tmp, 'results.jsonl')
        ws.CKPT_DIR = os.path.join(tmp, 'ckpt')
        os.makedirs(ws.CKPT_DIR)
        open(ws.RESULTS, 'w').close()
        ws.live_caps = Exclusions(None)
        ws._ledgers.clear()
        os.environ.update({'PISOT_SHADOW_EGRESS': '0', 'PISOT_SHADOW_LEDGER_PATH': os.path.join(tmp, 'shadow.jsonl'),
                           'PISOT_ACTION_FEED_STATE': os.path.join(tmp, 'af.json')})
        out = os.path.join(tmp, 'status_live.json')
        real_argv, sys.argv = sys.argv, ['watch_status.py', '--once', *extra, '--status-json', out,
                                         '--cost-state', os.path.join(tmp, 'cost.json')]
        try:
            ws.main()
        finally:
            sys.argv = real_argv
        with open(out) as f:
            return json.load(f)
    finally:
        ws.RESULTS, ws.CKPT_DIR, ws.live_caps = old
        for k, v in env_old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_the_watcher_marks_only_the_upload_it_is_asked_to():
    plain = _run_once()
    assert plain.get('powering_off') is None, plain.get('powering_off')
    marked = _run_once('--powering-off')
    assert marked['powering_off'] is True, marked.get('powering_off')
    assert 'powering_off' not in ws.PULSE_FIELDS, 'a one-off mark belongs to the full upload, not the 1 s pulse'
    print('[ok] watcher: powering_off is true on a --powering-off upload and empty on every other')


def test_the_watcher_publishes_the_grace_countdown_from_its_file():
    import time as _t
    sys.path.insert(0, os.path.join(REPO, 'cluster'))
    import grace_state
    tmp = tempfile.mkdtemp()
    path = os.path.join(tmp, 'grace_until')
    none = _run_once('--grace-file', path)                         # no file: not in grace
    assert none.get('grace_until') is None and none.get('grace_stay') is None, none
    until = int(_t.time()) + 40
    grace_state.write(path, until=until)
    g = _run_once('--grace-file', path)
    assert g['grace_until'] == until and g.get('grace_stay') is None, g
    grace_state.write(path, stay=True)
    s = _run_once('--grace-file', path)
    assert s.get('grace_until') is None and s['grace_stay'] is True, s
    grace_state.write(path, until=int(_t.time()) - 5)              # a leftover deadline is no grace period
    assert _run_once('--grace-file', path).get('grace_until') is None
    assert _run_once().get('grace_until') is None, 'no --grace-file: never in grace'
    assert 'grace_until' in ws.PULSE_FIELDS and 'grace_stay' in ws.PULSE_FIELDS, 'the countdown travels in the 1 s pulse'
    print('[ok] watcher: grace_until and grace_stay come from the countdown file, and from nothing else')


# --- run.sh ------------------------------------------------------------------

def _function(src, name):
    m = re.search(r'^%s\(\) \{.*?^\}' % re.escape(name), src, re.S | re.M)
    assert m, f'{name}() not found in run.sh'
    return m.group(0)


def test_run_sh_marks_the_paths_that_end_in_a_poweroff():
    with open(os.path.join(REPO, 'cluster', 'node', 'run.sh')) as f:
        src = f.read()
    assert '--powering-off' in _function(src, 'final_status'), 'final_status must pass the flag when asked'
    grace = _function(src, 'power_off_after_grace')
    assert grace.count('final_status powering-off') == 2, 'both the grace wait and the no-grace path mark the upload'
    assert not re.search(r'final_status(?! powering-off)', grace.replace('final_status()', '')), grace
    cap = src[src.index('budget cap reached'):]
    cap = cap[:cap.index('exit 75')]
    assert 'final_status powering-off' in cap and cap.index('final_status powering-off') < cap.index('sudo poweroff'), cap
    # Every other upload stays unmarked: a test ending or a watched program ending is not a poweroff.
    others = [ln for ln in src.splitlines() if 'final_status' in ln and 'final_status()' not in ln
              and 'powering-off' not in ln and not ln.lstrip().startswith('#')]
    assert others and all('powering-off' not in ln for ln in others), others
    print('[ok] run.sh: only the grace poweroff and the budget-cap poweroff send a marked last upload')


def test_run_sh_gives_the_countdown_file_to_the_writer_and_the_readers():
    with open(os.path.join(REPO, 'cluster', 'node', 'run.sh')) as f:
        src = f.read()
    assert re.search(r'^GRACE_FILE="\$DATA/grace_until"\nrm -f "\$GRACE_FILE"', src, re.M), 'a leftover file is removed at every start'
    assert '--grace-file "$GRACE_FILE"' in src, 'the status feed reads it'
    assert '--until-file "$GRACE_FILE"' in _function(src, 'power_off_after_grace'), 'wind_down.py writes it'
    assert 'GRACE_FILE' in _function(src, 'grace_fallback_wait'), 'the fallback wait still shows grace'
    print('[ok] run.sh: wind_down.py writes the countdown file and the status feed reads it')


# --- the page ----------------------------------------------------------------
# The compute rows of the orchestrator's list (analysis/test_dashboard_orchnode.py: aws-east1 stopped, parked;
# oci-e5-ad1 running) take their feeds from the provider feeds, keyed by the feed's own tag.

def _feed(host, age_s=5, **extra):
    f = on._micro_feed(age_s=age_s)
    f.update(host=host, vcpus=8, hourly_usd=0.14, cpu_pct=4.0)
    f.update(extra)
    return f


def _row(compute, name):
    parts = compute.split('<div class="orch-node-row">')
    mine = [p for p in parts if f'class="orch-name">{name}<' in p]
    assert len(mine) == 1, (name, compute)
    return mine[0]


def _render(**feeds):
    pages = tr.render({'now': NOW, 'orch': on._orch(), 'orchNode': on._micro_feed(), 'orchClick': 'expand', **feeds})
    return None if pages is None else on._own(pages[0])[0]


def test_the_page_believes_the_node_over_the_cloud():
    plain = _render(ora={'ORA-E5': _feed('oci-e5-ad1')})
    if plain is None:
        return
    off = _render(ora={'ORA-E5': _feed('oci-e5-ad1', powering_off=True)})
    row, row0 = _row(off, 'oci-e5-ad1'), _row(plain, 'oci-e5-ad1')
    assert 'powering off' not in row0 and ' running' in row0 and 'orch-cpu' in row0 and '$0.14/h' in row0, row0   # control
    assert 'powering off' in row and 'running' not in row, row
    for gone in ('orch-cpu', 'of 8c', '/h</span>', '>idle<', 'unmanaged', 'silent', 'feed '):
        assert gone not in row, (gone, row)
    no = _render(ora={'ORA-E5': _feed('oci-e5-ad1', powering_off=False)})
    assert 'powering off' not in _row(no, 'oci-e5-ad1'), 'only true counts'
    print('[ok] page: a feed that says powering_off turns "running" into "powering off" and drops CPU, cost and task')


def test_the_flag_is_not_trusted_when_it_cannot_be_current():
    # 20 minutes old: the machine has had time to stop, so the cloud's word (and the feed's age) stands.
    old = _render(ora={'ORA-E5': _feed('oci-e5-ad1', age_s=20 * 60, powering_off=True)})
    if old is None:
        return
    assert 'powering off' not in _row(old, 'oci-e5-ad1'), _row(old, 'oci-e5-ad1')
    # a node the cloud already calls stopped stays stopped, whatever its last feed said
    stopped = _render(aws={'AWS-E1': _feed('aws-east1', powering_off=True)})
    row = _row(stopped, 'aws-east1')
    assert 'powering off' not in row and ' stopped' in row, row
    print('[ok] page: a flag older than 15 minutes, or on a node the cloud calls stopped, is ignored')


def test_the_page_shows_the_grace_countdown():
    until = NOW // 1000 + 30
    plain = _render(ora={'ORA-E5': _feed('oci-e5-ad1')})
    if plain is None:
        return
    row = _row(_render(ora={'ORA-E5': _feed('oci-e5-ad1', grace_until=until)}), 'oci-e5-ad1')
    assert 'class="orch-grace"' in row and f'data-until="{until}"' in row and 'grace 0:30' in row, row
    assert ' running' not in row, 'grace replaces the bare "running"'
    assert 'orch-cpu' in row and '$0.14/h' in row, 'CPU and cost stay: the node is still up and billed'
    paused = _row(_render(ora={'ORA-E5': _feed('oci-e5-ad1', grace_stay=True)}), 'oci-e5-ad1')
    assert 'grace · paused' in paused and 'data-until' not in paused, paused
    over = _row(_render(ora={'ORA-E5': _feed('oci-e5-ad1', grace_until=NOW // 1000 - 5)}), 'oci-e5-ad1')
    assert 'orch-grace' not in over and ' running' in over, over           # a passed deadline is no grace
    old = _row(_render(ora={'ORA-E5': _feed('oci-e5-ad1', age_s=10 * 60, grace_until=until + 3600)}), 'oci-e5-ad1')
    assert 'orch-grace' not in old, old                                    # a silent feed says nothing about now
    off = _row(_render(ora={'ORA-E5': _feed('oci-e5-ad1', grace_until=until, powering_off=True)}), 'oci-e5-ad1')
    assert 'powering off' in off and 'orch-grace' not in off, off          # the last upload wins
    stopped = _row(_render(aws={'AWS-E1': _feed('aws-east1', grace_until=until)}), 'aws-east1')
    assert 'orch-grace' not in stopped and ' stopped' in stopped, stopped
    print('[ok] page: a node in grace reads "grace 0:30", paused or passed or silent ones do not, and powering off wins')


if __name__ == '__main__':
    test_the_watcher_marks_only_the_upload_it_is_asked_to()
    test_the_watcher_publishes_the_grace_countdown_from_its_file()
    test_run_sh_gives_the_countdown_file_to_the_writer_and_the_readers()
    test_the_page_shows_the_grace_countdown()
    test_run_sh_marks_the_paths_that_end_in_a_poweroff()
    test_the_page_believes_the_node_over_the_cloud()
    test_the_flag_is_not_trusted_when_it_cannot_be_current()
    print('all powering-off checks passed')
