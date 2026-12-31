// Run with: npm test   (in cluster/relay)
import test from 'node:test';
import assert from 'node:assert/strict';
import { decide, fleetDdb, pickRung, settings, STALE_MS, SETTLE_MS, REMEMBER_MS, PACED_MIN_UTIL } from '../src/autoraise.js';

const NOW = 1_800_000_000_000;
const ON = { on: true, max: 500, util: 0.7 };
const node = (wanted, actual = 25, paced = 0, age = 1000) =>
  ({ ddb: { actual, wanted_s: wanted, paced_s: paced }, ms: NOW - age });
const fleet = (...nodes) => new Map(nodes.map((n, i) => [`n${i}`, n]));
const fresh = () => ({});

test('settings: off by default, max 200, util 0.7', () => {
  assert.deepEqual(settings({}), { on: false, max: 200, util: 0.7 });
  assert.equal(settings({ DDB_AUTO_RAISE: '1' }).on, true);
  assert.equal(settings({ DDB_AUTO_RAISE: 'yes' }).on, false);
  assert.equal(settings({ DDB_AUTO_MAX: '9999' }).max, 500);
  assert.equal(settings({ DDB_AUTO_MAX: 'x' }).max, 200);
});

test('off: never raises, whatever the demand', () => {
  const d = decide(fleet(node(900)), NOW, { ...ON, on: false }, fresh());
  assert.equal(d.action, 'none');
  assert.equal(d.reason, 'off');
});

test('the demand of all nodes is summed, not each node alone', () => {
  // five nodes of 6/s each: none is near 25 alone, together 30 is over 0.7 * 25
  const d = decide(fleet(...Array(5).fill(0).map(() => node(6))), NOW, ON, fresh());
  assert.equal(d.demand, 30);
  assert.equal(d.action, 'raise');
  assert.equal(d.target, 100);
});

test('below the threshold nothing happens', () => {
  const d = decide(fleet(node(10), node(7)), NOW, ON, fresh());   // 17 < 17.5
  assert.equal(d.action, 'none');
  assert.equal(d.reason, 'below');
});

test('the jump is sized in one step to the smallest rung that leaves room', () => {
  assert.equal(pickRung(120, 25, 0.7, 500), 200);    // 120/0.7 = 171
  assert.equal(pickRung(150, 25, 0.7, 500), 300);    // 214
  assert.equal(pickRung(70, 25, 0.7, 500), 100);     // exactly 100
  assert.equal(pickRung(71, 25, 0.7, 500), 200);
  assert.equal(pickRung(900, 25, 0.7, 500), 500);    // more than the top: the top
});

test('never above the maximum, and says so at it', () => {
  assert.equal(pickRung(900, 25, 0.7, 200), 200);
  const d = decide(fleet(node(900, 200)), NOW, { ...ON, max: 200 }, fresh());
  assert.equal(d.action, 'none');
  assert.equal(d.reason, 'at_max');
});

test('the cap is the highest one a node reports', () => {
  const d = decide(fleet(node(80, 25), node(10, 200)), NOW, ON, fresh());
  assert.equal(d.cap, 200);
  assert.equal(d.demand, 90);
  assert.equal(d.action, 'none');          // 90 < 0.7 * 200
});

test('nodes silent for over a minute do not count', () => {
  const f = fleetDdb(fleet(node(50), node(50, 25, 0, STALE_MS + 1)), NOW);
  assert.equal(f.demand, 50);
  assert.equal(f.nodes, 1);
});

test('waiting for the table raises one rung even when wanted_s looks low', () => {
  const d = decide(fleet(node(3, 25, 2.5)), NOW, ON, fresh());
  assert.equal(d.action, 'raise');
  assert.equal(d.reason, 'paced');
  assert.equal(d.target, 100);
});

test('after a raise it waits to settle', () => {
  const st = { lastTarget: 200, lastRaiseAt: NOW - 10_000 };
  const d = decide(fleet(node(900)), NOW, ON, st);
  assert.equal(d.reason, 'settling');
  assert.equal(d.action, 'none');
});

