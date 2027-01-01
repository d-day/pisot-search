// Pulse relay: nodes push a ~1.7 KB status pulse every second over one
// WebSocket each; dashboards hold a read-only WebSocket and get every pulse
// pushed to them. One Durable Object ("fleet") holds the newest pulse per
// feed in memory and fans out. Nothing is stored per pulse; usage counters
// are saved at most once a minute (GET /stats).
//
//   GET /node?feed=<id>   WebSocket, nodes only: Authorization: Bearer <PULSE_TOKEN>
//   GET /ws               WebSocket, read-only, for dashboards
//   GET /latest           newest pulse per feed (JSON)
//   GET /snapshot?f=...   the named public status files in one reply (off unless SNAPSHOT_BASE is set; snapshot.js)
//   GET /stats            usage counters per UTC day (JSON)
//   POST /ddb/escalate    authenticated DynamoDB symmetric cap step-up (100..700; off by default)
//   POST /ddb/lower       DynamoDB cap step-down to 100 or 25: the orchestrator only (Bearer CI_LIMITS_TOKEN), after a Bark tap
//   /ddb-lower/*          mailbox that asks for such a step-down from the dashboard (off unless CI_LIMITS_TOKEN is set)
//   (also, off unless DDB_AUTO_RAISE=1: the relay sums the nodes' ddb demand and raises the table itself)
//   /ci-limits/*          mailbox for changing the CI run-time lines (off unless CI_LIMITS_TOKEN is set; docs/CI_LIMITS.md)
//   GET /health           "ok"
//
// Free plan budget (4 nodes at 1/s): incoming WebSocket messages bill at
// 20:1, so ~17k of 100k requests/day; one always-awake object uses ~10.8k
// of 13k GB-s/day. Outgoing messages and bandwidth are free. Over a free
// limit, calls fail until 00:00 UTC; nothing is billed.

import { step as ciStep } from './cilimits.js';
import { settings as autoSettings, decide as autoDecide, BACKOFF_MS } from './autoraise.js';
import { build as buildSnapshot, parseNames, sameTag } from './snapshot.js';

const FEED_RE = /^[A-Za-z0-9_.-]{1,64}$/;
const MAX_PULSE_BYTES = 16 * 1024;
const MIN_GAP_MS = 250;           // per feed: drop pulses faster than 4/s
const FLUSH_MS = 60 * 1000;       // persist counters at most once a minute

const json = (obj, status = 200, extraHeaders = {}) => new Response(JSON.stringify(obj), {
  status,
  headers: { 'content-type': 'application/json', 'access-control-allow-origin': '*',
             'cache-control': 'no-store', ...extraHeaders },
});

const DDB_ALLOWED_TARGETS = new Set([100, 200, 300, 400, 500, 600, 700]);
const DDB_LOWER_TARGETS = new Set([25, 100]);
const TABLE_RE = /^[A-Za-z0-9._-]{3,255}$/;   // a DynamoDB table name; the updater decides which ones it serves

function validateDdbEscalate(body) {
  if (!body || typeof body !== 'object') return { ok: false, status: 400, error: 'invalid JSON body' };
  const target = body.target;
  const current = body.current;
  if (!Number.isInteger(target) || !DDB_ALLOWED_TARGETS.has(target)) {
    return { ok: false, status: 400, error: 'target must be 100, 200, 300, 400, 500, 600, or 700' };
  }
  if (typeof current !== 'number' || !Number.isFinite(current) || current < 0) {
    return { ok: false, status: 400, error: 'current must be a non-negative number' };
  }
  if (!(target > current && target <= 700)) {
    return { ok: false, status: 400, error: 'target must be greater than current and at most 700' };
  }
  const table = body.table === undefined || body.table === null || body.table === '' ? '' : body.table;
  if (table !== '' && (typeof table !== 'string' || !TABLE_RE.test(table))) {
    return { ok: false, status: 400, error: 'table must be a table name' };
  }
  return { ok: true, target, current, table };
}

function validateDdbLower(body) {
  if (!body || typeof body !== 'object') return { ok: false, status: 400, error: 'invalid JSON body' };
  const { target, current } = body;
  if (!DDB_LOWER_TARGETS.has(target)) return { ok: false, status: 400, error: 'a lowering must go to 25 or 100' };
  if (typeof current !== 'number' || !Number.isFinite(current) || current <= target) {
    return { ok: false, status: 400, error: 'target must be below current' };
  }
  const table = body.table === undefined || body.table === null ? '' : body.table;
  if (table !== '' && (typeof table !== 'string' || !TABLE_RE.test(table))) {
    return { ok: false, status: 400, error: 'table must be a table name' };
  }
  return { ok: true, target, current, table };
}

