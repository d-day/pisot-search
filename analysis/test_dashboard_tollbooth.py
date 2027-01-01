"""Checks for the dashboard's GitHub logo and tollbooth button, and the tollbooth page they open.

The header holds a GitHub logo link and, beside it, a 🚧 link to docs/tollbooth.html. A click opens the page in a panel
(an iframe) over the dashboard; a narrow screen, a modified click or no script opens it in a new tab. The page reads its
numbers from the tollbooth-data branch, which .github/workflows/tollbooth.yml writes.

Run: python3 analysis/test_dashboard_tollbooth.py
"""
import json
import os
import re
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HTML = open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8').read().replace('\r\n', '\n')
PAGE = open(os.path.join(REPO, 'docs', 'tollbooth.html'), encoding='utf-8').read().replace('\r\n', '\n')


def test_cutboard_tab_links_to_the_sampler_page():
    # Moved here from test_sampler.py: a test that reads docs/dashboard.html must run in `make test-pages`.
    assert 'href="sampler.html"' in HTML, 'the dashboard header lost its Cutboard link'
    # Scissor-only label: the word pushed the top bar onto a second row.
    assert 'aria-label="Cutboard">✂️</a>' in HTML, 'the Cutboard tab lost its scissor label'


def test_header_buttons():
    header = HTML[HTML.index('<header>'):HTML.index('</header>')]
    gh = re.search(r'<a class="tab-btn icon-tab" href="https://github.com/d-day/pisot-search"[^>]*aria-label="GitHub">(.*?)</a>', header, re.S)
    assert gh, 'the GitHub link is missing from the header'
    assert '<svg' in gh.group(1) and 'GitHub ↗' not in header, 'the GitHub link should be the logo, not the word'
    assert 'target="_blank"' in gh.group(0) and 'noopener' in gh.group(0)
    toll = re.search(r'<a id="tollBtn"[^>]*>🚧</a>', header)
    assert toll, 'the tollbooth button is missing from the header'
    assert 'href="tollbooth.html"' in toll.group(0) and 'target="_blank"' in toll.group(0), 'without script it must open a new tab'
    # the two buttons share one pill, like the Live / Bench tabs
    assert header.index('aria-label="GitHub"') < header.index('id="tollBtn"') < header.index('aria-label="Cutboard"') < header.index('aria-label="Exclusion explorer"') < header.index('id="btnLive"')
    assert 'aria-label="Exclusion explorer">⊘</a>' in header


def test_panel_wiring():
    assert re.search(r'<iframe id="tollFrame" title="tollbooth" data-src="tollbooth.html"></iframe>', HTML)
    assert not re.search(r'(?<!data-)src="tollbooth.html"', HTML), 'the page must load only when first opened'
    assert re.search(r'<a href="tollbooth.html" target="_blank" rel="noopener">Open in new tab', HTML)
    js = HTML[HTML.index('// tollbooth button'):]
    for needle in ("ev.key === 'Escape'", "window.innerWidth < 640", 'ev.metaKey || ev.ctrlKey || ev.shiftKey', "aria-expanded"):
        assert needle in js, needle
    assert re.search(r'\.toll-panel\.open \{ display: flex; \}', HTML)


def test_every_open_reloads_and_fetches_skip_the_browser_cache():
    assert "frame.setAttribute('src', frame.dataset.src + '?t=' + Date.now())" in HTML, 'each open must reload the panel'
    assert "if (!frame.getAttribute('src'))" not in HTML, 'the panel must not load only once'
    for u in ('DATA_URL', 'HISTORY_URL'):
        assert "fetch(%s, {cache: 'no-store'})" % u in PAGE, u + ' must skip the browser cache'


def test_layout():
    assert 'id="split"' not in PAGE, 'the separate-line checkbox was removed'
    head = PAGE[PAGE.index('<div class="head">'):PAGE.index('<div id="msg">')]
    for b in ('bNow', 'bAll', 'b90', 'bStack'):
        assert 'id="%s"' % b in head, b + ' belongs in the header beside the title'
    assert PAGE.index('id="chart"') < PAGE.index('id="legend"') < PAGE.index('class="sub"'), 'legend and intro sit below the graph'


