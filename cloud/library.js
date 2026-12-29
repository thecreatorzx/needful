// Public-content library. The Claude cloud routine SUBMITS items (write-only token); the cloud CHECKS them on arrival
// with the same guards as the laptop (digest.js) and approves or rejects at once: nothing waits for a laptop.
// The article text is used for the check and then dropped: only approved parts, quiz and credit are stored.
//   POST /v1/library/submit   (routine or owner token) {items:[...]}  -> {ok, approved:[id], rejected:[{ext_id, reasons}], duplicates:[id]}
//   POST /v1/library/known    (routine or owner token) {entries:[{url,title,publisher}]} -> {known:[index]}  (approved or recently rejected: skip)
//   GET  /v1/library/approved (owner token)  ?since=<cursor>&limit=   -> {items, cursor, more}
//   GET  /v1/library/stats    (owner token)                           -> {approved, rejected, last_submit}
// This path can never read journals, commands or snapshots, and the routine token can do nothing but submit.
import { sameToken } from "./core.js";
import { check } from "./digest.js";

export const LIB = {
  claims: 3,
  items: 5,
  text: 12000,
  textMin: 400,
  title: 200,
  pub: 100,
  part: 1200,
  partTitle: 120,
  parts: 7,
  questions: 6,
  str: 400,
  rejectedDays: 30,
  page: 100,
  known: 100,
};
const HEADERS = {
  "content-type": "application/json",
  "cache-control": "no-store",
  "content-security-policy": "default-src 'none'",
  "x-content-type-options": "nosniff",
};
const reply = (status, obj) => new Response(JSON.stringify(obj), { status, headers: HEADERS });
const CTRL = /[\u0000-\u0008\u000B\u000C\u000E-\u001F]/;
const str = (v, max, min = 1) => typeof v === "string" && v.length >= min && v.length <= max && !CTRL.test(v);

// One article, one id: scheme, www., fragment, tracking parameters, parameter order and a trailing slash do not make a new item.
const TRACK = /^(utm_|fbclid$|gclid$|mc_|ref$|ref_|source$|cmpid$|igshid$|ocid$)/i;
export function canon(url) {
  const u = new URL(url);
  u.hash = "";
  u.protocol = "https:";
  u.hostname = u.hostname.toLowerCase().replace(/^www\./, "");
  u.port = "";
  for (const k of [...u.searchParams.keys()]) if (TRACK.test(k)) u.searchParams.delete(k);
  u.searchParams.sort();
  if (u.pathname.length > 1) u.pathname = u.pathname.replace(/\/+$/, "");
  return u.toString().replace(/\?$/, "");
}
// Verified signals only: what the SERVER measured (domain from the canonical link, how many parts survived the checks).
// What the routine reports about an article it read (author, citations) is stored as reported and given little weight.
export const RECORD_V = 2,
  RULES_V = 1; // bump RULES_V when digest.js changes what "passed the checks" means; old items keep the number they were checked under
// Claims the routine says it saw in the article. Kept only if: the figure holds a digit (a number or date), it appears in the article
// text as a WHOLE token (a "4" is not found inside "2024" or "4.5"), the statement has at least 2 meaningful words besides the figure,
// and no earlier claim already uses the same figure. A cited link must be https and not on the article's own site. The server fetches nothing.
const CSTOP = new Set(
  "with from that this have will what when your their about into after over more than been were they them also just says said how why who can its are for the and not you but all out one two".split(
    /\s+/,
  ),
);
const norm = (t) =>
  String(t || "")
    .toLowerCase()
    .replace(/(?<=\d),(?=\d)/g, "")
    .replace(/\s+/g, " ")
    .trim();
const words = (t) =>
  (
    String(t || "")
      .toLowerCase()
      .match(/[a-z0-9]+/g) || []
  ).filter((w) => w.length >= 4 && !CSTOP.has(w));
