// Three things on the phone's Learn page, with real touches and made-up cards: swiping on a YouTube card, sound that stays on, and a question that is asked again when its article comes round again.
// node scripts/ui_learnfix.mjs [folder for pictures]   (PLAYWRIGHT = path to playwright, if it is not installed globally). YouTube is a stand-in page here that speaks like its player: the real one is not used.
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
  shots = [];
let bad = 0;
const ok = (c, name, got = "") => {
  if (!c) bad++;
  console.log(c ? "ok  " : "FAIL", name, c ? "" : JSON.stringify(got));
};
const tube = (i, vertical) => ({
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
// The stand-in player: answers "listening", reports what it does, has a mute button of its own, and refuses sound when `refuse` is set.
const PLAYER = (
  refuse,
) => `<body style="margin:0;background:#111;color:#fff;font:16px sans-serif;display:grid;place-items:center;height:100vh"><button id=m>mute</button><p id=s></p><script>
let muted = new URL(location).searchParams.get("mute") === "1", heard = 0; const say = (o) => parent.postMessage(JSON.stringify(o), "*"), show = () => { document.getElementById("s").textContent = muted ? "no sound" : "sound"; }; show();
addEventListener("message", (e) => { const d = JSON.parse(e.data); if (d.event !== "listening" || heard++) return; say({ event: "initialDelivery", info: { muted, playerState: -1 } }); setTimeout(() => (${refuse} && !muted ? say({ event: "onAutoplayBlocked" }) : say({ event: "infoDelivery", info: { playerState: 1 } })), 50); });
document.getElementById("m").onclick = () => { muted = !muted; show(); say({ event: "infoDelivery", info: { muted, volume: 100 } }); };</script>`;

async function phone({ width = 390, height = 844, media = [], articles = 0, posts = [], kind }) {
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
    (r) =>
      r.request().url().includes("/embed/")
        ? r.fulfill({ contentType: "text/html", body: PLAYER(state.refuse) })
        : r.fulfill({ status: 404, body: "" }),
  );
  await c.addInitScript((k) => {
    if (location.protocol !== "http:") return;
    localStorage.setItem("needful.learnkind", k);
    localStorage.setItem("needful.zoomed2", "1");
    localStorage.setItem("needful.autoplay", "any");
    const on = new WeakSet(),
      P = HTMLMediaElement.prototype,
      tell = (v, t) => setTimeout(() => v.dispatchEvent(new Event(t))); // a film that needs no file: it "plays", or is refused like a browser refuses sound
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
      if (window.__refuse && !this.muted) throw new DOMException("no", "NotAllowedError");
      on.add(this);
      tell(this, "playing");
    };
  }, kind);
  const page = await c.newPage(),
    errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => {
    if (/Content Security|postMessage/.test(m.text())) errors.push(m.text());
  });
  await page.goto(base + "/#/setup");
  await page.fill("input[name=token]", TOKEN);
  await page.fill("input[name=pass]", "correct horse battery");
  await page.click("button[type=submit]");
  await page.waitForFunction(() => location.hash === "#/do");
  const snap = (list) =>
    page.evaluate(async (posts) => {
      const { journalDay } = await import("/views.js"),
        { IdbStore } = await import("/store.js");
      await new IdbStore().set("snap:snap-learn", {
        updated_at: new Date().toISOString(),
        payload: { date: journalDay(), batch_size: 10, chunks: 1, posts, recalls: [] },
      });
    }, list);
  await snap(posts);
  await page.goto(base + "/#/learn");
  await page.waitForSelector(".pager .post:not(.mshell)", { timeout: 15000 });
  await page.waitForTimeout(500);
  const cdp = await c.newCDPSession(page),
    touch = (type, pts) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints: pts.map(([x, y]) => ({ x, y })) }),
    wait = (ms) => page.waitForTimeout(ms);
  const swipe = async (x, y, dy, dx = 0) => {
    await touch("touchStart", [[x, y]]);
    for (let i = 1; i <= 6; i++) {
      await touch("touchMove", [[x + (dx * i) / 6, y + (dy * i) / 6]]);
      await wait(14);
    }
    await touch("touchEnd", []);
    await wait(450);
  };
  const cur = (f, a = null) =>
      page.evaluate(`(${f})(document.querySelector(".pager").__pager.current(), ${JSON.stringify(a)})`),
    at = () => page.evaluate(() => document.querySelector(".pager").__pager.index()),
    go = async (d) => {
      await page.evaluate((x) => document.querySelector(".pager").__pager.go(x), d);
      await wait(500);
    };
  return {
    page,
    c,
    state,
    snap,
    swipe,
    wait,
    cur,
    at,
    go,
    errors,
    shot: async (name) => {
      if (OUT) {
        const f = `${OUT}/${name}.png`;
        await page.screenshot({ path: f });
        shots.push([name, f]);
      }
    },
    done: async (name) => {
      ok(!errors.length, `${name}: no errors`, errors);
      await c.close();
      s.close();
      s.srv.closeAllConnections();
    },
  };
}

