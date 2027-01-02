"""DRAWBRIDGE step 4: nodes from status_fleet.json, and the flex rows of the Nodes list.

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


def orch_of(f, hold=None):
    """The orchestrator's own list with the same nodes, as the watchdog publishes it: it draws the rows."""
    return {'host': 'orch', 'updated_ts': NOW_S - 10, 'check_interval_sec': 120, 'watchdog': {'state': 'running', 'last_check_ts': NOW_S - 10}, 'alerts': [],
            'nodes': [{'name': n['name'], 'provider': n['provider'], 'mode': 'manage', 'state': 'running' if n.get('flex_state') == 'running' else 'none',
                       **({'hold': hold} if hold else {})} for n in (f or {}).get('nodes', [])]}


def step(f, **kw):
    # Oracle is switched on by hand: with no live Oracle node the page starts with it off, and the list then hides its rows
    return {'now': NOW, 'enable': ['ora'], 'orch': orch_of(f, kw.pop('hold', None)), **({'fleetFeed': f} if f is not None else {}), **kw}


def page(*fleets):
    return tr.render(*[step(f) for f in fleets])


def opened(f, *names):
    """The page after a click on each of these flex names."""
    got = tr.render(*[step(f, flexClick=n) for n in names])
    return got and got[-1]


def rows(p):
    """name -> that node's row of the Nodes list, details included."""
    out = {}
    for part in p['orch']['nodes'].split('<div class="orch-node-row">')[1:]:
        name = re.search(r'<span class="orch-name">(?:<button[^>]*>)?([^<]*)<', part).group(1)
        out[name] = part
    return out


def words(row):
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]*>', ' ', row)).strip()


def test_no_flex_nodes_page_is_as_before():
    orch = orch_of(fleet(fixed('oci-e5-ad1'), fixed('aws-east1', 'aws')))
    f = fleet(fixed('oci-e5-ad1'), fixed('aws-east1', 'aws'))
    got = tr.render({'now': NOW, 'orch': orch}, {'now': NOW, 'orch': orch, 'fleetFeed': fleet()}, {'now': NOW, 'orch': orch, 'fleetFeed': f})
    if got is None:
        return
    base, plain, known = got
    for p in (plain, known):
        assert 'flex-' not in p['orch']['nodes'], 'a fixed node has an ordinary row'
        assert p['flex']['lists'] == base['flex']['lists'], 'known nodes add nothing to the lists'
        for key in ('status', 'kpi', 'orch', 'switches', 'legTags'):
            assert p[key] == base[key], key
    lists = base['flex']['lists']
    assert lists['ora'] == ['ORA-E5', 'ORA-E3', 'ORA-S3', 'ORA-E5-12'] and lists['aws'] == ['AWS-E1', 'AWS-E2', 'AWS-W2']
    assert 'big' not in lists, 'there is no separate list of big Oracle nodes'
    assert lists['counts']['ora'] == 4, lists['counts']


