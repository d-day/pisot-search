// Checkpoint rows and stage boxes of docs/dashboard.html. The page loads this file before its
// main script block, and analysis/dashboard_page.js runs the same file the same way, so
// the two never drift. Definitions only: testWord, inkOf and the fmt* helpers resolve when the
// renderers run, after every script has loaded.
const nodeTagOf = a => a.svc === 'gcp' ? 'GCP' : (a.svcTag || 'AWS');
function checkpointMeta(tasks, marks = SEARCH_MARKS) {
  const active = tasks.filter(x => x.state !== 'waiting_twin');
  const nWaiting = tasks.length - active.length;
  const nFrozen = marks.frozenMark ? tasks.filter(x => x.frozenMins > 0).length : 0;
  const byNode = new Map();
  for (const a of active) byNode.set(nodeTagOf(a), (byNode.get(nodeTagOf(a)) || 0) + 1);
  return `${active.length} active` +
    (byNode.size ? ` (${[...byNode].map(([tag, n]) => `${tag} ${n}`).join(' · ')})` : '') +
    (nWaiting ? ` · ${nWaiting} waiting` : '') +
    (nFrozen ? ` · 🧊 ${nFrozen} frozen` : '');
}
const CHECK_STAGES = [['walk', 'Short walk'], ['lll', 'LLL'], ['late', 'Long walk'], ['check', 'Check']];
// Hover text only: feature codenames from docs/CODENAMES.md next to the standard terms.
const CHECK_TIPS = {
  walk: 'deadlift: ASTRA residue-simplex walk in exact rational arithmetic',
  lll: 'shrinkwrap: LLL lattice basis reduction with branch and bound',
  late: 'deadlift: the same exact walk, run long after LLL ran out of budget',
};
const stageNum = v => Math.max(0, Math.floor(Number(v)) || 0);
function stageNowHtml(stage) {  // "short walk 3 · LLL 2": where a cell's survivors are now
  const parts = CHECK_STAGES.filter(([k]) => stage && stageNum(stage[k]))
    .map(([k, name]) => `${name === 'LLL' ? name : name.toLowerCase()} ${stageNum(stage[k])}`);
  return parts.length ? `<span class="how">${parts.join(' · ')}</span>` : '';
}
function stagesHtml(s) {
  if (!s) return '';
  const n = v => stageNum(v).toLocaleString('en-US');
  const box = (name, big, small, cls) =>
    `<div class="stage${cls ? ' ' + cls : ''}">${name}<b>${big}</b><em>${small}</em></div>`;
  if (s.work === 'certs') return certStagesHtml(s, n, box);
  if (s.work === 'program') return programStagesHtml(s, n, box);
  if (s.work === 'foreign') return foreignStagesHtml(s, n, box);
  if (s.work === 'recheck') return recheckStagesHtml(s, n, box);
  const out = [box('Survivors', n(s.total), `${n(s.cells)} cells`)];
  for (const [k, name] of CHECK_STAGES) {
    const st = s[k];
    if (!st) continue;
    if (k === 'late') out.push(box('Over budget', n(st.entered), 'LLL ran out', 'hot'));
    const html = box(name, n(st.settled), `settled${stageNum(st.now) ? ` · ${n(st.now)} now` : ''}`);
    out.push(CHECK_TIPS[k] ? html.replace('<div class="stage', `<div title="${CHECK_TIPS[k]}" class="stage`) : html);
  }
  if (stageNum(s.found)) out.push(box('Found', n(s.found), 'valid Pisot', 'hot'));
  if (stageNum(s.open)) out.push(box('Undecided', n(s.open), 'no answer', 'hot'));
  if (stageNum(s.disagree)) out.push(box('Disagree', n(s.disagree), 'with the known answer', 'bad'));
  return `<div class="stages">${out.join('')}</div>`;
}
function programStagesHtml(s, n, box) {
  const clock = v => { v = stageNum(v); return v >= 3600 ? `${Math.floor(v / 3600)} h ${Math.floor(v % 3600 / 60)} min`
    : v >= 60 ? `${Math.floor(v / 60)} min ${v % 60} s` : `${v} s`; };
  const now = String(s.now || '').replace(/[^A-Za-z0-9._-]/g, '').slice(0, 40);
  const ended = ['passed', 'FAILED', 'stopped', 'INCOMPLETE'].includes(s.result);
  const rc = String(s.recheck || '');
  const recheck = rc.startsWith('not asked') ? ' · no exact re-check ran' : rc.startsWith('not run') ? ' · exact re-check not run'
    : rc === 'FAILED' ? ' · exact re-check FAILED' : '';
  const und = Array.isArray(s.undecided) ? s.undecided.length : 0;
  const undNote = und ? ` · ${n(und)} with undecided jobs` : '';
  const verdict = s.result === 'passed' ? ['passed', 'all steps passed' + recheck + undNote, und ? 'hot' : '']
    : s.result === 'FAILED' ? ['FAILED', 'see the report', 'bad']
    : s.result === 'INCOMPLETE' ? ['incomplete', 'cells not searched; see the report', 'bad']
    : s.result === 'stopped' ? ['stopped', 'resumes where it was', 'hot']
    : s.result === 'building' ? ['building', 'before the first step', '']
    : ['running', `${n(s.cells_done)}/${n(s.cells)} cells done`, ''];
  const out = [
    box('Steps', `${n(s.done)}/${n(s.total)}`, `${n(s.failed)} failed`, stageNum(s.failed) ? 'bad' : ''),
    box('Step now', now || '–', now ? `for ${stageNum(s.now_sec) ? clock(s.now_sec) : 'under a second'}` : 'between steps',
      now.length > 16 ? 'long' : ''),
    box('Elapsed', clock(s.sec), ended ? 'in all' : stageNum(s.eta_sec) ? `about ${clock(s.eta_sec)} left` : 'so far'),
    ...(und ? [box('Undecided', n(und), und === 1 ? 'cell: jobs decided nothing' : 'cells: jobs decided nothing', 'hot')] : []),
    box(ended ? 'Verdict' : 'Status', verdict[0], verdict[1], verdict[2]),
  ];
  return `<div class="stages">${out.join('')}</div>`;
}
function foreignStagesHtml(s, n, box) {
  const clock = v => { v = stageNum(v); return v >= 3600 ? `${Math.floor(v / 3600)} h ${Math.floor(v % 3600 / 60)} min`
    : v >= 60 ? `${Math.floor(v / 60)} min ${v % 60} s` : `${v} s`; };
  const gb = v => (stageNum(v) / 2 ** 30).toFixed(1);
  const mbs = v => (stageNum(v) / 1e6).toFixed(1);
  const cores = v => (Math.round(Number(v) * 10) / 10 || 0).toFixed(1);
  const r = s.result;
  const state = r === 'running' ? ['running', `${n(s.units)} unit${stageNum(s.units) === 1 ? '' : 's'} up`, '']
    : r === 'between' ? ['between steps', 'none running just now', '']
    : r === 'waiting' ? ['waiting', 'for it to start', '']
    : r === 'ended' ? ['ended', s.unit_result === 'success' ? 'finished cleanly (exit 0)'
        : s.unit_result ? `${String(s.unit_result).replace(/[^a-z-]/g, '').slice(0, 20)} · exit ${stageNum(s.exit_status)}`
        : 'result unknown', s.unit_result && s.unit_result !== 'success' ? 'bad' : '']
    : r === 'never' ? ['never started', 'nothing matched', 'hot']
    : r === 'stopped' ? ['watch stopped', 'the program was not touched', 'hot']
    : ['?', '', ''];
  const out = [
    box('Program', state[0], state[1], state[2]),
    box('Running for', clock(s.sec), `watched ${clock(s.watching_sec)}`),
    box('CPU', `${cores(s.cores)} cores`, `peak ${cores(s.peak_cores)} · ${n(Math.round(stageNum(s.cpu_sec) / 3600))} core-hours`),
    box('Memory', s.mem_bytes == null ? '–' : `${gb(s.mem_bytes)} GB`, s.pids == null ? '' : `${n(s.pids)} tasks`),
  ];
  if (s.read_bps != null || s.write_bps != null)
    out.push(box('Disk', `${mbs(s.write_bps)} MB/s`, `write · read ${mbs(s.read_bps)} MB/s`));
  if (s.total) out.push(box('Progress', `${n(s.done)}/${n(s.total)}`,
    stageNum(s.eta_sec) ? `about ${clock(s.eta_sec)} left` : 'no estimate yet'));
  return `<div class="stages">${out.join('')}</div>`;
}
function recheckStagesHtml(s, n, box) {
  const mb = v => (stageNum(v) / 1e6).toFixed(0);
  const earlier = v => v == null ? '' : ` · earlier run ${n(v)}`;
  const verdict = s.result === 'passed' ? ['passed', 'all certificates passed', '']
    : s.result === 'FAILED' ? ['FAILED', 'see the report', 'bad']
    : s.result === 'stopped' ? ['stopped', 'resumes where it was', 'hot']
    : ['running', `${n(s.cells_done)}/${n(s.cells)} cells done`, ''];
  const failed = stageNum(s.certificates_failed) || stageNum(s.groups_failed);
  const out = [
    box('Groups', `${n(s.groups_done)}/${n(s.groups_total)}`, `${n(s.cells_done)}/${n(s.cells)} cells · ${mb(s.bytes_done)}/${mb(s.bytes)} MB`),
    box('Certificates', n(s.certificates), s.expected_certificates == null ? 'checked' : `earlier run ${n(s.expected_certificates)}`),
    box('Failed', n(s.certificates_failed), `certificates · ${n(s.groups_failed)} groups`, failed ? 'bad' : ''),
    box('Claims', n(s.claims), `${n(s.claims_uncovered)} uncovered${earlier(s.expected_claims)}`, stageNum(s.claims_uncovered) ? 'bad' : ''),
    box('Verdict', verdict[0], verdict[1], verdict[2]),
  ];
  return `<div class="stages">${out.join('')}</div>`;
}
function certStagesHtml(s, n, box) {
  const uncovered = stageNum(s.claims_uncovered) + stageNum(s.leaf_claims_uncovered);
  const mb = v => (stageNum(v) / 1e6).toFixed(0);
  const worst = s.worst == null ? '' : String(s.worst).replace(/[^0-9eE.+-]/g, '').slice(0, 24);
  const verdict = s.result === 'passed' ? ['passed', 'all checks passed', '']
    : s.result === 'FAILED' ? ['FAILED', 'see the report', 'bad']
    : s.result === 'stopped' ? ['stopped', 'resumes where it was', 'hot']
    : ['running', `checker mode ${testWord(s.mode) || 'fast'}`, ''];
  const out = [
    box('Groups', `${n(s.done)}/${n(s.total)}`, `${n(s.cells_done)}/${n(s.cells)} cells · ${mb(s.bytes_done)}/${mb(s.bytes)} MB`),
    box('Certificates', n(s.certs), 'checked'),
    box('Failed', n(s.certs_failed), 'certificates', stageNum(s.certs_failed) ? 'bad' : ''),
    box('Claims', n(stageNum(s.claims) + stageNum(s.leaf_claims)), `${n(uncovered)} uncovered`, uncovered ? 'bad' : ''),
    box('Bound', worst || '–', 'least negative proved'),
    box('Verdict', verdict[0], verdict[1], verdict[2]),
  ];
  if ((s.failed_groups || []).length && !stageNum(s.certs_failed) && !uncovered)
    out.push(box('Failed groups', n(s.failed_groups.length), 'see the report', 'bad'));
  if (stageNum(s.disagree)) out.push(box('Disagree', n(s.disagree), 'fast vs exact checker', 'bad'));
  return `<div class="stages">${out.join('')}</div>`;
}
function collapseShared(tasks, shared) {
  const isShared = a => shared.has(`${a.case}|${a.t}|${a.delta}|${a.L}`);
  const group = tasks.filter(isShared);
  if (group.length < 2) return tasks;
  const names = group.map(a => a.label);
  const merged = { ...group[0], every: names.join(', '),
    label: `${names.length} cells, one progress: ${names.slice(0, 3).join(', ')}${names.length > 3 ? ` +${names.length - 3}` : ''}` };
  return tasks.flatMap(a => a === group[0] ? [merged] : isShared(a) ? [] : [a]);
}
// A run whose program says it samples (stages.sampled): its cells are drawn as sampled, never as searched (AGENTS.md, CELL-VISIBLE-KIND).
const isSampledRun = run => !!(run && run.stages && run.stages.sampled === true);
const SEARCH_MARKS = { title: 'Testing Checkpoints', actionMarks: true, eventKey: true, frozenMark: true, peakBand: true,
  survivorMarks: true, countsSteps: false };
