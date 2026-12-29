// The command queue on the phone. A command is queued at once (the screen updates immediately), sent when there is a
// connection, and finished when the laptop's result arrives. States: queued, sent, done, failed, rejected.
export const newId = (now = Date.now(), rnd = Math.random) =>
  `cmd-${now}-${Math.floor(rnd() * 36 ** 6)
    .toString(36)
    .padStart(6, "0")}`;

// What makes two commands "about the same thing": a second press must replace the first, not stack up behind it.
const SAME = {
  "journal.submit": (a) => a.date,
  "do.feedback": (a) => `${a.date}|${a.action_key}`,
  "phone.log": () => "log",
  "profile.save": (a) => String(a.step),
  "appclass.set": (a) => `${a.device}|${a.app}`,
  "learn.more": (a) => `more|${a.date}`,
  "status.check": () => "check",
  "phonedata.sync": () => "pds",
  "week.rate": (a) => `${a.week}|${a.area}`,
  "episode.assign": (a) => `${a.episode_id}`,
  "learn.quiz": (a) => `${a.pick_id}`,
  "learn.feedback": (a) => `${a.pick_id}`,
  "learn.state": (a) => `${a.pick_id}`,
  "learn.recall": (a) => `${a.recall_id}`,
  "learn.direct": (a) => `${a.url}|${a.action}|${a.date}`,
};

// Actions you may press again and again (they have no arguments, so every press looks identical): a FINISHED one never blocks the next.
const REPEATABLE = new Set(["learn.more", "status.check", "phonedata.sync"]);
// More pages (more.js): the review queue and My model. A reset has no arguments, so a finished one never blocks the next; a second quota save replaces the first.
Object.assign(SAME, {
  "episode.confirm": (a) => `${a.episode_id}`,
  "episode.reject": (a) => `${a.episode_id}`,
  "model.quotas": () => "quotas",
  "model.reset": () => "reset",
});
REPEATABLE.add("model.reset");

export async function enqueue(store, type, args, now = Date.now()) {
  const same = SAME[type];
  if (same) {
    for (const c of await states(store)) {
      if (c.type !== type || same(c.args) !== same(args)) continue;
      if (c.state === "queued")
        await store.del(`out:${c.id}`); // not sent yet: the newer one replaces it
      else if (
        JSON.stringify(c.args) === JSON.stringify(args) &&
        (c.state === "sent" || (c.state === "done" && !REPEATABLE.has(type)))
      )
        return c.id; // identical and already on its way (or done and idempotent): nothing to add
    }
  }
  const id = newId(now);
  await store.set(`out:${id}`, { id, type, args, queued_at: now, sent: false });
  return id;
}

export async function pending(store) {
  // queued commands not yet pushed, oldest first
  const out = [];
  for (const k of await store.keys("out:")) {
    const c = await store.get(k);
    if (c && !c.sent) out.push(c);
  }
  return out.sort((a, b) => a.queued_at - b.queued_at || (a.id < b.id ? -1 : 1));
}

export async function markSent(store, id) {
  const c = await store.get(`out:${id}`);
  if (c) await store.set(`out:${id}`, { ...c, sent: true });
}

export async function states(store) {
  // every command with its current state, newest first
  const out = [];
  for (const k of await store.keys("out:")) {
    const c = await store.get(k),
      r = await store.get(`res:${c.id}`);
    out.push({ ...c, state: r ? r.payload.status : c.sent ? "sent" : "queued", code: r ? r.payload.code : null });
  }
  return out.sort((a, b) => b.queued_at - a.queued_at);
}

export async function prune(store, now = Date.now(), keepDays = 14) {
  // finished commands older than keepDays are dropped
  for (const c of await states(store)) {
    if (["done", "rejected"].includes(c.state) && now - c.queued_at > keepDays * 86400000) {
      await store.del(`out:${c.id}`);
      await store.del(`res:${c.id}`);
    }
  }
}

const WHY = {
  stale: "the laptop changed this meanwhile; open it again and redo it",
  bad_args: "a value was not allowed",
  unknown_app: "that app is not on the list any more",
  bad_class: "unknown choice",
  bad_area: "that area no longer exists",
  commands_off: "remote actions are switched off on the laptop",
};
// "Not accepted: <reason>" when the laptop says why; the plain state otherwise.
export const explain = (c) => label(c.state) + (c.state === "rejected" && c.code ? `: ${WHY[c.code] || c.code}` : "");
export const label = (s) =>
  ({
    queued: "Waiting to send",
    sent: "Waiting for the laptop",
    done: "Done",
    failed: "Failed, can retry",
    rejected: "Not accepted",
  })[s] || s;
