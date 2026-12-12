// Learn feed renderer. ONE module draws the feed from the post JSON (see content/learn.py::posts), on the laptop page
// and in the phone app (a byte-identical copy lives in cloud/app/lib/feed.js; a test keeps them equal). It never talks to a server:
// every answer goes through the `actions` object the page gives it ({quiz, feedback, state, refresh}). No framework, no build step. Everything is set with textContent only,
// because the text comes from the web (no HTML is ever parsed from it). Native CSS scroll-snap does the swiping; this file only draws, handles keys and answers.

export const SLOT_CLASS = { 1: "slot-gap", 2: "slot-own", 3: "slot-out" };

// First post that is not done or skipped: later posts wait until it is (the gate). -1 when everything is done.
export function firstOpen(posts) {
  return posts.findIndex((p) => p.state === "open");
}
export function isLocked(posts, i) {
  const f = firstOpen(posts);
  return f !== -1 && i > f;
}
export function progressText(done, total) {
  return total ? `${done} of ${total} done today` : "";
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

function slideEl(sl, post, actions) {
  const s = el("section", `slide slide-${sl.type}`);
  s.setAttribute("tabindex", "0");
  if (sl.type === "text") {
    s.append(el("h3", null, sl.title || ""), el("p", "body", sl.body || ""));
  } else if (sl.type === "fact") {
    s.append(el("p", "fact-claim", sl.claim), el("p", "body", sl.line));
  } else if (sl.type === "do") {
    s.append(el("p", "do-label", "Try this"), el("p", "body", sl.line));
  } else if (sl.type === "quiz") {
    s.append(quizBody(sl, post, actions));
  }
  return s;
}

const RESULTS = new Map();   // pick_id -> what the reader just saw, so the answer stays on screen after the cards are redrawn

function quizBody(sl, post, actions) {
  const box = el("div", "quiz");
  if (!sl.question) {
    const seen = RESULTS.get(post.pick_id);
    box.append(el("p", "body", seen ? (seen.correct ? "Correct. " : "Not quite. ") + (seen.explanation || "") : sl.answered ? "Answered." : "No question for this one."));
    if (!sl.answered) box.append(button("Mark done", () => actions.state(post, "done").then(actions.refresh)));
    return box;
  }
  box.append(el("h3", null, sl.question.q));
  const result = el("p", "quiz-result");
  result.setAttribute("aria-live", "polite");
  const list = el("div", "options");
  sl.question.options.forEach((o) => {
    const b = button(o.text, async () => {
      list.querySelectorAll("button").forEach((x) => (x.disabled = true));
      const res = await actions.quiz(post, sl.question, o.i);
      RESULTS.set(post.pick_id, { correct: res.correct, explanation: res.explanation || "" });
      b.classList.add(res.correct ? "right" : "wrong");
      result.textContent = (res.correct ? "Correct. " : "Not quite. ") + (res.explanation || "");
      actions.refresh();
    });
    b.className = "option";
    list.append(b);
  });
  box.append(list, result);
  return box;
}

function button(label, fn) {
  const b = el("button", "alt", label);
  b.type = "button";
  b.addEventListener("click", () => fn().catch(() => {}));
  return b;
}

function postEl(post, posts, i, actions) {
  const a = el("article", `post ${SLOT_CLASS[post.slot] || ""} state-${post.state}`);
  a.dataset.index = String(i);
  const locked = isLocked(posts, i);
  if (locked) a.classList.add("locked");
  a.append(el("p", "post-slot", post.slot_label));  // the reason is always text, colour only reinforces it
  const bar = el("div", "segments");
  post.slides.forEach(() => bar.append(el("span", "seg")));
  a.append(bar);
  const head = el("header", "post-head");
  head.append(el("h2", null, post.title));
  const meta = [post.publisher, post.published].filter(Boolean).join(", ");
  head.append(el("p", "hint", meta));
  a.append(head);
  const track = el("div", "slides");
  post.slides.forEach((sl) => track.append(slideEl(sl, post, actions)));
  a.append(track);
  const segs = bar.children;
  const mark = () => {
    const w = track.clientWidth || 1, idx = Math.round(track.scrollLeft / w);
    [...segs].forEach((s, k) => s.classList.toggle("on", k <= idx));
  };
  track.addEventListener("scroll", mark, { passive: true });
  mark();
  if (post.slides.length > 1) a.append(el("p", "hint", "Swipe or use the arrow keys for the next part."));
  const foot = el("footer", "post-foot");
  const link = el("a", null, "Read the original");
  link.href = post.url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  foot.append(link);
  foot.append(el("span", "badge", post.badge === "primary" ? "from the source itself" : "not checkable"));
  if (post.trust) {   // what was checked, in plain words; never a verdict that the article is true
    const t = post.trust, c = t.claims, d = el("details", "trust");
    const decided = c.good + c.bad;
    const line = !c.claims.length ? "Claims: none recorded for this article"
      : !decided ? "Claims: " + c.claims.length + " recorded, none checked against a source yet"
      : "Matched the source the article cites: " + c.good + " of " + decided + " claim" + (decided !== 1 ? "s" : "");
    d.append(el("summary", null, line));
    const names = { confirmed: "the cited source says the same", not_found: "not found at the cited source",
      inconclusive: "the figure is on the cited page but not next to this statement (not counted)",
      link_not_on_page: "the cited link is not in the article itself (not counted)",
      also_reported: "another outlet's digest has the figure (not counted: no cited source)",
      unreachable: "the page could not be read yet", unreadable: "the page had no readable text", unchecked: "not checked yet" };
    const cl = el("ul", "hint");
    c.claims.forEach((x) => cl.append(el("li", null, x.text + " (" + names[x.status] + (x.evidence && x.status !== "unchecked" ? ": " + x.evidence : "") + ")")));
    d.append(cl);
    const ul = el("ul", "hint");
    t.labels.forEach((r) => ul.append(el("li", null, r)));
    d.append(ul);
    d.append(el("p", "hint", "Confirmed means a source says the same thing; it does not prove the source is right."));
    foot.append(d);
  }
  if (post.digest) foot.append(el("span", "hint", "digest by Needful (AI)"));
  const fb = el("div", "row");
  ["helped", "meh", "no"].forEach((v) => {
    const b = button(v[0].toUpperCase() + v.slice(1), () => actions.feedback(post, v).then(() => {
      fb.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    }));
    b.setAttribute("aria-pressed", String(post.helped === v));
    fb.append(b);
  });
  foot.append(fb);
  if (post.state === "open") foot.append(button("Skip", () => actions.state(post, "skipped").then(actions.refresh)));
  if (post.state === "skipped") foot.append(el("span", "hint", "Skipped"));
  a.append(foot);
  if (locked) a.append(el("p", "lock-note", "Answer the question above, or skip it, to open this one."));
  return a;
}

// Draws the posts into `feed` (replacing what is there) and keeps the reader's place.
export function drawFeed(feed, posts, actions) {
  const keep = document.activeElement && document.activeElement.closest ? document.activeElement.closest(".post") : null;
  const keepIndex = keep ? keep.dataset.index : null;
  feed.replaceChildren(...posts.map((p, i) => postEl(p, posts, i, actions)));
  if (keepIndex !== null) { const t = feed.querySelector(`.post[data-index="${keepIndex}"]`); if (t) t.scrollIntoView({ block: "nearest" }); }
}

// Arrow keys move between cards and slides, "q" jumps to the first answer option.
export function bindKeys(feed) {
  document.addEventListener("keydown", (e) => {
    if (e.target && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
    const posts = [...feed.querySelectorAll(".post:not(.locked)")];
    const cur = e.target.closest ? e.target.closest(".post") : null;
    const at = Math.max(0, posts.indexOf(cur));
    if (e.key === "ArrowDown" && posts[at + 1]) { posts[at + 1].scrollIntoView({ block: "start" }); e.preventDefault(); }
    else if (e.key === "ArrowUp" && posts[at - 1]) { posts[at - 1].scrollIntoView({ block: "start" }); e.preventDefault(); }
    else if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      const t = (cur || posts[0]).querySelector(".slides");
      if (t) { t.scrollBy({ left: (e.key === "ArrowRight" ? 1 : -1) * t.clientWidth, behavior: "smooth" }); e.preventDefault(); }
    } else if (e.key.toLowerCase() === "q") {
      const o = (cur || posts[0]).querySelector(".option"); if (o) { o.focus(); e.preventDefault(); }
    }
  });
}
