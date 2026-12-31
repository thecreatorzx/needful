"""First-run setup and About me. Pure functions over plain dicts ({field: [values]}), so tests need no browser.
Nothing is invented: a skipped field stays empty and the feature that needs it says so."""

import re
from datetime import datetime

from needful.profile import store

STEPS = {1: "Your areas", 2: "Targets and meaning", 3: "Your routine", 4: "Topics", 5: "Your goal", 6: "Devices"}
LAST = max(STEPS)
CLASS_HELP = {
    "invest": "builds me (study, practice, side projects)",
    "maintain": "keeps life running (job, chores, sleep, meals)",
    "rest": "deliberate rest, never shown as waste",
    "drain": "time I myself call wasted",
}
EXAMPLE_AREAS = ["Fitness", "Reading", "Side project", "Family time", "Language learning", "Music"]  # examples only
EXAMPLE_ANCHORS = ["morning", "lunch", "commute", "evening"]
TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def one(f: dict, k: str, default: str = "") -> str:
    v = f.get(k)
    return (v[0] if isinstance(v, list) and v else v if isinstance(v, str) else default).strip()


def many(f: dict, k: str) -> list[str]:
    v = f.get(k)
    return [x.strip() for x in (v if isinstance(v, list) else [v] if isinstance(v, str) else []) if x and x.strip()]


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ---- state ----
def state(conn) -> tuple[str, int]:
    r = conn.execute("SELECT onboarding_state, step FROM profile_meta WHERE user_id='owner'").fetchone()
    return (r["onboarding_state"], r["step"]) if r else ("not_started", 1)


def _set_state(conn, st: str, step: int) -> None:
    conn.execute(
        "INSERT INTO profile_meta(user_id, onboarding_state, step, updated_at) VALUES ('owner',?,?,?) "
        "ON CONFLICT(user_id) DO UPDATE SET onboarding_state=excluded.onboarding_state, "
        "step=excluded.step, updated_at=excluded.updated_at",
        (st, step, _now()),
    )


def advance(conn, step: int) -> int | None:
    """After step N is saved or skipped: move to N+1, or mark done after the last. Returns the next step or None."""
    if step >= LAST:
        _set_state(conn, "done", LAST)
        return None
    st = state(conn)[0]
    _set_state(conn, "done" if st == "done" else "step", step + 1)
    return step + 1


def missing(conn) -> list[tuple[str, str, int]]:
    """What is still needed and what it unlocks: (what, unlocks, step to open)."""
    a, v = store.areas(conn), store.values(conn)
    out = []
    if not any(x["weekly_hours_target"] for x in a.values()):
        out.append(("a weekly target for at least one area", "Do: no target means no gap, so no action", 2))
    if not any(x["time"] for x in store.anchors(conn)):
        out.append(
            ("a routine anchor with a time (e.g. lunch 13:00)", "Do: every action is tied to a moment of your day", 3)
        )
    return out


def ready(conn) -> bool:
    return state(conn)[0] == "done" or not missing(conn)


def pending(conn) -> bool:
    return state(conn)[0] != "done"


# ---- savers (one per step); each takes the posted form as {field: [values]} ----
def _hours(s: str) -> str | None:
    try:
        f = float(s)
    except ValueError:
        return None
    return str(round(f, 2)).rstrip("0").rstrip(".") if 0 < f <= 168 else None


def save_areas(conn, f: dict) -> None:
    for aid in list(store.areas(conn)):
        label = one(f, f"label_{aid}")
        if label:
            store.rename_area(conn, aid, label)
        if aid != store.CATCH_ALL and one(f, f"archive_{aid}"):
            store.archive_area(conn, aid)
    for aid in many(f, "restore"):
        if aid in store.areas(conn, include_archived=True):
            store.archive_area(conn, aid, archived=False)
    existing = {x["label"].lower() for x in store.areas(conn, include_archived=True).values()}
    names = [x for ln in (one(f, "new_areas")).splitlines() for x in [ln.strip()]] + many(f, "chip_area")
    for n in names[:20]:
        if n and n.lower() not in existing:
            store.add_area(conn, n)
            existing.add(n.lower())