def test_each_flex_state_has_words_and_details():
    f = fleet(
        flex('oci-flex-1', 'running', shape='VM.Standard.E4.Flex', vcpus=32, memory_gb=64.0, hourly_usd=0.248, market='preemptible',
             flex_ts=NOW_S - 20, flex_attempts=[try_(32, 2, 'created', 100, usd=0.248)]),
        flex('oci-flex-2', 'searching', flex_ts=NOW_S - 5, flex_attempts=[try_(64, 1, 'no_capacity'), try_(32, 1, 'no_capacity', 30)]),
        flex('oci-flex-3', 'no_capacity', flex_ts=NOW_S - 40, flex_attempts=[try_(64, 3, 'limit', 90)]),
        flex('oci-flex-4', 'reclaimed', shape='VM.Standard.E5.Flex', vcpus=64, memory_gb=64.0, hourly_usd=0.51, market='preemptible',
             flex_ts=NOW_S - 50),
        flex('oci-flex-5', 'off', flex_ts=NOW_S - 70, flex_attempts=[]))
    got = page(f)
    if got is None:
        return
    shut = rows(got[0])
    assert 'class="flex-more"' not in got[0]['orch']['nodes'] and 'aria-expanded="true"' not in got[0]['orch']['nodes'], 'details start shut'
    assert 'running' in words(shut['oci-flex-1'])
    for name, state, word, why in (('oci-flex-2', 'searching', 'searching', '2 tries refused'), ('oci-flex-3', 'no_capacity', 'no capacity', '1 try refused'),
                                   ('oci-flex-4', 'reclaimed', 'reclaimed', 'Oracle took it back'), ('oci-flex-5', 'off', 'off', 'no machine')):
        assert f'<span class="flex-word flex-{state}">{word}</span>' in shut[name] and why in words(shut[name]), (name, words(shut[name]))
    p = rows(opened(f, 'oci-flex-1', 'oci-flex-2', 'oci-flex-3', 'oci-flex-4', 'oci-flex-5'))
    # the real machine, never the cluster file's default
    assert 'Machine: E4.Flex · 32 vCPU · 64 GB · $0.25/h · preemptible' in re.sub(' +:', ':', words(p['oci-flex-1'])), words(p['oci-flex-1'])
    assert 'Oracle took back: E5.Flex · 64 vCPU · 64 GB · $0.51/h · preemptible' in re.sub(' +:', ':', words(p['oci-flex-4'])), words(p['oci-flex-4'])
    # the last tries, in plain English, newest first
    two = words(p['oci-flex-2'])
    assert two.index('32 vCPU in domain 1: no capacity') < two.index('64 vCPU in domain 1: no capacity'), 'newest try first'
    assert '64 vCPU in domain 3: over a limit' in words(p['oci-flex-3'])
    assert 'no tries reported' in words(p['oci-flex-5'])


def test_missing_fields_do_not_break_a_row():
    f = fleet(flex('oci-flex-1'), flex('oci-flex-2', 'running'), flex('oci-flex-3', 'reclaimed', flex_attempts=[{'outcome': 'no_capacity'}, 'junk', None]),
              flex('oci-flex-4', 'bogus_state', vcpus='many', hourly_usd=None, flex_attempts='no'), flex('oci-flex-5', 'constructor'))
    p = opened(f, *[f'oci-flex-{i}' for i in range(1, 6)])
    if p is None:
        return
    by = rows(p)
    assert len([n for n in by if n.startswith('oci-flex-')]) == 5, list(by)
    assert all('state unknown' in words(by[n]) for n in ('oci-flex-1', 'oci-flex-4', 'oci-flex-5'))
    assert 'Machine: details not reported' in re.sub(' +:', ':', words(by['oci-flex-2']))
    assert 'no status file read' in words(by['oci-flex-1'])
    assert 'a size: no capacity' in words(by['oci-flex-3']), 'a try with no size still reads as a sentence'
    html = p['orch']['nodes']
    assert 'undefined' not in html and 'NaN' not in html and 'null' not in html


def test_six_flex_nodes_join_the_oracle_group_without_moving_known_nodes():
    f = fleet(*[flex(f'oci-flex-{i}', 'searching', flex_ts=NOW_S - 10) for i in range(1, 7)], fixed('oci-newbox'), fixed('aws-extra', 'aws'))
    base, got = page(None, f)
    if got is None:
        return
    lists = got['flex']['lists']
    assert len([n for n in rows(got) if n.startswith('oci-flex-')]) == 6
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
    f_old_fleet = fleet(flex('oci-flex-1', 'searching', flex_ts=NOW_S - 10), flex('oci-flex-2', 'running', flex_ts=NOW_S - 10), age=7200)
    a, b = page(f_old_file, f_old_fleet)
    if a is None:
        return
    assert 'old data' in words(rows(a)['oci-flex-1']) and 'old data' not in words(rows(a)['oci-flex-2']), 'a running machine is the cloud\'s word, not the file\'s age'
    assert all('old data' in words(rows(b)[n]) for n in ('oci-flex-1', 'oci-flex-2')), 'a stale fleet file makes every row old'
    assert 'status written 1.00h ago' in words(rows(opened(f_old_file, 'oci-flex-1'))['oci-flex-1'])


