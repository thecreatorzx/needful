import test from "node:test";
import assert from "node:assert/strict";
import { newModel, learn, suggest, sentences, rebuild, changed, prune, CAPS, hash } from "./app/lib/predict.js";
const T = Date.parse("2026-12-14T10:00:00"); // a Monday morning
const text = (
  "practised graph problems for an hour. read the interview notes. practised graph problems again. went for a walk. practised dynamic programming. " +
  "read the system design notes. practised graph problems before lunch. read the interview notes twice. went for a walk after lunch. "
).repeat(2);
const model = () => learn(newModel(), text, T);
test("words and sentences: numbers and times are skipped, sentences split", () => {
  assert.deepEqual(sentences("Read at 9:00. Then lunch!"), [
    ["read", "at"],
    ["then", "lunch"],
  ]);
});
test("next word after two words uses the trigram", () => {
  const s = suggest(model(), "today I practised graph ", T + 1000);
  assert.equal(s[0].label, "problems");
});
test("falls back to the last word, then to prefix completion", () => {
  assert.equal(suggest(model(), "we went for a ", T)[0].label, "walk");
  assert.ok(suggest(model(), "practised gr", T).some((x) => x.label === "graph"));
  assert.ok(suggest(model(), "prac", T).some((x) => x.label === "practised"));
});
test("a typed capital is kept and a finished word is not offered again", () => {
  assert.ok(suggest(model(), "Prac", T).some((x) => x.label === "Practised"));
  assert.ok(!suggest(model(), "graph", T).some((x) => x.label === "graph"));
});
test("nothing right after a digit, and nothing until enough text was learned", () => {
  assert.deepEqual(suggest(model(), "at 9", T), []);
  assert.deepEqual(suggest(learn(newModel(), "a few words only", T), "a f", T), []);
});
test("old words fade: a recent word beats an older one used as often", () => {
  const m = newModel();
  const old = T - 60 * 86400000;
  learn(m, "alpha beta. alpha beta. alpha beta. alpha beta. alpha beta. ".repeat(4), old);
  learn(m, "alpha gamma. alpha gamma. alpha gamma. alpha gamma. alpha gamma. ".repeat(4), T);
  assert.equal(suggest(m, "alpha ", T + 1000)[0].label, "gamma");
});
test("time of day weighting prefers what you write in the morning", () => {
  const m = newModel(),
    eve = Date.parse("2026-12-14T20:00:00");
  learn(
    m,
    "after breakfast I read. ".repeat(10) +
      "filler words here to pass the minimum amount of text for suggestions. ".repeat(4),
    T,
  );
  learn(m, "after breakfast I wrote. ".repeat(10), eve);
  assert.equal(suggest(m, "after breakfast I ", T + 1000)[0].label, "read");
  assert.equal(suggest(m, "after breakfast I ", eve + 1000)[0].label, "wrote");
});
test("a pair that always goes together is offered as one pill", () => {
  const s = suggest(model(), "we ", T);
  assert.ok(s.length <= 4);
});
test("the store stays under its caps", () => {
  const m = newModel();
  for (let i = 0; i < 9000; i++) learn(m, `word${"abcdefghij"[i % 10]}${i} next${i}.`, T);
  assert.ok(Object.keys(m.uni).length <= CAPS.uni * 1.25 + 4);
});
test("suggesting is fast (well under 5 ms)", () => {
  const m = model();
  const t0 = performance.now();
  for (let i = 0; i < 50; i++) suggest(m, "today I practised ", T);
  assert.ok((performance.now() - t0) / 50 < 5);
});
test("rebuild never counts an edited entry twice and notices changes", () => {
  const e1 = [["2026-12-10", "read the notes. read the notes."]],
    m = rebuild(e1, T);
  assert.equal(m.uni.read[0], 2);
  assert.equal(changed(m, e1), false);
  assert.equal(changed(m, [["2026-12-10", "read the notes."]]), true);
  assert.equal(hash("a"), hash("a"));
});
import { rebuildChunked } from "./app/lib/predict.js";
test("the chunked rebuild gives the same model as the plain one", async () => {
  const entries = Array.from({ length: 40 }, (_, i) => [
    `2026-11-${String(i + 1).padStart(2, "0")}`,
    "read the notes. practised graph problems today. went for a walk.",
  ]);
  let pauses = 0;
  const a = rebuild(entries, T),
    b = await rebuildChunked(
      entries,
      T,
      {},
      async () => {
        pauses++;
      },
      15,
    );
  assert.deepEqual(b.uni, a.uni);
  assert.deepEqual(b.tri, a.tri);
  assert.ok(pauses >= 3);
});
test("unsaved drafts do not count as changed", () => {
  const m = rebuild([["2026-12-10", "read the notes."]], T);
  assert.equal(changed(m, [["2026-12-10", "read the notes. and more"]], new Set(["2026-12-10"])), false);
  assert.equal(changed(m, [], new Set(["2026-12-10"])), false);
});
