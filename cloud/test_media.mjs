// Video and photo submissions: what the Worker accepts, refuses, stores and drops. Memory store and the real SQL.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { FILE_HOSTS, MemoryMediaStore, SOURCES, handle, onHost, parseCues, spoken } from "./media.js";
import { MemoryRate } from "./core.js";
import { makeD1 } from "./d1shim.mjs";
import { D1MediaStore, MEDIA_SQL } from "./worker/d1.js";
import worker from "./worker/index.js";

const OWNER = "owner-token-123",
  ROUTINE = "routine-token-456";
const say = [
  "The Moon pulls on the oceans and raises a bulge of water.",
  "Earth turns under that bulge about once a day.",
  "So most coasts see two high tides every 24 hours and 50 minutes.",
  "The Sun adds a smaller pull of its own.",
  "When both line up, the tides grow larger.",
];
const srt =
  "\uFEFF" +
  say
    .map(
      (t, i) =>
        `${i + 1}\r\n00:00:${String(i * 4).padStart(2, "0")},000 --> 00:00:${String(i * 4 + 4).padStart(2, "0")},000\r\n<i>${t}</i>\r\n`,
    )
    .join("\r\n");
const GOOD =
  "Ocean tides come from the pull of the Moon, which lifts water into a bulge. As our planet spins, shores pass through it, giving two high waters every 24 hours and 50 minutes. A lined up Sun makes them stronger.";
const video = (o = {}) => ({
  source: "nasa_images",
  kind: "video",
  url: "https://images.nasa.gov/details/tides-1",
  media_url: "https://images-assets.nasa.gov/video/tides-1/tides-1~medium.mp4",
  poster_url: "https://images-assets.nasa.gov/video/tides-1/tides-1~thumb.jpg",
  title: "What makes the tides",
  credit: "NASA Goddard",
  published: "2026-05-01",
  license: "Public domain (NASA)",
  duration: 24,
  width: 1280,
  height: 720,
  review: "transcript",
  transcript_from: "publisher_captions",
  lang: "en",
  captions: srt,
  summary: GOOD,
  ...o,
});
const photo = (o = {}) => ({
  source: "commons",
  kind: "photo",
  url: "https://commons.wikimedia.org/wiki/File:Heat_pump.svg",
  media_url: "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Heat_pump.svg/1280px-Heat_pump.svg.png",
  title: "How a heat pump works",
  credit: "Ada Example",
  license: "CC BY-SA 4.0",
  license_url: "https://creativecommons.org/licenses/by-sa/4.0/",
  review: "image_caption",
  caption_text:
    "Diagram of a heat pump: a compressor, two heat exchangers and an expansion valve move heat from a cold place to a warm one.",
  summary:
    "The drawing follows one loop of fluid. It is squeezed until hot, gives its warmth to a room, then expands, turns cold and picks up more heat outside before the round starts again.",
  ...o,
});
const tube = (o = {}) => ({
  source: "youtube",
  kind: "video",
  video_id: "abcDEF12345",
  channel_id: "UC" + "a".repeat(22),
  title: "But what is a neural network?",
  credit: "3Blue1Brown",
  published: "2026-10-05",
  review: "title_only",
  ...o,
});

