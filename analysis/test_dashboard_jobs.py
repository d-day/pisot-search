"""The recent jobs strip on the dashboard: what a finished job was for, after its live box is gone.

It reads one optional public file (status_jobs.json) and stays hidden without it. Closed, it is one faint line;
the page source has no `open` on it. It lists ended jobs (done, stopped) newest first, six at most, with the three
answers the job was started with, and escapes everything. Running and queued jobs are left to their live test box.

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
    job = {'id': id, 'state': state, 'work': 'program', 'kind': 'check', 'nodes': ['gcs-cent1'], 'cells_count': 0,
           'budget_usd': 0.3, 'started_ts': started, 'created_ts': started}
    if about is not None:
        job['about'] = about
    job.update(kw)
    return job


def _doc(*jobs):
    return {'v': 1, 'jobs': list(jobs), 'counts': {'on': 0, 'stopped': 0, 'done': len(jobs)}}


def _strip(doc):
    pages = tr.render({'now': NOW, 'jobsStatus': doc})
    return None if pages is None else pages[0]['recentJobs']


def test_hidden_without_the_file_or_without_ended_jobs():
    for doc in (None, {'jobs': 'no'}, _doc(), _doc(_job('still-going', state='on'))):
        s = _strip(doc)
        if s is None:
            return
        assert s['hidden'], (doc, s)
    print('[ok] jobs strip: hidden without the file, and with nothing ended')


def test_closed_in_the_page_source():
    with open(PAGE, encoding='utf-8') as f:
        html = f.read()
    tag, = re.findall(r'<details[^>]*id="recentJobs"[^>]*>', html)
    assert ' open' not in tag, tag
    # Closed it is plain text with no border, no background and no full-width bar.
    css, = re.findall(r'\.recent-jobs > summary \{([^}]*)\}', html)
    assert 'display:inline-block' in css and 'opacity:.5' in css, css
    print('[ok] jobs strip: closed by default, a faint inline line')


def test_lists_ended_jobs_newest_first_with_the_three_answers():
    s = _strip(_doc(_job('old-1', started=100), _job('new-1', started=300), _job('mid-1', started=200),
                    _job('run-1', state='on', started=999)))
    if s is None:
        return
    assert not s['hidden'] and s['sum'] == 'Recent jobs · 3', s
    ids = re.findall(r'class="rj-id">([^<]+)<', s['html'])
    assert ids == ['new-1', 'mid-1', 'old-1'], ids          # newest first, the running job is not listed
    for title, text in (('What is going on', ABOUT['what']), ('What we will learn', ABOUT['learn']),
                        ('Part of something larger?', ABOUT['series'])):
        assert f'<h4>{title}</h4><p>{text}</p>' in s['html'], (title, s['html'])
    assert 'gcs-cent1 · no cells · budget $0.30 · started' in s['html'], s['html']
    assert '3 of 3 ended jobs' in s['html'], s['html']
    print('[ok] jobs strip: ended jobs only, newest first, the three answers')


def test_state_chips_and_meta_wording():
    s = _strip(_doc(_job('a-1', started=3, nodes=['n1', 'n2', 'n3'], cells_count=8, budget_usd=4),
                    _job('b-1', state='stopped', started=2, nodes=[], cells_count=1, budget_usd=0)))
    if s is None:
        return
    assert 'rj-chip st-done">done<' in s['html'] and 'rj-chip st-stopped">stopped<' in s['html'], s['html']
    assert '3 nodes · 8 cells · budget $4.00' in s['html'], s['html']
    assert re.search(r'st-stopped">stopped</span><span>1 cell · started', s['html']), s['html']
    print('[ok] jobs strip: state chips, node and cell counts, no budget when none')


def test_shows_six_and_says_how_many_there_are():
    s = _strip(_doc(*[_job(f'job-{i}', started=1000 + i) for i in range(9)]))
    if s is None:
        return
    assert s['html'].count('class="rj"') == 6, s['html']
    assert s['sum'] == 'Recent jobs · 9' and '6 of 9 ended jobs' in s['html'], s
    assert 'job-8' in s['html'] and 'job-2' not in s['html'], s['html']
    print('[ok] jobs strip: six rows, the count of all ended jobs on the line')


def test_a_job_without_its_answers_says_so_and_nothing_is_trusted():
    evil = {'what': '<img src=x onerror=1>', 'learn': 'l', 'series': 's'}
    s = _strip(_doc(_job('plain-1', about=None, started=5), _job('evil-1', about=evil, started=4),
                    _job('bad id <b>', started=9), _job('long-1', about=dict(ABOUT, what='x' * 601), started=3)))
    if s is None:
        return
    assert 'Nobody wrote down what this run is for.' in s['html'], s['html']
    assert '<img' not in s['html'] and '&lt;img src=x onerror=1&gt;' in s['html'], s['html']
    assert 'bad id' not in s['html'], s['html']                      # an id the page would not accept is dropped
    assert s['html'].count('Nobody wrote down') == 2, s['html']      # missing answers, and answers over 600 characters
    print('[ok] jobs strip: missing answers are said, text is escaped, odd ids are dropped')


if __name__ == '__main__':
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
