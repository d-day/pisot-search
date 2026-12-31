// The Durable Object's use of autoraise.js, with a stubbed fetch: no network, no Worker runtime.
import test from 'node:test';
import assert from 'node:assert/strict';
import { Relay, postUpdater, handleDdbEscalate } from '../src/index.js';

// Cloudflare's runtime has crypto.subtle.timingSafeEqual (used by tokenOk); Node does not.
crypto.subtle.timingSafeEqual ??= (a, b) => Buffer.from(a).equals(Buffer.from(b));
const URL_ = 'https://updater.invalid/x';
const mk = (env = {}) => new Relay({ getWebSockets: () => [] }, { DDB_UPDATE_URL: URL_, DDB_UPDATE_TOKEN: 't', ...env });
const feed = (r, host, wanted, actual = 25, paced = 0, ms = Date.now()) =>
  r.ddbByHost.set(host, { ddb: { actual, wanted_s: wanted, paced_s: paced }, ms });
const tick = () => new Promise(res => setTimeout(res, 5));

function stubFetch(fn) {
  const calls = [];
  const orig = globalThis.fetch;
  globalThis.fetch = async (url, init) => { calls.push({ url, init, body: JSON.parse(init.body) }); return fn(); };
  return { calls, restore: () => { globalThis.fetch = orig; } };
}
const ok = () => ({ ok: true, status: 200, json: async () => ({ ok: true }) });
const bad = () => ({ ok: false, status: 502, json: async () => ({}) });

test('off by default: no call, nothing counted', async () => {
  const r = mk(); const f = stubFetch(ok);
  try { feed(r, 'a', 900); r.maybeRaise(Date.now()); await tick(); }
  finally { f.restore(); }
  assert.equal(f.calls.length, 0);
  assert.equal(r.auto.decisions, 0);
});

test('on: sums the nodes, makes one call with the sized rung and the bearer token', async () => {
  const r = mk({ DDB_AUTO_RAISE: '1' }); const f = stubFetch(ok);
  try { for (const h of 'abcde') feed(r, h, 6); r.maybeRaise(Date.now()); await tick(); }
  finally { f.restore(); }
  assert.equal(f.calls.length, 1);
  assert.equal(f.calls[0].url, URL_);
  assert.equal(f.calls[0].init.headers.authorization, 'Bearer t');
  assert.deepEqual(f.calls[0].body, { target: 100, current: 25, read_capacity_units: 100, write_capacity_units: 100 });
  assert.equal(r.auto.raises, 1);
  assert.equal(r.auto.last_raise.to, 100);
  assert.equal(r.auto.state.lastTarget, 100);
});

test('a second pulse right after does not call again (in flight, then settling)', async () => {
  const r = mk({ DDB_AUTO_RAISE: '1' }); const f = stubFetch(ok);
  try {
    feed(r, 'a', 90); r.maybeRaise(Date.now()); r.maybeRaise(Date.now());
    await tick(); r.maybeRaise(Date.now()); await tick();
  } finally { f.restore(); }
  assert.equal(f.calls.length, 1);
  assert.equal(r.auto.skipped.settling >= 1, true);
});

test('a failed call is counted, remembered, and backed off', async () => {
  const r = mk({ DDB_AUTO_RAISE: '1' }); const f = stubFetch(bad);
  try { feed(r, 'a', 90); r.maybeRaise(Date.now()); await tick(); r.maybeRaise(Date.now()); await tick(); }
  finally { f.restore(); }
  assert.equal(f.calls.length, 1);
  assert.equal(r.auto.errors, 1);
  assert.match(r.auto.last_error.error, /502/);
  assert.equal(r.auto.state.lastRaiseAt, 0);
});

test('no updater URL: counted, no call', async () => {
  const r = mk({ DDB_AUTO_RAISE: '1', DDB_UPDATE_URL: '' }); const f = stubFetch(ok);
  try { feed(r, 'a', 90); r.maybeRaise(Date.now()); await tick(); }
  finally { f.restore(); }
  assert.equal(f.calls.length, 0);
  assert.equal(r.auto.unconfigured, 1);
});

test('the maximum is respected', async () => {
  const r = mk({ DDB_AUTO_RAISE: '1', DDB_AUTO_MAX: '100' }); const f = stubFetch(ok);
  try { feed(r, 'a', 900); r.maybeRaise(Date.now()); await tick(); }
  finally { f.restore(); }
  assert.equal(f.calls[0].body.target, 100);
});

