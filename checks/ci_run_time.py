#!/usr/bin/env python3
"""Whole-run CI time warning.

Reads one finished run of the `tests` workflow and says how long Drew waited for it and why.
It posts a note on the pull request (or on the commit, for a push to main) only when the run
took longer than its line: WARN_SEC for a pull request, WARN_SEC_FULL for a push to main and the
nightly and manual runs (they run every tier, so they are never as quick).  Test suites over their own warning line (`slow suite (>60s)`
from checks/run_parallel.py) are listed in that note, but alone they post nothing.
It never fails the run.

Standard library only; `gh` does the GitHub calls.  Run by .github/workflows/ci-run-time.yml.
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request

WARN_SEC = 200.0          # pull request run, from the first job queued to the last job finished
WARN_SEC_FULL = 320.0     # push to main, nightly and manual runs: every tier runs, and the runner cap queues jobs
CHECKOUT_STALL_SEC = 60.0  # one checkout step longer than this is a stall
QUEUE_SPREAD_SEC = 45.0    # first job start to last job start longer than this is runner queueing
SLOW_JOB_SEC = 90.0        # one job longer than this is a slow job

LIMITS_FILE = 'status_ci_limits.json'      # {"pr": seconds, "full": seconds}, a public object in the status bucket
LIMIT_RANGE = (60.0, 1800.0)        # seconds; a value outside this is refused, never clamped

SLOW_SUITE = re.compile(r'slow suite \(>(\d+(?:\.\d+)?)s\): (.+?) \((\d+(?:\.\d+)?)s\)')


def ts(s):
    return dt.datetime.fromisoformat(s.replace('Z', '+00:00'))


def mmss(sec):
    sec = int(round(sec))
    return '%d:%02d' % (sec // 60, sec % 60)


def slow_suites(log_text):
    """Suites that went over their own warning or error line, slowest first, one entry per suite."""
    found = {}
    for limit, label, secs in SLOW_SUITE.findall(log_text):
        found[label] = max(found.get(label, (0.0, 0.0))[0], float(secs)), float(limit)
    return sorted(((label, v[0], v[1]) for label, v in found.items()), key=lambda x: -x[1])


def line_for(run):
    """The whole-run warning line, in seconds, for this kind of run."""
    return WARN_SEC if run.get('event') == 'pull_request' else WARN_SEC_FULL


def parse_limits(text):
    """The two run lines from the text of status_ci_limits.json: {'pr': s, 'full': s}.
    Raises ValueError for anything that is not exactly those two numbers inside LIMIT_RANGE."""
    try:
        data = json.loads(text)
    except ValueError as e:
        raise ValueError('not valid JSON: %s' % e)
    if not isinstance(data, dict):
        raise ValueError('not a JSON object')
    out = {}
    for key in ('pr', 'full'):
        v = data.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ValueError('%r is missing or not a number' % key)
        if not LIMIT_RANGE[0] <= v <= LIMIT_RANGE[1]:
            raise ValueError('%r = %g is outside %g to %g seconds' % ((key, v) + LIMIT_RANGE))
        out[key] = float(v)
    return out


def fetch_url(url, timeout=15):
    """The text at `url`; RuntimeError on any failure (404 included)."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.read().decode('utf-8')
    except Exception as e:
        raise RuntimeError('%s: %s' % (url.split('?')[0].rsplit('/', 1)[-1], e))


def data_limits(url, reader=None):
    """The run lines from the status_ci_limits.json object at `url`, or the constants above.
    A missing file, an unreadable one or a refused value falls back to the constants and says so."""
    defaults = {'pr': WARN_SEC, 'full': WARN_SEC_FULL}
    try:
        text = (reader or fetch_url)(url)
    except RuntimeError as e:
        print('::notice::no %s, using the built-in lines: %s' % (LIMITS_FILE, e))
        return defaults, 'built-in (no file)'
    try:
        got = parse_limits(text)
    except ValueError as e:
        print('::warning::%s refused, using the built-in lines: %s' % (LIMITS_FILE, e))
        return defaults, 'built-in (file refused)'
    return got, LIMITS_FILE


