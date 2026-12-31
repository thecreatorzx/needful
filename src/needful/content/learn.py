"""The Learn page's batch: about 10 cards, a fixed mix of three slots, logged in `pick`; feedback goes in `outcome`.
Slot 1: near a gap in your week. Slot 2: from your own areas. Slot 3: outside your areas (exploration, the part
that keeps the feed from shrinking to what you already do). Nothing here is checked or written by a model yet."""

import json
import random
from datetime import date, datetime, timedelta

from . import claims, digest, quiz, rank, trust

SLOT_LABEL = {1: "Near a gap in your week", 2: "From your own areas", 3: "Outside your areas", 4: "Worth another look"}
QUOTA = {1: 4, 2: 3, 3: 3}
ANSWERS = ("helped", "meh", "no")
BADGE_TEXT = {
    "supported": "A cited source says the same.",
    "contradicted": "A cited source was read and does not say this.",
    "primary": "From the source itself.",
    "not_checkable": "Not checked against a second source.",
}


def _marks(statuses) -> str:
    return ",".join("?" * len(statuses))


def _candidates(conn, today: date, max_age_days: int, hide_contradicted: bool = True) -> list:
    since = (today - timedelta(days=max_age_days)).isoformat()
    # hard gate: a card needs a publisher and a link; items already shown are never offered again; an item whose cited source was read
    # and does not say it (a claim in BAD, none in GOOD) starts no new batch
    bad = (
        f"AND NOT (EXISTS (SELECT 1 FROM item_claim c WHERE c.item_id=i.id AND c.status IN ({_marks(claims.BAD)})) "
        f"AND NOT EXISTS (SELECT 1 FROM item_claim c WHERE c.item_id=i.id AND c.status IN ({_marks(claims.GOOD)}))) "
        if hide_contradicted
        else ""
    )
    return conn.execute(
        "SELECT i.id, i.area, i.published, s.name source, COALESCE(i.published, substr(i.fetched,1,10)) day, (d.item_id IS NOT NULL) digested "
        "FROM item i JOIN source s ON s.id=i.source_id "
        "LEFT JOIN item_digest d ON d.item_id=i.id AND d.status IN ('ok','no_quiz') "
        "WHERE i.status='new' AND TRIM(COALESCE(s.name,''))<>'' AND i.url LIKE 'http%' AND i.title<>'' "
        "AND COALESCE(i.published, substr(i.fetched,1,10)) >= ? "
        "AND i.id NOT IN (SELECT item_id FROM pick WHERE item_id IS NOT NULL) "
        + bad
        + "ORDER BY (d.item_id IS NULL), COALESCE(i.published, substr(i.fetched,1,10)) DESC, i.id DESC",
        (since, *(claims.BAD + claims.GOOD if hide_contradicted else ())),
    ).fetchall()


