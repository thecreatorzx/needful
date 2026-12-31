// Dev-only test page: which scroll method gives a clean one-card-per-swipe Learn feed? ?v=a (native container), ?v=b (own paging), ?v=c (build v38 approach).
// A recorder counts skipped cards, direction reversals and slow frames for every swipe so the same test can be run on a real phone and read off the screen.
const q = new URLSearchParams(location.search),
  V = ["a", "b", "c"].includes(q.get("v")) ? q.get("v") : "a",
  N = 20;
document.body.classList.add("v" + V);
const feed = document.getElementById("feed"),
  out = document.getElementById("out");
let track = null,
  index = 0,
  redrawTimer = 0;
const TEXT =
  "Keeping frequently used data in memory cut query latency by 35 percent, and the extra storage cost stayed small, so the trade looked worthwhile for the team overall.";
function cardEl(i) {
  const c = document.createElement("article");
  c.className = "card";
  c.dataset.i = String(i);
  const big = document.createElement("div");
  big.className = "big";
  big.textContent = String(i + 1);
  const h = document.createElement("h2");
  h.textContent = "Test card " + (i + 1) + " of " + N;
  const p = document.createElement("p");
  p.textContent = TEXT;
  const row = document.createElement("div");
  row.className = "row";
  for (const t of ["Helped", "Meh", "No"]) {
    const b = document.createElement("button");
    b.textContent = t;
    b.addEventListener("click", () => {
      for (const x of row.children) x.classList.remove("on");
      b.classList.add("on");
    });
    row.append(b);
  }
  c.append(big, h, p, row);
  return c;
}
function draw() {
  // also what the "simulated sync redraw" calls: the whole page of cards is rebuilt, like the app does on every sync round
  const cards = Array.from({ length: N }, (_, i) => cardEl(i));
  if (V === "b") {
    track = document.createElement("div");
    track.className = "track";
    track.append(...cards);
    feed.replaceChildren(track);
    place(false);
  } else feed.replaceChildren(...cards);
}
// ---- B: our own paging
const cardH = () => feed.clientHeight;
function place(animate) {
  track.style.transition = animate ? "transform 260ms cubic-bezier(.2,.8,.2,1)" : "none";
  track.style.transform = "translate3d(0," + -index * cardH() + "px,0)";
}
function go(d) {
  index = Math.max(0, Math.min(N - 1, index + d));
  place(true);
}
if (V === "b") {
  let y0 = 0,
    t0 = 0,
    dragging = false,
    base = 0,
    lastWheel = 0;
  feed.addEventListener("pointerdown", (e) => {
    dragging = true;
    y0 = e.clientY;
    t0 = performance.now();
    base = -index * cardH();
    track.style.transition = "none";
    feed.setPointerCapture(e.pointerId);
  });
  feed.addEventListener("pointermove", (e) => {
    if (!dragging) return;
    const dy = e.clientY - y0,
      edge = (index === 0 && dy > 0) || (index === N - 1 && dy < 0);
    track.style.transform = "translate3d(0," + (base + (edge ? dy / 3 : dy)) + "px,0)";
  });
  const end = (e) => {
    if (!dragging) return;
    dragging = false;
    const dy = e.clientY - y0,
      v = Math.abs(dy) / Math.max(1, performance.now() - t0);
    if (Math.abs(dy) > cardH() * 0.18 || v > 0.45) go(dy < 0 ? 1 : -1);
    else place(true);
  };
  feed.addEventListener("pointerup", end);
  feed.addEventListener("pointercancel", end);
  feed.addEventListener(
    "wheel",
    (e) => {
      e.preventDefault();
      const now = performance.now();
      if (now - lastWheel < 420 || Math.abs(e.deltaY) < 4) return;
      lastWheel = now;
      go(e.deltaY > 0 ? 1 : -1);
    },
    { passive: false },
  );
  addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "PageDown") go(1);
    else if (e.key === "ArrowUp" || e.key === "PageUp") go(-1);
  });
  addEventListener("resize", () => place(false));
}
// ---- C: the build v38 guard (holds a swipe between the neighbouring stops by scrolling the page from a script)
if (V === "c") {
  const stops = () => [...feed.children].map((c) => Math.round(c.getBoundingClientRect().top + scrollY - 96));
  let lo = null,
    hi = null,
    touching = false,
    timer = 0;
  const near = (l, y) => l.reduce((b, v, i) => (Math.abs(v - y) < Math.abs(l[b] - y) ? i : b), 0);
  document.addEventListener(
    "touchstart",
    () => {
      touching = true;
      clearTimeout(timer);
      const l = stops(),
        a = near(l, scrollY);
      lo = l[Math.max(0, a - 1)];
      hi = l[Math.min(l.length - 1, a + 1)];
    },
    { passive: true },
  );
  document.addEventListener(
    "scroll",
    () => {
      if (hi === null) return;
      if (scrollY > hi + 1) scrollTo({ top: hi, behavior: "auto" });
      else if (scrollY < lo - 1) scrollTo({ top: lo, behavior: "auto" });
      if (!touching) {
        clearTimeout(timer);
        timer = setTimeout(() => {
          lo = hi = null;
        }, 180);
      }
    },
    { passive: true },
  );
  const lift = () => {
    touching = false;
    clearTimeout(timer);
    timer = setTimeout(() => {
      lo = hi = null;
    }, 180);
  };
  document.addEventListener("touchend", lift, { passive: true });
  document.addEventListener("touchcancel", lift, { passive: true });
}
// ---- recorder
const pos = () =>
  V === "a" ? feed.scrollTop : V === "b" ? -new DOMMatrix(getComputedStyle(track).transform).m42 : scrollY;