def test_tabs_and_history_file():
    for i in ('tabRuns', 'tabHist', 'hist', 'hchart'):
        assert 'id="%s"' % i in PAGE, i
    m = re.search(r"const HISTORY_URL = '([^']+)'", PAGE)
    tb = open(os.path.join(REPO, 'checks', 'tollbooth.py'), encoding='utf-8').read()
    name = re.search(r"HISTORY_FILE = '([^']+)'", tb).group(1)
    assert m and m.group(1).endswith('/tollbooth-data/' + name), 'the page and the writer disagree on the history file'


def test_page_reads_the_data_branch():
    m = re.search(r"const DATA_URL = '([^']+)'", PAGE)
    assert m, 'DATA_URL not found'
    assert m.group(1) == 'https://raw.githubusercontent.com/d-day/pisot-search/tollbooth-data/tollbooth.json'
    wf = open(os.path.join(REPO, '.github', 'workflows', 'tollbooth.yml'), encoding='utf-8').read()
    tb = open(os.path.join(REPO, 'checks', 'tollbooth.py'), encoding='utf-8').read()
    assert "BRANCH = 'tollbooth-data'" in tb and "FILE = 'tollbooth.json'" in tb, 'the page and the writer disagree'
    assert 'checks/tollbooth.py' in wf


JS_TEST = r"""
const sample = __SAMPLE__;
global.window = {TOLLBOOTH_DATA: sample, addEventListener(){}, removeEventListener(){}, innerWidth: 728};
const els = {};
const mk = id => els[id] || (els[id] = {id, innerHTML:'', textContent:'', style:{}, children:[], checked:true,
  classList:{add(){}, remove(){}, toggle(){}}, setAttribute(){}, appendChild(c){ this.children.push(c); }, addEventListener(){}, getBoundingClientRect(){ return {left:0,width:720}; }});
global.document = {getElementById: mk, createElementNS: (ns, n) => ({tag:n, attrs:{}, children:[], style:{}, classList:{add(){}}, setAttribute(k,v){ this.attrs[k]=v; },
  appendChild(c){ this.children.push(c); }, addEventListener(){}, set textContent(v){ this._t=v; }, get textContent(){ return this._t; }, setPointerCapture(){}})};
global.location = {search: '', hash: '', pathname: '/tollbooth.html'};
global.history = {replaceState(){}};
global.localStorage = {getItem(){ return null; }, setItem(){}};
global.fetch = () => { throw new Error('no fetch: the data is inline'); };
__SCRIPT__
if (RELAY !== null || !els.updBar) throw new Error('without a relay the update bar must stay hidden');
// the page drew its readout from the sample: two lines, one per kind of run
const read = els.read.innerHTML;
if (!/Notes you'd get/.test(read)) throw new Error('no readout: ' + read);
if (state.pr !== 150 || state.main !== 300) throw new Error('lines should start at the limits in the file: ' + state.pr + ' ' + state.main);
const n = () => RUNS.filter(r => r.wall > state[grp(r)]).length;
if (n() !== 2) throw new Error('expected 2 runs over the lines, got ' + n());
const texts = n => ((n.tag === 'text' ? [n._t] : []).concat(...(n.children || []).map(texts)));
state.pr = 150; state.main = 300; draw();
const labels = [...new Set(texts(svg))];   // the fake svg keeps what earlier draws added
if (!labels.includes('(#725)') || !labels.includes('(#724)')) throw new Error('PR numbers not drawn: ' + labels.join('|'));
if (labels.filter(x => /^\(#/.test(x)).length !== 2) throw new Error('a run without a number must draw none');
state.pr = state.main = 400; if (n() !== 0) throw new Error('lines above every run must silence them');
if (maxOf('pr') !== 160 || maxOf('main') !== 320) throw new Error('silence-everything values: ' + maxOf('pr') + ' ' + maxOf('main'));
state.pr = 150; state.main = 300; state.stack = true; setLegend(); draw();
if (!/waiting for a runner/.test(els.legend.innerHTML)) throw new Error('stack legend missing');
const count = n => (n.tag === 'rect' && /^#/.test((n.attrs || {}).fill || '') ? 1 : 0) + (n.children || []).reduce((a, c) => a + count(c), 0);
const rects = count(svg);
if (rects < 3) throw new Error('stacked bars were not drawn: ' + rects);
const sr = stackOf(RUNS[0]).reduce((a, p) => a + p[1], 0);
if (Math.abs(sr - RUNS[0].wall) > 0.01) throw new Error('stack must add up to the run time: ' + sr);
HIST = __HIST__; drawHist();
const circles = n => (n.tag === 'circle' ? 1 : 0) + (n.children || []).reduce((a, c) => a + circles(c), 0);
if (circles(els.hchart) !== 3) throw new Error('one dot per run expected, got ' + circles(els.hchart));
if (!/Median, last 7 days/.test(els.hread.innerHTML) || !/Failed/.test(els.hread.innerHTML)) throw new Error('history readout: ' + els.hread.innerHTML);
if (!/<b>\d+ s<\/b>/.test(els.hdays.innerHTML)) throw new Error('day chips: ' + els.hdays.innerHTML);
console.log('[ok] tollbooth page logic');
"""


