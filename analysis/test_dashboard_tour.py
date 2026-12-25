"""Checks for the dashboard's tutorial button.

The header holds one small `Tutorial` button. It is bright and pulsing until the visitor has taken the tutorial, then
goes quiet; it pulses again when the tutorial was revised or more rows are certified than at the last visit. There is no
callout. The Exclusions tab is gone (the heat-map box still links to the explorer).

Run: python3 analysis/test_dashboard_tour.py
"""
import os
import re
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HTML = open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8').read()


def test_static_wiring():
    header = HTML[HTML.index('<header>'):HTML.index('</header>')]
    assert re.search(r'<a id="tourBtn" class="tour-btn" href="intro.html"', header), 'the tutorial button is missing from the header'
    assert 'exclusion_library.html' not in header, 'the Exclusions tab should be gone from the header'
    # the grid box still links to the explorer
    assert re.search(r'class="heat-hint" href="exclusion_library.html"', HTML)
    # no callout any more
    for needle in ('tourCallout', 'tour-callout', 'tcGo', 'tcNo', 'maybeShowTour'):
        assert needle not in HTML, needle + ' should be gone'
    # a calm look for a visitor who has taken it, and a short label so the orchestrator bar keeps its row
    assert re.search(r'\.tour-btn\.calm \{[^}]*animation:none', HTML)
    assert '>▶ Tutorial</a>' in HTML
    # in the header it is sized like the tab buttons, and the orchestrator box cannot be squeezed below one line
    assert re.search(r'\.top-row \.tour-btn \{[^}]*font-size:\.74rem', HTML)
    assert re.search(r'\.orch-bar\{[^}]*min-width:min\(100%,445px\)', HTML)
    # it pulses, and stops pulsing for people who ask for less motion
    assert '@keyframes tourPulse' in HTML
    assert re.search(r'prefers-reduced-motion: reduce\) \{ \.tour-btn \{ animation:none', HTML)
    # storage can be blocked: every access is inside try/catch
    assert 'localStorage.getItem(TOUR_KEY)' in HTML and 'catch (e) { ok = false; }' in HTML


JS_TEST = r"""
__FUNCS__
const eq = (a, b, m) => { if (JSON.stringify(a) !== JSON.stringify(b)) { console.error('FAIL ' + m, JSON.stringify(a), JSON.stringify(b)); process.exit(1); } };
const st = (rev, rows) => JSON.stringify({ rev, rows });
let r;
r = tourDue(null, 1, 6);               eq([r.due, r.first], [true, true], 'first visit ever');
r = tourDue('not json', 1, 6);         eq([r.due, r.first], [true, true], 'garbage counts as first');
r = tourDue('{"rev":"x"}', 1, 6);      eq([r.due, r.first], [true, true], 'missing rev counts as first');
r = tourDue(st(1, 6), 1, 6);           eq([r.due], [false], 'same rev, same rows: stay quiet');
r = tourDue(st(1, 6), 1, 7);           eq([r.due, r.first, r.newRows], [true, false, 1], 'one more certified row');
r = tourDue(st(1, 6), 1, 9);           eq([r.due, r.newRows], [true, 3], 'three more rows');
r = tourDue(st(1, 8), 1, 6);           eq([r.due, r.newRows], [false, 0], 'fewer rows never prompts');
r = tourDue(st(1, 6), 2, 6);           eq([r.due, r.revised, r.newRows], [true, true, 0], 'tutorial revised');
r = tourDue(st(1, 6), 1, null);        eq([r.due], [false], 'rows not loaded: no false alarm');
r = tourDue(st(1, null), 1, 6);        eq([r.due], [false], 'no stored rows: no false alarm');
r = tourDue(st(0, 6), 1, 6);           eq([r.due, r.revised], [true, true], 'older rev');
console.log('[ok] tourDue');
"""


def test_tour_due():
    if not shutil.which('node'):
        print('[skip] node unavailable')
        return
    m = re.search(r'// <tour-due>\n(.*?)// </tour-due>', HTML.replace('\r\n', '\n'), re.S)
    assert m, 'tourDue not found in dashboard.html'
    r = subprocess.run(['node', '-e', JS_TEST.replace('__FUNCS__', m.group(1))], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    print(r.stdout.strip())


if __name__ == '__main__':
    test_static_wiring()
    test_tour_due()
    print('all tutorial-callout checks passed')
