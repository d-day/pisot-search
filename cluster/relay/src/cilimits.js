// Mailbox for a change asked for on a public page and confirmed by a Bark tap: the CI run-time lines
// (docs/CI_LIMITS.md) and lowering a DynamoDB piece table from the dashboard (README.md). One record per kind.
// The relay only holds one request and passes messages; it never applies anything and never
// decides whether a token is right. The orchestrator does that (cluster/orchestrator/ci_limits.py),
// so a hijacked relay can at worst make the orchestrator ignore or refuse a request.
//
// States: new -> notified (phone buzzed) -> confirming (page sent the token) -> applied | refused.
// `expired` is derived when `exp` has passed; nothing else changes it.

export const MIN = 60;                 // seconds, the same range as checks/ci_run_time.py LIMIT_RANGE
export const MAX = 1800;
export const REQUEST_GAP_MS = 20_000;  // a new request while one is open waits this long
export const MAX_TRIES = 5;            // token submissions per request
const TOKEN_RE = /^[A-Za-z0-9_-]{16,64}$/;

export function validLine(v) {
  return Number.isInteger(v) && v >= MIN && v <= MAX;
}

// What each kind of request carries: check(input) returns {fields} or {error}.
export const KINDS = {
  ci: {
    keys: ['pr', 'full'],
    check: i => (validLine(i.pr) && validLine(i.full) ? { fields: { pr: i.pr, full: i.full } }
      : { error: `each line must be a whole number of seconds, ${MIN} to ${MAX}` }),
  },
  lower: {
    keys: ['table', 'target', 'current'],
    check: i => {
      if (typeof i.table !== 'string' || !/^[A-Za-z0-9._-]{3,255}$/.test(i.table)) return { error: 'table must be a table name' };
      if (i.target !== 25 && i.target !== 100) return { error: 'a lowering must go to 25 or 100' };
      if (!Number.isInteger(i.current) || i.current <= i.target || i.current > 700) return { error: 'target must be below current' };
      return { fields: { table: i.table, target: i.target, current: i.current } };
    },
  },
};
const pick = (rec, kind) => Object.fromEntries(KINDS[kind].keys.map(k => [k, rec[k]]));

export function newId() {
  const b = new Uint8Array(8);
  crypto.getRandomValues(b);
  return [...b].map(x => x.toString(16).padStart(2, '0')).join('');
}

export function view(rec, now, kind = 'ci') {
  if (!rec) return { state: 'none' };
  let state = rec.state;
  if ((state === 'notified' || state === 'confirming') && now > rec.exp) state = 'expired';
  const out = { id: rec.id, state, ...pick(rec, kind) };
  if (rec.error) out.error = rec.error;
  if (rec.exp) out.exp = rec.exp;
  return out;
}

// One step of the mailbox. `rec` is the stored record (or null); returns {rec, status, body}.
export function step(rec, op, input, now, makeId = newId, kind = 'ci') {
  const say = (status, body, next = rec) => ({ rec: next, status, body });
  if (op === 'request') {
    const { fields, error } = KINDS[kind].check(input);
    if (error) return say(400, { ok: false, error });
    const open = rec && ['new', 'notified', 'confirming'].includes(rec.state) && !(rec.exp && now > rec.exp);
    if (rec && now - rec.at < REQUEST_GAP_MS && open) {
      return say(429, { ok: false, error: 'a request was just sent; wait 20 seconds' });
    }
    const next = { id: makeId(), ...fields, at: now, state: 'new', tries: 0 };
    return say(200, { ok: true, id: next.id, state: 'new' }, next);
  }
  if (op === 'status') {
    if (!rec || rec.id !== input.id) return say(200, { state: 'none' });
    return say(200, view(rec, now, kind));
  }
  if (op === 'confirm') {
    if (!rec || rec.id !== input.id) return say(404, { ok: false, error: 'no such request' });
    if (!TOKEN_RE.test(String(input.token || ''))) return say(400, { ok: false, error: 'bad token' });
    if (rec.state !== 'notified') return say(409, { ok: false, state: view(rec, now).state });
    if (now > rec.exp) return say(410, { ok: false, state: 'expired' });
    if (rec.tries >= MAX_TRIES) return say(429, { ok: false, error: 'too many tries' });
    const { error, ...kept } = rec;
    const next = { ...kept, state: 'confirming', token: input.token, tries: rec.tries + 1 };
    return say(200, { ok: true, state: 'confirming' }, next);
  }
  if (op === 'poll') {                   // orchestrator only
    if (!rec) return say(200, {});
    if (rec.state === 'new') return say(200, { id: rec.id, state: 'new', ...pick(rec, kind) });
    if (rec.state === 'confirming') {
      return say(200, { id: rec.id, state: 'confirming', ...pick(rec, kind), token: rec.token });
    }
    return say(200, {});
  }
  if (op === 'notified') {               // orchestrator only: the phone has been told
    if (!rec || rec.id !== input.id || rec.state !== 'new' || !Number.isFinite(input.exp)) {
      return say(409, { ok: false });
    }
    return say(200, { ok: true }, { ...rec, state: 'notified', exp: input.exp });
  }
  if (op === 'result') {                 // orchestrator only: applied, refused, or a wrong token
    if (!rec || rec.id !== input.id || rec.state !== 'confirming') return say(409, { ok: false });
    const { token, ...rest } = rec;      // the token is never kept past the answer
    if (input.ok) return say(200, { ok: true }, { ...rest, state: 'applied', done: now });
    const state = input.retry && rec.tries < MAX_TRIES ? 'notified' : 'refused';
    const why = typeof input.error === 'string' && input.error ? { error: input.error.slice(0, 300) } : {};
    return say(200, { ok: true }, { ...rest, ...why, state, done: now });
  }
  return say(404, { ok: false, error: 'unknown operation' });
}
