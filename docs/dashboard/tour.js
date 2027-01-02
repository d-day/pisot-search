// Tutorial button of docs/dashboard.html: TOUR_REV, TOUR_KEY, tourDue, tourMark and
// tourButton. The page loads this file before its main script block, and
// analysis/dashboard_page.js runs the same file the same way, so the two never drift.
// Definitions only: tourRows stays in the main block (pollRecords sets it when the
// certified rows arrive), and $, location and localStorage resolve when the button runs.
// <tour-due>
const TOUR_REV = 1;
const TOUR_KEY = 'pisotTourSeenV1';
function tourDue(raw, rev, rows) {
  let s = null; try { s = JSON.parse(raw); } catch (e) { s = null; }
  if (!s || typeof s !== 'object' || !(s.rev >= 0)) return { due: true, first: true, newRows: 0, revised: false };
  const newRows = rows !== null && Number.isFinite(s.rows) ? Math.max(0, rows - s.rows) : 0;
  const revised = s.rev < rev;
  return { due: revised || newRows > 0, first: false, newRows, revised };
}
// </tour-due>
function tourMark() {
  try {
    let old = null; try { old = JSON.parse(localStorage.getItem(TOUR_KEY)); } catch (e) {}
    const rows = tourRows !== null ? tourRows : (old && Number.isFinite(old.rows) ? old.rows : null);
    localStorage.setItem(TOUR_KEY, JSON.stringify({ rev: TOUR_REV, rows }));
  } catch (e) { /* storage blocked: the button just keeps pulsing */ }
}
function tourButton() {
  const q = new URLSearchParams(location.search);
  let raw = null, ok = true;
  try { raw = localStorage.getItem(TOUR_KEY); } catch (e) { ok = false; }
  if (ok && raw && tourRows !== null) {
    try { const s = JSON.parse(raw); if (s && s.rev >= 0 && !Number.isFinite(s.rows)) localStorage.setItem(TOUR_KEY, JSON.stringify({ rev: s.rev, rows: tourRows })); } catch (e) {}
  }
  const due = ok ? tourDue(raw, TOUR_REV, tourRows).due : true;
  const calm = q.has('notour') || (!q.has('tour') && !due);
  const b = $('tourBtn');
  b.classList.toggle('calm', calm);
  b.title = calm ? 'Replay the short visual tutorial' : 'A short visual tutorial: what the search is, why it is so expensive, and what has cut it down';
}
// Node unit tests (tour.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { tourDue, tourMark, tourButton };
}
