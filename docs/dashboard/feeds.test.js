// Unit tests for the feed fetching/merging helpers in docs/dashboard/feeds.js.
// Run: node docs/dashboard/feeds.test.js
// (analysis/test_dashboard_feeds_unit.py runs this file in CI). No DOM needed:
// the liveness helpers, poll state and fetch are stubbed on globalThis exactly
// as the page provides them at call time.
const assert = require('assert');
Object.assign(globalThis, {
  JOBS_STATUS: 'https://jobs.test/status_jobs.json',
  JOBS_POLL_MS: 60000,
  drawn: true,
  resuming: false,
  jobsAt: Date.now(),
  isLive: d => !!(d && d.live),
  feedMs: d => (d && d.updated_ms) || 0,
  liveUntilMs: d => (d && d.live_until) || 0,
  feedHourlyUsd: d => (d && d.hourly_usd) || 0,
  mergeUnmanaged: feeds => ({ state: 'none', cores: 0, n: feeds.length }),
});
const feeds = require('./feeds.js');

let t = 0;
function eq(actual, want, label) {
  t++;
  assert.strictEqual(actual, want, label);
}
function deep(actual, want, label) {
  t++;
  assert.deepStrictEqual(actual, want, label);
}

eq(feeds.EARLY_MAX_MS, 10000, 'early answers stay fresh for ten seconds');
const ans = v => Promise.resolve({ ok: true, json: async () => v });
globalThis.__earlyFeeds = { at: Date.now(), map: new Map([['a', ans('early')]]) };
const p = feeds.takeEarly('a');
eq(typeof (p && p.then), 'function', 'a fresh early answer is taken');
eq(feeds.takeEarly('a'), null, 'an early answer is used once');
eq(feeds.takeEarly('missing'), null, 'an unasked file has no early answer');
globalThis.__earlyFeeds = { at: Date.now() - 10001, map: new Map([['b', ans('early')]]) };
eq(feeds.takeEarly('b'), null, 'an old early answer is asked again');
delete globalThis.__earlyFeeds;
eq(feeds.takeEarly('b'), null, 'no early map is no early answer');

let started = null;
function armEarly(entries = []) {
  started = null;
  globalThis.__earlyFeeds = { at: Date.now(), map: new Map(entries),
    relay: () => 'https://relay.test/snapshot', start: u => { started = u; } };
}
globalThis.drawn = true; globalThis.resuming = false; globalThis.jobsAt = Date.now();
armEarly();
feeds.askRelay(['a', 'b']);
eq(started, null, 'a plain poll stays with the bucket');
globalThis.jobsAt = 0;
feeds.askRelay(['a', 'b']);
deep(started, [globalThis.JOBS_STATUS], 'the job list due goes through the relay');
globalThis.jobsAt = Date.now(); globalThis.resuming = true;
feeds.askRelay(['a', 'b']);
deep(started, ['a', 'b'], 'a return to the tab re-asks through the relay');
globalThis.jobsAt = 0;
feeds.askRelay(['a', globalThis.JOBS_STATUS]);
deep(started, ['a', globalThis.JOBS_STATUS], 'feeds and the due job list ask once each');
globalThis.resuming = false; globalThis.drawn = false;
armEarly([['a', 1]]);
feeds.askRelay(['a', 'b']);
eq(started, null, 'the first poll already asked, so nothing is asked twice');
globalThis.drawn = true;
globalThis.__earlyFeeds.relay = () => '';
globalThis.jobsAt = 0;
feeds.askRelay(['a']);
eq(started, null, 'no known relay is the bucket as before');
delete globalThis.__earlyFeeds;
feeds.askRelay(['a']);
eq(started, null, 'no early map asks nothing');

const liveFeed = (tag, over = {}) => ({ tag, data: { live: true, updated_ms: 2000, updated_ts: 2,
  publish_interval_sec: 1, vcpus: 8, cpu_pct: 50, current_nps: 1e6, active_nodes: 1,
  completed_tasks: 10, session_completed: 1, surv_done: 100, surv_active: 5,
  dead_pisots: 90, valid_pisots: 0, cum_usd: 1, est_usd: 0.5, hourly_usd: 0.25,
  elapsed_sec: 60, cum_elapsed_sec: 120, active_tasks: [{ label: tag }], ...over } });

eq(feeds.mergeFeeds([], 'aws', 'AWS-'), null, 'no feeds is no merge');
eq(feeds.mergeFeeds([{ tag: 'AWS-E1', data: null }], 'aws', 'AWS-'), null, 'no answers is no merge');
const m = feeds.mergeFeeds([liveFeed('AWS-E1'), liveFeed('AWS-E2', { vcpus: 24, cpu_pct: 100 })], 'aws', 'AWS-');
eq(m.live_count, 2, 'two live feeds count two');
eq(m.vcpus, 32, 'live vCPUs add up');
eq(m.cpu_pct, (50 * 8 + 100 * 24) / 32, 'CPU is weighted by vCPUs');
deep(m.active_tasks, [{ label: 'AWS-E1', svcTag: 'AWS-E1' }, { label: 'AWS-E2', svcTag: 'AWS-E2' }], 'tasks keep their node tags');
eq(m.completed_tasks, 10, 'completed tasks take the max');
eq(m.hourly_usd, 0.5, 'hourly burn adds up');
deep(m.history, [], 'history starts empty');

