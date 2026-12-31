// Learn feed renderer. ONE module draws the feed from the post JSON (see content/learn.py::posts), on the laptop page
// and in the phone app (a byte-identical copy lives in cloud/app/lib/feed.js; a test keeps them equal). It never talks to a server:
// every answer goes through the `actions` object the page gives it ({quiz, feedback, state, recall, refresh}). No framework, no build step. Everything is set with textContent only,
// because the text comes from the web (no HTML is ever parsed from it). Native CSS scroll-snap does the swiping; this file only draws, handles keys and answers.

export const SLOT_CLASS = { 1: "slot-gap", 2: "slot-own", 3: "slot-out" };

// First post that is not done or skipped (-1 when everything is done). Used for "you have finished today's cards"; no card waits for another: read them in any order.
export function firstOpen(posts) {
  return posts.findIndex((p) => p.state === "open");
}
export function progressText(done, total) {
  return total ? `${done} of ${total} done today` : "";
}

export const safeHref = (u) => {
  try {
    return ["http:", "https:"].includes(new URL(u).protocol);
  } catch (e) {
    return false;
  }
};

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

const RESULTS = new Map(); // pick_id -> what the reader just saw, so the answer stays on screen after the cards are redrawn

function quizBody(sl, post, actions) {
  const box = el("div", "quiz");
  if (!sl.question) {
    const seen = RESULTS.get(post.pick_id ?? post.direct_id);
    box.append(
      el(
        "p",
        "body",
        seen
          ? (seen.correct ? "Correct. " : "Not quite. ") + (seen.explanation || "")
          : sl.answered
            ? "Answered."
            : "No question for this one.",
      ),
    );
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
      b.classList.add("picked"); // shown at once; right/wrong colours follow when the answer is saved
      const res = await actions.quiz(post, sl.question, o.i);
      RESULTS.set(post.pick_id ?? post.direct_id, { correct: res.correct, explanation: res.explanation || "" });
      b.classList.add(res.correct ? "right" : "wrong");
      result.textContent = (res.correct ? "Correct. " : "Not quite. ") + (res.explanation || "");
      const card = box.closest ? box.closest(".post") : null,
        pager = card && card.parentElement; // the explanation takes room: fit the card again at once (the redraw comes after)
      if (pager) fitCards(pager, [card], true);
      actions.refresh();
    });
    b.className = "option";
    list.append(b);
  });
  box.append(list, result);
  return box;
}

// What a finished press looks and feels like: a haptic and sound (ok or fail) and a green or red ring for a moment. Shared by every button on the phone.
export function settle(b, good) {
  const T = typeof window !== "undefined" ? window.NeedfulTheme : null;
  if (T && T.haptic) T.haptic(good ? "ok" : "fail");
  const cls = good ? "ok" : "fail";
  b.classList.add(cls);
  setTimeout(() => b.classList.remove(cls), 900);
}
function button(label, fn) {
  const b = el("button", "alt", label);
  b.type = "button";
  b.addEventListener("click", () => {
    // looks pressed at once; if the saving behind it takes a moment it says so and shows a spinner
    if (b.classList.contains("busy")) return undefined;
    const text = b.textContent,
      t = setTimeout(() => {
        if (b.classList.contains("busy") && b.getAttribute("aria-pressed") === null) b.textContent = "Saving…";
      }, 300);
    b.classList.add("tapped", "busy");
    b.setAttribute("aria-busy", "true");
    let good = true;
    return fn()
      .catch(() => {
        good = false;
      })
      .finally(() => {
        clearTimeout(t);
        b.classList.remove("tapped", "busy");
        b.removeAttribute("aria-busy");
        if (b.textContent !== text) b.textContent = text;
        settle(b, good);
      });
  });
  return b;
}

// The check badge: the words carry the meaning, the colour (badge-<state>) only reinforces it. A missing or unknown value reads as "not checked".
export const BADGE_TEXT = {
  supported: "checked: supported",
  contradicted: "a source disagrees",
  primary: "from the source itself",
  not_checkable: "not checked",
};
export function badgeEls(post) {
  const k = Object.hasOwn(BADGE_TEXT, post.badge) ? post.badge : "not_checkable";
  const out = [el("span", `badge badge-${k}`, BADGE_TEXT[k])];
  if (post.badge_text) out.push(el("span", "hint", post.badge_text));
  return out;
}

