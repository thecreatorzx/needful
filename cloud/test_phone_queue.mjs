// Pressing a button twice must not stack requests; the phone's own log never holds journal text.
import test from "node:test";
import assert from "node:assert/strict";
import { MemoryStore } from "./app/store.js";
import * as outbox from "./app/outbox.js";
import * as plog from "./app/log.js";
import { journalView, statusView } from "./app/views.js";

test("pressing Save and analyse repeatedly leaves ONE queued command, carrying the newest text", async () => {
  const s = new MemoryStore();
  for (let i = 0; i < 5; i++) await outbox.enqueue(s, "journal.submit", { date: "2026-12-11", text: "same words" }, 1000 + i);
  assert.equal((await outbox.states(s)).length, 1);
  await outbox.enqueue(s, "journal.submit", { date: "2026-12-11", text: "edited words" }, 2000);
  const all = await outbox.states(s);
  assert.equal(all.length, 1);
  assert.equal(all[0].args.text, "edited words");                                   // the older unsent one was replaced
  await outbox.enqueue(s, "journal.submit", { date: "2026-12-12", text: "another day" }, 3000);
  assert.equal((await outbox.states(s)).length, 2);                                 // a different day is its own command
});

test("an identical command that is already sent is not queued again, a changed one is", async () => {
  const s = new MemoryStore();
  const id = await outbox.enqueue(s, "journal.submit", { date: "2026-12-11", text: "words" }, 1000);
  await outbox.markSent(s, id);
  assert.equal(await outbox.enqueue(s, "journal.submit", { date: "2026-12-11", text: "words" }, 2000), id);
  assert.equal((await outbox.states(s)).length, 1);
  await outbox.enqueue(s, "journal.submit", { date: "2026-12-11", text: "words plus more" }, 3000);
  assert.equal((await outbox.states(s)).length, 2);                                 // sent one stays (it is in the cloud), the edit is new
  await s.set(`res:${id}`, { payload: { status: "failed", code: "busy" } });
  assert.equal((await outbox.states(s)).find((c) => c.id === id).state, "failed");
});

test("Do and Learn answers replace an unsent one for the same item", async () => {
  const s = new MemoryStore();
  await outbox.enqueue(s, "do.feedback", { date: "d", action_key: "a", answer: "done" }, 1);
  await outbox.enqueue(s, "do.feedback", { date: "d", action_key: "a", answer: "not_now" }, 2);
  await outbox.enqueue(s, "do.feedback", { date: "d", action_key: "b", answer: "done" }, 3);
  await outbox.enqueue(s, "learn.feedback", { pick_id: 5, answer: "helped" }, 4);
  await outbox.enqueue(s, "learn.feedback", { pick_id: 5, answer: "meh" }, 5);
  const list = await outbox.states(s);
  assert.equal(list.length, 3);
  assert.equal(list.find((c) => c.type === "learn.feedback").args.answer, "meh");
});

test("the journal screen marks the exact text as already on its way, and an edit frees the button", () => {
  const cmd = (state, text) => ({ type: "journal.submit", args: { date: "d", text }, state });
  const v = (state, text) => journalView({ day: "d", local: { text }, snap: null, commands: [cmd(state, "hello")], limits: undefined });
  assert.equal(v("sent", "hello").busy, true);
  assert.equal(v("queued", "hello").busy, true);
  assert.equal(v("sent", "hello and more").busy, false);                            // edited: can be sent again
  assert.equal(v("done", "hello").busy, false);
  assert.equal(v("failed", "hello").busy, false);
});

test("the phone log keeps the newest 300 events, formats lines and holds no more than names and codes", async () => {
  const s = new MemoryStore();
  for (let i = 0; i < 305; i++) await plog.note(s, "sync ok", `n${i}`, Date.UTC(2026, 11, 11, 10, 0, i % 60));
  const list = await plog.read(s);
  assert.equal(list.length, 300);
  assert.match(plog.line({ t: Date.UTC(2026, 11, 11, 10, 0, 5), ev: "sync fail", d: "timer offline" }), /sync fail timer offline$/);
  await plog.clear(s);
  assert.deepEqual(await plog.read(s), []);
});

