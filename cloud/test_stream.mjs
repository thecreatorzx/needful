// The continuous Learn feed: which card comes next, mixing, repeats, positions, bounds, and the media list on the phone.
import { test } from "node:test";
import assert from "node:assert/strict";
import { MemoryStore } from "./app/store.js";
import {
  GAP,
  KEEP_BACK,
  MAX_FEED,
  addRecalls,
  append,
  feedOf,
  lately,
  newState,
  nextKeys,
  pick,
  replaced,
  syncMedia,
  trim,
  usable,
} from "./app/lib/stream.js";
import { REVIEW, autoplayAllowed, clock, gestures, reviewOf, ytEars, ytSrc } from "./app/lib/media.js";

const ks = (t, n) => Array.from({ length: n }, (_, i) => `${t}:${i}`);
const rngOf = (seed) => () => (seed = (seed * 16807) % 2147483647) / 2147483647;
const kindOf = (k) => k[0];

test("each filter shows only its kind; Mix goes article, video, article, photo and passes over a kind with nothing to show", () => {
  const pools = { a: ks("a", 40), v: ks("v", 40), p: ks("p", 40) },
    rng = rngOf(7);
  assert.equal(nextKeys("mix", pools, [], 8, rng).map(kindOf).join(""), "avapavap");
  for (const [kind, t] of [
    ["articles", "a"],
    ["videos", "v"],
    ["photos", "p"],
  ]) {
    const out = nextKeys(kind, pools, [], 12, rng);
    assert.equal(out.length, 12);
    assert.ok(out.every((k) => kindOf(k) === t));
  }
  assert.equal(new Set(nextKeys("mix", { ...pools, p: [] }, [], 9, rng).map(kindOf)).size, 2);
  assert.ok(nextKeys("mix", { a: [], again: [], v: ks("v", 9), p: [] }, [], 9, rng).every((k) => kindOf(k) === "v"));
  assert.deepEqual(nextKeys("videos", { a: ks("a", 5), v: [], p: [] }, [], 9, rng), []);
});

test("random picks with repeats: the feed never ends while there are items, and nothing returns within 20 cards (fewer in a small pool)", () => {
  for (const [size, gap] of [
    [60, GAP],
    [10, 6],
    [3, 1],
    [2, 1],
  ]) {
    const pools = { a: [], v: ks("v", size), p: [] },
      feed = [],
      rng = rngOf(size);
    for (let i = 0; i < 40; i++) {
      const more = nextKeys("videos", pools, feed, 8, rng);
      assert.equal(more.length, 8, `pool of ${size}`);
      feed.push(...more);
    }
    feed.forEach((k, i) =>
      assert.ok(!feed.slice(Math.max(0, i - gap), i).includes(k), `pool of ${size}: ${k} came back too soon`),
    );
    assert.ok(new Set(feed).size >= size * 0.9, "nearly every item has had its turn after 320 cards");
  }
  assert.equal(
    nextKeys("videos", { a: [], v: ["v:0"], p: [] }, [], 8, rngOf(1)).length,
    1,
    "one item is shown once, not back to back",
  );
  assert.equal(pick([], [], rngOf(1)), null);
});

test("articles not placed yet today come before ones shown today", () => {
  const out = nextKeys(
    "articles",
    { a: ks("a", 3), again: [...ks("a", 3), ...ks("a9", 6)], v: [], p: [] },
    [],
    6,
    rngOf(3),
  );
  assert.deepEqual(new Set(out.slice(0, 3)), new Set(ks("a", 3)));
  assert.equal(out.length, 6);
});

test("the pick takes a weight per item, so favouring some later is a small change; without one every item is equally likely", () => {
  const n = {},
    rng = rngOf(99);
  for (let i = 0; i < 6000; i++) {
    const k = pick(["x", "y", "z"], [], rng);
    n[k] = (n[k] || 0) + 1;
  }
  assert.ok(
    Object.values(n).every((c) => c > 1800 && c < 2200),
    JSON.stringify(n),
  );
  let y = 0;
  for (let i = 0; i < 1000; i++) y += pick(["x", "y"], [], rng, (k) => (k === "y" ? 9 : 1)) === "y";
  assert.ok(y > 850 && y < 950);
});