// ---- 1. Swiping on (an invisible strip at the right edge) and around a playing YouTube video
for (const [width, height] of [
  [390, 844],
  [360, 640],
  [320, 568],
  [844, 390],
  [568, 320],
])
  for (const vertical of [true, false]) {
    const p = await phone({ width, height, kind: "videos", media: [0, 1, 2, 3, 4].map((i) => tube(i, vertical)) }),
      name = `${width}x${height} ${vertical ? "upright" : "wide"}`,
      turned = width > height;
    for (const zoomed of [false, true]) {
      const n = `${name}${zoomed ? " zoomed" : ""}`;
      if (zoomed && turned) continue; // held sideways there is no filter bar: the video fills the screen as it is
      if (zoomed) {
        await p.page.tap(".fb-zoom");
        await p.wait(400);
      }
      await p.page.waitForSelector("iframe");
      await p.wait(300);
      const g = await p.cur((c) => {
        const R = (e) => {
            const r = e.getBoundingClientRect();
            return { x: r.left, y: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height };
          },
          f = R(c.querySelector("iframe")),
          s = c.querySelector(".mgrip"),
          over = [
            ...c.querySelectorAll(".dock > *, .dk-foot > *, .ratebtn, .mloud, .zoomhint"),
            ...document.querySelectorAll(".feedbar, .tabs"),
          ]
            .filter((e) => {
              const r = e.getBoundingClientRect();
              return (
                r.width &&
                getComputedStyle(e).visibility !== "hidden" &&
                Math.min(r.right, f.r) - Math.max(r.left, f.x) > 1 &&
                Math.min(r.bottom, f.b) - Math.max(r.top, f.y) > 1
              );
            })
            .map((e) => e.className);
        return {
          f,
          s: getComputedStyle(s).display === "none" ? null : R(s),
          seen: getComputedStyle(s).backgroundColor !== "rgba(0, 0, 0, 0)" || s.childNodes.length > 0,
          free: [
            [0.5, 28],
            [0.98, 28],
            [0.5, f.h / 2],
            [0.98, f.h - 28],
            [0.5, f.h - 28],
          ].every(([fx, y]) => document.elementFromPoint(f.x + f.w * fx, f.y + y) === c.querySelector("iframe")),
          st: R(c.querySelector(".mstage")),
          over,
        };
      });
      ok(g.f.w >= 200 && g.f.h >= 200, `${n}: the player is ${Math.round(g.f.w)} by ${Math.round(g.f.h)}`, g.f);
      ok(!g.over.length, `${n}: nothing visible lies on the player`, g.over);
      ok(!!g.s === (vertical || turned), `${n}: the strip is ${g.s ? "there" : "not needed"}`);
      if (g.s)
        ok(
          g.s.w === 44 &&
            Math.abs(g.s.r - g.f.r) < 1 &&
            Math.abs(g.s.y - g.f.y - 56) < 1 &&
            Math.abs(g.f.b - g.s.b - 56) < 1 &&
            !g.seen,
          `${n}: invisible, 44 px over the right edge, 56 px short of the top and bottom`,
          g,
        );
      ok(g.free, `${n}: the player's middle, top and bottom rows still get their taps`, g);
      const full = turned
        ? g.st.w // held sideways the player is the whole screen
        : Math.min(g.st.w, vertical ? Math.max(200, (g.st.h * 9) / 16) : Math.max(200, (g.st.h * 16) / 9));
      ok(Math.abs(g.f.w - full) < 2, `${n}: nothing is taken from the video's width`, [g.f.w, full]);
      await p.shot(n.replaceAll(" ", "-"));
      const places = g.s
        ? [["strip", (g.s.x + g.s.r) / 2, (g.s.y + g.s.b) / 2]]
        : [
            ["above", width / 2, (g.st.y + g.f.y) / 2],
            ["below", width / 2, (g.f.b + g.st.b) / 2],
          ];
      for (const [w, x, y] of places) {
        const i = await p.at();
        await p.swipe(x, y, -180); // past the distance that turns a card, so the check does not depend on how fast the test browser is
        await p.page.waitForSelector("iframe");
        const j = await p.at();
        await p.swipe(x, y, 180);
        await p.page.waitForSelector("iframe");
        ok(j === i + 1 && (await p.at()) === i, `${n}: a swipe on the ${w} turns the card, both ways`, [
          i,
          j,
          await p.at(),
        ]);
      }
      const [, x, y] = places[0];
      for (let i = await p.at(); i > 0; i--) await p.go(-1);
      await p.page.waitForSelector("iframe");
      await p.swipe(x, y, 110);
      await p.page
        .waitForFunction(() => /cards? loaded/.test(document.querySelector(".pull").textContent), null, {
          timeout: 8000,
        })
        .then(
          () => ok(true, `${n}: pulling down there refreshes`),
          () => ok(false, `${n}: pulling down there refreshes`),
        );
      await p.wait(600);
    }
    await p.done(name);
  }

