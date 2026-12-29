// Every phone page that has a title has a help entry, and every entry says something.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { HELP } from "./app/help.js";
const app = readFileSync(new URL("./app/app.js", import.meta.url), "utf8");
const pages = [...app.match(/const PAGES = new Set\(\[([^\]]*)\]\)/)[1].matchAll(/"([a-z]+)"/g)]
  .map((m) => m[1])
  .filter((p) => p !== "learn"); // Learn has the "i" on each card
test("every page has help text", () => {
  for (const p of pages) {
    assert.ok(HELP[p], `no help for ${p}`);
    assert.ok(HELP[p].title && HELP[p].text.length >= 1 && HELP[p].text.every((t) => t.length > 20), p);
  }
});
test("no help entry is for a page that does not exist", () => {
  for (const k of Object.keys(HELP)) assert.ok(pages.includes(k), k);
});