test('postUpdater falls back to the escalate token', async () => {
  const f = stubFetch(ok);
  try { await postUpdater({ DDB_UPDATE_URL: URL_, DDB_ESCALATE_TOKEN: 'e' }, 200, 100); }
  finally { f.restore(); }
  assert.equal(f.calls[0].init.headers.authorization, 'Bearer e');
});

test('maybeRaise registers promise with ctx.waitUntil and persists auto.state across hibernation', async () => {
  const store = new Map();
  const waited = [];
  const ctx = {
    getWebSockets: () => [],
    waitUntil: p => waited.push(p),
    storage: {
      get: async k => store.get(k),
      put: async (k, v) => store.set(k, v),
    },
  };
  const r1 = new Relay(ctx, { DDB_UPDATE_URL: URL_, DDB_UPDATE_TOKEN: 't', DDB_AUTO_RAISE: '1' });
  const f = stubFetch(ok);
  try {
    feed(r1, 'a', 90);
    r1.maybeRaise(Date.now());
    assert.ok(waited.length >= 1, 'postUpdater must be tracked by ctx.waitUntil');
    await Promise.all(waited);
  } finally { f.restore(); }
  assert.equal(store.get('auto:state').lastTarget, 200);

  // Fresh Relay instance simulates Durable Object wake after hibernation.
  const r2 = new Relay(ctx, { DDB_UPDATE_URL: URL_, DDB_UPDATE_TOKEN: 't', DDB_AUTO_RAISE: '1' });
  await r2._loadAutoState();
  assert.equal(r2.auto.state.lastTarget, 200);
  assert.ok(r2.auto.state.lastRaiseAt > 0);
});

// ---- the pool of piece tables: one decision and one state per table ----
const feedT = (r, host, table, wanted, actual = 25, paced = 0, ms = Date.now()) =>
  r.ddbByHost.set(host, { ddb: { actual, wanted_s: wanted, paced_s: paced, ...(table ? { table } : {}) }, ms });

test('a table named in the pulses is raised by name and the other is left alone', async () => {
  const r = mk({ DDB_AUTO_RAISE: '1' }); const f = stubFetch(ok);
  try {
    for (const h of 'abcde') feedT(r, h, 'pisot-pieces-2', 6);
    r.maybeRaise(Date.now()); await tick();
  } finally { f.restore(); }
  assert.equal(f.calls.length, 1);
  assert.equal(f.calls[0].body.table, 'pisot-pieces-2');
  assert.equal(r.auto.state.lastTarget, 0);                         // the default table's state is untouched
  assert.equal(r.stateFor('pisot-pieces-2').lastTarget, 100);
  assert.equal(r.auto.last_raise.table, 'pisot-pieces-2');
});

test('pulses without a table still raise the default table, with no table in the call', async () => {
  const r = mk({ DDB_AUTO_RAISE: '1' }); const f = stubFetch(ok);
  try { for (const h of 'abcde') feed(r, h, 6); r.maybeRaise(Date.now()); await tick(); }
  finally { f.restore(); }
  assert.equal('table' in f.calls[0].body, false);
  assert.equal(r.auto.state.lastTarget, 100);
});

test('two tables in demand are raised one after the other, each by its own figures', async () => {
  const r = mk({ DDB_AUTO_RAISE: '1' }); const f = stubFetch(ok);
  try {
    for (const h of 'abcde') feedT(r, h, 'pisot-pieces', 6);
    for (const h of 'vwxyz') feedT(r, h, 'pisot-pieces-2', 6);
    r.maybeRaise(Date.now()); await tick();
    r.maybeRaise(Date.now()); await tick();
  } finally { f.restore(); }
  assert.deepEqual(f.calls.map(c => c.body.table).sort(), ['pisot-pieces', 'pisot-pieces-2']);
});

test('a table name that is not a table name is not sent on', async () => {
  const r = mk({ DDB_AUTO_RAISE: '1' }); const f = stubFetch(ok);
  try { for (const h of 'abcde') feedT(r, h, '../x', 6); r.maybeRaise(Date.now()); await tick(); }
  finally { f.restore(); }
  assert.equal('table' in f.calls[0].body, false);                  // treated as the default table
});

test('postUpdater sends the table only when one is given', async () => {
  const f = stubFetch(ok);
  try {
    await postUpdater({ DDB_UPDATE_URL: URL_, DDB_UPDATE_TOKEN: 't' }, 100, 25);
    await postUpdater({ DDB_UPDATE_URL: URL_, DDB_UPDATE_TOKEN: 't' }, 100, 25, fetch, 'pisot-pieces-2');
  } finally { f.restore(); }
  assert.equal('table' in f.calls[0].body, false);
  assert.equal(f.calls[1].body.table, 'pisot-pieces-2');
});

