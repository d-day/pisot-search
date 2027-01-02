// Bench & ETA tab of docs/dashboard.html. The page loads this file before its main
// script block, and analysis/dashboard_page.js runs the same file the same way, so the
// two never drift. Definitions only: nothing here runs at load except the state below,
// which takes no inputs. Everything this file reads from the main script (ETA_ROWS,
// fmtNodes, patchHtml, $, proposedKeep, proposedRange, searchDone, render) resolves when
// the functions run, after both scripts have loaded.
let etaFleet = 1, etaCull = false, etaSpeed = 56.0, etaBurn = 2.64, etaCovMap = new Map();
let proposedExclusions = false;
function fmtDays(d) {
  if (d < 1/24) return Math.max(1, Math.round(d * 1440)) + 'm';
  if (d < 2) return (d * 24).toFixed(1).replace(/\.0$/, '') + 'h';
  if (d < 30) return (Math.round(d * 10) / 10).toString().replace(/\.0$/, '') + 'd';
  if (d < 90) return Math.round(d / 7) + 'wk';
  if (d < 365) return (d / 30.4).toFixed(1) + 'mo';
  return (d / 365).toFixed(1) + 'yr';
}
function fmtCost(c) {
  if (c < 10) return '$' + c.toFixed(2);
  if (c < 1000) return '$' + Math.round(c);
  if (c < 10000) return '$' + (Math.round(c / 100) / 10).toString().replace(/\.0$/, '') + 'k';
  return '$' + Math.round(c / 1000) + 'k';
}
function etaWorkNote(workPct, doneT, totT) {
  return workPct > 0
    ? `<b>${workPct}%</b> done · ${doneT}/${totT} tasks`
    : `<b>0%</b> · 0/${totT} tasks · not started`;
}
function renderEta() {
  const npsEff = Math.max(0.5, etaSpeed) * 1e6 * etaFleet;
  const burnEff = Math.max(0.1, etaBurn) * etaFleet;
  const remDiv = etaCull ? 2 : 1;
  let html = `<div class="eta-row head"><div>Half-degree</div><div>Work-weighted progress</div>` +
    `<div class="col-nodes">Remaining</div><div>ETA at current burn</div>` +
    `<div class="col-cost">Cost to finish</div><div>Verdict</div></div>`;
  for (const r of ETA_ROWS) {
    const cr = etaCovMap.get(r.t);
    const doneT = cr ? (cr.done || 0) : 0;
    const totT = cr ? (cr.total || r.totalTasks) : r.totalTasks;
    const workPct = totT > 0 ? Math.min(100, Math.round(100 * doneT / totT)) : 0;
    if (searchDone(cr)) {
      html += `<div class="eta-row" title="t=${r.t}: all ${totT} tasks searched">
      <div class="eta-t">t=${r.t}<small>d=${2 * r.t + 3}</small></div>
      <div><div class="work-bar"><div class="work-fill" style="width:100%"></div></div><div class="work-note"><b>100%</b> done · ${doneT}/${totT} tasks</div></div>
      <div class="eta-num col-nodes">0<small>nodes remaining</small></div>
      <div class="eta-num">–</div>
      <div class="eta-num col-cost">–</div>
      <div class="verdict v-ok" title="Every task searched; certification is separate">Search done</div>
    </div>`;
      continue;
    }
    const remFrac = Math.max(0.05, 1 - workPct / 100);
    const closedCells = proposedExclusions ? proposedKeep(r.t).closed : 0;
    const effNodes = closedCells ? proposedRange(r.t, r.nodes) : r.nodes;
    const remLo = (effNodes[0] * remFrac) / remDiv;
    const remHi = (effNodes[1] * remFrac) / remDiv;
    const daysLo = (remLo / npsEff) / 86400;
    const daysHi = (remHi / npsEff) / 86400;
    const costLo = (daysLo * 24) * burnEff;
    const costHi = (daysHi * 24) * burnEff;
    const remStr = `${fmtNodes(remLo)}–${fmtNodes(remHi)}`;
    const note = etaWorkNote(workPct, doneT, totT);
    html += `<div class="eta-row${r.t === 17 && (etaFleet * (etaCull ? 2 : 1)) < 8 ? ' infeasible' : ''}" title="t=${r.t}: ${remStr} nodes left · ${(npsEff / 1e6).toFixed(1)}M/s · $${burnEff.toFixed(2)}/hr">
      <div class="eta-t">t=${r.t}<small>d=${2 * r.t + 3}</small></div>
      <div><div class="work-bar"><div class="work-fill" style="width:${workPct}%"></div></div><div class="work-note">${note}</div></div>
      <div class="eta-num col-nodes">${remStr}<small>nodes remaining${closedCells ? ` · ${closedCells} cells closed` : ''}</small></div>
      <div class="eta-num">${fmtDays(daysLo)} – ${fmtDays(daysHi)}<small>at ${(npsEff / 1e6).toFixed(1)}M nodes/s</small></div>
      <div class="eta-num col-cost">${fmtCost(costLo)} – ${fmtCost(costHi)}<small>at $${burnEff.toFixed(2)}/hr burn</small></div>
      <div class="verdict ${r.cls}" title="Calibrated nodes ÷ live speed/burn">${r.verdict}</div>
    </div>`;
  }
  patchHtml($('etaRows'), html);
  patchHtml($('etaFoot'),
    `ETA = remaining nodes ÷ speed (default seven V32s: 224 vCPU, 56M nodes/s floor, $2.64/hr); cost = ETA × burn, modelled. ` +
    `<b>Root-bound caps:</b> t=14–17 nodes cut to 62–85% for the 15 cells PR #146 removes (estimated from the t=13 ledger, not measured). ` +
    `<b>Cellblock (reviewed/active, #920):</b> closes t=14 A0/B0/B1 L=7,8 + A1 L=7; sampler Dec 29 (2,000 paths/slice, predates v7) t=14 8.74e12 nodes without, 3.62e12 with = 3,350–4,020 core-hours, 15–18 h, $40–47 modelled excl. survivor/reuse-off/tail. ` +
    `t=15 at most 62% (a ceiling, not a bracket: open cells are not thinned). Estimates, not measured. ` +
    (etaFleet > 1 ? `<b>Bigger fleet:</b> ETA divides by ${etaFleet}, total cost unchanged. ` : '') +
    (etaCull ? `<b>2× cull assumed:</b> remaining nodes, ETA and cost all halve. ` : '') +
    (proposedExclusions ? `<b>Proposed exclusions on (unreviewed):</b> the outlined heat-map cells read as excluded and every row from t=16 loses them. ` +
      `<b>t=16–17</b> are a ceiling, not a bracket: each closed cell is credited at what the cell at the same depth below its cap cost at t=13, and open cells are not thinned, so ` +
      [16, 17].map(t => `t=${t} keeps ${Math.round(100 * proposedKeep(t).keep)}%`).join(', ') + ` of its nodes. ` +
      `A B0 cell that closes without its A1 partner is credited nothing, because the t=13 ledger books that tree on A1. Workers do not skip any of these cells. ` : `<b>Proposed exclusions off:</b> t=16-17 use production caps only; Cellblock t=14-15 closures are active and counted either way. `) +
    `<b>Cost is modelled, so read it as a floor:</b> it is nodes ÷ live speed × live burn. On 2026-12-22 the same kind of model said $25.32 for AWS while AWS billed $38.35 (1.51×), mostly node-hours the model never counted (docs/COST_ACCOUNTING.md). ` +
    `<b>t=17 is the wall:</b> closing the full proof needs better mathematics, not just more cloud.`);
}
function setProposedExclusions(on, redraw = true) {
  proposedExclusions = on;
  const btn = $('propToggle');
  btn.setAttribute('aria-pressed', on ? 'true' : 'false');
  btn.textContent = on ? 'Proposed exclusions: on' : 'Proposed exclusions: off';
  if (!redraw) return;
  renderEta();
  if (typeof render === 'function') render();
}
// Node unit tests (eta.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { fmtDays, fmtCost, etaWorkNote };
}