// ---- 2. Sound stays on, for our films and for YouTube, and the button never says more than is true
{
  const p = await phone({ kind: "videos", media: [0, 1, 2, 3].map(film) }),
    v = () =>
      p.cur((c) => {
        const x = c.querySelector("video");
        return [
          x.paused ? "stopped" : "plays",
          x.muted ? "muted" : "sound",
          document.querySelector(".fb-mute").getAttribute("aria-label"),
        ].join(", ");
      });
  const want = async (w, name) => {
      const got = await v();
      ok(got === w, name, got);
    },
    tap = async () => {
      if (await p.page.locator(".fb-mute").isVisible()) await p.page.tap(".fb-mute");
      else await p.cur((c) => c.querySelector(".mloud").click());
      await p.wait(150);
    }; // one sound button at a time: Unmute on the card while muted
  await want("plays, muted, Turn sound on", "film: starts without sound");
  await tap();
  await want("plays, sound, Mute", "film: sound on");
  await p.go(1);
  await want("plays, sound, Mute", "the next film starts with sound");
  await p.page.evaluate(() => {
    window.__refuse = true;
  });
  await p.go(1);
  await want("plays, muted, Turn sound on", "refused by the browser: plays without sound, and the button says so");
  await p.page.evaluate(() => {
    window.__refuse = false;
  });
  await tap();
  await want("plays, sound, Mute", "one tap brings the sound back");
  await p.go(1);
  await want("plays, sound, Mute", "and it stays on");
  await tap();
  await p.go(-1);
  await want("plays, muted, Turn sound on", "muted: the next one is muted too");
  await tap();
  await p.page.reload();
  await p.page.waitForSelector(".pager .post:not(.mshell)");
  await p.wait(800);
  await want("plays, muted, Turn sound on", "opened anew: without sound");
  await p.done("films");
}
{
  const p = await phone({ kind: "videos", media: [0, 1, 2, 3].map((i) => tube(i, false)) }),
    frame = async () => {
      await p.page.waitForSelector("iframe");
      await p.wait(500);
      return p.page.frames().find((f) => f.url().includes("/embed/"));
    },
    mute = async () => new URL((await frame()).url()).searchParams.get("mute");
  const press = async () => {
    await (await frame()).click("#m");
    await p.wait(150);
  };
  ok((await mute()) === "1", "YouTube: starts without sound");
  await press();
  await p.go(1);
  ok((await mute()) === "0", "sound turned on inside the player: the next one starts with it");
  await p.go(1);
  ok((await mute()) === "0", "and the one after");
  p.state.refuse = true;
  await p.go(1);
  await p.wait(1600);
  ok((await mute()) === "1", "refused by the browser: started again without sound");
  p.state.refuse = false;
  await p.go(-1);
  ok((await mute()) === "0", "the wish for sound is kept");
  await press();
  await p.go(-1);
  ok((await mute()) === "1", "muted inside the player: the next one is muted");
  await p.done("YouTube");
}

// ---- 3. The question: over on the card where it was answered, asked again in a later batch, counted once
const q = {
    id: 5,
    q: "How is the made-up question asked?",
    options: [
      { i: 0, text: "Well" },
      { i: 1, text: "Badly" },
    ],
    correct: 0,
    explanation: "Because it is made up.",
  },
  pick = (id, question = q, state = "open") => ({
    pick_id: id,
    slot: 1,
    slot_label: "Deep",
    title: `Laptop story ${id}`,
    publisher: "Blog",
    published: "2026-12-07",
    url: `https://blog.example/l${id}`,
    badge: "not_checkable",
    badge_text: "",
    state,
    helped: null,
    has_quiz: true,
    digest: true,
    slides: [
      { type: "text", title: "Part", body: "Words." },
      { type: "quiz", question, answered: state !== "open" },
    ],
  });
