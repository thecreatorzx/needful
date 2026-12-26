// Video and photo cards for Learn, and the player. Files stream from the publisher's own servers; YouTube only through its own player in a frame (no YouTube script here).
// At most one thing plays. Everything is stopped when its card, its first part or the page is left, and when the app is hidden. All text goes in with textContent.
import { openSheet, safeHref } from "./feed.js";

// ---- Settings (this device only)
export const OPTS = { autoplay: ["wifi", "any", "off"], youtube: ["on", "off"] };
const memory = {};
export function getOpt(k) { let v = memory[k]; try { v = localStorage.getItem(`needful.${k}`) || v; } catch { /* private mode: kept in memory */ } return OPTS[k].includes(v) ? v : OPTS[k][0]; }
export function setOpt(k, v) { memory[k] = v; try { localStorage.setItem(`needful.${k}`, v); } catch { /* memory only */ } }

// Muted autoplay is allowed only when nothing speaks against it. An unknown connection (iPhone never says) counts as "not Wi-Fi": tap to play.
export function autoplayAllowed({ setting = "wifi", connection = null, saveData = false, reducedMotion = false, appMotion = "system", calm = false } = {}) {
  if (setting === "off" || saveData || reducedMotion || appMotion === "reduce" || calm) return false;
  return setting === "any" || connection === "wifi" || connection === "ethernet";
}
function autoplayNow() {
  const c = navigator.connection || {}, T = window.NeedfulTheme;
  return autoplayAllowed({ setting: getOpt("autoplay"), connection: c.type || null, saveData: !!c.saveData, reducedMotion: matchMedia("(prefers-reduced-motion: reduce)").matches,
    appMotion: T ? T.getOpt("motion") : "system", calm: !!T && T.getOpt("fx") === "calm" });
}

// ---- What the review means, in words. An unknown value (a newer cloud than this app) reads as not reviewed.
export const REVIEW = {
  transcript: { short: "Transcript reviewed", long: "Transcript reviewed: the summary was checked against the video's own captions. It does not prove the video is right." },
  image_caption: { short: "Image and caption reviewed", long: "Image and caption reviewed: the picture was looked at and the summary was checked against the publisher's caption." },
  title_only: { short: "Not reviewed: chosen by its title only", long: "Not reviewed: chosen by its title only. Nobody has watched it or read its words for you." } };
export const reviewOf = (m) => (Object.hasOwn(REVIEW, m.review) ? REVIEW[m.review] : REVIEW.title_only);

