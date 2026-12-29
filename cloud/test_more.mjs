// The More pages (review queue, privacy ledger, my model) on the phone: pure views, the outbox rules for their commands, and a tap on a
// button (with a tiny fake DOM) that updates the screen at once and queues the command.
import test from "node:test";
import assert from "node:assert/strict";
import { MemoryStore } from "./app/store.js";
import * as outbox from "./app/outbox.js";
import {
  checkQuotas,
  drawModel,
  drawPrivacy,
  drawReview,
  modelView,
  moreLinks,
  privacyView,
  pruneOverlay,
  reviewView,
} from "./app/more.js";

const AREAS = [
  { id: "dsa", label: "DSA" },
  { id: "gym", label: "Gym" },
  { id: "other", label: "Other" },
];
const REVIEW = {
  payload: {
    day: "2026-12-16",
    total: 33,
    areas: AREAS,
    items: [
      {
        id: 7,
        date: "2026-12-15",
        start: "2026-12-15T22:00",
        end: "2026-12-15T23:00",
        minutes: 60,
        activity: "Graphs",
        area: null,
        area_label: null,
        reason: "no area",
      },
      {
        id: 8,
        date: "2026-12-14",
        start: null,
        end: null,
        minutes: null,
        activity: "",
        area: "gym",
        area_label: "Gym",
        reason: "area unsure",
      },
    ],
  },
  updated_at: 1000,
};
const MODEL = {
  payload: {
    quotas: [
      { slot: 1, name: "Near a gap in your week", value: 4 },
      { slot: 2, name: "From your own areas", value: 3 },
      { slot: 3, name: "Outside your areas", value: 3 },
    ],
    limits: { each_max: 10, total_min: 6, total_max: 14, slot3_min: 2 },
    sources: {
      help: [{ name: "Src A", mean: 0.8, count: 5, words: "tends to help" }],
      not: [{ name: "Src B", mean: 0.2, count: 4, words: "tends not to" }],
    },
    areas: { help: [], not: [] },
    learned_rows: 2,
    tiers: { primary: ["a.org"], established: [], independent: [] },
    do: { min_minutes: 10 },
  },
  updated_at: 1000,
};

// a minimal fake DOM: enough for el(), btn() and the views to build and be walked
class Node {
  constructor(tag, cls, text) {
    this.tag = tag;
    this.cls = cls || "";
    this.text = text || "";
    this.children = [];
    this.l = {};
    this.attrs = {};
  }
  append(...k) {
    this.children.push(...k);
  }
  replaceChildren(...k) {
    this.children = k;
  }
  setAttribute(k, v) {
    this.attrs[k] = v;
  }
  remove() {}
  addEventListener(t, f) {
    this.l[t] = f;
  }
  set textContent(v) {
    this.text = v;
  }
  get textContent() {
    return this.text;
  }
  walk(f) {
    f(this);
    this.children.forEach((c) => c.walk(f));
  }
}
const el = (tag, cls, text) => new Node(tag, cls, text);
const btn = (label, fn, cls) => {
  const b = el("button", cls, label);
  b.addEventListener("click", fn);
  return b;
};
const buttons = (n) => {
  const out = [];
  n.walk((x) => {
    if (x.tag === "button") out.push(x);
  });
  return out;
};
const texts = (n) => {
  const out = [];
  n.walk((x) => {
    if (x.text) out.push(x.text);
  });
  return out;
};
function ctx(store, snaps) {
  const calls = { queued: [], renders: 0, syncs: 0 };
  return {
    calls,
    c: {
      el,
      btn,
      store,
      engine: { snap: async (id) => snaps[id] },
      queue: async (t, a) => {
        calls.queued.push([t, a]);
        return outbox.enqueue(store, t, a);
      },
      syncSoon: () => calls.syncs++,
      render: () => calls.renders++,
    },
  };
}

test("review view: items, hint words, the area a confirm would keep, rest waiting on the laptop, taps hide an item at once", () => {
  const v = reviewView(REVIEW);
  assert.equal(v.items.length, 2);
  assert.equal(v.left, 31);
  assert.equal(v.items[0].canConfirm, false);
  assert.match(v.items[0].hint, /No area/);
  assert.match(v.items[0].text, /22:00–23:00 Graphs \(60 min\)/);
  assert.equal(v.items[1].canConfirm, true);
  assert.equal(v.items[1].areaLabel, "Gym");
  assert.match(v.items[1].text, /\(no text\) \(\? min\)/);
  const after = reviewView(REVIEW, { 7: "confirm" });
  assert.deepEqual(
    after.items.map((i) => i.id),
    [8],
  );
  assert.equal(after.handled, 1);
  assert.equal(reviewView(null).state, "waiting");
});

