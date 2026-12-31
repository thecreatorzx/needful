// The Learn page on the phone: one continuous feed per filter (Mix, Articles, Videos, Photos). It tops itself up a few cards before the end; cards are added to and taken out
// of the track one by one, so the card in view is never redrawn or moved and a playing video never restarts. What comes next is decided in lib/stream.js.
import { MAX_CHUNKS, answerRecall, changeDirect, directAction, learnView, loadMore, questionOf } from "./views.js";
import { drawFeed, fitCards, openSheet, recallEl, settle } from "./lib/feed.js";
import { createPager } from "./lib/pager.js";
import {
  AHEAD,
  BLOCK,
  KINDS,
  addRecalls,
  append,
  feedOf,
  lately,
  newState,
  nextKeys,
  replaced,
  syncMedia,
  trim,
  usable,
} from "./lib/stream.js";
import { createMedia, footLine, gestures, getOpt } from "./lib/media.js";
import { canScroll } from "./lib/swipenav.js";
import { closeRate, createRate, icon, rating, showRate } from "./lib/rate.js";

const NEAR = 3,
  UNLOAD = 6,
  MEDIA_EVERY = 10 * 60000,
  RETRY = 20000,
  OPENED = 2000; // cards this near are drawn, cards this far are emptied again; how often new media is asked for; the pause after a failed top-up; how long Rate stays whole when Learn or a filter opens
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const LOADING = "Loading more cards\u2026",
  NONE = {
    videos: "No videos yet. They appear here when the media routine has added some.",
    photos: "No photos yet. They appear here when the media routine has added some.",
  };

