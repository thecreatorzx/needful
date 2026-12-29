// Zooming in Learn on the phone with real touches: two quick taps go in and out on articles, films and photos; one tap, two slow taps and taps on buttons never do. On a YouTube card they count beside the player (scripts/ui_quiet.mjs).
// node scripts/ui_doubletap.mjs [folder for pictures]   (PLAYWRIGHT = path to playwright, if it is not installed globally)
import { createRequire } from "node:module";
import { execSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { LIBRARY_TOKEN, TOKEN, start } from "../cloud/devserver.mjs";
const { chromium } = createRequire(import.meta.url)(
    process.env.PLAYWRIGHT || execSync("npm root -g").toString().trim() + "/playwright",
  ),
  OUT = process.argv[2];
const good = JSON.parse(readFileSync(new URL("../tests/fixtures/digest/cases.json", import.meta.url), "utf8")).find(
    (c) => c.name === "good",
  ),
  PIC = '<svg xmlns="http://www.w3.org/2000/svg" width="4" height="3"><rect width="4" height="3" fill="#ccc"/></svg>',
  four = [0, 1, 2, 3];
const s = await start(0),
  base = `http://127.0.0.1:${s.port}`,
  post = (path, items) =>
    fetch(base + path, {
      method: "POST",
      headers: { authorization: "Bearer " + LIBRARY_TOKEN },
      body: JSON.stringify({ items }),
    }).then(async (r) => {
      const j = await r.json();
      if (!r.ok || (j.rejected || []).length) throw new Error(JSON.stringify(j));
    });
await post(
  "/v1/library/submit",
  four.map((i) => ({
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
  ...four.map((i) => ({
    source: "nasa_images",
    kind: "video",
    url: `https://images.nasa.gov/details/f-${i}`,
    media_url: `https://images-assets.nasa.gov/video/f-${i}/a.mp4`,
    title: `Made-up film ${i}`,
    credit: "NASA",
    license: "Public domain (NASA)",
    duration: 40,
    width: 640,
    height: 360,
    review: "title_only",
  })),
  ...four.map((i) => ({
    source: "commons",
    kind: "photo",
    url: `https://commons.wikimedia.org/wiki/File:P_${i}.svg`,
    media_url: `https://upload.wikimedia.org/a/P_${i}.png`,
    title: `Made-up drawing ${i}`,
    credit: "Ada Example",
    license: "CC BY-SA 4.0",
    license_url: "https://creativecommons.org/licenses/by-sa/4.0/",
    review: "image_caption",
    caption_text:
      "Diagram of a heat pump: a compressor, two heat exchangers and an expansion valve move heat from a cold place to a warm one.",
    summary:
      "The drawing follows one loop of fluid. It is squeezed until hot, gives its warmth to a room, then expands, turns cold and picks up more heat outside before the round starts again.",
  })),
]);
const b = await chromium.launch();
let bad = 0;
const ok = (c, name, got = "") => {
  if (!c) bad++;
  console.log(c ? "ok  " : "FAIL", name, c ? "" : JSON.stringify(got));
};
for (const [width, height] of [
  [390, 844],
  [360, 640],
])
  for (const kind of ["articles", "videos", "photos"]) {
    const c = await b.newContext({ viewport: { width, height }, isMobile: true, hasTouch: true }),
      n = `${width}x${height} ${kind}`;
    await c.route(
      (u) => !u.href.startsWith(base),
      (r) =>
        r.fulfill(
          /\.png$/.test(r.request().url()) ? { contentType: "image/svg+xml", body: PIC } : { status: 404, body: "" },
        ),
    );
    await c.addInitScript((k) => {
      localStorage.setItem("needful.learnkind", k);
      localStorage.setItem("needful.autoplay", "any");
      const on = new WeakSet(),
        P = HTMLMediaElement.prototype,
        tell = (v, t) => setTimeout(() => v.dispatchEvent(new Event(t))); // films that need no file; every start and stop is counted
      window.__plays = 0;
      Object.defineProperty(P, "paused", {
        get() {
          return !on.has(this);
        },
      });
      P.load = () => {};
      Object.defineProperty(P, "src", {
        get() {
          return "";
        },
        set() {},
      });
      P.pause = function () {
        if (on.delete(this)) {
          window.__plays++;
          tell(this, "pause");
        }
      };
      P.play = async function () {
        if (!on.has(this)) window.__plays++;
        on.add(this);
        tell(this, "playing");
      };
    }, kind);
    const p = await c.newPage(),
      errors = [];
    p.on("pageerror", (e) => errors.push(String(e)));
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
    });
    await p.goto(base + "/#/learn");
    await p.waitForSelector(".pager .post:not(.mshell)");
    await p.waitForTimeout(900);
    const wait = (ms) => p.waitForTimeout(ms),
      x = width * 0.4,
      y = height * 0.2,
      /* above a wide film: on the picture two taps skip */ tap = (at = [x, y]) => p.touchscreen.tap(...at),
      twice = async (at) => {
        await tap(at);
        await wait(60);
        await tap(at);
        await wait(600);
      };
    const st = () =>
      p.evaluate(() => {
        const g = document.querySelector(".pager").__pager,
          c = g.current(),
          v = c.querySelector("video");
        return {
          zoomed: document.documentElement.classList.contains("reading"),
          key: c.dataset.key,
          i: g.index(),
          plays: window.__plays,
          on: v ? !v.paused : null,
          rated: (c.querySelector(".ratebtn") || {}).textContent,
          chosen: String(getSelection()),
          scale: visualViewport.scale,
          photo: !!document.querySelector(".mview-full"),
          hint: (document.querySelector(".zoomhint") || {}).textContent || "",
        };
      });
    const mid = (sel) =>
      p.evaluate((q) => {
        const e = document.querySelector(".pager").__pager.current().querySelector(q) || document.querySelector(q),
          r = e.getBoundingClientRect();
        return [r.x + r.width / 2, r.y + r.height / 2];
      }, sel);
    const a = await st();
    ok(
      (kind === "videos" ? /^Double-tap outside the video to/ : /^Double-tap to/).test(a.hint),
      `${n}: the hint says double-tap`,
      a,
    );
    await tap();
    await wait(600);
    let r = await st();
    ok(!r.zoomed && r.hint === a.hint && r.key === a.key, `${n}: one tap does not zoom, the hint stays`, r);
    if (kind === "videos") {
      ok(r.on !== a.on, `${n}: one tap pauses`, [a, r]);
      await tap();
      await wait(600);
      ok((await st()).on === a.on, `${n}: one tap plays`);
    }
    await tap();
    await wait(450);
    await tap();
    await wait(600);
    r = await st();
    ok(!r.zoomed && r.on === a.on, `${n}: two slow taps do not zoom`, r);
    let q = await st();
    await twice();
    r = await st();
    ok(
      r.zoomed &&
        r.key === q.key &&
        r.hint === (kind === "videos" ? "Double-tap outside the video to zoom out" : "Double-tap to zoom out"),
      `${n}: two quick taps zoom in, same card, told how to get out`,
      r,
    );
    ok(r.plays === q.plays && r.on === q.on, `${n}: nothing was paused or started`, [q, r]);
    ok(!r.chosen && r.scale === 1 && r.rated === a.rated, `${n}: no text selected, no browser zoom, not rated`, r);
    if (OUT) await p.screenshot({ path: `${OUT}/${n.replace(" ", "-")}-zoomed.png` });
    await tap();
    await wait(600);
    r = await st();
    ok(r.zoomed, `${n}: zoomed: one tap does not zoom out`);
    if (kind === "videos") {
      ok(r.on !== q.on, `${n}: zoomed: one tap pauses`);
      await tap();
      await wait(600);
    }
    if (kind === "photos") {
      ok(r.photo, `${n}: zoomed: one tap still opens the photo alone, to look closer`);
      await p.goBack();
      await wait(300);
      ok((await st()).zoomed, `${n}: Back closes only that`);
    }
    if (kind !== "photos") {
      await tap();
      await wait(450);
      await tap();
      await wait(600);
      ok((await st()).zoomed, `${n}: zoomed: two slow taps stay`);
    }
    await wait(400);
    q = await st();
    await twice();
    r = await st();
    ok(
      !r.zoomed && r.key === q.key && r.plays === q.plays && !r.photo,
      `${n}: two quick taps zoom out, same card, nothing toggled`,
      [q, r],
    );
    await twice();
    await p.goBack();
    await wait(400);
    ok(!(await st()).zoomed, `${n}: Back zooms out too`);
    // On the small Rate mark the first tap brings the button back and the second opens the answers: they are closed again before going on.
    for (const sel of [".ratebtn", ".fb-mute", ".mbig"]) {
      if (sel === ".fb-mute" || sel === ".mbig") {
        if (kind !== "videos") continue;
        if (sel === ".mbig") {
          await tap();
          await wait(600);
        } else if (await p.evaluate(() => document.querySelector(".fb-mute").hidden)) {
          await p.evaluate(() => document.querySelector(".pager").__pager.current().querySelector(".mloud").click());
          await wait(600);
        }
      }
      q = await st();
      await twice(await mid(sel));
      r = await st();
      ok(!r.zoomed && r.key === q.key, `${n}: two quick taps on ${sel} do not zoom`, r);
      if (
        sel === ".ratebtn" &&
        (await p.evaluate(() => [...document.querySelectorAll(".fan")].some((x) => !x.hidden)))
      ) {
        await tap(await mid(sel));
        await wait(400);
      }
      if (sel === ".mbig") ok(r.on, `${n}: and the film plays`, r);
    }
    if (kind === "videos" || kind === "photos") {
      await tap(await mid(".mchip[aria-pressed=true]"));
      await wait(700);
      ok((await st()).zoomed, `${n}: tapping Videos or Photos opens the bigger view`);
      await p.goBack();
      await wait(500);
    }
    await p.evaluate(() => document.querySelector(".fb-zoom").focus());
    await p.tap(".fb-zoom");
    await wait(400);
    ok((await st()).zoomed, `${n}: the Zoom button zooms`);
    await p.tap(".fb-zoom");
    await wait(400);
    ok(!(await st()).zoomed, `${n}: and the same button zooms out`);
    const cdp = await c.newCDPSession(p),
      touch = (type, pts) =>
        cdp.send("Input.dispatchTouchEvent", { type, touchPoints: pts.map(([X, Y]) => ({ x: X, y: Y })) }),
      swipe = async (dy) => {
        await touch("touchStart", [[x, y]]);
        for (let i = 1; i <= 6; i++) {
          await touch("touchMove", [[x, y + (dy * i) / 6]]);
          await wait(14);
        }
        await touch("touchEnd", []);
        await wait(500);
      };
    q = await st();
    await swipe(-150);
    r = await st();
    ok(r.i === q.i + 1 && !r.zoomed, `${n}: a swipe still turns the card`);
    await swipe(150);
    ok((await st()).i === q.i, `${n}: and back`);
    await p.evaluate(() => {
      for (let i = 0; i < 40; i++) document.querySelector(".pager").__pager.go(-1);
    });
    await wait(400);
    await swipe(120);
    await p
      .waitForFunction(() => /cards? loaded/.test(document.querySelector(".pull").textContent), null, { timeout: 8000 })
      .then(
        () => ok(true, `${n}: pull to refresh works`),
        () => ok(false, `${n}: pull to refresh works`),
      );
    ok(!errors.length, `${n}: no errors`, errors);
    await c.close();
  }
await b.close();
s.close();
s.srv.closeAllConnections();
console.log(bad ? `${bad} FAILED` : "ALL OK");
process.exit(bad ? 1 : 0);
