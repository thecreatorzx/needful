// S0 test page. Result lines carry pass/fail only, never the passphrase, token or test text.
import { deriveKey, newSalt, encrypt, decrypt } from "./crypto.js";

const $ = (id) => document.getElementById(id);
const say = (ok, msg) => { const li = document.createElement("li"); li.className = ok ? "ok" : "bad"; li.textContent = (ok ? "PASS " : "FAIL ") + msg; $("log").prepend(li); };
const TEST_LINE = "S0 throwaway test line";
const db = () => new Promise((res, rej) => { const r = indexedDB.open("needful-s0", 1); r.onupgradeneeded = () => r.result.createObjectStore("kv"); r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error); });
const idb = async (mode, fn) => { const d = await db(); return new Promise((res, rej) => { const t = d.transaction("kv", mode); const out = fn(t.objectStore("kv")); t.oncomplete = () => res(out.result); t.onerror = () => rej(t.error); }); };
const idbPut = (k, v) => idb("readwrite", (s) => s.put(v, k));
const idbGet = (k) => idb("readonly", (s) => s.get(k));
const tokenHeader = () => ({ authorization: "Bearer " + $("token").value, "content-type": "application/json" });
let key = null;

async function run(label, fn) { try { await fn(); } catch (e) { say(false, label + " (" + (e && e.name || "error") + ")"); } }

$("setup").onclick = () => run("setup", async () => {
  const salt = newSalt();
  key = await deriveKey($("pass").value, salt); // non-extractable
  await idbPut("key", key);                      // check: can this browser keep a CryptoKey in IndexedDB?
  await idbPut("check", await encrypt(key, TEST_LINE));
  say(true, "key derived and stored (non-extractable)");
});

$("reload").onclick = () => run("unlock", async () => {
  key = await idbGet("key");
  if (!key) return say(false, "no stored key (run step 1 first)");
  const ok = (await decrypt(key, await idbGet("check"))) === TEST_LINE;
  say(ok, "stored key decrypts after reload");
});

$("put").onclick = () => run("put", async () => {
  if (!key) key = await idbGet("key");
  const rec = await encrypt(key, TEST_LINE + " " + new Date().toISOString());
  const r = await fetch("/v1/put", { method: "POST", headers: tokenHeader(), body: JSON.stringify({ id: "s0-test", ...rec }) });
  say(r.ok, "cloud write, HTTP " + r.status);
});

$("get").onclick = () => run("get", async () => {
  if (!key) key = await idbGet("key");
  const r = await fetch("/v1/get?id=s0-test", { headers: tokenHeader() });
  if (!r.ok) return say(false, "cloud read, HTTP " + r.status);
  const text = await decrypt(key, await r.json());
  say(text.startsWith(TEST_LINE), "cloud read then decrypt round trip");
});
