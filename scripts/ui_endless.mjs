// Continuous Learn on the bench: more cards arrive before the end is reached; pushing to the end puts the first new card under you; there is no "Load more" button.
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
await p.goto("http://127.0.0.1:8799");
await p.waitForSelector("form");
await p.fill("input[name=token]", process.env.NEEDFUL_BENCH_TOKEN);
await p.fill("input[name=pass]", process.env.NEEDFUL_BENCH_PASS);
await p.click("button[type=submit]");
await p.waitForTimeout(14000);
await p.evaluate(() => {
  location.hash = "#/learn";
});
await p.waitForTimeout(2500);
const state = () =>
  p.evaluate(() => {
    const g = document.querySelector(".pager").__pager;
    const k = [...document.querySelectorAll(".pager .track > *")];
    return {
      cards: k.length,
      at: g.index(),
      key: g.current().dataset.key,
      button: [...document.querySelectorAll("button")].some((x) => /load more/i.test(x.textContent)),
      note: (document.querySelector(".feedend .hint") || {}).textContent,
    };
  });
console.log("start", JSON.stringify(await state()));
if (process.env.SLOW)
  await p.route(/\/v1\//, async (r) => {
    await new Promise((x) => setTimeout(x, Number(process.env.SLOW)));
    await r.continue();
  }); // a slow network: sync calls take SLOW ms
for (let round = 1; round <= 3; round++) {
  await p.evaluate(() => {
    const g = document.querySelector(".pager").__pager;
    const n = document.querySelectorAll(".pager .track > *").length;
    for (let i = g.index(); i < n - 1; i++) g.go(1);
  });
  await p.waitForTimeout(300);
  const during = await state();
  const card = await p.evaluate(() => {
    const e = document.querySelector(".feedend");
    return e
      ? {
          loading: e.classList.contains("loading"),
          spinner: getComputedStyle(e, "::before").animationName,
          skel: getComputedStyle(e.querySelector(".skel")).display,
          shown: !e.closest("[inert]"),
        }
      : null;
  });
  console.log("  end card while waiting:", JSON.stringify(card));
  await p.waitForTimeout(Number(process.env.SLOW || 0) + 4000);
  console.log(`round ${round}: on end card note="${during.note}" -> after`, JSON.stringify(await state()));
}
await b.close();
