// Capacity and progress math of docs/dashboard.html. The page loads this file before its
// main script block, and analysis/dashboard_page.js runs the same file the same way, so
// the two never drift. Definitions only: ROOT_CAP_KEEP and COORD_CAP_KEEP stay in the
// main script, and resolve when rootKept and coordKept run, after every script has loaded.
const rootKept = (t, nodes, i) => nodes * ((ROOT_CAP_KEEP[t] || [1, 1])[i]);
const coordKept = (t, nodes, i) => nodes * ((COORD_CAP_KEEP[t] || [1, 1])[i]);
function searchDone(row) { return !!row && row.total > 0 && row.done >= row.total; }
function remainingFrac(done, total) {
  return done >= total ? 0 : Math.max(0.05, 1 - done / total);
}
// Node unit tests (capmath.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { rootKept, coordKept, searchDone, remainingFrac };
}
