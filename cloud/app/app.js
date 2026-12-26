// Needful on the phone. Local first: every screen reads this phone's own storage; sync.js moves data to and from the cloud.
// All text is set with textContent (never parsed as HTML) because it can come from the web or from you.
import { IdbStore } from "./store.js";
import { Engine, SyncError } from "./sync.js";
import * as outbox from "./outbox.js";
import { MAX_CHUNKS, answerRecall, checkView, directAction, connectionsView, syncReportRows, doView, fin, journalDay, journalView, learnView, loadMore, moreNote, refreshCards, statusView, timelineDays, timelineView, tooLong, weekView, listRows, ago } from "./views.js";
import { bindKeys, bindZoom, drawFeed, fitCards, openSheet, progressText, recallEl, settle } from "./lib/feed.js";
import { HELP } from "./help.js";
import { attachSuggest } from "./lib/suggestbar.js";
import { changed, hash, rebuildChunked } from "./lib/predict.js";
import { attachSwipeNav, pageAfter } from "./lib/swipenav.js";
const nearOnly = (feed, i) => [...feed.children].forEach((c, k) => { if (c.classList.contains("post")) c.classList.toggle("far", Math.abs(k - i) > 2); });   // cards more than two away are not laid out or painted at all (content-visibility): a long feed costs no more to open than a short one
const fitNear = (feed, i, force) => { nearOnly(feed, i); return fitCards(feed, [i - 1, i, i + 1].map((k) => feed.children[k]).filter(Boolean), force, feed.children[i]); };   // only the card in view and its neighbours: the rest are fitted when you get there
import { createPager } from "./lib/pager.js";
import * as plog from "./log.js";
import { SHELL, RELEASE } from "./version.js";
import { drawAbout } from "./setup.js";
import { MORE_LABELS, drawModel, drawPrivacy, drawReview, moreLinks, reviewView } from "./more.js";   // Review queue, Privacy ledger, My model

const store = new IdbStore(), engine = new Engine({ store });
const main = document.getElementById("main"), banner = document.getElementById("banner");
let syncing = false;

const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
// A pressed button answers at once: it dims and shows a spinner while its work runs, and after a moment says what it is doing ("Syncing…"). A quick action just flashes; nothing looks untouched.
function pending(b, work, busyText) {
  if (!work || typeof work.then !== "function") return work;
  const text = b.textContent; b.classList.add("busy"); b.setAttribute("aria-busy", "true");
  const t = setTimeout(() => { if (b.classList.contains("busy")) b.textContent = busyText || "Working…"; }, 300);
  const finish = (good) => { clearTimeout(t); b.classList.remove("busy"); b.removeAttribute("aria-busy"); if (b.textContent !== text && b.isConnected) b.textContent = text;
    settle(b, good); };   // felt and seen: it worked / it failed
  work.then(() => finish(true), () => finish(false)); return work;
}
const btn = (label, fn, cls, busyText) => { const b = el("button", cls, label); b.type = "button"; b.addEventListener("click", (e) => { if (b.classList.contains("busy")) return; pending(b, fn(e), busyText); }); return b; };
const ERR = { wrong_passphrase: "That passphrase does not match the one on the laptop.", bad_token: "The token was not accepted.", offline: "No connection. Try again when you are online.",
  setup_failed: "Setup did not finish. Check the token and try again.", slow_down: "Too many requests. Wait a minute.", not_set_up: "Set up this phone first." };
let burstUntil = 0;   // after an action of yours the phone asks every 5 seconds for a minute (the laptop answers within seconds)
const queue = async (type, args) => { if (type === "profile.save" || type === "model.quotas") main.dataset.dirty = "";   /* the form was saved: it may be redrawn again */ const id = await outbox.enqueue(store, type, args); if (type !== "phone.log") burstUntil = Date.now() + 60000; await plog.note(store, "queued", type); return id; };
const answersFor = async (today) => (await store.get(`ans:${today}`)) || [];

const chip = document.getElementById("chip");
const chipText = document.getElementById("chip-text");
function setChip(state, text) { chip.dataset.state = state; if (chipText.textContent !== text) chipText.textContent = text; }   // only a change is announced   // the short summary; the banner (below) keeps the longer explanation
function setBanner(text) { banner.hidden = !text; banner.textContent = text || ""; }

let shipping = null;
async function shipLog() {   // the phone's own log goes to the laptop as a command, straight to the outbox (not through queue(): no log line of its own)
  if (shipping) return shipping;   // two runs at once would each send the same lines
  shipping = (async () => {
    try {
      const cmds = await outbox.states(store);
      await plog.settle(store, cmds);
      if (cmds.some((c) => c.type === "phone.log" && c.state === "queued")) return;   // the last batch has not even left the phone: wait
      const p = await plog.plan(store);
      if (p) await outbox.enqueue(store, "phone.log", p);
    } catch { /* housekeeping must never break a sync */ } finally { shipping = null; }
  })();
  return shipping;
}

let soon = null;
const syncSoon = () => { clearTimeout(soon); soon = setTimeout(() => runSync("action"), 1200); };   // quick taps in a row send ONE sync, not one each

async function runSync(why = "action") {
  if (syncing) return;
  if (!(await engine.isSetUp())) { setChip("warn", "Not set up"); return; }   // the chip would otherwise say "Checking" forever on a fresh phone
  syncing = true;
  let r;
  try { r = await engine.sync(); } catch (e) { r = { ok: false, reason: "error" }; } finally { syncing = false; }
  try { await store.set("kv:last_sync_result", { at: Date.now(), ok: !!r.ok, reason: r.ok ? "" : r.reason }); } catch {}   // what the Connections block on Status shows   // never stay "busy" after a failure
  if (!r.ok || r.sent || r.got) await plog.note(store, r.ok ? "sync ok" : "sync fail", `${why} ${r.ok ? `sent=${r.sent} got=${r.got}` : r.reason}`);   // idle timer rounds say nothing
  if (r.ok) await shipLog();
  const waiting = (await outbox.states(store)).filter((c) => c.type !== "phone.log" && ["queued", "sent"].includes(c.state)).length;   // the log upload is housekeeping, not an action of yours
  let away = "";   // synced fine but the laptop has been silent: say so instead of leaving the actions to wait unexplained
  if (r.ok && waiting) { const cv = connectionsView({ status: await engine.snap("snap-status"), lastResult: null, now: Date.now() }); if (cv.laptopAgeMs !== null && !cv.laptopOnline) away = `Laptop not connected (last seen ${ago(Date.now() - cv.laptopAgeMs, Date.now())}). ${waiting} action(s) wait for it.`; }
  setBanner(!r.ok && r.reason === "offline" ? `Offline: this phone has no internet. ${waiting ? waiting + " waiting to send." : "Showing what this phone has."}` : !r.ok && r.reason === "bad_token" ? "The token was refused. Open More, then Status, press Set up again and enter the owner token from Cloudflare." : !r.ok ? `The cloud could not be reached (${r.reason}). Nothing is lost; it retries.` : away);
  setChip(!r.ok ? (r.reason === "offline" ? "warn" : "bad") : away ? "warn" : "ok",
    !r.ok ? (r.reason === "offline" ? "Offline" : r.reason === "bad_token" ? "Token refused" : "Cloud unreachable") : away ? `Laptop away, ${waiting} waiting` : waiting ? `${waiting} waiting to send` : "Synced");
  document.querySelector(".topbar").hidden = !banner.hidden;   // the banner already says it in words: do not show the chip above it as a second message
  const typing = main.contains(document.activeElement) && /^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName); // never take the keyboard away mid-typing
  if (r.ok && (r.got || r.sent) && !typing && !main.dataset.dirty) render();   // a half-filled form (a tapped choice, a changed number) is never rebuilt under you
  return r;
}