FLOW_TEST = r"""
const sample = __SAMPLE__;
global.window = {TOLLBOOTH_DATA: sample, addEventListener(){}, removeEventListener(){}, innerWidth: 728};
const els = {};
const mk = id => els[id] || (els[id] = {id, innerHTML:'', textContent:'', style:{}, children:[], checked:true, disabled:false,
  classList:{add(){}, remove(){}, toggle(c, on){ this['_' + c] = on; }}, setAttribute(){}, appendChild(c){ this.children.push(c); }, addEventListener(){}, getBoundingClientRect(){ return {left:0,width:720}; }});
global.document = {getElementById: mk, createElementNS: (ns, n) => ({tag:n, attrs:{}, children:[], style:{}, classList:{add(){}}, setAttribute(k,v){ this.attrs[k]=v; },
  appendChild(c){ this.children.push(c); }, addEventListener(){}, set textContent(v){ this._t=v; }, get textContent(){ return this._t; }, setPointerCapture(){}})};
global.location = {search: '?relay=wss://r.test/ws', hash: __HASH__, pathname: '/tollbooth.html'};
let replaced = null;
global.history = {replaceState(a, b, url){ replaced = url; }};
const store = {};
global.localStorage = {getItem(k){ return store[k] || null; }, setItem(k, v){ store[k] = v; }};
const calls = [];
const answers = __ANSWERS__;
global.fetch = async (url, opts) => { calls.push([url, opts && opts.body]); const a = answers.shift() || {status: 200, body: {}}; return {status: a.status, json: async () => a.body}; };
global.setInterval = () => 1; global.clearInterval = () => {};
const realTimeout = setTimeout; global.setTimeout = (f) => realTimeout(f, 0);
__SCRIPT__
(async () => {
  await new Promise(r => realTimeout(r, 20));
  __CHECK__
  console.log('[ok] tollbooth update flow');
})().catch(e => { console.error(e.message || e); process.exit(1); });
"""


def _flow(hash_, answers, check):
    m = re.search(r'<script>\n// The data is written.*?</script>', PAGE, re.S)
    script = m.group(0)[len('<script>'):-len('</script>')]
    sample = {'v': 1, 'generated_at': '2026-12-29T04:47:00Z', 'limits': {'pr': 200, 'full': 320}, 'runs': [
        {'id': 1, 'branch': 'a', 'event': 'pull_request', 'conclusion': 'success', 'created': '1', 'wall': 160, 'longest_job_name': 'x',
         'longest_job': 80, 'start_spread': 10, 'slowest_checkout': 4, 'suites': [], 'failed_jobs': []}]}
    code = (FLOW_TEST.replace('__SAMPLE__', json.dumps(sample)).replace('__HASH__', json.dumps(hash_))
            .replace('__ANSWERS__', json.dumps(answers)).replace('__CHECK__', check).replace('__SCRIPT__', script))
    r = subprocess.run(['node', '-e', code], capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr or r.stdout)[-1500:]


