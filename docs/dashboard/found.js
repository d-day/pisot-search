// Found-Pisot banner of docs/dashboard.html. The page loads this file before its
// main script block, and analysis/dashboard_page.js runs the same file the same way, so
// the two never drift. Definitions only: the pure checks take no inputs beyond their
// arguments, and testFound's mergeTestRuns resolves when it runs, after every script
// has loaded.
const EXPECTED_WITNESS = { case: 'A', t: 17, delta: 1, L: 1, degree: 38,
                           beta: 3.001386942833 };
function isExpectedWitness(cell) {
  if (!cell) return false;
  if (cell.case !== EXPECTED_WITNESS.case || cell.t !== EXPECTED_WITNESS.t ||
      cell.delta !== EXPECTED_WITNESS.delta || cell.L !== EXPECTED_WITNESS.L) {
    return false;
  }
  if (cell.degree != null && cell.degree !== EXPECTED_WITNESS.degree) return false;
  if (cell.beta != null &&
      Math.abs(cell.beta - EXPECTED_WITNESS.beta) > 1e-6) return false;
  return true;
}
function foundState(svcs, totValid) {
  if (!totValid) return 'none';
  const cells = (svcs || []).flatMap(d => d.valid_cells || []);
  const uniq = [...new Map(cells.map(c =>
    [`${c.case}${c.t}d${c.delta}L${c.L}`, c])).values()];
  if (totValid === 1 && uniq.length === 1 && isExpectedWitness(uniq[0])) {
    return 'expected';
  }
  return 'unexpected';
}
function testFound(svcs) {
  const feeds = (svcs || []).flatMap(d => d._feeds || [{ data: d }]);
  return [...mergeTestRuns(feeds).values()].find(run => run.valid > 0) || null;
}
function renderFoundBanner(svcs, totValid) {
  const el = $('foundBanner');
  const state = foundState(svcs, totValid);
  const testHit = state === 'none' ? testFound(svcs) : null;
  if (testHit) {
    el.className = 'found-banner alarm';
    patchHtml(el, `⚠️ <b>Test run ${testHit.id} reported a valid Pisot</b>` +
      '<small>Not counted in the proof. Verify by hand.</small>');
    return;
  }
  if (state === 'none') { el.className = 'found-banner hidden'; patchHtml(el, ''); return; }
  if (state === 'expected') {
    el.className = 'found-banner';
    patchHtml(el, '✓ <b>Expected witness found — degree 38, trace −2</b>' +
      '<small>A17 δ1 · L=1 · β ≈ 3.001386942833 · uniqueness still open</small>');
  } else {
    el.className = 'found-banner alarm';
    patchHtml(el, '⚠️ <b>Unexpected valid Pisot — not the degree-38 witness</b>' +
      '<small>Degree &lt; 38 refutes minimality; a second degree-38 refutes ' +
      'uniqueness. Verify by hand before celebrating.</small>');
  }
}
// Node unit tests (found.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { isExpectedWitness, foundState };
}
