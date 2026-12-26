// Offline test of the relay's "Ask Fable" rules (src/ask.js). Run: node --test cluster/relay/test_ask.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { MAX_QUESTION, UsageTap, askConfig, buildRequest, costUsd, parseAsk, planBudget, pricesFrom, weekStartMs,
         worstCaseUsd } from './src/ask.js';

const ENV = { ASK_ENABLED: '1', ANTHROPIC_API_KEY: 'k', ASK_TOKEN: 't', ASK_PRICE_IN: '10', ASK_PRICE_OUT: '50' };

test('off unless switched on, and says what is missing without a value', () => {
  assert.deepEqual(askConfig({ ...ENV, ASK_ENABLED: '0' }), { ok: false, why: 'ask is off' });
  assert.deepEqual(askConfig({}), { ok: false, why: 'ask is off' });
  const c = askConfig({ ASK_ENABLED: '1', ANTHROPIC_API_KEY: 'sk-secret' });
  assert.equal(c.ok, false);
  assert.match(c.why, /ASK_TOKEN/);
  assert.match(c.why, /ASK_PRICE_IN and ASK_PRICE_OUT/);
  assert.doesNotMatch(c.why, /sk-secret/);
});

test('with everything set it uses the defaults', () => {
  const c = askConfig(ENV);
  assert.equal(c.ok, true);
  assert.equal(c.cap, 10);
  assert.equal(c.hardStop, 9.5);
  assert.equal(c.maxTokens, 700);
  assert.equal(c.model, 'claude-fable-5-2');
});

test('no price means no prices', () => {
  assert.equal(pricesFrom({ ASK_PRICE_IN: '10' }), null);
  assert.equal(pricesFrom({ ASK_PRICE_IN: '10', ASK_PRICE_OUT: 'x' }), null);
  assert.deepEqual(pricesFrom({ ASK_PRICE_IN: '10', ASK_PRICE_OUT: '50' }), { in: 10, out: 50, cache_read: 1, cache_write: 12.5 });
});

test('the week starts on Monday 00:00 UTC', () => {
  assert.equal(new Date(weekStartMs(Date.UTC(2026, 11, 23, 12))).toISOString(), '2026-12-21T00:00:00.000Z');
  assert.equal(new Date(weekStartMs(Date.UTC(2026, 11, 27, 23, 59))).toISOString(), '2026-12-21T00:00:00.000Z');
  assert.equal(new Date(weekStartMs(Date.UTC(2026, 11, 28, 0, 0))).toISOString(), '2026-12-28T00:00:00.000Z');
});

test('requests are checked', () => {
  assert.match(parseAsk(null).error, /JSON object/);
  assert.match(parseAsk({ question: '  ' }).error, /empty/);
  assert.match(parseAsk({ question: 'x'.repeat(MAX_QUESTION + 1) }).error, /over/);
  assert.match(parseAsk({ question: 'q', context: 'x'.repeat(4001) }).error, /context/);
  assert.match(parseAsk({ question: 'q', cell: { t: 'a', L: 3 } }).error, /cell/);
  assert.match(parseAsk({ question: 'q', cell: { t: 99, L: 3 } }).error, /cell/);
  const ok = parseAsk({ question: ' why? ', context: { a: 1 }, cell: { t: 14, L: 6 } });
  assert.deepEqual(ok, { question: 'why?', context: '{"a":1}', cell: { t: 14, L: 6 } });
});

test('the upstream request streams, caches its system prompt and carries the facts', () => {
  const body = buildRequest(askConfig(ENV), parseAsk({ question: 'why?', context: 'FACTS', cell: { t: 14, L: 6 } }));
  assert.equal(body.stream, true);
  assert.deepEqual(body.system[0].cache_control, { type: 'ephemeral' });
  assert.match(body.messages[0].content, /Cell t=14, L=6\.\nCounted facts:\nFACTS\n\nQuestion: why\?/);
});

test('cost counts cache at its own rates; worst case is a bound', () => {
  const p = pricesFrom(ENV);
  assert.equal(costUsd({ input_tokens: 1e6, output_tokens: 1e6, cache_read_input_tokens: 1e6, cache_creation_input_tokens: 1e6 }, p), 10 + 50 + 1 + 12.5);
  const worst = worstCaseUsd(3000, 700, p);
  assert.ok(worst >= costUsd({ input_tokens: 1000, output_tokens: 700 }, p));
});

test('the budget refuses a call that could pass the hard stop, counting reserved money', () => {
  const cfg = askConfig(ENV);
  assert.equal(planBudget({ spent: 0, reserved: 0 }, cfg, 0.5).allow, true);
  assert.equal(planBudget({ spent: 9.0, reserved: 0 }, cfg, 0.6).allow, false);
  assert.equal(planBudget({ spent: 8.0, reserved: 1.2 }, cfg, 0.5).allow, false);   // an unsettled call still counts
  const no = planBudget({ spent: 9.4, reserved: 0 }, cfg, 0.5);
  assert.deepEqual(no, { allow: false, reason: 'weekly ask budget used', spent: 9.4, cap: 10 });
});

test('the usage tap reads a stream split at any byte and leaves the bytes alone', () => {
  const sse = 'event: message_start\ndata: {"type":"message_start","message":{"usage":{"input_tokens":120,"cache_read_input_tokens":40}}}\n\n' +
    'event: content_block_delta\ndata: {"type":"content_block_delta","delta":{"text":"hi"}}\n\n' +
    'event: message_delta\ndata: {"type":"message_delta","usage":{"output_tokens":33}}\n\n' +
    'event: message_stop\ndata: {"type":"message_stop"}\n\n';
  const bytes = new TextEncoder().encode(sse);
  const tap = new UsageTap();
  for (let i = 0; i < bytes.length; i += 7) tap.push(bytes.slice(i, i + 7));
  assert.deepEqual(tap.usage, { input_tokens: 120, cache_read_input_tokens: 40, output_tokens: 33 });
  const p = pricesFrom(ENV);
  assert.equal(tap.finalUsd(p), costUsd(tap.usage, p));
  const cut = new UsageTap();
  cut.push(bytes.slice(0, 150));
  assert.equal(cut.finalUsd(p), null, 'a stream that did not end cleanly is charged the worst case by the caller');
});