for (const from of ["laptop", "library"]) {
  const p = await phone({
    kind: "articles",
    articles: from === "library" ? 3 : 0,
    posts: from === "laptop" ? [pick(1), pick(2)] : [],
  });
  const toQuiz = () =>
      p
        .cur((c) => {
          const t = c.querySelector(".slides");
          t.scrollLeft = t.scrollWidth;
        })
        .then(() => p.wait(300)),
    read = () =>
      p.cur((c) => ({
        key: c.dataset.key,
        k: c.__k,
        title: c.querySelector("h2").textContent,
        options: c.querySelectorAll(".option").length,
        text: c.querySelector(".quiz").textContent,
      }));
  const sent = () =>
      p.page.evaluate(async () => {
        const { IdbStore } = await import("/store.js"),
          st = new IdbStore(),
          out = [];
        for (const k of await st.keys("out:")) {
          const c = await st.get(k);
          if (c.type === "learn.quiz" || (c.type === "learn.direct" && c.args.action === "quiz")) out.push(c.args);
        }
        return out;
      }),
    answer = (last) =>
      p
        .cur((c, l) => {
          const o = c.querySelectorAll(".option");
          o[l ? o.length - 1 : 0].click();
        }, last)
        .then(() => p.wait(900));
  await toQuiz();
  const a = await read();
  ok(a.options >= 2, `${from}: the question is asked`, a);
  await answer(false);
  const done = await read(),
    first = await sent();
  await p.shot(`answered-${from}`);
  ok(
    done.key === a.key && !done.options && /^(Correct|Not quite)\. ./.test(done.text),
    `${from}: answered: the result and explanation take its place`,
    done,
  );
  ok(first.length === 1, `${from}: sent once`, first);
  if (from === "laptop")
    await p.snap([
      pick(1, a.k.endsWith("l1") ? null : q, a.k.endsWith("l1") ? "done" : "open"),
      pick(2, a.k.endsWith("l2") ? null : q, a.k.endsWith("l2") ? "done" : "open"),
    ]); // the laptop has recorded it and no longer sends the question
  await p.go(1);
  await p.go(-1);
  await toQuiz();
  ok((await read()).text === done.text, `${from}: still there when you come back to the card`, await read());
  await p.page.reload();
  await p.page.waitForSelector(".pager .post:not(.mshell)");
  await p.wait(500);
  await toQuiz();
  ok((await read()).text === done.text, `${from}: and after the app was closed`, await read());
  let again = null;
  for (let i = 0; i < 14 && !again; i++) {
    await p.go(1);
    const r = await read();
    if (r.k === a.k) again = r;
  }
  ok(again && again.key !== a.key && again.options >= 2, `${from}: the same article later asks again`, again);
  await toQuiz();
  await p.shot(`asked-again-${from}`);
  await answer(true);
  const second = await read();
  ok(
    !second.options && /^(Correct|Not quite)\. ./.test(second.text),
    `${from}: answered again: a result again`,
    second,
  );
  ok(
    JSON.stringify(await sent()) === JSON.stringify(first),
    `${from}: the first answer is the only one sent`,
    await sent(),
  );
  ok(
    (await p.page.evaluate(() => document.querySelector(".feedbar .hint").textContent)) === "1 done",
    `${from}: counted once`,
  );
  await p.done(from);
}
if (OUT) {
  const p = await b.newPage({ viewport: { width: 1500, height: 900 } });
  await p.setContent(
    `<body style="margin:0;font:13px sans-serif;background:#ccc;display:flex;flex-wrap:wrap;gap:14px;padding:14px;align-items:flex-start">` +
      shots
        .map(
          ([t, f]) =>
            `<div style="width:${/^(844|568)/.test(t) ? 350 : 230}px"><b>${t}</b><img style="width:100%;display:block" src="data:image/png;base64,${readFileSync(f).toString("base64")}"></div>`,
        )
        .join(""),
  );
  await p.waitForTimeout(300);
  await p.screenshot({ path: `${OUT}/all.png`, fullPage: true });
  console.log(`${OUT}/all.png`);
}
await b.close();
console.log(bad ? `${bad} FAILED` : "ALL OK");
process.exit(bad ? 1 : 0);
