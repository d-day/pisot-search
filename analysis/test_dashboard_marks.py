"""CI check tying the dashboard's RUN_MARKS table to the kinds of run that can exist.

Run: python3 analysis/test_dashboard_marks.py

The dashboard decides which of a search's marks a run shows from one table, RUN_MARKS, keyed by the
`work` a run writes into its run.json (docs/TEST_RUNS.md, "The shared visuals"). A kind of run that writes a
`work` the table does not list would be drawn as a search, silently. This fails until it has an entry.
"""
import os
import re

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Where a run writes its `work`: the drivers of each kind of run.
EMITTERS = ['muse-resume/pipeline/check_run.py', 'muse-resume/pipeline/certcheck_run.py',
            'muse-resume/pipeline/recheck_run.py', 'rust/certsearch/suite.py', 'cluster/node/program_job.py']
# Historical work kinds kept in RUN_MARKS for archived runs after their driver was removed (#818).
HISTORICAL = {'foreign'}


def page():
    with open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
        html = f.read()
    with open(os.path.join(REPO, 'docs', 'dashboard', 'checkpoint.js'), encoding='utf-8') as f:
        html += f.read()  # RUN_MARKS moved out; the page loads both
    return html


def table(html):
    """(the keys of RUN_MARKS, the fields of SEARCH_MARKS, the fields each entry gives): an entry that is not
    SEARCH_MARKS is read inline; one that starts `...SEARCH_MARKS` gives every field and may override some."""
    search = re.search(r'const SEARCH_MARKS = \{(.*?)\};', html, re.S).group(1)
    fields = set(re.findall(r'(\w+):', search))
    block = re.search(r'const RUN_MARKS = \{(.*?)\n\};', html, re.S).group(1)
    keys = re.findall(r'^  (\w+):', block, re.M)
    inline = {}
    for key in keys:
        m = re.search(r'^  %s: \{(.*?)\},?$' % key, block, re.S | re.M)
        got = set(re.findall(r'(\w+):', m.group(1))) if m else fields
        inline[key] = fields | got if m and '...SEARCH_MARKS' in m.group(1) else got
    return keys, fields, inline


def emitted():
    out = {}
    for rel in EMITTERS:
        with open(os.path.join(REPO, *rel.split('/')), encoding='utf-8') as f:
            text = f.read()
        for m in re.finditer(r"""['"]work['"]\s*:\s*['"](\w+)['"]|\bwork=['"](\w+)['"]""", text):
            out.setdefault(m.group(1) or m.group(2), set()).add(rel)
    return out


def test_every_kind_of_run_has_an_entry_and_every_entry_a_kind():
    keys, _fields, _inline = table(page())
    written = emitted()
    expected = set(written) | HISTORICAL
    assert set(keys) == expected, (
        'RUN_MARKS in the dashboard and the work values the drivers write differ: only in the table %s, '
        'only written by a driver %s' % (sorted(set(keys) - expected), {k: sorted(v) for k, v in written.items() if k not in keys}))
    print('[ok] dashboard: RUN_MARKS has an entry for each work value a driver writes (%s)' % ', '.join(sorted(keys)))


def test_every_entry_answers_every_question():
    _keys, fields, inline = table(page())
    assert fields >= {'title', 'actionMarks', 'eventKey', 'frozenMark', 'peakBand', 'survivorMarks', 'countsSteps'}, fields
    for key, got in inline.items():
        assert got == fields, '%s: missing %s, extra %s' % (key, sorted(fields - got), sorted(got - fields))
    print('[ok] dashboard: every RUN_MARKS entry gives every field')


def test_the_names_a_program_writes_are_the_names_the_page_reads():
    html = page()
    keys = dict(re.findall(r"(\w+): '(\w+)'", re.search(r'const SHOWS_KEYS = \{(.*?)\};', html, re.S).group(1)))
    _keys, fields, _inline = table(html)
    assert set(keys.values()) == fields - {'title'}, ('SHOWS_KEYS must name every field but the title', keys, fields)
    with open(os.path.join(REPO, 'rust', 'certsearch', 'suite.py'), encoding='utf-8') as f:
        block = re.search(r'^SHOWS = \{(.*?)\}', f.read(), re.S | re.M).group(1)
    written = dict(re.findall(r"'(\w+)': (True|False)", block))
    assert set(written) == set(keys), ('suite.py SHOWS and the names the page reads differ', sorted(written), sorted(keys))
    print('[ok] dashboard: the `shows` names suite.py writes are the names the page reads (%s)' % ', '.join(sorted(keys)))


if __name__ == '__main__':
    test_every_kind_of_run_has_an_entry_and_every_entry_a_kind()
    test_every_entry_answers_every_question()
    test_the_names_a_program_writes_are_the_names_the_page_reads()
    print('all dashboard marks checks passed')
