// What each screen shows, as plain data (no DOM), so it can be tested. Do runs HERE from the laptop's last snapshot.
import { planDay } from "./do.js";

export const MESSAGES = {
  finish_setup: "Add a weekly target for one area and one routine time on the laptop, then Do can suggest actions.",
  low_mood: "Take it easy today. Nothing is needed. If the last days have been heavy, talk to someone you trust.",
  not_enough_data: "Not enough journaled days yet. Do needs at least 4 of the last 7 days.",
  on_track: "You are on track. Nothing needed today.",
  no_free_moment: "No free moment in your routine today (quiet hours cover your anchors).",
};

export function journalDay(now = new Date(), startHour = 4) { // a day runs 04:00 to 04:00 local time
  const d = new Date(now.getTime() - startHour * 3600000);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

// answers: [{key, answer, date}] given on the phone since the snapshot; the laptop applies the same rule when it catches up.
export function localHidden(answers, today) {
  const t = Date.parse(today), out = [];
  for (const a of answers || []) {
    const age = (t - Date.parse(a.date)) / 86400000;
    if ((["done", "not_now"].includes(a.answer) && a.date === today) || (a.answer === "not_relevant" && age >= 0 && age <= 7)) out.push(a.key);
  }
  return out;
}

export function doView({ snap, answers, now }) {
  if (!snap) return { state: "waiting", message: "Waiting for the laptop's first update. Open Needful on the laptop with the cloud switched on." };
  const today = journalDay(now), inp = snap.payload.inputs;
  const plan = planDay({ ...inp, today, hidden: [...(inp.hidden || []), ...localHidden(answers, today)] }, snap.payload.cfg);
  const labels = Object.fromEntries(Object.entries(inp.areas || {}).map(([k, a]) => [k, a.label]));
  return { state: plan.state, message: MESSAGES[plan.message] || "", plan, labels, updated_at: snap.updated_at,
           actions: plan.actions.map((a) => ({ ...a, title: a.kind === "commitment" ? a.text : labels[a.area] || a.area,
             why: a.kind === "commitment" ? (a.why.overdue ? `overdue, was due ${a.why.due}` : `due ${a.why.due}`)
               : `${a.why.gap_hours} h behind your target${a.why.days_since != null ? `, last logged ${a.why.days_since} days ago` : ""}` })) };
}

export function ago(ms, now = Date.now()) {
  const m = Math.round((now - ms) / 60000);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 2880 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} days ago`;
}

export function journalView({ day, local, snap, commands, limits }) {
  const text = local ? local.text : snap ? snap.payload.text : "";
  const last = (commands || []).filter((c) => c.type === "journal.submit" && c.args.date === day)[0];
  const status = !last ? (snap && snap.payload.extracted_at ? "Analysed" : "") : last.state === "done" ? "Analysed" : last.state === "failed" ? "Failed, can retry" : last.state === "rejected" ? `Not accepted (${last.code})` : last.state === "sent" ? "Waiting for the laptop to analyse it" : "Saved on this phone, waiting to send";
  const busy = !!last && ["queued", "sent"].includes(last.state) && last.args.text === text;   // this exact text is already on its way
  return { day, text, status, busy, retry: !!last && last.state === "failed", episodes: snap ? snap.payload.episodes : [], limits: limits || { max_chars: 6000, max_words: 1000 } };
}

export function tooLong(text, limits) {
  const t = text.replace(/\r\n/g, "\n").trim(), words = t ? t.split(/\s+/).length : 0;
  return t.length > limits.max_chars || words > limits.max_words ? `Too long: ${words} words (limit ${limits.max_words}), ${t.length} characters (limit ${limits.max_chars}).` : "";
}

export function statusView({ status, commands, lastSync, now }) {
  const open = (commands || []).filter((c) => c.type !== "phone.log" && ["queued", "sent"].includes(c.state)).length;   // the log upload is housekeeping
  return { laptop: status ? `Laptop last seen ${ago(Date.parse(status.payload.laptop_seen), now)}` : "The laptop has not sent an update yet",
    synced: lastSync ? `This phone last synced ${ago(lastSync, now)}` : "Not synced yet", waiting: open, jobs: status ? status.payload.jobs : [],
    library: status ? status.payload.library_items : 0 };
}

// ---- Learn: the laptop's snapshot of today's cards, with this phone's own answers laid over it (so the gate that opens the next card
// works with the laptop off). `local` is {pick_id: {state, helped}} saved on this phone.
export function learnView({ snap, local, today }) {
  if (!snap) return { state: "waiting", message: "Waiting for the laptop's first update. Open Needful on the laptop with the cloud switched on." };
  const p = snap.payload, loc = local || {};
  const posts = p.posts.map((post) => {
    const l = loc[post.pick_id];
    if (!l) return post;
    const state = l.state || post.state;
    return { ...post, state, helped: l.helped || post.helped,
      slides: post.slides.map((s) => (s.type === "quiz" && state !== "open" ? { ...s, question: null, answered: true } : s)) };
  });
  return { state: posts.length ? "ok" : "empty", posts, total: posts.length, done: posts.filter((x) => ["done", "skipped"].includes(x.state)).length,
    stale: p.date !== today ? p.date : null, date: p.date, updated_at: snap.updated_at };
}

// ---- Week (read-only here): the same numbers as the laptop page, from its snapshot.
const hours = (m) => (m / 60).toFixed(1);
export function weekView(snap) {
  if (!snap) return { state: "waiting", message: "Waiting for the laptop's first update." };
  const w = snap.payload, n = w.n, led = w.led, names = { invest: "Invest", maintain: "Maintain", rest: "Rest", drain: "Drain (what you flagged)" };
  const rows = Object.values(n.rows).map((r) => ({ label: r.label, done: hours(r.actual), target: r.target_scaled == null ? "no target set" : hours(r.target_scaled),
    gap: r.gap == null ? "-" : hours(r.gap), share: r.gap == null ? "-" : `${Math.round(r.weight * 100)}%` }));
  const hide = (k) => k === "drain" && led.hide_drain;
  const classes = Object.entries(names).map(([k, name]) => ({ name, days: led.covered_days.map((d) => (hide(k) ? "-" : hours(led.by_day[d][k]))), week: hide(k) ? "-" : hours(led.by_class[k]) }));
  const meaning = Object.keys(w.areas).filter((k) => k !== "other" && ["short_run", "long_run", "better_3m"].some((f) => w.vals[`area.${k}.${f}`]))
    .map((k) => ({ label: w.areas[k].label, hours: led.by_area[k] ? hours(led.by_area[k]) : null, this_week: w.vals[`area.${k}.short_run`] || "", in_a_year: w.vals[`area.${k}.long_run`] || "", in_3_months: w.vals[`area.${k}.better_3m`] || "" }));
  const drain = led.by_class.drain > 0 ? (led.drain_cost || []).map((c) => `${hours(led.by_class.drain)} h flagged as drain equals ${Math.round(c.share * 100)}% of your target for ${c.label} over these days.`) : [];
  const label = (k) => (w.areas[k] ? w.areas[k].label : k);
  return { state: "ok", title: `Week ending ${n.days[n.days.length - 1]}`, updated_at: snap.updated_at,
    coverage: `${n.coverage_days} of ${n.window_days} days have a journal.` + (n.enough ? "" : ` Not enough data yet: at least ${n.min_days} journaled days are needed before gaps are shown. Missing days are not counted as zero.`),
    rows, ledger: { note: `Counted from ${led.covered_days.length} journaled day(s) of ${led.window_days}; tracker on for ${led.tracker_days}.` + (led.unrecorded_days.length ? ` Not recorded: ${led.unrecorded_days.length} day(s) without a journal. That time is not counted as anything.` : ""),
      days: led.covered_days.map((d) => d.slice(5)), classes }, meaning, drain,
    today: Object.entries(n.today).map(([a, m]) => `${label(a)} ${Math.round(m)} min`),
    frustrations: w.frustrations.map((f) => `${label(f.area)}: ${f.c} episodes felt bad (${Math.round(f.m)} min)`),
    commitments: [["Overdue", w.commitments.overdue], ["Due in the next 14 days", w.commitments.upcoming], ["No due date", w.commitments.undated]]
      .filter(([, l]) => l.length).map(([title, l]) => ({ title, items: l.map((c) => c.text + (c.due_date ? ` (due ${c.due_date})` : "")) })),
    waiting_area: w.todo.length };
}

// ---- Timeline: one snapshot per day that has episodes; the phone lists those days.
export function timelineDays(keys) { return keys.map((k) => k.replace(/^snap:snap-timeline-/, "")).sort().reverse(); }
export function timelineView(snap, day) {
  if (!snap) return { state: "none", message: day ? `Nothing was placed for ${day}.` : "No days from the laptop yet." };
  const t = snap.payload, row = (e) => ({ time: e.start ? e.start.slice(11, 16) + (e.end ? "\u2013" + e.end.slice(11, 16) : "") : "", activity: e.activity || "", area: e.area || "",
    minutes: e.minutes == null ? "?" : String(Math.round(e.minutes)), source: e.source, status: e.status });
  return { state: "ok", day: t.date, placed: t.placed.map(row), unplaced: t.unplaced.map(row), updated_at: snap.updated_at };
}
