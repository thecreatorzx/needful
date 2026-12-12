"""What the laptop pushes for the phone: encrypted JSON snapshots. The phone reads them offline and runs Do from the first one.
Each is pushed only when it changed. Last 14 days of journals by default."""
import hashlib
import json
import random
from datetime import timedelta

from needful.content import learn
from needful.do import adapter
from needful.journal import fuse, store
from needful.needs import calc, weekview

JOURNAL_DAYS = 14
TIMELINE_DAYS = 8


def _episodes(conn, day: str, areas: dict) -> list[dict]:
    return [{"start": r["start"], "end": r["end"], "activity": r["activity"], "area": (areas.get(r["area"]) or {}).get("label") or r["area"],
             "minutes": r["minutes"], "source": r["source"], "status": r["status"]}
            for r in conn.execute(f"SELECT start, end, activity, area, minutes, source, status FROM episode WHERE date=? "
                                  f"AND status IN {calc.COUNTED} ORDER BY COALESCE(start, '99'), id", (day,))]


def _timeline(conn, day, areas: dict) -> dict | None:
    t = fuse.timeline(conn, day)
    row = lambda e: {"start": e["start"], "end": e["end"], "activity": e["activity"], "minutes": e["minutes"], "source": e["source"],
                     "status": e["status"], "area": (areas.get(e["area"]) or {}).get("label") or e["area"]}
    placed, unplaced = [row(e) for e in t["placed"]], [row(e) for e in t["unplaced"]]
    return {"date": day.isoformat(), "placed": placed, "unplaced": unplaced} if placed or unplaced else None


def learn_snapshot(ctx: dict, today) -> dict:
    """Today's Learn cards for the phone. Public content only. Questions carry their answer and explanation so the phone can mark an
    answer at once with no connection. Nothing in it depends on the clock or on chance within a day (the draw is seeded by the day),
    so an unchanged day pushes nothing."""
    conn, cfg, areas = ctx["conn"], ctx["cfg"], ctx["areas"]
    learn.ensure_today(conn, today, ctx["now"], areas, cfg)
    posts = learn.posts(conn, today, (cfg.get("tiers") or {}).get("primary") or [], rng=random.Random(today.isoformat()), tiers=cfg.get("tiers"))
    for p in posts:
        for sl in p["slides"]:
            q = sl.get("question") if sl.get("type") == "quiz" else None
            if q:
                row = conn.execute("SELECT correct, explanation FROM quiz_question WHERE id=?", (q["id"],)).fetchone()
                q["correct"], q["explanation"] = row["correct"], row["explanation"] or ""
    return {"date": today.isoformat(), "posts": posts, "done": sum(1 for p in posts if p["state"] in ("done", "skipped")), "total": len(posts)}


def build(ctx: dict) -> dict[str, dict]:
    conn, cfg, areas, now = ctx["conn"], ctx["cfg"], ctx["areas"], ctx["now"]
    today = store.journal_day(now, ctx["hour"])
    out = {"snap-do": {"inputs": adapter.build_inputs(conn, today, areas, cfg), "cfg": cfg.get("do") or {}}}
    n = int((cfg.get("sync") or {}).get("journal_days", JOURNAL_DAYS))
    for back in range(n):
        d = (today - timedelta(days=back)).isoformat()
        j = conn.execute("SELECT text, saved_at, extracted_at FROM journal WHERE date=?", (d,)).fetchone()
        if j:
            out[f"snap-journal-{d}"] = {"date": d, "text": j["text"], "saved_at": j["saved_at"], "extracted_at": j["extracted_at"],
                                        "episodes": _episodes(conn, d, areas)}
    out["snap-week"] = weekview.context(conn, today, areas, cfg)
    for back in range(TIMELINE_DAYS):
        t = _timeline(conn, today - timedelta(days=back), areas)
        if t:
            out[f"snap-timeline-{t['date']}"] = t
    out["snap-learn"] = learn_snapshot(ctx, today)
    chk = conn.execute("SELECT value, at FROM app_kv WHERE name='last_check'").fetchone()
    if chk:
        out["snap-check"] = {"at": chk["at"], **json.loads(chk["value"])}
    out["snap-status"] = {
        "laptop_seen": now.isoformat(timespec="seconds"), "today": today.isoformat(),
        "jobs": [{"name": r["name"], "last_success": r["last_success"], "failed": bool(r["last_error"])}
                 for r in conn.execute("SELECT name, last_success, last_error FROM job_state ORDER BY name")],
        "limits": {"max_chars": int((cfg.get("journal") or {}).get("max_chars", 6000)), "max_words": int((cfg.get("journal") or {}).get("max_words", 1000))},
        "commands_done": conn.execute("SELECT COUNT(*) FROM command_log WHERE status='done'").fetchone()[0],
        "library_items": conn.execute("SELECT COUNT(*) FROM item WHERE type='digest'").fetchone()[0]}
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
        conn.execute("INSERT INTO snapshot_state(id, sha, at) VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET sha=excluded.sha, at=excluded.at",
                     (sid, sha, now.isoformat(timespec="seconds")))
    conn.commit()
