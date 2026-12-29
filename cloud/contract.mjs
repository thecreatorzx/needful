// The sync contract tests. Any host (in-memory, D1, a future one) must pass these unchanged.
import { test } from "node:test";
import assert from "node:assert/strict";
import { handle, LIMITS } from "./core.js";
import { MemoryRate } from "./core.js";
import { deriveKey, newSalt, encryptRecord, decryptRecord } from "./shared/crypto.js";

const TOKEN = "tok-1234567890",
  SECRET = "SECRET journal words";
const FAST = 1000;

export function runContract(label, makeStore) {
  const host = (opts = {}) => {
    const store = makeStore();
    const call = (path, init = {}, tok = TOKEN) =>
      handle(
        new Request("https://x.test" + path, {
          ...init,
          headers: { authorization: "Bearer " + tok, ...(init.headers || {}) },
        }),
        { store, token: TOKEN, ...opts },
      );
    return { store, call };
  };
  const rec = async (key, id, payload, t = 1000, extra = {}) => ({
    ...(await encryptRecord(key, { id, kind: "journal", v: 1, updated_at: t }, payload)),
    ...extra,
  });
  const push = (call, records) => call("/v1/push", { method: "POST", body: JSON.stringify({ records }) });
  let keyP;
  const key = () => (keyP ||= deriveKey("pass one", newSalt(), FAST));

  test(`[${label}] push then pull returns records oldest first, with a cursor for the next pull`, async () => {
    const { call } = host(),
      k = await key();
    const r = await (await push(call, [await rec(k, "j-1", { t: "a" }), await rec(k, "j-2", { t: "b" })])).json();
    assert.deepEqual(r.accepted, ["j-1", "j-2"]);
    assert.deepEqual(r.stale, []);
    const p = await (await call("/v1/pull?since=0")).json();
    assert.deepEqual(
      p.records.map((x) => x.id),
      ["j-1", "j-2"],
    );
    assert.equal(p.more, false);
    assert.equal(await decryptRecord(k, p.records[0]).then((x) => x.t), "a");
    await push(call, [await rec(k, "j-3", { t: "c" })]);
    const q = await (await call("/v1/pull?since=" + p.cursor)).json();
    assert.deepEqual(
      q.records.map((x) => x.id),
      ["j-3"],
    ); // only what is new since the cursor
  });

  test(`[${label}] the same push twice changes nothing; an older write never beats a newer one`, async () => {
    const { call } = host(),
      k = await key();
    const r1 = await rec(k, "j-1", { t: "new" }, 2000);
    await push(call, [r1]);
    const c1 = (await (await call("/v1/pull?since=0")).json()).cursor;
    await push(call, [r1]);
    assert.equal((await (await call("/v1/pull?since=0")).json()).cursor, c1);
    const old = await rec(k, "j-1", { t: "old" }, 1000);
    const r = await (await push(call, [old])).json();
    assert.deepEqual(r.stale, ["j-1"]);
    const p = await (await call("/v1/pull?since=0")).json();
    assert.equal((await decryptRecord(k, p.records[0])).t, "new");
  });

  test(`[${label}] a deletion travels as a record with no data`, async () => {
    const { call } = host(),
      k = await key();
    await push(call, [await rec(k, "j-1", { t: "x" }, 1000)]);
    await push(call, [{ id: "j-1", kind: "journal", v: 1, updated_at: 2000, iv: "", ct: "", deleted: true }]);
    const p = await (await call("/v1/pull?since=0")).json();
    assert.equal(p.records.length, 1);
    assert.equal(p.records[0].deleted, true);
  });

  test(`[${label}] a device away for a month catches up completely, page by page, nothing expired`, async () => {
    const { call } = host(),
      k = await key();
    for (let i = 0; i < 4; i++)
      await push(
        call,
        await Promise.all(Array.from({ length: 60 }, (_, j) => rec(k, `r-${i}-${j}`, { n: j }, 1000 + i))),
      );
    let since = 0,
      got = 0,
      pages = 0;
    for (;;) {
      const p = await (await call(`/v1/pull?since=${since}&limit=${LIMITS.page}`)).json();
      got += p.records.length;
      since = p.cursor;
      pages++;
      if (!p.more) break;
    }
    assert.equal(got, 240);
    assert.ok(pages >= 2);
  });

  test(`[${label}] nothing in storage is plaintext, and a record cannot be moved to another id`, async () => {
    const { call, store } = host(),
      k = await key();
    await push(call, [await rec(k, "j-1", { text: SECRET })]);
    const p = await (await call("/v1/pull?since=0")).json();
    assert.ok(!JSON.stringify(p).includes(SECRET) && !JSON.stringify(p).includes("journal words"));
    const moved = { ...p.records[0], id: "j-2" };
    await assert.rejects(decryptRecord(k, moved)); // the ciphertext is bound to its own id
    if (store.rows) assert.ok(!JSON.stringify([...store.rows.values()]).includes(SECRET));
  });

  test(`[${label}] refuses bad ids, kinds, versions, non-base64 data, big or empty batches, and unknown paths`, async () => {
    const { call } = host(),
      k = await key(),
      good = await rec(k, "j-1", { t: "x" });
    const bad = [
      { ...good, id: "../x" },
      { ...good, kind: "shell" },
      { ...good, v: 0 },
      { ...good, updated_at: -1 },
      { ...good, ct: "plain text journal!" },
      { ...good, iv: "AAAA" },
      { ...good, deleted: true },
    ];
    for (const b of bad) assert.equal((await push(call, [b])).status, 400, JSON.stringify(b).slice(0, 50));
    assert.equal((await push(call, [])).status, 400);
    assert.equal((await push(call, Array(LIMITS.batch + 1).fill(good))).status, 400);
    assert.equal((await call("/v1/pull?since=-5")).status, 400);
    assert.equal((await call("/v1/nothing")).status, 404);
  });

  test(`[${label}] auth, rate limit and response headers`, async () => {
    const { call } = host();
    assert.equal((await call("/v1/pull?since=0", {}, "nope")).status, 401);
    assert.equal(
      (await handle(new Request("https://x.test/v1/pull"), { store: makeStore(), token: TOKEN })).status,
      401,
    );
    assert.equal(
      (
        await handle(new Request("https://x.test/v1/pull", { headers: { authorization: "Bearer " } }), {
          store: makeStore(),
          token: "",
        })
      ).status,
      401,
    );
    const t = host({ rate: new MemoryRate(2, () => 0) });
    await t.call("/v1/pull");
    await t.call("/v1/pull");
    assert.equal((await t.call("/v1/pull")).status, 429);
    const h = (await call("/v1/pull")).headers;
    assert.equal(h.get("cache-control"), "no-store");
    assert.equal(h.get("x-content-type-options"), "nosniff");
    assert.match(h.get("content-security-policy"), /default-src 'none'/);
  });

  test(`[${label}] the key salt and passphrase check are set once, readable by the owner, and validated`, async () => {
    const { call } = host(),
      salt = "AAAAAAAAAAAAAAAAAAAAAA==",
      check = { iv: "AAAAAAAAAAAAAAAA", ct: "A".repeat(32) };
    assert.equal((await call("/v1/meta")).status, 404);
    const put = (b) => call("/v1/meta", { method: "PUT", body: JSON.stringify(b) });
    assert.equal((await put({ salt: "short", iterations: 600000, check })).status, 400);
    assert.equal((await put({ salt, iterations: 10, check })).status, 400);
    assert.equal((await put({ salt, iterations: 600000 })).status, 400); // the check is required
    assert.equal((await put({ salt, iterations: 600000, check: { iv: "x", ct: "y" } })).status, 400);
    assert.equal((await put({ salt, iterations: 600000, check })).status, 200);
    assert.equal((await put({ salt: "BBBBBBBBBBBBBBBBBBBBBB==", iterations: 600000, check })).status, 409); // never replaced
    assert.deepEqual(await (await call("/v1/meta")).json(), { salt, iterations: 600000, check });
    assert.equal((await call("/v1/meta", {}, "nope")).status, 401);
  });

  test(`[${label}] command and result records travel like any other record`, async () => {
    const { call } = host(),
      k = await key();
    const cmd = await encryptRecord(
      k,
      { id: "cmd-1", kind: "command", v: 1, updated_at: 5 },
      { type: "journal.save", args: {} },
    );
    const res = await encryptRecord(k, { id: "res-cmd-1", kind: "result", v: 1, updated_at: 6 }, { status: "done" });
    assert.deepEqual((await (await push(call, [cmd, res])).json()).accepted, ["cmd-1", "res-cmd-1"]);
  });

  test(`[${label}] crypto: wrong passphrase and tampering fail`, async () => {
    const salt = newSalt(),
      k = await deriveKey("pass one", salt, FAST),
      bad = await deriveKey("pass two", salt, FAST);
    const r = await rec(k, "j-1", { t: SECRET });
    await assert.rejects(decryptRecord(bad, r));
    await assert.rejects(decryptRecord(k, { ...r, ct: r.ct.slice(0, -4) + "AAAA" }));
    await assert.rejects(decryptRecord(k, { ...r, kind: "day" })); // kind and version are bound too
  });
}
