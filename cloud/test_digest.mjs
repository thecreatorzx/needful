// Run:  node --test cloud/   The same cases as tests/test_digest.py: the JS and Python checkers must agree.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { check } from "./digest.js";

const cases = JSON.parse(readFileSync(new URL("../tests/fixtures/digest/cases.json", import.meta.url), "utf8"));
for (const c of cases) test(`shared fixture: ${c.name}`, () => assert.deepEqual(check(c.raw, c.text), c.expected));

test("one article is checked well inside the free Worker CPU budget (rough, single machine)", () => {
  const c = cases.find((x) => x.name === "good"),
    t0 = performance.now();
  for (let i = 0; i < 5; i++) check(c.raw, c.text);
  const per = (performance.now() - t0) / 5;
  console.log(`# check() about ${per.toFixed(2)} ms per item`);
  assert.ok(per < 20);
});
