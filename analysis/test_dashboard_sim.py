"""The dashboard simulator (docs/dashboard_sim.js) draws each kind of test run, and only when asked.

Run: python3 analysis/test_dashboard_sim.py

The simulator builds status feeds by hand. These checks keep them honest:
  * the cells are the ones the watcher enumerates, and the feed has the keys the watcher publishes;
  * each of the nine buttons draws the box its kind of run gets on the real page (the real
    docs/dashboard.html runs in node through analysis/dashboard_page.js), with and without a failure;
  * the page does nothing different without ?simulate, and the simulator reads no network;
  * the about texts pass the rules for a real run (cluster/run_about.py).
Skipped, and says so, where node is missing.
"""
import json
import os
import re
import shutil
import subprocess
import sys

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, 'muse-resume', 'pipeline'))
sys.path.insert(0, os.path.join(REPO, 'cluster'))
sys.path.insert(0, os.path.join(REPO, 'analysis'))

import run_about  # noqa: E402
import watch_status as ws  # noqa: E402

SIM = os.path.join(REPO, 'docs', 'dashboard_sim.js')
PAGE = os.path.join(REPO, 'docs', 'dashboard.html')
HARNESS = os.path.join(REPO, 'analysis', 'dashboard_page.js')
NOW = 1_800_000_000_000
ORDER = ['search', 'smoke', 'benchmark', 'verification', 'recheck', 'survivors', 'program', 'watched', 'post']


def node(js, *args, stdin=None):
    r = subprocess.run(['node', '-e', js, *args], input=stdin, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-1500:]
    return r.stdout


def sim_json(expr):
    return json.loads(node("const S = require(process.argv[1]); console.log(JSON.stringify(%s));" % expr,
                           SIM.replace('\\', '/')))


def test_cells_are_the_ones_the_watcher_enumerates():
    got = sim_json("[8, 9, 10, 11].map(t => S.cellsOf(t).map(c => [c.case, c.t, c.delta, c.L]))")
    for t, cells in zip((8, 9, 10, 11), got):
        def capped(case, t_, delta, L):
            return L > ws._l_cap(case, t_, delta, ws._degree_d(case, t_, delta))
        want = sorted(ws._expected_keys(t, capped))
        assert sorted(tuple(c) for c in cells) == want, 'cells of t=%d differ from watch_status._expected_keys' % t
    print('[ok] simulator: the cells of t=8..11 are the watcher\'s own')