// One bottom sheet for everything that is not the card's main text: the check details, the source link, a long slide. `nodes` are moved into it and handed back when it closes.
export function openSheet(title, nodes, back) {
  const d = document.createElement("dialog");
  d.className = "sheet";
  d.setAttribute("aria-label", title);
  const grab = el("div", "grab"),
    body = el("div", "sheet-body");
  const close = el("button", "alt", "Close");
  close.type = "button";
  close.addEventListener("click", () => d.close());
  body.append(el("h2", null, title), ...nodes);
  d.append(grab, body, close);
  d.addEventListener("click", (e) => {
    if (e.target === d) d.close();
  }); // a tap on the dimmed part closes it
  d.addEventListener("close", () => {
    back();
    d.remove();
  });
  document.body.append(d);
  d.setAttribute("tabindex", "-1"); // focus lands on the sheet itself, not on its last button, so it opens at the top
  d.showModal();
  if (d.focus) d.focus({ preventScroll: true });
  d.scrollTop = 0;
  return d;
}

// What the card does not need on its face: the check result, the claims, who wrote the digest and the link to the original.
function detailsEl(post) {
  const det = el("div", "post-details");
  det.hidden = true;
  det.append(...badgeEls(post));
  if (post.trust) {
    // what was checked, in plain words; never a verdict that the article is true
    const t = post.trust,
      c = t.claims;
    const decided = c.good + c.bad;
    const line = !c.claims.length
      ? "Claims: none recorded for this article"
      : !decided
        ? "Claims: " + c.claims.length + " recorded, none checked against a source yet"
        : "Matched the source the article cites: " + c.good + " of " + decided + " claim" + (decided !== 1 ? "s" : "");
    det.append(el("p", "trust-line", line));
    const names = {
      confirmed: "the cited source says the same",
      not_found: "not found at the cited source",
      inconclusive: "the figure is on the cited page but not next to this statement (not counted)",
      link_not_on_page: "the cited link is not in the article itself (not counted)",
      also_reported: "another outlet's digest has the figure (not counted: no cited source)",
      unreachable: "the page could not be read yet",
      unreadable: "the page had no readable text",
      unchecked: "not checked yet",
    };
    const cl = el("ul", "hint");
    c.claims.forEach((x) =>
      cl.append(
        el(
          "li",
          null,
          x.text + " (" + names[x.status] + (x.evidence && x.status !== "unchecked" ? ": " + x.evidence : "") + ")",
        ),
      ),
    );
    det.append(cl);
    const ul = el("ul", "hint");
    t.labels.forEach((r) => ul.append(el("li", null, r)));
    det.append(ul);
    det.append(el("p", "hint", "Confirmed means a source says the same thing; it does not prove the source is right."));
  }
  if (post.digest) det.append(el("p", "hint", "Digest written by Needful (AI) from the original article."));
  const link = el("a", "original", "Read the original");
  if (safeHref(post.url)) link.href = post.url; // only http(s): a javascript: or data: link from a feed would run code when tapped
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  det.append(link);
  return det;
}

