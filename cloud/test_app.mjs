// The phone app's logic against the REAL Worker code and SQL (Node's built-in SQLite), with no browser.
import { test } from "node:test";
import assert from "node:assert/strict";
import { MemoryStore } from "./app/store.js";
import { Engine } from "./app/sync.js";
import * as outbox from "./app/outbox.js";
import { doView, journalDay, journalView, localHidden, statusView, tooLong } from "./app/views.js";
import { makeD1 } from "./d1shim.mjs";
import worker from "./worker/index.js";
import { deriveKey, encryptRecord, decryptRecord } from "./app/lib/crypto.js";

const OWNER = "owner-token-123", PASS = "pass one", FAST = 1000 + 99000; // PBKDF2 floor in the contract is 100000
function cloud() {
  const env = { DB: makeD1(), TOKEN: OWNER, LIBRARY_TOKEN: "routine-token-456" };
  return { env, fetchFn: (url, init) => worker.fetch(new Request("https://x.test" + url, init), env) };
}
const phone = (c, now = () => 1765000000000) => new Engine({ store: new MemoryStore(), fetchFn: c.fetchFn, now, iterations: FAST });

test("setup on a fresh cloud creates the salt; a second phone with the same passphrase gets the same key; a wrong one is refused", async () => {
  const c = cloud(), a = phone(c), b = phone(c), bad = phone(c);
  assert.equal(await a.setup(OWNER, PASS), true);
  assert.equal(await b.setup(OWNER, PASS), true);
  await assert.rejects(bad.setup(OWNER, "wrong"), { code: "wrong_passphrase" });
  assert.equal(await bad.store.get("kv:token"), undefined); // a failed setup keeps nothing
  await assert.rejects(phone(c).setup("not-the-token", PASS), { code: "bad_token" });
  assert.equal(await phone(c).setup(OWNER, `  ${PASS} `), true); // a stray space from a phone keyboard does not change the key
});

test("a command goes up, the laptop's result and snapshots come down, all encrypted", async () => {
  const c = cloud(), p = phone(c);
  await p.setup(OWNER, PASS);
  const id = await outbox.enqueue(p.store, "journal.submit", { date: "2026-12-07", text: "SECRET journal words" }, 1765000000000);
  assert.equal((await outbox.states(p.store))[0].state, "queued");
  assert.deepEqual(await p.sync(), { ok: true, sent: 1, got: 0 });
  assert.equal((await outbox.states(p.store))[0].state, "sent");
  // the laptop side (what src/needful/sync/worker.py does): read the command, answer with a result and a snapshot
  const meta = await (await c.fetchFn("/v1/meta", { headers: { authorization: "Bearer " + OWNER } })).json();
  const key = await deriveKey(PASS, meta.salt, meta.iterations);
  const pulled = await (await c.fetchFn("/v1/pull?since=0", { headers: { authorization: "Bearer " + OWNER } })).json();
  const cmd = await decryptRecord(key, pulled.records.find((r) => r.kind === "command"));
  assert.equal(cmd.type, "journal.submit"); assert.equal(cmd.args.text, "SECRET journal words");
  const up = [await encryptRecord(key, { id: `res-${id}`, kind: "result", v: 1, updated_at: 5 }, { status: "done", code: "ok" }),
              await encryptRecord(key, { id: "snap-status", kind: "snapshot", v: 1, updated_at: 6 }, { laptop_seen: "2026-12-08T12:00:00", jobs: [], library_items: 3 })];
  await c.fetchFn("/v1/push", { method: "POST", headers: { authorization: "Bearer " + OWNER }, body: JSON.stringify({ records: up }) });
  assert.deepEqual(await p.sync(), { ok: true, sent: 0, got: 2 });
  assert.equal((await outbox.states(p.store))[0].state, "done");
  assert.equal((await p.snap("snap-status")).payload.library_items, 3);
  const stored = JSON.stringify(c.env.DB.raw.prepare("SELECT * FROM record").all());
  assert.ok(!stored.includes("SECRET") && !stored.includes("journal words")); // the cloud never holds plaintext
});

test("offline, expired token and not-set-up are reported, never thrown, and nothing queued is lost", async () => {
  const c = cloud(), p = phone(c);
  assert.deepEqual(await p.sync(), { ok: false, reason: "not_set_up" });
  await p.setup(OWNER, PASS);
  await outbox.enqueue(p.store, "do.feedback", { date: "2026-12-08", action_key: "area:dsa", answer: "done" });
  p.fetchFn = async () => { throw new TypeError("network"); };
  assert.deepEqual(await p.sync(), { ok: false, reason: "offline" });
  assert.equal((await outbox.pending(p.store)).length, 1);
  p.fetchFn = c.fetchFn; await p.store.set("kv:token", "stale");
  assert.deepEqual(await p.sync(), { ok: false, reason: "bad_token" });
  await p.store.set("kv:token", OWNER);
  assert.equal((await p.sync()).ok, true);
  assert.equal((await outbox.pending(p.store)).length, 0);
});

