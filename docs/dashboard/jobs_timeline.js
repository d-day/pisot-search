// Job queue timeline of docs/dashboard.html. The page loads this file before its main
// script block, and analysis/dashboard_page.js runs the same file the same way, so the
// two never drift. Definitions only: nothing here runs at load except the constants and
// state below, which take no inputs. Everything this file reads from the main script
// ($, patchHtml, innerWidth, orchEsc, testAnswers, testWord, TEST_QUESTIONS,
// TEST_RUN_ID_RE) resolves when the functions run, after every script has loaded.
// jobsAt is written by the main-script poller; JOBS_POLL_MS stays there with it.
const RECENT_JOBS_SHOWN = 6, OPEN_JOBS_SHOWN = 12;
const JOB_MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
let jobsStatus = null, jobsAt = 0, jobsPanelOpen = false;
function setJobsStatus(doc) { jobsStatus = doc && typeof doc === 'object' && Array.isArray(doc.jobs) ? doc : null; renderJobsTimeline(); }
function jobWhen(ts) {
  const d = new Date((+ts || 0) * 1000);
  if (!(+ts > 0) || isNaN(d)) return '';
  const p = n => String(n).padStart(2, '0');
  return `${JOB_MONTHS[d.getUTCMonth()]} ${d.getUTCDate()} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())} UTC`;
}
function jobAge(ts, now) {
  const sec = Math.max(0, Math.floor(now / 1000 - (+ts || 0)));
  if (!(+ts > 0)) return '';
  if (sec < 90) return `${sec}s`;
  if (sec < 3600) return `${Math.round(sec / 60)}m`;
  if (sec < 86400) return `${Math.round(sec / 3600)}h`;
  return `${Math.round(sec / 86400)}d`;
}
const jobList = v => Array.isArray(v) ? v.filter(x => typeof x === 'string' && x) : [];
function jobScope(j) {
  const t = Number.isFinite(+j.t_min) && j.t_min != null
    ? (+j.t_max > +j.t_min ? `t=${+j.t_min}–${+j.t_max}` : `t=${+j.t_min}`) : '';
  const cells = +j.cells_count > 0 ? `${+j.cells_count} cell${+j.cells_count === 1 ? '' : 's'}` : '';
  return [t, cells].filter(Boolean).join(' · ');
}
function jobRow(j, rail, mode, now) {
  const about = testAnswers(j.about);
  const kind = j.proof ? 'proof' : (testWord(j.kind) || testWord(j.work) || 'test');
  const nodes = jobList(j.nodes), active = jobList(j.active_nodes), givenUp = jobList(j.given_up_nodes);
  const wait = mode === 'queued'
    ? (j.same_node_as ? `waiting for ${j.same_node_as}` : nodes.length ? `waiting for ${nodes.join(' / ')}` : 'waiting for a node')
    : mode === 'running' ? `on ${active.join(' / ')}`
    : nodes.length === 1 ? nodes[0] : nodes.length > 1 ? `${nodes.length} nodes` : '';
  const meta = [wait, jobScope(j), +j.budget_usd > 0 ? `budget $${(+j.budget_usd).toFixed(2)}` : '',
    mode === 'recent' ? (jobWhen(j.started_ts) && `started ${jobWhen(j.started_ts)}`)
      : jobAge(mode === 'queued' ? (j.created_ts || j.started_ts) : j.started_ts, now) &&
        `${mode === 'queued' ? 'queued' : 'running'} ${jobAge(mode === 'queued' ? (j.created_ts || j.started_ts) : j.started_ts, now)}`,
    givenUp.length ? `given up: ${givenUp.join(' / ')}` : '', testWord(j.by) ? `by ${testWord(j.by)}` : '']
    .filter(Boolean).join(' · ');
  const state = mode === 'recent' ? j.state : mode;
  return `<details class="jobs-row"><summary><span class="jobs-rail">${orchEsc(rail)}</span><span class="jobs-main">` +
    `<span class="jobs-line"><span class="rj-id">${orchEsc(j.id)}</span>` +
    `<span class="rj-chip${j.proof ? ' proof' : ''}">${orchEsc(kind)}</span>` +
    (mode === 'recent' || mode === 'running' ? `<span class="rj-chip st-${state}">${state}</span>` : '') +
    `</span><span class="jobs-meta">${orchEsc(meta)}</span>` +
    (about ? `<span class="rj-one">${orchEsc(about.what)}</span>` : '') +
    `</span></summary><div class="rj-ans">` +
    (about ? TEST_QUESTIONS.map(([k, title]) => `<h4>${title}</h4><p>${orchEsc(about[k])}</p>`).join('')
      : '<p>Nobody wrote down what this run is for.</p>') + '</div></details>';
}
function jobsTimelineState(doc, now = Date.now()) {
  if (!doc || !Array.isArray(doc.jobs)) return { button: 'Jobs · — queued', buttonPhone: 'Jobs · — queued · — running · — done', queued: 0, running: 0,
    html: '<h3>Queue timeline</h3><div class="jobs-sub">Next first, then history</div>' +
      '<div class="jobs-sec">Next</div><div class="jobs-empty">Job feed unavailable.</div>' };
  const valid = doc.jobs.filter(j => j && TEST_RUN_ID_RE.test(j.id || ''));
  const queued = valid.filter(j => j.state === 'on' && !jobList(j.active_nodes).length);
  const running = valid.filter(j => j.state === 'on' && jobList(j.active_nodes).length);
  const recent = valid.filter(j => j.state === 'done' || j.state === 'stopped')
    .sort((a, b) => (+b.started_ts || 0) - (+a.started_ts || 0));
  const counts = doc.counts || {};
  const stopped = Number.isFinite(+counts.stopped) ? +counts.stopped : valid.filter(j => j.state === 'stopped').length;
  const done = Number.isFinite(+counts.done) ? +counts.done : valid.filter(j => j.state === 'done').length;
  const refused = Number.isFinite(+counts.refused) ? +counts.refused : 0;
  const feedAge = jobAge(doc.updated_ts, now);
  const stale = +doc.updated_ts > 0 && +doc.stale_after_sec > 0 && now / 1000 - +doc.updated_ts > +doc.stale_after_sec;
  const next = queued.length
    ? queued.slice(0, OPEN_JOBS_SHOWN).map((j, i) => jobRow(j, `#${i + 1} · P${+j.priority || 0}`, 'queued', now)).join('') +
      (queued.length > OPEN_JOBS_SHOWN ? `<div class="jobs-meta">+${queued.length - OPEN_JOBS_SHOWN} more queued</div>` : '')
    : `<div class="jobs-empty">Nothing queued.${stopped ? ` ${stopped} stopped job${stopped === 1 ? ' is' : 's are'} parked, not queued.` : ''}</div>`;
  const run = running.length ? '<div class="jobs-sec">Running</div>' +
    running.slice(0, OPEN_JOBS_SHOWN).map(j => jobRow(j, `P${+j.priority || 0}`, 'running', now)).join('') : '';
  const hist = recent.length ? recent.slice(0, RECENT_JOBS_SHOWN).map(j => jobRow(j, j.state, 'recent', now)).join('')
    : '<div class="jobs-empty">No ended jobs in the feed.</div>';
  return { button: `Jobs · ${queued.length} queued`, buttonPhone: `Jobs · ${queued.length} queued · ${running.length} running · ${done} done`, queued: queued.length, running: running.length,
    html: `<h3>Queue timeline</h3><div class="jobs-sub">Next first, then history${feedAge ? ` · feed ${feedAge} old` : ''}${stale ? ' · STALE' : ''}</div>` +
      `<div class="jobs-sec">Next${queued.length ? ` · ${queued.length}` : ''}</div>${next}${run}` +
      `<div class="jobs-sec">Recent</div>${hist}` +
      `<div class="rj-foot">${done} done · ${stopped} stopped · ${refused} refused · status_jobs.json. Recent shows start time; the feed has no finish time.</div>` };
}
function renderJobsTimeline() {
  const btn = $('jobsBtn'), panel = $('jobsPanel'), body = $('jobsPanelBody');
  if (!btn || !panel || !body) return;
  const st = jobsTimelineState(jobsStatus);
  btn.textContent = innerWidth <= 640 ? st.buttonPhone : st.button;
  btn.title = `Queued, running and recent jobs (${st.running} running)`;
  btn.setAttribute('aria-expanded', String(jobsPanelOpen));
  panel.classList.toggle('hidden', !jobsPanelOpen);
  patchHtml(body, st.html);
}
function setJobsPanelOpen(open) { jobsPanelOpen = !!open; renderJobsTimeline(); }
// Node unit tests (jobs.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { jobWhen, jobAge, jobList, jobScope };
}
