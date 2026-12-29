// Word suggestions for the laptop Journal box. Learned in this browser from your saved journal entries (fetched from this laptop app), kept only in this browser's storage.
// Tab accepts the first suggestion (when there is one; otherwise Tab moves on as usual); the others can be clicked. Same engine as the phone (predict.js).
import { MIN_WORDS, changed, hash, rebuildChunked, suggest } from "./predict.js";
import { insertAt } from "./suggestbar.js";

const KEY = "needful.predict.model",
  SKIP = "needful.predict.skip",
  OFF = "needful.predict";
const get = (k) => {
  try {
    return JSON.parse(localStorage.getItem(k) || "null");
  } catch (e) {
    return null;
  }
};
const put = (k, v) => {
  try {
    localStorage.setItem(k, JSON.stringify(v));
  } catch (e) {
    /* storage full or blocked: suggestions just are not kept */
  }
};

async function main() {
  const t = document.querySelector("#jform textarea[name=text]");
  if (!t || localStorage.getItem(OFF) === "off") return;
  let model = get(KEY),
    items = [];
  const line = document.createElement("p");
  line.className = "suggest-line hint";
  line.setAttribute("aria-live", "polite");
  line.hidden = true;
  const hint = document.createElement("span");
  hint.textContent = "Tab adds the first word. ";
  const pills = document.createElement("span");
  const forget = document.createElement("button");
  forget.type = "button";
  forget.className = "alt tiny";
  forget.textContent = "Forget suggestions";
  line.append(pills, " ", hint, forget);
  t.closest("p").after(line);
  const refresh = () => {
    items =
      model && model.n >= MIN_WORDS && t.selectionStart === t.selectionEnd
        ? suggest(model, t.value.slice(0, t.selectionStart))
        : [];
    pills.textContent = "";
    for (const s of items) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "alt";
      b.textContent = s.label;
      b.addEventListener("click", () => {
        insertAt(t, s.insert);
        t.focus();
        refresh();
      });
      pills.append(b);
    }
    line.hidden = !items.length;
  };
  t.addEventListener("keydown", (e) => {
    if (e.key === "Tab" && !e.shiftKey && !e.ctrlKey && !e.altKey && !e.metaKey && items.length) {
      e.preventDefault();
      insertAt(t, items[0].insert);
      refresh();
    }
  });
  for (const ev of ["input", "keyup", "click", "focus"]) t.addEventListener(ev, refresh);
  let texts = [];
  forget.addEventListener("click", () => {
    const skip = {};
    texts.forEach(([d, x]) => {
      skip[d] = hash(x);
    });
    put(SKIP, skip);
    try {
      localStorage.removeItem(KEY);
    } catch (e) {}
    model = null;
    refresh();
  });
  try {
    texts = await (await fetch("/journal/texts.json")).json();
    const skip = get(SKIP) || {},
      use = texts.filter(([d, x]) => skip[d] !== hash(x) && x.trim());
    if (use.length && (!model || changed(model, use))) {
      // learning waits for an idle moment and runs a few days at a time
      const idle = () =>
        new Promise((r) =>
          window.requestIdleCallback ? requestIdleCallback(r, { timeout: 4000 }) : setTimeout(r, 200),
        );
      await idle();
      model = await rebuildChunked(use, Date.now(), (model && model.at) || {}, idle);
      put(KEY, model);
    }
  } catch (e) {
    /* no suggestions this time */
  }
  refresh();
}
main();