const esc = (t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
export function wholeToken(hay, fig) {
  return new RegExp("(?<![0-9a-z.])" + esc(norm(fig)) + "(?![0-9a-z]|\\.\\d)").test(norm(hay));
}
export function claimsOf(raw, sourceText, ownUrl) {
  if (!Array.isArray(raw)) return [];
  const out = [],
    seen = new Set();
  for (const c of raw) {
    if (!c || typeof c !== "object" || out.length >= LIB.claims) continue;
    const text = str(c.text, 300) ? c.text.trim() : "",
      figure = str(c.figure, 40) ? c.figure.trim() : "";
    if (!text || !figure || !/\d/.test(figure) || !wholeToken(sourceText, figure)) continue;
    const fig = new Set(words(figure));
    if (words(text).filter((w) => !fig.has(w)).length < 2 || seen.has(norm(figure))) continue;
    seen.add(norm(figure));
    let cited = null;
    if (
      typeof c.cited_url === "string" &&
      c.cited_url.length <= 500 &&
      safeUrl(c.cited_url) &&
      new URL(c.cited_url).protocol === "https:" &&
      !CTRL.test(c.cited_url) &&
      host(c.cited_url) !== host(ownUrl)
    )
      cited = c.cited_url; // a link back to the article's own site is no independent source
    out.push({ text, figure, cited_url: cited });
  }
  return out;
}
async function sourceHash(t) {
  // lets the laptop later tell whether a re-fetched page is the same text; the text itself is never stored
  const h = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(String(t)));
  return [...new Uint8Array(h)]
    .slice(0, 12)
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}
export const host = (url) => new URL(url).hostname.toLowerCase().replace(/^www\./, "");
export async function signals(it, res) {
  const sent = Array.isArray(it.parts) ? it.parts.length : 0;
  const author = typeof it.author === "string" && it.author.trim() && it.author.length <= 100 && !CTRL.test(it.author);
  const cites = Number.isInteger(it.cites) && it.cites >= 0 ? Math.min(it.cites, 99) : null;
  return {
    v: RECORD_V,
    rules: RULES_V,
    source_chars: it.source_text.length,
    source_hash: await sourceHash(it.source_text),
    domain: host(it.url),
    sent,
    kept: res.parts.length,
    dropped: Object.values(res.dropped).reduce((a, b) => a + b, 0),
    questions_kept: res.questions.length,
    dated: it.published != null,
    reported: { author, cites },
  };
}
export const titleKey = (s) =>
  String(s)
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();
export async function extId(url) {
  // the server recomputes it: the routine cannot pick an id that collides with another item
  const h = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(url));
  return [...new Uint8Array(h)]
    .slice(0, 16)
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

function safeUrl(u) {
  try {
    const p = new URL(u);
    return (p.protocol === "https:" || p.protocol === "http:") && u.length <= 2000;
  } catch {
    return false;
  }
}

// Shape only (sizes, types, characters). Whether the CONTENT is faithful to the source is digest.js's job.
export async function validItem(it) {
  if (!it || typeof it !== "object") return "bad item";
  if (!safeUrl(it.url)) return "bad url";
  if (it.ext_id != null && !/^[0-9a-f]{32}$/.test(it.ext_id)) return "bad ext_id"; // optional: the server's own id is used
  if (!str(it.title, LIB.title) || !str(it.publisher, LIB.pub)) return "bad title or publisher";
  if (it.published != null && !/^\d{4}-\d{2}-\d{2}$/.test(it.published)) return "bad date";
  if (!str(it.source_text, LIB.text, LIB.textMin)) return "bad source text";
  if (!Array.isArray(it.parts) || it.parts.length < 1 || it.parts.length > LIB.parts) return "bad parts";
  for (const p of it.parts) if (!p || !str(p.title, LIB.partTitle) || !str(p.body, LIB.part)) return "bad part";
  if (it.fact != null && !(str(it.fact.claim, LIB.str) && str(it.fact.line, LIB.str))) return "bad fact";
  if (it.action != null && !str(it.action, LIB.str)) return "bad action";
  const qs = it.questions == null ? [] : it.questions;
  if (!Array.isArray(qs) || qs.length > LIB.questions) return "bad questions";
  for (const q of qs) {
    if (
      !q ||
      !str(q.q, LIB.str) ||
      !Array.isArray(q.options) ||
      q.options.length > 4 ||
      !q.options.every((o) => str(o, LIB.str)) ||
      !str(q.explanation, LIB.str) ||
      !str(q.key_phrase, LIB.str)
    )
      return "bad question";
  }
  return "";
}

