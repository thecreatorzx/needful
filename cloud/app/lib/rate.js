// The Rate button of a Learn card, and the small drawings around it. Press it and drag onto an answer, or tap it and then tap an answer; keys work too.
// The answers open as a fan over our own cards. On a YouTube card nothing may lie on the player, so there they open in the strip under it (or beside it when the phone is turned).
const NS = "http://www.w3.org/2000/svg",
  OPEN = 58;
const ICONS = {
  turn: "M9.900 4.200l9.900 9.900-5.700 5.700-9.900-9.900zM15 2.500a7 7 0 0 1 6.500 6.500M15 2.500l2.800-.3M15 2.500l1 2.600M9 21.500a7 7 0 0 1-6.500-6.500M9 21.500l-2.800.3M9 21.500l-1-2.600",
  muted: "M4 9.5v5h3.5L12 18.5v-13L7.5 9.5zM16 9.5l5 5m0-5l-5 5",
  sound: "M4 9.5v5h3.5L12 18.5v-13L7.5 9.5zM15.5 9.5a3.6 3.6 0 0 1 0 5M18 7a7.2 7.2 0 0 1 0 10",
  cc: "M6.5 5h11A3.5 3.5 0 0 1 21 8.500v7a3.5 3.5 0 0 1-3.500 3.500h-11A3.5 3.5 0 0 1 3 15.500v-7A3.5 3.5 0 0 1 6.500 5zM10.500 10.200a2.300 2.300 0 1 0 0 3.600M17 10.200a2.300 2.300 0 1 0 0 3.600",
  loop: "M17 3l3.500 3.500L17 10M20 6.500H8a4.500 4.500 0 0 0-4.500 4.500v.5M7 21l-3.500-3.500L7 14M4 17.500h12a4.500 4.500 0 0 0 4.500-4.500v-.5",
  up: "M5.500 14.500L12 8.500l6.500 6",
  star: "M12 3.500l2.600 5.300 5.900.9-4.250 4.150 1 5.850L12 16.900l-5.250 2.800 1-5.850L3.500 9.700l5.900-.9z",
  right: "M9.500 6l6 6-6 6",
  left: "M14.500 6l-6 6 6 6",
  zoom: "M14 4h6v6M20 4l-6.500 6.500M10 20H4v-6M4 20l6.500-6.500",
  zoomout: "M20 4l-6 6M14 5v5h5M4 20l6-6M5 14h5v5",
  helped: "M5 12.500l4.500 4.500L19 7.500",
  meh: "M4.500 13.500c2.500-4 5-4 7.500-1.500s5 2.500 7.500-1.500",
  no: "M6.500 6.500l11 11m0-11l-11 11",
  skip: "M5 6l7 6-7 6zM13 6l7 6-7 6z",
  play: "M8 5.500l11 6.500-11 6.500z",
  pause: "M8 5.500v13M16 5.500v13",
  ext: "M14 4h6v6M20 4l-9 9M18 14v5H5V6h5",
  share: "M12 15V4M8 7.500L12 3.500l4 4M5 12v8h14v-8",
  hide: "M4 4l16 16M9 6.500A9 9 0 0 1 12 6c6 0 9.500 6 9.500 6a17 17 0 0 1-3 3.500M6 8a16 16 0 0 0-3.500 4S6 18 12 18a9 9 0 0 0 3.500-.7",
};
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
};
const svg = (tag, at = {}) => {
  const e = document.createElementNS(NS, tag);
  Object.entries(at).forEach(([k, v]) => e.setAttribute(k, v));
  return e;
};
export function icon(name) {
  const s = svg("svg", { viewBox: "0 0 24 24", "aria-hidden": "true", focusable: "false", class: `mi mi-${name}` });
  s.append(svg("path", { d: ICONS[name] }));
  return s;
}
const NAMES = { helped: "Helped", meh: "Meh", no: "No", skip: "Skip", skipped: "Skipped" };
const polar = (r, deg, cx, cy) => {
  const t = (deg * Math.PI) / 180;
  return [cx + r * Math.cos(t), cy - r * Math.sin(t)];
};
const START = 82,
  STEP = 26;
// Which answer a finger lies on, measured from the middle of the button; -1 for none. Generous: the direction counts, not the exact shape.
export function fanAt(dx, dy, n) {
  const r = Math.hypot(dx, dy);
  if (r < 42 || r > 320) return -1;
  const a = ((Math.atan2(-dy, dx) * 180) / Math.PI + 360) % 360;
  return a < 58 || a > START + STEP * n + 16 ? -1 : Math.max(0, Math.min(n - 1, Math.floor((a - START) / STEP)));
}
export function bandAt(dx, room, n) {
  const s = (room - OPEN - 6) / 4,
    k = Math.floor((-dx - OPEN) / s);
  return -dx < 46 || k >= n ? -1 : Math.max(0, k);
}

