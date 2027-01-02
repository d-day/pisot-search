// Provider pills of docs/dashboard.html: the $/patchHtml/setText helpers, the provider
// switches, feed liveness, the relay pulse overlay, grace and unmanaged-CPU wording, and
// renderServicePill. The page loads this file before its main script block, and
// analysis/dashboard_page.js runs the same file the same way, so the two never drift.
// Definitions only: PROVIDERS, the switch sets, the feed constants and the fmt*/beat*
// helpers resolve when the renderers run, after every script has loaded.
const $ = id => document.getElementById(id);
function patchHtml(el, html) { if (el && el.__h !== html) el.innerHTML = el.__h = html; }
function setText(el, txt) { if (el && el.textContent !== txt) el.textContent = txt; }
function parseDisabledProviders(raw) {
  const out = new Set();
  for (const tok of String(raw || '').split(',')) {
    const k = PROVIDER_ALIASES[tok.trim().toLowerCase()] || tok.trim().toLowerCase();
    if (PROVIDERS.some(p => p.key === k)) out.add(k);
  }
  return out;
}
function applyConfiguredOracle(doc) {
  const nodes = doc && Array.isArray(doc.nodes) ? doc.nodes : [];
  const hasOracle = nodes.some(n => n && n.provider === 'oci' && n.takes_jobs !== false &&
    typeof n.state === 'string' && n.state && !NO_MACHINE.includes(n.state));
  return hasOracle && configOff.delete('ora');
}
function setUserSwitch(key, on) {
  if (on) {
    disabledProviders.delete(key);
    configOff.delete(key);
    userHid.delete(key);
  } else {
    disabledProviders.add(key);
    userHid.add(key);
  }
}
const providerOn = key => !disabledProviders.has(key) && !configOff.has(key);
function applyProviderSwitches() {
  for (const p of PROVIDERS) {
    const off = !providerOn(p.key);
    for (const id of ['pill' + p.prefix]) {
      const el = $(id);
      if (el) el.classList.toggle('hidden', off);
    }
    const sw = $('sw' + p.prefix);
    if (sw) {
      sw.checked = !off;
      if (sw.parentElement) sw.parentElement.classList.toggle('off', off);
    }
  }
}
const providerName = k => k.toUpperCase();
function orchRunning(o) {
  const out = new Set();
  if (!o || !Array.isArray(o.nodes)) return out;
  const every = Math.max(30, Number(o.check_interval_sec) || 120);
  const age = o.updated_ts ? Date.now() / 1000 - o.updated_ts : Infinity;
  if (age > 5 * every) return out;
  for (const n of o.nodes) {
    if (n.state !== 'running') continue;
    const k = String(n.provider || '').toLowerCase();
    const key = PROVIDER_ALIASES[k] || k;
    out.add(key);
  }
  return out;
}
function renderHiddenWarning() {
  const el = $('hiddenWarn');
  if (!el) return;
  if (!hiddenWarnings.size) { el.className = 'found-banner alarm hidden'; patchHtml(el, ''); return; }
  const names = [...hiddenWarnings.keys()].map(providerName);
  el.className = 'found-banner alarm';
  patchHtml(el, `<b>⚠ ${names.join(', ')} ${names.length > 1 ? 'were' : 'was'} hidden while running: switched back on.</b>` +
    `<small>${[...hiddenWarnings].map(([k, why]) => `${providerName(k)}: ${why}`).join(' · ')}. ` +
    `A running node costs money whether or not it is shown, so a running provider cannot stay hidden. ` +
    `Switch it off again once it has stopped.</small><button type="button" data-dismiss-warn>Dismiss</button>`);
}
function unhideRunningProviders(feeds, orch) {
  const byOrch = orchRunning(orch);
  let changed = false;
  for (const p of PROVIDERS) {
    if (providerOn(p.key)) continue;
    const d = feeds[p.key];
    const live = isLive(d);
    if (!live && !byOrch.has(p.key)) continue;
    configOff.delete(p.key);
    const byUser = userHid.delete(p.key);
    if (disabledProviders.delete(p.key)) changed = true;
    if (byUser) hiddenWarnings.set(p.key, live ? runningText(p.key, d) : 'the orchestrator lists it as running');
  }
  if (!changed) return;
  if (params.get('disable') == null) {
    try { localStorage.setItem('pisotDisabledProviders',
      JSON.stringify([...disabledProviders])); } catch (e) {}
  }
  renderHiddenWarning();
}
function frozenMinsFor(a, now) {
  now = now || Date.now();
  const key = (a.svcTag || a.svc) + '|' + a.label;
  const sig = [a.nodes || 0, a.done || 0, a.total || 0].join('|');
  const prev = frozenTrack[key];
  let accumMs = 0;
  if (prev && prev.sig === sig) {
    accumMs = prev.accumMs || 0;
    const gap = now - (prev.lastSeen || now);
    if (gap > 0 && gap <= POLL_MS * 2 + 5000) accumMs += gap;
  }
  frozenTrack[key] = { sig, accumMs, lastSeen: now };
  if (!prev || prev.sig !== sig || now - frozenSavedAt >= 10000) {
    frozenSavedAt = now;
    for (const k of Object.keys(frozenTrack)) if (now - (frozenTrack[k].lastSeen || 0) > 86400000) delete frozenTrack[k];
    try { localStorage.setItem('pisotFrozenTrackV2', JSON.stringify(frozenTrack)); } catch (e) {}
  }
  return accumMs >= FROZEN_MS ? Math.floor(accumMs / 60000) : 0;
}
function liveSecFor(d) {
  if (LIVE_SEC_FIXED != null) return LIVE_SEC_FIXED;
  if (d && d.publish_interval_sec == null && d.check_interval_sec != null)
    return MISSED_PUBLISHES * Math.max(30, Number(d.check_interval_sec) || 120);
  if (!d || d.publish_interval_sec == null) return 150;
  const cadence = Math.max(Number(d.publish_interval_sec) || 0,
                           Number(d.publish_period_sec) || 0);
  return Math.max(10, MISSED_PUBLISHES * cadence);
}
function feedMs(d) {
  return (d && (d.updated_ms || (d.updated_ts || 0) * 1000)) || 0;
}
function feedAgeSec(d) {
  const ms = feedMs(d);
  return ms ? Math.max(0, (Date.now() - ms) / 1000) : null;
}
function liveUntilMs(d) {
  if (!d) return 0;
  if (d._liveUntilMs) return d._liveUntilMs;
  const ms = feedMs(d);
  return ms ? ms + liveSecFor(d) * 1000 : 0;
}
function isLive(d) {
  return !!d && Date.now() <= liveUntilMs(d);
}
function runningLocal(d) {
  if (!isLive(d)) return null;
  const run = d.test_run;
  if (run && (run.ended || (run.finished_ts &&
      Date.now() - run.finished_ts * 1000 > TEST_CLEAR_MS))) return null;
  return d;
}
function feedIdOf(url) {
  return String(url || '').split('?')[0].split('/').pop().replace(/\.json$/, '');
}
function relayUrlFrom(datas) {
  const u = RELAY_PARAM || (datas.find(d => d && d.pulse_url) || {}).pulse_url;
  return u && RELAY_RE.test(u) ? u : null;
}
function withPulse(full, pulse) {
  if (!pulse) return full;
  const base = full || {};
  const merged = feedMs(pulse) > feedMs(base) ? { ...base, ...pulse } : { ...base };
  if (Array.isArray(base.nodes) && Array.isArray(pulse.nodes)) {
    const byName = Object.fromEntries(pulse.nodes.filter(x => x && x.n).map(x => [x.n, x]));
    merged.nodes = base.nodes.map(n => {
      const p = byName[n.name];
      if (!p) return n;
      const out = { ...n };
      if (p.s) out.state = p.s;
      if (Number.isFinite(p.c)) out.pulse_cpu_pct = p.c;
      if (typeof p.j === 'string' && p.j) out.pulse_task = p.j;
      const pms = feedMs(pulse);
      if (pms) out.pulse_ts_ms = pms;
      return out;
    });
  }
  const was = base.test_run, is = merged.test_run;
  if (is && was && was.id === is.id && was.about && !is.about) merged.test_run = { ...is, about: was.about };
  merged._liveUntilMs = Math.max(liveUntilMs(full), liveUntilMs(pulse));
  return merged;
}
function fullPollMs(datas) {
  const ints = datas.filter(Boolean).map(d => Number(d.publish_interval_sec) || 30);
  const base = ints.length ? Math.min(...ints) * 1000 : 10000;
  return Math.max(POLL_MS, Math.min(10000, base));
}
function unmanagedOf(d) {
  const u = d && d.unmanaged;
  return u && u.state === 'busy' && Number.isFinite(u.cores) ? u : null;
}
function cpuBusyOf(d) {
  if (!d || !Number.isFinite(d.cpu_pct) || d.cpu_pct < IDLE_BELOW_CPU_PCT) return null;
  return { state: 'busy', cores: d.vcpus > 0 ? d.cpu_pct / 100 * d.vcpus : null, estimated: true };
}
function mergeUnmanaged(feeds) {
  const busy = feeds.map(unmanagedOf).filter(Boolean);
  if (busy.length) {
    return { state: 'busy', cores: busy.reduce((s, u) => s + u.cores, 0),
             since_ts: Math.min(...busy.map(u => u.since_ts || Infinity)) };
  }
  return { state: feeds.some(d => d.unmanaged && d.unmanaged.state === 'none') ? 'none' : 'unknown',
           cores: null, since_ts: null };
}
function poweringOffOf(d, n) {
  if (!d || d.powering_off !== true || !n || (n.state !== 'running' && n.state !== 'pending')) return false;
  const age = feedAgeSec(d);
  return age != null && age < POWERING_OFF_TRUST_SEC;
}
const coresText = u => { if (!Number.isFinite(u.cores)) return 'busy'; const c = Math.round(u.cores * 10) / 10; return `${u.estimated ? '~' : ''}${c >= 10 ? Math.round(c) : c.toFixed(1)} cores`; };
function graceOf(d, n) {
  if (!d || !n || n.state !== 'running') return null;
  const age = feedAgeSec(d);
  if (age == null || age > GRACE_TRUST_SEC) return null;
  if (d.grace_stay === true) return { stay: true };
  const until = Number(d.grace_until);
  return Number.isFinite(until) && until * 1000 > Date.now() ? { until } : null;
}
function graceClock(untilSec) {
  const left = Math.max(0, Math.ceil(untilSec - Date.now() / 1000));
  return `${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')}`;
}
function graceSpan(g) {
  if (g.stay) return `<span class="orch-grace" title="Out of work, but a stay_up file on the node pauses its countdown: it will not power off until the file is removed">grace · paused</span>`;
  return `<span class="orch-grace" data-until="${g.until}" title="Out of work. The node powers itself off when this reaches 0:00, unless a job arrives first (a stay_up file pauses it)">grace ${graceClock(g.until)}</span>`;
}
function refreshInstanceCounts() {
  N_INSTANCES.aws = DEFAULT_AWS_LIST.length;
  N_INSTANCES.ora = DEFAULT_ORA_LIST.length;
}
function runningText(svc, d) {
  const live = isLive(d);
  const n = live ? (d.live_count ?? 1) : 0;
  return `${n}/${N_INSTANCES[svc]} up (${live ? (d.vcpus || 0) : 0} vCPUs)`;
}
function historyToNow(d) {
  const h = (d && d.history) || [];
  if (!h.length || isLive(d)) return h;
  const last = h[h.length - 1].ts || d.updated_ts || 0;
  const gaps = h.slice(1).map((x, i) => x.ts - h[i].ts).filter(g => g > 0).sort((a, b) => a - b);
  const step = gaps.length ? gaps[gaps.length >> 1] : 45;
  const n = Math.min(HIST_MAX, Math.floor((Date.now() / 1000 - last) / step));
  const zeros = Array.from({ length: n }, (_, i) => ({ ts: last + (i + 1) * step, nps: 0, cpu: 0 }));
  return [...h, ...zeros].slice(-HIST_MAX);
}
function renderServicePill(prefix, d) {
  const dot = $('dot' + prefix);
  const stEl = $('status' + prefix);
  const label = prefix.toUpperCase();
  if (!d) {
    dot.className = 'dot';
    stEl.textContent = `${label}: Offline`;
    $('pill' + prefix).title = `${label}: offline · ${runningText(prefix.toLowerCase(), null)}`;
    $('pill' + prefix).style.setProperty('--cpu', 0);
    return;
  }
  const p = prefix.toLowerCase();
  const ageSec = feedAgeSec(d) != null ? Math.round(feedAgeSec(d)) : 999;
  const live = isLive(d);
  const ph = live ? beatPhase(p, d) : null;
  const beatMs = ph != null ? (dotBeats[p] && dotBeats[p].ms) || 0 : 0;
  if (ph != null) {
    if (dot.__beatMs !== beatMs || !dot.classList.contains('beat')) {
      dot.className = 'dot live';
      if (dot.__beatMs != null) void dot.offsetWidth;
      dot.classList.add('beat');
      dot.style.setProperty('--beat-delay', `-${ph}ms`);
      dot.__beatMs = beatMs;
    }
  } else {
    dot.className = 'dot ' + (live ? 'live' : 'stale');
    dot.__beatMs = 0;
  }
  stEl.textContent = live ? `${label}: LIVE · ${ageSec}s` : `${label}: STALE · ${fmtDur(ageSec)}`;
  const ringCpu = (live && d.cpu_pct != null) ? Math.max(0, Math.min(100, d.cpu_pct)) : null;
  $('pill' + prefix).style.setProperty('--cpu', ringCpu ?? 0);
  $('pill' + prefix).title =
    `${label}: ${live ? 'live' : 'stale'} · feed ${fmtDur(ageSec)} old · ` +
    `${ringCpu != null ? `CPU ${Math.round(ringCpu)}% · ` : ''}${runningText(p, d)}`;
}
// Node unit tests (pills.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { $, patchHtml, setText, parseDisabledProviders, applyConfiguredOracle,
    setUserSwitch, providerOn, applyProviderSwitches, providerName, orchRunning, renderHiddenWarning,
    unhideRunningProviders, frozenMinsFor, liveSecFor, feedMs, feedAgeSec, liveUntilMs, isLive,
    runningLocal, feedIdOf, relayUrlFrom, withPulse, fullPollMs, unmanagedOf, cpuBusyOf,
    mergeUnmanaged, poweringOffOf, coresText, graceOf, graceClock, graceSpan, refreshInstanceCounts,
    runningText, historyToNow, renderServicePill };
}
