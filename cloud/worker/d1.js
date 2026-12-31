// D1 (SQLite) stores for the sync contract (core.js) and the library (library.js). Same interfaces as the in-memory
// stores, so the same contract tests run against both. Only ciphertext and public library content are stored.
import { LIB, titleKey } from "../library.js";

export const FILL = 100; // old library rows given a title_key per scheduled run
const MAX_PARAM = 1000000; // D1 refuses a bound string over 2,000,000 bytes
const noKeyColumn = (e) => /no (such )?column:? (named )?(\w+\.)?title_key/i.test(String(e && e.message));
// One statement for a whole request. Each EXISTS is an index lookup; the + keeps SQLite off ix_library_status, which would read every approved row.
const KNOWN_MANY = `SELECT e.key AS i FROM json_each(?1) AS e WHERE
  EXISTS (SELECT 1 FROM library_item l WHERE (l.ext_id = e.value->>'ext_id' OR l.url = e.value->>'url' OR l.url = e.value->>'canon') AND (+l.status = 'approved' OR ?2 = 1))
  OR EXISTS (SELECT 1 FROM library_item l WHERE l.title_key = e.value->>'tk' AND +l.status = 'approved' AND lower(l.publisher) = lower(e.value->>'publisher'))`;

async function nextSeq(db, ns) {
  const r = await db
    .prepare("INSERT INTO seqno(ns, n) VALUES (?1, 1) ON CONFLICT(ns) DO UPDATE SET n = n + 1 RETURNING n")
    .bind(ns)
    .first();
  return r.n;
}

export class D1Store {
  constructor(db) {
    this.db = db;
  }
  async put(ns, r) {
    const old = await this.db
      .prepare("SELECT updated_at, iv, ct, deleted, seq FROM record WHERE ns=?1 AND id=?2")
      .bind(ns, r.id)
      .first();
    if (old && old.updated_at > r.updated_at) return { accepted: false, seq: old.seq }; // an older write never overwrites a newer one
    if (old && old.updated_at === r.updated_at && old.ct === r.ct && old.iv === r.iv && !!old.deleted === !!r.deleted)
      return { accepted: true, seq: old.seq };
    const seq = await nextSeq(this.db, ns);
    await this.db
      .prepare(
        "INSERT INTO record(ns, id, kind, v, updated_at, iv, ct, deleted, seq) VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9) " +
          "ON CONFLICT(ns, id) DO UPDATE SET kind=?3, v=?4, updated_at=?5, iv=?6, ct=?7, deleted=?8, seq=?9",
      )
      .bind(ns, r.id, r.kind, r.v, r.updated_at, r.iv, r.ct, r.deleted ? 1 : 0, seq)
      .run();
    return { accepted: true, seq };
  }
  async since(ns, seq, limit) {
    const { results } = await this.db
      .prepare(
        "SELECT id, kind, v, updated_at, iv, ct, deleted, seq FROM record WHERE ns=?1 AND seq>?2 ORDER BY seq LIMIT ?3",
      )
      .bind(ns, seq, limit)
      .all();
    return results
      .map((r) => ({ ...r, deleted: r.deleted ? true : undefined }))
      .map((r) => (r.deleted ? r : (({ deleted, ...x }) => x)(r)));
  }
  async head(ns) {
    const r = await this.db.prepare("SELECT n FROM seqno WHERE ns=?1").bind(ns).first();
    return r ? r.n : 0;
  }
  async getMeta(ns) {
    const r = await this.db.prepare("SELECT salt, iterations, chk FROM meta WHERE ns=?1").bind(ns).first();
    return r ? { salt: r.salt, iterations: r.iterations, check: JSON.parse(r.chk) } : null;
  }
  async putMeta(ns, m) {
    const r = await this.db
      .prepare("INSERT OR IGNORE INTO meta(ns, salt, iterations, chk) VALUES (?1,?2,?3,?4)")
      .bind(ns, m.salt, m.iterations, JSON.stringify(m.check))
      .run();
    return (r.meta && r.meta.changes) > 0;
  }
}

