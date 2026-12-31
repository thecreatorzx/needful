// A scripted phone for the Learn/Week/Timeline end-to-end test: sync, read the three screens' data, answer the first quiz and rate the
// first card, send, wait for "GO" (the laptop worker runs meanwhile), sync again and print what the phone now shows.
import { MemoryStore } from "./app/store.js";
import { Engine } from "./app/sync.js";
import * as outbox from "./app/outbox.js";
import { learnView, timelineDays, timelineView, weekView } from "./app/views.js";
import readline from "node:readline";

const [base, token, pass, today] = process.argv.slice(2);
const p = new Engine({ store: new MemoryStore(), fetchFn: (u, i) => fetch(base + u, i) });
await p.setup(token, pass);
const first = await p.sync();
const learn = learnView({ snap: await p.snap("snap-learn"), local: {}, today });
const week = weekView(await p.snap("snap-week"));
const days = timelineDays(await p.store.keys("snap:snap-timeline-"));
const tl = timelineView(await p.snap(`snap-timeline-${days[0]}`), days[0]);
const post = learn.posts[0],
  q = post.slides.find((s) => s.type === "quiz").question;
await outbox.enqueue(p.store, "learn.quiz", { pick_id: post.pick_id, question_id: q.id, chosen: q.correct });
await outbox.enqueue(p.store, "learn.feedback", { pick_id: post.pick_id, answer: "helped" });
const sent = await p.sync();
console.log(
  JSON.stringify({
    phase: "sent",
    first,
    sent,
    learn: {
      total: learn.total,
      done: learn.done,
      claims: learn.posts.reduce((n, x) => n + x.trust.claims.claims.length, 0),
      hasCorrect: Number.isInteger(q.correct),
    },
    week: { state: week.state, rows: week.rows.length, classes: week.ledger.classes.length },
    timeline: { days, rows: tl.placed.length },
  }),
);
const rl = readline.createInterface({ input: process.stdin });
for await (const line of rl) {
  if (line.trim() !== "GO") continue;
  const second = await p.sync();
  const after = learnView({ snap: await p.snap("snap-learn"), local: {}, today });
  const states = (await outbox.states(p.store)).map((c) => `${c.type}:${c.state}:${c.code}`).sort();
  console.log(
    JSON.stringify({
      phase: "done",
      second,
      states,
      done: after.done,
      first_state: after.posts[0].state,
      helped: after.posts[0].helped,
    }),
  );
  break;
}
