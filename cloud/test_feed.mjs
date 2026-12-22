// The renderer's pure helpers (the gate, progress text). The DOM part is checked by hand on the first laptop run.
import { test } from "node:test";
import assert from "node:assert/strict";
import { firstOpen, progressText } from "../src/needful/api/web/static/feed.js";

const P = (...states) => states.map((state) => ({ state }));

test("no card waits for another: the first open card is found only for the finished line", () => {
  assert.equal(firstOpen(P("done", "open", "open", "open")), 1);
  assert.equal(firstOpen(P("done", "skipped")), -1);
  assert.equal(firstOpen(P("skipped", "open", "open")), 1);
});

test("progress text", () => {
  assert.equal(progressText(3, 10), "3 of 10 done today");
  assert.equal(progressText(0, 0), "");
});
