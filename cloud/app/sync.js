// The phone's sync engine. Local first: the screen always reads local storage; this module moves data both ways whenever
// there is a connection (on open, when the connection returns, and on a timer). The key is derived from the passphrase and the
// salt the cloud holds, and kept as a non-extractable CryptoKey; the passphrase itself is never stored or sent.
import { deriveKey, newSalt, encrypt, decrypt, encryptRecord, decryptRecord, ITERATIONS } from "./lib/crypto.js";
import * as outbox from "./outbox.js";

export const CHECK = "needful-check";
const META_MIN = 100000;

export class SyncError extends Error {
  constructor(code) {
    super(code);
    this.code = code;
  }
}

export class Engine {
  constructor({ store, fetchFn = (...a) => fetch(...a), base = "", now = () => Date.now(), iterations = ITERATIONS }) {
    Object.assign(this, { store, fetchFn, base, now, iterations });
  }

  async call(method, path, body) {
    const token = await this.store.get("kv:token");
    if (!token) throw new SyncError("not_set_up");
    let r;
    const ctl = typeof AbortController === "function" ? new AbortController() : null,
      timer = ctl ? setTimeout(() => ctl.abort(), 25000) : null; // a hung connection must not block every later sync
    try {
      r = await this.fetchFn(this.base + path, {
        method,
        signal: ctl ? ctl.signal : undefined,
        headers: { authorization: `Bearer ${token}`, ...(body ? { "content-type": "application/json" } : {}) },
        body: body ? JSON.stringify(body) : undefined,
      });
    } catch {
      throw new SyncError("offline");
    } finally {
      if (timer) clearTimeout(timer);
    }
    if (r.status === 401) throw new SyncError("bad_token");
    if (r.status === 429) throw new SyncError("slow_down");
    return r;
  }

  async isSetUp() {
    return !!(await this.store.get("kv:key")) && !!(await this.store.get("kv:token"));
  }

  // First time on this phone: the owner token and the passphrase. The first device to set up creates the salt and the check value.
  async setup(token, passphrase) {
    passphrase = String(passphrase).trim(); // a stray space from a phone keyboard must not change the key
    await this.store.set("kv:token", token.trim());
    let r = await this.call("GET", "/v1/meta");
    let meta;
    if (r.status === 404) {
      const salt = newSalt(),
        key = await deriveKey(passphrase, salt, this.iterations);
      meta = { salt, iterations: this.iterations, check: await encrypt(key, CHECK) };
      const p = await this.call("PUT", "/v1/meta", meta);
      if (p.status === 409)
        meta = await (await this.call("GET", "/v1/meta")).json(); // another device was first: use its salt
      else if (!p.ok) throw new SyncError("setup_failed");
    } else if (r.ok) meta = await r.json();
    else throw new SyncError("setup_failed");
    if (meta.iterations < META_MIN) throw new SyncError("setup_failed");
    const key = await deriveKey(passphrase, meta.salt, meta.iterations);
    let ok = false;
    try {
      ok = (await decrypt(key, meta.check)) === CHECK;
    } catch {
      ok = false;
    }
    if (!ok) {
      await this.store.del("kv:token");
      throw new SyncError("wrong_passphrase");
    }
    await this.store.set("kv:key", key);
    return true;
  }

  async push() {
    const key = await this.store.get("kv:key"),
      todo = await outbox.pending(this.store);
    for (let n = 0; n < todo.length; n += 100) {
      const batch = todo.slice(n, n + 100);
      const records = await Promise.all(
        batch.map((c) =>
          encryptRecord(
            key,
            { id: c.id, kind: "command", v: 1, updated_at: this.now() },
            { type: c.type, args: c.args },
          ),
        ),
      );
      const r = await this.call("POST", "/v1/push", { records });
      if (!r.ok) throw new SyncError("push_failed");
      for (const c of batch) await outbox.markSent(this.store, c.id);
    }
    return todo.length;
  }

  async pull() {
    const key = await this.store.get("kv:key");
    let since = (await this.store.get("kv:cursor")) || 0,
      got = 0;
    for (;;) {
      const r = await this.call("GET", `/v1/pull?since=${since}&limit=200`);
      if (!r.ok) throw new SyncError("pull_failed");
      const d = await r.json();
      for (const rec of d.records) {
        if (rec.deleted || !["snapshot", "result"].includes(rec.kind)) continue;
        let payload;
        try {
          payload = await decryptRecord(key, rec);
        } catch {
          continue;
        } // not made with this key: ignored
        if (rec.kind === "snapshot") await this.store.set(`snap:${rec.id}`, { payload, updated_at: rec.updated_at });
        else await this.store.set(`res:${rec.id.replace(/^res-/, "")}`, { payload, updated_at: rec.updated_at });
        got++;
      }
      since = d.cursor;
      await this.store.set("kv:cursor", since);
      if (!d.more) return got;
    }
  }

  // One round: send what is queued, fetch what is new. Never throws for "offline"; returns the reason instead.
  async sync() {
    if (!(await this.isSetUp())) return { ok: false, reason: "not_set_up" };
    try {
      const sent = await this.push(),
        got = await this.pull();
      await this.store.set("kv:last_sync", this.now());
      await outbox.prune(this.store, this.now());
      return { ok: true, sent, got };
    } catch (e) {
      return { ok: false, reason: e instanceof SyncError ? e.code : "error" };
    }
  }

  async snap(id) {
    return this.store.get(`snap:${id}`);
  }
}
