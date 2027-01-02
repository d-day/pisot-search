"""A sampled run's cells are drawn as sampled (dots), never as searched (AGENTS.md, CELL-VISIBLE-KIND).

Run: python3 analysis/test_dashboard_sampled.py

A program run whose stages.json says `sampled: true` (analysis/sampler_feed.py) gets the `sampled` class on
its done quadrants, and on its active ones; the same run without the flag is drawn as before. The real
docs/dashboard.html runs in node through analysis/dashboard_page.js, fed by the simulator's program run.
Skipped, and says so, where node is missing.
"""
import json
import os
import re
import shutil
import sys

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, 'analysis'))

import sampler_feed  # noqa: E402
import test_dashboard_sim as sim  # noqa: E402


def program_steps(sampled, fractions=(0.5, 1.05)):
    steps_js = r"""
const S = require(process.argv[1]); const now = %d; const fr = JSON.parse(process.argv[2]);
const total = S.frame('program', 0, now, {}).meta.total / S.frame('program', 0, now, {}).meta.speed;
console.log(JSON.stringify(fr.map(f => { const el = total * f, fm = S.frame('program', el, now + el * 1000, {});
  return { now: now + el * 1000, gcp: fm.gcp, aws: fm.aws, local: null, orch: fm.orch }; })));
""" % sim.NOW
    steps = json.loads(sim.node(steps_js, sim.SIM.replace('\\', '/'), json.dumps(list(fractions))))

    def walk(o):
        if isinstance(o, dict):
            if o.get('work') == 'program' and isinstance(o.get('stages'), dict):
                o['stages']['sampled'] = True
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    if sampled:
        walk(steps)
    return steps


def draw(steps):
    with open(sim.PAGE, encoding='utf-8') as f:
        html = f.read()
    with open(sim.HARNESS, encoding='utf-8') as f:
        harness = f.read()
    out = sim.node(harness, stdin=json.dumps({'html': html, 'steps': steps}))
    return [json.loads(line) for line in out.splitlines()]


def test_cells_of_a_sampled_run_are_dots_not_solid():
    if not shutil.which('node'):
        print('[skip] node missing; the sampled run was not drawn')
        return
    plain = draw(program_steps(False))
    sampled = draw(program_steps(True))
    for before, after in zip(plain, sampled):
        classes = lambda page: [c for r in page['rows'] if r['test'] for c in r['cells']]  # noqa: E731
        was, now = ' '.join(classes(before)), ' '.join(classes(after))
        assert 'done' in was, 'the plain run has no done cell to compare'
        assert not re.search(r'\bdone\b', now), 'a sampled cell is drawn as done: %s' % now
        assert 'sampled' in now
        assert was.count('excluded') == now.count('excluded')
        assert was.count('pending') == now.count('pending')
        # Every done cell of the plain run is a sampled cell here, one for one (an active cell also carries the word).
        tw, tn = re.split(r'[ ,]+', was), re.split(r'[ ,]+', now)
        active = sum(1 for x in tn if x.startswith('active-'))
        assert tn.count('sampled') - active == tw.count('done'), (tw.count('done'), tn.count('sampled'), active)
    print('[ok] dashboard: a sampled run draws its done cells as sampled, the rest unchanged')


def test_active_cell_of_a_sampled_run_is_marked_sampled():
    if not shutil.which('node'):
        print('[skip] node missing')
        return
    pages = draw(program_steps(True, (0.5,)))
    cells = ' '.join(c for r in pages[0]['rows'] if r['test'] for c in r['cells'])
    active = re.findall(r'active-[a-z0-9-]+(?: sampled)?', cells)
    assert active, 'no active cell half way through the run: %s' % cells
    assert all(a.endswith(' sampled') for a in active), active
    print('[ok] dashboard: the cells being sampled are active and sampled')


def test_page_and_feed_agree_on_the_flag():
    with open(sim.PAGE, encoding='utf-8') as f:
        html = f.read()
    with open(os.path.join(REPO, 'docs', 'dashboard', 'checkpoint.js'), encoding='utf-8') as f:
        html += f.read()  # the flag moved out; the page loads both
    assert re.search(r'isSampledRun = run => !!\(run && run\.stages && run\.stages\.sampled === true\)', html)
    assert '.hquad.sampled{' in html and '.hquad.sampled[class*="active-"]{' in html
    import tempfile
    d = tempfile.mkdtemp()
    try:
        feed = sampler_feed.SamplerFeed(d, [(14, 2)])
        feed.start()
        with open(os.path.join(d, 'stages.json')) as f:
            assert json.load(f)['sampled'] is True
        with open(os.path.join(d, 'run.json')) as f:
            assert json.load(f)['sampled'] is True
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print('[ok] dashboard: the page reads the flag the feed writes')


if __name__ == '__main__':
    test_cells_of_a_sampled_run_are_dots_not_solid()
    test_active_cell_of_a_sampled_run_is_marked_sampled()
    test_page_and_feed_agree_on_the_flag()
    print('all sampled-run dashboard checks passed')
