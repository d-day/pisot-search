// "Ask Fable": the pure parts of the relay's POST /ask route (index.js holds the plumbing).
// Off unless ASK_ENABLED is "1" and the key, the token and both prices are set. No I/O in here, so test_ask.mjs
// can run every rule offline: input checks, cost, the weekly budget and the stream's usage counter.

export const MAX_QUESTION = 1000;      // characters
export const MAX_CONTEXT = 4000;       // characters of counted facts the dashboard attaches
export const MIN_ASK_GAP_MS = 3000;    // one question every 3 s, across all viewers
export const API_URL = 'https://api.anthropic.com/v1/messages';

const SYSTEM = 'You answer one question from the project owner, who is looking at a cell of a coverage grid in a pure-mathematics ' +
  'search for Pisot polynomials of trace -2 (the smallest known degree is 38). You are given the counted facts for the cell. ' +
  'Answer in plain English in at most 200 words. Use only the facts given and general mathematics. Never say anything is proven or ruled ' +
  'out beyond `row_certified`; a survivor whose status is not EMPTY is undecided. If the facts cannot answer the question, say what is missing.';

/** Monday 00:00 UTC of the week holding `ms`. */
export function weekStartMs(ms) {
  const d = new Date(ms);
  const day = (d.getUTCDay() + 6) % 7;                       // Monday = 0
  return Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate() - day);
}

const num = (v) => { const n = parseFloat(v); return Number.isFinite(n) ? n : 0; };

/** USD per million tokens, or null while a required price is missing (the cap could not be kept). */
export function pricesFrom(env) {
  const pin = num(env.ASK_PRICE_IN), pout = num(env.ASK_PRICE_OUT);
  if (pin <= 0 || pout <= 0) return null;
  return { in: pin, out: pout,
           cache_read: env.ASK_PRICE_CACHE_READ ? num(env.ASK_PRICE_CACHE_READ) : pin * 0.1,
           cache_write: env.ASK_PRICE_CACHE_WRITE ? num(env.ASK_PRICE_CACHE_WRITE) : pin * 1.25 };
}

/** {ok:true, ...settings} or {ok:false, why}. `why` names what is missing, never a value. */
export function askConfig(env) {
  if (env.ASK_ENABLED !== '1') return { ok: false, why: 'ask is off' };
  const missing = [];
  if (!env.ANTHROPIC_API_KEY) missing.push('ANTHROPIC_API_KEY');
  if (!env.ASK_TOKEN) missing.push('ASK_TOKEN');
  const prices = pricesFrom(env);
  if (!prices) missing.push('ASK_PRICE_IN and ASK_PRICE_OUT');
  if (missing.length) return { ok: false, why: 'ask is not set up: ' + missing.join(', ') };
  const cap = num(env.ASK_WEEKLY_CAP_USD) || 10;
  return { ok: true, prices, cap, hardStop: cap * (num(env.ASK_HARD_STOP_FRAC) || 0.95),
           model: env.ASK_MODEL || 'claude-fable-5-2', maxTokens: Math.min(1500, Math.max(50, Math.floor(num(env.ASK_MAX_TOKENS) || 700))) };
}

/** Check a request body. Returns {question, context, cell} or {error}. */
export function parseAsk(body) {
  if (!body || typeof body !== 'object') return { error: 'send a JSON object' };
  const q = typeof body.question === 'string' ? body.question.trim() : '';
  if (!q) return { error: 'question is empty' };
  if (q.length > MAX_QUESTION) return { error: `question is over ${MAX_QUESTION} characters` };
  let context = '';
  if (body.context != null) {
    context = typeof body.context === 'string' ? body.context : JSON.stringify(body.context);
    if (context.length > MAX_CONTEXT) return { error: `context is over ${MAX_CONTEXT} characters` };
  }
  let cell = null;
  if (body.cell != null) {
    const t = Number(body.cell.t), L = Number(body.cell.L);
    if (!Number.isInteger(t) || !Number.isInteger(L) || t < 1 || t > 40 || L < 1 || L > 40) return { error: 'cell must be {t, L} integers' };
    cell = { t, L };
  }
  return { question: q, context, cell };
}

/** The body sent to the Messages API. The system prompt is cache-marked, so repeated questions read it cheaply. */
export function buildRequest(cfg, parsed) {
  const head = parsed.cell ? `Cell t=${parsed.cell.t}, L=${parsed.cell.L}.\n` : '';
  const facts = parsed.context ? `Counted facts:\n${parsed.context}\n\n` : '';
  return { model: cfg.model, max_tokens: cfg.maxTokens, stream: true,
           system: [{ type: 'text', text: SYSTEM, cache_control: { type: 'ephemeral' } }],
           messages: [{ role: 'user', content: `${head}${facts}Question: ${parsed.question}` }] };
}

/** Dollars for one response's usage block. */
export function costUsd(usage, p) {
  return ((usage.input_tokens || 0) * p.in + (usage.output_tokens || 0) * p.out +
          (usage.cache_read_input_tokens || 0) * p.cache_read + (usage.cache_creation_input_tokens || 0) * p.cache_write) / 1e6;
}

/** The most a call can cost: the request at one token per 3 characters, all uncached, plus a full reply. */
export function worstCaseUsd(requestChars, maxTokens, p) {
  return (requestChars / 3 * p.in + maxTokens * p.out) / 1e6;
}

/** state = {spent, reserved, calls} for this week. Reserved money counts as spent until the call settles. */
export function planBudget(state, cfg, worst) {
  const used = (state.spent || 0) + (state.reserved || 0);
  if (used + worst > cfg.hardStop) {
    return { allow: false, reason: 'weekly ask budget used', spent: state.spent || 0, cap: cfg.cap };
  }
  return { allow: true };
}

/** Reads the Messages API stream as it passes by and keeps its usage numbers. Never touches the bytes. */
export class UsageTap {
  constructor() { this.buf = ''; this.usage = {}; this.sawEnd = false; this.dec = new TextDecoder(); }
  push(bytes) {
    this.buf += this.dec.decode(bytes, { stream: true });
    let i;
    while ((i = this.buf.indexOf('\n')) >= 0) {
      const line = this.buf.slice(0, i).trim();
      this.buf = this.buf.slice(i + 1);
      if (!line.startsWith('data:')) continue;
      let ev;
      try { ev = JSON.parse(line.slice(5)); } catch (e) { continue; }
      if (ev.type === 'message_start' && ev.message && ev.message.usage) Object.assign(this.usage, ev.message.usage);
      else if (ev.type === 'message_delta' && ev.usage) Object.assign(this.usage, ev.usage);
      else if (ev.type === 'message_stop') this.sawEnd = true;
    }
  }
  /** Real cost once the stream ended cleanly; null if it did not (the caller then charges the worst case). */
  finalUsd(p) { return this.sawEnd ? costUsd(this.usage, p) : null; }
}
