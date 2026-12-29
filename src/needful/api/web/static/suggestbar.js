// The suggestion bar above the keyboard: up to four word pills for the text field you are typing in. One bar for the whole app.
// Tapping a pill never takes the focus (and so the keyboard) away from the field. Everything stays on this phone.
import { MIN_WORDS, suggest } from "./predict.js";

let bar = null,
  current = null,
  hideTimer = 0;
const prefixLen = (before) => /[\p{L}'’-]*$/u.exec(before)[0].length;

function ensureBar() {
  if (bar) return bar;
  bar = document.createElement("div");
  bar.className = "suggestbar";
  bar.hidden = true;
  bar.setAttribute("role", "toolbar");
  bar.setAttribute("aria-label", "Word suggestions");
  bar.addEventListener("pointerdown", (e) => e.preventDefault()); // the field keeps focus, so the keyboard stays up
  bar.addEventListener("mousedown", (e) => e.preventDefault());
  document.body.appendChild(bar);
  const vv = window.visualViewport;
  if (vv) {
    vv.addEventListener("resize", place);
    vv.addEventListener("scroll", place);
  }
  return bar;
}
function place() {
  // sits right on top of the keyboard: the visual viewport is what is left above it
  if (!bar || bar.hidden) return;
  const vv = window.visualViewport,
    h = bar.offsetHeight || 44;
  bar.style.left = (vv ? vv.offsetLeft : 0) + "px";
  bar.style.width = (vv ? vv.width : innerWidth) + "px";
  bar.style.top = (vv ? vv.offsetTop + vv.height : innerHeight) - h + "px";
}
export function insertAt(field, text) {
  // replaces the word being typed, then adds a space unless one follows
  const end = field.selectionEnd,
    start = field.selectionStart - prefixLen(field.value.slice(0, field.selectionStart));
  const next = field.value.charAt(end),
    tail = /\s|[.,!?;:]/.test(next) ? "" : " ";
  field.setRangeText(text + tail, start, end, "end");
  field.dispatchEvent(new Event("input", { bubbles: true })); // the page saves and counts as if you had typed it
}
function refresh() {
  if (!current) return;
  const f = current.field,
    model = current.model(),
    items =
      current.enabled() && model && f.selectionStart === f.selectionEnd
        ? suggest(model, f.value.slice(0, f.selectionStart))
        : [];
  const b = ensureBar();
  b.textContent = "";
  for (const s of items) {
    const p = document.createElement("button");
    p.type = "button";
    p.textContent = s.label;
    p.className = "alt";
    p.addEventListener("click", () => {
      insertAt(f, s.insert);
      refresh();
    });
    b.appendChild(p);
  }
  b.hidden = !items.length;
  place();
}
// field: a textarea or a text input. model(): the learned model (or null). enabled(): the on/off setting.
export function attachSuggest(field, model, enabled) {
  const ours = () => {
    const m = model(),
      live = enabled() && m && m.n >= MIN_WORDS; // the keyboard's own correction is off only while this bar has something to offer
    if (live) {
      field.setAttribute("autocorrect", "off");
      field.setAttribute("autocomplete", "off");
      field.spellcheck = false;
    } else {
      field.removeAttribute("autocorrect");
      field.removeAttribute("autocomplete");
      field.spellcheck = true;
    }
  };
  const on = () => {
    ours();
    clearTimeout(hideTimer);
    current = { field, model, enabled };
    refresh();
  };
  field.addEventListener("focus", on);
  for (const ev of ["input", "keyup", "click"])
    field.addEventListener(ev, () => {
      if (current && current.field === field) refresh();
    });
  field.addEventListener("compositionend", () => {
    if (current && current.field === field) refresh();
  }); // keyboards that compose words send the final word here
  field.addEventListener("blur", () => {
    hideTimer = setTimeout(() => {
      if (current && current.field === field) {
        current = null;
        if (bar) bar.hidden = true;
      }
    }, 150);
  });
}
