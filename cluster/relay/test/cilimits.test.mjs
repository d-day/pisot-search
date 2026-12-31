// Run with: npm test   (in cluster/relay)
import test from 'node:test';
import assert from 'node:assert/strict';
import { step, view, REQUEST_GAP_MS, MAX_TRIES } from '../src/cilimits.js';
import { handleCiLimits, Relay } from '../src/index.js';

// Cloudflare's runtime has crypto.subtle.timingSafeEqual (used by tokenOk); Node does not.
if (typeof crypto.subtle.timingSafeEqual !== 'function') {
  crypto.subtle.timingSafeEqual = (a, b) => {
    const x = new Uint8Array(a), y = new Uint8Array(b);
    return x.length === y.length && x.every((v, i) => v === y[i]);
  };
}

const T0 = 1_800_000_000_000;
const ID = '0123456789abcdef';
const TOKEN = 'a'.repeat(32);
const mk = () => ID;

// Drive the mailbox the way the relay does: keep the record between calls.
function desk() {
  let rec = null;
  return {
    call(op, input, now = T0) {
      const r = step(rec, op, input, now, mk);
      rec = r.rec;
      return r;
    },
    get rec() { return rec; },
  };
}

test('request: whole seconds 60..1800 only', () => {
  const d = desk();
  for (const bad of [{ pr: 59, full: 300 }, { pr: 200, full: 1801 }, { pr: 200.5, full: 300 },
                     { pr: '200', full: 300 }, { pr: 200 }, {}]) {
    assert.equal(d.call('request', bad).status, 400, JSON.stringify(bad));
  }
  assert.equal(d.rec, null);
  const ok = d.call('request', { pr: 200, full: 320 });
  assert.deepEqual([ok.status, ok.body], [200, { ok: true, id: ID, state: 'new' }]);
});

test('request: a second one within 20 s is refused while one is open, then replaces it', () => {
  const d = desk();
  d.call('request', { pr: 200, full: 320 });
  assert.equal(d.call('request', { pr: 100, full: 300 }, T0 + 1000).status, 429);
  assert.equal(d.rec.pr, 200);
  assert.equal(d.call('request', { pr: 100, full: 300 }, T0 + REQUEST_GAP_MS + 1).status, 200);
  assert.equal(d.rec.pr, 100);
});

test('full path: request, notified, confirm, poll, result applied', () => {
  const d = desk();
  d.call('request', { pr: 200, full: 320 });
  assert.equal(d.call('poll', {}).body.state, 'new');
  assert.equal(d.call('notified', { id: ID, exp: T0 + 600_000 }).status, 200);
  assert.deepEqual(d.call('status', { id: ID }, T0 + 1).body,
    { id: ID, state: 'notified', pr: 200, full: 320, exp: T0 + 600_000 });
  assert.deepEqual(d.call('poll', {}).body, {});                       // nothing for the orchestrator yet
  assert.equal(d.call('confirm', { id: ID, token: TOKEN }, T0 + 2).status, 200);
  const polled = d.call('poll', {}).body;
  assert.deepEqual([polled.state, polled.token, polled.pr, polled.full], ['confirming', TOKEN, 200, 320]);
  assert.equal(d.call('result', { id: ID, ok: true }, T0 + 3).status, 200);
  assert.equal(d.rec.state, 'applied');
  assert.equal('token' in d.rec, false);                               // the token is gone once answered
  assert.deepEqual(d.call('poll', {}).body, {});
});

test('status never shows the token', () => {
  const d = desk();
  d.call('request', { pr: 200, full: 320 });
  d.call('notified', { id: ID, exp: T0 + 600_000 });
  d.call('confirm', { id: ID, token: TOKEN });
  assert.equal(JSON.stringify(d.call('status', { id: ID }).body).includes(TOKEN), false);
});

test('confirm needs the notified state, the right id, a sane token and time left', () => {
  const d = desk();
  d.call('request', { pr: 200, full: 320 });
  assert.equal(d.call('confirm', { id: ID, token: TOKEN }).status, 409);          // not notified yet
  d.call('notified', { id: ID, exp: T0 + 1000 });
  assert.equal(d.call('confirm', { id: 'ffffffffffffffff', token: TOKEN }).status, 404);
  assert.equal(d.call('confirm', { id: ID, token: 'short' }).status, 400);
  assert.equal(d.call('confirm', { id: ID, token: TOKEN }, T0 + 1001).status, 410); // expired
  assert.equal(view(d.rec, T0 + 1001).state, 'expired');
});

test('a wrong token goes back to notified until the tries run out, then refused', () => {
  const d = desk();
  d.call('request', { pr: 200, full: 320 });
  d.call('notified', { id: ID, exp: T0 + 600_000 });
  for (let i = 1; i <= MAX_TRIES; i++) {
    assert.equal(d.call('confirm', { id: ID, token: TOKEN }).status, 200);
    d.call('result', { id: ID, ok: false, retry: true });
    assert.equal(d.rec.state, i < MAX_TRIES ? 'notified' : 'refused');
  }
  assert.equal(d.call('confirm', { id: ID, token: TOKEN }).status, 409);
});

test('orchestrator-only steps are refused out of order', () => {
  const d = desk();
  assert.equal(d.call('notified', { id: ID, exp: T0 + 1 }).status, 409);
  assert.equal(d.call('result', { id: ID, ok: true }).status, 409);
  d.call('request', { pr: 200, full: 320 });
  assert.equal(d.call('result', { id: ID, ok: true }).status, 409);                  // not confirming
  assert.equal(d.call('notified', { id: ID, exp: 'soon' }).status, 409);
});

