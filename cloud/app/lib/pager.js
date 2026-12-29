// The Learn pager (phone): ONE fixed viewport, ONE track that is moved with a transform, one card per swipe. Nothing here scrolls the page and nothing calls scrollTo,
// so there is no scroll momentum to fight, no snap points to overshoot and no sticky header arithmetic. The card height is the viewport's own height (cards are 100% high),
// so there is no unit guessing (svh/dvh) and nothing to measure except at the start of a drag. Horizontal swipes belong to the browser (the parts inside a card).
// Redraws wait: `busy()` is true while a finger is down and for one second after a card moved, and the page never redraws Learn then.

export function createPager(viewport, track, opts = {}) {
  const reduce = () => typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
  const cards = () => [...track.children];
  const PULL = 70,
    HOLD = 64; // px of finger travel that asks for a refresh; px the first card stays down while it loads
  let movingT = 0;
  const moving = (on) => {
    if (!opts.onMoving) return;
    clearTimeout(movingT);
    if (on) opts.onMoving(true);
    else
      movingT = setTimeout(() => {
        if (!drag || !drag.on) opts.onMoving(false);
      }, 260);
  }; // true while two cards are in view
  let held = 0,
    index = 0,
    drag = null,
    movedAt = 0,
    wheelAt = 0;
  const clamp = (i) => Math.max(0, Math.min(cards().length - 1, i));
  const place = (animate, px = 0) => {
    track.style.transition = animate && !reduce() ? "transform 240ms cubic-bezier(.2,.8,.2,1)" : "none";
    track.style.transform = `translate3d(0, calc(${-index * 100}% + ${px}px), 0)`;
  };
  let lit = -1; // only the card that was in view and the one that is now are touched: with dozens of cards a full pass costs a visible stall on a slow phone
  const mark = (c, i) => {
    if (!c) return;
    const off = i !== index;
    if (c.inert !== off) c.inert = off;
    const v = String(off);
    if (c.getAttribute("aria-hidden") !== v) c.setAttribute("aria-hidden", v);
  };
  const settle = (all) => {
    const k = cards();
    if (all) k.forEach(mark);
    else {
      mark(k[lit], lit);
      mark(k[index], index);
    }
    lit = index;
  }; // the cards out of view cannot be tabbed to or read
  const leave = () => {
    held = 0;
    if (opts.onLeave) opts.onLeave();
  }; // moving on while it loads: the message goes, the loading carries on
  const go = (d) => {
    if (held) {
      if (d < 0) return;
      leave();
    }
    const n = clamp(index + d);
    movedAt = performance.now();
    if (n !== index) {
      index = n;
      settle();
      if (opts.onChange) opts.onChange(index);
    }
    moving(true);
    place(true);
    moving(false);
  };
  const set = (i) => {
    index = clamp(i);
    settle();
    place(false);
  };
  const down = (e) => {
    if ((e.pointerType === "mouse" && e.button !== 0) || e.target.closest("input, textarea, select, .mbar.grab"))
      return; // the video's dot, once grabbed, keeps its finger: a drifting drag does not turn the card
    drag = {
      id: e.pointerId,
      x: e.clientX,
      y: e.clientY,
      t: performance.now(),
      on: false,
      h: viewport.clientHeight || 1,
    };
  };
  const move = (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const dy = e.clientY - drag.y,
      dx = e.clientX - drag.x;
    if (!drag.on) {
      if (Math.abs(dy) < 8 || Math.abs(dy) < Math.abs(dx)) return; // not a vertical swipe (yet): taps and horizontal swipes pass through untouched
      drag.on = true;
      moving(true);
      if (held) leave();
      try {
        viewport.setPointerCapture(e.pointerId);
      } catch {
        /* the gesture still works without capture */
      }
    }
    const edge = (index === 0 && dy > 0) || (index === cards().length - 1 && dy < 0);
    const pulling = index === 0 && dy > 0 && opts.onPull;
    drag.dy = dy;
    place(false, pulling ? Math.min(160, dy * 0.7) : edge ? dy / 3 : dy);
    if (index === 0 && opts.onPullMove) opts.onPullMove(Math.max(0, dy), dy > PULL);
    movedAt = performance.now();
  };
  const up = (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const d = drag;
    drag = null;
    if (!d.on) return;
    moving(false);
    const dy = e.clientY - d.y,
      speed = Math.abs(dy) / Math.max(1, performance.now() - d.t);
    const from = index,
      last = e.type === "pointercancel" ? d.dy || 0 : dy; // a cancelled touch still counts if it had already pulled far enough
    const pulled =
      from === 0 && !!opts.onPull && (last > PULL || (e.type !== "pointercancel" && dy > 50 && speed > 0.4));
    if (from === 0 && opts.onPullMove) opts.onPullMove(0, false);
    if (pulled) {
      held = HOLD;
      movedAt = performance.now();
      place(true, held);
      if (opts.onGesture) opts.onGesture({ from, to: from, ms: Math.round(performance.now() - d.t), speed });
      opts.onPull();
      return;
    }
    if (from === cards().length - 1 && -last > PULL && opts.onPastEnd) opts.onPastEnd(); // pushed on past the last card: ask for more
    if (e.type !== "pointercancel" && (Math.abs(dy) > d.h * 0.16 || speed > 0.4)) go(dy < 0 ? 1 : -1);
    else {
      movedAt = performance.now();
      place(true);
    }
    if (opts.onGesture) opts.onGesture({ from, to: index, ms: Math.round(performance.now() - d.t), speed }); // one line per swipe in the phone log, so real-phone behaviour can be read back
  };
  [viewport, ...(opts.also || [])].forEach((v) => {
    v.addEventListener("pointerdown", down);
    v.addEventListener("pointermove", move);
    v.addEventListener("pointerup", up);
    v.addEventListener("pointercancel", up);
  }); // `also`: what lies over the cards but outside them (the filter) turns them too
  // The browser is told that an up or down swipe is ours. Without this Chrome still sees a fling, and swallows the next tap (on a filter, Rate, Play) for up to a second or two.
  [viewport, ...(opts.also || [])].forEach((v) =>
    v.addEventListener(
      "touchmove",
      (e) => {
        if (drag && drag.on && e.cancelable) e.preventDefault();
      },
      { passive: false },
    ),
  );
  viewport.addEventListener(
    "wheel",
    (e) => {
      // a narrow desktop window: one wheel notch = one card
      e.preventDefault();
      const now = performance.now();
      if (now - wheelAt < 420 || Math.abs(e.deltaY) < 4) return;
      wheelAt = now;
      go(e.deltaY > 0 ? 1 : -1);
    },
    { passive: false },
  );
  viewport.addEventListener(
    "scroll",
    () => {
      viewport.scrollTop = 0;
      viewport.scrollLeft = 0;
    },
    { passive: true },
  ); // focus can push a hidden-overflow box; it always goes back
  const resize = () => {
    place(false, held);
    if (opts.onResize) opts.onResize();
  };
  window.addEventListener("resize", resize);
  settle(true);
  place(false);
  const api = {
    go,
    set,
    sync: (i) => {
      const n = clamp(i),
        moved = n !== index;
      index = n;
      settle(true);
      if (moved && !drag) place(false);
    }, // cards were added or removed: the card in view keeps its place, and a running slide is not cut short when its number did not change
    index: () => index,
    current: () => cards()[index] || null,
    busy: () => held > 0 || drag !== null || performance.now() - movedAt < 1000,
    release: () => {
      held = 0;
      if (!drag) place(true);
    }, // also after unlock(), when no redraw took the card away
    drop: () => {
      if (drag) {
        drag = null;
        moving(false);
        place(false, held);
      }
    }, // the page or the filter changed under the finger: its lifting may never be heard here
    touching: () => drag !== null,
    unlock: () => {
      held = 0;
      movedAt = -1e9;
    }, // new cards are about to replace these: let the redraw happen with the card still down
    destroy: () => {
      window.removeEventListener("resize", resize);
    },
  };
  viewport.__pager = api;
  return api;
}
