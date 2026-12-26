// Pulse relay: nodes push a ~1.7 KB status pulse every second over one
// WebSocket each; dashboards hold a read-only WebSocket and get every pulse
// pushed to them. One Durable Object ("fleet") holds the newest pulse per
// feed in memory and fans out. Nothing is stored per pulse; usage counters
// are saved at most once a minute (GET /stats).
//
//   GET /node?feed=<id>   WebSocket, nodes only: Authorization: Bearer <PULSE_TOKEN>
//   GET /ws               WebSocket, read-only, for dashboards
//   GET /latest           newest pulse per feed (JSON)
//   GET /stats            usage counters per UTC day (JSON)
//   GET /health           "ok"
//   POST /ask             "Ask Fable": one question about a cell, streamed back. Off unless ASK_ENABLED=1 and the
//                         secrets are set; Authorization: Bearer <ASK_TOKEN>; weekly dollar cap (src/ask.js)
//
// Free plan budget (4 nodes at 1/s): incoming WebSocket messages bill at
// 20:1, so ~17k of 100k requests/day; one always-awake object uses ~10.8k
// of 13k GB-s/day. Outgoing messages and bandwidth are free. Over a free
// limit, calls fail until 00:00 UTC; nothing is billed.

import { API_URL, MIN_ASK_GAP_MS, UsageTap, askConfig, buildRequest, parseAsk, planBudget, weekStartMs,
         worstCaseUsd } from './ask.js';

const FEED_RE = /^[A-Za-z0-9_.-]{1,64}$/;
const MAX_PULSE_BYTES = 16 * 1024;
const MIN_GAP_MS = 250;           // per feed: drop pulses faster than 4/s
const FLUSH_MS = 60 * 1000;       // persist counters at most once a minute

const json = (obj, status = 200) => new Response(JSON.stringify(obj), {
  status,
  headers: { 'content-type': 'application/json', 'access-control-allow-origin': '*',
             'cache-control': 'no-store' },
});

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

// /ask answers only to a listed browser origin (or no Origin at all, for curl), and says exactly which one.
function askHeaders(req, env, extra = {}) {
  const origin = req.headers.get('Origin');
  const h = { 'cache-control': 'no-store', vary: 'Origin', ...extra };
  if (origin && originOk(req, env)) {
    h['access-control-allow-origin'] = origin;
    h['access-control-expose-headers'] = 'x-ask-spent-usd, x-ask-cap-usd';
  }
  return h;
}
const askJson = (req, env, obj, status) => new Response(JSON.stringify(obj), {
  status, headers: askHeaders(req, env, { 'content-type': 'application/json' }) });

