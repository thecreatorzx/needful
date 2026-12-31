// Keyboard shortcuts of the Learn feed: 1 to 4 pick the answer on the current card, never while typing and never with Ctrl, Alt or Meta held.
import test from "node:test";
import assert from "node:assert/strict";

const handlers = [];
globalThis.document = {
  addEventListener: (type, fn) => {
    if (type === "keydown") handlers.push(fn);
  },
};
const { bindKeys } = await import("./app/lib/feed.js");

const option = () => ({
  clicked: 0,
  disabled: false,
  click() {
    this.clicked++;
  },
  focus() {
    this.focused = true;
  },
});
const post = (opts) => ({
  classList: { contains: () => false },
  querySelectorAll: (sel) => (sel === ".option" ? opts : []),
  querySelector: (sel) => (sel === ".option" ? opts[0] : null),
});
const key = (k, extra = {}, tag = "DIV", p = null) => {
  const e = {
    key: k,
    target: { tagName: tag, closest: () => p },
    preventDefault() {
      this.prevented = true;
    },
    ...extra,
  };
  handlers.forEach((h) => h(e));
  return e;
};

test("1 to 4 click that option on the current card; other cards and keys are untouched", () => {
  const a = [option(), option(), option()],
    b = [option(), option()],
    pa = post(a),
    pb = post(b);
  bindKeys({ querySelectorAll: () => [pa, pb] });
  const e = key("2", {}, "DIV", pa);
  assert.equal(a[1].clicked, 1);
  assert.equal(a[0].clicked, 0);
  assert.equal(b[1].clicked, 0);
  assert.ok(e.prevented);
  key("1", {}, "DIV", null); // no card focused: a stray key must not answer anything
  assert.equal(a[0].clicked, 0);
  key("4", {}, "DIV", pa); // only 3 options: nothing to pick, nothing breaks
  assert.deepEqual(
    a.map((o) => o.clicked),
    [0, 1, 0],
  );
});

test("not while typing, not with a modifier, not on a disabled option", () => {
  const a = [option()],
    pa = post(a);
  handlers.length = 0;
  bindKeys({ querySelectorAll: () => [pa] });
  key("1", {}, "TEXTAREA", pa);
  key("1", { ctrlKey: true }, "DIV", pa);
  key("1", { metaKey: true }, "DIV", pa);
  key("1", { altKey: true }, "DIV", pa);
  assert.equal(a[0].clicked, 0);
  a[0].disabled = true;
  key("1", {}, "DIV", pa);
  assert.equal(a[0].clicked, 0);
});

test("arrows or q with no cards do not throw", () => {
  handlers.length = 0;
  bindKeys({ querySelectorAll: () => [] });
  for (const k of ["ArrowLeft", "ArrowRight", "q", "ArrowDown", "ArrowUp", "1"]) key(k, {}, "DIV", null); // no cards at all: nothing happens, nothing throws
});
