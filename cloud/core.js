// The sync contract, written ONCE. The Cloudflare Worker, the in-memory test server and any future host all run this code
// over a small storage interface, so the phone app and the laptop worker never care which host is behind the URL.
//   POST /v1/push  {records:[{id,kind,v,updated_at,iv,ct,deleted?}]} -> {ok, accepted:[ids], stale:[ids], cursor}
//   GET  /v1/pull?since=<cursor>&limit=<n>                          -> {records:[...], cursor, more}
//   GET  /v1/meta -> {salt, iterations, check} or 404;  PUT /v1/meta {salt, iterations, check:{iv,ct}} -> set ONCE (409 if it exists)
// The salt is not a secret: it lets the phone and the laptop derive the same key from the passphrase. `check` is a known
// text encrypted with that key: a device that cannot decrypt it has the wrong passphrase.
// Only ciphertext is stored. Last write wins per id by updated_at. Nothing expires: a device that was away for
// a month pulls with its old cursor and gets everything it missed, oldest first.
export const KINDS = ["journal", "day", "snapshot", "profile", "feedback", "do", "command", "result"];
export const META = { minIterations: 100000, maxIterations: 5000000 };
export const LIMITS = { record: 64 * 1024, batch: 100, page: 200 };
const ID_RE = /^[A-Za-z0-9._-]{1,64}$/;
const B64_RE = /^[A-Za-z0-9+/]+={0,2}$/;
const HEADERS = {
  "content-type": "application/json",
  "cache-control": "no-store",
  "content-security-policy": "default-src 'none'",
  "x-content-type-options": "nosniff",
};
const reply = (status, obj) => new Response(JSON.stringify(obj), { status, headers: HEADERS });

export function sameToken(a, b) {
  // no early exit on the first wrong character
  let diff = a.length ^ b.length;
  for (let i = 0; i < Math.max(a.length, b.length); i++) diff |= (a.charCodeAt(i) || 0) ^ (b.charCodeAt(i) || 0);
  return diff === 0;
}

export function validRecord(r) {
  if (!r || typeof r !== "object") return "bad record";
  if (!ID_RE.test(r.id || "")) return "bad id";
  if (!KINDS.includes(r.kind)) return "bad kind";
  if (!Number.isInteger(r.v) || r.v < 1 || r.v > 1000) return "bad version";
  if (!Number.isInteger(r.updated_at) || r.updated_at < 0) return "bad time";
  if (r.deleted === true) return r.iv === "" && r.ct === "" ? "" : "a deletion carries no data";
  // iv and ct must be base64 (12-byte iv): a plaintext journal cannot be pushed in their place by mistake
  if (typeof r.iv !== "string" || !B64_RE.test(r.iv) || r.iv.length !== 16) return "bad iv";
  if (typeof r.ct !== "string" || !B64_RE.test(r.ct) || r.ct.length < 24) return "bad ciphertext";
  if (JSON.stringify(r).length > LIMITS.record) return "record too large";
  return "";
}

