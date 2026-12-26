// The phone app's logic against the REAL Worker code and SQL (Node's built-in SQLite), with no browser.
import { test } from "node:test";
import assert from "node:assert/strict";
import { MemoryStore } from "./app/store.js";
import { Engine } from "./app/sync.js";
import * as outbox from "./app/outbox.js";
import { MAX_CHUNKS, DIRECT_OFFLINE, answerRecall, directAction, directCards, directPost, doView, journalDay, journalView, learnView, loadMore, localHidden, moreNote, refreshCards, statusView, tooLong } from "./app/views.js";
import { makeD1 } from "./d1shim.mjs";
import worker from "./worker/index.js";
import { badgeEls, recallEl, drawRecalls, drawFeed, safeHref } from "./app/lib/feed.js";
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

// ---- Status > Connections: where the chain breaks, seen on the phone ----
import { connectionsView } from "./app/views.js";
{
  const T = Date.parse("2026-12-16T15:30:00Z");
  const snap = (agoMin, extra = {}) => ({ payload: { laptop_seen: new Date(T - agoMin * 60000).toISOString(), where: "All connections look fine.",
    links: [{ id: "syncthing_laptop", name: "Syncthing on this laptop", state: "bad", text: "OFF", fix: "Start Syncthing on the laptop." }], ...extra } });
  test("laptop silent: NOT CONNECTED, its own links are shown as the laptop's old view, the where line names the laptop", () => {
    const v = connectionsView({ status: snap(90), lastResult: { at: T - 60000, ok: true }, now: T });
    assert.equal(v.laptopOnline, false);
    assert.match(v.rows.find((r) => r.name === "Laptop").text, /NOT CONNECTED/);
    assert.match(v.where, /^Laptop: NOT CONNECTED/);
    const ts = v.rows.find((r) => r.name === "Syncthing on this laptop");
    assert.equal(ts.state, "unknown"); assert.match(ts.text, /laptop's view/);
  });
  test("laptop fresh: its Syncthing finding passes through and the first problem is not the phone or laptop", () => {
    const v = connectionsView({ status: snap(2, { where: "Syncthing on this laptop: OFF. Start Syncthing on the laptop." }), lastResult: { at: T - 60000, ok: true }, now: T });
    assert.equal(v.laptopOnline, true);
    assert.equal(v.rows.find((r) => r.name === "Syncthing on this laptop").state, "bad");
    assert.match(v.where, /^Syncthing on this laptop/);
  });
  test("phone offline is the first problem, whatever the laptop says", () => {
    const v = connectionsView({ status: snap(1), lastResult: { at: T - 1000, ok: false, reason: "offline" }, now: T });
    assert.match(v.where, /^This phone to cloud: no internet/);
  });
  test("a healthy laptop 8 minutes between syncs is still connected", () => {
    assert.equal(connectionsView({ status: snap(8), lastResult: null, now: T }).laptopOnline, true);
    assert.equal(connectionsView({ status: snap(11), lastResult: null, now: T }).laptopOnline, false);
  });
  test("nothing yet: unknown rows, no crash", () => {
    const v = connectionsView({ status: null, lastResult: null, now: T });
    assert.equal(v.rows.length, 2); assert.equal(v.laptopAgeMs, null);
  });
}

// ---- Do: which journal days are missing ----
import { journalGap } from "./app/views.js";
test("journalGap lists the empty days of the last 7, newest first, and knows when Do has enough", () => {
  const inp = { mood: { days: [{ date: "2026-12-11", mood: null }, { date: "2026-12-14", mood: null }] }, needs: { min_days: 4 } };
  const g = journalGap(inp, "2026-12-16");
  assert.equal(g.have, 2); assert.equal(g.need, 4); assert.equal(g.enough, false);
  assert.deepEqual(g.missing, ["2026-12-15", "2026-12-13", "2026-12-12", "2026-12-10"]);
  assert.equal(g.yesterday, "2026-12-15"); assert.equal(g.yesterdayMissing, true);
  const full = journalGap({ mood: { days: ["15", "14", "13", "12"].map((d) => ({ date: `2026-12-${d}` })) } }, "2026-12-16");
  assert.equal(full.enough, true); assert.equal(full.yesterdayMissing, false);
});

// ---- Learn: badge states and "Recall from earlier" (a tiny fake DOM: feed.js only needs createElement and a few element methods).
class FakeEl {
  constructor(tag) { this.tag = tag; this.children = []; this.attrs = {}; this.dataset = {}; this.handlers = {}; this.disabled = false; this.hidden = false; this.textContent = ""; this.className = "";
    const self = this; this.classList = { add: (...cs) => { self.className = (self.className + " " + cs.join(" ")).trim(); }, contains: (c) => self.className.split(/\s+/).includes(c), remove: (...cs) => { self.className = self.className.split(/\s+/).filter((x) => x && !cs.includes(x)).join(" "); }, toggle: () => {} }; }
  append(...k) { this.children.push(...k); } prepend(k) { this.children.unshift(k); } replaceChildren(...k) { this.children = k; }
  setAttribute(n, v) { this.attrs[n] = v; } removeAttribute(n) { delete this.attrs[n]; } getAttribute(n) { return n in this.attrs ? this.attrs[n] : null; } addEventListener(t, f) { this.handlers[t] = f; }
  querySelectorAll(sel) { const out = []; const walk = (e) => e.children.forEach((c) => { if (c.tag === sel) out.push(c); walk(c); }); walk(this); return out; }
  click() { return this.handlers.click(); }
}
globalThis.document = { createElement: (t) => new FakeEl(t) };
const all = (e) => [e, ...e.children.flatMap(all)];
const texts = (e) => all(e).map((x) => x.textContent).filter(Boolean);

test("the check badge shows its words and a state class for each of the four states; a missing one reads as not checked", () => {
  const want = { supported: "checked: supported", contradicted: "a source disagrees", primary: "from the source itself", not_checkable: "not checked" };
  for (const [k, words] of Object.entries(want)) {
    const [b, note] = badgeEls({ badge: k, badge_text: "One sentence." });
    assert.equal(b.textContent, words); assert.equal(b.className, `badge badge-${k}`); assert.equal(note.textContent, "One sentence.");
  }
  const [b0, ...rest] = badgeEls({});   // an old snapshot: no badge, no text, and no fact slide either
  assert.equal(b0.textContent, "not checked"); assert.equal(rest.length, 0);
  assert.equal(badgeEls({ badge: "bogus" })[0].className, "badge badge-not_checkable");
});

const RECALL = { recall_id: 7, pick_id: 3, title: "Old post", publisher: "Pub", url: "https://x.test/a",
  question: { id: 11, q: "Which?", options: [{ i: 0, text: "A" }, { i: 1, text: "B" }], correct: 1, explanation: "Because B." } };
const snapWith = (extra) => ({ updated_at: 1, payload: { date: "2026-12-16", posts: [{ pick_id: 1, state: "open", slides: [] }, { pick_id: 2, state: "done", slides: [] }], ...extra } });

test("recall: the answer shows at once, exactly one learn.recall is queued with integer args, a second tap queues nothing, and the answered recall is hidden", async () => {
  const store = new MemoryStore(), sent = [];
  const queue = (type, args) => { sent.push([type, args]); return outbox.enqueue(store, type, args); };
  const card = recallEl(RECALL, { recall: (item, q, chosen) => answerRecall(store, queue, item, q, chosen) });
  assert.deepEqual(texts(card).slice(0, 3), ["Old post", "Pub", "Which?"]);
  const [a, b] = card.querySelectorAll("button");
  await a.click();                                    // wrong choice
  assert.equal(card.children.find((c) => c.tag === "p" && c.attrs["aria-live"]).textContent, "Not quite. Because B.");
  assert.ok(a.classList.contains("wrong") && card.classList.contains("done") && a.disabled && b.disabled);
  await b.click();                                    // a second tap on the same card does nothing
  assert.deepEqual(sent, [["learn.recall", { recall_id: 7, question_id: 11, chosen: 0 }]]);
  assert.equal((await outbox.states(store)).length, 1);
  assert.equal(await answerRecall(store, queue, RECALL, RECALL.question, 1), false);   // nor does a redraw of the same card
  assert.equal(sent.length, 1);
  const v = learnView({ snap: snapWith({ recalls: [RECALL, { ...RECALL, recall_id: 8 }] }), local: {}, today: "2026-12-16", recalled: await store.get("lrecall") });
  assert.deepEqual(v.recalls.map((r) => r.recall_id), [8]);   // 7 is hidden although the laptop's snapshot still lists it
});

test("recalls are drawn under their heading and are not counted in the progress; a snapshot without recalls renders as before", () => {
  const withR = learnView({ snap: snapWith({ recalls: [RECALL] }), local: {}, today: "2026-12-16" });
  assert.equal(withR.recalls.length, 1); assert.equal(withR.total, 2); assert.equal(withR.done, 1);
  const box = new FakeEl("div");
  drawRecalls(box, withR.recalls, { recall: async () => {} });
  assert.equal(box.hidden, false); assert.equal(box.children[0].textContent, "Recall from earlier"); assert.equal(box.children.length, 2);
  for (const bare of [snapWith({}), snapWith({ recalls: null }), snapWith({ recalls: [] })]) {
    const v = learnView({ snap: bare, local: {}, today: "2026-12-16" });
    assert.deepEqual(v.recalls, []); assert.equal(v.total, 2); assert.equal(v.done, 1); assert.equal(v.state, "ok");
  }
  drawRecalls(box, [], {}); assert.equal(box.hidden, true); assert.equal(box.children.length, 0);
});

// ---- Learn snapshot in chunks (header snap-learn + snap-learn-1..K-1) and the Load more message.
const mk = (...ids) => ids.map((i) => ({ pick_id: i, state: "open", slides: [] }));
const rec = (payload) => ({ updated_at: 1, payload });
const D = "2026-12-16";

test("a Learn snapshot split in 3 chunks shows every card in order; a missing or other-day chunk shows the rest plus a loading flag; an old single record is unchanged", () => {
  const head = rec({ date: D, chunks: 3, more: null, posts: mk(1, 2) });
  const full = learnView({ snap: head, today: D, extra: [rec({ date: D, posts: mk(3, 4) }), rec({ date: D, posts: mk(5) })] });
  assert.deepEqual(full.posts.map((p) => p.pick_id), [1, 2, 3, 4, 5]); assert.equal(full.loading, false); assert.equal(full.total, 5);
  const gap = learnView({ snap: head, today: D, extra: [rec({ date: D, posts: mk(3, 4) }), undefined] });
  assert.deepEqual(gap.posts.map((p) => p.pick_id), [1, 2, 3, 4]); assert.equal(gap.loading, true);
  const none = learnView({ snap: head, today: D, extra: [] });
  assert.deepEqual(none.posts.map((p) => p.pick_id), [1, 2]); assert.equal(none.loading, true);
  const old = learnView({ snap: head, today: D, extra: [rec({ date: "2026-12-15", posts: mk(9) }), rec({ date: D, posts: mk(5) })] });   // yesterday's chunk is never mixed in
  assert.deepEqual(old.posts.map((p) => p.pick_id), [1, 2, 5]); assert.equal(old.loading, true);
  const single = learnView({ snap: rec({ date: D, posts: mk(1, 2) }), today: D, extra: [rec({ date: D, posts: mk(8) })] });   // no `chunks`: one record only
  assert.deepEqual(single.posts.map((p) => p.pick_id), [1, 2]); assert.equal(single.loading, false);
});

test("Load more message: asked until the header says it handled this press; N added or none; resets on a new press", () => {
  const t0 = Date.parse("2026-12-16T10:00:00Z");
  assert.equal(moreNote({ added: 3, at: "2026-12-16T11:00:00Z" }, null), "");                       // never pressed: no message
  assert.match(moreNote(null, t0), /^No more cards are ready/);
  assert.match(moreNote({ added: 3, at: "2026-12-16T09:00:00Z" }, t0), /^No more cards are ready/);         // an older result is not ours
  assert.equal(moreNote({ added: 3, at: "2026-12-16T10:05:00Z" }, t0), "Added 3 new cards");
  assert.equal(moreNote({ added: 1, at: "2026-12-16T10:05:00Z" }, t0), "Added 1 new card");
  assert.equal(moreNote({ added: 0, at: "2026-12-16T10:05:00Z" }, t0), "No new items in your library yet. The routine adds more a few times a day.");
  assert.match(moreNote({ added: 3, at: "2026-12-16T10:05:00Z" }, Date.parse("2026-12-16T10:10:00Z")), /^No more cards are ready/);   // pressed again: reset
});

test("the sync layer keeps the extra snapshot ids (snap-learn-1, -2) next to the header, and the button can be pressed again", async () => {
  const c = cloud(), p = phone(c);
  await p.setup(OWNER, PASS);
  const meta = await (await c.fetchFn("/v1/meta", { headers: { authorization: "Bearer " + OWNER } })).json();
  const key = await deriveKey(PASS, meta.salt, meta.iterations);
  const up = [["snap-learn", { date: D, chunks: 3, more: { added: 2, at: "2026-12-16T10:05:00Z" }, posts: mk(1, 2) }], ["snap-learn-1", { date: D, posts: mk(3) }], ["snap-learn-2", { date: D, posts: mk(4) }]];
  const records = [];
  for (const [i, [id, pl]] of up.entries()) records.push(await encryptRecord(key, { id, kind: "snapshot", v: 1, updated_at: 10 + i }, pl));
  await c.fetchFn("/v1/push", { method: "POST", headers: { authorization: "Bearer " + OWNER }, body: JSON.stringify({ records }) });
  assert.equal((await p.sync()).got, 3);
  const v = learnView({ snap: await p.snap("snap-learn"), today: D, extra: [await p.snap("snap-learn-1"), await p.snap("snap-learn-2"), await p.snap("snap-learn-3")] });
  assert.deepEqual(v.posts.map((x) => x.pick_id), [1, 2, 3, 4]); assert.equal(v.loading, false);
  // pressing Load more twice (after the first message) queues a command each time: it is repeatable
  const s = p.store, id1 = await outbox.enqueue(s, "learn.more", {}, 100);
  await s.set(`res:${id1}`, { payload: { status: "done", code: "ok" }, updated_at: 101 });
  const id2 = await outbox.enqueue(s, "learn.more", {}, 200);
  assert.notEqual(id1, id2);
  assert.equal(moreNote(v.more, Date.parse("2026-12-16T10:00:00Z")), "Added 2 new cards");
});

// ---- Reserve cards: Load more works with the laptop off.
const rv = (ids, reserve) => ids.map((i) => ({ pick_id: i, state: "open", slides: [], ...(reserve ? { reserve: true } : {}) }));
const headR = () => rec({ date: D, chunks: 2, reserve: 20, more: null, posts: [...rv([1, 2, 3]), ...rv([4, 5, 6, 7, 8, 9, 10, 11, 12, 13])] .map((p, i) => (i >= 3 ? { ...p, reserve: true } : p)) });
const chunk1 = () => rec({ date: D, posts: rv([14, 15, 16, 17, 18, 19, 20, 21, 22, 23], true) });
const viewOf = async (store, snap = headR(), extra = [chunk1()]) => learnView({ snap, today: D, extra, revealed: await store.get("lrev") });

test("Load more reveals 10 of 20 hidden cards at once, queues exactly one learn.more {through}; the second press reveals the rest; then the {} fallback", async () => {
  const store = new MemoryStore(), sent = [];
  const queue = (type, args) => { sent.push([type, args]); return outbox.enqueue(store, type, args); };
  let v = await viewOf(store);
  assert.deepEqual(v.posts.map((p) => p.pick_id), [1, 2, 3]); assert.equal(v.hidden.length, 20); assert.equal(v.total, 3);   // progress counts only visible cards
  let r = await loadMore(store, queue, v);
  assert.equal(r.text, "Showing 10 more cards"); assert.deepEqual(sent, [["learn.more", { through: 13, date: D }]]);   // no network: only the outbox
  v = await viewOf(store);
  assert.equal(v.posts.length, 13); assert.equal(v.hidden.length, 10); assert.equal(v.total, 13);
  r = await loadMore(store, queue, v);
  assert.equal(r.text, "Showing 10 more cards"); assert.deepEqual(sent[1], ["learn.more", { through: 23, date: D }]);
  assert.equal((await outbox.pending(store)).length, 1);   // the newer unsent press replaced the older: `through` only grows
  v = await viewOf(store);
  assert.equal(v.posts.length, 23); assert.equal(v.hidden.length, 0);
  r = await loadMore(store, queue, v, 5000);
  assert.equal(r.text, "No more cards are ready. New ones are prepared when the laptop next syncs."); assert.deepEqual(sent[2], ["learn.more", { through: 23, date: D }]);
  assert.equal(await store.get("lmore"), 5000);
  assert.equal(moreNote({ added: 4, at: new Date(6000).toISOString() }, 5000), "Added 4 new cards");   // the header message applies to this fallback only
});

test("revealed cards stay visible when the laptop reveals them; a stale local value never hides one; a new date resets it", async () => {
  const store = new MemoryStore();
  await store.set("lrev", { date: D, through: 13 });
  const laptopRevealed = rec({ date: D, chunks: 1, posts: rv([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13]) });   // no reserve flag any more
  assert.equal((await viewOf(store, laptopRevealed, [])).posts.length, 13);
  await store.set("lrev", { date: D, through: 2 });   // stale and lower
  assert.equal((await viewOf(store, laptopRevealed, [])).posts.length, 13);
  await store.set("lrev", { date: "2026-12-15", through: 23 });   // yesterday's value: ignored
  const v = await viewOf(store);
  assert.equal(v.posts.length, 3); assert.equal(v.hidden.length, 20);
  const none = learnView({ snap: rec({ date: D, posts: rv([1, 2], true) }), today: D });   // only reserve: the screen is still "ok", with Load more
  assert.equal(none.state, "ok"); assert.equal(none.posts.length, 0);
});

// ---- A new day on the phone before the laptop has synced it: the header's own cards are ignored, the ranked queue is revealed by the phone itself.
const Y = "2026-12-10";   // the laptop's (old) day, more than a day behind; the phone's today is D
const queued = (ids) => ids.map((i) => ({ pick_id: i, state: "open", slides: [], reserve: true }));
const yHead = () => rec({ date: Y, chunks: 2, reserve: 20, batch_size: 10, more: null, posts: [{ pick_id: 90, state: "done", slides: [] }, ...queued([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13])] });
const yChunk = () => rec({ date: Y, posts: queued([14, 15, 16, 17, 18, 19, 20]) });
const viewQ = async (store, snap = yHead(), extra = [yChunk()]) => learnView({ snap, today: D, extra, revealed: await store.get("lrev"), local: {} });

test("new day, laptop not synced: the first 10 queue cards are revealed once with one learn.more {through, date}; a re-render queues nothing; Load more shows 10 more", async () => {
  const store = new MemoryStore(), sent = [];
  const queue = (type, args) => { sent.push([type, args]); return outbox.enqueue(store, type, args); };
  let v = await viewQ(store);
  assert.equal(v.mode, "queue"); assert.equal(v.needAuto, true); assert.equal(v.posts.length, 0); assert.equal(v.hidden.length, 20);
  await loadMore(store, queue, v);                       // what viewLearn does on seeing needAuto
  v = await viewQ(store);
  assert.deepEqual(v.posts.map((p) => p.pick_id), [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);   // yesterday's card 90 is not shown
  assert.equal(v.needAuto, false); assert.equal(v.total, 10); assert.equal(v.done, 0);
  assert.deepEqual(sent, [["learn.more", { through: 10, date: D }]]);
  v = await viewQ(store); assert.equal(v.needAuto, false); assert.equal(sent.length, 1);   // a re-render does not queue again
  await loadMore(store, queue, v);
  v = await viewQ(store);
  assert.equal(v.posts.length, 20); assert.deepEqual(sent[1], ["learn.more", { through: 20, date: D }]); assert.equal(v.hidden.length, 0);
});

test("new day with an empty queue shows nothing to reveal; yesterday's lrev never hides or reveals; today's snapshot arrives with the same cards as normal posts, no duplicates", async () => {
  const store = new MemoryStore();
  const empty = rec({ date: Y, posts: [{ pick_id: 90, state: "done", slides: [] }] });
  let v = await viewQ(store, empty, []);
  assert.equal(v.state, "empty"); assert.equal(v.needAuto, false); assert.equal(v.mode, "queue");
  await store.set("lrev", { date: Y, through: 99 });     // an earlier day's value reveals nothing today
  v = await viewQ(store); assert.equal(v.posts.length, 0); assert.equal(v.needAuto, true);
  await store.set("lrev", { date: D, through: 10 });
  assert.equal((await viewQ(store)).posts.length, 10);
  // the laptop catches up: header of today, the 10 revealed cards are plain posts, the rest still reserve
  const today = rec({ date: D, chunks: 1, batch_size: 10, posts: [...rv([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]), ...queued([11, 12, 13])] });
  v = learnView({ snap: today, today: D, extra: [], revealed: await store.get("lrev"), local: { 3: { state: "done" } } });
  assert.deepEqual(v.posts.map((p) => p.pick_id), [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]); assert.equal(v.mode, "day");
  assert.equal(v.posts[2].state, "done"); assert.equal(v.done, 1); assert.equal(v.hidden.length, 3);   // the phone's answer is kept; no duplicates
});

// ---- Endless Learn: random cards straight from the cloud library.
const lib = (n) => Array.from({ length: n }, (_, i) => ({ ext_id: String(i), url: `https://${i % 2 ? "gov.example" : "blog.example"}/p${i}`, title: `T${i}`, publisher: "Pub", published: "2026-12-01",
  parts: [{ title: "a", body: "b" }, { title: "c", body: "d" }], fact: { claim: "42 things", line: "A fact." }, action: "Do it.",
  questions: [{ q: "Q0?", options: ["x", "y", "z"], correct: 2, explanation: "E0" }, { q: "Q1?", options: ["m", "n"], correct: 0, explanation: "E1" }] }));
const resp = (obj) => ({ ok: true, json: async () => obj });
const getFrom = (items) => async (path) => path.startsWith("/v1/library/stats") ? resp({ approved: items.length }) : resp({ items, cursor: 1, more: false });
const seqRng = () => { let k = 0; return () => ((k = (k * 7 + 3) % 11) + 0.5) / 12; };
const mkq = (store, sent) => (type, args) => { sent.push([type, args]); return outbox.enqueue(store, type, args); };

test("empty queue + online: up to 10 unseen random cards shaped like laptop posts, fact only for primary hosts, one 'shown' command each, none again on re-render", async () => {
  const store = new MemoryStore(), sent = [], queue = mkq(store, sent);
  await store.set("ldirect_seen", ["https://blog.example/p0"]);
  const r = await directCards(store, getFrom(lib(12)), { today: D, seen: ["https://gov.example/p1"], primary: ["gov.example"], rng: seqRng(), queue });
  assert.equal(r.added.length, 10);
  assert.ok(r.added.every((x) => x.url !== "https://blog.example/p0" && x.url !== "https://gov.example/p1"));
  for (const x of r.added) {
    assert.deepEqual([x.pick_id, x.direct, x.slot_label, x.badge, x.state, x.direct_id], [null, true, "Random pick", "not_checkable", "open", x.url]);
    assert.equal(x.badge_text, "Picked at random from your library; not checked yet.");
    const types = x.slides.map((sl) => sl.type);
    assert.deepEqual(types.filter((t) => t !== "fact"), ["text", "text", "do", "quiz"]);
    assert.equal(types.includes("fact"), x.url.includes("gov.example"));
    const q = x.slides.at(-1).question;
    assert.ok([0, 1].includes(q.qi) && q.id === q.qi && q.explanation && Number.isInteger(q.correct));
    assert.deepEqual(q.options.map((o) => o.i).sort(), q.options.map((_, i) => i));
  }
  assert.deepEqual(sent.map((c) => c[0] + ":" + c[1].action), Array(10).fill("learn.direct:shown"));
  assert.deepEqual(Object.keys(sent[0][1]).sort(), ["action", "date", "url"]);
  assert.equal((await store.get("ldirect_seen")).length, 11);
  // a re-render only reads the store: it queues nothing, and the stored cards are drawn after the laptop's, counted in progress
  const v = learnView({ snap: snapWith({}), today: D, direct: await store.get("ldirect") });
  assert.equal(v.posts.length, 12); assert.equal(v.total, 12); assert.equal(v.done, 1); assert.equal(sent.length, 10);
  assert.equal((await outbox.pending(store)).length, 10);
});

test("direct cards: offline gives the message, and an old day's stored cards are not shown", async () => {
  const store = new MemoryStore(), sent = [], queue = mkq(store, sent);
  const off = async () => { throw new Error("network"); };
  assert.deepEqual(await directCards(store, off, { today: D, queue }), { added: [], error: "offline" });
  const r = await loadMore(store, queue, learnView({ snap: snapWith({}), today: D }), 1, { get: off });
  assert.equal(r.text, DIRECT_OFFLINE); assert.equal(r.text, "No more cards right now. Try again when you are online.");
  assert.deepEqual(sent, [["learn.more", { date: D }]]);
  const ok = await loadMore(store, queue, learnView({ snap: snapWith({}), today: D }), 1, { get: getFrom(lib(3)), rng: seqRng() });
  assert.equal(ok.revealed, 3); assert.equal(ok.text, "Showing 3 more cards");
  assert.equal(learnView({ snap: snapWith({}), today: "2026-12-20", direct: await store.get("ldirect") }).posts.length, 0);   // yesterday's random cards are not shown on a new day
});

test("answering a direct card updates it at once, queues exactly one learn.direct per action (newest replaces older), keeps the answers after a reload, and the laptop adopting the url drops the copy without losing the answer", async () => {
  const store = new MemoryStore(), sent = [], queue = mkq(store, sent);
  const added = (await directCards(store, getFrom(lib(6)), { today: D, rng: seqRng(), queue, n: 2 })).added;
  sent.length = 0;
  const card = added[0], q = card.slides.at(-1).question, wrong = q.options.find((o) => o.i !== q.correct).i;
  const res = await directAction(store, queue, D, card, "quiz", wrong, q);
  assert.equal(res.correct, false); assert.equal(res.explanation, q.explanation);
  assert.deepEqual(sent, [["learn.direct", { url: card.url, date: D, action: "quiz", qi: q.qi, qtext: q.q, chosen: wrong }]]);
  await directAction(store, queue, D, card, "feedback", "helped");
  await directAction(store, queue, D, card, "feedback", "meh");   // newest replaces the unsent older one
  await directAction(store, queue, D, added[1], "state", "skipped");
  const kinds = (await outbox.pending(store)).filter((c) => c.args.action !== "shown").map((c) => c.args.action + ":" + (c.args.answer || c.args.state || c.args.chosen));
  assert.deepEqual(kinds.sort(), [`feedback:meh`, `quiz:${wrong}`, "state:skipped"].sort());
  // reload: a fresh view from the same store still has both cards with their answers
  let v = learnView({ snap: snapWith({}), today: D, direct: await store.get("ldirect") });
  const mine = v.posts.filter((x) => x.direct), c0 = mine.find((x) => x.url === card.url);
  assert.equal(mine.length, 2); assert.equal(c0.state, "done"); assert.equal(c0.helped, "meh"); assert.equal(c0.slides.at(-1).question, null);
  assert.equal(mine.find((x) => x.url === added[1].url).state, "skipped"); assert.equal(v.done, 3);
  // the laptop adopts the first card: one card (the laptop's) shows the phone's answers; the local copy is reported for removal
  const adopted = { pick_id: 77, state: "open", helped: null, url: card.url, slides: [{ type: "quiz", question: { id: 5, q: "Q", options: [] }, answered: false }] };
  v = learnView({ snap: snapWith({ posts: [...snapWith({}).payload.posts, adopted] }), today: D, direct: await store.get("ldirect") });
  assert.equal(v.posts.filter((x) => x.url === card.url).length, 1);
  const shown = v.posts.find((x) => x.url === card.url);
  assert.deepEqual([shown.pick_id, shown.state, shown.helped, shown.slides[0].answered], [77, "done", "meh", true]);
  assert.deepEqual(v.adopted.map((a) => [a.url, a.pick_id, a.state, a.helped]), [[card.url, 77, "done", "meh"]]);
  assert.equal(v.posts.filter((x) => x.direct).length, 1);   // the other direct card stays
});

test("nothing unseen: the oldest-shown items come back first (never today's, never the most recent), flagged reshow, one 'shown' per card per day, ldirect_seen reordered; unseen are preferred", async () => {
  const store = new MemoryStore(), sent = [], queue = mkq(store, sent), items = lib(12), urls = items.map((x) => x.url);
  await store.set("ldirect_seen", urls);          // all 12 shown before, p0 longest ago
  const r = await directCards(store, getFrom(items), { today: D, seen: [urls[0]], primary: [], rng: seqRng(), queue, n: 3 });   // p0 is on the laptop's list today
  assert.deepEqual(r.added.map((x) => x.url), [urls[1], urls[2], urls[3]]);
  assert.ok(r.added.every((x) => x.reshow === true && x.slot_label === "Worth another look" && x.badge_text === "Seen before; shown again from your library." && x.pick_id === null));
  assert.deepEqual(sent.map((c) => [c[0], c[1].action, c[1].url]), r.added.map((x) => ["learn.direct", "shown", x.url]));
  assert.deepEqual((await store.get("ldirect_seen")).slice(-3), [urls[1], urls[2], urls[3]]);   // moved to the newest end
  assert.equal((await store.get("ldirect_seen")).length, 12);
  // asking again the same day: today's three are excluded, the next oldest follow (round robin)
  const r2 = await directCards(store, getFrom(items), { today: D, seen: [urls[0]], rng: seqRng(), queue, n: 2 });
  assert.deepEqual(r2.added.map((x) => x.url), [urls[4], urls[5]]);
  // another day: the same card gets its own 'shown' command (the key includes the date)
  await outbox.enqueue(store, "learn.direct", { url: urls[1], date: "2026-12-17", action: "shown" });
  const shown = (await outbox.pending(store)).filter((c) => c.args.url === urls[1] && c.args.action === "shown");
  assert.deepEqual(shown.map((c) => c.args.date).sort(), [D, "2026-12-17"]);
  // unseen preferred: one new item on the page is shown before any reshow
  const s2 = new MemoryStore(); await s2.set("ldirect_seen", urls.slice(0, 11));
  const r3 = await directCards(s2, getFrom(items), { today: D, rng: seqRng(), queue: mkq(s2, []), n: 3 });
  assert.deepEqual(r3.added.map((x) => [x.url, !!x.reshow]), [[urls[11], false], [urls[0], true], [urls[1], true]]);
});

// ---- Review fixes: 8 chunks, learn.more keys, dates, recall due, direct quiz key, safe links.
const mkPost = (id, o = {}) => ({ pick_id: id, state: "open", slides: [], ...o });
const dayPlus = (d, n) => new Date(Date.parse(d + "T00:00:00Z") + n * 86400000).toISOString().slice(0, 10);

test("the phone assembles up to 8 Learn chunks in order (more are ignored), and says the rest is loading while one is missing", () => {
  assert.equal(MAX_CHUNKS, 8);
  const head = rec({ date: D, chunks: 8, posts: [mkPost(1)] });
  const extra = Array.from({ length: 7 }, (_, i) => rec({ date: D, posts: [mkPost(10 + i)] }));
  const v = learnView({ snap: head, today: D, extra });
  assert.deepEqual(v.posts.map((p) => p.pick_id), [1, 10, 11, 12, 13, 14, 15, 16]); assert.equal(v.loading, false);
  const gap = learnView({ snap: head, today: D, extra: [...extra.slice(0, 6), undefined] });
  assert.equal(gap.posts.length, 7); assert.equal(gap.loading, true);
  const nine = learnView({ snap: rec({ date: D, chunks: 9, posts: [mkPost(1)] }), today: D, extra: [...extra, rec({ date: D, posts: [mkPost(99)] })] });
  assert.equal(nine.posts.length, 8);
});

test("learn.more: offline presses and an empty-queue press leave ONE command per day with the highest through; two different days both stay queued", async () => {
  const store = new MemoryStore(), sent = [], queue = mkq(store, sent), off = async () => { throw new Error("network"); };
  const head = rec({ date: D, chunks: 1, batch_size: 10, posts: [...rv([1, 2, 3]), ...queued(Array.from({ length: 30 }, (_, i) => 4 + i))].map((p, i) => p) });
  const view = async () => learnView({ snap: head, today: D, revealed: await store.get("lrev") });
  for (let k = 0; k < 3; k++) await loadMore(store, queue, await view(), 1, { get: off });
  assert.equal((await view()).hidden.length, 0);
  const t = [...sent.map((c) => c[1].through)]; assert.deepEqual(t, [13, 23, 33]);   // each press carries the highest so far, never less
  assert.deepEqual(await outbox.pending(store).then((l) => l.map((c) => [c.type, c.args])), [["learn.more", { through: 33, date: D }]]);
  const r = await loadMore(store, queue, await view(), 2, { get: off });             // nothing left to reveal, offline
  assert.equal(r.text, DIRECT_OFFLINE);
  assert.deepEqual(await outbox.pending(store).then((l) => l.map((c) => c.args)), [{ through: 33, date: D }]);
  await outbox.enqueue(store, "learn.more", { through: 5, date: dayPlus(D, 1) });     // another day never replaces this one
  assert.equal((await outbox.pending(store)).length, 2);
  await outbox.enqueue(store, "learn.more", { date: D });                              // the key is the day: a command of the same day replaces
  assert.equal((await outbox.pending(store)).length, 2);
});

test("dates: the phone trusts its own date; cards dated the phone's today are never hidden; a card it revealed itself stays whatever its date", () => {
  const head = rec({ date: D, chunks: 1, posts: [mkPost(1, { date: dayPlus(D, -1) }), mkPost(2, { date: D }), mkPost(3, { date: dayPlus(D, 1) }), mkPost(4)] });   // 4 has no date: the header's
  const ids = (today, revealed) => learnView({ snap: head, today, revealed }).posts.map((p) => p.pick_id);
  assert.deepEqual(ids(D), [2, 4]);
  assert.deepEqual(ids(dayPlus(D, 1)), [3]);                // phone a day ahead: only what is dated its today
  assert.deepEqual(ids(dayPlus(D, -1)), [1]);
  assert.deepEqual(ids(dayPlus(D, 5)), []);
  const far = dayPlus(D, 5);
  assert.deepEqual(ids(far, { date: far, through: 2, ids: [1] }), [1]);
  assert.deepEqual(learnView({ snap: rec({ date: D, chunks: 1, posts: [mkPost(7, { date: far })] }), today: far }).posts.map((p) => p.pick_id), [7]);
});

test("the phone's day is one ahead of yesterday's header: 10 done cards of yesterday are not shown; 10 queue cards are revealed (0 done) with exactly one learn.more {through, date}", async () => {
  const store = new MemoryStore(), sent = [], queue = mkq(store, sent), today = dayPlus(D, 1);
  const done = Array.from({ length: 10 }, (_, i) => mkPost(i + 1, { state: "done", date: D }));
  const head = rec({ date: D, chunks: 1, batch_size: 10, posts: [...done, ...queued(Array.from({ length: 30 }, (_, i) => 11 + i))] });
  const view = async () => learnView({ snap: head, today, revealed: await store.get("lrev") });
  let v = await view();
  assert.equal(v.mode, "queue"); assert.equal(v.posts.length, 0); assert.equal(v.needAuto, true);
  await loadMore(store, queue, v);
  v = await view();
  assert.deepEqual(v.posts.map((p) => p.pick_id), [11, 12, 13, 14, 15, 16, 17, 18, 19, 20]); assert.equal(v.done, 0); assert.equal(v.total, 10); assert.equal(v.needAuto, false);
  assert.deepEqual(sent, [["learn.more", { through: 20, date: today }]]);
  await view(); assert.equal(sent.length, 1);
});

test("recalls: one due later than the phone's today is hidden, then shown after the day moves on; they are ordered by due date", () => {
  const rc = (id, due) => ({ ...RECALL, recall_id: id, due });
  const snap = snapWith({ recalls: [rc(3, dayPlus(D, 1)), rc(2, D), rc(1, dayPlus(D, -1)), rc(4, undefined)] });
  assert.deepEqual(learnView({ snap, today: D }).recalls.map((r) => r.recall_id), [4, 1, 2]);
  assert.deepEqual(learnView({ snap, today: dayPlus(D, 1) }).recalls.map((r) => r.recall_id), [4, 1, 2, 3]);
});

test("direct quiz commands carry the question text and are keyed by url, action and day", async () => {
  const store = new MemoryStore(), sent = [], queue = mkq(store, sent);
  const card = (await directCards(store, getFrom(lib(4)), { today: D, rng: seqRng(), queue, n: 1 })).added[0], q = card.slides.at(-1).question;
  await directAction(store, queue, D, card, "quiz", q.correct, q);
  const last = sent.at(-1)[1]; assert.deepEqual([last.qi, last.qtext], [q.qi, q.q]);
  await outbox.enqueue(store, "learn.direct", { ...last, date: dayPlus(D, 1) });
  assert.equal((await outbox.pending(store)).filter((c) => c.args.action === "quiz").length, 2);
});

test("only http(s) links are drawn: a javascript: or data: url gets no href", () => {
  assert.deepEqual(["https://a.test/x", "http://a.test", "javascript:alert(1)", "data:text/html,x", "", "nonsense"].map(safeHref), [true, true, false, false, false, false]);
  const mk = (url) => ({ pick_id: 1, slot: 1, slot_label: "x", title: "T", publisher: "P", published: "", url, badge: "primary", state: "open", slides: [{ type: "text", title: "a", body: "b" }] });
  const hrefs = (url) => { const feed = new FakeEl("div"); drawFeed(feed, [mk(url)], { quiz: async () => ({}), feedback: async () => {}, state: async () => {}, refresh: () => {} }); return all(feed).filter((e) => e.tag === "a").map((e) => e.href); };
  assert.deepEqual(hrefs("https://a.test/x"), ["https://a.test/x"]);
  assert.deepEqual(hrefs("javascript:alert(1)"), [undefined]);
});

// ---- Pull down at the top of Learn: every card on screen goes, a fresh batch of 10 takes its place.
test("refresh after several load-mores removes every card on screen and leaves exactly 10 new ones; with nothing new the old ones stay", async () => {
  const store = new MemoryStore(), sent = [], queue = mkq(store, sent), off = async () => { throw new Error("network"); };
  const many = (ids, reserve) => ids.map((i) => ({ pick_id: i, url: `https://a.example/${i}`, state: "open", slides: [], ...(reserve ? { reserve: true } : {}) }));
  const from = (a, n) => Array.from({ length: n }, (_, i) => a + i);
  const head = rec({ date: D, chunks: 1, batch_size: 10, posts: [...many(from(1, 10)), ...many(from(11, 30), true)] });
  const view = async () => learnView({ snap: head, today: D, revealed: await store.get("lrev"), direct: await store.get("ldirect"), dropped: await store.get("ldropped") });
  await loadMore(store, queue, await view()); await loadMore(store, queue, await view());
  assert.equal((await view()).total, 30);
  const r = await refreshCards(store, queue, await view());
  assert.equal(r.revealed, 10);
  assert.deepEqual((await view()).posts.map((p) => p.pick_id), from(31, 10)); assert.equal((await view()).total, 10);
  const none = await refreshCards(store, queue, await view(), 1, { get: off });   // queue used up and offline
  assert.equal(none.revealed, 0); assert.equal((await view()).total, 10);
  const lib10 = await refreshCards(store, queue, await view(), 2, { get: getFrom(lib(14)), rng: seqRng() });   // queue used up: random library cards
  assert.equal(lib10.revealed, 10);
  const v = await view();
  assert.equal(v.total, 10); assert.ok(v.posts.every((p) => p.direct));
  assert.equal(learnView({ snap: rec({ date: dayPlus(D, 1), posts: many([1], false) }), today: dayPlus(D, 1), dropped: await store.get("ldropped") }).total, 1);   // the removal lasts for that day only
});

test("random cards read on through the library until there are 10 unseen ones, though the first page is all seen", async () => {
  const store = new MemoryStore(), items = lib(100);
  const paged = async (path) => { if (path.startsWith("/v1/library/stats")) return resp({ approved: items.length });
    const since = Number(new URL(path, "http://x").searchParams.get("since")); return resp({ items: items.slice(since, since + 40), cursor: Math.min(since + 40, 100), more: since + 40 < 100 }); };
  await store.set("ldirect_seen", items.slice(0, 95).map((x) => x.url));   // only the last five and nothing before them are unseen
  const five = await directCards(store, paged, { today: D, rng: () => 0 });
  assert.deepEqual(five.added.filter((x) => !x.reshow).length, 5);
  const other = new MemoryStore(); await other.set("ldirect_seen", items.slice(0, 60).map((x) => x.url));
  assert.equal((await directCards(other, paged, { today: D, rng: () => 0 })).added.filter((x) => !x.reshow).length, 10);
});

test("a queued card with the link of one a refresh already removed is not loaded again: a refresh never ends with no cards", async () => {
  const store = new MemoryStore(), sent = [], queue = mkq(store, sent);
  const card = (i, reserve) => ({ pick_id: i, url: `https://a.example/${i}`, state: "open", slides: [], ...(reserve ? { reserve: true } : {}) });
  const head = rec({ date: D, chunks: 1, batch_size: 2, posts: [card(1), card(2), card(3, true), card(4, true), card(5, true), card(6, true)] });
  await store.set("ldropped", { date: D, urls: ["https://a.example/3", "https://a.example/4"] });   // shown earlier as random cards, then refreshed away
  const view = async () => learnView({ snap: head, today: D, revealed: await store.get("lrev"), direct: await store.get("ldirect"), dropped: await store.get("ldropped") });
  const r = await refreshCards(store, queue, await view());
  assert.equal(r.revealed, 2);
  assert.deepEqual((await view()).posts.map((p) => p.pick_id), [5, 6]);
});

test("a random card the laptop then lists as queued stays on screen, before and after the phone drops its own copy", () => {
  const card = (i, reserve) => ({ pick_id: i, url: `https://a.example/${i}`, state: "open", slides: [], ...(reserve ? { reserve: true } : {}) });
  const head = rec({ date: D, chunks: 1, batch_size: 2, posts: [card(1), card(5, true), card(6, true)] });
  const mine = { pick_id: null, url: "https://a.example/5", direct: true, state: "open", slides: [] };
  const dropped = { date: D, urls: ["https://a.example/1"] };   // everything else was refreshed away
  let v = learnView({ snap: head, today: D, direct: { date: D, posts: [mine] }, dropped });
  assert.deepEqual(v.posts.map((p) => p.pick_id), [5]);
  assert.deepEqual(v.hidden.map((p) => p.pick_id), [6]);
  v = learnView({ snap: head, today: D, revealed: { date: D, through: 0, ids: v.adopted.map((a) => a.pick_id) }, dropped });   // the local copy is gone now
  assert.deepEqual(v.posts.map((p) => p.pick_id), [5]);
});