// One call to the updater Lambda (also used by the automatic raise).
// `table` names the piece table; left out, the updater uses its own default.
export function postUpdater(env, target, current, fetchImpl = fetch, table = '', action = '') {
  return fetchImpl(env.DDB_UPDATE_URL, {
    method: 'POST',
    headers: {
      'content-type': 'application/json',
      authorization: `Bearer ${env.DDB_UPDATE_TOKEN || env.DDB_ESCALATE_TOKEN}`,
    },
    body: JSON.stringify({
      target,
      current,
      read_capacity_units: target,
      write_capacity_units: target,
      ...(table ? { table } : {}),
      ...(action ? { action } : {}),
    }),
  });
}

// `lower`: POST /ddb/lower. Only the orchestrator may call it, once the phone has confirmed (ddb_lower.py).
export async function handleDdbEscalate(req, env, fetchImpl = fetch, lower = false) {
  if (!originOk(req, env)) return json({ ok: false, error: 'origin not allowed' }, 403);
  if (req.method === 'OPTIONS') {
    return new Response(null, {
      status: 204,
      headers: {
        'access-control-allow-origin': '*',
        'access-control-allow-methods': 'POST, OPTIONS',
        'access-control-allow-headers': 'authorization, content-type',
        'cache-control': 'no-store',
      },
    });
  }
  if (req.method !== 'POST') return json({ ok: false, error: 'method not allowed' }, 405);
  const secret = lower ? env.CI_LIMITS_TOKEN : env.DDB_ESCALATE_TOKEN;
  const publicOk = !lower && env.DDB_PUBLIC_ORIGIN_OK === '1' && Boolean(req.headers.get('Origin'));
  if (!publicOk) {
    if (!secret) return json({ ok: false, error: lower ? 'lowering disabled' : 'escalation disabled' }, 503);
    if (!(await tokenOk(req.headers.get('Authorization'), secret))) {
      return json({ ok: false, error: 'unauthorized' }, 401);
    }
  }
  let body;
  try { body = await req.json(); } catch (e) { return json({ ok: false, error: 'invalid JSON body' }, 400); }
  const v = lower ? validateDdbLower(body) : validateDdbEscalate(body);
  if (!v.ok) return json({ ok: false, error: v.error }, v.status);
  if (!env.DDB_UPDATE_URL) {
    return json({ ok: false, error: 'dynamodb updater not configured' }, 501);
  }
  const res = await postUpdater(env, v.target, v.current, fetchImpl, v.table, lower ? 'lower' : '');
  let upstream = {};
  try { upstream = await res.json(); } catch (e) {}
  if (!res.ok) {
    return json({ ok: false, error: upstream.error || `updater failed (${res.status})` }, res.status);
  }
  if (env.RELAY) {
    try {
      const stub = env.RELAY.get(env.RELAY.idFromName('fleet'));
      await stub.fetch('https://relay.internal/internal/ddb-raised', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ target: v.target, at: Date.now(), ...(lower ? { lowered: true } : {}), ...(v.table ? { table: v.table } : {}) }),
      });
    } catch (e) {}
  }
  return json({ ok: true, actual: v.target, max: 700, read_capacity_units: v.target, write_capacity_units: v.target }, 200);
}

async function tokenOk(header, secret) {
  if (!secret || !header || !header.startsWith('Bearer ')) return false;
  const enc = new TextEncoder();
  const [a, b] = await Promise.all([
    crypto.subtle.digest('SHA-256', enc.encode(header.slice(7))),
    crypto.subtle.digest('SHA-256', enc.encode(secret)),
  ]);
  return crypto.subtle.timingSafeEqual(a, b);
}

function originOk(req, env) {
  const origin = req.headers.get('Origin');
  if (!origin) return true;
  return String(env.ALLOWED_ORIGINS || '').split(',').map(s => s.trim()).includes(origin);
}

// /ci-limits/<op>: the tollbooth page (request, confirm, status; allowed Origin only) and the
// orchestrator (poll, notified, result; Bearer CI_LIMITS_TOKEN). Off (503) until the token is set.
const CI_PAGE_OPS = { request: 'POST', confirm: 'POST', status: 'GET' };
const CI_ORCH_OPS = { poll: 'GET', notified: 'POST', result: 'POST' };

