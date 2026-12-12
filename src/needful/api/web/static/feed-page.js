// The laptop's Learn page: gets the posts from this app and sends every answer back to it. The drawing is feed.js (shared with the phone).
import { bindKeys, drawFeed, firstOpen, progressText } from "./feed.js";

async function send(url, fields) {
  const body = new URLSearchParams(fields);
  const r = await fetch(url, { method: "POST", body, headers: { "X-Requested-With": "fetch" } });
  if (!r.ok) throw new Error("request failed");
  return r.json();
}

async function main() {
  const feed = document.getElementById("feed");
  if (!feed) return;
  const prog = document.getElementById("progress"), more = document.getElementById("more");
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
  };
  async function refresh() {
    const data = await (await fetch("/learn/feed.json")).json();
    drawFeed(feed, data.posts, actions);
    prog.textContent = progressText(data.done, data.total);
    more.hidden = firstOpen(data.posts) !== -1;
  }
  await refresh();
  bindKeys(feed);
}

main();
