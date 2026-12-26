#!/usr/bin/env python3
"""Build heightmap.html: a prototype that lifts the dashboard's coverage heat map out of the page as a height map.

Not part of the intro tour and not linked from anywhere. It starts as the dashboard's own grid (same caps, colours and
labels, all read from docs/dashboard.html and docs/certified_rows.json) and then rises: height is search work.
Rows t=8 to 13 use the measured node counts in the committed ledger (heightmap_data.py). Rows t=14 to 17 are estimates:
each row's total is the middle of the dashboard's cost-model range, shared out by the dashboard's own weights
(T13_NODES_BY_DEPTH, measured at t=13 by depth below the cap). Run:  python3 build_heightmap.py
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import heightmap_data  # noqa: E402

DOCS = os.path.normpath(os.path.join(HERE, '..', '..', '..', 'docs'))

PAGE = r'''<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Prototype: the coverage grid as a height map</title>
<style>
  :root { --bg:#0b1020; --card:#111830; --card2:#0e1528; --border:#1f2b4d; --border2:#26345c; --text:#e6edf7; --muted:#8d9cbd; --accent:#38bdf8; --amber:#fbbf24; --green:#2ee6a8; }
  * { box-sizing:border-box; margin:0; padding:0; }
  body { font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Inter,sans-serif; background:var(--bg); color:var(--text); line-height:1.5; padding:14px; }
  main { max-width:1180px; margin:0 auto; }
  .tagest { display:inline-block; font-size:10px; letter-spacing:.05em; text-transform:uppercase; color:#06121f; background:var(--amber); border-radius:99px; padding:0 6px; }
  /* the dashboard's heat-card, as it is there */
  .heat-card { background:linear-gradient(180deg,rgba(255,255,255,.025),transparent 40%) #111830; border:1px solid #1f2b4d; border-radius:14px; padding:18px; }
  .heat-head { display:flex; flex-wrap:wrap; justify-content:space-between; align-items:baseline; gap:6px 16px; margin-bottom:14px; }
  .heat-head h2 { font-size:15px; font-weight:650; }
  .heat-hint { font-family:ui-monospace,'SF Mono',SFMono-Regular,Menlo,Consolas,monospace; font-size:12px; color:#5f6f94; text-decoration:none; }
  a.heat-hint { color:#5f6f94; } a.heat-hint:hover { color:var(--accent); }
  .heat-legend { display:flex; flex-wrap:wrap; gap:5px 12px; align-items:center; font-size:11.5px; color:#8d9cbd; margin-bottom:9px; }
  .heat-legend .li { display:inline-flex; align-items:center; gap:5px; white-space:nowrap; }
  .heat-legend label.li { cursor:pointer; } .heat-legend label.li input { margin:0; accent-color:#e879f9; }
  .sw { width:12px; height:12px; border-radius:3px; display:inline-block; text-align:center; font-size:9px; font-weight:700; line-height:12px; flex:none; }
  .sw.cert { background:#14532d; box-shadow:inset 3px 0 0 #22c55e; } .sw.pending { background:#1a2440; border:1px solid #2a3a66; }
  .sw.excluded { background:#39415a; color:#aab6d3; } .sw.expected { background:#3b2f0b; box-shadow:inset 0 0 0 1.5px #fbbf24; color:#fbbf24; }
  .sw.est { background:#263354; box-shadow:inset 0 0 0 1.5px var(--amber); } .sw.rc { background:transparent; box-shadow:inset 0 0 0 2px #e879f9; }
  .quad-note { margin-left:auto; font-family:ui-monospace,Menlo,Consolas,monospace; font-size:11px; white-space:nowrap; color:#5f6f94; }
  .ramp { height:10px; width:90px; border-radius:99px; display:inline-block; background:linear-gradient(90deg,hsl(215,70%,50%),hsl(130,70%,50%),hsl(40,85%,55%)); }
  [hidden] { display:none !important; }
  .scene { position:relative; height:min(56vw,700px); min-height:420px; overflow:hidden; cursor:grab; touch-action:none; user-select:none; }
  .scene:active { cursor:grabbing; }
  .scene canvas { position:absolute; inset:0; display:block; }
  .peak-caption { text-align:center; font-size:12px; color:#2ee6a8; margin:4px 0 8px; }
  .cell-detail { background:#0e1528; border:1px solid #26345c; border-radius:12px; padding:10px 14px; font-size:13px; color:#c4d2ee; min-height:42px; }
  .cell-detail b { color:#e7edf9; }
  .fine { margin-top:8px; font-size:11px; color:#5f6f94; line-height:1.45; }
  .fine code { font-family:ui-monospace,Menlo,Consolas,monospace; color:#7f8fb3; }
  /* the lift and scale controls: as small and quiet as they can be */
  .mini { display:inline-flex; gap:5px; align-items:center; opacity:.7; transition:opacity .15s; }
  .mini:hover, .mini:focus-within { opacity:1; }
  .mini button { font:inherit; font-size:10px; line-height:1.2; padding:1px 6px; color:#8d9cbd; background:transparent; border:1px solid #26345c; border-radius:6px; cursor:pointer; }
  .mini button:hover { color:#e6edf7; border-color:var(--accent); }
  .mini .seg { display:inline-flex; } .mini .seg button { border-radius:0; margin-left:-1px; } .mini .seg button:first-child { border-radius:6px 0 0 6px; margin-left:0; } .mini .seg button:last-child { border-radius:0 6px 6px 0; }
  .mini button[aria-pressed=true] { color:#06121f; background:#8d9cbd; border-color:#8d9cbd; font-weight:700; }
  @media (max-width:700px) { .heat-card { padding:14px 10px; } .quad-note { margin-left:0; } }
</style></head>
<body><main>
  <section class="heat-card">
    <div class="heat-head">
      <h2>Coverage heatmap — where the proof stands</h2>
      <span class="heat-hint" title="Certified caps: excluded cells need no enumeration">t = half-degree · d = 2t+3 · caps_mode=certified</span>
      <a class="heat-hint" href="../../../docs/exclusion_library.html" title="Open the exclusion explorer: every exclusion, work in progress and tree cut">Exclusion explorer ↗</a>
      <span class="mini" aria-label="View controls">
        <button id="tiltBtn" type="button" title="Lift the grid out of the page, or lay it flat again">Lift</button>
        <span class="seg" id="mode" role="group" aria-label="Height scale" title="Height of a square: Compressed = each step up is 10 times more work (small squares show, but look bigger than they are). True = exactly in proportion to the work (honest, but the estimated rows dwarf the rest)."><button type="button" data-m="log" aria-pressed="true">Log</button><button type="button" data-m="lin" aria-pressed="false">True</button></span>
        <span class="seg" id="color" role="group" aria-label="Colour" title="Colour squares as the dashboard does, or by height"><button type="button" data-c="status" aria-pressed="true">Status</button><button type="button" data-c="height" aria-pressed="false">Height</button></span>
      </span>
    </div>
    <div class="heat-legend">
      <span class="li" title="All cells recorded; every survivor EMPTY"><span class="sw cert"></span>CERTIFIED 🔒</span>
      <span class="li" title="Not started"><span class="sw pending"></span>pending</span>
      <span class="li" title="Excluded by branch caps: no candidate possible; not enumerated"><span class="sw excluded">✕</span>excluded</span>
      <span class="li" title="Expected witness A17 δ1 L=1 · degree 38 · β≈3.001386942833"><span class="sw expected">★</span>★ witness A17δ1</span>
      <label class="li" title="Quadrants that the root-coordinate certificates close beyond the caps. Not a cap: nothing here skips them, and the certificates are not reviewed yet."><input type="checkbox" id="heatRc" checked aria-label="Show quadrants closed by root-coordinate certificates"><span class="sw rc"></span>closed by certificates, unreviewed</label>
      <span class="li" title="Rows 14 to 17 have not been measured: their height is the dashboard's cost-model estimate"><span class="sw est"></span><span class="tagest">estimate</span> rows 14–17</span>
      <span class="li" id="rampLeg" hidden>low <span class="ramp"></span> high</span>
      <span class="quad-note" title="Each cell = 4 quadrants: Aδ0 · Aδ1 / Bδ0 · Bδ1 (case A/B × delta 0/1)">Aδ0·Aδ1 / Bδ0·Bδ1</span>
    </div>
    <div class="scene" id="scene"><canvas id="cv"></canvas></div>
    <div class="peak-caption" title="Peak-cost columns">▲ L = 4–7 is the peak-cost band — most of the remaining work lives in those four columns</div>
    <div class="cell-detail" id="readout" aria-live="polite">Hover a square. Drag to turn the grid.</div>
    <p class="fine" id="foot"></p>
  </section>
</main>
<script>
const DATA = /*__DATA__*/null;
const CAPS = DATA.caps, DW = DATA.depth_w, CERT = DATA.certified, MEAS = DATA.measured, EST = DATA.estimated;
const RC = DATA.root_coord, T0 = 8, T1 = 17, L0 = 2, L1 = 15, QS = ['A0', 'A1', 'B0', 'B1'];
const CW = 38, CH = 34, GX = 4, GY = 4, PADQ = 2, GAPQ = 2, QW = (CW - 2 * PADQ - GAPQ) / 2, QH = (CH - 2 * PADQ - GAPQ) / 2, PX = CW + GX, PY = CH + GY, HMAX = 150;   // the dashboard's cell, 1.12 wide
const Ts = Array.from({ length: T1 - T0 + 1 }, (_, i) => T0 + i), Ls = Array.from({ length: L1 - L0 + 1 }, (_, i) => L0 + i);
const PW = Ls.length * PX - GX, PH = Ts.length * PY - GY, P = 1500;
const $ = id => document.getElementById(id);
const fmt = n => n >= 1e15 ? (n / 1e15).toFixed(n >= 1e16 ? 0 : 1) + ' quadrillion' : n >= 1e12 ? (n / 1e12).toFixed(n >= 1e13 ? 0 : 1) + ' trillion' : n >= 1e9 ? (n / 1e9).toFixed(n >= 1e10 ? 0 : 1) + ' billion' : n >= 1e6 ? (n / 1e6).toFixed(n >= 1e7 ? 0 : 1) + ' million' : Math.round(n).toLocaleString('en-US');
// ---- the squares: status by the dashboard's rules, work measured (rows 8-13) or estimated (rows 14-17)
const mid = Object.fromEntries(EST.map(t => [t, Math.sqrt(DATA.est_range[t][0] * DATA.est_range[t][1])]));
const wOf = (t, L, q) => { const d = CAPS[t + '|' + q] - 1 - L; return d >= 0 && d < 5 ? DW[q][d] : 0; };
const wSum = Object.fromEntries(EST.map(t => [t, Ls.reduce((a, L) => a + QS.reduce((b, q) => b + (L < CAPS[t + '|' + q] ? wOf(t, L, q) : 0), 0), 0)]));
const boxes = [];
for (const [ri, t] of Ts.entries()) for (const [ci, L] of Ls.entries()) for (const [qi, q] of QS.entries()) {
  const excluded = L >= CAPS[t + '|' + q], isEst = EST.includes(t);
  let st = excluded ? 'excluded' : CERT.includes(t) ? ((L + qi) % 3 === 0 ? 'cert2' : 'cert') : 'pending';
  if (t === 17 && L === 2 && q === 'A1') st = 'expected';
  let nodes = 0, cached = false;
  if (!excluded) { if (isEst) nodes = mid[t] * wOf(t, L, q) / wSum[t]; else { const m = DATA.sq[t + '|' + L + '|' + q]; if (m) { nodes = m[0]; cached = !!m[1]; } } }
  boxes.push({ t, L, q, st, nodes, cached, est: isEst && !excluded, v: 0, h: 0, x: ci * PX + PADQ + (qi % 2) * (QW + GAPQ), y: ri * PY + PADQ + (qi >> 1) * (QH + GAPQ) });
}
const allMax = Math.max(...boxes.map(b => b.nodes)), LO = 5, HI = Math.ceil(Math.log10(allMax));
const state = { mode: 'log', color: 'status', rc: true, tilt: 0, spin: 0 }, UP = { tilt: 58, spin: -32 };
const STATUS = { cert: '#14532d', cert2: '#166534', pending: '#263354', expected: '#3b2f0b', excluded: '#2c3550' };
function shade(hex, f) { const n = parseInt(hex.slice(1), 16); return `rgb(${Math.min(255, (n >> 16) * f) | 0},${Math.min(255, ((n >> 8) & 255) * f) | 0},${Math.min(255, (n & 255) * f) | 0})`; }
function paint() {
  for (const b of boxes) {
    const n = b.nodes, v = !n ? 0 : state.mode === 'lin' ? n / allMax : Math.max(0, (Math.log10(n) - LO) / (HI - LO));
    b.v = v; b.h = v * HMAX;
    if (state.color === 'height' && n) { const hue = 215 - 175 * v; b.top = `hsl(${hue},72%,56%)`; b.sa = `hsl(${hue},66%,38%)`; b.sb = `hsl(${hue},62%,30%)`; }
    else { const c = STATUS[b.st], lift = b.st === 'pending' || b.st === 'expected' ? 1.25 : 1.5; b.top = shade(c, lift); b.sa = shade(c, 1.15); b.sb = shade(c, .85); }
  }
  document.querySelectorAll('#mode button').forEach(x => x.setAttribute('aria-pressed', x.dataset.m === state.mode));
  document.querySelectorAll('#color button').forEach(x => x.setAttribute('aria-pressed', x.dataset.c === state.color));
  $('rampLeg').hidden = state.color !== 'height';
  sched();
}
// ---- drawing (canvas, painter's algorithm)
const cv = $('cv'), ctx = cv.getContext('2d');
let W = 0, H = 0, dpr = 1, K = 1, order = [], hatch = null;
function proj(x, y, z) {           // plane coordinates to the screen: turn about the vertical, tilt back, perspective (as CSS would do it)
  const k0 = K * (1 - .2 * Math.min(1, state.tilt / 58));            // a little smaller as it tips up, so the near rows stay in view
  x = (x - PW / 2) * k0; y = (y - PH / 2) * k0; z *= k0;
  const a = state.spin * Math.PI / 180, cs = Math.cos(a), sn = Math.sin(a), t = state.tilt * Math.PI / 180, cb = Math.cos(t), sb = Math.sin(t);
  const x1 = x * cs - y * sn, y1 = x * sn + y * cs, y2 = y1 * cb - z * sb, z2 = y1 * sb + z * cb, k = P / (P - z2);
  return [W / 2 + x1 * k, H / 2 + 6 + y2 * k, z2];
}
const RR = (() => { const r = 3.5, o = []; for (const [fx, fy, a0] of [[1, 0, -90], [1, 1, 0], [0, 1, 90], [0, 0, 180]]) for (let k = 0; k <= 2; k++) { const a = (a0 + k * 45) * Math.PI / 180; o.push([fx, fy, Math.cos(a) * r + (fx ? -r : r), Math.sin(a) * r + (fy ? -r : r)]); } return o; })();
const topPts = (b, h) => RR.map(([fx, fy, dx, dy]) => proj(b.x + fx * QW + dx, b.y + fy * QH + dy, h));   // the rounded top of a square
function sidesOf(b) {              // the sides of a box that face the viewer: [i, j, colour key]
  const a = state.spin * Math.PI / 180, cs = Math.cos(a), sn = Math.sin(a), sb = Math.sin(state.tilt * Math.PI / 180), out = [];
  for (const [nx, ny, i, j, key] of [[0, 1, 3, 2, 'sa'], [1, 0, 2, 1, 'sb'], [0, -1, 1, 0, 'sa'], [-1, 0, 0, 3, 'sb']]) if ((nx * sn + ny * cs) * sb > 0.001) out.push([i, j, key]);
  return out;
}
const rise = () => Math.min(1, state.tilt / 40);          // flat is exactly the dashboard grid; the squares grow as it tips up
const corners = b => [[b.x, b.y], [b.x + QW, b.y], [b.x + QW, b.y + QH], [b.x, b.y + QH]];
const line = (pts) => { ctx.beginPath(); pts.forEach((p, i) => i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])); ctx.closePath(); };
const sched = (() => { let q = false; return () => { if (!q) { q = true; requestAnimationFrame(() => { q = false; draw(); }); } }; })();
function draw() {
  if (!W) return;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
  for (const [ri] of Ts.entries()) for (const [ci, L] of Ls.entries()) if (L >= 4 && L <= 7) {   // the peak-band tint (L = 4 to 7), as on the dashboard
    const x = ci * PX, y = ri * PY, pts = []; for (const [cx, cy, a0] of [[x + CW - 7, y + 7, -90], [x + CW - 7, y + CH - 7, 0], [x + 7, y + CH - 7, 90], [x + 7, y + 7, 180]]) for (let k = 0; k <= 2; k++) { const a = (a0 + k * 45) * Math.PI / 180; pts.push(proj(cx + 7 * Math.cos(a), cy + 7 * Math.sin(a), 0)); }
    line(pts); ctx.fillStyle = 'rgba(46,230,168,.07)'; ctx.fill(); ctx.strokeStyle = 'rgba(46,230,168,.18)'; ctx.lineWidth = 1; ctx.stroke();
  }
  ctx.textBaseline = 'middle'; ctx.textAlign = 'center'; ctx.font = '700 15px system-ui,sans-serif'; ctx.fillStyle = '#c7d2ea';
  const full = {}; for (const b of boxes) { const k = b.t + '|' + b.L; full[k] = (full[k] || 0) + (b.st === 'excluded' ? 1 : 0); }
  for (const [ri, t] of Ts.entries()) for (const [ci, L] of Ls.entries()) if (full[t + '|' + L] === 4) { const p = proj(ci * PX + CW / 2, ri * PY + CH / 2, 0); ctx.fillText('✕', p[0], p[1]); }
  order = boxes.map(b => [proj(b.x + QW / 2, b.y + QH / 2, 0)[2], b]).sort((p, q) => p[0] - q[0]).map(p => p[1]);   // far to near
  const grow = rise();
  for (const b of order) {
    const h = b.h * grow, P0 = corners(b);
    if (h > .6) for (const [i, j, key] of sidesOf(b)) { line([proj(P0[i][0], P0[i][1], 0), proj(P0[j][0], P0[j][1], 0), proj(P0[j][0], P0[j][1], h), proj(P0[i][0], P0[i][1], h)]); ctx.fillStyle = b[key]; ctx.globalAlpha = b.est ? .8 : 1; ctx.fill(); ctx.globalAlpha = 1; }
    line(topPts(b, h));
    if (b.st === 'excluded') { ctx.fillStyle = hatch || '#2c3550'; ctx.fill(); continue; }
    ctx.fillStyle = b.top; ctx.fill();
    if (b.st === 'expected') { ctx.strokeStyle = '#fbbf24'; ctx.lineWidth = 1.6; ctx.stroke(); }
    else if (b.est && b.nodes) { ctx.strokeStyle = 'rgba(251,191,36,.85)'; ctx.lineWidth = 1.2; ctx.stroke(); }
    else if (h > 4) { ctx.strokeStyle = 'rgba(255,255,255,.16)'; ctx.lineWidth = 1; ctx.stroke(); }
    if (state.rc && (RC[b.t + '|' + b.q] || []).includes(b.L)) { ctx.strokeStyle = '#e879f9'; ctx.lineWidth = 2; ctx.stroke(); }
  }
  // the crossed-out cells (all four squares excluded), the column heads, the row labels and the done column
  ctx.textBaseline = 'middle'; ctx.textAlign = 'center';
  for (const [ci, L] of Ls.entries()) {
    const peak = L >= 4 && L <= 7, p = proj(ci * PX + CW / 2, -12, 0); ctx.fillStyle = peak ? '#2ee6a8' : '#5f6f94'; ctx.font = (peak ? '700 ' : '') + '11px ui-monospace,Menlo,Consolas,monospace'; ctx.fillText(L, p[0], p[1]);
    if (peak) { const a = proj(ci * PX, -20, 0), c = proj(ci * PX + CW, -20, 0); ctx.strokeStyle = 'rgba(46,230,168,.55)'; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(c[0], c[1]); ctx.stroke(); }
  }
  { const p = proj(-6, -12, 0); ctx.textAlign = 'right'; ctx.fillStyle = '#5f6f94'; ctx.font = '11px ui-monospace,Menlo,Consolas,monospace'; ctx.fillText('t \\ L', p[0], p[1]); }
  for (const [ri, t] of Ts.entries()) {
    const est = EST.includes(t), cert = CERT.includes(t), p = proj(-8, ri * PY + CH / 2, 0), q = proj(PW + 6, ri * PY + CH / 2, 0);
    ctx.textAlign = 'right'; ctx.font = '12px ui-monospace,Menlo,Consolas,monospace'; ctx.fillStyle = t === 17 ? '#fbbf24' : '#c4d2ee'; ctx.fillText('t=' + t + (t === 17 ? ' ★' : ''), p[0], p[1] - (state.tilt > 12 ? 0 : 6));
    if (state.tilt > 12) continue;                           // tipped up: just the row number, so the labels do not pile up
    ctx.font = (cert ? '800 ' : '') + '9px ui-monospace,Menlo,Consolas,monospace'; ctx.fillStyle = cert ? '#4ade80' : t === 17 ? '#fbbf24' : '#5f6f94';
    ctx.fillText(cert ? 'CERTIFIED 🔒' : t === 17 ? 'expected β here' : 'd=' + (2 * t + 3) + (est ? ' · est.' : ''), p[0], p[1] + 7);
    ctx.textAlign = 'left'; ctx.font = (cert ? '700 ' : '') + '12px ui-monospace,Menlo,Consolas,monospace'; ctx.fillStyle = cert ? '#2ee6a8' : '#8d9cbd'; ctx.fillText(cert ? '100%' : '0%', q[0], q[1]);
  }
}
function size() { const r = $('scene').getBoundingClientRect(); dpr = window.devicePixelRatio || 1; W = r.width; H = r.height; cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); K = Math.max(.5, Math.min((W - 230) / PW, (H - 60) / PH)); draw(); }
{ const c = document.createElement('canvas'); c.width = c.height = 8; const g = c.getContext('2d'); g.fillStyle = '#2a3350'; g.fillRect(0, 0, 8, 8); g.fillStyle = '#333c57'; g.beginPath(); g.moveTo(0, 8); g.lineTo(8, 0); g.lineTo(8, 4); g.lineTo(4, 8); g.closePath(); g.moveTo(0, 4); g.lineTo(4, 0); g.lineTo(0, 0); g.closePath(); g.fill(); hatch = ctx.createPattern(c, 'repeat'); }
new ResizeObserver(size).observe($('scene'));
// ---- animation and controls
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
let raf = 0, up = false;
const label = () => { $('tiltBtn').textContent = up ? 'Flat' : 'Lift'; };
function tween(toTilt, toSpin, ms) {
  cancelAnimationFrame(raf);
  if (reduce) { state.tilt = toTilt; state.spin = toSpin; sched(); return; }
  const a = { tilt: state.tilt, spin: state.spin }, t0 = performance.now(), ease = x => 1 - Math.pow(1 - x, 3);
  const step = now => { const p = Math.min(1, (now - t0) / ms), e = ease(p); state.tilt = a.tilt + (toTilt - a.tilt) * e; state.spin = a.spin + (toSpin - a.spin) * e; sched(); if (p < 1) raf = requestAnimationFrame(step); };
  raf = requestAnimationFrame(step);
}
function lift(on) { up = on; label(); on ? tween(UP.tilt, UP.spin, 1700) : tween(0, 0, 1000); }
$('tiltBtn').onclick = () => lift(!up);
$('heatRc').addEventListener('change', e => { state.rc = e.target.checked; sched(); });
$('mode').addEventListener('click', e => { const b = e.target.closest('button'); if (b) { state.mode = b.dataset.m; paint(); } });
$('color').addEventListener('click', e => { const b = e.target.closest('button'); if (b) { state.color = b.dataset.c; paint(); } });
let drag = null;
const where = e => { const r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
function pip(pts, x, y) { let c = false; for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) { const a = pts[i], b = pts[j]; if (((a[1] > y) !== (b[1] > y)) && x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]) c = !c; } return c; }
function hit(mx, my) {
  for (let i = order.length - 1; i >= 0; i--) {
    const b = order[i], h = b.h * rise();
    if (pip(topPts(b, h), mx, my)) return b;
    if (h > .6) { const P0 = corners(b); for (const [a, c] of sidesOf(b)) if (pip([proj(P0[a][0], P0[a][1], 0), proj(P0[c][0], P0[c][1], 0), proj(P0[c][0], P0[c][1], h), proj(P0[a][0], P0[a][1], h)], mx, my)) return b; }
  }
  return null;
}
const WORD = { cert: '<span style="color:#4ade80">certified</span>', cert2: '<span style="color:#4ade80">certified</span>', pending: 'pending', expected: '★ the expected witness square (the known degree-38 polynomial)', excluded: 'excluded ✕' };
function readout(e) {
  const [mx, my] = where(e), b = hit(mx, my); if (!b) return; const t = b.t, head = `<b>t=${t} (d=${2 * t + 3}) · L=${b.L} · ${b.q[0]}δ${b.q[1]}</b> · `;
  let body = WORD[b.st];
  const rcn = state.rc && b.st !== 'excluded' && (RC[t + '|' + b.q] || []).includes(b.L) ? ' <span style="color:#e879f9">· closed by certificates, unreviewed</span>' : '';
  if (b.st === 'excluded') body += ` (cap from L=${CAPS[t + '|' + b.q]})`;
  else if (b.est) body = `pending · <span class="tagest">estimate</span> ${b.nodes ? 'about ' + fmt(b.nodes) + ' nodes' : 'no work (the dashboard weights this square at zero)'}<br><span style="color:var(--muted)">The row is put at ${fmt(DATA.est_range[t][0])} to ${fmt(DATA.est_range[t][1])} nodes by the dashboard's cost model.</span>`;
  else if (b.st !== 'expected') body += b.cached ? ' · answered from a cache, no count recorded' : b.nodes ? ` · ${fmt(b.nodes)} nodes measured` : ' · no work recorded';
  $('readout').innerHTML = head + body + rcn;
}
cv.addEventListener('pointerdown', e => { drag = { x: e.clientX, y: e.clientY, spin: state.spin, tilt: state.tilt }; cv.setPointerCapture(e.pointerId); cancelAnimationFrame(raf); });
cv.addEventListener('pointermove', e => {
  if (!drag) { readout(e); return; }
  state.spin = Math.max(-90, Math.min(90, drag.spin + (e.clientX - drag.x) * .4)); state.tilt = Math.max(0, Math.min(75, drag.tilt - (e.clientY - drag.y) * .3)); sched(); });
cv.addEventListener('pointerup', () => { drag = null; up = state.tilt > 20; label(); });
// ---- the numbers in words
const cellSum = (t, L) => boxes.reduce((a, b) => a + (b.t === t && b.L === L ? b.nodes : 0), 0);
const rows = MEAS.map(t => { const tot = Ls.reduce((a, L) => a + cellSum(t, L), 0), s36 = [3, 4, 5, 6].reduce((a, L) => a + cellSum(t, L), 0); return { t, share: s36 / tot }; });
const lo = Math.round(100 * Math.min(...rows.map(r => r.share))), hi = Math.round(100 * Math.max(...rows.map(r => r.share)));
const finding = `In the measured rows (t=${MEAS[0]} to ${MEAS[MEAS.length - 1]}), columns L=3 to 6 hold ${lo}% to ${hi}% of each row's work. `;
const m13 = DATA.model[13], rowTot = t => Ls.reduce((a, L) => a + cellSum(t, L), 0);
$('foot').innerHTML = finding + `Height is search nodes. <span class="tagest">estimate</span> Rows ${EST[0]} to ${EST[EST.length - 1]}: the middle of the dashboard's cost-model range (<code>ETA_ROWS</code>), shared out by its own weights (<code>T13_NODES_BY_DEPTH</code>). Row 13 measured ${fmt(rowTot(13))} against the model's ${fmt(m13[0])} to ${fmt(m13[1])}, so the estimates are probably low. Excluded squares have no height.`;
paint();
if (location.search.includes('flat')) { up = false; label(); }
else if (location.search.includes('up')) { up = true; state.tilt = UP.tilt; state.spin = UP.spin; label(); }
else { label(); setTimeout(() => lift(true), reduce ? 0 : 900); }
</script></body></html>
'''


def _dashboard():
    """The caps and weights, read from the dashboard so the picture cannot drift from it."""
    page = open(os.path.join(DOCS, 'dashboard.html'), encoding='utf-8').read()
    caps_src = re.search(r'const HEAT_ASTRA_EXCL = \{(.*?)\};', page, re.S).group(1)
    caps = {f'{t}|{q}': int(n) for t, q, n in re.findall(r"'(\d+)\|([AB][01])':(\d+)", caps_src)}
    dw_src = re.search(r'const T13_NODES_BY_DEPTH = \{(.*?)\};', page, re.S).group(1)
    depth_w = {q: [int(x) for x in re.findall(r'\d+', nums)] for q, nums in re.findall(r'([AB][01]): \[(.*?)\]', dw_src)}
    if len(caps) != 40 or sorted(depth_w) != ['A0', 'A1', 'B0', 'B1']:
        raise SystemExit('dashboard.html no longer has HEAT_ASTRA_EXCL / T13_NODES_BY_DEPTH in the shape this reads')
    rc_src = re.search(r'const HEAT_ROOT_COORD = \{(.*?)\};', page, re.S).group(1)
    root_coord = {k: [int(x) for x in re.findall(r'\d+', v)] for k, v in re.findall(r"'(\d+\|[AB][01])': \[(.*?)\]", rc_src)}
    return caps, depth_w, root_coord


def main():
    import build_library                                   # the dashboard's cost model, read the way the intro reads it
    model = {int(t): v for t, v in build_library.story()['today'].items()}
    caps, depth_w, root_coord = _dashboard()
    cert_file = json.load(open(os.path.join(DOCS, 'certified_rows.json'), encoding='utf-8'))
    certified = sorted(r['t'] for r in cert_file['certified'] if 8 <= r['t'] <= 17)
    sq = heightmap_data.squares()
    measured = [t for t in certified if 8 <= t <= 13]
    estimated = [t for t in range(8, 18) if t not in certified]
    data = {
        'caps': caps, 'depth_w': depth_w, 'root_coord': root_coord, 'certified': certified, 'measured': measured, 'estimated': estimated,
        'sq': {f'{t}|{L}|{q}': [v['nodes'], int(v['cached'])] for (t, L, q), v in sorted(sq.items()) if t in measured},
        'est_range': {t: model[t] for t in estimated}, 'model': {12: model[12], 13: model[13]},
    }
    out = os.path.join(HERE, 'heightmap.html')
    with open(out, 'w', encoding='utf-8', newline='\n') as f:
        f.write(PAGE.replace('/*__DATA__*/null', json.dumps(data, separators=(',', ':'))))
    print('wrote', out)


if __name__ == '__main__':
    main()