// `desk` picks the mailbox: 'ci-limits', or 'ddb-lower' for lowering a piece table (same steps, other fields).
export async function handleCiLimits(req, env, op, desk = 'ci-limits') {
  const cors = {
    'access-control-allow-origin': req.headers.get('Origin') || '*',
    'access-control-allow-methods': 'GET, POST, OPTIONS',
    'access-control-allow-headers': 'content-type',
  };
  const out = (obj, status = 200) => json(obj, status, cors);
  if (req.method === 'OPTIONS') return new Response(null, { status: 204, headers: { ...cors, 'cache-control': 'no-store' } });
  if (!env.CI_LIMITS_TOKEN) return out({ ok: false, error: desk === 'ddb-lower' ? 'lowering disabled' : 'ci limits disabled' }, 503);
  const page = op in CI_PAGE_OPS;
  if (!page && !(op in CI_ORCH_OPS)) return out({ ok: false, error: 'not found' }, 404);
  if (req.method !== (page ? CI_PAGE_OPS[op] : CI_ORCH_OPS[op])) return out({ ok: false, error: 'method not allowed' }, 405);
  if (page) {
    if (!req.headers.get('Origin') || !originOk(req, env)) return out({ ok: false, error: 'origin not allowed' }, 403);
  } else if (!(await tokenOk(req.headers.get('Authorization'), env.CI_LIMITS_TOKEN))) {
    return out({ ok: false, error: 'unauthorized' }, 401);
  }
  let input = {};
  if (req.method === 'POST') {
    try { input = await req.json(); } catch (e) { return out({ ok: false, error: 'invalid JSON body' }, 400); }
    if (!input || typeof input !== 'object') return out({ ok: false, error: 'invalid JSON body' }, 400);
  } else if (op === 'status') {
    input = { id: new URL(req.url).searchParams.get('id') || '' };
  }
  const stub = env.RELAY.get(env.RELAY.idFromName('fleet'));
  const res = await stub.fetch(`https://relay.internal/internal/${desk}/${op}`, {
    method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(input),
  });
  return out(await res.json(), res.status);
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    const upgrade = (req.headers.get('Upgrade') || '').toLowerCase() === 'websocket';
    if (url.pathname === '/health') return new Response('ok');
    if (url.pathname === '/ddb/escalate') return handleDdbEscalate(req, env);
    if (url.pathname === '/ddb/lower') return handleDdbEscalate(req, env, fetch, true);
    if (url.pathname.startsWith('/ci-limits/')) return handleCiLimits(req, env, url.pathname.slice('/ci-limits/'.length));
    if (url.pathname.startsWith('/ddb-lower/')) return handleCiLimits(req, env, url.pathname.slice('/ddb-lower/'.length), 'ddb-lower');
    if (url.pathname === '/node') {
      if (!upgrade) return new Response('WebSocket only', { status: 426 });
      if (!FEED_RE.test(url.searchParams.get('feed') || '')) return new Response('bad feed', { status: 400 });
      if (!(await tokenOk(req.headers.get('Authorization'), env.PULSE_TOKEN))) {
        return new Response('unauthorized', { status: 401 });
      }
    } else if (url.pathname === '/ws') {
      if (!upgrade) return new Response('WebSocket only', { status: 426 });
      if (!originOk(req, env)) return new Response('origin not allowed', { status: 403 });
    } else if (url.pathname === '/snapshot') {
      if (!env.SNAPSHOT_BASE) return json({ ok: false, error: 'snapshot disabled' }, 404);
      if (req.method !== 'GET') return json({ ok: false, error: 'method not allowed' }, 405);
      if (!originOk(req, env)) return new Response('origin not allowed', { status: 403 });
      if (!parseNames(url.searchParams.get('f'))) return json({ ok: false, error: 'bad file list' }, 400);
    } else if (url.pathname !== '/latest' && url.pathname !== '/stats') {
      return new Response('not found', { status: 404 });
    }
    const stub = env.RELAY.get(env.RELAY.idFromName('fleet'));
    return stub.fetch(req);
  },
};

