// Video and photo cards for Learn, and the player. Files stream from the publisher's own servers; YouTube only through its own player in a frame (no YouTube script here).
// At most one thing plays. Everything is stopped when its card, its first part or the page is left, and when the app is hidden. All text goes in with textContent.
import { openSheet, safeHref, settle } from "./feed.js";
import { createRate, icon } from "./rate.js";

// ---- Settings (this device only)
export const OPTS = { autoplay: ["wifi", "any", "off"], youtube: ["on", "off"] };
const memory = {};
export function getOpt(k) {
  let v = memory[k];
  try {
    v = localStorage.getItem(`needful.${k}`) || v;
  } catch {
    /* private mode: kept in memory */
  }
  return OPTS[k].includes(v) ? v : OPTS[k][0];
}
export function setOpt(k, v) {
  memory[k] = v;
  try {
    localStorage.setItem(`needful.${k}`, v);
  } catch {
    /* memory only */
  }
}

// Autoplay (muted until you turn the sound on) is allowed only when nothing speaks against it. An unknown connection (iPhone never says) counts as "not Wi-Fi": tap to play.
export function autoplayAllowed({
  setting = "wifi",
  connection = null,
  saveData = false,
  reducedMotion = false,
  appMotion = "system",
  calm = false,
} = {}) {
  if (setting === "off" || saveData || reducedMotion || appMotion === "reduce" || calm) return false;
  return setting === "any" || connection === "wifi" || connection === "ethernet";
}
function autoplayNow() {
  const c = navigator.connection || {},
    T = window.NeedfulTheme;
  return autoplayAllowed({
    setting: getOpt("autoplay"),
    connection: c.type || null,
    saveData: !!c.saveData,
    reducedMotion: matchMedia("(prefers-reduced-motion: reduce)").matches,
    appMotion: T ? T.getOpt("motion") : "system",
    calm: !!T && T.getOpt("style") === "spidey" && T.getOpt("fx") === "calm",
  });
}

// ---- What the review means, in words. An unknown value (a newer cloud than this app) reads as not reviewed.
export const REVIEW = {
  transcript: {
    short: "Transcript reviewed",
    long: "Transcript reviewed: the summary was checked against the video's own captions. It does not prove the video is right.",
  },
  image_caption: {
    short: "Image and caption reviewed",
    long: "Image and caption reviewed: the picture was looked at and the summary was checked against the publisher's caption.",
  },
  title_only: {
    short: "Not reviewed",
    long: "Not reviewed: chosen by its title only. Nobody has watched it or read its words for you.",
  },
};
export const reviewOf = (m) => (Object.hasOwn(REVIEW, m.review) ? REVIEW[m.review] : REVIEW.title_only);

const SHOWN = 3000; // how long the title, the buttons and the greeting stay
const YT_ID = /^[A-Za-z0-9_-]{11}$/;
const YT = "https://www.youtube-nocookie.com";
export function ytSrc(id, { muted = false, origin = "" } = {}) {
  // null for anything that is not a plain video id. enablejsapi: the player may tell this page (origin) its state, see ytEars
  return YT_ID.test(id || "")
    ? `${YT}/embed/${id}?autoplay=1&mute=${muted ? 1 : 0}&playsinline=1&rel=0&cc_load_policy=1&enablejsapi=1${origin ? `&origin=${encodeURIComponent(origin)}` : ""}`
    : null;
}
// What the player says in its messages (the ones YouTube's own script listens to; YouTube does not document them, so silence or anything unexpected changes nothing).
// `sound(muted)`: you used the mute button inside the player. `refused()`: the browser did not let it start by itself with sound.
export function ytEars({ sound, refused }) {
  let state = -1,
    muted = null,
    time = null,
    over = false;
  const no = () => {
    if (!over && ![1, 2, 3].includes(state)) {
      over = true;
      refused();
    }
  };
  return {
    late: no,
    paused: () => state === 2,
    stopped: () => [0, 2, 5].includes(state),
    playing: () => state === 1 || state === 3,
    muted: () => muted,
    time: () => time,
    moved: (t) => {
      time = t; // until the player says so itself: two skips in a row add up
    },
    hear(d) {
      if (!d || typeof d !== "object") return;
      if (d.event === "onAutoplayBlocked") return no();
      const i =
        d.event === "onStateChange" ? { playerState: d.info } : d.info && typeof d.info === "object" ? d.info : {};
      if (Number.isInteger(i.playerState)) state = i.playerState;
      if (Number.isFinite(i.currentTime)) time = i.currentTime;
      if (typeof i.muted !== "boolean") return;
      const before = muted;
      muted = i.muted;
      if ((state === 1 || state === 2) && before !== null && before !== muted) sound(muted); // before it plays, the player is only setting itself up
    },
  };
}
export const clock = (s) => {
  s = Math.max(0, Math.floor(Number(s) || 0));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};
export const SPEEDS = [1, 1.25, 1.5, 2, 0.75];

// ---- Drawing
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
};
const button = (cls, label, fn, body) => {
  const b = el("button", cls);
  b.type = "button";
  if (body) {
    b.append(body);
    b.setAttribute("aria-label", label);
    b.title = label;
  } else b.textContent = label;
  b.addEventListener("click", fn);
  return b;
};
const face = (b, name, label) => {
  b.replaceChildren(icon(name));
  b.setAttribute("aria-label", label);
  b.title = label;
};

// The quiet line under a title: what is known, and where a tap leads. One button; learnfeed.js uses it for articles too.
export function footLine(what, word, label, fn) {
  const b = button("dk-line", label, fn, what),
    go = el("span", "dk-go", word);
  go.append(icon("right"));
  b.append(go);
  return b;
}

// A tap, two quick taps or a press and hold on the picture. While held, the finger belongs to the player: neither the card swipe nor the page swipe sees it move.
// `not`: what keeps its own taps. Two taps in a row on a button are two presses of the button, whatever lies under the finger by the second one.
export function gestures(area, { tap = null, twice, hold, not = "button, input" }) {
  let quiet = -1e9,
    timer = 0,
    tapT = 0,
    at = null,
    held = false,
    skip = false;
  const letGo = () => {
    clearTimeout(timer);
    if (held) {
      held = false;
      skip = true;
      setTimeout(() => {
        skip = false;
      }, 60);
      hold(false);
    }
    at = null;
    ON.forEach(([t, f]) => removeEventListener(t, f, true));
  };
  const moved = (e) => {
    if (!at || e.pointerId !== at.id) return;
    if (held) e.stopPropagation();
    else if (Math.hypot(e.clientX - at.x, e.clientY - at.y) > 7) {
      clearTimeout(timer);
      clearTimeout(tapT);
      tapT = 0;
    }
  }; // a swipe: a tap just before it is not carried out on a card that is leaving
  const lifted = (e) => {
    if (at && e.pointerId === at.id) letGo();
  };
  const ON = [
    ["pointermove", moved],
    ["pointerup", lifted],
    ["pointercancel", lifted],
  ]; // on the window, before anyone else: once the card swipe takes the finger over, this area no longer hears of it
  area.addEventListener("pointerdown", (e) => {
    if (e.target.closest(not) || (e.pointerType === "mouse" && e.button)) return;
    letGo();
    at = { id: e.pointerId, x: e.clientX, y: e.clientY };
    ON.forEach(([t, f]) => addEventListener(t, f, true));
    if (hold)
      timer = setTimeout(() => {
        held = hold(true) !== false;
      }, 450);
  });
  ["touchmove", "touchend"].forEach((t) =>
    area.addEventListener(
      t,
      (e) => {
        if (held || skip) e.stopPropagation();
      },
      { passive: true },
    ),
  );
  if (tap) area.addEventListener("contextmenu", (e) => e.preventDefault());
  area.addEventListener("click", (e) => {
    const now = performance.now();
    if (skip) return;
    if (e.target.closest(not)) {
      quiet = now;
      clearTimeout(tapT);
      tapT = 0;
      return;
    }
    if (now - quiet < 300) return;
    if (tapT) {
      clearTimeout(tapT);
      tapT = 0;
      quiet = now;
      twice(e);
      return;
    }
    tapT = setTimeout(() => {
      tapT = 0;
      if (tap) tap();
    }, 280);
  });
}

