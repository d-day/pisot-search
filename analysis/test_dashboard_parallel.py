"""The first poll asks for every file at once, and its requests start at the top of the page.

Run: python3 analysis/test_dashboard_parallel.py

Why: the page is blank until its first poll lands (test_dashboard_hold.py). The poll used to wait for the job list, then
for the certified rows and costs, and only then ask for the node feeds: two wasted round trips on every load.
Skipped, and says so, where node is missing.
"""
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_test_runs as tr  # noqa: E402

with open(os.path.join(tr.REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
    HTML = f.read()
EARLY = re.search(r'<script id="earlyFeeds">(.*?)</script>', HTML, re.S).group(1)


def node(code):
    r = subprocess.run(['node', '-'], input=code.encode(), capture_output=True)
    assert r.returncode == 0, r.stderr.decode()[-2000:]
    return json.loads(r.stdout)


def first_poll():
    """Every URL the first poll asks for while no request has been answered yet."""
    hold = tr.render({'now': tr.NOW, 'hold': [
        {'op': 'net', 'v': True}, {'op': 'visible', 'now': tr.NOW + 100, 'v': True}, {'op': 'tick', 'now': tr.NOW + 200}]})[0]['hold']
    return hold[-1]['asked']


def early(hidden):
    return node('const window = {}, document = {hidden: %s}, asked = [];\n'
                'const fetch = (url, o) => { asked.push([url, o.cache]); return Promise.reject(new Error("offline")); };\n'
                '%s\nconsole.log(JSON.stringify(asked));' % (json.dumps(hidden), EARLY))


def test_nothing_waits_for_another_answer():
    asked = first_poll()
    for name in ('status_jobs', 'certified_rows', 'status_cost', 'disks', 'status_fleet', 'status_gcs_cent1', 'status_oci_big_1'):
        assert any(name in u for u in asked), '%s waits for another file: %s' % (name, asked)
    assert len(asked) == len(set(asked)), asked
    print('[ok] parallel: the first poll asks for all %d files before any answer' % len(asked))


def test_the_early_list_is_the_first_poll():
    got = early(False)
    assert sorted(u for u, _ in got) == sorted(first_poll()), 'earlyFeeds and pollFull() differ'
    assert {c for _, c in got} == {'no-cache'}, got
    assert early(True) == [], 'a tab opened in the background asks for nothing'
    assert HTML.index('id="earlyFeeds"') < HTML.index('<style>') and HTML.index('id="earlyFeeds"') < 2000, 'near the top'
    print('[ok] parallel: the early requests are exactly the first poll')


def test_an_early_answer_is_used_once_and_only_while_fresh():
    with open(os.path.join(tr.REPO, 'docs', 'dashboard', 'feeds.js'), encoding='utf-8') as f:
        shipped = HTML + f.read()  # the fetch block moved out; the page loads both
    a = shipped.index('const EARLY_MAX_MS')
    code = shipped[a:shipped.index('function mergeAwsFeeds', a)]
    got = node('''let now = 1000, net = 0; const Date = { now: () => now };
globalThis.fetch = async () => { net++; return { ok: true, json: async () => 'net' }; };
const ans = v => Promise.resolve({ ok: true, json: async () => v });
const bad = Promise.reject(new Error('offline')); bad.catch(() => {});
globalThis.__earlyFeeds = { at: 1000, map: new Map([['a', ans('early')], ['b', ans('early')], ['c', bad]]) };
%s
(async () => { const out = [await fetchOpt('a'), await fetchOpt('a'), await fetchOpt('c')]; now += 10001;
out.push(await fetchOpt('b')); delete globalThis.__earlyFeeds; out.push(await fetchOpt('b')); console.log(JSON.stringify([out, net])); })();''' % code)
    assert got == [['early', 'net', None, 'net', 'net'], 3], got
    print('[ok] parallel: an early answer is used once, a failed one reads as no answer, an old one is asked again')


if __name__ == '__main__':
    if not shutil.which('node'):
        print('test_dashboard_parallel: SKIPPED (node is not installed)')
        sys.exit(0)
    test_nothing_waits_for_another_answer()
    test_the_early_list_is_the_first_poll()
    test_an_early_answer_is_used_once_and_only_while_fresh()
    print('test_dashboard_parallel: all passed')