export class Relay {
  constructor(ctx, env) {
    this.ctx = ctx;
    this.env = env;
    this.latest = new Map();   // feed -> newest pulse text (memory only)
    this.lastAt = new Map();   // feed -> ms of last accepted pulse
    this.files = new Map();    // name -> newest copy of a public status file (memory only; snapshot.js)
    this.flushedAt = Date.now();
    this.counts = Relay.zero();
    this.ddbByHost = new Map(); // host -> {ddb, ms}: newest ddb telemetry per node (memory only)
    this.auto = { decisions: 0, raises: 0, errors: 0, unconfigured: 0, skipped: {}, last: null,
                  last_raise: null, last_error: null, inflight: false,
                  state: { lastTarget: 0, lastRaiseAt: 0, backoffUntil: 0 },
                  tables: {} };   // the same state for every other piece table, by name (`state` is the default table's)
    this._autoLoaded = false;
  }

  // The raise state of one piece table: '' is the updater's default table.
  stateFor(table) {
    if (!table) return this.auto.state;
    if (!this.auto.tables[table]) this.auto.tables[table] = { lastTarget: 0, lastRaiseAt: 0, backoffUntil: 0 };
    return this.auto.tables[table];
  }

  async _loadAutoState() {
    if (this._autoLoaded) return;
    this._autoLoaded = true;
    if (!this.ctx || !this.ctx.storage || typeof this.ctx.storage.get !== 'function') return;
    try {
      const saved = await this.ctx.storage.get('auto:state');
      if (saved && typeof saved === 'object') {
        this.auto.state.lastTarget = Math.max(this.auto.state.lastTarget || 0, Number(saved.lastTarget) || 0);
        this.auto.state.lastRaiseAt = Math.max(this.auto.state.lastRaiseAt || 0, Number(saved.lastRaiseAt) || 0);
        this.auto.state.backoffUntil = Math.max(this.auto.state.backoffUntil || 0, Number(saved.backoffUntil) || 0);
      }
      const more = await this.ctx.storage.get('auto:tables');
      if (more && typeof more === 'object') {
        for (const [t, s] of Object.entries(more)) {
          if (!TABLE_RE.test(t) || !s || typeof s !== 'object') continue;
          const st = this.stateFor(t);
          for (const k of ['lastTarget', 'lastRaiseAt', 'backoffUntil']) st[k] = Math.max(st[k] || 0, Number(s[k]) || 0);
        }
      }
    } catch (e) {}
  }

  _saveAutoState() {
    if (!this.ctx || !this.ctx.storage || typeof this.ctx.storage.put !== 'function') return;
    const p = this.ctx.storage.put('auto:state', { ...this.auto.state }).catch(() => {});
    if (typeof this.ctx.waitUntil === 'function') this.ctx.waitUntil(p);
    if (Object.keys(this.auto.tables).length) {
      const q = this.ctx.storage.put('auto:tables', JSON.parse(JSON.stringify(this.auto.tables))).catch(() => {});
      if (typeof this.ctx.waitUntil === 'function') this.ctx.waitUntil(q);
    }
  }

  static zero() {
    return { pulses_in: 0, pulse_bytes_in: 0, delivered: 0, delivered_bytes: 0,
             dropped_rate: 0, dropped_size: 0, node_connects: 0,
             viewer_connects: 0, viewers_rejected: 0, peak_viewers: 0, snapshots: 0 };
  }

  viewers() { return this.ctx.getWebSockets('viewer'); }

  // Tell every open dashboard a table's new size, and keep it for pages opened later: with no job
  // running, their only other source is the idle watchdog's file, written every 10 minutes.
  async tellSize(table, actual, at) {
    const text = JSON.stringify({ ddb_set: { table: table || 'pisot-pieces', actual, at } });
    for (const v of this.viewers()) { try { v.send(text); } catch (e) {} }
    if (this.ctx.storage) await this.ctx.storage.put('ddb:size:' + (table || 'pisot-pieces'), text);
  }