def test_update_button_asks_the_relay_with_the_dragged_lines():
    if not shutil.which('node'):
        return
    _flow('', [{'status': 200, 'body': {'ok': True, 'id': '0123456789abcdef'}}], """
    if (els.updBar.classList._hidden !== false) throw new Error('the bar must show when a relay is known');
    if (!els.bUpdate.disabled) throw new Error('nothing dragged: the button stays disabled');
    state.pr = 180; state.main = 400; draw();
    if (els.bUpdate.disabled) throw new Error('a dragged line must enable the button');
    if (store['pisot.relay'] !== 'wss://r.test/ws') throw new Error('the relay address is kept for next time');
    await els.bUpdate.onclick();
    const [url, body] = calls[0];
    if (url !== 'https://r.test/ci-limits/request') throw new Error('wrong url ' + url);
    if (JSON.stringify(JSON.parse(body)) !== JSON.stringify({pr: 180, full: 400})) throw new Error('wrong body ' + body);
    if (!els.bUpdate.disabled) throw new Error('one open request at a time');
    state.pr = 30; draw();
    if (!/at least 60/.test(els.updHint.textContent)) throw new Error('lines under 60 s must be refused on the page');
    """)


def test_confirm_link_shows_the_numbers_and_sends_the_token_only_on_confirm():
    if not shutil.which('node'):
        return
    token = 'A' * 32
    _flow('#confirm=0123456789abcdef.' + token, [
        {'status': 200, 'body': {'id': '0123456789abcdef', 'state': 'notified', 'pr': 180, 'full': 400, 'exp': 9999999999999}},
        {'status': 200, 'body': {'ok': True, 'state': 'confirming'}},
        {'status': 200, 'body': {'id': '0123456789abcdef', 'state': 'applied', 'pr': 180, 'full': 400}}], """
    const token = 'A'.repeat(32);
    if (replaced !== '/tollbooth.html?relay=wss://r.test/ws') throw new Error('the secret must leave the address bar: ' + replaced);
    if (!/180 s/.test(els.upd.innerHTML) || !/400 s/.test(els.upd.innerHTML)) throw new Error('numbers not shown: ' + els.upd.innerHTML);
    if (calls.length !== 1) throw new Error('nothing may be sent before Confirm: ' + calls.length);
    if (JSON.stringify(calls).includes(token)) throw new Error('the token left the page before Confirm');
    await els.bYes.onclick();
    const conf = calls.find(c => /ci-limits\\/confirm/.test(c[0]));
    if (!conf || JSON.parse(conf[1]).token !== token) throw new Error('Confirm must send the token');
    if (!/Applied/.test(els.upd.innerHTML)) throw new Error('result not shown: ' + els.upd.innerHTML);
    """)


def test_a_used_or_expired_link_changes_nothing():
    if not shutil.which('node'):
        return
    _flow('#confirm=0123456789abcdef.' + 'B' * 32, [{'status': 200, 'body': {'id': '0123456789abcdef', 'state': 'applied', 'pr': 1, 'full': 2}}], """
    if (!/no longer valid/.test(els.upd.innerHTML)) throw new Error(els.upd.innerHTML);
    if (calls.length !== 1) throw new Error('an invalid link must send nothing more');
    """)