def test_feed_text_is_data_not_markup():
    evil = '<img src=x onerror=alert(1)>'
    f = fleet(flex('oci-flex-1', 'running', shape='VM.Standard.E4.Flex', vcpus=32, memory_gb=64, flex_ts=NOW_S,
                   flex_attempts=[dict(try_(32, 1, 'no_capacity'), shape=evil, outcome='<b>x</b>')]),
              flex('<script>alert(1)</script>', 'running'), flex('oci-flex-2', 'reclaimed', shape=evil, market=evil),
              fixed('"><svg onload=1>'))
    p = opened(f, 'oci-flex-1', 'oci-flex-2')
    if p is None:
        return
    html = p['orch']['nodes']
    assert '&lt;img src=x' in html, 'the bad text is there, as text'
    assert '<script' not in html and '<img' not in html and '<svg' not in html and '<b>x' not in html, html
    assert re.findall(r'data-flex="([^"]*)"', html) == ['oci-flex-1', 'oci-flex-2'], 'a name that is not a plain node name gets no flex row'
    lists = p['flex']['lists']
    assert lists['ora'][4:] == ['ORA-FLEX-1', 'ORA-FLEX-2'], lists


def test_page_source_wiring():
    html = open(HTML, encoding='utf-8').read()
    with open(os.path.join(os.path.dirname(HTML), 'dashboard', 'flex.js'), encoding='utf-8') as f:
        mod = f.read()  # the row builders moved out; the page loads both
    assert 'name="viewport" content="width=device-width, initial-scale=1' in html
    assert 'flexNodes' not in html, 'no panel above the heat map: flex nodes are rows of the Nodes list'
    assert re.search(r'max-width: 820px; margin: 0 auto', html) and not re.search(r'min-width: ?\d+px\) *\{ *body', html), 'one page width, on every screen'
    assert "const FLEET_FEED = DEFAULT_ORCH.replace(" in html
    assert 'prefers-reduced-motion: reduce' in html
    for width in ('768px', '640px'):
        assert f'{width})' in html, width
    assert 'min-height: 40px; min-width: 40px' in html, 'touch targets'
    assert 'innerHTML' not in mod[mod.index('function flexShapeShort'):] + html[html.index('const FLEET_FETCH_MS'):html.index('const HEAT_ASTRA_EXCL')], 'rows are built as escaped strings'
    ids = re.findall(r'\bid="([^"]+)"', html)
    assert len(ids) == len(set(ids)), 'duplicate id'


def test_unknown_state_does_not_say_no_machine():
    got = page(fleet(flex('oci-flex-1', 'bogus'), flex('oci-flex-2'), flex('oci-flex-3', 'off'), flex('oci-flex-4', 'searching'),
                     flex('oci-flex-5', 'no_capacity'), flex('oci-flex-6', 'account_limit')))
    if got is None:
        return
    by = {n: words(r) for n, r in rows(got[0]).items()}
    for n in ('oci-flex-1', 'oci-flex-2'):
        assert 'could not tell whether a machine exists' in by[n] and 'no machine' not in by[n], (n, by[n])
    for n in ('oci-flex-3', 'oci-flex-4', 'oci-flex-5', 'oci-flex-6'):
        assert 'no machine' in by[n], (n, by[n])


def test_the_oracle_switch_hides_flex_rows_and_says_so():
    f = fleet(flex('oci-flex-1', 'searching', flex_ts=NOW_S))
    got = tr.render(step(f), {**step(f), 'enable': [], 'disable': ['ora']})
    if got is None:
        return
    assert 'oci-flex-1' in rows(got[0]) and 'oci-flex-1' not in rows(got[1])
    assert '1 node hidden by the provider switches' in got[1]['orch']['nodes']


def test_account_limit_state_and_try_words():
    f = fleet(flex('oci-flex-1', 'account_limit', flex_ts=NOW_S - 30, flex_attempts=[try_(64, 1, 'account_limit'), try_(48, 2, 'account_limit', 90)]))
    p = opened(f, 'oci-flex-1')
    if p is None:
        return
    row = rows(p)['oci-flex-1']
    assert '<span class="flex-word flex-account_limit">account limit</span>' in row, row
    assert '64 vCPU in domain 1: account limit' in words(row) and '2 tries refused' in words(row)
    assert 'cannot' not in row and 'nothing can be created' not in row, 'a smaller size may still be accepted'