const H = () => (V === "a" || V === "b" ? feed.clientHeight : innerHeight - 96);
const st = {
  gestures: 0,
  skips: 0,
  reversals: 0,
  longFrames: 0,
  maxGap: 0,
  errPx: 0,
  active: false,
  startCard: 0,
  last: 0,
  dir: 0,
  settleAt: 0,
  prevT: 0,
};
let gestureStartPos = 0;
function startGesture() {
  if (st.active) return;
  st.active = true;
  st.startCard = Math.round(pos() / H());
  gestureStartPos = pos();
  st.last = pos();
  st.dir = 0;
  st.prevT = performance.now();
}
for (const ev of ["touchstart", "pointerdown", "wheel"])
  addEventListener(ev, startGesture, { passive: true, capture: true });
function frame(t) {
  if (st.active) {
    const p = pos(),
      gap = t - st.prevT;
    st.prevT = t;
    if (gap > 32) st.longFrames++;
    if (gap > st.maxGap) st.maxGap = Math.round(gap);
    const d = Math.sign(Math.round(p - st.last));
    if (d !== 0) {
      if (st.dir !== 0 && d !== st.dir && Math.abs(p - st.last) > 2) st.reversals++;
      st.dir = d;
      st.last = p;
      st.settleAt = t;
    }
    if (t - st.settleAt > 500 && t - st.settleAt < 5000 && st.settleAt) {
      // 500 ms without movement: the swipe is over
      const card = Math.round(p / H());
      st.gestures++;
      if (Math.abs(card - st.startCard) > 1) st.skips++;
      st.errPx = Math.max(st.errPx, Math.round(Math.abs(p - card * H())));
      st.active = false;
      st.settleAt = 0;
      show();
    }
  }
  requestAnimationFrame(frame);
}
function show() {
  out.textContent =
    "variant " +
    V.toUpperCase() +
    ": " +
    st.gestures +
    " swipes, skipped cards " +
    st.skips +
    ", reversals " +
    st.reversals +
    ", slow frames (>32 ms) " +
    st.longFrames +
    ", worst frame " +
    st.maxGap +
    " ms, rest error " +
    st.errPx +
    " px";
  window.__spike = { ...st };
}
document.getElementById("redraw").addEventListener("change", (e) => {
  clearInterval(redrawTimer);
  if (e.target.checked)
    redrawTimer = setInterval(() => {
      const keep = V === "a" ? feed.scrollTop : null;
      draw();
      if (keep !== null) feed.scrollTop = keep;
    }, 5000);
});
document.getElementById("reset").addEventListener("click", () => {
  Object.assign(st, {
    gestures: 0,
    skips: 0,
    reversals: 0,
    longFrames: 0,
    maxGap: 0,
    errPx: 0,
    active: false,
    settleAt: 0,
  });
  show();
});
document.getElementById("copy").addEventListener("click", () => {
  try {
    navigator.clipboard.writeText(out.textContent + " | " + navigator.userAgent);
  } catch {
    /* the text is on screen */
  }
});
for (const a of document.querySelectorAll(".strip a")) if (a.dataset.v === V) a.setAttribute("aria-current", "page");
draw();
show();
requestAnimationFrame(frame);
