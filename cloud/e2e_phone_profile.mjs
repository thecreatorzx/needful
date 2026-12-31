// A scripted phone against the REAL laptop app (left running, never restarted): Setup and About me round trips.
// 1 add an area (step 1)  2 set its hours from the NEW snapshot (step 2)  3 repeat step 2 with the OLD revision: must be refused "stale", data unchanged
// 4 classify an app that is not on the list: refused.  Prints one JSON line per check and exits 1 on any failure.
import { MemoryStore } from "./app/store.js";
import { Engine } from "./app/sync.js";
import * as outbox from "./app/outbox.js";

const [base, token, pass] = process.argv.slice(2);
const p = new Engine({ store: new MemoryStore(), fetchFn: (u, i) => fetch(base + u, i) });
await p.setup(token, pass);
let bad = 0;
const log = (o) => console.log(JSON.stringify(o));
const check = (name, ok, extra = {}) => {
  if (!ok) bad++;
  log({ check: name, ok, ...extra });
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const prof = async () => (await p.store.get("snap:snap-profile"))?.payload;
const until = async (what, fn, secs = 180) => {
  const t0 = Date.now();
  for (;;) {
    await p.sync();
    const v = await fn();
    if (v) return v;
    if (Date.now() - t0 > secs * 1000) return null;
    await sleep(4000);
  }
};
const send = async (type, args) => {
  const id = await outbox.enqueue(p.store, type, args);
  const t0 = Date.now();
  const c = await until(`${type} answered`, async () =>
    (await outbox.states(p.store)).find((x) => x.id === id && ["done", "rejected", "failed"].includes(x.state)),
  );
  return c || { state: "timeout", code: null, took: Date.now() - t0 };
};

const p0 = await until("profile snapshot", prof);
check("profile snapshot arrived", !!p0);
const r1 = await send("profile.save", { step: 1, base: p0.rev["1"], form: { new_areas: "Chess" } });
check("step 1 add area saved", r1.state === "done", { code: r1.code });
const p1 = await until("new area visible", async () => {
  const x = await prof();
  return x && x.areas.some((a) => a.label === "Chess") ? x : null;
});
check("new area appears in the next snapshot", !!p1);
const chess = p1.areas.find((a) => a.label === "Chess").id;
const form = Object.fromEntries(
  p1.areas.map((a) => [`hours_${a.id}`, a.id === chess ? "4" : a.hours]).concat([[`class_${chess}`, "invest"]]),
);
const r2 = await send("profile.save", { step: 2, base: p1.rev["2"], form });
check("step 2 hours saved from the new snapshot", r2.state === "done", { code: r2.code });
const p2 = await until("hours visible", async () => {
  const x = await prof();
  const a = x && x.areas.find((q) => q.id === chess);
  return a && a.hours === "4" ? x : null;
});
check("hours and class appear in the next snapshot", !!p2 && p2.areas.find((a) => a.id === chess).class === "invest");
const r3 = await send("profile.save", { step: 2, base: p1.rev["2"], form: { [`hours_${chess}`]: "1" } }); // p1's revision is now old
check("a save from the old revision is refused as stale", r3.state === "rejected" && r3.code === "stale", {
  state: r3.state,
  code: r3.code,
});
await until("settle", async () => true);
const p3 = await prof();
check("the refused save changed nothing", p3.areas.find((a) => a.id === chess).hours === "4");
const r4 = await send("appclass.set", { device: "laptop", app: "not-in-the-list.exe", cls: "drain" });
check("an app that is not on the list is refused", r4.state === "rejected" && r4.code === "unknown_app", {
  code: r4.code,
});
log({ finished: true, failed: bad });
process.exit(bad ? 1 : 0);
