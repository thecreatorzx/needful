import { ago, listRows } from "./views.js";
// The More pages on the phone: Review queue (#/review), Privacy ledger (#/privacy) and My model (#/model). Each reads the laptop's snapshot
// (snap-review, snap-privacy, snap-model) and lays this phone's own taps over it, so a tap shows at once and the command goes to the laptop
// when there is a connection. Pure functions first (tested in node), drawing last. All text goes in with textContent.
import * as outbox from "./outbox.js";

export const MORE_LABELS = {
  "episode.confirm": "Review: confirm",
  "episode.reject": "Review: reject",
  "model.quotas": "Learn card mix",
  "model.reset": "Reset learned preferences",
};
export const LINKS = [
  ["review", "#/review", "Review queue"],
  ["privacy", "#/privacy", "Privacy ledger"],
  ["model", "#/model", "Learn settings"],
];
let resetAsking = false; // the two-tap Reset confirm survives the redraw a sync causes
const WAITING = "Waiting for the laptop's first update. Open Needful on the laptop with the cloud switched on.";

// ---- Review queue
const EPISODE_TYPES = ["episode.confirm", "episode.reject", "episode.assign"];

// overlay: {episode_id: "confirm" | "reject" | <area id>} of taps made on this phone. A tap whose command the laptop refused is dropped, so the item comes back.
export function pruneOverlay(overlay, items, commands) {
  const ids = new Set((items || []).map((i) => String(i.id))),
    keep = {},
    refused = [];
  for (const [id, what] of Object.entries(overlay || {})) {
    if (!ids.has(id)) continue; // gone from the laptop's list: nothing left to hide
    const last = (commands || []).find((c) => EPISODE_TYPES.includes(c.type) && String(c.args.episode_id) === id);
    if (last && last.state === "rejected") refused.push(id);
    else keep[id] = what;
  }
  return { overlay: keep, refused };
}

export function reviewView(snap, overlay = {}, refused = []) {
  if (!snap) return { state: "waiting", message: WAITING };
  const p = snap.payload,
    areaLabel = Object.fromEntries((p.areas || []).map((a) => [a.id, a.label]));
  const shown = p.items.filter((i) => !overlay[String(i.id)]);
  return {
    state: "ok",
    updated_at: snap.updated_at,
    total: p.total,
    left: Math.max(0, p.total - p.items.length),
    handled: p.items.length - shown.length,
    areas: p.areas || [],
    items: shown.map((i) => ({
      id: i.id,
      canConfirm: !!i.area && !!areaLabel[i.area],
      area: i.area,
      areaLabel: i.area_label || i.area || "",
      refused: refused.includes(String(i.id)),
      text: `${i.date} ${(i.start || "").slice(11, 16)}${i.end ? "–" + i.end.slice(11, 16) : ""} ${i.activity || "(no text)"} (${i.minutes == null ? "?" : i.minutes} min)`,
      hint: i.reason === "area unsure" ? `Area unsure: ${i.area_label || i.area}` : "No area yet",
    })),
  };
}

// ---- Privacy ledger
export function privacyView(snap) {
  if (!snap) return { state: "waiting", message: WAITING };
  const p = snap.payload;
  return {
    state: "ok",
    updated_at: snap.updated_at,
    never: p.never || [],
    days: (p.days || []).map((d) => ({
      date: d.date,
      sent: d.sent.map((r) => `${r.host}: ${r.purpose}, ${r.count} time${r.count === 1 ? "" : "s"}, ${r.kb} KB`),
      fetched: d.fetched.map((r) => `${r.host}: ${r.count} request${r.count === 1 ? "" : "s"}`),
      sentRows: d.sent.map((r) => [r.host, r.purpose, String(r.count), sizeText(r.kb)]),
      fetchedRows: d.fetched.map((r) => [r.host, String(r.count)]),
    })),
  };
}

