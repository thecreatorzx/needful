// Taps every button, link and radio on every phone page with a real touch and reports: no visible effect, a slow reaction (> 150 ms until the screen changes), or a page error.
// Needs the dev bench (cloud/devserver.mjs on 8799 + scripts/dev_bench.py). Env: NEEDFUL_BENCH_TOKEN, NEEDFUL_BENCH_PASS, CHROME_PATH. Optional NEEDFUL_STYLE (teal|orange|spidey), NEEDFUL_ONLY=route.
import { createRequire } from "node:module"; const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || "/home/mohdsaad/.nvm/versions/node/v24.18.0/lib/node_modules/@playwright/cli/node_modules/playwright-core");
const URL = process.env.NEEDFUL_URL || "http://127.0.0.1:8799", SLOW = Number(process.env.SLOW_MS || 150);
const SKIP = /forget|unpair|sign out|reset|delete|remove this phone|set up again|yes,/i;
const b = await chromium.launch({ executablePath: process.env.CHROME_PATH });
const ctx = await b.newContext({ viewport: { width: 390, height: 780 }, isMobile: true, hasTouch: true }), p = await ctx.newPage();
const errs = []; p.on("pageerror", (e) => errs.push(e.message));
await p.goto(URL); await p.waitForSelector("form");
await p.fill("input[name=token]", process.env.NEEDFUL_BENCH_TOKEN); await p.fill("input[name=pass]", process.env.NEEDFUL_BENCH_PASS); await p.click("button[type=submit]"); await p.waitForTimeout(9000);
if (process.env.NEEDFUL_STYLE) { await p.evaluate((s) => { localStorage.setItem("needful.style", s); location.reload(); }, process.env.NEEDFUL_STYLE); await p.waitForTimeout(3000); }
await p.evaluate(() => { window.__t = null; const mo = new MutationObserver((l) => { if (window.__t === null && l.some((m) => { const n = m.target.nodeType === 1 ? m.target : m.target.parentElement; return n && n.closest && (n.closest("#main, #tabs, dialog, .sheet") || n === document.body) ; })) window.__t = performance.now(); });
  mo.observe(document.documentElement, { subtree: true, childList: true, attributes: true, characterData: true }); addEventListener("hashchange", () => { if (window.__t === null) window.__t = performance.now(); }); });
const ROUTES = (process.env.NEEDFUL_ONLY ? [process.env.NEEDFUL_ONLY] : ["#/do", "#/learn", "#/journal", "#/week", "#/timeline", "#/status", "#/review", "#/privacy", "#/model", "#/appearance", "#/about?step=1", "#/about?step=2", "#/about?step=3", "#/about?step=4", "#/about?step=5", "#/about?step=6"]);
const IN = ":not(.pager .track > [inert] *)";   // Learn: only the card in view (the other cards are the same buttons again)
const SEL = ["#main button", "#main a[href]", "#main summary", "#main input[type=checkbox]", "#main input[type=radio]"].map((x) => x + IN).join(", ") + ", #tabs a:not([aria-current]), #tabs summary, .topbar a, .pagehead button";
const rows = []; let total = 0;
for (const r of ROUTES) {
  const go = async () => { await p.evaluate((h) => { if (location.hash === h) location.hash = "#/do"; location.hash = h; }, r); await p.waitForTimeout(1000); await p.evaluate(() => { document.querySelectorAll("dialog[open]").forEach((d) => d.close()); document.getElementById("more")?.removeAttribute("open"); window.scrollTo(0, 0); }); };
  await go();
  const n = await p.locator(SEL).count(); console.log(`${r}: ${n} controls`);
  for (let i = 0; i < n; i++) {
    await go();
    const el = p.locator(SEL).nth(i);
    if (!(await el.isVisible().catch(() => false))) continue;
    const label = ((await el.innerText().catch(() => "")) || (await el.getAttribute("aria-label")) || (await el.getAttribute("name")) || "?").replace(/\s+/g, " ").trim().slice(0, 40);
    if (SKIP.test(label) || (await el.isDisabled().catch(() => false))) continue;
    const sig = await p.evaluate(() => document.getElementById("main").innerHTML.length + "|" + location.hash);
    await p.evaluate(() => { window.__t = null; window.__t0 = performance.now(); });
    try { await el.scrollIntoViewIfNeeded({ timeout: 1500 }); await el.tap({ timeout: 2500 }); } catch (e) { rows.push({ r, label, issue: "cannot tap: " + e.message.split("\n")[0].slice(0, 60) }); continue; }
    await p.evaluate(() => window.__t0 = performance.now()); await p.waitForTimeout(300); total++;
    const res = await p.evaluate(() => ({ t: window.__t, t0: window.__t0, dlg: !!document.querySelector("dialog[open]"), sig: document.getElementById("main").innerHTML.length + "|" + location.hash }));
    const effect = res.t !== null || res.dlg || res.sig !== sig;
    if (!effect) { rows.push({ r, label, issue: "no visible effect" }); console.log("  NO EFFECT:", label); }
    else if (res.t !== null && res.t - res.t0 > SLOW) { rows.push({ r, label, issue: `slow: ${Math.round(res.t - res.t0)} ms` }); console.log("  SLOW:", label, Math.round(res.t - res.t0)); }
  }
}
// latency: the Learn cards, the slowest part. Tap Helped / Meh / No / Skip and time the screen change.
await p.evaluate(() => { location.hash = "#/learn"; }); await p.waitForTimeout(1500);
const lat = [];
for (const name of ["Helped", "Meh", "No", "Helped"]) {
  const btn = p.locator(".pager .track > :not([inert]) .post-acts button", { hasText: new RegExp("^" + name + "$") }).first();
  if (!(await btn.count())) continue;
  await p.evaluate(() => { window.__t = null; });
  const t0 = Date.now(); await btn.tap(); await p.waitForFunction((n) => [...document.querySelectorAll(".post-acts button")].some((x) => x.textContent === n && x.getAttribute("aria-pressed") === "true"), name, { timeout: 3000 }).catch(() => {});
  lat.push(`${name}=${Date.now() - t0}ms`); await p.waitForTimeout(500);
}
console.log(`tapped ${total} controls on ${ROUTES.length} pages`); console.log("rating latency (tap to selected):", lat.join(", "));
console.log(rows.length ? rows.map((x) => `${x.r}  [${x.label}]  ${x.issue}`).join("\n") : "every control reacted"); console.log("page errors:", errs.length, errs.slice(0, 3).join(" | "));
await b.close();
