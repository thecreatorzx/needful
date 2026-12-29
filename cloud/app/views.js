// What each screen shows, as plain data (no DOM), so it can be tested. Do runs HERE from the laptop's last snapshot.
import { planDay } from "./do.js";

export const MESSAGES = {
  finish_setup: "Add a weekly target for one area and one routine time, then Do can suggest actions.",
  low_mood: "Take it easy today. Nothing is needed. If the last days have been heavy, talk to someone you trust.",
  not_enough_data: "Not enough journaled days yet. Do needs at least 4 of the last 7 days.",
  on_track: "You are on track. Nothing needed today.",
  no_free_moment: "No free moment in your routine today (quiet hours cover your anchors).",
};

export const fin = (c) => c && ["done", "failed", "rejected"].includes(c.state); // a command that has an answer
export function journalDay(now = new Date(), startHour = 4) {
  // a day runs 04:00 to 04:00 local time
  const d = new Date(now.getTime() - startHour * 3600000);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

// answers: [{key, answer, date}] given on the phone since the snapshot; the laptop applies the same rule when it catches up.
export function localHidden(answers, today) {
  const t = Date.parse(today),
    out = [];
  for (const a of answers || []) {
    const age = (t - Date.parse(a.date)) / 86400000;
    if (
      (["done", "not_now"].includes(a.answer) && a.date === today) ||
      (a.answer === "not_relevant" && age >= 0 && age <= 7)
    )
      out.push(a.key);
  }
  return out;
}

// Which of the last 7 complete days have no journal entry. Do needs `min_days` journaled days among them, so this says how many are
// still missing and offers the newest empty days to write (dates as YYYY-MM-DD, newest first).
export function journalGap(inp, today, window = 7) {
  const have = new Set(((inp.mood && inp.mood.days) || []).map((d) => d.date));
  const days = [];
  for (let i = 1; i <= window; i++) {
    const d = new Date(Date.parse(today + "T12:00:00Z") - i * 86400000);
    days.push(d.toISOString().slice(0, 10));
  }
  const missing = days.filter((d) => !have.has(d)),
    min = (inp.needs && inp.needs.min_days) || 4,
    got = window - missing.length;
  return {
    have: got,
    need: min,
    enough: got >= min,
    missing: missing.slice(0, 4),
    yesterday: days[0],
    yesterdayMissing: !have.has(days[0]),
  };
}

export function doView({ snap, answers, now }) {
  if (!snap)
    return {
      state: "waiting",
      message: "Waiting for the laptop's first update. Open Needful on the laptop with the cloud switched on.",
    };
  const today = journalDay(now),
    inp = snap.payload.inputs;
  const plan = planDay(
    { ...inp, today, hidden: [...(inp.hidden || []), ...localHidden(answers, today)] },
    snap.payload.cfg,
  );
  const labels = Object.fromEntries(Object.entries(inp.areas || {}).map(([k, a]) => [k, a.label]));
  return {
    state: plan.state,
    message: MESSAGES[plan.message] || "",
    plan,
    labels,
    updated_at: snap.updated_at,
    gap: journalGap(inp, today),
    actions: plan.actions.map((a) => ({
      ...a,
      title: a.kind === "commitment" ? a.text : labels[a.area] || a.area,
      why:
        a.kind === "commitment"
          ? a.why.overdue
            ? `overdue, was due ${a.why.due}`
            : `due ${a.why.due}`
          : `${a.why.gap_hours} h behind your target${a.why.days_since != null ? `, last logged ${a.why.days_since} days ago` : ""}`,
    })),
  };
}

export function ago(ms, now = Date.now()) {
  const m = Math.round((now - ms) / 60000);
  return m < 1
    ? "just now"
    : m < 60
      ? `${m} min ago`
      : m < 2880
        ? `${Math.round(m / 60)} h ago`
        : `${Math.round(m / 1440)} days ago`;
}

export function journalView({ day, local, snap, commands, limits }) {
  const text = local ? local.text : snap ? snap.payload.text : "";
  const last = (commands || []).filter((c) => c.type === "journal.submit" && c.args.date === day)[0];
  const status = !last
    ? snap && snap.payload.extracted_at
      ? "Analysed"
      : ""
    : last.state === "done"
      ? "Analysed"
      : last.state === "failed"
        ? "Failed, can retry"
        : last.state === "rejected"
          ? `Not accepted (${last.code})`
          : last.state === "sent"
            ? "Waiting for the laptop to analyse it"
            : "Saved on this phone, waiting to send";
  const busy = !!last && ["queued", "sent"].includes(last.state) && last.args.text === text; // this exact text is already on its way
  return {
    day,
    text,
    status,
    busy,
    retry: !!last && last.state === "failed",
    episodes: snap ? snap.payload.episodes : [],
    limits: limits || { max_chars: 6000, max_words: 1000 },
  };
}

export function tooLong(text, limits) {
  const t = text.replace(/\r\n/g, "\n").trim(),
    words = t ? t.split(/\s+/).length : 0;
  return t.length > limits.max_chars || words > limits.max_words
    ? `Too long: ${words} words (limit ${limits.max_words}), ${t.length} characters (limit ${limits.max_chars}).`
    : "";
}

// The laptop's last system check, as pushed in snap-check: the verdict and only the rows that need a look.
export function checkView(snap) {
  if (!snap) return null;
  const p = snap.payload;
  return {
    summary: p.summary,
    at: p.at,
    problems: (p.rows || [])
      .filter((r) => ["FAIL", "WARN"].includes(r[0]))
      .slice(0, 12)
      .map((r) => `${r[0]} ${r[1]}: ${r[2]}`),
  };
}

// The chain phone - cloud - laptop - Syncthing, one row each, so a break is seen on the phone and not searched for in logs.
// The laptop sends its own view in snap-status (links, where) with every sync; the two links only the phone can see are added here.
export const LAPTOP_FRESH_MS = 10 * 60000; // the laptop syncs every 2 to 5 minutes while its app runs (a long import can hold it back about 2 more): 10 covers a healthy laptop
export function connectionsView({ status, lastResult, now }) {
  const rows = [];
  const age = status ? now - Date.parse(status.payload.laptop_seen) : null;
  const laptopOnline = age !== null && age <= LAPTOP_FRESH_MS;
  if (!lastResult) rows.push({ name: "This phone to cloud", state: "unknown", text: "not synced yet", fix: "" });
  else if (lastResult.ok)
    rows.push({ name: "This phone to cloud", state: "ok", text: `synced ${ago(lastResult.at, now)}`, fix: "" });
  else
    rows.push({
      name: "This phone to cloud",
      state: "bad",
      fix:
        lastResult.reason === "offline"
          ? "Check this phone's internet."
          : lastResult.reason === "bad_token"
            ? "Set up again on Status."
            : "Try Sync now again.",
      text: `${lastResult.reason === "offline" ? "no internet" : lastResult.reason === "bad_token" ? "token refused" : "error (" + lastResult.reason + ")"} ${ago(lastResult.at, now)}`,
    });
  if (!status)
    rows.push({
      name: "Laptop",
      state: "unknown",
      text: "has not sent an update yet",
      fix: "Open Needful on the laptop with the cloud switched on.",
    });
  else
    rows.push({
      name: "Laptop",
      state: laptopOnline ? "ok" : "bad",
      text: laptopOnline
        ? `connected (seen ${ago(Date.parse(status.payload.laptop_seen), now)})`
        : `NOT CONNECTED, last seen ${ago(Date.parse(status.payload.laptop_seen), now)}`,
      fix: laptopOnline
        ? ""
        : "Either the laptop is off, asleep or Needful is not running, or it cannot reach the cloud: open Status on the laptop. What you do here is kept and goes to it when it is back.",
    });
  const theirs = status && Array.isArray(status.payload.links) ? status.payload.links : [];
  theirs.forEach((l) =>
    rows.push({
      name: l.name,
      state: laptopOnline ? l.state : "unknown",
      text: laptopOnline
        ? l.text
        : `${l.text} (laptop's view from ${ago(Date.parse(status.payload.laptop_seen), now)})`,
      fix: laptopOnline ? l.fix : "",
    }),
  );
  const firstBad = rows.find((r, i) => i < 2 && r.state === "bad");
  const where = firstBad
    ? `${firstBad.name}: ${firstBad.text}.`
    : (status && status.payload.where) || "No connection information from the laptop yet.";
  return { rows, where, laptopOnline, laptopAgeMs: age };
}

export function statusView({ status, commands, lastSync, now }) {
  const open = (commands || []).filter((c) => c.type !== "phone.log" && ["queued", "sent"].includes(c.state)).length; // the log upload is housekeeping
  return {
    laptop: status
      ? `Laptop last seen ${ago(Date.parse(status.payload.laptop_seen), now)}`
      : "The laptop has not sent an update yet",
    synced: lastSync ? `This phone last synced ${ago(lastSync, now)}` : "Not synced yet",
    waiting: open,
    jobs: status ? status.payload.jobs : [],
    library: status ? status.payload.library_items : 0,
  };
}

export const MAX_CHUNKS = 8; // the laptop writes at most this many Learn records (snap-learn, snap-learn-1 .. snap-learn-7)
const dayNo = (d) => Date.parse(`${d}T00:00:00Z`) / 86400000;

export const questionOf = (post) => ((post.slides || []).find((s) => s.type === "quiz") || {}).question || null;
// ---- Learn: the laptop's snapshot of today's cards, with this phone's own answers laid over it (so the gate that opens the next card
// works with the laptop off). `local` is {pick_id: {state, helped}} saved on this phone.
export function learnView({ snap, local, today, recalled, extra, revealed, direct }) {
  if (!snap)
    return {
      state: "waiting",
      message: "Waiting for the laptop's first update. Open Needful on the laptop with the cloud switched on.",
    };
  const p = snap.payload,
    loc = local || {};
  // The header holds the first cards; snap-learn-1 .. snap-learn-{chunks-1} (`extra`, index 0 = chunk 1) hold the rest. A chunk of another day, or one not synced yet, adds nothing.
  const want = Math.min(Math.max(Number.isInteger(p.chunks) ? p.chunks : 1, 1), MAX_CHUNKS);
  let all = [...p.posts],
    loading = false;
  for (let k = 1; k < want; k++) {
    const c = extra && extra[k - 1];
    if (c && c.payload && c.payload.date === p.date && Array.isArray(c.payload.posts))
      all = all.concat(c.payload.posts);
    else loading = true;
  }
  // The phone trusts its own date strictly. A normal card counts only when its date (the header's date when it has none) is the phone's today; when the laptop's header is
  // from another day (even one day), its cards are ignored and only the ranked queue (reserve cards, revealed by this phone) and cards dated today are shown.
  // A card this phone revealed itself (`lrev.ids`) is never hidden because of its date.
  const queueMode = p.date !== today;
  const mine = new Set(revealed && revealed.date === today && Array.isArray(revealed.ids) ? revealed.ids : []);
  all = all.filter((x) => x.reserve === true || mine.has(x.pick_id) || (x.date || p.date) === today);
  const shown = (revealed && revealed.date === today ? Number(revealed.through) : 0) || 0; // reserve cards this phone revealed itself, for the phone's own day
  // Cards this phone picked straight from the library (`direct`): once the laptop's snapshot lists the same url, the laptop's card is the one shown, with this phone's answers laid over it.
  const dd = direct && direct.date === today && Array.isArray(direct.posts) ? direct.posts : [],
    byUrl = new Map(dd.map((d) => [d.url, d])),
    adopted = [];
  const snapUrls = new Set(all.map((x) => x.url));
  const posts = all.map((post) => {
    const d = byUrl.get(post.url);
    if (d)
      adopted.push({
        url: d.url,
        pick_id: post.pick_id,
        state: d.state,
        helped: d.helped || null,
        ...(d.state === "done" ? { quiz: questionOf(d) } : {}),
      });
    const l = d
      ? {
          ...(d.state !== "open" ? { state: d.state } : {}),
          ...(d.state === "done" ? { quiz: questionOf(d) } : {}),
          ...(d.helped ? { helped: d.helped } : {}),
          ...(loc[post.pick_id] || {}),
        }
      : loc[post.pick_id];
    if (!l) return post;
    const state = l.state || post.state;
    return {
      ...post,
      state,
      helped: l.helped || post.helped,
      slides: post.slides.map((s) =>
        s.type === "quiz" && state !== "open" ? { ...s, question: s.question || l.quiz || null, answered: true } : s,
      ),
    }; // the question stays: the card asks it again when it comes round again (the laptop leaves it out once answered, so this phone keeps its own copy)
  });
  const queued = (x) => x.reserve === true && !(x.pick_id <= shown) && !mine.has(x.pick_id) && !byUrl.has(x.url); // not revealed yet; a card this phone already showed (as a random one) is not queued
  const hidden = posts.filter((x) => queued(x)); // prepared by the laptop, not revealed yet (the laptop may have revealed them since: then reserve is gone)
  const shownDirect = dd.filter((d) => !snapUrls.has(d.url));
  const own = posts.filter((x) => !queued(x));
  const visible = own.concat(shownDirect);
  const gone = recalled || {}; // recall ids this phone already answered: hidden even before the laptop has processed them
  const recalls = (Array.isArray(p.recalls) ? p.recalls : [])
    .filter((r) => r && !gone[r.recall_id] && (!r.due || r.due <= today)) // due up to 3 days ahead: not before its day on this phone
    .map((r, i) => [r, i])
    .sort((a, b) => (a[0].due || "").localeCompare(b[0].due || "") || a[1] - b[1])
    .map((x) => x[0]);
  return {
    state: visible.length || hidden.length ? "ok" : "empty",
    adopted,
    seenUrls: [...snapUrls],
    mode: queueMode ? "queue" : "day",
    today,
    batch: Number.isInteger(p.batch_size) && p.batch_size > 0 ? p.batch_size : 10,
    posts: visible,
    hidden,
    recalls,
    total: visible.length,
    done:
      visible.filter((x) => ["done", "skipped"].includes(x.state)).length + (dd.length ? Number(direct.gone) || 0 : 0),
    stale: null,
    date: p.date,
    updated_at: snap.updated_at,
    loading,
  };
}

export const MORE_ASKED = "No more cards are ready. New ones are prepared when the laptop next syncs."; // the laptop's queue and the library had nothing

// Every learn.more carries the day and (once anything was revealed that day) the highest pick revealed, so a newer command can safely replace an older one.
async function moreArgs(store, date) {
  const r = await store.get("lrev");
  return r && r.date === date && r.through ? { through: Number(r.through), date } : { date };
}

// The next articles for the feed (lib/stream.js asks for them; nobody presses a button). Reserve cards from the laptop first: the next batch is revealed NOW (no network;
// `lrev` = {date, through} on this phone) and learn.more {through} is queued. Fewer than a batch: filled up at random from the cloud library.
// Returns {revealed: n, text}.
export async function loadMore(store, queue, view, net = null) {
  const size = view.batch || 10,
    batch = (view.hidden || []).slice(0, size);
  if (batch.length) {
    const through = Math.max(...batch.map((x) => x.pick_id));
    const prev = (await store.get("lrev")) || {},
      same = prev.date === view.today;
    const top = Math.max(through, same ? Number(prev.through) || 0 : 0); // `through` only grows: every learn.more carries the highest pick revealed so far
    await store.set("lrev", {
      date: view.today,
      through: top,
      ids: [...new Set([...(same && Array.isArray(prev.ids) ? prev.ids : []), ...batch.map((x) => x.pick_id)])],
    });
    await queue("learn.more", { through: top, date: view.today });
  }
  let r = null;
  if (batch.length < size && net && net.get)
    r = await directCards(store, net.get, {
      today: view.today,
      skip: view.seenUrls,
      primary: net.primary,
      rng: net.rng,
      queue,
      n: size - batch.length,
    });
  const total = batch.length + (r ? r.added.length : 0);
  if (total)
    return {
      revealed: total,
      through: batch.length ? Math.max(...batch.map((x) => x.pick_id)) : null,
      ...(batch.length ? {} : { direct: true }),
      text: `Showing ${total} more card${total === 1 ? "" : "s"}`,
    };
  if (r && r.error) {
    await queue("learn.more", await moreArgs(store, view.today));
    return { revealed: 0, through: null, text: DIRECT_OFFLINE };
  }
  await queue("learn.more", await moreArgs(store, view.today));
  return { revealed: 0, through: null, text: MORE_ASKED };
}

// ---- Endless Learn: random cards straight from the cloud library, with the laptop off. They look like laptop posts (same slides) and carry
// direct: true, pick_id: null, direct_id: <url>. Everything shown and every answer is queued as `learn.direct` so the laptop records it.
export const DIRECT_KEEP = 300;
export const DIRECT_OFFLINE = "No more cards right now. Try again when you are online.";
const hostOf = (u) => {
  try {
    return new URL(u).hostname.toLowerCase().replace(/^www\./, "");
  } catch {
    return "";
  }
};
const onList = (u, list) => {
  const h = hostOf(u);
  return (list || []).some((d) => {
    d = String(d).toLowerCase().trim();
    return d && (h === d || h.endsWith("." + d));
  });
};
const shuffle = (a, rng) => {
  const x = [...a];
  for (let i = x.length - 1; i > 0; i--) {
    const j = Math.floor(rng() * (i + 1));
    [x[i], x[j]] = [x[j], x[i]];
  }
  return x;
};
const BADGE_RANDOM = "Picked at random from your library; not checked yet.";

// This phone's own cards ("ldirect") are changed by answers, by loading and by the laptop's update, which can overlap: one change at a time, each on the newest copy.
let directTurn = Promise.resolve();
export function changeDirect(fn) {
  const run = directTurn.then(fn);
  directTurn = run.catch(() => {});
  return run;
}

export function directPost(it, primary, rng = Math.random) {
  const slides = [];
  if (it.fact && it.fact.claim && onList(it.url, primary))
    slides.push({ type: "fact", claim: it.fact.claim, line: it.fact.line }); // a fact only from a primary source, as on the laptop
  (it.parts || []).forEach((x) => slides.push({ type: "text", title: x.title, body: x.body }));
  if (it.action) slides.push({ type: "do", line: it.action });
  const qs = (it.questions || []).filter((q) => q && Array.isArray(q.options) && q.options.length);
  if (qs.length) {
    const qi = Math.floor(rng() * qs.length),
      q = qs[qi];
    slides.push({
      type: "quiz",
      answered: false,
      question: {
        id: qi,
        qi,
        q: q.q,
        options: shuffle(
          q.options.map((text, i) => ({ i, text })),
          rng,
        ),
        correct: q.correct,
        explanation: q.explanation || "",
      },
    });
  }
  if (!slides.length) return null;
  return {
    pick_id: null,
    direct: true,
    direct_id: it.url,
    slot: 0,
    slot_label: "Random pick",
    title: it.title,
    publisher: it.publisher,
    published: it.published || null,
    url: it.url,
    badge: "not_checkable",
    badge_text: BADGE_RANDOM,
    state: "open",
    helped: null,
    has_quiz: qs.length > 0,
    digest: qs.length > 0 || slides.length > 1,
    slides,
  };
}

// n random items from the library, starting at a random place, whether or not they were shown before. `skip`: links not to take (today's laptop
// cards); items picked earlier today are not picked again here either (the feed repeats those itself when nothing else is left). `get(path)` is the Worker call. Never throws.
export async function directCards(
  store,
  get,
  { today, skip = [], primary = [], n = 10, rng = Math.random, queue } = {},
) {
  try {
    const st = await get("/v1/library/stats");
    if (!st.ok) return { added: [], error: "offline" };
    const approved = Number((await st.json()).approved) || 0,
      no = new Set(skip),
      since = Math.floor(rng() * (Math.max(0, approved - 30) + 1));
    const now = await store.get("ldirect"),
      mine = new Set((now && now.date === today ? now.posts : []).map((d) => d.url));
    const byLink = new Map();
    let at = since,
      wrapped = since === 0;
    for (let k = 0; k < 8 && byLink.size < n; k++) {
      // reads on (and wraps to the start once) while a page had too few usable items
      const r = await get(`/v1/library/approved?since=${at}&limit=40`);
      if (!r.ok) {
        if (k) break;
        throw new Error("page");
      }
      const j = await r.json();
      for (const it of j.items || [])
        if (it && typeof it.url === "string" && !no.has(it.url) && !mine.has(it.url)) byLink.set(it.url, it);
      if (j.more && j.cursor > at) at = j.cursor;
      else if (!wrapped) {
        at = 0;
        wrapped = true;
      } else break;
    }
    const picked = shuffle([...byLink.values()], rng)
      .map((it) => directPost(it, primary, rng))
      .filter(Boolean)
      .slice(0, n);
    const added = !picked.length
      ? []
      : await changeDirect(async () => {
          const cur = await store.get("ldirect"),
            same = !!cur && cur.date === today,
            todays = same ? cur.posts : [],
            add = picked.filter((x) => !todays.some((d) => d.url === x.url)); // read again: you may have answered a card while the pages were loading
          const all = [...todays, ...add],
            old = all.slice(0, Math.max(0, all.length - DIRECT_KEEP)); // a very long day: the oldest cards leave this phone's memory, only their count stays
          await store.set("ldirect", {
            date: today,
            posts: all.slice(old.length),
            gone: ((same && cur.gone) || 0) + old.filter((d) => d.state !== "open").length,
          });
          return add;
        });
    if (!added.length) return { added: [], error: null };
    if (queue) for (const x of added) await queue("learn.direct", { url: x.url, date: today, action: "shown" }); // the laptop keeps a record of everything shown
    return { added, error: null };
  } catch {
    return { added: [], error: "offline" };
  }
}

// An answer on a direct card: update the stored card at once and queue ONE learn.direct. quiz: value = chosen option index (original), q = its question.
// A question answered before is only marked again: the first answer is the one that counts, so nothing is sent.
export async function directAction(store, queue, today, post, action, value, q) {
  let again = action === "quiz" && post.state === "done";
  await changeDirect(async () => {
    const cur = (await store.get("ldirect")) || { date: today, posts: [] };
    if (action === "quiz" && cur.posts.some((d) => d.url === post.url && d.state === "done")) again = true;
    if (again) return;
    const posts = cur.posts.map((d) => {
      if (d.url !== post.url) return d;
      if (action === "feedback") return { ...d, helped: value };
      return {
        ...d,
        state: action === "quiz" ? "done" : value,
        slides: d.slides.map((s) => (s.type === "quiz" ? { ...s, answered: true } : s)),
      };
    });
    await store.set("ldirect", { ...cur, posts });
  });
  const args = { url: post.url, date: today, action };
  if (action === "quiz") Object.assign(args, { qi: q.qi, qtext: q.q, chosen: Number(value) });
  else if (action === "feedback") args.answer = value;
  else args.state = value;
  if (!again) await queue("learn.direct", args);
  return action === "quiz" ? { correct: Number(value) === q.correct, explanation: q.explanation || "" } : { ok: true };
}

// Answering a "Recall from earlier" card: remember it on this phone, then queue ONE command. A second tap on the same recall does nothing.
// `store` holds {recall_id: true} under "lrecall"; `queue(type, args)` is the outbox. Returns false when it was already answered.
export async function answerRecall(store, queue, item, question, chosen) {
  const done = (await store.get("lrecall")) || {};
  if (done[item.recall_id]) return false;
  await store.set("lrecall", { ...done, [item.recall_id]: true });
  await queue("learn.recall", {
    recall_id: Number(item.recall_id),
    question_id: Number(question.id),
    chosen: Number(chosen),
  });
  return true;
}

// ---- Week (read-only here): the same numbers as the laptop page, from its snapshot.
const hours = (m) => (m / 60).toFixed(1);
export function weekView(snap) {
  if (!snap)
    return {
      state: "waiting",
      message: "Waiting for the laptop's first update. Open Needful on the laptop with the cloud switched on.",
    };
  const w = snap.payload,
    n = w.n,
    led = w.led,
    names = { invest: "Invest", maintain: "Maintain", rest: "Rest", drain: "Drain (what you flagged)" };
  const rows = Object.values(n.rows).map((r) => ({
    label: r.label,
    done: hours(r.actual),
    target: r.target_scaled == null ? "no target set" : hours(r.target_scaled),
    gap: r.gap == null ? "-" : hours(r.gap),
    share: r.gap == null ? "-" : `${Math.round(r.weight * 100)}%`,
  }));
  const hide = (k) => k === "drain" && led.hide_drain;
  const classes = Object.entries(names).map(([k, name]) => ({
    name,
    days: led.covered_days.map((d) => (hide(k) ? "-" : hours(led.by_day[d][k]))),
    week: hide(k) ? "-" : hours(led.by_class[k]),
  }));
  const meaning = Object.keys(w.areas)
    .filter((k) => k !== "other" && ["short_run", "long_run", "better_3m"].some((f) => w.vals[`area.${k}.${f}`]))
    .map((k) => ({
      label: w.areas[k].label,
      hours: led.by_area[k] ? hours(led.by_area[k]) : null,
      this_week: w.vals[`area.${k}.short_run`] || "",
      in_a_year: w.vals[`area.${k}.long_run`] || "",
      in_3_months: w.vals[`area.${k}.better_3m`] || "",
    }));
  const drain =
    led.by_class.drain > 0
      ? (led.drain_cost || []).map(
          (c) =>
            `${hours(led.by_class.drain)} h flagged as drain equals ${Math.round(c.share * 100)}% of your target for ${c.label} over these days.`,
        )
      : [];
  const label = (k) => (w.areas[k] ? w.areas[k].label : k);
  const behind = Object.values(n.rows)
    .filter((r) => r.gap != null && r.gap > 0)
    .sort((a, b) => b.gap - a.gap); // the one-line reading of the table below
  const summary = !n.enough
    ? ""
    : behind.length
      ? `Behind your targets: ${behind
          .slice(0, 3)
          .map((r) => `${r.label} ${hours(r.gap)} h`)
          .join(", ")}.`
      : "You are on track with every target this week.";
  const bars = Object.values(n.rows)
    .filter((r) => r.target_scaled != null && r.target_scaled > 0)
    .map((r) => {
      // same rules as the laptop Week bars
      const gh = r.gap == null ? 0 : r.gap / 60;
      return {
        label: r.label,
        done: r.actual / 60,
        target: r.target_scaled / 60,
        cls: !n.enough ? "bar-early" : gh >= 0.05 ? "bar-behind" : "bar-ok",
        note: !n.enough
          ? "too early to judge"
          : gh >= 0.05
            ? `behind by ${gh.toFixed(1)} h`
            : gh <= -0.05
              ? `on target, ahead by ${(-gh).toFixed(1)} h`
              : "on target",
      };
    });
  return {
    state: "ok",
    summary,
    bars,
    title: `Week ending ${n.days[n.days.length - 1]}`,
    updated_at: snap.updated_at,
    coverage:
      `${n.coverage_days} of ${n.window_days} days have a journal.` +
      (n.enough
        ? ""
        : ` Not enough data yet: at least ${n.min_days} journaled days are needed before gaps are shown. Missing days are not counted as zero.`),
    rows,
    ledger: {
      note:
        `Counted from ${led.covered_days.length} journaled day(s) of ${led.window_days}; tracker on for ${led.tracker_days}.` +
        (led.unrecorded_days.length
          ? ` Not recorded: ${led.unrecorded_days.length} day(s) without a journal. That time is not counted as anything.`
          : ""),
      days: led.covered_days.map((d) => d.slice(5)),
      classes,
    },
    meaning,
    drain,
    today: Object.entries(n.today).map(([a, m]) => `${label(a)} ${Math.round(m)} min`),
    frustrations: w.frustrations.map((f) => `${label(f.area)}: ${f.c} episodes felt bad (${Math.round(f.m)} min)`),
    commitments: [
      ["Overdue", w.commitments.overdue],
      ["Due in the next 14 days", w.commitments.upcoming],
      ["No due date", w.commitments.undated],
    ]
      .filter(([, l]) => l.length)
      .map(([title, l]) => ({ title, items: l.map((c) => c.text + (c.due_date ? ` (due ${c.due_date})` : "")) })),
    waiting_area: w.todo.length,
    week: w.week,
    rate: (w.rate_areas || []).map((k) => ({
      id: k,
      label: w.areas[k] ? w.areas[k].label : k,
      rating: (w.rated || {})[k] || 0,
    })),
    todo: (w.todo || []).map((e) => ({
      id: e.id,
      text: `${e.date} ${e.activity || "(no text)"} (${Math.round(e.minutes || 0)} min)`,
    })),
    areaOptions: (w.rate_areas || []).map((k) => ({ id: k, label: w.areas[k] ? w.areas[k].label : k })),
  };
}

// ---- Timeline: one snapshot per day that has episodes; the phone lists those days.
export function timelineDays(keys) {
  return keys
    .map((k) => k.replace(/^snap:snap-timeline-/, ""))
    .sort()
    .reverse();
}
export function timelineView(snap, day) {
  if (!snap) return { state: "none", message: day ? `Nothing was placed for ${day}.` : "No days from the laptop yet." };
  const t = snap.payload,
    row = (e) => ({
      time: e.start ? e.start.slice(11, 16) + (e.end ? "\u2013" + e.end.slice(11, 16) : "") : "",
      activity: e.activity || "",
      area: e.area || "",
      minutes: e.minutes == null ? "?" : String(Math.round(e.minutes)),
      source: e.source,
      status: e.status,
    });
  return {
    state: "ok",
    day: t.date,
    placed: t.placed.map(row),
    unplaced: t.unplaced.map(row),
    updated_at: snap.updated_at,
  };
}

// A table for a narrow screen: one row per record, the first column as its title, the other columns as "name: value" pairs that wrap. Nothing scrolls sideways.
export function listRows(head, rows, el) {
  const box = el("div", "fgroup trows");
  rows.forEach((r) => {
    const row = el("div", "fcell trow");
    row.append(el("strong", "trow-title", String(r[0])));
    const rest = el("p", "trow-rest");
    r.slice(1).forEach((c, i) => {
      const pair = el("span", "trow-pair");
      pair.append(el("span", "trow-key", head[i + 1] + " "), document.createTextNode(String(c)));
      rest.append(pair);
    });
    row.append(rest);
    box.append(row);
  });
  return box;
}

// The report under "Sync now": every part of the sync with what happened to it. `cloud` = the result of the phone-cloud exchange ({ok, sent, got, reason} or null),
// `conns` = connectionsView(...), `data` / `check` = the states of the two commands sent along ({state, code} or null), `checkView` = the laptop's answer or null.
// Each row: {name, state: ok | bad | wait, text}. A part that did not finish says why and what it needs.
export function syncReportRows({ cloud, conns, data, check, checkSummary, checkProblems = 0 }) {
  const rows = [];
  rows.push(
    !cloud
      ? { name: "Phone and cloud", state: "wait", text: "a sync was already running; press again in a moment" }
      : cloud.ok
        ? { name: "Phone and cloud", state: "ok", text: `sent ${cloud.sent || 0}, received ${cloud.got || 0}` }
        : {
            name: "Phone and cloud",
            state: "bad",
            text:
              { offline: "this phone has no internet", bad_token: "the token was refused" }[cloud.reason] ||
              "the cloud could not be reached",
          },
  );
  const lap = conns.rows.find((x) => x.name === "Laptop");
  const online = lap && lap.state === "ok";
  rows.push(
    online
      ? { name: "Laptop", state: "ok", text: lap.text }
      : { name: "Laptop", state: "bad", text: lap ? lap.text : "no update yet" },
  );
  const file = conns.rows.find((x) => x.name === "Phone data file");
  const part = (name, c, okText) =>
    !c
      ? { name, state: "wait", text: "not asked (the cloud exchange failed)" }
      : c.state === "done"
        ? { name, state: "ok", text: okText }
        : fin(c)
          ? {
              name,
              state: "bad",
              text:
                c.state === "rejected"
                  ? `the laptop did not accept it${c.code ? " (" + c.code + ")" : ""}`
                  : "the laptop reported an error",
            }
          : {
              name,
              state: "wait",
              text: online
                ? "waiting for the laptop's answer"
                : "queued; the laptop is not connected, so it runs when it is back",
            };
  rows.push(
    part(
      "Phone app-time data",
      data,
      `the laptop is importing the newest phone file${file ? " (" + file.name + ": " + file.text + ")" : ""}`,
    ),
  );
  const sys = part("System check", check, checkSummary || "done");
  rows.push(
    sys.state === "ok" && checkProblems ? { ...sys, state: "warn", text: `${sys.text}. See System check below.` } : sys,
  );
  return rows;
}