// The card: a slim line of facts, the title, the text (it gets all the room), the parts, one row of answers. Details live behind the round "i".
function postEl(post, posts, i, actions) {
  const a = el("article", `post ${SLOT_CLASS[post.slot] || ""} state-${post.state}`);
  a.dataset.index = String(i);
  a.dataset.key = "p" + String(post.pick_id ?? post.direct_id ?? i);
  const meta = el("div", "post-meta");
  meta.append(el("span", "post-slot", post.slot_label)); // the reason is always text, colour only reinforces it
  meta.append(badgeEls(post)[0]);
  const info = el("button", "info", "i");
  info.type = "button";
  info.setAttribute("aria-label", "About this card: what was checked, who wrote it, the original link");
  const big = el("button", "info expand", "\u2922"); // tapping the card does the same; this is for keyboards and screen readers
  big.type = "button";
  big.setAttribute("aria-label", "Read this card full screen");
  meta.append(big, info);
  a.append(meta);
  const who = [post.publisher, post.published].filter(Boolean).join(", ");
  if (who) a.append(el("p", "hint post-who", who));
  a.append(el("h2", "post-title", post.title));
  const track = el("div", "slides");
  post.slides.forEach((sl) => track.append(slideEl(sl, post, actions)));
  a.append(track);
  const more = el("button", "alt more-link", "Read more"); // shown only when a part cannot fit its space even at the smallest text
  more.type = "button";
  more.hidden = true;
  a.append(more);
  const bar = el("div", "segments");
  post.slides.forEach(() => bar.append(el("span", "seg")));
  a.append(bar);
  const segs = bar.children;
  const mark = () => {
    const w = track.clientWidth || 1,
      idx = Math.round(track.scrollLeft / w);
    if (track.clientWidth) a.dataset.slide = String(idx);
    [...segs].forEach((s, k) => s.classList.toggle("on", k <= idx));
  };
  track.addEventListener("scroll", mark, { passive: true });
  mark();
  const det = detailsEl(post);
  a.append(det);
  info.addEventListener("click", () => {
    det.hidden = false;
    openSheet("About this card", [det], () => {
      det.hidden = true;
      a.append(det);
    });
  });
  more.addEventListener("click", () => {
    const slides = [...track.children],
      s = slides[Math.round(track.scrollLeft / (track.clientWidth || 1))] || slides[0],
      kids = [...s.children];
    openSheet(post.title, kids, () => {
      s.append(...kids);
    });
  });
  const fb = el("div", "post-acts");
  ["helped", "meh", "no"].forEach((v) => {
    const mark = (on) =>
      fb.querySelectorAll("button[aria-pressed]").forEach((x) => x.setAttribute("aria-pressed", String(x === on)));
    const b = button(v[0].toUpperCase() + v.slice(1), () => {
      const was =
        [...fb.querySelectorAll("button[aria-pressed]")].find((x) => x.getAttribute("aria-pressed") === "true") || null;
      mark(b); // the choice shows at once; it is saved right after, and put back if saving fails
      return actions.feedback(post, v).catch((e) => {
        mark(was);
        throw e;
      });
    });
    b.setAttribute("aria-pressed", String(post.helped === v));
    fb.append(b);
  });
  if (post.state === "open") fb.append(button("Skip", () => actions.state(post, "skipped").then(actions.refresh)));
  if (post.state === "skipped") fb.append(el("span", "hint", "Skipped"));
  a.append(fb);
  return a;
}

// Sets the text size of every part so it fits the card without scrolling: at the size you chose in App settings, only smaller if the part would not fit. A part that still does not fit
// gets "Read more", which opens it in a sheet. Only for the phone pager (cards have a fixed height there).
export function fitCards(root, cards = null, force = false, current = null) {
  const base =
    (parseFloat(getComputedStyle(document.documentElement).fontSize) || 16) *
    (document.documentElement.classList?.contains("reading") ? 1.15 : 1); // full-screen reading: larger text
  const key = `${base}|${root.clientWidth}|${root.clientHeight}|${document.documentElement.dataset.density || ""}`; // a card is measured again only when the text size or the screen changed
  const SCALES = [1.0625, 1, 0.94, 0.88, 0.82]; // starts at the size you chose (the page text size) and only shrinks, never grows, so a long part fits
  const fit = (card) => {
    if (
      !card.classList ||
      !card.classList.contains("post") ||
      !card.isConnected ||
      (!force && card.dataset.fit === key)
    )
      return;
    const m = card.querySelector(".more-link"),
      slides = [...card.querySelectorAll(".slide")];
    const pass = () => {
      // all parts are resized, then all are measured: one layout per size, not one per part and size
      slides.forEach((s) => {
        s.style.fontSize = "";
        s.classList.remove("clipped");
      });
      let open = slides;
      for (const k of SCALES) {
        open.forEach((s) => {
          s.style.fontSize = (k * base).toFixed(1) + "px";
        });
        open = open.filter((s) => s.scrollHeight > s.clientHeight + 1);
        if (!open.length) return false;
      }
      open.forEach((s) => s.classList.add("clipped"));
      return true;
    };
    if (m) m.hidden = true;
    if (pass() && m) {
      m.hidden = false;
      pass();
    } // the "Read more" line takes room from the parts, so they are fitted again with it showing
    card.dataset.fit = key;
  };
  const list = cards || [...root.querySelectorAll(".post")],
    now = current && list.includes(current) ? current : list[0];
  if (now) fit(now); // the card in view is fitted at once; its neighbours one task each right after (they are off screen), so no single task holds the page
  let i = 0;
  const rest = list.filter((c) => c !== now);
  const next = () => {
    if (i < rest.length) {
      fit(rest[i++]);
      setTimeout(next, 0);
    }
  };
  if (rest.length) {
    if (force) rest.forEach(fit);
    else setTimeout(next, 0);
  }
}

