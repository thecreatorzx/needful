// Local storage for the phone app. Everything sits under string keys: "kv:*" settings, "snap:<id>" snapshots, "out:<id>"
// queued commands, "res:<cmd id>" results, "journal:<date>" saved text, "ans:<date>" Do answers. MemoryStore is for tests;
// IdbStore is the browser's IndexedDB (it can hold the non-extractable CryptoKey, so the passphrase is not asked every launch).
export class MemoryStore {
  constructor() {
    this.m = new Map();
  }
  async get(k) {
    return this.m.has(k) ? structuredClone(this.m.get(k)) : undefined;
  }
  async set(k, v) {
    this.m.set(k, structuredClone(v));
  }
  async del(k) {
    this.m.delete(k);
  }
  async keys(prefix) {
    return [...this.m.keys()].filter((k) => k.startsWith(prefix)).sort();
  }
}

export class IdbStore {
  constructor(name = "needful") {
    this.name = name;
    this.p = null;
  }
  db() {
    return (this.p ||= new Promise((res, rej) => {
      const r = indexedDB.open(this.name, 1);
      r.onupgradeneeded = () => r.result.createObjectStore("kv");
      r.onsuccess = () => res(r.result);
      r.onerror = () => rej(r.error);
    }));
  }
  async tx(mode, fn) {
    const db = await this.db();
    return new Promise((res, rej) => {
      const t = db.transaction("kv", mode),
        out = fn(t.objectStore("kv"));
      t.oncomplete = () => res(out.result);
      t.onerror = () => rej(t.error);
    });
  }
  get(k) {
    return this.tx("readonly", (s) => s.get(k));
  }
  set(k, v) {
    return this.tx("readwrite", (s) => s.put(v, k));
  }
  del(k) {
    return this.tx("readwrite", (s) => s.delete(k));
  }
  async keys(prefix) {
    const all = await this.tx("readonly", (s) => s.getAllKeys());
    return all.filter((k) => k.startsWith(prefix)).sort();
  }
}
