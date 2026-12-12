"""The Learn page's batch: about 10 cards, a fixed mix of three slots, logged in `pick`; feedback goes in `outcome`.
Slot 1: near a gap in your week. Slot 2: from your own areas. Slot 3: outside your areas (exploration, the part
that keeps the feed from shrinking to what you already do). Nothing here is checked or written by a model yet."""
import json
import random
from datetime import date, datetime, timedelta

from . import digest, quiz, trust

SLOT_LABEL = {1: "Near a gap in your week", 2: "From your own areas", 3: "Outside your areas"}
QUOTA = {1: 4, 2: 3, 3: 3}
ANSWERS = ("helped", "meh", "no")


def _candidates(conn, today: date, max_age_days: int) -> list:
    since = (today - timedelta(days=max_age_days)).isoformat()
    # hard gate: a card needs a publisher and a link; items already shown are never offered again
    return conn.execute(
        "SELECT i.id, i.area, i.published FROM item i JOIN source s ON s.id=i.source_id "
        "LEFT JOIN item_digest d ON d.item_id=i.id AND d.status IN ('ok','no_quiz') "
        "WHERE i.status='new' AND TRIM(COALESCE(s.name,''))<>'' AND i.url LIKE 'http%' AND i.title<>'' "
        "AND COALESCE(i.published, substr(i.fetched,1,10)) >= ? "
        "AND i.id NOT IN (SELECT item_id FROM pick WHERE item_id IS NOT NULL) "
        "ORDER BY (d.item_id IS NULL), COALESCE(i.published, substr(i.fetched,1,10)) DESC, i.id DESC", (since,)).fetchall()


def add_batch(conn, today: date, now: datetime, areas: dict, gap_areas: set, size: int = 10, max_age_days: int = 30) -> int:
    """Pick up to `size` unseen items with the 4/3/3 slot mix (leftovers fill from the other slots); returns how many."""
    own = {k for k in areas if k != "other"}
    pools = {1: [], 2: [], 3: []}
    for r in _candidates(conn, today, max_age_days):
        a = r["area"]
        pools[1 if a in gap_areas else 2 if a in own else 3].append(r)
    chosen: list[tuple[int, object]] = []
    for slot, q in QUOTA.items():
        chosen += [(slot, r) for r in pools[slot][:int(q * size / 10) or 1]]
    left = [(s, r) for s in (1, 2, 3) for r in pools[s][int(QUOTA[s] * size / 10) or 1:]]
    chosen += left[:max(0, size - len(chosen))]
    for slot, r in chosen[:size]:
        conn.execute("INSERT INTO pick(date, item_id, area, slot, reason, shown_at) VALUES (?,?,?,?,?,?)",
                     (today.isoformat(), r["id"], r["area"], slot, SLOT_LABEL[slot], now.isoformat(timespec="seconds")))
    conn.commit()
    return len(chosen[:size])


def gap_areas(conn, today: date, areas: dict, cfg: dict) -> set:
    from needful.needs import calc
    return {k for k, r in calc.compute(conn, today, areas, cfg)["rows"].items() if (r.get("gap") or 0) > 0}


def ensure_today(conn, today: date, now: datetime, areas: dict, cfg: dict) -> bool:
    """Makes the day's first batch if there is none (the laptop page and the phone sync both call this, so a day used only on the
    phone still gets cards). The check and the insert happen in one write transaction, so two callers never make two batches."""
    fc = cfg.get("fetch") or {}
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        if todays(conn, today):
            conn.rollback()
            return False
        add_batch(conn, today, now, areas, gap_areas(conn, today, areas, cfg), int(fc.get("batch_size", 10)), fc.get("max_item_age_days", 30))
        return True
    except Exception:
        conn.rollback()
        raise


def todays(conn, today: date) -> list:
    return conn.execute(
        "SELECT p.id pick_id, p.slot, p.reason, i.title, i.url, i.published, i.summary, s.name publisher, "
        "(SELECT helped FROM outcome o WHERE o.pick_id=p.id ORDER BY o.id DESC LIMIT 1) helped "
        "FROM pick p JOIN item i ON i.id=p.item_id JOIN source s ON s.id=i.source_id "
        "WHERE p.date=? AND TRIM(COALESCE(s.name,''))<>'' AND i.url LIKE 'http%' ORDER BY p.id", (today.isoformat(),)).fetchall()


def answer(conn, pick_id: int, helped: str, now: datetime) -> bool:
    if helped not in ANSWERS or not conn.execute("SELECT 1 FROM pick WHERE id=?", (pick_id,)).fetchone():
        return False
    conn.execute("DELETE FROM outcome WHERE pick_id=?", (pick_id,))  # last answer wins
    conn.execute("INSERT INTO outcome(pick_id, helped, helped_at) VALUES (?,?,?)", (pick_id, helped, now.isoformat(timespec="seconds")))
    conn.commit()
    return True


def posts(conn, today: date, primary_domains=(), rng=random, tiers=None) -> list[dict]:
    """The feed contract: one JSON-able post per `pick`, each a list of typed slides. Nothing else describes the feed.
    Slide types now: text, fact, do, quiz. A digested item has its own slides; a plain feed item is one text slide."""
    out = []
    for r in conn.execute(
            "SELECT p.id pick_id, p.item_id, p.slot, i.title, i.url, i.published, i.summary, s.name publisher, "
            "(SELECT state FROM learn_state l WHERE l.pick_id=p.id) state, "
            "(SELECT helped FROM outcome o WHERE o.pick_id=p.id ORDER BY o.id DESC LIMIT 1) helped "
            "FROM pick p JOIN item i ON i.id=p.item_id JOIN source s ON s.id=i.source_id "
            "WHERE p.date=? AND TRIM(COALESCE(s.name,''))<>'' AND i.url LIKE 'http%' ORDER BY p.id", (today.isoformat(),)):
        state = r["state"] or "open"
        slides, has_quiz = [], False
        for sl in conn.execute("SELECT type, payload FROM item_slide WHERE item_id=? ORDER BY idx", (r["item_id"],)):
            payload = json.loads(sl["payload"])
            if sl["type"] == "quiz":
                has_quiz = True
                q = quiz.draw(conn, r["item_id"], rng) if state == "open" else None
                slides.append({"type": "quiz", "question": q, "answered": state != "open"})
            else:
                slides.append({"type": sl["type"], **payload})
        if not slides:  # a plain feed item: its own text, one slide
            slides = [{"type": "text", "title": r["title"], "body": r["summary"] or ""}]
        out.append({"pick_id": r["pick_id"], "slot": r["slot"], "slot_label": SLOT_LABEL.get(r["slot"], ""),
                    "title": r["title"], "publisher": r["publisher"], "published": r["published"], "url": r["url"],
                    "badge": digest.badge(r["url"], primary_domains), "trust": trust.for_item(conn, r["item_id"], r["url"], tiers or {"primary": list(primary_domains)}),
                    "state": state, "helped": r["helped"],
                    "has_quiz": has_quiz, "digest": bool(has_quiz or len(slides) > 1), "slides": slides})
    return out
