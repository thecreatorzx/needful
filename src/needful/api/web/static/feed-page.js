// The laptop's Learn page: gets the posts from this app and sends every answer back to it. The drawing is feed.js (shared with the phone).
import { bindKeys, bindSwipeGuard, drawFeed, drawRecalls, firstOpen, progressText } from "./feed.js";

async function send(url, fields) {
  const body = new URLSearchParams(fields);
  const r = await fetch(url, { method: "POST", body, headers: { "X-Requested-With": "fetch" } });
  if (!r.ok) throw new Error("request failed");
  return r.json();
}

// Pull down at the top (touch), or scroll up once more there (mouse wheel, trackpad). Scrolling that merely ARRIVES at the top
// never counts: the wheel must start again, after a pause, while already there.
function bindPull(say, renew) {
  const TOUCH = 60, WHEEL = 60;
  const atTop = () => {   // Snap view rests on the first card, a little below the page's own top: that is the top too
    if (document.querySelector("dialog[open]")) return false;
    const first = document.getElementById("feed").dataset.view === "snap" && document.querySelector("#recalls:not([hidden]), #feed .post");
    const rest = first ? first.getBoundingClientRect().top + window.scrollY - (parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0) : 0;
    return window.scrollY <= Math.max(0, rest) + 2;
  };
  let y0 = null, x0 = 0, ready = false;
  addEventListener("touchstart", (e) => { y0 = e.touches.length === 1 && atTop() ? e.touches[0].clientY : null; x0 = e.touches[0].clientX; ready = false; }, { passive: true });
  addEventListener("touchmove", (e) => {
    if (y0 === null) return;
    const dy = e.touches[0].clientY - y0;
    if (dy < 8 || dy < Math.abs(e.touches[0].clientX - x0)) { if (ready) say(""); ready = false; return; }
    ready = dy > TOUCH; say(ready ? "Release to refresh" : "");
  }, { passive: true });
  addEventListener("touchend", () => { if (y0 === null) return; y0 = null; if (ready) renew(); else say(""); ready = false; }, { passive: true });
  addEventListener("touchcancel", () => { y0 = null; ready = false; say(""); }, { passive: true });
  let sum = 0, last = -1e9, armed = false;
  addEventListener("wheel", (e) => {
    const now = performance.now(), fresh = now - last > 300;
    last = now;
    if (fresh) { sum = 0; armed = atTop(); }
    if (!armed || e.deltaY >= 0 || e.ctrlKey || !atTop()) return;
    sum -= e.deltaMode === 1 ? e.deltaY * 33 : e.deltaY;
    if (sum < WHEEL) return;
    armed = false; renew();
  }, { passive: true });
}

