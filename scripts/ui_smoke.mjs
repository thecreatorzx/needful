// Visits every screen of the phone app and the laptop app in a real browser and fails on any script error, console error or failed request.
// A development check (needs Playwright; not part of the app). Start the bench first (see docs/setup-guide.md, "Dev bench"), then:
//   NEEDFUL_BENCH_TOKEN=... NEEDFUL_BENCH_PASS=... node scripts/ui_smoke.mjs [phoneUrl] [laptopUrl]
// The token and passphrase are the throwaway values of the bench only; they are read from the environment and never printed.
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
if (!token || !pass) {
  console.error("set NEEDFUL_BENCH_TOKEN and NEEDFUL_BENCH_PASS (bench values)");
  process.exit(2);
}
const problems = [],
  seen = [];
const watch = (page, tag) => {
  page.on("pageerror", (e) => problems.push(`${tag}: page error: ${e.message}`));
  page.on("console", (m) => {
    if (m.type() === "error") problems.push(`${tag}: console error: ${m.text().slice(0, 160)}`);
  });
  page.on("response", (r) => {
    if (r.status() >= 400 && r.request().resourceType() !== "document")
      problems.push(`${tag}: HTTP ${r.status()} ${new URL(r.url()).pathname}`);
  });
  page.on("requestfailed", (r) => problems.push(`${tag}: request failed: ${new URL(r.url()).pathname}`));
};
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined }); // set CHROME_PATH if Playwright cannot find its own build
// PHONE, 390 wide
const pc = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
const p = await pc.newPage();
watch(p, "phone");
await p.goto(phone);
await p.waitForSelector("form");
if (await p.evaluate(() => !document.body.classList.contains("first-run")))
  problems.push("phone: first-run class missing before setup");
await p.fill("input[name=token]", token);
await p.fill("input[name=pass]", pass);
await p.click("button[type=submit]");
await p.waitForTimeout(9000);
for (const route of [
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
  await p.evaluate((r) => {
    location.hash = `#/${r}`;
  }, route);
  await p.waitForTimeout(1500);
  const info = await p.evaluate(() => ({
    h1: (document.querySelector("main h1") || {}).textContent || "",
    sw: document.documentElement.scrollWidth,
    iw: innerWidth,
    empty: !document.querySelector("main").children.length,
  }));
  seen.push(`phone #/${route}: "${info.h1}"`);
  if (!info.h1 || info.empty) problems.push(`phone #/${route}: blank page`);
  if (info.sw > info.iw + 1) problems.push(`phone #/${route}: sideways scroll ${info.sw} > ${info.iw}`);
}
for (const theme of ["dark", "light"]) {
  // the theme switch really changes the page
  await p.evaluate((t) => window.NeedfulTheme.set(t), theme);
  const bg = await p.evaluate(() => getComputedStyle(document.body).backgroundColor);
  if (theme === "dark" && bg !== "rgb(26, 27, 26)") problems.push(`phone: dark background is ${bg}`);
}
// LAPTOP, 1400 wide (sidebar) and 800 wide (top tabs)
for (const [w, h] of [
  [1400, 850],
  [800, 900],
]) {
  const lc = await browser.newContext({ viewport: { width: w, height: h } });
  const l = await lc.newPage();
  watch(l, `laptop${w}`);
  for (const path of [
    "/",
    "/learn",
    "/journal",
    "/week",
    "/timeline",
    "/status",
    "/about",
    "/setup?step=1",
    "/review",
    "/privacy",
    "/model",
    "/static/offline.html",
  ]) {
    const r = await l.goto(laptop + path);
    await l.waitForTimeout(500);
    const info = await l.evaluate(() => ({
      h1: (document.querySelector("h1") || {}).textContent || "",
      sw: document.documentElement.scrollWidth,
      iw: innerWidth,
    }));
    seen.push(`laptop${w} ${path}: ${r.status()} "${info.h1.slice(0, 40)}"`);
    if (r.status() !== 200) problems.push(`laptop${w} ${path}: status ${r.status()}`);
    if (info.sw > info.iw + 1) problems.push(`laptop${w} ${path}: sideways scroll ${info.sw} > ${info.iw}`);
  }
  await lc.close();
}
await browser.close();
console.log(seen.length + " screens visited");
if (problems.length) {
  console.log("PROBLEMS:\n" + [...new Set(problems)].join("\n"));
  process.exit(1);
}
console.log("ui smoke: clean");
