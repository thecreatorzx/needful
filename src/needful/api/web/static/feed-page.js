// The laptop's Learn page: gets the posts from this app and sends every answer back to it. The drawing is feed.js (shared with the phone).
import { bindKeys, bindSwipeGuard, drawFeed, drawRecalls, firstOpen, progressText } from "./feed.js";

async function send(url, fields) {
  const body = new URLSearchParams(fields);
  const r = await fetch(url, { method: "POST", body, headers: { "X-Requested-With": "fetch" } });
  if (!r.ok) throw new Error("request failed");
  return r.json();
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
  let first = true;
  async function refresh() {
    const data = await (await fetch("/learn/feed.json")).json();
    drawFeed(feed, data.posts, actions);
    const box = document.getElementById("recalls");
    if (box && first) { drawRecalls(box, data.recalls, actions); first = false; }   // once: a redraw would draw a different question
    prog.textContent = progressText(data.done, data.total);
    const line = document.getElementById("dayline");   // the day line under the title
    if (line) { line.hidden = !data.total; line.max = data.total || 1; line.value = data.done || 0; line.setAttribute("aria-label", prog.textContent); }
    const fin = document.getElementById("finished"); if (fin) fin.hidden = firstOpen(data.posts) !== -1 || !data.total;   // the closing line shows once every card is answered
  }
  // Endless: when the end of the list comes near, the next cards load by themselves; the end shows a loading card until they are there.
  let loading = false, lastTry = 0;
  async function autoLoad(force) {
    if (loading || (!force && Date.now() - lastTry < 20000)) return;
    loading = true; lastTry = Date.now(); retry.hidden = true; note.textContent = "Loading more cards\u2026"; end.classList.add("loading");
    try {
      const r = await send("/learn/more", {});
      await refresh();
      note.textContent = r.added ? `Showing ${r.added} more card${r.added === 1 ? "" : "s"}` : "No more cards are ready. New ones are prepared when the laptop next syncs.";
      retry.hidden = !!r.added;
    } catch (e) { note.textContent = "Could not load more cards. Try again."; retry.hidden = false; }
    loading = false; end.classList.remove("loading");
  }
  retry.addEventListener("click", () => autoLoad(true));
  if ("IntersectionObserver" in window) new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) autoLoad(false); }, { rootMargin: "0px 0px 600px 0px" }).observe(end);
  await refresh();
  bindKeys(feed);
  bindSwipeGuard();
}

main();