test("every filter keeps its own list and place; a refresh replaces all cards and keeps the one in view only when told to", () => {
  const S = newState("2026-12-26");
  append(S, "mix", ["a:1", "m:1", "a:2"]);
  append(S, "videos", ["m:1", "m:2"]);
  feedOf(S, "mix").at = feedOf(S, "mix").order[2].u;
  feedOf(S, "videos").at = feedOf(S, "videos").order[0].u;
  assert.equal(
    new Set([...S.feeds.mix.order, ...S.feeds.videos.order].map((o) => o.u)).size,
    5,
    "the same item in two places is two showings",
  );
  assert.deepEqual(S.placed, ["a:1", "a:2"]);
  const stay = S.feeds.mix.order[2];
  replaced(S, "mix", ["a:5", "a:2", "m:7"], stay);
  assert.deepEqual(
    S.feeds.mix.order.map((o) => o.k),
    ["a:2", "a:5", "m:7"],
  );
  assert.equal(S.feeds.mix.at, stay.u);
  replaced(S, "mix", ["a:8", "m:9"]);
  assert.deepEqual(
    S.feeds.mix.order.map((o) => o.k),
    ["a:8", "m:9"],
  );
  assert.equal(S.feeds.mix.at, S.feeds.mix.order[0].u);
  assert.equal(S.feeds.videos.order.length, 2, "the other filters are untouched");
});

test("a very long session stays bounded: the oldest cards go, never the ones near the reader", () => {
  const S = newState("d");
  append(S, "mix", ks("m", 500));
  const f = feedOf(S, "mix"),
    here = f.order[450].u;
  assert.equal(trim(f, 450), 500 - MAX_FEED);
  assert.equal(f.order.length, MAX_FEED);
  assert.ok(f.order.findIndex((o) => o.u === here) >= KEEP_BACK);
  append(S, "mix", ks("n", 200));
  assert.equal(trim(f, 10), 0, "the reader went back up: nothing behind them is taken away");
});

test("hidden items and, when switched off, YouTube are left out", () => {
  const items = [
    { ext_id: "1", source: "youtube" },
    { ext_id: "2", source: "commons" },
    { ext_id: "3", source: "commons" },
  ];
  assert.deepEqual(
    usable(items, { 3: { hidden: true }, 2: { helped: "no" } }).map((m) => m.ext_id),
    ["1", "2"],
  );
  assert.deepEqual(
    usable(items, {}, { youtube: false }).map((m) => m.ext_id),
    ["2", "3"],
  );
});

test("media list: pages through, a reviewed copy replaces the title-only one, a new cloud database starts over, offline keeps what is there", async () => {
  const store = new MemoryStore(),
    m = (id, review = "title_only") => ({ ext_id: id, kind: "video", media: { type: "youtube" }, review });
  let epoch = 5,
    rows = [m("a"), m("b"), m("c")];
  const get = async (path) => {
    const since = +new URL(path, "http://x").searchParams.get("since"),
      page = rows.slice(since, since + 2);
    return {
      ok: true,
      json: async () => ({ epoch, items: page, cursor: since + page.length, more: since + 2 < rows.length }),
    };
  };
  const ids = async () => (await store.get("kv:media")).items.map((x) => x.ext_id + ":" + x.review[0]);
  assert.equal(await syncMedia(store, get), true);
  assert.deepEqual(await ids(), ["a:t", "b:t", "c:t"]);
  assert.equal(await syncMedia(store, get), false);
  rows = [...rows, { ...m("a"), review: "reviewed" }];
  assert.equal(await syncMedia(store, get), true);
  assert.deepEqual(await ids(), ["b:t", "c:t", "a:r"]);
  epoch = 6;
  rows = [m("z")];
  await syncMedia(store, get);
  assert.deepEqual(await ids(), ["z:t"]);
  await assert.rejects(
    syncMedia(store, async () => {
      throw new Error("offline");
    }),
  );
  assert.deepEqual(await ids(), ["z:t"]);
});

