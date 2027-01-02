// Conductor of docs/dashboard.html: renderAll reads every feed and redraws
// every block (pills, heartbeat, KPIs, sparkline, heat grid, checkpoint
// rows, ETA). The page loads this file before its main script block, and
// analysis/dashboard_page.js runs the same file the same way, so the two
// never drift. Definitions only: checkpointTasks and the fleet/switch state
// stay in the main block, etaSpeed/etaBurn/etaCovMap stay in dashboard/eta.js,
// and the renderers and fmt* helpers resolve when renderAll runs, after
// every script has loaded.
function renderAll(gcp, aws, localFeed = null, ora = null, orch = null, orchNode = null) {
  const local = runningLocal(localFeed);
  unhideRunningProviders({ gcp, aws, ora, local }, orch);
  $('heatLegLocal').classList.toggle('off', !local);
  if (!providerOn('local')) $('pillLocal').classList.add('hidden');
  applyProviderSwitches();
  const feedOf = (merged, tag) => ((merged && merged._feeds) || []).find(x => x.tag === tag);
  const allNodes = [
    { name: FEED_NODE_NAME.GCP, svc: 'gcp', d: gcp },
    ...DEFAULT_AWS_LIST.map(x => ({ name: FEED_NODE_NAME[x.tag] || x.tag, svc: 'aws', d: (feedOf(aws, x.tag) || {}).data || null })),
    ...DEFAULT_ORA_LIST.map(x => ({ name: FEED_NODE_NAME[x.tag] || x.tag, svc: 'ora', d: (feedOf(ora, x.tag) || {}).data || null })),
    { name: FEED_NODE_NAME.LOCAL, svc: 'local', d: local },
  ];
  renderOrch(orch, Object.fromEntries(allNodes.filter(n => n.d).map(n => [n.name, n.d])), orchNode);
  renderServicePill('Gcp', gcp);
  renderServicePill('Aws', aws);
  renderServicePill('Ora', ora);
  renderServicePill('Local', local);
  const svcs = [gcp, aws, ora, local].filter(Boolean);
  const liveSvcs = svcs.filter(isLive);
  renderDdbCap([...svcs, ...allNodes.map(n => n.d)].filter(Boolean));
  beatHeartbeat([...svcs, orch].filter(Boolean));
  const totNps = liveSvcs.reduce((s, d) => s + (d.current_nps || 0), 0);
  const totActNodes = liveSvcs.reduce((s, d) => s + (d.active_nodes || 0), 0);
  $('kpiNps').textContent = (totNps / 1e6).toFixed(2) + 'M/s';
  $('kpiNodes').textContent = `${fmtNodes(totActNodes)} active (${liveSvcs.length} live)`;
  const sharedMax = key => Math.max(0, ...svcs.map(d => d[key] || 0));
  const totDone = sharedMax('completed_tasks');
  const totSesDone = sharedMax('session_completed');
  $('kpiDone').textContent = svcs.length ? fmtShort(totDone) : '—';
  $('kpiDone').title = svcs.length ? `${exact(totDone)} tasks finished` : '';
  $('kpiDoneSub').textContent = `+${totSesDone} this session`;
  const totSurv = sharedMax('surv_done') +
    liveSvcs.reduce((s, d) => s + (d.surv_active || 0), 0);
  const totDead = sharedMax('dead_pisots');
  const totValid = sharedMax('valid_pisots');
  const kpiSurvEl = $('kpiSurv');
  kpiSurvEl.textContent = `${fmtShort(totSurv)} / ${fmtShort(totDead)}`;
  kpiSurvEl.title = `${totSurv.toLocaleString('en-US')} survivors / ${totDead.toLocaleString('en-US')} dead`;
  renderFoundBanner(svcs, totValid);
  kpiSurvEl.style.color = foundState(svcs, totValid) === 'unexpected' ? 'var(--red)' : '';
  const kpiSurvSubEl = $('kpiSurvSub');
  kpiSurvSubEl.textContent = `${fmtShort(totSurv)} AM-GM · ${fmtShort(totDead)} dead · ${totValid} valid`;
  kpiSurvSubEl.title = `${totSurv.toLocaleString('en-US')} AM-GM · ${totDead.toLocaleString('en-US')} dead · ${totValid} valid`;
  const totElap = Math.max(0, ...svcs.map(d => d.cum_elapsed_sec ?? d.elapsed_sec ?? 0));
  const cost = costSummary(
    [['aws', 'AWS', aws, isLive(aws)], ['gcp', 'GCP', gcp, isLive(gcp)],
     ['ora', 'ORA', ora, isLive(ora)], ['local', 'LOCAL', local, isLive(local)]],
    costLedger, liveSvcs.length, totActNodes + liveSvcs.filter(d => !(d.active_nodes > 0) && (unmanagedOf(d) || cpuBusyOf(d))).length);
  const billed = billedSummary(billedData);
  renderBilledPill(billedData, billed);
  const costLabel = $('kpiCostLabel');
  if (billed) {
    costLabel.textContent = 'Total Billed Cost';
    $('kpiCost').textContent = billed.head;
    $('kpiElapsed').textContent = billed.sub;
    $('kpiCostCard').title = billed.title + '\n\n' + cost.title;
  } else {
    costLabel.textContent = 'Modelled Run Cost';
    $('kpiCost').textContent = '$' + cost.total.toFixed(2);
    $('kpiElapsed').textContent =
      cost.sub || (totElap ? `wall ${fmtDur(totElap)} · modelled` : 'modelled, not billed');
    $('kpiCostCard').title = cost.title;
  }
  $('kpiElapsed').style.color = !billed && cost.idle ? 'var(--red)' : '';
  drawSpark(allNodes.filter(n => providerOn(n.svc)));
  const tagged = [];
  if (gcp && isLive(gcp)) {
    for (const a of (gcp.active_tasks || [])) tagged.push({ svc: 'gcp', svcTag: 'GCP', ...a });
  }
  if (aws && isLive(aws)) {
    for (const a of (aws.active_tasks || [])) tagged.push({ svc: 'aws', ...a });
  }
  if (ora && isLive(ora)) {
    for (const a of (ora.active_tasks || [])) tagged.push({ svc: 'ora', ...a });
  }
  if (local && isLive(local)) {
    for (const a of (local.active_tasks || [])) tagged.push({ svc: 'local', svcTag: 'LOCAL', ...a });
  }
  for (const a of tagged) classifyCheckpoint(a, tagged);
  const covMap = new Map();
  for (const d of svcs) {
    for (const r of (d.coverage_by_t || [])) {
      const prev = covMap.get(r.t);
      if (!prev) {
        covMap.set(r.t, { t: r.t, deg: r.deg, done: r.done, total: r.total });
      } else {
        prev.done = Math.min(prev.total, Math.max(prev.done, r.done));
      }
    }
  }
  const unionDone = new Map();
  for (const d of svcs) {
    const arr = d.coverage_cells;
    if (!arr || !arr.length) continue;
    for (const [ik, st] of feedCellMap(arr)) {
      if (st !== 'done') continue;
      const t = ik >> 8;
      let u = unionDone.get(t);
      if (!u) { u = new Set(); unionDone.set(t, u); }
      u.add(ik & 255);
    }
  }
  for (const r of covMap.values()) {
    const u = unionDone.get(r.t);
    if (u) r.done = Math.min(r.total, Math.max(r.done, u.size));
  }
  const cov = [...covMap.values()].sort((a, b) => a.t - b.t);
  for (const a of tagged) a.frozenMins = a.state === 'waiting_twin' ? 0 : frozenMinsFor(a);
  checkpointTasks = tagged;
  renderHeatmap(gcp, aws, cov, local, ora);  // also draws each test run's box
  const production = tagged.filter(x => !x.test_run);
  setText($('actMeta'), checkpointMeta(production));
  patchHtml($('actList'), checkpointRows(production));
  const cloudLive = [gcp, aws, ora].filter(isLive); // seven V32s: OCI flex + AWS + GCP
  const cloudNps = cloudLive.reduce((s, d) => s + (d.current_nps || 0), 0);
  const liveVcpus = cloudLive.reduce((s, d) => s + Math.max(0, (d.vcpus || 0) - (unmanagedOf(d) ? unmanagedOf(d).cores : 0)), 0) || 224; // seven V32s default when nothing live
  const effNps = Math.max(cloudNps, liveVcpus * 0.25e6);
  const hourlyFleetUsd = (gcp && isLive(gcp) ? 0.45 : 0) + (aws && isLive(aws) ? Math.round((aws.vcpus || 32) / 32) * 0.48 : 0) + (ora && isLive(ora) ? Math.round((ora.vcpus || 32) / 32) * 0.248 : 0) || 2.64; // 3xOCI flex $0.248 + aws-east1 $0.65/east2 $0.40/west2 $0.40 (avg $0.48) + gcs-cent1 $0.45 = $2.64/hr
  $('bVcpus').textContent = `${liveVcpus} vCPUs`;
  $('bRatePerCore').textContent = `${(effNps / 1e6).toFixed(1)}M/s (${(effNps / 1e6 / liveVcpus).toFixed(2)}M/c)`;
  $('bFleetMeta').textContent = `${liveVcpus} vCPUs · ~$${hourlyFleetUsd.toFixed(2)}/hr`;
  etaCovMap = new Map(cov.map(r => [r.t, r]));
  if (cloudNps > 0) {
    etaSpeed = cloudNps / 1e6; etaBurn = hourlyFleetUsd;
    setText($('eSpeed'), etaSpeed.toFixed(2));
    patchHtml($('eBurn'), `$${etaBurn.toFixed(2)}<small>/hr</small>`);
    const gB = (gcp && isLive(gcp)) ? (gcp.current_nps || 0) * 3600 / 0.45 / 1e9 : 0;
    const aB = (aws && isLive(aws)) ? (aws.current_nps || 0) * 3600 / Math.max(0.48, Math.round((aws.vcpus || 32) / 32) * 0.48) / 1e9 : 0;
    const oB = (ora && isLive(ora)) ? (ora.current_nps || 0) * 3600 / Math.max(0.248, Math.round((ora.vcpus || 32) / 32) * 0.248) / 1e9 : 0;
    if (oB > 0) { $('foOraFill').style.width = (100 * oB / Math.max(gB, aB, oB)).toFixed(0) + '%'; $('foOraVal').textContent = oB.toFixed(1) + 'B/$'; }
    if (gB > 0 && aB > 0) {
      const mx = Math.max(gB, aB);
      $('foGcpFill').style.width = (100 * gB / mx).toFixed(0) + '%';
      $('foAwsFill').style.width = (100 * aB / mx).toFixed(0) + '%';
      $('foGcpVal').textContent = gB.toFixed(1) + 'B/$' + (gB >= aB ? ' ✓' : '');
      $('foAwsVal').textContent = aB.toFixed(1) + 'B/$' + (aB > gB ? ' ✓' : '');
      $('foGcpVal').style.cssText = gB >= aB ? 'color:#2ee6a8;font-weight:700' : '';
      $('foAwsVal').style.cssText = aB > gB ? 'color:#2ee6a8;font-weight:700' : '';
    }
  }
  renderEta();
  const rootMid = t => ROOT_CAP_KEEP[t] ? (ROOT_CAP_KEEP[t][0] + ROOT_CAP_KEEP[t][1]) / 2 : 1;
  const v061Nodes = [
    { t: 12, deg: '26–28', nodes: 35e9 },
    { t: 13, deg: '28–30', nodes: 350e9 },
    { t: 14, deg: '30–32', nodes: 3.62e12 }, // sampler Dec29 with Cellblock; 8.74e12 without
    { t: 15, deg: '32–34', nodes: 35e12 * rootMid(15) * COORD_CAP_KEEP[15][0] },
  ];
  const t12Row = cov.find(r => r.t === 12);
  const t12Done = searchDone(t12Row);
  const t12FracRem = t12Row && t12Row.total ? remainingFrac(t12Row.done, t12Row.total) : 0.85;
  const t12RemSec = (v061Nodes[0].nodes * t12FracRem) / effNps;
  const t12RemCoreHrs = (t12RemSec / 3600) * liveVcpus;
  const t12RemUsd = (t12RemSec / 3600) * hourlyFleetUsd;
  $('bT12Wall').textContent = t12Done ? 'Done' : fmtDur(t12RemSec);
  $('bT12Sub').textContent = `${(100 * (1 - t12FracRem)).toFixed(0)}% done`;
  $('bT12Core').textContent = `${t12RemCoreHrs.toFixed(1)}h`;
  $('bT12Cost').textContent = t12Done ? 'nothing left' : `est ~$${t12RemUsd.toFixed(2)} left`;
  patchHtml($('bEtaBody'), v061Nodes.map(row => {
    if (searchDone(etaCovMap.get(row.t))) {
      return `<tr><td>t=${row.t} (d${row.deg})</td><td>Search done</td><td>–</td><td>–</td><td>–</td></tr>`;
    }
    const sec = row.nodes / effNps;
    const coreH = (sec / 3600) * liveVcpus;
    const usd = (sec / 3600) * hourlyFleetUsd;
    return `<tr>
      <td>t=${row.t} (d${row.deg})</td>
      <td>~${fmtNodes(row.nodes)}</td>
      <td>${coreH >= 100 ? Math.round(coreH) + 'h' : coreH.toFixed(1) + 'h'}</td>
      <td>${fmtDur(sec)}</td>
      <td>~$${usd < 10 ? usd.toFixed(2) : Math.round(usd)}</td>
    </tr>`;
  }).join(''));
}
// Node unit tests (renderall.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { renderAll };
}
