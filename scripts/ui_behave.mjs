// Behaviour checks on the bench phone app: a tapped rating stays pressed; the Journal day strip keeps its position after Do -> Journal -> Do -> Journal (page cache);
// a sync redraw does not wipe an unsaved Setup choice; the page help sheet opens at the top; start-page option works.
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const { chromium } = require(
  process.env.PLAYWRIGHT_CORE ||
    process.env.PLAYWRIGHT ||
    "/home/mohdsaad/.nvm/versions/node/v24.18.0/lib/node_modules/@playwright/cli/node_modules/playwright-core",
);
const b = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined });
const p = await (
  await b.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true })
).newPage();
const errs = [],
  fails = [];
p.on("pageerror", (e) => errs.push(e.message));
const ok = (c, m) => {
  if (!c) fails.push(m);
  console.log((c ? "ok   " : "FAIL ") + m);
};
await p.goto(process.argv[2] || "http://127.0.0.1:8799");
await p.waitForSelector("form");
await p.fill("input[name=token]", process.env.NEEDFUL_BENCH_TOKEN);
await p.fill("input[name=pass]", process.env.NEEDFUL_BENCH_PASS);
await p.click("button[type=submit]");
await p.waitForTimeout(14000);
const go = async (h) => {
  await p.evaluate((x) => {
    location.hash = x;
  }, h);
  await p.waitForTimeout(900);
  await p.evaluate(() => document.querySelector("#main .tip button")?.click());
}; // the first-visit line is dismissed, as its reader would
await go("#/week");
await p.evaluate(() =>
  document.querySelectorAll("#main details.fold").forEach((d) => {
    d.open = true;
  }),
);
const rate = p.locator(".seg button[aria-label^='4:']").first();
if (await rate.count()) {
  await rate.click();
  await p.waitForTimeout(700);
  ok(
    (await p.locator(".seg button[aria-label^='4:']").first().getAttribute("aria-pressed")) === "true",
    "Week: tapped rating 4 stays pressed",
  );
} else ok(true, "Week: no rating rows on this bench (skipped)");
await go("#/journal");
const strip = () =>
  p.evaluate(() => {
    const s = document.querySelector(".daystrip");
    return s ? Math.round(s.scrollLeft) : -1;
  });
const s1 = await strip();
await go("#/do");
await go("#/journal");
const s2 = await strip();
ok(s1 === s2, `Journal: day strip position kept through the cache (${s1} -> ${s2})`);
await go("#/about?step=2");
const seg = p.locator("#main .seg button").nth(1);
if (await seg.count()) {
  await seg.click();
  const before = await p.evaluate(() => document.querySelectorAll("#main .seg button[aria-pressed=true]").length);
  await p.evaluate(() => window.dispatchEvent(new Event("online")));
  await p.waitForTimeout(1500);
  const dirty = await p.evaluate(() => document.getElementById("main").dataset.dirty);
  ok(dirty === "1", "Setup: a tapped choice marks the form unsaved (sync redraws hold off)");
  ok(before >= 1, "Setup: choice is pressed");
} else ok(true, "Setup: step has no segment control (skipped)");
await go("#/status");
await p.click(".pagehead .info");
await p.waitForTimeout(400);
ok((await p.evaluate(() => document.querySelector("dialog.sheet").scrollTop)) === 0, "Help sheet opens at the top");
await p.keyboard.press("Escape");
await go("#/appearance");
await p.locator("button.sz0").click();
await p.waitForTimeout(300);
ok((await p.evaluate(() => document.documentElement.dataset.size)) === "xsmall", "Appearance: Very small applies");
await p.locator("button.sz2").click();
// real touch swipes (CDP): the page follows the finger
const cdp = await p.context().newCDPSession(p);
const swipe = async (x0, y0, x1, y1) => {
  const pt = (x, y) => [{ x, y, id: 1 }];
  await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: pt(x0, y0) });
  for (let i = 1; i <= 6; i++) {
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchMove",
      touchPoints: pt(x0 + ((x1 - x0) * i) / 6, y0 + ((y1 - y0) * i) / 6),
    });
    await p.waitForTimeout(16);
  }
  await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
  await p.waitForTimeout(700);
};
await go("#/do");
await swipe(300, 420, 120, 430);
ok((await p.evaluate(() => location.hash)) === "#/learn", "swipe left on Do goes to Learn");
await swipe(100, 700, 300, 705);
ok((await p.evaluate(() => location.hash)) === "#/do", "swipe right on Learn (outside the cards) goes back to Do");
await go("#/journal");
await swipe(60, 600, 330, 605);
ok((await p.evaluate(() => location.hash)) === "#/learn", "swipe right on Journal goes to Learn");
await go("#/journal");
await p
  .locator("textarea")
  .first()
  .tap()
  .catch(() => {});
