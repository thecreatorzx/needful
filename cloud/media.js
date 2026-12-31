// Standalone video and photo posts for Learn. A separate routine SUBMITS them (same write-only routine token as the articles); they are
// checked here on arrival and approved or refused at once. The media files stay on the publisher's own servers: only links and text are stored.
//   POST /v1/media/submit  (routine or owner token) {items:[...]}   -> {ok, approved:[id], rejected:[{ext_id, reasons}], duplicates:[id]}
//   POST /v1/media/known   (routine or owner token) {urls:[...]}    -> {known:[index]}
//   GET  /v1/media/items   (owner token) ?since=<cursor>&limit=     -> {epoch, items, cursor, more}
//   GET  /v1/media/stats   (owner token)                            -> {approved, rejected, last_submit}
import { sameToken } from "./core.js";
import { canon, extId, titleKey } from "./library.js";
import { check } from "./digest.js";

export const MLIM = {
  items: 20,
  body: 1500000,
  title: 200,
  credit: 200,
  license: 80,
  url: 2000,
  summary: 1200,
  source: 20000,
  sourceMin: 200,
  captionMin: 40,
  captions: 100000,
  cues: 600,
  cue: 300,
  seconds: 185,
  page: 100,
  known: 100,
  rejectedDays: 30,
};

// Exact hosts only. The same lists are in app/_headers (img-src, media-src, frame-src): a test keeps them equal.
export const FILE_HOSTS = {
  video: ["images-assets.nasa.gov", "svs.gsfc.nasa.gov", "upload.wikimedia.org"],
  photo: ["images-assets.nasa.gov", "svs.gsfc.nasa.gov", "apod.nasa.gov", "upload.wikimedia.org"],
};
export const SOURCES = {
  nasa_images: { pages: ["images.nasa.gov"], files: ["images-assets.nasa.gov"], kinds: ["video", "photo"] },
  nasa_svs: { pages: ["svs.gsfc.nasa.gov"], files: ["svs.gsfc.nasa.gov"], kinds: ["video", "photo"] },
  nasa_apod: { pages: ["apod.nasa.gov"], files: ["apod.nasa.gov"], kinds: ["photo"] },
  commons: { pages: ["commons.wikimedia.org"], files: ["upload.wikimedia.org"], kinds: ["video", "photo"] },
  youtube: { pages: ["www.youtube.com"], files: [], kinds: ["video"] },
};
// How far an item was reviewed. A higher rank may replace a lower one for the same item, so a later transcript review upgrades a title-only video.
export const REVIEWS = {
  title_only: { rank: 0, kinds: ["video"] },
  transcript: { rank: 1, kinds: ["video"] },
  image_caption: { rank: 1, kinds: ["photo"] },
};
// Where a transcript came from. "laptop" (transcribed on the owner's laptop) is a later step: named here so stored items never need a new format, refused until it exists.
export const TRANSCRIPT_FROM = { publisher_captions: true, laptop: false };
const EXT = { video: /\.(mp4|m4v|webm)$/i, photo: /\.(jpe?g|png|webp|gif|svg)$/i };
const FREE = /^(public domain( \(nasa\))?|pd|cc0( 1\.0)?|cc by(-sa)? \d\.\d( [a-z]{2,4})?)$/i; // NC, ND and "fair use" are not free licences: refused
const PROMO =
  /\b(sponsored|giveaway|discount|promo code|coupon|buy now|pre-?order|limited offer|\d+ ?% off|free trial)\b/i;
const CTRL = /[\u0000-\u0008\u000B\u000C\u000E-\u001F]/;
const VIDEO_ID = /^[A-Za-z0-9_-]{11}$/,
  CHANNEL_ID = /^UC[A-Za-z0-9_-]{22}$/;

const HEADERS = {
  "content-type": "application/json",
  "cache-control": "no-store",
  "content-security-policy": "default-src 'none'",
  "x-content-type-options": "nosniff",
};
const reply = (status, obj) => new Response(JSON.stringify(obj), { status, headers: HEADERS });
const str = (v, max, min = 1) => typeof v === "string" && v.trim().length >= min && v.length <= max && !CTRL.test(v);
const like = (v, re) => typeof v === "string" && re.test(v); // a list or a number would be turned into text by test() and stored as it is
const whole = (v, max) => v == null || (Number.isInteger(v) && v > 0 && v <= max);

