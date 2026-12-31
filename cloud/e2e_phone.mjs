// A scripted phone for the Python end-to-end test (tests/test_sync_e2e.py): set up, queue a journal and a Do answer, send,
// wait for "GO" on stdin (the laptop worker runs meanwhile), sync again and print what the phone now shows as one JSON line.
import { MemoryStore } from "./app/store.js";
import { Engine } from "./app/sync.js";
import * as outbox from "./app/outbox.js";
import readline from "node:readline";

const [base, token, pass, text] = process.argv.slice(2);
const p = new Engine({ store: new MemoryStore(), fetchFn: (u, i) => fetch(base + u, i) });
await p.setup(token, pass);
await outbox.enqueue(p.store, "journal.submit", { date: "2026-12-07", text });
await outbox.enqueue(p.store, "do.feedback", { date: "2026-12-08", action_key: "area:dsa", answer: "done" });
const first = await p.sync();
console.log(JSON.stringify({ phase: "sent", first }));
const rl = readline.createInterface({ input: process.stdin });
for await (const line of rl) {
  if (line.trim() !== "GO") continue;
  const second = await p.sync();
  const states = (await outbox.states(p.store)).map((c) => `${c.type}:${c.state}:${c.code}`).sort();
  const st = await p.snap("snap-status"),
    d = await p.snap("snap-do");
  console.log(
    JSON.stringify({
      phase: "done",
      second,
      states,
      status: !!st,
      library_items: st && st.payload.library_items,
      do: !!d,
    }),
  );
  break;
}
