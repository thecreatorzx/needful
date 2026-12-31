// JavaScript copy of src/needful/content/digest.py::check. The two MUST agree: tests/fixtures/digest/cases.json is run
// against both. The cloud runs this the moment an item arrives, so approval never waits for the laptop. The article text
// is used here and dropped: only the parts that pass are stored.
export const LIMITS = {
  parts_min: 3,
  parts_max: 7,
  part_words: [25, 110],
  title_words: 12,
  share_max: 0.4,
  copy_run: 12,
  unknown_entities: 1,
  action_words: 25,
  explain_words: 40,
  questions_max: 6,
  short_chars: 1200,
};

export const words = (t) => (t || "").toLowerCase().match(/[a-z0-9]+/g) || [];
const nw = (t) => words(t).length;
const numbersOf = (t) =>
  new Set(((t || "").match(/\d[\d,]*\.?\d*%?/g) || []).map((n) => n.replace(/,/g, "").replace(/\.+$/, "")));
const strict = (n) => n.replace(/%+$/, "").length >= 2 || n.includes(".") || n.endsWith("%");
const isUpper = (c) => c >= "A" && c <= "Z";

function entitiesOf(t) {
  const out = new Set();
  for (const s of (t || "").split(/(?<=[.!?])\s+/)) {
    const toks = s.match(/[A-Za-z][A-Za-z0-9'-]*/g) || [];
    for (const w of toks.slice(1)) if (isUpper(w[0]) && w.length >= 3) out.add(w.toLowerCase());
  }
  return out;
}

class Source {
  constructor(text) {
    this.words = words(text);
    this.wordset = new Set(this.words);
    this.numbers = numbersOf(text);
    const n = LIMITS.copy_run;
    this.runs = new Set();
    for (let i = 0; i + n <= this.words.length; i++) this.runs.add(this.words.slice(i, i + n).join(" "));
    this.flat = this.words.join(" ");
  }
}

const s = (v) => (v == null ? "" : String(v));

function partProblem(part, src) {
  const title = s(part.title).trim(),
    body = s(part.body).trim();
  const [lo, hi] = LIMITS.part_words;
  if (!title || nw(title) > LIMITS.title_words) return "title";
  const n = nw(body);
  if (n < lo || n > hi) return "length";
  for (const x of numbersOf(`${title} ${body}`)) if (strict(x) && !src.numbers.has(x)) return "number_not_in_source";
  let unknown = 0;
  for (const e of entitiesOf(`${title}. ${body}`)) if (!src.wordset.has(e)) unknown++;
  if (unknown > LIMITS.unknown_entities) return "name_not_in_source";
  const w = words(body),
    run = LIMITS.copy_run;
  for (let i = 0; i + run <= w.length; i++) if (src.runs.has(w.slice(i, i + run).join(" "))) return "copied_text";
  return "";
}

function questionProblem(q, src) {
  const opts = q.options;
  if (
    !Array.isArray(opts) ||
    opts.length < 3 ||
    opts.length > 4 ||
    !opts.every((o) => typeof o === "string" && o.trim())
  )
    return "options";
  if (new Set(opts.map((o) => o.trim().toLowerCase())).size !== opts.length) return "duplicate_options";
  const c = q.correct;
  if (!Number.isInteger(c) || c < 0 || c >= opts.length) return "correct_index";
  if (!s(q.q).trim() || nw(q.explanation) > LIMITS.explain_words) return "text";
  const kp = words(q.key_phrase).join(" ");
  if (kp.split(" ").filter(Boolean).length < 2 || !src.flat.includes(kp)) return "key_phrase_not_in_source";
  return "";
}

export function check(raw, text) {
  const src = new Source(text),
    dropped = {};
  const drop = (why) => {
    dropped[why] = (dropped[why] || 0) + 1;
  };
  const r = raw && typeof raw === "object" ? raw : {};
  let parts = [];
  for (const p of Array.isArray(r.parts) ? r.parts : []) {
    if (!p || typeof p !== "object") continue;
    const why = partProblem(p, src);
    why ? drop(why) : parts.push({ title: s(p.title).trim(), body: s(p.body).trim() });
  }
  const short = text.length < LIMITS.short_chars;
  if (short) parts = parts.slice(0, 1);
  else if (parts.length > LIMITS.parts_max) parts = parts.slice(0, LIMITS.parts_max);
  const totalWords = parts.reduce((a, p) => a + nw(p.body), 0);
  const totalOk = short || totalWords <= LIMITS.share_max * Math.max(1, src.words.length);
  const partsOk = parts.length > 0 && (short || parts.length >= LIMITS.parts_min) && totalOk;
  if (!totalOk) drop("too_long_overall");
  let fact = null;
  const f = r.fact;
  if (f && typeof f === "object" && s(f.claim).trim() && s(f.line).trim()) {
    const nums = numbersOf(f.claim);
    if (nums.size && [...nums].every((n) => !strict(n) || src.numbers.has(n)))
      fact = { claim: f.claim.trim(), line: f.line.trim() };
    else drop("fact_not_in_source");
  }
  let action = typeof r.action === "string" ? r.action.trim() : null;
  action = action && nw(action) > 0 && nw(action) <= LIMITS.action_words ? action : null;
  const qs = [];
  for (const q of Array.isArray(r.questions) ? r.questions : []) {
    const why = q && typeof q === "object" ? questionProblem(q, src) : "options";
    why
      ? drop(why)
      : qs.push({
          q: q.q,
          options: q.options,
          correct: q.correct,
          explanation: q.explanation,
          key_phrase: q.key_phrase,
        });
  }
  return {
    parts: partsOk ? parts : [],
    fact,
    action,
    questions: qs.slice(0, LIMITS.questions_max),
    dropped,
    ok: partsOk,
  };
}
