// The quiet Learn page on the phone, with real touches and made-up cards: Rate that shrinks to a mark, titles and buttons that leave our own videos and photos, Unmute, two taps beside YouTube's player,
// two fingers on a photo, and the message about the laptop.   node scripts/ui_quiet.mjs [folder for pictures]   (PLAYWRIGHT = path to playwright, if it is not installed globally)
// YouTube is a stand-in page that speaks like its player (and obeys mute, unMute and playVideo); films "play" without a file. The real player and a real phone are not used.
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
  b = await chromium.launch(),
  PIC =
    '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="300"><rect width="400" height="300" fill="#ccc"/><circle cx="200" cy="150" r="60"/></svg>';
let bad = 0;
const ok = (c, name, got = "") => {
  if (!c) bad++;
  console.log(c ? "ok  " : "FAIL", name, c ? "" : JSON.stringify(got));
};
const tube = (i, vertical = false) => ({
  source: "youtube",
  kind: "video",
  video_id: `yt${String(i).padStart(9, "0")}`,
  channel_id: "UC" + "a".repeat(22),
  title: `Made-up video ${i}`,
  credit: "Example",
  published: "2026-10-05",
  review: "title_only",
  vertical,
});
const film = (i) => ({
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
});
const photo = (i) => ({
  source: "commons",
  kind: "photo",
  url: `https://commons.wikimedia.org/wiki/File:P_${i}.png`,
  media_url: `https://upload.wikimedia.org/wikipedia/commons/a/ab/P_${i}.png`,
  title: `Made-up photo ${i}`,
  credit: "Ada",
  license: "CC BY-SA 4.0",
  license_url: "https://creativecommons.org/licenses/by-sa/4.0/",
  review: "image_caption",
  caption_text:
    "Diagram of a heat pump: a compressor, two heat exchangers and an expansion valve move heat from a cold place to a warm one.",
  summary:
    "The drawing follows one loop of fluid. It is squeezed until hot, gives its warmth to a room, then expands, turns cold and picks up more heat outside before the round starts again.",
});
const PLAYER = (refuse) => `<body style="margin:0;background:#111;color:#fff;height:100vh"><script>
let muted = new URL(location).searchParams.get("mute") === "1", st = -1, heard = 0; window.orders = []; const say = (o) => parent.postMessage(JSON.stringify(o), "*"), tell = () => { window.now = { muted, st }; say({ event: "infoDelivery", info: { muted, playerState: st, currentTime: window.at } }); }; window.at = 30; window.seeks = [];
addEventListener("message", (e) => { const d = JSON.parse(e.data); if (d.event === "listening" && !heard++) { say({ event: "initialDelivery", info: { muted, playerState: -1 } }); setTimeout(() => { st = 1; tell(); }, 50); }
  if (d.event === "command" && d.func !== "addEventListener") { orders.push(d.func); if (d.func === "seekTo") { window.seeks.push(d.args[0]); window.at = d.args[0]; } if (d.func === "unMute") { muted = false; if (${refuse}) st = 2; } if (d.func === "mute") muted = true; if (d.func === "playVideo") st = 1; tell(); } });
window.pause = (on) => { st = on ? 2 : 1; tell(); };</script>`;

