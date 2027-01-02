// Heat grid renderer of docs/dashboard.html: setHtmlIfChanged, ALL_LS, the
// HEAT_HEAD_HTML and HEAT_PROGRAM_HEAD headers, HEAT_QUADS, qLabel, the heatCtx
// tooltip context, the ST_* cell states, ZERO_UND, the lastSinceTs/lastSinceLabel
// counting-window cache, cellMapCache, feedCellMap, renderHeatmap and the grid
// click, hover, copy and scroll listeners. The page loads this file before its
// main script block, and analysis/dashboard_page.js runs the same file the same
// way, so the two never drift. Definitions only: htmlWrites, heatLiveTags,
// heatSelected, testAbout, QUAD_IDX, EXCL_INT, RC_INT and the feed, certificate
// and legend helpers stay on the page and resolve when the grid renders, after
// every script has loaded. QUAD_IDX, EXCL_INT and RC_INT stay because their
// tables build from the HEAT_ASTRA_EXCL and HEAT_ROOT_COORD tables, which the
// page defines after this file loads.
function setHtmlIfChanged(el, html) {
  if (el.__html === html) { htmlWrites.skipped++; return false; }
  el.innerHTML = el.__html = html;
  htmlWrites.written++;
  return true;
}
const ALL_LS = Array.from({ length: 14 }, (_, i) => i + 2);
const HEAT_HEAD_HTML = '<div class="heat-row"><div class="corner" title="Half-degree t × L">t \\ L</div>' +
  ALL_LS.map(L => `<div class="colhead${L>=4&&L<=7?' peak':''}" title="L=${L}${L>=4&&L<=7?' · peak-cost band':''}">${L}</div>`).join('') +
  '<div class="donehead" title="Tasks done / total">done</div></div>';
const HEAT_PROGRAM_HEAD = '<div class="heat-row"><div class="corner" title="Half-degree t × L">t \\ L</div>' +
  ALL_LS.map(L => `<div class="colhead" title="L=${L}">${L}</div>`).join('') +
  '<div class="donehead" title="Cells done / total">done</div></div>';