test("a tap the laptop refused is dropped from the overlay so the item comes back; ids gone from the snapshot are dropped too", () => {
  const cmds = [
    { type: "episode.reject", args: { episode_id: 7 }, state: "rejected" },
    { type: "episode.confirm", args: { episode_id: 8 }, state: "sent" },
  ];
  const r = pruneOverlay({ 7: "reject", 8: "confirm", 99: "reject" }, REVIEW.payload.items, cmds);
  assert.deepEqual(r.overlay, { 8: "confirm" });
  assert.deepEqual(r.refused, ["7"]);
});

test("outbox rules: confirm/reject replace an unsent twin; quotas keep only the newest; a reset can be sent again after it finished", async () => {
  const s = new MemoryStore();
  await outbox.enqueue(s, "episode.confirm", { episode_id: 8 }, 1);
  await outbox.enqueue(s, "episode.confirm", { episode_id: 8 }, 2);
  await outbox.enqueue(s, "episode.reject", { episode_id: 7 }, 3);
  assert.equal((await outbox.states(s)).length, 2);
  await outbox.enqueue(s, "model.quotas", { q1: 4, q2: 3, q3: 3 }, 10);
  await outbox.enqueue(s, "model.quotas", { q1: 5, q2: 3, q3: 3 }, 11);
  const q = (await outbox.states(s)).filter((c) => c.type === "model.quotas");
  assert.equal(q.length, 1);
  assert.equal(q[0].args.q1, 5);
  await outbox.enqueue(s, "model.reset", {}, 20);
  await outbox.enqueue(s, "model.reset", {}, 21); // still queued: the newer press replaces it
  assert.equal((await outbox.states(s)).filter((c) => c.type === "model.reset").length, 1);
  const first = (await outbox.states(s)).find((c) => c.type === "model.reset");
  await outbox.markSent(s, first.id);
  await s.set(`res:${first.id}`, { payload: { status: "done", code: "ok" } });
  await outbox.enqueue(s, "model.reset", {}, 30); // a second reset is not dropped
  assert.equal((await outbox.states(s)).filter((c) => c.type === "model.reset").length, 2);
});

test("quota check mirrors the laptop rules", () => {
  assert.equal(checkQuotas(4, 3, 3), "");
  assert.equal(checkQuotas(0, 4, 2), "");
  assert.equal(checkQuotas(10, 2, 2), "");
  for (const bad of [
    [4, 3, 1],
    [1, 1, 3],
    [5, 5, 5],
    [11, 1, 2],
    [-1, 5, 3],
    [4.5, 3, 3],
    [NaN, 3, 3],
  ])
    assert.notEqual(checkQuotas(...bad), "", JSON.stringify(bad));
});

test("model view: words, a local quota change until the laptop's newer snapshot wins, a reset blanks the learned lists", () => {
  const v = modelView(MODEL);
  assert.deepEqual(v.sources, ["Src A: tends to help (5 answers)", "Src B: tends not to (4 answers)"]);
  assert.deepEqual(v.tiers, ["primary: a.org", "established: none", "independent: none"]);
  assert.equal(modelView(MODEL, { quotas: { q1: 6, q2: 3, q3: 3, at: 2000 } }).quotas[0].value, 6);
  assert.equal(modelView(MODEL, { quotas: { q1: 6, q2: 3, q3: 3, at: 500 } }).quotas[0].value, 4); // the snapshot is newer: it wins
  const r = modelView(MODEL, { reset: { at: 2000 } });
  assert.deepEqual(r.sources, []);
  assert.equal(r.pendingReset, true);
});

test("privacy view shows host, kind, count and KB only", () => {
  const v = privacyView({
    payload: {
      never: ["What never leaves your laptop unencrypted: journals, tracker data, profile."],
      days: [
        {
          date: "2026-12-16",
          sent: [{ host: "x.workers.dev", purpose: "snap-do", count: 2, kb: 1.5 }],
          fetched: [{ host: "feeds.example.org", count: 1 }],
        },
      ],
    },
    updated_at: 1,
  });
  assert.deepEqual(v.days[0].sent, ["x.workers.dev: snap-do, 2 times, 1.5 KB"]);
  assert.deepEqual(v.days[0].fetched, ["feeds.example.org: 1 request"]);
  assert.equal(privacyView(null).state, "waiting");
});

test("tapping Confirm hides the item at once and queues episode.confirm; Reject and an area queue theirs", async () => {
  const s = new MemoryStore(),
    { c, calls } = ctx(s, { "snap-review": REVIEW });
  let out = el("div");
  await drawReview(out, c);
  const find = (label) => buttons(out).find((b) => b.text === label);
  assert.ok(find("Confirm Gym") && find("Reject") && find("DSA"));
  await find("Confirm Gym").l.click();
  await new Promise((r) => setTimeout(r, 5));
  assert.deepEqual(calls.queued, [["episode.confirm", { episode_id: 8 }]]);
  assert.equal(calls.syncs, 1);
  assert.equal(calls.renders, 1);
  out = el("div");
  await drawReview(out, c);
  assert.ok(!buttons(out).some((b) => b.text === "Confirm Gym")); // hidden at once
  await buttons(out)
    .find((b) => b.text === "Gym")
    .l.click();
  assert.deepEqual(calls.queued[1], ["episode.assign", { episode_id: 7, area: "gym" }]);
  await buttons(out)
    .find((b) => b.text === "Reject")
    .l.click();
  assert.deepEqual(calls.queued[2], ["episode.reject", { episode_id: 7 }]);
});

