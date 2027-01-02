// Feed fetching and merging of docs/dashboard.html: EARLY_MAX_MS, takeEarly,
// askRelay, fetchOpt, mergeAwsFeeds, mergeOraFeeds and mergeFeeds. The page
// loads this file before its main script block, and analysis/dashboard_page.js
// runs the same file the same way, so the two never drift. Definitions only:
// JOBS_STATUS, JOBS_POLL_MS, jobsAt, drawn, resuming, the feed lists, fetch,
// and the isLive/feedMs/liveUntilMs/feedHourlyUsd/mergeUnmanaged helpers stay
// where they are and resolve when the fetchers run, after every script
// has loaded.
const EARLY_MAX_MS = 10000;   // a tab opened in the background and looked at later asks afresh
function takeEarly(url) {
  const early = globalThis.__earlyFeeds, p = early && early.map.get(url);
  if (!p) return null;
  early.map.delete(url);
  return Date.now() - early.at <= EARLY_MAX_MS ? p : null;
}
// The polls after the first. The relay is asked when somebody is waiting to see the page (a return from the background) and
// for the job list, which the bucket sends uncompressed. The other polls stay with the bucket: an unchanged file costs
// nothing there, and every call to the relay counts toward Cloudflare's daily limit.
function askRelay(feeds) {
  const early = globalThis.__earlyFeeds;
  if (!early || !early.relay || !early.relay() || (!drawn && early.map.size)) return;
  const urls = [...(resuming || !drawn ? feeds : []), ...(Date.now() - jobsAt > JOBS_POLL_MS ? [JOBS_STATUS] : [])];
  if (urls.length) early.start([...new Set(urls)]);
}
async function fetchOpt(url) {
  try {
    const res = await (takeEarly(url) || fetch(url, { cache: 'no-cache' }));
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}
function mergeAwsFeeds(feeds) { return mergeFeeds(feeds, 'aws', 'AWS-'); }
function mergeOraFeeds(feeds) { return mergeFeeds(feeds, 'ora', 'ORA-'); }
function mergeFeeds(feeds, svc, tagPrefix) {
  const valid = feeds.filter(x => x.data);
  if (!valid.length) return null;
  const live = valid.filter(x => isLive(x.data));
  const use = live.length ? live : valid;
  const maxTs = Math.max(...valid.map(x => x.data.updated_ts || 0));
  const newestFeed = valid.reduce((a, b) => feedMs(b.data) > feedMs(a.data) ? b : a).data;
  const vcpus = use.reduce((s, x) => s + (x.data.vcpus || 0), 0);
  const withCpu = use.map(x => x.data).filter(d => d.cpu_pct != null);
  const cpuCores = withCpu.reduce((s, d) => s + (d.vcpus || 1), 0);
  const cpu_pct = cpuCores ? withCpu.reduce((s, d) => s + d.cpu_pct * (d.vcpus || 1), 0) / cpuCores : null;
  const active_tasks = [];
  for (const x of live) {
    for (const a of (x.data.active_tasks || [])) active_tasks.push({ ...a, svcTag: x.tag });
  }
  const covMap = new Map();
  for (const x of valid) {
    for (const r of (x.data.coverage_by_t || [])) {
      const prev = covMap.get(r.t);
      if (!prev) covMap.set(r.t, { ...r });
      else prev.done = Math.min(prev.total, Math.max(prev.done, r.done));
    }
  }
  return {
    live_count: live.length,
    vcpus,
    cpu_pct,
    updated_ts: maxTs,
    updated_ms: newestFeed.updated_ms,
    publish_interval_sec: newestFeed.publish_interval_sec,
    publish_period_sec: newestFeed.publish_period_sec,
    current_nps: live.reduce((s, x) => s + (x.data.current_nps || 0), 0),
    active_nodes: live.reduce((s, x) => s + (x.data.active_nodes || 0), 0),
    unmanaged: mergeUnmanaged(live.map(x => x.data)),
    completed_tasks: Math.max(0, ...valid.map(x => x.data.completed_tasks || 0)),
    session_completed: Math.max(0, ...valid.map(x => x.data.session_completed || 0)),
    surv_done: Math.max(0, ...valid.map(x => x.data.surv_done || 0)),
    surv_active: live.reduce((s, x) => s + (x.data.surv_active || 0), 0),
    dead_pisots: Math.max(0, ...valid.map(x => x.data.dead_pisots || 0)),
    valid_pisots: Math.max(0, ...valid.map(x => x.data.valid_pisots || 0)),
    valid_cells: valid.flatMap(x => x.data.valid_cells || []),
    budget_cap_usd: Math.max(0, ...valid.map(x => x.data.budget_cap_usd || 0)) || null,
    cum_usd: valid.reduce((s, x) => s + (x.data.cum_usd != null ? x.data.cum_usd : (x.data.est_usd || 0)), 0),
    hourly_usd: live.reduce((s, x) => s + feedHourlyUsd(x.data), 0) || null,
    est_usd: valid.reduce((s, x) => s + (x.data.est_usd || 0), 0),
    cum_elapsed_sec: Math.max(0, ...valid.map(x => x.data.cum_elapsed_sec ?? x.data.elapsed_sec ?? 0)),
    elapsed_sec: Math.max(0, ...valid.map(x => x.data.elapsed_sec || 0)),
    coverage_by_t: [...covMap.values()],
    coverage_cells: valid.flatMap(x => (x.data.coverage_cells || []).map(c => ({ ...c, svcTag: x.tag }))),
    _feeds: valid,
    _liveUntilMs: Math.max(0, ...valid.map(x => liveUntilMs(x.data))),
    active_tasks,
    history: [],
  };
}
// Node unit tests (feeds.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { EARLY_MAX_MS, takeEarly, askRelay, fetchOpt, mergeAwsFeeds, mergeOraFeeds, mergeFeeds };
}
