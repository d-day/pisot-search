"""The dashboard does not redraw while a finger is on the page or a swipe is still coasting.

Run: python3 analysis/test_dashboard_scrollhold.py

Why: a pasted debug log from an iPad (Safari, 1194x802) showed 12 JERK lines: the scroll crept along at 1 to 10 px
per frame, then one frame moved 160 to 200 px. Nine of the twelve had a redraw 49 to 133 ms before them. A redraw
rewrites #heatGrid and #testBoxes with innerHTML, and iPad Safari has no scroll anchoring. The cause is inferred
from that timing; the page height at the jump was not in the log.

The real docs/dashboard.html script runs in node (analysis/dashboard_page.js, "hold" steps) with touch and scroll
events played in:
  * a finger on the page (touchstart to touchend) holds redraws, ticks and relay pulses alike;
  * after the finger lifts, the page keeps holding until SCROLL_SETTLE_MS (350 ms) after the last scroll event;
  * then the next tick redraws (the page catches up);
  * a page that is never left alone (a finger that never lifts) redraws again after SCROLL_HOLD_MAX_MS (10 s);
  * with no scrolling at all nothing is held, and window.pisotScrollHold.deferred stays 0;
  * the two big blocks (#heatGrid, #testBoxes) are rewritten only when their HTML changed;
  * the gate is in one place: holdRender() is still read by uiTick and scheduleRender only.
Skipped, and says so, where node is missing.
"""
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_test_runs as tr  # noqa: E402

NOW = tr.NOW
PAGE = os.path.join(tr.REPO, 'docs', 'dashboard.html')

# the first poll lands at once and the page draws: from here every tick is a redraw that is due
FIRST_DRAW = [
    {'op': 'visible', 'now': NOW, 'v': True},
    {'op': 'tick', 'now': NOW + 1},
    {'op': 'release', 'now': NOW + 2},
]


def play(*ops):
    got = tr.render({'now': NOW, 'hold': FIRST_DRAW + list(ops)})
    if got is None:
        return None
    return {(h['op'], h['now'] - NOW): h for h in got[0]['hold']}


def test_a_swipe_and_its_coasting_hold_the_redraws():
    r = play(
        {'op': 'tick', 'now': NOW + 5000},          # nobody is scrolling: a due redraw happens
        {'op': 'touchstart', 'now': NOW + 6000},
        {'op': 'tick', 'now': NOW + 7000},          # finger down, a redraw is due
        {'op': 'pulse', 'now': NOW + 7050},         # a relay pulse asks for one too
        {'op': 'touchend', 'now': NOW + 7100},
        {'op': 'scroll', 'now': NOW + 7300},        # the swipe coasts
        {'op': 'tick', 'now': NOW + 7500},          # 200 ms after the last scroll event
        {'op': 'tick', 'now': NOW + 7600},          # 300 ms: still inside SCROLL_SETTLE_MS
        {'op': 'tick', 'now': NOW + 7800},          # 500 ms: settled
    )
    if r is None:
        return
    assert r[('tick', 5000)]['redrew'] is True, 'with no scrolling a due tick must redraw'
    assert r[('tick', 7000)]['redrew'] is False, 'a tick must not redraw under a finger'
    assert r[('pulse', 7050)]['redrew'] is False, 'a relay pulse must not redraw under a finger'
    assert r[('tick', 7500)]['redrew'] is False, 'a tick must not redraw while the swipe coasts'
    assert r[('tick', 7600)]['redrew'] is False, 'nor 300 ms after the last scroll event'
    assert r[('tick', 7800)]['redrew'] is True, 'once scrolling has stopped the page catches up'
    print('[ok] scrollhold: no redraw under a finger or while coasting; the page catches up after it settles')


def test_a_pulse_after_the_swipe_redraws():
    r = play(
        {'op': 'scroll', 'now': NOW + 6000},
        {'op': 'pulse', 'now': NOW + 6100},
        {'op': 'pulse', 'now': NOW + 7000},
    )
    if r is None:
        return
    assert r[('pulse', 6100)]['redrew'] is False
    assert r[('pulse', 7000)]['redrew'] is True, 'a pulse after the page has been quiet must draw'
    print('[ok] scrollhold: a relay pulse draws once the page has been quiet')


