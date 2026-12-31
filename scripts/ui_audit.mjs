// Design audit: text contrast, tap-target size and tiny text on every screen, both themes. Dev check; bench values come from the environment.
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const { chromium } = require(
  process.env.PLAYWRIGHT_CORE ||
    process.env.PLAYWRIGHT ||
    "/home/mohdsaad/.nvm/versions/node/v24.18.0/lib/node_modules/@playwright/cli/node_modules/playwright-core",
);
const [phone = "http://127.0.0.1:8799", laptop = "http://127.0.0.1:8790"] = process.argv.slice(2);
const token = process.env.NEEDFUL_BENCH_TOKEN,
  pass = process.env.NEEDFUL_BENCH_PASS;
const audit = () => {
  const parse = (c) => {
    const m = c.match(/[\d.]+/g).map(Number);
    return { r: m[0], g: m[1], b: m[2], a: m[3] ?? 1 };
  };
  const lum = ({ r, g, b }) => {
    const f = (v) => {
      v /= 255;
      return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
    };
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
  };
  const bgOf = (el) => {
    let base = { r: 255, g: 255, b: 255 };
    const stack = [];
    for (let e = el; e; e = e.parentElement) {
      const c = parse(getComputedStyle(e).backgroundColor);
      if (c.a > 0) stack.push(c);
      if (c.a === 1) break;
    }
    for (const c of stack.reverse())
      base = {
        r: base.r * (1 - c.a) + c.r * c.a,
        g: base.g * (1 - c.a) + c.g * c.a,
        b: base.b * (1 - c.a) + c.b * c.a,
      };
    return base;
  };
  const out = { contrast: [], tap: [], tiny: [], over: [] },
    seen = new Set();
  const sel = (e) =>
    e.tagName.toLowerCase() +
    (e.id ? "#" + e.id : "") +
    (e.className && typeof e.className === "string" ? "." + e.className.trim().split(/\s+/).slice(0, 2).join(".") : "");
  for (const e of document.querySelectorAll("body *")) {
    const cs = getComputedStyle(e),
      r = e.getBoundingClientRect();
    if (cs.display === "none" || cs.visibility === "hidden" || r.width < 1 || r.height < 1) continue;
    const own = [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
    if (own) {
      const fg = parse(cs.color),
        bg = bgOf(e),
        a = fg.a,
        mix = { r: bg.r * (1 - a) + fg.r * a, g: bg.g * (1 - a) + fg.g * a, b: bg.b * (1 - a) + fg.b * a };
      const L1 = lum(mix),
        L2 = lum(bg),
        ratio = (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05),
        px = parseFloat(cs.fontSize),
        large = px >= 24 || (px >= 18.66 && +cs.fontWeight >= 700);
      const key = "c" + sel(e);
      if (ratio < (large ? 3 : 4.5) && !seen.has(key) && !e.closest("[disabled]") && !e.disabled) {
        seen.add(key);
        out.contrast.push(`${sel(e)} ${ratio.toFixed(2)}:1 "${e.textContent.trim().slice(0, 24)}"`);
      }
      if (px < 13 && !(e.classList && e.classList.contains("sz"))) {
        // the size picker letters are a deliberate specimen
        const k = "t" + sel(e);
        if (!seen.has(k)) {
          seen.add(k);
          out.tiny.push(`${sel(e)} ${px}px`);
        }
      }
    }
    if (
      e.matches("a[href], button, summary, select, input:not([type=hidden]), [role=button]") &&
      (r.height < 32 || r.width < 32) &&
      !(
        e.matches("input[type=checkbox], input[type=radio]") &&
        e.closest("label") &&
        e.closest("label").getBoundingClientRect().height >= 40
      ) &&
      !e.closest(".sr-only, .pager-nav:not(:focus-within)") &&
      !e.classList.contains("skip")
    ) {
      const inline = e.tagName === "A" && cs.display === "inline" && e.closest("p, li, td, span, small"); // a link inside a sentence is exempt
      const k = "p" + sel(e);
      if (!inline && !seen.has(k)) {
        seen.add(k);
        out.tap.push(`${sel(e)} ${Math.round(r.width)}x${Math.round(r.height)}`);
      }
    }
  }
  return out;
};
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined });
const report = {};
const add = (tag, o) => {
  for (const k of Object.keys(o)) for (const v of o[k]) (report[k + " :: " + v] ||= new Set()).add(tag);
};
const pc = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
if (process.env.NEEDFUL_STYLE)
  await pc.addInitScript((st) => {
    try {
      localStorage.setItem("needful.style", st);
    } catch {}
  }, process.env.NEEDFUL_STYLE); // audit a style (orange, spidey) instead of the base one