for (const [label, make, dump] of [
  ["memory", () => new MemoryMediaStore(), (s) => JSON.stringify([...s.rows.values()])],
  ["d1", () => new D1MediaStore(makeD1()), (s) => JSON.stringify(s.db.raw.prepare("SELECT * FROM media_item").all())],
]) {
  const host = (now) => {
    const store = make();
    return {
      store,
      call: (path, body, tok = ROUTINE) =>
        handle(
          new Request("https://x.test/v1/media/" + path, {
            method: body === undefined ? "GET" : "POST",
            body: body === undefined ? undefined : JSON.stringify(body),
            headers: { authorization: "Bearer " + tok },
          }),
          { store, ownerToken: OWNER, libraryToken: ROUTINE, rate: new MemoryRate(1000), ...(now ? { now } : {}) },
        ),
    };
  };
  const items = async (h, since = 0) => (await h.call(`items?since=${since}`, undefined, OWNER)).json();
  const sub = async (h, ...its) => {
    const r = await h.call("submit", { items: its });
    return { status: r.status, ...(await r.json()) };
  };

  test(`[${label}] a reviewed video, a photo and a title-only YouTube video are stored with licence, credit and review`, async () => {
    const h = host(),
      r = await sub(h, video(), photo(), tube());
    assert.deepEqual([r.approved.length, r.rejected, r.duplicates], [3, [], []]);
    const [v, p, y] = (await items(h)).items;
    assert.deepEqual(
      [v.kind, v.review, v.transcript_from, v.license, v.credit, v.media.src.endsWith(".mp4"), v.captions.cues.length],
      ["video", "transcript", "publisher_captions", "Public domain (NASA)", "NASA Goddard", true, 5],
    );
    assert.deepEqual(
      [p.kind, p.review, p.license, p.license_url, p.captions],
      ["photo", "image_caption", "CC BY-SA 4.0", "https://creativecommons.org/licenses/by-sa/4.0/", null],
    );
    assert.deepEqual(
      [y.media, y.url, y.summary, y.review],
      [
        { type: "youtube", id: "abcDEF12345", channel: "UC" + "a".repeat(22), vertical: false },
        "https://www.youtube.com/watch?v=abcDEF12345",
        null,
        "title_only",
      ],
    );
    assert.ok(
      !dump(h.store).includes("two heat exchangers"),
      "the publisher's caption text is used for the check and dropped",
    );
  });

  test(`[${label}] the summary is checked against the captions: invented figures, invented names, copied runs and a wrong length are refused`, async () => {
    const h = host();
    for (const [summary, why] of [
      [GOOD.replace("24 hours", "36 hours"), "number_not_in_source"],
      [GOOD + " Professor Alan Turing and Marie Curie proved it.", "name_not_in_source"],
      [
        "In this clip we hear that " +
          say[0].toLowerCase() +
          " " +
          say[1].toLowerCase() +
          " That is all there is to it for now.",
        "copied_text",
      ],
      ["Tides, explained.", "length"],
    ]) {
      const r = await sub(h, video({ summary }));
      assert.deepEqual([r.approved.length, r.rejected[0].reasons], [0, [why]]);
    }
    assert.deepEqual(
      (await sub(h, video({ captions: "WEBVTT\n\n00:01.000 --> 00:02.000\nHello" }))).rejected[0].reasons,
      ["transcript_length"],
    );
    assert.equal((await items(h)).items.length, 0);
    assert.equal((await sub(h, video())).approved.length, 1, "a corrected one may be sent again");
  });

  test(`[${label}] hosts, licence, credit, review type and shape are strict; one bad item refuses the batch before anything is stored`, async () => {
    const h = host(),
      bad = {
        "bad media link": [
          video({ media_url: "http://images-assets.nasa.gov/a.mp4" }),
          video({ media_url: "https://images-assets.nasa.gov.evil.example/a.mp4" }),
          video({ media_url: "https://user@images-assets.nasa.gov/a.mp4" }),
          video({ media_url: "https://images-assets.nasa.gov:8443/a.mp4" }),
          video({ media_url: "https://images-assets.nasa.gov/a.html" }),
          video({ media_url: "https://upload.wikimedia.org/a.mp4" }),
          video({ media_url: "javascript:alert(1)//.mp4" }),
          photo({ media_url: "https://upload.wikimedia.org/a.png?x=1" }),
        ],
        "bad page link": [video({ url: "https://evil.example/x" })],
        "bad poster link": [video({ poster_url: "https://evil.example/x.jpg" })],
        "free licence required": [
          photo({ license: "CC BY-NC 4.0" }),
          photo({ license: "CC BY-ND 4.0" }),
          photo({ license: "All rights reserved" }),
          video({ license: undefined }),
        ],
        "bad licence link": [photo({ license_url: null }), photo({ license_url: "https://evil.example/" })],
        "credit required": [video({ credit: " " }), tube({ credit: undefined })],
        "bad review type": [
          video({ review: "image_caption" }),
          video({ review: undefined }),
          photo({ review: "title_only" }),
          video({ review: "constructor" }),
        ],
        "transcript required": [video({ captions: undefined })],
        "bad transcript source": [video({ transcript_from: "laptop" }), video({ transcript_from: undefined })],
        "image caption required": [photo({ caption_text: "short" })],
        "summary required": [video({ summary: undefined })],
        "bad date": [tube({ published: ["2026-10-05"] }), tube({ published: 20261005 })],
        "bad caption language": [video({ lang: ["en"] })],
        "bad video id": [
          tube({ video_id: "x" }),
          tube({ video_id: ["abcDEF12345"] }),
          tube({ video_id: 12345678901 }),
          tube({ video_id: "abc/DEF1234" }),
        ],
        "bad channel id": [tube({ channel_id: "@handle" }), tube({ channel_id: ["UC" + "a".repeat(22)] })],
        "youtube videos are title_only for now": [tube({ review: "transcript", summary: GOOD, captions: srt })],
        "title_only items carry no summary or captions": [tube({ summary: GOOD })],
        "bad duration": [video({ duration: 900 })],
        "bad source": [video({ source: "vimeo" })],
        "bad kind": [tube({ kind: "photo" })],
        "apod items need no_copyright_field": [
          photo({
            source: "nasa_apod",
            url: "https://apod.nasa.gov/apod/ap260101.html",
            media_url: "https://apod.nasa.gov/apod/image/2601/x.jpg",
            license: "Public domain (NASA)",
            license_url: null,
          }),
        ],
        "bad title": [video({ title: "x\u0000" })],
        "bad item": ["x"],
      };
    for (const [why, list] of Object.entries(bad))
      for (const it of list) {
        const r = await sub(h, photo(), it);
        assert.deepEqual([r.status, r.error, r.index], [400, why, 1], JSON.stringify(it).slice(0, 200));
      }
    assert.equal((await items(h)).items.length, 0);
    assert.equal((await sub(h, ...Array.from({ length: 21 }, () => tube()))).status, 400);
  });

  test(`[${label}] a file without a transcript may come in as title_only; promotional titles are refused`, async () => {
    const h = host(),
      plain = video({
        review: "title_only",
        summary: undefined,
        captions: undefined,
        transcript_from: undefined,
        duration: undefined,
      });
    assert.equal((await sub(h, plain)).approved.length, 1);
    assert.deepEqual((await sub(h, tube({ title: "50% off our course, buy now" }))).rejected[0].reasons, [
      "promotional_title",
    ]);
    const up = await sub(h, video());
    assert.deepEqual(
      [up.approved.length, up.duplicates.length],
      [1, 0],
      "a transcript review replaces a title-only entry",
    );
    const all = await items(h);
    assert.deepEqual([all.items.length, all.items[0].review], [1, "transcript"]);
    assert.equal(all.cursor, 2, "it is sent to the phone again");
    assert.equal((await sub(h, plain)).duplicates.length, 1, "never the other way round");
  });

  test(`[${label}] the same page, file, or title by the same author is a duplicate; known lists it, Shorts links included`, async () => {
    const h = host();
    await sub(h, photo(), tube());
    const r = await sub(
      h,
      photo({ url: "https://commons.wikimedia.org/wiki/File:Heat_pump.svg?utm_source=x#top" }),
      photo({ url: "https://commons.wikimedia.org/wiki/File:Other.svg", title: "Other" }),
      photo({
        url: "https://commons.wikimedia.org/wiki/File:B.svg",
        media_url: "https://upload.wikimedia.org/b.png",
        title: "how a HEAT pump works!",
      }),
      tube(),
    );
    assert.deepEqual([r.approved.length, r.duplicates.length], [0, 4]);
    assert.deepEqual(
      (
        await (
          await h.call("known", {
            urls: [
              "https://www.youtube.com/shorts/abcDEF12345",
              "https://www.youtube.com/watch?v=zzzzzzzzzzz",
              "https://commons.wikimedia.org/wiki/File:Heat_pump.svg",
            ],
          })
        ).json()
      ).known,
      [0, 2],
    );
    assert.equal((await h.call("known", { urls: ["https://evil.example/"] })).status, 400);
  });

  test(`[${label}] the routine token can submit and ask, nothing else; paging and purge work`, async () => {
    let t = 1e12;
    const h = host(() => t);
    for (const p of ["items", "stats"]) {
      assert.equal((await h.call(p)).status, 401);
      assert.equal((await h.call(p, undefined, "wrong")).status, 401);
    }
    assert.equal((await h.call("submit", { items: [tube()] }, "wrong")).status, 401);
    for (let i = 0; i < 6; i++)
      await sub(
        h,
        ...Array.from({ length: 20 }, (_, j) =>
          tube({ video_id: `v${String(i * 20 + j).padStart(10, "0")}`, title: `Lesson ${i * 20 + j}` }),
        ),
      );
    const a = await items(h),
      b = await items(h, a.cursor);
    assert.deepEqual(
      [a.items.length, a.more, b.items.length, b.more, a.epoch === b.epoch],
      [100, true, 20, false, true],
    );
    await sub(h, tube({ video_id: "promo000000", title: "Giveaway" }));
    assert.equal((await (await h.call("stats", undefined, OWNER)).json()).rejected, 1);
    t += 31 * 86400000;
    await sub(h, tube());
    assert.equal((await (await h.call("stats", undefined, OWNER)).json()).rejected, 0);
    assert.equal((await h.call("items?since=-1", undefined, OWNER)).status, 400);
  });
}