test("muted autoplay: Wi-Fi only by default; unknown connection, data saver, less motion and Calm all mean tap to play", () => {
  assert.equal(autoplayAllowed({ connection: "wifi" }), true);
  assert.equal(autoplayAllowed({ connection: "ethernet" }), true);
  for (const c of [null, undefined, "cellular", "unknown", "none", "other"])
    assert.equal(autoplayAllowed({ connection: c }), false, String(c));
  assert.equal(autoplayAllowed({ setting: "any", connection: "cellular" }), true);
  assert.equal(autoplayAllowed({ setting: "any" }), true);
  assert.equal(autoplayAllowed({ setting: "off", connection: "wifi" }), false);
  for (const no of [{ saveData: true }, { reducedMotion: true }, { appMotion: "reduce" }, { calm: true }])
    for (const setting of ["wifi", "any"])
      assert.equal(autoplayAllowed({ setting, connection: "wifi", ...no }), false, JSON.stringify(no));
});

test("review words: each kind says what was done; an unknown one never claims a review", () => {
  assert.equal(reviewOf({ review: "title_only" }).short, "Not reviewed");
  assert.equal(reviewOf({ review: "transcript" }).short, "Transcript reviewed");
  for (const r of ["constructor", "something_new", undefined]) assert.equal(reviewOf({ review: r }), REVIEW.title_only);
});

test("YouTube frames: the no-cookie player for a plain id only", () => {
  const u = new URL(ytSrc("dQw4w9WgXcQ", { muted: true }));
  assert.equal(u.origin, "https://www.youtube-nocookie.com");
  assert.equal(u.searchParams.get("mute"), "1");
  assert.equal(u.searchParams.get("enablejsapi"), "1");
  assert.equal(u.searchParams.has("origin"), false);
  const w = new URL(ytSrc("dQw4w9WgXcQ", { origin: "https://my.example" }));
  assert.deepEqual([w.searchParams.get("mute"), w.searchParams.get("origin")], ["0", "https://my.example"]);
  for (const bad of ["", null, "short", "dQw4w9WgXcQ?x=1", "../../evil/aa", "dQw4w9WgXcQQ"])
    assert.equal(ytSrc(bad), null);
  assert.deepEqual([clock(0), clock(75.9), clock(NaN)], ["0:00", "1:15", "0:00"]);
});

test("due recalls come first in a new feed, right after the card in view later on, and never twice", () => {
  const S = newState("d"),
    k = () => feedOf(S, "mix").order.map((o) => o.k);
  append(S, "mix", ["a:1", "m:1"]);
  assert.equal(addRecalls(S, "mix", ["r:1", "r:2"]), 2);
  assert.deepEqual(k(), ["r:1", "r:2", "a:1", "m:1"], "cards loaded before the page was shown do not push them out");
  feedOf(S, "mix").at = feedOf(S, "mix").order[2].u;
  assert.equal(addRecalls(S, "mix", ["r:1", "r:2", "r:3"]), 1);
  assert.deepEqual(k(), ["r:1", "r:2", "a:1", "r:3", "m:1"]);
});

test("cards from before a refresh do not come straight back after it", () => {
  const S = newState("d"),
    pools = { a: [], v: ks("v", 60), p: [] },
    rng = rngOf(5);
  append(S, "videos", nextKeys("videos", pools, [], 16, rng));
  const old = feedOf(S, "videos").order.map((o) => o.k);
  replaced(S, "videos", nextKeys("videos", pools, lately(feedOf(S, "videos")), 4, rng));
  assert.deepEqual(lately(feedOf(S, "videos")).slice(0, 16), old);
  assert.ok(nextKeys("videos", pools, lately(feedOf(S, "videos")), 4, rng).every((x) => !old.includes(x)));
  for (let i = 0; i < 30; i++) replaced(S, "videos", ks("v", 8));
  assert.ok(lately(feedOf(S, "videos")).length <= 100, "and that memory stays small");
});