def quotas(conn, size: int) -> dict:
    """Places per slot for a batch of `size`: your saved shares (profile keys learn.quota.1/2/3), else 4/3/3, scaled to `size` with the
    rounding fixed so they add up to `size`; slot 3 (exploration) never gets less than 1."""
    from needful.profile import store  # not at the top: the profile package imports a lot

    shares = {}
    for s in QUOTA:
        try:
            shares[s] = max(0, int(float(store.get_value(conn, f"learn.quota.{s}", QUOTA[s]))))
        except (TypeError, ValueError):
            shares[s] = QUOTA[s]
    if not sum(shares.values()):
        shares = dict(QUOTA)
    total = sum(shares.values())
    out = {s: shares[s] * size // total for s in QUOTA}
    for s in sorted(QUOTA, key=lambda s: (-(shares[s] * size % total), s))[: size - sum(out.values())]:
        out[s] += 1  # the largest remainders get the places rounding left over
    if size > 0 and out[3] < 1:
        out[max((1, 2), key=lambda s: out[s])] -= 1
        out[3] = 1
    return out


def add_batch(
    conn,
    today: date,
    now: datetime,
    areas: dict,
    gap_areas: set,
    size: int = 10,
    max_age_days: int = 30,
    hide_contradicted: bool = True,
    prior=rank.PRIOR,
    mc_samples: int = 10000,
    rng=None,
    new_ids: list | None = None,
    reshow=(14, 3, 0.1),
) -> int:
    """Pick up to `size` unseen items with the 4/3/3 slot mix (leftovers fill from the other slots); returns how many.
    Inside a slot the order is Thompson sampling (rank.py), seeded by the day and how many picks it already has, so the same
    state gives the same batch. Each pick logs its chance of being chosen (prob) and the score parts (rank_scores).
    The ids of the new picks are appended to `new_ids` when a list is given.
    reshow = (days, max, share): round(size * share) cards (half up, only as many as are eligible) are cards that helped before
    (rank.reshow), slot 4, in priority order; they take the place of slot-3 cards, never of slot 1 or 2."""
    cards = rank.reshow(conn, today, reshow[0], reshow[1]) if reshow[2] > 0 else []
    cards = [c for c in cards if not hide_contradicted or badge_of(conn, c["id"], c["url"]) != "contradicted"]
    cards = cards[: int(size * reshow[2] + 0.5)]
    limit = size - len(cards)  # the quotas below still come from the full size: only slot 3 gives places up
    own = {k for k in areas if k != "other"}
    pools = {1: [], 2: [], 3: []}
    for r in _candidates(conn, today, max_age_days, hide_contradicted):
        a = r["area"]
        pools[1 if a in gap_areas else 2 if a in own else 3].append(r)
    seed = f"{today.isoformat()}:{conn.execute('SELECT COUNT(*) FROM pick').fetchone()[0]}"
    rng = rng or random.Random(seed)
    mc_rng = random.Random(seed + ":mc")
    state = rank.load(conn)
    ranked = {s: rank.order(state, pool[: rank.POOL_CAP], today, rng, prior) for s, pool in pools.items()}
    quota = quotas(conn, size)
    quota[3] = max(0, quota[3] - len(cards)) if cards else quota[3]
    chosen = [(s, r, sc) for s in (1, 2, 3) for r, sc in ranked[s][: quota[s]]]
    left = [(s, r, sc) for s in (1, 2, 3) for r, sc in ranked[s][quota[s] :]]
    chosen = (chosen + left[: max(0, limit - len(chosen))])[:limit]
    for s in (1, 2, 3):
        mine = [x for x in chosen if x[0] == s]
        prob = (
            rank.probabilities(state, pools[s][: rank.POOL_CAP], len(mine), today, mc_rng, mc_samples, prior)
            if mine
            else {}
        )
        for _, r, sc in mine:
            cur = conn.execute(
                "INSERT INTO pick(date, item_id, area, slot, prob, reason, rank_scores, shown_at) VALUES (?,?,?,?,?,?,?,?)",
                (
                    today.isoformat(),
                    r["id"],
                    r["area"],
                    s,
                    prob[r["id"]],
                    SLOT_LABEL[s],
                    json.dumps(sc),
                    now.isoformat(timespec="seconds"),
                ),
            )
            if new_ids is not None:
                new_ids.append(cur.lastrowid)
    for c in cards:
        cur = conn.execute(
            "INSERT INTO pick(date, item_id, area, slot, reason, rank_scores, shown_at) VALUES (?,?,?,4,?,?,?)",
            (
                today.isoformat(),
                c["id"],
                c["area"],
                SLOT_LABEL[4],
                json.dumps({"reshow": c["priority"]}),
                now.isoformat(timespec="seconds"),
            ),
        )
        if new_ids is not None:
            new_ids.append(cur.lastrowid)
    conn.commit()
    return len(chosen) + len(cards)


def gap_areas(conn, today: date, areas: dict, cfg: dict) -> set:
    from needful.needs import calc

    return {k for k, r in calc.compute(conn, today, areas, cfg)["rows"].items() if (r.get("gap") or 0) > 0}


def _batch_args(cfg: dict) -> tuple:
    fc, bc = cfg.get("fetch") or {}, cfg.get("bandit") or {}
    return (
        int(fc.get("batch_size", 10)),
        fc.get("max_item_age_days", 30),
        bool((cfg.get("learn") or {}).get("hide_contradicted", True)),
        tuple(bc.get("prior") or rank.PRIOR),
        int(bc.get("mc_samples", 10000)),
    )


def _reshow_args(cfg: dict) -> tuple:
    lc = cfg.get("learn") or {}
    return int(lc.get("reshow_days", 14)), int(lc.get("reshow_max", 3)), float(lc.get("reshow_share", 0.1))


def _reserve_ids(conn) -> list[int]:
    """The queue: ranked, prepared, hidden picks of any day, oldest first."""
    return [r[0] for r in conn.execute("SELECT pick_id FROM pick_reserve ORDER BY pick_id")]


QUEUE_DAYS = 30  # a queued card older than this (cfg learn.queue_days) was never shown: its item goes back to the pool


def drop_old_reserve(conn, today: date, days: int = QUEUE_DAYS) -> None:
    """The queue survives day changes; only picks created more than `days` ago are deleted, so stale items re-enter the pool.
    A queue pick that already has an answer, state, outcome or recall is kept as an ordinary pick, and so is the newest pick of all:
    SQLite would hand its id to the next pick, and a phone that still knows the old one could then attach an answer to the wrong card."""
    cut = (today - timedelta(days=days)).isoformat()
    top = conn.execute("SELECT MAX(id) FROM pick").fetchone()[0]
    for (i,) in conn.execute(
        "SELECT r.pick_id FROM pick_reserve r JOIN pick p ON p.id=r.pick_id WHERE p.date<? AND p.id<>?", (cut, top)
    ).fetchall():
        conn.execute("DELETE FROM pick_reserve WHERE pick_id=?", (i,))
        conn.execute(
            "DELETE FROM pick WHERE id=? AND NOT EXISTS (SELECT 1 FROM outcome WHERE pick_id=?) AND NOT EXISTS (SELECT 1 FROM learn_state WHERE pick_id=?) "
            "AND NOT EXISTS (SELECT 1 FROM quiz_answer WHERE pick_id=?) AND NOT EXISTS (SELECT 1 FROM recall WHERE pick_id=?)",
            (i,) * 5,
        )
    conn.commit()


def reserve_missing(conn, cfg: dict) -> int:
    return max(0, int((cfg.get("learn") or {}).get("reserve", 30)) - len(_reserve_ids(conn)))


def fill_reserve(conn, today: date, now: datetime, areas: dict, gaps: set, cfg: dict) -> int:
    """Keeps learn.reserve ranked cards prepared but hidden (table pick_reserve, kept in the cloud snapshot), so the phone can load
    more or start a new day with the laptop off. Makes only the missing number, in one write transaction; returns how many were added."""
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        missing = reserve_missing(conn, cfg)
        if missing < 1:
            conn.rollback()
            return 0
        ids: list = []
        _, age, hide, prior, mc = _batch_args(cfg)
        add_batch(
            conn, today, now, areas, gaps, missing, age, hide, prior, mc, new_ids=ids, reshow=_reshow_args(cfg)
        )  # commits
        conn.executemany("INSERT OR IGNORE INTO pick_reserve(pick_id) VALUES (?)", [(i,) for i in ids])
        conn.commit()
        return len(ids)
    except Exception:
        conn.rollback()
        raise


def _reveal(conn, ids: list, day: date) -> int:
    """Takes queue picks out of the queue and makes them cards of `day`."""
    for i in ids:
        conn.execute("DELETE FROM pick_reserve WHERE pick_id=?", (i,))
        conn.execute("UPDATE pick SET date=? WHERE id=?", (day.isoformat(), i))
    conn.commit()
    return len(ids)


def ensure_today(conn, today: date, now: datetime, areas: dict, cfg: dict) -> bool:
    """Makes the day's first batch if there is none (the laptop page and the phone sync both call this, so a day used only on the
    phone still gets cards): the first batch_size queue cards become today's; with an empty queue a batch is made. Then the queue is
    topped up. The check and the insert happen in one write transaction, so two callers never make two batches."""
    drop_old_reserve(conn, today, int((cfg.get("learn") or {}).get("queue_days", QUEUE_DAYS)))
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    made = False
    try:
        if todays(conn, today):
            conn.rollback()
        else:
            size, age, hide, prior, mc = _batch_args(cfg)
            queued = _reserve_ids(conn)[:size]
            if queued:
                _reveal(conn, queued, today)
            else:
                add_batch(
                    conn,
                    today,
                    now,
                    areas,
                    gap_areas(conn, today, areas, cfg),
                    size,
                    age,
                    hide,
                    prior,
                    mc,
                    reshow=_reshow_args(cfg),
                )
            made = True
    except Exception:
        conn.rollback()
        raise
    if reserve_missing(conn, cfg):
        fill_reserve(conn, today, now, areas, gap_areas(conn, today, areas, cfg), cfg)
    return made


def more(
    conn,
    today: date,
    now: datetime,
    areas: dict,
    gaps: set,
    cfg: dict,
    through: int | None = None,
    day: str | None = None,
) -> int:
    """ "Load more": shows queue cards (the next batch_size in id order, or every queue card up to id `through`) as cards of `day`
    (a YYYY-MM-DD string, default today), then refills the queue. With no `through` and an empty queue it makes a new batch. A repeated
    `through` shows nothing new. Returns how many cards were added and remembers it in app_kv 'last_more' for the phone."""
    size, age, hide, prior, mc = _batch_args(cfg)
    d = date.fromisoformat(day) if day else today
    ids = [i for i in _reserve_ids(conn) if through is None or i <= through]
    ids = ids[:size] if through is None else ids
    if ids:
        n = _reveal(conn, ids, d)
    elif through is None:
        n = add_batch(conn, d, now, areas, gaps, size, age, hide, prior, mc, reshow=_reshow_args(cfg))
    else:
        n = 0
    fill_reserve(conn, today, now, areas, gaps, cfg)
    if n:
        stamp = now.isoformat(timespec="seconds")
        conn.execute(
            "INSERT INTO app_kv(name, value, at) VALUES ('last_more', ?, ?) ON CONFLICT(name) DO UPDATE SET value=excluded.value, at=excluded.at",
            (json.dumps({"added": n, "at": stamp}), stamp),
        )
        conn.commit()
    return n


RESERVE = "p.id IN (SELECT pick_id FROM pick_reserve)"  # prepared cards nobody has revealed yet


def _where(with_reserve: bool) -> str:
    """Cards dated from ? to ?; with the queue too (cards of any day that nobody has revealed yet)."""
    return f"(p.date BETWEEN ? AND ? OR {RESERVE})" if with_reserve else f"p.date BETWEEN ? AND ? AND NOT {RESERVE}"


def _span(today: date, spread: int) -> tuple:
    return (today - timedelta(days=spread)).isoformat(), (today + timedelta(days=spread)).isoformat()


def todays(conn, today: date, with_reserve: bool = False) -> list:
    return conn.execute(
        "SELECT p.id pick_id, p.slot, p.reason, i.title, i.url, i.published, i.summary, s.name publisher, "
        "(SELECT helped FROM outcome o WHERE o.pick_id=p.id ORDER BY o.id DESC LIMIT 1) helped "
        "FROM pick p JOIN item i ON i.id=p.item_id JOIN source s ON s.id=i.source_id "
        f"WHERE {_where(with_reserve)} AND TRIM(COALESCE(s.name,''))<>'' AND i.url LIKE 'http%' ORDER BY p.id",
        _span(today, 0),
    ).fetchall()


def answer(conn, pick_id: int, helped: str, now: datetime, prior=rank.PRIOR) -> bool:
    """Records the answer (the last one wins) and moves the belief about the card's source and area: helped alpha+1, meh beta+0.5, no beta+1.
    A changed answer first takes back the old one's effect, so answering twice never counts twice."""
    row = conn.execute(
        "SELECT s.name source, i.area FROM pick p JOIN item i ON i.id=p.item_id JOIN source s ON s.id=i.source_id WHERE p.id=?",
        (pick_id,),
    ).fetchone()
    if helped not in ANSWERS or not conn.execute("SELECT 1 FROM pick WHERE id=?", (pick_id,)).fetchone():
        return False
    old = conn.execute(
        "SELECT helped FROM outcome WHERE pick_id=? AND helped IS NOT NULL ORDER BY id DESC LIMIT 1", (pick_id,)
    ).fetchone()
    conn.execute("DELETE FROM outcome WHERE pick_id=?", (pick_id,))
    conn.execute(
        "INSERT INTO outcome(pick_id, helped, helped_at) VALUES (?,?,?)",
        (pick_id, helped, now.isoformat(timespec="seconds")),
    )
    if row:
        if old:
            rank.update(conn, row["source"], row["area"], -rank.DELTA[old[0]][0], -rank.DELTA[old[0]][1], now, prior)
        rank.update(conn, row["source"], row["area"], *rank.DELTA[helped], now, prior)
    conn.commit()
    return True


_record_answer = answer  # `direct` has a parameter named answer


def _iso(day) -> str:
    return day if isinstance(day, str) else day.isoformat()


def adopt(conn, url: str, day, now: datetime) -> int | None:
    """A card the phone showed from the library: records it as a pick of `day` so its answers have a card to attach to. One pick per
    item and day (a repeat returns it). A card waiting in the queue is revealed instead (out of the queue, dated `day`). An item seen on
    an earlier day gets a new pick, slot 4; an item never shown gets slot 3. An unknown url, or an item with no digest slides, returns None."""
    d = _iso(day)
    item = conn.execute(
        "SELECT i.id, (SELECT id FROM pick WHERE item_id=i.id AND date=? ORDER BY id LIMIT 1) today_pick, "
        "(SELECT pick_id FROM pick_reserve r JOIN pick p ON p.id=r.pick_id WHERE p.item_id=i.id LIMIT 1) queued, "
        "(SELECT COUNT(*) FROM pick WHERE item_id=i.id) shown, "
        "EXISTS (SELECT 1 FROM item_slide WHERE item_id=i.id) digested FROM item i WHERE i.url=?",
        (d, url),
    ).fetchone()
    if not item:
        return None
    if item["queued"]:
        _reveal(conn, [item["queued"]], date.fromisoformat(d))
        return item["queued"]
    if item["today_pick"]:
        return item["today_pick"]
    if not item["digested"]:
        return None
    slot, why = (4, SLOT_LABEL[4]) if item["shown"] else (3, "Picked at random from the library")
    cur = conn.execute(
        "INSERT INTO pick(date, item_id, area, slot, reason, shown_at) SELECT ?, id, area, ?, ?, ? FROM item WHERE id=?",
        (d, slot, why, now.isoformat(timespec="seconds"), item["id"]),
    )
    conn.commit()
    return cur.lastrowid


def direct(
    conn, url: str, day, action: str, qi=None, chosen=None, answer=None, state=None, now=None, qtext=None
) -> str:
    """What the phone did with a random library card: 'shown' (just record it), 'quiz' (the question with text qtext, else the qi-th active one by id order),
    'feedback' or 'state'. Everything is checked before the card is adopted, so a refused call leaves nothing behind and can be retried.
    Returns 'ok', 'item_not_here' (not pulled yet: retry later), or 'bad_question', 'bad_feedback', 'bad_state', 'bad_action'."""
    row = conn.execute("SELECT id FROM item WHERE url=?", (url,)).fetchone()
    if not row:
        return "item_not_here"
    qs = conn.execute(
        "SELECT id, q FROM quiz_question WHERE item_id=? AND status='active' ORDER BY id", (row["id"],)
    ).fetchall()
    # the question: the one whose text matches qtext (the phone's list may differ from ours), else the qi-th by id
    qid = next(
        (r["id"] for r in qs if isinstance(qtext, str) and qtext.strip() and r["q"].strip() == qtext.strip()), None
    )
    if qid is None and isinstance(qi, int) and not isinstance(qi, bool) and 0 <= qi < len(qs):
        qid = qs[qi]["id"]
    if action == "quiz" and not (qid is not None and isinstance(chosen, int) and not isinstance(chosen, bool)):
        return "bad_question"
    if action == "feedback" and answer not in ANSWERS:
        return "bad_feedback"
    if action == "state" and state not in ("done", "skipped"):
        return "bad_state"
    if action not in ("shown", "quiz", "feedback", "state"):
        return "bad_action"
    pid = adopt(conn, url, day, now)
    if pid is None:
        return "item_not_here"
    ok = (
        True
        if action == "shown"
        else quiz.answer(conn, qid, pid, chosen, now) is not None
        if action == "quiz"
        else _record_answer(conn, pid, answer, now)
        if action == "feedback"
        else quiz.set_state(conn, pid, state, now)
    )
    return "ok" if ok else {"quiz": "bad_question", "feedback": "bad_feedback", "state": "bad_state"}[action]


def badge_of(conn, item_id: int, url: str, primary_domains=()) -> str:
    """contradicted > supported > primary > not_checkable. contradicted: a cited source was read and does not say it (a claim in BAD, none in GOOD);
    supported: at least one claim in GOOD and none in BAD; primary: the link's host is on the primary list."""
    st = {r[0] for r in conn.execute("SELECT status FROM item_claim WHERE item_id=?", (item_id,))}
    good, bad = bool(st & set(claims.GOOD)), bool(st & set(claims.BAD))
    return (
        "contradicted" if bad and not good else "supported" if good and not bad else digest.badge(url, primary_domains)
    )


def posts(
    conn, today: date, primary_domains=(), rng=random, tiers=None, with_reserve: bool = False, spread: int = 0
) -> list[dict]:
    """The feed contract: one JSON-able post per `pick`, each a list of typed slides. Nothing else describes the feed.
    `spread` also takes the days that many before and after `today` (a phone whose day differs by one). Slide types now: text, fact, do, quiz. A digested item has its own slides; a plain feed item is one text slide.
    badge (supported, contradicted, primary, not_checkable) says how far a card is checked; a fact slide is shown only when it is supported or primary."""
    out = []
    for r in conn.execute(
        f"SELECT p.id pick_id, p.item_id, p.slot, p.date, {RESERVE} reserve, i.title, i.url, i.published, i.summary, s.name publisher, "
        "(SELECT state FROM learn_state l WHERE l.pick_id=p.id) state, "
        "(SELECT helped FROM outcome o WHERE o.pick_id=p.id ORDER BY o.id DESC LIMIT 1) helped "
        "FROM pick p JOIN item i ON i.id=p.item_id JOIN source s ON s.id=i.source_id "
        f"WHERE {_where(with_reserve)} AND TRIM(COALESCE(s.name,''))<>'' AND i.url LIKE 'http%' ORDER BY reserve, p.id",
        _span(today, spread),
    ):
        state = r["state"] or "open"
        badge = badge_of(conn, r["item_id"], r["url"], primary_domains)
        slides, has_quiz = [], False
        for sl in conn.execute("SELECT type, payload FROM item_slide WHERE item_id=? ORDER BY idx", (r["item_id"],)):
            payload = json.loads(sl["payload"])
            if sl["type"] == "quiz":
                has_quiz = True
                q = quiz.draw(conn, r["item_id"], rng) if state == "open" else None
                slides.append({"type": "quiz", "question": q, "answered": state != "open"})
            elif sl["type"] != "fact" or badge in (
                "supported",
                "primary",
            ):  # the fact gate: an unchecked fact never reaches the card
                slides.append({"type": sl["type"], **payload})
        if not slides:  # a plain feed item: its own text, one slide
            slides = [{"type": "text", "title": r["title"], "body": r["summary"] or ""}]
        out.append(
            {
                "pick_id": r["pick_id"],
                "date": r["date"],
                "slot": r["slot"],
                "slot_label": SLOT_LABEL.get(r["slot"], ""),
                "title": r["title"],
                "publisher": r["publisher"],
                "published": r["published"],
                "url": r["url"],
                "badge": badge,
                "badge_text": BADGE_TEXT[badge],
                "trust": trust.for_item(conn, r["item_id"], r["url"], tiers or {"primary": list(primary_domains)}),
                "state": state,
                "helped": r["helped"],
                **({"reserve": True} if r["reserve"] else {}),
                "has_quiz": has_quiz,
                "digest": bool(has_quiz or len(slides) > 1),
                "slides": slides,
            }
        )
    return out
