"""The first poll can come as one reply from the relay, and falls back to the bucket file by file.

Run: python3 analysis/test_dashboard_snapshot.py

Also runs the relay's own tests (cluster/relay/test), which no other CI step does.
Skipped, and says so, where node is missing.
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
    HTML = f.read()
EARLY = re.search(r'<script id="earlyFeeds">(.*?)</script>', HTML, re.S).group(1)
SNAP = 'https://relay.test/snapshot'


def load(saved, relay):
    """The early script on a page that saved `saved`; `relay` is the JS body of the relay's answer to one request."""
    code = '''const store = %s, asked = [], window = {}, document = {hidden: false}, timers = [];
const localStorage = {getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = v; }, removeItem: k => { delete store[k]; }};
const setTimeout = fn => { timers.push(fn); };
const names = url => new URL(url).searchParams.get('f').split(',');
const reply = files => ({ok: true, json: async () => ({at: 1, files})});
const fetch = async url => { asked.push(url); if (url.startsWith('https://relay.test/')) { %s }
  return {ok: true, json: async () => 'bucket'}; };
%s
(async () => { const e = window.__earlyFeeds, got = {}, atOnce = asked.length;
for (const [u, p] of e.map) { const r = await p; got[u.split('/').pop()] = r.ok ? await r.json() : null; }
console.log(JSON.stringify({asked, atOnce, got, store, relayed: e.relayed, direct: e.direct})); })();''' % (json.dumps(saved), relay, EARLY)
    r = subprocess.run(['node', '-'], input=code.encode(), capture_output=True, timeout=30)
    assert r.returncode == 0, r.stderr.decode()[-2000:]
    return json.loads(r.stdout)


ALL = "return reply(Object.fromEntries(names(url).map(n => [n, 'relay'])));"


def test_one_request_brings_every_status_file():
    d = load({'pisot.snapshot': SNAP}, ALL)
    assert d['atOnce'] == len(d['asked']) == 4 and sum(u.startswith(SNAP) for u in d['asked']) == 1, d['asked']
    status = {n for n in d['got'] if n.startswith('status_')}
    assert 'status_jobs.json' in status and {d['got'][n] for n in status} == {'relay'} and d['relayed'] == len(status) == 17, d
    print('[ok] snapshot: one relay request brings all 17 status files, the job list with them')


def test_an_unknown_relay_changes_nothing():
    for saved in ({}, {'pisot.snapshot': 'javascript:x'}, {'pisot.snapshot': 'https://relay.test/other'}):
        d = load(saved, ALL)
        assert len(d['asked']) == 20 and set(d['got'].values()) == {'bucket'}, d
    print('[ok] snapshot: without a known relay the page asks the bucket, as before')


def test_a_relay_that_fails_falls_back_and_is_forgotten():
    for bad in ("throw new Error('offline');", 'return {ok: false, status: 404};', "return {ok: true, json: async () => { throw new Error('cut'); }};"):
        d = load({'pisot.snapshot': SNAP}, bad)
        assert set(d['got'].values()) == {'bucket'} and d['direct'] == 17 and d['store'] == {}, d
    d = load({'pisot.snapshot': SNAP}, 'setImmediate(() => timers[0]()); return new Promise(() => {});')
    assert set(d['got'].values()) == {'bucket'} and d['store'], 'a slow relay is not waited for, but is tried again next time'
    print('[ok] snapshot: a broken or slow relay falls back to the bucket')


def test_a_file_the_relay_lacks_comes_from_the_bucket():
    d = load({'pisot.snapshot': SNAP}, "return reply({...Object.fromEntries(names(url).slice(2).map(n => [n, 'relay'])), [names(url)[0]]: null});")
    status = [v for n, v in d['got'].items() if n.startswith('status_')]
    assert (status.count(None), status.count('bucket'), status.count('relay')) == (1, 1, 15), d
    print('[ok] snapshot: a file left out is asked for directly; a missing one is not asked for twice')


def test_only_files_of_our_bucket_go_through_the_relay():
    code = EARLY.replace('if (document.hidden) return;', 'early.start(["https://other.test/status_x.json"]); return;')
    r = subprocess.run(['node', '-'], capture_output=True, timeout=30, input=('''const asked = [], window = {}, document = {};
const localStorage = {getItem: () => '%s'}; const fetch = async u => { asked.push(u); return {}; };
%s; console.log(JSON.stringify(asked));''' % (SNAP, code)).encode())
    assert json.loads(r.stdout) == ['https://other.test/status_x.json'], (r.stdout, r.stderr)
    print('[ok] snapshot: a feed named in the address bar is never replaced by ours')


def test_later_polls_ask_the_relay_only_when_it_helps():
    with open(os.path.join(REPO, 'docs', 'dashboard', 'feeds.js'), encoding='utf-8') as f:
        shipped = HTML + f.read()  # askRelay moved out; the page loads both
    a = shipped.index('function askRelay')
    code = shipped[a:shipped.index('async function fetchOpt', a)]
    r = subprocess.run(['node', '-'], capture_output=True, timeout=30, input=("""const JOBS_POLL_MS = 60000, JOBS_STATUS = 'jobs', out = [];
let drawn, resuming, jobsAt, known = true, got;
globalThis.__earlyFeeds = {map: new Map([['a', 1]]), relay: () => known ? 'r' : '', start: u => { got = u; }};
%s
for (const [d, r, due, k] of [[false, false, true, true], [true, false, false, true], [true, false, true, true], [true, true, false, true], [true, true, true, false]]) {
  drawn = d; resuming = r; jobsAt = due ? 0 : Date.now(); known = k; got = null; askRelay(['a', 'b']); out.push(got); }
console.log(JSON.stringify(out));""" % code).encode())
    assert r.returncode == 0, r.stderr.decode()[-2000:]
    # first poll (already asked for), a plain poll, the job list due, back from the background, no relay known
    assert json.loads(r.stdout) == [None, None, ['jobs'], ['a', 'b'], None], r.stdout
    print('[ok] snapshot: later polls use the relay for the job list and for a return to the tab')


def test_the_relay_switches_it_on():
    shipped = HTML + open(os.path.join(REPO, 'docs', 'dashboard', 'bootloop.js'), encoding='utf-8').read()  # the relay socket moved out; the page loads both
    assert "pl.snapshot === true" in shipped and "'pisot.snapshot', url.replace(/^ws/, 'http').replace(/\\/ws$/, '/snapshot')" in shipped
    files = sorted(glob.glob(os.path.join(REPO, 'cluster', 'relay', 'test', '*.test.mjs')))
    assert any('snapshot' in f for f in files), files
    r = subprocess.run(['node', '--test', *files], capture_output=True, timeout=120)
    assert r.returncode == 0, r.stdout.decode(errors='replace')[-3000:]
    print('[ok] snapshot: the relay tests pass (%d files)' % len(files))


if __name__ == '__main__':
    if not shutil.which('node'):
        print('test_dashboard_snapshot: SKIPPED (node is not installed)')
        sys.exit(0)
    for name, fn in list(globals().items()):
        if name.startswith('test_'):
            fn()
    print('test_dashboard_snapshot: all passed')
