// The browser crypto reads what Python wrote, and Python reads what the browser wrote (tests/test_sync_crypto.py).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { deriveKey, decryptRecord } from "./shared/crypto.js";

const F = JSON.parse(readFileSync(new URL("../tests/fixtures/sync/interop.json", import.meta.url), "utf8"));

test("the browser crypto decrypts a record Python encrypted", async () => {
  const key = await deriveKey(F.passphrase, F.salt, F.iterations);
  const got = await decryptRecord(key, F.py_record);
  assert.equal(got.type, "journal.save");
  assert.equal(got.args.text, F.payload.text); // non-ASCII text intact
  assert.deepEqual(await decryptRecord(key, F.js_record), F.payload);
});

import { decrypt } from "./shared/crypto.js";
test("the passphrase check value works across both languages", async () => {
  const key = await deriveKey(F.passphrase, F.salt, F.iterations);
  assert.equal(await decrypt(key, F.py_check), "needful-check");
  assert.equal(await decrypt(key, F.js_check), "needful-check");
});