async function main() {
  const feed = document.getElementById("feed");
  if (!feed) return;
  const prog = document.getElementById("progress"), end = document.getElementById("feedend"), note = document.getElementById("loadnote"), retry = document.getElementById("retry");
  const snap = document.getElementById("v-snap"), flow = document.getElementById("v-flow");
  let view = null;
  try { view = localStorage.getItem("needful.feedView"); } catch (e) { /* private mode */ }
  if (view !== "snap" && view !== "flow") view = matchMedia("(max-width: 700px)").matches ? "snap" : "flow";
  const setView = (v) => {
    view = v;
    feed.dataset.view = v;
    snap.setAttribute("aria-pressed", String(v === "snap"));
    flow.setAttribute("aria-pressed", String(v === "flow"));
    try { localStorage.setItem("needful.feedView", v); } catch (e) { /* ignore */ }
  };
  snap.addEventListener("click", () => setView("snap"));
  flow.addEventListener("click", () => setView("flow"));
  setView(view);

  const actions = {
    quiz: (post, q, chosen) => send("/learn/quiz", { pick_id: post.pick_id, question_id: q.id, chosen }),
    feedback: (post, answer) => send("/learn/feedback", { pick_id: post.pick_id, answer }),
    state: (post, state) => send("/learn/state", { pick_id: post.pick_id, state }),
    refresh: () => refresh(),
    recall: (item, q, chosen) => send("/learn/recall", { recall_id: item.recall_id, question_id: q.id, chosen }),
  };
  let first = true, shown = [];
  // Cards a refresh took off this page. Kept in this browser only: nothing is marked skipped, and the phone is not affected.
  let dropped = [];
  try { dropped = JSON.parse(localStorage.getItem("needful.dropped")) || []; } catch (e) { /* private mode */ }
  async function refresh() {
    const data = await (await fetch("/learn/feed.json")).json();
    const away = new Set(dropped), posts = data.posts.filter((p) => !away.has(p.pick_id));
    const done = posts.filter((p) => p.state === "done" || p.state === "skipped").length, total = posts.length;
    shown = posts.map((p) => p.pick_id);
    drawFeed(feed, posts, actions);
    const box = document.getElementById("recalls");
    if (box && first) { drawRecalls(box, data.recalls, actions); first = false; }   // once: a redraw would draw a different question
    prog.textContent = progressText(done, total);
    const line = document.getElementById("dayline");   // the day line under the title
    if (line) { line.hidden = !total; line.max = total || 1; line.value = done; line.setAttribute("aria-label", prog.textContent); }
    const fin = document.getElementById("finished"); if (fin) fin.hidden = firstOpen(posts) !== -1 || !total;   // the closing line shows once every card is answered
  }
  // Endless: when the end of the list comes near, the next cards load by themselves; the end shows a loading card until they are there.
  let loading = false, lastTry = 0;
  async function autoLoad(force) {
    if (loading || (!force && Date.now() - lastTry < 20000)) return;
    loading = true; lastTry = Date.now(); retry.hidden = true; note.textContent = "Loading more cards\u2026"; end.classList.add("loading");
    try {
      const r = await send("/learn/more", {});
      await refresh();
      if (r.added) lastTry = 0;   // the 20 s wait is only for tries that brought nothing
      note.textContent = r.added ? `Showing ${r.added} more card${r.added === 1 ? "" : "s"}` : "No more cards are ready. New ones are prepared when the laptop next syncs.";
      retry.hidden = !!r.added;
    } catch (e) { note.textContent = "Could not load more cards. Try again."; retry.hidden = false; }
    loading = false; end.classList.remove("loading");
  }
  retry.addEventListener("click", () => autoLoad(true));
  // Refresh: bring the next cards, THEN take the old ones off. With nothing new the old cards stay.
  const pill = document.getElementById("pull");
  let pillTimer = 0;
  const say = (text, ms, busy) => { clearTimeout(pillTimer); pill.textContent = text; pill.hidden = !text; pill.classList.toggle("busy", !!busy); if (ms) pillTimer = setTimeout(() => say(""), ms); };
  async function renew() {
    if (loading) return;
    loading = true; say("Refreshing\u2026", 0, true);
    try {
      const old = shown, r = await send("/learn/more", {});
      if (r.added) {
        dropped = [...dropped, ...old].slice(-2000);
        try { localStorage.setItem("needful.dropped", JSON.stringify(dropped)); } catch (e) { /* kept until the page closes */ }
        await refresh();
        window.scrollTo(0, 0);
        note.textContent = ""; retry.hidden = true; say("");
      } else say("No new cards are ready yet.", 3000);
    } catch (e) { say("Could not refresh. Try again.", 3000); }
    loading = false;
  }
  document.getElementById("refresh").addEventListener("click", renew);
  bindPull(say, renew);
  await refresh();
  // only now: before the cards are drawn the end is on screen, and watching it then would load more on every visit
  if ("IntersectionObserver" in window) new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) autoLoad(false); }, { rootMargin: "0px 0px 600px 0px" }).observe(end);
  bindKeys(feed);
  bindSwipeGuard();
}

main();
