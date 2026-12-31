"""Builds plan_day inputs from the database. The only place Do touches SQLite."""

from datetime import date, timedelta

from needful.needs import calc
from needful.profile import store


def build_inputs(conn, today: date, areas: dict, cfg: dict) -> dict:
    vals = store.values(conn)
    n = cfg.get("needs", {}).get("window_days", 7)
    days = calc.window_days(today, n)
    q, args = calc._in(days)
    needs = calc.compute(conn, today, areas, cfg)
    moods = [
        {"date": r["date"], "mood": r["mood"]}
        for r in conn.execute(
            "SELECT date, mood FROM day WHERE journal_id IS NOT NULL AND date >= ? AND date < ? ORDER BY date",
            ((today - timedelta(days=n)).isoformat(), today.isoformat()),
        )
    ]
    feel = conn.execute(
        f"SELECT AVG(feeling) FROM episode WHERE date IN ({q}) AND status IN {calc.COUNTED} AND feeling IS NOT NULL",
        args,
    ).fetchone()[0]
    return {
        "today": today.isoformat(),
        "snapshot_date": today.isoformat(),  # computed live here; Trip B passes a synced snapshot's date
        "areas": {
            k: {"label": a["label"], "class": store.area_class(conn, k), "target_min": calc.target_minutes(a)}
            for k, a in areas.items()
        },
        "anchors": store.anchors(conn),
        "quiet": {"start": vals.get("routine.quiet_start", ""), "end": vals.get("routine.quiet_end", "")},
        "needs": {
            "enough": needs["enough"],
            "coverage_days": needs["coverage_days"],
            "min_days": needs["min_days"],
            "rows": {k: {"gap": r["gap"], "weight": r["weight"]} for k, r in needs["rows"].items()},
        },
        "mood": {"days": moods, "mean_feeling": feel},
        "commitments": [
            {"id": r["id"], "text": r["text"], "due_date": r["due_date"]}
            for g in ("overdue", "upcoming")
            for r in calc.commitments(conn, today)[g]
        ],
        "hidden": hidden_keys(conn, today),
        "last_logged": {
            r["area"]: r["d"]
            for r in conn.execute(
                f"SELECT area, MAX(date) d FROM episode WHERE status IN {calc.COUNTED} AND area IS NOT NULL GROUP BY area"
            )
        },
    }


def hidden_keys(conn, today: date, relevant_days: int = 7) -> list[str]:
    """Actions to leave out: done or not now today, and anything marked not relevant in the last week."""
    since = (today - timedelta(days=relevant_days)).isoformat()
    return sorted(
        {
            r["action_key"]
            for r in conn.execute(
                "SELECT action_key FROM do_feedback WHERE (date=? AND answer IN ('done','not_now')) "
                "OR (answer='not_relevant' AND date>=?)",
                (today.isoformat(), since),
            )
        }
    )


def feedback_today(conn, today: date) -> dict:
    return {
        r["action_key"]: r["answer"]
        for r in conn.execute(
            "SELECT action_key, answer FROM do_feedback WHERE date=? ORDER BY id", (today.isoformat(),)
        )
    }