const p = await pc.newPage();
await p.goto(phone);
await p.waitForSelector("form");
await p.fill("input[name=token]", token);
await p.fill("input[name=pass]", pass);
await p.click("button[type=submit]");
await p.waitForTimeout(9000);
for (const theme of ["light", "dark"]) {
  await p.evaluate((t) => window.NeedfulTheme.set(t), theme);
  for (const r of [
    "do",
    "learn",
    "journal",
    "week",
    "timeline",
    "status",
    "about",
    "review",
    "privacy",
    "model",
    "appearance",
  ]) {
    await p.evaluate((x) => {
      location.hash = `#/${x}`;
    }, r);
    await p.waitForTimeout(1200);
    add(`phone/${theme}/${r}`, await p.evaluate(audit));
  }
}
// Every text size on every phone page at 390 and 320 wide: no sideways overflow (a mobile browser then zooms the whole page out), no short label broken over two lines,
// no text silently cut off inside a box that clips it (a deliberate ellipsis is fine).
const sizeCheck = () => {
  const bad = [];
  const name = (e) =>
    e.tagName.toLowerCase() +
    (e.className && typeof e.className === "string" ? "." + e.className.trim().split(/\s+/).slice(0, 2).join(".") : "");
  for (const e of document.querySelectorAll(
    "#main button, #main .chip, #main .badge, #tabs a, #tabs summary, #main .seg *",
  )) {
    const r = e.getBoundingClientRect(),
      cs = getComputedStyle(e),
      txt = (e.textContent || "").trim();
    if (
      !txt ||
      r.width < 1 ||
      cs.display === "none" ||
      txt.length > 18 ||
      e.closest(".sr-only, .pager-nav") ||
      e.matches(".option, .tobottom")
    )
      continue;
    if (e.closest("#tabs")) {
      if (e.scrollWidth > e.clientWidth + 1) bad.push(`tab label does not fit: "${txt}"`);
      continue;
    } // the tab bar is tall by design: only its width matters
    const lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.4;
    const rg = document.createRange();
    rg.selectNodeContents(e); // the height of the TEXT, not of the (fixed height) button
    if (rg.getBoundingClientRect().height > lh * 1.7) bad.push(`label wraps: ${name(e)} "${txt}"`);
  }
  for (const e of document.querySelectorAll("#main *")) {
    const cs = getComputedStyle(e);
    if (
      (cs.overflowX === "hidden" || cs.overflow === "hidden") &&
      cs.textOverflow !== "ellipsis" &&
      e.scrollWidth > e.clientWidth + 2 &&
      !e.closest(".pager, .slides, .daystrip, .track, .sr-only, .pager-nav") &&
      !e.matches(".sr-only, .pager-nav") &&
      e.clientWidth > 0
    )
      bad.push(`cut off: ${name(e)}`);
  }
  return [...new Set(bad)].slice(0, 6);
};
for (const width of [390, 320])
  for (const size of ["xsmall", "small", "normal", "large", "larger"]) {
    const oc = await browser.newContext({ viewport: { width, height: 740 }, isMobile: true, hasTouch: true });
    const o = await oc.newPage();
    await o.goto(phone);
    await o.waitForSelector("form");
    await o.fill("input[name=token]", token);
    await o.fill("input[name=pass]", pass);
    await o.click("button[type=submit]");
    await o.waitForTimeout(9000);
    await o.evaluate((s) => window.NeedfulTheme.setSize(s), size);
    for (const r of [
      "do",
      "learn",
      "journal",
      "week",
      "timeline",
      "status",
      "review",
      "privacy",
      "model",
      "appearance",
      "about?step=1",
      "about?step=2",
      "about?step=3",
      "about?step=4",
      "about?step=5",
      "about?step=6",
    ]) {
      await o.evaluate((x) => {
        location.hash = `#/${x}`;
      }, r);
      await o.waitForTimeout(900);
      const wide = await o.evaluate(
        (w) =>
          Math.max(document.documentElement.scrollWidth, innerWidth) > w + 1
            ? Math.max(document.documentElement.scrollWidth, innerWidth)
            : 0,
        width,
      );
      if (wide) add(`phone/${width}/${size}/${r}`, { over: [`page is ${wide}px wide on a ${width}px screen`] });
      for (const m of await o.evaluate(sizeCheck)) add(`phone/${width}/${size}/${r}`, { over: [m] });
    }
    await oc.close();
  }
for (const theme of ["light", "dark"]) {
  const lc = await browser.newContext({ viewport: { width: 1400, height: 850 } });
  const l = await lc.newPage();
  await l.addInitScript((t) => {
    try {
      localStorage.setItem("needful.theme", t);
    } catch {}
  }, theme);
  for (const path of [
    "/",
    "/learn",
    "/journal",
    "/week",
    "/timeline",
    "/status",
    "/about",
    "/setup?step=2",
    "/review",
    "/privacy",
    "/model",
  ]) {
    await l.goto(laptop + path);
    await l.waitForTimeout(400);
    add(`laptop/${theme}${path}`, await l.evaluate(audit));
  }
  await lc.close();
}
await browser.close();
const rows = Object.entries(report)
  .map(([k, v]) => `${k}  [${[...v].slice(0, 3).join(", ")}${v.size > 3 ? ` +${v.size - 3}` : ""}]`)
  .sort();
console.log(rows.length ? rows.join("\n") : "audit: clean");