// Pages already built are kept (a few of them) and shown at once when you come back to them; the fresh page is built right after and replaces them only if it differs.
// This is why switching tabs feels instant: no waiting for the stored data to be read again, and no fade.
const routeOf = (h) => (String(h || "").replace(/^#\//, "") || "do").split("?")[0];
const seenPages = new Set();
function pageFx(from, to) {   // Spider-Man only (a no-op otherwise): the page slides in from the side it sits on in the tab bar. Never on Learn (its pager is fixed) and never when re-showing a cached page.
  const T = order(), r = routeOf(to), d = T.indexOf(r) - T.indexOf(routeOf(from)), first = !seenPages.has(r); seenPages.add(r);
  if (from !== null && r !== "learn" && window.NeedfulTheme && window.NeedfulTheme.fx) window.NeedfulTheme.fx.page(d < 0 ? -1 : 1, first);
}
const pageCache = new Map();
let onScreen = null, swipeHook = null;   // swipeHook: what a page swipe does on a page with its own steps (Setup)
function markTab(route, setup = false) {
  document.querySelectorAll("#tabs a").forEach((a) => { if (a.dataset.tab === route && !setup) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
  const more = document.getElementById("more");   // the "More" tab is lit when the page is one of its menu items; the menu closes on every page change
  more.toggleAttribute("data-active", !setup && !!more.querySelector("a[aria-current]"));
}
function showCached() {
  const e = pageCache.get(location.hash);
  if (!e) return;
  main.replaceChildren(...e.nodes);
  main.dataset.sig = e.sig; swipeHook = e.swipe || null;
  document.body.classList.toggle("on-learn", e.route === "learn");
  if (location.hash !== shownHash) { pageFx(shownHash, e.route); shownHash = location.hash; window.scrollTo(0, 0); }
  onScreen = location.hash;
  markTab(e.route);
  if (e.restore) e.restore();
}
let gen = 0, learnAt = null, livePager = null, shownHash = null, lastEnd = null, moreLoading = false, moreTry = 0, pullFlash = null, refreshing = false, pullTimer = 0, closeZoom = null;
const LOADING = "Loading more cards\u2026";   // learnAt: the card the reader is on, so a redraw puts them back on it
async function markReview(setup) {   // how many episodes wait in the Review queue: beside its menu entry, and a dot on More
  const link = document.querySelector('#tabs a[data-tab="review"]'), snap = setup ? null : await engine.snap("snap-review");
  let n = 0;
  if (snap) { const v = reviewView(snap, (await store.get("more:review")) || {}); n = v.items.length + (v.left || 0); }
  if (link) link.textContent = n ? `Review queue (${n})` : "Review queue";
  document.getElementById("more").toggleAttribute("data-waiting", n > 0);
}
async function render() {
  const mine = ++gen, out = document.createElement("div"); // build off-screen; only the newest render is shown
  const route = routeOf(location.hash);
  const setup = !(await engine.isSetUp());
  document.body.classList.toggle("first-run", setup);   // the tab bar waits until the phone is set up
  markTab(route, setup);
  markReview(setup).catch(() => {});
  if (setup) viewSetup(out);
  else if (route === "journal") await viewJournal(out);
  else if (route === "learn") await viewLearn(out);
  else if (route === "week") await viewWeek(out);
  else if (route === "timeline") await viewTimeline(out);
  else if (route === "status") await viewStatus(out);
  else if (route === "about") await viewAbout(out);
  else if (route === "appearance") await viewAppearance(out);
  else if (route === "review" || route === "privacy" || route === "model") await ({ review: drawReview, privacy: drawPrivacy, model: drawModel })[route](out, { el, btn, store, queue, engine, syncSoon, render });
  else await viewDo(out);
  if (mine === gen && !setup && HELP[route]) {   // the round "i" next to the page title: what this page is for, in a sheet
    const h1 = out.querySelector("h1");
    if (h1 && !h1.classList.contains("sr-only")) {
      const head = el("div", "pagehead"), info = el("button", "info", "i"), h = HELP[route];
      info.type = "button"; info.setAttribute("aria-label", `About this page: ${h.title.replace(/^About /, "")}`);
      info.addEventListener("click", () => openSheet(h.title, h.text.map((x) => el("p", null, x)), () => {}));
      h1.replaceWith(head); head.append(h1, info);
    }
  }
  if (mine === gen) {
    const pg = document.querySelector(".pager"), live = pg && pg.__pager;
    if (route === "learn" && live && (live.busy() || document.querySelector("dialog[open]"))) { setTimeout(render, 600); return; }   // never redraw the cards under a finger, or in the second after a swipe
    const html = out.dataset.sig ? "" : new XMLSerializer().serializeToString(out), cur = pageCache.get(location.hash);
    if (cur && onScreen === location.hash && !setup && (out.dataset.sig ? cur.sig === out.dataset.sig : cur.html === html)) return;   // nothing about this page changed: leave the screen exactly as it is
    const apply = () => {
      const was = live && route === "learn" && live.current(), part = was ? +was.dataset.slide || 0 : 0;   // the part of the card being read
      main.replaceChildren(...out.childNodes);
      main.dataset.sig = out.dataset.sig || ""; swipeHook = out.swipe || null;
      if (location.hash !== shownHash) { pageFx(shownHash, route); shownHash = location.hash; window.scrollTo(0, 0); }   // a new page or a new Setup step opens at the top; a sync redraw of the same page keeps your place
      document.body.classList.toggle("on-learn", route === "learn" && !setup);
      if (out.mount) out.mount();   // the page is on screen now: only then can the cards be measured
      const track = part && main.querySelector(`.pager .post[data-key="${was.dataset.key}"] .slides`);
      if (track) track.scrollLeft = part * track.clientWidth;   // a redraw keeps you on the same part of it
      onScreen = location.hash;
      if (setup) pageCache.clear();
      else { pageCache.delete(location.hash); pageCache.set(location.hash, { nodes: [...main.childNodes], sig: main.dataset.sig, html, route, restore: out.restore || out.mount, swipe: out.swipe }); if (pageCache.size > 12) pageCache.delete(pageCache.keys().next().value); }
    };
    if (mine === gen) apply();
  }
}

function field(label, type, name, hint, extra = {}) {
  const wrap = el("p"), l = el("label", null, label), i = el("input"), h = el("span", "hint", hint || "");
  i.type = type; i.name = name; i.required = !extra.optional; i.autocomplete = "off"; l.htmlFor = i.id = name; i.style.width = "100%";
  const line = el("div", "pwrow"); line.append(i); wrap.append(l, line, h);
  if (type === "password") {   // typing a long passphrase blind is how mistakes happen: let the owner look at it
    const t = el("button", "alt", "Show"); t.type = "button"; t.setAttribute("aria-label", `Show ${label.toLowerCase()}`);
    t.addEventListener("click", () => { const show = i.type === "password"; i.type = show ? "text" : "password"; t.textContent = show ? "Hide" : "Show"; t.setAttribute("aria-label", `${show ? "Hide" : "Show"} ${label.toLowerCase()}`); });
    line.append(t);   // the Show button sits at the end of the field, not on a line of its own
  }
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

async function viewAbout(out) {
  const snap = await engine.snap("snap-profile"), q = new URLSearchParams(location.hash.split("?")[1] || "");
  const p = snap ? snap.payload : null;
  const stepNow = Math.min(6, Math.max(1, Number(q.get("step")) || (p ? p.step : 1)));
  await drawAbout(out, p, { el, btn, store, queue, runSync, syncSoon, stepNow, redraw: (n) => { location.hash = `#/about?step=${n}`; }, draft: (n) => store.get(`pdraft:${n}`), suggest: suggestField });
  if (snap) out.append(el("p", "hint", `From the laptop, ${ago(snap.updated_at)}`));
}

async function viewDo(out) {
  const today = journalDay(), answered = await answersFor(today), v = doView({ snap: await engine.snap("snap-do"), answers: answered, now: new Date() });
  out.append(el("h1", null, "Do"));
  const total = Math.max(answered.length, Math.min(3, answered.length + (v.actions || []).length));   // answered actions are refilled up to the daily cap of 3   // the day line: how much of today's list is answered
  if (total) { const bar = el("progress"); bar.max = total; bar.value = answered.length; bar.setAttribute("aria-label", `${answered.length} of ${total} actions answered today`); out.append(bar, el("p", "hint", `${answered.length} of ${total} answered today`)); }
  if (v.updated_at) out.append(el("p", "hint", `Updated ${ago(v.updated_at)}`));
  if (v.message) { const c = el("div", "card"); c.append(el("p", null, v.message)); if (v.state === "finish_setup") c.append(btn("Open Setup", () => { location.hash = "#/about"; })); out.append(c); }
  if (v.gap && (v.state === "not_enough_data" || v.gap.yesterdayMissing)) {   // say which days are empty and open them: Do needs 4 journaled days of the last 7
    const g = v.gap, c = el("div", "card");
    c.append(el("p", null, g.enough ? "No journal entry for yesterday." : `${g.have} of the last 7 days have a journal entry; Do needs ${g.need}.`));
    const row = el("div", "row");
    (g.enough ? [g.yesterday] : g.missing.slice(0, 1)).forEach((d) => row.append(btn(`Write ${d.slice(8)}/${d.slice(5, 7)}`, () => { location.hash = `#/journal?date=${d}`; }, "alt")));
    c.append(row); out.append(c);
  }
  if (v.plan && v.plan.stale_note) out.append(el("p", "hint", v.plan.stale_note));
  (v.actions || []).forEach((a) => {
    const c = el("div", "card action");
    c.append(el("p", "hint", `${a.anchor.time}, ${a.anchor.name}`), el("h2", null, `${a.minutes} min, ${a.title}`), el("p", "hint", a.why));
    const row = el("div", "row");
    [["done", "Done"], ["not_now", "Not now"], ["not_relevant", "Not relevant"]].forEach(([ans, lab]) => row.append(btn(lab, async () => {
      const list = await answersFor(today); list.push({ key: a.key, answer: ans, date: today }); await store.set(`ans:${today}`, list);
      await queue("do.feedback", { date: today, action_key: a.key, answer: ans });
      if (ans === "done" && window.NeedfulTheme) { window.NeedfulTheme.buzz(); }
      render(); runSync();
    }, ans === "done" ? null : "alt")));
    c.append(row); out.append(c);
  });
}

async function viewAppearance(out) {   // theme, text size and vibration on a page of their own (also on Status)
  out.append(el("h1", null, "Appearance"));
  const look = el("div", "appearance"); if (window.NeedfulTheme) window.NeedfulTheme.mountAppearance(look, { heading: false, start: true }); out.append(look);
  { const note = el("p", "hint", "Word suggestions are learned only from your saved journal entries and kept only on this phone."), msg = el("p", "hint"); msg.setAttribute("role", "status");
    out.append(note, btn("Clear learned suggestions", async () => { await clearPredict(); msg.textContent = "Cleared. Suggestions start again from your next saved entry."; }, "alt"), msg); }
}

async function viewJournal(out) {
  const day = new URLSearchParams(location.hash.split("?")[1] || "").get("date") || journalDay();
  const snap = await engine.snap(`snap-journal-${day}`), st = await engine.snap("snap-status"), limits = st ? st.payload.limits : undefined;
  const v = journalView({ day, local: await store.get(`journal:${day}`), snap, commands: await outbox.states(store), limits });
  out.append(el("h1", null, "Journal"));
  const strip = el("nav", "daystrip"); strip.setAttribute("aria-label", "Pick a day");   // last 14 days; a dot where this phone holds an entry
  for (let i = 13; i >= 0; i--) {
    const at = new Date(Date.now() - i * 86400000), iso = journalDay(at), d = new Date(at.getTime() - 4 * 3600000);   // d: the day that 04:00-to-04:00 day belongs to
    const has = !!((await store.get(`journal:${iso}`)) || {}).text || !!(await engine.snap(`snap-journal-${iso}`));
    const a = el("a"); a.href = `#/journal?date=${iso}`; if (iso === day) a.setAttribute("aria-current", "date");
    a.setAttribute("aria-label", d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric" }) + (has ? ", has an entry" : ""));
    a.append(el("span", "dow", d.toLocaleDateString(undefined, { weekday: "short" })), el("span", "dnum", String(d.getDate())), el("span", has ? "dot" : "nodot"));
    if (has) a.append(el("span", "sr-only", "has an entry"));
    strip.append(a);
  }
  out.append(strip);
  out.mount = () => { const c = strip.querySelector("[aria-current]"); if (c) strip.scrollLeft = c.offsetLeft - (strip.clientWidth - c.offsetWidth) / 2; };   // the chosen day starts in the middle of the row
  const other = el("label", "otherday", "Other day "), date = el("input"); date.type = "date"; date.value = day;
  date.addEventListener("change", () => { location.hash = `#/journal?date=${date.value}`; });
  other.append(date); out.append(other);
  const t = el("textarea"); t.value = v.text; t.setAttribute("aria-label", "Journal text"); t.placeholder = "What did you do today? Write times if you remember them.";
  const count = el("p", "count"); const err = el("p", "count over"); err.setAttribute("role", "alert");
  const upd = () => { const w = t.value.trim() ? t.value.trim().split(/\s+/).length : 0; count.textContent = `${w} / ${v.limits.max_words} words, ${t.value.length} / ${v.limits.max_chars} characters`;
    const over = w > v.limits.max_words || t.value.length > v.limits.max_chars; count.className = over ? "count over" : "count"; if (over) count.textContent += ": too long, shorten it before saving"; };
  t.addEventListener("input", () => { upd(); store.set(`journal:${day}`, { text: t.value, saved: false }); }); upd();
  suggestField(t); setTimeout(learnJournal, 2500);
  const save = btn(v.busy ? "Saved, waiting for the laptop" : "Save and analyse", async () => {
    const bad = tooLong(t.value, v.limits); err.textContent = bad; if (bad || !t.value.trim()) return;
    save.disabled = true;   // one press = one request, even if tapped twice quickly
    save.textContent = "Saving…";   // the press shows at once
    await store.set(`journal:${day}`, { text: t.value, saved: true });
    await queue("journal.submit", { date: day, text: t.value });
    learnJournal();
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

let keysBound = false, moreFlash = null, learnSeen = { day: "", done: -1 };   // how far the day line was when this page last showed it
async function readLearn() {   // today's cards as this phone sees them right now
  const today = journalDay(), snap = await engine.snap("snap-learn"), key = `lans:${today}`;   // answers are kept per phone day (a laptop snapshot of the same day shows them too)
  const extra = []; for (let k = 1; k < Math.min(MAX_CHUNKS, Math.max(1, Number(snap && snap.payload.chunks) || 1)); k++) extra.push(await engine.snap(`snap-learn-${k}`));
  const v = learnView({ snap, local: (await store.get(key)) || {}, today, recalled: (await store.get("lrecall")) || {}, extra, revealed: await store.get("lrev"), direct: await store.get("ldirect"), dropped: await store.get("ldropped") });
  return { today, key, v };
}
async function viewLearn(out) {
  const { today, key, v } = await readLearn();
  if (v.adopted && v.adopted.length) {   // the laptop now has these cards: keep this phone's answers in the normal per-card state and drop the local copies
    const cur = (await store.get(key)) || {}, dd = (await store.get("ldirect")) || { date: today, posts: [] };
    for (const a of v.adopted) { const l = { ...(cur[a.pick_id] || {}) }; if (a.state !== "open" && !l.state) l.state = a.state; if (a.helped && !l.helped) l.helped = a.helped; cur[a.pick_id] = l; }
    await store.set(key, cur); await store.set("ldirect", { ...dd, posts: dd.posts.filter((d) => !v.adopted.some((a) => a.url === d.url)) });
    const prev = (await store.get("lrev")) || {}, same = prev.date === today;   // and remember they were shown: a card still queued on the laptop must not vanish from the screen
    await store.set("lrev", { date: today, through: same ? Number(prev.through) || 0 : 0, ids: [...new Set([...(same && Array.isArray(prev.ids) ? prev.ids : []), ...v.adopted.map((a) => a.pick_id)])] });
  }
  const primary = ((await engine.snap("snap-model")) || { payload: {} }).payload.tiers;
  if (v.needAuto) { await loadMore(store, queue, v); runSync(); return viewLearn(out); }   // new day, laptop not synced: reveal the first batch by ourselves (once: lrev now holds today)
  out.append(el("h1", "sr-only", "Learn"));
  if (v.state === "waiting") { out.append(el("p", null, v.message)); return; }
  const head = el("div", "feedbar");   // one slim line above the cards: the day line and its words
  let bar = null;
  if (v.total) { bar = el("progress"); bar.max = v.total; bar.value = v.done; bar.setAttribute("aria-label", progressText(v.done, v.total)); head.append(bar); }
  head.append(el("p", "hint", progressText(v.done, v.total)));
  out.append(head);
  const pager = el("div", "pager"), feed = el("div", "track feed"); feed.dataset.view = "pager";   // one card per swipe: lib/pager.js
  const local = async (pick, patch) => { const cur = (await store.get(key)) || {}; cur[pick] = { ...(cur[pick] || {}), ...patch }; await store.set(key, cur); };
  const send = async (type, args) => { await queue(type, args); runSync(); return { ok: true }; };
  const actions = {   // answers are kept on this phone at once and sent to the laptop when there is a connection
    quiz: async (post, q, chosen) => { if (post.direct) { const r = await directAction(store, queue, today, post, "quiz", chosen, q); runSync(); return r; }
      await local(post.pick_id, { state: "done" }); await send("learn.quiz", { pick_id: post.pick_id, question_id: q.id, chosen });
      return { correct: chosen === q.correct, explanation: q.explanation || "" }; },
    feedback: async (post, answer) => { if (post.direct) { const r = await directAction(store, queue, today, post, "feedback", answer); runSync(); return r; }
      await local(post.pick_id, { helped: answer }); return send("learn.feedback", { pick_id: post.pick_id, answer }); },
    state: async (post, state) => { if (post.direct) { const r = await directAction(store, queue, today, post, "state", state); runSync(); return r; }
      await local(post.pick_id, { state }); return send("learn.state", { pick_id: post.pick_id, state }); },
    refresh: () => render(),
  };
  drawFeed(feed, v.posts, actions);
  const recallActions = { recall: async (item, q, chosen) => { if (await answerRecall(store, queue, item, q, chosen)) runSync(); } };
  const recalls = v.recalls.map((r) => { const c = recallEl(r, recallActions); c.dataset.key = "r" + r.recall_id; const h = el("p", "post-slot", "Recall from earlier"); c.prepend(h); return c; });
  feed.prepend(...recalls);
  if (v.state === "empty") { const c = el("article", "post"); c.dataset.key = "empty"; c.append(el("p", "body", v.mode === "queue" ? "No cards are ready for today. They are prepared when the laptop next syncs." : "No cards yet. The laptop fills Learn from your cloud library when it syncs.")); feed.append(c); }
  const note = el("p", "hint"), pressed = await store.get("lmore");
  note.setAttribute("aria-live", "polite");
  const sig = async () => `${((await store.get("lrev")) || {}).through}|${(((await store.get("ldirect")) || {}).posts || []).length}|${(((await store.get("ldropped")) || {}).urls || []).length}`;
  note.textContent = moreFlash && moreFlash.sig === (await sig()) ? moreFlash.text : moreNote(v.more, pressed);   // a message stays until the next try or the next change of cards
  const retry = btn("Try again", () => autoLoad(true), "alt"); retry.hidden = !note.textContent;
  if (moreLoading) note.textContent = LOADING;   // the page was redrawn while a load was running: the end card still says so
  const autoLoad = async (force) => {   // the next cards load by themselves, started a few cards before the end so they are usually ready; the end card shows a loading card until they are
    if (moreLoading || (!force && Date.now() - moreTry < 20000)) return;
    moreLoading = true; moreTry = Date.now(); retry.hidden = true; note.textContent = LOADING; end.classList.add("loading");
    try {
      const r = await loadMore(store, queue, v, Date.now(), { get: (path) => engine.call("GET", path), primary: primary && primary.primary });
      moreFlash = { sig: await sig(), text: r.text }; note.textContent = r.text; runSync();
      if (r.revealed) { moreTry = 0; render(); }   // the 20 s wait is only for failed tries. The new cards appear at once, with the laptop off; the pager slides on to the first new one
      else retry.hidden = false;
    } catch { note.textContent = "Could not load more cards. Check the connection and try again."; retry.hidden = false; }
    moreLoading = false; end.classList.remove("loading");
  };
  const pull = el("div", "pull"); pull.setAttribute("role", "status"); pull.hidden = true;   // the line above the first card while you pull down
  const say = (text, busy = false) => { clearTimeout(pullTimer); pull.textContent = text; pull.hidden = !text; pull.classList.toggle("busy", busy); };
  const refresh = async () => {   // the first card stays down, with the message in the gap, until the new cards are here
    const pg = pager.__pager, started = performance.now();
    say("Refreshing\u2026", true);
    if (refreshing) return;   // pulled again while it is still loading
    refreshing = true;
    const here = () => document.querySelector(".pager") && document.querySelector(".pager").__pager;   // the page may have been redrawn since
    for (let i = 0; moreLoading && i < 75; i++) await new Promise((r) => setTimeout(r, 200));   // a load is already running: wait for it, never drop the pull
    let text = "Could not refresh. Check the connection and try again.";
    if (!moreLoading) {
      moreLoading = true;
      try {
        const now = (await readLearn()).v;   // not `v`: a load may have added cards since the page was drawn
        let stayed = null;   // a card stays only if you are on its second part or later
        const keep = async () => {
          await new Promise((r) => setTimeout(r, Math.max(0, 700 - (performance.now() - started))));   // long enough to be seen
          for (let g = here(), i = 0; g && (g.touching() || (g.index() > 0 && g.busy())) && i < 25; i++) await new Promise((r) => setTimeout(r, 200));   // let the swipe finish
          const g = here() || livePager, cur = g && g.current(), card = cur && +cur.dataset.slide > 0 ? cur : null, post = card && now.posts.find((p) => "p" + String(p.pick_id ?? p.direct_id) === card.dataset.key);
          stayed = card ? card.dataset.key : null;
          return post ? post.url : null;
        };
        const work = refreshCards(store, queue, now, Date.now(), { get: (path) => engine.call("GET", path), primary: primary && primary.primary }, keep);
        const slow = setTimeout(() => say("Still loading\u2026", true), 20000);   // still "refreshing" until it ends
        const r = await work.finally(() => clearTimeout(slow));
        runSync();
        text = r.text;
        if (r.revealed) {
          const at = here() || livePager, card = at && at.current(), moved = card && +card.dataset.slide > 0 && card.dataset.key !== stayed && now.posts.find((p) => "p" + String(p.pick_id ?? p.direct_id) === card.dataset.key);
          if (moved) {   // you started reading it just as they arrived
            const d = await store.get("ldropped");
            if (d) await store.set("ldropped", { ...d, urls: d.urls.filter((u) => u !== moved.url) });
            stayed = card.dataset.key;
          }
          moreLoading = false; refreshing = false; learnAt = stayed || "first"; moreFlash = null;   // the new set opens on its first card, unless one stays
          pullFlash = `${r.revealed} new card${r.revealed === 1 ? "" : "s"} loaded`;
          const g = here(); if (g) g.unlock();
          if (routeOf(location.hash) === "learn") await render();   // another tab is open: it must not be rebuilt under you
          if (g) g.release();
          if (pager.isConnected) say("");   // the redraw is waiting (a sheet or a finger): the new cards appear right after
          return;
        }
      } catch { /* the message below says so */ }
      moreLoading = false;
    }
    refreshing = false; say(text); pullTimer = setTimeout(() => { say(""); const g = here(); if (g && !refreshing) g.release(); }, 2000);
  };
  const end = el("div", "feedend"); end.dataset.key = "end";   // the last card: a loading card while the next cards come
  if (moreLoading) end.classList.add("loading");
  const skel = el("div", "skel"); skel.setAttribute("aria-hidden", "true"); for (let i = 0; i < 4; i++) skel.append(el("span"));
  end.append(skel);
  if (v.total > 0 && v.done >= v.total) end.append(el("p", "lead", "You have finished today's cards."));
  end.append(note, retry); feed.append(end);
  const nav = el("div", "pager-nav");   // a tap alternative to swiping: two buttons that appear only when focused (screen readers, switch and keyboard users)
  nav.append(btn("Refresh cards", refresh), btn("Previous card", () => pager.__pager && pager.__pager.go(-1)), btn("Next card", () => pager.__pager && pager.__pager.go(1)));
  pager.append(pull, feed); out.append(nav, pager);
  out.dataset.sig = JSON.stringify([v.posts, v.recalls, v.done, v.total, v.loading, v.state, note.textContent]);
  out.restore = () => { const g = pager.__pager; if (g) { if (!moreLoading) { g.release(); say(""); } fitNear(feed, g.index()); } };   // the transform and the card states come back with the nodes   // the page is shown again from the cache: put the cards back in place and fit them
  out.mount = () => {   // runs once the page is on screen: only then can the cards be measured
    const grew = learnSeen.day === v.today && v.done > learnSeen.done; learnSeen = { day: v.today, done: v.done };   // the thread twangs when it grows, and the last card of the day gets a sting
    if (grew && bar) { bar.classList.add("pluck"); bar.addEventListener("animationend", () => bar.classList.remove("pluck")); if (v.done >= v.total && window.NeedfulTheme && window.NeedfulTheme.milestone) window.NeedfulTheme.milestone(); }
    if (livePager) livePager.destroy();   // the old pager's window listener goes with it
    const pg = livePager = createPager(pager, feed, { onChange: (i) => { const c = feed.children[i]; learnAt = c ? c.dataset.key : null; fitNear(feed, i); if (learnAt === "end" || i >= feed.children.length - 3) autoLoad(false); }, onResize: () => fitNear(feed, pg ? pg.index() : 0), onPull: refresh, onLeave: () => say(""),
      onPullMove: (px, ready) => { say(px ? (ready ? "Release to refresh" : "") : ""); }, onGesture: (g) => plog.note(store, "learn swipe", `${g.from}>${g.to} ${g.ms}ms ${g.speed.toFixed(1)}px/ms`) });
    const at = [...feed.children].findIndex((c) => (learnAt === "first" ? c.classList.contains("post") && !c.classList.contains("recall") : c.dataset.key === learnAt)), endAt = feed.children.length - 1;
    if (learnAt === "end" && lastEnd !== null && endAt > lastEnd) { pg.set(lastEnd - 1); pg.go(1); }   // new cards arrived while you were on the end card: slide on to the first new one
    else if (at > 0) pg.set(at);
    lastEnd = endAt;
    fitNear(feed, pg.index());
    if (pullFlash) { say(pullFlash); pullFlash = null; pullTimer = setTimeout(() => say(""), 2500); }
    if (learnAt === "end") autoLoad(false);
    if (document.fonts && document.fonts.status !== "loaded" && document.fonts.ready) document.fonts.ready.then(() => { if (document.body.contains(feed)) fitNear(feed, pg.index(), true); });   // the font arrives late on a cold start
  };
  if (!keysBound) { bindKeys(main); closeZoom = bindZoom(main, () => window.dispatchEvent(new Event("resize"))); keysBound = true; }   // the page container that stays, not the off-screen div the page is built in
}

const table = (head, rows) => listRows(head, rows, el);

async function viewWeek(out) {
  const snap = await engine.snap("snap-week"), v = weekView(snap);
  out.append(el("h1", null, v.title || "Week"));
  if (v.state === "waiting") { out.append(el("p", null, v.message)); return; }
  if (v.summary) out.append(el("p", "lead", v.summary));
  out.append(el("p", "hint", `Updated ${ago(v.updated_at)}. You can rate the week and assign areas here; the laptop applies them.`), el("p", null, v.coverage));
  if (v.bars.length) {   // the picture first: hours done against the target, with the state in words
    const ul = el("ul", "bars"); ul.setAttribute("aria-label", "Hours done against the target for these days, by area");
    v.bars.forEach((b) => {
      const li = el("li", b.cls), lab = el("div", "bar-label"), p = el("progress");
      lab.append(el("span", null, b.label), el("span", null, `${b.done.toFixed(1)} of ${b.target.toFixed(1)} h`));
      p.max = b.target; p.value = b.done; p.setAttribute("aria-label", `${b.label}: ${b.done.toFixed(1)} of ${b.target.toFixed(1)} hours`);
      li.append(lab, p, el("div", "bar-note", b.note)); ul.append(li);
    });
    out.append(ul);
  }
  const det = fold(out, "weektable", "Details").body;   // every number stays one tap away
  det.append(table(["Area", "Done (h)", "Target for these days (h)", "Gap (h)", "Share of shortfall"], v.rows.map((r) => [r.label, r.done, r.target, r.gap, r.share])));
  det.append(el("p", "hint", "Only verified episodes count. A positive gap means behind target; a negative gap means ahead."));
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
  if (v.waiting_area) out.append(el("p", "hint", `${v.waiting_area} episode(s) need an area: assign them in Review queue.`));
  if (v.waiting_area) out.append(moreLinks(el, ["review"]));   // the link only when something is waiting there
  if (v.rate.length) {   // weekly rating: kept on this phone at once, sent to the laptop as a command
    out.append(el("h2", "fhead", "How did this week go?"));
    const rk = `wrate:${v.week}`, mine = (await store.get(rk)) || {}, WORDS = { 1: "Rough", 2: "Slow", 3: "Fine", 4: "Good", 5: "Great" }, box = el("div", "fgroup");
    v.rate.forEach((a) => {
      const cell = el("div", "fcell"), cur = mine[a.id] || a.rating, seg = el("div", "seg"), say = el("span", "hint fnote", cur ? `${cur}: ${WORDS[cur]}` : "Tap a number: 1 is rough, 5 is great");
      cell.append(el("span", "flabel", a.label)); seg.setAttribute("role", "group"); seg.setAttribute("aria-label", `Rating for ${a.label}`);
      [1, 2, 3, 4, 5].forEach((n) => { const b = btn(String(n), async () => { mine[a.id] = n; await store.set(rk, mine); await queue("week.rate", { week: v.week, area: a.id, rating: n }); syncSoon(); render(); }); b.setAttribute("aria-pressed", String(cur === n)); b.setAttribute("aria-label", `${n}: ${WORDS[n]}`); seg.append(b); });
      cell.append(seg, say); box.append(cell);
    });
    out.append(box);
  }
  const done = (await store.get("wassign")) || {}, todo = v.todo.filter((e) => !done[e.id]);
  if (todo.length) {
    out.append(el("h2", "fhead", "Which area was this?"));
    const box = el("div", "fgroup");
    todo.forEach((e) => {
      const cell = el("div", "fcell"), chips = el("div", "chips");
      cell.append(el("span", "flabel assign-text", e.text));
      v.areaOptions.forEach((a) => chips.append(btn(a.label, async () => { done[e.id] = a.id; await store.set("wassign", done); await queue("episode.assign", { episode_id: e.id, area: a.id }); syncSoon(); render(); }, "chip")));
      cell.append(chips); box.append(cell);
    });
    out.append(box);
  }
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
  const strip = el("nav", "daystrip"); strip.setAttribute("aria-label", "Pick a day");   // the days this phone holds a timeline for, oldest first
  days.slice(0, 14).reverse().forEach((d) => {
    const dt = new Date(`${d}T12:00:00`), a = el("a"); a.href = `#/timeline?date=${d}`; if (d === day) a.setAttribute("aria-current", "date");
    a.setAttribute("aria-label", dt.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric" }));
    a.append(el("span", "dow", dt.toLocaleDateString(undefined, { weekday: "short" })), el("span", "dnum", String(dt.getDate())), el("span", "nodot"));
    strip.append(a);
  });
  out.append(strip);
  const v = timelineView(await engine.snap(`snap-timeline-${day}`), day);
  if (v.state !== "ok") { out.append(el("p", null, v.message)); return; }
  out.append(el("p", "hint", `Updated ${ago(v.updated_at)}. Only the last few days are kept on the phone.`));
  const head = ["Time", "Activity", "Area", "Min", "Source", "Status"], cells = (r) => [r.time, r.activity, r.area, r.minutes, r.source, r.status];
  if (v.placed.length) out.append(table(head, v.placed.map(cells)));
  if (v.unplaced.length) { out.append(el("h2", null, "Without a clock time")); out.append(table(head, v.unplaced.map(cells))); }
}

// Folded sections: open or closed is remembered per section, because every sync redraw rebuilds the whole page.
const openState = new Map();
function fold(out, key, title) {
  const details = el("details", "fold"), body = el("div", "fold-body");
  details.open = !!openState.get(key);
  details.append(el("summary", null, title), body);
  details.addEventListener("toggle", () => openState.set(key, details.open));
  out.append(details);
  return { details, body };
}

let syncReport = null;   // what the last Sync now did, part by part; kept across redraws
async function viewStatus(out) {
  const s = statusView({ status: await engine.snap("snap-status"), commands: await outbox.states(store), lastSync: await store.get("kv:last_sync"), now: Date.now() });
  out.append(el("h1", null, "Status"));
  const conns = connectionsView({ status: await engine.snap("snap-status"), lastResult: await store.get("kv:last_sync_result"), now: Date.now() });
  out.append(el("p", conns.rows.some((x) => x.state === "warn" || x.state === "bad") ? "lead verdict warn" : "lead verdict", conns.where));   // one sentence: everything works, or the first thing that does not and how to fix it
  out.append(el("p", "hint", `${s.waiting ? `${s.waiting} action(s) waiting for the laptop` : "Nothing waiting"}, ${s.library} Learn item(s) on the laptop.`));
  out.append(btn("Sync now", async () => {   // one button: the cloud exchange, then the phone-data import and a system check on the laptop; the report says which parts finished
    const cloud = await runSync("button"); let data = null, check = null;
    if (cloud && cloud.ok) {
      const ids = [await queue("phonedata.sync", {}), await queue("status.check", {})]; await runSync("button");
      for (let n = 0; n < 9; n++) {
        const st = await outbox.states(store); data = st.find((c) => c.id === ids[0]) || null; check = st.find((c) => c.id === ids[1]) || null;
        const cv0 = connectionsView({ status: await engine.snap("snap-status"), lastResult: null, now: Date.now() });
        if ((fin(data) && fin(check)) || !cv0.laptopOnline) break;   // everything answered, or the laptop is away: no point waiting
        await new Promise((ok) => setTimeout(ok, 4000)); await runSync("button");
      }
      const st = await outbox.states(store); data = st.find((c) => c.id === ids[0]) || null; check = st.find((c) => c.id === ids[1]) || null;
    }
    const conns = connectionsView({ status: await engine.snap("snap-status"), lastResult: await store.get("kv:last_sync_result"), now: Date.now() }), cv = checkView(await engine.snap("snap-check"));
    syncReport = { at: new Date().toTimeString().slice(0, 5), rows: syncReportRows({ cloud, conns, data, check, checkSummary: cv ? cv.summary : "", checkProblems: cv ? cv.problems.length : 0 }) };
    render(); if (cloud && !cloud.ok) throw new Error(cloud.reason);
  }, null, "Syncing…"));
  if (syncReport) {
    const box = el("div", "syncreport"); box.setAttribute("role", "status"); box.append(el("p", "hint", `Last sync ${syncReport.at}: ${syncReport.rows.filter((r) => r.state === "ok").length} of ${syncReport.rows.length} parts done`));
    const ul = el("ul", "links"); syncReport.rows.forEach((r) => { const li = el("li", `link-${r.state === "ok" ? "ok" : r.state === "bad" ? "bad" : "warn"}`); li.append(el("strong", null, { ok: "DONE ", warn: "CHECK ", bad: "FAILED ", wait: "NOT DONE " }[r.state]), document.createTextNode(`${r.name}: ${r.text}`)); ul.append(li); });
    box.append(ul); out.append(box);
  }
  out.append(el("h2", null, "Connections"));
  const ul = el("ul", "links");
  conns.rows.forEach((x) => { const li = el("li", `link-${x.state}`); li.append(el("strong", null, { ok: "OK ", warn: "CHECK ", bad: "PROBLEM ", unknown: "? " }[x.state] || ""), document.createTextNode(`${x.name}: ${x.text}.${x.fix ? " " + x.fix : ""}`)); ul.append(li); });
  out.append(ul);
   // the other pages are in the More menu: no second list of links here   // the settings live on one page only
  out.append(el("p", "hint", `Needful ${RELEASE} (build ${SHELL})`));
  const cmds = await outbox.states(store);
  if (cmds.length) {
    const rb = fold(out, "recent", "Recent actions").body;
    const tab = el("table");
    cmds.filter((c) => c.type !== "phone.log").slice(0, 15).forEach((c) => { const r = el("tr"); r.append(el("td", null, { "journal.submit": "Journal", "phonedata.sync": "Phone data sync", "do.feedback": "Do answer", "learn.quiz": "Learn answer", "learn.feedback": "Learn rating", "learn.state": "Learn card", "learn.more": "More cards", "learn.recall": "Recall answer", "learn.direct": "Random card", "profile.save": "Setup change", "appclass.set": "App class", "week.rate": "Week rating", "episode.assign": "Area for an episode", "status.check": "System check" }[c.type] || MORE_LABELS[c.type] || c.type), el("td", null, outbox.explain(c))); tab.append(r); });
    const wrap = el("div", "scroll"); wrap.append(tab); rb.append(wrap);
  }
  const checkFold = fold(out, "check", "System check"), sb = checkFold.body;
  if (syncReport && syncReport.rows.some((r) => r.state === "warn")) checkFold.details.open = true;
  const cv = checkView(await engine.snap("snap-check"));
  sb.append(el("p", null, cv ? `Last check ${ago(Date.parse(cv.at), Date.now())}: ${cv.summary}` : "No check yet."));
  if (cv) { const ul = el("ul"); cv.problems.forEach((x) => ul.append(el("li", null, x))); sb.append(ul); }
  const lf = fold(out, "log", "Phone log"), lb = lf.body;
  const entries = await plog.read(store), box = el("textarea"); box.readOnly = true; box.rows = 14; box.value = plog.text(entries); box.setAttribute("aria-label", "Phone log");
  lb.append(el("p", "hint", `Everything this phone logged (${entries.length} events, oldest first; events and codes only, no journal text). Copy it and send it when something looks wrong.`));
  const wrap = el("div", "logbox"), pill = el("button", "tobottom"); pill.type = "button"; pill.hidden = true;
  pill.textContent = "\u2193"; pill.setAttribute("aria-label", "Scroll to the newest log line"); pill.title = "Newest";
  const atEnd = () => box.scrollHeight - box.scrollTop - box.clientHeight < 48;
  const toEnd = () => { box.scrollTop = box.scrollHeight; pill.hidden = true; };
  box.addEventListener("scroll", () => { pill.hidden = atEnd(); });   // appears as soon as you scroll up, like the chat's "jump to latest"
  pill.addEventListener("click", toEnd);
  wrap.append(box, pill); lb.append(wrap);
  lf.details.addEventListener("toggle", () => { if (lf.details.open) toEnd(); });   // the box has no height while the fold is shut
  setTimeout(toEnd, 150);   // opens at the newest line (the box is not on screen yet while the page is being built)
  out.mount = () => { if (lf.details.open) toEnd(); };   // shown again from the cache: a detached box forgets its scroll position
  const row = el("div", "row");
  row.append(btn("Copy log", async () => { try { await navigator.clipboard.writeText(plog.text(entries)); } catch { box.select(); } }, "alt"));
  lb.append(row);
  const full = await store.get("kv:fullsite");
  if (full) { const a = el("a", null, "Full site (needs the laptop and Tailscale)"); a.href = full; a.rel = "noopener noreferrer"; const p = el("p"); p.append(a); out.append(p); }
  out.append(btn("Set up again", async () => { if (!window.confirm("Set up this phone again? You will need the owner token and the passphrase.")) return; await store.del("kv:key"); await store.del("kv:token"); render(); }, "alt"));
}

// Which page was opened (names only, from a fixed list): one "page" line per navigation or return to the app, never per redraw.
// It decides, with a week of real use, which pages belong in the bottom bar. Shipped with the rest of the phone log; hidden on Status.
const PAGES = new Set(["do", "learn", "journal", "week", "timeline", "status", "about", "review", "privacy", "model", "appearance"]);
let lastPage = null;
function visit(force) {
  const r = routeOf(location.hash);
  if (!force && r === lastPage) return;
  lastPage = r;
  plog.note(store, "page", PAGES.has(r) ? r : "other");
}
const intro = document.getElementById("intro");   // the opening (app.css ends it by itself); a tap ends it at once and is not passed on
if (intro) { const done = () => { intro.remove(); document.documentElement.removeAttribute("data-intro"); }; intro.addEventListener("click", done); intro.addEventListener("animationend", (e) => { if (e.animationName === "intro-open") done(); }); if (!document.documentElement.hasAttribute("data-intro")) done(); }
function renderPage() { main.dataset.dirty = ""; syncSwipeAttr(); showCached(); render(); }   // a page change shows the page built last time at once, then refreshes it
main.addEventListener("input", (e) => { if (e.target.closest && e.target.closest("form, .fgroup")) main.dataset.dirty = "1"; });
main.addEventListener("click", (e) => { if (e.target.closest && e.target.closest("form .seg, form .chips, form .stepper, .fgroup .stepper")) main.dataset.dirty = "1"; });   // choices that are buttons, not inputs

// Word suggestions: learned only from your own saved journal entries, kept in this phone's storage ("kv:predict"), never queued, synced, logged or sent.
let predictModel = null, predictLoaded = false;
const predictOn = () => !window.NeedfulTheme || window.NeedfulTheme.getOpt("predict") !== "off";
const loadPredict = async () => { if (!predictLoaded) { predictLoaded = true; predictModel = (await store.get("kv:predict")) || null; } return predictModel; };
const idle = (f) => (window.requestIdleCallback ? requestIdleCallback(f, { timeout: 5000 }) : setTimeout(f, 300));
async function learnJournal() {   // idle time only: after a save and shortly after the Journal page opens
  if (!predictOn()) return;
  await loadPredict();
  const skip = (await store.get("kv:predict-skip")) || {}, entries = [], drafts = new Set();
  for (const k of await store.keys("journal:")) {
    const e = await store.get(k), d = k.slice(8);
    if (e && e.text && e.text.trim()) { entries.push([d, e.text]); if (!e.saved) drafts.add(d); }   // an unsaved edit changes the text but is not "news": it waits for the next save
  }
  for (const k of await store.keys("snap:snap-journal-")) {   // days written on the laptop come with the text too
    const d = k.slice("snap:snap-journal-".length), s = await engine.snap(`snap-journal-${d}`);
    if (s && s.payload && s.payload.text && !entries.find(([x]) => x === d)) entries.push([d, s.payload.text]);
  }
  const use = entries.filter(([d, tx]) => skip[d] !== hash(tx));   // days you cleared are not learned again until they change
  if (!use.length || (predictModel && !changed(predictModel, use, drafts))) return;
  await new Promise((r) => idle(r));
  predictModel = await rebuildChunked(use, Date.now(), (predictModel && predictModel.at) || {}, () => new Promise((r) => idle(r))); await store.set("kv:predict", predictModel);
}
const suggestField = (f) => { loadPredict(); attachSuggest(f, () => predictModel, predictOn); };
async function clearPredict() {   // forget everything learned so far; the same entries are not learned again, only new or changed ones
  const skip = {};
  for (const k of await store.keys("journal:")) { const e = await store.get(k); if (e && e.text) skip[k.slice(8)] = hash(e.text); }
  for (const k of await store.keys("snap:snap-journal-")) { const d = k.slice("snap:snap-journal-".length), sn = await engine.snap(`snap-journal-${d}`); if (sn && sn.payload && sn.payload.text && !skip[d]) skip[d] = hash(sn.payload.text); }
  predictModel = null; predictLoaded = true; await store.del("kv:predict"); await store.set("kv:predict-skip", skip);
}
const swipeOn = () => !window.NeedfulTheme || window.NeedfulTheme.getOpt("swipe") !== "off";
const syncSwipeAttr = () => document.documentElement.toggleAttribute("data-swipe", swipeOn());   // only while page swipes are on is the browser's own sideways "back" swipe turned off
syncSwipeAttr();
const order = () => [...document.querySelectorAll("#tabs a[data-tab]")].map((a) => a.dataset.tab);   // Do, Learn, Journal, then the More menu in its own order: a swipe walks the whole list
attachSwipeNav(document, (dir) => {   // dir -1: the page follows the finger to the right = the previous page; 1 = the next
  if (swipeHook && swipeHook(dir) !== false) return;   // a page with its own steps (Setup) moves a step first; at its first or last step the swipe goes on to the neighbouring page
  const next = pageAfter(order(), routeOf(location.hash), dir);
  if (next) location.hash = "#/" + next;
}, () => swipeOn() && !document.documentElement.classList.contains("reading"), { move: (dx, dy, x0, y0) => window.NeedfulTheme && window.NeedfulTheme.fx && window.NeedfulTheme.fx.drag(x0, dx, dy, false, y0), end: () => window.NeedfulTheme && window.NeedfulTheme.fx && window.NeedfulTheme.fx.drag(0, 0, 0, true) });
const wide = matchMedia("(min-width: 1000px)");   // at this width the More items sit in the left rail: always open
const keepMoreOpen = () => { if (wide.matches) document.getElementById("more").open = true; };
wide.addEventListener("change", keepMoreOpen); keepMoreOpen();
// The tab you are already on, tapped again: just go back to its top (Learn: the first card). Nothing is reloaded.
document.getElementById("tabs").addEventListener("click", (e) => {
  const a = e.target.closest && e.target.closest("a[data-tab]");
  if (!a || a.getAttribute("href") !== (location.hash || "#/do")) return;
  e.preventDefault();
  window.scrollTo({ top: 0, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  const pager = document.querySelector(".pager"), g = pager && pager.__pager;
  if (g) { learnAt = null; g.set(0); fitNear(pager.querySelector(".track"), 0); }
});   // switching to another tab opens it at its top; Learn alone keeps the card you were reading
addEventListener("hashchange", () => { if (closeZoom) closeZoom(); if (!wide.matches) document.getElementById("more").open = false; visit(false); renderPage(); });   // a sync redraw must not shut the menu
document.addEventListener("click", (e) => { const m = document.getElementById("more"); if (!wide.matches && m && m.open && (!m.contains(e.target) || e.target.closest(".menu a"))) m.open = false; });   // outside, or any item (even the current page)
document.addEventListener("keydown", (e) => { const m = document.getElementById("more"); if (e.key === "Escape" && m && m.open) { m.open = false; m.querySelector("summary").focus(); } });
addEventListener("online", () => { plog.note(store, "connection", "online"); runSync("online"); });
addEventListener("offline", () => plog.note(store, "connection", "offline"));
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") { visit(true); runSync("opened"); } });
let lastTimer = 0;
setInterval(() => { if (document.visibilityState !== "visible") return; const now = Date.now(); if (now < burstUntil || now - lastTimer >= 15000) { lastTimer = now; runSync("timer"); } }, 5000);   // every 15 s, every 5 s for a minute after an action
addEventListener("error", (e) => plog.note(store, "script error", plog.where(e.error && e.error.name, e.filename, e.lineno)));
addEventListener("unhandledrejection", (e) => plog.note(store, "script error", plog.where(e.reason && e.reason.name, "promise", 0)));
try { if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js"); } catch { /* no offline start */ }
try { if (navigator.storage && navigator.storage.persist) navigator.storage.persist(); } catch { /* ignore */ }
plog.note(store, "app opened", (navigator.onLine ? "online" : "offline") + " shell=" + SHELL + " release=" + RELEASE);
if (!location.hash && window.NeedfulTheme && window.NeedfulTheme.getOpt("start") !== "do") location.hash = "#/" + window.NeedfulTheme.getOpt("start");   // the page you chose to open the app on (hashchange draws it)
visit(true);
render().then(() => runSync("start"));