// store: put(ns, rec) -> {accepted, seq}; since(ns, seq, limit) -> rows ordered by seq; head(ns) -> highest seq
// rate:  allow(key) -> bool
export async function handle(request, { store, token, ns = "owner", rate }) {
  const url = new URL(request.url);
  if (!url.pathname.startsWith("/v1/")) return reply(404, { error: "not found" });
  const auth = request.headers.get("authorization") || "";
  if (!token || !auth.startsWith("Bearer ") || !sameToken(auth.slice(7), token))
    return reply(401, { error: "unauthorized" });
  if (rate && !rate.allow(ns)) return reply(429, { error: "slow down" });

  if (url.pathname === "/v1/push" && request.method === "POST") {
    const text = await request.text();
    if (text.length > LIMITS.record * LIMITS.batch) return reply(413, { error: "too large" });
    let m;
    try {
      m = JSON.parse(text);
    } catch {
      return reply(400, { error: "bad json" });
    }
    const recs = m && m.records;
    if (!Array.isArray(recs) || recs.length === 0 || recs.length > LIMITS.batch)
      return reply(400, { error: "bad batch" });
    for (const r of recs) {
      const why = validRecord(r);
      if (why) return reply(400, { error: why });
    }
    const accepted = [],
      stale = [];
    for (const r of recs) (await store.put(ns, r)).accepted ? accepted.push(r.id) : stale.push(r.id);
    return reply(200, { ok: true, accepted, stale, cursor: await store.head(ns) });
  }
  if (url.pathname === "/v1/pull" && request.method === "GET") {
    const since = Number(url.searchParams.get("since") || 0);
    const limit = Math.min(Number(url.searchParams.get("limit") || LIMITS.page), LIMITS.page);
    if (!Number.isInteger(since) || since < 0 || !Number.isInteger(limit) || limit < 1)
      return reply(400, { error: "bad cursor" });
    const rows = await store.since(ns, since, limit + 1);
    const more = rows.length > limit,
      page = rows.slice(0, limit);
    return reply(200, {
      records: page.map(({ seq, ...r }) => r),
      cursor: page.length ? page[page.length - 1].seq : since,
      more,
    });
  }
  if (url.pathname === "/v1/meta" && request.method === "GET") {
    const m = await store.getMeta(ns);
    return m ? reply(200, m) : reply(404, { error: "not set" });
  }
  if (url.pathname === "/v1/meta" && request.method === "PUT") {
    let m;
    try {
      m = JSON.parse(await request.text());
    } catch {
      return reply(400, { error: "bad json" });
    }
    if (
      !m ||
      typeof m.salt !== "string" ||
      !B64_RE.test(m.salt) ||
      m.salt.length !== 24 ||
      !Number.isInteger(m.iterations) ||
      m.iterations < META.minIterations ||
      m.iterations > META.maxIterations
    )
      return reply(400, { error: "bad meta" });
    const ck = m.check;
    if (
      !ck ||
      typeof ck.iv !== "string" ||
      !B64_RE.test(ck.iv) ||
      ck.iv.length !== 16 ||
      typeof ck.ct !== "string" ||
      !B64_RE.test(ck.ct) ||
      ck.ct.length < 24 ||
      ck.ct.length > 200
    )
      return reply(400, { error: "bad check" });
    return (await store.putMeta(ns, { salt: m.salt, iterations: m.iterations, check: { iv: ck.iv, ct: ck.ct } }))
      ? reply(200, { ok: true })
      : reply(409, { error: "already set" }); // set once: changing it would orphan every record
  }
  return reply(404, { error: "not found" });
}

// In-memory host for tests and for the laptop worker's own tests. Same interface the D1 store implements.
export class MemoryStore {
  constructor() {
    this.rows = new Map();
    this.seq = 0;
  }
  async put(ns, r) {
    const key = `${ns}/${r.id}`,
      old = this.rows.get(key);
    if (old && old.updated_at > r.updated_at) return { accepted: false, seq: old.seq }; // an older write never overwrites a newer one
    if (old && old.updated_at === r.updated_at && old.ct === r.ct && old.iv === r.iv && !!old.deleted === !!r.deleted)
      return { accepted: true, seq: old.seq }; // a repeat of the same push changes nothing
    this.rows.set(key, { ...r, ns, seq: ++this.seq });
    return { accepted: true, seq: this.seq };
  }
  async since(ns, seq, limit) {
    return [...this.rows.values()]
      .filter((r) => r.ns === ns && r.seq > seq)
      .sort((a, b) => a.seq - b.seq)
      .slice(0, limit)
      .map(({ ns: _n, ...r }) => r);
  }
  async head(ns) {
    return Math.max(0, ...[...this.rows.values()].filter((r) => r.ns === ns).map((r) => r.seq));
  }
  async getMeta(ns) {
    return (this.meta ||= new Map()).get(ns) || null;
  }
  async putMeta(ns, m) {
    const t = (this.meta ||= new Map());
    if (t.has(ns)) return false;
    t.set(ns, m);
    return true;
  }
}

export class MemoryRate {
  // a small per-minute counter; the real host swaps in its own
  constructor(perMinute = 120, now = () => Date.now()) {
    this.max = perMinute;
    this.now = now;
    this.hits = new Map();
  }
  allow(key) {
    const w = Math.floor(this.now() / 60000),
      h = this.hits.get(key);
    if (!h || h.w !== w) {
      this.hits.set(key, { w, n: 1 });
      return true;
    }
    return ++h.n <= this.max;
  }
}