test("forged records the key cannot open are ignored; a long gap catches up in pages", async () => {
  const c = cloud(), p = phone(c);
  await p.setup(OWNER, PASS);
  const meta = await (await c.fetchFn("/v1/meta", { headers: { authorization: "Bearer " + OWNER } })).json();
  const real = await deriveKey(PASS, meta.salt, meta.iterations), fake = await deriveKey("other", meta.salt, meta.iterations);
  const recs = [await encryptRecord(fake, { id: "snap-do", kind: "snapshot", v: 1, updated_at: 1 }, { evil: true })];
  for (let i = 0; i < 230; i++) recs.push(await encryptRecord(real, { id: `snap-journal-${i}`, kind: "snapshot", v: 1, updated_at: 2 }, { i }));
  for (let n = 0; n < recs.length; n += 100)
    await c.fetchFn("/v1/push", { method: "POST", headers: { authorization: "Bearer " + OWNER }, body: JSON.stringify({ records: recs.slice(n, n + 100) }) });
  const r = await p.sync();
  assert.equal(r.got, 230);
  assert.equal(await p.snap("snap-do"), undefined);
});

test("views: Do runs on the phone from the snapshot, local answers step aside at once, stale is noted", () => {
  const inputs = { today: "2026-12-07", snapshot_date: "2026-12-07", areas: { dsa: { label: "DSA", class: "invest", target_min: 300 } },
    anchors: [{ name: "lunch", time: "13:00" }, { name: "evening", time: "20:00" }], quiet: { start: "", end: "" },
    needs: { enough: true, coverage_days: 5, rows: { dsa: { gap: 180, weight: 1 } } }, mood: { days: [], mean_feeling: null },
    commitments: [], last_logged: {}, hidden: [] };
  const snap = { payload: { inputs, cfg: {} }, updated_at: 1 }, now = new Date(2026, 11, 7, 15, 0);
  const v = doView({ snap, answers: [], now });
  assert.equal(v.actions.length, 1); assert.equal(v.actions[0].title, "DSA"); assert.match(v.actions[0].why, /3 h behind/);
  const v2 = doView({ snap, answers: [{ key: "area:dsa", answer: "done", date: "2026-12-07" }], now });
  assert.equal(v2.actions.length, 0); assert.equal(v2.state, "plan");
  assert.equal(doView({ snap, answers: [], now: new Date(2026, 11, 12, 15, 0) }).plan.stale_note, "last updated 5 days ago");
  assert.equal(doView({ snap: null, answers: [], now }).state, "waiting");
  assert.deepEqual(localHidden([{ key: "a", answer: "not_relevant", date: "2026-12-01" }], "2026-12-07"), ["a"]);
  assert.deepEqual(localHidden([{ key: "a", answer: "not_relevant", date: "2026-11-20" }, { key: "b", answer: "done", date: "2026-12-06" }], "2026-12-07"), []);
});

test("views: journal day rolls at 04:00, limits, journal and status text", () => {
  assert.equal(journalDay(new Date(2026, 11, 8, 3, 59)), "2026-12-07");
  assert.equal(journalDay(new Date(2026, 11, 8, 4, 0)), "2026-12-08");
  assert.match(tooLong("word ".repeat(1001), { max_chars: 6000, max_words: 1000 }), /Too long: 1001 words/);
  assert.equal(tooLong("short", { max_chars: 6000, max_words: 1000 }), "");
  const cmds = [{ type: "journal.submit", args: { date: "2026-12-07" }, state: "sent" }];
  assert.equal(journalView({ day: "2026-12-07", local: { text: "hi" }, snap: null, commands: cmds }).status, "Waiting for the laptop to analyse it");
  assert.equal(journalView({ day: "2026-12-07", local: null, snap: { payload: { text: "from laptop", extracted_at: "x", episodes: [] } }, commands: [] }).status, "Analysed");
  const s = statusView({ status: { payload: { laptop_seen: "2026-12-08T11:00:00", jobs: [], library_items: 2 } }, commands: [{ state: "sent" }, { state: "done" }], lastSync: Date.now() - 120000, now: Date.parse("2026-12-08T12:00:00") });
  assert.equal(s.waiting, 1); assert.match(s.laptop, /Laptop last seen/);
});
