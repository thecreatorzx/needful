// Swipe left/right to move between pages (Do, Learn, Journal) and between Setup steps. The page follows the finger: drag to the right = the previous page, drag to the left = the next.
// Decided only when the finger lifts (nothing moves under it, no scroll is blocked). Ignored when the touch starts: at the very edge (the phone's own back gesture), in a text field,
// in an open sheet, or in a sideways scroller that can still move that way (the Learn card parts, the Journal day strip, a wide log box).
export const EDGE = 24,
  MIN_DX = 64,
  MAX_MS = 800,
  RATIO = 1.7;

// dx, dy: finger movement in px (right and down are positive). Returns -1 (previous), 1 (next) or 0 (not a page swipe).
export function decide(dx, dy, ms, startX, width) {
  if (ms > MAX_MS || Math.abs(dx) < MIN_DX || Math.abs(dx) < Math.abs(dy) * RATIO) return 0;
  if (startX < EDGE || startX > width - EDGE) return 0;
  return dx > 0 ? -1 : 1;
}

// Can this sideways scroller still move in the swipe's direction? (dir: 1 = the content moves left = it scrolls towards its end)
export function canScroll(el, dir) {
  if (!el || el.scrollWidth <= el.clientWidth + 1) return false;
  return dir > 0 ? el.scrollLeft + el.clientWidth < el.scrollWidth - 2 : el.scrollLeft > 2;
}

export function pageAfter(order, route, dir) {
  const i = order.indexOf(route),
    j = i + dir;
  return i < 0 || j < 0 || j >= order.length ? null : order[j];
}

// Attach to the document. `go(dir)` is called with -1 or 1; `enabled()` is the user's on/off setting.
export function attachSwipeNav(root, go, enabled, hooks = {}) {
  // hooks.move(dx, dy, startX, startY) while the finger moves, hooks.end() when it lifts: for the web that stretches under the finger
  let t0 = null,
    scrolledAt = -1e9;
  root.addEventListener(
    "scroll",
    () => {
      scrolledAt = performance.now();
    },
    { capture: true, passive: true },
  ); // anything still scrolling or snapping: a quick second swipe is the same movement, not a page swipe
  const blocked = (target) =>
    !target ||
    !target.closest ||
    target.closest("input, textarea, select, [contenteditable], dialog[open], .sheet, .no-swipe");
  root.addEventListener(
    "touchstart",
    (e) => {
      if (e.touches.length !== 1 || !enabled() || blocked(e.target) || performance.now() - scrolledAt < 450) {
        t0 = null;
        return;
      }
      const t = e.touches[0];
      t0 = { x: t.clientX, y: t.clientY, at: performance.now(), target: e.target };
    },
    { passive: true },
  );
  root.addEventListener(
    "touchmove",
    (e) => {
      if (t0 && hooks.move) {
        const t = e.touches[0];
        hooks.move(t.clientX - t0.x, t.clientY - t0.y, t0.x, t0.y);
      }
    },
    { passive: true },
  );
  root.addEventListener(
    "touchcancel",
    () => {
      t0 = null;
      if (hooks.end) hooks.end();
    },
    { passive: true },
  );
  root.addEventListener(
    "touchend",
    (e) => {
      if (hooks.end) hooks.end();
      if (!t0) return;
      const s = t0,
        t = e.changedTouches[0];
      t0 = null;
      const dir = decide(t.clientX - s.x, t.clientY - s.y, performance.now() - s.at, s.x, innerWidth);
      if (!dir) return;
      for (let n = s.target; n && n.nodeType === 1; n = n.parentElement) {
        if (canScroll(n, dir)) return; // a scroller that can still move takes the swipe
      }
      if (typeof getSelection === "function" && String(getSelection()).length) return; // the finger was selecting text
      go(dir);
    },
    { passive: true },
  );
}