def test_only_a_silent_search_is_old_by_its_own_file():
    f = fleet(flex('oci-flex-1', 'reclaimed', flex_ts=NOW_S - 7200), flex('oci-flex-2', 'off', flex_ts=NOW_S - 7200),
              flex('oci-flex-3', 'no_capacity', flex_ts=NOW_S - 7200), flex('oci-flex-4', 'searching', flex_ts=NOW_S - 7200))
    p = opened(f, 'oci-flex-1')
    if p is None:
        return
    by = {n: words(r) for n, r in rows(p).items()}
    assert [n for n in sorted(by) if 'old data' in by[n]] == ['oci-flex-4'], by
    assert 'status written 2.00h ago' in by['oci-flex-1'], 'the age of the others is plain text'


def test_a_click_opens_one_row_and_a_redraw_keeps_it():
    f = fleet(*[flex(f'oci-flex-{i}', 'searching', flex_ts=NOW_S, flex_attempts=[try_(32, 1, 'no_capacity')]) for i in (1, 2)])
    got = tr.render(step(f, flexClick='oci-flex-1'), step(f), step(f, width=390), step(f, flexClick='oci-flex-1'))
    if got is None:
        return
    is_open = lambda p: [n for n, r in rows(p).items() if 'class="flex-more"' in r]
    aria = lambda p: re.findall(r'data-flex="([^"]*)" aria-expanded="(\w+)"', p['orch']['nodes'])
    assert is_open(got[0]) == is_open(got[1]) == is_open(got[2]) == ['oci-flex-1'], 'kept across redraws, at any width'
    assert aria(got[0]) == [('oci-flex-1', 'true'), ('oci-flex-2', 'false')]
    assert is_open(got[3]) == [], 'a second click shuts it'


def test_a_parked_flex_node_keeps_the_reason():
    f = fleet(flex('oci-flex-1', 'off', flex_ts=NOW_S))
    got = tr.render(step(f, hold='stopped by "me" <b>'))
    if got is None:
        return
    assert 'title="stopped by &quot;me&quot; &lt;b&gt;"' in rows(got[0])['oci-flex-1']


def test_fleet_file_never_blocks_the_other_feeds():
    src = open(HTML, encoding='utf-8').read()
    src += open(os.path.join(os.path.dirname(HTML), 'dashboard', 'bootloop.js'), encoding='utf-8').read()  # the pollers moved out; the page loads both
    body = src[src.index('async function pollFull'):]
    body = body[:body.index('\n}\n')]
    assert 'await fetchOpt(FLEET_FEED' not in body and 'await Promise.race' not in body, 'not awaited by itself'
    assert 'Promise.race([fetchOpt(FLEET_FEED)' in body and body.index('fetchOpt(FLEET_FEED') > body.index('const [gcp'), 'fetched with the others'
    assert 'const awsList = DEFAULT_AWS_LIST.slice(), oraList = DEFAULT_ORA_LIST.slice();' in body
    assert 'DEFAULT_AWS_LIST' not in body.split('const [gcp')[1] and 'DEFAULT_ORA_LIST' not in body.split('const [gcp')[1], 'only the snapshots after the fetch'
    assert body.index('lastFull = {') < body.index('setFleetFeed(fleet)'), 'adopted after the lists were used'
    assert "Promise.race([fetchOpt(FLEET_FEED), new Promise(done => setTimeout(() => done(null), FLEET_FETCH_MS))])" in body, 'its own limit, outside fetchOpt'
    with open(os.path.join(os.path.dirname(HTML), 'dashboard', 'feeds.js'), encoding='utf-8') as f:
        shipped = src + f.read()  # fetchOpt moved out; the page loads both
    fo = shipped[shipped.index('async function fetchOpt'):]
    assert "fetch(url, { cache: 'no-cache' })" in fo[:200] and 'limitMs' not in fo[:300], 'fetchOpt as on main'


def test_every_flex_node_has_its_own_colour():
    src = open(HTML, encoding='utf-8').read()
    with open(os.path.join(os.path.dirname(HTML), 'dashboard', 'flex.js'), encoding='utf-8') as f:
        src += f.read()  # the palette moved out; the page loads both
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