test('the raised cap is remembered until the nodes report it', () => {
  // nodes still say 25 (they re-read every 30 s); we raised to 200 a minute ago
  const st = { lastTarget: 200, lastRaiseAt: NOW - (SETTLE_MS + 5_000) };
  const d = decide(fleet(node(100, 25)), NOW, ON, st);
  assert.equal(d.cap, 200);
  assert.equal(d.action, 'none');          // 100 < 140, so no second call for the same rung
  const lateNode = { ddb: { actual: 25, wanted_s: 100, paced_s: 0 }, ms: NOW + REMEMBER_MS - 1000 };
  const later = decide(fleet(lateNode), NOW + REMEMBER_MS, ON, st);
  assert.equal(later.cap, 25);             // forgotten: nodes decide again
  assert.equal(later.action, 'raise');
});

test('growing demand after a settled raise raises again, higher', () => {
  const st = { lastTarget: 100, lastRaiseAt: NOW - (SETTLE_MS + 1_000) };
  const d = decide(fleet(node(150, 100)), NOW, ON, st);
  assert.equal(d.action, 'raise');
  assert.equal(d.target, 300);
});

test('a failed call backs off', () => {
  const d = decide(fleet(node(900)), NOW, ON, { backoffUntil: NOW + 5_000 });
  assert.equal(d.reason, 'backoff');
  assert.equal(decide(fleet(node(900)), NOW + 6_000, ON, { backoffUntil: NOW + 5_000 }).action, 'raise');
});

test('no nodes: nothing to decide from', () => {
  const d = decide(new Map(), NOW, ON, fresh());
  assert.equal(d.reason, 'no_nodes');
});

test('bad numbers in a pulse are ignored, not summed', () => {
  const f = fleetDdb(fleet({ ddb: { actual: 'x', wanted_s: -5, paced_s: NaN }, ms: NOW }, node(10)), NOW);
  assert.equal(f.demand, 10);
  assert.equal(f.cap, 25);
});

test('late-join-6: no new raise while a node still runs the old cap', () => {
  // raised to 200 forty-six seconds ago; two nodes run 200, one still 100 and reports waiting
  const st = { lastTarget: 200, lastRaiseAt: NOW - (SETTLE_MS + 1_000) };
  const d = decide(fleet(node(10, 200), node(10, 200), node(13.5, 100, 5)), NOW, ON, st);
  assert.equal(d.reason, 'adopting');
  assert.equal(d.action, 'none');
});

test('late-join-6: once every node runs the new cap, old waiting does not count', () => {
  const st = { lastTarget: 200, lastRaiseAt: NOW - (SETTLE_MS + 1_000) };
  // all four at 200; demand 33.5 is far below 0.7 * 200; the node's waiting is from the sample that straddled the raise
  const d = decide(fleet(node(10, 200, 0), node(10, 200, 0), node(13.5, 200, 0)), NOW, ON, st);
  assert.equal(d.action, 'none');
  assert.equal(d.reason, 'below');
});

test('waiting counts only from nodes at the current cap', () => {
  const f = fleetDdb(fleet(node(10, 200, 3), node(10, 100, 4)), NOW, 200);
  assert.equal(f.paced, 3);
  assert.equal(f.lowest, 100);
});

test('after the remembered cap expires, nodes still on the old cap are decided on again', () => {
  const st = { lastTarget: 200, lastRaiseAt: NOW - REMEMBER_MS - 1_000 };
  const d = decide(fleet(node(40, 100, 3)), NOW, ON, st);
  assert.equal(d.action, 'raise');
});

test('dynstress-1: above the free tier, waiting at low demand does not raise', () => {
  // 2026-12-31: cap 400, demand 50, 2 s of waiting across five nodes; the relay raised to 500
  const d = decide(fleet(...Array(5).fill(0).map(() => node(10, 400, 0.4))), NOW, ON, fresh());
  assert.equal(d.paced, 2);
  assert.equal(d.action, 'none');
  assert.equal(d.reason, 'below');
});

test('above the free tier, waiting raises once demand reaches the minimum share', () => {
  const need = PACED_MIN_UTIL * 200;                     // 80 of 200
  assert.equal(decide(fleet(node(need - 1, 200, 3)), NOW, ON, fresh()).action, 'none');
  const d = decide(fleet(node(need, 200, 3)), NOW, ON, fresh());
  assert.equal(d.action, 'raise');
  assert.equal(d.reason, 'paced');
  assert.equal(d.target, 300);
});

test('demand alone still raises above the free tier, with no waiting', () => {
  const d = decide(fleet(node(300, 400, 0)), NOW, ON, fresh());   // 300 >= 0.7 * 400
  assert.equal(d.action, 'raise');
  assert.equal(d.reason, 'demand');
  assert.equal(d.target, 500);
});