async function askGate(req, env) {
  if (req.method === 'OPTIONS') {
    if (!originOk(req, env)) return new Response(null, { status: 403 });
    return new Response(null, { status: 204, headers: askHeaders(req, env, {
      'access-control-allow-methods': 'POST', 'access-control-allow-headers': 'authorization, content-type',
      'access-control-max-age': '600' }) });
  }
  if (req.method !== 'POST') return askJson(req, env, { error: 'POST only' }, 405);
  if (!originOk(req, env)) return askJson(req, env, { error: 'origin not allowed' }, 403);
  const cfg = askConfig(env);
  if (!cfg.ok) return askJson(req, env, { error: cfg.why }, 503);
  if (!(await tokenOk(req.headers.get('Authorization'), env.ASK_TOKEN))) return askJson(req, env, { error: 'unauthorized' }, 401);
  return null;                                   // allowed: the Durable Object takes it from here
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    const upgrade = (req.headers.get('Upgrade') || '').toLowerCase() === 'websocket';
    if (url.pathname === '/health') return new Response('ok');
    if (url.pathname === '/ask') {
      const refused = await askGate(req, env);
      if (refused) return refused;
      return env.RELAY.get(env.RELAY.idFromName('fleet')).fetch(req);
    }
    if (url.pathname === '/node') {
      if (!upgrade) return new Response('WebSocket only', { status: 426 });
      if (!FEED_RE.test(url.searchParams.get('feed') || '')) return new Response('bad feed', { status: 400 });
      if (!(await tokenOk(req.headers.get('Authorization'), env.PULSE_TOKEN))) {
        return new Response('unauthorized', { status: 401 });
      }
    } else if (url.pathname === '/ws') {
      if (!upgrade) return new Response('WebSocket only', { status: 426 });
      if (!originOk(req, env)) return new Response('origin not allowed', { status: 403 });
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
    this.flushedAt = Date.now();
    this.counts = Relay.zero();
  }

  static zero() {
    return { pulses_in: 0, pulse_bytes_in: 0, delivered: 0, delivered_bytes: 0,
             dropped_rate: 0, dropped_size: 0, node_connects: 0,
             viewer_connects: 0, viewers_rejected: 0, peak_viewers: 0 };
  }

  viewers() { return this.ctx.getWebSockets('viewer'); }

  // One question to the Messages API, streamed to the browser. The weekly budget lives in this object's storage:
  // the worst-case cost is reserved before the call and settled with the real usage when the stream ends.
  // A dropped connection is charged the worst case, so a cap can only be missed on the safe side.
  async ask(req) {
    const cfg = askConfig(this.env);
    if (!cfg.ok) return askJson(req, this.env, { error: cfg.why }, 503);
    let body;
    try { body = await req.json(); } catch (e) { return askJson(req, this.env, { error: 'send JSON' }, 400); }
    const parsed = parseAsk(body);
    if (parsed.error) return askJson(req, this.env, { error: parsed.error }, 400);
    const now = Date.now();
    if (now - (this.lastAskAt || 0) < MIN_ASK_GAP_MS) return askJson(req, this.env, { error: 'one question every few seconds' }, 429);
    const key = 'ask:' + new Date(weekStartMs(now)).toISOString().slice(0, 10);
    const state = (await this.ctx.storage.get(key)) || { spent: 0, reserved: 0, calls: 0 };
    const upstreamBody = JSON.stringify(buildRequest(cfg, parsed));
    const worst = worstCaseUsd(upstreamBody.length, cfg.maxTokens, cfg.prices);
    const plan = planBudget(state, cfg, worst);
    if (!plan.allow) return askJson(req, this.env, { error: plan.reason, spent_usd: +state.spent.toFixed(4), cap_usd: cfg.cap }, 402);
    this.lastAskAt = now;
    state.reserved += worst;
    await this.ctx.storage.put(key, state);
    // Move `usd` out of the reservation and into spend. Done once per call.
    let settled = false;
    const settle = async (usd, ok) => {
      if (settled) return;
      settled = true;
      const cur = (await this.ctx.storage.get(key)) || { spent: 0, reserved: 0, calls: 0 };
      cur.reserved = Math.max(0, cur.reserved - worst);
      cur.spent += usd;
      if (ok) cur.calls += 1;
      await this.ctx.storage.put(key, cur);
    };
    let upstream;
    try {
      upstream = await fetch(API_URL, { method: 'POST', body: upstreamBody, headers: {
        'content-type': 'application/json', 'x-api-key': this.env.ANTHROPIC_API_KEY, 'anthropic-version': '2023-06-01' } });
    } catch (e) {
      await settle(0, false);
      return askJson(req, this.env, { error: 'could not reach the API' }, 502);
    }
    if (!upstream.ok || !upstream.body) {
      await settle(0, false);
      return askJson(req, this.env, { error: `the API answered ${upstream.status}` }, 502);   // never forwards its text
    }
    const tap = new UsageTap();
    const reader = upstream.body.getReader();
    const out = new ReadableStream({
      async pull(ctrl) {
        let done, value;
        try { ({ done, value } = await reader.read()); }
        catch (e) { await settle(worst, false); ctrl.error(e); return; }   // a broken stream is charged the worst case
        if (done) { await settle(tap.finalUsd(cfg.prices) ?? worst, tap.sawEnd); ctrl.close(); return; }
        tap.push(value);
        ctrl.enqueue(value);
      },
      async cancel() { try { await reader.cancel(); } catch (e) {} await settle(worst, false); },
    });
    return new Response(out, { status: 200, headers: askHeaders(req, this.env, {
      'content-type': 'text/event-stream', 'x-ask-spent-usd': state.spent.toFixed(4), 'x-ask-cap-usd': String(cfg.cap) }) });
  }

  async fetch(req) {
    const url = new URL(req.url);
    if (url.pathname === '/ask') return this.ask(req);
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
                    nodes_now: this.ctx.getWebSockets('node').length });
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
      for (const text of this.latest.values()) {
        try { server.send(text); this.counts.delivered++; this.counts.delivered_bytes += text.length; } catch (e) {}
      }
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
    for (const v of this.viewers()) {
      try { v.send(out); this.counts.delivered++; this.counts.delivered_bytes += out.length; } catch (e) {}
    }
    await this.flush(false);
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
