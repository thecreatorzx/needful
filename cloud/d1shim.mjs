// A D1-shaped wrapper over Node's built-in SQLite, so the Worker's real SQL runs in tests.
import { DatabaseSync } from "node:sqlite";
import { readFileSync } from "node:fs";

const sql = (f) => readFileSync(new URL("./worker/" + f, import.meta.url), "utf8");
export function makeD1({ migrated = true, media = true } = {}) {
  const db = new DatabaseSync(":memory:");
  db.exec(sql("schema.sql"));
  if (!media) db.exec("DROP TABLE media_item"); // a database from before videos and photos
  if (migrated) for (const f of ["0001_hand_indexes.sql", "0002_title_key.sql"]) db.exec(sql("migrations/" + f));
  const norm = (r) => (r === undefined ? null : { ...r });
  return {
    raw: db,
    prepare: (sql) => {
      const fits = (a) => {
        if (a.some((v) => typeof v === "string" && Buffer.byteLength(v) > 2000000))
          throw new Error("string or blob too big");
      }; // D1's limit
      const ops = (a) => (
        fits(a),
        {
          run: async () => {
            const r = db.prepare(sql).run(...a);
            return { meta: { changes: Number(r.changes) } };
          },
          first: async () => norm(db.prepare(sql).get(...a)),
          all: async () => ({
            results: db
              .prepare(sql)
              .all(...a)
              .map((r) => ({ ...r })),
          }),
        }
      );
      return { bind: (...a) => ops(a), ...ops([]) }; // like D1: a statement can run with or without bind()
    },
  };
}
