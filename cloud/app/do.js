// JavaScript copy of src/needful/do/rules.py::plan_day. Pure: plain objects in, plain objects out. The two MUST agree:
// tests/fixtures/do/*.json is run against both. On the phone it runs from the last snapshot, so Do works with the laptop off.
export const DEFAULTS = {
  min_minutes: 10,
  max_minutes: 45,
  stale_days: 3,
  commitment_minutes: 20,
  commitment_days: 3,
  max_actions: 3,
};
const MOOD_MAX = 2,
  MOOD_RUN = 3,
  FEELING_MEAN_MAX = -1.5;

const day = (v) => {
  const [y, m, d] = v.split("-").map(Number);
  return Date.UTC(y, m - 1, d);
};
const diffDays = (a, b) => Math.round((day(a) - day(b)) / 86400000);
const addDays = (v, n) => new Date(day(v) + n * 86400000).toISOString().slice(0, 10);
const cmp = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
const round5 = (x) => Math.floor(x / 5 + 0.5) * 5;
const quiet = (t, start, end) =>
  !(start && end) ? false : start <= end ? start <= t && t < end : t >= start || t < end;

export const minutesFor = (gap, c) => Math.max(c.min_minutes, Math.min(c.max_minutes, round5(gap / 3)));

function lowMood(inp) {
  const m = inp.mood || {},
    mean = m.mean_feeling;
  if (mean != null && mean <= FEELING_MEAN_MAX) return true;
  const days = (m.days || []).filter((x) => x.mood != null).slice(-MOOD_RUN);
  if (days.length < MOOD_RUN || days.some((x) => x.mood > MOOD_MAX)) return false;
  return days.slice(1).every((x, i) => diffDays(x.date, days[i].date) === 1); // three days in a row, not three scattered ones
}

export function planDay(inp, cfg) {
  const c = { ...DEFAULTS, ...(cfg || {}) };
  const areas = inp.areas || {},
    today = inp.today;
  const anchors = (inp.anchors || []).filter((a) => a.time).sort((a, b) => cmp(a.time, b.time) || cmp(a.name, b.name));
  const missing = [];
  if (!Object.values(areas).some((a) => (a.target_min || 0) > 0)) missing.push("target");
  if (!anchors.length) missing.push("anchor");
  const out = { state: "plan", message: "", actions: [], missing, stale_note: null };
  if (missing.length) return { ...out, state: "finish_setup", message: "finish_setup" };
  if (lowMood(inp)) return { ...out, state: "low_mood", message: "low_mood" };
  const needs = inp.needs || {};
  if (!needs.enough) return { ...out, state: "not_enough_data", message: "not_enough_data" };

  const q = inp.quiet || {};
  const free = anchors.filter((a) => !quiet(a.time, q.start || "", q.end || ""));
  let cands = [];
  const soon = addDays(today, c.commitment_days);
  const due = (inp.commitments || [])
    .filter((x) => x.due_date && x.due_date <= soon)
    .sort((a, b) => cmp(a.due_date, b.due_date) || a.id - b.id);
  for (const x of due)
    cands.push({
      kind: "commitment",
      key: `commitment:${x.id}`,
      area: null,
      text: x.text,
      minutes: c.commitment_minutes,
      why: { due: x.due_date, overdue: x.due_date < today },
    });
  const rows = needs.rows || {};
  const gaps = Object.entries(rows)
    .filter(([k, r]) => (r.gap || 0) > 0 && (areas[k] || {}).class === "invest")
    .sort(([ka, a], [kb, b]) => (b.weight || 0) - (a.weight || 0) || cmp(ka, kb));
  for (const [k, r] of gaps) {
    const last = (inp.last_logged || {})[k];
    cands.push({
      kind: "area",
      key: `area:${k}`,
      area: k,
      text: null,
      minutes: minutesFor(r.gap, c),
      why: { gap_hours: Math.floor(r.gap / 6 + 0.5) / 10, days_since: last ? diffDays(today, last) : null },
    });
  }
  const hidden = new Set(inp.hidden || []);
  cands = cands.filter((x) => !hidden.has(x.key)); // answered actions leave room for the next best one
  const stale = diffDays(today, inp.snapshot_date || today);
  let limit = c.max_actions;
  if (stale > c.stale_days) {
    limit = Math.min(limit, 1);
    out.stale_note = `last updated ${stale} days ago`;
  }
  const had = cands.length > 0;
  cands = cands.slice(0, Math.min(limit, free.length));
  cands.forEach((cand, i) => {
    cand.anchor = { name: free[i].name, time: free[i].time };
  }); // priority order gets the earliest moment
  out.actions = cands;
  if (!cands.length) out.message = had ? "no_free_moment" : "on_track";
  return out;
}