// Sizes in plain units: KB below one MB, MB above.
export function sizeText(kb) {
  return kb >= 1024 ? `${Math.round((kb / 1024) * 10) / 10} MB` : `${kb} KB`;
}

// ---- My model
export function checkQuotas(q1, q2, q3, limits = { each_max: 10, total_min: 6, total_max: 14, slot3_min: 2 }) {
  const v = [q1, q2, q3];
  if (!v.every((x) => Number.isInteger(x))) return "Use whole numbers.";
  if (v.some((x) => x < 0 || x > limits.each_max)) return `Each number must be 0 to ${limits.each_max}.`;
  const t = v[0] + v[1] + v[2];
  if (t < limits.total_min || t > limits.total_max)
    return `Together they must add up to ${limits.total_min} to ${limits.total_max} (now ${t}).`;
  if (q3 < limits.slot3_min) return `Outside your areas needs at least ${limits.slot3_min}.`;
  return "";
}

// local: {quotas: {q1,q2,q3,at}, reset: {at}} saved on this phone; the laptop's newer snapshot wins over it.
export function modelView(snap, local = {}) {
  if (!snap) return { state: "waiting", message: WAITING };
  const p = snap.payload,
    mine = local.quotas && local.quotas.at > snap.updated_at ? local.quotas : null,
    wiped = !!(local.reset && local.reset.at > snap.updated_at);
  const line = (x) => `${x.name}: ${x.words} (${x.count} answers)`,
    lines = (g) => (wiped ? [] : [...g.help, ...g.not].map(line));
  return {
    state: "ok",
    updated_at: snap.updated_at,
    limits: p.limits,
    pendingQuotas: !!mine,
    pendingReset: wiped,
    quotas: p.quotas.map((q) => ({ ...q, value: mine ? mine[`q${q.slot}`] : q.value })),
    sources: lines(p.sources),
    areas: lines(p.areas),
    learned: wiped ? 0 : p.learned_rows,
    tiers: Object.entries(p.tiers || {}).map(([k, v]) => `${k}: ${v.length ? v.join(", ") : "none"}`),
    doSettings: Object.entries(p.do || {}).map(([k, v]) => `${k}: ${v}`),
  };
}

// ---- Drawing. ctx = { el, btn, store, queue, engine, syncSoon, render }
export function moreLinks(el, only = null) {
  const ul = el("ul", "links");
  LINKS.filter(([k]) => !only || only.includes(k)).forEach(([, href, label]) => {
    const li = el("li"),
      a = el("a", null, label);
    a.href = href;
    li.append(a);
    ul.append(li);
  });
  return ul;
}

const note = (el, out, text) => out.append(el("p", "hint", text));

export async function drawReview(out, ctx) {
  const { el, btn, store, queue, engine, syncSoon, render } = ctx;
  out.append(el("h1", null, "Review queue"));
  const snap = await engine.snap("snap-review"),
    items = snap ? snap.payload.items : [];
  const pr = pruneOverlay((await store.get("more:review")) || {}, items, await outbox.states(store));
  await store.set("more:review", pr.overlay);
  const v = reviewView(snap, pr.overlay, pr.refused);
  if (v.state === "waiting") {
    out.append(el("p", null, v.message));
    return;
  }
  note(
    el,
    out,
    `Updated ${ago(v.updated_at, Date.now())}. Episodes of the last 14 days the analysis was not sure about. Counted and confirmed episodes add to your time; rejected ones never do.`,
  );
  if (!v.items.length)
    out.append(
      el(
        "p",
        "empty",
        v.left
          ? `Nothing more on this phone; ${v.left} more wait on the laptop.`
          : "Nothing to review. When the analysis is unsure about an episode, it appears here.",
      ),
    );
  const act = async (id, what, type, args) => {
    const cur = (await store.get("more:review")) || {};
    cur[String(id)] = what;
    await store.set("more:review", cur);
    await queue(type, args);
    syncSoon();
    render();
  };
  v.items.forEach((i) => {
    const c = el("div", "card");
    c.append(
      el("p", "episode-title", i.text),
      el("p", "hint", i.refused ? `${i.hint}. The laptop did not accept the last tap; try again.` : i.hint),
    );
    const row = el("div", "review-actions");
    if (i.canConfirm)
      row.append(btn(`Confirm ${i.areaLabel}`, () => act(i.id, "confirm", "episode.confirm", { episode_id: i.id })));
    row.append(btn("Reject", () => act(i.id, "reject", "episode.reject", { episode_id: i.id }), "alt"));
    const pick = el("div", "chips");
    v.areas.forEach((a) =>
      pick.append(btn(a.label, () => act(i.id, a.id, "episode.assign", { episode_id: i.id, area: a.id }), "chip")),
    );
    c.append(row, el("p", "area-label", "Or choose another area"), pick);
    out.append(c);
  });
  if (v.handled) note(el, out, `${v.handled} done on this phone, waiting for the laptop.`);
  if (v.items.length && v.left) note(el, out, `${v.left} more wait on the laptop.`);
}

