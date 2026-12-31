// Theme switch: Auto (follow the system) / Light / Dark, remembered on THIS device only (localStorage needful.theme).
// Loaded as a plain script in <head> so the theme is set before the first paint (no flash). Touches nothing but
// <html data-theme / data-mode>, the theme-color metas and the #theme-btn button. Same file on the laptop and the phone.
(function () {
  var KEY = "needful.theme",
    ORDER = ["auto", "light", "dark"],
    BAR = { light: "#f3f4f1", dark: "#1a1b1a" };
  var root = document.documentElement,
    redraws = [];
  function read() {
    try {
      var v = localStorage.getItem(KEY);
      return ORDER.indexOf(v) < 0 ? "auto" : v;
    } catch (e) {
      return "auto";
    }
  }
  var SBAR = { light: "#f3f2f6", dark: "#0b1030" }; // the Spider-Man style has its own page colours: the browser bar follows them
  var introBar = false,
    INTRO_BG = "#1c6a5e"; // same colour as background_color in the phone's manifest
  function bar(mode) {
    // the two metas carry a media query so Auto follows the system by itself; a manual choice overrides both
    var metas = document.querySelectorAll('meta[name="theme-color"]'),
      spidey = root.getAttribute("data-style") === "spidey",
      pal = spidey ? SBAR : BAR;
    for (var i = 0; i < metas.length; i++) {
      var m = metas[i];
      if (!m.hasAttribute("data-media")) m.setAttribute("data-media", m.getAttribute("media") || "");
      if (!m.hasAttribute("data-color")) m.setAttribute("data-color", m.getAttribute("content") || "");
      if (introBar)
        m.setAttribute("content", INTRO_BG); // the opening covers the page: the phone's status bar takes its colour
      else if (mode === "auto") {
        m.setAttribute(
          "content",
          spidey ? (/dark/.test(m.getAttribute("data-media")) ? pal.dark : pal.light) : m.getAttribute("data-color"),
        );
        if (m.getAttribute("data-media")) m.setAttribute("media", m.getAttribute("data-media"));
      } else {
        m.setAttribute("content", pal[mode]);
        m.removeAttribute("media");
      }
    }
  }
  function label(mode) {
    var now = mode === "auto" ? "Theme: auto, follows your device" : "Theme: " + mode;
    var next = ORDER[(ORDER.indexOf(mode) + 1) % 3];
    return now + ". Tap for " + next + ".";
  }
  function apply(mode) {
    if (mode === "auto") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", mode);
    root.setAttribute("data-mode", mode);
    var b = document.getElementById("theme-btn");
    if (b) {
      b.setAttribute("aria-label", label(mode));
      b.title = label(mode);
    }
    if (document.querySelector('meta[name="theme-color"]')) bar(mode);
  }
  function say(mode) {
    // a changed aria-label is not announced by screen readers; a polite status line is
    var s = document.getElementById("theme-say");
    if (!s) {
      s = document.createElement("p");
      s.id = "theme-say";
      s.className = "sr-only";
      s.setAttribute("role", "status");
      document.body.appendChild(s);
    }
    s.textContent = "Theme set to " + (mode === "auto" ? "auto, follows your device" : mode);
  }
  function set(mode) {
    try {
      if (mode === "auto") localStorage.removeItem(KEY);
      else localStorage.setItem(KEY, mode);
    } catch (e) {}
    apply(mode);
    redraws = redraws.filter(function (f) {
      return f() !== false;
    });
  } // drop blocks whose page is gone
  // Text size (five steps), vibration strength, motion, spacing and the page the app opens on: all remembered on this device only. Every default is how the app already looked.
  var SIZES = ["xsmall", "small", "normal", "large", "larger"],
    SNAMES = { xsmall: "Very small", small: "Small", normal: "Normal", large: "Large", larger: "Very large" },
    SKEY = "needful.size",
    HKEY = "needful.haptics";
  var PATTERNS = { light: [18], medium: [45], strong: [80, 45, 80] }; // a web page cannot set strength, only how long and how often the motor runs; short pulses are barely felt
  function store(key, v, dflt) {
    try {
      if (v === dflt) localStorage.removeItem(key);
      else localStorage.setItem(key, v);
    } catch (e) {}
  }
  function load(key, ok, dflt) {
    try {
      var v = localStorage.getItem(key);
      return ok.indexOf(v) < 0 ? dflt : v;
    } catch (e) {
      return dflt;
    }
  }
  function readSize() {
    return load(SKEY, SIZES, "normal");
  }
  function applySize(s) {
    if (s === "normal") root.removeAttribute("data-size");
    else root.setAttribute("data-size", s);
  }
  function setSize(s) {
    store(SKEY, s, "normal");
    applySize(s);
    try {
      window.dispatchEvent(new Event("resize"));
    } catch (e) {}
  } // pages that fit text to the screen measure again
  function readHaptics() {
    try {
      var v = localStorage.getItem(HKEY);
      return v === null ? "light" : v === "on" ? "medium" : ["light", "medium", "strong"].indexOf(v) < 0 ? "off" : v;
    } catch (e) {
      return "light";
    }
  } // a tick on every press unless you turned it off
  function setHaptics(v) {
    try {
      localStorage.setItem(HKEY, v);
    } catch (e) {}
  }
  // ----- sound: a small synthesiser (Web Audio only, no sound files, no fetch). Three tiers: a tick under 50 ms, an action sound (thwip, zip, error buzz), a milestone sting. Spider-Man style and Sounds On only; silent while you type.
  var actx = null,
    noise = null,
    sfxAt = {};
  function soundOn() {
    if (readOpt("style", STYLES) !== "spidey" || readOpt("sound", SOUND) === "off") return false;
    var ae = document.activeElement;
    return !(ae && /^(INPUT|TEXTAREA)$/.test(ae.tagName));
  }
  function audioCtx() {
    var AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    actx = actx || new AC();
    if (actx.state === "suspended") actx.resume();
    if (!noise) {
      var n = Math.floor(actx.sampleRate * 0.8),
        d;
      noise = actx.createBuffer(1, n, actx.sampleRate);
      d = noise.getChannelData(0);
      for (var i = 0; i < n; i++) d[i] = Math.random() * 2 - 1;
    } // one cached noise buffer
    return actx;
  }
  function env(g, t, a, peak, end) {
    g.gain.setValueAtTime(0.0001, t);
    g.gain.exponentialRampToValueAtTime(peak, t + a);
    g.gain.exponentialRampToValueAtTime(0.0001, t + end);
  } // never ramps to 0
  function nz(c, t, dur, type, f0, f1, q, peak, a) {
    // a burst of filtered noise whose filter sweeps from f0 to f1
    var s = c.createBufferSource(),
      f = c.createBiquadFilter(),
      g = c.createGain();
    s.buffer = noise;
    f.type = type;
    f.Q.value = q;
    f.frequency.setValueAtTime(f0, t);
    if (f1 !== f0) f.frequency.exponentialRampToValueAtTime(f1, t + dur);
    env(g, t, a || 0.008, peak, dur);
    s.connect(f);
    f.connect(g);
    g.connect(c.destination);
    s.start(t, Math.random() * 0.2, dur + 0.02);
  }
  function tone(c, t, type, f0, f1, dur, peak, a) {
    var o = c.createOscillator(),
      g = c.createGain();
    o.type = type;
    o.frequency.setValueAtTime(f0, t);
    if (f1 !== f0) o.frequency.exponentialRampToValueAtTime(f1, t + dur);
    env(g, t, a || 0.006, peak, dur);
    o.connect(g);
    g.connect(c.destination);
    o.start(t);
    o.stop(t + dur + 0.02);
  }
  var SFX = {
    tick: function (c, t) {
      nz(c, t, 0.012, "highpass", 3000, 3000, 0.7, 0.16, 0.002);
      tone(c, t, "triangle", 1400, 420, 0.03, 0.12, 0.002);
    },
    thwip: function (c, t) {
      var j = 1 + (Math.random() - 0.5) * 0.1;
      nz(c, t, 0.015, "highpass", 2500, 2500, 0.8, 0.28, 0.002);
      nz(c, t + 0.012, 0.11, "bandpass", 650 * j, 3400 * j, 4.5, 0.5, 0.02);
      tone(c, t + 0.11, "sine", 540 * j, 170 * j, 0.09, 0.26, 0.004);
    }, // shoot, flight, stick
    zip: function (c, t) {
      nz(c, t, 0.16, "bandpass", 3200, 500, 3.5, 0.45, 0.01);
    },
    err: function (c, t) {
      tone(c, t, "triangle", 190, 92, 0.22, 0.26, 0.01);
      tone(c, t + 0.012, "triangle", 200, 98, 0.22, 0.2, 0.01);
    },
    sting: function (c, t) {
      [523.25, 659.25, 783.99, 1046.5].forEach(function (f, i) {
        tone(c, t + i * 0.055, "triangle", f, f, 0.22, 0.17, 0.006);
      });
      SFX.thwip(c, t + 0.22);
    },
  };
  var GAP = { tick: 35, thwip: 120, zip: 120, err: 200, sting: 400 };
  function sfx(name) {
    try {
      if (!soundOn()) return;
      var now = Date.now();
      if (now - (sfxAt[name] || 0) < GAP[name]) return;
      sfxAt[name] = now;
      var c = audioCtx();
      if (c) SFX[name](c, c.currentTime);
    } catch (e) {}
  }
  function thwip() {
    sfx("thwip");
  }
  // ----- comic callouts: ONE overlay built once and reused (a starburst, a two-frame flash, the word); no churn, no inline styles. Lively only.
  var burstEl = null,
    burstT = 0,
    burstAt = 0,
    lastPress = null,
    lastPressAt = 0;
  function burst(word, kind, near) {
    // `near` (a rectangle) puts the callout beside the thing that was tapped; without it the callout sits at the top right
    try {
      if (!fxOn() || Date.now() - burstAt < 450) return;
      burstAt = Date.now();
      if (!burstEl) {
        var NS = "http://www.w3.org/2000/svg",
          svg = document.createElementNS(NS, "svg"),
          path = document.createElementNS(NS, "path"),
          fl = document.createElement("i"),
          w = document.createElement("b");
        burstEl = document.createElement("div");
        burstEl.className = "impact";
        burstEl.setAttribute("aria-hidden", "true");
        svg.setAttribute("viewBox", "0 0 200 120");
        path.setAttribute(
          "d",
          "M100 0 L112 31 L139 17 L128 42 L181 30 L145 52 L178 60 L139 67 L181 90 L133 81 L139 103 L110 85 L100 120 L88 89 L61 103 L72 78 L19 90 L55 68 L22 60 L61 53 L19 30 L67 39 L61 17 L90 35 Z",
        );
        svg.appendChild(path);
        fl.className = "impact-flash";
        w.className = "impact-word";
        burstEl.appendChild(svg);
        burstEl.appendChild(fl);
        burstEl.appendChild(w);
        document.body.appendChild(burstEl);
      }
      burstEl.querySelector(".impact-word").textContent = word;
      burstEl.setAttribute("data-kind", kind || "ok");
      if (!near && lastPress && lastPress.isConnected && Date.now() - lastPressAt < 2500)
        near = lastPress.getBoundingClientRect(); // an action's callout appears by the control you pressed
      if (near && near.width) {
        // centred above it (so your finger does not cover it), below it when there is no room above, kept on screen
        var W = 190,
          H = 114,
          x = near.left + near.width / 2 - W / 2,
          y = near.top - H + 14;
        if (y < 4) y = near.bottom - 14;
        burstEl.classList.add("at");
        burstEl.style.setProperty("--bx", Math.round(Math.max(4, Math.min(window.innerWidth - W - 4, x))) + "px");
        burstEl.style.setProperty("--by", Math.round(Math.max(4, Math.min(window.innerHeight - H - 4, y))) + "px");
      } else burstEl.classList.remove("at");
      burstEl.classList.remove("on");
      void burstEl.offsetWidth;
      burstEl.classList.add("on");
      clearTimeout(burstT);
      burstT = setTimeout(function () {
        burstEl.classList.remove("on");
      }, 640);
    } catch (e) {}
  }
  // The bust's face (on Do the lenses are their own layer). One reaction at a time, each a class on the root that the CSS animates; how long it stays is listed here.
  //   eyes  squint: an action worked          wide   go wide + hop: a spider was tapped         glare  narrow: an action failed
  //   happy hop and squint: back online       excited wide + two hops: the day's last card      sad    droop: went offline
  //   lookl / lookr  glance the way you swiped        blink  a quick blink now and then         sleepy dozes off when you leave it alone (any touch wakes it, wide-eyed)
  var eyesT = 0,
    FACES = {
      eyes: 650,
      wide: 650,
      glare: 650,
      happy: 800,
      excited: 950,
      sad: 1500,
      lookl: 800,
      lookr: 800,
      blink: 220,
    };
  function eyes(kind) {
    try {
      kind = kind || "eyes";
      if (!fxOn() || !FACES[kind]) return;
      var all = Object.keys(FACES);
      all.forEach(function (k) {
        root.classList.remove("react-" + k);
      });
      root.classList.remove("react-sleepy");
      requestAnimationFrame(function () {
        root.classList.add("react-" + kind);
      }); // one frame later, so the same face twice in a row plays again without a forced layout
      clearTimeout(eyesT);
      eyesT = setTimeout(function () {
        root.classList.remove("react-" + kind);
      }, FACES[kind] + 60);
    } catch (e) {}
  }
  function hasBust() {
    return (
      ["do", "week", "timeline", "status", "review", "privacy", "model", "appearance", "about"].indexOf(
        root.getAttribute("data-page"),
      ) >= 0
    );
  } // the pages that show Spider-Man
  (function () {
    // alive: a blink every 7 to 13 seconds on a visible page, and a doze after 90 s of nothing (only on the pages that show him)
    var idleT = 0;
    function resting() {
      return !document.querySelector("[class*=react-]") && hasBust() && document.visibilityState === "visible";
    }
    function blink() {
      if (resting() && !root.classList.contains("react-sleepy")) eyes("blink");
      setTimeout(blink, 7000 + Math.random() * 6000);
    }
    function doze() {
      if (fxOn() && hasBust() && document.visibilityState === "visible") root.classList.add("react-sleepy");
    }
    function wake() {
      clearTimeout(idleT);
      idleT = setTimeout(doze, 90000);
      if (root.classList.contains("react-sleepy")) {
        root.classList.remove("react-sleepy");
        eyes("wide");
      }
    }
    ["pointerdown", "keydown", "touchstart"].forEach(function (t) {
      document.addEventListener(t, wake, { passive: true, capture: true });
    });
    setTimeout(blink, 9000);
    wake();
    window.addEventListener("offline", function () {
      eyes("sad");
    });
    window.addEventListener("online", function () {
      eyes("happy");
    });
  })();
  // Feel for every press: a tick when you press, a double pulse when it worked, a long buzz when it failed. Strength follows the Vibration setting; Off is silent.
  var FEEL = {
    tick: { light: [8], medium: [14], strong: [24] },
    ok: { light: [14, 40, 14], medium: [28, 40, 28], strong: [55, 40, 55] },
    fail: { light: [40, 50, 40, 50, 40], medium: [70, 50, 70, 50, 70], strong: [110, 50, 110, 50, 110] },
  };
  function haptic(kind) {
    kind = kind || "tick";
    try {
      var v = readHaptics();
      if (v !== "off" && navigator.vibrate) navigator.vibrate(FEEL[kind][v]);
    } catch (e) {}
    if (kind === "tick") sfx("tick");
    else if (kind === "ok") {
      sfx("thwip");
      burst(Math.random() < 0.6 ? "THWIP!" : "SNAP!", "ok");
      eyes();
    } else if (kind === "fail") {
      sfx("err");
      burst("THIZZZ!", "err");
      eyes("glare");
    }
  }
  function buzz(force) {
    // a finished action: a short vibration (if chosen) and, in the Spider-Man style, a thwip
    sfx("thwip");
    burst("THWIP!", "ok");
    eyes();
    try {
      var v = force || readHaptics();
      if (v !== "off" && navigator.vibrate) navigator.vibrate(PATTERNS[v]);
    } catch (e) {}
  }
  var FX = ["lively", "calm"],
    STYLES = ["teal", "orange", "spidey"],
    SWIPE = ["on", "off"],
    PREDICT = ["on", "off"],
    SOUND = ["on", "off"],
    MOTION = ["system", "reduce"],
    DENSITY = ["comfortable", "compact"],
    START = ["do", "learn", "journal"];
  function readOpt(key, list) {
    return load("needful." + key, list, list[0]);
  }
  function setOpt(key, list, v) {
    store("needful." + key, v, list[0]);
    if (key === "motion" || key === "style" || key === "fx") applyOpts();
    if (key === "density") {
      applyOpts();
      try {
        window.dispatchEvent(new Event("resize"));
      } catch (e) {}
    }
  }
  function pageName() {
    var h = location.hash.replace(/^#\//, "").split("?")[0],
      p = location.pathname.replace(/^\/+/, "").split("/")[0];
    return h || p || "do";
  }
  // The spider is drawn inline (not as a picture) so its legs can walk: two groups of four legs swing against each other in short steps, like a real tripod gait.
  var LEGS_A = ["M30 24 L17 11 L6 13", "M34 27 L50 23 L61 29", "M30 30 L14 38 L6 47", "M33 33 L42 44 L45 50"],
    LEGS_B = ["M34 24 L47 11 L58 13", "M30 27 L14 23 L3 29", "M34 30 L50 38 L58 47", "M31 33 L22 44 L19 50"];
  function spiderSvg() {
    var NS = "http://www.w3.org/2000/svg";
    function mk(tag, attrs, parent) {
      var e = document.createElementNS(NS, tag);
      for (var k in attrs) e.setAttribute(k, attrs[k]);
      if (parent) parent.appendChild(e);
      return e;
    }
    var svg = mk("svg", { viewBox: "0 0 64 54", "aria-hidden": "true", focusable: "false" });
    [
      ["leg leg-a", LEGS_A],
      ["leg leg-b", LEGS_B],
    ].forEach(function (g) {
      var grp = mk("g", { class: g[0], fill: "none", "stroke-linecap": "round", "stroke-linejoin": "round" }, svg);
      g[1].forEach(function (d) {
        mk("path", { d: d, stroke: "#e8ebff", "stroke-width": "5.2" }, grp);
      });
      g[1].forEach(function (d) {
        mk("path", { d: d, stroke: "#0b0d12", "stroke-width": "2.8" }, grp);
      });
    });
    var body = mk("g", { class: "spider-body" }, svg);
    mk("ellipse", { cx: 32, cy: 34, rx: 9.5, ry: 12.5, fill: "#0b0d12", stroke: "#e8ebff", "stroke-width": 1.4 }, body);
    mk("path", { d: "M32 26 L36.2 34 L32 42 L27.8 34 Z", fill: "#e62429" }, body);
    mk("path", { d: "M32 29.5 L33.4 33 L32 36.5 L30.6 33 Z", fill: "#0b0d12" }, body);
    mk("circle", { cx: 32, cy: 18, r: 6.6, fill: "#0b0d12", stroke: "#e8ebff", "stroke-width": 1.4 }, body);
    mk("circle", { cx: 29.6, cy: 16.6, r: 1.9, fill: "#fff" }, body);
    mk("circle", { cx: 34.4, cy: 16.6, r: 1.9, fill: "#fff" }, body);
    mk("circle", { cx: 29.9, cy: 16.8, r: 0.8, fill: "#0b0d12" }, body);
    mk("circle", { cx: 34.1, cy: 16.8, r: 0.8, fill: "#0b0d12" }, body);
    return svg;
  }
  function startle(node, rect, then) {
    // a tapped spider: ZIP!, the bust's eyes go wide, the legs fling out for a moment, then `then` (it bolts)
    burst("ZIP!", "ok", rect);
    sfx("zip");
    eyes("wide");
    node.classList.add("startle");
    setTimeout(function () {
      node.classList.remove("startle");
      then();
    }, 140);
  }
  function webSpider(on) {
    // the spider on the corner web: it crawls along the strands by itself; tapping it makes it scurry away and come back a few seconds later
    var box = document.querySelector(".web-spider");
    if (!on) {
      if (box && box.parentNode) box.parentNode.removeChild(box);
      return;
    }
    if (box || !document.body) return;
    box = document.createElement("div");
    box.className = "web-spider";
    box.setAttribute("aria-hidden", "true");
    var s = document.createElement("i");
    s.appendChild(spiderSvg());
    box.appendChild(s);
    document.body.appendChild(box);
    s.addEventListener("click", function () {
      // it startles, then scurries off; a few seconds later it drops back in on a silk thread
      if (box.classList.contains("gone") || box.classList.contains("startle")) return;
      startle(box, s.getBoundingClientRect(), function () {
        box.classList.add("gone");
      });
      setTimeout(function () {
        if (!box.isConnected) return;
        box.classList.remove("gone");
        box.classList.add("rappel");
        sfx("thwip");
        setTimeout(function () {
          box.classList.remove("rappel");
        }, 1100);
      }, 7140);
    });
  }
  function applyVariant() {
    // Spider-Man is one style; the page name lets the CSS tune a page (the dense ones get angled corners)
    if (readOpt("style", STYLES) === "spidey") root.setAttribute("data-page", pageName());
    else root.removeAttribute("data-page");
    webSpider(readOpt("style", STYLES) === "spidey");
  }
  window.addEventListener("hashchange", applyVariant);
  function applyOpts() {
    applyVariant();
    if (readOpt("fx", FX) === "calm") root.setAttribute("data-fx", "calm");
    else root.removeAttribute("data-fx");
    if (document.querySelector('meta[name="theme-color"]')) bar(root.getAttribute("data-mode") || "auto");
    var m = readOpt("motion", MOTION),
      d = readOpt("density", DENSITY),
      st = readOpt("style", STYLES);
    if (st === "teal") root.removeAttribute("data-style");
    else root.setAttribute("data-style", st);
    if (m === "reduce") root.setAttribute("data-motion", "reduce");
    else root.removeAttribute("data-motion");
    if (d === "compact") root.setAttribute("data-density", "compact");
    else root.removeAttribute("data-density");
  }
  function mountAppearance(box, opts) {
    var heading = !(opts && opts.heading === false); // builds the Appearance block (same code on the phone and the laptop); the picked option is filled and ticked
    function group(title, opts, current, pick, glyph) {
      var wrap = document.createElement("div");
      wrap.className = "row";
      wrap.setAttribute("role", "group");
      wrap.setAttribute("aria-label", title);
      opts.forEach(function (o, n) {
        var b = document.createElement("button"),
          on = o[0] === current;
        b.type = "button";
        b.className = on ? "" : "alt";
        b.setAttribute("aria-pressed", on ? "true" : "false");
        if (glyph) {
          b.textContent = "A";
          b.classList.add("sz", "sz" + n);
          b.setAttribute("aria-label", o[1]);
          b.title = o[1];
        } // five letters growing in size: the choice shows what it does
        else b.textContent = (on ? "\u2713 " : "") + o[1];
        b.addEventListener("click", function () {
          pick(o[0]);
          draw();
        });
        wrap.appendChild(b);
      });
      return wrap;
    }
    function line(text) {
      var p = document.createElement("p");
      p.className = "hint";
      p.textContent = text;
      return p;
    }
    function section(t) {
      var h3 = document.createElement("h2");
      h3.className = "set-head";
      h3.textContent = t;
      box.appendChild(h3);
    }
    function draw() {
      box.textContent = "";
      if (heading) {
        var h = document.createElement("h2");
        h.textContent = "App settings";
        box.appendChild(h);
      }
      section("Look");
      box.appendChild(line("Theme"));
      box.appendChild(
        group(
          "Theme",
          [
            ["auto", "Auto"],
            ["light", "Light"],
            ["dark", "Dark"],
          ],
          read(),
          function (m) {
            set(m);
            say(m);
          },
        ),
      );
      box.appendChild(line("Style"));
      box.appendChild(
        group(
          "Style",
          [
            ["teal", "Teal"],
            ["orange", "Orange"],
            ["spidey", "Spider-Man"],
          ],
          readOpt("style", STYLES),
          function (v) {
            setOpt("style", STYLES, v);
            if (v === "spidey") thwip();
          },
        ),
      );
      if (readOpt("style", STYLES) === "spidey") {
        var calmNote =
          readOpt("motion", MOTION) === "reduce"
            ? "Reduce motion is turned on in this app, so the Spider-Man animations are off. To see them, set Motion to Auto below."
            : window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches
              ? "Your device has Reduce motion (or Remove animations) turned on, so the Spider-Man animations are off. To see them, turn it off in your device's Accessibility settings."
              : "";
        if (calmNote) {
          var wn = document.createElement("p");
          wn.className = "motion-warn";
          wn.setAttribute("role", "status");
          wn.textContent = calmNote;
          box.appendChild(wn);
        }
        box.appendChild(
          line(
            "Spider-Man effects: Lively adds page slides, comic callouts (THWIP!), a web that stretches as you swipe and a spider you can tap; Calm switches all of it off, and videos then wait for your tap",
          ),
        );
        box.appendChild(
          group(
            "Spider-Man effects",
            [
              ["lively", "Lively"],
              ["calm", "Calm"],
            ],
            readOpt("fx", FX),
            function (v) {
              setOpt("fx", FX, v);
            },
          ),
        );
        box.appendChild(line("Spider-Man sounds (a tick on every press, a thwip when you finish something)"));
        box.appendChild(
          group(
            "Sounds",
            [
              ["on", "On"],
              ["off", "Off"],
            ],
            readOpt("sound", SOUND),
            function (v) {
              setOpt("sound", SOUND, v);
              if (v === "on") thwip();
            },
          ),
        );
      }
      box.appendChild(line("Text size: " + SNAMES[readSize()]));
      box.appendChild(
        group(
          "Text size",
          SIZES.map(function (s) {
            return [s, SNAMES[s]];
          }),
          readSize(),
          setSize,
          true,
        ),
      );
      var prev = document.createElement("p");
      prev.className = "size-preview";
      prev.textContent = "The quick brown fox jumps over the lazy dog. 0123456789";
      box.appendChild(prev);
      box.appendChild(line("Spacing"));
      box.appendChild(
        group(
          "Spacing",
          [
            ["comfortable", "Comfortable"],
            ["compact", "Compact"],
          ],
          readOpt("density", DENSITY),
          function (v) {
            setOpt("density", DENSITY, v);
          },
        ),
      );
      section("Movement and touch");
      box.appendChild(line("Motion (Auto follows your device)"));
      box.appendChild(
        group(
          "Motion",
          [
            ["system", "Auto"],
            ["reduce", "Reduce"],
          ],
          readOpt("motion", MOTION),
          function (v) {
            setOpt("motion", MOTION, v);
          },
        ),
      );
      if (opts && opts.start) {
        box.appendChild(line("Swipe left or right to change page"));
        box.appendChild(
          group(
            "Swipe",
            [
              ["on", "On"],
              ["off", "Off"],
            ],
            readOpt("swipe", SWIPE),
            function (v) {
              setOpt("swipe", SWIPE, v);
            },
          ),
        );
      }
      if (navigator.vibrate) {
        box.appendChild(line("Vibration on taps"));
        box.appendChild(
          group(
            "Vibration",
            [
              ["off", "Off"],
              ["light", "Light"],
              ["medium", "Medium"],
              ["strong", "Strong"],
            ],
            readHaptics(),
            function (v) {
              setHaptics(v);
              if (v !== "off") buzz(v);
            },
          ),
        );
        var test = document.createElement("button");
        test.type = "button";
        test.className = "alt";
        test.textContent = "Try the vibration";
        test.addEventListener("click", function () {
          buzz(readHaptics() === "off" ? "medium" : undefined);
        });
        box.appendChild(test);
      }
      if (opts && opts.start) section("Opening");
      if (opts && opts.start) {
        box.appendChild(line("Open the app on"));
        box.appendChild(
          group(
            "Start page",
            [
              ["do", "Do"],
              ["learn", "Learn"],
              ["journal", "Journal"],
            ],
            readOpt("start", START),
            function (v) {
              setOpt("start", START, v);
            },
          ),
        );
      }
      if (opts && opts.opening) opts.opening(box);
      if (opts && opts.videos) {
        section("Videos in Learn");
        opts.videos(box);
      }
      if (opts && opts.start) section("Typing");
      if (opts && opts.start) {
        box.appendChild(line("Word suggestions above the keyboard"));
        box.appendChild(
          group(
            "Word suggestions",
            [
              ["on", "On"],
              ["off", "Off"],
            ],
            readOpt("predict", PREDICT),
            function (v) {
              setOpt("predict", PREDICT, v);
            },
          ),
        );
      }
      if (opts && opts.typing) opts.typing(box);
    }
    draw();
    redraws.push(function () {
      if (!document.body.contains(box)) return false;
      draw();
      return true;
    }); // the top-bar theme button changes the pressed option here too
  }
  // Spider-Man effects that answer what you do (a page change, a finished action). Transform and opacity only, short, removed afterwards; off in Calm and under Reduce motion.
  function fxOn() {
    return (
      readOpt("style", STYLES) === "spidey" &&
      readOpt("fx", FX) !== "calm" &&
      readOpt("motion", MOTION) !== "reduce" &&
      !(window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches)
    );
  }
  function addThen(node, ms) {
    document.body.appendChild(node);
    setTimeout(function () {
      if (node.parentNode) node.parentNode.removeChild(node);
    }, ms);
  }
  // ----- the swipe web: a strand anchored where the finger went down (a small inked web rosette) that stretches to the finger. Slack and sagging while short, taut when stretched; a dot marks the fingertip.
  // Built once as an SVG overlay (only attributes change, no inline styles); the look is in the CSS (.swipe-web).
  var SWEB = null;
  function swebEnsure() {
    if (SWEB) return SWEB;
    var NS = "http://www.w3.org/2000/svg";
    function mk(tag, cls, attrs, parent) {
      var e = document.createElementNS(NS, tag);
      if (cls) e.setAttribute("class", cls);
      for (var k in attrs) e.setAttribute(k, attrs[k]);
      if (parent) parent.appendChild(e);
      return e;
    }
    var svg = mk("svg", "swipe-web", { "aria-hidden": "true", focusable: "false" }),
      ros = mk("g", "sw-rosette", {}, svg);
    mk("circle", "sw-ring", { r: 11 }, ros);
    mk("circle", "sw-dot", { r: 5 }, ros);
    mk("path", "sw-cross", { d: "M-14 0 L14 0 M0 -14 L0 14 M-10 -10 L10 10 M-10 10 L10 -10" }, ros);
    SWEB = {
      svg: svg,
      ros: ros,
      paths: [mk("path", "sw-shadow", {}, svg), mk("path", "sw-main", {}, svg), mk("path", "sw-cyan", {}, svg)],
      tip: mk("circle", "sw-tip", { r: 5.5 }, svg),
    };
    document.body.appendChild(svg);
    return SWEB;
  }
  function swebDraw(x1, y1, x2, y2, phase) {
    var w = SWEB,
      taut = Math.max(0, 1 - Math.hypot(x2 - x1, y2 - y1) / 92),
      sag = taut * 28 + Math.sin(phase) * taut * 18; // short = slack and swinging, long = straight
    var d =
      "M" +
      x1.toFixed(1) +
      " " +
      y1.toFixed(1) +
      " Q" +
      ((x1 + x2) / 2).toFixed(1) +
      " " +
      ((y1 + y2) / 2 + sag).toFixed(1) +
      " " +
      x2.toFixed(1) +
      " " +
      y2.toFixed(1);
    w.paths.forEach(function (p) {
      p.setAttribute("d", d);
    });
    w.tip.setAttribute("cx", x2.toFixed(1));
    w.tip.setAttribute("cy", y2.toFixed(1));
  }
  function swebRelease(S) {
    // the page turns (a real swipe): the web lets go. Otherwise it snaps back to its anchor.
    var w = SWEB,
      dx = S.dx || 0,
      dy = S.dy || 0;
    if (Math.abs(dx) >= 64 && Math.abs(dx) >= Math.abs(dy) * 1.7) {
      w.svg.classList.remove("on");
      return;
    } // the same test the swipe itself uses (swipenav.js MIN_DX and RATIO)
    var t0 = performance.now();
    (function step(now) {
      var p = Math.min(1, (now - t0) / 200),
        e = 1 - Math.pow(1 - p, 3);
      swebDraw(S.x0, S.y0, S.x0 + dx * (1 - e), S.y0 + dy * (1 - e), (1 - p) * 10);
      if (p < 1) fx._recoil = requestAnimationFrame(step);
      else w.svg.classList.remove("on");
    })(t0);
  }
  var fx = {
    _last: 0,
    page: function (dir, first) {
      // short and cheap: the page slides in a little (transform only), a thread snaps across the top; the first visit of a page also pops its blocks in, one after another
      if (!fxOn()) return;
      var m = document.getElementById("main");
      if (!m) return;
      var now = Date.now();
      if (now - fx._last < 600) return;
      fx._last = now; // quick tab hopping gets no effects at all
      eyes(dir < 0 ? "lookr" : "lookl");
      m.style.setProperty("--swing", (dir < 0 ? -1 : 1) * 24 + "px");
      m.classList.remove("swing");
      void m.offsetWidth;
      m.classList.add("swing");
      setTimeout(function () {
        m.classList.remove("swing");
      }, 300);
      if (first)
        Array.prototype.slice.call(m.children, 0, 4).forEach(function (c) {
          c.classList.add("panel-in");
          setTimeout(function () {
            c.classList.remove("panel-in");
          }, 450);
        }); // the top four blocks only; their delays are in the CSS
      var w = document.createElement("div");
      w.className = "web-line top " + (dir < 0 ? "from-r" : "from-l");
      w.setAttribute("aria-hidden", "true");
      addThen(w, 700); // a little longer than its 0.62 s animation
    },
    drag: function (x0, dx, dy, done, y0) {
      // a web anchored where the finger went down, stretching to the finger; it recoils if you let go early, and lets go when the page turns
      var S = fx._sw;
      if (done) {
        if (S && S.shown) swebRelease(S);
        fx._sw = null;
        return;
      }
      if (!S) S = fx._sw = { shown: false, on: null };
      if (S.on === false) return;
      if (!S.shown) {
        if (Math.abs(dx) < 12 || Math.abs(dx) < Math.abs(dy) * 1.2) return; // not a sideways swipe (yet): a scroll draws nothing
        if (S.on === null) S.on = fxOn();
        if (!S.on) return; // decided once per gesture, not on every move
        var w = swebEnsure();
        S.shown = true;
        S.x0 = x0;
        S.y0 = y0;
        cancelAnimationFrame(S.raf);
        cancelAnimationFrame(fx._recoil);
        w.svg.setAttribute("viewBox", "0 0 " + innerWidth + " " + innerHeight);
        w.ros.setAttribute("transform", "translate(" + x0.toFixed(1) + " " + y0.toFixed(1) + ")");
        w.svg.classList.add("on");
      }
      S.dx = dx;
      S.dy = dy;
      swebDraw(S.x0, S.y0, S.x0 + dx, S.y0 + dy, dx * 0.14);
    },
  };
  // Now and then a spider walks along the bottom of the screen: rarely, never over Learn or Journal (reading and writing), never while you type.
  (function () {
    function spawnCrawler() {
      var c = document.createElement("div");
      c.className = "crawler";
      c.setAttribute("aria-hidden", "true");
      c.appendChild(spiderSvg());
      c.addEventListener("click", function () {
        // it startles, then bolts
        if (c.classList.contains("startle") || c.classList.contains("bolt")) return;
        startle(c, c.getBoundingClientRect(), function () {
          c.classList.add("bolt");
        });
      });
      addThen(c, 11000);
    }
    function crawl() {
      // at most once every 4 to 6 minutes, only while the page is visible and you are not typing
      var ae = document.activeElement,
        typing = ae && /^(INPUT|TEXTAREA)$/.test(ae.tagName);
      if (
        fxOn() &&
        ["do", "week", "status"].indexOf(pageName()) >= 0 &&
        document.visibilityState === "visible" &&
        !typing &&
        !document.querySelector(".crawler, dialog[open]")
      )
        spawnCrawler();
      setTimeout(crawl, 240000 + Math.random() * 120000);
    }
    setTimeout(crawl, 90000);
    window.__needfulCrawlForTest = spawnCrawler;
  })();
  window.NeedfulTheme = {
    playIntro: playIntro,
    fx: fx,
    get: read,
    set: set,
    cycle: function () {
      var m = ORDER[(ORDER.indexOf(read()) + 1) % 3];
      set(m);
      say(m);
    },
    getSize: readSize,
    setSize: setSize,
    buzz: buzz,
    haptic: haptic,
    face: eyes,
    milestone: function () {
      sfx("sting");
      burst("THWACK!", "ok");
      eyes("excited");
    },
    getOpt: function (k) {
      return readOpt(
        k,
        {
          start: START,
          motion: MOTION,
          density: DENSITY,
          swipe: SWIPE,
          predict: PREDICT,
          style: STYLES,
          sound: SOUND,
          fx: FX,
        }[k],
      );
    },
    mountAppearance: mountAppearance,
  };
  applySize(readSize());
  applyOpts();
  apply(read());
  // The opening (phone only: #intro is in its page). Plays each time the installed app is started, not on a reload; Appearance can replay it.
  // Timers end it, not the CSS animations, so it can never stay over the app: not with motion off, not when app.js fails.
  var introRun = 0,
    introTimer = 0;
  function introStill() {
    try {
      return (
        window.matchMedia("(prefers-reduced-motion: reduce)").matches ||
        readOpt("motion", MOTION) === "reduce" ||
        readOpt("fx", FX) === "calm"
      );
    } catch (e) {
      return true;
    }
  }
  function introPage() {
    if (introBar) {
      introBar = false;
      bar(read());
    }
  } // the status bar goes back to the page's colour
  function introEnd() {
    introRun++;
    window.clearTimeout(introTimer);
    root.removeAttribute("data-intro");
    var el = document.getElementById("intro");
    if (el) el.classList.remove("go");
    introPage();
  }
  function introBegin() {
    root.setAttribute("data-intro", introStill() ? "still" : "play");
    introBar = true;
    bar(read());
    introTimer = window.setTimeout(introEnd, 5000);
  }
  function introStart(hold) {
    // hold: the still first frame, while the system's start screen fades away over it
    var el = document.getElementById("intro"),
      run = introRun;
    if (!root.hasAttribute("data-intro")) return;
    if (!el) {
      introEnd();
      return;
    }
    if (!el.__wired) {
      el.__wired = true;
      el.addEventListener("click", introEnd);
      el.addEventListener("animationstart", function (e) {
        if (e.animationName === "intro-open") introPage();
      });
    }
    window.requestAnimationFrame(function () {
      window.requestAnimationFrame(function () {
        window.setTimeout(function () {
          if (run !== introRun) return; // tapped away meanwhile
          el.classList.add("go");
          window.clearTimeout(introTimer);
          introTimer = window.setTimeout(introEnd, root.getAttribute("data-intro") === "still" ? 1120 : 1740);
        }, hold);
      });
    });
  }
  function playIntro() {
    introEnd();
    introBegin();
    introStart(150);
  }
  try {
    var installed = window.navigator.standalone || window.matchMedia("(display-mode: standalone)").matches;
    var nav = window.performance.getEntriesByType("navigation")[0]; // Android bringing back a closed app counts as "back_forward": that is a start too
    if (installed && !(nav && nav.type === "reload")) {
      introBegin();
      document.addEventListener("DOMContentLoaded", function () {
        introStart(350);
      }); // Chrome lifts its start screen at the first real paint, with a 300 ms fade
    }
  } catch (e) {
    /* no opening, nothing else changes */
  }
  document.addEventListener(
    "click",
    function (e) {
      // one tick for every press of a control (the screen answers at once with CSS :active)
      var pressed =
        e.target && e.target.closest ? e.target.closest("button, a[href], summary, label, [role=button]") : null;
      if (pressed) {
        lastPress = pressed;
        lastPressAt = Date.now();
      } // remembered so a callout can appear beside the thing you pressed
      if (!e.isTrusted) return;
      var t =
        e.target && e.target.closest
          ? e.target.closest("button, a[href], summary, label, input[type=checkbox], input[type=radio], [role=button]")
          : null;
      if (t && !t.disabled && t.getAttribute("aria-disabled") !== "true" && !t.classList.contains("busy"))
        haptic("tick");
    },
    true,
  );
  document.addEventListener("DOMContentLoaded", function () {
    applyVariant(); // the metas and the button exist now
    apply(read());
    var b = document.getElementById("theme-btn");
    if (b)
      b.addEventListener("click", function () {
        window.NeedfulTheme.cycle();
      });
  });
})();