def analyse(run, jobs, log_text, warn_sec=None):
    """Numbers and a one-line cause for one finished run.  `run` and `jobs` are GitHub API objects.
    `warn_sec` overrides the line; by default it depends on the kind of run (line_for)."""
    if warn_sec is None:
        warn_sec = line_for(run)
    timed = [j for j in jobs if j.get('started_at') and j.get('completed_at')]
    out = {'wall': (ts(run['updated_at']) - ts(run['run_started_at'])).total_seconds(),
           'warn_sec': warn_sec, 'jobs': len(timed), 'suites': slow_suites(log_text)}
    out['longest_job'] = max(((j['name'], (ts(j['completed_at']) - ts(j['started_at'])).total_seconds())
                              for j in timed), key=lambda x: x[1], default=('none', 0.0))
    starts = sorted(ts(j['started_at']) for j in timed)
    out['start_spread'] = (starts[-1] - starts[0]).total_seconds() if starts else 0.0
    out['first_start_wait'] = (starts[0] - ts(run['run_started_at'])).total_seconds() if starts else 0.0
    checkouts = [(j['name'], (ts(s['completed_at']) - ts(s['started_at'])).total_seconds())
                 for j in timed for s in j.get('steps', [])
                 if 'checkout' in s['name'].lower() and s.get('started_at') and s.get('completed_at')]
    out['slowest_checkout'] = max(checkouts, key=lambda x: x[1], default=('none', 0.0))
    out['over'] = out['wall'] > warn_sec
    if out['slowest_checkout'][1] > CHECKOUT_STALL_SEC:
        out['cause'] = 'a checkout step stalled (%s took %s)' % (out['slowest_checkout'][0],
                                                               mmss(out['slowest_checkout'][1]))
    elif out['start_spread'] > QUEUE_SPREAD_SEC:
        out['cause'] = 'jobs waited for runners (the %d jobs started over %s)' % (out['jobs'], mmss(out['start_spread']))
    elif out['longest_job'][1] > SLOW_JOB_SEC:
        out['cause'] = 'one job was slow (%s took %s)' % (out['longest_job'][0], mmss(out['longest_job'][1]))
    elif out['over']:
        out['cause'] = 'no single cause: every job was fast and started promptly'
    else:
        out['cause'] = 'none'
    out['notify'] = out['over']      # a slow suite alone no longer posts a note: each note is an email
    return out


def render(a, run_id, url):
    """The note, as Markdown.  Starts with a marker so a repeat is easy to spot."""
    lines = ['<!-- ci-run-time:%s -->' % run_id]
    if a['over']:
        lines.append('CI took %s, over the %s warning line. Cause: %s.'
                     % (mmss(a['wall']), mmss(a['warn_sec']), a['cause']))
    else:
        lines.append('CI took %s, inside the %s line, but a test suite went over its own warning line.'
                     % (mmss(a['wall']), mmss(a['warn_sec'])))
    lines += ['',
              '- `wall`: %s (line %s)' % (mmss(a['wall']), mmss(a['warn_sec'])),
              '- `longest job`: %s, %s' % (a['longest_job'][0], mmss(a['longest_job'][1])),
              '- `job start spread`: %s' % mmss(a['start_spread']),
              '- `slowest checkout`: %s, %s' % (a['slowest_checkout'][0], mmss(a['slowest_checkout'][1]))]
    for label, secs, limit in a['suites']:
        lines.append('- `slow suite`: `%s` took %.1f s (line %g s)' % (label, secs, limit))
    lines += ['', 'Run: %s' % url]
    return '\n'.join(lines) + '\n'


def gh(args, stdin=None):
    p = subprocess.run(['gh'] + args, capture_output=True, text=True, input=stdin, encoding='utf-8',
                       errors='replace')
    if p.returncode != 0:
        raise RuntimeError('gh %s failed: %s' % (' '.join(args[:3]), p.stderr.strip()[:300]))
    return p.stdout


