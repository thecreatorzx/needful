// Needful on the phone. Local first: every screen reads this phone's own storage; sync.js moves data to and from the cloud.
// All text is set with textContent (never parsed as HTML) because it can come from the web or from you.
import { IdbStore } from "./store.js";
import { Engine, SyncError } from "./sync.js";
import * as outbox from "./outbox.js";
import { doView, journalDay, journalView, learnView, statusView, timelineDays, timelineView, tooLong, weekView, ago } from "./views.js";
import { bindKeys, drawFeed, progressText } from "./lib/feed.js";
import * as plog from "./log.js";

const store = new IdbStore(), engine = new Engine({ store });
const main = document.getElementById("main"), banner = document.getElementById("banner");
let syncing = false;

const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const btn = (label, fn, cls) => { const b = el("button", cls, label); b.type = "button"; b.addEventListener("click", fn); return b; };
const ERR = { wrong_passphrase: "That passphrase does not match the one on the laptop.", bad_token: "The token was not accepted.", offline: "No connection. Try again when you are online.",
  setup_failed: "Setup did not finish. Check the token and try again.", slow_down: "Too many requests. Wait a minute.", not_set_up: "Set up this phone first." };
const queue = async (type, args) => { const id = await outbox.enqueue(store, type, args); await plog.note(store, "queued", type); return id; };
const answersFor = async (today) => (await store.get(`ans:${today}`)) || [];

function setBanner(text) { banner.hidden = !text; banner.textContent = text || ""; }

async function shipLog() {   // the phone's own log goes to the laptop as a command, straight to the outbox (not through queue(): no log line of its own)
  try {
    const cmds = await outbox.states(store);
    await plog.settle(store, cmds);
    const p = await plog.plan(store);
    if (p) await outbox.enqueue(store, "phone.log", p);
  } catch { /* housekeeping must never break a sync */ }
}

async function runSync(why = "action") {
  if (syncing || !(await engine.isSetUp())) return;
  syncing = true;
  let r;
  try { r = await engine.sync(); } catch (e) { r = { ok: false, reason: "error" }; } finally { syncing = false; }   // never stay "busy" after a failure
  if (!r.ok || r.sent || r.got) await plog.note(store, r.ok ? "sync ok" : "sync fail", `${why} ${r.ok ? `sent=${r.sent} got=${r.got}` : r.reason}`);   // idle timer rounds say nothing
  if (r.ok) await shipLog();
  const waiting = (await outbox.states(store)).filter((c) => ["queued", "sent"].includes(c.state)).length;
  setBanner(!r.ok && r.reason === "offline" ? `Offline. ${waiting ? waiting + " waiting to send." : "Showing what this phone has."}` : !r.ok && r.reason === "bad_token" ? "The token was refused. Set up again on Status." : "");
  const typing = main.contains(document.activeElement) && /^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName); // never take the keyboard away mid-typing
  if (r.ok && (r.got || r.sent) && !typing) render();
}