def test_flex_colours_reach_the_legend_the_test_rows_and_the_nodes_list():
    """Two flex nodes on one test run: each keeps one colour everywhere, and only the live ones are lit in the legend."""
    cells = tr._universe(11)
    f = fleet(*[flex(f'oci-flex-{i}', 'running', flex_ts=NOW_S) for i in (1, 2, 3)])
    with tr.ProofDir() as tmp:
        feeds = {}
        for i, cell in ((1, cells[0]), (2, cells[1])):
            node = tr.Node(tmp, f'n{i}', cells)
            node.working(cell)
            feeds[f'ORA-FLEX-{i}'] = node.feed(NOW, cpu_pct=50.0, history=[{'ts': NOW_S - 30 * k, 'nps': 1e6, 'cpu': 50} for k in (2, 1)])
        got = tr.render(step(f, ora=feeds))
    if got is None:
        return
    p, col = got[0], got[0]['flex']['lists']['colours']
    ink = {i: col[f'ORA-FLEX-{i}'][0] for i in (1, 2, 3)}
    items = re.findall(r'<span class="li( off)?" data-node="(ORA-FLEX-\d)".*?style="background:(#\w+);color:#\w+">(\d)</span>(O-FLEX-\d)</span>', p['flex']['legend'])
    assert items == [('', 'ORA-FLEX-1', ink[1], '1', 'O-FLEX-1'), ('', 'ORA-FLEX-2', ink[2], '2', 'O-FLEX-2'),
                     (' off', 'ORA-FLEX-3', ink[3], '3', 'O-FLEX-3')], p['flex']['legend']
    box = '<section '.join(b['html'] for b in p['boxes'])
    for i in (1, 2):
        tag, cls = f'ORA-FLEX-{i}', col[f'ORA-FLEX-{i}'][2]
        assert f'class="hquad {cls}"' in box, 'the square in the test grid'
        assert re.search(rf'class="action-slot" style="--slot:{ink[i]}"[^>]*data-node="{tag}"', box), 'the mark under the row'
        assert f'<span class="svc-tag ora node-ink tag-full" style="--ink:{ink[i]}">{tag}</span>' in box, 'the tag of the job row'
        assert f'tag-short" style="--ink:{ink[i]}">OF{i}</span>' in box, 'a tag short enough for a phone'
        assert re.search(rf'<div class="task-row ora node-ink" title="{tag} [^"]*" style="--ink:{ink[i]}">', box), 'the job row'
        assert f'border-top-color:{ink[i]}' in p['sparkLegHtml'], 'the line of the activity chart'
        assert f'<span class="svc-tag ora node-ink" style="--ink:{ink[i]}">' in rows(p)[f'oci-flex-{i}'], 'the tag in the Nodes list'


def test_a_fixed_node_in_the_feed_is_adopted_with_an_ordinary_row():
    got = page(fleet(fixed('oci-e4-ad3'), flex('oci-flex-1', 'searching')))
    if got is None:
        return
    p = got[0]
    assert 'ORA-E4-AD3' in p['flex']['lists']['ora'] and p['flex']['lists']['colours']['ORA-E4-AD3'][0] == '#fb7185', 'in the Oracle list, with the fixed-node colour'
    assert re.findall(r'data-flex="([^"]*)"', p['orch']['nodes']) == ['oci-flex-1'], 'a fixed node has an ordinary row'
    assert p['flex']['lists']['names']['ORA-E4-AD3'] == 'oci-e4-ad3'


if __name__ == '__main__':
    test_no_flex_nodes_page_is_as_before()
    test_each_flex_state_has_words_and_details()
    test_missing_fields_do_not_break_a_row()
    test_six_flex_nodes_join_the_oracle_group_without_moving_known_nodes()
    test_old_data_looks_old()
    test_feed_text_is_data_not_markup()
    test_page_source_wiring()
    test_unknown_state_does_not_say_no_machine()
    test_the_oracle_switch_hides_flex_rows_and_says_so()
    test_account_limit_state_and_try_words()
    test_only_a_silent_search_is_old_by_its_own_file()
    test_a_click_opens_one_row_and_a_redraw_keeps_it()
    test_a_parked_flex_node_keeps_the_reason()
    test_fleet_file_never_blocks_the_other_feeds()
    test_every_flex_node_has_its_own_colour()
    test_flex_colours_reach_the_legend_the_test_rows_and_the_nodes_list()
    test_a_fixed_node_in_the_feed_is_adopted_with_an_ordinary_row()
    print('[ok] flex rows and nodes from status_fleet.json')