await swipe(300, 300, 100, 305);
ok((await p.evaluate(() => location.hash)) === "#/journal", "swipe starting in the writing box does nothing");
await go("#/do");
await swipe(10, 420, 220, 425);
const hh = await p.evaluate(() => location.hash);
ok(hh === "#/do", "a swipe from the screen edge is left to the phone (" + hh + ")");
await go("#/about?step=2");
const hasForm = await p.locator("#main form").count();
if (hasForm) await swipe(300, 150, 100, 155);
const h3 = await p.evaluate(() => location.hash);
ok(!hasForm || h3 === "#/about?step=3", "swipe left in Setup goes to the next step (" + h3 + ")");
await go("#/learn");
await p.waitForTimeout(500);
const parts = await p.evaluate(
  () =>
    document.querySelector(".pager .post:not([inert]) .slides, .pager .track > :not([inert]) .slides")?.children
      .length || 0,
);
if (parts > 1) {
  await swipe(320, 400, 80, 405);
  const r = await p.evaluate(() => ({
    h: location.hash,
    x: Math.round((document.querySelector(".pager .track > :not([inert]) .slides") || {}).scrollLeft || 0),
  }));
  ok(
    r.h === "#/learn" && r.x > 100,
    `swiping a card's text moves to its next part and stays on Learn (${JSON.stringify(r)})`,
  );
} else ok(true, "Learn: no multi-part card on screen (skipped)");
await go("#/appearance");
await p.evaluate(() => window.NeedfulTheme.getOpt && localStorage.setItem("needful.swipe", "off"));
await go("#/do");
await swipe(300, 420, 120, 430);
ok((await p.evaluate(() => location.hash)) === "#/do", "with Swipe set to Off, a swipe does nothing");
await p.evaluate(() => localStorage.removeItem("needful.swipe"));
// swipes walk the whole page order, More pages included (Do, Learn, Journal, Week, Timeline, Review, Setup, Learn preferences, Appearance, Status, Privacy), and More stays lit
await go("#/journal");
await swipe(300, 110, 120, 115);
ok((await p.evaluate(() => location.hash)) === "#/week", "swipe left on Journal goes on to Week (first More page)");
ok(
  await p.evaluate(() => document.getElementById("more").hasAttribute("data-active")),
  "More stays lit on a More page",
);
await swipe(100, 700, 300, 705);
ok((await p.evaluate(() => location.hash)) === "#/journal", "swipe right on Week goes back to Journal");
await go("#/week");
await swipe(300, 420, 120, 430);
ok((await p.evaluate(() => location.hash)) === "#/timeline", "swipe left on Week goes to Timeline");
await swipe(100, 700, 300, 705);
ok((await p.evaluate(() => location.hash)) === "#/week", "swipe right on Timeline goes back to Week (not to Journal)");
await go("#/status");
await p.waitForTimeout(1200);
await swipe(100, 110, 300, 115);
ok((await p.evaluate(() => location.hash)) === "#/appearance", "swipe right on Status goes to Appearance");

