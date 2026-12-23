"""python heatmap.py SUMMARY.json OUT.html
Draws the coverage heat map in the layout of the dashboard (rows t, columns L, four squares per cell:
A0 A1 on top, B0 B1 below) from summary.json (summarise.py).  A picture of what the checker reported,
nothing more: "computed, unreviewed"."""
import sys, json, html, os
S = json.load(open(sys.argv[1]))
prod, sq = S['prod'], S['squares']
TS = sorted(int(t) for t in prod); LS = list(range(2, 16)); CASES = ('A0', 'A1', 'B0', 'B1')
# zoomed picture of some rows: HEATMAP_T=15  HEATMAP_L=6-11  (cells are bigger and every square carries its case label)
ZOOM = bool(os.environ.get('HEATMAP_T') or os.environ.get('HEATMAP_L'))
if os.environ.get('HEATMAP_T'): TS = [int(x) for x in os.environ['HEATMAP_T'].split(',')]
if os.environ.get('HEATMAP_L'): a_, b_ = os.environ['HEATMAP_L'].split('-'); LS = list(range(int(a_), int(b_) + 1))
def state(t, case, L):
    """(kind, entry): kind in prod / new / newp (closed, re-check not passed yet) / part / none; 'both' = prod and closed again here"""
    p = prod[str(t)].get(case); e = sq.get(str(t), {}).get(case, {}).get(str(L))
    closed = e is not None and e['a1_after'] == 0 and not e['not_finished']
    if p is not None and L >= p:
        return ('both' if closed and e['checked'] else 'prod'), e
    if p is None and not closed: return 'oor', e          # t = 17, A1: degree 38, outside the range of the production tables
    if e is None: return 'none', None
    if closed: return ('new' if e['checked'] else 'newp'), e
    if e.get('left_of_baseline_branches') == 0 and not e.get('baseline_not_finished'):
        # t = 14 only: nothing is left of the baseline's survivors; the other A_1 rest on the baseline's own certificates
        return ('newb' if e['checked'] else 'newp'), e
    return 'part', e
X = '<svg class="x {c}" viewBox="0 0 40 40" aria-hidden="true"><path d="M8 8 L32 32 M32 8 L8 32"/></svg>'
rows = []; nsq = dict(new=0, newp=0, newb=0); ncell = dict(new=0, newp=0); left = []
for t in TS:
    cells = []
    for L in LS:
        st = {c: state(t, c, L) for c in CASES}
        kinds = [st[c][0] for c in CASES]
        for k in ('new', 'newp', 'newb'): nsq[k] += kinds.count(k)
        out = []
        for c in CASES:
            k, e = st[c]
            tip = 't=%d L=%d %s: ' % (t, L, c)
            txt = ''
            if k == 'prod': tip += 'excluded by the production caps'
            elif k == 'oor':
                tip += 'degree 38, outside the range of the production tables' + (
                    '; here %d of %d branches left' % (e['branches_after'], e['branches_before']) if e else '')
                if e and e['branches_after']: left.append((t, L, c, e))
            elif k == 'both': tip += 'excluded by the production caps; closed again here (%d of %d branches excluded, re-check passed)' % (e['branches_before'], e['branches_before'])
            elif k == 'new': tip += 'NEW: all %d first coefficients, %d branches excluded; exact re-check passed' % (e['a1_before'], e['branches_before'])
            elif k == 'newp': tip += 'new: all %d branches excluded by certificates; exact re-check not finished' % e['branches_before']
            elif k == 'newb': tip += 'NEW together with the baseline: none of the baseline\'s %d surviving branches is left (re-check passed); %d branches outside them rest on the baseline\'s certificates' % (e['baseline_branches'], e['branches_after'])
            elif k == 'part':
                tip += '%d of %d branches left (%d of %d first coefficients)%s' % (e['branches_after'], e['branches_before'], e['a1_after'], e['a1_before'],
                                                                                 '; some jobs not finished, counted as alive' if e['not_finished'] else '')
                txt = str(e['branches_after']) if e['branches_after'] < 100 and not e['not_finished'] else ''
                frac = 1 - e['branches_after'] / max(1, e['branches_before'])
                if e['branches_after']: left.append((t, L, c, e))
            else: tip += 'not attempted'
            style = ' style="--f:%.3f"' % (0.18 + 0.62 * frac) if k == 'part' else ''
            if ZOOM: txt = '<b>%s</b>%s' % (c, ('<u>%s</u>' % txt) if txt else '')
            out.append('<i class="s %s"%s title="%s">%s</i>' % (k, style, html.escape(tip), txt))
        allx = all(k in ('prod', 'both', 'new', 'newb', 'newp', 'oor') for k in kinds) and any(k != 'oor' for k in kinds)
        # was the cell already excluded in all four squares by the production tables (A1 at t = 17 is out of their range)?
        before = all(prod[str(t)].get(c) is None or L >= prod[str(t)][c] for c in CASES)
        cx = ''
        if allx and before: cx = X.format(c='xo')
        elif allx:
            if any(k == 'newp' for k in kinds): cx = X.format(c='xp'); ncell['newp'] += 1
            elif any(k in ('new', 'newb') for k in kinds): cx = X.format(c='xn'); ncell['new'] += 1
            else: cx = X.format(c='xo')
        cells.append('<div class="c">%s%s</div>' % (''.join(out), cx))
    rows.append('<div class="r"><div class="t"><b>t=%d</b><span>d=%d</span></div>%s</div>' % (t, 2 * t + 3, ''.join(cells)))
