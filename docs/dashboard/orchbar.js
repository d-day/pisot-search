// Orchestrator bar of docs/dashboard.html: the orchEsc/orchProviderKey/orchHoldShort formatters,
// the frozen-disk, spent and disk cells, orchNodeRow, the CPU history and sparkline, orchSelfRow,
// syncNodesSlot and renderOrch. The page loads this file before its main script block, and
// analysis/dashboard_page.js runs the same file the same way, so the two never drift.
// Definitions only: orchExpanded, lastOrch, orchSparkHeld and nodesSlotH stay in the main
// block (the bar listeners beside them read them too), and the PROVIDERS/fmt*/pill helpers
// resolve when the renderers run, after every script has loaded.
const orchEsc = v => String(v ?? '').replace(/[&<>"]/g,
  c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
function orchProviderKey(n) {
  const k = String(n.provider || '').toLowerCase();
  const key = PROVIDER_ALIASES[k] || k;
  return key;
}
function orchHoldShort(hold) {
  const h = String(hold || '');
  let m = /^stopped by (.+)$/.exec(h);
  if (m) return m[1];
  m = /^powered itself off: (.+)$/.exec(h);
  return m ? `self: ${m[1]}` : h;
}
let frozenByNode = null;
function applyFrozenDisks(doc) {
  const disks = doc && doc.disks;
  if (!disks || !Array.isArray(disks.frozen)) return false;
  const rates = disks.rates || {};
  const by = {};
  for (const d of disks.frozen) {
    if (!d || !d.source_node) continue;
    const g = by[d.source_node] || (by[d.source_node] = { n: 0, size: 0, items: [] });
    const rate = rates[d.provider] || {};
    const held = Number.isFinite(d.stored_gb) ? d.stored_gb : null;
    const cost = held != null && Number.isFinite(rate.usd_per_gb_month) ? held * rate.usd_per_gb_month : null;
    const size = Number(d.size_gb) || 0;
    g.n++; g.size += size;
    g.items.push({ alias: d.alias, place: d.place, size, held, cost, upper: !!rate.upper_bound,
      keep: String(d.keep_until || ''), on: d.stored_on || '' });
  }
  frozenByNode = by;
  return true;
}
const fzSize = v => Number.isInteger(v) ? String(v) : v.toFixed(1);
const fzHeld = v => v >= 100 ? v.toFixed(1) : v.toFixed(2);
const fzCost = c => c < 0.005 ? '<$0.01' : `$${c.toFixed(2)}`;
function orchFrozenCell(name) {
  if (!frozenByNode) return '<span class="orch-frozen"></span>';
  const g = frozenByNode[name];
  if (!g) return '<span class="orch-frozen"><span class="fz-none">no frozen disks</span></span>';
  const known = g.items.every(i => i.held != null);
  const priced = g.items.every(i => i.cost != null);
  const held = g.items.reduce((s, i) => s + (i.held || 0), 0);
  const cost = g.items.reduce((s, i) => s + (i.cost || 0), 0);
  const upper = g.items.some(i => i.upper);
  const lines = g.items.map(i => `${i.alias} · ${i.place} · ` +
    (i.held != null ? `${fzHeld(i.held)} of ${fzSize(i.size)} GB` : `size ${fzSize(i.size)} GB, data held not read`) +
    (i.cost != null ? ` · ${i.upper ? 'at most ' : ''}${fzCost(i.cost)}/mo` : '') +
    (/^undecided/i.test(i.keep) ? ' · keep-until undecided' : ''));
  const on = g.items.map(i => i.on).filter(Boolean).sort()[0];
  const tip = [`${name}: ${g.n} frozen disk${g.n > 1 ? 's' : ''}, billed while nothing runs`, ...lines,
    `GB are the clouds' own (2^30 bytes)${on ? `; read ${on}` : ''}. Rates and sizes: docs/disks.json`].join('\n');
  return `<span class="orch-frozen" title="${orchEsc(tip)}"><b class="fz-n">🧊 ${g.n}</b>` +
    (known
      ? `<span class="fz-gb"><b>${Math.round(held)}</b>/${Math.round(g.size)} GB</span>`
      : `<span class="fz-gb">≤${Math.round(g.size)} GB</span><span class="fz-unread">held not read</span>`) +
    (priced ? `<span class="fz-cost">${upper ? '≤' : ''}${fzCost(cost)}/mo</span>` : '') + `</span>`;
}
const SPENT_TIP = 'Estimated, not billed: the node\'s hours on times its hourly rate, as of its last published feed. ' +
  'What each cloud actually billed is in the Total Billed Cost card, by cloud (the totals we pull are per cloud, not per node).';
const CLOUD_NAME = { aws: 'AWS', gcp: 'Google', oci: 'Oracle' };
// status_cost.json says when it was built (generated_ts). Its per-node figures cover only the days it had seen, so an
// old one understates every node; say so on the row instead of showing it as current. No timestamp: age unknown, no flag.
function costSummaryAgeH(nowMs) {
  const ts = Number(costLedger && costLedger.generated_ts || 0);
  return ts > 0 ? Math.max(0, (nowMs / 1000 - ts) / 3600) : null;
}
function orchSpentSpan(n) {
  if (n.free) return '<span title="Oracle Always Free: no charge, so nothing is counted">$0.00 spent</span>';
  const b = costLedger && costLedger.billed_by_node, got = b && b.nodes && b.nodes[n.name];
  if (got && Number.isFinite(got.usd)) {
    const cloud = CLOUD_NAME[got.cloud] || got.cloud, thru = b.through && b.through[got.cloud];
    const when = `${b.since ? ` from ${b.since}` : ''}${thru ? ` through ${thru}` : ''}`;
    const lost = b.unattributed && b.unattributed[got.cloud];
    const days = `${got.days} day${got.days === 1 ? '' : 's'}`;
    const own = Number(got.billed_usd) > 0 ? Number(got.billed_usd) : 0;
    const lostTxt = !lost ? ''
      : own ? ` $${Number(lost).toFixed(2)} of the ${cloud} bill is in no row: what carries no tag, or fell on days with no machine time recorded.`
      : ` $${Number(lost).toFixed(2)} of the ${cloud} bill fell on days with no machine time recorded, before the ledger started, and is in no row.`;
    const shared = `the real ${cloud} bill for the ${days} with machine time recorded${thru ? ` (up to ${thru})` : ''}, each day's bill shared out by each machine's modelled time that day, so the machines add up to the bill.`;
    const tip = got.basis === 'billed'
      ? (own ? `Billed by ${cloud} to this node by its tag, ${days}${thru ? ` (up to ${thru})` : ''}, before credits.` + lostTxt
             : `Billed by ${cloud}${when}, before credits: the whole ${cloud} bill, because this is the only machine there.`) +
        ' Bills run up to two days behind.'
      : (own ? `$${own.toFixed(2)} of this is ${cloud}'s own figure for this node (its tag); the rest is estimated for days before the tag counted from ${shared}`
             : `Estimated from ${shared.replace('bill for the', 'bill, for the')}`) +
        lostTxt + ' Bills run up to two days behind.';
    const ageH = costSummaryAgeH(Date.now()), old = ageH != null && ageH > BILLED_MAX_AGE_H;
    const warn = old ? `STALE: this cost summary (status_cost.json) was built ${Math.round(ageH)} h ago, so newer machine time and bills are not in this figure.\n` : '';
    return `<span${old ? ' class="orch-spent-stale"' : ''} title="${orchEsc(warn + tip)}">$${got.usd.toFixed(2)}${got.basis === 'billed' ? '' : ' (est.)'}${old ? ` ⚠ ${Math.round(ageH)}h old` : ''}</span>`;
  }
  return n.spend_usd != null && Number(n.spend_usd) > 0
    ? `<span title="${orchEsc(SPENT_TIP)}">$${Number(n.spend_usd).toFixed(2)} (est.)</span>` : '';
}
function orchDiskSpan(d) {
  const k = d && d.disk;
  if (!k || !isLive(d) || !Number.isFinite(k.used_gb) || !Number.isFinite(k.total_gb) || k.total_gb <= 0) return '';
  const full = k.used_gb / k.total_gb;
  const tip = `Disk use measured on the node itself: ${k.used_gb} of ${k.total_gb} GB used` +
    (Number.isFinite(k.free_gb) ? `, ${k.free_gb} GB free` : '') + ` (GB of 2^30 bytes, as the clouds count). Limits per cloud: docs/disks.json`;
  return `<span class="orch-disk${full >= 0.85 ? ' low' : ''}" title="${orchEsc(tip)}">disk ${Math.round(k.used_gb)}/${Math.round(k.total_gb)} GB</span>`;
}
function orchNodeRow(n, d) {
  const key = orchProviderKey(n);
  const known = PROVIDERS.some(p => p.key === key);
  const tag = known ? providerName(key) : n.tagText || String(n.provider || '?').toUpperCase();
  const off = poweringOffOf(d, n);
  const grace = off ? null : graceOf(d, n);
  const live = !off && isLive(d) && n.state !== 'stopped';
  const stateCls = off ? '' : n.state === 'running' ? (d && !live ? 'stale' : 'live') : n.state === 'pending' ? 'stale' : '';
  let slotCpu = '', slotHourly = '', slotTask = '';
  if (live) {
    if (Number.isFinite(d.cpu_pct)) {
      const pct = Math.max(0, Math.min(100, d.cpu_pct));
      slotCpu = `<span class="orch-cpu" title="CPU use of the whole machine"><i><b style="width:${pct.toFixed(0)}%"></b></i>` +
        `${pct.toFixed(0)}%${d.vcpus ? ` of ${d.vcpus}c` : ''}</span>`;
    } else if (d.vcpus) slotCpu = `<span>${d.vcpus}c</span>`;
    const hourly = feedHourlyUsd(d);
    if (n.free) slotHourly = '<span title="Oracle Always Free: no charge">$0.00/h</span>';
    else if (hourly > 0) slotHourly = `<span title="What it costs per hour now (modelled)">$${hourly.toFixed(2)}/h</span>`;
    const tasks = d.active_tasks || [];
    const taskName = a => a.label || `${a.case || ''}${a.t ?? ''} d${a.delta ?? '?'} L${a.L ?? '?'}`;
    const um = unmanagedOf(d) || cpuBusyOf(d);
    slotTask = tasks.length
      ? `<span class="orch-task" title="${orchEsc(tasks.map(taskName).join('\n'))}">${orchEsc(taskName(tasks[0]))}${tasks.length > 1 ? ` +${tasks.length - 1}` : ''}</span>`
      : n.task ? `<span class="orch-task">${orchEsc(n.task)}${n.taskSub ? ` <span style="color:var(--muted);font-weight:400">${orchEsc(n.taskSub)}</span>` : ''}</span>`
      : n.pulse_task ? `<span class="orch-task">${orchEsc(n.pulse_task)}</span>`
      : um && !(d.active_nodes > 0) ? `<span class="orch-hold">unmanaged · ${orchEsc(coresText(um))}</span>` : '<span>idle</span>';
  } else if (d && !off) slotCpu = `<span title="The node's feed stopped updating">silent ${orchEsc(fmtDur(Math.round(feedAgeSec(d) || 0)))}</span>`;
  if (!off && !slotCpu && Number.isFinite(n.pulse_cpu_pct)) {
    const pct = Math.max(0, Math.min(100, n.pulse_cpu_pct));
    slotCpu = `<span class="orch-cpu" title="CPU use from orchestrator pulse"><i><b style="width:${pct.toFixed(0)}%"></b></i>${pct.toFixed(0)}%</span>`;
  }
  if (!off && !slotTask && n.pulse_task && !n.hold) {
    slotTask = `<span class="orch-task">${orchEsc(n.pulse_task)}</span>`;
  }
  if (n.hold) {
    const why = `<span class="orch-why" title="${orchEsc(n.hold)}">parked: ${orchEsc(orchHoldShort(n.hold))}</span>`;
    slotTask = slotTask ? `<span>${slotTask} · ${why}</span>` : why;
  }
  const fx = flexNodeOf(n.name), fp = fx ? flexRowParts(fx, n.hold) : null;
  const noMachine = !!fp && fp.state !== 'running';
  if (noMachine) {
    slotCpu = `<span><span class="flex-word-phone">${fp.word}</span></span>`;   // a phone hides the state column's words
    slotHourly = '';
    slotTask = fp.why;
  }
  if (fp && fp.oldHtml) slotTask = `<span>${slotTask ? slotTask + ' · ' : ''}${fp.oldHtml}</span>`;
  const nameHtml = fp ? `<button type="button" class="flex-more-btn" data-flex="${orchEsc(n.name)}" aria-expanded="${fp.open}" title="The machine, and what Oracle answered to the last tries">${orchEsc(n.name)}</button>` : orchEsc(n.name);
  const spent = orchSpentSpan(n);
  const vc = d && Number(d.vcpus) > 0 ? Number(d.vcpus) : Number(n.vcpus) > 0 ? Number(n.vcpus) : 0;
  const cls = known ? key : n.tagClass || '';
  const ink = inkOf(flexTagOf.get(n.name));
  const vcTag = vc ? `<span class="svc-tag vc ${cls}${ink.cls}"${ink.attr} title="${vc} vCPUs">V${vc}</span>` : '';
  const active = n.state === 'running' || n.state === 'pending';
  const diskOrFrozen = active
    ? `<span class="orch-frozen">${orchDiskSpan(d)}</span>`
    : orchFrozenCell(n.name);
  return `<div class="orch-node-row">` +
    `<span class="orch-name">${nameHtml}</span>` +
    `<span class="orch-tags"><span class="svc-tag ${cls}${ink.cls}"${ink.attr}>${orchEsc(tag)}</span>${vcTag}</span>` +
    `<span class="orch-state"${n.pulse_ts_ms ? ' data-beat-row' : ''}><span ${orchRowDotAttrs(stateCls, 'orch-row-' + n.name, n.pulse_ts_ms)}></span> ${noMachine ? fp.word : off ? `<span title="The node's last upload said it is powering itself off; the cloud has not caught up yet">powering off</span>` : grace ? graceSpan(grace) : orchEsc(n.state || '?')}${n.mode === 'watch' ? ' · watch-only' : ''}</span>` +
    `<span class="orch-facts">${slotCpu || '<span></span>'}${slotHourly || '<span></span>'}${slotTask || '<span></span>'}</span>` +
    `<span class="orch-spent">${spent}</span>` +
    diskOrFrozen + (fp && fp.open ? fp.more : '') +
    `</div>`;
}
let lastNodeFeeds = {};
let lastOrchNode = null;
const ORCH_CPU_KEEP_MS = 120000;
let orchCpuPts = [];
function noteOrchCpu(o) {
  if (!o) return;
  const add = (t, v) => {
    if (typeof t !== 'number' || typeof v !== 'number' || !Number.isFinite(t) || !Number.isFinite(v)) return;
    if (orchCpuPts.length && t <= orchCpuPts[orchCpuPts.length - 1][0]) return;
    orchCpuPts.push([t, v]);
  };
  const h = Array.isArray(o.cpu_hist) ? o.cpu_hist : [];
  const end = o.cpu_hist_ms, step = (Number(o.cpu_step_sec) || 1) * 1000;
  h.forEach((v, i) => add(end - (h.length - 1 - i) * step, v));
  add(feedMs(o), o.cpu_pct);
  const newest = orchCpuPts.length ? orchCpuPts[orchCpuPts.length - 1][0] : 0;
  while (orchCpuPts.length && orchCpuPts[0][0] < newest - ORCH_CPU_KEEP_MS) orchCpuPts.shift();
}
// A bar's colour from its day's `ratio` (the share of busy minutes over what Oracle's rule needs): red at 1 or less
// (that day alone would count as idle), amber at 3 (the watchdog's "watch" line), green at 8 or more, and a straight
// blend in between. A day with no ratio (an older watchdog) is plain green.
const ORCH_BAR_STOPS = [[1, [248, 113, 113]], [3, [251, 191, 36]], [8, [52, 211, 153]]];
function orchBarColour(ratio) {
  const S = ORCH_BAR_STOPS, last = S[S.length - 1];
  let c = last[1];
  if (Number.isFinite(ratio)) {
    if (ratio <= S[0][0]) c = S[0][1];
    else if (ratio < last[0]) {
      const i = S.findIndex(s => ratio <= s[0]), [r0, c0] = S[i - 1], [r1, c1] = S[i], t = (ratio - r0) / (r1 - r0);
      c = c0.map((x, k) => Math.round(x + (c1[k] - x) * t));
    }
  }
  return '#' + c.map(x => x.toString(16).padStart(2, '0')).join('');
}
// `days` is the status file's cpu_minutes.daily: one {day, pct, ratio} per UTC day, newest last. Each becomes a tiny
// bar in a strip under the line, inside the same 44x16 box (the line gets the rest), so the widget does not grow.
function orchSparkSvg(pts, note = '', days = []) {
  if (!pts || pts.length < 2) return '';
  const W = 44, H = 16, pad = 1.5, BARS = 7, BAR_TOP = 40;
  const bars = (Array.isArray(days) ? days : []).filter(d => d && Number.isFinite(d.pct)).slice(-BARS);
  const BH = bars.length ? 4 : 0, LH = bars.length ? H - BH - 1 : H;   // line height; bars use the last BH px
  const t1 = pts[pts.length - 1][0], t0 = t1 - ORCH_CPU_KEEP_MS;
  const top = Math.max(20, Math.ceil(Math.max(...pts.map(p => p[1])) / 10) * 10);
  const xy = pts.map(([t, v]) => `${Math.max(0, (t - t0) / ORCH_CPU_KEEP_MS * W).toFixed(1)},` +
    `${(LH - pad - Math.min(v, top) / top * (LH - 2 * pad)).toFixed(1)}`).join(' ');
  const last = pts[pts.length - 1][1];
  const tip = `Orchestrator CPU ${last.toFixed(0)}% · last ${Math.round((t1 - pts[0][0]) / 1000)}s · scale 0–${top}%` +
    (note ? ` · ${note}` : '') +
    (bars.length ? ` · bars: 95th percentile per day, ${bars.map(d => d.pct.toFixed(0) + '%').join(' ')} (Oracle idles a machine under 20%)` : '');
  const gap = 1.5, bw = (W - gap * (BARS - 1)) / BARS;
  const rects = bars.map((d, i) => {
    const h = Math.max(1, Math.min(BH, d.pct / BAR_TOP * BH));
    return `<rect x="${((BARS - bars.length + i) * (bw + gap)).toFixed(1)}" y="${(H - h).toFixed(1)}" ` +
      `width="${bw.toFixed(1)}" height="${h.toFixed(1)}" fill="${orchBarColour(d.ratio)}"/>`;
  }).join('');
  return `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Orchestrator CPU">` +
    `<title>${orchEsc(tip)}</title>` +
    `<line x1="0" y1="${LH - pad}" x2="${W}" y2="${LH - pad}" stroke="#1e2a4a" stroke-width="1"/>` +
    `<polyline points="${xy}" fill="none" stroke="#2ee6a8" stroke-width="1.5" stroke-linejoin="round"/>${rects}</svg>`;
}
function orchSelfRow(o, d) {
  if (!o || !o.host) return '';
  const wd = o.watchdog || {};
  const nowS = Date.now() / 1000;
  const every = Math.max(30, Number(o.check_interval_sec) || 120);
  const fresh = o.updated_ts && nowS - o.updated_ts <= 5 * every;
  const wdState = wd.state || 'unknown';
  const updTs = wd.last_check_ts || o.updated_ts;
  const updAgo = updTs ? fmtDur(Math.max(0, nowS - updTs)) + ' ago' : '—';
  const n = { name: o.host, provider: 'orch', tagText: 'ORCH', tagClass: 'orch', free: true, vcpus: Number(o.vcpus) > 0 ? Number(o.vcpus) : (d && d.vcpus) || 0,
    state: fresh || (d && isLive(d)) ? 'running' : 'unknown',
    task: wdState === 'running' ? 'watchdog' : `watchdog ${wdState}`,
    taskSub: `(upd. ${updAgo})` };
  return orchNodeRow(n, d);
}
function syncNodesSlot() {
  const slot = $('nodesSlot'), box = $('orchNodes'), chart = $('sparkCard');
  if (!slot || !box || !chart || !slot.style) return;
  const bench = $('viewBench') && !$('viewBench').classList.contains('hidden');
  const open = !!(orchExpanded && lastOrch);
  box.classList.toggle('hidden', !open);
  chart.classList.toggle('hidden', open || bench);
  if (bench && !open) { slot.style.height = ''; return; }
  // The open list is as tall as its rows: no fixed height, so no inner scrollbar. Clear the height BEFORE measuring:
  // the list fills the slot, so a pinned slot would only measure itself and the list could never grow.
  if (open) slot.style.height = '';
  // Measure the Nodes list even while hidden, then give the chart that
  // height: chart and dropdown swap in place, the page does not jump.
  if (box.innerHTML) {
    let h = open ? box.offsetHeight : 0;
    if (!h && box.innerHTML) {
      const prev = box.className;
      box.className = prev.replace('hidden', '').trim();
      box.style.visibility = 'hidden'; box.style.position = 'absolute';
      box.style.width = slot.offsetWidth + 'px'; box.style.height = 'auto';
      h = box.offsetHeight;
      box.className = prev; box.style.visibility = ''; box.style.position = '';
      box.style.width = ''; box.style.height = '';
    }
    if (h > 0) nodesSlotH = h;
  }
  const quiet = chart.classList.contains('spark-quiet');
  if (open) return;
  if (nodesSlotH > 0 && !quiet) slot.style.height = nodesSlotH + 'px';
  else if (quiet) slot.style.height = '';   // the chart card is gone, so the slot holds no empty space
}
function renderOrch(o, nodeFeeds, orchNodeFeed) {
  const bar = $('orchBar'), st = $('orchState');
  if (!bar || !st) return;
  lastOrch = o || null;
  if (nodeFeeds) lastNodeFeeds = nodeFeeds;
  if (orchNodeFeed !== undefined) lastOrchNode = orchNodeFeed;
  const feeds = lastNodeFeeds;
  const expandBtn = $('orchExpand');
  const nodesBox = $('orchNodes');
  for (const c of ['live', 'stale', 'alert']) bar.classList.remove(c);
  if (expandBtn) {
    expandBtn.disabled = !o;
    expandBtn.textContent = orchExpanded && o ? 'Nodes ▴' : 'Nodes ▾';
    expandBtn.setAttribute('aria-expanded', String(!!(orchExpanded && o)));
    expandBtn.classList.toggle('on', !!(orchExpanded && o));
  }
  const sparkEl = $('orchSpark');
  if (!o) {
    if (sparkEl) sparkEl.classList.add('hidden');
    st.innerHTML = '<span class="dot"></span> watchdog not set up';
    bar.title = 'Orchestrator: nothing published yet, no status_orchestrator.json (see docs/ORCHESTRATOR.md)';
    if (nodesBox) { nodesBox.innerHTML = ''; nodesBox.classList.toggle('hidden', true); }
    syncNodesSlot();
    return;
  }
  const nowS = Date.now() / 1000;
  const age = o.updated_ts ? Math.max(0, nowS - o.updated_ts) : null;
  const every = Math.max(30, Number(o.check_interval_sec) || 120);
  const fresh = age != null && age <= 5 * every;
  const wd = o.watchdog || {};
  const checkAge = wd.last_check_ts ? Math.max(0, nowS - wd.last_check_ts) : null;
  const checkStuck = checkAge != null && checkAge > 5 * every;
  const nodes = Array.isArray(o.nodes) ? o.nodes : [];
  const up = nodes.filter(n => n.state === 'running' || n.state === 'pending');
  const parked = nodes.filter(n => n.hold);
  const alerts = Array.isArray(o.alerts) ? o.alerts : [];
  bar.classList.add(alerts.length ? 'alert' : fresh && !checkStuck ? 'live' : 'stale');
  const ago = ts => ts ? fmtDur(Math.max(0, nowS - ts)) + ' ago' : '—';
  const wdState = wd.state || 'unknown';
  const parts = [
    `<span ${dotAttrs(fresh && !checkStuck ? 'live' : 'stale', 'orch', o)}></span> <b>${up.length}/${nodes.length} up</b>`,
  ];
  noteOrchCpu(o);
  const parkedNote = parked.length ? `${parked.length} parked: ${parked.map(n => n.name).join(', ')}` : '';
  const sparkHtml = orchSparkSvg(orchCpuPts, parkedNote, o.cpu_minutes && o.cpu_minutes.daily);
  if (wdState !== 'running') parts.push(`<span class="orch-alert" title="The watchdog is not running, so nothing restarts preempted nodes">watchdog ${orchEsc(wdState)}</span>`);
  if (alerts.length) parts.push(`<span class="orch-alert" title="${orchEsc(alerts.join('\n'))}">⚠ ${alerts.length} alert${alerts.length > 1 ? 's' : ''}</span>`);
  if (!fresh) parts.push(`<span class="orch-hold">silent ${age != null ? fmtDur(age) : '?'}</span>`);
  else if (checkStuck) parts.push(`<span class="orch-alert" title="The watchdog is up but its last check was long ago">no check for ${fmtDur(checkAge)}</span>`);
  const parkedHtml = parked.length ? ` <span class="orch-parked">· <span class="orch-hold" title="${orchEsc(parked.map(n => `${n.name}: ${n.hold}`).join('\n'))}">${parked.length} parked</span></span>` : '';
  const line = parts[0] + parkedHtml + parts.slice(1).map(p => ' · ' + p).join('');
  if (st.innerHTML !== line) st.innerHTML = line;
  if (sparkEl) {
    sparkEl.classList.toggle('hidden', !sparkHtml);
    if (!sparkHtml) orchSparkHeld = false;
    if (!orchSparkHeld && sparkEl.innerHTML !== sparkHtml) sparkEl.innerHTML = sparkHtml;
  }
  const who = `Orchestrator ${o.host || '?'}${o.shape ? ` (${o.shape})` : ''} · watchdog ${wdState} · last check ${ago(wd.last_check_ts)}`;
  bar.title = [who, ...nodes.map(n => `${n.name} (${n.provider || '?'}): ${n.state || '?'}${n.hold ? ' · parked: ' + n.hold : ''}`)].join('\n');
  if (nodesBox) {
    const shown = nodes.filter(n => {
      const key = orchProviderKey(n);
      return !PROVIDERS.some(p => p.key === key) || providerOn(key);
    });
    const hiddenCount = nodes.length - shown.length;
    const own = orchSelfRow(o, lastOrchNode);
    const rows = `<div class="orch-rows">${own}${shown.map(n => orchNodeRow(n, feeds[n.name])).join('')}</div>` +
      (hiddenCount ? `<div class="orch-nodes-note">${hiddenCount} node${hiddenCount > 1 ? 's' : ''} ` +
        'hidden by the provider switches</div>' : '') +
      (!shown.length && !hiddenCount && !own ? '<div class="orch-nodes-note">no nodes listed</div>' : '');
    if (nodesBox.innerHTML !== rows) {
      const at = document.activeElement, held = at && at.dataset && at.dataset.flex;   // a redraw must not drop the keyboard's place
      nodesBox.innerHTML = rows;
      const btn = held && [...nodesBox.querySelectorAll('[data-flex]')].find(b => b.dataset.flex === held);
      if (btn) btn.focus({ preventScroll: true });
    }
  }
  syncNodesSlot();
}
// Node unit tests (orchbar.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { orchEsc, orchProviderKey, orchHoldShort, applyFrozenDisks, fzSize, fzHeld,
    fzCost, orchFrozenCell, SPENT_TIP, CLOUD_NAME, costSummaryAgeH, orchSpentSpan, orchDiskSpan,
    orchNodeRow, ORCH_CPU_KEEP_MS, orchCpuPts, noteOrchCpu, ORCH_BAR_STOPS, orchBarColour,
    orchSparkSvg, orchSelfRow, syncNodesSlot, renderOrch };
}