async function phone({ width = 390, height = 844, media = [], articles = 0, kind = "mix", keep = {} }) {
  const s = await start(0),
    base = `http://127.0.0.1:${s.port}`,
    state = { refuse: false },
    send = (path, items) =>
      fetch(base + path, {
        method: "POST",
        headers: { authorization: "Bearer " + LIBRARY_TOKEN },
        body: JSON.stringify({ items }),
      }).then(async (r) => {
        const j = await r.json();
        if (!r.ok || (j.rejected || []).length) throw new Error(JSON.stringify(j));
      });
  if (articles)
    await send(
      "/v1/library/submit",
      Array.from({ length: articles }, (_, i) => ({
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
  if (media.length) await send("/v1/media/submit", media);
  const c = await b.newContext({ viewport: { width, height }, isMobile: true, hasTouch: true });
  await c.route(
    (u) => !u.href.startsWith(base),
    (r) => {
      const u = r.request().url();
      return r.fulfill(
        u.includes("/embed/")
          ? { contentType: "text/html", body: PLAYER(state.refuse) }
          : /\.png$/.test(u)
            ? { contentType: "image/svg+xml", body: PIC }
            : { status: 404, body: "" },
      );
    },
  );
  await c.addInitScript(
    ([k, more]) => {
      if (location.protocol !== "http:") return;
      localStorage.setItem("needful.learnkind", k);
      localStorage.setItem("needful.autoplay", "any");
      for (const [x, v] of Object.entries(more)) localStorage.setItem(x, v);
      const on = new WeakSet(),
        P = HTMLMediaElement.prototype,
        tell = (v, t) => setTimeout(() => v.dispatchEvent(new Event(t)));
      Object.defineProperty(P, "paused", {
        get() {
          return !on.has(this);
        },
      });
      P.load = () => {};
      P.pause = function () {
        if (on.delete(this)) tell(this, "pause");
      };
      Object.defineProperty(P, "src", {
        get() {
          return "";
        },
        set() {},
      });
      P.play = async function () {
        on.add(this);
        tell(this, "playing");
      };
    },
    [kind, keep],
  );
  const page = await c.newPage(),
    errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => {
    if (/Content Security|postMessage|Unable to preventDefault/.test(m.text())) errors.push(m.text());
  });
  await page.goto(base + "/#/setup");
  await page.fill("input[name=token]", TOKEN);
  await page.fill("input[name=pass]", "correct horse battery");
  await page.click("button[type=submit]");
  await page.waitForFunction(() => location.hash === "#/do");
  await page.evaluate(async () => {
    const { journalDay } = await import("/views.js"),
      { IdbStore } = await import("/store.js");
    await new IdbStore().set("snap:snap-learn", {
      updated_at: new Date().toISOString(),
      payload: { date: journalDay(), batch_size: 10, chunks: 1, posts: [], recalls: [] },
    });
  });
  const open = async () => {
    await page.goto(base + "/#/do");
    await page.waitForTimeout(300);
    await page.goto(base + "/#/learn");
    await page.waitForSelector(".pager .post:not(.mshell)", { timeout: 15000 });
    await page.waitForFunction(() => !document.documentElement.hasAttribute("data-intro"));
  };
  await open();
  const cdp = await c.newCDPSession(page),
    wait = (ms) => page.waitForTimeout(ms),
    touch = (type, pts) =>
      cdp.send("Input.dispatchTouchEvent", { type, touchPoints: pts.map(([x, y], id) => ({ x, y, id })) });
  const tap = (x, y) => page.touchscreen.tap(x, y),
    twice = async (x, y) => {
      await tap(x, y);
      await wait(60);
      await tap(x, y);
      await wait(700);
    };
  const at = (sel) =>
    page.evaluate((q) => {
      const e = document.querySelector(".pager").__pager.current().querySelector(q) || document.querySelector(q);
      if (!e) return null;
      const r = e.getBoundingClientRect();
      return {
        x: r.left + r.width / 2,
        y: r.top + r.height / 2,
        l: r.left,
        t: r.top,
        r: r.right,
        b: r.bottom,
        w: r.width,
        h: r.height,
      };
    }, sel);
  const press = async (sel) => {
    const r = await at(sel);
    await tap(r.x, r.y);
  };
  const st = () =>
    page.evaluate(() => {
      const g = document.querySelector(".pager").__pager,
        c = g.current(),
        v = c.querySelector("video"),
        R = c.querySelector(".ratebtn"),
        see = (q) => {
          const e = c.querySelector(q) || document.querySelector(q);
          if (!e || !e.getClientRects().length) return false;
          for (let n = e; n && n.nodeType === 1; n = n.parentElement) {
            const s = getComputedStyle(n);
            if (s.visibility === "hidden" || +s.opacity < 0.5) return false;
          }
          const h = e.getBoundingClientRect();
          return h.width > 2;
        };
      return {
        i: g.index(),
        zoomed: document.documentElement.classList.contains("reading"),
        whole: document.body.classList.contains("ratefull"),
        rate: R ? Math.round(R.getBoundingClientRect().width) : 0,
        word: see(".ratebtn > span"),
        icon:
          R &&
          [...R.querySelectorAll(".mi")]
            .filter((x) => x.getClientRects().length)
            .map((x) => x.getAttribute("class").replace("mi mi-", ""))
            .join(),
        fan: !!c.querySelector(".rate.open"),
        title: see(".mtitle"),
        line: see(".dk-line"),
        ctl: see(".dk-ctl"),
        mark: see(".ratebtn"),
        mute: see(".fb-mute"),
        loud: see(".mloud"),
        zoom: see(".fb-zoom"),
        play: see(".mbig"),
        on: v ? !v.paused : null,
        muted: v ? v.muted : null,
        photo: document.querySelector(".mview-full") ? +document.querySelector(".mview-full").dataset.zoom : 0,
        slide: +c.dataset.slide || 0,
        hash: location.hash,
      };
    });
  return {
    page,
    c,
    cdp,
    state,
    touch,
    wait,
    tap,
    twice,
    at,
    press,
    st,
    open,
    base,
    width,
    height,
    go: async (d) => {
      await page.evaluate((x) => document.querySelector(".pager").__pager.go(x), d);
      await wait(500);
    },
    shot: async (n) => {
      if (OUT) await page.screenshot({ path: `${OUT}/${n}.png` });
    },
    drag: async (from, to) => {
      await touch("touchStart", [from]);
      for (let i = 1; i <= 8; i++) {
        await touch("touchMove", [[from[0] + ((to[0] - from[0]) * i) / 8, from[1] + ((to[1] - from[1]) * i) / 8]]);
        await wait(16);
      }
      await touch("touchEnd", []);
      await wait(300);
    },
    pinch: async (x, y, a, z, flat = true) => {
      const p = (d) =>
        flat
          ? [
              [x - d, y],
              [x + d, y],
            ]
          : [
              [x, y - d],
              [x, y + d],
            ];
      await touch("touchStart", [p(a)[0]]);
      await touch("touchStart", p(a));
      for (let i = 1; i <= 10; i++) {
        await touch("touchMove", p(a + ((z - a) * i) / 10));
        await wait(16);
      }
      const mid = await st();
      await touch("touchEnd", [p(z)[0]]);
      await touch("touchEnd", []);
      await wait(500);
      return mid;
    },
    done: async (n) => {
      ok(!errors.length, `${n}: no errors`, errors);
      await c.close();
      s.close();
      s.srv.closeAllConnections();
    },
  };
}

// ---- 1. Rate: whole for 2 s when Learn or a filter opens, then a mark; a tap brings it back for 3 s; a drag from the mark works; afterwards your answer
for (const [width, height] of [
  [390, 844],
  [320, 568],
]) {
  const n = `Rate ${width}`,
    p = await phone({ width, height, articles: 5, kind: "articles" });
  let r = await p.st();
  ok(r.whole && r.rate === 60 && r.word, `${n}: whole when Learn opens`, r);
  await p.wait(2300);
  r = await p.st();
  ok(!r.whole && r.icon === "star" && !r.word && r.rate === 44, `${n}: then a small arrow, 44 px for the finger`, r);
  await p.go(1);
  ok(!(await p.st()).whole, `${n}: turning cards leaves it small`);
  await p.press(".ratebtn");
  await p.wait(200);
  r = await p.st();
  ok(r.whole && !r.fan && r.word, `${n}: a tap on the arrow brings it back, nothing else`, r);
  await p.wait(2300);
  ok((await p.st()).whole, `${n}: still there after 2.5 s`);
  await p.wait(1000);
  ok(!(await p.st()).whole, `${n}: gone after 3 s unused`);
  await p.press(".ratebtn");
  await p.wait(200);
  await p.press(".ratebtn");
  await p.wait(4000);
  r = await p.st();
  ok(r.fan && r.whole, `${n}: open answers are never taken away`, r);
  await p.tap(40, 200);
  await p.wait(300);
  r = await p.st();
  ok(!r.fan && r.whole && !r.zoomed, `${n}: a tap elsewhere closes them`, r);
  await p.wait(3200);
  ok(!(await p.st()).whole, `${n}: and it shrinks 3 s later`);
  const m = await p.at(".ratebtn");
  await p.touch("touchStart", [[m.x, m.y]]);
  await p.touch("touchMove", [[m.x - 6, m.y - 30]]);
  await p.touch("touchMove", [[m.x - 14, m.y - 130]]);
  await p.wait(3400);
  r = await p.st();
  ok(r.fan && r.i === 1, `${n}: a drag from the arrow opens the answers, and holding on keeps them`, r);
  await p.touch("touchEnd", []);
  await p.wait(1200);
  r = await p.st();
  ok(!r.whole && r.icon === "helped" && r.rate === 44, `${n}: let go: Helped, small, with its sign`, r);
  await p.shot(`rated-${width}`);
  ok(
    /^Helped\. Your answer/.test(
      await p.page.evaluate(() =>
        document.querySelector(".pager").__pager.current().querySelector(".ratebtn").getAttribute("aria-label"),
      ),
    ),
    `${n}: a screen reader hears the answer`,
  );
  await p.go(1);
  await p.page.evaluate(() => document.querySelector(".pager").__pager.current().querySelector(".ratebtn").focus());
  await p.page.keyboard.press("Enter");
  await p.wait(200);
  r = await p.st();
  ok(r.fan, `${n}: Enter on the small mark opens the answers at once`, r);
  await p.page.keyboard.press("ArrowUp");
  await p.page.keyboard.press("Enter");
  await p.wait(1000);
  ok((await p.st()).icon === "meh", `${n}: keys choose an answer`, await p.st());
  await p.press('.mchip[data-kind="mix"]');
  await p.wait(300);
  ok((await p.st()).whole, `${n}: whole again when the filter changes`);
  await p.done(n);
}

// ---- 2. Our own video: everything but the picture leaves after 3 s; a tap brings it back; the next one pauses. Unmute
for (const [width, height] of [
  [390, 844],
  [320, 568],
  [844, 390],
]) {
  const n = `film ${width}`,
    p = await phone({ width, height, media: [0, 1, 2, 3].map(film), kind: "videos" }),
    side = width > height, // held sideways the title, its line and Rate stay away
    x = width * 0.3,
    y = height * 0.3;
  await p.wait(300);
  let r = await p.st();
  ok(r.loud && r.on && r.muted && !r.play, `${n}: Videos opens: Unmute in the middle of the first film`, r);
  const L = await p.at(".mloud"),
    pic = await p.at(".mview");
  ok(L.w >= 44 && L.h >= 44 && Math.abs(L.x - width / 2) < 2 && L.t > 0, `${n}: 44 px or more for the finger`, L);
  await p.shot(`${width}-film-opens`);
  await p.wait(3900);
  r = await p.st();
  ok(
    !r.loud && !r.title && !r.line && !r.mark && !r.ctl && !r.mute && r.zoom !== side && r.on,
    `${n}: after a moment only the picture, the line and the filter`,
    r,
  );
  await p.shot(`${width}-film-calm`);
  const key = r.i;
  if (width < height) {
    const s = await p.at(".dk-line");
    await p.tap(s.x, s.y);
    await p.wait(450);
    r = await p.st();
    ok(r.slide === 0 && r.title && r.on, `${n}: a tap where Source was only brings it back`, r);
    await p.wait(3700);
  }
  await p.tap(x, y);
  await p.wait(500);
  r = await p.st();
  ok(
    r.title !== side && r.line !== side && r.mark !== side && r.ctl && r.mute !== r.loud && r.on && r.i === key,
    `${n}: one tap: all of it is back, still playing`,
    r,
  );
  await p.shot(`${width}-film-tapped`);
  await p.tap(x, y);
  await p.wait(500);
  r = await p.st();
  ok(!r.on && r.play && r.loud, `${n}: the next tap pauses: Play, and Unmute above it`, r);
  const q = await p.at(".mloud"),
    play = await p.at(".mbig .mi"),
    cap = await p.at(".mcap");
  ok(q.b <= play.t + 12 && Math.abs(q.x - play.x) < 2, `${n}: above the play mark`, [q, play]);
  ok(
    await p.page.evaluate(() => {
      const c = document.querySelector(".pager").__pager.current(),
        g = parseFloat(getComputedStyle(c.querySelector(".mloud"), "::before").width),
        k = c.querySelector(".mbig .mi").getBoundingClientRect().width;
      return Math.abs(g / k - 0.5) < 0.02;
    }),
    `${n}: its disc is half the play mark`,
  );
  await p.shot(`${width}-film-paused`);
  await p.wait(3600);
  r = await p.st();
  ok(r.title !== side && r.ctl && r.loud, `${n}: paused: nothing leaves`, r);
  await p.press(".mloud");
  await p.wait(500);
  r = await p.st();
  ok(
    !r.muted && !r.on && !r.loud && !r.zoomed === !(await p.st()).zoomed,
    `${n}: Unmute only unmutes: still paused`,
    r,
  );
  await p.tap(x, y);
  await p.wait(400);
  ok((await p.st()).on, `${n}: a tap plays on`);
  await p.go(1);
  await p.wait(300);
  r = await p.st();
  ok(r.on && !r.muted && !r.loud, `${n}: the next film starts with sound, no Unmute`, r);
  await p.wait(3600);
  await p.tap(x, y);
  await p.wait(450);
  await p.press(".fb-mute");
  await p.wait(200);
  r = await p.st();
  ok(r.muted && r.on && r.loud, `${n}: muted below while it plays: the big button shows too`, r);
  await p.wait(3600);
  ok(!(await p.st()).loud, `${n}: and leaves with the rest`);
  await p.tap(x, y);
  await p.wait(450);
  await p.press(".mloud");
  await p.wait(200);
  await p.wait(3600);
  const z = (await p.st()).zoomed,
    top = await p.page.evaluate(
      () => document.querySelector(".pager").__pager.current().querySelector("video").getBoundingClientRect().top,
    ),
    skips = width > height;
  await p.twice(x, skips ? y : top - 40);
  r = await p.st();
  ok(
    (skips ? r.zoomed === z : r.zoomed !== z) && r.on && r.title !== side,
    `${n}: two quick taps zoom (sideways: skip), also when all is hidden; the title is back for a moment`,
    r,
  );
  await p.wait(3600);
  await p.page.evaluate(() => document.querySelector(".fb-zoom").focus());
  await p.page.keyboard.press("Shift+Tab");
  for (let i = 0; i < 12 && !(await p.page.evaluate(() => document.activeElement.matches(".dk-pp"))); i++)
    await p.page.keyboard.press("Tab");
  await p.wait(400);
  r = await p.st();
  ok(
    (await p.page.evaluate(() => document.activeElement.matches(".dk-pp"))) && r.ctl,
    `${n}: keys reach Pause while it is hidden, and it shows`,
    r,
  );
  await p.page.keyboard.press("Enter");
  await p.wait(300);
  ok(!(await p.st()).on, `${n}: and it pauses`);
  await p.done(n);
}
{
  // Unmute on the first film while it plays: a tap on it is no tap on the film; and only Videos greets
  const p = await phone({ media: [0, 1, 2, 3].map(film), kind: "mix" });
  await p.wait(900);
  let r = await p.st();
  ok(r.on && r.muted && r.loud, "Mix: a muted film plays: Unmute shows", r);
  await p.wait(3600);
  ok(!(await p.st()).loud, "Mix: and leaves");
  const bar = await p.at(".feedbar");
  await p.tap(bar.l + 8, bar.y);
  await p.wait(500);
  await p.press('.mchip[data-kind="videos"]');
  /* the names had left: one touch on the bar first */ await p.wait(700);
  r = await p.st();
  ok(r.loud && r.on, "Videos chosen: Unmute shows", r);
  await p.press(".mloud");
  await p.wait(500);
  r = await p.st();
  ok(!r.muted && r.on && !r.loud && r.zoomed, "Unmute while it plays: sound on, still playing, still zoomed", r);
  await p.press(".fb-mute");
  await p.wait(200);
  await p.go(1);
  ok((await p.st()).loud, "the next muted film shows Unmute too");
  await p.press('.mchip[data-kind="mix"]');
  await p.wait(700);
  await p.tap(120, 250);
  await p.wait(500);
  r = await p.st();
  ok(!r.on && r.loud, "Mix: muted and paused: Unmute shows", r);
  await p.done("greeting");
}

// ---- Rotate, and the dot on the line
for (const [kind, list] of [
  ["film", [0, 1, 2].map(film)],
  ["tube", [0, 1, 2].map((i) => tube(i))],
]) {
  const n = `rotate ${kind}`,
    p = await phone({ width: 390, height: 844, media: list, kind: "videos" });
  await p.wait(1500);
  await p.page.evaluate(() => {
    document.documentElement.classList.add("canturn");
    Object.defineProperty(screen.orientation, "lock", { configurable: true, value: async () => {} });
  });
  const see = () =>
    p.page.evaluate(() => {
      const c = document.querySelector(".pager").__pager.current(),
        t = c.querySelector(".mturn"),
        th = c.querySelector(".mseek");
      return {
        turn: !!t && getComputedStyle(t).display !== "none" && getComputedStyle(t).opacity !== "0",
        text: t && t.innerText.trim(),
        turned: document.documentElement.classList.contains("turned"),
        full: !!document.fullscreenElement,
        zoomed: document.documentElement.classList.contains("reading"),
        dot: c.classList.contains("dot"),
      };
    });
  const size = (width, height) =>
    p.cdp.send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: true });
  let r = await see();
  ok(r.turn && r.text === "Rotate", `${n}: a named Rotate button under a wide video`, r);
  await p.shot(`${n.replace(" ", "-")}-portrait`);
  if (kind === "film") {
    await p.tap(120, 300);
    await p.wait(300);
    ok((await see()).dot, `${n}: a touch shows the dot`);
    await p.wait(3300);
    ok(!(await see()).dot, `${n}: and it goes again`);
    await p.tap(120, 300);
    await p.wait(500);
  }
  const anim = () =>
    p.page.evaluate(
      () =>
        getComputedStyle(document.querySelector(".pager").__pager.current().querySelector(".mturn .mi")).animationName,
    );
  ok((await anim()) === "turn-call", `${n}: the icon turns to sideways`, await anim());
  await p.press(".mturn");
  await p.wait(300);
  await size(844, 390);
  await p.wait(800);
  r = await see();
  ok(
    r.turned && r.full && r.zoomed && r.turn && r.text === "Upright",
    `${n}: sideways, picture only, with a way back`,
    r,
  );
  ok((await anim()) === "turn-home", `${n}: sideways the icon turns back to upright`, await anim());
  await p.shot(`${n.replace(" ", "-")}-turned`);
  await p.press(".mturn");
  await p.wait(300);
  await size(390, 844);
  await p.wait(800);
  r = await see();
  ok(!r.turned && !r.full && !r.zoomed && r.text === "Rotate", `${n}: and back as it was`, r);
  await p.done(n);
}
for (const [width, height] of [
  [390, 844],
  [360, 640],
  [320, 568],
]) {
  // a wide YouTube video where the phone can rotate: two buttons, apart, off the player, and they leave
  const n = `rotate beside Unmute ${width}`,
    p = await phone({ width, height, media: [0, 1, 2].map((i) => tube(i)), kind: "videos" });
  await p.page.evaluate(() => document.documentElement.classList.add("canturn"));
  await p.go(1);
  await p.page.waitForSelector("iframe");
  await p.wait(800);
  const boxes = () =>
    p.page.evaluate(() => {
      const c = document.querySelector(".pager").__pager.current(),
        R = (e) => {
          const r = e.getBoundingClientRect(),
            s = getComputedStyle(e);
          return { l: r.left, r: r.right, t: r.top, b: r.bottom, w: r.width, o: s.opacity, d: s.display };
        };
      return [
        R(c.querySelector(".mloud")),
        R(c.querySelector(".mturn")),
        R(c.querySelector("iframe")),
        c.querySelector(".zoomhint") && R(c.querySelector(".zoomhint")),
      ];
    });
  await p.wait(1500);
  const [u, t, y, z] = await boxes(),
    apart = (a, b) => a.r <= b.l + 1 || b.r <= a.l + 1 || a.b <= b.t + 1 || b.b <= a.t + 1;
  ok(
    u.w && t.w && apart(u, t) && apart(u, y) && apart(t, y) && t.r <= width && u.l >= 0,
    `${n}: apart and clear of the player`,
    [u, t, y],
  );
  await p.shot(`${width}-rotate-unmute`);
  ok(!z || (apart(z, t) && apart(z, u)), `${n}: clear of the zoom hint`, [z, u, t]);
  await p.wait(3600);
  const [u2, t2] = await boxes();
  ok(u2.o === "0" && t2.o === "0", `${n}: both leave`, [u2.o, t2.o]);
  await p.done(n);
}
{
  // zoomed on a film: the filter names leave as well, and a touch on the empty bar brings them back
  const p = await phone({ media: [0, 1, 2].map(film), kind: "videos" });
  await p.wait(600);
  await p.press(".fb-zoom");
  await p.wait(4500);
  const chips = () => p.page.evaluate(() => getComputedStyle(document.querySelector(".mchips")).opacity);
  ok((await p.st()).zoomed && (await chips()) === "0", "zoomed film: filter names leave", await chips());
  const bar = await p.at(".feedbar");
  await p.tap(bar.l + 8, bar.y);
  await p.wait(700);
  ok((await chips()) === "1", "zoomed film: a touch on the bar brings them back", await chips());
  await p.done("chips");
}
// ---- The photo's details under it, and the column of buttons on a film
for (const [width, height] of [
  [390, 844],
  [320, 568],
  [412, 915],
]) {
  const n = `details ${width}`,
    p = await phone({ width, height, media: [0, 1, 2, 3].map(photo), kind: "mix" });
  await p.wait(3800);
  const see = () =>
    p.page.evaluate(() => {
      const c = document.querySelector(".pager").__pager.current(),
        R = (s) => {
          const e = c.querySelector(s),
            r = e.getBoundingClientRect();
          return {
            t: r.top,
            b: r.bottom,
            l: r.left,
            r: r.right,
            h: r.height,
            x: r.left + r.width / 2,
            y: r.top + r.height / 2,
          };
        },
        i = c.querySelector(".mimg"),
        ib = i.getBoundingClientRect();
      const bar = document.querySelector(".feedbar").getBoundingClientRect();
      return {
        i: document.querySelector(".pager").__pager.index(),
        open: c.classList.contains("reads"),
        head: R(".ps-head"),
        panel: R(".ps-panel"),
        body: R(".ps-body"),
        pic: { t: ib.top, b: ib.bottom, h: ib.height },
        bar: bar.top,
        slide: c.dataset.slide || "0",
        say: getComputedStyle(c.querySelector(".ps-body")).visibility,
      };
    });
  const drag = async (x, y, dx, dy) => {
    await p.touch("touchStart", [[x, y]]);
    for (let k = 1; k <= 8; k++) {
      await p.touch("touchMove", [[x + (dx * k) / 8, y + (dy * k) / 8]]);
      await p.wait(30);
    }
    await p.touch("touchEnd", []);
    await p.wait(600);
  };
  let r = await see();
  ok(
    !r.open &&
      r.say === "hidden" &&
      r.head.h >= 44 &&
      r.bar - r.head.b >= 16 &&
      r.bar - r.head.b <= 32 &&
      r.head.t > r.pic.t,
    `${n}: closed: the lines and the arrow stand above the filter`,
    r,
  );
  await p.shot(`${width}-details-closed`);
  await p.tap(r.head.x, r.head.y);
  await p.wait(600);
  r = await see();
  ok(
    r.open &&
      r.say === "visible" &&
      Math.abs(r.pic.b - r.panel.t) < 14 &&
      Math.abs(r.panel.h - r.pic.h) < 24 &&
      r.panel.b <= r.bar + 1,
    `${n}: a tap opens it: photo and text share the height`,
    r,
  );
  await p.shot(`${width}-details-open`);
  await p.wait(3600);
  ok((await see()).open, `${n}: it stays while open`);
  await p.page.goBack();
  await p.wait(500);
  r = await see();
  ok(
    !r.open && (await p.page.evaluate(() => location.hash)) === "#/learn",
    `${n}: one step back closes it and stays in Learn`,
    r,
  );
  await p.tap(r.head.x, r.head.y);
  await p.wait(600);
  await p.tap(r.head.x, r.head.y);
  await p.wait(600);
  r = await see();
  ok(!r.open, `${n}: a tap on the arrow closes it`, r);
  await p.tap(r.head.x, r.head.y);
  await p.wait(600);
  r = await see();
  await drag(r.head.x, r.head.y, 0, height * 0.3);
  r = await see();
  ok(!r.open && r.i === 0, `${n}: a pull down on the arrow closes it`, r);
  await p.tap(r.head.x, r.head.y);
  await p.wait(600);
  r = await see();
  await p.tap(width / 2, r.body.t + 30);
  await p.wait(600);
  r = await see();
  ok(!r.open && r.i === 0, `${n}: a tap on the words closes it`, r);
  await p.tap(r.head.x, r.head.y);
  await p.wait(600);
  r = await see();
  await drag(width / 2, r.body.t + 30, 0, height * 0.3);
  r = await see();
  ok(!r.open && r.i === 0, `${n}: a pull down on the words closes it`, r);
  await drag(r.head.x, r.head.y, 0, -height * 0.3);
  await p.wait(500);
  r = await see();
  ok(r.i === 1 && !r.open, `${n}: a swipe up on the closed lines turns the card`, r);
  await drag(width / 2, height * 0.25, 0, height * 0.45);
  await p.wait(500);
  await drag(width / 2, height * 0.25, 0, -height * 0.45);
  await p.wait(500);
  ok((await see()).i === 1, `${n}: a swipe on the photo still turns the card`, await see());
  r = await see();
  await p.tap(r.head.x, r.head.y);
  await p.wait(600);
  await drag(width * 0.8, height * 0.25, 0, -height * 0.45);
  await p.wait(500);
  r = await see();
  ok(r.i === 2 && !r.open, `${n}: with the text open, the photo still turns the card, and the next one is closed`, r);
  await p.done(n);
}
{
  const p = await phone({ media: [0, 1, 2].map(film), kind: "videos" });
  await p.wait(3800);
  await p.tap(120, 300);
  await p.wait(500);
  const col = () =>
    p.page.evaluate(() => {
      const c = document.querySelector(".pager").__pager.current(),
        R = (s) => {
          const r = c.querySelector(s).getBoundingClientRect();
          return { x: r.left + r.width / 2, t: r.top, b: r.bottom };
        };
      return { more: R(".mmore"), rate: R(".ratebtn"), time: R(".mtime") };
    });
  let k = await col();
  ok(
    Math.abs(k.more.x - k.rate.x) <= 2 && k.more.b <= k.rate.t + 1,
    "column: More stands above Rate, in line with it",
    k,
  );
  await p.press(".mmore");
  await p.wait(300);
  ok(
    await p.page.evaluate(() => {
      const r = [...document.querySelector(".pager").__pager.current().querySelectorAll(".mcol .mb")].map((e) =>
        e.getBoundingClientRect(),
      );
      return r.length === 4 && r.every((x, i) => !i || x.top >= r[i - 1].bottom - 1) && r.every((x) => x.width >= 40);
    }),
    "column: captions, speed and loop open upwards",
  );
  await p.shot("column-open");
  await p.done("column");
}
// ---- the right edge: Rotate, More and Rate stand on one line
{
  const p = await phone({ media: [0, 1, 2].map(film), kind: "videos" });
  await p.wait(3800);
  await p.tap(120, 300);
  await p.wait(500);
  const k = await p.page.evaluate(() => {
    const c = document.querySelector(".pager").__pager.current();
    return [".mturn", ".mmore", ".ratebtn"].map((q) => {
      const r = c.querySelector(q).getBoundingClientRect();
      return r.left + r.width / 2;
    });
  });
  ok(Math.max(...k) - Math.min(...k) <= 2, "right edge: Rotate, More and Rate are in line", k);
  await p.done("right edge");
}
// ---- zoomed: a sideways swipe goes through the card's parts, then the filters, and never leaves Learn
{
  const p = await phone({ media: [0, 1, 2].map(photo), articles: 3, kind: "mix" });
  await p.wait(1500);
  const see = () =>
    p.page.evaluate(() => ({
      kind: document.querySelector('.mchip[aria-pressed="true"], .mchip.on')?.dataset.kind,
      part: (() => {
        const t = document.querySelector(".pager").__pager.current().querySelector(".slides");
        return t ? Math.round(t.scrollLeft / t.clientWidth) : 0;
      })(),
      zoomed: document.documentElement.classList.contains("reading"),
      hash: location.hash,
    }));
  const left = async () => {
      await p.drag([320, 330], [60, 330]);
      await p.wait(900);
    },
    right = async () => {
      await p.drag([60, 330], [320, 330]);
      await p.wait(900);
    };
  await p.press(".fb-zoom");
  await p.wait(600);
  const seen = [await see()];
  for (let i = 0; i < 24 && seen.at(-1).kind !== "photos"; i++) {
    await left();
    seen.push(await see());
  }
  ok(
    (await p.page.evaluate(() => document.querySelector(".filtername").textContent)) === "Photos",
    "zoomed: the filter's name shows where the swipe landed",
  );
  ok(
    seen.at(-1).kind === "photos" && seen.every((s) => s.zoomed && s.hash === "#/learn"),
    "zoomed: swiping on reaches Photos, zoomed all the way",
    seen,
  );
  for (let i = 0; i < 4; i++) await left();
  let r = await see();
  ok(r.kind === "photos" && r.zoomed && r.hash === "#/learn", "zoomed: stops at Photos", r);
  for (let i = 0; i < 30 && (await see()).kind !== "mix"; i++) await right();
  for (let i = 0; i < 4; i++) await right();
  r = await see();
  ok(r.kind === "mix" && r.zoomed && r.hash === "#/learn", "zoomed: swiping back stops at Mix, not Do", r);
  await p.done("zoomed swipe");
}
// ---- Back from a card's second page returns to the card; the video's bar keeps a drifting finger and takes a tap
for (const [kind, list] of [
  ["videos", [0, 1, 2].map(film)],
  ["photos", [0, 1, 2].map(photo)],
]) {
  const n = `back ${kind}`,
    p = await phone({ media: list, articles: 2, kind: "mix" });
  await p.wait(800);
  await p.page.evaluate(() => {
    location.hash = "#/journal";
  });
  await p.wait(500);
  await p.page.evaluate(() => {
    location.hash = "#/learn";
  });
  await p.wait(900);
  await p.press(`.mchip[data-kind="${kind}"]`);
  await p.wait(1200);
  const see = () =>
    p.page.evaluate(() => {
      const c = document.querySelector(".pager"),
        t = c && c.__pager.current().querySelector(".slides");
      return {
        hash: location.hash,
        part: t ? Math.round(t.scrollLeft / t.clientWidth) : -1,
        zoomed: document.documentElement.classList.contains("reading"),
      };
    });
  const turn = async (dir) => {
    await p.drag(dir > 0 ? [320, 330] : [60, 330], dir > 0 ? [60, 330] : [320, 330]);
    await p.wait(900);
  };
  await turn(1);
  let r = await see();
  ok(r.part === 1, `${n}: on the second page`, r);
  await p.page.goBack();
  await p.wait(700);
  r = await see();
  ok(r.part === 0 && r.hash === "#/learn" && r.zoomed, `${n}: Back returns to the card, still zoomed`, r);
  await turn(1);
  await turn(-1);
  r = await see();
  ok(r.part === 0 && r.zoomed, `${n}: swiped back by hand`, r);
  await p.page.goBack();
  await p.wait(600);
  r = await see();
  ok(!r.zoomed && r.hash === "#/learn", `${n}: then Back leaves the bigger view`, r);
  await turn(1);
  await p.page.goBack();
  await p.wait(700);
  r = await see();
  ok(r.part === 0 && r.hash === "#/learn", `${n}: not zoomed: Back returns to the card`, r);
  await p.page.goBack();
  await p.wait(700);
  r = await see();
  ok(r.hash === "#/journal", `${n}: and the next Back goes to where you came from`, r);
  await p.done(n);
}
{
  const p = await phone({ media: [0, 1, 2].map(film), kind: "videos" });
  await p.wait(1500);
  await p.tap(120, 300);
  await p.wait(500);
  const see = () =>
    p.page.evaluate(() => {
      const c = document.querySelector(".pager").__pager.current(),
        s = c.querySelector(".mseek"),
        r = s.getBoundingClientRect();
      return {
        l: r.left,
        w: r.width,
        y: r.top + r.height / 2,
        h: r.height,
        v: +s.value,
        i: document.querySelector(".pager").__pager.index(),
      };
    });
  const dot = () => p.page.evaluate(() => document.querySelector(".pager").__pager.current().classList.contains("dot"));
  const dotAt = async () => {
    const k = await see();
    return k.l + 7 + ((k.w - 14) * k.v) / 1000;
  };
  const drag = async (x0, x1, dy) => {
    const k = await see();
    await p.touch("touchStart", [[x0, k.y]]);
    for (let j = 1; j <= 8; j++) {
      await p.touch("touchMove", [[x0 + ((x1 - x0) * j) / 8, k.y + (dy * j) / 8]]);
      await p.wait(30);
    }
    await p.touch("touchEnd", []);
    await p.wait(700);
  };
  await p.wait(3500);
  let r = await see();
  ok(!(await dot()), "bar: no dot by itself", r);
  await p.tap(r.l + r.w * 0.75, r.y);
  await p.wait(500);
  let k = await see();
  ok(k.v < 300 && (await dot()), "bar: with no dot, a tap only brings it up", k);
  await p.tap(k.l + k.w * 0.75, k.y - 15);
  await p.wait(500);
  k = await see();
  ok(Math.abs(k.v - 750) < 40, "bar: with the dot, a tap goes to that point", k);
  await p.tap(120, 300);
  await p.wait(400);
  k = await see();
  await drag(await dotAt(), k.l + k.w * 0.4, -110);
  k = await see();
  ok(Math.abs(k.v - 400) < 50 && k.i === 0, "bar: the dot drags, drifting, without turning the card", k);
  await p.wait(3500);
  ok(!(await dot()), "bar: the dot leaves again");
  k = await see();
  await drag(await dotAt(), k.l + k.w * 0.9, -250);
  k = await see();
  ok(k.i === 1 && !(await dot()), "bar: with no dot a swipe on the line turns the card", k);
  await p.tap(120, 300);
  await p.wait(500);
  k = await see();
  await drag(k.l + k.w * 0.8, k.l + k.w * 0.8, -250);
  k = await see();
  ok(k.i === 2, "bar: with the dot, a swipe on the line away from it still turns the card", k);
  await p.done("bar");
}
{
  const n = "back details",
    p = await phone({ media: [0, 1, 2].map(photo), kind: "photos" });
  await p.wait(1500);
  const see = () =>
    p.page.evaluate(() => {
      const c = document.querySelector(".pager");
      return {
        hash: location.hash,
        open: !!c && c.__pager.current().classList.contains("reads"),
        i: c ? c.__pager.index() : -1,
      };
    });
  await p.press(".ps-head");
  await p.wait(900);
  let r = await see();
  ok(r.open, `${n}: the words are up`, r);
  await p.page.goBack();
  await p.wait(900);
  r = await see();
  ok(!r.open && r.hash === "#/learn" && r.i === 0, `${n}: Back puts them down, same card`, r);
  await p.done(n);
}
// ---- Two quick taps on your own video's picture move 10 seconds; beside the picture they zoom; sideways they only skip
{
  const n = "skip",
    p = await phone({ media: [0, 1, 2].map(film), kind: "videos" });
  await p.wait(3500);
  const see = () =>
    p.page.evaluate(() => {
      const c = document.querySelector(".pager").__pager.current(),
        r = c.querySelector("video").getBoundingClientRect();
      return {
        l: r.left,
        w: r.width,
        t: r.top,
        h: r.height,
        at: c.querySelector("video").currentTime,
        zoomed: document.documentElement.classList.contains("reading"),
        said: (c.querySelector(".mskip:not([hidden])") || {}).textContent || "",
      };
    });
  const twice = async (x, y) => {
    await p.tap(x, y);
    await p.wait(60);
    await p.tap(x, y);
    await p.wait(250);
  };
  let r = await see();
  const y = r.t + r.h / 2;
  await twice(r.l + r.w * 0.8, y);
  let k = await see();
  ok(k.at - r.at > 8 && k.said === "+10s" && k.zoomed === r.zoomed, `${n}: right side goes on`, [r, k]);
  await p.wait(900);
  r = await see();
  await twice(r.l + r.w * 0.2, y);
  k = await see();
  ok(r.at - k.at > 6 && k.said === "\u221210s" && k.zoomed === r.zoomed, `${n}: left side goes back`, [r, k]);
  await p.wait(900);
  r = await see();
  await twice(195, r.t - 60);
  await p.wait(700);
  k = await see();
  ok(k.zoomed !== r.zoomed && !k.said, `${n}: beside the picture it still zooms`, [r, k]);
  await p.page.evaluate(() => {
    document.documentElement.classList.add("canturn");
    Object.defineProperty(screen.orientation, "lock", { configurable: true, value: async () => {} });
  });
  await p.press(".mturn");
  await p.wait(500);
  await p.cdp.send("Emulation.setDeviceMetricsOverride", {
    width: 844,
    height: 390,
    deviceScaleFactor: 1,
    mobile: true,
  });
  await p.wait(3500);
  r = await see();
  await twice(760, 180);
  k = await see();
  ok(k.said === "+10s" && k.zoomed, `${n}: sideways it skips`, [r, k]);
  await p.wait(900);
  await twice(80, 40);
  k = await see();
  ok(k.said === "\u221210s" && k.zoomed, `${n}: sideways, anywhere: skip, never zoom`, k);
  await p.done(n);
}
// ---- A video held sideways: the screen is the video's, with Rotate; two taps skip and never zoom
for (const [w, h] of [
  [844, 390],
  [640, 360],
])
  for (const vertical of [false, true]) {
    const n = `sideways tube ${w}x${h}${vertical ? " short" : ""}`,
      p = await phone({ width: w, height: h, media: [0, 1, 2].map((i) => tube(i, vertical)), kind: "videos" });
    await p.wait(2500);
    await p.page.evaluate(() => document.documentElement.classList.add("canturn"));
    await p.wait(500);
    const see = () =>
      p.page.evaluate(() => {
        const c = document.querySelector(".pager").__pager.current(),
          box = (e) =>
            e && e.getClientRects().length && getComputedStyle(e).visibility !== "hidden"
              ? e.getBoundingClientRect()
              : null;
        const f = box(c.querySelector("iframe")),
          t = box(c.querySelector(".mturn")),
          seen = [".dk-foot", ".ratebtn", ".mloud", ".zoomhint"]
            .filter((s) => box(c.querySelector(s)))
            .concat([".tabs", ".feedbar"].filter((s) => box(document.querySelector(s))));
        return {
          i: document.querySelector(".pager").__pager.index(),
          zoomed: document.documentElement.classList.contains("reading"),
          seen,
          f: f && { w: Math.round(f.width), h: Math.round(f.height) },
          t: t && { r: Math.round(t.right), b: Math.round(t.bottom) },
          H: innerHeight,
          W: innerWidth,
        };
      });
    let r = await see();
    ok(!r.seen.length, `${n}: nothing of ours around it`, r);
    ok(r.f && r.f.w >= r.W - 2 && r.f.h >= r.H - 2, `${n}: the player is the whole screen`, r);
    ok(
      vertical ? !r.t : r.t && r.t.r <= r.W && r.t.b <= r.H - 60,
      `${n}: ${vertical ? "no Rotate on a Short" : "Rotate on it, above YouTube's bar"}`,
      r,
    );
    await p.shot(`${w}-${vertical ? "short" : "tube"}-sideways`);
    const f = p.page.frames().find((x) => x.url().includes("/embed/")),
      z = r.zoomed,
      x = w - 22,
      y = h * 0.4;
    const twice = async () => {
      await p.tap(x, y);
      await p.wait(60);
      await p.tap(x, y);
      await p.wait(500);
    };
    await twice();
    await twice();
    r = await see();
    const seeks = await f.evaluate(() => window.seeks);
    ok(
      seeks.join() === "40,50" && r.zoomed === z,
      `${n}: two taps on the right edge go on 10 s, and again, without zooming`,
      [seeks, r],
    );
    await p.drag([x, h * 0.6], [x, 30]);
    await p.wait(1200);
    r = await see();
    ok(r.i === 1 && !r.seen.length, `${n}: a swipe on the right edge turns the card`, r);
    await p.done(n);
  }
{
  const n = "sideways film",
    p = await phone({ width: 844, height: 390, media: [0, 1, 2].map(film), kind: "videos" });
  await p.wait(3500);
  const see = () =>
    p.page.evaluate(() => {
      const c = document.querySelector(".pager").__pager.current(),
        box = (e) => e && e.getClientRects().length;
      return {
        zoomed: document.documentElement.classList.contains("reading"),
        seen: [".dk-foot", ".ratebtn"]
          .filter((s) => box(c.querySelector(s)))
          .concat([".tabs", ".mchips", ".fb-zoom"].filter((s) => box(document.querySelector(s)))),
        at: c.querySelector("video").currentTime,
        said: (c.querySelector(".mskip:not([hidden])") || {}).textContent || "",
      };
    });
  let r = await see();
  ok(!r.seen.length, `${n}: nothing of ours but the video's own controls`, r);
  const z = r.zoomed;
  await p.tap(780, 150);
  await p.wait(60);
  await p.tap(780, 150);
  await p.wait(300);
  r = await see();
  ok(r.said === "+10s" && r.zoomed === z, `${n}: two taps on the right skip, no zoom`, r);
  await p.done(n);
}
// ---- 3. YouTube: Unmute and the words lie under the player, two taps count beside it
for (const [width, height, vertical] of [
  [390, 844, false],
  [360, 640, false],
  [360, 640, true],
  [320, 568, false],
]) {
  const n = `YouTube ${width} ${vertical ? "upright" : "wide"}`,
    p = await phone({ width, height, media: [0, 1, 2, 3].map((i) => tube(i, vertical)), kind: "videos" });
  const frame = async () => {
    await p.page.waitForSelector("iframe");
    await p.wait(500);
    return p.page.frames().find((f) => f.url().includes("/embed/"));
  };
  let f = await frame(),
    r = await p.st();
  ok(r.loud, `${n}: Unmute shows when Videos opens`, r);
  const off = async (sel) => {
    const a = await p.at(sel),
      y = await p.at("iframe");
    return a && (a.t >= y.b - 1 || a.l >= y.r - 1) && a.l >= 0 && a.r <= width + 1 && a.b <= height;
  };
  ok(await off(".mloud"), `${n}: not on the player`, [await p.at(".mloud"), await p.at("iframe")]);
  const beside0 = async () => {
    const y = await p.at("iframe"),
      s = await p.at(".mstage");
    return width > height
      ? [(y.r + s.r) / 2 + (s.r - y.r < 20 ? 60 : 0), height * 0.6]
      : vertical
        ? [width / 2, (await p.at(".mtitle")).y]
        : [width / 2, (y.b + s.b) / 2];
  };
  const clash = await p.page.evaluate(() => {
    const c = document.querySelector(".pager").__pager.current(),
      R = (e) => e.getBoundingClientRect(),
      L = R(c.querySelector(".mloud"));
    return [
      c.querySelector(".ratebtn"),
      c.querySelector(".zoomhint"),
      c.querySelector(".dk-line"),
      c.querySelector(".mtitle"),
      document.querySelector(".fb-mute"),
    ]
      .filter((e) => e && getComputedStyle(e.closest(".dk-foot") || e).opacity !== "0")
      .filter((e) => {
        const r = R(e);
        return (
          Math.min(r.right, L.right) - Math.max(r.left, L.left) > 2 &&
          Math.min(r.bottom, L.bottom) - Math.max(r.top, L.top) > 2
        );
      })
      .map((e) => e.className);
  });
  ok(!clash.length, `${n}: clear of everything else`, clash);
  await p.shot(`${width}x${height}-${vertical ? "short" : "tube"}-opens`);
  await p.wait(3300);
  r = await p.st();
  ok(!r.loud && !r.title && !r.line && !r.mark && !r.mute, `${n}: after a moment Unmute and the rest leave`, r);
  await p.tap(...(await beside0()));
  await p.wait(500);
  r = await p.st();
  ok(r.loud && r.title && !r.mute, `${n}: a touch beside the player brings them back`, r);
  await p.wait(3300);
  ok(!(await p.st()).loud, `${n}: and they leave again`);
  await f.evaluate(() => pause(true));
  await p.wait(200);
  r = await p.st();
  ok(r.loud && (await off(".mloud")), `${n}: paused in the player and muted: Unmute shows`, r);
  await p.shot(`${width}x${height}-${vertical ? "short" : "tube"}-paused`);
  await f.evaluate(() => pause(false));
  await p.wait(200);
  ok((await p.st()).loud, `${n}: playing again, still muted: still there`);
  await f.evaluate(() => pause(true));
  await p.wait(200);
  await p.press(".mloud");
  await p.wait(400);
  ok(
    JSON.stringify(await f.evaluate(() => [orders, window.now.muted])) === '[["unMute"],false]' && !(await p.st()).loud,
    `${n}: the tap unmutes the player itself, without starting it again`,
    await f.evaluate(() => [orders, window.now]),
  );
  ok(
    (await p.page.evaluate(() => document.querySelector(".fb-mute").getAttribute("aria-label"))) === "Mute",
    `${n}: the button below agrees`,
  );
  await p.press(".fb-mute");
  await p.wait(200);
  ok((await f.evaluate(() => window.now.muted)) === true, `${n}: Mute below mutes it`);
  await p.press(".mloud");
  await p.wait(200);
  await p.go(1);
  f = await frame();
  ok(new URL(f.url()).searchParams.get("mute") === "0", `${n}: the next one starts with sound`);
  const beside = async () => {
    const y = await p.at("iframe"),
      s = await p.at(".mstage");
    return width > height
      ? [(y.r + s.r) / 2 + (s.r - y.r < 20 ? 60 : 0), height * 0.6]
      : vertical
        ? [width / 2, (await p.at(".mtitle")).y]
        : [width / 2, (y.b + s.b) / 2];
  };
  const z = (await p.st()).zoomed;
  await p.page.evaluate(() => {
    window.__f = document.querySelector("iframe");
  });
  await p.twice(...(await beside()));
  r = await p.st();
  ok(r.zoomed !== z && r.slide === 0, `${n}: two quick taps beside the player zoom`, r);
  ok(
    await p.page.evaluate(() => document.querySelector("iframe") === window.__f),
    `${n}: the video is not started again`,
  );
  const y = await p.at("iframe");
  await p.twice(y.x, y.y);
  ok((await p.st()).zoomed !== z, `${n}: two taps on the player are its own`);
  await p.twice(...(await beside()));
  ok((await p.st()).zoomed === z, `${n}: and back`);
  await p.done(n);
}
{
  const p = await phone({ media: [0, 1, 2].map((i) => tube(i)), kind: "videos" });
  p.state.refuse = true;
  await p.go(1);
  await p.page.waitForSelector("iframe");
  await p.wait(600);
  const f = p.page.frames().find((x) => x.url().includes("/embed/"));
  await p.press(".mloud");
  await p.wait(1700);
  ok(
    JSON.stringify(await f.evaluate(() => [orders, window.now])) ===
      '[["unMute","mute","playVideo"],{"muted":true,"st":1}]' &&
      (await p.page.evaluate(() => document.querySelector(".fb-mute").getAttribute("aria-label"))) === "Turn sound on",
    "YouTube: sound refused after all: it plays on without, and the button says so",
    await f.evaluate(() => [orders, window.now]),
  );
  await p.done("refused");
}

// ---- 4. A photo: leaves only the picture; two fingers open and enlarge it, on the card and alone; two taps mean out
for (const [width, height] of [
  [390, 844],
  [320, 568],
  [844, 390],
]) {
  const n = `photo ${width}`,
    p = await phone({ width, height, media: [0, 1, 2, 3].map(photo), kind: "mix" }),
    x = width / 2,
    y = height * 0.4;
  await p.wait(4000);
  let r = await p.st();
  ok(!r.title && !r.mark && r.zoom && !r.mute, `${n}: after a moment only the picture and the filter`, r);
  await p.tap(x, y);
  await p.wait(500);
  r = await p.st();
  ok(r.title && r.mark && !r.photo, `${n}: a tap brings the title back`, r);
  for (const flat of [true, false]) {
    const i = (await p.st()).i,
      mid = await p.pinch(x, y, 30, 90, flat);
    r = await p.st();
    ok(
      mid.photo > 2 && r.photo > 2 && r.i === i && r.slide === 0 && r.hash === "#/learn" && !r.zoomed,
      `${n}: two fingers ${flat ? "sideways" : "up and down"} on the card open and enlarge it; the card does not turn`,
      [mid, r],
    );
    if (flat) await p.shot(`${width}-photo-pinched`);
    const k = r.photo;
    await p.pinch(x, y, 40, 70);
    r = await p.st();
    ok(r.photo > k * 1.4, `${n}: two fingers enlarge it further there`, [k, r.photo]);
    await p.pinch(x, y, 100, 15);
    r = await p.st();
    ok(r.photo === 1, `${n}: and make it small again`, r);
    await p.page.goBack();
    await p.wait(300);
    r = await p.st();
    ok(!r.photo && r.hash === "#/learn", `${n}: Back closes it`, r);
  }
  await p.pinch(x, y, 90, 30);
  ok(!(await p.st()).photo, `${n}: pinching together on the card opens nothing`);
  const i0 = (await p.st()).i;
  await p.drag([x, height * 0.5], [x, height * 0.5 - 160]);
  ok((await p.st()).i === i0 + 1, `${n}: one finger still turns the card right after`);
  await p.drag([x, height * 0.5], [x, height * 0.5 + 160]);
  await p.twice(x, y);
  r = await p.st();
  ok(r.zoomed && !r.photo, `${n}: two taps zoom in`, r);
  await p.tap(x, y);
  await p.wait(500);
  ok((await p.st()).photo === 1, `${n}: one tap in the bigger view opens it alone`);
  ok(
    (await p.page.evaluate(() => document.querySelector(".mview-hint").textContent)) ===
      "Pinch to enlarge \u00B7 Double-tap to zoom out",
    `${n}: told what the fingers do`,
  );
  await p.shot(`${width}-photo-alone`);
  await p.wait(2600);
  ok(!(await p.page.$(".mview-hint")), `${n}: for a moment`);
  await p.page.tap('.mview-row button[aria-label="Zoom in"]');
  ok((await p.st()).photo > 1.5, `${n}: plus enlarges`);
  await p.page.tap('.mview-row button[aria-label="Close the photo"]');
  await p.wait(400);
  r = await p.st();
  ok(!r.photo && r.zoomed, `${n}: the cross closes only the photo`, r);
  await p.tap(x, y);
  await p.wait(500);
  if (!(await p.st()).photo) {
    await p.tap(x, y);
    await p.wait(500);
  }
  await p.pinch(x, y, 30, 80);
  ok((await p.st()).photo > 1.5, `${n}: enlarged`);
  await p.twice(x, y);
  r = await p.st();
  ok(!r.photo && !r.zoomed && r.hash === "#/learn", `${n}: two taps close it and zoom out`, r);
  await p.twice(x, y);
  ok((await p.st()).zoomed, `${n}: zoomed again`);
  await p.wait(3700);
  const mid = await p.pinch(x, y, 30, 90);
  ok(mid.photo > 2, `${n}: two fingers work in the bigger view too`, mid);
  await p.page.goBack();
  await p.wait(300);
  r = await p.st();
  ok(!r.photo && r.zoomed, `${n}: Back closes the photo first`, r);
  await p.page.goBack();
  await p.wait(400);
  r = await p.st();
  ok(!r.zoomed && r.hash === "#/learn", `${n}: then the bigger view`, r);
  const s = await p.at(".dk-line");
  if (!(await p.st()).line) {
    await p.tap(x, y);
    await p.wait(450);
  }
  await p.tap(s.x, s.y);
  await p.wait(500);
  r = await p.st();
  ok(r.slide === 1, `${n}: the line under the title opens the source`, r);
  await p.wait(3600);
  ok((await p.st()).mark, `${n}: Rate stays there`);
  await p.done(n);
}

// ---- 5. The message about the laptop: not in Learn, everywhere else; no internet is said in Learn too
{
  const p = await phone({ articles: 4, kind: "articles" }),
    say = (away) =>
      p.page.evaluate((a) => {
        const x = document.getElementById("banner");
        x.textContent = "Laptop not connected.";
        x.hidden = false;
        x.toggleAttribute("data-away", a);
        return x.getClientRects().length > 0;
      }, away);
  ok(!(await say(true)), "laptop away: not in Learn");
  await p.wait(300);
  ok(
    (await p.page.evaluate(() => getComputedStyle(document.body).getPropertyValue("--ban"))) === "0px",
    "and no room is kept for it",
  );
  ok(await say(false), "no internet: said in Learn");
  await say(true);
  await p.page.evaluate(() => {
    location.hash = "#/do";
  });
  await p.wait(500);
  ok(
    await p.page.evaluate(
      () => document.getElementById("banner").getClientRects().length > 0 || document.getElementById("banner").hidden,
    ),
    "laptop away: other pages may say it",
  );
  await p.done("banner");
}
await b.close();
console.log(bad ? `${bad} FAILED` : "ALL OK");
process.exit(bad ? 1 : 0);