const table = (head, rows, el) => listRows(head, rows, el);

// The laptop names what it sent by its record ("snap-do", "result"): said in words here.
export function plainKind(k) {
  if (k === "result") return "Results of your actions";
  const m = /^snap-([a-z]+)/.exec(k || "");
  if (!m) return k;
  return `${m[1].charAt(0).toUpperCase()}${m[1].slice(1)} page data`;
}

export async function drawPrivacy(out, ctx) {
  const { el, engine } = ctx,
    v = privacyView(await engine.snap("snap-privacy"));
  out.append(el("h1", null, "Privacy ledger"));
  if (v.state === "waiting") {
    out.append(el("p", null, v.message));
    return;
  }
  note(
    el,
    out,
    "Everything that left your laptop in the last 7 days: counts, kinds, host names and sizes only, up to the send before the newest.",
  );
  if (!v.days.length) out.append(el("p", null, "Nothing was sent or fetched in this time."));
  v.days.forEach((d) => {
    out.append(el("h2", null, d.date));
    if (d.sent.length)
      out.append(
        el("h3", null, "Sent"),
        table(
          ["Sent to", "What", "Times", "Size"],
          d.sentRows.map(([h, what, ...rest]) => [h, plainKind(what), ...rest]),
          el,
        ),
      );
    if (d.fetched.length)
      out.append(el("h3", null, "Fetched from public pages"), table(["Fetched from", "Requests"], d.fetchedRows, el));
  });
}

