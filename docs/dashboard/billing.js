// Modelled cost and cloud billing of docs/dashboard.html. The page loads this file
// before its main script block, and analysis/dashboard_page.js runs the same file the
// same way, so the two never drift. Definitions only: nothing here runs at load.
// BILLED_MAX_AGE_H is also read by the main script's cost-row code; it resolves when
// that runs, after every script has loaded.
let costLedger = null;
let billedData = null;
function setBilledData(doc) { billedData = doc || null; }
function setCostLedger(doc) { costLedger = doc || null; }
function feedHourlyUsd(d) {
  if (!d) return 0;
  if (d.hourly_usd > 0) return d.hourly_usd;
  if (d.est_usd > 0 && d.elapsed_sec > 60) return d.est_usd / d.elapsed_sec * 3600;
  return 0;
}
function costSummary(named, ledger, liveCount, activeNodes) {
  const rows = named.filter(([, , d]) => d).map(([key, label, d, live]) => ({
    key, label,
    cum: d.cum_usd != null ? d.cum_usd : (d.est_usd || 0),
    hourly: live ? feedHourlyUsd(d) : 0,
  }));
  const total = rows.reduce((s, r) => s + r.cum, 0);
  const burn = rows.reduce((s, r) => s + r.hourly, 0);
  const idle = liveCount > 0 && activeNodes === 0 && burn > 0;
  const gaps = Object.entries((ledger && ledger.compute_usd > 0 && ledger.billed) || {})
    .filter(([, c]) => c && c.days > 0)
    .map(([cloud, c]) => ({ label: cloud.toUpperCase(), billed: c.billed, modelled: c.modelled,
                            gap: c.gap, days: c.days }));
  const gap = gaps.reduce((s, g) => s + g.gap, 0);
  const signed = v => `${v >= 0 ? '+' : '−'}$${Math.abs(v).toFixed(2)}`;
  const warnings = [];
  if (gaps.length) {
    if (Object.keys(ledger.nodes_missing_on_billed_days || {}).length)
      warnings.push('some nodes have no ledger records on billed days');
    if ((ledger.billed_days_without_standing || []).length)
      warnings.push('some billed days have no standing-cost rows');
    if ((ledger.nodes_without_rate || []).length) warnings.push('a node has no hourly rate');
    if ((ledger.nodes_without_cloud || []).length) warnings.push('a node has no cloud set');
    if ((ledger.provisional_days || []).length) warnings.push('the provider still revises some days');
  }
  const sub = [];
  if (burn > 0) sub.push(idle ? `⚠ idle $${burn.toFixed(2)}/h` : `$${burn.toFixed(2)}/h`);
  if (gaps.length) sub.push(`billed gap ${signed(gap)}${warnings.length ? '?' : ''}`);
  const title = ['Modelled spend: elapsed time x fixed PISOT_HOURLY_USD per node.',
    'Not the bill: excludes disk, public IPv4, snapshots, S3, transfer,',
    'and time a machine ran while watch_status did not.',
    ...rows.map(r => `${r.label} modelled $${r.cum.toFixed(2)}` +
      (r.hourly > 0 ? ` · $${r.hourly.toFixed(2)}/h` : '')),
    ...(gaps.length ? [`Cost ledger ${ledger.since} to ${ledger.until}, billed days only:`] : []),
    ...gaps.map(g => `${g.label} billed $${g.billed.toFixed(2)}, ledger model $${g.modelled.toFixed(2)}, ` +
      `gap ${signed(g.gap)} over ${g.days} day(s)`),
    ...warnings.map(w => `Incomplete: ${w}.`),
  ].join('\n');
  return { total, burn, idle, gaps, warnings, sub: sub.join(' · '), title };
}
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
function shortDay(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || '');
  return m ? `${MONTHS[+m[2] - 1]} ${+m[3]}` : '?';
}
function billedSummary(summary) {
  const BILLED_CLOUDS = ['aws', 'gcp', 'oci'];
  const BILLED_LABEL = { oci: 'ORA' };
  const clouds = (summary && summary.clouds) || {};
  const keys = [...BILLED_CLOUDS, ...Object.keys(clouds).filter(k => !BILLED_CLOUDS.includes(k))];
  const parts = keys.map(key => {
    const c = clouds[key] || { state: 'not_set_up' };
    const has = !!c && (c.state === 'ok' || c.state === 'stale') && (c.days || []).length > 0;
    return { key, label: BILLED_LABEL[key] || key.toUpperCase(), has, state: (c && c.state) || 'error',
             total: has ? c.total_usd : 0, through: c ? c.through : '',
             cap: c && c.cap_usd > 0 ? c.cap_usd : null, error: (c && c.error) || '' };
  });
  if (!parts.some(p => p.has)) return null;
  const total = parts.reduce((t, p) => t + p.total, 0);
  const asOf = parts.filter(p => p.has).map(p => p.through).sort()[0];
  const text = p => !p.has ? `${p.label} ${p.state === 'error' ? 'unreadable' : 'not set up'}`
    : `${p.label} $${p.total.toFixed(2)}` + (p.cap ? ` / $${p.cap.toFixed(0)}` : '') +
      (p.state === 'stale' ? ` (stale since ${shortDay(p.through)})` : '');
  const title = ['Billed by the clouds, before credits, UTC days. Bills run up to a day behind.',
    'AWS covers the whole AWS account, and Oracle the whole tenancy, not only these nodes.',
    ...parts.map(p => text(p) + (p.has ? ` · through ${shortDay(p.through)}` : '') + (p.error ? ` · ${p.error}` : ''))
  ].join('\n');
  const cap = parts.reduce((t, p) => t + (p.cap || 0), 0) || null;
  const note = p => !p.has ? text(p) : p.state === 'stale' ? `${p.label} stale since ${shortDay(p.through)}` : '';
  return { total, asOf, parts, text, title, cap,
           head: `$${total.toFixed(2)}` + (cap ? ` / $${cap.toFixed(0)}` : ''),
           sub: [`thru ${shortDay(asOf)}`, cap ? `${Math.round(100 * total / cap)}% of limit` : '',
                 ...parts.map(note)].filter(Boolean).join(' · '),
           byKey: Object.fromEntries(parts.map(p => [p.key, p])) };
}
const BILLED_MAX_AGE_H = 36;
function billedPillState(summary, billed, nowMs) {
  if (!summary || !billed) {
    return { cls: '', dot: 'dot', text: 'Billing: not loaded',
             title: 'Billing sync: no status_billed.json loaded yet' };
  }
  const ts = Number(summary.generated_ts || 0);
  const ageH = ts > 0 ? Math.max(0, (nowMs / 1000 - ts) / 3600) : Infinity;
  const ageTxt = !isFinite(ageH) ? 'unknown age' : ageH < 1 ? `${Math.round(ageH * 60)}m ago`
    : ageH < 48 ? `${Math.round(ageH)}h ago` : `${Math.round(ageH / 24)}d ago`;
  const hasErr = billed.parts.some(p => p.state === 'error');
  const missing = billed.parts.filter(p => !(p.has && p.state === 'ok')).map(p => p.label);
  const fresh = isFinite(ageH) && ageH <= BILLED_MAX_AGE_H;
  if (!missing.length && fresh) {
    return { cls: 'live', dot: 'dot live check',
             text: `Billing: up to date (${ageTxt})`,
             title: `Billing sync: up to date · fetched ${ageTxt}\n${billed.title}` };
  }
  if (hasErr) {
    return { cls: 'err', dot: 'dot err',
             text: `Billing: error (${missing.join(', ')})`,
             title: `Billing sync: error · fetched ${ageTxt}\n${billed.title}` };
  }
  const reasons = [];
  if (!fresh) reasons.push(`fetched ${ageTxt}`);
  if (missing.length) reasons.push(`incomplete: ${missing.join(', ')}`);
  const why = reasons.join(' · ');
  return { cls: 'stale', dot: 'dot stale',
           text: `Billing: stale (${why})`,
           title: `Billing sync: stale · ${why}\n${billed.title}` };
}
function renderBilledPill(summary, billed) {
  const pill = $('pillBilled');
  const dot = $('dotBilled');
  const sr = $('statusBilled');
  if (!pill || !dot || !sr) return;
  const st = billedPillState(summary, billed, Date.now());
  pill.className = 'pill billed' + (st.cls ? ' ' + st.cls : '');
  dot.className = st.dot;
  pill.title = st.title;
  sr.textContent = st.text;
}
// Node unit tests (billing.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { feedHourlyUsd, costSummary, shortDay, billedSummary, billedPillState };
}
