"""Time ledger: where the counted hours went, by class and area. Arithmetic on recorded time only.

Class of an episode: the user's class for its main app (`appclass.<device>.<app>`) beats the area class
beats `maintain`. Classes are only ever set by the user. Days without a journal are never counted
(same rule as needs) and time nobody recorded is "not recorded", never waste."""

import json
import sqlite3
from datetime import date

from needful.needs import calc
from needful.profile import store

LOW_MOOD = 2


def _main_app(conn, ids: list) -> tuple[str, str] | None:
    """(device, app) with the most minutes among the blocks, or None on a tie or no usable block."""
    if not ids:
        return None
    tot: dict[tuple, float] = {}
    for r in conn.execute(
        f"SELECT device, app, minutes FROM tracker_block WHERE id IN ({','.join('?' * len(ids))}) AND app IS NOT NULL",
        ids,
    ):
        tot[(r["device"], r["app"])] = tot.get((r["device"], r["app"]), 0.0) + r["minutes"]
    if not tot:
        return None
    best = max(tot.values())
    top = [k for k, v in tot.items() if v == best]
    return top[0] if len(top) == 1 else None


def episode_class(conn, ep, area_cls: dict, values: dict) -> str:
    """User app class > area class > maintain."""
    if ep["source"] in ("tracker", "both") and ep["tracker_block_ids"]:
        try:
            ids = [int(i) for i in json.loads(ep["tracker_block_ids"])]
        except (ValueError, TypeError):
            ids = []
        app = _main_app(conn, ids)
        if app:
            c = values.get(f"appclass.{app[0]}.{app[1]}")
            if c in store.CLASSES:
                return c
    return area_cls.get(ep["area"], "maintain")


def compute(conn: sqlite3.Connection, today: date, areas: dict, values: dict, n: int = 7) -> dict:
    days = calc.window_days(today, n)
    q, args = calc._in(days)
    moods = {
        r["date"]: r["mood"]
        for r in conn.execute(f"SELECT date, mood FROM day WHERE journal_id IS NOT NULL AND date IN ({q})", args)
    }
    covered = sorted(moods)
    tracker_days = [r[0] for r in conn.execute(f"SELECT DISTINCT date FROM tracker_block WHERE date IN ({q})", args)]
    area_cls = {
        k: (values.get(f"area.{k}.class") if values.get(f"area.{k}.class") in store.CLASSES else "maintain")
        for k in areas
    }
    by_class = dict.fromkeys(store.CLASSES, 0.0)
    by_area: dict[str, float] = {}
    by_day = {d: dict.fromkeys(store.CLASSES, 0.0) for d in covered}
    if covered:
        cq = ",".join("?" * len(covered))
        for ep in conn.execute(
            f"SELECT * FROM episode WHERE date IN ({cq}) AND status IN {calc.COUNTED} AND minutes IS NOT NULL", covered
        ):
            cls = episode_class(conn, ep, area_cls, values)
            by_class[cls] += ep["minutes"]
            by_day[ep["date"]][cls] += ep["minutes"]
            if ep["area"]:
                by_area[ep["area"]] = by_area.get(ep["area"], 0.0) + ep["minutes"]
    latest = covered[-1] if covered else None
    hide_drain = latest is not None and moods[latest] is not None and moods[latest] <= LOW_MOOD
    cost, repeat = [], []
    for k, a in areas.items():
        week, nd = calc.target_minutes(a), len(covered)
        if not week or area_cls[k] != "invest" or not nd:
            continue
        scaled = week * nd / n
        cost.append({"area": k, "label": a.get("label", k), "share": by_class["drain"] / scaled})
        per_week = by_area.get(k, 0.0) / nd * 7
        repeat.append(
            {"area": k, "label": a.get("label", k), "hours": per_week * 12 / 60, "target_hours": week * 12 / 60}
        )
    return {
        "days": [d.isoformat() for d in days],
        "covered_days": covered,
        "unrecorded_days": [d.isoformat() for d in days if d.isoformat() not in moods],
        "tracker_days": len(tracker_days),
        "window_days": n,
        "by_class": by_class,
        "by_area": by_area,
        "by_day": by_day,
        "hide_drain": hide_drain,
        "drain_cost": [] if hide_drain else cost,
        "repeat": repeat,
        "total": sum(by_class.values()),
    }


def unassigned(conn: sqlite3.Connection, today: date, n: int = 7, limit: int = 20) -> list[dict]:
    """Episodes waiting for an area: review items without one (tap-to-assign on Week)."""
    q, args = calc._in([*calc.window_days(today, n), today])
    return [
        dict(r)
        for r in conn.execute(
            f"SELECT id, date, start, end, minutes, source, activity FROM episode WHERE date IN ({q}) AND status='needs_review' "
            "AND area IS NULL ORDER BY date DESC, COALESCE(start, '') LIMIT ?",
            [*args, limit],
        )
    ]