// store: put(item, status, body, reasons, now) -> bool (false = already approved); approved(since, limit); stats(); purge(now); epoch(); knownMany(ks, withRejected) -> [bool]
export async function handle(request, { store, ownerToken, libraryToken, rate, now = () => Date.now() }) {
  const url = new URL(request.url);
  if (!url.pathname.startsWith("/v1/library/")) return null; // not ours
  const auth = request.headers.get("authorization") || "";
  const bearer = auth.startsWith("Bearer ") ? auth.slice(7) : "";
  const isOwner = !!ownerToken && sameToken(bearer, ownerToken);
  const isRoutine = !isOwner && !!libraryToken && sameToken(bearer, libraryToken);
  if (!isOwner && !isRoutine) return reply(401, { error: "unauthorized" });
  if (rate && !rate.allow(isOwner ? "owner" : "routine")) return reply(429, { error: "slow down" });
  const path = url.pathname.slice("/v1/library/".length);

  if (path === "submit" && request.method === "POST") {
    const text = await request.text();
    if (text.length > (LIB.text + 10000) * LIB.items) return reply(413, { error: "too large" });
    let m;
    try {
      m = JSON.parse(text);
    } catch {
      return reply(400, { error: "bad json" });
    }
    const items = m && m.items;
    if (!Array.isArray(items) || !items.length || items.length > LIB.items) return reply(400, { error: "bad batch" });
    for (const it of items) {
      const why = await validItem(it);
      if (why) return reply(400, { error: why });
    }
    for (const it of items) it.ext_id = await extId(canon(it.url)); // never trust the sent id; this is what stops repeats
    await store.purge(now());
    const approved = [],
      rejected = [],
      duplicates = [];
    const keys = items.map((it) => ({
      ext_id: it.ext_id,
      url: it.url,
      canon: canon(it.url),
      title: it.title,
      publisher: it.publisher,
    }));
    const stored = await store.knownMany(keys, false);
    for (const [i, it] of items.entries()) {
      // an item approved earlier in this same batch can make a later one a duplicate: look again only then
      if (stored[i] || (approved.length && (await store.knownMany([keys[i]], false))[0])) {
        duplicates.push(it.ext_id);
        continue;
      }
      const res = check({ parts: it.parts, fact: it.fact, action: it.action, questions: it.questions }, it.source_text);
      const meta = {
        ext_id: it.ext_id,
        url: canon(it.url),
        title: it.title,
        publisher: it.publisher,
        published: it.published ?? null,
      };
      if (res.ok) {
        const body = {
          parts: res.parts,
          fact: res.fact,
          action: res.action,
          questions: res.questions,
          claims: claimsOf(it.claims, it.source_text, it.url),
          signals: await signals(it, res),
        };
        (await store.put(meta, "approved", body, [], now())) ? approved.push(it.ext_id) : duplicates.push(it.ext_id);
      } else {
        const reasons = Object.keys(res.dropped).length ? Object.keys(res.dropped) : ["parts"];
        await store.put(meta, "rejected", null, reasons, now()); // a corrected rewrite is checked again; a repeat failure reports its reasons again
        rejected.push({ ext_id: it.ext_id, reasons });
      }
    }
    return reply(200, { ok: true, approved, rejected, duplicates });
  }
  if (path === "known" && request.method === "POST") {
    // which feed entries are already stored: lets the routine skip them before doing any work
    let m;
    try {
      m = JSON.parse(await request.text());
    } catch {
      return reply(400, { error: "bad json" });
    }
    const es = m && m.entries;
    if (!Array.isArray(es) || !es.length) return reply(400, { error: "bad entries" });
    if (es.length > LIB.known) return reply(400, { error: `too many entries: max ${LIB.known} per request` });
    const keys = [];
    for (const e of es) {
      if (!e || !safeUrl(e.url) || !str(e.title || "x", LIB.title) || !str(e.publisher || "x", LIB.pub))
        return reply(400, { error: "bad entry" });
      const c = canon(e.url);
      keys.push({
        ext_id: await extId(c),
        url: e.url,
        canon: c,
        title: e.title || null,
        publisher: e.publisher || null,
      });
    }
    const hits = await store.knownMany(keys, true);
    return reply(200, { known: hits.flatMap((hit, i) => (hit ? [i] : [])) });
  }
  if (!isOwner) return reply(401, { error: "unauthorized" }); // the routine token reaches nothing below this line

  if (path === "approved" && request.method === "GET") {
    const since = Number(url.searchParams.get("since") || 0),
      limit = Math.min(Number(url.searchParams.get("limit") || LIB.page), LIB.page);
    if (!Number.isInteger(since) || since < 0 || !Number.isInteger(limit) || limit < 1)
      return reply(400, { error: "bad cursor" });
    const rows = await store.approved(since, limit + 1),
      page = rows.slice(0, limit);
    return reply(200, {
      epoch: await store.epoch(),
      items: page.map(({ seq, ...r }) => r),
      cursor: page.length ? page[page.length - 1].seq : since,
      more: rows.length > limit,
    });
  }
  if (path === "stats" && request.method === "GET") return reply(200, await store.stats());
  return reply(404, { error: "not found" });
}

