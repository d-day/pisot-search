"""DRAWBRIDGE step 4: nodes from status_fleet.json, and the flex cards.

Run: python3 analysis/test_dashboard_flex.py

Renders the real docs/dashboard.html in node (analysis/dashboard_page.js) with fixture status_fleet.json files.
Skipped, and says so, where node is missing.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_test_runs as tr  # noqa: E402

NOW = tr.NOW
NOW_S = NOW // 1000
HTML = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'docs', 'dashboard.html')


def fixed(name, provider='oci'):
    return {'name': name, 'cluster': name, 'provider': provider, 'state': 'stopped'}


def flex(name, state=None, **kw):
    n = {'name': name, 'cluster': name, 'provider': 'oci', 'state': 'stopped', 'node_shape': 'flex'}
    if state:
        n['flex_state'] = state
    n.update(kw)
    return n


def try_(vcpus, ad, outcome, ago=60, shape='VM.Standard.E4.Flex', memory_gb=64, usd=0.448):
    return {'ts': NOW_S - ago, 'shape': shape, 'vcpus': vcpus, 'memory_gb': memory_gb, 'ad': ad, 'hourly_usd': usd, 'outcome': outcome}


def fleet(*nodes, age=30):
    return {'v': 1, 'updated_ts': NOW_S - age, 'stale_after_sec': 300, 'nodes': list(nodes)}


def page(*fleets):
    steps = [{'now': NOW, **({'fleetFeed': f} if f is not None else {})} for f in fleets]
    return tr.render(*steps)


def cards(p):
    return re.findall(r'<li class="flex-card ([^"]*)" data-flex="([^"]*)"', p['flex']['html'])


def test_no_flex_nodes_page_is_as_before():
    base, plain, known = page(None, fleet(), fleet(fixed('oci-e5-ad1'), fixed('aws-east1', 'aws')))
    if base is None:
        return
    for p in (plain, known):
        assert p['flex']['hidden'] and p['flex']['html'] == '', 'no flex card without a flex node'
        assert p['flex']['lists'] == base['flex']['lists'], 'known nodes add nothing to the lists'
        for key in ('status', 'kpi', 'orch', 'switches', 'legTags'):
            assert p[key] == base[key], key
    lists = base['flex']['lists']
    assert lists['ora'] == ['ORA-E5', 'ORA-E3', 'ORA-S3', 'ORA-E5-12'] and lists['aws'] == ['AWS-E1', 'AWS-E2', 'AWS-W2']
    assert 'big' not in lists, 'there is no separate list of big Oracle nodes'
    assert lists['counts']['ora'] == 4, lists['counts']


def test_each_flex_state_has_a_badge_with_words():
    f = fleet(
        flex('oci-flex-1', 'running', shape='VM.Standard.E4.Flex', vcpus=32, memory_gb=64.0, hourly_usd=0.248, market='preemptible',
             flex_ts=NOW_S - 20, flex_attempts=[try_(32, 2, 'created', 100, usd=0.248)]),
        flex('oci-flex-2', 'searching', flex_ts=NOW_S - 5, flex_attempts=[try_(64, 1, 'no_capacity'), try_(32, 1, 'no_capacity', 30)]),
        flex('oci-flex-3', 'no_capacity', flex_ts=NOW_S - 40, flex_attempts=[try_(64, 3, 'limit', 90)]),
        flex('oci-flex-4', 'reclaimed', shape='VM.Standard.E5.Flex', vcpus=64, memory_gb=64.0, hourly_usd=0.51, market='preemptible',
             flex_ts=NOW_S - 50),
        flex('oci-flex-5', 'off', flex_ts=NOW_S - 70, flex_attempts=[try_(32, 1, 'error', 600)]))
    got = page(f)
    if got is None:
        return
    p = got[0]
    assert not p['flex']['hidden']
    html = p['flex']['html']
    for word in ('running', 'searching', 'no capacity', 'reclaimed', 'off'):
        assert f'</span>' in html and re.search(r'class="flex-badge flex-\w+">\S+ ' + word + '<', html), word
    by = dict((n, c) for c, n in cards(p))
    assert by['oci-flex-1'].startswith('flex-running') and by['oci-flex-4'].startswith('flex-reclaimed'), by
    # the real machine, never the cluster file's default
    assert 'E4.Flex · 32 vCPU · 64 GB · $0.25/h · preemptible' in html, html
    assert 'E5.Flex · 64 vCPU · 64 GB · $0.51/h' in html
    # the last tries, in plain English, newest first
    assert '64 vCPU in domain 1: <b>no capacity</b>' in html
    assert '64 vCPU in domain 3: <b>over a limit</b>' in html
    assert '32 vCPU in domain 1: <b>error</b>' in html
    assert html.index('32 vCPU in domain 1: <b>no capacity</b>') < html.index('64 vCPU in domain 1: <b>no capacity</b>'), 'newest try first'
    assert 'no machine now' in html
    assert 'Oracle took it back' in html


def test_missing_fields_do_not_break_a_card():
    f = fleet(flex('oci-flex-1'), flex('oci-flex-2', 'running'), flex('oci-flex-3', 'reclaimed', flex_attempts=[{'outcome': 'no_capacity'}, 'junk', None]),
              flex('oci-flex-4', 'bogus_state', vcpus='many', hourly_usd=None, flex_attempts='no'))
    got = page(f)
    if got is None:
        return
    p = got[0]
    assert len(cards(p)) == 4, cards(p)
    assert 'state unknown' in p['flex']['html']
    assert 'machine details not reported' in p['flex']['html']
    assert 'no status file read' in p['flex']['html']
    assert 'a size: <b>no capacity</b>' in p['flex']['html'], 'a try with no size still reads as a sentence'
    assert 'undefined' not in p['flex']['html'] and 'NaN' not in p['flex']['html'] and 'null' not in p['flex']['html']


def test_six_flex_nodes_join_the_oracle_group_without_moving_known_nodes():
    f = fleet(*[flex(f'oci-flex-{i}', 'searching', flex_ts=NOW_S - 10) for i in range(1, 7)], fixed('oci-newbox'), fixed('aws-extra', 'aws'))
    base, got = page(None, f)
    if got is None:
        return
    lists = got['flex']['lists']
    assert len(cards(got)) == 6
    assert lists['ora'][:4] == ['ORA-E5', 'ORA-E3', 'ORA-S3', 'ORA-E5-12'], 'known nodes keep their place'
    assert lists['ora'][4:] == [f'ORA-FLEX-{i}' for i in range(1, 7)] + ['ORA-NEWBOX']
    assert lists['aws'] == ['AWS-E1', 'AWS-E2', 'AWS-W2', 'AWS-EXTRA']
    assert lists['counts']['ora'] == 11 and lists['counts']['aws'] == 4 and 'orb' not in lists['counts'], lists['counts']   # 4 known + 6 flex + 1 fixed
    # each node keeps its own colour: flex nodes the 12-OCPU E5 node's pale rose, a fixed oci node the E5 rose
    col = lists['colours']
    assert col['ORA-E5-12'][0] == '#fecdd3' and col['ORA-E5'][0] == '#fb7185' and col['ORA-E3'][0] == '#e879f9' and col['ORA-S3'][0] == '#e11d48', col
    assert col['ORA-NEWBOX'][0] == '#fb7185' and col['ORA-NEWBOX'][2] == 'active-ora', col['ORA-NEWBOX']
    assert lists['names']['ORA-FLEX-3'] == 'oci-flex-3' and lists['names']['ORA-E5'] == 'oci-e5-ad1'
    assert lists['order'][:5] == ['GCP', 'AWS-E1', 'AWS-E2', 'AWS-W2', 'LOCAL'], 'known heat-map slots keep their order'
    assert lists['order'][-1] == 'AWS-EXTRA' or 'AWS-EXTRA' in lists['order']
    assert got['status']['pills']['Ora'].endswith(' · 0/11 up (0 vCPUs)'), got['status']['pills']
    # the same file twice adds nothing twice
    again = page(f, f)[1]
    assert again['flex']['lists']['ora'] == lists['ora']


def test_old_data_looks_old():
    f_old_file = fleet(flex('oci-flex-1', 'searching', flex_ts=NOW_S - 3600), flex('oci-flex-2', 'running', flex_ts=NOW_S - 3600,
                       shape='VM.Standard.E4.Flex', vcpus=32, memory_gb=64.0, hourly_usd=0.25))
    f_old_fleet = fleet(flex('oci-flex-1', 'searching', flex_ts=NOW_S - 10), age=7200)
    a, b = page(f_old_file, f_old_fleet)
    if a is None:
        return
    by = dict((n, c) for c, n in cards(a))
    assert ' old' in by['oci-flex-1'] and 'old' not in by['oci-flex-2'].split(), 'a running machine is the cloud\'s word, not the file\'s age'
    assert '⏳ old: status written 1.00h ago' in a['flex']['html']
    assert 'old data' in b['flex']['html'] and ' old' in cards(b)[0][0], 'a stale fleet file makes every card old'


def test_feed_text_is_data_not_markup():
    evil = '<img src=x onerror=alert(1)>'
    f = fleet(flex('oci-flex-1', 'running', shape='VM.Standard.E4.Flex', vcpus=32, memory_gb=64, flex_ts=NOW_S,
                   flex_attempts=[dict(try_(32, 1, 'no_capacity'), shape=evil, outcome='<b>x</b>')]),
              flex('<script>alert(1)</script>', 'running'), flex('oci-flex-2', 'searching', shape=evil, market=evil),
              fixed('"><svg onload=1>'))
    got = page(f)
    if got is None:
        return
    p = got[0]
    html = p['flex']['html']
    assert '<script' not in html and '<img' not in html and '<svg' not in html and 'onerror=' not in html.replace('&lt;img src=x onerror', ''), html
    assert [n for _, n in cards(p)] == ['oci-flex-1', 'oci-flex-2'], 'a name that is not a plain node name gets no card and no feed'
    assert p['flex']['lists']['ora'][4:] == ['ORA-FLEX-1', 'ORA-FLEX-2'] or p['flex']['lists']['ora'][4:] == [], p['flex']['lists']


def test_page_source_wiring():
    html = open(HTML, encoding='utf-8').read()
    assert 'name="viewport" content="width=device-width, initial-scale=1' in html
    assert 'id="flexNodes"' in html and "const FLEET_FEED = DEFAULT_ORCH.replace(" in html
    assert 'prefers-reduced-motion: reduce' in html
    for width in ('1100px', '768px', '640px'):
        assert f'{width})' in html, width
    assert 'min-height: 40px; min-width: 40px' in html, 'touch targets'
    assert 'innerHTML' not in html[html.index('function flexShapeShort'):html.index('function renderFlexCards')], 'cards are built as escaped strings'
    ids = re.findall(r'\bid="([^"]+)"', html)
    assert len(ids) == len(set(ids)), 'duplicate id'


def test_unknown_state_does_not_say_no_machine():
    got = page(fleet(flex('oci-flex-1', 'bogus'), flex('oci-flex-2'), flex('oci-flex-3', 'off'), flex('oci-flex-4', 'searching'),
                     flex('oci-flex-5', 'no_capacity'), flex('oci-flex-6', 'account_limit')))
    if got is None:
        return
    html = got[0]['flex']['html']
    by = dict(re.findall(r'data-flex="([^"]*)".*?<div class="flex-facts[^"]*">([^<]*)</div>', html))
    assert by['oci-flex-1'] == by['oci-flex-2'] == 'could not tell whether a machine exists', by
    for n in ('oci-flex-3', 'oci-flex-4', 'oci-flex-5', 'oci-flex-6'):
        assert by[n] == 'no machine now', (n, by[n])


def test_account_limit_state_and_try_words():
    got = page(fleet(flex('oci-flex-1', 'account_limit', flex_ts=NOW_S - 30, flex_attempts=[try_(64, 1, 'account_limit'), try_(48, 2, 'account_limit', 90)])))
    if got is None:
        return
    html = got[0]['flex']['html']
    assert re.search(r'class="flex-badge flex-account_limit">\S+ account limit<', html), html
    assert '64 vCPU in domain 1: <b>account limit</b>' in html
    assert 'cannot' not in html and 'nothing can be created' not in html, 'a smaller size may still be accepted'


def test_reclaimed_and_running_are_not_dimmed_by_age():
    f = fleet(flex('oci-flex-1', 'reclaimed', flex_ts=NOW_S - 7200), flex('oci-flex-2', 'off', flex_ts=NOW_S - 7200),
              flex('oci-flex-3', 'no_capacity', flex_ts=NOW_S - 7200), flex('oci-flex-4', 'searching', flex_ts=NOW_S - 7200))
    got = page(f)
    if got is None:
        return
    by = dict((n, c) for c, n in cards(got[0]))
    assert 'old' not in by['oci-flex-1'].split() and 'old' not in by['oci-flex-2'].split() and 'old' not in by['oci-flex-3'].split(), by
    assert 'old' in by['oci-flex-4'].split(), 'only a search that stopped reporting looks old'
    assert 'status written 2.00h ago' in got[0]['flex']['html'], 'the age of the others is plain text'


def test_last_tries_fold_and_keep_their_state():
    f = fleet(flex('oci-flex-1', 'searching', flex_ts=NOW_S, flex_attempts=[try_(32, 1, 'no_capacity', 90), try_(64, 1, 'account_limit', 30)]))
    got = page(f)
    if got is None:
        return
    html = got[0]['flex']['html']
    assert '<details class="flex-tries-box"' in html and '<summary>last tries (2)<span class="newest">64 vCPU in domain 1: account limit</span></summary>' in html, html
    assert '<details class="flex-tries-box" data-flex-tries="oci-flex-1" open>' in html, 'wide screen: open'
    src = open(HTML, encoding='utf-8').read()
    assert "flexOpen.set(d.dataset.flexTries, !d.open)" in src and "addEventListener('toggle'" not in src, 'a redraw must not count as a choice'
    assert "flexNarrow = () => innerWidth <= 640" in src and 'flexOpen.has(n.name) ? flexOpen.get(n.name)' in src
    assert '.flex-tries-box[open] > summary .newest { display: none; }' in src


def test_flex_region_is_not_live():
    src = open(HTML, encoding='utf-8').read()
    tag = re.search(r'<section id="flexNodes"[^>]*>', src).group(0)
    assert 'aria-live' not in tag, tag


def test_fleet_file_never_blocks_the_other_feeds():
    src = open(HTML, encoding='utf-8').read()
    body = src[src.index('async function pollFull'):]
    body = body[:body.index('\n}\n')]
    assert 'await fetchOpt(FLEET_FEED' not in body and 'await Promise.race' not in body, 'not awaited by itself'
    assert 'Promise.race([fetchOpt(FLEET_FEED)' in body and body.index('fetchOpt(FLEET_FEED') > body.index('const [gcp'), 'fetched with the others'
    assert 'const awsList = DEFAULT_AWS_LIST.slice(), oraList = DEFAULT_ORA_LIST.slice();' in body
    assert 'DEFAULT_AWS_LIST' not in body.split('const [gcp')[1] and 'DEFAULT_ORA_LIST' not in body.split('const [gcp')[1], 'only the snapshots after the fetch'
    assert body.index('lastFull = {') < body.index('setFleetFeed(fleet)'), 'adopted after the lists were used'
    assert "Promise.race([fetchOpt(FLEET_FEED), new Promise(done => setTimeout(() => done(null), FLEET_FETCH_MS))])" in body, 'its own limit, outside fetchOpt'
    fo = src[src.index('async function fetchOpt'):]
    assert "fetch(url, { cache: 'no-cache' })" in fo[:200] and 'limitMs' not in fo[:300], 'fetchOpt as on main'


def test_every_flex_node_has_its_own_colour():
    src = open(HTML, encoding='utf-8').read()
    pal = re.search(r'const FLEX_PALETTE = (\[[^\]]*\]);', src).group(1)
    pal = re.findall(r'#[0-9a-f]{6}', pal)
    css = dict(re.findall(r'\.hquad\.active-flex-(\d+)\{--ac:(#[0-9a-f]{6})\}', src))
    assert [css[str(i)] for i in range(len(pal))] == pal, 'palette and style in step'
    existing = ['#38bdf8', '#fbbf24', '#f5a623', '#ea580c', '#fb7185', '#e879f9', '#fecdd3', '#e11d48', '#a78bfa', '#34d399', '#f87171', '#22c55e']
    rgb = lambda c: [int(c[i:i + 2], 16) for i in (1, 3, 5)]
    dist = lambda a, b: sum((x - y) ** 2 for x, y in zip(rgb(a), rgb(b))) ** .5
    for c in pal:
        assert min(dist(c, e) for e in existing) >= 55, c
    for i, a in enumerate(pal):
        for b in pal[i + 1:]:
            assert dist(a, b) >= 55, (a, b)
    names = [f'oci-flex-{i}' for i in range(1, 7)]
    fwd = page(fleet(*[flex(n, 'searching') for n in names]))
    rev = page(fleet(*[flex(n, 'searching') for n in reversed(names)]))
    if fwd is None:
        return
    col = lambda p: {t: v for t, v in p[0]['flex']['lists']['colours'].items() if t.startswith('ORA-FLEX')}
    a, b = col(fwd), col(rev)
    assert len(a) == 6 and a == b, 'independent of file order'
    assert len({v[0] for v in a.values()}) == 6, 'distinct'
    assert all(v[0] == v[1] and v[0] in pal and v[2].startswith('active-flex-') for v in a.values()), a
    assert page(fleet(*[flex(n, 'searching') for n in names]))[0]['flex']['lists']['colours'] == fwd[0]['flex']['lists']['colours'], 'stable'


def test_a_fixed_node_in_the_feed_is_adopted_without_a_card():
    got = page(fleet(fixed('oci-e4-ad3'), flex('oci-flex-1', 'searching')))
    if got is None:
        return
    p = got[0]
    assert 'ORA-E4-AD3' in p['flex']['lists']['ora'] and p['flex']['lists']['colours']['ORA-E4-AD3'][0] == '#fb7185', 'in the Oracle list, with the fixed-node colour'
    assert [n for _, n in cards(p)] == ['oci-flex-1'], 'a fixed node has no flex card'
    assert p['flex']['lists']['names']['ORA-E4-AD3'] == 'oci-e4-ad3'



def test_a_redraw_is_not_the_visitors_choice():
    f = fleet(flex('oci-flex-1', 'searching', flex_ts=NOW_S, flex_attempts=[try_(32, 1, 'no_capacity')]))
    opened = lambda p: '<details class="flex-tries-box" data-flex-tries="oci-flex-1" open>' in p['flex']['html']
    got = tr.render({'now': NOW, 'width': 1400, 'fleetFeed': f}, {'now': NOW, 'width': 390, 'fleetFeed': f},
                    {'now': NOW, 'width': 390, 'fleetFeed': f, 'flexClick': {'name': 'oci-flex-1', 'open': False}},
                    {'now': NOW, 'width': 1400, 'fleetFeed': f})
    if got is None or got[0] is None:
        return
    wide, narrow, clicked, wide_after = got
    assert opened(wide), 'wide: open'
    assert not opened(narrow), 'a redraw that opened it at 1400 px was nobody\'s choice: narrow stays folded'
    # after a real click the choice is kept at any width
    assert opened(wide_after) and not opened(narrow), 'unfolded by the visitor'
    again = tr.render({'now': NOW, 'width': 390, 'fleetFeed': f}, {'now': NOW, 'width': 390, 'fleetFeed': f, 'flexClick': {'name': 'oci-flex-1', 'open': False}},
                      {'now': NOW, 'width': 390, 'fleetFeed': f})
    assert not opened(again[0]) and opened(again[2]), 'a click on the summary of a folded card keeps it open across redraws'


if __name__ == '__main__':
    test_no_flex_nodes_page_is_as_before()
    test_each_flex_state_has_a_badge_with_words()
    test_missing_fields_do_not_break_a_card()
    test_six_flex_nodes_join_the_oracle_group_without_moving_known_nodes()
    test_old_data_looks_old()
    test_feed_text_is_data_not_markup()
    test_page_source_wiring()
    test_unknown_state_does_not_say_no_machine()
    test_account_limit_state_and_try_words()
    test_reclaimed_and_running_are_not_dimmed_by_age()
    test_last_tries_fold_and_keep_their_state()
    test_flex_region_is_not_live()
    test_fleet_file_never_blocks_the_other_feeds()
    test_every_flex_node_has_its_own_colour()
    test_a_fixed_node_in_the_feed_is_adopted_without_a_card()
    test_a_redraw_is_not_the_visitors_choice()
    print('[ok] flex cards and nodes from status_fleet.json')