// An https link on exactly one of `hosts`: no user name, no port, no look-alike host.
export function onHost(url, hosts) {
  if (typeof url !== "string" || url.length > MLIM.url || /[\s"'<>\\`]/.test(url)) return false;
  try {
    const u = new URL(url);
    return u.protocol === "https:" && !u.username && !u.password && !u.port && hosts.includes(u.hostname);
  } catch {
    return false;
  }
}

// SRT or VTT text -> [[start, end, text]] in seconds. Tolerant: byte-order mark, CRLF, comma or dot, no hours, cue numbers, settings, NOTE and STYLE blocks.
const ENT = {
  "&amp;": "&",
  "&lt;": "<",
  "&gt;": ">",
  "&nbsp;": " ",
  "&quot;": '"',
  "&#39;": "'",
  "&lrm;": "",
  "&rlm;": "",
};
const secs = (h, m, s, ms) =>
  (Number(h) || 0) * 3600 + Number(m) * 60 + Number(s) + Number((ms || "0").padEnd(3, "0")) / 1000;
export function parseCues(text) {
  const out = [],
    T = /(?:(\d{1,3}):)?(\d{1,2}):(\d{2})(?:[.,](\d{1,3}))?\s*-->\s*(?:(\d{1,3}):)?(\d{1,2}):(\d{2})(?:[.,](\d{1,3}))?/;
  for (const block of String(text)
    .replace(/^\uFEFF/, "")
    .replace(/\r\n?/g, "\n")
    .split(/\n\s*\n/)) {
    const lines = block.split("\n"),
      at = lines.findIndex((l) => T.test(l));
    if (at < 0 || /^(NOTE|STYLE|REGION)\b/.test(lines[0])) continue;
    const m = lines[at].match(T),
      start = secs(m[1], m[2], m[3], m[4]),
      end = secs(m[5], m[6], m[7], m[8]);
    const said = lines
      .slice(at + 1)
      .join("\n")
      .replace(/<[^<>]*>|\{\\[^{}]*\}/g, "")
      .replace(/&(?:amp|lt|gt|nbsp|quot|#39|lrm|rlm);/g, (e) => ENT[e])
      .trim();
    if (said && end > start) out.push([Math.round(start * 1000) / 1000, Math.round(end * 1000) / 1000, said]);
  }
  return out;
}
// The spoken words: rolling captions repeat the previous line, so a line equal to the one before it counts once.
export function spoken(cues) {
  const lines = cues
    .flatMap((c) => c[2].split("\n"))
    .map((l) => l.trim())
    .filter(Boolean);
  return lines.filter((l, i) => l !== lines[i - 1]).join(" ");
}

// Shape, hosts, licence and credit. "" when fine, else the reason (never the sent text).
export function mediaProblem(it) {
  if (!it || typeof it !== "object" || Array.isArray(it)) return "bad item";
  const src = typeof it.source === "string" && Object.hasOwn(SOURCES, it.source) ? SOURCES[it.source] : null;
  if (!src) return "bad source";
  if (!["video", "photo"].includes(it.kind) || !src.kinds.includes(it.kind)) return "bad kind";
  if (!str(it.title, MLIM.title)) return "bad title";
  if (!str(it.credit, MLIM.credit)) return "credit required";
  if (it.published != null && !like(it.published, /^\d{4}-\d{2}-\d{2}$/)) return "bad date";
  const rv = typeof it.review === "string" && Object.hasOwn(REVIEWS, it.review) ? REVIEWS[it.review] : null;
  if (!rv || !rv.kinds.includes(it.kind)) return "bad review type";
  if (it.source === "youtube") {
    if (!like(it.video_id, VIDEO_ID)) return "bad video id";
    if (!like(it.channel_id, CHANNEL_ID)) return "bad channel id";
    if (it.review !== "title_only") return "youtube videos are title_only for now"; // no transcript may be taken from YouTube
  } else {
    if (!onHost(it.url, src.pages)) return "bad page link";
    if (
      !onHost(it.media_url, src.files) ||
      !EXT[it.kind].test(new URL(it.media_url).pathname) ||
      new URL(it.media_url).search
    )
      return "bad media link";
    if (
      it.poster_url != null &&
      !(
        onHost(it.poster_url, src.files) &&
        EXT.photo.test(new URL(it.poster_url).pathname) &&
        !new URL(it.poster_url).search
      )
    )
      return "bad poster link";
    if (!str(it.license, MLIM.license) || !FREE.test(it.license.trim())) return "free licence required";
    if (
      /^cc by/i.test(it.license.trim())
        ? !onHost(it.license_url, ["creativecommons.org"])
        : it.license_url != null && !onHost(it.license_url, ["creativecommons.org", "www.nasa.gov"])
    )
      return "bad licence link";
    if (it.source === "nasa_apod" && it.no_copyright_field !== true) return "apod items need no_copyright_field";
    if (!whole(it.width, 20000) || !whole(it.height, 20000)) return "bad size";
    if (it.duration != null && !(typeof it.duration === "number" && it.duration > 0 && it.duration <= MLIM.seconds))
      return "bad duration";
  }
  if (it.review === "title_only")
    return it.summary != null || it.captions != null ? "title_only items carry no summary or captions" : "";
  if (!str(it.summary, MLIM.summary)) return "summary required";
  if (it.review === "transcript") {
    if (!str(it.captions, MLIM.captions)) return "transcript required";
    if (
      typeof it.transcript_from !== "string" ||
      !Object.hasOwn(TRANSCRIPT_FROM, it.transcript_from) ||
      !TRANSCRIPT_FROM[it.transcript_from]
    )
      return "bad transcript source";
    if (!like(it.lang, /^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$/)) return "bad caption language";
  } else if (!str(it.caption_text, MLIM.source, MLIM.captionMin)) return "image caption required";
  return "";
}

// One id per page: a /shorts/ link, www. and tracking parameters do not make a second item.
export function pageId(url) {
  const u = new URL(url),
    short = u.hostname === "www.youtube.com" && u.pathname.match(/^\/shorts\/([A-Za-z0-9_-]{11})\/?$/);
  return extId(canon(short ? `https://www.youtube.com/watch?v=${short[1]}` : url));
}
export const pageUrl = (it) =>
  it.source === "youtube" ? `https://www.youtube.com/watch?v=${it.video_id}` : canon(it.url); // the server builds the YouTube link itself

// Whether the summary is faithful to the words it is said to come from: the same guards as an article part (figures, names, copied runs, length).
export function reviewMedia(it) {
  if (PROMO.test(it.title)) return { reasons: ["promotional_title"] };
  if (it.review === "title_only") return { reasons: [], captions: null, chars: 0 };
  let captions = null,
    text = `${it.title}. ${it.caption_text || ""}`;
  if (it.review === "transcript") {
    const cues = parseCues(it.captions);
    text = spoken(cues);
    if (
      cues.length < 3 ||
      cues.length > MLIM.cues ||
      text.length < MLIM.sourceMin ||
      text.length > MLIM.source ||
      cues.some((c) => c[2].length > MLIM.cue)
    )
      return { reasons: ["transcript_length"] };
    captions = { lang: it.lang, cues };
  }
  return {
    reasons: Object.keys(check({ parts: [{ title: "Summary", body: it.summary }] }, text).dropped),
    captions,
    chars: text.length,
  };
}

export function mediaBody(it, res) {
  const yt = it.source === "youtube";
  return {
    source: it.source,
    published: it.published ?? null,
    review: it.review,
    summary: it.summary ? it.summary.trim() : null,
    license: yt ? "YouTube standard licence, played in YouTube's own player" : it.license.trim(),
    license_url: yt ? null : (it.license_url ?? null),
    media: yt
      ? { type: "youtube", id: it.video_id, channel: it.channel_id, vertical: it.vertical === true }
      : {
          type: "file",
          src: it.media_url,
          poster: it.poster_url ?? null,
          width: it.width ?? null,
          height: it.height ?? null,
          duration: it.duration ?? null,
        },
    // The transcript itself is dropped after the check. The timed captions stay: a caption file on another site cannot be loaded by the app unless that site allows it.
    captions: res.captions,
    transcript_from: it.review === "transcript" ? it.transcript_from : null,
    checked_chars: res.chars,
  };
}

const missing = (e) => /no such table/i.test(String(e && e.message));

// store: put(row) -> bool (false = already there with the same or a better review); knownMany(keys, withRejected) -> [bool]; items(since, limit); stats(); purge(now); epoch()
export async function handle(request, { store, ownerToken, libraryToken, rate, now = () => Date.now() }) {
  const url = new URL(request.url);
  if (!url.pathname.startsWith("/v1/media/")) return null;
  const auth = request.headers.get("authorization") || "",
    bearer = auth.startsWith("Bearer ") ? auth.slice(7) : "";
  const isOwner = !!ownerToken && sameToken(bearer, ownerToken),
    isRoutine = !isOwner && !!libraryToken && sameToken(bearer, libraryToken);
  if (!isOwner && !isRoutine) return reply(401, { error: "unauthorized" });
  if (rate && !rate.allow(isOwner ? "owner" : "routine")) return reply(429, { error: "slow down" });
  try {
    return await route(request, url, url.pathname.slice("/v1/media/".length), isOwner, store, now);
  } catch (e) {
    if (missing(e)) return reply(503, { error: "the media table is missing: run schema.sql on the database" });
    throw e;
  }
}

async function route(request, url, path, isOwner, store, now) {
  const json = async () => {
    const t = await request.text();
    if (t.length > MLIM.body) return { big: true };
    try {
      return { m: JSON.parse(t) };
    } catch {
      return {};
    }
  };
  if (path === "submit" && request.method === "POST") {
    const { m, big } = await json();
    if (big) return reply(413, { error: "too large" });
    const items = m && m.items;
    if (!Array.isArray(items) || !items.length || items.length > MLIM.items) return reply(400, { error: "bad batch" });
    for (const [i, it] of items.entries()) {
      const why = mediaProblem(it);
      if (why) return reply(400, { error: why, index: i });
    }
    await store.purge(now() - MLIM.rejectedDays * 86400000);
    const approved = [],
      rejected = [],
      duplicates = [];
    for (const it of items) {
      const page = pageUrl(it),
        ext_id = await pageId(page),
        res = reviewMedia(it);
      const row = {
        ext_id,
        kind: it.kind,
        url: page,
        file: it.source === "youtube" ? page : it.media_url,
        title: it.title.trim(),
        credit: it.credit.trim(),
        title_key: `${titleKey(it.title)}|${titleKey(it.credit)}`,
        at: now(),
      };
      if (res.reasons.length) {
        rejected.push({ ext_id, reasons: res.reasons });
        await store.put({ ...row, status: "rejected", rank: -1, body: {} });
      } else
        (await store.put({ ...row, status: "approved", rank: REVIEWS[it.review].rank, body: mediaBody(it, res) }))
          ? approved.push(ext_id)
          : duplicates.push(ext_id);
    }
    return reply(200, { ok: true, approved, rejected, duplicates });
  }
  if (path === "known" && request.method === "POST") {
    // which pages are stored or were refused lately: the routine skips them before doing any work
    const { m } = await json(),
      urls = m && m.urls;
    if (!Array.isArray(urls) || !urls.length || urls.length > MLIM.known)
      return reply(400, { error: `send 1 to ${MLIM.known} urls` });
    const pages = Object.values(SOURCES).flatMap((s) => s.pages);
    if (!urls.every((u) => onHost(u, pages))) return reply(400, { error: "bad url" });
    const hits = await store.knownMany(await Promise.all(urls.map(pageId)));
    return reply(200, { known: hits.flatMap((h, i) => (h ? [i] : [])) });
  }
  if (!isOwner) return reply(401, { error: "unauthorized" }); // the routine token reaches nothing below this line
  if (path === "items" && request.method === "GET") {
    const since = Number(url.searchParams.get("since") || 0),
      limit = Math.min(Number(url.searchParams.get("limit") || MLIM.page), MLIM.page);
    if (!Number.isInteger(since) || since < 0 || !Number.isInteger(limit) || limit < 1)
      return reply(400, { error: "bad cursor" });
    const rows = await store.items(since, limit + 1),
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

export class MemoryMediaStore {
  constructor() {
    this.rows = new Map();
    this.seq = 0;
  }
  async put(r) {
    const same = [...this.rows.values()].filter(
      (o) => o.status === "approved" && (o.ext_id === r.ext_id || o.file === r.file || o.title_key === r.title_key),
    );
    if (same.some((o) => o.ext_id !== r.ext_id || o.rank >= r.rank)) return false;
    this.rows.set(r.ext_id, { ...r, seq: r.status === "approved" ? ++this.seq : 0 });
    return true;
  }
  async knownMany(ids) {
    return ids.map((id) => this.rows.has(id));
  }
  async items(since, limit) {
    return [...this.rows.values()]
      .filter((r) => r.status === "approved" && r.seq > since)
      .sort((a, b) => a.seq - b.seq)
      .slice(0, limit)
      .map((r) => ({
        ext_id: r.ext_id,
        kind: r.kind,
        url: r.url,
        title: r.title,
        credit: r.credit,
        ...r.body,
        seq: r.seq,
      }));
  }
  async stats() {
    const v = [...this.rows.values()],
      n = (s) => v.filter((r) => r.status === s).length;
    return {
      approved: n("approved"),
      rejected: n("rejected"),
      last_submit: v.length ? Math.max(...v.map((r) => r.at)) : null,
    };
  }
  async purge(before) {
    for (const [k, r] of this.rows) if (r.status === "rejected" && r.at < before) this.rows.delete(k);
  }
  async epoch() {
    return (this.e ||= 1 + Math.floor(Math.random() * 2147483000));
  }
}
