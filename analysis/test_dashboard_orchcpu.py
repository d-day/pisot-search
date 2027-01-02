"""The orchestrator bar's CPU history: the file's last two minutes plus the relay's one-a-second pulses.

The watchdog (cluster/orchestrator/watchdog.py) puts `cpu_hist` (one reading a second, newest last, ending at
`cpu_hist_ms`) in status_orchestrator.json every round, and the latest `cpu_pct` in every relay pulse. The page
keeps (time, percent) points and must never let a newly fetched file rewind what pulses already drew.

Run: python3 analysis/test_dashboard_orchcpu.py
"""
import os
import re
import shutil
import subprocess
import tempfile

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The CPU history and sparkline moved to docs/dashboard/orchbar.js; the page loads both.
with open(os.path.join(REPO, 'docs', 'dashboard', 'orchbar.js'), encoding='utf-8') as f:
    SHIPPED = f.read()

JS_TEST = r"""
const assert = require('assert');
const orchEsc = v => String(v ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const feedMs = d => (d && (d.updated_ms || (d.updated_ts || 0) * 1000)) || 0;
__CODE__
const T0 = 1_800_000_000_000;
const file = (endMs, vals) => ({ updated_ts: Math.floor(endMs / 1000), cpu_hist: vals, cpu_hist_ms: endMs,
                                 cpu_step_sec: 1, cpu_pct: vals[vals.length - 1] });
const pulse = (ms, pct) => ({ updated_ms: ms, updated_ts: Math.floor(ms / 1000), cpu_pct: pct });
const times = () => orchCpuPts.map(p => p[0]);

// A file seeds the line: one point per reading, the last at cpu_hist_ms.
noteOrchCpu(file(T0, [1, 2, 3, 4, 5]));
assert.deepStrictEqual(orchCpuPts, [[T0 - 4000, 1], [T0 - 3000, 2], [T0 - 2000, 3], [T0 - 1000, 4], [T0, 5]]);
// Rendering again with the same data adds nothing.
noteOrchCpu(file(T0, [1, 2, 3, 4, 5]));
assert.strictEqual(orchCpuPts.length, 5);
// Pulses extend it, one a second, by their own millisecond stamp (merged over the file: its history rides along).
for (let i = 1; i <= 3; i++) noteOrchCpu({ ...file(T0, [1, 2, 3, 4, 5]), ...pulse(T0 + i * 1000 + 40, 10 * i) });
assert.deepStrictEqual(orchCpuPts.slice(-3).map(p => p[1]), [10, 20, 30]);
assert.strictEqual(orchCpuPts.length, 8);
// A newly fetched file that ends before the newest pulse does not rewind or duplicate anything.
noteOrchCpu(file(T0 + 2000, [7, 7, 7, 7, 7]));
assert.strictEqual(orchCpuPts.length, 8);
assert.deepStrictEqual(orchCpuPts.slice(-1)[0], [T0 + 3040, 30]);
// A file that runs past the newest pulse adds only its newer readings.
noteOrchCpu(file(T0 + 6040, [8, 8, 8]));      // readings at +4040, +5040, +6040
assert.deepStrictEqual(times().slice(-3), [T0 + 4040, T0 + 5040, T0 + 6040]);
assert.strictEqual(orchCpuPts.length, 11);
console.log('[ok] CPU points: the file seeds, pulses extend, an old file never rewinds');

// Only the last two minutes are kept.
for (let i = 0; i < 200; i++) noteOrchCpu(pulse(T0 + 10_000 + i * 1000, i % 50));
assert.ok(orchCpuPts[orchCpuPts.length - 1][0] - orchCpuPts[0][0] <= ORCH_CPU_KEEP_MS);
assert.ok(orchCpuPts.length <= 121, orchCpuPts.length);
console.log('[ok] CPU points: two minutes kept');

// Junk is ignored, and nothing at all is not an error.
const before = orchCpuPts.length;
noteOrchCpu(null); noteOrchCpu({}); noteOrchCpu({ cpu_pct: 'x', updated_ms: T0 + 999_999_000 });
noteOrchCpu({ cpu_hist: ['a', null], cpu_hist_ms: T0 + 999_999_000 });
assert.strictEqual(orchCpuPts.length, before);
console.log('[ok] CPU points: junk and missing fields are ignored');

// The line: needs two points; newest on the right; a calm machine stays near the bottom; scale is at least 20%.
assert.strictEqual(orchSparkSvg([]), '');
assert.strictEqual(orchSparkSvg([[T0, 5]]), '');
const quiet = [[T0 - 2000, 1], [T0 - 1000, 2], [T0, 3]];
const svg = orchSparkSvg(quiet, '2 parked: a, b');
const pts = svg.match(/points="([^"]+)"/)[1].split(' ').map(p => p.split(',').map(Number));
assert.strictEqual(pts.length, 3);
assert.ok(pts[2][0] > pts[1][0] && pts[1][0] > pts[0][0], 'time runs left to right');
assert.ok(Math.abs(pts[2][0] - 44) < 0.06, 'the newest point is at the right edge: ' + pts[2][0]);
assert.ok(pts.every(p => p[1] > 11), 'an idle machine is a low line: ' + JSON.stringify(pts));
assert.ok(svg.includes('scale 0–20%') && svg.includes('CPU 3%') && svg.includes('2 parked: a, b'), svg);
const busy = orchSparkSvg([[T0 - 1000, 0], [T0, 100]]);
const ys = busy.match(/points="([^"]+)"/)[1].split(' ').map(p => Number(p.split(',')[1]));
assert.ok(ys[1] < 2 && ys[0] > 13, JSON.stringify(ys));
assert.ok(busy.includes('scale 0–100%'));
assert.ok(!/<script|onerror/i.test(orchSparkSvg(quiet, '<script>alert(1)</script>')), 'the note is escaped');
console.log('[ok] CPU line: right-anchored, scaled to at least 20%, escaped, empty below two points');

// The idle-margin bars: tiny green rects in the last 4 px of the same 44x16 box, newest on the right, no new text.
const days = [{ day: '2026-12-26', pct: 38.9 }, { day: '2026-12-27', pct: 25.9 }, { day: '2026-12-28', pct: 35.2 }];
const withBars = orchSparkSvg(quiet, '', days);
assert.ok(withBars.includes('width="44" height="16"'), 'the box does not grow');
const rects = [...withBars.matchAll(/<rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)" fill="#34d399"\/>/g)]
  .map(m => m.slice(1).map(Number));
assert.strictEqual(rects.length, 3);
assert.ok(rects.every(r => Math.abs(r[1] + r[3] - 16) < 0.06 && r[1] >= 12 - 0.06), 'bars sit on the floor, 4 px at most: ' + JSON.stringify(rects));
assert.ok(rects[0][0] < rects[1][0] && rects[1][0] < rects[2][0], 'newest on the right');
assert.ok(Math.abs(rects[2][0] + rects[2][2] - 44) < 0.06, 'the newest bar ends at the right edge');
assert.ok(rects[0][3] > rects[1][3], 'a taller bar for a higher percentile');
const barPts = withBars.match(/points="([^"]+)"/)[1].split(' ').map(p => Number(p.split(',')[1]));
assert.ok(barPts.every(y => y < 11), 'the line stays above the bars: ' + JSON.stringify(barPts));
assert.ok(!/<text/.test(withBars), 'no visible text');
assert.ok(withBars.includes('bars: 95th percentile per day, 39% 26% 35%'), 'the tooltip lists them');
// No days, or junk, or a null: exactly the line that was there before.
const plain = orchSparkSvg(quiet);
for (const none of [undefined, null, [], [null, {}, { pct: 'x' }, { pct: NaN }]]) {
  assert.strictEqual(orchSparkSvg(quiet, '', none), plain);
}
assert.ok(!plain.includes('<rect'));
// More than seven days: only the newest seven. A quiet day still shows one pixel.
const many = Array.from({ length: 9 }, (_, i) => ({ day: 'd' + i, pct: i === 8 ? 0 : 30 }));
const seven = orchSparkSvg(quiet, '', many);
assert.strictEqual((seven.match(/<rect/g) || []).length, 7);
assert.ok(seven.match(/height="([\d.]+)" fill/g).pop().includes('"1.0"'), 'the empty day is one pixel');
assert.strictEqual(orchSparkSvg([[T0, 1]], '', days), '', 'still nothing below two points');
console.log('[ok] CPU bars: green, inside the 44x16 box, newest right, junk ignored, seven at most');

// The colour blend: red at ratio 1 or less, amber at 3, green at 8 or more, straight blends between; no ratio is green.
const rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
assert.strictEqual(orchBarColour(0.2), '#f87171');
assert.strictEqual(orchBarColour(1), '#f87171');
assert.strictEqual(orchBarColour(3), '#fbbf24');
assert.strictEqual(orchBarColour(8), '#34d399');
assert.strictEqual(orchBarColour(40), '#34d399');
for (const none of [undefined, null, NaN, 'x']) assert.strictEqual(orchBarColour(none), '#34d399', String(none));
// Halfway, worked out by hand from the stop colours: (248+251)/2, (113+191)/2, (113+36)/2 rounded up at .5, and so on.
assert.deepStrictEqual(rgb(orchBarColour(2)), [250, 152, 75], 'halfway red to amber');
assert.deepStrictEqual(rgb(orchBarColour(5.5)), [152, 201, 95], 'halfway amber to green');
// A smooth run: no step of 0.1 in the ratio moves any colour channel by more than 12 (of 255).
let prev = rgb(orchBarColour(1));
for (let r = 1.1; r <= 8.01; r += 0.1) {
  const c = rgb(orchBarColour(r));
  assert.ok(c.every((x, k) => Math.abs(x - prev[k]) <= 12), `a smooth step at ${r.toFixed(1)}: ${prev} -> ${c}`);
  prev = c;
}
// The bars take their colour from their own day, and a day with no ratio stays green.
const mixed = orchSparkSvg(quiet, '', [{ pct: 30, ratio: 1 }, { pct: 30, ratio: 5.5 }, { pct: 30 }, { pct: 30, ratio: 9 }]);
assert.deepStrictEqual([...mixed.matchAll(/ fill="(#[0-9a-f]{6})"\/>/g)].map(m => m[1]),
  ['#f87171', orchBarColour(5.5), '#34d399', '#34d399']);
console.log('[ok] CPU bars: red to amber to green blend, smooth, per day, plain green without a ratio');
"""


def test_orch_cpu_js():
    if not shutil.which('node'):
        print('[skip] node missing; orchestrator CPU JS not run')
        return
    parts = []
    for decl in (r'^const ORCH_CPU_KEEP_MS = [^\n]*\n', r'^let orchCpuPts = [^\n]*\n',
                 r'^function noteOrchCpu\(.*?^\}\n', r'^const ORCH_BAR_STOPS = [^\n]*\n',
                 r'^function orchBarColour\(.*?^\}\n', r'^function orchSparkSvg\(.*?^\}\n'):
        m = re.search(decl, SHIPPED, re.S | re.M)
        assert m, f'{decl} not found in the shipped orch bar'
        parts.append(m.group(0))
    js = JS_TEST.replace('__CODE__', ''.join(parts))
    with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False, encoding='utf-8') as f:
        f.write(js)
        path = f.name
    try:
        r = subprocess.run(['node', path], capture_output=True, text=True, encoding='utf-8')
    finally:
        os.unlink(path)
    print(r.stdout.strip())
    assert r.returncode == 0, r.stdout + r.stderr


if __name__ == '__main__':
    test_orch_cpu_js()
    print('test_dashboard_orchcpu: all passed')
