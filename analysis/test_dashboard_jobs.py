"""The job queue timeline beside THE GRID: queued first, running, then recent ended jobs.

It reads one optional public file (status_jobs.json). On desktop the Jobs button sits in the right-hand control cluster, left of
the piece-queue pills; on a phone it spans the width below them. It opens a floating panel over the grid. Queued means state "on" with no
active node; stopped jobs are parked, not queued. Recent rows keep the three answers a job was
started with, and everything is escaped.

Run: python3 analysis/test_dashboard_jobs.py

Renders the real docs/dashboard.html in node (analysis/dashboard_page.js).
Skipped, and says so, where node is missing.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_test_runs as tr  # noqa: E402

NOW = tr.NOW
PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'docs', 'dashboard.html')
ABOUT = {'what': 'Replays the cuts.', 'learn': 'Whether any prune is wrong.', 'series': 'Safety checks.'}


def _job(id, state='done', started=1798450584, about=ABOUT, **kw):
    job = {'id': id, 'state': state, 'work': 'program', 'kind': 'check', 'nodes': ['gcs-cent1'],
           'active_nodes': [], 'cells_count': 0, 'budget_usd': 0.3, 'priority': 0,
           'started_ts': started, 'created_ts': started}
    if about is not None:
        job['about'] = about
    job.update(kw)
    return job


def _doc(*jobs, **kw):
    doc = {'v': 1, 'jobs': list(jobs), 'updated_ts': NOW // 1000, 'stale_after_sec': 300,
           'counts': {'on': sum(j['state'] == 'on' for j in jobs),
                      'stopped': sum(j['state'] == 'stopped' for j in jobs),
                      'done': sum(j['state'] == 'done' for j in jobs), 'refused': 2}}
    doc.update(kw)
    return doc


def _panel(doc, click=True):
    pages = tr.render({'now': NOW, 'jobsStatus': doc, 'jobsClick': click})
    return None if pages is None else pages[0]['jobsTimeline']


def test_button_in_right_cluster_left_of_the_queues_and_panel_closed():
    with open(PAGE, encoding='utf-8') as f:
        html = f.read()
    head = html[html.index('<div class="heat-head">'):html.index('<div class="heat-legend">')]
    assert head.index('>THE GRID<') < head.index('id="jobsBtn"') < head.index('id="ddbCap"'), head
    assert 'Exclusion explorer' not in head, head
    assert 'class="jobs-panel hidden" id="jobsPanel"' in html
    s = _panel(_doc(_job('done-1')), click=False)
    if s is None:
        return
    assert s['hidden'] and s['expanded'] == 'false' and s['button'] == 'Jobs · 0 queued', s
    print('[ok] jobs timeline: button in right cluster, left of queues, panel closed')


def test_phone_button_counts_queued_running_done():
    pages = tr.render({'now': NOW, 'width': 390, 'jobsStatus': _doc(
        _job('queue-1', state='on'), _job('run-1', state='on', active_nodes=['gcs-cent1']),
        _job('done-1'), _job('done-2'))})
    if pages is None:
        return
    assert pages[0]['jobsTimeline']['button'] == 'Jobs · 1 queued · 1 running · 2 done', pages[0]['jobsTimeline']
    print('[ok] jobs timeline: phone button counts queued, running, done')


def test_without_the_file_the_panel_says_so():
    for doc in (None, {'jobs': 'no'}):
        s = _panel(doc)
        if s is None:
            return
        assert not s['hidden'] and s['expanded'] == 'true', s
        assert s['button'] == 'Jobs · — queued' and 'Job feed unavailable.' in s['html'], s
    print('[ok] jobs timeline: missing feed is said, not hidden')


def test_queued_running_recent_order_and_parked_not_queued():
    s = _panel(_doc(
        _job('old-1', started=100),
        _job('queue-2', state='on', started=NOW // 1000 - 7200, priority=1, nodes=['aws-west2'],
             t_min=14, t_max=14, proof=True, kind='', budget_usd=116),
        _job('parked-1', state='stopped', started=400),
        _job('run-1', state='on', started=NOW // 1000 - 600, priority=3,
             active_nodes=['gcs-cent1'], nodes=[]),
        _job('queue-1', state='on', started=NOW // 1000 - 3600, priority=5, nodes=[],
             cells_count=41, budget_usd=2),
        _job('new-1', started=300),
    ))
    if s is None:
        return
    assert s['button'] == 'Jobs · 2 queued' and '(1 running)' in s['buttonTitle'], s
    ids = re.findall(r'class="rj-id">([^<]+)<', s['html'])
    # Feed order for queued (the watchdog sorts by priority), then running, then recent newest first.
    assert ids == ['queue-2', 'queue-1', 'run-1', 'parked-1', 'new-1', 'old-1'], ids
    for text in ('#1 · P1', 'waiting for aws-west2', 't=14', 'budget $116.00', 'queued 2h',
                 '#2 · P5', 'waiting for a node', '41 cells', 'Running', 'on gcs-cent1',
                 'Recent', '2 done · 1 stopped · 2 refused'):
        assert text in s['html'], (text, s['html'])
    assert 'rj-chip proof">proof<' in s['html'], s['html']
    print('[ok] jobs timeline: queued, running, recent; stopped is parked')


def test_empty_queue_and_recent_answers():
    s = _panel(_doc(_job('done-1', started=300), _job('parked-1', state='stopped', started=200)))
    if s is None:
        return
    assert 'Nothing queued. 1 stopped job is parked, not queued.' in s['html'], s
    for title, text in (('What is going on', ABOUT['what']), ('What we will learn', ABOUT['learn']),
                        ('Part of something larger?', ABOUT['series'])):
        assert f'<h4>{title}</h4><p>{text}</p>' in s['html'], (title, s['html'])
    assert 'gcs-cent1 · budget $0.30 · started' in s['html'], s['html']
    print('[ok] jobs timeline: empty queue wording, recent answers kept')


def test_shows_six_recent_and_feed_staleness():
    jobs = [_job(f'job-{i}', started=1000 + i) for i in range(9)]
    s = _panel(_doc(*jobs, updated_ts=NOW // 1000 - 3600))
    if s is None:
        return
    assert s['html'].count('class="jobs-row"') == 6, s['html']
    assert 'job-8' in s['html'] and 'job-2' not in s['html'], s['html']
    assert 'feed 1h old · STALE' in s['html'], s['html']
    print('[ok] jobs timeline: six recent rows, stale feed labelled')


def test_a_job_without_its_answers_says_so_and_nothing_is_trusted():
    evil = {'what': '<img src=x onerror=1>', 'learn': 'l', 'series': 's'}
    s = _panel(_doc(_job('plain-1', about=None, started=5), _job('evil-1', about=evil, started=4),
                    _job('bad id <b>', started=9), _job('long-1', about=dict(ABOUT, what='x' * 601), started=3),
                    _job('queue-evil', state='on', nodes=['<b>node</b>'], started=2)))
    if s is None:
        return
    assert 'Nobody wrote down what this run is for.' in s['html'], s['html']
    assert '<img' not in s['html'] and '&lt;img src=x onerror=1&gt;' in s['html'], s['html']
    assert '<b>node</b>' not in s['html'] and '&lt;b&gt;node&lt;/b&gt;' in s['html'], s['html']
    assert 'bad id' not in s['html'], s['html']                      # an id the page would not accept is dropped
    assert s['html'].count('Nobody wrote down') == 2, s['html']      # missing answers, and answers over 600 characters
    print('[ok] jobs timeline: missing answers are said, text is escaped, odd ids are dropped')


if __name__ == '__main__':
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
