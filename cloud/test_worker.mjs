// The Worker's real SQL, run through Node's built-in SQLite, against the same contract tests as the in-memory stores.
import { test } from "node:test";
import assert from "node:assert/strict";
import { runContract } from "./contract.mjs";
import { runLibrary } from "./libcontract.mjs";
import { makeD1 } from "./d1shim.mjs";
import { D1Store, D1LibStore } from "./worker/d1.js";
import worker from "./worker/index.js";
import { extId } from "./library.js";

runContract("d1", () => new D1Store(makeD1()));
let lastDb;
runLibrary("d1", () => new D1LibStore((lastDb = makeD1())), () => JSON.stringify(lastDb.raw.prepare("SELECT * FROM library_item").all()));

test("[worker] routes sync and library calls by path, and unknown paths do not reach either", async () => {
  const env = { DB: makeD1(), TOKEN: "owner-token-123", LIBRARY_TOKEN: "routine-token-456" };
  const get = (p, tok) => worker.fetch(new Request("https://x.test" + p, { headers: { authorization: "Bearer " + tok } }), env);
  assert.equal((await get("/v1/pull?since=0", "owner-token-123")).status, 200);
  assert.equal((await get("/v1/library/stats", "owner-token-123")).status, 200);
  assert.equal((await get("/v1/pull?since=0", "routine-token-456")).status, 401); // the routine token is no key to the sync records
  assert.equal((await get("/v1/library/stats", "routine-token-456")).status, 401);
  assert.equal((await worker.fetch(new Request("https://x.test/"), env)).status, 404);
  assert.equal(typeof (await extId("https://a.example")), "string");
});
