// Certificates, action counts and test boxes of docs/dashboard.html. The page loads this file before its
// main script block, and analysis/dashboard_page.js runs the same file the same way, so
// the two never drift. Definitions only: heatFeedMode, ACTION_DEFS, TEST_KINDS, escHtml and the
// checkpoint/format helpers resolve when the renderers run, after every script has loaded.
function mergeCertificateByT(feeds) {
  const byT = new Map();
  for (const feed of feeds || []) {
    if (heatFeedMode(feed.data) !== 'proof') continue;
    for (const row of (feed.data.certificate_by_t || [])) {
      let cert = byT.get(row.t);
      if (!cert) {
        cert = { t: row.t, total: 0, done: 0, records: new Map(),
                 duplicate_rows: 0, outside_rows: 0, outside_undecided: 0,
                 outside_valid: 0, conflicts: 0 };
        byT.set(row.t, cert);
      }
      cert.total = Math.max(cert.total, row.total || 0);
      cert.done = Math.max(cert.done, row.done || 0);
      cert.duplicate_rows = Math.max(cert.duplicate_rows, row.duplicate_rows || 0);
      cert.outside_rows = Math.max(cert.outside_rows, row.outside_rows || 0);
      cert.outside_undecided = Math.max(cert.outside_undecided, row.outside_undecided || 0);
      cert.outside_valid = Math.max(cert.outside_valid, row.outside_valid || 0);
      for (const [label, rec] of Object.entries(row.records || {})) {
        const prev = cert.records.get(label);
        if (!prev) cert.records.set(label, rec);
        else if (prev.fingerprint !== rec.fingerprint ||
                 prev.undecided !== rec.undecided || prev.valid !== rec.valid) {
          cert.conflicts += 1;
        } else if ((rec.rows || 1) > (prev.rows || 1)) {
          cert.records.set(label, rec);
        }
      }
    }
  }
  for (const cert of byT.values()) {
    cert.record_count = cert.records.size;
    cert.undecided = [...cert.records.values()]
      .reduce((sum, r) => sum + (r.undecided || 0), 0);
    cert.valid = [...cert.records.values()]
      .reduce((sum, r) => sum + (r.valid || 0), 0);
    cert.duplicate_records = [...cert.records.values()]
      .filter(r => (r.rows || 1) > 1).length;
  }
  return byT;
}
function certificateState(cert, certRow, undRow) {
  if (certRow) return 'certified';
  if (cert && cert.total && cert.done >= cert.total && cert.undecided > 0) {
    return 'undecided';
  }
  if (undRow && undRow.cells_with_records === undRow.cells) return 'undecided';
  return cert && cert.total ? 'open' : 'unknown';
}
function certifiedRowsMap(doc) {
  const m = new Map();
  for (const r of ((doc && doc.certified) || [])) {
    if (Number.isInteger(r.t) && r.cells > 0 && r.cells_with_records === r.cells &&
        r.undecided === 0 && r.found === 0 && r.cells_sha256) m.set(r.t, r);
  }
  return m;
}
function undecidedRowsMap(doc) {
  const m = new Map();
  for (const r of ((doc && doc.not_certified) || [])) {
    if (Number.isInteger(r.t) && r.cells > 0 && r.undecided > 0 &&
        r.found === 0 && !(r.conflicting_cells || []).length) {
      m.set(r.t, { ...r, _cellMap: new Map((r.undecided_cells || []).map(c => [`${c.case}${c.delta}|${c.L}`, c])) });
    }
  }
  return m;
}
function certTitle(r) {
  return `t=${r.t}: ${r.cells}/${r.cells} cells · ${r.survivors} survivors EMPTY · ${r.cells_sha256.slice(0, 12)}`;
}
function mergeActionCounts(feeds) {
  const counts = Object.fromEntries(ACTION_DEFS.map(([name]) => [name, 0]));
  for (const feed of feeds || []) {
    const feedCounts = (feed.data.action_feed || {}).counts || {};
    for (const name of Object.keys(counts)) counts[name] += feedCounts[name] || 0;
  }
  return counts;
}
const RUN_ACTIONS = {
  survivors: ['claim', 'recertify', 'complete'],
  certs: ['claim', 'complete'],
  recheck: ['claim', 'complete'],
};
function runActionNames(run) {
  if (Object.hasOwn(RUN_ACTIONS, run.work)) return RUN_ACTIONS[run.work];
  return ACTION_DEFS.map(([name]) => name).filter(name => run.shared || name !== 'steal');
}
function eventKeyHtml(feeds, note, noteTip, names = null, mode = 'proof') {
  const counts = mergeActionCounts(feeds);
  return ACTION_DEFS.filter(([name]) => !names || names.includes(name) || counts[name] > 0).map(([name, emoji, label]) =>
    `<span class="ev" data-action="${name}" data-tick="${mode}|${name}" title="${ACTION_TIPS[name]} · count ${note}"><span class="emo">${emoji}</span>${label} <b>${counts[name]}</b></span>`
  ).join('') + `<span class="ev" title="${noteTip}">· ${note}</span>`;
}
const testKindName = run => Object.hasOwn(TEST_KINDS, run.kind) ? TEST_KINDS[run.kind] : run.kind || 'Test';
function testLinesText(run) {
  const parts = [];
  for (const t of [...run.rows.keys()].sort((a, b) => a - b)) {
    const last = parts[parts.length - 1];
    if (last && last[1] === t - 1) last[1] = t; else parts.push([t, t]);
  }
  return parts.length ? `t=${parts.map(([a, b]) => a === b ? a : `${a}-${b}`).join(', ')}` : '';
}
function testAboutHtml(run) {
  const about = noteOf(testNotes.runs, run.id) || run.about || noteOf(testNotes.self_tests, run.kind);
  const total = [...run.rows.values()].reduce((n, r) => n + r.total, 0);
  const commit = label => label.replace('.', ' · ');
  const facts = [
    `Runs on ${run.feeds.map(f => f.tag).join(', ')}`,
    total && `${total.toLocaleString('en-US')} cells on ${testLinesText(run)}`,
    run.searcher && `searcher from ${commit(run.searcher)}`,
    run.verifier && `verifier from ${commit(run.verifier)}`,
    run.work === 'recheck' && 'saved certificates re-checked with the Python checker; computed, unreviewed',
    "does not change the proof's results",
  ].filter(Boolean);
  return `<div style="--rc:${run.color}"><b>${run.name} · ${testKindName(run)}</b>` +
    (about ? TEST_QUESTIONS.map(([k, title]) => `<h4>${title}</h4><p>${escHtml(about[k])}</p>`).join('')
      : '<p>Nobody wrote down what this run is for.</p>') +
    `<p class="facts">${facts.join(' · ')}</p></div>`;
}
function testBoxHtml(run, headHtml, linesHtml) {
  const tasks = checkpointTasks.filter(a => a.test_run === run.id);
  const rows = [...run.rows.values()];
  const sum = k => rows.reduce((n, r) => n + r[k], 0);
  const over = Number.isFinite(run.doneMs);
  const took = Number.isFinite(run.startedMs)
    ? fmtDur(Math.max(0, ((over ? run.doneMs : Date.now()) - run.startedMs) / 1000)) : '';
  const info = [
    [run.by && `started by ${run.by}`],
    [run.searcher && `searcher from ${run.searcher.replace('.', ' · ')}`],
    [run.verifier && `verifier from ${run.verifier.replace('.', ' · ')}`],
    [run.timer && `${run.timer} s split timer`],
    [took && (over ? `finished in ${took}` : `running ${took}`)],
    [run.pieces && !over && `pieces ${stageNum(run.pieces.done)}/${stageNum(run.pieces.total)} done in ${stageNum(run.pieces.cells)} open cell${stageNum(run.pieces.cells) === 1 ? '' : 's'}` +
      ` · ${stageNum(run.pieces.leased)} leased · ${stageNum(run.pieces.open)} open · ${stageNum(run.pieces.idle_cores)}/${stageNum(run.pieces.cores)} cores idle on ${stageNum(run.pieces.nodes)} node${stageNum(run.pieces.nodes) === 1 ? '' : 's'}`],
    [run.code.size && `code ${[...run.code].join(', ')}`],
    [run.work === 'recheck' && 'exact recheck, Python checker'],
    [isSampledRun(run) && 'sampled, not searched: tree size, not coverage'],
    [run.work === 'recheck' && /^[0-9a-f]{64}$/.test((run.stages || {}).checker_sha256 || '')
      && `checker ${run.stages.checker_sha256.slice(0, 8)}`],
  ].filter(([text]) => text);
  const settled = run.stages && run.work === 'recheck'
    ? ` · ${stageNum(run.stages.groups_done).toLocaleString('en-US')}/` +
      `${stageNum(run.stages.groups_total).toLocaleString('en-US')} groups`
    : run.stages && run.work === 'certs'
    ? ` · ${stageNum(run.stages.done).toLocaleString('en-US')}/` +
      `${stageNum(run.stages.total).toLocaleString('en-US')} groups`
    : run.stages
    ? ` · ${(stageNum(run.stages.empty) + stageNum(run.stages.found)).toLocaleString('en-US')}/` +
      `${stageNum(run.stages.total).toLocaleString('en-US')} settled` : '';
  const marks = marksFor(run);
  const meta = marks.countsSteps
    ? [run.feeds.map(f => f.tag).join(', '),
       run.stages && `${stageNum(run.stages.done)}/${stageNum(run.stages.total)} steps`,
       `${sum('done')}/${sum('total')} cells done`].filter(Boolean).join(' · ')
    : `${checkpointMeta(tasks, marks)} · ${sum('done')}/${sum('total')} cells${settled}`;
  return `<section class="card test-box" style="--rc:${run.color}">` +
    `<div class="sec-title"><span>${marks.title} · <span class="test-name">${run.name}</span> ${run.id}</span>` +
    `<span>${meta}</span></div>` +
    `<div class="test-info"><button type="button" data-test-about="${run.id}" aria-describedby="heatTooltip">‹ about</button><span class="kind">${testKindName(run)}</span>${info.map(([text]) => `<span>${text}</span>`).join('')}</div>` +
    stagesHtml(run.stages) +
    `<div class="heat-grid">${headHtml}${linesHtml}</div>` +
    (run.work === 'recheck' ? `<div class="test-note"><b>A finished cell means every saved certificate in it passed the Python checker and every claim was covered.</b> It does not mean the search cell has no survivors, and it is not a review of the checker or the mathematics.</div>` : '') +
    `<div class="task-list">${checkpointRows(tasks, marks, new Set(Array.isArray((run.stages || {}).shared_cells) ? run.stages.shared_cells : []))}</div>` +
    (!marks.eventKey ? '' : `<div class="event-key">${eventKeyHtml(run.feeds, 'this test only', 'Events of this test run since its watchers started', runActionNames(run), `test:${run.id}`)}</div>`) +
    '</section>';
}
// Node unit tests (certactions.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { mergeCertificateByT, certificateState, certifiedRowsMap, undecidedRowsMap,
    certTitle, mergeActionCounts, runActionNames, eventKeyHtml, testKindName, testLinesText,
    testAboutHtml, testBoxHtml };
}
