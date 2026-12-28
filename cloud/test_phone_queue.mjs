// Pressing a button twice must not stack requests; the phone's own log never holds journal text.
import test from "node:test";
import assert from "node:assert/strict";
import { MemoryStore } from "./app/store.js";
import * as outbox from "./app/outbox.js";
import * as plog from "./app/log.js";
import { checkView, journalView, statusView, weekView } from "./app/views.js";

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

test("the phone log keeps the newest 1000 events, formats lines and holds no more than names and codes", async () => {
  const s = new MemoryStore();
  for (let i = 0; i < 1005; i++) await plog.note(s, "sync ok", `n${i}`, Date.UTC(2026, 11, 11, 10, 0, i % 60));
  const list = await plog.read(s);
  assert.equal(list.length, 1000);
  assert.equal(list[999].d, "n1004");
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

// ---- the commands that have phone screens now: more cards, weekly rating, assign an area, system check
test("a repeated tap on rating, assigning, load more or Check system leaves one unsent command; a different one stays", async () => {
  const s = new MemoryStore();
  await outbox.enqueue(s, "week.rate", { week: "2026-W50", area: "dsa", rating: 3 }, 1);
  await outbox.enqueue(s, "week.rate", { week: "2026-W50", area: "dsa", rating: 4 }, 2);
  await outbox.enqueue(s, "week.rate", { week: "2026-W50", area: "prep", rating: 2 }, 3);
  await outbox.enqueue(s, "episode.assign", { episode_id: 7, area: "dsa" }, 4);
  await outbox.enqueue(s, "episode.assign", { episode_id: 7, area: "prep" }, 5);
  await outbox.enqueue(s, "learn.more", {}, 6);
  await outbox.enqueue(s, "learn.more", {}, 7);
  await outbox.enqueue(s, "status.check", {}, 8);
  await outbox.enqueue(s, "status.check", {}, 9);
  const all = await outbox.states(s);
  assert.equal(all.length, 5);
  assert.equal(all.find((c) => c.type === "week.rate" && c.args.area === "dsa").args.rating, 4);
  assert.equal(all.find((c) => c.type === "episode.assign").args.area, "prep");
});

test("the Week view offers the rating and the unassigned episodes; the check view keeps only what needs a look", () => {
  const n = { days: ["2026-12-10"], rows: {}, coverage_days: 4, window_days: 7, enough: true, min_days: 4, today: {} };
  const led = { covered_days: ["2026-12-10"], window_days: 7, tracker_days: 1, unrecorded_days: [], by_day: { "2026-12-10": { invest: 0, maintain: 0, rest: 0, drain: 0 } }, by_class: { invest: 0, maintain: 0, rest: 0, drain: 0 }, by_area: {}, hide_drain: false, drain_cost: [] };
  const payload = { day: "2026-12-11", week: "2026-W50", n, led, areas: { dsa: { label: "DSA" }, other: { label: "Else" } }, rated: { dsa: 4 }, rate_areas: ["dsa"],
    todo: [{ id: 7, date: "2026-12-10", activity: "Reading", minutes: 30 }], vals: {}, frustrations: [], commitments: { overdue: [], upcoming: [], undated: [] } };
  const v = weekView({ payload, updated_at: Date.now() });
  assert.deepEqual(v.rate, [{ id: "dsa", label: "DSA", rating: 4 }]);
  assert.equal(v.week, "2026-W50");
  assert.deepEqual(v.todo, [{ id: 7, text: "2026-12-10 Reading (30 min)" }]);
  assert.deepEqual(v.areaOptions, [{ id: "dsa", label: "DSA" }]);
  assert.equal(v.summary, "You are on track with every target this week.");
  assert.deepEqual(v.bars, []);   // no row has a target: nothing to draw
  const withBars = weekView({ payload: { ...payload, n: { ...n, rows: { a: { label: "DSA", gap: 90, actual: 330, target_scaled: 420, weight: 1 }, b: { label: "Else", gap: null, actual: 60, target_scaled: null, weight: 0 }, c: { label: "Prep", gap: -30, actual: 270, target_scaled: 240, weight: 0 } } } }, updated_at: Date.now() }).bars;
  assert.deepEqual(withBars.map((b) => [b.label, b.cls, b.note]), [["DSA", "bar-behind", "behind by 1.5 h"], ["Prep", "bar-ok", "on target, ahead by 0.5 h"]]);   // no-target rows are left out   // no row is behind
  const behind = (rows, enough = true) => weekView({ payload: { ...payload, n: { ...n, enough, rows } }, updated_at: Date.now() }).summary;
  assert.equal(behind({ a: { label: "DSA", gap: 90, actual: 0, weight: 1 }, b: { label: "Prep", gap: 216, actual: 0, weight: 1 }, c: { label: "Rest", gap: -30, actual: 0, weight: 0 }, d: { label: "Else", gap: null, actual: 0, weight: 0 } }),
    "Behind your targets: Prep 3.6 h, DSA 1.5 h.");   // biggest first; ahead of target and no-target rows are left out
  assert.equal(behind({ a: { label: "DSA", gap: 90, actual: 0, weight: 1 } }, false), "");   // not enough journaled days: no claim about gaps
  assert.equal(checkView(null), null);
  const c = checkView({ payload: { at: "2026-12-11T21:00:00", summary: "1 problem", rows: [["PASS", "database", "ok"], ["FAIL", "ollama", "not reachable"], ["INFO", "x", "y"]] } });
  assert.deepEqual(c.problems, ["FAIL ollama: not reachable"]);
  assert.equal(c.summary, "1 problem");
});

// ---- Setup and About me on the phone
import { collect, fieldsFor, progress, startValues } from "./app/setup.js";

const PROFILE = { state: "step", step: 2, missing: [["a weekly target for at least one area", "x", 2]], class_help: { invest: "builds me" }, classes: ["invest", "maintain", "rest", "drain"],
  ex_areas: ["Fitness"], ex_anchors: ["morning", "lunch"], rev: { 1: "r1", 2: "r2", 3: "r3", 4: "r4", 5: "r5", 6: "r6" },
  areas: [{ id: "dsa", label: "DSA", hours: "5", class: "invest", better_3m: "", short_run: "", long_run: "", description: "", keywords: "graph" }],
  archived: [{ id: "old", label: "Old" }], anchors: [{ id: 3, name: "lunch", time: "13:00" }], quiet_start: "22:00", quiet_end: "07:00",
  topics: ["AI", "Money"], region: "India", goal: "grow", llm_mode: "local", phone_tracking: "", apps: [] };

test("each step's fields carry exactly the names the laptop savers read", () => {
  const names = (n) => fieldsFor(n, PROFILE).map((f) => f.name);
  assert.deepEqual(names(1), ["label_dsa", "archive_dsa", "restore", "new_areas", "chip_area"]);
  assert.deepEqual(names(2), ["hours_dsa", "class_dsa", "desc_dsa", "kw_dsa", "better_3m_dsa", "short_run_dsa", "long_run_dsa"]);
  assert.ok(["an_3", "at_3", "ar_3", "chip_anchor", "new_name_0", "new_time_2", "quiet_start", "quiet_end"].every((x) => names(3).includes(x)));
  assert.deepEqual(names(4), ["topics", "region"]);
  assert.deepEqual(names(5), ["goal"]);
  assert.deepEqual(names(6), []);   // neither choice does anything yet, so the phone does not ask
  assert.equal(fieldsFor(3, PROFILE).find((f) => f.name === "chip_anchor").options.map((o) => o[0]).join(), "morning");   // lunch already exists
});

test("collect sends a checkbox only when ticked, keeps empty text (it clears a value) and lists for chips", () => {
  const fs = fieldsFor(1, PROFILE);
  const form = collect(fs, { label_dsa: "DSA 2", archive_dsa: false, restore: ["old"], new_areas: "Chess\nPiano", chip_area: [] });
  assert.deepEqual(form, { label_dsa: "DSA 2", restore: ["old"], new_areas: "Chess\nPiano", chip_area: [] });
  assert.equal(collect(fs, { archive_dsa: true, label_dsa: "x" }).archive_dsa, "1");
  assert.equal(collect(fieldsFor(2, PROFILE), { hours_dsa: "" }).hours_dsa, "");
  assert.equal(collect(fieldsFor(2, PROFILE), {}).class_dsa, "invest");   // untouched fields keep the snapshot's value
});

test("a sent draft stays on screen until the laptop's revision for that step changes", () => {
  const fs = fieldsFor(5, PROFILE);
  const draft = { base: "r5", form: { goal: "a new goal" } };
  assert.equal(startValues(fs, draft, "r5").goal, "a new goal");        // not applied yet
  assert.equal(startValues(fs, draft, "r5b").goal, "grow");             // the laptop applied or changed it: the snapshot wins
  assert.equal(startValues(fs, null, "r5").goal, "grow");
  assert.ok(progress(PROFILE).startsWith("Step 2 of 6.") && progress({ ...PROFILE, state: "done" }).startsWith("Setup is done"));
});

test("a repeated save of one step replaces the unsent one; another step and an app class stay separate", async () => {
  const s = new MemoryStore();
  await outbox.enqueue(s, "profile.save", { step: 2, base: "a", form: { x: "1" } }, 1);
  await outbox.enqueue(s, "profile.save", { step: 2, base: "a", form: { x: "2" } }, 2);
  await outbox.enqueue(s, "profile.save", { step: 3, base: "a", form: {} }, 3);
  await outbox.enqueue(s, "appclass.set", { device: "laptop", app: "a.exe", cls: "drain" }, 4);
  await outbox.enqueue(s, "appclass.set", { device: "laptop", app: "a.exe", cls: "rest" }, 5);
  const all = await outbox.states(s);
  assert.equal(all.length, 3);
  assert.equal(all.find((c) => c.type === "profile.save" && c.args.step === 2).args.form.x, "2");
  assert.equal(all.find((c) => c.type === "appclass.set").args.cls, "rest");
  assert.equal(outbox.explain({ state: "rejected", code: "stale" }).startsWith("Not accepted: the laptop changed"), true);
});

// ---- page opens are logged but never trigger a log send by themselves
import * as plogm from "./app/log.js";
test("opening pages adds log lines that do not trigger a send; they ride along with the next real one", async () => {
  const s = new MemoryStore();
  const t0 = Date.now();
  await s.set("kv:log_sent_at", t0);                                    // the log was sent a moment ago
  await plogm.note(s, "page", "do", t0 + 1); await plogm.note(s, "page", "week", t0 + 2);
  await plogm.note(s, "sync ok", "timer sent=0 got=0", t0 + 3);
  assert.equal(await plogm.plan(s, t0 + 4), null);                      // only page and plain sync lines: nothing is sent
  await plogm.note(s, "queued", "do.feedback", t0 + 5);                 // a real event
  const p = await plogm.plan(s, t0 + 6);
  assert.equal(p.entries.map((e) => e.ev).join(), "page,page,sync ok,queued");   // the page lines are in the batch
});

import { readFileSync } from "node:fs";
test("the phone shell version in version.js matches the service worker cache name and is in its file list", () => {
  const v = readFileSync(new URL("./app/version.js", import.meta.url), "utf8"), sw = readFileSync(new URL("./app/sw.js", import.meta.url), "utf8");
  const shell = v.match(/SHELL = "([^"]+)"/)[1];
  assert.equal(sw.match(/const V = "needful-phone-([^"]+)"/)[1], shell);
  assert.ok(sw.includes('"/version.js"'));
});

test("log lines written at the same moment are all kept, in order (no lost 'app opened')", async () => {
  const s = new MemoryStore();
  await Promise.all([plogm.note(s, "app opened", "online shell=v9", 1), plogm.note(s, "page", "do", 2), plogm.note(s, "sync ok", "start", 3), plogm.note(s, "page", "journal", 4)]);
  assert.deepEqual((await plogm.read(s)).map((e) => e.ev), ["app opened", "page", "sync ok", "page"]);
});


test("pressing Load more or Check system again after the first finished sends a NEW command (they have no arguments, so they always look identical)", async () => {
  const s = new MemoryStore();
  for (const type of ["learn.more", "status.check"]) {
    await outbox.enqueue(s, type, {});
    const a = await outbox.enqueue(s, type, {});   // not sent yet: the newer press replaces the older one, so one waits
    assert.equal((await outbox.pending(s)).filter((c) => c.type === type).length, 1);
    await outbox.markSent(s, a);
    assert.equal(await outbox.enqueue(s, type, {}), a, "sent and unanswered: still the same command");
    await s.set(`res:${a}`, { payload: { status: "done", code: "ok" } });
    const b = await outbox.enqueue(s, type, {});
    assert.notEqual(b, a, "finished: the next press is a new command");
  }
  const w = await outbox.enqueue(s, "week.rate", { week: "w", area: "a", rating: 3 });
  await outbox.markSent(s, w);
  await s.set(`res:${w}`, { payload: { status: "done", code: "ok" } });
  assert.equal(await outbox.enqueue(s, "week.rate", { week: "w", area: "a", rating: 3 }), w, "an identical finished rating is still not repeated");
});

test("learn.recall: one answer per recall (a later unsent one replaces the first; another recall stays separate; a sent one is not doubled)", async () => {
  const s = new MemoryStore();
  await outbox.enqueue(s, "learn.recall", { recall_id: 7, question_id: 11, chosen: 0 }, 1);
  await outbox.enqueue(s, "learn.recall", { recall_id: 7, question_id: 11, chosen: 1 }, 2);
  await outbox.enqueue(s, "learn.recall", { recall_id: 8, question_id: 12, chosen: 1 }, 3);
  const list = await outbox.pending(s);
  assert.equal(list.length, 2);
  assert.equal(list.find((c) => c.args.recall_id === 7).args.chosen, 1);
  const first = list.find((c) => c.args.recall_id === 8);
  await outbox.markSent(s, first.id);
  assert.equal(await outbox.enqueue(s, "learn.recall", { recall_id: 8, question_id: 12, chosen: 1 }, 4), first.id);
  assert.equal((await outbox.states(s)).length, 2);
});