const m2 = feeds.mergeFeeds([liveFeed('AWS-E1'),
  { tag: 'AWS-W2', data: { ...liveFeed('AWS-W2').data, live: false, updated_ms: 1000, completed_tasks: 99, surv_active: 7 } }], 'aws', 'AWS-');
eq(m2.live_count, 1, 'only live feeds count as live');
eq(m2.vcpus, 8, 'a stale feed adds no vCPUs');
eq(m2.completed_tasks, 99, 'completed tasks take the max over every answer');
eq(m2.surv_active, 5, 'active survivors count the live feeds only');
eq(m2.active_tasks.length, 1, 'tasks come from the live feeds only');
eq(m2.updated_ts, 2, 'the newest stamp wins');

const m3 = feeds.mergeFeeds([
  { tag: 'AWS-E1', data: { ...liveFeed('AWS-E1').data, live: false, updated_ms: 1000, vcpus: 4 } }], 'aws', 'AWS-');
eq(m3.live_count, 0, 'nothing live counts zero');
eq(m3.vcpus, 4, 'with nothing live the answers still count');
deep(m3.active_tasks, [], 'with nothing live no tasks show');

const m4 = feeds.mergeFeeds([
  { tag: 'AWS-E1', data: { ...liveFeed('AWS-E1').data, coverage_by_t: [{ t: 13, done: 3, total: 10 }] } },
  { tag: 'AWS-E2', data: { ...liveFeed('AWS-E2').data, coverage_by_t: [{ t: 13, done: 8, total: 10 }, { t: 14, done: 1, total: 5 }] } },
], 'aws', 'AWS-');
deep(m4.coverage_by_t, [{ t: 13, done: 8, total: 10 }, { t: 14, done: 1, total: 5 }], 'coverage takes the furthest done per t');

const m5 = feeds.mergeFeeds([
  { tag: 'AWS-E1', data: { ...liveFeed('AWS-E1').data, cpu_pct: null } }], 'aws', 'AWS-');
eq(m5.cpu_pct, null, 'no CPU figure is no CPU average');

const m6 = feeds.mergeFeeds([
  { tag: 'AWS-E1', data: { ...liveFeed('AWS-E1').data, hourly_usd: 0 } }], 'aws', 'AWS-');
eq(m6.hourly_usd, null, 'no burn rate reads as none');
eq(m6.budget_cap_usd, null, 'no cap reads as none');

const noCum = liveFeed('AWS-E1').data;
delete noCum.cum_usd;
noCum.est_usd = 2;
const m7 = feeds.mergeFeeds([{ tag: 'AWS-E1', data: noCum }], 'aws', 'AWS-');
eq(m7.cum_usd, 2, 'modelled spend without a ledger figure falls back to the estimate');

const m8 = feeds.mergeFeeds([
  { tag: 'AWS-E1', data: { ...liveFeed('AWS-E1').data, valid_cells: ['A1'] } },
  { tag: 'AWS-E2', data: { ...liveFeed('AWS-E2').data, valid_cells: ['B2', 'C3'] } },
], 'aws', 'AWS-');
deep(m8.valid_cells, ['A1', 'B2', 'C3'], 'valid cells join up');

const m9 = feeds.mergeFeeds([
  { tag: 'AWS-E1', data: { ...liveFeed('AWS-E1').data, live_until: 5000 } },
  { tag: 'AWS-E2', data: { ...liveFeed('AWS-E2').data, live_until: 7000 } },
], 'aws', 'AWS-');
eq(m9._liveUntilMs, 7000, 'liveness runs to the furthest feed');

const a = feeds.mergeAwsFeeds([liveFeed('AWS-E1')]);
const o = feeds.mergeOraFeeds([liveFeed('ORA-E5')]);
eq(a.live_count, 1, 'the AWS merger merges');
eq(o.live_count, 1, 'the Oracle merger merges');
eq(a.vcpus, o.vcpus, 'both mergers shape their feeds the same way');

async function fetchTests() {
  const realFetch = globalThis.fetch;
  try {
    globalThis.__earlyFeeds = { at: Date.now(), map: new Map([['e', ans('early')]]) };
    globalThis.fetch = async () => { throw new Error('must not ask'); };
    eq(await feeds.fetchOpt('e'), 'early', 'an early answer wins over the net');
    globalThis.fetch = async url => ({ ok: true, json: async () => ({ url }) });
    deep(await feeds.fetchOpt('n'), { url: 'n' }, 'a miss asks the net once');
    globalThis.fetch = async () => ({ ok: false, status: 404 });
    eq(await feeds.fetchOpt('n'), null, 'a failed answer reads as no answer');
    globalThis.fetch = async () => { throw new Error('offline'); };
    eq(await feeds.fetchOpt('n'), null, 'an offline net reads as no answer');
    const bad = Promise.reject(new Error('cut'));
    bad.catch(() => {});
    globalThis.__earlyFeeds = { at: Date.now(), map: new Map([['c', bad]]) };
    eq(await feeds.fetchOpt('c'), null, 'a failed early answer reads as no answer');
  } finally {
    globalThis.fetch = realFetch;
  }
}

(async () => {
  await fetchTests();
  console.log(`all ${t} feeds unit checks passed`);
})().catch(err => { console.error(err); process.exit(1); });