def test_a_finger_that_never_lifts_does_not_freeze_the_page():
    r = play(
        {'op': 'touchstart', 'now': NOW + 5000},
        {'op': 'tick', 'now': NOW + 6000},          # the first held check starts the 10 s clock
        {'op': 'tick', 'now': NOW + 15_500},        # 9.5 s held: still held
        {'op': 'tick', 'now': NOW + 17_000},        # 11 s held: the page draws what it has
    )
    if r is None:
        return
    assert r[('tick', 6000)]['redrew'] is False and r[('tick', 15_500)]['redrew'] is False, r
    assert r[('tick', 17_000)]['redrew'] is True, 'SCROLL_HOLD_MAX_MS must free the page'
    print('[ok] scrollhold: a hold ends after SCROLL_HOLD_MAX_MS, so the page cannot freeze')


def test_counter_shows_what_the_gate_did():
    r = play(
        {'op': 'tick', 'now': NOW + 5000},
        {'op': 'touchstart', 'now': NOW + 6000},
        {'op': 'tick', 'now': NOW + 7000},
        {'op': 'touchend', 'now': NOW + 7100},
    )
    if r is None:
        return
    assert r[('tick', 5000)]['scrollHold']['deferred'] == 0, 'no scrolling, nothing held'
    after = r[('touchend', 7100)]['scrollHold']
    assert after['deferred'] >= 1 and after['longestMs'] >= 0, after
    print('[ok] scrollhold: window.pisotScrollHold counts the held redraws (0 before any scrolling)')


def test_unchanged_blocks_are_not_rewritten():
    with tr.ProofDir():
        proof = tr._as_feed(tr.ws.collect_state(), NOW)
    pages = tr.render({'now': NOW, 'gcp': proof, 'counts': True}, {'now': NOW, 'gcp': proof, 'counts': True},
                      {'now': NOW + 5, 'gcp': proof, 'counts': True}, {'now': NOW + 10, 'counts': True})
    if pages is None:
        return
    first, again, third, changed = [p['htmlWrites'] for p in pages]
    assert first['written'] == 2 and first['skipped'] == 0, first          # #heatGrid and #testBoxes, the first time
    # The second draw may still change the grid once (the first draw picks the selected cell); the third, with the
    # same feeds five ms later, must leave both blocks alone.
    assert third['written'] == again['written'] and third['skipped'] == again['skipped'] + 2, (again, third)
    assert changed['written'] > third['written'], (third, changed)         # a feed that changes the grid rewrites it
    print('[ok] scrollhold: #heatGrid and #testBoxes are written only when their HTML changed (and counted)')


def test_the_gate_is_in_one_place():
    with open(PAGE, encoding='utf-8') as f:
        html = f.read()
    shipped = html + open(os.path.join(os.path.dirname(PAGE), 'dashboard', 'bootloop.js'), encoding='utf-8').read()  # the scroll gate moved out; the page loads both
    assert len(re.findall(r'^const SCROLL_SETTLE_MS = 350, SCROLL_HOLD_MAX_MS = 10000;', shipped, re.M)) == 1
    assert len(re.findall(r'scrollBusy\(\)', shipped)) == 2, 'scrollBusy() is defined once and read by holdRender once'
    assert len(re.findall(r'holdRender\(\)', shipped)) == 3, 'holdRender() is still read by uiTick and scheduleRender only'
    for ev in ('scroll', 'touchstart', 'touchend', 'touchcancel'):
        assert ("'%s'" % ev) in html, ev
    print('[ok] scrollhold: one gate, folded into holdRender, read by uiTick and scheduleRender')


if __name__ == '__main__':
    if not shutil.which('node'):
        print('test_dashboard_scrollhold: SKIPPED (node is not installed)')
        sys.exit(0)
    test_a_swipe_and_its_coasting_hold_the_redraws()
    test_a_pulse_after_the_swipe_redraws()
    test_a_finger_that_never_lifts_does_not_freeze_the_page()
    test_counter_shows_what_the_gate_did()
    test_unchanged_blocks_are_not_rewritten()
    test_the_gate_is_in_one_place()
    print('test_dashboard_scrollhold: all passed')
