// Number and checkpoint formatters of docs/dashboard.html. The page loads this file
// before its main script block, and analysis/dashboard_page.js runs the same file the
// same way, so the two never drift. Definitions only: every function here is pure
// (classifyCheckpoint mutates the task it is given, nothing else), so load order
// against the other modules does not matter.
function fmtCheckpointPct(a) {
  const done = a.done, total = a.total;
  if (total > 0 && done != null) {
    if (done >= total) return `100%<span class="task-subtasks"> · ${done}/${total}</span>`;
    const pct = 100 * done / total;
    const shown = pct >= 99 ? pct.toFixed(1) : pct.toFixed(0);
    return `${shown}%<span class="task-subtasks"> · ${done}/${total}</span>`;
  }
  const pct = Math.min(99.9, a.pct || 0);
  return (pct >= 99 ? pct.toFixed(1) : pct.toFixed(0)) + '%';
}
function classifyCheckpoint(a, tagged) {
  if (a.state) return a;
  const m = String(a.label || '').match(/^([AB])(\d+) d(\d) L(\d+)$/);
  const case_ = a.case || (m && m[1]);
  const t = a.t != null ? a.t : (m && parseInt(m[2], 10));
  const delta = a.delta != null ? a.delta : (m && parseInt(m[3], 10));
  const L = a.L != null ? a.L : (m && parseInt(m[4], 10));
  if (case_ === 'B' && delta === 0) {
    const twinLabel = `A${t} d1 L${L}`;
    const twinPresent = tagged.some(x => x !== a && x.label === twinLabel &&
      (x.svcTag || x.svc) === (a.svcTag || a.svc));
    if (twinPresent) { a.state = 'waiting_twin'; a.waiting_on = twinLabel; return a; }
  }
  a.state = 'unknown';
  return a;
}
function fmtNodes(n) {
  if (n >= 1e12) return (n / 1e12).toFixed(2) + 'T';
  if (n >= 1e9)  return (n / 1e9).toFixed(2) + 'B';
  if (n >= 1e6)  return (n / 1e6).toFixed(1) + 'M';
  if (n >= 1e3)  return (n / 1e3).toFixed(0) + 'K';
  return String(Math.round(n || 0));
}
function fmtCount(n) {
  n = Math.round(n || 0);
  const a = Math.abs(n);
  if (a < 1000) return String(n);
  const units = [[1e12, 'T'], [1e9, 'B'], [1e6, 'M'], [1e3, 'K']];
  for (let i = 0; i < units.length; i++) {
    const [v, sfx] = units[i];
    if (a < v) continue;
    const dec = a < 10 * v ? 1 : 0;
    let shown = (n / v).toFixed(dec).replace(/\.0$/, '');
    if (Math.abs(Number(shown)) >= 1000 && i > 0)
      shown = (n / units[i - 1][0]).toFixed(1).replace(/\.0$/, '') + units[i - 1][1];
    else shown += sfx;
    return shown;
  }
}
function fmtShort(n) {
  n = Math.round(Number(n) || 0);
  const a = Math.abs(n), sign = n < 0 ? '-' : '';
  if (a < 1000) return String(n);
  for (const [v, sfx] of [[1e12, 'T'], [1e9, 'B'], [1e6, 'M'], [1e3, 'k']]) {
    if (a < v) continue;
    const dec = a >= 100 * v ? 0 : a >= 10 * v ? 1 : 2;
    const step = v / Math.pow(10, dec);
    const shown = (Math.floor(a / step) / Math.pow(10, dec)).toFixed(dec);
    return sign + (dec ? shown.replace(/\.?0+$/, '') : shown) + sfx;
  }
}
function exact(n) { return Math.round(Number(n) || 0).toLocaleString('en-US'); }
function fmtDur(s) {
  if (s < 60) return Math.round(s) + 's';
  if (s < 3600) return (s / 60).toFixed(1) + 'm';
  return (s / 3600).toFixed(2) + 'h';
}
// Node unit tests (format.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { fmtCheckpointPct, classifyCheckpoint, fmtNodes, fmtCount, fmtShort, exact, fmtDur };
}
