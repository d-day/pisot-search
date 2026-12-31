// Auto-raise of the DynamoDB piece table, decided from the pulses the relay already receives.
// Pure functions only (no I/O), so the rules can be tested without a Worker.
//
// Each node's pulse carries ddb: {actual, wanted_s, paced_s, ...}. The relay adds up wanted_s over the
// nodes that pulsed recently (the same sum the dashboard shows), and when that is close to the table's
// capacity it asks the existing updater for the smallest rung that leaves room. Off unless
// DDB_AUTO_RAISE=1. Lowering stays with cluster/orchestrator/ddb_idle_watchdog.py.

export const LADDER = [25, 100, 200, 300, 400, 500];
export const STALE_MS = 60 * 1000;      // a node silent this long no longer counts (as on the dashboard)
export const SETTLE_MS = 45 * 1000;     // after a raise, wait this long before deciding again
export const REMEMBER_MS = 120 * 1000;  // a raise counts as the cap this long, until nodes report it
export const BACKOFF_MS = 30 * 1000;    // after a failed call, wait this long
export const PACED_TRIGGER_S = 2;       // fleet-wide seconds spent waiting for the table in one sample
// Above the free tier, waiting raises the table only while demand is also at least this share of the cap.
// Each node's budget holds only ~2 s of its share, so one big cell scan waits whatever the table size:
// dynstress-1 (2026-12-31) went 300 -> 400 -> 500 on 2 s of waiting at demand ~50 (12% of 400).
export const PACED_MIN_UTIL = 0.4;
export const FREE_TIER = 25;            // at the free tier waiting alone still raises (shares are tiny there)

export function settings(env) {
  const num = (v, d) => { const n = Number(v); return Number.isFinite(n) && n > 0 ? n : d; };
  const max = Math.min(500, Math.max(25, Math.round(num(env && env.DDB_AUTO_MAX, 200))));
  const util = Math.min(0.95, Math.max(0.1, num(env && env.DDB_AUTO_UTIL, 0.7)));
  return { on: !!env && env.DDB_AUTO_RAISE === '1', max, util };
}

// One entry per host, the newest pulse of each, like sumDdbFeeds in docs/dashboard.html.
// atCap: when given, waiting time counts only for nodes that already run that cap (a node still on the old
// cap reports waiting that the raise has not had time to remove).
export function fleetDdb(byHost, now, atCap = 0) {
  let cap = 0, demand = 0, paced = 0, nodes = 0, lowest = Infinity;
  for (const { ddb, ms } of byHost.values()) {
    if (!ddb || typeof ddb !== 'object' || now - ms > STALE_MS) continue;
    const a = Number.isFinite(ddb.actual) && ddb.actual > 0 ? Math.round(ddb.actual) : 25;
    if (a > cap) cap = a;
    if (Number.isFinite(ddb.wanted_s) && ddb.wanted_s >= 0) demand += ddb.wanted_s;
    if (Number.isFinite(ddb.paced_s) && ddb.paced_s >= 0 && a >= atCap) paced += ddb.paced_s;
    if (a < lowest) lowest = a;
    nodes += 1;
  }
  return { cap: cap || 25, demand: Math.round(demand * 10) / 10, paced: Math.round(paced * 10) / 10, nodes,
           lowest: nodes ? lowest : 0 };
}

// Smallest rung with rung >= demand / util that is above cap, or null. Never above max.
export function pickRung(demand, cap, util, max) {
  const need = demand / util;
  const up = LADDER.filter(r => r > cap && r <= max);
  if (!up.length) return null;
  return up.find(r => r >= need) || up[up.length - 1];
}

// state: {lastTarget, lastRaiseAt, backoffUntil}. Returns {action, reason, ...numbers}.
export function decide(byHost, now, cfg, state) {
  let f = fleetDdb(byHost, now);
  const out = { action: 'none', reason: '', cap: f.cap, demand: f.demand, paced: f.paced, nodes: f.nodes, target: null };
  if (!cfg.on) { out.reason = 'off'; return out; }
  if (!f.nodes) { out.reason = 'no_nodes'; return out; }
  if (state.backoffUntil && now < state.backoffUntil) { out.reason = 'backoff'; return out; }
  if (state.lastRaiseAt && now - state.lastRaiseAt < SETTLE_MS) { out.reason = 'settling'; return out; }
  let cap = f.cap;
  const remembered = state.lastTarget && state.lastRaiseAt && now - state.lastRaiseAt < REMEMBER_MS;
  if (remembered) cap = Math.max(cap, state.lastTarget);
  out.cap = cap;
  // Every node must run the raised cap before the next decision: until then the nodes' own waiting time and
  // demand describe the old cap (late-join-6: a third raise came from waiting that predated the second).
  if (remembered && f.lowest < state.lastTarget) { out.reason = 'adopting'; return out; }
  f = fleetDdb(byHost, now, cap);
  out.paced = f.paced;
  const busy = f.demand >= cfg.util * cap;
  const stalled = f.paced >= PACED_TRIGGER_S && (cap <= FREE_TIER || f.demand >= PACED_MIN_UTIL * cap);
  if (!busy && !stalled) { out.reason = 'below'; return out; }
  const target = pickRung(f.demand, cap, cfg.util, cfg.max);
  if (target === null) { out.reason = cap >= cfg.max ? 'at_max' : 'no_rung'; return out; }
  out.action = 'raise';
  out.reason = busy ? 'demand' : 'paced';
  out.target = target;
  return out;
}