def test_feed_has_the_keys_the_watcher_publishes():
    import test_test_runs as tr
    cells = tr._universe(10)
    with tr.ProofDir() as tmp:
        n = tr.Node(tmp, 'n1', cells)
        n.write_run(started_ts=NOW // 1000, kind='smoke', by='Drew', about=tr.ABOUT)
        n.finish(cells[0])
        n.working(cells[1])
        real = n.feed(NOW, current_nps=1.0, cum_usd=0.0, history=[], cpu_pct=1.0,
                      action_feed={'counts': {}, 'since_ts': 0, 'recent': []})
    feed = sim_json("(() => { const f = S.frame('smoke', 20, %d, {}); return f.gcp; })()" % NOW)
    missing = set(real) - set(feed)
    assert not missing, 'the simulated feed lacks keys the watcher publishes: %s' % sorted(missing)
    assert set(feed['test_run']) == set(real['test_run']), (
        sorted(set(feed['test_run']) ^ set(real['test_run'])))
    assert feed['active_tasks'], 'nothing active 20 s into a smoke run'
    assert set(feed['active_tasks'][0]) >= set(real['active_tasks'][0]), (
        sorted(set(real['active_tasks'][0]) - set(feed['active_tasks'][0])))
    assert set(feed['test_run']['rows'][0]) == set(real['test_run']['rows'][0])
    print('[ok] simulator: a feed has the keys, and a test run the fields, of the watcher\'s')


def test_events_are_actions_the_watcher_can_emit():
    frames = sim_json("S.ORDER.map(id => S.frame(id, 30, %d, {}))" % NOW)
    seen = set()
    for f in frames:
        for feed in [f['gcp']] + list(f['aws'].values()):
            if feed:
                seen |= set(feed['action_feed']['counts'])
                seen |= {e['action'] for e in feed['action_feed']['recent']}
    assert seen and seen <= set(ws.ACTION_NAMES), sorted(seen - set(ws.ACTION_NAMES))
    assert 'steal' not in seen, 'a steal needs a dead node, and no scenario kills one'
    print('[ok] simulator: events used: %s' % ', '.join(sorted(seen)))


def test_about_texts_pass_the_rules_for_a_real_run():
    abouts = sim_json("S.ORDER.map(id => [id, S.SCENARIOS[id].about])")
    for sid, about in abouts:
        assert not run_about.problems(about), (sid, run_about.problems(about))
    assert len({a['what'] for _, a in abouts}) == len(abouts), 'two scenarios share a "what" text'
    print('[ok] simulator: every about text passes cluster/run_about.py')


def test_nine_buttons_in_the_order_of_the_kinds():
    assert sim_json("S.ORDER") == ORDER
    assert sim_json("S.ORDER.map(id => S.SCENARIOS[id].label)") == [
        'Search', 'Smoke', 'Benchmark', 'Verification', 'Recheck', 'Survivors', 'Program', 'Watched', 'Self-test']
    print('[ok] simulator: nine buttons')


def render(id, fail, fractions):
    """Page boxes for a scenario at the given fractions of its length (and 1.0+ for after the end)."""
    steps_js = r"""
const S = require(process.argv[1]); const id = process.argv[2], fail = process.argv[3] === '1', now = %d;
const fr = JSON.parse(process.argv[4]); const total = S.frame(id, 0, now, { fail }).meta.total / S.frame(id, 0, now, { fail }).meta.speed;
console.log(JSON.stringify(fr.map(f => { const el = total * f, fm = S.frame(id, el, now + el * 1000, { fail });
  return { now: now + el * 1000, gcp: fm.gcp, aws: fm.aws, local: null, orch: fm.orch }; })));
""" % NOW
    steps = json.loads(node(steps_js, SIM.replace('\\', '/'), id, '1' if fail else '0', json.dumps(fractions)))
    with open(PAGE, encoding='utf-8') as f:
        html = f.read()
    with open(HARNESS, encoding='utf-8') as f:
        harness = f.read()
    out = node(harness, stdin=json.dumps({'html': html, 'steps': steps}))
    return [json.loads(line) for line in out.splitlines()]


def box_text(page):
    assert len(page['boxes']) == 1, 'expected one test box, got %d' % len(page['boxes'])
    h = page['boxes'][0]['html']
    stages = re.findall(r'<div class="stage([^"]*)">([^<]*)<b>(.*?)</b><em>(.*?)</em>', h)
    return h, {name: (big, small, cls.strip()) for cls, name, big, small in stages}


def test_each_button_draws_its_kind_of_run():
    if not shutil.which('node'):
        print('[skip] node missing; the buttons were not drawn')
        return
    expect = {
        'search': ('Test', 'Testing Checkpoints'), 'smoke': ('Smoke', 'Testing Checkpoints'),
        'benchmark': ('Benchmark', 'Testing Checkpoints'), 'verification': ('Verification', 'Testing Checkpoints'),
        'recheck': ('Verification', 'Testing Checkpoints'), 'survivors': ('Verification', 'Testing Checkpoints'),
        'program': ('Program', 'Program run'), 'watched': ('Watched', 'Watched program'),
        'post': ('Fast self-test', 'Testing Checkpoints'),
    }
    for sid in ORDER:
        kind, title = expect[sid]
        for fail in (False, True):
            pages = render(sid, fail, [0.3, 0.7, 1.05])
            for page in pages:
                h, _ = box_text(page)
                assert title in h and 'class="kind">%s<' % kind in h, (sid, title, kind)
                assert re.search(r'sim-[a-z0-9-]+</span>', h), 'the run id says it is simulated'
                assert page['orch']['cls'] == ['live'], (sid, page['orch'])
            # Mid-run something is working, at the end nothing is.
            assert pages[0]['boxes'][0]['tasks'] or sid in ('watched',), (sid, 'no task 30% in')
            assert not pages[2]['boxes'][0]['tasks'], (sid, 'a task still active after the end')
    print('[ok] simulator: all nine buttons draw their box, with and without a failure')


def test_the_stages_say_what_the_kind_says():
    if not shutil.which('node'):
        print('[skip] node missing')
        return
    # Recheck: passes, or FAILED with uncovered claims.
    ok = box_text(render('recheck', False, [1.05])[0])[1]
    bad = box_text(render('recheck', True, [1.05])[0])[1]
    assert ok['Verdict'][0] == 'passed' and ok['Failed'][0] == '0', ok
    assert bad['Verdict'][0] == 'FAILED' and bad['Failed'][2] == 'bad' and bad['Claims'][2] == 'bad', bad
    # Survivors: every candidate settled; the failure variant leaves one undecided that disagrees.
    ok = box_text(render('survivors', False, [1.05])[0])[1]
    bad = box_text(render('survivors', True, [1.05])[0])[1]
    assert ok['Survivors'][0] == '220' and 'Undecided' not in ok and 'Disagree' not in ok, ok
    assert bad['Undecided'][0] == '1' and bad['Disagree'][0] == '1', bad
    # Program: five steps; the failure variant ends FAILED with one failed step.
    ok = box_text(render('program', False, [1.05])[0])[1]
    bad = box_text(render('program', True, [1.05])[0])[1]
    assert ok['Steps'][0] == '5/5' and ok['Verdict'][0] == 'passed', ok
    assert bad['Verdict'][0] == 'FAILED' and bad['Steps'][2] == 'bad', bad
    # Watched: a clean end needs the unit's own word; the failure variant exits with 3.
    ok = box_text(render('watched', False, [1.05])[0])[1]
    bad = box_text(render('watched', True, [1.05])[0])[1]
    assert 'finished cleanly' in ok['Program'][1], ok
    assert 'exit 3' in bad['Program'][1] and bad['Program'][2] == 'bad', bad
    print('[ok] simulator: verdicts, failures and exit codes read as the page reads them')


def test_a_failed_self_test_is_red_and_the_node_goes_off():
    if not shutil.which('node'):
        print('[skip] node missing')
        return
    # 1.05 of the run is just after the end; 1.6 is past the grace period of a node that powers itself off.
    after, gone = render('post', True, [1.05, 3.0])
    assert 'failed' in after['boxes'][0]['html'], 'the failed cell is not drawn as failed'
    ok = render('post', False, [1.05])[0]
    assert 'class="hquad failed' not in ok['boxes'][0]['html'], 'a passing self-test draws a failed cell'
    assert gone['orch']['html'].count('parked') and 'powered itself off' in gone['orch']['title'], gone['orch']
    print('[ok] simulator: a failed self-test draws a red cell and the orchestrator shows the node parked')


def test_off_unless_asked():
    with open(PAGE, encoding='utf-8') as f:
        html = f.read()
    assert "const SIMULATE = params.has('simulate');" in html
    assert html.count("s.src = 'dashboard_sim.js'") == 1, 'the page loads the simulator in more than one place'
    assert re.search(r"if \(SIMULATE\) \{\s*const s = document\.createElement\('script'\); s\.src = 'dashboard_sim\.js'", html)
    assert 'if (SIMULATE) return simTick();' in html
    with open(SIM, encoding='utf-8') as f:
        sim = f.read()
    for word in ('fetch(', 'XMLHttpRequest', 'WebSocket', 'sendBeacon', 'localStorage', 'cookie'):
        assert word not in sim, 'the simulator must read and write nothing outside the page: %s' % word
    print('[ok] simulator: named once, started only by ?simulate, touches no network or storage')


if __name__ == '__main__':
    test_cells_are_the_ones_the_watcher_enumerates()
    test_feed_has_the_keys_the_watcher_publishes()
    test_events_are_actions_the_watcher_can_emit()
    test_about_texts_pass_the_rules_for_a_real_run()
    test_nine_buttons_in_the_order_of_the_kinds()
    test_each_button_draws_its_kind_of_run()
    test_the_stages_say_what_the_kind_says()
    test_a_failed_self_test_is_red_and_the_node_goes_off()
    test_off_unless_asked()
    print('test_dashboard_sim: all passed')
