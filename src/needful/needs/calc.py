"""Needs: how far the last complete days are from each area's weekly target.

Window = the N complete journal days ending yesterday. A day only counts if it has a journal;
a missing day is never treated as zero, so the target is scaled by the days actually covered.
"""

import sqlite3
from datetime import date, datetime, timedelta

COUNTED = "('auto','confirmed')"


def target_minutes(area: dict) -> float | None:
    v = area.get("weekly_hours_target")
    return float(v) * 60 if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None


def window_days(today: date, n: int) -> list[date]:
    return [today - timedelta(days=i) for i in range(n, 0, -1)]


def _in(days: list[date]) -> tuple[str, list[str]]:
    return ",".join("?" * len(days)), [d.isoformat() for d in days]


def compute(conn: sqlite3.Connection, today: date, areas: dict, cfg: dict) -> dict:
    n = cfg.get("needs", {}).get("window_days", 7)
    min_days = cfg.get("needs", {}).get("min_journal_days", 4)
    days = window_days(today, n)
    q, args = _in(days)
    covered = [
        r["date"] for r in conn.execute(f"SELECT date FROM day WHERE journal_id IS NOT NULL AND date IN ({q})", args)
    ]
    actual: dict[str, float] = {}
    if covered:
        q2, a2 = ",".join("?" * len(covered)), covered
        for r in conn.execute(
            f"SELECT area, SUM(minutes) m FROM episode WHERE date IN ({q2}) AND status IN {COUNTED} "
            "AND minutes IS NOT NULL AND area IS NOT NULL GROUP BY area",
            a2,
        ):
            actual[r["area"]] = r["m"]
    enough = len(covered) >= min_days
    rows = {}
    for k, a in areas.items():
        week = target_minutes(a)
        scaled = week * len(covered) / n if week else None
        done = actual.get(k, 0.0)
        gap = (scaled - done) if (scaled and enough) else None
        rows[k] = {
            "label": a.get("label", k),
            "actual": done,
            "target_week": week,
            "target_scaled": scaled,
            "gap": gap,
            "gap_norm": (gap / scaled) if gap is not None else None,
        }
    under = {k: r["gap_norm"] for k, r in rows.items() if r["gap_norm"] is not None and r["gap_norm"] > 0}
    total = sum(under.values())
    for k, r in rows.items():  # share of the total shortfall: what the recommender will weigh
        r["weight"] = under[k] / total if k in under and total else 0.0
    tq, ta = _in([today])
    today_tot = {
        r["area"]: r["m"]
        for r in conn.execute(
            f"SELECT area, SUM(minutes) m FROM episode WHERE date IN ({tq}) AND status IN {COUNTED} "
            "AND minutes IS NOT NULL AND area IS NOT NULL GROUP BY area",
            ta,
        )
    }
    return {
        "rows": rows,
        "coverage_days": len(covered),
        "window_days": n,
        "min_days": min_days,
        "enough": enough,
        "today": today_tot,
        "days": [d.isoformat() for d in days],
    }


def save(conn: sqlite3.Connection, today: date, result: dict, now: datetime) -> None:
    for k, r in result["rows"].items():
        conn.execute(
            "INSERT INTO need(date, area, actual_minutes_7d, target_minutes_7d, gap, coverage_days, computed_at) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT(date, area) DO UPDATE SET actual_minutes_7d=excluded.actual_minutes_7d, "
            "target_minutes_7d=excluded.target_minutes_7d, gap=excluded.gap, coverage_days=excluded.coverage_days, "
            "computed_at=excluded.computed_at",
            (
                today.isoformat(),
                k,
                r["actual"],
                r["target_week"],
                r["gap"],
                result["coverage_days"],
                now.isoformat(timespec="seconds"),
            ),
        )
    conn.commit()


def frustrations(conn: sqlite3.Connection, today: date, n: int = 7) -> list[dict]:
    """Areas where episodes felt bad (feeling <= -1) more than once in the window."""
    q, args = _in(window_days(today, n))
    rows = conn.execute(
        f"SELECT area, COUNT(*) c, COALESCE(SUM(minutes),0) m FROM episode WHERE date IN ({q}) "
        f"AND status IN {COUNTED} AND feeling <= -1 AND area IS NOT NULL GROUP BY area HAVING c >= 2 "
        "ORDER BY c DESC",
        args,
    )
    return [dict(r) for r in rows]


def commitments(conn: sqlite3.Connection, today: date) -> dict:
    """Overdue and due within 14 days; the same text journaled on several days shows once."""
    seen, out = set(), {"overdue": [], "upcoming": [], "undated": []}
    soon = today + timedelta(days=14)
    for r in conn.execute("SELECT * FROM commitment ORDER BY date DESC, id DESC"):
        key = r["text"].strip().lower()
        if key in seen:
            continue
        seen.add(key)
        due = r["due_date"]
        if not due:
            if date.fromisoformat(r["date"]) >= today - timedelta(days=14):
                out["undated"].append(dict(r))
        elif date.fromisoformat(due) < today:
            out["overdue"].append(dict(r))
        elif date.fromisoformat(due) <= soon:
            out["upcoming"].append(dict(r))
    out["upcoming"].sort(key=lambda r: r["due_date"])
    return out
