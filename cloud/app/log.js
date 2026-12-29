// A small event log kept ON THE PHONE: what happened and when (sync rounds, connection changes, queued actions), so a problem can be
// described exactly. Event names, counts and reason codes only: never journal text, tokens, keys or the passphrase.
const KEY = "kv:log",
  MAX = 1000;

// Writes go through ONE queue: two notes made at the same moment (app opened + page, sync + page) each read the list, add a line and save,
// and the second save used to erase the first one's line.
let queue = Promise.resolve();
export function note(store, ev, detail = "", now = Date.now()) {
  queue = queue.then(async () => {
    try {
      const list = (await store.get(KEY)) || [];
      list.push({ t: now, ev: String(ev).slice(0, 30), d: String(detail).slice(0, 80) });
      await store.set(KEY, list.slice(-MAX));
    } catch {
      /* a log must never break the app */
    }
  });
  return queue;
}

export async function read(store) {
  return (await store.get(KEY)) || [];
}
export async function clear(store) {
  await store.del(KEY);
}

const pad = (n) => String(n).padStart(2, "0");
export function line(e) {
  const d = new Date(e.t);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())} ${e.ev}${e.d ? " " + e.d : ""}`;
}
export const text = (entries) => entries.map(line).join("\n");

// ---- sending the log to the laptop (so everything is in ONE file there). A cursor (kv:log_sent_t) marks what the laptop already has; it
// moves only when the command carrying those entries is out. The plain "sync ok" lines never trigger a send by themselves, so sending
// cannot feed itself.
export const SHIP_GAP = 30 * 60 * 1000,
  SHIP_CAP = 100;

export async function plan(store, now = Date.now()) {
  const since = (await store.get("kv:log_sent_t")) || 0,
    fresh = (await read(store)).filter((e) => e.t > since);
  if (!fresh.length) return null;
  const eventful = fresh.some((e) => e.ev !== "sync ok" && e.ev !== "page"); // opening pages never triggers a send by itself
  if (!eventful && now - ((await store.get("kv:log_sent_at")) || 0) < SHIP_GAP) return null;
  const entries = fresh.slice(-SHIP_CAP);
  return { entries, upto: entries[entries.length - 1].t };
}

// Moves the cursor past entries whose command has been sent (or answered).
export async function settle(store, commands, now = Date.now()) {
  let upto = 0;
  for (const c of commands)
    if (c.type === "phone.log" && ["sent", "done"].includes(c.state) && c.args && c.args.upto > upto)
      upto = c.args.upto;
  if (upto > ((await store.get("kv:log_sent_t")) || 0)) {
    await store.set("kv:log_sent_t", upto);
    await store.set("kv:log_sent_at", now);
  }
}

// What a script error may tell: the kind and the place, never the message (it can quote what was typed).
export const where = (name, file, line) =>
  `${String(name || "Error")
    .replace(/[^A-Za-z0-9_.]/g, "")
    .slice(0, 30)} ${String(file || "")
    .split("/")
    .pop()
    .replace(/[^A-Za-z0-9_.-]/g, "")
    .slice(0, 30)}:${Number(line) || 0}`;
