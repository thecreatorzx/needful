// The laptop's Learn page: gets the posts from this app and sends every answer back to it. The drawing is feed.js (shared with the phone).
import { bindKeys, bindSwipeGuard, bindZoom, drawFeed, drawRecalls, firstOpen, progressText } from "./feed.js";

async function send(url, fields) {
  const body = new URLSearchParams(fields);
  const r = await fetch(url, { method: "POST", body, headers: { "X-Requested-With": "fetch" } });
  if (!r.ok) throw new Error("request failed");
  return r.json();
}

// Pull down at the top (touch), or scroll up once more there (mouse wheel, trackpad). Scrolling that merely ARRIVES at the top
// never counts: the wheel must start again, after a pause, while already there.
function atTop() {
  // Snap view rests on the first card, a little below the page's own top: that is the top too
  if (document.querySelector("dialog[open]") || document.documentElement.classList.contains("reading")) return false;
  const first =
    document.getElementById("feed").dataset.view === "snap" &&
    document.querySelector("#recalls:not([hidden]), #feed .post");
  const rest = first
    ? first.getBoundingClientRect().top +
      window.scrollY -
      (parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0)
    : 0;
  return window.scrollY <= Math.max(0, rest) + 2;
}
function bindPull(say, renew, busy) {
  const TOUCH = 70,
    WHEEL = 60;
  let y0 = null,
    x0 = 0,
    ready = false,
    showed = false;
  let rested = atTop(),
    moved = -1e9; // updated by scroll events, so a wheel notch that itself reaches the top does not count
  addEventListener(
    "scroll",
    () => {
      rested = atTop();
      moved = performance.now();
    },
    { passive: true },
  );
  addEventListener(
    "touchstart",
    (e) => {
      y0 = e.touches.length === 1 && !busy() && atTop() ? e.touches[0].clientY : null;
      x0 = e.touches[0].clientX;
      ready = false;
    },
    { passive: true },
  );
  addEventListener(
    "touchmove",
    (e) => {
      if (y0 === null) return;
      const dy = e.touches[0].clientY - y0;
      if (dy < 8 || dy < Math.abs(e.touches[0].clientX - x0)) {
        if (showed) say("");
        showed = ready = false;
        return;
      }
      ready = dy > TOUCH;
      showed = true;
      say(ready ? "Release to refresh" : "Pull down to refresh", 0, false, Math.min(120, Math.round(dy * 0.7)));
    },
    { passive: true },
  );
  addEventListener(
    "touchend",
    () => {
      if (y0 === null) return;
      y0 = null;
      if (ready) renew();
      else if (showed) say("");
      showed = ready = false;
    },
    { passive: true },
  );
  addEventListener(
    "touchcancel",
    () => {
      y0 = null;
      if (showed) say("");
      showed = ready = false;
    },
    { passive: true },
  );
  let sum = 0,
    last = -1e9,
    armed = false;
  addEventListener(
    "wheel",
    (e) => {
      const now = performance.now(),
        fresh = now - last > 150;
      last = now;
      if (fresh) {
        sum = 0;
        armed = rested && atTop() && now - moved > 300 && !busy();
      }
      if (!armed || e.deltaY >= 0 || e.ctrlKey || !atTop()) return;
      sum -= e.deltaMode === 1 ? e.deltaY * 33 : e.deltaY;
      if (sum < WHEEL) return;
      armed = false;
      renew();
    },
    { passive: true },
  );
}

