// Run:  node --test spike/s0/test_s0.mjs   (no packages needed)
import { test } from "node:test";
import assert from "node:assert/strict";
import { deriveKey, newSalt, encrypt, decrypt } from "./page/crypto.js";
import worker from "./worker/index.js";

const SECRET = "SECRET journal words";
const FAST = 1000; // iterations only for test speed; production uses ITERATIONS

test("round trip with the right passphrase", async () => {
  const salt = newSalt(), key = await deriveKey("pass one", salt, FAST);
  assert.equal(await decrypt(key, await encrypt(key, SECRET)), SECRET);
});

test("wrong passphrase and tampered data both fail", async () => {
  const salt = newSalt(), key = await deriveKey("pass one", salt, FAST), bad = await deriveKey("pass two", salt, FAST);
  const rec = await encrypt(key, SECRET);
  await assert.rejects(decrypt(bad, rec));
  await assert.rejects(decrypt(key, { ...rec, ct: rec.ct.slice(0, -4) + "AAAA" }));
});

test("a non-extractable key cannot be exported", async () => {
  const key = await deriveKey("pass one", newSalt(), FAST);
  await assert.rejects(globalThis.crypto.subtle.exportKey("raw", key));
});

test("same text encrypts differently each time (fresh IV)", async () => {
  const key = await deriveKey("pass one", newSalt(), FAST);
  const a = await encrypt(key, SECRET), b = await encrypt(key, SECRET);
  assert.notEqual(a.iv, b.iv);
  assert.notEqual(a.ct, b.ct);
});

// A tiny in-memory stand-in for D1, enough for the two queries the Worker runs.
function fakeEnv(token = "tok") {
  const rows = new Map();
  const stmt = (sql) => ({ bind: (...a) => ({
    run: async () => { rows.set(a[0], { body: a[1], updated_at: a[2] }); },
    first: async () => rows.get(a[0]) || null }) });
  return { TOKEN: token, DB: { prepare: stmt }, ASSETS: { fetch: async () => new Response("page") }, rows };
}
const call = (env, path, init = {}, tok = "tok") =>
  worker.fetch(new Request("https://x.test" + path, { ...init, headers: { authorization: "Bearer " + tok, ...(init.headers || {}) } }), env);

test("stored payload holds no plaintext, and reads back decryptable", async () => {
  const env = fakeEnv(), key = await deriveKey("pass one", newSalt(), FAST);
  const rec = await encrypt(key, SECRET);
  assert.equal((await call(env, "/v1/put", { method: "POST", body: JSON.stringify({ id: "a", ...rec }) })).status, 200);
  const stored = JSON.stringify([...env.rows.values()]);
  assert.ok(!stored.includes(SECRET) && !stored.includes("journal"));
  const got = await (await call(env, "/v1/get?id=a")).json();
  assert.equal(await decrypt(key, got), SECRET);
});

test("auth: missing, wrong and absent-secret tokens are refused", async () => {
  const env = fakeEnv();
  assert.equal((await call(env, "/v1/get?id=a", {}, "nope")).status, 401);
  assert.equal((await worker.fetch(new Request("https://x.test/v1/get?id=a"), env)).status, 401);
  assert.equal((await call(fakeEnv(""), "/v1/get?id=a", {}, "")).status, 401);
});

test("bad ids, bad records, oversize and unknown ids are refused; other paths serve the page", async () => {
  const env = fakeEnv();
  assert.equal((await call(env, "/v1/get?id=../x")).status, 400);
  assert.equal((await call(env, "/v1/put", { method: "POST", body: "{" })).status, 400);
  assert.equal((await call(env, "/v1/put", { method: "POST", body: JSON.stringify({ id: "a", iv: 1, ct: "x" }) })).status, 400);
  assert.equal((await call(env, "/v1/put", { method: "POST", body: "x".repeat(70000) })).status, 413);
  assert.equal((await call(env, "/v1/get?id=missing")).status, 404);
  assert.equal(await (await worker.fetch(new Request("https://x.test/"), env)).text(), "page");
});
