// Tab switch speed on the bench, with the CPU slowed 4x like a mid-range phone: for every switch, the time from the tap until the new page is painted, and how many times
// the page content was replaced afterwards (1 is clean; 2 means a visible refresh). Also long tasks (over 50 ms) while switching and while the Learn feed loads more cards.
//   NEEDFUL_BENCH_TOKEN=... NEEDFUL_BENCH_PASS=... CHROME_PATH=... node scripts/ui_tabs.mjs [phone url]
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const { chromium } = require(
  process.env.PLAYWRIGHT_CORE ||
    process.env.PLAYWRIGHT ||
    "/home/mohdsaad/.nvm/versions/node/v24.18.0/lib/node_modules/@playwright/cli/node_modules/playwright-core",
);
const b = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined });
const c = await b.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
const p = await c.newPage();
if (process.env.NEEDFUL_STYLE)
  await c.addInitScript((st) => {
    try {
      localStorage.setItem("needful.style", st);
    } catch {}
  }, process.env.NEEDFUL_STYLE); // measure a style (spidey) instead of the base one
const errs = [];
p.on("pageerror", (e) => errs.push(e.message));
await p.goto(process.argv[2] || "http://127.0.0.1:8799");
await p.waitForSelector("form");
await p.fill("input[name=token]", process.env.NEEDFUL_BENCH_TOKEN);
await p.fill("input[name=pass]", process.env.NEEDFUL_BENCH_PASS);
await p.click("button[type=submit]");
await p.waitForTimeout(14000);
const cdp = await c.newCDPSession(p);
await cdp.send("Emulation.setCPUThrottlingRate", { rate: 4 });
await p.evaluate(() => {
  window.__long = [];
  new PerformanceObserver((l) => l.getEntries().forEach((e) => window.__long.push(Math.round(e.duration)))).observe({
    entryTypes: ["longtask"],
  });
});
const one = (tab) =>
  p.evaluate(
    (t) =>
      new Promise((res) => {
        const m = document.getElementById("main"),
          t0 = performance.now();
        let swaps = 0,
          first = null;
        const ob = new MutationObserver((recs) => {
          for (const r of recs)
            if (r.addedNodes.length) {
              swaps++;
              if (first === null)
                requestAnimationFrame(() => {
                  first = Math.round(performance.now() - t0);
                });
            }
        });
        ob.observe(m, { childList: true });
        document.querySelector(`#tabs a[data-tab=${t}]`).click();
        setTimeout(() => {
          ob.disconnect();
          res({ ms: first, swaps });
        }, 1200);
      }),
    tab,
  );
const rows = [];
for (const t of ["learn", "journal", "do", "learn", "journal", "do", "learn", "do"]) {
  const r = await one(t);
  rows.push(`${t} ${r.ms}ms x${r.swaps}`);
}
console.log("one at a time, 4x slower CPU (paint ms, page replaced N times):", rows.join(" | "));
const burst = await p.evaluate(async () => {
  const tabs = ["learn", "journal", "do", "learn", "do", "journal", "learn", "journal", "do", "learn"];
  const t0 = performance.now();
  for (const t of tabs) {
    document.querySelector(`#tabs a[data-tab=${t}]`).click();
    await new Promise((r) => setTimeout(r, 350));
  }
  await new Promise((r) => setTimeout(r, 600));
  return {
    total: Math.round(performance.now() - t0),
    last: location.hash,
    h1: (document.querySelector("#main h1") || {}).textContent,
  };
});
console.log("10 switches 350 ms apart:", JSON.stringify(burst), "page errors:", errs.length);
console.log("long tasks over 50 ms while switching:", JSON.stringify(await p.evaluate(() => window.__long)));
await b.close();
