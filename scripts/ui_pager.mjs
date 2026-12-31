// Learn pager check on the bench: every card fits at three screen sizes and two text sizes (a part that cannot fit must offer "Read more"), and swipes move exactly one card.
//   NEEDFUL_BENCH_TOKEN=... NEEDFUL_BENCH_PASS=... CHROME_PATH=... OUT=<dir for one screenshot per size> node scripts/ui_pager.mjs
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const { chromium } = require(
  process.env.PLAYWRIGHT_CORE ||
    process.env.PLAYWRIGHT ||
    "/home/mohdsaad/.nvm/versions/node/v24.18.0/lib/node_modules/@playwright/cli/node_modules/playwright-core",
);
const b = await chromium.launch({ executablePath: process.env.CHROME_PATH });
const sizes = [
  [390, 844],
  [360, 740],
  [320, 640],
];
for (const [w, h] of sizes)
  for (const size of ["xsmall", "small", "normal", "large", "larger"]) {
    const c = await b.newContext({ viewport: { width: w, height: h }, isMobile: true, hasTouch: true });
    if (process.env.NEEDFUL_STYLE)
      await c.addInitScript((st) => {
        try {
          localStorage.setItem("needful.style", st);
        } catch {}
      }, process.env.NEEDFUL_STYLE);
    const p = await c.newPage();
    const errs = [];
    p.on("pageerror", (e) => errs.push(e.message));
    p.on("console", (m) => {
      if (m.type() === "error") errs.push(m.text());
    });
    await p.goto("http://127.0.0.1:8799");
    await p.waitForSelector("form");
    await p.fill("input[name=token]", process.env.NEEDFUL_BENCH_TOKEN);
    await p.fill("input[name=pass]", process.env.NEEDFUL_BENCH_PASS);
    await p.click("button[type=submit]");
    await p.waitForTimeout(13000);
    await p.evaluate((s) => window.NeedfulTheme.setSize(s), size);
    await p.evaluate(() => {
      location.hash = "#/learn";
    });
    await p.waitForTimeout(2500);
    // cards are fitted when you reach them (the one in view and its neighbours), so walk through them one by one like a reader and measure each as it is shown
    const info = await p.evaluate(async () => {
      const g = document.querySelector(".pager").__pager,
        cards = [...document.querySelectorAll(".pager .track > *")],
        vp = document.querySelector(".pager").getBoundingClientRect();
      const bad = [];
      for (let i = 0; i < Math.min(cards.length, 14); i++) {
        if (i) g.go(1);
        await new Promise((r) => setTimeout(r, 60));
        const k = cards[i];
        const o = {
          i,
          k: k.dataset.key,
          over: [...k.querySelectorAll(".slide")].filter(
            (s) => s.scrollHeight > s.clientHeight + 1 && !s.classList.contains("clipped"),
          ).length,
          clipped: k.querySelectorAll(".slide.clipped").length && (k.querySelector(".more-link") || {}).hidden ? 1 : 0,
          cardOver: k.scrollHeight > k.clientHeight + 1,
        };
        if (o.over || o.cardOver || o.clipped) bad.push(o);
      }
      g.set(0);
      return { n: cards.length, vpH: Math.round(vp.height), bad, page: document.documentElement.scrollWidth };
    });
    console.log(
      `${w}x${h} ${size}: cards ${info.n}, pager ${info.vpH}px, page width ${info.page}, problems ${JSON.stringify(info.bad)}`,
    );
    if (size === "normal") {
      if (process.env.OUT) await p.screenshot({ path: `${process.env.OUT}/pager-${w}.png` });
      const cdp = await c.newCDPSession(p);
      const swipe = async (dy, ms) => {
        const x = (195 * w) / 390,
          y0 = dy < 0 ? h * 0.7 : h * 0.3;
        await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y: y0 }] });
        for (let i = 1; i <= 10; i++) {
          await cdp.send("Input.dispatchTouchEvent", {
            type: "touchMove",
            touchPoints: [{ x, y: y0 + (dy * i) / 10 }],
          });
          await p.waitForTimeout(ms / 10);
        }
        await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
        await p.waitForTimeout(500);
      };
      const idx = () => p.evaluate(() => document.querySelector(".pager").__pager.index());
      const seq = [];
      for (const [dy, ms] of [
        [-300, 300],
        [-500, 20],
        [-250, 80],
        [-120, 100],
        [400, 40],
        [-900, 15],
        [500, 300],
      ]) {
        const before = await idx();
        await swipe(dy, ms);
        seq.push(`${before}->${await idx()}`);
      }
      console.log("  swipes:", seq.join("  "));
    }
    // after an answer and after a rotation every slide must still fit or offer Read more
    await p.evaluate(() => {
      const o = document.querySelector(".pager .post.recall .option");
      if (o) o.click();
    });
    await p.waitForTimeout(900);
    await p.setViewportSize({ width: h, height: w });
    await p.waitForTimeout(700);
    await p.setViewportSize({ width: w, height: h });
    await p.waitForTimeout(700);
    const after = await p.evaluate(
      () =>
        [...document.querySelectorAll(".pager .slide")].filter(
          (s) => s.scrollHeight > s.clientHeight + 1 && !s.classList.contains("clipped"),
        ).length,
    );
    console.log(`  after an answer and a rotation: slides clipped without Read more = ${after}`);
    if (errs.length) console.log("  ERRORS", errs.slice(0, 3));
    await c.close();
  }
await b.close();