export class D1LibStore {
  constructor(db) {
    this.db = db;
  }
  async put(meta, status, body, reasons, now) {
    const old = await this.db.prepare("SELECT status FROM library_item WHERE ext_id=?1").bind(meta.ext_id).first();
    if (old && old.status === "approved") return false; // approved items are never replaced
    const seq = status === "approved" ? await nextSeq(this.db, "__library__") : 0;
    const row = [
      meta.ext_id,
      status,
      meta.url,
      meta.title,
      meta.publisher,
      meta.published,
      JSON.stringify(body ?? {}),
      JSON.stringify(reasons),
      now,
      seq,
    ];
    try {
      await this.db
        .prepare(
          "INSERT INTO library_item(ext_id, status, url, title, publisher, published, body, reasons, submitted_at, seq, title_key) " +
            "VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?10,?11) ON CONFLICT(ext_id) DO UPDATE SET status=?2, url=?3, title=?4, publisher=?5, published=?6, " +
            "body=?7, reasons=?8, submitted_at=?9, seq=?10, title_key=?11",
        )
        .bind(...row, titleKey(meta.title))
        .run();
    } catch (e) {
      if (!noKeyColumn(e)) throw e; // deployed before migrations/0002 was run: keep working without the key
      await this.db
        .prepare(
          "INSERT INTO library_item(ext_id, status, url, title, publisher, published, body, reasons, submitted_at, seq) " +
            "VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?10) ON CONFLICT(ext_id) DO UPDATE SET status=?2, url=?3, title=?4, publisher=?5, published=?6, " +
            "body=?7, reasons=?8, submitted_at=?9, seq=?10",
        )
        .bind(...row)
        .run();
    }
    return true;
  }
  async epoch() {
    // a random number made once and kept in the same table as the counter: a recreated database gets a new one
    const get = () => this.db.prepare("SELECT n FROM seqno WHERE ns='__epoch__'").first();
    const r = await get();
    if (r) return r.n;
    await this.db
      .prepare("INSERT OR IGNORE INTO seqno(ns, n) VALUES ('__epoch__', ?1)")
      .bind(1 + Math.floor(Math.random() * 2147483000))
      .run();
    return (await get()).n;
  }
  async keysReady() {
    // true only when every row has a title_key; one indexed read
    try {
      return !(await this.db.prepare("SELECT 1 x FROM library_item WHERE title_key IS NULL LIMIT 1").first());
    } catch (e) {
      if (!noKeyColumn(e)) throw e;
      return false;
    }
  }
  async fillKeys(limit = FILL) {
    // titleKey needs JavaScript, so SQL alone cannot fill old rows
    let rows;
    try {
      ({ results: rows } = await this.db
        .prepare("SELECT ext_id, title FROM library_item WHERE title_key IS NULL LIMIT ?1")
        .bind(limit)
        .all());
    } catch (e) {
      if (!noKeyColumn(e)) throw e;
      return 0;
    }
    if (!rows.length) return 0;
    const keys = JSON.stringify(Object.fromEntries(rows.map((r) => [r.ext_id, titleKey(r.title)])));
    await this.db
      .prepare("UPDATE library_item SET title_key = j.value FROM json_each(?1) AS j WHERE library_item.ext_id = j.key")
      .bind(keys)
      .run();
    return rows.length;
  }
  async knownMany(ks, withRejected) {
    // -> [bool], one per k
    if (!(await this.keysReady())) {
      // old check until the old rows are filled
      const out = [];
      for (const k of ks) out.push(await this.known(k, withRejected));
      return out;
    }
    const entries = ks.map((k) => ({
      ext_id: k.ext_id,
      url: k.url,
      canon: k.canon,
      publisher: k.publisher,
      tk: k.title && k.publisher ? titleKey(k.title) : null,
    }));
    return this.lookup(entries, withRejected);
  }
  async lookup(entries, withRejected) {
    // one query; split only when very long links would not fit in one parameter
    // a broken emoji (lone surrogate) must become U+FFFD, as it does when a value is bound directly
    const json = JSON.stringify(entries, (_, v) => (typeof v === "string" ? v.toWellFormed() : v));
    if (entries.length > 1 && new TextEncoder().encode(json).length > MAX_PARAM) {
      const half = Math.ceil(entries.length / 2);
      return [
        ...(await this.lookup(entries.slice(0, half), withRejected)),
        ...(await this.lookup(entries.slice(half), withRejected)),
      ];
    }
    const { results } = await this.db
      .prepare(KNOWN_MANY)
      .bind(json, withRejected ? 1 : 0)
      .all();
    const found = new Set(results.map((r) => r.i));
    return entries.map((_, i) => found.has(i));
  }
  async known(k, withRejected) {
    const r = await this.db
      .prepare(
        "SELECT 1 x FROM library_item WHERE (ext_id=?1 OR url=?2 OR url=?3) AND (status='approved' OR ?4=1) LIMIT 1",
      )
      .bind(k.ext_id, k.url, k.canon, withRejected ? 1 : 0)
      .first();
    if (r) return true;
    if (!k.title || !k.publisher) return false;
    const { results } = await this.db
      .prepare("SELECT title, publisher FROM library_item WHERE status='approved' AND lower(publisher)=lower(?1)")
      .bind(k.publisher)
      .all();
    const tk = titleKey(k.title),
      pk = titleKey(k.publisher);
    return results.some((x) => titleKey(x.title) === tk && titleKey(x.publisher) === pk);
  }
  async approved(since, limit) {
    const { results } = await this.db
      .prepare(
        "SELECT ext_id, url, title, publisher, published, body, seq FROM library_item WHERE status='approved' AND seq>?1 ORDER BY seq LIMIT ?2",
      )
      .bind(since, limit)
      .all();
    return results.map(({ body, ...r }) => ({ ...r, ...JSON.parse(body) }));
  }
  async stats() {
    const r = await this.db
      .prepare("SELECT SUM(status='approved') a, SUM(status='rejected') r, MAX(submitted_at) t FROM library_item")
      .first();
    return { approved: r.a || 0, rejected: r.r || 0, last_submit: r.t ?? null };
  }
  async purge(now) {
    await this.db
      .prepare("DELETE FROM library_item WHERE status='rejected' AND submitted_at < ?1")
      .bind(now - LIB.rejectedDays * 86400000)
      .run();
  }
}

