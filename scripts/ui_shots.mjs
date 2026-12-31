// Screenshot gallery of every phone screen and main state (390x844, light and dark) for design review. Dev tool; bench values come from the environment.
//   NEEDFUL_BENCH_TOKEN=... NEEDFUL_BENCH_PASS=... CHROME_PATH=... node scripts/ui_shots.mjs <outDir> [phoneUrl]
import { createRequire } from "node:module";
import fs from "node:fs";
const require = createRequire(import.meta.url);
const { chromium } = require(
  process.env.PLAYWRIGHT_CORE ||
    "/home/mohdsaad/.nvm/versions/node/v24.18.0/lib/node_modules/@playwright/cli/node_modules/playwright-core",
);
const out = process.argv[2],
  phone = process.argv[3] || "http://127.0.0.1:8799";
const b = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined });
const shots = []; // { name, theme, file }
const ctxOpts = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 1 };
const snap = async (p, name, theme, full = true) => {
  const file = `${name.replace(/[^a-z0-9]+/gi, "-")}-${theme}.jpg`;
  await p.screenshot({ path: `${out}/${file}`, type: "jpeg", quality: 72, fullPage: full });
  shots.push({ name, theme, file });
};
const setTheme = (p, t) => p.evaluate((x) => window.NeedfulTheme.set(x), t);
// first-run screens (fresh origin)
for (const theme of ["light", "dark"]) {
  const c = await b.newContext(ctxOpts);
  const p = await c.newPage();
  await p.goto(phone);
  await p.waitForSelector("form");
  await setTheme(p, theme);
  await p.waitForTimeout(300);
  await snap(p, "First run: set up this phone", theme);
  const show = p.locator("button", { hasText: "Show" }).first();
  if (await show.count()) {
    await p.fill("input[name=token]", "example-token-not-real");
    await show.click();
    await snap(p, "First run: token shown", theme);
  }
  await c.close();
}
const c = await b.newContext(ctxOpts);
const p = await c.newPage();
await p.goto(phone);
await p.waitForSelector("form");
await p.fill("input[name=token]", process.env.NEEDFUL_BENCH_TOKEN);
await p.fill("input[name=pass]", process.env.NEEDFUL_BENCH_PASS);
await p.click("button[type=submit]");
await p.waitForTimeout(14000);
const go = async (r) => {
  await p.evaluate((x) => {
    location.hash = x;
  }, r);
  await p.waitForTimeout(1500);
};
for (const theme of ["light", "dark"]) {
  await setTheme(p, theme);
  for (const [name, route] of [
    ["Do", "#/do"],
    ["Learn (first card)", "#/learn"],
    ["Journal", "#/journal"],
    ["Week", "#/week"],
    ["Timeline", "#/timeline"],
    ["Status", "#/status"],
    ["Review queue", "#/review"],
    ["Privacy ledger", "#/privacy"],
    ["My model", "#/model"],
    ["Appearance", "#/appearance"],
    ["Setup and About me", "#/about"],
    ["Setup step 1 areas", "#/about?step=1"],
    ["Setup step 2 per area", "#/about?step=2"],
    ["Setup step 3 routine", "#/about?step=3"],
    ["Setup step 4 topics", "#/about?step=4"],
    ["Setup step 5 goal", "#/about?step=5"],
    ["Setup step 6 devices", "#/about?step=6"],
  ]) {
    await go(route);
    await snap(p, name, theme, !name.startsWith("Learn"));
  }
  await go("#/journal");
  await p.fill(
    "textarea",
    "Morning: 7:30 to 9:00 did two graph problems. Lunch with a friend. Evening: read a systems design article for an hour and felt good about it.",
  );
  await p.waitForTimeout(300);
  await snap(p, "Journal: typing", theme);
  await p.fill("textarea", "");
  await go("#/status");
  for (const d of await p.locator("details").all()) {
    try {
      await d.evaluate((e) => (e.open = true));
    } catch {}
  }
  await p.waitForTimeout(400);
  await snap(p, "Status: every fold open", theme);
  await go("#/week");
  for (const d of await p.locator("details").all()) {
    try {
      await d.evaluate((e) => (e.open = true));
    } catch {}
  }
  await p.waitForTimeout(300);
  await snap(p, "Week: details open", theme);
  await go("#/do");
  await p.evaluate(() => {
    document.getElementById("more").open = true;
  });
  await p.waitForTimeout(400);
  await snap(p, "More menu open", theme, false);
  await p.evaluate(() => {
    document.getElementById("more").open = false;
  });
  await go("#/learn");
  await p.evaluate(() => {
    const g = document.querySelector(".pager");
    if (g) g.__pager.set(2);
  });
  await p.waitForTimeout(500);
  await snap(p, "Learn: article card", theme, false);
  await p.evaluate(() => {
    const s = document.querySelector(".pager").__pager.current().querySelector(".slides");
    s.scrollTo({ left: s.scrollWidth, behavior: "instant" });
  });
  await p.waitForTimeout(500);
  await snap(p, "Learn: question part", theme, false);
  await p.evaluate(() => {
    document.querySelector(".pager").__pager.current().querySelector(".info").click();
  });
  await p.waitForTimeout(500);
  await snap(p, "Learn: details sheet", theme, false);
  await p.keyboard.press("Escape");
  await p.waitForTimeout(300);
  await p.evaluate(() => {
    const g = document.querySelector(".pager").__pager;
    g.set(g.current().parentElement.children.length - 1);
  });
  await p.waitForTimeout(500);
  await snap(p, "Learn: end card", theme, false);
}
fs.writeFileSync(`${out}/index.json`, JSON.stringify(shots, null, 1));
console.log(shots.length + " screenshots");
await b.close();