const lowerReq = (body, auth) => new Request('https://r.test/ddb/lower', {
  method: 'POST', headers: { 'content-type': 'application/json', ...(auth ? { Authorization: auth } : { Origin: 'https://ok.test' }) }, body: JSON.stringify(body) });
const lowerEnv = extra => ({ DDB_UPDATE_URL: URL_, DDB_UPDATE_TOKEN: 't', ALLOWED_ORIGINS: 'https://ok.test', DDB_PUBLIC_ORIGIN_OK: '1',
  DDB_ESCALATE_TOKEN: 'raise', CI_LIMITS_TOKEN: 'orch', ...extra });

test('lowering is for the orchestrator only: a page or the raise token cannot do it', async () => {
  const f = stubFetch(ok); const body = { target: 100, current: 500 };
  try {
    assert.equal((await handleDdbEscalate(lowerReq(body), lowerEnv(), fetch, true)).status, 401);
    assert.equal((await handleDdbEscalate(lowerReq(body, 'Bearer raise'), lowerEnv(), fetch, true)).status, 401);
    assert.equal((await handleDdbEscalate(lowerReq(body, 'Bearer orch'), lowerEnv({ CI_LIMITS_TOKEN: undefined }), fetch, true)).status, 503);
  } finally { f.restore(); }
  assert.equal(f.calls.length, 0);
});

test('lowering: only to 100 or 25, below current, sent on as its own action', async () => {
  const f = stubFetch(ok); const env = lowerEnv();
  try {
    for (const b of [{ target: 200, current: 500 }, { target: 100, current: 100 }, { target: 25 }]) {
      assert.equal((await handleDdbEscalate(lowerReq(b, 'Bearer orch'), env, fetch, true)).status, 400);
    }
    assert.equal(f.calls.length, 0);
    assert.equal((await handleDdbEscalate(lowerReq({ target: 25, current: 500, table: 'pisot-pieces-2' }, 'Bearer orch'), env, fetch, true)).status, 200);
  } finally { f.restore(); }
  assert.equal(f.calls[0].body.action, 'lower');
  assert.equal(f.calls[0].body.table, 'pisot-pieces-2');
});

test('after a lowering the relay forgets the last raise of that table only', async () => {
  const r = mk(); r._autoLoaded = true;
  for (const t of ['', 'pisot-pieces-2']) Object.assign(r.stateFor(t), { lastTarget: 500, lastRaiseAt: Date.now() });
  await r.fetch(new Request('https://r.test/internal/ddb-raised', { method: 'POST', body: JSON.stringify({ target: 100, lowered: true, table: 'pisot-pieces-2' }) }));
  assert.equal(r.stateFor('pisot-pieces-2').lastTarget, 0);
  assert.equal(r.stateFor('').lastTarget, 500);
});

test('every open dashboard hears a new size, and it is kept for pages opened later', async () => {
  const sent = [], store = new Map();
  const dead = { send() { throw new Error('gone'); } };
  const r = new Relay({ getWebSockets: tag => (tag === 'viewer' ? [dead, { send: t => sent.push(JSON.parse(t)) }] : []),
    storage: { get: async k => store.get(k), put: async (k, v) => { store.set(k, v); } } }, { DDB_UPDATE_URL: URL_, DDB_UPDATE_TOKEN: 't', DDB_AUTO_RAISE: '1' });
  const post = b => r.fetch(new Request('https://r.test/internal/ddb-raised', { method: 'POST', body: JSON.stringify(b) }));
  await post({ target: 25, at: 5, lowered: true, table: 'pisot-pieces-2' });
  await post({ target: 200, at: 6 });
  assert.deepEqual(sent, [{ ddb_set: { table: 'pisot-pieces-2', actual: 25, at: 5 } }, { ddb_set: { table: 'pisot-pieces', actual: 200, at: 6 } }]);
  assert.equal(JSON.parse(store.get('ddb:size:pisot-pieces-2')).ddb_set.actual, 25);
  r.auto.state.lastRaiseAt = r.auto.state.lastTarget = 0;
  const f = stubFetch(ok);
  try { feed(r, 'a', 90); r.maybeRaise(Date.now()); await tick(); await tick(); } finally { f.restore(); }
  assert.equal(sent.at(-1).ddb_set.actual, 200);
  assert.equal(sent.length, 3);
});