  async fetch(req) {
    const url = new URL(req.url);
    const box = /^\/internal\/(ci-limits|ddb-lower)\/(.*)$/.exec(url.pathname);
    if (box && req.method === 'POST') {
      const [key, kind] = box[1] === 'ddb-lower' ? ['ddb:desk', 'lower'] : ['ci:desk', 'ci'];
      let input = {};
      try { input = await req.json(); } catch (e) {}
      const rec = (await this.ctx.storage.get(key)) || null;
      const r = ciStep(rec, box[2], input, Date.now(), undefined, kind);
      if (r.rec !== rec) await this.ctx.storage.put(key, r.rec);
      return json(r.body, r.status);
    }
    if (url.pathname === '/internal/ddb-raised' && req.method === 'POST') {
      await this._loadAutoState();
      try {
        const body = await req.json();
        const target = Number(body && body.target) || 0;
        const at = Number(body && body.at) || Date.now();
        const st = this.stateFor(body && typeof body.table === 'string' && TABLE_RE.test(body.table) ? body.table : '');
        if (body && body.lowered) {
          // Forget the last raise, or the relay would go on believing the table is still that big.
          st.lastTarget = 0;
          st.lastRaiseAt = 0;
          this._saveAutoState();
        } else if (target > 0) {
          st.lastTarget = Math.max(st.lastTarget || 0, target);
          st.lastRaiseAt = Math.max(st.lastRaiseAt || 0, at);
          this._saveAutoState();
        }
        if (target > 0) await this.tellSize(typeof body.table === 'string' && TABLE_RE.test(body.table) ? body.table : '', target, at);
      } catch (e) {}
      return json({ ok: true });
    }
    if (url.pathname === '/snapshot') {
      const { body, etag } = await buildSnapshot(this.files, parseNames(url.searchParams.get('f')), this.env.SNAPSHOT_BASE);
      this.counts.snapshots++;
      await this.flush(false);
      const headers = { 'content-type': 'application/json', 'access-control-allow-origin': '*', 'cache-control': 'no-cache', etag };
      return sameTag(req.headers.get('if-none-match'), etag) ? new Response(null, { status: 304, headers }) : new Response(body, { headers });
    }
    if (url.pathname === '/latest') {
      const feeds = {};
      for (const [k, v] of this.latest) feeds[k] = JSON.parse(v);
      return json({ feeds, viewers: this.viewers().length });
    }
    if (url.pathname === '/stats') {
      await this.flush(true);
      const days = await this.ctx.storage.list({ prefix: 'stats:', reverse: true, limit: 31 });
      const out = {};
      for (const [k, v] of days) out[k.slice(6)] = v;
      return json({ days: out, viewers_now: this.viewers().length,
                    nodes_now: this.ctx.getWebSockets('node').length,
                    ddb_auto: { on: autoSettings(this.env).on, ...this.auto, inflight: undefined } });
    }
    const pair = new WebSocketPair();
    const [client, server] = Object.values(pair);
    if (url.pathname === '/node') {
      const feed = url.searchParams.get('feed');
      for (const old of this.ctx.getWebSockets('feed:' + feed)) {
        try { old.close(4000, 'replaced by a newer connection'); } catch (e) {}
      }
      this.ctx.acceptWebSocket(server, ['node', 'feed:' + feed]);
      server.serializeAttachment({ role: 'node', feed });
      this.counts.node_connects++;
    } else {
      const max = parseInt(this.env.MAX_VIEWERS || '100', 10);
      if (this.viewers().length >= max) {
        this.counts.viewers_rejected++;
        return new Response('too many viewers', { status: 503 });
      }
      this.ctx.acceptWebSocket(server, ['viewer']);
      server.serializeAttachment({ role: 'viewer' });
      this.counts.viewer_connects++;
      if (this.env.SNAPSHOT_BASE) { try { server.send('{"snapshot":true}'); } catch (e) {} }   // the page may use GET /snapshot
      for (const text of this.latest.values()) {
        try { server.send(text); this.counts.delivered++; this.counts.delivered_bytes += text.length; } catch (e) {}
      }
      for (const text of (await this.ctx.storage.list({ prefix: 'ddb:size:' })).values()) { try { server.send(text); } catch (e) {} }
      this.counts.peak_viewers = Math.max(this.counts.peak_viewers, this.viewers().length);
    }
    await this.flush(false);
    return new Response(null, { status: 101, webSocket: client });
  }