let gen = 0;
async function render() {
  const mine = ++gen, out = document.createElement("div"); // build off-screen; only the newest render is shown
  const route = (location.hash.replace(/^#\//, "") || "do").split("?")[0];
  const setup = !(await engine.isSetUp());
  document.querySelectorAll("#tabs a").forEach((a) => { if (a.dataset.tab === route && !setup) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
  if (setup) viewSetup(out);
  else if (route === "journal") await viewJournal(out);
  else if (route === "learn") await viewLearn(out);
  else if (route === "week") await viewWeek(out);
  else if (route === "timeline") await viewTimeline(out);
  else if (route === "status") await viewStatus(out);
  else await viewDo(out);
  if (mine === gen) main.replaceChildren(...out.childNodes);
}

function field(label, type, name, hint, extra = {}) {
  const wrap = el("p"), l = el("label", null, label), i = el("input"), h = el("span", "hint", hint || "");
  i.type = type; i.name = name; i.required = !extra.optional; i.autocomplete = "off"; l.htmlFor = i.id = name; i.style.width = "100%";
  wrap.append(l, i, h);
  return [wrap, i];
}

function viewSetup(out) {
  out.append(el("h1", null, "Set up this phone"));
  out.append(el("p", null, "Needful keeps your data in your own cloud, encrypted with your passphrase. The cloud cannot read it. Use the same passphrase as on the laptop."));
  const f = el("form");
  const [p1, token] = field("Owner token", "password", "token", "The value you set as TOKEN in Cloudflare.");
  const [p2, pass] = field("Passphrase", "password", "pass", "Lost passphrase means the cloud copy cannot be read again.");
  const [p3, full] = field("Laptop address (optional)", "url", "full", "For the Full site link, for example http://laptop:8765. Needs Tailscale.", { optional: true });
  const err = el("p", "count over"); err.setAttribute("role", "alert");
  const go = el("button", null, "Set up"); go.type = "submit";
  f.append(p1, p2, p3, err, go);
  f.addEventListener("submit", async (e) => {
    e.preventDefault(); err.textContent = ""; go.disabled = true;
    try {
      await engine.setup(token.value.trim(), pass.value.trim());
      if (/^https?:\/\//.test(full.value.trim())) await store.set("kv:fullsite", full.value.trim());
      pass.value = ""; token.value = "";
      await runSync(); location.hash = "#/do"; render();
    } catch (x) { err.textContent = ERR[x instanceof SyncError ? x.code : ""] || "Setup failed."; go.disabled = false; }
  });
  out.append(f);
}

async function viewDo(out) {
  const today = journalDay(), v = doView({ snap: await engine.snap("snap-do"), answers: await answersFor(today), now: new Date() });
  out.append(el("h1", null, "Do"));
  if (v.updated_at) out.append(el("p", "hint", `Updated ${ago(v.updated_at)}`));
  if (v.message) { const c = el("div", "card"); c.append(el("p", null, v.message)); out.append(c); }
  if (v.plan && v.plan.stale_note) out.append(el("p", "hint", v.plan.stale_note));
  (v.actions || []).forEach((a) => {
    const c = el("div", "card action");
    c.append(el("p", "hint", `${a.anchor.time}, ${a.anchor.name}`), el("h2", null, `${a.minutes} min, ${a.title}`), el("p", "hint", a.why));
    const row = el("div", "row");
    [["done", "Done"], ["not_now", "Not now"], ["not_relevant", "Not relevant"]].forEach(([ans, lab]) => row.append(btn(lab, async () => {
      const list = await answersFor(today); list.push({ key: a.key, answer: ans, date: today }); await store.set(`ans:${today}`, list);
      await queue("do.feedback", { date: today, action_key: a.key, answer: ans });
      render(); runSync();
    }, ans === "done" ? null : "alt")));
    c.append(row); out.append(c);
  });
}

async function viewJournal(out) {
  const day = new URLSearchParams(location.hash.split("?")[1] || "").get("date") || journalDay();
  const snap = await engine.snap(`snap-journal-${day}`), st = await engine.snap("snap-status"), limits = st ? st.payload.limits : undefined;
  const v = journalView({ day, local: await store.get(`journal:${day}`), snap, commands: await outbox.states(store), limits });
  out.append(el("h1", null, "Journal"));
  const date = el("input"); date.type = "date"; date.value = day; date.setAttribute("aria-label", "Day");
  date.addEventListener("change", () => { location.hash = `#/journal?date=${date.value}`; });
  out.append(date);
  const t = el("textarea"); t.value = v.text; t.setAttribute("aria-label", "Journal text"); t.placeholder = "What did you do today? Write times if you remember them.";
  const count = el("p", "count"); const err = el("p", "count over"); err.setAttribute("role", "alert");
  const upd = () => { const w = t.value.trim() ? t.value.trim().split(/\s+/).length : 0; count.textContent = `${w} / ${v.limits.max_words} words, ${t.value.length} / ${v.limits.max_chars} characters`; };
  t.addEventListener("input", () => { upd(); store.set(`journal:${day}`, { text: t.value, saved: false }); }); upd();
  const save = btn(v.busy ? "Saved, waiting for the laptop" : "Save and analyse", async () => {
    const bad = tooLong(t.value, v.limits); err.textContent = bad; if (bad || !t.value.trim()) return;
    save.disabled = true;   // one press = one request, even if tapped twice quickly
    await store.set(`journal:${day}`, { text: t.value, saved: true });
    await queue("journal.submit", { date: day, text: t.value });
    render(); runSync();
  });
  save.disabled = v.busy;
  t.addEventListener("input", () => { if (v.busy) { save.disabled = false; save.textContent = "Save and analyse"; } });   // edited again: can be sent again
  out.append(t, count, err, el("div", "actions"));
  out.lastChild.append(save);
  if (v.status) { const s = el("p", null, v.status); s.setAttribute("role", "status"); out.append(s); }
  if (v.retry) out.append(btn("Try again", async () => { await queue("journal.submit", { date: day, text: t.value }); render(); runSync(); }, "alt"));
  if (v.episodes.length) {
    out.append(el("h2", null, "Breakdown from the laptop"));
    const tab = el("table"), head = el("tr");
    ["Time", "Activity", "Area", "Min"].forEach((h) => head.append(el("th", null, h))); tab.append(head);
    v.episodes.forEach((e) => { const r = el("tr"); [(e.start || "").slice(11, 16) + (e.end ? "-" + e.end.slice(11, 16) : ""), e.activity, e.area || "", e.minutes == null ? "?" : Math.round(e.minutes)]
      .forEach((x) => r.append(el("td", null, String(x)))); tab.append(r); });
    const wrap = el("div", "scroll"); wrap.append(tab); out.append(wrap);
  }
}

let keysBound = false;
async function viewLearn(out) {
  const today = journalDay(), snap = await engine.snap("snap-learn"), key = `lans:${snap ? snap.payload.date : today}`;
  const v = learnView({ snap, local: (await store.get(key)) || {}, today });
  out.append(el("h1", null, "Learn"));
  if (v.state === "waiting") { out.append(el("p", null, v.message)); return; }
  if (v.stale) out.append(el("p", "hint", `Cards from ${v.stale}. The laptop makes today's batch the next time it syncs.`));
  if (v.state === "empty") { out.append(el("p", null, "No cards yet. The laptop fills Learn from your cloud library when it syncs.")); return; }
  out.append(el("p", "hint", progressText(v.done, v.total)));
  const feed = el("div", "feed"); feed.dataset.view = "flow";
  const local = async (pick, patch) => { const cur = (await store.get(key)) || {}; cur[pick] = { ...(cur[pick] || {}), ...patch }; await store.set(key, cur); };
  const send = async (type, args) => { await queue(type, args); runSync(); return { ok: true }; };
  const actions = {   // answers are kept on this phone at once and sent to the laptop when there is a connection
    quiz: async (post, q, chosen) => { await local(post.pick_id, { state: "done" }); await send("learn.quiz", { pick_id: post.pick_id, question_id: q.id, chosen });
      return { correct: chosen === q.correct, explanation: q.explanation || "" }; },
    feedback: async (post, answer) => { await local(post.pick_id, { helped: answer }); return send("learn.feedback", { pick_id: post.pick_id, answer }); },
    state: async (post, state) => { await local(post.pick_id, { state }); return send("learn.state", { pick_id: post.pick_id, state }); },
    refresh: () => render(),
  };
  drawFeed(feed, v.posts, actions);
  out.append(feed);
  if (!keysBound) { bindKeys(feed.parentNode || document); keysBound = true; }
}

const table = (head, rows) => {
  const t = el("table"), h = el("tr");
  head.forEach((x) => h.append(el("th", null, x))); t.append(h);
  rows.forEach((r) => { const tr = el("tr"); r.forEach((c) => tr.append(el("td", null, String(c)))); t.append(tr); });
  const wrap = el("div", "scroll"); wrap.append(t); return wrap;
};

async function viewWeek(out) {
  const snap = await engine.snap("snap-week"), v = weekView(snap);
  out.append(el("h1", null, v.title || "Week"));
  if (v.state === "waiting") { out.append(el("p", null, v.message)); return; }
  out.append(el("p", "hint", `Updated ${ago(v.updated_at)}. Read-only on the phone; rating and assigning areas stay on the laptop.`), el("p", null, v.coverage));
  out.append(table(["Area", "Done (h)", "Target for these days (h)", "Gap (h)", "Share of shortfall"], v.rows.map((r) => [r.label, r.done, r.target, r.gap, r.share])));
  out.append(el("p", "hint", "Only verified episodes count. A positive gap means behind target; a negative gap means ahead."));
  out.append(el("h2", null, "Where the time went"), el("p", null, v.ledger.note));
  out.append(table(["Class", ...v.ledger.days, "Week (h)"], v.ledger.classes.map((c) => [c.name, ...c.days, c.week])));
  if (v.meaning.length) {
    out.append(el("h3", null, "What this time means (your own words)"));
    const ul = el("ul");
    v.meaning.forEach((m) => { const li = el("li"); li.append(el("strong", null, m.label + (m.hours ? ` (${m.hours} h)` : "")));
      [["This week", m.this_week], ["In a year", m.in_a_year], ["Better in 3 months", m.in_3_months]].filter(([, x]) => x).forEach(([k, x]) => { li.append(document.createElement("br"), document.createTextNode(`${k}: ${x}`)); });
      ul.append(li); });
    out.append(ul);
  }
  if (v.drain.length) { const ul = el("ul"); v.drain.forEach((x) => ul.append(el("li", null, x))); out.append(ul); }
  if (v.waiting_area) out.append(el("p", "hint", `${v.waiting_area} episode(s) need an area: assign them on the laptop.`));
  out.append(el("h2", null, "Today so far"), el("p", null, v.today.length ? v.today.join(", ") + "." : "Nothing counted yet."));
  out.append(el("h2", null, "Recurring frustrations"));
  if (v.frustrations.length) { const ul = el("ul"); v.frustrations.forEach((x) => ul.append(el("li", null, x))); out.append(ul); } else out.append(el("p", null, "None repeated this week."));
  out.append(el("h2", null, "Commitments"));
  if (!v.commitments.length) out.append(el("p", null, "None."));
  v.commitments.forEach((c) => { out.append(el("h3", null, c.title)); const ul = el("ul"); c.items.forEach((x) => ul.append(el("li", null, x))); out.append(ul); });
}

async function viewTimeline(out) {
  const days = timelineDays(await store.keys("snap:snap-timeline-")), day = new URLSearchParams(location.hash.split("?")[1] || "").get("date") || days[0];
  out.append(el("h1", null, "Timeline"));
  if (!days.length) { out.append(el("p", null, timelineView(null).message)); return; }
  const sel = el("select"); sel.setAttribute("aria-label", "Day");
  days.forEach((d) => { const o = el("option", null, d); o.value = d; if (d === day) o.selected = true; sel.append(o); });
  sel.addEventListener("change", () => { location.hash = `#/timeline?date=${sel.value}`; });
  out.append(sel);
  const v = timelineView(await engine.snap(`snap-timeline-${day}`), day);
  if (v.state !== "ok") { out.append(el("p", null, v.message)); return; }
  out.append(el("p", "hint", `Updated ${ago(v.updated_at)}. Only the last few days are kept on the phone.`));
  const head = ["Time", "Activity", "Area", "Min", "Source", "Status"], cells = (r) => [r.time, r.activity, r.area, r.minutes, r.source, r.status];
  if (v.placed.length) out.append(table(head, v.placed.map(cells)));
  if (v.unplaced.length) { out.append(el("h2", null, "Without a clock time")); out.append(table(head, v.unplaced.map(cells))); }
}

async function viewStatus(out) {
  const s = statusView({ status: await engine.snap("snap-status"), commands: await outbox.states(store), lastSync: await store.get("kv:last_sync"), now: Date.now() });
  out.append(el("h1", null, "Status"));
  [s.laptop, s.synced, s.waiting ? `${s.waiting} action(s) waiting for the laptop` : "Nothing waiting", `${s.library} Learn item(s) on the laptop`].forEach((x) => out.append(el("p", null, x)));
  out.append(btn("Sync now", async () => { await runSync(); render(); }));
  const cmds = await outbox.states(store);
  if (cmds.length) {
    out.append(el("h2", null, "Recent actions"));
    const tab = el("table");
    cmds.filter((c) => c.type !== "phone.log").slice(0, 15).forEach((c) => { const r = el("tr"); r.append(el("td", null, { "journal.submit": "Journal", "do.feedback": "Do answer", "learn.quiz": "Learn answer", "learn.feedback": "Learn rating", "learn.state": "Learn card" }[c.type] || c.type), el("td", null, outbox.label(c.state))); tab.append(r); });
    const wrap = el("div", "scroll"); wrap.append(tab); out.append(wrap);
  }
  out.append(el("h2", null, "Phone log"));
  out.append(el("p", "hint", "What this phone did and when (events and codes only, no journal text). Copy it and send it when something looks wrong."));
  const entries = await plog.read(store), box = el("textarea"); box.readOnly = true; box.rows = 8; box.value = plog.text(entries.slice(-40)); box.setAttribute("aria-label", "Phone log");
  out.append(box);
  const row = el("div", "row");
  row.append(btn("Copy log", async () => { try { await navigator.clipboard.writeText(plog.text(entries)); } catch { box.select(); } }, "alt"),
             btn("Clear log", async () => { await plog.clear(store); render(); }, "alt"));
  out.append(row);
  const full = await store.get("kv:fullsite");
  if (full) { const a = el("a", null, "Full site (needs the laptop and Tailscale)"); a.href = full; a.rel = "noopener noreferrer"; const p = el("p"); p.append(a); out.append(p); }
  out.append(btn("Set up again", async () => { await store.del("kv:key"); await store.del("kv:token"); render(); }, "alt"));
}

addEventListener("hashchange", render);
addEventListener("online", () => { plog.note(store, "connection", "online"); runSync("online"); });
addEventListener("offline", () => plog.note(store, "connection", "offline"));
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") runSync("opened"); });
setInterval(() => { if (document.visibilityState === "visible") runSync("timer"); }, 60000);
addEventListener("error", (e) => plog.note(store, "script error", plog.where(e.error && e.error.name, e.filename, e.lineno)));
addEventListener("unhandledrejection", (e) => plog.note(store, "script error", plog.where(e.reason && e.reason.name, "promise", 0)));
try { if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js"); } catch { /* no offline start */ }
try { if (navigator.storage && navigator.storage.persist) navigator.storage.persist(); } catch { /* ignore */ }
plog.note(store, "app opened", navigator.onLine ? "online" : "offline");
render().then(() => runSync("start"));