// The media table and its indexes, exactly as in schema.sql (a test compares them). The Worker makes them itself on the first /v1/media request, so a deploy needs no laptop step.
export const MEDIA_SQL = [
  `CREATE TABLE IF NOT EXISTS media_item (
  ext_id TEXT PRIMARY KEY, status TEXT NOT NULL, rank INTEGER NOT NULL, kind TEXT NOT NULL, url TEXT NOT NULL, file TEXT NOT NULL,
  title TEXT NOT NULL, credit TEXT NOT NULL, title_key TEXT NOT NULL, body TEXT NOT NULL, submitted_at INTEGER NOT NULL, seq INTEGER NOT NULL DEFAULT 0)`,
  "CREATE INDEX IF NOT EXISTS ix_media_status ON media_item(status, seq)",
  "CREATE INDEX IF NOT EXISTS ix_media_file ON media_item(file)",
  "CREATE INDEX IF NOT EXISTS ix_media_title ON media_item(title_key)",
];
const mediaReady = new WeakSet(); // the databases done in this isolate. A flag, not a shared promise: one request may not wait on another's database call
export async function ensureMedia(db) {
  if (mediaReady.has(db)) return;
  try {
    for (const q of MEDIA_SQL) await db.prepare(q).run();
    mediaReady.add(db);
  } catch (e) {
    console.error("media table", String(e && e.message));
  } // tried again on the next media request
}

export class D1MediaStore {
  // video and photo posts (media.js): a table of its own, nothing of the library is touched
  constructor(db) {
    this.db = db;
  }
  async put(r) {
    const { results } = await this.db
      .prepare("SELECT ext_id, rank FROM media_item WHERE status='approved' AND (ext_id=?1 OR file=?2 OR title_key=?3)")
      .bind(r.ext_id, r.file, r.title_key)
      .all();
    if (results.some((o) => o.ext_id !== r.ext_id || o.rank >= r.rank)) return false; // there already; only a better review of the same item replaces it
    const seq = r.status === "approved" ? await nextSeq(this.db, "__media__") : 0;
    await this.db
      .prepare(
        "INSERT INTO media_item(ext_id, status, rank, kind, url, file, title, credit, title_key, body, submitted_at, seq) VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?10,?11,?12) " +
          "ON CONFLICT(ext_id) DO UPDATE SET status=?2, rank=?3, kind=?4, url=?5, file=?6, title=?7, credit=?8, title_key=?9, body=?10, submitted_at=?11, seq=?12",
      )
      .bind(
        r.ext_id,
        r.status,
        r.rank,
        r.kind,
        r.url,
        r.file,
        r.title,
        r.credit,
        r.title_key,
        JSON.stringify(r.body),
        r.at,
        seq,
      )
      .run();
    return true;
  }
  async knownMany(ids) {
    const { results } = await this.db
      .prepare(
        "SELECT e.key AS i FROM json_each(?1) AS e WHERE EXISTS (SELECT 1 FROM media_item m WHERE m.ext_id = e.value)",
      )
      .bind(JSON.stringify(ids))
      .all();
    const found = new Set(results.map((r) => r.i));
    return ids.map((_, i) => found.has(i));
  }
  async items(since, limit) {
    const { results } = await this.db
      .prepare(
        "SELECT ext_id, kind, url, title, credit, body, seq FROM media_item WHERE status='approved' AND seq>?1 ORDER BY seq LIMIT ?2",
      )
      .bind(since, limit)
      .all();
    return results.map(({ body, ...r }) => ({ ...r, ...JSON.parse(body) }));
  }
  async stats() {
    const r = await this.db
      .prepare("SELECT SUM(status='approved') a, SUM(status='rejected') r, MAX(submitted_at) t FROM media_item")
      .first();
    return { approved: r.a || 0, rejected: r.r || 0, last_submit: r.t ?? null };
  }
  async purge(before) {
    await this.db.prepare("DELETE FROM media_item WHERE status='rejected' AND submitted_at < ?1").bind(before).run();
  }
  async epoch() {
    return new D1LibStore(this.db).epoch();
  } // one number per database
}
