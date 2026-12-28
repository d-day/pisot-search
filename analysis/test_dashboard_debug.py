"""The dashboard's layout-jump log (docs/dashboard_debug.js) records what moves the page, and never touches the page.

Run: python3 analysis/test_dashboard_debug.py

It exists because the page was seen to scroll by a screen on an iPad with no touch, and no desktop run reproduced it.
The real script runs in node against a fake window and document. The checks:
  * it is always on: ?debug=0 does nothing, there is no Off button, and an Off saved by an earlier version is cleared;
  * a run of scrolling is one line, labelled touching, after touch, or UNPROMPTED (no input for 3 s), with its events,
    peak step, redraws, slow frames and jerks; a touch on the panel is not input;
  * a frame whose movement suddenly changes while nothing touches the page is a JERK line with the last steps and the
    time since the last redraw, but not at the page's ends (the rubber band) and not while a finger is down;
  * a slow frame during a scroll is a JANK line, and a slow redraw of the page is a RENDER line (the page's render()
    is wrapped to time it);
  * a block's height change is logged with where it lies (above, across or below the top of the screen), the
    first report of a block is only its starting size, and a change under 1 px is ignored;
  * the log survives a reload (a second LOAD line, numbered, with the gap), and is capped;
  * timers that stop for seconds are logged as a stall;
  * the pill counts unprompted scrolls, the panel shows the lines, Clear empties them, Close keeps the pill;
  * the page names the script once, calls it only behind a typeof guard, and does not need it to load.
Skipped, and says so, where node is missing.
"""
import json
import os
import shutil
import subprocess
import sys

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEBUG = os.path.join(REPO, 'docs', 'dashboard_debug.js')
PAGE = os.path.join(REPO, 'docs', 'dashboard.html')

# A fake window: manual clock and timers, listeners kept by type, and a ResizeObserver the test drives.
FAKE = r"""
const D = require(process.argv[1]);
class El {
  constructor(tag) { this.tagName = tag; this.children = []; this.style = {}; this.listeners = {}; this.parentNode = null;
    this._text = ''; this.scrollTop = 0; this.clientHeight = 100; this.scrollHeight = 100; this.classList = []; this.id = ''; }
  appendChild(c) { c.parentNode = this; this.children.push(c); return c; }
  removeChild(c) { this.children = this.children.filter(x => x !== c); c.parentNode = null; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  removeEventListener(type, fn) { this.listeners[type] = (this.listeners[type] || []).filter(f => f !== fn); }
  set textContent(v) { this._text = v; if (v === '') this.children = []; }
  get textContent() { return this._text + this.children.map(c => c.textContent).join('\n'); }
  click() { for (const f of this.listeners.click || []) f({}); }
}
function env(over) {
  over = over || {};
  const e = { t: 1800000000000, timers: [], frames: [], store: over.store || {}, saved: 0 };
  const lis = {};
  const win = {
    scrollY: 0, innerHeight: 1180, innerWidth: 820, devicePixelRatio: 2, location: { search: over.search || '' },
    navigator: { userAgent: 'FakeSafari', clipboard: { writeText: () => Promise.resolve() } },
    performance: { getEntriesByType: () => [{ type: over.nav || 'navigate' }], now: () => e.t },
    localStorage: { getItem: k => (k in e.store ? e.store[k] : null), setItem: (k, v) => { e.store[k] = String(v); e.saved++; }, removeItem: k => { delete e.store[k]; } },
    addEventListener(type, fn) { (lis[type] = lis[type] || []).push(fn); },
    removeEventListener(type, fn) { lis[type] = (lis[type] || []).filter(f => f !== fn); },
    setTimeout(fn, ms) { const o = { fn, at: e.t + ms, every: 0 }; e.timers.push(o); return o; },
    setInterval(fn, ms) { const o = { fn, at: e.t + ms, every: ms }; e.timers.push(o); return o; },
    clearTimeout(o) { e.timers = e.timers.filter(x => x !== o); },
    requestAnimationFrame(fn) { e.frames.push(fn); return e.frames.length; },
    clearInterval(o) { e.timers = e.timers.filter(x => x !== o); },
    ResizeObserver: class { constructor(cb) { e.ro = this; this.cb = cb; this.els = []; } observe(el) { this.els.push(el); } disconnect() { this.gone = true; } },
    visualViewport: null,
  };
  const docLis = {};
  const doc = { body: new El('body'), documentElement: new El('html'), visibilityState: 'visible',
    createElement: t => new El(t), querySelectorAll: () => e.blocks,
    addEventListener(type, fn) { (docLis[type] = docLis[type] || []).push(fn); }, removeEventListener() {} };
  doc.documentElement.scrollHeight = 2000;
  e.blocks = [];
  e.win = win; e.doc = doc;
  e.fire = (type, ev) => { for (const f of (lis[type] || []).slice()) f(ev || {}); };
  e.fireDoc = (type, ev) => { for (const f of (docLis[type] || []).slice()) f(ev || {}); };
  e.advance = ms => { e.t += ms; for (const o of e.timers.slice()) if (o.at <= e.t) { if (o.every) o.at = e.t + o.every; else e.timers = e.timers.filter(x => x !== o); o.fn(); } };
  e.scroll = y => { win.scrollY = y; e.fire('scroll'); };
  // a frame: time passes, then the page's animation-frame callbacks run
  e.frame = ms => { e.t += ms; const fs = e.frames.splice(0); for (const f of fs) f(); };
  // the page's render(), as the page hands it over to be wrapped; running it takes ms of fake time
  e.page = { renderCalls: 0 };
  e.hook = wrap => { e.wrapped = wrap(function () { e.page.renderCalls++; e.t += e.renderCost || 0; }); };
  e.mountHooked = () => D.mount({ win, doc, now: () => e.t, getLastRender: () => e.t - 300, hookRender: e.hook });
  e.mount = () => D.mount({ win, doc, now: () => e.t, getLastRender: () => e.t - 300 });
  e.hold = { deferred: 0 };
  e.mountHeld = () => D.mount({ win, doc, now: () => e.t, getLastRender: () => e.t - 300, getHold: () => e.hold });
  e.block = (id, h, top) => { const el = new El('section'); el.id = id; el.rect = { height: h, top, bottom: top + h }; el.getBoundingClientRect = () => el.rect; e.blocks.push(el); return el; };
  e.report = (el, h, top) => { el.rect = { height: h, top, bottom: top + h }; e.ro.cb([{ target: el }]); };
  return e;
}
const out = {};
"""