def test_update_can_be_pressed_again_once_the_phone_was_told():
    if not shutil.which('node'):
        return
    _flow('', [{'status': 200, 'body': {'ok': True, 'id': '0123456789abcdef'}},
               {'status': 200, 'body': {'id': '0123456789abcdef', 'state': 'notified', 'pr': 180, 'full': 400, 'exp': 9999999999999}},
               {'status': 200, 'body': {'ok': True, 'id': 'fedcba9876543210'}}], """
    state.pr = 180; state.main = 400; draw();
    await els.bUpdate.onclick();
    await new Promise(r => realTimeout(r, 20));
    if (els.bUpdate.disabled) throw new Error('after the notice went out the button must work again: ' + els.updHint.textContent);
    if (!/Update again/.test(els.updHint.textContent)) throw new Error('hint must say so: ' + els.updHint.textContent);
    await els.bUpdate.onclick();
    const reqs = calls.filter(c => /ci-limits\\/request/.test(c[0]));
    if (reqs.length !== 2) throw new Error('a second press must send a fresh request: ' + reqs.length);
    """)


def test_a_second_notice_tapped_while_the_page_is_open_is_read():
    if not shutil.which('node'):
        return
    m = re.search(r'<script>\n// The data is written.*?</script>', PAGE, re.S)
    assert "window.addEventListener('hashchange', confirmFromLink)" in m.group(0), 'iOS keeps the page open and only the # changes'


def test_page_logic():
    if not shutil.which('node'):
        print('[skip] node unavailable')
        return
    m = re.search(r'<script>\n// The data is written.*?</script>', PAGE, re.S)
    assert m, 'page script not found'
    script = m.group(0)[len('<script>'):-len('</script>')]
    # three runs: a pull request over its line, a push over its line, a quick pull request
    sample = {'v': 1, 'generated_at': '2026-12-29T04:47:00Z', 'limits': {'pr': 150, 'full': 300}, 'runs': [
        {'id': 1, 'pr': 725, 'branch': 'a', 'event': 'pull_request', 'conclusion': 'success', 'created': '1', 'wall': 160, 'longest_job_name': 'analysis (a)',
         'longest_job': 80, 'start_spread': 10, 'slowest_checkout': 4, 'suites': [], 'failed_jobs': [],
         'tiers': {'wait': 10, 'changes': 5, 'analysis': 80, 'rust': 40, 'gap': 5}},
        {'id': 2, 'pr': 724, 'branch': 'main', 'event': 'push', 'conclusion': 'success', 'created': '2', 'wall': 320, 'longest_job_name': 'analysis (a)',
         'longest_job': 95, 'start_spread': 200, 'slowest_checkout': 4, 'suites': [['x.py', 70, 60]], 'failed_jobs': []},
        {'id': 3, 'branch': 'b', 'event': 'pull_request', 'conclusion': 'success', 'created': '3', 'wall': 90, 'longest_job_name': 'checks',
         'longest_job': 20, 'start_spread': 5, 'slowest_checkout': 4, 'suites': [], 'failed_jobs': []}]}
    hist = {'v': 1, 'generated_at': '2026-12-29T04:47:00Z', 'cols': [], 'rows': [[1, 1798452000, 120, 1, 1], [2, 1798538400, 300, 0, 1], [3, 1798624800, 90, 1, 2]]}
    code = JS_TEST.replace('__HIST__', json.dumps(hist)).replace('__SAMPLE__', json.dumps(sample)).replace('__SCRIPT__', script)
    r = subprocess.run(['node', '-e', code], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-1500:]
    print(r.stdout.strip())


if __name__ == '__main__':
    test_cutboard_tab_links_to_the_sampler_page()
    test_header_buttons()
    test_panel_wiring()
    test_every_open_reloads_and_fetches_skip_the_browser_cache()
    test_layout()
    test_tabs_and_history_file()
    test_page_reads_the_data_branch()
    test_page_logic()
    test_update_button_asks_the_relay_with_the_dragged_lines()
    test_confirm_link_shows_the_numbers_and_sends_the_token_only_on_confirm()
    test_a_used_or_expired_link_changes_nothing()
    test_update_can_be_pressed_again_once_the_phone_was_told()
    test_a_second_notice_tapped_while_the_page_is_open_is_read()
    print('all tollbooth button and page checks passed')
