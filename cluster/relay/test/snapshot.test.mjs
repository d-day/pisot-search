import test from 'node:test';
import assert from 'node:assert/strict';
import worker, { Relay } from '../src/index.js';
import { build, parseNames, sameTag, FRESH_MS } from '../src/snapshot.js';

const BASE = 'https://bucket.invalid/';
const A = 'status_a.json', B = 'status_b.json', C = 'status_c.json';
function bucket(files) {
  const calls = [];
  const f = async (url, init) => {
    const name = url.slice(BASE.length), v = files[name];
    calls.push(name);
    if (v === undefined) return new Response('denied', { status: 403 });
    if (v instanceof Error) throw v;
    const tag = '"' + v.length + v.slice(0, 9).replace(/\W/g, '') + '"';
    if (init.headers['if-none-match'] === tag) { calls.push('304'); return new Response(null, { status: 304 }); }
    return new Response(v, { headers: { etag: tag } });
  };
  return { f, calls };
}

test('one reply holds every file; a missing one is null, a failed or broken one is left out', async () => {
  const b = bucket({ [A]: '{"x":1}', [C]: new Error('slow'), 'status_d.json': '{"cut":' });
  const r = JSON.parse((await build(new Map(), [A, B, C, 'status_d.json'], BASE, b.f)).body);
  assert.deepEqual(r.files, { [A]: { x: 1 }, [B]: null });
});

test('viewers share one read while it is fresh, then it is checked again without sending the file', async () => {
  const b = bucket({ [A]: '{"x":1}' }), cache = new Map(); let t = 1e6; const now = () => t;
  const [p, q] = await Promise.all([build(cache, [A], BASE, b.f, now), build(cache, [A], BASE, b.f, now)]);
  await build(cache, [A], BASE, b.f, now);
  assert.deepEqual([b.calls, p.body], [[A], q.body]);
  t += FRESH_MS;
  const again = await build(cache, [A], BASE, b.f, now);
  assert.deepEqual(b.calls, [A, A, '304']);
  assert.equal(again.etag, p.etag);
});

test('a changed file changes the tag, and a file that fails later is not served from the old copy', async () => {
  const files = { [A]: '{"x":1}' }, b = bucket(files), cache = new Map(); let t = 1e6; const now = () => t;
  const one = await build(cache, [A], BASE, b.f, now);
  files[A] = '{"x":12}'; t += FRESH_MS;
  const two = await build(cache, [A], BASE, b.f, now);
  assert.notEqual(one.etag, two.etag);
  files[A] = new Error('down'); t += FRESH_MS;
  assert.deepEqual(JSON.parse((await build(cache, [A], BASE, b.f, now)).body).files, {});
});

test('only status files can be asked for, and not too many', () => {
  assert.deepEqual(parseNames(`${B},${A},${A}`), [A, B]);
  for (const bad of ['', 'x.json', 'status_../x.json', 'status_a.json,', 'https://x/status_a.json']) assert.equal(parseNames(bad), null, bad);
  assert.equal(parseNames(Array.from({ length: 41 }, (_, i) => `status_${i}.json`).join()), null);
});

test('the route: off by default, allowed pages only, 304 for an unchanged reply', async () => {
  const b = bucket({ [A]: '{"x":1}' }), orig = globalThis.fetch;
  globalThis.fetch = b.f;
  try {
    const mk = vars => {
      const env = { ALLOWED_ORIGINS: 'https://ok.test', ...vars };
      const relay = new Relay({ getWebSockets: () => [], storage: { get: async () => null, put: async () => {} } }, env);
      env.RELAY = { idFromName: n => n, get: () => ({ fetch: r => relay.fetch(r) }) };
      return { relay, get: (q, h = {}) => worker.fetch(new Request('https://r.test/snapshot?f=' + q, { headers: { Origin: 'https://ok.test', ...h } }), env) };
    };
    assert.equal((await mk({}).get(A)).status, 404);
    const on = mk({ SNAPSHOT_BASE: BASE });
    assert.equal((await on.get(A, { Origin: 'https://evil.test' })).status, 403);
    assert.equal((await on.get('nope')).status, 400);
    assert.deepEqual(b.calls, []);
    const r = await on.get(A);
    assert.deepEqual([(await r.json()).files, r.headers.get('access-control-allow-origin'), r.headers.get('cache-control')], [{ [A]: { x: 1 } }, '*', 'no-cache']);
    const same = await on.get(A, { 'If-None-Match': 'W/' + r.headers.get('etag') });
    assert.deepEqual([same.status, same.headers.get('access-control-allow-origin')], [304, '*']);
    assert.equal(on.relay.counts.snapshots, 2);
  } finally { globalThis.fetch = orig; }
  assert.equal(sameTag(null, '"a"'), false);
});
