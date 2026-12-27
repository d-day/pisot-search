// Dashboard simulator. Loaded by docs/dashboard.html on every visit; it draws its buttons but stays off until the
// switch is turned on (or the address has ?simulate), and while off the page reads only real feeds.
//
// It plays out each kind of test run with made-up status feeds, so the page can be seen doing
// its work (docs/DASHBOARD.md, "Simulator"). Nothing is fetched and nothing is sent: every feed
// is built here, in the shape watch_status.py publishes, and goes through the page's own code.
//
//   PisotSim.frame(scenarioId, elapsedSec, nowMs, opts) -> {gcp, aws: {tag: feed}, ora: {}, local, orch}
//   PisotSim.mount(host, getNow) -> draws the buttons into `host` and returns the control object
//
// The cell lists are the ones the real watcher enumerates (analysis/test_dashboard_sim.py checks
// them against watch_status.py). Sizes come from docs/SMOKE_TESTS.md where it has them: about
// 150k nodes per second per worker, t=9 in 9.41M nodes, t=10 in about 105M. Where the repository
// has no figure (certificate bytes, a watched program's memory) the number is a plausible guess.
(function (root) {
'use strict';

const QUADS = ['A0', 'A1', 'B0', 'B1'];
// Highest L of each quadrant at t = 8..11 (every quadrant runs from L=2 up).
const L_MAX = {
  8: { A0: 6, A1: 6, B0: 9, B1: 9 }, 9: { A0: 6, A1: 6, B0: 9, B1: 9 },
  10: { A0: 9, A1: 9, B0: 9, B1: 10 }, 11: { A0: 9, A1: 9, B0: 10, B1: 10 },
};
const DEG = { 8: '18-20', 9: '20-22', 10: '22-24', 11: '24-26' };
const GRID_L = 14;                      // the heat map has one column for each L = 2..15
const NPS_PER_WORKER = 150e3;           // docs/SMOKE_TESTS.md
const TOTAL_NODES = { 8: 0.62e6, 9: 9.41e6, 10: 105e6, 11: 945e6 };
const TOTAL_Q = { 8: 0, 9: 18, 10: 1480, 11: 5200 };
const SURVIVORS = { 8: 0, 9: 9, 10: 220, 11: 1900 };
// Cells whose size SMOKE_TESTS.md gives: key `${t}${quad}${L}` -> [nodes, Q]. A null Q is left to the model.
const FIXED = { '9B1L4': [578e3, 12], '10B1L4': [5.5e6, 80], '11B1L3': [8.5e6, 449], '10A1L5': [17.0e6, 0], '10B0L6': [15.7e6, null] };

// ---------------------------------------------------------------- small helpers
function hash(str) { let h = 2166136261; for (const c of str) { h ^= c.charCodeAt(0); h = Math.imul(h, 16777619); } return h >>> 0; }
function rng(seed) {
  let a = hash(String(seed));
  return () => { a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}
const gauss = r => Math.sqrt(-2 * Math.log(r() || 1e-9)) * Math.cos(2 * Math.PI * r());
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const slug = s => String(s).replace(/[^A-Za-z0-9._-]/g, '');

// ---------------------------------------------------------------- cells
// Every cell of the real search at half-degree t, with a size drawn from a fixed seed.
const _cellCache = {};
function cellsOf(t) {
  if (_cellCache[t]) return _cellCache[t];
  const cells = [];
  for (const quad of QUADS) for (let L = 2; L <= L_MAX[t][quad]; L++)
    cells.push({ t, quad, case: quad[0], delta: Number(quad[1]), L, label: `${quad[0]}${t} d${quad[1]} L${L}`, key: `${t}${quad}L${L}` });
  const r = rng('cells' + t);
  const fixed = cells.filter(c => FIXED[c.key]);
  const fixedNodes = fixed.reduce((s, c) => s + FIXED[c.key][0], 0);
  const free = cells.filter(c => !FIXED[c.key]);
  const raw = free.map(c => Math.exp(0.75 * c.L) * Math.exp(0.6 * gauss(r)));
  const rawSum = raw.reduce((s, v) => s + v, 0);
  const rest = Math.max(TOTAL_NODES[t] - fixedNodes, TOTAL_NODES[t] * 0.2);
  free.forEach((c, i) => { c.nodes = Math.round(rest * raw[i] / rawSum); });
  for (const c of fixed) c.nodes = FIXED[c.key][0];
  const fixedQ = fixed.reduce((s, c) => s + (FIXED[c.key][1] || 0), 0);
  const qRate = Math.max(0, TOTAL_Q[t] - fixedQ) / (TOTAL_NODES[t] - fixedNodes || 1);
  for (const c of cells) c.q = FIXED[c.key] && FIXED[c.key][1] != null ? FIXED[c.key][1] : Math.round(c.nodes * qRate);
  const s = SURVIVORS[t], qTotal = cells.reduce((n, c) => n + c.q, 0) || 1;
  let given = 0;
  for (const c of cells) { c.surv = Math.round(s * c.q / qTotal); given += c.surv; }
  if (cells.length && given !== s) { const big = cells.reduce((a, b) => b.q > a.q ? b : a); big.surv += s - given; }
  return (_cellCache[t] = cells);
}

// ---------------------------------------------------------------- nodes
// The nodes a simulated run may use: the feed's name, the slot it fills on the page, and its size.
const NODES = {
  'GCP': { slot: 'gcp', host: 'gcs-cent1', provider: 'gcp', vcpus: 32 },
  'AWS-E1': { slot: 'aws', host: 'aws-east1', provider: 'aws', vcpus: 32 },
  'AWS-E2': { slot: 'aws', host: 'aws-east2', provider: 'aws', vcpus: 32 },
  'AWS-W2': { slot: 'aws', host: 'aws-west2', provider: 'aws', vcpus: 32 },
};
const ORCH_ORDER = ['AWS-E1', 'AWS-E2', 'AWS-W2', 'GCP'];

// ---------------------------------------------------------------- the work, as a schedule
// Plays the run once, in steps of dt virtual seconds, and keeps what each step looked like. A frame
// is then a lookup, so the same run always looks the same, and any moment can be asked for.
function schedule(spec) {
  const cells = spec.cells.map(c => ({ ...c, rem: c.cost != null ? c.cost : c.nodes, start: null, owners: [], done: false, splits: 0 }));
  const nodes = spec.nodes.map(n => ({ ...n, rate: n.workers * NPS_PER_WORKER, active: [] }));
  const totalRate = nodes.reduce((s, n) => s + n.rate, 0);
  const work = cells.reduce((s, c) => s + c.rem, 0);
  const dt = clamp(work / totalRate * 1.3 / 240, 0.02, 1);
  const events = [], steps = [];
  let next = 0, now = 0, guard = 0;
  const ev = (node, action, c) => events.push({ at: now, node: node.tag, action, cell: c });
  // Free slots take the next unclaimed cell. (A steal is a node taking over a lapsed lease, which only
  // happens when a node dies: no scenario here kills a node, so none shows one.)
  const fill = () => {
    for (const n of nodes) {
      while (n.active.length < n.window && next < cells.length) {
        const c = cells[next++]; c.start = now; c.owners.push(n); n.active.push(c); ev(n, 'claim', c);
      }
    }
  };
  fill();
  while (cells.some(c => !c.done) && guard++ < 6000) {
    for (const n of nodes) {
      if (!n.active.length) continue;
      const each = n.rate / n.active.length * dt;
      for (const c of n.active.slice()) c.rem -= each;
    }
    now += dt;
    for (const c of cells) {
      if (c.done) continue;
      if (spec.subTimeout && c.start != null) {
        const due = Math.min(3, Math.floor((now - c.start) / spec.subTimeout));
        if (c.rem > 0 && due > c.splits) { c.splits = due; ev(c.owners[0], 'split', c); }
      }
      if (c.rem <= 0) {
        c.done = true; c.rem = 0; ev(c.owners[0], 'complete', c);
        for (const n of nodes) n.active = n.active.filter(x => x !== c);
      }
    }
    fill();
    steps.push({ at: now, frac: cells.map(c => 1 - clamp(c.rem / (c.cost != null ? c.cost : c.nodes), 0, 1)),
      active: nodes.map(n => n.active.map(c => cells.indexOf(c))), done: cells.map(c => c.done) });
  }
  return { cells, nodes, events, steps, dt, total: now };
}
const cache = new Map();
function planOf(id, opts) {
  const key = id + '|' + (opts.fail ? 1 : 0);
  if (!cache.has(key)) cache.set(key, SCENARIOS[id].build(opts));
  return cache.get(key);
}
function stepAt(plan, tau) {
  const i = clamp(Math.floor(tau / plan.sched.dt) - 1, 0, plan.sched.steps.length - 1);
  return plan.sched.steps[i];
}

// ---------------------------------------------------------------- the feed of one node
function proofBaseline() {
  const by = [], cells = [];
  for (const t of [8, 9, 10, 11]) {
    const cs = cellsOf(t);
    by.push({ t, deg: DEG[t], done: cs.length, total: cs.length });
    for (const c of cs) cells.push({ case: c.case, t, delta: c.delta, L: c.L, state: 'done' });
  }
  return { by, cells };
}
const BASE = proofBaseline();

function rowsFor(plan, doneOf, failed) {
  const byT = new Map();
  plan.runCells.forEach((c, i) => { if (!byT.has(c.t)) byT.set(c.t, []); byT.get(c.t).push([c, i]); });
  return [...byT.keys()].sort((a, b) => a - b).map(t => {
    const row = { t, total: byT.get(t).length, done: 0, off_grid_done: 0, cells: {} };
    for (const quad of QUADS) {
      let s = '';
      for (let L = 2; L < 2 + GRID_L; L++) {
        const hit = byT.get(t).find(([c]) => c.quad === quad && c.L === L);
        s += !hit ? 'x' : failed.has(hit[1]) && doneOf(hit[1]) ? 'f' : doneOf(hit[1]) ? 'd' : 'p';
      }
      row.cells[quad] = s;
    }
    for (const [, i] of byT.get(t)) if (doneOf(i)) row.done++;
    return row;
  });
}

// What one node publishes at virtual second `tau` of the run.
function nodeFeed(plan, node, tau, nowMs, spec, ctx) {
  const sc = plan.sched, st = stepAt(plan, tau), ni = sc.nodes.indexOf(node);
  const finished = ctx.finished;
  const done = i => finished || (st && st.done[i]);
  const failed = ctx.failedCells || new Set();
  const rows = plan.runCells.length ? rowsFor(plan, done, failed) : [];
  const stages = spec.stages ? spec.stages(plan, tau, st, finished, ctx) : null;   // before the tasks: a program's tasks show its step
  const total = rows.reduce((n, r) => n + r.total, 0), doneN = rows.reduce((n, r) => n + r.done, 0);
  const mine = finished || !st ? [] : st.active[ni] || [];
  const speedNow = finished ? 0 : node.rate * (mine.length ? 1 : 0);
  const tasks = mine.map(i => {
    const c = sc.cells[i], f = st.frac[i], sub = clamp(Math.round(c.nodes / 3e5), 8, 600);
    const surv = Math.round(c.surv * f), dead = Math.round(surv * clamp(f * 1.2 - 0.1, 0, 1));
    const a = { label: c.label, case: c.case, t: c.t, delta: c.delta, L: c.L, done: Math.round(sub * f), total: sub,
      pct: Math.round(f * 1000) / 10, nodes: Math.round(c.nodes * f), Q: Math.round(c.q * f), surv, dead_pisots: dead,
      valid_pisots: 0, pending_lll: surv - dead, ckpt_age_sec: 2, state: 'unknown', waiting_on: null, test_run: plan.runId };
    if (spec.taskStage) a.stage = spec.taskStage(c, f);
    if (spec.taskFix) spec.taskFix(a, c, f, ctx);
    return a;
  });
  const events = plan.sched.events.filter(e => e.at <= tau);
  const counts = {}, recent = [];
  for (const e of events) if (e.node === node.tag) counts[e.action] = (counts[e.action] || 0) + 1;
  for (const e of events.filter(e => e.node === node.tag).slice(-12))
    recent.push({ id: `${plan.runId}-${node.tag}-${e.action}-${e.cell.key}-${Math.round(e.at * 1000)}`,
      ts: new Date(nowMs - (tau - e.at) / ctx.speed * 1000).toISOString(), action: e.action, case: e.cell.case, t: e.cell.t,
      delta: e.cell.delta, L: e.cell.L, mode: 'speculative' });
  const searched = st ? plan.sched.cells.reduce((s, c, i) => s + c.nodes * (done(i) ? 1 : st.frac[i]), 0) : 0;
  const hist = [];
  for (let k = 59; k >= 0; k--) {
    const tk = tau - k * ctx.speed;
    const sk = tk > 0 ? stepAt(plan, tk) : null;
    const working = !!(sk && !finished && tk < plan.sched.total && (sk.active[ni] || []).length);
    // The watcher's history samples carry ts, nps and cpu (watch_status.py), so the sparkline can show either.
    hist.push({ ts: Math.floor(nowMs / 1000) - k, nps: working ? node.rate : 0,
                cpu: working ? Math.min(100, Math.round(1000 * node.workers / node.vcpus) / 10) : 0 });
  }
  const run = {
    id: plan.runId, shared: !!spec.shared, cells_sha: 'sim' + hash(plan.runId).toString(16).padStart(9, '0').slice(0, 9),
    kind: spec.kind, by: 'Drew', about: spec.about, searcher: null, verifier: null,
    started_ts: Math.floor((nowMs - tau / ctx.speed * 1000) / 1000), work: spec.work || null,
    stages,
    pieces: null,   // no simulated run uses the piece queue (docs/PIECE_QUEUE.md)
    caps_mode: 'certified', sub_timeout: spec.subTimeout || 0, git_sha: null,
    total, done: doneN, finished_ts: finished ? Math.floor(ctx.finishedAtMs / 1000) : null, ended: null, rows,
    surv: tasks.reduce((s, a) => s + a.surv, 0), dead: tasks.reduce((s, a) => s + a.dead_pisots, 0), valid: 0, valid_cells: [],
  };
  const busy = spec.cpuPct ? spec.cpuPct(stages, node) : Math.min(node.workers, mine.length ? node.workers : 0);
  const idle = false;
  return {
    completed_tasks: 0, surv_done: 0, surv_active: tasks.reduce((s, a) => s + a.pending_lll, 0), dead_pisots: 0, valid_pisots: 0,
    valid_cells: [], pending_lll: tasks.reduce((s, a) => s + a.pending_lll, 0), active_nodes: tasks.reduce((s, a) => s + a.nodes, 0),
    done_nodes: Math.round(searched), total_nodes: Math.round(sc.cells.reduce((s, c) => s + c.nodes, 0)),
    active_tasks: tasks, inactive_checkpoints: [], coverage_by_t: BASE.by, coverage_cells: BASE.cells,
    certificate_by_t: [], test_certificate_by_t: [], run_mode: 'speculative', test_run: run,
    updated_ms: nowMs, updated_ts: Math.floor(nowMs / 1000), publish_interval_sec: 1, publish_period_sec: 1,
    vcpus: node.vcpus, current_nps: idle ? 0 : speedNow, cum_usd: 0, est_usd: 0, hourly_usd: 0,
    elapsed_sec: Math.round(tau / ctx.speed), cpu_pct: Math.min(100, Math.round(1000 * busy / node.vcpus) / 10), history: hist,
    action_feed: { counts, since_ts: run.started_ts, recent },
    ...(ctx.extra ? ctx.extra(node) : {}),
  };
}

// ---------------------------------------------------------------- the orchestrator's view of the run
function orchFeed(plan, nowMs, ctx) {
  const used = new Set(plan.nodes.map(n => n.tag));
  const nodes = ORCH_ORDER.map(tag => {
    const info = NODES[tag], up = used.has(tag) && !(ctx.poweredOff && ctx.poweredOff.has(tag));
    const hold = ctx.poweredOff && ctx.poweredOff.has(tag) ? 'powered itself off: self-test failed' : up ? null : 'stopped by stop.sh';
    return { name: info.host, provider: info.provider, state: up ? 'running' : 'stopped', mode: info.provider === 'aws' ? 'watch' : 'restart', hold };
  });
  return { updated_ts: Math.floor(nowMs / 1000) - 20, host: 'orch-a1', shape: 'VM.Standard.A1.Flex 2c/12GB', check_interval_sec: 120,
    watchdog: { state: 'running', last_check_ts: Math.floor(nowMs / 1000) - 20, started_ts: Math.floor(nowMs / 1000) - 3 * 86400 },
    nodes, spend_usd: 0, budget_usd: 80, alerts: [] };
}

// ---------------------------------------------------------------- the nine scenarios
const node = (tag, workers, window) => ({ tag, workers, window, vcpus: NODES[tag].vcpus, rate: 0 });
const pick = (cs, keys) => keys.map(k => cs.find(c => c.key === k));
const about = (what, learn, series) => ({ what, learn, series });
const SIM_NOTE = 'This is a simulation on the dashboard page: no machine is doing this work.';

const SCENARIOS = {
  search: {
    label: 'Search', tip: 'A plain test search of the whole t=11 row on three machines that share one queue, with a 2 s split timer.',
    kind: '',
    build() {
      const cells = cellsOf(11);
      const sched = schedule({ cells, nodes: [node('GCP', 32, 5), node('AWS-E1', 32, 5), node('AWS-E2', 32, 5)], shared: true, subTimeout: 2 });
      return { runId: 'sim-search-t11', runCells: cells, sched, nodes: sched.nodes, spec: SCENARIOS.search };
    },
    shared: true, subTimeout: 2,
    about: about(`${SIM_NOTE} The whole t=11 row is searched by three machines that share one list of cells and split slow cells.`,
      'How fast three machines finish a row together, and how often a slow cell is split or taken over.', 'This test stands alone and has no follow-up.'),
  },
  smoke: {
    label: 'Smoke', tip: 'The whole t=9 row on one worker: about a minute of work (docs/SMOKE_TESTS.md).',
    kind: 'smoke',
    build() {
      const cells = cellsOf(9);
      const sched = schedule({ cells, nodes: [node('GCP', 1, 1)] });
      return { runId: 'sim-smoke-t9', runCells: cells, sched, nodes: sched.nodes, spec: SCENARIOS.smoke };
    },
    about: about(`${SIM_NOTE} The whole t=9 row is searched by one worker as a quick check that nothing is broken.`,
      'Whether the search still runs from start to finish and gives the known answers.', 'This test stands alone and has no follow-up.'),
  },
  benchmark: {
    label: 'Benchmark', tip: 'Four peak cells with known sizes (B9, B10, B11 and A10) on eight workers.',
    kind: 'benchmark',
    build() {
      const keys = ['9B1L4', '10B1L4', '11B1L3', '10A1L5'];
      const cells = keys.map(k => cellsOf(Number(k.match(/^\d+/)[0])).find(c => c.key === k));
      const sched = schedule({ cells, nodes: [node('AWS-E1', 8, 4)] });
      return { runId: 'sim-bench-peaks', runCells: cells, sched, nodes: sched.nodes, spec: SCENARIOS.benchmark };
    },
    timeScale: 0.5,
    about: about(`${SIM_NOTE} Four of the largest cells are searched on eight workers to measure how many nodes a second they manage.`,
      'The speed of this machine on the cells that matter most, to compare with later versions.', 'This test stands alone and has no follow-up.'),
  },
  verification: {
    label: 'Verification', tip: 'The whole t=10 row on eight workers (about 105M nodes, 90 s).',
    kind: 'verification',
    build() {
      const cells = cellsOf(10);
      const sched = schedule({ cells, nodes: [node('AWS-E1', 8, 4)] });
      return { runId: 'sim-verify-t10', runCells: cells, sched, nodes: sched.nodes, spec: SCENARIOS.verification };
    },
    about: about(`${SIM_NOTE} The whole t=10 row is searched again on eight workers and the answers are compared with the saved ones.`,
      'Whether a changed searcher still gives exactly the saved answers.', 'This test stands alone and has no follow-up.'),
  },
  recheck: {
    label: 'Recheck', tip: 'Saved certificates for t=9 and t=10 are checked again, one group at a time.',
    kind: 'verification', work: 'recheck',
    build(opts) {
      const cells = cellsOf(9).concat(cellsOf(10));
      const sum = cells.reduce((n, c) => n + c.nodes, 0), k = 60 * 16 * NPS_PER_WORKER / sum;   // about a minute on 16 workers
      const withCost = cells.map(c => ({ ...c, cost: c.nodes * k }));
      const sched = schedule({ cells: withCost, nodes: [node('AWS-E2', 16, 4)] });
      const bad = opts.fail ? withCost.findIndex(c => c.key === '10B0L6') : -1;
      return { runId: 'sim-recheck-t9-10', runCells: withCost, sched, nodes: sched.nodes, spec: SCENARIOS.recheck, bad };
    },
    about: about(`${SIM_NOTE} The saved certificates for t=9 and t=10 are checked again with the exact Python checker.`,
      'Whether every saved certificate still passes and every claim in it is covered.', 'This test stands alone and has no follow-up.'),
    taskFix(a) { a.dead_pisots = 0; a.surv = 0; a.pending_lll = 0; },
    stages(plan, tau, st, finished) {
      const cs = plan.runCells, n = cs.length, doneCount = finished ? n : st.done.filter(Boolean).length;
      const frac = i => finished || st.done[i] ? 1 : st.frac[i];
      const weight = cs.map((c, i) => Math.max(1, Math.round(c.nodes / 2e6)));
      const certs = cs.reduce((s, c, i) => s + Math.round(weight[i] * 30 * frac(i)), 0);
      const bytes = cs.reduce((s, c, i) => s + weight[i] * 4e5 * frac(i), 0), bytesAll = weight.reduce((s, w) => s + w * 4e5, 0);
      const failedNow = plan.bad >= 0 && (finished || st.done[plan.bad]);
      const claims = certs * 6;
      const result = finished ? (plan.bad >= 0 ? 'FAILED' : 'passed') : 'running';
      return { work: 'recheck', result, groups_done: doneCount, groups_total: n, cells_done: doneCount, cells: n,
        bytes_done: Math.round(bytes), bytes: Math.round(bytesAll), certificates: certs, expected_certificates: null,
        certificates_failed: failedNow ? 3 : 0, groups_failed: failedNow ? 1 : 0, claims, claims_uncovered: failedNow ? 11 : 0,
        expected_claims: null };
    },
    failedCells(plan) { return plan.bad >= 0 ? new Set([plan.bad]) : new Set(); },
  },
  survivors: {
    label: 'Survivors', tip: 'A checker run on the 220 known survivors of t=10: walk, LLL, long walk, check.',
    kind: 'verification', work: 'survivors',
    build(opts) {
      const cells = cellsOf(10).filter(c => c.surv > 0).map(c => ({ ...c, cost: Math.max(3e5, c.surv * 4e5) }));
      const sched = schedule({ cells, nodes: [node('AWS-E1', 8, 4)] });
      return { runId: 'sim-survivors-t10', runCells: cells, sched, nodes: sched.nodes, spec: SCENARIOS.survivors, failCell: opts.fail ? cells.length - 2 : -1 };
    },
    about: about(`${SIM_NOTE} The 220 candidates left in the t=10 row are put through the checker, from the short walk to the final check.`,
      'Whether the checker still reaches the saved answer for every candidate.', 'This test stands alone and has no follow-up.'),
    taskFix(a, c) { a.surv = c.surv; a.dead_pisots = Math.round(c.surv * a.pct / 100); a.pending_lll = a.surv - a.dead_pisots; },
    taskStage(c, f) {
      const s = c.surv; return { walk: Math.round(s * clamp(0.6 - f, 0, 0.6)), lll: Math.round(s * clamp(f < 0.5 ? f : 1 - f, 0, 0.3)), late: 0, check: Math.round(s * clamp(f - 0.7, 0, 0.3)) };
    },
    stages(plan, tau, st, finished) {
      const cs = plan.runCells, S = cs.reduce((s, c) => s + c.surv, 0);
      const f = finished ? 1 : cs.reduce((s, c, i) => s + c.surv * (st.done[i] ? 1 : st.frac[i]), 0) / S;
      const walk = Math.round(S * clamp(f * 1.6, 0, 1)), lll = Math.round(S * clamp((f - 0.1) * 1.3, 0, 1));
      const late = Math.round(lll * 0.12), check = Math.round(S * clamp((f - 0.15) * 1.18, 0, 1));
      const bad = plan.failCell >= 0 && f > 0.9;
      const settled = finished ? S : Math.min(check, S);
      return { total: S, cells: cs.length, walk: { settled: walk, now: Math.max(0, S - walk) ? Math.min(6, S - walk) : 0 },
        lll: { settled: lll, now: Math.min(4, Math.max(0, walk - lll)) }, late: { entered: late, settled: Math.round(late * clamp(f * 1.1, 0, 1)), now: Math.min(2, late) },
        check: { settled, now: Math.min(3, Math.max(0, lll - check)) }, empty: settled - (bad ? 1 : 0), found: 0,
        open: bad && finished ? 1 : 0, disagree: bad && finished ? 1 : 0 };
    },
    failedCells(plan) { return new Set(); },
  },
  program: {
    label: 'Program', tip: 'A fast gate run as a program: build, search t=8, one parity cell, compare checksums.',
    kind: 'program', work: 'program',
    build(opts) {
      // The program has its own steps; the cells only mark what it touches. One worker goes through them
      // in turn, each sized so that the whole takes as long as the steps (52 s).
      const touched = cellsOf(8).concat(cellsOf(9).filter(c => c.key === '9B1L4'));
      const each = 52 * NPS_PER_WORKER / touched.length;
      const cells = touched.map(c => ({ ...c, cost: each }));
      const sched = schedule({ cells, nodes: [node('GCP', 1, 1)] });
      return { runId: 'sim-gate-t8', runCells: cells, sched, nodes: sched.nodes, spec: SCENARIOS.program, fail: !!opts.fail };
    },
    steps: ['build', 'search-t8', 'parity-b9', 'md5-check', 'asan-check'],
    stepSec: [14, 9, 6, 2, 21],
    about: about(`${SIM_NOTE} A short gate program runs five steps in order: build, search t=8, check one cell, compare checksums, run the sanitizers.`,
      'Whether a change passes every step of the quick gate before it goes further.', 'This test stands alone and has no follow-up.'),
    taskFix(a, c, f, ctx) { a.label = ctx.stepNow || 'build'; a.pct = ctx.stepPct; a.done = ctx.stepIdx; a.total = SCENARIOS.program.steps.length; a.nodes = 0; a.state = 'unknown'; },
    stages(plan, tau, st, finished, ctx) {
      const sp = SCENARIOS.program, tot = sp.stepSec.reduce((s, v) => s + v, 0);
      const t = finished ? tot : tau / plan.sched.total * tot;
      let acc = 0, idx = 0;
      for (; idx < sp.steps.length; idx++) { if (t < acc + sp.stepSec[idx]) break; acc += sp.stepSec[idx]; }
      const failAt = 4, failedNow = plan.fail && (finished || idx >= failAt);
      const doneSteps = finished ? (plan.fail ? failAt : sp.steps.length) : Math.min(idx, plan.fail ? failAt : sp.steps.length);
      ctx.stepIdx = Math.min(idx, sp.steps.length - 1); ctx.stepNow = sp.steps[ctx.stepIdx];
      ctx.stepPct = Math.round(100 * (doneSteps) / sp.steps.length);
      const cd = finished ? plan.runCells.length : st.done.filter(Boolean).length;
      return { work: 'program', result: finished ? (plan.fail ? 'FAILED' : 'passed') : idx === 0 && t < 3 ? 'building' : 'running',
        done: doneSteps, total: sp.steps.length, failed: failedNow ? 1 : 0, now: finished ? '' : ctx.stepNow, now_sec: finished ? 0 : Math.round(t - acc),
        sec: Math.round(t), eta_sec: finished ? 0 : Math.round(tot - t), cells: plan.runCells.length, cells_done: cd,
      };
    },
  },
  watched: {
    label: 'Watched', tip: 'A long program somebody started by hand, watched from outside: time, CPU, memory, progress. No cells.',
    kind: 'watch', work: 'foreign',
    build(opts) {
      // The harness does not know this program's cells: nothing to schedule, only a clock of 120 s.
      const n = { ...node('AWS-E2', 24, 1), rate: 0, active: [] };
      const sched = { cells: [], nodes: [n], events: [], dt: 0.5, total: 120, steps: Array.from({ length: 240 }, (_, k) => ({ at: k / 2, frac: [], active: [[]], done: [] })) };
      return { runId: 'sim-watch-build', runCells: [], sched, nodes: sched.nodes, spec: SCENARIOS.watched, fail: !!opts.fail };
    },
    about: about(`${SIM_NOTE} A program that nobody started through the harness is watched from outside, so the page can show how busy the machine is.`,
      'How much of the machine the program uses and how far along it is, with no claim about its answers.', 'This test stands alone and has no follow-up.'),
    stages(plan, tau, st, finished) {
      const T = plan.sched.total, f = finished ? 1 : clamp(tau / T, 0, 1), total = 7624, done = Math.round(total * f);
      const ending = finished;
      return { work: 'foreign', result: ending ? 'ended' : 'running', units: 1, sec: Math.round(3700 * f), watching_sec: Math.round(3800 * f) + (ending ? 0 : 10),
        cores: ending ? 0.2 : 23.4 + 0.6 * Math.sin(tau), peak_cores: Math.min(23.96, 3 + 21 * f * 2), cpu_sec: Math.round(320400 * f), mem_bytes: Math.round((2.4 + 2.7 * f) * 2 ** 30),
        pids: Math.round(4 + 5 * f), read_bps: 4e5 + 6e5 * Math.abs(Math.sin(tau / 3)), write_bps: 2.5e7 * (0.4 + 0.6 * Math.abs(Math.sin(tau / 5))),
        done, total, eta_sec: ending ? 0 : Math.round((1 - f) * 3700),
        ...(ending ? (plan.fail ? { unit_result: 'exit-code', exit_status: 3 } : { unit_result: 'success', exit_status: 0 }) : {}) };
    },
    cpuPct: (s, node) => (s && s.cores) || 0,
    extra(plan) { return () => ({ unmanaged: { cores: 23.4, known: true } }); },
  },
  post: {
    label: 'Self-test', tip: 'A node tests itself when it powers on: t=8 and t=9, shown in slow motion (a real one takes about two seconds).',
    kind: 'post-fast',
    build(opts) {
      const cells = cellsOf(8).concat(cellsOf(9));
      const sched = schedule({ cells, nodes: [node('GCP', 32, 5)] });
      return { runId: 'sim-post-fast', runCells: cells, sched, nodes: sched.nodes, spec: SCENARIOS.post, bad: opts.fail ? cells.findIndex(c => c.key === '9B0L7') : -1 };
    },
    timeScale: 0.08,
    about: about(`${SIM_NOTE} A machine has just been switched on and tests itself on the small rows before it takes real work.`,
      'Whether this machine still gives the saved answers; if not, it does no work and switches itself off.', 'Part of every power-on of a proof machine.'),
    failedCells(plan) { return plan.bad >= 0 ? new Set([plan.bad]) : new Set(); },
  },
};
const ORDER = ['search', 'smoke', 'benchmark', 'verification', 'recheck', 'survivors', 'program', 'watched', 'post'];

// ---------------------------------------------------------------- a frame
// Everything the page needs at `elapsed` seconds of wall time since the button was pressed.
function frame(id, elapsedSec, nowMs, opts) {
  opts = opts || {};
  const spec = SCENARIOS[id], plan = planOf(id, opts);
  const speed = (spec.timeScale || 1) * (opts.speed || 1);
  const tau = elapsedSec * speed, total = plan.sched.total;
  const finished = tau >= total;
  const failedCells = spec.failedCells ? spec.failedCells(plan) : new Set();
  const finishedAtMs = nowMs - Math.max(0, tau - total) / speed * 1000;
  const ctx = { speed, finished, finishedAtMs, failedCells };
  const failedPost = id === 'post' && plan.bad >= 0 && finished;
  const goneAfter = 6;   // a node that failed its self-test powers off after a short grace period
  const off = failedPost && (tau - total) / speed > goneAfter;
  ctx.poweredOff = failedPost && off ? new Set(plan.nodes.map(n => n.tag)) : null;
  const out = { gcp: null, local: null, aws: {}, ora: {}, orch: orchFeed(plan, nowMs, ctx) };
  for (const n of plan.nodes) {
    if (off) continue;
    const f = nodeFeed(plan, n, Math.min(tau, total), nowMs, spec, { ...ctx, extra: spec.extra ? spec.extra(plan) : null });
    if (NODES[n.tag].slot === 'gcp') out.gcp = f; else out.aws[n.tag] = f;
  }
  out.meta = { id, label: spec.label, tau, total, speed, finished, realSec: Math.round(total), elapsedSec };
  return out;
}

// ---------------------------------------------------------------- the controls
// One bar: the switch, a menu of the nine kinds of run, Play, a speed menu, a failure switch, Pause and Reset.
// `onToggle(on)` is called when the switch is flipped. The switch starts off (or on, with `startOn`), and the controls
// stay greyed out until it is on. While it is off the page shows only real feeds.
function mount(host, getNow, onToggle, startOn) {
  const now = getNow || Date.now;
  const state = { id: null, startedAt: 0, pausedAt: null, speed: 1, fail: false, on: !!startOn };
  host.innerHTML = '<div class="sim-banner">SIMULATED · nothing on this page is real, no machine is running, and no feed is read</div>' +
    '<div class="sim-bar"><label class="sim-switch" title="Off: the page shows the real fleet. On: the page shows made-up runs and reads no feed.">' +
    '<input type="checkbox" id="simOn" class="sim-toggle"><span class="sim-label">Simulator</span><span id="simOnText">off</span></label>' +
    '<select id="simPick" aria-label="Which test run to play"></select>' +
    '<select id="simSpeed" aria-label="Playback speed"><option value="0.5">×0.5</option><option value="1" selected>×1</option><option value="2">×2</option><option value="4">×4</option></select>' +
    '<label class="sim-opt" title="Make the run end badly: a failed check, a mismatch, a program that exits with an error"><input type="checkbox" id="simFail" class="sim-toggle">failure</label>' +
    '<span class="sim-spacer"></span>' +
    '<button type="button" id="simPlay" class="sim-play">▶ Play</button><button type="button" id="simPause">Pause</button><button type="button" id="simReset">Reset</button></div>' +
    '<div class="sim-status" id="simStatus">Pick a test and press Play. Each one is drawn by the same code that draws a real run.</div>';
  const pick = host.querySelector('#simPick');
  for (const id of ORDER) {
    const o = document.createElement('option');
    o.value = id; o.textContent = SCENARIOS[id].label; o.title = SCENARIOS[id].tip;
    pick.appendChild(o);
  }
  pick.value = ORDER[0];
  const tipOf = () => { const s = SCENARIOS[pick.value]; pick.title = s ? s.tip : ''; };
  tipOf();
  const start = id => { state.id = id; state.startedAt = now(); state.pausedAt = null; state.fail = host.querySelector('#simFail').checked; mark(); };
  const mark = () => {
    const play = host.querySelector('#simPlay');
    play.textContent = state.id ? '↻ Replay' : '▶ Play';
    play.classList.toggle('on', !!state.id);
    host.querySelector('#simPause').textContent = state.pausedAt ? 'Resume' : 'Pause';
  };
  const OFF_TEXT = 'Simulator off: the page shows the real fleet. Switch it on to play a test.';
  const apply = () => {
    host.classList.toggle('sim-on', state.on);
    host.querySelector('#simOn').checked = state.on;
    host.querySelector('#simOnText').textContent = state.on ? 'on' : 'off';
    for (const el of host.querySelectorAll('.sim-bar button, .sim-bar select, #simFail')) el.disabled = !state.on;
    if (!state.on) { state.id = null; state.pausedAt = null; mark(); host.querySelector('#simStatus').textContent = OFF_TEXT; }
    else if (!state.id) host.querySelector('#simStatus').textContent = 'Pick a test and press Play. Each one is drawn by the same code that draws a real run.';
  };
  host.querySelector('#simOn').addEventListener('change', e => { state.on = e.target.checked; apply(); if (onToggle) onToggle(state.on); });
  apply();
  pick.addEventListener('change', tipOf);
  host.querySelector('#simPlay').addEventListener('click', () => { if (state.on && pick.value) start(pick.value); });
  host.querySelector('#simPause').addEventListener('click', () => {
    if (!state.id) return;
    if (state.pausedAt) { state.startedAt += now() - state.pausedAt; state.pausedAt = null; } else state.pausedAt = now();
    mark();
  });
  host.querySelector('#simReset').addEventListener('click', () => { state.id = null; state.pausedAt = null; mark(); host.querySelector('#simStatus').textContent = 'Reset. Pick a test and press Play.'; });
  host.querySelector('#simSpeed').addEventListener('change', e => {
    const was = state.speed, to = Number(e.target.value);
    if (state.id) state.startedAt = now() - (now() - state.startedAt) * was / to;   // the run keeps its place
    state.speed = to;
  });
  return {
    state,
    // The feeds for this moment, or null before a button is pressed.
    current() {
      if (!state.on || !state.id) return null;
      const t = state.pausedAt || now();
      const f = frame(state.id, Math.max(0, (t - state.startedAt) / 1000), t, { fail: state.fail, speed: state.speed });
      const m = f.meta;
      host.querySelector('#simStatus').textContent =
        `${m.label}${state.fail ? ' (failure shown)' : ''} · ${m.finished ? 'finished' : state.pausedAt ? 'paused' : 'running'} · ` +
        `simulated ${Math.min(m.tau, m.total).toFixed(0)} s of ${m.realSec} s · shown at ×${(m.speed).toFixed(2).replace(/\.?0+$/, '')} of real speed`;
      return f;
    },
  };
}

const api = { frame, mount, SCENARIOS, ORDER, cellsOf, L_MAX, TOTAL_NODES };
if (typeof module !== 'undefined' && module.exports) module.exports = api;
else root.PisotSim = api;
})(typeof window !== 'undefined' ? window : globalThis);
