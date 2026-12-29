#!/usr/bin/env python3
"""tollbooth: how long CI takes, and which limits it hit.

Reads the last finished runs of the `tests` workflow and writes `tollbooth.json`, the data behind
docs/tollbooth.html.  It reuses the numbers of checks/ci_run_time.py, so what it flags is what the
`ci-run-time` bot would flag.  Runs it has already seen are copied from the previous file, so only new
runs cost a log download.

The file goes to the orphan branch `tollbooth-data` (git data API: no checkout, one file, the branch
carries nothing else).  The page reads it from raw.githubusercontent.com.  It writes only when at least
--min-merges pull requests have merged since the previous file (10 by default).

Standard library only; `gh` does the GitHub calls.  Run by .github/workflows/tollbooth.yml after every `tests` run on main.
"""
import argparse
import base64
import datetime as dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ci_run_time as C  # noqa: E402

WORKFLOW = 'tests.yml'
BRANCH = 'tollbooth-data'
FILE = 'tollbooth.json'
RUNS = 30
VERSION = 1


def now_iso():
    return dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def limits():
    return {'pr': C.WARN_SEC, 'full': C.WARN_SEC_FULL, 'suite_warn': 60.0, 'slow_job': C.SLOW_JOB_SEC,
            'checkout_stall': C.CHECKOUT_STALL_SEC, 'queue_spread': C.QUEUE_SPREAD_SEC}


def finished_runs(repo, n, runner=C.gh):
    """The newest n finished runs of the tests workflow, not cancelled, newest first."""
    raw = runner(['api', 'repos/%s/actions/workflows/%s/runs?per_page=100&status=completed' % (repo, WORKFLOW)])
    runs = [r for r in json.loads(raw).get('workflow_runs', []) if r.get('conclusion') != 'cancelled']
    return runs[:n]


def tier_seconds(run, jobs):
    """Where the run's time went, in seconds, by tier (the first word of a job name).

    `wait` is the time before the first job started and `gap` is time when no job ran.  While several
    tiers run at once, each second is shared equally between them, so the parts add up to the run's time.
    """
    timed = [j for j in jobs if j.get('started_at') and j.get('completed_at')]
    if not timed:
        return {}
    spans = [(re.split(r'[ (]', j['name'])[0], C.ts(j['started_at']), C.ts(j['completed_at'])) for j in timed]
    begin = C.ts(run['run_started_at'])
    first = min(s[1] for s in spans)
    out = {'wait': max((first - begin).total_seconds(), 0.0), 'gap': 0.0}
    marks = sorted({s[1] for s in spans} | {s[2] for s in spans})
    for a, b in zip(marks, marks[1:]):
        active = {k for k, s, e in spans if s <= a and e >= b}
        if not active:
            out['gap'] += (b - a).total_seconds()
        for k in active:
            out[k] = out.get(k, 0.0) + (b - a).total_seconds() / len(active)
    return {k: round(v, 1) for k, v in out.items() if v > 0}


def record(run, jobs, log):
    """One row of the file: the bot's numbers for the run, plus what failed."""
    a = C.analyse(run, jobs, log)
    return {'id': run['id'], 'branch': run.get('head_branch') or '', 'event': run.get('event') or '',
            'conclusion': run.get('conclusion') or '', 'created': run.get('created_at') or '',
            'wall': round(a['wall'], 1), 'warn_sec': a['warn_sec'], 'jobs': a['jobs'],
            'longest_job_name': a['longest_job'][0], 'longest_job': round(a['longest_job'][1], 1),
            'start_spread': round(a['start_spread'], 1),
            'slowest_checkout': round(a['slowest_checkout'][1], 1),
            'suites': [[label, round(secs, 1), limit] for label, secs, limit in a['suites']],
            'failed_jobs': [j['name'] for j in jobs if j.get('conclusion') not in ('success', 'skipped', None)],
            'tiers': tier_seconds(run, jobs)}