def run(body, *args):
    r = subprocess.run(['node', '-e', FAKE + body + '\nconsole.log(JSON.stringify(out));', DEBUG.replace('\\', '/'), *args],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_always_on():
    got = run(r"""
    const s = { pisotDebugOff: '1' };            // an Off that an earlier version saved on this device
    const st = { getItem: k => (k in s ? s[k] : null), setItem: (k, v) => { s[k] = String(v); }, removeItem: k => { delete s[k]; } };
    out.stale_off = D.wanted('', st);
    out.stale_cleared = !('pisotDebugOff' in s);
    out.zero = D.wanted('?debug=0', st);
    out.word = D.wanted('?debug=off', st);
    out.nothing_saved = !('pisotDebugOff' in s);
    out.no_storage = D.wanted('', { removeItem() { throw new Error('private mode'); } });
    out.mounted_with_stale_off = (() => { const x = env({ store: { pisotDebugOff: '1' } }); return x.mount() !== null && !('pisotDebugOff' in x.store); })();
    out.mounted_with_zero = env({ search: '?debug=0' }).mount() !== null;
    """)
    assert all(v is True for v in got.values()), got
    print('[ok] debug log: always on; a saved Off is cleared; ?debug=0 does nothing')


def test_the_log_says_whether_the_scroll_hold_ran():
    got = run(r"""
    const none = env(); const d0 = none.mount();                 // a page without the hold (an older page)
    out.load_missing = D.format(d0.log.entries.find(x => x.kind === 'load'));
    const e = env(); const d = e.mountHeld();                    // a page with the hold
    out.load_on = D.format(d.log.entries.find(x => x.kind === 'load'));
    e.scroll(100); e.hold.deferred = 3; e.scroll(140); e.advance(300);   // the hold kept three redraws back in this run
    e.scroll(400); e.advance(300);                                        // a second run: nothing held
    const runs = d.log.entries.filter(x => x.kind === 'scroll').map(D.format);
    out.first = runs[0]; out.second = runs[1];
    const o = none; o.scroll(100); o.scroll(140); o.advance(300);
    out.old = D.format(d0.log.entries.filter(x => x.kind === 'scroll')[0]);
    """)
    assert 'scroll hold missing' in got['load_missing'], got
    assert 'scroll hold on' in got['load_on'], got
    assert ' · held 3 · ' in got['first'] and ' · held 0 · ' in got['second'], got
    assert 'held' not in got['old'], got   # no hold, no "held" field: an old page's lines read as before
    print('[ok] debug log: LOAD says scroll hold on / missing; each SCROLL line says how many redraws it held back')


def test_a_page_without_a_dom_is_left_alone():
    got = run(r"""
    const e = env();
    out.no_body = D.mount({ win: e.win, doc: { body: null, documentElement: {} }, now: () => 0 });
    out.no_create = D.mount({ win: e.win, doc: { body: {}, documentElement: {} }, now: () => 0 });
    """)
    assert got['no_body'] is None and got['no_create'] is None, got
    print('[ok] debug log: a page with no DOM to watch: mount returns nothing and the page is untouched')


def test_scroll_is_labelled_by_what_touched_the_page():
    got = run(r"""
    const e = env(); const d = e.mount(); const lines = () => d.log.entries.filter(x => x.kind === 'scroll');
    e.fire('touchstart', { target: {}, touches: [{ clientY: 500 }] });
    e.scroll(300); e.advance(300);                        // finger down: the run ends after 250 ms of quiet
    e.fire('touchend', { target: {}, changedTouches: [{ clientY: 400 }] });
    e.advance(1000); e.scroll(700); e.advance(300);       // 1.3 s after the finger lifted: momentum
    e.advance(5000); e.scroll(120); e.advance(300);       // nothing touched the page for 5 s
    e.advance(2000); e.scroll(120); e.advance(300);       // same place: no run
    out.lines = lines().map(x => ({ from: x.from, to: x.to, touching: x.touching, unprompted: x.unprompted, ago: x.ago, events: x.events }));
    out.jumps = d.jumps();
    out.text = d.log.text();
    """)
    first, second, third = got['lines']
    assert first['touching'] and not first['unprompted'], first
    assert not second['touching'] and not second['unprompted'] and second['ago'] == 1000, second
    assert third['unprompted'] and (third['from'], third['to']) == (700, 120), third
    assert len(got['lines']) == 3, 'an unchanged position must not make a run'
    assert got['jumps'] == 1
    assert 'UNPROMPTED' in got['text'] and 'after touch 1.0s' in got['text'] and 'touching' in got['text'], got['text']
    print('[ok] debug log: a run is touching / after touch / UNPROMPTED, and an unchanged position is no run')


def test_a_touch_on_the_panel_is_not_input():
    got = run(r"""
    const e = env(); const d = e.mount();
    const onPanel = { target: { closest: s => (s === '#pisotDbg' ? {} : null) } };
    e.fire('touchstart', onPanel); e.fire('touchend', onPanel); e.fire('wheel', onPanel);
    e.advance(100); e.scroll(900); e.advance(300);
    out.last = d.log.entries.filter(x => x.kind === 'scroll').pop();
    out.touches = d.log.entries.filter(x => x.kind === 'touch').length;
    """)
    assert got['last']['unprompted'] is True and got['touches'] == 0, got
    print('[ok] debug log: touching the panel itself does not excuse a scroll')


def test_a_run_of_scrolling_is_one_line_with_its_numbers():
    got = run(r"""
    const e = env(); const d = e.mountHooked();
    e.fire('touchstart', { target: {}, touches: [{ clientY: 500 }] }); e.fire('touchend', { target: {}, changedTouches: [{ clientY: 400 }] });
    for (const y of [10, 50, 90, 120, 140, 150]) { e.advance(16); e.scroll(y); }   // 6 frames, biggest step 40
    e.advance(100); e.scroll(152);                                              // 100 ms later: still the same run
    e.advance(1000); e.scroll(0);                                               // a second run
    e.advance(300);
    out.runs = d.log.entries.filter(x => x.kind === 'scroll').map(x => [x.from, x.to, x.events, x.peak, x.dur]);
    out.pill = d.panel.children[0].textContent;
    """)
    assert got['runs'] == [[0, 152, 7, 40, 180], [152, 0, 1, 152, 0]], got
    print('[ok] debug log: events less than 250 ms apart are one run: from, to, events, peak step, duration')


def test_a_sudden_change_while_nothing_touches_the_page_is_a_jerk():
    got = run(r"""
    const e = env(); e.win.scrollY = 1000; const d = e.mountHooked();     // the page is already scrolled when the log starts
    e.fire('touchstart', { target: {}, touches: [{ clientY: 500 }] }); e.fire('touchend', { target: {}, changedTouches: [{ clientY: 400 }] });
    e.doc.documentElement.scrollHeight = 5000;
    let y = 1000;
    for (const step of [30, 28, 26, 24, 22, 20, 90, 18, 16]) { e.advance(16); y += step; e.scroll(y); }   // momentum, then one frame of 90
    for (const step of [-8, 8, 6]) { e.advance(16); y += step; e.scroll(y); }                          // a reversal of 8 against 6
    e.advance(300); e.advance(600);                   // the run ends, then the pill repaints
    const jerks = d.log.entries.filter(x => x.kind === 'jerk');
    out.jerks = jerks.map(x => ({ y: x.y, steps: x.steps, dt: x.dt }));
    out.run = d.log.entries.filter(x => x.kind === 'scroll')[0].jerks;
    out.text = d.log.text();
    out.pill = d.panel.children[0].textContent;
    """)
    assert [j['steps'][-1] for j in got['jerks']] == [90, -8, 8], got['jerks']
    assert got['jerks'][0]['steps'][:-1] == [30, 28, 26, 24, 22, 20], 'the last steps before it are kept'
    assert got['run'] == 3 and 'JERK y=' in got['text'] and ' 3 jerks' in got['pill'], got
    print('[ok] debug log: a jump of three times the last step, or a reversal, is a JERK line with the last steps')


def test_no_jerk_at_the_ends_of_the_page_or_under_a_finger():
    got = run(r"""
    const e = env(); const d = e.mountHooked();
    e.doc.documentElement.scrollHeight = 2000;                  // the page ends at y=1180 on a 1180 px screen: max 820
    e.fire('touchstart', { target: {}, touches: [{ clientY: 500 }] });
    let y = 100;
    for (const step of [5, 5, 5, 5, 5, 60, -40]) { e.advance(16); y += step; e.scroll(y); }      // a finger moves any way it likes
    e.fire('touchend', { target: {}, changedTouches: [{ clientY: 400 }] }); e.advance(1000);
    y = 800;
    for (const step of [4, 4, 4, 4, 4, 30, -26, -20]) { e.advance(16); y += step; e.scroll(y); }  // past the end: the rubber band
    e.advance(300);
    out.jerks = d.log.entries.filter(x => x.kind === 'jerk').length;
    """)
    assert got['jerks'] == 0, got
    print('[ok] debug log: no JERK while a finger is down or in the rubber band past the page\'s ends')


def test_slow_frames_and_slow_redraws():
    got = run(r"""
    const e = env(); const d = e.mountHooked();
    e.fire('touchstart', { target: {}, touches: [{ clientY: 500 }] }); e.fire('touchend', { target: {}, changedTouches: [{ clientY: 400 }] });
    e.scroll(10);                       // the run starts and the frame watch with it
    e.frame(16);                        // a normal frame
    e.renderCost = 90; e.wrapped();     // a redraw of 90 ms inside the next frame
    e.frame(10);                        // frame gap now 16+... measured from the last frame
    e.renderCost = 5; e.wrapped();      // a fast redraw: no RENDER line
    e.frame(20);
    e.advance(300);
    const t = d.log.text();
    out.render = d.log.entries.filter(x => x.kind === 'render').map(x => [x.ms, x.scrolling]);
    out.jank = d.log.entries.filter(x => x.kind === 'jank').map(x => [x.gap, x.redraw]);
    out.run = d.log.entries.filter(x => x.kind === 'scroll')[0];
    out.calls = e.page.renderCalls;
    """)
    assert got['render'] == [[90, True]], got['render']
    assert got['jank'] == [[100, True]], got['jank']
    assert got['run']['renders'] == 2 and got['run']['renderMs'] == 95 and got['run']['jank'] == 1, got['run']
    assert got['calls'] == 2, 'the wrapped render still runs the page\'s own render'
    print('[ok] debug log: a 90 ms redraw is a RENDER line, a 100 ms frame in a scroll is a JANK line, runs count both')


def test_no_frame_watch_outside_a_scroll():
    got = run(r"""
    const e = env(); const d = e.mountHooked();
    e.frame(500); e.frame(500);          // nothing scrolling: no watch, no line
    out.jank = d.log.entries.filter(x => x.kind === 'jank').length;
    out.frames = e.frames.length;
    """)
    assert got['jank'] == 0 and got['frames'] == 0, got
    print('[ok] debug log: no animation-frame watch runs while the page is not scrolling')


def test_block_sizes_and_where_they_are():
    got = run(r"""
    const e = env();
    const top = e.block('heatGrid', 0, -500), mid = e.block('actList', 100, 800), above = e.block('orchBar', 40, -300), across = e.block('svcGrid', 700, -200);
    const d = e.mount();
    for (const [el, h, t] of [[top, 0, -500], [mid, 100, 800], [above, 40, -300], [across, 700, -200]]) e.report(el, h, t);   // starting sizes
    e.report(above, 40.4, -300);              // under 1 px: nothing
    e.report(above, 140, -300);               // bottom -160: above the screen
    e.report(across, 900, -200);              // bottom 700, top -200: across the top
    e.report(mid, 300, 800);                  // below
    const root = d.panel && e.ro.els.includes(e.doc.documentElement);
    e.doc.documentElement.rect = { height: 2000, top: 0, bottom: 2000 }; e.doc.documentElement.getBoundingClientRect = () => e.doc.documentElement.rect;
    e.ro.cb([{ target: e.doc.documentElement }]);                 // first report of the page: its starting size
    e.doc.documentElement.rect = { height: 2300, top: 0, bottom: 2300 };
    e.ro.cb([{ target: e.doc.documentElement }]);
    out.blocks = d.log.entries.filter(x => x.kind === 'block').map(x => [x.label, x.from, x.to, x.where]);
    out.docs = d.log.entries.filter(x => x.kind === 'doc').map(x => [x.from, x.to]);
    out.observed = e.ro.els.length;
    out.root = root;
    """)
    assert got['blocks'] == [['#orchBar', 40, 140, 'above'], ['#svcGrid', 700, 900, 'across'], ['#actList', 100, 300, 'below']], got
    assert got['docs'] == [[2000, 2300]], got
    assert got['observed'] == 5 and got['root'], 'the page and each block must be observed'
    print('[ok] debug log: block changes say above / across / below the top of the screen; first reports and <1 px are not lines')


def test_the_log_survives_a_reload_and_is_capped():
    got = run(r"""
    const store = {};
    const a = env({ store }); const da = a.mount();
    a.advance(1000); a.scroll(500); a.advance(1000);              // the timer saves
    a.fire('pagehide', { persisted: false });
    const b = env({ store, nav: 'reload' }); b.t = a.t + 4000; const db = b.mount();
    const loads = db.log.entries.filter(x => x.kind === 'load').map(x => [x.n, x.nav, x.gap]);
    out.loads = loads;
    out.kept_scroll = db.log.entries.some(x => x.kind === 'scroll' && x.to === 500);
    for (let i = 0; i < 400; i++) { b.advance(500); b.fire('error', { message: 'e' + i }); }
    out.cap = db.log.entries.length;
    out.newest = db.log.entries[db.log.entries.length - 1].msg;
    """)
    assert [l[:2] for l in got['loads']] == [[1, 'navigate'], [2, 'reload']], got
    assert got['loads'][1][2] is not None and 3000 <= got['loads'][1][2] <= 6000, got
    assert got['kept_scroll'], 'lines of the earlier load must still be there'
    assert got['cap'] == 300 and got['newest'] == 'e399', got
    print('[ok] debug log: lines kept over a reload, LOAD #2 nav=reload with the gap, capped at 300')


def test_stalled_timers_are_logged():
    got = run(r"""
    const e = env(); const d = e.mount();
    e.advance(500); e.advance(500);              // on time
    e.advance(7000);                             // the page was suspended
    out.stalls = d.log.entries.filter(x => x.kind === 'stall').map(x => x.gap);
    """)
    assert got['stalls'] == [7000], got
    print('[ok] debug log: timers late by seconds are a STALL line')


def test_page_life_and_errors():
    got = run(r"""
    const e = env(); const d = e.mount();
    e.doc.visibilityState = 'hidden'; e.fireDoc('visibilitychange');
    e.doc.visibilityState = 'visible'; e.fireDoc('visibilitychange');
    e.fire('pageshow', { persisted: true }); e.fireDoc('freeze'); e.fireDoc('resume');
    e.fire('error', { message: 'boom' }); e.fire('unhandledrejection', { reason: new Error('nope') });
    e.fire('resize'); e.advance(1000); e.fire('orientationchange');
    out.text = d.log.text();
    """)
    for want in ('visibilitychange → hidden', 'visibilitychange → visible', 'pageshow persisted=true', 'frozen by the browser',
                 'resumed', 'ERROR boom', 'unhandled rejection: nope', 'VIEWPORT resize', 'VIEWPORT orientationchange'):
        assert want in got['text'], (want, got['text'])
    print('[ok] debug log: hidden, shown, frozen, restored, errors and viewport changes are lines')


def test_the_panel():
    got = run(r"""
    const e = env({ store: {} }); const d = e.mount();
    const pill = d.panel.children[0], body = d.panel.children[1];
    const text = () => pill.textContent;
    e.advance(1000); e.scroll(800);                        // unprompted
    e.advance(300); e.advance(600);                        // the run ends, then the panel repaints
    out.pill = text();
    out.closed = body.style.display !== 'block';   // it starts closed (display:none in its cssText)
    pill.click(); out.opened = body.style.display;
    out.shows_unprompted = body.children[1].textContent.includes('UNPROMPTED');
    const buttons = body.children[0].children;             // Copy, Clear, Close
    out.buttons = buttons.map(b => b.textContent);
    buttons[1].click(); e.advance(600);
    out.cleared = d.log.entries.length; out.pill_after_clear = text();
    buttons[2].click();                                    // Close: the log folds away, the pill stays
    out.pill_stays = d.panel.parentNode !== null && body.style.display !== 'block';
    e.scroll(100); e.advance(300); out.still_logging = d.log.entries.length;
    out.nothing_saved_as_off = e.store.pisotDebugOff === undefined;
    """)
    assert got['pill'].startswith('🐞 1 unprompted'), got['pill']
    assert got['closed'] is True and got['opened'] == 'block' and got['shows_unprompted']
    assert got['buttons'] == ['Copy', 'Clear', 'Close'], got['buttons']
    assert got['cleared'] == 0 and got['pill_after_clear'].startswith('🐞 0 unprompted'), got
    assert got['pill_stays'] and got['still_logging'] >= 1 and got['nothing_saved_as_off'], got
    print('[ok] debug log: pill counts unprompted scrolls; Clear empties; Close folds the log and the pill stays')


def test_the_page_wires_it_in_safely():
    with open(PAGE, encoding='utf-8') as f:
        html = f.read()
    assert html.count('<script src="dashboard_debug.js"></script>') == 1, 'the page must name the script once'
    call = ("if (typeof PisotDebug !== 'undefined') PisotDebug.mount({ getLastRender: () => lastRender, getHold: () => scrollStats, "
            "hookRender: wrap => { render = wrap(render); } });")
    assert html.count(call) == 1, 'the page must call it once, only behind a typeof guard'
    assert html.count('PisotDebug') == 2, 'nothing else on the page may depend on the log'
    with open(DEBUG, encoding='utf-8') as f:
        src = f.read()
    assert 'fetch(' not in src and 'XMLHttpRequest' not in src and 'sendBeacon' not in src and 'WebSocket' not in src, \
        'the log sends nothing anywhere'
    assert 'position:fixed' in src, 'the panel must be out of the page flow'
    print('[ok] page: one script tag, one guarded call, nothing else depends on it; the script sends nothing')


if __name__ == '__main__':
    if not shutil.which('node'):
        print('test_dashboard_debug: SKIPPED (node is not installed)')
        sys.exit(0)
    test_always_on()
    test_the_log_says_whether_the_scroll_hold_ran()
    test_a_page_without_a_dom_is_left_alone()
    test_scroll_is_labelled_by_what_touched_the_page()
    test_a_touch_on_the_panel_is_not_input()
    test_a_run_of_scrolling_is_one_line_with_its_numbers()
    test_a_sudden_change_while_nothing_touches_the_page_is_a_jerk()
    test_no_jerk_at_the_ends_of_the_page_or_under_a_finger()
    test_slow_frames_and_slow_redraws()
    test_no_frame_watch_outside_a_scroll()
    test_block_sizes_and_where_they_are()
    test_the_log_survives_a_reload_and_is_capped()
    test_stalled_timers_are_logged()
    test_page_life_and_errors()
    test_the_panel()
    test_the_page_wires_it_in_safely()
    print('test_dashboard_debug: all passed')
