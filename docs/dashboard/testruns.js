// Test-run merging of docs/dashboard.html: testWord, setTestNotes, escHtml,
// testAnswers, noteOf, testRunOf and mergeTestRuns. The page loads this file before
// its main script block, and analysis/dashboard_page.js runs the same file the same
// way, so the two never drift. Definitions only: TEST_WORD_RE, TEST_KINDS,
// TEST_QUESTIONS and testNotes stay on the page, with the feed constants and the
// isLive/stageNum helpers, and resolve when the mergers run, after every script
// has loaded.
const testWord = s => TEST_WORD_RE.test(s || '') ? s : '';
function setTestNotes(doc) {
  if (doc) testNotes = { runs: doc.runs || {}, self_tests: doc.self_tests || {} };
}
const escHtml = s => s.replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
function testAnswers(about) {
  return about && TEST_QUESTIONS.every(([k]) => typeof about[k] === 'string' && about[k] && about[k].length <= 600) ? about : null;
}
const noteOf = (part, key) => Object.hasOwn(part, key) ? testAnswers(part[key]) : null;
function testRunOf(data) {
  const run = data && data.test_run;
  return heatFeedMode(data) === 'test' && run && TEST_RUN_ID_RE.test(run.id || '') ? run : null;
}
function mergeTestRuns(feeds) {
  const runs = new Map();
  for (const feed of feeds || []) {
    const run = testRunOf(feed.data);
    if (!run) continue;
    let m = runs.get(run.id);
    if (!m) { m = { id: run.id, feeds: [], rows: new Map(), shas: new Set(), valid: 0,
                   working: false, finishedMs: Infinity, startedMs: Infinity,
                   kind: '', by: '', searcher: '', verifier: '', timer: 0, code: new Set(),
                   work: '', shared: false, caps: '', stages: null, about: null, pieces: null }; runs.set(run.id, m); }
    if (run.shared === true) m.shared = true;
    if (run.pieces && (!m.pieces || run.pieces.ts > m.pieces.ts)) m.pieces = run.pieces;
    m.feeds.push(feed);
    const working = isLive(feed.data) && !run.ended;
    if (working) m.working = true;
    if (run.finished_ts) m.finishedMs = Math.min(m.finishedMs, run.finished_ts * 1000);
    m.valid = Math.max(m.valid, run.valid || 0);
    if (run.started_ts) m.startedMs = Math.min(m.startedMs, run.started_ts * 1000);
    if (working) {
      m.kind = m.kind || testWord(run.kind);
      m.by = m.by || testWord(run.by);
      m.searcher = m.searcher || testWord(run.searcher);
      m.verifier = m.verifier || testWord(run.verifier);
      m.timer = m.timer || Number(run.sub_timeout) || 0;
      m.caps = m.caps || testWord(run.caps_mode);
    }
    m.about = m.about || testAnswers(run.about);
    if (Object.hasOwn(RUN_MARKS, run.work)) m.work = run.work;
    if (run.stages && stageNum(run.stages.done) >= stageNum((m.stages || {}).done)) m.stages = run.stages;
    if (working && /^[0-9a-f]{7,40}$/.test(run.git_sha || '')) m.code.add(run.git_sha.slice(0, 7));
    if (run.cells_sha) m.shas.add(run.cells_sha);
    for (const r of (run.rows || [])) {
      let row = m.rows.get(r.t);
      if (!row) { row = { t: r.t, total: 0, reported: 0, offGrid: 0, cells: {} }; m.rows.set(r.t, row); }
      row.total = Math.max(row.total, r.total || 0);
      row.reported = Math.max(row.reported, r.done || 0);
      row.offGrid = Math.max(row.offGrid, r.off_grid_done || 0);
      for (const [q, s] of Object.entries(r.cells || {})) {
        const prev = row.cells[q] || '';
        row.cells[q] = [...s].map((c, i) =>
          c === 'f' || prev[i] === 'f' ? 'f' : c === 'd' || prev[i] === 'd' ? 'd'
            : c === 'p' || prev[i] === 'p' ? 'p' : 'x').join('');
      }
    }
  }
  for (const m of runs.values()) for (const row of m.rows.values()) {
    const union = Object.values(row.cells).reduce((n, s) => n + (s.match(/[df]/g) || []).length, 0);
    row.done = Math.min(row.total, Math.max(row.reported, union + row.offGrid));
  }
  for (const m of [...runs.values()]) {
    const complete = m.rows.size > 0 && [...m.rows.values()].every(r => r.done >= r.total);
    if (!complete) testFinishedAt.delete(m.id);
    else if (!testFinishedAt.has(m.id)) testFinishedAt.set(m.id, Date.now());
    const finished = Math.min(m.finishedMs, testFinishedAt.get(m.id) ?? Infinity);
    if (!m.working || Date.now() - finished > TEST_CLEAR_MS) runs.delete(m.id);
    m.doneMs = finished;
  }
  for (const id of [...testSlots.keys()]) if (!runs.has(id)) testSlots.delete(id);
  const order = (a, b) => (a.startedMs === b.startedMs ? 0 : a.startedMs - b.startedMs) ||
    (a.id < b.id ? -1 : 1);
  for (const m of [...runs.values()].sort(order)) {
    if (!testSlots.has(m.id)) {
      const used = new Set(testSlots.values());
      let slot = 0;
      while (used.has(slot)) slot++;
      testSlots.set(m.id, slot);
    }
    m.name = `TEST ${testSlots.get(m.id) + 1}`;
    m.color = m.feeds.every(f => f.tag === 'LOCAL') ? HEAT_CLUSTER.LOCAL.color
      : TEST_COLORS[testSlots.get(m.id) % TEST_COLORS.length];
  }
  return new Map([...runs].sort(([a], [b]) => testSlots.get(a) - testSlots.get(b)));
}
// Node unit tests (testruns.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { testWord, setTestNotes, escHtml, testAnswers, noteOf, testRunOf, mergeTestRuns };
}