test("press and hold ends when the finger lifts or starts a card swipe, even after the pager took the finger over", async () => {
  const win = new EventTarget(),
    area = new EventTarget(),
    calls = [],
    pt = (type, x, y) => Object.assign(new Event(type), { pointerId: 1, clientX: x, clientY: y }),
    wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const down = () => {
    const e = pt("pointerdown", 50, 50);
    Object.defineProperty(e, "target", { value: { closest: () => null } });
    area.dispatchEvent(e);
  };
  globalThis.addEventListener = win.addEventListener.bind(win);
  globalThis.removeEventListener = win.removeEventListener.bind(win);
  try {
    gestures(area, {
      tap() {},
      twice() {},
      hold: (on) => {
        calls.push(on);
      },
    });
    down();
    win.dispatchEvent(pt("pointermove", 50, 41));
    await wait(500);
    win.dispatchEvent(pt("pointerup", 50, 41));
    assert.deepEqual(calls, [], "a slow swipe is not a hold");
    down();
    await wait(500);
    assert.deepEqual(calls, [true]);
    win.dispatchEvent(pt("pointerup", 50, 50));
    assert.deepEqual(calls, [true, false], "the speed goes back although this area never heard the finger lift");
  } finally {
    delete globalThis.addEventListener;
    delete globalThis.removeEventListener;
  }
});

test("two quick taps are one double-tap and never a tap; slow ones are two taps; buttons keep theirs; a swipe drops the tap before it", async () => {
  const win = new EventTarget(),
    area = new EventTarget(),
    wait = (ms) => new Promise((r) => setTimeout(r, ms));
  let log = [];
  const send = (type, button = false, y = 50) => {
    const e = Object.assign(new Event(type), { pointerId: 1, clientX: 50, clientY: y });
    Object.defineProperty(e, "target", { value: { closest: () => (button ? {} : null) } });
    (type === "pointermove" ? win : area).dispatchEvent(e);
  };
  const run = async (f) => {
    log = [];
    await f();
    await wait(700);
    return log.join();
  };
  globalThis.addEventListener = win.addEventListener.bind(win);
  globalThis.removeEventListener = win.removeEventListener.bind(win);
  try {
    gestures(area, { tap: () => log.push("tap"), twice: () => log.push("twice") });
    assert.equal(
      await run(async () => {
        send("click");
        await wait(100);
        send("click");
      }),
      "twice",
    );
    assert.equal(
      await run(async () => {
        send("click");
        await wait(80);
        send("click");
        await wait(80);
        send("click");
      }),
      "twice",
      "a third quick tap adds nothing",
    );
    assert.equal(
      await run(async () => {
        send("click");
        await wait(420);
        send("click");
      }),
      "tap,tap",
    );
    assert.equal(
      await run(async () => {
        send("click", true);
        await wait(80);
        send("click", true);
      }),
      "",
    );
    assert.equal(
      await run(async () => {
        send("click", true);
        await wait(80);
        send("click");
      }),
      "",
      "Play hides itself: the second tap of a double-tap on it lands on the picture",
    );
    assert.equal(
      await run(async () => {
        send("click");
        send("pointerdown");
        send("pointermove", false, 90);
      }),
      "",
      "swiped away: not paused or started behind your back",
    );
  } finally {
    delete globalThis.addEventListener;
    delete globalThis.removeEventListener;
  }
});

test("YouTube's own mute button is heard only once it plays; a refused start is told once; nonsense and silence change nothing", () => {
  const log = [],
    ears = () => ytEars({ sound: (m) => log.push(m), refused: () => log.push("refused") });
  let e = ears();
  for (const junk of [
    null,
    5,
    "x",
    {},
    { info: null },
    { info: "a" },
    { info: { muted: "yes", playerState: "1" } },
    { event: "onStateChange" },
  ])
    e.hear(junk);
  e.hear({ event: "initialDelivery", info: { muted: false, playerState: -1 } });
  e.hear({ event: "infoDelivery", info: { muted: true } }); // still setting itself up
  e.hear({ event: "infoDelivery", info: { playerState: 1 } });
  e.hear({ event: "infoDelivery", info: { muted: true } });
  assert.deepEqual(log, []);
  e.hear({ event: "infoDelivery", info: { muted: false, volume: 100 } });
  e.hear({ event: "infoDelivery", info: { muted: false } });
  e.hear({ event: "infoDelivery", info: { muted: true } });
  assert.deepEqual(log, [false, true]);
  e.late();
  assert.equal(log.length, 2, "it plays: not refused");
  log.length = 0;
  e = ears();
  e.hear({ event: "onAutoplayBlocked" });
  e.late();
  assert.deepEqual(log, ["refused"]);
  log.length = 0;
  e = ears();
  e.hear({ event: "onStateChange", info: 3 });
  e.late();
  assert.deepEqual(log, [], "a slow connection is not a refusal");
});
