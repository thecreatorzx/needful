import test from "node:test";
import assert from "node:assert/strict";
import { decide, canScroll, pageAfter, EDGE } from "./app/lib/swipenav.js";
const W = 390;
test("a clear sideways flick is a page swipe, following the finger", () => {
  assert.equal(decide(120, 10, 250, 200, W), -1);   // drag right: previous page
  assert.equal(decide(-120, 10, 250, 200, W), 1);   // drag left: next page
});
test("short, slow, steep or edge-started touches are not page swipes", () => {
  assert.equal(decide(40, 0, 200, 200, W), 0);
  assert.equal(decide(120, 10, 900, 200, W), 0);
  assert.equal(decide(100, 90, 250, 200, W), 0);     // mostly vertical: the Learn pager or a scroll
  assert.equal(decide(120, 0, 250, EDGE - 1, W), 0); // the phone's own back gesture
  assert.equal(decide(-120, 0, 250, W - EDGE + 1, W), 0);
});
test("a sideways scroller that can still move keeps the swipe", () => {
  const box = (sl, cw, sw) => ({ scrollLeft: sl, clientWidth: cw, scrollWidth: sw });
  assert.equal(canScroll(box(0, 300, 900), 1), true);     // more to the right
  assert.equal(canScroll(box(0, 300, 900), -1), false);   // at its start
  assert.equal(canScroll(box(600, 300, 900), 1), false);  // at its end
  assert.equal(canScroll(box(600, 300, 900), -1), true);
  assert.equal(canScroll(box(0, 300, 300), 1), false);    // nothing to scroll (a one-part card)
});
test("pages end at both ends", () => {
  const o = ["do", "learn", "journal"];
  assert.equal(pageAfter(o, "do", -1), null); assert.equal(pageAfter(o, "do", 1), "learn"); assert.equal(pageAfter(o, "journal", 1), null); assert.equal(pageAfter(o, "week", 1), null);
});
