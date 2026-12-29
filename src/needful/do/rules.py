"""plan_day(inputs, cfg) -> plan. Pure: plain dicts in, plain dicts out, so the same JSON fixtures can later drive a JS port.

inputs = {today, snapshot_date,
          areas:   {id: {label, class, target_min}},          class in invest|maintain|rest|drain
          anchors: [{name, time}], quiet: {start, end},       times "HH:MM" or ""
          needs:   {enough, coverage_days, rows: {id: {gap, weight}}},   gap in minutes or None
          mood:    {days: [{date, mood}] (journaled days, oldest first), mean_feeling: float|None},
          commitments: [{id, text, due_date}],
          last_logged: {id: "YYYY-MM-DD"},
          hidden: [action keys the person answered done/not now today, or marked not relevant this week]  (optional)}
Order, first match wins: finish_setup, low_mood, not_enough_data, plan.
Only `invest` areas ever produce an action; rest, maintain and drain are never nagged."""

import math
from datetime import date, timedelta

DEFAULTS = {
    "min_minutes": 10,
    "max_minutes": 45,
    "stale_days": 3,
    "commitment_minutes": 20,
    "commitment_days": 3,
    "max_actions": 3,
}
MOOD_MAX, MOOD_RUN, FEELING_MEAN_MAX = 2, 3, -1.5


def _d(v: str) -> date:
    return date.fromisoformat(v)


def _quiet(t: str, start: str, end: str) -> bool:
    if not (start and end):
        return False
    return start <= t < end if start <= end else (t >= start or t < end)


def _round5(x: float) -> int:
    return int(x / 5 + 0.5) * 5


def minutes_for(gap: float, c: dict) -> int:
    return max(c["min_minutes"], min(c["max_minutes"], _round5(gap / 3)))


def _low_mood(inp: dict) -> bool:
    m = inp.get("mood") or {}
    mean = m.get("mean_feeling")
    if mean is not None and mean <= FEELING_MEAN_MAX:
        return True
    days = [x for x in (m.get("days") or []) if x.get("mood") is not None][-MOOD_RUN:]
    if len(days) < MOOD_RUN or any(x["mood"] > MOOD_MAX for x in days):
        return False
    ds = [_d(x["date"]) for x in days]
    return all((b - a).days == 1 for a, b in zip(ds, ds[1:]))  # three days in a row, not three scattered ones


def plan_day(inp: dict, cfg: dict | None = None) -> dict:
    c = {**DEFAULTS, **(cfg or {})}
    areas, today = inp.get("areas") or {}, _d(inp["today"])
    anchors = sorted((a for a in inp.get("anchors") or [] if a.get("time")), key=lambda a: (a["time"], a["name"]))
    missing = []
    if not any((a.get("target_min") or 0) > 0 for a in areas.values()):
        missing.append("target")
    if not anchors:
        missing.append("anchor")
    out = {"state": "plan", "message": "", "actions": [], "missing": missing, "stale_note": None}
    if missing:
        return {**out, "state": "finish_setup", "message": "finish_setup"}
    if _low_mood(inp):
        return {**out, "state": "low_mood", "message": "low_mood"}
    needs = inp.get("needs") or {}
    if not needs.get("enough"):
        return {**out, "state": "not_enough_data", "message": "not_enough_data"}

    q = inp.get("quiet") or {}
    free = [a for a in anchors if not _quiet(a["time"], q.get("start", ""), q.get("end", ""))]
    cands = []
    soon = today + timedelta(days=c["commitment_days"])
    due = sorted(
        (x for x in inp.get("commitments") or [] if x.get("due_date") and _d(x["due_date"]) <= soon),
        key=lambda x: (x["due_date"], x["id"]),
    )
    for x in due:
        cands.append(
            {
                "kind": "commitment",
                "key": f"commitment:{x['id']}",
                "area": None,
                "text": x["text"],
                "minutes": c["commitment_minutes"],
                "why": {"due": x["due_date"], "overdue": _d(x["due_date"]) < today},
            }
        )
    rows = needs.get("rows") or {}
    gaps = sorted(
        ((k, r) for k, r in rows.items() if (r.get("gap") or 0) > 0 and (areas.get(k) or {}).get("class") == "invest"),
        key=lambda kr: (-(kr[1].get("weight") or 0), kr[0]),
    )
    for k, r in gaps:
        last = (inp.get("last_logged") or {}).get(k)
        cands.append(
            {
                "kind": "area",
                "key": f"area:{k}",
                "area": k,
                "text": None,
                "minutes": minutes_for(r["gap"], c),
                "why": {
                    "gap_hours": math.floor(r["gap"] / 6 + 0.5) / 10,
                    "days_since": (today - _d(last)).days if last else None,
                },
            }
        )
    hidden = set(inp.get("hidden") or [])
    cands = [x for x in cands if x["key"] not in hidden]  # answered actions leave room for the next best one
    stale = (today - _d(inp.get("snapshot_date") or inp["today"])).days
    limit = c["max_actions"]
    if stale > c["stale_days"]:
        limit = min(limit, 1)
        out["stale_note"] = f"last updated {stale} days ago"
    had = bool(cands)
    cands = cands[: min(limit, len(free))]
    for cand, a in zip(cands, free):  # priority order gets the earliest free moment, so actions come out in clock order
        cand["anchor"] = {"name": a["name"], "time": a["time"]}
    out["actions"] = cands
    if not cands:
        out["message"] = "no_free_moment" if had else "on_track"
    return out