  async webSocketMessage(ws, message) {
    const att = ws.deserializeAttachment() || {};
    if (att.role !== 'node') return;   // dashboards are read-only
    const text = typeof message === 'string' ? message : new TextDecoder().decode(message);
    if (text.length > MAX_PULSE_BYTES) { this.counts.dropped_size++; return; }
    const now = Date.now();
    if (now - (this.lastAt.get(att.feed) || 0) < MIN_GAP_MS) { this.counts.dropped_rate++; return; }
    let pulse;
    try { pulse = JSON.parse(text); } catch (e) { this.counts.dropped_size++; return; }
    if (!pulse || typeof pulse !== 'object') return;
    pulse.feed = att.feed;               // the authenticated feed, not the claimed one
    pulse.relay_ms = now;
    const out = JSON.stringify(pulse);
    this.lastAt.set(att.feed, now);
    this.latest.set(att.feed, out);
    this.counts.pulses_in++;
    this.counts.pulse_bytes_in += text.length;
    if (pulse.ddb && typeof pulse.ddb === 'object' && !Array.isArray(pulse.ddb)) {
      await this._loadAutoState();
      this.ddbByHost.set(String(pulse.host || att.feed), { ddb: pulse.ddb, ms: now });
      this.maybeRaise(now);
    }
    for (const v of this.viewers()) {
      try { v.send(out); this.counts.delivered++; this.counts.delivered_bytes += out.length; } catch (e) {}
    }
    await this.flush(false);
  }

  // Off unless DDB_AUTO_RAISE=1. Decides from the pulses already held (see autoraise.js) and, when the
  // table is too small for the demand, asks the updater for the rung. Never blocks the pulse path.
  maybeRaise(now) {
    const cfg = autoSettings(this.env);
    if (!cfg.on || this.auto.inflight) return;
    for (const [k, v] of this.ddbByHost) if (now - v.ms > 600000) this.ddbByHost.delete(k);
    // One decision per piece table: each node's pulse says which table its figures are about (`ddb.table`;
    // none means the updater's default table, as before).
    const groups = new Map();
    for (const [host, v] of this.ddbByHost) {
      const t = v.ddb && typeof v.ddb.table === 'string' && TABLE_RE.test(v.ddb.table) ? v.ddb.table : '';
      if (!groups.has(t)) groups.set(t, new Map());
      groups.get(t).set(host, v);
    }
    for (const [table, byHost] of groups) {
      if (this.auto.inflight) return;
      this._maybeRaiseTable(now, cfg, table, byHost);
    }
  }

  _maybeRaiseTable(now, cfg, table, byHost) {
    const st = this.stateFor(table);
    const d = autoDecide(byHost, now, cfg, st);
    if (table) d.table = table;
    this.auto.decisions++;
    this.auto.last = { ...d, at: now };
    if (d.action !== 'raise') {
      this.auto.skipped[d.reason] = (this.auto.skipped[d.reason] || 0) + 1;
      return;
    }
    if (!this.env.DDB_UPDATE_URL) {
      this.auto.unconfigured++;
      st.backoffUntil = now + BACKOFF_MS;
      this._saveAutoState();
      return;
    }
    this.auto.inflight = true;
    const job = postUpdater(this.env, d.target, d.cap, fetch, table)
      .then(res => {
        if (!res.ok) throw new Error(`updater failed (${res.status})`);
        this.auto.raises++;
        st.lastTarget = d.target;
        st.lastRaiseAt = Date.now();
        this.auto.last_raise = { from: d.cap, to: d.target, demand: d.demand, paced: d.paced,
                                 nodes: d.nodes, reason: d.reason, at: Date.now(), ...(table ? { table } : {}) };
        this._saveAutoState();
        return this.tellSize(table, d.target, st.lastRaiseAt).catch(() => {});
      })
      .catch(e => {
        this.auto.errors++;
        this.auto.last_error = { error: String(e && e.message || e), at: Date.now() };
        st.backoffUntil = Date.now() + BACKOFF_MS;
        this._saveAutoState();
      })
      .finally(() => { this.auto.inflight = false; });
    if (this.ctx && typeof this.ctx.waitUntil === 'function') {
      this.ctx.waitUntil(job);
    }
  }

  async webSocketClose(ws, code, reason) {
    try { ws.close(code, reason); } catch (e) {}
  }

  async webSocketError(ws) {
    try { ws.close(1011, 'error'); } catch (e) {}
  }

  // Add in-memory counters into today's stored totals, at most once a minute.
  async flush(force) {
    const now = Date.now();
    if (!force && now - this.flushedAt < FLUSH_MS) return;
    this.flushedAt = now;
    const key = 'stats:' + new Date(now).toISOString().slice(0, 10);
    const day = (await this.ctx.storage.get(key)) || Relay.zero();
    for (const [k, v] of Object.entries(this.counts)) {
      day[k] = k === 'peak_viewers' ? Math.max(day[k] || 0, v) : (day[k] || 0) + v;
    }
    await this.ctx.storage.put(key, day);
    this.counts = Relay.zero();
    this.counts.peak_viewers = this.viewers().length;
  }
}