export function createLearn({ el, btn, store, queue, engine, runSync, journalDay, plog }) {
  let S = null,
    live = null,
    known = new Map(),
    media = [],
    filling = null,
    failedAt = 0,
    tail = LOADING,
    refreshing = false,
    mediaAt = 0,
    later = 0,
    saver = 0,
    sayT = 0,
    doneSeen = null,
    loading = null,
    mediaDown = false;
  let kind = "mix";
  try {
    const k = localStorage.getItem("needful.learnkind");
    if (KINDS.some(([x]) => x === k)) kind = k;
  } catch {
    /* starts on Mix */
  }
  const player = createMedia({
    save: (id, patch) => saveMedia(id, patch),
    onSkip: () => live && live.pager.go(1),
    touching: () => !!live && live.pager.touching(),
    onHide: () => {
      player.stop();
      update(true);
    },
    note: (what, text) => plog.note(store, what, text),
    zoom: { on: () => zoomed(), out: () => zoomOut(), flip: () => zoomFlip() },
    onSound: () => paint(),
    onPinch: () => live && live.pager.drop(),
  });
  const feed = () => feedOf(S, kind);
  const save = () => {
    clearTimeout(saver);
    saver = setTimeout(() => store.set("lfeed", S), 300);
  };
  let saving = Promise.resolve();
  function saveMedia(id, patch) {
    const old = media.state || (media.state = {});
    old[id] = { ...(old[id] || {}), ...patch };
    const snap = { ...old };
    saving = saving.then(() => store.set("mstate", snap));
  } // kept on this phone: the laptop does not know these items

  async function readLearn() {
    // today's articles as this phone sees them right now
    const today = journalDay(),
      snap = await engine.snap("snap-learn"),
      key = `lans:${today}`; // answers are kept per phone day (a laptop snapshot of the same day shows them too)
    const extra = [];
    for (let k = 1; k < Math.min(MAX_CHUNKS, Math.max(1, Number(snap && snap.payload.chunks) || 1)); k++)
      extra.push(await engine.snap(`snap-learn-${k}`));
    const v = learnView({
      snap,
      local: (await store.get(key)) || {},
      today,
      recalled: (await store.get("lrecall")) || {},
      extra,
      revealed: await store.get("lrev"),
      direct: await store.get("ldirect"),
    });
    if (v.adopted && v.adopted.length) {
      // the laptop now has these cards: keep this phone's answers in the normal per-card state and drop the local copies
      const cur = (await store.get(key)) || {};
      for (const a of v.adopted) {
        const l = { ...(cur[a.pick_id] || {}) };
        if (a.state !== "open" && !l.state) l.state = a.state;
        if (a.helped && !l.helped) l.helped = a.helped;
        if (a.quiz && !l.quiz) l.quiz = a.quiz;
        cur[a.pick_id] = l;
      }
      await store.set(key, cur);
      await changeDirect(async () => {
        const dd = (await store.get("ldirect")) || { date: today, posts: [] };
        await store.set("ldirect", { ...dd, posts: dd.posts.filter((d) => !v.adopted.some((a) => a.url === d.url)) });
      });
      const prev = (await store.get("lrev")) || {},
        same = prev.date === today; // and remember they were shown: a card still queued on the laptop must not vanish
      await store.set("lrev", {
        date: today,
        through: same ? Number(prev.through) || 0 : 0,
        ids: [...new Set([...(same && Array.isArray(prev.ids) ? prev.ids : []), ...v.adopted.map((a) => a.pick_id)])],
      });
    }
    return { posts: [], hidden: [], recalls: [], seenUrls: [], done: 0, today, ...v };
  }
  async function data() {
    // everything a card can be made of; an item whose source is gone (a new day) keeps the copy it had
    const v = await readLearn();
    if (!S) {
      const s = await store.get("lfeed");
      S = s && s.day === v.today && s.feeds ? s : newState(v.today);
    }
    if (S.day !== v.today) {
      S.day = v.today;
      S.placed = [];
    } // past 04:00 with the app open: the feed simply goes on
    v.posts.forEach((p) => known.set("a:" + (p.url || p.pick_id), p));
    v.recalls.forEach((r) => known.set("r:" + r.recall_id, r));
    const c = (await store.get("kv:media")) || { items: [] },
      state = media.state || (await store.get("mstate")) || {};
    media = usable(c.items, state, { youtube: getOpt("youtube") === "on" });
    media.state = state;
    const have = new Set(media.map((m) => "m:" + m.ext_id));
    media.forEach((m) => known.set("m:" + m.ext_id, m));
    for (const k of known.keys()) if (k.startsWith("m:") && !have.has(k)) known.delete(k); // hidden, or YouTube was switched off
    const used = new Set([
      ...Object.values(S.feeds).flatMap((f) => f.order.map((o) => o.k)),
      ...v.posts.map((p) => "a:" + (p.url || p.pick_id)),
      ...v.recalls.map((r) => "r:" + r.recall_id),
    ]);
    for (const k of known.keys()) if (!k.startsWith("m:") && !used.has(k)) known.delete(k); // nothing old piles up in a long session
    return v;
  }
  const net = async () => {
    const m = ((await engine.snap("snap-model")) || { payload: {} }).payload.tiers;
    return { get: (path) => engine.call("GET", path), primary: m && m.primary };
  };

  // ---- What comes next
  async function supply(before, n) {
    let v = await data(),
      text = "";
    if (!media.length && kind !== "articles") {
      await Promise.race([newMedia(), wait(3000)]);
      v = await data();
    } // the first time: so Mix does not start with articles only
    const placed = () => new Set(S.placed),
      key = (p) => "a:" + (p.url || p.pick_id),
      fresh = () => {
        const at = placed();
        return v.posts.filter((p) => p.state === "open" && !at.has(key(p))).map(key);
      };
    const need = kind === "articles" || kind === "mix" ? n : 0; // a spare one or two in Mix simply wait for the next block
    if (need && fresh().length < need && v.state !== "waiting") {
      if (!loading) {
        const now = v;
        loading = net()
          .then((x) => loadMore(store, queue, now, x))
          .finally(() => {
            loading = null;
          });
        loading.catch(() => {});
      } // never two at once: a slow one that was not waited for is still running
      const work = loading.then((r) => {
        text = r.revealed ? "" : r.text;
      });
      await (kind === "mix" && media.length ? Promise.race([work, wait(4000)]) : work); // a slow connection never holds back the videos and photos already here
      v = await data();
    }
    const offline = kind === "mix" && navigator.onLine === false && v.posts.length > 0,
      ids = (k) => (offline ? [] : media).filter((m) => m.kind === k).map((m) => "m:" + m.ext_id);
    const keys = nextKeys(kind, { a: fresh(), again: v.posts.map(key), v: ids("video"), p: ids("photo") }, before, n);
    return {
      keys,
      recalls: recallKeys(v),
      text:
        text ||
        (NONE[kind] && !media.length && mediaDown
          ? "Your cloud could not give the videos and photos just now. This phone asks again by itself."
          : "") ||
        (NONE[kind] ? (before.length ? "New ones appear when the media routine has added some." : NONE[kind]) : "") ||
        v.message ||
        "No cards yet. The laptop fills Learn from your cloud library when it syncs.",
    };
  }
  const recallKeys = (v) => (kind === "mix" || kind === "articles" ? v.recalls.map((r) => "r:" + r.recall_id) : []);
  function topUp(force = false) {
    // by itself, a few cards before the end. One at a time.
    if (filling) return filling;
    if (!force && Date.now() - failedAt < RETRY) return Promise.resolve();
    const mine = kind;
    setTail(LOADING, true);
    filling = (async () => {
      const r = await supply(lately(feed()), BLOCK);
      if (mine !== kind) return;
      if (r.keys.length) {
        append(S, kind, r.keys);
        failedAt = 0;
        save();
      } else {
        failedAt = Date.now();
        setTail(feed().order.length ? `Nothing else to show right now. ${r.text}` : r.text, false);
      }
      if (live) {
        if (!live.pager.touching() && trim(feed(), live.pager.index())) save();
        sync();
      }
    })()
      .catch(() => {
        failedAt = Date.now();
        setTail("Could not load more cards. Check the connection and try again.", false);
      })
      .finally(() => {
        filling = null;
        if (mine !== kind) topUp(true);
      });
    return filling;
  }
  async function newMedia(force = false) {
    if (!force && Date.now() - mediaAt < MEDIA_EVERY) return;
    mediaAt = Date.now();
    try {
      if (await syncMedia(store, (path) => engine.call("GET", path))) {
        await data();
        failedAt = 0;
        if (live && atEnd()) topUp(true);
      }
      mediaDown = false;
    } catch (e) {
      mediaDown = true;
      mediaAt = Date.now() - MEDIA_EVERY + 60000;
      if (e && e.message === "media") plog.note(store, "media list", "cloud refused");
    } // offline or an older cloud: again in a minute
  }

  // ---- Cards
  const local = async (pick, patch) => {
    const key = `lans:${journalDay()}`,
      cur = (await store.get(key)) || {};
    cur[pick] = { ...(cur[pick] || {}), ...patch };
    await store.set(key, cur);
  };
  const send = async (type, args) => {
    await queue(type, args);
    runSync();
    return { ok: true };
  };
  const direct = async (post, ...rest) => {
    const r = await directAction(store, queue, journalDay(), post, ...rest);
    runSync();
    return r;
  };
  const actions = {
    // answers are kept on this phone at once and sent to the laptop when there is a connection
    quiz: async (post, q, chosen) => {
      if (post.direct) return direct(post, "quiz", chosen, q);
      const old = ((await store.get(`lans:${journalDay()}`)) || {})[post.pick_id] || {};
      if (post.state !== "done" && old.state !== "done") {
        await local(post.pick_id, { state: "done", quiz: q });
        await send("learn.quiz", { pick_id: post.pick_id, question_id: q.id, chosen });
      } // asked again later: marked for you, but the first answer is the one that counts
      return { correct: chosen === q.correct, explanation: q.explanation || "" };
    },
    feedback: async (post, answer) => {
      if (post.direct) return direct(post, "feedback", answer);
      await local(post.pick_id, { helped: answer });
      return send("learn.feedback", { pick_id: post.pick_id, answer });
    },
    state: async (post, state) => {
      if (post.direct) return direct(post, "state", state);
      await local(post.pick_id, { state, ...(questionOf(post) ? { quiz: questionOf(post) } : {}) });
      return send("learn.state", { pick_id: post.pick_id, state });
    },
    refresh: () => update(true),
  };
  const recallActions = {
    recall: async (item, q, chosen) => {
      if (await answerRecall(store, queue, item, q, chosen)) runSync();
    },
  };
  const entry = (u) =>
    Object.values(S.feeds)
      .flatMap((f) => f.order)
      .find((o) => o.u === u);
  // A question's answers stand in a new order every time it comes round, and stay put while you look at it. Each button carries its own answer, so only the order on screen changes.
  const mixed = new Map(),
    lastMix = new Map();
  try {
    for (const [q, o] of JSON.parse(localStorage.getItem("needful.mix") || "[]")) lastMix.set(q, o);
  } catch {} // kept, so a reload does not bring the same order back
  function mix(c, u) {
    const list = c.querySelector(".options");
    if (!list) return c;
    const by = [...list.children].sort((a, b) => a.textContent.localeCompare(b.textContent)),
      q = by.map((b) => b.textContent).join("\n");
    let order = mixed.get(u + "\n" + q);
    if (!order) {
      do {
        order = by.map((_, i) => i);
        for (let i = order.length - 1; i > 0; i--) {
          const j = Math.floor(Math.random() * (i + 1));
          [order[i], order[j]] = [order[j], order[i]];
        }
      } while (by.length > 1 && String(order) === lastMix.get(q));
      mixed.set(u + "\n" + q, order);
      lastMix.delete(q);
      lastMix.set(q, String(order));
      try {
        localStorage.setItem("needful.mix", JSON.stringify([...lastMix].slice(-200)));
      } catch {}
    }
    list.append(...order.map((i) => by[i]));
    return c;
  }
  function draw(k, u) {
    const x = known.get(k);
    if (!x) return null;
    if (k.startsWith("m:")) return player.card(x, (media.state || {})[x.ext_id]);
    if (k.startsWith("r:")) {
      const c = recallEl(x, recallActions);
      c.prepend(el("p", "post-slot", "Recall from earlier"));
      return dressRecall(mix(c, u));
    }
    // A question answered on this card is over here: the card keeps the result until it is replaced. The same article in another place (a later batch) asks it again.
    const got = (entry(u) || {}).quiz,
      post = got
        ? { ...x, slides: x.slides.map((s) => (s.type === "quiz" ? { ...s, question: null, answered: true } : s)) }
        : x;
    const quiz = async (...a) => {
      const r = await actions.quiz(...a),
        o = entry(u);
      if (o) {
        o.quiz = { correct: r.correct, explanation: r.explanation || "" };
        save();
      }
      return r;
    };
    const box = el("div");
    box.dataset.view = "pager";
    drawFeed(box, [post], { ...actions, quiz });
    const line = got && box.querySelector(".quiz .body");
    if (line) line.textContent = (got.correct ? "Correct. " : "Not quite. ") + got.explanation;
    return mix(dressArticle(box.firstElementChild, x), u);
  }
  function dressRecall(c) {
    // a question that is higher than the screen (a phone turned sideways, very large text): its answers open in a sheet, because the card itself never scrolls
    const open = btn(
      "See the answers",
      () => {
        const kids = [...c.children].filter((x) => !x.matches(".post-slot, .recall-open"));
        openSheet("Recall from earlier", kids, () => {
          open.before(...kids);
          c.__fit();
        });
      },
      "alt recall-open",
    );
    c.append(open);
    c.addEventListener("click", () =>
      setTimeout(() => {
        if (c.isConnected) c.__fit();
      }),
    );
    c.__fit = () => {
      const over = () => c.scrollHeight > c.clientHeight + 1;
      c.classList.remove("brief", "over");
      if (over() && c.matches(".done")) c.classList.add("brief");
      if (over()) c.classList.add("over");
    }; // answered: first only the answers that were not chosen make room
    return c;
  }
  function dressArticle(c, post) {
    // the card feed.js draws, with what it says at its foot arranged for the phone: the part you are on, About and Rate instead of the row of answers
    const pick = (q) => c.querySelector(q),
      dock = el("div", "dock no-swipe"),
      part = el("span"),
      slides = pick(".slides"),
      about = pick(".info:not(.expand)"),
      n = post.slides.length,
      key = () => (c.isConnected ? c.dataset.key : null);
    pick(".post-acts").remove();
    pick(".expand").remove();
    if (String(post.title || "").length > 60) c.classList.add("longtitle");
    const foot = el("div", "dk-foot"),
      line = about;
    line.className = "dk-line";
    line.replaceChildren(...footLine(part, "About", "", () => {}).childNodes); // the button feed.js made, dressed like the one of a video
    const count = () => {
      part.textContent =
        n > 1 ? `Part ${Math.min(n, Math.round(slides.scrollLeft / (slides.clientWidth || 1)) + 1)} of ${n}` : "";
      line.setAttribute("aria-label", `${part.textContent ? `${part.textContent}. ` : ""}About this article`);
    };
    slides.addEventListener("scroll", count, { passive: true });
    count();
    foot.append(line);
    dock.append(foot, pick(".segments"));
    const rate = createRate({
      value: post.helped || (post.state === "skipped" ? "skipped" : ""),
      options: ["helped", "meh", "no", ...(post.state === "open" ? ["skip"] : [])],
      pick: async (v) => {
        const was = rate.value;
        rate.set(v === "skip" ? "skipped" : v); // shown at once; put back if saving fails
        try {
          if (v === "skip") {
            await actions.state(post, "skipped");
            settle(rate.main, true);
            if (live && live.card && live.card.dataset.key === key()) live.pager.go(1);
            await update();
          } else {
            await actions.feedback(post, v);
            settle(rate.main, true);
          }
        } catch {
          rate.set(was);
          settle(rate.main, false);
        }
      },
    });
    c.append(dock, rate.el);
    return c;
  }
  const shell = (o) => {
    const c = el("article", "post far mshell");
    c.dataset.key = o.u;
    c.__k = o.k;
    return c;
  }; // a place in the track with nothing in it: a long session holds a handful of real cards
  const sigOf = (k, o) => (k.startsWith("a:") ? JSON.stringify([known.get(k), (o && o.quiz) || 0]) : k); // media and recall cards keep their own state on screen: they are never rebuilt while near
  function swap(old, fresh) {
    // the new card takes the place, the hidden/shown state and the part you were on
    const part = +old.dataset.slide || 0;
    fresh.dataset.key = old.dataset.key;
    fresh.__k = old.__k;
    fresh.inert = old.inert;
    const h = old.getAttribute("aria-hidden");
    if (h !== null) fresh.setAttribute("aria-hidden", h);
    fresh.classList.toggle("far", old.classList.contains("far"));
    if (old.classList.contains("zoomed")) fresh.classList.add("zoomed");
    old.replaceWith(fresh);
    const t = part && fresh.querySelector(".slides");
    if (t) t.scrollLeft = part * t.clientWidth;
  }
  function dress(i, force) {
    // cards near the one in view are drawn, far ones are emptied, the three nearest are fitted
    const cards = [...live.track.children],
      at = new Map(feed().order.map((o) => [o.u, o]));
    cards.forEach((c, j) => {
      if (c === live.end) return;
      const far = Math.abs(j - i);
      if (far <= NEAR) {
        const o = at.get(c.dataset.key);
        if (!c.__full || c.__sig !== sigOf(c.__k, o)) {
          const n = draw(c.__k, c.dataset.key);
          if (n) {
            n.__full = true;
            n.__sig = sigOf(c.__k, o);
            swap(c, n);
          }
        }
      } else if (far > UNLOAD && c.__full) {
        const s = shell({ u: c.dataset.key, k: c.__k });
        swap(c, s);
        s.classList.remove("zoomed");
      }
    });
    const now = [...live.track.children];
    now.forEach((c, j) => {
      if (c !== live.end) c.classList.toggle("far", Math.abs(j - i) > 2);
    }); // not laid out or painted at all (content-visibility)
    fitCards(live.track, [i - 1, i, i + 1].map((j) => now[j]).filter(Boolean), force, now[i]);
    [i - 1, i, i + 1].forEach((j) => {
      if (now[j] && now[j].__fit) now[j].__fit();
    });
    player.near(now[i + 1]);
    player.near(now[i - 1]); // the neighbours' picture is ready before you get there
  }
  const atEnd = () => live.pager.index() >= live.track.children.length - 1 - AHEAD;
  function current() {
    // another card is in view
    const i = live.pager.index(),
      c = live.track.children[i];
    if (!c) return;
    if (live.key !== c.dataset.key) closeRate();
    if (c !== live.end) {
      feed().at = c.dataset.key;
      save();
    }
    if (live.key !== c.dataset.key || live.card !== c) {
      live.key = c.dataset.key;
      live.card = c;
      if (live.shown()) player.enter(c === live.end ? null : c);
    }
    paint();
    hint();
    syncPart();
    if (atEnd()) topUp();
  }

  // Makes the track match the list. Cards that stay are never taken out of the page: moving a playing video or a YouTube frame would restart it.
  function sync(to = null) {
    const { track, end, pager } = live,
      order = feed().order.filter((o) => known.has(o.k)),
      was = track.children[pager.index()],
      i0 = pager.index();
    if (order.length !== feed().order.length) {
      feed().order = order;
      save();
    }
    const want = new Set(order.map((o) => o.u)),
      have = new Map();
    [...track.children].forEach((c) => {
      if (c === end) return;
      if (want.has(c.dataset.key)) have.set(c.dataset.key, c);
      else c.remove();
    });
    let ref = track.firstChild;
    for (const o of order) {
      const c = have.get(o.u);
      if (c) {
        ref = c.nextSibling;
      } else track.insertBefore(shell(o), ref);
    }
    const kids = [...track.children],
      stay = was === end ? have.size : was && was.isConnected ? kids.indexOf(was) : i0; // on the end card: the first new card takes its place under you
    pager.sync(to === null ? stay : to);
    dress(pager.index());
    current();
  }
  function setTail(text, busy) {
    tail = text;
    if (!live) return;
    live.end.classList.toggle("loading", busy);
    live.note.textContent = text;
    live.retry.hidden = busy;
    live.skel.hidden = !busy;
  }

  // ---- Pull down at the first card, or push on past the last one
  const say = (text, busy = false, ms = 0) => {
    if (!live) return;
    clearTimeout(sayT);
    live.pull.textContent = text;
    live.pull.hidden = !text;
    live.pull.classList.toggle("busy", busy);
    if (ms) sayT = setTimeout(() => say(""), ms);
  };
  async function refresh() {
    say("Refreshing\u2026", true);
    if (refreshing) return;
    refreshing = true;
    const mine = kind,
      started = performance.now();
    let text = "Could not refresh. Check the connection and try again.";
    try {
      if (filling) await filling;
      await Promise.race([newMedia(true), wait(5000)]);
      const r = await supply(lately(feed()), BLOCK);
      await wait(Math.max(0, 700 - (performance.now() - started))); // long enough to be seen
      for (let i = 0; live && live.pager.touching() && i < 25; i++) await wait(200); // let the finger finish
      if (live && mine === kind && r.keys.length) {
        const c = live.track.children[live.pager.index()],
          stay = c && +c.dataset.slide > 0 ? feed().order.find((o) => o.u === c.dataset.key) : null; // a card stays only if you are on its second part or later
        if (!stay) player.stop();
        replaced(S, kind, [...r.recalls, ...r.keys], stay);
        failedAt = 0;
        save();
        live.pager.unlock();
        sync(0);
        live.pager.release();
        say(`${r.keys.length} card${r.keys.length === 1 ? "" : "s"} loaded`, false, 2500);
        return;
      }
      text = r.text;
    } catch {
      /* the message says so */
    } finally {
      refreshing = false;
    }
    if (mine !== kind) {
      if (live) {
        say("");
        live.pager.release();
      }
      return;
    } // another filter was chosen meanwhile
    say(text, false, 2500);
    await wait(2000);
    if (live && !refreshing) live.pager.release();
  }

  // ---- Nothing on a card says that two quick taps zoom: a small pill says it for a moment, each time Learn opens (zoom in) and each time you zoom in (how to get out).
  // Taps on YouTube's player are its own and nothing of ours lies on it: there the two taps count beside the player, and the words stand under it.
  let told = false,
    pill = null,
    pillT = 0,
    outT = 0;
  const unhint = () => {
    clearTimeout(pillT);
    clearTimeout(outT);
    if (pill) pill.remove();
    pill = null;
    if (live) live.said.textContent = "";
  };
  function show(c, words, drawing, spoken, ms) {
    unhint();
    const tube = c.matches(".tube"),
      box = (!tube && c.querySelector(".mstage, .slides > .slide:not(.mabout)")) || c;
    pill = el("span", tube ? "zoomhint under" : "zoomhint");
    pill.setAttribute("aria-hidden", "true");
    pill.append(icon(drawing), el("span", null, words)); // taps go through it to the card
    box.append(pill);
    live.said.textContent = spoken;
    pillT = setTimeout(unhint, ms); // with a screen reader two taps mean "press", so it is told about the buttons instead
  }
  const twice = (c, way) =>
    c.matches(".m-video.tall:not(.tube)")
      ? `The Zoom ${way === "out" ? "out " : ""}button ${way === "out" ? "leaves" : "opens"} the bigger view`
      : `Double-tap ${c.matches(".tube, .m-video") ? "outside the video " : ""}to zoom ${way}`; // on your own video two taps skip
  function hint() {
    const c = live.card;
    if (pill && !c.contains(pill)) unhint();
    if (told || zoomed() || !c || c === live.end || !live.shown()) return;
    if (document.documentElement.hasAttribute("data-intro")) {
      clearTimeout(pillT);
      pillT = setTimeout(() => {
        if (live && live.card) hint();
      }, 500);
      return;
    } // the opening still covers the page
    told = true;
    show(c, twice(c, "in"), "zoom", "The Zoom button opens a bigger view", 2500);
  }
  function outHint() {
    const c = live && live.card;
    if (
      !c ||
      c === live.end ||
      !zoomed() ||
      !live.shown() ||
      (c.matches(".m-video:not(.tube)") && matchMedia("(orientation: landscape) and (pointer: coarse)").matches) ||
      page.classList.contains("turned")
    )
      return;
    show(c, twice(c, "out"), "zoomout", "The Zoom out button leaves the bigger view", 2000);
  }

  // ---- Two states: normal, and zoomed (larger, without the tabs). Cards, swipes and refreshing are the same in both. Two quick taps, the button in the filter, Escape and the phone's Back leave it.
  const page = document.documentElement,
    zoomed = () => page.classList.contains("reading");
  let leaving = false,
    again = false; // a step back is on its way; Videos or Photos was tapped before it arrived
  function setZoom(on) {
    if (on === zoomed()) return;
    unhint();
    if (on) outT = setTimeout(outHint, 350); // once the cards are fitted to the bigger view
    closeRate();
    page.classList.toggle("reading", on);
    nameZoom();
    const c = live && live.card;
    if (c && c.__wake) c.__wake();
    if (on && c && !c.classList.contains("mpost")) {
      c.classList.add("zoomed");
      setTimeout(() => c.classList.remove("zoomed"), 300);
    }
    window.dispatchEvent(new Event("resize")); // the cards are measured and fitted again
  }
  const nameZoom = () => {
    if (!live) return;
    const t = zoomed() ? "Zoom out" : "Zoom: a bigger view without the tabs";
    live.zoomer.setAttribute("aria-label", t);
    live.zoomer.title = t;
  };
  const opened = () => {
    showRate(OPENED);
  }; // Learn came on screen
  function zoomIn(auto = false) {
    if (zoomed() || !live) return;
    history[history.state && history.state.sheet ? "replaceState" : "pushState"]({ reading: 1, auto }, "");
    setZoom(true);
  } /* pulled-up words: their step becomes the zoom's */
  // one step back at a time: a second tap must not leave Learn
  function zoomOut() {
    if (!zoomed() || leaving) return;
    if (history.state && history.state.reading) {
      leaving = true;
      keep = !!history.state.part;
      history.go(history.state.sheet || history.state.part ? -2 : -1);
    } else setZoom(false);
  } // the step back does the closing, so Back and the button can never disagree
  const zoomFlip = () => (zoomed() ? zoomOut() : zoomIn());
  // A card's second page is a step of its own: Back returns to the card, not out of Learn.
  let backing = false,
    keep = false; // our own step back is on its way; zooming out must keep the page you are on
  const partNow = () => {
    const t = live && live.card && live.card.querySelector(".slides");
    return t && t.clientWidth ? Math.round(t.scrollLeft / t.clientWidth) : 0;
  };
  function syncPart() {
    if (backing || !live || !live.box.isConnected) return;
    const on = partNow() > 0,
      s = history.state;
    if (on && !(s && s.part))
      history[s && s.sheet ? "replaceState" : "pushState"]({ ...s, sheet: undefined, part: 1 }, "");
    else if (!on && s && s.part) {
      backing = true;
      history.back();
    }
  }
  addEventListener("popstate", (e) => {
    const ours = backing;
    backing = false;
    if (keep) {
      keep = false;
      if (partNow() > 0) history.pushState({ ...e.state, part: 1 }, "");
      return;
    }
    if (ours || (e.state && e.state.part) || !live || !live.box.isConnected || !partNow()) return;
    live.card.querySelector(".slides").scrollTo({ left: 0, behavior: "auto" });
  });
  addEventListener("popstate", (e) => {
    leaving = false;
    setZoom(!!(e.state && e.state.reading) && !!live && live.box.isConnected);
    if (again) {
      again = false;
      zoomIn(true);
    }
  });
  addEventListener("keydown", (e) => {
    if (e.key === "Escape" && zoomed() && !document.querySelector("dialog[open]")) zoomOut();
  });
  if (history.state && history.state.reading) history.replaceState(null, ""); // the app was closed while zoomed
  const banner = document.getElementById("banner");
  if (banner && window.ResizeObserver)
    new ResizeObserver(() => {
      document.body.style.setProperty("--ban", `${banner.offsetHeight}px`);
      if (live && live.box.isConnected) dress(live.pager.index(), true);
    }).observe(banner); // the offline line sits under the filter: the cards start below it
  let wideWas = false;
  function paint() {
    // the filter and the tabs take the colours of the card in view
    if (!live) return;
    const c = live.card,
      m = c && c.classList.contains("mpost") && !(+c.dataset.slide > 0),
      look = !m ? "text" : c.classList.contains("tube") ? "tube" : c.classList.contains("m-photo") ? "photo" : "video";
    if (document.body.dataset.card !== look) document.body.dataset.card = look;
    // A wide YouTube video: held sideways, the tabs and the filter leave (media.css), so the cards are measured again.
    const wide = look === "tube" && c.classList.contains("yt-wide");
    if (document.body.classList.toggle("widetube", wide) !== wideWas) {
      wideWas = wide;
      if (matchMedia("(orientation: landscape) and (max-height: 500px)").matches)
        requestAnimationFrame(() => window.dispatchEvent(new Event("resize")));
    }
    live.mute.hidden =
      (look !== "video" && look !== "tube") || (c.classList.contains("asks") && !(+c.dataset.slide > 0));
    /* one sound button at a time: Unmute on the card while muted */ live.mute.classList.toggle(
      "calm",
      player.resting(),
    );
    live.chips.classList.toggle("calm", player.resting());
    const off = player.sound.muted();
    if (live.mute.dataset.off !== String(off)) {
      live.mute.dataset.off = String(off);
      live.mute.replaceChildren(icon(off ? "muted" : "sound"));
      live.mute.setAttribute("aria-label", off ? "Turn sound on" : "Mute");
      live.mute.title = off ? "Turn sound on" : "Mute";
    }
  }

  // ---- The page
  function head() {
    live.count.textContent = live.v.done ? `${live.v.done} done` : "";
    live.count.title = "Cards done today";
    if (doneSeen !== null && live.v.done > doneSeen && live.v.done % 10 === 0 && window.NeedfulTheme)
      window.NeedfulTheme.milestone(); // every tenth card of the day
    doneSeen = live.v.done;
    [...live.chips.children].forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.kind === kind)));
  }
  async function update(now = false) {
    // after a sync or an answer: only what changed. Never under a finger, in the second after a swipe, or behind an open sheet.
    if (!live) return;
    if (live.pager.touching() || (!now && live.pager.busy()) || rating() || document.querySelector("dialog[open]")) {
      clearTimeout(later);
      later = setTimeout(update, 600);
      return;
    }
    const v = await data();
    if (!live) return;
    live.v = v;
    head();
    const cur = live.track.children[live.pager.index()];
    recallsNow(cur && cur !== live.end ? cur.dataset.key : null);
    sync();
    newMedia();
  }
  function recallsNow(here) {
    // answered recalls leave once you moved on; ones that came due (or arrived with a sync) join
    const f = feed(),
      open = recallKeys(live.v);
    f.order = f.order.filter((o) => !o.k.startsWith("r:") || open.includes(o.k) || o.u === here);
    if (addRecalls(S, kind, open)) save();
  }
  function setKind(k) {
    if (k === kind) return;
    player.stop();
    kind = k;
    showRate(OPENED);
    try {
      localStorage.setItem("needful.learnkind", k);
    } catch {
      /* not remembered */
    }
    failedAt = 0;
    live.pager.drop();
    live.pager.release();
    say("");
    fill();
    head();
  }
  // Videos and Photos open in the bigger view; Mix and Articles leave it again only if it was opened this way. The button and Back leave it as always.
  function pickKind(k) {
    const want = k === "videos" ? "video" : k === "photos" ? "photo" : null;
    setKind(k);
    again = leaving && media.some((m) => m.kind === want);
    if (want) {
      if (!leaving && media.some((m) => m.kind === want)) zoomIn(true);
    } else if (zoomed() && history.state && history.state.auto) zoomOut();
  }
  function fill() {
    // the track of this filter, on the card it was left on
    const f = feed();
    live.key = live.card = null;
    [...live.track.children].forEach((c) => {
      if (c !== live.end) c.remove();
    });
    f.order = f.order.filter((o) => known.has(o.k));
    if (!f.order.some((o) => o.u === f.at)) f.at = null;
    recallsNow(null); // in a new feed what you learned earlier comes first
    sync(
      Math.max(
        0,
        f.order.findIndex((o) => o.u === f.at),
      ),
    );
  }

  async function build(out) {
    const v = await data();
    if (!feed().order.length) await Promise.race([topUp(true), wait(400)]); // usually ready before the page is even shown
    const track = el("div", "track feed"),
      pager = el("div", "pager"),
      bar = el("div", "feedbar"),
      chips = el("div", "mchips"),
      count = el("p", "hint"),
      pull = el("div", "pull");
    track.dataset.view = "pager";
    chips.setAttribute("role", "group");
    chips.setAttribute("aria-label", "What to show");
    KINDS.forEach(([k, name]) => {
      const b = el("button", "alt mchip", name);
      b.type = "button";
      b.addEventListener("click", () => pickKind(k));
      b.dataset.kind = k;
      chips.append(b);
    });
    const zoomer = el("button", "alt mb fb-zoom"),
      mute = el("button", "alt mb fb-mute");
    zoomer.type = mute.type = "button";
    zoomer.append(icon("zoom"), icon("zoomout"));
    zoomer.addEventListener("click", zoomFlip);
    mute.hidden = true;
    mute.addEventListener("click", () => player.sound.toggle());
    bar.append(chips, count, mute, zoomer);
    track.addEventListener(
      "scroll",
      (e) => {
        setTimeout(paint);
        if (e.target.classList && e.target.classList.contains("slides")) syncPart();
      },
      { capture: true, passive: true },
    ); // on its second part (source and summary) a media card is an ordinary page
    gestures(pager, {
      twice: () => zoomFlip(),
      not: "button, a, input, label, summary, dialog, .options, .rate, .mpost, .feedend",
    }); // two quick taps on an article go in and out of the bigger view; controls keep their own job, pictures have their own (media.js)
    pull.setAttribute("role", "status");
    pull.hidden = true;
    const end = el("div", "feedend"),
      skel = el("div", "skel"),
      note = el("p", "hint"),
      retry = btn(
        "Try again",
        () => {
          newMedia(true);
          return topUp(true);
        },
        "alt",
      );
    end.dataset.key = "end"; // only seen when nothing is left to show, or while a slow load runs
    skel.setAttribute("aria-hidden", "true");
    for (let i = 0; i < 4; i++) skel.append(el("span"));
    note.setAttribute("aria-live", "polite");
    end.append(skel, note, retry);
    track.append(end);
    const said = el("p", "sr-only"),
      nav = el("div", "pager-nav"),
      go = (d) => () => pager.__pager && pager.__pager.go(d); // a tap alternative to swiping: appears only when focused (screen readers, switch and keyboard users)
    nav.append(btn("Refresh cards", refresh), btn("Previous card", go(-1)), btn("Next card", go(1)));
    said.setAttribute("role", "status");
    pager.append(pull, track);
    out.append(el("h1", "sr-only", "Learn"), bar, nav, said, pager);
    out.dataset.sig = "learn";
    // In the bigger view a sideways swipe goes through the card's parts first, then on to the next filter; it stops at Mix and at Photos and never changes tab.
    let from = null,
      nameT = 0;
    const tag = el("p", "filtername");
    tag.setAttribute("role", "status");
    pager.append(tag);
    const named = (name) => {
      tag.textContent = name;
      tag.classList.add("show");
      clearTimeout(nameT);
      nameT = setTimeout(() => tag.classList.remove("show"), 1200);
    }; // where the swipe landed, for a moment
    const partsOf = () => live && live.card && live.card.querySelector(".slides");
    pager.addEventListener(
      "touchstart",
      (e) => {
        const t = e.touches[0],
          el2 = e.target.closest ? e.target : null,
          parts = partsOf();
        from =
          zoomed() && e.touches.length === 1 && !(el2 && el2.closest("input, textarea, select, dialog, .rate, .mgrip"))
            ? { x: t.clientX, y: t.clientY, on: canScroll(parts, 1), back: canScroll(parts, -1) }
            : null;
      },
      { passive: true },
    );
    pager.addEventListener(
      "touchmove",
      (e) => {
        if (e.touches.length > 1) from = null;
      },
      { passive: true },
    );
    pager.addEventListener(
      "touchcancel",
      () => {
        from = null;
      },
      { passive: true },
    );
    pager.addEventListener(
      "touchend",
      (e) => {
        const g = from;
        from = null;
        if (!g || !zoomed()) return;
        const t = e.changedTouches[0],
          dx = t.clientX - g.x,
          dy = t.clientY - g.y;
        if (Math.abs(dx) < 60 || Math.abs(dx) < Math.abs(dy) * 1.5) return;
        const dir = dx < 0 ? 1 : -1;
        if (dir > 0 ? g.on : g.back) return; // there was another part that way: the card turned to it
        const next = KINDS[KINDS.findIndex(([k]) => k === kind) + dir];
        if (next) {
          setKind(next[0]);
          named(next[1]);
        }
      },
      { passive: true },
    );
    out.swipe = (dir) => {
      // a sideways swipe on an article's title turns its parts too, as on the text; only when there is no further part does it change the page
      if (zoomed()) return true;
      const c = live && live.card,
        t = c && !c.matches(".mpost") && c.querySelector(".slides");
      if (!t || !canScroll(t, dir)) return false;
      t.scrollTo({
        left: (Math.round(t.scrollLeft / t.clientWidth) + dir) * t.clientWidth,
        behavior:
          matchMedia("(prefers-reduced-motion: reduce)").matches ||
          (window.NeedfulTheme && window.NeedfulTheme.getOpt("motion") === "reduce")
            ? "auto"
            : "smooth",
      });
      return true;
    };
    out.mount = () => {
      // on screen now: only then can cards be measured
      if (live) live.pager.destroy(); // the old pager's window listener goes with it
      told = false;
      mixed.clear();
      live = {
        bar,
        zoomer,
        mute,
        said,
        track,
        end,
        pull,
        note,
        retry,
        skel,
        chips,
        count,
        v,
        key: null,
        card: null,
        shown: () => pager.isConnected && !document.hidden,
      };
      bar.addEventListener("click", (e) => {
        const c = live && live.card;
        if (!e.target.closest("button") && c && c.__wake) c.__wake();
      }); // a touch on the empty bar brings the card's words and buttons back
      live.pager = createPager(pager, track, {
        also: [bar],
        onMoving: (on) => bar.classList.toggle("moving", on),
        onChange: (i) => {
          dress(i);
          current();
        },
        onResize: () => {
          if (live && live.track === track && pager.isConnected) dress(live.pager.index());
        },
        onPull: refresh,
        onPastEnd: () => topUp(true),
        onLeave: () => say(""),
        onPullMove: (px, ready) => say(px && ready ? "Release to refresh" : ""),
        onGesture: (g) => plog.note(store, "learn swipe", `${g.from}>${g.to} ${g.ms}ms ${g.speed.toFixed(1)}px/ms`),
      });
      live.box = pager;
      nameZoom();
      opened();
      setTail(tail, !!filling);
      fill();
      head();
      newMedia();
      if (document.fonts && document.fonts.status !== "loaded" && document.fonts.ready)
        document.fonts.ready.then(() => {
          if (live && live.track === track && pager.isConnected) dress(live.pager.index(), true);
        }); // the font arrives late on a cold start
    };
    out.restore = () => {
      if (!live || live.track !== track) return;
      live.pager.release();
      say("");
      live.key = live.card = null;
      told = false;
      mixed.clear();
      nameZoom();
      opened();
      [...track.children].forEach((c) => {
        const t = +c.dataset.slide > 0 && c.querySelector(".slides");
        if (t) t.scrollLeft = +c.dataset.slide * t.clientWidth;
      }); // a page taken off the screen forgets how far its parts were scrolled
      dress(live.pager.index());
      current();
    }; // shown again from the cache: the card you left, playing again if that is allowed
  }
  return {
    build,
    update,
    refit: () => {
      if (live) dress(live.pager.index());
    },
    mounted: () => !!live && live.box.isConnected,
    unzoom: () => setZoom(false),
    leave: () => {
      closeRate();
      unhint();
      player.stop();
      if (live) live.pager.drop();
    },
    covered: () => player.covered(),
    hidden: () => {
      player.hidden();
      if (S) {
        clearTimeout(saver);
        store.set("lfeed", S);
      }
    },
    online: () => {
      failedAt = 0;
      mediaAt = 0;
      if (live) update();
    },
    top: () => {
      if (live) {
        live.pager.set(0);
        dress(0);
        current();
      }
    },
  };
}