const YT_ID = /^[A-Za-z0-9_-]{11}$/;
export function ytSrc(id, { muted = false } = {}) {   // null for anything that is not a plain video id
  return YT_ID.test(id || "") ? `https://www.youtube-nocookie.com/embed/${id}?autoplay=1&mute=${muted ? 1 : 0}&playsinline=1&rel=0&cc_load_policy=1` : null;
}
export const clock = (s) => { s = Math.max(0, Math.floor(Number(s) || 0)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
export const SPEEDS = [1, 1.25, 1.5, 2, 0.75];

// ---- Drawing
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const ICONS = { play: "M8 5l11 7-11 7z", pause: "M7 5h3.5v14H7zM13.5 5H17v14h-3.5z", sound: "M4 9.5h4l5-4v13l-5-4H4zM16 9a4 4 0 0 1 0 6M18.5 6.5a8 8 0 0 1 0 11", muted: "M4 9.5h4l5-4v13l-5-4H4zM16.5 9.5l5 5M21.5 9.5l-5 5",
  loop: "M5 11V9a3 3 0 0 1 3-3h10M15 3l3 3-3 3M19 13v2a3 3 0 0 1-3 3H6M9 21l-3-3 3-3", full: "M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5", exit: "M9 4v5H4M20 9h-5V4M15 20v-5h5M4 15h5v5" };
function icon(name) {
  const NS = "http://www.w3.org/2000/svg", s = document.createElementNS(NS, "svg"), p = document.createElementNS(NS, "path");
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true"); s.setAttribute("focusable", "false"); s.setAttribute("class", `mi mi-${name}`); p.setAttribute("d", ICONS[name]); s.append(p); return s;
}
const button = (cls, label, fn, body) => { const b = el("button", cls); b.type = "button"; if (body) { b.append(body); b.setAttribute("aria-label", label); b.title = label; } else b.textContent = label; b.addEventListener("click", fn); return b; };
const face = (b, name, label) => { b.replaceChildren(icon(name)); b.setAttribute("aria-label", label); b.title = label; };

// A tap, two quick taps or a press and hold on the picture. While held, the finger belongs to the player: neither the card swipe nor the page swipe sees it move.
export function gestures(area, { tap, twice, hold }) {
  let timer = 0, tapT = 0, at = null, held = false, skip = false;
  const letGo = () => { clearTimeout(timer); if (held) { held = false; skip = true; setTimeout(() => { skip = false; }, 60); hold(false); } at = null; ON.forEach(([t, f]) => removeEventListener(t, f, true)); };
  const moved = (e) => { if (!at || e.pointerId !== at.id) return; if (held) e.stopPropagation(); else if (Math.hypot(e.clientX - at.x, e.clientY - at.y) > 7) clearTimeout(timer); };
  const lifted = (e) => { if (at && e.pointerId === at.id) letGo(); };
  const ON = [["pointermove", moved], ["pointerup", lifted], ["pointercancel", lifted]];   // on the window, before anyone else: once the card swipe takes the finger over, this area no longer hears of it
  area.addEventListener("pointerdown", (e) => { if (e.target.closest("button, input") || (e.pointerType === "mouse" && e.button)) return; letGo(); at = { id: e.pointerId, x: e.clientX, y: e.clientY }; ON.forEach(([t, f]) => addEventListener(t, f, true)); if (hold) timer = setTimeout(() => { held = hold(true) !== false; }, 450); });
  ["touchmove", "touchend"].forEach((t) => area.addEventListener(t, (e) => { if (held || skip) e.stopPropagation(); }, { passive: true }));
  area.addEventListener("contextmenu", (e) => e.preventDefault());
  area.addEventListener("click", (e) => {
    if (e.target.closest("button, input") || skip) return;
    if (tapT) { clearTimeout(tapT); tapT = 0; twice(); return; }
    tapT = setTimeout(() => { tapT = 0; tap(); }, 280);
  });
}

// ---- The player: one per page
export function createMedia({ save, onHide, onSkip, note = () => {} }) {
  const at = new Map();   // media id -> seconds, so leaving and coming back carries on where you were
  const pref = { muted: true, captions: true, speed: 1, loop: false };   // kept while the app is open
  let live = null;        // what is playing or ready to play
  let inView = null;      // the card in view

  // One card. `mine` = {helped} saved on this phone.
  function card(m, mine = {}) {
    const a = el("article", `post mpost m-${m.kind} ${m.media.type === "youtube" ? "tube" : "full"}`), video = m.kind === "video", yt = m.media.type === "youtube";
    a.addEventListener("click", (e) => e.stopPropagation());   // a tap here never opens the reading view of article cards
    const meta = el("div", "post-meta"), rv = reviewOf(m);
    meta.append(el("span", "post-slot", video ? "Video" : "Photo"), el("span", `badge ${m.review === "transcript" || m.review === "image_caption" ? "badge-primary" : "badge-not_checkable"}`, rv.short));
    const info = button("info", "About this post: source, licence and summary", () => track.scrollTo({ left: track.scrollLeft > 10 ? 0 : track.clientWidth, behavior: "auto" }), document.createTextNode("i"));
    meta.append(info);
    const title = el("h2", "post-title mtitle", m.title), track = el("div", "slides"), stagePart = el("section", "mpart"), stage = el("div", "mstage");
    stagePart.append(stage);
    track.append(stagePart, aboutPart(m, a, rv));
    const more = button("alt more-link", "Read more", () => { const s = track.lastChild, kids = [...s.children]; openSheet(m.title, kids, () => s.append(...kids)); }); more.hidden = true;
    const bar = el("div", "segments"); bar.append(el("span", "seg on"), el("span", "seg"));
    const say = el("p", "sr-only"); say.setAttribute("role", "status");
    const head = el("div", "mhead"); head.append(meta, title, el("p", "hint post-who", [m.credit, m.published].filter(Boolean).join(", ")));
    a.append(head, track, more, bar, acts(m, mine, a), say);
    track.addEventListener("scroll", () => {
      const idx = Math.round(track.scrollLeft / (track.clientWidth || 1)); if (!track.clientWidth || a.dataset.slide === String(idx)) return;
      a.dataset.slide = String(idx); [...bar.children].forEach((s, i) => s.classList.toggle("on", i <= idx));
      if (inView === a) idx ? a.__m.stop() : a.__m.start();   // reading the second part: the video waits
    }, { passive: true });
    const helped = () => { const b = a.querySelector(".mhelped"); if (b.getAttribute("aria-pressed") !== "true") b.click(); say.textContent = "Marked as helped"; flash(yt ? stage.lastChild : stage, "Helped"); };   // never over the YouTube player
    a.__m = yt ? youtube(m, stage, helped) : video ? player(m, stage, helped) : photo(m, stage, helped);
    if (yt) gestures(title, { tap: () => {}, twice: helped });
    return a;
  }

  // One button in the corner instead of a row: press it and drag onto an answer. A plain tap opens the answers to tap one (and keyboards work).
  function acts(m, mine, a) {
    const row = el("div", "post-acts react no-swipe"), list = el("div", "mopts"), NAMES = { helped: "Helped", meh: "Meh", no: "No" };
    const main = el("button", "mreact"); main.type = "button";
    let start = null, moved = false, wasOpen = false, over = null;
    const eat = (e) => { e.stopPropagation(); e.preventDefault(); };
    const outside = (e) => {   // that touch only closes the answers: it must not also pause the video or open the photo
      if (row.contains(e.target)) return;
      open(false); e.stopPropagation(); document.addEventListener("click", eat, { capture: true, once: true }); setTimeout(() => document.removeEventListener("click", eat, true), 600);
    };
    function open(on) {
      list.hidden = !on; row.classList.toggle("open", on); main.setAttribute("aria-expanded", String(on)); point(null);
      if (on) document.addEventListener("pointerdown", outside, true); else document.removeEventListener("pointerdown", outside, true);
    }
    function point(b) { if (over) over.classList.remove("over"); over = b; if (b) b.classList.add("over"); }
    const mark = (v) => {
      list.querySelectorAll("[data-v]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === v)));
      main.textContent = NAMES[v] || "React"; main.classList.toggle("chosen", !!NAMES[v]); main.setAttribute("aria-label", NAMES[v] ? `Your answer: ${NAMES[v]}. Change it` : "React: press and drag to an answer");
    };
    Object.entries(NAMES).forEach(([v, name]) => { const b = button(v === "helped" ? "mopt mhelped" : "mopt", name, () => { mark(v); save(m.ext_id, { helped: v }); open(false); }); b.dataset.v = v; list.append(b); });
    list.append(button("mopt", "Skip", () => { open(false); onSkip(a); }));
    ["pointerdown", "touchstart"].forEach((t) => row.addEventListener(t, (e) => e.stopPropagation(), { passive: true }));   // the card never turns under this finger
    main.addEventListener("pointerdown", (e) => { wasOpen = !list.hidden; start = { x: e.clientX, y: e.clientY }; moved = false; open(true); try { main.setPointerCapture(e.pointerId); } catch { /* a drag still ends on release */ } });
    main.addEventListener("pointermove", (e) => {
      if (!start) return; if (Math.hypot(e.clientX - start.x, e.clientY - start.y) > 10) moved = true;
      const hit = document.elementFromPoint(e.clientX, e.clientY), b = hit && hit.closest(".mopt"); point(b && list.contains(b) ? b : null);
    });
    main.addEventListener("pointerup", () => { if (!start) return; start = null; if (moved) { const b = over; open(false); if (b) b.click(); } else if (wasOpen) open(false); });
    main.addEventListener("pointercancel", () => { start = null; open(false); });
    main.addEventListener("click", (e) => { if (e.detail === 0) open(list.hidden); });   // keyboard and screen readers
    row.addEventListener("keydown", (e) => { if (e.key === "Escape") { open(false); main.focus(); } });
    row.append(list, main); open(false); mark(mine.helped || "");
    return row;
  }

  function aboutPart(m, a, rv) {   // the second part: where it comes from, the licence, the summary, how it was reviewed
    const s = el("section", "slide mabout"), said = el("p", "hint"); s.tabIndex = 0; said.setAttribute("role", "status");
    if (m.summary) s.append(el("h3", null, "Summary"), el("p", "body", m.summary)); else s.append(el("p", "body", "No summary: it would have to be a guess."));
    s.append(el("p", "mline", rv.long));
    const line = (k, v, href) => { const p = el("p", "mline"); p.append(el("strong", null, k + " ")); if (href && safeHref(href)) { const l = el("a", null, v); l.href = href; l.target = "_blank"; l.rel = "noopener noreferrer"; p.append(l); } else p.append(document.createTextNode(v)); return p; };
    s.append(line("Source:", [m.credit, m.published].filter(Boolean).join(", ")), line("Licence:", m.license || "not given", m.license_url));
    if (m.media.type === "youtube") s.append(el("p", "hint", "Plays in YouTube's own player, so YouTube sees that you watch it. Switch YouTube off in Appearance."));
    const row = el("div", "mrow"), open = el("a", "button alt mbtn", "Open source");
    if (safeHref(m.url)) open.href = m.url; open.target = "_blank"; open.rel = "noopener noreferrer";
    row.append(open, button("alt", "Share", async () => {
      try { if (navigator.share) await navigator.share({ title: m.title, url: m.url }); else { await navigator.clipboard.writeText(m.url); said.textContent = "Link copied"; } }
      catch (e) { if (!e || e.name !== "AbortError") said.textContent = "Could not share. Use Open source and copy the link there."; }
    }), button("alt", "Hide", () => { save(m.ext_id, { hidden: true }); onHide(a); }));
    s.append(row, said);
    return s;
  }

  function flash(stage, text) { const f = el("span", "mflash", text); f.setAttribute("aria-hidden", "true"); stage.append(f); setTimeout(() => f.remove(), 700); }
  function failed(stage, text, again) { stage.querySelectorAll(".mfail").forEach((x) => x.remove()); const b = el("div", "mfail"); b.append(el("p", null, text), button("alt", "Try again", () => { b.remove(); again(); })); stage.append(b); }

  // ---- A video file with our own controls
  function player(m, stage, helped) {
    const v = document.createElement("video"), big = button("mbig", "Play", () => play(true), icon("play")), rate = el("span", "mrate", "2x"), wrap = el("div", "mplayer"), view = el("div", "mview");
    v.playsInline = true; v.setAttribute("playsinline", ""); v.preload = "none"; v.muted = true; v.setAttribute("aria-label", m.title); v.tabIndex = -1; v.disableRemotePlayback = true;
    rate.hidden = true; view.append(v, big, rate);
    const seek = el("input", "mseek"), time = el("span", "mtime", `0:00 / ${clock(m.media.duration)}`), bar = el("div", "mbar"), row = el("div", "mctl");
    Object.assign(seek, { type: "range", min: "0", max: "1000", step: "1", value: "0" }); seek.setAttribute("aria-label", "Position in the video");
    const pp = button("mb", "Play", () => (v.paused ? play(true) : pause()), icon("play")), mute = button("mb", "", () => { pref.muted = !pref.muted; apply(); }, icon("muted")),
      cc = button("mb mtext", "Captions", () => { pref.captions = !pref.captions; apply(); }, document.createTextNode("CC")), speed = button("mb mtext", "", () => { pref.speed = SPEEDS[(SPEEDS.indexOf(pref.speed) + 1) % SPEEDS.length]; apply(); }, document.createTextNode("1x")),
      loop = button("mb", "Loop", () => { pref.loop = !pref.loop; apply(); }, icon("loop")), full = button("mb", "Full screen", () => fullscreen(), icon("full"));
    const extra = button("mb mmore", "More controls", () => extra.setAttribute("aria-expanded", String(wrap.classList.toggle("more"))), document.createTextNode("\u22ef")), top = el("div", "mtop");
    extra.setAttribute("aria-expanded", "false"); top.append(mute, extra);   // sound stays at hand; the rest opens from the dots, so the picture keeps the room
    bar.append(seek, time); row.append(pp, cc, speed, loop, full); wrap.append(view, top, row, bar); stage.append(wrap);
    let track = null, userPaused = false, loaded = false, pressing = false;
    if (m.captions && Array.isArray(m.captions.cues) && window.VTTCue) {
      track = v.addTextTrack("captions", "Captions", m.captions.lang || "en");
      for (const [s, e, t] of m.captions.cues) { try { const c = new VTTCue(s, e, t); c.snapToLines = false; c.line = 45; c.position = 50; c.size = 90; track.addCue(c); } catch { /* one bad line never stops the rest */ } }
    } else { cc.disabled = true; cc.title = "This video has no captions"; cc.setAttribute("aria-label", "This video has no captions"); }
    const apply = () => {
      v.muted = pref.muted; v.loop = pref.loop; if (!pressing) v.playbackRate = pref.speed; if (track) track.mode = pref.captions ? "showing" : "hidden";
      face(mute, pref.muted ? "muted" : "sound", pref.muted ? "Turn sound on" : "Mute"); mute.setAttribute("aria-pressed", String(!pref.muted));
      if (track) cc.setAttribute("aria-pressed", String(pref.captions)); loop.setAttribute("aria-pressed", String(pref.loop)); speed.textContent = `${pref.speed}x`; speed.setAttribute("aria-label", `Speed ${pref.speed} times. Tap to change`);
    };
    const drawn = () => { const on = !v.paused && !v.ended; big.hidden = on; face(pp, on ? "pause" : "play", on ? "Pause" : "Play"); };
    const tick = () => { const d = v.duration || m.media.duration || 0; if (document.activeElement !== seek || !v.paused) seek.value = d ? String(Math.round(v.currentTime / d * 1000)) : "0"; time.textContent = `${clock(v.currentTime)} / ${clock(d)}`; seek.setAttribute("aria-valuetext", `${clock(v.currentTime)} of ${clock(d)}`); if (loaded) at.set(m.ext_id, v.ended ? 0 : v.currentTime); };
    function load() { if (loaded) return; loaded = true; v.src = m.media.src; const t = at.get(m.ext_id); if (t) v.addEventListener("loadedmetadata", () => { v.currentTime = t; }, { once: true }); }
    async function play(asked) { if (asked) userPaused = false; stage.querySelectorAll(".mfail").forEach((x) => x.remove()); if (live && live !== api) live.stop(); live = api; load(); apply(); try { await v.play(); } catch { drawn(); } }   // refused by the browser: the play button stays
    function pause() { userPaused = true; v.pause(); }
    function fullscreen() {
      if (document.fullscreenElement) return void document.exitFullscreen();
      if (wrap.requestFullscreen) wrap.requestFullscreen().catch(() => {}); else if (v.webkitEnterFullscreen) { load(); v.webkitEnterFullscreen(); }   // iPhone: only the video itself can go full screen
    }
    wrap.addEventListener("fullscreenchange", () => { const on = document.fullscreenElement === wrap; face(full, on ? "exit" : "full", on ? "Leave full screen" : "Full screen"); });
    ["pointerdown", "touchstart"].forEach((t) => wrap.addEventListener(t, (e) => { if (document.fullscreenElement) e.stopPropagation(); }, { passive: true }));   // full screen: a swipe must not turn the card behind it
    v.addEventListener("loadedmetadata", () => v.classList.toggle("tall", v.videoHeight > v.videoWidth));   // an upright video fills the screen; a wide one is shown whole
    ["play", "playing", "pause", "ended"].forEach((t) => v.addEventListener(t, drawn)); ["timeupdate", "durationchange", "seeked"].forEach((t) => v.addEventListener(t, tick));
    v.addEventListener("error", () => { if (!loaded) return; loaded = false; v.removeAttribute("src"); drawn(); note("media error", m.source); failed(view, navigator.onLine === false ? "No connection. This video needs the internet." : "This video could not be loaded.", () => play(true)); });
    let grab = null;   // a finger on the position bar: when it turns out to be an up or down swipe, the video stays where it was
    seek.addEventListener("pointerdown", (e) => { grab = { x: e.clientX, y: e.clientY, t: loaded && v.readyState ? v.currentTime : at.get(m.ext_id) || 0, off: false }; });
    seek.addEventListener("pointermove", (e) => { if (!grab || grab.off) return; const dy = Math.abs(e.clientY - grab.y); if (dy < 8 || dy < Math.abs(e.clientX - grab.x)) return; grab.off = true; if (loaded) v.currentTime = grab.t; at.set(m.ext_id, grab.t); seek.blur(); tick(); });
    seek.addEventListener("input", () => { if (grab && grab.off) return tick(); load(); const d = v.duration || m.media.duration || 0; if (d) { v.currentTime = seek.value / 1000 * d; at.set(m.ext_id, v.currentTime); } });
    gestures(view, { tap: () => (v.paused ? play(true) : pause()), twice: helped, hold: (on) => { if (on && v.paused) return false; pressing = on; rate.hidden = !on; v.playbackRate = on ? 2 : pref.speed; } });
    apply();
    const api = { near: () => poster(v, m), start: () => { live = api; if (!userPaused && autoplayNow()) { pref.muted = true; play(false); } },
      hide: () => { v.pause(); },
      stop: () => { v.pause(); if (loaded) { loaded = false; at.set(m.ext_id, v.ended ? 0 : v.currentTime); v.removeAttribute("src"); v.load(); drawn(); } if (live === api) live = null; }, busy: () => loaded };   // the file's memory is given back
    return api;
  }
  const poster = (v, m) => { if (m.media.poster && !v.poster && !(navigator.connection && navigator.connection.saveData)) v.poster = m.media.poster; };

  // ---- YouTube: a cover first, then its own player, never covered or restyled. Our buttons and the swipe area are outside it.
  function youtube(m, stage, helped) {
    const box = el("div", `mtube${m.media.vertical ? " vertical" : ""}`), cover = button("mcover", `Play on YouTube: ${m.title}`, () => open(false), icon("play")), below = el("div", "mswipe");
    const close = button("alt", "Close player", () => { shut(); cover.focus({ preventScroll: true }); }); close.hidden = true;
    below.append(el("p", "hint", "Swipe here for the next card"), close);
    box.append(cover); stage.append(box, below); stage.classList.add("tube");
    let frame = null;
    function open(muted) {
      const src = ytSrc(m.media.id, { muted }); if (!src) return failed(box, "This video link is not valid.", () => {});
      if (getOpt("youtube") === "off") return;   // switched off a moment ago: this card is on its way out
      if (navigator.onLine === false) return failed(box, "No connection. This video needs the internet.", () => open(false));
      if (live && live !== api) live.stop(); live = api;
      if (frame) return;
      frame = document.createElement("iframe"); frame.title = `YouTube player: ${m.title}`;
      frame.referrerPolicy = "strict-origin-when-cross-origin";   // YouTube refuses to play without knowing which site embeds it; this frame alone sends the app's address (nothing else)
      frame.allow = "autoplay; encrypted-media; fullscreen; picture-in-picture"; frame.allowFullscreen = true; frame.src = src;
      box.replaceChildren(frame); close.hidden = false;
    }
    function shut() { if (!frame) return; frame.remove(); frame = null; box.replaceChildren(cover); close.hidden = true; if (live === api) live = null; }
    gestures(below, { tap: () => {}, twice: helped });
    const api = { near: () => { if (getOpt("youtube") === "off" || cover.querySelector("img") || !YT_ID.test(m.media.id) || (navigator.connection && navigator.connection.saveData)) return; const i = el("img"); i.alt = ""; i.decoding = "async"; i.addEventListener("error", () => i.remove()); i.src = `https://i.ytimg.com/vi/${m.media.id}/hqdefault.jpg`; cover.prepend(i); },
      start: () => { live = api; if (autoplayNow()) open(true); }, hide: shut, covered: shut, stop: () => { shut(); if (live === api) live = null; }, busy: () => !!frame };
    return api;
  }

  // ---- A photo, and its full-screen view with zoom
  function photo(m, stage, helped) {
    const img = el("img", "mimg"), alt = m.summary ? `${m.title}. ${m.summary}` : m.title, open = button("mb mzoom", "Open the photo full screen", () => viewer(m, alt), icon("full"));
    img.alt = alt; img.decoding = "async"; img.draggable = false; stage.append(img, open);
    const near = () => { if (img.src) return; img.src = m.media.src; };
    img.addEventListener("error", () => { img.removeAttribute("src"); failed(stage, navigator.onLine === false ? "No connection. This photo needs the internet." : "This photo could not be loaded.", near); });
    gestures(stage, { tap: () => { if (!stage.querySelector(".mfail")) viewer(m, alt); }, twice: helped });
    return { near, start: () => { near(); }, hide: () => {}, stop: () => {}, busy: () => false };
  }

  return { card,
    enter: (a) => { const n = a && a.__m; inView = a; if (live && live !== n) live.stop(); if (n && !(+a.dataset.slide > 0)) { n.near(); if (live !== n) n.start(); } },   // the card came into view
    near: (a) => { if (a && a.__m) a.__m.near(); },
    covered: () => { if (live && live.covered) live.covered(); },   // something of ours opens over the card: YouTube closes, a file plays on
    hidden: () => { if (live) live.hide(); },   // the app went to the background: paused (YouTube: removed); you start it again yourself
    stop: () => { if (live) live.stop(); live = inView = null; }, playing: () => !!live && live.busy() };
}

// One step back closes the photo and nothing else: full-screen reading behind it stays open. Listens from the start, so it hears the step before the reading view does.
let photoBack = null;
if (typeof addEventListener === "function") addEventListener("popstate", (e) => { if (!photoBack) return; const f = photoBack; photoBack = null; e.stopImmediatePropagation(); f(); });

// Pinch, double-tap, wheel or the buttons zoom; one finger moves the zoomed picture. Back, Escape or the cross closes it.
export function viewer(m, alt) {
  const d = el("dialog", "mview-full no-swipe"), img = el("img"), row = el("div", "mview-row"), pts = new Map();
  let k = 1, x = 0, y = 0, start = null, tapAt = 0, moved = false;
  d.setAttribute("aria-label", m.title); img.alt = alt; img.src = m.media.src; img.draggable = false;
  const place = () => { const mx = (k - 1) * innerWidth / 2, my = (k - 1) * innerHeight / 2; x = Math.max(-mx, Math.min(mx, x)); y = Math.max(-my, Math.min(my, y)); img.style.transform = `translate(${x}px, ${y}px) scale(${k})`; d.dataset.zoom = k.toFixed(2); };
  const zoom = (to, cx = innerWidth / 2, cy = innerHeight / 2) => { to = Math.max(1, Math.min(6, to)); const f = to / k, ox = cx - innerWidth / 2, oy = cy - innerHeight / 2; x = ox - (ox - x) * f; y = oy - (oy - y) * f; k = to; place(); };
  const gone = () => { if (d.open) d.close(); d.remove(); };
  const close = () => { if (!d.open) return; gone(); if (history.state && history.state.photo) history.back(); else photoBack = null; };
  row.append(button("alt", "Zoom out", () => zoom(k / 1.6), document.createTextNode("\u2212")), button("alt", "Zoom in", () => zoom(k * 1.6), document.createTextNode("+")), button("alt", "Close the photo", close, document.createTextNode("\u2715")));
  d.append(img, el("p", "mview-credit", [m.credit, m.license].filter(Boolean).join(", ")), row);
  const spread = () => { const [a, b] = [...pts.values()]; return { d: Math.hypot(a[0] - b[0], a[1] - b[1]) || 1, x: (a[0] + b[0]) / 2, y: (a[1] + b[1]) / 2 }; };
  const begin = () => { start = pts.size === 2 ? { ...spread(), k } : null; };
  d.addEventListener("pointerdown", (e) => { if (e.target.closest("button")) return; pts.set(e.pointerId, [e.clientX, e.clientY]); moved = pts.size > 1; begin(); });
  d.addEventListener("pointermove", (e) => {
    const was = pts.get(e.pointerId); if (!was) return; pts.set(e.pointerId, [e.clientX, e.clientY]);
    if (pts.size === 2 && start) { const s = spread(); zoom(start.k * s.d / start.d, s.x, s.y); }
    else if (pts.size === 1) { if (Math.hypot(e.clientX - was[0], e.clientY - was[1]) > 3) moved = true; if (k > 1) { x += e.clientX - was[0]; y += e.clientY - was[1]; place(); } }
  });
  ["pointerup", "pointercancel"].forEach((t) => d.addEventListener(t, (e) => {
    if (!pts.delete(e.pointerId)) return; begin();
    if (t === "pointercancel" || moved || pts.size) return;
    const now = performance.now(); if (now - tapAt < 320) { tapAt = 0; zoom(k > 1 ? 1 : 2.5, e.clientX, e.clientY); } else tapAt = now;
  }));
  d.addEventListener("wheel", (e) => { e.preventDefault(); zoom(k * (e.deltaY < 0 ? 1.2 : 1 / 1.2), e.clientX, e.clientY); }, { passive: false });
  d.addEventListener("cancel", (e) => { e.preventDefault(); close(); });
  history.pushState({ photo: 1 }, ""); photoBack = gone;
  document.body.append(d); d.showModal(); place();
}

// The settings, shown on the Appearance page in the same style as its other choices.
export function mountMediaSettings(box) {
  const group = (title, hint, key, opts) => {
    const row = el("div", "row"); row.setAttribute("role", "group"); row.setAttribute("aria-label", title);
    const draw = () => row.replaceChildren(...opts.map(([v, t]) => { const on = getOpt(key) === v, b = button(on ? "" : "alt", (on ? "\u2713 " : "") + t, () => { setOpt(key, v); draw(); row.querySelector('[aria-pressed="true"]').focus(); }); b.setAttribute("aria-pressed", String(on)); return b; }));
    draw(); box.append(el("p", "hint", hint), row);
  };
  group("Video autoplay", "Play videos by themselves, without sound. If the phone does not say that it is on Wi-Fi, or saves data, or motion is reduced, you tap to play", "autoplay", [["wifi", "Wi-Fi only"], ["any", "Any network"], ["off", "Off"]]);
  group("YouTube videos", "YouTube videos in Learn. They play in YouTube's own player, so YouTube sees what you watch there", "youtube", [["on", "On"], ["off", "Off"]]);
}
