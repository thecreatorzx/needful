"""The review queue: episodes the analysis was not sure about (status needs_review). You confirm one (keep its area), give it an area,
or reject it (never counted). The laptop page and the phone snapshot both read `queue()`; the actions return a short code, "ok" or why not.
The caller (main.py) holds the app lock and passes the live area list."""

from datetime import date, timedelta

from needful import blocklist

DAYS = 14
PHONE_MAX = 30
TEXT_MAX = 160


def queue(conn, today: date, areas: dict, limit: int | None = None) -> list[dict]:
    """needs_review episodes of the last 14 days, newest first. Activity text is scrubbed of blocked site names and cut short."""
    since = (today - timedelta(days=DAYS)).isoformat()
    rows = conn.execute(
        "SELECT id, date, start, end, minutes, activity, area FROM episode WHERE status='needs_review' AND date>=? AND date<=? "
        "ORDER BY date DESC, COALESCE(start, ''), id LIMIT ?",
        (since, today.isoformat(), limit if limit else -1),
    ).fetchall()
    out = []
    for r in rows:
        key = r["area"]
        label = ((areas.get(key) or {}).get("label") or key) if key else None
        out.append(
            {
                "id": r["id"],
                "date": r["date"],
                "start": r["start"],
                "end": r["end"],
                "minutes": None if r["minutes"] is None else round(r["minutes"]),
                "activity": (blocklist.scrub(r["activity"] or "") or "")[:TEXT_MAX],
                "area": key,
                "area_label": label,
                "reason": "area unsure" if key else "no area",
            }
        )
    return out


def snapshot(conn, today: date, areas: dict) -> dict:
    """For the phone: at most 30 items (the rest wait on the laptop); `total` is the real count."""
    items = queue(conn, today, areas)
    return {
        "day": today.isoformat(),
        "total": len(items),
        "items": items[:PHONE_MAX],
        "areas": [{"id": k, "label": a.get("label", k)} for k, a in areas.items()],
    }


def _row(conn, episode_id: int):
    return conn.execute("SELECT status, area FROM episode WHERE id=?", (episode_id,)).fetchone()


def confirm(conn, episode_id: int, areas: dict) -> str:
    """Keeps the area it has and counts it. Needs an area (still on your list) already."""
    row = _row(conn, episode_id)
    if row is None:
        return "unknown_id"  # usually a stale screen: a re-analysis replaces episodes
    if row["status"] != "needs_review":
        return "not_needs_review"
    if not row["area"]:
        return "no_area"
    if row["area"] not in areas:
        return "bad_area"
    conn.execute(
        "UPDATE episode SET status='confirmed' WHERE id=? AND status='needs_review' AND area=?",
        (episode_id, row["area"]),
    )
    conn.commit()
    return "ok"


def assign(conn, episode_id: int, area: str, areas: dict) -> str:
    """Gives (or changes) the area and counts it."""
    if area not in areas:
        return "bad_area"
    row = _row(conn, episode_id)
    if row is None:
        return "unknown_id"
    if row["status"] != "needs_review":
        return "not_needs_review"
    conn.execute(
        "UPDATE episode SET area=?, status='confirmed' WHERE id=? AND status='needs_review'", (area, episode_id)
    )
    conn.commit()
    return "ok"


def reject(conn, episode_id: int) -> str:
    """Never counted anywhere."""
    row = _row(conn, episode_id)
    if row is None:
        return "unknown_id"
    if row["status"] != "needs_review":
        return "not_needs_review"
    conn.execute("UPDATE episode SET status='rejected' WHERE id=? AND status='needs_review'", (episode_id,))
    conn.commit()
    return "ok"