// "Recall from earlier": one question per card, answered on the spot (the snapshot carries correct + explanation). `actions.recall(item, question, chosen)`
// stores and queues the answer; the card stays on screen (greyed) until the next draw, which no longer lists it.
export function recallEl(item, actions) {
  const q = item.question,
    a = el("article", "post recall");
  a.dataset.recall = String(item.recall_id);
  a.append(el("h3", null, item.title || ""), el("p", "hint", [item.publisher].filter(Boolean).join(", ")));
  if (!q) return a;
  a.append(el("p", "body", q.q));
  const result = el("p", "quiz-result");
  result.setAttribute("aria-live", "polite");
  const list = el("div", "options");
  let taken = false;
  (q.options || []).forEach((o) => {
    const b = button(o.text, async () => {
      if (taken) return;
      taken = true;
      list.querySelectorAll("button").forEach((x) => (x.disabled = true));
      const ok = o.i === q.correct;
      b.classList.add(ok ? "right" : "wrong");
      result.textContent = (ok ? "Correct. " : "Not quite. ") + (q.explanation || "");
      a.classList.add("done");
      if (a.closest && a.closest(".track")) fitCards(a.closest(".track"), [a], true);
      await actions.recall(item, q, o.i);
    });
    b.className = "option";
    list.append(b);
  });
  a.append(list, result);
  return a;
}
export function drawRecalls(box, recalls, actions) {
  box.replaceChildren(...(recalls || []).map((r) => recallEl(r, actions)));
  box.hidden = !(recalls && recalls.length);
  if (recalls && recalls.length) box.prepend(el("h2", "recall-head", "Recall from earlier"));
}

// Draws the posts into `feed` (replacing what is there) and keeps the reader's place.
export function drawFeed(feed, posts, actions) {
  const keep =
    document.activeElement && document.activeElement.closest ? document.activeElement.closest(".post") : null;
  const keepIndex = keep ? keep.dataset.index : null;
  const big = feed.querySelector ? feed.querySelector(".post.zoomed") : null,
    bigKey = big && big.dataset.key;
  feed.replaceChildren(...posts.map((p, i) => postEl(p, posts, i, actions)));
  if (bigKey) [...feed.children].filter((c) => c.dataset.key === bigKey).forEach((c) => c.classList.add("zoomed")); // a redraw keeps the open card open
  if (bigKey && feed.dataset.view !== "pager" && !feed.querySelector(".post.zoomed")) {
    const x = document.querySelector(".zoom-close");
    if (x) x.click();
  } // that card is gone: leave full screen
  if (keepIndex !== null && feed.dataset.view !== "pager") {
    const t = feed.querySelector(`.post[data-index="${keepIndex}"]`);
    if (t) t.scrollIntoView({ block: "nearest" });
  }
}

// Full-screen reading: tap a card and it fills the screen, with the tabs and bars out of the way; tap again, the cross, Escape or Back to leave.
// `changed()` lets the page fit its cards again. Returns close().
export function bindZoom(root, changed = () => {}) {
  const page = document.documentElement;
  let cross = null;
  const close = (fromBack = false) => {
    if (!page.classList.contains("reading")) return;
    page.classList.remove("reading");
    document.querySelectorAll(".post.zoomed").forEach((c) => c.classList.remove("zoomed"));
    if (cross) cross.remove();
    cross = null;
    if (!fromBack && history.state && history.state.reading) history.back();
    changed();
  };
  const open = (card) => {
    page.classList.add("reading");
    card.classList.add("zoomed");
    cross = el("button", "alt zoom-close", "\u2715");
    cross.type = "button";
    cross.setAttribute("aria-label", "Close full screen");
    cross.addEventListener("click", () => close());
    document.body.append(cross);
    history.pushState({ reading: 1 }, "");
    changed();
  };
  root.addEventListener("click", (e) => {
    const t = e.target,
      card = t.closest && t.closest(".post");
    if (
      !card ||
      (!t.closest(".expand") &&
        (t.closest("button, a, input, label, summary, dialog, .options, .post-acts") || String(getSelection()).length))
    )
      return; // controls keep their own job
    if (page.classList.contains("reading")) close();
    else open(card);
  });
  addEventListener("popstate", () => close(true));
  addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !document.querySelector("dialog[open]")) close();
  });
  return () => close();
}

// Smooth card-to-card movement for the arrow keys, instant for people who asked for less motion.
const calm = () =>
  (typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches) ||
  (typeof document !== "undefined" && document.documentElement.getAttribute("data-motion") === "reduce")
    ? "auto"
    : "smooth";