// ---- sending the phone log to the laptop
const T0 = Date.UTC(2026, 11, 11, 10, 0, 0);
const fill = async (s, list) => { let i = 0; for (const [ev, d] of list) await plog.note(s, ev, d, T0 + 1000 * i++); };

test("the log sender sends only entries the laptop does not have, caps them at 100 and keeps the newest", async () => {
  const s = new MemoryStore();
  assert.equal(await plog.plan(s, T0), null);                                       // nothing logged: nothing to send
  await fill(s, [["app opened", "online"], ["queued", "journal_submit"]]);
  const p = await plog.plan(s, T0 + 5000);
  assert.equal(p.entries.length, 2);
  assert.equal(p.upto, T0 + 1000);
  const many = new MemoryStore();
  for (let i = 0; i < 150; i++) await plog.note(many, "connection", `n${i}`, T0 + i);
  const q = await plog.plan(many, T0 + 1000);
  assert.equal(q.entries.length, 100);
  assert.equal(q.entries[99].d, "n149");                                            // the newest 100
});

test("plain sync lines alone never trigger a send before the gap; any other event does (so sending cannot feed itself)", async () => {
  const s = new MemoryStore();
  await fill(s, [["sync ok", "action sent=1 got=0"], ["sync ok", "timer sent=0 got=2"]]);
  await s.set("kv:log_sent_at", T0);                                                // a send happened at T0
  assert.equal(await plog.plan(s, T0 + 60 * 1000), null);                           // only "sync ok", gap not reached
  assert.ok(await plog.plan(s, T0 + plog.SHIP_GAP + 1));                            // after 30 minutes the plain lines go too
  await plog.note(s, "sync fail", "timer offline", T0 + 2000);
  assert.ok(await plog.plan(s, T0 + 60 * 1000));                                    // a failure is sent at once
});

test("the cursor moves only after the log command is out, an unsent one is replaced, and the command is not an 'action' on Status", async () => {
  const s = new MemoryStore();
  await fill(s, [["app opened", "online"]]);
  const p1 = await plog.plan(s, T0 + 1000);
  const id1 = await outbox.enqueue(s, "phone.log", p1, T0 + 1000);
  await plog.settle(s, await outbox.states(s), T0 + 2000);
  assert.ok(!(await s.get("kv:log_sent_t")));                                       // still queued: the cursor has not moved
  await plog.note(s, "queued", "do_feedback", T0 + 3000);
  const p2 = await plog.plan(s, T0 + 4000);
  assert.equal(p2.entries.length, 2);                                               // rebuilt from the unmoved cursor: nothing lost
  const id2 = await outbox.enqueue(s, "phone.log", p2, T0 + 4000);
  assert.equal((await outbox.states(s)).filter((c) => c.type === "phone.log").length, 1);   // the unsent one was replaced
  assert.notEqual(id1, id2);
  await outbox.markSent(s, id2);
  await plog.settle(s, await outbox.states(s), T0 + 5000);
  assert.equal(await s.get("kv:log_sent_t"), p2.upto);                              // out: the cursor moves
  assert.equal(await plog.plan(s, T0 + 6000), null);                                // and nothing is sent twice
  const v = statusView({ status: null, commands: await outbox.states(s), lastSync: null, now: T0 });
  assert.equal(v.waiting, 0);                                                       // not shown as a waiting action
});

test("script error details carry the kind and the place, never the message", () => {
  assert.equal(plog.where("TypeError", "https://x.example/app.js", 42), "TypeError app.js:42");
  assert.equal(plog.where(undefined, "", 0), "Error :0");
  assert.doesNotMatch(plog.where("Err<script>", "a b/c d.js", 1), /[<> ]{2}/);
});
