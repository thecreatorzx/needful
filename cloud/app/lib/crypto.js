// Passphrase -> AES-256-GCM key (PBKDF2-SHA256). Plain ES module: runs in the browser and under node (WebCrypto).
// The key never leaves the device; the Worker only ever sees the {iv, ct} strings from encrypt().
export const ITERATIONS = 600000; // OWASP's PBKDF2-SHA256 figure; raise later, store it next to the salt
const enc = new TextEncoder(),
  dec = new TextDecoder();
const subtle = globalThis.crypto.subtle;

export const b64 = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf)));
export const unb64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
export const newSalt = () => b64(globalThis.crypto.getRandomValues(new Uint8Array(16)));

// extractable=false: the browser keeps the key bytes unreadable to page code (and it can sit in IndexedDB).
export async function deriveKey(passphrase, saltB64, iterations = ITERATIONS, extractable = false) {
  const base = await subtle.importKey("raw", enc.encode(passphrase), "PBKDF2", false, ["deriveKey"]);
  return subtle.deriveKey(
    { name: "PBKDF2", salt: unb64(saltB64), iterations, hash: "SHA-256" },
    base,
    { name: "AES-GCM", length: 256 },
    extractable,
    ["encrypt", "decrypt"],
  );
}

export async function encrypt(key, plaintext) {
  const iv = globalThis.crypto.getRandomValues(new Uint8Array(12)); // fresh IV per record, never reused
  const ct = await subtle.encrypt({ name: "AES-GCM", iv }, key, enc.encode(plaintext));
  return { iv: b64(iv), ct: b64(ct) };
}

export async function decrypt(key, { iv, ct }) {
  // throws if the key is wrong or the data was changed
  return dec.decode(await subtle.decrypt({ name: "AES-GCM", iv: unb64(iv) }, key, unb64(ct)));
}

// ---- records (Trip B) ----
// A record is {id, kind, v, updated_at, iv, ct}. The text is bound to its own id, kind and version through GCM's
// additional data, so a server (or anyone) cannot swap one record's ciphertext into another record or an older version.
const aad = (r) => enc.encode(`${r.id}|${r.kind}|${r.v}`);

export async function encryptRecord(key, meta, payload) {
  // meta: {id, kind, v, updated_at}
  const iv = globalThis.crypto.getRandomValues(new Uint8Array(12));
  const ct = await subtle.encrypt(
    { name: "AES-GCM", iv, additionalData: aad(meta) },
    key,
    enc.encode(JSON.stringify(payload)),
  );
  return { id: meta.id, kind: meta.kind, v: meta.v, updated_at: meta.updated_at, iv: b64(iv), ct: b64(ct) };
}

export async function decryptRecord(key, rec) {
  // throws on a wrong key, changed data, or a record moved to another id/kind/version
  const pt = await subtle.decrypt({ name: "AES-GCM", iv: unb64(rec.iv), additionalData: aad(rec) }, key, unb64(rec.ct));
  return JSON.parse(dec.decode(pt));
}
