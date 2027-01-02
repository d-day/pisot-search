// Node-activity sparkline of docs/dashboard.html. The page loads this file before its
// main script block, and analysis/dashboard_page.js runs the same file the same way, so
// the two never drift. Only the saved-mode line runs at load, and only against this
// file's own sparkMode plus localStorage, so load order against the other modules does
// not matter. Everything else this file reads from the main script ($, patchHtml,
// isLive, feedMs, historyToNow, unmanagedOf, cpuBusyOf, providerName, orchEsc, flexInk,
// flexTagOf, syncNodesSlot, IDLE_BELOW_CPU_PCT) resolves when the functions run,
// after every script has loaded.
let sparkMode = 'cpu';
try { if (localStorage.getItem('pisotSparkMode') === 'nps') sparkMode = 'nps'; } catch (e) {}
function setSparkMode(mode, save = true) {
  sparkMode = mode === 'nps' ? 'nps' : 'cpu';
  if (save) { try { localStorage.setItem('pisotSparkMode', sparkMode); } catch (e) {} }
  for (const [id, m] of [['sparkCpu', 'cpu'], ['sparkNps', 'nps']]) {
    const b = $(id);
    if (!b) continue;
    b.classList.toggle('on', sparkMode === m);
    b.setAttribute('aria-pressed', String(sparkMode === m));
  }
}
const SVC_COLOR = { gcp: '#38bdf8', aws: '#f59e0b', ora: '#fb7185', local: '#a78bfa' };
const SPARK_DASH = ['', '6,3', '2,3', '8,2,2,2'];
const SPARK_LINE_STYLE = ['solid', 'dashed', 'dotted', 'dashed'];
const SVC_NODE_PREFIX = { gcp: 'gcs-', aws: 'aws-', ora: 'oci-', local: 'local-' };
const sparkShortName = (svc, name) => {
  const p = SVC_NODE_PREFIX[svc] || '';
  return p && name.startsWith(p) && name.length > p.length ? name.slice(p.length) : name;
};
// A node is running when it is live and either has harness work or CPU at or above the idle line.
const sparkNodeRunning = d => !!d && isLive(d) &&
  ((d.active_nodes || 0) > 0 || (d.active_tasks || []).length > 0 || (Number.isFinite(d.cpu_pct) && d.cpu_pct >= IDLE_BELOW_CPU_PCT));
