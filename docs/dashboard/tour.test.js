// Unit tests for the tutorial-button helpers in docs/dashboard/tour.js.
// Run: node docs/dashboard/tour.test.js
// (analysis/test_dashboard_tour_unit.py runs this file in CI). tourDue is pure;
// tourMark and tourButton run against stubs of the page's shared tourRows, $,
// location and localStorage, as the page provides them.
const assert = require('assert');
const tour = require('./tour.js');

let t = 0;
function eq(actual, want, label) {
  t++;
  assert.strictEqual(actual, want, label);
}
function deep(actual, want, label) {
  t++;
  assert.deepStrictEqual(actual, want, label);
}

const st = (rev, rows) => JSON.stringify({ rev, rows });
let r;
r = tour.tourDue(null, 1, 6);               deep([r.due, r.first], [true, true], 'first visit ever');
r = tour.tourDue('not json', 1, 6);         deep([r.due, r.first], [true, true], 'garbage counts as first');
r = tour.tourDue('{"rev":"x"}', 1, 6);      deep([r.due, r.first], [true, true], 'missing rev counts as first');
r = tour.tourDue(st(1, 6), 1, 6);           deep([r.due], [false], 'same rev, same rows: stay quiet');
r = tour.tourDue(st(1, 6), 1, 7);           deep([r.due, r.first, r.newRows], [true, false, 1], 'one more certified row');
r = tour.tourDue(st(1, 6), 1, 9);           deep([r.due, r.newRows], [true, 3], 'three more rows');
r = tour.tourDue(st(1, 8), 1, 6);           deep([r.due, r.newRows], [false, 0], 'fewer rows never prompts');
r = tour.tourDue(st(1, 6), 2, 6);           deep([r.due, r.revised, r.newRows], [true, true, 0], 'tutorial revised');
r = tour.tourDue(st(1, 6), 1, null);        deep([r.due], [false], 'rows not loaded: no false alarm');
r = tour.tourDue(st(1, null), 1, 6);        deep([r.due], [false], 'no stored rows: no false alarm');
r = tour.tourDue(st(0, 6), 1, 6);           deep([r.due, r.revised], [true, true], 'older rev');

const KEY = 'pisotTourSeenV1';
const store = {};
const goodStorage = {
  getItem: k => (k in store ? store[k] : null),
  setItem: (k, v) => { store[k] = String(v); },
};
globalThis.localStorage = goodStorage;
function resetStore(v) {
  for (const k of Object.keys(store)) delete store[k];
  if (v !== undefined) store[KEY] = v;
}
let calm = null;
const btn = { title: '', classList: { toggle: (c, on) => { eq(c, 'calm', 'the button toggles its calm look'); calm = on; } } };
globalThis.$ = id => { eq(id, 'tourBtn', 'the button is looked up by id'); return btn; };
globalThis.location = { search: '' };
const LONG = 'A short visual tutorial: what the search is, why it is so expensive, and what has cut it down';

resetStore(); globalThis.tourRows = 6;
tour.tourMark();
eq(store[KEY], st(1, 6), 'a visit records the revision and the rows');

resetStore(st(1, 4)); globalThis.tourRows = null;
tour.tourMark();
eq(store[KEY], st(1, 4), 'unknown rows keep the stored row count');

resetStore(); globalThis.tourRows = null;
tour.tourMark();
eq(store[KEY], st(1, null), 'unknown rows with nothing stored records null');

globalThis.localStorage = { getItem: () => { throw new Error('blocked'); }, setItem: () => { throw new Error('blocked'); } };
tour.tourMark();
t++;
globalThis.localStorage = goodStorage;

resetStore(); globalThis.tourRows = 6; globalThis.location.search = '';
tour.tourButton();
eq(calm, false, 'a first visit pulses');
eq(btn.title, LONG, 'a first visit explains the tutorial');

resetStore(st(1, 6));
tour.tourButton();
eq(calm, true, 'a taken tour stays quiet');
eq(btn.title, 'Replay the short visual tutorial', 'a taken tour offers a replay');

resetStore(); globalThis.location.search = '?notour';
tour.tourButton();
eq(calm, true, '?notour quiets the button even when the tour is due');

resetStore(st(1, 6)); globalThis.tourRows = 6; globalThis.location.search = '?tour';
tour.tourButton();
eq(calm, false, '?tour pulses the button even when the tour is taken');

resetStore(JSON.stringify({ rev: 1 })); globalThis.tourRows = 6; globalThis.location.search = '';
tour.tourButton();
eq(store[KEY], st(1, 6), 'a stored visit without rows is backfilled');
eq(calm, true, 'a backfilled visit stays quiet');

globalThis.localStorage = { getItem: () => { throw new Error('blocked'); }, setItem: () => { throw new Error('blocked'); } };
tour.tourButton();
eq(calm, false, 'blocked storage keeps the button pulsing');
globalThis.localStorage = goodStorage;

console.log(`all ${t} tour unit checks passed`);