const HEAT_QUADS = ['A0','A1','B0','B1'];
const qLabel = q => q[0] + 'δ' + q[1];
let heatCtx = null;
const ST_DONE = { st: 'done' }, ST_EXCL = { st: 'excluded' }, ST_PEND = { st: 'pending' }, ST_FAIL = { st: 'failed' }, ST_FAINT = { st: 'faint' };
const ZERO_UND = { und: 0, budget: 0 };
let lastSinceTs = NaN, lastSinceLabel = 'since start';
const cellMapCache = new WeakMap();
function feedCellMap(arr) {
  let m = cellMapCache.get(arr);
  if (!m) {
    m = new Map();
    for (let i = 0; i < arr.length; i++) {
      const c = arr[i], qi = (c.case === 'B' ? 2 : 0) | (c.delta ? 1 : 0);
      m.set((c.t << 8) | (c.L << 2) | qi, c.state);
    }
    cellMapCache.set(arr, m);
  }
  return m;
}
function renderHeatmap(gcp, aws, cov, local, ora = null) {
  const quads = HEAT_QUADS;
  const feeds = [
    ...(gcp ? [{ tag: 'GCP', data: gcp }] : []),
    ...((aws && aws._feeds) || (aws ? [{ tag: 'AWS-E1', data: aws }] : [])),
    ...((ora && ora._feeds) || []),
    ...(local ? [{ tag: 'LOCAL', data: local }] : []),
  ].filter(feed => feed.data);
  heatLiveTags = new Set(feeds.filter(feed => isLive(feed.data)).map(feed => feed.tag));
  for (const [id, tag] of ORA_LEGEND)
    $(id).classList.toggle('off', !heatLiveTags.has(tag));
  patchHtml($('heatLegFlex'), flexLegendHtml(heatLiveTags));
  const expectedFound = feeds.some(feed =>
    (feed.data.valid_cells || []).some(isExpectedWitness));
  const proofFeeds = feeds.filter(feed => heatFeedMode(feed.data) === 'proof');
  const testRuns = mergeTestRuns(feeds);
  const shown = feeds.filter(feed => heatFeedMode(feed.data) === 'proof' ||
    testRuns.has((testRunOf(feed.data) || {}).id));
  ingestHeatActions(shown);
  const certByT = mergeCertificateByT(feeds);
  let sinceTs = Infinity;
  for (const f of proofFeeds) {
    const ts = (f.data.action_feed || {}).since_ts;
    if (ts && ts < sinceTs) sinceTs = ts;
  }
  if (sinceTs !== lastSinceTs) {
    lastSinceTs = sinceTs;
    lastSinceLabel = Number.isFinite(sinceTs)
      ? `since ${new Date(sinceTs * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'})}`
      : 'since start';
  }
  patchHtml($('heatEventKey'),
    eventKeyHtml(proofFeeds, lastSinceLabel, 'Action counts since watcher start; they reset when a watcher restarts, and zero means none since then'));
  const addAct = (map, feed) => { for (const a of (feed.data.active_tasks || [])) {
    let t = a.t, L = a.L, cs = a.case, dl = a.delta;
    if (t == null || L == null || !cs) {
      const m = String(a.label || '').match(/^([AB])(\d+)\s+d(\d+)\s+L(\d+)/i);
      if (!m) continue;
      cs = m[1].toUpperCase(); t = parseInt(m[2], 10); dl = parseInt(m[3], 10); L = parseInt(m[4], 10);
    }
    const k = (t << 8) | (L << 2) | ((cs === 'B' ? 2 : 0) | (dl ? 1 : 0));
    let list = map.get(k);
    if (!list) { list = []; map.set(k, list); }
    list.push({ tag: HEAT_CLUSTER[a.svcTag] ? a.svcTag : feed.tag,
                pct: a.pct || 0, nodes: a.nodes || 0,
                done: a.done, total: a.total, surv: a.surv,
                dead: a.dead_pisots || 0, valid: a.valid_pisots || 0 });
  }};
  const act = new Map();
  for (const feed of proofFeeds) if (isLive(feed.data)) addAct(act, feed);
  for (const run of testRuns.values()) {
    run.act = new Map();
    for (const feed of run.feeds) if (isLive(feed.data)) addAct(run.act, feed);
    run.certByT = mergeCertificateByT(run.feeds.map(feed => ({ tag: feed.tag,
      data: { certificate_by_t: feed.data.test_certificate_by_t } })));
  }
  const proofCellMaps = [];
  for (const feed of proofFeeds) {
    const arr = feed.data.coverage_cells;
    if (arr && arr.length) proofCellMaps.push(feedCellMap(arr));
  }
  const cellStateAt = ik => {
    for (let i = proofCellMaps.length - 1; i >= 0; i--) {
      const s = proofCellMaps[i].get(ik);
      if (s !== undefined) return s;
    }
    return undefined;
  };
  const covByT = new Map(cov.map(r => [r.t, r]));
  const operating = new Set();
  for (const k of act.keys()) operating.add(k >> 8);
  for (const key of heatActionActive.keys()) { const [mode, t] = key.split('|'); if (mode === 'proof') operating.add(Number(t)); }
  const propOn = typeof proposedExclusions !== 'undefined' && proposedExclusions;
  const stateOfInt = (t, L, qi) => {
    const ik = (t << 8) | (L << 2) | qi;
    const cs = cellStateAt(ik);
    if (cs === 'done') return ST_DONE;
    const a = act.get(ik);
    if (a && a.length) {
      let o = a[0];
      for (let i = 1; i < a.length; i++) if (a[i].pct > o.pct) o = a[i];
      return { st:'active', owner:o, others:a.length > 1 ? a.filter(x => x !== o) : [] };
    }
    if (cs) return cs === 'excluded' ? ST_EXCL : cs === 'pending' ? ST_PEND : { st: cs };
    const ex = EXCL_INT.get((t << 2) | qi);
    if (ex != null && L >= ex) return ST_EXCL;
    if (propOn && RC_INT.has(ik)) return ST_EXCL;
    const cr = covByT.get(t);
    if (cr && cr.done >= cr.total) return ST_DONE;
    return ST_PEND;
  };
  const stateOf = (t, L, q) => stateOfInt(t, L, QUAD_IDX[q]);
  const testStateOf = (run, t, L, q) => {
    const st = testCellState(run.rows.get(t), L, q);
    if (st === 'done') return ST_DONE;
    if (st === 'failed') return ST_FAIL;
    const a = run.act.get((t << 8) | (L << 2) | QUAD_IDX[q]);
    if (a && a.length) {
      let o = a[0];
      for (let i = 1; i < a.length; i++) if (a[i].pct > o.pct) o = a[i];
      return { st:'active', owner:o, others:a.length > 1 ? a.filter(x => x !== o) : [] };
    }
    return st === 'excluded' ? (run.work ? ST_FAINT : ST_EXCL) : ST_PEND;
  };
  const quadUndecided = (t, L, q) => {
    const cT = certByT.get(t), uRow = undecidedRows.get(t);
    if (!cT && !uRow) return ZERO_UND;
    const live = cT ? cT.records.get(`${q[0]}_${t}_d${q[1]}_L${L}`) : null;
    const committed = uRow ? (uRow._cellMap ? uRow._cellMap.get(`${q}|${L}`)
      : (uRow.undecided_cells || []).find(c => c.case === q[0] && c.delta === Number(q[1]) && c.L === L)) : null;
    const und = Math.max(live?.undecided || 0, committed?.undecided || 0);
    if (!und) return ZERO_UND;
    const budget = Math.min(und, Math.max(live?.budget_exceeded || 0, committed?.budget_exceeded || 0));
    return { und, budget };
  };
  const testUndecided = (run, t, L, q) => {
    const cT = run.certByT.get(t);
    if (!cT) return ZERO_UND;
    const rec = cT.records.get(`${q[0]}_${t}_d${q[1]}_L${L}`);
    const und = rec?.undecided || 0;
    return und ? { und, budget: Math.min(und, rec?.budget_exceeded || 0) } : ZERO_UND;
  };
  const liveTags = feeds => new Set(feeds.filter(feed => isLive(feed.data) && !(testRunOf(feed.data) || {}).ended)
    .map(feed => feed.tag));
  const proofView = { mode: 'proof', tag: '', stateOf, undecided: quadUndecided, active: liveTags(proofFeeds) };
  const views = new Map([...testRuns.values()].map(run => [`test:${run.id}`, {
    mode: `test:${run.id}`, tag: `${run.name} ${run.id} · `, run, active: liveTags(run.feeds),
    stateOf: (t, L, q) => testStateOf(run, t, L, q),
    undecided: (t, L, q) => testUndecided(run, t, L, q) }]));
  const viewOf = mode => views.get(mode) || proofView;
  const statusHtml = (view, t, L, q) => {
    const s = view.stateOf(t, L, q);
    if (s.st === 'done' && isSampledRun(view.run))
      return `<span style="color:#2ee6a8">sampled</span> <span style="color:#8d9cbd">(tree size only, not searched)</span>`;
    if (s.st === 'done') {
      const { und, budget } = view.undecided(t, L, q);
      if (!und) return `<span style="color:#2ee6a8">done</span>`;
      const hard = budget > 0 ? ` <span style="color:#fbbf24">⏱️ ${budget}</span>` : '';
      return `<span style="color:#2ee6a8">done</span> ` +
        `<span style="display:inline-block;width:10px;height:10px;border-radius:3px;background:#0f766e"></span> ` +
        `<span style="color:#5eead4;font-weight:700">${und}</span>${hard}`;
    }
    if (s.st === 'active') {
      const cl = HEAT_CLUSTER[s.owner.tag] || HEAT_CLUSTER['AWS-E1'], o = s.owner;
      const recheck = view.run && view.run.work === 'recheck';
      const sub = o.total != null ? ` · ${o.done ?? '?'}/${o.total} ${recheck ? 'groups' : 'subtasks'}` : '';
      const pend = o.surv != null && !recheck ? ` · ${Math.max(0, o.surv - o.dead - o.valid)} pending` : '';
      let h = `<span style="color:${cl.color}">active ${cl.name} · ${o.pct.toFixed(0)}%${sub}${pend}</span>`;
      if (s.others.length) h += ' (+ ' + s.others.map(x => `${(HEAT_CLUSTER[x.tag]||{}).name || x.tag} ${x.pct.toFixed(0)}%`).join(', ') + ')';
      return h;
    }
    if (s.st === 'excluded') {
      const ex = HEAT_ASTRA_EXCL[`${t}|${q}`];
      return `<span style="color:#9aa8c7">excluded ✕${ex != null ? ` (cap from L=${ex})` : ' (branch cap)'}</span>`;
    }
    if (s.st === 'failed') return `<span style="color:#f87171;font-weight:700">certificate check FAILED</span>`;
    const faint = view.run && view.run.work === 'certs' ? 'no certificates to check'
      : view.run && view.run.work === 'recheck' ? 'no certificates in this folder'
      : view.run && view.run.work === 'program' ? 'not a cell of this run' : 'no survivors to check';
    return `<span style="color:#8d9cbd">${s.st === 'faint' ? faint : 'pending'}</span>`;
  };
  const rcNote = (mode, t, L, q) => mode === 'proof' && proofView.stateOf(t, L, q).st !== 'excluded' && rootCoordClosed(t, L, q)
    ? ' <span style="color:#e879f9" title="Cellblock: certificates reviewed and in proof (#920); workers skip this cell.">· closed by Cellblock, reviewed</span>' : '';
  const detailHtml = (mode, t, L) =>
    `<b style="color:#e7edf9">${viewOf(mode).tag}t=${t} (d=${2*t+3}) · L=${L}</b> · ` +
    quads.map(q => `${qLabel(q)} ${statusHtml(viewOf(mode), t, L, q)}${rcNote(mode, t, L, q)}`).join(' · ');
  // Frontier default: pick initial selection before building grid HTML so we never render twice.
  if (!heatSelected) {
    let pick = null;
    outer: for (let t = 8; t <= 17; t++) for (let L = 2; L <= 15; L++) {
      if (quads.some(q => stateOf(t, L, q).st === 'active' || quadUndecided(t, L, q).und > 0)) {
        pick = `proof|${t}|${L}`; break outer;
      }
    }
    heatSelected = pick || 'proof|13|3';
  }
  const cellHtml = (mode, t, L, rowState, peak = true, preSts = null) => {
    const view = viewOf(mode);
    const sts = preSts || quads.map(q => view.stateOf(t, L, q));
    let excl = 0, qs = '';
    for (let qi = 0; qi < 4; qi++) {
      const s = sts[qi];
      if (s.st === 'excluded') excl++;
      let cls = s.st === 'active'
        ? (HEAT_CLUSTER[s.owner.tag] || HEAT_CLUSTER['AWS-E1']).cls : s.st;
      if (s.st === 'done') {
        const und = view.undecided(t, L, quads[qi]);
        if (und.und > 0) cls = und.budget >= und.und ? 'hardspot' : 'undspot';
        else if (rowState === 'certified' || rowState === 'undecided') {
          cls = (L + qi) % 3 === 0 ? 'cert2' : 'cert';
        }
      }
      if (isSampledRun(view.run)) {
        if (s.st === 'done') cls = 'sampled';
        else if (s.st === 'active') cls += ' sampled';
      }
      if (mode === 'proof' && t === 17 && L === 2 && qi === 1)
        cls = expectedFound ? 'cert' : 'expected';
      const rc = mode === 'proof' && s.st !== 'excluded' && RC_INT.has((t << 8) | (L << 2) | qi) ? ' data-rc="1"' : '';
      qs += `<div class="hquad ${cls}"${rc}></div>`;
    }
    const selected = heatSelected === `${mode}|${t}|${L}` ? ' selected' : '';
    return `<button type="button" class="hcell${peak && L>=4&&L<=7?' peak':''}${selected}" data-mode="${mode}" data-t="${t}" data-l="${L}" aria-label="${mode} t ${t}, L ${L} coverage cell">${qs}${excl===4?'<span class="x">✕</span>':''}</button>`;
  };
  const rowProgress = (act, t, isDone) => {
    let running = 0, partial = 0;
    for (const [k, a] of act) {
      if ((k >> 8) !== t || isDone((k >> 2) & 63, quads[k & 3])) continue;
      running++;
      let maxPct = 0;
      for (let i = 0; i < a.length; i++) if ((a[i].pct || 0) > maxPct) maxPct = a[i].pct || 0;
      partial += Math.min(1, Math.max(0, maxPct / 100));
    }
    return { running, partial };
  };
  const rowPct = (done, total, { running, partial }) => done >= total ? 100
    : Math.min(99, Math.max(running ? 1 : 0, Math.round(100 * (done + partial) / total)));
  const heatRowHtml = (view, { cls = '', attrs = '', label, cells, pct }) =>
    `<div class="heat-row${cls}"${attrs}>${label}${cells}${pct}</div>`;
  let html = HEAT_HEAD_HTML;
  const testLines = new Map();
  for (let t = 8; t <= 17; t++) {
    let doneQ = 0, liveQ = 0, row = '';
    const cert = certByT.get(t);
    const certRow = certifiedRows.get(t);
    const undRow = undecidedRows.get(t);
    const rowState = certificateState(cert, certRow, undRow);
    for (let L = 2; L <= 15; L++) {
      const s0 = stateOfInt(t, L, 0), s1 = stateOfInt(t, L, 1), s2 = stateOfInt(t, L, 2), s3 = stateOfInt(t, L, 3);
      const sts = [s0, s1, s2, s3];
      let excl = 0;
      for (let qi = 0; qi < 4; qi++) {
        if (sts[qi].st === 'excluded') excl++;
        else if (sts[qi].st === 'done') doneQ++;
      }
      liveQ += 4 - excl;
      row += cellHtml('proof', t, L, rowState, true, sts);
    }
    const covRow = covByT.get(t);
    const pct = rowPct((covRow && covRow.total) ? covRow.done : doneQ, (covRow && covRow.total) ? covRow.total : liveQ,
      rowProgress(act, t, (L, q) => stateOf(t, L, q).st === 'done'));
    const committedCells = new Map((undRow?.undecided_cells || []).map(
      c => [`${c.case}_${t}_d${c.delta}_L${c.L}`, c.undecided]));
    const cellKeys = new Set([...committedCells.keys(),
                              ...(cert ? cert.records.keys() : [])]);
    const undByCell = [...cellKeys].map(k => [k, Math.max(
      cert?.records.get(k)?.undecided || 0, committedCells.get(k) || 0)])
      .filter(([, n]) => n > 0);
    const undecidedCount = undByCell.reduce((sum, [, n]) => sum + n, 0);
    const undBreakdown = undByCell.map(([k, n]) => {
      const m = k.match(/^([AB])_\d+_d(\d)_L(\d+)$/);
      return m ? `${m[1]}δ${m[2]} L${m[3]} (${n})` : `${k} (${n})`;
    }).join(', ');
    const rowTip = certRow ? certTitle(certRow)
      : `t=${t}: ${covRow ? `${covRow.done}/${covRow.total} tasks` : `${pct}%`}` +
        (undecidedCount ? ` · ${undecidedCount} undecided: ${undBreakdown}` : '');
    const isOperating = operating.has(t);
    const idle = !isOperating && rowState !== 'certified' &&
      rowState !== 'undecided' && pct < 100;
    const label = rowState === 'certified'
      ? `<div class="rowlabel" title="${rowTip}">t=${t}<span class="cert"><span class="cert-word">CERTIFIED</span> <span class="emoji-fixed">🔒</span></span></div>`
      : isOperating
        ? `<div class="rowlabel" title="${rowTip}">t=${t}${t===17?' <span class="exp-star">★</span>':''}${heatActionSlotHtml(proofView.mode, t, proofView.active)}</div>`
        : t === 17
          ? `<div class="rowlabel" title="${rowTip}">t=17 <span class="exp-star">★</span><small class="exp-sub">expected β here</small></div>`
          : `<div class="rowlabel" title="${rowTip}">t=${t}<small>d=${2*t+3}</small></div>`;
    const undecided = undecidedCount > 0
      ? `<span class="undecided" title="${undecidedCount.toLocaleString('en-US')} undecided: ${undBreakdown}"><span class="undbox"></span>${fmtCount(undecidedCount)}</span>` : '';
    html += heatRowHtml(proofView, {
      cls: `${rowState === 'certified' ? ' certified' : ''}${idle ? ' idle' : ''}`, label, cells: row,
      pct: `<div class="rowpct" title="${covRow ? `${covRow.done}/${covRow.total} tasks` : `${pct}% done`}"><span class="pct${pct>=100?' full':''}">${pct}%</span>${undecided}</div>` });
    for (const [mode, view] of views) {
      const { run } = view;
      const testRow = run.rows.get(t);
      if (!testRow || !testRow.total) continue;
      const prog = rowProgress(run.act, t, (L, q) => testCellState(testRow, L, q) === 'done');
      const running = prog.running;
      const testPct = rowPct(testRow.done, testRow.total, prog);
      const testCert = run.certByT.get(t);
      const testUnd = testCert ? testCert.undecided : 0;
      const differ = run.shas.size > 1
        ? ' · WARNING: the nodes in this run cover different cells' : '';
      const marks = marksFor(run);
      const testTip = `test run ${run.id} · t=${t}: ${testRow.done}/${testRow.total} ${marks.countsSteps ? 'cells' : 'tasks'} finished${!marks.countsSteps && running ? `, ${running} running` : ''} · counts toward nothing${differ}`;
      const rHtml = heatRowHtml(view, {
        cls: ' test-row', attrs: ` style="--rc:${run.color}" aria-label="test run ${run.id}, t=${t}"`,
        label: `<div class="rowlabel" title="${testTip}"><span class="test-label"><span>t=${t}</span><span class="test-tag">${run.name}${differ ? '!' : ''}</span></span>${marks.actionMarks ? heatActionSlotHtml(view.mode, t, view.active) : ''}</div>`,
        cells: ALL_LS.map(L => cellHtml(mode, t, L, rowState, marks.peakBand)).join(''),
        pct: `<div class="rowpct" title="${testTip}"><span class="pct full">${marks.countsSteps ? `${testRow.done}/${testRow.total}` : `${testPct}%`}</span>` +
          (testUnd > 0 ? `<span class="undecided" title="${testUnd.toLocaleString('en-US')} undecided in this test run"><span class="undbox"></span>${fmtCount(testUnd)}</span>` : '') +
          '</div>' });
      html += rHtml;
      testLines.set(run.id, (testLines.get(run.id) || '') + rHtml);
    }
  }
  const grid = $('heatGrid');
  let redrawn = setHtmlIfChanged(grid, html);
  const boxes = $('testBoxes');
  redrawn = setHtmlIfChanged(boxes, [...testRuns.values()].map(run =>
    testBoxHtml(run, marksFor(run).countsSteps ? HEAT_PROGRAM_HEAD : HEAT_HEAD_HTML, testLines.get(run.id) || '')).join('')) || redrawn;
  if (redrawn) settleSlots();
  showTicks();
  testAbout = new Map([...testRuns.values()].map(run => [run.id, testAboutHtml(run)]));
  refreshTestAbout();
  const showDetail = (mode, t, L) => {
    const view = viewOf(mode);
    const q = quads.find(qq => view.undecided(t, L, qq).und > 0) ||
      quads.find(qq => view.stateOf(t, L, qq).st === 'active') || 'A1';
    const cellId = `${q[0]}_${t}_d${q[1]}_L${L}`;
    patchHtml($('heatDetail'), detailHtml(mode, t, L) +
      ` <button type="button" class="copy-cell" data-copy="${cellId}" ` +
      `title="Copy cell ID ${cellId}">⧉ ${cellId}</button>`);
  };
  heatCtx = { viewOf, statusHtml, showDetail };
  const [smode, st, sl] = heatSelected.split('|');
  showDetail(smode || 'proof', Number(st || 13), Number(sl || 3));
}
{
  const tip = $('heatTooltip');
  const cellOf = e => e.target && e.target.closest ? e.target.closest('.hcell') : null;
  for (const id of ['heatGrid', 'testBoxes']) {
    const box = $(id);
    if (!box) continue;
    box.addEventListener('click', e => {
      const el = cellOf(e);
      if (!el || !heatCtx) return;
      const mode = el.dataset.mode, t = +el.dataset.t, L = +el.dataset.l;
      heatSelected = `${mode}|${t}|${L}`;
      const u = new URL(location.href);
      u.searchParams.set('t', t); u.searchParams.set('L', L);
      history.replaceState(null, '', u);
      for (const x of [...$('heatGrid').querySelectorAll('.hcell'), ...$('testBoxes').querySelectorAll('.hcell')])
        x.classList.toggle('selected', x.dataset.mode === mode && +x.dataset.t === t && +x.dataset.l === L);
      heatCtx.showDetail(mode, t, L);
      if (tip) tip.style.opacity = 0;
    });
    box.addEventListener('focusin', e => {
      const el = cellOf(e);
      if (el && heatCtx) heatCtx.showDetail(el.dataset.mode, +el.dataset.t, +el.dataset.l);
    });
    box.addEventListener('mousemove', e => {
      const el = cellOf(e);
      if (!el || !heatCtx || !tip) return;
      const mode = el.dataset.mode, t = +el.dataset.t, L = +el.dataset.l;
      hideTestAbout();
      const v = heatCtx.viewOf(mode);
      tip.innerHTML = `<b style="color:#e7edf9">${v.tag}t=${t} (d=${2*t+3}) · L=${L}</b><br>` +
        HEAT_QUADS.map(q => `${qLabel(q)} ${heatCtx.statusHtml(v, t, L, q)}`).join('<br>') +
        (mode === 'proof' && t === 17 && L === 2
          ? '<br><span style="color:#fbbf24">★ expected witness A17 δ1 L=1 · degree 38 · β≈3.001386942833</span>' : '');
      tip.style.left = Math.min(e.clientX + 16, innerWidth - 296) + 'px';
      tip.style.top = Math.min(e.clientY + 16, innerHeight - 150) + 'px';
      tip.style.opacity = 1;
    });
    box.addEventListener('mouseout', e => {
      if (tip && cellOf(e) && (!e.relatedTarget || !e.relatedTarget.closest || !e.relatedTarget.closest('.hcell')))
        tip.style.opacity = 0;
    });
  }
  const det = $('heatDetail');
  if (det) det.addEventListener('click', e => {
    const btn = e.target && e.target.closest ? e.target.closest('.copy-cell') : null;
    if (!btn) return;
    const cellId = btn.dataset.copy;
    if (navigator.clipboard) navigator.clipboard.writeText(cellId);
    btn.textContent = '✓ ' + cellId;
  });
}
addEventListener('scroll', () => { hideTestAbout(); const tip = $('heatTooltip'); if (tip) tip.style.opacity = 0; }, { passive:true });
// Node unit tests (heatmap.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { setHtmlIfChanged, ALL_LS, HEAT_HEAD_HTML, HEAT_PROGRAM_HEAD, HEAT_QUADS, qLabel,
    ST_DONE, ST_EXCL, ST_PEND, ST_FAIL, ST_FAINT, ZERO_UND, cellMapCache, feedCellMap, renderHeatmap };
}