test("captions: SRT and VTT, with or without hours, settings, notes and rolling lines", () => {
  assert.deepEqual(
    parseCues(
      "WEBVTT\n\nNOTE hi\n\nSTYLE\n::cue{}\n\n1\n00:01.5 --> 00:02.000 align:start\n<v Bob>A &amp; B</v>\nmore\n\n1:00:00,000 --> 1:00:01,250\nEnd",
    ),
    [
      [1.5, 2, "A & B\nmore"],
      [3600, 3601.25, "End"],
    ],
  );
  assert.deepEqual(parseCues("not captions"), []);
  for (const junk of ["<", "{\\"]) {
    const t = performance.now();
    parseCues("00:01.000 --> 00:02.000\n" + junk.repeat(100000 / junk.length));
    assert.ok(performance.now() - t < 500, "hostile captions cannot use up the Worker's time");
  }
  assert.equal(
    spoken([
      [0, 1, "one"],
      [1, 2, "one\ntwo"],
      [2, 3, "two\nthree"],
    ]),
    "one two three",
  );
});

test("the page's security header names exactly the hosts the Worker accepts, and scripts stay our own", () => {
  const csp = Object.fromEntries(
    readFileSync(new URL("./app/_headers", import.meta.url), "utf8")
      .match(/Content-Security-Policy: (.*)/)[1]
      .split("; ")
      .map((d) => [d.split(" ")[0], d.split(" ").slice(1).sort()]),
  );
  assert.deepEqual(csp["media-src"], FILE_HOSTS.video.map((h) => "https://" + h).sort());
  assert.deepEqual(
    csp["img-src"],
    ["'self'", "data:", "https://i.ytimg.com", ...FILE_HOSTS.photo.map((h) => "https://" + h)].sort(),
  );
  assert.deepEqual(csp["frame-src"], ["https://www.youtube-nocookie.com"]);
  assert.deepEqual(csp["script-src"], ["'self'"]);
  assert.deepEqual(csp["connect-src"], ["'self'"]);
  for (const kind of ["video", "photo"])
    assert.deepEqual(
      [
        ...new Set(
          Object.values(SOURCES)
            .filter((s) => s.kinds.includes(kind))
            .flatMap((s) => s.files),
        ),
      ].sort(),
      [...FILE_HOSTS[kind]].sort(),
    );
  assert.equal(onHost("https://images-assets.nasa.gov/a", ["images-assets.nasa.gov"]), true);
});