def build(repo, prev, n=RUNS, runner=C.gh):
    """The whole file.  Rows already in `prev` are reused; only new runs are fetched."""
    have = {r['id']: r for r in (prev or {}).get('runs', [])}
    rows, fetched = [], 0
    for r in finished_runs(repo, n, runner):
        if r['id'] in have and 'tiers' in have[r['id']]:      # rows from before `tiers` existed are fetched again
            rows.append(have[r['id']])
            continue
        run, jobs, log = C.fetch(repo, r['id'], runner)
        rows.append(record(run, jobs, log))
        fetched += 1
    rows.sort(key=lambda x: x['created'])
    return {'v': VERSION, 'generated_at': now_iso(), 'limits': limits(), 'runs': rows}, fetched


def merges_since(repo, since_iso, runner=C.gh):
    """Pull requests merged into main after `since_iso`."""
    raw = runner(['pr', 'list', '--repo', repo, '--state', 'merged', '--base', 'main', '--limit', '100',
                  '--json', 'mergedAt'])
    return sum(1 for p in json.loads(raw) if (p.get('mergedAt') or '') > since_iso)


def fetch_prev(repo, runner=C.gh):
    """The file as last published, or None (no branch yet, or unreadable)."""
    try:
        raw = runner(['api', '-H', 'Accept: application/vnd.github.raw+json',
                      'repos/%s/contents/%s?ref=%s' % (repo, FILE, BRANCH)])
        data = json.loads(raw)
        return data if isinstance(data, dict) and data.get('runs') is not None else None
    except (RuntimeError, ValueError):
        return None


def publish(repo, text, runner=C.gh):
    """Commit `text` as the only file of the orphan branch.  Returns 'created' or 'updated'."""
    def call(method, path, body):
        return json.loads(runner(['api', '-X', method, 'repos/%s/git/%s' % (repo, path), '--input', '-'],
                                 stdin=json.dumps(body)))
    head = None
    try:
        head = json.loads(runner(['api', 'repos/%s/git/ref/heads/%s' % (repo, BRANCH)]))['object']['sha']
    except RuntimeError:
        pass          # no branch yet
    blob = call('POST', 'blobs', {'content': base64.b64encode(text.encode('utf-8')).decode('ascii'),
                                  'encoding': 'base64'})
    tree = call('POST', 'trees', {'tree': [{'path': FILE, 'mode': '100644', 'type': 'blob', 'sha': blob['sha']}]})
    commit = call('POST', 'commits', {'message': 'tollbooth: CI data of %s' % now_iso(), 'tree': tree['sha'],
                                      'parents': [head] if head else []})
    if head:
        call('PATCH', 'refs/heads/' + BRANCH, {'sha': commit['sha'], 'force': False})
        return 'updated'
    call('POST', 'refs', {'ref': 'refs/heads/' + BRANCH, 'sha': commit['sha']})
    return 'created'


def main(argv=None, runner=C.gh):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--repo', required=True, help='owner/name')
    ap.add_argument('--runs', type=int, default=RUNS)
    ap.add_argument('--min-merges', type=int, default=10,
                    help='write only when this many pull requests merged since the last file (0 = always)')
    ap.add_argument('--force', action='store_true', help='ignore --min-merges')
    ap.add_argument('--out', help='also write the file here')
    ap.add_argument('--dry-run', action='store_true', help='build the file; publish nothing')
    args = ap.parse_args(argv)
    prev = fetch_prev(args.repo, runner)
    if prev and not args.force and args.min_merges > 0:
        n = merges_since(args.repo, prev.get('generated_at', ''), runner)
        if n < args.min_merges:
            print('[tollbooth] %d pull request(s) merged since %s, fewer than %d: nothing to do'
                  % (n, prev.get('generated_at'), args.min_merges))
            return 0
    data, fetched = build(args.repo, prev, args.runs, runner)
    text = json.dumps(data, indent=1, sort_keys=True) + '\n'
    print('[tollbooth] %d runs (%d new), limits pr %gs / full %gs'
          % (len(data['runs']), fetched, C.WARN_SEC, C.WARN_SEC_FULL))
    if args.out:
        with open(args.out, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
    if args.dry_run:
        print('[tollbooth] dry run: not published')
        return 0
    print('[tollbooth] branch %s %s' % (BRANCH, publish(args.repo, text, runner)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