// Whole for a moment (body.ratefull), then only a small mark: an arrow, or the answer you gave. This belongs to the page, not to one card, so turning cards never brings the big button back.
let restT = 0,
  openNow = null;
const whole = () => document.body.classList.contains("ratefull"),
  rest = () => {
    clearTimeout(restT);
    if (!openNow) document.body.classList.remove("ratefull");
  };
export function showRate(ms) {
  clearTimeout(restT);
  document.body.classList.add("ratefull");
  restT = setTimeout(rest, ms);
}
const AGAIN = 3000; // how long it stays when you asked for it and then do nothing
export const closeRate = () => {
  if (openNow) openNow();
};
export const rating = () => !!openNow;

// options: the answers in order, from the one nearest the thumb. pick(v) is called with the answer chosen.
export function createRate({ value = "", options = ["helped", "meh", "no", "skip"], pick }) {
  const box = el("div", "rate no-swipe"),
    layer = el("div", "fan"),
    main = el("button", "alt ratebtn"),
    word = el("p", "fan-word"),
    hint = el("p", "fan-hint"),
    thumb = el("i", "fan-thumb"),
    art = svg("svg", { class: "fan-art", "aria-hidden": "true" });
  main.type = "button";
  layer.hidden = true;
  layer.setAttribute("role", "group");
  layer.setAttribute("aria-label", "Your answer");
  let now = value,
    start = null,
    moved = false,
    waking = false,
    wasOpen = false,
    over = -1,
    G = null,
    shapes = [],
    line = null;
  const btns = options.map((v) => {
    const b = el("button", "alt fopt");
    b.type = "button";
    b.dataset.v = v;
    b.append(icon(v), el("span", null, NAMES[v]));
    b.addEventListener("click", (e) => choose(v, e.detail === 0));
    return b;
  });
  layer.append(art, word, hint, ...btns, thumb);
  box.append(layer, main);
  const isOpen = () => !layer.hidden;
  function face(mode) {
    // "" closed, "tap" waiting for a second tap, "drag" the finger is on its way
    box.classList.toggle("open", !!mode);
    box.dataset.mode = mode;
    const got = NAMES[now];
    main.classList.toggle("chosen", !mode && !!got);
    main.setAttribute("aria-expanded", String(!!mode));
    main.replaceChildren(
      ...(mode === "tap"
        ? [icon("no")]
        : mode
          ? []
          : got
            ? [icon(now === "skipped" ? "skip" : now), el("span", null, got)]
            : [icon("star"), el("span", null, "Rate")]),
    );
    main.setAttribute(
      "aria-label",
      mode
        ? "Close the answers"
        : got
          ? `${got}. Your answer. Change it`
          : "Rate this card: press and drag to an answer, or tap",
    );
    btns.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === now)));
  }
  function measure() {
    // where the button is on this card right now, and how much room the answers have
    const c = box.getBoundingClientRect(),
      m = main.getBoundingClientRect(),
      bar = document.querySelector(".feedbar"),
      stage =
        box.parentElement && box.parentElement.matches('.tube:not([data-slide="1"])')
          ? box.parentElement.querySelector(".mstage").getBoundingClientRect()
          : null;
    G = { w: c.width, h: c.height, cx: m.x - c.x + m.width / 2, cy: m.y - c.y + m.height / 2, mode: "fan" };
    const br = bar && bar.getBoundingClientRect(),
      under = !!br && br.top - c.y > G.cy; // the filter: at the foot on an upright phone, else on top
    G.R = Math.max(130, Math.min(172, G.cy - (br && !under ? br.bottom - c.y : 0) - 4)); // a low screen: a smaller fan, clear of a filter above
    if (stage && stage.right < c.right - 40)
      Object.assign(G, { mode: "rail", x0: stage.right - c.x + 6, y0: Math.max(48, stage.y - c.y + 4), y1: G.cy - 36 });
    else if (stage)
      Object.assign(G, {
        mode: "band",
        y0: stage.bottom - c.y + 5,
        y1: under ? Math.min(G.h - 5, br.top - c.y - 3) : G.h - 5,
      });
    G.cols = (G.y1 - G.y0) / options.length < 40 ? 2 : 1;
    G.row = (G.y1 - G.y0) / Math.ceil(options.length / G.cols); // rail: two by two when four would not fit above each other
  }
  function draw() {
    const { w, h, cx, cy, mode } = G,
      n = options.length;
    layer.dataset.shape = mode;
    layer.style.setProperty("--cx", `${cx}px`);
    layer.style.setProperty("--cy", `${cy}px`);
    art.setAttribute("width", w);
    art.setAttribute("height", h);
    art.replaceChildren();
    shapes = [];
    let group = art;
    if (mode === "band") {
      const id = `rb${Math.random().toString(36).slice(2)}`,
        cp = svg("clipPath", { id });
      cp.append(svg("rect", { x: 0, y: G.y0, width: cx, height: Math.max(0, G.y1 - G.y0) }));
      group = svg("g", { "clip-path": `url(#${id})` });
      art.append(cp, group);
    }
    options.forEach((v, k) => {
      const p = svg("path", { "fill-rule": "evenodd" });
      p.addEventListener("click", () => choose(v));
      group.append(p);
      shapes.push(p);
    });
    line = null;
    if (mode === "fan") {
      line = svg("path", { class: "fan-line" });
      art.append(line);
    }
    word.style.top = `${Math.max(44, cy - 272)}px`;
    hint.style.top = `${Math.max(44, cy - 222)}px`;
    for (let k = 0; k < n; k++) shape(k);
  }
  function shape(k) {
    const { cx, cy, mode } = G,
      on = k === over,
      f = (p) => p.map((x) => x.toFixed(1)).join(" ");
    let d, x, y;
    if (mode === "fan") {
      const a0 = START + k * STEP,
        a1 = a0 + STEP - 1.5,
        R = G.R + (on ? 18 : 0),
        r = 54;
      d = `M${f(polar(R, a0, cx, cy))}A${R} ${R} 0 0 0 ${f(polar(R, a1, cx, cy))}L${f(polar(r, a1, cx, cy))}A${r} ${r} 0 0 1 ${f(polar(r, a0, cx, cy))}Z`;
      [x, y] = polar(G.R - (on ? 8 : 33), (a0 + a1) / 2, cx, cy);
    } else if (mode === "band") {
      const s = (cx - OPEN - 6) / 4,
        r = OPEN + s * k,
        R = r + s - 3,
        ring = (q) => `M${cx - q} ${cy}a${q} ${q} 0 1 0 ${2 * q} 0a${q} ${q} 0 1 0 ${-2 * q} 0z`;
      d = ring(R) + ring(r);
      x = cx - (R + r) / 2 + (k ? 0 : 3);
      y = on && box.dataset.mode === "drag" ? G.y0 + 22 : cy;
    } else {
      const s = G.row,
        w = (G.w - 6 - G.x0) / G.cols,
        col = k % G.cols,
        y1 = G.y1 - s * Math.floor(k / G.cols),
        x1 = G.w - 6 - w * col,
        x0 = x1 - w + (G.cols > 1 ? 3 : 0);
      d = `M${x0} ${y1 - s + 3}H${x1}V${y1}H${x0}Z`;
      x = (x0 + x1) / 2;
      y = y1 - s / 2 + 1.5;
    }
    shapes[k].setAttribute("d", d);
    shapes[k].classList.toggle("on", on);
    btns[k].classList.toggle("on", on);
    btns[k].style.left = `${x}px`;
    btns[k].style.top = `${y}px`;
  }
  function point(k) {
    if (k === over) return;
    const was = over;
    over = k;
    if (was >= 0) shape(was);
    if (k >= 0) shape(k);
    say();
    if (k >= 0) {
      const T = window.NeedfulTheme;
      if (T && T.haptic) T.haptic("tick");
    }
  }
  function say() {
    const drag = box.dataset.mode === "drag";
    word.textContent = drag && over >= 0 ? NAMES[options[over]] : "";
    hint.textContent = !drag
      ? "Tap an answer"
      : over >= 0
        ? "Let go to save. Slide back to cancel."
        : "Slide to an answer";
  }
  const eat = (e) => {
    e.stopPropagation();
    e.preventDefault();
  };
  const outside = (e) => {
    // that touch only closes the answers: it must not also zoom the card or pause the video
    if (box.contains(e.target)) return;
    close();
    e.stopPropagation();
    document.addEventListener("click", eat, { capture: true, once: true });
    setTimeout(() => document.removeEventListener("click", eat, true), 600);
  };
  function open(mode) {
    if (openNow && openNow !== close) openNow();
    openNow = close;
    clearTimeout(restT);
    document.body.classList.add("ratefull");
    over = -1;
    measure();
    layer.hidden = false;
    face(mode);
    draw();
    say();
    thumb.hidden = mode !== "drag";
    document.addEventListener("pointerdown", outside, true);
    ["resize", "blur"].forEach((t) => addEventListener(t, close));
  } // blur: the finger went into the YouTube player, whose touches never reach us
  function close() {
    if (openNow === close) {
      openNow = null;
      showRate(AGAIN);
    }
    start = null;
    layer.hidden = true;
    face("");
    document.removeEventListener("pointerdown", outside, true);
    ["resize", "blur"].forEach((t) => removeEventListener(t, close));
  }
  function choose(v, keys = false) {
    close();
    rest();
    if (keys) main.focus({ preventScroll: true });
    pick(v);
  }
  ["pointerdown", "touchstart"].forEach((t) => box.addEventListener(t, (e) => e.stopPropagation(), { passive: true })); // the card never turns under this finger
  main.addEventListener("pointerdown", (e) => {
    if (e.pointerType === "mouse" && e.button) return;
    wasOpen = isOpen();
    start = { id: e.pointerId, x: e.clientX, y: e.clientY };
    moved = false;
    waking = !whole();
    if (!wasOpen && !waking) open("tap");
    try {
      main.setPointerCapture(e.pointerId);
    } catch {
      /* the drag still ends on release */
    }
  });
  main.addEventListener("pointermove", (e) => {
    if (!start || e.pointerId !== start.id) return;
    if (!moved) {
      if (Math.hypot(e.clientX - start.x, e.clientY - start.y) < 10) return;
      moved = true;
      if (waking) open("tap");
      face("drag");
      thumb.hidden = false;
      say();
    }
    const c = box.getBoundingClientRect(),
      x = e.clientX - c.x,
      y = e.clientY - c.y,
      dx = x - G.cx,
      dy = y - G.cy,
      n = options.length;
    thumb.style.transform = `translate(${x}px, ${G.mode === "band" ? Math.max(G.y0 + 25, Math.min(G.y1 - 25, y)) : y}px)`;
    if (line) line.setAttribute("d", `M${G.cx} ${G.cy}L${x} ${y}`);
    if (G.mode === "fan") point(fanAt(dx, dy, n));
    else if (G.mode === "band") point(y < G.y0 - 60 ? -1 : bandAt(dx, G.cx, n));
    else
      point(
        y > G.y1 || x < G.x0 - 50
          ? -1
          : Math.min(
              n - 1,
              Math.min(Math.ceil(n / G.cols) - 1, Math.floor((G.y1 - y) / G.row)) * G.cols +
                (G.cols > 1 && x < (G.x0 + G.w - 6) / 2 ? 1 : 0),
            ),
      );
  });
  main.addEventListener(
    "touchmove",
    (e) => {
      if (e.cancelable) e.preventDefault();
    },
    { passive: false },
  ); // as in pager.js: a tap right after the drag must count
  main.addEventListener("pointerup", (e) => {
    if (!start || e.pointerId !== start.id) return;
    start = null;
    if (moved) {
      const v = options[over];
      if (v) choose(v);
      else close();
    } else if (waking) showRate(AGAIN);
    else if (wasOpen) close();
  });
  main.addEventListener("pointercancel", () => {
    if (start) close();
  });
  main.addEventListener("click", (e) => {
    if (e.detail !== 0) return;
    if (isOpen()) close();
    else {
      open("tap");
      (btns.find((b) => b.dataset.v === now) || btns[0]).focus({ preventScroll: true });
    }
  }); // keyboard and screen readers
  box.addEventListener("keydown", (e) => {
    if (!isOpen()) return;
    if (e.key === "Escape") {
      e.stopPropagation();
      e.preventDefault();
      close();
      main.focus({ preventScroll: true });
      return;
    }
    const d = { ArrowDown: -1, ArrowRight: -1, ArrowUp: 1, ArrowLeft: 1 }[e.key];
    if (!d) return; // the answers climb away from the button
    e.stopPropagation();
    e.preventDefault();
    const i = btns.indexOf(document.activeElement);
    btns[(i + d + btns.length) % btns.length].focus({ preventScroll: true });
  });
  box.addEventListener("focusout", (e) => {
    if (isOpen() && !start && e.relatedTarget && !box.contains(e.relatedTarget)) close();
  });
  face("");
  return {
    el: box,
    main,
    get value() {
      return now;
    },
    set(v) {
      now = v;
      if (!isOpen()) face("");
    },
  };
}