// Arrow keys move between cards and slides, "q" jumps to the first answer option.
export function bindKeys(feed) {
  document.addEventListener("keydown", (e) => {
    if (e.target && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
    const pg = document.querySelector ? document.querySelector(".pager") : null,
      nav = pg && pg.__pager; // the phone pager moves cards itself; arrows and digits act on the card in view
    if (nav && !document.querySelector("dialog[open]")) {
      if (e.key === "ArrowDown" || e.key === "PageDown") {
        nav.go(1);
        e.preventDefault();
        return;
      }
      if (e.key === "ArrowUp" || e.key === "PageUp") {
        nav.go(-1);
        e.preventDefault();
        return;
      }
    }
    const posts = [...feed.querySelectorAll(".post")];
    const cur = nav ? nav.current() : e.target.closest ? e.target.closest(".post") : null;
    const at = Math.max(0, posts.indexOf(cur));
    if (e.key === "ArrowDown" && posts[at + 1]) {
      posts[at + 1].scrollIntoView({ block: "start", behavior: calm() });
      e.preventDefault();
    } else if (e.key === "ArrowUp" && posts[at - 1]) {
      posts[at - 1].scrollIntoView({ block: "start", behavior: calm() });
      e.preventDefault();
    } else if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      const t = (cur || posts[0]) && (cur || posts[0]).querySelector(".slides");
      if (t) {
        t.scrollBy({ left: (e.key === "ArrowRight" ? 1 : -1) * t.clientWidth, behavior: calm() });
        e.preventDefault();
      }
    } else if (e.key.toLowerCase() === "q") {
      const o = (cur || posts[0]) && (cur || posts[0]).querySelector(".option");
      if (o) {
        o.focus();
        e.preventDefault();
      }
    } else if (/^[1-4]$/.test(e.key) && !e.ctrlKey && !e.metaKey && !e.altKey) {
      // 1 to 4 pick that answer on the card you are on
      const o = cur && [...cur.querySelectorAll(".option")][+e.key - 1]; // only the card you are on: a stray key must never answer a card you have not read
      if (o && !o.disabled) {
        o.click();
        e.preventDefault();
      }
    }
  });
}

// One swipe = one card. The browser's own snapping lets a hard, fast flick fly over several cards. While a touch swipe is in progress (and its momentum after the finger
// lifts) the scroll position is held between the stop it started on and the next one in either direction, so the motion simply ends on the neighbouring card (no bounce back).
// Only when snapping is on (phone-size screens); a card taller than the screen still scrolls freely between its own stops.
export function bindSwipeGuard() {
  if (typeof document === "undefined" || !document.addEventListener) return;
  const snapping = () => /mandatory/.test(getComputedStyle(document.documentElement).scrollSnapType || "");
  const stops = () => {
    // the scroll positions the page snaps to, in order
    const pad = parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0;
    const pos = [...document.querySelectorAll(".topbar, .banner, .recalls, .post, .feedend")]
      .filter((e) => e.offsetParent !== null)
      .map((e) => Math.max(0, Math.round(e.getBoundingClientRect().top + window.scrollY - pad)));
    return [...new Set([0, ...pos])].sort((a, b) => a - b);
  };
  const nearest = (list, y) => list.reduce((best, v, i) => (Math.abs(v - y) < Math.abs(list[best] - y) ? i : best), 0);
  let lo = null,
    hi = null,
    timer = 0,
    touching = false; // lo..hi is the allowed range for this swipe
  const release = () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      if (!touching) lo = hi = null;
    }, 180);
  }; // off only once the finger is up and the page has stopped moving
  document.addEventListener(
    "touchstart",
    () => {
      touching = true;
      clearTimeout(timer);
      if (!snapping()) {
        lo = hi = null;
        return;
      }
      const list = stops(),
        a = nearest(list, window.scrollY);
      lo = list[Math.max(0, a - 1)];
      hi = list[Math.min(list.length - 1, a + 1)];
    },
    { passive: true },
  );
  document.addEventListener(
    "scroll",
    () => {
      if (hi === null) return;
      const y = window.scrollY;
      if (y > hi + 1) window.scrollTo({ top: hi, behavior: "auto" });
      else if (y < lo - 1) window.scrollTo({ top: lo, behavior: "auto" }); // "auto" is instant here: the snap view turns smooth scrolling off
      if (!touching) release();
    },
    { passive: true },
  );
  const lifted = () => {
    touching = false;
    release();
  };
  document.addEventListener("touchend", lifted, { passive: true });
  document.addEventListener("touchcancel", lifted, { passive: true });
}
