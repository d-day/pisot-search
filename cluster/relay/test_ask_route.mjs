// Offline test of POST /ask through the Worker and the Durable Object (src/index.js). No network, no money:
// the Messages API is a stand-in `fetch`, storage is a Map. Run: node --test cluster/relay/test_ask_route.mjs
import test from 'node:test';
import assert from 'node:assert/strict';

// Workers has crypto.subtle.timingSafeEqual; Node does not.
if (!crypto.subtle.timingSafeEqual) {
  crypto.subtle.timingSafeEqual = (a, b) => { const x = new Uint8Array(a), y = new Uint8Array(b);
    return x.length === y.length && x.every((v, i) => v === y[i]); };
}
const { default: worker, Relay } = await import('./src/index.js');

const ORIGIN = 'https://d-day.github.io';
const BASE_ENV = { ALLOWED_ORIGINS: ORIGIN + ',http://localhost:8000', ASK_ENABLED: '1', ANTHROPIC_API_KEY: 'sk-live', ASK_TOKEN: 'pass',
  ASK_PRICE_IN: '10', ASK_PRICE_OUT: '50', ASK_WEEKLY_CAP_USD: '10' };

function world(envExtra = {}) {
  const store = new Map();
  const ctx = { storage: { get: async k => store.get(k), put: async (k, v) => { store.set(k, structuredClone(v)); } }, getWebSockets: () => [] };
  const env = { ...BASE_ENV, ...envExtra };
  const relay = new Relay(ctx, env);
  env.RELAY = { idFromName: () => 'x', get: () => ({ fetch: r => relay.fetch(r) }) };
  return { env, store, relay };
}

const sse = (inTok, outTok) => 'event: message_start\ndata: ' + JSON.stringify({ type: 'message_start', message: { usage: { input_tokens: inTok } } }) + '\n\n' +
  'event: content_block_delta\ndata: {"type":"content_block_delta","delta":{"text":"answer"}}\n\n' +
  'event: message_delta\ndata: ' + JSON.stringify({ type: 'message_delta', usage: { output_tokens: outTok } }) + '\n\n' +
  'event: message_stop\ndata: {"type":"message_stop"}\n\n';

let calls;
function api(handler) {
  calls = [];
  globalThis.fetch = async (url, init) => { calls.push({ url, init }); return handler(url, init); };
}
const ok = (text) => () => new Response(text, { status: 200, headers: { 'content-type': 'text/event-stream' } });

const ask = (env, over = {}) => worker.fetch(new Request('https://relay.test/ask', { method: 'POST',
  headers: { Authorization: 'Bearer pass', 'content-type': 'application/json', Origin: ORIGIN },
  body: JSON.stringify({ question: 'why is this open?', context: '{"survivors_undecided":1}', cell: { t: 14, L: 6 } }), ...over }), env);
const weekKey = (store) => [...store.keys()].find(k => k.startsWith('ask:'));

test('answers 503 and never calls out while it is off or half set up', async () => {
  api(ok(sse(1, 1)));
  for (const extra of [{ ASK_ENABLED: '0' }, { ANTHROPIC_API_KEY: '' }, { ASK_PRICE_OUT: '' }]) {
    const { env } = world(extra);
    const r = await ask(env);
    assert.equal(r.status, 503);
    assert.doesNotMatch(await r.text(), /sk-live/);
  }
  assert.equal(calls.length, 0);
});

test('refuses a wrong token, a foreign origin and a GET without calling out', async () => {
  api(ok(sse(1, 1)));
  const { env } = world();
  assert.equal((await ask(env, { headers: { Authorization: 'Bearer nope', Origin: ORIGIN } })).status, 401);
  assert.equal((await ask(env, { headers: { Authorization: 'Bearer pass', Origin: 'https://evil.example' } })).status, 403);
  assert.equal((await worker.fetch(new Request('https://relay.test/ask'), env)).status, 405);
  assert.equal(calls.length, 0);
});

test('the preflight names the one origin and allows the Authorization header', async () => {
  const { env } = world();
  const r = await worker.fetch(new Request('https://relay.test/ask', { method: 'OPTIONS', headers: { Origin: ORIGIN } }), env);
  assert.equal(r.status, 204);
  assert.equal(r.headers.get('access-control-allow-origin'), ORIGIN);
  assert.match(r.headers.get('access-control-allow-headers'), /authorization/);
  const bad = await worker.fetch(new Request('https://relay.test/ask', { method: 'OPTIONS', headers: { Origin: 'https://evil.example' } }), env);
  assert.equal(bad.status, 403);
});

test('a good question streams the answer, sends the key only upstream, and settles the real cost', async () => {
  api(ok(sse(1000, 100)));
  const { env, store } = world();
  const r = await ask(env);
  assert.equal(r.status, 200);
  assert.equal(r.headers.get('access-control-allow-origin'), ORIGIN);
  const text = await r.text();                                   // reading to the end settles the call
  assert.match(text, /"text":"answer"/);
  assert.doesNotMatch(text, /sk-live/);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].init.headers['x-api-key'], 'sk-live');
  const sent = JSON.parse(calls[0].init.body);
  assert.equal(sent.stream, true);
  assert.match(sent.messages[0].content, /Cell t=14, L=6/);
  const st = store.get(weekKey(store));
  assert.equal(st.reserved, 0);
  assert.equal(st.calls, 1);
  assert.ok(Math.abs(st.spent - (1000 * 10 + 100 * 50) / 1e6) < 1e-9, String(st.spent));
});

test('a second question inside the gap is refused', async () => {
  api(ok(sse(1, 1)));
  const { env } = world();
  await (await ask(env)).text();
  assert.equal((await ask(env)).status, 429);
});

test('the weekly cap stops the next call before it is made', async () => {
  api(ok(sse(1, 1)));
  const { env, store, relay } = world();
  await (await ask(env)).text();
  const key = weekKey(store);
  store.set(key, { spent: 9.49, reserved: 0, calls: 5 });
  relay.lastAskAt = 0;
  const r = await ask(env);
  assert.equal(r.status, 402);
  assert.equal((await r.json()).error, 'weekly ask budget used');
  assert.equal(calls.length, 1, 'no second upstream call');
});

test('an upstream error releases the reservation and never forwards its text', async () => {
  api(() => new Response('secret detail from upstream', { status: 529 }));
  const { env, store } = world();
  const r = await ask(env);
  assert.equal(r.status, 502);
  const body = await r.text();
  assert.match(body, /529/);
  assert.doesNotMatch(body, /secret detail/);
  const st = store.get(weekKey(store));
  assert.deepEqual([st.reserved, st.spent, st.calls], [0, 0, 0]);
});

test('a viewer who walks away mid-answer is charged the worst case, not nothing', async () => {
  const enc = new TextEncoder();
  api(() => new Response(new ReadableStream({ start(c) { c.enqueue(enc.encode(sse(1, 1).slice(0, 120))); } }), { status: 200 }));
  const { env, store } = world();
  const r = await ask(env);
  const reader = r.body.getReader();
  await reader.read();
  await reader.cancel();
  const st = store.get(weekKey(store));
  assert.equal(st.reserved, 0);
  assert.ok(st.spent > 0.001, 'worst case was charged: ' + st.spent);
  assert.equal(st.calls, 0);
});
