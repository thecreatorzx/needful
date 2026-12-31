// A scripted phone for the real-time test: sends a Do answer, then polls every 20 s until the laptop (left running, never restarted) answers,
// and prints how long that took. A second command goes out later, so a pickup after a long quiet spell is timed too.
import { MemoryStore } from "./app/store.js";
import { Engine } from "./app/sync.js";
import * as outbox from "./app/outbox.js";

const [base, token, pass, totalMin = "33", secondAtMin = "20"] = process.argv.slice(2);
const p = new Engine({ store: new MemoryStore(), fetchFn: (u, i) => fetch(base + u, i) });
await p.setup(token, pass);
const t0 = Date.now(),
  el = () => Math.round((Date.now() - t0) / 1000);
const log = (o) => console.log(JSON.stringify({ t: el(), ...o }));
const day = new Date().toISOString().slice(0, 10);
const sent = new Map();
const send = async (name, answer) => {
  const id = await outbox.enqueue(p.store, "do.feedback", { date: day, action_key: `area:${name}`, answer });
  sent.set(id, { name, at: el() });
  log({ ev: "enqueued", name });
};
const first = await p.sync();
log({ ev: "first sync", ok: first.ok, got: first.got, snapshots: (await p.store.keys("snap:")).length });
await send("dsa", "done");
let secondDone = false;
while (el() < Number(totalMin) * 60) {
  const r = await p.sync();
  for (const c of await outbox.states(p.store)) {
    const s = sent.get(c.id);
    if (s && !s.seen && ["done", "rejected", "failed"].includes(c.state)) {
      s.seen = true;
      log({ ev: "answered", name: s.name, state: c.state, code: c.code, waited_s: el() - s.at });
    }
  }
  if (!secondDone && el() >= Number(secondAtMin) * 60) {
    secondDone = true;
    await send("prep", "not_now");
  }
  if (!r.ok) log({ ev: "sync failed", reason: r.reason });
  await new Promise((r2) => setTimeout(r2, 20000));
}
log({ ev: "finished", answered: [...sent.values()].filter((s) => s.seen).length, sent: sent.size });
