// Word suggestions learned only from what you write on this phone. Plain counting, no AI, nothing is sent anywhere.
// Counts of single words, word pairs and word triples, each remembering when it was last used, the time of day and weekday/weekend it was written at.
// Older words fade (0.95 per day). Suggestion = the best words after the last two words, falling back to the last word, then to words that begin with what you typed.
export const CAPS = { uni: 3000, bi: 6000, tri: 6000 },
  DECAY = 0.95,
  MIN_WORDS = 40;
const DAY = 86400000,
  W = { tri: 1, bi: 0.4, uni: 0.05 }; // later orders count less (stupid backoff)

export const newModel = () => ({ v: 1, uni: {}, bi: {}, tri: {}, n: 0, done: {}, at: {} });
const dayOf = (ts) => Math.floor(ts / DAY),
  tod = (ts) => {
    const h = new Date(ts).getHours();
    return h < 5 ? 3 : h < 12 ? 0 : h < 18 ? 1 : 2;
  },
  weekend = (ts) => ([0, 6].includes(new Date(ts).getDay()) ? 1 : 0);
// A sentence ends at . ! ? or a new line; words with digits (times, numbers) are skipped on purpose.
export const sentences = (text) =>
  String(text)
    .split(/[.!?\n]+/)
    .map((s) => s.toLowerCase().match(/\p{L}[\p{L}'’-]*/gu) || [])
    .filter((w) => w.length);
function bump(map, key, ts) {
  // entry: [count, last day, 4 time-of-day counts, weekday, weekend]
  const e = (map[key] ||= [0, 0, 0, 0, 0, 0, 0, 0]);
  e[0]++;
  e[1] = dayOf(ts);
  e[2 + tod(ts)]++;
  e[6 + weekend(ts)]++;
}
export function learn(model, text, ts = Date.now(), tidy = true) {
  for (const s of sentences(text))
    for (let i = 0; i < s.length; i++) {
      bump(model.uni, s[i], ts);
      model.n++;
      if (i >= 1) bump(model.bi, s[i - 1] + " " + s[i], ts);
      if (i >= 2) bump(model.tri, s[i - 2] + " " + s[i - 1] + " " + s[i], ts);
    }
  if (tidy) prune(model, ts);
  idx.delete(model);
  return model;
}
// How much an entry counts right now: its count, faded by age, a little more if it was written at this time of day or on this kind of day.
export function weight(e, ts, tb = tod(ts), wk = weekend(ts), today = dayOf(ts)) {
  // tb, wk, today: worked out once by callers that weigh thousands of entries
  return e[0] * Math.pow(DECAY, Math.max(0, today - e[1])) * (1 + 0.5 * (e[2 + tb] / e[0]) + 0.25 * (e[6 + wk] / e[0]));
}
export function prune(model, ts = Date.now()) {
  // the store stays small: the weakest entries go first
  for (const k of ["uni", "bi", "tri"]) {
    const keys = Object.keys(model[k]);
    if (keys.length <= CAPS[k] * 1.25) continue;
    const tb = tod(ts),
      wk = weekend(ts),
      today = dayOf(ts),
      w = new Map(keys.map((x) => [x, weight(model[k][x], ts, tb, wk, today)]));
    keys
      .sort((a, b) => w.get(b) - w.get(a))
      .slice(CAPS[k])
      .forEach((x) => delete model[k][x]);
  }
}
const idx = new WeakMap(); // context -> [[word, entry]], rebuilt lazily after learning
function index(model) {
  let m = idx.get(model);
  if (m) return m;
  m = { bi: new Map(), tri: new Map() };
  for (const [k, e] of Object.entries(model.bi)) {
    const i = k.indexOf(" "),
      c = k.slice(0, i);
    (m.bi.get(c) || m.bi.set(c, []).get(c)).push([k.slice(i + 1), e]);
  }
  for (const [k, e] of Object.entries(model.tri)) {
    const i = k.lastIndexOf(" "),
      c = k.slice(0, i);
    (m.tri.get(c) || m.tri.set(c, []).get(c)).push([k.slice(i + 1), e]);
  }
  idx.set(model, m);
  return m;
}
const cap = (w) => w.charAt(0).toUpperCase() + w.slice(1);

// `before` is the text before the cursor. Returns up to `max` suggestions: [{label, insert}] where `insert` replaces the word being typed (add a space after it).
export function suggest(model, before, ts = Date.now(), { max = 4, chain = true } = {}) {
  if (!model || model.n < MIN_WORDS) return [];
  const m = /([\p{L}'’-]*)$/u.exec(before),
    prefix = m[1],
    head = before.slice(0, before.length - prefix.length);
  if (!prefix && head && !/(\s|[.!?])$/.test(head)) return []; // right after a digit, comma or bracket: nothing sensible to suggest
  const startOfSentence = !head.trim() || /[.!?\n]\s*$/.test(head);
  const ctx = startOfSentence ? [] : (sentences(head.split(/[.!?\n]/).pop()).pop() || []).slice(-2);
  const low = prefix.toLowerCase(),
    score = new Map(),
    add = (w, s) => {
      if (w !== low && w.startsWith(low) && s > (score.get(w) || 0)) score.set(w, s);
    };
  const ix = index(model),
    tb = tod(ts),
    wk = weekend(ts),
    today = dayOf(ts),
    wt = (e) => weight(e, ts, tb, wk, today);
  if (ctx.length === 2) for (const [w, e] of ix.tri.get(ctx.join(" ")) || []) add(w, W.tri * wt(e));
  if (ctx.length >= 1) for (const [w, e] of ix.bi.get(ctx[ctx.length - 1]) || []) add(w, W.bi * wt(e));
  for (const [w, e] of Object.entries(model.uni)) if (w.startsWith(low)) add(w, W.uni * wt(e));
  let top = [...score.entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .slice(0, max)
    .map(([w]) => ({ label: w, insert: w }));
  if (chain && !prefix && top.length >= 2) {
    // a pair that nearly always goes together is offered as one pill
    const first = top[0].label,
      follow = (ix.bi.get(first) || []).map(([w, e]) => [w, wt(e)]).sort((a, b) => b[1] - a[1]),
      sum = follow.reduce((t, x) => t + x[1], 0);
    if (follow.length && follow[0][1] / sum >= 0.6 && model.bi[first + " " + follow[0][0]][0] >= 2)
      top[top.length - 1] = { label: first + " " + follow[0][0], insert: first + " " + follow[0][0] };
  }
  const up = /^\p{Lu}/u.test(prefix) || (!prefix && startOfSentence && head.trim() !== "");
  return up ? top.map((s) => ({ label: cap(s.label), insert: cap(s.insert) })) : top;
}
export const bucketKey = (ts) => `${tod(ts)}${weekend(ts)}`;
// Whole-journal learning: entries is [[date, text]]. Rebuilt from scratch when an entry changed, so edited text is never counted twice.
export function rebuild(entries, ts = Date.now(), at = {}) {
  // `at`: when each day was first learned, so its time of day is kept
  const m = newModel();
  for (const [date, text] of entries) add(m, date, text, ts, at);
  prune(m, ts);
  return m;
}
function add(m, date, text, ts, at) {
  const t = at[date] || ts;
  learn(m, text, t, false);
  m.done[date] = hash(text);
  m.at[date] = t;
}
// The same, a few days at a time with a pause in between, so the phone stays responsive (the pause function is given by the caller).
export async function rebuildChunked(entries, ts, at, pause, chunk = 15) {
  const m = newModel();
  for (let i = 0; i < entries.length; i += chunk) {
    for (const [d, t] of entries.slice(i, i + chunk)) add(m, d, t, ts, at);
    await pause();
  }
  prune(m, ts);
  return m;
}
export function hash(text) {
  let h = 5381;
  for (let i = 0; i < text.length; i++) h = ((h << 5) + h + text.charCodeAt(i)) | 0;
  return String(h);
}
// Which saved days differ from what the model learned?
export const changed = (model, entries, drafts = new Set()) =>
  entries.some(([d, t]) => !drafts.has(d) && model.done[d] !== hash(t)) ||
  Object.keys(model.done).some((d) => !drafts.has(d) && !entries.find(([x]) => x === d));