head = '<div class="r h"><div class="t">t \\ L</div>%s</div>' % ''.join('<div class="c">%d</div>' % L for L in LS)
near = {}
tot = {}
for t, L, c, e in left:
    tot[(t, L)] = tot.get((t, L), 0) + (e['branches_after'] if not e['not_finished'] else 10 ** 6)
    near.setdefault((t, L), []).append('%s %d' % (c, e['branches_after']))
nearline = '; '.join('t=%d L=%d: %s' % (k[0], k[1], ', '.join(v)) for k, v in sorted(near.items()) if tot[k] <= 12)
page = """<!doctype html><html><head><meta charset="utf-8"><title>New root-level exclusions</title><style>
.hm{--gold:var(--warning,#fbbf24);--teal:var(--success,#2dd4bf);--fg:var(--foreground,#e2e8f0);--mu:var(--muted-foreground,#94a3b8);--sq:color-mix(in srgb,var(--fg) 13%,var(--background,#0b1220));
 font:12px var(--font-mono,ui-monospace,Menlo,Consolas,monospace);color:var(--fg)}
.wrap{overflow-x:auto;padding:2px 0 6px}
.r{display:flex;align-items:center;min-width:668px}
.t{flex:0 0 62px;line-height:1.15}.t b{display:block;font-weight:600}.t span{color:var(--mu);font-size:10px}
.h{color:var(--mu);margin-bottom:2px}.h .c{display:block;text-align:center;height:auto}.h .t{font-size:11px}
.c{position:relative;flex:0 0 40px;height:40px;margin:2px 1.5px;display:grid;grid-template-columns:1fr 1fr;gap:2px}
.s{position:relative;border-radius:3px;background:var(--sq);font-style:normal;font-size:9px;line-height:19px;text-align:center;color:var(--fg);overflow:hidden}
.s.prod,.s.both,.s.oor{background:repeating-linear-gradient(135deg,var(--sq) 0 3px,color-mix(in srgb,var(--mu) 38%,var(--sq)) 3px 5px)}
.s.oor{opacity:.6}
.s.both{box-shadow:inset 0 0 0 1.5px color-mix(in srgb,var(--teal) 75%,transparent)}
.s.new{background:color-mix(in srgb,var(--gold) 30%,var(--sq));box-shadow:inset 0 0 0 2px var(--gold)}
.s.newb{background:color-mix(in srgb,var(--gold) 14%,var(--sq));box-shadow:inset 0 0 0 2px var(--gold)}
.s.newp{background:color-mix(in srgb,var(--gold) 12%,var(--sq));outline:1.5px dashed var(--gold);outline-offset:-2px}
.s.part{background:color-mix(in srgb,var(--teal) calc(var(--f)*100%),var(--sq));color:var(--background,#020617);font-weight:700}
.x{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;fill:none;stroke-linecap:round}
.xo{stroke:var(--mu);stroke-width:2.2;opacity:.75}
.xn{stroke:var(--gold);stroke-width:5.5;filter:drop-shadow(0 0 2px rgba(0,0,0,.7))}
.xp{stroke:var(--gold);stroke-width:3.5;stroke-dasharray:5 5;opacity:.85}
.lg{display:flex;flex-wrap:wrap;gap:6px 18px;margin:10px 0 4px;color:var(--mu);font-family:var(--font-sans,system-ui,sans-serif);font-size:12px;line-height:1.3}
.lg span{display:inline-flex;align-items:center;gap:6px}.lg .s{display:inline-block;width:16px;height:16px;flex:none}
.lg .k{position:relative;display:inline-grid;grid-template-columns:1fr 1fr;gap:1px;width:34px;height:26px;font:8px var(--font-mono,monospace);color:var(--fg)}
.lg .k i{background:var(--sq);border-radius:2px;font-style:normal;text-align:center;line-height:12px}
.note{color:var(--mu);font-family:var(--font-sans,system-ui,sans-serif);font-size:12px;line-height:1.45;margin-top:6px}
.note b{color:var(--fg);font-weight:600}
.z .r{min-width:0}.z .t{flex:0 0 74px;font-size:13px}.z .t span{font-size:11px}
.z .c{flex:0 0 92px;height:92px;margin:3px;gap:3px}.z .h .c{height:auto}
.z .s{display:flex;flex-direction:column;align-items:center;justify-content:center;border-radius:5px;font-size:11px;line-height:1.15}
.z .s b{font-weight:600;font-size:12px}.z .s u{text-decoration:none;font-size:17px;font-weight:700}
.z .xn{stroke-width:5;opacity:.42}.z .xo{stroke-width:3;opacity:.38}.z .s b,.z .s u{text-shadow:0 0 4px rgba(0,0,0,.8)}
</style></head><body><div class="hm@@zoomcls@@">
<div class="wrap">@@head@@@@rows@@</div>
<div class="lg">
<span><span class="k"><i>A0</i><i>A1</i><i>B0</i><i>B1</i></span>the four squares of a cell</span>
<span><i class="s new"></i>new here: every first coefficient excluded, exact re-check passed</span>
@@pend@@
@@newb@@
<span><i class="s prod"></i>excluded by the production caps today</span>
<span><i class="s both"></i>also closed again here, independently</span>
<span><i class="s part" style="--f:.6"></i>reduced, not closed (number = branches left)</span>
<span><i class="s none"></i>not attempted</span>
</div>
@@notebegin@@<div class="note"><b>@@nsq@@ squares newly closed; @@ncell@@ cells gain a ✕</b> (the thick ones).@@pendnote@@
@@near@@ Computed, unreviewed: nothing here is in the production caps. At t = 17 the A1 square is degree 38 and outside the search range: as on the dashboard it is hatched, and the ✕ does not wait for it. Hatching shows the production caps even where this search leaves branches (t = 17: A0 at L = 11, B1 at L = 10).</div>@@noteend@@
</div></body></html>"""
subst = dict(zoomcls=' z' if ZOOM else '', notebegin='<!--' if ZOOM else '', noteend='-->' if ZOOM else '', head=head, rows=''.join(rows),
    newb='<span><i class="s newb"></i>new together with the baseline\'s certificates (t = 14)</span>' if nsq['newb'] else '',
    pend='<span><i class="s newp"></i>new, re-check not finished</span>' if nsq['newp'] else '',
    nsq=str(nsq['new'] + nsq['newb']), ncell=str(ncell['new']),
    pendnote=' A further %d squares (%d cells, dashed \u2715) have certificates but no finished re-check.' % (nsq['newp'], ncell['newp']) if nsq['newp'] else '',
    near=('Nearly closed, branches left: %s.' % nearline) if nearline else '')
for k, v in subst.items(): page = page.replace('@@%s@@' % k, v)
open(sys.argv[2], 'w', encoding='utf-8', newline='\n').write(page)
print('squares new %d (pending %d); cells with a new cross %d (pending %d); nearly closed: %s' % (nsq['new'], nsq['newp'], ncell['new'], ncell['newp'], nearline))
