// The zoom hint and the Zoom button on the phone, with real touches. Starts its own local cloud with made-up cards:  node scripts/ui_zoomhint.mjs   (PLAYWRIGHT = path to playwright, if it is not installed globally)
import { createRequire } from "node:module";
import { execSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { LIBRARY_TOKEN, TOKEN, start } from "../cloud/devserver.mjs";
const { chromium } = createRequire(import.meta.url)(
  process.env.PLAYWRIGHT || execSync("npm root -g").toString().trim() + "/playwright",
);
const good = JSON.parse(readFileSync(new URL("../tests/fixtures/digest/cases.json", import.meta.url), "utf8")).find(
    (c) => c.name === "good",
  ),
  PIC = '<svg xmlns="http://www.w3.org/2000/svg" width="4" height="3"><rect width="4" height="3" fill="#ccc"/></svg>';
const s = await start(0),
  base = `http://127.0.0.1:${s.port}`,
  post = (path, items) =>
    fetch(base + path, {
      method: "POST",
      headers: { authorization: "Bearer " + LIBRARY_TOKEN },
      body: JSON.stringify({ items }),
    }).then((r) => {
      if (!r.ok) throw new Error(path);
    });
await post(
  "/v1/library/submit",
  [0, 1, 2, 3].map((i) => ({
    url: `https://blog.example/a${i}`,
    title: `Story ${i}`,
    publisher: `Blog ${i}`,
    published: "2026-12-07",
    source_text: good.text,
    parts: good.raw.parts,
    fact: good.raw.fact,
    action: good.raw.action,
    questions: good.raw.questions,
  })),
);
await post("/v1/media/submit", [
  ...[0, 1, 2].map((i) => ({
    source: "commons",
    kind: "photo",
    url: `https://commons.wikimedia.org/wiki/File:Pump_${i}.svg`,
    media_url: `https://upload.wikimedia.org/a/Pump_${i}.png`,
    title: `How a heat pump works, drawing ${i}`,
    credit: "Ada Example",
    license: "CC BY-SA 4.0",
    license_url: "https://creativecommons.org/licenses/by-sa/4.0/",
    review: "image_caption",
    caption_text:
      "Diagram of a heat pump: a compressor, two heat exchangers and an expansion valve move heat from a cold place to a warm one.",
    summary:
      "The drawing follows one loop of fluid. It is squeezed until hot, gives its warmth to a room, then expands, turns cold and picks up more heat outside before the round starts again.",
  })),
  {
    source: "youtube",
    kind: "video",
    video_id: "abcDEF12345",
    channel_id: "UC" + "a".repeat(22),
    title: "But what is a neural network?",
    credit: "3Blue1Brown",
    published: "2026-10-05",
    review: "title_only",
  },
]);
const b = await chromium.launch();
let bad = 0;
const ok = (c, name) => {
  if (!c) bad++;
  console.log(c ? "ok  " : "FAIL", name);
};
for (const [width, height, size] of [
  [390, 844, ""],
  [320, 568, "larger"],
  [568, 320, ""],
]) {
  const c = await b.newContext({ viewport: { width, height }, isMobile: true, hasTouch: true });
  await c.route(
    (u) => !u.href.startsWith(base),
    (r) =>
      r.fulfill(
        /\.png$/.test(r.request().url()) ? { contentType: "image/svg+xml", body: PIC } : { status: 404, body: "" },
      ),
  );
  if (size) await c.addInitScript((v) => localStorage.setItem("needful.size", v), size);
  const p = await c.newPage(),
    at = `${width}x${height}`;
  await p.goto(base + "/#/setup");
  await p.fill("input[name=token]", TOKEN);
  await p.fill("input[name=pass]", "correct horse battery");
  await p.click("button[type=submit]");
  await p.waitForFunction(() => location.hash === "#/do");
  await p.evaluate(async () => {
    const { journalDay } = await import("/views.js"),
      { IdbStore } = await import("/store.js");
    await new IdbStore().set("snap:snap-learn", {
      updated_at: new Date().toISOString(),
      payload: { date: journalDay(), batch_size: 10, chunks: 1, posts: [], recalls: [] },
    });
  }); // as if the laptop had synced once
  const visit = async (kind) => {
      await p.goto(base + "/#/do");
      await p.evaluate((k) => localStorage.setItem("needful.learnkind", k), kind);
      await p.reload();
      await p.evaluate(() => {
        location.hash = "#/learn";
      });
      await p.waitForSelector(".pager .post:not(.mshell)");
      await p.waitForTimeout(700);
    },
    hint = () => p.evaluate(() => (document.querySelector(".zoomhint") || {}).textContent || "");
  const label = () =>
    p.evaluate(() => {
      const c = document.querySelector(".pager").__pager.current(),
        z = document.querySelector(".fb-zoom"),
        r = z.getBoundingClientRect(),
        n = c.querySelector(".ratebtn").getBoundingClientRect();
      return (
        z.getAttribute("aria-label") ===
          (document.documentElement.classList.contains("reading")
            ? "Zoom out"
            : "Zoom: a bigger view without the tabs") &&
        r.width >= 40 &&
        r.left >= 0 &&
        r.right <= innerWidth &&
        [...document.querySelectorAll(".mchip, .fb-mute:not([hidden])")]
          .filter((e) => e.getClientRects().length)
          .every((e) => e.getBoundingClientRect().right <= r.left + 1) &&
        !(
          Math.min(r.right, n.right) - Math.max(r.left, n.left) > 1 &&
          Math.min(r.bottom, n.bottom) - Math.max(r.top, n.top) > 5
        )
      );
    });
  const zoomed = () => p.evaluate(() => document.documentElement.classList.contains("reading")),
    mid = () =>
      p.evaluate(() => {
        const r = document.querySelector(".zoomhint").getBoundingClientRect();
        return [r.x + r.width / 2, r.y + r.height / 2];
      }),
    twice = async (at) => {
      await p.touchscreen.tap(...at);
      await p.waitForTimeout(60);
      await p.touchscreen.tap(...at);
      await p.waitForTimeout(800);
    };
  await visit("articles");
  ok((await hint()) === "Double-tap to zoom in", `${at}: hint on an article`);
  ok(
    await p.evaluate(() =>
      [...document.querySelectorAll("[role=status]")].some((e) => /^The Zoom button/.test(e.textContent)),
    ),
    `${at}: screen readers hear of the button`,
  );
  ok(await label(), `${at}: label on an article`);
  let h = await mid();
  await twice(h);
  ok((await zoomed()) && (await hint()) === "Double-tap to zoom out", `${at}: zoomed by two taps: how to get out`);
  await p.waitForTimeout(2200);
  ok(!(await hint()), `${at}: gone after a moment`);
  await twice(h);
  ok(!(await zoomed()) && !(await hint()), `${at}: zoomed out, no pill`);
  await twice(h);
  ok((await hint()) === "Double-tap to zoom out", `${at}: said again at the next zoom`);
  await p.goBack();
  await p.waitForTimeout(500);
  await visit("videos");
  if (width > height)
    ok(
      !(await p.evaluate(() =>
        [".tabs", ".feedbar", ".pager .zoomhint"].some((s) => document.querySelector(s)?.getClientRects().length),
      )),
      `${at}: a wide YouTube video held sideways has nothing of ours around it`,
    );
  else {
    ok((await hint()) === "Double-tap outside the video to zoom in", `${at}: a YouTube card says where`);
    ok(await label(), `${at}: label on a YouTube card`);
    const clear = () =>
      p.evaluate(() => {
        const c = document.querySelector(".pager").__pager.current(),
          z = c.querySelector(".zoomhint"),
          s = c.querySelector(".mstage");
        if (!z) return false;
        const a = z.getBoundingClientRect(),
          b = s.querySelector(".mtube").getBoundingClientRect();
        return a.left >= 0 && a.right <= innerWidth + 1 && (a.top >= b.bottom - 1 || a.left >= b.right - 1);
      });
    ok(await clear(), `${at}: not on the player`);
    await p.evaluate(() => document.querySelector(".fb-zoom").click());
    await p.waitForTimeout(800);
    ok(
      (await hint()) === "Double-tap outside the video to zoom out" && (await clear()) && (await label()),
      `${at}: zoomed YouTube: how to get out, not on the player`,
    );
  }
  await p.goBack();
  await p.waitForTimeout(500);
  await visit("photos");
  ok((await hint()) === "Double-tap to zoom in", `${at}: shown again each time Learn opens`);
  await p.waitForTimeout(2600);
  ok(!(await hint()), `${at}: gone after a moment on a photo`);
  await visit("articles");
  ok((await hint()) === "Double-tap to zoom in", `${at}: still shown after you have zoomed`);
  await c.close();
}
await b.close();
s.close();
s.srv.closeAllConnections();
console.log(bad ? `${bad} FAILED` : "ALL OK");
process.exit(bad ? 1 : 0);