export async function drawModel(out, ctx) {
  const { el, btn, store, queue, engine, syncSoon, render } = ctx;
  out.append(el("h1", null, "Learn settings"));
  const local = { quotas: await store.get("more:quotas"), reset: await store.get("more:reset") },
    v = modelView(await engine.snap("snap-model"), local);
  if (v.state === "waiting") {
    out.append(el("p", null, v.message));
    return;
  }
  out.append(el("h2", null, "Where articles come from"));
  note(
    el,
    out,
    `How many articles in each batch; videos and photos are not affected. The rule: each number 0 to ${v.limits.each_max}, together ${v.limits.total_min} to ${v.limits.total_max}, and at least ${v.limits.slot3_min} for "Outside your areas".${v.pendingQuotas ? " Your change is waiting for the laptop." : ""}`,
  );
  const qbox = el("div", "fgroup");
  out.append(qbox);
  const inputs = v.quotas.map((q) => {
    const row = el("div", "frow"),
      l = el("label", "ftext", q.name),
      i = el("input");
    i.type = "number";
    i.inputMode = "numeric";
    i.min = "0";
    i.max = String(v.limits.each_max);
    i.value = String(q.value);
    i.id = `q_${q.name.replace(/\W+/g, "_")}`;
    l.htmlFor = i.id;
    const st = el("div", "stepper"),
      bump = (d) => {
        i.value = String(Math.min(v.limits.each_max, Math.max(0, (parseInt(i.value, 10) || 0) + d)));
        i.dispatchEvent(new Event("input"));
      };
    const less = btn("\u2212", () => bump(-1)),
      more = btn("+", () => bump(1));
    less.setAttribute("aria-label", "Less " + q.name);
    more.setAttribute("aria-label", "More " + q.name);
    st.append(less, i, more);
    row.append(l, st);
    qbox.append(row);
    return i;
  });
  const tot = el("p", "quota-total"),
    upd = () => {
      // live total, the same sum the Save check uses
      const vals = inputs.map((i) => parseInt(i.value, 10) || 0),
        n = vals.reduce((a, x) => a + x, 0);
      const why = vals.some((x) => x < 0 || x > v.limits.each_max)
        ? `each number must be 0 to ${v.limits.each_max}`
        : n < v.limits.total_min || n > v.limits.total_max
          ? "outside the allowed range"
          : vals[2] < v.limits.slot3_min
            ? `"Outside your areas" needs at least ${v.limits.slot3_min}`
            : "";
      tot.textContent = `Total now: ${n} (allowed ${v.limits.total_min} to ${v.limits.total_max})${why ? ": " + why : ""}`;
      tot.className = why ? "quota-total over" : "quota-total";
    };
  tot.setAttribute("role", "status");
  inputs.forEach((i) => i.addEventListener("input", upd));
  upd();
  out.append(tot);
  const err = el("p", "count over");
  err.setAttribute("role", "alert");
  out.append(err);
  inputs.forEach((i) =>
    i.addEventListener("input", () => {
      err.textContent = "";
    }),
  ); // an old Save error must not outlive the numbers it was about
  out.append(
    btn("Save", async () => {
      const n = inputs.map((i) => (/^\d{1,2}$/.test(i.value.trim()) ? Number(i.value.trim()) : NaN)),
        bad = checkQuotas(n[0], n[1], n[2], v.limits);
      err.textContent = bad;
      if (bad) return;
      await store.set("more:quotas", { q1: n[0], q2: n[1], q3: n[2], at: Date.now() });
      await queue("model.quotas", { q1: n[0], q2: n[1], q3: n[2] });
      syncSoon();
      render();
    }),
  );
  out.append(el("h2", null, "What it has learned"));
  [
    ["Sources", v.sources],
    ["Areas", v.areas],
  ].forEach(([t, l]) => {
    out.append(el("h3", null, t));
    if (l.length) {
      const ul = el("ul");
      l.forEach((x) => ul.append(el("li", null, x)));
      out.append(ul);
    } else out.append(el("p", null, "Nothing yet: ranked after 3 answers."));
  });
  if (v.pendingReset) note(el, out, "Reset sent. The laptop forgets the learned preferences when it is back.");
  else {
    const box = el("div"),
      first = () => {
        resetAsking = false;
        box.replaceChildren(btn("Reset learned preferences", ask, "danger"));
      },
      ask = () => {
        resetAsking = true; // two taps: the first only asks
        const row = el("div", "row");
        row.append(
          btn(
            "Yes, forget everything learned",
            async () => {
              resetAsking = false;
              await store.set("more:reset", { at: Date.now() });
              await queue("model.reset", {});
              syncSoon();
              render();
            },
            "danger",
          ),
          btn("Cancel", first, "alt"),
        );
        box.replaceChildren(el("p", null, "This forgets which sources and areas helped you. Sure?"), row);
      };
    (resetAsking ? ask : first)();
    out.append(box);
  }
  const det = el("details"),
    ul = el("ul");
  v.tiers.forEach((x) => ul.append(el("li", null, x)));
  det.append(el("summary", null, "Trusted sources"), ul);
  out.append(det);
}
