"""What the laptop pushes for the phone: encrypted JSON snapshots. The phone reads them offline and runs Do from the first one.
Each is pushed only when it changed. Last 14 days of journals by default."""

import hashlib
import json
import random
from datetime import timedelta

from needful.content import learn, recall
from needful.do import adapter
from needful.journal import fuse, store
from needful import blocklist, connections
from needful.needs import calc, weekview
from needful.profile import phone

JOURNAL_DAYS = 14
TIMELINE_DAYS = 8


def _episodes(conn, day: str, areas: dict) -> list[dict]:
    return [
        {
            "start": r["start"],
            "end": r["end"],
            "activity": blocklist.scrub(r["activity"]),
            "area": (areas.get(r["area"]) or {}).get("label") or r["area"],
            "minutes": r["minutes"],
            "source": r["source"],
            "status": r["status"],
        }
        for r in conn.execute(
            f"SELECT start, end, activity, area, minutes, source, status FROM episode WHERE date=? "
            f"AND status IN {calc.COUNTED} ORDER BY COALESCE(start, '99'), id",
            (day,),
        )
    ]


def _timeline(conn, day, areas: dict) -> dict | None:
    t = fuse.timeline(conn, day)
    row = lambda e: {
        "start": e["start"],
        "end": e["end"],
        "activity": e["activity"],
        "minutes": e["minutes"],
        "source": e["source"],
        "status": e["status"],
        "area": (areas.get(e["area"]) or {}).get("label") or e["area"],
    }
    placed, unplaced = [row(e) for e in t["placed"]], [row(e) for e in t["unplaced"]]
    return {"date": day.isoformat(), "placed": placed, "unplaced": unplaced} if placed or unplaced else None


LEARN_BUDGET = 40_000  # bytes of plain JSON: the Worker refuses a record over 64 KB after encryption and base64 (about x1.35 larger)


def _drop_one(posts: list) -> None:
    """Queue cards go first (the last one), then done or skipped cards (the phone only needs their count), then the newest not-yet-read card."""
    last_reserve = next((j for j in range(len(posts) - 1, -1, -1) if posts[j].get("reserve")), None)
    posts.pop(
        last_reserve
        if last_reserve is not None
        else next((j for j, p in enumerate(posts) if p.get("state") in ("done", "skipped")), len(posts) - 1)
    )


def fit_learn(snap: dict, budget: int = LEARN_BUDGET) -> dict:
    """Trims one Learn snapshot under `budget` bytes (the last resort of split_learn). `total` and `done` stay the real counts;
    `trimmed` says how many cards were left out."""
    size = lambda: len(json.dumps(snap, separators=(",", ":")).encode("utf-8"))  # noqa: E731
    posts, cut = snap["posts"], 0
    while posts and size() > budget:
        _drop_one(posts)
        cut += 1
    snap["trimmed"] = cut
    return snap


CHUNK_BYTES = (
    36_000  # plain JSON per record (a record over 64 KB after encryption and base64, about x1.35 larger, is refused)
)
MAX_CHUNKS = 8


def _bytes(obj) -> int:
    return len(json.dumps(obj, separators=(",", ":")).encode("utf-8"))


def _chunks(head: dict, posts: list) -> list[list]:
    """Greedy, in post order, never splitting a post. The first chunk shares its record with the header (its size counts)."""
    out, room = [[]], CHUNK_BYTES - _bytes({**head, "posts": []})
    for p in posts:
        n = _bytes(p) + 1
        if out[-1] and n > room:
            out.append([])
            room = CHUNK_BYTES - _bytes({"date": head["date"], "posts": []})
        out[-1].append(p)
        room -= n
    return out


def split_learn(snap: dict) -> dict[str, dict]:
    """One Learn snapshot -> the records to push: `snap-learn` (header + first chunk of cards, `chunks` = how many records) and
    `snap-learn-1`.. (date + the next cards). `reserve` = how many of the cards are prepared-but-hidden (they come last). The phone reads the header's `chunks` and joins the posts in order. If more than
    MAX_CHUNKS records would be needed, cards are trimmed (see _drop_one) and `trimmed` counts the ones left out."""
    posts, cut = list(snap["posts"]), 0
    head = {k: v for k, v in snap.items() if k != "posts"}
    while len(parts := _chunks({**head, "chunks": MAX_CHUNKS, "trimmed": cut}, posts)) > MAX_CHUNKS:
        _drop_one(posts)
        cut += 1
    out = {
        "snap-learn": {
            **head,
            "trimmed": cut,
            "chunks": len(parts),
            "reserve": sum(1 for p in posts if p.get("reserve")),
            "posts": parts[0],
        }
    }
    for i, part in enumerate(parts[1:], 1):
        out[f"snap-learn-{i}"] = {"date": snap["date"], "posts": part}
    return out


RECALL_LIMIT, RECALL_AHEAD = 5, 3  # recalls in the snapshot: at most 5, due within 3 days


