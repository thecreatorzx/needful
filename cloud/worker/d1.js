// D1 (SQLite) stores for the sync contract (core.js) and the library (library.js). Same interfaces as the in-memory
// stores, so the same contract tests run against both. Only ciphertext and public library content are stored.
import { LIB, titleKey } from "../library.js";

async function nextSeq(db, ns) {
  const r = await db.prepare("INSERT INTO seqno(ns, n) VALUES (?1, 1) ON CONFLICT(ns) DO UPDATE SET n = n + 1 RETURNING n").bind(ns).first();
  return r.n;
}

export class D1Store {
  constructor(db) { this.db = db; }
  async put(ns, r) {
    const old = await this.db.prepare("SELECT updated_at, iv, ct, deleted, seq FROM record WHERE ns=?1 AND id=?2").bind(ns, r.id).first();
    if (old && old.updated_at > r.updated_at) return { accepted: false, seq: old.seq }; // an older write never overwrites a newer one
    if (old && old.updated_at === r.updated_at && old.ct === r.ct && old.iv === r.iv && !!old.deleted === !!r.deleted) return { accepted: true, seq: old.seq };
    const seq = await nextSeq(this.db, ns);
    await this.db.prepare("INSERT INTO record(ns, id, kind, v, updated_at, iv, ct, deleted, seq) VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9) " +
      "ON CONFLICT(ns, id) DO UPDATE SET kind=?3, v=?4, updated_at=?5, iv=?6, ct=?7, deleted=?8, seq=?9")
      .bind(ns, r.id, r.kind, r.v, r.updated_at, r.iv, r.ct, r.deleted ? 1 : 0, seq).run();
    return { accepted: true, seq };
  }
  async since(ns, seq, limit) {
    const { results } = await this.db.prepare("SELECT id, kind, v, updated_at, iv, ct, deleted, seq FROM record WHERE ns=?1 AND seq>?2 ORDER BY seq LIMIT ?3").bind(ns, seq, limit).all();
    return results.map((r) => ({ ...r, deleted: r.deleted ? true : undefined })).map((r) => (r.deleted ? r : (({ deleted, ...x }) => x)(r)));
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
    const r = await this.db.prepare("INSERT OR IGNORE INTO meta(ns, salt, iterations, chk) VALUES (?1,?2,?3,?4)").bind(ns, m.salt, m.iterations, JSON.stringify(m.check)).run();
    return (r.meta && r.meta.changes) > 0;
  }
}

export class D1LibStore {
  constructor(db) { this.db = db; }
  async put(meta, status, body, reasons, now) {
    const old = await this.db.prepare("SELECT status FROM library_item WHERE ext_id=?1").bind(meta.ext_id).first();
    if (old && old.status === "approved") return false;  // approved items are never replaced
    const seq = status === "approved" ? await nextSeq(this.db, "__library__") : 0;
    await this.db.prepare("INSERT INTO library_item(ext_id, status, url, title, publisher, published, body, reasons, submitted_at, seq) " +
      "VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?10) ON CONFLICT(ext_id) DO UPDATE SET status=?2, url=?3, title=?4, publisher=?5, published=?6, " +
      "body=?7, reasons=?8, submitted_at=?9, seq=?10")
      .bind(meta.ext_id, status, meta.url, meta.title, meta.publisher, meta.published, JSON.stringify(body ?? {}), JSON.stringify(reasons), now, seq).run();
    return true;
  }
  async epoch() { // a random number made once and kept in the same table as the counter: a recreated database gets a new one
    const get = () => this.db.prepare("SELECT n FROM seqno WHERE ns='__epoch__'").first();
    const r = await get();
    if (r) return r.n;
    await this.db.prepare("INSERT OR IGNORE INTO seqno(ns, n) VALUES ('__epoch__', ?1)").bind(1 + Math.floor(Math.random() * 2147483000)).run();
    return (await get()).n;
  }
  async known(k, withRejected) {
    const r = await this.db.prepare("SELECT 1 x FROM library_item WHERE (ext_id=?1 OR url=?2 OR url=?3) AND (status='approved' OR ?4=1) LIMIT 1")
      .bind(k.ext_id, k.url, k.canon, withRejected ? 1 : 0).first();
    if (r) return true;
    if (!k.title || !k.publisher) return false;
    const { results } = await this.db.prepare("SELECT title, publisher FROM library_item WHERE status='approved' AND lower(publisher)=lower(?1)").bind(k.publisher).all();
    const tk = titleKey(k.title), pk = titleKey(k.publisher);
    return results.some((x) => titleKey(x.title) === tk && titleKey(x.publisher) === pk);
  }
  async approved(since, limit) {
    const { results } = await this.db.prepare("SELECT ext_id, url, title, publisher, published, body, seq FROM library_item WHERE status='approved' AND seq>?1 ORDER BY seq LIMIT ?2").bind(since, limit).all();
    return results.map(({ body, ...r }) => ({ ...r, ...JSON.parse(body) }));
  }
  async stats() {
    const r = await this.db.prepare("SELECT SUM(status='approved') a, SUM(status='rejected') r, MAX(submitted_at) t FROM library_item").first();
    return { approved: r.a || 0, rejected: r.r || 0, last_submit: r.t ?? null };
  }
  async purge(now) {
    await this.db.prepare("DELETE FROM library_item WHERE status='rejected' AND submitted_at < ?1").bind(now - LIB.rejectedDays * 86400000).run();
  }
}