export class MemoryLibStore {
  constructor() {
    this.rows = new Map();
    this.seq = 0;
    this.last = null;
  }
  async put(meta, status, body, reasons, now) {
    const old = this.rows.get(meta.ext_id);
    if (old && old.status === "approved") return false; // approved items are never replaced
    this.rows.set(meta.ext_id, {
      ...meta,
      status,
      body: body ?? {},
      reasons,
      submitted_at: now,
      seq: status === "approved" ? ++this.seq : 0,
    });
    this.last = now;
    return true;
  }
  async epoch() {
    return (this.epochId ||= 1 + Math.floor(Math.random() * 2147483000));
  } // changes only if the library is ever recreated from scratch
  async known(k, withRejected) {
    // same id or link (old or canonical form), or an approved item with the same title and publisher
    const tk = k.title && titleKey(k.title),
      pk = k.publisher && titleKey(k.publisher);
    const live = (r) => r.status === "approved" || withRejected;
    return [...this.rows.values()].some(
      (r) =>
        (live(r) && (r.ext_id === k.ext_id || r.url === k.url || r.url === k.canon)) ||
        (tk && r.status === "approved" && titleKey(r.title) === tk && titleKey(r.publisher) === pk),
    );
  }
  async knownMany(ks, withRejected) {
    return Promise.all(ks.map((k) => this.known(k, withRejected)));
  }
  async approved(since, limit) {
    return [...this.rows.values()]
      .filter((r) => r.status === "approved" && r.seq > since)
      .sort((a, b) => a.seq - b.seq)
      .slice(0, limit)
      .map(({ ext_id, url, title, publisher, published, body, seq }) => ({
        ext_id,
        url,
        title,
        publisher,
        published,
        ...body,
        seq,
      }));
  }
  async stats() {
    const v = [...this.rows.values()];
    return {
      approved: v.filter((r) => r.status === "approved").length,
      rejected: v.filter((r) => r.status === "rejected").length,
      last_submit: this.last,
    };
  }
  async purge(now) {
    for (const [k, r] of this.rows)
      if (r.status === "rejected" && now - r.submitted_at > LIB.rejectedDays * 86400000) this.rows.delete(k);
  }
}