const RUN_MARKS = {
  survivors: SEARCH_MARKS,
  certs: { ...SEARCH_MARKS, frozenMark: false },
  recheck: { ...SEARCH_MARKS, frozenMark: false },
  program: { title: 'Program run', actionMarks: false, eventKey: false, frozenMark: false, peakBand: false,
    survivorMarks: false, countsSteps: true },
  foreign: { title: 'Watched program', actionMarks: false, eventKey: false, frozenMark: false, peakBand: false,
    survivorMarks: false, countsSteps: true },
};
const SHOWS_KEYS = { action_marks: 'actionMarks', event_key: 'eventKey', frozen_mark: 'frozenMark',
  peak_band: 'peakBand', survivor_marks: 'survivorMarks', counts_steps: 'countsSteps' };
function marksFor(run) {
  const base = Object.hasOwn(RUN_MARKS, run && run.work) ? RUN_MARKS[run.work] : SEARCH_MARKS;
  const shows = run && run.stages && run.stages.shows;
  if (!shows || typeof shows !== 'object') return base;
  let marks = base;
  for (const [key, field] of Object.entries(SHOWS_KEYS))
    if (typeof shows[key] === 'boolean' && shows[key] !== marks[field]) marks = { ...marks, [field]: shows[key] };
  return marks;
}
function checkpointRows(tasks, marks = SEARCH_MARKS, shared = new Set()) {
  if (!tasks.length) return `<div style="color:var(--muted)">${marks.countsSteps ? 'No cell is running now' : 'No active checkpoints'}</div>`;
  if (marks.countsSteps && shared.size) tasks = collapseShared(tasks, shared);
  return [...tasks.filter(x => x.state !== 'waiting_twin'),
          ...tasks.filter(x => x.state === 'waiting_twin')].map(a => {
    const dead = a.dead_pisots || 0;
    const valid = a.valid_pisots || 0;
    const living = a.pending_lll != null ? a.pending_lll : Math.max(0, (a.surv || 0) - dead - valid);
    const ckAge = a.ckpt_age_sec != null ? ` · checkpoint written ${fmtDur(a.ckpt_age_sec)} ago` : '';
    let badge = '';
    if (!marks.survivorMarks) {
      badge = '';
    } else if (valid > 0) {
      badge = `<span class="valid-badge">🏆${valid}</span> <span class="dead-badge">${dead} dead</span>`;
    } else if (living > 0) {
      badge = `<span class="surv-badge">🟢${living}</span> <span class="dead-badge">${dead} dead</span>`;
    } else if (dead > 0) {
      badge = `<span class="dead-badge">🟢0 · ${dead} dead</span>`;
    } else {
      badge = `<span class="dead-badge" style="opacity:0.55">🟢0 · 0 dead</span>`;
    }
    const shortTag = a.svc === 'gcp'
      ? 'G' : a.svc === 'local' ? 'PC' : a.svc === 'ora' ? 'O' + String(a.svcTag || '').replace(/^ORA-?/, '').replace(/^FLEX-(?=\d)/, 'F')
      : (a.svcTag === 'AWS-E1' ? 'A-1' : a.svcTag === 'AWS-E2' ? 'A-2' : a.svcTag === 'AWS-W2' ? 'A-W' : 'A');
    const fullTag = a.svc === 'gcp' ? 'GCP' : (a.svcTag || 'AWS');
    const ink = inkOf(a.svcTag);
    const tag = `<span class="svc-tag ${a.svc}${ink.cls} tag-full"${ink.attr}>${fullTag}</span><span class="svc-tag ${a.svc}${ink.cls} tag-short"${ink.attr}>${shortTag}</span>`;
    const frozenMins = marks.frozenMark ? a.frozenMins : 0;
    const frozenBadge = frozenMins > 0 ? ` <span class="frozen-badge">🧊 ${frozenMins}m</span>` : '';
    const waitingBadge = a.state === 'waiting_twin'
      ? ` <span class="waiting-badge">⏳ waiting on ${a.waiting_on || 'twin'}</span>` : '';
    return `
    <div class="task-row ${a.svc}${ink.cls}${frozenMins > 0 ? ' frozen' : ''}${a.state === 'waiting_twin' ? ' waiting' : ''}" title="${marks.countsSteps
      ? `${fullTag} · ${a.every || a.label} · ${a.done ?? '?'}/${a.total ?? '?'} steps`
      : `${fullTag} · ${a.label} · ${a.done ?? '?'}/${a.total ?? '?'} subtasks · ${fmtNodes(a.nodes)} nodes · ${a.surv || 0} surv · ${living} pending${ckAge}`}${a.state === 'waiting_twin' ? ` · waiting on ${a.waiting_on || 'twin'}` : ''}${frozenMins > 0 ? ` · frozen ${frozenMins}m` : ''}"${ink.attr}>
      <div class="mono" style="font-weight:600">${tag} <span class="task-lbl">${a.label}</span>${stageNowHtml(a.stage)}</div>
      <div class="bar-track ${a.svc}"><div class="bar-fill ${a.svc}${ink.cls}" style="width:${a.pct.toFixed(1)}%"></div></div>
      <div class="mono" style="text-align:right">
        ${marks.countsSteps ? `${Math.round(a.pct)}%<span class="task-subtasks"> · ${a.done ?? '?'}/${a.total ?? '?'} steps</span>` : fmtCheckpointPct(a)}${a.stage || marks.countsSteps ? '' :`<span class="task-nodes"> · ${fmtNodes(a.nodes)}</span>`} ${badge}${frozenBadge}${waitingBadge}
      </div>
    </div>`;
  }).join('');
}
// Node unit tests (checkpoint.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { nodeTagOf, checkpointMeta, stageNum, stageNowHtml, stagesHtml, programStagesHtml,
    foreignStagesHtml, recheckStagesHtml, certStagesHtml, collapseShared, isSampledRun, marksFor, checkpointRows };
}
