// The Worker's real SQL, run through Node's built-in SQLite, against the same contract tests as the in-memory stores.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runContract } from "./contract.mjs";
import { runLibrary } from "./libcontract.mjs";
import { makeD1 } from "./d1shim.mjs";
import { D1Store, D1LibStore } from "./worker/d1.js";
import worker from "./worker/index.js";
import { extId, canon } from "./library.js";

runContract("d1", () => new D1Store(makeD1()));
let lastDb;
runLibrary(
  "d1",
  () => new D1LibStore((lastDb = makeD1())),
  () => JSON.stringify(lastDb.raw.prepare("SELECT * FROM library_item").all()),
);

test("[worker] routes sync and library calls by path, and unknown paths do not reach either", async () => {
  const env = { DB: makeD1(), TOKEN: "owner-token-123", LIBRARY_TOKEN: "routine-token-456" };
  const get = (p, tok) =>
    worker.fetch(new Request("https://x.test" + p, { headers: { authorization: "Bearer " + tok } }), env);
  assert.equal((await get("/v1/pull?since=0", "owner-token-123")).status, 200);
  assert.equal((await get("/v1/library/stats", "owner-token-123")).status, 200);
  assert.equal((await get("/v1/pull?since=0", "routine-token-456")).status, 401); // the routine token is no key to the sync records
  assert.equal((await get("/v1/library/stats", "routine-token-456")).status, 401);
  assert.equal((await worker.fetch(new Request("https://x.test/"), env)).status, 404);
  assert.equal(typeof (await extId("https://a.example")), "string");
});

// The three states a live database goes through: before the migration, part-filled, filled.
test("[worker] library lookups give the same answers before the migration, while old rows are filled, and after", async () => {
  const db = makeD1({ migrated: false }),
    env = { DB: db },
    store = new D1LibStore(db);
  const meta = async (i) => ({
    ext_id: await extId("https://a.example/" + i),
    url: "https://a.example/" + i,
    title: `Story, number ${i}!`,
    publisher: "Pub",
    published: null,
  });
  for (let i = 0; i < 150; i++) await store.put(await meta(i), i % 10 ? "approved" : "rejected", {}, [], 1000); // works without the column
  const ks = [];
  for (const i of [0, 1, 149, 500]) ks.push({ ...(await meta(i)), canon: "https://a.example/" + i });
  ks.push({
    ext_id: "x",
    url: "https://b.example/",
    canon: "https://b.example/",
    title: "  STORY number 7 ",
    publisher: "pub",
  });
  ks.push({
    ext_id: "y",
    url: "https://b.example/",
    canon: "https://b.example/",
    title: "Story number 10",
    publisher: "Pub",
  }); // rejected: no title match
  const answers = async () => [await store.knownMany(ks, true), await store.knownMany(ks, false)];
  const before = await answers();
  assert.deepEqual(before, [
    [true, true, true, false, true, false],
    [false, true, true, false, true, false],
  ]);
  await worker.scheduled({}, env); // no column yet: does nothing
  db.raw.exec(readFileSync(new URL("./worker/migrations/0002_title_key.sql", import.meta.url), "utf8"));
  const missing = () => db.raw.prepare("SELECT COUNT(*) n FROM library_item WHERE title_key IS NULL").get().n;
  assert.equal(await store.keysReady(), false);
  await worker.scheduled({}, env);
  assert.equal(missing(), 50);
  assert.equal(await store.keysReady(), false);
  assert.deepEqual(await answers(), before);
  await worker.scheduled({}, env);
  assert.equal(missing(), 0);
  assert.equal(await store.keysReady(), true);
  assert.deepEqual(await answers(), before);
});

test("[worker] 100 very long non-Latin links still fit D1's parameter limit", async () => {
  const env = { DB: makeD1(), TOKEN: "owner-token-123", LIBRARY_TOKEN: "routine-token-456" };
  const entries = Array.from({ length: 100 }, (_, i) => ({
    url: ("https://a.example/" + i + "/" + "\u4e1c".repeat(2000)).slice(0, 2000),
  }));
  const url = canon(entries[99].url);
  await new D1LibStore(env.DB).put(
    { ext_id: await extId(url), url, title: "Long", publisher: "Pub", published: null },
    "approved",
    {},
    [],
    1000,
  );
  const r = await worker.fetch(
    new Request("https://x.test/v1/library/known", {
      method: "POST",
      headers: { authorization: "Bearer routine-token-456" },
      body: JSON.stringify({ entries }),
    }),
    env,
  );
  assert.deepEqual([r.status, await r.json()], [200, { known: [99] }]);
});

test("[worker] a link with half an emoji in it is still found (same as binding it directly)", async () => {
  const store = new D1LibStore(makeD1()),
    url = "https://a.example/x?q=\ud800",
    c = canon(url);
  await store.put(
    { ext_id: "legacy", url, title: "Old row", publisher: "Pub", published: null },
    "approved",
    {},
    [],
    1000,
  );
  assert.deepEqual(
    await store.knownMany([{ ext_id: await extId(c), url, canon: c, title: null, publisher: null }], true),
    [true],
  );
});
