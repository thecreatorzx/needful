// Run:  node --test cloud/test_do.mjs   The same fixtures as tests/test_do.py: the JS and Python rules must agree.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { planDay } from "./app/do.js";

const dir = new URL("../tests/fixtures/do/", import.meta.url);
const files = readdirSync(dir)
  .filter((f) => f.endsWith(".json"))
  .sort();
test("there are fixtures", () => assert.ok(files.length >= 14));
for (const f of files)
  test(`shared fixture: ${f.replace(".json", "")}`, () => {
    const x = JSON.parse(readFileSync(new URL(f, dir), "utf8"));
    assert.deepEqual(planDay(x.input, x.cfg), x.expected);
  });

test("answered actions step aside for the next best one (same rule as Python)", () => {
  const x = JSON.parse(readFileSync(new URL("three_gaps_capped_at_3.json", dir), "utf8"));
  const base = planDay(x.input, x.cfg),
    first = base.actions[0].key;
  const plan = planDay({ ...x.input, hidden: [first] }, x.cfg);
  assert.ok(!plan.actions.some((a) => a.key === first));
  assert.equal(plan.actions.length, Math.min(base.actions.length, 3));
});

test("pure: the input is not changed", () => {
  const x = JSON.parse(readFileSync(new URL(files[0], dir), "utf8")),
    before = JSON.stringify(x.input);
  planDay(x.input, x.cfg);
  assert.equal(JSON.stringify(x.input), before);
});
