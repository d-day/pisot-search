"""The dashboard does not redraw from nothing, or from stale data, while a poll is still on its way.

Run: python3 analysis/test_dashboard_hold.py

Why: on an iPad (and, as a log showed, on a desktop reload) the page jumped by up to a screen. A redraw that ran while
a poll was in flight drew what the page had: nothing yet, on the first visit, or minutes-old feeds, when the tab came
back from the background (every feed reads as dead, so the test box and banners vanish). The poll's own redraw then
put them back. Measured in WebKit and Chromium against the live feeds with a slow network:
    load:    3 height changes of the page before, 1 after
    resume:  the page shrank by about a screen and grew back before, no change after

The real docs/dashboard.html script runs in node (analysis/dashboard_page.js, "hold" steps) with the network held or let go:
  * first visit: no redraw by the first tick, a second tick, or a relay pulse, until the first poll has landed;
  * back from the background: the same, until that poll has landed;
  * the rest of the time a poll in flight does not stop the page redrawing (ages and pulses keep moving);
  * a poll that never returns frees the page after HOLD_MAX_MS, so the page cannot freeze;
  * the page does this in one place: the gate is read by uiTick and scheduleRender only.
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


def play(*ops):
    got = tr.render({'now': NOW, 'hold': list(ops)})
    if got is None:
        return None
    return got[0]['hold']


def redraws(hold):
    """op -> whether the page redrew at that op, in order, as 'tick@t' style labels."""
    return [(h['op'], h['now'] - NOW, h['redrew']) for h in hold]


def test_first_visit_waits_for_the_first_poll():
    hold = play(
        {'op': 'visible', 'now': NOW + 100, 'v': True}, {'op': 'net', 'v': True},
        {'op': 'tick', 'now': NOW + 1000},      # starts the first poll, which is held
        {'op': 'tick', 'now': NOW + 2000},      # a later tick, poll still in flight
        {'op': 'pulse', 'now': NOW + 2500},     # a relay pulse asks for a redraw
        {'op': 'release', 'now': NOW + 3000},   # the poll lands
    )
    if hold is None:
        return
    r = {(op, t): d for op, t, d in redraws(hold)}
    assert r[('tick', 1000)] is False, 'the tick that starts the first poll must not draw an empty page first'
    assert r[('tick', 2000)] is False, 'a second tick must not draw while the first poll is in flight'
    assert r[('pulse', 2500)] is False, 'a relay pulse must not draw while the first poll is in flight'
    assert r[('release', 3000)] is True, 'the poll landing must draw'
    print('[ok] hold: nothing is drawn by ticks or pulses until the first poll has landed, then it is')


def test_back_from_the_background_waits_for_a_fresh_poll():
    t0 = 100_000
    hold = play(
        {'op': 'visible', 'now': NOW, 'v': True}, {'op': 'tick', 'now': NOW + 1},   # the first poll, answered at once
        {'op': 'release', 'now': NOW + 2},
        {'op': 'visible', 'now': NOW + t0, 'v': False},                              # to the background
        {'op': 'net', 'v': True},
        {'op': 'visible', 'now': NOW + 700_000, 'v': True},                          # back after 11 min: starts a poll
        {'op': 'tick', 'now': NOW + 701_000},
        {'op': 'pulse', 'now': NOW + 701_500},
        {'op': 'release', 'now': NOW + 703_000},
    )
    if hold is None:
        return
    r = {(op, t): d for op, t, d in redraws(hold)}
    assert r[('tick', 701_000)] is False, 'the minutes-old feeds must not be drawn while the poll is on its way'
    assert r[('pulse', 701_500)] is False
    assert r[('release', 703_000)] is True, 'the fresh poll must draw'
    print('[ok] hold: back from the background, nothing is drawn from the old feeds until the new poll lands')


def test_a_poll_in_flight_does_not_stop_the_usual_redraws():
    hold = play(
        {'op': 'visible', 'now': NOW, 'v': True}, {'op': 'tick', 'now': NOW + 1},   # first poll lands (answered at once)
        {'op': 'release', 'now': NOW + 2},
        {'op': 'net', 'v': True},
        {'op': 'tick', 'now': NOW + 600_000},   # time for a poll: starts one, held
        {'op': 'tick', 'now': NOW + 601_000},   # a normal tick while it is in flight
        {'op': 'release', 'now': NOW + 602_000},
    )
    if hold is None:
        return
    r = {(op, t): d for op, t, d in redraws(hold)}
    assert r[('tick', 601_000)] is True, 'in the middle of a visit a poll in flight must not stop the page redrawing'
    print('[ok] hold: in the middle of a visit a poll in flight does not stop the redraws')


def test_a_hung_poll_does_not_freeze_the_page():
    hold = play(
        {'op': 'visible', 'now': NOW, 'v': True}, {'op': 'net', 'v': True},
        {'op': 'tick', 'now': NOW + 1000},      # first poll starts and never answers
        {'op': 'tick', 'now': NOW + 5000},      # inside the limit: held
        {'op': 'tick', 'now': NOW + 10_000},    # past HOLD_MAX_MS (8 s): the page draws what it has
    )
    if hold is None:
        return
    r = {(op, t): d for op, t, d in redraws(hold)}
    assert r[('tick', 5000)] is False and r[('tick', 10_000)] is True, r
    print('[ok] hold: a poll that never returns frees the page after HOLD_MAX_MS')


def test_the_gate_is_in_one_place():
    with open(PAGE, encoding='utf-8') as f:
        html = f.read()
    with open(os.path.join(os.path.dirname(PAGE), 'dashboard', 'bootloop.js'), encoding='utf-8') as f:
        shipped = html + f.read()  # the hold gate moved out; the page loads both
    assert len(re.findall(r'^const HOLD_MAX_MS = 8000;', shipped, re.M)) == 1
    uses = re.findall(r'holdRender\(\)', shipped)
    assert len(uses) == 3, 'holdRender() is read by uiTick (1) and scheduleRender (2) and nowhere else: %d' % len(uses)
    assert len(re.findall(r'^const holdRender = ', shipped, re.M)) == 1, 'and defined once'
    assert 'resuming = true; uiTick();' in html, 'coming back from the background starts the hold'
    assert 'drawn = true; resuming = false' in shipped, 'a finished poll (even a failed one) ends the hold'
    print('[ok] hold: one gate, read by uiTick and scheduleRender; ended by the poll finishing')


if __name__ == '__main__':
    if not shutil.which('node'):
        print('test_dashboard_hold: SKIPPED (node is not installed)')
        sys.exit(0)
    test_first_visit_waits_for_the_first_poll()
    test_back_from_the_background_waits_for_a_fresh_poll()
    test_a_poll_in_flight_does_not_stop_the_usual_redraws()
    test_a_hung_poll_does_not_freeze_the_page()
    test_the_gate_is_in_one_place()
    print('test_dashboard_hold: all passed')
