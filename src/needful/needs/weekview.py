"""Everything the Week screen shows, as plain JSON-able data. The laptop page and the phone snapshot both call this one function,
so the two screens can never drift apart."""

from datetime import date

from needful import profile
from . import calc, ledger


def week_id(d: date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def context(conn, today: date, areas: dict, cfg: dict) -> dict:
    vals = profile.store.values(conn)
    week = week_id(today)
    return {
        "day": today.isoformat(),
        "week": week,
        "n": calc.compute(conn, today, areas, cfg),
        "frustrations": calc.frustrations(conn, today, cfg.get("needs", {}).get("window_days", 7)),
        "commitments": calc.commitments(conn, today),
        "rated": {
            r["area"]: r["rating"] for r in conn.execute("SELECT area, rating FROM weekly_rating WHERE week=?", (week,))
        },
        "areas": {k: {"label": a.get("label", k)} for k, a in areas.items()},
        "led": ledger.compute(conn, today, areas, vals),
        "todo": ledger.unassigned(conn, today),
        "vals": {
            k: v
            for k, v in vals.items()
            if k.startswith("area.") and k.rsplit(".", 1)[-1] in ("short_run", "long_run", "better_3m")
        },
        "rate_areas": [k for k in areas if k != "other"],
    }
