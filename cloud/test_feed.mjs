// The renderer's pure helpers (the gate, progress text). The DOM part is checked by hand on the first laptop run.
import { test } from "node:test";
import assert from "node:assert/strict";
import { firstOpen, isLocked, progressText } from "../src/needful/api/web/static/feed.js";

const P = (...states) => states.map((state) => ({ state }));

test("the gate: posts after the first open one are locked, everything opens when all are done", () => {
  const posts = P("done", "open", "open", "open");
  assert.equal(firstOpen(posts), 1);
  assert.deepEqual([0, 1, 2, 3].map((i) => isLocked(posts, i)), [false, false, true, true]);
  assert.equal(firstOpen(P("done", "skipped")), -1);
  assert.deepEqual([0, 1].map((i) => isLocked(P("done", "skipped"), i)), [false, false]);
  assert.equal(isLocked(P("skipped", "open", "open"), 1), false); // a skipped post does not hold the gate
});

test("progress text", () => {
  assert.equal(progressText(3, 10), "3 of 10 done today");
  assert.equal(progressText(0, 0), "");
});
