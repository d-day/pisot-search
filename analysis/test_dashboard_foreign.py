"""The box for a watched program (cluster/node/foreign_watch.py) says what the machine counted, and no more.

A watch has no cells and no answers. Its box shows time, CPU, memory, disk and, when the program's log
gives one, progress. It must not say a program succeeded unless systemd said so.

Run: python3 analysis/test_dashboard_foreign.py
"""
import os
import re
import shutil
import subprocess
import tempfile

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
    HTML = f.read()
with open(os.path.join(REPO, 'docs', 'dashboard', 'checkpoint.js'), encoding='utf-8') as f:
    HTML += f.read()  # the stage boxes moved out; the page loads both

JS_TEST = r"""
const assert = require('assert');
__FUNCS__
const box = (name, big, small, cls) => `[${name}|${big}|${small}|${cls || ''}]`;
const n = v => stageNum(v).toLocaleString('en-US');
const draw = s => foreignStagesHtml({ work: 'foreign', ...s }, n, box);
const base = { sec: 3700, watching_sec: 3800, cores: 23.94, peak_cores: 23.96, cpu_sec: 320400, mem_bytes: 5 * 2 ** 30, pids: 9, units: 1 };

let html = draw({ ...base, result: 'running', done: 7586, total: 7624 });
assert(html.includes('[Program|running|1 unit up|]'), html);
assert(html.includes('[Running for|1 h 1 min|watched 1 h 3 min|]'), html);
assert(html.includes('[CPU|23.9 cores|peak 24.0 · 89 core-hours|]'), html);
assert(html.includes('[Memory|5.0 GB|9 tasks|]'), html);
assert(html.includes('[Progress|7,586/7,624|no estimate yet|]'), html);
assert(!html.includes('Disk'), 'no disk box without disk numbers');

html = draw({ ...base, result: 'running', done: 1, total: 4, eta_sec: 5400, read_bps: 1e6, write_bps: 25e6 });
assert(html.includes('about 1 h 30 min left'), html);
assert(html.includes('[Disk|25.0 MB/s|write · read 1.0 MB/s|]'), html);

// A clean end needs systemd's own word; without it the box says it does not know.
html = draw({ ...base, result: 'ended', unit_result: 'success', exit_status: 0 });
assert(html.includes('[Program|ended|finished cleanly (exit 0)|]'), html);
html = draw({ ...base, result: 'ended' });
assert(html.includes('[Program|ended|result unknown|]'), html);
assert(!html.includes('finished cleanly'), html);
html = draw({ ...base, result: 'ended', unit_result: 'exit-code', exit_status: 3 });
assert(html.includes('exit-code · exit 3|bad]'), html);

html = draw({ ...base, result: 'never' });
assert(html.includes('never started'), html);
html = draw({ ...base, result: 'stopped' });
assert(html.includes('the program was not touched'), html);

// Text from a feed goes into HTML: a hostile result word is cut down to letters.
html = draw({ ...base, result: 'ended', unit_result: '<img src=x onerror=1>', exit_status: 1 });
assert(!html.includes('<img'), html);
// No stages at all (the first second of a run) does not throw.
assert.doesNotThrow(() => draw({}));
console.log('[ok] a watched program\'s box shows counters, and a result only when systemd gave one');
"""


def test_marks_and_dispatch():
    assert re.search(r"foreign: \{ title: 'Watched program'", HTML), 'RUN_MARKS has no foreign entry'
    assert "if (s.work === 'foreign') return foreignStagesHtml(s, n, box);" in HTML
    assert "watch: 'Watched'" in HTML
    print('[ok] the page has a mark entry, a box and a kind name for a watched program')


def test_box_js():
    if not shutil.which('node'):
        print('[skip] node missing; watched-program box not run')
        return
    stage = re.search(r'const stageNum = [^\n]*\n', HTML).group(0)
    fn = re.search(r'function foreignStagesHtml\(s, n, box\) \{.*?\n\}\n', HTML, re.S).group(0)
    js = JS_TEST.replace('__FUNCS__', stage + fn)
    with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False) as f:
        f.write(js)
        path = f.name
    try:
        r = subprocess.run(['node', path], capture_output=True, text=True)
    finally:
        os.unlink(path)
    print(r.stdout.strip())
    assert r.returncode == 0, r.stdout + r.stderr


if __name__ == '__main__':
    test_marks_and_dispatch()
    test_box_js()
    print('test_dashboard_foreign: all passed')
