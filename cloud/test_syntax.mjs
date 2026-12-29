// Every phone-app file must parse as an ES module. (`node --check file.js` is NOT enough: it passed a file with a stray brace that blanked the
// whole app on 2026-12-16; checking the source as a module through stdin catches it.)
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { spawnSync } from "node:child_process";

const dirs = ["./app", "./app/lib"].map((d) => new URL(d + "/", import.meta.url));
for (const dir of dirs) {
  for (const f of readdirSync(dir).filter((n) => n.endsWith(".js"))) {
    test(`phone file ${dir.pathname.split("/cloud/")[1]}${f} parses as a module`, () => {
      const r = spawnSync(process.execPath, ["--input-type=module", "--check"], {
        input: readFileSync(new URL(f, dir), "utf8"),
        encoding: "utf8",
      });
      assert.equal(r.status, 0, r.stderr.split("\n").slice(0, 4).join("\n"));
    });
  }
}