// ---- The player: one per page
// zoom = {on(), out(), flip()}: the bigger view of Learn (learnfeed.js). Two quick taps on a picture go in and out of it (YouTube: beside its player). onSound: what the sound button of the page shows has changed. onPinch: two fingers are on a photo, so the card must not turn.
export function createMedia({
  save,
  onHide,
  onSkip,
  touching = () => false,
  note = () => {},
  zoom = { on: () => false, out: () => {}, flip: () => {} },
  onSound = () => {},
  onPinch = () => {},
}) {
  const at = new Map(); // media id -> seconds, so leaving and coming back carries on where you were
  const pref = { muted: true, captions: true, speed: 1, loop: false }; // kept while the app is open: once you turn the sound on, the next videos start with it, until you mute or close the app
  let live = null; // what is playing or ready to play
  let inView = null; // the card in view

  // Unmute: on every muted video, over our own and under YouTube's. It leaves with everything else after a moment (calm) and stays where a muted video stands still.
  function sound() {
    const a = inView,
      n = a && a.__m,
      q = n && n.quiet ? n.quiet() : null;
    if (q) a.classList.toggle("asks", q.muted && (q.always || q.still || q.on));
    onSound();
  }
  if (typeof addEventListener === "function" && typeof document !== "undefined")
    addEventListener(
      "keydown",
      (e) => {
        if (
          e.key === "Escape" &&
          inView &&
          inView.classList.contains("reads") &&
          !document.querySelector("dialog[open]")
        ) {
          e.stopPropagation();
          inView.__shut();
        }
      },
      true,
    ); // closes the details only
  const loud = () =>
    button(
      "mloud",
      "Unmute",
      () => {
        const n = inView && inView.__m;
        if (n && n.quiet && n.quiet().muted) n.sound();
      },
      icon("muted"),
    );

  // A wide video can be turned sideways: the whole screen and the phone's landscape, where the browser allows it (not on iPhones: the button is not there). Back leaves it too.
  let turned = false,
    zoomedByTurn = false;
  const root = typeof document !== "undefined" ? document.documentElement : null;
  if (
    root &&
    root.requestFullscreen &&
    typeof screen !== "undefined" &&
    screen.orientation &&
    screen.orientation.lock &&
    typeof matchMedia === "function" &&
    matchMedia("(pointer: coarse)").matches
  )
    root.classList.add("canturn");
  function upright(keepZoom = false) {
    if (!turned) return;
    turned = false;
    root.classList.remove("turned");
    try {
      screen.orientation.unlock();
    } catch {
      /* nothing was locked */
    }
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    const out = zoomedByTurn && !keepZoom && zoom.on();
    zoomedByTurn = false;
    if (out) zoom.flip();
    if (inView && inView.__wake) inView.__wake();
  }
  async function turn() {
    if (turned) return upright();
    turned = true;
    root.classList.add("turned");
    try {
      await root.requestFullscreen({ navigationUI: "hide" });
      await screen.orientation.lock("landscape");
    } catch {
      upright();
      note("This phone cannot rotate from here. Turn it sideways.");
      return;
    }
    if (turned && !zoom.on()) {
      zoomedByTurn = true;
      zoom.flip();
    } // sideways there is only the picture
    if (inView && inView.__wake) inView.__wake();
  }
  if (root)
    document.addEventListener("fullscreenchange", () => {
      if (!document.fullscreenElement) upright();
    });
  const turnButton = () => {
    const b = button("mturn", "Rotate to landscape", turn, icon("turn"));
    b.append(el("span", "go sr-only", "Rotate"), el("span", "back sr-only", "Upright"));
    /* the symbol alone; the name is for a screen reader */ b.removeAttribute("aria-label");
    b.removeAttribute("title");
    return b;
  };

  // One card. `mine` = {helped} saved on this phone.
  function card(m, mine = {}) {
    const yt = m.media.type === "youtube",
      video = m.kind === "video",
      known = m.review === "transcript" || m.review === "image_caption";
    const a = el("article", `post mpost m-${m.kind} ${yt ? "tube" : "full"}${known ? "" : " unrev"}`),
      rv = reviewOf(m);
    const track = el("div", "slides"),
      stagePart = el("section", "mpart"),
      stage = el("div", "mstage"),
      say = el("p", "sr-only");
    say.setAttribute("role", "status");
    stagePart.append(stage);
    track.append(
      stagePart,
      aboutPart(m, a, rv, () => track.scrollTo({ left: 0, behavior: "auto" })),
    );
    gestures(track.lastChild, { twice: () => zoom.flip(), not: "button, a, input, label, summary" }); // two taps count on the second part too
    const more = button("alt more-link", "Read more", () => {
      const s = track.lastChild,
        kids = [...s.children].filter((x) => !x.matches(".mback, .mtitle2"));
      openSheet(m.title, kids, () => s.append(...kids));
    });
    more.hidden = true;
    const dock = el("div", "dock no-swipe"),
      foot = el("div", "dk-foot"),
      line = footLine(el("span", null, rv.short), "Source", `${rv.short}. Source, licence and summary`, () =>
        track.scrollTo({ left: track.clientWidth, behavior: "auto" }),
      );
    foot.append(el("h2", "mtitle", m.title), line);
    dock.append(foot);
    const rate = createRate({
      value: mine.helped || "",
      pick: (v) => {
        if (v === "skip") return onSkip(a);
        rate.set(v);
        save(m.ext_id, { helped: v });
        a.__wake();
        say.textContent = `Saved: ${v}`;
        settle(rate.main, true);
      },
    });
    a.append(track, dock, more, rate.el, say);
    track.addEventListener(
      "scroll",
      () => {
        const idx = Math.round(track.scrollLeft / (track.clientWidth || 1));
        if (!track.clientWidth || a.dataset.slide === String(idx)) return;
        a.dataset.slide = String(idx);
        if (idx && a.__shut) a.__shut();
        dock.inert = idx > 0;
        track.lastChild.inert = !idx;
        a.__wake();
        if (inView === a) idx ? a.__m.stop() : a.__m.start(); // reading the second part: the video waits
      },
      { passive: true },
    );
    // Videos and photos (ours and YouTube's): the title and the buttons leave after a moment, a tap brings them back. Not while the video stands still, a finger is on them, Rate is open or whole, or keys are used here.
    let restT = 0;
    const calm = () => {
      clearTimeout(restT);
      if (inView !== a || +a.dataset.slide > 0 || !a.__m.rests() || a.classList.contains("reads")) return;
      if (document.body.classList.contains("ratefull") || a.querySelector(":focus-visible")) {
        restT = setTimeout(calm, 500);
        return;
      }
      a.classList.add("calm");
      a.classList.remove("tools");
      const c = a.querySelector(".dk-ctl.more");
      if (c) {
        c.classList.remove("more");
        c.querySelector(".mmore").setAttribute("aria-expanded", "false");
      }
      onSound();
    };
    a.__wake = (tools = false) => {
      clearTimeout(restT);
      const was = a.classList.contains("calm");
      a.classList.remove("calm");
      if (tools) a.classList.add("tools");
      if (was) onSound();
      restT = setTimeout(calm, SHOWN);
    };
    const held = () => {
      a.__wake();
      clearTimeout(restT);
      const up = () => {
        ["pointerup", "pointercancel"].forEach((t) => removeEventListener(t, up, true));
        a.__wake();
      };
      ["pointerup", "pointercancel"].forEach((t) => addEventListener(t, up, true));
    };
    [dock, rate.main].forEach((x) => x.addEventListener("pointerdown", held));
    a.addEventListener("focusin", (e) => {
      if (e.target.matches(":focus-visible")) a.__wake(dock.contains(e.target));
    }); // whatever keys reach is shown
    a.__arrive = () => {
      a.classList.remove("fresh");
      void a.offsetWidth;
      a.classList.add("fresh");
      a.__wake();
    }; // "fresh": Rotate calls for attention
    if (video && !yt) {
      // a tap (never a scroll) shows the dot on the line for a moment, playing or paused
      let dotT = 0;
      const dot = (hold) => {
        clearTimeout(dotT);
        a.classList.add("dot");
        if (hold !== true) dotT = setTimeout(() => a.classList.remove("dot"), SHOWN);
      };
      a.__dot = dot;
      ["click", "input"].forEach((t) => a.addEventListener(t, () => dot(), true));
    }
    a.__m = yt ? youtube(m, a, stage) : video ? player(m, a, stage, dock) : photo(m, a, stage);
    if (!video && m.summary) {
      details(m, a, rv, dock, track);
      const i = a.querySelector(".mimg");
      ["load", "error"].forEach((type) => i.addEventListener(type, () => a.__place()));
    }
    if (video && !(yt && m.media.vertical)) (yt ? a : stage.querySelector(".mview")).append(turnButton()); // ours: it stands just above the picture
    return a;
  }
  const tool = (cls, ic, text, label, fn) => {
    const b = button(cls, label, fn, icon(ic));
    b.append(el("span", null, text));
    return b;
  };

  function aboutPart(m, a, rv, back) {
    // the second part: where it comes from, the licence, the summary, how it was reviewed
    const s = el("section", "slide mabout"),
      said = el("p", "hint");
    s.tabIndex = 0;
    s.inert = true;
    said.setAttribute("role", "status"); // out of view until you go there: Tab would else pull it in and skip the buttons of the first part
    s.append(
      tool("mback", "left", m.kind === "video" ? "Video" : "Photo", `Back to the ${m.kind}`, back),
      el("h2", "mtitle2", m.title),
    );
    s.append(
      el("p", "body", m.summary || "No summary: it would have to be a guess."),
      el("p", `mline${m.summary ? " mquiet" : ""}`, rv.long),
    );
    const line = (k, v, href) => {
      const p = el("p", "mline");
      p.append(el("strong", null, k + " "));
      if (href && safeHref(href)) {
        const l = el("a", null, v);
        l.href = href;
        l.target = "_blank";
        l.rel = "noopener noreferrer";
        p.append(l);
      } else p.append(document.createTextNode(v));
      return p;
    };
    s.append(
      line("Source:", [m.credit, m.published].filter(Boolean).join(", ")),
      line("Licence:", m.license || "not given", m.license_url),
    );
    if (m.media.type === "youtube")
      s.append(
        el(
          "p",
          "mline mquiet",
          "Plays in YouTube's own player, so YouTube sees that you watch it. Switch YouTube off in App settings.",
        ),
      );
    const row = el("div", "mrow"),
      open = el("a", "mact");
    open.append(icon("ext"), el("span", null, "Open source"));
    if (safeHref(m.url)) open.href = m.url;
    open.target = "_blank";
    open.rel = "noopener noreferrer";
    row.append(
      open,
      tool("mact", "share", "Share", "Share", async () => {
        try {
          if (navigator.share) await navigator.share({ title: m.title, url: m.url });
          else {
            await navigator.clipboard.writeText(m.url);
            said.textContent = "Link copied";
          }
        } catch (e) {
          if (!e || e.name !== "AbortError")
            said.textContent = "Could not share. Use Open source and copy the link there.";
        }
      }),
      tool("mact", "hide", "Hide this", "Hide this", () => {
        save(m.ext_id, { hidden: true });
        onHide(a);
      }),
    );
    s.append(row, said);
    return s;
  }

  // ---- A photo's details under it: two lines and an arrow; a tap or a pull brings the text up to half the height. The second part stays as it is.
  function details(m, a, rv, dock, track) {
    const box = el("div", "psheet"),
      panel = el("div", "ps-panel"),
      head = button(
        "ps-head",
        "Photo details",
        () => {
          if (!swallow) set(!open);
        },
        el("span", "ps-lines", m.summary),
      ),
      body = el("div", "ps-body"),
      img = () => a.querySelector(".mimg");
    head.firstChild.setAttribute("aria-hidden", "true");
    head.append(icon("up"));
    head.removeAttribute("title");
    body.addEventListener("click", (e) => {
      if (open && !swallow && !e.target.closest("a")) set(false);
    });
    /* a second tap on the words puts them away */ head.setAttribute("aria-expanded", "false");
    body.tabIndex = 0;
    body.inert = true;
    body.setAttribute("role", "region");
    body.setAttribute("aria-label", "Photo details");
    const link = el("a", null, "Open source");
    if (safeHref(m.url)) link.href = m.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    body.append(
      el("h2", "ps-title", m.title),
      el("p", null, m.summary),
      el(
        "p",
        "ps-small",
        `Source: ${[m.credit, m.published].filter(Boolean).join(", ")}. Licence: ${m.license || "not given"}.`,
      ),
      el("p", "ps-small", rv.long),
      link,
    );
    panel.append(head, body);
    box.append(panel);
    dock.append(box);
    let open = false,
      t = 0,
      shut = 0,
      full = 0,
      half = 0,
      at = null,
      swallow = false;
    const paint = (v) => {
      // 0 closed, 1 open
      t = Math.max(0, Math.min(1, v));
      panel.style.transform = `translateY(${Math.round(shut * (1 - t))}px)`;
      const part = (from, to) => String(Math.max(0, Math.min(1, (t - from) / (to - from))));
      a.style.setProperty("--back", part(0, 0.35));
      a.style.setProperty("--say", part(0.2, 0.6));
      a.style.setProperty("--lines", String(1 - part(0, 0.25)));
      a.style.setProperty("--away", String(1 - part(0, 0.3)));
      a.classList.toggle("reading-photo", t > 0);
      const i = img();
      if (i) i.style.height = t ? `${Math.round(full + (half - 8 - full) * t)}px` : "";
    };
    const place = () => {
      // closed, the lines rest at the foot, just above the filters: a swipe anywhere higher turns the card
      const i = img(),
        H = box.clientHeight;
      if (!i || !H) return;
      const kept = i.style.height;
      i.style.height = "";
      const V = H - i.offsetTop;
      full = i.offsetHeight;
      i.style.height = kept;
      half = Math.round(V / 2);
      panel.style.height = `${half}px`;
      shut = Math.max(0, half - head.offsetHeight - 24);
      paint(open ? 1 : 0);
    };
    function set(on, still = false) {
      const was = open;
      open = on;
      if (on && !was) {
        history.pushState({ ...history.state, sheet: 1 }, "");
        sheetBack = () => set(false);
      } else if (!on && was) {
        sheetBack = null;
        if (history.state && history.state.sheet) history.back();
      }
      box.classList.toggle("anim", !still);
      a.classList.toggle("anim", !still);
      a.classList.toggle("reads", on);
      box.classList.toggle("open", on);
      head.setAttribute("aria-expanded", String(on));
      head.setAttribute("aria-label", on ? "Close details" : "Photo details");
      body.inert = !on;
      if (!on) body.scrollTop = 0;
      paint(on ? 1 : 0);
      if (was && !on) a.__wake();
    }
    panel.addEventListener("pointerdown", (e) => {
      if (e.isPrimary) {
        at = {
          id: e.pointerId,
          x: e.clientX,
          y: e.clientY,
          when: performance.now(),
          from: t,
          drag: false,
          inText: body.contains(e.target),
        };
        swallow = false;
      } else at = null;
    });
    panel.addEventListener("pointermove", (e) => {
      if (!at || e.pointerId !== at.id) return;
      const dy = e.clientY - at.y,
        dx = e.clientX - at.x;
      if (open) e.stopPropagation(); // open: nothing done on the panel turns the card
      if (!at.drag) {
        if (Math.abs(dy) < 8 || Math.abs(dy) < Math.abs(dx)) return;
        if (!open) {
          swallow = true;
          at = null;
          return;
        } // closed: a swipe here turns the card like anywhere else; a tap brings the text up
        if (open && at.inText && (dy < 0 || body.scrollTop > 0)) {
          at = null;
          return;
        } // the text scrolls
        at.drag = swallow = true;
        box.classList.remove("anim");
        a.classList.remove("anim");
        try {
          panel.setPointerCapture(e.pointerId);
        } catch {
          /* works without */
        }
      }
      e.stopPropagation();
      paint(at.from - dy / (shut || 1));
    });
    ["pointerup", "pointercancel"].forEach((type) =>
      panel.addEventListener(type, (e) => {
        if (!at || e.pointerId !== at.id) return;
        const g = at,
          dy = e.clientY - g.y,
          dx = e.clientX - g.x;
        at = null;
        if (!g.drag) {
          if (type === "pointerup" && dx < -40 && Math.abs(dx) > Math.abs(dy)) {
            swallow = true;
            set(false, true);
            track.scrollTo({ left: track.clientWidth, behavior: "auto" });
          }
          return;
        }
        const fast = Math.abs(dy) / Math.max(1, performance.now() - g.when) > 0.4;
        set(fast ? dy < 0 : g.from ? t > 0.65 : t >= 0.35);
        setTimeout(() => {
          swallow = false;
        }, 60);
      }),
    );
    body.addEventListener(
      "touchstart",
      (e) => {
        body.dataset.y = String(e.touches[0].clientY);
      },
      { passive: true },
    );
    body.addEventListener(
      "touchmove",
      (e) => {
        if (e.cancelable && body.scrollTop <= 0 && e.touches[0].clientY > +body.dataset.y) e.preventDefault();
      },
      { passive: false },
    ); // at the top, a pull down closes
    panel.addEventListener(
      "wheel",
      (e) => {
        if (open) e.stopPropagation();
      },
      { passive: true },
    );
    if (typeof ResizeObserver === "function") new ResizeObserver(place).observe(box);
    a.__shut = () => {
      if (open || t) set(false, true);
    };
    a.__place = place;
  }

  function failed(stage, text, again) {
    stage.querySelectorAll(".mfail").forEach((x) => x.remove());
    const b = el("div", "mfail");
    b.append(
      el("p", null, text),
      button("mretry", "Try again", () => {
        b.remove();
        again();
      }),
    );
    stage.append(b);
  }

  // ---- A video file with our own controls
  function player(m, card, stage, dock) {
    const v = document.createElement("video"),
      big = button("mbig", "Play", () => play(true), icon("play")),
      rate = el("span", "mrate", "2x"),
      view = el("div", "mview"),
      cap = el("p", "mcap"),
      said = el("span"),
      wait = el("p", "mwait", "Loading the video"),
      ctl = el("div", "dk-ctl");
    v.playsInline = true;
    v.setAttribute("playsinline", "");
    v.preload = "none";
    v.muted = true;
    v.setAttribute("aria-label", m.title);
    v.tabIndex = -1;
    v.disableRemotePlayback = true;
    rate.hidden = true;
    cap.hidden = true;
    cap.append(said);
    view.append(v, cap, wait, big, loud(), rate);
    stage.append(view);
    const size = (w, h) => {
      if (!(w > 0 && h > 0)) return;
      card.classList.toggle("tall", h > w);
      view.style.setProperty("--ar", String(w / h));
    }; // an upright video fills the screen; a wide one is shown whole
    size(m.media.width, m.media.height);
    const seek = el("input", "mseek"),
      time = el("span", "mtime", `0:00 / ${clock(m.media.duration)}`);
    Object.assign(seek, { type: "range", min: "0", max: "1000", step: "1", value: "0" });
    seek.setAttribute("aria-label", "Position in the video");
    dock.append(ctl, seek);
    const pp = button("mb dk-pp", "Play", () => (v.paused ? play(true) : pause()), icon("play")),
      cc = button(
        "mb",
        "Captions",
        () => {
          pref.captions = !pref.captions;
          apply();
        },
        icon("cc"),
      ),
      pace = el("b", "mpace", "1x"),
      speed = button(
        "mb",
        "",
        () => {
          pref.speed = SPEEDS[(SPEEDS.indexOf(pref.speed) + 1) % SPEEDS.length];
          apply();
        },
        pace,
      ),
      loop = button(
        "mb",
        "Loop",
        () => {
          pref.loop = !pref.loop;
          apply();
        },
        icon("loop"),
      );
    const opts = button(
      "mb mmore",
      "Captions, speed and loop",
      () => {
        opts.setAttribute("aria-expanded", String(ctl.classList.toggle("more")));
      },
      el("b", "mpace", "\u22EF"),
    );
    opts.setAttribute("aria-expanded", "false");
    [cc, speed, loop].forEach((b) => b.classList.add("mopt"));
    const col = el("div", "mcol");
    col.append(cc, speed, loop, opts);
    ctl.append(pp, time, col);
    let track = null,
      userPaused = false,
      loaded = false,
      pressing = false,
      forced = false; // forced: you want sound, but the browser only lets this one start without it
    const words = () => {
      const c = track && pref.captions && track.activeCues,
        t = c ? [...c].map((x) => x.text).join("\n") : "";
      said.textContent = t;
      cap.hidden = !t;
    };
    if (m.captions && Array.isArray(m.captions.cues) && window.VTTCue) {
      track = v.addTextTrack("captions", "Captions", m.captions.lang || "en");
      track.mode = "hidden"; // timed by the browser, drawn by us: under a wide picture, clear of the title
      for (const [s, e, t] of m.captions.cues) {
        try {
          track.addCue(new VTTCue(s, e, t));
        } catch {
          /* one bad line never stops the rest */
        }
      }
      track.addEventListener("cuechange", words);
    } else {
      cc.disabled = true;
      cc.title = "This video has no captions";
      cc.setAttribute("aria-label", "This video has no captions");
    }
    const apply = () => {
      v.muted = pref.muted || forced;
      v.loop = pref.loop;
      if (!pressing) v.playbackRate = pref.speed;
      words();
      if (inView === card) sound();
      if (track) cc.setAttribute("aria-pressed", String(pref.captions));
      loop.setAttribute("aria-pressed", String(pref.loop));
      pace.textContent = `${pref.speed}x`;
      speed.setAttribute("aria-label", `Speed ${pref.speed} times. Tap to change`);
    };
    const drawn = () => {
      const on = !v.paused && !v.ended;
      if (card.classList.contains("playing") !== on) {
        card.classList.toggle("playing", on);
        if (card.__wake) card.__wake();
      }
      big.hidden = on;
      card.classList.toggle("paused", !on && loaded);
      if (inView === card) sound();
      if (!on) card.classList.remove("loading", "stalled");
      face(pp, on ? "pause" : "play", on ? "Pause" : "Play");
    };
    const tick = () => {
      const d = v.duration || m.media.duration || 0,
        t = loaded && v.readyState ? v.currentTime : at.get(m.ext_id) || 0;
      if (document.activeElement !== seek || !v.paused) seek.value = d ? String(Math.round((t / d) * 1000)) : "0";
      seek.style.setProperty("--p", String(seek.value / 1000));
      time.textContent = `${clock(t)} / ${clock(d)}`;
      seek.setAttribute("aria-valuetext", `${clock(t)} of ${clock(d)}`);
      if (loaded && v.readyState) at.set(m.ext_id, v.ended ? 0 : v.currentTime);
    };
    function load() {
      if (loaded) return;
      loaded = true;
      v.src = m.media.src;
      const t = at.get(m.ext_id);
      if (t)
        v.addEventListener(
          "loadedmetadata",
          () => {
            v.currentTime = t;
          },
          { once: true },
        );
    }
    async function play(asked) {
      if (asked) userPaused = forced = false;
      stage.querySelectorAll(".mfail").forEach((x) => x.remove());
      card.classList.remove("failed");
      if (live && live !== api) live.stop();
      live = api;
      load();
      apply();
      card.classList.toggle("loading", v.readyState < 2);
      big.hidden = true;
      try {
        await v.play();
      } catch (e) {
        if (!e || e.name !== "NotAllowedError" || v.muted || live !== api) return drawn(); // refused by the browser: the play button stays
        forced = true;
        apply();
        try {
          await v.play();
        } catch {
          drawn();
        } // refused with sound: without it, and the sound button says so
      }
    }
    function pause() {
      userPaused = true;
      v.pause();
    }
    v.addEventListener("loadedmetadata", () => size(v.videoWidth, v.videoHeight));
    let came = false;
    v.addEventListener("playing", () => {
      if (came) return;
      came = true;
      card.__wake();
    });
    v.addEventListener("emptied", () => {
      came = false;
    });
    v.addEventListener("waiting", () => card.classList.add("stalled"));
    ["playing", "canplay", "seeked"].forEach((t) =>
      v.addEventListener(t, () => card.classList.remove("loading", "stalled")),
    );
    ["play", "playing", "pause", "ended"].forEach((t) => v.addEventListener(t, drawn));
    ["timeupdate", "durationchange", "seeked"].forEach((t) => v.addEventListener(t, tick));
    v.addEventListener("error", () => {
      if (!loaded) return;
      loaded = false;
      v.removeAttribute("src");
      drawn();
      card.classList.add("failed");
      note("media error", m.source);
      failed(
        view,
        navigator.onLine === false
          ? "No connection. This video needs the internet."
          : "This video could not be loaded.",
        () => play(true),
      );
    });
    // Two quick taps on the picture move 10 seconds, back on the left and on on the right; beside the picture they still zoom. Sideways there is only skipping.
    const jump = el("span", "mskip");
    jump.hidden = true;
    view.append(jump);
    let jumpT = 0;
    const skip = (by) => {
      if (card.classList.contains("failed")) return;
      const d = v.duration || m.media.duration || 0,
        t = loaded && v.readyState ? v.currentTime : at.get(m.ext_id) || 0,
        next = Math.max(0, d ? Math.min(d, t + by) : t + by);
      at.set(m.ext_id, next);
      load();
      v.currentTime = next;
      tick();
      card.__wake(); /* the line shows where you landed */
      jump.textContent = by < 0 ? "\u221210s" : "+10s";
      jump.classList.toggle("on", by > 0);
      jump.hidden = false;
      clearTimeout(jumpT);
      jumpT = setTimeout(() => {
        jump.hidden = true;
      }, 700);
    };
    // The line answers only while its dot shows (a moment after a tap): a tap on it jumps there, and the dot can be dragged. Otherwise a finger passes through, so scrolling moves nothing.
    const bar = el("div", "mbar");
    bar.setAttribute("aria-hidden", "true");
    dock.append(bar); // the range itself takes no touch: it stays for keys and screen readers
    const where = (x) => {
      const r = seek.getBoundingClientRect();
      return Math.max(0, Math.min(1, (x - r.left - 7) / (r.width - 14)));
    };
    const to = (x) => {
      seek.value = String(Math.round(where(x) * 1000));
      seek.dispatchEvent(new Event("input"));
    };
    let held = null;
    bar.addEventListener("pointerdown", (e) => {
      if (!e.isPrimary) return;
      const r = seek.getBoundingClientRect(),
        dotX = r.left + 7 + ((r.width - 14) * seek.value) / 1000;
      held = { id: e.pointerId, x: e.clientX, y: e.clientY, dot: Math.abs(e.clientX - dotX) <= 24, moved: false };
      bar.classList.toggle("grab", held.dot); // only a grabbed dot keeps the finger from the card swipe
      if (held.dot) {
        try {
          bar.setPointerCapture(e.pointerId);
        } catch {
          /* works without */
        }
        card.__dot(true);
      }
    });
    bar.addEventListener("pointermove", (e) => {
      if (!held || e.pointerId !== held.id) return;
      if (Math.hypot(e.clientX - held.x, e.clientY - held.y) > 8) held.moved = true;
      if (held.dot && held.moved) to(e.clientX);
    });
    ["pointerup", "pointercancel"].forEach((t) =>
      bar.addEventListener(t, (e) => {
        if (!held || e.pointerId !== held.id) return;
        if (t === "pointerup" && !held.moved) to(e.clientX);
        held = null;
        bar.classList.remove("grab");
        card.__dot();
      }),
    );
    seek.addEventListener("input", () => {
      load();
      const d = v.duration || m.media.duration || 0;
      seek.style.setProperty("--p", String(seek.value / 1000));
      if (d) {
        v.currentTime = (seek.value / 1000) * d;
        at.set(m.ext_id, (seek.value / 1000) * d);
      }
    });
    gestures(view, {
      tap: () => {
        if (card.classList.contains("failed")) return;
        if (v.paused) play(true);
        else if (card.classList.contains("calm")) card.__wake(true);
        else pause();
      },
      twice: (e) => {
        const r = v.getBoundingClientRect();
        if (sideways()) skip(e.clientX < innerWidth / 2 ? -10 : 10);
        else if (e.clientY >= r.top && e.clientY <= r.bottom && e.clientX >= r.left && e.clientX <= r.right)
          skip(e.clientX < r.left + r.width / 2 ? -10 : 10);
        else zoom.flip();
      },
      hold: (on) => {
        if (on && v.paused) return false;
        pressing = on;
        rate.hidden = !on;
        v.playbackRate = on ? 2 : pref.speed;
      },
    });
    apply();
    tick();
    const api = {
      near: () => poster(v, m),
      rests: () => !v.paused && !v.ended && !card.classList.contains("loading"),
      quiet: () => ({
        muted: pref.muted || forced,
        on: !v.paused && !v.ended && !card.classList.contains("loading"),
        still: !big.hidden && !card.classList.contains("failed"),
      }), // still: the play mark is there
      start: () => {
        live = api;
        if (!userPaused && autoplayNow()) play(false);
      },
      hide: () => {
        v.pause();
      },
      sound: () => {
        if (forced) forced = false;
        else pref.muted = !pref.muted;
        apply();
      },
      muted: () => pref.muted || forced,
      stop: () => {
        v.pause();
        forced = false;
        if (loaded) {
          if (v.readyState) at.set(m.ext_id, v.ended ? 0 : v.currentTime);
          loaded = false;
          v.removeAttribute("src");
          v.load();
          drawn();
        }
        if (live === api) live = null;
      },
      busy: () => loaded,
    }; // the file's memory is given back
    return api;
  }
  const poster = (v, m) => {
    if (m.media.poster && !v.poster && !(navigator.connection && navigator.connection.saveData))
      v.poster = m.media.poster;
  };

  // The connection to YouTube's player is opened while its card is still coming up, so the player starts sooner. The browser drops an unused one after a few seconds: asked again, not more often.
  let earlyAt = -1e9;
  function early() {
    if (Date.now() - earlyAt < 10000) return;
    earlyAt = Date.now();
    const old = document.querySelector("link[data-yt]");
    if (old) old.remove();
    const l = el("link");
    l.rel = "preconnect";
    l.href = YT;
    l.dataset.yt = "";
    document.head.append(l);
  }

  // ---- YouTube: a cover first, then its own player, never restyled. It has its own controls, so we draw none; what is ours stands outside it, except one invisible strip to swipe on (the owner's choice).
  const sideways = () => turned || matchMedia("(orientation: landscape) and (pointer: coarse)").matches;
  function youtube(m, card, stage) {
    const box = el("div", `mtube${m.media.vertical ? " vertical" : ""}`),
      cover = button("mcover", `Play on YouTube: ${m.title}`, () => open(false), icon("play"));
    const grip = el("div", "mgrip");
    grip.setAttribute("aria-hidden", "true"); // an invisible place to swipe over the right edge of the player (media.css); the pager hears it like any other part of the card
    box.append(cover);
    stage.append(box);
    card.append(loud());
    // Sideways the player is the whole screen: two taps on the strip skip on, as YouTube's own do on the rest of it. Upright they zoom, beside the player.
    const flash = el("span", "mskip on");
    flash.hidden = true;
    card.append(flash);
    let flashT = 0;
    const twice = (e) => {
      if (!sideways()) return zoom.flip();
      const by = e.clientX < innerWidth / 2 ? -10 : 10;
      if (!jumpTo(by)) return;
      flash.textContent = by < 0 ? "\u221210s" : "+10s";
      flash.classList.toggle("on", by > 0);
      flash.hidden = false;
      clearTimeout(flashT);
      flashT = setTimeout(() => {
        flash.hidden = true;
      }, 700);
    };
    gestures(grip, { tap: () => card.__wake(), twice });
    gestures(card, {
      tap: () => card.__wake(),
      twice,
      not: "button, a, input, .mtube, .mabout, .rate, dialog",
    }); // in the dark space beside the player; taps on the player itself never reach us
    card.__fit = () => {
      const c = card.getBoundingClientRect(),
        s = stage.getBoundingClientRect(),
        b = box.getBoundingClientRect();
      if (!c.height) return;
      card.classList.toggle("tight", s.right > c.right - 40 && s.bottom - b.bottom < 104);
      card.style.setProperty("--under", `${b.bottom - c.top}px`);
      card.style.setProperty("--over", `${b.top - c.top}px`);
      {
        const foot = card.querySelector(".dk-foot");
        card.classList.add("headroom");
        if (!foot || foot.getBoundingClientRect().bottom > b.top - 4) card.classList.remove("headroom");
      } /* at the top only if it clears the player */
    }; // is there room under the player for the hint and Unmute
    let frame = null,
      soon = 0,
      deaf = () => {},
      mute = false,
      ask = () => {},
      jumpTo = () => {},
      player = null,
      tryT = 0; // mute: what this player does right now; pref.muted: what you want
    function listen(f, auto) {
      // no script of YouTube: one question to the frame, and only answers from that frame at YouTube's address are read
      let last = "",
        still = false,
        came = false,
        heard = false,
        asks = 0,
        poll = 0,
        late = 0;
      const tell = (o) => {
        if (f.contentWindow) f.contentWindow.postMessage(JSON.stringify({ id: 1, channel: "widget", ...o }), YT);
      };
      const ears = ytEars({
        sound: (muted) => {
          pref.muted = mute = muted;
          if (inView === card) sound();
        },
        refused: () => {
          if (auto && frame === f) {
            shut();
            open(true);
          }
        },
      });
      const got = (e) => {
        if (e.source !== f.contentWindow || e.origin !== YT || typeof e.data !== "string") return;
        let d;
        try {
          d = JSON.parse(e.data);
        } catch {
          return;
        }
        if (!heard) {
          heard = true;
          clearInterval(poll);
          tell({ event: "command", func: "addEventListener", args: ["onAutoplayBlocked"] });
          tell({ event: "command", func: "addEventListener", args: ["onStateChange"] });
          if (auto) late = setTimeout(ears.late, 6000);
        }
        ears.hear(d);
        if (typeof ears.muted() === "boolean") mute = ears.muted();
        const now = `${mute} ${ears.paused()} ${ears.playing()}`;
        if (now !== last) {
          last = now;
          if (inView === card) sound();
        }
        if (!came && ears.playing()) {
          came = true;
          card.__wake();
        }
        if (ears.stopped() !== still) {
          still = ears.stopped();
          card.__wake();
        }
      };
      addEventListener("message", got);
      player = ears;
      jumpTo = (by) => {
        const t = ears.time();
        if (t === null) return false;
        ears.moved(Math.max(0, t + by));
        tell({ event: "command", func: "seekTo", args: [Math.max(0, t + by), true] });
        return true;
      };
      ask = (off) => {
        // your tap here is the permission for sound: the browser passes it on to the frame
        const was = ears.paused(),
          order = (func) => tell({ event: "command", func, args: [] });
        if (!heard) {
          shut();
          return open(off);
        } // a player that never spoke: started again the way you want it
        order(off ? "mute" : "unMute");
        clearTimeout(tryT);
        if (!off && !was)
          tryT = setTimeout(() => {
            if (frame === f && ears.paused()) {
              pref.muted = mute = true;
              order("mute");
              order("playVideo");
              sound();
            }
          }, 1200); // refused all the same: it plays on without sound, and the buttons say so
      };
      deaf = () => {
        removeEventListener("message", got);
        clearInterval(poll);
        clearTimeout(late);
        clearTimeout(tryT);
        ask = () => {};
        jumpTo = () => {};
        player = null;
        deaf = () => {};
      };
      f.addEventListener("load", () => {
        clearInterval(poll);
        if (frame === f && !heard) {
          tell({ event: "listening" });
          poll = setInterval(() => {
            if (++asks > 10) clearInterval(poll);
            else tell({ event: "listening" });
          }, 500);
        }
      });
    }
    function open(muted, auto = false) {
      clearTimeout(soon);
      const src = ytSrc(m.media.id, { muted, origin: location.origin });
      if (!src) return failed(box, "This video link is not valid.", () => {});
      if (getOpt("youtube") === "off") return; // switched off a moment ago: this card is on its way out
      if (navigator.onLine === false)
        return failed(box, "No connection. This video needs the internet.", () => open(false));
      if (live && live !== api) live.stop();
      live = api;
      if (frame) return;
      frame = document.createElement("iframe");
      frame.title = `YouTube player: ${m.title}`;
      frame.referrerPolicy = "strict-origin-when-cross-origin"; // YouTube refuses to play without knowing which site embeds it; this frame alone sends the app's address (nothing else)
      frame.allow = "autoplay; encrypted-media; fullscreen; picture-in-picture";
      frame.allowFullscreen = true;
      frame.src = src;
      listen(frame, auto && !muted);
      const pic = cover.querySelector("img");
      box.replaceChildren(...(pic ? [pic.cloneNode()] : []), frame, grip);
      mute = muted;
      if (inView === card) sound();
      card.__wake(); // the picture stays under the player until it has drawn itself
    }
    function shut() {
      clearTimeout(soon);
      deaf();
      if (!frame) return;
      frame.remove();
      frame = null;
      box.replaceChildren(cover);
      if (live === api) live = null;
      if (inView === card) sound();
      card.__wake();
    }
    const api = {
      rests: () => !!frame && !(player && player.stopped()),
      quiet: () => ({
        always: !!frame,
        muted: frame ? mute : pref.muted,
        on: !!player && player.playing(),
        still: !!player && player.paused(),
      }),
      muted: () => (frame ? mute : pref.muted),
      sound: () => {
        const off = !(frame ? mute : pref.muted);
        pref.muted = off;
        if (frame) {
          mute = off;
          ask(off);
        }
        sound();
      },
      near: () => {
        if (
          getOpt("youtube") !== "off" &&
          navigator.onLine !== false &&
          !(navigator.connection && navigator.connection.saveData)
        )
          early();
        if (
          getOpt("youtube") === "off" ||
          cover.querySelector("img") ||
          !YT_ID.test(m.media.id) ||
          (navigator.connection && navigator.connection.saveData)
        )
          return;
        const i = el("img");
        i.alt = "";
        i.decoding = "async";
        i.addEventListener("error", () => i.remove());
        i.src = `https://i.ytimg.com/vi/${m.media.id}/hqdefault.jpg`;
        cover.prepend(i);
      },
      start: () => {
        live = api;
        clearTimeout(soon);
        const go = () => {
          if (live !== api) return;
          if (touching()) soon = setTimeout(go, 150);
          else open(pref.muted, true);
        };
        if (autoplayNow()) soon = setTimeout(go, 400);
      }, // not at once: touches on the player never reach us, so quick swipes would get stuck on it
      hide: shut,
      covered: shut,
      stop: () => {
        shut();
        if (live === api) live = null;
      },
      busy: () => !!frame,
    };
    return api;
  }

  // ---- A photo: shown whole, nothing on it. In the bigger view a tap opens it alone; two fingers open it anywhere and enlarge it in the same movement.
  function photo(m, card, stage) {
    const img = el("img", "mimg"),
      alt = m.summary ? `${m.title}. ${m.summary}` : m.title;
    img.alt = alt;
    img.decoding = "async";
    img.draggable = false;
    stage.append(img, el("p", "mwait", "Loading the photo"));
    const near = () => {
      if (img.src) return;
      stage.classList.add("loading");
      img.src = m.media.src;
    };
    ["load", "error"].forEach((t) => img.addEventListener(t, () => stage.classList.remove("loading")));
    img.addEventListener("error", () => {
      img.removeAttribute("src");
      failed(
        stage,
        navigator.onLine === false
          ? "No connection. This photo needs the internet."
          : "This photo could not be loaded.",
        near,
      );
    });
    const alone = (hint) =>
      viewer(m, alt, {
        hint,
        out: () => {
          if (zoom.on()) zoom.out();
        },
        word: zoom.on() ? "Double-tap to zoom out" : "Double-tap to close",
      });
    let two = null,
      open = null; // two fingers: how far apart they were, and the photo they opened
    const apart = (e) => {
      const [a, b] = e.touches;
      return {
        d: Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY) || 1,
        x: (a.clientX + b.clientX) / 2,
        y: (a.clientY + b.clientY) / 2,
      };
    };
    stage.addEventListener(
      "pointerdown",
      (e) => {
        if (!e.isPrimary && e.pointerType === "touch") {
          e.stopImmediatePropagation();
          onPinch();
        }
      },
      true,
    ); // before the taps below and the card swipe hear of it
    stage.addEventListener(
      "touchstart",
      (e) => {
        if (e.touches.length < 2) return;
        e.preventDefault();
        onPinch();
        two =
          e.touches.length === 2 && img.complete && img.naturalWidth && !stage.querySelector(".mfail")
            ? apart(e)
            : null;
      },
      { passive: false },
    );
    stage.addEventListener(
      "touchmove",
      (e) => {
        if (e.touches.length < 2) {
          if (open) e.preventDefault();
          return;
        }
        if (e.cancelable) e.preventDefault();
        e.stopPropagation();
        if (!two) return;
        const n = apart(e);
        if (!open && n.d / two.d > 1.06) open = alone(false);
        if (open) open.pinch(n.d / two.d, n.x, n.y);
      },
      { passive: false },
    );
    ["touchend", "touchcancel"].forEach((t) =>
      stage.addEventListener(t, (e) => {
        if (e.touches.length < 2) two = null;
        if (open) {
          if (e.cancelable) e.preventDefault();
          e.stopPropagation();
        }
        if (!e.touches.length && open) {
          open.lift();
          open = null;
        }
      }),
    );
    gestures(stage, {
      tap: () => {
        if (card.classList.contains("calm")) card.__wake();
        else if (zoom.on() && !stage.querySelector(".mfail")) alone(true);
      },
      twice: () => zoom.flip(),
    });
    return {
      near,
      rests: () => !stage.querySelector(".mfail, .mretry"),
      start: () => {
        near();
      },
      hide: () => {},
      stop: () => {},
      busy: () => false,
    };
  }

  return {
    card,
    enter: (a) => {
      if (inView && inView !== a && inView.__shut) inView.__shut();
      if (turned && a && !(a.querySelector(".mturn") && !a.classList.contains("tall"))) upright();
      const n = a && a.__m;
      inView = a;
      if (live && live !== n) live.stop();
      if (n && !(+a.dataset.slide > 0)) {
        n.near();
        if (live !== n) n.start();
        a.__arrive();
      }
      sound();
    }, // the card came into view
    near: (a) => {
      if (a && a.__m) a.__m.near();
    },
    covered: () => {
      if (live && live.covered) live.covered();
    }, // something of ours opens over the card: YouTube closes, a file plays on
    hidden: () => {
      if (live) live.hide();
    }, // the app went to the background: paused (YouTube: removed); you start it again yourself
    resting: () => !!inView && inView.classList.contains("calm") && !(+inView.dataset.slide > 0),
    sound: {
      muted: () => {
        const n = inView && inView.__m;
        return n && n.muted ? n.muted() : pref.muted;
      },
      toggle: () => {
        const n = inView && inView.__m;
        if (n && n.sound) n.sound();
      },
    },
    stop: () => {
      upright(true);
      if (live) live.stop();
      if (inView) inView.classList.remove("asks");
      live = inView = null;
    },
    playing: () => !!live && live.busy(),
  };
}