test("My model: a bad quota is refused on the phone; a good one is queued; reset needs a second tap", async () => {
  const s = new MemoryStore(),
    { c, calls } = ctx(s, { "snap-model": MODEL });
  const out = el("div");
  await drawModel(out, c);
  let inputs = [];
  out.walk((x) => {
    if (x.tag === "input") inputs.push(x);
  });
  assert.equal(inputs.length, 3);
  inputs[2].value = "1";
  await buttons(out)
    .find((b) => b.text === "Save")
    .l.click();
  assert.equal(calls.queued.length, 0);
  inputs[0].value = "5";
  inputs[2].value = "3";
  await buttons(out)
    .find((b) => b.text === "Save")
    .l.click();
  assert.deepEqual(calls.queued, [["model.quotas", { q1: 5, q2: 3, q3: 3 }]]);
  const box = out.children.find(
    (n) => n.tag === "div" && n.children[0] && n.children[0].text === "Reset learned preferences",
  );
  assert.ok(box);
  box.children[0].l.click(); // first tap only asks
  assert.equal(calls.queued.length, 1);
  await buttons(box)
    .find((b) => b.text.startsWith("Yes"))
    .l.click();
  assert.deepEqual(calls.queued[1], ["model.reset", {}]);
});

test("privacy page draws; the links list offers all three pages", async () => {
  const out = el("div");
  await drawPrivacy(out, {
    el,
    engine: { snap: async () => ({ payload: { never: ["n"], days: [] }, updated_at: 1 }) },
  });
  assert.ok(texts(out).includes("Nothing was sent or fetched in this time."));
  const links = [];
  moreLinks(el).walk((x) => {
    if (x.tag === "a") links.push(x.text);
  });
  assert.deepEqual(links, ["Review queue", "Privacy ledger", "Learn settings"]);
});

test("Sync phone data now is a repeatable command: a second press after the first finished is not dropped", async () => {
  const s = new MemoryStore();
  await outbox.enqueue(s, "phonedata.sync", {}, 1);
  const first = (await outbox.states(s)).find((c) => c.type === "phonedata.sync");
  await outbox.markSent(s, first.id);
  await s.set(`res:${first.id}`, { payload: { status: "done", code: "ok" } }); // finished
  await outbox.enqueue(s, "phonedata.sync", {}, 2);
  assert.equal((await outbox.states(s)).filter((c) => c.type === "phonedata.sync").length, 2);
});

test("sync report: each part says done, failed or not done, with the reason", async () => {
  const { syncReportRows } = await import("./app/views.js");
  const online = {
    rows: [
      { name: "Laptop", state: "ok", text: "connected (seen just now)" },
      { name: "Phone data file", state: "ok", text: "changed 3 min ago" },
    ],
  };
  const away = { rows: [{ name: "Laptop", state: "bad", text: "NOT CONNECTED, last seen 2 h ago" }] };
  const good = syncReportRows({
    cloud: { ok: true, sent: 1, got: 2 },
    conns: online,
    data: { state: "done" },
    check: { state: "done" },
    checkSummary: "all fine",
  });
  assert.deepEqual(
    good.map((r) => r.state),
    ["ok", "ok", "ok", "ok"],
  );
  assert.match(good[0].text, /sent 1, received 2/);
  assert.match(good[2].text, /Phone data file: changed 3 min ago/);
  assert.equal(good[3].text, "all fine");
  const off = syncReportRows({
    cloud: { ok: true, sent: 0, got: 0 },
    conns: away,
    data: { state: "queued" },
    check: { state: "sent" },
  });
  assert.deepEqual(
    off.map((r) => r.state),
    ["ok", "bad", "wait", "wait"],
  );
  assert.match(off[2].text, /not connected/);
  const down = syncReportRows({ cloud: { ok: false, reason: "offline" }, conns: away, data: null, check: null });
  assert.equal(down[0].state, "bad");
  assert.match(down[0].text, /no internet/);
  assert.equal(down[2].state, "wait");
  const rej = syncReportRows({
    cloud: { ok: true },
    conns: online,
    data: { state: "rejected", code: "commands_off" },
    check: { state: "failed" },
  });
  assert.deepEqual(
    rej.slice(2).map((r) => r.state),
    ["bad", "bad"],
  );
});