def save_area_details(conn, f: dict) -> None:
    for aid in store.areas(conn):
        if aid == store.CATCH_ALL:
            continue
        h = _hours(one(f, f"hours_{aid}"))
        store.set_value(conn, f"area.{aid}.weekly_hours", h)
        c = one(f, f"class_{aid}")
        store.set_value(conn, f"area.{aid}.class", c if c in store.CLASSES else None)
        for k in ("better_3m", "short_run", "long_run"):
            store.set_value(conn, f"area.{aid}.{k}", one(f, f"{k}_{aid}")[:300] or None)
        store.update_area(conn, aid, description=one(f, f"desc_{aid}"), keywords=one(f, f"kw_{aid}"))


def save_routine(conn, f: dict) -> None:
    rows = []
    for a in store.anchors(conn):
        if one(f, f"ar_{a['id']}"):
            continue
        t = one(f, f"at_{a['id']}")
        rows.append((one(f, f"an_{a['id']}") or a["name"], t if TIME.fullmatch(t) else ""))
    have = {n.lower() for n, _ in rows}
    for n in many(f, "chip_anchor"):
        if n.lower() not in have:
            rows.append((n, ""))
            have.add(n.lower())
    for i in range(3):
        n, t = one(f, f"new_name_{i}")[:40], one(f, f"new_time_{i}")
        if n and n.lower() not in have:
            rows.append((n, t if TIME.fullmatch(t) else ""))
            have.add(n.lower())
    conn.execute("DELETE FROM profile_anchor")
    for i, (n, t) in enumerate(rows[:12]):
        conn.execute("INSERT INTO profile_anchor(name, time, sort) VALUES (?,?,?)", (n, t, i))
    for k in ("quiet_start", "quiet_end"):
        t = one(f, k)
        store.set_value(conn, f"routine.{k}", t if TIME.fullmatch(t) else None)


def save_topics(conn, f: dict) -> None:
    names = []
    for ln in one(f, "topics").splitlines():
        ln = ln.strip()[:60]
        if ln and ln.lower() not in {n.lower() for n in names}:
            names.append(ln)
    conn.execute("DELETE FROM profile_topic")
    for i, n in enumerate(names[:12]):
        conn.execute("INSERT INTO profile_topic(name, rank) VALUES (?,?)", (n, i))
    store.set_value(conn, "pulse.region", one(f, "region")[:60] or None)


def save_goal(conn, f: dict) -> None:
    store.set_value(conn, "goal.sentence", one(f, "goal")[:300] or None)


def save_devices(conn, f: dict) -> None:
    m = one(f, "llm_mode")
    store.set_value(conn, "device.llm_mode", m if m in ("local", "api") else None)
    p = one(f, "phone_tracking")
    store.set_value(conn, "device.phone_tracking", p if p in ("yes", "no") else None)


SAVERS = {1: save_areas, 2: save_area_details, 3: save_routine, 4: save_topics, 5: save_goal, 6: save_devices}


def save_step(conn, step: int, f: dict) -> None:
    SAVERS[step](conn, f)


def set_app_class(conn, device: str, app: str, cls: str) -> bool:
    """The user's own class for an app (drain apps are never inferred)."""
    if not device or not app or cls not in (*store.CLASSES, ""):
        return False
    store.set_value(conn, f"appclass.{device}.{app}", cls or None)
    return True


def top_apps(conn, min_days: int = 7, limit: int = 10) -> list[dict]:
    """After about a week of tracker data: the apps with the most minutes, for the user to classify."""
    if conn.execute("SELECT COUNT(DISTINCT date) FROM tracker_block").fetchone()[0] < min_days:
        return []
    v = store.values(conn)
    return [
        {
            "device": r["device"],
            "app": r["app"],
            "minutes": round(r["m"]),
            "cls": v.get(f"appclass.{r['device']}.{r['app']}", ""),
        }
        for r in conn.execute(
            "SELECT device, app, SUM(minutes) m FROM tracker_block WHERE app IS NOT NULL "
            "GROUP BY device, app ORDER BY m DESC LIMIT ?",
            (limit,),
        )
    ]
