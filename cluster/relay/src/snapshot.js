// GET /snapshot?f=status_jobs.json,status_fleet.json: the dashboard's public status files in one compressed reply,
// so a page load is one request to a nearby Cloudflare server instead of 17 to the bucket.
//
// Off unless SNAPSHOT_BASE (the bucket's public URL, ending in /) is set. Read on demand: no viewer, no reads.
// Reply: {"at": ms, "files": {name: document, or null when the bucket has no such file}}. A file that could not be
// read is left out, and the page asks the bucket for it.

export const NAME_RE = /^status_[A-Za-z0-9_.-]{1,80}\.json$/;
export const MAX_FILES = 40;            // a free Worker may make 50 requests per call
export const FRESH_MS = 2000;           // viewers within this time share one read
const FILE_MS = 1500;                   // a slower file is left out
const KEEP = 80;                        // files held in memory

// The asked-for names, or null when the list is not acceptable.
export function parseNames(raw) {
  const names = [...new Set(String(raw || '').split(','))];
  return names.length <= MAX_FILES && names.every(n => NAME_RE.test(n)) ? names.sort() : null;
}

async function read(name, base, old, fetchImpl) {
  const headers = old && old.etag && old.text !== 'null' ? { 'if-none-match': old.etag } : {};
  const res = await fetchImpl(base + name, { headers, signal: AbortSignal.timeout(FILE_MS) });
  if (res.status === 304 && old) return { text: old.text, etag: old.etag };
  if (res.status === 403 || res.status === 404) return { text: 'null', etag: 'none' };   // the bucket says 403 for "no such file"
  if (!res.ok) throw new Error('status ' + res.status);
  const text = await res.text();
  JSON.parse(text);                     // one broken file must not break the whole reply
  return { text, etag: res.headers.get('etag') || String(text.length) };
}

// `cache`: Map name -> {at, text, etag, job}, kept by the Durable Object.
export async function build(cache, names, base, fetchImpl = fetch, now = Date.now) {
  await Promise.all(names.map(async name => {
    const old = cache.get(name);
    if (old && old.job) return old.job;
    if (old && now() - old.at < FRESH_MS) return;
    const entry = { ...(old || { at: 0 }) };
    entry.job = read(name, base, old, fetchImpl)
      .then(got => { cache.delete(name); cache.set(name, { ...got, at: now() }); })
      .catch(() => { cache.delete(name); });
    cache.set(name, entry);
    await entry.job;
  }));
  const have = names.filter(n => cache.has(n) && cache.get(n).text !== undefined).map(n => [n, cache.get(n)]);
  const body = `{"at":${now()},"files":{${have.map(([n, e]) => `${JSON.stringify(n)}:${e.text}`).join(',')}}}`;
  const etag = `"${have.map(([n, e]) => n + e.etag.replace(/[^A-Za-z0-9]/g, '')).join('-')}"`;
  while (cache.size > KEEP) cache.delete(cache.keys().next().value);
  return { body, etag: await short(etag), count: have.length };
}

async function short(text) {
  const d = new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text)));
  return '"' + [...d.slice(0, 12)].map(b => b.toString(16).padStart(2, '0')).join('') + '"';
}

// Cloudflare marks the tag weak (W/) when it compresses the reply.
export const sameTag = (header, etag) => String(header || '').split(',').some(t => t.trim().replace(/^W\//, '') === etag);
