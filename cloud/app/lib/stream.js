// What the continuous Learn feed shows next, as plain functions (no DOM, tested in node). learnfeed.js draws it.
// A feed is a list of entries {u, k}: k = the item ("a:<link>", "m:<media id>", "r:<recall id>"), u = this one showing of it (an item may come round again).
export const KINDS = [
  ["mix", "Mix"],
  ["articles", "Articles"],
  ["videos", "Videos"],
  ["photos", "Photos"],
];
export const AHEAD = 4; // top up when this few cards are left below the one in view
export const BLOCK = 8; // cards added per top-up; not a limit, the next block follows by itself
export const GAP = 20; // an item does not come back within this many cards (fewer when there are not enough items)
export const MAX_FEED = 300,
  KEEP_BACK = 100; // a very long session forgets its oldest cards: at most this many entries, and at least KEEP_BACK behind the card in view
const PATTERN = ["a", "v", "a", "p"]; // Mix: article, video, article, photo; a kind with nothing to show is passed over

// The one place that decides WHICH item comes next: plain random. To favour some items later, give `weight(key)` (1 = normal); nothing else has to change.
export function pick(pool, recent = [], rng = Math.random, weight = () => 1) {
  const near = new Set(recent.slice(-Math.min(GAP, Math.floor(pool.length * 0.6)))),
    last = recent[recent.length - 1];
  const free = pool.filter((k) => !near.has(k) && k !== last);
  if (!free.length) return null;
  const w = free.map(weight),
    total = w.reduce((a, b) => a + b, 0);
  let at = rng() * total;
  for (let i = 0; i < free.length; i++) {
    at -= w[i];
    if (at < 0) return free[i];
  }
  return free[free.length - 1];
}

// Up to n next items. pools: {a: [keys not shown yet today], again: [articles shown today], v: [keys], p: [keys]}; before: the keys already in this feed, oldest first.
export function nextKeys(kind, pools, before = [], n = BLOCK, rng = Math.random, weight) {
  const types = { mix: PATTERN, articles: ["a"], videos: ["v"], photos: ["p"] }[kind],
    out = [],
    fresh = [...pools.a];
  const typeOf = new Map(
    [...pools.a, ...(pools.again || [])]
      .map((k) => [k, "a"])
      .concat(
        pools.v.map((k) => [k, "v"]),
        pools.p.map((k) => [k, "p"]),
      ),
  );
  const take = (t) => {
    const recent = [...before, ...out].filter((k) => typeOf.get(k) === t);
    if (t !== "a") return pick(pools[t], recent, rng, weight);
    const k = fresh.length ? pick(fresh, [], rng, weight) : pick(pools.again || [], recent, rng, weight);
    if (fresh.includes(k)) fresh.splice(fresh.indexOf(k), 1);
    return k;
  };
  let at = before.length % types.length;
  while (out.length < n) {
    let k = null;
    for (let j = 0; j < types.length && !k; j++) k = take(types[at++ % types.length]);
    if (!k || k === (out.length ? out[out.length - 1] : before[before.length - 1])) break; // never the same card twice in a row
    out.push(k);
  }
  return out;
}

export const newState = (day) => ({ day, n: 0, placed: [], feeds: {} }); // placed: today's articles that were already given a place in some feed
export const feedOf = (S, kind) => (S.feeds[kind] ||= { order: [], at: null });
// Due recalls ("r:<id>") that are not in this feed yet: first in a new feed, otherwise right after the card in view, so they are never missed and nothing moves under the reader.
export function addRecalls(S, kind, keys) {
  const f = feedOf(S, kind),
    have = new Set(f.order.map((o) => o.k)),
    add = keys.filter((k) => !have.has(k)).map((k) => ({ u: `c${++S.n}`, k }));
  f.order.splice(f.at === null ? 0 : f.order.findIndex((o) => o.u === f.at) + 1, 0, ...add);
  return add.length;
}
export function append(S, kind, keys) {
  const f = feedOf(S, kind),
    add = keys.map((k) => ({ u: `c${++S.n}`, k }));
  f.order.push(...add);
  S.placed = [...new Set([...S.placed, ...keys.filter((k) => k.startsWith("a:"))])];
  return add;
}
export function trim(f, at) {
  // -> how many of the oldest entries were dropped; the card in view and KEEP_BACK before it always stay
  const drop = Math.max(0, Math.min(f.order.length - MAX_FEED, at - KEEP_BACK));
  if (drop) f.order.splice(0, drop);
  return drop;
}
export const lately = (f) => [...(f.past || []), ...f.order.map((o) => o.k)]; // everything this feed showed lately, oldest first
// Pull to refresh: a new list. The card in view stays (first) only when the reader is on its second part or later.
export function replaced(S, kind, keys, stay = null) {
  const f = feedOf(S, kind);
  f.past = [...(f.past || []), ...f.order.map((o) => o.k)].slice(-GAP * PATTERN.length); // what was here until now still counts as "shown lately"
  f.order = stay ? [stay] : [];
  f.at = stay ? stay.u : null;
  append(
    S,
    kind,
    keys.filter((k) => !stay || k !== stay.k),
  );
  if (!f.at && f.order[0]) f.at = f.order[0].u;
}

// ---- The media items this phone knows ("kv:media"): links and text only, never the files.
export const MEDIA_KEEP = 2000;
export function usable(items, state = {}, { youtube = true } = {}) {
  // hidden items never come back; YouTube only while it is switched on
  return items.filter((m) => !(state[m.ext_id] && state[m.ext_id].hidden) && (youtube || m.source !== "youtube"));
}
export async function syncMedia(store, get) {
  // -> true when something new arrived. Throws when offline: the caller keeps what it has.
  let c = (await store.get("kv:media")) || { epoch: null, cursor: 0, items: [] },
    changed = false;
  for (let pages = 0; pages < 60; pages++) {
    const r = await get(`/v1/media/items?since=${c.cursor}&limit=100`);
    if (!r.ok) throw new Error("media");
    const j = await r.json();
    if (c.epoch !== null && c.epoch !== j.epoch) {
      c = { epoch: null, cursor: 0, items: [] };
      changed = true;
      await store.set("kv:media", c);
      continue;
    } // the cloud database was made anew: start over
    const byId = new Map(c.items.map((m) => [m.ext_id, m]));
    for (const m of j.items || [])
      if (m && typeof m.ext_id === "string" && m.media && ["video", "photo"].includes(m.kind)) {
        byId.delete(m.ext_id);
        byId.set(m.ext_id, m);
        changed = true;
      } // the newest copy wins: a title-only video that was reviewed later is upgraded
    c = { epoch: j.epoch, cursor: j.cursor, items: [...byId.values()].slice(-MEDIA_KEEP) };
    if (!j.more) break;
  }
  if (changed || c.epoch !== null) await store.set("kv:media", c);
  return changed;
}