// One step back closes the photo and nothing else: full-screen reading behind it stays open. Listens from the start, so it hears the step before the reading view does.
let photoBack = null,
  sheetBack = null;
if (typeof addEventListener === "function")
  addEventListener("popstate", () => {
    if (sheetBack && !(history.state && history.state.sheet)) {
      const f = sheetBack;
      sheetBack = null;
      f();
    }
  }); // a photo's pulled-up words: one step back puts them away
if (typeof addEventListener === "function")
  addEventListener("popstate", (e) => {
    if (!photoBack) return;
    const f = photoBack;
    photoBack = null;
    e.stopImmediatePropagation();
    f();
  });

// Two fingers, the wheel or the buttons enlarge; one finger moves the enlarged picture. Two quick taps mean "out" here as everywhere: they close the photo and leave the bigger view (`out`). Back, Escape or the cross close only the photo.
export function viewer(m, alt, { out = () => {}, word = "", hint = true } = {}) {
  const d = el("dialog", "mview-full no-swipe"),
    img = el("img"),
    row = el("div", "mview-row"),
    pts = new Map();
  let k = 1,
    x = 0,
    y = 0,
    start = null,
    tapAt = 0,
    moved = false;
  d.setAttribute("aria-label", m.title);
  img.alt = alt;
  img.src = m.media.src;
  img.draggable = false;
  const place = () => {
    const mx = ((k - 1) * innerWidth) / 2,
      my = ((k - 1) * innerHeight) / 2;
    x = Math.max(-mx, Math.min(mx, x));
    y = Math.max(-my, Math.min(my, y));
    img.style.transform = `translate(${x}px, ${y}px) scale(${k})`;
    d.dataset.zoom = k.toFixed(2);
  };
  const zoom = (to, cx = innerWidth / 2, cy = innerHeight / 2) => {
    to = Math.max(1, Math.min(6, to));
    const f = to / k,
      ox = cx - innerWidth / 2,
      oy = cy - innerHeight / 2;
    x = ox - (ox - x) * f;
    y = oy - (oy - y) * f;
    k = to;
    place();
  };
  let after = null;
  const gone = () => {
    if (d.open) d.close();
    d.remove();
    if (after) after();
  }; // `after` waits for the step back to arrive: one step at a time
  const close = (then = null) => {
    if (!d.open) return;
    if (history.state && history.state.photo) {
      d.close();
      d.remove();
      after = then;
      history.back();
    } else {
      photoBack = null;
      after = then;
      gone();
    }
  };
  row.append(
    button("alt", "Zoom out", () => zoom(k / 1.6), document.createTextNode("\u2212")),
    button("alt", "Zoom in", () => zoom(k * 1.6), document.createTextNode("+")),
    button("alt", "Close the photo", () => close(), document.createTextNode("\u2715")),
  );
  d.append(img, el("p", "mview-credit", [m.credit, m.license].filter(Boolean).join(", ")), row);
  const spread = () => {
    const [a, b] = [...pts.values()];
    return { d: Math.hypot(a[0] - b[0], a[1] - b[1]) || 1, x: (a[0] + b[0]) / 2, y: (a[1] + b[1]) / 2 };
  };
  const begin = () => {
    start = pts.size === 2 ? { ...spread(), k } : null;
  };
  d.addEventListener("pointerdown", (e) => {
    if (e.target.closest("button")) return;
    pts.set(e.pointerId, [e.clientX, e.clientY]);
    moved = pts.size > 1;
    begin();
  });
  d.addEventListener("pointermove", (e) => {
    const was = pts.get(e.pointerId);
    if (!was) return;
    pts.set(e.pointerId, [e.clientX, e.clientY]);
    if (pts.size === 2 && start) {
      const s = spread();
      zoom((start.k * s.d) / start.d, s.x, s.y);
    } else if (pts.size === 1) {
      if (Math.hypot(e.clientX - was[0], e.clientY - was[1]) > 3) moved = true;
      if (k > 1) {
        x += e.clientX - was[0];
        y += e.clientY - was[1];
        place();
      }
    }
  });
  ["pointerup", "pointercancel"].forEach((t) =>
    d.addEventListener(t, (e) => {
      if (!pts.delete(e.pointerId)) return;
      begin();
      if (t === "pointercancel" || moved || pts.size) return;
      const now = performance.now();
      if (now - tapAt < 320) {
        tapAt = 0;
        close(out);
      } else tapAt = now;
    }),
  );
  d.addEventListener(
    "touchmove",
    (e) => {
      if (e.cancelable) e.preventDefault();
    },
    { passive: false },
  ); // as in pager.js: a tap right after a move must count
  d.addEventListener(
    "wheel",
    (e) => {
      e.preventDefault();
      zoom(k * (e.deltaY < 0 ? 1.2 : 1 / 1.2), e.clientX, e.clientY);
    },
    { passive: false },
  );
  d.addEventListener("cancel", (e) => {
    e.preventDefault();
    close();
  });
  history.pushState({ photo: 1 }, "");
  photoBack = gone;
  if (hint && word) {
    const t = el("p", "mview-hint", `Pinch to enlarge \u00B7 ${word}`);
    t.setAttribute("aria-hidden", "true");
    d.append(t);
    setTimeout(() => t.remove(), 2500);
  } // a screen reader has the buttons
  document.body.append(d);
  d.showModal();
  place();
  return {
    pinch: (by, cx, cy) => zoom(by, cx, cy),
    lift: () => {
      if (k < 1.05) close();
    },
  }; // the fingers that opened it still lie on the card: they enlarge it from there, and pinching back closes it
}

// The settings, shown on the Appearance page in the same style as its other choices.
export function mountMediaSettings(box) {
  const group = (title, hint, key, opts) => {
    const row = el("div", "row");
    row.setAttribute("role", "group");
    row.setAttribute("aria-label", title);
    box.append(el("h3", null, title));
    const draw = () =>
      row.replaceChildren(
        ...opts.map(([v, t]) => {
          const on = getOpt(key) === v,
            b = button(on ? "" : "alt", (on ? "\u2713 " : "") + t, () => {
              setOpt(key, v);
              draw();
              row.querySelector('[aria-pressed="true"]').focus();
            });
          b.setAttribute("aria-pressed", String(on));
          return b;
        }),
      );
    draw();
    box.append(el("p", "hint", hint), row);
  };
  group(
    "Video autoplay",
    "Videos start on their own, muted. On uses mobile data too. Even then, you tap to play while data saver or reduced motion is on.",
    "autoplay",
    [
      ["any", "On"],
      ["off", "Off"],
      ["wifi", "Wi-Fi only"],
    ],
  );
  group("YouTube videos", "They play in YouTube's own player, so YouTube sees what you watch there.", "youtube", [
    ["on", "On"],
    ["off", "Off"],
  ]);
}