def fetch(repo, run_id, runner=gh):
    run = json.loads(runner(['api', 'repos/%s/actions/runs/%s' % (repo, run_id)]))
    raw = runner(['api', '--paginate', 'repos/%s/actions/runs/%s/jobs' % (repo, run_id), '--jq', '.jobs[]|@json'])
    jobs = [json.loads(x) for x in raw.splitlines() if x.strip()]
    try:
        log = runner(['run', 'view', str(run_id), '--repo', repo, '--log'])
    except RuntimeError as e:        # a missing log must not hide the timing
        print('::notice::could not read the run log, slow suites not listed: %s' % e)
        log = ''
    return run, jobs, log


def post(repo, run, body, runner=gh):
    """Pull request: a comment on it.  Push to main: a comment on the commit.  Returns where it went."""
    with tempfile.NamedTemporaryFile('w', suffix='.md', delete=False, encoding='utf-8', newline='\n') as f:
        f.write(body)
        path = f.name
    try:
        prs = run.get('pull_requests') or []
        if run.get('event') == 'pull_request':
            if not prs:
                return 'no comment: the run lists no pull request'
            runner(['pr', 'comment', str(prs[0]['number']), '--repo', repo, '--body-file', path])
            return 'pull request #%s' % prs[0]['number']
        runner(['api', 'repos/%s/commits/%s/comments' % (repo, run['head_sha']), '-F', 'body=@' + path])
        return 'commit %s' % run['head_sha'][:8]
    finally:
        os.unlink(path)


def main(argv=None, runner=gh, reader=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--repo', required=True, help='owner/name')
    ap.add_argument('--run-id', required=True)
    ap.add_argument('--warn-sec', type=float, default=None,
                    help='whole-run line in seconds (default: %g for a pull request, %g otherwise)'
                    % (WARN_SEC, WARN_SEC_FULL))
    ap.add_argument('--limits-url', default=None,
                    help='read the run lines from the %s object at this URL (off by default; built-in lines if '
                    'it is missing or refused)' % LIMITS_FILE)
    ap.add_argument('--dry-run', action='store_true', help='print the note; post nothing')
    args = ap.parse_args(argv)
    run, jobs, log = fetch(args.repo, args.run_id, runner)
    if run.get('conclusion') == 'cancelled':
        print('run was cancelled (a newer push replaced it): nothing to report')
        return 0
    warn_sec, source = args.warn_sec, 'built-in'
    if warn_sec is None and args.limits_url:
        lines, source = data_limits(args.limits_url, reader)
        warn_sec = lines['pr'] if run.get('event') == 'pull_request' else lines['full']
    a = analyse(run, jobs, log, warn_sec)
    print('[ci-run-time] line %s, from %s' % (mmss(a['warn_sec']), 'flag' if args.warn_sec else source), flush=True)
    body = render(a, args.run_id, run.get('html_url', ''))
    print('[ci-run-time] wall %s, longest job %s %s, start spread %s, slowest checkout %s %s, slow suites %d, cause: %s'
          % (mmss(a['wall']), a['longest_job'][0], mmss(a['longest_job'][1]), mmss(a['start_spread']),
             a['slowest_checkout'][0], mmss(a['slowest_checkout'][1]), len(a['suites']), a['cause']), flush=True)
    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary, 'a', encoding='utf-8') as f:
            f.write(body)
    if not a['notify']:
        print('[ci-run-time] inside every line: no note posted')
        return 0
    first = body.splitlines()[1]
    print('::warning::%s' % first)
    if args.dry_run:
        print(body)
        return 0
    try:
        print('[ci-run-time] note posted on', post(args.repo, run, body, runner))
    except RuntimeError as e:         # a failed note must not turn a good run red
        print('::warning::could not post the note: %s' % e)
    return 0


if __name__ == '__main__':
    sys.exit(main())
