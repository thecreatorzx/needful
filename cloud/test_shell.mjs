// The phone app's static shell: every file the page, the manifest and the service worker name exists; the CSP forbids inline
// code; no file builds HTML from text; the colours match the laptop stylesheet.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const app = new URL("./app/", import.meta.url).pathname;
const read = (f) => fs.readFileSync(path.join(app, f), "utf8");
// Source text is searched with its line breaks and trailing commas taken out, so that how it is laid out does not matter.
const flat = (s) => s.replace(/\s+/g, " ").replace(/,(?= ?[\]})])/g, "");
const exists = (u) => fs.existsSync(path.join(app, u.replace(/^\//, "")));

test("every file the shell names exists", () => {
  const html = read("index.html"),
    man = JSON.parse(read("manifest.webmanifest")),
    sw = read("sw.js");
  for (const m of html.matchAll(/(?:href|src)="(\/[^"]+)"/g)) assert.ok(exists(m[1]), m[1]);
  for (const i of man.icons) assert.ok(exists(i.src), i.src);
  assert.ok(exists(man.start_url.split("#")[0] === "/" ? "index.html" : man.start_url));
  const shell = JSON.parse(sw.match(/const SHELL = (\[.*?\]);/s)[1].replace(/,\s*\]$/, "]"));
  for (const f of shell) assert.ok(f === "/" || exists(f), f);
  // every module the app imports is cached for offline start
  for (const f of [
    "app.js",
    "sync.js",
    "outbox.js",
    "views.js",
    "do.js",
    "store.js",
    "log.js",
    "lib/crypto.js",
    "lib/feed.js",
    "learnfeed.js",
    "lib/stream.js",
    "lib/media.js",
    "lib/rate.js",
    "media.css",
  ])
    assert.ok(shell.includes("/" + f), f);
});

test("CSP: same-origin only, no inline script or style, no framing", () => {
  const h = read("_headers"),
    csp = h.match(/Content-Security-Policy: (.*)/)[1];
  for (const d of [
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self'",
    "connect-src 'self'",
    "frame-ancestors 'none'",
    "base-uri 'none'",
  ])
    assert.ok(csp.includes(d), d);
  assert.ok(!/unsafe-inline|unsafe-eval|\*|http:/.test(csp));
  const html = read("index.html");
  assert.ok(!/<script(?![^>]*\bsrc=)/i.test(html), "inline script");
  assert.ok(!/<style|\sstyle=|\sonclick=|\sonload=/i.test(html), "inline style or handler");
});

test("no file turns text into HTML or code", () => {
  const files = [
    "app.js",
    "sync.js",
    "outbox.js",
    "views.js",
    "do.js",
    "store.js",
    "log.js",
    "sw.js",
    "lib/crypto.js",
    "lib/feed.js",
    "learnfeed.js",
    "lib/stream.js",
    "lib/media.js",
    "lib/rate.js",
  ];
  for (const f of files) {
    const s = read(f).replace(/\/\/.*$/gm, "");
    assert.ok(
      !/innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function|setAttribute\(\s*["']style/.test(
        s,
      ),
      f,
    );
  }
});

test("the service worker never touches sync calls or writes", () => {
  const sw = read("sw.js");
  assert.match(sw, /r\.method !== "GET"/);
  assert.match(sw, /startsWith\("\/v1\/"\)/);
});

test("colours match the laptop stylesheet", () => {
  const laptop = fs.readFileSync(new URL("../src/needful/api/web/static/app.css", import.meta.url), "utf8");
  const tokens = (css) =>
    [...css.matchAll(/--(bg|fg|muted|line|accent|soft|slot-gap|slot-own|slot-out):\s*(#[0-9a-fA-F]{3,8})/g)]
      .map((m) => `${m[1]}=${m[2].toLowerCase()}`)
      .sort();
  assert.deepEqual(tokens(read("app.css")), tokens(laptop));
});

test("nothing of ours covers the YouTube player: the More menu closes it, theme decorations hide, messages go below it", () => {
  assert.match(flat(read("app.js")), /getElementById\("more"\)\.addEventListener\("toggle".*learn\.covered\(\)/);
  assert.match(
    read("media.css"),
    /body:has\(\.mtube iframe\) :is\(\.web-spider, \.impact\), body:has\(\.mtube iframe\) \.swipe-web \{ visibility: hidden; \}/,
  );
  const tube = read("lib/media.js").match(/function youtube[\s\S]*?\n  }\n/)[0];
  assert.match(
    flat(tube),
    /gestures\(card, \{ tap: \(\) => card\.__wake\(\), twice: \(\) => zoom\.flip\(\), not: "[^"]*\.mtube[^"]*" \}\)/,
  ); // two taps count beside the player, never on it
  assert.match(tube, /card\.append\(loud\(\)\)/);
  assert.doesNotMatch(tube, /(box|stage)\.append\([^)]*loud/); // the Unmute button is not put on the player
});

test("Learn: a tap right after a swipe counts and zoom is named", () => {
  // the browser checks are in scripts/ui_zoomhint.mjs
  assert.match(
    flat(read("lib/pager.js")),
    /"touchmove", \(e\) => \{ if \(drag && drag\.on && e\.cancelable\) e\.preventDefault\(\); \}, \{ passive: false \}/,
  );
  assert.match(
    flat(read("learnfeed.js")),
    /zoomed\(\) \? "Zoom out" : "Zoom: a bigger view without the tabs"; live\.zoomer\.setAttribute\("aria-label", t\)/,
  ); // one button, one place, both ways
  assert.match(read("learnfeed.js"), /c\.matches\("\.tube"\)/, "no hint over YouTube's player");
});

test("Learn leaves out only the message about the laptop being away", () => {
  assert.match(read("app.js"), /banner\.toggleAttribute\("data-away", !!r\.ok\)/); // r.ok: the cloud answered. No internet or a refused token is never marked
  assert.match(read("media.css"), /body\.on-learn \.banner\[data-away\] \{ display: none; \}/);
});
