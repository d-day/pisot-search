"""The Fable observatory on the dashboard: a fuel pill, a note under the selected cell, and a spotlight.

All three come from two optional public files (status_fable.json, status_fable_dossiers.json) and stay hidden
without them. The note says it is AI-written and unreviewed, shows the counted facts apart from it, and escapes
everything the model wrote. A stale or stopped feed is said so, not hidden.

Run: python3 analysis/test_dashboard_fable.py

Renders the real docs/dashboard.html in node (analysis/dashboard_page.js).
Skipped, and says so, where node is missing.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_test_runs as tr  # noqa: E402

NOW = tr.NOW


def _status(spent=42.4, state='ok', age_s=60, spotlight=None):
    return {'schema': 1, 'updated_ts': NOW // 1000 - age_s, 'spotlight': spotlight or [],
            'week': {'week_start': '2026-12-21', 'spent_usd': spent, 'calls': 17, 'cap_usd': 100,
                     'hard_stop_usd': 95, 'pace_usd_today': 33.9, 'room_usd': 3.0, 'state': state}}


def _dossiers(text='Quiet cell. <b>no</b> survivors.', stale=False):
    facts = {'quadrants_recorded': 4, 'candidates_enumerated': 12, 'survivors_by_status': {'BUDGET_EXCEEDED': 1, 'EMPTY': 2},
             'survivors_undecided': 1, 'row_certified': False}
    return {'schema': 1, 'ai_written': True, 'reviewed': False,
            'cells': {'13-3': {'facts': facts, 'narrative': text, 'stale': stale, 'model': 'm', 'written_ts': 1}}}


def _fable(pages, i=0):
    return pages[i]['fable']


def test_hidden_without_the_files():
    pages = tr.render({'now': NOW})
    if pages is None:
        return
    f = _fable(pages)
    assert f['fuel']['hidden'] and f['dossier']['hidden'] and f['spotlight']['hidden'], f
    print('[ok] fable: pill, note and spotlight stay hidden without the files')


def test_fuel_pill_shows_spend_and_pace():
    pages = tr.render({'now': NOW, 'fable': {'status': _status(), 'dossiers': None}},
                      {'now': NOW, 'fable': {'status': _status(spent=60, state='paced'), 'dossiers': None}},
                      {'now': NOW, 'fable': {'status': _status(spent=95.2, state='stopped'), 'dossiers': None}},
                      {'now': NOW, 'fable': {'status': _status(age_s=7 * 3600), 'dossiers': None}})
    if pages is None:
        return
    ok, paced, stopped, stale = (_fable(pages, i)['fuel'] for i in range(4))
    assert not ok['hidden'] and '$42/$100 wk' in ok['html'] and 'width:42%' in ok['html'], ok
    assert ok['cls'] == 'fable-fuel', ok['cls']
    assert 'spend, week of 2026-12-21: $42.40 of $100 cap, 17 calls' in ok['title'], ok['title']
    assert paced['cls'] == 'fable-fuel paced' and 'Waiting for the pace' in paced['title'], paced
    assert stopped['cls'] == 'fable-fuel stopped' and 'Stopped at the hard stop' in stopped['title'], stopped
    assert stale['cls'] == 'fable-fuel stale' and 'Last published' in stale['title'], stale
    print('[ok] fable: the pill shows spend of the cap, and says paced, stopped or stale')


def test_a_note_for_the_selected_cell_is_labelled_and_escaped():
    pages = tr.render({'now': NOW, 'fable': {'status': _status(), 'dossiers': _dossiers()}})
    if pages is None:
        return
    d = _fable(pages)['dossier']
    assert not d['hidden'], d
    assert "Fable's note · AI-written, unreviewed" in d['html'], d['html']
    assert '&lt;b&gt;no&lt;/b&gt;' in d['html'] and '<b>no</b>' not in d['html'], 'the model text must be escaped'
    assert 'counted: 4 quadrants recorded · 12 candidates' in d['html'], d['html']
    assert '1 BUDGET_EXCEEDED, 2 EMPTY' in d['html'] and '<b>1 undecided</b>' in d['html'], d['html']
    assert 'certified' not in d['html'].lower().replace('not reviewed', ''), 'the note never speaks for the grid'
    print('[ok] fable: the note is labelled AI-written, escaped, and shows the counted facts apart')


def test_a_cell_without_a_note_hides_the_box_and_a_stale_note_says_so():
    other = _dossiers()
    other['cells'] = {'9-9': other['cells']['13-3']}
    pages = tr.render({'now': NOW, 'fable': {'status': _status(), 'dossiers': other}},
                      {'now': NOW, 'fable': {'status': _status(), 'dossiers': _dossiers(stale=True)}})
    if pages is None:
        return
    assert _fable(pages, 0)['dossier']['hidden']
    assert 'older than the counts' in _fable(pages, 1)['dossier']['html']
    print('[ok] fable: no note, no box; a note older than its counts says so')


RELAY = 'wss://pisot-relay.example.workers.dev/ws'


def test_ask_is_hidden_until_the_relay_is_known():
    pages = tr.render({'now': NOW}, {'now': NOW, 'relay': RELAY})
    if pages is None:
        return
    assert _fable(pages, 0)['ask']['hidden'], 'no relay address, no Ask box'
    ask = _fable(pages, 1)['ask']
    assert not ask['hidden'] and 'Ask Fable 🔒' in ask['html'], ask
    assert 'type="password"' in ask['html'] and 'maxlength="1000"' in ask['html'], ask['html']
    assert ask['label'] == 't=13 · L=3', ask['label']
    print('[ok] ask: hidden without a relay address, then a locked form for the selected cell')


def test_ask_posts_to_the_relays_ask_path_with_the_cells_counted_facts_only():
    pages = tr.render({'now': NOW, 'relay': RELAY, 'fable': {'status': _status(), 'dossiers': _dossiers()}})
    if pages is None:
        return
    fns = _fable(pages)['askFns']
    assert fns['url'] == 'https://pisot-relay.example.workers.dev/ask', fns['url']
    assert fns['bad'] is None
    p = fns['payload']
    assert p['question'] == 'why?' and p['cell'] == {'t': 13, 'L': 3}, p
    assert '"survivors_undecided":1' in p['context'] and 'Quiet cell' not in p['context'], 'facts only, never the model note'
    assert fns['delta'] == ['hi', '', ''], fns['delta']
    print('[ok] ask: the request goes to /ask with the counted facts, not the note; only text deltas are shown')


def test_spotlight_only_links_to_this_repository():
    items = [{'kind': 'barrier', 'cell': '14-6', 'title': 'Open <i>LP</i> point', 'text': 'x', 'witness_checks': 40,
              'pr_url': 'https://github.com/d-day/pisot-search/pull/1'},
             {'kind': 'audit', 'title': 'bad link', 'text': 'y', 'pr_url': 'https://evil.example/x'}]
    pages = tr.render({'now': NOW, 'fable': {'status': _status(spotlight=items), 'dossiers': None}})
    if pages is None:
        return
    s = _fable(pages)['spotlight']
    assert not s['hidden'] and 'found by Fable, unreviewed' in s['html'], s
    assert 'Open &lt;i&gt;LP&lt;/i&gt; point' in s['html'], s['html']
    assert 'checked against 40 known Pisot witnesses' in s['html'], s['html']
    assert s['html'].count('href=') == 1 and 'evil.example' not in s['html'], s['html']
    print('[ok] fable: the spotlight escapes text and links only to this repository')


if __name__ == '__main__':
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