// word suggestions: put a learned model into the phone store, reload, type in the Journal box
await p.evaluate(async () => {
  const { newModel, learn } = await import("/lib/predict.js");
  const m = newModel();
  learn(
    m,
    "practised graph problems for an hour. read the interview notes. practised graph problems again. went for a walk. practised dynamic programming. read the system design notes. ".repeat(
      4,
    ),
    Date.now() - 86400000,
  );
  await new Promise((res, rej) => {
    const r = indexedDB.open("needful");
    r.onsuccess = () => {
      const t = r.result.transaction("kv", "readwrite");
      t.objectStore("kv").put(m, "kv:predict");
      t.oncomplete = res;
      t.onerror = rej;
    };
    r.onerror = rej;
  });
});
await p.reload();
await p.waitForTimeout(6000);
await go("#/journal");
await p.locator("textarea").first().click();
await p.keyboard.type("today I practised gr", { delay: 20 });
await p.waitForTimeout(400);
const pills = await p.evaluate(() => [...document.querySelectorAll(".suggestbar button")].map((b) => b.textContent));
ok(pills.includes("graph"), "suggestion bar offers 'graph' for 'gr' (" + pills.join(",") + ")");
await p.locator(".suggestbar button", { hasText: "graph" }).first().tap();
await p.waitForTimeout(300);
const st = await p.evaluate(() => ({
  v: document.querySelector("textarea").value,
  focus: document.activeElement.tagName,
}));
ok(
  st.v === "today I practised graph " && st.focus === "TEXTAREA",
  "tapping a pill inserts the word and keeps the field focused (" + JSON.stringify(st) + ")",
);
const next = await p.evaluate(() => [...document.querySelectorAll(".suggestbar button")].map((b) => b.textContent));
ok(next[0] === "problems", "next-word suggestion after 'practised graph' is 'problems' (" + next.join(",") + ")");
await p.evaluate(() => {
  localStorage.setItem("needful.predict", "off");
});
await go("#/do");
await go("#/journal");
await p.locator("textarea").first().click();
await p.keyboard.type("practised gr", { delay: 20 });
ok(
  await p.evaluate(
    () =>
      document.querySelector(".suggestbar") === null ||
      document.querySelector(".suggestbar").hidden ||
      !document.querySelector(".suggestbar button"),
  ),
  "with suggestions Off the bar stays hidden",
);
await p.evaluate(() => localStorage.removeItem("needful.predict"));
// Clear really clears: a saved entry is learned once, Clear wipes it, and the same entry is not learned again
// raw IndexedDB access (the page has a strict CSP, so no eval): ops are [method, ...args] on the "kv" store
const idb = (...ops) =>
  p.evaluate(
    (ops) =>
      new Promise((res, rej) => {
        const r = indexedDB.open("needful");
        r.onerror = () => rej(r.error);
        r.onsuccess = () => {
          const t = r.result.transaction("kv", "readwrite"),
            st = t.objectStore("kv");
          let last;
          for (const [m, ...a] of ops) last = st[m](...a);
          t.oncomplete = () => res(last && last.result);
          t.onerror = () => rej(t.error);
        };
      }),
    ops,
  );
const entry =
  "practised graph problems for an hour and then read the interview notes. went for a walk after lunch. practised dynamic programming before dinner. read the system design notes in the evening. wrote down what went well today and what to change tomorrow morning.";
await idb(
  ["delete", "kv:predict"],
  ["delete", "kv:predict-skip"],
  ["put", { text: entry, saved: true }, "journal:2026-12-10"],
);
await p.reload();
await p.waitForTimeout(5000);
await go("#/journal");
await p.waitForTimeout(6000);
ok(!!(await idb(["get", "kv:predict"])), "a saved entry is learned in idle time after the Journal opens");
await go("#/appearance");
await p.getByRole("button", { name: "Clear learned suggestions" }).click();
await p.waitForTimeout(800);
ok(!(await idb(["get", "kv:predict"])), "Clear removes what was learned");
await go("#/do");
await go("#/journal");
await p.waitForTimeout(6000);
ok(!(await idb(["get", "kv:predict"])), "the same entry is not learned again after Clear");
await idb(["delete", "kv:predict-skip"], ["delete", "journal:2026-12-10"]);
// animations: in the Spider-Man style only transform/opacity animate; with Reduce motion nothing runs; typing pauses them
await p.evaluate(() => {
  localStorage.setItem("needful.style", "spidey");
  localStorage.removeItem("needful.motion");
});
await p.reload();
await p.waitForTimeout(4000);
await go("#/do");
const anim = () =>
  p.evaluate(() =>
    document
      .getAnimations()
      .filter((a) => a.playState === "running")
      .map((a) =>
        (a.effect ? a.effect.getKeyframes().flatMap((k) => Object.keys(k)) : []).filter(
          (k) => !["offset", "easing", "composite", "computedOffset"].includes(k),
        ),
      ),
  );