// --- the HTTP front door ---------------------------------------------------------------------

const ORIGIN = 'https://d-day.github.io';
function env(extra = {}) {
  const d = desk();
  return {
    CI_LIMITS_TOKEN: 'sekrit', ALLOWED_ORIGINS: ORIGIN,
    RELAY: {
      idFromName: n => n,
      get: () => ({
        fetch: async (url, init) => {
          const op = new URL(url).pathname.split('/').pop();
          const r = d.call(op, JSON.parse(init.body));
          return new Response(JSON.stringify(r.body), { status: r.status });
        },
      }),
    },
    ...extra,
  };
}
const req = (op, { method = 'POST', origin = ORIGIN, auth, body } = {}) => new Request('https://relay.test/ci-limits/' + op, {
  method,
  headers: { ...(origin ? { Origin: origin } : {}), ...(auth ? { Authorization: auth } : {}), 'content-type': 'application/json' },
  body: method === 'POST' ? JSON.stringify(body || {}) : undefined,
});
const call = (e, op, o) => handleCiLimits(req(op, o), e, op);

test('off until CI_LIMITS_TOKEN is set', async () => {
  const r = await call(env({ CI_LIMITS_TOKEN: undefined }), 'request', { body: { pr: 200, full: 320 } });
  assert.equal(r.status, 503);
});

test('page routes need an allowed Origin; orchestrator routes need the bearer token', async () => {
  const e = env();
  assert.equal((await call(e, 'request', { origin: null, body: { pr: 200, full: 320 } })).status, 403);
  assert.equal((await call(e, 'request', { origin: 'https://evil.test', body: { pr: 200, full: 320 } })).status, 403);
  assert.equal((await call(e, 'request', { body: { pr: 200, full: 320 } })).status, 200);
  assert.equal((await call(e, 'poll', { method: 'GET', origin: null })).status, 401);
  assert.equal((await call(e, 'poll', { method: 'GET', origin: ORIGIN })).status, 401);   // an Origin is not a token
  assert.equal((await call(e, 'poll', { method: 'GET', origin: null, auth: 'Bearer wrong' })).status, 401);
  const ok = await call(e, 'poll', { method: 'GET', origin: null, auth: 'Bearer sekrit' });
  assert.equal(ok.status, 200);
  assert.equal((await ok.json()).state, 'new');
});

test('the page cannot call the orchestrator routes, nor the orchestrator the page routes', async () => {
  const e = env();
  assert.equal((await call(e, 'result', { body: { id: ID, ok: true } })).status, 401);
  assert.equal((await call(e, 'request', { origin: null, auth: 'Bearer sekrit', body: { pr: 200, full: 320 } })).status, 403);
  assert.equal((await call(e, 'nope', { auth: 'Bearer sekrit' })).status, 404);
  assert.equal((await call(e, 'poll', { method: 'POST', origin: null, auth: 'Bearer sekrit' })).status, 405);
});

// --- the second mailbox: lowering a DynamoDB piece table ----------------------------------------

const LOWER = { table: 'pisot-pieces', target: 100, current: 500 };
const low = (rec, op, input, now = T0) => step(rec, op, input, now, mk, 'lower');

test('lower: only 25 or 100, below current, a real table name', () => {
  for (const bad of [{ target: 200 }, { target: '100' }, { current: 100 }, { current: 900 }, { table: '../x' }, { table: undefined }]) {
    assert.equal(low(null, 'request', { ...LOWER, ...bad }).status, 400, JSON.stringify(bad));
  }
  assert.equal(low(null, 'request', LOWER).status, 200);
});

test('lower: the page sees why it was refused, and a new try clears it', () => {
  let r = low(null, 'request', LOWER);
  r = low(r.rec, 'notified', { id: ID, exp: T0 + 600_000 });
  r = low(r.rec, 'confirm', { id: ID, token: TOKEN });
  assert.deepEqual(low(r.rec, 'poll', {}).body, { id: ID, state: 'confirming', ...LOWER, token: TOKEN });
  r = low(r.rec, 'result', { id: ID, ok: false, retry: true, error: 'no more lowerings' });
  assert.deepEqual(low(r.rec, 'status', { id: ID }).body, { id: ID, state: 'notified', ...LOWER, error: 'no more lowerings', exp: T0 + 600_000 });
  r = low(r.rec, 'confirm', { id: ID, token: TOKEN });
  assert.equal('error' in r.rec, false);
  r = low(r.rec, 'result', { id: ID, ok: true });
  assert.equal(r.rec.state, 'applied');
});

test('the two mailboxes keep separate records', async () => {
  const store = new Map();
  const relay = new Relay({ storage: { get: async k => store.get(k), put: async (k, v) => { store.set(k, v); } } }, {});
  const post = (path, body) => relay.fetch(new Request('https://r.test' + path, { method: 'POST', body: JSON.stringify(body) }));
  assert.equal((await post('/internal/ci-limits/request', { pr: 200, full: 320 })).status, 200);
  assert.equal((await post('/internal/ddb-lower/request', LOWER)).status, 200);
  assert.deepEqual([...store.keys()].sort(), ['ci:desk', 'ddb:desk']);
  assert.equal(store.get('ci:desk').pr, 200);
  assert.equal(store.get('ddb:desk').target, 100);
});