test("[worker] the endpoint is reachable through the real Worker; a database without the table says so and breaks nothing else", async () => {
  const env = { DB: makeD1(), TOKEN: OWNER, LIBRARY_TOKEN: ROUTINE },
    get = (p, tok = OWNER) =>
      worker.fetch(new Request("https://x.test" + p, { headers: { authorization: "Bearer " + tok } }), env);
  assert.equal((await get("/v1/media/items")).status, 200);
  assert.equal((await get("/v1/media/items", ROUTINE)).status, 401);
  env.DB.raw.exec("DROP TABLE media_item");
  const r = await get("/v1/media/items");
  assert.equal(r.status, 503);
  assert.match((await r.json()).error, /schema\.sql/);
  assert.equal((await get("/v1/library/stats")).status, 200);
});

test("[worker] a database without media_item: the Worker makes the table and its indexes itself, once, and only for media requests", async () => {
  const db = makeD1({ media: false }),
    env = { DB: db, TOKEN: OWNER, LIBRARY_TOKEN: ROUTINE },
    prepare = db.prepare;
  let made = 0,
    broken = false;
  db.prepare = (q) => {
    if (/^CREATE/.test(q)) {
      made++;
      if (broken) throw new Error("D1 is busy");
    }
    return prepare(q);
  };
  const call = (path, tok, body) =>
    worker.fetch(
      new Request("https://x.test/v1/" + path, {
        method: body ? "POST" : "GET",
        body: body && JSON.stringify(body),
        headers: { authorization: "Bearer " + tok },
      }),
      env,
    );
  const have = () =>
    db.raw
      .prepare("SELECT name FROM sqlite_master WHERE tbl_name='media_item' AND sql IS NOT NULL ORDER BY name")
      .all()
      .map((r) => r.name);
  assert.equal((await call("library/approved?since=0", OWNER)).status, 200);
  assert.deepEqual([have(), made], [[], 0], "articles do not touch it");
  broken = true;
  await call("media/items?since=0", OWNER).catch(() => {});
  assert.equal(made, 1);
  assert.equal((await call("library/approved?since=0", OWNER)).status, 200, "articles work while it fails");
  broken = false;
  const r = await (await call("media/submit", ROUTINE, { items: [photo()] })).json();
  assert.equal(r.approved.length, 1, "tried again, and stored");
  assert.deepEqual(have(), ["ix_media_file", "ix_media_status", "ix_media_title", "media_item"]);
  assert.equal((await (await call("media/items?since=0", OWNER)).json()).items.length, 1);
  assert.equal(made, 1 + MEDIA_SQL.length, "once per isolate");
});

test("[worker] the table the Worker makes is the one in schema.sql", () => {
  const flat = (q) => q.replace(/\s+/g, " ").trim(),
    schema = flat(readFileSync(new URL("./worker/schema.sql", import.meta.url), "utf8").replace(/--.*/g, ""));
  for (const q of MEDIA_SQL) assert.ok(schema.includes(flat(q) + ";"), q);
  assert.equal(MEDIA_SQL.length, (schema.match(/media_item\b/g) || []).length);
});
