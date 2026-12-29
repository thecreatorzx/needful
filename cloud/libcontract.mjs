// Library contract tests: any store (in-memory, D1) must pass these unchanged.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { handle, extId, canon, LIB } from "./library.js";
import { MemoryRate } from "./core.js";

const OWNER = "owner-token-123",
  ROUTINE = "routine-token-456";
const cases = JSON.parse(readFileSync(new URL("../tests/fixtures/digest/cases.json", import.meta.url), "utf8"));
const good = cases.find((c) => c.name === "good"),
  badNumber = cases.find((c) => c.name === "invented_number");
const SOURCE_PHRASE = "graph database across 1,200 servers"; // appears only in the article text

async function item(c, url, extra = {}) {
  return {
    ext_id: await extId(url),
    url,
    title: "A story",
    publisher: "Example Blog",
    published: "2026-12-07",
    source_text: c.text,
    parts: c.raw.parts,
    fact: c.raw.fact,
    action: c.raw.action,
    questions: c.raw.questions,
    ...extra,
  };
}
const post = (o) => ({ method: "POST", body: JSON.stringify(o) });

export function runLibrary(label, makeStore, dump) {
  const host = (opts = {}) => {
    const store = makeStore();
    const call = (path, init = {}, tok = OWNER) =>
      handle(
        new Request("https://x.test" + path, {
          ...init,
          headers: { authorization: "Bearer " + tok, ...(init.headers || {}) },
        }),
        { store, ownerToken: OWNER, libraryToken: ROUTINE, rate: new MemoryRate(1000), ...opts },
      );
    return { store, call };
  };

  test(`[${label}] a good item is approved at once, with no laptop involved, and the owner can read it`, async () => {
    const { call } = host(),
      it = await item(good, "https://blog.example/a");
    const r = await (await call("/v1/library/submit", post({ items: [it] }), ROUTINE)).json();
    assert.deepEqual(r.approved, [it.ext_id]);
    assert.deepEqual(r.rejected, []);
    const a = await (await call("/v1/library/approved?since=0")).json();
    assert.equal(a.items.length, 1);
    assert.equal(a.items[0].parts.length, 3);
    assert.equal(a.items[0].publisher, "Example Blog");
    assert.equal(a.cursor, 1);
    assert.equal((await (await call("/v1/library/approved?since=" + a.cursor)).json()).items.length, 0);
    assert.deepEqual(await (await call("/v1/library/stats")).json(), {
      approved: 1,
      rejected: 0,
      last_submit: a.items.length ? (await (await call("/v1/library/stats")).json()).last_submit : null,
    });
  });

  test(`[${label}] the article text is checked and DROPPED: it is never stored`, async () => {
    const { call, store } = host();
    await call("/v1/library/submit", post({ items: [await item(good, "https://blog.example/a")] }), ROUTINE);
    assert.ok(!dump(store).includes(SOURCE_PHRASE));
  });

  test(`[${label}] an unfaithful PART is dropped; the item is approved only if enough good parts remain`, async () => {
    const { call, store } = host(),
      it = await item(badNumber, "https://blog.example/n");
    const r = await (await call("/v1/library/submit", post({ items: [it] }), ROUTINE)).json();
    assert.deepEqual(r.approved, [it.ext_id]); // 3 good parts remain after the invented one is dropped
    const a = await (await call("/v1/library/approved?since=0")).json();
    assert.equal(a.items[0].parts.length, 3);
    assert.ok(!JSON.stringify(a).includes("80%"));
    assert.ok(!dump(store).includes(SOURCE_PHRASE));
  });

  test(`[${label}] a mostly unfaithful item is rejected with reason codes only, and never shown`, async () => {
    const { call, store } = host();
    const c = {
      ...badNumber,
      raw: {
        ...badNumber.raw,
        parts: badNumber.raw.parts.slice(0, 3).map((p) => ({ ...p, body: p.body.replace("35%", "80%") })),
      },
    };
    const it = await item(c, "https://blog.example/m");
    const r = await (await call("/v1/library/submit", post({ items: [it] }), ROUTINE)).json();
    assert.deepEqual(r.approved, []);
    assert.equal(r.rejected.length, 1);
    assert.ok(r.rejected[0].reasons.includes("number_not_in_source"));
    assert.equal((await (await call("/v1/library/approved?since=0")).json()).items.length, 0);
    assert.ok(!dump(store).includes(SOURCE_PHRASE) && !dump(store).includes("80%"));
  });

  test(`[${label}] too few usable parts rejects the whole item`, async () => {
    const { call } = host(),
      c = cases.find((x) => x.name === "too_few_parts"),
      it = await item(c, "https://blog.example/f");
    const r = await (await call("/v1/library/submit", post({ items: [it] }), ROUTINE)).json();
    assert.equal(r.rejected.length, 1);
    assert.equal((await (await call("/v1/library/approved")).json()).items.length, 0);
  });

  test(`[${label}] the same url again is a duplicate`, async () => {
    const { call } = host(),
      it = await item(good, "https://blog.example/a");
    await call("/v1/library/submit", post({ items: [it] }), ROUTINE);
    assert.deepEqual((await (await call("/v1/library/submit", post({ items: [it] }), ROUTINE)).json()).duplicates, [
      it.ext_id,
    ]);
  });

  test(`[${label}] the same article never repeats: other link forms, same title, "known" check, and across runs`, async () => {
    const { call } = host(),
      sub = async (it) => await (await call("/v1/library/submit", post({ items: [it] }), ROUTINE)).json();
    const a = await item(good, "https://blog.example/post-1");
    assert.equal((await sub(a)).approved.length, 1);
    for (const u of [
      "http://www.blog.example/post-1/",
      "https://BLOG.example/post-1?utm_source=x&fbclid=y#top",
      "https://blog.example/post-1?",
    ]) {
      const r = await sub({ ...a, url: u, ext_id: undefined, title: "Another title " + u.length });
      assert.deepEqual([r.approved.length, r.duplicates.length], [0, 1], u);
    }
    const t = await sub({ ...a, url: "https://blog.example/other-path", ext_id: undefined, title: "  A  STORY!! " });
    assert.deepEqual([t.approved.length, t.duplicates.length], [0, 1]); // same title and publisher, different link
    const first = await item(good, "https://blog.example/post-2", { title: "Brand new" });
    const twice = await (await call("/v1/library/submit", post({ items: [first, { ...first }] }), ROUTINE)).json();
    assert.deepEqual([twice.approved.length, twice.duplicates.length], [1, 1]); // repeated inside one batch
    const k = await (
      await call(
        "/v1/library/known",
        post({
          entries: [
            { url: "http://blog.example/post-1/", title: "x", publisher: "Example Blog" },
            { url: "https://blog.example/fresh", title: "Fresh one", publisher: "Example Blog" },
            { url: "https://blog.example/zzz", title: "a story", publisher: "example blog" },
          ],
        }),
        ROUTINE,
      )
    ).json();
    assert.deepEqual(k.known, [0, 2]);
    assert.equal((await call("/v1/library/known", post({ entries: [] }), ROUTINE)).status, 400);
    const many = (n) => post({ entries: Array.from({ length: n }, (_, i) => ({ url: "https://blog.example/m" + i })) });
    assert.equal((await call("/v1/library/known", many(LIB.known), ROUTINE)).status, 200);
    const over = await call("/v1/library/known", many(LIB.known + 1), ROUTINE);
    assert.deepEqual([over.status, await over.json()], [400, { error: "too many entries: max 100 per request" }]);
    assert.equal((await call("/v1/library/known", post({ entries: [{ url: "x" }] }), "wrong")).status, 401);
    assert.equal(canon("https://a.example/p/?b=2&a=1&utm_x=3"), "https://a.example/p?a=1&b=2");
    assert.equal((await (await call("/v1/library/stats")).json()).approved, 2);
  });

  test(`[${label}] a rejected article can be corrected and resent; /known lists it, submit does not call it a duplicate`, async () => {
    const { call } = host(),
      sub = async (it) => (await call("/v1/library/submit", post({ items: [it] }), ROUTINE)).json();
    const u = "https://blog.example/retry",
      few = cases.find((x) => x.name === "too_few_parts"),
      bad = await item(few, u, { title: "Retry me" });
    assert.equal((await sub(bad)).rejected.length, 1);
    const again = await sub(bad); // same failure: reported again with its reasons, not "duplicate"
    assert.deepEqual([again.rejected.length, again.duplicates.length], [1, 0]);
    assert.ok(again.rejected[0].reasons.length > 0);
    const k = await (
      await call(
        "/v1/library/known",
        post({ entries: [{ url: u, title: "Retry me", publisher: "Example Blog" }] }),
        ROUTINE,
      )
    ).json();
    assert.deepEqual(k.known, [0]); // later runs do not spend pages on it
    const fixed = await sub(await item(good, u, { title: "Retry me" }));
    assert.deepEqual([fixed.approved.length, fixed.duplicates.length], [1, 0]); // the corrected rewrite is checked and approved
    assert.equal((await sub(await item(good, u, { title: "Retry me" }))).duplicates.length, 1); // now it IS a duplicate
  });

  test(`[${label}] approved items carry the server's own signals; what the routine reports is kept as reported and cleaned`, async () => {
    const { call } = host(),
      sub = async (it) => (await call("/v1/library/submit", post({ items: [it] }), ROUTINE)).json();
    const a = await item(good, "https://www.news.example/a/?utm_source=x", { author: "Ada Lovelace", cites: 4 });
    const b = await item(good, "https://other.example/b", { title: "Other", author: "x".repeat(300), cites: -5 });
    const c = await item(good, "https://third.example/c", {
      title: "Third",
      author: "bad \u0000 char",
      cites: "many",
      published: null,
    });
    for (const it of [a, b, c]) assert.equal((await sub(it)).approved.length, 1);
    const items = (await (await call("/v1/library/approved?since=0")).json()).items;
    const sg = (n) => items.find((x) => x.url.includes(n)).signals;
    assert.equal(sg("news.example").domain, "news.example"); // from the canonical link, never from the free-text publisher
    assert.deepEqual(
      [sg("news.example").sent, sg("news.example").kept > 0, sg("news.example").dated],
      [good.raw.parts.length, true, true],
    );
    assert.deepEqual(sg("news.example").reported, { author: true, cites: 4 });
    assert.deepEqual(sg("other.example").reported, { author: false, cites: null }); // too long / negative: ignored, not rejected
    assert.deepEqual(
      [sg("third.example").reported, sg("third.example").dated],
      [{ author: false, cites: null }, false],
    );
  });

  test(`[${label}] storage is versioned and self-describing: signals carry versions and a source fingerprint, claims are checked against the article, the library has a stable epoch`, async () => {
    const { call } = host(),
      sub = async (it) => (await call("/v1/library/submit", post({ items: [it] }), ROUTINE)).json();
    const word = good.text.match(/\d[\d,]*/)[0]; // a figure that really is in the article
    const it = await item(good, "https://blog.example/claims", {
      claims: [
        { text: "A real figure from the article", figure: word, cited_url: "https://source.example/report" },
        { text: "A made-up figure", figure: "98765432", cited_url: null },
        { text: "Insecure link is dropped", figure: word, cited_url: "http://insecure.example/x" },
        { text: "Link to its own site is dropped", figure: word, cited_url: "https://www.blog.example/claims-again" },
        { text: "x".repeat(400), figure: word },
        "junk",
        null,
      ],
    });
    assert.equal((await sub(it)).approved.length, 1);
    const a = await (await call("/v1/library/approved?since=0")).json(),
      got = a.items[0];
    assert.equal(typeof a.epoch, "number");
    assert.equal((await (await call("/v1/library/approved?since=0")).json()).epoch, a.epoch); // stable across requests
    assert.equal(
      got.claims.length,
      1,
      "same figure twice, own-site link, long text, junk: only the first real claim survives",
    );
    assert.deepEqual(
      got.claims.map((c) => [c.figure, c.cited_url]),
      [[word, "https://source.example/report"]],
    );
    assert.deepEqual([got.signals.v, got.signals.rules, got.signals.source_chars], [2, 1, good.text.length]);
    assert.match(got.signals.source_hash, /^[0-9a-f]{24}$/);
  });

  test(`[${label}] the routine token reaches nothing but submit; other tokens reach nothing`, async () => {
    const { call } = host();
    assert.equal((await call("/v1/library/approved", {}, ROUTINE)).status, 401);
    assert.equal((await call("/v1/library/stats", {}, ROUTINE)).status, 401);
    assert.equal((await call("/v1/library/approved", {}, "wrong")).status, 401);
    assert.equal(
      (await call("/v1/library/submit", post({ items: [await item(good, "https://blog.example/z")] }), "wrong")).status,
      401,
    );
    assert.equal(
      (
        await handle(new Request("https://x.test/v1/library/approved"), {
          store: makeStore(),
          ownerToken: OWNER,
          libraryToken: ROUTINE,
        })
      ).status,
      401,
    );
    assert.equal(await handle(new Request("https://x.test/v1/pull"), { store: makeStore(), ownerToken: OWNER }), null);
  });

  test(`[${label}] hostile or malformed submissions are refused before any check`, async () => {
    const { call } = host(),
      g = await item(good, "https://blog.example/a");
    const bad = [
      { ...g, ext_id: "not-hex" },
      { ...g, url: "javascript:alert(1)", ext_id: await extId("javascript:alert(1)") },
      { ...g, source_text: "short" },
      { ...g, published: "yesterday" },
      { ...g, title: "x".repeat(LIB.title + 1) },
      { ...g, parts: [] },
      { ...g, parts: Array(LIB.parts + 1).fill(g.parts[0]) },
      { ...g, questions: [{ ...g.questions[0], options: Array(5).fill("a") }] },
      { ...g, title: "bad \u0000 char" },
      { ...g, source_text: "x".repeat(LIB.text + 1) },
      "not an object",
    ];
    for (const b of bad)
      assert.equal(
        (await call("/v1/library/submit", post({ items: [b] }), ROUTINE)).status,
        400,
        JSON.stringify(b).slice(0, 60),
      );
    assert.equal((await call("/v1/library/submit", { method: "POST", body: "{" }, ROUTINE)).status, 400);
    assert.equal((await call("/v1/library/submit", post({ items: [] }), ROUTINE)).status, 400);
    assert.equal(
      (await call("/v1/library/submit", post({ items: Array(LIB.items + 1).fill(g) }), ROUTINE)).status,
      400,
    );
    assert.equal((await call("/v1/library/approved?since=-1")).status, 400);
    assert.equal((await call("/v1/library/nothing")).status, 404);
  });

  test(`[${label}] old rejected items are purged and the rate limit holds`, async () => {
    const t0 = Date.now();
    let now = t0;
    const { call } = host({ now: () => now }),
      f = cases.find((x) => x.name === "too_few_parts");
    await call("/v1/library/submit", post({ items: [await item(f, "https://blog.example/old")] }), ROUTINE);
    assert.equal((await (await call("/v1/library/stats")).json()).rejected, 1);
    now = t0 + (LIB.rejectedDays + 1) * 86400000;
    await call("/v1/library/submit", post({ items: [await item(good, "https://blog.example/new")] }), ROUTINE);
    assert.equal((await (await call("/v1/library/stats")).json()).rejected, 0);
    const tight = host({ rate: new MemoryRate(2, () => 0) });
    await tight.call("/v1/library/stats");
    await tight.call("/v1/library/stats");
    assert.equal((await tight.call("/v1/library/stats")).status, 429);
  });
}