async function main() {
  const feed = document.getElementById("feed");
  if (!feed) return;
  const prog = document.getElementById("progress"),
    end = document.getElementById("feedend"),
    note = document.getElementById("loadnote"),
    retry = document.getElementById("retry");
  const snap = document.getElementById("v-snap"),
    flow = document.getElementById("v-flow");
  let view = null;
  try {
    view = localStorage.getItem("needful.feedView");
  } catch (e) {
    /* private mode */
  }
  if (view !== "snap" && view !== "flow") view = matchMedia("(max-width: 700px)").matches ? "snap" : "flow";
  const setView = (v) => {
    view = v;
    feed.dataset.view = v;
    snap.setAttribute("aria-pressed", String(v === "snap"));
    flow.setAttribute("aria-pressed", String(v === "flow"));
    try {
      localStorage.setItem("needful.feedView", v);
    } catch (e) {
      /* ignore */
    }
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
  let first = true,
    shown = [];
  // Cards a refresh took off this page. Kept in this browser only: nothing is marked skipped, and the phone is not affected.
  let dropped = [];
  try {
    dropped = JSON.parse(localStorage.getItem("needful.dropped")) || [];
  } catch (e) {
    /* private mode */
  }
  async function refresh() {
    const data = await (await fetch("/learn/feed.json")).json();
    const away = new Set(dropped),
      posts = data.posts.filter((p) => !away.has(p.pick_id));
    const done = posts.filter((p) => p.state === "done" || p.state === "skipped").length,
      total = posts.length;
    shown = posts.map((p) => p.pick_id);
    drawFeed(feed, posts, actions);
    const box = document.getElementById("recalls");
    if (box && first) {
      drawRecalls(box, data.recalls, actions);
      first = false;
    } // once: a redraw would draw a different question
    prog.textContent = progressText(done, total);
    const line = document.getElementById("dayline"); // the day line under the title
    if (line) {
      line.hidden = !total;
      line.max = total || 1;
      line.value = done;
      line.setAttribute("aria-label", prog.textContent);
    }
    const fin = document.getElementById("finished");
    if (fin) fin.hidden = firstOpen(posts) !== -1 || !total; // the closing line shows once every card is answered
  }
  // Endless: when the end of the list comes near, the next cards load by themselves; the end shows a loading card until they are there.
  let loading = false,
    lastTry = 0;
  async function autoLoad(force) {
    if (loading || (!force && Date.now() - lastTry < 20000)) return;
    loading = true;
    lastTry = Date.now();
    retry.hidden = true;
    note.textContent = "Loading more cards\u2026";
    end.classList.add("loading");
    try {
      const r = await send("/learn/more", {});
      await refresh();
      if (r.added) lastTry = 0; // the 20 s wait is only for tries that brought nothing
      note.textContent = r.added
        ? `Showing ${r.added} more card${r.added === 1 ? "" : "s"}`
        : "No more cards are ready. New ones are prepared when the laptop next syncs.";
      retry.hidden = !!r.added;
    } catch (e) {
      note.textContent = "Could not load more cards. Try again.";
      retry.hidden = false;
    }
    loading = false;
    end.classList.remove("loading");
  }
  retry.addEventListener("click", () => autoLoad(true));
  // Refresh: bring the next cards, THEN take the old ones off. With nothing new the old cards stay.
  const pill = document.getElementById("pull");
  let pillTimer = 0;
  const say = (text, ms, busy, height) => {
    // height: how far the cards are pushed down while the finger pulls
    clearTimeout(pillTimer);
    pill.textContent = text;
    pill.hidden = !text && !height;
    pill.classList.toggle("busy", !!busy);
    pill.style.height = height ? `${height}px` : "";
    if (ms) pillTimer = setTimeout(() => say(""), ms);
  };
  const reading = () => {
    // the card in view, if you are on its second part or later; else null
    const seen = (c) => {
      const r = c.getBoundingClientRect();
      return Math.max(0, Math.min(r.bottom, innerHeight) - Math.max(r.top, 0));
    };
    const card = [...feed.querySelectorAll(".post")].sort((x, y) => seen(y) - seen(x))[0]; // the one filling most of the screen
    return card && +card.dataset.slide > 0 ? card : null;
  };
  const show = () => pill.scrollIntoView({ block: "start" }); // Snap view rests below the page top: bring the gap into sight
  let renewing = false;
  async function renew() {
    if (renewing) return;
    renewing = true;
    pill.classList.remove("float");
    say("Refreshing\u2026", 0, true);
    show();
    let away = false,
      added = false;
    for (let i = 0; loading && i < 75; i++) await new Promise((r) => setTimeout(r, 200)); // a load is already running: wait for it, never drop the pull
    let text = "Could not refresh. Try again.";
    if (!loading) {
      loading = true;
      try {
        const old = shown,
          began = performance.now(),
          r = await send("/learn/more", {});
        await new Promise((done) => setTimeout(done, Math.max(0, 700 - (performance.now() - began)))); // long enough to be seen
        text = "No new cards are ready yet.";
        if (r.added) {
          const card = reading(),
            stay = card ? old[+card.dataset.index] : null,
            slide = card ? +card.dataset.slide : 0;
          dropped = [...dropped, ...old.filter((id) => id !== stay)].slice(-2000);
          try {
            localStorage.setItem("needful.dropped", JSON.stringify(dropped));
          } catch (e) {
            /* kept until the page closes */
          }
          await refresh();
          note.textContent = "";
          retry.hidden = true;
          const same = stay !== null && feed.querySelector(`.post[data-index="${shown.indexOf(stay)}"]`);
          if (same) {
            away = shown.indexOf(stay) > 0;
            same.scrollIntoView({ block: "start" });
            const t = same.querySelector(".slides");
            t.scrollLeft = slide * t.clientWidth;
          }
          added = true;
          text = `${r.added} new card${r.added === 1 ? "" : "s"} loaded`;
        }
      } catch (e) {
        /* the message says so */
      }
      loading = false;
    }
    pill.classList.toggle("float", away || (!added && !atTop())); // replaced: go to the first new card
    say(text, 2500);
    if (!pill.classList.contains("float")) show();
    renewing = false;
  }
  document.getElementById("refresh").addEventListener("click", renew);
  bindPull(say, renew, () => renewing);
  await refresh();
  // Back on Learn from another tab: the card you were reading. (Tapping Learn while on it goes to the top, which forgets it.)
  try {
    const saved = JSON.parse(sessionStorage.getItem("needful.at") || "null"); // {id, top}: that card, where it was on the screen
    const at = saved ? shown.indexOf(saved.id) : -1,
      card = at >= 0 && feed.querySelector(`.post[data-index="${at}"]`);
    if (card) window.scrollBy(0, card.getBoundingClientRect().top - saved.top);
    const keep = () => {
      const c =
        window.scrollY > 0 && [...feed.querySelectorAll(".post")].find((p) => p.getBoundingClientRect().bottom > 0);
      if (c)
        sessionStorage.setItem(
          "needful.at",
          JSON.stringify({ id: shown[+c.dataset.index], top: Math.round(c.getBoundingClientRect().top) }),
        );
      else sessionStorage.removeItem("needful.at");
    };
    let timer = 0;
    addEventListener(
      "scroll",
      () => {
        clearTimeout(timer);
        timer = setTimeout(keep, 150);
      },
      { passive: true },
    );
    addEventListener("pagehide", keep);
  } catch (e) {
    /* private mode */
  }
  // only now: before the cards are drawn the end is on screen, and watching it then would load more on every visit
  if ("IntersectionObserver" in window)
    new IntersectionObserver(
      (es) => {
        if (es.some((e) => e.isIntersecting)) autoLoad(false);
      },
      { rootMargin: "0px 0px 600px 0px" },
    ).observe(end);
  bindKeys(feed);
  bindZoom(feed);
  bindSwipeGuard();
}

main();