def learn_snapshot(ctx: dict, today) -> dict:
    """Learn cards for the phone: those dated the day before, today and the day after (a phone whose day differs by one still sees what it
    revealed), then the queue. Public content only. Questions carry their answer and explanation so the phone can mark an
    answer at once with no connection. Nothing in it depends on the clock or on chance within a day (the draw is seeded by the day),
    so an unchanged day pushes nothing."""
    conn, cfg, areas = ctx["conn"], ctx["cfg"], ctx["areas"]
    learn.ensure_today(conn, today, ctx["now"], areas, cfg)
    posts = learn.posts(
        conn,
        today,
        (cfg.get("tiers") or {}).get("primary") or [],
        rng=random.Random(today.isoformat()),
        tiers=cfg.get("tiers"),
        with_reserve=True,
        spread=1,
    )
    for p in posts:
        for sl in p["slides"]:
            q = sl.get("question") if sl.get("type") == "quiz" else None
            if q:
                row = conn.execute("SELECT correct, explanation FROM quiz_question WHERE id=?", (q["id"],)).fetchone()
                q["correct"], q["explanation"] = row["correct"], row["explanation"] or ""
    due = recall.due(
        conn, today, RECALL_LIMIT, random.Random("recall:" + today.isoformat()), RECALL_AHEAD
    )  # small; each has its due date, the phone shows only the ones due by its own day
    row = conn.execute(
        "SELECT value FROM app_kv WHERE name='last_more'"
    ).fetchone()  # {"added": n, "at": iso}, written when "Load more" ran
    try:
        more = json.loads(row["value"]) if row else None
    except ValueError:
        more = None
    more = (
        {"added": int(more["added"]), "at": str(more["at"])}
        if isinstance(more, dict) and isinstance(more.get("added"), int) and "at" in more
        else None
    )
    shown = [
        p for p in posts if not p.get("reserve") and p["date"] == today.isoformat()
    ]  # done and total: the laptop's day, not the queue or the days either side
    return {
        "date": today.isoformat(),
        "done": sum(1 for p in shown if p["state"] in ("done", "skipped")),
        "total": len(shown),
        "trimmed": 0,
        "chunks": 1,
        "more": more,
        "reserve": sum(1 for p in posts if p.get("reserve")),
        "batch_size": int((cfg.get("fetch") or {}).get("batch_size", 10)),
        "recalls": due,
        "posts": posts,
    }


def build(ctx: dict) -> dict[str, dict]:
    conn, cfg, areas, now = ctx["conn"], ctx["cfg"], ctx["areas"], ctx["now"]
    today = store.journal_day(now, ctx["hour"])
    out = {"snap-do": {"inputs": adapter.build_inputs(conn, today, areas, cfg), "cfg": cfg.get("do") or {}}}
    n = int((cfg.get("sync") or {}).get("journal_days", JOURNAL_DAYS))
    for back in range(n):
        d = (today - timedelta(days=back)).isoformat()
        j = conn.execute("SELECT text, saved_at, extracted_at FROM journal WHERE date=?", (d,)).fetchone()
        if j:
            out[f"snap-journal-{d}"] = {
                "date": d,
                "text": j["text"],
                "saved_at": j["saved_at"],
                "extracted_at": j["extracted_at"],
                "episodes": _episodes(conn, d, areas),
            }
    out["snap-week"] = weekview.context(conn, today, areas, cfg)
    for back in range(TIMELINE_DAYS):
        t = _timeline(conn, today - timedelta(days=back), areas)
        if t:
            out[f"snap-timeline-{t['date']}"] = t
    out["snap-profile"] = phone.snapshot(conn)
    out.update(split_learn(learn_snapshot(ctx, today)))
    chk = conn.execute("SELECT value, at FROM app_kv WHERE name='last_check'").fetchone()
    if chk:
        out["snap-check"] = {"at": chk["at"], **json.loads(chk["value"])}
    out["snap-status"] = {
        "laptop_seen": now.isoformat(timespec="seconds"),
        "today": today.isoformat(),
        "jobs": [
            {"name": r["name"], "last_success": r["last_success"], "failed": bool(r["last_error"])}
            for r in conn.execute("SELECT name, last_success, last_error FROM job_state ORDER BY name")
        ],
        "limits": {
            "max_chars": int((cfg.get("journal") or {}).get("max_chars", 6000)),
            "max_words": int((cfg.get("journal") or {}).get("max_words", 1000)),
        },
        "commands_done": conn.execute("SELECT COUNT(*) FROM command_log WHERE status='done'").fetchone()[0],
        "library_items": conn.execute("SELECT COUNT(*) FROM item WHERE type='digest'").fetchone()[0],
    }
    links = connections.collect(
        cfg, conn, now, snapshot=True
    )  # which link of the chain is broken: the phone shows it on Status
    out["snap-status"]["links"], out["snap-status"]["where"] = links, connections.where(links)
    from needful import (
        mymodel,
        privacy,
        review,
    )  # the More pages: review queue, privacy ledger (counts and hosts only), my model

    out["snap-review"] = review.snapshot(conn, today, areas)
    out["snap-privacy"] = privacy.snapshot(conn, now.date())  # calendar days: a push at 01:00 belongs to that date
    out["snap-model"] = mymodel.summary(conn, cfg, areas)
    return out


def changed(conn, snaps: dict[str, dict]) -> dict[str, dict]:
    """Only the snapshots whose content differs from what was last pushed."""
    out = {}
    for sid, payload in snaps.items():
        sha = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        row = conn.execute("SELECT sha FROM snapshot_state WHERE id=?", (sid,)).fetchone()
        if not row or row["sha"] != sha:
            out[sid] = payload
    return out


def mark_pushed(conn, snaps: dict[str, dict], now) -> None:
    for sid, payload in snaps.items():
        sha = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        conn.execute(
            "INSERT INTO snapshot_state(id, sha, at) VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET sha=excluded.sha, at=excluded.at",
            (sid, sha, now.isoformat(timespec="seconds")),
        )
    conn.commit()