const run = await anim();
const props = [...new Set(run.flat())];
ok(
  run.length >= 3 && props.every((k) => ["transform", "opacity", "rotate"].includes(k)),
  "Spider-Man animations run and only move transform/opacity (" + props.join(",") + ", " + run.length + " running)",
);
await go("#/journal");
await p.locator("textarea").first().click();
await p.waitForTimeout(300);
ok((await anim()).length === 0, "animations pause while you type");
await p.evaluate(() => {
  document.activeElement.blur();
  localStorage.setItem("needful.motion", "reduce");
  location.reload();
});
await p.waitForTimeout(4000);
ok((await anim()).length === 0, "with Reduce motion nothing animates");
await p.evaluate(() => {
  localStorage.setItem("needful.motion", "system");
  localStorage.removeItem("needful.motion");
});
await p.reload();
await p.waitForTimeout(4000);
// effects that answer actions (Lively): page swing + thread, web shot + stuck card, tingle, crawler, parallax var
await p.waitForTimeout(700);
await p.evaluate(() => {
  location.hash = "#/week";
});
await p.waitForTimeout(60);
ok(
  await p.evaluate(
    () => document.getElementById("main").classList.contains("swing") && !!document.querySelector(".web-line.top"),
  ),
  "Spider-Man: a page change slides in with a web thread",
);
await p.waitForTimeout(700);
await p.evaluate(() => {
  location.hash = "#/learn";
});
await p.waitForTimeout(60);
ok(
  await p.evaluate(() => !document.getElementById("main").classList.contains("swing")),
  "no page effect on Learn (its pager is fixed)",
);
await go("#/do");
await p.evaluate(() => window.__needfulCrawlForTest());
await p.waitForTimeout(500);
ok(
  await p.evaluate(() => {
    const c = document.querySelector(".crawler");
    return !!c && c.getAnimations().length === 1;
  }),
  "Spider-Man: a spider walks along the bottom",
);
await p.evaluate(() => {
  localStorage.setItem("needful.fx", "calm");
});
await p.reload();
await p.waitForTimeout(3500);
await p.evaluate(() => {
  location.hash = "#/journal";
});
await p.waitForTimeout(150);
const calm = await p.evaluate(() => ({
  swing: document.getElementById("main").classList.contains("swing"),
  line: !!document.querySelector(".web-line"),
  run: document
    .getAnimations()
    .filter((a) => a.playState === "running" && !(a instanceof CSSTransition))
    .map(
      (a) =>
        (a.animationName || "transition") +
        "@" +
        (a.effect && a.effect.target ? a.effect.target.tagName + "." + a.effect.target.className : "?"),
    ),
}));
ok(
  !calm.swing && !calm.line && calm.run.length === 0,
  "with Calm there are no page effects and no ambient animation " + JSON.stringify(calm),
);
await p.evaluate(() => {
  localStorage.removeItem("needful.fx");
  localStorage.setItem("needful.motion", "reduce");
});
await go("#/appearance");
await p.reload();
await p.waitForTimeout(3500);
await go("#/appearance");
ok(
  (await p.locator(".motion-warn").count()) === 1,
  "Appearance warns that Reduce motion switches the Spider-Man animations off",
);
// Spider-Verse interactions: tap the corner spider (ZIP! callout, it leaves, later drops back on a thread), callout on a finished action, eyes squint on Do, sounds do not throw
await p.evaluate(() => {
  localStorage.setItem("needful.style", "spidey");
  localStorage.removeItem("needful.motion");
  localStorage.removeItem("needful.fx");
});
await p.reload();
await p.waitForTimeout(3500);
await go("#/do");
await p.evaluate(() => document.querySelector(".web-spider i").click());
await p.waitForTimeout(40);
ok(
  await p.evaluate(
    () =>
      document.querySelector(".web-spider").classList.contains("startle") &&
      document.querySelector(".impact").classList.contains("at"),
  ),
  "the spider startles first and its callout appears beside it",
);
await p.waitForTimeout(300);
ok(
  await p.evaluate(
    () =>
      document.querySelector(".web-spider").classList.contains("gone") &&
      document.querySelector(".impact.on .impact-word").textContent === "ZIP!",
  ),
  "tapping the corner spider sends it away with a ZIP! callout",
);
await p.waitForTimeout(7100);
ok(
  await p.evaluate(
    () =>
      document.querySelector(".web-spider").classList.contains("rappel") ||
      !document.querySelector(".web-spider").classList.contains("gone"),
  ),
  "the spider comes back after a few seconds",
);
await p.waitForTimeout(1500);
await p.evaluate(() => window.NeedfulTheme.haptic("ok"));
await p.waitForTimeout(120);
ok(
  await p.evaluate(
    () => !!document.querySelector(".impact.on") && document.documentElement.classList.contains("react-eyes"),
  ),
  "a finished action shows a comic callout and the bust squints",
);
await p.evaluate(() => window.NeedfulTheme.haptic("fail"));
await p.waitForTimeout(700);
await p.evaluate(() => window.NeedfulTheme.haptic("fail"));
await p.waitForTimeout(120);
ok(
  await p.evaluate(
    () =>
      document.querySelector(".impact").dataset.kind === "err" &&
      document.querySelector(".impact-word").textContent === "THIZZZ!",
  ),
  "a failed action shows THIZZZ!",
);
await p.evaluate(() => window.__needfulCrawlForTest());
await p.waitForTimeout(100);
await p.evaluate(() => document.querySelector(".crawler").click());
await p.waitForTimeout(40);
ok(
  await p.evaluate(() => document.querySelector(".crawler").classList.contains("startle")),
  "the bottom spider startles when tapped",
);
ok(
  await p.evaluate(() => document.documentElement.classList.contains("react-wide")),
  "the Spider-Man bust widens its eyes when a spider is tapped",
);
await p.waitForTimeout(300);
ok(await p.evaluate(() => document.querySelector(".crawler").classList.contains("bolt")), "then it bolts away");
for (const k of ["eyes", "wide", "glare", "happy", "excited", "sad", "lookl", "lookr", "blink"]) {
  await p.evaluate((k) => window.NeedfulTheme.face(k), k);
  await p.waitForTimeout(90);
  ok(
    await p.evaluate(
      (k) =>
        document.documentElement.classList.contains("react-" + k) &&
        document.querySelectorAll("[class*=react-]").length === 1,
      k,
    ),
    "the bust shows the face: " + k,
  );
  await p.waitForTimeout(1700);
}
{
  // the swipe web: anchored where the finger went down, stretching to the finger, letting go when the page turns
  await go("#/week");
  await p.waitForTimeout(1200);
  const cdp = await p.context().newCDPSession(p),
    tt = (type, x, y) =>
      cdp.send("Input.dispatchTouchEvent", { type, touchPoints: type === "touchEnd" ? [] : [{ x, y }] });
  await tt("touchStart", 300, 420);
  for (let x = 300; x > 200; x -= 20) {
    await tt("touchMove", x, 423);
    await p.waitForTimeout(16);
  }
  const w = await p.evaluate(() => {
    const s = document.querySelector(".swipe-web"),
      m = s && s.querySelector(".sw-main");
    return (
      s && {
        on: s.classList.contains("on"),
        d: m.getAttribute("d"),
        tip: s.querySelector(".sw-tip").getAttribute("cx"),
      }
    );
  });
  ok(
    !!w && w.on && w.d.startsWith("M300.0 420.0") && Math.abs(parseFloat(w.tip) - 220) < 1.5,
    "the swipe web is anchored at the touch point and ends at the finger " + JSON.stringify(w),
  );
  await tt("touchEnd");
  await p.waitForTimeout(500);
  ok(await p.evaluate(() => !document.querySelector(".swipe-web.on")), "the swipe web is gone after the finger lifts");
}
const noInline = await p.evaluate(() =>
  [...document.querySelectorAll("[style]")]
    .filter((e) => !/^(--|left|top|width|height|transform|font-size|bottom|right)/.test(e.getAttribute("style").trim()))
    .map((e) => e.tagName)
    .slice(0, 3),
);
ok(noInline.length === 0, "the theme adds no stray inline styles " + noInline.join(","));
await p.evaluate(() => {
  localStorage.removeItem("needful.style");
  localStorage.removeItem("needful.motion");
});
ok(errs.length === 0, "no page errors " + errs.join("; "));
await b.close();
process.exit(fails.length ? 1 : 0);
