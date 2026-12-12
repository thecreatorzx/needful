// A D1-shaped wrapper over Node's built-in SQLite, so the Worker's real SQL runs in tests.
import { DatabaseSync } from "node:sqlite";
import { readFileSync } from "node:fs";

export function makeD1() {
  const db = new DatabaseSync(":memory:");
  db.exec(readFileSync(new URL("./worker/schema.sql", import.meta.url), "utf8"));
  const norm = (r) => (r === undefined ? null : { ...r });
  return {
    raw: db,
    prepare: (sql) => {
      const ops = (a) => ({
        run: async () => { const r = db.prepare(sql).run(...a); return { meta: { changes: Number(r.changes) } }; },
        first: async () => norm(db.prepare(sql).get(...a)),
        all: async () => ({ results: db.prepare(sql).all(...a).map((r) => ({ ...r })) }),
      });
      return { bind: (...a) => ops(a), ...ops([]) };  // like D1: a statement can run with or without bind()
    },
  };
}