function sparkLegendText(n, pts) {
  const d = n.d, live = isLive(d);
  if (!live) return n.short;
  const um = unmanagedOf(d) || cpuBusyOf(d);
  const searching = (d.active_nodes || 0) > 0 || (d.active_tasks || []).length > 0;
  if (sparkMode === 'cpu') {
    const cpu = Number.isFinite(d.cpu_pct) ? d.cpu_pct : null;
    if (cpu == null) return `${n.short} CPU ?`;
    if (cpu < IDLE_BELOW_CPU_PCT && !searching) return `${n.short} idle`;
    return `${n.short} ${cpu.toFixed(0)}%`;
  }
  const none = um && !searching ? `${n.short} 0.00M` : `${n.short} idle`;
  if (!pts.length || pts.every(p => p.v === 0)) return none;
  const cur = pts[pts.length - 1].v;
  const avg = pts.reduce((t, p) => t + p.v, 0) / pts.length;
  return `${n.short} ${cur.toFixed(2)}M (avg ${avg.toFixed(2)}M)`;
}
const SPARK_H = 153;  // 180 shrunk ~15%; the slot below pins chart and Nodes list to one height
const SPARK_M = { l: 38, r: 10, t: 12, b: 22 };
const SPARK_LABEL_W = 88;
const SPARK_MAX_LABELS = 5;
let sparkNodesLast = null;
let sparkShown = null;
let sparkHeld = false;
let sparkWidth = 0;
let sparkHeight = 0;
const SPARK_MIN_H = 90;
const sparkBox = svg => {
  const r = svg.getBoundingClientRect ? svg.getBoundingClientRect() : { width: 0, height: 0 };
  return { w: Math.max(320, Math.round(r.width) || 800), h: Math.max(SPARK_MIN_H, Math.round(r.height) || SPARK_H) };
};
const sparkAge = s => s >= 3600 ? `${Math.floor(s / 3600)}h ${Math.floor(s % 3600 / 60)}m` : s >= 60 ? `${Math.floor(s / 60)}m ${Math.round(s % 60)}s` : `${Math.round(s)}s`;
function sparkNiceMax(v) {
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  for (const m of [1, 2, 2.5, 5, 10]) if (v <= m * p * 1.0000001) return m * p;
  return 10 * p;
}
// A node saves a sample every 30 s; between two samples the line ends at the live figure its pulses carry every second.
function liveTip(d, cpu) {
  const v = d && isLive(d) ? (cpu ? d.cpu_pct : d.current_nps / 1e6) : NaN;
  return Number.isFinite(v) ? { ts: Math.floor(feedMs(d) / 1000), v } : null;
}
function drawSpark(nodes) {
  sparkNodesLast = nodes;
  const svg = $('spark'), leg = $('sparkLeg');
  const cpu = sparkMode === 'cpu';
  const perSvc = {};
  const series = nodes.map(n => {
    const h = n.d ? historyToNow(n.d) : [];
    const pts = h.map(x => ({ ts: x.ts || 0, v: cpu ? Number(x.cpu) : (x.nps || 0) / 1e6 }))
      .filter(p => Number.isFinite(p.v));
    const tip = liveTip(n.d, cpu);
    if (tip && pts.length && tip.ts > pts[pts.length - 1].ts) pts.push(tip);
    const i = perSvc[n.svc] = (perSvc[n.svc] ?? -1) + 1;
    return { ...n, pts, short: sparkShortName(n.svc, n.name), color: flexInk(flexTagOf.get(n.name)) || SVC_COLOR[n.svc] || '#94a3b8',
      dash: SPARK_DASH[i % SPARK_DASH.length], lineStyle: SPARK_LINE_STYLE[i % SPARK_LINE_STYLE.length] };
  });
  const legItem = x => {
    const text = sparkLegendText(x, x.pts);
    const off = !isLive(x.d);
    return `<span class="leg-item${off ? ' off' : ''}" data-node="${orchEsc(x.name)}" title="${orchEsc(x.name)}: ${off ? 'not live' : 'live'}">` +
      `<span class="leg-line" style="border-top-style:${x.lineStyle};border-top-color:${x.color}"></span>` +
      `<span class="leg-txt">${orchEsc(text)}</span></span>`;
  };
  const groups = new Map();
  for (const x of series) { if (!groups.has(x.svc)) groups.set(x.svc, []); groups.get(x.svc).push(x); }
  const legHtml = [...groups].map(([svc, xs]) =>
    `<span class="leg-group" data-svc="${orchEsc(svc)}"><span class="svc-tag ${orchEsc(svc)}">${orchEsc(providerName(svc))}</span>` +
    xs.map(legItem).join('') + `</span>`
  ).join('') || '<span class="leg-item">every provider is switched off</span>';
  patchHtml(leg, legHtml);
  // Nothing is running anywhere (cluster off or idle): the whole widget goes away, and comes back when a node works.
  const quiet = !nodes.some(n => sparkNodeRunning(n.d));
  const card = $('sparkCard');
  if (card && card.classList.contains('spark-quiet') !== quiet) {
    card.classList.toggle('spark-quiet', quiet);
    if (typeof syncNodesSlot === 'function') syncNodesSlot();
    if (!quiet) sparkWidth = sparkHeight = 0;   // the chart box is back: measure it afresh
  }
  if (quiet) { sparkHeld = false; sparkShown = null; hideSparkTip(); patchHtml(svg, ''); return; }
  if (sparkHeld) return;
  hideSparkTip();
  const drawn = series.filter(x => x.pts.length >= 2);
  const floor = cpu ? IDLE_BELOW_CPU_PCT : 1e-6;
  if (!sparkWidth || !sparkHeight) ({ w: sparkWidth, h: sparkHeight } = sparkBox(svg));
  const W = sparkWidth, H = sparkHeight;
  const vb = `0 0 ${W} ${H}`;
  if (svg.__vb !== vb) { svg.setAttribute('viewBox', vb); svg.__vb = vb; }
  if (!drawn.length) {
    sparkShown = null;
    patchHtml(svg, `<text x="${W / 2}" y="${H / 2}" text-anchor="middle" fill="#64748b" font-size="12">Collecting ${cpu ? 'CPU' : 'throughput'} samples…</text>`);
    return;
  }
  for (const x of drawn) x.busy = x.pts.some(p => p.v >= floor);
  const busy = drawn.filter(x => x.busy), idle = drawn.filter(x => !x.busy);
  const named = busy.length > 0 && busy.length <= SPARK_MAX_LABELS;
  const ml = SPARK_M.l, mt = SPARK_M.t, mb = SPARK_M.b, mr = named ? SPARK_LABEL_W : SPARK_M.r;
  const pw = W - ml - mr, ph = H - mt - mb;
  const vmax = cpu ? 100 : sparkNiceMax(Math.max(0.1, ...drawn.flatMap(x => x.pts.map(p => p.v))) * 1.05);
  const N = Math.max(...drawn.map(x => x.pts.length));
  const xAt = (i, len) => ml + ((N - len + i) / Math.max(1, N - 1)) * pw;
  const yAt = v => mt + (1 - Math.min(Math.max(v, 0), vmax) / vmax) * ph;
  const f = v => v.toFixed(1);
  const tickText = v => cpu ? `${Math.round(v)}%` : `${v >= 10 ? v.toFixed(0) : +v.toFixed(2)}${v === vmax ? 'M/s' : ''}`;
  const ref = drawn.reduce((a, b) => (b.pts.length > a.pts.length ? b : a));
  const hasTs = ref.pts[0].ts > 0 && ref.pts[ref.pts.length - 1].ts > ref.pts[0].ts;
  const spanSec = hasTs ? ref.pts[ref.pts.length - 1].ts - ref.pts[0].ts : 0;
  let g = '';
  for (const q of [0, 0.25, 0.5, 0.75, 1]) {
    const y = yAt(q * vmax);
    g += `<line x1="${ml}" y1="${f(y)}" x2="${f(ml + pw)}" y2="${f(y)}" stroke="${q === 0 ? '#2b3a62' : '#1e2a4a'}" stroke-width="1"` +
      `${q === 0 || q === 0.5 || q === 1 ? '' : ' stroke-dasharray="2 4"'}/>`;
    if (q === 0 || q === 0.5 || q === 1) {
      g += `<text x="${ml - 7}" y="${f(y + 3.5)}" text-anchor="end" fill="#8ea0c2">${tickText(q * vmax)}</text>`;
    }
  }
  g += `<text x="${ml}" y="${H - 5}" text-anchor="start" fill="#8ea0c2">${hasTs ? sparkAge(spanSec) + ' ago' : `${N - 1} samples ago`}</text>` +
    `<text x="${f(ml + pw)}" y="${H - 5}" text-anchor="end" fill="#8ea0c2">now</text>`;
  const line = (x, opts) => {
    const pts = x.pts.map((p, i) => `${f(xAt(i, x.pts.length))},${f(yAt(p.v))}`).join(' ');
    return `<polyline points="${pts}" fill="none" stroke="${x.color}" stroke-width="${opts.w}" stroke-opacity="${opts.o}"` +
      `${opts.dash && x.dash ? ` stroke-dasharray="${x.dash}"` : ''} stroke-linejoin="round" stroke-linecap="round"/>`;
  };
  for (const x of idle) g += line(x, { w: 1.25, o: 0.35, dash: false });
  for (const x of [...busy].sort((a, b) => !!a.dash - !!b.dash)) g += line(x, { w: 2, o: 1, dash: true });
  const ends = busy.map(x => ({ x, v: x.pts[x.pts.length - 1].v, y: yAt(x.pts[x.pts.length - 1].v) }));
  for (const e of ends) {
    g += `<circle cx="${f(ml + pw)}" cy="${f(e.y)}" r="3.5" fill="${e.x.color}" stroke="#121a2f" stroke-width="2"/>`;
  }
  if (named) {
    const lab = [...ends].sort((a, b) => a.y - b.y);
    let prev = -Infinity;
    for (const e of lab) { e.ly = Math.max(e.y, prev + 12); prev = e.ly; }
    let next = H - mb + 4;
    for (let k = lab.length - 1; k >= 0; k--) { lab[k].ly = Math.min(lab[k].ly, next); next = lab[k].ly - 12; }
    for (const e of lab) {
      g += `<text x="${f(ml + pw + 10)}" y="${f(e.ly + 3.5)}" fill="#e6edf7">${orchEsc(e.x.short)} <tspan fill="#8ea0c2">${cpu ? e.v.toFixed(0) + '%' : e.v.toFixed(2) + 'M'}</tspan></text>`;
    }
  }
  g += '<g id="sparkHover"></g>';
  patchHtml(svg, g);
  const aria = `Node activity, ${cpu ? 'CPU %' : 'throughput'}: ` +
    (ends.length ? ends.map(e => `${e.x.short} ${cpu ? e.v.toFixed(0) + '%' : e.v.toFixed(2) + 'M/s'}`).join(', ') : 'all nodes idle');
  if (svg.__aria !== aria) { svg.setAttribute('aria-label', aria); svg.__aria = aria; }
  sparkShown = { W, H, ml, mt, pw, ph, N, cpu, vmax, ref, hasTs, series: drawn, yAt, xAt };
}
function hideSparkTip() {
  const tip = $('sparkTip');
  if (tip) tip.classList.add('hidden');
  const hov = $('spark').querySelector && $('spark').querySelector('#sparkHover');
  if (hov) hov.innerHTML = '';
}
function sparkHover(e) {
  const m = sparkShown, svg = $('spark'), tip = $('sparkTip');
  if (!m || !tip) return;
  if (!e.pointerType || e.pointerType === 'mouse') sparkHeld = true;
  const r = svg.getBoundingClientRect();
  const sx = m.W / (r.width || m.W);
  const i = Math.round(((e.clientX - r.left) * sx - m.ml) / m.pw * (m.N - 1));
  if (!(i >= 0 && i < m.N)) { hideSparkTip(); return; }
  const rows = [];
  for (const x of m.series) {
    const j = i - (m.N - x.pts.length);
    if (j >= 0 && j < x.pts.length) rows.push({ x, p: x.pts[j], j });
  }
  if (!rows.length) { hideSparkTip(); return; }
  const floor = m.cpu ? IDLE_BELOW_CPU_PCT : 1e-6;
  const live = rows.filter(r => r.x.busy).sort((a, b) => b.p.v - a.p.v), still = rows.length - live.length;
  const val = v => m.cpu ? `${v.toFixed(0)}%` : `${v.toFixed(2)}M/s`;
  const refPt = m.ref.pts[i - (m.N - m.ref.pts.length)];
  const age = m.hasTs && refPt ? m.ref.pts[m.ref.pts.length - 1].ts - refPt.ts : null;
  const head = age == null ? `${m.N - 1 - i} samples ago` : age < 1 ? 'now' : `${sparkAge(age)} ago`;
  tip.innerHTML = `<div class="tip-h">${head}</div>` +
    live.map(r => `<div class="tip-r"><i style="border-top-style:${r.x.lineStyle};border-top-color:${r.x.color}"></i>${orchEsc(r.x.short)}<b>${val(r.p.v)}</b></div>`).join('') +
    (still ? `<div class="tip-idle">${live.length ? '+ ' : ''}${still} idle${live.length ? '' : ' (all below ' + (m.cpu ? floor + '%' : 'any load') + ')'}</div>` : '');
  tip.classList.remove('hidden');
  const x = m.xAt(i, m.N) / sx;
  const w = tip.offsetWidth || 160;
  tip.style.left = Math.max(0, x + 14 + w > (r.width || m.W) ? x - 14 - w : x + 14) + 'px';
  const hov = svg.querySelector && svg.querySelector('#sparkHover');
  if (hov) {
    hov.innerHTML = `<line x1="${m.xAt(i, m.N).toFixed(1)}" y1="${m.mt}" x2="${m.xAt(i, m.N).toFixed(1)}" y2="${m.mt + m.ph}" stroke="#8ea0c2" stroke-width="1" stroke-opacity="0.6"/>` +
      live.map(r => `<circle cx="${m.xAt(r.j, r.x.pts.length).toFixed(1)}" cy="${m.yAt(r.p.v).toFixed(1)}" r="3.5" fill="${r.x.color}" stroke="#121a2f" stroke-width="2"/>`).join('');
  }
}
function sparkHoverEnd() {
  const wasHeld = sparkHeld;
  sparkHeld = false;
  hideSparkTip();
  if (wasHeld && sparkNodesLast) drawSpark(sparkNodesLast);
}
// Node unit tests (spark.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { sparkAge, sparkNiceMax, sparkShortName };
}
